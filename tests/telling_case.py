"""Records of a Tuesday on which colleagues ask the person something, for the tests of the messages
by which JobOS tells them of it (`jobos.server.telling`)."""

import calendar
import contextlib
import json
from types import SimpleNamespace
from unittest import mock

from jobos import ring
from jobos.server import clock, drafts, forgetting, rests, telling
from tests.replies_case import RepliesCase
from tests.test_server_tasks import CHAT, OTHER_CHAT, delivery, read

TUESDAY = calendar.timegm((2026, 3, 10, 0, 0, 0))
COUNT = ("Did the count of the north shelves include the returns? I have to tell the warehouse by "
         "noon.")
REPLY = "No, the returns are counted apart since Monday. The number without them is 1,204."


def at(time, days=0):
    """The moment of a time on the clock, so many days after the Tuesday."""
    hours, minutes = map(int, time.split(":"))
    return TUESDAY + 86400 * days + 3600 * hours + 60 * minutes


def message(moment, text, author="Ada Example", **more):
    """A message as a reader delivers it, sent at a moment."""
    sent = round(1000 * moment)
    return {"id": str(sent), "author": author, "sent": sent, "text": text, "quote": "",
            "files": [], "images": 0, "context": False, **more}


def thing(kind, moment, quote, **more):
    """What `rests.look_up` gives for a thing on which a reply rests."""
    return {**dict.fromkeys(drafts._SOURCE), "kind": kind, "at": moment, "quote": quote, **more}


MEETING = thing("meeting", at("10:24", -1), "returns are counted apart from Monday on", side="them")
SCREEN = thing("screen", at("16:05", -1), "1,204 without returns")


class TellingCase(RepliesCase):
    def setUp(self):
        super().setUp()
        self.client = self.store.pair(self.store.invite("acme"), "studio", "linux")[0].id
        self.clock.now = at("09:15")
        self.by = clock.of(self.store, "acme")

    def deliver(self, *messages, job="acme", **more):
        return self.tasks.file(job, "c_1", delivery(read(*messages, **more),
                                                    since=1000 * at("00:00", -30)))

    def asked(self, number, time, text=COUNT, author="Ada Example", days=0, job="acme", chat=CHAT,
              **more):
        """The task of a message that somebody wrote to the person alone, which gets this
        number."""
        with self.store.transaction() as db:
            db.execute("DELETE FROM sqlite_sequence WHERE name = 'tasks'")
            db.execute("INSERT INTO sqlite_sequence VALUES ('tasks', ?)", (number - 1,))
        self.deliver(message(at(time, days), text, author), job=job, chat=chat,
                     **{"title": author, **more})
        self.assertEqual(self.tasks.task(job, number)["message"], str(1000 * at(time, days)))
        return number

    @contextlib.contextmanager
    def finding(self, *things):
        """Have these things be found whatever a result says that it rests on, and none be gone.
        Each gets what the records ask of its kind and the test did not give."""
        needs = {"meeting": {"client": self.client, "until": at("00:00")},
                 "screen": {"client": self.client}, "note": {"note": "n_0123456789ab"},
                 "statement": {"statement": "s_0123456789ab"}, "chat": {}}
        found = [{**one, **{key: value for key, value in needs[one["kind"]].items()
                            if one[key] is None}} for one in things]
        with mock.patch.object(rests, "look_up", return_value=found), \
                mock.patch.object(forgetting, "gone", return_value=None):
            yield

    def settled(self, task, *others, resting=(), **more):
        """One result of these tasks, which rests on these things."""
        with self.finding(*resting):
            return self.settle(task, *others, rests_on=[{"from": "chat"}] * len(resting), **more)


LOOKS = """
CREATE TABLE IF NOT EXISTS looks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    job          TEXT NOT NULL,
    source       TEXT NOT NULL,
    conversation TEXT NOT NULL,
    tasks        TEXT NOT NULL,
    why          TEXT NOT NULL,
    asked_at     REAL NOT NULL,
    seen         TEXT NOT NULL DEFAULT '',
    went_on      INTEGER NOT NULL DEFAULT 0,
    tries        INTEGER NOT NULL DEFAULT 0,
    began        REAL,
    ended        REAL,
    how          TEXT,
    refused      TEXT NOT NULL DEFAULT '',
    told_at      REAL,
    told         TEXT,
    tells        INTEGER NOT NULL DEFAULT 0
)
"""
"""The table of `jobos.server.looks`, for a JobOS that does not have it yet."""


class Looks:
    """What `telling` asks `store.looks` for: how many looks the job had today and may have, when an
    agent asked for work last, and whether one that can send messages does."""

    numbers = SimpleNamespace(asked=120)
    used, most, asked, tells = 3, 20, 0, True

    def today(self, job, now):
        return {"used": self.used, "most": self.most, "tells": self.tells,
                "asked_at": None if self.asked is None else now - self.asked}


class LooksCase(TellingCase):
    """The looks of an agent, as `jobos.server.looks` keeps them, and an agent that asks what is to
    be told."""

    def setUp(self):
        super().setUp()
        with self.store.transaction() as db:
            db.execute(LOOKS)
        self.store.looks = Looks()

    def now(self, time, days=0):
        self.clock.now = at(time, days)

    def look(self, *tasks, why="rule", job="acme"):
        """The number of a look at these tasks that begins now."""
        with self.store.transaction() as db:
            return db.execute(
                "INSERT INTO looks (job, source, conversation, tasks, why, asked_at, tries, began) "
                "VALUES (?, 'teams', ?, ?, ?, ?, 1, ?)",
                (job, CHAT, json.dumps(tasks), why, self.clock.now, self.clock.now)).lastrowid

    def ends(self, look, how="stored"):
        """A look ends now. What it stored has its number."""
        with self.store.transaction() as db:
            db.execute("UPDATE looks SET ended = ?, how = ? WHERE id = ?",
                       (self.clock.now, how, look))
        return look

    def wrote(self, look, task):
        """The reply that awaits the person was written by this look."""
        with self.store.transaction() as db:
            db.execute("UPDATE drafts SET look = ? WHERE task = ? AND state = 'ready'",
                       (look, task))

    def looked(self, number, time, why="rule", asked=None, **more):
        """A look at a task that was asked at this time, which ends now with this result."""
        look = self.look(self.asked(number, time, **asked or {}), why=why)
        self.settled(number, **more if more.get("outcome", "reply") != "reply" or "choices" in more
                     else {"text": REPLY, **more})
        return self.ends(look)

    def told(self, job="acme"):
        """What an agent is given to tell now, noted as `Looks.next` notes it."""
        with self.store.transaction() as db:
            changed = db.total_changes
            tell = telling.due(self.store, job, self.clock.now)
            self.assertEqual(db.total_changes, changed, "`due` wrote something")
            for look in tell["looks"] if tell else ():
                db.execute("UPDATE looks SET told = 'given', told_at = ?, tells = tells + 1 "
                           "WHERE id = ?", (self.clock.now, look))
            if tell and "fault" in tell:
                db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                           (f"looks_fault:{job}", str(tell["fault"])))
        return tell

    def recorded(self, first, last, days=0):
        """The screen of the person was recorded from the one time to the other."""
        for start in range(at(first, days), at(last, days), ring.PERIOD):
            self.store.record_segment(self.client, "acme", ring.segment_name(ring.VIDEO, start),
                                      ring.VIDEO, start, 100, "0" * 64, start + ring.PERIOD)

    def reported(self, tell, told):
        """The agent says whether a message was sent."""
        with self.store.transaction() as db:
            for look in tell["looks"]:
                db.execute("UPDATE looks SET told = ?, told_at = ? WHERE id = ?",
                           (told, self.clock.now, look))


__all__ = ["CHAT", "COUNT", "LOOKS", "MEETING", "OTHER_CHAT", "REPLY", "SCREEN", "Looks",
           "LooksCase", "TellingCase", "at", "message", "thing"]
