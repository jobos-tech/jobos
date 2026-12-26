"""What `jobos ROLE autostart on` says of a role that does not run within the seconds for which
it is looked for: one whose process is alive is slow, and one whose process has ended has
ended right after its start.

The account and the ways of starting a program at login are those of
`tests/test_repairs5_autostart.py`. What the stand-ins for `systemctl` and `launchctl` say of a
process is in the words of the real ones, as they were seen on Debian 13 and on macOS 27.2.
"""

import os
import unittest
from unittest import mock

from jobos import autostart
from jobos.client.recorder import macos
from tests import test_autostart as stand_ins
from tests import test_repairs5_autostart as accounts

NOUN = accounts.NOUN


def slow(role, seconds):
    """What `on` says of a role that is alive and does not run yet."""
    return (f"The {NOUN[role]} was started and had not come up within {seconds} seconds. `jobos "
            f"{role} autostart status` says later whether it runs.")


class NotUpYet:
    """The tests of `on` with a role that never says that it runs. A class for each system
    gives them its way: `process` has the system say what became of the role's process, and
    `printed` names the place of what the role printed."""

    def on(self, role):
        """`jobos ROLE autostart on` as the command, on an account without the entry: its
        status, output and errors."""
        autostart.off(role)
        with self.looking(False):
            self.seconds = autostart.STARTED_SECONDS
            return self.run_command(role, "autostart", "on")

    def test_a_role_that_is_alive_is_slow_and_that_is_no_failure(self):
        for role in autostart.ROLES:
            with self.subTest(role=role):
                self.process("alive")
                code, out, err = self.on(role)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(out.splitlines()[1], slow(role, self.seconds))
                self.assertNotIn("was started now", out)

    def test_a_role_that_has_ended_is_said_to_have_as_before(self):
        for role in autostart.ROLES:
            with self.subTest(role=role):
                self.process("ended")
                code, out, err = self.on(role)
                self.assertEqual(code, 1)
                self.assertEqual(err, f"jobos: the {NOUN[role]} ended right after its start. "
                                      f"{self.printed(role)}\n")
                self.assertEqual(len(out.splitlines()), 1, "the entry, and nothing else")

    def test_where_the_system_does_not_say_the_role_is_not_said_to_have_ended(self):
        for role in autostart.ROLES:
            for says in self.UNKNOWN:
                with self.subTest(role=role, says=says):
                    self.process(says)
                    code, out, err = self.on(role)
                    self.assertEqual((code, err), (0, ""))
                    self.assertEqual(out.splitlines()[1], slow(role, self.seconds))

    def test_what_the_systems_answer_is_taken_for(self):
        answers = {"alive": True, "ended": False, **dict.fromkeys(self.UNKNOWN)}
        for says, alive in answers.items():
            for role in autostart.ROLES:
                with self.subTest(says, role=role):
                    autostart.off(role)
                    self.process(says)
                    way = autostart._way(role)
                    way.install(start=True, active=False)
                    self.assertIs(way.alive(), alive)

    def test_a_role_that_comes_up_was_started_whatever_the_system_says(self):
        for says in ("alive", "ended", *self.UNKNOWN):
            autostart.off("server")
            with self.subTest(says), self.looking(False, True):
                self.process(says)
                self.assertEqual(autostart.on("server").splitlines()[1],
                                 "The server was started now.")


class WithSystemd(NotUpYet, accounts.Account):
    """Linux: systemd gives the number of the process that a unit started, and 0 where none
    is alive."""

    UNKNOWN = ("nothing", "a refusal")

    def process(self, says):
        os.environ["FAKE_PROCESS"] = says

    def printed(self, role):
        return f"`journalctl --user -u jobos-{role}.service` shows what it printed."

    def test_systemd_is_asked_about_the_unit_that_was_started(self):
        self.process("alive")
        self.on("client")
        self.assertIn(stand_ins.systemctl("show", "-p", "MainPID", "--value", stand_ins.CLIENT),
                      self.manager()["calls"])

    def test_a_login_in_which_systemd_is_gone_by_then_does_not_say(self):
        self.process("alive")
        way = autostart._way("client")
        self.assertIs(way.alive(), True)
        self.tools.remove("systemctl")
        self.assertIsNone(way.alive())


class WithLaunchd(NotUpYet, accounts.Account):
    """macOS: launchd gives an agent's state, and the number of its process while that is
    alive."""

    SYSTEM = "darwin"
    TOOLS = ("launchctl",)
    UNKNOWN = ("nothing", "a refusal")

    def setUp(self):
        super().setUp()
        applications = self.home / "Applications"
        program = applications / "JobOS.app" / "Contents" / "MacOS" / "JobOS"
        program.parent.mkdir(parents=True)
        program.write_text("a stand-in for the program", encoding="utf-8")
        self.enterContext(mock.patch.object(macos, "app_dirs", lambda: (applications,)))
        self.enterContext(mock.patch.object(autostart, "POLL_SECONDS", 0.01))

    def process(self, says):
        os.environ["FAKE_PROCESS"] = says

    def printed(self, role):
        return f"What it printed is in {autostart.paths.dirs().state / f'{role}.log'}."

    def test_a_computer_without_launchctl_does_not_say(self):
        self.process("alive")
        way = autostart._way("server")
        way.install(start=True, active=False)
        self.assertIs(way.alive(), True)
        self.tools.remove("launchctl")
        self.assertIsNone(way.alive())


class Process:
    """A stand-in for a process that this program has started: `poll` gives its exit status,
    and None while it is alive."""

    def __init__(self, status):
        self.status = status

    def poll(self):
        return self.status


class WithTheRunKey(NotUpYet, accounts.RunKeyAccount):
    """Windows: the role's process is one that `on` has started itself."""

    UNKNOWN = ()

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(autostart, "_detached", self.start))

    def start(self, words):
        self.started.append(words)
        return Process(self.status)

    def process(self, says):
        self.status = {"alive": None, "ended": 1}[says]

    def printed(self, role):
        return f"What it printed is in {autostart.paths.dirs().state / f'{role}.log'}."

    def test_a_role_that_ended_well_has_ended_too(self):
        self.status = 0
        with self.looking(False), self.assertRaises(autostart.NotRunning):
            autostart.on("server")

    def test_a_way_that_has_started_nothing_does_not_say(self):
        self.assertIsNone(autostart._way("server").alive())

    def test_the_process_that_is_started_is_handed_back(self):
        """`_detached`, as it is on a Windows of its own."""
        with mock.patch.object(autostart.subprocess, "Popen") as popen:
            self.assertIs(stand_ins.START_DETACHED([self.pythonw]), popen.return_value)


class HowLong(unittest.TestCase):
    """`on` against a stand-in for the system's way and a clock that the test reads."""

    on = accounts.HowLongARoleIsLookedFor.on

    def test_the_sentence_names_the_seconds_that_were_waited(self):
        with mock.patch.object(accounts.Way, "alive", lambda way: True):
            said = self.on(runs_after=5.5)
        self.assertEqual(said[1:], [slow("client", 5), "A note on a role that the entry started."])
        self.assertEqual(self.clock.now, 1005.0)


if __name__ == "__main__":
    unittest.main()
