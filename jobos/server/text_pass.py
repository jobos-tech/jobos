"""How the words that stood on the recorded screens are read: which pictures of a recording are
read, and the process that reads them.

A recording of five minutes has about sixty key frames, one every five seconds. Most of them show
what the one before them showed, and a recognizer takes seconds for one. So `get_out` makes a small
gray copy of each, in which a dot stands for 12 by 12 pixels, and `choose` goes by how many dots of
two copies differ. That tells what happened on the screen between them. On recorded screens of 1920
by 1080 pixels, whose copies have 14,400 dots, it was

    nothing changed, or the last digit of a clock did        0
    a text cursor appeared                                   2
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

Each of them is written in one step. No word that was read leaves the directory but by the hand of
the server, which puts the words into its records. What the process prints is dropped, because a
recognizer may print what it reads.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator

import jobos
from jobos import files, programs
from jobos.server import archive, engines, text_engines, transcribe
from jobos.server.archive import ffmpeg_input

KEPT = 80
"""How many pictures are got out of one recording at the most. A whole one has about sixty, and a
file that a paired computer sent can have any number."""

FAINT = 4
"""By how much, of 255, a dot may differ between two copies and count as the same. The encoder
draws a screen on which nothing changes a little differently from picture to picture, and no dot of
the copies differed by more then."""

SAME = 16
"""In how many dots two copies may differ and count as the same screen: more than a text cursor and
a pointer that was moved change together, and fewer than one word does."""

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

TASK, STAGE, READ, OUTCOME, ENOUGH = ("task.json", "stage.json", "read.json", "outcome.json",
                                      "enough")

UNREAD = "The pictures of this recording could not be got out."
"""Why a recording is given up whose file gives no pictures."""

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
            "[b]scale=ceil(iw/12):ceil(ih/12):flags=area,format=gray,split[c][d]")
    each = ("-frames:v", str(KEPT), "-fps_mode", "passthrough", "-threads", "1")
    # The name of the pictures is a pattern to ffmpeg, in which a percent sign is written twice.
    pictures = str(directory).replace("%", "%%")
    engines.run(
        [programs.find(ffmpeg) or ffmpeg, "-v", "error", "-nostdin", "-filter_complex_threads",
         "1", "-threads", "1", "-skip_frame", "nokey", *ffmpeg_input(path),
         "-filter_complex", keys,
         "-map", "[a]", *each, "-c:v", "mjpeg", "-q:v", "4", str(Path(pictures, "%03d.jpg")),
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


def end_after(last: int, lasted: int | None) -> int:
    """Where the stretch of the last key frame ends, which came at `last`: `EVERY` after it, or
    already where the recording ended. `lasted` is for how many seconds that went on, None where it
    is not known. It is a whole number and can lie before the last picture, for which a second is
    left in any case."""
    end = last + EVERY if lasted is None else min(last + EVERY, 1000 * lasted)
    return max(end, last + 1000)


def choose(moments: list[int], differ: Callable[[int, int], int], dots: int,
           end: int) -> list[list[int]]:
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

    `at` is the moment at which the picture was taken, and `from` and `to` are the stretch for which
    it stands. The stretches follow each other without a gap: each begins with the first key frame
    that no longer was the same as the chosen one before it. A change that went back before it was
    chosen belongs to the stretch in which it came.

    Of more than `MOST` the one that stood the shortest is given up, of two alike the earlier one,
    and the one after it takes over its stretch. The first and the last are never given up.
    """
    chosen: list[list[int]] = []
    held = seen = None      # the last chosen one, and the last that was the same as it
    for k, at in enumerate(moments):
        if held is not None and differ(held, k) <= SAME:
            seen = k
            continue
        last = k + 1 == len(moments)
        rests = last or differ(k, k + 1) <= SAME
        goes = k > 0 and not last and differ(k, k + 1) >= MANY * dots > differ(k - 1, k)
        waited = held is None or at - moments[seen] >= REST
        if rests or goes or waited:
            begins = at if held is None else moments[seen + 1]
            if chosen:
                chosen[-1][2] = begins
            chosen.append([at, begins, end])
            held = seen = k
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
    rest before it starts the next one.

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
                      len(got.copies[0]), end_after(got.moments[-1], lasted))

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
            self.owes = rest_after(self.clock() - begins, self.share)

    def _rested(self) -> bool:
        """Take the rest that is due. Returns whether to go on, which is not so once the server
        wants the process to end. What is left of the rest is still due then."""
        until = self.clock() + self.owes
        if self.owes:
            self._write(STAGE, {"stage": "rest", "until": until})
        while True:
            self.owes = max(0.0, until - self.clock())
            if (self.work / ENOUGH).exists():
                return False
            if not self.owes:
                return True
            self.sleep(min(self.owes, STEP))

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
            go.make()
        except (_Broken, text_engines.EngineError) as error:
            broken = str(error)
        except _Unread as error:
            failure = str(error)
        go.end(broken, failure)
    except OSError:
        return NOT_WRITTEN
    return 0


def _as_child() -> int:
    # As the process that makes a transcript: the lowest priority, whatever the server's own is,
    # and an end when the server is gone.
    if hasattr(os, "setpriority"):
        with contextlib.suppress(OSError):
            os.setpriority(os.PRIO_PROCESS, 0, 19)
    threading.Thread(target=transcribe._end_with_server, daemon=True).start()
    return main()


# The process, as the server sees it

def start_child(work: Path, task: dict) -> subprocess.Popen:
    """Start the process for a go, with `task` in its working directory `work`, which is there.

    It is started as the one for a transcript is, so that everything that it starts can be ended
    with it: as a session of its own, and on Windows as a process group of its own. Its environment
    is the server's with that of the engines over it (`text_engines.environment`), because a library
    reads its variables when it is loaded.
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
         "-m", "jobos.server.text_pass", str(work / TASK)],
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


if __name__ == "__main__":
    sys.exit(_as_child())
