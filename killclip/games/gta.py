"""Grand Theft Auto: finding moments without a kill feed.

Marvel Rivals and Battlefield print the event on screen, so those modules read it. GTA never does:
its HUD carries *state* (a wanted level, a mission banner, a health bar), not events. So this module
listens, and reads. A sound tagger scores every second of the recording for gunfire, explosions,
crashes, sirens and screams, each judged against its own usual level in that recording, and the
peaks become moments (an hour of audio in well under a minute). And the game's own subtitles are
read across the whole recording (about 5.5 minutes an hour, eight samples at a time) and every
conversation becomes a moment of its own (killclip.dialogue): sound alone missed every cutscene
and every conversation, which is most of what makes a GTA clip worth posting.

It therefore has no Detector and no per-frame scan: it exposes `candidates()`, which detect.scan()
uses in place of the frame loop. The events it returns carry a `label` ("gunfire + sirens") and an
`end`, and go through the same moments, cut, EDL and montage path as any other game.

`sound_weights` says how much each sound means here: an explosion or gunfire is almost always worth
a clip, an engine revving on its own rarely is.
"""
import logging
import os

from .. import sound

log = logging.getLogger("killclip.games.gta")

DEFAULTS = {
    "sound_threshold": 0.3,      # how strong a sound must be, relative to this recording, to count
    "sound_merge": 10.0,         # sounds this close are one moment
    "sound_extend_gap": 45.0,    # how long sirens may keep an incident open after the shooting stops
    "sound_limit": None,         # keep only the N strongest moments (None: all above threshold)
    "sound_weights": {"gunfire": 1.0, "explosion": 1.0, "crash": 0.9,
                      "siren": 0.8, "engine": 0.4, "scream": 0.8},
    "caption_region": [0.18, 0.845, 0.82, 0.935],   # the strip GTA prints dialogue in
    "caption_step": 0.5,
    "dialogue": True,            # find conversations in the game's subtitles (killclip.dialogue)
    "dialogue_step": 1.0,        # one subtitle sample a second: a line stays up for two or more
    "caption_workers": 8,        # subtitle samples read at once
    "scenes": True,              # label what is on screen every scene_step s with a local vision model
    "scene_step": 5.0,           # (killclip.scenes; skipped when .venv-vlm or the model is missing)
    "clip_pre": 6.0,
    "clip_post": 4.0,
    "merge_gap": 8.0,
}
TEMPLATE_KEYS = ()


def regions(cfg):
    """No frame scanning: everything comes from the audio."""
    return {}


def candidates(video, cfg, info):
    """Moments as events, in time order: sound moments, and (dialogue on) every conversation read from
    the game's subtitles, which detect.moments keeps whole. The subtitles are also returned to the
    caller through cfg["_subtitles"], so a job can save them beside the project."""
    events = []
    # the vision model reads what is on screen in its own process while sound and subtitles are read here
    looking = None
    if cfg.get("scenes", True):
        import hashlib
        from .. import paths, scenes
        folder = os.path.join(paths.work(), "cache", "scenes", hashlib.sha1(os.path.realpath(video).encode()).hexdigest()[:12])
        looking = scenes.start(video, info, folder, cfg.get("scene_model", scenes.DEFAULT_MODEL), cfg.get("scene_step", scenes.STEP))
    heard = sound.listen(video)
    if heard:
        found = sound.moments(heard, weights=cfg["sound_weights"], threshold=cfg["sound_threshold"],
                              merge=cfg["sound_merge"], limit=cfg["sound_limit"],
                              extend_gap=cfg["sound_extend_gap"])
        for m in sorted(found, key=lambda m: m["t"]):
            events.append({"t": round(m["t"], 2), "end": round(m["end"], 2), "kills": 1, "victims": [],
                           "source": "sound", "score": round(m["score"], 3), "label": m["label"]})
            log.info("moment %8.2fs-%.2fs  %.2f  %s", m["t"], m["end"], m["score"], m["label"])
        log.info("sound: %d moments", len(events))
    else:
        log.warning("no audio in %s", video)
    if cfg.get("dialogue", True) and cfg.get("caption_region"):
        from .. import captions, dialogue, ocr
        ocr.require()
        samples = captions.read(video, cfg["caption_region"], cfg.get("dialogue_step", 1.0), cfg.get("calib_height"),
                                workers=cfg.get("caption_workers", 8))
        cues = captions.cues(samples, cfg.get("dialogue_step", 1.0))
        cfg["_subtitles"] = cues
        log.info("subtitles: %d lines", len(cues))
        events += dialogue.events(cues, info["duration"], cfg.get("dialogue_cfg"))
    if looking:
        from .. import scenes
        labels = scenes.collect(looking)
        cfg["_scenes"] = labels                  # detect.moments annotates every moment with them
        events += scenes.death_events(labels)
        # then the same model rates each conversation from its subtitles: is it funny, sharp, dramatic?
        talk = [e for e in events if e.get("kind") == "dialogue"]
        rated = scenes.rate([{"key": str(i), "lines": e["lines"]} for i, e in enumerate(talk)],
                            os.path.dirname(looking["out"]), cfg.get("scene_model", scenes.DEFAULT_MODEL))
        for i, e in enumerate(talk):
            if str(i) in rated:
                e["wit"], e["wit_why"] = rated[str(i)]
    return events
