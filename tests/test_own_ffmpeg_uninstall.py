"""`jobos uninstall` where JobOS has an ffmpeg that it has fetched itself (`jobos.own_ffmpeg`)."""

import os
import unittest
from unittest import mock

from jobos import programs, uninstall
from jobos.client import describe
from tests.care_uninstall_support import Computer

PARTS = {"ffmpeg.exe": 3000, "ffprobe.exe": 2000, "LICENSE": 400}


class Fetched(Computer):
    def setUp(self):
        super().setUp()
        self.server_is_here()
        self.place = self.dirs.state / "ffmpeg"
        for name, size in PARTS.items():
            self.put(self.place / name, size)
        self.found = self.place / "ffmpeg.exe"      # the one that JobOS starts
        self.enterContext(mock.patch.object(uninstall, "program", lambda name: (
            [str(self.found)] if name == "ffmpeg" else self.a_program(name))))

    def test_it_is_named_by_itself_and_goes_with_the_first_yes(self):
        _, out, err = self.uninstall(answers=["y", "n"])
        size = describe.size(sum(PARTS.values()))
        plan, _, summary = out.partition("Removed:")
        self.assertIn(f"  the ffmpeg that JobOS has fetched, {size} in {self.place}\n", plan)
        self.assertIn("logs and working files, 700 bytes in", plan, "it does not count among them")
        self.assertIn(", the ffmpeg that JobOS has fetched", self.asked[0])
        self.assertIn(f"  The ffmpeg that JobOS has fetched is removed from {self.place}, {size} "
                      "in 3 files.\n", summary)
        self.assertFalse(self.place.exists())
        self.assertTrue((self.dirs.data / "server.db").exists())
        self.assertEqual(err, "")

    def test_it_is_not_among_what_is_somebody_elses(self):
        self.assertEqual(uninstall.look(self.dirs).foreign, ("uv", "Hermes"))
        self.found = self.tmp / "elsewhere" / "ffmpeg.exe"
        self.assertEqual(uninstall.look(self.dirs).foreign, ("uv", "ffmpeg", "Hermes"),
                         "the person has one as well, and JobOS starts that")

    def test_what_a_fetch_that_was_killed_has_left_goes_too(self):
        for name in PARTS:
            os.unlink(self.place / name)
        for name in ("ffmpeg.zip", "ffmpeg.part"):
            self.put(self.place / name)
        self.uninstall(answers=["y", "n"])
        self.assertFalse(self.place.exists())

    def test_what_the_person_has_put_there_stays_and_is_named(self):
        theirs = self.neighbor(self.place / "ffmpeg.exe", "ffplay.exe")
        _, out, _ = self.uninstall(answers=["y", "n"])
        self.whole(theirs)
        self.assertEqual(os.listdir(self.place), ["ffplay.exe"])
        self.assertIn(f"Not JobOS's, and left where it is:\n  ffplay.exe in {self.place}\n", out)

    def test_a_directory_of_that_name_in_another_place_is_the_persons(self):
        theirs = self.put(self.dirs.data / programs.FETCHED / "ffmpeg.exe")
        self.uninstall(answers=["y", "n"])
        self.assertTrue(theirs.exists())


if __name__ == "__main__":
    unittest.main()
