"""`jobos client allow` where the recorder's settings name the capture module of a package. The
command asks for what the modules of JobOS need, so it asks for nothing there and says so. `jobos
setup` asks through the same code.
"""

import contextlib
import io
import json
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, paths, setup
from jobos.client import cli as client_cli
from jobos.client import pairing
from jobos.client.recorder import macos, windows
from jobos.client.recorder import modules as M
from tests import test_recorder_modules_check as checks
from tests import test_setup as first_runs

ALLOW = client_cli._allow       # the command itself, which the setup's stand-in computer replaces


def nothing(name):
    """What the command says, for a setting `capture` with this value."""
    return (f"Nothing is asked: the recorder's settings name {name!r}, a capture module of a "
            "package, and `jobos client allow` asks only for what the modules of JobOS need.")


class Asked(Exception):
    """Raised by what stands in for the desktop and for macOS once one of them is asked."""


def application(directory):
    """A helper application in `directory`: the place of its program."""
    program = Path(directory, "JobOS.app", "Contents", "MacOS", "JobOS")
    program.parent.mkdir(parents=True)
    program.touch()
    return str(program)


class TheCommand(checks.Case):
    def setUp(self):
        super().setUp()
        self.app = application(self.tmp)
        self.enterContext(mock.patch.object(files, "write_json", side_effect=Asked))
        self.enterContext(mock.patch.object(macos, "ask", side_effect=Asked))

    def recorder_runs(self):
        ring = pairing.ring_dir(paths.prepare(paths.dirs()))
        ring.mkdir(parents=True, exist_ok=True)
        (ring / "status.json").write_text(json.dumps({
            "written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}), encoding="utf-8")

    def allow(self, system):
        with mock.patch.object(client_cli, "_system", lambda: system):
            return self.client("allow")

    def test_on_linux_and_on_macos_it_says_that_nothing_is_asked(self):
        """Also of a recorder that does not run, which could not ask."""
        self.configure(capture="stand-in", app=self.app)
        for runs in (False, True):
            if runs:
                self.recorder_runs()
            for system in ("linux", "darwin"):
                with self.subTest(system, runs=runs):
                    self.assertEqual(self.allow(system), (0, [nothing("stand-in")], ""))

    def test_no_module_is_loaded_and_no_package_is_read_for_it(self):
        self.configure(capture="stand-in")
        with mock.patch.object(M, "_points", side_effect=AssertionError("the group is read")):
            self.assertEqual(self.allow("linux")[0], 0)
        self.assertEqual(self.packages.notes("imported"), [])

    def test_a_word_that_stands_for_nothing_is_shown_as_the_settings_have_it(self):
        """Whether there is such a module is said by the recorder and by the check."""
        for word in ("camera", "Auto", "", None, 7):
            with self.subTest(word):
                self.configure(capture=word)
                self.assertEqual(self.allow("linux"), (0, [nothing(word)], ""))

    def test_the_module_of_jobos_has_the_system_asked(self):
        self.recorder_runs()
        for settings in ({}, {"capture": "auto"}):
            self.configure(app=self.app, **settings)
            for system in ("linux", "darwin"):
                with self.subTest(system, settings=settings), self.assertRaises(Asked):
                    self.allow(system)

    def test_windows_keeps_its_own_sentence(self):
        self.configure(capture="stand-in")
        with mock.patch.object(windows, "microphone_allowed", lambda: True):
            self.assertEqual(self.allow("win32"), (0, [
                "Nothing to allow: Windows lets a program record the screen and the sound without "
                "asking."], ""))

    def test_a_microphone_that_is_switched_off_on_windows_is_said_with_its_switch(self):
        """Whether a recorder runs or not: Windows itself is asked."""
        with mock.patch.object(windows, "microphone_allowed", lambda: False):
            self.assertEqual(self.allow("win32"), (0, [
                "Windows does not let desktop apps use the microphone, so your own voice is not "
                "recorded. Switch it on in Settings, under Privacy & security, Microphone. The "
                "screen and the sound that the computer plays are recorded without it."], ""))


class TheSetup(first_runs.Computer):
    """A recorder that waits for the person, in the word that JobOS's own modules have for it,
    and settings that name another module."""

    def setUp(self):
        super().setUp()
        self.gate = "consent_needed"
        self.app = application(self.tmp)
        self.configure(json.dumps({"capture": "camera", "app": self.app}))
        self.enterContext(mock.patch.object(client_cli, "_allow", ALLOW))
        self.enterContext(mock.patch.object(macos, "ask", side_effect=Asked))

    def configure(self, text):
        (self.dirs.config / "recorder.json").write_text(text, encoding="utf-8")

    def step(self, system, started):
        """The setup's step that has the system asked, after the recorder was `started` at
        login or by hand: whether it goes on, what it printed and what went to the errors."""
        flow = setup.Setup(first_runs.Person(), self.starts, job="Acme Ltd", system=system,
                           clock=self.clock, sleep=self.clock.sleep)
        flow.dirs, flow.started["client"] = self.dirs, started
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(client_cli, "_system", lambda: system), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            goes_on = flow.allow()
        return goes_on, out.getvalue(), err.getvalue()

    def test_it_says_what_the_command_says_and_announces_no_question(self):
        for system in ("linux", "darwin"):
            for started in ("login", "hand"):
                with self.subTest(system, started=started):
                    self.assertEqual(self.step(system, started),
                                     (True, nothing("camera") + "\n", ""))

    def test_it_goes_on_to_wait_for_the_recorder(self):
        self.clock.after(30, lambda: self.recorder("recording"))
        with mock.patch.object(client_cli, "_system", lambda: "linux"):
            code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertInOrder(out, ["Waiting for the recorder to record.\n", nothing("camera"),
                                 "The recorder is recording the screen and the sound.\n"])
        self.assertEqual(out.count("Nothing is asked"), 1)
        self.assertNotIn("has to be asked", out)

    def test_settings_that_cannot_be_read_by_then_are_said_by_the_command(self):
        self.configure("[1, 2]")
        for started in ("login", "hand"):
            goes_on, out, err = self.step("darwin", started)
            self.assertEqual((goes_on, out), (False, ""))
            self.assertTrue(err.startswith(
                f"jobos: cannot read {self.dirs.config / 'recorder.json'}: "), err)


if __name__ == "__main__":
    unittest.main()
