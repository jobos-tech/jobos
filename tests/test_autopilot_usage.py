"""What the tasks took that the person handed to their agent (`jobos.server.usage`): the sums under
a word of their own, and task by task. The lines are those of `tests/test_usage_server.py`, as the
plugin writes them for any chat, and the turns those of `tests/autopilot_case.py`."""

import contextlib
import io
import json
import os
import unittest
from unittest import mock

from jobos import cli
from jobos.server import run, usage
from jobos.server.store import Store
from tests.autopilot_case import DONE, AutopilotCase
from tests.test_usage_server import lie, line

NEEDS = {"outcome": "needs", "question": "Which sheet do you mean?"}


class Worked(AutopilotCase):
    def setUp(self):
        super().setUp()
        self.start = int(self.clock.now)

    def took(self, chat, tokens, **more):
        """The agent asks its model something in a chat now, which takes so many tokens."""
        wrote = line(**{"at": self.clock.now, "chat": chat, "new": tokens, "written": 0,
                        "cached": 0, "output": 0, **more})
        lie(self.root, json.dumps(wrote).encode(), wrote["id"])
        self.assertEqual(self.store.usage.take(self.root), 0)

    def works(self, one, tokens, **more):
        """The agent of a turn asks its model something."""
        self.clock.now += 60
        self.took(self.agent.session(one), tokens, **more)

    def used(self, job="acme"):
        """The words with the new input that each took, and that of the tasks by their numbers."""
        answer = self.store.usage.asked(job, [self.start, int(self.clock.now) + 1], self.root)
        words = {entry["what"]: entry["new"] for entry in answer["what"]}
        tasks = [entry["worked"] for entry in answer["what"] if "worked" in entry]
        return words, {one["task"]: one["new"] for one in sum(tasks, [])}

    def test_the_requests_of_a_turn_stand_under_a_word_of_their_own_with_the_task(self):
        first, _ = self.hand()
        second, _ = self.hand()
        self.assertNotIn("autopilot", self.used()[0], "nothing was taken yet")
        one, other = self.agent.begin()
        for turn in (one, other):
            self.autopilot.chat_is("acme", turn.turn, self.agent.session(turn))
        self.works(one, 100)
        self.works(one, 20, task="compression")
        self.works(other, 3)
        self.took("20260314_103400_1a2b3c", 5000)
        self.assertEqual(self.used(), (
            {"chats": 5000, "autopilot": 123, "daily_pass": 0, "scheduled": 0},
            {first: 120, second: 3}))
        self.agent.end(one)
        self.agent.end(other)
        self.assertEqual(self.used()[1], {first: 120, second: 3})

    def test_what_was_taken_before_the_chat_had_a_name_counts_as_well(self):
        task, _ = self.hand()
        [one] = self.agent.begin()
        self.works(one, 7)
        self.assertEqual(self.used(), ({"chats": 7, "daily_pass": 0, "scheduled": 0}, {}))
        self.agent.end(one)
        self.assertEqual(self.used()[1], {task: 7})

    def test_a_chat_that_was_deleted_and_begun_anew_keeps_what_it_took(self):
        task, turn = self.hand(outcome=NEEDS)
        [one] = self.agent.begin()
        self.works(one, 7)
        self.agent.end(one)
        self.autopilot.answer("acme", turn, "The newer one.", "page")
        [one] = self.agent.begin()
        self.works(one, 200)
        self.assertEqual(self.used()[1], {task: 207}, "its chat has a name from the start")
        self.autopilot.chat_is("acme", one.turn, "")
        self.agent.sessions[one.chat] = "local-9999"
        self.works(one, 30)
        self.autopilot.chat_is("acme", one.turn, "local-9999")
        self.assertEqual(self.used()[1], {task: 237})

    def test_in_a_chat_of_several_tasks_each_has_what_its_turn_took(self):
        """`chat_of` can put several tasks into one chat, one after the other."""
        self.autopilot.chat_of = lambda pilot, db, job, task: (
            db.execute("SELECT * FROM autopilot_chats").fetchone() or pilot.new_chat(db, job))
        found = {}
        for tokens in (7, 30, 200):
            task, _ = self.hand()
            [one] = self.agent.begin()
            self.works(one, tokens)
            if found:       # from the second on, the chat has a name while the turn runs
                self.assertEqual(self.used()[1], {**found, task: tokens})
            self.agent.end(one)
            self.clock.now += 1
            found[task] = tokens
        self.assertEqual(len({turn.chat for turn in self.agent.begun}), 1)
        self.assertEqual(self.used()[1], found)

    def test_a_chat_of_another_job_and_a_scheduled_run_are_none_of_it(self):
        self.hand()
        [one] = self.agent.begin()
        self.agent.end(one)
        self.took(self.agent.session(one), 9, job="globex")
        self.took(self.agent.session(one), 11, what="scheduled")
        self.assertEqual(self.used()[0]["scheduled"], 11)
        self.assertEqual(self.used("globex")[0], {"chats": 9, "daily_pass": 0, "scheduled": 0})

    def test_the_last_request_of_your_chats_is_not_that_of_a_turn(self):
        self.took("20260314_103400_1a2b3c", 1)
        before = self.clock.now
        self.hand()
        [one] = self.agent.begin()
        self.works(one, 7)
        self.agent.end(one)
        answer = self.store.usage.asked("acme", [self.start, self.start + 3600], self.root)
        lasts = {entry["what"]: entry["last"] for entry in answer["what"]}
        self.assertEqual((lasts["chats"], lasts["autopilot"]), (before, self.clock.now))

    def test_the_command_names_the_largest_tasks_with_what_they_took(self):
        tasks = {}
        for tokens in range(1, 13):
            task, _ = self.hand(outcome=DONE)
            [one] = self.agent.begin()
            self.works(one, tokens * 1000, **({"output": None} if tokens == 11 else {}))
            self.agent.end(one)
            tasks[task] = f"{tokens},000{'+' if tokens == 11 else ''}"
        out = io.StringIO()
        day = self.autopilot.store.clock
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.root / "home")}), \
                mock.patch.object(run, "store_path", lambda dirs: self.root / "server.db"), \
                mock.patch("jobos.server.usage_cli.Store", lambda path: Store(path, clock=day)), \
                mock.patch("time.time", self.clock), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["server", "usage", "acme"]), 0)
        self.assertIn("What the autopilot took of new input and output: " + ", ".join(
            f"task {task} {took}" for task, took in list(tasks.items())[:1:-1]) + ", and 2 more.",
            out.getvalue())
        self.assertIn(usage.WHAT["autopilot"][0], out.getvalue())


if __name__ == "__main__":
    unittest.main()
