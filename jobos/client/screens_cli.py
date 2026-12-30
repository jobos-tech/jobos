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
from jobos.client.leave_out_cli import _answers, _print, _refused
from jobos.client.recorder import screens

CHANGED_BY = {screens.ALL: "`jobos client screens main` records the main one alone.",
              screens.MAIN: "`jobos client screens all` records every one."}
"""How a person changes what is recorded now, by what that is."""


def add_parser(actions: argparse._SubParsersAction) -> None:
    """Register `jobos client screens` among the actions of the client."""
    parser = actions.add_parser(
        "screens", help="see which of your screens are recorded, and record all of them or the "
                        "main one alone")
    parser.add_argument("which", nargs="?", choices=(screens.ALL, screens.MAIN),
                        help="what is recorded from now on (default: change nothing, and say what "
                             "is recorded)")
    parser.set_defaults(run=_answers(_screens))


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
