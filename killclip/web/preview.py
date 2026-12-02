"""Things the browser can actually display, made from recordings it cannot.

The recordings are 10-bit VP9 with PQ colour in Matroska. Safari cannot decode that at all and no
browser tone-maps it consistently, so the page never points at a source file. Everything it shows is
generated here, tone-mapped through the same LUT the renders use:

  still      one frame as a JPEG, for the short composer's layout preview and Exports
  tile       one small frame for Trim's strips, fetched one per <img> so a strip fills in as they land

Trim's player plays the recording itself: Chrome decodes the PS5's 4K HDR VP9 and tone-maps it (measured
2026-12-02: no dropped frames, 0.35 s seeks), so only these pictures are made here.
"""
import hashlib
import logging
import os
import subprocess
import threading

from .. import grade, media, paths

log = logging.getLogger("killclip.web.preview")
_gate = threading.Semaphore(2)          # stills: at most two decodes from page loads at once
_tiles = threading.Semaphore(6)         # strip tiles: one frame each, so more of them run at once
_info = {}


def _probe(video):
    if video not in _info:
        _info[video] = media.probe(video)
    return _info[video]


def _run(cmd, gate=_gate):
    with gate:
        r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr.strip()[-300:])


def _frame(video, t, out, width, quality, gate):
    """One frame at `t`, shrunk first and only then tone-mapped (the LUT on a 4K frame is the slow part),
    written atomically so two requests for the same frame never read half a file."""
    info = _probe(video)
    t = max(0.0, min(t, info["duration"] - 0.1))
    vf = f"scale={width}:-2:flags=fast_bilinear," + grade.filters(info, "natural") + "null"
    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp = f"{out}.{os.getpid()}-{threading.get_ident()}.jpg"
    _run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
          "-vf", vf, "-q:v", str(quality), tmp], gate)
    os.replace(tmp, out)
    return out


def still(video, t, out, width=720):
    """One tone-mapped frame at `t`, cached by path."""
    if os.path.exists(out):
        return out
    return _frame(video, t, out, width, 3, _gate)


def tile(video, t, width=192):
    """One small frame for a Trim strip, cached in work/cache/tiles/. About 0.25 s on a 4K HDR recording
    and 0.1 s on a 1080p one, where decoding a whole window for a filmstrip took half a minute."""
    key = hashlib.sha1(os.path.realpath(video).encode()).hexdigest()[:12]
    out = os.path.join(paths.work(), "cache", "tiles", key, f"{width}-{int(round(t * 10)):07d}.jpg")
    if os.path.exists(out):
        return out
    return _frame(video, t, out, width, 5, _tiles)
