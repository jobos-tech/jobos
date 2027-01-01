"""The record of a meeting can name the wording of the words that it was written from. It is held
against them in the transaction that writes it, and it is current or older by them
(`jobos.server.notes`)."""

import contextlib
import hashlib
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, ring
from jobos.server import store as store_module
from jobos.server import transcribe
from jobos.server.notes import Notes, NotesError
from jobos.server.store import Store
from tests.care_records_case import P, T0
from tests.test_fast_records_words import MEETINGS, TOKEN, Worded
from tests.test_fast_words_transcript import BEGAN, turn
from tests.test_server_arrivals import SCHEMA_2
from tests.test_server_store import SCHEMA_1

NOTES = "/v1/owner/jobs/acme/notes"

OTHER_WORDS = ("the meeting {} has other words now than those that this record was written from: a "
               "recording of it was deleted, replaced or heard anew since, or one came late. "
               "Nothing was written. Read its transcript again from the beginning and write the "
               "record from that")


class Recorded(Worded):
    """Two of the six files have words, and the others wait to be heard."""

    def setUp(self):
        super().setUp()
        self.listening()
        self.said(0, 1)

    def record(self, wording=None, status=201, **more):
        """Have a record of the meeting be written, as the agent's tool asks for it. The answer."""
        body = {"kind": "meeting", "title": "The plan", "text": "They agreed on it.", **more}
        if "meeting" not in more:
            body = {"meeting": self.meeting()["id"], "input": self.meeting()["sound"], **body}
        if wording is not None:
            body["wording"] = wording
        found, answer = self.ask("POST", NOTES, TOKEN, body)
        self.assertEqual(found, status, answer)
        return answer

    def marks(self):
        """What the list says of the record: to who knows of meetings that may still be going on,
        and to everybody else, None where that one is given no meeting."""
        lists = [self.ask("GET", MEETINGS + query, TOKEN)[1]["meetings"]
                 for query in ("?open=1", "")]
        return tuple(found[0]["record"] if found else None for found in lists)

    def kept(self):
        """The records of meetings as the file holds them: the title and the wording of each."""
        return [(row["title"], row["wording"]) for row in self.store._all(
            "SELECT title, wording FROM notes WHERE kind = 'meeting'")]

    def is_refused(self, wording):
        """That a record of these words is refused, and that nothing is written."""
        before = self.kept()
        self.assertEqual(self.record(wording, 409, title="Too late"), {
            "error": "other_words", "message": OTHER_WORDS.format(self.meeting()["id"])})
        self.assertEqual(self.kept(), before)


class ARecordThatNamesAWording(Recorded):
    def test_it_is_taken_of_the_words_so_far_also_while_the_meeting_goes_on(self):
        for open, everybody in ((1, None), (0, "current")):
            self.goes_on(open)
            with self.subTest(open=open):
                self.assertEqual(self.meeting()["state"], "waiting")
                note = self.record(self.wording(), 200 if self.kept() else 201)["note"]
                self.assertEqual(self.marks(), ("current", everybody))
        self.assertEqual(self.kept(), [("The plan", self.wording())])
        self.assertNotIn("wording", note)
        read = self.ask("GET", f"{NOTES}/{note['id']}", TOKEN)[1]["note"]
        self.assertEqual(read, {**note, "began": read["began"], "until": read["until"]})

    def test_a_record_of_words_that_were_deleted_while_it_was_written_is_refused(self):
        self.said(2)
        read = self.wording()
        self.record(read, title="Before")
        self.delete(BEGAN + 2 * P + 10, BEGAN + 2 * P + 20, keep_notes=True)
        self.is_refused(read)
        self.assertEqual(self.kept(), [("Before", read)])
        self.assertEqual(self.marks(), ("older", "older"))
        self.record(self.wording(), 200)
        self.assertEqual(self.marks(), ("current", "current"))

    def test_a_record_of_a_meeting_that_came_back_under_its_identifier_is_refused(self):
        """Somebody deletes the last minutes while the others go on speaking."""
        desktop, now = self.paired("desktop"), T0 + 8 * P + 200
        self.day(desktop, T0, "qqqqqqqq")

        def speaks(start, text):
            name = self.deliver(desktop, start, start + 90, ring.AUDIO)
            file = self.store.segment(desktop.id, name)
            self.store.note_sound(desktop.id, "acme", name, start, file["sha256"],
                                  {"far": 900_000, "near": 60_000, "seconds": 90.0})
            self.watch.once()
            self.keep(file, [turn(1, 5, text)], seconds=90.0)
            [meeting] = [one for one in self.store.meetings("acme", open=True)
                         if one["client"] == desktop.id]
            return meeting

        self.now = now
        first = speaks(now - 100, "Nobody is to hear of this.")
        read = transcribe.wording(self.store, self.data, first, True)
        body = {"meeting": first["id"], "input": first["sound"]}
        self.now += 10
        self.delete(now - 100, self.now, clients=[desktop.id])
        self.assertEqual(self.record(read, 404, **body)["error"], "no_meeting")
        self.now += 100
        again = speaks(now + 10, "Shall we go on?")
        self.assertEqual(again["id"], first["id"])
        self.assertEqual(self.record(read, 409, **body)["error"], "other_words")
        self.assertEqual(self.kept(), [])

    def test_a_record_is_taken_as_older_when_more_was_said_while_it_was_written(self):
        read = self.wording()
        self.said(2)
        self.record(read)
        self.assertEqual((self.kept(), self.marks()), ([("The plan", read)], ("older", "older")))

    def test_a_silent_file_leaves_the_wording_and_the_record_current(self):
        """From its arrival on, also where it is given another `input` by it."""
        self.quiet(2, 3, 4, 5)
        read, note = self.wording(), self.record(self.wording())["note"]
        [name] = self.day(self.client, BEGAN + 5 * P + 100, "q")
        self.assertEqual((self.stands()[0], self.marks()), ("waiting", ("current", "current")))
        self.watch.once()
        self.assertNotEqual(self.meeting()["sound"], note["input"])
        self.assertEqual((self.stands()[0], self.marks()), ("waiting", ("current", "current")))
        self.keep(self.store.segment(self.client.id, name), [])
        self.assertEqual((self.wording(), self.stands()[0]), (read, "ready"))
        self.assertEqual(self.marks(), ("current", "current"))

    def test_it_is_older_from_the_first_word_on_that_was_said_since(self):
        self.record(self.wording())
        self.fails(2, "It ended.")
        self.assertEqual(self.marks(), ("current", "current"))
        self.say(2, turn(1, 2, "Yes."))
        self.assertEqual(self.marks(), ("older", "older"))

    def test_it_is_older_once_a_stretch_without_words_was_healed(self):
        """No other sound is there, and nobody spoke in that stretch. But the record can say that
        five minutes are missing, and they are not any more."""
        self.fails(2, "It ended.", "It ended.")
        self.quiet(3, 4, 5)
        self.record(self.wording())
        sound = self.meeting()["sound"]
        self.assertEqual((self.stands()[0], self.marks()), ("ready", ("current", "current")))
        self.anew()
        self.assertEqual(self.marks(), ("older", "older"), "there are no words now")
        self.said(0, 1)
        self.quiet(2, 3, 4, 5)
        self.assertEqual((self.stands()[0], self.meeting()["sound"]), ("ready", sound))
        self.assertEqual(self.marks(), ("older", "older"))

    def test_the_words_are_looked_at_in_the_transaction_that_writes(self):
        """A deletion that is written down a moment before is seen."""
        read, real = self.wording(), self.store.notes._write
        looked, up_to = [], self.store.heard.up_to

        def look(*given):
            looked.append(self.store._connection.in_transaction)
            return up_to(*given)

        @contextlib.contextmanager
        def write():
            self.say(0, turn(1, 2, "Something else."))
            with real() as db:
                yield db

        with mock.patch.object(self.store.notes, "_write", write), \
                mock.patch.object(self.store.heard, "up_to", look):
            self.is_refused(read)
        self.assertEqual(looked, [True])

    def test_only_the_record_of_a_meeting_names_one_and_it_is_text(self):
        for wrong in (None, 7, ["x"], {}):
            with self.subTest(wrong=wrong):
                said = self.record(status=400, wording=wrong) if wrong is not None else \
                    self.ask("POST", NOTES, TOKEN, {
                        "kind": "meeting", "title": "x", "text": "x", "wording": None,
                        "meeting": self.meeting()["id"], "input": self.meeting()["sound"]})[1]
                self.assertEqual(said, {"error": "bad_note", "message": "wording has to be text"})
        for body in ({"kind": "fact"}, {"kind": "document"}, {"kind": "brief"},
                     {"kind": "day", "day": "2026-03-14"}):
            status, answer = self.ask("POST", NOTES, TOKEN, {
                "title": "x", "text": "x", "wording": self.wording(), **body})
            self.assertEqual((status, answer["error"]), (400, "bad_note"), body)
            self.assertIn(f"a note of kind {body['kind']} has no key wording", answer["message"])
        for unknown in ("", "x", "0" * 64):
            self.is_refused(unknown)

    def test_notes_that_do_not_know_the_words_of_a_meeting_take_no_such_record(self):
        alone = Notes(self.store._connection, threading.RLock())
        with self.assertRaises(NotesError) as refused:
            alone.write("acme", {"kind": "meeting", "title": "x", "text": "x",
                                 "meeting": self.meeting()["id"], "input": self.meeting()["sound"],
                                 "wording": self.wording()})
        self.assertEqual(refused.exception.code, "other_words")


class ARecordThatNamesNone(Recorded):
    """An older plugin writes one, and so can a program of the person's."""

    def test_a_note_without_a_wording_is_held_against_the_input(self):
        self.goes_on()
        self.assertEqual(self.record(status=409)["error"], "stale", "the meeting goes on")
        self.goes_on(0)
        self.assertEqual(self.record(status=409)["error"], "stale", "a file waits")
        self.quiet(2, 3, 4, 5)
        self.assertEqual(self.record(status=409, input="0" * 64)["error"], "stale")
        self.record()
        self.assertEqual((self.kept(), self.marks()),
                         ([("The plan", None)], ("current", "current")))
        self.day(self.client, BEGAN + 5 * P + 100, "q")
        self.watch.once()
        self.assertEqual(self.marks(), ("older", "older"), "the meeting has other sound")

    def test_the_note_that_is_written_last_says_by_what_the_record_is_held(self):
        self.quiet(2, 3, 4, 5)
        self.record(self.wording())
        self.record(status=200)
        self.assertEqual(self.kept(), [("The plan", None)])
        self.record(self.wording(), 200)
        self.assertEqual(self.kept(), [("The plan", self.wording())])
        self.record(self.wording(), 200, input="0" * 64)
        self.assertEqual(self.marks(), ("current", "current"), "it goes by the words alone")


class OfATranscriptThatWasMadeAsAWhole(Worded):
    """An earlier JobOS made it, and its words are in its own file alone."""

    def test_it_is_held_against_the_file(self):
        meeting = self.meeting()
        path = transcribe.kept(self.data, "acme", meeting["id"])[0]

        def made(text):
            files.write_json(path, {"input": meeting["sound"], "turns": [
                {"start": BEGAN + 1.0, "end": BEGAN + 2.0, "side": "them", "text": text}]})
            return hashlib.sha256(path.read_bytes()).hexdigest()

        def record(wording):
            return self.store.notes.write("acme", {
                "kind": "meeting", "title": "The plan", "text": "They agreed on it.",
                "meeting": meeting["id"], "input": meeting["sound"], "wording": wording})

        def mark():
            [listed] = self.service.meetings("acme", {})["meetings"]
            return listed["record"]

        self.store.mark_meeting("acme", meeting["id"], "ready")
        read = made("Good morning.")
        record(read)
        self.assertEqual(mark(), "current")
        now = made("Good evening.")
        self.assertEqual(mark(), "older")
        with self.assertRaises(NotesError) as refused:
            record(read)
        self.assertEqual(refused.exception.code, "other_words")
        record(now)
        self.assertEqual(mark(), "current")


class TheRecordsForm(unittest.TestCase):
    """Files of the forms before get the column in which a note names its wording."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

        self.step = next(number for number, statements in store_module._STEPS.items()
                         if any("ADD COLUMN wording" in one for one in statements))

    def of_form(self, number, notes):
        """A file as a JobOS whose records had this number left it, with the table of notes as it
        was before the step, or from before there were `notes`."""
        path = self.tmp / f"form-{number}-{notes}.db"
        with contextlib.closing(sqlite3.connect(path, isolation_level=None)) as raw:
            raw.executescript(SCHEMA_1 if number == 1 else SCHEMA_2)
            for step in range(3, number + 1):
                for statement in store_module._STEPS[step]:
                    raw.execute(statement)
            if notes:
                raw.execute(store_module._STEPS[self.step][0])
            raw.execute("UPDATE meta SET value = ? WHERE key = 'schema'", (str(number),))
        return path

    def layout(self, path):
        with contextlib.closing(sqlite3.connect(path)) as raw:
            return (raw.execute("PRAGMA table_info(notes)").fetchall(),
                    sorted((name, unique, raw.execute(f"PRAGMA index_info({name})").fetchall())
                           for _, name, unique, *_ in raw.execute("PRAGMA index_list(notes)")))

    def test_a_file_of_each_earlier_form_gets_the_table_of_a_new_one(self):
        new = self.tmp / "new.db"
        Store(new).close()
        wanted = self.layout(new)
        self.assertEqual(wanted[0][-1][1:4], ("wording", "TEXT", 0))
        for number in range(1, self.step):
            for notes in (False, True):
                with self.subTest(form=number, notes=notes):
                    path = self.of_form(number, notes)
                    self.assertEqual(self.layout(path)[0], wanted[0][:-1] if notes else [])
                    Store(path).close()
                    self.assertEqual(self.layout(path), wanted)

    def test_a_record_from_before_names_no_wording(self):
        path = self.of_form(self.step - 1, True)
        with contextlib.closing(sqlite3.connect(path)) as raw, raw:
            raw.execute("INSERT INTO notes VALUES ('acme', 'n_1', 'meeting', 'The plan', 'm', ?, "
                        "NULL, 1.0, 2.0, 'They agreed on it.')", ("3f" * 32,))
        store = Store(path)
        self.addCleanup(store.close)
        for input, record in (("3f" * 32, "current"), ("9a" * 32, "older")):
            self.assertEqual(store.notes.marked("acme", [{"id": "m", "input": input}]),
                             [{"id": "m", "input": input, "record": record, "note": "n_1",
                               "title": "The plan"}])


if __name__ == "__main__":
    unittest.main()
