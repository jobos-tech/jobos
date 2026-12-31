"""The notice of the icon that a reply is ready. The reader of the chats keeps the numbers of the
tasks that the server has named with its last plan (`jobos.client.reader.run.yours`).
"""

import logging
import unittest
from pathlib import Path
from unittest import mock

from jobos import autostart, files, own_files
from jobos.client import icon, icon_windows, pairing, watch
from jobos.client.reader import run as reader
from tests import icon_case as case
from tests.icon_case import NOW
from tests.test_icon_process import Menu, Shows
from tests.test_icon_watch import Clock

WORDS = "Ada Example", "Can you send me the numbers?", "Budget round"

READY = "acme: a reply is ready"


class Case(case.Computer):
    """A computer whose reader is switched on, with an icon whose face is an object of the test.
    The time goes on by as much as the icon waits for a click."""

    of = "linux"

    def setUp(self):
        super().setUp()
        reader.switch_on(self.dirs, ["User Name"])
        self.word = None        # of the watch
        self.locked = False     # the screen
        self.filled = False     # the screen of Windows, by a film or a presentation
        self.face = Shows()
        for change in (mock.patch.object(icon, "time", Clock(
                           monotonic=lambda: self.face.now, time=self.moment)),
                       mock.patch.object(icon, "_locked", lambda: self.locked),
                       mock.patch.object(icon_windows, "shows_words", self.shows_words),
                       mock.patch.object(icon, "_menu", Menu),
                       mock.patch.object(autostart, "_system", lambda: self.of),
                       mock.patch.object(watch.Watch, "look", lambda *look: self.word)):
            self.enterContext(change)
        self.icon = icon.Icon(self.dirs, self.face)

    def shows_words(self):
        self.assertEqual(self.of, "win32", "no other system is asked")
        return not self.filled

    def moment(self):
        return NOW + self.face.now - 1000

    def plan_says(self, *say, front=2, ago=0, **more):
        files.write_json(reader.status_file(self.dirs), {
            "front": front, "say": list(say), "front_at": int(self.moment() - ago), **more})

    def said(self, seconds=60):
        """What the face is given to say within so many seconds."""
        until, self.face.given = self.face.now + seconds, []
        while self.face.now < until:
            self.icon.step()
        return [one for one in self.face.given if not isinstance(one, icon.Shown)]


class ANotice(Case):
    def test_a_notice_names_nobody(self):
        self.plan_says(12, what=WORDS[1], detail=" ".join(WORDS), chats=list(WORDS))
        self.assertEqual(self.said(), [(READY, "Task 12")])

    def test_each_plan_is_said_once(self):
        self.plan_says(12)
        self.assertEqual(self.said(300), [(READY, "Task 12")])
        self.plan_says()
        self.assertEqual(self.said(), [])
        self.plan_says(13)
        self.assertEqual(self.said(300), [(READY, "Task 13")])
        self.plan_says(12)
        self.assertEqual(self.said(300), [(READY, "Task 12")],
                         "the server names a reply once, so this is another one to that task")

    def test_an_icon_that_starts_anew_does_not_say_it_again(self):
        self.plan_says(12)
        self.said()
        self.icon = icon.Icon(self.dirs, self.face)
        self.assertEqual(self.said(), [])
        self.plan_says(13)
        self.assertEqual(self.said(), [(READY, "Task 13")])

    def test_several_in_one_plan_are_one_notice(self):
        for numbers, title, text in (
                ((12, 13), "acme: 2 replies are ready", "Tasks 12 and 13"),
                ((14, 15, 16), "acme: 3 replies are ready", "Tasks 14, 15 and 16"),
                (range(20, 32), "acme: 12 replies are ready", "Tasks 20, 21 and 10 more")):
            with self.subTest(text):
                self.plan_says(*numbers)
                self.assertEqual(self.said(), [(title, text)])

    def test_it_comes_within_fifteen_seconds(self):
        self.said(20)
        self.plan_says(12)
        self.assertEqual(self.said(watch.LOOK_SECONDS), [(READY, "Task 12")])

    def test_what_counts_no_more_is_not_said(self):
        self.plan_says(12, ago=601)
        self.assertEqual(self.said(), [])
        self.plan_says(12)
        reader.switch_off(self.dirs)
        self.assertEqual(self.said(), [])
        reader.switch_on(self.dirs, ["User Name"])
        pairing.settings_file(self.dirs).unlink()
        with self.assertNoLogs("jobos.icon"):
            self.assertEqual(self.said(), [])

    def test_a_name_of_the_job_that_is_long_leaves_the_end_of_the_title(self):
        """Windows takes 63 characters for a title."""
        self.known = pairing.Pairing(server=case.HERE, client="c_0123456789ab", token="a-token",
                                     job={"slug": "a" * 63, "name": "Acme Ltd"})
        pairing.save(self.dirs, self.known)
        self.plan_says(*range(10))
        [(title, _text)] = self.said()
        self.assertRegex(title, r"\Aa+…: 10 replies are ready\Z")
        self.assertLessEqual(len(title), 63)
        self.assertGreater(len(title), 55)


class AQuestion(Case):
    """The agent that works the tasks of the job asks the person something about one of them."""

    ASKS = "acme: your agent asks you something"

    def test_it_is_a_notice_of_its_own_and_said_once(self):
        self.plan_says(asks=[12], what=WORDS[1])
        self.assertEqual(self.said(300), [(self.ASKS, "Task 12")])
        self.plan_says(asks=[13, 14])
        self.assertEqual(self.said(300), [("acme: your agent asks you 2 things",
                                           "Tasks 13 and 14")])

    def test_a_reply_and_a_question_in_one_plan_are_two(self):
        self.plan_says(12, asks=[13])
        self.assertEqual(self.said(300), [(READY, "Task 12"), (self.ASKS, "Task 13")])

    def test_it_waits_until_somebody_sees_it_and_an_icon_that_starts_anew_says_it(self):
        self.locked = True
        self.plan_says(asks=[12])
        self.assertEqual(self.said(), [])
        self.plan_says(13, asks=[14])
        self.assertEqual(self.said(), [])
        self.icon = icon.Icon(self.dirs, self.face)
        self.locked = False
        self.assertEqual(self.said(300), [(READY, "Task 13"), (
            "acme: your agent asks you 2 things", "Tasks 12 and 14")])
        self.icon = icon.Icon(self.dirs, self.face)
        self.assertEqual(self.said(300), [])

    def test_a_name_of_the_job_that_is_long_leaves_the_end_of_the_title(self):
        self.known = pairing.Pairing(server=case.HERE, client="c_0123456789ab", token="a-token",
                                     job={"slug": "a" * 63, "name": "Acme Ltd"})
        pairing.save(self.dirs, self.known)
        for number, asks in enumerate(([1], [*range(100, 200)])):
            self.plan_says(asks=asks)
            [(title, _text)] = self.said()
            self.assertRegex(title, (r"\Aa+…: your agent asks you something\Z",
                                     r"\Aa+…: your agent asks you 100 things\Z")[number])
            self.assertLessEqual(len(title), 63)

    def test_what_it_kept_can_be_damaged(self):
        path = files.private_dir(self.dirs.state / "front") / icon.SAID
        for asks in ("12", "{}", "null"):
            with self.subTest(asks), self.assertNoLogs("jobos.icon"):
                path.write_text('{"client": "c_0123456789ab", "plan": [], "waits": [], "asks": '
                                f"{asks}}}", encoding="utf-8")
                self.icon = icon.Icon(self.dirs, self.face)
                self.plan_says(asks=[12])
                self.assertEqual(self.said(), [(self.ASKS, "Task 12")])


class WhatWaits(Case):
    """The server names a reply once. A notification that comes while nobody is there is gone by the
    time they are back, and Windows shows none at all then."""

    def test_what_becomes_ready_while_nobody_would_see_it_is_one_notice_later(self):
        for number, (self.of, what, hides, shows) in enumerate((
                ("linux", "locked", True, False), ("win32", "locked", True, False),
                ("darwin", "locked", True, False), ("linux", "age", 600.0, 599.0),
                ("win32", "filled", True, False))):
            with self.subTest(self.of, what=what):
                self.face.notifications = "allowed"
                whose = self.face if what == "age" else self
                first = 10 * number
                setattr(whose, what, hides)
                self.plan_says(first)
                self.assertEqual(self.said(), [])
                self.plan_says(first + 1)
                self.assertEqual(self.said(), [])
                self.plan_says()
                self.assertEqual(self.said(), [])
                setattr(whose, what, shows)
                self.plan_says()
                self.assertEqual(self.said(watch.LOOK_SECONDS), [
                    ("acme: 2 replies are ready", f"Tasks {first} and {first + 1}")])
                self.assertEqual(self.said(), [])

    def test_an_icon_that_starts_anew_says_what_still_waits(self):
        self.locked = True
        self.plan_says(12)
        self.said()
        self.icon = icon.Icon(self.dirs, self.face)
        self.assertEqual(self.said(), [])
        self.locked = False
        self.plan_says(13)
        self.assertEqual(self.said(), [("acme: 2 replies are ready", "Tasks 12 and 13")])
        self.icon = icon.Icon(self.dirs, self.face)
        self.assertEqual(self.said(), [])

    def test_it_waits_as_well_until_the_number_of_the_tasks_counts(self):
        """Behind a night the last plan is an old one, until the reader has asked for another."""
        self.locked = True
        self.plan_says(12)
        self.said()
        self.locked = False
        self.plan_says(ago=601)
        self.assertEqual(self.said(), [])
        self.plan_says(front=0)
        self.assertEqual(self.said(), [], "nothing is theirs to do")
        self.plan_says()
        reader.switch_off(self.dirs)
        self.assertEqual(self.said(), [])
        reader.switch_on(self.dirs, ["User Name"])
        self.assertEqual(self.said(), [(READY, "Task 12")])

    def test_a_night_of_waiting_writes_nothing(self):
        self.locked = True
        self.plan_says(12)
        with mock.patch.object(icon.files, "write_json", wraps=files.write_json) as writes:
            self.said(3600)
        of_the_replies = [call for call in writes.call_args_list
                          if call.args[0].name == icon.SAID]
        self.assertEqual(len(of_the_replies), 1)


class ThePage(Case):
    def test_the_guide_has_the_words_of_the_notices(self):
        text = (Path(__file__).resolve().parent.parent / "docs" / "icon.md").read_text("utf-8")
        there = text.partition("\n## When a reply is ready\n")[2].partition("\n## ")[0]
        self.plan_says(12)
        [(title, line)] = self.said()
        self.assertIn(f"\n```\n{title}\n{line}\n```\n", there)
        for more in ({"say": (13, 14, 15)}, {"asks": [16]}):
            self.plan_says(*more.pop("say", ()), **more)
            [(title, line)] = self.said()
            self.assertIn(f"\"{title}\"", " ".join(there.split()))


class WhereNothingIsShown(Case):
    def test_until_macos_allows_it_nothing_is_said_and_nothing_fails(self):
        self.of = "darwin"
        for state in (None, "unasked", "asked", "refused"):
            with self.subTest(state), self.assertNoLogs("jobos.icon"):
                self.face.notifications = state
                self.plan_says(12)
                self.assertEqual(self.said(), [])
        self.face.notifications = "allowed"
        self.assertEqual(self.said(), [(READY, "Task 12")])

    def test_the_other_systems_ask_nobody(self):
        for number, self.of in enumerate(("linux", "win32")):
            with self.subTest(self.of):
                self.plan_says(number)
                self.assertEqual(self.said(), [(READY, f"Task {number}")])

    def test_windows_shows_it_later_and_the_watch_is_not_told_that_its_word_was_refused(self):
        self.of, self.face.refuses = "win32", True
        with mock.patch.object(watch.Watch, "take_back") as back:
            self.plan_says(12)
            self.assertEqual(self.said(), [(READY, "Task 12")])
            self.assertEqual((self.face.kept, back.call_count), ([READY], 0))
            self.word = watch.Word("JobOS is not recording", "Nothing.")
            self.plan_says(13)
            self.assertEqual(self.said(watch.LOOK_SECONDS), [self.word, (READY, "Task 13")])
            self.assertEqual(back.call_count, 1)


class WhatItKeeps(Case):
    def kept(self):
        return files.read_json(self.dirs.state / "front" / icon.SAID)

    def test_it_keeps_numbers_alone(self):
        self.plan_says(12, 13, detail=" ".join(WORDS))
        self.said()
        self.plan_says(14)
        self.said()
        self.assertEqual({**self.kept(), "plan": self.kept()["plan"][1:]},
                         {"client": "c_0123456789ab", "plan": [14], "waits": []})
        self.locked = True
        for number in (15, 16, 15):
            self.plan_says(number)
            self.said()
        self.assertEqual((self.kept()["plan"][1:], self.kept()["waits"]), ([15], [15, 16]))

    def test_a_plan_with_very_many_is_said_once_as_well(self):
        """As the first one after a month without a reader can be."""
        self.plan_says(*range(1, 5001))
        self.assertEqual(self.said(), [("acme: 5000 replies are ready",
                                        "Tasks 1, 2 and 4998 more")])

    def test_the_tasks_of_another_pairing_have_their_own_numbers(self):
        self.plan_says(12)
        self.said()
        pairing.save(self.dirs, pairing.Pairing(
            server=case.HERE, client="c_ba9876543210", token="a-token", job={"slug": "globex"}))
        self.plan_says(12)
        for made_anew in (False, True):
            with self.subTest(made_anew=made_anew):
                self.assertEqual(self.said(), [] if made_anew else
                                 [("globex: a reply is ready", "Task 12")])
                self.icon = icon.Icon(self.dirs, self.face)

    def test_a_disk_that_is_full_ends_nothing_and_it_is_said_once(self):
        self.plan_says(12)
        with mock.patch.object(icon.files, "write_json", side_effect=OSError(28, "No space")), \
                self.assertNoLogs("jobos.icon"):
            self.assertEqual(self.said(300), [(READY, "Task 12")])

    def test_a_file_that_is_damaged_counts_as_none(self):
        path = files.private_dir(self.dirs.state / "front") / icon.SAID
        for text in ("", "[]", "{", '{"client": "c_0123456789ab"}',
                     '{"client": "c_0123456789ab", "plan": 12, "waits": []}',
                     '{"client": "c_0123456789ab", "plan": [12], "waits": 12}',
                     '{"client": "c_0123456789ab", "plan": [12]}'):
            with self.subTest(text), self.assertNoLogs("jobos.icon"):
                path.write_text(text, encoding="utf-8")
                self.icon = icon.Icon(self.dirs, self.face)
                self.plan_says(12)
                self.assertEqual(self.said(), [(READY, "Task 12")])
                self.assertEqual(self.kept()["plan"][1:], [12])

    def test_a_fault_ends_nothing(self):
        def fault(*words):
            raise KeyError("a fault")

        self.plan_says(12)
        with mock.patch.object(reader, "yours", fault), \
                self.assertLogs("jobos.icon", logging.ERROR) as logged:
            self.assertEqual(self.said(), [])
        self.assertEqual(len(logged.output), 1)
        self.assertEqual(self.said(), [(READY, "Task 12")])

    def test_whoever_removes_jobos_knows_its_file(self):
        self.plan_says(12)
        self.said()
        found = {Path(entry.path).name: entry.what for entry in own_files.walk(self.dirs)}
        self.assertEqual(found[icon.SAID], own_files.Class.WORKING)


if __name__ == "__main__":
    unittest.main()
