"""The browser UI's server end to end on the synthetic fixture: real HTTP on a free port, real jobs in
real worker processes, real event stream. Run: .venv/bin/python tests/test_web.py"""
import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import quote

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="killclip-web-test-")
os.environ["KILLCLIP_WORK"] = os.path.join(TMP, "work")       # projects go here, not in the checkout
os.environ["KILLCLIP_VIDEOS"] = os.path.join(ROOT, "tests")
os.environ["KILLCLIP_OUT"] = os.path.join(TMP, "videos")      # and clips, not in ~/Documents/Videos
os.environ["KILLCLIP_TRASH_TO"] = os.path.join(TMP, "trash")  # Delete moves here, not to the real Trash
sys.path.insert(0, ROOT)
from PIL import Image  # noqa: E402

from killclip import media  # noqa: E402
from killclip.web import jobs, server, store  # noqa: E402
from killclip.web.api import api  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixture.mp4")
PORT = None


def call(method, path, body=None, headers=None, raw=False):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=300)
    h = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    c.request(method, path, data, h)
    r = c.getresponse()
    out = r.read()
    c.close()
    if raw:
        return r.status, out, dict(r.getheaders())
    return r.status, (json.loads(out) if out and r.getheader("Content-Type", "").startswith("application/json") else out)


class Events(threading.Thread):
    """Reads the server's event stream for the whole test, keeping every event."""

    def __init__(self):
        super().__init__(daemon=True)
        self.seen = []

    def run(self):
        c = http.client.HTTPConnection("127.0.0.1", PORT)
        c.request("GET", "/api/events")
        r = c.getresponse()
        kind = None
        for line in iter(r.fp.readline, b""):
            line = line.decode().rstrip("\n")
            if line.startswith("event: "):
                kind = line[7:]
            elif line.startswith("data: ") and kind:
                self.seen.append((kind, json.loads(line[6:])))

    def of(self, kind, jid):
        return [p for k, p in self.seen if k == kind and p.get("id") == jid]


def run_job(kind, project, args, timeout=300):
    status, job = call("POST", "/api/jobs", {"kind": kind, "project": project, "args": args})
    assert status == 200, (status, job)
    t0 = time.time()
    while time.time() - t0 < timeout:
        _, d = call("GET", f"/api/jobs/{job['id']}")
        if d["job"]["state"] in ("done", "failed", "cancelled"):
            assert d["job"]["state"] == "done", (kind, d["job"].get("error"), d["log"][-10:])
            return d["job"]
        time.sleep(0.5)
    raise AssertionError(f"{kind} job did not finish in {timeout}s")


def click_track(path, bpm=120, seconds=40):
    period = 60 / bpm
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"aevalsrc='0.8*sin(2*PI*880*t)*lt(mod(t\\,{period})\\,0.04)':s=44100:d={seconds}",
                    path], check=True)
    return path


def main():
    global PORT
    if not os.path.exists(FIX):
        subprocess.run([sys.executable, os.path.join(ROOT, "tests", "make_fixture.py"), FIX], check=True)
    os.makedirs(store.work(), exist_ok=True)
    up = threading.Event()

    def started(port):
        global PORT
        PORT = port
        up.set()

    threading.Thread(target=server.serve, args=(api, "127.0.0.1", 0, started), daemon=True).start()
    assert up.wait(10), "server did not start"
    events = Events()
    events.start()
    tabs = [Events() for _ in range(5)]          # six open pages in all: every one must hear every job
    for t in tabs:
        t.start()

    # the page, its modules, and the state it boots from
    status, page = call("GET", "/")
    assert status == 200 and b"/static/app.js" in page
    for js in ("app.js", "core.js", "library.js", "recording.js", "trim.js", "jobs.js", "exports.js",
               "settings.js", "screens.js"):
        assert call("GET", f"/static/{js}", raw=True)[0] == 200, js
    status, st = call("GET", "/api/state")
    assert status == 200 and st["caps"]["encoder"] and "slowmo" in st["styles"], st["caps"]
    assert "colour" not in st["settings"], st["settings"]          # no colour choice: always as recorded

    # settings: the environment fixes both folders here, so they are read-only; the rest is saved
    _, s = call("GET", "/api/settings")
    assert s["locked"] == {"input": "KILLCLIP_VIDEOS", "output": "KILLCLIP_OUT"}, s
    assert s["output"] == os.environ["KILLCLIP_OUT"], s
    assert call("PUT", "/api/settings", {"output": "/tmp"})[0] == 400
    status, s = call("PUT", "/api/settings", {"players": {"marvel-rivals": " Tunmun ", "gta": ""}, "colour": "vivid"})
    assert status == 200 and s["players"] == {"marvel-rivals": "Tunmun"} and "colour" not in s, s
    assert json.load(open(os.path.join(store.work(), "settings.json"))) == {"players": {"marvel-rivals": "Tunmun"}}

    # the picker sees the fixture; the guard refuses other hosts, cross-site writes and other folders
    _, b = call("GET", f"/api/browse?path={os.path.join(ROOT, 'tests')}")
    assert "fixture.mp4" in [e["name"] for e in b["entries"]], b
    assert call("GET", "/api/state", headers={"Host": "evil.example"})[0] == 403
    assert call("POST", "/api/projects", {"video": FIX}, headers={"Sec-Fetch-Site": "cross-site"})[0] == 403
    assert call("GET", "/media/file?path=/etc/hosts")[0] == 403

    # a project and a real detect job, with its progress arriving over the event stream
    status, p = call("POST", "/api/projects", {"video": FIX, "game": "marvel-rivals"})
    assert status == 200, p
    pid = p["id"]
    job = run_job("detect", pid, {})
    assert "moments" in job["result"], job["result"]
    time.sleep(0.3)
    assert events.of("progress", job["id"]), "no progress events for the detect job"
    assert any(j["state"] == "done" for j in events.of("job", job["id"])), "no done event for the detect job"
    deaf = [i for i, t in enumerate(tabs) if not any(j["state"] == "done" for j in t.of("job", job["id"]))]
    assert not deaf, f"pages {deaf} of 6 never heard the detect finish"
    assert any(p.get("id") == pid for t in tabs for k, p in t.seen if k == "project"), "no project event"

    # the library lists the input folder's recordings with their project
    _, lib = call("GET", "/api/library")
    row = next(r for r in lib["recordings"] if r["name"] == "fixture")
    assert row["project"]["id"] == pid and row["project"]["has_events"] and row["duration"] > 50, row
    assert store.guess_game("/x/Recordings/GTA 6/a.mp4") == "gta"
    assert store.guess_game("/x/Marvel Rivals_20260910145757.webm") == "marvel-rivals"
    assert call("PUT", f"/api/projects/{pid}", {"player": "Tunmun"})[1]["player"] == "Tunmun"

    # known moments laid down by hand, so the rest does not depend on the game's templates
    pd = store.project_dir(pid)
    ms = [{"id": 1, "start": 12.0, "end": 12.0, "kills": 1, "clip_start": 7.0, "clip_end": 16.0,
           "events": [{"t": 12.0}]},
          {"id": 2, "start": 27.5, "end": 28.4, "kills": 2, "clip_start": 22.0, "clip_end": 32.0,
           "events": [{"t": 27.5}, {"t": 28.4}]},
          {"id": 3, "start": 45.0, "end": 45.0, "kills": 1, "clip_start": 40.0, "clip_end": 49.0,
           "events": [{"t": 45.0}]}]
    store.write_json(os.path.join(pd, "events.json"), {"video": FIX, "config": {}, "moments": ms})

    # edits sit beside the detector's output and never change it
    assert call("PUT", f"/api/projects/{pid}/moments/2", {"keep": False})[0] == 200
    assert call("PUT", f"/api/projects/{pid}/moments/1", {"clip_start": 8.0, "clip_end": 15.0})[0] == 200
    got = {m["id"]: m for m in store.moments(pid)}
    assert not got[2]["keep"] and (got[1]["clip_start"], got[1]["clip_end"]) == (8.0, 15.0), got
    assert json.load(open(os.path.join(pd, "events.json")))["moments"][0]["clip_start"] == 7.0

    # Trim: the moment, the detected window (edits do not change it), every kill, where the cut goes
    _, tr = call("GET", f"/api/projects/{pid}/moments/1/trim")
    assert (tr["moment"]["clip_start"], tr["detected"]["clip_start"]) == (8.0, 7.0), tr
    assert tr["duration"] > 50 and tr["video_exists"] and len(tr["moments"]) == 3, tr
    assert sorted(t for x in tr["moments"] for t in x["kill_times"]) == [12.0, 27.5, 28.4, 45.0], tr["moments"]
    assert tr["out_dir"].startswith(os.environ["KILLCLIP_OUT"]), tr["out_dir"]
    # strip tiles: one small frame each, cached, the asked width; and a still for the composer
    t0 = time.time()
    status, jpg, _ = call("GET", f"/api/tile?path={quote(FIX)}&t=12.04&w=192", raw=True)
    assert status == 200 and jpg[:2] == b"\xff\xd8", status
    tile_path = os.path.join(store.work(), "cache", "tiles")
    cached = [os.path.join(dp, f) for dp, _, fs in os.walk(tile_path) for f in fs]
    assert len(cached) == 1 and cached[0].endswith("192-0000120.jpg"), cached
    assert Image.open(cached[0]).size[0] == 192
    assert call("GET", f"/api/tile?path={quote(FIX)}&t=12.0&w=192", raw=True)[0] == 200    # served from cache
    assert len([f for _, _, fs in os.walk(tile_path) for f in fs]) == 1
    assert call("GET", f"/api/tile?path={quote(FIX)}&t=9999&w=192", raw=True)[0] == 200    # clamped to the end
    assert call("GET", "/api/tile?path=/etc/hosts&t=1", raw=True)[0] == 403
    status, jpg, _ = call("GET", f"/api/still?path={FIX}&t=12", raw=True)
    assert status == 200 and jpg[:2] == b"\xff\xd8", status

    # montage dry run: the dropped moment's two kills are left out
    music = click_track(os.path.join(TMP, "work", "click.wav"))
    status, plan = call("POST", "/api/plan", {"projects": [pid], "music": music, "style": "clean",
                                              "beats_per_kill": 4})
    assert status == 200, plan
    assert abs(plan["tempo"] - 120) < 1.5 and plan["kills"] == 2 and plan["used"] == 2, plan

    # cut the trimmed moment, list it, and serve part of it the way a <video> element asks
    job = run_job("cut", pid, {"moments": [got[1]], "grade": "none", "fcpxml": True})
    clip = job["result"]["clips"][0]
    job_timeline = job["result"]["timeline"]
    timeline = open(job_timeline).read()          # markers come from events.json, not the page
    assert timeline.count("<marker ") == 1 and 'value="kill"' in timeline, timeline
    assert abs(media.probe(clip)["duration"] - 7.0) < 0.3, media.probe(clip)["duration"]
    _, clips = call("GET", "/api/clips")
    assert os.path.realpath(clip) in [os.path.realpath(c["path"]) for c in clips], clips
    status, part, hdr = call("GET", f"/media/file?path={quote(clip)}", headers={"Range": "bytes=0-99"}, raw=True)
    assert status == 206 and len(part) == 100 and hdr["Content-Range"].startswith("bytes 0-99/"), (status, hdr)

    # the montage render matches the plan it was shown
    job = run_job("beatsync", None, {"projects": [pid], "music": music, "style": "clean", "beats_per_kill": 4})
    r = job["result"]
    assert r["kills"] == plan["used"] and r["slots"] == len(plan["slots"]), (r, plan)
    d = media.probe(r["montage"])["duration"]
    assert abs(d - plan["length"]) < 0.3, (d, plan["length"])

    # exports: everything made, typed by where it sits; the recording itself is not listed
    _, ex = call("GET", "/api/exports")
    kinds = {os.path.realpath(i["path"]): i["type"] for i in ex["items"]}
    assert kinds.get(os.path.realpath(clip)) == "clip", kinds
    assert kinds.get(os.path.realpath(r["montage"])) == "montage", kinds
    assert kinds.get(os.path.realpath(job_timeline)) == "timeline", kinds
    assert store.export_type(os.path.join("GTA 6", "2026-11-30 Mandy Short", "Mandy Short.mp4")) == "video"

    # delete moves a made file to the Trash; a recording or a file outside the output folder is refused
    rec_dir = os.path.join(os.environ["KILLCLIP_OUT"], "Recordings", "GTA 6")
    os.makedirs(rec_dir, exist_ok=True)
    rec = os.path.join(rec_dir, "keep-me.mp4")
    open(rec, "wb").close()
    assert call("POST", "/api/trash", {"path": rec})[0] == 403 and os.path.exists(rec)
    assert call("POST", "/api/trash", {"path": FIX})[0] == 403 and os.path.exists(FIX)
    assert call("POST", "/api/trash", {"path": clip})[0] == 200
    assert not os.path.exists(clip) and os.path.exists(os.path.join(os.environ["KILLCLIP_TRASH_TO"], os.path.basename(clip)))

    # a failed job keeps its error, traceback, log file and a fix; Retry runs it again
    status, bad = call("POST", "/api/jobs", {"kind": "captions", "project": pid, "args": {"clip": FIX}})
    t0 = time.time()
    while call("GET", f"/api/jobs/{bad['id']}")[1]["job"]["state"] not in ("failed", "done") and time.time() - t0 < 60:
        time.sleep(0.3)
    _, d = call("GET", f"/api/jobs/{bad['id']}")
    j = d["job"]
    assert j["state"] == "failed" and "caption_region" in j["error"], j
    assert j["trace"] and j["hint"] and j["log_file"] and os.path.exists(j["log_file"]), j
    assert os.path.exists(os.path.join(store.work(), "jobs", bad["id"], "log.txt"))
    status, again = call("POST", f"/api/jobs/{bad['id']}/retry")
    assert status == 200 and again["id"] != bad["id"] and again["kind"] == "captions", again
    t0 = time.time()
    while call("GET", f"/api/jobs/{again['id']}")[1]["job"]["state"] in ("queued", "running") and time.time() - t0 < 60:
        time.sleep(0.3)

    # jobs survive a restart: a fresh registry reads them back, and one cut off mid-run is failed
    ghost = os.path.join(store.work(), "jobs", "20260101-000000-detect-dead")
    store.write_json(os.path.join(ghost, "job.json"), {"id": "20260101-000000-detect-dead", "kind": "detect",
                     "project": pid, "state": "running", "args": {}, "created": 1.0})
    fresh = jobs.Registry(parallel=0)
    assert fresh.get(bad["id"])["state"] == "failed" and fresh.tail(bad["id"]), "failed job not reloaded"
    dead = fresh.get("20260101-000000-detect-dead")
    assert dead["state"] == "failed" and "Interrupted" in dead["error"] and "Retry" in dead["hint"], dead

    # merge: ticking moments 1 and 3 makes one clip from the first to the last, taking 2 (between) along
    assert call("POST", f"/api/projects/{pid}/merge", {"ids": [1]})[0] == 400          # one is not a merge
    call("PUT", f"/api/projects/{pid}/moments/1", {"keep": False})                     # Split must bring this back
    status, mg = call("POST", f"/api/projects/{pid}/merge", {"ids": [1, 3]})
    assert status == 200, mg
    m = mg["moment"]
    assert len(mg["moments"]) == 1 and m["id"] == 1 and m["members"] == [1, 2, 3] and m["merged"], m
    assert (m["clip_start"], m["clip_end"], m["kills"], m["keep"]) == (8.0, 49.0, 4, True), m
    assert m["kill_times"] == [12.0, 27.5, 28.4, 45.0] and store.kept_ids(pid) == {"1", "2", "3"}, m
    _, tr = call("GET", f"/api/projects/{pid}/moments/1/trim")
    assert tr["detected"] == {"clip_start": 7.0, "clip_end": 49.0}, tr["detected"]
    # trimming the merge is the merge's own; moment 1's earlier trim is kept for Split
    call("PUT", f"/api/projects/{pid}/moments/1", {"clip_start": 9.0, "clip_end": 47.0})
    m = store.moments(pid)[0]
    assert (m["clip_start"], m["clip_end"]) == (9.0, 47.0), m
    job = run_job("cut", pid, {"moments": [m], "fcpxml": True})
    merged_clip = job["result"]["clips"][0]
    assert os.path.basename(merged_clip) == "kill_01_00012s_x4.mp4", merged_clip
    assert abs(media.probe(merged_clip)["duration"] - 38.0) < 0.3
    assert open(job["result"]["timeline"]).read().count("<marker ") == 4      # every member's kills
    _, tr = call("GET", f"/api/projects/{pid}/moments/1/trim")
    assert tr["clip"] == merged_clip, tr["clip"]                                # the merge's own cut, not moment 1's

    # the same merge as its moments only: 1 (8-15), 2 (22-32), 3 (40-49) back to back, 26 s
    assert call("PUT", f"/api/projects/{pid}/moments/1", {"merge_mode": "sideways"})[0] == 400
    assert call("PUT", f"/api/projects/{pid}/moments/1", {"merge_mode": "join"})[0] == 200
    m = store.moments(pid)[0]
    assert m["merge_mode"] == "join" and m["length"] == 26.0 and m["span"] == {"clip_start": 9.0, "clip_end": 47.0}, m
    assert [(x["id"], x["clip_start"], x["clip_end"]) for x in m["parts"]] == [(1, 8.0, 15.0), (2, 22.0, 32.0), (3, 40.0, 49.0)]
    # one moment inside it trims on its own, and only that moment's own in and out change
    _, tp = call("GET", f"/api/projects/{pid}/moments/2/trim?part=1")
    assert tp["moment"]["part_of"] == 1 and tp["moment"]["clip_start"] == 22.0 and tp["clip"] is None, tp["moment"]
    call("PUT", f"/api/projects/{pid}/moments/2", {"clip_start": 24.0, "clip_end": 30.0, "part": True})
    m = store.moments(pid)[0]
    assert m["length"] == 22.0 and m["span"]["clip_start"] == 9.0, m             # the full-recording form is untouched
    job = run_job("cut", pid, {"moments": [m], "fcpxml": True, "edl": True})
    joined = job["result"]["clips"][0]
    assert os.path.basename(joined) == "kill_01_00012s_x4_moments.mp4" and os.path.exists(merged_clip), joined
    assert abs(media.probe(joined)["duration"] - 22.0) < 0.4, media.probe(joined)["duration"]
    tl = open(job["result"]["timeline"]).read()
    assert tl.count("<asset-clip ") == 3 and tl.count("<asset ") == 1, tl      # a clip per moment, one file
    assert tl.count("<marker ") == 4, tl                                       # 12, 27.5, 28.4, 45 all inside
    assert open(os.path.join(os.path.dirname(joined), "kills.edl")).read().count("FROM CLIP NAME") == 3
    status, sp = call("POST", f"/api/projects/{pid}/moments/1/split")
    assert status == 200 and [x["id"] for x in sp["moments"]] == [1, 2, 3], sp
    back = {x["id"]: x for x in sp["moments"]}
    assert (back[1]["clip_start"], back[1]["clip_end"], back[1]["keep"], back[2]["keep"]) == (8.0, 15.0, False, False), back
    assert (back[2]["clip_start"], back[2]["clip_end"]) == (24.0, 30.0), back[2]       # its own trim, kept
    status, mg = call("POST", f"/api/projects/{pid}/merge", {"ids": [1, 3], "mode": "join"})
    assert status == 200 and mg["moment"]["merge_mode"] == "join", mg
    call("POST", f"/api/projects/{pid}/moments/1/split")
    call("PUT", f"/api/projects/{pid}/moments/2", {"clip_start": 22.0, "clip_end": 32.0})
    call("PUT", f"/api/projects/{pid}/moments/1", {"keep": True})
    assert call("POST", f"/api/projects/{pid}/moments/1/split")[0] == 400

    # a queued job can be cancelled before it starts
    status, a = call("POST", "/api/jobs", {"kind": "detect", "project": pid, "args": {}})
    status, b = call("POST", "/api/jobs", {"kind": "detect", "project": pid, "args": {}})
    assert call("DELETE", f"/api/jobs/{b['id']}")[0] == 200
    assert call("DELETE", f"/api/jobs/{a['id']}")[0] == 200
    time.sleep(1)
    assert call("GET", f"/api/jobs/{b['id']}")[1]["job"]["state"] == "cancelled"

    # Clear finished forgets done, failed and cancelled jobs, and only those
    t0 = time.time()
    while any(j["state"] in ("queued", "running") for j in call("GET", "/api/jobs")[1]) and time.time() - t0 < 120:
        time.sleep(0.5)
    _, c = call("DELETE", "/api/jobs")
    assert c["cleared"] >= 5 and call("GET", "/api/jobs")[1] == [], c
    assert not os.path.exists(os.path.join(store.work(), "jobs", bad["id"]))

    print("OK: web checks passed;", TMP)


if __name__ == "__main__":
    main()
