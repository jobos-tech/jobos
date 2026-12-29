"""What the recorder needs on this computer, and whether it is there.

The recorder is Python and needs no Python package, but it works through programs of the
system: `ffmpeg` everywhere, and per system what the capture module's own description names.
Without ffmpeg the recorder does not start. Any other one that is missing stops it from
recording and not from starting, and what the recorder can then say about it is not always
clear. `jobos client check` asks beforehand.

A recorder that starts at login need not find what this terminal finds. On Linux the service manager
gives it a `PATH` of its own, so the programs are looked for there (`autostart.login_path`). Without
such a manager they are looked for where this terminal looks.

The hints name the packages of Debian and Ubuntu, where they were tried. Other distributions
have the same programs under their own names.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass

from jobos import autostart, programs
from jobos.client.recorder import modules


@dataclass(frozen=True)
class Need:
    what: str
    found: bool
    detail: str = ""
    """Where it is, when found; what to do about it, when not."""
    checked: bool = True
    """False for what JobOS cannot look into. It counts as found, and `detail` says so."""

    def line(self) -> str:
        """The line about it, as `jobos client check` and `jobos setup` show it."""
        mark = "unknown" if not self.checked else "ok" if self.found else "missing"
        return f"{mark:8} {self.what}{': ' if self.detail else ''}{self.detail}"


HELPER = "the helper application"
"""What the need for the helper application of macOS is called. It is the one need that
JobOS can bring itself, with `jobos client helper build`."""


def of_a_package(cfg: dict) -> bool:
    """Whether the setting `capture` is neither `auto` nor `none`, and so names the capture
    module of a package. Whether there is such a module is not looked at."""
    return cfg.get("capture", modules.AUTO) not in (modules.AUTO, modules.NONE)


def unnamed(cfg: dict) -> list[str]:
    """The settings without which a recorder that uses no capture module does not start, as far
    as `cfg` leaves them out: the X display and the two sources of the sound. None of them is
    needed where `capture` is another word than `none`."""
    if cfg.get("capture") != modules.NONE:
        return []
    return [key for key in ("display", "far_source", "near_source") if not cfg.get(key)]


def check(cfg: dict, system: str = sys.platform) -> list[Need]:
    """What the recorder with the settings `cfg` needs on this computer, found or not. Where
    they name the capture module of an installed package, that module says it, on any system."""
    path = autostart.login_path() if system == "linux" else None
    ffmpeg = programs.find(cfg["ffmpeg"], system, path)
    needs = [Need("ffmpeg", bool(ffmpeg), ffmpeg or no_ffmpeg(cfg["ffmpeg"], system))]
    if of_a_package(cfg):
        # Asked with the ffmpeg that the recorder would start.
        return needs + [Need(*need) for need in modules.needs(
            dict(cfg, ffmpeg=ffmpeg or cfg["ffmpeg"]))]
    if system == "linux":
        return needs + _linux(cfg, ffmpeg)
    if system == "darwin":
        return needs + _macos(cfg, ffmpeg)
    if system == "win32":
        return needs + _windows(ffmpeg)
    return needs + [Need(f"a capture module for {system}", False,
                         "JobOS records on Linux, macOS and Windows")]


def verdict(cfg: dict, found: list[Need]) -> tuple[str, bool]:
    """What follows for the recorder from the needs that `check` found with the settings `cfg`:
    the sentence for the person, and whether anything is missing. `jobos client check` and
    `jobos setup` both print this sentence below the lines of the needs. It says that the
    recorder does not start where `supervisor.cannot_start` refuses it with the ffmpeg that
    `check` has found or missed, and nowhere else."""
    missing = [need for need in found if not need.found]
    without = []        # what the recorder does not start without
    # The name of a need does not tell what the start lacks: the module of a package can give its
    # own needs any name. The module is asked for as the recorder asks for it, and the
    # recorder's own ffmpeg is what `check` puts first.
    if modules.refused(cfg):
        without.append("its capture module")
    if found[0].what == "ffmpeg" and not found[0].found:
        without.append("ffmpeg")
    more = len(missing) > len(without)
    names = [f"`{key}`" for key in unnamed(cfg)]
    if names:
        without.append(f"{modules._and(names)} in its settings")
    if without:
        then = "does not start " + " and ".join(f"without {what}" for what in without)
        if more:
            then += ", and records once all of them are there"
    elif not missing:
        return ("This computer has what the recorder needs." if all(need.checked for need in found)
                else "Nothing that JobOS can check is missing."), False
    elif of_a_package(cfg):
        # Whether the module of a package can be made without them is not known here.
        then = "records once they are there"
    else:
        then = "starts all the same, and records once they are there"
    count = f"{len(missing)} of {len(found)} missing. " if missing else ""
    return f"{count}The recorder {then}.", True


def no_ffmpeg(name: str, system: str) -> str:
    """What to do where the recorder would find no ffmpeg by `name`, the word in its settings. Where
    this terminal finds one all the same, that one is named, and why it does not count."""
    # winget is told its own source. One that knows a second source stops where that one
    # does not answer, installs nothing, and asks for this option.
    how = {"linux": "Debian and Ubuntu: apt install ffmpeg",
           "darwin": "with Homebrew: brew install ffmpeg",
           "win32": "winget install Gyan.FFmpeg --source winget, then open a new terminal"}.get(
               system)
    # Only what was tried is named. For another system the sentence names no package.
    named = f" ({how})" if how else ""
    found = programs.find(name, system)
    if found:
        return (f"{_NOT_AT_LOGIN.format(found)}Install the system's{named}, or name that path as "
                "\"ffmpeg\" in the recorder's settings")
    found = programs.of_hermes(name)
    if found:
        # Its path is not offered for the settings: the agent's next version has another one.
        return (f"this terminal finds {found}, which belongs to a Hermes agent and not to this "
                f"computer. Install the computer's own{named}")
    return f"install it{named} or name its place as \"ffmpeg\" in the recorder's settings"


_NOT_AT_LOGIN = "this terminal finds {}, and a program that starts at login does not. "
"""What is said first of a program that this terminal finds and the recorder would not."""


def listed(ffmpeg: str | None, what: str) -> set[str]:
    """The names in one of ffmpeg's lists: `encoders`, `devices` or `filters`.

    Every line of such a list is a column of flags and then the name.
    """
    if not ffmpeg:
        return set()
    try:
        shown = subprocess.run([ffmpeg, "-hide_banner", f"-{what}"], stdin=subprocess.DEVNULL,
                               capture_output=True, encoding="utf-8", errors="replace",
                               timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    return {fields[1] for line in shown.splitlines() if len(fields := line.split()) >= 2}


def _can(ffmpeg: str | None, what: str, wanted: dict[str, str]) -> list[Need]:
    """One need for each of ffmpeg's `what` in `wanted`, which maps a name to its use."""
    if not ffmpeg:
        return []
    names = listed(ffmpeg, what)
    return [Need(f"ffmpeg's {name}", name in names,
                 "" if name in names else f"this ffmpeg lacks it; it is needed {use}")
            for name, use in wanted.items()]


def _program(name: str, use: str, package: str, path: str | None) -> Need:
    """The need for a program of Linux, which is looked for on `path`, or on the `PATH` of this
    terminal where that is None."""
    found = programs.find(name, "linux", path)
    if found:
        return Need(name, True, found)
    here = programs.find(name, "linux")
    said = f"{_NOT_AT_LOGIN.format(here)}{use[0].upper()}{use[1:]}" if here else use
    return Need(name, False, f"{said}. Debian and Ubuntu: apt install {package}")


def _linux(cfg: dict, ffmpeg: str | None) -> list[Need]:
    from jobos.client.recorder import front_x11, linux

    needs = _can(ffmpeg, "encoders", {"libx264": "to encode the pictures",
                                     "libopus": "to encode the sound"})
    needs += _can(ffmpeg, "devices", {"pulse": "to read the sound"})
    path = autostart.login_path()
    needs.append(_program("pactl", "it tells which sound devices are in use",
                          "pulseaudio-utils", path))
    needs.append(_program("loginctl", "it tells who is logged in at the screen", "systemd", path))
    if not needs[-1].found:
        return needs
    _session, kind, _locked = linux.local_session()
    if kind == "x11":
        needs += _can(ffmpeg, "devices", {"x11grab": "to read the screen"})
        needs.append(_program("xdpyinfo", "it tells whether the display answers", "x11-utils",
                              path))
        found = front_x11.there()
        needs.append(Need("libxcb", found, "" if found else
                          "it asks the display for its size and its windows. Debian and Ubuntu: "
                          "apt install libxcb1"))
    elif kind == "wayland":
        needs.append(_program("gst-launch-1.0", "it reads the screen that the desktop shares",
                              "gstreamer1.0-tools", path))
        inspect = shutil.which("gst-inspect-1.0")
        if inspect:
            for element, package in (("pipewiresrc", "gstreamer1.0-pipewire"),
                                     ("videorate", "gstreamer1.0-plugins-base"),
                                     ("videoconvert", "gstreamer1.0-plugins-base"),
                                     ("x264enc", "gstreamer1.0-plugins-ugly"),
                                     ("h264parse", "gstreamer1.0-plugins-bad")):
                found = subprocess.run(
                    [inspect, "--exists", element], stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
                needs.append(Need(f"GStreamer's {element}", found,
                                  "" if found else f"Debian and Ubuntu: apt install {package}"))
        else:
            # Nothing is known about the elements then. Their packages may all be installed, so
            # none of them is said to be missing. Nor is the program, because the recorder never
            # starts it: only this check does.
            needs.append(Need("GStreamer's elements", True,
                              "they read and encode the screen, and could not be checked without "
                              "`gst-inspect-1.0`. Debian and Ubuntu: apt install "
                              "gstreamer1.0-tools, then run this check again", checked=False))
        # The one that the recorder takes, and no other that has them.
        python = linux.holder_python(cfg)
        found = linux.has_bindings(python)
        if found:
            detail = python
        elif cfg.get("holder_python"):
            detail = (f"{python} cannot import them. \"holder_python\" in the recorder's "
                      "settings names it, and the recorder takes no other: name one that can, "
                      "or remove the setting")
        else:
            detail = ("it asks the desktop to share the screen. Debian and Ubuntu: apt install "
                      "python3-dbus python3-gi")
        needs.append(Need("a Python with the D-Bus and GLib bindings", found, detail))
    else:
        needs.append(Need("a login at this computer's screen", False,
                          "run this in a terminal of the desktop that is to be recorded; "
                          "a login over SSH has no screen"))
    return needs


def _macos(cfg: dict, ffmpeg: str | None) -> list[Need]:
    from jobos.client.recorder import macos

    release = platform.mac_ver()[0]
    recent = int(release.split(".")[0] or 0) >= 15 if release else False
    needs = [Need("macOS 15 or later", recent,
                  release if recent else f"this is macOS {release or 'of an unknown version'}")]
    app = macos.app_program(cfg)
    needs.append(Need(HELPER, os.path.exists(app),
                      app if os.path.exists(app) else
                      f"it is not at {app}; build it with `jobos client helper build`"))
    return needs + _can(ffmpeg, "encoders", {"h264_videotoolbox": "to encode the pictures",
                                            "libopus": "to encode the sound"})


def _windows(ffmpeg: str | None) -> list[Need]:
    return (_can(ffmpeg, "encoders", {"libx264": "to encode the pictures",
                                     "libopus": "to encode the sound"})
            + _can(ffmpeg, "filters", {"ddagrab": "to read the screen"})
            + _can(ffmpeg, "devices", {"gdigrab": "to read the screen where the first way "
                                                  "gives no picture"}))
