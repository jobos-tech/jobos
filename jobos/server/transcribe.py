"""Transcripts: what was said in a meeting, with the two sides kept apart.

A sound segment holds the far side (what the computer played: the other people) and the near
side (the microphone: the person) as two streams, so who spoke does not have to be guessed.
For one meeting:

1. `join` lays the meeting's segments on one clock and writes each side as a mono WAV file
   at 16 kHz, which is what recognizers take.
2. An engine (`jobos.server.engines`) says what it hears in each of the two files.
3. `audible` drops what was heard where there is no sound: a recognizer writes words over
   silence, and a meeting's sound begins and ends with some.
4. `turns` puts what is left of both sides in order: `them` for the far side, `me` for the
   near one.

The result is kept under the job in the server's data directory, as
`jobs/<job>/meetings/<meeting>.json` (the meeting, the engine, model and language used, the
`input` it was made from, and the turns) and `<meeting>.txt`, the same for a person to read,
with the times on the clock that the job had when the transcript was made.

A transcript belongs to the sound it was made from. `input` is the hash of the meeting's
segments as the records had them when the transcript was begun (`meetings.found`). What a
child made is kept only if the meeting still has that input when the child ends, and what
is kept is given out only for a meeting that still has it (`published`). So a segment that
arrives late or is delivered again never leaves the transcript of other sound under a
meeting.

Recognition is heavy, so it does not run in the server itself. `Maker` starts this module as
a child process for one meeting at a time, at the lowest priority, and ends it, with every
program it started, when it takes far too long or when the server ends.
"""

from __future__ import annotations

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

import jobos
from jobos import files, programs
from jobos.server import clock, engines, meetings
from jobos.server.archive import Archive, ffmpeg_input
from jobos.server.store import Store, StoreError

log = logging.getLogger("jobos.server")

RATE = 16000
"""Samples a second in the sound that is handed to a recognizer."""

GAP_SECONDS = 3.0
"""Segments are joined end to end unless the next one begins more than this much later than
the sound has reached: then it is laid where its name says, and what lies between is
silence. Files that follow each other differ from their names by a second or two, and
joining them by name would cut words at every join."""

SILENT_PEAK = 1
"""The largest sample, in steps of 16-bit sound, at or below which a stretch holds no sound.
Silence that was encoded and decoded again sits at one step at most. The quietest voice is
far above it."""

TIMEOUT_FLOOR = 1800
TIMEOUT_PER_SECOND = 6
"""How long one transcript may take: half an hour, in which the first one downloads its
model, and six seconds for every second of the meeting. A recognizer on a slow processor
runs both sides in about twice the meeting's length; many times that is not slowness."""

END_SECONDS = 5
"""How long the program that ends the child's tree on Windows may take."""

WATCH_SECONDS = 1.0
"""How long the child waits on Windows before it asks again whether the server still holds
the other end of its standard input."""

GIVEN_UP = "given up, because the meeting changed or is gone"
"""What the log says of a transcript that is no longer that of its meeting."""

SIDES = {"far": "them", "near": "me"}

WINDOWS = sys.platform == "win32"

NEW_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
"""On Windows the child is started as a process group of its own, apart from the server's."""

_BLOCK = 1 << 16
_LOWEST = (getattr(subprocess, "IDLE_PRIORITY_CLASS", 0x40)
           | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))


class Failure(Exception):
    """A transcript that cannot be made. Its text is one sentence for the person."""


def allowed(seconds: float) -> float:
    """How long the transcript of a meeting of `seconds` may take before it is given up."""
    return TIMEOUT_FLOOR + TIMEOUT_PER_SECOND * seconds


def kept(root: Path | str, job: str, identifier: str) -> tuple[Path, Path]:
    """Where a meeting's transcript is kept under the data directory `root`: the JSON file
    and the text file."""
    where = Path(root) / "jobs" / job / "meetings"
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


def lines(document: dict, by: clock.Clock) -> list[str]:
    """A transcript's turns, one line each: the time on the clock `by`, who spoke, and the
    words. A stretch whose sound could not be made into words has a line in its place."""
    said = [(turn["start"], 1, f"{by.written(turn['start'], '%H:%M:%S')}  {turn['side']:4}  "
                               f"{turn['text']}") for turn in document["turns"]]
    # The end of a recording is told by its last second, so it is given to the nearest minute.
    said += [(hole["start"], 0, f"{by.written(hole['start'], '%H:%M')} to "
                                f"{by.written(round(hole['end'] / 60) * 60, '%H:%M')}: this "
                                f"stretch could not be made into words: {hole['reason']}")
             for hole in document.get("missing") or ()]
    return [line for *_, line in sorted(said, key=lambda one: one[:2])]


def text(document: dict, by: clock.Clock) -> str:
    """A transcript as a text for a person to read, with its times on the clock `by`. The text is
    kept, and the time zone of the job can be changed later, so its head says whose clock it is."""
    meeting = document["meeting"]
    head = (f"Meeting {meeting['id']} of {meeting['job']}, "
            f"{by.span(meeting['start'], meeting['end'], '%H:%M')}")
    body = lines(document, by) + ([] if document["turns"] else [NOTHING])
    return "\n".join([head, *filter(None, [by.said()]), "", *body]) + "\n"


def published(store: Store, root: Path | str, meeting: dict, open: bool = False,
              lacks: str | None = None) -> dict | None:
    """The transcript of a meeting as the records have it now, None where there is none to
    give.

    It is put together from the words of the meeting's files (`hearing.Heard.transcript`, which
    says what `lacks` is). A meeting of which no file was heard by itself has the transcript that
    was made of it as a whole, where that is ready and of the sound that the meeting has now.

    An asker who says with `open` that it knows of meetings that may still be going on is given the
    words that are there, whatever is missing, with `said_until`. Everybody else is given those of
    a meeting that is over and of which no file waits."""
    if not open and (meeting["open"] or meeting["state"] != "ready"):
        return None
    document = store.heard.transcript(meeting, lacks)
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


def shown(store: Store, root: Path | str, job: str, identifier: str,
          settings: dict | None = None, open: bool = False) -> dict:
    """A meeting with the turns of its transcript, as the owner's address gives it. A
    meeting whose transcript is not ready has no turns, and `meeting` says where it stands.
    Without `open` one that may still be going on is answered for in the same way, whatever
    there is of it (`meetings.shown`). With `open` the turns are those that are there.

    `missing` has the stretches between them whose sound has no words, each with its `start`, its
    `end`, whether it `waits` to be made into words, and the `reason`."""
    lacks = engines.choose(settings or {})[1]
    store.job(job)
    with store.transaction():       # the meeting and its words as they are at one moment
        meeting = store.meeting(job, identifier)
        document = published(store, root, meeting, open, lacks) or {}
        given = meetings.given(store, meeting, lacks, open)
    return {"meeting": given,
            "engine": document.get("engine"), "model": document.get("model"),
            "language": document.get("language"), "made_at": document.get("made_at"),
            "turns": document.get("turns") or [], "missing": document.get("missing") or []}


# Joining the sound

def placed(reached: int | None, due: int) -> int:
    """The sample at which a segment's sound begins, given the sample the sound before it
    `reached` and the one at which the segment is `due` by its name.

    The first segment lies where it is due. A later one follows the sound before it without
    a seam, unless it is due more than `GAP_SECONDS` after that: then nothing was recorded
    in between, and it lies where it is due. Measuring against what the sound has reached,
    and not against the segment before alone, keeps small differences from adding up.
    """
    if reached is None or due - reached > GAP_SECONDS * RATE:
        return due
    return reached


def _streams(path: str, ffprobe: str) -> dict[str, int]:
    """The stream of each side in a sound segment, `{"far": index, "near": index}`. A side
    the file does not have is left out, and a file that cannot be read has none."""
    try:
        done = engines.run([ffprobe, "-v", "error", "-show_entries",
                            "stream=index,codec_type:stream_tags=title", "-of", "json",
                            *ffmpeg_input(path)])
        found = json.loads(done.stdout or "{}") if done.returncode == 0 else {}
    except FileNotFoundError:
        raise Failure(f"{ffprobe} was not found on the server; transcripts are made with "
                      "it.") from None
    except (OSError, ValueError):
        return {}
    streams: dict[str, int] = {}
    for index, side in meetings.sides(found.get("streams") or []).items():
        streams.setdefault(side, index)
    return streams


def _decode(path: str, streams: dict[str, int], work: Path, ffmpeg: str) -> dict[str, Path]:
    """The sides of one segment as raw 16-bit sound in `work`; empty where ffmpeg cannot
    read the file."""
    command = [ffmpeg, "-v", "error", "-nostdin", "-y", *ffmpeg_input(path)]
    raw = {side: work / f"{side}.raw" for side in streams}
    for side, index in streams.items():
        command += ["-map", f"0:{index}", "-ac", "1", "-ar", str(RATE), "-f", "s16le",
                    str(raw[side])]
    try:
        done = engines.run(command)
    except FileNotFoundError:
        raise Failure(f"{ffmpeg} was not found on the server; transcripts are made with "
                      "it.") from None
    except OSError:
        return {}
    return raw if done.returncode == 0 else {}


def _silence(out: wave.Wave_write, samples: int) -> None:
    while samples > 0:
        count = min(samples, _BLOCK)
        out.writeframesraw(bytes(2 * count))
        samples -= count


def join(segments: list[dict], start: int, work: Path | str, ffmpeg: str = "ffmpeg",
         ffprobe: str = "ffprobe") -> dict[str, Path]:
    """Write the two sides of a meeting's sound into `work`, `far.wav` and `near.wav`: mono,
    16 kHz, both on one clock that begins at `start`. Returns their paths.

    `segments` are the meeting's sound segments, `path` and `start` of each. Each is decoded
    by itself, so one that its writer could not close (it has no length in its header) is
    read to its last packet, and one that cannot be read at all leaves silence where it
    would lie and does not end the join. `placed` says where each one's sound begins. A side
    that a segment lacks, or has less of, is silent there, so the two files stay in step.

    No list of the segments is written for ffmpeg to follow. Each file is the one input of
    a run of its own and is read as Matroska and nothing else (`archive.ffmpeg_input`), so
    what a file holds cannot make ffmpeg open another one.
    """
    work = Path(work)
    paths = {side: work / f"{side}.wav" for side in SIDES}
    out = {}
    for side, path in paths.items():
        out[side] = wave.open(str(path), "wb")
        out[side].setnchannels(1)
        out[side].setsampwidth(2)
        out[side].setframerate(RATE)
    reached = None
    try:
        for segment in sorted(segments, key=lambda one: one["start"]):
            streams = _streams(segment["path"], ffprobe)
            raw = _decode(segment["path"], streams, work, ffmpeg) if streams else {}
            samples = max((path.stat().st_size // 2 for path in raw.values()), default=0)
            if samples:
                begins = placed(reached, round((segment["start"] - start) * RATE))
                for side, wav in out.items():
                    _silence(wav, begins - (reached or 0))
                    written = 0
                    if side in raw:
                        with open(raw[side], "rb") as source:
                            for block in iter(lambda: source.read(2 * _BLOCK), b""):
                                wav.writeframesraw(block[:len(block) // 2 * 2])
                                written += len(block) // 2
                    _silence(wav, samples - written)
                reached = begins + samples
            for path in raw.values():
                files.remove(path)
    finally:
        for wav in out.values():
            wav.close()
    if reached is None:
        raise Failure("None of the meeting's sound could be read.")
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
    """The turns of a meeting that began at `start`, in the order of their beginning.

    `heard` holds the pieces of each side with times from the start of the meeting's sound.
    A turn is `start` and `end` in seconds since 1970, `side` (`them` for the far side, `me`
    for the near one) and `text`. Where both sides begin in the same moment, the far side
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


def make(task: dict, engine=None) -> dict:
    """The transcript of one meeting, as it is kept.

    `task` names the `meeting`, its sound `segments`, the server's `settings` and a
    directory to `work` in. The engine is the one the settings choose, unless one is given.
    """
    settings = task.get("settings") or {}
    if engine is None:
        engine, missing = engines.choose(settings)
        if engine is None:
            raise Failure(missing)
    meeting = task["meeting"]
    sound = join(task["segments"], meeting["start"], task["work"], *tools(settings))
    language, words = engines.language(settings), engines.words(settings)
    heard = {}
    for side in SIDES:
        said = engines.pieces(engine.transcribe(sound[side], language, words),
                              f"The engine {engine.name}")
        heard[side] = audible(said, sound[side])
    return {"meeting": {key: meeting[key] for key in ("id", "job", "client", "start", "end")},
            "engine": engine.name, "model": engine.model, "language": language,
            "made_at": round(time.time(), 2), "input": meeting["sound"],
            "turns": turns(heard, meeting["start"])}


# The child process

def main(argv: list[str] | None = None) -> int:
    """Make the transcript that the task file `argv[0]` asks for, and leave it in the task's
    working directory with `outcome.json`, which says that it is there or, in one sentence,
    why it is not."""
    argv = sys.argv[1:] if argv is None else argv
    task = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    work = Path(task["work"])
    try:
        document = make(task)
        files.write_json(work / "transcript.json", document)
        # A server that was started from an older JobOS names no time zone in its task.
        by = clock.by_zone(document["meeting"]["job"], task.get("zone"))
        files.write_atomic(work / "transcript.txt", text(document, by))
        outcome = {"ok": True}
    except (Failure, engines.EngineError) as error:
        outcome = {"error": str(error)}
    except Exception as error:
        traceback.print_exc()
        outcome = {"error": f"The transcription failed: {type(error).__name__}: {error}."}
    files.write_json(work / "outcome.json", outcome)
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
    threading.Thread(target=_end_with_server, daemon=True).start()
    return main()


class Maker:
    """Makes the transcripts of the meetings that wait for one, the oldest first and one at
    a time, each in a child process of the server.

    `tend` is called every few seconds: it looks after the child that runs and starts the
    next. A child whose meeting changed in the meantime is ended and what it made is
    dropped: the meeting is gone, or it waits again and is made from the sound it has now.
    One that fails, or runs longer than `allowed`, leaves its meeting as failed with one
    sentence, and that meeting is not tried again until somebody asks for it.

    The server's log has a line when a transcript is begun, and one when it is made, has
    failed, or is given up with its child. The lines name the meeting and hold nothing of
    its transcript.

    The child is started so that everything it starts can be ended with it, the programs
    that read the sound and the recognizer with whatever that starts in turn: as a session
    of its own where there are sessions, and as a process group of its own on Windows.
    """

    def __init__(self, store: Store, archive: Archive, state: Path | str,
                 settings: dict | None = None):
        self.store = store
        self.archive = archive
        self.state = Path(state)
        self.settings = settings or {}
        self.child: subprocess.Popen | None = None
        self.meeting: dict | None = None
        self.started = 0.0
        self._output = None

    @property
    def output(self) -> Path:
        """Where the last child's own output is kept, for a failure that gave no reason."""
        return self.state / "transcribe.log"

    def _work(self, meeting: dict) -> Path:
        return self.state / "transcribe" / f"{meeting['job']}-{meeting['id']}"

    def begin(self) -> None:
        """For a server that starts: no child of an earlier server is left to finish what
        the records call running, and its working directories are of no use."""
        self.store.requeue_meetings()
        shutil.rmtree(self.state / "transcribe", ignore_errors=True)

    def tend(self) -> None:
        """Look after the child that runs. When none does, start one for the oldest meeting
        that waits, if there is an engine to make its transcript with."""
        if self.child is not None and not self._look_after():
            return
        due = self.store.due_meeting()
        if due is None or engines.choose(self.settings)[0] is None:
            return
        if self.store.mark_meeting(due["job"], due["id"], "running", was=due):
            self._start(due)

    def end(self) -> None:
        """End the child that runs. Its meeting waits again."""
        if self.child is not None:
            self._stop()
            self._note("waiting", "ended with the server; it waits again")
            self._clear()

    def forget(self, job: str, identifier: str) -> bool:
        """Remove the kept transcript of a meeting that changed or is no longer one, with what
        a write of it that was cut off left beside it. Returns whether all of that is gone."""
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

    def give_up(self, job: str, identifier: str) -> bool:
        """End the child that makes the transcript of this meeting, where one does, and remove
        the directory that it worked in. Returns whether the directory is gone.

        What the last child printed goes as well. It can have been the one of this meeting, and
        a recognizer that a package brings may print what it makes out. While the child of
        another meeting runs, the file holds what that one prints, and stays."""
        meeting = {"job": job, "id": identifier}
        if self.child is not None and meeting == {key: self.meeting[key] for key in meeting}:
            self._stop()
            self._say(GIVEN_UP)
            self._clear()
        gone = self._remove_work(meeting)
        if self.child is None:
            try:
                files.remove(self.output)
            except OSError as error:
                log.warning("%s stays for now: it could not be removed (%s)", self.output, error)
                gone = False
        return gone

    def _remove_work(self, meeting: dict) -> bool:
        """Remove the directory in which the transcript of a meeting was made. Returns whether
        it is gone."""
        work = self._work(meeting)
        shutil.rmtree(work, ignore_errors=True)
        if work.exists():
            log.warning("%s, in which a transcript was made, stays for now: it could not be "
                        "removed", work)
            return False
        return True

    def _start(self, meeting: dict) -> None:
        work = self._work(meeting)
        self._remove_work(meeting)
        work.mkdir(parents=True)
        segments = [{"path": str(self.archive.path(meeting["job"], meeting["client"],
                                                   row["name"])), "start": row["start"]}
                    for row in self.store.sound(meeting["client"], meeting["start"])
                    if row["start"] < meeting["end"]]
        # The child has no records, and writes the times of its text by the clock of the job.
        zone = self.store.job_settings.all(meeting["job"])["zone"]
        files.write_json(work / "task.json", {"meeting": meeting, "segments": segments,
                                              "settings": self.settings, "work": str(work),
                                              "zone": zone})
        command = [sys.executable, *(["-B"] if sys.dont_write_bytecode else []),
                   "-m", "jobos.server.transcribe", str(work / "task.json")]
        # The child finds this JobOS also where it was not installed but is run from a
        # directory.
        environment = dict(os.environ)
        environment["PYTHONPATH"] = os.pathsep.join(filter(None, [
            str(Path(jobos.__file__).resolve().parent.parent), environment.get("PYTHONPATH")]))
        more = ({"creationflags": NEW_GROUP | _LOWEST} if WINDOWS
                else {"start_new_session": True})
        self.meeting, self.started = meeting, time.monotonic()
        self._output = open(self.output, "wb")
        try:
            self.child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=self._output,
                                          stderr=subprocess.STDOUT, env=environment, **more)
        except OSError as error:
            self._failed(f"The transcription could not be started: {error}.")
            self._clear()
        else:
            self._say("begun")

    def _look_after(self) -> bool:
        """See to the child that runs. Returns whether it is gone."""
        meeting, child = self.meeting, self.child
        try:
            now = self.store.meeting(meeting["job"], meeting["id"])
        except StoreError:
            now = None
        if now is None or (now["state"], now["sound"]) != ("running", meeting["sound"]):
            # The meeting changed, is gone or is to be made again: what the child makes is
            # the transcript of something else.
            self._stop()
            self._say(GIVEN_UP)
        elif child.poll() is None:
            limit = allowed(meeting["end"] - meeting["start"])
            if time.monotonic() - self.started <= limit:
                return False
            self._stop()
            self._failed(f"The transcription took longer than {int(limit // 60)} minutes and "
                         "was ended.")
        else:
            self._finish(child.returncode)
        self._clear()
        return True

    def _finish(self, status: int) -> None:
        meeting, work = self.meeting, self._work(self.meeting)
        outcome = files.read_json(work / "outcome.json", default=None)
        outcome = outcome if isinstance(outcome, dict) else {}
        made = (work / "transcript.json", work / "transcript.txt")
        if status == 0 and outcome.get("ok") and all(path.is_file() for path in made):
            for source, target in zip(made, kept(self.archive.root, meeting["job"],
                                                 meeting["id"])):
                files.write_atomic(target, source.read_bytes())
            if not self._note("ready", f"made in {int(time.monotonic() - self.started)} s"):
                # The meeting is gone or has other sound since a moment ago: this is not
                # its transcript, and it stays due.
                self.forget(meeting["job"], meeting["id"])
        else:
            self._failed(str(outcome.get("error") or (
                f"The transcription ended with status {status}; what it said is in "
                f"{self.output}.")))

    def _failed(self, reason: str) -> None:
        """Note that the transcript failed. The reason stands with the meeting alone, where a
        deletion removes it: it can repeat what the recognizer heard. The log names the command
        that shows it."""
        self._note("failed", f"failed. `jobos server meetings {self.meeting['job']}` says why",
                   reason)

    def _note(self, state: str, became: str, reason: str | None = None) -> bool:
        """Note where the meeting stands, and say in the log what `became` of its transcript.
        Where it is no longer the meeting the child was started for, nothing is noted, and
        the log says that the transcript was given up. Returns whether it was noted."""
        meeting = self.meeting
        noted = self.store.mark_meeting(meeting["job"], meeting["id"], state, reason,
                                        was={"state": "running", "sound": meeting["sound"]})
        if noted:
            self._say(became, logging.WARNING if state == "failed" else logging.INFO)
        else:
            self._say(GIVEN_UP)
        return noted

    def _say(self, what: str, level: int = logging.INFO) -> None:
        """A line of the server's log about the transcript that is being made."""
        log.log(level, "transcript of meeting %s of %s: %s", self.meeting["id"],
                self.meeting["job"], what)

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
        self._remove_work(self.meeting)
        self.child = self.meeting = self._output = None


if __name__ == "__main__":
    sys.exit(_as_child())
