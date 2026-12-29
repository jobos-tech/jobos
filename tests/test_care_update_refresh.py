"""`autostart.refresh`: the entry of a role as this JobOS writes it, and nothing else changed.

The system's tools and the registry are the stand-ins of `tests.test_autostart`.
"""

import hashlib
import os
import plistlib
import unittest
from unittest import mock

from jobos import autostart, files, paths
from tests import test_autostart
from tests.test_autostart import CLIENT, RELOAD, RUN, SERVER

OLDER = "[Unit]\nDescription=an older text\n"


class Systemd(test_autostart.Fixture):
    """Linux: the unit's file, which systemd reads again."""

    def unit(self, name):
        return self.home / ".config" / "systemd" / "user" / name

    def older(self, name=CLIENT):
        self.unit(name).write_text(OLDER, encoding="utf-8")
        return self.changes()

    def test_a_unit_that_an_older_jobos_wrote_is_written_anew_and_read_by_systemd(self):
        for role, name in (("server", SERVER), ("client", CLIENT)):
            with self.subTest(role):
                autostart.on(role)
                written = self.unit(name).read_text(encoding="utf-8")
                before, stood = self.older(name), self.manager()
                self.assertIs(autostart.refresh(role), True)
                self.assertEqual(self.unit(name).read_text(encoding="utf-8"), written)
                self.assertEqual(self.changes()[len(before):], [RELOAD])
                # Neither enabled nor disabled, neither started nor ended.
                self.assertEqual([self.manager()[what] for what in ("enabled", "active")],
                                 [stood[what] for what in ("enabled", "active")])

    def test_a_unit_that_is_as_it_should_be_is_left_alone(self):
        autostart.on("client")
        os.utime(self.unit(CLIENT), (1, 1))
        before = self.changes()
        self.assertIs(autostart.refresh("client"), False)
        self.assertEqual(self.unit(CLIENT).stat().st_mtime, 1, "the unit was written again")
        self.assertEqual(self.changes(), before)

    def test_where_there_is_no_unit_there_is_none_afterward(self):
        self.assertIsNone(autostart.refresh("client"))
        self.assertFalse(self.unit(CLIENT).exists())
        self.assertIsNone(self.manager(), "there was nothing to ask a tool for")

    def test_a_unit_that_is_switched_off_stays_off(self):
        autostart.on("client")
        self.tool("systemctl", "--user", "disable", CLIENT)     # which leaves the recorder running
        before = self.older()
        self.assertIs(autostart.refresh("client"), True)
        self.assertEqual(self.changes()[len(before):], [RELOAD])
        self.assertEqual((self.manager()["enabled"], self.manager()["active"]), ([], [CLIENT]))
        self.assertFalse(autostart.status("client")["installed"])

    def test_a_unit_that_does_not_run_is_not_started(self):
        autostart.on("client")
        self.tool("systemctl", "--user", "stop", CLIENT)
        self.older()
        self.assertIs(autostart.refresh("client"), True)
        self.assertEqual((self.manager()["enabled"], self.manager()["active"]), ([CLIENT], []))

    def test_where_systemd_does_not_read_it_the_next_call_does_both_again(self):
        """Otherwise the file would be as it should be, and systemd go on with the older one."""
        autostart.on("client")
        written = self.unit(CLIENT).read_text(encoding="utf-8")
        self.older()
        with mock.patch.dict(os.environ, {"FAKE_FAILS": "daemon-reload"}):
            with self.assertRaises(autostart.Failed) as failed:
                autostart.refresh("client")
        self.assertIn("`systemctl --user daemon-reload` failed: ", str(failed.exception))
        self.assertEqual(self.unit(CLIENT).read_text(encoding="utf-8"), OLDER)
        before = self.changes()
        self.assertIs(autostart.refresh("client"), True)
        self.assertEqual(self.changes()[len(before):], [RELOAD])
        self.assertEqual(self.unit(CLIENT).read_text(encoding="utf-8"), written)

    def test_a_file_that_cannot_be_written_is_said(self):
        autostart.on("client")
        self.older()
        refused = PermissionError(13, "Permission denied", str(self.unit(CLIENT)))
        with mock.patch.object(files, "write_atomic", side_effect=refused):
            with self.assertRaises(autostart.Failed) as failed:
                autostart.refresh("client")
        self.assertEqual(str(failed.exception), (
            "the systemd user unit jobos-client.service could not be written anew: "
            f"{self.unit(CLIENT)} cannot be used: Permission denied"))

    def test_a_file_that_is_no_text_is_written_anew(self):
        autostart.on("client")
        self.unit(CLIENT).write_bytes(b"\xff\xfe\x00")
        self.assertIs(autostart.refresh("client"), True)

    def test_the_unit_of_another_copy_is_not_touched(self):
        first = self.tmp / "first copy"
        digest = hashlib.sha256(str(first).encode("utf-8")).hexdigest()[:8]
        other = f"jobos-{digest}-client.service"
        with self.copy(first):
            autostart.on("client")
        autostart.on("client")
        self.older(other)
        self.older()
        self.assertIs(autostart.refresh("client"), True)
        self.assertEqual(self.unit(other).read_text(encoding="utf-8"), OLDER)


class Launchd(test_autostart.Fixture):
    """macOS: the agent's file. launchd reads it when it loads the agent the next time."""

    SYSTEM = "darwin"
    TOOLS = ("launchctl",)

    def plist(self, role):
        return self.home / "Library" / "LaunchAgents" / f"tech.jobos.{role}.plist"

    def test_an_agent_that_an_older_jobos_wrote_is_written_anew_and_nothing_is_loaded(self):
        autostart.on("server")
        written, before = self.plist("server").read_bytes(), self.manager()
        self.plist("server").write_bytes(plistlib.dumps({"Label": "tech.jobos.server"}))
        self.assertIs(autostart.refresh("server"), True)
        self.assertEqual(self.plist("server").read_bytes(), written)
        self.assertEqual(self.manager(), before, "launchd was asked for something")
        self.assertIs(autostart.refresh("server"), False)

    def test_an_agent_that_is_as_it_should_be_is_left_alone(self):
        autostart.on("server")
        os.utime(self.plist("server"), (1, 1))
        self.assertIs(autostart.refresh("server"), False)
        self.assertEqual(self.plist("server").stat().st_mtime, 1)

    def test_where_there_is_no_agent_there_is_none_afterward(self):
        self.assertIsNone(autostart.refresh("server"))
        self.assertFalse(self.plist("server").exists())
        self.assertIsNone(self.manager())


class RunKey(test_autostart.Fixture):
    """Windows: the value of the registry."""

    SYSTEM = "win32"
    TOOLS = ()

    def setUp(self):
        super().setUp()
        self.registry, self.started = test_autostart.Registry(), []
        scripts = self.tmp / "Program Files" / "Python"
        scripts.mkdir(parents=True)
        (scripts / "pythonw.exe").write_text("a stand-in for the program", encoding="utf-8")
        self.python = str(scripts / "python.exe")
        for patch in (mock.patch.object(autostart, "_winreg", lambda: self.registry),
                      mock.patch.object(autostart, "_detached", self.started.append)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_value_that_an_older_jobos_wrote_is_written_anew_and_nothing_is_started(self):
        self.registry.keys[RUN] = {"JobOS client": "C:\\old\\pythonw.exe -m jobos client run"}
        self.recorder_runs()
        self.without_a_terminal("client")       # it is the value's recorder that runs
        with mock.patch.object(autostart._RunKey, "stop") as asked:
            self.assertIs(autostart.refresh("client"), True)
        asked.assert_not_called()
        pythonw = self.tmp / "Program Files" / "Python" / "pythonw.exe"
        self.assertEqual(self.registry.keys[RUN],
                         {"JobOS client": f'"{pythonw}" -P -m jobos client run'})
        self.assertEqual((self.registry.changes, self.started), ([("set", "JobOS client")], []))
        self.assertIs(autostart.refresh("client"), False)
        self.assertEqual(self.registry.changes, [("set", "JobOS client")])

    def test_where_there_is_no_value_there_is_none_afterward(self):
        self.assertIsNone(autostart.refresh("client"))
        self.assertEqual(self.registry.keys, {})

    def test_what_the_registry_refuses_is_said(self):
        self.registry.refuses = True
        with self.assertRaises(autostart.Failed) as failed:
            autostart.refresh("client")
        self.assertRegex(str(failed.exception), r'^the value "JobOS client" of the registry key '
                                                r".* could not be written anew: Access is denied$")


class Elsewhere(test_autostart.Fixture):
    SYSTEM = "sunos5"

    def test_a_system_without_a_way_is_said(self):
        with self.assertRaises(autostart.Unsupported):
            autostart.refresh("client")
        self.assertFalse(paths.dirs().state.exists())


if __name__ == "__main__":
    unittest.main()
