"""What the reader of the chats keeps for JobOS's icon: how many tasks are the person's, and of
which ready replies they are to be told on this computer. The server says both with the plan that
the reader asks for each minute.
"""

import unittest
from dataclasses import replace
from unittest import mock

from jobos import files
from jobos.client import pairing
from jobos.client.api import Api, Unreachable
from jobos.client.reader import run
from tests import test_reader_run_worker as worker
from tests.test_icon_watch import Clock

NOW = 1_798_100_000

NOTHING = (0, ())


class Case(worker.Case):
    """A reader that is switched on, on a computer whose clock says `now`. The server's plan is the
    one that it gives, but for what it says of the tasks, in the place of which the test has it say
    something (`says`) or nothing."""

    def setUp(self):
        super().setUp()
        self.now, self.more, real = NOW, {}, Api.reader_plan

        def plan(api, source):
            found = real(api, "teams")
            return {**{key: found[key] for key in found.keys() - {"front", "say"}}, **self.more}

        self.enterContext(mock.patch.object(Api, "reader_plan", plan))
        self.enterContext(mock.patch.object(run, "time", Clock(time=lambda: self.now)))

    def says(self, **more):
        self.more = more

    def minute(self, seconds=run.EVERY):
        self.now += int(seconds)
        return super().minute(seconds)

    def kept(self):
        return files.read_json(run.status_file(self.dirs))

    def yours(self):
        return tuple(run.yours(self.dirs, self.now))[:2]


class WhatTheServerSays(Case):
    def test_the_number_and_the_replies_are_kept_as_the_plan_gave_them(self):
        self.says(front=2, say=[12])
        self.worker.step()
        self.assertEqual((self.kept()["front"], self.kept()["say"]), (2, [12]))
        self.assertEqual(self.yours(), (2, (12,)))
        self.assertEqual((self.status()["ok"], self.status()["read"]), (True, 2))
        for front, say in ((1, []), (0, []), (0, [14, 12])):
            self.says(front=front, say=say)
            self.minute()
            self.assertEqual((self.kept()["front"], self.kept()["say"]), (front, say))
            self.assertEqual(self.yours(), (front, tuple(say)))

    def test_the_questions_of_the_agent_are_kept_where_there_are_some(self):
        self.says(front=2, say=[12], asks=[14])
        self.worker.step()
        self.assertEqual((self.kept()["asks"], run.yours(self.dirs, self.now).asks), ([14], (14,)))
        self.says(front=2, say=[12])
        self.minute()
        self.assertEqual((self.kept().get("asks"), run.yours(self.dirs, self.now).asks), (None, ()))
        for asks in ("14", 14, ["14"], [None], {"14": 1}, None):
            with self.subTest(asks=asks):
                self.says(front=2, say=[12], asks=asks)
                self.minute()
                self.assertEqual((self.kept().get("asks"), self.yours()), (None, (2, (12,))))

    def test_an_older_server_says_neither_and_then_there_is_nothing(self):
        self.worker.step()
        self.assertEqual((self.kept().keys(), self.yours()), (run.KEPT, NOTHING))
        self.says(front=2, say=[12])
        self.minute()
        self.assertEqual(self.yours(), (2, (12,)))
        self.says()
        self.minute()
        self.assertEqual((self.kept().keys(), self.yours()), (run.KEPT, NOTHING))

    def test_what_is_no_number_is_not_kept(self):
        """A server of another version can say something else, and what it says could have words of
        a chat in it."""
        for front, say in ((None, [12]), ("2", [12]), (2.0, [12]), (True, [12]), (-1, [12]),
                           ([], [12]), (2, None), (2, "12"), (2, 12), (2, {}),
                           (2, {"12": 1}), (2, ["12"]), (2, [12, None]), (2, [True]),
                           (2, [{"id": 12}])):
            with self.subTest(front=front, say=say):
                self.says(front=front, say=say)
                self.minute()
                self.assertEqual((self.kept().keys(), self.yours()), (run.KEPT, NOTHING))

    def test_it_is_kept_before_a_chat_is_read(self):
        """The server names a reply once. A pass that the person ends has had its plan by then."""
        self.says(front=2, say=[12])
        self.chrome.when["evaluate", 3] = self.pauses
        self.worker.step()
        self.assertIsNone(self.status(), "no pass was made to its end")
        self.assertEqual(self.yours(), (2, (12,)))

    def test_what_the_last_pass_was_stays_until_the_next_one_has_ended(self):
        self.worker.step()
        before = self.status()
        self.says(front=2, say=[12])
        self.chrome.when["evaluate", len(self.chrome.of("evaluate")) + 1] = self.pauses
        self.minute()
        self.assertEqual(self.status(), before, "without the numbers, which are of no pass")
        self.assertEqual(self.yours(), (2, (12,)))

    def test_a_pass_that_gets_no_plan_leaves_what_the_last_one_said(self):
        self.says(front=2, say=[12])
        self.worker.step()
        with mock.patch.object(Api, "reader_plan", side_effect=Unreachable("it is away")):
            for _ in range(10):
                self.minute()
                self.assertEqual(self.status()["error"], "unreachable")
                self.assertEqual(self.yours(), (2, (12,)))
            self.minute()
            self.assertEqual(self.yours(), NOTHING)
        self.minute()
        self.assertEqual(self.yours(), (2, (12,)))

    def test_an_error_that_nobody_expected_leaves_it_as_well(self):
        self.says(front=2, say=[12])
        self.site.evaluate = mock.Mock(side_effect=KeyError("a word of the page"))
        self.worker.step()
        self.assertEqual((self.status()["error"], self.yours()), ("failed", (2, (12,))))

    def test_two_applications_that_are_read_for_one_job_give_one_number(self):
        """The server counts the tasks of the job, whichever reader asks."""
        self.says(front=2, say=[12])
        self.worker.step()
        another = replace(run.switch(self.dirs), source="another")
        with mock.patch.object(run, "switch", return_value=another):
            second = run.Worker(self.stop, self.dirs, self.browser, self.clock)
            self.addCleanup(second.end)
            second.step()
            self.assertEqual(self.yours()[0], 2)

    def test_a_disk_that_is_full_ends_nothing(self):
        self.says(front=2, say=[12])
        with mock.patch.object(run.files, "write_json", side_effect=OSError(28, "No space")):
            self.worker.step()
        self.assertEqual((self.yours(), len(self.filed())), (NOTHING, 10))


class WhenItCounts(Case):
    def setUp(self):
        super().setUp()
        self.says(front=2, say=[12])
        self.worker.step()

    def test_it_counts_for_ten_minutes_after_the_last_plan(self):
        """Also where the clock was set back since. One that was set back by a day would let the
        number stand for a day."""
        for after, counts in ((0, True), (600, True), (601, False), (-600, True), (-601, False)):
            with self.subTest(after=after):
                self.now = NOW + after
                self.assertEqual(self.yours(), (2, (12,)) if counts else NOTHING)

    def test_nothing_counts_where_the_reader_is_switched_off(self):
        self.switches_off()
        self.assertEqual(self.yours(), NOTHING)
        self.switches_on()
        self.assertEqual(self.yours(), (2, (12,)))
        run.switch_file(self.dirs).unlink()
        self.assertEqual(self.yours(), NOTHING)

    def test_a_file_that_is_damaged_says_nothing(self):
        whole = self.kept()
        for changes in ({"front": "2"}, {"say": [None]}, {"front_at": None},
                        {"front_at": str(NOW)}):
            with self.subTest(changes):
                files.write_json(run.status_file(self.dirs), {**whole, **changes})
                self.assertEqual(self.yours(), NOTHING)
        for text in ("", "[]", "{", "7", "{}"):
            with self.subTest(text):
                run.status_file(self.dirs).write_text(text, encoding="utf-8")
                self.assertEqual(self.yours(), NOTHING)
        with mock.patch.object(run.files, "read_json", side_effect=PermissionError(13, "no")):
            self.assertEqual(self.yours(), NOTHING)

    def test_it_goes_with_the_pairing(self):
        run.forget(self.dirs)
        pairing.clear(self.dirs)
        self.assertEqual(self.yours(), NOTHING)


if __name__ == "__main__":
    unittest.main()
