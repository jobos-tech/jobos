"""The one line that installs what the recorder lacks: which one it is on each system, what `jobos
client check` and `jobos setup` say of it, and that the setup runs it where the person says so.

The computer is made of answers, as in `tests/test_recorder_needs.py`. Nothing here installs a
package: what would run the line is a stand-in, or a `sudo` of the test's own.
"""

import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, hermes, setup
from jobos.client import cli as client_cli
from jobos.client.recorder import needs
from tests import test_recorder_needs as computers
from tests import test_setup as first_runs

BINDINGS = "a Python with the D-Bus and GLib bindings"
YES, AGAIN, WITHOUT = "Yes.", "I have installed it: check again.", "Go on without it."
QUESTION = "Run it now, in this terminal?"
UPDATE = "sudo apt update; "


class Computer(computers.Computer):
    """A Debian or Ubuntu desktop on Wayland with nothing installed for JobOS yet, and `apt` with
    lists that have every package. `planned` are the packages of the installs that it was asked to
    plan."""

    def setUp(self):
        super().setUp()
        self.session = ("2", "wayland", False)
        self.programs = {"apt", "loginctl"}
        self.lists_know, self.planned = True, []
        self.installed = ("gstreamer1.0-plugins-base installed\n"
                          "gstreamer1.0-pipewire not-installed\n")

    def answer(self, command, **options):
        if command[0] == "dpkg-query":
            return subprocess.CompletedProcess(command, 1, self.installed, "no such package")
        if command[:3] == ["apt-get", "-s", "install"]:
            self.planned.append(command[3:])
            return subprocess.CompletedProcess(command, 0 if self.lists_know else 100)
        return super().answer(command, **options)

    def line(self, system="linux", again=False):
        return needs.one_line(needs.check(self.cfg, system), system, again)


class OnDebian(Computer):
    def test_one_line_has_every_package_once_in_the_order_of_the_needs(self):
        """Also those of the parts that cannot be looked into before GStreamer's tools are there,
        so that no second line is needed after the first. Of these the ones that are installed are
        left out, because they would be upgraded."""
        self.bindings = set()
        self.assertEqual(self.line(), (
            "sudo apt install ffmpeg pulseaudio-utils gstreamer1.0-tools gstreamer1.0-pipewire "
            "gstreamer1.0-plugins-ugly gstreamer1.0-plugins-bad python3-dbus python3-gi"))
        self.installed = "".join(f"{name} installed\n" for name, _ in needs._ELEMENTS.values())
        self.assertEqual(self.line(), "sudo apt install ffmpeg pulseaudio-utils gstreamer1.0-tools "
                                      "python3-dbus python3-gi")
        unknown = self.check()["GStreamer's elements"].line()
        self.assertTrue(unknown.endswith("could not be checked without `gst-inspect-1.0`"), unknown)

    def test_what_is_there_is_not_in_it(self):
        """As on a new Ubuntu, which has GStreamer without two of its packages."""
        self.programs |= {"gst-launch-1.0", "gst-inspect-1.0"}
        self.elements -= {"x264enc", "h264parse"}
        self.assertEqual(self.line(), "sudo apt install ffmpeg pulseaudio-utils "
                                      "gstreamer1.0-plugins-ugly gstreamer1.0-plugins-bad")
        self.programs |= {"ffmpeg", "pactl"}
        self.elements |= {"x264enc", "h264parse"}
        self.assertEqual((self.line(), self.missing()), ("", []))

    def test_on_x11(self):
        self.session, self.libxcb = ("2", "x11", False), False
        self.assertEqual(self.line(),
                         "sudo apt install ffmpeg pulseaudio-utils x11-utils libxcb1")

    def test_each_need_says_what_it_is_for_and_names_no_command_of_its_own(self):
        self.bindings = set()
        self.programs |= {"gst-inspect-1.0"}
        self.elements = set()
        said = [need.line() for need in needs.check(self.cfg, "linux") if not need.found]
        self.assertEqual(said, [
            "missing  ffmpeg: it makes the recordings. Where it lies elsewhere, name its place as "
            '"ffmpeg" in the recorder\'s settings',
            "missing  pactl: it tells which sound devices are in use",
            "missing  gst-launch-1.0: it reads the screen that the desktop shares",
            "missing  GStreamer's pipewiresrc: it takes the pictures from the desktop",
            "missing  GStreamer's videorate: it keeps the pictures at the rate of a recording",
            "missing  GStreamer's videoconvert: it converts the colors of the pictures",
            "missing  GStreamer's x264enc: it encodes the pictures",
            "missing  GStreamer's h264parse: it prepares the encoded pictures for the file",
            f"missing  {BINDINGS}: it asks the desktop to share the screen"])
        self.assertEqual(self.line().split().count("gstreamer1.0-plugins-base"), 1,
                         "two parts are in it")

    def test_without_apt_there_is_no_line_and_each_need_names_its_package(self):
        self.programs.discard("apt")
        self.bindings = set()
        self.assertEqual(self.line(), "")
        for need in needs.check(self.cfg, "linux"):
            if not need.found:
                self.assertIn("Debian and Ubuntu: sudo apt install ", need.line())
        self.assertEqual(self.planned, [])

    def test_lists_that_lack_a_package_are_fetched_before(self):
        """`apt` plans an install by its lists without any right. A new system can be without
        them, and one that was not used for long can have lists of packages that are gone."""
        self.assertNotIn(UPDATE, self.line())
        self.assertEqual(self.planned[0][:2], ["ffmpeg", "pulseaudio-utils"])
        self.assertEqual(self.line(again=True), UPDATE + self.line())
        self.lists_know = False
        self.assertTrue(self.line().startswith(f"{UPDATE}sudo apt install ffmpeg "))

    def test_an_apt_that_does_not_answer_has_its_lists_fetched(self):
        for error in (OSError("no such program"), subprocess.TimeoutExpired("apt-get", 1)):
            with mock.patch.object(needs.subprocess, "run", side_effect=error):
                found = needs.check(self.cfg, "linux")
                self.assertTrue(needs.one_line(found, "linux").startswith(UPDATE))
        self.assertIn("gstreamer1.0-plugins-base", needs.one_line(found, "linux"),
                      "what the system does not say to be installed is in the line")

    def test_an_ffmpeg_that_the_settings_name_by_its_place_is_none_that_a_package_brings(self):
        self.cfg["ffmpeg"] = "/opt/ffmpeg/bin/ffmpeg"
        self.assertNotIn(" ffmpeg", self.line())
        self.assertIn("install it (Debian and Ubuntu: sudo apt install ffmpeg)",
                      self.check()["ffmpeg"].detail)

    def test_an_ffmpeg_that_only_the_terminal_finds_is_in_the_line_and_named(self):
        self.login, self.at_login = "/login/bin", {"loginctl"}
        self.programs.add("ffmpeg")
        self.assertEqual(self.check()["ffmpeg"].detail,
                         "this terminal finds /usr/bin/ffmpeg, and a program that starts at login "
                         "does not. Install the system's, or name that path as \"ffmpeg\" in the "
                         "recorder's settings")
        self.assertIn(" ffmpeg ", self.line())


class OnTheOthers(Computer):
    """A Mac with Homebrew and a Windows with winget. Each lacks ffmpeg. Those without them are in
    `tests/test_setup_bare_mac.py` and `tests/test_setup_bare_windows.py`."""

    def test_the_line_is_that_of_the_systems_package_manager(self):
        self.programs = {"brew", "winget"}
        for system, line in (("darwin", "brew install ffmpeg"),
                             ("win32", "winget install Gyan.FFmpeg --source winget")):
            with self.subTest(system):
                self.assertEqual(self.line(system), line)
                self.assertEqual(self.line(system, again=True), line)
                self.assertNotIn("install", self.check(system)["ffmpeg"].detail)


class Said(Computer):
    """By `jobos client check`, and by the setup where nobody can answer."""

    def setUp(self):
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"JOBOS_HOME": home.name}))
        self.enterContext(mock.patch.object(client_cli, "_system", lambda: "linux"))
        self.enterContext(mock.patch.object(hermes, "in_terminal", side_effect=AssertionError))

    def by_the_command(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["client", "check"]), 1)
        return out.getvalue().splitlines()

    def by_the_setup(self, **more):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertTrue(setup.Setup(first_runs.Person(**more.pop("person", {})), None,
                                        system="linux", **more).check())
        return out.getvalue().splitlines()

    def test_the_line_stands_whole_at_the_end_and_nothing_is_run(self):
        said = self.by_the_command()
        self.assertEqual(said[-4:], [
            "3 of 6 missing. The recorder does not start without ffmpeg, and records once all of "
            "them are there.",
            "This line installs what is missing, and asks for your password:", "",
            f"    {self.line()}"])
        self.assertEqual(self.by_the_setup(yes=True)[-4:], said[-4:])
        self.assertEqual(self.by_the_setup(person={"terminal": False})[-4:], said[-4:])

    def test_where_something_else_is_missing_too_it_says_what_the_line_installs(self):
        self.session = ("", "none", False)
        self.assertEqual(self.by_the_command()[-3],
                         "This line installs ffmpeg and pactl, and asks for your password:")

    def test_where_nothing_is_missing_or_no_package_brings_it_no_line_is_named(self):
        self.programs = {"apt", "loginctl", "ffmpeg", "pactl"}
        self.session = ("", "none", False)
        self.assertRegex(self.by_the_command()[-1], "^1 of 7 missing[.]")

    def test_no_password_is_announced_where_none_is_asked_for(self):
        self.programs = {"winget"}
        found = [needs.Need("ffmpeg", False, packages=("ffmpeg",))]
        self.assertEqual(needs.above(found, "winget install ffmpeg", "win32"),
                         "This line installs what is missing:")


class Offered(unittest.TestCase):
    """The setup's step, for a person who can be asked. What is there after the line has run is
    given by a test: `then`, one list of the needs for each look."""

    FFMPEG = needs.Need("ffmpeg", False, "it makes the recordings", packages=("ffmpeg",))
    PACTL = needs.Need("pactl", False, "it tells", packages=("pulseaudio-utils",))
    THERE = [needs.Need("ffmpeg", True), needs.Need("pactl", True)]
    LINE = "sudo apt install ffmpeg pulseaudio-utils"

    def step(self, answers, *then, ends=0, system="linux"):
        """What was printed, for a person who gives these `answers`. Each run of the line ends with
        the status `ends`."""
        looks = iter([[self.FFMPEG, self.PACTL], *then])
        self.person, self.ran = first_runs.Person(answers), []
        self.defaults, choose = [], self.person.choose

        def chosen(question, choices, default=0):
            self.assertEqual((question, choices), (QUESTION, [YES, AGAIN, WITHOUT]))
            self.defaults.append(choices[default])
            return choose(question, choices, default)

        def run(command):
            self.ran.append(command)
            return ends

        out = io.StringIO()
        with mock.patch.object(needs, "check", lambda cfg, system: next(looks)), \
                mock.patch.object(needs, "_planned", lambda names: True), \
                mock.patch.object(self.person, "choose", chosen), \
                mock.patch.object(hermes, "in_terminal", run), \
                tempfile.TemporaryDirectory() as home, \
                mock.patch.dict(os.environ, {"JOBOS_HOME": home}), contextlib.redirect_stdout(out):
            self.assertTrue(setup.Setup(self.person, None, system=system).check())
        self.assertEqual(self.person.answers, [])
        return out.getvalue()

    def test_enter_runs_the_line_and_everything_is_looked_at_again(self):
        out = self.step([None], self.THERE)
        self.assertEqual(self.ran, [["sh", "-c", self.LINE]])
        self.assertEqual(self.defaults, [YES])
        self.assertIn("This line installs what is missing, and asks for your password:\n\n"
                      f"    {self.LINE}\n{QUESTION}\n", out)
        self.assertTrue(out.endswith("This computer has what the recorder needs.\n"), out)

    def test_whoever_installs_it_in_another_way_has_it_checked_again(self):
        self.step(["check again"], self.THERE)
        self.assertEqual(self.ran, [])
        self.step(["check again", None], [self.FFMPEG, self.PACTL], self.THERE)
        self.assertEqual((len(self.ran), self.defaults), (1, [YES, YES]))

    def test_without_it_the_setup_goes_on(self):
        self.step(["Go on without"])
        self.assertEqual(self.ran, [])

    def test_a_line_that_ends_with_a_failure_is_offered_again_and_enter_goes_on_without(self):
        """With the lists of the packages fetched first: old ones are one reason for it."""
        out = self.step(["Yes", None], [self.FFMPEG, self.PACTL], ends=100)
        self.assertEqual(self.defaults, [YES, WITHOUT])
        self.assertEqual(self.ran, [["sh", "-c", self.LINE]])
        failed = "The line did not end well, and what it said last stands above.\n"
        self.assertIn(f"{failed}missing  ffmpeg", out)
        self.assertIn(f"    {UPDATE}{self.LINE}\n", out)
        self.step(["Yes", "Yes"], [self.FFMPEG, self.PACTL], self.THERE, ends=100)
        self.assertEqual(self.ran[1], ["sh", "-c", UPDATE + self.LINE])

    def test_one_that_ends_well_and_does_not_bring_it_is_not_what_enter_runs_again(self):
        out = self.step([None, None], [self.THERE[0], self.PACTL])
        self.assertEqual((self.defaults, len(self.ran)), ([YES, WITHOUT], 1))
        self.assertNotIn("did not end well", out)

    def test_on_windows_the_line_is_started_as_a_program(self):
        with mock.patch.object(self, "FFMPEG", needs.Need("ffmpeg", False,
                                                         packages=("Gyan.FFmpeg",))), \
                mock.patch.object(self, "PACTL", needs.Need("macOS", True)), \
                mock.patch.object(needs, "_has_manager", return_value=True), \
                mock.patch.object(needs.programs, "find", lambda name, *more: f"/there/{name}"):
            self.step([None], self.THERE, system="win32")
        self.assertEqual(self.ran, [["/there/winget", "install", "Gyan.FFmpeg", "--source",
                                     "winget"]])


@unittest.skipIf(os.name == "nt", "the line is a shell's")
class Run(unittest.TestCase):
    """The line in a shell, with a `sudo` that notes what it was asked for."""

    def test_packages_are_installed_also_where_a_list_cannot_be_fetched(self):
        with tempfile.TemporaryDirectory() as home:
            asked = Path(home, "asked")
            sudo = Path(home, "sudo")
            sudo.write_text(f'#!/bin/sh\necho "$*" >> "{asked}"\ntest "$2" = install\n')
            sudo.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": f"{home}{os.pathsep}{os.environ['PATH']}"}):
                status = hermes.in_terminal(needs.command(f"{UPDATE}sudo apt install a b", "linux"))
            self.assertEqual((status, asked.read_text().splitlines()),
                             (0, ["apt update", "apt install a b"]))


if __name__ == "__main__":
    unittest.main()
