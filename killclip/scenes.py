"""What is on screen, every few seconds, read by a local vision model.

Subtitles say what is said and sound says how loud it is; neither knows that the player is staring at
the pause map, that a cutscene is playing, or that the run just ended on WASTED. A vision model does.
Frames every `step` seconds are tiled 16 to a sprite (a 4x4 grid, each tile labelled with its number
and time) and the model returns, per frame, a scene type and a few words on what is happening.

Chosen by a test on 7 sprites of a GTA recording against a frame-by-frame answer key (2026-12-03):
Gemma 4 26B-A4B named the scene type right 95% of the time and placed clips best, where Qwen3-VL 8B,
Qwen3.6 35B-A3B and MiniCPM-V 4.7 got 83-87%. It caught WASTED in 20 of 20 test sprites with the
screen in any grid position. Its "is this worth posting" judgement of a sprite was poor, so the labels
feed the virality score as evidence; reading only a conversation's subtitles it judges well, and
rate() asks it that.

The model runs in a separate environment (.venv-vlm, mlx-vlm on Apple silicon) as a child process
(killclip/scenes_vlm.py), started early so it reads while the subtitles are OCRed: about 9 s a
sprite, so an hour of recording takes about 7 minutes. No vision environment or model: this step is
skipped and everything else works as before.
"""
import json
import logging
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from . import grade, paths, progress

log = logging.getLogger("killclip.scenes")

DEFAULT_MODEL = "mlx-community/gemma-4-26B-A4B-it-qat-OptiQ-4bit"
STEP = 5.0
PER_SPRITE = 16
TILE_W, TILE_H = 320, 180
MENU = ("menu", "map", "loading")          # not gameplay worth showing
DEATH_LEAD = 20.0                          # seconds before a WASTED screen that belong to it
SCREENS = ("gameplay", "cutscene", "menu", "map", "phone", "loading", "death_screen")


def vlm_python():
    p = os.environ.get("KILLCLIP_VLM_PYTHON") or os.path.join(paths.home(), ".venv-vlm", "bin", "python")
    return p if os.path.exists(p) else None


def model_cached(model):
    hub = os.environ.get("HF_HUB_CACHE") or os.path.join(os.path.expanduser("~"), ".cache", "huggingface", "hub")
    return os.path.isdir(os.path.join(hub, "models--" + model.replace("/", "--")))


def available(model=DEFAULT_MODEL):
    """The vision step can run: its environment exists and the model is downloaded (never fetched here)."""
    return bool(vlm_python()) and model_cached(model)


def _grab(video, t, out, vf):
    if not os.path.exists(out):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                        "-vf", vf, "-q:v", "4", out], check=False)
    return out


def build_sprites(video, info, folder, step=STEP, start=0.0, end=None, workers=8):
    """Frames every `step` seconds, tone-mapped for viewing, tiled 16 to a labelled sprite."""
    from PIL import Image, ImageDraw, ImageFont
    end = min(end if end is not None else info["duration"], info["duration"] - 0.5)
    times, t = [], max(0.0, start)
    while t <= end:
        times.append(round(t, 1))
        t += step
    os.makedirs(os.path.join(folder, "frames"), exist_ok=True)
    vf = f"scale={TILE_W}:-2:flags=fast_bilinear," + grade.filters(info, "natural") + "null"
    with ThreadPoolExecutor(workers) as ex:
        frames = list(ex.map(lambda t: _grab(video, t, os.path.join(folder, "frames", f"{int(t * 10):07d}.jpg"), vf), times))
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Menlo.ttc", 16)
    except OSError:
        font = ImageFont.load_default()
    sprites = []
    for k in range(0, len(times), PER_SPRITE):
        chunk = list(zip(times[k:k + PER_SPRITE], frames[k:k + PER_SPRITE]))
        img = Image.new("RGB", (4 * TILE_W, 4 * TILE_H))
        d = ImageDraw.Draw(img)
        for i, (t, p) in enumerate(chunk):
            x, y = (i % 4) * TILE_W, (i // 4) * TILE_H
            try:
                img.paste(Image.open(p).convert("RGB").resize((TILE_W, TILE_H)), (x, y))
            except (OSError, ValueError):
                pass                                   # a missing frame stays black
            lab = f"{i + 1} {int(t // 60):02d}:{int(t % 60):02d}"
            d.rectangle([x, y, x + 9 * len(lab) + 6, y + 20], fill=(0, 0, 0))
            d.text((x + 3, y + 1), lab, fill=(255, 230, 0), font=font)
        path = os.path.join(folder, f"sprite-{k // PER_SPRITE:03d}.jpg")
        img.save(path, quality=85)
        sprites.append({"path": path, "times": [t for t, _ in chunk]})
    return sprites


def start(video, info, folder, model=DEFAULT_MODEL, step=STEP):
    """Build the sprites and start the model reading them in the background. Returns a handle for
    collect(), or None when the vision step cannot run."""
    py = vlm_python()
    if not py or not model_cached(model):
        log.info("scenes: skipped (vision environment or %s not available)", model)
        return None
    t0 = time.time()
    sprites = build_sprites(video, info, folder, step)
    spec = os.path.join(folder, "spec.json")
    out = os.path.join(folder, "labels.jsonl")
    with open(spec, "w") as f:
        json.dump({"model": model, "sprites": sprites}, f)
    errlog = open(os.path.join(folder, "vlm.log"), "w")
    runner = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scenes_vlm.py")
    proc = subprocess.Popen([py, runner, spec, out], stdout=errlog, stderr=subprocess.STDOUT, cwd=folder)
    log.info("scenes: %d sprites built in %.0fs, %s reading them", len(sprites), time.time() - t0, model.split("/")[-1])
    return {"proc": proc, "out": out, "total": len(sprites), "log": errlog, "t0": t0}


def collect(handle, timeout=3600):
    """Wait for the model, reporting progress, and return [{t, scene, what}] in time order."""
    if not handle:
        return []
    t0, done = time.time(), 0
    while handle["proc"].poll() is None and time.time() - t0 < timeout:
        try:
            with open(handle["out"]) as f:
                done = sum(1 for line in f if '"frames"' in line)
        except OSError:
            pass
        progress.step("scenes", done, handle["total"])
        time.sleep(2)
    if handle["proc"].poll() is None:
        handle["proc"].kill()
        log.warning("scenes: the vision model did not finish in %ds; using what it read", timeout)
    handle["log"].close()
    labels = []
    try:
        with open(handle["out"]) as f:
            for line in f:
                labels += json.loads(line).get("frames", [])
    except OSError:
        log.warning("scenes: no output from the vision model")
    labels.sort(key=lambda x: x["t"])
    counts = {s: sum(x["scene"] == s for x in labels) for s in SCREENS}
    log.info("scenes: %d frames labelled in %.0fs: %s", len(labels), time.time() - handle.get("t0", t0),
             ", ".join(f"{k} {v}" for k, v in counts.items() if v))
    return labels


def rate(convs, folder, model=DEFAULT_MODEL, timeout=900):
    """Rate conversations 1-10 for how well they would work as a Short, reading only their subtitles.
    convs: [{"key", "lines"}]. Returns {key: (rating, why)}; empty when the model cannot run.

    Tested 2026-12-03 on 65 conversations from two recordings with answer keys: Gemma 4 put a known-good
    conversation above another one 91% of the time on the Mandy recording and 64% on a 55-minute one,
    at 0.7 s a conversation; Qwen3.6 35B-A3B did no better, and averaging the two did not help."""
    py = vlm_python()
    if not convs or not py or not model_cached(model):
        return {}
    os.makedirs(folder, exist_ok=True)
    spec, out = os.path.join(folder, "rate-spec.json"), os.path.join(folder, "ratings.jsonl")
    with open(spec, "w") as f:
        json.dump({"model": model, "texts": convs}, f)
    runner = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scenes_vlm.py")
    t0 = time.time()
    with open(os.path.join(folder, "rate.log"), "w") as errlog:
        proc = subprocess.Popen([py, runner, spec, out], stdout=errlog, stderr=subprocess.STDOUT, cwd=folder)
        while proc.poll() is None and time.time() - t0 < timeout:
            try:
                with open(out) as f:
                    progress.step("rating", sum(1 for _ in f), len(convs))
            except OSError:
                pass
            time.sleep(1)
        if proc.poll() is None:
            proc.kill()
    got = {}
    try:
        with open(out) as f:
            for line in f:
                r = json.loads(line)
                if "key" in r and r.get("rating"):
                    got[r["key"]] = (float(r["rating"]), r.get("why", ""))
    except OSError:
        pass
    log.info("rating: %d of %d conversations rated in %.0fs", len(got), len(convs), time.time() - t0)
    return got


def deaths(labels):
    """Seconds where a death or arrest screen (WASTED/BUSTED) starts: the first of each run of them."""
    out, prev = [], None
    for x in labels:
        if x["scene"] == "death_screen":
            if prev is None or x["t"] - prev > STEP * 3:
                out.append(x["t"])
            prev = x["t"]
    return out


def death_events(labels):
    """A moment for each WASTED/BUSTED: the DEATH_LEAD seconds that led to it and the screen itself. It
    merges with the gunfire or chase around it like any sound moment, so a shootout and the death that
    ends it become one clip with its payoff (12 s left a 9 s gap to the shootout on the test recording)."""
    return [{"t": max(0.0, t - DEATH_LEAD), "end": t + 2.0, "kills": 0, "victims": [], "source": "scenes",
             "score": 1.0, "label": "wasted"} for t in deaths(labels)]


def annotate(ms, labels, duration):
    """Give each moment what the screen showed inside its clip window: counts per scene type
    (`screen`), a few words on what happens (`summary`), and whether it ends on WASTED/BUSTED, in which
    case the clip is extended to show the screen."""
    if not labels:
        return ms
    dead = deaths(labels)
    for m in ms:
        a, b = m["clip_start"], m["clip_end"]
        for t in dead:                                   # the death screen just after the clip: include it
            if b - 1.0 <= t <= b + 8.0:
                m["clip_end"] = b = min(duration, t + 2.5)
        inside = [x for x in labels if a - STEP / 2 <= x["t"] <= b]
        m["screen"] = {s: sum(x["scene"] == s for x in inside) for s in SCREENS}
        whats = []
        for x in inside:
            w = x["what"].strip().rstrip(".")
            if w and w.lower() not in {v.lower() for v in whats}:
                whats.append(w)
        m["summary"] = whats[:4]
        if any(a <= t <= b for t in dead) and "wasted" not in m.get("labels", []):
            m.setdefault("labels", []).append("wasted")
    return ms
