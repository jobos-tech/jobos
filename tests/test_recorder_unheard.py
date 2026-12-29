"""What `jobos client status` says of a recorder that starts at login and has written nothing of
itself so far: what became of its start, as far as the system tells, and where its last words are.
The command that starts it is named only where it has not been given in vain.

The accounts and the stand-ins for the systems' tools are those of
`tests/test_repairs5_autostart.py` and `tests/test_autostart.py`.
"""

import json
import os
import unittest
from unittest import mock

from jobos import autostart, files, paths
from jobos.client import pairing
from jobos.client.recorder import macos
from tests import test_autostart as stand_ins
from tests import test_repairs5_autostart as accounts

NOT_YET = "The recorder has not run yet. Start it with: jobos client autostart on"
ENDED = "The recorder ended right after its start."
STARTED = "The recorder was started, and nothing shows that it has run."


class Unheard:
    """The tests for each system. A class gives them its account, `SAYS` what is said after each
    thing that the system can tell of the recorder, and `printed` the place of its last words."""

    def setUp(self):
        super().setUp()
        autostart.on("client")

    def recorder_line(self):
        code, out, err = self.run_command("client", "status")
        self.assertEqual((code, err), (0, ""))
        [line] = [line for line in out.splitlines() if line.startswith("The recorder ")]
        return line

    def test_what_became_of_the_start_is_said_with_where_the_last_words_are(self):
        for became, said in self.SAYS.items():
            with self.subTest(became):
                self.process(became)
                self.assertEqual(self.recorder_line(),
                                 said if said == NOT_YET else f"{said} {self.printed('client')}")

    def test_without_an_entry_the_command_for_a_terminal_is_named(self):
        autostart.off("client")
        for became in self.SAYS:
            with self.subTest(became):
                self.process(became)
                self.assertEqual(self.recorder_line(),
                                 "The recorder has not run yet. Start it with: jobos client run")

    def has_written(self):
        """The state that a recorder writes when it is told to stop."""
        ring = pairing.ring_dir(paths.dirs())
        ring.mkdir(parents=True, exist_ok=True)
        (ring / "status.json").write_text(json.dumps({
            "written_at": "2026-12-29T12:00:00Z", "video": {"state": "stopped"},
            "audio": {"state": "stopped"}}), encoding="utf-8")

    def test_a_recorder_that_has_written_its_state_is_told_of_by_that(self):
        """Also where the system knows of a start that failed since."""
        self.has_written()
        for became in self.SAYS:
            with self.subTest(became):
                self.process(became)
                self.assertRegex(self.recorder_line(), "^The recorder is stopped since ")


class OnLinux(Unheard, accounts.Account):
    SAYS = {"failed": ENDED, "alive": STARTED, "ended well": NOT_YET, "nothing": NOT_YET,
            "a refusal": NOT_YET}

    def process(self, became):
        os.environ["FAKE_PROCESS"] = became

    def printed(self, role):
        return f"`journalctl --user -u jobos-{role}.service` shows what it printed."

    def test_a_unit_that_was_never_started_has_the_command_that_starts_it(self):
        """As after `on` beside settings that the recorder refuses. systemd says of such a unit what
        it says of one that ended well."""
        autostart.off("client")
        self.settings("client").write_text('{"capture": "none"}', encoding="utf-8")
        self.kept_from_starting("client")
        self.process("ended well")
        self.assertEqual(self.recorder_line(), NOT_YET)

    def test_systemd_is_asked_once_and_only_where_no_state_is_written(self):
        self.process("failed")
        self.recorder_line()
        self.has_written()
        self.recorder_line()
        asked = [call for call in self.manager()["calls"] if "Result" in call]
        self.assertEqual(asked, [
            stand_ins.systemctl("show", "-p", "MainPID", "-p", "Result", stand_ins.CLIENT)])


class OnMacos(Unheard, accounts.Account):
    SYSTEM = "darwin"
    TOOLS = ("launchctl",)
    SAYS = OnLinux.SAYS
    process = OnLinux.process

    def setUp(self):
        applications = mock.patch.object(macos, "app_dirs", lambda: (self.applications,))
        self.enterContext(applications)
        self.enterContext(mock.patch.object(autostart, "POLL_SECONDS", 0.01))
        super().setUp()

    @property
    def applications(self):
        """Where the helper application is, without which no entry is installed."""
        program = self.home / "Applications" / "JobOS.app" / "Contents" / "MacOS" / "JobOS"
        program.parent.mkdir(parents=True, exist_ok=True)
        program.write_text("a stand-in for the program", encoding="utf-8")
        return self.home / "Applications"

    def test_where_launchctl_is_not_found_nothing_is_known(self):
        self.process("failed")
        self.tools.remove("launchctl")
        self.assertEqual(self.recorder_line(), NOT_YET)

    def printed(self, role):
        return f"What it printed is in {paths.dirs().state / f'{role}.log'}."


class OnWindows(Unheard, accounts.RunKeyAccount):
    """Windows tells nothing of a program that it has started. One without a terminal has noted
    itself beside its log."""

    SAYS = {"started": STARTED, "never started": NOT_YET}

    def process(self, became):
        note = paths.dirs().state / "client.log.pid"
        if became == "started":
            files.write_atomic(note, "4711\n")
        else:
            files.remove(note)

    printed = OnMacos.printed


if __name__ == "__main__":
    unittest.main()
