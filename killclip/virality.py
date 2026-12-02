"""How likely a moment is to work as a Short: a 0-100 score in seven parts, with reasons.

The parts, each 0-1:
  dialogue  how much is said and how sharp it is (lines, density, insults/flirting/shouting, quotable lines)
  wit       a local model's 1-10 for the lines themselves: funny, savage, flirty, dramatic (scenes.rate)
  action    sustained gunfire, explosions, sirens (a single crash or club noise counts for little); WASTED
  payoff    does it end on something: WASTED/BUSTED, a punchy last line, the action peaking at the end
  hook      does the first few seconds grab: a sharp first line, or the action starting at once
  story     a cutscene
  pacing    fits a Short: 15-60 s best, long and very short clips lose

(the seven are weighted, WEIGHTS; with no rating the wit weight goes to dialogue), then penalties for
what never makes a Short: mostly menus/map/loading screens, club noise with no
talk, OCR gibberish. The weights were set by hand against two answer keys (a 55-minute GTA recording
reviewed frame by frame, and the Mandy recording whose best moments were posted) and are meant to be
re-fitted from the user's own keeps and drops later. A vision model's opinion of the *pictures* is
not used (in the 2026-12-03 test every model rated the pause map a 6 or more); its rating of the
*lines* is, as the wit part.
"""
import re

# wit 0.14 was the best of 0-0.20 on the two answer keys (2026-12-03): good moments in the top 10, 7/12 and 8/8
WEIGHTS = {"dialogue": 0.21, "wit": 0.14, "action": 0.22, "payoff": 0.13, "hook": 0.08, "story": 0.09, "pacing": 0.13}

# words that make a line worth hearing in a clip: insults, swearing, flirting, threats, pleading
SPICE = set("""fuck fucking fucked fuckin motherfucker shit bitch ass asshole damn dick stupid idiot dumb moron clown trash
loser worm freak hell crazy psycho hot sexy baby babe honey sweetie girl woman ladies titties kiss marry married love
date catch stud money rent cash kill killed die dead jail cops cop police gun shoot please stop help sorry jesus
god whoa wow oops goddamn lowlife bro dude""".split())


def _words(text):
    return re.findall(r"[a-z']+", text.lower().replace("’", "'"))


def _spicy(text):
    ws = _words(text)
    return bool(text.rstrip().endswith(("!", "?"))) or any(w.strip("'") in SPICE for w in ws)


def _short(text):
    return 2 <= len(_words(text)) <= 9


def score(m):
    """m: a moment row (killclip.web.store) or a detector moment. Returns {score, parts, reasons}."""
    a, b = float(m["clip_start"]), float(m["clip_end"])
    length = float(m.get("length") or (b - a))
    lines = [ln for ln in (m.get("lines") or []) if ln and ln[2]]
    labels = [str(x) for x in (m.get("labels") or [])]
    screen = m.get("screen") or {}
    shown = sum(screen.values()) or 0
    wasted = "wasted" in labels
    sound = float(m.get("sound_score") or 0.0)
    reasons, parts = [], {}

    # dialogue
    n = len(lines)
    if n:
        spice = sum(_spicy(t) for _, _, t in lines) / n
        quotable = sum(_short(t) for _, _, t in lines) / n
        density = min(1.0, n / max(length, 1.0) * 60 / 15)
        parts["dialogue"] = 0.35 * min(1.0, n / 10) + 0.15 * density + 0.35 * spice + 0.15 * quotable
        reasons.append(f"{n} line{'s' if n > 1 else ''} of dialogue" + (", sharp" if spice >= 0.4 else ""))
    else:
        parts["dialogue"] = 0.0

    # wit: a local model's 1-10 for how funny, sharp or dramatic the lines are (killclip.scenes.rate)
    wit = float(m.get("wit") or 0.0)
    weights = dict(WEIGHTS)
    if n and wit:
        parts["wit"] = max(0.0, min(1.0, (wit - 1) / 8))
        if wit >= 7 and m.get("wit_why"):
            reasons.insert(0, m["wit_why"].rstrip("."))
    else:                      # nothing rated (no model, or no lines): its weight goes to the dialogue part
        parts["wit"] = 0.0
        weights["dialogue"] += weights.pop("wit")

    # action
    noisy = [x for x in labels if x not in ("dialogue", "wasted")]
    strong = any(k in x for x in noisy for k in ("gunfire", "explosion", "siren"))
    parts["action"] = sound * (1.0 if strong else 0.35) if noisy else 0.0
    if wasted:
        parts["action"] = max(parts["action"], 0.9)
    if strong and sound >= 0.6:
        reasons.append("sustained " + ", ".join(sorted({k for x in noisy for k in ("gunfire", "explosions", "sirens")
                                                         if k.rstrip("s") in x})))

    # payoff
    pay = 0.0
    if wasted:
        pay = 1.0
        reasons.append("ends on WASTED")
    if lines:
        last = lines[-1][2]
        pay = max(pay, 0.8 if (_short(last) and _spicy(last)) else 0.4)
    kills = [t for t in (m.get("kill_times") or []) if t is not None]
    if strong and kills and b - max(kills) <= 6:
        pay = max(pay, 0.6)
    parts["payoff"] = pay

    # hook
    hook = 0.0
    if lines and lines[0][0] - a <= 4.0:
        hook = 1.0 if _spicy(lines[0][2]) and _short(lines[0][2]) else 0.6
        if hook == 1.0:
            reasons.append(f"opens on “{lines[0][2][:40]}”")
    if strong and kills and min(kills) - a <= 4.0:
        hook = max(hook, 0.8)
    parts["hook"] = hook

    # story
    cut = (screen.get("cutscene", 0) / shown) if shown else 0.0
    parts["story"] = min(1.0, cut * 2)
    if cut >= 0.3:
        reasons.append("cutscene")

    # pacing
    if length < 8:
        pace = 0.3
    elif length < 15:
        pace = 0.7
    elif length <= 60:
        pace = 1.0
    elif length <= 120:
        pace = 0.7
    elif length <= 200:
        pace = 0.4
    else:
        pace = 0.2
    parts["pacing"] = pace
    if length > 120:
        reasons.append(f"long ({int(length // 60)}:{int(length % 60):02d}), trim it")

    raw = sum(weights[k] * parts[k] for k in weights)

    # what never makes a Short
    penalty = 1.0
    junk = sum(screen.get(k, 0) for k in ("menu", "map", "loading")) / shown if shown else 0.0
    if junk >= 0.5:
        penalty *= 0.15
        reasons.insert(0, "mostly menus or the map")
    elif junk >= 0.25:
        penalty *= 0.6
        reasons.append("part menus or the map")
    phone = screen.get("phone", 0) / shown if shown else 0.0
    if phone >= 0.6 and not lines:
        penalty *= 0.5
        reasons.append("mostly the phone")
    if not lines and noisy and all(("scream" in x or "crash" in x or "engine" in x) and "gunfire" not in x
                                   and "explosion" not in x and "siren" not in x for x in noisy) and not wasted:
        penalty *= 0.5
        reasons.append("only crash, scream or engine noise")
    if lines:
        from .dialogue import known_words
        real = [known_words(t) for _, _, t in lines]
        ratio = sum(h for h, _ in real) / max(1, sum(n_ for _, n_ in real))
        if ratio < 0.7:
            penalty *= 0.7
            reasons.append("hard-to-read subtitles")

    total = round(100 * raw * penalty)
    return {"score": total, "parts": {k: round(v, 2) for k, v in parts.items()}, "penalty": round(penalty, 2),
            "reasons": reasons[:4]}
