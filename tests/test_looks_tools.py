"""The tools of the agent, in a run of a look, against the server that hands out the looks."""

import unittest

from jobos.server import drafts
from tests.replies_plugin_case import ASKED, REPLY, message
from tests.test_hermes_plugin_evening_screens import Execution
from tests.test_replies_plugin_writers import LOOK, Case


class ALookOfTheServer(Case):
    def begun(self, *tasks):
        """A run of a look at these tasks, which is at work now."""
        store = self.store
        rows = [dict(store._one("SELECT * FROM tasks WHERE id = ?", (task,))) for task in tasks]
        with store.transaction() as db:
            look = store.looks._begin(
                db, tuple(rows[0][key] for key in ("job", "source", "conversation")), rows,
                store.clock(), None)
        name = f"jobos-reply-{look}"
        self.made(name=name)
        return look, Execution(name, job_id=LOOK.job_id)

    def ended(self, look):
        row = self.store.looks.of("acme", look)
        return row["how"], row["went_on"], row["refused"]

    def test_from_what_it_is_given_to_its_reply(self):
        task = self.filed()
        look, run = self.begun(task)
        given = self.tasks(run=run)
        self.assertEqual(([one["number"] for one in given["tasks"]], given.get("word")),
                         ([task], None))
        self.assertNotIn("error", given)
        self.assertNotIn("seen", given)
        self.assertEqual(self.settle(task, run=run),
                         {"job": "acme", "stored": [task], "left": []})
        self.assertEqual(([one["text"] for one in self.of(task)["drafts"]], self.ended(look)),
                         ([REPLY], ("stored", 0, "")))
        again = self.settle(task, run=run)
        self.assertEqual(again["code"], "not_yours")
        self.assertEqual(self.tasks(run=run)["code"], "closed")

    def test_what_comes_meanwhile_reaches_the_model_and_is_settled_as_well(self):
        first = self.filed()
        look, run = self.begun(first)
        self.tasks(run=run)
        with self.store.transaction() as db:
            self.store.looks._note(db, "acme", False, self.store.clock() - 60)
        second = self.wrote(message(90, f"{ASKED} And the south ones?"))["id"]
        refused = self.settle(first, run=run)
        self.assertEqual((refused["code"], "seen" in refused, [one["number"] for one in
                                                               refused["tasks"]]),
                         ("went_on", False, [second]))
        self.assertEqual(self.ended(look), (None, 1, "went_on"))
        stored = self.settle(first, run=run)
        self.assertEqual((stored["stored"], stored["left"]), ([first], [second]))
        self.assertEqual(self.settle(second, run=run)["left"], [])
        self.assertEqual(self.ended(look)[0], "stored")

    def test_a_reply_that_was_sent_back_is_given_with_the_word(self):
        task = self.filed()
        self.stored(task)
        with self.store.transaction() as db:
            self.store.looks._note(db, "acme", False, self.store.clock())
        drafts.ask(self.store, "acme", task, "shorter", self.store.clock(), "page")
        found = self.store.looks.next("acme", False, self.store.clock())["look"]
        name = f"jobos-reply-{found}"
        self.made(name=name)
        run = Execution(name, job_id=LOOK.job_id)
        given = self.tasks(run=run)
        self.assertEqual((given["word"], given["before"]), ("shorter", REPLY))
        self.assertEqual(self.settle(task, run=run, text="No.")["left"], [])
        self.assertEqual([(one["text"], one["state"]) for one in self.of(task)["drafts"]][-1],
                         ("No.", "ready"))


if __name__ == "__main__":
    unittest.main()
