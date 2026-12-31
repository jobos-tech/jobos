"""The notes of a job as the records keep them: what a note is, which write replaces which
note, how notes are listed and found, and that two jobs never see each other's."""

import contextlib
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.server import notes as notes_module
from jobos.server import retention
from jobos.server import store as store_module
from jobos.server.archive import Archive
from jobos.server.notes import Notes, NotesError
from jobos.server.store import Store, StoreError

T0 = 1773483300.0   # 2026-03-14 10:15:00 UTC
MEETING = "20260314T1015-ab12"
NEXT_MEETING = "20260315T0900-ab12"
INPUT, LATER_INPUT = "3f" * 32, "9a" * 32
DAY = "2026-03-14"

MEETINGS = ("CREATE TABLE meetings (job TEXT NOT NULL, id TEXT NOT NULL, state TEXT NOT NULL, "
            "sound TEXT NOT NULL, open INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (job, id))")
"""As much of the store's table of meetings as the notes ask of it."""

WHOLE = {"id", "kind", "title", "text", "characters", "meeting", "input", "day", "created",
         "changed"}


class Clock:
    """The server's clock, set by the test."""

    def __init__(self, now=T0):
        self.now = now

    def __call__(self):
        return self.now


class Failing:
    """A connection on which every statement that begins with one of `starts` fails, the
    first time it is sent or, with `always`, each time. With `ends` the failure ends the
    transaction as well, as that of a full disk does. `sent` is every statement it got."""

    def __init__(self, connection, *starts, always=False, ends=False):
        self.connection, self.starts = connection, list(starts)
        self.always, self.ends, self.sent = always, ends, []

    @property
    def in_transaction(self):
        return self.connection.in_transaction

    def execute(self, statement, values=()):
        self.sent.append(statement)
        for start in self.starts:
            if statement.startswith(start):
                if not self.always:
                    self.starts.remove(start)
                if self.ends:
                    self.connection.execute("ROLLBACK")
                raise sqlite3.OperationalError(f"disk I/O error at {start}")
        return self.connection.execute(statement, values)


class Recording:
    """A connection that keeps every statement that is sent to it, with its values."""

    def __init__(self, connection):
        self.connection, self.sent = connection, []

    @property
    def in_transaction(self):
        return self.connection.in_transaction

    def execute(self, statement, values=()):
        self.sent.append((statement, values))
        return self.connection.execute(statement, values)


def brief(text="Acme Ltd makes anvils.", **more):
    return {"kind": "brief", "title": "Brief", "text": text, **more}


def meeting(text="The week was planned.", title="Weekly planning", **more):
    return {"kind": "meeting", "title": title, "text": text, "meeting": MEETING,
            "input": INPUT, **more}


def day(text="Two meetings and a delivery.", title="A day of deliveries", **more):
    return {"kind": "day", "title": title, "text": text, "day": DAY, **more}


def fact(text="The build runs every night.", title="Builds", **more):
    return {"kind": "fact", "title": title, "text": text, **more}


def document(text="How anvils are tested.", title="handbook.txt", **more):
    return {"kind": "document", "title": title, "text": text, **more}


class NotesCase(unittest.TestCase):
    """Notes over a plain SQLite file, opened as the server's store opens its own. The jobs
    `acme` and `globex` both have a meeting of the same identifier. The transcript of each
    meeting is ready, and was made from `INPUT`."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "server.db"
        self.connection = sqlite3.connect(self.path, check_same_thread=False,
                                          isolation_level=None)
        self.addCleanup(self.connection.close)
        self.connection.row_factory = sqlite3.Row
        # Nothing here has to outlast a power cut, and waiting for the disk is most of the time.
        self.connection.execute("PRAGMA synchronous = OFF")
        self.connection.execute(MEETINGS)
        for job, identifier in (("acme", MEETING), ("globex", MEETING), ("acme", NEXT_MEETING)):
            self.connection.execute("INSERT INTO meetings (job, id, state, sound) "
                                    "VALUES (?, ?, 'ready', ?)", (job, identifier, INPUT))
        notes_module.install(self.connection)
        self.clock = Clock()
        self.notes = Notes(self.connection, threading.RLock(), clock=self.clock)

    def write(self, body, job="acme"):
        return self.notes.write(job, body)

    def made_anew(self, sound):
        """The transcript of the meeting of `acme` was made anew, from this sound."""
        self.connection.execute("UPDATE meetings SET sound = ? WHERE job = 'acme' AND id = ?",
                                (sound, MEETING))

    def later(self, seconds=60):
        self.clock.now += seconds

    def refused(self, code, call, *args, **kwargs):
        """That the call is refused with this word. Returns the sentence of the refusal."""
        with self.assertRaises(NotesError) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code, str(caught.exception))
        self.assertTrue(str(caught.exception))
        return str(caught.exception)

    def rows(self, job="acme"):
        """The notes of a job as the file holds them."""
        return [dict(row) for row in self.connection.execute(
            "SELECT * FROM notes WHERE job = ? ORDER BY id", (job,))]


class Writing(NotesCase):
    def test_a_fact_is_added_and_given_whole(self):
        note, replaced = self.write(fact("The build runs every night.", "Builds"))
        self.assertFalse(replaced)
        self.assertRegex(note["id"], r"\An_[0-9a-f]{12}\Z")
        self.assertEqual(note, {
            "id": note["id"], "kind": "fact", "title": "Builds",
            "text": "The build runs every night.", "characters": 27, "meeting": None,
            "input": None, "day": None, "created": T0, "changed": T0})

    def test_a_note_says_which_meeting_or_which_day_it_is_the_record_of(self):
        of_meeting, _ = self.write(meeting())
        self.assertEqual((of_meeting["meeting"], of_meeting["input"], of_meeting["day"]),
                         (MEETING, INPUT, None))
        of_day, _ = self.write(day())
        self.assertEqual((of_day["meeting"], of_day["input"], of_day["day"]), (None, None, DAY))
        for note in (of_meeting, of_day, self.write(brief())[0], self.write(document())[0]):
            self.assertEqual(set(note), WHOLE)

    def test_every_fact_and_every_document_is_a_note_of_its_own(self):
        for body in (fact(), document()):
            first, replaced = self.write(body)
            second, again = self.write(body)
            self.assertEqual((replaced, again), (False, False))
            self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(len(self.rows()), 4)

    def test_the_brief_a_meetings_note_and_a_days_note_written_twice_are_one_note_each(self):
        for first, second in (
                (brief("Acme Ltd makes anvils."), brief("Acme Ltd makes and sells anvils.")),
                (meeting("The week was planned."),
                 meeting("The month was planned.", "Planning", input=LATER_INPUT)),
                (day("Two meetings."), day("Three meetings.", "A full day"))):
            with self.subTest(kind=first["kind"]):
                self.clock.now = T0
                added, replaced = self.write(first)
                self.assertFalse(replaced)
                self.clock.now = T0 + 60
                self.made_anew(second.get("input", INPUT))
                again, replaced = self.write(second)
                self.assertTrue(replaced)
                self.assertEqual((again["id"], again["created"], again["changed"]),
                                 (added["id"], T0, T0 + 60))
                self.assertEqual((again["title"], again["text"]),
                                 (second["title"], second["text"]))
                self.assertEqual(again["input"], second.get("input"))
                self.assertEqual(self.notes.note("acme", added["id"]), again)
                self.assertEqual([row["id"] for row in self.rows()
                                  if row["kind"] == first["kind"]], [added["id"]])
        self.assertEqual(len(self.rows()), 3)

    def test_another_meeting_and_another_day_have_notes_of_their_own(self):
        first, _ = self.write(meeting())
        second, replaced = self.write(meeting(meeting=NEXT_MEETING))
        self.assertFalse(replaced)
        self.assertNotEqual(first["id"], second["id"])
        first, _ = self.write(day())
        second, replaced = self.write(day(day="2026-03-15"))
        self.assertFalse(replaced)
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(len(self.rows()), 4)

    def test_the_last_day_is_the_last_by_its_date_and_not_by_its_change(self):
        self.write(fact())
        self.write(day(day="2026-03-16"), "globex")
        self.assertIsNone(self.notes.last_day("acme"))
        for one in ("2026-03-15", "2026-02-28", "2026-03-14"):
            self.write(day(day=one, text=f"What was done on {one}."))
        found = self.notes.last_day("acme")
        self.assertEqual((found["day"], found["text"]),
                         ("2026-03-15", "What was done on 2026-03-15."))

    def test_a_fact_and_a_document_written_with_an_id_get_the_new_title_and_text(self):
        for body in (fact(), document()):
            self.clock.now = T0
            added, _ = self.write(body)
            self.clock.now = T0 + 60
            again, replaced = self.write({**body, "title": "Anew", "text": "Other words.",
                                          "id": added["id"]})
            self.assertTrue(replaced)
            self.assertEqual(again, {**added, "title": "Anew", "text": "Other words.",
                                     "characters": 12, "changed": T0 + 60})
        self.assertEqual(len(self.rows()), 2)

    def test_an_id_names_a_note_of_this_job_and_of_the_kind_given(self):
        ours, _ = self.write(document())
        only, _ = self.write(brief())
        theirs, _ = self.write(fact(), job="globex")
        before = self.rows() + self.rows("globex")
        said = self.refused("no_note", self.write, fact(id="n_000000000000"))
        self.assertIn("n_000000000000", said)
        self.refused("no_note", self.write, fact(id=theirs["id"]))
        said = self.refused("other_kind", self.write, fact(id=ours["id"]))
        self.assertIn("document", said)
        self.refused("other_kind", self.write, document(id=only["id"]))
        self.assertEqual(self.rows() + self.rows("globex"), before)

    def test_the_three_kinds_that_are_replaced_by_writing_them_again_take_no_id(self):
        held = [self.write(body)[0] for body in (brief(), meeting(), day())]
        before = self.rows()
        for body, note in zip((brief(), meeting(), day()), held):
            said = self.refused("bad_note", self.write, {**body, "id": note["id"]})
            self.assertIn("again", said)
        self.assertEqual(self.rows(), before)

    def test_a_meetings_note_names_a_meeting_of_this_job(self):
        said = self.refused("no_meeting", self.write, meeting(meeting="20260101T0000-none"))
        self.assertIn("20260101T0000-none", said)
        self.refused("no_meeting", self.write, meeting(meeting=NEXT_MEETING), job="globex")
        self.assertEqual(self.rows() + self.rows("globex"), [])
        self.assertFalse(self.write(meeting(meeting=NEXT_MEETING))[1])

    def test_the_input_is_64_hexadecimal_digits_in_lower_case(self):
        bold_three = "\U0001d7d1"   # a digit to `\d` and to `int`, and none of the sixteen
        for wrong in ("", "f" * 63, "f" * 65, "3F" * 32, "3g" * 32, "3f" * 32 + "\n",
                      " " + "3f" * 31 + "3", bold_three * 64, "0x" + "3f" * 31):
            with self.subTest(input=wrong):
                said = self.refused("bad_note", self.write, meeting(input=wrong))
                self.assertIn("input", said)
        self.assertEqual(self.rows(), [])
        for right in ("0" * 64, "f" * 64, "0123456789abcdef" * 4):
            self.made_anew(right)
            self.assertEqual(self.write(meeting(input=right))[0]["input"], right)

    def test_a_day_is_a_date_that_exists(self):
        bold = str.maketrans("0123456789", "".join(chr(0x1d7ce + n) for n in range(10)))
        for wrong in ("2026-02-30", "2026-13-01", "2026-00-10", "2026-3-14", "20260314",
                      "2026-03-14T10:15", "14-03-2026", "", "2026-03-14\n", " 2026-03-14",
                      "2026-03-14".translate(bold), "0000-01-01", "tomorrow"):
            with self.subTest(day=wrong):
                said = self.refused("bad_note", self.write, day(day=wrong))
                self.assertIn("day", said)
        self.assertEqual(self.rows(), [])
        for right in ("2026-03-14", "2028-02-29", "1999-12-31"):
            self.assertEqual(self.write(day(day=right))[0]["day"], right)

    def test_the_title_loses_the_white_space_around_it_and_the_text_that_at_its_end(self):
        note, _ = self.write(fact("  indented\n\nand more \n\t\n", " \t Builds \n"))
        self.assertEqual((note["title"], note["text"], note["characters"]),
                         ("Builds", "  indented\n\nand more", 20))

    def test_a_title_is_one_to_200_characters_on_one_line(self):
        note, _ = self.write(fact(title="  " + "t" * 200 + "\n"))
        self.assertEqual(note["title"], "t" * 200)
        said = self.refused("bad_note", self.write, fact(title="t" * 201))
        self.assertIn("201", said)
        self.assertIn("200", said)
        for wrong in ("", "   ", "\n", "one\ntwo", "one\rtwo", "one\u2028two", "one\x0btwo"):
            with self.subTest(title=wrong):
                self.assertIn("title", self.refused("bad_note", self.write, fact(title=wrong)))
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.write(fact(title="one\ttwo  three"))[0]["title"],
                         "one\ttwo  three")

    def test_a_text_is_one_to_30000_characters(self):
        long = "\u00e9" * 30_000
        note, _ = self.write(document(long + " \n"))
        self.assertEqual((note["text"], note["characters"]), (long, 30_000))
        said = self.refused("bad_note", self.write, document(long + "x"))
        self.assertIn("30001", said, "how long it is")
        self.assertIn("30000", said, "and how long it may be")
        for wrong in ("", " ", "\n\n\t"):
            with self.subTest(text=wrong):
                self.assertIn("text", self.refused("bad_note", self.write, fact(wrong)))
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.write(fact("x"))[0]["text"], "x")

    def test_a_nul_in_the_title_or_in_the_text_is_refused(self):
        self.assertIn("title", self.refused("bad_note", self.write, fact(title="a\0b")))
        self.assertIn("text", self.refused("bad_note", self.write, fact("a\0b")))
        self.assertIn("NUL", self.refused("bad_note", self.write, fact("\0")))
        self.assertEqual(self.rows(), [])

    def test_half_a_surrogate_pair_is_refused_as_no_text_and_is_not_a_fault(self):
        """JSON can spell half of a pair, and the file cannot hold it."""
        self.write(document())
        [held] = self.rows()
        for body in (fact("cut \ud83d"), fact(title="cut \ude00"), fact(id="n_\ud83d"),
                     meeting(meeting="\ud83d"), meeting(input="\ud83d"), day(day="\ud83d")):
            self.refused("bad_note", self.write, body)
            self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.rows(), [held])
        whole = "whole \U0001f600"
        self.assertEqual(self.write(fact(whole))[0]["text"], whole)

    def test_a_kind_that_is_none_of_the_five_is_refused(self):
        for wrong in ("note", "", "Fact", "facts", None, 5, True, ["fact"], {"fact": 1}):
            with self.subTest(kind=wrong):
                said = self.refused("bad_note", self.write, fact(kind=wrong))
                self.assertIn("kind is one of brief, meeting, day, fact, document", said)
        self.assertIn("kind", self.refused("bad_note", self.write,
                                           {"title": "Builds", "text": "Nightly."}))
        self.assertEqual(self.rows(), [])
        self.assertEqual(notes_module.KINDS,
                         ("brief", "meeting", "day", "fact", "document", "preparation"))

    def test_a_key_that_its_kind_does_not_take_is_refused_and_named(self):
        for body, key in ((fact(day=DAY), "day"), (fact(meeting=MEETING), "meeting"),
                          (document(input=INPUT), "input"), (brief(day=DAY), "day"),
                          (brief(meeting=MEETING, input=INPUT), "meeting"),
                          (meeting(day=DAY), "day"), (day(meeting=MEETING), "meeting"),
                          (day(input=INPUT), "input"), (fact(titel="Builds"), "titel"),
                          (brief(characters=5), "characters"), (fact(created=T0), "created"),
                          (meeting(job="globex"), "job")):
            with self.subTest(kind=body["kind"], key=key):
                self.assertIn(key, self.refused("bad_note", self.write, body))
        self.assertEqual(self.rows(), [])

    def test_a_key_that_its_kind_needs_is_asked_for(self):
        for body, key in ((fact(), "title"), (fact(), "text"), (brief(), "text"),
                          (meeting(), "meeting"), (meeting(), "input"), (day(), "day")):
            with self.subTest(kind=body["kind"], key=key):
                del body[key]
                self.assertIn(key, self.refused("bad_note", self.write, body))
        self.assertEqual(self.rows(), [])

    def test_a_value_that_is_not_text_is_refused(self):
        for body, key in ((fact(), "title"), (fact(), "text"), (fact(), "id"),
                          (meeting(), "meeting"), (meeting(), "input"), (day(), "day")):
            for wrong in (5, None, True, ["words"], {"words": "words"}, 2.5):
                with self.subTest(kind=body["kind"], key=key, value=wrong):
                    said = self.refused("bad_note", self.write, {**body, key: wrong})
                    self.assertIn(key, said)
        self.assertEqual(self.rows(), [])

    def test_what_is_no_object_is_no_note(self):
        for wrong in (None, "a fact", 5, ["fact", "Builds", "Nightly."], [fact()]):
            with self.subTest(body=wrong):
                self.refused("bad_note", self.write, wrong)
        self.assertEqual(self.rows(), [])

    def test_a_write_that_is_refused_leaves_no_note_and_no_open_transaction(self):
        kept, _ = self.write(document())
        before = self.rows()
        for code, body in (("bad_note", fact("")), ("bad_note", fact("x" * 30_001)),
                           ("no_meeting", meeting(meeting="20260101T0000-none")),
                           ("no_note", fact(id="n_000000000000")),
                           ("other_kind", fact(id=kept["id"])),
                           ("bad_note", brief(id=kept["id"]))):
            self.refused(code, self.write, body)
            self.assertFalse(self.connection.in_transaction, body)
            self.assertEqual(self.rows(), before, body)
        _, replaced = self.write(fact())
        self.assertFalse(replaced, "the next write works")
        self.assertEqual(len(self.rows()), 2)

    def test_a_write_takes_the_write_lock_of_the_file_before_it_reads(self):
        """So that what it reads still holds when it writes, also against another
        program that has the file open."""
        other = sqlite3.connect(self.path, isolation_level=None)
        self.addCleanup(other.close)
        self.connection.execute("PRAGMA busy_timeout = 0")
        recording = Recording(self.connection)
        notes = Notes(recording, threading.RLock(), clock=self.clock)
        other.execute("BEGIN IMMEDIATE")
        try:
            with self.assertRaises(sqlite3.OperationalError):
                notes.write("acme", brief())
        finally:
            other.execute("ROLLBACK")
        self.assertEqual([statement for statement, _ in recording.sent], ["BEGIN IMMEDIATE"])
        self.assertFalse(self.connection.in_transaction)
        self.assertFalse(notes.write("acme", brief())[1], "the next write works")

    def test_a_commit_that_fails_leaves_no_note_and_no_open_transaction(self):
        notes = Notes(Failing(self.connection, "COMMIT"), threading.RLock(), clock=self.clock)
        with self.assertRaises(sqlite3.OperationalError):
            notes.write("acme", fact())
        self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.rows(), [])
        note, _ = notes.write("acme", fact())
        self.assertEqual(notes.remove("acme", note["id"]), note)
        self.assertEqual(self.rows(), [])

    def test_a_failure_that_ended_the_transaction_itself_is_not_rolled_back_again(self):
        failing = Failing(self.connection, "INSERT", ends=True)
        notes = Notes(failing, threading.RLock(), clock=self.clock)
        with self.assertRaises(sqlite3.OperationalError) as caught:
            notes.write("acme", fact())
        self.assertIn("INSERT", str(caught.exception))
        self.assertNotIn("ROLLBACK", failing.sent)
        self.assertFalse(self.connection.in_transaction)
        self.assertFalse(notes.write("acme", fact())[1], "the next write works")

    def test_the_first_error_is_raised_whatever_comes_of_rolling_back(self):
        failing = Failing(self.connection, "INSERT", "ROLLBACK", always=True)
        notes = Notes(failing, threading.RLock(), clock=self.clock)
        with self.assertRaises(sqlite3.OperationalError) as caught:
            notes.write("acme", fact())
        self.assertIn("INSERT", str(caught.exception))
        self.assertIn("ROLLBACK", failing.sent)
        self.connection.execute("ROLLBACK")
        self.assertEqual(self.rows(), [])

    def test_an_identifier_that_a_note_of_the_job_has_is_not_given_again(self):
        made = ["0" * 12, "0" * 12, "0" * 12, "1" * 12]
        with mock.patch.object(notes_module.secrets, "token_hex", side_effect=made) as asked:
            first, _ = self.write(fact())
            second, _ = self.write(fact())
        self.assertEqual((first["id"], second["id"]), ("n_" + "0" * 12, "n_" + "1" * 12))
        asked.assert_called_with(6)
        self.assertEqual(len(self.rows()), 2)

    def test_the_table_itself_holds_one_brief_one_note_per_meeting_and_one_per_day(self):
        for body in (brief(), meeting(), day(), fact(), fact()):
            self.write(body)
        row = ("INSERT INTO notes (job, id, kind, title, text, meeting, input, day, created, "
               "changed) VALUES (?, ?, ?, 'A title', 'A text.', ?, ?, ?, 0, 0)")
        for number, (kind, of_meeting, of_input, of_day) in enumerate((
                ("brief", None, None, None), ("meeting", MEETING, INPUT, None),
                ("day", None, None, DAY))):
            with self.assertRaises(sqlite3.IntegrityError, msg=kind):
                self.connection.execute(row, ("acme", f"n_{number:012x}", kind, of_meeting,
                                              of_input, of_day))
        self.assertEqual(len(self.rows()), 5)
        # Another job's, another meeting's and another day's are other notes, and so is
        # every fact.
        self.connection.execute(row, ("globex", "n_00000000000a", "brief", None, None, None))
        self.connection.execute(row, ("acme", "n_00000000000b", "meeting", NEXT_MEETING,
                                      INPUT, None))
        self.connection.execute(row, ("acme", "n_00000000000c", "day", None, None,
                                      "2026-03-15"))
        self.connection.execute(row, ("acme", "n_00000000000d", "fact", None, None, None))

    def test_the_tables_are_made_once_however_often_that_is_asked(self):
        note, _ = self.write(fact())
        notes_module.install(self.connection)
        notes_module.install(self.connection)
        self.assertEqual(self.notes.note("acme", note["id"]), note)


class Reading(NotesCase):
    def test_a_note_is_read_whole_by_its_identifier(self):
        note, _ = self.write(meeting())
        self.assertEqual(self.notes.note("acme", note["id"]), note)
        said = self.refused("no_note", self.notes.note, "acme", "n_000000000000")
        self.assertIn("n_000000000000", said)
        self.refused("no_note", self.notes.note, "globex", note["id"])

    def test_the_brief_of_a_job_is_read_and_a_job_without_one_has_none(self):
        self.assertIsNone(self.notes.brief("acme"))
        self.write(fact("Acme Ltd makes anvils.", "Brief"))
        self.assertIsNone(self.notes.brief("acme"), "a fact is not the brief, whatever it says")
        note, _ = self.write(brief())
        self.assertEqual(self.notes.brief("acme"), note)
        self.assertIsNone(self.notes.brief("globex"))

    def test_a_note_is_removed_and_given_as_it_was(self):
        note, _ = self.write(brief())
        kept, _ = self.write(fact())
        self.assertEqual(self.notes.remove("acme", note["id"]), note)
        self.assertEqual([row["id"] for row in self.rows()], [kept["id"]])
        self.assertIsNone(self.notes.brief("acme"))
        self.refused("no_note", self.notes.note, "acme", note["id"])
        said = self.refused("no_note", self.notes.remove, "acme", note["id"])
        self.assertIn(note["id"], said)
        self.assertFalse(self.connection.in_transaction)
        self.refused("no_note", self.notes.remove, "globex", kept["id"])
        self.assertEqual(len(self.rows()), 1)
        # What comes after a removed brief is a new note.
        self.later()
        again, replaced = self.write(brief())
        self.assertFalse(replaced)
        self.assertEqual(again["created"], T0 + 60)


class Listing(NotesCase):
    def titles(self, *words, **narrowing):
        found, _ = self.notes.listed("acme", words=words, **narrowing)
        return [note["title"] for note in found]

    def one_of_each(self):
        """A note of every kind, a minute apart, the brief first."""
        for body in (brief(), meeting(), day(), fact(), document()):
            self.write(body)
            self.later()
        return ["handbook.txt", "Builds", "A day of deliveries", "Weekly planning", "Brief"]

    def test_the_list_is_all_notes_of_the_job_with_the_newest_change_first(self):
        newest_first = self.one_of_each()
        self.assertEqual(self.titles(), newest_first)
        self.assertEqual(self.notes.listed("acme")[1], False)
        self.write(meeting("The month was planned."))
        self.assertEqual(self.titles(), ["Weekly planning", "handbook.txt", "Builds",
                                         "A day of deliveries", "Brief"])
        self.assertEqual(self.notes.listed("globex"), ([], False))

    def test_notes_changed_at_the_same_moment_are_listed_in_one_order(self):
        written = [self.write(fact(title=f"note {number}"))[0]["id"] for number in range(6)]
        found, _ = self.notes.listed("acme")
        self.assertEqual([note["id"] for note in found], sorted(written, reverse=True))

    def test_a_listed_note_has_an_excerpt_in_place_of_its_text(self):
        note, _ = self.write(document("one \n\t two" + "x" * 400, "Handbook"))
        [listed], _ = self.notes.listed("acme")
        self.assertEqual(set(listed), (WHOLE - {"text"}) | {"excerpt"})
        self.assertEqual(listed["excerpt"], "one two" + "x" * 290,
                         "the first 300 characters, each run of white space made one space")
        self.assertEqual(listed["characters"], 410, "the length of the whole text")
        del note["text"], listed["excerpt"]
        self.assertEqual(listed, note)

    def test_an_excerpt_is_the_whole_of_a_text_of_300_characters(self):
        self.write(fact("y" * 300, "Whole"))
        self.later()
        self.write(fact("y" * 300 + "z", "Cut"))
        cut, whole = self.notes.listed("acme")[0]
        self.assertEqual((whole["excerpt"], cut["excerpt"]), ("y" * 300, "y" * 300))

    def test_a_search_finds_the_notes_that_hold_every_word(self):
        self.write(fact("The budget is decided in the spring.", "Planning"))
        self.write(fact("Nothing is decided yet.", "Planning the week"))
        self.write(fact("The budget is small.", "Money"))
        self.assertEqual(self.titles("planning", "budget"), ["Planning"],
                         "one word in its title and the other in its text")
        self.assertEqual(self.titles("budget", "planning"), ["Planning"])
        self.assertEqual(sorted(self.titles("planning")), ["Planning", "Planning the week"])
        self.assertEqual(sorted(self.titles("budget")), ["Money", "Planning"])
        self.assertEqual(self.titles("planning", "budget", "absent"), [])
        self.assertEqual(self.titles("absent"), [])
        self.assertEqual(len(self.titles()), 3, "without a word every note is given")

    def test_a_search_does_not_regard_the_case_of_either_side(self):
        self.write(fact("The BUDGET is decided.", "Weekly PLANNING"))
        for words in (("planning", "budget"), ("PLANNING", "BUDGET"), ("pLaNnInG", "Budget")):
            self.assertEqual(self.titles(*words), ["Weekly PLANNING"], words)
        # Letters outside ASCII, in a title and in a text.
        self.write(fact("Nothing more.", "\u00c0\u00c9\u00ce\u00d5\u00dc in capitals"))
        self.write(fact("Holds \u00e0\u00e9\u00ee\u00f5\u00fc in small letters.", "Small"))
        for word in ("\u00c0\u00c9\u00ce\u00d5\u00dc", "\u00e0\u00e9\u00ee\u00f5\u00fc"):
            self.assertEqual(sorted(self.titles(word)),
                             ["Small", "\u00c0\u00c9\u00ce\u00d5\u00dc in capitals"], word)
        # The micro sign and the letter it is folded to have no upper and lower case
        # between them: comparing them takes `str.casefold`.
        self.write(fact("A gap of 5 \u00b5m.", "Measure"))
        self.assertEqual(self.titles("\u03bcm"), ["Measure"])
        self.assertEqual(self.titles("\u00b5M"), ["Measure"])

    def test_a_word_is_found_inside_a_longer_one_and_never_across_title_and_text(self):
        self.write(fact("cd follows", "ends in ab"))
        self.assertEqual(self.titles("follow"), ["ends in ab"])
        self.assertEqual(self.titles("ab", "cd"), ["ends in ab"])
        self.assertEqual(self.titles("abcd"), [])

    def test_the_list_narrows_by_kind_by_time_by_meeting_and_by_day(self):
        self.one_of_each()      # at T0, and 60, 120, 180 and 240 seconds after it
        for kind, title in zip(("brief", "meeting", "day", "fact", "document"),
                               ("Brief", "Weekly planning", "A day of deliveries", "Builds",
                                "handbook.txt")):
            self.assertEqual(self.titles(kind=kind), [title])
        three = ["handbook.txt", "Builds", "A day of deliveries"]
        self.assertEqual(self.titles(since=T0 + 120), three, "changed at that moment or later")
        self.assertEqual(self.titles(since=T0 + 119.5), three)
        self.assertEqual(self.titles(since=T0 + 120.5), three[:2])
        self.assertEqual(self.titles(since=T0 + 241), [])
        self.assertEqual(self.titles(meeting=MEETING), ["Weekly planning"])
        self.assertEqual(self.titles(meeting=NEXT_MEETING), [])
        self.assertEqual(self.titles(day=DAY), ["A day of deliveries"])
        self.assertEqual(self.titles(day="2026-03-15"), [])
        self.assertEqual(self.titles(kind="fact", since=T0 + 180), ["Builds"])
        self.assertEqual(self.titles(kind="fact", since=T0 + 181), [])
        self.assertEqual(self.titles(kind="fact", day=DAY), [])
        self.assertEqual(self.titles("deliveries", kind="day", day=DAY, since=T0),
                         ["A day of deliveries"])

    def test_a_limit_gives_the_newest_and_says_whether_more_matched(self):
        for number in range(5):
            self.write(fact(title=f"note {number}{' odd' if number % 2 else ''}"))
            self.later()
        newest_first = ["note 4", "note 3 odd", "note 2", "note 1 odd", "note 0"]

        def listed(*words, limit):
            found, more = self.notes.listed("acme", words=words, limit=limit)
            return [note["title"] for note in found], more

        self.assertEqual(listed(limit=5), (newest_first, False), "exactly as many as asked")
        self.assertEqual(listed(limit=4), (newest_first[:4], True), "one more")
        self.assertEqual(listed(limit=1), (newest_first[:1], True))
        self.assertEqual(listed(limit=6), (newest_first, False))
        self.assertEqual(listed(limit=None), (newest_first, False))
        # A note that does not hold the words counts neither toward the limit nor as more.
        self.assertEqual(listed("odd", limit=2), (["note 3 odd", "note 1 odd"], False))
        self.assertEqual(listed("odd", limit=1), (["note 3 odd"], True))
        self.assertEqual(listed("note", "0", limit=1), (["note 0"], False))

    def plan(self, **narrowing):
        """How SQLite reads the rows of one list: its plan for the one question that the
        list asks, with the values of that question."""
        recording = Recording(self.connection)
        Notes(recording, threading.RLock()).listed("acme", **narrowing)
        [(question, values)] = recording.sent
        return " / ".join(row["detail"] for row in self.connection.execute(
            "EXPLAIN QUERY PLAN " + question, values))

    ONE_NOTE_AT_MOST = (r"USING INDEX (notes_one_brief \(job=\?\)"
                        r"|notes_one_of_a_meeting \(job=\? AND meeting=\?\)"
                        r"|notes_one_of_a_day \(job=\? AND day=\?\))")
    """How a plan reads that looks one note up through the index that lets a job have one
    brief, one record of a meeting and one of a day: with every column of the index held to
    a value, so that it can find one row and no more."""

    def test_no_list_is_made_by_sorting_the_notes_of_a_job(self):
        """A sort would hold every note of the job, with its text, before the first one is
        given. So the rows are read in the order of an index.

        A question that one note at most can answer may be read through the index that
        holds it to one, and some versions of SQLite then write a sort of that one row into
        their plan: 3.46 does so for the brief, and 3.53 does not. That sorts nothing, and
        which index SQLite takes there is its own to choose."""
        self.one_of_each()
        for narrowing in ({}, {"kind": "fact"}, {"kind": "meeting"}, {"kind": "day"},
                          {"kind": "brief"}, {"since": T0}, {"meeting": MEETING}, {"day": DAY},
                          {"kind": "meeting", "meeting": MEETING},
                          {"kind": "day", "since": T0, "day": DAY},
                          {"words": ["planning"], "limit": 5}):
            plan = self.plan(**narrowing)
            self.assertIn("USING INDEX", plan, narrowing)
            if "B-TREE" in plan:
                self.assertRegex(plan, self.ONE_NOTE_AT_MOST, narrowing)

    def test_a_plan_that_sorts_a_jobs_notes_is_told_from_one_that_looks_one_note_up(self):
        """What the test above lets pass, held against plans as SQLite writes them."""
        for plan in ("SEARCH notes USING INDEX notes_one_brief (job=?) / "
                     "USE TEMP B-TREE FOR ORDER BY",
                     "SEARCH notes USING INDEX notes_one_of_a_meeting (job=? AND meeting=?)",
                     "SEARCH notes USING INDEX notes_one_of_a_day (job=? AND day=?) / "
                     "USE TEMP B-TREE FOR ORDER BY"):
            self.assertRegex(plan, self.ONE_NOTE_AT_MOST)
        for plan in ("SEARCH notes USING INDEX notes_one_of_a_meeting (job=?) / "
                     "USE TEMP B-TREE FOR ORDER BY",
                     "SEARCH notes USING INDEX notes_one_of_a_day (job=?) / "
                     "USE TEMP B-TREE FOR ORDER BY",
                     "SEARCH notes USING INDEX sqlite_autoindex_notes_1 (job=?) / "
                     "USE TEMP B-TREE FOR ORDER BY",
                     "SCAN notes / USE TEMP B-TREE FOR ORDER BY"):
            self.assertNotRegex(plan, self.ONE_NOTE_AT_MOST)


class Asking(NotesCase):
    """The question of the owner's address, as `urllib.parse.parse_qs` gives it."""

    def titles(self, **query):
        answer = self.notes.asked("acme", {key: [value] for key, value in query.items()})
        return [note["title"] for note in answer["notes"]]

    def test_without_a_limit_the_newest_twenty_are_given(self):
        for number in range(21):
            self.write(fact(title=f"note {number}"))
            self.later()
        answer = self.notes.asked("acme", {})
        self.assertEqual(set(answer), {"notes", "more"})
        self.assertEqual([note["title"] for note in answer["notes"]],
                         [f"note {number}" for number in range(20, 0, -1)])
        self.assertIs(answer["more"], True)
        self.notes.remove("acme", answer["notes"][0]["id"])
        answer = self.notes.asked("acme", {})
        self.assertEqual((len(answer["notes"]), answer["more"]), (20, False))
        self.assertNotIn("text", answer["notes"][0])
        self.assertEqual(answer["notes"][0]["excerpt"], "The build runs every night.")

    def test_a_limit_is_one_to_a_hundred(self):
        for number in range(101):
            self.write(fact(title=f"note {number}"))
        self.assertEqual(len(self.titles(limit="1")), 1)
        answer = self.notes.asked("acme", {"limit": ["100"]})
        self.assertEqual((len(answer["notes"]), answer["more"]), (100, True))
        for wrong in ("0", "101", "-1", "ten", "1.5", "1e1", " "):
            with self.subTest(limit=wrong):
                self.assertIn("limit", self.refused("bad_query", self.notes.asked, "acme",
                                                    {"limit": [wrong]}))

    def test_the_words_are_split_at_white_space(self):
        self.write(fact("The budget is decided.", "Planning"))
        self.write(fact("Nothing is decided.", "Planning the week"))
        self.assertEqual(self.titles(words="planning budget"), ["Planning"])
        self.assertEqual(self.titles(words="  BUDGET \t\n planning "), ["Planning"])
        self.assertEqual(self.titles(words="planning budget absent"), [])
        self.assertEqual(len(self.titles(words="decided")), 2)
        # A key that a question holds twice: every word of both is asked for.
        answer = self.notes.asked("acme", {"words": ["planning", "budget"]})
        self.assertEqual([note["title"] for note in answer["notes"]], ["Planning"])

    def test_every_key_narrows_the_list(self):
        for body in (brief(), meeting(), day(), fact(), document()):
            self.write(body)
            self.later()
        self.assertEqual(self.titles(kind="fact"), ["Builds"])
        self.assertEqual(self.titles(since=str(int(T0) + 180)), ["handbook.txt", "Builds"])
        self.assertEqual(self.titles(since=f"{T0 + 180.5}"), ["handbook.txt"])
        self.assertEqual(self.titles(meeting=MEETING), ["Weekly planning"])
        self.assertEqual(self.titles(day=DAY), ["A day of deliveries"])
        self.assertEqual(self.titles(kind="day", words="deliveries", limit="5",
                                     since=str(int(T0))), ["A day of deliveries"])
        self.assertEqual(self.titles(kind="brief", day=DAY), [])

    def test_a_value_that_its_key_does_not_take_is_refused(self):
        self.write(fact())
        for key, wrong in (("kind", "note"), ("kind", "Fact"), ("kind", "facts"),
                           ("limit", "0"), ("day", "2026-02-30"), ("day", "tomorrow"),
                           ("day", "20260314"), ("since", "soon"), ("since", "nan"),
                           ("since", "inf"), ("since", "-inf")):
            with self.subTest(key=key, value=wrong):
                said = self.refused("bad_query", self.notes.asked, "acme", {key: [wrong]})
                self.assertIn(key, said)


class Marking(NotesCase):
    """What the notes say of the meetings that a list of meetings gives."""

    def shown(self, identifier=MEETING, input=INPUT, **more):
        """As much of a meeting, as the list of meetings gives it, as the notes look at,
        and something they do not."""
        return {"id": identifier, "input": input, "transcript": "ready", **more}

    def marks(self, *meetings, job="acme"):
        return [(meeting["record"], meeting["note"])
                for meeting in self.notes.marked(job, list(meetings))]

    def test_a_meeting_without_a_note_has_no_record(self):
        self.write(fact())
        self.write(day())
        self.assertEqual(self.marks(self.shown()), [("none", None)])
        self.assertEqual(self.notes.marked("acme", []), [])

    def test_a_record_is_current_while_its_note_names_the_input_the_meeting_has(self):
        note, _ = self.write(meeting())
        self.assertEqual(self.marks(self.shown()), [("current", note["id"])])
        self.assertEqual(self.marks(self.shown(input=LATER_INPUT)), [("older", note["id"])])
        self.later()
        self.made_anew(LATER_INPUT)
        self.write(meeting(input=LATER_INPUT))
        self.assertEqual(self.marks(self.shown(input=LATER_INPUT)), [("current", note["id"])])
        self.assertEqual(self.marks(self.shown()), [("older", note["id"])])
        self.notes.remove("acme", note["id"])
        self.assertEqual(self.marks(self.shown()), [("none", None)])

    def test_each_meeting_of_a_list_gets_its_own_mark_and_keeps_what_it_held(self):
        note, _ = self.write(meeting(meeting=NEXT_MEETING))
        given = [self.shown(), self.shown(NEXT_MEETING, long=True),
                 self.shown("20260316T0900-ab12")]
        marked = self.notes.marked("acme", given)
        self.assertEqual(marked, [
            {"id": MEETING, "input": INPUT, "transcript": "ready", "record": "none",
             "note": None},
            {"id": NEXT_MEETING, "input": INPUT, "transcript": "ready", "long": True,
             "record": "current", "note": note["id"], "title": "Weekly planning"},
            {"id": "20260316T0900-ab12", "input": INPUT, "transcript": "ready",
             "record": "none", "note": None}])

    def test_a_note_of_another_jobs_meeting_of_the_same_identifier_marks_nothing(self):
        theirs, _ = self.write(meeting(), job="globex")
        self.assertEqual(self.marks(self.shown()), [("none", None)])
        self.assertEqual(self.marks(self.shown(), job="globex"), [("current", theirs["id"])])
        self.made_anew(LATER_INPUT)
        ours, _ = self.write(meeting(input=LATER_INPUT))
        self.assertEqual(self.marks(self.shown()), [("older", ours["id"])])
        self.assertEqual(self.marks(self.shown(), job="globex"), [("current", theirs["id"])])

    def test_the_notes_are_asked_once_however_many_meetings_a_list_has(self):
        self.write(meeting())
        self.write(meeting(meeting=NEXT_MEETING))
        recording = Recording(self.connection)
        marked = Notes(recording, threading.RLock()).marked("acme", [
            self.shown(), self.shown(NEXT_MEETING), self.shown("20260316T0900-ab12")])
        self.assertEqual([meeting["record"] for meeting in marked],
                         ["current", "current", "none"])
        self.assertEqual(len(recording.sent), 1, recording.sent)


class TwoJobs(NotesCase):
    def test_two_jobs_never_see_replace_or_remove_each_others_notes(self):
        """Also where both have notes of the same kinds, titles, days, meetings and
        identifiers."""
        made = [f"{number:012x}" for number in range(1, 6)]
        written = {}
        for job, makes in (("acme", "anvils"), ("globex", "rockets")):
            with mock.patch.object(notes_module.secrets, "token_hex", side_effect=made):
                written[job] = [self.write(body, job)[0] for body in (
                    brief(f"We make {makes}."), meeting(f"We spoke of {makes}."),
                    day(f"A day of {makes}."), fact(f"Our {makes} are heavy."),
                    document(f"All about {makes}."))]
        self.assertEqual([note["id"] for note in written["acme"]],
                         [note["id"] for note in written["globex"]])
        theirs = self.rows("globex")
        self.assertEqual(len(theirs), 5)

        # Reading
        self.assertEqual(self.notes.listed("acme", words=["rockets"]), ([], False))
        self.assertEqual(len(self.notes.listed("acme", words=["anvils"])[0]), 5)
        self.assertEqual(len(self.notes.listed("acme")[0]), 5)
        self.assertEqual(len(self.notes.asked("acme", {})["notes"]), 5)
        for narrowing in ({"kind": "brief"}, {"meeting": MEETING}, {"day": DAY}):
            [found], _ = self.notes.listed("acme", **narrowing)
            self.assertIn("anvils", found["excerpt"], narrowing)
        for note in written["acme"]:
            self.assertEqual(self.notes.note("acme", note["id"]), note)
        self.assertEqual(self.notes.brief("acme")["text"], "We make anvils.")

        # Replacing
        self.later()
        for body in (brief("Anew."), meeting("Anew."), day("Anew."),
                     fact("Anew.", id=written["acme"][3]["id"]),
                     document("Anew.", id=written["acme"][4]["id"])):
            self.assertTrue(self.write(body)[1], body["kind"])
        self.assertEqual({row["text"] for row in self.rows()}, {"Anew."})
        self.assertEqual(self.rows("globex"), theirs)

        # Removing
        for note in written["acme"]:
            self.notes.remove("acme", note["id"])
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.rows("globex"), theirs)
        self.assertEqual(self.notes.brief("globex")["text"], "We make rockets.")
        self.assertEqual(len(self.notes.listed("globex")[0]), 5)


class InTheRecords(unittest.TestCase):
    """The notes as a part of the server's records (`jobos.server.store`)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "server.db"
        self.clock = Clock()

    def open(self):
        store = Store(self.path, clock=self.clock)
        self.addCleanup(store.close)
        return store

    def with_a_meeting(self):
        """Records with the job `acme`, a paired computer and one meeting, whose transcript is
        ready."""
        store = self.open()
        store.add_job("acme", "Acme Ltd")
        client, _ = store.pair(store.invite("acme"), "laptop", "linux")
        [identifier] = store.set_meetings("acme", client.id, int(T0), [
            {"start": int(T0), "end": int(T0) + 900, "sound": INPUT}])["added"]
        store.mark_meeting("acme", identifier, "ready")
        return store, client, identifier

    def without_notes(self, schema):
        """A file as a JobOS without notes left it: the store's own tables, and a job."""
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            raw.executescript(store_module._TABLES)
            raw.execute("INSERT INTO meta (key, value) VALUES ('schema', ?)", (str(schema),))
            raw.execute("INSERT INTO jobs VALUES ('acme', 'Acme Ltd', 100.0)")
            raw.commit()
        return self.dump()

    def dump(self):
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            return list(raw.iterdump())

    def tables(self):
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            return {name for name, in raw.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}

    def test_the_store_has_the_notes_of_its_file_on_its_own_clock(self):
        store = self.open()
        store.add_job("acme")
        self.clock.now = T0 + 5
        note, _ = store.notes.write("acme", fact())
        self.assertEqual((note["created"], note["changed"]), (T0 + 5, T0 + 5))
        self.assertEqual(store.notes.note("acme", note["id"]), note)

    def test_notes_are_there_when_the_file_is_opened_again(self):
        store = Store(self.path, clock=self.clock)
        store.add_job("acme")
        note, _ = store.notes.write("acme", brief())
        store.close()
        again = self.open()
        self.assertEqual(again.notes.brief("acme"), note)
        self.assertTrue(again.notes.write("acme", brief("Anew."))[1])

    def test_a_file_without_notes_gets_the_table_when_it_is_opened_and_keeps_what_it_held(self):
        held = self.without_notes(store_module.SCHEMA)
        self.assertNotIn("notes", self.tables())
        store = self.open()
        self.assertIn("notes", self.tables())
        self.assertEqual(store.job("acme")["name"], "Acme Ltd")
        note, _ = store.notes.write("acme", fact())
        self.assertEqual(store.notes.note("acme", note["id"]), note)
        store.close()
        after = self.dump()
        for line in held:
            self.assertIn(line, after)
        self.assertIn(f"INSERT INTO \"meta\" VALUES('schema','{store_module.SCHEMA}');", after,
                      "a new table is no new schema")

    def test_a_file_of_a_newer_jobos_is_refused_and_gets_no_table(self):
        held = self.without_notes(store_module.SCHEMA + 1)
        with self.assertRaises(StoreError) as caught:
            Store(self.path)
        self.assertEqual(caught.exception.code, "schema")
        self.assertEqual(self.dump(), held)

    def test_the_notes_wait_while_the_stores_connection_is_in_use(self):
        store = self.open()
        store.add_job("acme")
        done = threading.Event()

        def write():
            store.notes.write("acme", fact())
            done.set()

        thread = threading.Thread(target=write)
        with store._lock:
            thread.start()
            self.assertFalse(done.wait(0.3), "a write went past the lock of the records")
        thread.join(30)
        self.assertTrue(done.is_set())

    def test_a_note_of_a_meeting_that_is_no_longer_found_stays(self):
        store, client, identifier = self.with_a_meeting()
        note, _ = store.notes.write("acme", meeting(meeting=identifier))
        self.assertEqual(store.set_meetings("acme", client.id, int(T0), [])["removed"],
                         [identifier])
        self.assertEqual(store.notes.note("acme", note["id"]), note)
        self.assertEqual(note["meeting"], identifier)
        [listed], _ = store.notes.listed("acme", meeting=identifier)
        self.assertEqual(listed["id"], note["id"])
        with self.assertRaises(NotesError) as caught:
            store.notes.write("acme", meeting(meeting=identifier))
        self.assertEqual(caught.exception.code, "no_meeting")
        self.assertEqual(store.notes.remove("acme", note["id"]), note)

    def test_the_pass_that_deletes_old_video_leaves_every_note(self):
        store, client, identifier = self.with_a_meeting()
        start = int(T0) - 40 * 86400
        name = ring.segment_name("v", start)
        store.record_segment(client.id, "acme", name, "v", start, 1000, "0" * 64)
        written = [store.notes.write("acme", body)[0] for body in (
            brief(), meeting(meeting=identifier), day(), fact(), document())]
        retention.prune(store, Archive(self.path.parent), 30, T0)
        self.assertIsNotNone(store.segment(client.id, name)["pruned_at"], "the pass ran")
        for note in written:
            self.assertEqual(store.notes.note("acme", note["id"]), note)


if __name__ == "__main__":
    unittest.main()
