"""The film and the log of the windows while a browser opens a window: the pictures wait until it
has said whether the window is a private one, and no picture shows one that is."""

import dataclasses
import unittest
from unittest import mock

from jobos.client import front_log, leave_out
from jobos.client.recorder import front, shared
from tests import test_front_feeder as feeder
from tests import test_front_judge as judge_case

FOX = {"fox.exe": {"ends": ["Fox (Private)"], "first": ["", "Fox"]}}


def window(title, *, app="fox.exe", new=True, mark="", ahead=True):
    return front.Window(app, "Fox", title, (100, 100, 200, 200), True, ahead, mark, new)


class Between(front.Judge):
    """A judge whose other thread looks once more right after the feeder has read when something
    was seen last."""

    then = None

    @property
    def seen_at(self):
        was, then, self.then = self.last, self.then, None
        if then:
            then()
        return was

    @seen_at.setter
    def seen_at(self, moment):
        self.last = moment


class Waiting(judge_case.Case):
    """What the judge says of a look with such a window."""

    def setUp(self):
        super().setUp()
        self.list_private(FOX)
        self.windows = [window("Fox")]
        self.it = self.judge()
        self.it.log = mock.Mock()

    def list_private(self, private):
        (self.directory / "list.json").write_text(judge_case.json.dumps(
            {"apps": ["vault.exe"], "titles": [], "keep_titles": True, "private": private}))

    def asked(self):
        """Whether a picture may be written, whether it waits, how long the feeder waits for the
        next one, and what the log is told."""
        self.it.log.reset_mock()
        allowed = self.it.allows(self.now)
        told = [call.args[1] for call in self.it.log.look.call_args_list]
        return allowed, self.it.holds(), self.it.wait(), told

    def test_the_pictures_wait_and_the_log_with_them_until_the_browser_has_spoken(self):
        self.assertEqual(self.asked(), (True, True, 0.1, []))
        self.assertEqual(self.it.names, [], "nothing is left out yet")
        self.windows = [window("Shelves - Fox")]
        self.assertEqual(self.asked(), (True, False, shared.REPEAT_SECONDS,
                                        [("fox.exe", "Fox", "Shelves - Fox")]))

    def test_a_private_window_is_left_out_and_neither_its_name_nor_its_title_is_noted(self):
        self.windows = [window("Shelves - Fox (Private)")]
        self.assertEqual(self.asked(), (False, False, 0.1, [front_log.LEFT_OUT]))
        self.assertEqual(self.it.told()["left_out"], ["Fox (private)"])
        self.windows = [window("Fox", new=False, mark="Shelves - Fox (Private)")]
        self.assertEqual(self.asked(), (False, False, 0.1, [front_log.LEFT_OUT]))

    def test_the_answer_can_come_between_the_two_questions_of_the_feeder(self):
        """The other thread looks whenever it likes. A picture that was taken before that look can
        show the window, so it is not written."""
        self.windows = [window("Shelves - Fox", mark=None)]
        self.assertTrue(self.it.allows(self.now))
        self.windows = [window("Shelves - Fox", mark="Shelves - Fox (Private)")]
        self.it.see()
        self.assertTrue(self.it.holds())
        self.assertEqual(self.asked()[:2], (False, False), "the next question is about both")

    def test_it_can_come_inside_the_first_of_them(self):
        """Between the two things that the judge reads for its answer."""
        with mock.patch.object(front, "Judge", Between):
            self.it = self.judge()
        self.windows = [window("Shelves - Fox", mark=None)]
        self.it.see()

        def answers():
            self.windows = [window("Shelves - Fox", mark="Shelves - Fox (Private)")]
            Between.see(self.it)
        self.it.then = answers
        with mock.patch.object(self.it, "see"):     # the feeder's own look was the one above
            self.assertEqual((self.it.allows(self.now), self.it.holds()), (True, True))
        self.assertEqual(self.it.names, ["Fox (private)"], "the other thread knows by now")

    def test_after_a_second_the_window_counts_as_an_ordinary_one(self):
        self.windows = [window("Fox", new=False, mark=None)]
        self.assertEqual(self.asked()[:3], (True, False, shared.REPEAT_SECONDS))

    def test_where_something_else_is_left_out_that_goes_first(self):
        self.windows = [window("Fox"), front.Window("vault.exe", "Vault", "", (400, 100, 200, 200),
                                                    True, False)]
        self.assertEqual(self.asked(), (False, True, 0.1, [front_log.LEFT_OUT]))

    def test_a_look_that_fails_holds_nothing(self):
        self.asked()
        self.windows = OSError("no list")
        self.assertEqual(self.asked()[:2], (False, False))

    def test_nothing_is_noted_of_a_new_window_in_front_on_a_screen_that_is_not_recorded(self):
        """The film goes on beside it, and the first title of a private one can be any."""
        there = {"box": (1900, 100, 200, 200)}
        second = front.Window("Navigator", "Fox", "Shelves", there["box"], False, True)
        for others in ([], [second]):       # on X11 a window can have two names
            with self.subTest(others):
                self.windows = [dataclasses.replace(window("Shelves", mark=None, ahead=not others),
                                                    **there), *others]
                self.assertEqual(self.asked()[::3], (True, []))
                self.windows[0] = dataclasses.replace(self.windows[0], mark="Fox (Private)")
                self.assertEqual(self.asked()[::3], (True, [front_log.LEFT_OUT]))
                self.windows[0] = dataclasses.replace(self.windows[0], mark="", new=False)
                self.assertEqual(self.asked()[3], [((others or self.windows)[0].app, "Fox",
                                                    "Shelves")])

    def test_a_list_of_an_older_jobos_does_not_have_private_windows_recorded(self):
        """It has no word of them. Such a recorder can go on after an update, and starts the feeder
        of the newer JobOS."""
        self.windows = [window("Shelves \u2014 Mozilla Firefox Private Browsing", app="firefox")]
        for private, allowed in (({}, True), (None, False)):
            with self.subTest(private), mock.patch.object(leave_out, "SYSTEM", "linux"):
                self.list("vault.exe", **({} if private is None else {"private": private}))
                self.now += 1
                self.it.read_list()
                self.assertIs(self.it.allows(self.now), allowed)

    def test_the_list_says_whether_private_windows_are_left_out(self):
        self.windows = [window("Shelves - Fox (Private)")]
        self.assertFalse(self.it.allows(self.now))
        self.list_private({})
        self.it.read_list()
        self.it.see()
        self.now += 1
        self.assertEqual(self.asked()[:2], (True, False))

    def test_a_list_that_is_damaged_there_is_not_taken(self):
        for private in ([], "", {"fox.exe": []}, {"fox.exe": {"ends": 3, "first": []}},
                        {"fox.exe": {"ends": []}}):
            with self.subTest(private):
                self.list_private(private)
                self.it.read_list()
                self.assertEqual(self.it.listed["private"]["fox.exe"]["ends"], ("Fox (Private)",))
        self.list_private({"fox.exe": {"ends": [""], "first": []}})
        self.it.read_list()
        self.assertEqual(self.it.listed["private"], {"fox.exe": {"ends": (), "first": ()}},
                         "every title ends with nothing")

    def test_a_list_with_browsers_alone_is_no_empty_one(self):
        (self.directory / "list.json").write_text(judge_case.json.dumps(
            {"apps": [], "titles": [], "private": FOX}))
        self.windows = [window("Shelves - Fox (Private)")]
        self.assertFalse(self.judge().allows(self.now))


class Desk(feeder.Desk):
    """A screen on which a browser opens its window at five seconds. The title says what kind of
    window it is `after` so many seconds, None for never."""

    def __init__(self, *, private, after, **options):
        super().__init__((5.0, 9.0), until=12.0, **options)
        self.listed, self.private, self.after = {"private": FOX}, private, after

    def look(self):
        there = super().look()
        age = self.now - 5.0
        said = self.after is not None and age >= self.after
        title = "Fox" if not said else "Fox (Private)" if self.private else "Shelves - Fox"
        return [window(title, new=age < front.HOLD_SECONDS)] if there else []

    def clock(self):
        if self.now > self.until + 5:
            raise AssertionError("the film stands still for ever")
        return super().clock()

    def longest_stop(self):
        """The longest time in which nothing was written, between two pictures."""
        at = [one.at for one in self.written]
        return max(other - one for one, other in zip(at, at[1:]))


class Film(unittest.TestCase):
    def test_a_private_window_is_in_no_picture_from_its_first_moment(self):
        for after in (0.0, 0.12, 0.4, 0.95):
            for late in (0.05, 0.4):
                with self.subTest(after=after, late=late):
                    desk = Desk(private=True, after=after, late=lambda taken: late)
                    self.assertEqual(desk.feed(), 0)
                    self.assertEqual([one.taken for one in desk.written if one.shows], [])
                    self.assertGreaterEqual(desk.grays()[0], 5.0 + after, "it stood still first")
                    self.assertLess(desk.grays()[0], 5.0 + after + 0.25)
                    self.assertGreater(max(one.at for one in desk.pictures()), 9.5)

    def test_an_ordinary_window_makes_no_plain_picture(self):
        for after in (0.0, 0.12, 0.4):
            with self.subTest(after):
                desk = Desk(private=False, after=after)
                desk.feed()
                self.assertEqual(desk.grays(), [])
                self.assertLess(desk.longest_stop(), after + 0.35)
                self.assertTrue(any(one.shows for one in desk.written))

    def test_a_browser_that_never_says_it_costs_a_second_and_no_more(self):
        desk = Desk(private=False, after=None)
        desk.feed()
        self.assertEqual(desk.grays(), [])
        self.assertGreater(desk.longest_stop(), 0.9)
        self.assertLess(desk.longest_stop(), 1.35)
        self.assertTrue(any(one.shows for one in desk.written if one.at < 6.4))


if __name__ == "__main__":
    unittest.main()
