"""What a deletion of a stretch does with statements (`jobos.server.statements.gone_with` and
`take_out`, and `jobos.server.deletion`)."""

import unittest
from unittest import mock

from jobos.server import deletion, meetings, statements
from jobos.server.statements import wording_of
from tests.statements_case import CREW, NEVER, P, PILOT, SAID, SIGNS, T0, Case

TEXT = "The two northern yards.\n\nNo delivery after 16:00 on Fridays, says Ada."


def said(*moments: tuple[float, float]) -> tuple:
    """A transcript in which each turn begins and ends at these seconds of the meeting, and says of
    itself which one it is."""
    return tuple((first, round(last - first, 2), "me", f"this is number {number} of them")
                 for number, (first, last) in enumerate(moments))


def nth(which: int) -> dict:
    """The statement that rests on that turn."""
    return {"kind": "fact", "text": f"{which}", "quote": f"this is number {which} of them"}


class DeletionCase(Case):
    def texts(self) -> list[str]:
        """The texts of the statements that are there, also of those that were withdrawn, in the
        order in which they were written."""
        return [row["text"] for row in self.rows()]

    def one_gone(self, meeting: dict, second: float, **more) -> dict:
        """The recording goes that holds this second of a meeting."""
        moment = int(meeting["start"] + second)
        return self.delete(moment, moment + 1, **more)

    def corrected(self, meeting: dict, *given: dict, was: tuple[str, ...]) -> list[dict]:
        """Statements of a meeting that had these texts before the person corrected them."""
        first = self.stated(meeting, *({**one, "text": text}
                                       for one, text in zip(given, was, strict=True)))
        return [self.store.statements.correct("acme", one["id"], {"text": to["text"]}, "command")
                for one, to in zip(first, given, strict=True)]


class WhichGo(DeletionCase):
    def test_a_statement_goes_with_the_recording_that_its_words_were_heard_in(self):
        """A withdrawn one too, and what each was before a change."""
        meeting = self.met()
        self.corrected(meeting, PILOT, CREW, was=("The pilot starts.", "Send the list."))
        [signs] = self.stated(meeting, SIGNS)
        self.store.statements.withdraw("acme", signs["id"], "command")
        self.assertEqual(self.one_gone(meeting, 701)["recordings"], 1)
        self.assertEqual(self.texts(), [CREW["text"]])
        self.assertEqual([row["text"] for row in self.rows("statement_changes")],
                         ["Send the list."])
        self.assertEqual(self.store.deletions("acme")[0]["statements"], 2)

    def test_looking_at_the_plan_takes_nothing(self):
        meeting = self.met()
        self.stated(meeting, PILOT, whole=True)
        before = self.rows(), self.rows("statement_readings")
        self.plan(T0, T0 + 9 * P)
        self.assertEqual((self.rows(), self.rows("statement_readings")), before)

    def test_a_quote_across_the_border_of_two_recordings_goes_with_either_and_one_beside_it_stays(
            self):
        """The time of a word can be off by three seconds, and whole seconds are counted. The sound
        of each recording ends where the next one begins."""
        border = 2 * P
        moments = said((border - 2, border + 2), (border - 20, border - 4),
                       (border + 4, border + 9), (border - 20, border - 2.5),
                       (border + 3.5, border + 9))
        for second, left in ((border - 100, ["1", "2"]), (border + 100, ["1", "2"])):
            meeting = self.met(T0 if second < border else T0 + 30 * P, said=moments)
            self.stated(meeting, *map(nth, range(5)))
            self.one_gone(meeting, second)
            with self.subTest(second=second - border):
                # Those that lie in the recording that went have gone as well.
                gone = {"1", "3"} if second < border else {"2", "4"}
                self.assertEqual(self.texts(), [text for text in left if text not in gone])
            self.delete(meeting["start"] - 5 * P, meeting["end"] + 5 * P)
            self.assertEqual(self.texts(), [])

    def test_a_long_quote_goes_with_a_recording_that_it_only_reaches_into(self):
        """Which can begin long before its first word and end long after its last."""
        meeting = self.met(said=said((10, 3 * P + 10)))
        self.stated(meeting, nth(0))
        for second, goes in ((5, 1), (P + 5, 1), (3 * P + 5, 1), (4 * P + 5, 0)):
            with self.subTest(second=second):
                self.assertEqual(len(self.going(meeting, second)), goes)

    def going(self, meeting: dict, second: float) -> list[dict]:
        """The statements that a deletion of that second would take."""
        moment = int(meeting["start"] + second)
        with self.store.transaction() as db:
            return self.deletions._plan(db, "acme", moment, moment + 1, None, False,
                                        []).stated["statements"]

    def test_the_plan_has_the_kind_and_the_text_of_each_in_the_order_of_their_times(self):
        meeting = self.met()
        with mock.patch.object(statements.Statements, "_free",
                               side_effect=["s_1", "s_3", "s_2", "s_4"]):
            crew, pilot, signs = self.stated(meeting, CREW, PILOT, SIGNS)
            self.stated(self.met(T0 + 30 * P), SIGNS)
        with self.store.transaction() as db:
            plan = self.deletions._plan(db, "acme", T0, T0 + 9 * P, None, False, [])
        self.assertEqual(plan.stated["statements"], [
            {key: one[key] for key in ("id", "kind", "text")} for one in (pilot, signs, crew)])

    def test_a_meeting_made_shorter_cut_in_two_or_renamed_loses_the_same_statements(self):
        """The meeting is not asked for its identifier, its beginning or its end."""
        for number, changes in enumerate((
                (), ('UPDATE meetings SET "end" = start + 300',),
                ("UPDATE meetings SET id = '20260314T1030-ffff', start = start + 300",),
                ('UPDATE meetings SET "end" = start + 300',
                 'INSERT INTO meetings (job, id, client, start, "end", sound, state, changed_at) '
                 "SELECT job, id || '0', client, start + 900, start + 1500, sound, state, "
                 "changed_at FROM meetings"),
                ("DELETE FROM meetings",))):
            meeting = self.met(T0 + number * 12 * P)
            self.stated(meeting, PILOT, CREW)
            with self.store.transaction() as db:
                for change in changes:
                    db.execute(change)
            self.one_gone(meeting, 701)
            with self.subTest(changes=changes):
                self.assertEqual(self.texts(), [CREW["text"]])
            self.delete(meeting["start"] - 2 * P, meeting["end"] + 2 * P)
            self.assertEqual((self.texts(), self.store.meetings("acme")), ([], []))

    def test_the_other_computer_of_the_same_meeting_keeps_its_statements(self):
        meeting, tower = self.met(), self.paired("tower")
        other = self.met(client=tower)
        self.stated(meeting, PILOT)
        self.stated(other, {**PILOT, "text": "It starts."})
        self.one_gone(meeting, 701, clients=[self.client.id])
        self.assertEqual(self.texts(), ["It starts."])
        self.stated(self.met(T0 + 30 * P), PILOT)
        self.now = T0 + 45 * P
        self.asks(tower, T0, T0 + 40 * P)
        self.assertEqual(self.texts(), [PILOT["text"]], "a computer takes those of its own")

    def test_another_job_keeps_its_statements(self):
        self.store.add_job("globex")
        meeting = self.met()
        self.stated(meeting, PILOT)
        with self.store.transaction() as db:
            db.execute("UPDATE statements SET job = 'globex'")
        self.one_gone(meeting, 701)
        self.assertEqual((self.texts(), self.store.deletions("acme")[0]["statements"]),
                         ([PILOT["text"]], 0))

    def test_statements_for_a_day_and_from_a_document_stay_and_so_do_all_with_keep_notes(self):
        meeting = self.met()
        note = self.store.notes.write("acme", {"kind": "document", "title": "Yards",
                                               "text": TEXT})[0]
        late = {"kind": "constraint", "text": "Nothing after 16:00.",
                "quote": "no delivery after 16:00", "day": "2026-03-14"}
        own = {"kind": "fact", "text": "The gate has a new code."}
        self.write(writer="chat", document=note["id"], wording=wording_of(TEXT),
                   statements=[late])
        self.write(writer="chat", day="2026-03-14", statements=[own])
        self.stated(meeting, PILOT, whole=True)
        self.recorded(meeting)
        kept = [late["text"], own["text"]]
        self.assertEqual(self.one_gone(meeting, 701, keep_notes=True)["notes"], 0)
        self.assertEqual(self.texts(), [*kept, PILOT["text"]])
        self.assertEqual(self.store.deletions("acme")[0]["statements"], 0)
        self.stated(self.met(T0 + 30 * P), CREW)
        self.delete(T0, T0 + 40 * P)
        self.assertEqual(self.texts(), [*kept, PILOT["text"]])

    def recorded(self, meeting: dict) -> None:
        self.store.notes.write("acme", {"kind": "meeting", "title": "The pilot", "text": "Said.",
                                        "meeting": meeting["id"], "input": meeting["sound"]})

    def test_a_statement_goes_without_the_picture_of_its_time_and_stays_without_it(self):
        """Only the sound is asked: words were heard in it, and in no picture."""
        meeting = self.met()
        self.stated(meeting, PILOT)
        moment = meeting["start"] + 700
        with self.store.transaction() as db:
            db.execute("UPDATE segments SET track = 'v' WHERE start <= ? AND ended >= ?",
                       (moment, moment))
        self.assertEqual(self.one_gone(meeting, 700)["recordings"], 1)
        self.assertEqual(self.texts(), [PILOT["text"]])


class WhatIsTold(DeletionCase):
    NUMBERS = ("number", "removed", "recordings", "bytes", "meetings", "notes", "statements",
               "downloads", "work", "replies", "unfinished")

    def test_the_answer_names_the_number_also_where_it_is_none(self):
        """The owner is shown the kind and the text of each before it goes. A recorded computer is
        given the number alone."""
        meeting = self.met()
        pilot, _ = self.stated(meeting, PILOT, CREW)
        whole = (T0, T0 + 9 * P)
        within = int(meeting["start"] + 701), int(meeting["start"] + 702)
        for (first, last), more, goes in (
                (within, {}, [pilot]), (within, {"keep_notes": True}, []),
                (within, {"clients": [self.paired("tower").id]}, []),
                ((T0 - 3 * P, T0 - 2 * P), {}, [])):
            with self.subTest(first=first - T0, more=more):
                plan = self.plan(first, last, **more)
                self.assertEqual((plan["statements"], plan["plan"]["statements"]), (len(goes), [
                    {key: one[key] for key in ("id", "kind", "text")} for one in goes]))
        gone = self.one_gone(meeting, 701)
        self.assertEqual((gone["statements"], gone["plan"]["statements"][0]["text"]),
                         (1, PILOT["text"]))
        self.now += 60
        for count in (1, 0):
            answer = self.asks(self.client, *whole)
            # What leaves the list of tasks with its statement is counted by the first answer alone.
            names = self.NUMBERS + ("promises",) * count
            self.assertEqual((sorted(answer), answer["statements"]), (sorted(names), count))
        self.assertEqual([one["statements"] for one in deletion.listed(self.store, "acme")],
                         [0, 1, 1])

    def test_the_log_of_the_server_counts_them_and_has_no_text(self):
        meeting = self.met()
        self.stated(meeting, PILOT)
        with self.assertLogs("jobos.server", "INFO") as logged:
            self.one_gone(meeting, 701)
        self.assertIn("1 recordings, 100 bytes, 1 meetings, 0 notes, 1 statements",
                      logged.output[0])
        self.assertNotIn(PILOT["text"], "".join(logged.output))


class WhatWasRead(DeletionCase):
    def test_a_meeting_that_lost_a_part_is_not_read_again_and_one_that_went_leaves_no_reading(self):
        self.now = T0 - 60
        self.store.job_settings.change("acme", {"read_meetings": True}, "command")
        self.now = T0 + 6 * 3600
        meeting = self.met(periods="qqqLLLLqqqq",
                           said=(*SAID, (4 * P + 10, 2, "them", "Until Monday then.")))
        other = self.met(T0 + 30 * P)
        for one in (meeting, other):
            self.stated(one, PILOT, writer="pass")
        [first, second] = self.rows("statement_readings")
        self.one_gone(meeting, 4 * P + 10)
        [left, _] = self.store.meetings("acme")
        self.assertLess(left["end"], meeting["end"])
        self.assertEqual(self.rows("statement_readings"), [first, second])
        self.store.notes.write("acme", {"kind": "meeting", "title": "The pilot", "text": "Said.",
                                        "meeting": left["id"], "input": left["sound"]})
        [marked, _] = self.store.statements.marked("acme", self.store.notes.marked(
            "acme", meetings.listed(self.store, "acme")))
        self.assertEqual((marked["record"], marked["statements"], marked["to_read"]),
                         ("current", "older", False))
        self.delete(T0, T0 + 12 * P)
        self.assertEqual(self.rows("statement_readings"), [second])
        self.assertEqual(self.texts(), [PILOT["text"]])

    def test_one_of_which_nothing_could_be_taken_goes_too_and_also_with_keep_notes(self):
        meeting = self.met()
        self.quoted(meeting, NEVER, writer="chat", whole=True)
        self.assertEqual(len(self.rows("statement_readings")), 1)
        self.delete(T0, T0 + 9 * P, keep_notes=True)
        self.assertEqual(self.rows("statement_readings"), [])

    def test_one_that_a_meeting_beside_the_stretch_covers_stays(self):
        """The meeting that was read ended later then, and what was after it is deleted."""
        meeting = self.met()
        self.quoted(meeting, whole=True)
        with self.store.transaction() as db:
            db.execute('UPDATE statement_readings SET last = last + ?', (P,))
        self.delete(meeting["end"], meeting["end"] + 10)
        self.assertEqual(len(self.rows("statement_readings")), 1)
        [still] = self.store.meetings("acme")
        self.assertEqual(still, {**still, "id": meeting["id"], "state": "ready"})

    def test_one_whose_meeting_is_gone_stays_where_the_stretch_is_elsewhere(self):
        self.quoted(self.met(), whole=True)
        self.day(self.client, T0 + 30 * P, "q")
        with self.store.transaction() as db:
            db.execute("DELETE FROM meetings")
        self.delete(T0 + 30 * P, T0 + 31 * P)
        self.assertEqual(len(self.rows("statement_readings")), 1)

    def test_the_other_computer_keeps_what_was_read_of_it(self):
        meeting, tower = self.met(), self.paired("tower")
        other = self.met(client=tower)
        for one in (meeting, other):
            self.quoted(one, whole=True)
        self.delete(T0, T0 + 9 * P, clients=[self.client.id])
        self.assertEqual([row["client"] for row in self.rows("statement_readings")], [tower.id])


class WhatIsLeftInTheFiles(DeletionCase):
    LENGTHS = (185, 97, 222, 353, 44, 57, 440, 294, 68, 207, 318, 49, 485, 279, 129, 39, 64, 242,
               234, 55, 143, 66, 302, 237, 50, 443, 309, 83, 134, 342)
    """The lengths of the texts of thirty statements."""

    def holding(self, *marks: str) -> list[str]:
        """Which of these texts can be read in the files of the records, whoever opens them."""
        held = b"".join(path.read_bytes() for path in self.data.glob("server.db*"))
        return [mark for mark in marks if mark.encode() in held]

    def test_the_words_of_a_statement_that_went_are_in_no_file_of_the_records(self):
        """Neither its text nor its quote, and nothing of what it was before."""
        meeting = self.met()
        pilot, crew = self.corrected(meeting, PILOT, CREW,
                                     was=("The pilot is to start.", "Send the list."))
        goes = (PILOT["text"], pilot["quote"], "The pilot is to start.")
        stays = (CREW["text"], crew["quote"], "Send the list.")
        self.assertEqual(self.holding(*goes, *stays), [*goes, *stays])
        self.one_gone(meeting, 701)
        self.assertEqual(self.holding(*goes, *stays), list(stays))

    def test_no_copy_stays_that_sqlite_left_in_the_unused_part_of_a_page(self):
        """The first six removals have SQLite move rows from page to page. A copy of the text of the
        seventh is then left where the end of its own row overwrites nothing. The time is one with
        a fraction, as a clock gives it: SQLite keeps a whole number in fewer bytes."""
        self.now += 0.123
        written = []
        for begin in (0, 20):
            answers = self.write(writer="chat", day="2026-03-14", statements=[
                {"kind": "fact", "text": f"<{which:02}>".ljust(length, "x")}
                for which, length in enumerate(self.LENGTHS)][begin:begin + 20])
            written += [answer["written"] for answer in answers]
        gone = (20, 18, 1, 28, 26, 12, 27)
        for which in gone:
            with self.store.transaction() as db:
                statements.take_out(db, "acme", {"statements": [written[which]], "readings": []})
            self.store.settle()
            self.assertEqual(self.holding(f"<{which:02}>"), [])
        self.assertEqual(self.texts(), [one["text"] for which, one in enumerate(written)
                                        if which not in gone])


if __name__ == "__main__":
    unittest.main()
