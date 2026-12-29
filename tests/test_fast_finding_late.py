"""What a file that arrives late, or another judgment of what silence holds, does to a meeting that
the records have already: to its identifier, to its mark and to its row, and what then becomes of
the record that was written of it.

An identifier says when a meeting begins and at which computer. So a meeting keeps it for as long as
it begins with the same period, whatever is found of its end.
"""

import unittest
from unittest import mock

from jobos.server import meetings
from jobos.server.notes import NotesError
from tests.test_fast_finding import Going
from tests.test_server_meetings import LOUD, QUIET, T0, P

WEAK = 280_000
"""A period with some sound: more than six times what silence holds here, and less than six times
what `MORE` holds."""

MORE = 52_000
"""What the silence of another recorder holds in a period."""


class Listed(Going):
    def setUp(self):
        super().setUp()
        self.maker = self.watch.maker = mock.Mock()

    def sound(self, **periods):
        """Files for these periods, `p8=LOUD` for the eighth."""
        for name, far in periods.items():
            self.segment(self.one, int(name[1:]), far=far)

    def silence(self, far, days):
        """The silence of an earlier day arrives late, and is more than that of today. What silence
        holds is the commonest size, so all of the week is judged by this one from now on."""
        for period in range(100):
            self.segment(self.one, period - days * 288, far=far)

    def identifiers(self):
        return [one["id"] for one in self.every()]

    def recorded(self, identifier):
        """Have the transcript of a meeting be ready, and a record written from it."""
        self.store.mark_meeting("acme", identifier, "ready")
        meeting = self.store.meeting("acme", identifier)
        return self.store.notes.write("acme", {
            "kind": "meeting", "title": "The plan", "text": "They agreed on it.",
            "meeting": identifier, "input": meeting["sound"]})[0]

    def records(self):
        """What the list says of the record of each meeting, for one who knows of open ones."""
        listed = meetings.listed(self.store, "acme", settings={}, open=True)
        return [one["record"] for one in self.store.notes.marked("acme", listed)]

    def is_readable(self, note):
        """The record is there as it was written, by its own identifier and by the meeting's."""
        self.assertEqual(self.store.notes.note("acme", note["id"]), note)
        [found], _ = self.store.notes.listed("acme", meeting=note["meeting"])
        self.assertEqual(found["id"], note["id"])


class BeginsAPeriodEarlier(Listed):
    def test_a_period_that_joins_before_a_meeting_gives_it_a_new_identifier(self):
        """The row of the old one goes with its transcript, and the new one has the mark for as long
        as the meeting goes on."""
        self.sound(p9=LOUD)
        [old] = self.at(10, 13)["added"]
        self.sound(p8=LOUD)
        done = self.at(10, 73)
        [new] = self.identifiers()
        self.assertNotEqual(new, old)
        self.assertEqual((done["added"], done["changed"], done["removed"]), ([new], [], [old]))
        self.assertEqual(self.stands(), [(7, 11, True)])
        self.maker.forget.assert_called_once_with("acme", old)
        self.at(12, 120)
        self.assertEqual((self.identifiers(), self.stands()), ([new], [(7, 11, False)]))

    def test_the_record_of_a_meeting_that_was_over_stays_under_the_old_identifier(self):
        self.sound(p9=LOUD)
        [old] = self.at(20)["added"]
        note = self.recorded(old)
        self.sound(p8=LOUD)
        [new] = self.at(20, 60)["added"]
        [meeting] = self.every()
        self.assertEqual((meeting["id"], meeting["state"], meeting["open"], meeting["over_at"]),
                         (new, "waiting", 0, None))
        self.assertEqual(self.records(), ["none"])
        self.is_readable(note)


class JoinsTheNext(Listed):
    def test_two_meetings_that_become_one_stay_under_the_identifier_of_the_first(self):
        """The first was over, and the second goes on. So the first has its mark again."""
        self.sound(p8=LOUD)
        [first] = self.at(9, 13)["added"]
        self.sound(p10=QUIET, p11=LOUD)
        [second] = self.at(12, 13)["added"]
        self.assertEqual(self.stands(), [(7, 10, False), (10, 13, True)])
        self.assertEqual(self.every()[0]["over_at"], T0 + 12 * P + 13)
        note = self.recorded(first)
        self.sound(p9=LOUD)
        done = self.at(12, 73)
        self.assertEqual((done["added"], done["changed"], done["removed"]), ([], [first], [second]))
        [meeting] = self.every()
        self.assertEqual(self.stands(), [(7, 13, True)])
        self.assertEqual((meeting["id"], meeting["state"], meeting["over_at"]),
                         (first, "waiting", None))
        self.assertEqual([call.args for call in self.maker.forget.call_args_list],
                         [("acme", first), ("acme", second)])
        self.assertEqual(self.records(), ["older"])
        self.is_readable(note)

    def test_sound_that_comes_after_the_clock_has_closed_a_meeting_opens_it_again(self):
        """The computer could not deliver for some minutes."""
        self.sound(p8=LOUD)
        [meeting] = self.at(9, 13)["added"]
        self.at(11, 120)
        self.assertEqual(self.stands(), [(7, 10, False)])
        self.sound(p9=QUIET, p10=LOUD)
        self.assertEqual(self.at(11, 130)["changed"], [meeting])
        self.assertEqual((self.identifiers(), self.stands()), ([meeting], [(7, 12, True)]))
        self.assertIsNone(self.every()[0]["over_at"])


class FallsIntoTwo(Listed):
    def test_a_meeting_that_falls_into_two_keeps_its_identifier_for_the_first_part(self):
        """A period in the middle has no sound by the new judgment. The first part is over then,
        and the second goes on. The record is from a time at which only the first was there."""
        self.sound(p8=LOUD)
        [meeting] = self.at(9, 13)["added"]
        self.at(11, 120)
        note = self.recorded(meeting)
        self.sound(p9=QUIET, p10=WEAK, p11=QUIET, p12=LOUD)
        self.at(13, 13)
        self.assertEqual(self.stands(), [(7, 14, True)])
        self.maker.forget.reset_mock()
        self.silence(MORE, days=3)
        done = self.at(13, 73)
        first, second = self.identifiers()
        self.assertEqual((done["added"], done["changed"], done["removed"]),
                         ([second], [meeting], []))
        self.assertEqual((first, self.stands()), (meeting, [(7, 10, False), (11, 14, True)]))
        self.assertEqual([one["over_at"] for one in self.every()], [T0 + 13 * P + 73, None])
        self.maker.forget.assert_called_once_with("acme", meeting)
        self.assertEqual(self.records(), ["older", "none"])
        self.is_readable(note)


class IsNoLongerFound(Listed):
    def test_a_floor_that_moves_withdraws_a_listed_meeting(self):
        """Also one that goes on. Nothing of it is left that would be looked at again."""
        self.sound(p8=WEAK)
        [meeting] = self.at(9, 13)["added"]
        self.assertEqual(self.stands(), [(7, 10, True)])
        self.silence(MORE, days=3)
        done = self.at(9, 73)
        self.assertEqual((done["added"], done["changed"], done["removed"]), ([], [], [meeting]))
        self.assertEqual((self.every(), self.store.sound_clients()), ([], []))
        self.maker.forget.assert_called_once_with("acme", meeting)
        # The silence of two more days is like that of today, and with it the meeting is found as it
        # was. It has its identifier again, and its mark is of the moment.
        for days in (4, 5):
            self.silence(QUIET, days=days)
        self.assertEqual(self.at(9, 133)["added"], [meeting])
        self.assertEqual(self.stands(), [(7, 10, True)])

    def test_a_meeting_that_is_no_longer_found_leaves_its_record_readable(self):
        self.sound(p8=WEAK)
        [meeting] = self.at(20)["added"]
        note = self.recorded(meeting)
        self.assertEqual(self.records(), ["current"])
        self.silence(MORE, days=3)
        self.assertEqual(self.at(20, 60)["removed"], [meeting])
        self.is_readable(note)
        with self.assertRaises(NotesError) as refused:
            self.store.notes.write("acme", {key: note[key] for key in
                                            ("kind", "title", "text", "meeting", "input")})
        self.assertEqual(refused.exception.code, "no_meeting", "but none is written of it anew")


if __name__ == "__main__":
    unittest.main()
