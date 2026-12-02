"""One job, in its own process. `python -m killclip.web.worker <job dir>`

Reads `job.json`, does the work by calling the library directly, and reports on stdout as JSON Lines:

    {"t":"stage","stage":"scan"}
    {"t":"progress","stage":"scan","done":412.0,"total":2757.0,"kills":12}
    {"t":"artifact","kind":"clip","path":"/abs/..."}
    {"t":"result","data":{...}}
    {"t":"error","message":"..."}

Logging goes to stderr, which the server forwards to the browser's log pane, and to this job's own
file under work/logs/ exactly as a CLI run would write one.

The handlers deliberately mirror the bodies of `cli.cmd_*` rather than calling them: those print to
stdout, which is this protocol's channel. Here every path is absolute: the detector's files stay in the
project folder, and every video goes to `store.out_dir()` under ~/Documents/Videos.
"""
import json
import os
import shutil
import sys
import time

from .. import beatsync, captions, cut, detect, games, grade, log as logmod, media, paths, progress, short


def say(**msg):
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def _sink(stage, done, total, extra):
    say(t="progress", stage=stage, done=done, total=total, **extra)


def _cfg(project):
    """The game's config, with the player name from the project, else from Settings, else the config's."""
    from . import settings
    path = detect.config_path(project["game"])
    cfg = detect.load_config(path, project["game"])
    player = project.get("player") or settings.player(project["game"])
    if player:
        cfg["player_name"] = player
    return cfg


def _colour(args):
    """Always as recorded: the UI never grades (the user's rule). Even a retried old job that asked for
    a grade is cut as recorded. The CLI's --grade is untouched."""
    return "none"


def do_detect(job, project, cfg, args):
    from . import store
    video = project["video"]
    info = media.probe(video)
    say(t="stage", stage="scan", total=info["duration"])
    cfg["dialogue"] = not args.get("no_subtitles")          # GTA: conversations from the game's subtitles
    cfg["scenes"] = not args.get("no_scenes")               # GTA: what is on screen, read by a vision model
    events = detect.scan(video, cfg, info, ocr=not args.get("no_ocr"))
    ms = detect.moments(events, cfg, info["duration"])
    here = os.getcwd()
    looked = cfg.pop("_scenes", None)
    if looked is not None:
        store.write_json(os.path.join(here, "scenes.json"), looked)
    subs = cfg.pop("_subtitles", None)
    if subs is not None:                                     # kept for the Short, search and scoring
        store.write_json(os.path.join(here, "subtitles.json"), [[round(a, 2), round(b, 2), t] for a, b, t in subs])
        captions.write_srt(subs, os.path.join(here, "subtitles.srt"))
    out = os.path.join(here, "events.json")
    # A re-detect numbers the moments afresh. Keep the old files, and carry every keep, trim and merge
    # over to the new moment that covers the same part of the recording.
    edits_path = os.path.join(here, "edits.json")
    old = store.read_json(out, {}).get("moments") if os.path.exists(out) else None
    edits = store.read_json(edits_path, {})
    if old and edits:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        shutil.copy2(out, os.path.join(here, f"events.before-{stamp}.json"))
        shutil.copy2(edits_path, os.path.join(here, f"edits.before-{stamp}.json"))
        store.write_json(edits_path, store.remap_edits(old, ms, edits))
    detect.write(out, video, cfg, ms)
    say(t="stage", stage="thumbs", total=len(ms))
    thumbs = os.path.join(os.getcwd(), "thumbs")
    os.makedirs(thumbs, exist_ok=True)
    wanted = {f"m{m['id']:02d}.jpg" for m in ms}
    for f in os.listdir(thumbs):                     # a re-detect with fewer moments leaves none behind
        if f.endswith(".jpg") and f not in wanted:
            os.remove(os.path.join(thumbs, f))
    vf = "scale=480:-2," + grade.filters(info, "natural") + "null"     # shrink first: the LUT is slow on 4K
    for i, m in enumerate(ms, 1):
        dst = os.path.join(thumbs, f"m{m['id']:02d}.jpg")
        try:
            media.save_frame(video, m["start"] + 0.2, dst, scale=vf)
        except Exception as e:                       # a thumbnail is never worth failing a detect for
            say(t="progress", stage="thumbs", done=i, total=len(ms), detail=str(e)[:80])
            continue
        say(t="progress", stage="thumbs", done=i, total=len(ms))
    return {"events": out, "moments": len(ms), "kills": sum(m["kills"] for m in ms)}


def do_cut(job, project, cfg, args):
    video = project["video"]
    info = media.probe(video)
    from . import store
    out_dir = args.get("out_dir") or store.out_dir(project["id"])
    os.makedirs(out_dir, exist_ok=True)
    ms = [m for m in args["moments"]]
    vertical = args.get("vertical", False)
    # a merge cut as its moments only: its pieces, each with its own in and out, joined with hard cuts
    pieces = lambda m: m.get("parts") if m.get("merged") and m.get("merge_mode") == "join" and not vertical else None
    say(t="stage", stage="cut", total=len(ms))
    written = []
    for i, m in enumerate(ms, 1):
        dst = os.path.join(out_dir, store.clip_name(m, vertical))
        if pieces(m):
            cut.cut_parts(video, [(p["clip_start"], p["clip_end"]) for p in pieces(m)], dst, info, _colour(args))
        else:
            cut.cut_clip(video, m["clip_start"], m["clip_end"], dst, info, vertical, _colour(args))
        written.append(dst)
        say(t="artifact", kind="clip", path=dst, moment=m["id"])
        say(t="progress", stage="cut", done=i, total=len(ms))
    if args.get("fcpxml") and written:
        timeline = os.path.join(out_dir, "kills.fcpxml")
        # the page sends moments without their kill events; the markers come from events.json
        found = {m["id"]: m.get("events", []) for m in detect.read(os.path.join(os.getcwd(), "events.json"))["moments"]}
        items = []
        for path, m in zip(written, ms):
            if pieces(m):                  # one timeline clip per moment, all pointing into the joined file
                at = 0.0
                for p in pieces(m):
                    n = p["clip_end"] - p["clip_start"]
                    items.append((path, {"clip_start": p["clip_start"], "clip_end": p["clip_end"],
                                         "events": found.get(p["id"], []), "clip_name": f"moment {p['id']}"}, (at, n)))
                    at += n
            else:                          # a full-span merge carries the kills of every member
                items.append((path, dict(m, events=m.get("events") or
                                         [e for x in m.get("members") or [m["id"]] for e in found.get(x, [])])))
        cut.write_fcpxml(timeline, items, os.path.splitext(os.path.basename(video))[0])
        say(t="artifact", kind="timeline", path=timeline)
    if args.get("edl"):
        edl = os.path.join(out_dir, "kills.edl")
        flat = [p for m in ms for p in (pieces(m) or [m])]        # an EDL event per piece of the recording
        cut.write_edl(edl, flat, info["fps"], os.path.basename(video))
        say(t="artifact", kind="edl", path=edl)
    return {"clips": written, "timeline": timeline if args.get("fcpxml") and written else None}


def do_captions(job, project, cfg, args):
    region = cfg.get("caption_region")
    if not region:
        raise SystemExit(f"{project['game']} has no caption_region in its config")
    clip = args["clip"]
    say(t="stage", stage="captions")
    cues = captions.from_video(clip, region, None, cfg.get("caption_step", 0.5), cfg["calib_height"])
    return {"cues": [[a, b, t] for a, b, t in cues]}


def do_short(job, project, cfg, args):
    from . import store
    out_dir = os.path.join(store.out_dir(project["id"]) if project else paths.videos(), "shorts")
    os.makedirs(out_dir, exist_ok=True)
    dst = args.get("out") or os.path.join(out_dir, "short.mp4")
    cues = [tuple(c) for c in args.get("cues", [])]
    say(t="stage", stage="encode")
    short.build(args["clip"], args.get("title", ""), cues, dst, args.get("platform", "reels"),
                dim=args.get("dim", 0.2), panel_aspect=args.get("panel_aspect"))
    say(t="artifact", kind="short", path=dst)
    return {"short": dst}


def do_beatsync(job, project, cfg, args):
    from . import store
    pids = args.get("projects") or []
    if project:                                  # one recording: beside its clips
        out_dir = os.path.join(store.out_dir(project["id"]), "montage")
    else:                                        # pooled recordings: the game's Montages folder
        first = store.read_json(os.path.join(store.project_dir(pids[0]), "project.json")) if pids else {}
        out_dir = paths.game_dir(first.get("game"), "Montages")
    os.makedirs(out_dir, exist_ok=True)
    dst = args.get("out") or os.path.join(out_dir, time.strftime("beat-montage-%Y%m%d-%H%M%S.mp4"))
    files = list(args.get("events") or [])
    # From the UI: one filtered events file per project, holding only the moments the user kept, so
    # pool() still deduplicates overlapping recordings and the project's own events.json is untouched.
    # They are scratch, so they go in the job's folder, not next to the video.
    for pid in pids:
        pd = store.project_dir(pid)
        ev = store.read_json(os.path.join(pd, "events.json"), {})
        keep = store.kept_ids(pid)
        kept = [m for m in ev.get("moments", []) if str(m.get("id")) in keep]
        path = os.path.join(store.work(), "jobs", job["id"], f"events-{pid}.json")
        store.write_json(path, dict(ev, moments=kept))
        files.append(path)
        if not cfg:
            cfg = _cfg(store.read_json(os.path.join(pd, "project.json")))
    events = beatsync.pool(files)
    mod = games.load(cfg["detector"])
    refine = mod.make_refiner(cfg) if hasattr(mod, "make_refiner") else None
    say(t="stage", stage="render")
    slots, tempo = beatsync.build(args.get("video"), events, args["music"], dst,
                                  args.get("beats_per_kill", 4), args.get("kill_at"), None,
                                  start_beat=args.get("start_beat", 0), refine=refine,
                                  bpm=args.get("bpm"), streak_gap=args.get("streak_gap", 6.0),
                                  style=args.get("style", "slowmo"),
                                  effect=args.get("effect", "preset"),
                                  grade=_colour(args),
                                  music_start=args.get("music_start"))
    say(t="artifact", kind="montage", path=dst)
    return {"montage": dst, "tempo": tempo, "slots": len(slots),
            "kills": sum(len(s["kills"]) for s in slots)}


HANDLERS = {"detect": do_detect, "cut": do_cut, "captions": do_captions,
            "short": do_short, "beatsync": do_beatsync}


def main(job_dir):
    with open(os.path.join(job_dir, "job.json")) as f:
        job = json.load(f)
    logfile = logmod.setup(False)
    say(t="start", kind=job["kind"], log=logfile)
    progress.to(_sink)
    from . import store
    project = store.read_json(os.path.join(store.project_dir(job["project"]), "project.json")) \
        if job.get("project") else {}
    cfg = _cfg(project) if project else {}
    if not cfg and job.get("args", {}).get("projects"):
        first = job["args"]["projects"][0]
        cfg = _cfg(store.read_json(os.path.join(store.project_dir(first), "project.json")))
    fn = HANDLERS.get(job["kind"])
    if not fn:
        say(t="error", message=f"no handler for {job['kind']}")
        return 2
    try:
        say(t="result", data=fn(job, project, cfg, job.get("args") or {}))
        return 0
    except BaseException as e:                 # SystemExit is a normal failure mode in this package
        import logging
        import traceback
        # into the log too (stderr, and this job's file), so "Open log file" shows what happened
        logging.getLogger("killclip.web.worker").error("%s failed: %s: %s\n%s", job["kind"], type(e).__name__, e,
                                                       traceback.format_exc().rstrip())
        say(t="error", message=f"{type(e).__name__}: {e}", trace=traceback.format_exc()[-2000:])
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
