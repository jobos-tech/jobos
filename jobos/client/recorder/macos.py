"""Capture on macOS: the screen and both sides of the sound, through the helper application.

macOS lets only an application that the person has allowed see the screen and hear the
microphone. So a small application, JobOS.app, does the capture with ScreenCaptureKit. Its
sources are in `macos_app`, and `jobos client helper build` builds it (`macos_build`). It
writes changed pictures only, and each side of the sound as its device delivers it. This
module is the rest:

- `Capture` is what the supervisor talks to. It decides when recording is allowed (the person is
  logged in at the screen, the screen is neither locked nor asleep, and macOS lets the application
  record it) and gives each writer its encoder arguments and its feeder.
- The feeders are this module run as a program, one process per writer. Each starts the
  application and puts what it sends on the clock:

      python -m jobos.client.recorder.macos screen APP WIDTH HEIGHT FPS    raw NV12 pictures
      python -m jobos.client.recorder.macos sound APP                      16-bit 48 kHz stereo

  APP is the program inside the application's bundle. Behind FPS stands a word for each of several
  screens, which the pictures then hold together (`together`). With `front DIRECTORY` as the last
  words the application leaves out of the pictures and of the sound what the list in that directory
  names, and writes there what it sees (`macos_app/Front.swift`).

The module can be imported on every system: nothing of macOS is loaded before a function needs
it.
"""

from __future__ import annotations

import array
import contextlib
import ctypes
import functools
import itertools
import json
import os
import queue
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import c_bool, c_char_p, c_double, c_int, c_long, c_size_t, c_uint32, c_void_p
from pathlib import Path
from typing import NamedTuple, Sequence

from jobos import own_files
from jobos.client import pairing
from jobos.client.recorder import calls, calls_macos, helper, helper_environment, screens, shared
from jobos.client.recorder.shared import COLORS, NO_PICTURE, QUALITY, UNSTUDIED, feed_screen

BUNDLE, PROGRAM = "JobOS.app", "Contents/MacOS/JobOS"
"""The application's bundle as its build names it, and the program inside the bundle."""

STOPPED, REFUSED = 5, 6
"""The application's exit codes for a stream that the person ended in the menu bar, and for one
that macOS does not allow."""

USERS = 2
"""The first byte of the application's packets that say who uses the sound, in the place of a side
(`usersTag` in Calls.swift)."""

UNKNOWN_WORD = 2
"""Its exit code for a word that it does not know, as one that was built before has it."""

ASK_SECONDS, ASK_AGAIN_SECONDS = 5.0, 60.0
"""How often macOS is asked what it allows: while something is missing, and while nothing is."""

ENOUGH_ACROSS, MOST = 2560, (4096, 2304)
"""A Retina screen has far more pixels than a recording needs. A recording has at least one pixel
per point, more of them only up to ENOUGH_ACROSS across, and never more than MOST, which is what
the H.264 encoder of macOS takes. The one picture of several screens is no larger than MOST either,
and a screen in it can have less than a pixel per point."""

ALONE = ("The helper application is older than this JobOS and records your main screen alone. "
         "`jobos client helper build` builds it anew.")
"""What is said where every screen is to be recorded and the application knows of one."""


def clock() -> float:
    """Seconds that go on while the Mac sleeps, which those of time.monotonic() do not there. A
    feeder notices by them that the computer slept."""
    return time.clock_gettime(time.CLOCK_MONOTONIC)


# -- the helper application -----------------------------------------------------------------------

def app_dirs() -> tuple[Path, Path]:
    """The directories in which the application is looked for: the Applications directory of
    the person's account, where `jobos client helper build` puts it, and the one of the Mac."""
    return Path.home() / "Applications", Path("/Applications")


def app_program(cfg: dict) -> str:
    """The program of the helper application for a recorder with the settings `cfg`.

    It is the first that exists of the program that the settings name (`app`), the one in
    the account's Applications directory and the one in the Mac's. Where none exists, the
    answer is the one in the account's directory: that is the place to name as missing.
    """
    places = [str(directory / BUNDLE / PROGRAM) for directory in app_dirs()]
    named = cfg.get("app")
    return next((place for place in ([str(named)] if named else []) + places
                 if os.path.exists(place)), places[0])


def bundle(app: str) -> Path | None:
    """The application whose program is `app`; None for a program that is in none."""
    return next((place for place in Path(app).parents if place.suffix == ".app"), None)


# macOS asks about, and allows, the application that it holds responsible for a program. A program
# that a terminal started is the terminal's, and so is all that this program starts. An application
# that macOS itself starts is responsible for itself, as the one is that the entry at login starts:
# what such a one is told, the recorder is told. So the functions below have macOS open the
# application, with `open`, and never start its program themselves.

ANSWER_SECONDS = 300.0
"""How long `ask` waits for the person's answers."""


def ask(app: str, wait: bool = True) -> None:
    """Have the application whose program is `app` ask the person for what macOS does not allow it
    yet. Returns when the application has ended, which it does once everything is answered, or after
    five minutes. Without `wait` it returns as soon as the application is open.

    The application is no child of this program and outlives it. While its question about the
    microphone stands it waits, because the question about the screen comes from it alone, after
    that answer. A second one that is opened meanwhile asks nothing and ends with the first.

    Raises `OSError` with what `open` said where macOS does not open the application.
    """
    with contextlib.suppress(subprocess.TimeoutExpired):
        _open(app, ["-W"] if wait else [], [], timeout=ANSWER_SECONDS if wait else None)


def ask_for_titles(app: str) -> None:
    """Have the application ask for the permission with which it hears what windows say to a screen
    reader. The question belongs to macOS, and stays on the screen when the application has ended.

    `ask` does not do that, and nothing but a person's word is to (`private_mac.ask_about_safari`).
    Raises what `ask` does."""
    with contextlib.suppress(subprocess.TimeoutExpired):
        _open(app, ["-W"], ["titles"], timeout=20)


def show_settings(page: str) -> None:
    """Open a page of System Settings. Where macOS does not, the person finds it by its name."""
    subprocess.run(["open", page], stdin=subprocess.DEVNULL, capture_output=True)


def allowed(app: str) -> dict:
    """What macOS allows the application whose program is `app`, as the application itself is told:
    `screen` is true or false, and `microphone` is "granted", "denied" or "unknown". Nothing where
    it gave no answer."""
    found = _answered(app, ["state"])
    return found if isinstance(found, dict) else {}


def browsers(app: str, directory: Path, asks: bool = False) -> dict[str, str]:
    """What macOS says of each browser that the list in `directory` has the application ask which of
    its windows are private, by what macOS calls the browser: "allowed", "refused", "open" where it
    has not asked the person yet, or "gone" where nothing is known because the browser does not run.
    With `asks` macOS asks the person about those that run, and this waits for the answers, ten
    minutes at the most. Empty where the application gave no answer.

    macOS puts the application on the page of the permission for Safari by this, where the list has
    Safari, so the person has said yes to that before (`leave_out.ask_safari`)."""
    found = _answered(app, ["browsers", "front", str(directory), *["ask"] * asks],
                      600 if asks else 20)
    return found if isinstance(found, dict) else {}


def _answered(app: str, words: list[str], seconds: float = 20):
    """What the application prints for these words in its own name. None where it gave no answer."""
    try:
        # A new directory for every answer: `open` writes at the end of a file that is there.
        with tempfile.TemporaryDirectory(prefix="jobos-") as directory:
            answer = Path(directory, "answer")
            _open(app, ["-W", "-g", "-o", str(answer)], words, timeout=seconds)
            return json.loads(answer.read_bytes())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def state(app: str) -> dict:
    """What the application whose program is `app` says to `state`, from a new process of it: what
    macOS allows the program that asks (`allowed` has what it allows the application), with
    `leaves_out` that it knows the list of what is left out, with `every_screen` that it can record
    several screens in one picture, and with `asks_browsers` that it can ask browsers which of their
    windows are private, where macOS lets it. Nothing where it gave no answer."""
    try:
        answer = json.loads(subprocess.run([app, "state"], stdin=subprocess.DEVNULL,
                                           capture_output=True, timeout=20).stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    return answer if isinstance(answer, dict) else {}


def _open(app: str, options: list[str], words: list[str], timeout: float | None = None) -> None:
    """Have macOS open a new instance of the application, which is given `words`. With `-W` among
    the `options` of `open` this waits until it has ended.

    `open` ends well whatever became of the application, and complains of one that ended before
    it was looked at, so what it prints is read only where it fails.
    """
    done = subprocess.run(["open", "-n", *options, str(bundle(app)),
                           *(["--args", *words] if words else [])],
                          stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          errors="replace", timeout=timeout)
    if done.returncode != 0:
        said = done.stderr.strip().splitlines()
        raise OSError(said[-1] if said else f"`open` ended with status {done.returncode}")


# -- the session and the screen -------------------------------------------------------------------

@functools.cache
def framework(name: str) -> ctypes.CDLL:
    return ctypes.CDLL(f"/System/Library/Frameworks/{name}.framework/{name}")


def function(library: str, name: str, result, *arguments):
    """A function of a system framework, with its C types declared."""
    found = getattr(framework(library), name)
    found.restype, found.argtypes = result, arguments
    return found


def flag(dictionary, name: str) -> bool:
    """A true or false value of a CFDictionary; False when the key is not there."""
    make = function("CoreFoundation", "CFStringCreateWithCString", c_void_p,
                    c_void_p, c_char_p, c_uint32)
    release = function("CoreFoundation", "CFRelease", None, c_void_p)
    key = make(None, name.encode(), 0x08000100)                 # kCFStringEncodingUTF8
    try:
        value = function("CoreFoundation", "CFDictionaryGetValue", c_void_p,
                         c_void_p, c_void_p)(dictionary, key)
        if not value:
            return False
        kind = function("CoreFoundation", "CFGetTypeID", c_size_t, c_void_p)(value)
        if kind == function("CoreFoundation", "CFBooleanGetTypeID", c_size_t)():
            return bool(function("CoreFoundation", "CFBooleanGetValue", c_bool, c_void_p)(value))
        number = c_int()
        function("CoreFoundation", "CFNumberGetValue", c_bool, c_void_p, c_long, c_void_p)(
            value, 9, ctypes.byref(number))                     # kCFNumberIntType
        return bool(number.value)
    finally:
        release(key)


def session_state() -> tuple[bool, bool]:
    """Whether this process's login session has a desktop, and whether that desktop is locked.

    Two more states count as locked. A session that another person's has replaced on the screen
    is not the one being looked at. And a screen that sleeps is not looked at either; open sound
    streams would also keep the Mac from going to sleep.
    """
    session = function("CoreGraphics", "CGSessionCopyCurrentDictionary", c_void_p)()
    if not session:
        return False, False
    try:
        return True, (flag(session, "CGSSessionScreenIsLocked")
                      or not flag(session, "kCGSSessionOnConsoleKey") or screen_sleeps())
    finally:
        function("CoreFoundation", "CFRelease", None, c_void_p)(session)


def screen_sleeps() -> bool:
    screen = function("CoreGraphics", "CGMainDisplayID", c_uint32)()
    return bool(function("CoreGraphics", "CGDisplayIsAsleep", c_uint32, c_uint32)(screen))


def main_screen() -> tuple[int, int, int, float]:
    """The main screen's number, its width and height in points, and its pixels per point.
    All zero, with one pixel per point, while there is no screen."""
    screen = function("CoreGraphics", "CGMainDisplayID", c_uint32)()
    # The width and the height as the screen is shown: those of a turned screen are turned.
    wide = function("CoreGraphics", "CGDisplayPixelsWide", c_size_t, c_uint32)(screen)
    high = function("CoreGraphics", "CGDisplayPixelsHigh", c_size_t, c_uint32)(screen)
    scale = pixels_per_point(screen, wide, high)
    return (screen, wide, high, scale) if scale else (0, 0, 0, 1.0)


def told_scale(screen: int) -> float | None:
    """The pixels per point of the screen with this number, as macOS tells them to this process.
    None where it does not."""
    mode = function("CoreGraphics", "CGDisplayCopyDisplayMode", c_void_p, c_uint32)(screen)
    if not mode:
        return None
    try:
        points = function("CoreGraphics", "CGDisplayModeGetWidth", c_size_t, c_void_p)(mode)
        pixels = function("CoreGraphics", "CGDisplayModeGetPixelWidth", c_size_t, c_void_p)(mode)
    finally:
        function("CoreGraphics", "CGDisplayModeRelease", None, c_void_p)(mode)
    return pixels / points if points else 1.0


_scales: dict[tuple[int, int, int], float] = {}
"""What a new process was told of a screen, by its number, its width and its height."""


def pixels_per_point(screen: int, wide: int, high: int) -> float | None:
    """The pixels per point of a screen that is `wide` by `high` points. None where there is none.

    macOS tells a process the modes of those screens alone that were there when it first asked for
    one (seen on macOS 27.2). A recorder runs for days, and somebody can plug a screen in meanwhile.
    So a new process is asked for such a one, once: where a feeder ends by itself, `_scales` is
    emptied, because it sees the screens as they are and can have ended for another answer."""
    scale = told_scale(screen)
    if scale or not (screen and wide and high):
        return scale
    if (screen, wide, high) not in _scales:
        with contextlib.suppress(OSError, ValueError, subprocess.SubprocessError):
            _scales[screen, wide, high] = float(subprocess.run(
                helper("macos", "scale", screen), env=helper_environment(dict(os.environ)),
                stdin=subprocess.DEVNULL, capture_output=True, timeout=20).stdout)
    return _scales.get((screen, wide, high))


class Display(NamedTuple):
    """A screen as macOS has it, with what `screens.Screen` has."""

    box: tuple[int, int, int, int]
    """Its place in points. The upper left corner of the main screen is at zero."""
    size: tuple[int, int]
    main: bool
    number: int
    """By which macOS knows it."""


class _Rectangle(ctypes.Structure):
    _fields_ = [(name, c_double) for name in ("left", "top", "width", "height")]


def displays() -> list[Display]:
    """The screens that are on, the main one first. A screen that shows the same as another one is
    none of its own. Empty where macOS names none, and `OSError` on another system."""
    numbers, count = (c_uint32 * 32)(), c_uint32()
    if function("CoreGraphics", "CGGetActiveDisplayList", c_int, c_uint32, c_void_p, c_void_p)(
            len(numbers), numbers, ctypes.byref(count)):
        return []
    main, found = function("CoreGraphics", "CGMainDisplayID", c_uint32)(), []
    for number in numbers[:count.value]:
        if function("CoreGraphics", "CGDisplayMirrorsDisplay", c_uint32, c_uint32)(number):
            continue
        place = function("CoreGraphics", "CGDisplayBounds", _Rectangle, c_uint32)(number)
        box = tuple(int(getattr(place, name)) for name, _ in _Rectangle._fields_)
        scale = pixels_per_point(number, *box[2:])
        if scale:
            found.append(Display(box, recorded_size(*box[2:], scale), number == main, number))
    return sorted(found, key=lambda one: (not one.main, one.box))


def together(shown: Sequence[Display]) -> tuple[tuple[int, int], list[str]]:
    """The size of the one picture of these screens, and a word for each that tells the application
    where it lies in it: the number of the screen, then left, top, width and height of its place,
    with commas between them. There is no word for a screen that is recorded alone. The application
    then records the main one, and the picture is that screen's."""
    whole = screens.arrange(shown, MOST)
    return whole.size, [",".join(map(str, (one.number, *place)))
                        for one, place in zip(shown, whole.places)] if len(shown) > 1 else []


def screen_pixels() -> tuple[int, int]:
    """The main screen's width and height in its own pixels, in which `windows` tells the places."""
    _, wide, high, scale = main_screen()
    return round(wide * scale), round(high * scale)


def recorded_boxes(cfg: dict) -> list[tuple[int, int, int, int]]:
    """The places of the screens that a recorder with the settings `cfg` records, in the pixels of
    the main one, as `windows` tells those of the windows."""
    try:
        shown = screens.recorded(Capture.every_screen(cfg), screens.chosen(cfg))
    except (screens.Unknown, OSError):
        shown = []
    if not shown:
        return [(0, 0, *screen_pixels())]
    *_, scale = main_screen()
    return [tuple(round(side * scale) for side in one.box) for one in shown]


def windows(app: str) -> list[dict]:
    """The windows that are on the screen at this moment, from the front one to the one farthest
    back, as the application whose program is `app` tells them: an object for each, with the fields
    of a `Window` of a look.

    Raises `OSError` with a sentence where there is no such answer. An application that was built
    before it knew the word gives none.
    """
    said, found = "the helper application gave no list of the windows", None
    try:
        done = subprocess.run([app, "windows"], stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=20)
        if done.returncode == UNKNOWN_WORD:
            said = "the helper application is older than this JobOS and cannot tell the windows"
        elif done.returncode:
            said = done.stderr.decode(errors="replace").strip() or said
        else:
            found = json.loads(done.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    if not isinstance(found, list) or not all(isinstance(one, dict) for one in found):
        raise OSError(said)
    return found


def heard_windows(app: str, directory: Path) -> list[dict]:
    """The same with what the browsers say of their windows that the list in `directory` has under
    `asked` or `events`, as the `mark` of each (`leave_out.with_asked`). macOS lets the application
    ask them, and not the terminal in which a command runs, so macOS opens it for this.

    Where it gives no such answer the windows come without marks."""
    found = _answered(app, ["windows", "front", str(directory)])
    if isinstance(found, list) and all(isinstance(one, dict) for one in found):
        return found
    return windows(app)


def recorded_size(wide, high, scale) -> tuple[int, int]:
    """The recording's width and height for a screen of `wide` by `high` points with `scale`
    pixels per point. Both are even: an NV12 picture has one color sample for every two by two
    pixels."""
    across = min(wide * scale, max(wide, ENOUGH_ACROSS))
    factor = min(across / wide, MOST[0] / wide, MOST[1] / high)
    return int(wide * factor) & ~1, int(high * factor) & ~1


# -- the supervisor's side ------------------------------------------------------------------------

class Capture(shared.Capture):
    kind = "macos"

    lasting = ("video", "audio")
    """Both streams go on from one file to the next, and ffmpeg cuts the files under them. macOS
    takes longer to begin a stream than the one before it takes to end. With a stream for each file,
    some of the sound and of the picture would be in neither at every change of files, and a click
    on Stop Sharing in that moment could meet no stream that still tells of it.

    An encoder of the sound that lasts stays in its mode for speech after a call, and would spend
    about fourteen times as many bytes on every silent file from then on. The server finds meetings
    by these bytes and would find none. So the recorder replaces such an encoder in a silence
    (`listening`), and the stream goes on meanwhile."""

    stop_codes = (STOPPED,)
    """The exit codes by which a feeder tells that the person has stopped the recording, also where
    it is the supervisor that ends it. The supervisor looks for them before each writer's turn
    (`Ring.hear`), so that neither writer starts again after a stop that is known by then."""

    def __init__(self, cfg, writers, die_with_parent):
        super().__init__(cfg, writers, die_with_parent)
        self.app = app_program(cfg)
        self.shape = (0, 0, 0)          # the main screen's number, and the recording's size
        self.there: list[Display] = []  # the screens of the last look at them
        self.parts: list[str] = []      # what the application is told of several (`together`)
        self.given: list[str] = []      # and what the feeder that runs was told
        self.consent = "unknown"
        self.microphone = "unknown"
        self.ask_at = 0.0
        self.knows_the_list = False     # whether the application does, by its last answer
        self.knows_screens = False      # and whether it can record several
        self.users = calls.Handed.of_recorder(cfg["state_dir"])

    @classmethod
    def leaves_out(cls, cfg):
        """How the helper application that is there leaves something out: "cut", because macOS takes
        an application out of the picture and its sound out of the sound for it, "apps" where it
        was built before it knew the private windows of browsers, and "older" where it does not
        know the list. Where there is none, the one that this JobOS builds counts: nothing is
        recorded without one."""
        app = app_program(cfg)
        if not os.path.exists(app):
            return "cut"
        known = state(app).get("leaves_out", 0)
        return "older" if not known else "apps" if known == 1 else "cut"

    @classmethod
    def every_screen(cls, cfg):
        """As `leaves_out`, the application that this JobOS builds counts where there is none."""
        app = app_program(cfg)
        if os.path.exists(app) and not state(app).get("every_screen"):
            raise screens.Unknown(ALONE)
        there = displays()
        if not there:
            raise OSError("macOS names no screen that could be recorded")
        return there

    def login(self):
        return session_state()

    def changed(self):
        """Whether the next pass is to come at once: the screen has been locked while something is
        recorded, or it is locked no more. What is said in front of a locked computer is not to be
        in the sound, and what comes after the unlock is. One call within the process tells it."""
        return self.gate in ("recording", "locked") and (
            self.is_locked() != (self.gate == "locked"))

    def is_locked(self):
        return self.login()[1]

    def ask(self) -> None:
        """Learn what macOS allows the application, from a new process of it. A process that
        runs already keeps being told what was true when it first asked.

        So does the one that records the sound. It goes on from file to file, and a microphone that
        the person allows meanwhile would be heard only by the next recorder. So the sound gets new
        programs where the microphone is allowed now and was not, or the other way round."""
        if clock() < self.ask_at:
            return
        answer = state(self.app)
        if "screen" in answer:
            self.consent = "granted" if answer["screen"] else "needed"
            before, self.microphone = self.microphone, answer.get("microphone", "unknown")
            if (self.microphone == "granted") != (before == "granted"):
                self.audio.renew = True     # a writer that does not run yet begins with the answer
            self.knows_the_list = "leaves_out" in answer
            self.knows_screens = bool(answer.get("every_screen"))
        well = self.consent == "granted" and self.microphone == "granted"
        self.ask_at = clock() + (ASK_AGAIN_SECONDS if well else ASK_SECONDS)

    def signal(self, desktop_signal):
        # Asked whatever the gate turns out to be: also before this computer is paired, the
        # status file says whether macOS allows the screen.
        self.ask()
        feeders = [writer.feeder for writer in (self.video, self.audio) if writer.feeder]
        screen = super().signal(desktop_signal)
        # The person's stop is read here and not first in `Writer.tick`. While recording is
        # allowed, the pause is made before the recorder looks at it, which then ends both writers
        # and starts neither again. Where recording is paused, the gate has ended them, and `tick`
        # finds no feeder any more whose end tells of the stop. Recording would go on once the
        # pause of a deletion has ended. A feeder that the recorder has ended tells of a stop only
        # where the person was first (`main`).
        if (self.gate in ("recording", "paused")
                and any(feeder.poll() == STOPPED for feeder in feeders)):
            self.feeder_exit(STOPPED)
        return screen

    def ready(self):
        screen, wide, high, scale = main_screen()
        if not wide or not high:
            return "no_session"
        self.shape, self.parts = (screen, *recorded_size(wide, high, scale)), []
        try:
            # While they sleep macOS names none, and those of the last look are there all the same.
            self.there = displays() or self.there
        except OSError:
            self.there = []             # and the main one is recorded, as main_screen has it
        shown = screens.recorded(self.there, screens.chosen(self.cfg))
        if self.knows_screens and len(shown) > 1:
            size, self.parts = together(shown)
            self.shape = (screen, *size)
        if self.video.feeder and self.parts != self.given:
            # A screen has come or gone, or the person has chosen anew. The next feeder begins in
            # this pass. The one of a screen that is recorded alone sees another shape by itself.
            self.video.stop("other screens are to be recorded")
        if self.consent != "granted":
            return "consent_needed"
        if self.microphone != "granted":
            self.error = ("macOS keeps JobOS from using the microphone (System Settings, Privacy "
                          "& Security, Microphone). Your own voice is not recorded.")
        elif "microphone" in self.error:
            self.error = ""
        return "recording"

    def screen(self):
        return f"{self.shape[1]}x{self.shape[2]}"

    def video_arguments(self):
        _, width, height = self.shape
        return "h264_videotoolbox", [
            *UNSTUDIED,
            "-f", "rawvideo", "-pix_fmt", "nv12", "-video_size", f"{width}x{height}",
            "-framerate", str(self.cfg["fps"]), *COLORS,
            "-use_wallclock_as_timestamps", "1", "-i", "-", "-fps_mode", "passthrough",
            # allow_sw: a virtual machine has no hardware encoder, and macOS then encodes in
            # software.
            "-c:v", "h264_videotoolbox", "-allow_sw", "1", "-profile:v", "high",
            "-q:v", str(self.cfg.get("video_quality", 55)), "-bf", "0",
            *(word.format(gop=self.cfg["gop_seconds"]) for word in QUALITY)]

    def feeder_command(self, writer="video"):
        # Only for an application that knows the words: an older one ends at once with them.
        front = ["front", Path(self.cfg["state_dir"], "front")] if self.knows_the_list else []
        if writer == "audio":
            words = ["sound", self.app]
        else:
            self.given = self.parts
            words = ["screen", self.app, *self.shape[1:], self.cfg["fps"], *self.parts]
        return helper("macos", *words, *front, python=self.cfg["python"])

    def set_environment(self, env):
        self.users.give(env)
        env[shared.PAUSE_FLAG] = str(self.pause)

    def sound_users(self):
        """As the application has seen them beside the sound (`Sound.tell`). One that was built
        before it knew of calls says nothing."""
        return self.users.read()

    def feeder_exit(self, code, writer="video"):
        """A writer's feeder has ended: by itself, or as the recorder ended it, where it tells of
        the person's stop all the same (`stop_codes`). A stream that the person ended in the menu
        bar is a pause, which lasts until the person resumes the recording."""
        self.ask_at = 0.0
        _scales.clear()
        if code == STOPPED:
            # Not while the screen is locked: a stream that ends then is not taken for the
            # person's choice.
            present, locked = session_state()
            if present and not locked:
                pairing.pause(self.pause)
        elif code == NO_PICTURE and writer == "video":
            self.error = "macOS gave no picture of the screen."
        else:
            shared.say_why(self.video if writer == "video" else self.audio, code)

    def report(self, segments):
        report = super().report(segments)
        # The error is over once the video writer that was started after it has written into a
        # segment.
        if (segments and self.error.startswith("macOS gave no picture")
                and segments[-1][2] >= self.video.started_at):
            self.error = report["error"] = ""
        wanted, allowed = screens.chosen(self.cfg), {"microphone": self.microphone}
        told = screens.told(self.there, wanted)
        if told and wanted == screens.ALL and not self.knows_screens:
            told = {"screens": {"recorded": 1, "says": ALONE}}
            allowed["screens"] = [1, len(self.there)]
        return dict(report, grabber="screencapturekit", allowed=allowed, **told)


# -- the feeders ----------------------------------------------------------------------------------

class Side(shared.Samples):
    """One side of what the application sends. The first side also keeps the program running."""

    def __init__(self, sound=None):
        super().__init__()
        self.sound = sound

    def read(self):
        if self.sound:
            # In every turn of the stream, which takes 40 ms, and not only where the devices are
            # looked at, every two seconds: the recorder hears of a person's stop by the end of
            # this feeder, and records the picture until then.
            self.sound.keep()
            self.sound.deliver()

    def follow(self):
        """Nothing to do: the application ends by itself where the microphone is another one, and
        `keep` starts it again."""


class Sound:
    """The application's `sound` program, whose packets a thread sorts by side. `words` follow that
    one, and say where the list of what is left out is. Some packets say who else uses the sound,
    and go to the recorder by a thread of their own."""

    def __init__(self, program, *words):
        self.command = [program, "sound", *words]
        self.sides = [Side(self), Side()]
        self.lock = threading.Lock()
        self.waiting = [array.array("h"), array.array("h")]
        self.process, self.next_start = None, 0.0
        self.users, self.said = calls.Handed.of_feeder(os.environ), queue.SimpleQueue()
        if self.users:
            threading.Thread(target=self.tell, daemon=True).start()

    def keep(self):
        """Start the program, and start it again when it has ended, as it does by itself to go
        on with another microphone. If it ended because macOS does not allow the stream or the
        person ended it, this feeder ends at once with the same exit code. It then drops what it
        has not written yet, about a tenth of a second (`shared.interleave`), as it does wherever
        it is told to end."""
        if self.process is not None:
            code = self.process.poll()
            if code is None:
                return
            if code in (STOPPED, REFUSED):
                self.end(code)
        if clock() < self.next_start:
            return
        self.next_start = clock() + 2
        self.process = subprocess.Popen(self.command, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE)
        threading.Thread(target=self.sort, args=(self.process.stdout,), daemon=True).start()

    def stopped(self) -> bool:
        """Whether the person has ended the program's stream, as it is at this moment. `keep` looks
        once in every turn of the stream, which can wait for a reader that does not read."""
        return self.process is not None and self.process.poll() == STOPPED

    def sort(self, pipe):
        """Read packets until the program ends: a byte for the side, the number of samples as
        32 bits, then the samples. Where the byte is `USERS`, JSON stands in their place."""
        with pipe:
            while len(head := pipe.read(5)) == 5:
                side, count = head[0], struct.unpack("<I", head[1:])[0]
                data = pipe.read(2 * count)
                if len(data) < 2 * count or side > USERS:
                    return
                if side == USERS:
                    if self.users:
                        self.said.put(data)
                    continue
                with self.lock:
                    self.waiting[side].frombytes(data)

    def tell(self):
        """Tell the recorder who uses the sound, by the last of what the application has said.

        This has a thread of its own beside the one that reads the pipe, because writing it down
        waits for the disk. The pipe holds a third of a second of the sound at the most. When it is
        full, the application waits as well."""
        while True:
            said = self.said.get()
            while not self.said.empty():
                said = self.said.get()
            with contextlib.suppress(ValueError):
                self.users.write(*calls_macos.users(said))

    def deliver(self):
        """Hand each side the samples that have arrived for it."""
        with self.lock:
            for side, samples in zip(self.sides, self.waiting):
                side.samples.extend(samples)
                del samples[:]

    def end(self, code):
        end(code)


def end(code):
    """End this process at once, without the interpreter's own shutdown: a thread can still be
    reading a pipe."""
    sys.stderr.flush()
    os._exit(code)


def main(argv):
    if argv[0] == "scale":              # for `pixels_per_point`, which asks a new process
        print(told_scale(int(argv[1])) or "", flush=True)
        return 0
    # Asked to stop, end at once. The application's process watches this one, and stops its stream
    # and ends once this one is gone. Nobody waits for that.
    # An interrupt from the terminal reaches this process together with the recorder that
    # started it, which is stopping it in that same moment. Where the person had stopped the sound
    # by then, this process is the only one that knows it, and tells the recorder by its end.
    sound = Sound(*argv[1:]) if argv[0] == "sound" else None
    for asked in (signal.SIGTERM, signal.SIGINT):
        signal.signal(asked, lambda *_: end(STOPPED if sound and sound.stopped() else 0))
    out = sys.stdout.buffer
    if sound:
        ending = shared.Ending(lambda: session_state()[1])
        if not ending.look():
            threading.Thread(target=ending.watch, args=(threading.Event(),), daemon=True).start()
            shared.interleave(sound.sides, out, clock, ended=lambda: ending.code)
        # The pause can be that of a deletion, which the person's stop outlasts. At a lock macOS can
        # have ended the stream (`Capture.feeder_exit`).
        return STOPPED if ending.code == shared.PAUSED and sound.stopped() else ending.code
    app, (width, height, fps) = argv[1], map(int, argv[2:5])
    parts = list(itertools.takewhile(lambda word: word != "front", argv[5:]))
    for directory in argv[6 + len(parts):]:
        # The application before this one can have been ended while it wrote the names of the
        # applications in front. The recorder, which removes such files at its start, runs on.
        own_files.remove_unfinished(Path(directory, "now.json"), own_files.WRITE_SECONDS)

    def same_screen():
        if parts:
            there = displays()
            return not there or together(there) == ((width, height), parts)
        _, wide, high, scale = main_screen()
        return not wide or recorded_size(wide, high, scale) == (width, height)

    return feed_screen([app, "screen", str(width), str(height), str(fps), *argv[5:]],
                       width * height * 3 // 2, out, same_screen=same_screen,
                       final=(STOPPED, REFUSED), clock=clock,
                       ended=shared.Ending(lambda: session_state()[1]).look)


if __name__ == "__main__":
    end(main(sys.argv[1:]))
