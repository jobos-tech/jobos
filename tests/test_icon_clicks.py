"""What a click in the icon's menu does, and what is said once its program has ended."""

import contextlib
import io
import os
import runpy
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
import urllib.parse
import warnings
import zoneinfo
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.client import icon_menu, leave_out, pairing
from jobos.client.recorder import linux, macos
from jobos.server import page, running
from jobos.server.run import store_path
from jobos.server.store import Store, StoreError
from tests import care_client_support as support
from tests import icon_case as case
from tests.icon_case import FIREFOX, NOW, SIGNAL
from tests.test_icon_watch import Clock

T0 = support.T0

DENIED = PermissionError(13, "Permission denied", "/home/you/a-file")
REFUSED = "/home/you/a-file cannot be used: Permission denied."


class Program:
    """A program that a click has started. It ends when the test says so."""

    def __init__(self, started, command, token):
        self.command, self.result, self.was_told_to_end = command, None, False
        self.token = token
        started.append(self)

    def ends(self, status=0, out="", err=""):
        self.result = status, out, err

    def ended(self):
        return self.result

    def end(self):
        self.was_told_to_end = True


class Case(case.Computer):
    def setUp(self):
        super().setUp()
        self.said, self.started = [], []
        self.menu = icon_menu.Menu(self.dirs, lambda *word: self.said.append(word),
                                   clock=lambda: self.now, system=self.system)
        self.enterContext(mock.patch.object(
            icon_menu, "_Program",
            lambda command, token=None: Program(self.started, command, token)))

    def keys(self, menu=None):
        """The key of every item of the menu and of the menus below it, by its text."""
        found = {}
        for item in self.menu.shown().menu if menu is None else menu:
            found |= {item.text: item.key} if item.key else {}
            found |= self.keys(item.items)
        return found

    def click(self, text):
        """Choose the item with this text, as the menu has it at this moment."""
        self.menu.choose(self.keys()[text])


class AtOnce(Case):
    """What a click does without a program of its own."""

    def test_a_pause_lasts_for_as_long_as_its_item_says(self):
        for text, seconds in (("For 5 minutes", 300), ("For 15 minutes", 900),
                              ("For 30 minutes", 1800), ("For an hour", 3600)):
            with self.subTest(text):
                self.click(text)
                self.assertEqual(self.flag.read_text("utf-8"),
                                 f"until {int(NOW) + seconds} since {int(NOW)}")
                self.assertEqual(self.menu.shown().state, "paused")
        self.click("Until I resume")
        self.assertEqual(self.flag.read_text("utf-8"), "")
        self.assertEqual((self.said, self.started), ([], []))

    def test_resume_now_ends_the_pause(self):
        pairing.pause(self.flag, NOW + 300)
        self.click("Resume now")
        self.assertFalse(self.flag.exists())
        self.assertTrue(pairing.resumed_note(self.flag).exists(), "as the command notes it")
        self.assertEqual(self.menu.shown().state, "recording")

    def test_the_application_in_front_is_left_out_and_recorded_again(self):
        self.click("Leave out Firefox from now on")
        self.assertEqual(self.added(), [(FIREFOX, "Firefox")])
        self.click("Record Firefox again")
        self.assertEqual(self.added(), [])
        self.assertIn("Leave out Firefox from now on", self.keys())

    def test_the_application_is_the_one_that_the_menu_named(self):
        """A menu can be open for a while, and another window has come to the front meanwhile."""
        key = self.keys()["Leave out Firefox from now on"]
        self.front_is("org.example.notes", "Notes")
        self.menu.shown()
        self.menu.choose(key)
        self.assertEqual(self.added(), [(FIREFOX, "Firefox")])

    def test_what_cannot_be_done_is_said(self):
        leave_out.add(self.dirs, SIGNAL, "Signal")
        self.menu.shown()
        damaged = ValueError("the list is damaged")
        for key, module, function, error, title, text in (
                ("pause 300", pairing, "pause", DENIED, "JobOS is not paused", REFUSED),
                ("resume", files, "remove", DENIED, "JobOS is still paused", REFUSED),
                (f"leave-out {FIREFOX}", leave_out, "add", damaged,
                 "JobOS still records Firefox", "The list is damaged."),
                (f"record {SIGNAL}", leave_out, "remove", DENIED,
                 "JobOS still leaves out Signal", REFUSED)):
            with self.subTest(key), mock.patch.object(module, function, side_effect=error):
                self.said.clear()
                self.menu.choose(key)
                self.assertEqual(self.said, [(title, text)])

    def test_a_key_that_no_item_has_does_nothing(self):
        for key in ("open", "", "nothing", "delete-all", "pauses"):
            with self.subTest(key):
                self.menu.choose(key)
        self.assertFalse(self.flag.exists())
        self.assertEqual((self.said, self.started), ([], []))


class TheList(Case):
    """It has an entry for each identifier of an application, and a name is taken off as a whole."""

    def test_an_application_with_two_identifiers_has_one_item_that_takes_off_both(self):
        for app, name in ((SIGNAL, "Signal"), ("org.example.notes", "Notes"), ("signal", "signal")):
            leave_out.add(self.dirs, app, name)
        [listed] = [item for item in self.menu.shown().menu if item.text == "What is left out"]
        self.assertEqual([item.text for item in listed.items if item.key],
                         ["Record signal again", "Record Notes again"])
        self.click("Record Notes again")
        self.assertEqual([app for app, _name in self.added()], [SIGNAL, "signal"])
        self.click("Record signal again")
        self.assertEqual(self.added(), [])

    def test_one_that_a_command_has_taken_off_meanwhile_is_no_trouble(self):
        leave_out.add(self.dirs, SIGNAL, "Signal")
        key = self.keys()["Record Signal again"]
        leave_out.remove(self.dirs, "Signal")
        self.menu.choose(key)
        self.assertEqual((self.said, self.added()), ([], []))
        self.assertEqual({one.name for one in leave_out.current(self.dirs).brought},
                         set(case.BROUGHT))


class ThePasswordManagers(Case):
    """JobOS's own list takes a name off, whichever identifier the click was about."""

    def test_no_click_records_one_that_has_another_identifier_by_now(self):
        self.front_is("com.1password.another", "1Password")
        self.click("Leave out 1Password from now on")
        self.assertEqual(self.added(), [("com.1password.another", "1Password")])
        self.assertFalse([text for text in self.keys() if text.startswith("Record ")])
        self.assertNotIn("Leave out 1Password from now on", self.keys())


class OfItsOwn(Case):
    """The clicks whose work takes longer than a moment."""

    COMMANDS = {
        "Delete the last 5 minutes": ["jobos", "client", "delete", "--last", "5m", "--yes"],
        "Delete the last 15 minutes": ["jobos", "client", "delete", "--last", "15m", "--yes"],
        "Delete the last hour": ["jobos", "client", "delete", "--last", "1h", "--yes"],
        "Open the page of today": ["jobos.client.icon_menu"],
        "Allow it now": ["jobos", "client", "allow"],
        "Start recording": ["jobos", "client", "autostart", "on"],
        "Allow the microphone in System Settings": ["jobos.client.icon_menu", "microphone"],
    }

    def offers(self, text):
        """Bring the computer into the state in which the menu has this item."""
        self.recorder_says(capture={
            "gate": "consent_needed" if text == "Allow it now" else "recording", "error": "",
            "allowed": {"microphone": "denied" if "microphone" in text else "granted"}})
        self.held = text != "Start recording"

    def test_each_has_its_command_and_nothing_waits_for_it(self):
        for text, command in self.COMMANDS.items():
            with self.subTest(text):
                self.offers(text)
                self.click(text)
                self.assertEqual(self.started[-1].command, command)
        self.menu.shown()
        self.assertEqual(self.said, [])

    def test_what_opens_the_browser_alone_gets_what_the_desktop_gave_with_the_click(self):
        """The others open no window, and what they start can run for days."""
        for text in self.COMMANDS:
            with self.subTest(text):
                self.offers(text)
                self.menu.choose(self.keys()[text], "a-token")
                self.assertEqual(self.started[-1].token,
                                 "a-token" if text == "Open the page of today" else None)
        self.menu.choose("tasks", "another")
        self.assertEqual(self.started[-1].token, "another")

    def test_what_went_well_is_seen_and_not_said(self):
        for text in ("Open the page of today", "Allow it now", "Start recording"):
            self.offers(text)
            self.click(text)
            self.started[-1].ends(0, out="It was done.\n")
            self.menu.shown()
        self.assertEqual((self.said, len(self.started)), ([], 3))

    def test_what_failed_is_said_once_with_the_sentences_of_the_command(self):
        for text, title in (("Open the page of today", "JobOS could not open the page"),
                            ("Allow it now", "JobOS is not recording"),
                            ("Start recording", "JobOS is not recording")):
            with self.subTest(text):
                self.said.clear()
                self.offers(text)
                self.click(text)
                self.started[-1].ends(1, out="The entry is installed.\n",
                                      err="jobos: cannot find ffmpeg: install it\r\n"
                                          "The recorder starts once that is corrected.\n")
                self.menu.shown()
                self.menu.shown()
                self.assertEqual(self.said, [(title, "Cannot find ffmpeg: install it. The "
                                                     "recorder starts once that is corrected.")])

    def test_only_a_plain_word_gets_a_capital_and_no_line_a_second_stop(self):
        """A command prints its error behind its own name, so it begins small there."""
        for line, said in (
                ("the server does not answer", "The server does not answer."),
                ("no browser could be started. `jobos server page` prints an address",
                 "No browser could be started. `jobos server page` prints an address."),
                ("macOS did not open it.", "macOS did not open it."),
                ("`jobos server run` starts one", "`jobos server run` starts one."),
                ("http://127.0.0.1:8760 does not answer", "http://127.0.0.1:8760 does not answer."),
                ("there it says:\n\n  disk full", "There it says: Disk full.")):
            with self.subTest(line):
                self.said.clear()
                self.click("Open the page of today")
                self.started[-1].ends(1, err=f"jobos: {line}\n")
                self.menu.shown()
                self.assertEqual(self.said, [("JobOS could not open the page", said)])

    def test_a_program_that_was_ended_without_a_word_is_said_all_the_same(self):
        self.click("Delete the last 5 minutes")
        self.started[-1].ends(-9, out="This deletes what this computer recorded.\n")
        self.menu.shown()
        self.assertEqual(self.said, [("JobOS has not deleted everything",
                                      "It ended with the status -9 and did not say why.")])

    def test_a_program_that_the_system_does_not_start_is_said_at_once(self):
        with mock.patch.object(icon_menu, "_Program", side_effect=DENIED):
            self.click("Open the page of today")
        self.assertEqual(self.said, [("JobOS could not open the page", REFUSED)])
        self.click("Open the page of today")
        self.assertEqual(len(self.started), 1, "and the next click tries it again")

    def test_a_second_click_starts_nothing_while_the_first_is_at_work(self):
        for text in ("Delete the last 5 minutes", "Open the page of today", "Start recording"):
            with self.subTest(text):
                self.started.clear()
                self.offers(text)
                self.click(text)
                self.click(text)
                self.assertEqual(len(self.started), 1)
                self.started[0].ends()
                self.click(text)
                self.assertEqual(len(self.started), 2)

    def test_a_deletion_of_more_does_not_wait_for_one_that_is_at_work(self):
        self.click("Delete the last 5 minutes")
        self.click("Delete the last hour")
        self.assertEqual([one.command[4] for one in self.started], ["5m", "1h"])

    def test_the_question_about_the_screen_comes_again_with_every_click(self):
        """The program of the first click waits for minutes, also after the person has closed the
        question. What it says of its end is not said: another one asks."""
        self.offers("Allow it now")
        self.click("Allow it now")
        self.click("Allow it now")
        first, second = self.started
        self.assertEqual((first.was_told_to_end, second.was_told_to_end), (True, False))
        first.ends(-15)
        self.menu.shown()
        self.assertEqual(self.said, [])
        second.ends(1, err="jobos: macOS does not let JobOS record the screen.\n")
        self.menu.shown()
        self.assertEqual(self.said, [("JobOS is not recording",
                                      "macOS does not let JobOS record the screen.")])


class ADeletion(support.Computer):
    """What is said of a deletion, from what the command itself prints."""

    def setUp(self):
        super().setUp()
        self.recording("v", T0 + 600)
        self.server.kept[self.recording("v", T0 + 300)] = T0 + 300, T0 + 600

    def word(self, *more, status=0):
        found, out, err = self.delete("--last", "15m", "--yes", *more)
        self.assertEqual(found, status, err)
        return icon_menu._word("delete 15m", found, out, err)

    def minute(self, seconds):
        return self.at(seconds)[:-3]

    def test_a_click_on_a_deletion_says_what_the_command_said(self):
        self.assertEqual(self.word(), (
            "JobOS", f"Deleted: everything from {self.minute(support.NOW - 900)} to "
                     f"{self.minute(support.NOW)}, here and on the server."))

    def said(self, *lines):
        """What the icon says of a deletion that is complete, by the lines of the command."""
        out = "\n".join(["This deletes what this computer recorded from 14:06:00 to now.", *lines,
                         "Recording goes on.", "The logs of this computer are kept.", ""])
        title, text = icon_menu._word("delete 15m", 0, out, "")
        self.assertEqual(title, "JobOS")
        return text

    def test_a_time_of_the_day_before_keeps_its_date(self):
        self.assertEqual(self.said(
            "Deleted: everything from 2026-03-13 23:58:10 to 00:03:10, here and on the server. "
            "Recordings go whole, so a part of what was recorded from 2026-03-13 23:55:00 on went "
            "too.",
            "Deleted here: 2 recordings from 2026-03-13 23:55:00 to 00:03:09.",
            "The server has nothing of that time."),
            "Deleted: everything from 2026-03-13 23:58 to 00:03, here and on the server. "
            "Recordings go whole, so a part of what was recorded from 2026-03-13 23:55 on went "
            "too.")

    ALL = "Deleted: everything from 14:06:09 to 14:21:09, here and on the server."

    def test_what_a_meeting_loses_stands_behind_it(self):
        self.assertEqual(self.said(
            self.ALL, "Deleted here: 2 recordings from 14:06:10 to 14:21:09.",
            "Deleted on the server: 1 recording from 14:06:10 to 14:10:00; 1 meeting loses its "
            "transcript; 1 record of a meeting is deleted."),
            "Deleted: everything from 14:06 to 14:21, here and on the server; 1 meeting loses its "
            "transcript; 1 record of a meeting is deleted.")

    def test_the_words_and_the_log_of_a_recording_are_a_part_of_what_was_recorded(self):
        """The command counts them. The icon has room for a few words, and nobody was asked."""
        self.assertEqual(self.said(
            self.ALL,
            "Deleted here: 2 recordings and the log of the windows, from 14:06:10 to 14:21:09.",
            "Deleted on the server: 1 recording, the words read from it and the log of the "
            "windows, from 14:06:10 to 14:10:00; 1 promise leaves the list of tasks."),
            "Deleted: everything from 14:06 to 14:21, here and on the server; 1 promise leaves the "
            "list of tasks.")
        self.assertEqual(self.said("Deleted here: the log of the windows of that time.",
                                   "The server has nothing of that time."),
                         "Deleted here: the log of the windows of that time. The server has "
                         "nothing of that time.")

    def test_a_computer_without_a_server_has_deleted_it_here(self):
        pairing.clear(self.dirs)
        title, text = self.word()
        self.assertEqual(title, "JobOS")
        self.assertRegex(text, r"\ADeleted: everything from .+ to .+, here\.\Z")

    def test_where_there_was_nothing_the_command_says_so(self):
        for one in self.in_the_ring():
            (self.root / one).unlink()
        self.server.kept.clear()
        self.assertEqual(self.word(), ("JobOS", "Nothing of that time was on this computer. The "
                                                "server has nothing of that time."))
        pairing.clear(self.dirs)
        title, text = self.word(status=1)
        self.assertEqual(title, "JobOS has not deleted everything")
        self.assertIn("There is no recording at all in ", text)
        self.recording("v", T0 - 7200)
        self.assertEqual(self.word(), (
            "JobOS", "This computer has no recording of that time, and it is not paired with a "
                     "server that could have one. Nothing is to be deleted."))

    def test_a_server_that_is_away_is_said_with_what_is_gone_here(self):
        self.server.away = True
        title, text = self.word(status=1)
        self.assertEqual(title, "JobOS has not deleted everything")
        self.assertRegex(text, r"\ADeleted here: 2 recordings from .+ to .+?\. \S")
        self.assertIn("The server still has its recordings of that time.", text)
        for not_said in ("This deletes", "The logs of", "Recording goes on", "jobos: "):
            self.assertNotIn(not_said, text)


@contextlib.contextmanager
def a_module_that_prints(program):
    """The module `a_module` with this program, in a directory in which Python looks for modules."""
    with tempfile.TemporaryDirectory() as directory:
        Path(directory, "a_module.py").write_text(textwrap.dedent(program), "utf-8")
        with mock.patch.dict(os.environ, {"PYTHONPATH": directory}):
            yield


class ARealProgram(unittest.TestCase):
    def setUp(self):
        made, make = [], tempfile.TemporaryFile
        self.enterContext(mock.patch.object(icon_menu.tempfile, "TemporaryFile",
                                            lambda: made.append(make()) or made[-1]))
        self.addCleanup(lambda: self.assertEqual([one.closed for one in made], [True] * 2))

    def ended(self, program):
        until = time.monotonic() + 60
        while (found := program.ended()) is None:
            self.assertLess(time.monotonic(), until, "the program does not end")
            time.sleep(0.05)
        return found

    def test_it_is_a_process_of_its_own_and_its_two_outputs_are_read_at_its_end(self):
        with a_module_that_prints("""
                import os, sys
                alone = not hasattr(os, "getsid") or os.getsid(0) == os.getpid()
                print(sys.argv[1:], repr(sys.stdin.read()), alone)
                print(os.environ["PYTHONPATH"].split(os.pathsep)[0])
                print("x" * 200000)
                print("jobos: \\u00e9", file=sys.stderr)
                sys.exit(3)
                """), mock.patch.dict(os.environ, {"PYTHONIOENCODING": "utf-8"}), \
                mock.patch.object(subprocess, "Popen", wraps=subprocess.Popen) as start:
            status, out, err = self.ended(icon_menu._Program(["a_module", "client", "allow"]))
        self.assertEqual(start.call_args.kwargs["stdin"], subprocess.DEVNULL)
        first, root, long = out.splitlines()
        self.assertEqual((status, first), (3, "['client', 'allow'] '' True"))
        self.assertEqual(Path(root), Path(icon_menu.__file__).resolve().parents[2])
        self.assertEqual((len(long), err.strip()), (200000, "jobos: \u00e9"))

    def test_it_finds_what_the_desktop_gave_with_the_click_where_a_browser_looks_for_it(self):
        with a_module_that_prints("""
                import os
                print(os.environ.get("XDG_ACTIVATION_TOKEN"))
                """):
            _, out, _ = self.ended(icon_menu._Program(["a_module"], "a-token"))
        self.assertEqual(out.strip(), "a-token")
        self.assertNotIn("XDG_ACTIVATION_TOKEN", os.environ, "a click counts once")

    def test_one_that_is_told_to_end_is_gone_when_that_returns(self):
        with a_module_that_prints("import time; time.sleep(600)"):
            program = icon_menu._Program(["a_module"])
            self.assertIsNone(program.ended())
            program.end()
        self.assertFalse(running.alive(program.child.pid))

    def test_a_program_that_cannot_be_started_leaves_no_file_open(self):
        with mock.patch.object(sys, "executable", os.path.join(tempfile.gettempdir(), "no-such")), \
                self.assertRaises(OSError):
            icon_menu._Program(["jobos", "client", "allow"])


class TheSettings(unittest.TestCase):
    """The program that opens the page of the system's settings about the microphone."""

    def run_as(self, system):
        with mock.patch.object(sys, "argv", ["icon_menu.py", "microphone"]), \
                mock.patch.object(sys, "platform", system), \
                warnings.catch_warnings(), self.assertRaises(SystemExit) as ended:
            warnings.simplefilter("ignore", RuntimeWarning)         # the module is loaded already
            runpy.run_module("jobos.client.icon_menu", run_name="__main__")
        return ended.exception.code

    def test_each_system_opens_the_page_of_its_own(self):
        opened = []
        with mock.patch.object(macos, "show_settings", opened.append), \
                mock.patch.object(os, "startfile", opened.append, create=True):
            self.assertEqual([self.run_as("darwin"), self.run_as("win32")], [0, 0])
        self.assertEqual(opened, [
            "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone",
            "ms-settings:privacy-microphone"])

    def test_what_the_system_refuses_is_one_line_and_a_status(self):
        err = io.StringIO()
        with mock.patch.object(os, "startfile", mock.Mock(side_effect=DENIED), create=True), \
                contextlib.redirect_stderr(err):
            self.assertEqual(self.run_as("win32"), 1)
        self.assertEqual(err.getvalue(), f"jobos: {REFUSED[:-1]}\n")


class ThePage(case.Computer):
    """The program that opens the page. What `jobos server page --open` does before that is held
    by the tests of that command."""

    def setUp(self):
        super().setUp()
        store = Store(store_path(self.dirs))
        self.addCleanup(store.close)
        store.add_job("acme", "Acme Ltd")
        self.settings, self.opened = store.job_settings, []
        self.enterContext(mock.patch.object(
            page, "address", lambda *where: f"http://{where[0]}:{where[1]}/#ticket=a-ticket"))
        self.enterContext(mock.patch.object(running, "find", return_value={"host": "0.0.0.0",
                                                                           "port": 8760}))
        self.enterContext(mock.patch(
            "webbrowser.open", lambda address: self.opened.append(address) or True))
        # This login's display, by which another test would know it.
        self.enterContext(mock.patch.object(linux, "display_environment", lambda: {}))

    def opens(self, status=0):
        err = io.StringIO()
        with mock.patch.object(icon_menu, "time", Clock(time=lambda: self.now)), \
                contextlib.redirect_stderr(err):
            self.assertEqual(icon_menu.open_the_page(self.dirs), status)
        return err.getvalue()

    def words(self):
        """What stands behind the # in the address that was opened last."""
        address, _, words = self.opened[-1].partition("#")
        self.assertEqual(address, "http://127.0.0.1:8760/")
        return dict(urllib.parse.parse_qsl(words))

    def test_it_opens_the_timeline_of_today_for_the_job_of_this_computer(self):
        self.assertEqual(self.opens(), "")
        self.assertEqual(self.words(), {"ticket": "a-ticket", "job": "acme", "view": "timeline",
                                        "day": time.strftime("%Y-%m-%d", time.localtime(NOW))})

    def test_it_opens_the_tasks_as_well(self):
        self.assertEqual(icon_menu.open_the_page(self.dirs, view="tasks"), 0)
        self.assertEqual(self.opened,
                         ["http://127.0.0.1:8760/#ticket=a-ticket&job=acme&view=tasks"])

    def test_the_words_of_the_program_say_which_of_the_two(self):
        for words, view in (([], "timeline"), (["tasks"], "tasks")):
            with self.subTest(view), mock.patch.object(sys, "argv", ["icon_menu.py", *words]), \
                    warnings.catch_warnings(), self.assertRaises(SystemExit) as ended:
                warnings.simplefilter("ignore", RuntimeWarning)     # the module is loaded already
                runpy.run_module("jobos.client.icon_menu", run_name="__main__")
            self.assertEqual((ended.exception.code, self.words()["view"]), (0, view))

    @unittest.skipUnless({"Etc/GMT+12", "Etc/GMT-14"} <= zoneinfo.available_timezones(),
                         "this system has no database of time zones")
    def test_today_is_the_day_of_the_jobs_clock(self):
        """By which the page reads it. These two are never on the same day."""
        days = set()
        for zone in ("Etc/GMT+12", "Etc/GMT-14"):
            self.settings.change("acme", {"zone": zone}, "command")
            self.opens()
            days.add(self.words()["day"])
        self.assertEqual(len(days), 2)

    def test_a_browser_on_linux_gets_the_display_that_the_login_has_now(self):
        """The icon starts at login, when no desktop has told of its display yet."""
        given = []
        with mock.patch.dict(os.environ, {"DISPLAY": ":an-old-one"}), \
                mock.patch.object(linux, "display_environment", lambda: {"DISPLAY": ":7"}), \
                mock.patch("webbrowser.open",
                           lambda address: given.append(os.environ["DISPLAY"]) or True):
            for system in ("darwin", "linux"):
                self.assertEqual(icon_menu.open_the_page(self.dirs, system), 0)
        self.assertEqual(given, [":an-old-one", ":7"])

    def test_what_keeps_it_from_opening_is_one_line_and_a_status(self):
        here = "the server does not run on this computer, or does not answer"
        for what, stands, line in (
                ("no server", mock.patch.object(running, "find", return_value=None), here),
                ("no pairing", mock.patch.object(pairing, "load", return_value=None), here),
                ("no ticket", mock.patch.object(page, "address",
                                                side_effect=ValueError("no ticket")), "no ticket"),
                ("no records", mock.patch("jobos.server.store.Store",
                                          side_effect=StoreError("records", "damaged")),
                 "damaged"),
                ("a file that is refused", mock.patch("jobos.server.run.owner_token",
                                                      side_effect=DENIED), REFUSED[:-1]),
                ("no browser", mock.patch("webbrowser.open", return_value=False),
                 "no browser could be started. `jobos server page` prints an address to open in "
                 "one")):
            with self.subTest(what), stands:
                self.assertEqual(self.opens(status=1), f"jobos: {line}\n")


if __name__ == "__main__":
    unittest.main()
