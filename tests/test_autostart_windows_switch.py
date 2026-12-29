"""What `jobos ROLE autostart` says and does of an entry that is switched off in Windows' settings.

Windows lists what starts at login under Apps, Startup in its settings, and a person can switch
each of them off there. The value in the `Run` key stays as it is, and Windows notes the switch in
a value of the same name under another key. Its first byte is odd where the entry is switched off.

The account, the registry and the start of a role are the stand-ins of `tests/test_autostart.py`.
"""

import os
import subprocess
import unittest
from unittest import mock

from jobos import autostart, files, paths, setup
from jobos.client import cli as client_cli
from jobos.client.recorder import windows
from tests import care_update_support
from tests import test_autostart as stand_ins
from tests import test_macos_permissions_login as on_a_mac
from tests import test_repairs5_autostart as accounts

APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
BINARY = stand_ins.Registry.REG_BINARY
OFF = (b"\x03\0\0\0" + bytes(range(1, 9)), BINARY)
"""What Windows writes when an entry is switched off: the last eight bytes are the time of it."""

ON = (b"\x02" + bytes(11), BINARY)
"""What it writes when the entry is switched on there again."""

AGAIN = (" Windows had it switched off in its settings, under Apps, Startup, and it is switched on "
         "again.")
NOUN = {"server": "server", "client": "recorder"}


def how(role):
    return f'the value "JobOS {role}" of the registry key HKCU\\{stand_ins.RUN}'


def switched_off(role):
    return (f"The {NOUN[role]} does not start when you log in: {how(role)} is installed, but it is "
            "switched off in Windows' settings, under Apps, Startup, where Windows lists it as "
            f"\"Python\". `jobos {role} autostart on` switches it on again.")


def starts(role):
    return f"The {NOUN[role]} starts when you log in: {how(role)} is installed."


class OnWindows(accounts.RunKeyAccount):
    """An account on Windows whose two entries are there, and nothing runs."""

    def setUp(self):
        super().setUp()
        for role in autostart.ROLES:
            autostart.on(role)
        self.started.clear()
        self.registry.changes.clear()

    def switch(self, role, noted):
        self.registry.keys.setdefault(APPROVED, {})[f"JobOS {role}"] = noted

    def switches(self):
        return self.registry.keys.get(APPROVED, {})

    def entry(self, role):
        return autostart.status(role)["detail"].splitlines()[0]

    def refusing(self, name, path):
        """The registry refuses this call for the key at `path`, and no other."""
        real = getattr(self.registry, name)

        def call(first, second, *more):
            if path in (second, first[0]):
                raise PermissionError(13, "Access is denied")
            return real(first, second, *more)

        return mock.patch.object(self.registry, name, call)


class Status(OnWindows):
    def test_it_says_that_the_entry_is_installed_and_switched_off(self):
        for role in autostart.ROLES:
            self.switch(role, OFF)
            self.assertEqual(self.run_command(role, "autostart", "status"), (
                0, f"{switched_off(role)}\nThe {NOUN[role]} does not run now.\n", ""))
            self.assertIs(autostart.status(role)["installed"], True, "the entry is there")
        self.assertEqual(self.registry.changes, [], "a question changed something")

    def test_the_status_of_the_recorder_says_it_and_no_program_is_started_for_that(self):
        """Windows takes long to start one, and `jobos client status` is asked often."""
        with mock.patch.object(client_cli, "_system", lambda: "win32"), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("started")):
            self.assertEqual(client_cli._switched_off(), "")
            self.switch("client", OFF)
            self.assertEqual(client_cli._switched_off(), self.entry("client"))
        self.assertIn("switched off in Windows' settings", self.entry("client"))
        self.assertIn("`jobos client autostart on` switches it on again.", self.entry("client"))

    def test_the_first_byte_tells(self):
        for first in range(16):
            with self.subTest(first=first):
                self.switch("client", (bytes([first]) + bytes(11), BINARY))
                self.assertEqual(self.entry("client"),
                                 switched_off("client") if first % 2 else starts("client"))

    def test_what_tells_nothing_leaves_the_entry_one_that_starts(self):
        for name, noted in (("nothing in it", (None, BINARY)), ("no byte", (b"", BINARY)),
                            ("a text", "3"), ("a number", (3, stand_ins.Registry.REG_DWORD)),
                            ("bytes of no type", (OFF[0], stand_ins.Registry.REG_NONE))):
            with self.subTest(name):
                self.switch("client", noted)
                self.assertEqual(self.entry("client"), starts("client"))
        self.switches().clear()
        self.assertEqual(self.entry("client"), starts("client"), "a key without the value")

    def test_the_switch_of_another_entry_is_not_this_ones(self):
        self.switch("server", OFF)
        self.switch("client 0a1b2c3d", OFF)
        self.assertEqual(self.entry("client"), starts("client"))

    def test_a_switch_that_cannot_be_read_tells_nothing(self):
        self.switch("client", OFF)
        with self.refusing("OpenKey", APPROVED):
            self.assertEqual(self.entry("client"), starts("client"))

    def test_an_entry_that_is_not_there_is_not_said_to_be_switched_off(self):
        self.registry.keys[stand_ins.RUN].clear()
        self.switch("client", OFF)
        self.assertEqual(self.entry("client"), f"Nothing starts the recorder when you log in: "
                         f"{how('client')} is not installed. `jobos client autostart on` "
                         "installs it.")


class On(OnWindows):
    def test_it_switches_the_entry_on_and_starts_the_role(self):
        for role in autostart.ROLES:
            self.switch(role, OFF)
        for role, other in (("client", "server"), ("server", "client")):
            said = autostart.on(role).splitlines()
            self.assertEqual(said[:2], [
                f"{autostart._capital(how(role))} is installed: the {NOUN[role]} starts when you "
                f"log in.{AGAIN}", f"The {NOUN[role]} was started now."])
            self.assertNotIn(f"JobOS {role}", self.switches())
            self.assertEqual(self.entry(role), starts(role))
            self.assertEqual(self.started.pop()[-2:], [role, "run"])
            if role == "client":
                self.assertEqual(self.switches(), {f"JobOS {other}": OFF}, "the other one's")

    def test_it_switches_on_an_entry_that_is_as_it_should_be_and_whose_role_runs(self):
        self.recorder_runs()
        self.switch("client", OFF)
        already = (f"{autostart._capital(how('client'))} is already installed, and the recorder "
                   "runs.")
        self.assertEqual(autostart.on("client"), already + AGAIN)
        self.assertEqual(self.switches(), {})
        self.assertEqual((self.registry.changes, self.started), ([("delete", "JobOS client")], []))
        self.assertEqual(autostart.on("client"), f"{already} Nothing was changed.")

    def test_it_switches_on_the_entry_of_a_role_that_a_person_started(self):
        self.recorder_runs()
        self.registry.keys[stand_ins.RUN]["JobOS client"] = "pythonw.exe -m jobos client run"
        self.switch("client", OFF)
        said = autostart.on("client").splitlines()
        self.assertTrue(said[0].endswith(f"the recorder starts when you log in.{AGAIN}"), said[0])
        self.assertIn("runs already, started by hand, and was left alone", said[1])
        self.assertEqual((self.switches(), self.started), ({}, []))

    def test_it_switches_on_the_entry_of_a_role_that_cannot_start_yet(self):
        files.write_json(paths.dirs().config / "server.json", {"listen": 5})
        self.switch("server", OFF)
        with self.assertRaises(autostart.NotRunning) as kept:
            autostart.on("server")
        self.assertTrue(kept.exception.installed.endswith(AGAIN), kept.exception.installed)
        self.assertEqual((self.switches(), self.started), ({}, []))

    def test_the_question_of_the_setup_does_the_same(self):
        self.switch("client", OFF)
        self.assertIn(AGAIN, setup.Starter().start("client"))
        self.assertEqual(self.switches(), {})

    def test_of_an_entry_that_is_not_switched_off_it_says_nothing_of_it(self):
        self.switch("client", ON)
        self.assertNotIn("Windows had", autostart.on("client"))
        self.recorder_runs()
        self.assertIn("Nothing was changed.", autostart.on("client"))
        self.assertEqual(self.switches(), {"JobOS client": ON})

    def test_where_nothing_is_changed_the_switch_is_not_either(self):
        self.switch("client", OFF)
        for lacks in (self.bin / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg"),
                      self.pythonw):
            os.unlink(lacks)
            with self.subTest(lacks), self.assertRaises(autostart.Unsupported):
                autostart.on("client")
            self.assertEqual((self.switches(), self.started), ({"JobOS client": OFF}, []))

    def test_a_switch_that_the_system_does_not_give_up_is_said_and_nothing_is_done(self):
        self.switch("client", OFF)
        for running in (False, True):
            with self.subTest(running=running), self.refusing("DeleteValue", APPROVED):
                self.assertEqual(self.run_command("client", "autostart", "on"), (1, "", (
                    f"jobos: {how('client')} is switched off in Windows' settings and could not be "
                    "switched on: Access is denied. Switch it on there, under Apps, Startup, where "
                    "Windows lists it as \"Python\".\n")))
            self.assertEqual((self.registry.changes, self.started), ([], []))
            self.recorder_runs()


class Off(OnWindows):
    def test_the_switch_goes_with_the_entry(self):
        for role in autostart.ROLES:
            self.switch(role, OFF)
        self.assertIn("is removed", autostart.off("client"))
        self.assertEqual(self.switches(), {"JobOS server": OFF})
        self.assertEqual(list(self.registry.keys[stand_ins.RUN]), ["JobOS server"])
        self.switch("server", ON)
        autostart.off("server")
        self.assertEqual(self.registry.keys, {stand_ins.RUN: {}, APPROVED: {}})

    def test_a_switch_that_stays_behind_keeps_no_role_running(self):
        self.recorder_runs()
        self.without_a_terminal("client")
        self.switch("client", OFF)
        with self.refusing("DeleteValue", APPROVED), \
                mock.patch.object(windows, "request_stop", side_effect=[True, False]) as asked:
            self.assertIn("What the entry had started is stopped.", autostart.off("client"))
        self.assertEqual(asked.call_count, 2)
        self.assertEqual(self.registry.keys, {
            stand_ins.RUN: {"JobOS server": mock.ANY}, APPROVED: {"JobOS client": OFF}})

    def test_what_has_gone_since_it_was_looked_for_is_no_failure(self):
        """As where a person deletes the value while `off` looks whether its role runs."""
        way = autostart._way("client")
        for path in (stand_ins.RUN, APPROVED):
            self.registry.keys[path] = {}
            way.remove()
        self.registry.keys.clear()
        way.remove()
        self.assertEqual((self.registry.keys, self.registry.changes), ({}, []))


class Update(OnWindows):
    def test_an_entry_that_is_written_anew_stays_switched_off(self):
        self.registry.keys[stand_ins.RUN]["JobOS client"] = "pythonw.exe -m jobos client run"
        self.switch("client", OFF)
        self.assertIs(autostart.refresh("client"), True)
        self.assertEqual(self.entry("client"), switched_off("client"))
        self.assertIs(autostart.refresh("client"), False)
        self.assertEqual((self.switches(), self.started), ({"JobOS client": OFF}, []))


class WhatTheSetupAsksOfTheSystem(OnWindows):
    """`jobos setup` asks nothing about a recorder that runs and starts at every login."""

    def test_an_entry_that_is_switched_off_is_there_and_starts_nothing(self):
        starter = setup.Starter()
        for noted in (OFF, ON):
            self.switch("client", noted)
            self.assertEqual((starter.installed("client"), starter.starts_at_login("client")),
                             (True, noted == ON))
        self.switch("client", OFF)
        starter.start("client")
        self.assertIs(starter.starts_at_login("client"), True)
        self.registry.keys[stand_ins.RUN].clear()
        self.assertEqual((starter.installed("client"), starter.starts_at_login("client")),
                         (False, False))


class WhatTheSetupAsksOfAMac(on_a_mac.OnAMac):
    def test_an_entry_that_is_switched_off_is_there_and_starts_nothing(self):
        autostart.on("client")
        starter = setup.Starter()
        for says, starts in (("off", False), ("on", True), ("unknown", True)):
            self.switch(says)
            starter.start("client")
            self.assertEqual((starter.installed("client"), starter.starts_at_login("client")),
                             (True, starts))


class UpdateOfAComputer(care_update_support.Computer):
    """`jobos update --finish` on a Windows on which the recorder's entry is switched off."""

    def setUp(self):
        super().setUp()
        self.system = "win32"
        self.entry("client", text="pythonw.exe -m jobos client run")
        self.registry.keys[APPROVED] = {"JobOS client": OFF}

    def assert_still_off(self):
        self.assertEqual(self.registry.keys[APPROVED], {"JobOS client": OFF})
        self.assertTrue(autostart._switched_off(autostart._way("client")))

    def test_a_recorder_that_does_not_run_is_not_started(self):
        code, _, err = self.run_command("--finish")
        self.assertEqual((code, err, self.events), (0, "", []))
        self.assertNotEqual(self.written("client"), "pythonw.exe -m jobos client run")
        self.assert_still_off()

    def test_a_recorder_that_the_update_ended_is_started_again_and_stays_switched_off(self):
        self.starts("client", jobos=care_update_support.NEW)
        code, _, err = self.run_command("--finish")
        self.assertEqual((code, err, self.events), (0, "", ["end client", "start client"]))
        self.assert_still_off()

    def test_one_that_does_not_start_is_not_said_to_try_again_at_the_next_login(self):
        self.starts("client", jobos=care_update_support.NEW)
        self.falls.add("client")
        for noted, said in ((OFF, False), (ON, True)):
            self.registry.keys[APPROVED] = {"JobOS client": noted}
            _, _, err = self.run_command("--finish")
            self.assertIn("jobos: the recorder was not started again: ", err)
            self.assertEqual("Its entry tries again at the next login." in err, said)


if __name__ == "__main__":
    unittest.main()
