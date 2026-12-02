"""Scene labels, WASTED moments and the virality score, without running any model.

    python tests/test_scenes.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from killclip import detect, scenes, scenes_vlm, virality  # noqa: E402


def labels(spec):
    """'GGGDDG' from t=0 every 5 s: G gameplay, C cutscene, M map, D death_screen."""
    names = {"G": "gameplay", "C": "cutscene", "M": "map", "D": "death_screen", "P": "phone"}
    return [{"t": 5.0 * i, "scene": names[c], "what": f"frame {i}"} for i, c in enumerate(spec)]


def main():
    # a model's reply, whole, wrapped in a thought, or cut off before its closing brace
    assert scenes_vlm.rating('{"rating": 7, "why": "Savage insults."}') == (7.0, "Savage insults.")
    assert scenes_vlm.rating('<think>hmm</think>```json\n{"rating": 8.5, "why": "flirty"') == (8.5, "flirty")
    assert scenes_vlm.rating("no idea") == (0.0, "")
    assert scenes_vlm.rating('{"rating": 40}')[0] == 10.0

    # sprite replies: unknown scene types become gameplay, out-of-range frame numbers are dropped
    got = scenes_vlm.parse('{"frames": [{"n": 1, "scene": "Cutscene", "what": "a"}, {"n": 2, "scene": "lobby"},'
                           ' {"n": 9, "scene": "map"}]}', [10.0, 15.0])
    assert [(x["t"], x["scene"]) for x in got] == [(10.0, "cutscene"), (15.0, "gameplay")], got

    # one WASTED run is one death, at its first frame; a second one later is another
    lab = labels("GGGGDDGGGGGGGGDG")
    assert scenes.deaths(lab) == [20.0, 70.0]
    ev = scenes.death_events(lab)
    assert ev[0]["t"] == 0.0 and ev[0]["end"] == 22.0 and ev[0]["label"] == "wasted"
    assert ev[1]["t"] == 70.0 - scenes.DEATH_LEAD

    # a shootout that stops just before WASTED: the clip is extended to show the screen
    lab = labels("G" * 12 + "D" + "G" * 7)                       # WASTED at 60 s
    gunfire = [{"t": 40.0, "end": 52.0, "kills": 0, "victims": [], "source": "sound", "score": 0.9,
                "label": "gunfire"}]
    cfg = {"merge_gap": 4.0, "clip_pre": 3.0, "clip_post": 3.0, "_scenes": lab}
    (m,) = detect.moments(gunfire, cfg, 100.0)
    assert m["clip_end"] == 62.5 and "wasted" in m["labels"], m
    assert m["screen"]["death_screen"] == 1 and m["screen"]["gameplay"] >= 4, m["screen"]

    # the WASTED moment itself merges with gunfire that ends within DEATH_LEAD of it
    (m,) = detect.moments(gunfire + scenes.death_events(lab), cfg, 100.0)
    assert m["clip_start"] == 37.0 and "wasted" in m["labels"] and m["sources"] == ["scenes", "sound"], m

    # virality: a sharp conversation beats a lone crash; the pause map sinks a moment
    talk = {"clip_start": 0.0, "clip_end": 30.0, "labels": ["dialogue"],
            "lines": [[1.0, 3.0, "You next level stupid, ain't you?"], [5.0, 7.0, "Get out of my car!"],
                      [9.0, 11.0, "Please, don't shoot me!"], [14.0, 16.0, "Shut the fuck up."]],
            "screen": {"gameplay": 6}}
    crash = {"clip_start": 0.0, "clip_end": 12.0, "labels": ["a crash"], "sound_score": 0.7,
             "screen": {"gameplay": 2}}
    t, c = virality.score(talk), virality.score(crash)
    assert t["score"] > 40 > c["score"], (t, c)
    assert "only crash, scream or engine noise" in c["reasons"]
    on_map = dict(talk, screen={"map": 5, "gameplay": 1})
    assert virality.score(on_map)["score"] < 0.2 * t["score"]

    # the model's rating moves the score; with none, its weight goes to the dialogue part
    funny, dull = virality.score(dict(talk, wit=9, wit_why="Savage road rage.")), virality.score(dict(talk, wit=1))
    assert funny["score"] > t["score"] > dull["score"], (funny, t, dull)
    assert funny["reasons"][0] == "Savage road rage", funny["reasons"]
    assert abs(sum(virality.WEIGHTS.values()) - 1.0) < 1e-9

    # WASTED is a payoff
    shoot = {"clip_start": 0.0, "clip_end": 25.0, "labels": ["gunfire"], "sound_score": 0.8, "kill_times": [5.0, 20.0],
             "screen": {"gameplay": 5}}
    assert virality.score(dict(shoot, labels=["gunfire", "wasted"]))["score"] > virality.score(shoot)["score"]
    print("OK: scene and virality checks passed")


if __name__ == "__main__":
    main()
