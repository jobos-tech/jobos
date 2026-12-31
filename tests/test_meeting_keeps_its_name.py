"""A meeting whose beginning moves stays the same one (`jobos.server.store.Store.set_meetings`): its
record, its transcript and every text that names it go by its identifier."""

import unittest
from unittest import mock

from jobos import ring
from jobos.server import meetings, transcribe
from tests.care_records_case import P, T0, Case


class MovedCase(Case):
    def setUp(self):
        super().setUp()
        self.client = self.paired()

    def hears(self, periods, start=T0, client=None):
        """What `Case.day` has a computer deliver, with a word of the others in each file in which
        somebody talked."""
        client = client or self.client
        for name in self.day(client, start, periods):
            file = self.store.segment(client.id, name)
            [measured] = self.store.sound(client.id, file["start"], file["start"] + 1)
            loud = measured["far"] > 100_000
            said = [{"start": 5.0, "end": 9.0, "side": "them", "text": f"Said in {name}."}]
            self.store.heard.write(file, {"turns": said if loud else [], "seconds": 300.0,
                                          "engine": "command", "model": None, "language": "en"})

    def fades(self, *periods):
        """What was heard in these periods counts for quiet from now on."""
        for first in (T0 + period * P for period in periods):
            [was] = self.store.sound(self.client.id, first, first + P)
            self.store.note_sound(self.client.id, "acme", was["name"], was["start"], was["sha256"],
                                  {"far": 60_000, "near": 60_000, "seconds": 300.0})

    def found(self):
        """A pass, and the meetings by their identifiers, each with the period in which it begins
        and the one in which it ends, counted from `T0`."""
        self.watch.once()
        return {one["id"]: ((one["start"] - T0) // P, (one["end"] - T0) // P)
                for one in self.store.meetings("acme")}

    def recorded(self, identifier):
        """A record of this meeting as it is now, a while after its last recording came and before
        the next one does. The identifier of the note."""
        meeting = self.store.meeting("acme", identifier)
        self.now += 60
        note = self.written("meeting", "The plan", meeting=identifier, input=meeting["sound"],
                            wording=self.wording(identifier))["id"]
        self.now += 60
        return note

    def wording(self, identifier):
        return transcribe.wording(self.store, self.data, self.store.meeting("acme", identifier))

    def marks(self):
        """What the list of the meetings says of the record of each."""
        listed = meetings.listed(self.store, "acme", settings={"ffmpeg": "ffmpeg"})
        return [(one["id"], one["record"], one["note"])
                for one in self.store.notes.marked("acme", listed)]


class WhereItsBeginningMoves(MovedCase):
    def test_a_first_period_that_no_longer_counts_takes_neither_name_nor_record(self):
        """As at an update to a JobOS that asks for more sound in a period of which little was
        recorded. Nothing was recorded before that one, so it is the same sound."""
        name = self.deliver(self.client, T0 + 6 * P + 200, T0 + 7 * P - 1, ring.AUDIO)
        self.store.note_sound(self.client.id, "acme", name, T0 + 6 * P + 200,
                              self.store.segment(self.client.id, name)["sha256"],
                              {"far": 150_000, "near": 20_000, "seconds": 100.0})
        self.store.heard.write(self.store.segment(self.client.id, name), {
            "turns": [], "seconds": 100.0, "engine": "command", "model": None, "language": "en"})
        self.hears("LLLqqqq", T0 + 7 * P)
        with mock.patch.object(meetings, "LEAST", 0):
            [(before, spans)] = self.found().items()
        note = self.recorded(before)
        self.assertEqual((spans, self.marks()), ((5, 11), [(before, "current", note)]))
        self.hears("q", T0 + 14 * P)
        self.assertEqual(self.found(), {before: (6, 11)})
        self.assertEqual(self.marks(), [(before, "current", note)], "its words are the same")

    def test_one_that_gets_an_earlier_beginning_has_its_record_brought_up_to_date(self):
        self.hears("qqqq.LLqqqq")
        [before] = self.found()
        note = self.recorded(before)
        self.hears("L", T0 + 4 * P)
        self.assertEqual(self.found(), {before: (3, 8)})
        self.assertEqual(self.marks(), [(before, "older", note)])
        self.assertEqual(self.store.meeting("acme", before)["state"], "ready")
        self.assertEqual(self.recorded(before), note, "the same note has the new words")

    def test_a_deletion_finds_the_record_by_the_words_from_which_it_was_written(self):
        """The meeting begins later by now than when its record was written, and what goes is the
        time before that."""
        self.hears("qqqqLLLqqqq")
        [before] = self.found()
        self.recorded(before)
        self.fades(4)
        self.assertEqual(self.found(), {before: (4, 8)})
        self.delete(T0 + 3 * P + 10, T0 + 3 * P + 20)
        self.assertEqual(self.store.notes.listed("acme")[0], [])


class ADeletion(MovedCase):
    """What is deleted takes the record that was written from it, whatever its meeting is now."""

    def replaced(self, period):
        """The recording of this period comes again with other bytes. Somebody talks in it."""
        start = T0 + period * P
        name = self.deliver(self.client, start, start + P - 1, ring.AUDIO, size=101)
        self.store.note_sound(self.client.id, "acme", name, start,
                              self.store.segment(self.client.id, name)["sha256"],
                              {"far": 900_000, "near": 60_000, "seconds": 300.0})

    def would_go(self, period):
        """What the plan says of the one record if some seconds of this period are deleted: whether
        it goes, and None where it goes because nothing tells whether it is of that time."""
        planned = self.plan(T0 + period * P + 10, T0 + period * P + 20)["plan"]["notes"]
        return bool(planned) and (None if planned[0].get("unsure") else True)

    def goes(self, period):
        """The same, and they are deleted. The record goes or stays as the plan had said."""
        said = self.would_go(period)
        self.delete(T0 + period * P + 10, T0 + period * P + 20)
        self.assertEqual(self.store.notes.listed("acme")[0] == [], said is not False)
        return said

    def began_earlier(self):
        """A meeting that was found from the period 4 on, and began with the one before it by the
        time when its record was written."""
        self.hears("qqqq.LLqqqq")
        [(name, spans)] = self.found().items()
        self.hears("L", T0 + 4 * P)
        self.assertEqual((spans, self.found()), ((4, 8), {name: (3, 8)}))
        self.recorded(name)
        return name

    def test_where_the_meeting_began_earlier_by_the_time_of_the_record(self):
        """Nobody spoke in the period 3, so the record stays when that goes."""
        self.began_earlier()
        self.assertIs(self.goes(3), False)
        self.assertIs(self.goes(4), True)

    def test_where_it_began_earlier_at_that_time_alone(self):
        name = self.began_earlier()
        self.fades(4)
        self.assertEqual(self.found(), {name: (4, 8)})
        self.assertIs(self.goes(3), True)

    def test_where_it_began_earlier_and_is_no_meeting_any_more(self):
        self.began_earlier()
        self.fades(4, 5, 6)
        self.assertEqual(self.found(), {})
        self.assertIs(self.goes(3), True)

    def test_where_it_began_earlier_and_was_joined_to_another(self):
        self.hears("qLLq..q.LLqqqq")
        first, name = self.found()
        self.hears("L", T0 + 7 * P)
        self.assertEqual(self.found(), {first: (0, 4), name: (6, 11)})
        self.recorded(name)
        self.hears("LL", T0 + 4 * P)
        self.assertEqual(self.found(), {first: (0, 11)})
        self.assertIs(self.goes(6), True)

    def test_a_record_stays_that_was_written_from_nothing_of_it(self):
        """Its meeting was found with that period, and began later by the time of the record. It
        has got longer since, so the record is not of the meeting as it is now."""
        self.hears("qqqqLLLq.qqq")
        [name] = self.found()
        self.fades(4)
        self.assertEqual(self.found(), {name: (4, 8)})
        self.recorded(name)
        self.hears("L", T0 + 8 * P)
        self.assertEqual(self.found(), {name: (4, 10)})
        self.assertIs(self.goes(3), False)

    def test_where_nothing_tells_it_the_record_goes_with_what_its_meeting_can_have_held(self):
        """One of the recordings from which it was written came again with other bytes."""
        name = self.began_earlier()
        self.fades(4)
        self.replaced(5)
        self.assertEqual(self.found(), {name: (4, 8)})
        self.assertEqual([self.would_go(period) for period in (2, 3, 8)], [False, None, False],
                         "nobody spoke for twenty minutes before the period 4 and after the 6")
        self.assertIsNone(self.goes(3))

    def test_nothing_goes_with_what_was_recorded_after_it_was_written(self):
        """An agent writes the record minutes after the meeting, and the day goes on. The clock of
        the computer can be ahead by some minutes, and nothing tells any more of what it is."""
        self.now = T0 + 10 * P
        self.hears("qqqqLLLqq")
        [name] = self.found()
        self.recorded(name)
        self.now = T0 + 30 * P
        self.hears("qq", T0 + 11 * P)
        self.hears("qLLLqqqq", T0 + 19 * P)
        self.fades(4)
        self.replaced(5)
        self.assertEqual([*self.found().values()], [(4, 8), (19, 24)])
        self.assertEqual([self.would_go(period) for period in (3, 11, 12, 21)],
                         [None, None, False, False])

    def test_the_recordings_of_a_meeting_are_not_looked_through_for_those_of_another_day(self):
        self.began_earlier()
        self.fades(4)
        self.found()
        self.now = T0 + 302 * P
        for period in (-300, 300):
            self.day(self.client, T0 + period * P, "q")
            with self.subTest(period=period), mock.patch.object(
                    meetings, "made_of", side_effect=AssertionError("they are looked through")):
                self.assertIs(self.goes(period), False)


class HowFarAMeetingCanHaveGone(unittest.TestCase):
    """`meetings.at_most`, for a meeting that was found at the period 10 and spoke in the next."""

    AT, BEFORE = 10, 1000.0

    def reach(self, **others):
        """The first period of it and the one behind its last, with these periods in place of
        silent ones: each with what is known of it, a list where it has several files, or None."""
        rows = []
        for period in range(41):
            files = others.get(f"p{period}", {"far": 900_000} if period == 11 else {})
            for number, file in enumerate([] if files is None else
                                          files if isinstance(files, list) else [files]):
                rows.append({"start": period * P + number, "far": 60_000, "seconds": 300.0,
                             "loud": 0, "measured_at": self.BEFORE - 1, **file})
        since, until = meetings.at_most(rows, self.AT * P, self.BEFORE)
        return since // P, until // P

    def test_a_silence_longer_than_the_pause_of_a_call_ends_it(self):
        loud = {"far": 900_000}
        self.assertEqual(self.reach(), (10, 13))
        self.assertEqual((self.reach(p15=loud), self.reach(p16=loud)), ((10, 17), (10, 13)))
        self.assertEqual((self.reach(p7=loud), self.reach(p6=loud)), ((6, 13), (10, 13)))

    def test_what_a_noisy_computer_has_all_the_time_can_have_been_sound(self):
        """It is taken for silence once there is enough of it, and was sound before."""
        noise = {f"p{period}": {"far": 300_000} for period in range(41)}
        self.assertEqual(self.reach(**noise), (10 - 288 - 1, 10 + 288 + 1))

    def test_silent_is_what_no_judgment_takes_for_sound(self):
        for file, silent in (({"far": 270_000}, True), ({"far": 270_001}, False),
                             ({"far": 90_000, "seconds": 100.0}, True),
                             ({"far": 90_001, "seconds": 100.0}, False),
                             ({"far": 270_001, "seconds": 310.0}, False),
                             ([{"far": 100_000, "seconds": 100.0},
                               {"far": 40_000, "seconds": 200.0}], True),
                             ({"loud": None}, True), ({"loud": 1}, False)):
            with self.subTest(file=file):
                self.assertEqual(self.reach(p15=file), (10, 13 if silent else 17))

    def test_a_computer_whose_silence_holds_less_is_judged_by_that(self):
        others = {f"p{period}": {"far": 40_000} for period in range(41) if period != 11}
        for far, silent in ((240_000, True), (240_001, False)):
            with self.subTest(far=far):
                self.assertEqual(self.reach(**{**others, "p15": {"far": far}}),
                                 (10, 13 if silent else 17))

    def test_what_was_there_at_that_time_and_is_not_now_can_have_had_sound(self):
        for file in (None, {"measured_at": self.BEFORE}, {"far": None, "seconds": None},
                     [{}, {"measured_at": self.BEFORE + 1}]):
            with self.subTest(file=file):
                self.assertEqual(self.reach(p15=file), (10, 17))

    def test_where_the_recordings_show_no_meeting_then_it_is_a_day_to_both_sides(self):
        for others in ({}, {"p8": {"far": 900_000}}):
            with self.subTest(others=others):
                self.assertEqual(self.reach(p11={}, **others), (10 - 288, 10 + 288))


class WhoIsStillTheSame(MovedCase):
    def test_one_that_goes_and_one_that_comes_in_its_time_are_one_and_the_same(self):
        """Not where it is one of two, and not where one only follows the other."""
        for number, (was, now, same) in enumerate((
                ([(2, 6)], [(3, 6)], {0: 0}),
                ([(2, 6), (8, 12)], [(3, 6), (7, 12)], {0: 0, 1: 1}),
                ([(2, 6), (6, 9)], [(1, 6), (6, 9)], {0: 0, 1: 1}),
                ([(3, 6), (6, 9)], [(2, 6), (5, 9)], {}),
                ([(2, 12)], [(2, 6), (8, 12)], {0: 0}),
                ([(2, 12)], [(3, 6), (8, 12)], {}),
                ([(2, 6), (7, 12)], [(1, 12)], {}),
                ([(2, 6)], [(6, 10)], {}),
                ([(6, 10)], [(2, 6)], {}))):
            with self.subTest(was=was, now=now):
                client = self.paired(f"computer {number}")
                before, after = (self.are(client, spans) for spans in (was, now))
                self.assertEqual({new: before.index(one) for new, one in enumerate(after)
                                  if one in before}, same)

    def are(self, client, spans):
        """The identifiers of the meetings of a computer once these are found, in their order."""
        self.store.set_meetings("acme", client.id, 0, [
            {"start": T0 + first * P, "end": T0 + last * P, "sound": f"{first:064}"}
            for first, last in spans])
        mine = [one for one in self.store.meetings("acme") if one["client"] == client.id]
        self.assertEqual([((one["start"] - T0) // P, (one["end"] - T0) // P) for one in mine],
                         spans)
        return [one["id"] for one in mine]

    def test_a_deletion_goes_by_its_own_rule(self):
        """What the owner keeps of a meeting whose beginning is deleted is not written anew."""
        self.hears("qqqqLLLLLLLqqqq")
        [before] = self.found()
        note = self.recorded(before)
        self.delete(T0 + 3 * P, T0 + 7 * P, keep_notes=True)
        [now] = self.found()
        self.assertNotEqual(before, now)
        self.assertEqual(self.marks(), [(now, "none", None)])
        self.assertEqual(self.store.notes.note("acme", note)["meeting"], before)


class AHandout(MovedCase):
    """Somebody is writing the record of a meeting whose beginning moves meanwhile."""

    def handed_out(self):
        self.now = T0 + 11 * P + 60
        [before] = self.found()
        with self.store.transaction() as db:
            db.execute("INSERT INTO handouts (job, client, meeting, wording, first, last, tries, "
                       "began) VALUES ('acme', ?, ?, ?, ?, ?, 1, ?)",
                       (self.client.id, before, self.wording(before), T0 + 3 * P, T0 + 7 * P,
                        self.now))
        return before

    def ended(self, before, spans):
        """How the handout ended once the meeting is found there, None where it goes on."""
        self.assertEqual(self.found(), {before: spans})
        [row] = self.store._all("SELECT meeting, how FROM handouts")
        self.assertEqual(row["meeting"], before)
        return row["how"]

    def test_it_goes_on_where_the_words_are_the_same(self):
        self.hears("qqqqLLLqqqq")
        before = self.handed_out()
        self.fades(4)
        self.assertIsNone(self.ended(before, (4, 8)))

    def test_it_ends_where_there_are_others_before_them(self):
        self.hears("qqqq.LLqqqq")
        before = self.handed_out()
        self.hears("L", T0 + 4 * P)
        self.assertEqual(self.ended(before, (3, 8)), "gone")

    def test_it_ends_where_the_first_of_them_lie_before_the_meeting(self):
        self.hears("qqqqLLLqqqq")
        [greeted] = self.store.segments("acme", T0 + 3 * P, T0 + 4 * P)
        self.store.heard.write(greeted, {
            "turns": [{"start": 290.0, "end": 292.0, "side": "them", "text": "Good morning."}],
            "seconds": 300.0, "engine": "command", "model": None, "language": "en"})
        before = self.handed_out()
        self.fades(4)
        self.assertEqual(self.ended(before, (4, 8)), "gone")


if __name__ == "__main__":
    unittest.main()
