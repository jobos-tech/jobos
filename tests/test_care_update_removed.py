"""What an install over JobOS has removed that somebody had put beside it: `jobos update --removed`
names it to the install scripts, with the line for uv that brings back all that was there."""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import about, app_control, cli, words
from tests.test_about import receipt

MAIN = "https://github.com/jobos-tech/jobos/archive/refs/heads/main.tar.gz"

JOBOS = '{ name = "jobos", url = "https://example.com/jobos.tar.gz" }'

PASS = '{ name = "jobos-pass-minutes", directory = "/home/you/minutes" }'

RECOGNIZERS = ('{ name = "rapidocr", specifier = "==3.10.1" }', '{ name = "onnxruntime" }',
               '{ name = "faster-whisper" }')

READ = "--with rapidocr==3.10.1 --with onnxruntime --with faster-whisper"

SAID = ("uv keeps beside JobOS only what an install names, and this one has removed {}. This line "
        "brings back all that was there. Run it before anything else:\n\n"
        "    uv tool install --python 3.13 {} " + MAIN + "\n\n")

UNTOLD = ("uv keeps beside JobOS only what an install names, and this one has removed {}. uv's "
          "receipt does not say all that JobOS needs to name a line for it. Install it again as you "
          "did before, before anything else.\n\n")


class Removed(unittest.TestCase):
    """The JobOS that has just been installed, with nothing beside it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        tool = self.tmp / "tools" / "jobos"
        tool.mkdir(parents=True)
        (tool / "uv-receipt.toml").write_text(receipt(), encoding="utf-8")
        for patch in (mock.patch.object(sys, "prefix", str(tool)),
                      mock.patch.object(about, "origin",
                                        lambda: {"url": MAIN, "archive_info": {}}),
                      mock.patch.object(about, "line_start", lambda: ""),
                      # With Smart App Control on, the line has more words (test_app_control.py).
                      mock.patch.object(app_control, "state", lambda: 0)):
            patch.start()
            self.addCleanup(patch.stop)

    def says(self, *entries, text=None):
        """The status and the output of the command, after a JobOS that uv held with these entries,
        or whose receipt was this text."""
        text = receipt(", ".join((JOBOS, *entries))) if text is None else text
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"JOBOS_RECEIPT": text,
                                          "JOBOS_HOME": str(self.tmp / "home")}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["update", "--removed"])
        self.assertEqual(err.getvalue(), "")
        self.assertFalse((self.tmp / "home").exists(), "it only says something")
        return code, out.getvalue()

    def test_a_package_that_somebody_added_is_named_with_the_line_that_brings_it_back(self):
        self.assertEqual(self.says(PASS), (0, SAID.format(
            "jobos-pass-minutes", "--with /home/you/minutes")))

    def test_the_line_has_the_recognizers_as_well(self):
        """uv would remove them again otherwise."""
        self.assertEqual(self.says(*RECOGNIZERS, PASS), (0, SAID.format(
            "jobos-pass-minutes and what reads the words", f"{READ} --with /home/you/minutes")))
        self.assertEqual({package for each in words.PACKAGES.values() for package in each},
                         set(READ.split()) - {"--with"})

    def test_each_is_given_to_uv_as_it_was_before(self):
        code, out = self.says(
            '{ name = "one", editable = "/home/you/one" }',
            '{ name = "two", extras = ["a", "b"], specifier = ">=2" }',
            '{ name = "three", git = "https://user:secret@example.com/three?rev=main#0123" }')
        self.assertEqual((code, out), (0, SAID.format("one, two and three", (
            '--with-editable /home/you/one --with "two[a,b]>=2" '
            "--with git+https://example.com/three@main"))))

    def test_of_the_recognizers_alone_the_script_speaks_itself(self):
        self.assertEqual(self.says(*RECOGNIZERS), (1, ""))

    def test_where_nothing_was_there_or_the_receipt_is_none_nothing_is_said(self):
        self.assertEqual(self.says(), (1, ""))
        for text in ("", "\x00".replace("\x00", "= ["), "[tool]", "[tool]\nrequirements = 7"):
            with self.subTest(text):
                self.assertEqual(self.says(text=text), (1, ""))

    def test_a_package_that_is_there_again_is_not_removed(self):
        """As where the script is run once more after the line."""
        Path(sys.prefix, "uv-receipt.toml").write_text(receipt(f"{JOBOS}, {PASS}"), encoding="utf-8")
        self.assertEqual(self.says(PASS), (1, ""))

    def test_without_the_place_that_a_package_came_from_no_line_is_named(self):
        """Another one's package can have its name in the public index."""
        for option in ('index = [{ url = "https://pypi.example.com/simple" }]',
                       'find-links = ["file:///home/you/wheels"]', "no-index = true"):
            with self.subTest(option):
                text = receipt(f"{JOBOS}, {PASS}") + f"\n[tool.options]\n{option}\n"
                self.assertEqual(self.says(text=text), (1, UNTOLD.format("jobos-pass-minutes")))

    def test_an_entry_of_a_form_that_is_not_known_is_named_without_a_line(self):
        self.assertEqual(self.says('{ name = "four", marker = "python_version > \'3\'" }'),
                         (1, UNTOLD.format("four")))


if __name__ == "__main__":
    unittest.main()
