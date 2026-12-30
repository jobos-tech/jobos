"""What `jobos server task` says of a reply that an agent has written, and what the person says of a
task with it. The replies are stored as an agent in a chat stores them. Every message, name and
reply here is made up."""

import json
import unittest
from unittest import mock

from jobos.server import clock, drafts, rests
from tests.test_server_tasks import OTHER_CHAT
from tests.test_server_tasks_cli import QUOTED, sent
from tests.test_tasks_shown_cli import ADA, Shown


class Replied(Shown):
    def settle(self, *tasks, outcome="reply", things=(), **more):
        """Store what an agent makes of a task. `things` are what it rests on, each as
        `rests.look_up` gives it: that they stand there is held by the tests of that module."""
        self.clock.now += 60
        by, root = clock.of(self.store, "acme"), self.store.path.parent
        body = {"tasks": list(tasks), "outcome": outcome, "writer": "chat", **more}
        if outcome == "reply":
            body["seen"] = drafts.for_chat(self.store, root, "acme", tasks[0], by)["seen"]
        rows = [{**dict.fromkeys(rests._ROW), "number": number, "job": "acme", **thing}
                for number, thing in enumerate(things, 1)]
        if rows:
            body["rests_on"] = [{"from": row["kind"], "quote": row["quote"]} for row in rows]
        with mock.patch.object(rests, "look_up", lambda *_: rows):
            drafts.settle(self.store, root, "acme", body, by, self.clock.now)

    def shown(self, task):
        """What the command prints of a task under what was said around it."""
        out = self.printed("task", "acme", str(task))
        return out.partition("Nothing was said after it.\n\n")[2].splitlines()


class Parts(Replied):
    def test_a_task_names_those_that_are_part_of_it_and_a_part_the_one_that_leads(self):
        first = self.filed(5, "How many are there?", author="Ada Example")
        second = self.filed(6, "And the\nsecond one?", author="Ada Example")
        third = self.filed(7, "How many shelves?", OTHER_CHAT, "Budget round", author="Dee Sample")
        self.settle(first, second, same_as=third, text="There are 40, and one is new.")
        out = self.printed("task", "acme", str(first))
        self.assertIn(
            "\n\nAlso part of this task:\n"
            f"   {second}  ready    Ada Example  Ada Example  And the second one?\n"
            f"   {third}  ready    Dee Sample  Budget round  How many shelves?\n"
            "`jobos server task acme ID --mine` makes one of them a task of its own.\n\n", out)
        for part in (second, third):
            self.assertEqual(self.shown(part), [
                f"This is part of task {first} and goes where that one goes. "
                f"`jobos server task acme {part} --mine` makes it a task of its own."])
        self.printed("task", "acme", str(third), "--mine")
        self.assertEqual(self.shown(third), ["It has no draft yet."])
        self.assertNotIn("Budget round", self.printed("task", "acme", str(first)))


if __name__ == "__main__":
    unittest.main()
