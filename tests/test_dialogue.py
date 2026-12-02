"""Conversations from subtitles, how they become moments, and how edits survive a re-detect.
No video needed. Run: .venv/bin/python tests/test_dialogue.py"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from killclip import detect, dialogue  # noqa: E402
from killclip.web import store  # noqa: E402


def main():
    # junk from OCR and HUD text is not dialogue; real lines, slang and inflections are
    for junk in ("Ne aX", "we os", "RANGE", "DISCOVERED", "e ag re", "il anta"):
        assert not dialogue.is_line(junk), junk
    for line in ("Swiping my way to success.", "Yo, you next level stupid, ain't you?",
                 "Fuck you, motherfucker, told your ass my car is fucked up!", "Uh... where you going?",
                 "They take you to nice places, they foot the bill."):
        assert dialogue.is_line(line), line

    cues = [(10.0, 12.0, "RANGE"),                                  # HUD text alone: dropped
            (100.0, 102.0, "Hey Cal. What's happening?"),
            (103.0, 105.0, "Swiping my way to success."),
            (106.0, 107.0, "Okay."),                                  # a short reply inside a conversation: kept
            (130.0, 132.0, "Yo, you next level stupid, ain't you?"),  # one line, four real words: its own moment
            (200.0, 201.0, "Jason?")]                                 # one word on its own: dropped
    ev = dialogue.events(cues, 600.0)
    assert [(e["t"], e["end"], len(e["lines"])) for e in ev] == [(100.0, 107.0, 3), (130.0, 132.0, 1)], ev
    assert ev[0]["quote"] == "Hey Cal. What's happening?" and ev[0]["kind"] == "dialogue", ev[0]

    # a long conversation splits at its longest pauses into pieces of at most max_len
    long_conv = [(i * 4.0, i * 4.0 + 3.0, "This is a real line of dialogue") for i in range(40)]
    long_conv[20] = (80.0 + 6.0, 89.0, "And after a pause it carries on")      # a 3 s pause at 83-86
    pieces = dialogue.split_long(sorted(long_conv), max_len=90)
    assert len(pieces) >= 2 and all(p[-1][1] - p[0][0] <= 90 for p in pieces), [(p[0][0], p[-1][1]) for p in pieces]

    # moments: the conversation stays whole with its small pad; gunfire inside it joins it, gunfire
    # elsewhere stays its own moment with the usual lead-in
    cfg = {"merge_gap": 8.0, "clip_pre": 6.0, "clip_post": 4.0}
    sound = [{"t": 104.0, "end": 105.0, "kills": 1, "victims": [], "source": "sound", "label": "gunfire", "score": 0.9},
             {"t": 300.0, "end": 302.0, "kills": 1, "victims": [], "source": "sound", "label": "a crash", "score": 0.5}]
    ms = detect.moments(ev + sound, cfg, 600.0)
    assert [m["id"] for m in ms] == [1, 2, 3], ms
    talk, solo, crash = ms
    # a 7 s exchange around one gunshot: the gunshot's window (11 s) is longer, so the exchange joins it
    # and the clip keeps the whole shot instead of shrinking to the lines
    assert (talk["clip_start"], talk["clip_end"]) == (98.0, 109.0), talk
    assert talk["labels"] == ["dialogue", "gunfire"] and talk["kills"] == 1 and len(talk["lines"]) == 3, talk
    # a long argument with a gunshot inside: the argument hosts it and keeps its edges on its lines
    argue = dialogue.events([(200.0 + 3 * i, 202.0 + 3 * i, f"This is a real line of dialogue {w}")
                             for i, w in enumerate("one two three four five six seven eight nine ten".split())], 600.0)
    shot = [{"t": 212.0, "end": 213.0, "kills": 1, "victims": [], "source": "sound", "label": "gunfire", "score": 0.9}]
    (arg,) = detect.moments(argue + shot, cfg, 600.0)
    assert arg["kind"] == "dialogue" and (arg["clip_start"], arg["clip_end"]) == (199.0, 230.0), arg
    assert arg["labels"] == ["dialogue", "gunfire"] and arg["kills"] == 1, arg
    assert solo["labels"] == ["dialogue"] and (solo["clip_start"], solo["clip_end"]) == (126.0, 134.0), solo   # a lone line: 4 s before, 2 after
    assert (crash["clip_start"], crash["clip_end"]) == (294.0, 306.0) and crash["labels"] == ["a crash"], crash

    # a shout during a long chase joins the chase, which keeps its lines
    chase = [{"t": 400.0, "end": 460.0, "kills": 1, "victims": [], "source": "sound", "label": "sirens", "score": 0.8}]
    shout = dialogue.events([(420.0, 422.0, "You're hurting me! Stop it right now!")], 600.0)
    ms = detect.moments(chase + shout, cfg, 600.0)
    assert len(ms) == 1 and ms[0]["kind"] == "action" and ms[0]["labels"] == ["dialogue", "sirens"], ms
    assert ms[0]["quote"] == "You're hurting me! Stop it right now!" and len(ms[0]["lines"]) == 1, ms[0]

    # a re-detect renumbers moments: edits follow the moment covering the same time
    old = [{"id": 1, "clip_start": 10, "clip_end": 20}, {"id": 2, "clip_start": 30, "clip_end": 40},
           {"id": 3, "clip_start": 50, "clip_end": 60}, {"id": 4, "clip_start": 70, "clip_end": 80},
           {"id": 5, "clip_start": 900, "clip_end": 910}]
    new = [{"id": 1, "clip_start": 0, "clip_end": 5}, {"id": 2, "clip_start": 12, "clip_end": 22},
           {"id": 3, "clip_start": 31, "clip_end": 39}, {"id": 4, "clip_start": 52, "clip_end": 61},
           {"id": 5, "clip_start": 69, "clip_end": 79}]
    edits = {"1": {"keep": False}, "2": {"clip_start": 31.5, "clip_end": 38.0},
             "3": {"merged": [3, 4], "merged_start": 50, "merged_end": 80, "merge_mode": "join", "keep": True,
                   "keep_before_merge": False},
             "5": {"keep": False}}                                    # gone in the new run: dropped
    got = store.remap_edits(old, new, edits)
    assert got == {"2": {"keep": False}, "3": {"clip_start": 31.5, "clip_end": 38.0},
                   "4": {"merged": [4, 5], "merged_start": 50, "merged_end": 80, "merge_mode": "join", "keep": True,
                         "keep_before_merge": False}}, got

    print("OK: dialogue checks passed")


if __name__ == "__main__":
    main()
