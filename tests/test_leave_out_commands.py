"""`jobos client leave-out ...`, and what the status, the recorder's report and the setup say of
what is left out.

A test says what the capture module answers and which windows are open. Neither the windows of this
computer nor what is installed on it are looked at."""

import ast
import contextlib
import io
import json
import os
import re
import shlex
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jobos import about, cli, files, setup, uninstall
from jobos.client import cli as client_cli
from jobos.client import describe, leave_out, leave_out_cli, private_mac
from jobos.client import run as client_run
from jobos.client.leave_out import Listed
from jobos.client.recorder import front, front_gnome, front_windows, linux, needs, shared
from jobos.client.recorder import supervisor as S
from jobos.client.recorder.front import Window
from tests import care_client_support as support
from tests import test_client_describe as described
from tests import test_recorder_change_of_files as recorder

NOW = support.NOW
SIGNAL = "org.whispersystems.signal-desktop"
OWN = ({"name": "Bitwarden", "windows": ["bitwarden.exe"]},
       {"name": "KeePassXC", "windows": ["keepassxc.exe"]},
       {"name": "Proton Pass", "windows": ["protonpass.exe"]})
"""JobOS's own list in these tests, so that another name on the real one changes none of them."""

BROWSERS = ({"name": "Firefox", "windows": ["firefox.exe"], "ends": [" Private Browsing"]},
            {"name": "Edge", "windows": ["msedge.exe"], "linux": ["edge"], "ends": [" [P]"]})
"""And the browsers whose private windows are left out."""

THE_REAL_ONES = {"_own": leave_out._own, "_browsers": leave_out._browsers}
PLAIN = """\
An application on this list is in no picture and in no word that JobOS takes from your screen,
from the moment its window comes up until it has gone.
The sound goes on, so that a call does not end because you look up a password; a call in an
application on the list is recorded with the rest of the sound, so pause JobOS for it.
JobOS goes by the application's own window: what another program shows of it, such as its name
in the Dock or the task bar, a notification, a page in the browser or a text that you copied,
is recorded, and what was recorded before stays.
"""
NOTED = """\
JobOS also notes which window is in front, with its title, and from when to when nobody touches
the keys or the mouse. `jobos client leave-out titles off` has it note the application without
the title. Of an application on this list it notes only that something was left out.
"""
NOT_YET = """\
This JobOS leaves nothing out on this system yet: your password manager is recorded like
everything else. Pause the recording before you open it: `jobos client pause --for 5m`.
"""
COMMANDS = """
`jobos client leave-out add NAME` puts an application on the list, `remove NAME` takes one off.
`add --title WORDS` leaves out a website or a document by words in its title,
`remove --title WORDS` takes them off.
"""
BY_TITLE = """\
A window with words of this list in its title is left out for as long as they stand there, in
whichever application. A site whose title does not have them is recorded, and a page is
recorded until its title is there. The sound goes on, and JobOS notes only that something was
left out.
"""


class Today(date):
    @classmethod
    def today(cls):
        return cls(2026, 12, 29)


def window(app, name, box=(0, 0, 900, 600), title="a title", solid=True):
    return Window(app, name, title, box, solid, False)


class Computer(support.Computer):
    """A computer on which the capture module leaves applications out with plain pictures."""

    def setUp(self):
        super().setUp()
        for module in (leave_out, leave_out_cli):
            self.enterContext(mock.patch.object(module, "date", Today))
        self.enterContext(mock.patch.object(leave_out_cli, "time", self.clock))
        self.enterContext(mock.patch.object(client_cli, "_starts_at_login", lambda: False))
        self.enterContext(mock.patch.object(leave_out, "_installed", return_value=[]))
        self.how, self.windows, self.asked = "plain", None, 0
        self.enterContext(mock.patch.object(S, "capture_module", self.module))
        self.enterContext(mock.patch.object(leave_out, "SYSTEM", "windows"))
        # A desktop on Wayland is asked whether it is a GNOME. That of this computer is not.
        self.enterContext(mock.patch.dict(os.environ,
                                          DBUS_SESSION_BUS_ADDRESS="unix:path=/nowhere"))
        self.enterContext(mock.patch.multiple(leave_out, _own=lambda: OWN,
                                              _browsers=lambda: BROWSERS))
        self.terminals = {}
        self.enterContext(mock.patch.object(front_windows, "terminals", self.shown_in))
        self.file = leave_out.settings_file(self.dirs)

    def module(self):
        """The capture module of this computer, which can tell the windows where there are some."""
        said = SimpleNamespace(Capture=SimpleNamespace(
            leaves_out=self.leaves_out, every_screen=shared.Capture.every_screen))
        if self.windows is not None:
            said.look = self.look
        return said

    def leaves_out(self, _cfg):
        self.asked += 1
        return self.how

    def shown_in(self, app):
        """The terminals that show a program (`front_windows.terminals`)."""
        self.assertEqual(leave_out.SYSTEM, "windows")
        if isinstance(self.terminals, Exception):
            raise self.terminals
        return self.terminals.get(app, [])

    def look(self, _cfg):
        if isinstance(self.windows, Exception):
            raise self.windows
        return self.windows, [(0, 0, 1920, 1080)]

    def on(self, system, kind=None):
        self.enterContext(mock.patch.object(leave_out, "SYSTEM", system))
        self.enterContext(mock.patch.object(linux, "local_session", lambda: ("2", kind, False)))
        self.enterContext(mock.patch.multiple(front_gnome, there=lambda: False, version=lambda: 0))

    def on_a_mac(self):
        """With the real list, as the document shows it."""
        self.enterContext(mock.patch.object(leave_out, "SYSTEM", "mac"))
        self.enterContext(mock.patch.multiple(leave_out, **THE_REAL_ONES))
        # Whose words are quoted, also where the tests run on a Mac with another release.
        self.enterContext(mock.patch.object(private_mac.platform, "mac_ver",
                                            lambda: ("27.2", ("", "", ""), "arm64")))

    def seen(self, *names, how="plain", error="", ago=3):
        """What the last look at the windows has found."""
        files.write_json(self.dirs.state / "front/now.json", {
            "at": self.clock.now - ago, "front": None, "since": None, "seen": None,
            "left_out": list(names), "how": how, "error": error})

    def says(self, *words):
        """What `jobos client leave-out` prints with these words."""
        code, out, err = self.command("leave-out", *words)
        self.assertEqual((code, err), (0, ""))
        return out

    def refuses(self, *words):
        code, out, err = self.command("leave-out", *words)
        self.assertEqual((code, out), (1, ""))
        return err

    def listed(self):
        found = leave_out.current(self.dirs)
        return {part: list(dict.fromkeys(one.name for one in getattr(found, part)))
                for part in ("added", "taken_off")}


class TheList(Computer):
    def test_it_says_what_is_left_out_why_and_what_that_means(self):
        self.on_a_mac()
        leave_out.add(self.dirs, SIGNAL, "Signal")
        self.seen("KeePassXC")
        self.assertEqual(self.says(), """Left out of what this computer records:
  Signal                  you put it on the list on 29 December
  1Password, Bitwarden, Enpass, Keeper, KeePassXC, Keychain Access, LastPass, MacPass,
  NordPass, Passwords, Proton Pass, RoboForm
                          password managers, which JobOS brings
  private windows         of Firefox, and of no other browser
KeePassXC can be seen now, so no picture is recorded until its window has gone.

""" + PLAIN + NOTED + COMMANDS)

    def test_where_the_picture_is_cut_the_rest_is_recorded(self):
        self.how = "cut"
        self.seen("KeePassXC", how="cut")
        said = self.says()
        self.assertIn("\nKeePassXC is left out of the picture now, and the rest is recorded.\n\n",
                      said)
        self.assertIn(front.PROMISE["sound_mac"], " ".join(said.split()))
        self.assertNotIn("pause JobOS for it.", " ".join(said.split()))

    def test_where_nothing_is_left_out_it_says_so_first_and_keeps_the_list(self):
        self.how = ""
        leave_out.add(self.dirs, "signal.exe", "Signal")
        self.assertEqual(self.says(), NOT_YET + """
On the list for when it does:
  Signal                  you put it on the list on 29 December
  Bitwarden, KeePassXC, Proton Pass
                          password managers, which JobOS brings
  private windows         of Edge and Firefox, and of no other browser
""" + COMMANDS)
        self.on("linux", "wayland")
        said = " ".join(self.says().split())
        self.assertTrue(said.startswith(front.NO_WINDOWS + " On the list for when it does:"), said)
        self.assertNotIn(front.PROMISE["picture"], said)

    def test_with_an_older_helper_application_the_promise_is_not_made(self):
        self.how = "older"
        self.assertTrue(" ".join(self.says().split()).startswith(front.OLDER))

    def test_the_line_about_this_moment(self):
        for names, more, said in (
                (["Signal", "KeePassXC", "Bitwarden"], {},
                 "Signal, KeePassXC and Bitwarden can be seen now, so no picture is recorded until "
                 "their windows have gone."),
                (["Signal", "KeePassXC"], {"how": "cut"},
                 "Signal and KeePassXC are left out of the picture now, and the rest is recorded."),
                (["Signal"], {"how": "part"},
                 "Signal can be seen now, so the screen with it is not recorded until its window "
                 "has gone."),
                (["Signal", "KeePassXC"], {"how": "part"},
                 "Signal and KeePassXC can be seen now, so no screen with them is recorded until "
                 "their windows have gone."),
                ([], {"error": "access denied"}, front.cannot_tell("access denied")),
                ([], {}, None), (["Signal"], {"ago": 31}, None), (["Signal"], {"ago": -31}, None)):
            with self.subTest(names=names, **more):
                self.seen(*names, **more)
                found = self.says().partition("and of no other browser\n")[2]
                self.assertEqual(" ".join(found.partition("An application on")[0].split()),
                                 said or "")

    def test_the_day_of_an_entry(self):
        self.file.write_text(json.dumps({"add": [
            {"app": str(number), "name": name, "since": since} for number, (name, since) in
            enumerate({"Old": "2025-03-04", "Unknown": "", "Odd": "yesterday",
                       "A name that is shorter": "2026-01-02",
                       "A name that is too long": "2026-01-02"}.items())]}))
        self.assertIn("""
  Old                     you put it on the list on 4 March 2025
  Unknown                 you put it on the list
  Odd                     you put it on the list
  A name that is shorter  you put it on the list on 2 January
  A name that is too long
                          you put it on the list on 2 January
""", self.says())

    def test_what_was_taken_off_is_said_to_be_recorded(self):
        leave_out.remove(self.dirs, "KeePassXC")
        self.assertIn("\nKeePassXC is recorded, because you took it off the list.\n", self.says())
        leave_out.remove(self.dirs, "Bitwarden")
        self.assertIn("\nBitwarden and KeePassXC are recorded, because you took them off the "
                      "list.\n", self.says())
        leave_out.remove(self.dirs, "Proton Pass")
        self.assertNotIn("password managers", self.says())

    def test_a_program_is_given_the_same(self):
        leave_out.add(self.dirs, "signal.exe", "Signal")
        leave_out.add_words(self.dirs, "Example Bank")
        leave_out.remove(self.dirs, "Bitwarden")
        self.seen("Signal", error="access denied")
        found = json.loads(self.says("--json"))
        self.assertEqual(found, {
            "how": "plain", "sentences": front.sentences("plain", True), "seen_now": ["Signal"],
            "error": "access denied", "titles": True, "private": True,
            "browsers": ["Edge", "Firefox"],
            "words": [{"text": "Example Bank", "since": "2026-12-29"}],
            "added": [{"app": "signal.exe", "name": "Signal", "since": "2026-12-29"}],
            "brought": [{"app": app, "name": name, "since": ""} for app, name in (
                ("keepassxc.exe", "KeePassXC"), ("protonpass.exe", "Proton Pass"))],
            "taken_off": [{"app": "bitwarden.exe", "name": "Bitwarden", "since": ""}]})
        files.remove(self.dirs.state / "front/now.json")
        self.how = ""
        found = json.loads(self.says("--json"))
        self.assertEqual((found["how"], found["sentences"], found["seen_now"], found["error"]),
                         ("", [front.NOT_YET], [], ""))

    def test_a_damaged_list_and_damaged_settings_are_named(self):
        for file, said in ((self.file, "jobos: The list of what is left out cannot be read ("),
                           (self.dirs.config / "recorder.json", "jobos: cannot read ")):
            file.write_text("{")
            for words in ((), ("--json",), ("add", "Signal", "--id", "signal"),
                          ("remove", "KeePassXC"), ("windows",)):
                self.windows = []
                with self.subTest(file=file.name, words=words):
                    error = " ".join(self.refuses(*words).split())
                    self.assertTrue(error.startswith(said), error)
                    self.assertIn(str(file), error)
            self.assertEqual(file.read_text(), "{")
            file.unlink()

    def test_in_a_terminal_a_row_ends_between_words_and_never_in_a_command(self):
        self.how = ""
        for columns in (40, 60, 96, 200):
            with self.subTest(columns), mock.patch.object(
                    leave_out_cli.shutil, "get_terminal_size",
                    return_value=SimpleNamespace(columns=columns)), \
                    mock.patch.object(leave_out_cli, "sys", SimpleNamespace(
                        stdout=SimpleNamespace(isatty=lambda: True))):
                rows = [leave_out_cli._rows(front.NOT_YET), leave_out_cli._rows(front.NO_WINDOWS)]
            for row in "\n".join(rows).splitlines():
                self.assertLessEqual(len(row), min(columns - 1, 95))
            self.assertEqual("\n".join(rows).count("`jobos client pause --for 5m`"), 2)
            self.assertEqual([" ".join(row.split()) for row in rows],
                             [front.NOT_YET, front.NO_WINDOWS])

    def test_a_terminal_that_tells_no_width_ends_no_command(self):
        with mock.patch.object(leave_out_cli.shutil, "get_terminal_size",
                               return_value=SimpleNamespace(columns=0)), \
                mock.patch.object(leave_out_cli, "sys", SimpleNamespace(
                    stdout=SimpleNamespace(isatty=lambda: True))):
            self.assertEqual(leave_out_cli._rows("one two three four five"),
                             "one two three four\nfive")


class Adding(Computer):
    def test_an_application_that_has_a_window_is_left_out_from_now_on(self):
        self.windows = [window("Signal.exe", "Signal")]
        self.assertEqual(self.says("add", "signal"),
                         "Signal (Signal.exe) is left out from now on.\n"
                         "What was recorded of it before stays. `jobos client delete` deletes a "
                         "stretch of time.\n")
        self.assertEqual(self.listed()["added"], ["Signal"])
        self.assertEqual(self.says("add", "Signal"), "Signal (Signal.exe) is left out already.\n")
        self.assertEqual(self.says("add", "KeePassXC"),
                         "KeePassXC (keepassxc.exe) is left out already.\n")

    def test_with_the_explorer_of_windows_goes_the_control_panel(self):
        """It has no program of its own, and a person can think that it has."""
        self.windows = [window("explorer.exe", "File Explorer")]
        self.assertEqual(self.says("add", "File", "Explorer"),
                         "File Explorer (explorer.exe) is left out from now on.\n"
                         "The Control Panel is the same program and is left out with it.\n"
                         "What was recorded of it before stays. `jobos client delete` deletes a "
                         "stretch of time.\n")
        self.assertEqual(self.says("add", "Explorer"),
                         "File Explorer (explorer.exe) is left out already.\n")

    def test_one_of_jobos_own_that_was_taken_off_comes_back(self):
        leave_out.remove(self.dirs, "KeePassXC")
        self.assertIn("KeePassXC (keepassxc.exe) is left out from now on.",
                      self.says("add", "keepassxc"))
        self.assertEqual(self.listed(), {"added": [], "taken_off": []})

    def test_where_nothing_is_left_out_the_list_is_kept_and_nothing_is_promised(self):
        self.how, self.windows = "", [window("Signal.exe", "Signal")]
        self.assertEqual(self.says("add", "Signal"),
                         "Signal (Signal.exe) is on the list.\n" + NOT_YET)
        self.assertEqual(self.says("add", "Signal"),
                         "Signal (Signal.exe) is on the list already.\n" + NOT_YET)

    def test_a_name_that_no_application_has_shows_those_that_have_a_window(self):
        self.windows = [window(app, name) for app, name in (
            ("soffice.bin", "LibreOffice Calc"), ("firefox.exe", "Firefox"),
            ("firefox.exe", "Firefox"), ("odd.exe", ""), ("finder", "finder"))]
        self.assertEqual(
            self.refuses("add", "Signl"),
            "jobos: no application with the name Signl has a window now or is installed where "
            "JobOS looks.\nOpen it and run this again. These have a window now: finder, Firefox, "
            "LibreOffice Calc.\n")
        self.windows = []
        self.assertTrue(self.refuses("add", "Signl").endswith("\nOpen it and run this again.\n"))
        self.assertFalse(self.file.exists())

    def test_what_macos_itself_always_has_on_the_screen_is_not_among_them(self):
        self.on("mac")
        there = [window(app, name) for app, name in (
            ("com.apple.dock", "Dock"), ("Window Server", "Window Server"),
            ("com.apple.WindowManager", "WindowManager"), ("com.apple.finder", "Finder"))]
        with mock.patch.object(leave_out, "look",
                               return_value=(there, [(0, 0, 1920, 1080)])):
            self.assertIn(" These have a window now: Finder.\n", self.refuses("add", "Signl"))

    def test_where_the_windows_cannot_be_looked_at_it_says_how_else_to_name_it(self):
        for system, what in (("mac", "its bundle identifier"),
                             ("windows", "the file of its program"),
                             ("linux", "the class of its window")):
            with self.subTest(system):
                self.on(system, "x11")
                self.assertEqual(
                    self.refuses("add", "My", "Chat"),
                    "jobos: no application with the name My Chat is installed where JobOS looks.\n"
                    f"If you know what the system calls it, here {what}:\n"
                    "`jobos client leave-out add My Chat --id IDENTIFIER`.\n")
        self.on("windows")
        self.windows = OSError("the helper application is older")
        self.assertIn("JobOS cannot look at the windows: the helper application is older.",
                      " ".join(self.refuses("add", "Chat").split()))
        self.assertIn("is left out from now on", self.says("add", "Chat", "--id", "chat.exe"),
                      "and this way it needs no look")

    def test_a_console_program_that_the_terminal_shows_is_not_added_and_the_terminal_is_named(self):
        """On the list it would have no effect, and its window can be read in the recording."""
        nowhere = (0, 0, 0, 0)
        self.windows = [window("WindowsTerminal.exe", "Terminal"),
                        window("cmd.exe", "Windows Command Processor", nowhere)]
        self.terminals = {"cmd.exe": [("WindowsTerminal.exe", "Terminal")]}
        for name in (["cmd"], ["Windows", "Command", "Processor"],
                     ["Windows", "Command", "Processor", "--id", "cmd.exe"]):
            self.assertEqual(
                " ".join(self.refuses("add", *name).split()),
                "jobos: Windows Command Processor (cmd.exe) is not put on the list, because it "
                "would have no effect there. It has no window of its own: Terminal "
                "(WindowsTerminal.exe) shows it. `jobos client leave-out add Terminal` leaves out "
                "Terminal, with everything that runs in it.", name)
        self.assertFalse(self.file.exists())
        self.assertIn("Terminal (WindowsTerminal.exe) is left out from now on.",
                      self.says("add", "Terminal"))

    def with_the_menu(self):
        """What every Windows has can be found by the names of the Start menu."""
        self.enterContext(mock.patch.object(leave_out, "_installed", leave_out._consoles))
        self.enterContext(mock.patch.object(front_windows, "in_the_menu", lambda _: ""))

    def test_by_the_name_of_the_start_menu_it_is_the_same_program(self):
        """Its window has another name, which its file says."""
        self.with_the_menu()
        self.windows = [window("cmd.exe", "Windows Command Processor", (0, 0, 0, 0))]
        self.terminals = {"cmd.exe": [("WindowsTerminal.exe", "Terminal")]}
        self.assertIn("jobos: Command Prompt (cmd.exe) is not put on the list, because it would "
                      "have no effect there. It has no window of its own: Terminal "
                      "(WindowsTerminal.exe) shows it.",
                      " ".join(self.refuses("add", "Command", "Prompt").split()))

    def test_a_console_program_that_is_not_open_is_not_added_and_the_terminal_is_named(self):
        """It is on every Windows, and nothing tells in which window it opens."""
        self.with_the_menu()
        chat = window("chat.exe", "My Chat")
        for windows, terminal in (
                ([chat], "Terminal"), (None, "Terminal"), (OSError("no answer"), "Terminal"),
                ([chat, window("WindowsTerminal.exe", "Windows Terminal")], "Windows Terminal")):
            self.windows = windows
            for typed, name, app in (("Command Prompt", "Command Prompt", "cmd.exe"),
                                     ("cmd", "Command Prompt", "cmd.exe"),
                                     ("PowerShell", "Windows PowerShell", "powershell.exe")):
                with self.subTest(typed, windows=windows):
                    self.assertEqual(" ".join(self.refuses("add", *typed.split()).split()), (
                        f"jobos: {name} ({app}) is not put on the list, because Windows 11 opens "
                        "it in the Terminal, and there it would have no effect. `jobos client "
                        f"leave-out add {terminal}` leaves out the Terminal, with everything that "
                        "runs in it. If it has a window of its own on this computer, `jobos client "
                        f"leave-out add {name} --id {app}` puts it on the list."))
        self.assertFalse(self.file.exists())
        self.assertIn("Command Prompt (cmd.exe) is left out from now on.",
                      self.says("add", "Command", "Prompt", "--id", "cmd.exe"))

    def test_a_console_program_in_a_window_of_its_own_is_added_and_the_terminal_is_named(self):
        """That window is left out, and the ones that it has in the Terminal are recorded."""
        self.windows = [window("powershell.exe", "Windows PowerShell"),
                        window("WindowsTerminal.exe", "Windows Terminal")]
        terminal = ("This counts for a window of its own. What it shows in the Terminal is "
                    "recorded: `jobos client leave-out add Windows Terminal` leaves out the "
                    "Terminal, with everything that runs in it. ")
        for on_the_list in (False, True):
            self.assertEqual(" ".join(self.says("add", "PowerShell").split()), (
                "Windows PowerShell (powershell.exe) is left out from now on. "
                f"{'' if on_the_list else terminal}What was recorded of it before stays. `jobos "
                "client delete` deletes a stretch of time."))
            self.assertEqual(self.listed()["added"][-1], "Windows PowerShell")
            self.says("remove", "PowerShell")
            leave_out.add(self.dirs, "WindowsTerminal.exe", "Windows Terminal")
        self.assertNotIn("in the Terminal", self.says("add", "My", "Chat", "--id", "chat.exe"))

    def test_where_windows_does_not_say_who_shows_a_program_it_is_added(self):
        self.terminals = OSError("Access is denied.")
        self.assertIn("is left out from now on", self.says("add", "Chat", "--id", "chat.exe"))

    def test_what_the_system_calls_it_can_be_given(self):
        self.windows = [window("other.exe", "My Chat")]
        self.assertIn("My Chat (Chat.exe) is left out from now on.",
                      self.says("add", "My", "Chat", "--id", "Chat.exe"))
        [one] = leave_out.current(self.dirs).added
        self.assertEqual((one.app, one.name), ("Chat.exe", "My Chat"))

    def test_one_whose_windows_the_menu_does_not_name_is_said_to_be_installed(self):
        """As it is with most programs of a Linux desktop. What a window is called is known once
        there is one."""
        self.on("linux")
        self.enterContext(mock.patch.object(leave_out, "_installed",
                                            return_value=[Listed("", "Mousepad")]))
        self.windows = [window("Xfce4-terminal", "Xfce4-terminal")]
        self.assertEqual(
            " ".join(self.refuses("add", "mousepad").split()),
            "jobos: Mousepad is installed, but the menu does not say what its windows are called, "
            "and no window has that name now. Open it and run this again. These have a window "
            "now: Xfce4-terminal.")
        self.windows = OSError("no answer in ten seconds")
        self.assertEqual(
            " ".join(self.refuses("add", "mousepad").split()),
            "jobos: Mousepad is installed, but the menu does not say what its windows are called. "
            "JobOS cannot look at the windows: no answer in ten seconds. If you know what the "
            "system calls it, here the class of its window: `jobos client leave-out add Mousepad "
            "--id IDENTIFIER`.")
        self.assertFalse(self.file.exists())
        self.windows = [window("Mousepad", "Mousepad")]
        self.assertIn("Mousepad (Mousepad) is left out from now on.", self.says("add", "mousepad"))
        self.windows = None
        self.assertIn("Mousepad is recorded again from now on.", self.says("remove", "mousepad"))

    def test_for_what_can_be_a_website_the_words_of_a_title_are_named(self):
        """No window is called bank.com. The names that the system has for applications can have a
        dot as well, so what helps with one of them is said behind it."""
        self.on("linux")
        self.windows = [window("firefox", "Firefox")]
        site = ("A website is left out by words in its title, such as the name of your bank: "
                '`jobos client leave-out add --title "Example Bank"`.')
        for name in ("bank.com", "https://www.bank.com/login", "vault.exe"):
            with self.subTest(name):
                self.assertEqual(
                    " ".join(self.refuses("add", name).split()),
                    f"jobos: no application with the name {name} has a window now or is installed "
                    f"where JobOS looks. {site} If it is an application, open it and run this "
                    "again. These have a window now: Firefox.")
        self.windows = OSError("no answer in ten seconds")
        self.assertEqual(
            " ".join(self.refuses("add", "bank.com").split()),
            "jobos: no application with the name bank.com is installed where JobOS looks. JobOS "
            f"cannot look at the windows: no answer in ten seconds. {site} If it is an application "
            "and you know what the system calls it, here the class of its window: `jobos client "
            "leave-out add bank.com --id IDENTIFIER`.")
        self.windows = []
        for name in ("bank", "Example Inc. Vault", "bank .com"):
            with self.subTest(name):
                self.assertNotIn("website", self.refuses("add", name))
        with mock.patch.object(leave_out, "_installed", return_value=[Listed("", "draw.io")]):
            self.assertNotIn("website", self.refuses("add", "draw.io"))
        self.assertFalse(self.file.exists())
        self.says(*shlex.split(re.search("`(.+)`", site)[1])[3:])
        self.assertEqual([one["text"] for one in json.loads(self.file.read_text())["words"]],
                         ["Example Bank"])

    def test_an_empty_name_puts_nothing_on_the_list(self):
        """As a script gives one whose variable is not set. The desktop itself has no name, and an
        application without one would leave out every picture."""
        self.windows = [window("", "", title="")]
        self.assertIn("jobos: no application with the name", self.refuses("add", ""))
        self.assertFalse(self.file.exists())

    def test_of_two_with_one_name_the_person_chooses(self):
        self.windows = [window("one.exe", "Chat"), window("two.exe", "Chat")]
        self.assertEqual(" ".join(self.refuses("add", "Chat").split()),
                         "jobos: 2 applications have the name Chat: one.exe and two.exe. Say which "
                         "one you mean: `jobos client leave-out add Chat --id IDENTIFIER`.")
        self.assertFalse(self.file.exists())


class Removing(Computer):
    def test_a_password_manager_is_recorded_again_and_the_command_says_what_that_means(self):
        self.assertEqual(
            self.says("remove", "keepassxc"),
            "KeePassXC is recorded again from now on. It is a password manager: what its window "
            "shows will\nbe in the pictures and in the words. `jobos client leave-out add "
            "KeePassXC` undoes this.\n")
        self.assertEqual(self.listed()["taken_off"], ["KeePassXC"])

    def test_one_that_the_person_has_added(self):
        leave_out.add(self.dirs, "chat.exe", "My Chat")
        self.assertEqual(self.says("remove", "my", "chat"),
                         "My Chat is recorded again from now on.\n")
        self.assertEqual(self.listed()["added"], [])

    def test_the_name_that_put_it_there_takes_it_off_when_its_window_is_closed(self):
        self.enterContext(mock.patch.object(
            leave_out, "_installed", return_value=[Listed("explorer.exe", "Windows Explorer")]))
        for typed, name in (("Explorer", "File Explorer"),
                            ("windows explorer", "Windows Explorer")):
            with self.subTest(typed):
                self.windows = [window("explorer.exe", "File Explorer")]
                self.assertIn(f"{name} (explorer.exe) is left out from now on.\n",
                              self.says("add", *typed.split()))
                self.windows = OSError("nobody has to look for it")
                self.assertEqual(self.says("remove", *typed.split()),
                                 f"{name} is recorded again from now on.\n")
                self.assertEqual(self.listed()["added"], [])

    def test_the_beginning_of_a_name_that_put_it_there_takes_it_off_too(self):
        """Also where nothing but its window had the name, and where JobOS's own list has one that
        begins so as well: that one stays."""
        self.windows = [window("chat-esr", "chat-esr")]
        self.assertIn("chat-esr (chat-esr) is left out from now on.", self.says("add", "Chat"))
        self.windows = None
        self.assertEqual(self.says("remove", "Chat"), "chat-esr is recorded again from now on.\n")
        self.assertEqual(self.listed(), {"added": [], "taken_off": []})
        with mock.patch.object(leave_out, "_own", lambda: ({"name": "Chat Vault",
                                                            "windows": ["vault.exe"]},)):
            self.assertEqual(self.refuses("remove", "Chat"),
                             "jobos: Chat is not on the list of what is left out.\n")

    def test_a_name_that_only_its_window_has_is_understood_while_that_is_open(self):
        leave_out.add(self.dirs, "chat.exe", "Chat")
        for there in ([], OSError("the helper application is older"), None):
            self.windows = there
            self.assertEqual(self.refuses("remove", "Chat 2"),
                             "jobos: Chat 2 is not on the list of what is left out.\n")
        self.windows = [window("chat.exe", "Chat 2")]
        self.assertEqual(self.says("remove", "Chat 2"), "Chat is recorded again from now on.\n")
        self.assertEqual(self.listed()["added"], [])

    def test_a_password_manager_is_known_for_one_by_each_of_its_names(self):
        self.assertIn("KeePassXC is recorded again from now on. It is a password manager: ",
                      self.says("remove", "keepassxc.exe"))
        self.assertEqual(self.listed()["taken_off"], ["KeePassXC"])

    def test_where_nothing_is_left_out_nothing_is_said_to_change(self):
        self.how = ""
        self.assertEqual(self.says("remove", "KeePassXC"), "KeePassXC is off the list.\n" + NOT_YET)

    def test_what_is_not_on_the_list(self):
        self.assertEqual(self.refuses("remove", "Signl"),
                         "jobos: Signl is not on the list of what is left out.\n")


class ByTitle(Computer):
    """A website or a document, by words in the title of its window."""

    BANK = ("Every window with \"Example Bank\" in its title is left out from now on, in "
            "whichever application. A page is recorded until its title is there, and a site whose "
            "title does not have these words is recorded. `jobos client leave-out windows` shows "
            "whether an open window is caught. What was recorded before stays. `jobos client "
            "delete` deletes a stretch of time.")

    def words(self):
        return [one.text for one in leave_out.current(self.dirs).words]

    def test_they_are_put_on_the_list_and_taken_off_it(self):
        said = self.says("add", "--title", "Example", "Bank")
        self.assertEqual(" ".join(said.split()), self.BANK)
        self.assertEqual(self.words(), ["Example Bank"])
        self.assertEqual(self.says("add", "--title", "example bank"),
                         "Every window with \"Example Bank\" in its title is left out already.\n")
        self.assertEqual(self.words(), ["Example Bank"])
        self.assertEqual(self.says("remove", "--title", "EXAMPLE", "bank"),
                         "Windows with \"Example Bank\" in their title are recorded again from now "
                         "on.\n")
        self.assertEqual(self.words(), [])
        self.assertEqual(self.refuses("remove", "--title", "Example Bank"),
                         "jobos: \"Example Bank\" is not on the list of what is left out.\n")

    def test_words_that_would_leave_out_too_much_are_refused_with_a_sentence(self):
        for words, said in (("ab", "jobos: \"ab\" is too short. "),
                            ("firefox", "jobos: \"firefox\" is in the name Mozilla Firefox, "),
                            ("Acme", "jobos: \"Acme\" stands in the title of JobOS's own page, "
                                     "such as \"JobOS: Acme Ltd, 2026-12-29\", ")):
            with self.subTest(words):
                self.assertIn(said, " ".join(self.refuses("add", "--title", words).split()))
        self.assertFalse(self.file.exists())

    def test_the_command_that_is_named_for_a_whole_browser_works(self):
        """On Debian the windows of Firefox have the class `firefox-esr`, and the menu calls it
        Firefox ESR. No browser is called Chrome or Edge alone."""
        self.on("linux")
        for words, app, name, menu in (
                ("Firefox", "firefox-esr", "firefox-esr", "Firefox ESR"),
                ("mozilla", "firefox-esr", "firefox-esr", None),
                ("firefox", "firefox-esr", None, "Firefox ESR"),
                ("chrome", "Google-chrome", "Google-chrome", "Google Chrome"),
                ("Edge", "microsoft-edge", "Microsoft Edge", None),
                ("Brave", "brave-browser", None, "Brave Web Browser")):
            self.windows = [window("Mousepad", "Mousepad")] + [window(app, name)] * bool(name)
            with self.subTest(words, menu=menu), mock.patch.object(
                    leave_out, "_installed", return_value=[Listed(app, menu)] * bool(menu)):
                said = " ".join(self.refuses("add", "--title", words).split())
                [command] = re.findall("`(jobos client leave-out add [^`]+)`", said)
                self.says(*shlex.split(command)[3:])
                self.assertEqual([one.app for one in leave_out.current(self.dirs).added], [app])
                self.says("remove", *shlex.split(command)[4:])
                self.assertEqual(self.listed()["added"], [])

    def test_of_a_browser_that_is_not_there_no_command_is_named_that_would_be_refused(self):
        for there in ([window("notepad.exe", "Notepad")], None, OSError("it has ended")):
            self.windows = there
            with self.subTest(there=there):
                said = " ".join(self.refuses("add", "--title", "Firefox").split())
                self.assertTrue(said.endswith(
                    " To leave out all of it, open it and take the name that `jobos client "
                    "leave-out windows` shows: `jobos client leave-out add NAME`."), said)

    def test_what_the_system_calls_an_application_is_none_of_them(self):
        self.assertEqual(self.refuses("add", "--title", "Example Bank", "--id", "firefox.exe"),
                         "jobos: `--id` is for the name of an application. Words of a title count "
                         "in every one.\n")
        self.assertFalse(self.file.exists())

    def test_an_application_and_words_are_two_commands(self):
        for words in (("add", "Signal", "--title", "Bank"), ("add",), ("remove",),
                      ("remove", "Signal", "--title", "Bank")):
            with self.subTest(words), self.assertRaises(SystemExit) as ended, \
                    contextlib.redirect_stderr(io.StringIO()):
                self.command("leave-out", *words)
            self.assertEqual(ended.exception.code, 2)

    def test_the_help_says_first_what_is_recorded_all_the_same(self):
        with self.assertRaises(SystemExit), \
                contextlib.redirect_stdout(io.StringIO()) as said:
            cli.build_parser().parse_args(["client", "leave-out", "add", "--help"])
        self.assertIn("a site whose title does not have these words is recorded, and a page is "
                      "recorded until its title is there", " ".join(said.getvalue().split()))

    def test_where_nothing_is_left_out_it_says_that_it_has_no_effect(self):
        """On KDE, and on GNOME without JobOS's extension, nothing tells the titles."""
        self.on("linux", "wayland")
        self.how = ""
        none = f"{front.NO_WINDOWS} So these words have no effect here."
        self.assertEqual(" ".join(self.says("add", "--title", "Example Bank").split()),
                         f'"Example Bank" is on the list. {none}')
        self.assertEqual(" ".join(self.says("add", "--title", "Example Bank").split()),
                         f'"Example Bank" is on the list already. {none}')
        said = self.says()
        self.assertIn("On the list for when it does:\n  \"Example Bank\" ", said)
        self.assertNotIn(BY_TITLE, said)
        self.assertEqual(" ".join(self.says("remove", "--title", "Example Bank").split()),
                         f'"Example Bank" is off the list. {front.NO_WINDOWS}')

    def test_the_list_has_them_below_the_applications_with_what_that_means(self):
        leave_out.add(self.dirs, "signal.exe", "Signal")
        self.assertNotIn(BY_TITLE, self.says())
        leave_out.add_words(self.dirs, "Example Bank")
        leave_out.add_words(self.dirs, "Employees and their salaries")
        said = self.says()
        self.assertIn('''
  Signal                  you put it on the list on 29 December
  "Example Bank"          words in a title, which you put on the list on 29 December
  "Employees and their salaries"
                          words in a title, which you put on the list on 29 December
  Bitwarden, KeePassXC, Proton Pass
''', said)
        self.assertIn(BY_TITLE + NOTED, said)

    def test_the_windows_show_which_words_catch_which_of_them(self):
        """And no title. What is caught that nobody meant is seen here."""
        for words in ("Example Bank", "accounts", "News"):
            leave_out.add_words(self.dirs, words)
        self.windows = [
            window("firefox.exe", "Firefox", (0, 0, 9, 9), "Accounts - EXAMPLE bank - Firefox"),
            window("firefox.exe", "Firefox", (9, 0, 9, 9), "Accounts - Private Browsing"),
            window("notepad.exe", "Notepad", (0, 0, 9, 9), "news.txt"),
            window("notepad.exe", "Notepad", (18, 0, 9, 9), "Letter")]
        rows = """The windows from front to back:
  Firefox (firefox.exe, "Example Bank", "accounts"): can be seen and is left out
  Firefox (firefox.exe, private, "accounts"): can be seen and is left out
  Notepad (notepad.exe, "News"): cannot be seen
  Notepad (notepad.exe): can be seen
"""
        self.assertEqual(self.says("windows"), rows)
        self.how = ""
        self.assertEqual(self.says("windows"), rows.replace("is left out", "is on the list"))

    def test_what_is_said_while_one_can_be_seen_does_not_have_the_words(self):
        """The icon shows it on the screen, and so it gets into the recording."""
        leave_out.add_words(self.dirs, "Example Bank")
        self.seen("Firefox (by its title)")
        self.assertIn("\nFirefox (by its title) can be seen now, so no picture is recorded until "
                      "its window has gone.\n", self.says())
        [said] = leave_out_cli.in_the_status(self.dirs, described.status(), self.clock.now)
        self.assertEqual(said, "A window of Firefox (by its title) can be seen, so no picture is "
                               "recorded until it has gone. The sound goes on.")

    def test_a_judge_leaves_out_what_the_command_has_put_on_the_list(self):
        """From the command to the picture, by the file that lies between them."""
        there = [window("firefox.exe", "Firefox", (0, 0, 9, 9), "Example\u00a0Bank - Firefox")]
        judge = front.Judge(lambda: there, [(0, 0, 1920, 1080)], self.dirs.state / "front",
                            gone_seconds=0.0)
        self.addCleanup(judge.close)
        for words, allowed in ((("add", "--title", "Example Bank"), False),
                               (("remove", "--title", "Example Bank"), True)):
            self.says(*words)
            judge.read_list()
            judge.see()     # the first look without the window: from there on a picture is allowed
            self.assertIs(judge.allows(judge.clock()), allowed)
            self.assertEqual(judge.told()["left_out"],
                             [] if allowed else ["Firefox (by its title)"])


class NamedInASentence(unittest.TestCase):
    def test_each_command_is_one_that_jobos_takes(self):
        """Read in the source: what stands between the signs that mark a command, with a word in the
        place of each name that the sentence fills in. A text that nothing takes is a docstring."""
        named = set()
        for path in Path(leave_out.__file__).parent.parent.rglob("*.py"):
            nodes = list(ast.walk(ast.parse(path.read_text("utf-8"))))
            told = {id(node.value) for node in nodes if isinstance(node, ast.Expr)}
            for node in (one for one in nodes if id(one) not in told):
                parts = node.values if isinstance(node, ast.JoinedStr) else [node]
                text = "".join(str(getattr(part, "value", "")) if isinstance(part, ast.Constant)
                               else "NAME" for part in parts)
                named.update(re.findall("`(jobos client leave-out[^`]*)`", " ".join(text.split())))
        named = {one for one in named if "..." not in one}
        self.assertLessEqual({"jobos client leave-out add NAME --id IDENTIFIER",
                              "jobos client leave-out windows"}, named)
        with mock.patch.object(leave_out, "SYSTEM", "linux"):
            for command in named:
                with self.subTest(command), contextlib.redirect_stderr(io.StringIO()):
                    taken = cli.build_parser().parse_args(shlex.split(command)[1:])
                    self.assertTrue(callable(taken.run))


class TheTitles(Computer):
    def in_force(self):
        return files.read_json(leave_out.list_file(self.dirs.state))["keep_titles"]

    def test_they_are_switched_off_and_on_and_the_list_says_which_it_is(self):
        leave_out.add(self.dirs, "signal.exe", "Signal")
        self.assertIn(leave_out_cli.NOTED[True], " ".join(self.says().split()))
        self.assertEqual(self.says("titles", "off"), """\
From the next window on JobOS notes only which application is in front, and not the title of
its window. What it has noted so far stays. `jobos client leave-out titles on` undoes this.
""")
        self.assertIs(self.in_force(), False)
        said = " ".join(self.says().split())
        self.assertIn(leave_out_cli.NOTED[False], said)
        self.assertNotIn(leave_out_cli.NOTED[True], said)
        self.assertIs(json.loads(self.says("--json"))["titles"], False)
        self.assertEqual(self.listed()["added"], ["Signal"])
        self.assertEqual(self.says("titles", "on"), """\
From the next window on JobOS notes the titles of the windows that are in front again.
`jobos client leave-out titles off` undoes this.
""")
        self.assertIs(self.in_force(), True)

    def test_where_no_window_is_noted_yet_it_says_so(self):
        self.how = ""
        self.assertTrue(self.says("titles", "off").endswith(
            "So far JobOS notes no windows on this system. It goes by this when it does.\n"))
        self.assertIs(self.in_force(), False)
        self.assertNotIn("notes which", self.says())

    def test_a_list_that_cannot_be_read_is_not_written_over(self):
        path = leave_out.settings_file(self.dirs)
        path.write_text('{"add": [', "utf-8")
        self.assertIn(str(path), self.refuses("titles", "off"))
        self.assertEqual(path.read_text("utf-8"), '{"add": [')


class PrivateWindows(Computer):
    def in_force(self):
        return sorted(files.read_json(leave_out.list_file(self.dirs.state))["private"])

    def test_they_are_switched_off_and_on_and_the_list_says_which_it_is(self):
        self.assertEqual(" ".join(self.says("private", "off").split()),
                         "Private windows are recorded from now on, like every other window. "
                         "`jobos client leave-out private on` undoes this.")
        self.assertEqual(self.in_force(), [])
        said = " ".join(self.says().split())
        self.assertIn("which JobOS brings Private windows are recorded, because you said so. "
                      "`jobos client leave-out private on` undoes this. ", said)
        self.assertNotIn("no other browser", said)
        self.assertIs(json.loads(self.says("--json"))["private"], False)
        self.assertEqual(" ".join(self.says("private", "on").split()),
                         "Private windows of Edge and Firefox are left out from now on. Those of "
                         "every other browser are recorded, because JobOS cannot tell them from "
                         "ordinary ones here. `jobos client leave-out private off` undoes this.")
        self.assertEqual(self.in_force(), ["firefox.exe", "msedge.exe"])
        self.assertIn("\n  private windows         of Edge and Firefox, and of no other browser\n",
                      self.says())

    def test_on_a_mac_firefox_alone_is_named(self):
        """Whoever uses another browser there would take "browsers" for a promise."""
        self.on_a_mac()
        self.how = "cut"
        self.assertIn("\n  private windows         of Firefox, and of no other browser\n",
                      self.says())
        self.assertIn("Private windows of Firefox are left out from now on. For Safari see below. "
                      "Those of every other browser are recorded,",
                      " ".join(self.says("private", "on").split()))

    def test_an_older_helper_application_promises_none_and_says_what_to_do(self):
        self.on_a_mac()
        self.how = "apps"
        older = " ".join(front.OLDER_PRIVATE.split())
        for word in ("off", "on"):
            self.assertEqual(" ".join(self.says("private", word).split()),
                             f"Private windows are {word} the list. {older}")
        self.assertIn(older, " ".join(self.says().split()))
        self.assertNotIn("private windows  ", self.says())
        self.assertEqual(json.loads(self.says("--json"))["browsers"], [])
        there = [window("org.mozilla.firefox", "Firefox", (0, 0, 9, 9),
                        "News \u2014 Private Browsing")]
        with mock.patch.object(leave_out, "look", lambda dirs: (there, [(0, 0, 1920, 1080)])):
            self.assertIn("(org.mozilla.firefox): can be seen\n", self.says("windows"))
            self.how = "cut"
            self.assertIn("(org.mozilla.firefox, private): can be seen and is left out\n",
                          self.says("windows"))

    def test_where_nothing_is_left_out_nothing_is_promised(self):
        self.how = ""
        for word in ("on", "off"):
            self.assertEqual(self.says("private", word),
                             f"Private windows are {word} the list.\n" + NOT_YET)

    def test_a_list_that_cannot_be_read_is_not_written_over(self):
        self.file.write_text('{"add": [', "utf-8")
        self.assertIn(str(self.file), self.refuses("private", "off"))
        self.assertEqual(self.file.read_text("utf-8"), '{"add": [')

    def test_whoever_asks_can_see_whether_a_window_is_known_for_a_private_one(self):
        self.windows = [window("firefox.exe", "Firefox", (0, 0, 9, 9), "Fox Private Browsing"),
                        window("firefox.exe", "Firefox", (9, 0, 9, 9), "Private Browsing, a page")]
        self.assertEqual(self.says("windows"), """The windows from front to back:
  Firefox (firefox.exe, private): can be seen and is left out
  Firefox (firefox.exe): can be seen
""")

    def test_what_is_said_while_one_can_be_seen(self):
        self.seen("Firefox (private)")
        self.assertIn("\nFirefox (private) can be seen now, so no picture is recorded until its "
                      "window has gone.\n", self.says())
        [said] = leave_out_cli.in_the_status(self.dirs, described.status(), self.clock.now)
        self.assertEqual(said, "A window of Firefox (private) can be seen, so no picture is "
                               "recorded until it has gone. The sound goes on.")


class TheWindows(Computer):
    def test_each_with_what_jobos_makes_of_it_and_without_its_title(self):
        self.windows = [
            window("firefox.exe", "Firefox", (0, 0, 900, 600), "My bank"),
            window("KeePassXC.exe", "KeePassXC", (800, 0, 400, 600), "Passwords.kdbx"),
            window("KeePassXC.exe", "KeePassXC", (100, 100, 400, 300), "Passwords.kdbx"),
            *[window("notepad.exe", "Notepad", (0, 700, 100, 100), "notes") for _ in range(2)]]
        rows = """The windows from front to back:
  Firefox (firefox.exe): can be seen
  KeePassXC (KeePassXC.exe): can be seen and is left out
  KeePassXC (KeePassXC.exe): cannot be seen
  Notepad (notepad.exe): can be seen
  Notepad (notepad.exe): cannot be seen
"""
        self.assertEqual(self.says("windows"), rows)
        self.how = ""
        self.assertEqual(self.says("windows"), rows.replace("is left out", "is on the list"))

    def test_none(self):
        self.windows = []
        self.assertEqual(self.says("windows"), "No window is open.\n")

    def test_the_desktop_itself_and_the_task_bar_are_no_window_of_an_application(self):
        """A look has them for what they cover."""
        bar, behind = window("", "", (0, 560, 900, 40), ""), window("", "", (0, 0, 1920, 1080), "")
        self.windows = [bar, window("chat.exe", "Chat", (0, 570, 90, 20)),
                        window("firefox.exe", "Firefox"), behind]
        self.assertEqual(self.says("windows"), """The windows from front to back:
  Chat (chat.exe): cannot be seen
  Firefox (firefox.exe): can be seen
""")
        self.windows = [bar, behind]
        self.assertEqual(self.says("windows"), "No window is open.\n")

    def test_where_they_cannot_be_looked_at(self):
        self.assertEqual(self.refuses("windows"), "jobos: JobOS cannot look at the windows here.\n")
        self.how = ""
        self.assertEqual(self.refuses("windows"),
                         "jobos: JobOS cannot look at the windows here.\n" + NOT_YET)
        self.windows = OSError("the helper application gave no list of the windows")
        self.assertEqual(self.refuses("windows"),
                         "jobos: the helper application gave no list of the windows.\n")

    def test_what_the_system_says_of_a_file_is_said_as_everywhere(self):
        self.windows = PermissionError(13, "Permission denied", "/a/file")
        self.assertEqual(self.refuses("windows"),
                         "jobos: /a/file cannot be used: Permission denied\n")


class TheStatus(Computer):
    RECORDS = "The recorder is recording the screen and the sound."

    def setUp(self):
        super().setUp()
        # The programs of the computer on which the tests run are not asked for.
        self.enterContext(mock.patch.object(needs, "programs_gone", lambda *_: []))

    def status(self, gate="recording", **capture):
        files.write_json(self.root / "status.json", dict(
            described.status(gate, written=self.clock.now, **capture), jobos=about.version()))
        code, out, err = self.command("status")
        self.assertEqual((code, err), (0, ""))
        rows = out.splitlines()
        return rows[1:next(number for number, row in enumerate(rows) if " in the ring at " in row)]

    def test_each_state_has_its_sentence(self):
        for names, more, said in (
                ([], {}, []),
                (["1Password"], {}, ["A window of 1Password can be seen, so no picture is recorded "
                                     "until it has gone. The sound goes on."]),
                (["1Password", "Signal"], {}, [
                    "Windows of 1Password and Signal can be seen, so no picture is recorded until "
                    "they have gone. The sound goes on."]),
                (["1Password"], {"how": "cut"}, ["1Password is left out of the picture."]),
                (["1Password", "Signal"], {"how": "cut"},
                 ["1Password and Signal are left out of the picture."]),
                (["1Password"], {"how": "part"}, [
                    "A window of 1Password can be seen, so the screen with it is not recorded "
                    "until it has gone. The rest is recorded."]),
                (["1Password", "Signal"], {"how": "part"}, [
                    "Windows of 1Password and Signal can be seen, so no screen with them is "
                    "recorded until they have gone. The rest is recorded."])):
            with self.subTest(names=names, **more):
                self.seen(*names, **more)
                self.assertEqual(self.status(), [self.RECORDS, *said])
        self.assertEqual(self.asked, 0, "whoever looks at the windows leaves something out")

    def test_a_look_that_is_older_than_thirty_seconds_says_nothing(self):
        self.seen("1Password", ago=30)
        self.assertEqual(len(self.status()), 2)
        self.seen("1Password", ago=31)
        self.assertEqual(self.status(), [self.RECORDS])

    def test_where_nobody_can_tell_the_windows_it_gives_the_recorders_sentence(self):
        self.seen(error="access denied")
        self.assertEqual(
            self.status(front={"left_out": False, "how": "plain", "error": "It is so."}),
            [self.RECORDS, "It is so."])

    def test_where_nothing_is_left_out_it_says_so(self):
        for how, said in (("", front.NOT_YET), ("older", front.OLDER)):
            self.how = how
            self.assertEqual(self.status(), [self.RECORDS, said])
        self.on("linux", "wayland")
        self.how = ""
        self.assertEqual(self.status(), [self.RECORDS, front.NO_WINDOWS])
        (self.dirs.config / "recorder.json").write_text("{")
        self.assertEqual(leave_out_cli.in_the_status(self.dirs, described.status(), NOW), [])

    def test_while_nothing_is_recorded_nothing_is_asked(self):
        self.how = ""
        self.assertEqual(self.status("locked"), [
            "The recorder runs. The screen is locked, so nothing is recorded."])
        for status in (None, {}, [], {"capture": None}, {"capture": {}}):
            self.assertEqual(leave_out_cli.in_the_status(self.dirs, status, NOW), [])
        self.assertEqual(self.asked, 0)


class KeptElsewhere(Computer):
    """The setting `state_dir` puts what the capture module keeps into another directory. The
    recorder and whoever judges the pictures go by it, so the commands have to as well."""

    def test_the_commands_go_by_the_setting_of_the_recorder(self):
        elsewhere = self.home / "elsewhere"
        files.write_json(self.dirs.config / "recorder.json", {"state_dir": str(elsewhere)})
        self.says("remove", "KeePassXC")
        self.assertEqual(files.read_json(leave_out.list_file(elsewhere))["apps"],
                         ["bitwarden.exe", "protonpass.exe"])
        self.assertFalse((self.dirs.state / "front").exists())
        files.write_json(elsewhere / "front/now.json", {
            "at": self.clock.now, "left_out": ["Bitwarden"], "how": "plain", "error": ""})
        self.assertIn("\nBitwarden can be seen now, so no picture is recorded", self.says())
        [said] = leave_out_cli.in_the_status(self.dirs, described.status(), self.clock.now)
        self.assertTrue(said.startswith("A window of Bitwarden can be seen"), said)

    def test_settings_that_name_no_directory_leave_it_in_its_place(self):
        for text in ("{", "[]", "{}", '{"state_dir": ""}', '{"state_dir": 7}'):
            (self.dirs.config / "recorder.json").write_text(text)
            self.assertEqual(leave_out.kept_in(self.dirs), self.dirs.state, text)


class TheRecordersReport(recorder.InTheLoop):
    """What the recorder writes into its status, which the server is sent."""

    def setUp(self):
        super().setUp()
        self.front = Path(self.cfg["state_dir"], "front")
        self.person = Path(self.cfg["leave_out_path"])
        self.person.parent.mkdir(parents=True, exist_ok=True)

    def report(self, damaged=False, **now):
        """The part `front` after a pass, with what the last look at the windows has found."""
        files.write_json(self.front / "now.json", {"at": self.now - 3, **now})
        self.person.write_text("{" if damaged else "{}")
        found = []
        self.passes(lambda: found.append(self.says(self.named)))
        self.assertNotIn("1Password", json.dumps(found))
        return found[0]["capture"].get("front", "there is none")

    def test_it_says_that_something_is_left_out_and_not_what(self):
        self.assertEqual(self.report(left_out=["1Password"], how="plain", error=""),
                         {"left_out": True, "how": "plain", "error": ""})
        sent = client_run.report(self.dirs)
        self.assertNotIn("1Password", json.dumps(sent))
        self.afresh()
        self.assertEqual(self.report(left_out=[], how="cut"),
                         {"left_out": False, "how": "cut", "error": ""})
        self.afresh()
        for now in ({"at": self.now - 31, "left_out": ["1Password"], "how": "plain"}, {"at": "now"},
                    {"at": None}):
            self.assertEqual(self.report(**now), "there is none")
            self.afresh()

    def test_a_module_whose_report_is_none_ends_no_recorder(self):
        """That of a package can answer anything."""
        self.enterContext(mock.patch.object(self.made.capture, "report", lambda _segments: None))
        self.assertEqual(self.report(left_out=[], how="cut")["how"], "cut")

    def test_a_last_look_that_cannot_be_read_is_none(self):
        now = self.front / "now.json"
        self.front.mkdir(parents=True)
        for text in ("[]", "{", ""):
            now.write_text(text)
            self.assertEqual(leave_out.seen_now(self.front.parent, self.now), {})
        now.unlink()
        now.mkdir()
        self.assertEqual(leave_out.seen_now(self.front.parent, self.now), {})

    def test_why_nobody_can_tell_the_windows_is_a_sentence(self):
        self.assertEqual(self.report(left_out=[], how="plain", error="access denied"), {
            "left_out": False, "how": "plain", "error": front.cannot_tell("access denied")})

    def test_a_damaged_list_is_named_where_none_is_in_force(self):
        error = "the list cannot be read"
        found = self.report(damaged=True, left_out=[], how="plain", error=error)["error"]
        self.assertTrue(found.startswith(
            f"The list of what is left out cannot be read ({self.person}: "), found)
        self.assertTrue(found.endswith("), so no picture is recorded. Correct the file or delete "
                                       "it; without it JobOS's own list counts."), found)
        # The person has corrected it, and the next pass has put it in force.
        found, self.made.stop_flag = [], False
        self.passes(lambda: found.append(self.made.left_out()),
                    lambda: self.person.write_text("{}"),
                    lambda: found.append(self.made.left_out()))
        self.assertEqual([one["error"] == front.cannot_tell(error) for one in found], [False, True])
        # One that is in force goes on, so what nobody can tell has another reason then.
        self.afresh()
        files.write_json(self.front / "list.json", {})
        self.assertEqual(self.report(damaged=True, left_out=[], how="plain", error=error)["error"],
                         front.cannot_tell(error))


class TheSetup(Computer):
    """What the setup says of the windows before the first recording. Several screens are in
    `tests/test_screens_command.py`: this computer does not tell its own."""

    WITH_TITLES = ("JobOS also notes which window is in front, with its title, and from when to "
                   "when nobody touches the keys or the mouse. `jobos client leave-out titles off` "
                   "has it note the application without the title.")
    WITHOUT = ("JobOS also notes which application is in front, and from when to when nobody "
               "touches the keys or the mouse. It does not note the title of the window, because "
               "you switched the titles off. `jobos client leave-out titles on` has it note the "
               "titles again.")
    MANAGERS = ("Password managers are left out of the pictures from the start, and you can add "
                "other applications: `jobos client leave-out`. A website or a document is left out "
                "by words in its title: `jobos client leave-out add --title WORDS`.")

    def explained(self):
        """What it says right behind its first sentence, and what behind how it is stopped."""
        said = []
        made = setup.Setup(SimpleNamespace(say=lambda text="": said.append(text),
                                           interactive=lambda: False), None)
        made.dirs = self.dirs
        made.explain()
        self.assertTrue(said[0].startswith("JobOS records the screen of this computer"), said[0])
        self.assertEqual(said[-1], "")
        [kept] = [at for at, one in enumerate(said) if one.startswith("The recordings are kept")]
        self.assertTrue(said[kept + 1].startswith("To stop it later: "), said[kept + 1])
        return said[1:kept], said[kept + 2:-1]

    def test_it_promises_what_the_module_does_and_nothing_else(self):
        self.assertEqual(self.explained()[1], [self.MANAGERS])
        for how, said in (("", front.NOT_YET), ("older", front.OLDER)):
            self.how = how
            self.assertEqual(self.explained()[1], [said])
        self.on("linux", "wayland")
        self.how = ""
        self.assertEqual(self.explained()[1], [front.NO_WINDOWS])
        (self.dirs.config / "recorder.json").write_text("{")
        self.assertEqual(self.explained()[1], [])

    def test_the_window_in_front_is_told_right_behind_the_first_sentence(self):
        for how in front.PROMISED:
            self.how = how
            self.assertEqual(self.explained()[0], [self.WITH_TITLES], how)

    def test_it_is_told_as_the_settings_stand(self):
        leave_out.keep_titles(self.dirs, False)
        self.assertEqual(self.explained()[0], [self.WITHOUT])
        leave_out.keep_titles(self.dirs, True)
        self.assertEqual(self.explained()[0], [self.WITH_TITLES])

    def test_a_computer_that_will_have_no_such_log_is_told_of_none(self):
        """Where the module leaves nothing out nobody looks at the windows, so none is noted."""
        for how in ("", "older"):
            self.how = how
            self.assertEqual(self.explained()[0], [], how)
        self.how = ""
        for kind in ("wayland", "x11"):
            self.on("linux", kind)
            self.assertEqual(self.explained()[0], [], kind)

    def test_of_what_cannot_be_read_nothing_is_told_and_the_rest_is(self):
        self.file.write_text("[", "utf-8")              # the person's list
        self.assertEqual(self.explained(), ([], [self.MANAGERS]))
        self.file.unlink()
        (self.dirs.config / "recorder.json").write_text("{")
        self.assertEqual(self.explained(), ([], []))

    def test_the_list_and_the_setup_have_one_sentence_for_it(self):
        for titles in (True, False):
            leave_out.keep_titles(self.dirs, titles)
            [said], _ = self.explained()
            self.assertIn(f"{said} Of an application on this list it notes only that something "
                          "was left out.", " ".join(self.says().split()))

    def test_with_the_extension_that_the_setup_offers_the_log_comes_and_that_is_told(self):
        """On a GNOME without it there is no such log. The setup installs it before the first
        recording, so the person hears of the log before they say yes to that."""
        self.on("linux", "wayland")
        self.how = ""
        self.enterContext(mock.patch.object(leave_out, "lacks_extension", lambda dirs: True))
        for titles, sentence in ((True, self.WITH_TITLES), (False, self.WITHOUT)):
            leave_out.keep_titles(self.dirs, titles)
            noted, [said] = self.explained()
            self.assertEqual(noted, [])
            self.assertTrue(said.startswith("Password managers are recorded here like everything "
                                            "else, because GNOME tells no program which windows "
                                            "are open. "), said)
            self.assertTrue(said.endswith("It comes up before the first recording. With it "
                                          f"{sentence}"), said)
        self.file.write_text("[", "utf-8")
        _, [said] = self.explained()
        self.assertTrue(said.endswith("It comes up before the first recording."), said)


class TheUninstall(Computer):
    def test_where_the_settings_keep_the_state_elsewhere_both_files_are_named(self):
        """They stay there as the recorder's other files do. Files of the person beside them are
        not JobOS's."""
        front_dir = self.home / "elsewhere" / "front"
        front_dir.mkdir(parents=True)
        for name in ("list.json", "now.json", "now.json.ab_9xy01.tmp", "notes.txt"):
            (front_dir / name).write_text("{}")
        (front_dir.parent / "now.json").write_text("{}")
        [said] = uninstall._moved_files({"state_dir": str(front_dir.parent)}, self.dirs)
        self.assertTrue(said.endswith(
            f"can have the name: {front_dir / 'list.json'}, {front_dir / 'now.json'} and "
            f"{front_dir / 'now.json.ab_9xy01.tmp'}."), said)


if __name__ == "__main__":
    unittest.main()
