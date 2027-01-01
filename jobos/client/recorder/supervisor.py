"""The recorder's supervisor: the part of the recorder that is the same on every system.

It keeps two writers running and tends the ring they write into. One writer records the
picture and one the sound, each into a file of its own per period:

    v-20260314T101500.mkv    H.264 video
    a-20260314T101500.mkv    two mono Opus streams, titled `far` (what the computer plays)
                             and `near` (the microphone)

A writer is an `ffmpeg` process, fed by a second process where ffmpeg cannot read the source
itself. Every few seconds the supervisor makes a pass, in which it

- asks whether recording is allowed, and starts or stops the writers accordingly;
- gives a writer a new file once the wall clock has passed a period's boundary, so that both
  tracks are cut at the same moments and a file's name says what it covers;
- restarts a writer whose newest file has stopped growing. Growth is the sign of life, not the
  process: one that waits on a source which sends nothing looks healthy from outside;
- deletes the oldest segments once the ring is over its size limit;
- writes nothing while the disk runs low, and goes on once there is room again;
- writes `status.json`, which says what the recorder is doing and why.

Where pictures and samples come from, and whether recording is allowed now, is what the
capture module of this system knows (see the package's docstring). Its answer on each pass is
called the signal: the screen's name while recording may run, an empty string while it may not.
While this computer is not paired or recording is paused there is no signal, whatever the module
has answered.

With the setting `capture` at `none`, no capture module is loaded. The settings then name an X
display and two PulseAudio sources, and the signal is that display for as long as it answers,
this computer is paired and recording is not paused. Any word but `auto` and `none` names a
capture module that an installed package registers (see `modules`).
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import ctypes
import errno
import importlib
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
import weakref
from pathlib import Path
from typing import Callable

from jobos import about, files, own_files, paths, programs, ring, zone
from jobos.client import leave_out, pairing
from jobos.client.recorder import (AlreadyRunning, front, helper_environment, modules, needs,
                                   screens, shared)
from jobos.client.recorder.calls import LOOK_SECONDS, Calls
from jobos.client.recorder.listening import CALL_OVER, Listening
from jobos.client.recorder.notes import CLOCK_STEP, Notes

VERSION = "1"
"""The number of the status file's form, which the file and the log state. The JobOS that
records is named by the file's key `jobos`."""

PROFILE = "desktop"
"""The kind of source of a recorder whose capture module names no other: a person's desktop. The
settings and the status file state it as `profile`."""

PASS_SECONDS = 5
"""Seconds between two passes while recording runs."""

WRITE_OUT_SECONDS = 5
"""Seconds from one time that what is recorded is written to the disk to the next
(`Ring.write_out`). A loss of power takes what was recorded since, which is to be less than ten
seconds. More often would only keep the disk of a laptop awake."""

STOP_SECONDS, STOP_LOOK = 5, 0.1
"""How long an encoder and its feeder have in all to end once they were told to, and the seconds
from one look at them to the next (`Writer._stop_pair`)."""

MORE_ROOM = 256 * 1024 ** 2
"""How many bytes more than `min_free_bytes` have to be free before a recorder that has stopped for
want of room begins again (`Ring.see_to_the_room`). At the limit itself it would stop and begin with
every file that another program writes and removes on that disk."""

WINDOWS = os.name == "nt"

_PR_SET_PDEATHSIG = 1


def _die_with_parent() -> None:
    """Runs in a child on Linux before its program: have the kernel kill it with its parent.

    A supervisor that is killed outright cannot stop its writers. They would go on writing
    with nothing to limit the ring and nothing to watch them. With this they end when the
    supervisor does, and the next supervisor starts from a clean state.
    """
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        libc.prctl(_PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0)
    except Exception:
        pass


CHILD = ({"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS
         else {"preexec_fn": _die_with_parent} if sys.platform == "linux" else {})
"""How a writer's processes are started. On Linux each asks to be killed with the supervisor.
No other system has that request. On Windows a child is only kept from opening a window of its
own, and ending the children with the supervisor is left to the capture module; on macOS it is
left to launchd, which ends what remains of a job's process group."""

NORMAL_PRIORITY = 0x00000020
"""`NORMAL_PRIORITY_CLASS` of Windows. `subprocess` has the name on Windows alone."""


def child(writer: str) -> dict:
    """How the programs of this writer, "video" or "audio", are started: as `CHILD` says, and on
    Windows those of the sound at normal priority, whatever that of the recorder is.

    A program that is started by one of a lower priority there has that one too, unless it is given
    another. A sound device keeps a few seconds until somebody reads it, so while other programs
    take the whole processor the sound would be lost. ffmpeg needs its turn as well, because the
    feeder waits while the pipe between them is full. The programs of the picture can wait, and give
    way to the person's own ones by turns (`windows.take_turns`)."""
    if WINDOWS and writer == "audio":
        return dict(CHILD, creationflags=CHILD.get("creationflags", 0) | NORMAL_PRIORITY)
    return CHILD


FLUSHED = ("-flush_packets", "1", "-f", "matroska", "-cluster_time_limit", "1000")
"""How a segment is written so that it grows as the stream arrives: every packet is flushed
and a Matroska cluster holds one second at most. A low-bitrate stream otherwise sits in the
muxer for a long time, and a file that does not grow is taken for a writer that is stuck."""

NAMED = ("-f", "segment", "-segment_time", "1000000", "-avoid_negative_ts", "disabled",
         "-strftime", "1", "-segment_format_options", "flush_packets=1:cluster_time_limit=1000")
"""How a film is written that ffmpeg does not cut: as promptly as `FLUSHED` has it, into one file
that ffmpeg names itself, by the second in which it opens it (`Writer.pattern`).

It opens the film once it has the first picture, and that picture is time zero of the film. Every
question about a moment is answered by the name and the time in the film together. A name that was
given at the start of the programs would be too early, for the whole film, by the time that the
source took for its first picture. As a rule that is less than a second. On a busy computer it is
some seconds, and while Windows shows a question of its own no picture comes at all.

The first number is the time after which ffmpeg would begin another file, eleven days. The word
behind it is for x264, which stores some pictures ahead of others: the first one is to be decoded
before it is shown. By itself ffmpeg would move the whole film until no time of decoding is
negative, which is by two pictures: 0.2 seconds at ten pictures a second, and two seconds on a
screen that stands still."""

WAITING_PACKETS = 6000
"""How many packets of the sound its ffmpeg keeps in memory while the disk takes none of them: a
minute of both sides, each of which has one every 20 ms.

A disk to which other programs write can stand still for ten seconds and more. ffmpeg writes the
file in a thread of its own, but by itself it lets eight packets wait for that thread, and reads no
sound once they are there. Where it reads the sound server itself, as on Linux, the server keeps
what comes meanwhile. ffmpeg would get all of that in one go when the disk goes on, and give each
piece the time at which it reads it, so that some seconds of the sound would stand at one moment.
After more than `shared.SLEPT_SECONDS` the filters would take the leap for a sleep of the computer
and end the sound (`linux.ENDS_AT_A_LEAP`), and what had waited would be in no file. A feeder would
wait at its pipe, and its devices keep the sound for a second or two."""

CUT_BEHIND_SECONDS = 0.05
"""How long after a period's boundary ffmpeg begins the next file, where it cuts the files
itself.

ffmpeg sees by one clock that a boundary has passed and names the next file by another, which
moves on in steps and is behind by up to one of them: 2.3 ms on a Linux kernel that ticks every
4 ms. Kernels that tick every 10 ms are common, and a clock of Windows usually steps every
15.6 ms. A file that was begun before that clock had passed the boundary would be named by the
second before it, and would replace a file that was begun in that second.

A writer that begins its first file within this time after a boundary ends it at the next key
frame. The two files have names of their own as long as key frames are at least a second apart,
and a recording has one every `gop_seconds`. Every packet of the sound is a key frame. So a first
file of the sound that is begun within this time after a boundary is ended at once, and the next
file has its name and replaces it: what it held of the sound, less than a tenth of a second, is in
no file."""

SHORTEST_SECONDS = 20
"""How long a film is at the least that is closed on request (`Ring.close_on_request`)."""

SETUP, QUESTION = "setup", "question"
"""Who asks for that (`ask_for_the_film`): `jobos setup`, to show the person their screen from the
first film, and the server of this computer, where somebody asks about the last minutes."""

ASKED_BY = {SETUP: ("the setup waits for the first one", 600),
            QUESTION: ("somebody asks about the last minutes", 60)}
"""What the log says of each of them, and for how many seconds the request waits for a film. Nobody
waits for the film any more after that."""

BEGINS_SECONDS = 3
"""How long the old programs of a writer go on at a change of files while the next ones have not
begun their file. As a rule these need less than a second."""

NEAR_A_CUT_SECONDS = 12
"""How close to a boundary the recorder leaves a writer whose files ffmpeg cuts to that cut.

Before the boundary such a writer is not replaced by starting the next one first
(`Writer.may_overlap`). Both name their files by the second in which they begin them, so the new one
could begin its first file in the second in which the old one makes its cut, and the two would write
one file. The old one is told to end `BEGINS_SECONDS` later at the latest, and has ended eight
seconds after that (`Writer._stop_pair`). After the boundary the cut of the sound has this long to
be made (`Writer.cut_missed`)."""

GOES_ON_SECONDS = ring.LATE_SECONDS - 1
"""How far past the end of its period a film goes on at the most while the next one has no picture
(`Writer._next_file`). The server finds no picture of a film that lies further behind that end than
`ring.LATE_SECONDS`, and a deletion leaves it. The second between the two is for the pass that ends
the film. Where that comes later, the feeder has ended by itself (`shared.film_ends`)."""

NAMED_WITHIN_SECONDS = 60
"""How long after the start of its programs a film has its name at the latest. A feeder without a
picture gives up after `shared.LOST_SECONDS`, or some more where a single picture is asked for, and
an encoder can take some seconds to open. A film whose programs start so close before a boundary can
be one of the period that begins there, and is not to end with the one before."""

VAAPI_FILTERS = "crop=trunc(iw/2)*2:trunc(ih/2)*2," + shared.CHIP_FILTERS
"""The filters of the VA-API encoder. The crop makes both dimensions even, which 4:2:0 H.264
needs, and copies no pixels. The grabbed BGRX picture is then uploaded and converted to NV12
on the GPU."""

LOCK = "recorder.lock"
"""The file beside the segments on which the running recorder holds a lock. It is empty, and
it stays when the recorder ends: the lock is the claim, not the file."""

LOCK_TRIES = 3
LOCK_PAUSE = 0.05
"""How often a lock that is refused is asked for in all, and the seconds between two tries,
before the refusal is taken for the lock of a recorder (`_lock`)."""

TRACKS_CACHE = "tracks.json"
"""The file beside the segments that keeps each closed audio segment's bytes per side, so that
a segment is measured once. An entry is valid while the segment's size and time match it."""

TRACKS_BUDGET_SECONDS = 20.0
"""Wall time one call of `track_sizes` may spend on closed segments it has not measured yet,
at about a tenth of a second each. A backlog is worked off over several calls instead of making
one of them slow."""

_CLOSED_AFTER_SECONDS = 15.0
"""An audio segment unchanged for this long is closed: a running writer flushes every packet,
so its file changes about once a second."""


# -- settings ------------------------------------------------------------------------------

def defaults() -> dict:
    """The settings as they are before a settings file is applied."""
    found = paths.dirs()
    root = found.data / "ring"
    return {
        "profile": PROFILE,
        # `auto`: this system's capture module finds the screen and the sound devices and
        # decides when recording is allowed. `none`: no module is loaded, and `display`,
        # `far_source` and `near_source` say what is recorded. Any other word is the name
        # under which an installed package registers a capture module (`modules`).
        "capture": modules.AUTO,
        # Every screen of the computer, or the `main` one alone (`screens.chosen`). This one
        # setting is read again while the recorder runs (`Ring.see_to_the_screens`).
        "screens": screens.ALL,
        "root": str(root),
        "status_path": str(root / "status.json"),
        "log_path": str(found.state / "recorder.log"),
        "state_dir": str(found.state),
        # Recording is paused while the first file exists, and allowed only while the second
        # does: it is there for as long as this computer is paired with a server.
        "pause_path": str(found.state / "paused"),
        "bound_path": str(found.state / "paired"),
        # What the person has left out of the recording, and has recorded that JobOS leaves out.
        "leave_out_path": str(leave_out.settings_file(found)),
        # Where the recorder notes which ring it has claimed, for the commands.
        "note_path": str(pairing.ring_note(found)),
        "python": sys.executable,
        "ffmpeg": "ffmpeg",
        "segment_seconds": ring.PERIOD,
        # The ring's size limit, past which the oldest segments go, and the room that stays free
        # on its disk. The ring holds what the server has not taken yet, so it is small unless the
        # server cannot be reached. While the disk has less than the free room, nothing is
        # recorded: that room is what the person's other programs have left. No segment is deleted
        # for it, because what fills a disk is seldom the ring, and would take that room as well.
        "max_bytes": 40 * 1024 ** 3,
        "min_free_bytes": 2 * 1024 ** 3,
        # Pictures a second. Ten show a day of work well enough: a recording is played as it
        # was recorded, and a picture is cut at a moment. Where a feeder hands over whole
        # pictures (macOS, Windows), ten cost about two thirds of what fifteen do while the
        # whole screen moves. On Wayland every picture is encoded, also one that equals the
        # picture before it. With thirty, that took a third to half of a core of a fast
        # processor on a desktop on which nothing moved but the clock; ten took 14 percent.
        "fps": 10,
        # Seconds from one keyframe to the next. Keyframes are most of what a still screen
        # takes. At the rate of ten minutes on Linux, with 1920 by 1080 pixels, eight hours of
        # one take 0.68 GB with a keyframe every two seconds, 0.34 GB with one every five and
        # 0.22 GB with one every ten; a desk at work takes 4.8, 2.8 and 2.2 GB. The picture of
        # a moment is decoded from the keyframe before it: `jobos server frame` took 0.2
        # seconds with one every five seconds, as with one every two. Where ffmpeg cuts the
        # files, each begins with the first keyframe after its boundary, so a larger number
        # has to stay well below `LATE_SECONDS` of `jobos.server.timeline`, or the server takes
        # the files apart.
        "gop_seconds": 5,
        # The encoder of the X11 grab. `auto` takes VA-API if a test encode on `vaapi_device`
        # succeeds at the first start, with a small picture and with one as large as the grab,
        # and libx264 otherwise; `vaapi` or `libx264` fixes one.
        "video_encoder": "auto",
        "vaapi_device": "/dev/dri/renderD128",
        # Constant QP for VA-API. 26 is about as sharp as libx264 at CRF 28 on a still screen;
        # a lower value is sharper and larger.
        "video_qp": 26,
        "video_crf": 28,
        "video_preset": "veryfast",
        "audio_bitrate": "40k",
        # A writer whose newest file has not grown for this long is stopped. A still screen
        # still yields a keyframe every `gop_seconds` and silence is still encoded, so such a
        # writer is stuck, not idle. It is started again after `idle_retry_seconds`.
        "stall_seconds": 150,
        "idle_retry_seconds": 15,
        # Seconds between two passes while recording is not allowed.
        "signal_poll_seconds": 5,
        # Read only without a capture module: the X display to grab, the file with its access
        # cookie if the display needs one, and the PulseAudio sources of the two sides.
        "display": "",
        "xauthority": None,
        "far_source": "",
        "near_source": "",
    }


def settings_path() -> Path:
    """Where the settings file is looked for when none is named."""
    return paths.dirs().config / "recorder.json"


def load_config(path: str | os.PathLike | None = None) -> dict:
    """The defaults, with the keys of the settings file at `path` applied if it exists.

    A file that is not a JSON object raises `ValueError`. A recorder that fell back to its
    defaults there would record into another directory, or up to another limit, than the
    person set.

    A byte order mark in front of the text is read past, as it is in the server's settings
    file. Editors and shells on Windows put one in front of UTF-8, and such a file holds
    what the person wrote.

    Windows refuses for a moment to open a file that another program has open: the editor
    that saves it, a virus scanner. The read is tried again for as long as the server's read
    of its settings is, and a file that stays refused raises the system's error.

    Where the file names another ring than the default one, the recorder's status is in that ring,
    unless the file names a place for it as `status_path`. The settings then also hold the directory
    of the default one as `default_root`, and the file as `settings_path`. `Ring` does not make the
    directory that is named, and waits in the default ring while it is not there.
    """
    cfg, loaded = defaults(), {}
    default = cfg["root"]
    if path and os.path.exists(path):
        loaded = json.loads(files.patiently(Path(path).read_text, "utf-8-sig"))
        if not isinstance(loaded, dict):
            raise ValueError(f"{path} does not hold a JSON object")
        cfg.update(loaded)
    cfg["profile"] = PROFILE
    cfg.pop("default_root", None)
    root = cfg["root"]
    if isinstance(root, str) and os.path.realpath(root) != os.path.realpath(default):
        cfg.update(default_root=default, settings_path=str(path))
        if "status_path" not in loaded:
            cfg["status_path"] = os.path.join(root, "status.json")
    return cfg


# -- small helpers -------------------------------------------------------------------------

def _written(path: str | os.PathLike) -> tuple[int, int, int] | None:
    """What is different of a file once it has been written anew, None where there is none."""
    try:
        found = os.stat(path)
    except OSError:
        return None
    return found.st_mtime_ns, found.st_size, found.st_ino


def now() -> float:
    """The wall clock. Segment names and every time a writer keeps are read from here."""
    return time.time()


def log(fh, msg: str) -> None:
    """Add a line with the UTC time to the log, and show it when a terminal is attached."""
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {msg}\n"
    try:
        fh.write(line)
        fh.flush()
    except Exception:
        pass
    # A Windows process started without a terminal has no stderr at all.
    if sys.stderr and sys.stderr.isatty():
        sys.stderr.write(line)


def failure(cfg: dict, what: str, error: BaseException) -> str:
    """The one line that tells a person `what` went wrong with the recorder, once the
    traceback of `error` is in the recorder's log.

    The line is for the terminal of whoever started the recorder, where a traceback would
    bury it; the traceback is for whoever looks into the fault. The log is written to
    directly and not through `log`, which shows a terminal every line it adds. Where the log
    cannot be written either, the line is all there is.
    """
    said = f"{what}: {traceback.format_exception_only(error)[-1].strip()}".replace("\n", " ")
    try:
        with open(cfg["log_path"], "a", encoding="utf-8") as out:
            out.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {what}\n"
                      + "".join(traceback.format_exception(error)))
    except OSError:
        return said
    return f"{said}. Its log has the traceback: {cfg['log_path']}"


class Listing:
    """One read of the ring directory: `(path, size, mtime)` per segment, by track.

    A pass needs the directory several times over: for each writer's sign of life, for
    pruning and for the status file. A full ring holds thousands of files, so a pass reads it
    once and shares the result; `remove` keeps the result true while pruning deletes. A
    track's segments come oldest first by the time they were last written, which puts the
    file that is growing last. A file whose name is not a segment's is not listed. Neither is
    one that cannot be examined: the rest of the ring is still supervised and pruned.
    """

    def __init__(self, root: str, prefixes) -> None:
        self._by_prefix: dict[str, list[tuple[str, int, float]]] = {p: [] for p in prefixes}
        try:
            names = files.names(root)
        except OSError:
            names = []
        for name in names:
            parsed = ring.parse_name(name)
            entries = self._by_prefix.get(parsed[0]) if parsed else None
            if entries is None:
                continue
            path = os.path.join(root, name)
            try:
                found = os.stat(path)
            except OSError:
                continue
            entries.append((path, found.st_size, found.st_mtime))
        for entries in self._by_prefix.values():
            entries.sort(key=lambda entry: entry[2])

    def segments(self, prefix: str) -> list[tuple[str, int, float]]:
        return list(self._by_prefix.get(prefix, ()))

    def remove(self, path: str) -> None:
        for entries in self._by_prefix.values():
            entries[:] = [entry for entry in entries if entry[0] != path]


def segments(root: str, prefix: str) -> list[tuple[str, int, float]]:
    """`(path, size, mtime)` of every segment of one track, oldest first."""
    return Listing(root, (prefix,)).segments(prefix)


def _x_environment(display: str, xauthority: str | None) -> dict:
    env = dict(os.environ, DISPLAY=display)
    if xauthority:
        env["XAUTHORITY"] = xauthority
    return env


def display_alive(display: str, xauthority: str | None = None) -> bool:
    """Whether the X display answers: one call of `xdpyinfo`, which gets five seconds."""
    try:
        done = subprocess.run(["xdpyinfo"], env=_x_environment(display, xauthority),
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def display_size(display: str, xauthority: str | None = None) -> str:
    """The display's size as `WxH`, or "" when it cannot be read."""
    try:
        done = subprocess.run(["xdpyinfo"], env=_x_environment(display, xauthority),
                              capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    for line in done.stdout.splitlines():
        if "dimensions:" in line:
            return line.split()[1]
    return ""


def desktop_signal(cfg: dict) -> str:
    """The signal as the supervisor can tell it without a capture module: the display's name,
    or "" while recording is paused, this computer is not paired or the display is gone."""
    pause, bound = cfg.get("pause_path"), cfg.get("bound_path")
    if pause and os.path.exists(pause):
        return ""
    if bound and not os.path.exists(bound):
        return ""
    return cfg["display"] if display_alive(cfg["display"], cfg.get("xauthority")) else ""


def _msvcrt():
    """The C runtime of Windows, through which a file is locked there. None on the other
    systems, which lock a file through `fcntl`."""
    if os.name != "nt":
        return None
    import msvcrt

    return msvcrt


def _lock(runtime, held) -> None:
    """Lock the open file `held` for this process: with the C runtime of Windows
    (`_msvcrt`) its first byte, elsewhere the file, through `fcntl.flock`. Raises
    `BlockingIOError` where another process holds the lock, and the system's own `OSError`
    where the file cannot be locked.

    No try waits for the lock. But whoever asks whether a recorder runs holds the lock for
    the moment of the question (`claimed`). So a refusal is tried again, `LOCK_TRIES` times
    in all and `LOCK_PAUSE` seconds apart, before it is taken for the lock of a recorder,
    which holds it for as long as it runs.
    """
    for left in range(LOCK_TRIES - 1, -1, -1):
        try:
            _try_lock(runtime, held)
            return
        except BlockingIOError:
            if not left:
                raise
        time.sleep(LOCK_PAUSE)


def _try_lock(runtime, held) -> None:
    """One try of `_lock`."""
    if runtime is None:
        import fcntl

        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return
    # The lock begins where the file is read or written next. That is the end of a file
    # opened to be added to, and both sides have to mean the same byte.
    os.lseek(held.fileno(), 0, os.SEEK_SET)
    try:
        runtime.locking(held.fileno(), runtime.LK_NBLCK, 1)
    except PermissionError:
        raise BlockingIOError from None


def claim(root: str | os.PathLike, name: str = LOCK):
    """Become the one recorder of the ring in the directory `root`, or raise `AlreadyRunning`.
    With another `name` of the lock's file it is the claim of another program that runs once.

    The claim is a lock on a file in that directory: an advisory lock through `fcntl`, and
    on Windows a lock on the file's first byte through the C runtime. The system gives the
    lock up when the process ends, however it ends, so a recorder that was killed keeps
    nobody out. The lock belongs to this one open file, which no program the recorder
    starts is given, so a writer that outlives its recorder for a moment does not hold the
    ring either.

    Returns the open file, which has to stay open for as long as the recorder runs. Only a
    lock that another process holds is taken for another recorder: a directory whose file
    system cannot lock raises the system's own `OSError`. On Windows the capture module
    claims a name of the login session as well, which it makes from the same directory.
    """
    held = open(os.path.join(root, name), "ab")
    try:
        _lock(_msvcrt(), held)
    except BlockingIOError:
        held.close()
        raise AlreadyRunning() from None
    except OSError:
        held.close()
        raise
    return held


def claimed(root: str | os.PathLike, name: str = LOCK) -> bool | None:
    """Whether a recorder runs for the ring in the directory `root`, as the lock on the
    ring tells.

    A recorder holds the lock from its start until its process has ended, however it ends.
    So the answer is right at once, where a status file is taken for that of a running
    recorder until it is a minute old.

    None where the lock does not tell: for a ring without the lock's file, for which a
    recorder of an older JobOS that takes no lock may run, and where the file system cannot
    lock. Whoever asks then reads the status file.
    """
    runtime = _msvcrt()
    try:
        # Opened for writing, though nothing is written: over NFS, Linux locks a file in the
        # way a recorder does only then.
        held = open(os.path.join(root, name), "r+b")
    except FileNotFoundError:
        return None
    with held:
        try:
            _lock(runtime, held)
        except BlockingIOError:
            return True
        except OSError:
            return None
        if runtime is not None:
            runtime.locking(held.fileno(), runtime.LK_UNLCK, 1)
        # Elsewhere the lock ends when this file is closed.
    return False


def remove_leftovers(cfg: dict) -> None:
    """Remove the temporary files that an earlier run has left of files which are
    replaced in one step: the recorder's status and the kept sizes of the sound tracks in the
    ring, and in the state directory the capture module's status, the note of the ring
    (`Ring.note`), what the judge of the pictures says (`front.Judge`), who uses the sound, and
    what there is to say of the screens.

    A run that ends between the writing and the move, as at a loss of power, leaves such a
    file, and so can a feeder, which Windows ends without a warning. Nothing uses it again. The
    caller has claimed the ring, so no other recorder is writing the status. The other files may
    be written at this moment, by a call for the sizes and by the recorder of another ring with
    the same state directory. Either does without a write that fails and writes the file anew
    later.

    A file that cannot be removed is left where it is.
    """
    note = [cfg["note_path"]] if "note_path" in cfg else []
    for written in (cfg["status_path"], os.path.join(cfg["root"], TRACKS_CACHE),
                    os.path.join(cfg["state_dir"], "capture.json"),
                    os.path.join(cfg["state_dir"], "front", "now.json"),
                    os.path.join(cfg["state_dir"], "front", "sound.json"),
                    os.path.join(cfg["state_dir"], "front", "screens.json"),
                    os.path.join(cfg["state_dir"], screens.SINCE), *note):
        own_files.remove_unfinished(written)


def remove_left_status(cfg: dict) -> None:
    """Remove the status that an earlier recorder has left in the default ring, for a recorder whose
    settings name another one.

    Nothing writes it any more, and whoever asks whether the files are closed for a pause looks at
    it beside the one in the ring (`run.closed_for_a_pause`). It counts for nothing there while it
    is older than the pause. Once the clock was set back, it can be newer, and would say that the
    files of this recorder are closed while they are written.

    It is left where a recorder holds the lock there: another one, or this one, which waits there
    for its ring. A run beside this account's own recorder leaves it as well, because `jobos client
    status` tells by it since when that one is stopped. And one that cannot be removed is left.
    """
    default = cfg.get("default_root")
    if default and "note_path" in cfg and not pairing.is_claimed(default):
        with contextlib.suppress(OSError):
            files.remove(os.path.join(default, "status.json"))


RELEASE_5_1 = 57, 28
"""The version of `libavutil` in ffmpeg 5.1 (`shared.version_of`)."""


def as_they_come(ffmpeg: str) -> tuple[str, str]:
    """The words by which this ffmpeg writes each picture once, with the time that it has.

    Into a file that it is given by name it does so by itself. Where it names the film (`NAMED`),
    it would repeat pictures until they come at a fixed rate: of a still screen a thousand a second,
    as fine as the times are. ffmpeg 5.1 gave the option another name, 9 no longer knows the old
    one, and distributions with an older one are in use. One that does not say its version is taken
    for a newer one."""
    version = shared.version_of(ffmpeg)
    return "-vsync" if version and version < RELEASE_5_1 else "-fps_mode", "vfr"


def lets_sound_wait(ffmpeg: str) -> tuple[str, ...]:
    """The words by which this ffmpeg lets the sound wait for the disk (`WAITING_PACKETS`), for its
    output. An older one than 5.1 knows them for an input alone, does not start with them here, and
    goes without. One that does not say its version is taken for a newer one."""
    version = shared.version_of(ffmpeg)
    return () if version and version < RELEASE_5_1 else (
        "-thread_queue_size", str(WAITING_PACKETS))


def vaapi_usable(cfg: dict, recorded: Callable[[], str] = lambda: "") -> bool:
    """Whether H.264 can be encoded through VA-API here: one short test encode, and then one of the
    size that `recorded` names as `WxH`, unless it knows none.

    A device node can exist with no encoder behind it, so the test sends a few synthetic
    pictures through the writer's own filters and encoder. The first ones are 256 by 144: an
    encoder has a smallest picture, 128 in either direction for a common family of chips,
    and counts in whole blocks of 16, so a smaller test would fail where a screen encodes. It has
    a largest picture as well, which a display of several screens can exceed. The filters round
    the second size as they round that of the display.
    """
    device = cfg.get("vaapi_device")
    if not device or not os.path.exists(device):
        return False

    def encodes(size: str) -> bool:
        command = [cfg["ffmpeg"], "-hide_banner", "-loglevel", "error", "-nostdin",
                   "-vaapi_device", device, "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=30",
                   "-frames:v", "3", "-vf", "format=bgr0," + VAAPI_FILTERS,
                   "-c:v", "h264_vaapi", "-rc_mode", "CQP", "-qp", str(cfg["video_qp"]),
                   "-bf", "0", "-f", "null", "-"]
        try:
            done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return False
        return done.returncode == 0

    if not encodes("256x144"):
        return False
    size = recorded()
    return not size or encodes(size)


_CLK_TCK = 0 if WINDOWS else os.sysconf("SC_CLK_TCK")


def process_cpu_seconds(pid: int) -> float | None:
    """User plus system CPU time a running process has used, where `/proc` tells; else None."""
    try:
        with open(f"/proc/{pid}/stat") as source:
            fields = source.read().rsplit(")", 1)[1].split()
        return (int(fields[11]) + int(fields[12])) / _CLK_TCK
    except (OSError, IndexError, ValueError):
        return None


def process_start(pid: int) -> str | None:
    """When the running process with this number started, as the system notes it; None when
    there is no such process or it has ended.

    With its number, this identifies a process: the system gives a number to another program
    once its process is gone, and the status file of a recorder that was killed still names
    it. The text is only compared with what this function returned before on this computer.
    Linux tells the start in clock ticks since it was switched on, which no change of the
    clock moves; elsewhere `ps` is asked, in one language whatever the environment, because
    the recorder and the command that stops it need not share one. A process that has ended
    and whose parent has not asked for its end yet (a zombie) still has its number and counts
    as ended. None on Windows, where a recorder is found through a named event.
    """
    if sys.platform == "win32":
        return None
    if sys.platform.startswith("linux"):
        try:
            with open(f"/proc/{pid}/stat") as source:
                fields = source.read().rsplit(")", 1)[1].split()
            return None if fields[0] == "Z" else fields[19]
        except (OSError, IndexError):
            return None
    try:
        said = subprocess.run(["ps", "-p", str(pid), "-o", "stat=,lstart="], capture_output=True,
                              text=True, timeout=10, env={**os.environ, "LC_ALL": "C"}
                              ).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return None
    if len(said) < 2 or said[0].startswith("Z"):
        return None
    return " ".join(said[1:])


def _make_private(directory: str) -> None:
    """Make a directory if it is not there. Recordings are the person's own: one that is made here
    is closed to other accounts. Not on Windows, where the per-user directory around it is closed
    already and a new directory should take its rights from that one, which the mode would
    prevent."""
    os.makedirs(directory, exist_ok=True, **({} if WINDOWS else {"mode": 0o700}))


def disk_free(path: str) -> int | None:
    """Bytes free on the disk that holds `path`, None where the system does not say it."""
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return None


# -- bytes per side of the sound -------------------------------------------------------------
#
# The size of an audio segment is a cheap sign of activity, because Opus spends next to nothing
# on silence. But a segment holds both sides, and a person who talks with nothing playing makes
# the file grow as a call does. So the two sides are counted apart, and a reader that looks for
# calls reads the far side.

def track_bytes(path: str, ffprobe: str = "ffprobe") -> dict | None:
    """`{"far": n, "near": n}`, the bytes of each side in one audio segment; None if the
    file cannot be read.

    The sides are told apart by the stream titles the writer sets, not by their order. Every
    audio stream that is not titled `near` counts as the far side.
    """
    try:
        # A complaint names the path of the file, in an encoding that need not be the one that
        # Python takes here by itself. Nothing reads it.
        done = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries",
             "stream=index,codec_type:stream_tags=title:packet=stream_index,size",
             "-of", "json", path],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    try:
        data = json.loads(done.stdout or "{}")
    except ValueError:
        return None
    sides = {}
    for stream in data.get("streams") or []:
        if stream.get("codec_type") != "audio":
            continue
        title = ((stream.get("tags") or {}).get("title") or "").lower()
        sides[stream.get("index")] = "near" if title == "near" else "far"
    if not sides:
        return None
    out = {"far": 0, "near": 0}
    for packet in data.get("packets") or []:
        side = sides.get(packet.get("stream_index"))
        if side:
            try:
                out[side] += int(packet.get("size") or 0)
            except (TypeError, ValueError):
                continue
    return out


def track_sizes(root: str, budget_seconds: float = TRACKS_BUDGET_SECONDS,
                ffprobe: str = "ffprobe") -> dict:
    """`{segment name: {"far": n, "near": n}}` for the audio segments in `root`.

    A closed segment is answered from the cache, or measured while the budget lasts. The
    segment being written is measured on every call and never cached. A segment that was not
    measured or could not be read is left out, which says "unknown", not "silent".
    """
    cache_path = os.path.join(root, TRACKS_CACHE)
    try:
        with open(cache_path, encoding="utf-8") as source:
            cache = json.load(source)
    except (OSError, ValueError):
        cache = {}
    if not isinstance(cache, dict):
        cache = {}
    t = now()
    deadline = time.monotonic() + max(0.0, float(budget_seconds))
    out, keep = {}, {}
    # Newest first, so that a budget that runs out leaves the oldest for a later call.
    for path, size, mtime in sorted(segments(root, ring.AUDIO), key=lambda s: s[0], reverse=True):
        name = os.path.basename(path)
        closed = t - mtime > _CLOSED_AFTER_SECONDS
        hit = cache.get(name)
        if closed and isinstance(hit, dict) and hit.get("size") == size \
                and hit.get("mtime") == int(mtime):
            out[name] = {"far": hit["far"], "near": hit["near"]}
            keep[name] = hit
            continue
        if closed and time.monotonic() >= deadline:
            continue
        sizes = track_bytes(path, ffprobe)
        if sizes is None:
            continue
        out[name] = sizes
        if closed:
            keep[name] = {**sizes, "size": size, "mtime": int(mtime)}
    if keep != cache:
        try:
            files.write_json(cache_path, keep)
        except OSError:
            pass
    return out


# -- one writer ----------------------------------------------------------------------------

def person_paused(cfg: dict) -> bool:
    """Whether the person's own pause is in force, by the flag that the settings `cfg` name. The
    pause of a deletion is not theirs. A flag that cannot be read at this moment counts as none:
    the next pass looks again."""
    pause = cfg.get("pause_path")
    try:
        return bool(pause) and pairing.persons(pairing.whose(Path(pause)))
    except OSError:
        return False


def film_request(state: str | os.PathLike) -> Path:
    return Path(state, "close-film.request")


def ask_for_the_film(state: str | os.PathLike, at: float, who: str) -> None:
    """Have the recorder whose state directory this is close its film once it has
    `SHORTEST_SECONDS`, and not at the end of its period. `who` asks for it is `SETUP` or
    `QUESTION`.

    The request is a file, as the one for a pass is (`run.ask_for_a_pass`), with a word made for it
    and the moment `at`. There is one for both: a newer request takes the place of one that waits,
    and the film that is closed is the same. A request that cannot be written is done without."""
    with contextlib.suppress(OSError):
        files.write_json(film_request(state), {"id": secrets.token_hex(8), "at": at, "for": who})


FIRST_LOOK_SECONDS = 3
"""For how long the sound waits after a sleep until the feeder of the screen has looked for a lock
(`Ring.await_the_first_look`). A second is enough as a rule."""

LONGEST_WAIT_SECONDS = 300
"""How long a writer waits at the most before it tries again to start a program that the system does
not start (`Writer.start`)."""

TRIES_SECONDS = 60
"""How long no other ffmpeg is tried for a side of the sound that has ended in the present one
(`Ring.listen`), where the last one that was tried has begun no file or has lost a side as well."""

LOOK_OUT_SECONDS = 0.5
"""How old an answer may be before a pass asks again whether the screen has been locked."""


class Lookout:
    """Sees a lock of the screen that comes once a pass of the recorder has asked for it. A pass
    waits for programs: for an encoder to close its file, or for one to begin it. That takes seconds
    on a busy computer. And the computer can go to sleep in the middle of a pass, which goes on with
    the old answer after the wake. What is said in front of a locked computer is not to be in the
    sound. So the pass asks the capture module again (`Capture.is_locked`), before each writer has
    its turn and while it waits. At a yes the programs of the sound are told to end. No other feeder
    of it is started in that pass (`Writer.stopped`), and the next pass comes at once.

    A pass also reads from the disk before it asks for the gate, and that takes seconds where the
    disk is busy. So the module is asked at the end of each wait between two passes as well.

    A film that runs needs none of it, because its feeder looks for the lock itself
    (`shared.feed_screen`). On Windows and on a Mac that of the sound does so as well
    (`shared.Ending`), because the recorder can be held up between two of these looks.

    **The word with which a feeder has ended counts until somebody has acted on it** (`heard`), be
    it for a lock or for a pause. At a change of files it can be the feeder of the file before that
    says it, or that of the next one, and a writer can have let go of it by then. So every feeder is
    known here from its start to its end. Where one has said so, the question is asked anew, however
    young the last answer is, and nothing is started before that (`Writer.stopped`). On an X display
    a feeder says the word before it ends (`shared.tell`), and it counts from then on."""

    def __init__(self, ask: Callable[[], bool] = lambda: False,
                 end: Callable[[], None] = lambda: None) -> None:
        self.ask, self.end = ask, end
        self.on = self.locked = False
        self.asked_at = 0.0
        self.feeders: list[subprocess.Popen] = []       # those of both writers whose end is to come
        self.words: set[int] = set()                    # what those that have ended have said

    def begin(self, on: bool) -> None:
        """Forget what was seen, and look from now on where something is recorded (`on`)."""
        self.on, self.locked = on, False

    def look(self, anew: bool = False) -> None:
        """Called before a writer has its turn, and again and again by whoever waits. The age of the
        last answer is that by the wall clock, which goes on everywhere while the computer sleeps.
        One from the future says that the clock was set back. With `anew` it is asked however old
        that answer is, and so it is where a feeder has ended with a word. A no says that what the
        feeders have told is over."""
        if self.on and not self.locked and (
                self.heard() or anew or not 0 <= now() - self.asked_at < LOOK_OUT_SECONDS):
            self.asked_at = now()
            if self.ask():
                self.locked = True
                self.end()
            else:
                self.words.clear()

    def heard(self) -> set[int]:
        """The words with which feeders have ended and on which nobody has acted so far:
        `shared.LOCKED` for a lock and `shared.PAUSED` for a pause. Whatever a feeder has said, it
        is not kept once it has ended."""
        codes = [(feeder, shared.said(feeder)) for feeder in self.feeders]
        self.feeders = [feeder for feeder, code in codes if code is None]
        self.words |= {code for _feeder, code in codes} & {shared.LOCKED, shared.PAUSED}
        return self.words

    def forget(self) -> None:
        """What the feeders have said is over, for whoever knows it from elsewhere. One that was
        told to end can still run, or one that finishes its files. Its word would come too late."""
        self.feeders, self.words = [], set()


class NotStarted(Exception):
    """The system does not start a program of a writer. `said` is what the status says of that: the
    `file`, `why` in the words of the system, and whether Windows has `judged` the file, by Smart
    App Control or by another policy."""

    def __init__(self, file: str, error: OSError) -> None:
        super().__init__(file)
        self.said = {"file": file, "why": (error.strerror or str(error)).rstrip("."),
                     "judged": getattr(error, "winerror", None) == needs.REFUSED}


class Writer:
    """One track's writer: an ffmpeg process, and its feeder where it has one.

    `tick` is the supervisor's look at it on each pass; the other methods build the commands
    and start and stop the processes. The capture module holds both writers and uses their
    attributes directly, so their names are part of that interface.
    """

    def __init__(self, name: str, prefix: str, cfg: dict, logfh) -> None:
        self.name = name
        self.prefix = prefix
        self.cfg = cfg
        self.logfh = logfh
        self.proc: subprocess.Popen | None = None
        self.feeder: subprocess.Popen | None = None
        self.capture = None
        self.lookout = Lookout()
        self.started_at = 0.0
        self.last_growth_at = 0.0
        self.last_seen_bytes = -1
        self.restarts = 0
        # When the present stretch without output began, or None while there is output.
        self.idle_since: float | None = None
        # Since when nothing was written although recording is allowed. Another start of the
        # writer does not change it, as it changes `last_growth_at`.
        self.silent_since: float | None = None
        self.next_start_at = 0.0
        # What the system says of a program that it did not start at the last try (`NotStarted`),
        # and how long after that the next one comes.
        self.refused: dict | None = None
        self.retry_seconds = 0.0
        self.ticked_at = 0.0                # when the last pass was over this writer
        self.segment_started_at = 0.0
        # Why the programs of the last start have ended, for what the log says of the next one
        # (`tick`). Empty while they run, and where nobody has said why.
        self.ended = ""
        # Whether the next pass is to give this writer new programs and with them a new file,
        # although the present one is not over: the capture module asks for it here.
        self.renew = False
        # The same for a new file alone. The recorder asks for it where the others in a call have
        # fallen silent (`Ring.listen`) and where somebody waits for the film
        # (`Ring.close_on_request`), and a feeder that can go on does.
        self.cut = False
        # The same where one side of the sound has ended in the present programs (`Ring.listen`).
        # They go on where the new ones begin no file (`_next_file`).
        self.tries = False
        # The programs of the next file while they have no picture for it and the present file goes
        # on, until when it does (`_next_file`), and what `started_at` and `segment_started_at`
        # are for them.
        self.ahead: tuple[subprocess.Popen, subprocess.Popen | None] | None = None
        self.goes_on_until = 0.0
        self.ahead_since = 0.0, 0.0
        # The encoder of the file before the present one, and its feeder. Both go on until that has
        # begun (`_next_file`).
        self.before: tuple[subprocess.Popen | None, subprocess.Popen | None] = None, None
        # Video only: the encoder this run has settled on (None until the first start), and
        # how many times in a row it ended soon after starting.
        self.encoder: str | None = None
        self.encoder_failures = 0
        # What the writer of the last closed segment cost.
        self.last_segment: dict | None = None
        # Whether this writer grabs the X display of the settings, as the video writer does
        # unless a capture module supplies its input, and the display's size when the present
        # grab started.
        self.grabs_display = name == "video"
        self.display_size_at_start: str | None = None
        # The encoders that were started and have not ended, the oldest first, each with the
        # name of its file. For one that cuts its files itself it is the earliest name that the
        # first of them can have, and so it is for a film until that is there (`_find_film`).
        self.encoders: list[tuple[subprocess.Popen, str]] = []
        # The encoder whose film is not there yet, with the files of the track that were there
        # when it was started.
        self.unnamed: tuple[subprocess.Popen, set[str]] | None = None
        # The files of the track that had a later name than its own when the present encoder was
        # started, with the time of their last write. The clock was set back since, and they are
        # none of its files, until it comes to such a name itself and writes in its place.
        self.from_before: dict[str, float] = {}

    # -- commands --------------------------------------------------------------------------

    def video_encoder(self) -> str:
        """The encoder of the X11 grab for the next start: `vaapi` or `libx264`.

        With the setting at `auto`, VA-API is tested once, at the first start, and the answer
        holds for the rest of the run. A fixed setting is used as given.
        """
        if self.encoder is None:
            choice = self.cfg.get("video_encoder", "libx264")
            if choice == "auto":
                choice = "vaapi" if vaapi_usable(self.cfg, self._x11_size) else "libx264"
                log(self.logfh, f"video: encoder {choice}" + (
                    "" if choice == "vaapi"
                    else f" (VA-API did not encode on {self.cfg.get('vaapi_device')})"))
            self.encoder = choice
        return self.encoder

    def _x11_size(self) -> str:
        """The size of the X11 grab as `WxH`, "" where nobody knows it: that of the display, or of
        the part of it that a capture module records."""
        if self.capture:
            return getattr(self.capture, "x11_size", lambda: "")()
        return display_size(self.cfg["display"], self.cfg.get("xauthority"))

    def report(self) -> dict:
        """What the status file says of this writer beyond its state: the cost of the last
        segment it closed and, for video, the encoder."""
        out: dict = {"last_segment": self.last_segment}
        if self.name == "video":
            out["encoder"] = self.encoder
        return out

    def _account_segment(self, proc) -> None:
        """Note the CPU time of a writer that is about to be stopped, against the time it ran.
        Read while the process is still there to ask about."""
        if proc is None:
            return
        cpu = process_cpu_seconds(proc.pid)
        wall = now() - self.segment_started_at
        if cpu is None or wall <= 0:
            return
        self.last_segment = {"cpu_seconds": round(cpu, 1), "wall_seconds": round(wall, 1),
                             "cores": round(cpu / wall, 3)}
        if self.name == "video":
            self.last_segment["encoder"] = self.encoder

    def over(self) -> None:
        """This writer has ended by itself, or one half of its pair has: note how, and end what is
        left of it. A capture module whose programs end for a reason of JobOS's own tells it in
        `why_over`."""
        ended = [f"{what} with status {process.poll()}"
                 for what, process in (("the feeder", self.feeder), ("ffmpeg", self.proc))
                 if process and process.poll() is not None]
        self._note_exit()
        why = getattr(self.capture, "why_over", lambda _writer: "")(self)
        self.stop(why or f"by itself, {' and '.join(ended)}")

    def _note_exit(self) -> None:
        """A writer ended by itself. Tell the capture module how its feeder ended, and count
        an early end of the VA-API encoder: three within 20 seconds of their start, in a row,
        switch this run to libx264, so that a fault of the GPU or its driver costs seconds of
        video and not the rest of the day."""
        if self.capture and self.feeder:
            self.capture.feeder_exit(self.feeder.poll(), self.name)
        if self.encoder != "vaapi":
            return
        if self.feeder and self.proc.poll() == 0:
            return      # the feeder ended, as when the display changes its size, and this with it
        if now() - self.started_at >= 20:
            self.encoder_failures = 0
            return
        self.encoder_failures += 1
        if self.encoder_failures >= 3:
            log(self.logfh, "video: the VA-API encoder ended within 20 s of its start three "
                            "times in a row; using libx264 for the rest of this run")
            self.encoder = "libx264"
            self.encoder_failures = 0

    def pattern(self) -> str:
        """This track's segments as a `strftime` pattern, for files that ffmpeg names itself."""
        return os.path.join(self.cfg["root"].replace("%", "%%"),
                            f"{self.prefix}-%Y%m%dT%H%M%S.mkv")

    def target(self) -> str:
        """The file of a writer that starts now: named by the track and the present second."""
        return os.path.join(self.cfg["root"], ring.segment_name(self.prefix, now()))

    def _segment_args(self) -> list[str]:
        """The output of a writer whose files ffmpeg cuts: right after the boundaries of the
        wall clock (`CUT_BEHIND_SECONDS`), each file starting at time zero, and written as
        promptly as a single file is."""
        return ["-f", "segment", "-segment_time", str(self.cfg["segment_seconds"]),
                "-segment_atclocktime", "1", "-segment_clocktime_offset", str(CUT_BEHIND_SECONDS),
                "-reset_timestamps", "1", "-strftime", "1",
                "-segment_format_options", "flush_packets=1:cluster_time_limit=1000",
                self.pattern()]

    def cut_by_ffmpeg(self) -> bool:
        """Whether this writer's programs go on from file to file, so that ffmpeg cuts them."""
        return bool(self.capture) and self.name in self.capture.lasting

    def feeder_goes_on(self) -> bool:
        """Whether this writer's feeder can go on with another encoder, which takes the end of its
        pipe over: the sound's where it lasts. On Windows an encoder is ended by the end of its
        feeder, and by nothing else (`_stop_pair`)."""
        return self.name == "audio" and self.cut_by_ffmpeg() and not WINDOWS

    def feeder_command(self) -> list[str] | None:
        """The process whose output the encoder reads, or None where ffmpeg reads the source
        itself."""
        return self.capture.feeder_command(self.name) if self.capture else None

    def _ffmpeg(self) -> list[str]:
        return [self.cfg["ffmpeg"], "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]

    def video_command(self, target: str | None = None) -> list[str]:
        """The video encoder's command. It writes `target`, or a film that ffmpeg names
        (`NAMED`), unless ffmpeg cuts this writer's files itself."""
        cfg = self.cfg
        out = [*NAMED, target or self.pattern()]
        given = self.capture.video_arguments() if self.capture else None
        self.grabs_display = not given
        if given:
            # The capture module supplies the input and its encoding, and names the encoder.
            self.encoder, arguments = given
            if self.cut_by_ffmpeg():
                out = self._segment_args()
            elif not {"-fps_mode", "-vsync"} & set(arguments):
                out = [*as_they_come(cfg["ffmpeg"]), *out]
            return self._ffmpeg() + arguments + out
        out = [*as_they_come(cfg["ffmpeg"]), *out]
        fps = cfg["fps"]
        gop = str(int(cfg["gop_seconds"] * fps))
        grab = ["-f", "x11grab", "-framerate", str(fps), "-draw_mouse", "1",
                "-use_wallclock_as_timestamps", "1", "-i", cfg["display"]]
        if self.video_encoder() == "vaapi":
            # Constant QP, no B-frames, and a fixed distance between keyframes that a change
            # of scene never moves.
            return (self._ffmpeg() + ["-vaapi_device", cfg["vaapi_device"]] + grab
                    + ["-vf", VAAPI_FILTERS, "-c:v", "h264_vaapi", "-rc_mode", "CQP",
                       "-qp", str(cfg["video_qp"]), "-bf", "0", "-g", gop] + out)
        # The scaling makes both dimensions even, which 4:2:0 H.264 needs. It codes the colors as
        # well, and by itself it would take BT.601 and not say so.
        return self._ffmpeg() + [*shared.SCREEN_COLORS, *grab] + [
            "-c:v", "libx264", "-preset", cfg["video_preset"], "-crf", str(cfg["video_crf"]),
            "-g", gop, "-keyint_min", gop, "-pix_fmt", "yuv420p", "-vf",
            "scale=trunc(iw/2)*2:trunc(ih/2)*2:out_color_matrix=bt709:out_range=tv",
            *shared.COLORS] + out

    def audio_command(self, target: str) -> list[str]:
        """The audio encoder's command: the two sides as two mono Opus streams of one file,
        each titled with its side. It writes `target`, unless ffmpeg cuts this writer's files
        itself."""
        cfg = self.cfg
        out = self._segment_args() if self.cut_by_ffmpeg() else [*FLUSHED, target]
        if self.capture:
            inputs = self.capture.audio_inputs()
            far, near = self.capture.audio_maps
        else:
            # Both inputs are stamped with the wall clock, the clock the files are named by, and
            # the file begins with whichever is there first.
            pulse = ["-f", "pulse", "-use_wallclock_as_timestamps", "1", "-i"]
            inputs = ["-copyts", *pulse, cfg["far_source"], *pulse, cfg["near_source"],
                      "-avoid_negative_ts", "make_zero"]
            far, near = "0:a", "1:a"
        return self._ffmpeg() + inputs + [
            "-map", far, "-map", near,
            "-c:a", "libopus", "-b:a", cfg["audio_bitrate"], "-application", "audio", "-ac", "1",
            "-metadata:s:a:0", "title=far", "-metadata:s:a:1", "title=near",
            *lets_sound_wait(cfg["ffmpeg"]), *out]

    def _env(self) -> dict:
        """The environment of this writer's processes."""
        cfg = self.cfg
        # ffmpeg names the files it cuts in its local time zone, and segment names are UTC.
        env = helper_environment(dict(os.environ, TZ="UTC"))
        if self.capture:
            self.capture.set_environment(env)
        else:
            env["DISPLAY"] = cfg["display"]
            if cfg.get("xauthority"):
                env["XAUTHORITY"] = cfg["xauthority"]
        return env

    # -- processes -------------------------------------------------------------------------

    def start(self, feeder: subprocess.Popen | None = None) -> None:
        """Start the programs of a new file (`_start`).

        Where the system does not start one of them, this writer is over, and `refused` says why.
        What runs of the pair is ended, and the next pass that may (`next_start_at`) tries both
        again, each time after twice as long. Windows refuses a new ffmpeg until it knows it, and
        while an update replaces ffmpeg there is none."""
        if self.refused:        # an update can have brought it to another place
            self.cfg["ffmpeg"] = programs.find(self.cfg["named_ffmpeg"]) or self.cfg["ffmpeg"]
        ended = self.ended
        try:
            self._start(feeder)
        except NotStarted as error:
            self._end(None, self.feeder)
            self.proc = self.feeder = None
            file, why = error.said["file"], error.said["why"]
            self.ended = ended or f"{file} did not start for the next file"
            if error.said != self.refused:
                log(self.logfh, f"{self.name}: {file} cannot be started: {why}. It is tried again "
                                "until it starts")
            self.retry_seconds = min(LONGEST_WAIT_SECONDS, 2 * self.retry_seconds if self.refused
                                     else self.cfg["idle_retry_seconds"])
            self.next_start_at = now() + self.retry_seconds
            self.refused, self.idle_since = error.said, self.idle_since or now()
        else:
            self.refused = None

    def _run(self, command: list[str], **how) -> subprocess.Popen:
        """Start one of this writer's programs. Raises `NotStarted`."""
        try:
            return subprocess.Popen(command, **how, **child(self.name))
        except OSError as error:
            raise NotStarted(command[0], error) from error

    def _start(self, feeder: subprocess.Popen | None) -> None:
        """Start the encoder on a new file, and before it the feeder if this writer has one, or
        with the `feeder` of the encoder before it, which goes on."""
        self.renew = self.cut = False
        self.ended = ""
        names = self.names_its_film()
        if names:
            self._await_a_name()
        there = set(self._track()) if names else set()
        target = self.target()
        self.from_before = {os.path.basename(path): mtime
                            for path, _size, mtime in segments(self.cfg["root"], self.prefix)
                            if os.path.basename(path) > os.path.basename(target)}
        command = self.video_command() if self.name == "video" else self.audio_command(target)
        feed = None if feeder else self.feeder_command()
        self.feeder = feeder
        if feed:
            env = self._env()
            if names:
                # It ends by itself then, because this recorder can have no turn at that moment.
                env[shared.FILM_ENDS] = str(
                    ring.period_end(int(now()) + NAMED_WITHIN_SECONDS) + GOES_ON_SECONDS)
            self.feeder = self._run(
                feed, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=self.logfh, env=env)
            self.lookout.feeders.append(self.feeder)
        try:
            self.proc = self._run(
                command, stdin=self.feeder.stdout if self.feeder else subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=self._env())
            self.encoders.append((self.proc, os.path.basename(target)))
            self.unnamed = (self.proc, there) if names else None
        finally:
            if self.feeder and not self.feeder_goes_on():
                # The pipe is the encoder's now. Without a copy here, a feeder whose encoder
                # has died fails at its next write and ends as well. With one it waits at that
                # write until the next pass ends it.
                self.feeder.stdout.close()
        self.segment_started_at = now()
        if self.grabs_display:
            self.display_size_at_start = display_size(self.cfg["display"],
                                                      self.cfg.get("xauthority"))
        self.started_at = now()
        self.last_growth_at = self.started_at
        self.last_seen_bytes = self.output_bytes()
        self.restarts += 1

    def stop(self, why: str = "", others: Iterable["Writer"] = ()) -> None:
        """End this writer's processes so that its file is closed properly, and those of `others`
        in the same time. `why` is the reason that the log names at the next start, unless there is
        an earlier one (`ended`).

        Whoever ends both writers does it in one call. An encoder can take seconds to close its
        film, on a slow computer or a busy disk, and what the other one recorded meanwhile would
        come after a pause or a lock."""
        others = tuple(others)
        self._end_what_runs(others)
        for writer in (self, *others):
            writer.proc = writer.feeder = None
            writer.ended = writer.ended or why

    def _end_what_runs(self, others: Iterable["Writer"] = ()) -> None:
        """End what still runs of the programs of this writer and of those of its next file, and
        in the same time the same of `others`."""
        programs = []
        for writer in (self, *others):
            ahead, writer.ahead = writer.ahead, None
            programs += writer.proc, writer.feeder, *(ahead or ())
        self._end(*programs)

    def tell_to_end(self) -> None:
        """Tell the programs of this writer to end, and wait for none. Those of the file before are
        told as well, because they still run while the present one begins."""
        self._tell((self.proc, self.before[0]), (self.feeder, self.before[1]))

    told: weakref.WeakSet = weakref.WeakSet()
    """The programs that were told to end. ffmpeg takes a second interrupt for the order to break
    off, and its file would lack its end."""

    @classmethod
    def _tell(cls, encoders, feeders) -> None:
        """Tell these programs to end, each in its own way (`_stop_pair`) and once."""
        for process in feeders if WINDOWS else (*encoders, *feeders):
            if process is None or process in cls.told or shared.said(process) is not None:
                continue
            cls.told.add(process)
            if WINDOWS:     # what reads the screen for this feeder ends with it
                from jobos.client.recorder import windows
                windows.last_turn_behind(process)
            try:
                process.send_signal(signal.SIGINT if process in encoders else signal.SIGTERM)
            except OSError:
                pass

    def _end(self, *programs) -> None:
        """End these programs (`_stop_pair`), and look out for a lock of the screen meanwhile."""
        self._stop_pair(*programs, meanwhile=self.lookout.look)

    @staticmethod
    def _stop_pair(*programs, meanwhile: Callable[[], None] = lambda: None) -> None:
        """End an encoder and its feeder so that the file is closed properly. More such pairs can
        follow, as those of the next file and of the other writer, and end in the same time.

        Each encoder is interrupted, which makes ffmpeg write the file's trailer, and each
        feeder is terminated, before one of them is waited for. What still runs after five seconds
        is killed. A killed process is gone a moment later and not at once, so its end is waited
        for, for three seconds at most: the caller goes on as if nothing wrote the file any more.
        Windows has no signal that ffmpeg would take so: there only the feeder is ended, and the
        encoder writes the trailer when its input ends with it.

        A feeder that has said that it is about to end (`shared.tell`) counts as one that has ended.
        It finishes its files, which can take longer than all of that on a busy disk, and a signal
        would leave one half written.

        The five seconds are counted in waits and read from no clock. A computer can go to
        sleep while an encoder ends, for one because its screen locks right before, which ends
        the encoders. No program runs then, and the wall clock goes on: on waking the five
        seconds would be over, and the encoder killed before it had written the trailer.
        Whether another clock goes on as well differs from system to system. A wait in which
        the computer slept counts as one wait on each. `meanwhile` is called after each of them.
        """
        encoders, feeders = programs[::2], programs[1::2]
        Writer._tell(encoders, feeders)
        waits = round(STOP_SECONDS / STOP_LOOK)
        for process in (*encoders, *feeders):
            if process is None:
                continue
            while shared.said(process) is None and waits > 0:
                time.sleep(STOP_LOOK)
                waits -= 1
                meanwhile()
            if shared.said(process) is None:
                try:
                    process.kill()
                    process.wait(timeout=3)
                except (OSError, subprocess.TimeoutExpired):
                    pass
        for feeder in feeders:
            if feeder is not None and feeder.stdout is not None and not feeder.stdout.closed:
                feeder.stdout.close()       # it was kept for the next encoder (`start`)

    def roll_due(self, listing: Listing | None = None) -> bool:
        """Whether this writer is to begin a file with new programs: `renew` or `cut` asks for it,
        or the wall clock has passed a period's boundary since the file was opened. A film without
        a picture so far is not open: it gets its name with the first one. ffmpeg cuts the files of
        a writer that lasts on the same boundaries, so there it is only where that cut has not been
        made."""
        if not self.alive():
            return False
        if self.renew or self.cut or self.tries:
            return True
        if self.cut_by_ffmpeg():
            return self.name == "audio" and self.cut_missed(listing)
        if self.ahead:
            return False        # the next film has its programs already
        period = self.cfg["segment_seconds"]
        began = self.began(listing) if self.names_its_film() else self.segment_started_at
        return began is not None and int(now() // period) != int(began // period)

    def cut_missed(self, listing: Listing | None = None) -> bool:
        """Whether an ffmpeg that cuts the files of the sound still writes one of an earlier
        period, `NEAR_A_CUT_SECONDS` after the boundary.

        It makes the cut with the first packet of its first stream after the boundary. None comes
        any more where that input has ended, as with a device that is gone. And where the computer
        has slept, ffmpeg sees that a boundary has passed only if the present period is less far
        on than the one was in which it fell asleep. What it would go on to write is beyond the
        end that a file of that name can have.
        """
        t, period = now(), self.cfg["segment_seconds"]
        # The pass has read the ring before the film's turn, and that can take longer than the cut
        # may on a slow computer. So the ring is read again before a cut is called missed.
        return t % period > NEAR_A_CUT_SECONDS and all(
            (began := self.began(read)) is not None and began < t // period * period
            for read in (listing, None))

    def began(self, listing: Listing | None = None) -> int | None:
        """The second in the name of the file that this writer has open, None where it has none."""
        name = self.writing(listing or Listing(self.cfg["root"], [self.prefix]))
        if self.names_its_film():
            # An older encoder that could not be ended can still have its film open.
            name = None if self._waits(self.proc) else dict(self.encoders).get(self.proc)
        return ring.parse_name(name)[1] if name else None

    def may_overlap(self, listing: Listing | None = None) -> bool:
        """Whether the next encoder may begin its file while this one still writes.

        An encoder that writes one file has its name already, so it may; and where ffmpeg names
        that file, it may once it is there. An encoder that cuts its files itself names them itself,
        by the second in which it begins each. The next one may be started beside it only where the
        two cannot begin a file in the same second: this one has made its cut for the present
        period, in an earlier second, and the next cut is more than `NEAR_A_CUT_SECONDS` away.
        """
        if not self.cut_by_ffmpeg():
            return not self.names_its_film() or self.began(listing) is not None
        t, period, began = now(), self.cfg["segment_seconds"], self.began(listing)
        return (began is not None and t // period * period <= began < int(t)
                and period - t % period > NEAR_A_CUT_SECONDS)

    def alive(self) -> bool:
        """Whether the encoder runs and, where this writer has one, the feeder as well."""
        if self.proc is None or self.proc.poll() is not None:
            return False
        if self.feeder is not None and self.feeder.poll() is not None:
            return False
        return True

    def has_ended(self) -> bool:
        """Whether its programs have ended by themselves and no pass has seen to it so far. A writer
        that was started less than `PASS_SECONDS` ago is left out. Where its programs cannot run,
        the passes would otherwise come one after the other and start them each time."""
        return (self.proc is not None and not self.alive()
                and not 0 <= now() - self.started_at < PASS_SECONDS)

    def stopped(self) -> bool:
        """Whether the person has paused recording by now, or this pass has seen a lock of the
        screen (`Lookout`). Asked before anything is started. Without a capture module a pause ends
        no writer (`Ring.run`), so it keeps none from starting either."""
        self.lookout.look()
        return bool(self.capture) and (self.lookout.locked or person_paused(self.cfg))

    def own(self, listing: Listing) -> list[tuple[str, int, float]]:
        """The files of this track as `listing` has them, without those from before the clock was
        set back (`from_before`)."""
        return [entry for entry in listing.segments(self.prefix)
                if self.from_before.get(os.path.basename(entry[0])) != entry[2]]

    def output_bytes(self, listing: Listing | None = None) -> int:
        """The size of this track's two newest segments together, or -1 when it has none.

        A change of this number between two passes is the writer's sign of life. Two files
        are counted so that a cut needs no special case: whichever of the two was written
        last at that moment, their sum has changed. Without `listing`, the pass's shared read
        of the ring, the directory is read here.
        """
        found = self.own(listing or Listing(self.cfg["root"], (self.prefix,)))
        if not found:
            return -1
        return sum(size for _path, size, _mtime in found[-2:])

    def writing(self, listing: Listing) -> str | None:
        """The name of the file of this track that an encoder has open, None where none has one.
        The uploader goes by it: whatever began before that file is finished, and that file is
        not (`jobos.ring.closed`). A film without a picture so far stands there by the second in
        which its encoder was started.

        At a change of files two encoders run, and the file is that of the older one until it
        has ended, also where it could not be ended in time (`_stop_pair`). Where ffmpeg cuts the
        files, it ends one before it opens the next, so the newest that this encoder has begun is
        the open one: the newest of the track, or of those before the first that the next encoder
        can have begun. `listing` is the pass's read of the ring.
        """
        self.encoders = [one for one in self.encoders if one[0].poll() is None]
        begun = [os.path.basename(path) for path, *_ in self.own(listing)]
        self._find_film(begun)
        if not self.encoders:
            return None
        (_encoder, name), later = self.encoders[0], self.encoders[1:2]
        if self.cut_by_ffmpeg():
            return max((one for one in begun if one >= name
                        and all(one < next_name for _encoder, next_name in later)), default=None)
        return name

    def begun(self) -> bool:
        """Whether the encoder that was started last has a file in the ring by now."""
        if not self.encoders:
            return False
        encoder, name = self.encoders[-1]
        there = self._track()
        if self.names_its_film():
            self._find_film(there)
            return not self._waits(encoder)
        return any(one >= name and one not in self.from_before for one in there)

    def names_its_film(self) -> bool:
        """Whether each encoder of this writer writes one film and names it itself (`NAMED`)."""
        return self.name == "video" and not self.cut_by_ffmpeg()

    def _track(self) -> list[str]:
        """The names of this track's files as they are in the ring now."""
        try:
            names = files.names(self.cfg["root"])
        except OSError:
            return []
        return [name for name in names
                if name.startswith(f"{self.prefix}-") and ring.parse_name(name)]

    def _waits(self, encoder: subprocess.Popen | None) -> bool:
        """Whether that encoder has no film so far, as the last look has found (`_find_film`)."""
        return bool(self.unnamed) and self.unnamed[0] is encoder

    def _find_film(self, there: list[str]) -> None:
        """Take the name of a film that is not known so far (`unnamed`) from the names of this track
        that are `there`. It is the one that was not there before its encoder was started, because
        nothing else writes films into the ring. That holds also where the clock was set back and
        the ring has files that are named by a later second. It has to be there now as well: `there`
        can be from before that start, and the upload loop has removed one since."""
        found = {name for name in set(there) - self.unnamed[1]
                 if os.path.exists(os.path.join(self.cfg["root"], name))} if self.unnamed else None
        if found:
            encoder, self.unnamed = self.unnamed[0], None
            self.encoders = [(one, min(found) if one is encoder else name)
                             for one, name in self.encoders]

    def _await_a_name(self) -> None:
        """Wait until no file of this track has the name of the present second, for a second at the
        most: the film that begins now could begin in this second still and would replace it."""
        for _ in range(20):
            if not os.path.exists(self.target()):
                return
            time.sleep(0.05)
            self.lookout.look()

    def await_file(self) -> None:
        """Wait until the encoder that was started last has begun its file, for `BEGINS_SECONDS`
        at the most. One that has ended begins none."""
        for _ in range(20 * BEGINS_SECONDS):
            if self.begun() or not self.alive():
                return
            time.sleep(0.05)
            self.lookout.look()

    # -- supervision -----------------------------------------------------------------------

    def _state(self, state: str, alive: bool | None = None) -> dict:
        return {"state": state, "alive": self.alive() if alive is None else alive,
                "restarts": self.restarts, "started_at": self.started_at,
                "idle_since": self.idle_since, "silent_since": self.silent_since,
                "last_growth_at": self.last_growth_at,
                "newest_bytes": self.last_seen_bytes,
                **({"refused": self.refused} if self.refused else {})}

    def _next_file(self, listing: Listing | None) -> None:
        """Begin a new file, and end what writes the present one.

        The new programs begin their file before the old ones are ended (`await_file`): closing
        first would lose all of the time that new programs take to start. So the two files overlap,
        by less than a second as a rule, and a reader joins them there. Where the new programs have
        no picture after that wait, the film goes on in the old ones until they have one
        (`_may_go_on_until`, `_go_over`). Some of the source is in neither file where they take
        longer than that, and where only one program at a time can read it. A module whose source is
        like that names its writers in `lasting`.
        """
        self._give_up_the_next()
        proc, feeder = self.proc, self.feeder
        tries, self.tries = self.tries and not self.renew, False
        self._account_segment(proc)
        self.encoder_failures = 0       # this one ran until now
        if self.cut_by_ffmpeg() and not self.cut and not tries:
            log(self.logfh, f"{self.name}: a new file with new programs, because "
                            + ("they are asked for" if self.renew else
                               "ffmpeg has not begun one for this period"))
        if feeder and self.cut and not self.renew and self.feeder_goes_on():
            # Two encoders that read one pipe would each get a part of what comes, so this one ends
            # first. What the feeder delivers meanwhile waits in the pipe. Where the feeder has
            # ended by then, this writer is over, which `tick` finds. After a lock or a pause that
            # has come in that wait, the next file would have a name from behind it.
            self._end(proc, None)
            if feeder.poll() is None and not self.stopped():
                self.start(feeder)
                if not self.refused:
                    self.restarts -= 1      # a new file is not a restart
            return
        overlap = self.may_overlap(listing)
        until = self._may_go_on_until(listing) if overlap else 0.0
        if not overlap:
            self._end(proc, feeder)
        if self.stopped():      # a wait up to here can have seen a lock
            self._heard_of_its_end(feeder)
            return
        since = self.started_at, self.segment_started_at
        self.start()
        if self.refused:
            if overlap:         # the present file is over as well
                self._end(proc, feeder)
            self._heard_of_its_end(feeder)
            return
        self.restarts -= 1
        if overlap:
            self.before = proc, feeder
            self.await_file()
            if until > now() and not self.begun():
                self.ahead = self.proc, self.feeder
                self.ahead_since = self.started_at, self.segment_started_at
                self.proc, self.feeder = proc, feeder
                self.started_at, self.segment_started_at = since
                if self.goes_on_until != until:
                    self.goes_on_until = until
                    log(self.logfh, f"{self.name}: the next file has no picture yet; this one goes "
                                    f"on for up to {round(until - now())} s")
                return
            if tries and not self.begun():
                # ffmpeg begins no file before it has something of each side. Where the source of
                # one gives nothing, the present programs still have the other side.
                self._end(self.proc, self.feeder)
                self.proc, self.feeder = proc, feeder
                self.started_at, self.segment_started_at = since
                return
            self._end(proc, feeder)
        self._heard_of_its_end(feeder)

    def _may_go_on_until(self, listing: Listing | None) -> float:
        """Until when the present file may go on while the next one has no picture. A moment that is
        past says that it ends after the short wait all the same.

        A film may go on for as long as the server looks for pictures of it (`GOES_ON_SECONDS`).
        Where ffmpeg cuts the films, it waits only for a cut that is asked for: a desktop can give a
        new reader of the screen its first picture only when something on it changes, and its module
        says by `first_picture_seconds` for how long that may be. Nothing waits where other programs
        are asked for: what the person has just asked to leave out is not recorded for longer."""
        if self.name != "video" or self.renew:
            return 0.0
        if self.names_its_film():
            return ring.period_end(self.began(listing)) + GOES_ON_SECONDS
        if self.goes_on_until > now():
            return self.goes_on_until       # programs that are started again begin no new wait
        return now() + getattr(self.capture, "first_picture_seconds", 0)

    def _heard_of_its_end(self, feeder: subprocess.Popen | None) -> None:
        # The old feeder can tell only now that the person has stopped the recording, where the
        # module names codes for that (`stop_codes`). No module is told of any other end here. A
        # feeder that was killed because it did not end has said nothing.
        code = feeder.poll() if feeder else None
        if code in getattr(self.capture, "stop_codes", ()):
            self.capture.feeder_exit(code, self.name)

    def _runs_ahead(self) -> bool:
        """Whether the programs of the next file (`ahead`) run."""
        return bool(self.ahead) and all(one is None or one.poll() is None for one in self.ahead)

    def goes_over(self) -> bool:
        """Whether the next pass goes over to them: they have begun it, or the present film has gone
        on for as long as it can be found (`GOES_ON_SECONDS`)."""
        return bool(self.ahead) and (self._runs_ahead() and self.begun() or (
            not self.cut_by_ffmpeg() and now() >= self.goes_on_until))

    def _go_over(self) -> None:
        """Go over to the programs of the next file (`ahead`) once it is time (`goes_over`), and end
        those of the present one. They are given up once they have had long enough, and close to the
        end of the period: that closes the file as well, and where ffmpeg does it, both could begin
        one in that second.

        Where one of them has ended, they are started again: a feeder can give itself less time for
        its first picture. The module hears how they ended, so that it can try another way. It does
        not where its programs last: it would open its source anew, from which the present ones
        still read."""
        t, period = now(), self.cfg["segment_seconds"]
        if self.goes_over():
            proc, feeder = self.proc, self.feeder
            self._take_the_next()
            self._end(proc, feeder)
            self._heard_of_its_end(feeder)
            # The wait is over, so another cut has one of its own. One that was asked for meanwhile
            # is done: the film that was to be closed is closed.
            self.goes_on_until, self.cut = 0.0, False
        elif t >= self.goes_on_until or period - t % period <= NEAR_A_CUT_SECONDS:
            self._give_up_the_next()
        elif not self._runs_ahead():
            if not self.cut_by_ffmpeg():
                present = self.proc, self.feeder, self.started_at, self.segment_started_at
                self._take_the_next()
                self.over()
                log(self.logfh, f"{self.name}: the programs of the next file have ended "
                                f"({self.ended}), and are started again")
                self.proc, self.feeder, self.started_at, self.segment_started_at = present
            self.cut = True

    def _take_the_next(self) -> None:
        """Have the programs of the next file (`ahead`) as those of this writer."""
        (self.proc, self.feeder), self.ahead = self.ahead, None
        self.started_at, self.segment_started_at = self.ahead_since

    def _give_up_the_next(self) -> None:
        ahead, self.ahead = self.ahead, None
        if ahead:
            self._end(*ahead)

    def _set_back(self, t: float) -> None:
        """The clock was set back to `t` since the last pass, and no moment that was noted before
        fits any more. A wait for one would last for as long as the step is, with nothing recorded
        meanwhile, so each is over. What is counted from one is counted from now on."""
        self.next_start_at = self.goes_on_until = 0.0
        self.last_growth_at = min(self.last_growth_at, t)
        self.silent_since, self.idle_since = (
            None if since is None else min(since, t)
            for since in (self.silent_since, self.idle_since))

    def tick(self, have_signal: bool, listing: Listing | None = None) -> dict:
        """One pass over this writer; returns its part of the status file.

        Without a signal the writer is stopped if it runs, and not started. Nor is anything started
        once the person has paused recording, also where that was after the recorder had looked at
        the pause in this pass. A capture module makes that pause where a feeder tells of the
        person's stop, and one can tell of it in either writer's turn. What still runs then is ended
        by the recorder, which looks once more after the turns (`Ring.run`). After a lock of the
        screen nothing is started either (`Lookout`).
        """
        cfg = self.cfg
        t = now()
        if t < self.ticked_at:
            self._set_back(t)
        self.ticked_at = t
        state = "running"
        if not have_signal:
            if self.alive():
                log(self.logfh, f"{self.name}: no signal; stopping the writer")
                self.stop()
            else:
                # Where one has ended by itself, `over` tells of it once there is a signal again.
                self._end_what_runs()
            if self.idle_since is None:
                self.idle_since = t
            self.silent_since = None
            return self._state("no_signal", alive=False)
        if self.stopped():
            return self._state("waiting")
        if self.ahead:
            self._go_over()
            if self.stopped():      # an end was the person's word
                return self._state("waiting")
        if self.roll_due(listing):
            self._next_file(listing)
            if self.stopped():
                return self._state("waiting")
        self.silent_since = self.silent_since or t      # until its file is seen to grow
        if not self.alive():
            if self.proc is not None:
                self.over()
                if self.stopped():      # that end was the person's word
                    return self._state("waiting")
            if t >= self.next_start_at:
                was_idle, ended = self.idle_since, self.ended
                self.start()
                if self.refused:
                    return self._state("waiting")
                log(self.logfh, f"{self.name}: started (start {self.restarts})"
                                + (f" after {int(t - was_idle)} s without a signal or output"
                                   if was_idle else "")
                                + (f". Start {self.restarts - 1} had ended: {ended}"
                                   if ended and self.restarts > 1 else ""))
            else:
                state = "waiting"
        else:
            if self.grabs_display and t - self.started_at > 30:
                size = display_size(cfg["display"], cfg.get("xauthority"))
                known = self.display_size_at_start
                if size and known is not None and size != known:
                    # x11grab keeps the size it started with and would record a cropped or
                    # padded picture. A new grab opens the next file at the new size.
                    log(self.logfh, f"video: the display changed from {known} to {size}; "
                                    f"starting a new grab")
                    self._account_segment(self.proc)
                    self.stop()
                    self.start()
                    if self.refused:
                        return self._state("waiting")
                    self.restarts -= 1
                    return dict(self._state("running"), idle_since=None)
            size_now = self.output_bytes(listing)
            if size_now != self.last_seen_bytes:
                self.last_seen_bytes = size_now
                self.last_growth_at = t
                self.silent_since = None
                if self.idle_since is not None:
                    log(self.logfh, f"{self.name}: output again after "
                                    f"{int(t - self.idle_since)} s without any")
                    self.idle_since = None
            elif t - self.last_growth_at > cfg["stall_seconds"]:
                if self.idle_since is None:
                    self.idle_since = self.last_growth_at
                    log(self.logfh, f"{self.name}: no output for {cfg['stall_seconds']} s; "
                                    f"restarting the writer")
                self.stop(f"no output for {cfg['stall_seconds']} s")
                self.next_start_at = t + cfg["idle_retry_seconds"]
                state = "idle"
        if state == "running" and self.idle_since is not None:
            state = "idle"
        return self._state(state)


def ring_writers(cfg: dict, logfh) -> list[Writer]:
    """The writers of a ring: video first, then audio."""
    return [Writer("video", ring.VIDEO, cfg, logfh), Writer("audio", ring.AUDIO, cfg, logfh)]


def capture_module():
    """The capture module of this system."""
    name = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    return importlib.import_module(f"jobos.client.recorder.{name}")


def capture_for(cfg: dict, writers: list[Writer]):
    """The object of the capture module that the setting `capture` chooses, made for these
    writers; None for `none`. Raises `modules.Unusable` where the setting names a module that
    is not there or cannot be used."""
    if cfg.get("capture") == modules.NONE:
        return None
    if cfg.get("capture") == modules.AUTO:
        return capture_module().Capture(cfg, writers, _die_with_parent)
    return modules.make(cfg, writers, _die_with_parent)


# -- the supervisor ------------------------------------------------------------------------

class Ring:
    """The supervisor of one ring: its writers, its size and its status file.

    A ring that the person's settings name (`load_config`) can be on a volume that is not attached.
    Its directory is then not made: it would be on another disk, where nobody finds the recordings
    once the volume is back, and a deletion would take the empty directory for the ring. While it is
    not there, nothing is recorded, and the lock and the status are in the default ring. Each pass
    looks again, because a volume can also go while it is recorded on (`follow`).
    """

    def __init__(self, cfg: dict) -> None:
        self.cfg = cfg
        # Has the uploader make its next pass now (`ask`). `jobos client run`, which runs one
        # beside the recorder, sets it.
        self.wake: Callable[[], None] = lambda: None
        # The settings file, which is read again for one of the settings (`see_to_the_screens`),
        # and that file as the last pass has met it. Whoever starts the recorder names it.
        self.settings: str | os.PathLike | None = None
        self.settings_met: tuple[int, int, int] | None = None
        self.several_noted = False      # whether it is noted that several screens are recorded
        self.at = self.place()
        if self.away() and Path(os.path.abspath(cfg["log_path"])).is_relative_to(
                os.path.abspath(cfg["root"])):
            # For as long as this recorder runs, so that its log is in one place.
            cfg["log_path"] = os.path.join(self.at, "recorder.log")
        for directory in (self.at, os.path.dirname(os.path.abspath(cfg["log_path"]))):
            _make_private(directory)
        # First of all, so that a recorder which finds another one at work ends without
        # having opened the log, loaded a capture module or written a status.
        self.lock = claim(self.at)
        remove_leftovers(cfg)
        remove_left_status(cfg)
        own_files.close_ring(cfg["root"], cfg["state_dir"])
        self.logfh = open(cfg["log_path"], "a", encoding="utf-8")
        # Every command line starts the ffmpeg that was found, which the system need not
        # find by the name in the settings (see `jobos.programs`). The capture module and
        # the writers share these settings.
        cfg["named_ffmpeg"] = cfg["ffmpeg"]
        cfg["ffmpeg"] = programs.find(cfg["ffmpeg"]) or cfg["ffmpeg"]
        self.writers = ring_writers(cfg, self.logfh)
        try:
            self.capture = capture_for(cfg, self.writers)
        except BaseException:
            # Nothing records into this ring, so nothing may go on claiming it: whoever holds
            # the error holds this object too.
            self.logfh.close()
            self.lock.close()
            raise
        self.lookout = Lookout(self.is_over, self.writers[1].tell_to_end)
        for writer in self.writers:
            writer.capture, writer.lookout = self.capture, self.lookout
        # The kind of source is for the module to say, whatever the settings file holds. Like
        # the sentences in the status it is the class's, whose form was checked (`modules`).
        cfg["profile"] = getattr(type(self.capture), "profile", PROFILE)
        self.stop_flag = False
        self.failed = False     # it ends because something in its program does not go on
        self.signal_text: str | None = None
        # The word for the gate where the last pass recorded nothing although the capture
        # module allowed it (`allowed`), "" where the module's own word stands.
        self.overruled = ""
        # Whether the disk of the ring has too little room for recording (`see_to_the_room`).
        self.disk_full = False
        # Why the list of what is left out is not what it should be, as the log has it, and what
        # a person is told where there is none in force either.
        self.list_trouble = self.no_list = ""
        self.started_at = now()
        # With the process's number in the status, what `jobos client stop` knows it by.
        self.started = process_start(os.getpid())
        # For the status: the JobOS that this process has loaded. Asked once, because the
        # answer is slow to read, and because after an update it is that of another JobOS.
        self.jobos = about.version()
        self.deleted = 0
        self.deleted_bytes = 0
        self.listening = Listening(cfg["segment_seconds"], keeps=True)
        self.calls = Calls()
        self.looked_at = 0.0                # when the module was last asked who uses the sound
        self.tried = "", 0.0                # the last file that had lost a side of the sound, and
        #                                     when another ffmpeg was tried for it (`listen`)
        self.sound: str | None = None       # the last file of the sound that was begun
        # The request to close the film that waits: its word, the film that is to be closed once
        # that has a picture, and since when it has one (`close_on_request`).
        self.requested: tuple[str, str | None, float] = ("", None, 0.0)
        self.request_done = ""              # the word of the last one that waits no longer
        self.closed_early: str | None = None        # its film, which nobody has sent yet (`ask`)
        # The files that are open, by the last pass, and those that were since the last `write_out`,
        # with the moment of that and the thread that does it.
        self.open_files: set[str] = set()
        self.unwritten: set[str] = set()
        self.written_out_at = 0.0
        self.writing_out: threading.Thread | None = None
        self.notes = Notes()                    # writes the status
        self.refused = False                    # whether the disk has refused the last one

    def place(self) -> str:
        """The directory for the lock and the status at this moment, which is where
        `pairing.recorder_dir` looks for them: the ring, or the default one while the ring that the
        settings name is not there."""
        root, default = self.cfg["root"], self.cfg.get("default_root")
        return default if default and not os.path.isdir(root) else root

    def away(self) -> bool:
        """Whether this recorder waits for its ring, as the last look has found."""
        return self.at != self.cfg["root"]

    def follow(self) -> None:
        """Take the lock and the status to where the ring has gone, or to where it is again.

        The writers of a ring that is gone are ended here, because `tick` takes a writer that has
        lost one of its two processes for one that has ended. In a ring that is there again, another
        recorder can be at work by now: this one then ends as at a start.
        """
        place = self.place()
        if place == self.at:
            return
        waits = place != self.cfg["root"]
        if waits:
            self.stop_writers()
            _make_private(place)
        lock = claim(place)
        with contextlib.suppress(OSError):      # the disk that it was on is gone
            self.lock.close()
        if not waits:
            # Nothing waits any more. The status that says so can still be under way.
            left = os.path.join(self.at, "status.json")
            self.notes.lay(left=lambda: files.remove(left))
            remove_leftovers(self.cfg)
            own_files.close_ring(place, self.cfg["state_dir"])
        self.at, self.lock = place, lock
        log(self.logfh, f"the ring is {'gone' if waits else 'there'}: {self.cfg['root']}")

    def note(self) -> None:
        """Keep the note of the ring that this recorder has claimed, and of the one that it was
        started for (`pairing.noted`). By it the commands find the recorder also once the settings
        name another ring (`pairing.recorder_dir`, `pairing.recorder_root`).

        The note of another recorder that runs is left. That one was started before the settings
        were changed, and nothing else leads to it. This one makes its own once that one has ended,
        and is found by the settings until then. A note that cannot be written is tried again in
        the next pass.
        """
        path = self.cfg.get("note_path")
        if not path:
            return
        mine = {"ring": os.path.abspath(self.at), "root": os.path.abspath(self.cfg["root"])}
        found = pairing.noted(path)
        ring = found.get("ring")
        if found == mine or ring is not None and pairing.is_claimed(ring) and (
                os.path.realpath(ring) != os.path.realpath(self.at)):   # that lock is this one's
            return
        with contextlib.suppress(OSError):
            files.write_json(path, mine)

    def forget(self) -> None:
        """Remove the note of this recorder, which ends."""
        path = self.cfg.get("note_path")
        if path and pairing.noted(path).get("ring") == os.path.abspath(self.at):
            with contextlib.suppress(OSError):
                files.remove(path)

    def signal(self, *_args) -> None:
        """The handler of the signals that end the recorder: the present pass is the last."""
        self.stop_flag = True

    def listing(self) -> Listing:
        return Listing(self.cfg["root"], [writer.prefix for writer in self.writers])

    def see_to_the_room(self) -> None:
        """Look whether the disk of the ring has the room that is to stay free on it. While it has
        not, nothing is recorded (`allowed`), because a recording would take what the person's
        other programs need. It goes on once `MORE_ROOM` is free beside that.

        No segment is deleted for it, sent or not. Where something else fills the disk, each one
        that goes would bring the room back for a moment, until none is left. What the server takes
        leaves the ring all the same.

        Where the system does not say how much is free, the last answer stands."""
        least, free = self.cfg["min_free_bytes"], disk_free(self.cfg["root"])
        if free is None:
            return
        full = free < least + (MORE_ROOM if self.disk_full else 0)
        if full != self.disk_full:
            log(self.logfh, f"the disk of the ring has less than {least} bytes free, so nothing is "
                            f"recorded until it has {least + MORE_ROOM}" if full
                            else "the disk of the ring has room again")
        self.disk_full = full

    def prune(self, listing: Listing | None = None) -> None:
        """Delete the oldest segments until the ring is within its size limit.

        The oldest goes first whichever track it belongs to, so that picture and sound cover
        the same stretch of time: deleting only the large video files would leave sound for
        hours that have no picture. One file per writer always stays, because those are being
        written. Each deleted segment is taken out of `listing` as well, so that a status
        written from the same listing is true.
        """
        cfg = self.cfg
        prefixes = [writer.prefix for writer in self.writers]
        if listing is None:
            listing = self.listing()
        while True:
            found = [entry for prefix in prefixes for entry in listing.segments(prefix)]
            found.sort(key=lambda entry: entry[2])
            total = sum(size for _path, size, _mtime in found)
            if total <= cfg["max_bytes"] or len(found) <= len(self.writers):
                return
            path, size, _mtime = found[0]
            try:
                os.remove(path)
            except OSError:
                return
            self.deleted += 1
            self.deleted_bytes += size
            listing.remove(path)

    def write_out(self) -> None:
        """Have what was recorded since the last time written to the disk (`files.write_out`), so
        that a loss of power takes some seconds of the recording and not the last minute of it.
        That is done for every file that was open since then, because the end of one that is closed
        by now is not on the disk either.

        A thread waits for the disk, one at a time. A slow disk to which another program writes all
        the time took ten seconds for a film, and the recorder has to see meanwhile that the person
        pauses."""
        if self.writing_out and self.writing_out.is_alive():
            return
        these = self.unwritten
        self.unwritten, self.written_out_at = set(self.open_files), now()
        if these:
            self.writing_out = threading.Thread(target=self.have_written, args=(these,),
                                                daemon=True)
            self.writing_out.start()

    def have_written(self, names: set[str]) -> None:
        """What the thread of `write_out` does with these files, and with the newest of each track.
        ffmpeg can have begun that one since the last pass, and no pass knows of it before the next:
        written out only after that, up to ten seconds of the sound would be missing.

        That the disk refuses is said once, until it has taken everything again. The uploader does
        not go by any of this and has each file written out itself before it is sent."""
        with contextlib.suppress(OSError):
            there = sorted(files.names(self.cfg["root"]))
            for track in (ring.VIDEO, ring.AUDIO):
                names = names.union([name for name in there if name.startswith(track + "-")][-1:])
        refusal = None
        # The newest first, by the time behind the letter of the track. An older one is closed and
        # loses no more while it waits.
        for name in sorted(names, key=lambda name: name[1:], reverse=True):
            try:
                files.patiently(files.write_out, os.path.join(self.cfg["root"], name))
            except FileNotFoundError:
                pass                            # delivered, pruned or deleted meanwhile
            except OSError as error:
                refusal = refusal or error
        if refusal and not self.refused:
            log(self.logfh, "a loss of power would take more than some seconds of the recording: "
                            f"it cannot be written to the disk: {refusal}")
        self.refused = bool(refusal)

    def seen_written(self) -> bool:
        """Wait for a `write_out` that is under way, but no longer than for an encoder. Whether it
        is over."""
        if self.writing_out:
            self.writing_out.join(STOP_SECONDS)
            if self.writing_out.is_alive():
                log(self.logfh, f"the disk is busy and has not taken the end of the recording in "
                                f"{STOP_SECONDS} seconds. The system writes it out later")
                return False
        return True

    def status(self, per_writer: list[dict], listing: Listing | None = None) -> dict:
        """What the status file says: the JobOS that records, the signal, each writer's
        state and the file that it has open, what the ring holds, what was pruned and, as the
        part `capture`, the capture module's own report, in which the word for the gate is the
        recorder's where it has overruled the module. Where the module has sentences for words
        of its own, they are in it for `jobos client status`, which loads no module. `ring_away`
        is there while the recorder waits for its ring, and says why. `disk_full` is there while it
        waits for room on the disk, and says how many bytes are the `least` that stay free there and
        with how many it goes on `again`. `call` is the last call that this recorder knows of
        (`Calls.report`). `version` is the number of the file's form.

        Without a capture module the part `capture` holds the word for the gate alone:
        `ring_away` and `disk_full` while the recorder waits for the one or the other, `recording`
        while it has a signal and `no_session` while it has none. The server makes its word for a
        computer from that part, and takes a report without it for one of a computer on which no
        recorder runs."""
        cfg = self.cfg
        if listing is None:
            listing = self.listing()
        video = listing.segments(ring.VIDEO)
        audio = listing.segments(ring.AUDIO)
        times = [mtime for _path, _size, mtime in video + audio]
        status = {
            "version": VERSION,
            "jobos": self.jobos,
            "profile": cfg.get("profile", PROFILE),
            "display": cfg.get("display"),
            "written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "uptime_seconds": int(now() - self.started_at),
            "signal": self.signal_text,
            "video": per_writer[0],
            "audio": dict(per_writer[1], **(
                self.listening.report(now()) if per_writer[1].get("alive") else {})),
            # Looked at after every writer's pass, in which an encoder that was replaced ends.
            "writing": {writer.prefix: writer.writing(listing) for writer in self.writers},
            "segments": {"video": len(video), "audio": len(audio),
                         "video_bytes": sum(size for _path, size, _mtime in video),
                         "audio_bytes": sum(size for _path, size, _mtime in audio),
                         "oldest": min(times) if times else None,
                         "newest": max(times) if times else None},
            "disk_free_bytes": disk_free(cfg["root"]),
            "max_bytes": cfg["max_bytes"],
            "pruned": {"files": self.deleted, "bytes": self.deleted_bytes},
            "pid": os.getpid(),
            "started": self.started,
        }
        if self.capture:
            report = self.capture.report(video)
            if self.overruled:
                report = dict(report if isinstance(report, dict) else {}, gate=self.overruled)
            status["capture"] = report
        else:
            # The signal is the display's name, and empty also while recording is paused or this
            # computer is not paired (`desktop_signal`). The client reports a pause by itself.
            status["capture"] = {"gate": "ring_away" if self.away() else
                                         "disk_full" if self.disk_full else
                                         "recording" if self.signal_text else "no_session"}
        call = self.calls.report(now())
        if call:
            status["call"] = call
        report, left_out = status["capture"], self.left_out()
        if left_out is not None:
            status["capture"] = dict(report if isinstance(report, dict) else {}, front=left_out)
        sentences = getattr(type(self.capture), "sentences", None)
        if sentences:
            status["sentences"] = sentences
        if self.away():
            status["ring_away"] = pairing.not_found(cfg["root"], cfg["settings_path"])
        if self.disk_full:
            least = cfg["min_free_bytes"]
            status["disk_full"] = {"least": least, "again": least + MORE_ROOM}
        return status

    def left_out(self) -> dict | None:
        """The part `front` of the capture module's report: whether something is left out of the
        recording at this moment, `how`, and as `error` a sentence where nobody can tell the
        windows. None where nobody judges the pictures.

        It names no application, because the server is sent the status. `jobos client status` has
        the names from `front/now.json`, which stays on this computer."""
        seen = leave_out.seen_now(Path(self.cfg["state_dir"]), now())
        if not seen:
            return None
        error = seen.get("error")
        return {"left_out": bool(seen.get("left_out")), "how": seen.get("how"),
                "error": error and (self.no_list or front.cannot_tell(error)) or ""}

    def write_status(self, status: dict) -> None:
        """Have the status file replaced in one step, by a thread that this pass does not wait for
        longer than a moment (`notes`). The capture module writes its report there as well.

        A status that cannot be written is skipped: the next pass writes a newer one. So is one for
        a ring that has gone since this pass began, because the write would make its directory
        anew, and one that the disk takes only after the recorder has ended.

        The file has the time of this pass, also where the disk takes it later. Whoever waits for
        the files to be closed for a pause goes by it (`run.closed_for_a_pause`). A status from
        before the pause would otherwise pass for a newer one, and the writers can have begun since.

        On a disk without any room there is none for a second file, and the first would go on saying
        that the recorder records. The new status is then written over it, on one line, in which it
        is shorter and needs no more room than the file has. A reader that comes in that moment
        finds no status that it understands, and finds this one at its next look."""
        at, status, laid = self.at, copy.deepcopy(status), time.time() - CLOCK_STEP
        path = os.path.join(at, "status.json") if self.away() else self.cfg["status_path"]

        def still() -> bool:
            return not self.notes.over and self.place() == at

        def as_of() -> float | None:
            return None if self.notes.awaited else laid

        def write() -> None:
            if not still():
                return
            try:
                files.write_json(path, status, lasting=False, still=still, as_of=as_of)
            except OSError as error:
                if error.errno == errno.ENOSPC:
                    with contextlib.suppress(OSError):
                        with open(path, "r+", encoding="utf-8") as out:
                            out.write(json.dumps(status))
                            out.truncate()
                        if (changed := as_of()) is not None:
                            os.utime(path, (changed, changed))

        report = status.get("capture")
        self.notes.lay(status=write, **({
            "screens": lambda: self.note_the_screens(report),
            "capture": lambda: self.capture.write_status(report)} if self.capture else {}))

    def note_the_screens(self, report: object) -> None:
        """Note when several screens were recorded for the first time, by the capture module's
        `report` (`screens.told`). `jobos client status` says for a week from then on how that is
        changed, because whoever has updated JobOS was not asked."""
        told = report.get("screens") if isinstance(report, dict) else None
        if self.several_noted or not told or told["recorded"] < 2:
            return
        path = Path(self.cfg["state_dir"], screens.SINCE)
        with contextlib.suppress(OSError):
            if not path.exists():
                files.write_json(path, {"at": now()}, private=True)
            self.several_noted = True

    def let_go_of_the_pause(self) -> None:
        """End a pause whose time is over, before this pass looks whether there is one. A flag that
        cannot be removed at this moment pauses until a later pass has removed it."""
        pause = self.cfg.get("pause_path")
        try:
            if pause and pairing.let_go(Path(pause), now()):
                log(self.logfh, "the pause has ended, because its time is over")
        except OSError:
            pass

    def see_to_the_list(self) -> None:
        """Have the list of what is left out in force before this pass starts a writer
        (`leave_out.put_in_force`): as this JobOS has it, and as the person has changed it by hand.

        Where the person's list cannot be read, the one that is in force stays. The log has the
        reason once, and the next pass looks again."""
        person, trouble, self.no_list = self.cfg.get("leave_out_path"), "", ""
        try:
            if person:
                leave_out.put_in_force(Path(person), Path(self.cfg["state_dir"]))
        except leave_out.Unreadable as unreadable:
            trouble = str(unreadable)
            if not leave_out.list_file(Path(self.cfg["state_dir"])).exists():
                self.no_list = unreadable.without_a_list()
        except OSError as error:
            trouble = f"the list of what is left out could not be written: {error}"
        if trouble and trouble != self.list_trouble:
            log(self.logfh, trouble)
        self.list_trouble = trouble

    def see_to_the_screens(self) -> None:
        """Take up which screens the person wants recorded (`screens.chosen`) as the settings file
        has it now. The capture module goes by it in this pass. No other setting is read again.

        While the file cannot be read, the last word that could be counts on. Whoever has kept a
        screen out of the recording does not find it there because of a comma."""
        if not self.settings:
            return
        self.settings_met = _written(self.settings)
        try:
            said = files.read_json(self.settings) if self.settings_met else {}
        except OSError:
            return
        if isinstance(said, dict):
            before = screens.chosen(self.cfg)
            self.cfg["screens"] = said.get("screens", screens.ALL)
            if screens.chosen(self.cfg) != before:
                log(self.logfh, f"screens: {screens.chosen(self.cfg)}")

    def allowed(self, answer: str) -> str:
        """The signal of this pass: what the capture module has answered, or "" while this
        computer is not paired, recording is paused or the disk has too little room.

        That nothing is recorded in the first two is promised to the person, so it does not rest
        on the module's `signal`. This is for a module that is written wrong, and no guard
        against one that means harm, which records with the rights of the account whatever is
        answered here.

        Both writers are ended here, because `tick` takes a writer that has lost one of its two
        processes for one that has ended. Where the module has allowed recording, the word for
        the gate in the status becomes `unbound`, `paused` or `disk_full`. Where it has not, its own
        word stays.
        """
        bound, pause = self.cfg.get("bound_path"), self.cfg.get("pause_path")
        if bound and not os.path.exists(bound):
            against = "unbound"
        elif pause and os.path.exists(pause):
            against = "paused"
        elif self.disk_full:
            against = "disk_full"
        else:
            against = ""
        self.overruled = against if answer else ""
        if not against:
            return answer
        self.stop_writers()
        return ""

    def stop_writers(self) -> None:
        """End both writers, in the same time (`Writer.stop`)."""
        first, *others = self.writers
        first.stop(others=others)

    def stopped_since(self) -> bool:
        """Whether the person has paused recording since `allowed` has looked at the pause. The
        capture module does it for them where the end of a feeder tells a writer, in its turn, that
        the person has stopped the recording.

        The pause of a deletion is left to the next pass. The module ends the writers then and hears
        how their feeders end, and a stop that followed that pause is not lost."""
        return person_paused(self.cfg)

    def is_over(self) -> bool:
        """Whether nothing is to be recorded any more in this pass, for the lookout: the capture
        module says that the screen is locked, or a feeder has ended for a pause whose flag is still
        there. That one can be the pause of a deletion, for which no writer asks by itself
        (`Writer.stopped`)."""
        pause = self.cfg.get("pause_path")
        return getattr(self.capture, "is_locked", lambda: False)() or (
            shared.PAUSED in self.lookout.words and bool(pause) and os.path.exists(pause))

    def hear(self) -> None:
        """Tell the capture module of a feeder that has ended with the person's stop by now
        (`stop_codes`), also one that has since the module looked. The module makes the pause then,
        and no writer begins a file after a stop that was known. Nothing is waited for."""
        codes = getattr(self.capture, "stop_codes", ())
        for writer in self.writers:
            if writer.feeder and writer.feeder.poll() in codes:
                writer.over()

    def turns(self, sig: str, listing: Listing) -> list[dict]:
        """Let each writer have its turn (`Writer.tick`) with `sig`, the signal of this pass.
        Returns their parts of the status. Without a signal the recorder lets go of the file of the
        sound that it reads as well, before the status says to a deletion that all are closed."""
        if sig != self.signal_text:
            log(self.logfh, f"signal: {sig or 'none'}")
        self.signal_text = sig
        per = []
        for writer in self.writers:
            if sig:
                if writer is self.writers[1]:
                    self.await_the_first_look()
                # Before each of the two turns: either feeder can tell of a stop, and in the pass
                # that changes the files a turn takes as long as the old processes take to end.
                self.hear()
            per.append(dict(writer.tick(bool(sig), listing), **writer.report()))
        if not sig:
            self.listening.close()
        return per

    def await_the_first_look(self) -> None:
        """Have the sound wait until the feeder of the screen has looked for a lock, where the
        capture module says that nobody can know of one before that (`awaits_a_look`). It waits for
        `FIRST_LOOK_SECONDS` at the most, and not for a feeder that has ended."""
        feeder = self.writers[0].feeder
        if feeder is None or not getattr(self.capture, "awaits_a_look", lambda: False)():
            return
        for _ in range(20 * FIRST_LOOK_SECONDS):
            if feeder.poll() is not None or shared.told(feeder) is not None:
                return
            time.sleep(0.05)

    def tell_writers_the_gate(self, report: object) -> None:
        """Have the log say at the next start that recording was not allowed, with the word for the
        gate in `report`, the part `capture` of this pass's status (`Writer.ended`). It is the first
        such word: a screen that is locked can turn dark before somebody unlocks it."""
        word = report.get("gate") if isinstance(report, dict) else None
        if word:
            for writer in self.writers:
                writer.ended = writer.ended or f"recording was not allowed ({word})"

    def listen(self, listing: Listing) -> None:
        """Read what the sound's writer has added to its file, and have it begin a new one where a
        call is over, where the others in it have fallen silent, or where silence costs too much
        (`listening`)."""
        sound = self.writers[1]
        own, heard = [path for path, *_ in sound.own(listing)], self.listening.file
        if heard and heard.name in sound.from_before and heard.path not in own:
            self.listening.close()
            self.listening = Listening(self.cfg["segment_seconds"], keeps=True)
        self.listening.call_ended = self.calls.ended
        self.listening.hear(own)
        ended, self.listening.ended = self.listening.ended, ""
        name, tried_at = self.tried
        if (ended and sound.alive() and sound.encoders[-1][1] <= ended
                and sound.may_overlap(listing) and not 0 <= now() - tried_at < TRIES_SECONDS):
            # The ffmpeg that writes this file goes on without one side, whose input has ended, as
            # where the sound server has let go of one of its two streams.
            if ended != name:
                log(self.logfh, "audio: one side has ended and the other goes on; a new ffmpeg "
                                "takes over once it has both")
            self.tried, sound.tries = (ended, now()), True
        if sound.alive() and (close := self.listening.close_now(now())):
            why = "the call is over" if close == CALL_OVER else "the far side is quiet"
            log(self.logfh, f"audio: a new file, because {why}")
            sound.cut = True

    def look(self) -> bool:
        """Ask the capture module every `LOOK_SECONDS` which programs listen and which play, while
        the sound is recorded, and have `calls` judge by it. Returns whether a call is over by this
        look: its last words are in the file that is open, which the next pass closes."""
        users, t = getattr(self.capture, "sound_users", None), now()
        if (users is None or not self.writers[1].alive()
                or 0 <= t - self.looked_at < LOOK_SECONDS):
            return False
        self.looked_at = t
        found = users()
        return found is not None and self.calls.look(
            t, *found, self.listening.report(t).get("quiet_since"))

    def ask(self, status: dict) -> None:
        """Have the uploader look for a file of the sound that is closed. It takes one for finished
        when the next one is there and the status names that as the open one (`jobos.ring.closed`).
        So it is woken by the thread that writes the status, after it."""
        begun = {prefix: name for prefix, name in status["writing"].items()
                 if name and os.path.exists(os.path.join(self.cfg["root"], name))}
        name, film, sends = begun.get(ring.AUDIO), begun.get(ring.VIDEO), False
        if name and name != self.sound:
            sends, self.sound = bool(self.sound), name
        if self.closed_early and film and film != self.closed_early:
            sends, self.closed_early = True, None
        if sends:
            self.notes.lay(wake=self.wake)

    def close_on_request(self) -> bool:
        """Follow a request to close the film before the end of its period (`ask_for_the_film`):
        once the film that runs has `SHORTEST_SECONDS`, both writers are to begin a new file.
        Returns whether the next pass is to come at once. It has them begun, or it asks for the
        film that is over (`ask`).

        The seconds count from the first picture where that came after the request, and otherwise
        from the second in the name of the film. What closes the film before that has done what was
        asked for: a pause, or the end of its period. Close to that end the film is left to it,
        because files that ffmpeg names could get one name there (`Writer.may_overlap`). A film
        that began after a question is not closed for it: the one before it has what was asked for.

        The request goes with the film, and one that is too old goes without. Where it cannot be
        removed it is known by its word."""
        path = film_request(self.cfg["state_dir"])
        try:
            asked = files.read_json(path)
        except OSError:
            return False
        word, at, who = (map(asked.get, ("id", "at", "for")) if isinstance(asked, dict)
                         else (None, None, None))
        if (not isinstance(word, str) or not isinstance(at, (int, float))
                or not isinstance(who, str) or who not in ASKED_BY or word == self.request_done):
            return False
        why, waits = ASKED_BY[who]
        writer, listing, t = self.writers[0], self.listing(), now()
        # The encoder can end at any moment, so its film is looked up once.
        name = writer.writing(listing)
        began = ring.parse_name(name)[1] if name else None
        new = self.requested[0] != word
        film, since = (None, 0.0) if new else self.requested[1:]
        if film is None and any(size for found, size, _mtime in listing.segments(writer.prefix)
                                if os.path.basename(found) == name):
            film, since = name, began if new else t
        self.requested = word, film, since
        closed, old = film is not None and film != name, not 0 <= t - at <= waits
        # A question is about what was recorded before it, and the film that has that is over.
        answered = who == QUESTION and began is not None and began > at
        if not (closed or old or answered):
            period = self.cfg["segment_seconds"]
            if (film is None or t - since < SHORTEST_SECONDS
                    or (began // period + 1) * period - t <= NEAR_A_CUT_SECONDS):
                return False
        self.request_done = word
        with contextlib.suppress(OSError):
            files.remove(path)
        if old:
            return False
        if answered and not closed:
            film = max((before for found, _size, _mtime in listing.segments(writer.prefix)
                        if (before := os.path.basename(found)) < name), default=None)
        self.closed_early = film
        if not (closed or answered):
            log(self.logfh, f"a new file of each, because {why}")
            for writer in self.writers:
                # The sound can have begun its file a moment ago, whose name the next one would get.
                writer.cut = (writer.began(listing) or t) < int(t)
        return film is not None

    def rest(self, seconds: float) -> None:
        """Wait for the next pass, or until the process is told to end, and look in the meantime who
        uses the sound (`look`). The next pass comes as soon as a call is over. While the status
        does not name the file that the sound's encoder was started for, it comes as soon as that
        is there, so that the file before it is sent soon (`ask`). It can be there already, begun
        after the pass had read the ring. The same holds for the film after one that was closed on
        request, whose end comes in time as well (`close_on_request`). And the next pass comes as
        soon as the person has paused what is recorded or has written the settings anew: the menu
        and the commands tell them at once what is recorded. It also does where the capture module
        asks for it (`changed`), as when the screen has been locked. While the recorder waits for
        its ring no pass would take note of what the module has seen (`run`), so it is not asked
        then. And it does where a writer has ended by itself (`Writer.has_ended`), as when the sound
        server has let go of a stream: nothing of that track is recorded until the next pass.

        What is recorded is written to the disk here, every `WRITE_OUT_SECONDS`, however often a
        pass comes."""
        film, sound = self.writers
        changed = getattr(None if self.away() else self.capture, "changed", lambda: False)
        known = (film, self.closed_early), (sound, self.sound or "")
        awaited = [writer for writer, named in known if named is not None
                   and named < max((name for _encoder, name in writer.encoders), default="")]
        for waited in range(int(seconds * 4)):
            if (self.stop_flag or self.lookout.locked
                    or self.signal_text and any(writer.has_ended() for writer in self.writers)
                    or waited and (film.goes_over() or any(writer.begun() for writer in awaited))
                    or changed() or self.look()):
                return
            time.sleep(0.25)
            if not 0 <= now() - self.written_out_at < WRITE_OUT_SECONDS:    # or the clock was set
                self.write_out()
            if self.signal_text and (
                    self.stopped_since() or self.close_on_request()
                    or self.settings and _written(self.settings) != self.settings_met):
                return

    def run(self) -> int:
        """Make passes until the process is told to end, then close the files and say so in
        the status file."""
        signal.signal(signal.SIGTERM, self.signal)
        signal.signal(signal.SIGINT, self.signal)
        log(self.logfh, f"recorder {VERSION} starting: root={self.cfg['root']} "
                        f"segment={self.cfg['segment_seconds']}s limit={self.cfg['max_bytes']}")
        try:
            while not self.stop_flag:
                zone.read_anew()
                self.lookout.begin(False)
                self.follow()
                self.note()
                self.let_go_of_the_pause()
                self.see_to_the_list()
                self.see_to_the_screens()
                self.see_to_the_room()
                if self.away():
                    # The module is not asked. It could open the screen, and nothing would be
                    # recorded.
                    sig, self.overruled = "", "ring_away"
                elif self.capture:
                    # Also during a pause, so that what the module reports of the login stays
                    # current.
                    sig = self.allowed(self.capture.signal(desktop_signal))
                else:
                    sig = "" if self.disk_full else desktop_signal(self.cfg)
                # One read of the directory serves the whole pass. Pruning is part of every
                # pass, because the limit is a promise about the disk.
                listing = self.listing()
                if sig:
                    self.listen(listing)
                else:
                    self.calls.stop()
                self.lookout.begin(bool(sig))
                per = self.turns(sig, listing)
                if sig and self.capture and self.stopped_since():
                    # What a writer has started in its turn ends in this pass as well.
                    sig = self.allowed(sig)
                    per = self.turns(sig, listing)
                self.prune(listing)
                status = self.status(per, listing)
                self.open_files = set(filter(None, status["writing"].values()))
                self.unwritten |= self.open_files
                if not sig:
                    self.tell_writers_the_gate(status["capture"])
                self.write_status(status)
                self.ask(status)
                self.rest(PASS_SECONDS if sig else self.cfg["signal_poll_seconds"])
                self.lookout.look(anew=True)
        finally:
            self.stop_writers()
            self.listening.close()
            if self.seen_written():
                self.write_out()        # the end of each file
                self.seen_written()
            self.calls.stop()
            if self.capture:
                self.capture.close()
            log(self.logfh, "recorder stopped")
            # Both writers have ended. That it was stopped is said only by a recorder that was told
            # to end, so that whoever reads the status can tell it from one that has failed.
            state = "stopped" if self.stop_flag and not self.failed else "no_signal"
            self.write_status(self.status(
                [writer._state(state, alive=False) for writer in self.writers]))
            if not self.notes.end(STOP_SECONDS):
                log(self.logfh, f"the disk is busy and has not taken the last status in "
                                f"{STOP_SECONDS} seconds. The one before it stays")
            self.forget()
        return 0


# -- entry ---------------------------------------------------------------------------------

SETTINGS_REFUSED = 78
"""The status with which `jobos client run` ends where the settings alone keep the recorder from
starting: their file cannot be read, or `cannot_start` names a reason without looking for ffmpeg.
The next start would end the same way until somebody corrects them. So the recorder's systemd unit
names this status as that of the one failure after which it is not started again, and nothing else
that ends the program may have it. 78 is what `sysexits.h` calls a configuration error. Python has
that name on Unix only."""


def cannot_start(cfg: dict, *, ffmpeg: bool = True) -> str | None:
    """Why a recorder with these settings cannot work, in one line; None when it can. With
    `ffmpeg` false the settings alone are judged and ffmpeg is not looked for, for a caller
    whose `PATH` need not be the one that the recorder will have.

    Said before the start, and not by the first writer that fails once recording is allowed.
    The capture module of a package is loaded for it. Its object is made by `Ring`, once the
    ring is claimed: a module may open its source when it is made, and must not do that under
    a recorder that runs already. So `Ring` raises `modules.Unusable` where that fails.
    """
    unnamed = needs.unnamed(cfg)
    if unnamed:
        return "without a capture module the settings must name: " + ", ".join(unnamed)
    refused = modules.refused(cfg)
    if refused:
        return refused
    if ffmpeg and programs.find(cfg["ffmpeg"]) is None:
        return f"cannot find ffmpeg ({cfg['ffmpeg']}): install it, or name it in the settings"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Records the screen and both sides of the sound of this computer into a "
                    "ring of short segments.")
    parser.add_argument("--config", default=None,
                        help="the settings file (default: recorder.json in the configuration "
                             "directory, if it exists)")
    parser.add_argument("--root",
                        help="record into this directory, with status.json and the log beside "
                             "the segments")
    parser.add_argument("--segment-seconds", type=int)
    parser.add_argument("--max-bytes", type=int)
    parser.add_argument("--status", action="store_true", help="print status.json and exit")
    parser.add_argument("--tracks", action="store_true",
                        help="print each audio segment's bytes per side as JSON and exit")
    parser.add_argument("--tracks-budget", type=float, default=TRACKS_BUDGET_SECONDS,
                        help="seconds --tracks may spend on segments not measured before")
    args = parser.parse_args(argv)

    path = args.config
    if path is None:
        path = settings_path()
    elif not os.path.exists(path):
        # A settings file that was named is meant: its absence is no reason to use defaults.
        print(f"cannot read {path}", file=sys.stderr)
        return 1
    try:
        cfg = load_config(path)
    except (OSError, ValueError) as exc:
        print(f"cannot read {path}: {exc}", file=sys.stderr)
        return 1
    for key in ("root", "segment_seconds", "max_bytes"):
        value = getattr(args, key)
        if value is not None:
            cfg[key] = value
    if args.root:
        cfg.pop("default_root", None)       # it is named for this run, which may make it
        cfg["status_path"] = os.path.join(cfg["root"], "status.json")
        cfg["log_path"] = os.path.join(cfg["root"], "recorder.log")

    if args.root or args.config:
        cfg.pop("note_path")        # the commands are not about a run beside this account's own

    if args.status:
        default = cfg.get("default_root")
        if default and not os.path.isdir(cfg["root"]):      # a recorder waits there (`Ring.place`)
            cfg["status_path"] = os.path.join(default, "status.json")
        try:
            with open(cfg["status_path"], encoding="utf-8") as source:
                said = source.read()
            json.loads(said)        # a loss of power can leave a part of it
            print(said)
            return 0
        except (OSError, ValueError) as exc:
            print(f"no status: {exc}", file=sys.stderr)
            return 1
    if args.tracks:
        print(json.dumps(track_sizes(cfg["root"], budget_seconds=args.tracks_budget,
                                     ffprobe=programs.ffprobe_for(cfg["ffmpeg"]))))
        return 0
    reason = cannot_start(cfg)
    if reason:
        print(reason, file=sys.stderr)
        return 1
    try:
        made = Ring(cfg)
        made.settings = path
        return made.run()
    except (AlreadyRunning, modules.Unusable) as refused:
        # Another recorder can also be found later, by one that waited for its ring (`Ring.follow`).
        print(refused, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
