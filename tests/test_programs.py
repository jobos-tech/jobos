"""Finding the programs that JobOS starts, on a computer made of two temporary directories."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests
from jobos import programs

EXE = ".exe" if os.name == "nt" else ""
"""What this system wants the name of a program's file to end with."""


class Computer(unittest.TestCase):
    """A `PATH` of one directory, and the directory where winget would put its links."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.bin = self.root / "bin"
        self.links = self.root / "Local" / "Microsoft" / "WinGet" / "Links"
        for made in (self.bin, self.links):
            made.mkdir(parents=True)
        self.enterContext(mock.patch.dict(os.environ, {
            "PATH": str(self.bin), "LOCALAPPDATA": str(self.root / "Local")}))
        os.environ.pop("JOBOS_HOME", None)      # a second copy of JobOS has its own ffmpeg there

    def program(self, directory, name):
        path = directory / name
        path.write_bytes(b"")
        path.chmod(0o755)
        return path

    def assertFound(self, found, program):
        self.assertTrue(found and os.path.samefile(found, program), found)


class Find(Computer):
    def test_a_name_is_looked_up_on_the_path(self):
        here = self.program(self.bin, "ffmpeg" + EXE)
        self.assertFound(programs.find("ffmpeg"), here)

    def test_a_path_is_taken_as_it_is_or_not_at_all(self):
        elsewhere = self.program(self.root, "ffmpeg" + EXE)
        self.assertFound(programs.find(str(elsewhere)), elsewhere)
        self.assertIsNone(programs.find(str(self.root / "missing" / "ffmpeg.exe")))
        # A path is not looked for among the links, as a whole or by its last part: the
        # settings named one file.
        self.program(self.links, "ffmpeg.exe")
        (self.links / "tools").mkdir()
        self.program(self.links / "tools", "ffmpeg.exe")
        for path in (str(self.root / "missing" / "ffmpeg.exe"),
                     os.path.join("tools", "ffmpeg.exe")):
            self.assertIsNone(programs.find(path, "win32"), path)

    def test_on_windows_a_name_is_also_looked_for_where_winget_links_it(self):
        link = self.program(self.links, "ffmpeg.exe")
        for name in ("ffmpeg", "ffmpeg.exe"):
            self.assertEqual(programs.find(name, "win32"), str(link))
        self.assertIsNone(programs.find("ffprobe", "win32"), "only what is linked there")
        with mock.patch.object(programs, "sys", mock.Mock(platform="win32")):
            self.assertEqual(programs.find("ffmpeg"), str(link), "this system is the default")

    def test_the_path_comes_before_the_links(self):
        self.program(self.links, "ffmpeg.exe")
        here = self.program(self.bin, "ffmpeg" + EXE)
        self.assertFound(programs.find("ffmpeg", "win32"), here)

    def test_what_is_nowhere_is_not_found(self):
        self.assertIsNone(programs.find("ffmpeg"))
        self.assertIsNone(programs.find("ffmpeg", "win32"))
        # A directory of that name is no program, and neither is a link that leads nowhere.
        (self.links / "ffmpeg.exe").mkdir()
        self.assertIsNone(programs.find("ffmpeg", "win32"))
        with mock.patch.dict(os.environ):
            del os.environ["LOCALAPPDATA"]
            self.assertIsNone(programs.find("ffmpeg", "win32"))

    def test_what_jobos_has_fetched_is_looked_for_last(self):
        """In every other place is one that somebody has installed, and has brought up to date."""
        fetched = self.root / "Local" / "JobOS" / "state" / "ffmpeg"
        package = self.root.joinpath("Local", "Microsoft", "WinGet", "Packages",
                                     "Gyan.FFmpeg_Source", "ffmpeg-9.1-full_build", "bin")
        for directory in (fetched, package):
            directory.mkdir(parents=True)
        for name in ("ffmpeg.exe", "ffprobe.exe"):
            self.assertIsNone(programs.find(name, "win32"))
            self.program(fetched, name)
        for directory, name in ((fetched, "ffmpeg.exe"), (package, "ffmpeg.exe"),
                                (self.links, "ffmpeg.exe"), (self.bin, "ffmpeg" + EXE)):
            there = self.program(directory, name)
            self.assertFound(programs.find("ffmpeg", "win32"), there)
            for system in ("linux", "darwin"):
                self.assertEqual(programs.find("ffmpeg", system) is not None,
                                 directory == self.bin, "no other system looks there")
        self.assertFound(programs.find("ffprobe", "win32"), fetched / "ffprobe.exe")
        self.assertIsNone(programs.find(os.path.join("tools", "ffprobe.exe"), "win32"))

    def test_a_winget_that_comes_later_changes_nothing(self):
        """A new Windows can have it an hour after the first login, and by then JobOS has an ffmpeg
        of its own. It goes on with that, until somebody installs one with winget."""
        fetched = self.root / "Local" / "JobOS" / "state" / "ffmpeg"
        fetched.mkdir(parents=True)
        own = self.program(fetched, "ffmpeg.exe")
        self.program(self.bin, "winget" + EXE)
        self.program(self.links, "winget.exe")
        self.assertEqual(programs.find("ffmpeg", "win32"), str(own))
        link = self.program(self.links, "ffmpeg.exe")
        self.assertEqual(programs.find("ffmpeg", "win32"), str(link))
        link.unlink()                               # winget has removed it again
        self.assertEqual(programs.find("ffmpeg", "win32"), str(own))

    def test_a_second_copy_of_jobos_has_one_of_its_own(self):
        for home in (self.root / "one", self.root / "other"):
            with mock.patch.dict(os.environ, {"JOBOS_HOME": str(home)}):
                del os.environ["LOCALAPPDATA"]
                self.assertIsNone(programs.find("ffmpeg", "win32"))
                programs.fetched("win32").mkdir(parents=True)
                there = self.program(programs.fetched("win32"), "ffmpeg.exe")
                self.assertTrue(there.is_relative_to(home))
                self.assertEqual(programs.find("ffmpeg", "win32"), str(there))

    def test_on_a_mac_a_name_is_also_looked_for_where_homebrew_links_it(self):
        """A terminal that was open when Homebrew was installed lacks the directory on its `PATH`,
        and so can a command that is given over SSH."""
        silicon, intel = self.root / "opt" / "bin", self.root / "local" / "bin"
        for made in (silicon, intel):
            made.mkdir(parents=True)
        self.enterContext(mock.patch.object(programs, "HOMEBREW", (str(silicon), str(intel))))
        self.assertIsNone(programs.find("ffmpeg", "darwin"))
        of_intel = self.program(intel, "ffmpeg" + EXE)
        self.assertFound(programs.find("ffmpeg", "darwin"), of_intel)
        self.assertFound(programs.find("ffmpeg", "darwin", str(self.root)), of_intel)
        of_silicon = self.program(silicon, "ffmpeg" + EXE)
        self.assertFound(programs.find("ffmpeg", "darwin"), of_silicon)
        with mock.patch.object(programs, "sys", mock.Mock(platform="darwin")):
            self.assertFound(programs.find("ffmpeg"), of_silicon)
        for system in ("linux", "win32"):
            self.assertIsNone(programs.find("ffmpeg", system), "no other system looks there")
        # The settings named one file, so a path is not looked for there by its last part.
        self.assertIsNone(programs.find(str(self.root / "missing" / "ffmpeg"), "darwin"))
        self.assertFound(programs.find("ffmpeg", "darwin", str(intel)), of_intel)
        here = self.program(self.bin, "ffmpeg" + EXE)
        self.assertFound(programs.find("ffmpeg", "darwin"), here)

    def test_the_two_places_are_those_of_homebrew(self):
        self.assertEqual(tests.HOMEBREW, ("/opt/homebrew/bin", "/usr/local/bin"))
        self.assertFalse([place for place in programs.HOMEBREW if os.path.exists(place)],
                         "the tests look into none that is there")

    def test_no_other_system_looks_among_the_links(self):
        for name in ("ffmpeg", "ffmpeg.exe"):
            self.program(self.links, name)
        for system in ("linux", "darwin"):
            self.assertIsNone(programs.find("ffmpeg", system))
        with mock.patch.object(programs, "sys", mock.Mock(platform="linux")):
            self.assertIsNone(programs.find("ffmpeg"), "this system is the default")


class OfHermes(Computer):
    """A Hermes agent has brought an ffmpeg of its own, whose version is in its path, and put that
    directory first on the `PATH` of its shell."""

    AGENTS = os.path.join("tools", "ffmpeg-9.0.1-linux-x64", "bin")

    def setUp(self):
        super().setUp()
        self.home = self.root / "account"
        self.enterContext(mock.patch.dict(os.environ, {
            "HOME": str(self.home), "USERPROFILE": str(self.home)}))
        os.environ.pop("HERMES_HOME", None)

    def brought(self, home, name="ffmpeg"):
        """The program that the agent with this home has brought, first on the `PATH`."""
        there = Path(home) / self.AGENTS
        there.mkdir(parents=True, exist_ok=True)
        os.environ["PATH"] = os.pathsep.join((str(there), str(self.bin)))
        return self.program(there, name + EXE)

    def homes(self):
        """The homes that Hermes goes by, each with a word for it."""
        yield "the home of the account", self.home / ".hermes"
        yield "Windows", self.root / "Local" / "hermes"
        elsewhere = self.root / "an agent's"
        os.environ["HERMES_HOME"] = str(elsewhere)
        yield "HERMES_HOME", elsewhere

    def test_what_an_agent_has_brought_is_passed_over_for_every_name_on_every_system(self):
        for where, home in self.homes():
            for name in ("ffmpeg", "ffprobe", "tesseract"):
                hers = self.brought(home, name)
                for system in ("linux", "darwin", "win32", None):
                    with self.subTest(where, name=name, system=system):
                        self.assertIsNone(programs.find(name, system))
                        self.assertFound(programs.of_hermes(name), hers)

    def test_the_computers_own_behind_it_is_found(self):
        self.brought(self.home / ".hermes")
        here = self.program(self.bin, "ffmpeg" + EXE)
        for system in ("linux", "darwin", "win32"):
            self.assertFound(programs.find("ffmpeg", system), here)
        self.assertEqual(programs.ffprobe_for("ffmpeg"), "ffprobe", "hers is not taken for it")

    def test_what_winget_has_installed_is_found_behind_it(self):
        self.brought(self.root / "Local" / "hermes")
        link = self.program(self.links, "ffmpeg.exe")
        self.assertEqual(programs.find("ffmpeg", "win32"), str(link))

    def test_a_path_that_somebody_has_named_is_taken(self):
        hers = str(self.brought(self.home / ".hermes"))
        self.assertEqual(programs.find(hers), hers)
        self.assertIsNone(programs.of_hermes(hers))

    @unittest.skipIf(os.name == "nt", "an account of Windows may not make links")
    def test_a_link_to_it_is_passed_over_too(self):
        """It leads nowhere once the agent has another version."""
        os.symlink(self.brought(self.home / ".hermes"), self.bin / "ffmpeg")
        os.environ["PATH"] = str(self.bin)
        self.assertIsNone(programs.find("ffmpeg"))
        self.assertEqual(programs.of_hermes("ffmpeg"), str(self.bin / "ffmpeg"))
        os.environ["PATH"] = ""
        with mock.patch.object(programs, "HOMEBREW", (str(self.bin),)):
            self.assertIsNone(programs.find("ffmpeg", "darwin"))

    def test_a_directory_of_a_like_name_is_no_home_of_an_agent(self):
        for name in (".hermes-tools", "hermes", ".hermes.old"):
            here = self.brought(self.home / name)
            self.assertFound(programs.find("ffmpeg"), here)
            self.assertIsNone(programs.of_hermes("ffmpeg"))

    def test_another_path_than_this_process_has_is_looked_on(self):
        hers = self.brought(self.home / ".hermes")
        here = self.program(self.bin, "ffmpeg" + EXE)
        os.environ["PATH"] = ""
        self.assertIsNone(programs.find("ffmpeg"))
        self.assertFound(programs.find("ffmpeg", None, str(self.bin)), here)
        both = os.pathsep.join((str(hers.parent), str(self.bin)))
        self.assertFound(programs.find("ffmpeg", None, both), here)
        self.assertIsNone(programs.find("ffmpeg", None, str(hers.parent)))


class Probe(unittest.TestCase):
    """Which `ffprobe` goes with an `ffmpeg`."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = directory.name

    def test_the_probe_beside_the_encoder_is_preferred(self):
        with mock.patch.object(programs, "find", lambda name: None):
            self.assertEqual(programs.ffprobe_for("ffmpeg"), "ffprobe")   # neither is found
            for suffix in ("", ".exe"):
                ffmpeg = os.path.join(self.tmp, "ffmpeg" + suffix)
                self.assertEqual(programs.ffprobe_for(ffmpeg), "ffprobe")    # none beside it
                beside = os.path.join(self.tmp, "ffprobe" + suffix)
                Path(beside).touch()
                self.assertEqual(programs.ffprobe_for(ffmpeg), beside)
                os.remove(beside)

    def test_a_name_is_looked_up_before_the_probe_is_looked_for_beside_it(self):
        """The probe is the one beside the ffmpeg that was found, and else the one that is
        found by its own name."""
        links = os.path.join(self.tmp, "links")
        os.mkdir(links)
        found = {"ffmpeg": os.path.join(links, "ffmpeg.exe"), "ffprobe": "/elsewhere/ffprobe"}
        with mock.patch.object(programs, "find", found.get):
            self.assertEqual(programs.ffprobe_for("ffmpeg"), "/elsewhere/ffprobe")
            Path(links, "ffprobe.exe").touch()
            self.assertEqual(programs.ffprobe_for("ffmpeg"), os.path.join(links, "ffprobe.exe"))


if __name__ == "__main__":
    unittest.main()


class Quiet(unittest.TestCase):
    """What a start of a program is given so that no console window opens for it."""

    def test_on_windows_a_program_is_started_without_a_window(self):
        self.assertEqual(programs.quiet("win32"), {"creationflags": 0x08000000})

    def test_no_other_system_is_given_anything(self):
        for platform in ("linux", "darwin"):
            self.assertEqual(programs.quiet(platform), {})

    def test_this_system_is_meant_unless_another_is_named(self):
        self.assertEqual(programs.quiet(), programs.quiet(sys.platform))

    def test_a_program_starts_with_what_this_system_is_given(self):
        done = subprocess.run([sys.executable, "-c", ""], **programs.quiet())
        self.assertEqual(done.returncode, 0)
