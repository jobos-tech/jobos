"""The setting `min_free_gb`: how much room the server keeps free on the disk of its recordings.

A server is started here beside a settings file, and the archive that it was given says how much
it keeps free. A value that is no whole number of gigabytes keeps it from starting, and a command
that reads the settings says the same sentence and goes on as if the setting were not there.
"""

import json
import unittest
from unittest import mock

from jobos.server import archive, run
from tests import test_server_run as server

GB = 1_000_000_000

OTHER_KINDS = ((2.5, "2.5"), (5.0, "5.0"), ("5", '"5"'), (True, "true"), (False, "false"),
               (-1, "-1"), (None, "null"), ([5], "[5]"))
"""Values that are no whole number from 0 on, each with what the file holds for it."""


class Setting(server.Case):
    def write(self, **settings):
        self.settings.write_text(json.dumps(settings), encoding="utf-8")

    def kept_free(self):
        """The bytes that a server keeps free which starts beside the settings file as it is."""
        made = []

        class Noted(archive.Archive):
            def __init__(self, *given, **named):
                super().__init__(*given, **named)
                made.append(self)

        with mock.patch.object(run, "Archive", Noted):
            self.assertEqual(self.started(), 0)
        [one] = made
        return one.reserve

    def sentence(self, held):
        return (f"the settings file {self.settings} holds {held} as the setting min_free_gb, which "
                "is written as a whole number of gigabytes, 0 to keep no room free, such as 5; "
                "correct the file or remove the setting")

    def test_a_server_without_the_setting_keeps_five_gigabytes_free(self):
        self.assertEqual(self.kept_free(), 5 * GB, "no file")
        self.write(client_delete_hours=24)
        self.assertEqual(self.kept_free(), 5 * GB, "a file that does not name it")

    def test_a_server_keeps_as_many_gigabytes_free_as_the_setting_says(self):
        for number in (1, 5, 200):
            with self.subTest(number=number):
                self.write(min_free_gb=number)
                self.assertEqual(self.kept_free(), number * GB)

    def test_with_0_a_server_keeps_nothing_free(self):
        self.write(min_free_gb=0)
        self.assertEqual(self.kept_free(), 0)

    def test_a_server_does_not_start_beside_a_value_that_is_no_whole_number(self):
        for value, held in OTHER_KINDS:
            with self.subTest(value=value):
                self.write(min_free_gb=value)
                # The read comes first: a server that took a list for a number of gigabytes
                # would fill the memory of this computer with a billion copies of it.
                with self.assertRaises(ValueError) as refused:
                    run.checked_settings(self.dirs)
                self.assertEqual(str(refused.exception), self.sentence(held))
                self.assertEqual(self.command("server", "run", "--listen", "127.0.0.1:0"),
                                 (1, "", f"jobos: {self.sentence(held)}\n"))
                self.assertEqual(self.left(), [], "the records were opened")

    def test_a_command_that_reads_the_settings_says_the_same_and_goes_on(self):
        self.assertEqual(self.command("server", "job", "add", "acme")[0], 0)
        for value, held in OTHER_KINDS:
            with self.subTest(value=value):
                self.write(min_free_gb=value, listen="192.0.2.10:9000")
                code, out, err = self.command("server", "invite", "acme")
                self.assertEqual((code, err), (0, f"jobos: {self.sentence(held)}. This command "
                                                  "went on without it.\n"))
                self.assertIn("\n    jobos client join http://192.0.2.10:9000 ", out,
                              "the other settings are read")
                self.assertEqual(run.settings(self.dirs), {"listen": "192.0.2.10:9000"})

    def test_a_command_says_nothing_of_a_whole_number(self):
        self.assertEqual(self.command("server", "job", "add", "acme")[0], 0)
        for number in (0, 5):
            with self.subTest(number=number):
                self.write(min_free_gb=number)
                self.assertNotIn("min_free_gb", self.command("server", "invite", "acme")[2])

    def test_the_example_of_the_sentence_is_what_a_server_does_without_the_setting(self):
        self.assertEqual(json.loads(run.KINDS["min_free_gb"][1]), archive.MIN_FREE_GB)


if __name__ == "__main__":
    unittest.main()
