"""What was prepared for a meeting, as the records keep it (`jobos.server.preparations`): for which
meeting one is, what a person corrected in it, and by which ways it goes."""

import unittest

from jobos.server import clock, forgetting, front_delete, preparations, text_pass
from jobos.server.notes import NotesError
from jobos.server.refused import Refused
from tests.calendar_case import STAND_UP, Case, at, said
from tests.care_records_case import P

MONDAY_AT_NINE = at("2026-12-28T09:00")
TUESDAY = at("2026-12-29T09:00")
FRIDAY = at("2027-01-01T09:00")
TEXT = "## Say\n- The north shelves are counted."
STANDUP = "Stand-up"
FIXED = "The count is over since Friday."


class PreparedCase(Case):
    def setUp(self):
        super().setUp()
        self.kept = self.store.preparations

    def keep(self, title: str = STANDUP, start: float | None = TUESDAY, text: str = TEXT,
             rests_on=(), since: int = 0, made: float | None = None) -> dict:
        by, now = clock.of(self.store, "acme"), self.now
        self.now = now if made is None else made
        try:
            return self.kept.keep("acme", title, start, preparations.called(title, start, by),
                                  text, rests_on, since)
        finally:
            self.now = now

    def of(self, title: str = STANDUP, start: float | None = TUESDAY) -> dict | None:
        return self.kept.of("acme", title, start)

    def on(self, *days: str) -> None:
        """The calendar has a stand-up at nine on these days, and is read anew for it."""
        self.now += 1
        self.keeps(said(*({**STAND_UP, "day": day} for day in days)), picture=self.now)

    def notes(self) -> list[str]:
        """The titles of the job's notes, the oldest first."""
        return [note["title"] for note in self.store.notes.listed("acme")[0]][::-1]


class WhichMeeting(PreparedCase):
    def test_it_is_a_note_of_a_kind_of_its_own(self):
        held = self.keep()
        [note] = self.store.notes.listed("acme", kind="preparation", whole=True)[0]
        self.assertEqual((note["id"], note["title"], note["text"]),
                         (held["note"], "Stand-up, 2026-12-29 09:00", TEXT))
        self.assertEqual(held, {"note": note["id"], "title": STANDUP, "start": TUESDAY,
                                "made": self.now, "name": note["title"], "text": TEXT,
                                "corrections": []})
        self.assertEqual(self.store.notes.listed("acme", ["shelves"])[0][0]["id"], note["id"])

    def test_no_request_writes_one(self):
        """What it quotes was looked up, and nobody looks up what comes in a request."""
        with self.assertRaises(NotesError) as caught:
            self.store.notes.write("acme", {"kind": "preparation", "title": "A", "text": "B"})
        self.assertEqual(str(caught.exception),
                         "kind is one of brief, meeting, day, fact, document")
        note = self.keep()["note"]
        with self.assertRaises(NotesError) as caught:
            self.store.notes.write("acme", {"kind": "fact", "title": "A", "text": "B", "id": note})
        self.assertEqual(caught.exception.code, "other_kind")

    def test_a_meeting_has_one(self):
        first = self.keep()
        self.now += 60
        second = self.keep(text="Later.")
        self.assertEqual((second["note"], second["made"]), (first["note"], self.now))
        self.assertEqual(self.of(), second)
        self.assertEqual(self.notes(), ["Stand-up, 2026-12-29 09:00"])

    def test_another_title_and_another_time_are_another_meeting(self):
        self.on("2026-12-29", "2027-01-01")
        self.keep()
        for title, start in (("Review", TUESDAY), (STANDUP, FRIDAY), (STANDUP, None)):
            self.assertIsNone(self.of(title, start))
        self.assertIsNotNone(self.of("STAND-UP"))       # a title is compared as a word of a note is
        self.keep(start=FRIDAY)
        self.keep("Review", TUESDAY)
        self.assertEqual(len(self.notes()), 3)
        self.assertEqual([one["title"] for one in self.kept.every("acme")].count(STANDUP), 2)
        self.assertEqual(self.kept.every("other"), [])
        self.assertIsNone(self.kept.of("other", STANDUP, TUESDAY))

    def test_one_of_which_nobody_said_when_it_begins(self):
        """It is known by its title, and has no time in the name of its note."""
        first = self.keep("Call with Lee", None)
        self.assertEqual(first["name"], "Call with Lee")
        self.now += 60
        self.assertEqual(self.keep("Call with lee", None)["note"], first["note"])
        self.assertIsNone(self.of("Call with Lee", TUESDAY))
        self.keep()                 # for a meeting that no calendar has, as one that was moved
        self.assertIsNone(self.of(start=None))

    def test_a_meeting_that_was_moved_takes_it_along(self):
        self.on("2026-12-29")
        held = self.keep()
        self.kept.correct("acme", held["note"], FIXED)
        self.on("2027-01-01")
        self.assertIsNone(self.of())
        self.assertEqual(self.notes(), ["Stand-up, 2027-01-01 09:00"])
        self.now = TUESDAY + 3600           # the older time is over, and the meeting is not
        found = self.of(start=FRIDAY)
        self.assertEqual((found["note"], found["corrections"]), (held["note"], [FIXED]))
        self.assertIn(FIXED, found["text"])

    def test_one_that_is_made_again_after_that(self):
        self.on("2026-12-29")
        held = self.keep()
        self.on("2027-01-01")
        self.now += 60
        moved = self.keep(start=FRIDAY, text="Anew.")
        self.assertEqual((moved["note"], moved["start"]), (held["note"], FRIDAY))
        self.assertEqual(self.notes(), ["Stand-up, 2027-01-01 09:00"])
        self.assertIsNone(self.of())
        self.on("2026-12-29")                           # and back again
        self.assertEqual(self.of()["note"], held["note"])

    def test_the_next_of_a_row_of_meetings_has_none_yet(self):
        """The one of today is still in the calendar, or is over. It was not moved."""
        self.on("2026-12-29", "2027-01-01")
        self.keep()
        self.assertIsNone(self.of(start=FRIDAY))
        self.now = TUESDAY + 60
        self.on("2027-01-01")
        self.assertIsNone(self.of(start=FRIDAY))

    def test_nor_has_it_that_of_one_that_was_called_off(self):
        """The next one stood in the calendar before."""
        self.on("2026-12-29", "2027-01-01")
        held = self.keep()
        self.on("2027-01-01")
        self.assertIsNone(self.of(start=FRIDAY))
        self.on("2026-12-29", "2027-01-01")         # the reading between had left it out
        self.assertEqual(self.of(), held)

    def test_one_of_a_row_is_moved_while_the_others_stand(self):
        self.on("2026-12-29", "2026-12-30", "2026-12-31")
        held = self.keep()
        self.on("2026-12-30", "2026-12-31", "2027-01-01")
        self.assertEqual(self.of(start=FRIDAY)["note"], held["note"])
        for day in ("2026-12-30", "2026-12-31"):
            self.assertIsNone(self.of(start=at(f"{day}T09:00")))

    def test_where_two_came_nobody_can_tell_which(self):
        self.on("2026-12-29")
        held = self.keep()
        self.on("2026-12-30", "2027-01-01")
        self.assertEqual(self.of(), held)
        self.assertIsNone(self.of(start=FRIDAY))

    def test_an_hour_that_a_picture_does_not_show_tells_nothing(self):
        """The meeting of nine can stand there still, and the other can have been there before."""
        early, late = {**STAND_UP, "day": "2026-12-29"}, {**STAND_UP, "day": "2026-12-29",
                                                          "begin": "17:00", "end": "17:15"}
        five = at("2026-12-29T17:00")
        for name, hours, others in (("the later one", ("07:00", "20:00"), ("12:00", "20:00")),
                                    ("the older one", ("07:00", "14:00"), ("07:00", "20:00"))):
            with self.subTest(name):
                for meeting, (begins, ends) in ((early, hours), (late, others)):
                    self.now += 1
                    self.keeps(said(meeting, **{"from": begins, "to": ends}), picture=self.now)
                    if meeting is early:
                        held = self.keep()
                self.assertEqual(self.of(), held)
                self.assertIsNone(self.of(start=five))
                self.on()

    def test_one_that_has_its_own_at_the_new_time_keeps_that(self):
        self.on("2026-12-29")
        self.keep()
        own = self.keep(start=FRIDAY, text="Of Friday.")
        self.on("2027-01-01")
        self.assertEqual(self.of(start=FRIDAY), own)
        self.assertEqual(self.of()["start"], TUESDAY)

    def test_a_reading_that_is_refused_moves_nothing(self):
        self.on("2026-12-29")
        held = self.keep()
        with self.assertRaises(Refused):
            self.keeps(said({**STAND_UP, "day": "2027-01-01"}), picture=self.now - 1)
        self.assertEqual(self.of(), held)

    def test_of_two_that_can_have_been_moved_neither_is_taken(self):
        self.on("2026-12-29", "2026-12-30")
        self.keep()
        self.keep(start=at("2026-12-30T09:00"))
        self.on("2027-01-01")
        self.assertIsNone(self.of(start=FRIDAY))

    def test_the_name_of_its_note_fits_a_title(self):
        by = clock.of(self.store, "acme")
        name = preparations.called("a" * 300, TUESDAY, by)
        self.assertEqual((len(name), name[-18:]), (200, ", 2026-12-29 09:00"))
        self.assertEqual(self.keep("a" * 300)["name"], name)
        self.assertEqual(len(preparations.called("a" * 300, None, by)), 200)


class ForACall(PreparedCase):
    """The one for the meeting that goes on in a call (`Preparations.at`)."""

    def text(self, moment, job="acme"):
        held = self.kept.at(job, moment)
        return held and held["text"]

    def test_the_one_whose_meeting_begins_the_nearest(self):
        self.keep(text="Of nine.")
        self.keep("Review", TUESDAY + 1800, "Of half past.")
        for moment, text in ((TUESDAY - 901, None), (TUESDAY - 900, "Of nine."),
                             (TUESDAY + 899, "Of nine."), (TUESDAY + 901, "Of half past."),
                             (TUESDAY + 1800 + 7199, "Of half past."), (TUESDAY + 9000, None)):
            with self.subTest(moment=moment - TUESDAY):
                self.assertEqual(self.text(moment), text)
        self.assertIsNone(self.text(TUESDAY, "other"))

    def test_the_newest_for_one_without_a_time(self):
        self.keep("Lee", None, "First.", made=self.now - 7201)
        self.assertIsNone(self.text(self.now))
        self.keep("Kim", None, "Second.", made=self.now - 7200)
        self.assertEqual(self.text(self.now), "Second.")
        self.keep("Ada", None, "Third.", made=self.now - 10)
        self.assertEqual(self.text(self.now), "Third.")
        self.keep(start=self.now + 60, text="Of the calendar.")
        self.assertEqual(self.text(self.now), "Of the calendar.")


class WhatWasCorrected(PreparedCase):
    def test_it_stands_at_the_end_and_holds_for_the_next_one(self):
        note = self.keep()["note"]
        held = self.kept.correct("acme", note, "  The count is\nover since Friday. ")
        self.assertEqual(held["text"], f"{TEXT}\n\n## What you corrected\n- {FIXED}")
        held = self.kept.correct("acme", note, "Ada is away.")
        self.assertEqual(held["text"],
                         f"{TEXT}\n\n## What you corrected\n- {FIXED}\n- Ada is away.")
        self.assertEqual(held["corrections"], [FIXED, "Ada is away."])
        self.now += 60
        self.assertEqual(self.keep(text="Anew.")["text"],
                         f"Anew.\n\n## What you corrected\n- {FIXED}\n- Ada is away.")
        self.assertEqual(self.store.notes.note("acme", note)["text"], self.of()["text"])

    def test_one_that_came_while_the_agent_wrote_is_kept(self):
        """It is looked up when the text is kept, and not before the agent is asked."""
        note = self.keep()["note"]
        self.kept.correct("acme", note, FIXED)
        self.assertEqual(self.keep(text="Written meanwhile.")["corrections"], [FIXED])

    def test_there_are_so_many_and_each_is_so_long(self):
        note = self.keep()["note"]
        for number in range(preparations.CORRECTIONS):
            self.kept.correct("acme", note, "a" * 501)
        self.assertEqual({len(one) for one in self.of()["corrections"]}, {500})
        with self.assertRaises(Refused) as caught:
            self.kept.correct("acme", note, "One more.")
        self.assertEqual((caught.exception.status, str(caught.exception)),
                         (409, "This has 20 corrections already, and no room for more."))

    def test_of_one_that_is_gone(self):
        note = self.keep()["note"]
        self.store.notes.remove("acme", note)
        for job in ("acme", "other"):
            with self.assertRaises(Refused) as caught:
                self.kept.correct(job, note, FIXED)
            self.assertEqual((caught.exception.status, str(caught.exception)),
                             (404, "That preparation is not there any more."))
        self.assertIsNone(self.of())


class HowItGoes(PreparedCase):
    def fact(self, title: str = "Shelves") -> str:
        return self.store.notes.write("acme", {"kind": "fact", "title": title,
                                               "text": "The north shelves are counted."})[0]["id"]

    def test_with_a_note_that_it_quotes(self):
        quoted, other = self.fact(), self.fact("Other")
        self.keep(rests_on=[quoted, quoted])
        self.keep("Review", text="Of none.")
        self.store.notes.remove("acme", other)
        self.assertEqual(len(self.kept.every("acme")), 2)
        self.store.notes.remove("acme", quoted)
        self.assertEqual([one["title"] for one in self.kept.every("acme")], ["Review"])
        self.assertEqual(self.notes(), ["Review, 2026-12-29 09:00"])

    def test_with_a_statement_that_it_quotes(self):
        [answer] = self.store.statements.write("acme", {"day": "2026-12-28", "statements": [
            {"kind": "fact", "text": "The north shelves are counted."}]},
            self.data, clock.of(self.store, "acme"), person=True)["answers"]
        stated = answer["written"]["id"]
        self.keep(rests_on=[stated])
        self.store.statements.remove("acme", stated)
        self.assertEqual(self.kept.every("acme"), [])

    def test_with_what_was_recorded_since_then(self):
        """It can hold words of all that was there when it was made."""
        start = self.now - self.now % P - P
        self.deliver(self.client, start, start + P - 1)
        self.keep(made=start - 301)         # more than a clock can be ahead
        held = self.keep("Review", made=start - 300)
        self.assertEqual(self.plan(start + 10, start + 20)["plan"]["preparations"],
                         [{"id": held["note"], "title": "Review, 2026-12-29 09:00"}])
        self.assertEqual(self.plan(start + 10, start + 20, keep_notes=True)["plan"]
                         ["preparations"], [])
        self.assertEqual(len(self.kept.every("acme")), 2)
        self.delete(start + 10, start + 20)
        self.assertEqual(self.notes(), ["Stand-up, 2026-12-29 09:00"])
        written = b"".join(path.read_bytes() for path in self.data.glob("server.db*"))
        self.assertNotIn(b"Review, 2026-12-29", written)

    def test_since_then_is_since_the_first_recording_that_goes(self):
        """The whole recording goes, and not the seconds alone that were named."""
        start = self.now - self.now % P - P
        self.deliver(self.client, start, start + P - 1)
        self.keep(made=start - 300)
        self.delete(start + P - 20, start + P - 10)
        self.assertEqual(self.kept.every("acme"), [])

    def test_of_several_stretches_each_is_named_once(self):
        held = self.keep()
        plan = self.plan(int(self.now) - 30, int(self.now) - 20)
        self.assertEqual(front_delete._as_one([plan, plan])["plan"]["preparations"],
                         [{"id": held["note"], "title": held["name"]}])

    def test_a_week_after_its_meeting(self):
        def passes():
            reader = text_pass.Pass(self.store, self.archive, self.state,
                                    {"screen_text": {"engine": "off"}})
            self.addCleanup(reader.end)
            reader.look()

        self.keep()
        self.keep("Lee", None)
        self.now += 7 * 86400
        passes()
        self.assertEqual(len(self.notes()), 2)
        self.now += 0.5
        passes()
        self.assertEqual(self.notes(), ["Stand-up, 2026-12-29 09:00"])
        self.now = TUESDAY + 7 * 86400 + 0.5
        passes()
        self.assertEqual((self.notes(), self.kept.every("acme")), ([], []))


class WhatWentMeanwhile(PreparedCase):
    """The agent is at it for minutes, and can have read what is deleted by the end."""

    def test_after_a_deletion_nothing_is_kept(self):
        with self.store.transaction() as db:
            since = forgetting.newest(db, "acme")
        self.keep(since=since)
        self.delete(int(self.now) - 7000, int(self.now) - 6900)
        with self.assertRaises(Refused) as caught:
            self.keep(text="Of what is deleted.", since=since)
        self.assertEqual((caught.exception.status, str(caught.exception)),
                         (409, preparations.GONE))
        self.assertIsNone(self.of())
        with self.store.transaction() as db:
            since = forgetting.newest(db, "acme")
        self.assertEqual(self.keep(since=since), self.of())

    def test_nor_where_a_source_was_removed(self):
        quoted = self.store.notes.write("acme", {"kind": "fact", "title": "A", "text": "B"})[0]
        self.keep(rests_on=[quoted["id"]])
        self.store.notes.remove("acme", quoted["id"])
        with self.assertRaises(Refused):
            self.keep(rests_on=[quoted["id"]])
        self.assertEqual(self.notes(), [])


if __name__ == "__main__":
    unittest.main()
