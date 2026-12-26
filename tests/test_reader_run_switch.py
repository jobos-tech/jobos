"""The switch of the reader: the one file in which a person turns the reading on and off."""

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, paths
from jobos.client.reader import run
from jobos.client.reader.run import Switch

NOW = 1_798_000_000.5
"""What the clock of this computer shows, in seconds since 1970."""


class TheSwitch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dirs = paths.prepare(paths.Dirs(*(Path(tmp.name) / name
                                               for name in ("config", "data", "state"))))
        self.file = self.dirs.config / "reader.json"
        self.now = NOW

    def on(self, *names):
        return run.switch_on(self.dirs, names, clock=lambda: self.now)

    def written(self, **changes):
        """The file as `on` writes it, with `changes`, and what is read of it then."""
        whole = {"on": True, "since": 1_798_000_000_500, "names": ["User Name"],
                 "source": "teams", **changes}
        self.file.write_text(json.dumps(whole), encoding="utf-8")
        return run.switch(self.dirs)

    def test_a_reader_that_was_never_switched_on_is_off(self):
        self.assertEqual(run.switch(self.dirs), Switch(False, 0, (), "teams"))
        self.assertFalse(self.file.exists(), "asking writes nothing")

    def test_switching_on_keeps_the_moment_and_the_names(self):
        made = self.on("User Name", "Name, User")
        self.assertEqual(made, Switch(True, 1_798_000_000_500, ("User Name", "Name, User"),
                                      "teams"))
        self.assertEqual(run.switch(self.dirs), made)
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8")),
                         {"on": True, "since": 1_798_000_000_500,
                          "names": ["User Name", "Name, User"], "source": "teams"})

    def test_the_moment_is_that_of_this_computers_clock(self):
        with mock.patch.object(run.time, "time", return_value=NOW):
            self.assertEqual(run.switch_on(self.dirs, ["User Name"]).since, 1_798_000_000_500)

    @unittest.skipUnless(os.name == "posix", "mode bits are a POSIX matter")
    def test_the_file_is_for_its_owner_alone(self):
        self.on("User Name")
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)
        run.switch_off(self.dirs)
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)

    def test_switching_off_leaves_the_names_and_the_moment(self):
        self.on("User Name")
        self.now += 500
        self.assertEqual(run.switch_off(self.dirs),
                         Switch(False, 1_798_000_000_500, ("User Name",), "teams"))
        self.assertEqual(run.switch(self.dirs),
                         Switch(False, 1_798_000_000_500, ("User Name",), "teams"))

    def test_switching_on_again_moves_the_moment_and_takes_the_new_names(self):
        self.on("User Name")
        self.now += 2
        self.on("Another Name")
        self.assertEqual(run.switch(self.dirs),
                         Switch(True, 1_798_000_002_500, ("Another Name",), "teams"))

    def test_switching_off_a_reader_that_was_never_on_leaves_it_off(self):
        self.assertFalse(run.switch_off(self.dirs).on)
        self.assertEqual(run.switch(self.dirs), Switch())

    def test_a_name_is_kept_without_the_spaces_around_it(self):
        self.assertEqual(self.on("  User \t Name ").names, ("User Name",))

    def test_without_a_name_the_reader_is_not_switched_on(self):
        """The person's own messages are told from other people's by the name alone."""
        for names in ((), ("",), ("User Name", " \t")):
            with self.subTest(names=names), self.assertRaises(ValueError):
                self.on(*names)
        self.assertFalse(self.file.exists())

    def test_a_file_that_is_not_the_switch_reads_as_off(self):
        self.assertTrue(self.written().on)
        for changes in ({"on": 1}, {"on": "yes"}, {"on": None}, {"since": 0}, {"since": -5},
                        {"since": True}, {"since": 1.5}, {"since": "1798000000500"},
                        {"names": []}, {"names": "User"}, {"names": [7]}, {"names": [""]},
                        {"names": ["User Name", "  "]}, {"names": None},
                        {"source": "another"}, {"source": None}):
            with self.subTest(changes=changes):
                self.assertEqual(self.written(**changes), Switch())
        for text in ("", "[]", "null", "7", "{}", "{", '"on"'):
            with self.subTest(text=text):
                self.file.write_text(text, encoding="utf-8")
                self.assertEqual(run.switch(self.dirs), Switch())
        self.file.write_bytes(b"\xff\xfe\x00")
        self.assertEqual(run.switch(self.dirs), Switch(), "no text at all")

    def test_a_file_that_cannot_be_read_reads_as_off(self):
        self.on("User Name")
        with mock.patch.object(files, "read_json", side_effect=PermissionError(13, "denied")):
            self.assertEqual(run.switch(self.dirs), Switch())


if __name__ == "__main__":
    unittest.main()
