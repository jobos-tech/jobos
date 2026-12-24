import os
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
