"""The judge of the pictures by itself: its rule, its looks, its list and what it says.

Its two threads run in the tests of their own at the end. In the others nothing happens but what
the test does, on a clock that the test moves.
"""

import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos.client.recorder import front, shared

SCREEN = 640, 480


def window(app, *, name=None, title="", box=(100, 100, 200, 200), solid=True, ahead=False):
    return front.Window(app, app.title() if name is None else name, title, box, solid, ahead)


FOX = {"fox.exe": {"ends": ["Fox (Private)"], "first": ["", "Fox"]}}
ORDINARY, PRIVATE = "Shelves - Fox", "Shelves - Fox (Private)"


def fox(number, title="Fox", *, box=(100, 100, 200, 200), new=True, ahead=True):
    """A window of a browser. By its first title nobody knows whether it is a private one."""
    return front.Window("fox.exe", "Fox", title, box, False, ahead, new=new, number=number)


class Case(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name) / "state" / "front"
        self.directory.mkdir(parents=True)
        self.now, self.windows, self.looks = 1000.0, [], 0
        self.list("vault.exe")

    def list(self, *apps, titles=(), **more):
        (self.directory / "list.json").write_text(json.dumps(
            {"apps": apps, "titles": titles, "keep_titles": True, **more}), encoding="utf-8")

    def look(self):
        self.looks += 1
        if isinstance(self.windows, Exception):
            raise self.windows
        return self.windows

    def judge(self, screens=((0, 0, *SCREEN),), gone_seconds=0.5, **more):
        """A judge whose threads do nothing."""
        with mock.patch.object(front.threading, "Thread"):
            return front.Judge(self.look, screens, self.directory, lambda: self.now,
                               gone_seconds=gone_seconds, **more)

    def said(self):
        return json.loads((self.directory / "now.json").read_text(encoding="utf-8"))

    def clears(self, judge):
        """The windows that are there go, and a minute passes behind the look that finds none."""
        self.windows = []
        judge.see()
        self.now += 60


class Rule(Case):
    def test_a_picture_is_written_while_nothing_of_the_list_can_be_seen(self):
        self.windows = [window("editor.exe"), window("browser.exe", ahead=True)]
        judge = self.judge()
        self.assertTrue(judge.allows(self.now))
        self.assertTrue(judge.allows(self.now - 3600))      # one that is written again

    def test_a_window_of_the_list_holds_back_every_picture_that_was_taken_until_then(self):
        judge = self.judge()
        self.assertTrue(judge.allows(self.now))
        self.windows = [window("Vault.exe")]
        self.assertFalse(judge.allows(self.now))
        self.assertFalse(judge.allows(self.now - 10))

    def test_a_picture_that_arrives_during_a_look_waits_for_one_that_begins_after_it(self):
        """An answer tells what was so when it was asked for, and GNOME's extension takes up to half
        a second for one. A window that opens meanwhile is in the picture and not in the answer."""
        asked, answered = threading.Event(), threading.Event()

        def slow():
            there = list(self.windows)
            asked.set()
            answered.wait(10)
            return there
        judge = self.judge()
        judge.look = slow
        looking = threading.Thread(target=judge.see)
        looking.start()
        self.assertTrue(asked.wait(10))
        self.windows, judge.look = [window("vault.exe")], self.look
        threading.Timer(0.2, answered.set).start()
        self.assertFalse(judge.allows(self.now))
        looking.join(10)
        self.assertEqual(self.looks, 1)         # a second one, by itself

    def test_a_look_that_costs_something_is_told_by_which_windows_a_picture_goes(self):
        """Those that can be left out, whatever is in front of them, and no others."""
        self.list("vault.exe", titles=["Payroll"], private=FOX)
        given = []
        judge = self.judge(closer=True)
        judge.look = lambda *concerns: given.append(concerns) or self.look()
        self.windows = [window("mail.exe", title="Payroll"), window("mail.exe", title="Lunch"),
                        window("editor.exe"), window("vault.exe"), fox(1), fox(2, ORDINARY),
                        fox(3, PRIVATE), fox(4, new=False)]
        judge.see()
        [[concerns]] = given
        self.assertEqual([concerns(one) for one in self.windows],
                         [True, True, False, True, True, False, True, False])
        self.windows = [window("mail.exe", title="Lunch"), window("vault.exe")]
        judge.see()
        self.now += front.TITLE_SECONDS     # for so long the words count that were in a title
        judge.see()
        self.assertEqual([concerns(one) for one in self.windows], [False, True])

    def test_after_the_window_a_picture_has_to_be_taken_half_a_second_later(self):
        """However long ago the window has gone when the picture arrives."""
        judge = self.judge()
        self.windows = [window("vault.exe")]
        judge.allows(self.now)
        self.windows = []
        judge.see()
        gone_at = self.now
        for _ in range(7):
            self.now += 1
            judge.see()
        for later, allowed in ((-1, False), (0, False), (0.4375, False), (0.5, True), (3, True)):
            self.assertIs(judge.allows(gone_at + later), allowed, later)

    def test_it_is_there_until_the_first_look_that_does_not_have_it(self):
        """A busy computer can leave this program without a turn for more than a second. Nobody
        knows when the window went meanwhile, and until then every picture shows it whole."""
        for gone in (0.5, 1.25):
            for passes in (0.125, gone + 0.125, front.MISSED_SECONDS - 0.125):
                with self.subTest(gone=gone, passes=passes):
                    judge = self.judge(gone_seconds=gone)
                    self.now, self.windows = self.now + 60, [window("vault.exe")]
                    self.assertFalse(judge.allows(self.now))
                    self.now, self.windows = self.now + passes, []
                    for later in (-passes, -0.0625, 0, gone - 0.0625):
                        self.assertFalse(judge.allows(self.now + later), later)
                    self.assertFalse(judge.gone())
                    self.assertTrue(judge.allows(self.now + gone))
                    # And from the first one on: no later look that has nothing begins it anew.
                    self.now += gone
                    self.assertTrue(judge.allows(self.now))
                    self.assertTrue(judge.gone())

    def test_a_look_that_fails_in_between_begins_it_anew(self):
        """It cannot tell whether the window is still there, so the first one after it counts."""
        judge, self.windows = self.judge(), [window("vault.exe")]
        judge.see()
        for passes, there in ((0.75, OSError("no answer")), (0.75, [])):
            self.now, self.windows = self.now + passes, there
            self.assertFalse(judge.allows(self.now))
        self.assertFalse(judge.allows(self.now + 0.4375))
        self.assertTrue(judge.allows(self.now + 0.5))

    def test_each_system_says_for_how_long_its_pictures_can_show_a_window_that_has_gone(self):
        for seconds in (0.25, 0.5, 1.25):
            judge = self.judge(gone_seconds=seconds)
            self.windows = [window("vault.exe")]
            judge.allows(self.now)
            self.windows = []
            judge.see()
            gone_at = self.now
            for later, over in ((seconds - 0.0625, False), (seconds, True)):
                self.now = gone_at + later
                self.assertEqual((judge.allows(self.now), judge.gone(), judge.wait()),
                                 (over, over, shared.REPEAT_SECONDS if over else 0.1),
                                 (seconds, later))

    def test_no_system_can_forget_to_say_it(self):
        with self.assertRaisesRegex(TypeError, "gone_seconds"):
            front.Judge(self.look, [(0, 0, *SCREEN)], self.directory)

    def test_it_has_gone_half_a_second_after_the_first_look_that_did_not_see_it(self):
        judge = self.judge()
        self.assertTrue(judge.gone())
        self.windows = [window("vault.exe")]
        judge.allows(self.now)
        self.windows = []
        self.now += 0.25
        judge.allows(self.now)
        for passes, gone in ((0.375, False), (0.125, True)):
            self.now += passes
            self.assertIs(judge.gone(), gone)

    def test_the_feeder_waits_as_ever_and_a_tenth_of_a_second_while_something_is_left_out(self):
        judge = self.judge()
        self.assertEqual(judge.wait(), shared.REPEAT_SECONDS)
        self.windows = [window("vault.exe")]
        judge.allows(self.now)
        self.windows = []
        for passed, waits in ((0, 0.1), (0.25, 0.1), (0.25, shared.REPEAT_SECONDS)):
            self.now += passed
            self.assertEqual(judge.wait(), waits)

    def test_every_case_of_the_table_has_its_answer(self):
        """The table that the helper application of a Mac is held against as well."""
        table = json.loads(Path(__file__).with_name("front_cases.json").read_text("utf-8"))
        self.assertGreater(len(table), 10)
        for case in table:
            with self.subTest(case["case"]):
                self.windows = [front.Window(**{**one, "box": tuple(one["box"])})
                                for one in case["windows"]]
                self.list(*case["list"]["apps"], **{name: value for name, value in
                                                    case["list"].items() if name != "apps"})
                judge = self.judge([(0, 0, *case["screen"])])
                judge.see()
                names = [front.called(self.windows[place], case["list"])
                         for place in case["left_out"]]
                self.assertEqual(judge.told()["left_out"], list(dict.fromkeys(names)))
                self.assertIs(judge.allows(self.now), not names)

    def test_a_window_that_cannot_be_seen_is_none(self):
        whole = window("browser.exe", box=(0, 0, *SCREEN))
        judge = self.judge()
        for windows, allowed in (
                ([whole, window("vault.exe")], True),                           # wholly covered
                ([window("browser.exe", box=(0, 0, 639, 480)),
                  window("vault.exe", box=(0, 0, *SCREEN))], False),            # but for a column
                ([window("glass.exe", box=(0, 0, *SCREEN), solid=False),
                  window("vault.exe")], False),                                 # it shows through
                ([window("vault.exe", box=(640, 0, 300, 300))], True)):         # beside the screen
            self.clears(judge)
            self.windows = windows
            self.assertIs(judge.allows(self.now), allowed, windows)

    def test_an_application_is_compared_without_regard_to_case_and_whole(self):
        for listed in ("vault.exe", "Vault.Exe"):
            self.list(listed)
            judge = self.judge()
            for app, allowed in (("VAULT.EXE", False), ("vault.exe", False),
                                 ("vault.exe.exe", True), ("my vault.exe", True)):
                self.clears(judge)
                self.windows = [window(app)]
                self.assertIs(judge.allows(self.now), allowed, (listed, app))

    def test_a_word_of_a_title_leaves_out_a_window_of_any_application(self):
        self.list("vault.exe", titles=["Example bank", ""])
        judge = self.judge()
        for title, allowed in (("Accounts - EXAMPLE Bank - Browser", False), ("Bank", True),
                               ("Example\u00a0Bank", False), ("", True)):
            self.clears(judge)
            self.windows = [window("browser.exe", title=title)]
            self.assertIs(judge.allows(self.now), allowed, title)


class AfterTheWords(Case):
    """A window that was left out for its title, once the words have gone from there. A browser can
    show the old page for as long as the next one of the site takes, with the address of that one in
    the title."""

    BANK = "Example Bank - Accounts - Browser"
    NEXT = "127.0.0.1/payments - Browser"

    def setUp(self):
        super().setUp()
        self.list("vault.exe", titles=["example bank"])

    def after(self, seconds, *windows, judge):
        """Whether a picture that is taken now may be written, so long after the last look."""
        self.now += seconds
        self.windows = [*windows]
        return judge.allows(self.now)

    def test_it_stays_left_out_for_two_seconds(self):
        """In all, whatever a system draws of a window that has gone."""
        for gone in (0.5, 1.25):
            judge = self.judge(gone_seconds=gone)
            page = window("browser.exe", title=self.NEXT)
            self.assertFalse(self.after(60, window("browser.exe", title=self.BANK), judge=judge))
            for seconds in (0.125, 0.75, 0.75, 0.4375):
                self.assertFalse(self.after(seconds, page, judge=judge), (gone, seconds))
            self.assertTrue(self.after(0.0625, page, judge=judge), gone)
            self.assertEqual(judge.told()["left_out"], [])

    def test_the_words_are_there_until_the_first_look_without_them(self):
        """The old page can be in a picture for as long after the change of the title, whenever that
        was between two looks."""
        page = window("browser.exe", title=self.NEXT)
        for passes in (0.125, 1.875, front.TITLE_SECONDS + 0.5):
            judge = self.judge()
            self.assertFalse(self.after(60, window("browser.exe", title=self.BANK), judge=judge))
            self.assertFalse(self.after(passes, page, judge=judge), passes)
            self.assertFalse(self.after(1.875, page, judge=judge), passes)
            self.assertTrue(self.after(0.125, page, judge=judge), passes)

    def test_the_words_of_the_next_page_come_before_that_is_over(self):
        judge, bank = self.judge(), window("browser.exe", title=self.BANK)
        page = window("browser.exe", title=self.NEXT)
        for seconds, there in ((60, bank), (1.9, page), (0.05, bank), (1.9, page), (0.05, bank)):
            self.assertFalse(self.after(seconds, there, judge=judge))

    def test_what_a_person_reads_and_the_log_do_not_change_meanwhile(self):
        judge = self.judge()
        judge.log = mock.Mock()
        for title in (self.BANK, self.NEXT):
            self.after(1, window("Browser.exe", name="Browser", title=title, ahead=True),
                       judge=judge)
            self.assertEqual(judge.told()["left_out"], ["Browser (by its title)"])
            self.assertIs(judge.log.look.call_args[0][1], front.front_log.LEFT_OUT)

    def test_a_window_that_has_gone_itself_is_waited_for_as_ever(self):
        judge, editor = self.judge(), window("editor.exe", title=self.NEXT)
        self.assertFalse(self.after(60, window("browser.exe", title=self.BANK), judge=judge))
        for seconds in (0.125, 0.4375):
            self.assertFalse(self.after(seconds, editor, judge=judge))
        self.assertTrue(self.after(0.0625, editor, judge=judge))

    def test_one_that_the_words_do_not_catch_in_sight_leaves_nothing_behind(self):
        """Wholly covered it was in no picture, so the one before it is not left out for it."""
        judge, page = self.judge(), window("browser.exe", title="News", box=(0, 0, *SCREEN))
        covered = window("browser.exe", title=self.BANK)
        for windows in ((page, covered), (page,)):
            self.assertTrue(self.after(1, *windows, judge=judge))

    def test_an_application_of_the_list_is_not_concerned(self):
        judge = self.judge()
        self.assertFalse(self.after(60, window("vault.exe", title="Notes"), judge=judge))
        self.list("other.exe", titles=["example bank"])
        judge.read_list()
        self.assertFalse(self.after(0, window("vault.exe", title="Notes"), judge=judge))
        self.assertTrue(self.after(0.5, window("vault.exe", title="Notes"), judge=judge))

    def test_while_no_words_are_on_the_list_a_look_reads_the_clock_once(self):
        """What the feeder counts by the same clock, as the sleep of the computer, goes on as it did
        before there was this rule."""
        self.list("vault.exe")
        judge = self.judge()
        judge.clock = mock.Mock(return_value=self.now)
        for app in ("vault.exe", "browser.exe"):
            self.windows = [window(app, title=self.BANK)]
            judge.clock.reset_mock()
            judge.see()
            self.assertEqual(judge.clock.call_count, 1, app)

    def test_words_that_are_taken_off_the_list_count_no_longer(self):
        judge, page = self.judge(), window("browser.exe", title=self.BANK)
        self.assertFalse(self.after(60, page, judge=judge))
        self.list("vault.exe")
        judge.read_list()
        self.assertFalse(self.after(0, page, judge=judge))
        self.assertTrue(self.after(0.5, page, judge=judge))


class Missed(Case):
    def test_a_time_without_a_look_is_told_until_a_picture_is_taken_after_it(self):
        judge, began = self.judge(), self.now
        for passes, missed in ((2.0, False), (2.0, False), (2.1, True)):
            self.now += passes
            self.assertEqual(judge.missed(began), missed, "before the next look")
            judge.see()
            self.assertEqual(judge.missed(began), missed, "and after it")
        self.assertTrue(judge.missed(self.now - 0.1))
        self.assertFalse(judge.missed(self.now))
        self.now += 1
        judge.see()
        self.assertTrue(judge.missed(began))

    def test_a_picture_of_a_program_from_before_it_is_not_allowed(self):
        """Also where the look that is made for this picture is the first one after that time."""
        judge, began = self.judge(), self.now
        self.now += 2.1
        self.assertFalse(judge.allows(began))
        self.assertTrue(judge.allows(self.now))
        self.list(private={})
        judge, began = self.judge(), self.now
        self.now += 60
        self.assertTrue(judge.allows(began), "with nothing to leave out")

    def test_it_is_told_once(self):
        """A program that is started then is not started anew for the same time."""
        judge, began = self.judge(), self.now
        self.now += 2.1
        self.assertTrue(judge.missed(began))
        started = self.now
        self.now += 0.1
        judge.see()
        self.assertFalse(judge.missed(started))

    def test_a_look_that_comes_first_notes_it_as_well(self):
        judge, began = self.judge(), self.now
        self.now += 2.1
        judge.see()
        self.now += 1
        self.assertTrue(judge.missed(began))

    def test_with_nothing_to_leave_out_nothing_is_missed(self):
        self.list(private={})
        judge, began = self.judge(), self.now
        self.now += 60
        self.assertFalse(judge.missed(began))
        judge.see()
        self.assertFalse(judge.missed(began))


class WithoutAWord(Case):
    """A new window of a browser that has gone before it said whether it is a private one."""

    def setUp(self):
        super().setUp()
        self.list("vault.exe", private=FOX)
        self.windows = [fox(1)]
        self.it, self.began = self.judge(), self.now
        self.it.log = mock.Mock()

    def after(self, seconds, *windows):
        """What the feeder is told so much later, when these windows are there, of a picture that
        was taken at the beginning: whether it may be written, whether it waits, and whether its
        program is to be started anew."""
        self.now, self.windows = self.now + seconds, list(windows)
        return self.it.allows(self.began), self.it.holds(), self.it.missed(self.began)

    WAITS, WRITTEN, ANEW = (True, True, False), (True, False, False), (False, False, True)

    def test_what_was_taken_until_half_a_second_after_it_waits_and_is_never_written(self):
        editor = window("editor.exe", ahead=True)
        self.assertEqual(self.after(0, fox(1), editor), self.WAITS)
        for seconds in (0.125, 0.375):
            self.assertEqual(self.after(seconds, editor), self.WAITS)
            self.assertEqual(self.it.wait(), front.LOOK_SECONDS)
        self.assertEqual(self.after(0.125, editor), self.ANEW)
        self.assertEqual(self.it.wait(), shared.REPEAT_SECONDS)
        self.assertFalse(self.it.plain, "no plain picture takes its place")
        self.assertEqual(self.it.told()["left_out"], [])
        self.began = self.now       # the program is started anew
        for seconds in (0, 0.125, 1.5):
            self.assertEqual(self.after(seconds, editor), self.WRITTEN)

    def test_it_is_there_until_the_first_look_that_does_not_have_it(self):
        """Also where that one comes late: the window can have gone right before it."""
        self.assertEqual(self.after(0, fox(1)), self.WAITS)
        self.assertEqual(self.after(0.75), self.WAITS)
        gone_at = self.now
        self.assertEqual(self.after(0.375), self.WAITS)
        self.assertEqual(self.after(0.125), self.ANEW)
        self.assertFalse(self.it.allows(gone_at + 0.4375), "a picture of its fading")
        self.assertTrue(self.it.allows(gone_at + 0.5))

    def test_the_log_waits_until_it_has_gone_and_no_longer(self):
        """Also where another window is in front of it."""
        editor = window("editor.exe", title="a.txt", box=(0, 0, 90, 90), ahead=True)
        self.after(0, editor, fox(1, ahead=False))
        self.assertEqual(self.it.log.look.call_args_list, [])
        self.after(0.125, editor)
        self.assertEqual([call.args[1] for call in self.it.log.look.call_args_list],
                         [("editor.exe", "Editor.Exe", "a.txt")])

    def test_each_of_two_new_windows_counts_by_itself(self):
        """The one that stays says that it is an ordinary one, and that is no word of the other."""
        for stays, goes in ((1, 2), (2, 1)):
            with self.subTest(goes=goes):
                self.it, self.began = self.judge(), self.now
                self.assertEqual(self.after(0, fox(1), fox(2)), self.WAITS)
                self.assertEqual(self.after(0.125, fox(stays)), self.WAITS)
                self.assertEqual(self.after(0.125, fox(stays, ORDINARY)), self.WAITS)
                self.assertEqual(self.after(0.25, fox(stays, ORDINARY)), self.WAITS)
                self.assertEqual(self.after(0.125, fox(stays, ORDINARY)), self.ANEW)

    def test_one_that_goes_while_another_has_yet_to_say_it(self):
        """The program is started anew for the first one, and the pictures wait for the other."""
        self.after(0, fox(1), fox(2))
        self.after(0.125, fox(2))
        self.assertEqual(self.after(0.5, fox(2)), (False, True, True))
        self.began = self.now
        self.assertEqual(self.after(0.125, fox(2)), self.WAITS)
        self.assertEqual(self.after(0.125, fox(2, ORDINARY)), self.WRITTEN)

    def test_an_ordinary_one_holds_nothing_back_from_the_moment_at_which_it_says_so(self):
        """Also where the next look comes late, and where it closes right after that."""
        for seconds in (0.125, 0.75):
            with self.subTest(seconds):
                self.it, self.began = self.judge(), self.now
                self.assertEqual(self.after(0, fox(1)), self.WAITS)
                self.assertEqual(self.after(seconds, fox(1, ORDINARY)), self.WRITTEN)
                self.assertEqual(self.after(0.125), self.WRITTEN)
                self.assertEqual(self.after(0.5), self.WRITTEN)

    def test_one_that_has_said_nothing_for_a_second_counts_as_an_ordinary_one(self):
        self.after(0, fox(1))
        self.assertEqual(self.after(1, fox(1, new=False)), self.WRITTEN)
        self.assertEqual(self.after(0.125), self.WRITTEN)

    def test_one_that_was_in_no_picture_holds_nothing_back(self):
        """It is on a screen that is not recorded, or behind another window."""
        beside, over = fox(1, box=(1900, 100, 200, 200)), window("editor.exe")
        for there in ([beside], [over, fox(1)]):
            self.it, self.began = self.judge(), self.now
            self.assertEqual(self.after(0, *there), self.WRITTEN)
            self.assertEqual(self.after(0.125), self.WRITTEN)
            self.assertEqual(self.after(0.5), self.WRITTEN)

    def test_one_that_is_covered_before_it_has_said_anything_counts_from_then_on(self):
        """It is in the pictures until then, whatever it says or does behind the other window."""
        over = window("editor.exe")
        for then in ([over, fox(1)], [over, fox(1, PRIVATE)], [over]):
            with self.subTest(then):
                self.it, self.began = self.judge(), self.now
                self.assertEqual(self.after(0, fox(1)), self.WAITS)
                self.assertEqual(self.after(0.125, over, fox(1)), self.WAITS)
                self.assertEqual(self.after(0.375, *then), self.WAITS)
                self.assertEqual(self.after(0.125, *then), self.ANEW)
        self.it, self.began = self.judge(), self.now
        self.after(0, fox(1))
        self.after(0.125, over, fox(1))
        self.assertEqual(self.after(0.125, over, fox(1, ORDINARY)), self.WRITTEN)

    def test_a_private_one_that_stays_is_left_out_and_has_no_program_started_anew(self):
        """Plain pictures are written for as long as it is there, and the program is of no use."""
        self.assertEqual(self.after(0, fox(1)), self.WAITS)
        for _ in range(8):
            self.assertEqual(self.after(0.125, fox(1, PRIVATE)), (False, False, False))

    def test_a_window_with_two_names_is_one_window(self):
        """On X11 and on GNOME it has a row for each, and one alone has the name of the browser."""
        def rows(title):
            return [front.Window(app, "Fox", title, (100, 100, 200, 200), False, False, new=True,
                                 number=1) for app in ("Navigator", "fox.exe")]
        self.assertEqual(self.after(0, *rows("Fox")), self.WAITS)
        self.assertEqual(self.after(0.125, window("editor.exe"), *rows("Fox")), self.WAITS)
        self.assertEqual(self.after(0.125, *rows(ORDINARY)), self.WRITTEN)


class CannotTell(Case):
    def test_a_look_that_fails_counts_as_one_that_saw_something(self):
        judge = self.judge()
        self.assertTrue(judge.allows(self.now))
        for error in (OSError(5, "Access is denied"), ValueError("odd"), TypeError()):
            self.now += 60
            self.windows = error
            self.assertFalse(judge.allows(self.now), error)
            self.windows = []
            self.now += 1
            self.assertFalse(judge.allows(self.now + 0.4375))
            self.assertTrue(judge.allows(self.now + 0.5))

    def test_so_does_one_that_gives_something_else(self):
        judge = self.judge()
        self.windows = [("vault.exe", "a title")]
        self.assertFalse(judge.allows(self.now))

    def test_the_words_of_the_failure_are_said_after_ten_seconds(self):
        judge = self.judge()
        for error, words in ((OSError(5, "Access is denied"), "Access is denied"),
                             (ValueError("odd"), "odd"), (TypeError(), "TypeError")):
            self.windows, began = error, self.now
            judge.see()
            self.now += 9.9
            judge.see()
            self.assertEqual((judge.told()["error"], judge.told()["since"]), ("", None))
            self.now += 0.1
            with mock.patch.object(front.time, "time", return_value=5000.0):
                told = judge.told()
            self.assertEqual((told["error"], told["left_out"], told["how"]), (words, [], "plain"))
            self.assertAlmostEqual(told["since"], 5000 - (self.now - began), places=3)
            self.windows = []
            judge.see()                         # one that does not fail begins it anew
            self.assertEqual((judge.told()["error"], judge.told()["since"]), ("", None))

    def test_without_a_list_no_picture_is_written_and_it_is_said(self):
        for content in (None, "{not json", "[]", '{"apps": 3, "titles": []}', '{"apps": []}'):
            self.now += 60
            path = self.directory / "list.json"
            path.unlink(missing_ok=True)
            if content:
                path.write_text(content, encoding="utf-8")
            self.windows = [window("editor.exe")]
            judge = self.judge()
            self.assertFalse(judge.allows(self.now), content)
            self.now += 10
            judge.see()
            self.assertEqual(judge.told()["error"], f"the list {path} cannot be read")

    def test_a_list_that_is_damaged_later_leaves_the_last_one_in_force(self):
        judge = self.judge()
        for content in ("", "{not json"):
            (self.directory / "list.json").write_text(content, encoding="utf-8")
            judge.read_list()
            self.clears(judge)
            self.assertTrue(judge.allows(self.now))
            self.windows = [window("vault.exe")]
            self.assertFalse(judge.allows(self.now))
        (self.directory / "list.json").unlink()
        judge.read_list()
        self.assertFalse(judge.allows(self.now))

    def test_a_list_that_the_system_does_not_let_be_read_is_no_empty_one(self):
        with mock.patch.object(front.files, "read_json", side_effect=PermissionError(13, "no")):
            judge = self.judge()
        self.assertFalse(judge.allows(self.now))


class EmptyList(Case):
    def setUp(self):
        super().setUp()
        self.list(private={})

    def test_nobody_pays_for_a_look_with_a_picture(self):
        judge = self.judge()
        self.assertTrue(judge.allows(self.now))
        self.assertEqual(self.looks, 0)

    def test_a_look_that_fails_leaves_nothing_out(self):
        judge = self.judge()
        self.windows = OSError(5, "Access is denied")
        for _ in range(3):
            judge.see()
            self.assertTrue(judge.allows(self.now))
            self.now += 10
        self.assertEqual((judge.told()["error"], judge.wait()), ("", shared.REPEAT_SECONDS))

    def test_a_list_that_loses_its_last_entry_holds_back_what_was_taken_before(self):
        self.list("vault.exe")
        self.windows = [window("vault.exe")]
        judge = self.judge()
        self.assertFalse(judge.allows(self.now))
        self.list(private={})
        judge.read_list()
        self.assertFalse(judge.allows(self.now))
        self.assertTrue(judge.allows(self.now + 0.5))


class Said(Case):
    def test_what_is_so_now_with_the_times_of_the_wall_clock(self):
        judge = self.judge()
        self.windows = [window("vault.exe", name="Vault"), window("browser.exe", ahead=True),
                        window("vault.exe", name="Vault", box=(0, 0, 9, 9))]
        judge.see()
        self.now += 4
        judge.see()
        self.now += 0.25
        with mock.patch.object(front.time, "time", return_value=5000.0):
            told = judge.told()
        self.assertEqual(told, {
            "at": 5000.0, "front": {"app": "browser.exe", "name": "Browser.Exe"},
            "left_out": ["Vault"], "since": 4995.75, "seen": 4999.75, "how": "plain", "error": ""})

    def test_nothing_is_left_out(self):
        judge = self.judge()
        self.windows = [window("browser.exe")]
        judge.see()
        told = judge.told()
        self.assertEqual({key: told[key] for key in told if key != "at"}, {
            "front": None, "left_out": [], "since": None, "seen": None, "how": "plain",
            "error": ""})

    def test_an_application_without_a_name_is_named_by_what_the_system_calls_it(self):
        judge = self.judge()
        self.windows = [window("vault.exe", name="")]
        judge.see()
        self.assertEqual(judge.told()["left_out"], ["vault.exe"])

    def test_since_is_when_the_present_stretch_began(self):
        judge = self.judge()
        for windows, since in (([window("vault.exe")], 0), ([window("vault.exe")], 1), ([], None),
                               ([window("vault.exe")], 0)):
            self.windows = windows
            judge.see()
            with mock.patch.object(front.time, "time", return_value=5000.0):
                self.assertEqual(judge.told()["since"], since if since is None else 5000 - since)
            self.now += 1

    def test_the_last_window_stays_the_one_in_front_for_a_minute(self):
        judge = self.judge()
        self.windows = [window("browser.exe", ahead=True)]
        judge.see()
        self.windows = [window("browser.exe")]      # the task bar takes what is typed
        for passed, there in ((60, True), (0.1, False)):
            self.now += passed
            judge.see()
            self.assertIs(judge.told()["front"] is not None, there)

    def test_no_title_is_said(self):
        self.list("vault.exe", titles=["bank"])
        judge = self.judge()
        self.windows = [window("vault.exe", title="Bank of Examples", ahead=True)]
        judge.see()
        self.assertNotIn("examples", json.dumps(judge.told()).lower())


class TakenOver(Case):
    """A new feeder begins every few minutes on Windows and on X11, each with its own judge."""

    def left(self, **values):
        said = {"at": time.time(), "front": None, "left_out": [], "since": None, "seen": None,
                "how": "plain", "error": "", **values}
        (self.directory / "now.json").write_text(json.dumps(said), encoding="utf-8")

    def allowed(self, taken):
        return self.judge().allows(taken)

    def test_the_first_picture_beside_no_window_of_the_list_is_written(self):
        self.assertTrue(self.allowed(self.now))
        self.left()
        self.assertTrue(self.allowed(self.now))
        self.left(seen=time.time() - 60)
        self.assertTrue(self.allowed(self.now))

    def test_a_window_that_has_just_gone_counts_on_in_the_next_feeder(self):
        self.left(seen=time.time())
        judge = self.judge()
        self.assertFalse(judge.allows(self.now))
        self.assertFalse(judge.gone())
        self.assertTrue(judge.allows(self.now + 0.5))

    def test_one_that_was_there_when_the_feeder_was_ended_counts_as_seen(self):
        """Nobody has seen it go, and the whole file can be ten seconds old then."""
        for said in ({"left_out": ["Vault"]}, {"error": "Access is denied"}):
            self.left(at=time.time() - 9, seen=time.time() - 9, **said)
            self.assertFalse(self.allowed(self.now), said)
            self.left(at=time.time() - 3600, seen=time.time() - 3601, **said)
            self.assertTrue(self.allowed(self.now), said)

    def test_it_is_there_until_the_first_look_of_this_feeder(self):
        """That can come late, and the window can have gone right before it."""
        for said in ({"left_out": ["Vault"]}, {"error": "Access is denied"}):
            self.left(seen=time.time(), **said)
            judge = self.judge()
            self.now += 0.75
            self.assertFalse(judge.allows(self.now + 0.4375), said)
            self.assertTrue(judge.allows(self.now + 0.5), said)

    def test_a_clock_that_was_set_back_holds_the_film_for_half_a_second_and_no_longer(self):
        self.left(seen=time.time() + 3600)
        judge = self.judge()
        self.assertFalse(judge.allows(self.now))
        self.assertTrue(judge.allows(self.now + 0.5))

    def feeders(self, *lives):
        """One feeder after the other, each for so many seconds, and `then` what the last one says:
        the names, and for how many seconds the picture is plain by its account. A pair is how
        long a feeder lives and what stands there meanwhile, None for a time without a feeder."""
        for seconds, there in lives:
            if there is None:
                self.now += seconds
                continue
            self.windows, judge = there, self.judge()
            judge.see()
            self.now += seconds
            judge.see()
            told = judge.told()
            shared.save(self.directory / "now.json", told)
        return told["left_out"], None if told["since"] is None else round(
            told["at"] - told["since"], 3)

    def test_a_window_that_stands_there_all_the_time_has_one_beginning(self):
        """The person is told by it for how long no picture was recorded (`watch.Watch._window`)."""
        vault, other = [window("vault.exe", name="Vault")], [window("notes.exe")]
        self.enterContext(mock.patch.object(front.time, "time", lambda: 1773483300.0 + self.now))
        for lives, said in (
                (((300, vault), (300, vault), (300, vault), (60, vault)), (["Vault"], 960)),
                # The programs of the next file begin while those of the present one still run, or
                # some seconds after them.
                (((300, vault), (29, None), (60, vault)), (["Vault"], 389)),
                # It is a new time without a picture where one was recorded in between, and where
                # nobody can tell, as behind a lock.
                (((300, vault), (300, other), (60, vault)), (["Vault"], 60)),
                (((300, vault), (30, None), (60, vault)), (["Vault"], 60)),
                (((300, vault), (300, other)), ([], None))):
            with self.subTest(said=said, lives=[seconds for seconds, _ in lives]):
                (self.directory / "now.json").unlink(missing_ok=True)
                self.assertEqual(self.feeders(*lives), said)

    def test_until_its_first_look_what_the_feeder_before_said_of_the_windows_stands(self):
        """An empty list in between would be a picture that was recorded."""
        self.left(left_out=["Vault"], since=time.time() - 120)
        told = self.judge().told()
        self.assertEqual((told["left_out"], round(told["at"] - told["since"])), (["Vault"], 120))
        self.left(left_out=["Vault"], since=time.time() - 120, error="Access is denied")
        told = self.judge().told()
        self.assertEqual((told["left_out"], told["since"]), ([], None))

    def test_what_a_feeder_left_that_was_ended_in_a_write_goes(self):
        """It names the application in front. One that is at work beside this feeder keeps its
        file."""
        self.left()
        left, at_work = (self.directory / f"now.json.{name}.tmp"
                         for name in ("3tbaa9ux", "btvz_lb1"))
        for path, age in ((left, 120), (at_work, 1)):
            path.write_text("{}")
            os.utime(path, (time.time() - age,) * 2)
        self.judge()
        self.assertEqual((left.exists(), at_work.exists()), (False, True))
        self.assertTrue((self.directory / "now.json").exists())

    def test_a_beginning_that_is_not_told_or_still_to_come_is_the_first_look(self):
        self.windows = [window("vault.exe", name="Vault")]
        for since in (None, "yesterday", time.time() + 3600):
            with self.subTest(since):
                self.left(left_out=["Vault"], since=since)
                judge = self.judge()
                judge.see()
                told = judge.told()
                self.assertEqual(round(told["at"] - told["since"], 3), 0)

    def test_a_damaged_file_says_nothing(self):
        for content in ("", "[]", '{"seen": "yesterday", "left_out": [], "error": ""}',
                        '{"at": null, "left_out": ["Vault"], "seen": 3}'):
            (self.directory / "now.json").write_text(content, encoding="utf-8")
            self.assertTrue(self.allowed(self.now), content)


def until(true, seconds=30):
    """Wait for `true()`, for as long as a slow computer may take."""
    for _ in range(int(seconds / 0.02)):
        if true():
            return True
        time.sleep(0.02)
    return False


class Threads(Case):
    """The judge as a feeder has it, with its threads and the real clock."""

    def judge(self):
        judge = front.Judge(self.look, [(0, 0, *SCREEN)], self.directory, gone_seconds=0.5)
        self.addCleanup(judge.close)
        return judge

    def test_a_window_that_came_and_went_between_two_questions_is_known(self):
        judge = self.judge()
        self.assertTrue(judge.allows(time.monotonic()))
        before = time.monotonic()
        self.windows = [window("vault.exe")]
        self.assertTrue(until(lambda: judge.seen_at > before))
        self.windows = []
        self.assertFalse(judge.allows(before))

    def test_the_windows_are_looked_at_ten_times_a_second(self):
        waits = []
        judge = self.judge()
        real = judge.ended.wait
        with mock.patch.object(judge.ended, "wait",
                               side_effect=lambda seconds: waits.append(seconds) or real(seconds)):
            self.assertTrue(until(lambda: len(waits) > 3))
        self.assertEqual(set(waits), {0.1})

    def test_the_looks_go_on_while_a_file_cannot_be_written(self):
        """A disk that is slow, or a program that has the file open for a while on Windows."""
        held = threading.Event()
        self.addCleanup(held.set)
        with mock.patch.object(front.shared, "save", side_effect=lambda *_: held.wait(60)) as save:
            judge = self.judge()
            self.assertTrue(until(lambda: save.called))
            looks = self.looks
            self.assertTrue(until(lambda: self.looks > looks + 3))
            before = time.monotonic()
            self.windows = [window("vault.exe")]
            self.assertTrue(until(lambda: judge.seen_at > before))
            held.set()

    def test_no_two_threads_are_in_a_look_at_once(self):
        inside, most, guard = [0], [0], threading.Lock()

        def look():
            with guard:
                inside[0] += 1
                most[0] = max(most[0], inside[0])
            time.sleep(0.002)
            with guard:
                inside[0] -= 1
            return []
        self.look = look
        judge = self.judge()
        with mock.patch.object(front, "LOOK_SECONDS", 0):
            for _ in range(200):
                judge.allows(0.0)
        self.assertEqual(most, [1])

    def test_a_change_is_written_at_once_and_nothing_else_for_ten_seconds(self):
        written = []
        real = shared.save

        def save(path, value):
            written.append(value)
            real(path, value)
        with mock.patch.object(front.shared, "save", side_effect=save), \
                mock.patch.object(front, "LIST_SECONDS", 3600):     # nothing else wakes the writer
            judge = self.judge()
            self.assertTrue(until(lambda: written))
            self.windows = [window("vault.exe", name="Vault")]
            self.assertTrue(until(lambda: written[-1]["left_out"] == ["Vault"]))
            self.windows = [window("editor.exe", ahead=True)]
            self.assertTrue(until(lambda: written[-1]["left_out"] == []))
            self.assertTrue(until(lambda: written[-1]["front"]))
            count, looks = len(written), self.looks
            self.windows = [window("editor.exe", ahead=True), window("browser.exe")]
            self.assertTrue(until(lambda: self.looks > looks + 5))
            judge.changed.set()             # as each second, when it looks at the list
            self.assertTrue(until(lambda: not judge.changed.is_set()))
            self.assertTrue(until(lambda: self.looks > looks + 10))
            self.assertEqual(len(written), count)
            judge.close()
        self.assertEqual(self.said(), written[-1])
        # When the window was seen last is in the file for the next feeder.
        self.assertLessEqual(written[-1]["seen"], written[-1]["at"])
        self.assertGreater(written[-1]["seen"], written[-1]["at"] - 5)

    def test_it_is_written_every_ten_seconds_although_nothing_changes(self):
        with mock.patch.object(front, "SAY_SECONDS", 0.05), \
                mock.patch.object(front, "LIST_SECONDS", 0.02):
            self.judge()
            self.assertTrue(until((self.directory / "now.json").exists))
            first = self.said()["at"]
            self.assertTrue(until(lambda: front.files.patiently(self.said)["at"] > first))
        self.assertEqual((front.SAY_SECONDS, front.LIST_SECONDS), (10.0, 1.0))

    def test_a_write_that_fails_is_made_again(self):
        real, refused = shared.save, []

        def save(path, value):
            if len(refused) < 2:
                refused.append(value)
                raise PermissionError(13, "in use")
            real(path, value)
        with mock.patch.object(front, "LIST_SECONDS", 0.02), \
                mock.patch.object(front.shared, "save", side_effect=save):
            self.judge()
            self.assertTrue(until((self.directory / "now.json").exists))
        self.assertEqual(len(refused), 2)

    def test_a_change_of_the_list_counts_without_a_new_judge(self):
        self.windows = [window("chat.exe")]
        judge = self.judge()
        self.assertTrue(judge.allows(time.monotonic()))
        with mock.patch.object(front, "LIST_SECONDS", 0.02):
            (self.directory / "new.json").write_text(json.dumps(
                {"apps": ["vault.exe", "chat.exe"], "titles": []}), encoding="utf-8")
            os.replace(self.directory / "new.json", self.directory / "list.json")
            self.assertTrue(until(lambda: not judge.allows(time.monotonic())))

    def test_nothing_of_it_runs_once_it_is_closed(self):
        judge = self.judge()
        judge.close()
        self.assertEqual([thread.is_alive() for thread in judge.threads], [False, False])
        looks = self.looks
        time.sleep(0.25)
        self.assertEqual(self.looks, looks)

    def test_its_threads_end_with_the_program(self):
        judge = self.judge()
        self.assertEqual([thread.daemon for thread in judge.threads], [True, True])


if __name__ == "__main__":
    unittest.main()
