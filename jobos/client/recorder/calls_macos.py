"""Which programs use the sound on a Mac. `calls` judges by that whether a call goes on.

Core Audio tells which processes listen to a microphone and which play. The helper application asks
it (`macos_app/Calls.swift`) and passes the answer on between the samples of the sound, and here is
said which program each process belongs to.
"""

from __future__ import annotations

import json


RECORDERS = ("/System/Applications/QuickTime Player.app", "/System/Applications/VoiceMemos.app",
             "/usr/libexec/replayd")
"""Programs of macOS that record and are in no call. macOS says of the first two that they play as
well, of QuickTime Player from the moment its window for a recording is open. The last one listens
for JobOS itself, whose recording of the screen it makes."""


def users(said: bytes) -> tuple[set[str], set[str]]:
    """The programs that listen to a microphone and those that play, by the application's list of
    processes. Each has its number, `process`, its `path`, and whether it `listens` and `plays`.
    JobOS is not among the programs, and neither are those that only record (`RECORDERS`). Raises
    ValueError where this is no such list."""
    listening, playing = set(), set()
    try:
        for row in json.loads(said):
            path, listens, plays = row["path"], row["listens"], row["plays"]
            name = program(path, row["process"])
            if name.endswith("/JobOS.app") or name in RECORDERS or path in RECORDERS:
                continue
            listening |= {name} if listens else set()
            playing |= {name} if plays else set()
    except (LookupError, TypeError, AttributeError) as error:
        raise ValueError("the application gave no list of processes") from error
    return listening, playing


def program(path: str, process: int) -> str:
    """What stands for the program of a process, by the path of its file: the application in which
    it lies, and of applications that lie in each other the outermost. So the helpers of a browser
    are that browser. Where the file lies in none, each process is a program by itself: macOS plays
    for the programs that show pages with WebKit, by processes that can have one file."""
    parts = path.split("/")
    names = [number for number, part in enumerate(parts) if part.lower().endswith(".app")]
    return "/".join(parts[:names[0] + 1]) if names else f"{path} {process}"
