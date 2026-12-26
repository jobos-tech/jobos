"""The tests that need a Chrome all find the same one, wherever a computer has it.

Those of the reader's scripts (`tests/reader_chrome.py`) and those of the server's page
(`tests/test_page_browser.py`) are run in it or skipped together. Nothing here starts one.
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import reader_chrome, test_page_browser

ON_THE_PATH = ("google-chrome", "chromium", "chromium-browser", "chrome")
APPLICATION = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


class OneChrome(unittest.TestCase):
    """A computer whose `PATH` leads to one empty directory, and whose `/Applications` is
    another one of this test."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.enterContext(mock.patch.dict(os.environ, {"PATH": str(self.bin)}))
        os.environ.pop(reader_chrome.VARIABLE, None)
        for owner, name in ((os.path, "exists"), (os.path, "isdir"), (os, "access")):
            self.enterContext(mock.patch.object(owner, name, self.looking(getattr(owner, name))))

    def looking(self, real):
        """`real`, which looks at a path, with the applications of this test for the Mac's."""
        def look(path, *rest):
            asked = str(path)
            if asked.startswith("/Applications/"):
                path = self.root / asked[1:]
            return real(path, *rest)
        return look

    def program(self, path):
        """Put a program there. On the `PATH` of a Windows it has the ending of one."""
        if os.name == "nt" and path.parent == self.bin:
            path = path.with_suffix(".bat")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
        path.chmod(0o755)
        return path

    def assertFinds(self, program):
        """Both find `program`, which is None where there is none to be found."""
        found = [str(path) if path else None
                 for path in (test_page_browser.chrome(), reader_chrome.find())]
        self.assertEqual([path and os.path.normcase(path) for path in found],
                         [program and os.path.normcase(str(program))] * 2)

    def test_on_the_path_by_each_of_its_names(self):
        for name in ON_THE_PATH:
            with self.subTest(name):
                program = self.program(self.bin / name)
                self.assertFinds(program)
                self.assertIn(name, reader_chrome.MISSING, "the reason for a skip names it")
                program.unlink()

    @unittest.skipIf(os.name == "nt", "Windows finds no program whose name has no ending "
                     "such as .exe, so the application of a Mac cannot stand there")
    def test_among_the_applications_of_a_mac(self):
        self.program(self.root / APPLICATION[1:])
        self.assertFinds(APPLICATION)
        self.assertIn("/Applications", reader_chrome.MISSING, "the reason for a skip names it")

    def test_in_the_variable_before_all_others(self):
        self.program(self.bin / "google-chrome")
        self.program(self.root / APPLICATION[1:])
        named = self.program(self.root / "elsewhere" / "my-browser.bat")
        with mock.patch.dict(os.environ, {reader_chrome.VARIABLE: str(named)}):
            self.assertFinds(named)

    def test_nowhere(self):
        self.assertFinds(None)

    def test_a_program_that_the_pages_tests_would_not_start_is_not_started_for_the_reader(self):
        self.program(self.bin / "google-chrome-stable")
        self.assertFinds(None)

    def test_a_variable_that_names_no_program_is_not_passed_over(self):
        self.program(self.bin / "google-chrome")
        with mock.patch.dict(os.environ, {reader_chrome.VARIABLE: str(self.root / "gone")}):
            self.assertIsNone(reader_chrome.find())


if __name__ == "__main__":
    unittest.main()
