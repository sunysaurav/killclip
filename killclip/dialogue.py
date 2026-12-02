"""Conversations from the game's own subtitles, as moments.

A sound detector hears gunfire and crashes; it is deaf to what makes most GTA clips worth posting:
a conversation, a cutscene, a passer-by insulting you. On a 55-minute recording (2026-12-03) the
subtitles held 549 lines, and the best story scenes sat exactly in the 12 minutes the sound pass
found nothing. So the lines read by `captions` are grouped into conversations here, and every
conversation becomes a moment whose in and out sit on whole lines, never mid-sentence.

Steps:
  1. junk:  OCR of a moving scene also reads HUD text and noise ("Ne aX", "RANGE", "DISCOVERED").
            A line is kept when most of its words are real words.
  2. group: lines closer than `gap` seconds are one conversation.
  3. split: a conversation longer than `max_len` is split at its longest pauses, so a five-minute
            scene arrives as clip-sized pieces (Merge can join them back).
  4. keep:  a conversation needs two lines, or one line of at least four real words (a passer-by's
            "Yo, you next level stupid, ain't you?" is worth a moment on its own).
"""
import logging
import os
import re

log = logging.getLogger("killclip.dialogue")

DEFAULTS = {"gap": 12.0, "pad": 1.0, "max_len": 90.0, "min_split_gap": 2.0, "solo_words": 4,
            "solo_pre": 4.0, "solo_post": 2.0}

# words a dictionary misses but game dialogue is full of
SLANG = set("""gonna wanna gotta outta kinda sorta lemme gimme dunno ain't y'all c'mon yo bro bruh nah yeah yep yup
ok okay hey uh um huh hmm whoa wow damn shit fuck fucking fuckin motherfucker bitch ass dude man lol omg
cuz 'cause ya ma'am sir mr mrs dios mira oye vamos amigo senorita bonita jason lucia cal""".split())
_SUFFIX = re.compile(r"(n't|'s|'re|'ll|'ve|'d|'m|in')$")
_words = None


def _dictionary():
    global _words
    if _words is None:
        _words = set(SLANG)
        for path in ("/usr/share/dict/words", "/usr/dict/words"):
            if os.path.exists(path):
                with open(path, encoding="utf-8", errors="ignore") as f:
                    _words.update(w.strip().lower() for w in f if w.strip())
                break
    return _words


def _known(token):
    """A real word, allowing the endings Webster's list leaves out (plurals, -ed, -ing, -ly, -er)."""
    words = _dictionary()
    low = _SUFFIX.sub("", token.lower().strip("'"))
    if low in words or low + "g" in words:                  # fuckin -> fucking
        return True
    for end, add in (("ies", "y"), ("es", ""), ("s", ""), ("ed", ""), ("ed", "e"), ("ing", ""), ("ing", "e"),
                     ("ly", ""), ("er", ""), ("est", "")):
        if low.endswith(end) and len(low) - len(end) >= 2 and low[: -len(end)] + add in words:
            return True
    return False


def _tokens(text):
    return [t for t in re.findall(r"[A-Za-z][A-Za-z']*", text.replace("’", "'")) if sum(c.isalpha() for c in t) >= 2]


def known_words(text):
    """(real words, words) in a line: tokens of two or more letters, contractions and -in' trimmed."""
    tokens = _tokens(text)
    return sum(_known(t) for t in tokens), len(tokens)


def _hud(text):
    """HUD and sign text ("RANGE", "DISCOVERED"): one or two words in capitals."""
    tokens = _tokens(text)
    return 0 < len(tokens) <= 2 and all(t.isupper() for t in tokens)


def is_line(text, min_ratio=0.6):
    """A real subtitle line: real words make up most of it, and there are either three of them or two
    of three letters or more. The system dictionary is Webster's, full of two-letter oddities, so
    "Ne aX" and "we os" would otherwise pass."""
    tokens = _tokens(text)
    if not tokens or _hud(text):
        return False
    real = [t for t in tokens if _known(t)]
    long_ = [t for t in real if sum(c.isalpha() for c in t) >= 3]
    return len(real) / len(tokens) >= min_ratio and (len(real) >= 3 or len(long_) >= 2)


def quote(lines):
    """The line to show for a conversation: the first one with four real words, else the longest."""
    for _, _, text in lines:
        if known_words(text)[0] >= 4:
            return text
    return max((t for _, _, t in lines), key=len)


def conversations(cues, gap=DEFAULTS["gap"]):
    """[(start, end, text)] -> lists of cues, split where nobody speaks for more than `gap` seconds."""
    out, cur = [], []
    for c in sorted(cues):
        if cur and c[0] - cur[-1][1] > gap:
            out.append(cur)
            cur = []
        cur.append(c)
    if cur:
        out.append(cur)
    return out


def split_long(conv, max_len=DEFAULTS["max_len"], min_gap=DEFAULTS["min_split_gap"]):
    """Split a conversation longer than `max_len` at its longest pause, again and again, until every
    piece fits or no pause of `min_gap` seconds is left to split at."""
    if conv[-1][1] - conv[0][0] <= max_len or len(conv) < 2:
        return [conv]
    gaps = [(conv[i + 1][0] - conv[i][1], i) for i in range(len(conv) - 1)]
    g, i = max(gaps)
    if g < min_gap:
        return [conv]
    return split_long(conv[:i + 1], max_len, min_gap) + split_long(conv[i + 1:], max_len, min_gap)


def events(cues, duration, cfg=None):
    """Conversation moments as detector events: kind "dialogue", an exact start and end, the padding
    to add around them, and the lines themselves. detect.moments() keeps them whole."""
    cfg = dict(DEFAULTS, **(cfg or {}))
    sure = [c for c in cues if is_line(c[2])]
    # a one- or two-word reply ("Fixtures.", "Okay.") counts when it is all real words and sits inside a
    # conversation; on its own it is as likely to be HUD text
    def short(c):
        tokens = _tokens(c[2])
        return (0 < len(tokens) <= 2 and all(_known(t) for t in tokens) and not _hud(c[2])
                and any(sum(ch.isalpha() for ch in t) >= 3 for t in tokens))
    near = lambda c: any(abs(c[0] - s[0]) <= cfg["gap"] for s in sure)
    lines = sorted(sure + [c for c in cues if not is_line(c[2]) and short(c) and near(c)])
    log.info("dialogue: %d of %d subtitle readings are real lines", len(lines), len(cues))
    out = []
    for conv in conversations(lines, cfg["gap"]):
        for piece in split_long(conv, cfg["max_len"]):
            if len(piece) == 1 and known_words(piece[0][2])[0] < cfg["solo_words"]:
                continue
            a, b = piece[0][0], min(duration, piece[-1][1])
            # a lone line (a passer-by's insult) needs to show what provoked it: more lead-in
            pad = [cfg["solo_pre"], cfg["solo_post"]] if len(piece) == 1 else cfg["pad"]
            out.append({"t": round(a, 2), "end": round(b, 2), "kills": 0, "victims": [], "source": "subtitles",
                        "kind": "dialogue", "label": "dialogue", "pad": pad,
                        "score": float(len(piece)), "quote": quote(piece),
                        "lines": [[round(x, 2), round(y, 2), s] for x, y, s in piece]})
    log.info("dialogue: %d conversations", len(out))
    for e in out:
        log.info("  %7.1f-%7.1fs  %2d lines  %s", e["t"], e["end"], len(e["lines"]), e["lines"][0][2][:70])
    return out
