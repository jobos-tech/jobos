"""The timeline: what was recorded for a job and when, and the screen at any moment of it.

Everything here is read from the archive and its index. Nothing is kept beside them, so there
is nothing that could disagree with the recordings.
"""

from __future__ import annotations

import contextlib
import itertools
import json
import math
import subprocess
import time
from pathlib import Path
from typing import Collection, Iterable, Iterator

from jobos import programs, ring
from jobos.server import clock
from jobos.server.archive import JPEG_COLORS, Archive, ffmpeg_input
from jobos.server.store import UNREADABLE, Client, Store

FRAME_SECONDS = 30
"""How long cutting one picture may take before it is given up."""

BEHIND_SECONDS = 5
"""How many seconds after the moment that is asked for its picture may have been taken, within one
film. A recorder writes a picture every second, the last one again while nothing changes. It pauses
for up to three while the program that reads the screen has to be started again, or while a browser
has yet to say what its new windows are. A longer pause is a hole in the film, as where the computer
was too busy to give the recorder a turn, and the first picture behind it shows another moment."""

LATE_SECONDS = ring.LATE_SECONDS
"""A writer opens the file of a new period a few seconds after the period began: it waits for
the next key frame, and what it writes has been on its way for a moment. With a key frame
every five seconds, which is the recorder's default, that is up to five seconds and a moment.
On macOS the arithmetic gives up to seven where the screen goes still just then: a picture comes
once a second from there on, so the key frame can be one late, and ffmpeg opens the file with
the picture after it. Such a moment, made on purpose, had the content begin 5.9 seconds after
the period and the file 6.9 seconds after it; a recorder's feeders had 5.2 at the most. The file
of the period before goes on until then. So a segment that begins up to this long after the one
before it ended still continues it, and the picture of a moment may be in a file that began in
the period before, or in one whose name is this much later. A recorder whose settings put its
key frames ten seconds apart or more can name a file later than this, by the arithmetic also
with about nine on a Mac whose screen goes still, and its recordings then read as stretches that
end and begin anew."""

END_DIGITS = 12
"""The longest text that is read as the end of a recording. The last second that a segment's
name can give, the end of the year 9999, is a number of twelve digits in seconds since 1970.
The bound is on the text because Python refuses to make a number of a text of several
thousand digits."""

SILENT_SECONDS = 180
"""A client reports once a minute. What it said longer ago than this is no longer known to be so:
it is off, asleep or offline, or JobOS does not run there."""

KEPT_DAYS = 30
"""For how many days after the last report of a computer a picture is said to be on it still. A
recorder keeps what the server has not taken until its room is full and not by days, so this is how
long somebody is told to wait for a computer of which nothing is heard."""

COMES_SECONDS = 120
"""For how long a picture is said to be on its way where the computer does not say whether it is.
The reports of a computer are a minute apart, and what a recorder closes is sent within about
another."""


class TimelineError(Exception):
    """A question the recordings cannot answer. `code` is a stable word for the caller."""

    def __init__(self, code: str, message: str, **more):
        super().__init__(message)
        self.code = code
        self.more = more


def reported_end(start: int, said: str | None) -> int | None:
    """The end a client reports for the segment that began at `start`, if it can be true.

    `said` is the text of the request's header. None when there is none, when it is not a
    whole number of seconds in at most `END_DIGITS` ASCII digits, or when it lies before
    the start or after the period's end and the `LATE_SECONDS` that the next file may take
    to open. The screen of a moment is looked for no further past a period than that, so a
    later end would name a time for which no picture can be found; a file that was written
    long after its period, as on a computer that slept with it open, gives such an end. An
    end that is not believed costs the segment nothing: the timeline reads it as it reads
    a segment of an older client.
    """
    if said is None or len(said) > END_DIGITS or not (said.isascii() and said.isdigit()):
        return None
    end = int(said)
    if not start <= end <= ring.period_end(start) + LATE_SECONDS:
        return None
    return end


def computers(paired: Iterable[Client]) -> dict[str, str]:
    """For each of these pairings the one that stands for its computer, both by their
    identifiers.

    A computer that is paired anew leaves its earlier pairing behind as ended, and only the
    name says that the two are one computer. So a pairing continues the computer of its name
    where one computer alone has had that name in the job and none of its pairings was in
    force any more at the moment at which the new one was made. A pairing that is made beside
    one in force is another computer that shares the name. Nothing says which of the two a
    later pairing under the name is, so that is a computer of its own as well.

    What is said of a pairing here rests on that moment alone and does not change when others
    are made or end afterward: a deletion that names a computer goes by it for good. Of a
    computer's pairings the last one stands for all of them. It is the one in force, unless
    every one has ended.

    `paired` may hold the pairings of several jobs. A computer that recorded for two jobs
    is one computer in each.
    """
    named: dict[tuple[str, str], list[list[Client]]] = {}
    for client in sorted(paired, key=lambda client: (client.created_at, client.id)):
        known = named.setdefault((client.job, client.name), [])
        # The earlier pairings of a computer had ended when its last one was made.
        ended = known[0][-1].ended_at if len(known) == 1 else None
        if ended is not None and ended <= client.created_at:
            known[0].append(client)
        else:
            known.append([client])
    return {client.id: pairings[-1].id
            for known in named.values() for pairings in known for client in pairings}


def _part(whole: object, name: str) -> dict:
    """The object that a client's report, or a part of one, has under `name`. An empty one where it
    has none: the server keeps a report as it came and requires nothing of it."""
    part = whole.get(name) if isinstance(whole, dict) else None
    return part if isinstance(part, dict) else {}


def state(status: object, age: float | None) -> str | None:
    """What a computer does now, as one word, by its last report `status`, which came `age` seconds
    ago.

    `stopped`: its recorder said that it stopped, which stays true however old the report gets.
    `silent`: it has not reported for longer than `SILENT_SECONDS` and did not say that it stopped.
    `unreadable`: its report cannot be read (`store.UNREADABLE`).
    `paused`, `recording`, or the word that the recorder has for why it records nothing. None for a
    computer that never reported or runs no recorder.

    The agent's plugin has the same rule, for an older server that does not say the word
    (`jobos.hermes_plugin.tools.state`). A test gives both the same reports.
    """
    recorder = _part(status, "recorder")
    if all(_part(recorder, track).get("state") == "stopped" for track in ("video", "audio")):
        return "stopped"
    if age is None:
        return None
    if age > SILENT_SECONDS:
        return "silent"
    if isinstance(status, dict) and status.get(UNREADABLE):
        return UNREADABLE
    if isinstance(status, dict) and status.get("paused"):
        return "paused"
    gate = _part(recorder, "capture").get("gate")
    return gate if isinstance(gate, str) else None


def call(said: object) -> dict | None:
    """What a computer says of its last call, in whole seconds since 1970: `since` when it goes on
    or went on, and when it `ended`, None while it goes on. None where it says nothing of one, or
    nothing that can be true."""
    if not isinstance(said, dict):
        return None
    since, ended = said.get("since"), said.get("ended")
    if not all(type(at) is int and 0 <= at < 10 ** END_DIGITS
               for at in ((since,) if ended is None else (since, ended))):
        return None
    return {"since": since, "ended": ended} if ended is None or since <= ended else None


def reported_call(said: str | None) -> dict | None:
    """The same (`call`) from the text of a request's header, which has it as JSON."""
    try:
        return call(json.loads(said or "null"))
    except (ValueError, RecursionError):
        return None


def last_call(status: object, age: float | None) -> dict | None:
    """The last call of a computer (`call`), by its last report `status`, which came `age` seconds
    ago. None where nobody knows of one. That it goes on is known for `SILENT_SECONDS`, because a
    computer can go off or offline in the middle of it. That it ended stays true."""
    found = call(status.get("call")) if isinstance(status, dict) else None
    if found and found["ended"] is None and (age is None or age > SILENT_SECONDS):
        return None
    return found


def stretches(store: Store, job: str, start: int | None = None,
              end: int | None = None) -> list[dict]:
    """The job's recordings as stretches of unbroken recording, oldest first, per client.

    A segment continues the stretch before it when it begins no more than `LATE_SECONDS`
    after the end that stretch has so far. That end is where the recordings in the files
    ended, the later of the picture's and the sound's, for the segments whose client said so.
    So a recorder that was stopped and started again shows as two stretches, also within one
    period. A segment whose end is not known is taken to reach the end of its period: the
    recording stopped somewhere in that period, and only the file itself knows where.

    `video_bytes` and `audio_bytes` are what the archive holds of a stretch now, by the
    records. `video_deleted` is the bytes of its pictures that the server has deleted,
    because video is kept for a limited time, and 0 where it has deleted none.
    """
    by_client: dict[str, dict[int, dict]] = {}
    for segment in store.segments(job, start, end):
        period = by_client.setdefault(segment["client"], {}).setdefault(
            segment["start"], {"video_bytes": 0, "video_deleted": 0, "audio_bytes": 0,
                               "ended": None})
        if segment["track"] == ring.VIDEO:
            kind = "video_deleted" if segment["pruned_at"] is not None else "video_bytes"
            period[kind] += segment["bytes"]
        elif segment["track"] == ring.AUDIO:
            period["audio_bytes"] += segment["bytes"]
        if segment["ended"] is not None:
            period["ended"] = max(period["ended"] or 0, segment["ended"])

    found = []
    for client, periods in by_client.items():
        current, known = None, 0
        for begin in sorted(periods):
            if current is None or begin > current["end"] + LATE_SECONDS:
                current = {"client": client, "start": begin, "end": begin,
                           "video_bytes": 0, "video_deleted": 0, "audio_bytes": 0}
                found.append(current)
            # `known` is the latest end a client reported within this stretch. The picture
            # and the sound of a period are often named a second apart and so are counted
            # one after the other here; the later of their ends is the stretch's.
            ended = periods[begin]["ended"]
            if ended is None:
                current["end"] = max(known, ring.period_end(begin))
            else:
                known = current["end"] = max(known, ended)
            current["video_bytes"] += periods[begin]["video_bytes"]
            current["video_deleted"] += periods[begin]["video_deleted"]
            current["audio_bytes"] += periods[begin]["audio_bytes"]
    found.sort(key=lambda stretch: (stretch["start"], stretch["client"]))
    return found


def _span(segment: dict) -> tuple[int, float]:
    """When a file began and when the recording in it ended: never, where its client did not
    say when."""
    ended = segment["ended"]
    return segment["start"], math.inf if ended is None else ended


def _at_once(files: Iterable[dict]) -> bool:
    """Whether two pairings recorded at the same time, by their `files`: the recording in a
    file of the one ended more than `LATE_SECONDS` after a later file of the other began, or
    nobody said when it ended. The files of one recorder overlap by no more than that. Of two
    files that began in the same second, the one that ended first is the earlier."""
    return any(earlier["client"] != later["client"]
               and _span(earlier)[1] > later["start"] + LATE_SECONDS
               for earlier, later in itertools.combinations(sorted(files, key=_span), 2))


def _deleted(store: Store, job: str, at: int, stands: dict[str, str]) -> dict[str, float]:
    """Of which computers a person had deleted what was recorded at the moment `at`
    (`jobos.server.deletion`): for each when that was, the last time where it was more than
    once. `stands` is what `computers` gives for the job's pairings."""
    found: dict[str, float] = {}
    for made in store.deletions(job):       # the newest first
        for client, (first, last) in made["removed"].items():
            if first <= at <= last:
                found.setdefault(stands[client], made["asked_at"])
    return found


def absent(store: Store, job: str, at: int, clients: Collection[str] | None,
           said: str) -> TimelineError:
    """The error for a moment of which there is no picture, for the pairings `clients` or
    without them for every one: `not_kept` with the time of the deletion where a person had
    deleted what one of these computers recorded then, and otherwise `no_picture` with the
    sentence `said`. The sentence stands alone wherever it is shown, so it names the clock of its
    time: that of the job's time zone, and UTC where there is no such clock.

    Where the picture is still to come (`still_to_come`), `no_picture` says that, and has `coming`
    beside its sentence, and also `held` where the computer that has it is silent."""
    stands = computers(store.clients())
    asked = None if clients is None else {stands.get(client) for client in clients}
    deleted = [when for computer, when in _deleted(store, job, at, stands).items()
               if asked is None or computer in asked]
    if not deleted:
        found = still_to_come(store, job, at, clients)
        if found == COMING:
            return TimelineError("no_picture", "the picture of that moment is on its way and has "
                                               "not arrived yet", coming=True)
        if found == HELD:
            return TimelineError("no_picture", "the picture of that moment is still on the "
                                               "computer that recorded it, and comes once that "
                                               "computer is on again and reaches the server",
                                 coming=True, held=True)
        return TimelineError("no_picture", said)
    by = clock.of(store, job)
    when = (f"{by.written(max(deleted), '%Y-%m-%d at %H:%M')} ({by.job}'s clock, {by.name})"
            if by.known else
            time.strftime("%Y-%m-%d at %H:%M UTC", time.gmtime(max(deleted))))
    return TimelineError("not_kept", "what was recorded at that time was deleted at a person's "
                                     f"word on {when}")


def recorded_since(store: Store, client: Client, now: float) -> int | None:
    """From when on a computer has recorded what is not here yet, None for one that does not record
    at the moment `now`, by the word for what it does (`state`).

    A recorder closes its file every five minutes, and what it closes is sent then. So this is the
    end of the newest film that has arrived, where the recording goes on from there. After a break
    it is the beginning of the file that the recorder has open by the last report, or the moment of
    that report where it has none yet. Each file that waits to be sent can hold a period before
    that."""
    said = client.status if isinstance(client.status, dict) else {}
    if client.ended_at is not None or client.seen_at is None or state(
            said, now - client.seen_at) != "recording":
        return None
    name = _part(_part(said, "recorder"), "writing").get(ring.VIDEO)
    opened = ring.parse_name(name) if isinstance(name, str) else None
    waiting = said["waiting"] if type(said.get("waiting")) is int else 0
    since = max(client.created_at,
                (opened[1] if opened else client.seen_at) - waiting * ring.PERIOD)
    films = store.screen_text.lately(client.id)
    if films and since <= films[0]["end"] + LATE_SECONDS:
        return films[0]["end"]
    return int(since)


COMING, HELD = "coming", "held"


def still_to_come(store: Store, job: str, at: int,
                  clients: Collection[str] | None = None) -> str | None:
    """Whether the picture of the moment `at`, of which the server has none, is still to come from
    one of the pairings `clients`, or without them from any computer of the job: `COMING` where it
    is on its way, `HELD` where it is on a computer that has been silent for `SILENT_SECONDS`, and
    None where nobody knows of one.

    A computer says in its reports which file its recorder has open and how many files wait to be
    sent, and it sends the sound of a period before the picture. So the picture is to come

    - where the last report names a file as open that can hold the moment, and that file is not
      here;
    - where the sound of the moment is here and no picture that can hold it, for as long as the
      computer says that something waits, and otherwise for `COMES_SECONDS` after the sound has
      arrived;
    - where the last report is from before the moment and the computer was recording by it, for
      `COMES_SECONDS` after the moment.

    What the last report says stays so while the computer is off, for `KEPT_DAYS` at the most."""
    now, held = store.clock(), None
    near = store.segments(job, at - ring.PERIOD - LATE_SECONDS, at + LATE_SECONDS + 1)

    def may_hold(start: int, ended: int | None = None) -> bool:
        until = ring.period_end(start) + LATE_SECONDS - 1 if ended is None else ended
        return start - LATE_SECONDS <= at <= until

    for client in store.clients():
        if (client.job != job or client.ended_at is not None
                or clients is not None and client.id not in clients):
            continue
        said = client.status if isinstance(client.status, dict) else {}
        if (client.seen_at is not None and client.seen_at < at <= now < at + COMES_SECONDS
                and state(said, now - client.seen_at) == "recording"):
            return COMING
        name = _part(_part(said, "recorder"), "writing").get(ring.VIDEO)
        opened = ring.parse_name(name) if isinstance(name, str) else None
        has = opened and may_hold(opened[1]) and store.segment(client.id, name) is None
        own = [segment for segment in near if segment["client"] == client.id
               and may_hold(segment["start"], segment["ended"])]
        # Where a film ends with the moment, the next one can begin with it.
        if not any(segment["track"] == ring.VIDEO and segment["ended"] != at for segment in own):
            sound = [segment for segment in own if segment["track"] == ring.AUDIO]
            if any(now < segment["received_at"] + COMES_SECONDS for segment in sound):
                return COMING
            has = has or sound and type(said.get("waiting")) is int and said["waiting"] > 0
        if has:
            age = now - client.seen_at      # that says so
            if age <= SILENT_SECONDS:
                return COMING
            if age <= KEPT_DAYS * 24 * 3600:
                held = HELD
    return held


def holding(store: Store, job: str, at: int,
            clients: Collection[str] | None = None) -> list[dict]:
    """The picture segments of the job that may hold the moment `at`, the likelier first:
    the file that was being written then and, since that file may have ended just before,
    the one that began within `LATE_SECONDS` after. All of them are one computer's.

    A pairing whose recording ended before the moment, as far as its client said when that
    was, and that began no file within `LATE_SECONDS` after the moment, did not record then
    and is not asked about. The error is `no_picture` where no pairing did.

    Where a person had deleted what a computer recorded at the moment, a file of that computer
    that began after the moment is not taken for it. The error is `not_kept` then, unless
    another computer recorded, and says when that was (`absent`).

    One computer (`computers`) can have files of several pairings around the moment: a pairing
    also delivers what the one before it had left on the computer, so its first file can begin
    where the last one of that pairing ends. They are taken together. Of the files that began
    at or before the moment the one that began last comes first, then the earlier ones, and
    then those that began after it, the earliest first. Pairings that recorded at the same
    time (`_at_once`) are two computers that share a name, and each counts as one.

    The error is `several_clients` where more than one computer recorded. Its `clients` has
    one identifier for each of them, which finds a file when it is given back here: that of
    the pairing that stands for the computer or, where that one did not record then, of the
    pairing whose file comes first. A pairing that counts alone has its own.

    `clients` narrows the question to the pairings with these identifiers: one, to choose
    between computers when more than one recorded for the job around that time, or the
    several that one computer has had. One identifier as a bare text is a fault of the
    calling code and raises `TypeError`: a text is a collection too, and would choose every
    client whose identifier is a part of it.

    The picture of a second (`frame`) and the recording that is played from it
    (`play.recording`) are both taken from these segments, so the two agree on the computer
    and on the file that are meant. The picture of an exact moment can be of another file, the
    one in which it was read, which shows the same seconds.
    """
    if isinstance(clients, str):
        raise TypeError("clients is a collection of client identifiers, as a list of one "
                        "is, or None for every client, and not a text")
    # A segment reaches at most `LATE_SECONDS` past its period, so no earlier one can hold
    # the moment. Of one client's, the latest that began at or before the moment is the one
    # that was being written, if any was.
    near = [s for s in store.segments(job, at - ring.PERIOD - LATE_SECONDS,
                                      at + LATE_SECONDS + 1, ring.VIDEO)
            if clients is None or s["client"] in clients]
    stands = computers(store.clients())
    deleted = _deleted(store, job, at, stands)
    written: dict[str, dict] = {}
    following: dict[str, dict] = {}
    for segment in near:
        if segment["start"] <= at:
            written[segment["client"]] = segment
        elif stands[segment["client"]] not in deleted:
            following.setdefault(segment["client"], segment)
    recorded = sorted(set(written) | set(following))
    if not recorded:
        raise absent(store, job, at, clients, "nothing was recorded for this job at that moment")
    # A file whose recording ended before the moment holds no picture of it, so a client
    # with such a file and none that follows is not asked about, and nothing is cut from
    # it. Only a client that reported the end says so. A file whose end is not known may
    # reach the moment, and the cut finds out.
    recorded = [client for client in recorded if client in following
                or written[client]["ended"] is None or written[client]["ended"] >= at]
    if not recorded:
        raise absent(store, job, at, clients, "the recording had stopped by that moment")
    # The pairings that recorded then, under the one that stands for the computer of each.
    together: dict[str, list[str]] = {}
    for client in recorded:
        together.setdefault(stands[client], []).append(client)
    found: dict[str, list[dict]] = {}
    for computer, pairings in together.items():
        begun = [segment for segment in near
                 if segment["client"] in pairings and segment["start"] <= at]
        counted = [[client] for client in pairings] if _at_once(begun) else [pairings]
        for those in counted:
            files = [*sorted((written[client] for client in those if client in written),
                             key=_span, reverse=True),
                     *sorted((following[client] for client in those if client in following),
                             key=_span)]
            # Whoever is told of several computers gives one of these identifiers back as
            # `clients`, and the pairing that stands for a computer may have begun later.
            found[computer if computer in those else files[0]["client"]] = files
    if len(found) > 1:
        raise TimelineError("several_clients", "more than one computer recorded then; name one",
                            clients=sorted(found))
    [files] = found.values()
    return files


def moment(text: str) -> float:
    """The moment that a text names for `frame`, in seconds since 1970: a whole number as it is,
    and one with a fraction as a `float`, rounded to the thousandth. Raises `ValueError` for any
    other text, and for a number with a fraction that has more than `END_DIGITS` digits before
    it."""
    try:
        return int(text)
    except ValueError:
        exact = float(text)
    if not abs(exact) < 10 ** END_DIGITS:       # which `nan` is not either
        raise ValueError(f"not a moment: {text}")
    return round(exact, 3)


def _read_at(store: Store, job: str, at: float,
             clients: Collection[str] | None) -> dict | None:
    """The segment in which a picture was read for its words at exactly the moment `at`, for
    the pairings `clients` or without them for every one. None where there is none, and where
    two computers have one each: the moment does not say then whose screen is meant.

    Two files of one computer can have one each as well, the last picture of the one and the
    first of the next. It is the file that began last then (`screen_text.Texts.source`).
    """
    read = store.screen_text.source(job, at, clients)
    if read is None:
        return None
    stands = computers(store.clients())
    others = [client for client, computer in stands.items()
              if computer != stands[read[0]] and (clients is None or client in clients)]
    if store.screen_text.source(job, at, others) is not None:
        return None
    return store.segment(*read)


def _files(store: Store, job: str, at: float,
           clients: Collection[str] | None) -> Iterator[dict]:
    """The segments that are asked for the picture of the moment `at`, one after the other.

    For a whole second they are those of `holding`. For an exact moment the one in which a
    picture was read then comes before them. `holding` need not name it: of two files that
    overlap it takes the one that began later, also where a picture was read then in the earlier
    one alone, and it takes a recording for stopped at the end that its computer reported, after
    which a picture can still have been taken.

    `holding` is asked for the second in which the moment lies. A reported end is a whole
    second too, and the recording may have gone on until that second was over.
    """
    read = None if isinstance(at, int) else _read_at(store, job, at, clients)
    if read is not None:
        yield read
    yield from holding(store, job, math.floor(at), clients)


def frame(store: Store, archive: Archive, job: str, at: float,
          clients: Collection[str] | None = None, width: int | None = None,
          ffmpeg: str = "ffmpeg") -> bytes:
    """The screen of the job's computer at the moment `at`, as a JPEG.

    It is the first picture recorded at or after the moment, from the first of the files
    that may hold the moment and has one (`holding`, which also says what `clients` is
    for and which errors it answers with). Where the files of one pairing of the computer
    follow those of another there, it can be of either. A file that the server has deleted,
    because video is kept for a limited time, is answered with the error `not_kept`, and so
    is a moment of a stretch that a person had deleted (`absent`). A moment in a hole of a
    film (`BEHIND_SECONDS`) is one at which nothing was recorded.

    An `int` asks for a second, and a `float` for an exact moment, to the thousandth of a
    second. One that ends in `.0` is exact as well, because the pictures that are read mostly
    lie on a whole second of their file. Where a picture was read for its words at exactly the
    moment (`screen_text`), the answer is that very picture, or `not_kept` where the server has
    deleted its file.
    """
    said = "the recording had stopped by that moment"
    for segment in _files(store, job, at, clients):
        if segment["pruned_at"] is not None:
            raise TimelineError("not_kept", "the picture of that time is no longer kept; "
                                "the server's setting keep_video_days says for how many "
                                "days video stays")
        path = archive.path(job, segment["client"], segment["name"])
        picture = cut_frame(path, at - segment["start"], width, ffmpeg)
        if picture:
            return picture
        if segment["start"] <= at < (segment["ended"] or 0):
            # It went on after the moment, so it had not stopped.
            said = "nothing was recorded for this job at that moment"
    raise absent(store, job, math.floor(at), clients, said)


def left_out(store: Store, job: str, at: float,
             clients: Collection[str] | None = None) -> bool:
    """Whether something was left out on the computer whose picture `frame` gave for the same
    arguments, by the log of its windows (`jobos.server.front`). The picture can be a plain one
    then. A whole second counts with all of it, and an exact moment by itself.

    The first of the files says which computer that is. No other one is asked for: `frame` gives a
    picture that was read at an exact moment also where no recording is known to hold the second.
    """
    try:
        shown = next(_files(store, job, at, clients))["client"]
    except TimelineError:
        return False            # It was deleted since the picture was cut, and the log with it.
    stands = computers(store.clients())
    pairings = [client for client, computer in stands.items() if computer == stands[shown]]
    until = at + (1 if isinstance(at, int) else 0.001)
    return any(window["left_out"] and window["start"] < until and at < window["until"]
               for window in store.front.between(pairings, at - LATE_SECONDS, until + LATE_SECONDS))


def newest_picture(path: Path, ffmpeg: str) -> float | None:
    """How many seconds into a video file its newest picture is, None where it has none. The file
    may be one that is still written: its header does not say then how long it is."""
    ffprobe = programs.ffprobe_for(ffmpeg)
    command = [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time",
               "-of", "csv=p=0", *ffmpeg_input(path)]
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=FRAME_SECONDS,
                              **programs.quiet())
    except FileNotFoundError:
        raise TimelineError("no_ffprobe", f"{ffprobe} was not found on the server; the newest "
                                          "picture is looked for with it") from None
    except subprocess.TimeoutExpired:
        raise TimelineError("timeout", "looking for the newest picture took too long") from None
    times = []
    for line in done.stdout.splitlines():
        with contextlib.suppress(ValueError):       # `N/A`
            times.append(float(line.split(",")[0]))
    return max(times) - min(times) if times else None


def cut_frame(path: Path, offset: float, width: int | None, ffmpeg: str) -> bytes:
    """One picture from an archived video file: the first at or after `offset` seconds in,
    the file's first for an offset before its start. Empty when there is none within
    `BEHIND_SECONDS`, as where the file ends earlier, and when it is not the recording that
    a segment is (`archive.ffmpeg_input`)."""
    # Looked up for every picture: an ffmpeg that was installed while the server ran is found.
    # `trim` counts from the offset. `-t` in front of the input would count from the first picture
    # that comes, however far behind that is.
    command = [programs.find(ffmpeg) or ffmpeg, "-v", "error", "-nostdin",
               "-ss", f"{max(0.0, offset):.3f}", *ffmpeg_input(path), "-frames:v", "1",
               "-vf", f"trim=end={BEHIND_SECONDS},scale=" + (f"{int(width)}:-2:" if width else "")
                      + JPEG_COLORS,
               "-f", "image2pipe", "-vcodec", "mjpeg", "-q:v", "4", "-"]
    try:
        done = subprocess.run(command, capture_output=True, timeout=FRAME_SECONDS,
                              **programs.quiet())
    except FileNotFoundError:
        raise TimelineError("no_ffmpeg", "ffmpeg was not found on the server; pictures need it")
    except subprocess.TimeoutExpired:
        raise TimelineError("timeout", "cutting the picture took too long")
    return done.stdout if done.returncode == 0 else b""
