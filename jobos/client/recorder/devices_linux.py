"""Hearing from the sound server on Linux that its devices are others.

`pactl subscribe` stays and writes a line for each thing that changes, a few milliseconds after it
has. In a minute it takes about as much of the processor as one question for the default devices
does. So listening to it is both sooner and cheaper than asking every second.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from collections.abc import Callable

AGAIN_SECONDS = 30
"""How long nobody listens once `pactl` could not be started or has ended, as it does when the sound
server ends."""

OTHERS = re.compile(rb"'(?:change' on server|(?:new|remove)' on (?:sink|source)) ")
"""What a line has in it that tells of another default device, or of one that came or went. A change
of a device itself is its volume, for one."""


class Devices:
    """The devices of the sound server, look for look."""

    def __init__(self, die_with_parent: Callable[[], None] | None) -> None:
        """`die_with_parent` runs in the program before it starts, so that it ends with the
        recorder."""
        self.die_with_parent = die_with_parent
        self.program: subprocess.Popen | None = None
        self.again_at = 0.0

    def changed(self) -> bool:
        """Whether the server has told of other devices since the last look, or nobody has listened
        until now. Nothing is waited for."""
        if self.program is None:
            return self._listen()
        try:
            said = os.read(self.program.stdout.fileno(), 65536)
        except BlockingIOError:
            return False
        if not said:
            self.program.stdout.close()
            self.program.wait()
            self.program, self.again_at = None, time.monotonic() + AGAIN_SECONDS
        return bool(OTHERS.search(said))

    def _listen(self) -> bool:
        if time.monotonic() < self.again_at:
            return False
        try:
            self.program = subprocess.Popen(
                ["pactl", "subscribe"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C.UTF-8"},
                preexec_fn=self.die_with_parent)
        except OSError:
            self.again_at = time.monotonic() + AGAIN_SECONDS
            return False
        os.set_blocking(self.program.stdout.fileno(), False)
        return True
