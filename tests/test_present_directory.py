"""No program is taken out of the directory in which somebody types (`programs.which`,
`programs.look_on_the_path_alone`). Windows looks there first, so whoever can put a file into a
folder, such as that of the downloads, would have it started by a `jobos` that is typed there."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import accounts, autostart, connect, hermes, programs, update
from jobos.client.reader import browser
from jobos.client.recorder import needs

TREE = Path(__file__).resolve().parent.parent
NAMES = ("ffmpeg", "ffprobe", "uv", "hermes", "winget", "claude", "npm", "chrome-use", "tesseract")


class Folder(unittest.TestCase):
    """A folder in which programs lie under the names that JobOS starts, and the process in it. Each
    is a program of Windows that says something and ends."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.folder, self.bin = self.root / "Downloads", self.root / "bin"
        for made in (self.folder, self.bin):
            made.mkdir()
        self.program = Path(shutil.which("where" if os.name == "nt" else "true"))
        for name in NAMES:
            shutil.copy(self.program, self.folder / (name + self.program.suffix))
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.folder)
        self.enterContext(mock.patch.dict(os.environ, {
            "PATH": str(self.bin), "LOCALAPPDATA": str(self.root), "JOBOS_HOME": str(self.root)}))
        os.environ.pop(programs.PATH_ALONE, None)
        # Where Homebrew and others put their programs, this computer can have some.
        self.enterContext(mock.patch.object(programs, "HOMEBREW", (str(self.bin),)))
        self.enterContext(mock.patch.object(accounts, "SYSTEM_PLACES", ()))

    def starts(self, name: str) -> bool:
        """Whether this process can start a program by its bare name."""
        try:
            subprocess.run([name], stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        except FileNotFoundError:
            return False
        return True


class NoProgramOfTheFolder(Folder):
    def test_none_is_found(self):
        for name in NAMES:
            with self.subTest(name=name):
                self.assertIsNone(programs.which(name))
                self.assertIsNone(programs.find(name))
                self.assertIsNone(programs.of_hermes(name))

    def test_nor_by_the_parts_of_jobos_that_look_for_one(self):
        home = self.root / "home"
        with mock.patch.object(Path, "home", return_value=home):
            for what, found in {
                "Hermes": hermes.program(), "uv": update._uv(),
                "an agent": connect.program("claude"), "Claude": accounts._claude(),
                "Claude of npm": accounts._claude_of_npm(),
                "a tool of the system": autostart.program("ffmpeg"),
                "the browser tool": browser.program(home=home, env={"PATH": str(self.bin)}),
                "winget": needs._has_manager("win32"),
            }.items():
                with self.subTest(what):
                    self.assertFalse(found)

    def test_one_on_the_path_is(self):
        there = Path(shutil.copy(self.program, self.bin / ("ffmpeg" + self.program.suffix)))
        for found in (programs.which("ffmpeg"), programs.which("ffmpeg" + self.program.suffix),
                      programs.which("ffmpeg", str(self.bin)), programs.find("ffmpeg")):
            self.assertTrue(found and os.path.samefile(found, there), found)
        self.assertTrue(os.path.isabs(programs.which("ffmpeg")))

    def test_one_that_is_named_with_its_directory_is(self):
        here = os.path.join(".", "ffmpeg" + self.program.suffix)
        self.assertEqual(programs.which(here), here)

    def test_where_the_person_has_named_the_present_directory_on_the_path_it_is_looked_into(self):
        os.environ["PATH"] = os.pathsep.join((str(self.bin), "."))
        self.assertTrue(os.path.samefile(programs.which("ffmpeg"),
                                         "ffmpeg" + self.program.suffix))


class AsOnWindows(unittest.TestCase):
    """What `programs.which` makes on Windows of an answer of `shutil.which`, on every system."""

    class Os:
        """The module `os` as `programs` sees it there."""

        name = "nt"

        def __getattr__(self, what):
            return getattr(os, what)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.bin = Path(directory.name).resolve()
        (self.bin / "ffmpeg.EXE").write_bytes(b"")
        self.enterContext(mock.patch.dict(os.environ, {
            "PATH": str(self.bin), "PATHEXT": os.pathsep.join((".COM", ".EXE"))}))
        self.enterContext(mock.patch.object(programs, "os", self.Os()))

    def which(self, found: str | None, path: str | None = None) -> str | None:
        """What is found where `shutil.which` gives this answer."""
        with mock.patch.object(shutil, "which", return_value=found) as asked:
            answer = programs.which("ffmpeg", path)
        asked.assert_called_once_with("ffmpeg", path=path)
        return answer

    def test_its_answer_counts_also_where_a_test_gives_it(self):
        """The computers that other tests make up say in this way which programs they have. The one
        on the `PATH` here is that of the computer on which the tests run."""
        for found in (None, "/there/ffmpeg"):
            self.assertEqual(self.which(found), found)

    def test_one_in_the_present_directory_is_passed_over_for_one_on_the_path(self):
        for here in ("ffmpeg.EXE", os.path.join(os.curdir, "ffmpeg.EXE")):
            with self.subTest(here=here):
                self.assertEqual(self.which(here), str(self.bin / "ffmpeg.EXE"))
                self.assertIsNone(self.which(here, str(self.bin / "elsewhere")))


@unittest.skipUnless(os.name == "nt", "Windows alone looks into the present directory")
class OnWindows(Folder):
    def test_an_empty_place_on_the_path_is_none(self):
        """The `PATH` of Windows often ends with a semicolon, and Python takes what is behind it for
        the present directory."""
        os.environ["PATH"] = f"{self.bin}{os.pathsep}"
        for name in NAMES:
            self.assertIsNone(programs.which(name), name)

    def test_it_would_be_started_by_its_bare_name_and_is_not_any_more(self):
        self.assertTrue(self.starts("ffmpeg"), "this is how Windows does it")
        programs.look_on_the_path_alone()
        self.assertFalse(self.starts("ffmpeg"))

    def test_a_command_of_jobos_starts_none(self):
        """`jobos client check` starts the ffmpeg that it finds, and says which one that is."""
        done = subprocess.run(
            [sys.executable, "-P", "-m", "jobos", "client", "check"], stdin=subprocess.DEVNULL,
            env={**os.environ, "PYTHONPATH": str(TREE)}, capture_output=True, timeout=120)
        said = (done.stdout + done.stderr).decode("utf-8", "replace").lower()
        self.assertIn("ffmpeg", said)
        self.assertNotIn("ffmpeg.exe", said)

    def test_a_person_who_has_set_the_variable_keeps_it(self):
        with mock.patch.dict(os.environ, {programs.PATH_ALONE: "1"}):
            programs.look_on_the_path_alone()
            self.assertEqual(os.environ[programs.PATH_ALONE], "1")

    def test_a_program_that_is_given_variables_does_not_see_that_of_jobos(self):
        def server(*words: str) -> str:
            done = subprocess.run([sys.executable, "-P", "-m", "jobos", "server", *words],
                                  stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                  timeout=120)
            self.assertEqual(done.returncode, 0, done.stderr)
            return done.stdout

        self.enterContext(mock.patch.dict(os.environ, {
            "PYTHONPATH": str(TREE), "PATH": str(Path(sys.executable).parent)}))
        server("job", "add", "acme")
        asks = "env", "run", "acme", "--", "python", "-c", (
            f"import os; print({programs.PATH_ALONE!r} in os.environ)")
        self.assertEqual(server(*asks), "False\n")
        os.environ[programs.PATH_ALONE] = "1"
        self.assertEqual(server(*asks), "True\n")

    def test_what_python_finds_elsewhere_is_found_too(self):
        """The programs of Windows and those of its store, which are no ordinary files."""
        os.chdir(self.root)
        self.assertTrue(PATH)
        with mock.patch.dict(os.environ, {"PATH": PATH}):
            for name in ("powershell", "cmd", "where", "winget", "python", "git", "curl"):
                with self.subTest(name=name):
                    found = shutil.which(name)
                    self.assertEqual(os.path.normcase(programs.which(name) or ""),
                                     os.path.normcase(os.path.abspath(found) if found else ""))


PATH = os.environ.get("PATH", "")


if __name__ == "__main__":
    unittest.main()
