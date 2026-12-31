"""What the agent's tools give of something that the person promised (`jobos.server.promises`), and
what they take of it."""

import unittest

from jobos.hermes_plugin import tasks
from tests import promises_case, replies_plugin_case
from tests.promises_case import ASKED, CREW

PLACE = "meeting of Saturday 2026-03-14 10:26"


class Case(replies_plugin_case.Case, promises_case.Case):
    # Both have an attribute of this name: the tool, and what the records hold.
    tasks = replies_plugin_case.Case.tasks

    def setUp(self):
        super().setUp()
        # What `promises_case` sets there is asked of the records here (`self.store.tasks`).
        del self.tasks

    def line_of(self, statement: str, job: str = "acme") -> dict:
        return next(task for task in self.store.tasks.tasks(job) if task["message"] == statement)

    def of(self, number: int) -> dict:
        return self.store.tasks.task("acme", number)


class TheList(Case):
    def test_a_promise_says_where_it_was_made_and_a_message_that_it_is_about_the_same(self):
        asked, number = self.filed(ASKED), self.promise()
        self.assertEqual(self.tasks()["tasks"], [
            {"task": number, "promised": f"{PLACE}, not checked by the person",
             "asks": CREW["text"], "state": "the person's to do"},
            {"task": asked, "from": "Ben Sample", "sent": "Saturday 2026-03-14 10:16",
             "asks": ASKED, "state": "nobody has looked at it yet"}])
        self.statements.accept("acme", [self.noted["id"]], "page")
        self.store.tasks.same("acme", asked, number)
        self.assertEqual(self.tasks()["tasks"], [
            {"task": asked, "from": "Ben Sample", "sent": "Saturday 2026-03-14 10:16",
             "promised": PLACE, "asks": ASKED, "state": "nobody has looked at it yet"}])

    def test_it_says_where_no_agent_looks_for_promises(self):
        """The person would be told otherwise that they have promised nothing."""
        self.store.job_settings.change("acme", {"read_meetings": False}, "page")
        self.assertEqual(self.tasks()["note"], f"{tasks.NEVER_READ} {tasks.NO_PROMISES}")
        self.filed()
        self.assertEqual(self.tasks()["note"], "The chats were last read on Saturday 2026-03-14 "
                                               f"16:14. {tasks.NO_PROMISES}")
        self.assertNotIn(tasks.NO_PROMISES, self.tasks(list="answered")["note"])
        self.promise()
        self.assertNotIn(tasks.NO_PROMISES, self.tasks()["note"])


class One(Case):
    def test_it_has_the_words_and_says_that_there_is_nobody_to_answer(self):
        """The person writes "let's do 2" to their agent."""
        self.filed()
        number = self.promise()
        given = self.tasks(task=number)
        self.assertEqual(given["tasks"], [{
            "number": number, "id": self.noted["id"],
            "promised": f"{PLACE}, not checked by the person", "at": "Saturday 2026-03-14 10:41",
            "text": CREW["text"], "quote": "I'll send you the crew list"}])
        self.assertEqual((given["note"], given["stands"], given["said"]),
                         (tasks.PROMISE, {"state": "the person's to do"}, []))
        self.assertNotIn("note", self.tasks(task=1))

    def test_what_the_note_names_is_taken_and_a_reply_is_refused(self):
        number = self.promise()
        self.tasks(task=number)
        refused = self.settle(number)
        self.assertIn("something that the person promised", refused["error"])
        for outcome, more, state in (("taken", {}, "working"), ("open", {}, "yours"),
                                     ("to_do", {"to_do": "Mail the roster."}, "yours"),
                                     ("waiting", {"waits_for": "Cleo Sample"}, "waiting"),
                                     ("done", {}, "closed")):
            with self.subTest(outcome=outcome):
                self.assertIn(f"`{outcome}`", tasks.PROMISE)
                self.assertEqual(self.settle(number, outcome=outcome, **more)["stored"], [number])
                self.assertEqual(self.of(number)["state"], state)
        self.assertIsNone(self.statements.one("acme", self.noted["id"])["withdrawn"])

    def test_one_that_belongs_to_a_message_is_given_as_that(self):
        asked, number = self.filed(ASKED), self.promise()
        self.store.tasks.same("acme", asked, number)
        given = self.tasks(task=number)
        self.assertEqual(([one["number"] for one in given["tasks"]], "note" in given),
                         ([asked], False))
        self.assertEqual([one["id"] for one in given["known"]], [self.noted["id"]])


if __name__ == "__main__":
    unittest.main()
