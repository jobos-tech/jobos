"""What `jobos client check` and `jobos setup` say of the recorder's needs: the same line for each
need, and the same sentence for what follows from them.

The settings name the modules of JobOS or one of the stand-in packages of
`tests/test_recorder_modules_check.py`. What JobOS's own module needs on this computer is a list
that a test makes.
"""

import contextlib
import io
import unittest
from unittest import mock

from jobos import setup
from jobos.client import cli as client_cli
from jobos.client.recorder import needs
from tests import test_recorder_modules_check as checks
from tests import test_setup as first_runs

THERE = needs.Need("a sound server", True, "/usr/bin/pactl")
LACKS = needs.Need("a screen", False, "log in at one")
UNKNOWN = (f"unknown  the capture module stand-in of the package {checks.PACKAGE} 1.0: it records "
           "here, and JobOS cannot check what it needs")

CASES = {
    "all is there": (
        {}, [THERE], 0, "This computer has what the recorder needs."),
    "what a module needs is not known": (
        {"capture": "stand-in"}, [], 0, "Nothing that JobOS can check is missing."),
    "a need of JobOS's own module is missing": (
        {}, [THERE, LACKS], 1,
        "1 of 3 missing. The recorder starts all the same, and records once they are there."),
    "a need of a package's module is missing": (
        {"capture": "says"}, [], 1, "1 of 3 missing. The recorder records once they are there."),
    "the module cannot be used": (
        {"capture": "camera"}, [], 1,
        "1 of 2 missing. The recorder does not start without its capture module."),
}
"""For each case the settings, what JobOS's own module needs beside ffmpeg, the status of
`jobos client check`, and the sentence."""


class Case(checks.Case):
    """A Linux computer whose settings and needs the test makes, looked at by the command and by the
    setup. It has no `apt`, whatever the computer has on which the test runs, so the sentence on the
    start is the last line."""

    def setUp(self):
        super().setUp()
        self.needed = []        # what JobOS's own module needs, beside ffmpeg
        for target, name, put in ((client_cli, "_system", lambda: "linux"),
                                  (needs, "_has_manager", lambda system: False),
                                  (needs, "_linux", lambda cfg, ffmpeg: list(self.needed))):
            self.enterContext(mock.patch.object(target, name, put))

    def by_the_command(self):
        """The status of `jobos client check` and its lines."""
        code, lines, err = self.client("check")
        self.assertEqual(err, "")
        return code, lines

    def by_the_setup(self, *answers):
        """The lines of the setup's step that looks at the needs, for a person who gives
        `answers` or, without any, for nobody who can be asked."""
        self.packages.restart()
        self.person = first_runs.Person(answers, terminal=bool(answers))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            goes_on = setup.Setup(self.person, None, job="Acme Ltd", system="linux").check()
        self.assertEqual((goes_on, err.getvalue(), self.person.answers), (True, "", []))
        return out.getvalue().splitlines()


class TheSame(Case):
    def test_both_say_the_same_sentence_in_each_of_the_five_cases(self):
        for name, (settings, needed, status, sentence) in CASES.items():
            with self.subTest(name):
                self.configure(**settings)
                self.needed = needed
                code, lines = self.by_the_command()
                self.assertEqual((code, lines[-1]), (status, sentence))
                self.assertEqual(self.by_the_setup()[-1], sentence)

    def test_the_setup_shows_the_commands_line_of_all_that_was_not_found(self):
        """That is what is missing and what could not be looked into, in the command's order."""
        for name, (settings, needed, _, _) in CASES.items():
            with self.subTest(name):
                self.configure(**settings)
                self.needed = needed
                shown = [line for line in self.by_the_command()[1]
                         if not line.startswith("ok       ")]
                self.assertEqual(self.by_the_setup(), shown)
        self.configure(capture="stand-in")
        with mock.patch.object(needs.programs, "find", return_value=None):
            missing, unknown, _ = self.by_the_setup()
        self.assertTrue(missing.startswith("missing  ffmpeg: install it "), missing)
        self.assertEqual(unknown, UNKNOWN)

    def test_nobody_is_asked_anything_about_a_need_that_is_not_known(self):
        """The setup goes on, as where all is there. It offers something only for what is
        missing."""
        self.configure(capture="stand-in")
        person = first_runs.Person(terminal=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            goes_on = setup.Setup(person, None, job="Acme Ltd", system="linux").check()
        self.assertEqual((goes_on, person.questions), (True, []))
        self.assertEqual(out.getvalue().splitlines(), [
            UNKNOWN, "Nothing that JobOS can check is missing."])

    def test_the_offers_for_what_is_missing_are_those_from_before(self):
        self.configure(capture="says")
        said = self.by_the_setup("check again", "Go on without it.")
        self.assertEqual(self.person.questions, ["JobOS installs nothing itself. What now?"] * 2)
        self.assertEqual(said.count(CASES["a need of a package's module is missing"][-1]), 2)


if __name__ == "__main__":
    unittest.main()
