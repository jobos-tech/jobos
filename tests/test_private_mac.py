"""The private windows of Safari, Chrome, Edge and Brave on a Mac: what the person is told and asked
of the permission that JobOS needs for them, when macOS asks for it, and what the commands say.

macOS, the helper application and the recorder are stand-ins here. What the application does with
the permission is in `tests/test_titles_mac.py` and `tests/test_leave_out_mac.py`.
"""

import contextlib
import json
import subprocess
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, setup
from jobos.client import icon_menu, leave_out, leave_out_cli, private_mac
from jobos.client.recorder import macos
from tests import test_client_describe as described
from tests import test_setup
from tests.test_leave_out_commands import Computer as Commands

FOUR = "Safari, Chrome, Edge and Brave"
RECORDED = f"Private windows of {FOUR} are recorded like any other window."
LEFT_OUT = f"Private windows of {FOUR} are left out from now on."
AGAIN = "`jobos client leave-out private on` asks this again.\n"
SAYS = ("Apps with this access can view and send email, edit contacts and photos, monitor your "
        "keyboard, track websites, record your screen, control any app on your Mac, and more.")
"""What macOS 27.2 has above its list, as it stood there."""


def one_row(text):
    return " ".join(text.split())


class OnAMac:
    """What the tests with the commands and those with the setup have in common: a helper
    application that knows the question, and a macOS that answers it as the person does."""

    release = "27.2"
    assertInOrder = test_setup.Computer.assertInOrder

    def a_mac(self):
        self.knows, self.allowed, self.turns_it_on = {"hears_titles": True}, False, True
        self.asks, self.looks, self.waited = [], [], []
        place = self.enterContext(tempfile.TemporaryDirectory())
        self.app = Path(place, "JobOS.app", "Contents", "MacOS", "JobOS")
        self.app.parent.mkdir(parents=True)
        self.app.touch()
        for target, name, put in (
                (leave_out, "SYSTEM", "mac"),
                (macos, "app_program", lambda _cfg: str(self.app)),
                (macos, "state", lambda app: self.knows if app == str(self.app) else {}),
                (macos, "may_hear_titles", self.looks_it_up),
                (macos, "ask_for_titles", self.macos_asks),
                (private_mac.time, "sleep", self.waited.append),
                (private_mac.platform, "mac_ver", lambda: (self.release, ("", "", ""), "arm64"))):
            self.enterContext(mock.patch.object(target, name, put))

    def looks_it_up(self, app):
        """macOS has the application on the page of the permission from now on."""
        self.looks.append(app)
        return self.allowed

    def macos_asks(self, app):
        self.asks.append(app)
        self.allowed = self.turns_it_on

    def allow(self):
        """The person has said yes, and has turned JobOS on in System Settings."""
        leave_out.ask_browsers(self.dirs)
        self.allowed = True


class TheCommands(OnAMac, Commands):
    def setUp(self):
        super().setUp()
        self.on_a_mac()
        self.how = "cut"
        self.a_mac()

    def recorder_hears(self, *apps, ago=1, **more):
        """The recorder looks at the windows, and these are the browsers that it can ask."""
        files.write_json(self.dirs.state / "front/now.json", {
            "at": self.clock.now - ago, "left_out": [], "how": "cut", "error": "",
            "hears": list(apps), **more})
        self.enterContext(mock.patch.object(private_mac.time, "time", lambda: self.clock.now))

    def at_a_terminal(self, *answers, word="on"):
        """What `leave-out private on` prints for a person who gives these answers."""
        answers = list(answers)

        def answer(asked):
            self.prompts.append(asked)
            given = answers.pop(0)
            if isinstance(given, type):
                raise given
            return given

        self.prompts = []
        with mock.patch.object(setup.Terminal, "interactive", lambda _: True), \
                mock.patch("builtins.input", answer):
            said = self.says("private", word)
        self.assertEqual(answers, [], "a question was not asked")
        return said

    def test_enter_is_a_no_and_macos_asks_nothing(self):
        said = self.at_a_terminal("")
        self.assertEqual((self.asks, self.prompts), ([], ["Your choice [1]: "]))
        self.assertInOrder(one_row(said), [
            f"Private windows of Firefox are left out from now on. For {FOUR} see below. Those of "
            "every other browser are recorded, because JobOS cannot tell them from ordinary ones "
            "here.",
            f"{FOUR} tell only a screen reader which of their windows are private.",
            f'a permission that it calls "Device Control and Data Access". It says of it: "{SAYS}"',
            "JobOS would do one thing with it: read the titles of the windows of these browsers.",
            f"Without it, private windows of {FOUR} are recorded like any other window.",
            "Let JobOS read these titles, so that it leaves their private windows out?",
            "1 Not now. 2 Yes, macOS asks next."])
        self.assertTrue(said.endswith(f"\n{AGAIN}"), said)
        self.assertEqual(self.at_a_terminal("1"), said)

    def test_whoever_leaves_the_question_has_said_no(self):
        for left in (KeyboardInterrupt, EOFError):
            with self.subTest(left):
                self.assertTrue(self.at_a_terminal(left).endswith(f"\n{AGAIN}"))
        self.assertEqual(self.asks, [])

    def test_yes_has_macos_ask_and_the_person_say_when_it_is_done(self):
        said = self.at_a_terminal("2", "")
        self.assertEqual(self.asks, [str(self.app)])
        self.assertEqual(self.prompts[1], "Press Enter once JobOS is turned on there, or to go on "
                                          "without it: ")
        self.assertInOrder(one_row(said), [
            "says that JobOS would like to control this Mac and access your data. Choose Open "
            "System Settings there, turn JobOS on in the list and give the password",
            "under Privacy & Security, Device Control and Data Access."])
        self.assertTrue(said.endswith(f"\n{LEFT_OUT}\n"), said)
        self.assertEqual(self.waited, [])
        self.assertNotIn("macOS shows a window", self.says("private", "on"), "it is there now")

    def test_where_it_is_not_turned_on_it_is_said_what_holds(self):
        self.turns_it_on = False
        said = one_row(self.at_a_terminal("2", ""))
        self.assertIn(f"macOS does not let JobOS read these titles yet. Private windows of {FOUR} "
                      "are recorded like any other window, and are left out once JobOS is turned "
                      "on in that list. `jobos client leave-out` says how it is.", said)
        self.assertNotIn(LEFT_OUT, said)
        self.assertEqual(self.waited, [1, 1, 1], "a recorder that runs needs a moment")

    def test_where_macos_does_not_open_the_application(self):
        with mock.patch.object(macos, "ask_for_titles", side_effect=OSError("it is damaged")):
            said = self.at_a_terminal("2")
        self.assertIn(f"macOS did not open the helper application at {self.app.parents[2]}: it is "
                      "damaged\n", said)
        self.assertNotIn("macOS shows a window", said)
        self.assertIn("macOS does not let JobOS read these titles yet.", said)

    def test_the_words_are_those_of_this_macos(self):
        old = ('calls "Accessibility". It says of it: "Allow the applications below to control '
               'your computer."', "control this computer using accessibility features. Choose",
               "under Privacy & Security, Accessibility.")
        new = (f'calls "Device Control and Data Access". It says of it: "{SAYS}"',
               "control this Mac and access your data. Choose",
               "under Privacy & Security, Device Control and Data Access.")
        for self.release, words in (("15.7.2", old), ("26.6", old), ("27.0", new), ("27.2.1", new),
                                    ("", new)):
            with self.subTest(self.release):
                self.allowed = False
                self.assertInOrder(one_row(self.at_a_terminal("2", "")), words)
                self.allowed = False
                self.assertIn(words[0].split('"')[1], self.says())

    def test_without_a_terminal_nobody_is_asked(self):
        """Such as for an agent that runs the command. The permission is the person's to give."""
        said = one_row(self.says("private", "on"))
        self.assertTrue(said.startswith("Private windows of Firefox are left out from now on."))
        self.assertTrue(said.endswith(
            f"For {FOUR}, run this command in a terminal of the Mac: it shows what macOS says of "
            'the permission "Device Control and Data Access", which this takes, and asks you.'))
        self.assertEqual(self.asks, [])

    def test_nobody_is_asked_where_nothing_would_change(self):
        knows = {"hears_titles": True}
        for case, self.knows, self.how in (("it was built before", {}, "cut"),
                                           ("it does not know private windows", knows, "apps"),
                                           ("it is allowed", knows, "cut")):
            with self.subTest(case):
                if case == "it is allowed":
                    self.allow()
                said = one_row(self.at_a_terminal())
                self.assertNotIn("screen reader", said)
                self.assertNotIn("below", said)
                self.assertEqual(private_mac.lacking(self.dirs), [])
        self.allowed = False
        self.assertEqual(self.at_a_terminal(word="off").count("`"), 2)
        self.assertEqual(self.asks, [])
        with mock.patch.object(leave_out, "SYSTEM", "windows"):
            self.assertEqual(private_mac.lacking(self.dirs), [])

    def test_nobody_looks_for_the_permission_before_the_person_has_said_yes(self):
        """macOS puts JobOS on the page of the permission as soon as it looks."""
        self.recorder_hears(ago=40)
        for words in ((), ("--json",), ("private", "on"), ("private", "off"), ("private", "on")):
            self.says(*words)
        self.in_the_status()
        self.at_a_terminal("")
        self.at_a_terminal(KeyboardInterrupt)
        self.allowed = True         # as for a program of the same name that was there before
        self.assertEqual(private_mac.lacking(self.dirs), list(leave_out.ASKED))
        listed = leave_out.list_file(self.dirs.state)
        self.assertEqual((self.looks, json.loads(listed.read_text())["asked"]), ([], {}))
        self.at_a_terminal("2", "")
        self.assertEqual(json.loads(listed.read_text())["asked"], leave_out.asked_windows())
        self.assertEqual(self.looks, [str(self.app)])

    def test_with_the_permission_the_command_names_all_of_them(self):
        self.allow()
        self.assertIn("Private windows of Brave, Chrome, Edge, Firefox and Safari are left out "
                      "from now on. Those of every other browser are recorded,",
                      one_row(self.says("private", "on")))

    def test_the_list_says_whose_are_recorded_and_what_jobos_does_with_the_permission(self):
        has = ('JobOS has the permission of macOS that is called "Device Control and Data Access". '
               "It reads the titles of the windows of {} with it, and does nothing else.")
        lacks = ("Private windows of {} are recorded like any other window. To know them, JobOS "
                 "would have to read the titles of these browsers' windows, which takes the "
                 'permission that macOS calls "Device Control and Data Access". `jobos client '
                 "leave-out private on` shows what macOS says of it, and asks you.")
        said = self.says()
        self.assertIn("\n  private windows         of Firefox, and of no other browser\n", said)
        self.assertIn(lacks.format(FOUR), one_row(said))
        self.assertNotIn("has the permission", said)
        self.assertEqual(json.loads(self.says("--json"))["browsers"], ["Firefox"])

        self.allow()
        said = self.says()
        self.assertIn("\n  private windows         of Brave, Chrome, Edge, Firefox and Safari, and "
                      "of no other browser\n", said)
        self.assertIn(has.format(FOUR), one_row(said))
        self.assertNotIn("like any other window", said)

        self.recorder_hears("com.apple.safari", "com.google.chrome")
        said = self.says()
        self.assertIn("of Chrome, Firefox and Safari, and of no other browser\n", said)
        self.assertInOrder(one_row(said), [has.format("Safari and Chrome"),
                                           lacks.format("Edge and Brave")])
        self.assertEqual(json.loads(self.says("--json"))["browsers"],
                         ["Chrome", "Firefox", "Safari"])

        leave_out.leave_private_out(self.dirs, False)
        said = self.says()
        self.assertNotIn("Safari", said)
        self.assertNotIn("Device Control", said)

    def test_the_recorder_that_looks_knows_it_better_than_the_application(self):
        """One that somebody has started in a terminal has the terminal's permissions."""
        self.allow()
        self.recorder_hears()
        self.assertEqual(private_mac.lacking(self.dirs), list(leave_out.ASKED))
        self.recorder_hears(ago=40)
        self.assertEqual(private_mac.lacking(self.dirs), [], "nobody looks now")
        self.app.unlink()
        self.assertEqual(private_mac.lacking(self.dirs), list(leave_out.ASKED), "none is built")

    def in_the_status(self):
        return leave_out_cli.in_the_status(self.dirs, described.status(), self.clock.now)

    def test_the_status_says_it_as_it_is(self):
        self.recorder_hears()
        self.assertEqual(self.in_the_status(), [
            f"Private windows of Firefox are left out. Those of {FOUR} are recorded like any other "
            "window: `jobos client leave-out` says why."])
        self.recorder_hears(*leave_out.asked_windows(), left_out=["Safari (private)"])
        self.assertEqual(self.in_the_status(), [
            "Safari (private) is left out of the picture.",
            "Private windows of Brave, Chrome, Edge, Firefox and Safari are left out."])
        leave_out.leave_private_out(self.dirs, False)
        self.assertEqual(self.in_the_status(), ["Safari (private) is left out of the picture."])
        self.file.write_text("{", "utf-8")
        self.assertEqual(self.in_the_status(), ["Safari (private) is left out of the picture."])

    def test_the_status_starts_no_application_and_says_nothing_of_an_older_recorder(self):
        self.seen(how="cut")
        with mock.patch.object(macos, "allowed", side_effect=AssertionError("it was started")):
            self.assertEqual(self.in_the_status(), [])

    def test_the_windows_are_those_that_the_application_hears(self):
        def window(name, app, title="Notes", **more):
            return {"app": app, "name": name, "title": title, "box": [0, 0, 9, 9],
                    "solid": False, "front": False, **more}

        there = [window("Safari", "com.apple.Safari", mark="Notes, Private Browsing"),
                 window("Google Chrome", "com.google.Chrome",
                        title="Notes - Google Chrome (Incognito)",
                        mark="Notes - Google Chrome (Incognito) - Google Chrome"),
                 window("Firefox", "org.mozilla.firefox")]
        module = types.SimpleNamespace(
            Capture=types.SimpleNamespace(leaves_out=lambda _cfg: "cut"),
            app_program=macos.app_program, recorded_boxes=lambda _cfg: [(0, 0, 1920, 1080)],
            windows=lambda app: [{**one, "mark": ""} for one in there],
            heard_windows=lambda app, directory: self.assertEqual(
                directory, self.dirs.state / "front") or there)
        with mock.patch("jobos.client.recorder.supervisor.capture_module", lambda: module):
            leave_out.ask_browsers(self.dirs)
            for self.allowed, private in ((True, ", private"), (False, "")):
                self.assertEqual(self.says("windows").splitlines()[1:], [
                    f"  Safari (com.apple.Safari{private}): can be seen"
                    + " and is left out" * bool(private),
                    "  Google Chrome (com.google.Chrome): can be seen",
                    "  Firefox (org.mozilla.firefox): can be seen"])

    def test_the_menu_of_the_icon_names_them_also_during_a_pause(self):
        menu = icon_menu.Menu(self.dirs, self.fail)
        for front, hears in (({}, []), ({"hears": ["com.apple.safari"]}, ["com.apple.safari"]),
                             ({}, ["com.apple.safari"]), ({"hears": []}, [])):
            self.assertEqual(menu._hears(front), hears)
        self.assertEqual(leave_out.whose("cut", ["com.apple.safari"]),
                         "of Firefox and Safari, and of no other browser")

    def test_the_names_are_those_of_the_file(self):
        self.assertEqual(sorted(leave_out.ASKED), sorted(
            one["name"] for one in leave_out._browsers() if "mac_asked" in one))


class TheSetup(OnAMac, test_setup.Computer):
    system = "darwin"

    def setUp(self):
        super().setUp()
        self.a_mac()
        (self.dirs.config / "recorder.json").write_text(json.dumps({"app": str(self.app)}))
        self.enterContext(mock.patch.object(private_mac, "at_the_setup", THE_REAL_ONE))
        self.enterContext(mock.patch.object(leave_out, "how", lambda _dirs: "cut"))
        self.enterContext(mock.patch.object(
            setup.Setup, "icon", lambda flow: flow.terminal.say("The icon.")))

    def asked_once(self, **options):
        """What the setup prints, and whether it lets the person be asked each time that it comes to
        these windows."""
        asked = []

        def at_the_setup(dirs, terminal, asks):
            asked.append(asks)
            return THE_REAL_ONE(dirs, terminal, asks)

        with mock.patch.object(private_mac, "at_the_setup", at_the_setup):
            code, out, err = self.first_run(**options)
        self.assertEqual((code, err), (0, ""))
        return out, asked

    def test_with_yes_macos_is_not_asked_and_the_command_is_named(self):
        self.gate = "recording"
        out, asked = self.asked_once(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((asked, self.asks, self.looks), ([False], [], []))
        self.assertInOrder(one_row(out), [
            "The recorder is recording the screen and the sound.", RECORDED,
            "`jobos client leave-out private on` shows what macOS says of it, and asks you.",
            "The icon."])

    def a_person_answers(self, *answers):
        """A first run on this Mac, after the questions whether the server and the recorder start
        at every login."""
        out, asked = self.asked_once(answers=["Yes.", "Yes.", *answers], job="Acme Ltd",
                                     wait=False)
        self.assertEqual(asked, [True])
        self.assertInOrder(one_row(out), [
            "The recorder is recording the screen and the sound.",
            f"{FOUR} tell only a screen reader which of their windows are private.",
            "1 Not now. 2 Yes, macOS asks next.", "The icon."])
        return out

    def test_enter_is_a_no_and_the_setup_goes_on(self):
        self.assertIn(AGAIN, self.a_person_answers(None))
        self.assertEqual((self.asks, self.looks), ([], []))

    def test_yes_has_macos_ask_and_the_setup_goes_on(self):
        self.assertIn(f"{LEFT_OUT}\nThe icon.\n", self.a_person_answers("macOS asks next", ""))
        self.assertEqual(self.asks, [str(self.app)])

    def test_nothing_is_said_where_nothing_is_lacking(self):
        self.allow()
        for case, self.knows in (("it is allowed", self.knows), ("an older one", {})):
            with self.subTest(case):
                said = []
                private_mac.at_the_setup(self.dirs, types.SimpleNamespace(say=said.append), True)
                self.assertEqual(said, [])

    def test_a_recorder_in_a_terminal_and_another_system_are_not_spoken_of(self):
        flow = setup.Setup(test_setup.Person(), self.starts, clock=self.clock, sleep=None,
                           system="darwin")
        flow.dirs = self.dirs
        with mock.patch.object(private_mac, "at_the_setup") as said:
            flow.started["client"] = "hand"
            flow.other_private_windows(True)
            flow.started["client"], flow.system = "login", "linux"
            flow.other_private_windows(True)
            said.assert_not_called()
            flow.system, flow.asks = "darwin", True
            for recording in (True, False):
                flow.other_private_windows(recording)
                self.assertIs(said.call_args.args[2], recording)

    def test_settings_that_cannot_be_read_end_no_setup(self):
        with mock.patch.object(leave_out, "how", side_effect=ValueError("no settings")):
            self.assertIsNone(private_mac.at_the_setup(self.dirs, None, True))


THE_REAL_ONE = private_mac.at_the_setup
BUNDLE = str(Path("/a/JobOS.app"))
PROGRAM = str(Path(BUNDLE, "Contents", "MacOS", "JobOS"))


class WhatTheApplicationIsTold(unittest.TestCase):
    """The module's side of the words of the application, with a stand-in for `open`."""

    def setUp(self):
        self.ran, self.prints, self.code = [], None, 0
        self.enterContext(mock.patch.object(macos.subprocess, "run", self.run_))

    def run_(self, command, **how):
        self.ran.append(command)
        self.assertLessEqual(how["timeout"], 20)
        if "-o" in command and self.prints is not None:
            Path(command[command.index("-o") + 1]).write_text(self.prints)
        return types.SimpleNamespace(returncode=self.code, stderr="no such file", stdout=b"[]")

    def test_macos_opens_it_to_ask(self):
        macos.ask_for_titles(PROGRAM)
        self.assertEqual(self.ran, [["open", "-n", "-W", BUNDLE, "--args", "titles"]])
        self.code = 1
        with self.assertRaisesRegex(OSError, "no such file"):
            macos.ask_for_titles(PROGRAM)
        with mock.patch.object(macos.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("open", 20)):
            macos.ask_for_titles(PROGRAM)

    def test_macos_opens_it_to_look_whether_it_is_allowed(self):
        """So that it asks in its own name, and not in that of the terminal."""
        for self.prints, allowed in (('{"allowed":true}', True), ('{"allowed":false}', False),
                                     ("[]", False), ("", False), (None, False)):
            with self.subTest(self.prints):
                self.assertIs(macos.may_hear_titles(PROGRAM), allowed)
                [*command, _, app, args, one, two] = self.ran[-1]
                self.assertEqual((command, app, args, one, two), (
                    ["open", "-n", "-W", "-g", "-o"], BUNDLE, "--args", "titles", "allowed"))

    def test_macos_opens_it_for_the_windows_that_it_hears(self):
        self.prints, directory = '[{"app": "com.apple.Safari", "mark": "Notes"}]', Path("front")
        self.assertEqual(macos.heard_windows(PROGRAM, directory), json.loads(self.prints))
        [command] = self.ran
        self.assertEqual([*command[:5], *command[6:]], [
            "open", "-n", "-W", "-g", "-o", BUNDLE, "--args", "windows", "front", "front"])
        for self.prints in ("", "{}", "[1]", None):
            with self.subTest(self.prints):
                self.assertEqual(macos.heard_windows(PROGRAM, directory), [])
                self.assertEqual(self.ran[-1], [PROGRAM, "windows"], "without what they say, then")


if __name__ == "__main__":
    unittest.main()
