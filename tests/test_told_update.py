"""What `jobos update` says of the recording at its end: what a person was not told yet of the
window in front, of their screens and of what is left out, each thing once."""

import contextlib
import json
import re
import unittest
from unittest import mock

from jobos import files, setup, update
from jobos.client import leave_out, leave_out_cli, pairing, private_mac, screens_cli, told
from jobos.client.recorder import front, gnome_extension, linux, screens
from tests.care_update_support import NEW, OLD, SYSTEMS
from tests.documents import read
from tests.test_care_update_another import Another
from tests.test_care_update_finish import Finishing
from tests.test_care_update_last_words import RECORDER_BY_HAND, Words
from tests.test_private_mac import CHROME, EDGE, SAFARI, OnAMac
from tests.test_screens_arrange import FULL_HD, ON_THE_RIGHT

FIRST = ("This update says for the first time what JobOS records on this computer, and it can be "
         "more than before:")
CHANGED = "What JobOS records on this computer has changed since you were last told:"
WINDOWS = ("JobOS also notes which window is in front, with its title, and from when to when "
           "nobody touches the keys or the mouse. `jobos client leave-out titles off` has it note "
           "the application without the title.")
WITHOUT_TITLES = ("JobOS also notes which application is in front, and from when to when nobody "
                  "touches the keys or the mouse. It does not note the title of the window, "
                  "because you switched the titles off. `jobos client leave-out titles on` has it "
                  "note the titles again.")
BOTH = ("Both of your screens are recorded, side by side in one picture. `jobos client screens "
        "main` records the main one alone.")
MANAGERS = ("Password managers are left out of the pictures from the start, and you can add other "
            "applications: `jobos client leave-out`. A website or a document is left out by words "
            "in its title: `jobos client leave-out add --title WORDS`.")
FOUR = ["Safari", "Chrome", "Edge", "Brave"]
NOW = told.now      # what there is to say, unreplaced
NAMES = {"linux": "linux", "darwin": "mac", "win32": "windows"}
"""What `leave_out.SYSTEM` is on each system."""


class Recorded:
    """What is recorded on the computer of a test, beside a class of `Computer`: it is paired, its
    capture module leaves applications out, and it has the screens `there`."""

    def on_a_recorded_computer(self):
        self.how, self.left_out, self.there, self.looks = "plain", ["Nothing."], [FULL_HD], 0
        self.login = "x11"
        for patch in (
                mock.patch.object(leave_out, "SYSTEM", "linux"),
                mock.patch.object(leave_out, "asked", self.what_is_left_out),
                mock.patch.object(leave_out, "lacks_extension", lambda dirs: False),
                mock.patch.object(linux, "local_session", lambda: ("2", self.login, False)),
                mock.patch.object(screens_cli, "every_screen", self.every_screen),
                mock.patch.object(told, "now", NOW)):
            self.enterContext(patch)
        self.memory = self.dirs.state / "told.json"
        self.pair()

    def pair(self):
        pairing.save(self.dirs, pairing.Pairing(
            server="http://192.0.2.10:8760", client="c_0123456789ab", token="a token",
            job={"slug": "acme", "name": "Acme Ltd"}))

    def what_is_left_out(self, dirs):
        self.looks += 1
        if self.how is None:
            raise ValueError("cannot read the settings")
        return self.how, self.left_out

    def every_screen(self, settings):
        if isinstance(self.there, Exception):
            raise self.there
        return self.there


class Telling(Recorded, Finishing):
    """An account whose recorder an update starts again. `says` is what the update tells of the
    recording."""

    def setUp(self):
        super().setUp()
        self.on_a_recorded_computer()

    def says(self):
        """The lines of an update that are about the recording, from the one that opens them on."""
        self.forget()
        self.updated()
        lines = self.finish().splitlines()
        opens = [at for at, line in enumerate(lines) if line in (FIRST, CHANGED)]
        self.assertLessEqual(len(opens), 1)
        told_of = [WINDOWS, BOTH, MANAGERS]
        if not opens:
            self.assertEqual([line for line in lines if line in told_of], [])
            return []
        return lines[opens[0]:]


class AtTheEndOfAnUpdate(Telling):
    def test_what_nobody_was_told_is_said_once_on_every_system(self):
        self.there = [FULL_HD, ON_THE_RIGHT]
        for system in SYSTEMS:
            with self.on(system):
                self.assertEqual(self.says(), [FIRST, WINDOWS, BOTH, MANAGERS])
                self.assertEqual(self.says(), [])
                files.remove(self.memory)

    def test_the_command_that_only_finishes_says_it_as_well(self):
        """After the install line, and where nothing is newer."""
        self.set_up(jobos=NEW)
        self.installed = NEW
        out = self.finish()
        self.assertEqual(self.events, [])
        self.assertTrue(out.endswith("\n".join([FIRST, WINDOWS, MANAGERS, ""])), out)
        self.assertNotIn(FIRST, self.finish())

    def test_only_digests_are_kept(self):
        self.there = [FULL_HD, ON_THE_RIGHT]
        self.says()
        kept = json.loads(self.memory.read_text("utf-8"))
        self.assertEqual(list(kept), ["told"])
        self.assertEqual(len(kept["told"]), 3)
        for one in kept["told"]:
            self.assertRegex(one, "^[0-9a-f]{64}$")

    def test_what_a_newer_jobos_adds_is_said_by_itself(self):
        self.says()
        more = "JobOS also notes how warm it is, and `jobos client warmth off` stops that."
        self.enterContext(mock.patch.object(told, "MANAGERS", more))
        self.assertEqual(self.says(), [CHANGED, f"{more} {told.BY_TITLE}"])
        self.assertEqual(self.says(), [])

    def test_a_computer_that_only_keeps_recordings_is_told_nothing(self):
        files.remove(pairing.settings_file(self.dirs))
        self.assertEqual(self.says(), [])
        self.assertEqual(self.looks, 0)
        self.assertFalse(self.memory.exists())
        self.pair()
        self.assertEqual(self.says(), [FIRST, WINDOWS, MANAGERS])

    def test_it_does_not_depend_on_how_the_recorder_does(self):
        """One that a person started goes on as it is, and one that is paused or has stopped begins
        with this JobOS the next time. Nobody says it then."""
        for by, jobos in (("hand", OLD), ("hand", NEW), (None, None)):
            with self.subTest(by=by, jobos=jobos):
                self.forget()
                if by:
                    self.starts("client", by=by, jobos=jobos)
                self.first_half()
                self.assertIn("\n".join([FIRST, WINDOWS, MANAGERS]), self.finish())
                files.remove(self.memory)
        pairing.pause(pairing.paused_flag(self.dirs))
        self.assertEqual(self.says()[:3], [FIRST, WINDOWS, MANAGERS])

    def test_it_is_said_although_a_step_failed(self):
        """The recorder records more from now on, whatever became of the server."""
        self.updated()
        self.falls.add("server")
        code, out, _ = self.run_command("--finish")
        self.assertIn("\n".join([FIRST, WINDOWS, MANAGERS]), out)

    def test_a_full_disk_costs_the_memory_and_nothing_else(self):
        write = files.write_json

        def full(path, *rest, **more):
            if path == self.memory:
                raise OSError(28, "No space left on device")
            write(path, *rest, **more)

        with mock.patch.object(files, "write_json", full):
            self.assertEqual(self.says(), [FIRST, WINDOWS, MANAGERS])
        self.assertEqual(self.says(), [FIRST, WINDOWS, MANAGERS])
        self.assertEqual(self.says(), [])

    def test_a_memory_that_cannot_be_read_is_none(self):
        for damaged in ("[", "[]", '{"told": 1}', '{"told": [1, null]}'):
            self.memory.write_text(damaged, "utf-8")
            with self.subTest(damaged):
                self.assertEqual(self.says(), [FIRST, WINDOWS, MANAGERS])
                self.assertEqual(self.says(), [])

    def test_the_window_of_an_update_on_windows_prints_it_right_before_it_asks_for_enter(self):
        with self.on("win32"):
            script = update._window_lines(["uv"], self.python, self.tool, [1], self.tmp / "mark",
                                          False)
        finish = " ".join(update.FINISH)
        self.assertRegex(script, rf"& \S.*{finish}\nWrite-Host 'Press Enter to close this window.'")


class WhatIsKnownAlready(Telling):
    def test_whoever_has_chosen_between_the_screens_knows_it(self):
        self.there = [FULL_HD, ON_THE_RIGHT]
        files.write_json(self.dirs.config / "recorder.json", {"screens": "all"})
        self.assertEqual(self.says(), [FIRST, WINDOWS, MANAGERS])
        # And they know it as well when they have changed it back.
        files.write_json(self.dirs.config / "recorder.json", {})
        self.assertEqual(self.says(), [])

    def test_whoever_switched_the_titles_off_is_told_what_is_noted_all_the_same(self):
        """That was their choice, and that nobody touches the computer is noted beside it."""
        leave_out.keep_titles(self.dirs, False)
        self.assertEqual(self.says(), [FIRST, WITHOUT_TITLES, MANAGERS])
        for titles in (True, False):
            leave_out.keep_titles(self.dirs, titles)
            self.assertEqual(self.says(), [], "whoever switches them knows what that does")

    def test_a_sentence_with_something_new_in_it_is_said_once_more(self):
        """As to whoever was told of the window in front before the times without a touch were."""
        before = "JobOS also notes which window is in front, with its title."
        with mock.patch.dict(leave_out_cli.NOTED, {True: before}):
            self.assertEqual(self.says(), [FIRST, before, MANAGERS])
        self.assertEqual(self.says(), [CHANGED, WINDOWS])
        self.assertEqual(self.says(), [])

    def test_that_a_title_can_leave_something_out_is_no_news_of_an_update(self):
        """What is recorded has not changed with it. The setup says it, and so does an update that
        has the sentence to say anyway."""
        before = ("Password managers are left out of the pictures from the start, and you can add "
                  "other applications: `jobos client leave-out`.")
        told.remember(self.dirs, [told.Thing("", before), told.Thing("", WINDOWS)])
        self.assertEqual(self.says(), [])

    def test_several_screens_that_a_recorder_had_noted_were_told(self):
        """By the update to the first JobOS that recorded them, by its setup, or by the status."""
        files.write_json(self.dirs.state / screens.SINCE, {"at": 0})
        self.assertEqual(self.says(), [FIRST, WINDOWS, MANAGERS], "and one is away at this update")
        self.there = [FULL_HD, ON_THE_RIGHT]
        self.assertEqual(self.says(), [])

    def test_the_recorder_that_this_update_starts_does_not_count(self):
        """It has noted them before the update comes to its end."""
        self.there, starts = [FULL_HD, ON_THE_RIGHT], self.starts

        def starting(role, by="entry", jobos=None):
            starts(role, by, jobos)
            if (jobos or self.installed) == NEW:
                files.write_json(self.dirs.state / screens.SINCE, {"at": 0})
        self.starts = starting
        self.assertEqual(self.says(), [FIRST, WINDOWS, BOTH, MANAGERS])

    def test_once_there_is_a_memory_it_alone_says_what_was_told(self):
        self.says()
        self.there = [FULL_HD, ON_THE_RIGHT]
        files.write_json(self.dirs.state / screens.SINCE, {"at": 0})
        self.assertEqual(self.says(), [CHANGED, BOTH])
        self.assertEqual(self.says(), [])

    def test_the_same_screens_in_another_order_are_nothing_new(self):
        self.there = [FULL_HD, ON_THE_RIGHT]
        self.says()
        below = screens.Screen((0, 1080, 1920, 1080), (1920, 1080))
        for there in ([FULL_HD, below], [FULL_HD, ON_THE_RIGHT, below], [FULL_HD],
                      [FULL_HD, ON_THE_RIGHT]):
            self.there = there
            self.assertEqual(self.says(), [])

    def test_a_computer_that_does_not_tell_its_screens_hinders_no_update(self):
        for silent in (screens.Unknown("Nobody knows."), OSError("no answer")):
            self.there = silent
            self.assertEqual(self.says(), [FIRST, WINDOWS, MANAGERS])
            files.remove(self.memory)

    def test_that_nothing_is_left_out_is_said_once_in_whatever_words(self):
        """GNOME has another sentence while its extension waits for the next login than before."""
        self.how, self.left_out = "", [gnome_extension.SENTENCES["missing"]]
        self.assertEqual(self.says(), [FIRST, gnome_extension.SENTENCES["missing"]])
        for said in ([gnome_extension.SENTENCES["waits"]], [front.NO_WINDOWS]):
            self.left_out = said
            self.assertEqual(self.says(), [])
        self.how = "plain"
        self.assertEqual(self.says(), [CHANGED, WINDOWS, MANAGERS])
        self.how = ""
        self.assertEqual(self.says(), [])


class WhereNobodyCanSayIt(Telling):
    def test_settings_that_cannot_be_read_say_nothing_until_they_can(self):
        """Nor is anything remembered, also of the screens that a recorder had noted."""
        settings = self.dirs.config / "recorder.json"
        settings.write_text("[", "utf-8")
        self.how, self.there = None, [FULL_HD, ON_THE_RIGHT]
        files.write_json(self.dirs.state / screens.SINCE, {"at": 0})
        self.updated()
        code, out, _ = self.run_command("--finish")
        self.assertEqual(code, 1, "the recorder does not start with them")
        for line in (FIRST, WINDOWS, MANAGERS):
            self.assertNotIn(line, out)
        self.assertFalse(self.memory.exists())
        self.how = "plain"
        settings.unlink()
        self.assertEqual(self.says(), [FIRST, WINDOWS, MANAGERS])

    def test_a_list_that_cannot_be_read_says_nothing_until_it_can(self):
        listed = leave_out.settings_file(self.dirs)
        listed.write_text("[", "utf-8")
        self.assertEqual(self.says(), [])
        listed.unlink()
        self.assertEqual(self.says(), [FIRST, WINDOWS, MANAGERS])

    def test_with_nobody_at_the_screen_it_waits_for_the_next_update(self):
        """Which desktop it will be, and what that tells of its windows, nobody knows before."""
        self.login, self.how, self.left_out = "none", "", [front.NOT_YET]
        self.assertEqual(self.says(), [])
        self.assertFalse(self.memory.exists())
        self.login, self.how = "x11", "plain"
        self.assertEqual(self.says(), [FIRST, WINDOWS, MANAGERS])
        # Only Linux has several desktops to choose from.
        files.remove(self.memory)
        self.login = "none"
        for system in ("mac", "windows"):
            with mock.patch.object(leave_out, "SYSTEM", system):
                self.assertEqual(self.says(), [FIRST, WINDOWS, MANAGERS])
                files.remove(self.memory)


class PrivateWindowsOnAMac(OnAMac, Telling):
    """Those of some browsers are recorded on a Mac until the person has let JobOS ask the browsers.
    An update says that once to whoever has not been asked."""

    def setUp(self):
        super().setUp()
        self.a_mac()
        self.how = "cut"

    def what_is_left_out(self, dirs):
        return self.how, self.left_out

    def test_it_is_said_once_and_names_the_command_that_asks(self):
        said = self.says()
        self.assertEqual(said, [FIRST, WINDOWS, MANAGERS, private_mac.recorded(FOUR)])
        self.assertIn("`jobos client leave-out private on`", said[-1])
        self.assertEqual(self.says(), [])
        self.assertEqual((self.asks, self.looks), ([], []), "nobody asks macOS, nor looks")

    def test_it_names_the_browsers_that_are_there(self):
        self.has = [EDGE]
        self.assertEqual(self.says()[-1], private_mac.recorded(["Safari", "Edge"]))
        self.has = [CHROME, EDGE]
        self.assertEqual(self.says(), [], "one that is installed later is nothing new")

    def test_after_an_older_jobos_that_said_the_rest_it_is_said_alone(self):
        told.remember(self.dirs, [thing for part in told.now(self.dirs) for thing in part])
        self.assertEqual(self.says(), [CHANGED, private_mac.recorded(FOUR)])

    def test_whoever_was_asked_knows_it(self):
        def at_the_setup(*answers):
            terminal = mock.Mock(choose=mock.Mock(side_effect=answers))
            private_mac.at_the_setup(self.dirs, terminal, True)

        def at_the_command(*answers):
            with mock.patch.object(setup.Terminal, "interactive", lambda _: True), \
                    mock.patch.object(setup.Terminal, "choose", side_effect=answers):
                private_mac.at_the_command(self.dirs, leave_out.told(self.dirs, 0))

        for where, answers in ((at_the_setup, [1]), (at_the_setup, [KeyboardInterrupt]),
                               (at_the_command, [1, 0]), (at_the_command, [KeyboardInterrupt])):
            with self.subTest(where.__name__, answers=answers):
                files.remove(self.memory)
                with contextlib.suppress(KeyboardInterrupt):
                    where(*answers)
                self.assertEqual(self.says(), [CHANGED, WINDOWS, MANAGERS])

    def test_a_setup_that_asks_nobody_has_said_it(self):
        said = []
        private_mac.at_the_setup(self.dirs, mock.Mock(say=said.append), False)
        self.assertEqual(said, [private_mac.recorded(FOUR)])
        self.assertEqual(self.says(), [CHANGED, WINDOWS, MANAGERS])

    def test_before_macos_lets_it_record_the_screen_it_is_left_open(self):
        """Nothing is recorded then. The next setup asks about them, or a later update says it."""
        said = []
        private_mac.at_the_setup(self.dirs, mock.Mock(say=said.append), False, records=False)
        self.assertEqual(said, [private_mac.recorded(FOUR)])
        told.tell(self.dirs, False, said.append, records=False)
        self.assertEqual(said[1:], [FIRST, WINDOWS, MANAGERS])
        self.assertTrue(private_mac.is_open(self.dirs))
        self.assertEqual(self.says(), [CHANGED, private_mac.recorded(FOUR)])
        self.assertFalse(private_mac.is_open(self.dirs))

    def test_an_agent_that_runs_the_command_has_told_nobody(self):
        with mock.patch.object(setup.Terminal, "interactive", lambda _: False):
            private_mac.at_the_command(self.dirs, leave_out.told(self.dirs, 0))
        self.assertEqual(self.says()[-1], private_mac.recorded(FOUR))

    def test_nothing_is_said_where_nothing_would_change_it(self):
        def recorded_by_choice():
            leave_out.leave_private_out(self.dirs, False)

        def an_older_application():
            self.knows = {"hears_titles": True}

        def not_a_mac():
            leave_out.SYSTEM = "linux"

        def refused_by_macos():
            self.allow(SAFARI)
            self.says_macos[CHROME] = "refused"

        for case in (recorded_by_choice, an_older_application, self.allow, not_a_mac,
                     refused_by_macos):
            with self.subTest(case.__name__):
                files.remove(self.memory)
                files.remove(leave_out.settings_file(self.dirs))
                self.knows, leave_out.SYSTEM = {"asks_browsers": True}, "mac"
                self.says_macos.clear()
                case()
                self.assertEqual(self.says(), [FIRST, WINDOWS, MANAGERS])

    def test_the_setup_does_not_say_it_before_it_asks(self):
        said = BehindTheSetup.set_it_up(self)
        self.assertEqual(said[-2:], [MANAGERS, ""])
        self.assertEqual(self.says(), [CHANGED, private_mac.recorded(FOUR)])

    def test_settings_that_cannot_be_read_hinder_no_update(self):
        with mock.patch.object(leave_out, "told", side_effect=ValueError("no settings")):
            self.assertEqual(self.says(), [FIRST, WINDOWS, MANAGERS])


class TheGuide(Telling):
    def test_it_shows_what_an_update_prints_word_for_word(self):
        guide = read("docs/update.md").split("\n## What is recorded after an update\n", 1)[1]
        guide = guide.split("\n## ", 1)[0]
        [example] = re.findall(r"(?ms)^```\n(.*?)^```$", guide)
        self.assertEqual("\n".join([*self.says(), ""]), example)
        self.assertIn(private_mac.recorded(FOUR), " ".join(guide.replace("\n> ", "\n").split()))


class BeforeTheLastWords(Recorded, Words):
    """What the person has to do stands last, below what they are told of the recording."""

    def test_the_whole_text_on_every_system(self):
        self.on_a_recorded_computer()
        for system in SYSTEMS:
            with self.on(system), mock.patch.object(leave_out, "SYSTEM", NAMES[system]):
                self.assertEqual(self.said(),
                                 f"{FIRST}\n{WINDOWS}\n{MANAGERS}\n{RECORDER_BY_HAND}")
                self.assertEqual(self.said(), RECORDER_BY_HAND)
                files.remove(self.memory)


class OfAnother(Recorded, Another):
    def setUp(self):
        super().setUp()
        self.on_a_recorded_computer()

    def test_a_recorder_of_another_jobos_is_told_by_that_one(self):
        self.has("client")
        self.first_half()
        out = self.finish()
        self.assertIn("starts another JobOS", out)
        self.assertNotIn(FIRST, out)
        self.assertFalse(self.memory.exists())


class BehindTheSetup(Telling):
    """What the setup has said, an update does not say again."""

    def set_it_up(self):
        said = []
        made = setup.Setup(mock.Mock(say=lambda text="": said.append(text),
                                     interactive=lambda: False), None)
        made.dirs = self.dirs
        made.explain()
        return said

    def test_an_update_after_it_says_nothing(self):
        self.there = [FULL_HD, ON_THE_RIGHT]
        said = self.set_it_up()
        self.assertEqual(said[1:3], [WINDOWS, BOTH])
        self.assertEqual(said[-2:], [MANAGERS, ""])
        self.assertEqual(self.looks, 1, "the capture module and the desktop are asked once")
        self.assertEqual(self.says(), [])

    def test_a_second_screen_that_came_later_is_said_once(self):
        self.set_it_up()
        self.there = [FULL_HD, ON_THE_RIGHT]
        self.assertEqual(self.says(), [CHANGED, BOTH])

    def test_on_a_gnome_without_the_extension(self):
        """The setup says in its own words that nothing is left out, and that the log comes with
        the extension. The first update after the login from which on it runs has the rest."""
        self.how, self.left_out = "", [gnome_extension.SENTENCES["missing"]]
        with mock.patch.object(leave_out, "lacks_extension", lambda dirs: True):
            said = self.set_it_up()
        self.assertTrue(said[-2].endswith(f"With it {WINDOWS}"), said[-2])
        self.left_out = [gnome_extension.SENTENCES["waits"]]
        self.assertEqual(self.says(), [])
        self.how = "plain"
        self.assertEqual(self.says(), [CHANGED, MANAGERS])

    def test_a_setup_that_cannot_write_it_down_goes_on(self):
        with mock.patch.object(files, "write_json", side_effect=OSError(28, "no room")):
            self.assertEqual(self.set_it_up()[-2:], [MANAGERS, ""])
        self.assertEqual(self.says(), [FIRST, WINDOWS, MANAGERS])

    def test_the_sentences_of_the_two_are_those_of_the_list(self):
        self.assertEqual(leave_out_cli.NOTED[True], WINDOWS)


if __name__ == "__main__":
    unittest.main()
