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


MERGE_MODES = ("span", "join")      # full recording from first to last, or the moments only, back to back


def clip_name(m, vertical=False):
    """The file a cut of moment `m` writes. A merge cut as its moments only has its own name, so it never
    overwrites the full-recording cut of the same merge: switching back and forth keeps both."""
    join = m.get("merged") and m.get("merge_mode") == "join"
    return (f"kill_{int(m['id']):02d}_{int(m['start']):05d}s_x{m.get('kills', 1)}"
            f"{'_moments' if join else ''}{'_v' if vertical else ''}.mp4")


def _own(x, edits):
    """One detector moment with its own trim only."""
    e = edits.get(str(x.get("id")), {})
    return {"id": x.get("id"), "clip_start": e.get("clip_start", x.get("clip_start")),
            "clip_end": e.get("clip_end", x.get("clip_end")), "kills": x.get("kills", 0),
            "kill_times": sorted(v.get("t") for v in x.get("events", []) if v.get("t") is not None)}


def _parts(own):
    """A merge's moments in play order, each with its own in and out. Overlaps are cut away so no
    footage plays twice when they are joined; a moment left shorter than 0.1 s drops out."""
    out = []
    for p in sorted(own, key=lambda p: p["clip_start"]):
        p = dict(p)
        if out and p["clip_start"] < out[-1]["clip_end"]:
            p["clip_start"] = out[-1]["clip_end"]
        if p["clip_end"] - p["clip_start"] >= 0.1:
            out.append(p)
    return out


def _row(group, edits):
    """One moment as the page and the cut see it: a detector moment, or a merge of several, with the
    user's edits laid over. A merge carries both of its forms (`span` and the joined `parts`) and
    `merge_mode` says which one it is cut as."""
    first = group[0]
    e = edits.get(str(first.get("id")), {})
    own = [_own(x, edits) for x in group]
    merged = len(group) > 1
    scores = [x["score"] for x in group if x.get("score") is not None]
    row = {
        "id": first.get("id"), "start": min(x.get("start") for x in group), "end": max(x.get("end") for x in group),
        "kills": sum(x.get("kills", 0) for x in group),
        "victims": [v for x in group for v in x.get("victims", [])],
        "labels": list(dict.fromkeys(lab for x in group for lab in x.get("labels", []))),
        "sources": list(dict.fromkeys(s for x in group for s in x.get("sources", []))),
        "score": max(scores) if scores else None,
        "detected": {"clip_start": min(x.get("clip_start") for x in group),
                     "clip_end": max(x.get("clip_end") for x in group)},
        "keep": e.get("keep", True), "title": e.get("title", ""),
        "members": [x.get("id") for x in group], "merged": merged,
        "kill_times": sorted(t for o in own for t in o["kill_times"]),
        # a conversation's subtitle lines, and the one to show for it
        "lines": [ln for x in group for ln in x.get("lines", [])],
        "quote": next((x["quote"] for x in group if x.get("quote")), ""),
        "kind": "dialogue" if any(x.get("kind") == "dialogue" for x in group) else "action",
        # what the screen showed (killclip.scenes), summed over a merge's members
        "screen": {k: sum((x.get("screen") or {}).get(k, 0) for x in group)
                   for k in {k for x in group for k in (x.get("screen") or {})}},
        "summary": list(dict.fromkeys(s for x in group for s in (x.get("summary") or [])))[:4],
        "sound_score": max((x.get("sound_score") or 0 for x in group), default=0.0),
        "wit": max((x.get("wit") or 0 for x in group), default=0.0),
        "wit_why": max(group, key=lambda x: x.get("wit") or 0).get("wit_why", ""),
    }
    if merged:
        mode = e.get("merge_mode", "span")
        parts = _parts(own)
        span = {"clip_start": e.get("merged_start", min(o["clip_start"] for o in own)),
                "clip_end": e.get("merged_end", max(o["clip_end"] for o in own))}
        joined = round(sum(p["clip_end"] - p["clip_start"] for p in parts), 3)
        row.update(merge_mode=mode, parts=parts, span=span, joined_length=joined)
        if mode == "join":
            row.update(clip_start=parts[0]["clip_start"], clip_end=parts[-1]["clip_end"], length=joined)
        else:
            row.update(clip_start=span["clip_start"], clip_end=span["clip_end"],
                       length=round(span["clip_end"] - span["clip_start"], 3))
    else:
        o = own[0]
        row.update(clip_start=o["clip_start"], clip_end=o["clip_end"], length=round(o["clip_end"] - o["clip_start"], 3))
    row["file"] = clip_name(row)
    from .. import virality
    row["virality"] = virality.score(row)          # computed on read: re-weighting needs no re-detect
    return row


def _load(pid):
    d = project_dir(pid)
    return read_json(os.path.join(d, "events.json"), {}), read_json(os.path.join(d, "edits.json"), {})


def moments(pid):
    """The detector's moments with the user's edits laid over them.

    Merged moments (a mission the detector found as several short moments) show as one: it keeps its
    first member's id and lists them all in `members`. The merge lives in edits.json on that first
    member (`merged`, `merge_mode`, `merged_start`/`merged_end`); events.json is never touched, so Split
    restores every moment as it was.
    """
    ev, edits = _load(pid)
    found = {str(m.get("id")): m for m in ev.get("moments", [])}
    groups = {mid: [str(x) for x in e["merged"] if str(x) in found]
              for mid, e in edits.items() if isinstance(e, dict) and e.get("merged") and mid in found}
    hidden = {x for head, ms in groups.items() for x in ms if x != head}
    rows = [_row([found[x] for x in groups.get(str(m.get("id")), [str(m.get("id"))])], edits)
            for m in ev.get("moments", []) if str(m.get("id")) not in hidden]
    # rank 1 = most likely to work as a Short; the list itself stays in time order
    for rank, r in enumerate(sorted(rows, key=lambda r: (-r["virality"]["score"], r["start"])), 1):
        r["rank"] = rank
    return rows


def moment(pid, mid, part=False):
    """One moment by id. part=True gives a merge's member on its own, with its own trim: that is how
    one moment of a moments-only merge is trimmed. `part_of` names the merge it belongs to."""
    if not part:
        return next((m for m in moments(pid) if str(m["id"]) == str(mid)), None)
    ev, edits = _load(pid)
    x = next((m for m in ev.get("moments", []) if str(m.get("id")) == str(mid)), None)
    if not x:
        return None
    row = _row([x], edits)
    head = next((m for m in moments(pid) if str(mid) in {str(i) for i in m["members"]}), None)
    row["part_of"] = head["id"] if head and head["merged"] else None
    return row


def edit(pid, mid, patch, part=False):
    """Keep, title, in/out or merge_mode for one moment. On a merge, in/out are the merge's own
    (merged_start/end), so its first member's trim comes back untouched on Split; part=True edits that
    member's own trim instead (one moment inside a moments-only merge)."""
    path = os.path.join(project_dir(pid), "edits.json")
    edits = read_json(path, {})
    cur = edits.get(str(mid), {})
    merged = bool(cur.get("merged")) and not part
    for k, v in patch.items():
        if v is None:
            continue
        if k == "merge_mode":
            if not cur.get("merged") or v not in MERGE_MODES:
                raise ValueError(f"merge_mode is one of {', '.join(MERGE_MODES)}, on a merged moment")
            cur[k] = v
            continue
        if k not in ("clip_start", "clip_end", "keep", "title"):
            continue
        if merged and k in ("clip_start", "clip_end"):
            k = "merged_" + k.split("_")[1]
        cur[k] = v
    edits[str(mid)] = cur
    write_json(path, edits)
    return cur


MERGE_KEYS = ("merged", "merged_start", "merged_end", "merge_mode")


def merge(pid, ids, mode="span"):
    """Merge the moments `ids` into one, along with every moment between them (a mission is one clip,
    so whatever sits inside its span belongs to it). mode "span" cuts it as one continuous piece of
    the recording, "join" as its moments only, back to back. Returns the merged moment."""
    if mode not in MERGE_MODES:
        raise ValueError(f"mode is one of {', '.join(MERGE_MODES)}")
    shown = moments(pid)
    picked = [m for m in shown if str(m["id"]) in {str(i) for i in ids}]
    if len(picked) < 1:
        raise ValueError("pick the moments to merge")
    lo = min(m.get("span", m)["clip_start"] for m in picked)
    hi = max(m.get("span", m)["clip_end"] for m in picked)
    inside = sorted((m for m in shown if m.get("span", m)["clip_end"] > lo and m.get("span", m)["clip_start"] < hi),
                    key=lambda m: m["start"])
    if len(inside) < 2:
        raise ValueError("a merge needs at least two moments")
    head = inside[0]
    path = os.path.join(project_dir(pid), "edits.json")
    edits = read_json(path, {})
    h = edits.get(str(head["id"]), {})
    if not h.get("merged"):                               # remember its own keep, for Split
        h["keep_before_merge"] = h.get("keep", True)
    h["merged"] = [x for m in inside for x in m["members"]]
    h["merged_start"], h["merged_end"] = lo, hi
    h["merge_mode"] = mode
    h["keep"] = True
    for m in inside[1:]:                                  # an inner merge folds into this one
        inner = edits.get(str(m["id"]), {})
        if inner.get("merged"):
            inner["keep"] = inner.pop("keep_before_merge", True)
        for k in MERGE_KEYS:
            inner.pop(k, None)
        edits[str(m["id"])] = inner
    edits[str(head["id"])] = h
    write_json(path, edits)
    return moment(pid, head["id"])


def split(pid, mid):
    """Undo a merge: its members show again, each with the trim and keep it had before."""
    path = os.path.join(project_dir(pid), "edits.json")
    edits = read_json(path, {})
    h = edits.get(str(mid), {})
    if not h.get("merged"):
        raise ValueError(f"moment {mid} is not a merge")
    h["keep"] = h.pop("keep_before_merge", h.get("keep", True))
    for k in MERGE_KEYS:
        h.pop(k, None)
    edits[str(mid)] = h
    write_json(path, edits)
    return moments(pid)


def remap_edits(old, new, edits):
    """A re-detect renumbers the moments. Move each edit (keep, title, trim, merge) from its old moment
    to the new moment overlapping it most; an edit whose moment has no counterpart any more is dropped
    (the caller keeps a copy of the old file)."""
    by_old = {str(m["id"]): m for m in old}

    def best(m):
        a, b = m["clip_start"], m["clip_end"]
        ov, nid = max(((min(b, n["clip_end"]) - max(a, n["clip_start"]), n["id"]) for n in new), default=(0, None))
        return nid if ov > 0 else None

    out = {}
    for mid, e in edits.items():
        if mid not in by_old or not isinstance(e, dict):
            continue
        e = dict(e)
        nid = best(by_old[mid])
        if e.get("merged"):
            members = sorted({best(by_old[str(x)]) for x in e["merged"] if str(x) in by_old} - {None})
            if len(members) >= 2:
                e["merged"], nid = members, members[0]
            else:
                e["keep"] = e.pop("keep_before_merge", e.get("keep", True))
                for k in MERGE_KEYS:
                    e.pop(k, None)
        if nid is None:
            continue
        cur = out.setdefault(str(nid), {})
        for k, v in e.items():                     # a merge wins over a plain edit landing on the same moment
            if k not in cur or e.get("merged"):
                cur[k] = v
    return out


def kept_ids(pid):
    """The detector's moment ids the user kept, a kept merge counting for all of its members."""
    return {str(x) for m in moments(pid) if m["keep"] for x in m["members"]}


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
