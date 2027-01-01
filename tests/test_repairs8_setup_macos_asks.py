"""How often a person is told on a Mac what macOS will ask before the recorder may record: once
by `jobos setup`, which has macOS asked itself, and once by `jobos client autostart on`, which
names the command that does.

The computer is that of `tests/test_setup.py`. What `autostart on` and `jobos client allow` say
is their own: only launchd and macOS are stand-ins.
"""

import contextlib
import io
import json
import re
import unittest
from unittest import mock

from jobos import autostart, cli, setup
from jobos.client import cli as client_cli
from jobos.client.recorder import macos
from tests import test_setup as stand_ins
from tests.test_macos_permissions import GOES_ON, NO_RESTART, NOT_ASKED, WAITS

ALLOW = client_cli._allow       # the command itself, which the stand-in computer replaces
BY_THE_APPLICATION = ("Started this way the recorder runs as the application JobOS, and macOS asks "
                      "its questions about recording about that application, not about the "
                      "terminal.")
THE_COMMAND = ("`jobos client allow` has macOS ask them: for the microphone (choose Allow), then "
               "for the screen (choose Open System Settings and turn JobOS on in the list "
               "there), and once more when the first recording starts (choose Allow).")

KEPT = "The recorder runs, but macOS does not let it record the screen."
SETUP_GOES_ON = GOES_ON.replace("jobos client allow", "jobos setup")
REFUSES = client_cli.MACOS_REFUSES.format("jobos client allow")
"""What a setup that can ask nobody says behind a wait that ended without the permission for the
screen."""


class Launchd(autostart._Launchd):
    """A Mac's way of starting a role at login, on which nothing is installed or started."""

    def ready(self):
        pass

    def exists(self):
        return False

    installed = exists

    def active(self):
        return False

    def install(self, start, active):
        pass

    def ffmpeg(self):
        return "/opt/homebrew/bin"


class Starts(stand_ins.Starts):
    """The stand-in that starts the roles in the test. What it says of one is what the setup's
    own starter says, which asks `autostart`."""

    def start(self, role):
        super().start(role)
        return setup.Starter().start(role)


class OnAMac(stand_ins.Computer):
    system = "darwin"

    def setUp(self):
        super().setUp()
        self.gate = "consent_needed"
        self.starts = Starts(self)
        self.asked = 0
        program = self.tmp / "JobOS.app" / "Contents" / "MacOS" / "JobOS"
        program.parent.mkdir(parents=True)
        program.touch()
        (self.dirs.config / "recorder.json").write_text(json.dumps({"app": str(program)}),
                                                        encoding="utf-8")
        for target, name, put in ((autostart, "_way", Launchd), (autostart, "_uid", lambda: 501),
                                  (autostart, "_came_up", lambda role: True),
                                  (autostart, "_refusal", lambda role: None),
                                  (client_cli, "_allow", ALLOW),
                                  (client_cli, "_system", lambda: "darwin"),
                                  (macos, "ask", self.macos_asks),
                                  (macos, "allowed", lambda app: {
                                      "screen": self.asked > 0,
                                      "microphone": "granted" if self.asked else "unknown"})):
            self.enterContext(mock.patch.object(target, name, put))

    def macos_asks(self, app, wait=True):
        """macOS shows its questions, and the person answers them with yes."""
        self.asked += 1
        self.recorder("recording")

    def of_the_question(self, said):
        """The lines that say what macOS asks, and those that say how to answer."""
        return ([line for line in said.splitlines() if re.search("macOS asks?\\b", line)],
                [line for line in said.splitlines() if "(choose Allow)" in line])


class TheSetup(OnAMac):
    def test_the_question_is_named_once(self):
        code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((code, err, self.asked), (0, "", 1))
        [asks], [answers] = self.of_the_question(out)
        self.assertEqual(asks, answers)
        self.assertIn("macOS asks about the application JobOS now", asks)
        self.assertNotIn("open -n", out)
        self.assertInOrder(out, [
            "The launchd agent tech.jobos.client", "The recorder was started now.\n",
            "macOS has to be asked before a program may record the screen and the microphone.\n",
            f"{asks}\n", "macOS lets JobOS record the screen",
            "The recorder is recording the screen and the sound.\n"])

    def test_where_macos_has_allowed_it_before_no_question_is_named(self):
        self.gate = "recording"
        code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((code, err, self.asked), (0, "", 0))
        self.assertEqual(self.of_the_question(out), ([], []))

    def not_answered(self, screen):
        """What the setup prints where macOS's question about the microphone still stands once it
        has waited for the answers. `screen` is whether macOS lets JobOS record the screen."""
        told = {"screen": screen, "microphone": "unknown"}
        with mock.patch.object(macos, "allowed", lambda app: told), \
                mock.patch.object(macos, "ask",
                                  lambda app, wait: screen and self.recorder("recording")):
            code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((code, (out + err).count(NO_RESTART)), (0, 1))
        return out, err

    def test_while_the_question_about_the_microphone_stands_the_mac_is_not_to_be_restarted(self):
        out, err = self.not_answered(screen=True)
        self.assertEqual(err, "")
        self.assertInOrder(out, ["macOS's question about it still stands on the screen", NO_RESTART,
                                 "The recorder is recording the screen and the sound.\n"])

    def test_nor_where_macos_does_not_let_it_record_the_screen_yet(self):
        _, err = self.not_answered(screen=False)
        self.assertEqual(err, f"{REFUSES} {NO_RESTART}\n")
        self.assertTrue(err.endswith(f" {NO_RESTART}\n"), err)

    def after_a_deny(self, command, *answers, **options):
        """macOS tells the application nothing of a Deny, so the person ends the wait. A line above
        it says so, and what the setup says after it is what it says after five minutes. It names
        the one `command` that goes on, behind the wait and at its end. Returns all that."""
        told = {"screen": False, "microphone": "denied"}
        with mock.patch.object(macos, "allowed", lambda app: told), \
                mock.patch.object(macos, "ask", side_effect=KeyboardInterrupt):
            code, out, err = self.first_run(answers, job="Acme Ltd", wait=False, **options)
        self.assertEqual((code, err), (0, f"{client_cli.MACOS_REFUSES.format(command)}\n"))
        self.assertInOrder(out, [
            f"macOS asks about the application JobOS now, for what it may not do yet: "
            f"{client_cli.MACOS_SCREEN}. {NOT_ASKED}.\n{WAITS.format('the setup goes on')}\n\n"
            f"{KEPT}\n`jobos client status` says later",
            f"This computer is set up for Acme Ltd and is not recording now. What it records is "
            f"kept on this computer.\n{KEPT} {GOES_ON.replace('jobos client allow', command)}\n"])
        behind = out[out.index(KEPT):] + err
        for other in ("open already", "jobos client run` has"):
            self.assertNotIn(other, behind)
        return behind

    def test_after_a_deny_a_ctrl_c_ends_the_wait_and_the_setup_goes_on(self):
        behind = self.after_a_deny("jobos setup", None, None)
        self.assertNotIn("jobos client allow", behind, "a second command for the same")

    def test_a_setup_that_can_ask_nobody_names_the_command_that_has_macos_ask_all_the_same(self):
        """The next setup would ask nobody either."""
        self.after_a_deny("jobos client allow", yes=True)

    def test_a_recorder_in_a_terminal_is_said_to_need_that_terminals_permission(self):
        """The list in System Settings is of no use to it. The setup says what the status says."""
        self.clock.after(5, self.recorder)
        code, out, _ = self.first_run([None, "No: I start it myself"], job="Acme Ltd", wait=False)
        self.assertEqual(code, 0)
        self.assertEqual(out.count(f"{KEPT} Allow it with: jobos client allow\n"), 2)
        self.assertEqual(out.count("has the permissions of its terminal instead"), 2)
        self.assertNotIn(SETUP_GOES_ON, out)

    def test_of_a_logout_on_linux_the_command_tells_and_the_setup_does_not(self):
        """The recorder of this computer ends there too, so there is nothing to do."""
        answer = mock.Mock(returncode=0, stdout="no\n")
        with mock.patch.object(autostart, "_way", autostart._Systemd), \
                mock.patch.multiple(autostart._Systemd, ready=lambda way: None,
                                    current=lambda way: False, active=lambda way: False,
                                    install=lambda way, start, active: None), \
                mock.patch.object(autostart, "_ask", return_value=answer):
            by_the_setup, by_the_command = setup.Starter().start("server"), autostart.on("server")
        self.assertNotIn("log out", by_the_setup)
        self.assertEqual(by_the_command, (
            f"{by_the_setup}\nIt stops when you log out, because this account does not linger. "
            "`loginctl enable-linger` keeps it running."))


class TheCommand(OnAMac):
    """`jobos client autostart on` by itself: nobody else tells the person."""

    def said(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["client", "autostart", "on"]), 0)
        return out.getvalue()

    def test_it_names_the_command_that_has_macos_ask(self):
        self.assertEqual(self.said().splitlines()[1:], [
            "The recorder was started now.", BY_THE_APPLICATION, THE_COMMAND])
        self.assertEqual(self.asked, 0, "it does not ask by itself")

    def test_it_says_so_of_the_next_login_too(self):
        with mock.patch.object(autostart, "runs", lambda role: True):
            self.assertEqual(self.said().splitlines()[2:], [BY_THE_APPLICATION, THE_COMMAND])


if __name__ == "__main__":
    unittest.main()
