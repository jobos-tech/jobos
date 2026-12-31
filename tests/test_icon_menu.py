"""The menu of the icon in each state, as a whole text, and what decides over each of its items."""

import contextlib
import io
import json
import os
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, files
from jobos.client import icon_menu, leave_out, pairing
from jobos.hermes_plugin import section
from tests import icon_case as case
from tests.icon_case import FIREFOX, NOW, SIGNAL, drawn

PAUSE = """\
Pause
    For 5 minutes  [pause 300]
    For 15 minutes  [pause 900]
    For 30 minutes  [pause 1800]
    For an hour  [pause 3600]
    Until I resume  [pause]"""

SENTENCES = f"    {case.PICTURE}\n    {case.SOUND}\n    {case.WINDOW}"

LEFT_OUT = f"""\
What is left out
    Record Signal again  [record {SIGNAL}]
    1Password, Bitwarden and 10 more, which JobOS brings
    Private windows of Firefox, and of no other browser
    --------
{SENTENCES}"""

DELETE = """\
Delete the last minutes
    Whole recordings of five minutes go, here and on the server. It cannot be undone.
    Delete the last 5 minutes  [delete 5m]
    Delete the last 15 minutes  [delete 15m]
    Delete the last hour  [delete 1h]"""

PAGE = "Open the page of today  [page]"

RECORDS = "JobOS records the screen and the sound."


def whole(first, *does, last=PAGE):
    """A menu as text, from its first lines, its items and its last line."""
    return "\n--------\n".join(filter(None, [first, "\n".join(does), last]))


class Case(case.Computer):
    def setUp(self):
        super().setUp()
        leave_out.add(self.dirs, SIGNAL, "Signal")
        self.menu = icon_menu.Menu(self.dirs, self.fail, clock=lambda: self.now,
                                   system=self.system)

    def assertMenu(self, state, text):
        shown = self.menu.shown()
        self.assertEqual(drawn(shown.menu), text)
        self.assertEqual(shown.state, state)

    def texts(self):
        """The texts of the menu itself, without those of the menus below it."""
        return [item.text for item in self.menu.shown().menu]

    def below(self, text):
        """The menu below the item with this text."""
        [items] = [item.items for item in self.menu.shown().menu if item.text == text]
        return drawn(items)


class EachState(Case):
    """The whole menu, word by word."""

    def test_while_it_records(self):
        self.assertMenu("recording", whole(
            RECORDS, PAUSE, f"Leave out Firefox from now on  [leave-out {FIREFOX}]", LEFT_OUT,
            DELETE))

    def test_while_a_window_of_the_list_can_be_seen(self):
        for how, first in (
                ("cut", "KeePassXC is left out. The rest is recorded."),
                ("part", "A window of KeePassXC can be seen, so the screen with it is not "
                         "recorded. The rest is recorded."),
                ("plain", "A window of KeePassXC can be seen, so no picture is recorded. The "
                          "sound goes on.")):
            with self.subTest(how):
                self.front_is(FIREFOX, "Firefox", left_out=["KeePassXC"], how=how)
                self.assertMenu("left_out", whole(
                    first, PAUSE, f"Leave out Firefox from now on  [leave-out {FIREFOX}]",
                    LEFT_OUT, DELETE))

    def test_while_the_system_keeps_a_part_from_it(self):
        """The item behind the first line leads to where a person changes that. Windows can give no
        picture of two screens together, and nobody can change it."""
        microphone = "JobOS records the screen and the sound, without your microphone."
        one = "JobOS records one of your 2 screens and the sound."
        for system, allowed, first, item in (
                ("darwin", {"microphone": "denied"}, microphone,
                 "Allow the microphone in System Settings  [microphone]"),
                ("darwin", {"microphone": "unknown"}, microphone,
                 "Allow the microphone now  [allow]"),
                ("win32", {"microphone": "denied"}, microphone,
                 "Allow the microphone in Settings  [microphone]"),
                ("win32", {"screens": [1, 2]}, one, None),
                ("linux", {"screens": [1, 2]}, one, "Allow the other screen now  [allow]"),
                ("linux", {"screens": [2, 3]}, one.replace("one of your 2", "2 of your 3"),
                 "Allow the other screen now  [allow]"),
                ("linux", {"screens": [1, 3]}, one.replace("2", "3"),
                 "Allow the other screens now  [allow]"),
                ("linux", {"screens": [2, 2]}, RECORDS, None)):
            with self.subTest(system=system, allowed=allowed):
                self.menu.system = system
                self.recorder_says(capture={
                    "gate": "recording", "error": "", "allowed": allowed,
                    "session_type": "wayland" if system == "linux" else "desktop"})
                self.assertMenu("recording", whole(
                    first, *filter(None, [item]), PAUSE,
                    f"Leave out Firefox from now on  [leave-out {FIREFOX}]", LEFT_OUT, DELETE))

    def test_the_item_is_there_beside_what_is_left_out_and_not_while_nothing_is_recorded(self):
        item = "Allow the microphone in System Settings"
        self.recorder_says(capture={"gate": "recording", "error": "",
                                    "allowed": {"microphone": "denied"}})
        self.front_is(FIREFOX, "Firefox", left_out=["KeePassXC"], how="cut")
        self.assertIn(item, self.texts())
        pairing.pause(self.flag)
        self.assertNotIn(item, self.texts())

    def test_while_it_is_paused_for_a_time_and_without_an_end(self):
        for until, first in ((NOW + 1800, "JobOS is paused until 14:45. Nothing is recorded."),
                             (None, "JobOS is paused until you resume it. Nothing is recorded.")):
            with self.subTest(first):
                pairing.pause(self.flag, until)
                self.assertMenu("paused", whole(first, "Resume now  [resume]", PAUSE, LEFT_OUT,
                                                DELETE))

    def test_where_the_screen_is_not_allowed(self):
        self.recorder_says("consent_needed")
        self.assertMenu("cannot", whole(
            "macOS does not let JobOS record the screen. Nothing is recorded.",
            "Allow it now  [allow]", PAUSE, LEFT_OUT, DELETE))

    def test_where_the_portal_of_the_desktop_does_not_answer(self):
        """There is nothing to allow."""
        self.recorder_says(capture={
            "gate": "consent_needed", "portal": "error", "consent": "granted",
            "error": "Did not receive a reply."})
        self.assertMenu("cannot", whole(
            "The desktop's portal does not answer, and JobOS goes on asking it. Nothing is "
            "recorded.", PAUSE, LEFT_OUT, DELETE))

    def test_where_something_else_keeps_it_from_recording(self):
        """There is no item that would do something about it, and the first line says what is."""
        self.recorder_says(ring_away="The directory is not there.")
        self.assertMenu("cannot", whole(
            "The recorder runs and records nothing, because its ring is not found. The directory "
            "is not there.", PAUSE, LEFT_OUT, DELETE))

    def test_while_the_screen_is_locked(self):
        """It goes on by itself, so there is nothing to resume."""
        self.recorder_says("locked")
        self.assertMenu("paused", whole(
            "The recorder runs. The screen is locked, so nothing is recorded.", PAUSE, LEFT_OUT,
            DELETE))

    def test_where_no_recorder_runs(self):
        self.held = False
        self.assertMenu("stopped", whole("JobOS has stopped. Nothing is recorded.",
                                         "Start recording  [start]", PAUSE, LEFT_OUT, DELETE))

    def test_a_recorder_that_has_ended_in_a_pause_is_started_and_not_resumed(self):
        """Without a recorder nothing goes on when the pause is ended."""
        pairing.pause(self.flag)
        self.held = False
        self.assertMenu("stopped", whole("JobOS has stopped. Nothing is recorded.",
                                         "Start recording  [start]", PAUSE, LEFT_OUT, DELETE))

    def test_where_this_computer_is_not_paired(self):
        """Starting a recorder would record nothing here, so the menu has no item for it."""
        pairing.clear(self.dirs)
        self.recorder_says("unbound")
        line = "Not paired. Pair this computer with: jobos client join SERVER CODE"
        self.assertMenu("stopped", whole(f"JobOS has stopped. Nothing is recorded.\n{line}",
                                         PAUSE, LEFT_OUT, DELETE, last=None))

    def test_a_new_computer_that_has_no_file_yet(self):
        pairing.clear(self.dirs)
        for path in (self.ring / "status.json", self.dirs.state / "server.json",
                     self.dirs.state / "front" / "now.json"):
            path.unlink()
        self.held = None
        self.assertEqual(self.menu.shown().state, "stopped")

    def test_the_menu_goes_through_a_pipe_as_lists_of_three(self):
        menu = json.loads(json.dumps(self.menu.shown().menu))
        self.assertEqual(menu[0], [RECORDS, "", []])
        self.assertEqual(menu[1], ["", "", []])
        self.assertEqual(menu[2][:2] + [menu[2][2][0]],
                         ["Pause", "", ["For 5 minutes", "pause 300", []]])


class Anew(Case):
    """Nothing of an earlier look is kept."""

    def test_every_look_reads_the_state_anew(self):
        self.assertEqual(self.menu.shown().state, "recording")
        pairing.pause(self.flag, NOW + 300)
        self.assertEqual(self.menu.shown().state, "paused")
        files.remove(self.flag)
        self.front_is("org.example.notes", "Notes")
        self.assertIn("Leave out Notes from now on", self.texts())
        self.held = False
        self.assertEqual(self.menu.shown().state, "stopped")

    def test_what_the_recorder_can_leave_out_is_asked_once_for_each_recorder(self):
        for _ in range(3):
            self.menu.shown()
        self.assertEqual(self.asked, 1)
        self.means, self.says = "", [case.NO_WINDOWS]
        self.assertIn("Leave out Firefox from now on", self.texts())
        self.recorder_says(started="another start")
        self.assertNotIn("Leave out Firefox from now on", self.texts())
        self.assertEqual(self.asked, 2)

    def test_and_again_where_the_recorder_says_that_it_has_changed(self):
        self.menu.shown()
        for how, capture in enumerate(({"leaves_out": "plain"}, {"leaves_out": ""}, "a word")):
            self.means, self.says = ("", [case.NO_WINDOWS]) if how else (self.means, self.says)
            self.recorder_says(capture=capture)
            for _ in range(2):
                self.assertEqual("Leave out Firefox from now on" in self.texts(), not how)
            self.assertEqual(self.asked, how + 2)


class TheLastLook(Case):
    """It lies where the recorder's settings say, because whoever looks at the windows goes by
    them."""

    def setUp(self):
        super().setUp()
        self.front_is(FIREFOX, "Firefox", left_out=["KeePassXC"], how="cut")

    def test_it_is_read_in_the_directory_that_the_recorder_s_settings_name(self):
        self.assertEqual(self.menu.shown().state, "left_out")
        other = self.home / "another directory"
        files.write_json(self.dirs.config / "recorder.json", {"state_dir": str(other)})
        self.assertEqual(self.menu.shown().state, "recording")
        self.assertNotIn("Leave out Firefox from now on", self.texts())
        other.mkdir()
        (self.dirs.state / "front").rename(other / "front")
        self.assertEqual(self.menu.shown().state, "left_out")
        self.assertIn("Leave out Firefox from now on", self.texts())

    def test_settings_that_cannot_be_read_leave_it_at_its_usual_place(self):
        """Damaged ones, and ones that the system refuses. The recorder that runs has read them when
        it started."""
        (self.dirs.config / "recorder.json").write_text("{", encoding="utf-8")
        self.assertEqual(self.menu.shown().state, "left_out")
        with mock.patch.object(leave_out, "kept_in", side_effect=PermissionError(
                13, "Permission denied", "recorder.json")):
            self.assertEqual(self.menu.shown().state, "left_out")


class InFront(Case):
    """The item for the application in front."""

    def item(self):
        """The item, None where there is none."""
        found = [item for item in self.menu.shown().menu
                 if item.text.startswith("Leave out ") or item.text.startswith("Record ")]
        self.assertLessEqual(len(found), 1)
        return tuple(found[0][:2]) if found else None

    def test_it_reads_record_again_once_the_application_is_left_out(self):
        self.assertEqual(self.item(), ("Leave out Firefox from now on", f"leave-out {FIREFOX}"))
        leave_out.add(self.dirs, FIREFOX, "Firefox")
        self.assertEqual(self.item(), ("Record Firefox again", f"record {FIREFOX}"))

    def test_an_application_is_known_whatever_the_case_of_its_letters(self):
        self.front_is("Org.Whispersystems.Signal-Desktop", "Signal")
        self.assertEqual(self.item(), ("Record Signal again", f"record {SIGNAL}"))
        self.front_is("org.keepassxc.KeePassXC", "KeePassXC")
        self.assertIsNone(self.item())

    def test_one_of_jobos_own_list_has_no_item(self):
        """A single click would have a password manager recorded. The command does that."""
        self.front_is("org.keepassxc.keepassxc", "KeePassXC")
        self.assertIsNone(self.item())

    def test_it_is_missing_where_nobody_knows_the_application(self):
        self.front_is(ago=1)
        self.assertIsNone(self.item(), "no window is in front")
        for front in ({}, None, [], "Firefox", {"app": FIREFOX}, {"name": "Firefox"},
                      {"app": "", "name": "Firefox"}, {"app": FIREFOX, "name": ""},
                      {"app": 3, "name": "Firefox"}):
            with self.subTest(front=front):
                self.front_is(front=front)
                self.assertIsNone(self.item())
        for text in ("", "[]", "{", "null", '{"at": "now"}'):
            with self.subTest(file=text):
                (self.dirs.state / "front" / "now.json").write_text(text, encoding="utf-8")
                self.assertIsNone(self.item())
        (self.dirs.state / "front" / "now.json").unlink()
        self.assertIsNone(self.item())

    def test_a_look_that_is_older_than_thirty_seconds_says_nothing(self):
        for ago, says in ((30, True), (31, False), (-30, True), (-31, False)):
            with self.subTest(ago=ago):
                self.front_is(FIREFOX, "Firefox", ago=ago)
                self.assertEqual(self.item() is not None, says)
        self.front_is(FIREFOX, "Firefox", left_out=["KeePassXC"], ago=31)
        self.assertEqual(self.menu.shown().state, "recording")

    def test_it_is_missing_while_nothing_is_recorded(self):
        pairing.pause(self.flag)
        self.assertIsNone(self.item())
        files.remove(self.flag)
        self.recorder_says("consent_needed")
        self.assertIsNone(self.item())
        self.recorder_says()
        self.front_is(FIREFOX, "Firefox", error="a reason")
        self.assertEqual(self.menu.shown().state, "cannot")
        self.assertIsNone(self.item())
        self.front_is(FIREFOX, "Firefox")
        self.assertIsNotNone(self.item())
        self.held = False
        self.assertIsNone(self.item())

    def test_it_is_missing_where_the_list_cannot_be_read(self):
        """Nobody can tell then whether the application is on it."""
        leave_out.settings_file(self.dirs).write_text("{", encoding="utf-8")
        self.assertIsNone(self.item())


class LeftOut(Case):
    """The menu behind "What is left out"."""

    def names(self, *names):
        self.brings({name: [name.lower()] for name in names})
        return self.below("What is left out").splitlines()[0]

    def test_jobos_own_are_one_line_with_two_names_and_the_number_of_the_others(self):
        for names, line in (
                (("1Password",), "1Password, which JobOS brings"),
                (("1Password", "KeePassXC"), "1Password and KeePassXC, which JobOS brings"),
                (("1Password", "KeePassXC", "Enpass"),
                 "1Password, KeePassXC and 1 more, which JobOS brings"),
                (case.BROUGHT, "1Password, Bitwarden and 10 more, which JobOS brings")):
            with self.subTest(count=len(names)):
                self.assertEqual(self.names(*names), line)

    def test_a_program_with_two_identifiers_counts_once(self):
        self.brings({"1Password": ["com.1password.1password", "com.agilebits.onepassword7"],
                     "KeePassXC": ["org.keepassxc.keepassxc"]})
        self.assertEqual(self.below("What is left out"), "\n".join([
            "1Password and KeePassXC, which JobOS brings",
            "Private windows of Firefox, and of no other browser", "--------",
            case.PICTURE, case.SOUND, case.WINDOW]))

    def test_the_browsers_are_named_as_the_command_names_them_and_nothing_can_be_chosen(self):
        """`below` puts what a click asks for behind an item, and here nothing stands there."""
        for system, line in (
                ("windows", "Private windows of Brave, Chrome, Edge, Firefox and Opera, and of no "
                            "other browser"),
                ("linux", "Private windows of Edge and Firefox, and of no other browser")):
            with self.subTest(system), mock.patch.object(leave_out, "SYSTEM", system):
                self.assertIn(line, self.below("What is left out").splitlines())
                self.assertIn(leave_out.whose(self.means), line)

    def test_no_private_window_is_named_where_they_are_recorded(self):
        self.means = "apps"             # by a helper application that does not know them
        self.assertNotIn("Private", self.below("What is left out"))
        self.means = "cut"
        self.menu = icon_menu.Menu(self.dirs, self.fail, clock=lambda: self.now,
                                   system=self.system)
        self.assertIn("Private", self.below("What is left out"))
        leave_out.leave_private_out(self.dirs, False)
        self.assertNotIn("Private", self.below("What is left out"))

    def test_a_list_with_nothing_on_it_begins_with_the_sentences(self):
        self.brings({})
        leave_out.leave_private_out(self.dirs, False)
        self.assertEqual(self.below("What is left out"),
                         "\n".join([case.PICTURE, case.SOUND, case.WINDOW]))

    def test_a_list_that_cannot_be_read_shows_the_sentences_alone(self):
        sentences = "\n".join([case.PICTURE, case.SOUND, case.WINDOW])
        with mock.patch.object(leave_out, "current", side_effect=PermissionError(
                13, "Permission denied", "a file")):
            self.assertEqual(self.below("What is left out"), sentences)
        leave_out.settings_file(self.dirs).write_text("{", encoding="utf-8")
        self.assertEqual(self.below("What is left out"), sentences)

    def test_a_desktop_that_tells_no_windows_promises_nothing(self):
        """The list is kept there, and leaves nothing out."""
        self.means, self.says = "", [case.NO_WINDOWS]
        self.assertMenu("recording", whole(
            RECORDS, PAUSE, f"What is left out\n    {case.NO_WINDOWS}", DELETE))


class TheServer(Case):
    """The line about a server that does not answer, and the way to its page."""

    ELSEWHERE = ("The recordings go to office-server. Its page opens there with `jobos server "
                 "page`.")

    def second(self):
        """The second line, None where the first stands alone."""
        return self.texts()[1] or None

    def test_a_server_that_does_not_answer_is_said_below_the_first_line(self):
        self.server_is_away(NOW - 5 * 3600)
        self.assertMenu("recording", whole(
            f"{RECORDS}\nThe server has not answered since 09:15. What is recorded waits on this "
            "computer.", PAUSE, f"Leave out Firefox from now on  [leave-out {FIREFOX}]", LEFT_OUT,
            DELETE))

    def test_a_day_that_is_not_today_is_named(self):
        self.server_is_away(NOW - 24 * 3600)
        self.assertEqual(self.second(), "The server has not answered since 2026-03-13 14:15. What "
                                        "is recorded waits on this computer.")

    def test_another_program_in_the_place_of_the_server_is_said(self):
        self.server_is_away(NOW - 5 * 3600, stranger=True)
        self.assertEqual(self.second(), "The server has not answered since 09:15, and another "
                                        "program answers in its place. What is recorded waits on "
                                        "this computer.")

    def test_nothing_is_said_of_a_server_that_answers(self):
        self.assertIsNone(self.second())

    def test_a_server_that_refuses_the_recordings_is_said_with_its_reason(self):
        """Such as one whose disk has too little room. Where the recorder writes to the same disk,
        the person reads it here some gigabytes before the recorder stops as well."""
        says = ("the server takes this recording when there is more room: 4.9 GB are free on its "
                "disk, and it keeps 5 GB free")
        second = (f"The server has refused the recordings since 09:15 and says: {says}. What is "
                  "recorded waits on this computer.")
        self.server_is_away(NOW - 5 * 3600, refusal=says)
        self.assertMenu("recording", whole(
            f"{RECORDS}\n{second}", PAUSE, f"Leave out Firefox from now on  [leave-out {FIREFOX}]",
            LEFT_OUT, DELETE))
        self.recorder_says("disk_full", disk_free_bytes=2 * 10 ** 9, disk_full={
            "least": 2 * 1024 ** 3, "again": 9 * 1024 ** 3 // 4})
        self.assertMenu("cannot", whole(
            "The disk has less than 2.1 GB free, so nothing is recorded.\n" + second, PAUSE,
            LEFT_OUT, DELETE))

    def test_the_page_is_offered_only_where_the_server_runs(self):
        """A server on this computer that does not run has no page, and the line about a server
        that does not answer says what is the case."""
        self.assertEqual(self.texts()[-1], "Open the page of today")
        self.pairs_with("http://localhost:8760")
        self.assertEqual(self.texts()[-1], "Open the page of today")
        self.a_server_runs(pid=2 ** 22 + 1)
        self.assertEqual(self.texts()[-1], "Delete the last minutes")
        for text in ("", "[]", "{", '{"pid": "one", "port": 8760}', '{"port": 8760}'):
            with self.subTest(file=text):
                (self.dirs.state / "server.json").write_text(text, encoding="utf-8")
                self.assertEqual(self.texts()[-1], "Delete the last minutes")
        (self.dirs.state / "server.json").unlink()
        self.assertEqual(self.texts()[-1], "Delete the last minutes")

    def test_the_page_names_this_item_to_a_browser_that_is_not_signed_in(self):
        """By the words that it has here, and before the command, for somebody who uses no
        terminal."""
        script = Path(icon_menu.__file__).parents[1] / "server" / "pagefiles" / "common.js"
        whole_lines = re.sub(r'" \+\n +"', "", script.read_text(encoding="utf-8"))
        for name in ("signin", "used", "unauthorized"):
            with self.subTest(sentence=name):
                says = json.loads(re.search(rf"^  {name}: (.*),$", whole_lines, re.MULTILINE)[1])
                self.assertRegex(says, f'"{self.texts()[-1]}" in the menu of JobOS\'s icon, '
                                       "if there is one, or run jobos server page ")

    def test_another_computer_is_named_with_the_command_that_opens_its_page(self):
        (self.dirs.state / "server.json").unlink()
        self.pairs_with("http://office-server:8760")
        self.assertMenu("recording", whole(
            RECORDS, PAUSE, f"Leave out Firefox from now on  [leave-out {FIREFOX}]", LEFT_OUT,
            DELETE, last=self.ELSEWHERE))
        self.a_server_runs()        # for another job, whose recordings come from elsewhere
        self.assertEqual(self.texts()[-1], self.ELSEWHERE)

    def test_a_server_of_this_computer_is_known_by_the_address_that_it_listens_on(self):
        self.pairs_with("http://192.0.2.10:8760")
        self.a_server_runs(host="192.0.2.10")
        self.assertEqual(self.texts()[-1], "Open the page of today")
        self.a_server_runs(host="192.0.2.11")
        self.assertIn("The recordings go to 192.0.2.10.", self.texts()[-1])

    def test_a_server_at_another_port_of_this_computer_is_not_the_one(self):
        self.a_server_runs(port=8770)
        self.assertEqual(self.texts()[-1], "Delete the last minutes")


class Refused(Case):
    """A file that the system refuses ends no look."""

    def test_the_menu_is_there_whichever_file_is_refused(self):
        read = files.read_json
        seen = []
        with mock.patch.object(files, "read_json",
                               lambda path, default=None: (seen.append(Path(path).name),
                                                           read(path, default))[1]):
            self.menu.shown()
        self.assertGreaterEqual(set(seen), {"status.json", "client.json", "now.json",
                                            "server.json", "recorder.json"})
        for name in sorted(set(seen)):
            def refused(path, default=None):
                if Path(path).name == name:
                    raise PermissionError(13, "Permission denied", str(path))
                return read(path, default)

            with self.subTest(name), mock.patch.object(files, "read_json", refused):
                self.assertIn("Pause", self.texts())

    def test_settings_that_do_not_say_what_the_recorder_can_leave_out(self):
        """The menu says nothing of it then, and asks again once the settings are put right."""
        for error in (ValueError("recorder.json does not hold a JSON object"),
                      PermissionError(13, "Permission denied", "recorder.json")):
            with self.subTest(error=error), \
                    mock.patch.object(leave_out, "asked", side_effect=error):
                self.assertMenu("recording", whole(RECORDS, PAUSE, DELETE))
        self.assertIn("What is left out", self.texts())

    def test_a_flag_that_cannot_be_read_is_a_pause(self):
        """The recorder goes by whether it is there."""
        self.flag.mkdir()
        self.assertEqual(self.menu.shown().state, "paused")

    def test_the_pause_of_a_deletion_is_not_offered_to_be_ended(self):
        """It ends by itself after some seconds, and without it the deletion cannot be finished."""
        files.write_atomic(self.flag, "0" * 32)
        for gate in ("paused", "consent_needed"):
            with self.subTest(gate):
                self.recorder_says(gate)
                self.assertMenu("paused", whole(
                    "JobOS is paused for a deletion. Nothing is recorded.", PAUSE, LEFT_OUT,
                    DELETE))
        pairing.pause(self.flag)
        self.assertIn("Resume now", self.texts())


class WhatAnAgentNames(Case):
    """An agent that is asked on the server's page for what the person alone can do names the item
    of this menu for it, with its minutes."""

    def test_each_of_these_items_is_there(self):
        minutes = {"5m": 5, "15m": 15, "1h": 60}
        items = {item.text: [item.key.split()[1:] for item in item.items]
                 for item in self.menu.shown().menu}
        for name, read in (("Delete the last minutes", minutes.get),
                           ("Pause", lambda seconds: int(seconds) // 60)):
            with self.subTest(item=name):
                *most, last = [str(read(*given)) for given in items[name] if given]
                self.assertIn(f"`{name}` ({', '.join(most)} or {last})", section.PAGE)
        self.assertIn("`Leave out`, for the application in front;", section.PAGE)
        self.assertEqual([text for text in items if text.startswith("Leave out ")],
                         ["Leave out Firefox from now on"])


class TheCommand(unittest.TestCase):
    """The command runs as it is, and not with what the other tests put around the menu."""

    def test_an_unpaired_computer_is_told_the_same_by_jobos_client_status(self):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as home, \
                mock.patch.dict(os.environ, {"JOBOS_HOME": home}), \
                mock.patch("jobos.client.cli._starts_at_login", return_value=False), \
                contextlib.redirect_stdout(out):
            cli.main(["client", "status"])
        self.assertIn(icon_menu.NOT_PAIRED, out.getvalue().splitlines())


if __name__ == "__main__":
    unittest.main()
