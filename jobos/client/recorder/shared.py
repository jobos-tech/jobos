"""What capture on macOS and capture on Windows have in common, and what capture on X11 takes of it.

On both systems `ffmpeg` cannot read the screen and both sides of the sound by itself, so each
writer gets its input from a feeder: a second process, run by the system's capture module, that
writes raw pictures or raw samples to the writer's standard input. On X11 the picture comes that
way as well, so that JobOS has each in hand before it is encoded. This module holds what the
systems do alike:

- `Capture`, the base of both capture classes and of every capture module that an installed
  package brings (`modules`): the gate that decides on every pass of the supervisor whether
  recording is allowed now, and the capture part of the status;
- `interleave`, the loop of a sound feeder: both sides of the sound as one stereo stream that
  keeps to the clock;
- `feed_screen`, the loop of a screen feeder: each new picture of a program that grabs the
  screen, and the last one again while the screen is still;
- `Together`, several such programs, one for each screen, whose pictures are put into one, and
  `OneForSeveral`, one program in the place of theirs.

The sound travels as one stereo stream, what the computer plays on the left and the microphone
on the right. The audio writer splits it into the two mono streams, `far` and `near`, that an
audio segment has on every system.
"""

from __future__ import annotations

import array
import functools
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Mapping, NamedTuple, Sequence

from jobos import files, ring
from jobos.client.recorder import screens

RATE = 48000
"""Samples per second of each side of the sound."""

NO_PICTURE = 3
"""The exit code of a screen feeder that never got a picture."""

CANNOT_GRAB = 7
"""The exit code of a screen feeder whose grabbing program could not begin: it ended by itself
before a picture had come from it. Another start would end the same way, so the capture module
is told at once, where `NO_PICTURE` is said only after the time a still screen is given."""

LOCKED, PAUSED = 9, 10
"""The exit codes of a feeder that has ended because the screen has been locked, and of one that has
because recording has been paused. The recorder begins nothing behind such a word before it has
asked again (`supervisor.Lookout`)."""

NAMES = {0: b"jobos-screen", LOCKED: b"jobos-locked", PAUSED: b"jobos-paused"}
"""The names by which a feeder on Linux says what it has found when it looked last (`tell`): nothing
for which it has to end, a lock or a pause. The system keeps no more than 15 characters of a
name."""

PAUSE_FLAG = "JOBOS_PAUSE_FLAG"
"""The variable that tells a feeder where the flag of a pause is."""

ASK_SECONDS = 0.5
"""How often a feeder asks whether it has to end while its loop can be waiting (`Ending.watch`)."""

SLEPT_SECONDS = 5.0
"""A feeder ends where the computer has slept for longer than this from one round of its loop to the
next, and where the clock was set by more than this, back or forward. The supervisor then starts a
new segment, so that the name of a file still says when its content began. A loop that was only held
up goes on (`Rounds`)."""

STOOD_STILL_SECONDS = 60.0
"""But not one that had no turn for longer than this, whatever the clocks say of a sleep. A system
can also stop a program for hours without a sleep, as Windows does in its modern standby, and the
feeder would then write hours of silence at once."""

HELD_UP_SECONDS = 1.5
"""How long after the last one a round of `interleave` comes too late. A device keeps the sound of
one second at least until it is read."""

REPEAT_SECONDS = 1.0
"""How long the screen feeder waits for a new picture before it writes the last one again."""

LOST_SECONDS = 20.0
"""How long the screen may be out of reach before the screen feeder gives up. Windows, for one,
asks for an administrator's approval on a desktop of its own, and a grabber of the person's
desktop gets nothing meanwhile."""

FIRST_SECONDS = 1.0
"""How long the grabbing program has for its first picture before the `still` command of
`feed_screen` supplies one."""

AGAIN_SECONDS = 10.0
"""How often `still` is asked again while the grabbing program has delivered nothing yet."""

UNABLE_SECONDS = 10.0
"""How long after the feeder's start a grabbing program that ends by itself without a picture
counts as one that could not begin. One that ends later was silent before a screen on which
nothing changed, and has lost that screen: it is started again like any other."""

SCREEN_COLORS = ("-color_primaries", "bt709", "-color_trc", "bt709")
"""What the red, the green and the blue of a screen are, in the words of ffmpeg. They stand in front
of the input. Behind it they do not reach the film (ffmpeg 7.1 and 9.0)."""

COLORS = ("-colorspace", "bt709", "-color_range", "tv", *SCREEN_COLORS)
"""How the picture of a film is coded: by BT.709 in limited range, on every system.

The words stand behind the input, for the film. They stand in front of it as well where a feeder
writes pictures that are coded so already. ffmpeg knows nothing of a raw picture, takes it for
BT.601 and converts it to what the words behind the input ask for, so the colors would be converted
twice."""

CHIP_FILTERS = ("hwupload,scale_vaapi=format=nv12:out_range=tv:out_color_matrix=bt709:"
                "out_color_primaries=bt709:out_color_transfer=bt709")
"""The filters that bring a picture with the pixels of a screen onto a graphics chip and have the
chip code its colors, for its encoder (VA-API, on Linux). The colors are tagged explicitly because
the converted stream would otherwise keep the RGB matrix tag of the screen on YUV data, which tells
a player to decode the planes as RGB."""

QUALITY = ("-g", "600", "-force_key_frames", "expr:gte(t,n_forced*{gop})", *COLORS)
"""Arguments that follow the encoder's own on both systems. The capture module fills in `{gop}`.

Pictures come when the screen changes, so a keyframe every so many pictures would fall at no
fixed time. The expression forces one every `gop` seconds of the stream instead, and `-g` is an
upper bound that stays out of its way."""


def finest(crf) -> int:
    """The bound for the quantizer of x264 (`-qmin`) that goes with a `-crf`: five below it.

    x264 takes a finer one the longer a picture stands, and a feeder whose grabber gives only what
    has changed writes a still screen once in `REPEAT_SECONDS`. Each key frame of it would take a
    third to three quarters more room than among ten equal pictures a second. With this bound it
    takes about as much as there and is as sharp. What moves stays as it is, because x264 does not
    go as low there. Only a text of very little contrast gets coarser."""
    return max(0, int(float(crf)) - 5)


UNSTUDIED = ("-analyzeduration", "0", "-probesize", "32")
"""Arguments in front of a raw input of a writer that lasts (`Capture.lasting`): ffmpeg is to
begin without studying the input. Its arguments say all there is to know of a raw stream, and
ffmpeg names the first file of such a writer only when it has done with the study. ffmpeg 7.1
reads four seconds of a stream of samples for it, and ffmpeg 9 none. 32 bytes are the least that
ffmpeg takes for the size of what it studies."""

WINDOWS = os.name == "nt"

HIDDEN = {"creationflags": 0x08000000} if WINDOWS else {}
"""Keyword arguments for a program that a feeder starts. On Windows a console program started
by a process that has no console opens a console window of its own; CREATE_NO_WINDOW keeps it
from doing so."""


def say(*what: object) -> None:
    """Add a row to the recorder's log from a feeder, whose standard error that is. It begins with
    the UTC time, as each row of the supervisor does (`supervisor.log`)."""
    print(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), *what, file=sys.stderr, flush=True)


@functools.cache
def version_of(ffmpeg: str) -> tuple[int, int] | None:
    """Which version of the library `libavutil` this ffmpeg has. That tells which words it knows,
    also where it was built between two releases. None where it does not say it."""
    try:
        said = subprocess.run([ffmpeg, "-version"], stdin=subprocess.DEVNULL, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=30, **HIDDEN).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    library = re.search(r"^libavutil +(\d+)\. *(\d+)\.", said, re.MULTILINE)
    return (int(library[1]), int(library[2])) if library else None


def sees_an_interrupt(ffmpeg: str) -> tuple[str, ...]:
    """The words by which this ffmpeg looks for an interrupt every tenth of a second, for a writer
    whose source it reads itself.

    Since release 7.0 it looks for one only when it could say how far it is, which is every half
    second by itself. The sound would go on for so long after a lock or a pause. It has the words
    since release 4.4, and distributions with an older one are in use."""
    version = version_of(ffmpeg)
    return () if version and version < (56, 70) else ("-stats_period", "0.1")


def stop_writers(*writers) -> None:
    """End these writers of the recorder, in the same time: an encoder can take a while to close its
    film, and the sound does not wait for that. One that is idle is left alone."""
    # Not "is it alive": a writer whose one process has ended still has the other.
    running = [writer for writer in writers if writer.proc or writer.feeder]
    if running:
        running[0].stop(others=running[1:])


def say_why(writer, code: int | None) -> None:
    """Have the log name the lock or the pause at the next start of this writer, where its feeder
    has ended for one of them (`Ending`), as after a pass that has seen it. That is no failure.
    `code` is the feeder's exit code."""
    why = {LOCKED: "locked", PAUSED: "paused"}.get(code)
    if why:
        writer.stop(f"recording was not allowed ({why})")


def read(path: Path | str) -> dict:
    """The JSON object in the file; empty when the file is missing, unreadable or holds
    anything else."""
    try:
        value = files.read_json(path)
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def save(path: Path | str, value: dict) -> None:
    """Replace the file with `value` in one step, readable by its owner alone.

    Raises OSError when that cannot be done, as on Windows while a reader holds the file open.
    """
    files.write_json(path, value, private=True)


REQUIRED = ("login", "screen", "video_arguments", "feeder_command")
"""The methods of `Capture` that have no default. A class that lacks one is refused before the
recorder starts (`modules`), and does not fail in the middle of a pass."""


class Capture:
    """The gate and the capture status, as the capture classes of both systems start from them,
    and the interface of a capture module that an installed package brings.

    A subclass says who is at the screen (`login`), what recording needs beyond that (`ready`)
    and what the screen is called (`screen`). It also says how the picture reaches the video
    writer (`video_arguments`, `feeder_command`). The rest has a default.

    The supervisor makes one object, once the recorder has claimed its ring, and calls it from
    one thread, one method after the other. A pass waits for each answer, so none of them may
    take long, and an exception from one ends the recorder.

    On Windows the supervisor leaves four things to the module of that system, and this class
    does none of them: the recorder's programs end with it however it ends, `jobos client stop`
    reaches it, it closes its files when the login session ends, and the programs of the picture
    give way to the person's own ones. `windows.Capture` does them when it is made.
    `docs/capture.md` in the repository says what that means for a module that derives from
    this class.
    """

    kind = "none"
    """The name of the session in the status."""

    profile = "desktop"
    """The kind of source, which the recorder states as `profile` in its status file and in the
    settings it works with: a word of 1 to 32 lower-case letters, digits and hyphens. It is
    read from the class, whose form is checked before the recorder starts."""

    sentences: dict[str, str] = {}
    """What `jobos client status` says for the words that only this module answers the gate
    with (`ready`): a whole sentence for each word, such as `{"no_signal": "The recorder runs.
    The camera gives no picture, so nothing is recorded."}`. The recorder writes them into its
    status file. A word without a sentence is said as it is, and the words that
    `jobos.client.describe` has a sentence for keep that one. Read from the class as well."""

    first_picture_seconds = 0
    """How long a feeder of the picture can need for its first one where another feeder still reads
    the source, if that is longer than the recorder waits everywhere (`supervisor.BEGINS_SECONDS`).
    For so long the first film goes on that the setup has closed early. No other change of files
    waits for it."""

    lasting = ()
    """The names of the writers whose programs go on from one segment to the next. None here:
    every segment gets programs of its own, and the supervisor ends those of the segment before
    once the new ones have begun their file. A writer that is named, `video` or `audio`, is
    started once, with its feeder if it has one, and ffmpeg cuts its files itself: those of the
    picture each at the first key frame after the boundary, those of the sound right after the
    boundary.

    The encoder of a sound that lasts keeps its state too, and can come to spend as much on silence
    as on sound. The supervisor gives the writer another one then (`listening`).

    ffmpeg names a file by the second in which it opens it, and it opens the first file of a
    writer once it has studied the input. So a raw input of a writer that lasts has `UNSTUDIED`
    in front of it, as the one of `audio_inputs` has here, or the name of the first file is
    seconds later than its content. With it the name is late by no more than the time from the
    start of the feeder to the first content that ffmpeg has from it.

    Two files that are begun in one second have one name, and the later one replaces the
    other. For the picture, key frames that are a second apart keep that from happening. For
    the sound nothing does where ffmpeg opens the first file in the moment between a boundary
    and its cut (`supervisor.CUT_BEHIND_SECONDS`): that file is replaced, with less than a
    tenth of a second of the sound in it."""

    audio_maps = ("[far]", "[near]")
    """The far and the near side of the sound, in this order, as ffmpeg's `-map` names them:
    the outputs of the filter in `audio_inputs`, or the stream of an input such as `0:a`. Each
    becomes one stream with one channel."""

    def __init__(self, cfg, writers, die_with_parent):
        """`cfg` holds the settings that the recorder works with, those that JobOS does not
        know included, so a module finds options of its own there. `writers` is the
        supervisor's pair `(video, audio)`.

        `die_with_parent` is for the programs that a module starts itself (`audio_inputs`):
        given to `Popen` as its `preexec_fn`, it has Linux end the program with the recorder,
        however that ends. On macOS it does nothing, and Windows takes no `preexec_fn`.
        Nothing here uses it."""
        self.cfg = cfg
        self.video, self.audio = writers
        state = Path(cfg["state_dir"])
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.status = state / "capture.json"
        self.pause = Path(cfg["pause_path"])
        # A recorder that starts while recording is not allowed still says when it last
        # recorded.
        self.last_picture = read(self.status).get("last_picture_at")
        self.gate = "no_session"
        self.present = False
        self.error = ""
        self.consent = "not_needed"

    # What each system answers.

    def login(self) -> tuple[bool, bool]:
        """Whether the person is logged in at this computer's screen, and whether the screen
        is locked. Recording needs the first and not the second. Asked on every pass."""
        raise NotImplementedError

    def ready(self) -> str:
        """The gate once nothing else stands against recording: "recording", or the name of
        what the system still lacks. That is one of the words that `jobos.client.describe`
        knows or a word of the module's own, for which `sentences` can have a sentence."""
        return "recording"

    def screen(self) -> str:
        """The screen as the log and the status name it. Not an empty text: that is how the
        supervisor is told that recording is not allowed."""
        raise NotImplementedError

    # What the supervisor asks.

    def video_arguments(self) -> tuple[str, list[str]] | None:
        """The encoder's name for the status, and the arguments of the video writer's ffmpeg
        from its input to its encoder. Asked for each start of that writer.

        The supervisor puts the program and `-nostdin` in front of them and the file behind
        them. What they encode is H.264 with a key frame every `gop_seconds` of the settings.
        With None the supervisor grabs and encodes the X display that the settings name, which
        is what the module for Linux has it do on X11."""
        raise NotImplementedError

    def feeder_command(self, writer: str) -> list[str] | None:
        """The program whose output is the standard input of the ffmpeg of `writer`, "video" or
        "audio"; None where ffmpeg reads the source itself. Asked for each start of a writer,
        after its arguments.

        A writer is ended by an interrupt for ffmpeg, which then completes the file, and a
        termination for the feeder. Windows has no such signals: there the feeder is ended,
        and ffmpeg completes the file because its input is over. An ffmpeg without a feeder is
        killed there after five seconds, and its file stays without its duration and its
        index."""
        raise NotImplementedError

    def feeder_exit(self, code: int | None, writer: str) -> None:
        """A writer that has a feeder ended by itself. `code` is how the feeder ended, None
        where it still ran and only ffmpeg had ended. The supervisor starts both again on a
        new file, not before the writer's `next_start_at`, which may be set here."""

    def set_environment(self, env) -> None:
        """Nothing to add: the feeders find the screen and the devices without it. Asked for
        each program of a writer, with the environment that it is about to be started with."""

    def audio_inputs(self) -> list[str]:
        """The input of the audio writer: the feeder's stereo stream, and the filter that
        splits it into the two sides. Asked for each start of that writer.

        A module without a feeder for the sound names inputs that ffmpeg reads itself, and in
        `audio_maps` which of them is which side. A side that it does not have is silent, and
        both keep to one clock (`docs/capture.md`).

        Here as in `video_arguments` an input can be what a program of the module's own
        writes, such as a pipe with a name. The module starts that program itself, ties it to
        the recorder with `die_with_parent` and ends it in `close`."""
        # No timestamps from the clock here. The feeder writes exactly as many samples as time
        # has passed, so their count is the time.
        return [*(UNSTUDIED if "audio" in self.lasting else ()),
                "-f", "s16le", "-ar", str(RATE), "-ac", "2", "-i", "-", "-filter_complex",
                "[0:a]asplit[l][r];[l]pan=mono|c0=c0[far];[r]pan=mono|c0=c1[near]"]

    def sound_users(self) -> tuple[set, set] | None:
        """Which programs listen to a microphone at this moment and which play sound, by which the
        recorder knows a call and its end (`calls`). None where that is not known, as here.

        Asked every two seconds while the sound is recorded. A program is whatever stands for it
        and is the same at each look, for all processes of one browser as well. JobOS's own
        programs are left out. The recorder writes down nothing of it, and a module that has it from
        another process puts no name into a file either."""
        return None

    def changed(self) -> bool:
        """Whether something has happened for which the next pass is to come at once, and not after
        its five seconds, such as a lock of the screen. Asked four times a second between two
        passes, so it only looks at what is at hand. Once `signal` has seen to it, the answer is no
        again."""
        return False

    def is_locked(self) -> bool:
        """Whether the screen has been locked by now. A pass that records asks before each writer
        has its turn, because the computer can have slept since `signal`. It asks twice a second
        while it waits for a program to begin or to close its file, which can take seconds on a busy
        computer (`supervisor.Lookout`), and at once where a feeder has ended with `LOCKED` or
        `PAUSED`. The recorder also asks when the wait for a pass is over,
        because what a pass reads from the disk before `signal` can take as long. At a yes the sound
        ends at once, and nothing is recorded until the next pass, which comes at once. So whatever
        else brings that one (`changed`) is no reason for a yes, and `signal` has to find the lock
        as well."""
        return False

    def signal(self, desktop_signal) -> str:
        """Decide the gate, once per pass of the supervisor. While the recorder waits for its ring,
        which can be on a volume that is not attached, the module is not asked.

        Returns the screen's name while recording may run. Otherwise it returns "" after
        stopping both writers, and `gate` names the first thing that stands against recording.

        A module with a `signal` of its own need not look at the pairing or the pause: the
        recorder does so after each answer.
        """
        self.present, locked = self.login()
        bound = self.cfg.get("bound_path")
        if bound and not os.path.exists(bound):
            self.gate = "unbound"
        elif not self.present:
            self.gate = "no_session"
        elif self.pause.exists():
            self.gate = "paused"
        elif locked:
            self.gate = "locked"
        else:
            self.gate = self.ready()
        if self.gate == "recording":
            return self.screen()
        stop_writers(self.video, self.audio)
        return ""

    def report(self, segments) -> dict:
        """The capture part of the status. A module that knows how much the system lets it record
        adds that as `allowed`, which `jobos.client.describe.allowed` reads.

        `segments` is the listing of the video track, oldest first, each `(path, size,
        modified)`. The newest one tells when the last picture was written, if it holds any.
        """
        if segments and segments[-1][1] > 0:
            self.last_picture = segments[-1][2]
        return {
            "session_type": self.kind if self.present else "none",
            "seat": self.present or None,
            "consent": self.consent,
            "last_picture_at": self.last_picture,
            "gate": self.gate,
            "error": self.error,
            "updated_at": time.time(),
        }

    def write_status(self, report) -> None:
        """Keep `report` for the next start of the recorder. A file that cannot be written now
        is written on a later pass, with a newer report. A loss of power can take it (`lasting`):
        the recorder then does not know when it last recorded until it records again."""
        try:
            files.write_json(self.status, report, private=True, lasting=False)
        except OSError:
            pass

    def close(self) -> None:
        """The supervisor has stopped its writers and is about to end. Programs that the module
        has started end here."""

    # What the commands ask.

    @classmethod
    def leaves_out(cls, cfg: dict) -> str:
        """How this module leaves an application out of the recording: "cut" where the system takes
        its windows out of the picture and its sound out of the sound, "plain" where a plain picture
        stands in the place of every one in which such a window can be seen, and "" where nothing is
        left out. On a Mac "older" stands for "" where the helper application that is there does not
        know the list, and "apps" for "cut" where it does not know private windows. Asked of the
        class, with the settings that a recorder would have. What a person is told goes by this
        answer (`jobos.client.recorder.front.sentences`), so it promises no more than the module
        does on this desktop at this moment."""
        return ""

    @classmethod
    def every_screen(cls, cfg: dict) -> list[screens.Screen]:
        """The screens of this computer at this moment, in any order, for a module that goes by the
        setting `screens`: it records those of `screens.recorded` in one picture, in which they lie
        as `screens.arrange` says. Asked of the class, with the settings that a recorder would have.

        Any other module raises `screens.Unknown`, whose text says for a person what is recorded.
        `OSError` with a sentence, without its full stop, is for a system that gives no answer."""
        raise screens.Unknown("JobOS does not tell the screens of this computer apart, so there is "
                              "nothing to choose here.")

    @classmethod
    def needs(cls, cfg: dict) -> list[tuple[str, bool, str]] | None:
        """What recording needs on this computer: for each thing its name, whether it is there,
        and where it is or what to do about it. Asked of the class, for which no recorder has
        to run, with the settings that a recorder would have. With None the command says that
        JobOS cannot check what the module needs. The modules of JobOS are not asked:
        `jobos.client.recorder.needs` knows what they need."""
        return None


class Rounds:
    """The rounds of a feeder's loop: how much time there was from one to the next, how much of it
    the computer slept, and by how much its clock was set.

    Where all processors are at work, a loop can wait ten seconds and more for one of them. By a
    single clock that looks like a sleep. So there are two: `clock` goes on while the computer
    sleeps, and `running` stands still then. Nobody who sets the computer's clock moves either.

    `wall` is the clock that is set, by hand or by the network. The files are named by it, and what
    follows on a leap has no place in the file that is open: that one would say of it that it was an
    hour earlier or later. ffmpeg does not see to it. It cuts a file where the present period is
    less far on than at its last look, and an hour back or forward is just as far. It dates the
    pictures of a Mac by that clock as well, and after a leap back it puts all of them at one moment
    until the next key frame, which can take minutes."""

    def __init__(self, clock, running, wall) -> None:
        self.clocks = clock, running, wall
        self.last = clock(), running(), wall()

    def next(self) -> tuple[float, float, bool]:
        """Begin another one: the present moment by `clock`, the seconds since the last one, and
        whether the feeder has to end, because the computer slept, nobody ran it for long or the
        clock was set. The last of these is said in the log."""
        before, self.last = self.last, tuple(clock() for clock in self.clocks)
        passed, ran, showed = (now - then for now, then in zip(self.last, before))
        leapt = showed - passed
        if abs(leapt) > SLEPT_SECONDS:
            say(f"the clock was set {'back' if leapt < 0 else 'forward'} by {abs(round(leapt))} s, "
                "so a new file begins")
        return (self.last[0], passed, passed - ran > SLEPT_SECONDS or passed > STOOD_STILL_SECONDS
                or abs(leapt) > SLEPT_SECONDS)


# The sound feeder.

class Ending:
    """Whether a feeder has to end, because the screen is locked or recording is paused. Nothing of
    that time is to be recorded.

    The recorder ends its writers at either as well, but it can be held up at that moment. While
    other programs take every processor, Windows took up to 23 seconds to open a file for it that
    had just been written.

    `locked` says whether the screen is locked. Where the flag of a pause is, the environment says
    (`PAUSE_FLAG`), and without that word only `locked` is asked. Every flag counts, also that of a
    deletion and one whose time is over: the recorder judges what it says, and removes such a one
    before it starts a feeder. Here the flag is not opened, because it has just been written too.

    `tell` is called with the exit code as soon as a look has found one. That is for a system on
    which the recorder learns of the lock from this feeder alone."""

    def __init__(self, locked, tell: Callable[[int], None] = lambda code: None) -> None:
        self.locked, self.pause = locked, os.environ.get(PAUSE_FLAG)
        self.tell = tell
        self.code = 0           # the exit code of the feeder, once it has to end

    def look(self) -> int:
        """Ask once: the exit code with which the feeder has to end at this moment, 0 while it goes
        on. That of the screen asks before each picture (`feed_screen`), and that of the sound
        before it opens a device, because a pass that had looked before it came to that can have
        started it."""
        self.code = (LOCKED if self.locked() else
                     PAUSED if self.pause and os.path.exists(self.pause) else 0)
        if self.code:
            self.tell(self.code)
        return self.code

    def watch(self, over: threading.Event) -> None:
        """Ask again and again, until the feeder has to end or `over` is set. That is for a thread
        of the sound's feeder, whose loop waits for nothing while it reads the devices
        (`interleave`), and for one of a feeder of the screen that has to `tell` while its loop
        waits for the encoder or for a file."""
        while not over.wait(ASK_SECONDS):
            if self.look():
                return


def tell(code: int) -> None:
    """Say with which code of `NAMES` this feeder is about to end, so that the recorder knows it
    before that (`said`), or by 0 that it has looked and goes on.

    A feeder finishes its files first, and it can be waiting for the encoder, which has a file too.
    Either takes seconds on a disk that another program keeps busy. An exit code cannot be on time
    then, however the feeder ends: Linux hands it over once the last thread of the process is out of
    its call to the disk. The name of the process is on no disk, and nothing is left of it that
    somebody would have to remove."""
    try:
        Path("/proc/self/comm").write_bytes(NAMES[code])
    except OSError:
        pass            # The exit code says it later.


def said(program: subprocess.Popen) -> int | None:
    """The exit code of a program that the recorder has started, or the one with which a feeder has
    said that it is about to end (`tell`). None while the program goes on."""
    code = program.poll()
    return (told(program) or None) if code is None else code


def told(program: subprocess.Popen) -> int | None:
    """The code of `NAMES` that a feeder has told, None where it has not looked yet.

    Only a program whose end the recorder has not seen yet may be asked. Until then the system gives
    its number to no other one. A name that is none of `NAMES` says nothing."""
    if sys.platform != "linux":
        return None
    try:
        name = Path(f"/proc/{program.pid}/comm").read_bytes()
    except OSError:
        return None
    return next((code for code, one in NAMES.items() if name == one + b"\n"), None)


def interleave(sides, out, clock=time.perf_counter, sleep=time.sleep, follow_every=2.0,
               running=time.monotonic, wall=time.time, ended=lambda: False):
    """Write the two `sides` to `out` as one stereo stream of 16-bit samples that keeps to the
    clock, until the reader is gone, the computer has slept, its clock was set or `ended()` says
    that it is to end.

    A side has `read()`, which collects what its device has delivered, `take(n, more)`, which hands
    over at most n samples of that, and `follow()`, which moves to the system's default device
    when that has changed; `Samples` is the base for one. A side that has fewer samples than
    are due is filled up with silence: it has no device, or its device delivers nothing while
    nothing plays.

    `follow` is called again `follow_every` seconds after it has ended. It can take a moment to open
    a device, so it comes before the time of a round is taken: what the other device delivers
    meanwhile is due in that round. Nothing else is done in this loop: the devices keep the sound
    for a second at least until it is read, so whatever the loop waits for can cost sound on both
    sides.

    **After a longer hold-up a device may have lost some of the sound.** Where a side does not know
    which (`Samples.dated`), it is silent for the whole time. ffmpeg counts the samples, so what
    follows is where it belongs. But it cuts the files by the clock (`Capture.lasting`), at the
    first samples that come after a boundary. Where one was passed meanwhile, all that is due, sound
    or silence, would stand at the beginning of the new file, and everything behind it would be late
    by as much. So nothing is written then, and that time is in neither file. ffmpeg can have had no
    turn either, and take what was written before the boundary only after it. So this goes out in
    short pieces, each once ffmpeg has taken most of those before it, and ends where a boundary is
    passed. Nor is anything written for a time before the first block of the stream: ffmpeg names
    the first file when that comes.

    `clock`, `running` and `wall` are those of `Rounds`. By the last ffmpeg cuts.
    """
    rounds, period = Rounds(clock, running, wall), wall() // ring.PERIOD
    start = follow_at = rounds.last[0]
    sent, begun = 0, False
    while True:
        if clock() >= follow_at:
            for side in sides:
                side.follow()
            follow_at = clock() + follow_every
        sleep(0.04)
        now, passed, over = rounds.next()
        # The time since the last round and whether a boundary was passed in it belong together.
        before, period = period, wall() // ring.PERIOD
        if over or ended():
            return
        late = passed > HELD_UP_SECONDS
        for side in sides:
            side.read()
            if late and not side.dated:
                side.forget()
        # The loop can have had no turn while it read. What the devices delivered since `now` is
        # there as well then, and due in the next round.
        more = int((clock() - now) * RATE)
        # The stream runs 100 ms behind the clock, so that samples a device delivers late
        # still find their place.
        due = int((now - start - 0.1) * RATE) - sent
        if due <= 0:
            continue
        block = array.array("h", bytes(4 * due))
        for channel, side in enumerate(sides):
            if side.dated or not late:
                samples = side.take(due, more)
                block[channel:2 * len(samples):2] = samples
        if late and (period != before or not begun):
            sent += due
            continue
        data, piece = block.tobytes(), 4 * (RATE // 10)
        try:
            for at in range(0, len(data), piece):
                if late and wall() // ring.PERIOD != period:
                    break
                out.write(data[at:at + piece])
            out.flush()
        except OSError:
            return
        sent += due
        if not begun:
            start, begun = start + clock() - now, True


class Samples:
    """One side of the sound as `interleave` takes it: the samples its device has delivered
    and that no stream has taken yet."""

    dated = False
    """Whether `read` knows when a device heard what it has kept, and puts silence where a part of
    it is missing."""

    def __init__(self):
        self.samples = array.array("h")

    def take(self, count, more=0):
        """At most `count` samples, oldest first.

        A device whose clock runs ahead of the computer's delivers more than the stream takes.
        Once more than half a second has piled up, all but the newest tenth of a second is
        dropped: the stream skips once and does not fall further and further behind. The newest
        `more` samples are not part of that. They have come since the moment up to which `count`
        reaches.
        """
        samples = self.samples[:count]
        del self.samples[:count]
        if len(self.samples) > RATE // 2 + more:
            del self.samples[:-(RATE // 10 + more)]
        return samples

    def forget(self):
        """Have silence in the place of what was delivered: a tenth of a second, by which the stream
        is behind the clock."""
        self.samples = array.array("h", bytes(2 * (RATE // 10)))


# The screen feeder.

def one_picture(command, size):
    """The output of a command that writes one picture of `size` bytes, or None when it wrote
    anything else."""
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              timeout=20, **HIDDEN)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if len(done.stdout) == size else None


def differs(before, after) -> bool:
    """Whether two pictures of one size differ by more than a clock and a mouse pointer do.

    One byte in 997 is compared, and the pictures differ when more than a fiftieth of those do.
    """
    pairs = list(zip(before[::997], after[::997]))
    return sum(a != b for a, b in pairs) > len(pairs) / 50


SAID_BYTES = 4096
"""How much is kept of what a grabbing program says."""

PIECE_BYTES = 65536
"""How much of a picture `Steady` reads at a time, which is what a pipe holds on Linux. That much
stays in the cache of a processor from one read to the next."""


GRABBING: set[subprocess.Popen] = set()
"""The programs that write pictures for this process (`Grabber`), for whoever sees to their priority
(`windows.take_turns`)."""


class Grabber:
    """A program that writes pictures of `size` bytes to its standard output, a thread that keeps
    the newest whole one, and a thread that reads what the program says meanwhile.

    A pipe holds 4 KB on Windows and 64 KB elsewhere, and a program that has said as much waits at
    its next word until somebody reads. No picture comes from it then. ffmpeg says a line whenever
    two pictures fall into one tenth of a second, which on a busy computer happens every few
    seconds."""

    def __init__(self, command, size, changed=None, **options):
        """`changed` is the condition that is notified of each picture and of the end, for whoever
        reads several programs. `options` are more words for `Popen`."""
        self.changed = changed or threading.Condition()
        self.picture, self.count, self.ended, self.said = None, 0, False, b""
        self.size = size
        self.process = self.begin(command, **options)
        GRABBING.add(self.process)
        # What its two threads read: the pictures, once there is a pipe for them, and its words.
        self.out, self.err = None, self.process.stderr
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.listener = threading.Thread(target=self.listen, daemon=True)
        self.reader.start()
        self.listener.start()

    def begin(self, command, **options) -> subprocess.Popen:
        return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, bufsize=0, **HIDDEN, **options)

    def pictures(self):
        """What the pictures are read from."""
        return self.process.stdout

    def read(self):
        """The reader thread: one whole picture after the other, until the pipe ends."""
        self.out = self.pictures()
        while (picture := self.next_picture()) is not None:
            with self.changed:
                self.picture, self.count = picture, self.count + 1
                self.changed.notify()
        with self.changed:
            self.ended = True
            self.changed.notify()

    def next_picture(self) -> bytearray | None:
        """The next one that is to be handed over, in a room of its own. None once the pipe has
        ended."""
        picture = bytearray(self.size)
        return picture if self.fill(memoryview(picture)) else None

    def fill(self, window: memoryview) -> bool:
        """Read until `window` is full. Returns whether the pipe had that much."""
        while len(window):
            got = self.out.readinto(window)
            if not got:
                return False
            window = window[got:]
        return True

    def listen(self):
        """The other thread: what the program says, until it ends. Of what it has said since its
        last picture the beginning is kept."""
        told = 0
        while words := self.err.read(SAID_BYTES):
            with self.changed:
                if self.count != told:
                    self.said, told = b"", self.count
                self.said = (self.said + words)[:SAID_BYTES]

    def newest(self, seen, wait):
        """The newest picture and its number, after waiting up to `wait` seconds for one whose
        number is not `seen`."""
        with self.changed:
            if self.count == seen and not self.ended:
                self.changed.wait(wait)
            return self.picture, self.count

    def why(self) -> str:
        """The first line that the program has said since its last picture, or else its exit code.
        Call it only once `ended` is set."""
        self.listener.join(5)   # it reads until the pipe ends, which it does with the process
        said = self.said.decode(errors="replace").strip().splitlines()
        return said[0] if said else f"exit {self.process.wait()}"

    def close(self):
        if WINDOWS:
            from jobos.client.recorder import windows
            windows.last_turn(self.process)
        self.process.kill()
        self.process.wait()
        GRABBING.discard(self.process)
        for thread in (self.reader, self.listener):
            thread.join(5)      # it reads until the pipe ends, which it does with the process
        for thread, pipe in ((self.reader, self.out), (self.listener, self.err)):
            if pipe and not thread.is_alive():
                # Only now: a pipe closed under its reader hands its number to the next file that
                # is opened, and the reader would then take that file's data.
                pipe.close()


@functools.cache
def library(ffmpeg: str) -> tuple[int, int] | None:
    """The version of libavutil in this ffmpeg, None where it does not say it. The releases are told
    by it, because a build can call itself by any name."""
    try:
        said = subprocess.run([ffmpeg, "-version"], stdin=subprocess.DEVNULL, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=30, **HIDDEN).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.search(r"^libavutil +(\d+)\. *(\d+)\.", said, re.MULTILINE)
    return found and (int(found[1]), int(found[2]))


class OneForSeveral:
    """One program that writes the pictures of several screens, each into a pipe of its own, for the
    parts of a `Together`. That one starts and ends the grabber of each part by itself, and does not
    know that they have one program."""

    def __init__(self, command, sizes: Sequence[int], pipe) -> None:
        """`command` makes the command from the names of the pipes, one for each of `sizes`, which
        are the bytes of a picture. `pipe` makes a pipe: its name, and a function that waits until
        a program has opened it for writing and returns the end to read from."""
        self.command, self.sizes, self.pipe = command, sizes, pipe
        self.process: subprocess.Popen | None = None
        self.untaken: dict[int, _OfSeveral] = {}

    def grabber(self, number: int, changed: threading.Condition) -> Grabber:
        """The grabber of the screen with this number. Who asks a second time does it because the
        program has ended, and gets one of a new program. That end was one for the other screens as
        well, and they find theirs here."""
        if self.process is None or self.process.poll() is not None:
            for one in self.untaken.values():
                one.close()
            made = [self.pipe() for _ in self.sizes]
            self.process = subprocess.Popen(
                self.command([name for name, _ in made]), stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, bufsize=0, **HIDDEN)
            first = None
            for at, (one, (_, opened)) in enumerate(zip(self.sizes, made)):
                self.untaken[at] = _OfSeveral(self.process, opened, one, changed, first)
                first = first or self.untaken[at]
            threading.Thread(target=self.release, daemon=True,
                             args=(self.process, [name for name, _ in made])).start()
        return self.untaken.pop(number)

    @staticmethod
    def release(process, names) -> None:
        """Once the program has ended, open and close each pipe that it never opened. Whoever waits
        for that would wait for ever, and finds the end of the pictures so."""
        process.wait()
        for name in names:
            try:
                os.close(os.open(name, os.O_WRONLY | getattr(os, "O_NONBLOCK", 0)))
            except OSError:
                pass        # the program had opened it


class _OfSeveral(Grabber):
    """The pictures of one screen from a program that writes those of others as well."""

    def __init__(self, process, opened, size, changed, first) -> None:
        """`first` is the one that hears what the program says, None where this is it."""
        self.opened, self.first = opened, first
        super().__init__(process, size, changed)

    def begin(self, command, **options):
        return command      # it runs already

    def pictures(self):
        return self.opened()

    def listen(self):
        if self.first:
            self.err = None     # the first one reads it, and closes it
        else:
            super().listen()

    def why(self):
        return self.first.why() if self.first else super().why()


WHOLE_SECONDS = 5.0
"""How long the picture of several screens waits for the one that has none yet."""

RUNS_SECONDS = 5.0
"""A program that has been started again and has not ended for so long has its screen back, also
where nothing changes there. One that cannot begin ends within that time."""


class Part(NamedTuple):
    """One screen in the picture of several."""

    command: list[str] | Callable[[threading.Condition], Grabber]
    """The program that writes the pictures of this screen as NV12, in the size of its place, or a
    function that starts it, or that gives the grabber of the screen from a program that it shares
    with others (`OneForSeveral`). It gets the condition that is notified of each picture
    (`Grabber`)."""
    place: tuple[int, int, int, int]
    """Left, top, width and height in the whole picture, all of them even."""


class _Grabbed:
    """The program of one part, and what `Together` knows of it."""

    def __init__(self, part: Part, changed: threading.Condition, now: float) -> None:
        self.command, self.place = part
        self.changed = changed
        self.shown = self.delivered = False     # whether its place has a picture, and its own one
        self.failing: float | None = None       # since when its program does not run
        self.tries, self.again_at = 0, 0.0
        self.start(now)

    def start(self, now: float) -> None:
        _, _, width, height = self.place
        self.grabber = self.command(self.changed) if callable(self.command) else \
            Grabber(self.command, width * height * 3 // 2, self.changed)
        self.started, self.taken = now, 0
        # While the program is silent: when its screen is looked at the next time, the seconds from
        # then to the time after, and what was seen there last, until it is in the whole picture.
        self.look_at, self.pause = now + FIRST_SECONDS, AGAIN_SECONDS
        self.seen: bytes | None = None
        self.fresh = False

    def news(self) -> bytes | None:
        """The picture that is not in the whole one yet, if there is one."""
        if self.grabber.count != self.taken:
            self.taken, self.delivered, self.fresh = self.grabber.count, True, False
            return self.grabber.picture
        if self.fresh:
            self.fresh = False
            return self.seen
        return None

    def has_news(self) -> bool:
        return self.fresh or self.grabber.count != self.taken


class Together:
    """The programs of several screens as the one grabber that `feed_screen` reads. What it hands
    over is the picture of all of them, a new one as soon as one program has written another.

    The screens do without each other. While others go on, a program that has ended is started
    again, and its screen keeps the last picture. Where it cannot go on for `UNABLE_SECONDS`, the
    feeder ends with `CANNOT_GRAB` (`over`), so that the screens are read the other way. Only when
    none of them runs has the whole ended, as one program does.

    A program that hands over changes alone can be silent before a screen on which nothing changes.
    `still` is a command that writes one picture of all screens as they are now, from which such a
    screen has its picture. As `feed_screen` does for one screen, it is looked at again to find out
    a program that is silent although its screen does change, here ever more seldom and by a thread,
    because the other screens can be at work.

    The first picture is handed over once every screen has one, or after `patience` seconds, which
    are `WHOLE_SECONDS` where nobody says them. The place of a screen without one is black then."""

    def __init__(self, parts: Sequence[Part], size: tuple[int, int], still=None, pause=0.0,
                 clock=time.monotonic, patience: float | None = None) -> None:
        """`size` is the width and the height of the whole picture, both even. `pause` is the least
        time in seconds from one to the next. What the screens hand over within it is in one, so
        two that both change do not make twice the pictures."""
        self.width, self.height = size
        self.clock, self.still = clock, still
        self.patience = WHOLE_SECONDS if patience is None else patience
        self.pause, self.next_at = pause, float("-inf")
        light = self.width * self.height
        self.whole = bytearray(b"\x10" * light + b"\x80" * (light // 2))
        self.count = 0
        self.over: int | None = None    # with which exit code the feeder has to end
        self.changed, self.closed = threading.Condition(), threading.Event()
        self.began = clock()
        self.parts = [_Grabbed(part, self.changed, self.began) for part in parts]
        self.asker = threading.Thread(target=self.watch, daemon=True)
        if still:
            self.asker.start()

    @property
    def ended(self) -> bool:
        return all(one.failing is not None for one in self.parts)

    @property
    def delivered(self) -> bool:
        """Whether one of the programs has written a picture, which a look at `still` is not."""
        return any(one.delivered for one in self.parts)

    def newest(self, seen, wait):
        """As `Grabber.newest`. It is one object each time, and changes in this call alone."""
        with self.changed:
            if self.count == seen and not any(one.has_news() for one in self.parts) \
                    and not self.ended:
                self.changed.wait(wait)
        self.closed.wait(max(self.next_at - self.clock(), 0))
        with self.changed:
            news = [(one, picture) for one in self.parts if (picture := one.news()) is not None]
        for one, picture in news:
            self.put(picture, one.place)
            one.shown = True
        self.mend()
        shown = [one.shown for one in self.parts]
        if any(shown) and (news or not self.count) and (
                all(shown) or self.clock() - self.began >= self.patience):
            self.count, self.next_at = self.count + 1, self.clock() + self.pause
        return self.whole if self.count else None, self.count

    def mend(self) -> None:
        """Start the programs anew that have ended, each after a pause, as long as another runs."""
        now = self.clock()
        for one in self.parts:
            if one.grabber.ended and not one.has_news():
                if one.failing is None:
                    one.failing, one.tries = now, 0
                    say("a screen is out of reach:", one.grabber.why())
                if not one.again_at:
                    one.again_at = now + REPEAT_SECONDS * min(2.0, 2.0 ** (one.tries - 1))
            elif one.failing is not None and (one.taken or now - one.started >= RUNS_SECONDS):
                one.failing = None
        for one in self.parts if not self.ended else ():
            if one.failing is None or not one.again_at:
                continue
            if now - one.failing >= UNABLE_SECONDS:
                self.over = CANNOT_GRAB
            elif now >= one.again_at:
                one.grabber.close()
                one.tries, one.again_at = one.tries + 1, 0.0
                one.start(now)

    def why(self) -> str:
        """As `Grabber.why`, of the first program that does not run."""
        return next((one.grabber.why() for one in self.parts if one.grabber.ended),
                    "its picture stands still while the screen changes")

    def close(self) -> None:
        self.closed.set()
        for one in self.parts:
            one.grabber.close()
        if self.asker.is_alive():
            self.asker.join(5)

    # The screens whose programs are silent.

    def watch(self) -> None:
        """The thread that looks at them."""
        while not self.closed.is_set():
            self.ask()
            self.closed.wait(0.25)

    def ask(self) -> None:
        """Look at all screens where one is due whose program runs and has written nothing."""
        now = self.clock()
        with self.changed:
            silent = [(one, one.grabber) for one in self.parts
                      if not one.grabber.count and not one.grabber.ended and now >= one.look_at]
        if not silent:
            return
        found = one_picture(self.still, len(self.whole))
        with self.changed:
            for one, grabber in silent:
                one.look_at, one.pause = one.look_at + one.pause, 2 * one.pause
                if found is None or grabber.count or one.grabber is not grabber:
                    continue
                picture = self.cut(found, one.place)
                if one.seen is not None and differs(one.seen, picture):
                    self.over = NO_PICTURE
                one.seen, one.fresh = picture, True
            self.changed.notify()

    # The rows of a screen in the whole picture.

    def rows(self, place):
        """Where each begins: first those of the light, and then the half as many of the color, in
        which two bytes stand for two pixels."""
        left, top, _, height = place
        for plane, first, count in ((0, top, height),
                                    (self.width * self.height, top // 2, height // 2)):
            for row in range(first, first + count):
                yield plane + row * self.width + left

    def put(self, picture, place) -> None:
        """Put the picture of a screen into its place. With 1,920 by 1,080 pixels that takes about a
        millisecond."""
        whole, source, width, at = memoryview(self.whole), memoryview(picture), place[2], 0
        for start in self.rows(place):
            whole[start:start + width] = source[at:at + width]
            at += width

    def cut(self, whole, place) -> bytes:
        """What a picture of all screens has in the place of one."""
        source = memoryview(whole)
        return b"".join(source[start:start + place[2]] for start in self.rows(place))


def element(ident: str, *content: bytes, more: int = 0) -> bytes:
    """One element of a Matroska stream: which one it is, its length, and its content, of which
    `more` bytes are still to be written behind this."""
    length = sum(map(len, content)) + more
    return b"".join((bytes.fromhex(ident), (1 << 56 | length).to_bytes(8, "big"), *content))


class Dated:
    """The output of a screen feeder that gives each picture its time.

    ffmpeg dates raw pictures in whole ticks of their rate, which are tenths of a second for ten
    pictures a second. Where they arrive near the middle of a tenth, two fall into one and none into
    the next, and the film moves in jerks for as long as the feeder runs. A Matroska stream says the
    time of each to the millisecond. It says the size, the form and the rate of the pictures as
    well, so the writer's ffmpeg needs no word about them (`-f matroska -i -`).
    """

    def __init__(self, out, width, height, form, fps, clock=time.monotonic):
        """`form` is the four letters by which ffmpeg knows the form of a raw picture, such as
        `b"I420"`."""
        def number(value):
            return int(value).to_bytes(8, "big")
        self.out, self.clock, self.began = out, clock, None
        picture = element("B0", number(width)) + element("BA", number(height)) \
            + element("2EB524", form)                                       # its color space
        track = b"".join((
            element("D7", b"\1"), element("73C5", b"\1"), element("83", b"\1"),     # one video
            element("86", b"V_UNCOMPRESSED"),
            element("23E383", number(1e9 / fps)),                           # nanoseconds
            element("E0", picture)))
        # The segment has no end that is known beforehand.
        self.head = b"".join((element("1A45DFA3", element("4282", b"matroska")),
                              bytes.fromhex("18538067 01FFFFFFFFFFFFFF"),
                              element("1654AE6B", element("AE", track))))

    def write(self, picture) -> None:
        """Write one picture with the present time, as a cluster of its own."""
        now = self.clock()
        if self.began is None:
            self.began = now
            self.out.write(self.head)
        stamp = element("E7", round((now - self.began) * 1000).to_bytes(8, "big"))
        # A block of the first track, no time beyond that of the cluster, and a picture that needs
        # no other one.
        block = element("A3", b"\x81\0\0\x80", more=len(picture))
        self.out.write(element("1F43B675", stamp, block, more=len(picture)))
        self.out.write(picture)

    def flush(self) -> None:
        self.out.flush()


class Steady(Grabber):
    """A program that hands over a picture at every tick of its rate, whether or not the screen has
    changed, as ffmpeg does on X11. One that equals the picture before it is passed over, so what
    comes from here are the changes, as from the programs of the other systems.

    Most of the time nothing changes, and this reader is then most of the work of the feeder. So
    each piece of a picture is held against its place in the one before as soon as it is read, and
    all of them are read into one small room. A picture gets a room of its own at the first piece
    that differs."""

    def read(self):
        self.room = memoryview(bytearray(PIECE_BYTES))
        super().read()

    def next_picture(self):
        before, same = self.picture or b"", 0
        while True:
            got = self.out.readinto(self.room[:self.size - same])
            if not got:
                return None
            if not before.startswith(self.room[:got], same):
                break
            # At the end of a picture in which nothing differed the next one begins.
            same = (same + got) % self.size
        picture = bytearray(self.size)
        window = memoryview(picture)
        window[:same], window[same:same + got] = memoryview(before)[:same], self.room[:got]
        return picture if self.fill(window[same + got:]) else None


FILM_ENDS = "JOBOS_FILM_ENDS"
"""What the environment of a feeder calls the moment at which its film is over at the latest
(`film_ends`)."""


def film_ends(env: Mapping[str, str]) -> float | None:
    """The moment of the wall clock at which a feeder ends at the latest whose encoder writes one
    film, as the recorder says it in the feeder's environment (`supervisor.Writer.start`). None for
    a feeder that goes on from file to file, and where no recorder has said it."""
    try:
        return float(env[FILM_ENDS])
    except (KeyError, ValueError):
        return None


def feed_screen(command, size, out, still=None, same_screen=lambda: True, final=(),
                clock=time.monotonic, sleep=time.sleep, strict=False, judge=None, plain=None,
                steady=False, running=time.monotonic, wall=time.time, until=None,
                ended=lambda: 0):
    """Write the pictures of the grabbing program `command` to `out`: each new one, and the
    last one again after `REPEAT_SECONDS` without a new one. Returns the feeder's exit code.
    `command` can also be a function that starts the program, or several, and returns what stands
    for them (`Together`). It is called for each new start. Where the program ran before that, what
    stands for it says in `started` since when.

    The loop ends with 0 when the reader is gone, when `same_screen()` says that the screen has
    another shape now, when the computer has slept or its clock was set, and when the screen has
    been out of reach for `LOST_SECONDS` after pictures had come. It ends with `NO_PICTURE` when no
    picture came at all. A grabber that ends is started again, unless its exit code is one of
    `final`, which is then returned at once.

    `still` is a command that writes one picture of the screen as it is now. It supplies the
    first picture of a screen that does not change, for a grabber that delivers changes only.
    It also finds out a grabber that stays silent although the screen does change, which ends
    the loop with `NO_PICTURE` too.

    `strict` is for a system that has another way of reading the screen. A grabber that ends by
    itself within `UNABLE_SECONDS` of the feeder's start, before a picture has come from it,
    is then not started again: the loop ends at once with `CANNOT_GRAB`. A picture that
    `still` supplied meanwhile changes nothing in that.

    `judge` is a `front.Judge`, which says of each picture whether it may be written, and `plain`
    the picture of `size` bytes that is written in the place of one that may not: at once, and
    again after `REPEAT_SECONDS`. The judge is asked after a picture has arrived, and again before
    that picture is written again. It has to know when the picture was taken, and a raw picture does
    not say so. What is certain is that it was not taken before its program was started. So once
    what was left out has gone, the grabbing program is ended and started anew, as at the feeder's
    own start, and the first picture of the new one is the next that is written. While the judge
    holds the pictures (`front.Judge.holds`) nothing is written, and the newest one after that.
    Where the window for which they waited has gone without a word, the program is started anew
    instead (`front.Judge.missed`). Without a judge every picture is written, and so it is with one
    that finds nothing to leave out.

    `steady` is for a program that goes on handing over pictures while nothing changes (`Steady`).

    `clock`, `running` and `wall` are those of `Rounds`. A loop that was held up goes on with the
    newest picture, which gets the time at which it is written. Where the judge has missed something
    meanwhile (`front.Judge.missed`), the program is started anew: a picture that waits to be read
    can show what nobody has seen. Where the time for a new file came meanwhile, by `wall`, the
    feeder ends: its film is over, and nobody would find a picture that it gets long after its
    period, nor delete it (`ring.LATE_SECONDS`).

    `until` is the moment of `wall` at which the film is over at the latest (`film_ends`). The
    feeder ends then, also where the recorder has no turn to end it. The time up to that is counted
    by `clock`, because somebody can set the other one meanwhile.

    `ended` gives the exit code with which the feeder has to end at this moment, as once the screen
    is locked, and 0 while it goes on (`Ending.look`). It is asked before each picture is written.
    The picture in hand can show the lock screen then, and the page of a day opens at the last one
    of the film.
    """
    def begin():
        # In this order: no picture of the program was taken before that moment.
        now = clock() if judge else None
        one = command() if several else (Steady if steady else Grabber)(command, size)
        return getattr(one, "started", now), one
    several = callable(command)
    (started, grabber), seen, picture, taken = begin(), 0, None, None
    rounds, period = Rounds(clock, running, wall), wall() // ring.PERIOD
    began = good = checked = rounds.last[0]
    over_at = float("inf") if until is None else began + until - wall()
    ask_at, given, restarts, grabbed = good + FIRST_SECONDS, False, 0, False
    plain_at = None     # when the next plain picture is due, None while the film is not plain
    try:
        while True:
            found, count = grabber.newest(seen, judge.wait() if judge else REPEAT_SECONDS)
            now, passed, over = rounds.next()
            before, period = period, wall() // ring.PERIOD
            if over or passed > SLEPT_SECONDS and period != before or now >= over_at:
                return 0
            if passed > SLEPT_SECONDS:
                good += passed      # nobody could look for a picture meanwhile
            if several and grabber.over is not None:
                say("the screen is out of reach:", grabber.why())
                return grabber.over
            if count != seen:
                # The grabber delivers, so `still` has nothing left to do.
                picture, seen, good, ask_at, restarts = found, count, now, None, 0
                taken, grabbed = started, grabbed or not several or grabber.delivered
            elif grabber.ended:
                if final and grabber.process.wait() in final:
                    say(grabber.why())
                    return grabber.process.returncode
                if strict and not grabbed and now - began <= UNABLE_SECONDS:
                    say("the screen is out of reach:", grabber.why())
                    return CANNOT_GRAB
                # Another desktop is in front for a while, or the graphics driver restarted.
                if now - good > LOST_SECONDS:
                    return 0 if picture or grabbed else NO_PICTURE
                if not restarts:
                    say("the screen is out of reach:", grabber.why())
                grabber.close()
                sleep(REPEAT_SECONDS * min(2.0, 2.0 ** (restarts - 1)))
                restarts += 1
                (started, grabber), seen = begin(), 0
            elif still and ask_at is not None and now >= ask_at:
                shown = one_picture(still, size)
                if given and shown and differs(picture, shown):
                    return NO_PICTURE
                if shown:
                    picture, taken, given, good = shown, started, True, now
                ask_at = clock() + AGAIN_SECONDS        # taking that picture took time
            elif picture is None and now - good > LOST_SECONDS:
                return NO_PICTURE
            elif steady and picture is not None:
                good = now      # the program runs, and has nothing new to hand over
            # Several screens are asked for with each picture. Of one that has moved a program goes
            # on handing over pictures, and the judge looks for its windows where it was before.
            if several or now - checked >= 1:
                checked = now
                if not same_screen():
                    return 0
            due = picture
            if judge:
                # Also without a picture: the program can be too old before it has handed one over.
                allowed = judge.allows(started if picture is None else taken)
                if judge.missed(started):
                    # Asked behind that look, because this process can have had no turn since the
                    # picture was read, as while a single one was taken.
                    grabber.close()
                    (started, grabber), seen, picture, given = begin(), 0, None, False
                    good = clock()
                    ask_at = good + FIRST_SECONDS
                    continue
                if picture is not None:
                    plain_at = None if allowed else now if plain_at is None else plain_at
                if plain_at is not None:
                    due = None
                    if now >= plain_at:
                        due, plain_at = plain, now + REPEAT_SECONDS
                elif judge.holds():
                    due = None
                if not allowed and judge.gone():
                    # What is in hand is never written any more. Where the program was started
                    # before the end of what was left out, neither is anything that it hands over.
                    if not judge.allows(started):
                        grabber.close()
                        (started, grabber), seen = begin(), 0
                    picture, given = None, False
                    good = clock()
                    ask_at = good + FIRST_SECONDS
            if due is not None:
                if code := ended():
                    return code
                try:
                    out.write(due)
                    out.flush()
                except OSError:
                    return 0
    finally:
        grabber.close()
