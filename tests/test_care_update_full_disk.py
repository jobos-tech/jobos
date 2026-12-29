"""`jobos update` on a disk that is full: nothing is ended that could not be written down, and the
command says so in its own words."""

import unittest
from unittest import mock

from jobos import update
from tests.test_care_update_last_words import RECORDER_AT_LOGIN, Words

FULL = OSError(28, "No space left on device")


class AFullDisk(Words):
    def writes(self, *before, error=FULL):
        """The journal is written as often as `before` has parts, and then no more."""
        write, left = update._write_journal, [*before]

        def writes(dirs, journal):
            if not left:
                raise error
            left.pop()
            write(dirs, journal)

        return mock.patch.object(update, "_write_journal", writes)

    def test_the_update_says_so_and_changes_nothing(self):
        self.set_up()
        before = self.standing()
        for words, again in (((), "jobos update"),
                             (("--copy-records",), "jobos update --copy-records")):
            with self.subTest(words), self.writes(), \
                    mock.patch.object(update, "_ask_uv", side_effect=AssertionError):
                code, _, err = self.run_command(*words)
            self.assertEqual((code, err), (1, (
                "jobos: the update did not begin: the disk is full. Nothing was changed, and what "
                f"runs goes on. Once that is put right, `{again}` goes on from here.\n")))
            self.assertEqual((self.standing(), self.events), (before, []))

    def test_so_does_the_finish(self):
        self.updated()
        with self.writes():
            code, _, err = self.run_command("--finish")
        self.assertEqual((code, self.events), (1, []))
        self.assertTrue(err.endswith(" what runs goes on. Once that is put right, `jobos update "
                                     "--finish` goes on from here.\n"), err)

    def test_a_role_whose_end_cannot_be_written_down_is_not_ended(self):
        self.updated()
        with self.writes("the beginning"):
            _, err = self.fails()
        self.assertEqual(self.events, [])
        self.assertEqual(err, ("jobos: the server could not be ended: the disk is full.\n"
                               "jobos: the recorder could not be ended: the disk is full.\n"))

    def test_a_disk_that_is_full_at_the_end_leaves_a_journal_from_which_it_goes_on(self):
        self.updated()
        self.falls.add("client")
        with self.writes("the beginning", "the end of the server", "the end of the recorder"):
            self.fails()
        self.falls.clear()
        self.events.clear()
        self.finish()
        self.assertEqual(self.events, ["start client"])
        self.assertIsNone(self.journal())

    def test_another_refusal_is_given_in_the_systems_words(self):
        self.set_up()
        self.ends("client")
        refused = PermissionError(13, "Permission denied", str(self.tmp))
        with self.writes(error=refused):
            code, _, err = self.run_command()
        self.assertEqual(code, 1)
        self.assertRegex(err, r"^jobos: the update did not begin: .*Permission denied\. Nothing ")
        self.assertTrue(err.endswith(f"\n{RECORDER_AT_LOGIN}"), err)

    def test_once_there_is_room_the_update_goes_on(self):
        self.updated()
        with self.writes():
            self.run_command("--finish")
        self.finish()
        self.assert_in_line()


if __name__ == "__main__":
    unittest.main()
