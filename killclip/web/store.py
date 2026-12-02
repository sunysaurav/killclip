"""The UI's workspace: one folder per project, plain JSON inside.

A project is one recording plus everything made from it. The detector's own `events.json` is written
here untouched, and the user's decisions live beside it in `edits.json` rather than inside it, because
`detect.write` rewrites the whole events file and bakes the resolved config into it: merging the two
would mean a re-detect silently discarded every trim the user had made.

No database. The implementation plan reserves `killclip/index.py` for the kill index, and a UI that
invented its own schema first would be in the way when that lands.
"""
import json
import logging
import os
import re
import time

from .. import detect, media, paths

log = logging.getLogger("killclip.web.store")

VIDEO_SUFFIXES = (".mp4", ".webm", ".mkv", ".mov", ".m4v", ".avi")
AUDIO_SUFFIXES = (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg")


def work():
    return paths.work()


def projects_dir():
    return os.path.join(work(), "projects")


def project_dir(pid):
    return os.path.join(projects_dir(), pid)


def write_json(path, obj):
    """Atomic, so a crash halfway cannot lose the moment list the user just edited. The temporary name
    is per process and thread: two writers of one file (a cancel arriving while the runner saves) must
    not rename each other's half-written copy. The last one to finish wins."""
    import threading
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}-{threading.get_ident()}.tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)


def read_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {} if default is None else default


def slug(text):
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return s[:48] or "project"


def roots():
    """Folders the file picker may look in. Everything else is refused."""
    out = []
    for p in (os.environ.get("KILLCLIP_VIDEOS"), paths.videos(),
              os.path.expanduser("~/Movies"), os.path.expanduser("~/Downloads"), work()):
        if p and os.path.isdir(p) and p not in out:
            out.append(os.path.realpath(p))
    return out


def allowed(path):
    """True when `path` sits under a root, or inside the workspace. Keeps the picker and the media
    endpoints from serving anything on the disk."""
    real = os.path.realpath(path)
    return any(real == r or real.startswith(r + os.sep) for r in roots())


def browse(path=None):
    rs = roots()
    here = os.path.realpath(path or (rs[0] if rs else os.path.expanduser("~")))
    if not allowed(here):
        here = rs[0] if rs else os.path.expanduser("~")
    entries = []
    try:
        for name in sorted(os.listdir(here), key=str.lower):
            if name.startswith("."):
                continue
            full = os.path.join(here, name)
            is_dir = os.path.isdir(full)
            suffix = os.path.splitext(name)[1].lower()
            kind = "dir" if is_dir else ("video" if suffix in VIDEO_SUFFIXES else
                                         "audio" if suffix in AUDIO_SUFFIXES else "file")
            if kind == "file":
                continue
            entries.append({"name": name, "path": full, "kind": kind,
                            "size": 0 if is_dir else os.path.getsize(full)})
    except OSError as e:
        log.info("cannot list %s: %s", here, e)
    parent = os.path.dirname(here)
    return {"dir": here, "parent": parent if allowed(parent) else None,
            "roots": [{"name": os.path.basename(r) or r, "path": r} for r in rs], "entries": entries}


def poster(video):
    """The console writes a .jpg beside each recording; free project art."""
    cand = os.path.splitext(video)[0] + ".jpg"
    return cand if os.path.exists(cand) else None


def summary(pid):
    p = read_json(os.path.join(project_dir(pid), "project.json"))
    if not p:
        return None
    ev = os.path.join(project_dir(pid), "events.json")
    p["id"] = pid
    p["has_events"] = os.path.exists(ev)
    p["moments"] = len(read_json(ev, {}).get("moments", [])) if p["has_events"] else 0
    return p


def all_projects():
    d = projects_dir()
    if not os.path.isdir(d):
        return []
    out = [summary(pid) for pid in sorted(os.listdir(d))]
    return sorted([p for p in out if p], key=lambda p: p.get("created", 0), reverse=True)


def create(video, game, player="", name=None):
    if not os.path.isfile(video):
        raise FileNotFoundError(video)
    info = media.probe(video)
    base = name or os.path.splitext(os.path.basename(video))[0]
    pid = slug(base)
    n, pid0 = 2, pid
    while os.path.exists(project_dir(pid)):
        pid = f"{pid0}-{n}"
        n += 1
    rec = {"id": pid, "video": os.path.realpath(video), "game": game, "player": player,
           "name": base, "created": time.time(), "poster": poster(video), "info": info}
    write_json(os.path.join(project_dir(pid), "project.json"), rec)
    log.info("project %s: %s (%s)", pid, video, game)
    return rec


def update_project(pid, patch):
    path = os.path.join(project_dir(pid), "project.json")
    rec = read_json(path)
    for k in ("game", "player", "name"):
        if k in patch and patch[k] is not None:
            rec[k] = patch[k]
    write_json(path, rec)
    return rec


def moments(pid):
    """The detector's moments with the user's edits laid over them."""
    d = project_dir(pid)
    ev = read_json(os.path.join(d, "events.json"), {})
    edits = read_json(os.path.join(d, "edits.json"), {})
    out = []
    for m in ev.get("moments", []):
        mid = str(m.get("id"))
        e = edits.get(mid, {})
        out.append({
            "id": m.get("id"), "start": m.get("start"), "end": m.get("end"),
            "kills": m.get("kills", 0), "victims": m.get("victims", []),
            "labels": m.get("labels", []), "sources": m.get("sources", []),
            "score": m.get("score"),
            "clip_start": e.get("clip_start", m.get("clip_start")),
            "clip_end": e.get("clip_end", m.get("clip_end")),
            "keep": e.get("keep", True), "title": e.get("title", ""),
            "kill_times": [ev_.get("t") for ev_ in m.get("events", [])],
        })
    return out


def edit(pid, mid, patch):
    path = os.path.join(project_dir(pid), "edits.json")
    edits = read_json(path, {})
    cur = edits.get(str(mid), {})
    cur.update({k: v for k, v in patch.items()
                if k in ("clip_start", "clip_end", "keep", "title") and v is not None})
    edits[str(mid)] = cur
    write_json(path, edits)
    return cur


def out_dir(pid):
    """Where a project's clips go, with its shorts/ and montage/ inside: paths.clips_dir() for its game
    and recording, so two projects on one recording share it."""
    p = read_json(os.path.join(project_dir(pid), "project.json"))
    return paths.clips_dir(p.get("game"), p.get("video") or pid)


def artifacts(pid):
    d = out_dir(pid)
    out = {}
    for kind, folder in (("clips", d), ("shorts", os.path.join(d, "shorts")),
                         ("montage", os.path.join(d, "montage"))):
        files = sorted(f for f in os.listdir(folder)
                       if os.path.isfile(os.path.join(folder, f))) if os.path.isdir(folder) else []
        out[kind] = [{"name": f, "path": os.path.join(folder, f),
                      "size": os.path.getsize(os.path.join(folder, f))}
                     for f in files if f.endswith(".mp4") or f.endswith(".edl")]
    return out


# ---- probing, cached -------------------------------------------------------------------------
_probe_cache = None


def probe(path):
    """media.probe() remembered by path, size and mtime in work/cache/probe.json, so the Library and
    Exports can list dozens of files without running ffprobe on each every time."""
    global _probe_cache
    cache_file = os.path.join(work(), "cache", "probe.json")
    if _probe_cache is None:
        _probe_cache = read_json(cache_file, {})
    st = os.stat(path)
    key = f"{os.path.realpath(path)}|{st.st_size}|{int(st.st_mtime)}"
    if key not in _probe_cache:
        try:
            info = media.probe(path)
        except Exception as e:                    # an unreadable file is listed, not fatal
            info = {"error": str(e)[:200]}
        _probe_cache[key] = info
        write_json(cache_file, _probe_cache)
    return _probe_cache[key]


# ---- the library: recordings in the input folder ----------------------------------------------
# filename prefixes the PS5 uses, for recordings that sit outside a game folder
NAME_GAMES = (("grand theft auto", "gta"), ("marvel rivals", "marvel-rivals"), ("battlefield", "battlefield-6"))


def guess_game(video):
    """The config name for a recording: from its game folder first, then from the PS5's file name."""
    folder = os.path.basename(os.path.dirname(video))
    for game, name in paths.GAME_FOLDERS.items():         # dict order: battlefield-6 before -mp
        if name == folder:
            return game
    low = os.path.basename(video).lower()
    for prefix, game in NAME_GAMES:
        if low.startswith(prefix):
            return game
    return None


def _video_files(root, depth=2):
    out = []
    try:
        names = sorted(os.listdir(root), key=str.lower)
    except OSError:
        return out
    for name in names:
        if name.startswith("."):
            continue
        full = os.path.join(root, name)
        if os.path.isdir(full) and depth > 0:
            out += _video_files(full, depth - 1)
        elif os.path.splitext(name)[1].lower() in VIDEO_SUFFIXES and os.path.isfile(full):
            out.append(full)
    return out


def library(input_dir):
    """Every recording under `input_dir` (game subfolders included), each with its newest project.
    Recordings a project points at that are no longer on disk are listed too, as missing."""
    projects = {}
    for p in all_projects():                    # newest first, so the first one per video wins
        projects.setdefault(os.path.realpath(p["video"]), p)
    rows, seen = [], set()
    for video in _video_files(input_dir):
        real = os.path.realpath(video)
        seen.add(real)
        rows.append(_recording(video, projects.get(real)))
    for real, p in projects.items():
        if real not in seen and not os.path.exists(real):
            rows.append(_recording(real, p, missing=True))
    return rows


def _recording(video, project, missing=False):
    row = {"path": video, "name": os.path.splitext(os.path.basename(video))[0],
           "folder": os.path.basename(os.path.dirname(video)), "missing": missing,
           "game": (project or {}).get("game") or guess_game(video), "poster": poster(video)}
    if not missing:
        st = os.stat(video)
        info = probe(video)
        row.update(size=st.st_size, mtime=st.st_mtime, duration=info.get("duration"),
                   width=info.get("width"), height=info.get("height"), fps=info.get("fps"),
                   hdr=info.get("hdr"), codec=info.get("codec"), error=info.get("error"))
    if project:
        ms = moments(project["id"]) if project["has_events"] else []
        row["project"] = {"id": project["id"], "has_events": project["has_events"],
                          "moments": len(ms), "kept": sum(1 for m in ms if m["keep"]),
                          "clips": len(artifacts(project["id"]).get("clips", [])),
                          "created": project.get("created"), "player": project.get("player", "")}
    return row


# ---- exports: everything made, under the output folder ----------------------------------------
EXPORT_SUFFIXES = VIDEO_SUFFIXES + (".fcpxml", ".edl")
DATED = re.compile(r"^\d{4}-\d{2}-\d{2} ")


def export_type(rel):
    """What a file under videos() is, from where it sits: <Game>/<date> <title>/ is a finished video,
    <Game>/Kill clips/<recording>/ holds clips (with shorts/ and montage/ inside), <Game>/Montages/."""
    parts = rel.split(os.sep)
    suffix = os.path.splitext(rel)[1].lower()
    if suffix in (".fcpxml", ".edl"):
        return "timeline"
    if len(parts) >= 3 and parts[1] == "Kill clips":
        if "shorts" in parts[2:-1]:
            return "short"
        if "montage" in parts[2:-1] or parts[-1].startswith("beat-montage"):
            return "montage"
        return "clip"
    if len(parts) >= 2 and parts[1] == "Montages":
        return "montage"
    if len(parts) >= 3 and DATED.match(parts[1]):
        return "video"
    return "other"


def exports(root):
    """Every video and timeline under `root` except Recordings/, newest first."""
    out = []
    for dirpath, dirnames, files in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root)
        if rel_dir == ".":
            dirnames[:] = [d for d in dirnames if d != "Recordings" and not d.startswith(".")]
        dirnames.sort()
        for f in files:
            if f.startswith(".") or os.path.splitext(f)[1].lower() not in EXPORT_SUFFIXES:
                continue
            full = os.path.join(dirpath, f)
            rel = os.path.relpath(full, root)
            st = os.stat(full)
            row = {"path": full, "name": f, "rel": rel, "folder": os.path.dirname(rel),
                   "game": rel.split(os.sep)[0] if os.sep in rel else "", "type": export_type(rel),
                   "size": st.st_size, "mtime": st.st_mtime}
            if os.path.splitext(f)[1].lower() in VIDEO_SUFFIXES:
                info = probe(full)
                row.update(duration=info.get("duration"), width=info.get("width"), height=info.get("height"),
                           hdr=info.get("hdr"), codec=info.get("codec"))
            thumb = next((os.path.join(dirpath, t) for t in ("thumbnail.png", "thumbnail.jpg")
                          if os.path.exists(os.path.join(dirpath, t))), None)
            if thumb and row["type"] == "video":
                row["thumbnail"] = thumb
            out.append(row)
    return sorted(out, key=lambda r: r["mtime"], reverse=True)


def under(path, root):
    real, r = os.path.realpath(path), os.path.realpath(root)
    return real == r or real.startswith(r + os.sep)


def trash(path, output_root):
    """Move one made file to the macOS Trash, so it can be put back from Finder. Only files under the
    output folder, and never a recording. $KILLCLIP_TRASH_TO moves it to that folder instead (tests)."""
    import shutil
    import subprocess
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    if not under(path, output_root) or under(path, os.path.join(output_root, "Recordings")):
        raise PermissionError(f"only files made under {output_root} can be deleted here")
    to = os.environ.get("KILLCLIP_TRASH_TO")
    if to:
        os.makedirs(to, exist_ok=True)
        shutil.move(path, os.path.join(to, os.path.basename(path)))
        return
    r = subprocess.run(["/usr/bin/trash", path], capture_output=True, text=True)
    if r.returncode:
        raise OSError(r.stderr.strip() or f"trash exited {r.returncode}")
