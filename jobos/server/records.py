"""The record of a meeting, which an agent writes: when it is due, and who is to write it.

The words of a meeting are there within a minute or two of the last one, and what the meeting came
to is worth most then. So the server says when the record of a meeting is due (`due`), and the job's
agent, which asks for it, writes it and tells the person. The rule stands here alone, and whoever
asks knows nothing of it.

The computer on which the call was made knows its end best: the program in which one talks lets go
of the microphone (`jobos.client.recorder.calls`). While the computer says that a call goes on, the
record of a meeting in it is due only when the meeting is over by its sound. Once the computer says
that the call ended, the record is due as soon as every word up to then is heard, also while the
next call goes on.

Not every computer can say it, and who only listens to a talk without a microphone is in no call.
Then silence decides, or the bytes of the recordings, by which the server can tell later that the
meeting is over (`jobos.server.meetings`). Silence can be wrong: people pause.

So a person is told of such a meeting twice at the most. There is a second message where much was
said after the first, once the meeting is over. Calls that follow each other closely are one meeting
by the bytes. Each of them has a message of its own when it ends, however many they are.

A meeting whose record is due is handed out to the one who asks (`Records.next`), and to nobody else
while that one can be at work on it. The table `handouts` has a row for each message that a meeting
can get. What it says of a message belongs to a computer and to the stretch of time of the words
that it covers. The identifier of a meeting can change with a recording that comes late, and nothing
is told twice for that. The row holds times and no word of what was said.

A handout goes on until its message is out, for `TRIES` tries at the most. It ends in one of four
ways, which its row says in `how`:

    written     a record of the meeting was written that reaches as far as the words that were
                handed out, whoever wrote it
    given_up    none of the tries brought such a record. The last try has this from its beginning
                on, unless a record comes, so that nobody has to note that its time is over
    deleted     a recording of the meeting was deleted. The rest is not told because of that, and a
                meeting that nobody had been told of gets such a row as well
    gone        the meeting has another identifier now, ends earlier or is none any more, and the
                words that were handed out are not the words of a meeting. So their record was
                refused and nothing was told. This is the one that counts as no message

A row with `removed` is no handout. The person took the record of the meeting out of the notes
(`Records.removed`), and no agent writes it again until the person asks for it, or the others have
said so much since that it would bring a second message as well. The row covers what was recorded of
the meeting by then, heard or not. It goes with the next record. A JobOS that does not know the word
passes over it.
"""

from __future__ import annotations

import math
import re
import sqlite3
from typing import Collection

from jobos.server import hearing
from jobos.server.refused import Refused
from jobos.server.statements import words

TOOK_PART = 10
"""How many words the person has said at least in a meeting that they took part in, or in a call
that followed another one in it.

It is a guess, and it errs both ways. The voices of the others in the microphone, or a few words to
somebody in the room beside a video, pass for taking part. Somebody who says yes four times in an
hour does not. The record of such a meeting is written by the daily pass, or when it is asked
for."""

SILENCE_SECONDS = 300
"""For how long neither side has said a word where a meeting that has the mark of one that may
still be going on is taken to be over, and its computer says nothing of the call. The mark goes ten
minutes and more after the last word, because the bytes of a recording tell an end from a pause only
after two periods without sound.

In 189 meetings of ten minutes and more, a silence of 30 seconds came in 46 of a hundred before
their end, one of two minutes in 20, and one of five minutes in 5."""

MORE_WORDS = 100
"""How many words the others have said at least after a message, where a second one about the same
talk is worth reading: about forty seconds of talk. A goodbye that took a while is less."""

RECENT = 24 * 3600
"""How many seconds ago the sound of a meeting ended at the most, where its record is due by itself.
After an absence the older ones are the daily pass's."""

PASS_SECONDS = 14 * 24 * 3600
"""How far back a daily pass looks for a meeting without a record, as its skill says it."""

TRY_SECONDS = 15 * 60
"""How long a meeting that was handed out is left to the one who got it. An agent begins within two
minutes or not at all, and has written its record after a few more."""

TRIES = 3
"""How often a meeting is handed out for one message. Every try is a run of a model that the person
pays for, and a run that did not begin is none (`Records.give_back`)."""

TABLES = """
CREATE TABLE IF NOT EXISTS handouts (
    id      INTEGER PRIMARY KEY,
    job     TEXT NOT NULL REFERENCES jobs(slug),
    client  TEXT NOT NULL REFERENCES clients(id),
    meeting TEXT NOT NULL,          -- its identifier when it was handed out
    wording TEXT,                   -- of the words that were handed out the last time
    first   REAL NOT NULL,          -- when the first word began that the message covers
    last    REAL NOT NULL,          -- when the last one ended
    tries   INTEGER NOT NULL,       -- how often it was handed out
    began   REAL,                   -- when the try began that is at work, NULL where none is
    ended   REAL,
    how     TEXT,                   -- NULL while the handout goes on
    record  TEXT                    -- the wording of the record that ended it
);
CREATE INDEX IF NOT EXISTS handouts_by_client_last ON handouts (client, last);
"""

_OPEN = ("SELECT * FROM handouts WHERE job = ? AND meeting = ? "
         "AND (how IS NULL OR how = 'given_up')")
"""The handouts of a meeting that no record has ended, also one that was given up."""

_ADDRESS = re.compile(r"/v1/owner/jobs/([^/]+)/records/next")


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer the request, and None for any other one. The listener has let it through its gate for
    the owner's addresses before, which lets no page key through to this one.

    An agent asks many times a minute whether there is something to write. An answer that hands
    out nothing leaves no line in the server's log."""
    match = _ADDRESS.fullmatch(path)
    if method != "POST" or not match:
        return None
    body, store = handler._json(), handler.service.store
    job = store.job(match.group(1))["slug"]
    if set(body) - {"not_made"} or not isinstance(body.get("not_made", ""), str):
        raise Refused(400, "bad_request", "this request has an empty object, or not_made with the "
                                          "identifier of a meeting to give back")
    if body:
        store.records.give_back(job, body["not_made"])
        return 200, {"meeting": None}
    answer = store.records.next(job)
    handler.quiet = answer["meeting"] is None
    return 200, answer


def stretch(files: list[sqlite3.Row]) -> tuple[float, float] | None:
    """When the first word in these files begins and when the last one ends, None where nobody
    spoke."""
    turns = [turn for file in files for turn in hearing.said_in(file)]
    if not turns:
        return None
    return min(turn["start"] for turn in turns), max(turn["end"] for turn in turns)


def _count(files: list[sqlite3.Row], side: str, after: float, until: float = math.inf) -> int:
    """How many words one side has said in these files, in turns that end after a moment and begin
    before another."""
    return sum(len(words(turn["text"])) for file in files for turn in hearing.said_in(file)
               if turn["side"] == side and turn["end"] > after and turn["start"] < until)


def _share(one: dict | sqlite3.Row, other: dict | sqlite3.Row) -> bool:
    """Whether two stretches of time of one computer, each from its `start` to its `end`, have a
    moment in common."""
    return (one["client"] == other["client"] and one["start"] < other["end"]
            and other["start"] < one["end"])


def _within(meetings: list[dict], first: float, last: float) -> tuple[float, float]:
    """As much of a stretch as lies between the beginning of the first of these meetings and the
    end of the last. One that lies beside them is a second at that side, and so still theirs."""
    begins, ends = meetings[0]["start"], meetings[-1]["end"]
    return min(max(first, begins), ends - 1), max(min(last, ends), begins + 1)


def due(files: list[sqlite3.Row], open: bool, current: bool, told: list[dict], now: float,
        call: dict | None = None, before: Collection[tuple[int, int]] = ()) -> bool:
    """Whether the record of a meeting is due at the moment `now`.

    `files` are the sound files of the meeting in the order of time, each with its words. `open`
    says that the meeting may still be going on, and `current` that a record of the words that it
    has now is there, or that the person removed it. `told` is the messages that the person got of
    the time in which the meeting lies, each with the stretch of the words that it covers, from
    `first` to `last`. `call` is the last call of its computer (`timeline.last_call`), None where
    the computer says nothing of one, and `before` the calls in the time of the meeting that ended
    before it began, each from when to when and in their order.

    Nothing is due of a meeting whose record is there, and of one whose sound ended more than
    `RECENT` seconds ago. Beside that, the end of a call makes it due (`ended`), whatever is said
    behind that end. While the meeting may still be going on, a file from behind it can wait to be
    heard as well.

    Where no call does, nothing is due while a file waits, or where none could be heard; and of a
    meeting that may still be going on, during a call that had begun when this sound ended. A call
    can go on all day, as in a voice channel that somebody stays in, so it holds back no meeting
    that is over.

    The first message is due then when the person has taken part (`TOOK_PART`), and a second one
    when the others have said something more since (`MORE_WORDS`). The first waits until both sides
    are silent (`SILENCE_SECONDS`) or the meeting is over, and the second until it is over. There is
    no third."""
    if not files or current or now - hearing.ends(files) > RECENT:
        return False
    heard = hearing.stands(files)[0] == "ready"
    if (open or heard) and ended(files, told, call, before):
        return True
    if not heard:
        return False
    if open and call and call["ended"] is None and call["since"] < hearing.ends(files):
        return False
    if len(told) > 1 or open and (told or hearing.silence(files) < SILENCE_SECONDS):
        return False
    side, after, least = _sought(told)
    return _count(files, side, after) >= least


def ended(files: list[sqlite3.Row], told: list[dict], call: dict | None,
          before: Collection[tuple[int, int]] = ()) -> tuple[int, int] | None:
    """The call whose end makes the record of these files due, which is a part of the rule (`due`),
    from when to when it went on. None where none does, and the last of several.

    It ended within the sound of the files, every word up to its end was heard, and enough was
    said. For the first message that is what the person has said up to that end (`TOOK_PART`), and
    for a later one what the others have said since (`MORE_WORDS`). But a call of a minute or longer
    that followed another one is a talk of its own. It counts by what the person has said in it,
    unless the message before had all its words. So no call has more than one message."""
    from jobos.server.meetings import CALL_SECONDS      # which imports the records, and these this

    calls = [*before]
    if call and call["ended"] is not None:
        calls.append((call["since"], call["ended"]))
    for number, (since, until) in reversed([*enumerate(calls)]):
        its = [file for file in files if file["start"] < until]
        if hearing.stands(its)[0] != "ready" or until > hearing.ends(its):
            continue
        side, after, least = _sought(told)
        if told and number and until - since >= CALL_SECONDS:
            if not any(_count(its, side, after, until) for side in ("them", "me")):
                continue
            side, after, least = "me", since, TOOK_PART
        if _count(its, side, after, until) >= least:
            return since, until
    return None


def _sought(told: list[dict]) -> tuple[str, float, int]:
    """What has to have been said for the message after those that were `told`: by which side, after
    which moment, and how many words.

    Every word that a message covers has ended by its last moment, also where the next file had
    begun by then. What ends later was said in the files behind."""
    return ("them", told[-1]["last"], MORE_WORDS) if told else ("me", -math.inf, TOOK_PART)


class Records:
    """Which meetings of one server are handed out to have their record written. `store` is its
    records, whose connection and lock everything here goes over."""

    def __init__(self, store):
        self._store = store

    def next(self, job: str) -> dict:
        """Hand out the meeting of the job whose record is to be written next: `meeting`, as the
        list of meetings gives it to who knows of open ones, with the `first` and the `last` moment
        of its words, and `again`, up to when the record goes that the person was told of before,
        None where there was none. `last_try` says that nobody is given it for this message after
        that, and `call_ended` that the end of the last call made it due. The person knows then that
        it is over, whatever `so_far` says, which goes by the mark. `meeting` is None where nothing
        is due, or where somebody is at work on a meeting of the job. Nothing is written then.

        The meetings come in the order of time, and behind the others those that were handed out
        before without a record. All of it is one transaction that writes, so two who ask at the
        same moment never get the same meeting, also from two processes."""
        # They import the records of the server, and those this module.
        from jobos.server import meetings, timeline

        with self._store.transaction() as db:
            now = self._store.clock()
            if db.execute("SELECT 1 FROM handouts WHERE job = ? AND abs(? - began) < ?",
                          (job, now, TRY_SECONDS)).fetchone():
                return {"meeting": None}
            tried = {row["meeting"]: row for row in db.execute(
                "SELECT * FROM handouts WHERE job = ? AND how IS NULL", (job,))}
            # The rule looks at the end of the sound, which can lie a little behind that of the
            # meeting. This only leaves out what is far too old.
            found = sorted((dict(row) for row in db.execute(
                "SELECT * FROM meetings WHERE job = ? AND (state = 'ready' OR open) "
                "AND \"end\" > ? ORDER BY start, client", (job, now - 2 * RECENT))),
                key=lambda one: one["id"] in tried)
            listed = self._store.statements.marked(job, self._store.notes.marked(
                job, [meetings.given(self._store, one, None, True) for one in found]))
            calls = {}
            for client in map(self._store.client, {meeting["client"] for meeting in found}):
                calls[client.id] = timeline.last_call(
                    client.status, None if client.seen_at is None else now - client.seen_at)
            for meeting, given in zip(found, listed):
                files, told = self._store.heard.files(meeting), self._told(db, meeting)
                call = calls[meeting["client"]]
                before = self._before(meeting, call)
                if due(files, given["so_far"], given["record"] in ("current", "removed"), told,
                       now, call, before):
                    over = ended(files, told, call, before)
                    first, last = stretch(files)
                    ends = self._hand_out(db, job, given, first, last, tried.get(meeting["id"]),
                                          now)
                    return {"meeting": {**given, "first": first, "last": last},
                            "again": next((one["last"] for one in reversed(told)
                                           if one["how"] == "written"), None),
                            "last_try": ends,
                            "call_ended": bool(over and call and over[0] == call["since"])}
        return {"meeting": None}

    def _before(self, meeting: dict, last: dict | None) -> list[tuple[int, int]]:
        """The calls of a computer in the time of a meeting that ended before its `last` one began,
        as `due` takes them. Of a computer that says nothing now of a call nobody knows whether the
        newest one that the records have has ended."""
        from jobos.server.meetings import CALL_SECONDS      # as above

        calls = self._store.calls.of(meeting["client"], meeting["start"])
        calls = [one for one in calls if one[0] < last["since"]] if last else calls[:-1]
        return [(since, until) for since, until in calls if until - since >= CALL_SECONDS]

    @staticmethod
    def _told(db: sqlite3.Connection, meeting: dict) -> list[dict]:
        """The messages of the stretch of time in which a meeting lies, whatever identifier it had
        then, in the order of the words that they cover."""
        return [dict(row) for row in db.execute(
            "SELECT * FROM handouts WHERE client = ? AND last > ? AND first < ? "
            "AND how IN ('written', 'given_up', 'deleted') ORDER BY last",
            (meeting["client"], meeting["start"], meeting["end"]))]

    @staticmethod
    def _hand_out(db: sqlite3.Connection, job: str, meeting: dict, first: float, last: float,
                  before: sqlite3.Row | None, now: float) -> bool:
        """Note that a meeting is handed out with the words that it has. `before` is its row from
        the tries before, None at the first one. Returns whether this is the last try."""
        tries = before["tries"] + 1 if before else 1
        ends = tries == TRIES
        db.execute(
            "INSERT OR REPLACE INTO handouts (id, job, client, meeting, wording, first, last, "
            "tries, began, ended, how) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (before["id"] if before else None, job, meeting["client"], meeting["id"],
             meeting["wording"], first, last, tries, now, now + TRY_SECONDS if ends else None,
             "given_up" if ends else None))
        return ends

    def give_back(self, job: str, identifier: str) -> None:
        """Take back that a meeting was handed out, because who got it could not begin. That was no
        try, and the next who asks can have the meeting. The row stays, so that it is known which
        meeting nobody could begin with (`too_late`)."""
        with self._store.transaction() as db:
            for row in filter(self._at_work, self._open(db, job, identifier)):
                db.execute("UPDATE handouts SET tries = tries - 1, began = NULL, ended = NULL, "
                           "how = NULL WHERE id = ?", (row["id"],))

    @staticmethod
    def _open(db: sqlite3.Connection, job: str, identifier: str) -> list[sqlite3.Row]:
        """The handouts of a meeting that no record has ended, also one that was given up."""
        return db.execute(_OPEN, (job, identifier)).fetchall()

    def handed(self, job: str, identifier: str) -> dict | None:
        """What becomes of the record of a meeting that was handed out and has none yet: since when
        somebody can be at work on it, `began`, None where nobody can be, and from when on it is
        handed out once more, `again`, None where it is not. A meeting that was not handed out, or
        whose record is there, has neither, and the answer is None."""
        meeting = self._store._one("SELECT * FROM meetings WHERE job = ? AND id = ?",
                                   (job, identifier))
        rows = self._store._all(f"{_OPEN} ORDER BY id DESC", (job, identifier))
        if meeting is None or not rows:
            return None
        row, now = rows[0], self._store.clock()
        again = now if row["began"] is None else row["began"] + TRY_SECONDS
        files = self._store.heard.files(meeting)
        comes = (row["how"] is None and files
                 and max(again, now) - hearing.ends(files) <= RECENT)       # as `due` has it
        return {"began": row["began"] if self._at_work(row) else None,
                "again": again if comes else None}

    def without_a_record(self, job: str) -> list[dict]:
        """The handouts of the last 24 hours that were given up and whose meeting has no record by
        now, the oldest first. Nobody was told of these meetings by themselves."""
        return self._none(job, "how = 'given_up' AND last > ?", self._store.clock() - RECENT)

    def too_late(self, job: str) -> list[dict]:
        """The handouts that go on and whose meeting is too old by now to be handed out again. It
        has no record, as after a day on which the agent had no account. They are those of the last
        fourteen days, for which a daily pass still writes one, and the oldest comes first.

        A meeting is too old by the end of its sound (`due`), which can lie long after its last
        word and a little after the end that is kept of it."""
        now = self._store.clock()
        return self._none(job, "how IS NULL AND last > ? AND EXISTS (SELECT 1 FROM meetings WHERE "
                          "meetings.job = handouts.job AND meetings.id = handouts.meeting "
                          'AND meetings."end" <= ?)',
                          now - PASS_SECONDS, now - RECENT - TRY_SECONDS)

    def _none(self, job: str, which: str, *values: float) -> list[dict]:
        """The handouts of a job for which this holds, whose meeting has no record by now and that
        nobody is at work on. One whose words the person had before them when they removed the
        record is none of these. `first` and `last` are those by which everybody is told of the
        meeting, and of one that is not there any more those of its words."""
        rows = self._store._all(
            f"SELECT * FROM handouts WHERE job = ? AND {which} AND NOT EXISTS "
            "(SELECT 1 FROM notes WHERE notes.job = handouts.job AND notes.kind = 'meeting' "
            "AND notes.meeting = handouts.meeting) AND NOT EXISTS (SELECT 1 FROM handouts AS out "
            "WHERE out.how = 'removed' AND out.client = handouts.client "
            "AND out.first < handouts.last AND out.last >= handouts.last) ORDER BY last",
            (job, *values))
        there = {meeting["id"]: meeting for meeting in self._store.meetings(job, open=True)}
        return [{**row, **(self._lasted(there[row["meeting"]]) if row["meeting"] in there else {})}
                for row in rows if not self._at_work(row)]

    def _lasted(self, meeting: dict) -> dict:
        """The `first` and the `last` moment of a meeting, by which everybody is told of it."""
        from jobos.server import meetings       # which imports the records, and these this module

        told = meetings.told(self._store, meeting)
        return {"first": told["began"], "last": meetings.until(told["began"], told["ended"])}

    def _at_work(self, row: sqlite3.Row) -> bool:
        """Whether somebody can be at work on a handout: its last try began and is not over."""
        return (row["began"] is not None
                and abs(self._store.clock() - row["began"]) < TRY_SECONDS)

    # A record that the person removed

    def removed(self, db: sqlite3.Connection, job: str, identifier: str | None) -> None:
        """The person removed the record of a meeting in the transaction `db`, or a note that is of
        none. Of a meeting that is gone nothing is kept: no list has it, and nobody can write about
        it."""
        db.execute("INSERT INTO handouts (job, client, meeting, first, last, tries, ended, how) "
                   "SELECT job, client, id, start, \"end\", 0, ?, 'removed' FROM meetings "
                   "WHERE job = ? AND id = ?", (self._store.clock(), job, identifier))

    def stay_out(self, job: str, meetings: list[dict]) -> set[str]:
        """Those of these `meetings` without a record that are to have none, because the person
        removed it, by their identifiers. Like a message (`_told`), what was removed belongs to a
        computer and to a stretch of time, and not to an identifier."""
        rows = self._store._all("SELECT client, first AS start, last AS \"end\" FROM handouts "
                                "WHERE job = ? AND how = 'removed'", (job,))
        return {meeting["id"] for meeting in meetings for row in rows if _share(row, meeting)
                and _count(self._store.heard.files({**meeting, "job": job}), "them",
                           row["end"]) < MORE_WORDS}

    # What ends a handout, or a try of it

    def written(self, db: sqlite3.Connection, job: str, meeting: dict, wording: str | None) -> None:
        """A record of `meeting` was written in the transaction `db`, from the words that `wording`
        stands for, or without one from all that there are. It ends the handouts whose words it
        has as well, or where it has all that there are now. That one was removed before is over
        with it."""
        db.execute("DELETE FROM handouts WHERE client = ? AND how = 'removed' AND last > ? "
                   "AND first < ?", (meeting["client"], meeting["start"], meeting["end"]))
        heard = self._store.heard
        now = heard.wording(meeting)
        files = heard.files(meeting) if wording is None else heard.up_to(meeting, wording) or []
        for row in self._open(db, job, meeting["id"]):
            first, last = stretch(files) or (row["first"], row["first"])
            if last >= row["last"] or wording in (None, now):
                db.execute("UPDATE handouts SET first = ?, last = ?, began = NULL, ended = ?, "
                           "how = 'written', record = ? WHERE id = ?",
                           (first, last, self._store.clock(), wording or now, row["id"]))

    def refused(self, job: str, identifier: str) -> None:
        """The record of a meeting was refused because its words are others by now. A try ends
        with that where the words that were handed out are others as well: the record of who is at
        work on it was the one, or will be refused in the same way."""
        with self._store.transaction() as db:
            meeting = self._store._one("SELECT * FROM meetings WHERE job = ? AND id = ?",
                                       (job, identifier))
            for row in self._open(db, job, identifier):
                if meeting is None or self._store.heard.up_to(meeting, row["wording"]) is None:
                    db.execute("UPDATE handouts SET began = NULL WHERE id = ?", (row["id"],))

    def gone(self, db: sqlite3.Connection, job: str, identifier: str,
             left: dict | None = None) -> None:
        """A meeting is none any more in the transaction `db`, or what is left of it, `left`, ends
        earlier. Its handout ends where the words that were handed out are not its own any more.
        One that was given up before stays: that counts as a message."""
        for row in self._open(db, job, identifier):
            if (row["how"] is None or self._at_work(row)) and (
                    left is None or self._store.heard.up_to(left, row["wording"]) is None):
                db.execute("UPDATE handouts SET began = NULL, ended = ?, how = 'gone' "
                           "WHERE id = ?", (self._store.clock(), row["id"]))

    # A deletion

    def being_written(self, db: sqlite3.Connection, job: str, meetings: list[dict],
                      left: list[dict], gone: list[dict]) -> list[dict]:
        """The records of these `meetings` that somebody can be writing and that will be refused
        once the recordings `gone` are deleted, each as `from` and `to` by which everybody is told
        of its meeting. `left` is the meetings that are found in the sound which stays.

        The message of such a run can still go out: the program that sends it asks nobody."""
        found = []
        for meeting in meetings:
            stays = next((one for one in left if (one["client"], one["start"])
                          == (meeting["client"], meeting["start"])), None)
            names = {row["name"] for row in gone if row["client"] == meeting["client"]}
            for row in filter(self._at_work, self._open(db, job, meeting["id"])):
                if stays is None or self._store.heard.up_to(
                        {**meeting, "end": stays["end"]}, row["wording"], names) is None:
                    lasted = self._lasted(meeting)
                    found.append({"from": lasted["first"], "to": lasted["last"]})
        return found

    def deleted(self, db: sqlite3.Connection, job: str, meetings: list[dict],
                left: list[dict]) -> None:
        """Recordings of these `meetings` are deleted in the transaction `db`, and `left` is the
        meetings that are found in the sound which stays.

        The handouts go of which no meeting is left, and those that count as no message. The others
        stay for what is left, each with as much of its stretch. One that goes on ends, and a
        meeting that is left and has none gets one that has ended. The person deleted a part, so
        the rest is not told. These two reach up to this moment, so that what is said from now on
        can still bring the message about the whole meeting."""
        now = self._store.clock()
        for row in db.execute('SELECT *, first AS start, last AS "end" FROM handouts '
                              "WHERE job = ?", (job,)).fetchall():
            its = [meeting for meeting in meetings if _share(row, meeting)]
            rest = [one for one in left if any(_share(one, meeting) for meeting in its)]
            if its and (not rest or row["how"] == "gone"):
                db.execute("DELETE FROM handouts WHERE id = ?", (row["id"],))
            elif its:
                ends = row["how"] is None or self._at_work(row)
                first, last = _within(rest, row["first"], now if ends else row["last"])
                db.execute("UPDATE handouts SET first = ?, last = ?, began = NULL, ended = ?, "
                           "how = ? WHERE id = ?",
                           (first, last, now if ends else row["ended"],
                            "deleted" if ends else row["how"], row["id"]))
        for one in left:
            was = next((meeting for meeting in meetings if _share(one, meeting)), None)
            if was is not None and not self._told(db, one):
                db.execute("INSERT INTO handouts (job, client, meeting, first, last, tries, "
                           "ended, how) VALUES (?, ?, ?, ?, ?, 0, ?, 'deleted')",
                           (job, one["client"], was["id"], *_within([one], one["start"], now),
                            now))
