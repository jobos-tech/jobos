"""`jobos client autostart on` where the recorder's settings name something that cannot be: a
capture module that is not there or cannot be loaded, or none, and not all that the recorder needs
without one. The recorder refuses such settings when it starts, so it is not started.

The three ways of starting a program at login are the stand-ins of `tests/test_autostart.py`.
Nothing is started here.
"""

import json
import unittest
from unittest import mock

from jobos import autostart
from jobos.client.recorder import macos, supervisor
from tests import test_autostart as stand_ins
from tests import test_recorder_modules as packaged
from tests import test_repairs5_autostart as accounts

LATER = accounts.LATER.format(noun="recorder", role="client")
NAMED = {"display": ":7", "far_source": "far.monitor", "near_source": "mic"}
"""What the settings name where they use no capture module."""

REFUSED = {
    "a word that stands for nothing": (
        {"capture": "camera"}, "The setting `capture` is 'camera', and no capture module is "
                               "registered under that name: there are auto, none and stand-in"),
    "a value that is no word": (
        {"capture": None}, "The setting `capture` is None, and no capture module is registered "
                           "under that name: there are auto, none and stand-in"),
    "no module, and nothing named": (
        {"capture": "none"}, "without a capture module the settings must name: display, "
                             "far_source, near_source"),
    **{f"no module, and no `{key}`": (
        {"capture": "none", **NAMED, key: ""},
        f"without a capture module the settings must name: {key}") for key in NAMED},
}
"""Settings that the recorder refuses, each with its reason."""


class Settings:
    """The tests of `on`. A class for each system gives them its way of starting at login: `how`
    names the entry, `left_installed` holds that the entry is there and that nothing was started,
    and `was_started` that the recorder was."""

    def setUp(self):
        super().setUp()
        self.packages = packaged.Packages(self)
        self.packages.add()

    def configure(self, **settings):
        self.settings("client").write_text(json.dumps(settings), encoding="utf-8")

    def on(self):
        """The command, as in a process of its own: its status, its lines and its errors."""
        self.packages.restart()
        code, out, err = self.run_command("client", "autostart", "on")
        return code, out.splitlines(), err.splitlines()

    def installed(self):
        return (f"{self.how[0].upper()}{self.how[1:]} is installed: the recorder starts when you "
                "log in.")

    def is_kept(self, reason):
        """Hold that `on` starts nothing, for this reason: the one with which the recorder's
        program refuses the settings when it is started."""
        said = f"{reason} ({self.settings('client')})"
        self.assertEqual(self.on(), (1, [self.installed()], [f"jobos: {said}", LATER]))
        self.assertEqual(self.the_program_says("client"), said)
        self.left_installed()

    def test_the_entry_is_installed_and_the_recorders_own_sentence_is_said(self):
        for what, (settings, reason) in REFUSED.items():
            with self.subTest(what):
                self.configure(**settings)
                self.is_kept(reason)

    def test_a_module_that_cannot_be_loaded_keeps_the_recorder_too(self):
        self.packages.mode("import fails")
        self.configure(capture="stand-in")
        self.is_kept(f"{packaged.WHO} could not be loaded: RuntimeError: the driver is not there")

    def test_settings_that_can_be_are_started_and_no_module_is_made(self):
        for settings in ({"capture": "stand-in"}, {"capture": "none", **NAMED},
                         {"capture": "auto"}):
            with self.subTest(settings):
                self.configure(**settings)
                code, out, err = self.on()
                self.assertEqual((code, out[:2], err), (
                    0, [self.installed(), "The recorder was started now."], []))
                self.was_started()
        self.assertEqual(self.packages.notes("made"), [])


class WithSystemd(Settings, accounts.Account):
    how = f"the systemd user unit {stand_ins.CLIENT}"

    def left_installed(self):
        self.assertTrue((self.home / ".config" / "systemd" / "user" / stand_ins.CLIENT).is_file())
        found = self.manager()
        self.assertEqual((found["enabled"], found["active"]), ([stand_ins.CLIENT], []))
        self.assertEqual([call for call in found["calls"] if "restart" in call], [])

    def was_started(self):
        self.assertEqual(self.manager()["active"], [stand_ins.CLIENT])

    def test_an_ffmpeg_that_this_shell_does_not_find_is_no_matter_of_the_settings(self):
        """systemd gives the recorder a `PATH` of its own, and this manager does not say which.
        What the recorder finds there is not known then, so it is started, unless something else
        keeps it."""
        with mock.patch.object(supervisor.programs, "find", return_value=None):
            self.configure(capture="camera")
            self.is_kept(REFUSED["a word that stands for nothing"][1])
            for settings in ({}, {"capture": "none", **NAMED}, {"capture": "stand-in"}):
                with self.subTest(settings):
                    self.configure(**settings)
                    self.assertTrue(self.the_program_says("client", 1).startswith(
                        "cannot find ffmpeg (ffmpeg): "))
                    self.assertEqual(self.on(), (
                        0, [self.installed(), "The recorder was started now."], []))
                    self.was_started()


class WithLaunchd(Settings, accounts.Account):
    SYSTEM = "darwin"
    TOOLS = ("launchctl",)
    how = f"the launchd agent {stand_ins.AGENT}.client"

    def setUp(self):
        super().setUp()
        applications = self.home / "Applications"
        program = applications / "JobOS.app" / "Contents" / "MacOS" / "JobOS"
        program.parent.mkdir(parents=True)
        program.write_text("a stand-in for the program", encoding="utf-8")
        self.enterContext(mock.patch.object(macos, "app_dirs", lambda: (applications,)))
        self.enterContext(mock.patch.object(autostart, "POLL_SECONDS", 0.01))

    def left_installed(self):
        agents = self.home / "Library" / "LaunchAgents"
        self.assertTrue((agents / f"{stand_ins.AGENT}.client.plist").is_file())
        self.assertEqual(self.changes(), [], "launchd was told to load the agent")

    def was_started(self):
        self.assertEqual(self.changes()[-1][1], "bootstrap")


class WithTheRunKey(Settings, accounts.RunKeyAccount):
    how = f'the value "JobOS client" of the registry key HKCU\\{stand_ins.RUN}'

    def left_installed(self):
        self.assertEqual(self.registry.keys[stand_ins.RUN],
                         {"JobOS client": f'"{self.pythonw}" -P -m jobos client run'})
        self.assertEqual(self.started, [])

    def was_started(self):
        self.assertEqual(self.started[-1], [self.pythonw, "-P", "-m", "jobos", "client", "run"])


if __name__ == "__main__":
    unittest.main()
