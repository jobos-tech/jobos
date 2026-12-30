"""Which programs use the sound on a Mac. `calls` judges by that whether a call goes on.

Core Audio tells which processes listen to a microphone and which play. The helper application asks
it (`macos_app/Calls.swift`) and passes the answer on between the samples of the sound, and here is
said which program each process belongs to.
"""

from __future__ import annotations

import json


RECORDERS = ("/System/Applications/QuickTime Player.app", "/System/Applications/VoiceMemos.app")
"""Programs of macOS that record a sound and are in no call. macOS says of each that it plays as well,
QuickTime Player from the moment its window for a recording is open."""


def users(said: bytes) -> tuple[set[str], set[str]]:
    """The programs that listen to a microphone and those that play, by the application's list of
    processes. Each has its `path`, and whether it `listens` and `plays`. JobOS is not among the
    programs, and neither are those that only record (`RECORDERS`). Raises ValueError where this
    is no such list."""
    try:
        rows = [(program(row["path"]), row["listens"], row["plays"]) for row in json.loads(said)]
    except (LookupError, TypeError, AttributeError) as error:
        raise ValueError("the application gave no list of processes") from error
    others = [row for row in rows if not row[0].endswith("/JobOS.app") and row[0] not in RECORDERS]
    return ({name for name, listens, _plays in others if listens},
            {name for name, _listens, plays in others if plays})


def program(path: str) -> str:
    """What stands for the program of a process, by the path of its file: the application in which
    it lies, and of applications that lie in each other the outermost. So the helpers of a browser
    are that browser. A file that lies in none is a program by itself."""
    parts = path.split("/")
    names = [number for number, part in enumerate(parts) if part.lower().endswith(".app")]
    return "/".join(parts[:names[0] + 1]) if names else path
