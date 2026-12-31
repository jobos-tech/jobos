"""The process that hears a call while it goes on (`jobos.server.live` starts and ends it).

A recording is made into words once it is closed and has arrived, minutes after somebody spoke
(`jobos.server.transcribe`). This process reads the file that the recorder of the same computer is
writing, and gives the words of a sentence some seconds after it was said:

1. `Following` reads what was added to the open file of the sound, goes on with the next one, and
   has ffmpeg decode the two sides, `far` and `near`.
2. A `Cutter` for each side cuts its sound where the person pauses.
3. `Waiting` puts short pieces that follow each other together. The recognizer takes about as long
   for one word as for ten seconds of talk. Where the computer falls behind, the newest is heard
   first: a name or a reply is of use for a minute, and the recordings bring the rest.
4. An `Ear` holds the recognizer, with its model loaded once, and hears one piece after the other.

What it has to say goes line by line, as JSON, to its standard output, which the server reads:

    {"ready": true}                                 the recognizer is loaded
    {"start": 1773483001.2, "end": 1773483004.9, "side": "them", "text": "Shall we start?"}
    {"upto": 1773483010.0}                          what was said up to then was heard
    {"passed": [1773483020.1, 1773483050.7]}        and this was not: the computer is too slow
    {"slow": true}                                  something is not heard a minute after it was
                                                    said, and `false` once that is over
    {"now": 1773483012.0}                           the answer to the file `now`, see below
    {"error": "..."}                                why there are no words, in one sentence

The words are in no file and in no log. A piece of sound is written into the working directory while
an engine hears it that takes a file, and is removed then.

Somebody who asks for a reply wants the words that were spoken just now. The server then writes the
moment into the file `now` in the working directory. What is being said is cut there and heard
without a wait, and the answer says that the last `BEHIND` seconds before the moment were heard.
"""

from __future__ import annotations

import contextlib
import json
import operator
import os
import subprocess
import sys
import threading
import time
import wave
from array import array
from collections import deque
from pathlib import Path
from typing import Callable, NamedTuple

from jobos import files, programs, ring
from jobos.server import engines, memory, transcribe

RATE = transcribe.RATE

FRAME = RATE * 30 // 1000
"""The samples of a frame, the shortest stretch whose loudness is looked at: 30 milliseconds."""

SECOND = RATE / FRAME
"""How many frames a second has."""

PAUSE = 0.6
"""After so many seconds in which nobody speaks a piece ends. A pause between two sentences is
longer as a rule, and one between two words shorter."""

LEAD = 0.3
"""How many seconds of the pause stay before and behind the words of a piece. The first and the last
sound of a word can be quiet."""

VOICED = 3
"""Somebody begins to speak where so many of five frames in a row are of a voice."""

MOST, BACK = 9.0, 2.5
"""Whoever speaks for longer than `MOST` seconds without a pause is cut at the quietest place of the
last `BACK`."""

LEAST_LOUD, OVER, FLOOR = 100, 3, 400
"""A frame is of a voice when the root of its mean square is above `LEAST_LOUD`, in steps of 16-bit
sound, and `OVER` times above that of the quietest tenth of the last seconds. That is the noise of
the room. Noise above `FLOOR` counts as that much, because it can also be somebody who has not
paused yet."""

ROOM = round(12 * SECOND)
"""For how many frames that noise is remembered."""

JUMP = 0.5
"""Sound that begins further than so many seconds from the end of what came before does not go on
with it."""

BETWEEN = 0.5
"""How many seconds of silence stand between two pieces that are heard together."""

ENOUGH, WAIT = 6.0, 3.0
"""A piece of `ENOUGH` seconds is heard at once. A shorter one waits for `WAIT` seconds for what
follows."""

BEHIND, LONG = 20.0, 28.0
"""Where more than `BEHIND` seconds of one side wait, the newest pieces are heard first, up to
`LONG` seconds together. That is as much as the model takes at once, and costs half of what it costs
in short pieces."""

LATEST = 90.0
"""What was said longer ago than so many seconds is not heard any more."""

SLOW = 60.0
"""Where so many seconds of sound lie behind something that is not heard yet, the computer is too
slow for the call. What was said while the model was loaded does not count."""

LOOK = 0.25
"""Seconds between two looks at the files and at the file `now`."""

STILL = 1.5
"""A file that has not grown for so many seconds is at its end where the next one is there."""

PATIENCE = 2.5
"""For how many seconds the sound up to the moment in the file `now` is waited for. The recorder
writes it about a second after it was heard."""

NOW = "now"

BLOCK = 1 << 18


class Piece(NamedTuple):
    """A stretch in which one side speaks."""

    side: str
    start: float
    sound: bytes
    """Samples of 16 bits at `RATE`."""

    until: float | None = None
    """When it ended, where that does not follow from its sound: of several that were joined."""

    @property
    def seconds(self) -> float:
        return len(self.sound) / 2 / RATE

    @property
    def end(self) -> float:
        return self.start + self.seconds if self.until is None else self.until


class Frame(NamedTuple):
    sound: bytes
    loud: float
    speaks: bool


class Cutter:
    """Cuts the sound of one side into pieces, where the person who speaks pauses."""

    def __init__(self, side: str):
        self.side = side
        self._from: float | None = None         # when the sound began that goes on without a gap
        self._size = 0                          # and how many bytes of it have come
        self._left = b""                        # what is no whole frame yet
        self._levels: deque[float] = deque(maxlen=ROOM)
        self._floor = 0.0
        self._said: list[Frame] = []            # of the piece that is being spoken
        self._quiet = 0                         # how many of its last frames are of no voice
        # The last ones while nobody speaks, and those by which it is seen that somebody does.
        self._before: deque[Frame] = deque(maxlen=round(LEAD * SECOND) + VOICED)

    def feed(self, at: float | None, sound: bytes) -> list[Piece]:
        """Take the sound that was heard from the moment `at` on, or that goes on where the last one
        ended. Returns the pieces that are whole by it."""
        found = []
        if self._from is None or at is not None and abs(at - self._moment(0, 0)) > JUMP:
            found, self._left, self._from, self._size = self.rest(), b"", at, 0
            self._before.clear()
        self._size += len(sound)
        data, size = self._left + sound, 2 * FRAME
        whole = len(data) // size * size
        self._left = data[whole:]
        for place in range(0, whole, size):
            piece = self._frame(data[place:place + size], len(data) - place - size)
            if piece is not None:
                found.append(piece)
        return found

    @property
    def began(self) -> float | None:
        """When the piece began that is being spoken, None while nobody speaks."""
        return self._moment(len(self._said), len(self._left)) if self._said else None

    def rest(self) -> list[Piece]:
        """The piece that is being spoken, as far as it goes. What follows is another one."""
        return [self._cut(len(self._said), len(self._left))] if self._said else []

    def _moment(self, frames: int, behind: int) -> float:
        """When the last so many frames began, which `behind` bytes of sound follow."""
        return self._from + (self._size - behind - frames * 2 * FRAME) / 2 / RATE

    def _frame(self, sound: bytes, behind: int) -> Piece | None:
        """Take a frame, which `behind` bytes of sound follow. Returns the piece that ends by it."""
        samples = array("h", sound)
        loud = (sum(map(operator.mul, samples, samples)) / FRAME) ** 0.5
        self._levels.append(loud)
        if len(self._levels) % 10 == 1 or len(self._levels) == ROOM:
            self._floor = min(FLOOR, sorted(self._levels)[len(self._levels) // 10])
        speaks = loud > max(LEAST_LOUD, OVER * self._floor)
        frame = Frame(sound, loud, speaks)
        if not self._said:
            self._before.append(frame)
            if sum(one.speaks for one in list(self._before)[-5:]) >= VOICED:
                self._said, self._quiet = [*self._before], 0
                self._before.clear()
            return None
        self._said.append(frame)
        self._quiet = 0 if speaks else self._quiet + 1
        if self._quiet >= PAUSE * SECOND:
            return self._cut(len(self._said) - self._quiet + round(LEAD * SECOND), behind)
        if len(self._said) >= MOST * SECOND:
            last = range(len(self._said) - round(BACK * SECOND), len(self._said))
            return self._cut(min(last, key=lambda at: self._said[at].loud), behind)
        return None

    def _cut(self, count: int, behind: int) -> Piece:
        """Take the first `count` frames of what is being spoken as a piece. Who has paused begins
        anew, and who speaks on goes on with the frames that are left."""
        start = self._moment(len(self._said), behind)
        piece = Piece(self.side, start, b"".join(frame.sound for frame in self._said[:count]))
        rest = self._said[count:]
        self._said = [] if self._quiet >= PAUSE * SECOND else rest
        if not self._said:
            self._before.extend(rest)
        return piece


class Waiting:
    """The pieces of both sides that wait to be heard, and which of them is next."""

    def __init__(self) -> None:
        self._pieces: dict[str, list[Piece]] = {side: [] for side in transcribe.SIDES}
        self._began = {side: deque(maxlen=100) for side in transcribe.SIDES}
        self._passed: list[tuple[float, float]] = []

    def add(self, piece: Piece) -> None:
        self._pieces[piece.side].append(piece)
        self._began[piece.side].append(piece.start)

    def first(self) -> float | None:
        """When the first of them began, None where none waits."""
        return min((pieces[0].start for pieces in self._pieces.values() if pieces), default=None)

    def newest(self) -> float | None:
        """When the last of them ended, None where none waits."""
        return max((pieces[-1].end for pieces in self._pieces.values() if pieces), default=None)

    def next(self, now: dict[str, float], hurry: bool = False) -> Piece | None:
        """The piece to hear now, joined of several where they fit into one window. None where the
        last one waits for what follows it, which it does not in a `hurry`. `now` has for each side
        up to when its sound was read."""
        for side, pieces in self._pieces.items():
            self._give_up(pieces, now[side])
        behind = any(sum(piece.seconds for piece in pieces) > BEHIND
                     for pieces in self._pieces.values())
        due = []
        for side, pieces in self._pieces.items():
            if pieces:
                first, end, seconds = self._together(pieces, behind)
                if (hurry or end - first < len(pieces) or seconds >= ENOUGH
                        or now[side] - pieces[end - 1].end >= WAIT):
                    due.append((-pieces[end - 1].end if behind else pieces[first].start,
                                side, first, end))
        if not due:
            return None
        _when, side, first, end = min(due)
        joined = self._pieces[side][first:end]
        del self._pieces[side][first:end]
        return _joined(joined)

    def passed_over(self) -> list[tuple[float, float]]:
        """The stretches that were given up since the last call."""
        passed, self._passed = self._passed, []
        return passed

    def _together(self, pieces: list[Piece], behind: bool) -> tuple[int, int, float]:
        """Which of these pieces are heard as one, from the place of the first to that behind the
        last, and how long that is. They are the oldest, and the newest where it is `behind`."""
        most = LONG if behind else engines.FasterWhisper.BRIEF
        first, end = (len(pieces) - 1, len(pieces)) if behind else (0, 1)
        seconds = pieces[first].seconds
        while first > 0 if behind else end < len(pieces):
            last, piece = pieces[first - 1:first + 1] if behind else pieces[end - 1:end + 1]
            longer = (seconds + min(BETWEEN, max(0.0, piece.start - last.end))
                      + (last if behind else piece).seconds)
            if longer > most or not self._are_one(last, piece):
                break
            first, end, seconds = first - behind, end + (not behind), longer
        return first, end, seconds

    def _are_one(self, last: Piece, piece: Piece) -> bool:
        """Whether two pieces of a side, one after the other, can be heard as one. They cannot where
        the other side began to speak in between. Where they are further apart than a piece waits
        for the next, what was said in between can have been heard already."""
        [other] = set(transcribe.SIDES) - {last.side}
        return (piece.start - last.end < WAIT
                and not any(last.end < at < piece.start for at in self._began[other]))

    def _give_up(self, pieces: list[Piece], now: float) -> None:
        late = [piece for piece in pieces if piece.end < now - LATEST]
        if late:
            del pieces[:len(late)]
            self._passed.append((late[0].start, late[-1].end))


def _joined(pieces: list[Piece]) -> Piece:
    """Pieces of one side as one, with a little silence between them."""
    if len(pieces) == 1:
        return pieces[0]
    sound, last = bytearray(), None
    for piece in pieces:
        if last is not None:
            gap = min(BETWEEN, max(0.0, piece.start - last.end))
            sound += bytes(2 * round(gap * RATE))
        sound += piece.sound
        last = piece
    return Piece(pieces[0].side, pieces[0].start, bytes(sound), last.end)


# The files of the recorder

class Decoder:
    """An ffmpeg that is given a file of the sound as it grows, and gives the samples of one side.

    A side that has lost its input ends the sound of the other one where one ffmpeg decodes both,
    so each side has its own."""

    def __init__(self, side: str, start: float, since: float, ffmpeg: str,
                 take: Callable[[str, float, bytes], object]):
        command = [ffmpeg, "-v", "quiet", "-probesize", "32", "-analyzeduration", "0",
                   "-protocol_whitelist", "pipe", "-f", "matroska", "-i", "pipe:0",
                   "-map", f"0:m:title:{side}", "-af", "aresample=async=1:first_pts=0",
                   "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-flush_packets", "1", "pipe:1"]
        try:
            self._program = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                bufsize=0, **programs.quiet())
        except FileNotFoundError:
            raise transcribe.Failure(f"{ffmpeg} was not found on the server; what is said is heard "
                                     "with it.") from None
        self._thread = threading.Thread(target=self._read, args=(side, start, since, take),
                                        name=f"jobos-live-{side}", daemon=True)
        self._thread.start()

    def _read(self, side: str, start: float, since: float,
              take: Callable[[str, float, bytes], object]) -> None:
        count, left = 0, b""                # samples that were given, or passed over
        while data := self._program.stdout.read(BLOCK):
            data = left + data
            whole = len(data) // 2 * 2
            data, left = data[:whole], data[whole:]
            # Nobody wants what was said before the call.
            early = min(whole // 2, max(0, round((since - start) * RATE) - count))
            if whole > 2 * early:
                take(side, start + (count + early) / RATE, data[2 * early:])
            count += whole // 2

    def write(self, data: bytes) -> None:
        """Give it what was added to the file. One that has ended, as on a damaged file, takes
        nothing any more."""
        try:
            self._program.stdin.write(data)
        except OSError:
            pass

    def end(self, at_once: bool = False) -> None:
        """Have it give what it still has, and end."""
        if at_once:
            self._program.kill()
        try:
            self._program.stdin.close()
        except OSError:
            pass
        self._thread.join(5)
        self._program.kill()
        self._program.wait()
        self._thread.join()
        self._program.stdout.close()


class Following:
    """Follows the files of the sound in the ring while the recorder writes them, from the moment
    `since` on. `take` is given the samples of each side with the moment at which they were heard,
    from a thread for each side.

    A file is opened for each read and closed again. On Windows nobody could remove one that is open
    here."""

    def __init__(self, where: Path | str, since: float, ffmpeg: str,
                 take: Callable[[str, float, bytes], object]):
        self._ring, self._since, self._ffmpeg, self._take = Path(where), since, ffmpeg, take
        self._start: int | None = None          # of the file that is being read
        self._at = 0                            # how much of it was read
        self._grew = 0.0
        self._decoders: list[Decoder] = []
        self.failed: Exception | None = None

    def run(self, stop: threading.Event) -> None:
        """Follow them until `stop` is set. What ends it before that is in `failed`."""
        try:
            while not stop.is_set():
                if not self.step():
                    stop.wait(LOOK)
        except Exception as error:
            self.failed = error
        finally:
            self._end(at_once=True)

    def step(self) -> bool:
        """Read what is new. Returns whether there was something."""
        try:
            named = [ring.parse_name(name) for name in os.listdir(self._ring)]
        except OSError:
            return False                        # the disk of the ring can be away for a while
        starts = sorted(start for track, start in filter(None, named) if track == ring.AUDIO)
        if self._start is None:
            before = [start for start in starts if start <= self._since]
            if not starts:
                return False
            self._begin(before[-1] if before else starts[0])
        data = self._more()
        if data:
            self._grew = time.monotonic()
            for decoder in self._decoders:
                decoder.write(data)
            return True
        later = [start for start in starts if start > self._start]
        if later and time.monotonic() - self._grew >= STILL:
            self._end()
            self._begin(later[0])
            return True
        return False

    def _more(self) -> bytes:
        try:
            with open(self._ring / ring.segment_name(ring.AUDIO, self._start), "rb") as file:
                file.seek(self._at)
                data = file.read(BLOCK)
        except OSError:
            return b""
        self._at += len(data)
        return data

    def _begin(self, start: int) -> None:
        self._start, self._at, self._grew = start, 0, time.monotonic()
        for side in transcribe.SIDES:
            self._decoders.append(Decoder(side, start, self._since, self._ffmpeg, self._take))

    def _end(self, at_once: bool = False) -> None:
        while self._decoders:
            self._decoders.pop().end(at_once)


# The words

def chosen(settings: dict) -> dict:
    """The server's settings as they hold for a call that goes on. Of the built-in recognizer that
    is the model of `transcribe.live_model`. Without that setting it is the one of
    `transcribe.model` where that is as small as `LIVE_MODEL`, and that one otherwise."""
    options = engines.options(settings)
    model = options.get("live_model")
    if not model:
        given = str(options.get("model") or engines.MODEL)
        model = given if given.partition(".")[0] in SMALL_ONES else LIVE_MODEL
    if str(options.get("engine") or engines.PACKAGE) != engines.PACKAGE:
        return settings
    return {**settings, "transcribe": {**options, "model": model}}


LIVE_MODEL = "base"
"""The model of the built-in recognizer that hears a call while it goes on. It takes a quarter of
the time of `small`."""

SMALL_ONES = ("tiny", "base")


class Ear:
    """The recognizer that the server's settings choose, held for as long as the call goes on.
    `words` are names that it should know beside those of the settings."""

    def __init__(self, settings: dict, words: list[str], work: Path | str):
        self._engine, lacks = engines.choose(chosen(settings))
        if self._engine is None:
            raise transcribe.Failure(lacks)
        self._language = engines.language(settings)
        self._words = [*dict.fromkeys([*words, *engines.words(settings)])]
        self._file = Path(work, "piece.wav")

    def load(self) -> None:
        """Load the model, where the recognizer is the built-in one. Any other one loads its own
        when it hears for the first time."""
        if isinstance(self._engine, engines.FasterWhisper):
            self._engine.loaded()

    def hears(self, piece: Piece) -> list[dict]:
        """What was said in a piece, as turns (`transcribe.turns`)."""
        if isinstance(self._engine, engines.FasterWhisper):
            said = self._engine.brief(piece.sound, self._language, self._words)
            heard = [{"start": 0.0, "end": piece.end - piece.start, "text": said}]
        else:
            heard = self._from_a_file(piece)
        return transcribe.turns({piece.side: heard}, piece.start)

    def _from_a_file(self, piece: Piece) -> list[dict]:
        try:
            with wave.open(str(self._file), "wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(RATE)
                out.writeframes(piece.sound)
            heard = engines.pieces(
                self._engine.transcribe(self._file, self._language, self._words),
                f"The engine {self._engine.name}")
            return transcribe.audible(heard, self._file)
        finally:
            files.remove(self._file)


class Hearing:
    """The whole of it: what the recorder writes, as words that `say` is given."""

    def __init__(self, task: dict, ear, say: Callable[[dict], object]):
        self._ear, self._say = ear, say
        self._now = Path(task["work"], NOW)
        self._following = Following(task["ring"], task["since"], task["ffmpeg"], self._take)
        self._lock = threading.Lock()
        self._cutters = {side: Cutter(side) for side in transcribe.SIDES}
        self._waiting = Waiting()
        self._read = {side: float(task["since"]) for side in transcribe.SIDES}
        self._told = 0.0
        self._loaded: float | None = None       # up to when the sound was read by then
        self._hears: float | None = None        # when the piece began that is heard now
        self._is_slow = False

    def run(self, stop: threading.Event) -> None:
        """Hear until `stop` is set. The sound is read from the first moment on, also while the
        model is loaded."""
        over = threading.Event()
        thread = threading.Thread(target=self._following.run, args=(over,), name="jobos-live-ring",
                                  daemon=True)
        thread.start()
        try:
            self._ear.load()
            self._begin()
            asked, until = None, 0.0
            while not stop.is_set():
                if self._following.failed is not None:
                    raise self._following.failed
                if asked is None and (asked := self._asked()) is not None:
                    until, cut = time.monotonic() + PATIENCE, False
                hurry = asked is not None and (min(self._read.values()) >= asked
                                               or time.monotonic() >= until)
                if hurry and not cut:
                    self._cut_now()
                    cut = True
                heard = self._hear(hurry)
                if hurry and not self._waits_since(asked - BEHIND):
                    self._say({"now": asked})
                    asked = None
                if not heard:
                    self._tell_how_far()
                    stop.wait(LOOK)
        finally:
            over.set()
            thread.join()

    def _begin(self) -> None:
        with self._lock:
            self._loaded = max(self._read.values())
        self._say({"ready": True})

    def _take(self, side: str, at: float, sound: bytes) -> None:
        """Take what was read, in the thread that reads. The recognizer can be at one piece for
        minutes meanwhile, so it is seen here whether it keeps up."""
        with self._lock:
            for piece in self._cutters[side].feed(at, sound):
                self._waiting.add(piece)
            self._read[side] = at + len(sound) / 2 / RATE
            unheard = min((moment for moment in (self._hears, self._waiting.first())
                           if moment is not None), default=None)
            is_slow = (unheard is not None and self._loaded is not None
                       and max(self._read.values()) - max(unheard, self._loaded) >= SLOW)
            was_slow, self._is_slow = self._is_slow, is_slow
        if is_slow != was_slow:
            self._say({"slow": is_slow})

    def _asked(self) -> float | None:
        """The moment in the file `now`, which is removed with that."""
        try:
            moment = float(self._now.read_text(encoding="utf-8"))
            files.remove(self._now)
        except (OSError, ValueError):
            return None
        return moment

    def _cut_now(self) -> None:
        with self._lock:
            for cutter in self._cutters.values():
                for piece in cutter.rest():
                    self._waiting.add(piece)

    def _hear(self, hurry: bool) -> bool:
        """Hear one piece, where one is due. Returns whether there was one."""
        with self._lock:
            piece = self._waiting.next(self._read, hurry)
            passed = self._waiting.passed_over()
            self._hears = piece.start if piece else None
        for stretch in passed:
            self._say({"passed": [round(moment, 2) for moment in stretch]})
        if piece is None:
            return False
        for turn in self._ear.hears(piece):
            self._say(turn)
        with self._lock:
            self._hears = None
        return True

    def _waits_since(self, moment: float) -> bool:
        """Whether anything waits that was said after this moment."""
        with self._lock:
            newest = self._waiting.newest()
        return newest is not None and newest > moment

    def _tell_how_far(self) -> None:
        """Say up to when everything was heard, where that is a second later than before."""
        with self._lock:
            open_ones = [cutter.began for cutter in self._cutters.values()]
            reached = min(moment for moment in (*self._read.values(), self._waiting.first(),
                                                *open_ones) if moment is not None)
        if reached >= self._told + 1:
            self._told = reached
            self._say({"upto": round(reached, 2)})


def main(argv: list[str], say: Callable[[dict], object],
         stop: threading.Event | None = None) -> int:
    """Hear the call that the task file `argv[0]` names. It has the `ring`, the moment `since` which
    is wanted, the `ffmpeg`, the server's `settings`, the `names` of the person, and a directory to
    `work` in."""
    task = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    try:
        with memory.shortage():
            Hearing(task, Ear(task["settings"], task["names"], task["work"]), say).run(
                stop or threading.Event())
        return 0
    except (transcribe.Failure, engines.EngineError) as error:
        say({"error": str(error)})
    except memory.Short:
        return memory.SHORT
    except Exception as error:
        # What an engine says of its error can repeat what it heard, and this goes to a person who
        # may read that.
        say({"error": f"The recognizer failed: {type(error).__name__}: {error}."})
    return 1


def _alone() -> Callable[[dict], None]:
    """Keep the standard output for what this process has to say, and return what says it. A
    recognizer prints what it likes, also what it heard, and that goes nowhere."""
    out = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, 1)
    os.dup2(nowhere, 2)
    os.close(nowhere)
    one_line = threading.Lock()

    def say(what: dict) -> None:
        with one_line:
            out.write(json.dumps(what) + "\n")
            out.flush()

    return say


def as_child(work: Callable[[list[str], Callable[[dict], object]], int]) -> int:
    """Do the work of a process that the server has started, `main` here, and return its status."""
    # As the process that makes a transcript: the lowest priority, whatever the server's own is,
    # the first to end where the memory runs out, and an end when the server is gone.
    if hasattr(os, "setpriority"):
        with contextlib.suppress(OSError):
            os.setpriority(os.PRIO_PROCESS, 0, 19)
    memory.end_first()
    say = _alone()
    threading.Thread(target=transcribe._end_with_server, daemon=True).start()
    return work(sys.argv[1:], say)


if __name__ == "__main__":
    sys.exit(as_child(main))
