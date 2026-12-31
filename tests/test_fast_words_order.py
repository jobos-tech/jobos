"""Which sound file is heard next: those of meetings that go on or have just ended come first, every
fourth is another one, and a child on another one gives way once."""

import unittest
from pathlib import Path

from jobos import ring
from tests.care_records_case import P, T0
from tests.test_fast_words_child import Hearing

HOUR = 3600
DAY = 24 * HOUR


class Order(Hearing):
    """Two computers of a job. The clock stands an hour after a quiet morning of both."""

    def setUp(self):
        super().setUp()
        self.other = self.paired("desktop")
        self.now = T0
        for client in (self.client, self.other):
            self.day(client, T0 - 40 * P, "q" * 40)
        self.names = {self.client.id: "laptop", self.other.id: "desktop"}

    def begun(self):
        """The files that were given to a child, in that order: of which computer each is, and its
        period."""
        return [(self.names[Path(child.task["path"]).parents[1].name],
                 (ring.parse_name(Path(child.task["path"]).name)[1] - T0) // P)
                for child in self.children]

    def arrives(self, client, period, kind="L"):
        """Have the file of a period arrive five seconds after it, and the pass find it."""
        self.now = max(self.now + 1, T0 + (period + 1) * P + 5)
        self.day(client, T0 + period * P, kind)
        self.watch.once()

    def was(self, start, kinds="qLLq"):
        """A meeting that was over long before its sound arrived: it never had the mark. When its
        first file begins, in periods."""
        self.day(self.other, start, kinds)
        self.watch.once()
        return (start - T0) // P

    def recordings(self, begins):
        """The four recordings of a meeting of the desktop. `begins` is what `was` gave."""
        return self.store.segments("acme", T0 + begins * P, T0 + (begins + 4) * P)

    def heard_but(self, begins, *missing):
        """Have the recordings of such a meeting be heard but for these, by their places in it."""
        for place, file in enumerate(self.recordings(begins)):
            if place not in missing:
                self.store.heard.write(file, {"turns": [], "seconds": 300.0, "engine": "example",
                                              "model": None, "language": None})

    def following(self):
        """The period of the recording that is heard next."""
        return (self.store.heard.due()["start"] - T0) // P

    def goes_on(self):
        """The child that runs has ended, and the maker looks after it."""
        self.says()
        self.maker.tend()


class WhichIsNext(Order):
    def test_the_file_of_a_meeting_that_has_just_ended_goes_before_a_month_of_old_ones(self):
        for days in (30, 20, 1):
            self.was(T0 - days * DAY)
        for period, kind in enumerate("LLqq"):
            self.arrives(self.client, period, kind)
        [meeting] = self.store.meetings("acme", T0 - P)
        self.assertEqual((meeting["open"], meeting["over_at"]), (0, self.now))
        self.maker.tend()
        self.goes_on()
        self.goes_on()
        self.assertEqual(self.begun(), [("laptop", -1), ("laptop", 0), ("laptop", 1)])

    def test_two_computers_in_a_call_take_turns_by_arrival(self):
        """Neither the order of time nor that of the meetings decides. The meeting of the laptop
        begins with a file of the quiet morning, which was there before all others."""
        for client, period in ((self.other, 1), (self.client, 1), (self.client, 2),
                               (self.other, 2), (self.client, 0)):
            self.arrives(client, period)
        self.assertEqual(self.hear(), [("laptop", -1), ("desktop", 1), ("laptop", 1),
                                       ("laptop", 2), ("desktop", 2), ("laptop", 0)])

    def test_every_fourth_file_is_an_old_one_while_two_computers_are_in_calls(self):
        old = self.was(T0 - 10 * DAY, "qLLLLLq")
        for period in range(6):
            for client in (self.client, self.other):
                self.arrives(client, period)
        self.maker.tend()
        for _ in range(11):
            self.goes_on()
        self.assertEqual([place for place, (_, period) in enumerate(self.begun(), 1)
                          if period < -1], [4, 8, 12])
        self.assertEqual([period - old for _, period in self.begun() if period < -1], [0, 1, 2])

    def test_a_file_that_failed_gets_its_second_try_while_calls_go_on(self):
        """It goes before every old one, also as one of the call itself, and as the fourth."""
        self.was(T0 - 10 * DAY)
        for period in range(6):
            self.arrives(self.client, period)
        self.maker.tend()
        failed = self.begun()[0]
        self.fails()
        self.maker.tend()
        for _ in range(3):
            self.goes_on()
        self.assertEqual(self.begun().index(failed, 1), 4 - 1)
        self.assertEqual(self.begun()[4][0], "laptop")

    def test_a_file_that_failed_goes_before_the_files_of_newer_meetings(self):
        old = self.was(T0 - 30 * DAY)
        self.maker.tend()
        self.fails()
        newer = self.was(T0 - 10 * DAY)
        self.maker.tend()
        self.goes_on()
        self.assertEqual([period for _, period in self.begun()], [old, old, newer])

    def test_the_others_are_heard_from_the_newest_meeting_on_and_each_in_the_order_of_time(self):
        first, last, between = [self.was(T0 - days * DAY) for days in (30, 1, 10)]
        self.maker.tend()
        for _ in range(11):
            self.goes_on()
        self.assertEqual([period for _, period in self.begun()], [
            begins + number for begins in (last, between, first) for number in range(4)])

    def test_the_last_one_that_a_meeting_lacks_goes_before_those_of_a_newer_meeting(self):
        """On a slow computer the last minute of a call would wait for hours behind the film that
        was watched after it. Of a meeting that lacks two the newer one still goes first."""
        older, newest = self.was(T0 - 10 * DAY), self.was(T0 - DAY)
        self.heard_but(older, 1, 3)
        self.assertEqual(self.following(), newest)
        self.heard_but(older, 3)
        self.assertEqual(self.following(), older + 3)
        self.heard_but(newest, 2)
        self.assertEqual(self.following(), newest + 2, "each lacks one")

    def test_one_that_is_tried_once_more_goes_before_the_last_one_that_a_meeting_lacks(self):
        older, newest = self.was(T0 - 10 * DAY), self.was(T0 - DAY)
        self.heard_but(older, 3)
        self.store.heard.failed(self.recordings(newest)[2], "It could not be read.")
        self.assertEqual(self.following(), newest + 2)

    def test_one_that_could_not_be_heard_at_all_is_not_waited_for(self):
        older, _ = self.was(T0 - 10 * DAY), self.was(T0 - DAY)
        self.heard_but(older, 1, 3)
        for following in (older + 1, older + 3):
            self.store.heard.failed(self.recordings(older)[1], "It could not be read.")
            self.assertEqual(self.following(), following)

    def test_a_meeting_of_which_nothing_is_heard_waits_for_its_turn_also_where_it_lacks_one(self):
        """It has a single recording, or the others could not be heard."""
        single, older, newest = (self.was(T0 - 20 * DAY, "L"), self.was(T0 - 10 * DAY),
                                 self.was(T0 - DAY))
        self.assertEqual(len(self.store.meetings("acme")), 3)
        for file in self.recordings(older)[:3] * 2:
            self.store.heard.failed(file, "It could not be read.")
        self.assertEqual(self.following(), newest)
        self.heard_but(newest)
        self.assertEqual(self.following(), older + 3)
        self.heard_but(older)
        self.assertEqual(self.following(), single)

    def test_a_mark_that_went_an_hour_ago_makes_a_meeting_an_old_one_whatever_changed_since(self):
        """What counts is when it ended, and not when something of it was last written down."""
        for period, kind in enumerate("LLqq"):
            self.arrives(self.client, period, kind)
        ended = self.now
        self.hear()
        [meeting] = self.store.meetings("acme", T0 - P)
        for later, new in ((HOUR - 1, 1), (HOUR, 0)):
            self.now = ended + later
            self.store.heard.anew("acme", meeting["id"])
            self.assertEqual(self.store.meeting("acme", meeting["id"])["changed_at"], self.now)
            for old_first in (False, True):
                self.assertEqual(self.store.heard.due(old_first)["new"], new)
            self.hear()

    def test_only_files_that_begin_within_a_meeting_are_heard(self):
        """The file of the second quiet period arrived before the one of the first. It decides that
        the meeting is over, and is no part of it."""
        for period, kind in ((0, "L"), (2, "q"), (1, "q")):
            self.arrives(self.client, period, kind)
        self.hear()
        self.assertEqual([period for _, period in self.begun()], [-1, 0, 1])


class GivingWay(Order):
    def test_a_child_on_an_old_meeting_gives_way_once_and_not_twice(self):
        old = self.was(T0 - 10 * DAY)
        self.maker.tend()
        child = self.children[0]
        self.arrives(self.client, 0)
        self.maker.tend()
        self.assertEqual(child.returncode, -9)
        self.assertEqual(self.begun(), [("desktop", old), ("laptop", -1)])
        name = Path(child.task["path"]).name
        row = self.store.heard.row(self.other.id, name)
        self.assertEqual((row["gave_way"], row["tries"], row["reason"]), (1, 0, None))
        self.assertEqual([one["state"] for one in self.store.meetings("acme", open=True)],
                         ["waiting", "running"])
        self.goes_on()
        self.goes_on()                      # nothing new waits any more
        self.assertEqual(self.begun()[2:], [("laptop", 0), ("desktop", old)])
        child = self.children[-1]
        self.arrives(self.client, 1)
        self.maker.tend()
        self.assertIsNone(child.returncode)
        self.goes_on()
        self.assertEqual(self.begun()[4:], [("laptop", 1)])
        self.assertEqual(self.store.heard.row(self.other.id, name)["gave_way"], 0)

    def test_it_does_not_give_way_twice_where_it_failed_in_between(self):
        self.was(T0 - 10 * DAY)
        self.maker.tend()
        for period, ends in ((0, self.fails), (1, None)):
            self.arrives(self.client, period)
            self.maker.tend()
            if ends:
                for _ in range(2):
                    self.goes_on()
                ends("The recognizer ended.")
                self.maker.tend()
        self.assertEqual(self.begun()[-1][0], "desktop", "its second try")
        self.assertIsNone(self.children[-1].returncode)
        row = self.store.heard.row(self.other.id, Path(self.children[-1].task["path"]).name)
        self.assertEqual((row["gave_way"], row["tries"], row["reason"]),
                         (1, 1, "The recognizer ended."))

    def test_one_whose_turn_it_is_as_the_fourth_does_not(self):
        """Whether another new one waits as it is begun or not."""
        self.was(T0 - 10 * DAY)
        for period in range(2):
            self.arrives(self.client, period)
        self.maker.tend()
        for _ in range(3):
            self.goes_on()
        self.assertEqual([who for who, _ in self.begun()], ["laptop"] * 3 + ["desktop"])
        self.arrives(self.client, 2)
        self.maker.tend()
        self.assertEqual((len(self.children), self.children[-1].returncode), (4, None))

    def test_the_second_try_of_a_file_gives_way_to_the_next_file_of_the_same_call(self):
        """That it failed once before stays noted."""
        self.arrives(self.client, 0)
        self.maker.tend()
        self.fails("The recognizer ended.")
        self.maker.tend()
        self.goes_on()
        self.assertEqual(self.begun(), [("laptop", -1), ("laptop", 0), ("laptop", -1)])
        self.arrives(self.client, 1)
        self.maker.tend()
        self.assertEqual((self.children[2].returncode, self.begun()[3:]), (-9, [("laptop", 1)]))
        row = self.row(-1)
        self.assertEqual((row["gave_way"], row["tries"], row["reason"]),
                         (1, 1, "The recognizer ended."))

    def test_one_of_a_meeting_that_goes_on_by_now_does_not(self):
        """A computer that was without a network sends the beginning of a call that still goes on.
        What it delivered until then looks like a meeting that has long ended."""
        self.now = T0 + 6 * P
        self.day(self.client, T0, "L")
        self.watch.once()
        [meeting] = self.store.meetings("acme", open=True)
        self.assertEqual((meeting["open"], meeting["over_at"]), (0, None))
        self.maker.tend()
        for period in range(1, 6):
            self.day(self.client, T0 + period * P, "L")
        self.watch.once()
        [meeting] = self.store.meetings("acme", open=True)
        self.assertEqual(meeting["open"], 1)
        self.maker.tend()
        self.assertEqual((len(self.children), self.children[0].returncode), (1, None))

    def test_one_of_a_meeting_that_goes_on_gives_way_to_nobody(self):
        self.arrives(self.client, 0)
        self.maker.tend()
        self.arrives(self.other, 0)
        self.maker.tend()
        self.assertEqual((len(self.children), self.children[0].returncode), (1, None))


class HowMuchTheLookTakes(Order):
    """The server looks for the next file every two seconds, and nobody else gets at the records
    meanwhile. So the look must not go through all that was ever recorded.

    It is counted in steps of the database, which are the same on a slow computer as on a fast one:
    some eight for each meeting that there is, and some sixty for each file that waits."""

    MEETINGS, FILES, LONG = 300, 20, 14

    def setUp(self):
        super().setUp()
        with self.store.transaction() as db:
            for number in range(self.MEETINGS):
                start = T0 - (self.MEETINGS + 2 - number) * self.FILES * P
                db.execute(
                    "INSERT INTO meetings (job, id, client, start, end, sound, state, changed_at) "
                    "VALUES ('acme', ?, ?, ?, ?, 'x', 'ready', 0)",
                    (f"old-{number}", self.client.id, start, start + self.LONG * P))
                for place in range(self.FILES):
                    begins = start + place * P
                    db.execute(
                        "INSERT OR IGNORE INTO segments (client, name, job, track, start, bytes, "
                        "sha256, received_at) VALUES (?, ?, 'acme', 'a', ?, 1, 'x', 0)",
                        (self.client.id, ring.segment_name("a", begins), begins))

    def steps(self, look, *given):
        """How many steps the database takes for a look, and what the look gives."""
        counted, connection = [], self.store._connection
        connection.set_progress_handler(lambda: counted.append(10), 10)
        try:
            found = look(*given)
        finally:
            connection.set_progress_handler(None, 0)
        return sum(counted), found

    def test_where_nothing_waits_no_recording_is_looked_at(self):
        for old_first in (False, True):
            steps, due = self.steps(self.store.heard.due, old_first)
            self.assertIsNone(due)
            self.assertLess(steps, 30 * self.MEETINGS)

    def test_where_a_year_of_meetings_waits_each_of_their_files_is_looked_at_once(self):
        with self.store.transaction() as db:
            db.execute("UPDATE meetings SET state = 'waiting'")
        steps, due = self.steps(self.store.heard.due)
        self.assertEqual((due["meeting"], due["new"]), (f"old-{self.MEETINGS - 1}", 0))
        self.assertLess(steps, 200 * self.MEETINGS * self.LONG)
        # Of each meeting all but the last file were heard, which costs a look at each of them.
        with self.store.transaction() as db:
            db.execute(
                "INSERT INTO heard (client, name, job, start, sha256, turns, seconds, made_at, "
                "tries) SELECT s.client, s.name, s.job, s.start, s.sha256, '[]', 300, 0, 0 "
                "FROM segments s JOIN meetings m ON m.client = s.client AND s.start >= m.start "
                "AND s.start < m.\"end\" - ?", (P,))
        few, last = self.steps(self.store.heard.due)
        self.assertEqual((last["meeting"], last["start"]),
                         (due["meeting"], due["start"] + (self.LONG - 1) * P))
        self.assertLess(few, steps)
        steps, overtaken = self.steps(self.store.heard.is_overtaken, due)
        self.assertFalse(overtaken)
        self.assertLess(steps, 30 * self.MEETINGS, "it asks for the files of new meetings alone")


if __name__ == "__main__":
    unittest.main()
