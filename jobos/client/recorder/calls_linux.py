"""Which programs use the sound on Linux, as the sound server tells it. By that `calls` judges
whether a call goes on.

PulseAudio, and PipeWire in its place, lists each stream with the program that it belongs to:
`source-outputs` are those that record, `sink-inputs` those that play. `pactl` prints both as JSON
from its version 16 on. Where it is older or missing, or there is no sound server, nothing is known
of calls.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from collections.abc import Collection

ANSWER_SECONDS = 2
"""How long an answer of the sound server is waited for. The recorder waits with it."""

AGAIN_SECONDS = 30
"""How long nobody asks after a question that had no answer."""


def listed(kind: str) -> list[dict]:
    """What the sound server lists of a kind. Raises OSError, ValueError or SubprocessError where it
    cannot be asked. The language is set because `pactl` writes a decimal comma into its JSON where
    the person's language has one."""
    said = subprocess.run(["pactl", "-f", "json", "list", kind], stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C.UTF-8"},
                          timeout=ANSWER_SECONDS, check=True).stdout
    rows = json.loads(said)
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"pactl listed no {kind}")
    return rows


class Users:
    """Who uses the sound, look for look."""

    def __init__(self) -> None:
        self.monitors: dict[object, bool] = {}      # by the number of a source, whether it is one
        self.found: tuple[set[str], set[str]] | None = None     # at the last look, None without one
        self.asked_again = 0.0

    def now(self, own: Collection[int]) -> tuple[set[str], set[str]] | None:
        """The programs that listen to a microphone and those that play, None where nobody can tell.
        `own` are the processes of the recorder, which do not count. A busy computer can be late
        with one answer, so what the look before it found counts once more then."""
        if time.monotonic() < self.asked_again:
            return None
        before, self.found = self.found, None
        try:
            recording, playing = listed("source-outputs"), listed("sink-inputs")
            if any(row.get("source") not in self.monitors for row in recording):
                # The sound server gives no number twice.
                self.monitors = {row.get("index"): str(row.get("name")).endswith(".monitor")
                                 for row in listed("sources")}
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            if before and isinstance(error, subprocess.TimeoutExpired):
                return before
            self.asked_again = time.monotonic() + AGAIN_SECONDS
            return None
        listening = [row for row in recording if self.monitors.get(row.get("source")) is False]
        self.found = _programs(listening, own), _programs(playing, own)
        return self.found


def _programs(streams: list[dict], own: Collection[int]) -> set[str]:
    """The programs of those streams that run, each by the name of its file. The processes of one
    browser have the same. A stream without a program belongs to the sound server itself, such as a
    filter that takes the noise from the microphone."""
    found = set()
    for stream in streams:
        told = stream.get("properties")
        if stream.get("corked") or not isinstance(told, dict):
            continue
        if told.get("application.process.id") not in map(str, own):
            found.add(told.get("application.process.binary") or told.get("application.name"))
    return found - {None, ""}
