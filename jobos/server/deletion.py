"""Deleting a stretch: a person's word takes back what was recorded in it.

A deletion is of one job. It names pairings of the job, or the whole of it, and a stretch in
whole seconds: its first moment, and its last, which is no part of it any more. Whole recordings
go, of the picture and of the sound: every one of those pairings that may hold a moment of the
stretch (`jobos.ring.may_hold`). So what is removed usually begins earlier and ends later than
what was asked for. The owner is shown it first and confirms it, and nothing outside it goes.

With the recordings go the meetings in whose sound one of them was: their transcripts and,
unless the owner keeps them, the records that were written of them, also one that was written
while the meeting had another beginning or another end. Those meetings are looked for again in
the sound that is left, and one that is still found has a transcript of the words that are left.
Meetings of other times are not touched.

The statements go whose words were heard in one of the recordings (`statements.gone_with`), unless
the owner keeps the records of the meetings.

What is left of such a meeting is not handed out to have its record written (`records.Records`).
Where an agent is writing one of words that go, the record is refused when it comes. Its message may
still arrive, and the plan and the answer say so.

The names of the work rest on the recordings of its time. The time goes that these recordings hold,
and with it every sentence that rests on it and every piece of work of which no time is left
(`work.gone_with`), also where the owner keeps the records of the meetings: nobody could check an
hour whose recording is gone.

A reply that an agent drafted for a colleague rests on such recordings, notes and statements. Where
one of them goes, the words of the reply go, and the task stays (`forgetting.gone_with`).

Which windows were in front goes too: in the stretch, in the time of the recordings that go, and in
the time `around` the stretch where no recording of the picture stays. So does the week of a
calendar that an agent read from a picture of that time (`calendar_weeks`). What an agent prepared
for a meeting goes where it was made since that time began: it can hold words of it
(`preparations`).

The words that were read on the screens and those that were heard in the sound go with the rows of
their recordings. Where one of these recordings is being read, the process that reads it is ended,
and the pictures that it was given go (`text_pass.Pass.forget`). Where one is being heard, that
process is ended, and its copy of the sound goes (`transcribe.Maker.give_up`).

A download that is made from one of these recordings goes whole, with its files, whether it is
ready, waits or is being built (`jobos.server.downloads`): nothing can be cut out of a file that is
joined. The person can ask for the rest of its stretch again.

Last go the pictures that were made of these recordings and lie outside of the archive: those
that the job's agent looked at, where it has the server's account and temporary directory, the
one that `jobos setup` showed, and what a server that was killed had made to be played.

The records keep three things of a deletion:

- **the entry** (`deletions`): what was asked for, by whom and when, what each pairing lost,
  what was counted, and whether the deletion is done;
- **the work that is left** (`deletion_work`): a line for each thing that has to be removed or
  done. The lines are written in the transaction that takes the rows of the recordings out of
  the records, and a line goes when its thing is seen to be gone. A server that was ended in
  the middle goes on by them. It could not go by the rows, which are gone by then;
- **the names of the removed recordings** (`deleted`), for good. A name says a track and a
  second, and nothing else of a recording stays.

A delivery is turned away (`turned_away`) where it brings one of those names again, and where the
recording that it describes may hold a moment of a stretch that was deleted. So a computer that
was away and delivers later brings nothing back, and neither does one that sends everything
again.

Three locks keep other work from writing down something of the stretch meanwhile. The rows go in
one transaction, and `Store.record_segment` asks in its own whether the delivery is turned away.
The lock of the pass for meetings (`meetings.Pass.lock`) is held from before the rows go until
the transcripts are gone. And the files of a name go under the archive's lock for that name
(`Archive.locked`), which a request that delivers it holds from its first look until the file is
in its place.
"""

from __future__ import annotations

import bisect
import json
import logging
import os
import re
import sqlite3
import stat
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable

from jobos import files, ring
from jobos.hermes_plugin.tools import pictures_dir
from jobos.server import (clock, forgetting, front, meetings, play, statements, text_pass, timeline,
                          work)
from jobos.server.archive import Archive
from jobos.server.downloads import Downloads
from jobos.server.store import Client, Store, StoreError

CLIENT_HOURS = 24
"""How many hours back a recorded computer may have its recordings deleted where the setting
`client_delete_hours` does not say it."""

AHEAD_SECONDS = 300
"""How far past the server's clock a stretch may end. A recorded computer names its recordings by
its own clock and asks by it for the time up to now, and that clock can be ahead of the
server's."""

GRACE_SECONDS = 600
"""How much further back than the hours a stretch of a recorded computer may begin. The computer
reckons it from the moment at which a person asks, and by the server's clock more time has passed
when the request arrives: the command can have waited for the recorder, the request was on its way,
and the computer's clock can be behind. So a person who asks for exactly the hours gets them."""

EVERY = 3600.0
"""Seconds from one attempt to finish what is not finished to the next."""

PATIENCE = 60.0
"""For how many seconds in all a deletion waits for recordings that a computer is delivering at that
moment. A computer can take as long as it likes for that. What is left then stays among the work of
the deletion, and what arrives of it is turned away once it has come."""

GROUP = 100
"""How many lines of the work are struck in one transaction, each of which waits for the disk. A
line that was done and is not struck when the server ends is done again, and finds nothing."""

REMOVED = {
    "segments": "the rows of the removed recordings go",
    "sound": "what was measured of a removed recording of the sound goes with it",
    "screen_text": "the words that were read from a removed recording go with its row, by the "
                   "records themselves",
    "heard": "the words that were heard in a removed recording go with its row, as `screen_text`",
    "meetings": "those that were heard in a removed recording are looked for again in the sound "
                "that is left",
    "notes": "the records of those meetings go unless the owner keeps them or nobody spoke in what "
             "is removed, and the record of a day where the owner names it; facts, documents and "
             "the brief are kept",
    "statements": "those go whose words were heard in a removed recording, unless the owner keeps "
                  "the records of the meetings; those for a day or from a document are kept",
    "statement_changes": "they go with their statement",
    "statement_readings": "that a meeting was read goes where no meeting is left in its time",
    "handouts": "those of a meeting of which none is left go; those of one that is left have the "
                "times of its words, and none of the words",
    "downloads": "a download that is made from a removed recording goes whole, with its files",
    "download_recordings": "as `downloads`",
    "work": "a piece of work goes with its last minute, and with it its title",
    "work_times": "the minutes of a removed recording go, and what is left of their stretch stays",
    "work_sentences": "a sentence goes where a minute goes on which it rests",
    "draft_sources": "those that lie in a removed recording go, or whose note or statement goes, "
                     "with all that the same reply rests on",
    "drafts": "the words go of those that rest on what is removed; that there was one stays",
    "tasks": "what was said of a task goes with the words of its reply; the task stays, with the "
             "message of the colleague, and that of a promise is closed with its statement, whose "
             "words it has nowhere else",
    "autopilot_turns": "what an agent and the person said in the turns at a task goes with what "
                       "was said of the task; that there were turns stays",
    "workstreams": "the title and the sentence of a workstream go with the words of the last task "
                   "that was ever in it, because they were made from those; its chat stays",
    "workstream_moves": "why a task belongs where it is goes with what was said of the task; where "
                        "it is stays",
    "autopilot_tasks": "why an agent could do a task or not, in the words of a look, goes with "
                       "what was said of the task; whether it could stays",
    "front": "which windows were in front in the time of the removed recordings goes with them",
    "calls": "that there was a call in the stretch or in the time of a removed recording goes",
    "touches": "when nobody touched the computer goes with the windows of that time",
    "calendar_weeks": "the week that was read from a picture of that time goes, with its meetings",
    "calendar_failures": "why such a picture gave no week goes as well",
    "preparations": "what was prepared for a meeting since then goes with its note, because it can "
                    "hold words of that time",
    "bot_words": "the words of every message that the job's bot is still to send go, but for those "
                 "on whether it records: nobody can say what they were made of",
}
"""The tables of the records that lose what they hold of a deleted stretch, each with what goes."""

KEPT = {
    "meta": "the form of the records, how many deliveries there were, when an agent last asked for "
            "work, how the reading of the screens stands, which holds no word that was read, "
            "what the person set for the tasks that their agent works, why none of them begins, "
            "and when a calendar was last read by itself",
    "jobs": "a job is not made of its recordings",
    "clients": "who is paired; the last report of a computer counts what its ring holds and says "
               "when its last call was, and the next one replaces it",
    "pairings": "digests of the codes that computers were paired with",
    "conversations": "what was read of the person's chats, which is not made of recordings",
    "messages": "as `conversations`",
    "readers": "how the readers of the chats are doing",
    "reader_events": "as `readers`",
    "reader_since": "as `readers`",
    "looks": "when an agent looked at a chat and what came of it, in numbers and times",
    "autopilot_chats": "in which folder an agent works its tasks, and by which name Hermes keeps "
                       "the chat, which has the number of a task or of a workstream and no word",
    "autopilot_log": "when a task was given to an agent and why, in words of JobOS alone",
    "autopilot_times": "at which later time a task is given to an agent, and by whose clock",
    "autopilot_adds": "to which task the message of another one was added",
    "autopilot_left": "of which task another one is left over; its words stand in the task, and go "
                      "with those of the other one",
    "told_again": "which reply and which question were named to the person once more, and when",
    "autopilot_series": "what the person has their agent do again and again, in the words that "
                        "they typed, and when",
    "changes": "what was changed on the page or by a command, by its name; it holds nothing of a "
               "recording",
    "deletions": "what was deleted, when and at whose word",
    "deletion_work": "what a deletion has left to do; none of it stays when it is done",
    "deleted": "the names of the removed recordings, which turn a later delivery away",
    "job_settings": "what the person set for the job; it is not made of recordings",
    "variables": "what the person keeps for the job's tools; it is not made of recordings",
    "usage": "how many tokens the agent's models took and when, which holds no word of a "
             "recording or of a chat",
    "reads": "which time an agent read, and when; that it was read stays true when it is gone, and "
             "no line holds anything of what was read",
    "bots": "which bot in Telegram the job has",
    "bot_people": "who may use the bot, and as what",
    "bot_strangers": "who wrote to the bot and has no role in it",
    "bot_messages": "that the bot had something to say, by its kind and a key, without the words",
    "bot_sent": "who has got a message that others are still to get",
    "bot_asked": "to whom the bot put a question, and about which thing, without the words",
    "bot_work": "for whom the bot is at something, without what that is",
    "bot_switches": "which kinds of message the bot sends",
    "bot_outages": "since when a computer records nothing, and no recording",
    "bot_chats": "who has the chat of a meeting open, and when that began, without a word of it",
}
"""The tables that a deletion leaves alone, each with why. A table that stands in neither list fails
a test (`tests/test_care_records_tables.py`): whoever adds one that is filled from recordings has to
have a deletion remove what it holds."""

_REQUEST = re.compile(r"[0-9a-f]{32}")

_PICTURE = re.compile(r"[A-Za-z0-9_-]+-([0-9]+)\.jpg")
"""How the agent's plugin names a picture: the computer, and the moment that was asked for."""

log = logging.getLogger("jobos.server")


class DeletionError(Exception):
    """A deletion that is refused. `code` is a stable word for the caller, `status` the status
    of the answer, and `more` what the answer holds beside the two."""

    def __init__(self, code: str, message: str, status: int = 400, **more: Any):
        super().__init__(message)
        self.code = code
        self.status = status
        self.more = more


def turned_away(store: Store, job: str, client: str, name: str, start: int,
                ended: int | None) -> bool:
    """Whether a deletion of the job turns away the delivery of the segment `name`, which began
    at `start`, by the pairing `client`. `ended` is the end that the delivery reports, None where
    it reports none that can be true.

    It does where a deletion removed the segment of that name, whatever end is reported for it
    now, and where one that covers the pairing was asked for a stretch of which the segment, as
    it is described, may hold a moment. A segment that ended before the stretch is taken.
    """
    made, same = _covering(store, job, client)
    return bool(made) and (store.deleted(same, name) or any(
        ring.may_hold(start, ended, one["first"], one["last"]) for one in made))


def let_go(store: Store, client: str, start: int, ended: int | None) -> None:
    """Take out of the log which windows of the pairing `client` were in front in the time of a
    recording that is turned away, which is described as for `turned_away`, and with them what was
    read of a calendar then. The log can have come before it, and before the deletion."""
    with store.transaction() as db:
        gone = sum(kept.take_out(db, client, *_held(start, ended))
                   for kept in (store.front, store.calendar))
    if gone:
        store.settle()


def around(first: int, last: int) -> tuple[int, int]:
    """From when to when a recording can reach that goes with the stretch from `first` up to `last`,
    because it may hold a moment of it (`ring.may_hold`): from the beginning of the earliest period
    to the last second that one of the latest period may hold.

    Such a recording goes whole, also where the server has not got it. It is turned away when it
    comes. Or it never comes, because it was deleted on the computer that recorded it, and that
    computer names the stretch alone."""
    return ((first - ring.LATE_SECONDS - 1) // ring.PERIOD * ring.PERIOD,
            _held(last - 1, None)[1])


def passed_over(store: Store, client: str) -> Callable[[float], list[tuple[int, int]]]:
    """A function that gives for a file of the log of the windows, by the moment at which the
    pairing `client` began it, the times of which nothing is taken of it: what lies `around` each
    stretch that a person had deleted of its computer.

    Nothing in the records says which recordings of that time were turned away, and which ones the
    computer itself has removed. So this can pass over some minutes whose recordings stay. It does
    not for a file that was begun once the computer itself had asked for the deletion: that closes
    its files before it asks, so the new ones have nothing of a recording that went. Its clock and
    the one here can differ, so up to `ring.LATE_SECONDS` before that count as after it."""
    made, _ = _covering(store, store.client(client).job, client)

    def spans(begun: float) -> list[tuple[int, int]]:
        return [around(one["first"], one["last"]) for one in made
                if one["asked_by"] is None
                or begun < max(one["last"], one["asked_at"] - ring.LATE_SECONDS)]

    return spans


def taken(store: Store, client: str) -> list[tuple[int, int]]:
    """From when up to when each deletion took what there was of the pairing `client`."""
    made, _ = _covering(store, store.client(client).job, client)
    return [_taken(one["first"], one["last"], one["removed"], client) for one in made]


def _taken(first: int, last: int, removed: dict[str, list[int]],
           client: str) -> tuple[int, int]:
    """The stretch from `first` up to `last`, and to both sides as far as the recordings reached
    that the pairing `client` lost with it (`_removed`)."""
    begins, ends = removed.get(client, (first, last - 1))
    return min(begins, first), max(ends + 1, last)      # one holds the second in which it ended


def _covering(store: Store, job: str, client: str) -> tuple[list[dict], set[str]]:
    """The deletions of the job that cover the computer of the pairing `client`, and every pairing
    of that computer.

    Pairings are judged by their computer, as `timeline.computers` groups them. A computer that was
    paired anew is covered by a deletion that names its earlier pairing, and a deletion of the whole
    job covers every computer, also one that was paired afterward.
    """
    made = store.deletions(job)
    if not made:
        return [], set()
    stands = timeline.computers(store.clients())
    same = {pairing for pairing, computer in stands.items() if computer == stands[client]}
    return [one for one in made
            if one["clients"] is None or not same.isdisjoint(one["clients"])], same


def _held(start: int, ended: int | None) -> tuple[int, int]:
    """From when up to when a recording may hold a moment, by the rule of `ring.may_hold`: the
    second in which it ended is one that it holds."""
    return start, (ring.period_end(start) + ring.LATE_SECONDS if ended is None else ended) + 1


def listed(store: Store, job: str) -> list[dict]:
    """Every deletion of the job, the newest first, as the owner is given it: what was asked for,
    by whom (`asked_by` is a pairing, or None for the owner) and when, what was removed, and
    `left`, what still has to be done of one that is not `done`."""
    store.job(job)
    return [{"number": made["number"], "state": made["state"], "from": made["first"],
             "to": made["last"], "clients": made["clients"], "keep_notes": made["keep_notes"],
             "day_notes": made["day_notes"], "asked_by": made["asked_by"],
             "asked_at": made["asked_at"], "done_at": made["done_at"], **_answer(made),
             "left": [{key: line[key] for key in ("kind", "client", "what")}
                      for line in store.deletion_work(made["number"])]}
            for made in store.deletions(job)]


def copies(records: Path) -> list[str]:
    """The files beside the records that are named after them and are not SQLite's own: copies
    that somebody made. A deletion does not reach them, and they hold the rows of all that was
    there when they were made."""
    own = {records.name + end for end in ("", "-wal", "-shm", "-journal")}
    return sorted(str(path) for path in records.parent.glob(f"{records.name}*")
                  if path.name not in own and path.is_file())


def _answer(made: dict) -> dict:
    """What the one who asked is told of a deletion, from its entry: numbers and times alone.
    `statements`, `work`, how many pieces of work lost time, and `replies`, how many replies lost
    their words, are each None for a deletion from before there were any."""
    return {"number": made["number"], "removed": _whole(made["removed"]),
            **{key: made[key] for key in ("recordings", "bytes", "meetings", "notes", "statements",
                                          "downloads", "work", "replies", "unfinished")}}


def _removed(rows: list[dict]) -> dict[str, list[int]]:
    """What each pairing loses with these recordings: from the start of its first one to the end of
    the last. One whose end is not known counts to the end of its period, as it does in the
    timeline."""
    found: dict[str, list[int]] = {}
    for row in rows:
        end = ring.period_end(row["start"]) if row["ended"] is None else row["ended"]
        first, last = found.get(row["client"], (row["start"], end))
        found[row["client"]] = [min(first, row["start"]), max(last, end)]
    return found


def _in_front(there: list[dict], rows: list[dict], covered: Iterable[str], begins: int,
              ends: int) -> list[tuple[str, float, float]]:
    """The times for which the log of the windows goes with a stretch, each behind its pairing, for
    the pairings that are `covered`. `begins` and `ends` are those `around` it, `there` the
    recordings of that time, and `rows` those that go.

    Around the stretch a window stays only with a recording of the picture that stays, because that
    shows the same title. One of the sound does not keep it: the sound comes to the server before
    the picture, and a computer that deletes a stretch removes by itself a picture that it has not
    sent yet. So the sound can be all that is here of a time whose picture was deleted. Each of the
    recordings that go takes everything that was in front in its time, also one of the picture."""
    pictures, found = [row for row in there if row["track"] == ring.VIDEO], []
    for client in covered:
        shown, goes = ([_held(row["start"], row["ended"]) for row in of if row["client"] == client]
                       for of in (pictures, rows))
        found += [(client, *span) for span in (*front.without(begins, ends, shown),
                                               *dict.fromkeys(goes))]
    return found


def _whole(removed: dict[str, list[int]]) -> dict | None:
    """From the start of the first recording that went, of whichever pairing, to the end of the
    last; None where none did."""
    if not removed:
        return None
    return {"from": min(first for first, _ in removed.values()),
            "to": max(last for _, last in removed.values())}


def _is_moment(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _are_texts(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _bad(message: str) -> DeletionError:
    return DeletionError("bad_request", message)


def _takes(body: dict, keys: tuple[str, ...]) -> None:
    """Refuse a request with a key that is none of `keys`. A key that is spelled wrong could
    otherwise widen what is deleted, as one that was to name a computer."""
    for key in body:
        if key not in keys:
            raise _bad(f"a request to delete has no key {key}: it takes {', '.join(keys)}")


@dataclass(frozen=True, kw_only=True)
class _Plan:
    """What a deletion removes, by the records as they are."""

    read: dict
    """How often agents were given something of the time that goes (`reads.Reads.of`). A deletion
    does not reach that any more."""

    clients: list[Client]
    """The pairings that it names, or of the whole job those that lose a recording."""

    rows: list[dict]
    """The recordings that go, as rows of `segments`, the oldest first."""

    meetings: list[dict]
    """The meetings in whose sound one of them is, as the records have them, each with what
    `becomes` of it: `changed`, or `removed` where the sound that is left shows none that begins
    when it began, and as it is `told` (`meetings.told`). One that may still be going on is among
    them, and is judged again as any other."""

    judged: dict[str, tuple[int, int]]
    """For each pairing with such a meeting the two moments between which its meetings are
    looked for again (`meetings.Pass.judge`)."""

    notes: list[dict]
    """The records of those meetings that go, each with whether it is `unsure` that it was written
    from one of these recordings (`Deletions._was_heard`), and with the time of the meeting that it
    is `of` (`_time_of`), None where the records do not have that meeting any more."""

    stay: list[tuple[str, str]]
    """The records of those meetings that hold nothing of these recordings and stay
    (`Deletions._outlives`), each with the sound of what is left of its meeting."""

    day_notes: list[dict]
    """The records of the days that the stretch lies in, and of those around it that can hold some
    of it as well (`Deletions._days`): each with whether it `goes`, and whether it is one `near`
    the stretch alone."""

    stated: dict
    """The statements that go, and that a meeting was read for them (`statements.gone_with`)."""

    downloads: list[dict]
    """The downloads that are made from one of the recordings, in the order in which they were asked
    for. One that is being removed already is among them: the deletion is not done before its last
    file is gone."""

    worked: dict
    """What the pieces of work lose (`work.gone_with`)."""

    replied: dict
    """The replies that lose their words, those that name nothing, and the promises that leave the
    list of tasks (`forgetting.gone_with`)."""

    in_front: list[tuple[str, float, float]]
    """The times for which the log of the windows goes, each behind its pairing (`_in_front`)."""

    windows: int
    """How many windows, and times in which nobody touched the computer, that log loses."""

    calendars: list[str]
    """The weeks, each by its Monday, that were read from a picture of one of these times."""

    preparations: list[dict]
    """What was prepared for a meeting since that time began, each with its `id` and `title`."""

    with_words: int
    """Of how many of the recordings words on the screen were read, which go with them."""

    copies: list[str]

    so_far: list[str]
    """Those of the `meetings` that may still be going on and of which words were heard in one of
    these recordings. Their words are there before anybody is given a transcript of them, and go."""

    left: list[dict]
    """The meetings that are found in the sound which stays, in the time of the others."""

    being_written: list[dict]
    """The records that an agent can be writing of words that go
    (`records.Records.being_written`)."""

    @property
    def removed(self) -> dict[str, list[int]]:
        """What each pairing loses (`_removed`)."""
        return _removed(self.rows)

    @property
    def reach(self) -> tuple[int, int] | None:
        """From the start of the first recording that goes to the last moment that one of them
        may hold; None where none goes."""
        if not self.rows:
            return None
        return (min(row["start"] for row in self.rows),
                max(ring.period_end(row["start"]) + ring.LATE_SECONDS if row["ended"] is None
                    else row["ended"] for row in self.rows))

    @property
    def told(self) -> list[dict]:
        """Those of the meetings that the owner is told of. One that may still be going on is not:
        nobody who did not ask for such meetings has been given it. That its words go is said by
        itself (`so_far`)."""
        return [meeting for meeting in self.meetings if not meeting["open"]]

    @property
    def taken(self) -> list[dict]:
        """Those of the downloads that go because of this deletion, and not by an earlier word."""
        return [one for one in self.downloads if one["state"] != "removing"]

    def counted(self) -> dict:
        gone = [note for note in self.day_notes if note["goes"]]
        return {"recordings": len(self.rows), "bytes": _bytes(self.rows),
                "meetings": len(self.told), "notes": len(self.notes) + len(gone),
                "statements": len(self.stated["statements"]), "downloads": len(self.taken),
                "work": sum(bool(piece["days"]) for piece in self.worked["pieces"]),
                "replies": self.replied["replies"]}

    def shown(self) -> dict:
        """The plan as the owner is given it."""
        removed, clients = self.removed, []
        for client in self.clients:
            rows = [row for row in self.rows if row["client"] == client.id]
            clients.append({
                "id": client.id, "name": client.name,
                "removed": _whole({client.id: removed[client.id]} if rows else {}),
                "recordings": len(rows), "bytes": _bytes(rows),
                "without_end": sum(row["ended"] is None for row in rows)})
        return {"read": self.read, "clients": clients,
                "meetings": [{**{key: meeting["told"][key] for key in (
                    "id", "client", "start", "end", "began", "ended")},
                              "becomes": meeting["becomes"]} for meeting in self.told],
                "notes": [{**{key: note[key] for key in ("id", "title", "meeting")},
                           **(note["of"] or {}), **({"unsure": True} if note["unsure"] else {})}
                          for note in self.notes],
                "day_notes": [{**{key: note[key] for key in ("id", "title", "day", "goes")},
                               **({"near": True} if note["near"] else {})}
                              for note in self.day_notes],
                "statements": self.stated["statements"],
                "downloads": [{"number": one["number"], "from": one["first"], "to": one["last"]}
                              for one in self.taken],
                "work": {key: self.worked[key] for key in ("pieces", "minutes", "sentences")},
                "replies": {key: self.replied[key]
                            for key in ("each", "of", "tasks", "unnamed", "unnamed_tasks")},
                "promises": self.replied["promises"], "windows": self.windows,
                "calendars": self.calendars, "preparations": self.preparations,
                "with_words": self.with_words, "so_far": self.so_far,
                "copies": self.copies}


def _bytes(rows: list[dict]) -> int:
    """What the archive holds of these recordings. A picture recording whose file went because of
    its age holds nothing any more."""
    return sum(row["bytes"] for row in rows if row["pruned_at"] is None)


class Deletions:
    """What the running server deletes at a person's word.

    `watch` is the server's pass for meetings, with what makes the transcripts, `state` the
    directory where `jobos setup` leaves its picture, and `hours` for how long back a recorded
    computer may ask (0: not at all). `reader` is the pass that has the words on the screens read,
    None where none does.
    """

    def __init__(self, store: Store, archive: Archive, watch: meetings.Pass, state: Path,
                 hours: int = CLIENT_HOURS, clock: Callable[[], float] = time.time,
                 reader: text_pass.Pass | None = None):
        self.store = store
        self.archive = archive
        self.watch = watch
        self.state = state
        self.hours = hours
        self.clock = clock
        self.reader = reader
        self.downloads = Downloads(store, archive)
        # The numbers of the deletions whose work the thread of their request has. `_looking` is
        # held for a look at this alone.
        self._at_work: set[int] = set()
        self._looking = threading.Lock()

    # What is asked

    def by_client(self, client: Client, body: dict) -> dict:
        """`POST /v1/delete`: a recorded computer has what its own pairing delivered of a stretch
        deleted. The records of its meetings go as well where they can hold a word of it, and the
        record of a day never does: that one is of the whole job.

        `id` is the request's own. One that this pairing has used gets the answer of that
        deletion and deletes nothing: the first answer can have been lost on its way. With `dry`
        in its place nothing is deleted, and the answer says what would be (`_beforehand`).
        """
        dry, made = "dry" in body, None
        _takes(body, ("from", "to", "dry") if dry else ("id", "from", "to"))
        if dry and body["dry"] is not True:
            raise _bad("dry is true, and a request to delete leaves it out")
        if not dry:
            request = body.get("id")
            if not isinstance(request, str) or not _REQUEST.fullmatch(request):
                raise _bad("id is 32 hexadecimal digits in lower case, new ones for each deletion")
            made = self._asked_before(client, request)
        if made is None:
            if not self.hours:
                raise DeletionError("not_allowed", "on this server only the owner deletes "
                                                   "recordings", 403)
            first, last = self._stretch(body)
            if first < int(self.clock()) - self.hours * 3600 - GRACE_SECONDS:
                raise DeletionError(
                    "too_old", f"this stretch begins more than {self.hours} "
                    f"hour{'' if self.hours == 1 else 's'} ago by the server's clock, and what "
                    "is older is deleted by the server's owner, with `jobos server delete`", 403)
            if dry:
                return self._beforehand(client, first, last)
            made, plan = self._delete(client.job, first, last, [client.id], asked_by=client,
                                      request=request)
            return {**_answer(made), **_went_beside(plan), **_out_of_reach(plan),
                    **_being_written(plan), **_records_of(plan)}
        return _answer(made)

    def _beforehand(self, client: Client, first: int, last: int) -> dict:
        """What this computer would delete of the stretch, and what would stay, in numbers alone.
        `earlier` counts the recordings of it that the computer delivered under earlier pairings:
        only the owner deletes those."""
        plan = self._delete(client.job, first, last, [client.id], dry=True)[1]
        stands = timeline.computers(self.store.clients())
        others = [one for one, computer in stands.items()
                  if computer == stands[client.id] and one != client.id]
        left = self._delete(client.job, first, last, others, dry=True)[1].rows if others else []
        return {**_looked(plan), **_beside(plan), **_out_of_reach(plan), **_records_of(plan),
                **({"earlier": len(left)} if left else {})}

    def by_owner(self, job: str, body: dict) -> dict:
        """`POST /v1/owner/jobs/<job>/deletions`: the owner has a stretch of the job deleted, or
        with `dry` is told what that would remove.

        `clients` names pairings of the job; without it the whole job is meant. The records of
        meetings stay with `keep_notes`, and of the records of days those go that `day_notes`
        names and the plan does too. `within` is the stretch that the owner was shown and
        confirmed: where a recording outside it would go now, nothing is deleted and the answer
        is the error `changed` with the new plan.
        """
        self.store.job(job)
        _takes(body, ("from", "to", "clients", "keep_notes", "day_notes", "dry", "within"))
        first, last = self._stretch(body)
        clients = body.get("clients")
        if "clients" in body and (not _are_texts(clients) or not clients):
            raise _bad("clients is a list of identifiers of the job's clients, and is left out "
                       "for the whole job")
        keep_notes, dry = body.get("keep_notes", False), body.get("dry", False)
        if not isinstance(keep_notes, bool) or not isinstance(dry, bool):
            raise _bad("keep_notes and dry are true or false")
        day_notes, within = body.get("day_notes", []), body.get("within")
        if not _are_texts(day_notes):
            raise _bad("day_notes is a list of identifiers of notes")
        if not dry and not (isinstance(within, dict) and _is_moment(within.get("from"))
                            and _is_moment(within.get("to"))):
            raise _bad("within is the stretch that was confirmed, with from and to in whole "
                       "seconds since 1970; dry gives it")
        made, plan = self._delete(
            job, first, last, clients and list(dict.fromkeys(clients)), keep_notes, day_notes,
            dry=dry, within=None if dry else (within["from"], within["to"]))
        return _planned(plan) if dry else {**_answer(made), **_being_written(plan),
                                           "plan": plan.shown()}

    def _stretch(self, body: dict) -> tuple[int, int]:
        first, last = body.get("from"), body.get("to")
        if not _is_moment(first) or not _is_moment(last) or first >= last:
            raise DeletionError("bad_stretch", "a stretch is from and to, each in whole seconds "
                                               "since 1970, and from is before to")
        if last > self.clock() + AHEAD_SECONDS:
            raise DeletionError("bad_stretch", "only what was recorded is deleted, and this "
                                               "stretch ends in the future by the server's clock")
        return first, last

    def _asked_before(self, client: Client, request: str) -> dict | None:
        """The deletion that this pairing asked for with the identifier `request`."""
        return next((made for made in self.store.deletions(client.job)
                     if (made["asked_by"], made["request"]) == (client.id, request)), None)

    # What is done

    def _delete(self, job: str, first: int, last: int, clients: list[str] | None,
                keep_notes: bool = False, day_notes: list[str] | None = None,
                asked_by: Client | None = None, request: str | None = None, dry: bool = False,
                within: tuple[int, int] | None = None) -> tuple[dict | None, _Plan | None]:
        """Delete a stretch, or with `dry` look only at what that would remove. Returns the
        entry, None for a look, and the plan, None for a request that was made before.

        This thread has the work of the deletion until it is done or has failed, and `finish`
        leaves it alone for as long."""
        number = None
        try:
            with self.watch.lock:
                with self.store.transaction() as db:
                    made = self._asked_before(asked_by, request) if asked_by is not None else None
                    if made is not None:
                        return made, None       # its first request came at the same moment
                    plan = self._plan(db, job, first, last, clients, keep_notes, day_notes or [])
                    if dry:
                        return None, plan
                    goes = _whole(plan.removed)
                    if within is not None and goes is not None and not (
                            within[0] <= goes["from"] and goes["to"] <= within[1]):
                        raise DeletionError(
                            "changed", "more would go now than the stretch that was confirmed; "
                            "nothing is deleted", 409, **_planned(plan))
                    number = self._write_down(db, plan, job, first, last, clients, keep_notes,
                                              asked_by, request)
                with self._looking:
                    self._at_work.add(number)
                made = self._entry(number)
                log.info("deletion %d of %s, asked for by %s: %d recordings, %d bytes, "
                         "%d meetings, %d notes, %d statements, %d downloads, %d pieces of work, "
                         "%d replies",
                         number, job, asked_by.id if asked_by else "the owner", made["recordings"],
                         made["bytes"], made["meetings"], made["notes"], made["statements"],
                         made["downloads"], made["work"], made["replies"])
                self._do(made, _UNDER_THE_LOCK)
            self._do(made, _AFTER_IT)
            self._end(made)
        finally:
            with self._looking:
                self._at_work.discard(number)
        return self._entry(number), plan

    def _plan(self, db: sqlite3.Connection, job: str, first: int, last: int,
              named: list[str] | None, keep_notes: bool, day_notes: list[str]) -> _Plan:
        paired = {client.id: client for client in self.store.clients() if client.job == job}
        for one in named or ():
            if one not in paired:
                raise StoreError("no_client", f"the job {job} has no client {one}")
        # No segment reaches further from its start than the end of its period and those seconds.
        # Those around the stretch say which windows stay.
        begins, ends = around(first, last)
        there = self.store.segments(job, min(first - ring.PERIOD - ring.LATE_SECONDS,
                                             begins - front.REACH), ends)
        rows = [row for row in there if (named is None or row["client"] in named)
                and ring.may_hold(row["start"], row["ended"], first, last)]
        sound: dict[str, list[dict]] = {}
        for row in rows:
            if row["track"] == ring.AUDIO:
                sound.setdefault(row["client"], []).append(row)
        every, noted, judged, found = self.store.meetings(job, open=True), [], {}, []
        removed = _removed(rows)
        for client, gone in sound.items():
            starts = [row["start"] for row in gone]
            held = [meeting for meeting in every if meeting["client"] == client
                    and _begins_in(starts, meeting["start"], meeting["end"])]
            if not held:
                continue
            # Every one of them ends after the first of these recordings began and begins before
            # the last of them ends. What becomes of one is found in the same span: it can fall
            # into two, and the second then begins after the last recording that went. What is left
            # of one that had begun before the first can end right where that begins. If none had,
            # a meeting that ends there is another one, and is left alone.
            had_begun = any(meeting["start"] < starts[0] for meeting in held)
            span = starts[0] if had_begun else starts[0] + 1, max(one["end"] for one in held)
            left, _ = self.watch.look(client, *span, without={row["name"] for row in gone},
                                      gone=[_taken(first, last, removed, client)])
            still = {meeting["start"] for meeting in left}
            noted += [{**meeting, "becomes": "changed" if meeting["start"] in still else "removed",
                       "told": meetings.told(self.store, meeting)} for meeting in held]
            judged[client] = span
            found += [{**meeting, "client": client} for meeting in left]
        notes, stay, days = [], [], []
        theirs = {meeting["id"]: meeting for meeting in noted}
        known = {meeting["id"]: meeting for meeting in every}
        within, beside = self._days(job, first, last, [meeting["start"] for meeting in noted])
        for note in db.execute("SELECT id, title, meeting, input, wording, day, changed FROM notes "
                               "WHERE job = ? AND kind IN ('meeting', 'day') "
                               "ORDER BY day, meeting", (job,)):
            if note["day"] is not None:
                near = note["day"] in beside
                if near or any(begins <= note["day"] <= ends for begins, ends in within):
                    days.append({**dict(note), "goes": note["id"] in day_notes, "near": near})
            elif not keep_notes:
                its, meeting = known.get(note["meeting"]), theirs.get(note["meeting"])
                if meeting is None:
                    goes = (its is None or its["sound"] != note["input"]) \
                        and self._was_heard(note, sound)
                elif rest := self._outlives(note["wording"], meeting, found, sound,
                                            _taken(first, last, removed, meeting["client"])):
                    goes = False
                    stay.append((note["id"], rest["sound"]))
                else:
                    goes = True
                if goes is not False:
                    told = meeting["told"] if meeting else its and meetings.told(self.store, its)
                    notes.append({**dict(note), "unsure": goes is None,
                                  "of": told and _time_of(told)})
        stated = statements.gone_with(
            db, job, rows, [*found, *(one for one in every if one["id"] not in theirs)])
        if keep_notes:
            stated["statements"] = []
        being_written = self.store.records.being_written(db, job, noted, found, rows)
        made_from = {number for row in rows for number, in db.execute(
            "SELECT download FROM download_recordings WHERE client = ? AND name = ?",
            (row["client"], row["name"]))}
        downloads = [dict(one) for one in db.execute(
                         "SELECT number, first, last, state FROM downloads ORDER BY number")
                     if one["number"] in made_from]
        losing = {row["client"] for row in rows}
        goes = _whole(removed) or {"from": first, "to": last}
        in_front = _in_front(there, rows, paired if named is None else named, begins, ends)
        return _Plan(
            read=self.store.reads.of(job, goes["from"], goes["to"]),
            clients=[client for client in paired.values()
                     if client.id in (losing if named is None else named)],
            rows=rows, meetings=noted, judged=judged, notes=notes, stay=stay, day_notes=days,
            stated=stated,
            downloads=downloads, worked=work.gone_with(db, job, rows, clock.of(self.store, job)),
            replied=forgetting.gone_with(
                db, job, rows, [one["id"] for one in stated["statements"]],
                [note["id"] for note in notes] + [note["id"] for note in days if note["goes"]]),
            in_front=in_front, windows=len({(client, *one) for client, *span in in_front
                                            for one in self.store.front.would_go(db, client,
                                                                                 *span)}),
            calendars=sorted({week for client, *span in in_front
                              for week in self.store.calendar.would_go(db, client, *span)}),
            # The recorded computer names its recordings by a clock that can be ahead.
            preparations=[] if keep_notes else self.store.preparations.would_go(
                db, job, min(first, goes["from"]) - AHEAD_SECONDS),
            with_words=self.store.screen_text.with_words(db, rows),
            so_far=[meeting["id"] for meeting in noted if meeting["open"] and not {
                row["start"] for row in sound[meeting["client"]]}.isdisjoint(
                    self.store.heard.spoken(meeting, 0, 0))],
            copies=copies(self.store.path), left=found, being_written=being_written)

    def _days(self, job: str, first: int, last: int,
              began: list[int]) -> tuple[set[tuple[str, str]], set[str]]:
        """The days whose records can tell of a stretch, and of the meetings that `began` at these
        moments: those that all this lies in, each as a first and a last one, and those around
        them. A meeting stands in the record of the day on which it began.

        The record of a day has its date by the clock of the job, or by this computer's from before
        the job had a time zone. So both are asked. It can also be by the clock of another zone, if
        the job's was set, changed or cleared since the stretch began. Then the day before the first
        and the one after the last are named as well, and so they are where the two clocks give
        other days and where this computer does not know the one of the job."""
        by, own = clock.of(self.store, job), clock.by_zone(job, None)
        of_the_job, of_this_computer = (
            {(one.date(first), one.date(last - 1)), *((one.date(at), one.date(at)) for at in began)}
            for one in (by, own))
        within, around = of_the_job | of_this_computer, set()
        changed = self.store.job_settings.changed(job, "zone")
        if (of_the_job != of_this_computer or by.name and not by.known
                or changed is not None and changed > first):
            around = {min(begins for begins, _ in within) - timedelta(days=1),
                      max(ends for _, ends in within) + timedelta(days=1)}
        return {(str(begins), str(ends)) for begins, ends in within}, {str(day) for day in around}

    def _outlives(self, wording: str | None, meeting: dict, left: list[dict],
                  gone: dict[str, list[dict]], taken: tuple[int, int]) -> dict | None:
        """What is left of a `meeting` that loses recordings, where its record stays, and None where
        that goes with them. `wording` is what the record names as the words that it was written
        from, `left` the meetings that are found in the sound which stays, `gone` the recordings of
        the sound that go, by their pairing, and `taken` the stretch that its calls lose.

        A record goes with every recording that it can hold something of. So it stays where each of
        those that its meeting loses was made into words and nobody spoke in it, as in the period
        behind the last word, and where the words that the record names are those of the recordings
        that stay: one of the others can have been heard anew since. And the meeting has to keep
        its calls, because the record can have a part for each (`meetings.several`), also for one
        in which nothing was made out.

        Whatever cannot be told takes the record along: a recording that waits to be heard or that
        has failed, a record that names no words, and a meeting of which something else is left
        than the one that begins when it began."""
        rest = next((one for one in left if (one["client"], one["start"])
                     == (meeting["client"], meeting["start"])), None)
        if rest is None or wording is None:
            return None
        names = {row["name"] for row in gone[meeting["client"]]}
        if any(file["digest"] or not file["heard"] for file in self.store.heard.files(meeting)
               if file["name"] in names):
            return None
        after = {**meeting, "end": rest["end"]}
        if self.store.heard.up_to(after, wording, names) is None:
            return None
        told = meeting["told"]["began"], meeting["told"]["ended"]
        calls = meetings.several(self.store, meeting, *told)
        fewer = len(meetings.several(self.store, after, *told, gone=[taken])) < len(calls)
        return None if fewer else rest

    def _was_heard(self, note: sqlite3.Row, gone: dict[str, list[dict]]) -> bool | None:
        """Whether the record of a meeting was written from sound that goes, where the meeting is
        no longer the one that it was written of, and None where nothing tells it: the record goes
        as well then. Sound that came late, or another judgment of what silence holds, gives a
        meeting another beginning or another end, and makes one of two or two of one. `gone` is the
        recordings of the sound that go, by their pairing.

        The `input` of the record tells from which recordings it was written. They are looked for
        on both sides of the minute that the identifier of the meeting names: the meeting began
        then when it was found for the first time, and can have begun earlier or later by the time
        of the record (`Store.set_meetings`). The input tells nothing where one of them was
        replaced since or is gone, or another came between them. Then the record goes with
        everything that its meeting can have held (`meetings.at_most`) and that had begun when the
        record was written, by a clock that can be ahead.
        """
        began, whose = self.store.meeting_began(note["meeting"])
        unsure = False
        for client, rows in gone.items():
            if not client.startswith(whose) or not (
                    rows[0]["start"] < began + meetings.LONGEST
                    and began - meetings.LONGEST < rows[-1]["start"]):
                continue
            there = self.store.sound(client, began - meetings.LONGEST, began + meetings.LONGEST)
            for first in range(len(there)):
                if heard := meetings.made_of(note["input"], there[first:]):
                    return not {row["name"] for row in heard}.isdisjoint(
                        row["name"] for row in rows)
            since, until = meetings.at_most(there, began, note["changed"])
            until = min(until, note["changed"] + AHEAD_SECONDS)
            unsure = unsure or any(since <= row["start"] < until for row in rows)
        return None if unsure else False

    def _write_down(self, db: sqlite3.Connection, plan: _Plan, job: str, first: int, last: int,
                    clients: list[str] | None, keep_notes: bool, asked_by: Client | None,
                    request: str | None) -> int:
        """Write the entry, the work and the names, and take the rows out. Returns the number of
        the deletion."""
        now, counted = self.clock(), plan.counted()
        days = [note["id"] for note in plan.day_notes if note["goes"]]
        number = db.execute(
            "INSERT INTO deletions (job, clients, first, last, keep_notes, day_notes, asked_by, "
            "request, asked_at, state, removed, recordings, bytes, meetings, notes, statements, "
            "downloads, work, replies) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'started', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (job, json.dumps(clients) if clients is not None else None, first, last, keep_notes,
             json.dumps(days), asked_by.id if asked_by else None, request, now,
             json.dumps(plan.removed), counted["recordings"], counted["bytes"],
             counted["meetings"], counted["notes"], counted["statements"],
             counted["downloads"], counted["work"], counted["replies"])).lastrowid
        # Every pairing that the deletion covers has its directories looked through, also one
        # that had delivered nothing of the stretch that the records name.
        covered = clients if clients is not None else [
            client.id for client in self.store.clients() if client.job == job]
        left = [*([("child", None, None)] if any(row["track"] == ring.AUDIO
                                                 for row in plan.rows) else []),
                *(("meetings", client, json.dumps(span)) for client, span in plan.judged.items()),
                *(("transcript", meeting["client"], meeting["id"]) for meeting in plan.meetings),
                # Before the files go: Windows deletes none that a process has open, be it the one
                # that reads the screens or one that builds a download.
                *([("reading", None, None)] if plan.rows else []),
                *(("download", None, one["number"]) for one in plan.downloads),
                *(("recording", row["client"], row["name"]) for row in plan.rows),
                *(("rest", client, None) for client in covered),
                *([("pictures", None, json.dumps(plan.reach))] if plan.rows else [])]
        db.executemany("INSERT INTO deletion_work (deletion, kind, client, what) "
                       "VALUES (?, ?, ?, ?)", [(number, *line) for line in left])
        gone = [(row["client"], row["name"]) for row in plan.rows]
        db.executemany("INSERT OR IGNORE INTO deleted (client, name, deletion) VALUES (?, ?, ?)",
                       [(*one, number) for one in gone])
        for table in ("segments", "sound"):
            db.executemany(f"DELETE FROM {table} WHERE client = ? AND name = ?", gone)
        db.executemany("DELETE FROM notes WHERE job = ? AND id = ?",
                       [(job, note) for note in (*(one["id"] for one in plan.notes), *days)])
        # Every word that one of the others was written from is in the recordings that are left.
        db.executemany("UPDATE notes SET input = ? WHERE job = ? AND id = ?",
                       [(sound, job, note) for note, sound in plan.stay])
        statements.take_out(db, job, plan.stated)
        self.store.records.deleted(db, job, plan.meetings, plan.left)
        # A build sees this and ends, and no download can become ready any more.
        db.executemany("UPDATE downloads SET state = 'removing' WHERE number = ?",
                       [(one["number"],) for one in plan.downloads])
        work.take_out(db, job, plan.worked)
        forgetting.take_out(self.store, db, plan.replied, now)
        self.store.preparations.remove(db, job, [one["id"] for one in plan.preparations])
        for client, *span in plan.in_front:
            self.store.front.take_out(db, client, *span)
            self.store.calendar.take_out(db, client, *span)
        for client in covered:
            self.store.calls.take_out(db, client, *_taken(first, last, plan.removed, client))
        # From here on no transcript of these meetings is given to anybody, until each was looked
        # for again in the sound that is left (`_meetings`). Its row names the sound that was
        # there until then, and a record that was written from the removed words names that too.
        db.executemany("UPDATE meetings SET state = 'waiting', reason = NULL, changed_at = ? "
                       "WHERE job = ? AND id = ?",
                       [(now, job, meeting["id"]) for meeting in plan.meetings])
        return number

    def _entry(self, number: int) -> dict:
        return next(made for made in self.store.deletions() if made["number"] == number)

    def _do(self, made: dict, kinds: dict[str, Callable],
            stop: threading.Event | None = None) -> None:
        """Do what is left of a deletion of these `kinds`, line by line. A line whose thing is
        gone is struck; one whose thing could not be removed stays for the next attempt."""
        done, made = [], {**made, "until": time.monotonic() + PATIENCE}
        for line in self.store.deletion_work(made["number"]):
            if stop is not None and stop.is_set():
                break
            if line["kind"] in kinds and kinds[line["kind"]](
                    self, made, line["client"], line["what"]):
                done.append((line["id"], made["number"]))
            if len(done) == GROUP:
                self._strike(done)
                done = []
        self._strike(done)

    def _strike(self, lines: list[tuple[int, int]]) -> None:
        """Take lines out of the records, each by its own number and that of its deletion. The
        first alone does not tell a line: SQLite gives the numbers of removed rows out again."""
        if lines:
            with self.store.transaction() as db:
                db.executemany("DELETE FROM deletion_work WHERE id = ? AND deletion = ?", lines)

    def _end(self, made: dict) -> None:
        """Note that a deletion is done, once nothing is left of its work."""
        with self.store.transaction() as db:
            db.execute("UPDATE deletions SET state = 'done', done_at = ? WHERE number = ? "
                       "AND state = 'started' AND NOT EXISTS "
                       "(SELECT 1 FROM deletion_work WHERE deletion = number)",
                       (self.clock(), made["number"]))
        self.store.settle()     # the text of a record that went is in no file any more
        now = self._entry(made["number"])
        if now["state"] == "done":
            log.info("deletion %d of %s is done", now["number"], now["job"])
        else:
            log.warning("deletion %d of %s is not done: %d things are left, which the server "
                        "tries again within the hour", now["number"], now["job"],
                        now["unfinished"])

    def finish(self, stop: threading.Event | None = None) -> None:
        """Go on with every deletion that is not done, the oldest first. One that fails is
        logged and does not keep the others from it. One whose request is still at work on it
        is left to that. Nothing more is begun once `stop` is set."""
        for made in reversed(self.store.deletions()):
            if made["state"] == "done" or (stop is not None and stop.is_set()):
                continue
            try:
                with self.watch.lock:
                    # A request writes its deletion down and notes that it has the work under
                    # this lock, so this is not asked between the two.
                    with self._looking:
                        if made["number"] in self._at_work:
                            continue
                    self._do(made, _UNDER_THE_LOCK, stop)
                self._do(made, _AFTER_IT, stop)
                self._end(made)
            except Exception:
                log.exception("deletion %d of %s could not be finished; the server tries it "
                              "again", made["number"], made["job"])

    def run(self, stop: threading.Event, every: float = EVERY) -> None:
        """Try again every `every` seconds what is not finished, until `stop` is set. As it begins
        and then each time, the words go of the replies whose tasks were closed long ago."""
        while True:
            try:
                if went := forgetting.age(self.store, self.clock()):
                    log.info("the words of %d replies went, %d days after their tasks were closed",
                             went, forgetting.KEEP_DAYS)
            except Exception:
                log.exception("the words of the old replies could not be taken out; the server "
                              "tries it again")
            if stop.wait(every):
                return
            try:
                self.finish(stop)
            except Exception:
                log.exception("the deletions that are not finished could not be looked at; the "
                              "server tries it again")

    # The kinds of work. Each says whether its thing is gone, and is safe to do again.

    def _names(self, made: dict) -> set[tuple[str, str]]:
        """The recordings that the deletion removed, each as its pairing and its name."""
        with self.store.transaction() as db:
            return {(row["client"], row["name"]) for row in db.execute(
                "SELECT client, name FROM deleted WHERE deletion = ?", (made["number"],))}

    def _child(self, made: dict, _: Any, __: Any) -> bool:
        """The process that makes words of one of the removed recordings, and the copy that it was
        given. One that is at work on another recording goes on."""
        return self.watch.maker is None or self.watch.maker.give_up(self._names(made))

    def _meetings(self, made: dict, client: str, span: str) -> bool:
        first, until = json.loads(span)
        self.watch.judge(made["job"], client, first, until)
        # A meeting that is still found has the words of the recordings that are left, also where
        # nothing else of it changed.
        self.store.heard.work_out(client, first - 1, until)
        return True

    def _transcript(self, made: dict, client: str, meeting: str) -> bool:
        """The two files of a meeting. The maker writes them again from what is left."""
        return self.watch.maker.forget(made["job"], meeting)

    def _reading(self, made: dict, _: None, __: None) -> bool:
        """The process that reads the words on the screens, where it is at work on one of the
        removed recordings, and the pictures that it was given."""
        return self.reader is None or self.reader.forget(self._names(made))

    def _download(self, made: dict, _: None, number: str) -> bool:
        """A download that is made from one of the removed recordings, once its build has ended."""
        return self.downloads.removed(made["job"], int(number))

    def _alone(self, made: dict, client: str, name: str):
        """`Archive.locked`, waited for no longer than the deletion waits (`PATIENCE`)."""
        return self.archive.locked(client, name, max(0.0, made["until"] - time.monotonic()))

    def _recording(self, made: dict, client: str, name: str) -> bool:
        try:
            with self._alone(made, client, name):
                self.archive.remove(made["job"], client, name)
                self.archive.drop(client, name)
        except OSError as error:
            log.warning("%s of %s stays for now: it could not be deleted (%s)", name, client,
                        error)
            return False
        return True

    def _rest(self, made: dict, client: str, _: None) -> bool:
        """What the records do not name: the uploads that were not finished, a file that a server
        moved into the archive and ended before it had written the row, and what a request brings
        that had begun before the deletion. Nobody knows when a recording of these ended, so each
        goes that may reach the stretch, and its computer, which had no answer for it, sends it
        again.

        Of a recording that the records keep, the uploads of other bytes go: a longer form of it
        can hold the stretch. One of its own bytes is all that the server has of it where the
        move into the archive was cut off, and stays."""
        first, last = made["first"], made["last"]
        gone = True
        for name in self.archive.names(made["job"], client,
                                       max(0, first - ring.PERIOD - ring.LATE_SECONDS), last):
            if ring.may_hold(ring.parse_name(name)[1], None, first, last):
                try:
                    with self._alone(made, client, name):
                        kept = self.store.segment(client, name)
                        if kept is None:
                            gone = self._recording(made, client, name) and gone
                        else:
                            self.archive.drop(client, name, kept["sha256"])
                except OSError as error:
                    log.warning("an unfinished upload of %s of %s stays for now: it could not "
                                "be deleted (%s)", name, client, error)
                    gone = False
        return gone

    def _pictures(self, made: dict, _: None, reach: str) -> bool:
        """What was made of the removed recordings outside of the archive."""
        first, last = json.loads(reach)
        gone = play.left(made["job"], first, last)
        for look, given in ((_looked_at, self.clock()), (_shown_by_setup, self.state)):
            try:
                pictures, every_one = look(made["job"], first, last, given)
            except OSError as error:
                # That does not say that nothing is there, so the next look has to.
                log.warning("the pictures of deleted recordings could not be looked for: %s",
                            error)
                pictures, every_one = [], False
            gone = gone and every_one
            for path in pictures:
                try:
                    files.remove(path)
                except OSError as error:
                    log.warning("the picture %s stays for now: it could not be removed (%s)",
                                path, error)
                    gone = False
        return gone


WRITING_SECONDS = 60
"""For how long after its last change a picture that has no name yet is left to the agent's tool
that writes it."""


def _looked_at(job: str, first: int, last: int, now: float) -> tuple[list[Path], bool]:
    """The pictures of the job that an agent of this account looked at and that may show what was
    recorded between the two moments, whatever computer they are named after, with what a write
    of one that was cut off left. Returns them, and whether that is every one.

    The agent's tools remove the same ones before they next do their work (`_drop_deleted` in
    `jobos.hermes_plugin.tools`), which reaches them where the agent has another temporary
    directory or another account. A change of this rule is a change of that one:
    `tests/test_hermes_plugin_deleted.py` holds the two against each other.

    A picture is named after the moment that was asked for, and is of a recording that began up to
    `ring.LATE_SECONDS` later where none was being written then. Nothing is taken from a directory
    that is not this account's: others can write to the temporary directory, and one that they
    made first could lead to any place.

    The agent's tool writes a picture under a name that ends in `.tmp` and then gives it its own.
    One that it can still be writing is left to it, and is not among those that are returned: the
    next look finds it under either name.
    """
    where = pictures_dir() / job
    if os.name == "posix":
        for directory in (where.parent, where):
            try:
                found = os.lstat(directory)
            except (FileNotFoundError, NotADirectoryError):
                return [], True
            if not stat.S_ISDIR(found.st_mode) or found.st_uid != os.getuid():
                return [], True
    shown, every_one = [], True
    for path in _inside(where):
        named = _PICTURE.fullmatch(path.name)
        if path.suffix == ".tmp" and _is_being_written(path, now):
            every_one = False
        elif path.suffix == ".tmp" or (
                named and first - ring.LATE_SECONDS <= int(named[1]) <= last):
            shown.append(path)
    return shown, every_one


def _inside(directory: Path) -> list[Path]:
    """What lies in a directory, and nothing where there is no such directory. Every other error
    is raised: it does not say that nothing is there."""
    try:
        return [directory / name for name in os.listdir(directory)]
    except (FileNotFoundError, NotADirectoryError):
        return []


def _is_being_written(path: Path, now: float) -> bool:
    """Whether the agent's tool can still be writing a picture. It can where the system does not
    say when that changed last, as where the picture has got its own name since."""
    try:
        return now - os.lstat(path).st_mtime <= WRITING_SECONDS
    except OSError:
        return True


def _shown_by_setup(job: str, first: int, last: int, state: Path) -> tuple[list[Path], bool]:
    """The picture of the job's first recording that `jobos setup` left in the state directory,
    where that recording began between the two moments, with what a write of it that was cut off
    left beside it. Its name has the moment as this computer's clock showed it, and a clock that
    was set back shows some moments twice. Returns them, and that this is every one."""
    # Until a picture is whole, `files.write_atomic` has one more part behind its name.
    picture = re.compile(rf"{re.escape(job)}-([0-9]{{8}}T[0-9]{{6}})\.jpg(?:\.[^.]+\.tmp)?")
    shown = []
    for path in _inside(state):
        named = picture.fullmatch(path.name)
        if not named:
            continue        # of another job, whose name begins as this one, or no such picture
        try:
            began = datetime.strptime(named[1], "%Y%m%dT%H%M%S")
        except ValueError:
            continue        # there is no such moment
        if any(first <= began.replace(fold=fold).timestamp() <= last for fold in (0, 1)):
            shown.append(path)
    return shown, True


_UNDER_THE_LOCK = {"child": Deletions._child, "meetings": Deletions._meetings,
                   "transcript": Deletions._transcript}
"""The kinds of work that are done under the lock of the pass for meetings."""

_AFTER_IT = {"reading": Deletions._reading, "download": Deletions._download,
             "recording": Deletions._recording, "rest": Deletions._rest,
             "pictures": Deletions._pictures}
"""Those that are done after it was given back."""


def _planned(plan: _Plan) -> dict:
    """The answer to an owner's request that only looks, with the plan itself."""
    return {**_looked(plan), "plan": plan.shown()}


def _looked(plan: _Plan) -> dict:
    """The answer to a request that only looks: that of a deletion, with no number."""
    return {"number": None, "removed": _whole(plan.removed), **plan.counted(), "unfinished": 0,
            **_being_written(plan)}


def _beside(plan: _Plan) -> dict:
    """What a deletion takes beside what its entry counts, in numbers alone."""
    return {"windows": plan.windows, "promises": len(plan.replied["promises"]),
            "tasks": len(plan.replied["tasks"]), "with_words": plan.with_words,
            "calendars": len(plan.calendars), "preparations": len(plan.preparations),
            "so_far": len(plan.so_far)}


def _went_beside(plan: _Plan | None) -> dict:
    """The same in the first answer to a deletion, where there was any. Nothing to a request that
    was made before: these can be counted only while they are there."""
    return {} if plan is None else {
        what: number for what, number in _beside(plan).items() if number}


def _out_of_reach(plan: _Plan | None) -> dict:
    """What a recorded computer is told of that which its deletion does not reach, in numbers alone:
    of the job it learns no title and no name that it does not hold itself. `titles_left` counts
    the pieces of work that keep a title which was given for time that goes, and `read_by` the
    agents that have read some of that time. Nothing where there are none, and to a request that
    was made before: which titles they are can be seen only while that time is there."""
    if plan is None:
        return {}
    found = {"titles_left": sum(piece["rested"] and not piece["goes"]
                                for piece in plan.worked["pieces"]),
             "read_by": len(plan.read["agents"])}
    return {what: number for what, number in found.items() if number}


def _being_written(plan: _Plan | None) -> dict:
    """What an answer says of the records of meetings that are being written, whose messages may
    still arrive. Nothing where there are none, and to a request that was made before."""
    return {"being_written": plan.being_written} if plan and plan.being_written else {}


def _records_of(plan: _Plan | None) -> dict:
    """What a recorded computer is told of the records of meetings that go: `records_of`, the time
    of the meeting of each. Nothing where none goes, to a request that was made before, and where
    one is of a meeting that the records do not have any more: the number says it alone then."""
    of = [note["of"] for note in plan.notes] if plan else []
    return {"records_of": of} if of and all(of) else {}


def _time_of(told: dict) -> dict:
    """From when to when a meeting was, by which everybody is told of it (`meetings.told`)."""
    return {"from": told["began"], "to": meetings.until(told["began"], told["ended"])}


def _begins_in(starts: list[int], first: int, last: int) -> bool:
    """Whether one of `starts`, which are in order, is from `first` on and before `last`."""
    at = bisect.bisect_left(starts, first)
    return at < len(starts) and starts[at] < last


def start(deletions: Deletions, stop: threading.Event, every: float = EVERY) -> threading.Thread:
    """Run `Deletions.run` in a thread of its own. Returns the thread, which ends soon after
    `stop` is set and which the caller joins before it closes the records."""
    thread = threading.Thread(target=deletions.run, args=(stop, every), name="jobos-deletions",
                              daemon=True)
    thread.start()
    return thread
