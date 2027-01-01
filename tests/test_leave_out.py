"""What is left out of the recording: JobOS's own list, the person's, and the one of both by which
whoever has the pictures goes.

The lists are in temporary directories. Neither the windows of this computer nor what is installed
on it are looked at."""

import importlib.resources
import itertools
import json
import os
import plistlib
import re
import runpy
import sys
import tempfile
import tomllib
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jobos import files, paths
from jobos.client import leave_out, pairing
from jobos.client.leave_out import Listed
from jobos.client.recorder import front, front_gnome, front_windows, linux, modules
from jobos.client.recorder import supervisor as S
from jobos.client.recorder.front import Window
from tests import test_recorder_change_of_files as recorder

ROOT = Path(__file__).resolve().parent.parent
SIGNAL = "org.whispersystems.signal-desktop"
OWN = json.loads((ROOT / "jobos/client/recorder/password_managers.json").read_text("utf-8"))
KEEPASSXC = {"mac": ["org.keepassxc.keepassxc"], "windows": ["keepassxc.exe"],
             "linux": ["keepassxc", "org.keepassxc.keepassxc"]}


class Case(unittest.TestCase):
    """The three directories below a temporary one, on a Mac."""

    system = "mac"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.dirs = paths.Dirs(*(self.tmp / name for name in ("config", "data", "state")))
        self.file = self.dirs.config / "leave-out.json"
        self.on(self.system)
        self.day("2026-03-14")
        # A desktop on Wayland is asked whether it is a GNOME. That of this computer is not.
        self.enterContext(mock.patch.dict(os.environ,
                                          DBUS_SESSION_BUS_ADDRESS="unix:path=/nowhere"))

    def on(self, system):
        self.enterContext(mock.patch.object(leave_out, "SYSTEM", system))

    def day(self, day):
        today = date.fromisoformat(day)
        self.enterContext(mock.patch.object(leave_out, "date", mock.Mock(today=lambda: today)))

    def writes(self, text):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(text if isinstance(text, str) else json.dumps(text), "utf-8")

    def person(self):
        return json.loads(self.file.read_text("utf-8"))

    def in_force(self):
        return json.loads((self.dirs.state / "front/list.json").read_text("utf-8"))

    def names(self, of="brought"):
        return list(dict.fromkeys(one.name for one in getattr(leave_out.current(self.dirs), of)))


class OfJobOS(Case):
    def test_each_system_has_its_own_names(self):
        for platform, system in (("darwin", "mac"), ("win32", "windows"), ("linux", "linux")):
            with mock.patch.object(sys, "platform", platform):
                self.assertEqual(runpy.run_path(leave_out.__file__)["SYSTEM"], system)

    def test_what_it_leaves_out_from_the_start_on_each_system(self):
        for system, names in (
                ("mac", "1Password, Bitwarden, Enpass, Keeper, KeePassXC, Keychain Access, "
                        "LastPass, MacPass, NordPass, Passwords, Proton Pass, RoboForm"),
                ("windows", "1Password, Bitwarden, KeePassXC, NordPass, Proton Pass"),
                ("linux", "1Password, Bitwarden, Enpass, Keeper, KeePassXC, NordPass, "
                          "Passwords and Keys, Proton Pass, Secrets")):
            with self.subTest(system):
                self.on(system)
                self.assertEqual(", ".join(self.names()), names)
                found = leave_out.current(self.dirs)
                self.assertEqual((found.added, found.taken_off), ((), ()))
                self.assertEqual([one.app for one in found.brought if one.name == "KeePassXC"],
                                 KEEPASSXC[system])

    def test_a_program_beside_the_application_that_can_show_a_password_is_on_the_list(self):
        """On a Mac the small window under an icon in the menu bar, what macOS opens to fill a
        password in and a helper of the browser can be programs with identifiers of their own."""
        self.on("mac")
        for name, app in (("Passwords", "com.apple.passwords.menubarextra"),
                          ("1Password", "com.1password.1password.autofill-extension"),
                          ("1Password", "2bua8c4s2c.com.1password.browser-helper"),
                          ("Bitwarden", "com.bitwarden.desktop.autofill-extension"),
                          ("Enpass", "in.sinew.enpass-desktop.app.autofill"),
                          ("Proton Pass", "me.proton.pass.electron.autofill"),
                          ("RoboForm", "com.sibersystems.roboformmac.rfcredentialprovider"),
                          ("RoboForm", "com.sibersystems.roboform.roboformservice")):
            with self.subTest(app):
                self.assertIn(Listed(app, name), leave_out.current(self.dirs).brought)
                [found] = leave_out.find(name, [])
                self.assertNotEqual(found.app, app, "the application stands first")
        leave_out.remove(self.dirs, "Passwords")
        self.assertFalse([app for app in self.in_force()["apps"] if "apple.passwords" in app])

    def test_each_entry_can_be_compared_with_a_window(self):
        """In small letters, and no name of an application or of the system twice."""
        self.assertEqual(len({one["name"].lower() for one in OWN}), len(OWN))
        for one in OWN:
            self.assertLessEqual(set(one), {"name", "mac", "windows", "linux", "off"})
            self.assertTrue({"mac", "windows", "linux"} & set(one), one)
        for system in ("mac", "windows", "linux"):
            apps = [app for one in OWN for app in one.get(system, ())]
            self.assertEqual(len(set(apps)), len(apps))
            for app in apps:
                self.assertEqual((app, bool(app.strip())), (app.strip().lower(), True))
                self.assertEqual(system == "windows", app.endswith(".exe"), app)

    def test_notifications_are_recorded_until_the_person_says_otherwise(self):
        self.assertNotIn("Notifications", self.names())
        [found] = leave_out.find("notifications", [])
        leave_out.add(self.dirs, found.app, found.name)
        self.assertEqual(leave_out.current(self.dirs).added,
                         (Listed("com.apple.notificationcenterui", "Notifications", "2026-03-14"),))
        self.assertIn("com.apple.notificationcenterui", self.in_force()["apps"])
        leave_out.remove(self.dirs, "Notifications")
        self.assertEqual(self.person(), {"add": [], "remove": []})

    def test_it_is_installed_with_the_package(self):
        held = importlib.resources.files("jobos.client.recorder").joinpath("password_managers.json")
        self.assertEqual(json.loads(held.read_text("utf-8")), OWN)
        with open(ROOT / "pyproject.toml", "rb") as file:
            data = tomllib.load(file)["tool"]["setuptools"]["package-data"]
        self.assertIn("password_managers.json", data["jobos.client.recorder"])


class OfThePerson(Case):
    def test_an_application_that_is_added_is_left_out_from_that_day_on(self):
        leave_out.add(self.dirs, SIGNAL, "Signal")
        self.day("2026-03-20")
        leave_out.add(self.dirs, SIGNAL.upper(), "Signal once more")
        self.assertEqual(self.person(), {
            "add": [{"app": SIGNAL, "name": "Signal", "since": "2026-03-14"}], "remove": []})
        self.assertEqual(leave_out.current(self.dirs).added,
                         (Listed(SIGNAL, "Signal", "2026-03-14"),))
        self.assertIn(SIGNAL, self.in_force()["apps"])
        for app in ("Chat.exe", "chat.EXE"):
            leave_out.add(self.dirs, app, "Chat")
        self.assertEqual([one["app"] for one in self.person()["add"]], [SIGNAL, "Chat.exe"])

    def test_one_that_is_removed_is_recorded_again(self):
        for app, name in ((SIGNAL, "Signal"), ("org.example.chat", "Chat"), ("other", "SIGNAL")):
            leave_out.add(self.dirs, app, name)
        leave_out.remove(self.dirs, "signal")
        self.assertEqual([one.name for one in leave_out.current(self.dirs).added], ["Chat"])
        self.assertTrue({SIGNAL, "other"}.isdisjoint(self.in_force()["apps"]))
        self.assertEqual(self.person()["remove"], [], "it is none of JobOS's own")

    def test_one_of_jobos_is_taken_off_and_comes_back(self):
        self.on("linux")
        leave_out.remove(self.dirs, "keepassxc")
        self.assertEqual(self.person(), {"add": [], "remove": ["KeePassXC"]})
        found = leave_out.current(self.dirs)
        self.assertEqual([one.app for one in found.taken_off], KEEPASSXC["linux"])
        self.assertNotIn("KeePassXC", [one.name for one in found.brought])
        self.assertTrue(set(KEEPASSXC["linux"]).isdisjoint(self.in_force()["apps"]))
        # The icon names the application by the window in front, whatever that one says.
        leave_out.add(self.dirs, "org.KeePassXC.KeePassXC", "Passwords.kdbx")
        self.assertEqual(self.person(), {"add": [], "remove": []})
        self.assertLessEqual(set(KEEPASSXC["linux"]), set(self.in_force()["apps"]))

    def test_another_application_under_the_name_of_one_of_jobos_is_another_one(self):
        leave_out.add(self.dirs, "org.example.passwords", "Passwords")
        self.assertEqual([one.app for one in leave_out.current(self.dirs).added],
                         ["org.example.passwords"])
        leave_out.remove(self.dirs, "Passwords")
        self.assertEqual(self.person(), {"add": [], "remove": ["Passwords"]})
        self.assertTrue({"org.example.passwords", "com.apple.passwords"}.isdisjoint(
            self.in_force()["apps"]))

    def test_each_name_that_puts_an_application_on_the_list_takes_it_off_again(self):
        """The list has one name of it, and the person can know another: what the system calls it,
        what the Start menu does, or what it is called in another language."""
        def window(app, name):
            return [Window(app, name, "", (0, 0, 9, 9), False, False)]

        calculator = "org.gnome.Calculator"
        for system, windows, installed, names in (
                ("windows", window("explorer.exe", "File Explorer"),
                 [Listed("explorer.exe", name) for name in ("Windows Explorer", "File Explorer")],
                 ("windows explorer", "Explorer", "explorer.exe", "File Explorer")),
                ("linux", window("firefox_firefox", "Firefox"), [], ("firefox", "Firefox_Firefox")),
                ("linux", [], [Listed(calculator, "Calculator"), Listed(calculator, "Rechner")],
                 ("calculator", "Rechner", calculator)),
                ("mac", window(SIGNAL, "Signal"), [Listed(SIGNAL, "Signal Desktop")],
                 ("signal", "Signal Desktop", SIGNAL))):
            self.on(system)
            with mock.patch.object(leave_out, "_installed", return_value=installed):
                for added, removed in itertools.product(names, repeat=2):
                    with self.subTest(system, added=added, removed=removed):
                        [one] = leave_out.find(added, windows)
                        leave_out.add(self.dirs, one.app, one.name)
                        self.assertEqual(leave_out.remove(self.dirs, removed, windows),
                                         [Listed(one.app, one.name, "2026-03-14")])
                        self.assertEqual(self.person(), {"add": [], "remove": []})

    def test_what_stands_on_the_list_under_a_name_goes_before_what_the_system_calls_so(self):
        """Otherwise more would be recorded than the person has asked for."""
        self.on("windows")
        for app, name in (("other.exe", "Explorer"), ("explorer.exe", "File Explorer")):
            leave_out.add(self.dirs, app, name)
        for left in (["File Explorer"], []):
            leave_out.remove(self.dirs, "explorer")
            self.assertEqual([one.name for one in leave_out.current(self.dirs).added], left)

    def test_one_of_jobos_is_taken_off_by_what_the_system_calls_it(self):
        self.on("linux")
        for app in KEEPASSXC["linux"]:
            with self.subTest(app):
                self.assertEqual({one.name for one in leave_out.remove(self.dirs, app)},
                                 {"KeePassXC"})
                self.assertEqual(self.person()["remove"], ["KeePassXC"])
                self.assertTrue(set(KEEPASSXC["linux"]).isdisjoint(self.in_force()["apps"]))
                leave_out.add(self.dirs, app, "KeePassXC")

    def test_what_is_on_no_list_cannot_be_removed(self):
        leave_out.remove(self.dirs, "KeePassXC")
        before = self.file.read_bytes()
        for name in ("Signal", "KeePassXC", "KeePass", "org.keepassxc.keepassxc", ""):
            with self.subTest(name), self.assertRaises(ValueError) as refused:
                leave_out.remove(self.dirs, name)
            self.assertEqual(str(refused.exception),
                             f"{name} is not on the list of what is left out.")
        self.assertEqual(self.file.read_bytes(), before)

    def test_what_else_the_file_holds_stays(self):
        """A later JobOS keeps more there, and a person can go back to this one."""
        self.writes({"titles": False, "pages": ["salaries"], "remove": ["MacPass"]})
        leave_out.add(self.dirs, SIGNAL, "Signal")
        self.assertEqual(self.person(), {
            "add": [{"app": SIGNAL, "name": "Signal", "since": "2026-03-14"}],
            "remove": ["MacPass"], "titles": False, "pages": ["salaries"]})

    def test_a_list_that_a_person_has_written_need_not_be_complete(self):
        """The day is missing, or is none, and an editor on Windows puts a mark in front."""
        self.writes('\ufeff{"add": [{"app": "Signal.exe", "name": "Signal"}, '
                    '{"app": "chat.exe", "name": "Chat", "since": 14}]}')
        self.assertEqual(leave_out.current(self.dirs).added,
                         (Listed("Signal.exe", "Signal", ""), Listed("chat.exe", "Chat", "")))

    @unittest.skipUnless(os.name == "posix", "Windows has no such rights")
    def test_nobody_else_on_the_computer_can_read_it(self):
        leave_out.add(self.dirs, SIGNAL, "Signal")
        for path in (self.file, leave_out.list_file(self.dirs.state)):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600, path)


class WordsOfATitle(Case):
    """What a person has left out by words in the title of its window."""

    TWO = [{"text": "Example Bank", "since": "2026-03-14"},
           {"text": "R\u00e9sum\u00e9 2026", "since": "2026-03-20"}]

    def setUp(self):
        super().setUp()
        self.there, self.installed = [], []         # the windows of a look, and what is installed
        self.enterContext(mock.patch.multiple(
            leave_out, _installed=lambda: self.installed,
            look=lambda _: self.there and (self.there, [])))

    def refused(self, words):
        """The sentence with which the words are refused. The list stays as it is."""
        before = self.file.exists() and self.file.read_bytes()
        with self.assertRaises(ValueError) as refused:
            leave_out.add_words(self.dirs, words)
        self.assertEqual(self.file.exists() and self.file.read_bytes(), before)
        return str(refused.exception)

    def paired(self, **job):
        pairing.save(self.dirs, pairing.Pairing("http://127.0.0.1:1", "0" * 32, "x" * 43, job))

    def test_they_are_kept_with_their_day_and_count_from_then_on(self):
        self.assertEqual(leave_out.add_words(self.dirs, " Example Bank "), "Example Bank")
        self.day("2026-03-20")
        for words, listed in (("example BANK", "Example Bank"),
                              ("Example\u00a0Bank", "Example Bank"),
                              ("Re\u0301sume\u0301 2026", "Re\u0301sume\u0301 2026")):
            self.assertEqual(leave_out.add_words(self.dirs, words), listed)
        found = self.person()
        self.assertEqual(found, {"add": [], "remove": [], "words": [
            self.TWO[0], {"text": "Re\u0301sume\u0301 2026", "since": "2026-03-20"}]})
        self.assertEqual(self.in_force()["titles"], ["example bank", "r\u00e9sum\u00e9 2026"])
        self.assertEqual([(one.text, one.since) for one in leave_out.current(self.dirs).words],
                         [(one["text"], one["since"]) for one in found["words"]])

    def test_an_older_jobos_finds_its_own_list_as_it_was(self):
        """It keeps what it does not know, and refuses the whole list where something that it knows
        has another form. So the words are in none of its places."""
        leave_out.add(self.dirs, SIGNAL, "Signal")
        leave_out.remove(self.dirs, "KeePassXC")
        leave_out.keep_titles(self.dirs, False)
        before = self.person()
        leave_out.add_words(self.dirs, "Example Bank")
        after = self.person()
        self.assertEqual(after.pop("words"), self.TWO[:1])
        self.assertEqual(after, before)

    def test_every_other_change_of_the_list_leaves_them_there(self):
        self.writes({"words": self.TWO})
        for change in (lambda: leave_out.add(self.dirs, SIGNAL, "Signal"),
                       lambda: leave_out.remove(self.dirs, "Signal"),
                       lambda: leave_out.keep_titles(self.dirs, False),
                       lambda: leave_out.leave_private_out(self.dirs, False),
                       lambda: leave_out.put_in_force(self.file, self.dirs.state)):
            change()
            self.assertEqual(self.person()["words"], self.TWO)
            self.assertEqual(self.in_force()["titles"], ["example bank", "r\u00e9sum\u00e9 2026"])

    def test_a_list_that_a_person_has_written_need_not_have_the_day(self):
        self.writes({"words": [{"text": "Example Bank"}, {"text": "Salaries", "since": 14}]})
        self.assertEqual([one.since for one in leave_out.current(self.dirs).words], ["", ""])

    def test_they_are_taken_off_as_they_are_compared(self):
        self.writes({"words": self.TWO})
        self.assertEqual(leave_out.remove_words(self.dirs, " example\u00a0BANK"), "Example Bank")
        self.assertEqual(self.person()["words"], self.TWO[1:])
        self.assertEqual(self.in_force()["titles"], ["r\u00e9sum\u00e9 2026"])
        before = self.file.read_bytes()
        for words in ("Example Bank", "R\u00e9sum\u00e9", ""):
            with self.subTest(words), self.assertRaises(ValueError) as refused:
                leave_out.remove_words(self.dirs, words)
            self.assertEqual(str(refused.exception),
                             f'"{words}" is not on the list of what is left out.')
        self.assertEqual(self.file.read_bytes(), before)

    def test_fewer_than_three_characters_are_refused(self):
        for words in ("", "  ", "ab", " ab ", "a\u0308b", "..", "x"):
            with self.subTest(words):
                self.assertEqual(self.refused(words),
                                 f'"{words.strip()}" is too short. Take three characters or more: '
                                 "fewer stand in the title of many windows.")
        leave_out.add_words(self.dirs, "abc")
        self.assertEqual(self.in_force()["titles"], ["abc"])

    def test_the_name_of_a_browser_is_refused_and_the_command_for_it_is_named(self):
        """Many put it behind the title of every page."""
        for words, name, browser in (
                ("Firefox", "Mozilla Firefox", "Firefox"),
                ("mozilla", "Mozilla Firefox", "Firefox"),
                ("GOOGLE Chrome", "Google Chrome", "Google Chrome"),
                ("Google", "Google Chrome", "Google Chrome"),
                ("Microsoft Edge", "Microsoft Edge", "Microsoft Edge"),
                ("Brave", "Brave", "Brave"),
                ("Safari", "Safari", "Safari"), ("Chromium", "Chromium", "Chromium"),
                ("opera", "Opera", "Opera"), ("Vivaldi", "Vivaldi", "Vivaldi")):
            for there in (True, False):
                self.there = [Window("app", browser, "", (0, 0, 9, 9), False, False)] * there
                # Where another one has the name too, or the menu alone, it would be refused.
                self.installed = [] if there else [Listed("", browser)]
                how = (f": `jobos client leave-out add {browser}`." if there else
                       ", open it and take the name that `jobos client leave-out windows` shows: "
                       "`jobos client leave-out add NAME`.")
                with self.subTest(words, there=there):
                    self.assertEqual(self.refused(words),
                                     f'"{words}" is in the name {name}, which can stand in the '
                                     "title of every window of that browser. To leave out all of "
                                     f"it{how}")
        self.installed = [Listed("one", "Firefox"), Listed("two", "Firefox")]
        self.assertIn(" To leave out all of it, open it and take the name ",
                      self.refused("Firefox"))
        for words in ("Operator manual", "Google Chrome release notes", "Bank - Firefox"):
            leave_out.add_words(self.dirs, words)

    def test_words_of_the_page_of_jobos_itself_are_refused(self):
        for words in ("JobOS", "a day of", "jobos: a", "recording"):
            with self.subTest(words):
                self.assertEqual(self.refused(words),
                                 f'"{words}" stands in the title of JobOS\'s own page, such as '
                                 '"JobOS: a day of recording", so that page would be left out too. '
                                 "Take words that are in no title of it.")
        for words in ("Acme Ltd", "None", "Settings"):      # the page of no job
            leave_out.add_words(self.dirs, words)
        self.paired(slug="globex", name="Globex Inc")
        for words, title in (("globex", "JobOS: Globex Inc, 2026-03-14"),
                             ("Inc, 2026", "JobOS: Globex Inc, 2026-03-14"),
                             ("2026-03", "JobOS: Globex Inc, 2026-03-14"),
                             *((view.upper(), f"JobOS: Globex Inc, {view}")
                               for view in leave_out.VIEWS)):
            with self.subTest(words):
                self.assertIn(f'such as "{title}", so', self.refused(words))
        for words in ("Globex Inc - payroll", "Workday", "Example Bank"):
            leave_out.add_words(self.dirs, words)

    def test_a_pairing_without_a_name_has_the_word_for_the_job_in_that_title(self):
        self.paired(slug="globex")
        self.assertIn('such as "JobOS: globex, 2026-03-14", so', self.refused("Globex"))

    def test_the_page_has_the_titles_that_are_looked_through(self):
        pages = ROOT / "jobos" / "server" / "pagefiles"
        self.assertIn(f"<title>{leave_out.PAGE}</title>", (pages / "index.html").read_text("utf-8"))
        self.assertIn('document.title = "JobOS: " + page.job().name + ", " + day;',
                      (pages / "timeline.js").read_text("utf-8"))
        page = (pages / "page.js").read_text("utf-8")
        for line in ('document.title = "JobOS: " + name;', "title(view.label);"):
            self.assertIn(line, page)
        self.assertEqual(re.findall(r'{ name: "\w+", label: "(.+?)", file: ', page),
                         list(leave_out.VIEWS))
        self.assertIn('page.title("Work " + ', (pages / "work.js").read_text("utf-8"))


class ADamagedList(Case):
    DAMAGED = {
        '{"add": [': "Expecting value: line 1 column 10",
        "": "Expecting value",
        "[]": "it holds no JSON object",
        '{"add": {"app": "signal", "name": "Signal"}}': "`add` is no list",
        '{"add": ["Signal"]}': "an entry of `add` has no `app` or no `name`",
        '{"add": [{"app": "signal"}]}': "an entry of `add` has no `app` or no `name`",
        '{"add": [{"app": " ", "name": "Signal"}]}': "an entry of `add` has no `app` or no `name`",
        '{"add": [{"app": 7, "name": "Signal"}]}': "an entry of `add` has no `app` or no `name`",
        '{"remove": "KeePassXC"}': "`remove` is no list of names",
        '{"remove": [7]}': "`remove` is no list of names",
        '{"words": "Example Bank"}': "`words` is no list",
        '{"words": ["Example Bank"]}': "an entry of `words` has no `text`",
        '{"words": [{"since": "2026-03-14"}]}': "an entry of `words` has no `text`",
        '{"words": [{"text": " "}]}': "an entry of `words` has no `text`",
        '{"words": [{"text": 7}]}': "an entry of `words` has no `text`",
        '{"titles": "off"}': "`titles` is neither true nor false",
        '{"titles": 0}': "`titles` is neither true nor false",
        '{"private": "off"}': "`private` is neither true nor false",
        '{"private": null}': "`private` is neither true nor false",
        '{"ask_browsers": 1}': "`ask_browsers` is neither true nor false",
        '{"ask_safari": "yes"}': "`ask_safari` is neither true nor false",
    }

    def test_it_is_not_taken_for_an_empty_one(self):
        for text, reason in self.DAMAGED.items():
            with self.subTest(text):
                self.writes(text)
                for ask in (lambda: leave_out.current(self.dirs),
                            lambda: leave_out.add(self.dirs, SIGNAL, "Signal"),
                            lambda: leave_out.remove(self.dirs, "KeePassXC"),
                            lambda: leave_out.add_words(self.dirs, "Example Bank"),
                            lambda: leave_out.remove_words(self.dirs, "Example Bank"),
                            lambda: leave_out.put_in_force(self.file, self.dirs.state)):
                    with self.assertRaises(leave_out.Unreadable) as refused:
                        ask()
                    said = str(refused.exception)
                    self.assertTrue(said.startswith("The list of what is left out cannot be read "
                                                    f"({self.file}: {reason}"), said)
                    self.assertTrue(said.endswith("). Correct the file or delete it; without it "
                                                  "JobOS's own list counts."), said)
                self.assertEqual(self.file.read_text("utf-8"), text)
                self.assertFalse(self.dirs.state.exists())

    def test_one_that_the_system_refuses_is_named_with_its_words(self):
        self.file.mkdir(parents=True)
        with self.assertRaises(leave_out.Unreadable) as refused:
            leave_out.current(self.dirs)
        self.assertIn(f"({self.file}: ", str(refused.exception))
        self.assertNotIn("Errno", str(refused.exception))

    def test_bytes_that_are_no_text_are_damage_too(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(b'{"add": [], "remove": ["\xff"]}')
        self.assertRaises(leave_out.Unreadable, leave_out.current, self.dirs)


class InForce(Case):
    def put(self):
        leave_out.put_in_force(self.file, self.dirs.state)

    def test_it_has_what_this_system_calls_the_applications_in_small_letters(self):
        self.on("windows")
        self.writes({"add": [{"app": "Signal.exe", "name": "Signal"},
                             {"app": "KeePassXC.exe", "name": "KeePassXC"}],
                     "remove": ["bitwarden"]})
        with mock.patch.object(leave_out, "_own", lambda: (
                {"name": "Bitwarden", "windows": ["bitwarden.exe"]},
                {"name": "KeePassXC", "windows": ["keepassxc.exe"], "linux": ["keepassxc"]})), \
                mock.patch.object(leave_out, "_browsers", lambda: (
                    {"name": "Fox", "windows": ["fox.exe", "fox-beta.exe"], "linux": ["fox"],
                     "first": [""], "ends": [" (Private)"]},
                    {"name": "Fox", "mac": ["org.example.fox"], "ends": [" - Private"]},
                    {"name": "Cat", "windows": ["cat.exe"], "ends": [" [Private]"]})):
            self.put()
            self.assertEqual(leave_out.browsers("plain"), ["Cat", "Fox"])
            self.assertEqual(leave_out.whose("plain"), "of Cat and Fox, and of no other browser")
            self.assertEqual((leave_out.browsers("apps"), leave_out.whose("apps")), ([], ""))
        fox = {"ends": [" (Private)"], "first": [""]}
        self.assertEqual(self.in_force(), {
            "apps": ["keepassxc.exe", "signal.exe"], "titles": [], "keep_titles": True,
            "private": {"fox.exe": fox, "fox-beta.exe": fox,
                        "cat.exe": {"ends": [" [Private]"], "first": []}}})

    def test_it_says_whether_the_titles_of_the_windows_are_kept(self):
        """They are until the person says otherwise, and what else is on the list stays."""
        self.put()
        self.assertIs(self.in_force()["keep_titles"], True)
        leave_out.add(self.dirs, SIGNAL, "Signal")
        for keep in (False, True):
            leave_out.keep_titles(self.dirs, keep)
            self.assertIs(self.in_force()["keep_titles"], keep)
            self.assertIs(leave_out.current(self.dirs).titles, keep)
            self.assertEqual(self.names("added"), ["Signal"])
            leave_out.add(self.dirs, "org.example.notes", "Notes")
            leave_out.remove(self.dirs, "Notes")
            self.assertIs(self.in_force()["keep_titles"], keep)

    def test_private_windows_are_left_out_until_the_person_says_otherwise(self):
        for system, app in (("mac", "org.mozilla.firefox"), ("windows", "msedge.exe"),
                            ("linux", "firefox-esr")):
            with self.subTest(system):
                self.on(system)
                self.put()
                self.assertIn(app, self.in_force()["private"])
                self.assertIs(leave_out.current(self.dirs).private, True)
                leave_out.leave_private_out(self.dirs, False)
                leave_out.add(self.dirs, SIGNAL, "Signal")
                self.assertEqual(self.in_force()["private"], {})
                self.assertIs(leave_out.current(self.dirs).private, False)
                self.assertIn(SIGNAL, self.in_force()["apps"])
                leave_out.leave_private_out(self.dirs, True)
                self.assertIn(app, self.in_force()["private"])
                self.assertEqual(self.names("added"), ["Signal"])
        self.assertEqual(leave_out.browsers("plain"), ["Edge", "Firefox"])

    def test_on_a_mac_the_browsers_that_have_to_be_asked_stand_by_themselves(self):
        """The helper application reads lists of texts there and nothing else. One that was built
        before looks neither at `asked` nor at `events`, and goes on with `private` as it is. They
        stand there once the person has said yes, to the one or to the other, and until then the
        application has nobody to ask."""
        for system, there in (("mac", True), ("windows", False), ("linux", False)):
            with self.subTest(system):
                self.on(system)
                self.put()
                found = self.in_force()
                self.assertEqual((found.get("asked"), found.get("events")),
                                 ({}, []) if there else (None, None))
        self.on("mac")
        now = leave_out.current(self.dirs)
        self.assertEqual((now.ask_browsers, now.ask_safari), (False, False))
        leave_out.ask_browsers(self.dirs)
        now, found = leave_out.current(self.dirs), self.in_force()
        self.assertEqual((now.ask_browsers, now.ask_safari, found["asked"]), (True, False, {}))
        self.assertEqual(found["events"], ["com.brave.browser", "com.google.chrome",
                                           "com.microsoft.edgemac"])
        leave_out.ask_safari(self.dirs)
        now, found = leave_out.current(self.dirs), self.in_force()
        self.assertEqual((now.ask_browsers, now.ask_safari), (True, True))
        self.assertEqual(list(found["private"]), ["org.mozilla.firefox"])
        self.assertEqual((list(found["asked"]), len(found["events"])), (["com.apple.safari"], 3))
        self.assertIn(", Private Browsing", found["asked"]["com.apple.safari"]["ends"])
        self.assertEqual(len(found["asked"]["com.apple.safari"]["starts"]), 1)
        for one in (*found["private"].values(), *found["asked"].values()):
            for texts in one.values():
                self.assertEqual({list, str}, {type(texts), *map(type, texts)})
        leave_out.leave_private_out(self.dirs, False)
        self.assertEqual((self.in_force()["private"], self.in_force()["asked"]), ({}, {}))
        leave_out.leave_private_out(self.dirs, True)
        self.assertEqual(self.in_force(), found, "the yes is kept")

    def test_one_of_an_older_jobos_learns_of_private_windows_also_beside_a_damaged_list(self):
        """The one in force stays then. That it says nothing of them is no word of the person's."""
        older = {"apps": [SIGNAL], "titles": [], "keep_titles": False}
        self.writes("{")
        for system, app in (("mac", "org.mozilla.firefox"), ("linux", "firefox")):
            self.on(system)
            for more, private in (({}, True), ({"private": {}}, False)):
                with self.subTest(system, more=more):
                    files.write_json(leave_out.list_file(self.dirs.state), {**older, **more})
                    self.assertRaises(leave_out.Unreadable, self.put)
                    found = self.in_force()
                    self.assertIs(app in found.pop("private"), private)
                    self.assertEqual(found, older)

    def test_where_that_cannot_be_written_the_damage_is_said_all_the_same(self):
        files.write_json(leave_out.list_file(self.dirs.state), {"apps": [], "titles": []})
        self.writes("{")
        with mock.patch.object(files, "write_json", side_effect=OSError(28, "No space left")):
            self.assertRaises(leave_out.Unreadable, self.put)

    def test_a_list_that_says_the_same_is_left_alone(self):
        """Whoever goes by it reads another file anew."""
        self.put()
        path = self.dirs.state / "front/list.json"
        os.utime(path, (1, 1))
        self.put()
        self.assertEqual(path.stat().st_mtime, 1)
        for text in ("", "{}"):
            path.write_text(text)
            self.put()
            self.assertIn("com.bitwarden.desktop", self.in_force()["apps"])


class TheRecorder(recorder.InTheLoop):
    """The recorder's own passes, with pretended programs."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(leave_out, "SYSTEM", "mac"))
        self.list = Path(self.cfg["state_dir"], "front/list.json")
        self.person = Path(self.cfg["leave_out_path"])
        self.person.parent.mkdir(parents=True, exist_ok=True)
        self.found = []

    def apps(self):
        return json.loads(self.list.read_text("utf-8"))["apps"] if self.list.exists() else None

    def looks(self, then=lambda: None):
        """Note after a pass whether Signal and Bitwarden are left out, and have something happen
        before the next."""
        def look():
            apps = self.apps()
            self.found.append(apps and ("signal" in apps, "com.bitwarden.desktop" in apps))
            then()

        return look

    def writes(self, *added, text=None):
        self.person.write_text(text or json.dumps(
            {"add": [{"app": one, "name": one} for one in added]}), "utf-8")

    def test_the_settings_name_the_list_of_this_account(self):
        with mock.patch.dict(os.environ, {"JOBOS_HOME": self.tmp}):
            dirs = paths.dirs()
            self.assertEqual(S.defaults()["leave_out_path"], str(leave_out.settings_file(dirs)))

    def test_the_list_is_there_before_the_first_writer_starts(self):
        before = []
        self.starts = lambda: before.append(self.apps())
        self.passes(lambda: None)
        self.assertEqual(len(before), 4)
        for apps in before:
            self.assertIn("com.bitwarden.desktop", apps)

    def test_what_a_person_changes_by_hand_counts_from_the_next_pass_on(self):
        self.writes("signal")
        self.passes(self.looks(self.writes), self.looks(self.person.unlink),
                    self.looks(self.list.unlink), self.looks())
        self.assertEqual(self.found, [(True, True), (False, True), (False, True), (False, True)])

    def test_a_damaged_list_leaves_the_one_that_is_in_force(self):
        self.writes("signal")
        self.passes(self.looks(lambda: self.writes(text="{")), self.looks(),
                    self.looks(self.writes), self.looks(lambda: self.writes(text="{")),
                    self.looks())
        self.assertEqual(self.found, [(True, True)] * 3 + [(False, True)] * 2)
        self.assertEqual(self.log_text().count("The list of what is left out cannot be read"), 2,
                         "once each time that it is damaged, and not with each pass")
        self.assertNotRegex(self.log_text(), "Z +\n", "and nothing once it is corrected")

    def test_a_damaged_list_from_the_start_leaves_none(self):
        self.writes(text="{")
        self.passes(self.looks(self.person.unlink), self.looks())
        self.assertEqual(self.found, [None, (False, True)])

    def test_a_list_that_cannot_be_written_does_not_end_the_recorder(self):
        self.list.parent.parent.mkdir(parents=True, exist_ok=True)
        self.list.parent.write_text("a file in the place of the directory")
        self.passes(self.looks(), self.looks(self.list.parent.unlink), self.looks())
        self.assertEqual(self.found, [None, None, (False, True)])
        self.assertEqual(self.log_text().count("the list of what is left out could not be "
                                               "written: "), 1)

    def test_settings_that_name_no_list_make_none(self):
        self.cfg["leave_out_path"] = None
        self.passes(self.looks())
        self.assertEqual(self.found, [None])


class Finding(Case):
    """How a name leads to an application."""

    def windows(self, *of):
        return [Window(app, name, "", (0, 0, 9, 9), False, False) for app, name in of]

    def test_jobos_own_list_comes_first_then_a_window_then_what_is_installed(self):
        windows = self.windows((SIGNAL, "Signal"), ("org.example.vault", "KeePassXC"),
                               (SIGNAL.upper(), "Signal"))
        installed = [Listed("org.example.signal", "Signal"), Listed("org.example.chat", "Chat")]
        with mock.patch.object(leave_out, "_installed", return_value=installed):
            for name, windows, found in (
                    ("keepassxc", windows, ["org.keepassxc.keepassxc"]),
                    ("SIGNAL", windows, [SIGNAL]), ("signal", [], ["org.example.signal"]),
                    ("Chat", windows, ["org.example.chat"]), ("Signl", windows, []),
                    (SIGNAL, windows, [SIGNAL])):
                with self.subTest(name):
                    self.assertEqual([one.app.lower() for one in leave_out.find(name, windows)],
                                     found)
        leave_out.remove(self.dirs, "KeePassXC")
        self.assertEqual([one.name for one in leave_out.find("keepassxc", [])], ["KeePassXC"],
                         "also one that was taken off")

    def test_one_that_jobos_knows_on_another_system_alone_is_looked_for(self):
        self.on("linux")
        with mock.patch.object(leave_out, "_installed", return_value=[]):
            self.assertEqual(leave_out.find("MacPass", []), [])
            self.assertEqual(leave_out.find("MacPass", self.windows(("macpass", "MacPass"))),
                             [Listed("macpass", "MacPass")])

    def test_what_the_system_calls_an_application_is_understood_as_well(self):
        """As its windows were named before JobOS knew what the menu calls it."""
        for system, app, name, typed in (
                ("linux", "firefox_firefox", "Firefox", ("firefox", "Firefox_Firefox")),
                ("windows", "mspaint.exe", "Paint", ("paint", "MSPaint"))):
            self.on(system)
            with mock.patch.object(leave_out, "_installed", return_value=[]):
                for word in typed:
                    self.assertEqual(leave_out.find(word, self.windows((app, name))),
                                     [Listed(app, name)], word)

    def test_a_name_that_one_alone_begins_with_is_that_ones(self):
        """A person says Firefox to what Debian calls Firefox ESR. The whole of a name goes first,
        and JobOS's own list is not looked through for a beginning: it has applications that are
        not on this computer, and whoever takes the wrong one off records it."""
        self.on("linux")
        esr, viewer = Listed("firefox-esr", "Firefox ESR"), Listed("", "Document Viewer")
        scanner = Listed("simple-scan", "Document Scanner")
        chat, beta = Listed("chat", "Chat"), Listed("chat-beta", "Chat Beta")
        for typed, windows, installed, found in (
                ("firefox", [("firefox-esr", "firefox-esr")], [esr], [esr]),
                ("Firefox", [("firefox-esr", "firefox-esr")], [],
                 [Listed("firefox-esr", "firefox-esr")]),
                ("FIREFOX", [], [esr], [esr]), ("Fire", [], [esr], []), ("ESR", [], [esr], []),
                ("Chat", [], [beta, chat], [chat]), ("Chat", [], [beta], [beta]),
                ("Chat", [], [beta, Listed("chat-dev", "Chat (dev)")], []),
                ("Chat", [("chat-dev", "Chat Dev")], [beta], []),
                # One of which nothing says what its windows are called is another one all the same.
                ("Document", [], [viewer], [viewer]), ("Document", [], [viewer, scanner], []),
                ("Document", [], [viewer, Listed("", "Document Scanner")], []),
                ("Document", [("evince", "Document Viewer")], [viewer],
                 [Listed("evince", "Document Viewer")]),
                ("Document Viewer", [], [viewer, Listed("evince", "document viewer")],
                 [Listed("evince", "document viewer")]),
                ("chromium", [], [Listed("chromium", "Chromium Web Browser"),
                                  Listed("", "Chromium")],
                 [Listed("chromium", "Chromium Web Browser")]),
                ("Proton", [], [], []), ("", [], [Listed("odd", "(odd)")], [])):
            with self.subTest(typed, windows=windows, installed=installed), \
                    mock.patch.object(leave_out, "_installed", return_value=installed):
                self.assertEqual(leave_out.find(typed, self.windows(*windows)), found)
        self.assertTrue([one for one in leave_out._own() if one["name"].startswith("Proton ")])

    def test_the_explorer_of_windows_has_three_names(self):
        """In the Start menu, by which JobOS calls its windows, in its file and in English."""
        self.on("windows")
        menu, said = "Explorador de archivos", "Explorador de Windows"
        self.enterContext(mock.patch.multiple(
            front_windows,
            in_the_menu=lambda identity: {"Microsoft.Windows.Explorer": menu}.get(identity, ""),
            description=lambda path: said if re.fullmatch(r".+\W+explorer\.exe", path) else ""))
        for windows in (self.windows(("explorer.exe", menu)), []):
            for typed, name in ((menu, menu), (said, said), ("file explorer", "File Explorer"),
                                ("Explorer", menu), ("EXPLORER.EXE", menu)):
                with self.subTest(typed, open=bool(windows)):
                    self.assertEqual(leave_out.find(typed.lower(), windows),
                                     [Listed("explorer.exe", name)])
        for gives, name in ((said, said), ("", "File Explorer")):
            with self.subTest(name), mock.patch.multiple(
                    front_windows, in_the_menu=lambda _: "", description=lambda _: gives):
                self.assertEqual(leave_out.find("explorer", []), [Listed("explorer.exe", name)])
                self.assertEqual(leave_out.find(menu, []), [], "a menu without it")

    def test_the_console_programs_of_windows_are_known_by_the_start_menu(self):
        """In English and in the language of Windows. Their windows are called what their files say,
        which nobody types, and some of them are not open."""
        self.on("windows")
        menu = {r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\cmd.exe": "Eingabeaufforderung"}
        self.enterContext(mock.patch.multiple(
            front_windows, in_the_menu=lambda identity: menu.get(identity, ""),
            description=lambda _: ""))
        there = self.windows(("cmd.exe", "Windows Command Processor"))
        for typed, windows, app, name in (
                ("command prompt", [], "cmd.exe", "Command Prompt"),
                ("command prompt", there, "cmd.exe", "Command Prompt"),
                ("Command", [], "cmd.exe", "Command Prompt"),
                ("eingabeaufforderung", there, "cmd.exe", "Eingabeaufforderung"),
                ("cmd", [], "cmd.exe", "Eingabeaufforderung"),
                ("cmd", there, "cmd.exe", "Windows Command Processor"),
                ("PowerShell", there, "powershell.exe", "Windows PowerShell"),
                ("windows powershell", [], "powershell.exe", "Windows PowerShell")):
            with self.subTest(typed, open=bool(windows)):
                self.assertEqual(leave_out.find(typed, windows), [Listed(app, name)])
        self.on("linux")
        with mock.patch.object(leave_out, "_desktop_files", return_value=[]):
            self.assertEqual(leave_out.find("Command Prompt", []), [])

    def test_the_terminal_is_one_application_also_beside_its_helper(self):
        """A helper of the Terminal has the same name, and can have a window without any size. The
        program that runs in the Terminal has such a window too."""
        self.on("windows")
        nothing = (0, 0, 0, 0)
        terminal = Window("WindowsTerminal.exe", "Terminal", "Windows PowerShell",
                          (960, 0, 960, 1032), True, True)
        helper = Window("OpenConsole.exe", "Terminal", "", nothing, True, False)
        shell = Window("powershell.exe", "Windows PowerShell", "", nothing, True, False)
        for beside, windows in (("its helper", [helper, terminal]),
                                ("what runs in it", [shell, terminal]), ("nothing", [terminal])):
            with self.subTest(beside=beside):
                self.assertEqual(leave_out.find("Terminal", windows),
                                 [Listed("WindowsTerminal.exe", "Terminal")])
        for typed, one in (("Windows PowerShell", shell), ("OpenConsole", helper)):
            with self.subTest("the only window of this name", typed=typed):
                self.assertEqual(leave_out.find(typed, [helper, shell, terminal]),
                                 [Listed(one.app, one.name)])

    def test_two_applications_with_one_name_are_both_found(self):
        self.assertEqual(
            leave_out.find("chat", self.windows(("org.one", "Chat"), ("org.two", "CHAT"))),
            [Listed("org.one", "Chat"), Listed("org.two", "CHAT")])

    def test_on_a_mac_by_what_the_applications_say_of_themselves(self):
        def app(path, **said):
            (self.tmp / path / "Contents").mkdir(parents=True)
            (self.tmp / path / "Contents/Info.plist").write_bytes(
                said.get("raw") or plistlib.dumps(said))

        app("all/Signal.app", CFBundleIdentifier=SIGNAL, CFBundleName="Signal Desktop",
            CFBundleDisplayName="Signal for all")
        app("all/Tools/Vault.app", CFBundleIdentifier="org.example.vault", CFBundleName=7)
        app("own/Damaged.app", raw=b"<plist><dict>")
        app("own/Binary.app", raw=b"bplist00 cut off")
        app("own/Nameless.app", CFBundleName="Nameless")
        (self.tmp / "own/Empty.app").mkdir()
        with mock.patch.object(leave_out, "_applications", return_value=[
                self.tmp / "all", self.tmp / "own", self.tmp / "not there"]):
            for name in ("signal", "Signal Desktop", "Signal for all"):
                self.assertEqual([one.app for one in leave_out.find(name, [])], [SIGNAL], name)
            self.assertEqual([one.app for one in leave_out.find("Vault", [])],
                             ["org.example.vault"])
            for name in ("Damaged", "Binary", "Nameless", "Empty"):
                self.assertEqual(leave_out.find(name, []), [], name)

    def test_where_the_applications_of_a_mac_are(self):
        self.assertEqual(leave_out._applications(), [
            Path("/Applications"), Path("/System/Applications"), Path.home() / "Applications"])

    def test_on_linux_by_the_desktop_files(self):
        def file(path, text):
            path = self.tmp / path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode() if isinstance(text, str) else text)

        self.on("linux")
        file("home/applications/signal.desktop",
             "[Desktop Entry]\nName=Signal\nName[de]=Signal auf Deutsch\nGenericName=Messenger\n"
             "# a remark\nStartupWMClass=Signal\n\n[Desktop Action new]\nName=New Window\n")
        file("shared/applications/kde/vault.desktop",
             "[Desktop Entry]\nName=Vault\nComment=100% safe\nStartupWMClass=org.example.Vault\n"
             "Terminal=false\nTerminal=false\n")
        file("shared/applications/calculator.desktop", "[Desktop Entry]\nName=Calculator\n")
        file("shared/applications/nameless.desktop", "[Desktop Entry]\nName=\n")
        # The menu shows neither of them, and the second says what its windows are called.
        file("shared/applications/links.desktop",
             "[Desktop Entry]\nName=Signal auf Abruf\nNoDisplay=true\n")
        file("shared/applications/hidden.desktop",
             "[Desktop Entry]\nName=Hidden\nNoDisplay=true\nStartupWMClass=hidden\n")
        file("shared/applications/damaged.desktop", "Name=Damaged\nStartupWMClass=damaged\n")
        file("shared/applications/another.desktop", "[Other]\nName=Damaged\nStartupWMClass=one\n")
        if os.name == "posix":          # what an application leaves that was uninstalled by hand
            (self.tmp / "shared/applications/a.desktop").symlink_to(self.tmp / "nowhere")
        file("shared/applications/latin.desktop",
             b"[Desktop Entry]\nName=Caf\xe9\nStartupWMClass=cafe\n")
        with mock.patch.object(leave_out, "_desktop_places", return_value=[
                self.tmp / "home", self.tmp / "not there", self.tmp / "shared"]):
            for name, found in (("Signal", ["Signal"]), ("signal auf deutsch", ["Signal"]),
                                ("vault", ["org.example.Vault"]), ("New Window", []),
                                ("Messenger", []),
                                # Nothing says what the class of its windows is.
                                ("calculator", [""]), ("Damaged", []), ("Caf\ufffd", ["cafe"]),
                                ("Signal auf", ["Signal"]), ("Signal auf Abruf", []),
                                ("Hidden", ["hidden"]), ("Calc", []), ("", [])):
                with self.subTest(name):
                    self.assertEqual([one.app for one in leave_out.find(name, [])], found)

    def test_where_the_desktop_files_are(self):
        home = Path.home()
        for env, first in (
                ({}, [home / ".local/share", "/usr/local/share", "/usr/share"]),
                ({"XDG_DATA_HOME": "/data", "XDG_DATA_DIRS": "/one:/two:"},
                 ["/data", "/one", "/two"])):
            with mock.patch.dict(os.environ, env):
                for name in {"XDG_DATA_HOME", "XDG_DATA_DIRS"} - set(env):
                    os.environ.pop(name, None)
                self.assertEqual(leave_out._desktop_places(), [
                    *map(Path, first), home / ".local/share/flatpak/exports/share",
                    Path("/var/lib/flatpak/exports/share"), Path("/var/lib/snapd/desktop")])

    def test_on_windows_nothing_leads_from_a_name_to_a_program(self):
        self.on("windows")
        there = [Listed("signal", "Signal")]
        with mock.patch.object(leave_out, "_bundles", return_value=there), \
                mock.patch.object(leave_out, "_desktop_files", return_value=there), \
                mock.patch.multiple(front_windows, in_the_menu=lambda _: "File Explorer",
                                    description=lambda _: "Windows Explorer"):
            self.assertEqual(leave_out.find("Signal", []), [])


class Asked(Case):
    """What the capture module and the desktop answer."""

    def setUp(self):
        super().setUp()
        # The desktop under the tests is not asked. It can be a GNOME with JobOS's extension.
        self.enterContext(mock.patch.multiple(front_gnome, there=lambda: False, version=lambda: 0))

    def settings(self, **settings):
        self.dirs.config.mkdir(parents=True, exist_ok=True)
        (self.dirs.config / "recorder.json").write_text(json.dumps(settings))

    def built_in(self, **functions):
        return mock.patch.object(S, "capture_module",
                                 return_value=SimpleNamespace(**functions))

    def test_how_goes_by_the_answer_of_the_module_that_the_settings_name(self):
        asked = []

        def answers(answer):
            def leaves_out(cfg):
                asked.append(cfg["capture"])
                if isinstance(answer, Exception):
                    raise answer
                return answer
            return SimpleNamespace(leaves_out=leaves_out)

        for answer, how in (("cut", "cut"), ("apps", "apps"), ("plain", "plain"), ("", ""),
                            (None, ""), (True, ""), ("Plain", ""), (OSError("no answer"), "")):
            with self.subTest(answer):
                self.settings()
                with self.built_in(Capture=answers(answer)):
                    self.assertEqual(leave_out.how(self.dirs), how)
                self.settings(capture="pattern")
                with mock.patch.object(modules, "load", return_value=answers(answer)):
                    self.assertEqual(leave_out.how(self.dirs), how)
        self.assertEqual(asked, ["auto", "pattern"] * 8)

    def test_a_recorder_without_a_module_leaves_nothing_out(self):
        with self.built_in(Capture=SimpleNamespace(leaves_out=lambda _cfg: "plain")):
            self.settings(capture="none")
            self.assertEqual(leave_out.how(self.dirs), "")
            self.settings(capture="not-installed")
            self.assertEqual(leave_out.how(self.dirs), "")

    def test_damaged_settings_are_no_answer(self):
        self.settings()
        (self.dirs.config / "recorder.json").write_text("{")
        self.assertRaises(ValueError, leave_out.how, self.dirs)
        self.assertRaises(ValueError, leave_out.sentences, self.dirs)

    def test_a_person_is_told_what_is_so_on_this_desktop(self):
        for system, kind, how, capture, said in (
                ("mac", None, "cut", "auto", front.sentences("cut", True)),
                ("mac", None, "apps", "auto", front.sentences("apps", True)),
                ("mac", None, "", "auto", [front.NOT_YET]),
                ("windows", None, "", "auto", [front.NOT_YET]),
                ("linux", "wayland", "", "auto", [front.NO_WINDOWS]),
                ("linux", "wayland", "plain", "auto", front.sentences("plain", True)),
                ("linux", "wayland", "", "none", [front.NOT_YET]),
                ("linux", "x11", "", "auto", [front.NOT_YET]),
                ("linux", "none", "", "auto", [front.NOT_YET])):
            with self.subTest(system=system, kind=kind, how=how, capture=capture):
                self.on(system)
                self.settings(capture=capture)
                with self.built_in(Capture=SimpleNamespace(leaves_out=lambda _cfg: how)), \
                        mock.patch.object(linux, "local_session",
                                          return_value=("2", kind, False)) as asked:
                    self.assertEqual(leave_out.sentences(self.dirs), said)
                self.assertLessEqual(asked.call_count, system == "linux" and not how)

    def test_on_linux_the_real_module_promises_it_on_x11_alone(self):
        self.on("linux")
        self.settings()
        for kind, how, said in (("x11", "plain", front.sentences("plain", True)),
                                ("wayland", "", [front.NO_WINDOWS]), ("none", "", [front.NOT_YET])):
            with self.subTest(kind), mock.patch.object(S, "capture_module", return_value=linux), \
                    mock.patch.object(linux, "local_session", return_value=("2", kind, False)):
                self.assertEqual(leave_out.asked(self.dirs), (how, said))

    def test_the_windows_of_a_mac_come_from_the_helper_application(self):
        one = {"app": SIGNAL, "name": "Signal", "title": "", "box": [1, 2, 3, 4], "solid": False,
               "front": True}
        asked = []
        module = {"app_program": lambda cfg: f"{cfg['fps']} JobOS",
                  "windows": lambda app: asked.append(app) or [one],
                  "recorded_boxes": lambda _cfg: [(0, 0, 3024, 1964)]}
        with self.built_in(**module):
            self.assertEqual(leave_out.look(self.dirs), (
                [Window(SIGNAL, "Signal", "", (1, 2, 3, 4), False, True)], [(0, 0, 3024, 1964)]))
        self.assertEqual(asked, ["10 JobOS"])
        with self.built_in(app_program=lambda _cfg: "JobOS"):
            self.assertIsNone(leave_out.look(self.dirs), "a module without a look")

    def test_those_of_another_system_come_from_its_module(self):
        answer = ([], [(0, 0, 1920, 1080)])
        for system, kind in (("windows", None), ("linux", "x11")):
            self.on(system)
            with mock.patch.object(linux, "local_session", return_value=("2", kind, False)):
                with self.built_in(look=lambda cfg: answer if cfg["fps"] == 10 else None):
                    self.assertEqual(leave_out.look(self.dirs), answer)
                with self.built_in():
                    self.assertIsNone(leave_out.look(self.dirs))

    def test_nobody_is_asked_for_windows_where_none_are_told(self):
        def look(_cfg):
            raise AssertionError("it was asked")

        self.on("linux")
        with self.built_in(look=look), \
                mock.patch.object(linux, "local_session", return_value=("2", "wayland", False)):
            self.assertIsNone(leave_out.look(self.dirs))
            self.settings(capture="none")
            self.assertIsNone(leave_out.look(self.dirs))


if __name__ == "__main__":
    unittest.main()
