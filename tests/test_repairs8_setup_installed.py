"""A recorder that was started from another JobOS than the installed one: what `jobos client
status` and `jobos setup` say of it, and what the install scripts say after they have brought
JobOS up to date, or have found that it was.
"""

import argparse
import contextlib
import io
import json
import os
import re
import tempfile
import time
import unittest
from unittest import mock

from jobos import about, autostart, paths
from jobos.client import cli as client_cli
from jobos.client import describe, leave_out_cli, pairing
from tests import test_install_scripts as scripts
from tests import test_setup as first_runs

NOW = 1773483330.0  # 2026-03-14 10:15:30 UTC
OLD, INSTALLED = "0.0.1 (5c4e977)", "0.0.1 (3767854)"

RECORDING = "The recorder is recording the screen and the sound."


def another(command, was=f"JobOS {OLD}, and JobOS {INSTALLED} is installed"):
    """The line about a recorder of another JobOS, which `command` starts again."""
    return (f"The recorder was started from {was}. To start it again from the installed one: "
            f"`jobos client stop`, then `{command}`.")


OLDER = f"a JobOS that is older than the installed one, {INSTALLED}"


def status(jobos=None, written=NOW - 3, state="running", **capture):
    """A recorder's status file, cut down to what is read here. Without `jobos` it is that of
    a recorder which does not yet say what it was started from."""
    said = {"written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(written)),
            "video": {"state": state}, "audio": {"state": state},
            "capture": dict({"gate": "recording", "error": ""}, **capture)}
    return said if jobos is None else dict(said, jobos=jobos)


class WhatTheStatusSays(unittest.TestCase):
    def lines(self, found, **more):
        return describe.lines(found, NOW, "linux", installed=INSTALLED, **more)

    def test_a_recorder_of_another_jobos_is_named_with_the_installed_one(self):
        self.assertEqual(self.lines(status(OLD)), [RECORDING, another("jobos client run")])
        self.assertEqual(self.lines(status(OLD), entry=True),
                         [RECORDING, another("jobos client autostart on")])

    def test_it_is_named_whatever_the_recorder_does(self):
        said = self.lines(status(OLD, gate="locked", error="A fault."))
        self.assertEqual(said, ["The recorder runs. The screen is locked, so nothing is "
                                "recorded.", "It reports: A fault.",
                                another("jobos client run")])

    def test_a_recorder_that_does_not_say_what_it_was_started_from_is_an_older_one(self):
        self.assertEqual(self.lines(status()), [RECORDING, another("jobos client run", OLDER)])
        self.assertEqual(self.lines(status(), entry=True),
                         [RECORDING, another("jobos client autostart on", OLDER)])

    def test_nothing_is_said_of_a_recorder_of_the_installed_jobos(self):
        for entry in (False, True):
            self.assertEqual(self.lines(status(INSTALLED), entry=entry), [RECORDING])

    def test_nothing_is_said_of_a_recorder_that_does_not_run(self):
        """What starts it next is the installed JobOS, whatever it ran from before."""
        for jobos in (OLD, INSTALLED, None):
            for found, held in ((status(jobos, state="stopped"), None),
                                (status(jobos, written=NOW - 3600), None),
                                (status(jobos), False)):
                with self.subTest(jobos=jobos, held=held):
                    [said] = self.lines(found, held=held)
                    self.assertIn("Start it with: jobos client run", said)
                    self.assertNotIn("was started from", said)

    def test_a_caller_that_does_not_name_the_installed_jobos_is_told_nothing_of_it(self):
        for jobos in (OLD, None):
            self.assertEqual(describe.lines(status(jobos), NOW), [RECORDING])


class TheCommand(unittest.TestCase):
    """`jobos client status`, on a computer whose recorder is its status file."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.entry, self.asked = True, []
        for patch in (mock.patch.dict(os.environ, {"JOBOS_HOME": tmp.name}),
                      # What is said of applications that are left out is that of this system.
                      mock.patch.object(leave_out_cli, "in_the_status", return_value=[]),
                      mock.patch.object(about, "version", self.version),
                      mock.patch.object(autostart, "status", self.installed)):
            patch.start()
            self.addCleanup(patch.stop)
        self.versions = 0
        self.root = pairing.ring_dir(paths.prepare(paths.dirs()))
        self.root.mkdir(parents=True)

    def version(self):
        self.versions += 1
        return INSTALLED

    def installed(self, role):
        self.asked.append(role)
        return {"installed": self.entry, "starts": self.entry}

    def said(self, found, json_too=False):
        """What the command prints between its first line, about the pairing, and the one about
        the ring, with `found` in the status file."""
        (self.root / "status.json").write_text(json.dumps(found), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(client_cli._status(argparse.Namespace(json=json_too)), 0)
        if json_too:
            return json.loads(out.getvalue())
        lines = out.getvalue().splitlines()
        [ring] = [number for number, line in enumerate(lines) if " in the ring at " in line]
        return lines[1:ring]

    def test_it_holds_the_recorder_against_the_jobos_of_the_command(self):
        self.assertEqual(self.said(status(OLD, written=time.time())),
                         [RECORDING, another("jobos client autostart on")])
        self.assertEqual(self.asked, ["client"])
        self.entry = False
        self.assertEqual(self.said(status(written=time.time())),
                         [RECORDING, another("jobos client run", OLDER)])

    def test_a_recorder_of_the_same_jobos_is_told_of_in_one_line(self):
        """macOS and Windows are asked once, whether the next login starts it. Linux is not."""
        for system, asked in (("linux", []), ("darwin", ["client"]), ("win32", ["client"])):
            with self.subTest(system), mock.patch.object(client_cli, "_system", lambda: system):
                self.asked.clear()
                self.assertEqual(self.said(status(INSTALLED, written=time.time())), [RECORDING])
                self.assertEqual(self.asked, asked)

    def test_the_version_is_read_only_for_a_recorder_that_runs(self):
        """Reading it takes longer than most commands take for everything else."""
        [said] = self.said(status(OLD, state="stopped"))
        self.assertTrue(said.endswith("Start it with: jobos client autostart on"), said)
        self.assertEqual(self.versions, 0)

    def test_the_status_for_a_program_does_not_tell_of_another_jobos(self):
        found = status(OLD, written=time.time())
        shown = self.said(found, json_too=True)
        self.assertEqual(shown["recorder"], found)
        self.assertEqual(set(shown), {"client", "paused", "ring", "waiting", "call", "recorder",
                                      "pairing", "deletions", "deletions_unreadable",
                                      "agent_entries"})
        self.assertEqual((self.versions, self.asked), (0, []))


class TheSetup(first_runs.Computer):
    """`jobos setup` says of a recorder that runs already what the status says of it."""

    def test_a_recorder_of_another_jobos_that_runs_already_is_named(self):
        self.recorder()
        self.recorder_says["jobos"] = OLD
        self.recorder_writes()
        self.starts.entries.add("client")
        with mock.patch.object(about, "version", lambda: INSTALLED):
            code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"\n{RECORDING}\n{another('jobos client autostart on')}\n", out)


class AScript:
    """What an install script says at the end of a run over an installed JobOS. The computer
    is that of `tests/test_install_scripts.py`, whose `jobos` names the commit that is
    installed."""

    def setUp(self):
        self.stage = self.of("run_script")
        self.addCleanup(self.stage.doCleanups)
        self.stage.setUp()
        self.stage.stand_in("uv", self.stage.bin)
        self.last = f" {' '.join(self.stage.last.split())}"

    def ends(self, **changes):
        """How a run ends: what it says from the line about the version on, with each
        sentence in one line."""
        code, out, err = self.stage.run_script(**changes)
        self.assertEqual(code, 0, err)
        self.assertNotIn("jobos: ", err)
        self.assertNotIn("damaged environment", err)
        [version] = re.finditer(r"\n\n(Installed|JobOS was up to date already): (jobos|JobOS) ",
                                out)
        return " ".join(out[version.start():].split())

    def test_a_newer_jobos_is_named_with_the_command_that_brings_it_into_use(self):
        self.stage.install_before(holds="5c4e977")
        said = self.ends(JOBOS_SOURCE=None, STAND_IN_SOURCE_HOLDS="3767854")
        self.assertEqual(said, f"Installed: JobOS {INSTALLED}, in the place of 0.0.1 (5c4e977)."
                               f"{self.last}")
        self.assertNotIn("logging out", said)

    def test_a_jobos_that_was_up_to_date_is_said_to_be(self):
        self.stage.install_before(holds="3767854")
        said = self.ends(JOBOS_SOURCE=None, STAND_IN_SOURCE_HOLDS="3767854")
        self.assertEqual(said, f"JobOS was up to date already: jobos {INSTALLED}{self.last}")

    def test_an_install_of_the_same_commit_has_only_the_rest_to_be_installed_again(self):
        self.stage.install_before(holds="3767854")
        said = self.ends(STAND_IN_SOURCE_HOLDS="3767854")
        self.assertEqual(said, f"JobOS was up to date already: jobos {INSTALLED} "
                               f"{' '.join(scripts.BESIDE.split())}{self.last}")

    def test_a_jobos_that_did_not_run_is_not_said_to_have_been_up_to_date(self):
        """It gives no version, and what is installed in its place has one."""
        self.stage.install_before(damaged=True, holds="3767854")
        said = self.ends(JOBOS_SOURCE=None, STAND_IN_SOURCE_HOLDS="3767854")
        self.assertEqual(said, f"Installed: jobos {INSTALLED} "
                               f"{' '.join(scripts.BESIDE.split())}{self.last}")

    def test_a_jobos_that_gives_a_version_and_fails_is_one_that_does_not_run(self):
        """The status of the command decides, and not what it printed."""
        program = self.stage.program.read_text(encoding="utf-8")
        fails = 'sys.exit("error: this stand-in is the command of a damaged environment")'
        self.assertEqual(program.count(fails), 1)
        self.stage.program.write_text(program.replace(
            fails, f'sys.exit(print("jobos {INSTALLED}") or 1)'), encoding="utf-8")
        self.stage.install_before(damaged=True, holds="3767854")
        said = self.ends(STAND_IN_SOURCE_HOLDS="3767854")
        self.assertTrue(said.startswith(f"Installed: jobos {INSTALLED} What was installed"), said)
        self.assertIn("--force", self.stage.calls()[-2])

    def test_the_version_before_is_asked_for_before_anything_is_changed(self):
        self.stage.install_before(holds="5c4e977")
        self.ends(JOBOS_SOURCE=None, STAND_IN_SOURCE_HOLDS="3767854")
        self.assertEqual(self.stage.calls(), scripts.ASKED + [
            "jobos --version", scripts.UPGRADE, "jobos --version"])

    def test_a_first_install_was_not_up_to_date(self):
        code, out, err = self.stage.run_script(STAND_IN_SOURCE_HOLDS="3767854")
        self.assertEqual(code, 0, err)
        self.assertIn(f"\nInstalled: jobos {INSTALLED}\nSet this computer up with:\n", out)
        self.assertNotIn("up to date", out)
        self.assertEqual(self.stage.calls(), self.stage.installed, "there was none to ask")


@unittest.skipUnless(scripts.SH and not scripts.WINDOWS, "needs a POSIX shell")
class InstallSh(AScript, unittest.TestCase):
    of = scripts.InstallSh


@unittest.skipUnless(scripts.POWERSHELL, "needs PowerShell")
class InstallPs1(AScript, unittest.TestCase):
    of = scripts.InstallPs1


if __name__ == "__main__":
    unittest.main()
