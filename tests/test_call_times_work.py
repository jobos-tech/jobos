"""The time of a call in the work of a day and in the text of a stretch: the one that the list of
meetings has (`jobos.server.meetings.lasted`)."""

import unittest

from jobos import ring
from jobos.server import digest, meetings, text_search, work_cut
from tests.care_records_case import P, T0
from tests.test_call_times import SOUND, VOICE, TimeCase, at, times
from tests.test_work_cut import NUMBERS, STANDS, Case, computer, meeting, spans
from tests.test_work_cut import T0 as BEGINS


class ADay(TimeCase):
    """A computer whose screen is recorded too, and whose words nobody has read."""

    def day(self, sound, *calls):
        self.records(sound)
        for period in range(24):
            self.deliver(self.client, T0 + period * P, T0 + (period + 1) * P - 1, ring.VIDEO)
        for call in calls:
            self.call(*call)
        self.watch.once()

    def asked(self, first="10:15:00", last="12:15:00"):
        return text_search.asked(self.store, "acme", {}, T0 + at(first), T0 + at(last), self.now)

    def met(self):
        """The meetings among the stretches of the day: from when to when each goes, how many
        minutes it has, and whether that is exact."""
        return [(*times(one, "from", "to"), one["minutes"], one.get("about", False))
                for one in work_cut.cut(self.asked())["stretches"] if one["meeting"]]

    def listed(self):
        """The same by the list of meetings, which has the minute in which each began."""
        return [(*times({"from": one["began"] // 60 * 60, "to": one["until"]}, "from", "to"),
                 (one["until"] - one["began"] // 60 * 60) // 60)
                for one in meetings.listed(self.store, "acme")]

    def test_it_is_the_time_of_the_list(self):
        self.day({2: VOICE, 3: VOICE, 9: VOICE}, ("10:29:51", "10:35:51"),
                 ("11:01:33", "11:03:04"))
        self.assertEqual(self.met(), [("10:29:00", "10:36:00", 7, False),
                                      ("11:01:00", "11:03:00", 2, False)])
        self.assertEqual([one[:3] for one in self.met()], self.listed())
        self.words(("10:57:10", "me"), ("10:31:00", "them"), ("11:01:48", "them"))
        self.assertEqual([one[:3] for one in self.met()], self.listed())

    def test_without_a_call_it_goes_by_the_words(self):
        self.day({9: SOUND})
        self.words(("11:01:48", "them"), ("11:03:08", "me"))
        self.assertEqual(self.met(), [("11:01:00", "11:03:00", 2, False)])
        self.assertEqual([one[:3] for one in self.met()], self.listed())

    def test_where_nobody_knows_it_it_is_about_the_time_of_the_sound(self):
        self.day({9: SOUND})
        self.assertEqual(self.met(), [("11:00:00", "11:05:00", 5, True)])

    def test_nor_is_it_exact_where_only_its_beginning_is_known(self):
        self.day({9: VOICE}, ("11:01:33", "11:50:00"))
        self.assertEqual(self.met(), [("11:01:00", "11:05:00", 4, True)])

    def test_the_text_of_a_stretch_has_it_to_the_second(self):
        self.day({9: VOICE}, ("11:01:33", "11:03:04"))
        [one] = meetings.listed(self.store, "acme")
        rows = [row for row in digest.tell(self.asked()).splitlines() if "a meeting" in row]
        self.assertEqual(rows, [f"11:01:33 to 11:03:04  (a meeting, {one['id']}: no transcript can "
                                "be made here)"])

    def test_a_stretch_of_its_recordings_alone_has_no_row_of_it(self):
        """The meeting itself is given: whoever asks by a time in its recordings finds it."""
        self.day({9: VOICE}, ("11:01:33", "11:03:04"))
        for first, last in (("10:55:00", "11:01:33"), ("11:03:04", "11:09:00")):
            asked = self.asked(first, last)
            [there] = asked["computers"]
            self.assertEqual(len(there["meetings"]), 1)
            self.assertNotIn("a meeting", digest.tell(asked))


class TheCut(Case):
    def test_a_meeting_is_as_long_as_its_call_and_not_as_its_words(self):
        one = computer(("a", 90), meetings=[
            meeting(20, 65, said=(22, 60), call=(26 + 33 / 60, 41 + 29 / 60))])
        self.assertEqual([(part["from"], part["to"], part["meeting"])
                          for part in self.cut(one)["stretches"]],
                         [(0, 26, None), (26, 41, "m1"), (41, 90, None)])

    def test_its_last_minute_is_the_nearest_one(self):
        for ended, last in ((41 + 29 / 60, 41), (41 + 30 / 60, 42), (26 + 40 / 60, 27)):
            one = computer(("a", 90), meetings=[meeting(20, 65, call=(26 + 33 / 60, ended))])
            [call] = [part for part in self.cut(one)["stretches"] if part["meeting"]]
            self.assertEqual((call["from"], call["to"]), (26, last))

    def test_what_was_listened_to_beside_a_call_counts_as_before(self):
        """A talk of forty minutes in a browser, which nobody touched and in which the screen stood
        still, and a call right behind it. The day is as long as it was when all of it was one
        meeting."""
        def day(**more):
            return computer(("a", 10), (STANDS, 80), ("a", 10), untouched=spans((10, 88)),
                            meetings=[meeting(5, 95, **more)])

        for said in ((10, 90), None):
            with self.subTest(said=said):
                found = self.cut(day(said=said, call=(50, 90)))
                self.assertEqual([(part["from"], part["to"], part["minutes"], part["meeting"])
                                  for part in found["stretches"]],
                                 [(0, 50, 50, None), (50, 90, 40, "m1"), (90, 100, 10, None)])
                self.assertEqual(found["aside"], [])
                self.assertEqual(sum(part["minutes"] for part in found["stretches"]),
                                 sum(part["minutes"] for part in
                                     self.cut(day(said=said))["stretches"]))

    def test_time_that_nobody_touched_before_that_does_not_count(self):
        for said, until in (((25, 55), 25), (None, 20)):
            one = computer(("a", 60), untouched=spans((5, 40)),
                           meetings=[meeting(15, 60, said=said, call=(30, 55))])
            self.assertEqual([tuple(gap) for gap in self.cut(one)["aside"]],
                             [(5, until, "untouched")])

    def test_a_stretch_with_a_name_says_whether_its_time_is_exact(self):
        for more, about in (({"said": None}, True), ({"said": None, "call": (10, 50)}, False),
                            ({}, False)):
            asked = {"start": BEGINS, "end": BEGINS + 3600, "now": BEGINS + 3600, "offset": 0,
                     "computers": [computer(("a", 60), meetings=[meeting(5, 55, **more)])]}
            [stretch] = [one for one in work_cut.cut(asked, [], NUMBERS)["stretches"]
                         if one["meeting"]]
            told = work_cut.about(asked, stretch["times"])
            self.assertEqual((told["meeting"], told.get("about", False)), ("m1", about))
            self.assertEqual("about" in stretch, about)


if __name__ == "__main__":
    unittest.main()
