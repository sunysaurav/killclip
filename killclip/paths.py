"""Where configs, templates, logs and scratch space live.

From a source checkout, the checkout itself. Installed as a package, $KILLCLIP_HOME if set, else
~/.killclip, which holds configs/, calib/, models/ and work/ (scratch, UI projects and run logs).

Video files never go in the checkout: recordings are read from, and everything made is written to,
`videos()` (~/Documents/Videos unless $KILLCLIP_OUT says otherwise), one folder per game.

`home()` is the function; `HOME` is kept as a module attribute because most of the package reads it
that way. It is a function so a long-lived process (the web UI) can resolve it after import rather
than being stuck with whatever the environment said when the first module was loaded.
"""
import contextlib
import functools
import logging
import os
import shutil
import tempfile

log = logging.getLogger("killclip.paths")

_SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@functools.cache
def home():
    env = os.environ.get("KILLCLIP_HOME")
    if env:
        return env
    if os.path.isdir(os.path.join(_SRC, "configs")):
        return _SRC
    return os.path.expanduser("~/.killclip")


HOME = home()


def bundled():
    """The configs/ and calib/ shipped inside an installed package (pyproject.toml); None in a checkout."""
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_bundled")
    return p if os.path.isdir(p) else None


def seed_home():
    """Copy the bundled configs and templates into home() on first run, plus any a newer version adds.

    A file already there is never overwritten: it may be the user's own edit (their name, a template
    cut from their footage). Returns how many files were copied."""
    src = bundled()
    if not src:
        return 0
    n = 0
    for dirpath, _, files in os.walk(src):
        for f in files:
            dst = os.path.join(home(), os.path.relpath(os.path.join(dirpath, f), src))
            if not os.path.exists(dst):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(os.path.join(dirpath, f), dst)
                n += 1
    if n:
        log.info("copied %d bundled config and template files to %s", n, home())
    return n

# folder names under videos(), by config name; both Battlefield configs share one
GAME_FOLDERS = {"gta": "GTA 6", "marvel-rivals": "Marvel Rivals",
                "battlefield-6": "Battlefield 6", "battlefield-6-mp": "Battlefield 6"}


def work():
    """Scratch: UI projects, jobs, caches and run logs. Safe to empty. $KILLCLIP_WORK, else work/ in home()."""
    return os.environ.get("KILLCLIP_WORK") or os.path.join(home(), "work")


def videos():
    """Every video file: recordings in Recordings/<Game>/, everything made in <Game>/."""
    return os.environ.get("KILLCLIP_OUT") or os.path.expanduser("~/Documents/Videos")


def game_dir(game, *parts):
    """videos()/<Game>/<parts>, e.g. game_dir("gta", "Montages") -> ~/Documents/Videos/GTA 6/Montages."""
    return os.path.join(videos(), GAME_FOLDERS.get(game, game or "Other"), *parts)


def clips_dir(game, video):
    """Where everything cut from one recording goes: videos()/<Game>/Kill clips/<recording name>/."""
    return game_dir(game, "Kill clips", os.path.splitext(os.path.basename(video))[0])


@contextlib.contextmanager
def workdir(name):
    """Scratch space for one render, removed afterwards.

    beatsync writes one MP4 per kill here plus a full concatenated copy, so a montage that leaks its
    temp directory leaves roughly twice the finished size behind every single run. On failure the
    directory is kept and its path logged, because those slot files are the only way to see what went
    wrong. $KILLCLIP_TMP chooses the parent; $KILLCLIP_KEEP_TEMP=1 always keeps it.
    """
    path = tempfile.mkdtemp(prefix=f"killclip-{name}-", dir=os.environ.get("KILLCLIP_TMP") or None)
    keep = os.environ.get("KILLCLIP_KEEP_TEMP") == "1"
    try:
        yield path
    except BaseException:
        log.error("%s failed; its working files are kept at %s", name, path)
        keep = True
        raise
    finally:
        if keep:
            log.info("keeping %s", path)
        else:
            shutil.rmtree(path, ignore_errors=True)
