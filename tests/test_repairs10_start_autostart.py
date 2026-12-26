"""`jobos ROLE autostart on` under systemd where the unit is as it should be and systemd calls it
active: a role that does not run is started, and one that runs is left alone.

systemd calls a unit active until the unit's process has ended. A server that was told to end has
ceased to answer before that, and `on` can come in between. systemd is the stand-in of
`tests/test_autostart.py`, and nothing is started here.
"""

import unittest
from unittest import mock

from jobos import autostart
from tests import test_autostart as stand_ins
from tests import test_repairs5_autostart as accounts


class AnActiveUnit(accounts.Account):
    def setUp(self):
        super().setUp()
        for role in autostart.ROLES:
            autostart.on(role)
        self.before = self.changes()
        self.running = set()
        self.enterContext(mock.patch.multiple(
            autostart, runs=self.runs, _came_up=accounts.LOOKS, STARTED_SECONDS=0.05,
            POLL_SECONDS=0.01))

    def runs(self, role):
        """Whether the role runs: from the test's beginning on, or since its unit was started
        in the test."""
        return role in self.running or self.started(role) in self.since()

    def since(self):
        """What systemd was told in the test."""
        return self.changes()[len(self.before):]

    def started(self, role):
        return stand_ins.systemctl("restart", f"jobos-{role}.service")

    def enabled(self, role):
        return stand_ins.systemctl("enable", f"jobos-{role}.service")

    def is_active(self, role):
        """Hold that systemd calls the unit active before `on` is asked for anything."""
        self.assertIs(autostart._way(role).active(), True)

    def test_a_role_that_does_not_run_is_started_whatever_systemd_says_of_its_unit(self):
        for role in autostart.ROLES:
            with self.subTest(role=role):
                self.is_active(role)
                self.before = self.changes()
                code, out, err = self.run_command(role, "autostart", "on")
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(out.splitlines()[1],
                                 f"The {accounts.NOUN[role]} was started now.")
                self.assertEqual(self.since(), [self.enabled(role), self.started(role)])

    def test_a_role_that_runs_is_not_started_anew_where_only_its_unit_was_disabled(self):
        for role in autostart.ROLES:
            with self.subTest(role=role):
                self.running.add(role)
                self.tool(*stand_ins.systemctl("disable", f"jobos-{role}.service"))
                self.is_active(role)
                self.before = self.changes()
                autostart.on(role)
                self.assertEqual(self.since(), [self.enabled(role)])


if __name__ == "__main__":
    unittest.main()
