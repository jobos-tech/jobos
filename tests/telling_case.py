"""Records of a Tuesday on which colleagues ask the person something, for the tests of the messages
by which JobOS tells them of it (`jobos.server.telling`)."""

import calendar
import contextlib
from unittest import mock

from jobos.server import clock, drafts, forgetting, rests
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


__all__ = ["CHAT", "COUNT", "MEETING", "OTHER_CHAT", "REPLY", "SCREEN", "TellingCase", "at",
           "message", "thing"]
