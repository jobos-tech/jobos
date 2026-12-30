"""Capture on Windows: the screen through ffmpeg, both sides of the sound through WASAPI.

The supervisor loads this module in the recorder, which is an ordinary process of the person
who is logged in. `Capture` decides when recording is allowed and gives each writer its feeder,
which is this module run as a program:

    python -m jobos.client.recorder.windows screen FRONT FFMPEG WIDTH HEIGHT TURN FPS GRABBER
    python -m jobos.client.recorder.windows sound

The screen feeder writes NV12 pictures to its standard output, each with its time (`shared.Dated`),
the sound feeder 16-bit stereo samples at 48 kHz. While a window of an application can be seen that
the person has left out of the recording, a plain picture takes the place of each one that the
screen feeder reads. The directory FRONT has the list of those applications
(`jobos.client.recorder.front`). The sound feeder also looks every two seconds which programs use
the sound, by which the recorder knows the end of a call (`jobos.client.recorder.calls_windows`).

ffmpeg's `ddagrab` reads the screen through Desktop Duplication, which hands over a picture only
when the screen has changed. The screen feeder writes the last picture again meanwhile, so a
file keeps growing and gets its keyframes although the screen is not grabbed at a fixed rate. A
screen that is still from the start gives `ddagrab` no first picture at all; that one comes from
GDI. A computer without a graphics chip, as many virtual machines are, has no Desktop
Duplication: there `ddagrab` ends as soon as it is started. The first screen feeder of a run
then ends at once with `CANNOT_GRAB`, and the next one reads the screen through GDI. Only the
first feeder gives up at once. Where Desktop Duplication works, `ddagrab` ends in the same
way while another desktop is in front, such as a prompt for an administrator's approval, and
a later feeder starts it again until the screen is back. Every start of the recorder tries
Desktop Duplication first. ffmpeg has no input for what the computer plays, so the sound
feeder reads both sides from WASAPI itself.

One recorder runs per ring. It holds a mutex for as long as it lives and stops when a process
of the same login session sets an event, which is what `request_stop` does. `names` makes
the names of both from the ring's directory.

The system's libraries, COM and the registry are reached through the standard library alone.
They are loaded inside the functions that use them, so the module imports on every system.
"""

from __future__ import annotations

import ctypes
import functools
import hashlib
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from ctypes import POINTER, byref, c_int, c_int64, c_uint32, c_ushort, c_void_p, c_wchar_p
from pathlib import Path

from jobos.client import recorder
from jobos.client.recorder import calls, shared
from jobos.client.recorder.shared import CANNOT_GRAB, NO_PICTURE, QUALITY, RATE, feed_screen

WINDOWS = sys.platform == "win32"

RUNNING = "Local\\JobOS-recorder"
STOP = "Local\\JobOS-recorder-stop"
"""How the names begin by which the processes of one login session find the recorder of a
ring: a mutex that exists while the recorder runs, and an event that asks it to stop. `names`
completes them for one ring.

`Local\\` is the namespace of the session. Making and opening a name there needs no privilege,
and each session has names of its own, so every person who is logged in can have a recorder."""

BELOW_NORMAL = 0x00004000
"""BELOW_NORMAL_PRIORITY_CLASS."""

TURNS = {0: "", 1: ",transpose=clock", 2: ",hflip,vflip", 3: ",transpose=cclock"}
"""The filter that sets a picture of `ddagrab` upright, by the quarter turns of the screen.
Desktop Duplication hands over the picture of a turned screen as the panel has it."""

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


def display_mode() -> tuple[int, int, int]:
    """The width and the height of the main screen in pixels, and its quarter turns (0 to 3).
    All three are 0 when Windows names no mode."""
    mode = (ctypes.c_ubyte * 220)()         # DEVMODEW
    ctypes.memmove(byref(mode, 68), (220).to_bytes(2, "little"), 2)     # dmSize
    current = function("user32", "EnumDisplaySettingsW", c_int, c_void_p, c_uint32, c_void_p)
    if not current(None, 0xFFFFFFFF, byref(mode)):      # ENUM_CURRENT_SETTINGS
        return 0, 0, 0

    def number(at):
        return int.from_bytes(bytes(mode[at:at + 4]), "little")
    # dmPelsWidth, dmPelsHeight, dmDisplayOrientation.
    return number(172), number(176), number(84)


def look(cfg: dict) -> tuple[list, tuple[int, int]]:
    """The windows on the screen, from front to back (`front.Window`), and the width and the height
    of the main screen, which is the one that is recorded. For a command that has to say what is
    open. A browser that has yet to say what its windows are gets its second for that. Raises
    OSError with a sentence where Windows does not tell it."""
    from jobos.client.recorder import front_windows

    width, height, _ = display_mode()
    if not width:
        raise OSError("Windows names no screen that could be recorded.")
    try:
        found = front_windows.look()
        while any(one.new for one in found):
            time.sleep(0.05)
            found = front_windows.look()
        return found, (width, height)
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

class Capture(shared.Capture):
    """When to record on Windows, and what the two writers run."""

    kind = "windows"

    lasting = ("audio",)
    """The feeder of the sound goes on from one file to the next, and ffmpeg cuts the files under
    it. A new one has to start Python and open the two devices before it can write anything, and
    on a busy computer that takes long, because recording gives way to the person's own work.

    The picture gets a writer for each file. ffmpeg can cut it only at a picture that the encoder
    marks as a key frame, and of the encoders of the graphics chips none has been tried. Where one
    came late, so would every file."""

    def __init__(self, cfg, writers, die_with_parent):
        super().__init__(cfg, writers, die_with_parent)
        self.mode = (0, 0, 0)       # the main screen: width, height, quarter turns
        self.encoder = ""
        self.grabber = "ddagrab"
        self.fed = False            # whether this run has started a screen feeder yet
        self.misses = self.failures = 0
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
        # Recording gives way to the person's own work. The programs started from here inherit
        # the priority.
        function("kernel32", "SetPriorityClass", c_int, c_void_p, c_uint32)(
            function("kernel32", "GetCurrentProcess", c_void_p)(), BELOW_NORMAL)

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

    def ready(self):
        self.mode = display_mode()
        self.error = "" if microphone_allowed() else (
            "Windows does not let desktop apps use the microphone (Settings, Privacy & "
            "security, Microphone). Your own voice is not recorded.")
        return "recording" if self.mode[0] else "no_session"

    def screen(self):
        return f"{self.mode[0]}x{self.mode[1]}"

    def video_arguments(self):
        """The name of the encoder, and the arguments of the video writer from its input to
        its encoder."""
        if not self.encoder:
            # Once per run: the encoder that the settings name, or else the first one that
            # passes its test.
            named = self.cfg.get("video_encoder")
            self.encoder = named if named in ENCODERS else next(
                name for name in ENCODERS if name == "libx264" or self.encodes(name))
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
        """Whether this computer can use the encoder. ffmpeg lists an encoder whether or not
        the computer has the chip for it, so a short test encode has to say.

        The encoder is asked for a second key frame half a second in and has to mark it: the server
        reads the words on a screen from key frames alone. The status of ffmpeg would not tell. It
        is 0 where this encoder lacks the option for that and another encoder of the build has it.
        """
        command = [self.cfg["ffmpeg"], "-hide_banner", "-loglevel", "error", "-nostdin",
                   "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=15", "-frames:v", "15",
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
        width, height, turn = self.mode
        # The first screen feeder of a run is told that it is the first, and gives up at once
        # where its grabbing program cannot begin (`feeder_exit`). Every later one is patient.
        first, self.fed = () if self.fed else ("first",), True
        return recorder.helper("windows", "screen", os.path.join(self.cfg["state_dir"], "front"),
                               self.cfg["ffmpeg"], width, height, turn, self.cfg["fps"],
                               self.grabber, *first, python=python)

    def set_environment(self, env):
        self.users.give(env)

    def sound_users(self):
        """As the feeder of the sound has seen them (`calls_windows`)."""
        return self.users.read()

    def feeder_exit(self, code, writer="video"):
        """The video writer ended by itself, and its feeder with `code`.

        A feeder whose grabbing program could not begin makes the next one read the screen
        the other way, and so does a feeder that got no picture twice in a row. Only the
        first screen feeder of a run ends in the first of these ways. An encoder of the
        graphics chip that failed within 20 seconds of its start three times in a row gives
        way to x264 for the rest of the run.
        """
        if writer != "video":
            return
        if code in (NO_PICTURE, CANNOT_GRAB):
            self.misses += 1
            if code == NO_PICTURE:
                self.error = "Windows gave no picture of the screen."
            # A program that could not begin will not begin the next time either. A screen
            # of which no picture came in time gets a second feeder before the way changes.
            if code == CANNOT_GRAB or self.misses >= 2:
                self.misses = 0
                self.grabber = "gdigrab" if self.grabber == "ddagrab" else "ddagrab"
            return
        self.misses = 0
        # Of the video writer: its encoder's process, and when the supervisor started it.
        encoder = self.video.proc
        failed = encoder is not None and encoder.poll() not in (None, 0)
        if (self.encoder == "libx264" or not failed
                or time.time() - self.video.started_at >= 20):
            self.failures = 0
            return
        self.failures += 1
        if self.failures >= 3:
            self.encoder, self.failures = "libx264", 0

    def report(self, segments):
        return dict(super().report(segments), grabber=self.grabber)


# The screen feeder.

def grab_command(ffmpeg, width, height, turn, fps, grabber, once=False):
    """The ffmpeg command that writes pictures of the main screen as NV12, or one picture with
    `once`.

    Raw pictures carry no size, so every one is scaled to the size asked for, whatever the
    grabber hands over.
    """
    shape = f",scale={width & ~1}:{height & ~1}:out_color_matrix=bt709:out_range=tv,format=nv12"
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
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", *source,
            "-fps_mode", "passthrough", *(["-frames:v", "1"] if once else []),
            "-f", "rawvideo", "-"]


# The sound feeder.

class GUID(ctypes.Structure):
    _fields_ = [("d1", c_uint32), ("d2", c_ushort), ("d3", c_ushort),
                ("d4", ctypes.c_ubyte * 8)]

    def __init__(self, text):
        super().__init__()
        ctypes.memmove(byref(self), uuid.UUID(text).bytes_le, 16)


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

    def __init__(self, enumerator, flow, role):
        super().__init__()
        self.enumerator, self.flow, self.role = enumerator, flow, role
        # The open device, its audio client and its capture client, in this order; and the
        # device's id.
        self.held, self.id = [], ""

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

    def follow(self):
        try:
            device, name = self.default()
        except OSError:
            self.close()        # there is no such device now
            return
        if self.held and name == self.id:
            release(device)
            return
        self.close()
        self.held = [device]
        try:
            client, capture = c_void_p(), c_void_p()
            # IMMDevice::Activate, with CLSCTX_ALL.
            call(device, 3, byref(GUID(AUDIO_CLIENT)), 23, None, byref(client),
                 types=(POINTER(GUID), c_uint32, c_void_p, POINTER(c_void_p)))
            self.held.append(client)
            # IAudioClient::Initialize in shared mode with a buffer of one second. 16-bit mono
            # at RATE is asked for, and the flags AUTOCONVERTPCM and SRC_DEFAULT_QUALITY make
            # Windows convert to it; LOOPBACK reads what an output device plays.
            layout = WaveFormat(1, 1, RATE, RATE * 2, 2, 16, 0)
            flags = 0x80000000 | 0x08000000 | (0x00020000 if self.flow == RENDER else 0)
            call(client, 3, 0, flags, c_int64(10_000_000), c_int64(0), byref(layout), None,
                 types=(c_int, c_uint32, c_int64, c_int64, POINTER(WaveFormat), c_void_p))
            # IAudioClient::GetService, then IAudioClient::Start.
            call(client, 14, byref(GUID(CAPTURE_CLIENT)), byref(capture),
                 types=(POINTER(GUID), POINTER(c_void_p)))
            self.held.append(capture)
            call(client, 10)
            self.id = name
        except OSError as error:
            print(f"sound device {name}: {error}", file=sys.stderr, flush=True)
            self.close()

    def read(self):
        if not self.held:
            return
        capture = self.held[-1]
        try:
            while True:
                waiting = c_uint32()
                # IAudioCaptureClient::GetNextPacketSize, GetBuffer and ReleaseBuffer.
                call(capture, 5, byref(waiting), types=(POINTER(c_uint32),))
                if not waiting.value:
                    return
                data, frames, flags = c_void_p(), c_uint32(), c_uint32()
                call(capture, 3, byref(data), byref(frames), byref(flags), None, None,
                     types=(POINTER(c_void_p), POINTER(c_uint32), POINTER(c_uint32), c_void_p,
                            c_void_p))
                size = frames.value * 2
                # The flag AUDCLNT_BUFFERFLAGS_SILENT says that the packet's bytes mean nothing.
                self.samples.frombytes(
                    bytes(size) if flags.value & 2 else ctypes.string_at(data, size))
                call(capture, 4, frames, types=(c_uint32,))
        except OSError:
            self.close()        # the device has gone; `follow` finds the next one

    def close(self):
        for obj in reversed(self.held):
            release(obj)
        self.held, self.id = [], ""


def feed_sound(out) -> int:
    """Write both sides of the sound to `out` until the reader is gone or the computer has
    slept, and tell the recorder every two seconds who else uses the sound."""
    from jobos.client.recorder import calls_windows     # which uses this module itself

    ole = dll("ole32")
    ole.CoInitializeEx(None, 0)         # COINIT_MULTITHREADED
    enumerator = c_void_p()
    # 1 is CLSCTX_INPROC_SERVER.
    code = ole.CoCreateInstance(byref(GUID(ENUMERATOR[0])), None, 1,
                                byref(GUID(ENUMERATOR[1])), byref(enumerator))
    if code:
        raise ctypes.WinError(code)
    users = calls.Handed.of_feeder(os.environ)

    def look():
        try:
            users.write(*calls_windows.users(enumerator))
        except OSError:
            pass        # nothing is known now, and the file gets old

    # Windows plays a call on the default device and records it from the default device for
    # communications.
    shared.interleave([Side(enumerator, RENDER, CONSOLE),
                       Side(enumerator, RECORD, COMMUNICATIONS)], out,
                      **({"look": look} if users else {}))
    return 0


USAGE = """\
usage: python -m jobos.client.recorder.windows screen FRONT FFMPEG WIDTH HEIGHT TURN FPS GRABBER \
[first]
       python -m jobos.client.recorder.windows sound"""


def main(argv=None) -> int:
    """Run one feeder, as `Capture.feeder_command` asks for it."""
    argv = sys.argv[1:] if argv is None else list(argv)
    # The word `first` makes this the first screen feeder of a run.
    first = argv[8:] == ["first"]
    screen = (len(argv) == 8 + first and argv[0] == "screen"
              and all(number.isdecimal() for number in argv[3:7]))
    if not screen and argv != ["sound"]:
        print(USAGE, file=sys.stderr)
        return 2
    # The supervisor ends a feeder without a warning. The grabbing program must end with it.
    own_job()
    out = sys.stdout.buffer
    try:
        if not screen:
            return feed_sound(out)
        from jobos.client.recorder import front, front_windows

        ffmpeg, grabber = argv[2], argv[7]
        width, height, turn, fps = map(int, argv[3:7])
        shape = (width, height, turn)
        still = None
        if grabber == "ddagrab":
            still = grab_command(ffmpeg, *shape, fps, "gdigrab", once=True)
        size = (width & ~1) * (height & ~1) * 3 // 2        # one NV12 picture
        # Before Python 3.13 `time.monotonic` counts in steps of 16 milliseconds here.
        out = shared.Dated(out, width & ~1, height & ~1, b"NV12", fps, time.perf_counter)
        judge = front.Judge(front_windows.look, (width, height), Path(argv[1]),
                            gone_seconds=front_windows.GONE_SECONDS)
        try:
            return feed_screen(grab_command(ffmpeg, *shape, fps, grabber), size, out, still,
                               lambda: display_mode() == shape, strict=first, judge=judge,
                               plain=front.plain(width & ~1, height & ~1))
        finally:
            judge.close()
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
