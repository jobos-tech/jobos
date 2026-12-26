"""Two sentences of `jobos ROLE autostart on`: on a Mac the one about `jobos client allow`, which is
said where that command has macOS ask for something, and the one below a refusal, which says when
the role starts.

The account and its ways of starting a role are the stand-ins of `tests/test_autostart.py`. Nothing
is started here.
"""

import json
import unittest
from unittest import mock

from jobos import autostart
from jobos.client.recorder import macos
from tests import test_recorder_modules as packaged
from tests import test_repairs5_autostart as accounts

BY_THE_APPLICATION = (
    "Started this way the recorder runs as the application JobOS, and macOS asks its questions "
    "about recording about that application, not about the terminal.")
THE_COMMAND = (
    "`jobos client allow` has macOS ask them: for the microphone (choose Allow), then for the "
    "screen (choose Open System Settings and turn JobOS on in the list there), and once more when "
    "the first recording starts (choose Allow).")
NAMED = {"display": ":7", "far_source": "far.monitor", "near_source": "mic"}


class TheMacsNote(accounts.Account):
    SYSTEM = "darwin"
    TOOLS = ("launchctl",)

    def setUp(self):
        super().setUp()
        self.packages = packaged.Packages(self)
        self.packages.add()
        # The helper application, where a recorder without settings looks for it.
        applications = self.home / "Applications"
        program = applications / "JobOS.app" / "Contents" / "MacOS" / "JobOS"
        program.parent.mkdir(parents=True)
        program.write_text("a stand-in for the program", encoding="utf-8")
        self.enterContext(mock.patch.object(macos, "app_dirs", lambda: (applications,)))
        self.enterContext(mock.patch.object(autostart, "POLL_SECONDS", 0.01))

    def notes(self, content=None):
        """What `on` says after the sentences about the entry and about the start, beside a
        settings file with this content, or without one."""
        if content is not None:
            self.settings("client").write_bytes(content)
        self.packages.restart()
        code, out, err = self.run_command("client", "autostart", "on")
        self.assertEqual((code, err), (0, ""))
        return out.splitlines()[2:]

    def test_the_command_is_named_where_the_recorder_uses_the_module_of_jobos(self):
        for content in (None, b"{}", b'{"capture": "auto"}'):
            with self.subTest(content):
                self.assertEqual(self.notes(content), [BY_THE_APPLICATION, THE_COMMAND])

    def test_the_command_is_not_named_beside_the_module_of_a_package_or_none(self):
        """It asks nothing there. The recorder runs as the application all the same."""
        for settings in ({"capture": "stand-in"}, {"capture": "none", **NAMED}):
            with self.subTest(settings):
                self.assertEqual(self.notes(json.dumps(settings).encode()), [BY_THE_APPLICATION])

    def test_beside_a_file_that_cannot_be_read_the_note_is_whole(self):
        """The settings are read without a refusal where a recorder runs that a person started."""
        self.recorder_runs()
        for content in (b'{"capture": ', b"[1]", '{"capture": "none"}'.encode("utf-16")):
            with self.subTest(content):
                self.assertEqual(self.notes(content), [BY_THE_APPLICATION, THE_COMMAND])
            # With the entry in place, the next `on` would change nothing and give no note.
            autostart.off("client")


class BelowARefusal(accounts.Account):
    def refusal(self, role, content):
        """The lines of the errors of `on` beside a settings file with this content."""
        self.settings(role).write_bytes(content)
        code, _, err = self.run_command(role, "autostart", "on")
        self.assertEqual(code, 1)
        return err.splitlines()

    def test_each_role_is_said_to_start_once_that_is_corrected(self):
        self.assertEqual(self.refusal("server", b"[1]")[1:], [
            "The server starts once that is corrected, at the next login or with `jobos server "
            "autostart on` again."])
        self.assertEqual(self.refusal("client", b"[1]")[1:], [
            "The recorder starts once that is corrected, at the next login or with `jobos client "
            "autostart on` again."])

    def test_no_file_is_said_to_be_wrong_beside_a_module_that_cannot_be_loaded(self):
        """Its package is what has to be corrected, and the settings may be right."""
        packages = packaged.Packages(self)
        packages.add()
        packages.mode("import fails")
        packages.restart()
        first, second = self.refusal("client", b'{"capture": "stand-in"}')
        self.assertIn("could not be loaded: RuntimeError: the driver is not there", first)
        self.assertNotIn("file", second)


if __name__ == "__main__":
    unittest.main()
