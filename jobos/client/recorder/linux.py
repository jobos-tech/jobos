"""Capture on Linux: where pictures and sound come from, and when recording is allowed.

A writer's ffmpeg reads the sound itself from PulseAudio, or from PipeWire through its
PulseAudio interface: what the default output plays, and the default input.

On X11 nothing has to be granted, and ffmpeg can read the display. One ffmpeg does so and writes raw
pictures, and the writer's own encodes them. Between the two is a feeder, this module run with the
verb `screen`, which has each picture in hand before it is encoded. While a window of an application
can be seen that the person has left out of the recording, it writes a plain picture in the place of
each one (`jobos.client.recorder.front`).

On Wayland a program sees the screen only through a ScreenCast session of the desktop portal, which
a person grants in the desktop's own dialog. Two programs serve that case. Both are this module, run
with a verb:

    hold    opens the ScreenCast session, keeps it open, and gives each feeder a PipeWire
            connection to it
    feed    reads the session's pictures through GStreamer, encodes them as H.264 and writes
            them to the writer's ffmpeg, which only cuts the files

A desktop on Wayland tells no program its windows, and nothing is left out of what `feed` writes. On
GNOME an extension of JobOS's own can tell them. Where it answers, `gnome.py` has the feeder that
takes the place of `feed`, and the writer's ffmpeg encodes what that one lets through.

The holder is a process of its own because it alone needs the D-Bus and GLib bindings (`dbus`
and `gi`), which come as packages of the distribution, and because its dialog may stay open
for as long as the person likes while the supervisor goes on with its passes.

One feeder serves a session from its first file to its last. A desktop sends a picture when a
share opens and when the screen changes, so a second reader of the same share would see nothing
for as long as the screen stands still. For the same reason a feeder that has to be replaced is
given a new session and not the old one.

The portal hands out a restore token with every session it starts. The token is kept, so the
person is asked once and later sessions open without the dialog.

A desktop ends a share when the person says so at its sharing sign, and it ends one by itself,
when the screen goes dark and when the arrangement of the screens changes. The portal reports
every end alike. The holder therefore asks the desktop about that moment and passes on what
explains the end, and only an end that nothing explains pauses the recording.

While the screen is dark GNOME refuses a share, and the saved token is lost with the request that
it refuses. The holder therefore opens a session from the token only once the screen is back.

The module asks `loginctl` and `systemctl --user` about the session, `pactl` about the default
sound devices, and `hyprctl` where Hyprland runs. The feeder `feed` runs `gst-launch-1.0` and needs
GStreamer's PipeWire source and its x264 encoder. The setting `python` names the interpreter
of the feeder, and of the holder too if it can import `dbus` and `gi`. If it cannot, as one in
a virtual environment usually cannot, the holder runs with the system's interpreter, or with
the one that the setting `holder_python` names.

The state directory holds three files of this module:

    capture.json           the last `Capture.report`, for programs that wait for an answer
    portal-token           the restore token
    portal-tokens.json     one for each set of screens (`permissions`)
    allow-screen.request   `{"id": "<text>"}`, written by a program that asks for the dialog on
                           the person's behalf. `capture.json` answers with the same id as
                           `consent_request`, and the request file is removed.
"""

from __future__ import annotations

import ast
import contextlib
import ctypes
import json
import math
import os
import re
import select
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

from jobos import files, paths, ring
from jobos.client import pairing
from jobos.client.recorder import (calls, calls_linux, counted, devices_linux, front, front_gnome,
                                   front_x11, helper, helper_environment, listening, monitors,
                                   screens, shared)
from jobos.client.recorder.permissions import Permissions

DISPLAYS = ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE")
"""The variables that name a session's display, and the Hyprland instance that draws it, which
`hyprctl` needs."""

SCREENS = "screens.json"
"""The file in the directory `front` in which the feeder of an X display notes for the recorder what
there is to say of the screens (`screens.told`)."""

PARTLY = ("{} of your {} screens {} recorded. `jobos client allow` has your desktop ask again "
          "which ones JobOS may see.")
"""What a person is told while a permission is in force that has fewer screens than there are."""

X11_SOCKETS = Path("/tmp/.X11-unix")
"""Where a local X server listens: display `:N` on the socket `X<N>`."""

OWN_DISPLAY = "display"
"""How the session id starts when the session is a display of the user's own X server and not
a login on a seat."""

NO_PICTURE = 3
NEW_FILE = 4
NOT_TOLD = 5
"""Exit codes by which a feeder asks for a fresh ScreenCast session: it got no picture at all,
its stream can no longer continue the file being written, or the desktop has not told it its windows
for so long that the next feeder is to do without them."""

SLEPT_SECONDS = 5
"""The stream repeats its last picture while the screen is still, so bytes arrive all the time.
When none arrive for this long, the stream has stopped, as it can when the screen changes its size.
How long the computer may sleep in between is said by `shared.SLEPT_SECONDS`."""

ENDS_AT_A_LEAP = ("asetpts='st(1,ld(1)+ld(2)*gt(abs(T-ld(0)),{seconds}));st(0,T);st(2,1);"
                  "PTS+ld(1)*10000000000/TB',atrim=end=5000000000")
"""The filters that each side of the sound goes through in ffmpeg. They end it where its time leaps
by more than so many seconds, forward as after a sleep of the computer, or back.

The samples have the time of the clock, and ffmpeg would go on with them in the file that was open,
which would then reach to the wake. A file goes only forward, so where the clock is set back it
would hold what follows at one moment, or get nothing for minutes. That is no rare case: Windows
keeps the local time in the clock of a computer, and a Linux beside it begins hours ahead east of
Greenwich until it has asked the network.

The first filter compares the time of each piece with that of the one before it. From a leap on it
moves all of them behind the end that the second filter has, which no clock shows before the year
2128, so the side ends with the last piece from before the leap. Once both sides have ended, ffmpeg
closes the file and ends as well. The recorder begins a new one: at once after a sleep
(`Capture._after_a_sleep`), and in its next pass where the clock was set.

`aselect` is made to leave pieces out, but in ffmpeg 8.0.1 it lets all of them through."""

DESCRIPTION = re.compile(rb"\x00\x00\x01\x67(.+?)(?=\x00\x00\x01)", re.S)
"""The unit of an H.264 byte stream that describes its pictures, their size among the rest. One
precedes every key frame, and the unit after it shows where it ends."""

BROKEN_OFF = re.compile(
    rb"\x00\x00\x01\x67(?:(?!\x00\x00\x01).)*\Z|\x00(?:\x00\x01?)?\Z", re.S)
"""The beginning of a description, or of a unit that can turn out to be one, at the end of what
has been read. The rest comes with the next read."""

CUT_AT_THE_WAKE_SECONDS = 2
"""How long after the second in its name a file can have its last write that ffmpeg cut when the
computer woke. Its writer ends right after that (`Capture._after_a_sleep`)."""

OPEN_SECONDS = 5
"""How long after its start the ffmpeg of the sound may take to open both sides in the sound server,
one after the other. Until then a side that the server does not list says nothing."""

FIRST_PICTURE_SECONDS = 20
"""How long a feeder waits for the first bytes of its stream."""

ANSWER_SECONDS = 120
"""How long the desktop has for each of its answers while a session is opened from a saved token.
GNOME's portal deletes the token when it is given it, and gives the next one with its last answer.
So whoever ends the request in between has lost the permission. The answer comes within half a
second, and on a busy computer it can take many. Where the token does not hold any more the desktop
shows its dialog, and the person can answer that in this time."""

ASKS_SECONDS = 10
"""After how long without an answer the desktop is taken to be asking the person."""

AGAIN_SECONDS, MOST_AGAIN_SECONDS = 5, 900
"""How long after an opening from the saved token that came to nothing, although no person refused
it, the next one is tried: twice as long after each further one, and no longer than the second. An
unlock and the end of a pause try it at once."""

LIGHT_SECONDS = 2
"""How long a screen that was dark has to be back before a session is opened."""

SCREENS_SECONDS = 2
"""How often it is looked whether the screens of a saved permission have come."""

LOGIND_SECONDS = 60
"""For how long what logind has said of the login goes on to count while it gives no answer."""

EXTENSION_SECONDS = 10
"""How often the desktop is asked whether it tells its windows by now, while a feeder runs to which
it did not."""

REPORT_SECONDS = 10
"""How old the last report of a recorder can be to say what is recorded at this moment. A running
one writes it in each pass."""

LOCKED_SECONDS = 0.5
"""How often the program `locked` asks the X display whether the screen is still locked."""

DARK_TRIES = 3
"""How often one holder has its opening from the saved token refused by a desktop whose screen
has just gone dark, before it answers as for any other refusal."""

UNFINISHED_TOKEN = re.compile(r"portal-token(s\.json)?\.[a-z0-9_]{8}\.tmp")
"""The name under which `files.write_atomic` writes the restore token, or those for each set of
screens (`permissions.LIST`), before it moves the file into its place."""

FORMS = {
    "bgr0": (b"BGR\0", 4, "format=bgr0"),
    "libx264": (b"I420", 1.5, "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p"),
    "vaapi": (b"NV12", 1.5, "scale=out_color_matrix=bt709:out_range=tv,format=nv12"),
}
"""The forms in which the feeder of an X display hands on its pictures, by the word with which the
recorder starts it (`Capture.feeder_command`): the four letters by which the stream names the form
(`shared.Dated`), how many bytes there are for each pixel, and the filters by which ffmpeg makes a
picture of that form.

`bgr0` is how nearly every X server has its pixels, so nothing is converted for a picture that is
passed over because it equals the one before it. The writer's ffmpeg codes the colors of the rest.

The other two have the names of encoders. They are for a recorder that was started before an update
and goes on with its own code, as one does that a person has started by hand. It starts the feeder
of the new JobOS with such a word, and its ffmpeg expects colors that are coded already."""

X264 = ("-c:v", "libx264", "-preset", "{video_preset}", "-crf", "{video_crf}", "-qmin", "{finest}",
        "-threads", "4", "-thread_type", "slice", *shared.COLORS)
"""The words by which the writer's ffmpeg encodes with x264, with the names of settings in braces.
`finest` is none of them, but made of `video_crf` (`shared.finest`).

x264 gets four threads that share each picture. By itself it takes three threads for every two
processors, each at work on a picture of its own, and holds back as many pictures as it has threads.
A screen at rest gives it one a second, so a file would grow for the first time after 22 seconds
with 4 processors and after 50 with 24. This way it is 13 seconds on every computer."""

ENCODERS = {
    "libx264": (shared.SCREEN_COLORS,
                ("-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", *X264)),
    "vaapi": (("-vaapi_device", "{vaapi_device}"),
              ("-vf", shared.CHIP_FILTERS,
               "-c:v", "h264_vaapi", "-rc_mode", "CQP", "-qp", "{video_qp}", "-bf", "0")),
}
"""How the picture of an X display is encoded, for each encoder that the supervisor chooses from
(`supervisor.Writer.video_encoder`): the words of the writer's ffmpeg before and after its input,
which are pictures in the form `bgr0`.

The film is the one that ffmpeg makes where it grabs and encodes in one program, as it does without
a capture module (`supervisor.Writer.video_command`). Both code the colors by BT.709 in limited
range, and the film says so (`shared.COLORS`)."""

AS_THEY_COME = ("-enc_time_base", "1:1000", "-g", "600", "-force_key_frames",
                "expr:gte(t,n_forced*{gop_seconds})")
"""The words of the writer's ffmpeg for pictures that do not come at a fixed rate. Each keeps its
time to the millisecond, and the time brings the key frames: `-g` counts pictures, and is an upper
bound that stays out of the way.

`-fps_mode` is not among them. ffmpeg has it since its release 5.1, and distributions with an older
one are in use. The supervisor adds the word that the ffmpeg here has
(`supervisor.as_they_come`)."""

NOWHERE = 0, 0, 0, 0
"""The box of a window of which nothing can be seen."""

SYSTEM_PYTHON = "/usr/bin/python3"
"""The distribution's interpreter, which can import the distribution's `dbus` and `gi`."""

NO_ONES = "/"
"""The directory in which that one is started. Before Python 3.11 it takes a module out of the
present directory first, whatever `helper_environment` says. That can be one into which others put
files, such as that of the downloads. In this one only the system has some."""

NO_BINDINGS = ("the interpreter {python} lacks a binding of the desktop ({lacking}). Debian and "
               "Ubuntu: sudo apt install python3-dbus python3-gi, or name an interpreter that has "
               "them as \"holder_python\" in the recorder's settings")
"""What the holder answers when it cannot import `dbus` or `gi`. The status reports it, so
it says what to do about it."""


def has_bindings(python: str) -> bool:
    """Whether the interpreter `python` can import what the holder needs."""
    try:
        tried = subprocess.run(
            [python, "-c", "import dbus, dbus.mainloop.glib, gi.repository.GLib"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env=helper_environment(dict(os.environ)), cwd=NO_ONES, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    return tried.returncode == 0


def holder_python(cfg: dict) -> str:
    """The interpreter that runs the holder, the one program that needs `dbus` and `gi`.

    Those bindings are packages of the distribution, which the system's interpreter can import
    and one in a virtual environment usually cannot. The setting `holder_python` names an
    interpreter, and that one is taken whether it has the bindings or not. Without the setting
    the recorder's own is taken if it has them, and the system's otherwise. Where neither has
    them it is the recorder's own.
    """
    named = cfg.get("holder_python")
    if named:
        return named
    own = cfg.get("python") or sys.executable
    return next((python for python in (own, SYSTEM_PYTHON) if has_bindings(python)), own)


def _read(path: Path) -> dict:
    """The JSON object in `path`; an empty one when the file is missing, unreadable or holds
    anything else. These files are written by other programs and by earlier runs."""
    try:
        value = files.read_json(path)
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _ask(*command: str) -> str:
    """What a system command prints. Raises OSError when it fails, and TimeoutError, which is one,
    when it takes longer than two seconds."""
    try:
        return subprocess.check_output(command, text=True, stderr=subprocess.DEVNULL,
                                       timeout=2).strip()
    except subprocess.TimeoutExpired as late:
        raise TimeoutError(str(late)) from late
    except subprocess.SubprocessError as error:
        raise OSError(str(error)) from error


def _output(*command: str) -> str:
    """The same for a caller to whom a failure is as if nothing was printed."""
    try:
        return _ask(*command)
    except OSError:
        return ""


class NoAnswer(Exception):
    """logind has not told how it stands with a login that it told of before."""


class Declined(Exception):
    """A person has said no in the desktop's dialog."""


class NoScreen(Exception):
    """What the person has chosen in the desktop's dialog is no screen of theirs. The text says what
    it is, as the reason for which the screen is not shared."""


class OtherScreens(Exception):
    """The saved permission does not fit the screens that are there any more. The desktop has not
    been given it."""


def session_and_idleness(known: str = "") -> tuple[str, str, bool, bool]:
    """The session to record, as `(id, type, locked, idle)`: this user's graphical login on a
    seat.

    The login that is in front of its seat is taken. Failing that it is the first local one,
    which then counts as locked whatever logind's `LockedHint` says: a display manager can lock
    by starting its greeter on another virtual terminal without setting the hint, as LightDM
    does, and an X11 session that is not in front records black pictures.

    The logins are logind's, because nothing else tells a login at the screen from the rest.
    The user's service manager outlives a login and is started by an ssh login too, and
    `graphical-session.target` is not active in every desktop.

    Without a graphical login, a display of the user's own X server counts (`own_display`). It
    is never locked: the virtual display behind a remote desktop has no seat that another
    session could be in front of.

    `idle` is logind's `IdleHint`, by which a desktop says that nobody has used the computer
    for a while.

    With neither, the id is "" and the type "none".

    `known` is the id of the session that was found last. Where that is a login and logind gives
    no answer about it now, as on a computer that is busy for some seconds, NoAnswer is raised:
    that is no word of its end.
    """
    found, own = ("", "none", False, False), known.startswith(OWN_DISPLAY)
    listed, late = "", False
    try:
        listed = _ask("loginctl", "list-sessions", "--no-legend", "--no-pager")
    except OSError as error:
        if known and not own:
            raise NoAnswer from error
        late = isinstance(error, TimeoutError)
    for line in listed.splitlines():
        fields = line.split()
        if len(fields) < 2 or fields[1] != str(os.getuid()):
            continue
        sid = fields[0]
        try:
            shown = _ask("loginctl", "show-session", sid, "-p", "Seat", "-p", "Remote",
                         "-p", "Class", "-p", "Type", "-p", "Active", "-p", "State",
                         "-p", "LockedHint", "-p", "IdleHint")
        except OSError as error:
            if sid == known:
                raise NoAnswer from error
            late = late or isinstance(error, TimeoutError)
            continue
        props = dict(entry.split("=", 1) for entry in shown.splitlines() if "=" in entry)
        if (props.get("Remote") != "no" or not props.get("Seat") or props.get("Class") != "user"
                or props.get("Type") not in ("wayland", "x11")
                or props.get("State") == "closing"):
            continue
        active = props.get("Active") == "yes" or props.get("State") == "active"
        locked = props.get("LockedHint") == "yes" or not active
        idle = props.get("IdleHint") == "yes"
        if active:
            return sid, props["Type"], locked, idle
        if not found[0]:
            found = (sid, props["Type"], locked, idle)
    if not found[0]:
        env = display_environment()
        display = own_display(env)
        # Where logind was late, a login on Wayland can be there of which it has not told yet. The
        # X display beside its compositor is the one that this runs for X programs, and shows
        # nothing else.
        if display and (own or not late or "WAYLAND_DISPLAY" not in env):
            return f"{OWN_DISPLAY}{display}", "x11", False, False
    return found


def local_session() -> tuple[str, str, bool]:
    """The session to record, as `(id, type, locked)`: `session_and_idleness` tells of each."""
    return session_and_idleness()[:3]


def own_display(env: dict) -> str:
    """The display in `env` if an X server of this user draws it outside a login, else "".

    That is Xvfb or Xvnc behind a remote desktop. The display must be local (`:N`, no host
    part) and its socket must exist and belong to this user. That leaves out a display forwarded
    over ssh, the server of another account such as a display manager's greeter, and a server
    that has exited.
    """
    display = env.get("DISPLAY", "")
    match = re.fullmatch(r":(\d+)(?:\.\d+)?", display)
    if not match:
        return ""
    try:
        info = (X11_SOCKETS / f"X{match.group(1)}").lstat()
    except OSError:
        return ""
    return display if stat.S_ISSOCK(info.st_mode) and info.st_uid == os.getuid() else ""


def hyprland_locked(env: dict) -> bool:
    """Whether a lock screen covers a monitor of the Hyprland instance that `env` names.

    A lock screen on Hyprland does not always tell logind, so `LockedHint` can stay unset.
    While one covers a monitor, Hyprland lists `LOCK` among the reasons that monitor cannot be
    handed to a single window (`solitaryBlockedBy`). If Hyprland does not answer, the screen
    counts as unlocked.
    """
    if not env.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return False
    try:
        monitors = json.loads(subprocess.check_output(
            ["hyprctl", "-j", "monitors"], text=True, stderr=subprocess.DEVNULL, timeout=2,
            env={**os.environ, **env}))
    except (OSError, subprocess.SubprocessError, ValueError):
        return False
    return isinstance(monitors, list) and any(
        isinstance(monitor, dict) and "LOCK" in (monitor.get("solitaryBlockedBy") or ())
        for monitor in monitors)


def display_environment() -> dict:
    """The display variables that the session exported to the user's service manager.

    The recorder is started by that manager and not by the desktop, so its own environment
    lacks them or holds those of an earlier login.
    """
    shown = environment(_output("systemctl", "--user", "show-environment"))
    return {name: value for name, value in shown.items() if name in DISPLAYS and value}


def desktops() -> list[str]:
    """The names that the desktop of this login has for itself in `XDG_CURRENT_DESKTOP`, in small
    letters: `kde`, or `ubuntu` and `gnome`. A program that the desktop did not start, as one that
    was typed over ssh, has them from the user's service manager."""
    named = os.environ.get("XDG_CURRENT_DESKTOP") or environment(
        _output("systemctl", "--user", "show-environment")).get("XDG_CURRENT_DESKTOP", "")
    return [name for name in named.lower().split(":") if name]


def environment(printed: str) -> dict:
    """The variables that `systemctl --user show-environment` has printed, each as it is."""
    env = {}
    for line in printed.splitlines():
        name, _, value = line.partition("=")
        # A value with a blank, or with a sign that a shell reads as another, is printed as
        # `$'...'`. The escapes in it are those of a string in Python as well.
        try:
            env[name] = ast.literal_eval(value[1:]) if value.startswith("$'") else value
        except (ValueError, SyntaxError):
            pass
    return env


def _listed(cfg: dict) -> list[str]:
    """The applications on the list in force. None where no recorder has written it yet."""
    try:
        return files.read_json(Path(cfg["state_dir"], "front", "list.json"))["apps"]
    except (OSError, LookupError, TypeError):
        return []


def look(cfg: dict) -> tuple[list[front.Window], list[front.Box]]:
    """The windows on the desktop, from front to back, and the place of what is recorded of it, for
    a command that has to say what is open. Raises OSError with a sentence where the desktop does
    not tell it.

    Each window is there once, by the name that is on the list in force, where one of its names is.
    Otherwise it has the second word of its class on X11, and on GNOME the first name that the
    desktop has for it. One of which nothing can be seen has no place."""
    if local_session()[1] == "wayland":
        desktop = front_gnome.Desktop()
        try:
            # What the extension cannot tell within half a second it goes on looking at. A person
            # asks for every window, and the second answer has the rest.
            for _question in range(2):
                there = desktop.windows(lambda row: True)
        except OSError as error:
            raise OSError(f"GNOME did not tell which windows are open: {error}") from error
        finally:
            desktop.close()
        listed = _listed(cfg)
        # Which of its screens the desktop shows the recorder, no command is told.
        return [replace(one.window, app=next(
            (name for name in one.names if name.lower() in listed), one.window.app))
            for one in there], [front_gnome.EVERYWHERE]
    # The display that the recorder records. The command can have been typed over ssh.
    os.environ.update(display_environment())
    try:
        display = front_x11.Display()
        try:
            there = display.windows()
            screens_ = [recorded_part(display, screens.chosen(cfg))]
        finally:
            display.close()
    except OSError as error:
        raise OSError(f"The X server did not tell which windows are open: {error}") from error
    listed = _listed(cfg)
    seen = front.seen(front_x11.rows(there), screens_)
    return [replace(one.window, app=one.first if one.first.lower() in listed else one.window.app,
                    box=one.window.box if any(one.window is each for each in seen) else NOWHERE)
            for one in there], screens_


def every_monitor(display: front_x11.Display) -> list[screens.Screen]:
    """The screens that show an X display, as its server has them. Two that show the same part of
    it are one."""
    found: dict[front.Box, bool] = {}
    for box, main in display.monitors():
        found[box] = main or found.get(box, False)
    return [screens.Screen(box, box[2:], main) for box, main in found.items()]


def recorded_part(display: front_x11.Display, wanted: str) -> front.Box:
    """The part of an X display that is recorded, by what `screens.chosen` says: all of it, or what
    the main screen shows."""
    there = every_monitor(display) if wanted == screens.MAIN else []
    return screens.recorded(there, wanted)[0].box if there else (0, 0, *display.size())


def defaults() -> tuple[tuple[str, str], tuple[str, str]]:
    """The sound server's default output and default input, each as its name and its number, both
    "" when there is none.

    The server gives a device its number when it appears. A headset that was unplugged and is
    there again has its name back, but not its number, and what read from it before was moved to
    another device meanwhile or has lost its sound.
    """
    found = []
    for name, kind in ((_output("pactl", "get-default-sink"), "sinks"),
                       (_output("pactl", "get-default-source"), "sources")):
        listed = [line.split("\t") for line in _output("pactl", "list", "short", kind).splitlines()]
        found.append((name, next((line[0] for line in listed if line[1:2] == [name]), "")))
    return found[0], found[1]


def microphone(source: str) -> str:
    """The default input `source`, "" where it is the monitor of an output. A computer without a
    microphone has that one, and it would record the far side twice."""
    return "" if source.endswith(".monitor") else source


def _size_and_time(segment) -> tuple[int, float]:
    """The size and the time of the last write of a segment, which is either
    `(path, size, time)` or an object with `size` and `mtime`, as `jobos.ring.Segment` is."""
    if hasattr(segment, "mtime"):
        return segment.size, segment.mtime
    return segment[1], segment[2]


class Capture:
    """The capture side of one recorder on Linux.

    The supervisor calls `signal` on every pass. That finds the session, keeps the holder of
    the ScreenCast session in step with it and says whether recording is allowed. The other
    methods answer for a writer the supervisor is about to start or has just lost. The writers
    still cut and watch their own files.
    """

    audio_maps = shared.Capture.audio_maps
    """The far and the near side, as the filters of `audio_inputs` name them."""

    @classmethod
    def leaves_out(cls, cfg: dict) -> str:
        """As `shared.Capture` has it. On X11 every picture passes the judge of the feeder
        (`screen`), and in the place of those that it holds back stands a plain one. So it is on
        Wayland where GNOME has the extension that tells its windows, and there alone.

        While a film is recorded on Wayland, it is as its feeder has it (`report`), whether or not
        the extension answers at this moment."""
        said = _read(Path(cfg["state_dir"], "capture.json"))
        if "leaves_out" in said and abs(time.time() - said["updated_at"]) < REPORT_SECONDS:
            return said["leaves_out"]
        kind = local_session()[1]
        return "plain" if kind == "x11" or kind == "wayland" and front_gnome.there() else ""

    @classmethod
    def every_screen(cls, cfg: dict) -> list[screens.Screen]:
        """As `shared.Capture` has it. An X display is recorded as it is, with its screens where the
        person has put them, and not as `screens.arrange` would put them."""
        if local_session()[1] == "wayland":
            raise screens.Unknown(
                "On Wayland your desktop asks you which of your screens JobOS may see. Those are "
                "recorded, in one picture. `jobos client allow` has it ask again."
                if front_gnome.there() else
                "On Wayland your desktop asks you which screen JobOS may see, and that one is "
                "recorded.")
        # The display that the recorder records. The command can have been typed over ssh.
        os.environ.update(display_environment())
        try:
            display = front_x11.Display()
            try:
                there = every_monitor(display)
            finally:
                display.close()
        except OSError as error:
            raise OSError(f"The X server did not tell its screens: {error}") from error
        if not there:
            raise screens.Unknown("The whole X display is recorded, with every screen on it.")
        return there

    def __init__(self, cfg, writers, die_with_parent):
        self.cfg = cfg
        self.video, self.audio = writers
        self.die_with_parent = die_with_parent
        state = Path(cfg.get("state_dir") or paths.dirs().state)
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        # The two clocks of `shared.Rounds` at the last look, and when the computer fell asleep since
        # then, until a pass has seen to that (`_after_a_sleep`). `woke` says that this pass has.
        self.clocks = awake(), time.monotonic()
        self.slept_from, self.woke = 0.0, False
        self.hears = devices_linux.Devices(die_with_parent)
        self.status = state / "capture.json"
        self.token = state / "portal-token"
        self.request = state / "allow-screen.request"
        self.front = state / "front"    # with the list of what is left out of the picture
        self.given = screens.ALL        # what the last feeder of an X display was to record
        self.tells = False              # whether the feeder goes by the windows of the desktop
        self.told_in = ""               # the login in which the desktop has told them, until a
                                        # feeder has waited for them in vain
        self.waited_in = ""             # the login in which one has
        self.counts: dict | None = None     # what is known of the list (`counted.look`)
        self.ask_at = 0.0               # monotonic time at which it is asked again
        self._remove_unfinished()
        self.pause = Path(cfg["pause_path"])
        self.session = None     # (id, type) of the session being recorded
        self.locked = False
        self.known = ""         # the id of the session that was found last
        self.unanswered = 0.0   # monotonic time since when logind gives no answer about it
        # Set when the desktop itself ended the share: the monotonic time from which logind is
        # asked whether a lock or a logout explains it (`_closed_by_whom`), what the holder found
        # to explain it, and when it ended, in seconds since 1970.
        self.closed_at = 0.0
        self.why = ""
        self.ended = 0.0
        self.waiting = ""       # what the holder waits for: "dark" is a dark screen to come back,
        #                         "answer" that of a desktop which has been given the saved token,
        #                         "screens" are those of a saved permission
        self.waits_since = 0.0  # monotonic time at which it began to wait
        self.failures = 0       # how many openings from the saved token came to nothing in a row
        self.again_at = 0.0     # monotonic time from which the next one is tried
        self.shown = 0          # how many screens the share has, 0 where nobody has counted them
        self.partly = {}        # what there is to say where not every screen was allowed
        self.allowed = {}       # how many the share has of how many there are, once it is counted
        self.env = {}           # the session's display variables
        self.devices = None     # the default output and input that the sound writer hears
        self.check_at = 0       # monotonic time of the next look at the default devices
        self.others = False     # whether the sound server has told of others since the last one
        self.users = calls_linux.Users()    # who uses the sound
        self.headset = calls.Headset()      # when the microphone of Bluetooth headphones is open
        self.headphones = False # whether that is the default input (`devices_linux.changes_over`)
        self.near = False       # whether the writer of the sound was started with a microphone
        self.nobody_tells = False   # whether the last look could not tell who uses the sound
        self.own = []           # the numbers of the last two programs that wrote the sound
        self.behind = None      # the program that runs until a lock on the X display is over
        self.holder = None      # the process that holds the ScreenCast session
        self._holder_python = None  # the interpreter that runs it, once it has been looked for
        self.socket = None      # where the holder gives out PipeWire connections
        self.asking = ""        # the request whose dialog is open
        # A restart must not ask again where the person has said no, so the answers are taken over
        # from the previous run. X11's "not_needed" says nothing about a token.
        before = _read(self.status)
        self.consent = before.get("consent", "unknown")
        if self.consent == "not_needed" or (
                self.consent == "needed" and Permissions(self.token, several=False).several):
            self.consent = "unknown"
        self.answered = before.get("consent_request", "")
        self.last_picture = before.get("last_picture_at")
        self.portal = "closed"
        self.error = ""
        # Whether the last opening of the share failed. Another one is tried soon after each
        # failure, and with a fault that stays the gate keeps its word through all of them.
        self.open_failed = False
        self.gate = "no_session"

    def _remove_unfinished(self) -> None:
        """Remove the restore tokens that were written and not moved into place, as at a loss
        of power. Nothing uses such a file again. One that cannot be removed is left.

        A recorder of another ring with the same state directory can be saving its token at
        this moment. That opening of its share then fails, and the next one starts from the
        token that was there before. A portal that gives the same token back with every opening
        opens the share then, and GNOME's does; another one would show its dialog.
        """
        try:
            names = os.listdir(self.token.parent)
        except OSError:
            return
        for name in names:
            if UNFINISHED_TOKEN.fullmatch(name):
                try:
                    os.unlink(self.token.with_name(name))
                except OSError:
                    pass

    @property
    def wayland(self) -> bool:
        return bool(self.session) and self.session[1] == "wayland"

    def set_environment(self, env: dict) -> None:
        """Put the session's display into `env`, the environment of a process about to start.

        What `env` said about a display before is removed first, so that no process is given the
        access cookie of an earlier session when the present one has none.
        """
        for name in DISPLAYS:
            env.pop(name, None)
        env.update(self.env)

    def _look_at_the_session(self) -> tuple[str, str, bool]:
        """The session to record, as `local_session` tells it.

        While logind gives no answer about the login, it is that one with its lock as it was told
        last, for `LOGIND_SECONDS`. To take it for ended would cut the films and end the holder,
        and one that waits for the next permission would lose it with that."""
        try:
            found = session_and_idleness(self.known)[:3]
        except NoAnswer:
            t = time.monotonic()
            if not self.unanswered:
                from jobos.client.recorder import supervisor

                self.unanswered = t
                supervisor.log(self.video.logfh, f"logind gives no answer about the login at the "
                                                 f"screen; what it said last counts for up to "
                                                 f"{LOGIND_SECONDS} s")
            if t - self.unanswered < LOGIND_SECONDS:
                return *self.session, self.locked
            return "", "none", False
        self.known, self.unanswered = found[0], 0.0
        return found

    def _session(self) -> None:
        """Find the session. When it has changed, end what belonged to the old one."""
        sid, kind, self.locked = self._look_at_the_session()
        session = (sid, kind)
        if session != self.session:
            self.closed_at = 0.0
            self.video.stop("another session at the screen")
            self.audio.stop("another session at the screen")
            self.close()
            # The new session chooses its encoder afresh and owes no wait that the old one
            # earned.
            self.video.encoder = None
            self.video.encoder_failures = 0
            self.video.next_start_at = self.audio.next_start_at = 0
            self.session = session
            self.env = {}
            self.error = ""
            self.open_failed = False
            self.failures, self.again_at = 0, 0.0
        # During the first passes after a login the service manager may not know the display
        # yet, and on Wayland it can know an X display before the compositor's own.
        if sid and (not self.env or self.wayland and not self.env.get("WAYLAND_DISPLAY")):
            self.env = display_environment()
            if kind == "x11":
                self.env.pop("WAYLAND_DISPLAY", None)
        self.cfg["display"] = self.env.get("DISPLAY", "")
        self.cfg["xauthority"] = self.env.get("XAUTHORITY")
        if kind == "wayland" and not self.locked:
            self.locked = hyprland_locked(self.env)

    def audio_inputs(self) -> list[str]:
        """ffmpeg's input arguments for the far and the near side, in that order.

        The default devices are looked up at every start of the sound writer, and from then on by
        `_follow_devices`. A side without a device is silent, so that every file has both tracks.
        So is the near side while the microphone of Bluetooth headphones is closed (`_microphone`).

        Both sides keep to the clock of the computer (`-copyts`), and the file begins with whichever
        is there first. ffmpeg would otherwise set each side to zero at its own first sample, and a
        microphone can take two seconds to give that. ffmpeg would then take the other side to be
        two seconds ahead and read it only now and then, for as long as it runs.
        """
        self.devices = (sink, _), (source, _) = defaults()
        self.headphones = devices_linux.changes_over(source)
        self._look_later()
        heard = self._microphone(source)
        self.near = bool(heard)
        inputs, sides = [*shared.sees_an_interrupt(self.cfg["ffmpeg"]), "-copyts"], []
        for side, present, name in zip(devices_linux.SIDES, (sink, heard),
                                       ("@DEFAULT_MONITOR@", "@DEFAULT_SOURCE@")):
            if present:
                sides.append(side)
                inputs += ["-f", "pulse", "-stream_name", side, "-use_wallclock_as_timestamps", "1",
                           "-i", name]
        if not sides:
            # Generated silence comes as fast as it is taken. `-re` holds it to the clock.
            inputs += ["-re", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono"]
        for side, label in zip(devices_linux.SIDES, self.audio_maps):
            # Each side has a graph of its own, so that one goes on where the other has ended. One
            # without a device is the other one without its sound, which keeps to the same clock.
            source = f"[{sides.index(side)}:a]" if side in sides else "[0:a]volume=0,"
            ends = ENDS_AT_A_LEAP.format(seconds=shared.SLEPT_SECONDS)
            inputs += ["-filter_complex", f"{source}{ends}{label}"]
        return [*inputs, "-avoid_negative_ts", "make_zero"]

    def sound_users(self) -> tuple[set[str], set[str]] | None:
        """As `shared.Capture` has it, from the sound server's lists (`calls_linux`). The recorder's
        own ffmpeg listens to the microphone, too, and the stream of the one before it can still be
        listed. What is found also says when the microphone of Bluetooth headphones is open."""
        if self.audio.proc and self.audio.proc.pid not in self.own:
            self.own = [*self.own[-1:], self.audio.proc.pid]
        found = self.users.now(self.own)
        self.nobody_tells = found is None
        self.headset.open(found and found[0], time.monotonic())
        return found

    def _microphone(self, source: str) -> str:
        """What the near side is to hear while `source` is the default input, "" for silence. The
        microphone of Bluetooth headphones is open during calls alone, by the looks at who uses the
        sound (`calls.Headset`), because music sounds as on a telephone while it is."""
        return "" if self.headphones and not self._headset_is_open() else microphone(source)

    def _headset_is_open(self) -> bool:
        return self.headset.open((), time.monotonic())

    def _headset_turns(self) -> bool:
        """Whether the writer hears the microphone of the headphones and is not to, or the other way
        round."""
        return self.headphones and self._headset_is_open() != self.near

    def _program(self, verb: str, *arguments: object) -> list[str]:
        python = self.holder_python() if verb == "hold" else self.cfg.get("python")
        return helper("linux", verb, *arguments, python=python)

    def holder_python(self) -> str:
        """What the function `holder_python` answers for this recorder, which looks for it
        once."""
        if self._holder_python is None:
            self._holder_python = holder_python(self.cfg)
        return self._holder_python

    @property
    def lasting(self) -> tuple[str, ...]:
        """The writers whose programs serve the whole session while ffmpeg cuts the files.

        One is the sound. An ffmpeg takes about half a second to connect to the two devices and
        to begin its file, and the one before it can end sooner. With one for each file up to 0.4
        seconds were in neither, and up to 0.3 in both. On Wayland the picture is one as well: a
        second reader of a share has no picture for as long as the screen stands still, so a
        feeder per file would leave a gap at the start of each.
        """
        return ("video", "audio") if self.wayland else ("audio",)

    @property
    def first_picture_seconds(self) -> int:
        """For how long the programs of a film go on that is closed early while those of the next
        one have no picture (`supervisor.Writer._next_file`). On Wayland that can be until the
        screen changes, and a desktop at rest changes with the minute of its clock."""
        return 65 if self.wayland else 0

    def video_arguments(self):
        """What encodes the picture, for the status, and the arguments by which the writer's
        ffmpeg takes what a feeder gives it: raw pictures on X11 and where a desktop on Wayland
        tells its windows, and on every other one a stream that is encoded already."""
        if not self.wayland:
            encoder = self.video.video_encoder()
            before, after = ENCODERS[encoder]
            finest = shared.finest(self.cfg["video_crf"])
            return encoder, [word.format(**self.cfg, finest=finest) for word in (
                *before, "-f", "matroska", "-i", "-", *after, *AS_THEY_COME)]
        if self.tells:
            finest = shared.finest(self.cfg["video_crf"])
            # The writer lasts. So each picture is encoded at once, as in the other pipeline, or
            # ffmpeg would name a file seconds later than its first picture was taken.
            return "libx264", [word.format(**self.cfg, finest=finest) for word in (
                *shared.UNSTUDIED, *shared.COLORS, "-f", "matroska", "-i", "-",
                "-fps_mode", "passthrough", *X264, "-tune", "zerolatency", *AS_THEY_COME)]
        # The stream is bare H.264 without times; ffmpeg dates the pictures by counting them at
        # the frame rate. It names its first file when it opens it, which is after it has
        # studied its input, so it is told to study next to nothing: the name must be the time
        # the stream began.
        return "x264enc", ["-fpsprobesize", "0", "-analyzeduration", "100000",
                           "-fflags", "+genpts", "-f", "h264",
                           "-framerate", str(self.cfg["fps"]), "-i", "-", "-c", "copy"]

    def x11_size(self) -> str:
        """The size of the picture that is recorded of the X display, as `WxH`, for the test of its
        encoder (`supervisor.vaapi_usable`); "" where it is not told within five seconds. A program
        asks for it, as the feeder does, because the recorder waits for no X server itself."""
        env = helper_environment(dict(os.environ))
        self.set_environment(env)
        try:
            return subprocess.run(
                self._program("size", screens.chosen(self.cfg)), env=env, check=True, timeout=5,
                stdin=subprocess.DEVNULL, capture_output=True, text=True).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""

    def feeder_command(self, writer="video"):
        """The command of the process that feeds `writer`'s ffmpeg, or None when ffmpeg reads
        its source itself."""
        if writer != "video":
            return None
        cfg = self.cfg
        if not self.wayland:
            self.given = screens.chosen(cfg)
            return self._program("screen", self.front, cfg["ffmpeg"], "bgr0", cfg["fps"],
                                 *([self.given] if self.given == screens.MAIN else []))
        if self.tells:
            # A film that is to take over from one that still runs waits for a picture of each
            # screen. GNOME gives a second reader none before something changes there, and the one
            # that runs has them all.
            runs = self.video.feeder is not None and self.video.feeder.poll() is None
            return helper("gnome", "desktop", self.socket, self.front, cfg["fps"],
                          *([self.first_picture_seconds] if runs else []),
                          python=cfg.get("python"))
        return self._program("feed", self.socket, cfg["fps"], cfg["gop_seconds"],
                             cfg["video_crf"], cfg["video_preset"])

    def feeder_exit(self, code, writer="video"):
        """Told by the supervisor that the feeder of a running writer ended with `code`."""
        if not self.wayland:
            if code == NO_PICTURE:
                self.error = "no picture from the X display"
            return
        if code == NO_PICTURE:
            self.error = "no picture from the Wayland stream"
        elif code == NOT_TOLD:
            self.told_in, self.waited_in = "", self.session[0]
        elif code != NEW_FILE:
            return
        self._renew_share()

    def why_over(self, writer) -> str:
        """Why the program of this writer has ended, where that was JobOS's doing, "" otherwise.

        The filters of the sound end it at a leap of its clock (`ENDS_AT_A_LEAP`), which is a good
        end for ffmpeg like any other. It comes with the first piece behind the leap, and ffmpeg
        writes the length of the file into it at once. So the leap is what lies between the end by
        that length and the last write, which is before that end where the clock was set back. A
        file is named by a whole second, so up to one more is counted with it."""
        if writer is not self.audio or writer.proc.poll() != 0:
            return ""
        newest = {file.track: file for file in ring.list_segments(self.cfg["root"])
                  if writer.from_before.get(file.name) != file.mtime}.get(ring.AUDIO)
        lasts = newest and listening.length(os.path.join(self.cfg["root"], newest.name))
        leapt = 0 if lasts is None else newest.mtime - newest.start - lasts
        if abs(leapt) <= shared.SLEPT_SECONDS:
            return ""
        return ("JobOS ended it, because the clock of the sound had leapt "
                f"{'back ' if leapt < 0 else ''}by {abs(math.floor(leapt))} s")

    def _renew_share(self) -> None:
        """Have the holder stay and replace its session: the next reader of the present one would
        wait for the screen to change. The next pass waits for the holder's answer before a new
        feeder is given the new stream."""
        self.holder.send_signal(signal.SIGHUP)
        self.portal = "closed"
        self.video.next_start_at = time.time() + 1

    def _start(self, request: str) -> None:
        """Start the holder: with the dialog for `request`, or from the saved token for ""."""
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        if not runtime:
            self._failed("no XDG_RUNTIME_DIR", request)
            return
        self.socket = Path(runtime) / f"jobos-ring-{os.getpid()}.sock"
        env = helper_environment(dict(os.environ))
        self.set_environment(env)
        command = self._program("hold", self.socket, self.token, self.pause,
                                "ask" if request else "restore")
        if screens.chosen(self.cfg) != screens.ALL:
            command.append(screens.chosen(self.cfg))
        try:
            # Without a buffer, because `_answer` asks the pipe whether there is more to read.
            # A line that was read ahead into a buffer would be missed.
            self.holder = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, bufsize=0,
                stderr=self.video.logfh, env=env, cwd=NO_ONES, preexec_fn=self.die_with_parent)
        except OSError as exc:
            self._failed(str(exc), request)
            return
        self.asking = request
        self.portal = "closed"

    def close(self) -> list[dict]:
        """End the holder and with it the share, and wait no longer for the end of a lock. Returns
        what the holder had said by its end and nobody had read, oldest first."""
        if self.behind:
            self.behind.kill()
            self.behind.wait()
            self.behind = None
        self.video.lookout.forget()     # a lock of the X display goes with the login
        said = []
        if self.holder:
            self.holder.terminate()
            try:
                self.holder.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.holder.kill()
                self.holder.wait()
            said = self._unread(self.holder.stdout)
            self.holder.stdout.close()
            self.holder = None
            self.socket.unlink(missing_ok=True)
        self.asking = ""
        self.waiting, self.partly, self.allowed = "", {}, {}
        self.portal = "closed"
        return said

    @staticmethod
    def _unread(pipe) -> list[dict]:
        """The answers that a holder which has ended left in its pipe. Nothing is waited for."""
        said = []
        while select.select([pipe], [], [], 0)[0]:
            line = pipe.readline()
            if not line:
                break
            try:
                said.append(json.loads(line))
            except ValueError:
                pass    # it was killed in the middle of the line
        return said

    def _failed(self, error: str, request: str) -> None:
        """Note that an opening ended in an `error`, which nobody has decided. The next one is
        tried as after one that came to nothing."""
        self.close()
        self.portal = "error"
        self.error = error
        self._open_later()
        if request:
            self.answered = request
            self.consent = "needed"

    def _open_later(self) -> None:
        """An opening has failed. Set the time from which on the next one may be tried."""
        self.open_failed = True
        self.again_at = time.monotonic() + min(AGAIN_SECONDS * 2 ** self.failures,
                                               MOST_AGAIN_SECONDS)
        self.failures += 1

    def _answer(self) -> None:
        """Take in what the holder has said, without waiting for it: the person may be looking
        at the dialog for as long as they like, and the gate must go on meanwhile."""
        if not self.holder:
            return
        pipe = self.holder.stdout
        if self.portal == "open":
            if select.select([pipe], [], [], 0)[0]:
                try:
                    answer = json.loads(pipe.readline())
                except ValueError:
                    answer = {}
                if answer.get("closed"):
                    self._outside_close(answer.get("why", ""), answer.get("at"))
                    return
                if "screens" in answer:
                    self._compare_screens(answer["screens"])
            if self.holder.poll() is not None:
                # GNOME starts its session bus anew at a logout, and that ends the holder before
                # logind knows that the login is over. The next holder would have the portal
                # started where no desktop is, and a login that comes within ten seconds would
                # inherit it: it answers no program until systemd gives it up, 90 seconds later.
                # So logind is asked again first. The permission still holds, and where the login
                # goes on, the next holder opens the share from it.
                self._outside_close("exited")
                self.error = "the portal holder exited"
            return
        if not select.select([pipe], [], [], 0)[0]:
            return
        try:
            answer = json.loads(pipe.readline())
        except ValueError:
            self._failed("the portal holder gave no answer", self.asking)
            return
        self.waiting = answer.get("waiting", "")
        if self.waiting == "screens":
            self.consent = "needed"
        if self.waiting:
            self.waits_since = time.monotonic()
            # How the opening went comes after the wait, and may have been said since.
            self._answer()
            return
        if answer.get("closed"):
            # The desktop ended the session in the moment the holder was told to open a new
            # one. Nothing was answered; the share has ended as one that was open does.
            self._outside_close(answer.get("why", ""), answer.get("at"))
            return
        if "error" in answer:
            self._failed(answer["error"], self.asking)
            return
        self.consent = answer["consent"]
        if self.asking:
            self.answered = self.asking
            self.asking = ""
        if self.consent == "granted":
            self.portal = "open"
            self.error = ""
            self.open_failed = False
            # What failed before is over, also where a person has opened the share in the meantime.
            self.failures, self.again_at = 0, 0.0
            self.shown, there = answer.get("streams", 0), answer.get("screens", 0)
            self._compare_screens(there)
            if there:
                # What the feeder before has said of several screens need not hold for this share.
                with contextlib.suppress(OSError):
                    os.unlink(self.front / SCREENS)
        else:
            self.close()
            self._open_later()

    def _compare_screens(self, there: int) -> None:
        """Note what there is to say where the share has fewer screens than there are now."""
        shown = self.shown
        self.allowed = {"allowed": {"screens": [shown, there]}} if there else {}
        self.partly = {"screens": {"recorded": shown, "says": PARTLY.format(
            "One" if shown == 1 else shown, there, "is" if shown == 1 else "are")}} \
            if shown < there else {}

    def _has_the_token(self) -> bool:
        """Whether the desktop has been given the saved token and has not answered yet. The holder
        is left alone then, whatever recording is allowed: with it the permission would be lost."""
        if self.holder and self.portal != "open" and not self.asking:
            self._answer()
        return self.holder is not None and self.waiting == "answer"

    def _asks(self) -> bool:
        """Whether the desktop is likely to be showing its dialog."""
        return bool(self.asking) or (self.waiting == "answer" and
                                     time.monotonic() - self.waits_since >= ASKS_SECONDS)

    def _outside_close(self, why: str, at: float | None = None) -> None:
        """The desktop ended the share, and `why` is what the holder found to explain it:
        "dark", "displays" or "". It is "exited" where the holder has ended without a word. GNOME
        ends a share when the screen goes dark or locks and when its size changes, and every
        desktop does at a logout; only the person's own stop, at the system's sharing indicator, is
        a pause. Which of these it was is decided a few seconds later, once logind shows a lock or
        the end of the session.

        `at` is when the share ended, in seconds since 1970. A holder that was started before it
        could say so says nothing, and the moment at which it was heard stands for it."""
        self.close()
        self.why, self.ended = why, at or time.time()
        # What the screens explain needs no such look, and the share is opened again in this pass.
        if why != "displays":
            self.closed_at = time.monotonic() + 3

    def _closed_by_whom(self) -> None:
        """Pause the recording where the person ended the share: where nothing else explains
        that it ended, and they have not resumed since."""
        if not self.closed_at or time.monotonic() < self.closed_at:
            return
        try:
            sid, kind, locked, idle = session_and_idleness(self.known)
        except NoAnswer:
            return      # it is asked again in the next pass, for as long as the login counts
        self.closed_at = 0.0
        # Somebody who stops a share has just used the pointer, so a session that logind calls
        # idle was not stopped by its person.
        if (sid, kind) == self.session and not (locked or idle or self.why):
            pairing.stopped(self.pause, self.ended)

    def _wayland(self, wanted: bool, request: str) -> None:
        """Bring the holder in line with whether a share is `wanted`, and serve `request`."""
        if self.closed_at:
            # Not before `_closed_by_whom` has decided.
            return
        if self.asking and self.asking != request:
            # The request was withdrawn or replaced while its dialog was open.
            self.close()
        if not wanted:
            self.failures, self.again_at = 0, 0.0
        if self.holder and not wanted and not self.asking and not self._has_the_token():
            ended = [answer for answer in self.close() if answer.get("closed")]
            # The person can have ended the share a moment before a pause that ends by itself, as
            # that of a deletion does, or one for a time. Unheard, the share would be opened again
            # then. On a locked screen it was the lock, which can be over by the time at which
            # `_closed_by_whom` looks.
            if ended and self.gate == "paused" and not self.locked:
                self._outside_close(ended[0].get("why", ""), ended[0].get("at"))
        if self.waiting in ("dark", "screens") and request:
            # Somebody asks for the dialog and is at the screen, so it is not waited for.
            self.close()
        pending = self.holder
        self._answer()
        if self.closed_at or (pending and self.portal == "error"):
            return
        if request == self.answered:
            request = ""
        if request and self.portal == "open":
            if asks_anew(records_several(screens.chosen(self.cfg))):
                # Whoever asks for the dialog now wants to choose other screens.
                self.close()
            else:
                self.answered = request
                request = ""
        if self.portal == "open" and not wanted:
            self.close()
        if self.holder:
            return
        if request:
            self._start(request)
        elif not self.env.get("WAYLAND_DISPLAY"):
            # logind lists a login before its compositor runs. The first call to the portal
            # starts it, and a portal started before the desktop has set XDG_CURRENT_DESKTOP
            # offers no screen sharing to any program until the next login.
            return
        elif wanted and self.consent != "denied":
            if not self.token.is_file():
                # A first share needs a person, and the dialog is shown only on request.
                self.consent = "needed"
            elif time.monotonic() >= self.again_at:
                self._start("")

    def changed(self) -> bool:
        """Whether the next pass is to come at once, which the supervisor asks four times a second
        between two passes: the computer has slept, the sound server has other devices, a call has
        begun or is over while Bluetooth headphones are the default input, the holder has said
        something, or the screen of an X display has been locked or is no longer so. What
        the holder says is how the opening of the share went or that the share is over, as behind a
        lock, and one that has ended counts as well. Nothing here takes time."""
        self._look_at_the_clocks()
        others = self.hears.changed()
        if others:
            self.others, self.check_at = True, 0
        return bool(self.slept_from) or (
            (others or self._headset_turns()) and self.audio.alive()) or (
            self.behind.poll() == 0 if self.behind else self._feeder_saw_a_lock()) or (
            self.holder is not None
            and bool(select.select([self.holder.stdout], [], [], 0)[0]))

    def is_locked(self) -> bool:
        """Whether the feeder has seen that the X display is locked, or the holder has ended, as it
        does once the share is over behind a lock. A word of the holder and other devices for the
        sound are no lock: until the pass is over the sound would be in no file.

        An X display counts as locked from a wake until the next pass, which comes at once. Many
        computers lock the screen for a sleep, and no feeder has looked since."""
        self._look_at_the_clocks()
        return self._feeder_saw_a_lock() or bool(self.slept_from) and not self.wayland or (
            self.holder is not None and self.holder.poll() is not None)

    def awaits_a_look(self) -> bool:
        """Whether the sound of this pass is to begin only once the new feeder of the screen has
        looked for a lock (`supervisor.Ring.await_the_first_look`). So it is on an X display in the
        first pass after a sleep. The feeder before that has not looked since, and logind says for
        some seconds yet that the screen is not locked."""
        return self.woke and not self.wayland

    def _feeder_saw_a_lock(self) -> bool:
        """Whether a feeder of the screen has said that word, and it is not known yet that the lock
        is over. At a change of files that can be the feeder of another film than the one that runs
        (`supervisor.Lookout`)."""
        return shared.LOCKED in self.video.lookout.heard()

    def _covered(self) -> bool:
        """Whether a program has the screen of the X display locked, asked once in every pass. The
        feeder looks at the windows anyway, and ends with that word. From then on the program
        `locked` runs until it is over. The recorder waits for no X server itself. Where that
        program cannot tell, the word is forgotten as well: the next feeder looks for itself."""
        if self.behind and self.behind.poll() is not None:
            self.behind = None
            self.video.lookout.forget()
        elif not self.behind and self._feeder_saw_a_lock():
            env = helper_environment(dict(os.environ))
            self.set_environment(env)
            self.behind = subprocess.Popen(
                self._program("locked"), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=self.video.logfh, env=env, cwd=NO_ONES, preexec_fn=self.die_with_parent)
        return bool(self.behind)

    def _look_at_the_clocks(self) -> None:
        """Note when the computer fell asleep, where it has slept since the last look. That moment is
        later than the true one by as long as this look comes after the wake, and never earlier."""
        before, self.clocks = self.clocks, (awake(), time.monotonic())
        slept = self.clocks[0] - before[0] - (self.clocks[1] - before[1])
        if slept > shared.SLEPT_SECONDS:
            self.slept_from = time.time() - slept

    def _after_a_sleep(self) -> None:
        """End both writers, whose files were open when the computer fell asleep. They begin new
        ones, whose names say when the recording went on.

        ffmpeg cuts the files of a writer that lasts by the clock. Where the end of a period passed
        asleep, it begins a file at the wake and puts into it what it had left from before the
        sleep. All that would follow stands behind that by the time asleep. Such a file holds less
        than a tenth of a second of sound, or one picture, and is removed.

        Where the clock was set back before the sleep, whole recordings can have a later name than
        that, and they stay. So what is removed is the newest file of a track whose writer ran, and
        its last write is right behind the second in its name (`CUT_AT_THE_WAKE_SECONDS`). That of a
        recording which was under way when the clock was set back can even be before that second.

        A new reader of the old share would wait for the screen to change, so it is opened anew."""
        # A program that has ended by itself since is still there, until the writer is told of it.
        ran = [track for track, writer in ((ring.VIDEO, self.video), (ring.AUDIO, self.audio))
               if writer.proc]
        # In one call, so that the last write of the sound does not wait for the film to be closed.
        self.video.stop("the computer slept", [self.audio])
        newest = {segment.track: segment for segment in ring.list_segments(self.cfg["root"])
                  if self.slept_from < segment.start <= time.time()}
        for file in map(newest.get, ran):
            if file and 0 <= file.mtime - file.start <= CUT_AT_THE_WAKE_SECONDS:
                with contextlib.suppress(OSError):
                    os.unlink(os.path.join(self.cfg["root"], file.name))
        self.slept_from = 0.0
        if self.portal == "open":
            self._renew_share()
            self.video.next_start_at = 0.0      # the share is waited for

    def signal(self, desktop_signal) -> str:
        """One pass: the name of the display to record, or "" while recording is not allowed.

        `desktop_signal(cfg)` is the supervisor's check that the X display in the settings
        answers. Why recording is off is left in `gate` for `report`. A request for the dialog
        is served in every state, so that the permission can be given before this computer is
        paired.
        """
        self._look_at_the_clocks()
        self.woke = bool(self.slept_from)
        if self.woke:
            self._after_a_sleep()
        self._session()
        covered = self._covered()
        self._closed_by_whom()
        request = _read(self.request).get("id", "")
        if request == self.answered:
            request = ""
        bound = self.cfg.get("bound_path")
        if bound and not os.path.exists(bound):
            self.gate = "unbound"
        elif not self.session[0]:
            self.gate = "no_session"
        elif self.pause.exists():
            self.gate = "paused"
        elif self.locked or covered:
            # A locked screen shows nothing of the person's work. A desktop that ends the share
            # for the lock gets it back from the saved token after the unlock.
            self.gate = "locked"
        elif self.wayland and self.closed_at:
            self.gate = "share_ended"
        else:
            self.gate = "recording"

        if self.wayland:
            self._wayland(self.gate == "recording", request)
            if self.gate == "recording" and self.closed_at:
                self.gate = "share_ended"
            elif self.gate == "recording" and self.portal != "open":
                if self.waiting == "dark":
                    self.gate = "dark"
                elif self.holder and self.waiting != "screens" and not self._asks() \
                        and not self.open_failed:
                    self.gate = "opening"
                else:
                    self.gate = ("consent_needed" if self.env.get("WAYLAND_DISPLAY")
                                 else "no_session")
            display = self.env.get("WAYLAND_DISPLAY") or "wayland"
        else:
            if request:
                # X11 has nothing to grant; the request is answered at once. Without a login nobody
                # has decided anything, as where logind has yet to answer, so a permission from
                # before stays in use.
                self.answered = request
                if not self.session[0]:
                    self.error = "no local graphical session"
            display = ""
            if self.gate == "recording":
                if self.cfg["display"]:
                    display = desktop_signal(self.cfg)
                if not display:
                    # Read the environment again on the next pass.
                    self.gate = "no_session"
                    self.env = {}

        if self.gate != "recording":
            shared.stop_writers(self.video, self.audio)
            return ""
        self._follow_devices()
        if not self.wayland and self.video.feeder and self.given != screens.chosen(self.cfg):
            # The next feeder begins in this pass.
            self.video.stop("other screens are to be recorded")
        if self.wayland:
            self._follow_extension()
        return display

    def _follow_extension(self) -> None:
        """Ask before a feeder starts whether the desktop tells its windows, which decides which one
        it is, and have a feeder replaced to which it did not once it does.

        A desktop that has told them in this login is relied on. A busy one can be too slow for the
        question, as in the first seconds after an unlock, and a feeder that does without the
        windows would record a password manager then. The one that goes by them makes its pictures
        plain while there is no answer, and ends by itself where none comes (`gnome.desktop`). Such
        a feeder also starts, once in a login, where the extension is installed and the desktop is
        late with its first answer, as right after the login."""
        from jobos.client.recorder import gnome_extension

        login, runs = self.session[0], self.video.feeder is not None
        if runs and (self.tells or time.monotonic() < self.ask_at):
            return
        self.ask_at = time.monotonic() + EXTENSION_SECONDS
        tells = self.told_in == login or front_gnome.there()
        if tells:
            self.told_in = login
        if tells or runs or self.waited_in == login:
            # The first question of a login can come before GNOME runs its extensions.
            self.counts = counted.look(self.front, bool(tells))
        if not runs:
            if tells is None:
                tells = self.waited_in != login and gnome_extension.place().is_dir()
            self.tells = tells
            gnome_extension.refresh()
            if not tells:
                # The next feeder looks at no windows, so what one before it saw is over.
                with contextlib.suppress(OSError):
                    os.unlink(os.path.join(self.front, "now.json"))
        elif tells:
            self.video.stop("the desktop tells its windows now")
            self._renew_share()

    def _look_later(self) -> None:
        """Set the time of the next look at the default devices: in thirty seconds, or at the end
        of the period where that comes first."""
        period = self.cfg["segment_seconds"]
        self.check_at = time.monotonic() + min(30, period - time.time() % period)

    def _follow_devices(self) -> None:
        """Have the sound's writer hear the default devices of now. They are looked at as soon as the
        sound server tells of others (`changed`), and every thirty seconds for one that cannot be
        listened to. The writer goes on where its streams can be moved to them
        (`devices_linux.follow`), and is replaced where they cannot. It is replaced as well when the
        microphone of Bluetooth headphones is to be opened or closed.

        Where they have just become the default input, the writer is ended before the next one
        starts, which costs a third of a second of the sound. The sound server has its near side
        listen to them already, and changes them over half a second later."""
        if not self.audio.alive():
            return
        known = self.headphones
        if time.monotonic() >= self.check_at:
            self._look_later()
            others, self.others = self.others, False
            now = (output, _), (source, _) = defaults()
            if others or now != self.devices:
                self.headphones = devices_linux.changes_over(source)
                follows = self._headset_turns() or devices_linux.follow(
                    self.audio.proc.pid, output, self._microphone(source))
                if follows is False and 0 <= time.time() - self.audio.started_at < OPEN_SECONDS:
                    self.others, self.check_at = True, time.monotonic() + 1
                    return
                if follows is False or follows is None and now != self.devices:
                    self.audio.renew = True
                self.devices = now
        if self._headset_turns():
            if self.near and not known:
                self.audio.stop("the microphone of the headphones is open during calls alone")
            else:
                self.audio.renew = True

    def report(self, segments) -> dict:
        """The state of capture for the status file. `segments` are the ring's video segments,
        oldest first.

            session_type      "x11", "wayland" or "none"
            seat              whether the session is a login on a seat; None without a session
            consent           "not_needed" on X11; else "unknown", "needed", "granted", "denied"
            consent_request   the id of the last request for the dialog that was answered
            portal            "closed", "open", "error", or "asks" while the desktop does not
                              answer, most likely because it shows its dialog
            last_picture_at   when the newest video segment that holds anything was written to
            gate              "recording", or why not: "unbound" (this computer is not paired),
                              "no_session", "paused", "locked", "share_ended", "dark" (the
                              screen is off, and the share is opened again when it is back),
                              "opening" (the share is being opened from the saved token, for a
                              few seconds),
                              "consent_needed" (a person has to allow the share, or its last
                              opening failed, as `error` says; the word then stays until an
                              opening succeeds)
            share_ended       whether the desktop has just ended the share and it is not decided
                              yet whether the person did it, which pauses the recording. `gate`
                              says so as well, unless recording is paused by then
            error             the last fault, "" without one
            screens           what `screens.told` has of several screens, on X11 and on a GNOME
                              that tells its windows
            allowed           as `screens` how many of them the share has and how many there are, on
                              a GNOME that tells its windows, once the desktop has said it
            leaves_out        what `leaves_out` answers for the film that is being recorded, on
                              Wayland alone, where it can change
            list              what is known of the list of what is left out (`counted.look`), on
                              a GNOME desktop on which it has counted
            headset           True where the default input is the microphone of Bluetooth headphones
                              that is open during calls alone, also while it is open. Nothing where
                              it is open all the time because nobody can tell of calls
            updated_at        when this report was made
        """
        if segments:
            size, written = _size_and_time(segments[-1])
            if size > 0:
                self.last_picture = written
                if written >= self.video.started_at and self.gate == "recording":
                    self.error = ""
        kind = self.session[1] if self.session else "none"
        # False for a display of the user's own X server, which has no login seat.
        seat = None if kind == "none" else not self.session[0].startswith(OWN_DISPLAY)
        return {"session_type": kind, "seat": seat,
                "consent": "not_needed" if kind == "x11" else self.consent,
                "consent_request": self.answered,
                "portal": "asks" if self._asks() else self.portal,
                "last_picture_at": self.last_picture, "gate": self.gate,
                "share_ended": bool(self.closed_at),
                **(shared.read(self.front / SCREENS) if kind == "x11" else
                   self.partly or shared.read(self.front / SCREENS)
                   if kind == "wayland" and self.tells else {}),
                **(self.allowed if kind == "wayland" and self.tells else {}),
                **({"leaves_out": "plain" if self.tells else ""}
                   if kind == "wayland" and self.video.feeder else {}),
                **({"list": self.counts} if kind == "wayland" and self.counts else {}),
                **({"headset": True} if self.headphones and not self.nobody_tells else {}),
                "error": self.error, "updated_at": time.time()}

    def write_status(self, report: dict) -> None:
        """Write `report` to `capture.json`, then remove a request that it answers.

        Where the desktop asks the person, the report is on the disk before that. A recorder that
        starts after a loss of power must not ask again where the person has said no."""
        answered = report.get("consent_request")
        try:
            files.write_json(self.status, report, private=True,
                             lasting=report.get("consent") != "not_needed")
            if answered and _read(self.request).get("id") == answered:
                self.request.unlink(missing_ok=True)
        except OSError as exc:
            self.error = str(exc)


# -- the holder of the ScreenCast session --------------------------------------------------

BUS = "org.freedesktop.portal.Desktop"
DESKTOP = "/org/freedesktop/portal/desktop"
REQUEST = "org.freedesktop.portal.Request"
SESSION = "org.freedesktop.portal.Session"

VIRTUAL = 4
"""The type by which the portal tells a screen that it has made for the program that asks. KDE has
one in its dialog, as "New Virtual Output", also where a program asks for monitors alone. Nobody
sees that screen, and it stays empty."""

NOT_THEIRS = ("a new virtual screen was chosen in the desktop's dialog, on which there is nothing "
              "to record, and not your monitor. `jobos client allow` asks again.")

DISPLAY_CONFIG = "org.gnome.Mutter.DisplayConfig"
DISPLAY_CONFIG_PATH = "/org/gnome/Mutter/DisplayConfig"

WITNESSES = (
    (DISPLAY_CONFIG, DISPLAY_CONFIG_PATH, "org.freedesktop.DBus.Properties", "Get",
     (DISPLAY_CONFIG, "PowerSaveMode")),
    *((service, path, service, "GetActive", ()) for service, path in (
        ("org.gnome.ScreenSaver", "/org/gnome/ScreenSaver"),
        ("org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver"),
        ("org.freedesktop.ScreenSaver", "/ScreenSaver"))),
)
"""Who on the session bus knows whether the screen is dark: the service, the object, the
interface, the method and its arguments. GNOME's power saving is 0 while its screens are on, 1 to 3
while they are off and -1 where they cannot be switched off. A screen saver answers whether it
is up."""

SAVER, SAVER_PATH = "org.freedesktop.ScreenSaver", "/ScreenSaver"
LOCKS = (("org.kde.screensaver", "AboutToLock"), (SAVER, "ActiveChanged"))
"""The signals by which KDE Plasma tells of its lock: the interface and the name of each, from the
object `SAVER_PATH` of the service `SAVER`. The first comes right before the lock screen. The second
says with a truth value whether that is there."""

DISPLAYS_SECONDS = 2
"""How long before the end of a share a change of the screens still explains it. GNOME tells of
the two within hundredths of a second, in either order. The time is short on purpose: most changes
end no share, as when a second monitor is plugged in, and none of those may excuse a stop that
the person makes soon after."""

MOVED_SECONDS, ASKED_AGAIN = 60, 5
"""The same where a recorded screen has gone or has another place after the change. GNOME always
ends its share then, but the word of it comes through two more programs, which takes its time on a
busy computer. The longer time also counts until the desktop has told where its screens are now.
Where it gives no answer, it is asked again so many times, a second apart."""

LAST_LOOK_SECONDS = 2
"""How long a holder that is told to stop may still look for what explains the end of its session,
or wait for a desktop that has been given the saved token. A look takes a second, and another one
where a witness does not answer. The supervisor kills a holder that has not ended after three
(`Capture.close`)."""


class Stream(NamedTuple):
    """A screen in a ScreenCast session."""

    node: int
    """The number by which PipeWire knows its pictures."""
    box: front.Box | None = None
    """Its place on the desktop, in the unit in which the desktop places its windows. None where the
    portal did not tell it."""
    serial: int | None = None
    """Its serial number in PipeWire, by which a feeder has to ask for it on a connection that has
    more than this session's streams on it (`Portal.remote`)."""

    @classmethod
    def told(cls, node, about) -> Stream:
        """A stream as the portal tells of it."""
        try:
            (left, top), (width, height) = about["position"], about["size"]
            return cls(int(node), (int(left), int(top), int(width), int(height)))
        except (LookupError, TypeError, ValueError):
            return cls(int(node))


class Portal:
    """One ScreenCast session at a time, through the desktop portal.

    A portal method answers twice: its reply names a request object, and the outcome comes
    later as that object's `Response` signal. `_call` makes one call of the pair.
    """

    looks = False
    """Whether the desktop says nothing when its screens change, so that they are looked at."""

    def __init__(self, dbus, glib, unix=None, several=False, anew=False):
        """`several` is whether the person may choose more than one screen. There, and with `anew`,
        one who asks for the dialog gets it also where a permission is saved (`asks_anew`)."""
        self.dbus = dbus
        self.glib = glib
        self.several, self.anew = several, several or anew
        self.lists = several    # whether there is a permission for each set of screens
        # What has the main loop call back on a Unix signal. `unix` is the binding's
        # `GLibUnix`. PyGObject 3.56 has the source there as `signal_add` and warns on every
        # use of the older name in `GLib`; earlier bindings do not have the new name.
        self.on_signal = getattr(unix, "signal_add", None) or glib.unix_signal_add
        self.bus = dbus.SessionBus()
        self.sender = self.bus.get_unique_name()[1:].replace(".", "_")
        self.cast = dbus.Interface(self.bus.get_object(BUS, DESKTOP),
                                   "org.freedesktop.portal.ScreenCast")
        self.counter = 0
        self.session = None
        self.patience = None    # how many seconds the desktop has for each answer to `open`
        self.keeps = None       # the source by which SIGTERM waits for an answer (`_keep`)
        self.stopping = False   # whether SIGTERM has come meanwhile
        self.why = ""           # what explains that the desktop ended the last session
        self.ended = None       # and when it did, in seconds since 1970
        self.running = None     # the main loop that runs, or ran last
        self.interrupted = False
        # For as long as this program lives. When such a source is removed, GLib puts the
        # system's default in its place and not Python's handler, so an interrupt between two
        # loops with a source of their own would kill the program.
        self.on_signal(glib.PRIORITY_DEFAULT, signal.SIGINT, self._interrupt)

    def _interrupt(self) -> bool:
        self.interrupted = True
        self.running.quit()
        return True

    def _run(self, loop) -> None:
        """Run `loop` until something quits it. An interrupt does, and is raised from here.

        The binding's own `run` takes over an interrupt that nothing else handles, and loses one
        that comes after that and before the loop runs. It leaves interrupts alone where GLib
        has a source for them, and GLib keeps one until the loop runs.
        """
        self.running = loop
        loop.run()
        if self.interrupted:
            raise KeyboardInterrupt

    def _close(self, path, interface) -> None:
        """Close a request or a session. Where the portal is gone, so is what it had open, and a call
        would start it anew. That would be so after a logout, which stops it: there it finds no
        desktop, and the next login has to do without it for a while."""
        try:
            if self.bus.name_has_owner(BUS):
                target = self.bus.get_object(BUS, path, introspect=False)
                self.dbus.Interface(target, interface).Close(timeout=2)
        except self.dbus.DBusException:
            pass    # A request that was canceled may have closed its session already.

    def _call(self, method, *arguments, **options):
        """Call a portal method and wait for its response; return the results.

        Raises Declined when the person refuses, which every portal tells with code 1, and
        TimeoutError when it comes to nothing although nobody has: the desktop has another code, it
        ends the session, or `patience` runs out. The request is withdrawn then.
        """
        self.counter += 1
        token = f"jobos{os.getpid()}n{self.counter}"
        path = f"{DESKTOP}/request/{self.sender}/{token}"
        options["handle_token"] = token
        loop = self.glib.MainLoop()
        answer = {}

        def response(code, results):
            answer.update(code=int(code), results=results)
            loop.quit()

        def failed(error):
            answer["error"] = error
            loop.quit()

        def closed(*_):
            # What the person has said comes before this, or with it.
            self.glib.timeout_add(1000, loop.quit)

        def late():
            nonlocal timer
            timer = None        # it is gone by itself
            loop.quit()

        # The path of the request follows from the token, so the signal can be awaited before
        # the call is made: a restore may answer at once.
        matches = [self.bus.add_signal_receiver(whom, signal_name=name, dbus_interface=interface,
                                                bus_name=BUS, path=where)
                   for whom, name, interface, where in (
                       (closed, "Closed", SESSION, self.session),
                       (response, "Response", REQUEST, path)) if where]
        timer = None
        try:
            if self.patience is not None:
                timer = self.glib.timeout_add(1000 * self.patience, late)
            # Without `timeout` the binding gives up after 25 seconds, and the portal goes on.
            method(*arguments, self.dbus.Dictionary(options, signature="sv"),
                   reply_handler=lambda handle: None, error_handler=failed, timeout=ANSWER_SECONDS)
            self._run(loop)
        finally:
            for match in matches:
                match.remove()
            if timer:
                self.glib.source_remove(timer)
        if not answer:
            # Closing the request takes the dialog off the screen.
            self._close(path, REQUEST)
            raise TimeoutError
        if "error" in answer:
            raise answer["error"]
        if answer["code"]:
            raise Declined if answer["code"] == 1 else TimeoutError
        return answer["results"]

    def _keep(self) -> None:
        """From here on the desktop has the saved token, and nobody has the next one yet. A holder
        that is told to stop now waits for it, as long as the supervisor lets a holder wait."""
        def stop():
            self.stopping = True
            self.glib.timeout_add(1000 * LAST_LOOK_SECONDS, lambda: self.running.quit())
            return True
        self.keeps = self.on_signal(self.glib.PRIORITY_DEFAULT, signal.SIGTERM, stop)

    def let_go(self) -> bool:
        """The next token is saved, or there is none. Returns whether the holder has to stop."""
        if self.keeps:
            self.glib.source_remove(self.keeps)
            self.keeps = None
        return self.stopping

    def open(self, token: str, interactive: bool, fits=lambda: True) -> tuple[list[Stream], str]:
        """Open a session; return its streams, one for each monitor, and a new restore token, ""
        if the portal gave none.

        With `interactive` the person has as long as they like. Without it the desktop has
        `ANSWER_SECONDS` for each answer. The token is given to it only while the screen is on and
        `fits()` says that the permission is still the one for the screens that are there, which
        raises OtherScreens otherwise. The supervisor hears of it first: whoever ends the holder
        then loses the permission.

        A portal refuses a token that has not the form of one, as from a damaged file. Whoever asked
        for the dialog gets it without the token then.

        Raises NoScreen where a screen was chosen that the portal has made for this program.
        """
        self.patience = None if interactive else ANSWER_SECONDS
        dbus = self.dbus
        created = self._call(self.cast.CreateSession,
                             session_handle_token=f"jobos{os.getpid()}s{self.counter}")
        self.session = dbus.ObjectPath(created["session_handle"])
        # Monitors (type 1), the pointer drawn into the picture (cursor mode 2), and a
        # permission that lasts until the person takes it back (persist mode 2).
        #
        # On GNOME the pointer is left out (cursor mode 1). When a shared screen is unplugged or
        # switched off while another one stays on, GNOME 50 asks each share that draws the pointer
        # where its screen is. It crashes at the one of the screen that has gone, and the login ends
        # with every open program: https://gitlab.gnome.org/GNOME/mutter/-/issues/5150. The pointer
        # can come back once no Ubuntu that JobOS supports has a GNOME without the repair.
        options = {"types": dbus.UInt32(1), "multiple": self.several,
                   "cursor_mode": dbus.UInt32(1 if "gnome" in desktops() else 2),
                   "persist_mode": dbus.UInt32(2)}
        if not interactive:
            # Both can have changed since the first look, while a busy desktop took its time.
            if not fits():
                raise OtherScreens
            if self.dark():
                raise TimeoutError
        if token:
            print(json.dumps({"waiting": "answer"}), flush=True)
            self._keep()
            options["restore_token"] = token
        try:
            self._call(self.cast.SelectSources, self.session, **options)
        except dbus.DBusException as error:
            if not token:
                raise
            print(f"the desktop refuses the saved permission: {error}", file=sys.stderr, flush=True)
            if not interactive:
                raise TimeoutError from error       # it opens nothing, as one that holds no more
            del options["restore_token"]
            self._call(self.cast.SelectSources, self.session, **options)
        started = self._call(self.cast.Start, self.session, "")
        if any(about.get("source_type") == VIRTUAL for _node, about in started["streams"]):
            raise NoScreen(NOT_THEIRS)
        return ([Stream.told(*one) for one in started["streams"]],
                str(started.get("restore_token", "")))

    def remote(self, streams: list[Stream]) -> tuple[int, list[Stream]]:
        """A new PipeWire connection that sees the session's streams, as a file descriptor, and the
        streams as a feeder has to ask for them there.

        It is one that every program of the person can open, and the streams are on it because the
        recorder runs in no sandbox. The portal gives a connection too, and up to its version
        1.22.0 it can stand still over that for minutes, where any program leaves the bus at that
        moment. No program that asks the portal for something at its start opens until then.

        But the portal's has nothing else on it, and on the other one are the cameras too. So the
        portal is asked where a stream has no serial number, and where PipeWire's socket is not in
        its usual place. A feeder asks for the stream by its node then."""
        if all(one.serial is not None for one in streams):
            with socket.socket(socket.AF_UNIX) as own, contextlib.suppress(OSError):
                own.connect(os.path.join(os.environ.get("XDG_RUNTIME_DIR", ""), "pipewire-0"))
                own.setblocking(False)
                return own.detach(), streams
        return self.cast.OpenPipeWireRemote(
            self.session, self.dbus.Dictionary({}, signature="sv"), timeout=5).take(), [
                one._replace(serial=None) for one in streams]

    def _ask_whether_dark(self, told) -> None:
        """Ask every witness whether the screen is dark now, and call `told` once with what
        they say: True where at least one of them says so.

        A witness that is not on the bus, answers with an error or takes longer than a second
        has not said so. The bus is told to start none of them for the question: a screen saver
        that the person does not use is not to run because of it.
        """
        answers = []

        def answered(reply):
            said = reply.get_args_list()
            # A number or a truth value. What an error says is a text.
            answers.append(bool(said) and isinstance(said[0], int) and said[0] > 0)
            if len(answers) == len(WITNESSES):
                told(any(answers))

        for service, path, interface, method, arguments in WITNESSES:
            question = self.dbus.lowlevel.MethodCallMessage(service, path, interface, method)
            question.set_auto_start(False)
            question.append(*arguments)
            self.bus.send_message_with_reply(question, answered, 1, require_main_loop=True)

    def dark(self) -> bool:
        """Whether a witness says now that the screen is dark."""
        loop = self.glib.MainLoop()
        said = []

        def told(answer):
            said.append(answer)
            loop.quit()

        self._ask_whether_dark(told)
        self._run(loop)
        return said[0]

    def rest(self, seconds) -> None:
        """Let that many seconds pass."""
        loop = self.glib.MainLoop()
        self.glib.timeout_add(int(1000 * seconds), loop.quit)
        self._run(loop)

    def screens(self) -> list[tuple[tuple[int, int], str]]:
        """What `arrangement` says, and nothing where the desktop does not tell its screens."""
        return self.arrangement() or []

    def arrangement(self) -> list[tuple[tuple[int, int], str]] | None:
        """The screens that GNOME has switched on: where each begins on the desktop, and its maker,
        model and serial number, by which GNOME knows the screens of a permission. None where the
        desktop does not tell them."""
        try:
            found = self.bus.call_blocking(DISPLAY_CONFIG, DISPLAY_CONFIG_PATH, DISPLAY_CONFIG,
                                           "GetCurrentState", "", (), timeout=2)[2]
            return [((int(left), int(top)), "\n".join(str(word) for word in monitors[0][1:]))
                    for left, top, _scale, _turned, _primary, monitors, *_ in found]
        except (self.dbus.DBusException, LookupError, TypeError, ValueError):
            return None

    def recorded(self, streams) -> tuple[list[str] | None, list[str] | None, dict]:
        """For which screens the permission of a session with these `streams` is: their names, None
        where one of them is not known. Then those for which it is good without the others, None
        where that is not known, and what the supervisor is told of the screens."""
        places = dict(self.screens())
        names = [places.get(one.box and one.box[:2]) for one in streams]
        return (None if None in names else names, None,
                {"streams": len(streams), "screens": len(places)})

    def in_place(self, streams, opened, there) -> bool:
        """Whether each screen of `streams` is where it was. `opened` has the screens by their
        places from when the session was opened, and `there` those of now."""
        return all(one.box is None or there.get(one.box[:2], "") == opened.get(one.box[:2])
                   for one in streams)

    def serve(self, server, streams, more=lambda _names: False) -> str:
        """Give every feeder that connects to `server` a connection of its own to the `streams`,
        until something ends the session.

        GNOME ends a session when one of its screens goes or moves, and not when another one comes.
        `more(names)` says whether a saved permission has more screens, now that those with these
        names are there. The session is ended after such a change then, as if the desktop had done
        it.

        Returns "reopen" after SIGHUP, "closed" when the desktop ended the session and "stop"
        after SIGTERM. The loop runs also while no feeder connects, so that the desktop's close
        is noticed. The moment of the end is left in `ended`, in seconds since 1970.

        After "closed", `why` is "dark" if the screen was dark, "displays" if the arrangement of
        the screens changed, and "" if the desktop says nothing that explains the end. It says
        some of this only after the end, so it is asked at once and again a second later.

        A signal that comes in between changes nothing any more: the supervisor is to hear of the
        end, and why, also where it ends the holder for a pause that began in the same moment. A
        holder that is told to stop then does so once it knows why, or without a word after
        `LAST_LOOK_SECONDS`. One that is told to stop while its session is open stops at once, and
        what ends the session after that is not told: it is the doing of whoever stops the holder.

        A desktop that tells of its lock by `LOCKS` lets the share go on behind it. The lock screen
        would be recorded until the supervisor asks logind in its next pass, with whatever is said
        in front of it. So the first of these signals ends the session, as if the desktop had done
        it for a dark screen.
        """
        loop = self.glib.MainLoop()
        outcome = None
        ended = changed = None  # when the session ended, and when the screens last changed
        seen = self.screens()
        opened = dict(seen)     # which screen is where, by the place
        in_place = False        # whether each recorded one is known to be in its place since then
        rearranged = False
        numbered = None         # the streams with their serial numbers, from the first feeder on
        dark = []

        def look():
            nonlocal seen
            if (now := self.screens()) != seen:
                seen = now
                displays()

        def look_on():
            if outcome is None:
                look()
                glib.timeout_add(1000, look_on)

        def displays(*_):
            nonlocal changed, in_place
            changed, in_place = time.monotonic(), False
            glib.timeout_add(1000, compare, ASKED_AGAIN)    # a change comes in several steps

        def compare(tries):
            nonlocal in_place
            if outcome is not None:
                return
            there = self.screens()
            if not there:
                if tries:
                    glib.timeout_add(1000, compare, tries - 1)
            elif more([name for _, name in there]):
                closed()
            else:
                in_place = self.in_place(streams, opened, dict(there))

        def closed(*_):
            nonlocal outcome, ended
            # `compare` and the desktop can both end it, one right behind the other. The second
            # one would bring the answers of `told` to two before `look_again` has run. "stop" is
            # here in the pass of the loop in which that was told, which is its last.
            if outcome in ("closed", "stop"):
                return
            outcome, ended, self.ended = "closed", time.monotonic(), time.time()
            # A feeder that comes now waits for its connection until this program ends. There is
            # no stream left to connect it to.
            glib.source_remove(sources.pop(0))
            glib.timeout_add(1000, look_again)
            self._ask_whether_dark(told)

        def locks(locked=True):
            nonlocal outcome
            if locked and outcome in (None, "reopen"):
                outcome, self.ended = "closed", time.time()
                dark.append(True)
                loop.quit()

        def look_again():
            nonlocal rearranged
            if self.looks:
                look()
            rearranged = changed is not None and changed >= ended - (
                DISPLAYS_SECONDS if in_place else MOVED_SECONDS)
            self._ask_whether_dark(told)

        def told(answer):
            dark.append(answer)
            if len(dark) == 2:
                loop.quit()

        def reopen():
            nonlocal outcome
            # A feeder whose session has just ended can ask for a new one. The supervisor is
            # first to hear why this one ended.
            if outcome != "closed":
                outcome = "reopen"
                loop.quit()
            return True

        def stop():
            if outcome == "closed":
                glib.timeout_add(1000 * LAST_LOOK_SECONDS, stop_now)
            else:
                stop_now()
            return True

        def stop_now():
            nonlocal outcome
            outcome = "stop"
            loop.quit()

        def connect(*_):
            nonlocal numbered
            try:
                with server.accept()[0] as client:
                    numbered = numbered or [
                        one._replace(serial=monitors.serial(one.node)) for one in streams]
                    send_remote(client, *self.remote(numbered))
            except (OSError, self.dbus.DBusException) as exc:
                print(f"PipeWire connection: {exc}", file=sys.stderr)
            return True

        matches = [
            self.bus.add_signal_receiver(displays, signal_name="MonitorsChanged",
                                         dbus_interface=DISPLAY_CONFIG, bus_name=DISPLAY_CONFIG,
                                         path=DISPLAY_CONFIG_PATH),
            *(self.bus.add_signal_receiver(locks, signal_name=name, dbus_interface=interface,
                                           bus_name=SAVER, path=SAVER_PATH)
              for interface, name in LOCKS),
            self.bus.add_signal_receiver(closed, signal_name="Closed", dbus_interface=SESSION,
                                         bus_name=BUS, path=self.session)]
        glib = self.glib
        sources = [glib.io_add_watch(server.fileno(), glib.PRIORITY_DEFAULT, glib.IO_IN, connect),
                   self.on_signal(glib.PRIORITY_DEFAULT, signal.SIGHUP, reopen),
                   self.on_signal(glib.PRIORITY_DEFAULT, signal.SIGTERM, stop)]
        if self.looks:
            glib.timeout_add(1000, look_on)
        try:
            self._run(loop)
        finally:
            # From here on a close is this program's own and not to be reported.
            for match in matches:
                match.remove()
            for source in sources:
                glib.source_remove(source)
        self.why = "dark" if any(dark) else "displays" if rearranged else ""
        return outcome or "stop"

    def close(self) -> None:
        if self.session:
            self._close(self.session, SESSION)
            self.session = None


class OnKde(Portal):
    """The same on KDE Plasma, which tells no program of its screens. The kernel tells which
    monitors are on, and PipeWire which of them a stream shows (`monitors`).

    Plasma ends a share when its monitor goes, and that of all screens together when one of them
    does. It shows its dialog too for a permission whose monitor is not there, and the permission is
    used up by that.
    """

    looks = True

    def __init__(self, *arguments, **options):
        super().__init__(*arguments, **options)
        self.lists = True
        self.monitor = None     # the name of the shared monitor, None for a part of the desktop

    def screens(self) -> list[tuple[str, str]]:
        """The monitors that are on: the connector of each, and its name in a permission."""
        return list(monitors.on().items())

    def recorded(self, streams):
        there, shown = monitors.on(), monitors.shown(streams[0].node)
        self.monitor = there.get(shown)
        # All screens together need every one of them: Plasma offers that for more than one alone.
        return (sorted(there.values()) or None if shown else None,
                [self.monitor] if self.monitor else None, {})

    def in_place(self, streams, opened, there) -> bool:
        return self.monitor is None or self.monitor in there.values()

    def _ask_whether_dark(self, told) -> None:
        """The kernel is one more witness. While all monitors are dark none is on, and a permission
        would seem to lack its own. Plasma's screen saver tells of the lock alone."""
        super()._ask_whether_dark(lambda said: told(said or monitors.dark()))


def wait_for_screens(portal, token) -> str:
    """Return the token of a saved permission from which a session can be opened: at once where
    `token()` has one for the screens that are there, and otherwise when it has.

    The supervisor is told once that a permission is needed. It ends the holder where a person asks
    for the dialog. While GNOME says that no screen is on, none lacks a permission, and the
    supervisor is told of a dark screen: a monitor on DisplayPort is gone for the computer when
    somebody switches it off.
    """
    said = None
    while not (found := token()):
        waits = {"waiting": "dark"} if portal.arrangement() == [] else {
            "consent": "needed", "waiting": "screens"}
        if waits != said:
            print(json.dumps(waits), flush=True)
            said = waits
        portal.rest(SCREENS_SECONDS)
    return found


def wait_for_light(portal) -> None:
    """Return when a session can be opened from the saved token: at once where nobody says that
    the screen is dark, and otherwise when it has been back for `LIGHT_SECONDS`.

    The supervisor is told once that the holder waits. It ends a holder that is to wait no
    longer.
    """
    if not portal.dark():
        return
    print(json.dumps({"waiting": "dark"}), flush=True)
    back = None     # since when nobody has said that the screen is dark
    while back is None or time.monotonic() < back + LIGHT_SECONDS:
        portal.rest(1)
        back = None if portal.dark() else back or time.monotonic()


def records_several(wanted: str) -> bool:
    """Whether the person can choose several screens in the desktop's dialog, by their choice
    between the screens (`screens.chosen`)."""
    from jobos.client.recorder import gnome_extension

    return wanted == screens.ALL and gnome_extension.records_all()


def asks_anew(several: bool) -> bool:
    """Whether a person who asks for the dialog although the desktop has allowed a screen wants to
    choose another one: where `several` can be chosen, and on KDE. Its dialog offers a part of the
    screen as well, and the portal tells that from a monitor by nothing but its size. Without the
    dialog nobody who has clicked on that would get away from it."""
    return several or "kde" in desktops()


def hold(portal, server, token_path: Path, interactive: bool) -> None:
    """Open a session and serve it, again after each SIGHUP, and tell the supervisor on
    standard output how each opening went and why the desktop ended the share: one JSON object
    per line.

    Every token the portal gives is saved before the session is served, because a token is
    good for one use: the next opening needs the one this opening returned.

    Only the dialog is asked for while the screen is dark: whoever wants it is at the screen.

    With a saved token the portal opens the screens of that permission and shows no dialog. Where
    there is something else to choose, whoever asks for the dialog wants to choose anew, so it is
    asked for without one, and after a refusal no earlier permission counts any more.

    An opening that comes to nothing although no person has refused it is answered with "needed".
    The supervisor tries again later, with the token that is saved.

    The permission for a screen that is not the person's is not kept, also one that an earlier JobOS
    has saved: with it the desktop would show no dialog to whoever asks for one.

    A person can choose without letting the desktop remember it. No token comes then, and those from
    before are forgotten, because the next opening would bring back what was chosen earlier. Such a
    share is not opened again by itself.
    """
    kept = Permissions(token_path, portal.lists)

    def there() -> list[str]:
        return [name for _, name in portal.screens()] if kept.several else []

    def saved() -> str:
        return kept.token(there())
    if token_path.is_file() and not (interactive or kept.several or saved()):
        # The supervisor has found the file, and it is empty. Without a token the portal would ask
        # the person.
        print(json.dumps({"consent": "needed"}), flush=True)
        return
    refusals = 0
    while True:
        anew = interactive and portal.anew
        try:
            if not interactive:
                wait_for_light(portal)
            token = "" if anew else saved() if interactive or not kept.several \
                else wait_for_screens(portal, saved)
            try:
                streams, replacement = portal.open(token, interactive, lambda: saved() == token)
            except Declined:
                raise
            except Exception:
                # A desktop whose screen has gone dark since the last look refuses as well, and
                # that is no person's refusal.
                refusals += 1
                if (interactive or portal.stopping or refusals == DARK_TRIES
                        or not portal.dark()):
                    raise
                continue
            answer = {"consent": "granted"}
            names = alone = None
            if kept.several:
                names, alone, told = portal.recorded(streams)
                answer |= told
            if replacement:
                kept.save(replacement, names, token, alone)
                token = replacement
            elif interactive:
                kept.forget()
            if portal.let_go():
                return
            print(json.dumps(answer), flush=True)

            def more(names, answer=answer, token=token) -> bool:
                """Whether another saved permission fits the screens with these `names` better.
                Where none does, the share goes on, and the supervisor is told their number if it
                was told one before and that has changed."""
                if kept.several and kept.token(names) not in ("", token):
                    return True
                if answer.get("screens", len(names)) != len(names):
                    answer["screens"] = len(names)
                    print(json.dumps({"screens": len(names)}), flush=True)
                return False

            outcome = portal.serve(server, streams, more)
            if outcome == "closed":
                print(json.dumps({"closed": True, "why": portal.why, "at": portal.ended}),
                      flush=True)
            if outcome != "reopen":
                return
            # The person granted this share once; its replacement must not ask again.
            interactive = False
            if not kept.kept():
                print(json.dumps({"consent": "needed"}), flush=True)
                return
        except OtherScreens:
            continue
        except TimeoutError:
            if portal.stopping:
                return
            if kept.several and portal.keeps and kept.give_way(token, there()):
                continue        # nobody has answered the dialog, and another one may open at once
            print(json.dumps({"consent": "needed"}), flush=True)
            return
        except Declined:
            if anew:
                kept.forget()
            print(json.dumps({"consent": "denied"}), flush=True)
            return
        except NoScreen as wrong:
            kept.forget()
            print(json.dumps({"error": str(wrong)}), flush=True)
            return
        finally:
            portal.let_go()
            portal.close()


def glib_unix():
    """The `GLibUnix` of the interpreter's GLib binding, or None where the binding has none.

    It is asked for by its version first. A namespace that is imported without one makes the
    binding warn, and what a holder writes to its standard error is in the recorder's log.
    """
    try:
        import gi
        gi.require_version("GLibUnix", "2.0")
        from gi.repository import GLibUnix
    except (ImportError, ValueError):
        return None
    return GLibUnix


def run_holder(address, token, pause, mode, wanted=screens.ALL) -> int:
    """The program `hold`: keep a ScreenCast session and serve feeders on the socket `address`.

    `mode` is "ask" to show the dialog and "restore" to open from the saved `token` file
    without one. `pause` is the pause file. The holder leaves it alone: when the desktop ends
    the share, only the supervisor can tell a locked screen from the person's own stop.

    `wanted` is the person's choice between the screens (`screens.chosen`). Several can be chosen in
    the dialog where they are recorded: on a GNOME whose extension tells the windows, or will from
    the next login on, because this permission is for then as well.
    """
    from jobos.client.recorder import gnome_extension

    try:
        import dbus
        import dbus.lowlevel
        import dbus.mainloop.glib
        from gi.repository import GLib
    except ImportError as lacking:
        # Answered like every other failure. A traceback in the log would leave the status
        # with nothing to say but that the holder gave no answer.
        print(json.dumps({"error": NO_BINDINGS.format(python=sys.executable, lacking=lacking)}),
              flush=True)
        return 1

    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    address = Path(address)
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            address.unlink(missing_ok=True)
            server.bind(str(address))
            address.chmod(0o600)
            server.listen()
            several = records_several(wanted)
            kind = OnKde if "kde" in desktops() else Portal
            hold(kind(dbus, GLib, glib_unix(), several, asks_anew(several)), server, Path(token),
                 mode == "ask")
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), flush=True)
        return 1
    finally:
        address.unlink(missing_ok=True)
    return 0


# -- the feeder on Wayland ------------------------------------------------------------------

def send_remote(client, fd: int, streams: list[Stream]) -> None:
    """Send a feeder the PipeWire connection `fd` and what it finds there, and let go of `fd`."""
    try:
        socket.send_fds(client, [json.dumps(streams).encode()], [fd])
    finally:
        os.close(fd)


def receive_streams(client) -> tuple[int, list[Stream]]:
    """The PipeWire connection and the streams that the holder sends. One that an update has left
    running tells less of each, or the number of its one stream alone."""
    said, fds, _, _ = socket.recv_fds(client, 65536, 1)
    if not fds:
        raise OSError("the portal holder returned no PipeWire connection")
    told = json.loads(said)
    return fds[0], [Stream(told)] if isinstance(told, int) else [
        Stream(node, box and tuple(box), *serial) for node, box, *serial in told]


def receive_remote(client) -> tuple[int, Stream]:
    """The same for a feeder that reads one stream."""
    fd, streams = receive_streams(client)
    return fd, streams[0]


def source(fd, stream: Stream) -> list[str]:
    """How a pipeline of GStreamer begins that reads a stream on the PipeWire connection `fd`. It
    repeats the last picture every 100 ms while the screen is still.

    PipeWire looks for another source where the one that was asked for is not there or ends, and
    takes a camera. Two of the properties forbid that, so the pipeline ends then."""
    asked = f"path={stream.node}" if stream.serial is None else f"target-object={stream.serial}"
    return ["gst-launch-1.0", "-q", "pipewiresrc", f"fd={fd}", asked,
            "do-timestamp=true", "keepalive-time=100",
            "stream-properties=props,stream.is-live=false,node.dont-fallback=true,"
            "node.dont-reconnect=true"]


GIVES_BACK_SECONDS = 2.0
"""How long an interrupted GStreamer has to end before it is killed. A real one takes less than a
tenth of a second. One that has no stream yet can wait for it for ever. The recorder gives all
programs of a film five seconds together (`supervisor.STOP_SECONDS`)."""


class Terminated(BaseException):
    """SIGTERM has come to a feeder that has to end its GStreamer first (`main`)."""


def interrupt(process: subprocess.Popen) -> float:
    """Tell a GStreamer to end, once. Returns until when it has time for that, by `time.monotonic`.

    A desktop has a few buffers for all readers of its stream. A reader marks the one that it holds,
    and takes the mark away as it gives the buffer back. One that is killed never does. The desktop
    drops every picture that would go into such a buffer, until nobody reads the stream any more.
    So with a reader killed now and then beside another one, the recording came to stand still while
    the screen went on: on GNOME after the seventh.

    An interrupted `gst-launch-1.0` stops its pipeline first, and that gives everything back. But it
    ends only while somebody takes what it still writes (`exhaust`). It waits before a full pipe for
    ever, and one that is closed kills it."""
    process.send_signal(signal.SIGINT)
    return time.monotonic() + GIVES_BACK_SECONDS


def exhaust(pipe) -> None:
    """Take what still comes from `pipe`, up to its end, and forget it."""
    while pipe.read(65536):
        pass


def see_it_end(process: subprocess.Popen, until: float) -> None:
    """Wait for the end of an interrupted GStreamer, and kill it where that has not come by `until`.
    A SIGTERM that comes meanwhile is told after that."""
    told = None
    while process.poll() is None:
        try:
            process.wait(max(0, until - time.monotonic()))
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        except Terminated as exc:
            told = exc
    if told:
        raise told


def dies_with(parent: int):
    """What a feeder with the number `parent` gives `Popen` as the `preexec_fn` of its GStreamer.
    The kernel then kills that one with the feeder, where the feeder could not end it."""
    def before():
        # prctl(PR_SET_PDEATHSIG, SIGKILL). If the feeder died before this call, there is
        # nobody left whose death would be reported.
        if ctypes.CDLL(None).prctl(1, signal.SIGKILL, 0, 0, 0) or os.getppid() != parent:
            os._exit(1)
    return before


EVEN = "video/x-raw,width=[2,16384,2],height=[2,16384,2]"
"""The sizes of a picture that can be encoded, as GStreamer writes them: none that is odd."""


def pipeline(fd, stream, fps, gop, crf, preset) -> list[str]:
    """The GStreamer command that reads the stream and writes H.264 to its standard output.

    The rate is made constant, because ffmpeg, which cuts the files, dates pictures by counting
    them. Nothing is held back for a better encode (`zerolatency`), so a file grows within the
    second. The description of the pictures is sent with every key frame, so that each file can
    begin with one and a change of the picture's size shows in the stream. The colors are coded as
    in the films of the other systems (`shared.COLORS`). By itself GStreamer would code a small
    picture by BT.601.

    KDE gives a monitor in its own pixels, but all screens together, or a part of one, in the
    measure of the desktop. With a scale such as 1.05 that is often an odd number, for which the
    encoder does not start. One row or column of such a picture is left out, and with the method 0
    no pixel is mixed from others, so that text stays sharp. Any other goes through as it is.

    KWin gives a picture the time of the presentation before it, so the first one is as old as the
    screen has been still. A live source waits for every picture as long as the first one was old. A
    film that began on a still screen was late by that for as long as it went on, and its last
    change was not in it. So the source is none (`stream.is-live`), and nothing waits for the first
    picture (`async`). The pipeline counts from its first picture on (`skip-to-first`), by the
    monotonic clock. The old one is not to be that: up to the next one `videorate` would fill the
    time, and the film would be ahead by it. GStreamer marks the first one (`discont`), so it is
    left out, and its repeat stands in its place. A second one, as old and without a mark, can
    follow within a tenth of a second. So no time is filled that is longer than a second
    (`max-duplication-time`). That word alone would fill what is shorter. Where GStreamer has no
    turn for more than a second, the film is behind by as much until its next file.

    `keepalive-time` must not be made longer here. A picture that has changed after a rest is older
    than the last repeat as well, and `videorate` drops it. It comes into the film by its own
    repeat, which has the time of its moment.
    """
    even = ["!", "videoscale", "method=0", "!", EVEN] if "kde" in desktops() else []
    return [*source(fd, stream),
            "!", "identity", "drop-buffer-flags=discont",
            "!", "videorate", "skip-to-first=true", "max-duplication-time=1000000000",
            "!", f"video/x-raw,framerate={fps}/1", *even,
            "!", "videoconvert", "!", "video/x-raw,format=I420,colorimetry=bt709",
            "!", "x264enc", f"speed-preset={preset}", "tune=zerolatency",
            "pass=qual", f"quantizer={crf}", f"key-int-max={int(float(gop) * float(fps))}",
            "!", "h264parse", "config-interval=-1",
            "!", "video/x-h264,stream-format=byte-stream,alignment=au",
            "!", "fdsink", "fd=1", "sync=false", "async=false"]


def encode(fd, stream, fps, gop, crf, preset, deadline, out) -> int:
    """Run the pipeline on the PipeWire connection `fd` and copy what it writes to `out`.

    Returns the feeder's exit code: 0 when the stream ended, NO_PICTURE when nothing came by
    the monotonic time `deadline`, and NEW_FILE when the pictures changed their size or
    stopped coming, and when the computer slept or its clock was set (`shared.Rounds`). ffmpeg,
    downstream, describes every file by the first description it saw and dates pictures by counting
    them, so neither a new size nor a gap may reach it. Several
    descriptions can come in one read, and one can be spread over two.

    Where this process had no turn for a while, the pictures of that time come all at once, as many
    as belong there (`videorate`), and nothing is moved. But ffmpeg cuts the files by the clock, at
    the first key frame that comes after a boundary. Where one was passed meanwhile, that is one of
    an earlier moment, and the whole new file would be late by as much. So the feeder ends then.

    The pipeline is ended in every case, so that it gives back the pictures it holds
    (`interrupt`). Nothing that it writes from then on is passed on. The kernel is asked to kill
    it with this process, which holds even when the feeder itself is killed. ffmpeg then sees the
    end of its input and can finish its file.
    """
    try:
        proc = subprocess.Popen(pipeline(fd, stream, fps, gop, crf, preset),
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                pass_fds=[fd], preexec_fn=dies_with(os.getpid()))
    finally:
        os.close(fd)
    try:
        if not select.select([proc.stdout], [], [], max(0, deadline - time.monotonic()))[0]:
            return NO_PICTURE
        data = os.read(proc.stdout.fileno(), 65536)
        if not data:
            return NO_PICTURE
        rounds = shared.Rounds(awake, time.monotonic, time.time)
        period = time.time() // ring.PERIOD
        size, held, changed = None, b"", False
        while data:
            _now, passed, over = rounds.next()
            before, period = period, time.time() // ring.PERIOD
            if over or passed > shared.HELD_UP_SECONDS and period != before:
                return NEW_FILE
            data = held + data
            # What is passed on: all but the beginning of a description that the read broke off
            # in, and nothing from a description of another size on.
            whole = BROKEN_OFF.sub(b"", data)
            for found in DESCRIPTION.finditer(data):
                size = size or found[1]
                if found[1] != size:
                    whole, changed = data[:found.start()], True
                    break
            out.write(whole)
            out.flush()
            if changed or not select.select([proc.stdout], [], [], SLEPT_SECONDS)[0]:
                return NEW_FILE
            held = data[len(whole):]
            data = os.read(proc.stdout.fileno(), 65536)
        return 0
    finally:
        until = interrupt(proc)
        rest = threading.Thread(target=exhaust, args=(proc.stdout,), daemon=True)
        rest.start()
        see_it_end(proc, until)
        rest.join(5)        # it reads until the pipe ends, which it does with the process
        proc.stdout.close()


def feed(address, fps, gop, crf, preset) -> int:
    """The program `feed`: take a PipeWire connection from the holder at the socket `address`
    and write the stream, encoded, to standard output. Returns the exit code."""
    deadline = time.monotonic() + FIRST_PICTURE_SECONDS
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(FIRST_PICTURE_SECONDS)
            client.connect(address)
            client.settimeout(max(0, deadline - time.monotonic()))
            fd, stream = receive_remote(client)
        return encode(fd, stream, fps, gop, crf, preset, deadline, sys.stdout.buffer)
    except BrokenPipeError:
        # ffmpeg is gone, which is no reason for a new session.
        return 1
    except OSError as exc:
        print(f"Wayland feeder: {exc}", file=sys.stderr)
        return NO_PICTURE


# -- the feeder on X11 ----------------------------------------------------------------------

def grab_command(ffmpeg, form, width, height, fps, corner=(0, 0), copies=False) -> list[str]:
    """The ffmpeg command that writes the pictures of the X display raw, `fps` a second, in one of
    `FORMS`; or those of a part of it, of which `corner` is the left upper one. The film has even
    sides alone, so the last column and the last row of an odd one are left out.

    Raw pictures carry no size, so the program is told how large the display is. It ends where the
    display has become smaller.

    With `copies` ffmpeg passes on the bytes that it has read, for a display that has its pixels in
    that form (`front_x11.Display.bgr0`). A filter and an encoder copy each picture once more, also
    where they change nothing, and for a large display at rest that is a good part of all work.

    Otherwise ffmpeg converts them, and takes the raw stream for one of a fixed rate: it writes a
    picture twice, or leaves one out, where two are not exactly a tick apart. So each gets the time
    of its number, and is written once. `-r` is part of that: ffmpeg no longer knows the rate of
    pictures that were given a time, and takes 25 a second.

    One thread writes those. With one for each processor, which is what ffmpeg takes by itself, it
    gives a picture out only when it gets the next one. The feeder dates a picture by the moment at
    which it comes, so every one in the film would be late by a tick. Each of the threads would keep
    the room of a picture as well.
    """
    made = ("-c:v", "copy") if copies else (
        "-vf", f"{FORMS[form][2]},setpts=N/({fps}*TB)", "-r", str(fps), "-threads", "1")
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
            "-f", "x11grab", "-framerate", str(fps), "-draw_mouse", "1",
            *(("-grab_x", str(corner[0]), "-grab_y", str(corner[1])) if any(corner) else ()),
            "-video_size", f"{width & ~1}x{height & ~1}", "-i", os.environ.get("DISPLAY", ""),
            *made, "-f", "rawvideo", "-"]


def awake() -> float:
    """Seconds that no change of the clock moves, and that go on while the computer sleeps. Those of
    `time.monotonic` stand still then on Linux, and a sleep would pass unnoticed: what comes after
    it has to go into a file of its own, whose name says when it began. No other system has that
    clock, and the tests run this module on each."""
    clock = getattr(time, "CLOCK_BOOTTIME", None)
    return time.monotonic() if clock is None else time.clock_gettime(clock)


def tell_size(wanted) -> int:
    """The program `size`: print the width and the height of the picture that `screen` writes."""
    display = front_x11.Display()
    try:
        print(*recorded_part(display, wanted)[2:], sep="x")
    finally:
        display.close()
    return 0


def locked() -> int:
    """The program `locked`: wait until nothing has the screen of the X display locked any more
    that `DISPLAY` names. Returns the exit code, which is `NO_PICTURE` where the display does not
    tell it."""
    try:
        display = front_x11.Display()
        try:
            while display.locked():
                time.sleep(LOCKED_SECONDS)
        finally:
            display.close()
    except OSError:
        return NO_PICTURE
    # The window of the lock goes a moment before the greeter of a display manager does. The pass
    # that comes at once would still find the login behind that, and the next one comes five seconds
    # later. So this waits for logind as well, but no longer than for that next pass.
    for _ in range(10):
        if not local_session()[2]:
            break
        time.sleep(LOCKED_SECONDS)
    return 0


def screen(directory, ffmpeg, form, fps, wanted=screens.ALL) -> int:
    """The program `screen`: write the pictures of the X display that `DISPLAY` names to standard
    output, each new one, and the last one again once a second; or those of its main screen alone,
    where `main` is `wanted`. In the place of those in which a window can be seen that is left out,
    a plain one is written; `directory` has the list. `form` is one of `FORMS`. Returns the exit
    code, `shared.LOCKED` once the screen has been locked.

    The recorder goes by that word alone, so it has to come at once, whatever this program waits
    for: the encoder takes no more pictures while the disk does not take its film, and the files of
    the judge are on that disk as well. So this looks for a lock before it does anything else, and
    from then on a thread does until the last file is written. Whoever sees one says so at once
    (`shared.tell`), and that the first look has found none is said as well: after a sleep the sound
    waits for it (`Capture.awaits_a_look`)."""
    try:
        display = front_x11.Display()
        part, there = recorded_part(display, wanted), every_monitor(display)
    except OSError as exc:
        print(f"X11 feeder: {exc}", file=sys.stderr)
        return NO_PICTURE

    def same_screen():
        try:
            return recorded_part(display, wanted) == part
        except OSError:
            return False        # the X server is gone, and the screen with it

    def is_locked():
        try:
            return display.locked()
        except OSError:
            return False        # as above, which ends the feeder
    ending, over = shared.Ending(is_locked, shared.tell), threading.Event()
    if ending.look():
        display.close()
        return ending.code
    shared.tell(0)
    watch = threading.Thread(target=ending.watch, args=(over,), daemon=True)
    watch.start()
    with contextlib.suppress(OSError):
        files.write_json(Path(directory, SCREENS), screens.told(there, wanted))
    width, height = (side & ~1 for side in part[2:])
    (letters, each, _filters), own = FORMS[form], form == "bgr0"
    out = shared.Dated(sys.stdout.buffer, width, height, letters, float(fps), awake)
    judge = front.Judge(display.look, [part], Path(directory), awake,
                        gone_seconds=front_x11.GONE_SECONDS, idle=display.idle)
    try:
        code = shared.feed_screen(
            grab_command(ffmpeg, form, *part[2:], fps, part[:2], copies=own and display.bgr0),
            int(width * height * each), out, same_screen=same_screen, clock=awake, judge=judge,
            plain=front.plain(width, height, bgr0=own), steady=True,
            until=shared.film_ends(os.environ), ended=shared.Ending(is_locked, shared.tell).look)
        if code == shared.LOCKED:
            # The recorder ends the encoder now. That waits for the end of its input, and the judge
            # below for the disk.
            let_go_of_the_pipe()
    finally:
        judge.close()
        over.set()
        watch.join(5)
        display.close()
    # The loop can have ended for another reason behind the word of the thread, as at a wake. The
    # recorder can have had no turn in between, and the name goes with the process.
    return ending.code or code


def let_go_of_the_pipe() -> None:
    """Close the pipe to ffmpeg, for which the film is over then. What is still in the buffer goes
    nowhere. Python would try to write that once more as the program ends, complain about the closed
    pipe in the recorder's log and put a status of its own in the place of the exit code."""
    os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


def terminated(*_signal) -> None:
    """What SIGTERM does to a feeder of a shared screen: once, so that no second one disturbs the
    end that the first one began."""
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise Terminated


def main(module: str, programs: dict, in_order=()) -> int:
    """Run the one of `programs` that the command line names, for the `module` that has them.
    Returns its exit code. SIGTERM ends those that `in_order` names as an exception does, so that
    each lets go of what it holds, and then as it ends every program."""
    if len(sys.argv) < 2 or sys.argv[1] not in programs:
        sys.exit(f"usage: python -m {module} {'|'.join(programs)} ARGUMENT...")
    if sys.argv[1] in in_order:
        signal.signal(signal.SIGTERM, terminated)
    try:
        code = programs[sys.argv[1]](*sys.argv[2:])
    except Terminated:
        # Nothing that is still in the buffer is written: the film is over.
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        signal.raise_signal(signal.SIGTERM)
    except KeyboardInterrupt:
        # Ctrl-C in the terminal that started the recorder reaches this program together
        # with the supervisor, which ends it in that same moment anyway. On the way here the
        # program has let go of what it held: the holder its session and its socket, the
        # feeder its pipeline. A traceback in the recorder's log would say nothing.
        code = 0
    try:
        sys.stdout.flush()
    except BrokenPipeError:
        # ffmpeg ended before its feeder, and what it did not take is still in the buffer.
        let_go_of_the_pipe()
    return code


if __name__ == "__main__":
    sys.exit(main("jobos.client.recorder.linux",
                  {"hold": run_holder, "feed": feed, "screen": screen, "size": tell_size,
                   "locked": locked},
                  in_order=("feed",)))
