"""Hearing from the sound server on Linux that its devices are others, and having the sound of a
running writer come from them.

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

from jobos.client.recorder import calls_linux

SIDES = "far", "near"
"""What the two streams of the writer of the sound are called in the sound server."""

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


def changes_over(source: str) -> bool:
    """Whether the input `source` is the microphone of Bluetooth headphones that change over to the
    sound of a telephone while the recorder has it open.

    WirePlumber does that from version 0.5 on, for whichever program records from the source that it
    marks with `bluez5.loopback`. That one is there while the headphones play music as well. Earlier
    versions and PulseAudio change them over only for programs that they take for those of a call,
    which the recorder's is not. So any other microphone over Bluetooth is like the one of a laptop,
    and so is one of which the server says nothing."""
    try:
        listed = calls_linux.listed("sources")
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    told = next((row.get("properties") for row in listed if row.get("name") == source), None)
    return bool(told) and told.get("bluez5.loopback") == "true"


def follow(process: int, output: str, microphone: str) -> bool | None:
    """Have the running writer, the ffmpeg with the number `process`, hear these devices: what
    `output` plays on the far side, and `microphone` on the near one. Either is "" where there is
    none.

    The sound server moves a stream while it runs, and the file goes on. PipeWire does so by itself
    when another device becomes the default one, and PulseAudio only for a microphone. Returns
    whether both sides are right now. They are not where a stream cannot be moved, and where a side
    has a device now and had none before, or the other way: the writer has silence for a side
    without one. None says that the server does not list its streams."""
    try:
        streams, sources = calls_linux.listed("source-outputs"), calls_linux.listed("sources")
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    numbers, own = {row.get("name"): row.get("index") for row in sources}, {}
    for row in streams:
        told = row.get("properties")
        if isinstance(told, dict) and told.get("application.process.id") == str(process):
            own[told.get("media.name")] = row
    for side, name in zip(SIDES, (f"{output}.monitor", microphone)):
        stream, source = own.get(side, {}), numbers.get(name)
        if stream.get("source") != source and (
                not stream or source is None or not _moved(stream["index"], source)):
            return False
    return True


def _moved(stream: int, source: int) -> bool:
    try:
        return subprocess.run(["pactl", "move-source-output", str(stream), str(source)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=calls_linux.ANSWER_SECONDS).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
