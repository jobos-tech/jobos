"""The status with which `jobos client run` refuses its settings, and the recorder's unit, which
tells systemd not to start a recorder again that ended with it.

The account and systemd are the stand-ins of `tests/test_autostart.py`, and the capture module of a
package is that of `tests/test_recorder_modules.py`. No recorder is started here.
"""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import jobos
from jobos import autostart
from jobos.client.recorder import AlreadyRunning, supervisor
from tests import test_autostart as stand_ins
from tests import test_recorder_modules as packaged
from tests import test_repairs5_autostart as accounts

ROOT = Path(jobos.__file__).parent.parent
SOURCES = {"far_source": "far.monitor", "near_source": "mic"}

REFUSED = {
    "a file that is no JSON": (b'{"fps": ', "cannot read "),
    "JSON that is no object": (b"[1]", "cannot read "),
    "no capture module, and no display": (
        json.dumps({"capture": "none", **SOURCES}).encode(),
        "without a capture module the settings must name: display"),
    "a name that no package registers": (
        b'{"capture": "camera"}', "The setting `capture` is 'camera', and no capture module "),
    "a name that no package registers, and an ffmpeg that is not there": (
        b'{"capture": "camera", "ffmpeg": "no-such-ffmpeg"}', "The setting `capture` is 'camera'"),
}
"""Settings that the recorder refuses, each with the beginning of what it says."""


class TheStatus(accounts.Account):
    def setUp(self):
        super().setUp()
        self.packages = packaged.Packages(self)
        self.packages.add()

    def run_client(self, content, ring=None):
        """`jobos client run` beside this settings file, up to the making of the recorder,
        which `ring` stands in for. Returns the status and the one line of complaint."""
        self.settings("client").write_bytes(content)
        self.packages.restart()
        made = ring or mock.Mock(side_effect=AssertionError("a recorder was made"))
        with mock.patch.object(supervisor, "Ring", made):
            code, out, err = self.run_command("client", "run")
        self.assertEqual((out, err.count("\n"), err[:7]), ("", 1, "jobos: "), err)
        return code, err.removeprefix("jobos: ")

    def test_settings_that_are_refused_have_a_status_of_their_own(self):
        self.assertEqual(supervisor.SETTINGS_REFUSED, 78)
        for what, (content, says) in REFUSED.items():
            with self.subTest(what):
                code, said = self.run_client(content)
                self.assertEqual(code, supervisor.SETTINGS_REFUSED)
                self.assertTrue(said.startswith(says), said)

    def test_a_module_that_cannot_be_loaded_is_refused_like_a_name_that_is_not_there(self):
        self.packages.mode("import fails")
        code, said = self.run_client(b'{"capture": "stand-in"}')
        self.assertEqual(code, supervisor.SETTINGS_REFUSED)
        self.assertIn("could not be loaded", said)

    def test_whatever_else_keeps_a_recorder_from_starting_ends_with_1(self):
        for what, content, ring, says in (
                ("an ffmpeg that is not there", b'{"ffmpeg": "no-such-ffmpeg"}', None,
                 "cannot find ffmpeg (no-such-ffmpeg)"),
                ("a recorder that runs", b"{}", mock.Mock(side_effect=AlreadyRunning()),
                 "a recorder already runs"),
                ("a ring that cannot be written", b"{}",
                 mock.Mock(side_effect=PermissionError(13, "Permission denied")),
                 "the recorder could not start")):
            with self.subTest(what):
                code, said = self.run_client(content, ring)
                self.assertEqual(code, 1)
                self.assertTrue(said.startswith(says), said)

    def test_a_module_that_cannot_be_made_ends_with_1(self):
        """Whether it can be made is known once the ring is claimed, and may be another matter at
        the next start: the device that it opens may be there then."""
        self.packages.mode("making fails")
        code, said = self.run_client(b'{"capture": "stand-in"}', supervisor.Ring)
        self.assertEqual(code, 1)
        self.assertIn("could not be made", said)

    def test_the_process_ends_with_that_status(self):
        """It is the status of the process that systemd goes by."""
        self.settings("client").write_bytes(b"[1]")
        done = subprocess.run([sys.executable, "-B", "-m", "jobos", "client", "run"],
                              env=dict(os.environ, PYTHONPATH=str(ROOT)), text=True,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout), (supervisor.SETTINGS_REFUSED, ""))
        self.assertTrue(done.stderr.startswith("jobos: cannot read "), done.stderr)


class TheUnits(accounts.Account):
    LINE = f"RestartPreventExitStatus={supervisor.SETTINGS_REFUSED}"

    def unit(self, role):
        return self.home / ".config" / "systemd" / "user" / f"jobos-{role}.service"

    def section(self, role):
        """The lines of the unit that `on` installs which say how systemd runs the role."""
        autostart.on(role)
        _, _, after = self.unit(role).read_text(encoding="utf-8").partition("[Service]\n")
        return after.partition("\n[Install]\n")[0].splitlines()

    def test_the_recorders_unit_names_the_status_and_the_servers_does_not(self):
        lines = self.section("client")
        self.assertEqual([line for line in lines if "ExitStatus" in line], [self.LINE])
        self.assertIn("Restart=on-failure", lines, "every other failure has it started again")
        self.assertEqual([line for line in self.section("server") if "ExitStatus" in line], [])

    def test_a_unit_from_before_gets_the_line_and_its_recorder_is_started_from_it(self):
        """That is the last of the commands with which a person brings JobOS up to date."""
        autostart.on("client")
        now = self.unit("client").read_text(encoding="utf-8")
        before = "".join(line for line in now.splitlines(keepends=True)
                         if self.LINE not in line and "refuses its settings" not in line)
        self.assertEqual(before, stand_ins.UNIT.format(
            noun="recorder", more="",
            command="/usr/bin/env /opt/py/bin/python3 -P -m jobos client run"))
        self.unit("client").write_text(before, encoding="utf-8")
        self.recorder_runs()
        calls = len(self.changes())
        self.assertIn("The recorder was started now.", autostart.on("client").splitlines())
        self.assertEqual(self.unit("client").read_text(encoding="utf-8"), now)
        self.assertEqual(self.changes()[calls:], [
            stand_ins.RELOAD, stand_ins.systemctl("enable", stand_ins.CLIENT),
            stand_ins.systemctl("restart", stand_ins.CLIENT)])


if __name__ == "__main__":
    unittest.main()
