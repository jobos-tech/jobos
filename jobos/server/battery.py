"""Whether the battery of the server's computer is to be spared.

To read a screen or to write a call down keeps a processor busy for minutes. Whoever works on the
battery all day wants the words in the evening all the same, so both go on there. With less than
`LOW` percent they wait until the power is plugged in, or until more than that is left again. The
recordings stay in the archive meanwhile, and what waits says so (`WAITS`). Nor is a call heard
then while it goes on (`jobos.server.live`).

Each system is asked in a way that needs no package: Linux has files, Windows a function, and macOS
the program `pmset`. A computer without a battery, and one whose answer nobody understands, counts
as plugged in.
"""

from __future__ import annotations

import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from jobos import programs

LOW = 30
"""With fewer percent than this on the battery nothing is begun that can wait."""

ASKED_SECONDS = 60.0
"""Seconds from one question to the system to the next."""

PMSET_SECONDS = 5
"""How long the program of macOS may take for its answer."""

SUPPLIES = Path("/sys/class/power_supply")
"""Where Linux has a directory for each battery and each cable."""

WAITS = (f"The server's computer runs on its battery, of which less than {LOW} percent is left. "
         "The server goes on when the power is plugged in, or when more than that is left again.")
"""What a recording waits for then. It names no other number, so it stays one sentence for as long
as that lasts."""


def left(system: str = sys.platform) -> int | None:
    """How many percent the battery has that this computer runs on. None where the power is plugged
    in, and where that counts as so."""
    ask = {"linux": _on_linux, "win32": _on_windows, "darwin": _on_a_mac}.get(system)
    try:
        return ask() if ask is not None else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _on_linux() -> int | None:
    """By the files of the kernel. A mouse or a headset can have its battery there as well, whose
    `scope` says that it is not the computer's."""
    batteries, empties = [], False
    for supply in sorted(SUPPLIES.iterdir()):
        kind = _said(supply, "type")
        if kind in ("Mains", "USB") and int(_said(supply, "online") or 0):
            return None
        if (kind == "Battery" and _said(supply, "scope") != "Device"
                and _said(supply, "present") != "0"):
            batteries.append(supply)
            empties |= _said(supply, "status") == "Discharging"
    if not empties:
        return None
    # A laptop with two empties one after the other, and one can hold three times the other.
    sizes = [int(_said(one, "energy_full") or _said(one, "charge_full") or 1) for one in batteries]
    has = sum(int(_said(one, "capacity")) * size for one, size in zip(batteries, sizes))
    # A broken one can be said to hold nothing when it is full.
    return has // sum(sizes) if any(sizes) else None


def _said(supply: Path, file: str) -> str:
    """What a file of a supply says, empty where the supply has no such file."""
    try:
        return (supply / file).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""


def _on_windows() -> int | None:
    said = _windows_says()
    if said is None:
        return None
    line, bits, percent = said
    return percent if line == 0 and not bits & 128 and percent <= 100 else None


def _windows_says() -> tuple[int, int, int] | None:
    """The first three numbers of SYSTEM_POWER_STATUS: whether the cable is there, what is said of
    the battery, of which 128 stands for none, and its percent. Each is 255 where Windows does not
    know it. None where the call fails."""
    import ctypes

    said = (ctypes.c_ubyte * 12)()
    if not ctypes.WinDLL("kernel32").GetSystemPowerStatus(ctypes.byref(said)):
        return None
    return said[0], said[1], said[2]


def _on_a_mac() -> int | None:
    said = subprocess.run(["/usr/bin/pmset", "-g", "batt"], stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8",
                          errors="replace", timeout=PMSET_SECONDS, **programs.quiet()).stdout
    percent = re.search(r"-InternalBattery.*?(\d+)%", said)
    return int(percent[1]) if percent and "'Battery Power'" in said else None


class Battery:
    """The battery as the passes of one server see it. It is asked once in `ASKED_SECONDS` at the
    most, by whichever of them wants to know it."""

    def __init__(self, ask: Callable[[], int | None] | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self._ask, self._clock = ask or left, clock
        self._lock = threading.Lock()
        self._again = float("-inf")     # before this moment the last answer holds
        self._low = False

    def is_low(self) -> bool:
        """Whether what can wait has to wait for the power now. It begins below `LOW` percent and
        ends above, so that a battery whose number goes up and down by one does not end it."""
        with self._lock:
            if self._clock() >= self._again:
                has = self._ask()
                self._low = has is not None and (has <= LOW if self._low else has < LOW)
                self._again = self._clock() + ASKED_SECONDS
            return self._low
