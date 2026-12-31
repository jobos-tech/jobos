"""The meeting that a person means who has no identifier at hand: the last one by that word, and
where the list of them is.
"""

import contextlib
import io
import json
import unittest

from jobos import cli
from tests.test_server_meetings import P
from tests.test_so_far_commands import BEGAN, GoesOn, turn


class TheLast(GoesOn):
    """A call that may still be going on, and one of the hour before that is over."""

    def setUp(self):
        super().setUp()
        self.say(0, turn(1, "The oven is late."))
        before = BEGAN - 12 * P
        self.earlier = self.recorded(before)
        self.store.set_meetings("acme", self.laptop.id, before, [
            {"start": before, "end": before + P, "sound": "1" * 64, "open": False},
            {"start": BEGAN, "end": BEGAN + 5 * P, "sound": "0" * 64, "open": True}])
        self.store.heard.write(self.earlier, {
            "turns": [turn(1, "Good morning.")], "seconds": 300.0, "engine": "example",
            "model": "small", "language": "en"})
        self.over, self.id = [one["id"] for one in self.store.meetings("acme", open=True)]

    def transcript(self, *words):
        return self.run_command("server", "transcript", *words)

    def test_it_is_the_newest_of_the_list(self):
        self.assertEqual(self.transcript("acme", "last"), self.transcript("acme", self.id))
        self.assertIn("The oven is late.", self.transcript("acme", "last")[1])

    def test_a_program_that_does_not_know_of_those_that_go_on_gets_the_last_that_is_over(self):
        """As in the list, which leaves them out for it."""
        self.assertEqual(self.transcript("acme", "last", "--json"),
                         self.transcript("acme", self.over, "--json"))
        given = json.loads(self.transcript("acme", "last", "--json", "--open")[1])
        self.assertEqual(given["meeting"]["id"], self.id)

    def test_a_job_without_a_meeting_has_no_last_one(self):
        self.store.set_meetings("acme", self.laptop.id, 0, [])
        self.assertEqual(self.transcript("acme", "last"),
                         (1, "", "jobos: no meetings are found for acme yet\n"))


class WhereTheyAreListed(GoesOn):
    LIST = "`jobos server meetings acme` lists its meetings"

    def test_one_that_the_job_does_not_have(self):
        for command in ("transcript", "transcribe"):
            for typed in ("13:50", "20261231T1350", "Last"):
                with self.subTest(command=command, typed=typed):
                    self.assertEqual(
                        self.run_command("server", command, "acme", typed),
                        (1, "", f"jobos: the job acme has no meeting {typed}: {self.LIST}\n"))

    def test_none_that_was_typed(self):
        for command, words, more in (
                ("transcript", ["acme"], ", and `last` in its place is the newest"),
                ("transcript", ["--json", "Acme Ltd"], ", and `last` in its place is the newest"),
                ("transcribe", ["acme"], "")):
            with self.subTest(command=command, words=words), \
                    contextlib.redirect_stderr(io.StringIO()) as err, \
                    self.assertRaises(SystemExit) as ended:
                cli.main(["server", command, *words])
            self.assertEqual((ended.exception.code, err.getvalue()),
                             (1, f"jobos: the meeting is missing: {self.LIST}{more}\n"))

    def test_the_word_alone_lacks_the_job(self):
        """What is typed first is the job, whatever it is, and the answer has both."""
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            cli.main(["server", "transcript", "last"])
        self.assertIn("`jobos server transcript acme last`", err.getvalue())


if __name__ == "__main__":
    unittest.main()
