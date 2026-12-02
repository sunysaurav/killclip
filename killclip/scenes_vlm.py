"""Read scene sprites with a local vision model, or rate conversations with it. Runs in the vision
environment (.venv-vlm), not the app's: `python scenes_vlm.py <spec.json> <out.jsonl>`.

spec: {"model": repo, "sprites": [{"path", "times": [16 seconds]}]}
out:  one line per sprite as it is read: {"i", "seconds", "frames": [{"t", "scene", "what"}]}, then {"done": true}.
spec: {"model": repo, "texts": [{"key", "lines": [[start, end, text]]}]}
out:  one line per conversation: {"key", "rating": 1-10, "why"}, then {"done": true}.
Imports nothing from killclip, so the vision environment needs only mlx-vlm.
"""
import json
import re
import sys
import time

SCENES = ("gameplay", "cutscene", "menu", "map", "phone", "loading", "death_screen")
PROMPT = """This image is a grid of 16 numbered frames from GTA 6 console gameplay, 5 seconds apart, left to right, top to bottom. Each tile's yellow label is its number and time.
Return only JSON: {"frames": [16 objects {"n": number, "scene": one of gameplay (the player is in control of the character)|cutscene (a cinematic scene: no HUD at all, often letterboxed)|menu|map (the map filling the whole screen, usually with a menu down the left)|phone|loading|death_screen (the big WASTED or BUSTED text GTA shows when the player dies or is arrested), "what": what is happening in at most 8 words}]}"""


def parse(text, times):
    m = re.search(r"\{.*\}", re.sub(r"<think>.*?</think>", "", text, flags=re.S), re.S)
    try:
        frames = json.loads(m.group(0)).get("frames", []) if m else []
    except ValueError:
        frames = []
    out = []
    for f in frames:
        try:
            n = int(f.get("n"))
        except (TypeError, ValueError):
            continue
        if 1 <= n <= len(times):
            scene = str(f.get("scene", "")).lower().strip()
            out.append({"t": times[n - 1], "scene": scene if scene in SCENES else "gameplay",
                        "what": str(f.get("what", ""))[:80]})
    return out


RATE = """These are the subtitles of one scene from a GTA 6 playthrough, recorded with no commentary.
Rate how well this scene would work on its own as a funny or dramatic YouTube Short, from 1 to 10:
10 = hilarious, savage, flirty or shocking lines people would quote and share; 5 = mildly amusing or tense; 1 = mundane small talk, directions, or garbled text.
Reply with only JSON: {"rating": number, "why": "at most 8 words"}
Subtitles:
"""


def rating(text):
    """The rating and reason from a reply, even one cut off before its closing brace."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    r = re.search(r'"rating"\s*:\s*([0-9]+(?:\.[0-9]+)?)', text)
    w = re.search(r'"why"\s*:\s*"([^"]*)', text)
    return (min(10.0, float(r.group(1))) if r else 0.0), (w.group(1)[:80] if w else "")


def rate(model, proc, cfg, texts, f):
    from mlx_vlm import generate
    from mlx_vlm.prompt_utils import apply_chat_template
    for c in texts:
        a0 = c["lines"][0][0]
        body = "\n".join(f"[{int((a - a0) // 60):02d}:{int((a - a0) % 60):02d}] {t}" for a, _, t in c["lines"][:40])
        try:
            prompt = apply_chat_template(proc, cfg, RATE + body, num_images=0, enable_thinking=False)
        except TypeError:
            prompt = apply_chat_template(proc, cfg, RATE + body, num_images=0)
        try:
            r = generate(model, proc, prompt, max_tokens=120, temperature=0.0, verbose=False)
            score, why = rating(r.text if hasattr(r, "text") else str(r))
        except Exception as e:
            score, why = 0.0, "error: " + str(e)[:60]
        f.write(json.dumps({"key": c["key"], "rating": score, "why": why}) + "\n")
        f.flush()


def main(spec_path, out_path):
    from mlx_vlm import generate, load
    from mlx_vlm.prompt_utils import apply_chat_template
    from mlx_vlm.utils import load_config
    spec = json.load(open(spec_path))
    model, proc = load(spec["model"])
    cfg = load_config(spec["model"])
    if spec.get("texts"):
        with open(out_path, "w") as f:
            rate(model, proc, cfg, spec["texts"], f)
            f.write(json.dumps({"done": True}) + "\n")
        return
    prompt = apply_chat_template(proc, cfg, PROMPT, num_images=1)
    with open(out_path, "w") as f:
        for i, s in enumerate(spec["sprites"]):
            t0 = time.time()
            try:
                r = generate(model, proc, prompt, image=[s["path"]], max_tokens=1000, temperature=0.0, verbose=False)
                frames = parse(r.text if hasattr(r, "text") else str(r), s["times"])
            except Exception as e:                 # one unreadable sprite is never worth the whole pass
                frames, err = [], str(e)[:200]
                f.write(json.dumps({"i": i, "error": err}) + "\n")
            f.write(json.dumps({"i": i, "seconds": round(time.time() - t0, 1), "frames": frames}) + "\n")
            f.flush()
        f.write(json.dumps({"done": True}) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
