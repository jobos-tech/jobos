import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import paths

# The XDG rules are tested with POSIX paths, which only a POSIX host reads as absolute.
posix_only = unittest.skipUnless(os.name == "posix", "needs POSIX paths")


class Directories(unittest.TestCase):
    def test_jobos_home_holds_all_three(self):
        root = Path("second").absolute()
        got = paths.dirs(env={"JOBOS_HOME": str(root)}, platform="linux", home="/home/u")
        self.assertEqual(got.config, root / "config")
        self.assertEqual(got.data, root / "data")
        self.assertEqual(got.state, root / "state")

    def test_jobos_home_wins_on_every_system(self):
        root = Path("x").absolute()
        for platform in ("linux", "darwin", "win32"):
            got = paths.dirs(env={"JOBOS_HOME": str(root), "LOCALAPPDATA": "l"}, platform=platform)
            self.assertEqual(got.data, root / "data", platform)

    def test_a_relative_jobos_home_is_made_absolute(self):
        got = paths.dirs(env={"JOBOS_HOME": "relative"}, platform="linux")
        self.assertTrue(got.data.is_absolute())
        self.assertEqual(got.data, Path("relative").absolute() / "data")

    @posix_only
    def test_linux_follows_xdg_defaults(self):
        got = paths.dirs(env={}, platform="linux", home="/home/u")
        self.assertEqual(got.config, Path("/home/u/.config/jobos"))
        self.assertEqual(got.data, Path("/home/u/.local/share/jobos"))
        self.assertEqual(got.state, Path("/home/u/.local/state/jobos"))

    @posix_only
    def test_linux_follows_xdg_variables(self):
        env = {"XDG_CONFIG_HOME": "/c", "XDG_DATA_HOME": "/d", "XDG_STATE_HOME": "/s"}
        got = paths.dirs(env=env, platform="linux", home="/home/u")
        self.assertEqual((got.config, got.data, got.state),
                         (Path("/c/jobos"), Path("/d/jobos"), Path("/s/jobos")))

    @posix_only
    def test_a_relative_xdg_path_is_ignored(self):
        got = paths.dirs(env={"XDG_DATA_HOME": "relative/dir"}, platform="linux", home="/home/u")
        self.assertEqual(got.data, Path("/home/u/.local/share/jobos"))

    def test_macos_uses_application_support(self):
        got = paths.dirs(env={}, platform="darwin", home="/Users/u")
        root = Path("/Users/u/Library/Application Support/JobOS")
        self.assertEqual((got.config, got.data, got.state),
                         (root / "config", root / "data", root / "state"))

    def test_windows_uses_the_local_profile(self):
        got = paths.dirs(env={"LOCALAPPDATA": "/profile/local"}, platform="win32", home="/profile")
        self.assertEqual(got.data, Path("/profile/local/JobOS/data"))

    def test_windows_without_the_variable_falls_back_to_the_profile(self):
        got = paths.dirs(env={}, platform="win32", home="/profile")
        self.assertEqual(got.config, Path("/profile/AppData/Local/JobOS/config"))


class Places(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_two_paths_lead_to_one_place_or_to_two(self):
        """Neither has to be there. What a disk takes for one name it says itself."""
        there, other = self.tmp / "there", self.tmp / "other"
        there.mkdir()
        other.mkdir()
        root = Path(there.anchor)
        for one, two, same in ((there, there, True), (there / "a" / "b", there / "a" / "b", True),
                               (there, other, False), (there / "a", other / "a", False),
                               (there / "a", there / "b", False), (there, there / "a", False),
                               (root, root, True), (root, there, False), (root / "a", root, False)):
            with self.subTest(one=one, two=two):
                self.assertIs(paths.is_one_place(one, two), same)
                self.assertIs(paths.is_one_place(two, one), same)
        alike = os.path.samefile

        def names(one, two):
            return alike(*(str(path).replace("THERE", "there") for path in (one, two)))

        with mock.patch.object(paths.os.path, "samefile", names):
            self.assertTrue(paths.is_one_place(self.tmp / "THERE" / "a", there / "a"))
            self.assertFalse(paths.is_one_place(self.tmp / "THERE" / "a", other / "a"))

    @posix_only
    def test_a_link_on_the_way_leads_to_the_same_place(self):
        """What is at its end need not be there, as the state file of a server that does not run."""
        disk, way = self.tmp / "disk", self.tmp / "way"
        disk.mkdir()
        os.symlink(disk, way)
        for name in ("home", "home/state/server.json"):
            with self.subTest(name):
                self.assertTrue(paths.is_one_place(way / name, disk / name))
                self.assertFalse(paths.is_one_place(way / name, self.tmp / name))
        self.assertFalse(paths.is_one_place(way / "home", disk / "another"))
        os.symlink(disk / "gone", self.tmp / "by another name")
        self.assertTrue(paths.is_one_place(self.tmp / "by another name", disk / "gone"))


if __name__ == "__main__":
    unittest.main()
