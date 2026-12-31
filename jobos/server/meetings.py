"""Meetings: the stretches of a job's recording in which a conversation was heard.

Nothing has to be started for a meeting. A computer is recorded all day, and conversations are
found in the sound it delivers, in three steps:

1. **Measure.** A sound segment holds two mono streams: `far`, what the computer played, and
   `near`, its microphone. Opus spends next to nothing on silence, so the bytes of a stream
   say whether there was sound in it. Each archived segment is measured once with `ffprobe`:
   the bytes of each side, and how long it is. The records keep the result. Sound that nobody
   can hear takes many bytes as well, so a far side that goes on taking them is decoded for its
   level (`HEARD_DB`).
2. **Judge.** A period of five minutes has sound when its far side holds more than `FACTOR`
   times what a silent stream of its length holds, and of `LEAST` seconds at the least, or of
   a whole period for as long as more of it is awaited (`sounding`). Only the far side is
   judged: a person who talks in the room with nothing playing fills the microphone's side and
   the file, and is not in a meeting. What silence holds is taken from the measurements
   themselves, because it depends on the encoder and the device, and from what Opus spends on
   silence until they can say it (`floor`). A computer also tells when there was a call
   (`jobos.server.calls`). The far side of a call of `CALL_SECONDS` or longer needs no more than
   `CALL_LOUD` loud seconds: a colleague who asks for something in two minutes leaves too few bytes.
3. **Join.** Periods with sound that follow each other are a run, and a run is a meeting,
   widened by a period at each end. It is one from its first period on, and is marked as open
   until the periods that end the run are over (`found`). One call holds a run together for longer
   than that. A person is told when its call began and ended, or its first and its last word
   (`lasted`), and nobody is told of a time of it that was not recorded (`told`).

`Pass` does this in the running server, when a sound file arrives and about once a minute,
and brings the meetings in the records in line with what it finds. Between its rounds it has
the transcripts made (`jobos.server.transcribe`). The numbers below were measured on real
working days against sound that was decoded and listened to. They are kept as they were
measured.

Two limits follow from reading sizes. A call taken somewhere else than on the recorded
computer plays nothing there, so it has no far side and is not found. And any sound the
computer plays counts: a video that is watched for a few minutes looks like a conversation.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Collection, Iterable

from jobos import programs, ring
from jobos.client.recorder import listening
from jobos.server import engines, timeline
from jobos.server.archive import Archive, ffmpeg_input
from jobos.server.front import without
from jobos.server.store import Store

log = logging.getLogger("jobos.server")

PERIOD = ring.PERIOD

FACTOR = 6.0
"""A period has sound when its far side holds more than this many times the floor. Periods
that were decoded and found to hold a conversation lay at 8.8 times the floor and above,
and periods without one at 4.6 times and below: a stream that is not digital silence costs
some bytes whether or not anybody speaks. Between 6 and 8 the meetings found did not
change."""

BUCKET = 5000
"""Sizes are sorted into buckets of this many bytes before the commonest is taken. Silent
periods lie within a few hundred bytes of each other. A stream that holds less than one
bucket for a period is empty, and an empty stream is not a measurement of silence."""

SILENCE = 45_000
"""What the far side of a period holds in which nothing was played: Opus spends 3 bytes on a packet
of digital silence, and a second has 50. Recorders on Debian, macOS and Windows left 44,991 to
45,176."""

HEARD_DB = -80
"""A second below this level is silent, however many bytes it takes: nobody hears it. A program that
has its sound open and plays nothing leaves such a stream, as a web page can when its call is over.
One on Windows lay at -99 dB and took 1,430 bytes a second. The bytes do not tell it from a voice:
noise at -99 dB takes more than half of what noise at -20 dB takes. The number is chosen."""

OPEN_SECONDS = 10
"""How many such seconds have to follow each other. After a sound the encoder needs a second to come
to rest, and that is no open stream."""

COMMON = 24
"""A size of more than twice `SILENCE` is taken for that of silence once so many files have it,
which is two hours of them. Those of a call or of music differ by tens of thousands of bytes."""

WHOLE_SHARE = 0.9
"""A segment counts toward the floor only if it is at least this share of a period long. A
writer that is restarted again and again leaves more short files than whole ones, and their
sizes say nothing about silence."""

GAP_PERIODS = 1
"""How many periods without sound a run may hold in a row. A conversation has pauses, and
a period that straddles one can fall under the factor; two such periods end the run."""

LEAST = 180
"""A period of which fewer seconds than this were recorded is held against what silence of this many
holds. A short sound costs more than itself: in the silence after it Opus goes on with some 2,100
bytes a second, instead of 150, until the recorder takes a new encoder 45 seconds later. Of some
fifty chimes and other sounds of up to four seconds each left up to 131,743 bytes more than silence.
Held against two minutes one of them would be a meeting, where the recorder was paused for the rest
of the period. Forty-five seconds of a call leave some 173,000 bytes. That is enough here, however
little was recorded beside them. So can two short sounds be that lie 25 seconds apart."""

CALL_SECONDS = 60
"""How long a call is at the least of which less is asked than of other sound. One that nobody
answers is as long as its ring, and half a minute of ringing has as many loud seconds as a talk.
That a computer tells of a call does not say that the others were heard: a program held the
microphone for ten seconds and had its sound open meanwhile, which can have been silent."""

CALL_LOUD = 10
"""How many loud seconds make the sound of a call, as `measure` counts them. Bytes cannot say it:
the silence after a chime costs so many that two of them 45 seconds apart leave more than a call of
a minute. Of the chimes and other short sounds that were measured the longest, an alarm, had 7, and
three sentences, which are ten seconds of talk, had 15."""

CALL_GAP_PERIODS = 3
"""How many periods without sound a run may hold in a row while one call goes on. That is a pause
of a quarter of an hour. There is an end to it because some programs hold the microphone all day,
and two talks of such a day are two meetings."""

CALL_PAUSE = 120
"""Two calls of a meeting with fewer seconds than this between them are one for whoever writes of
each: a person takes another headset, or is cut off and comes back."""

PAD_PERIODS = 1
"""A meeting is its run and this many periods before and after it: people greet each other
before a period reaches the factor."""

DELIVERY = 120
"""A period whose sound does not reach its end is over this many seconds after that end, by the
server's clock. A recorder that runs has delivered the file of a period within seconds of its end,
so what has not come by then is of one that was stopped or cannot reach the server."""

LONG = 90 * 60
"""A meeting longer than this is marked as long: it may be two that followed each other.
Sizes cannot tell where the first ended, so it is kept whole. Where one meeting and where
two that touched were known, the deepest dip between neighboring periods was as deep in the
one as between the two."""

LONGEST = 24 * 3600
"""No meeting lasts for more seconds than this."""

WINDOW = 7 * 24 * 3600
"""How far back a pass judges again when a client has something new, and how much earlier
than that it reads to find the floor. What is older than this is judged again only when a
segment for that time arrives."""

MEASURE_SECONDS = 20.0
"""How long one pass may spend on segments that were not measured before. An archive that
was never measured is caught up over several passes, newest segments first."""

MEASURE_AT_ONCE = 500
"""How many unmeasured segments one pass asks the records for."""

PROBE_SECONDS = 60
"""How long `ffprobe` may take for one segment. A sound segment takes a fraction of a
second."""

AGAIN_SECONDS = 3600.0
"""When a segment is tried again for which `ffprobe` was not ready in time."""

EVERY = 60.0
"""Seconds from one pass to the next, where no sound file arrives in between."""

TICK = 2.0
"""Seconds from one look at the sound file that is being made into words to the next."""


class MeetingsError(Exception):
    """Something the pass cannot do now. `code` is a stable word for the caller."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def probe_for(settings: dict | None) -> str:
    """The `ffprobe` that sound is measured with: the one that belongs to the ffmpeg which
    the server's `settings` name."""
    return programs.ffprobe_for(str((settings or {}).get("ffmpeg") or "ffmpeg"))


def _no_ffprobe(ffprobe: str) -> MeetingsError:
    return MeetingsError("no_ffprobe", f"{ffprobe} was not found on the server; meetings are "
                                       "found with it")


def sides(streams: list[dict]) -> dict[int, str]:
    """Which side each sound stream of a segment is, `far` or `near`, by the stream's index,
    from what ffprobe says of the streams. The sides are told apart by the titles a recorder
    gives the streams, not by their order, and a sound stream that is not titled `near`
    counts as the far side."""
    found = {}
    for stream in streams:
        if stream.get("codec_type") == "audio":
            title = str((stream.get("tags") or {}).get("title") or "").lower()
            found[stream.get("index")] = "near" if title == "near" else "far"
    return found


_LEVEL = re.compile(
    rb"pts_time:(\d+)\S*\s+lavfi\.astats\.Overall\.RMS_level=(-?\d+(?:\.\d+)?|-inf)\s")


def _levels(path: Path | str, stream: int, ffmpeg: str) -> dict[int, float]:
    """The level in dB of each second of one stream of a sound segment, by its number. One of which
    ffmpeg says nothing is missing."""
    command = [ffmpeg, "-v", "error", "-nostdin", *ffmpeg_input(path), "-map", f"0:{stream}",
               "-af", "asetnsamples=n=48000:p=0,"
               "astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=RMS_level,"
               "ametadata=mode=print:file=-", "-f", "null", "-"]
    try:
        done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=PROBE_SECONDS, **programs.quiet())
    except (OSError, subprocess.SubprocessError):
        return {}
    return {int(second): float(level) for second, level in _LEVEL.findall(done.stdout)}


def _in_a_row(seconds: Iterable[int]) -> set[int]:
    """Those of these seconds that stand in a row of `OPEN_SECONDS` or more."""
    rows: list[list[int]] = []
    for second in sorted(seconds):
        if not rows or second != rows[-1][-1] + 1:
            rows.append([])
        rows[-1].append(second)
    return {second for row in rows if len(row) >= OPEN_SECONDS for second in row}


def measure(path: Path | str, ffprobe: str = "ffprobe") -> dict | None:
    """`{"far": bytes, "near": bytes, "seconds": length, "loud": seconds}` of one sound segment, or
    None for a file that cannot be measured: one that is damaged, missing or without sound.

    `loud` is in how many seconds the far side had sound, by the rule of the recorder
    (`listening.LOUD_BYTES`): in the silence after a sound the packets take many bytes too, and all
    of a second have one size. Seconds in a row that nobody could hear (`HEARD_DB`) are none of
    them, and `far` has for each what silence takes. One whose level the ffmpeg beside `ffprobe`
    does not say counts by its bytes.

    The length is what the packets cover, from the first one's start to the last one's end.
    A writer that was ended before it could close its file leaves no length in the header,
    and its packets are all there.

    Raises `subprocess.TimeoutExpired` where `ffprobe` was not ready in time, twice. That says
    nothing of the file: on Windows the time goes on while the computer sleeps, and on a computer
    whose processors are all at work it can be too short.
    """
    command = [ffprobe, "-v", "error", "-show_entries",
               "stream=index,codec_type:stream_tags=title"
               ":packet=stream_index,size,pts_time,duration_time", "-of", "json",
               *ffmpeg_input(path)]
    for again in (True, False):
        try:
            # A complaint names the path of the file, in an encoding that need not be the one that
            # Python takes here by itself. Nothing reads it.
            done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  timeout=PROBE_SECONDS, **programs.quiet())
            break
        except subprocess.TimeoutExpired:
            if not again:
                raise
        except FileNotFoundError:
            raise _no_ffprobe(ffprobe) from None
        except (OSError, subprocess.SubprocessError):
            return None
    if done.returncode != 0:
        return None
    try:
        data = json.loads(done.stdout or "{}")
    except ValueError:
        return None
    streams = sides(data.get("streams") or [])
    sizes = {"far": 0, "near": 0}
    far: dict[int, list[int]] = {}
    first = last = None
    for packet in data.get("packets") or []:
        side = streams.get(packet.get("stream_index"))
        try:
            size, begins = int(packet["size"]), float(packet["pts_time"])
            ends = begins + float(packet.get("duration_time") or 0)
        except (KeyError, TypeError, ValueError):
            continue
        if side == "far":
            far.setdefault(int(begins), []).append(size)
        if side:
            sizes[side] += size
            first = begins if first is None else min(first, begins)
            last = ends if last is None else max(last, ends)
    if first is None or last <= first:
        return None
    loud = {second for second, took in far.items()
            if sum(took) > listening.LOUD_BYTES and min(took) < max(took)}
    if _in_a_row(loud):
        stream = next(index for index, side in streams.items() if side == "far")
        levels = _levels(path, stream, programs.ffmpeg_for(ffprobe))
        silent = _in_a_row(second for second in loud if levels.get(second, 0) < HEARD_DB)
        loud -= silent
        sizes["far"] += sum(SILENCE // PERIOD - sum(far[second]) for second in silent)
    return {**sizes, "seconds": round(last - first, 3), "loud": len(loud)}


def _measured(rows: list[dict]) -> list[dict]:
    return [row for row in rows if row["far"] is not None and row["seconds"]]


def floor(rows: list[dict]) -> float:
    """The bytes the far side of a silent period holds, found from measurements.

    It is the commonest size, not the smallest: silence is what a working day holds most
    of, and the small sizes are those of files that were cut short. Sizes are compared as
    what the stream would hold over a whole period. Of two sizes that are equally common
    the smaller is taken, silence being the floor.

    A computer that was set up an hour ago can have recorded nothing but a call, whose size is
    then the commonest one. So a size that digital silence does not explain has to be that of
    `COMMON` files. Until then, and without a whole file, silence holds `SILENCE`.
    """
    buckets: dict[int, list[float]] = {}
    for row in _measured(rows):
        if row["seconds"] < WHOLE_SHARE * PERIOD:
            continue
        size = row["far"] * PERIOD / row["seconds"]
        if size >= BUCKET:
            buckets.setdefault(int(size // BUCKET), []).append(size)
    if not buckets:
        return SILENCE
    commonest = buckets[max(sorted(buckets), key=lambda bucket: len(buckets[bucket]))]
    level = sum(commonest) / len(commonest)
    return level if level <= 2 * SILENCE or len(commonest) >= COMMON else SILENCE


def _reaches(rows: list[dict]) -> dict[int, float]:
    """How far the sound of each period reaches: to the end of the segment that goes furthest,
    which is as long after the second in its name as it was measured to be. A period of which no
    segment could be measured is left out, because nothing says it there."""
    found: dict[int, float] = {}
    for row in _measured(rows):
        period = row["start"] // PERIOD
        found[period] = max(found.get(period, 0.0), row["start"] + row["seconds"])
    return found


def _is_over(period: int, reaches: dict[int, float], now: float) -> bool:
    """Whether no more sound of a period is awaited at the moment `now`: its sound reaches its
    end, but for the seconds that the next file may take to open, or its end is `DELIVERY`
    seconds past."""
    end = (period + 1) * PERIOD
    return reaches.get(period, 0.0) >= end - ring.LATE_SECONDS or now - end >= DELIVERY


def _calling(rows: list[dict], calls: Collection[tuple[int, int]]) -> set[int]:
    """The periods that have sound because a call went on in them. Two that follow each other count
    together, because a call of two minutes can lie across the end of a period. More do not: what is
    heard now and then of a program that holds the microphone all day is no talk."""
    loud: dict[int, int] = {}
    for row in rows:
        period = row["start"] // PERIOD
        loud[period] = loud.get(period, 0) + (row.get("loud") or 0)
    found = set()
    for since, until in calls:
        if until - since < CALL_SECONDS:
            continue
        its = range(since // PERIOD, (until - 1) // PERIOD + 1)
        had = [loud.get(period, 0) for period in its]
        found |= {period for period, one, *beside in zip(its, had, [0, *had], [*had[1:], 0])
                  if one and one + max(beside) >= CALL_LOUD}
    return found


def sounding(rows: list[dict], now: float,
             calls: Collection[tuple[int, int]] = ()) -> list[int]:
    """The periods that have sound, as their numbers (the start divided by the period), in
    order, judged at the moment `now`. The segments of one period are judged together.

    A period that is over is held against what silence of the length of its segments holds: of
    `LEAST` seconds at the least, and of one whole period at the most, because segments that follow
    each other overlap and their lengths can come to more. A period of which more is awaited is
    held against a whole one. Some talk in a file that was closed early is no sound of the period
    then, which the quiet rest of it would take away again. And a period that has sound while it
    goes on keeps it for as long as silence is found to hold the same: its bytes grow, and what they
    are held against does not.

    `calls` are the times in which the computer had a call, each from when to when (`_calling`)."""
    level, reaches = floor(rows), _reaches(rows)
    heard: dict[int, list[float]] = {}
    for row in _measured(rows):
        # Never rounded: a segment that was opened three seconds late belongs to the period
        # it is named for.
        total = heard.setdefault(row["start"] // PERIOD, [0, 0.0])
        total[0] += row["far"]
        total[1] += row["seconds"]

    def length(period: int, seconds: float) -> float:
        return min(max(seconds, LEAST), PERIOD) if _is_over(period, reaches, now) else PERIOD

    return sorted(_calling(rows, calls) | {
        period for period, (far, seconds) in heard.items()
        if far * PERIOD > level * FACTOR * length(period, seconds)})


def heard(store: Store, job: str, start: int, end: int) -> dict[str, list[list]]:
    """For each pairing what its sound files of `[start, end)` hold, as spans `[from, to, word]` in
    the order of time: `speech`, `quiet`, or `unheard` for a file that was not measured. A pairing
    without such a file is left out.

    Each pairing is judged by its own measurements, those of the range and of `WINDOW` to both sides
    of it, and at this moment by the clock of the records. So a file has the word that the pass has
    for its period then, and the word can change while more of the period is awaited (`sounding`). A
    span goes from the start of a file to the end of its recording, or of its period where
    nobody said when the recording ended, but not past the start of the next file and not out of the
    stretch in which it was recorded. Neighbors with one word are one span.
    """
    # No file that began before that has a moment of the range.
    first = start - PERIOD - ring.LATE_SECONDS
    files: dict[str, list[dict]] = {}
    for segment in store.segments(job, first, end, ring.AUDIO):
        files.setdefault(segment["client"], []).append(segment)
    stretches = timeline.stretches(store, job, first, end)
    spans = {}
    for client, own in files.items():
        rows = store.sound(client, start - WINDOW, end + WINDOW)
        loud = set(sounding(rows, store.clock(), store.calls.of(client, start - WINDOW)))
        # What was measured of other bytes, before the computer sent the file again, is not its own.
        measured = {(row["name"], row["sha256"]) for row in _measured(rows)}
        found: list[list] = []
        for segment, following in zip(own, [*(one["start"] for one in own[1:]), end]):
            begins, ended = segment["start"], segment["ended"]
            # The stretch of the file is the last one that had begun by then. There is none where
            # the file was deleted after the first question to the records.
            recorded = max((stretch["end"] for stretch in stretches
                            if stretch["client"] == client and stretch["start"] <= begins),
                           default=begins)
            last = min(ring.period_end(begins) if ended is None else ended, recorded, following)
            begins = max(begins, start)
            if last <= begins:
                continue
            if (segment["name"], segment["sha256"]) not in measured:
                word = "unheard"
            else:
                word = "speech" if segment["start"] // PERIOD in loud else "quiet"
            if found and found[-1][2] == word and begins - found[-1][1] <= ring.LATE_SECONDS:
                found[-1][1] = last
            else:
                found.append([begins, last, word])
        if found:
            spans[client] = found
    return spans


def _goes_on_to(last: int, calls: Collection[tuple[int, int]]) -> int:
    """The last period whose sound still belongs to a run that has sound in the period `last` and
    none since: the one behind a pause, or one behind a longer pause in the same call."""
    call = max(((until - 1) // PERIOD for since, until in calls if since // PERIOD <= last),
               default=last)
    return max(last + GAP_PERIODS + 1, min(call, last + CALL_GAP_PERIODS + 1))


def runs(periods: list[int], calls: Collection[tuple[int, int]] = ()) -> list[tuple[int, int]]:
    """Periods with sound, joined into runs: `(first, last)` of each, in order. A period
    without sound, or one that was not recorded, is a pause within a run; more than
    `GAP_PERIODS` of them in a row end it, or in one of these `calls` more than
    `CALL_GAP_PERIODS`. A run begins and ends with sound."""
    joined: list[tuple[int, int]] = []
    for period in periods:
        if joined and period <= _goes_on_to(joined[-1][1], calls):
            joined[-1] = (joined[-1][0], period)
        else:
            joined.append((period, period))
    return joined


def found(rows: list[dict], now: float,
          calls: Collection[tuple[int, int]] = ()) -> tuple[list[dict], int | None]:
    """The meetings in one client's measurements at the moment `now`, oldest first, and from
    where on they are to be looked for again: where the first period begins of which more is
    awaited, or the first meeting that is open, whichever is earlier. None where there is neither.
    What is found from there on can change by the clock alone, without another segment. `calls` are
    those of the client, as for `sounding`.

    A meeting is `start`, `end` and `sound`: one SHA-256 over the names of the segments in
    between and the SHA-256 of each. It says what a transcript of the meeting is made from.
    When a segment arrives late or is delivered again with other bytes, it differs, and that
    segment has to be heard before the meeting has a transcript again.

    `open` says that the meeting may still be going on. A run is over when the periods after its
    last one that end it are over themselves, as `sounding` judges a period, and have no sound.
    Its last period alone does not tell: people pause, and the next file can have sound again.
    """
    pad, reaches = PAD_PERIODS * PERIOD, _reaches(rows)
    again = [period * PERIOD for period in {row["start"] // PERIOD for row in rows}
             if not _is_over(period, reaches, now)]
    meetings = []
    for first, last in runs(sounding(rows, now, calls), calls):
        start, end = first * PERIOD - pad, (last + 1) * PERIOD + pad
        closing = range(last + 1, _goes_on_to(last, calls) + 1)
        going = not all(_is_over(period, reaches, now) for period in closing)
        if going:
            again.append(start)
        digest = hashlib.sha256()
        for row in rows:
            if start <= row["start"] < end:
                digest.update(_line(row))
        meetings.append({"start": start, "end": end, "sound": digest.hexdigest(), "open": going})
    return meetings, min(again, default=None)


def _line(row: dict) -> bytes:
    """What the digest of a meeting's sound takes from one of its segments."""
    return f"{row['name']} {row['sha256']}\n".encode()


def made_of(sound: str, rows: list[dict]) -> list[dict] | None:
    """The segments of which `sound` is the digest, as `found` gave it for a meeting at some
    time. `rows` are the measurements of its client from the start of that meeting on, oldest
    first. None where another segment came between them since, or one of them was replaced or
    is gone: nothing says then where that meeting ended."""
    digest = hashlib.sha256()
    for count, row in enumerate(rows, 1):
        digest.update(_line(row))
        if digest.hexdigest() == sound:
            return rows[:count]
    return None


def at_most(rows: list[dict], at: int, before: float) -> tuple[int, int]:
    """From when to when a meeting can have gone in which the moment `at` was, by any judgment of
    what silence holds. `rows` are the measurements of its client for `LONGEST` to both sides.

    More periods without sound in a row than a call may have end every meeting (`runs`). One counts
    for that when no more was heard in it than `SILENCE` explains, or silence by these rows where
    that holds less, and when all of it was measured `before` then. Another recording can have been
    there otherwise, and so it can where there is none now. If no meeting can have been at that
    moment by the recordings that are left, nothing is known of it but how long one lasts."""
    level = min(SILENCE, floor(rows))
    held: dict[int, list[float]] = {}
    for row in rows:
        known = row["far"] is not None and not row["loud"] and row["measured_at"] < before
        total = held.setdefault(row["start"] // PERIOD, [0, 0.0])
        total[0] += row["far"] if known else math.inf
        total[1] += row["seconds"] or 0
    silent = {period for period, (far, seconds) in held.items()
              if far * PERIOD <= level * FACTOR * min(seconds, PERIOD)}
    around = at - LONGEST, at + LONGEST
    for first, last in runs([period for period in range(around[0] // PERIOD, around[1] // PERIOD)
                             if period not in silent], [around]):
        since, until = (first - PAD_PERIODS) * PERIOD, (last + 1 + PAD_PERIODS) * PERIOD
        if since <= at < until:
            return since, until
    return around


def so_far(store: Store, meeting: dict) -> dict:
    """A meeting of the records as far as it goes now. One that may still be going on ends where
    the sound of it that is there ends, in whole seconds. The records hold an end for it that can
    lie ahead, because it says which segments belong to the meeting, also those to come."""
    if not meeting["open"]:
        return meeting
    sound = store.sound(meeting["client"], meeting["start"], meeting["end"])
    reaches = max(_reaches(sound).values(), default=meeting["start"])
    return {**meeting, "end": min(meeting["end"], int(reaches))}


def told(store: Store, meeting: dict) -> dict:
    """A meeting of the records with the time that anybody is told of it. `began` and `ended` are
    when it was, as far as that is known (`lasted`). Whoever names the time of a meeting to a person
    or to an agent takes these. `start` and `end` go around them: they are the time of its
    recordings, and stand for what nobody knows better.

    The records know a meeting by the start and the end that `found` has for it, a period wider at
    each side than what was heard. Its identifier and its files follow from these, so they stay as
    they are. But the computer need not have recorded in those periods: it can have been set up a
    minute before the call. So the time of its recordings begins with the unbroken one that has the
    first of the sound, and ends with the one that has the last of it, where that lies within the
    other time. A gap in the middle of the meeting is a part of it.

    What lies beyond a gap is told of all the same where somebody spoke in it. It is one of the
    files of the meeting, and no word of a transcript is outside of the time of its meeting.

    One that may still be going on ends where the sound of it that is there ends (`so_far`). The
    end of any other is that of the records where its recording ends no more than `LATE_SECONDS`
    before: the next file can open as much later, and leaves no gap (`timeline.stretches`)."""
    pad = PAD_PERIODS * PERIOD
    begins, ends = meeting["start"], meeting["end"]
    files = store.heard.spoken(meeting, begins + pad, ends - pad)
    # A file is of the last stretch that had begun by then. A meeting without one has none here.
    for stretch in timeline.stretches(store, meeting["job"], begins - PERIOD - ring.LATE_SECONDS,
                                      ends) if files else ():
        if stretch["client"] == meeting["client"] and stretch["start"] <= files[-1]:
            ends = stretch["end"]
            if stretch["start"] <= files[0]:
                begins = stretch["start"]
    if meeting["open"] or meeting["end"] - ends <= ring.LATE_SECONDS:
        ends = meeting["end"]
    known = {**so_far(store, {**meeting, "end": ends}), "start": max(meeting["start"], begins)}
    first, last = lasted(store, meeting, known["start"], known["end"])
    return {**known, "began": known["start"] if first is None else first,
            "ended": known["end"] if last is None else last}


def lasted(store: Store, meeting: dict, start: int, end: int) -> tuple[int | None, int | None]:
    """When a meeting of the records began and when it ended, in whole seconds. What was recorded of
    it goes from `start` to `end`. Either is None where nobody knows it.

    A computer knows its calls to the second. So a meeting goes from the beginning of its first call
    to the end of its last, whatever was said in the room or played beside them (`_calls`).

    Without such calls the first word and the last one say it. So they do at the end at which a call
    went on beyond the recordings of the meeting, because some programs hold the microphone all day.
    Which word is the last one is not known while the meeting may still be going on."""
    from jobos.server import transcribe     # which imports this module

    calls = _calls(store, meeting)
    since, over = (calls[0][0], calls[-1][1]) if calls else (-math.inf, math.inf)
    word, silent = transcribe.talk(store, store.path.parent, meeting)
    begins = since if since >= start else None if word is None else math.floor(word)
    ends = over if over <= end else None if silent is None or meeting["open"] else \
        min(math.ceil(silent), end)
    # What the one end is told by can be of another part of the meeting than what the other is.
    if (start if begins is None else begins) >= (end if ends is None else ends):
        return None, None
    return begins, ends


def _calls(store: Store, meeting: dict,
           gone: Collection[tuple[int, int]] = ()) -> list[tuple[int, int]]:
    """From when to when each call went on by which the time of a meeting of the records is told, in
    their order and without the times that are `gone`, and none where its words tell it.

    They are those in the periods that had sound. One shorter than `CALL_SECONDS` counts as little
    as it does for the search. And together they have to reach over half of these periods or more:
    who listens to a talk in a browser holds no microphone, so that is no call, and an hour of it
    would be told as the three minutes of a call in the middle."""
    pad = PAD_PERIODS * PERIOD
    first, last = meeting["start"] + pad, meeting["end"] - pad
    calls = [call for call in store.calls.of(meeting["client"], first, gone)
             if call[0] < last and call[1] - call[0] >= CALL_SECONDS]
    if calls:
        reach = (min(calls[-1][1], last) - 1) // PERIOD - max(calls[0][0], first) // PERIOD + 1
        if 2 * reach * PERIOD >= last - first:
            return calls
    return []


def hung_up(store: Store, meeting: dict) -> int | None:
    """When the last call of a meeting ended whose mark says that it may still be going on, in
    seconds since 1970. A computer tells the end of a call within seconds. The mark stays for ten
    minutes and more, because another call can follow that becomes a part of the meeting.

    None for a meeting that is over, while the computer is in a call or nobody knows whether it is,
    and where no call says when the meeting was."""
    # However old its report is: that a call ended stays true.
    if not meeting["open"] or timeline.last_call(store.client(meeting["client"]).status,
                                                 None) is None:
        return None
    calls = _calls(store, meeting)
    return calls[-1][1] if calls else None


def several(store: Store, meeting: dict, began: int, ended: int,
            gone: Collection[tuple[int, int]] = ()) -> list[dict]:
    """The calls of a meeting of the records that is two or more of them, for whoever writes of each
    by itself: when each `began` and `ended`, in whole seconds, and `until`, the minute by which its
    end is told. None for any other. Calls that follow each other closely are one meeting
    (`GAP_PERIODS`), and those in it can have been with other people and about something else.

    They are those by which its time is told (`_calls`), which goes from `began` to `ended`: what a
    call has beyond that is not told, and what is left of it has to last `CALL_SECONDS` as well. Two
    with less than `CALL_PAUSE` between them are one. So are the two ends of a call out of whose
    middle something was deleted, because the time that a deletion took is no pause. A deletion
    asks with the times that are `gone` once it is done."""
    from jobos.server import deletion       # which imports this module

    gone = [*deletion.taken(store, meeting["client"]), *gone]
    calls: list[list[int]] = []
    for since, over in _calls(store, meeting, gone):
        since, over = max(since, began), min(over, ended)
        if over - since < CALL_SECONDS:
            continue
        if calls and sum(last - first for first, last in without(calls[-1][1], since, gone)) \
                < CALL_PAUSE:
            calls[-1][1] = over
        else:
            calls.append([since, over])
    return [{"began": since, "ended": over, "until": until(since, over)}
            for since, over in calls] if len(calls) > 1 else []


def nearest(moment: float) -> int:
    """The nearest minute, by which every end is told that is told in minutes: that of a meeting,
    of a call and of a recording. A recording can end with the last second of its period."""
    return int(moment + 30) // 60 * 60


def until(began: int, ended: int) -> int:
    """The minute by which the end of a meeting or of a call is told: the nearest one, and at the
    least the one after that in which it `began`."""
    return max(began // 60 * 60 + 60, nearest(ended))


def minutes(began: int, ended: int) -> int:
    """How many minutes a meeting or a call is told to have lasted: the nearest number, and one at
    the least."""
    return max(1, (ended - began + 30) // 60)


def began(store: Store, client: str, start: int) -> int:
    """When the meeting of a pairing began, as it is told (`told`), that the records know by its
    `start`."""
    row = store._one("SELECT * FROM meetings WHERE client = ? AND start = ?", (client, start))
    return start if row is None else told(store, dict(row))["began"]


def given(store: Store, meeting: dict, missing: str | None = None, open: bool = False) -> dict:
    """A meeting of the records as `shown` gives it, with the time that is told of it (`told`) and
    its `wording`, which stands for the words that its transcript has, or with `open` for those that
    are there so far (`transcribe.wording`).

    With `open`, `call_ended` is there and true for one whose mark still says that it may be going
    on, although its computer has told the end of its last call (`hung_up`) and every word up to
    that end is there. Whoever writes about it then has all of the call."""
    from jobos.server import transcribe     # which imports this module

    ended = hung_up(store, meeting) if open else None
    over = ended is not None and store.heard.has_all(meeting, ended)
    # The records lie in the server's data directory (`run.store_path`).
    return {**shown(told(store, meeting), missing, open,
                    store.heard.said_until(meeting) if open else None, store.heard.held()),
            "wording": transcribe.wording(store, store.path.parent, meeting, open),
            **({"call_ended": True} if over else {})}


def shown(meeting: dict, missing: str | None = None, open: bool = False,
          said_until: int | None = None, held: str | None = None) -> dict:
    """A meeting as the commands and the owner's addresses give it, once it is `told`.

    `began` and `ended` are when it was, and `start` and `end` the time of its recordings around
    that. `until` is the minute by which its end is told, and `minutes` how long it was: whoever
    shows them has nothing to round, so all of them say the same.

    `transcript` says where its transcript stands: `ready`, `waiting`, `running`, `failed`
    with the `reason`, or `unavailable` for a meeting that waits while no transcript can be
    made. Its reason is then `missing`, the sentence that says what recognition lacks. One that is
    `waiting` has a reason as well where something beside its turn keeps it waiting for now, such as
    the memory of the computer: the sentence `held` (`hearing.Heard.held`).
    `input` is the hash of the sound the meeting is made of now (see `found`). A transcript
    that is ready was made from exactly that, so whoever keeps something that was derived
    from a transcript can tell by it whether the transcript is still the same one.

    With `open` the asker knows that a meeting may still be going on, and `so_far` says whether
    this one may, and `said_until` up to when its words are there, None where there are none yet.
    Whoever does not say so would take what there is of such a meeting for the whole of it, and is
    told that its transcript waits, whatever the records say of that.
    """
    state, reason = meeting["state"], meeting["reason"]
    going = bool(meeting.get("open"))
    if going and not open:
        state, reason = "waiting", None
    if state == "waiting":
        state, reason = ("unavailable", missing) if missing else ("waiting", held)
    whole = meeting["began"], meeting["ended"]
    return {"id": meeting["id"], "client": meeting["client"], "start": meeting["start"],
            "end": meeting["end"], "began": whole[0], "ended": whole[1], "until": until(*whole),
            "minutes": minutes(*whole), "long": whole[1] - whole[0] > LONG,
            "transcript": state, "reason": reason, "input": meeting["sound"],
            **({"so_far": going, "said_until": said_until} if open else {})}


def listed(store: Store, job: str, start: int | None = None, end: int | None = None,
           settings: dict | None = None, open: bool = False) -> list[dict]:
    """The job's meetings that begin in `[start, end)`, oldest first, read from the records. One is
    among them that began then and one whose recordings do (`told`): who asks by a moment before the
    first word finds the meeting too. The server's `settings` say whether a transcript can be made
    here at all. Those that may still be going on are among them with `open` alone, each as far as
    it goes (`so_far`).

    Where the job has sound that is not measured and there is no `ffprobe` to measure it
    with, that is said instead: a list without the meetings of that sound would read as if
    there had been none.
    """
    store.job(job)
    ffprobe = probe_for(settings)
    if programs.find(ffprobe) is None and store.unmeasured(1, job):
        raise _no_ffprobe(ffprobe)
    missing = engines.choose(settings or {})[1]
    known = store.meetings(job, None if start is None else start - LONGEST, end, open)
    found = [meeting for meeting in (given(store, one, missing, open) for one in known
                                     if start is None or one["end"] > start)
             if any((start is None or start <= at) and (end is None or at < end)
                    for at in (meeting["start"], meeting["began"]))]
    return sorted(found, key=lambda meeting: meeting["began"])


class Pass:
    """What the running server does for meetings whenever a sound file arrives, and about once a
    minute: measure the sound segments that are new, work the meetings out again, and bring the
    records in line.

    Working them out again is safe to repeat. A meeting that is found as the records have
    it is not touched; one that a late segment extended, or joined with the next, is
    updated and its transcript is due again.

    `maker` is what makes the transcripts (`jobos.server.transcribe.Maker`). The pass tells
    it of meetings that changed or are gone, looks after it after every pass and every `TICK`
    seconds, and ends it when the pass ends.

    `lock` is held while the pass writes a measurement down, while it works the meetings of a
    computer out and while it looks after the maker. All of that is short, and measuring, which
    is not, is done without it. Whoever takes recordings out of the records holds the lock for
    as long as that lasts: nothing that was found in them is then written down in between.
    """

    def __init__(self, store: Store, archive: Archive, settings: dict | None = None,
                 clock: Callable[[], float] = time.time, maker=None):
        self.store = store
        self.archive = archive
        self.clock = clock
        self.maker = maker
        self.lock = threading.RLock()
        self._woken = threading.Event()
        self.ffprobe = probe_for(settings)
        self._said = False
        self._later: dict[tuple[str, str], float] = {}      # when these segments are tried again

    def once(self, stop: threading.Event | None = None) -> dict:
        """One pass. Returns how many segments were `measured` and the identifiers of the
        meetings `added`, `changed` and `removed`."""
        return {"measured": self._measure(stop), **self._work_out()}

    def _measure(self, stop: threading.Event | None) -> int:
        deadline = time.monotonic() + MEASURE_SECONDS
        count = 0
        for segment in self.store.unmeasured(MEASURE_AT_ONCE):
            if (stop is not None and stop.is_set()) or (count and time.monotonic() >= deadline):
                break
            this = segment["client"], segment["name"]
            if self.clock() < self._later.get(this, 0):
                continue
            path = self.archive.path(segment["job"], segment["client"], segment["name"])
            try:
                measured = measure(path, self.ffprobe)
            except subprocess.TimeoutExpired:
                # What is noted of a segment is noted for good, and nothing is known of this one.
                self._later[this] = self.clock() + AGAIN_SECONDS
                log.warning("ffprobe was not ready with a recording in %d s; it is tried again in "
                            "an hour", PROBE_SECONDS)
                continue
            except MeetingsError as error:
                # Not a fault of this segment: none can be measured now, and none is noted
                # as one that cannot be.
                if not self._said:
                    log.warning("no meetings are found: %s", error)
                    self._said = True
                break
            self._said = False
            self._later.pop(this, None)
            self._publish(segment, measured)
            count += 1
        return count

    def _publish(self, segment: dict, measured: dict | None) -> None:
        """Write down what was measured of `segment`, a row as `unmeasured` gave it, where the
        records still hold those bytes. A segment that was removed while it was measured has
        no measurement, and one that was delivered anew is measured again."""
        with self.lock:
            now = self.store.segment(segment["client"], segment["name"])
            if now is not None and now["sha256"] == segment["sha256"]:
                self.store.note_sound(segment["client"], segment["job"], segment["name"],
                                      segment["start"], segment["sha256"], measured)

    def _work_out(self) -> dict:
        done: dict[str, list[str]] = {"added": [], "changed": [], "removed": []}
        now = self.clock()
        for due in self.store.sound_clients():
            # Everything from `since` on is judged again: the last days, and further back
            # where a measurement is new. A segment can change the meeting next to it and
            # no other, so what ended before `since` stays as it is.
            since = min(int(now - WINDOW), due["fresh"])
            for what, identifiers in self.judge(due["job"], due["client"], since).items():
                done[what] += identifiers
        return done

    def look(self, client: str, since: int, until: int | None = None,
             without: Collection[str] = (),
             gone: Collection[tuple[int, int]] = ()) -> tuple[list[dict], int | None]:
        """The client's meetings that end at or after `since` as `found` finds them now, and
        from where on they are to be looked for again.

        With `until`, those alone that begin before that moment. What silence holds is then
        found in the week before `since` and the week after `until`, as it is for a meeting
        whose time that is: a computer's silence holds more or less once its recorder has
        changed. The measurements of the segments named in `without` are left out, and the times
        that are `gone` out of the calls.
        """
        rows = [row for row in self.store.sound(client, since - WINDOW)
                if row["name"] not in without
                and (until is None or row["start"] < until + WINDOW)]
        meetings, hold = found(rows, self.clock(),
                               self.store.calls.of(client, since - WINDOW, gone))
        return [meeting for meeting in meetings if meeting["end"] >= since
                and (until is None or meeting["start"] < until)], hold

    def judge(self, job: str, client: str, since: int, until: int | None = None) -> dict:
        """Bring the client's meetings that end at or after `since`, and with `until` those
        alone that begin before it, in line with the measurements that the records hold now.
        Returns the identifiers `added`, `changed` and `removed`."""
        with self.lock:
            meetings, hold = self.look(client, since, until)
            changes = self.store.set_meetings(job, client, since, meetings, hold, until)
            for what, identifiers in changes.items():
                for identifier in identifiers:
                    log.info("meeting %s of %s: %s", identifier, job, what)
                    if self.maker is not None and what != "added":
                        # Its transcript was made from other sound, or for no meeting.
                        self.maker.forget(job, identifier)
            for identifier in changes["changed"]:
                # Until here it waited, so that a server which ends in between leaves no transcript
                # of other sound beside a meeting that is said to be ready.
                meeting = self.store.meeting(job, identifier)
                self.store.heard.work_out(client, meeting["start"], meeting["end"])
        return changes

    def wake(self) -> None:
        """Have a pass begin now, because a sound file has arrived. This waits for nothing, also
        where somebody holds the lock. A pass that is at work can have asked for the new files
        already, so another one follows it."""
        self._woken.set()

    def run(self, stop: threading.Event, every: float = EVERY, tick: float | None = None) -> None:
        """Pass after pass until `stop` is set, with a look at the transcripts in between: one
        whenever a sound file has arrived (`wake`), and one after `every` seconds, for what the
        clock decides. A pass that fails is logged, and the next one is tried: the listener must
        not lose its meetings to one bad file."""
        wait = every if self.maker is None else min(every, TICK if tick is None else tick)
        if self.maker is not None:
            with self.lock:
                self.maker.begin()

        def end() -> None:
            stop.wait()
            self._woken.set()

        # There is one thing to wait for between two looks, so the end of the server wakes too.
        threading.Thread(target=end, name="jobos-meetings-end", daemon=True).start()
        due = time.monotonic()
        try:
            while not stop.is_set():
                if self._woken.is_set() or time.monotonic() >= due:
                    self._woken.clear()     # what arrives from here on is for the next pass
                    due = time.monotonic() + every
                    try:
                        self.once(stop)
                    except Exception as error:
                        log.exception("the pass for meetings failed: %s", error)
                if self.maker is not None:
                    try:
                        with self.lock:
                            self.maker.tend()
                    except Exception as error:
                        log.exception("making transcripts failed: %s", error)
                # The wake of an end that came before the wakes were taken above went with them.
                if not stop.is_set():
                    self._woken.wait(wait)
        finally:
            if self.maker is not None:
                with self.lock:
                    self.maker.end()
