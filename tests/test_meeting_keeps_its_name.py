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

    def fades(self, period):
        """What was heard in this period counts for quiet from now on."""
        first = T0 + period * P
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
        """A record of this meeting as it is now. The identifier of the note."""
        meeting = self.store.meeting("acme", identifier)
        return self.written("meeting", "The plan", meeting=identifier, input=meeting["sound"],
                            wording=self.wording(identifier))["id"]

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
