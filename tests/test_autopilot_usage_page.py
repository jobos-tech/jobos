"""What the tasks took that the agent worked, on the page, in a headless Chrome. The view is held to
what `jobos server usage` prints of the same records, as in `tests/test_page_usage.py`.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import contextlib
import sqlite3
import unittest

from tests.test_page_browser import chrome
from tests.test_page_usage import WEEK, InUsage, at, took

TASKS = 12


def in_chat(number):
    return f"local-{number:04}"


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Worked(InUsage):
    """Twelve tasks were worked in the week, each in a chat of its own."""

    HAS = (*WEEK, *(
        {**took("2026-03-13 10:00", 1000 * number, chat=in_chat(number)),
         **({"output": None} if number == 11 else {})} for number in range(1, TASKS + 1)))

    STEPS = """
    seen.view = usage();
    """

    @classmethod
    def records(cls):
        super().records()
        began = at("2026-03-13 09:00")
        with contextlib.closing(sqlite3.connect(cls.store.path)) as raw, raw:
            raw.executemany(    # without the tasks themselves, of which the view has the numbers
                "INSERT INTO autopilot_turns (job, task, way, asked_at, began, state, ran_in) "
                "VALUES ('acme', ?, 'page', ?, ?, 'over', ?)",
                [(number, began, began, in_chat(number)) for number in range(1, TASKS + 1)])

    def test_the_view_names_the_tasks_with_what_they_took_as_the_command_does(self):
        [(name, amount, says)] = [entry for entry in self.seen["view"]["used"]
                                  if entry[0] == "The autopilot"]
        self.assertTrue(amount.startswith("78,000+"), amount)
        self.assertEqual(says[0], "What you handed to your agent, worked in chats of its own, task "
                                  "by task.")
        self.assertEqual(says[2:], [
            "What the autopilot took of new input and output: task 12 12,000, task 11 11,000+, "
            + ", ".join(f"task {number} {number},000" for number in range(10, 2, -1))
            + ", and 2 more."])
        self.assertIn(says[2], self.printed("acme"))


if __name__ == "__main__":
    unittest.main()
