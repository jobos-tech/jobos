"""The recorder knows a call by the program that listens and plays, and its end by the moment at
which that program lets go of the microphone (`jobos.client.recorder.calls`)."""

import re
import unittest

from jobos.client.recorder import calls
from jobos.server import meetings, records
from tests.documents import flat, read

T0 = 1_767_000_000


class Looks:
    """A judge with a clock of its own. A program is a letter here, and "bm" are two."""

    def __init__(self):
        self.calls, self.t = calls.Calls(), T0

    def look(self, seconds, listening="", playing="", quiet_since=None):
        """Look every two seconds for so long, the first time now. Returns after how many seconds
        since the beginning a call was said to be over."""
        over = []
        for _ in range(seconds // calls.LOOK_SECONDS):
            quiet = None if quiet_since is None else T0 + quiet_since
            if self.calls.look(self.t, set(listening), set(playing), quiet):
                over.append(self.t - T0)
            self.t += calls.LOOK_SECONDS
        return over

    def said(self, after=0):
        """What the status says so many seconds after the last look, in seconds since the
        beginning."""
        told = self.calls.report(self.t - calls.LOOK_SECONDS + after)
        return {key: at if at is None else at - T0 for key, at in told.items()}


class Begins(unittest.TestCase):
    def setUp(self):
        self.looks = Looks()

    def goes_on_since(self, moment):
        self.assertEqual({"since": moment, "ended": None}, self.looks.said())

    def test_a_program_that_listens_and_plays_is_a_call_after_ten_seconds(self):
        self.looks.look(10, "b", "b")       # the last look was after eight
        self.assertEqual({}, self.looks.said())
        self.looks.look(2, "b", "b")
        self.goes_on_since(0)

    def test_one_that_only_plays_is_none(self):
        self.assertEqual([], self.looks.look(3600, "", "b"))
        self.assertEqual({}, self.looks.said())

    def test_one_that_only_listens_is_none_until_it_plays(self):
        """Somebody waits at a page that shows their picture and has the microphone open."""
        self.looks.look(600, "b")
        self.assertEqual({}, self.looks.said())
        self.looks.look(2, "b", "b")
        self.goes_on_since(600)

    def test_one_sound_while_it_listens_is_enough(self):
        self.looks.look(2, "b", "b")
        self.looks.look(10, "b")
        self.goes_on_since(0)

    def test_one_program_that_listens_beside_another_that_plays_is_none(self):
        self.looks.look(600, "m", "b")
        self.assertEqual({}, self.looks.said())

    def test_what_it_played_before_it_listened_does_not_count(self):
        self.looks.look(60, "", "b")
        self.looks.look(60, "b")
        self.assertEqual({}, self.looks.said())

    def test_what_it_plays_after_it_has_listened_does_not_count(self):
        """A voice message: somebody records it, and listens to it before it is sent."""
        self.looks.look(60, "b")
        self.looks.look(60, "", "b")
        self.assertEqual({}, self.looks.said())

    def test_the_ten_seconds_are_without_a_break(self):
        for _ in range(5):
            self.looks.look(8, "b", "b")
            self.looks.look(2, "", "b")
        self.assertEqual({}, self.looks.said())
        self.looks.look(12, "b", "b")
        self.goes_on_since(50)


class Ends(unittest.TestCase):
    def setUp(self):
        self.looks = Looks()
        self.assertEqual([], self.looks.look(60, "b", "b"))         # the last look was after 58

    def goes_on(self, since=0):
        self.assertEqual({"since": since, "ended": None}, self.looks.said())

    def ended(self, moment, since=0):
        self.assertEqual({"since": since, "ended": moment}, self.looks.said())

    def test_it_is_over_when_the_program_has_done_neither_for_five_seconds(self):
        self.assertEqual([], self.looks.look(6))        # looks that span four
        self.goes_on()
        self.assertEqual([66], self.looks.look(2))
        self.ended(58)

    def test_five_seconds_are_enough(self):
        for after, over in ((60, False), (64.5, False), (65, True)):
            self.assertIs(over, self.looks.calls.look(T0 + after, (), ()), after)

    def test_it_is_said_to_be_over_once(self):
        self.assertEqual([66], self.looks.look(600))
        self.ended(58)

    def test_a_short_break_does_not_end_it(self):
        """Somebody plugs in a headset, and the program opens the devices anew."""
        for _ in range(20):
            self.assertEqual([], self.looks.look(6))
            self.assertEqual([], self.looks.look(2, "b"))
            self.assertEqual([], self.looks.look(6))
            self.assertEqual([], self.looks.look(2, "", "b"))
        self.goes_on()

    def test_it_goes_on_while_the_program_listens_however_quiet_the_others_are(self):
        self.assertEqual([], self.looks.look(3600, "b", "b", quiet_since=30))
        self.assertEqual([], self.looks.look(600, "b", "", quiet_since=30))
        self.goes_on()

    def test_a_program_that_has_played_nothing_for_ten_minutes_is_in_no_call(self):
        """The others have left, and somebody has left the page open."""
        self.assertEqual([660], self.looks.look(3600, "b"))
        self.ended(58)
        self.looks.look(2, "b", "b")
        self.goes_on(since=3660)        # somebody has come into the room

    def test_a_sound_in_between_begins_the_ten_minutes_anew(self):
        for _ in range(3):
            self.assertEqual([], self.looks.look(600, "b"))
            self.assertEqual([], self.looks.look(2, "b", "b"))
        self.goes_on()

    def test_the_ten_minutes_are_counted_from_a_look_and_not_from_the_sleep_before_it(self):
        self.looks.t += 3600
        self.assertEqual([], self.looks.look(600, "b"))
        self.goes_on()
        self.assertEqual([60 + 3600 + 600], self.looks.look(2, "b"))
        self.ended(58)

    def test_who_lets_go_of_the_microphone_after_a_while_without_a_sound_ended_it_then(self):
        self.assertEqual([], self.looks.look(300, "b"))
        self.assertEqual([366], self.looks.look(60))
        self.ended(358)

    def test_who_is_muted_can_have_let_go_of_the_microphone(self):
        self.assertEqual([], self.looks.look(118, "", "b"))
        self.goes_on()
        self.assertEqual([], self.looks.look(2, "b", "b"))
        self.assertEqual([], self.looks.look(118, "", "b"))         # a mute counts by itself
        self.goes_on()

    def test_a_call_that_ends_while_somebody_is_muted_ended_with_its_last_sound(self):
        self.assertEqual([], self.looks.look(60, "", "b"))
        self.assertEqual([126], self.looks.look(20))
        self.ended(118)

    def test_a_program_that_plays_on_has_ended_it_after_two_minutes(self):
        """A browser goes on with the music in another tab."""
        self.assertEqual([180], self.looks.look(600, "", "b"))
        self.ended(58)

    def test_or_once_the_far_side_was_quiet_for_45_seconds(self):
        self.assertEqual([], self.looks.look(20, "", "b"))
        self.assertEqual([126], self.looks.look(600, "", "b", quiet_since=81))
        self.ended(58)

    def test_a_quiet_before_it_let_go_of_the_microphone_does_not_count(self):
        """Somebody has talked for a while, and mutes themselves."""
        self.assertEqual([], self.looks.look(60, "b", "b", quiet_since=0))
        self.assertEqual([166], self.looks.look(600, "", "b", quiet_since=0))
        self.ended(118)

    def test_a_program_that_has_ended_its_call_is_none_until_it_listens_again(self):
        self.looks.look(600, "", "b")
        self.looks.look(10, "b", "b")
        self.ended(58)
        self.looks.look(2, "b", "b")
        self.goes_on(since=660)
        self.assertEqual([678], self.looks.look(20))
        self.ended(670, since=660)


class SeveralPrograms(unittest.TestCase):
    def test_a_call_goes_on_until_the_last_program_has_ended_its_own(self):
        looks = Looks()
        looks.look(60, "b", "b")
        looks.look(60, "bm", "bm")
        self.assertEqual([], looks.look(60, "m", "m"))
        self.assertEqual({"since": 0, "ended": None}, looks.said())
        self.assertEqual([186], looks.look(60))
        self.assertEqual({"since": 0, "ended": 178}, looks.said())

    def test_and_since_the_first_of_them_began_its_own(self):
        looks = Looks()
        looks.look(2, "bm", "b")
        looks.look(10, "bm", "bm")
        self.assertEqual({"since": 0, "ended": None}, looks.said())

    def test_it_ended_with_the_one_that_was_used_last(self):
        """One of them plays on, and so is over later although it let go of the microphone first."""
        looks = Looks()
        looks.look(60, "bm", "bm")
        looks.look(60, "m", "bm")
        self.assertEqual([180], looks.look(600, "", "b"))
        self.assertEqual({"since": 0, "ended": 118}, looks.said())

    def test_a_program_that_only_listens_beside_a_call_does_not_prolong_it(self):
        looks = Looks()
        looks.look(60, "bm", "b")
        self.assertEqual([66], looks.look(60, "m"))
        self.assertEqual({"since": 0, "ended": 58}, looks.said())


class WithoutLooks(unittest.TestCase):
    def setUp(self):
        self.looks = Looks()
        self.looks.look(60, "b", "b")

    def test_a_call_is_not_said_to_go_on_when_nobody_has_looked_for_a_while(self):
        self.assertEqual({"since": 0, "ended": None}, self.looks.said(after=30))
        self.assertEqual({}, self.looks.said(after=31))
        self.looks.t += 600
        self.looks.look(2, "b", "b")
        self.assertEqual({"since": 0, "ended": None}, self.looks.said())

    def test_that_it_ended_stays_true(self):
        self.looks.look(60)
        self.assertEqual({"since": 0, "ended": 58}, self.looks.said(after=36_000))

    def test_a_sleep_of_the_computer_is_no_time_in_which_nobody_talked(self):
        self.looks.t += 3600
        self.assertEqual([], self.looks.look(6))
        self.assertEqual([3666], self.looks.look(2))
        self.assertEqual({"since": 0, "ended": 58}, self.looks.said())

    def test_when_the_recording_stops_a_call_that_was_ending_has_ended(self):
        """Somebody leaves the call and locks the screen at once."""
        self.looks.look(2)
        self.looks.calls.stop()
        self.assertEqual({"since": 0, "ended": 58}, self.looks.said())

    def test_also_where_another_program_had_ended_its_own_later(self):
        self.looks.look(60, "m", "bm")
        self.looks.look(6, "m", "m")
        self.assertEqual({"since": 0, "ended": None}, self.looks.said())
        self.looks.look(2)
        self.looks.calls.stop()
        self.assertEqual({"since": 0, "ended": 124}, self.looks.said())

    def test_and_of_one_that_went_on_nothing_is_said(self):
        self.looks.look(60, "bm", "bm")
        self.looks.look(2, "m", "m")
        self.looks.calls.stop()
        self.assertEqual({}, self.looks.said())
        self.looks.look(12, "b", "b")
        self.assertEqual({"since": 122, "ended": None}, self.looks.said())

    def test_what_had_ended_by_then_is_not_forgotten(self):
        self.looks.look(60)
        self.looks.calls.stop()
        self.assertEqual({"since": 0, "ended": 58}, self.looks.said())

    def test_a_clock_that_was_set_back_makes_every_time_worthless(self):
        self.looks.look(60)
        self.looks.t = T0 - 3600
        self.looks.look(2)
        self.assertEqual({}, self.looks.said())

    def test_the_times_are_whole_seconds_and_nothing_else_is_told(self):
        looks = Looks()
        looks.t += 0.75
        looks.look(60, "b", "b")
        looks.look(20)
        self.assertEqual({"since": T0, "ended": T0 + 58}, looks.calls.report(looks.t))


class AHeadset(unittest.TestCase):
    """When a microphone that comes over Bluetooth is open."""

    def looks(self, *looks):
        """What the rule says to each of these looks: how many seconds after the beginning it was
        made, and which programs listened then."""
        headset = calls.Headset()
        return [headset.open(others, T0 + seconds) for seconds, others in looks]

    def test_it_is_closed_while_nobody_listens(self):
        self.assertEqual(self.looks((0, set()), (2, set()), (90_000, set())), [False] * 3)

    def test_it_is_open_from_the_look_that_finds_a_listener(self):
        self.assertEqual(self.looks((0, set()), (2, {"teams"}), (4, {"teams"}), (6, {"zoom"})),
                         [False, True, True, True])

    def test_it_stays_open_for_ten_seconds_after_the_last_listener(self):
        """A program that lets go while its person is muted does not make the headphones change over
        each time."""
        self.assertEqual(calls.HEADSET_SECONDS, 10)
        self.assertEqual(
            self.looks((0, {"teams"}), (8, {"teams"}), (10, set()), (17.9, set()), (18, set()),
                       (20, {"teams"}), (28, set()), (30, set())),
            [True, True, True, True, False, True, True, False])

    def test_it_is_open_where_nobody_can_tell_who_listens(self):
        self.assertEqual(self.looks((0, None), (90_000, None)), [True, True])
        self.assertEqual(
            self.looks((0, set()), (2, None), (4, set()), (8, None), (12, set()), (18, set())),
            [False, True, True, True, True, False], "a look now and then does not close it")

    def test_a_clock_that_is_set_back_does_not_keep_it_open(self):
        self.assertEqual(self.looks((7200, {"teams"}), (3600, set()), (3602, {"teams"}),
                                    (3604, set())), [True, False, True, True])


class WhatTheDocumentsSay(unittest.TestCase):
    """The numbers of the rules stand in the documents as well."""

    def says(self, text, *sentences):
        for sentence in sentences:
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, text)

    def test_the_architecture(self):
        [section] = re.findall(r"^### The end of a call\n(.*?)^### ", read("ARCHITECTURE.md"),
                               re.M | re.S)
        self.assertEqual(2, calls.LOOK_SECONDS)
        self.says(" ".join(section.split()),
                  "asks the system every two seconds which programs",
                  f"it has held the microphone for {calls.HOLD_SECONDS} seconds and played",
                  f"neither listened nor played for {calls.NEITHER_SECONDS} seconds",
                  f"was quiet for {calls.QUIET_SECONDS} seconds since the microphone was let go, "
                  f"or that was {calls.PLAYS_ON_SECONDS} seconds ago",
                  f"has had no sound open for {calls.ALONE_SECONDS} seconds",
                  f"the last look is more than {calls.STALE_SECONDS} seconds old")

    def test_what_a_person_reads(self):
        self.assertEqual((2, 10, 2 * 60, 5 * 60), (calls.LOOK_SECONDS, calls.HOLD_SECONDS,
                                                   calls.PLAYS_ON_SECONDS, records.SILENCE_SECONDS))
        self.says(flat("docs/meetings.md"), "looks every two seconds which programs",
                  "held the microphone for ten seconds",
                  f"nothing was heard for {calls.QUIET_SECONDS} seconds, and takes the call for "
                  "over two minutes after its microphone was let go",
                  "nobody has said a word for five minutes",
                  "after ten minutes in which little or nothing was heard")
        self.assertEqual(10 * 60, (meetings.GAP_PERIODS + 1) * meetings.PERIOD)
        self.says(flat("docs/privacy.md"), "looks every two seconds which programs")


if __name__ == "__main__":
    unittest.main()
