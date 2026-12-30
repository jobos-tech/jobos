"""`jobos client screens`: which screens of this computer are recorded, and the choice between all
of them and the main one.

The choice is the setting `screens` in the recorder's settings file, where it can be made by hand as
well. The recorder looks at that file while it runs, so it counts without a new start.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from jobos import files, paths
from jobos.client import leave_out
from jobos.client.leave_out_cli import _answers, _print, _refused
from jobos.client.recorder import screens, shared

CHANGED_BY = {screens.ALL: "`jobos client screens main` records the main one alone.",
              screens.MAIN: "`jobos client screens all` records every one."}
"""How a person changes what is recorded now, by what that is."""

ASKED_AGAIN = "`jobos client allow` has your desktop ask again which ones JobOS may see."
"""The same on Wayland, where the desktop asks."""


def add_parser(actions: argparse._SubParsersAction) -> None:
    """Register `jobos client screens` among the actions of the client."""
    parser = actions.add_parser(
        "screens", help="see which of your screens are recorded, and record all of them or the "
                        "main one alone")
    parser.add_argument("which", nargs="?", choices=(screens.ALL, screens.MAIN),
                        help="what is recorded from now on (default: change nothing, and say what "
                             "is recorded)")
    parser.set_defaults(run=_answers(_screens))


ASKED_SECONDS = 7 * 86400
"""For how long after the first recording of several screens `jobos client status` says how a person
changes that."""


def _several(status: object) -> dict | None:
    """What a recorder that records says of several screens in its `status`, and None of one."""
    capture = status.get("capture") if isinstance(status, dict) else None
    told = capture.get("screens") if isinstance(capture, dict) else None
    return told if isinstance(told, dict) and capture.get("gate") == "recording" else None


def were_recorded(dirs: paths.Dirs) -> bool:
    """Whether a recorder has noted that it recorded several screens (`screens.SINCE`)."""
    return (leave_out.kept_in(dirs) / screens.SINCE).exists()


def are_new(dirs: paths.Dirs) -> bool:
    """Whether this computer has several screens now of which nobody has chosen what is recorded.
    Not where it does not tell its screens."""
    try:
        settings = _read(dirs.config / "recorder.json")
        return "screens" not in settings and len(every_screen(settings)) > 1
    except (OSError, ValueError, screens.Unknown):
        return False


def told_by_an_update(status: object) -> list[str] | None:
    """What `jobos update` says of several screens, by the `status` of the recorder that it has
    started again, where none before that one recorded more than the main one: how many are recorded
    now, and how a person goes back. None where the status says nothing of several screens yet."""
    told = _several(status)
    if told is None:
        return None
    if told.get("recorded") == 1 or told.get("always"):
        return []
    return [f"Until this update JobOS recorded your main screen alone. {told.get('says')} "
            f"{CHANGED_BY[screens.ALL]}"]


def in_the_status(dirs: paths.Dirs, status: object, now: float) -> list[str]:
    """What `jobos client status` says of several screens while the recorder records, by the
    recorder's `status`; nothing of one. Whoever has updated JobOS was not asked about the second
    one, so the command that changes it stands there as well for a week. Whoever has chosen knows
    it."""
    told = _several(status)
    if told is None:
        return []
    said = str(told.get("says"))
    try:
        since = shared.read(leave_out.kept_in(dirs) / screens.SINCE).get("at")
        if told.get("recorded") != 1 and "`jobos client" not in said \
                and "screens" not in _read(dirs.config / "recorder.json") \
                and isinstance(since, (int, float)) and now - since < ASKED_SECONDS:
            said += " " + (ASKED_AGAIN if status["capture"].get("session_type") == "wayland"
                           else CHANGED_BY[screens.ALL])
    except ValueError:          # `jobos client check` says what is wrong with the settings
        pass
    return [said]


def at_the_setup(dirs: paths.Dirs) -> list[str]:
    """What the setup says of several screens, before one of them is recorded. Nothing of one, and
    nothing where this computer does not tell."""
    try:
        settings = _read(dirs.config / "recorder.json")
        there = every_screen(settings)
    except (OSError, ValueError, screens.Unknown):
        return []
    wanted = screens.chosen(settings)
    return [f"{screens.sentence(there, wanted)} {CHANGED_BY[wanted]}"] if len(there) > 1 else []


def _screens(args: argparse.Namespace, dirs: paths.Dirs) -> int:
    settings = _read(dirs.config / "recorder.json")
    before = screens.chosen(settings)
    wanted = args.which or before
    try:
        there = every_screen(settings)
    except screens.Unknown as unknown:
        if args.which:
            return _refused(str(unknown))
        _print(str(unknown))
        return 0
    except OSError as error:
        if not args.which:
            raise
        there, said = [], [f"{_of_itself(wanted)} JobOS cannot look at the screens now: {error}."]
    else:
        said = [screens.sentence(there, wanted)]
    if args.which:
        _write(dirs.config / "recorder.json", {**settings, "screens": wanted})
    if wanted == screens.MAIN != before and len(there) > 1:
        said.append(f"What was recorded of the other {'one' if len(there) == 2 else 'ones'} before "
                    "stays. `jobos client delete` deletes a stretch of time.")
    _print(*said, CHANGED_BY[wanted])
    return 0


def _of_itself(wanted: str) -> str:
    """What is recorded, where nobody knows which screens there are."""
    return ("Every screen is recorded." if wanted == screens.ALL else
            "The main screen is recorded, and no other one.")


def every_screen(settings: dict) -> list[screens.Screen]:
    """The screens of this computer at this moment, as the capture module tells them that the
    recorder's `settings` name (`shared.Capture.every_screen`).

    Raises `screens.Unknown` where it does not go by the choice between them, and `OSError` with a
    sentence where the system gives no answer."""
    from jobos.client.recorder import modules, supervisor

    cfg = {**supervisor.defaults(), **settings}
    if cfg["capture"] == modules.NONE:
        raise screens.Unknown("The recorder uses no capture module, and records all of the X "
                              "display that the settings name.")
    if cfg["capture"] == modules.AUTO:
        return supervisor.capture_module().Capture.every_screen(cfg)
    try:
        return modules.load(cfg).every_screen(cfg)
    except modules.Unusable as unusable:
        raise screens.Unknown(f"{unusable}.") from unusable
    except (screens.Unknown, OSError):
        raise
    except Exception as error:      # the code of a package can raise anything
        raise screens.Unknown("The capture module could not tell the screens: "
                              f"{type(error).__name__}.") from error


def _read(path: Path) -> dict:
    """The recorder's settings as the person has written them, without the defaults."""
    try:
        found = json.loads(files.patiently(path.read_text, "utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot read {path}: {error}") from error
    if not isinstance(found, dict):
        raise ValueError(f"cannot read {path}: it does not hold a JSON object")
    return found


def _write(path: Path, settings: dict) -> None:
    """Write the settings with what they hold in the order in which it stands there. A link to the
    file stays one."""
    files.private_dir(path.parent)
    files.write_atomic(path.resolve(), json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
