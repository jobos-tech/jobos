"""The private windows of Safari, Chrome, Edge and Brave on a Mac: what the person is told and asked
before JobOS asks the browsers, when macOS asks them, and what the commands say.

macOS, the helper application and the recorder are stand-ins here. What the application asks the
browsers and does with the answers is in `tests/test_events_mac.py`, `tests/test_titles_mac.py` and
`tests/test_leave_out_mac.py`.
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

THREE = "Chrome, Edge and Brave"
FOUR = f"Safari, {THREE}"
CHROME, EDGE, BRAVE = "com.google.chrome", "com.microsoft.edgemac", "com.brave.browser"
SAFARI = "com.apple.safari"
RECORDED = ("Private windows of {} are recorded like any other window, until you let JobOS ask "
            "which windows are private: `jobos client leave-out private on`.")
LEFT_OUT = "Private windows of {} are left out from now on."
REFUSED = ("macOS does not let JobOS ask {} which windows are private, so they are recorded like "
           "any other window. The switch for that is in System Settings, under Privacy & Security, "
           "Automation, JobOS.")
AGAIN = "`jobos client leave-out private on` asks this again.\n"
SAYS = ("Apps with this access can view and send email, edit contacts and photos, monitor your "
        "keyboard, track websites, record your screen, control any app on your Mac, and more.")
"""What macOS 27.2 has above its list, as it stood there."""


def one_row(text):
    return " ".join(text.split())


class OnAMac:
    """What the tests with the commands and those with the setup have in common: a helper
    application that knows the questions, and a macOS that answers them as the person does."""

    release = "27.2"
    assertInOrder = test_setup.Computer.assertInOrder

    def a_mac(self):
        self.knows, self.clicks, self.turns_it_on = {"asks_browsers": True}, {}, True
        # What macOS says of each browser, and which of those with an Apple Event run now.
        self.says_macos, self.running, self.has = {}, [CHROME, EDGE, BRAVE], [CHROME, EDGE, BRAVE]
        self.asks, self.looks, self.waited, self.opened = [], [], [], []
        place = self.enterContext(tempfile.TemporaryDirectory())
        self.app = Path(place, "JobOS.app", "Contents", "MacOS", "JobOS")
        self.app.parent.mkdir(parents=True)
        self.app.touch()
        for target, name, put in (
                (leave_out, "SYSTEM", "mac"),
                (leave_out, "_installed", lambda: [
                    leave_out.Listed(app.title(), "A browser") for app in self.has]),
                (macos, "app_program", lambda _cfg: str(self.app)),
                (macos, "state", lambda app: self.knows if app == str(self.app) else {}),
                (macos, "browsers", self.application_says),
                (macos, "ask_for_titles", self.macos_asks_for_titles),
                (private_mac.time, "sleep", self.waited.append),
                (macos, "show_settings", self.opened.append),
                (private_mac.platform, "mac_ver", lambda: (self.release, ("", "", ""), "arm64"))):
            self.enterContext(mock.patch.object(target, name, put))

    def application_says(self, app, directory, asks=False):
        """What the application answers about the browsers on the list in force. macOS has it on the
        page of the permission for Safari from then on, where the list has Safari."""
        self.assertEqual((app, directory), (str(self.app), self.dirs.state / "front"))
        listed = json.loads((directory / "list.json").read_text())
        self.looks.append([*listed["asked"], *listed["events"]])
        said = {one: self.says_macos.get(one, "refused") for one in listed["asked"]}
        for one in listed["events"]:
            said[one] = self.says_macos.get(one, "open" if one in self.running else "gone")
            if asks and said[one] == "open" and one in self.running:
                self.asks.append(one)
                click = self.clicks.get(one, "allowed")
                if isinstance(click, type):
                    raise click
                said[one] = self.says_macos[one] = click
        return said

    def macos_asks_for_titles(self, app):
        self.asks.append(app)
        if self.turns_it_on:
            self.says_macos[SAFARI] = "allowed"

    def allow(self, *apps):
        """The person has said yes to everything, and macOS allows these."""
        leave_out.ask_browsers(self.dirs)
        leave_out.ask_safari(self.dirs)
        self.says_macos = dict.fromkeys(apps or (SAFARI, CHROME, EDGE, BRAVE), "allowed")


class TheCommands(OnAMac, Commands):
    def setUp(self):
        super().setUp()
        self.on_a_mac()
        self.how = "cut"
        self.a_mac()

    def recorder_says(self, ago=1, left_out=(), **browsers):
        """The recorder looks at the windows, and this is what macOS has said of the browsers."""
        names = {name.lower(): app for app, name in leave_out.by_event().items()}
        files.write_json(self.dirs.state / "front/now.json", {
            "at": self.clock.now - ago, "left_out": [*left_out], "how": "cut", "error": "",
            "browsers": {names.get(name, SAFARI): state for name, state in browsers.items()}})
        self.enterContext(mock.patch.object(private_mac.time, "time", lambda: self.clock.now))

    def lacking(self):
        """The browsers whose private windows are recorded, as every command goes by it."""
        return leave_out.recorded(private_mac._told(self.dirs))

    def in_force(self):
        listed = json.loads(leave_out.list_file(self.dirs.state).read_text())
        return listed["asked"], listed["events"]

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

    def test_enter_is_a_yes_for_three_of_them_and_a_no_for_safari(self):
        said = self.at_a_terminal("", "")
        self.assertEqual(self.asks, [BRAVE, CHROME, EDGE])
        self.assertInOrder(one_row(said), [
            f"Private windows of Firefox are left out from now on. For {FOUR} see below. Those of "
            "every other browser are recorded, because JobOS cannot tell them from ordinary ones "
            "here.",
            f"JobOS can leave the private windows of {THREE} out. For that it asks these browsers "
            "which windows are private, and their place and title. It reads no page and changes "
            "nothing.",
            "macOS asks you once for each of them whether JobOS may do that. Choose Allow there. "
            "About a browser that does not run now it asks the first time that it runs while JobOS "
            "records.",
            f"Leave the private windows of {THREE} out of the recording?",
            "1 Yes, leave them out. 2 No, record them like any other window.",
            f"macOS asks now about each of {THREE} that is open.", LEFT_OUT.format(THREE),
            "Safari tells only a screen reader which of its windows are private."])
        self.assertTrue(said.endswith(f"\n{AGAIN}"), said)
        self.assertEqual(self.in_force(), ({}, [BRAVE, CHROME, EDGE]))
        self.asks.clear()
        again = self.at_a_terminal("")
        self.assertNotIn("JobOS can leave", again, "nothing is asked twice but what is lacking")
        self.assertEqual(self.asks, [])

    def test_no_has_nobody_asked(self):
        said = self.at_a_terminal("2", "1")
        self.assertEqual((self.asks, self.looks, self.in_force()), ([], [], ({}, [])))
        self.assertEqual(said.count(AGAIN), 2)

    def test_the_question_names_those_that_this_mac_has(self):
        self.has = [CHROME]
        said = one_row(self.at_a_terminal("", ""))
        self.assertIn("For Safari and Chrome see below.", said)
        self.assertInOrder(said, [
            "JobOS can leave the private windows of Chrome out. For that it asks the browser which "
            "windows are private,", "macOS asks you once whether JobOS may do that.",
            "Leave the private windows of Chrome out of the recording?",
            "If Chrome is open, macOS asks about it now.", LEFT_OUT.format("Chrome")])
        self.assertNotIn("Edge", said)
        self.assertEqual(self.in_force()[1], [BRAVE, CHROME, EDGE],
                         "one that is installed later is asked too")

    def test_nobody_is_told_that_macos_asks_now_about_one_that_is_closed(self):
        """Of one that does not run the application says what the recorder heard last."""
        self.has, self.running, self.says_macos = [CHROME], [], {CHROME: "open"}
        said = one_row(self.at_a_terminal("", ""))
        self.assertEqual(self.asks, [])
        self.assertInOrder(said, [
            "If Chrome is open, macOS asks about it now.", "macOS asks you once about Chrome, the "
            "first time that it runs while JobOS records."])

    def test_a_mac_without_one_of_them_is_asked_about_safari_alone(self):
        self.has = []
        self.assertNotIn("JobOS can leave", self.at_a_terminal(""))
        self.assertEqual(self.prompts, ["Your choice [1]: "])

    def test_one_that_does_not_run_is_asked_about_later(self):
        self.running = [CHROME]
        said = one_row(self.at_a_terminal("", ""))
        self.assertEqual(self.asks, [CHROME])
        self.assertInOrder(said, ["If Chrome is open, macOS asks about it now.",
                                  LEFT_OUT.format("Chrome"),
                                  "macOS asks you once about Edge and Brave, the first time that "
                                  "each of them runs while JobOS records. Until you have answered, "
                                  "JobOS records none of its windows."])
        self.assertInOrder(one_row(self.says()), [
            "of Brave, Chrome, Edge and Firefox, and of no other browser",
            "macOS asks you once about Edge and Brave,"])
        self.running, self.asks[:] = [], []
        leave_out.settings_file(self.dirs).unlink()
        self.says_macos.clear()
        self.assertNotIn("macOS asks about", one_row(self.at_a_terminal("", "")))
        self.assertEqual(self.asks, [])

    def test_a_browser_that_is_left_out_as_a_whole_is_no_question(self):
        """The person can have it on their own list. Then none of its windows is recorded, so
        nothing says that the private ones are, and nobody has macOS ask about it."""
        leave_out.add(self.dirs, "com.apple.Safari", "Safari")
        leave_out.add(self.dirs, "com.google.Chrome", "Google Chrome")
        self.assertEqual(self.lacking(), ["Edge", "Brave"])
        said = one_row(self.says())
        self.assertIn("Private windows of Edge and Brave are recorded like any other window", said)
        self.assertNotIn("Safari's", said)
        self.recorder_says()
        self.assertEqual(self.in_the_status(), [
            "Private windows of Firefox are left out. Those of Edge and Brave are recorded like "
            "any other window: `jobos client leave-out` says why."])
        said = one_row(self.at_a_terminal(""))
        self.assertIn("For Edge and Brave see below.", said)
        self.assertNotIn("Safari tells", said)
        self.assertEqual(self.asks, sorted([EDGE, BRAVE]))
        self.assertEqual(self.in_force(), ({}, sorted([EDGE, BRAVE])))
        self.recorder_says(edge="allowed", brave="allowed")
        self.assertEqual(self.in_the_status(), [
            "Private windows of Brave, Edge and Firefox are left out."])
        leave_out.add(self.dirs, "com.microsoft.edgemac", "Microsoft Edge")
        leave_out.add(self.dirs, "com.brave.browser", "Brave Browser")
        self.assertEqual(self.lacking(), [])
        self.assertEqual(self.in_force(), ({}, []))
        self.recorder_says()
        self.assertEqual(self.in_the_status(), ["Private windows of Firefox are left out."])

    def test_it_is_a_question_again_once_it_is_not_on_that_list(self):
        self.allow()
        leave_out.add(self.dirs, "com.apple.Safari", "Safari")
        self.assertEqual(self.in_force(), ({}, sorted([BRAVE, CHROME, EDGE])))
        leave_out.remove(self.dirs, "Safari")
        self.assertEqual([*self.in_force()[0]], [SAFARI])
        self.assertEqual(self.lacking(), [])

    def test_one_who_has_allowed_safari_is_asked_about_the_others_alone(self):
        leave_out.ask_safari(self.dirs)
        self.says_macos = {SAFARI: "allowed"}
        said = self.at_a_terminal("")
        self.assertIn(f"For {THREE} see below.", one_row(said))
        self.assertNotIn("Safari tells", said)

    def test_after_a_no_to_macos_the_switch_is_named_and_nobody_is_asked_again(self):
        self.clicks = {EDGE: "refused"}
        said = one_row(self.at_a_terminal("", ""))
        self.assertInOrder(said, [LEFT_OUT.format("Chrome and Brave"), REFUSED.format("Edge")])
        self.asks.clear()
        said = one_row(self.at_a_terminal(""))
        self.assertIn(REFUSED.format("Edge"), said)
        self.assertNotIn("JobOS can leave", said)
        self.assertEqual(self.asks, [])

    def test_whoever_leaves_a_question_has_said_no_to_it(self):
        for left in (KeyboardInterrupt, EOFError):
            with self.subTest(left):
                self.assertTrue(self.at_a_terminal(left).endswith(f"\n{AGAIN}"))
        self.assertEqual((self.asks, self.in_force()), ([], ({}, [])))
        self.assertTrue(self.at_a_terminal("2", KeyboardInterrupt).endswith(f"\n{AGAIN}"))
        self.assertEqual(self.asks, [])

    def test_a_ctrl_c_while_macos_asks_takes_no_yes_back(self):
        self.clicks = {BRAVE: KeyboardInterrupt}
        self.assertTrue(self.at_a_terminal("").endswith(f"\n{AGAIN}"))
        self.assertEqual(self.in_force()[1], [BRAVE, CHROME, EDGE])

    # -- Safari ------------------------------------------------------------------------------------

    def about_safari(self, *answers):
        self.has = []
        return self.at_a_terminal(*answers)

    def test_the_question_about_safari_says_what_macos_says_of_the_permission(self):
        said = self.about_safari("")
        self.assertEqual((self.asks, self.opened), ([], []))
        self.assertInOrder(one_row(said), [
            "Safari tells only a screen reader which of its windows are private. macOS lets a "
            'program hear that with a permission that it calls "Device Control and Data Access". '
            f'It says of it: "{SAYS}"',
            "JobOS would do one thing with it: read the titles of Safari's windows. Without it, "
            "private windows of Safari are recorded like any other window.",
            "Let JobOS read these titles, so that it leaves Safari's private windows out?",
            "1 Not now. 2 Yes, macOS asks next."])
        self.assertEqual(self.about_safari("1"), said)

    def test_yes_has_macos_ask_and_the_person_say_when_it_is_done(self):
        said = self.about_safari("2", "")
        self.assertEqual((self.asks, self.opened), ([str(self.app)], []))
        self.assertEqual(self.prompts[1], "Press Enter once JobOS is turned on there, or to go on "
                                          "without it: ")
        self.assertInOrder(one_row(said), [
            "says that JobOS would like to control this Mac and access your data. Choose Open "
            "System Settings there, turn JobOS on in the list and give the password",
            "under Privacy & Security, Device Control and Data Access."])
        self.assertTrue(said.endswith(f"\n{LEFT_OUT.format('Safari')}\n"), said)
        self.assertEqual((self.waited, self.in_force()), ([], (leave_out.asked_windows(), [])))
        self.assertNotIn("Safari tells", self.about_safari(), "it is there now")

    def test_macos_27_3_shows_no_window_and_the_steps_are_said(self):
        self.release = "27.3.1"
        said = self.about_safari("2", "")
        self.assertEqual(self.asks, [str(self.app)], "macOS offers JobOS there from then on")
        self.assertEqual(self.opened, [private_mac.PAGE])
        self.assertInOrder(one_row(said), [
            'a permission that it calls "System & App Protection Override". It says of it: "Apps '
            "that override system and app protections can fully control your Mac and apps, which "
            'allows them to gain access to all of your data."',
            "1 Not now. 2 Yes, for Safari alone.",
            "System Settings shows that page now. Press the plus sign there and choose JobOS under "
            'Recently Requested. Then choose "Choose Apps" and not the button on the left, which '
            "would give JobOS the whole Mac. Press the plus sign again, choose Safari, press Add "
            "and give the password of the account. At last choose Always in the menu beside "
            "Safari, give the password once more and press Done. With Ask First, which stands "
            "there before, macOS lets JobOS hear Safari only until the next day.",
            LEFT_OUT.format("Safari")])
        self.assertNotIn("macOS shows a window", said)
        self.assertEqual(self.prompts[1], "Press Enter once Safari stands there with Always, or to "
                                          "go on without it: ")

    def test_where_it_is_not_turned_on_it_is_said_what_holds(self):
        self.turns_it_on = False
        for self.release, done in (("27.2", "JobOS is turned on there"),
                                   ("27.3", "Safari stands there with Always")):
            with self.subTest(self.release):
                self.waited.clear()
                said = one_row(self.about_safari("2", ""))
                self.assertIn("macOS does not let JobOS read these titles yet. Private windows of "
                              "Safari are recorded like any other window, and are left out once "
                              f"{done}. `jobos client leave-out` says how it is.", said)
                self.assertNotIn(LEFT_OUT.format("Safari"), said)
                self.assertEqual(self.waited, [1, 1, 1], "a recorder that runs needs a moment")

    def test_where_macos_does_not_open_the_application(self):
        with mock.patch.object(macos, "ask_for_titles", side_effect=OSError("it is damaged")):
            said = self.about_safari("2")
        self.assertIn(f"macOS did not open the helper application at {self.app.parents[2]}: it is "
                      "damaged\n", said)
        self.assertNotIn("macOS shows a window", said)
        self.assertIn("macOS does not let JobOS read these titles yet.", said)

    def test_the_words_are_those_of_this_macos(self):
        for self.release, this in (("15.7.2", private_mac.ACCESSIBILITY),
                                   ("26.6", private_mac.ACCESSIBILITY),
                                   ("27.0", private_mac.DEVICE_CONTROL),
                                   ("27.2.1", private_mac.DEVICE_CONTROL),
                                   ("27.3", private_mac.OVERRIDE), ("28", private_mac.OVERRIDE),
                                   ("", private_mac.OVERRIDE)):
            with self.subTest(self.release):
                self.assertIs(private_mac.permission(), this)
                self.says_macos.clear()
                self.assertInOrder(one_row(self.about_safari("2", "")), [
                    f'calls "{this.name}". It says of it: "{this.says}"', this.yes, this.then])
                self.assertIn(this.name, self.says())
        self.assertIn("control this computer using accessibility features. Choose",
                      private_mac.ACCESSIBILITY.then)

    # -- when nobody is asked ----------------------------------------------------------------------

    def test_without_a_terminal_nobody_is_asked(self):
        """Such as for an agent that runs the command. The permissions are the person's to give."""
        said = one_row(self.says("private", "on"))
        self.assertTrue(said.startswith("Private windows of Firefox are left out from now on."))
        self.assertTrue(said.endswith(
            f"For {FOUR}, run this command in a terminal of the Mac: it says what macOS asks of "
            "you there, and asks you first."), said)
        self.assertEqual((self.asks, self.in_force()), ([], ({}, [])))

    def test_nobody_is_asked_where_nothing_would_change(self):
        knows = {"asks_browsers": True}
        for system in ("windows", "linux"):
            with mock.patch.object(leave_out, "SYSTEM", system):
                self.assertIsNone(leave_out.told(self.dirs, 0), system)
        for case, self.knows, self.how in (("it was built before", {"hears_titles": True}, "cut"),
                                           ("it does not know private windows", knows, "apps"),
                                           ("it is allowed", knows, "cut")):
            with self.subTest(case):
                if case == "it is allowed":
                    self.allow()
                self.assertNotIn("below", one_row(self.at_a_terminal()))
                self.assertEqual(self.lacking(), [])
        self.assertEqual(self.at_a_terminal(word="off").count("`"), 2)
        self.assertEqual(self.in_force(), ({}, []))
        self.assertEqual(self.asks, [])

    def test_nobody_looks_before_the_person_has_said_yes(self):
        """macOS puts JobOS on the page of the permission for Safari as soon as it looks."""
        self.recorder_says(ago=40)
        for words in ((), ("--json",), ("private", "on"), ("private", "off"), ("private", "on")):
            self.says(*words)
        self.in_the_status()
        self.at_a_terminal("2", "")
        self.at_a_terminal(KeyboardInterrupt)
        self.says_macos = {SAFARI: "allowed"}   # as for a program of the same name from before
        self.assertEqual(self.lacking(), ["Safari", "Chrome", "Edge", "Brave"])
        self.assertEqual(self.looks, [])
        self.at_a_terminal("", "")
        self.assertNotIn(SAFARI, sum(self.looks, []), "the yes was not to Safari")

    # -- what the commands say ---------------------------------------------------------------------

    def test_with_everything_allowed_the_command_names_all_of_them(self):
        self.allow()
        self.assertIn("Private windows of Brave, Chrome, Edge, Firefox and Safari are left out "
                      "from now on. Those of every other browser are recorded,",
                      one_row(self.says("private", "on")))

    ASKS = ("JobOS asks {} which windows are private, and their place and title. It reads no page "
            "and changes nothing.")
    HEARS = ('JobOS has the permission of macOS that is called "Device Control and Data Access". '
             "It reads the titles of Safari's windows with it, and does nothing else.")

    def test_the_list_says_for_each_what_holds(self):
        said = self.says()
        self.assertIn("\n  private windows         of Firefox, and of no other browser\n", said)
        self.assertIn(RECORDED.format(FOUR), one_row(said))
        self.assertEqual(json.loads(self.says("--json"))["browsers"], ["Firefox"])

        self.allow()
        said = self.says()
        self.assertIn("\n  private windows         of Brave, Chrome, Edge, Firefox and Safari, and "
                      "of no other browser\n", said)
        self.assertInOrder(one_row(said), [self.ASKS.format(THREE), self.HEARS])
        self.assertNotIn("like any other window", said)

        self.recorder_says(chrome="allowed", edge="refused", brave="open", safari="refused")
        said = self.says()
        self.assertIn("of Brave, Chrome and Firefox, and of no other browser\n", said)
        self.assertInOrder(one_row(said), [
            self.ASKS.format("Chrome"),
            "macOS asks you once about Brave, the first time that it runs while JobOS records. "
            "Until you have answered, JobOS records none of its windows.",
            REFUSED.format("Edge"),
            "macOS does not let JobOS read the titles of Safari's windows, so its private windows "
            "are recorded like any other window. `jobos client leave-out private on` says what to "
            "do."])
        self.assertNotIn("has the permission", said)
        self.assertEqual(json.loads(self.says("--json"))["browsers"],
                         ["Brave", "Chrome", "Firefox"])

        leave_out.leave_private_out(self.dirs, False)
        self.assertNotIn("Safari", self.says())

    def test_one_that_is_not_installed_is_not_said_to_be_recorded(self):
        self.has = [EDGE]
        self.assertIn(RECORDED.format("Safari and Edge"), one_row(self.says()))

    def test_the_recorder_that_looks_knows_it_better_than_the_application(self):
        """One that somebody has started in a terminal has the terminal's permissions."""
        self.allow()
        self.recorder_says(chrome="refused", edge="allowed", brave="allowed", safari="refused")
        self.assertEqual(self.lacking(), ["Safari", "Chrome"])
        self.recorder_says(ago=40)
        self.assertEqual(self.lacking(), [], "nobody looks now")
        self.app.unlink()
        self.assertEqual(self.lacking(), ["Safari"], "none is built")

    def in_the_status(self):
        return leave_out_cli.in_the_status(self.dirs, described.status(), self.clock.now)

    def test_the_status_says_it_as_it_is(self):
        self.recorder_says()
        self.assertEqual(self.in_the_status(), [
            f"Private windows of Firefox are left out. Those of {FOUR} are recorded like any other "
            "window: `jobos client leave-out` says why."])
        self.allow()
        self.recorder_says(chrome="allowed", edge="open", brave="refused", safari="allowed",
                           left_out=["Google Chrome (perhaps private)"])
        self.assertEqual(self.in_the_status(), [
            "Google Chrome (perhaps private) is left out of the picture.",
            "Private windows of Chrome, Edge, Firefox and Safari are left out. Those of Brave are "
            "recorded like any other window: `jobos client leave-out` says why."])
        self.recorder_says(chrome="allowed", edge="allowed", brave="allowed", safari="allowed")
        self.assertEqual(self.in_the_status(), [
            "Private windows of Brave, Chrome, Edge, Firefox and Safari are left out."])
        leave_out.leave_private_out(self.dirs, False)
        self.assertEqual(self.in_the_status(), [])
        self.file.write_text("{", "utf-8")
        self.assertEqual(self.in_the_status(), [])

    def test_the_status_starts_no_application_and_says_nothing_of_an_older_recorder(self):
        self.seen(how="cut")
        with mock.patch.object(macos, "browsers", side_effect=AssertionError("it was started")):
            self.assertEqual(self.in_the_status(), [])

    def test_the_windows_are_those_that_the_browsers_tell(self):
        def window(name, app, title="Notes", **more):
            return {"app": app, "name": name, "title": title, "box": [0, 0, 9, 9],
                    "solid": False, "front": False, **more}

        there = [window("Safari", "com.apple.Safari", mark="Notes, Private Browsing"),
                 window("Google Chrome", "com.google.Chrome", mark="private"),
                 window("Google Chrome", "com.google.Chrome", mark="ordinary"),
                 window("Google Chrome", "com.google.Chrome", mark="perhaps private"),
                 window("Google Chrome", "com.google.Chrome",
                        title="Notes - Google Chrome (Incognito)"),
                 window("Firefox", "org.mozilla.firefox")]
        heard = []
        module = types.SimpleNamespace(
            Capture=types.SimpleNamespace(leaves_out=lambda _cfg: "cut"),
            app_program=macos.app_program, recorded_boxes=lambda _cfg: [(0, 0, 1920, 1080)],
            windows=lambda app: [{**one, "mark": ""} for one in there],
            heard_windows=lambda app, directory: heard.append(directory) or there)
        with mock.patch("jobos.client.recorder.supervisor.capture_module", lambda: module):
            kinds = [", private", ", private", "", ", perhaps private", "", ""]
            for allowed, kinds in ((False, [""] * 6), (True, kinds)):
                if allowed:
                    self.allow()
                self.assertEqual(self.says("windows").splitlines()[1:], [
                    f"  {one['name']} ({one['app']}{kind}): can be seen"
                    + " and is left out" * bool(kind) for one, kind in zip(there, kinds)])
                self.assertEqual(heard, [self.dirs.state / "front"] * allowed,
                                 "the application is not opened for it before the person's yes")

    def test_the_menu_of_the_icon_names_them_also_during_a_pause(self):
        menu = icon_menu.Menu(self.dirs, self.fail)
        for front, said in (({}, {}), ({"browsers": {CHROME: "allowed"}}, {CHROME: "allowed"}),
                            ({}, {CHROME: "allowed"}), ({"browsers": {}}, {})):
            self.assertEqual(menu._said(front), said)
        self.allow(CHROME)
        found = leave_out.current(self.dirs)
        self.assertEqual(
            leave_out.whose("cut", leave_out.by_name(found, {CHROME: "allowed", EDGE: "refused",
                                                             BRAVE: "refused"})),
            "of Chrome and Firefox, and of no other browser")

    def test_the_names_are_those_of_the_file(self):
        named = {key: sorted(one["name"] for one in leave_out._browsers() if key in one)
                 for key in ("mac_asked", "mac_events")}
        self.assertEqual(named, {"mac_asked": [leave_out.SAFARI],
                                 "mac_events": sorted(leave_out.BY_EVENT)})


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

        def at_the_setup(dirs, terminal, asks, records):
            asked.append(asks)
            return THE_REAL_ONE(dirs, terminal, asks, records)

        with mock.patch.object(private_mac, "at_the_setup", at_the_setup):
            code, out, err = self.first_run(**options)
        self.assertEqual((code, err), (0, ""))
        return out, asked

    def test_with_yes_macos_is_not_asked_and_the_command_is_named(self):
        self.gate = "recording"
        out, asked = self.asked_once(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((asked, self.asks, self.looks), ([False], [], []))
        self.assertInOrder(one_row(out), [
            "The recorder is recording the screen and the sound.", RECORDED.format(FOUR),
            "The icon."])

    def a_person_answers(self, *answers):
        """A first run on this Mac, after the questions whether the server and the recorder start
        at every login."""
        out, asked = self.asked_once(answers=["Yes.", "Yes.", *answers], job="Acme Ltd",
                                     wait=False)
        self.assertEqual(asked, [True])
        self.assertInOrder(one_row(out), [
            "The recorder is recording the screen and the sound.",
            f"JobOS can leave the private windows of {THREE} out.",
            "1 Yes, leave them out. 2 No, record them like any other window.",
            RECORDED.format("Safari"), "The icon."])
        return out

    def test_enter_is_a_yes_and_macos_asks_about_those_that_run(self):
        self.running = [CHROME]
        out = one_row(self.a_person_answers(None))
        self.assertInOrder(out, [
            "macOS asks you once for each of them", "If Chrome is open, macOS asks about it now.",
            LEFT_OUT.format("Chrome"), "macOS asks you once about Edge and Brave, the first time "
            "that each of them runs while JobOS records."])
        self.assertEqual(self.asks, [CHROME])
        self.assertNotIn("screen reader", out, "Safari is no question of the setup")

    def test_a_no_is_a_no_and_the_setup_goes_on(self):
        self.assertIn(AGAIN, self.a_person_answers("No, record them"))
        self.assertEqual((self.asks, self.looks), ([], []))

    def test_without_one_of_them_nobody_is_asked(self):
        self.has, said = [], []
        private_mac.at_the_setup(self.dirs, types.SimpleNamespace(say=said.append), True)
        self.assertEqual(said, [RECORDED.format("Safari")])

    def test_another_setup_says_what_macos_does_not_allow(self):
        self.allow(SAFARI, CHROME)
        self.says_macos[EDGE], said = "refused", []
        private_mac.at_the_setup(self.dirs, types.SimpleNamespace(say=said.append), True)
        self.assertEqual(said, [REFUSED.format("Edge")])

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

    def test_whoever_was_asked_is_told_what_is_so_and_not_asked_again(self):
        """As in the setup for another job on the same Mac."""
        said = []
        private_mac.at_the_setup(self.dirs, types.SimpleNamespace(
            say=lambda *_: None, choose=lambda *_: 1), True)
        self.assertTrue(private_mac.at_the_setup(
            self.dirs, types.SimpleNamespace(say=said.append), True))
        self.assertEqual(said, [RECORDED.format(FOUR)])

    def test_settings_that_cannot_be_read_end_no_setup(self):
        with mock.patch.object(leave_out, "how", side_effect=ValueError("no settings")):
            self.assertFalse(private_mac.at_the_setup(self.dirs, None, True))


THE_REAL_ONE = private_mac.at_the_setup
BUNDLE = str(Path("/a/JobOS.app"))
PROGRAM = str(Path(BUNDLE, "Contents", "MacOS", "JobOS"))


class WhatTheApplicationIsTold(unittest.TestCase):
    """The module's side of the words of the application, with a stand-in for `open`."""

    def setUp(self):
        self.ran, self.prints, self.code, self.most = [], None, 0, 20
        self.enterContext(mock.patch.object(macos.subprocess, "run", self.run_))

    def run_(self, command, **how):
        self.ran.append(command)
        self.assertEqual(how["timeout"], self.most, "for a person who has to answer it is longer")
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

    def test_macos_opens_it_to_say_what_holds_for_the_browsers(self):
        """So that it asks in its own name, and not in that of the terminal."""
        for self.prints, said in (('{"com.google.chrome":"open"}', {"com.google.chrome": "open"}),
                                  ("[]", {}), ("", {}), (None, {})):
            for asks, self.most in ((False, 20), (True, 600)):
                with self.subTest(self.prints, asks=asks):
                    self.assertEqual(macos.browsers(PROGRAM, Path("front"), asks), said)
                    command = self.ran[-1]
                    self.assertEqual([*command[:5], *command[6:]], [
                        "open", "-n", "-W", "-g", "-o", BUNDLE, "--args", "browsers", "front",
                        "front", *["ask"] * asks])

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
