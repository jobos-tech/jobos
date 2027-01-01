"""Capture on Windows: the screen through ffmpeg, both sides of the sound through WASAPI.

The supervisor loads this module in the recorder, which is an ordinary process of the person
who is logged in. `Capture` decides when recording is allowed and gives each writer its feeder,
which is this module run as a program:

    python -m jobos.client.recorder.windows screen FRONT FFMPEG WIDTH HEIGHT TURN FPS GRABBER
    python -m jobos.client.recorder.windows screens FRONT FFMPEG FPS GRABBER SCREEN SCREEN...
    python -m jobos.client.recorder.windows sound

The screen feeder writes NV12 pictures to its standard output, each with its time (`shared.Dated`),
the sound feeder 16-bit stereo samples at 48 kHz. While a window of an application can be seen that
the person has left out of the recording, a plain picture takes the place of each one that the
screen feeder reads. The directory FRONT has the list of those applications
(`jobos.client.recorder.front`). The sound feeder also looks every two seconds which programs use
the sound, by which the recorder knows the end of a call (`jobos.client.recorder.calls_windows`).

Several screens are in one picture, as `jobos.client.recorder.screens` arranges them. The feeder is
then the one called `screens` and has a word for each, the main one first, by its place on the
desktop: LEFT,TOP,WIDTH,HEIGHT,TURN. Desktop Duplication has a program for each screen, whose
pictures the feeder puts together (`shared.Together`), or one for all screens of the first graphics
adapter (`grab_outputs`), and GDI reads all of them with one. Where neither gives a picture, the
main screen is recorded alone until the others are tried again.

ffmpeg's `ddagrab` reads the screen through Desktop Duplication, which hands over a picture only
when the screen has changed. The screen feeder writes the last picture again meanwhile, so a
file keeps growing and gets its keyframes although the screen is not grabbed at a fixed rate.
Where `ddagrab` has no picture within a second of its start, GDI takes the first one. A computer
without a graphics chip, as many virtual machines are, has no Desktop Duplication: there
`ddagrab` ends as soon as it is started. The first screen feeder of a run then ends at once with
`CANNOT_GRAB`, and the next one reads the screen through GDI. Only the first feeder gives up at
once. Where Desktop Duplication works, `ddagrab` ends in the same way while another desktop is in
front, such as a prompt for an administrator's approval, and a later feeder starts it again until
the screen is back. Every start of the recorder tries Desktop Duplication first. ffmpeg has no
input for what the computer plays, so the sound feeder reads both sides from WASAPI itself.

One recorder runs per ring. It holds a mutex for as long as it lives and stops when a process
of the same login session sets an event, which is what `request_stop` does. `names` makes
the names of both from the ring's directory.

The system's libraries, COM and the registry are reached through the standard library alone.
They are loaded inside the functions that use them, so the module imports on every system.
"""

from __future__ import annotations

import array
import ctypes
import functools
import hashlib
import operator
import os
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from ctypes import (POINTER, byref, c_int, c_int64, c_uint32, c_uint64, c_ushort, c_void_p,
                    c_wchar_p)
from pathlib import Path
from typing import NamedTuple, Sequence

from jobos.client import recorder
from jobos.client.recorder import calls, screens, shared
from jobos.client.recorder.shared import (CANNOT_GRAB, NO_PICTURE, QUALITY, RATE, Part, Together,
                                          feed_screen)

WINDOWS = sys.platform == "win32"

RUNNING = "Local\\JobOS-recorder"
STOP = "Local\\JobOS-recorder-stop"
"""How the names begin by which the processes of one login session find the recorder of a
ring: a mutex that exists while the recorder runs, and an event that asks it to stop. `names`
completes them for one ring.

`Local\\` is the namespace of the session. Making and opening a name there needs no privilege,
and each session has names of its own, so every person who is logged in can have a recorder."""

NORMAL, BELOW_NORMAL = 0x00000020, 0x00004000
"""NORMAL_PRIORITY_CLASS and BELOW_NORMAL_PRIORITY_CLASS."""

TURN_SECONDS, EVERY_SECONDS = 1.0, 5.0
"""How long the programs of the picture have normal priority, and in how many seconds
(`take_turns`)."""

TURNS = {0: "", 1: ",transpose=clock", 2: ",hflip,vflip", 3: ",transpose=cclock"}
"""The filter that sets a picture of `ddagrab` upright, by the quarter turns of the screen.
Desktop Duplication hands over the picture of a turned screen as the panel has it."""

MOST = 16384, 16384
"""How large a picture x264 takes at the most, and so how large the one of all screens can be. The
encoders of the graphics chips take less, 4,096 pixels each way as a rule. One that cannot do the
size that is recorded fails its test (`Capture.encodes`) and gives way to the next."""

AGAIN_SECONDS = 600
"""How long the main screen is recorded alone before the others are tried again with it."""

TWICE_SECONDS = 600
"""Within how long two feeders that got no picture make the next one read the screen the other way.
A recorder runs for weeks, and one such feeder now and then says nothing against its way."""

ALONE = ("Windows gives no picture of all your screens together, so your main screen is recorded "
         "alone.")
"""What the status says meanwhile."""

ASKED = ("Windows shows a question of its own, and no picture of your screens is recorded until it "
         "is answered.")
"""What the status says while another desktop is in front (`another_desktop`)."""

NOT_TAKEN = 8
"""The exit code of a screen feeder whose encoder takes no pictures any more (`ToEncoder`)."""

HANGS_SECONDS, LOOK_SECONDS = 20, 1.0
"""How long a picture waits for its encoder before that one counts as hanging, and the seconds from
one look at it to the next. A slow encoder takes a picture within a few seconds on a busy
computer."""

ENCODERS = {
    "h264_qsv": ("-c:v", "h264_qsv", "-global_quality", "{crf}", "-bf", "0", "-forced_idr", "1"),
    "h264_nvenc": ("-c:v", "h264_nvenc", "-rc", "constqp", "-qp", "{crf}", "-bf", "0",
                   "-forced-idr", "1"),
    "h264_amf": ("-c:v", "h264_amf", "-rc", "cqp", "-qp_i", "{crf}", "-qp_p", "{crf}",
                 "-bf", "0", "-forced_idr", "1"),
    "libx264": ("-c:v", "libx264", "-preset", "{preset}", "-crf", "{crf}", "-qmin", "{finest}",
                "-threads", "4", "-thread_type", "slice"),
}
"""The H.264 encoders in the order they are tried, each with its arguments for a constant
quality. Those of the graphics chip come first, because they leave the processor to the person's
own work. x264 comes last and is not tried: it runs on every computer.

An encoder of the graphics chip marks the key frames that it is asked for (`QUALITY`) only where its
own option for that is set, `forced_idr` or `forced-idr`. `h264_amf` has one since ffmpeg 8.0.

x264 encodes four slices of a picture side by side. Left to itself it encodes whole pictures side by
side, one and a half for each processor, and holds back as many. The feeder gives one picture a
second of a still screen, so the file would hold nothing for the first 22 seconds on a computer with
4 processors, and for the first 50 on one with 24. With slices it is 13 seconds on each."""


@functools.cache
def dll(name):
    """One of the system's libraries. A call into it keeps its error code for `last_error`."""
    return ctypes.WinDLL(name, use_last_error=True)


def function(library, name, result, *arguments):
    """A function of a system library, with the types of its result and of its arguments."""
    found = getattr(dll(library), name)
    found.restype, found.argtypes = result, arguments
    return found


def last_error() -> int:
    """The error code that this thread's last call through `function` left."""
    return ctypes.get_last_error()


# The session.

def session_state() -> tuple[bool, bool]:
    """Whether the session of this process is on a screen, and whether that screen is locked.

    A recorder runs in the session of the person who started it, so the first answer is always
    yes. A session from which another person's has taken the screen counts as locked. When
    Windows does not answer, the screen counts as open.
    """
    query = function("wtsapi32", "WTSQuerySessionInformationW", c_int, c_void_p, c_uint32,
                     c_int, POINTER(c_void_p), POINTER(c_uint32))
    free = function("wtsapi32", "WTSFreeMemory", None, c_void_p)
    buffer, size = c_void_p(), c_uint32()
    # This computer, the session of this process, WTSSessionInfoEx.
    if not query(None, 0xFFFFFFFF, 25, byref(buffer), byref(size)):
        return True, False
    try:
        # WTSINFOEXW: Level, and from byte 8 on SessionId, SessionState and SessionFlags.
        _, state, flags = ctypes.cast(buffer.value + 8, POINTER(c_int * 3)).contents
    finally:
        free(buffer)
    # The state WTSActive is 0, and so is the flag WTS_SESSIONSTATE_LOCK.
    return True, state != 0 or flags == 0


def another_desktop() -> bool:
    """Whether Windows has another desktop in front than the one of the person's programs, as while
    it asks for an administrator's approval. No program of the person gets a picture then, whichever
    way it reads the screen. The lock screen is such a desktop too (`session_state`).

    Only a refusal counts. A program without a screen gets another error, and a recorder that took
    that for a question would wait for its end for ever."""
    desktop = function("user32", "OpenInputDesktop", c_void_p, c_uint32, c_int, c_uint32)(
        0, 0, 0x0001)           # DESKTOP_READOBJECTS
    if desktop:
        function("user32", "CloseDesktop", c_int, c_void_p)(desktop)
        return False
    return last_error() == 5    # ERROR_ACCESS_DENIED


def mode_of(device: str | None) -> tuple[int, int, int, int, int]:
    """The place on the desktop and the size in pixels of the screen of a display device (left, top,
    width, height), and its quarter turns (0 to 3); without a name, of the main screen. All of them
    are 0 when Windows names no mode. What Windows says here is the same for every program, whatever
    the zoom of the screen is."""
    mode = (ctypes.c_ubyte * 220)()         # DEVMODEW
    ctypes.memmove(byref(mode, 68), (220).to_bytes(2, "little"), 2)     # dmSize
    current = function("user32", "EnumDisplaySettingsW", c_int, c_wchar_p, c_uint32, c_void_p)
    if not current(device, 0xFFFFFFFF, byref(mode)):    # ENUM_CURRENT_SETTINGS
        return 0, 0, 0, 0, 0

    def number(at):
        return int.from_bytes(bytes(mode[at:at + 4]), "little", signed=True)
    # dmPosition, dmPelsWidth, dmPelsHeight, dmDisplayOrientation.
    return number(76), number(80), number(172), number(176), number(84)


def display_mode() -> tuple[int, int, int]:
    """The width and the height of the main screen in pixels, and its quarter turns (0 to 3).
    All three are 0 when Windows names no mode."""
    return mode_of(None)[2:]


class Monitor(NamedTuple):
    """A screen as Windows has it, with what `screens.Screen` has."""

    name: str
    """What Windows calls its display device, such as `\\\\.\\DISPLAY1`."""
    box: tuple[int, int, int, int]
    """Left, top, width and height on the desktop, in pixels."""
    main: bool
    turn: int
    """Its quarter turns, as `TURNS` has them."""

    @property
    def size(self) -> tuple[int, int]:
        return self.box[2:]

    def word(self) -> str:
        """By which its feeder is told of it."""
        return ",".join(map(str, (*self.box, self.turn)))


def monitors() -> list[Monitor]:
    """The screens of the desktop at this moment, the main one first. Two that show the same are
    one. Empty when Windows names no mode of the main one."""
    width, height, turn = display_mode()
    if not width:
        return []
    ask = function("user32", "EnumDisplayDevicesW", c_int, c_void_p, c_uint32, c_void_p, c_uint32)
    main, others = "", []
    for number in range(64):        # more outputs than a computer has
        device = (ctypes.c_ubyte * 840)()       # DISPLAY_DEVICEW
        ctypes.memmove(device, (840).to_bytes(4, "little"), 4)      # cb
        if not ask(None, number, byref(device), 0):
            break
        name = bytes(device[4:68]).decode("utf-16-le").partition("\0")[0]
        state = int.from_bytes(bytes(device[324:328]), "little")
        if state & 0x4:             # DISPLAY_DEVICE_PRIMARY_DEVICE
            main = name
        elif state & 0x1:           # DISPLAY_DEVICE_ATTACHED_TO_DESKTOP
            *box, turned = mode_of(name)
            if box[2]:
                others.append(Monitor(name, tuple(box), False, turned))
    # The corner of the main screen is the one from which Windows counts.
    return [Monitor(main, (0, 0, width, height), True, turn), *others]


def look(cfg: dict) -> tuple[list, list]:
    """The windows on the desktop, from front to back (`front.Window`), and the places of the
    recorded screens there (`front.Box`). For a command that has to say what is open. It waits for
    the names that the Start menu has for the programs, and a browser that has yet to say what its
    windows are gets its second for that. Raises OSError with a sentence where Windows does not tell
    it."""
    from jobos.client.recorder import front_windows

    there = [one.box for one in screens.recorded(monitors(), screens.chosen(cfg))]
    if not there:
        raise OSError("Windows names no screen that could be recorded.")
    try:
        found = front_windows.look()
        if front_windows.named():
            found = front_windows.look()
        while any(one.new for one in found):
            time.sleep(0.05)
            found = front_windows.look()
        return found, there
    except OSError as error:
        raise OSError(f"Windows did not tell which windows are open: {error.strerror}") from error


def microphone_allowed() -> bool:
    """Whether Windows lets desktop apps use the microphone: Settings, Privacy & security,
    Microphone. The switch exists for the computer, for the account and for its desktop apps;
    any of the three can deny it."""
    import winreg
    store = (r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager"
             r"\ConsentStore\microphone")
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, store), (winreg.HKEY_CURRENT_USER, store),
                      (winreg.HKEY_CURRENT_USER, store + r"\NonPackaged")):
        try:
            with winreg.OpenKey(root, key) as opened:
                if winreg.QueryValueEx(opened, "Value")[0] == "Deny":
                    return False
        except OSError:
            pass
    return True


class WindowClass(ctypes.Structure):
    """WNDCLASSW."""

    _fields_ = [("style", c_uint32), ("procedure", c_void_p), ("extra", c_int),
                ("window_extra", c_int), ("instance", c_void_p), ("icon", c_void_p),
                ("cursor", c_void_p), ("brush", c_void_p), ("menu", c_wchar_p),
                ("name", c_wchar_p)]


def hidden_window(answer):
    """Give the calling thread a window that nobody sees, and answer its messages for as long
    as the process lives. This call does not return before that.

    `answer(message, first)` gets a message's number and its first parameter and gives the
    reply, or None to leave the message to Windows.
    """
    word, long = ctypes.c_size_t, ctypes.c_ssize_t      # WPARAM; LPARAM and LRESULT
    default = function("user32", "DefWindowProcW", long, c_void_p, c_uint32, word, long)

    def receive(window, message, first, second):
        reply = answer(message, first)
        return default(window, message, first, second) if reply is None else reply
    procedure = ctypes.WINFUNCTYPE(long, c_void_p, c_uint32, word, long)(receive)
    name = "JobOS recorder"
    kind = WindowClass(procedure=ctypes.cast(procedure, c_void_p).value, name=name)
    function("user32", "RegisterClassW", c_ushort, c_void_p)(byref(kind))
    function("user32", "CreateWindowExW", c_void_p, c_uint32, c_wchar_p, c_wchar_p, c_uint32,
             c_int, c_int, c_int, c_int, c_void_p, c_void_p, c_void_p, c_void_p)(
                 0, name, name, 0, 0, 0, 0, 0, None, None, None, None)
    message = (ctypes.c_ubyte * 48)()       # MSG
    take = function("user32", "GetMessageW", c_int, c_void_p, c_void_p, c_uint32, c_uint32)
    pass_on = function("user32", "DispatchMessageW", long, c_void_p)
    while take(message, None, 0, 0) > 0:
        pass_on(message)


def own_job():
    """Put this process into a job object that ends every process in it once its last handle
    is closed. This process holds the only handle, so the programs it starts end with it,
    however it ends."""
    job = function("kernel32", "CreateJobObjectW", c_void_p, c_void_p, c_void_p)(None, None)
    limits = (ctypes.c_ubyte * 144)()       # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    # LimitFlags: JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE.
    ctypes.memmove(byref(limits, 16), (0x2000).to_bytes(4, "little"), 4)
    # 9 is JobObjectExtendedLimitInformation.
    function("kernel32", "SetInformationJobObject", c_int, c_void_p, c_int, c_void_p,
             c_uint32)(job, 9, byref(limits), 144)
    me = function("kernel32", "GetCurrentProcess", c_void_p)()
    function("kernel32", "AssignProcessToJobObject", c_int, c_void_p, c_void_p)(job, me)
    return job      # a handle that nothing closes before the process ends


def names(root) -> tuple[str, str]:
    """The names of the mutex and of the stop event of the recorder whose ring is the
    directory `root`.

    Both end with the first eight hexadecimal digits of the SHA-256 of the directory's
    absolute path. So each ring has one recorder, a second copy of JobOS in the same session
    records beside the first, and a request to stop reaches the recorder of its own ring only.
    """
    ring = hashlib.sha256(os.path.abspath(root).encode()).hexdigest()[:8]
    return f"{RUNNING}-{ring}", f"{STOP}-{ring}"


def request_stop(root) -> bool:
    """Ask the recorder of the ring in the directory `root` to stop. Whether there was one to
    ask.

    Any process of the same person in the same session may call this. The recorder then closes
    its files and ends, which takes a few seconds. The answer is False once it has ended, so a
    caller that has to wait for the end asks again until then.
    """
    if not WINDOWS:
        return False
    # 0x0002 is EVENT_MODIFY_STATE, the one right that setting an event needs.
    event = function("kernel32", "OpenEventW", c_void_p, c_uint32, c_int, c_wchar_p)(
        0x0002, 0, names(root)[1])
    if not event:
        return False
    try:
        return bool(function("kernel32", "SetEvent", c_int, c_void_p)(event))
    finally:
        function("kernel32", "CloseHandle", c_int, c_void_p)(event)


# The supervisor's side.

def take_turns(programs, over: threading.Event) -> None:
    """Have the programs that `programs()` names, those that grab the screen and those that encode
    its picture, give way to the person's own work until `over` is set.

    While other programs take every processor, Windows gives one of a lower priority no turn at all,
    and nothing is recorded of the screen for as long. With normal priority all the time they would
    take a good part of the processors from the person. So they have it for `TURN_SECONDS` out of
    every `EVERY_SECONDS` and run below it otherwise.

    A picture goes from the one program to the other, and the recorder has started the one and the
    screen feeder the other. Both go by the performance counter, which is the same for all
    processes, so the turns of the two fall together."""
    set_class = function("kernel32", "SetPriorityClass", c_int, c_void_p, c_uint32)
    while True:
        now = clock()
        priority = NORMAL if now % EVERY_SECONDS < TURN_SECONDS else BELOW_NORMAL
        for one in list(programs()):    # a copy, because another thread starts and closes them
            set_class(one._handle, priority)
        if over.wait(TURN_SECONDS - now % TURN_SECONDS):
            return


def in_turns(programs) -> threading.Event:
    """`take_turns` in a thread of its own, until the event that this returns is set."""
    over = threading.Event()
    threading.Thread(target=take_turns, args=(programs, over), daemon=True).start()
    return over


def last_turn(*programs) -> None:
    """Give these programs, which grab the screen, normal priority right before they are ended.

    In the middle of a reading through GDI a program keeps everybody waiting who reads the screen,
    and it ends only after that. Most of the time it runs below normal priority (`take_turns`), and
    once its feeder has ended, nobody gives it a turn any more. Where another program never rested,
    one that was ended so was there for another 14 to 48 seconds, and somebody else waited up to 35
    for the next picture. At a change of films the next one had none for 50. After this it was gone
    within a tenth of a second. Where Windows refuses, the program is ended as it is."""
    set_class = function("kernel32", "SetPriorityClass", c_int, c_void_p, c_uint32)
    for one in programs:
        set_class(one._handle, NORMAL)


class Listed(ctypes.Structure):
    """PROCESSENTRY32W, a process in Windows' list of all."""

    _fields_ = [("size", c_uint32), ("usage", c_uint32), ("pid", c_uint32),
                ("heap", ctypes.c_size_t), ("module", c_uint32), ("threads", c_uint32),
                ("parent", c_uint32), ("priority", c_int), ("flags", c_uint32),
                ("name", ctypes.c_wchar * 260)]


def last_turn_behind(feeder) -> None:
    """The same for each ffmpeg that this feeder has started, before the recorder ends the feeder and
    they go with it (`own_job`). The recorder knows the feeder alone. Between the two there can be
    one more program, which starts Python in an environment of its own."""
    if not WINDOWS:
        return
    close = function("kernel32", "CloseHandle", c_int, c_void_p)
    # 0x2 is TH32CS_SNAPPROCESS.
    every = function("kernel32", "CreateToolhelp32Snapshot", c_void_p, c_uint32, c_uint32)(0x2, 0)
    if every in (None, 0, c_void_p(-1).value):
        return
    started, one, step = {}, Listed(size=ctypes.sizeof(Listed)), "Process32FirstW"
    while function("kernel32", step, c_int, c_void_p, c_void_p)(every, byref(one)):
        started.setdefault(one.parent, []).append((one.pid, one.name.lower()))
        step = "Process32NextW"
    close(every)
    left = [feeder.pid]
    while left:
        # Each only once: Windows gives a number out again, and the line could come back to itself.
        for number, name in started.pop(left.pop(), ()):
            left.append(number)
            if name != "ffmpeg.exe":    # for the same reason it can be a program of the person
                continue
            # 0x200 is PROCESS_SET_INFORMATION.
            process = function("kernel32", "OpenProcess", c_void_p, c_uint32, c_int, c_uint32)(
                0x200, 0, number)
            if process:
                function("kernel32", "SetPriorityClass", c_int, c_void_p, c_uint32)(process, NORMAL)
                close(process)


class Capture(shared.Capture):
    """When to record on Windows, and what the two writers run."""

    kind = "windows"

    lasting = ("audio",)
    """The feeder of the sound goes on from one file to the next, and ffmpeg cuts the files under
    it. A new one has to start Python and open the two devices before it can write anything, and
    on a busy computer that takes long.

    The picture gets a writer for each file. ffmpeg can cut it only at a picture that the encoder
    marks as a key frame, and of the encoders of the graphics chips only NVIDIA's has been tried.
    Where one came late, so would every file."""

    def __init__(self, cfg, writers, die_with_parent):
        super().__init__(cfg, writers, die_with_parent)
        # What is recorded now, the main screen first, and what the last feeder was started with.
        self.screens = self.given = [Monitor("", (0, 0, 0, 0), True, 0)]
        self.there: list[Monitor] = []      # every screen of the computer
        self.encoder, self.tested = "", (0, 0)      # the size for which it was chosen
        self.gave_up = False        # whether an encoder of the graphics chip failed in the film
        # How the main screen is read alone, and how several are.
        self.grabber = self.together = "ddagrab"
        self.fed = False            # whether a feeder of this run has read the main screen alone
        self.barred = ""            # the way in which no program could begin to read it
        # Several screens that a feeder was started for, with the way they were read. Then those
        # that gave no picture together either way, and the moment at which they are tried again.
        self.tried: tuple[list[Monitor], str] = [], ""
        self.refused: list[Monitor] = []
        self.again_at = 0.0
        self.misses = self.failures = 0
        self.missed_at = 0.0        # when a feeder ended last without a picture
        # Whether another desktop is in front, and whether one has been since the picture's feeder
        # was started.
        self.asking = self.asked = False
        self.hears = True           # whether Windows lets JobOS use the microphone
        self.closed = threading.Event()
        self.users = calls.Handed.of_recorder(cfg["state_dir"])
        self.claim()
        own_job()
        # Windows tells only a program with a window that the person signs out or that the
        # computer shuts down. It ends the others as they are, and the files they have open are
        # left without their end. 0x3FF is the highest level a program can ask for, so this
        # process is told before the programs it started, which keep the default of 0x280.
        function("kernel32", "SetProcessShutdownParameters", c_int, c_uint32, c_uint32)(
            0x3FF, 0)
        threading.Thread(target=hidden_window, args=(self.session_message,),
                         daemon=True).start()
        # The recorder is to see a lock also where other programs take every processor, and it needs
        # next to nothing itself. It can have been started below normal priority, and what it starts
        # would then run below it as well.
        function("kernel32", "SetPriorityClass", c_int, c_void_p, c_uint32)(
            function("kernel32", "GetCurrentProcess", c_void_p)(), NORMAL)
        in_turns(lambda: [encoder for encoder, _name in self.video.encoders])

    def claim(self):
        """Be the one recorder of this ring, and stop when `request_stop` asks for it."""
        running, stop = names(self.cfg["root"])
        create = function("kernel32", "CreateMutexW", c_void_p, c_void_p, c_int, c_wchar_p)
        self.mutex = create(None, 1, running)       # held until the process ends
        if last_error() == 183:                     # ERROR_ALREADY_EXISTS
            raise recorder.AlreadyRunning()
        # An event that stays set until it is reset by hand, and starts unset.
        event = function("kernel32", "CreateEventW", c_void_p, c_void_p, c_int, c_int,
                         c_wchar_p)(None, 1, 0, stop)
        wait = function("kernel32", "WaitForSingleObject", c_uint32, c_void_p, c_uint32)

        def watch():
            wait(event, 0xFFFFFFFF)                 # for as long as it takes
            self.stop()
        threading.Thread(target=watch, daemon=True).start()

    @classmethod
    def leaves_out(cls, cfg):
        """"plain": every picture passes the judge of the screen feeder (`main`), and the one that
        stands in the place of those that it holds back is a plain gray one."""
        return "plain"

    @classmethod
    def every_screen(cls, cfg):
        there = monitors()
        if not there:
            raise OSError("Windows names no screen that could be recorded")
        return there

    @staticmethod
    def stop():
        """End the recorder the way the supervisor ends on a signal: it stops its writers,
        which closes their files, and then calls `close`."""
        signal.raise_signal(signal.SIGTERM)

    def session_message(self, message, ending):
        """The hidden window's answer to one message."""
        if message == 0x11:         # WM_QUERYENDSESSION: may the session end?
            return 1
        if message == 0x16:         # WM_ENDSESSION: it ends, if `ending`
            if ending:
                self.stop()
                self.closed.wait(4.5)       # Windows gives a program five seconds
            return 0
        return None

    def close(self):
        self.closed.set()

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

    def ready(self):
        self.hears = microphone_allowed()
        self.error = "" if self.hears else (
            "Windows does not let desktop apps use the microphone (Settings, Privacy & "
            "security, Microphone). Your own voice is not recorded.")
        self.there = monitors()
        self.screens = screens.recorded(self.there, screens.chosen(self.cfg))
        # A moment that lies further ahead than the wait is long is one from before the clock was set
        # back.
        if self.refused and (self.screens != self.refused
                             or not 0 < self.again_at - time.time() <= AGAIN_SECONDS):
            self.tried, self.refused = ([], ""), []
        if len(self.screens) > 1 and self.screens != self.tried[0]:
            self.together = "ddagrab"
        if self.refused:
            self.screens, self.error = self.screens[:1], self.error or ALONE
        if not self.screens:
            return "no_session"
        self.asking = another_desktop()
        if self.asking:
            self.asked, self.error = True, ASKED
        if self.video.feeder and self.others():
            # A screen has come or gone, or the person has chosen anew. The next feeder begins in
            # this pass.
            self.video.stop("other screens are to be recorded")
        return "recording"

    def others(self) -> bool:
        """Whether other screens are to be recorded than the running feeder was started for. One
        that reads the main screen alone sees another shape of it by itself."""
        now, given = self.screens, self.given
        return now != given if len(now) > 1 or len(given) > 1 else now[0].name != given[0].name

    def size(self) -> tuple[int, int]:
        """The width and the height of the picture that is recorded."""
        return screens.arrange(self.screens, MOST).size if len(self.screens) > 1 else \
            self.screens[0].size

    def screen(self):
        width, height = self.size()
        return f"{width}x{height}"

    def way(self) -> str:
        """How the screens are read that are recorded now."""
        return self.together if len(self.screens) > 1 else self.grabber

    def video_arguments(self):
        """The name of the encoder, and the arguments of the video writer from its input to
        its encoder."""
        size = self.size()
        if not self.encoder or size != self.tested and not self.gave_up:
            # Once for each size: the encoder that the settings name, or else the first one that
            # passes its test.
            named = self.cfg.get("video_encoder")
            self.encoder, self.tested = named if named in ENCODERS else next(
                name for name in ENCODERS if name == "libx264" or self.encodes(name)), size
        return self.encoder, [*shared.COLORS, "-f", "matroska", "-i", "-",
                              *self.encoder_arguments(self.encoder)]

    def encoder_arguments(self, name, gop=None):
        """What the writer's ffmpeg is told behind its input, for a key frame every `gop` seconds,
        by default as many as the settings say.

        Every picture is kept as it comes, with the time that the feeder gives it: they come when
        the screen changes, not at a fixed rate. The encoder has to count in milliseconds for that.
        By itself it counts in ticks of the rate, and would move each picture to the nearest one."""
        values = {"crf": self.cfg["video_crf"], "preset": self.cfg["video_preset"],
                  "finest": shared.finest(self.cfg["video_crf"]),
                  "gop": gop or self.cfg["gop_seconds"]}
        return ["-fps_mode", "passthrough", "-enc_time_base", "1:1000",
                *(word.format(**values) for word in ENCODERS[name] + QUALITY)]

    def encodes(self, name) -> bool:
        """Whether this computer can use the encoder for a picture of the size that is recorded.
        ffmpeg lists an encoder whether or not the computer has the chip for it, and a chip has a
        size beyond which it does nothing, so a short test encode has to say.

        The encoder is asked for a second key frame half a second in and has to mark it: the server
        reads the words on a screen from key frames alone. The status of ffmpeg would not tell. It
        is 0 where this encoder lacks the option for that and another encoder of the build has it.
        """
        width, height = (side & ~1 for side in self.size())
        shape = f"{width}x{height}" if width else "1280x720"        # before a screen is known
        command = [self.cfg["ffmpeg"], "-hide_banner", "-loglevel", "error", "-nostdin",
                   "-f", "lavfi", "-i", f"testsrc2=size={shape}:rate=15", "-frames:v", "15",
                   "-pix_fmt", "nv12", *self.encoder_arguments(name, 0.5), "-f", "framecrc", "-"]
        try:
            done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, timeout=30, **shared.HIDDEN)
        except (OSError, subprocess.SubprocessError):
            return False
        # framecrc writes a line for each picture, with its flags (`F=`) unless it is a key frame.
        pictures = [line for line in done.stdout.splitlines() if not line.startswith(b"#")]
        return done.returncode == 0 and sum(b"F=" not in line for line in pictures) >= 2

    def feeder_command(self, writer="video"):
        python = self.cfg["python"]
        if writer == "audio":
            return recorder.helper("windows", "sound", python=python)
        # The first feeder of a run that reads the main screen alone is told that it is the first,
        # and gives up at once where its grabbing program cannot begin (`feeder_exit`). Every later
        # one is patient. The same holds for the first one that reads several screens in one way.
        self.given, self.asked = self.screens, self.asking
        front, ffmpeg = os.path.join(self.cfg["state_dir"], "front"), self.cfg["ffmpeg"]
        if len(self.screens) > 1:
            trying = self.screens, self.way()
            first, self.tried = ("first",) if trying != self.tried else (), trying
            return recorder.helper("windows", "screens", front, ffmpeg, self.cfg["fps"], self.way(),
                                   *(one.word() for one in self.screens), *first, python=python)
        first, self.fed = () if self.fed else ("first",), True
        [one] = self.screens
        return recorder.helper("windows", "screen", front, ffmpeg, *one.size, one.turn,
                               self.cfg["fps"], self.grabber, *first, python=python)

    def set_environment(self, env):
        self.users.give(env)
        env[shared.PAUSE_FLAG] = str(self.pause)

    def sound_users(self):
        """As the feeder of the sound has seen them (`calls_windows`)."""
        return self.users.read()

    def feeder_exit(self, code, writer="video"):
        """A writer ended by itself, and its feeder with `code`. Either ends so at a lock and at a
        pause (`shared.Ending`). The rest is about the video writer.

        A feeder whose grabbing program could not begin makes the next one read the screen the other
        way, and so do two in a row that got no picture (`TWICE_SECONDS`). Those two do not where no
        program could begin in the other way (`barred`). Of the main screen alone, only the first
        feeder of a run ends in the first of these ways. Several screens are read the other way too,
        and where that fails the main one goes on alone. A feeder of theirs also ends in that way
        later, once one of them has been out of reach for a while. A feeder during whose time
        another desktop was in front (`another_desktop`) counts for none of this, and the next one
        reads the same screens in the same way.

        An encoder of the graphics chip that failed within 20 seconds of its start three times in a
        row gives way to x264 for the rest of the run. One that hangs has failed, too, and is seen
        to have done so `HANGS_SECONDS` later.
        """
        shared.say_why(self.video if writer == "video" else self.audio, code)
        if writer != "video":
            return
        if code in (NO_PICTURE, CANNOT_GRAB) and self.asked:
            # It could not have a picture. What a first feeder was to find out, the next one is to.
            if code == CANNOT_GRAB and len(self.given) > 1:
                self.tried = self.tried[0], ""
            elif code == CANNOT_GRAB:
                self.fed = False
            return
        if code in (NO_PICTURE, CANNOT_GRAB):
            t = time.time()
            self.misses = self.misses + 1 if t - self.missed_at <= TWICE_SECONDS else 1
            self.missed_at = t
            if code == NO_PICTURE:
                self.error = "Windows gave no picture of the screen."
            # A program that could not begin will not begin the next time either. A screen
            # of which no picture came in time gets a second feeder before the way changes.
            if code == CANNOT_GRAB or self.misses >= 2:
                self.misses = 0
                if len(self.given) > 1 and self.tried[1] == "ddagrab":
                    self.together = "gdigrab"
                elif len(self.given) > 1:
                    # The main screen goes on alone, from the feeder on that starts next.
                    self.refused, self.again_at = self.given, time.time() + AGAIN_SECONDS
                    self.screens = self.given[:1]
                else:
                    other = "gdigrab" if self.grabber == "ddagrab" else "ddagrab"
                    if code == CANNOT_GRAB:
                        self.barred = self.grabber
                    if other != self.barred:
                        self.grabber = other
            return
        self.misses = 0
        # Of the video writer: its encoder's process, and when the supervisor started it.
        encoder, soon = self.video.proc, 20 + HANGS_SECONDS if code == NOT_TAKEN else 20
        failed = code == NOT_TAKEN or encoder is not None and encoder.poll() not in (None, 0)
        if (self.encoder == "libx264" or not failed
                or time.time() - self.video.started_at >= soon):
            self.failures = 0
            return
        self.failures += 1
        if self.failures >= 3:
            self.encoder, self.failures, self.gave_up = "libx264", 0, True

    def report(self, segments):
        # Of screens that cannot be read together `error` says what is recorded.
        told = {} if self.refused else screens.told(self.there, screens.chosen(self.cfg))
        if self.users.headset():
            told = dict(told, headset=True)
        allowed = {"microphone": "granted" if self.hears else "denied",
                   **({"screens": [1, len(self.there)]} if self.refused else {})}
        return dict(super().report(segments), grabber=self.way(), allowed=allowed, **told)


# The screen feeder.

SHAPE = "scale={}:{}:out_color_matrix=bt709:out_range=tv,format=nv12"
"""The filters that make the picture of a screen one of the film, of this width and height."""

RAW = {False: ("-threads", "1", "-fps_mode", "passthrough", "-f", "rawvideo", "-"),
       True: ("-threads", "1", "-fps_mode", "passthrough", "-frames:v", "1", "-f", "rawvideo",
              "-")}
"""How a grabbing program writes its pictures, by whether it is to write one alone.

One thread writes them. With several, which is what ffmpeg takes by itself, it gives a picture out
only when it gets the next one. `ddagrab` has a next one only when the screen changes again, so a
page that somebody opens and reads would not be in the film before they turn to something else."""


def grab_command(ffmpeg, width, height, turn, fps, grabber, once=False):
    """The ffmpeg command that writes pictures of the main screen as NV12, or one picture with
    `once`.

    Raw pictures carry no size, so every one is scaled to the size asked for, whatever the
    grabber hands over.
    """
    shape = f",{SHAPE.format(width & ~1, height & ~1)}"
    if grabber == "ddagrab":
        # Only pictures that differ from the one before; the feeder repeats them as needed.
        source = ["-f", "lavfi", "-i", f"ddagrab=framerate={fps}:dup_frames=0,hwdownload,"
                                       f"format=bgra{TURNS[turn]}{shape}"]
    else:
        # GDI, for a computer whose graphics driver has no Desktop Duplication, as in some
        # virtual machines. It grabs at a fixed rate, at most ten pictures a second.
        source = ["-f", "gdigrab", "-framerate", str(min(fps, 10)), "-offset_x", "0",
                  "-offset_y", "0", "-video_size", f"{width}x{height}", "-i", "desktop",
                  "-vf", shape[1:]]
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", *source, *RAW[once]]


class ToEncoder:
    """The pipe from the screen feeder to its encoder, which is not to wait for ever.

    When the driver of a graphics chip is started anew, as by its update, an encoder of the chip can
    hang: ffmpeg goes on running, takes no picture any more and writes nothing. The feeder waits in
    the middle of a picture then, and the recorder would see only after minutes that the file does
    not grow. So a thread looks every `LOOK_SECONDS` whether the same write is still waiting, and
    ends the feeder after `HANGS_SECONDS` of that. The recorder starts both programs anew. The time
    is counted in looks, because a computer that sleeps meanwhile has not waited.

    Nothing is counted until the encoder has taken the first picture: a program can be slow to
    start.
    """

    def __init__(self, out) -> None:
        self.out = out
        self.takes = False              # whether the encoder has taken a picture
        self.writes = self.waiting = 0  # how many there were, and the number of the one that waits
        self.seen = self.looks = 0      # the one that the last look saw waiting, and since how many
        self.closed = threading.Event()
        threading.Thread(target=self.watch, daemon=True).start()

    def write(self, data) -> None:
        self.writes += 1
        self.waiting = self.writes if self.takes else 0
        try:
            self.out.write(data)
        finally:
            self.waiting = 0

    def flush(self) -> None:
        self.out.flush()
        self.takes = True

    def hangs(self) -> bool:
        """One look."""
        self.looks = self.looks + 1 if self.waiting and self.waiting == self.seen else 0
        self.seen = self.waiting
        return self.looks * LOOK_SECONDS >= HANGS_SECONDS

    def watch(self) -> None:
        """The thread. It ends the whole process, because the write cannot be called back."""
        while not self.closed.wait(LOOK_SECONDS):
            if self.hangs():
                print("the encoder takes no pictures any more", file=sys.stderr, flush=True)
                if WINDOWS:
                    last_turn(*shared.GRABBING)
                os._exit(NOT_TAKEN)

    def close(self) -> None:
        self.closed.set()


def outputs() -> dict[str, tuple[int, int]]:
    """Where Desktop Duplication finds each screen, by what Windows calls its display device
    (`Monitor.name`): the number of its graphics adapter and its own number among the screens of
    that one. Both are counted as ffmpeg counts them. Raises OSError where there is no answer."""
    factory = c_void_p()
    code = dll("dxgi").CreateDXGIFactory1(byref(GUID(FACTORY)), byref(factory))
    if code:
        raise ctypes.WinError(code)
    found = {}
    try:
        # IDXGIFactory1::EnumAdapters, IDXGIAdapter::EnumOutputs and IDXGIOutput::GetDesc, each of
        # which is the seventh in its table.
        for adapter, card in _each(factory):
            for output, screen in _each(card):
                about = (ctypes.c_ubyte * 96)()         # DXGI_OUTPUT_DESC, with the name first
                call(screen, 7, byref(about), types=(c_void_p,))
                found[bytes(about[:64]).decode("utf-16-le").partition("\0")[0]] = adapter, output
    finally:
        release(factory)
    return found


FACTORY = "770aae78-f26f-4dba-a829-253c83d1b387"        # IDXGIFactory1


def _each(owner):
    """What a graphics adapter or the factory of them has, with its number, until it has no more."""
    for number in range(64):
        one = c_void_p()
        try:
            call(owner, 7, number, byref(one), types=(c_uint32, c_void_p))
        except OSError:
            return
        try:
            yield number, one
        finally:
            release(one)


def grab_output(ffmpeg, adapter, output, size, turn, fps):
    """The ffmpeg command that writes the pictures of one of several screens as NV12, through
    Desktop Duplication: those alone that differ from the one before. The source is a filter here,
    because only a filter can be given a graphics adapter."""
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
            "-init_hw_device", f"d3d11va=card:{adapter}", "-filter_hw_device", "card",
            "-filter_complex", grabbed(output, size, turn, fps), *RAW[False]]


def grab_outputs(ffmpeg, those, fps, pipes):
    """The same for several screens of the first graphics adapter, each into its own of `pipes`,
    which are names. `those` has for each what `grab_output` is told of it: its number, its size and
    its turn.

    Windows lets four programs of a login at a time read screens by Desktop Duplication, each as
    many as it likes. At a change of files the new feeder begins while the old one still reads. With
    a program for each of three screens it would find one place free, and the picture of the other
    two would stand still until the old programs have ended.

    Each screen has a graph of filters of its own. ffmpeg runs each in a thread since its release
    7.0 (`ONE_FOR_ALL`). A screen on which nothing changes must not hold up the others, and by
    itself it does so in two ways:

    - A graph that waits for a change holds its device of Direct3D. So none is named here, and
      each graph opens one of its own, which is always one of the first adapter.
    - ffmpeg lets no source run further ahead than a tenth of a second of the one that is furthest
      behind, by the times of the pictures. So those go on by a millionth of a second with each
      picture. Nothing reads them: a raw picture has no time, and the feeder gives it one."""
    command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
    for number, (output, size, turn) in enumerate(those):
        command += ["-filter_complex",
                    f"{grabbed(output, size, turn, fps)},settb=1/1000000,setpts=N[s{number}]"]
    for number, pipe in enumerate(pipes):
        command += ["-map", f"[s{number}]", "-enc_time_base", "1:1000000", *RAW[False][:-1], pipe]
    return command


ONE_FOR_ALL = 59, 0
"""The version of libavutil in ffmpeg 7.0 (`grab_outputs`)."""


def grabbed(output, size, turn, fps):
    """The filters that hand over the pictures of a screen: those alone that differ from the one
    before."""
    return (f"ddagrab=output_idx={output}:framerate={fps}:dup_frames=0,"
            f"hwdownload,format=bgra{TURNS[turn]},{SHAPE.format(*size)}")


def pipe():
    """A pipe into which another program can write as into a file: its name, and a function that
    waits until one has opened it and returns the end to read from.

    Its name is one that nobody can guess, it takes one writer, and Windows lets none but this
    person's programs and an administrator's write into it."""
    name = rf"\\.\pipe\jobos-{os.getpid()}-{uuid.uuid4().hex}"
    create = function("kernel32", "CreateNamedPipeW", c_void_p, c_wchar_p, *[c_uint32] * 6,
                      c_void_p)
    # PIPE_ACCESS_INBOUND and FILE_FLAG_FIRST_PIPE_INSTANCE; PIPE_REJECT_REMOTE_CLIENTS; one
    # instance, with room for some rows of a picture.
    held = create(name, 0x00080001, 0x00000008, 1, 0, 1 << 20, 0, None)
    if held in (None, c_void_p(-1).value):
        raise ctypes.WinError(last_error())

    def opened():
        import msvcrt
        # Its answer tells nothing: it is an error also where the program was there before.
        function("kernel32", "ConnectNamedPipe", c_int, c_void_p, c_void_p)(held, None)
        return os.fdopen(msvcrt.open_osfhandle(held, os.O_RDONLY), "rb", buffering=0)
    return name, opened


def grab_desktop(ffmpeg, there, fps, once=False):
    """The ffmpeg command that writes the screens `there` through GDI as one NV12 picture, or once
    with `once`. Each lies in it where `screens.arrange` puts it, and the rest is black.

    The program reads the part of the desktop in which all of them are. That can begin left of the
    main screen or above it, which is below zero.
    """
    left, top = (min(one.box[side] for one in there) for side in (0, 1))
    right, bottom = (max(one.box[side] + one.box[side + 2] for one in there) for side in (0, 1))
    places = screens.arrange(there, MOST).places
    parts = range(len(there))
    graph = ";".join((
        f"split={len(there)}" + "".join(f"[s{part}]" for part in parts),
        *(f"[s{part}]crop={one.box[2]}:{one.box[3]}:{one.box[0] - left}:{one.box[1] - top},"
          f"{SHAPE.format(*place[2:])}[p{part}]"
          for part, one, place in zip(parts, there, places)),
        "".join(f"[p{part}]" for part in parts) + f"xstack=inputs={len(there)}:fill=black:layout="
        + "|".join(f"{x}_{y}" for x, y, _, _ in places)))
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
            "-f", "gdigrab", "-framerate", str(min(fps, 10)), "-offset_x", str(left),
            "-offset_y", str(top), "-video_size", f"{right - left}x{bottom - top}",
            "-i", "desktop", "-vf", graph, *RAW[once]]


# The sound feeder.

class GUID(ctypes.Structure):
    _fields_ = [("d1", c_uint32), ("d2", c_ushort), ("d3", c_ushort),
                ("d4", ctypes.c_ubyte * 8)]

    def __init__(self, text):
        super().__init__()
        ctypes.memmove(byref(self), uuid.UUID(text).bytes_le, 16)


class PropertyKey(ctypes.Structure):
    _fields_ = [("kind", GUID), ("number", c_uint32)]


class PropVariant(ctypes.Structure):
    """PROPVARIANT, of which only the kinds are read here that point at something."""

    _fields_ = [("kind", c_ushort), ("reserved", c_ushort * 3), ("at", c_void_p),
                ("rest", c_void_p)]


class WaveFormat(ctypes.Structure):
    """WAVEFORMATEX, which has no gaps between its fields."""

    _pack_ = 1
    _layout_ = "ms"
    _fields_ = [("tag", c_ushort), ("channels", c_ushort), ("rate", c_uint32),
                ("bytes", c_uint32), ("align", c_ushort), ("bits", c_ushort),
                ("extra", c_ushort)]


ENUMERATOR = "bcde0395-e52f-467c-8e3d-c4579291692e", "a95664d2-9614-4f35-a746-de8db63617e6"
"""The class MMDeviceEnumerator and its interface IMMDeviceEnumerator."""
AUDIO_CLIENT = "1cb9ad4c-dbfa-4c32-b178-c2f568a703b2"       # IAudioClient
CAPTURE_CLIENT = "c8adbd64-e71e-48a0-a4de-185c395cd317"     # IAudioCaptureClient
RENDER, RECORD = 0, 1                   # EDataFlow: eRender, eCapture
CONSOLE, COMMUNICATIONS = 0, 2          # ERole: eConsole, eCommunications

FOLLOW_SECONDS = 0.5
"""How often the sound feeder asks for the default devices. What another one plays or hears is lost
until then."""

REFUSED_FOR = 4
"""At which question after its refusal a device is opened again, so every two seconds."""

BUFFER_SECONDS = 5
"""For how long Windows is asked to keep the sound of a device until the feeder reads it. Where all
processors are at work, a program can wait for a turn for seconds, and so it can while another
device is opened. What is lost when Windows keeps less is silence, and the rest is in its place."""

QUIET_SECONDS = 0.1
"""A shorter silence of a device is not looked at. The stream is as far behind the clock."""

clock = time.perf_counter
"""The clock by which Windows says when it heard a packet: its performance counter."""

FOUND_BY = "a45c254e-df1c-4efd-8020-67d146a850e0", 24       # PKEY_Device_EnumeratorName
CONTAINER = "8c7ed206-3f8a-4827-b3ab-ae9e1faefc6c", 2       # PKEY_Device_ContainerId
NO_CONTAINER = bytes(16)
THE_COMPUTER = "00000000-0000-0000-ffff-ffffffffffff"       # the container of its own parts
VT_LPWSTR, VT_CLSID = 31, 72


def call(obj, index, *args, types=()):
    """Call the method at `index` of a COM object's table. A failure raises OSError."""
    table = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
    return ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, *types)(table[index])(obj, *args)


def release(obj):
    """Give up a COM object: IUnknown::Release."""
    if obj:
        table = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
        ctypes.WINFUNCTYPE(ctypes.c_ulong, c_void_p)(table[2])(obj)


class Side(shared.Samples):
    """One side of the sound: the default device of one direction, read in shared mode as
    48 kHz mono. For what the computer plays, that is the loopback of the default output.

    `follow` opens the device anew when the default has changed or the device has gone, so a
    side keeps up with a headset that is plugged in or taken away.
    """

    dated = True

    def __init__(self, enumerator, flow, role):
        super().__init__()
        self.enumerator, self.flow, self.role = enumerator, flow, role
        # The open device, its audio client and its capture client, in this order; and the
        # device's id.
        self.held, self.id = [], ""
        # The device that could not be opened last, the questions since then, and what was said.
        self.refused, self.since, self.said = "", 0, ""
        self.until = clock()        # the moment until which this side is read

    def default(self):
        """The default device of this side, and its id."""
        device, name = c_void_p(), c_void_p()
        # IMMDeviceEnumerator::GetDefaultAudioEndpoint, then IMMDevice::GetId.
        call(self.enumerator, 4, self.flow, self.role, byref(device),
             types=(c_int, c_int, POINTER(c_void_p)))
        call(device, 5, byref(name), types=(POINTER(c_void_p),))
        try:
            return device, ctypes.wstring_at(name.value)
        finally:
            dll("ole32").CoTaskMemFree(name)

    def follow(self, but=""):
        """Open the default device if it is not the open one. Returns its id, "" where there is
        none. The device with the id `but` is read by another side, and this one has none then."""
        try:
            device, name = self.default()
        except OSError:
            self.leave()        # there is no such device now
            return ""
        self.since += 1
        rests = name == self.refused and self.since < REFUSED_FOR
        closed = name == but or self.keeps_closed(device, name)
        if name == self.id or closed or rests:
            release(device)
            if closed:
                self.leave()
            return name
        self.leave()
        self.held = [device]
        try:
            client, capture = c_void_p(), c_void_p()
            # IMMDevice::Activate, with CLSCTX_ALL.
            call(device, 3, byref(GUID(AUDIO_CLIENT)), 23, None, byref(client),
                 types=(POINTER(GUID), c_uint32, c_void_p, POINTER(c_void_p)))
            self.held.append(client)
            # IAudioClient::Initialize in shared mode, with the buffer in units of 100 ns. 16-bit
            # mono at RATE is asked for, and the flags AUTOCONVERTPCM and SRC_DEFAULT_QUALITY make
            # Windows convert to it; LOOPBACK reads what an output device plays.
            layout = WaveFormat(1, 1, RATE, RATE * 2, 2, 16, 0)
            flags = 0x80000000 | 0x08000000 | (0x00020000 if self.flow == RENDER else 0)
            call(client, 3, 0, flags, c_int64(BUFFER_SECONDS * 10_000_000), c_int64(0),
                 byref(layout), None,
                 types=(c_int, c_uint32, c_int64, c_int64, POINTER(WaveFormat), c_void_p))
            # IAudioClient::GetService, then IAudioClient::Start.
            call(client, 14, byref(GUID(CAPTURE_CLIENT)), byref(capture),
                 types=(POINTER(GUID), POINTER(c_void_p)))
            self.held.append(capture)
            call(client, 10)
            self.id, self.refused, self.said = name, "", ""
        except OSError as error:
            self.close()
            before, self.said = self.said, f"sound device {name}: {error}"
            if self.said != before:
                print(self.said, file=sys.stderr, flush=True)
            self.refused, self.since = name, 0
        return name

    def keeps_closed(self, device, name):
        """Whether the default device is not to be open now."""
        return False

    def read(self):
        """Take what the device has delivered. Where that does not go on from what was read before,
        the silence between them stands in front of it: an output that plays nothing delivers
        nothing, a device can have been opened just now, and what Windows had no room for is lost.
        So each sound is in its place also when nobody has read for seconds."""
        now, capture = clock(), self.held[-1] if self.held else None
        try:
            while capture:
                # The moment is taken again for each packet. The loop can have no turn in the middle
                # of this, and what the device hears meanwhile is read here too.
                now, waiting = clock(), c_uint32()
                # IAudioCaptureClient::GetNextPacketSize, GetBuffer and ReleaseBuffer.
                call(capture, 5, byref(waiting), types=(POINTER(c_uint32),))
                if not waiting.value:
                    break
                # The last one is when the packet's first sample was heard, in units of 100 ns.
                data, frames, flags, heard = c_void_p(), c_uint32(), c_uint32(), c_uint64()
                call(capture, 3, byref(data), byref(frames), byref(flags), None, byref(heard),
                     types=(POINTER(c_void_p), POINTER(c_uint32), POINTER(c_uint32), c_void_p,
                            POINTER(c_uint64)))
                # The flag AUDCLNT_BUFFERFLAGS_TIMESTAMP_ERROR says that this moment is not sure. It
                # can be 0 then, so such a packet follows on the one before it.
                began = self.until if flags.value & 4 else min(heard.value / 10_000_000, now)
                if began - self.until > QUIET_SECONDS:
                    quiet = round((began - self.until) * RATE)
                    self.samples.frombytes(bytes(2 * quiet))
                size = frames.value * 2
                # The flag AUDCLNT_BUFFERFLAGS_SILENT says that the packet's bytes mean nothing.
                self.samples.frombytes(
                    bytes(size) if flags.value & 2 else ctypes.string_at(data, size))
                call(capture, 4, frames, types=(c_uint32,))
                self.until = began + frames.value / RATE
        except OSError:
            self.close()        # the device has gone; `follow` finds the next one
        self.until = now

    def leave(self):
        """Close the device, and keep what it has delivered until now."""
        self.read()
        self.close()

    def close(self):
        for obj in reversed(self.held):
            release(obj)
        self.held, self.id = [], ""


class Microphone(Side):
    """The near side of the sound: the default microphone for calls. One that comes over Bluetooth
    is open only while another program listens (`calls.Headset`), and this side is silent
    otherwise. `asked` is whether somebody looks which programs do (`tell_users`).

    Of the microphones this one is recorded alone. Two in one room would both hear the person, each
    at a moment of its own."""

    def __init__(self, enumerator, asked):
        super().__init__(enumerator, RECORD, COMMUNICATIONS)
        # The programs that listen by the last look, and when that was. The thread that looks sets
        # them. Before its first look nobody is known to listen.
        self.others = (set() if asked else None), running()
        self.headset, self.wireless = calls.Headset(), ("", False)
        self.for_calls = False      # whether the present one is open for calls alone

    def follow(self):
        name = super().follow()
        self.for_calls = bool(name) and self.for_calls
        return name

    def keeps_closed(self, device, name):
        if name != self.wireless[0]:
            self.wireless = name, over_bluetooth(device)
        (others, at), now = self.others, running()
        if now - at >= calls.FRESH_SECONDS:
            others = None       # nobody can tell who listens
        self.for_calls = self.wireless[1] and others is not None
        return self.wireless[1] and not self.headset.open(others, now)


def over_bluetooth(device) -> bool:
    """Whether a sound device comes over Bluetooth. What found the device is then BTHENUM, BTHHFENUM
    or another name with this beginning.

    On a laptop whose own sound chip speaks with the headphones, as with Intel's Smart Sound, the
    driver of that chip has found their microphone. It is in one container with them then."""
    found_by = property_of(device, FOUND_BY)
    return (isinstance(found_by, str) and found_by.upper().startswith("BTH")
            or property_of(device, CONTAINER) in bluetooth_containers())


def property_of(device, key):
    """A property of a sound device: a text, or a GUID as its 16 bytes. None where Windows does not
    say it."""
    store, found = c_void_p(), PropVariant()
    try:
        # IMMDevice::OpenPropertyStore, to read, then IPropertyStore::GetValue.
        call(device, 4, 0, byref(store), types=(c_uint32, POINTER(c_void_p)))
        call(store, 5, byref(PropertyKey(GUID(key[0]), key[1])), byref(found),
             types=(POINTER(PropertyKey), POINTER(PropVariant)))
        if found.kind == VT_LPWSTR:
            return ctypes.wstring_at(found.at)
        return ctypes.string_at(found.at, 16) if found.kind == VT_CLSID else None
    except OSError:
        return None
    finally:
        dll("ole32").PropVariantClear(byref(found))
        release(store)


def bluetooth_containers() -> set[bytes]:
    """The containers of the Bluetooth devices that this computer knows. By its container Windows
    keeps together what is one device for a person."""
    manager, found = dll("cfgmgr32"), set()
    key = PropertyKey(GUID(CONTAINER[0]), CONTAINER[1])
    for bus in ("BTHENUM", "BTHLE"):
        size = c_uint32()
        # 1 is CM_GETIDLIST_FILTER_ENUMERATOR here, and CM_LOCATE_DEVNODE_PHANTOM below.
        if manager.CM_Get_Device_ID_List_SizeW(byref(size), bus, 1):
            continue        # it has never found a device
        names = ctypes.create_unicode_buffer(size.value)
        if manager.CM_Get_Device_ID_ListW(bus, names, size, 1):
            continue
        for name in filter(None, names[:].split("\0")):
            node, kind, size = c_uint32(), c_uint32(), c_uint32(16)
            container = ctypes.create_string_buffer(16)
            if not (manager.CM_Locate_DevNodeW(byref(node), name, 1)
                    or manager.CM_Get_DevNode_PropertyW(node, byref(key), byref(kind), container,
                                                        byref(size), 0)):
                found.add(container.raw)
    return found - {NO_CONTAINER, bytes(GUID(THE_COMPUTER))}


class Outputs:
    """The far side of the sound: what the default output plays and, where Windows has another
    device as the default for calls, what that one plays, mixed into one.

    A person can choose a headset for calls alone, and a program for calls that goes by the choice
    plays the others there. The default output is silent then."""

    dated = True

    def __init__(self, enumerator):
        self.plays = Side(enumerator, RENDER, CONSOLE)
        self.calls = Side(enumerator, RENDER, COMMUNICATIONS)

    def follow(self):
        self.calls.follow(but=self.plays.follow())

    def read(self):
        self.plays.read()
        self.calls.read()

    def take(self, count, more=0):
        return mixed(self.plays.take(count, more), self.calls.take(count, more))


def mixed(one, other):
    """The samples of two devices that begin at the same moment as one stretch, as long as the
    longer of them. As a rule one of the two is silent, and that costs no sum."""
    if len(one) < len(other):
        one, other = other, one
    if any(other):
        sums = list(map(operator.add, one, other))
        if max(sums) > 32767 or min(sums) < -32768:
            sums = [max(-32768, min(32767, value)) for value in sums]
        one[:len(sums)] = array.array("h", sums)
    return one


def device_enumerator():
    """The object of Windows that finds the sound devices. The calling thread has begun COM."""
    enumerator = c_void_p()
    # 1 is CLSCTX_INPROC_SERVER.
    code = dll("ole32").CoCreateInstance(byref(GUID(ENUMERATOR[0])), None, 1,
                                         byref(GUID(ENUMERATOR[1])), byref(enumerator))
    if code:
        raise ctypes.WinError(code)
    return enumerator


def feed_sound(out) -> int:
    """Write both sides of the sound to `out` until the reader is gone, the computer has slept, the
    screen is locked or recording is paused (`shared.Ending`), and tell the recorder meanwhile who
    else uses the sound (`tell_users`). Returns the exit code."""
    ending = shared.Ending(lambda: session_state()[1])
    if ending.look():
        return ending.code
    dll("ole32").CoInitializeEx(None, 0)        # COINIT_MULTITHREADED
    enumerator = device_enumerator()
    users, over = calls.Handed.of_feeder(os.environ), threading.Event()
    near = Microphone(enumerator, asked=bool(users))
    threading.Thread(target=ending.watch, args=(over,), daemon=True).start()
    if users:
        # A look that goes on at the end of the feeder ends with its process.
        threading.Thread(target=tell_users, args=(users, over, near), daemon=True).start()
    try:
        shared.interleave([Outputs(enumerator), near], out, follow_every=FOLLOW_SECONDS,
                          running=running, ended=lambda: ending.code)
    finally:
        over.set()
    return ending.code


def tell_users(users, over, near) -> None:
    """Tell the recorder and the microphone `near` who else uses the sound, by one look after the
    other until the event `over` is set. The next look begins `calls.LOOK_SECONDS` after the end of
    the last one.

    This has a thread of its own beside the loop that reads the devices. Windows can take a while
    for its answer, and writing it down waits for the disk and for whoever has the file open
    (`files.write_atomic`). The loop would lose the sound of that time.

    A look that fails ends nothing, and the log has its reason once. What the recorder has gets old
    then, and it takes the present for unknown (`calls.FRESH_SECONDS`)."""
    from jobos.client.recorder import calls_windows     # which uses this module itself

    ole, enumerator, said = dll("ole32"), None, ""
    ole.CoInitializeEx(None, 0)         # COINIT_MULTITHREADED, which counts for one thread
    try:
        while True:
            try:
                enumerator = enumerator or device_enumerator()
                listening, playing = calls_windows.users(enumerator)
                near.others = listening, running()
                users.write(listening, playing, near.for_calls)
            except Exception as error:
                before, said = said, f"{type(error).__name__}: {error}"
                if said != before:
                    print("who uses the sound is not known:", said, file=sys.stderr, flush=True)
            if over.wait(calls.LOOK_SECONDS):
                return
    finally:
        release(enumerator)
        ole.CoUninitialize()


def running() -> float:
    """Seconds in which the computer has run. They stand still while it sleeps or hibernates, which
    those of `time.perf_counter` and `time.monotonic` do not on Windows (`shared.Rounds`)."""
    ticks = c_uint64()
    function("kernel32", "QueryUnbiasedInterruptTime", c_int, POINTER(c_uint64))(byref(ticks))
    return ticks.value / 1e7        # it counts in steps of 100 nanoseconds


USAGE = """\
usage: python -m jobos.client.recorder.windows screen FRONT FFMPEG WIDTH HEIGHT TURN FPS GRABBER \
[first]
       python -m jobos.client.recorder.windows screens FRONT FFMPEG FPS GRABBER SCREEN SCREEN... \
[first]
       python -m jobos.client.recorder.windows sound"""


class Asked(NamedTuple):
    """What a screen feeder is to do."""

    front: str              # the directory with the list of what is left out
    ffmpeg: str
    there: list[Monitor]    # what is recorded, the main screen first
    fps: int
    grabber: str
    first: bool


def _asked(argv: list[str]) -> Asked | None:
    """What a feeder is asked for with these words, None where they ask for no picture."""
    first = argv[-1:] == ["first"]      # the first screen feeder of a run
    words = argv[:-1] if first else argv
    if words[:1] == ["screen"] and len(words) == 8 and all(map(str.isdecimal, words[3:7])):
        width, height, turn, fps = map(int, words[3:7])
        return Asked(*words[1:3], [Monitor("", (0, 0, width, height), True, turn)], fps, words[7],
                     first)
    if words[:1] == ["screens"] and len(words) >= 7 and words[3].isdecimal():
        found = [re.fullmatch(r"(-?\d+),(-?\d+),(\d+),(\d+),([0-3])", word) for word in words[5:]]
        if all(found):
            there = [tuple(map(int, one.groups())) for one in found]
            return Asked(*words[1:3], [Monitor("", one[:4], not number, one[4])
                                       for number, one in enumerate(there)],
                         int(words[3]), words[4], first)
    return None


def _one_screen(asked: Asked) -> tuple:
    """For the main screen alone: the program that grabs it, the one that takes one picture of it
    where the first is silent before a still screen, and whether it still has the same shape."""
    shape = *asked.there[0].size, asked.there[0].turn

    def command(grabber, **more):
        return grab_command(asked.ffmpeg, *shape, asked.fps, grabber, **more)
    return (command(asked.grabber),
            command("gdigrab", once=True) if asked.grabber == "ddagrab" else None,
            lambda: display_mode() == shape)


def _several(asked: Asked) -> tuple:
    """The same for several screens. Raises OSError where Desktop Duplication has not all of
    them."""
    def places(there: Sequence[Monitor]) -> list:
        return [(one.box, one.turn) for one in there]

    def same_screens() -> bool:
        return places(monitors()) == places(asked.there)
    if asked.grabber != "ddagrab":
        return grab_desktop(asked.ffmpeg, asked.there, asked.fps), None, same_screens
    names, found = {one.box: one.name for one in monitors()}, outputs()
    whole, by_adapter = screens.arrange(asked.there, MOST), {}
    for one, place in zip(asked.there, whole.places):
        at = found.get(names.get(one.box))
        if at is None:
            raise OSError("Desktop Duplication does not have every screen")
        by_adapter.setdefault(at[0], []).append(((at[1], place[2:], one.turn), place))
    parts, together = [], (shared.library(asked.ffmpeg) or ONE_FOR_ALL) >= ONE_FOR_ALL
    for adapter, those in by_adapter.items():
        if adapter == 0 and len(those) > 1 and together:
            one_for_all = shared.OneForSeveral(
                functools.partial(grab_outputs, asked.ffmpeg, [one for one, _ in those], asked.fps),
                [width * height * 3 // 2 for _, (_, _, width, height) in those], pipe)
            parts += [Part(functools.partial(one_for_all.grabber, number), place)
                      for number, (_, place) in enumerate(those)]
        else:
            parts += [Part(grab_output(asked.ffmpeg, adapter, *one, asked.fps), place)
                      for one, place in those]
    still = grab_desktop(asked.ffmpeg, asked.there, asked.fps, once=True)
    return lambda: Together(parts, whole.size, still, 1 / asked.fps), None, same_screens


def main(argv=None) -> int:
    """Run one feeder, as `Capture.feeder_command` asks for it."""
    argv = sys.argv[1:] if argv is None else list(argv)
    asked = _asked(argv)
    if not asked and argv != ["sound"]:
        print(USAGE, file=sys.stderr)
        return 2
    # The supervisor ends a feeder without a warning. The grabbing program must end with it.
    own_job()
    out = sys.stdout.buffer
    try:
        if not asked:
            return feed_sound(out)
        from jobos.client.recorder import front, front_windows

        _, ffmpeg, there, fps, grabber, first = asked
        width, height = screens.arrange(there, MOST).size
        try:
            command, still, same_screen = (_one_screen if len(there) == 1 else _several)(asked)
        except OSError as error:
            print("the screens are out of reach:", error, file=sys.stderr, flush=True)
            return CANNOT_GRAB
        # Before Python 3.13 `time.monotonic` counts in steps of 16 milliseconds here.
        pipe = ToEncoder(out)
        out = shared.Dated(pipe, width, height, b"NV12", fps, time.perf_counter)
        judge = front.Judge(front_windows.look, [one.box for one in there], Path(asked.front),
                            gone_seconds=front_windows.GONE_SECONDS, idle=front_windows.idle)
        turns = in_turns(lambda: shared.GRABBING)
        try:
            return feed_screen(command, width * height * 3 // 2, out, still, same_screen,
                               strict=first, judge=judge, plain=front.plain(width, height),
                               running=running, until=shared.film_ends(os.environ),
                               ended=shared.Ending(lambda: session_state()[1]).look)
        finally:
            turns.set()
            judge.close()
            pipe.close()
    except KeyboardInterrupt:
        # Ctrl-C in the terminal that started the recorder, where it reaches a feeder: the
        # supervisor ends the feeder in that same moment anyway. Ending here closes the
        # output, on which the encoder closes its file. Ctrl-Break needs no such care: no
        # handler of Python's takes it, so Windows ends the process at once without a word.
        return 0


if __name__ == "__main__":
    # No shutdown of the interpreter: a thread may still be reading a grabber's pipe.
    code = main()
    sys.stderr.flush()
    os._exit(code)
