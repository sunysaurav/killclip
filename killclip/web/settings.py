"""The UI's settings: one JSON file, work/settings.json.

Four things today: where recordings are read from, where everything made is written, the player
name per game, and the colour exports get by default. Environment variables win over the file, so a
shell that sets $KILLCLIP_OUT keeps working exactly as before; those values show in the page as
read-only.

The server applies the folders to its own environment (`apply`), because two layers read them from
there: `paths.videos()` in this process, and every job's child process, which inherits the
environment. That keeps the library free of any knowledge of this file.
"""
import os

from .. import grade, paths
from . import store

ENV = {"input": "KILLCLIP_VIDEOS", "output": "KILLCLIP_OUT"}
# What the shell said before this process changed anything: only these count as "set by you".
_SHELL = {k: os.environ.get(v) for k, v in ENV.items()}


def default_output():
    return os.path.expanduser("~/Documents/Videos")


def defaults():
    return {"input": os.path.join(default_output(), "Recordings"), "output": default_output(),
            "players": {}, "colour": "none"}


def path():
    return os.path.join(paths.work(), "settings.json")


def load():
    """The effective settings, plus which keys the environment fixes (`locked`)."""
    out = defaults()
    saved = store.read_json(path(), {})
    for k in out:
        if k in saved and saved[k] not in (None, ""):
            out[k] = saved[k]
    locked = {}
    for k, var in ENV.items():
        if _SHELL[k]:
            out[k] = _SHELL[k]
            locked[k] = var
    out["locked"] = locked
    return out


def save(patch):
    """Merge `patch` into the file. Raises ValueError for a value it cannot take."""
    cur = store.read_json(path(), {})
    for k, v in patch.items():
        if k not in ("input", "output", "players", "colour"):
            continue
        if k in ENV and _SHELL[k] and v not in (None, "", _SHELL[k]):
            raise ValueError(f"{k} is set by ${ENV[k]}; change it there")
        if k in ("input", "output"):
            v = os.path.expanduser(str(v or "").strip())
            if v and not os.path.isdir(v):
                raise ValueError(f"no such folder: {v}")
        if k == "colour" and v not in grade.GRADES:
            raise ValueError(f"colour must be one of {', '.join(grade.GRADES)}")
        if k == "players":
            v = {g: str(n).strip() for g, n in (v or {}).items() if str(n).strip()}
        cur[k] = v
    store.write_json(path(), cur)
    apply()
    return load()


def apply():
    """Put the folders where paths.videos(), store.roots() and every job's child read them."""
    s = load()
    for k, var in ENV.items():
        if not _SHELL[k]:
            os.environ[var] = s[k]


def player(game):
    """The player name the user set for `game`, or '' to use the config's."""
    return load()["players"].get(game, "")
