"""What `jobos ROLE autostart` says of an agent that a person switched off in System Settings.

Under Login Items a person can switch off what launchd starts. macOS then ends the program and
does not start it at the next login, while the agent's file stays where it is. macOS tells an
application whether that is so, and the helper application passes it on.

The account and `launchctl` are the stand-ins of `tests/test_autostart.py`. The helper
application is a script that answers as the test says and notes what it was asked.
"""

import unittest
from pathlib import Path
from unittest import mock

from jobos import autostart
from tests import test_autostart as stand_ins

OFF = "is switched off in System Settings, under General, Login Items. Switch it on there."

APPLICATION = r'''"""A stand-in for the program of the helper application."""
import sys
from pathlib import Path

here = Path(__file__).parent
with (here / "asked.txt").open("a") as asked:
    asked.write("\n".join(sys.argv[1:]) + "\n")
said = here / "says.txt"
if not said.exists():
    # An application of an older JobOS, which does not know the word.
    print("usage: JobOS", file=sys.stderr)
    sys.exit(2)
print(said.read_text())
'''


class OnAMac(stand_ins.Fixture):
    """An account on a Mac, with the helper application where a recorder looks for it."""

    SYSTEM = "darwin"
    TOOLS = ("launchctl",)

    def setUp(self):
        super().setUp()
        self.application = self.tmp / "application.py"
        self.application.write_text(APPLICATION, encoding="utf-8")
        self.app = self.home / "Applications" / "JobOS.app" / "Contents" / "MacOS" / "JobOS"
        self.app.parent.mkdir(parents=True)
        self.app.write_text("the program", encoding="utf-8")
        for patch in (mock.patch.object(autostart, "POLL_SECONDS", 0.01),
                      mock.patch.object(stand_ins.macos, "app_dirs", lambda: (
                          self.home / "Applications", self.tmp / "Applications"))):
            patch.start()
            self.addCleanup(patch.stop)

    def program(self, name):
        if name == str(self.app):
            return [stand_ins.PYTHON, str(self.application)] if self.app.exists() else None
        return super().program(name)

    def switch(self, says):
        """Let the application say this of the agent that it is asked about."""
        (self.tmp / "says.txt").write_text(says, encoding="utf-8")

    def asked(self):
        """What the application was asked since the last look, a list of words."""
        noted = self.tmp / "asked.txt"
        found = noted.read_text(encoding="utf-8").splitlines() if noted.exists() else []
        noted.unlink(missing_ok=True)
        return found

    def agent(self, role):
        return self.home / "Library" / "LaunchAgents" / f"{stand_ins.AGENT}.{role}.plist"


class SwitchedOff(OnAMac):
    def test_status_says_that_the_entry_is_installed_and_switched_off(self):
        autostart.on("client")
        self.asked()
        self.switch("off")
        found = autostart.status("client")
        self.assertEqual(found["detail"].splitlines(), [
            f"The recorder does not start when you log in: the launchd agent {stand_ins.AGENT}"
            f".client is installed, but JobOS {OFF}", "The recorder does not run now."])
        self.assertIs(found["installed"], True, "the entry is there all the same")
        self.assertEqual(self.asked(), ["agent", str(self.agent("client"))])

    def test_on_says_so_in_the_place_of_starts_when_you_log_in(self):
        self.switch("off")
        said = autostart.on("client")
        self.assertEqual(said.splitlines()[:2], [
            f"The launchd agent {stand_ins.AGENT}.client is installed, but the recorder does "
            f"not start when you log in: JobOS {OFF}", "The recorder was started now."])
        self.assertNotIn("starts when you log in", said)

    def test_on_a_second_time_says_so_too(self):
        autostart.on("client")
        self.recorder_runs()
        before = autostart.on("client")
        self.assertIn("Nothing was changed.", before)
        self.assertNotIn("log in", before)
        self.switch("off")
        self.assertEqual(autostart.on("client").splitlines(), [
            *before.splitlines(), f"The recorder does not start when you log in: JobOS {OFF}"])

    def test_a_role_that_ended_right_after_its_start_is_said_to_be_switched_off_too(self):
        self.switch("off")
        with mock.patch.object(autostart, "_came_up", lambda role: False), \
                self.assertRaises(autostart.NotRunning) as kept:
            autostart.on("client")
        self.assertIn(f"JobOS {OFF}", kept.exception.installed)

    def test_the_server_is_named_as_macos_lists_it_by_the_program_that_launchd_starts(self):
        autostart.on("server")
        self.asked()
        self.switch("off")
        self.assertIn(f"The server does not start when you log in: the launchd agent "
                      f"{stand_ins.AGENT}.server is installed, but {Path(self.python).name} "
                      f"{OFF}", autostart.status("server")["detail"])
        self.assertEqual(self.asked(), ["agent", str(self.agent("server"))])


class NotSwitchedOff(OnAMac):
    """Every other answer, and none, leaves what was said before."""

    def says_as_before(self, role):
        noun = autostart._NOUN[role]
        self.assertEqual(autostart.status(role)["detail"].splitlines()[0],
                         f"The {noun} starts when you log in: the launchd agent "
                         f"{stand_ins.AGENT}.{role} is installed.")
        self.assertIn(f"is installed: the {noun} starts when you log in.", autostart.on(role))

    def test_an_agent_that_macos_starts_and_one_it_says_nothing_of(self):
        for says in ("on", "unknown", ""):
            with self.subTest(says):
                self.switch(says)
                autostart.on("client")
                self.says_as_before("client")

    def test_an_application_that_does_not_know_the_word(self):
        autostart.on("client")
        self.says_as_before("client")
        self.assertIn("agent", self.asked(), "it was asked")

    def test_a_server_without_the_application(self):
        self.app.unlink()
        autostart.on("server")
        self.switch("off")
        self.says_as_before("server")
        self.assertEqual(self.asked(), [])

    def test_an_entry_that_is_not_installed_is_not_asked_about(self):
        self.switch("off")
        self.assertIn("is not installed", autostart.status("client")["detail"])
        self.assertEqual(self.asked(), [])


if __name__ == "__main__":
    unittest.main()
