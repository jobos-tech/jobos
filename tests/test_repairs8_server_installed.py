"""A server that was started from another JobOS than the installed one: what the server writes
of itself when it starts, and what `jobos server autostart status` says of it.

The servers here are real ones on free ports, for a temporary account. The ways of starting a
program at login are the stand-ins of `tests/test_autostart.py`.
"""

import json
import os
import unittest
from unittest import mock

import jobos
from jobos import about, autostart, files, paths
from jobos.server import running
from tests import test_autostart as stand_ins

OLD, INSTALLED = "0.0.1 (5c4e977)", "0.0.1 (3767854)"

RUNS, ENDED = "The server runs now.", "The server does not run now."

AGAIN = ("To start it again from the installed one: `jobos server stop`, then whatever started "
         "it, which for a start at login is `jobos server autostart on`.")
ANOTHER = f"The server was started from JobOS {OLD}, and JobOS {INSTALLED} is installed. {AGAIN}"
OLDER = (f"The server was started from a JobOS that is older than the installed one, "
         f"{INSTALLED}. {AGAIN}")


def version(which):
    """As in a program of that JobOS, for the length of a `with`."""
    return mock.patch.object(about, "version", lambda: which)


class Server(stand_ins.Fixture):
    def setUp(self):
        super().setUp()
        self.record = running.state_file(paths.prepare(paths.dirs()))

    def started_from(self, which):
        """A server that runs for this account and was started from that JobOS."""
        with version(which):
            return self.server_runs()

    def rewrite(self, **changed):
        """Change what the server wrote of itself. A key that is given None is taken out."""
        found = {**json.loads(self.record.read_text(encoding="utf-8")), **changed}
        files.write_json(self.record, {key: value for key, value in found.items()
                                       if value is not None})

    def killed(self, **more):
        """What is left of a server that was ended from outside: its record."""
        files.write_json(self.record, {"pid": os.getpid(), "host": "127.0.0.1", "port": 9,
                                       "started_at": 1773483300.0, "version": "0.0.1", **more})
        self.assertIsNone(running.find(paths.dirs()))

    def says(self, role="server"):
        """The lines of `jobos ROLE autostart status` below the first, which is about the
        entry, as the installed JobOS says them."""
        with version(INSTALLED):
            code, out, err = self.run_command(role, "autostart", "status")
        self.assertEqual((code, err), (0, ""))
        first, *rest = out.splitlines()
        self.assertIn("Nothing starts the ", first)
        return rest


class WhatTheStatusSays(Server):
    def test_a_server_of_another_jobos_is_named_with_the_installed_one(self):
        self.started_from(OLD)
        self.assertEqual(self.says(), [RUNS, ANOTHER])

    def test_nothing_is_said_of_a_server_of_the_installed_one(self):
        self.started_from(INSTALLED)
        self.assertEqual(self.says(), [RUNS])

    def test_a_server_whose_record_does_not_name_its_jobos_is_an_older_one(self):
        self.started_from(OLD)
        self.rewrite(jobos=None)
        self.assertEqual(self.says(), [RUNS, OLDER])

    def test_nothing_is_said_of_a_server_that_does_not_run(self):
        """What starts it next is the installed one, whatever it ran from before."""
        for wrote in ({"jobos": OLD}, {"jobos": INSTALLED}, {}):
            with self.subTest(wrote=wrote):
                self.killed(**wrote)
                self.assertEqual(self.says(), [ENDED])

    def test_nothing_is_said_of_a_server_that_ends_while_it_is_asked_about(self):
        with mock.patch.object(autostart, "runs", lambda role: True):
            self.assertEqual(self.says(), [RUNS])

    def test_nothing_is_said_of_the_server_where_the_recorder_is_asked_about(self):
        self.started_from(OLD)
        self.recorder_runs()
        self.assertEqual(self.says("client"), ["The recorder runs now."])

    def test_the_two_commands_that_it_names_bring_the_installed_one_into_use(self):
        """The second as a person's own start, since nothing here starts a program."""
        thread = self.started_from(OLD)
        self.assertEqual(self.run_command("server", "stop")[0], 0)
        thread.join(10)
        self.started_from(INSTALLED)
        self.assertEqual(self.says(), [RUNS])


class OnASystemWithoutAWay(Server):
    SYSTEM = "sunos5"

    def test_the_line_is_there_as_well(self):
        self.started_from(OLD)
        with version(INSTALLED):
            self.assertEqual(autostart.status("server")["detail"].splitlines()[1:],
                             [RUNS, ANOTHER])


class WhatTheServerWrites(Server):
    def test_its_record_names_the_jobos_that_it_was_started_from(self):
        """As `jobos --version` gives it, beside the version of the package alone."""
        self.started_from(OLD)
        found = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertEqual((found["jobos"], found["version"]), (OLD, jobos.__version__))

    def test_an_install_since_does_not_change_it(self):
        self.started_from(OLD)
        self.says()
        self.assertEqual(json.loads(self.record.read_text(encoding="utf-8"))["jobos"], OLD)


if __name__ == "__main__":
    unittest.main()
