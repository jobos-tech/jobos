"""How the words that stood on the recorded screens are read: which pictures of a recording are
read, the process that reads them, and the thread of the server that starts it.

A recording of five minutes has about sixty key frames, one every five seconds. Most of them show
what the one before them showed, and a recognizer takes seconds for one. So `get_out` makes a small
gray copy of each, in which a dot stands for 12 by 12 pixels, and `choose` goes by how many dots of
two copies differ. That tells what happened on the screen between them. On recorded screens of 1920
by 1080 pixels, whose copies have 14,400 dots, it was

    nothing changed, or the last digit of a clock did        0
    a text cursor appeared                                   2
    a word of seven letters was written in a small font     14
    one word was replaced                                   29
    one more line was written                               56
    a text was scrolled by three lines                   1,489
    another window came to the front                     2,868

and a mouse pointer that was moved is reckoned to change ten at most, five where it was and five
where it is.

Reading is heavy, so it is done in a process of its own, which is started for one go at one
recording and ends with it. A recording is read in two goes at most. The first reads `FIRST` of the
chosen pictures, the last one and those that stood the longest, and the second the others. `Go` says
what the process does, and how it holds itself back.

The process and the server tell each other everything in one directory, the process's working
directory, in which the pictures lie as well:

    task.json     what is to be done: the recording, the go, the settings, and the pictures that
                  wait where an earlier go chose them. The server writes it.
    stage.json    the stage that the process is in, written before it begins: `pictures`,
                  `engine`, `picture` with the moment of the picture, or `rest`
    read.json     what it has read so far, as `screen_text.Texts.write` takes it, written anew
                  after each picture
    outcome.json  how it ended, and how much rest it still owes. Without this file it did not come
                  to its end.
    enough        an empty file, which the server writes to have the process end after the picture
                  that it reads
    hurry         an empty file, which is there while somebody waits for what the process reads: it
                  takes no rest then, and owes it
    alone         an empty file, which is there while nobody is at the computer: it takes no rest
                  then, and owes none

Each of them is written in one step. No word that was read leaves the directory but by the hand of
the server, which puts the words into its records. What the process prints is dropped, because a
recognizer may print what it reads.

`Pass` is what the server does: it looks for a recording that is due, starts the process for it,
takes over what it reads, and sees that the directory is gone when it has ended. One process runs at
a time. The newest recording comes first, and no second go is made while a first one is due. Between
two recordings it goes over words that were kept before (`_renew`).

Somebody can wait for the words of a recording (`jobos.server.present`). Then that one goes before
all others, and no rest lies before it or in it. Every second of rest that was left out is taken
afterward, so the reading takes no more of the processor in all.

The rests are for whoever works at the computer. While nobody is there (`jobos.server.unattended`)
none is taken and none is owed. The reading has one whole processor then and no more, because a
recognizer is given one thread (`text_engines.environment`). When somebody comes back, the picture
that is being read is finished, and the rest after it is taken as ever.

While the battery of the computer is low (`jobos.server.battery`) no process is started, and one
that runs ends after the picture that it reads. Only the first go at a recording for whose words
somebody waits is made then.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Collection, Iterable, Iterator

import jobos
from jobos import files, paths, programs
from jobos.server import archive, battery, engines, memory, text_engines, transcribe
from jobos.server.archive import JPEG_COLORS, Archive, ArchiveError, ffmpeg_input
from jobos.server.store import Store

log = logging.getLogger("jobos.server.text_pass")
# As for the engines: the server has a log that takes this, and where a program runs a server
# without one, Python would print the warnings on that program's standard error.
log.addHandler(logging.NullHandler())

KEPT = 80
"""How many pictures are got out of one recording at the most. A whole one has about sixty, and a
file that a paired computer sent can have any number."""

FAINT = 4
"""By how much, of 255, a dot may differ between two copies and count as the same. The encoder
draws a screen on which nothing changes a little differently from picture to picture, and no dot of
the copies differed by more then."""

SAME = 16
"""In how many dots two copies may differ and count as the same screen: more than a text cursor and
a pointer that was moved change together. Some letters are as few, so the last picture of the same
screen is the one that is read (`choose`)."""

WIDE = 4
"""How many dots wide a change has to be for writing to have gone (`went`): wider than a pointer or
a text cursor. A word of six letters in a small font is as wide."""

MANY = 0.1
"""The share of all dots from which on a change is taken for another window or another page."""

REST = 30_000
"""How long a screen that never stands still goes unread, in thousandths of a second."""

MOST = 20
"""How many pictures of one recording are read at the most."""

EVERY = 5_000
"""Thousandths of a second from one key frame to the next, as the recorder makes them."""

FIRST = 5
"""How many pictures the first go at a recording reads at the most."""

LONGEST = 600.0
"""The longest rest, in seconds. A stage is timed by a clock that on some systems goes on while the
computer sleeps, and one that a night lay in would otherwise be followed by a rest of days."""

STEP = 1.0
"""How many seconds of its rest the process sleeps before it looks whether it is to end."""

ROOM = 200_000_000
"""The bytes that a go at a recording may need in its working directory, for `KEPT` pictures of a
large screen."""

FORM = 1
"""The form of `task.json`. A server that goes on while JobOS is brought up to date starts a
process of the newer one, and the two may not write the task alike."""

OTHER_FORM = 65
"""The status of a process that found a task of another form and did nothing. This number and the
next are large because an engine can end the process with a small one: Python ends with 1 after an
error and with 2 for wrong arguments, and on Windows a program that aborts ends with 3."""

NOT_WRITTEN = 74
"""The status of a process that could not write into its working directory, so that it could not say
there what became of it."""

TASK, STAGE, READ, OUTCOME, ENOUGH, HURRY, ALONE = (
    "task.json", "stage.json", "read.json", "outcome.json", "enough", "hurry", "alone")

LOOK = 2.0
"""Seconds from one look of the server at the process to the next."""

SOON = 0.25
"""The same while somebody waits for the words of a recording."""

LOOKS = 300
"""For how many looks the process may be in one stage, which is ten minutes. A look that comes
sooner than `LOOK` after the one before it, because somebody waits or a recording has arrived,
counts for as much less. None counts for more: a computer that slept in the middle of a picture has
lost nothing."""

IDLE = 20.0
"""Seconds until the records are asked again for a recording that is due, where none was. While a
second go is made, they are asked as often whether one waits for its first."""

AGAIN = 600.0
"""Seconds until the reading is tried again where nothing can be read. Where nothing is installed
that could, it is `IDLE`: to look for the files of a package costs next to nothing, and whoever has
run `jobos words install` sees their first words that much sooner."""

HOUR = 3600.0
"""Seconds from one removal of the words that are past their limit to the next."""

SETTLE_SECONDS = 2
"""How long it is waited for a program that reads the records and so keeps in their log what was
left out of the words that were there. The server answers nobody else meanwhile."""

BACK_DAYS = 7
"""How many days back recordings are read where the setting `screen_text.back_days` does not say
it."""

UNREAD = "The pictures of this recording could not be got out."
"""Why a recording is given up whose file gives no pictures."""

SCREENS = "screens"
"""The name of this pass in `memory.Room`."""

READING = "reading a recording"
"""What it does, in the sentence that says that it waits for memory."""

UPDATED = ("JobOS was brought up to date while its server was running, and the two do not fit "
           "together. Start the server again: with `jobos server autostart on` where it starts at "
           "login, and otherwise with `jobos server stop` and `jobos server run`.")
"""Why nothing is read where the process is of another JobOS than the server."""

WINDOWS = sys.platform == "win32"


@dataclass(frozen=True)
class Pictures:
    """The key frames of a recording, as `get_out` gives them."""

    moments: list[int]
    """When each was taken, in thousandths of a second from the first one."""

    copies: list[bytes]
    """The small gray copy of each, with a byte for each dot."""

    files: list[Path]
    """The JPEG file of each. It is the picture that `timeline.cut_frame` gives of its moment, byte
    for byte."""


def get_out(path: Path, directory: Path, ffmpeg: str) -> Pictures | None:
    """Get the key frames of the recording at `path` out into `directory`, where no picture is yet.
    `ffmpeg` is the program that the server's settings name. None where there are none to be had.

    It is one run with one thread, which writes three things of each key frame: the picture, its
    small copy and its time. A key frame that comes less than four seconds after the last one is
    passed over, so that a file of key frames alone gives no more pictures than any other.

    Raises OSError where ffmpeg cannot be started, which is no fault of the recording. What ffmpeg
    prints is dropped, and its status is not asked for: of a file that was cut off by a loss of
    power it gives the pictures that are there, and complains. `engines.stop_children` ends it.
    """
    keys = ("[0:v:0]select='isnan(prev_selected_t)+gte(t-prev_selected_t,4)',split[a][b];"
            f"[a]scale={JPEG_COLORS}[jpeg];"
            "[b]scale=ceil(iw/12):ceil(ih/12):flags=area,format=gray,split[c][d]")
    each = ("-frames:v", str(KEPT), "-fps_mode", "passthrough", "-threads", "1")
    # The name of the pictures is a pattern to ffmpeg, in which a percent sign is written twice.
    pictures = str(directory).replace("%", "%%")
    engines.run(
        [programs.find(ffmpeg) or ffmpeg, "-v", "error", "-nostdin", "-filter_complex_threads",
         "1", "-threads", "1", "-skip_frame", "nokey", *ffmpeg_input(path),
         "-filter_complex", keys,
         "-map", "[jpeg]", *each, "-c:v", "mjpeg", "-q:v", "4", str(Path(pictures, "%03d.jpg")),
         "-map", "[c]", *each, "-f", "rawvideo", str(directory / "small.gray"),
         "-map", "[d]", *each, "-enc_time_base", "1:1000000", "-f", "framecrc",
         str(directory / "times.txt")])
    return _got_out(directory)


def _got_out(directory: Path) -> Pictures | None:
    """What a run of `get_out` left in the directory. None where that is not at least one picture,
    and a small copy and a time for each."""
    try:
        listed = (directory / "times.txt").read_text(encoding="utf-8").splitlines()
        rows = [line.split(",") for line in listed if not line.startswith("#")]
        # The third number of a row is the time in millionths of a second, and the fifth is how
        # many bytes the copy has.
        times, size = [int(row[2]) for row in rows], int(rows[0][4])
        gray = (directory / "small.gray").read_bytes()
    except (OSError, ValueError, IndexError):
        return None
    files = sorted(directory.glob("*.jpg"))
    if len(files) != len(times) or len(gray) != size * len(times):
        return None
    return Pictures([(at - times[0]) // 1000 for at in times],
                    [gray[at:at + size] for at in range(0, len(gray), size)], files)


def differing(one: bytes, other: bytes) -> int:
    """In how many dots two small copies of the same size differ."""
    return sum(abs(a - b) > FAINT for a, b in zip(one, other, strict=True))


def went(one: bytes, two: bytes, read: Iterable[bytes]) -> bool:
    """Whether the small copies `one` and `two`, of two pictures one after the other, show writing
    that none of the pictures with the copies `read` has.

    Writing is a row of `WIDE` dots that are not all alike among themselves, as those of an empty
    page are. It has gone where the first and the last of them look the same in both pictures and
    are others in every picture that is read. The dots between are not asked for: of two words in
    one place some dots are alike by chance. So a word that was deleted has gone, and so has one
    with another in its place. One that came has taken an empty place, which is no loss."""
    dots: Iterable[int] = range(len(two))
    for copy in read:
        dots = [dot for dot in dots if abs(two[dot] - copy[dot]) > FAINT]
    others = {dot for dot in dots if abs(one[dot] - two[dot]) <= FAINT}
    return any(dot + WIDE - 1 in others and _uneven(two[dot:dot + WIDE]) for dot in others)


def _uneven(row: bytes) -> bool:
    return max(row) - min(row) > FAINT


def end_after(last: int, lasted: int | None) -> int:
    """Where the stretch of the last key frame ends, which came at `last`: `EVERY` after it, or
    already where the recording ended. `lasted` is for how many seconds that went on, None where it
    is not known. It is a whole number and can lie before the last picture, for which a second is
    left in any case."""
    end = last + EVERY if lasted is None else min(last + EVERY, 1000 * lasted)
    return max(end, last + 1000)


def choose(moments: list[int], differ: Callable[[int, int], int], dots: int, end: int,
           went: Callable[[int, int, list[int]], bool]) -> list[list[int]]:
    """Which key frames of a recording are read, as `[at, from, to]`, in the order of time.

    `moments` are the key frames, in thousandths of a second from the first one. `differ(i, j)`
    says in how many dots the copies `i` and `j` differ, and `dots` how many a copy has. `end` is
    where the stretch of the last one ends.

    A picture is held against the last chosen one, and not against the one before it: whoever types
    slowly adds a letter or two from one key frame to the next, and only against the chosen picture
    do they add up. One that differs from it is chosen

    - where the screen rests: the next one is the same, or there is none;
    - where the screen goes: the next one differs in many dots, while the one before did not, so
      that this is the last sight of what somebody worked on;
    - where the screen never rests, as in a film, when the chosen one was last seen `REST` ago.

    The first one is always chosen, whatever the recording before it showed. So the words of a
    recording depend on that recording alone.

    Read is the last picture that is the same as the chosen one. The letters that somebody wrote
    after that can be too few dots for another screen, and only the later pictures have them. For
    the same reason a word can have stood on that screen and be gone in the last picture.
    `went(i, j, read)` says whether the pictures `i` and `j`, one after the other, have writing that
    none of the pictures `read` has. Then `j` is read as well. Two pictures are what there is of
    anything that stood for ten seconds, and what only one of them has is passed over.

    `at` is the moment at which the picture that is read was taken, and `from` and `to` are the
    stretch for which it stands. The stretches follow each other without a gap: each begins with the
    first key frame that no longer was the same as the chosen one before it, or that came after the
    last one with the writing that went. A change that went back before it was chosen belongs to the
    stretch in which it came.

    Of more than `MOST` the one that stood the shortest is given up, of two alike the earlier one,
    and the one after it takes over its stretch. The first and the last are never given up.
    """
    screens: list[list[int]] = []   # of each chosen one the pictures that were the same as it
    held = seen = None      # the last chosen one, and the last that was the same as it
    starts = []             # where the stretch of each chosen one begins
    for k, at in enumerate(moments):
        if held is not None and differ(held, k) <= SAME:
            seen = k
            screens[-1].append(k)
            continue
        last = k + 1 == len(moments)
        rests = last or differ(k, k + 1) <= SAME
        goes = k > 0 and not last and differ(k, k + 1) >= MANY * dots > differ(k - 1, k)
        waited = held is None or at - moments[seen] >= REST
        if rests or goes or waited:
            starts.append(at if held is None else moments[seen + 1])
            screens.append([k])
            held = seen = k
    chosen: list[list[int]] = []
    for begins, screen in zip(starts, screens):
        read = [screen[-1]]
        for i, j in zip(screen[-3::-1], screen[-2:0:-1]):
            if went(i, j, read):
                read.append(j)
        for j in reversed(read):
            if chosen:
                chosen[-1][2] = begins
            chosen.append([moments[j], begins, end])
            begins = moments[j + 1] if j != screen[-1] else begins
    while len(chosen) > MOST:
        i = min(range(1, len(chosen) - 1), key=lambda i: chosen[i][2] - chosen[i][1])
        chosen[i + 1][1] = chosen[i][1]
        del chosen[i]
    return chosen


def first_go(chosen: list[list[int]]) -> list[list[int]]:
    """Those of the `chosen` pictures that the first go at a recording reads, in its order: the last
    one, which shows what the screen was left at, and then those that stood the longest, of two
    alike the earlier one."""
    longest = sorted(chosen[:-1], key=lambda one: one[1] - one[2])
    return [chosen[-1], *longest[:FIRST - 1]]


# One go at a recording, in a process of its own

class _Broken(Exception):
    """Nothing can be read now, and that is no fault of the recording. Its text is the sentence that
    says why."""


class _Unread(Exception):
    """The file of the recording gives no pictures. Its text is the sentence that says so."""


def rest_after(seconds: float, share: int) -> float:
    """The rest that follows work of `seconds`, for work and rest to take `share` percent of one
    processor together. It goes by the clock and not by what the processor did: where other programs
    want the processor the work takes longer, and so does the rest."""
    return min(LONGEST, seconds * (100 / share - 1))


def no_room(directory: Path, reserve: int) -> str | None:
    """Why the disk that holds `directory` has no room for a go at a recording, None where it has:
    `ROOM` beside the `reserve`, the bytes that the archive keeps free."""
    free = archive.free_room(directory)
    if free >= reserve + ROOM:
        return None
    return (f"The server reads on when there is more room: {archive.numbers(free, reserve)}. "
            f"Reading a recording needs {ROOM / archive.GIGABYTE:.1f} GB beside them.")


class Go:
    """One go at one recording: its pictures are got out, the engine shows that it works
    (`text_engines.prove`), and the pictures of this go are read one at a time.

    Each of these is a stage, and after each comes a rest (`rest_after`). The rest after the last
    one is not taken here. The process ends and gives its memory back, and the server takes the
    rest before it starts the next one. While somebody waits for the words (`HURRY`) no rest is
    taken here at all, and what is owed adds up. While nobody is at the computer (`ALONE`) none is
    taken and none is owed.

    Nothing is written of the recording before the engine has shown that it works. An engine that
    is broken fails on every picture, and would otherwise mark every recording as failed.

    `clock` counts seconds, and `sleep` waits for some of them.
    """

    def __init__(self, task: dict, work: Path, clock: Callable[[], float],
                 sleep: Callable[[float], None]):
        self.task = task
        self.work = work
        self.clock = clock
        self.sleep = sleep
        self.settings = task["settings"]
        self.share = text_engines.options(self.settings).get("share", text_engines.SHARE)
        self.owes = 0.0     # the seconds of rest that are due

    def make(self) -> None:
        """Make the go. It ends early where the server wants it to (`ENOUGH`). Raises `_Unread`,
        and `_Broken` or `text_engines.EngineError` where nothing can be read now."""
        with self._stage("pictures"):
            pictures, read = self._get_out()
        if not self._rested():
            return
        with self._stage("engine"):
            engine, sentence = text_engines.choose(self.settings)
            if engine is None:
                raise _Broken(sentence)
            text_engines.prove(engine, self.work)
        read["engine"] = text_engines.named(engine)
        self._write(READ, read)
        for at, path in pictures:
            if not self._rested():
                return
            with self._stage("picture", at):
                read["read"].append([at, self._lines(engine, path)])
                self._write(READ, read)
                _discard(path)

    def _get_out(self) -> tuple[list[tuple[int, Path]], dict]:
        """Get the pictures out, and choose where no earlier go has. Returns the pictures that this
        go reads, in its order, each with its moment, and what `read.json` begins with.

        A picture that an earlier go chose is found by its moment. Another ffmpeg than that go had
        can give other moments, and a picture that is not there any more has failed.
        """
        ffmpeg = str(self.settings.get("ffmpeg") or "ffmpeg")
        try:
            got = get_out(Path(self.task["path"]), self.work, ffmpeg)
        except OSError as error:
            raise _Broken(f"The pictures are got out of a recording with {ffmpeg}, which cannot be "
                          f"started: {error.strerror or type(error).__name__}.") from None
        if got is None:
            self._had_room()
            raise _Unread(UNREAD)
        waiting, read = self.task["chosen"], {"size": None, "chosen": [], "read": []}
        if waiting is None:
            waiting = self._choose(got)
            first = first_go(waiting)
            read["size"] = text_engines.size(got.files[0])
            read["chosen"] = [[*one, 1 if one in first else 2] for one in waiting]
        moments = [at for at, *_ in (first_go(waiting) if self.task["go"] == 1 else waiting)]
        there = dict(zip(got.moments, got.files))
        read["read"] = [[at, None] for at in moments if at not in there]
        for at, path in there.items():
            if at not in moments:
                _discard(path)
        return [(at, there[at]) for at in moments if at in there], read

    def _choose(self, got: Pictures) -> list[list[int]]:
        ended = self.task["ended"]
        lasted = None if ended is None else ended - self.task["start"]
        return choose(got.moments, lambda i, j: differing(got.copies[i], got.copies[j]),
                      len(got.copies[0]), end_after(got.moments[-1], lasted),
                      lambda i, j, read: went(got.copies[i], got.copies[j],
                                              [got.copies[k] for k in read]))

    def _lines(self, engine: Any, path: Path) -> list[dict] | None:
        """The lines in a picture, None where the engine fails on it."""
        try:
            return engine.read(path)
        except text_engines.EngineError:
            self._had_room()
            return None

    def _had_room(self) -> None:
        """Raise `_Broken` where the disk has no room. This is asked before a recording or a picture
        is blamed for a failure, because what ffmpeg and an engine write fails without room."""
        broken = no_room(self.work, self.task["reserve"])
        if broken is not None:
            raise _Broken(broken)

    @contextlib.contextmanager
    def _stage(self, stage: str, at: int | None = None) -> Iterator[None]:
        """Note a stage, and see that the time which it takes is followed by a rest, also where it
        ends in a failure."""
        begins = self.clock()
        self._write(STAGE, {"stage": stage, "at": at, "since": begins})
        try:
            yield
        finally:
            rest = rest_after(self.clock() - begins, self.share)
            self.owes = 0.0 if self._is_alone() else min(LONGEST, self.owes + rest)

    def _rested(self) -> bool:
        """Take the rest that is due, unless somebody waits for the words. Returns whether to go on,
        which is not so once the server wants the process to end. What is left of the rest is still
        due then."""
        until = self.clock() + self.owes
        if self.owes and not self._hurries():
            self._write(STAGE, {"stage": "rest", "until": until})
        while True:
            self.owes = 0.0 if self._is_alone() else max(0.0, until - self.clock())
            if (self.work / ENOUGH).exists():
                return False
            if not self.owes or self._hurries():
                return True
            self.sleep(min(self.owes, STEP))

    def _hurries(self) -> bool:
        return (self.work / HURRY).exists()

    def _is_alone(self) -> bool:
        return (self.work / ALONE).exists()

    def _write(self, name: str, value: dict) -> None:
        files.write_json(self.work / name, value)

    def end(self, broken: str | None, failure: str | None) -> None:
        """Say how it ended, as the last thing that the process does: with a sentence where nothing
        can be read now (`broken`), or where the recording gives no pictures (`failure`)."""
        self._write(OUTCOME, {"owes": self.owes, "broken": broken, "failure": failure})


def _discard(path: Path) -> None:
    """Delete a picture. One that cannot be deleted, as a file that is held open on Windows, goes
    with the directory."""
    with contextlib.suppress(OSError):
        files.remove(path)


def main(argv: list[str] | None = None, clock: Callable[[], float] = time.monotonic,
         sleep: Callable[[float], None] = time.sleep) -> int:
    """Make the go that the task file `argv[0]` asks for, in the directory of that file."""
    path = Path((sys.argv[1:] if argv is None else argv)[0])
    task = json.loads(path.read_text(encoding="utf-8"))
    if task.get("form") != FORM:
        return OTHER_FORM
    go = Go(task, path.parent, clock, sleep)
    broken = failure = None
    try:
        try:
            with memory.shortage():
                go.make()
        except (_Broken, text_engines.EngineError) as error:
            broken = str(error)
        except _Unread as error:
            failure = str(error)
        go.end(broken, failure)
    except memory.Short:
        return memory.SHORT
    except OSError:
        return NOT_WRITTEN
    return 0


def _as_child() -> int:
    # As the process that makes a transcript: the lowest priority, whatever the server's own is,
    # the first to end where the memory runs out, and an end when the server is gone.
    if hasattr(os, "setpriority"):
        with contextlib.suppress(OSError):
            os.setpriority(os.PRIO_PROCESS, 0, 19)
    memory.end_first()
    threading.Thread(target=transcribe._end_with_server, daemon=True).start()
    return main()


# The process, as the server sees it

def start_child(work: Path, task: dict) -> subprocess.Popen:
    """Start the process for a go, with `task` in its working directory `work`, which is there.

    It is started as the one for a transcript is, so that everything that it starts can be ended
    with it: as a session of its own, and on Windows as a process group of its own. Its environment
    is the server's with that of the engines over it (`text_engines.environment`), because a library
    reads its variables when it is loaded. With `-P` it takes no module out of the directory in
    which the server was started.
    """
    files.write_json(work / TASK, {"form": FORM, **task})
    environment = {**os.environ, **text_engines.environment()}
    # So that it finds this JobOS also where that was not installed but is run from a directory.
    environment["PYTHONPATH"] = os.pathsep.join(filter(None, [
        str(Path(jobos.__file__).resolve().parent.parent), environment.get("PYTHONPATH")]))
    more = ({"creationflags": transcribe.NEW_GROUP | transcribe._LOWEST} if WINDOWS
            else {"start_new_session": True})
    return subprocess.Popen(
        [sys.executable, *(["-B"] if sys.dont_write_bytecode else []),
         "-P", "-m", "jobos.server.text_pass", str(work / TASK)],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env=environment, **more)


def end_child(child: subprocess.Popen) -> None:
    """End the process with all that it started. One that has ended by itself can have left a
    program running, which goes as well where the system has a way to find it. To end it a second
    time does nothing: its number can be that of another process by then."""
    if child.stdin.closed:
        return
    try:
        if WINDOWS:
            # As for a transcript: Windows ends no process group, but the tree under a process.
            subprocess.run([programs.of_windows("taskkill"), "/PID", str(child.pid), "/T", "/F"],
                           stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=transcribe.END_SECONDS, **programs.quiet())
        else:
            os.killpg(child.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    if child.poll() is None:
        child.kill()
    child.wait()
    with contextlib.suppress(OSError):
        child.stdin.close()


# The thread

class Pass:
    """What the running server does to have the words on the screens read, a look every `LOOK`
    seconds.

    `begin` is called when the server starts, before it answers anybody, `run` is the thread, and
    `forget` ends the work on recordings that a deletion has taken out of the records. `wake` and
    `wait_for` have the thread look now. They wait for nothing, and take no lock.

    What becomes of a go is decided by how far the process came (`_judge`). The recording is to
    blame where its pictures could not be got out, and a picture where the process came to its end
    over it. Where neither is to blame nothing can be read now: the reason goes into the records,
    where `Texts.state` has it for a person, and once into the log, and `AGAIN` seconds later the
    reading is tried again.

    `room` is the memory that this pass shares with the one that writes down what is said in calls.
    While what the process needs of it is not free none is started, and after Linux has ended one
    for want of memory none for `memory.AFTER` seconds. The reason stands where the others do.

    `nobody` says whether nobody is at this computer (`unattended.now`), and is asked at each look.
    While that is so the process is told (`ALONE`), and no rest comes between two of them.

    `low` says whether the battery is to be spared (`battery.Battery.is_low`), and is asked where a
    recording waits and while a process runs. The reason stands where the others do as well
    (`battery.WAITS`). It is the one that keeps no recording waiting for whose words somebody waits.

    `lock` is held for four things, all of them short: while a process is started, while what it
    has read is taken over, while its end is dealt with, and in `forget`. A deletion takes the rows
    of its recordings out of the records before it calls `forget`, and a process is started only
    after a look, under the lock, at whether the recording is still there. So none is started for a
    recording that is deleted, whichever of the two comes first.

    `clock` counts the seconds of the rests and of the waits. The days are those of the store's
    clock.
    """

    def __init__(self, store: Store, archive: Archive, state: Path | str,
                 settings: dict | None = None, clock: Callable[[], float] = time.monotonic,
                 room: memory.Room | None = None, nobody: Callable[[], bool] = lambda: False,
                 low: Callable[[], bool] = lambda: False):
        self.store = store
        self.texts = store.screen_text
        self.archive = archive
        self.work = Path(state) / "screen-text"
        self.settings = settings or {}
        given = text_engines.options(self.settings)
        self.share = given.get("share", text_engines.SHARE)
        self.back_days = given.get("back_days", BACK_DAYS)
        self.keep_days = given.get("keep_days", 0)
        self.off = given.get("engine") == text_engines.OFF
        self.clock = clock
        self.room = room or memory.Room()
        self.nobody, self.low = nobody, low
        self.alone = False          # what `nobody` said at the last look
        self.lock = threading.Lock()
        self.child: subprocess.Popen | None = None
        self._begun: dict = {}      # what the child reads, as `_waits` gave it
        self._engine = ""           # the name of the engine that it was started for,
        self._need = 0              # and the bytes of memory that it can take
        self._taken: dict | None = None     # what was taken over of it last
        self._stage: dict | None = None     # the stage in which it was seen last,
        self._looks = 0.0                   # at how many looks,
        self._looked = clock()              # and when that was
        # Whose pictures the working directory holds or held last, None where this server has made
        # none, and whether it could not be removed when it had to be.
        self._whose: tuple[str, str] | None = None
        self._stays = False
        # Before these moments no child is started, the rest that the last ones owed is not over,
        # the records are not asked whether a second go has to give way, and no words are removed
        # for their age.
        self._next = self._rests = self._asks = self._expires = clock()
        self._left = 0.0            # what was left of that rest when the child was started
        self._idles = False         # whether no child is started because nothing was due
        self._spares = False        # or for the battery alone, so that a question goes before that
        self._arrived = False       # whether a recording has arrived since the last look
        # Who waits for the words of which recordings (`wait_for`), and what the child was told of
        # `HURRY` and `ALONE`.
        self._waited: dict[object, frozenset[tuple[str, str]]] = {}
        self._told: set[str] = set()
        self._woken = threading.Event()     # for the look that somebody wants now
        # Why nothing can be read, as the log has it last: None where it says nothing of the kind,
        # and empty where that was said by an earlier server.
        self._said: str | None = None
        self._day: date | None = None
        self._counts: Counter = Counter()
        self._read: set[tuple[str, str]] = set()

    def begin(self) -> None:
        """For a server that starts, before the thread runs and before anything is deleted: remove
        what an earlier one left of a recording that it was reading, whatever the engine is now, and
        say in the log which of the entries that keep a job or a computer from being read name
        none."""
        self._remove()
        state = self.texts.state()
        if state is not None and state["sentence"] is not None:
            self._said = ""
        nobody = text_engines.unmatched(self.settings, [job["slug"] for job in self.store.jobs()],
                                        self.store.clients())
        if nobody:
            log.warning("`screen_text.skip_jobs` and `screen_text.skip_computers` name %s, and no "
                        "job and no computer here has that name", engines._and(nobody))

    def wake(self) -> None:
        """Have the records asked now whether a recording is due, because one has arrived. The rest
        that is owed is taken all the same, and where nothing can be read it is tried again when it
        would have been."""
        self._arrived = True
        self._woken.set()

    def wait_for(self, who: object, recordings: Collection[tuple[str, str]]) -> None:
        """Have the first go at these recordings made before every other one and without a rest,
        because `who` waits for their words. Each is a pairing's identifier and the name of a
        recording. They take the place of those that `who` waited for before, and with none of them
        `who` waits no longer."""
        before = self._waited.get(who, frozenset())
        if recordings:
            self._waited[who] = frozenset(recordings)
        else:
            self._waited.pop(who, None)
        if not before.issuperset(recordings):
            self._woken.set()

    def _wanted(self) -> frozenset[tuple[str, str]]:
        """The recordings for whose words anybody waits."""
        return frozenset().union(*list(self._waited.values()))

    def run(self, stop: threading.Event, every: float | None = None) -> None:
        """Look every `every` seconds until `stop` is set, and end the process then. A look that
        fails is told by the kind of the error and by the place, because its text could hold what
        stood on a screen, and once for as long as it goes on. The next look goes on from there."""
        failed = None

        def end() -> None:
            stop.wait()
            self._woken.set()

        # There is one thing to wait for between two looks, so the end of the server wakes too.
        threading.Thread(target=end, name="jobos-text-end", daemon=True).start()
        try:
            while not stop.is_set():
                try:
                    self.look()
                    failed = None
                except Exception as error:
                    if failed != type(error):
                        failed = type(error)
                        log.error("reading the words on the screens failed (%s) and is tried "
                                  "again:\n%s", failed.__name__,
                                  "".join(traceback.format_tb(error.__traceback__)).rstrip())
                self._woken.wait(self._pause() if every is None else every)
                self._woken.clear()     # the look that comes now is for whatever woke it
        finally:
            self.end()

    def _pause(self) -> float:
        """The seconds until the next look."""
        return SOON if self._waited else LOOK

    def look(self) -> None:
        """See to the child that runs, and start one where none does and a recording is due."""
        today = datetime.fromtimestamp(self.store.clock()).date()
        if today != self._day:
            self._count()
            self._day = today
        if self.clock() >= self._expires:
            if self.keep_days:
                self.texts.expire(self.keep_days)
                self.store.front.expire(self.keep_days)     # its titles are such words too
                self.store.calendar.expire(self.keep_days)  # and so are those of meetings
            self.store.preparations.expire()
            self._expires = self.clock() + HOUR     # where it fails, the next look does it
        if self._arrived:
            self._arrived = False
            self._asks = self.clock()
            if self._idles:
                self._next = self.clock()
        self.alone = not self.off and self.nobody()
        if self.child is not None:
            self._look_after()
        elif self._stays:
            with self.lock:
                self._remove()
        if self.alone:
            self._rests = self.clock()      # nobody is there to rest for
        if self.child is None:
            self._renew()
        if self.child is None and not self._stays and (
                self.clock() >= self._next or self._spares and self._waited):
            self._go_on()

    def end(self) -> None:
        """End the child that runs, for a server that ends. What it has read is taken over, and
        the picture that it was reading waits for the next server."""
        with self.lock:
            try:
                if self.child is not None:
                    end_child(self.child)
                    self._take_over()
            finally:
                self._close()
        self._count()

    def forget(self, recordings: Collection[tuple[str, str]]) -> bool:
        """End the work on any of these recordings, each a pairing's identifier and the name of a
        recording. Nothing more is written of what was read of them. Returns whether no picture of
        them is left in the working directory: it is gone, or is another recording's.

        The caller holds no transaction of the records, because the thread asks the records while
        it has the lock that this waits for."""
        with self.lock:
            if self._whose is not None and self._whose not in recordings:
                return True
            if self.child is not None:
                end_child(self.child)
            self._close()
            return not self._stays

    def _renew(self) -> None:
        """Have some of the words that the records had already gone over for what is secret since
        (`Texts.renew`). It is done at the looks between two recordings, whatever the engine is."""
        if self.texts.renew():
            self.store.settle(SETTLE_SECONDS)

    # What is due

    def _waits(self, go: int, before: Collection[tuple[str, str]] = ()) -> dict | None:
        """The newest recording that waits for this go, with `go` beside what `Texts.due` gives.
        Those that are named in `before` go before all others."""
        skipped = text_engines.skipped(self.settings, self.store.clients())
        due = self.texts.due(go, self.back_days, self.keep_days, skipped, before)
        return due and {**due, "go": go}

    def _go_on(self) -> None:
        """Start a child for the recording that is due, where there is one. Whether there is an
        engine and room is asked for a recording alone, so a server that has none to read says
        nothing of them. While a rest is owed, a child is started for a recording alone for whose
        words somebody waits."""
        wanted, rests = self._wanted(), self.clock() < self._rests
        if rests and not wanted:
            return
        started = self._idles = False
        while not started:
            due = self._waits(1, wanted)
            asked = due is not None and (due["client"], due["name"]) in wanted
            if rests and not asked:
                return
            due = due or self._waits(2)
            if due is None:
                self._next, self._idles = self.clock() + IDLE, True
                state = self.texts.state()
                if state is not None and state["sentence"] == battery.WAITS:
                    self.texts.note_state(state["engine"])      # nothing waits for it any more
                return
            engine, sentence = text_engines.choose(self.settings)
            if engine is None:
                self._cannot(None, sentence,
                             IDLE if text_engines.absent(self.settings) else AGAIN)
                return
            name, state = text_engines.named(engine), self.texts.state()
            if state is not None and state["engine"] != name:
                self.texts.note_state(name)     # what is said there of another engine is over
            if not asked and self.low():
                self._cannot(name, battery.WAITS, IDLE)
                return
            lacks = no_room(self.work.parent, self.archive.reserve)
            if lacks is not None:
                self._cannot(name, lacks)
                return
            self._need = text_engines.need(engine)
            free = self.room.takes(SCREENS, self._need)
            if free is not None:
                self._cannot(name, memory.waits(READING, self._need, free), memory.LOOK)
                return
            try:
                started = self._start(due, name)
            finally:
                if self.child is None:
                    self.room.gives_back(SCREENS)

    def _start(self, due: dict, engine: str) -> bool:
        """Start a child for a recording. Returns False where the records do not have it any more
        as it was when it was asked for, and another one is to be looked for."""
        with self.lock:
            now = self.store.segment(due["client"], due["name"])
            if now is None or now["sha256"] != due["sha256"] or now["pruned_at"] is not None:
                return False
            if not self._remove():
                return True         # nothing is started while the directory is there
            self._begun, self._engine = due, engine
            self._taken = self._stage = None
            self._asks = self.clock() + IDLE
            try:
                path = self.archive.path(due["job"], due["client"], due["name"])
                if self.archive.received(due["client"], due["name"], due["sha256"]):
                    # What arrived did not come to its place (`Archive.place`), and the file
                    # there, if any, is of an earlier delivery. When it comes, it is due anew.
                    self._failed(UNREAD)
                    return True
                self._whose = due["client"], due["name"]
                files.private_dir(self.work)
                self._told.clear()
                self._left = max(0.0, self._rests - self.clock())
                with memory.shortage():
                    self.child = start_child(self.work, {
                        "path": str(path), "reserve": self.archive.reserve,
                        "settings": self.settings, **{key: due[key] for key in (
                            "start", "ended", "sha256", "go", "chosen")}})
                self.room.began(SCREENS, self.child.pid)
                self._tell()
            except ArchiveError:
                self._failed(UNREAD)    # a row that names no file
            except memory.Short:
                self._remove()
                self._cannot(engine, memory.waits(READING, self._need), memory.AFTER)
            except OSError as error:
                self._remove()
                self._cannot(engine, "The process that reads the pictures cannot be started: "
                                     f"{paths.refused(error) or error.strerror}.")
        return True

    # The child that runs

    def _look_after(self) -> None:
        """Take over what the child has read, and deal with its end. A child whose recording is
        gone, was delivered with other bytes or is past its limit of days is ended."""
        with self.lock:
            if self.child is None:
                return          # a deletion has ended it
            # The outcome is the last thing that it writes. An engine can keep the process from
            # ending after that.
            ended = self.child.poll() is not None or (self.work / OUTCOME).exists()
            late = not ended and self._is_late()
            wanted = self._take_over()
            if wanted and not ended and not late:
                self._tell()
                self._give_way()
                return
            end_child(self.child)
            if wanted:
                self._judge(late)
            self._close()

    def _is_late(self) -> bool:
        """Whether the child was in the same stage at more than `LOOKS` looks. A rest has a time at
        which it is over, and is no stage until then."""
        stage = files.read_json(self.work / STAGE, default={})
        if stage != self._stage or stage.get("until", 0) > self.clock():
            self._stage, self._looks = stage, 0
        before, self._looked = self._looked, self.clock()
        self._looks += min(LOOK, self._looked - before) / LOOK
        return self._looks > LOOKS

    def _take_over(self) -> bool:
        """Put what the child has read into the records, where that is more than the last time.
        Returns False where the records do not take it (`Texts.write`)."""
        read = files.read_json(self.work / READ)
        if read is None or read == self._taken:
            return True
        if not self._write(read["engine"], **{key: read[key] for key in ("size", "chosen",
                                                                         "read")}):
            return False
        # The process writes nothing of a recording before the engine has shown that it works.
        self.texts.note_state(read["engine"])
        if self._said is not None:
            log.info("the words on the screens are read again, with %s", read["engine"])
            self._said = None
        self._taken = read
        return True

    def _write(self, engine: str, **what: Any) -> bool:
        return self.texts.write(self._begun, engine, self.keep_days, **what)

    def _tell(self) -> None:
        """Tell the child whether somebody waits for what it reads, and whether nobody is at the
        computer. Where somebody waits for another recording alone, and where nobody waits for this
        one and the battery is low, it ends after the picture that it reads."""
        wanted = self._wanted()
        mine = (self._begun["client"], self._begun["name"]) in wanted and self._begun["go"] == 1
        for name, holds in ((HURRY, mine), (ALONE, self.alone)):
            if holds and name not in self._told:
                files.write_atomic(self.work / name, b"")
                self._told.add(name)
            elif not holds and name in self._told:
                files.remove(self.work / name)
                self._told.remove(name)
        if not mine and (wanted or self.low()):
            files.write_atomic(self.work / ENOUGH, b"")

    def _give_way(self) -> None:
        """Have a second go end after the picture that it reads where a recording waits for its
        first."""
        if self._begun["go"] == 2 and self.clock() >= self._asks:
            self._asks = self.clock() + IDLE
            if self._waits(1) is not None:
                files.write_atomic(self.work / ENOUGH, b"")

    def _judge(self, late: bool) -> None:
        """Note what a go has come to whose child has ended, or was ended because it was `late`."""
        outcome = files.read_json(self.work / OUTCOME)
        stage = files.read_json(self.work / STAGE, default={})
        status = self.child.returncode
        how = ("took longer than ten minutes and was ended" if late
               else f"ended with status {status}")
        if outcome is not None and outcome["broken"] is not None:
            # A package can go while the server runs, as in an install over an older version. It is
            # looked for then as one that was never there (`_go_on`).
            gone = text_engines.absent(self.settings)
            self._cannot(None if gone else self._engine, outcome["broken"],
                         IDLE if gone else AGAIN)
        elif outcome is not None and outcome["failure"] is not None:
            self._failed(outcome["failure"])
        elif outcome is not None:
            pass
        elif not late and memory.was_ended(status):
            self._cannot(self._engine, memory.waits(READING, self._need), memory.AFTER)
        elif status == OTHER_FORM and not stage:
            self._cannot(self._engine, UPDATED)
        elif status == NOT_WRITTEN:
            self._cannot(self._engine, no_room(self.work.parent, self.archive.reserve)
                         or f"The process that reads the pictures cannot write into {self.work}.")
        elif stage.get("stage") == "pictures":
            self._failed(f"{UNREAD[:-1]}: the process that does it {how}.")
        elif stage.get("stage") == "picture":
            # The first go leaves it to the second: where other programs take the whole processor
            # for a while, a picture without a fault can last that long.
            first = self._begun["go"] == 1
            self._write(self._engine, read=[[stage["at"], 2 if first else None]])
            self._counts["failed"] += not first
        elif stage.get("stage") == "engine":
            self._cannot(self._engine, f"{self._engine} did not read the picture that JobOS tries "
                                       f"it with: the process that reads {how}.")
        else:
            # Before its first stage, or in a rest: it was at work on nothing.
            self._cannot(self._engine, "The process that reads the pictures " + (
                "did nothing for ten minutes and was ended." if late
                else f"{how} and did not say why."))

    def _failed(self, sentence: str) -> None:
        """Count that the pictures of the recording could not be got out. The records give it up the
        second time."""
        self._write(self._engine, failure=sentence)
        client, name = self._begun["client"], self._begun["name"]
        kept = self.texts.recording(client, name)
        if kept is not None and kept["reason"] is not None:
            self._counts["given up"] += 1
            log.warning("the words on the screens: %s of %s is given up. %s", name, client,
                        sentence)

    def _cannot(self, engine: str | None, sentence: str, after: float = AGAIN) -> None:
        """Note that nothing can be read now, and why, and try again `after` that many seconds. The
        log has it once, also where the sentence comes with other numbers, as those of the room on
        the disk, and not at all where the settings turn the reading off."""
        self.texts.note_state(engine, sentence)
        self._next, self._spares = self.clock() + after, sentence == battery.WAITS
        said = re.sub(r"\d", "", sentence)
        if said != self._said and not self.off:
            log.warning("the words on the screens are not read: %s", sentence)
        self._said = said

    def _close(self) -> None:
        """Clear up behind a child that has ended, whatever it came to: the rest that it owes comes
        before the next one, and its directory is removed. With no child it removes the directory
        alone."""
        if self.child is not None:
            # What was left of a rest when this child was started is still owed.
            owed = self._owed()
            self._rests = self.clock() + max(owed, min(LONGEST, self._left + owed))
            for _, lines in self._taken["read"] if self._taken is not None else ():
                self._counts["failed" if lines is None else "read"] += 1
                if lines is not None:
                    self._read.add((self._begun["client"], self._begun["name"]))
            self.child = None
        self.room.gives_back(SCREENS)
        self._remove()

    def _owed(self) -> float:
        """The seconds of rest that a child still owes which has ended: what it says itself, or
        else the rest for the stage in which it ended, for as long as that had lasted."""
        outcome = files.read_json(self.work / OUTCOME)
        if outcome is not None:
            return outcome["owes"]
        stage = files.read_json(self.work / STAGE, default={})
        if "until" in stage:
            return stage["until"] - self.clock()
        return rest_after(self.clock() - stage["since"], self.share) if stage else 0.0

    def _remove(self) -> bool:
        """Remove the working directory. Returns whether it is gone. For a moment after a program
        has ended Windows can refuse to remove what it had open, which is waited out. Where
        something is held open for longer the directory stays, which the log says once, and every
        look tries it again."""
        shutil.rmtree(self.work, ignore_errors=True)
        if os.path.lexists(self.work):
            with contextlib.suppress(OSError):
                files.patiently(shutil.rmtree, self.work)
        stays = os.path.lexists(self.work)
        if stays and not self._stays:
            log.warning("%s, in which the pictures of a recording were read, stays for now: it "
                        "could not be removed", self.work)
        self._stays = stays
        return not stays

    def _count(self) -> None:
        """Say in the log what was read since the last time, where anything was tried."""
        if any(self._counts.values()):
            log.info("the words on the screens on %s: pictures read %d, failed %d; recordings "
                     "read %d, given up %d", self._day, self._counts["read"],
                     self._counts["failed"], len(self._read), self._counts["given up"])
        self._counts.clear()
        self._read.clear()


def start(reading: Pass, stop: threading.Event) -> threading.Thread:
    """Run the pass in a thread of its own. Returns the thread, which ends soon after `stop` is set
    and which the caller joins before it closes the records."""
    thread = threading.Thread(target=reading.run, args=(stop,), name="jobos-text", daemon=True)
    thread.start()
    return thread


if __name__ == "__main__":
    sys.exit(_as_child())
