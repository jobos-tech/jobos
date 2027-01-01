"""What the recorder needs on this computer, and whether it is there.

The recorder is Python and needs no Python package, but it works through programs of the
system: `ffmpeg` everywhere, and per system what the capture module's own description names.
Without ffmpeg the recorder does not start. Any other one that is missing stops it from
recording and not from starting, and what the recorder can then say about it is not always
clear. `jobos client check` asks beforehand.

A recorder that starts at login need not find what this terminal finds. On Linux the service manager
gives it a `PATH` of its own, so the programs are looked for there (`autostart.login_path`). Without
such a manager they are looked for where this terminal looks.

The packages are those of Debian and Ubuntu, where they were tried. Other distributions have the
same programs under their own names. Where the computer has the package manager for which JobOS
knows the names, `apt`, `winget` or Homebrew, one line installs all that is missing (`one_line`),
and what is said of each need is what it is for. Elsewhere each need names its package.

A Windows can be without `winget`. No line is named there: JobOS fetches ffmpeg itself, and the
setup asks whether it shall (`Need.fetched`).

A Mac comes without Homebrew and without Apple's command line tools, with which the helper
application is built. Homebrew's own installer brings both, so there the line runs that one first.
The installer refuses an account that does not administer the Mac, and root, and every Mac with an
Intel processor. Whoever runs this there is told so and is given no line.
"""

from __future__ import annotations

import contextlib
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, replace
from typing import Iterable, NamedTuple

from jobos import app_control, autostart, paths, programs
from jobos.client.recorder import modules


@dataclass(frozen=True)
class Need:
    what: str
    found: bool
    detail: str = ""
    """Where it is, when found; what to do about it, when not."""
    checked: bool = True
    """False for what JobOS cannot look into. It counts as found, and `detail` says so."""
    packages: tuple[str, ...] = ()
    """The packages that bring it, where it is missing or cannot be looked into and this computer
    has the package manager that knows them, or is given it by the same line."""
    waits: bool = False
    """Whether it can be brought only once Homebrew is there."""
    spare: bool = False
    """Whether the recorder records without it as this computer is now. `detail` says when it is
    needed."""
    fetched: bool = False
    """Whether JobOS fetches it itself where it is missing (`jobos.own_ffmpeg`)."""

    def line(self) -> str:
        """The line about it, as `jobos client check` and `jobos setup` show it."""
        mark = "unknown" if not self.checked else "ok" if self.found else "missing"
        return f"{mark:8} {self.what}{': ' if self.detail else ''}{self.detail}"


HELPER = "the helper application"
"""What the need for the helper application of macOS is called. It is the one need that
JobOS can bring itself, with `jobos client helper build`."""


_MANAGERS = {"linux": ("apt", "ffmpeg"), "darwin": ("brew", "ffmpeg"),
             "win32": ("winget", "Gyan.FFmpeg")}
"""The package manager of each system for which JobOS knows names, with its name for ffmpeg."""

_INSTALLER = "https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh"
_HOMEBREW = f'/bin/bash -c "$(curl -fsSL {_INSTALLER})"'
"""The line with which its makers have Homebrew installed, as https://brew.sh shows it."""


class First(NamedTuple):
    """A package manager that this computer lacks. It has to come first, before it can bring what
    the recorder needs."""

    name: str
    line: str
    """What brings it, as its makers give it."""
    says: str
    """What stands above the line: what it brings, what it asks for and how long it takes."""
    failed: str
    """The sentence for a run of the line after which it is still not there."""
    installer: str = ""
    """The address of its installer, where the line would hide that this cannot be fetched
    (`unfetched`)."""
    refuses: str = ""
    """Why it cannot be brought here or in this account, and what to do then: its name and what
    follows, for the end of the sentence about the need that it would bring. No line is named
    then."""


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
    needs = [Need("ffmpeg", True, ffmpeg) if ffmpeg else _no_ffmpeg(cfg["ffmpeg"], system)]
    if of_a_package(cfg):
        # Asked with the ffmpeg that the recorder would start.
        return needs + [Need(*need) for need in modules.needs(
            dict(cfg, ffmpeg=ffmpeg or cfg["ffmpeg"]))]
    if system == "linux":
        return needs + _linux(cfg, ffmpeg)
    if system == "darwin":
        return needs + _macos(cfg, ffmpeg)
    if system == "win32":
        try:
            return needs + _windows(ffmpeg)
        except OSError as error:
            return [Need("ffmpeg", False, _refusal(ffmpeg, error))]
    return needs + [Need(f"a capture module for {system}", False,
                         "JobOS records on Linux, macOS and Windows")]


def programs_gone(cfg: dict, system: str = sys.platform) -> list[str]:
    """What is missing of the programs that the recorder with the settings `cfg` starts, by their
    names. This is for the status, which is asked for often: only the files are looked for, and no
    program is started for what it can do, as `check` does."""
    path = autostart.login_path() if system == "linux" else None
    gone = [] if programs.find(cfg["ffmpeg"], system, path) else ["ffmpeg"]
    if of_a_package(cfg):
        return gone
    if system == "linux":
        from jobos.client.recorder import linux

        kind = linux.local_session()[1]
        gone += [name for name, (_use, _package, of) in _PROGRAMS.items()
                 if of in (None, kind) and not programs.find(name, "linux", path)]
    if system == "darwin":
        from jobos.client.recorder import macos

        gone += [] if os.path.exists(macos.app_program(cfg)) else [HELPER]
    return gone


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
    elif all(need.spare for need in missing):
        them = "it" if len(missing) == 1 else "them"
        return (f"{len(missing)} of {len(found)} missing. The recorder records without {them} now.",
                False)
    elif of_a_package(cfg):
        # Whether the module of a package can be made without them is not known here.
        then = "records once they are there"
    else:
        then = "starts all the same, and records once they are there"
    count = f"{len(missing)} of {len(found)} missing. " if missing else ""
    return f"{count}The recorder {then}.", True


def fetches(found: list[Need]) -> bool:
    """Whether JobOS itself fetches some of what `check` has `found` missing."""
    return any(need.fetched and not need.found for need in found)


def one_line(found: list[Need], system: str, again: bool = False) -> str:
    """The line that installs all of what `check` has `found` missing, or could not look into, as
    far as packages bring it. Empty where none does.

    `apt` installs what its lists have. A new system can be without them, and what older ones name
    can be gone from the server. So the lists are fetched first where `apt` cannot plan the install
    by those that are there, and `again`, once a run of the line has not brought everything. They
    are not fetched every time, because that takes a while. The two commands stand behind a `;`: a
    source that is gone ends the first with an error, and the others go on giving packages."""
    names = list(dict.fromkeys(name for need in found if not (need.found and need.checked)
                               for name in need.packages))
    if not names:
        return ""
    if system == "win32":
        # winget is told its own source. One that knows a second source stops where that one does
        # not answer, installs nothing, and asks for this option.
        return f"winget install {names[0]} --source winget"
    if system == "darwin":
        if manager := first(system):
            # By its path, because this terminal does not find it by its name. Homebrew would ask
            # once more before it installs ffmpeg, after minutes in which nobody was asked anything.
            # An older one ignores the variable, and would refuse the option `--no-ask`.
            return (f"{manager.line} && HOMEBREW_NO_ASK=1 {programs.HOMEBREW[0]}/brew install "
                    f"{names[0]}")
        return f"{_brew()} install {names[0]}"
    line = f"sudo apt install {' '.join(names)}"
    return line if not again and _planned(names) else f"sudo apt update; {line}"


def above(found: list[Need], line: str, system: str) -> str:
    """What is said above that line: what of all that is missing it installs, and that it asks for a
    password. Of one that brings a package manager first it is what `first` says."""
    if manager := first(system):
        return manager.says
    missing = [need for need in found if not need.found]
    brought = [need.what for need in missing if need.packages]
    what = "what is missing" if len(brought) == len(missing) else modules._and(brought)
    password = ", and asks for your password" if "sudo " in line else ""
    return f"This line installs {what}{password}:"


def command(line: str, system: str) -> list[str]:
    """How a program starts that line, so that it does what it does in a terminal. On Windows the
    program is named by its path, because Windows looks for a name in the current directory
    first."""
    if system != "win32":
        return ["sh", "-c", line]
    name, *words = shlex.split(line)
    return [programs.find(name) or name, *words]


FETCH_SECONDS = 30
"""How long the look may take whether an installer can be fetched, which is a small file. A network
that lets programs out through a proxy alone can leave a request without any answer."""


def unfetched(installer: str) -> str:
    """Why the installer at this address cannot be fetched, in the words of `curl`. Empty where it
    can.

    It is asked before a line is run in which a shell runs what `curl` brings. Without a network
    that is nothing, which ends well, and the line goes on with a program that is not there. The
    last words that the person read would be about that one, and not about the network."""
    try:
        done = subprocess.run(["curl", "-fsSL", "--max-time", str(FETCH_SECONDS), "-o", os.devnull,
                               installer], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, encoding="utf-8", errors="replace")
    except OSError as error:
        return paths.refused(error) or str(error)
    if done.returncode == 0:
        return ""
    said = re.sub(r"^curl: \(\d+\) ", "", done.stderr.strip().rpartition("\n")[2])
    return said or f"`curl` ended with status {done.returncode}"


def broke_off(system: str) -> str:
    """What is said once that line has not ended well, in one sentence."""
    manager = first(system)
    return manager.failed if manager else (
        "The line did not end well, and what it said last stands above.")


def _planned(names: list[str]) -> bool:
    """Whether `apt` can plan an install of these packages by its lists. That needs no right."""
    try:
        return subprocess.run(["apt-get", "-s", "install", *names], stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _not_installed(names: Iterable[str]) -> tuple[str, ...]:
    """Those of these packages that the system does not list as installed. Named in an install, one
    that is there would be upgraded."""
    try:
        said = subprocess.run(
            ["dpkg-query", "-W", "-f", "${Package} ${db:Status-Status}\n", *names],
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace",
            timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        said = ""
    there = {row.removesuffix(" installed") for row in said.splitlines()}
    return tuple(name for name in names if name not in there)


def _has_manager(system: str) -> bool:
    """Whether this computer has the package manager for which JobOS knows names."""
    if system == "darwin":
        return _brew() is not None
    return system in _MANAGERS and bool(programs.which(_MANAGERS[system][0]))


def _brew() -> str | None:
    """How this terminal starts Homebrew: by its name, or by its path where the person has not put
    its directory on the `PATH`. None where this Mac has none."""
    return "brew" if shutil.which("brew") else programs.find("brew", "darwin")


def first(system: str) -> First | None:
    """The package manager that has to come first. None where this computer has the one for which
    JobOS knows names, and where JobOS knows no way to it or does without."""
    if system != "darwin" or _has_manager(system):
        return None
    from jobos.client.recorder import macos_build

    # Measured on macOS 27.3.1: 706 MB in 4 minutes 52 seconds, 538 MB of them Apple's tools.
    tools, fetches, takes = (("", 200, "two") if macos_build._has_tools() else
                             (" with Apple's command line tools,", 700, "five"))
    return First("Homebrew", _HOMEBREW, (
        f"This line installs Homebrew (https://brew.sh){tools} and then ffmpeg. It asks for your "
        "password, which does not show while you type it, and then for Return. It needs an account "
        f"that administers this Mac, as yours does. It fetches about {fetches} MB and takes about "
        f"{takes} minutes with a fast connection:"), (
        "Homebrew was not installed, because its installer broke off, as it does without the "
        "password or where the network goes away: what it said last stands above."),
        _INSTALLER, _refused_by_homebrew())


def _is_fetched(system: str) -> bool:
    """Whether JobOS fetches ffmpeg itself on this computer: a Windows without `winget`."""
    return system == "win32" and not _has_manager(system)


def _refused_by_homebrew() -> str:
    """Why Homebrew's installer would end at once on this Mac or in this account, and what to do
    then (`refuses` of `First`). Empty where it would go on. It wants `sudo`, which a Mac gives to
    the accounts that administer it: those of the group with the number 80."""
    if platform.machine() != "arm64":
        return ("Homebrew (https://brew.sh), whose installer takes no Mac with an Intel processor: "
                "install one from elsewhere")
    if os.geteuid() == 0:
        return ("Homebrew (https://brew.sh), whose installer does not run as root: run this again "
                "in your own account, without `sudo`")
    if 80 not in os.getgroups():
        return ("Homebrew (https://brew.sh), and somebody who administers this Mac has to install "
                "the two, because this account may not")
    return ""


def _brought(what: str, use: str, *packages: str) -> Need:
    """The need for something of Linux that is missing and that these packages bring. `use` is what
    it is for."""
    if _has_manager("linux"):
        return Need(what, False, use, packages=packages)
    return Need(what, False, f"{use}. Debian and Ubuntu: sudo apt install {' '.join(packages)}")


def _no_ffmpeg(name: str, system: str) -> Need:
    """The need for an ffmpeg that is not found by `name`. A package or JobOS itself brings the one
    that is looked up by its own name, and none at a place that the settings name."""
    manager = first(system)
    if name == "ffmpeg" and _is_fetched(system):
        return Need("ffmpeg", False, no_ffmpeg(name, system, in_line=True), fetched=True)
    if name == "ffmpeg" and (manager or _has_manager(system)):
        use = no_ffmpeg(name, system, in_line=True)
        if manager and manager.refuses:
            return Need("ffmpeg", False, f"{use}. It comes with {manager.refuses}")
        return Need("ffmpeg", False, use, packages=_MANAGERS[system][1:])
    return Need("ffmpeg", False, no_ffmpeg(name, system))


def no_ffmpeg(name: str, system: str, in_line: bool = False) -> str:
    """What to do where the recorder would find no ffmpeg by `name`, the word in its settings. Where
    this terminal finds one all the same, that one is named, and why it does not count. `in_line`
    says that below it stands what brings one, so that no command is named here."""
    how = {"linux": "Debian and Ubuntu: sudo apt install ffmpeg",
           "darwin": "with Homebrew: brew install ffmpeg",
           "win32": "winget install Gyan.FFmpeg --source winget, then open a new terminal"}.get(
               system)
    if first(system) or _is_fetched(system):
        # No command of a package manager that is not there. The check says what brings the ffmpeg
        # that is looked up by its own name.
        how = "`jobos client check` says how" if name == "ffmpeg" else ""
    # Only what was tried is named. For another system the sentence names no package.
    named = f" ({how})" if how and not in_line else ""
    found = programs.find(name, system)
    if found:
        return (f"{_NOT_AT_LOGIN.format(found)}Install the system's{named}, or name that path as "
                "\"ffmpeg\" in the recorder's settings")
    found = programs.of_hermes(name)
    if found:
        # Its path is not offered for the settings: the agent's next version has another one.
        return (f"this terminal finds {found}, which belongs to a Hermes agent and not to this "
                f"computer. Install the computer's own{named}")
    if in_line:
        return ("it makes the recordings. Where it lies elsewhere, name its place as \"ffmpeg\" in "
                "the recorder's settings")
    return f"install it{named} or name its place as \"ffmpeg\" in the recorder's settings"


_NOT_AT_LOGIN = "this terminal finds {}, and a program that starts at login does not. "
"""What is said first of a program that this terminal finds and the recorder would not."""


REFUSED = 4551
"""ERROR_SYSTEM_INTEGRITY_POLICY_VIOLATION: Smart App Control, or a policy of the company that the
computer belongs to, does not let Windows run a file."""


def _refusal(ffmpeg: str, error: OSError) -> str:
    """What is said of an ffmpeg that Windows does not run with this `error`."""
    smart = (" Smart App Control does that with a file that it does not know yet, as with a new "
             "version for some hours.") if app_control.state() == app_control.ON else ""
    return (f"Windows does not run {ffmpeg}: {error.strerror}.{smart} Once it does, start the "
            "recorder again with `jobos client autostart on`")


def listed(ffmpeg: str | None, what: str) -> set[str]:
    """The names in one of ffmpeg's lists: `encoders`, `devices` or `filters`. Raises the `OSError`
    with the number `REFUSED`, and no other.

    Every line of such a list is a column of flags and then the name.
    """
    if not ffmpeg:
        return set()
    try:
        shown = subprocess.run([ffmpeg, "-hide_banner", f"-{what}"], stdin=subprocess.DEVNULL,
                               capture_output=True, encoding="utf-8", errors="replace",
                               timeout=30).stdout
    except (OSError, subprocess.SubprocessError) as error:
        if getattr(error, "winerror", None) == REFUSED:
            raise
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


_PROGRAMS = {
    "pactl": ("it tells which sound devices are in use", "pulseaudio-utils", None),
    "loginctl": ("it tells who is logged in at the screen", "systemd", None),
    "xdpyinfo": ("it tells whether the display answers", "x11-utils", "x11"),
    "gst-launch-1.0": ("it reads the screen that the desktop shares", "gstreamer1.0-tools",
                       "wayland")}
"""The programs of Linux that the recorder starts beside ffmpeg, each with what it does, its package
and the kind of login that needs it, None for every one."""


def _program(name: str, path: str | None) -> Need:
    """The need for one of `_PROGRAMS`, which is looked for on `path`, or on the `PATH` of this
    terminal where that is None."""
    use, package, _kind = _PROGRAMS[name]
    found = programs.find(name, "linux", path)
    if found:
        return Need(name, True, found)
    here = programs.find(name, "linux")
    return _brought(name, f"{_NOT_AT_LOGIN.format(here)}{use[0].upper()}{use[1:]}" if here
                    else use, package)


_ENCODER = "x264enc"

_ELEMENTS = {
    "pipewiresrc": ("gstreamer1.0-pipewire", "it takes the pictures from the desktop"),
    "videorate": ("gstreamer1.0-plugins-base", "it keeps the pictures at the rate of a recording"),
    "videoconvert": ("gstreamer1.0-plugins-base", "it converts the colors of the pictures"),
    _ENCODER: ("gstreamer1.0-plugins-ugly", "it encodes the pictures"),
    "h264parse": ("gstreamer1.0-plugins-bad", "it prepares the encoded pictures for the file")}
"""The parts of GStreamer that the recorder uses on Wayland, each with its package and with what it
does, in the order in which the pictures go through them."""

INSPECT_SECONDS = 120
"""How long `gst-inspect-1.0` may take for an answer. Its first run on a computer reads every plugin
of GStreamer, which took two seconds for 273 of them on a fast computer and takes longer from a slow
disk. A later run reads what the first one has kept."""


_WITHOUT_THE_ENCODER = (
    "JobOS records without it while GNOME runs JobOS's extension. Once GNOME does not, it encodes "
    "the pictures, and no picture is recorded without it")
"""What is said of `_ENCODER` where GNOME runs the extension. There the recorder reads the pictures
as they are and has ffmpeg encode them (`gnome.pipeline`), and nowhere else on Wayland."""


def _element(name: str, there: set[str]) -> Need:
    """The need for one of `_ELEMENTS`, of which GStreamer has those that are `there`."""
    from jobos.client.recorder import gnome_extension

    what, (package, use) = f"GStreamer's {name}", _ELEMENTS[name]
    if name in there:
        return Need(what, True)
    if name == _ENCODER:
        with contextlib.suppress(OSError):      # GNOME's settings cannot be read
            if gnome_extension.on_wayland() == "runs":
                return replace(_brought(what, _WITHOUT_THE_ENCODER, package), spare=True)
    return _brought(what, use, package)


def _elements(inspect: str) -> set[str] | None:
    """Those of `_ELEMENTS` that GStreamer has, as its program `inspect` tells. None where that
    gives no answer. It is asked for no other element then, because each could take as long."""
    there = set()
    for element in _ELEMENTS:
        try:
            told = subprocess.run([inspect, "--exists", element], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  timeout=INSPECT_SECONDS)
        except (OSError, subprocess.SubprocessError):
            return None
        if told.returncode == 0:
            there.add(element)
    return there


def _linux(cfg: dict, ffmpeg: str | None) -> list[Need]:
    from jobos.client.recorder import front_x11, linux

    needs = _can(ffmpeg, "encoders", {"libx264": "to encode the pictures",
                                     "libopus": "to encode the sound"})
    needs += _can(ffmpeg, "devices", {"pulse": "to read the sound"})
    path = autostart.login_path()
    needs += [_program("pactl", path), _program("loginctl", path)]
    if not needs[-1].found:
        return needs
    _session, kind, _locked = linux.local_session()
    if kind == "x11":
        needs += _can(ffmpeg, "devices", {"x11grab": "to read the screen"})
        needs.append(_program("xdpyinfo", path))
        needs.append(Need("libxcb", True) if front_x11.there() else _brought(
            "libxcb", "it asks the display for its size and its windows", "libxcb1"))
    elif kind == "wayland":
        needs.append(_program("gst-launch-1.0", path))
        inspect = shutil.which("gst-inspect-1.0")
        there = _elements(inspect) if inspect else None
        if there is not None:
            needs += [_element(name, there) for name in _ELEMENTS]
        else:
            # Nothing is known about the elements then. Their packages may all be installed, so
            # none of them is said to be missing. Nor is the program, because the recorder never
            # starts it: only this check does. The line that brings `gst-launch-1.0` brings the
            # program with it, and those of the packages that are not installed.
            line = needs[-1].packages
            why = (", because `gst-inspect-1.0` gave no answer. Run this check again later"
                   if inspect else " without `gst-inspect-1.0`" + (
                       "" if line else ". Debian and Ubuntu: sudo apt install gstreamer1.0-tools, "
                                       "then run this check again"))
            needs.append(Need("GStreamer's elements", True,
                              f"they read and encode the screen, and could not be checked{why}",
                              checked=False, packages=_not_installed(dict.fromkeys(
                                  package for package, _ in _ELEMENTS.values())) if line else ()))
        # The one that the recorder takes, and no other that has them.
        python = linux.holder_python(cfg)
        what = "a Python with the D-Bus and GLib bindings"
        if linux.has_bindings(python):
            needs.append(Need(what, True, python))
        elif cfg.get("holder_python"):
            needs.append(Need(what, False,
                              f"{python} cannot import them. \"holder_python\" in the recorder's "
                              "settings names it, and the recorder takes no other: name one that "
                              "can, or remove the setting"))
        else:
            needs.append(_brought(what, "it asks the desktop to share the screen", "python3-dbus",
                                  "python3-gi"))
    else:
        needs.append(Need("a login at this computer's screen", False,
                          "run this in a terminal of the desktop that is to be recorded; "
                          "a login over SSH has no screen"))
    return needs


def _macos(cfg: dict, ffmpeg: str | None) -> list[Need]:
    from jobos.client.recorder import macos, macos_build

    release = platform.mac_ver()[0]
    recent = int(release.split(".")[0] or 0) >= 15 if release else False
    needs = [Need("macOS 15 or later", recent,
                  release if recent else f"this is macOS {release or 'of an unknown version'}")]
    app = macos.app_program(cfg)
    if os.path.exists(app):
        needs.append(Need(HELPER, True, app))
    else:
        # A Mac with an Intel processor is given no Homebrew, and so none of the tools with it.
        waits = (not ffmpeg and cfg["ffmpeg"] == "ffmpeg" and first("darwin") is not None
                 and platform.machine() == "arm64" and not macos_build._has_tools())
        needs.append(Need(HELPER, False, f"it is not at {app}; " + (
            "it is built with Apple's command line tools, which come with Homebrew" if waits else
            "build it with `jobos client helper build`"), waits=waits))
    return needs + _can(ffmpeg, "encoders", {"h264_videotoolbox": "to encode the pictures",
                                            "libopus": "to encode the sound"})


def _windows(ffmpeg: str | None) -> list[Need]:
    return (_can(ffmpeg, "encoders", {"libx264": "to encode the pictures",
                                     "libopus": "to encode the sound"})
            + _can(ffmpeg, "filters", {"ddagrab": "to read the screen"})
            + _can(ffmpeg, "devices", {"gdigrab": "to read the screen where the first way "
                                                  "gives no picture"}))
