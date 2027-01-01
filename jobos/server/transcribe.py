"""Transcripts: what was said in a meeting, with the two sides kept apart.

A sound segment holds the far side (what the computer played: the other people) and the near
side (the microphone: the person) as two streams, so who spoke does not have to be guessed.
Each segment of a meeting is heard by itself, when it has arrived:

1. `split` writes each side as a mono WAV file at 16 kHz, which is what recognizers take.
2. An engine (`jobos.server.engines`) says what it hears in each of the two files.
3. `audible` drops what was heard where there is no sound: a recognizer writes words over
   silence, and a segment can begin and end with some.
4. `turns` puts what is left of both sides in order: `them` for the far side, `me` for the
   near one.

The words are kept in the records with the segment that they were heard in, and the transcript
of a meeting is put together from them when it is asked for (`jobos.server.hearing`). So a
segment that arrives late is the only one that is heard for it, and one that is delivered again
takes the words of the delivery before with it.

For the people and programs that read files, the whole transcript of a meeting is kept under the
job in the server's data directory as well, as `jobs/<job>/meetings/<meeting>.json` (the meeting,
the engine, model and language used, the turns, the stretches that are `missing`, and `input`,
the hash of the meeting's segments as `meetings.found` gives it) and `<meeting>.txt`, the same for
a person to read, with the times on the clock that the job had when it was written. The two are
written when the meeting is over and no segment of it waits to be heard, and are removed when its
sound changes. Earlier versions of JobOS made the transcript of a meeting as a whole, and these two
files are all there is of it. It is given out for as long as the meeting has the `input` that it
was made from (`published`).

Recognition is heavy, so it does not run in the server itself. `Maker` starts this module as
a child process for one segment at a time, at the lowest priority, and ends it, with every
program it started, when it takes far too long or when the server ends.
"""

from __future__ import annotations

import functools
import hashlib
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
import wave
from array import array
from pathlib import Path
from typing import Callable, Collection

import jobos
from jobos import files, paths, programs, ring
from jobos.client import describe, pairing
from jobos.server import battery, clock, engines, hearing, meetings, memory
from jobos.server.archive import Archive, begins, ffmpeg_input
from jobos.server.refused import Refused
from jobos.server.store import Store

log = logging.getLogger("jobos.server")

RATE = 16000
"""Samples a second in the sound that is handed to a recognizer."""

SILENT_PEAK = 1
"""The largest sample, in steps of 16-bit sound, at or below which a stretch holds no sound.
Silence that was encoded and decoded again sits at one step at most. The quietest voice is
far above it."""

TIMEOUT_FLOOR = 1800
TIMEOUT_PER_SECOND = 6
"""How long one segment may take: half an hour, in which the first one downloads the model, and
six seconds for every second of its sound. A recognizer on a slow processor runs both sides in
about twice their length; many times that is not slowness."""

LOOK_SECONDS = 10.0
"""How much one look at the child counts for at the most against that time. The maker looks every
other second. On Windows the seconds of `time.monotonic` go on while the computer sleeps, and a
child in whose work a night lay has done nothing wrong."""

OLD_ONES = 4
"""Every so many files is one of the meetings that ended long ago, or one that failed once, for as
long as one of these waits. The others are of meetings that go on or have just ended."""

THREADS = 4
"""How many threads the recognizer is given at the most. It would take this many by itself, on a
computer with fewer processors as well."""

LIVE_SECONDS = 1800
"""How old a recording is at the least that is heard while a process hears the call that goes on
(`jobos.server.live`)."""

FRESH_SECONDS = 30
"""How old the status of a recorder can be that still tells what goes on now. A recorder that runs
writes one every few seconds."""

END_SECONDS = 5
"""How long the program that ends the child's tree on Windows may take."""

WATCH_SECONDS = 1.0
"""How long the child waits on Windows before it asks again whether the server still holds
the other end of its standard input."""

CALLS = "calls"
"""The name of this pass in `memory.Room`."""

WRITING = "writing a recording down"
"""What it does, in the sentence that says that it waits for memory."""

FULL = 73
"""The status of a child for whose files a disk had no room. It could write nothing there that says
so in words."""

NO_ROOM = ("The disk of this computer has no room left for the server, which tries again a quarter "
           "of an hour later at the earliest.")
"""What the recordings wait for then."""

GIVEN_UP = "given up, because it was replaced, deleted or asked for anew"
"""What the log says of a segment whose words nobody wants any more."""

DAMAGED = "The file in the archive is damaged: it does not hold what the computer delivered."
MISSING = "The file of this recording is missing from the archive."
"""Why a segment cannot be heard whose file is not the delivery that the records name."""

SIDES = {"far": "them", "near": "me"}

WINDOWS = sys.platform == "win32"

NEW_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
"""On Windows the child is started as a process group of its own, apart from the server's."""

_BLOCK = 1 << 16
_LOWEST = (getattr(subprocess, "IDLE_PRIORITY_CLASS", 0x40)
           | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))


class Failure(Exception):
    """A segment that cannot be heard. Its text is one sentence for the person."""


def allowed(seconds: float) -> float:
    """How long the words of a segment of `seconds` may take before it is given up."""
    return TIMEOUT_FLOOR + TIMEOUT_PER_SECOND * seconds


def threads(called: bool) -> int:
    """How many threads the recognizer is given: `THREADS`, or as many as this computer has
    processors where these are fewer. Where somebody is in a call at this computer (`called`) it is
    a quarter of the processors if that is fewer, and at least one."""
    processors = os.cpu_count() or 1
    return max(1, min(THREADS, processors // 4 if called else processors))


def in_a_call(store: Store, dirs: paths.Dirs) -> bool:
    """Whether somebody is in a call at this computer, as far as the recorder of the server's own
    home tells. One of another home or another account is not looked at.

    The recorder tells it in its status, while it records the sound: somebody is, unless the others
    are quiet, which they are where `quiet_since` has a time. Where a recorder does not say whether
    they are, somebody is for as long as a meeting of this computer may still be going on."""
    try:
        status = files.read_json(pairing.ring_dir(dirs) / "status.json")
        paired = pairing.load(dirs)
    except OSError:
        return False
    written = describe.written(status)
    if written is None or abs(store.clock() - written) >= FRESH_SECONDS:
        return False
    audio = status.get("audio")
    if not isinstance(audio, dict) or audio.get("state") != "running":
        return False
    if "quiet_since" in audio:
        return audio["quiet_since"] is None
    return paired is not None and store.goes_on(paired.client)


def kept(root: Path | str, job: str, identifier: str) -> tuple[Path, Path]:
    """Where a meeting's transcript is kept under the data directory `root`: the JSON file
    and the text file."""
    where = Path(root, "jobs", job, "meetings")     # in one step: a list asks for hundreds
    return where / f"{identifier}.json", where / f"{identifier}.txt"


_FILE = re.compile(r"([0-9]{8}T[0-9]{4}-[0-9a-f]+)\.(?:json|txt)(\.[^.]+\.tmp)?")
"""A file of a job's kept transcripts (`kept`): the meeting's identifier, and behind the name what
`files.write_atomic` puts there until the file is whole."""


def _drop(path: Path) -> bool:
    """Remove a file of a transcript. Returns whether it is gone. One that cannot be removed now,
    as a file that is open on Windows, is said in the log."""
    try:
        files.remove(path)
    except OSError as error:
        log.warning("the transcript %s stays for now: it could not be removed (%s)", path, error)
        return False
    return True


def read(root: Path | str, job: str, identifier: str) -> dict | None:
    """A meeting's transcript as it is kept, None where there is none."""
    return files.read_json(kept(root, job, identifier)[0])


NOTHING = "Nothing was said that the recognizer made out."
"""What stands where a transcript has no turn."""

NO_WORDS_YET = "No words of this meeting are there yet."
"""The same while more of a meeting's sound is to be listened to. Somebody can have talked since its
first minute."""


def lines(document: dict, by: clock.Clock) -> list[str]:
    """A transcript's turns, one line each: the time on the clock `by`, who spoke, and the
    words. A stretch whose sound could not be made into words has a line in its place."""
    said = [(turn["start"], 1, f"{by.written(turn['start'], '%H:%M:%S')}  {turn['side']:4}  "
                               f"{turn['text']}") for turn in document["turns"]]
    for hole in document.get("missing") or ():
        start, end = (by.written(moment, "%H:%M")
                      for moment in (hole["start"], meetings.nearest(hole["end"])))
        # The error of a package can have several lines.
        reason = " ".join(filter(None, map(str.strip, hole["reason"].splitlines())))
        said.append((hole["start"], 0, f"{start} to {end}: this stretch could not be made into "
                                       f"words: {reason}"))
    return [line for *_, line in sorted(said, key=lambda one: one[:2])]


def text(document: dict, by: clock.Clock) -> str:
    """A transcript as a text for a person to read, with its times on the clock `by`. The text is
    kept, and the time zone of the job can be changed later, so its head says whose clock it is."""
    meeting = document["meeting"]
    until = meetings.until(meeting["began"], meeting["ended"])
    head = (f"Meeting {meeting['id']} of {meeting['job']}, "
            f"{by.span(meeting['began'], until, '%H:%M')}")
    body = lines(document, by) + ([] if document["turns"] else [NOTHING])
    return "\n".join([head, *filter(None, [by.said()]), "", *body]) + "\n"


def published(store: Store, root: Path | str, meeting: dict, open: bool = False,
              lacks: str | None = None, named: str | None = None) -> dict | None:
    """The transcript of a meeting as the records have it now, None where there is none to
    give.

    It is put together from the words of the meeting's files (`hearing.Heard.transcript`, which
    says what `lacks` is). A meeting of which no file was heard by itself has the transcript that
    was made of it as a whole, where that is ready and of the sound that the meeting has now.

    An asker who says with `open` that it knows of meetings that may still be going on is given the
    words that are there, whatever is missing, with `said_until`. Everybody else is given those of
    a meeting that is over and of which no file waits.

    With `named`, a wording that somebody was given before, it is the transcript of the words that
    this stands for, whatever was said since. It is refused with `other_words` where the meeting
    has others now (`has`)."""
    if not open and (meeting["open"] or meeting["state"] != "ready"):
        return None
    if named is not None and not has(store, root, meeting, named):
        raise Refused(409, "other_words",
                      f"the meeting {meeting['id']} has other words now than those that were read: "
                      "a recording of it was deleted, replaced or heard anew since, or one came "
                      "late. Read its transcript again from the beginning")
    document = store.heard.transcript(meeting, lacks, named)
    if document is not None:
        if not open:
            del document["said_until"]
        return document
    if meeting["state"] != "ready":
        return None
    document = read(root, meeting["job"], meeting["id"])
    if not isinstance(document, dict) or document.get("input") != meeting["sound"]:
        return None
    return document


@functools.lru_cache(maxsize=1 << 13)
def _known(path: Path, number: int, size: int, changed: int
           ) -> tuple[str, str | None, tuple[float | None, float | None]]:
    """The SHA-256 of a kept transcript, the `input` that it names, and when its first word was said
    and its last one ended. A list of meetings asks for that of each, so a file is read once for as
    long as it is the same.

    What is compared is its path, the number that it has on its disk, its size, and the time of its
    last change in nanoseconds. The number tells a transcript from the one whose place it took, also
    where both are of one length and were written in the same moment: the earlier file is still
    there while the later one is written. Nothing that was said is held here."""
    data = files.patiently(path.read_bytes)
    try:
        document = json.loads(data)
    except ValueError:
        document = None
    if not isinstance(document, dict):
        document = {}
    turns = document.get("turns") or []
    return (hashlib.sha256(data).hexdigest(), document.get("input"),
            (min((turn["start"] for turn in turns), default=None),
             max((turn["end"] for turn in turns), default=None)))


def _digest(root: Path | str, meeting: dict
            ) -> tuple[str | None, str | None, tuple[float | None, float | None]]:
    """What `_known` says of the transcript of a meeting as its file is now, and None for all of it
    where that cannot be read."""
    path = kept(root, meeting["job"], meeting["id"])[0]
    try:
        now = os.stat(path)
        return _known(path, now.st_ino, now.st_size, now.st_mtime_ns)
    except OSError:
        return None, None, (None, None)


def talk(store: Store, root: Path | str, meeting: dict) -> tuple[float | None, float | None]:
    """When the first word of a meeting was said and when the last one ended, None for each that is
    not known (yet), as `hearing.Heard.talk` has it. Where the transcript was made as a whole, the
    words are in its file alone."""
    said = store.heard.talk(meeting)
    if said == (None, None) and meeting["state"] == "ready":
        _, sound, whole = _digest(root, meeting)
        if sound == meeting["sound"]:
            return whole
    return said


def wording(store: Store, root: Path | str, meeting: dict, open: bool = False) -> str | None:
    """Which words the transcript of a meeting has, as a text that stands for just these. Whoever is
    given the words is given it with them, and names it for what is kept of them. None while no
    transcript is given (`published`). With `open` it is that of the words so far, and None where
    there are none yet.

    It is made of the words and not of the sound: a deletion can leave other words of sound that
    reads as before. The words are those of the meeting's files as the records have them
    (`hearing.Heard.wording`). Only a transcript that was made as a whole has its words in no other
    place than its own file."""
    if not open and (meeting["state"] != "ready" or meeting["open"]):
        return None
    of_files = store.heard.wording(meeting)
    if of_files is not None or meeting["state"] != "ready":
        return of_files
    digest, sound, _ = _digest(root, meeting)
    return digest if sound == meeting["sound"] else None


def has(store: Store, root: Path | str, meeting: dict, named: str) -> bool:
    """Whether the words that the wording `named` stands for are still those with which the meeting
    begins. More can have been said since."""
    return (store.heard.up_to(meeting, named) is not None
            or named == wording(store, root, meeting, True))


def read_as(store: Store, root: Path | str, meeting: dict, named: str) -> list[dict] | None:
    """The turns that the wording `named` stands for, None where the meeting's transcript has other
    words now or is not given any more."""
    document = published(store, root, meeting)
    # Asked for once the words are read: others that have taken their place have another one.
    now = wording(store, root, meeting)
    if document is None or now is None or now != named:
        return None
    return document.get("turns") or []


def shown(store: Store, root: Path | str, job: str, identifier: str,
          settings: dict | None = None, open: bool = False, named: str | None = None) -> dict:
    """A meeting with the turns of its transcript, as the owner's address gives it. A
    meeting whose transcript is not ready has no turns, and `meeting` says where it stands.
    Without `open` one that may still be going on is answered for in the same way, whatever
    there is of it (`meetings.shown`). With `open` the turns are those that are there.

    `missing` has the stretches between them whose sound has no words, each with its `start`, its
    `end`, whether it `waits` to be made into words, and the `reason`. With `open`, a meeting that
    may still be going on also has `hung_up` where its last call has ended (`meetings.hung_up`).
    One that is several calls has `calls` with the time of each (`meetings.several`).

    With the wording `named` the turns and the stretches are those of the words that it stands for.
    `meeting` is as it is now all the same, and `read` has what is to be said of these words in the
    place of its `wording` and its `said_until`."""
    lacks = engines.choose(settings or {})[1]
    store.job(job)
    with store.transaction():       # the meeting and its words as they are at one moment
        meeting = store.meeting(job, identifier)
        document = published(store, root, meeting, open, lacks, named) or {}
        given = meetings.given(store, meeting, lacks, open)
        ended = meetings.hung_up(store, meeting) if open else None
        calls = meetings.several(store, meeting, given["began"], given["ended"])
    answer = {"meeting": {**given, **({} if ended is None else {"hung_up": ended}),
                          **({"calls": calls} if calls else {})},
              "engine": document.get("engine"), "model": document.get("model"),
              "language": document.get("language"), "made_at": document.get("made_at"),
              "turns": document.get("turns") or [], "missing": document.get("missing") or []}
    if named is not None and document:
        answer["read"] = {"wording": named, **{key: document[key] for key in ("said_until",)
                                               if key in document}}
    return answer


# The sound of a segment

def _streams(path: str, ffprobe: str) -> dict[str, tuple[int, float]]:
    """The stream of each side in a sound segment, and how many seconds after the other one it
    begins, `{"far": (index, seconds), "near": (index, seconds)}`. A side the file does not have is
    left out, and a file that cannot be read has none."""
    try:
        done = engines.run([ffprobe, "-v", "error", "-show_entries",
                            "stream=index,codec_type,start_time:stream_tags=title", "-of", "json",
                            *ffmpeg_input(path)])
        found = json.loads(done.stdout or "{}") if done.returncode == 0 else {}
    except FileNotFoundError:
        raise Failure(f"{ffprobe} was not found on the server; transcripts are made with "
                      "it.") from None
    except (OSError, ValueError):
        return {}
    streams: dict[str, tuple[int, float]] = {}
    late = begins(found.get("streams") or [])
    for index, side in meetings.sides(found.get("streams") or []).items():
        streams.setdefault(side, (index, late[index]))
    return streams


def _decode(path: str, streams: dict[str, tuple[int, float]], work: Path,
            ffmpeg: str) -> dict[str, Path]:
    """The sides of one segment as raw 16-bit sound in `work`; empty where ffmpeg cannot
    read the file. Raises `OSError` where the disk has no room for them."""
    command = [ffmpeg, "-v", "error", "-nostdin", "-y", *ffmpeg_input(path)]
    raw = {side: work / f"{side}.raw" for side in streams}
    for side, (index, _) in streams.items():
        command += ["-map", f"0:{index}", "-ac", "1", "-ar", str(RATE), "-f", "s16le",
                    str(raw[side])]
    try:
        done = engines.run(command)
    except FileNotFoundError:
        raise Failure(f"{ffmpeg} was not found on the server; transcripts are made with "
                      "it.") from None
    except OSError:
        return {}
    if done.returncode == 0:
        return raw
    # ffmpeg says in words alone that a disk is full, each version in others. What it has written
    # by then is still there, so a block of one's own finds no room either, and the system says so.
    files.write_atomic(work / "room", bytes(_BLOCK))
    return {}


def _silence(out: wave.Wave_write, samples: int) -> None:
    while samples > 0:
        count = min(samples, _BLOCK)
        out.writeframesraw(bytes(2 * count))
        samples -= count


def split(path: Path | str, work: Path | str, ffmpeg: str = "ffmpeg",
          ffprobe: str = "ffprobe") -> dict[str, Path]:
    """Write the two sides of a sound segment into `work`, `far.wav` and `near.wav`: mono, 16 kHz.
    Returns their paths. Raises `Failure` where there is no sound that could be read.

    A segment that its writer could not close (it has no length in its header) is read to its last
    packet. A side that the segment lacks, or has less of, is silent there, and so is one that
    begins later than the other until it does (`archive.begins`). So the two files are of one length
    and a moment has the same place in both.

    The segment is read as Matroska and nothing else (`archive.ffmpeg_input`), so what it holds
    cannot make ffmpeg open another file.
    """
    work = Path(work)
    streams = _streams(str(path), ffprobe)
    raw = _decode(str(path), streams, work, ffmpeg) if streams else {}
    counts = {side: one.stat().st_size // 2 for side, one in raw.items()}
    if not any(counts.values()):
        raise Failure("The sound of this recording could not be read.")
    late = {side: round(streams[side][1] * RATE) for side in counts}
    samples = max(late[side] + count for side, count in counts.items())
    paths = {side: work / f"{side}.wav" for side in SIDES}
    for side, target in paths.items():
        with wave.open(str(target), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(RATE)
            written = late.get(side, 0)
            _silence(out, written)
            if side in raw:
                with open(raw[side], "rb") as source:
                    for block in iter(lambda: source.read(2 * _BLOCK), b""):
                        out.writeframesraw(block[:len(block) // 2 * 2])
                        written += len(block) // 2
            _silence(out, samples - written)
    for one in raw.values():
        files.remove(one)
    return paths


# From what was heard to turns

def audible(heard: list[dict], path: Path | str) -> list[dict]:
    """The pieces of `heard` that lie over sound in the WAV file they were heard in.

    A piece is dropped when no sample of its stretch rises above `SILENT_PEAK`: it was
    written over nothing. So is one that lies past the end of the file.
    """
    with wave.open(str(path), "rb") as sound:
        rate, total = sound.getframerate(), sound.getnframes()
        left = []
        for piece in heard:
            first = min(total, max(0, int(piece["start"] * rate)))
            last = min(total, max(first, int(piece["end"] * rate)))
            sound.setpos(first)
            samples = array("h")
            samples.frombytes(sound.readframes(last - first))
            if sys.byteorder == "big":
                samples.byteswap()
            if samples and max(max(samples), -min(samples)) > SILENT_PEAK:
                left.append(piece)
    return left


def _words(said: str) -> str:
    """What a recognizer wrote for one piece, as the words of a turn: empty for a note about
    noise, such as `(music)` or `[BLANK_AUDIO]`, which is not something anybody said."""
    said = said.strip().removeprefix("- ").strip()
    if said and said[0] in "([\u266a" and said[-1] in ")]\u266a":
        return ""
    return said


def turns(heard: dict[str, list[dict]], start: float) -> list[dict]:
    """The turns of sound that began at `start`, in the order of their beginning.

    `heard` holds the pieces of each side with times from the start of the sound. A turn is
    `start` and `end` on the clock of the `start` that is given, `side` (`them` for the far side,
    `me` for the near one) and `text`. Where both sides begin in the same moment, the far side
    comes first.
    """
    found = []
    for side, who in SIDES.items():
        for piece in heard.get(side) or []:
            said = _words(piece["text"])
            if said:
                found.append({"start": round(start + piece["start"], 2),
                              "end": round(start + piece["end"], 2), "side": who, "text": said})
    found.sort(key=lambda turn: turn["start"])
    return found


def tools(settings: dict) -> tuple[str, str]:
    """The `ffmpeg` and the `ffprobe` that a meeting's sound is read with, each as it is
    started: the ffmpeg that the server's `settings` name, found as `programs.find` finds
    it, and the probe that belongs to it. One that is not found keeps its name."""
    named = str(settings.get("ffmpeg") or "ffmpeg")
    return programs.find(named) or named, programs.ffprobe_for(named)


def _own(path: str, sha256: str, work: Path) -> Path:
    """A copy in `work` of the segment at `path`, the delivery with this SHA-256. Another delivery
    can take its place in the archive at any moment, and a deletion remove it. So what is heard is
    the copy, and nothing is where that is not the delivery that was asked for."""
    copy, digest = work / "sound.mkv", hashlib.sha256()
    try:
        with open(path, "rb") as source, open(copy, "wb") as target:
            for block in iter(lambda: source.read(_BLOCK), b""):
                digest.update(block)
                target.write(block)
    except FileNotFoundError:
        raise Failure(MISSING) from None
    if digest.hexdigest() != sha256:
        raise Failure(DAMAGED)
    return copy


class _Warnings(logging.Handler):
    """What an engine says in its log while it hears. The process that hears has no log of its own,
    so the server writes these sentences into its log."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.sentences: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.sentences.append(record.getMessage())


def make(task: dict, engine=None) -> dict:
    """The words of one segment, as `hearing.Heard.write` keeps them, and the `warnings` of the
    engine for the server's log where there are any.

    `task` names the `path` of the segment and its `sha256`, the server's `settings` and a
    directory to `work` in. The engine is the one the settings choose, unless one is given.
    """
    settings = task.get("settings") or {}
    if engine is None:
        engine, missing = engines.choose(settings)
        if engine is None:
            raise Failure(missing)
    work = Path(task["work"])
    own = _own(task["path"], task["sha256"], work)
    sound = split(own, work, *tools(settings))
    language, words = engines.language(settings), engines.words(settings)
    heard, warnings = {}, _Warnings()
    engines.log.addHandler(warnings)
    try:
        for side in SIDES:
            said = engines.pieces(engine.transcribe(sound[side], language, words),
                                  f"The engine {engine.name}")
            heard[side] = audible(said, sound[side])
    finally:
        engines.log.removeHandler(warnings)
    with wave.open(str(sound["far"]), "rb") as far:
        seconds = far.getnframes() / far.getframerate()
    made = {"turns": turns(heard, 0), "seconds": seconds, "engine": engine.name,
            "model": engine.model, "language": language}
    return made | ({"warnings": warnings.sentences} if warnings.sentences else {})


# The child process

def main(argv: list[str] | None = None) -> int:
    """Hear the segment that the task file `argv[0]` names, and leave its words in the task's
    working directory (`words.json`) with `outcome.json`, which says that they are there or, in one
    sentence, why they are not. Where the memory ran out or a disk is full, which is no fault of the
    segment, the status alone says it."""
    argv = sys.argv[1:] if argv is None else argv
    task = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    work = Path(task["work"])
    try:
        try:
            with memory.shortage():
                files.write_json(work / "words.json", make(task))
            outcome = {"ok": True}
        except (Failure, engines.EngineError) as error:
            outcome = {"error": str(error)}
        except memory.Short:
            return memory.SHORT
        except Exception as error:
            if isinstance(error, OSError) and error.errno in files.NO_ROOM:
                raise
            traceback.print_exc()
            outcome = {"error": f"The transcription failed: {type(error).__name__}: {error}."}
        files.write_json(work / "outcome.json", outcome)
    except OSError as error:
        if error.errno not in files.NO_ROOM:
            raise
        return FULL
    return 0 if outcome.get("ok") else 1


def _end_with_server() -> None:
    """End this process, and what it started, when the server that started it is gone.

    The server holds the other end of this process's standard input and writes nothing to
    it. When the server closes that end or dies, a read here ends, also when the server had
    no chance to say goodbye.

    On Windows the standard input is not read. A read that waits on a pipe there keeps
    other calls on the same pipe waiting until it returns, and a library can make such a
    call on the standard input while it is loaded: the import of a recognizer then never
    comes back. So the pipe is asked every `WATCH_SECONDS` whether its other end is still
    open, which waits for nothing. Where the standard input is no pipe, as for a person who
    starts this module in a console, nothing is watched and this process is not ended.
    """
    if WINDOWS:
        # Only Windows has these two modules.
        import _winapi
        import msvcrt
        try:
            pipe = msvcrt.get_osfhandle(0)
            while True:
                _winapi.PeekNamedPipe(pipe, 0)
                time.sleep(WATCH_SECONDS)
        except BrokenPipeError:
            pass        # the other end is closed
        except OSError:
            return      # no standard input, or one that is no pipe
    else:
        try:
            while os.read(0, 4096):
                pass
        except OSError:
            pass
    engines.stop_children()
    if os.name == "posix" and os.getpgrp() == os.getpid():
        os.killpg(os.getpgrp(), signal.SIGKILL)     # also what a recognizer started
    os._exit(1)


def _as_child() -> int:
    # The lowest priority, and not one so many steps below the server's own: from a server
    # that runs above the usual priority, a step would end above the lowest.
    if hasattr(os, "setpriority"):
        try:
            os.setpriority(os.PRIO_PROCESS, 0, 19)
        except OSError:
            pass
    memory.end_first()
    threading.Thread(target=_end_with_server, daemon=True).start()
    status = main()
    if status == FULL:
        os._exit(status)    # Python itself ends with another one where its output finds no room
    return status


class Maker:
    """Has the sound segments of meetings heard, one at a time, each in a child process of the
    server, and keeps their words.

    `tend` is called every few seconds: it looks after the child that runs and starts the
    next. A child goes on when its meeting grows, since it hears one segment and no more. It is
    ended where that was replaced or deleted, or where somebody asked for its meeting to be heard
    anew. One that fails, or runs longer than `allowed`, has its segment tried once more
    (`hearing.TRIES`), and after that not again until somebody asks for it.

    The segments of meetings that go on or have just ended come first (`hearing.Heard.due`), and
    every fourth is another one (`OLD_ONES`), so that neither keeps the other waiting forever. A
    child on another one is ended when a segment of the first kind arrives. That happens once to
    a segment, and not to one whose turn it is as the fourth.

    `called` says whether somebody is in a call at this computer (`in_a_call`), and is asked before
    each child is started: beside a call the recognizer is given fewer threads (`threads`). A child
    that was started before the call goes on with those that it has. With the setting
    `transcribe.during_calls` off, none is started beside a call, and one that runs when a call
    begins is ended and its segment waits again.

    `room` is the memory that this shares with the pass that reads the screens. While what a child
    needs of it is not free none is started, and after Linux has ended one for want of memory none
    for `memory.AFTER` seconds. That is no failure: the segment waits again, and the records have
    the sentence that says why (`hearing.Heard.hold`). It is the same after a disk had no room for
    the files of a child.

    `live` says whether a process hears the call that goes on at this computer
    (`live.Listener.is_listening`). A recording waits then until that is over or it is
    `LIVE_SECONDS` old, so that nobody pays twice for a call while it goes on.

    `low` says whether the battery of this computer is to be spared (`battery.Battery.is_low`). None
    is started then either, and the records say so in the same place. A child that runs is left to
    its end. It hears one file, and the next one on that file would begin anew and take more of the
    battery in all.

    The server's log has a line when a segment is begun, and one when it is done, has failed, or is
    given up with its child. The lines name the meeting and the segment and hold nothing of what
    was said.

    The child is started so that everything it starts can be ended with it, the programs
    that read the sound and the recognizer with whatever that starts in turn: as a session
    of its own where there are sessions, and as a process group of its own on Windows.
    """

    def __init__(self, store: Store, archive: Archive, state: Path | str,
                 settings: dict | None = None, called: Callable[[], bool] = lambda: False,
                 room: memory.Room | None = None, low: Callable[[], bool] = lambda: False,
                 live: Callable[[], bool] = lambda: False):
        self.store = store
        self.archive = archive
        self.state = Path(state)
        self.settings = settings or {}
        self.called, self.low, self.live = called, low, live
        self.room = room or memory.Room()
        # Before this moment the memory is not looked at again, and no child is started.
        self._next = float("-inf")
        self._held: str | None = None       # why, as the records have it
        self.during_calls = engines.options(self.settings).get("during_calls", True)
        self.child: subprocess.Popen | None = None
        # The segment that it hears, as `hearing.Heard.due` gave it.
        self.file: dict | None = None
        # When it was started and when it was looked at last, and the seconds of its work by the
        # looks.
        self.started = self._looked = self._worked = 0.0
        # How many segments of meetings that go on were begun since another one was, and whether
        # the child that runs may be ended for such a one.
        self._new_ones = 0
        self._gives_way = False
        self._output = None
        # The whole meetings whose two files need no more writing, by job and identifier; None
        # until it was looked at which of them an earlier server had written.
        self._written: set[tuple[str, str]] | None = None

    @property
    def output(self) -> Path:
        """Where the last child's own output is kept, for a failure that gave no reason."""
        return self.state / "transcribe.log"

    def _work(self, client: str, name: str) -> Path:
        return self.state / "transcribe" / f"{client}-{name}"

    def begin(self) -> None:
        """For a server that starts: no child of an earlier server is left to finish what
        the records call running, and its working directories are of no use."""
        self.store.heard.recover()
        shutil.rmtree(self.state / "transcribe", ignore_errors=True)

    def tend(self) -> None:
        """Look after the child that runs. When none does, start one for the next segment that
        waits, if there is an engine to hear it with."""
        free = self.child is None or self._look_after()
        self._write_whole()
        engine = engines.choose(self.settings)[0]
        if not free or engine is None or time.monotonic() < self._next:
            return
        called = self.called()
        if called and not self.during_calls:
            self._hold(None)
            return
        fourth = self._new_ones + 1 >= OLD_ONES
        due = self.store.heard.due(old_first=fourth)
        if due and self.live() and self.store.clock() - due["start"] < LIVE_SECONDS:
            self._hold(None)
            return
        if self._is_held(due):
            return
        if due is not None:
            self._new_ones = self._new_ones + 1 if due["new"] else 0
            self._gives_way = not (due["new"] or fourth or due["gave_way"])
            try:
                self.store.heard.begin(due)
                self._start(due, threads(called))
            finally:
                if self.child is None:
                    self.room.gives_back(CALLS)

    def _is_held(self, due: dict | None) -> bool:
        """Whether the segment that is `due` has to wait for the battery or for memory. Where it has
        not, what its child needs is held for it, and nothing is said of a wait any more."""
        if due is not None and self.low():
            self._hold(battery.WAITS)
            return True
        free = None if due is None else self.room.takes(CALLS, engines.NEED)
        self._hold(None if free is None else memory.waits(WRITING, engines.NEED, free),
                   memory.LOOK)
        return free is not None

    def _hold(self, sentence: str | None, seconds: float = 0) -> None:
        """Start no child for so many seconds, for the reason that `sentence` gives, or have it said
        with None that nothing waits for one. The log has a reason once, also where it comes with
        other numbers."""
        if sentence is not None:
            self._next = time.monotonic() + seconds
        if sentence != self._held:
            said = re.sub(r"\d", "", self._held or "")
            if sentence is not None and re.sub(r"\d", "", sentence) != said:
                log.warning("what is said in calls is not written down now: %s", sentence)
            self.store.heard.hold(sentence)
            self._held = sentence

    def _ran_out(self, what: str) -> None:
        """The memory ran out, by which the child has `ended` or was `not begun`. That is no
        failure."""
        self._say(f"{what}, because the memory ran out; it waits again", logging.WARNING)
        self._hold(memory.waits(WRITING, engines.NEED), memory.AFTER)

    def _found_no_room(self, what: str) -> None:
        """The same where a disk was full. What the child has written goes first, which makes room
        for the records: they lie on the same disk as a rule."""
        self._say(f"{what}, because the disk is full; it waits again", logging.WARNING)
        self._remove_work(self.file["client"], self.file["name"])
        self._hold(NO_ROOM, memory.AFTER)

    def end(self) -> None:
        """End the child that runs. Its segment waits again. The records say no more what keeps one
        waiting, because nobody looks at that from now on."""
        if self.child is not None:
            self._stop()
            self._say("ended with the server; it waits again"
                      if self.store.heard.is_wanted(self.file) else GIVEN_UP)
            self._clear()
        self._hold(None)

    # The two files of a whole transcript

    def _write_whole(self) -> None:
        """Write the two files of every meeting that has come to be whole (`Heard.whole`).

        Those that an earlier server wrote are left as they are. But where somebody has asked for
        the meeting to be heard anew, they can be of the words before that, if the server ended
        or could not write just then. So these are written again. A meeting whose transcript was
        made as a whole has no others than those that were made with it."""
        whole = self.store.heard.whole()
        if self._written is None:
            self._written = {key for key, anew_at in whole.items() if anew_at is None
                             and all(path.exists() for path in kept(self.archive.root, *key))}
        self._written &= whole.keys()
        for job, identifier in sorted(whole.keys() - self._written):
            with self.store.transaction():
                meeting = self.store.meeting(job, identifier)
                document = self.store.heard.transcript(meeting)
                told = meetings.told(self.store, meeting)
            if meeting["state"] != "ready":
                continue        # a file has arrived since
            self._written.add((job, identifier))
            if document is None:
                continue
            del document["said_until"]
            document["meeting"] |= {key: told[key] for key in ("start", "end", "began", "ended")}
            written, words = kept(self.archive.root, job, identifier)
            try:
                files.write_json(written, document)
                files.write_atomic(words, text(document, clock.of(self.store, job)))
            except OSError as error:
                # The words are in the records, and nobody who asks the server misses anything.
                log.warning("the transcript %s could not be written: %s", written, error)

    def forget(self, job: str, identifier: str) -> bool:
        """Remove the two files of a meeting that changed or is no longer one, with what a write
        of them that was cut off left beside them. Returns whether all of that is gone. Where the
        meeting is still whole, they are written anew."""
        if self._written is not None:
            self._written.discard((job, identifier))
        document, words = kept(self.archive.root, job, identifier)
        # `files.write_atomic` writes into such a file first and then gives it its name.
        beside = [path for whole in (document, words)
                  for path in whole.parent.glob(f"{whole.name}.*.tmp")]
        return all([_drop(path) for path in (document, words, *beside)])

    def sweep(self) -> None:
        """For a server that starts, before it answers anybody and before its passes begin: remove
        what an earlier one that ended in the middle left among the kept transcripts of each job.

        Nobody looks for either of the two later. One is what a write that was cut off left beside
        a transcript. The other is the transcript of a meeting that is gone or is made of other
        sound since: the pass for meetings writes that down first and has the transcript removed
        then (`meetings.Pass.judge`). Both can hold words that a person has had deleted.

        A transcript stays where its meeting is ready. It stays as well where it is of the sound
        that its meeting has now: somebody asked for it to be made again (`jobos server
        transcribe`), and until that is done, or where it fails, this is the one there is.

        What cannot be looked at or removed is said in the log, and the next start tries again.
        """
        for job in self.store.jobs():
            where = kept(self.archive.root, job["slug"], "")[0].parent
            try:
                names = sorted(os.listdir(where))
            except FileNotFoundError:
                continue        # no transcript of this job was made yet
            except OSError as error:
                log.warning("the transcripts in %s could not be looked at: %s", where, error)
                continue
            stay = {meeting["id"] for meeting in self.store.meetings(job["slug"], open=True)
                    if meeting["state"] == "ready" or self._is_of_its_sound(meeting)}
            for name in names:
                named = _FILE.fullmatch(name)
                if named and (named[2] or named[1] not in stay):
                    _drop(where / name)

    def _is_of_its_sound(self, meeting: dict) -> bool:
        """Whether the kept transcript of a meeting was made from the sound that the meeting has
        now. One that cannot be read does not say so."""
        try:
            document = read(self.archive.root, meeting["job"], meeting["id"])
        except OSError:
            return False
        return isinstance(document, dict) and document.get("input") == meeting["sound"]

    # The child

    def give_up(self, gone: Collection[tuple[str, str]]) -> bool:
        """Leave nothing here of sound segments that a deletion removed, each given as its client
        and its name: end the child that hears one of them, and remove the directories in which
        one was heard, which hold a copy of it. Returns whether all of that is gone. A child that
        hears another segment goes on.

        What the last child printed goes as well. It can have been the one of such a segment, and
        a recognizer that a package brings may print what it makes out. While the child of
        another segment runs, the file holds what that one prints, and stays."""
        if self.child is not None and (self.file["client"], self.file["name"]) in gone:
            self._stop()
            self._say(GIVEN_UP)
            self._clear()
        cleared = all([self._remove_work(client, name) for client, name in gone])
        if self.child is None:
            try:
                files.remove(self.output)
            except OSError as error:
                log.warning("%s stays for now: it could not be removed (%s)", self.output, error)
                cleared = False
        return cleared

    def _remove_work(self, client: str, name: str) -> bool:
        """Remove the directory in which a segment was heard. Returns whether it is gone."""
        work = self._work(client, name)
        shutil.rmtree(work, ignore_errors=True)
        if work.exists():
            log.warning("%s, in which a recording was heard, stays for now: it could not be "
                        "removed", work)
            return False
        return True

    def _start(self, file: dict, count: int) -> None:
        """Start a child on `file`, whose recognizer is given `count` threads."""
        self.file, self.started, self._worked = file, time.monotonic(), 0.0
        self._looked = self.started
        work = self._work(file["client"], file["name"])
        # With `-P` it takes no module out of the directory in which the server was started.
        command = [sys.executable, *(["-B"] if sys.dont_write_bytecode else []),
                   "-P", "-m", "jobos.server.transcribe", str(work / "task.json")]
        # The child finds this JobOS also where it was not installed but is run from a
        # directory.
        environment = dict(os.environ)
        environment["PYTHONPATH"] = os.pathsep.join(filter(None, [
            str(Path(jobos.__file__).resolve().parent.parent), environment.get("PYTHONPATH")]))
        environment["OMP_NUM_THREADS"] = str(count)
        more = ({"creationflags": NEW_GROUP | _LOWEST} if WINDOWS
                else {"start_new_session": True})
        try:
            self._remove_work(file["client"], file["name"])
            work.mkdir(parents=True)
            files.write_json(work / "task.json", {
                "path": str(self.archive.path(file["job"], file["client"], file["name"])),
                "sha256": file["sha256"], "settings": self.settings, "work": str(work)})
            self._output = open(self.output, "wb")
            with memory.shortage():
                self.child = subprocess.Popen(
                    command, stdin=subprocess.PIPE, stdout=self._output,
                    stderr=subprocess.STDOUT, env=environment, **more)
            self.room.began(CALLS, self.child.pid)
        except memory.Short:
            self._ran_out("not begun")
            self._clear()
        except OSError as error:
            if error.errno in files.NO_ROOM:
                self._found_no_room("not begun")
            else:
                self._failed(f"The transcription could not be started: {error}.")
            self._clear()
        else:
            self._say("begun")

    def _look_after(self) -> bool:
        """See to the child that runs. Returns whether it is gone."""
        file, child = self.file, self.child
        before, self._looked = self._looked, time.monotonic()
        self._worked += min(self._looked - before, LOOK_SECONDS)
        if not self.store.heard.is_wanted(file):
            self._stop()
            self._say(GIVEN_UP)
        elif child.poll() is None:
            if not self.during_calls and self.called():
                self._stop()
                self._say("ended, since a call has begun; it waits again")
                self._clear()
                return True
            if self._gives_way and self.store.heard.is_overtaken(file):
                self._stop()
                self.store.heard.give_way(file)
                self._say("gives way to a recording that has just arrived; it waits again")
                self._clear()
                return True
            limit = allowed(file["seconds"] or ring.PERIOD)
            if self._worked <= limit:
                return False
            self._stop()
            self._failed(f"The transcription took longer than {int(limit // 60)} minutes and "
                         "was ended.")
        else:
            self._finish(child.returncode)
        self._clear()
        return True

    def _finish(self, status: int) -> None:
        work = self._work(self.file["client"], self.file["name"])
        outcome = files.read_json(work / "outcome.json", default=None)
        outcome = outcome if isinstance(outcome, dict) else {}
        words = files.read_json(work / "words.json", default=None)
        if status == 0 and outcome.get("ok") and words is not None:
            for sentence in dict.fromkeys(words.get("warnings", ())):
                self._say(sentence, logging.WARNING)
            self._say(f"made in {int(time.monotonic() - self.started)} s"
                      if self.store.heard.write(self.file, words) else GIVEN_UP)
        elif not outcome and memory.was_ended(status):
            self._ran_out("ended")
        elif status == FULL:
            self._found_no_room("ended")
        else:
            self._failed(str(outcome.get("error") or (
                f"The transcription ended with status {status}; what it said is in "
                f"{self.output}.")))

    def _failed(self, reason: str) -> None:
        """Note that the segment could not be heard. The reason stands in the records alone, where
        a deletion removes it: it can repeat what the recognizer heard. The log names the command
        that shows it."""
        tries = self.store.heard.failed(self.file, reason)
        if not tries:
            self._say(GIVEN_UP)
        elif tries < hearing.TRIES:
            self._say("failed, and is tried once more", logging.WARNING)
        else:
            self._say(f"failed. `jobos server transcript {self.file['job']} "
                      f"{self.file['meeting']}` says why", logging.WARNING)

    def _say(self, what: str, level: int = logging.INFO) -> None:
        """A line of the server's log about the segment that is being heard."""
        log.log(level, "transcript of meeting %s of %s, %s: %s", self.file["meeting"],
                self.file["job"], self.file["name"], what)

    def _stop(self) -> None:
        """End the child with all it started."""
        child = self.child
        try:
            if WINDOWS:
                # Windows has nothing that ends a process group, so the tree under the
                # child is ended: the child and what descends from it.
                subprocess.run([programs.of_windows("taskkill"), "/PID", str(child.pid), "/T",
                                "/F"], stdin=subprocess.DEVNULL, capture_output=True,
                               timeout=END_SECONDS, **programs.quiet())
            else:
                # The child leads a session of its own, and what it started is in its group.
                os.killpg(child.pid, signal.SIGKILL)
        except (OSError, subprocess.SubprocessError):
            pass
        if child.poll() is None:
            child.kill()
        child.wait()

    def _clear(self) -> None:
        if self.child is not None:
            try:
                self.child.stdin.close()
            except OSError:
                pass
        if self._output is not None:
            self._output.close()
        self._remove_work(self.file["client"], self.file["name"])
        self.child = self.file = self._output = None
        self.room.gives_back(CALLS)
        self.store.heard.rest()


if __name__ == "__main__":
    sys.exit(_as_child())
