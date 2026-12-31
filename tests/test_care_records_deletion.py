"""What a deletion takes and what it leaves: recordings, files that no row names, meetings, and
what was written of them."""

import json
import sqlite3
import subprocess
import sys
import threading
import unittest
from datetime import datetime
from unittest import mock

from jobos import ring
from jobos.server import deletion, meetings, transcribe
from jobos.server.notes import NotesError
from tests.care_records_case import NOW, P, SIZES, T0, WAIT, Case, Doing, content

MIDNIGHT = T0 - 36900  # 2026-03-14 00:00:00 UTC
DAY = 86400


class TheRule(Case):
    def test_a_recording_of_one_minute_that_ended_before_the_stretch_is_kept_by_every_path(self):
        client = self.paired()
        short = self.deliver(client, T0 + 10, T0 + 70)
        self.deliver(client, T0 + 90, T0 + P)
        self.delete(T0 + 100, T0 + 200)
        self.assertEqual((self.names(client), self.held(client)), ([short], [short]))
        # The same recording again, and another such one that the server has not had yet.
        self.assertEqual(self.request(client, short, content(short), T0 + 70),
                         (200, {"complete": True, "received": 100}))
        late = self.deliver(client, T0 + 20, T0 + 80, ring.AUDIO)
        self.assertEqual(self.held(client), sorted([short, late]))

    def test_a_recording_that_ended_in_the_second_in_which_the_stretch_begins_goes(self):
        client = self.paired()
        before = self.deliver(client, T0, T0 + 99)
        self.deliver(client, T0 + 1, T0 + 100)
        self.assertEqual(self.delete(T0 + 100, T0 + 200)["recordings"], 1)
        self.assertEqual((self.names(client), self.held(client)), ([before], [before]))

    def test_a_recording_that_begins_where_the_stretch_ends_stays(self):
        client = self.paired()
        self.deliver(client, T0 + 199, T0 + 250)
        after = self.deliver(client, T0 + 200, T0 + 250)
        self.delete(T0 + 100, T0 + 200)
        self.assertEqual(self.held(client), [after])

    def test_one_with_no_known_end_goes_with_its_period_and_ten_seconds(self):
        for first, stays in ((T0 + P + 10, False), (T0 + P + 11, True)):
            with self.subTest(first=first - T0):
                client = self.paired(f"computer {first}")
                name = self.deliver(client, T0)
                self.delete(first, first + 60, clients=[client.id])
                self.assertEqual(self.held(client), [name] if stays else [])

    def test_a_recording_named_in_the_last_seconds_of_the_day_before_goes(self):
        client = self.paired()
        self.deliver(client, MIDNIGHT - 2, MIDNIGHT + 4)
        for start in (MIDNIGHT - 3, MIDNIGHT - P - 11):     # and two that no row names
            path = self.file(client, ring.segment_name(ring.AUDIO, start))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"left there")
        self.delete(MIDNIGHT, MIDNIGHT + 60)
        self.assertEqual(self.names(client), [])
        self.assertEqual(self.held(client),
                         [ring.segment_name(ring.AUDIO, MIDNIGHT - P - 11)])

    def test_picture_and_sound_go_and_another_computer_and_another_job_stay(self):
        self.store.add_job("globex")
        client, other = self.paired(), self.paired("tower")
        elsewhere = self.paired("laptop", job="globex")
        for one in (client, other, elsewhere):
            for track in (ring.VIDEO, ring.AUDIO):
                self.deliver(one, T0, T0 + 299, track)
        answer = self.delete(T0, T0 + 60, clients=[client.id])
        self.assertEqual([len(self.held(one)) for one in (client, other, elsewhere)], [0, 2, 2])
        self.assertEqual((answer["recordings"], answer["bytes"]), (2, 200))
        self.delete(T0, T0 + 60)
        self.assertEqual([len(self.held(one)) for one in (client, other, elsewhere)], [0, 0, 2])
        self.assertEqual(len(self.names(elsewhere)), 2)

    def test_a_recording_whose_picture_went_because_of_its_age_goes_from_the_records(self):
        client = self.paired()
        name = self.deliver(client, T0, T0 + 299)
        self.archive.remove("acme", client.id, name)
        self.store.mark_pruned(self.store.segment(client.id, name))
        answer = self.delete(T0, T0 + 60)
        self.assertEqual((answer["recordings"], answer["bytes"]), (1, 0))
        self.assertEqual(self.names(client), [])

    def test_the_directory_of_a_day_goes_with_its_last_file(self):
        client = self.paired()
        day = self.file(client, self.deliver(client, T0, T0 + 299)).parent
        self.delete(T0, T0 + 60)
        self.assertFalse(day.exists())

    def test_a_deletion_is_done_at_once_and_leaves_no_work(self):
        self.deliver(self.paired(), T0, T0 + 299)
        self.assertEqual(self.delete(T0, T0 + 60)["unfinished"], 0)
        [made] = self.store.deletions("acme")
        self.assertEqual((made["state"], made["done_at"]), ("done", NOW))
        self.assertEqual(self.store.deletion_work(made["number"]), [])


class WhatNoRowNames(Case):
    def setUp(self):
        super().setUp()
        self.client = self.paired()

    def left(self, start: int, track: str = ring.VIDEO) -> str:
        """A file that was moved into the archive by a server that ended before the row."""
        name = ring.segment_name(track, start)
        path = self.file(self.client, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"left there")
        return name

    def begun(self, start: int) -> str:
        """An upload of which one piece arrived."""
        name = ring.segment_name(ring.VIDEO, start)
        self.archive.append(self.client.id, name, "0" * 64, 0, 100, Bytes(b"x" * 50), 50)
        return f"{name}.{'0' * 16}.part"

    def test_a_file_that_no_row_names_goes_where_it_may_reach_the_stretch(self):
        self.left(T0)
        kept = [self.left(T0 - P), self.left(T0 + 60)]
        self.delete(T0 + 11, T0 + 60)
        self.assertEqual(self.held(self.client), sorted(kept))

    def test_an_upload_that_was_not_finished_goes_where_it_may_reach_the_stretch(self):
        self.begun(T0)
        kept = [self.begun(T0 - P), self.begun(T0 + 60)]
        self.delete(T0 + 11, T0 + 60)
        self.assertEqual(self.held(self.client), sorted(kept))

    def test_a_name_that_a_request_of_another_computer_has_in_hand_is_none_of_this_one(self):
        other = self.paired("tower")
        mine, theirs = (ring.segment_name(ring.VIDEO, T0 + number) for number in (1, 2))
        with self.archive.locked(self.client.id, mine), self.archive.locked(other.id, theirs):
            self.assertEqual(self.archive.names("acme", self.client.id, T0, T0 + 60), [mine])

    def test_every_pairing_of_the_job_is_looked_through_and_none_that_is_not_meant(self):
        other = self.paired("tower")
        self.left(T0)
        self.delete(T0, T0 + 60, clients=[other.id])
        self.assertEqual(len(self.held(self.client)), 1)
        self.delete(T0, T0 + 60)
        self.assertEqual(self.held(self.client), [])

    def test_what_is_no_recording_stays(self):
        """Something that JobOS did not write is not JobOS's to delete."""
        day = self.file(self.client, self.left(T0)).parent
        (day / "notes.txt").write_text("a person's own")
        self.delete(T0, T0 + 60)
        self.assertEqual(self.held(self.client), ["notes.txt"])

    def test_an_upload_of_other_bytes_goes_where_the_records_keep_the_recording(self):
        """It is delivered again, and the longer form of it may reach the stretch."""
        name = self.deliver(self.client, T0, T0 + 50)
        self.begun(T0)
        self.delete(T0 + 60, T0 + 120)
        self.assertEqual(self.held(self.client), [name])


class Bytes:
    def __init__(self, data: bytes):
        self.data = data

    def read(self, size: int) -> bytes:
        given, self.data = self.data[:size], self.data[size:]
        return given


class Meetings(Case):
    def setUp(self):
        super().setUp()
        self.client = self.paired()

    def heard(self, periods: str, start: int = T0) -> list[dict]:
        """The meetings that the pass finds in a day of sound."""
        self.day(self.client, start, periods)
        self.watch.once()
        return self.store.meetings("acme")

    def test_one_that_lies_in_the_stretch_goes_with_its_transcript_and_its_record(self):
        [meeting] = self.heard("qqqqLLLLqqqq")
        document, words = self.transcribed(meeting)
        beside = [path.with_name(path.name + ".a1b2c3.tmp") for path in (document, words)]
        for path in beside:
            path.write_text("a write that was cut off")
        note = self.written("meeting", "The plan", meeting=meeting["id"], input=meeting["sound"])
        plan = self.plan(T0 + 3 * P, T0 + 9 * P)["plan"]
        self.assertEqual([(one["id"], one["becomes"]) for one in plan["meetings"]],
                         [(meeting["id"], "removed")])
        self.assertEqual(plan["notes"], [{"id": note["id"], "title": "The plan",
                                          "meeting": meeting["id"], "from": meeting["start"],
                                          "to": meeting["end"]}])
        answer = self.delete(T0 + 3 * P, T0 + 9 * P)
        self.assertEqual((answer["meetings"], answer["notes"]), (1, 1))
        self.assertEqual(self.meetings(), [])
        self.assertEqual([path for path in (document, words, *beside) if path.exists()], [])
        with self.assertRaises(NotesError):
            self.store.notes.note("acme", note["id"])

    def test_one_whose_run_ended_in_the_period_before_loses_its_transcript_too(self):
        """A meeting is given a period after the last in which somebody talked, and the sound of
        that one is in its transcript."""
        [meeting] = self.heard("qqqqLLLLqqqq")
        document, _ = self.transcribed(meeting)
        [shown] = self.plan(T0 + 8 * P, T0 + 8 * P + 10)["plan"]["meetings"]
        self.assertEqual((shown["id"], shown["becomes"]), (meeting["id"], "changed"))
        self.assertEqual(self.delete(T0 + 8 * P, T0 + 8 * P + 10)["recordings"], 1)
        [now] = self.store.meetings("acme")
        self.assertEqual((now["id"], now["state"]), (meeting["id"], "waiting"))
        self.assertNotEqual(now["sound"], meeting["sound"])
        self.assertFalse(document.exists())

    def test_the_period_after_a_meeting_is_no_part_of_it(self):
        [meeting] = self.heard("qqqqLLLLqqqq")
        self.transcribed(meeting)
        self.assertEqual(self.delete(T0 + 9 * P, T0 + 9 * P + 10)["meetings"], 0)
        self.assertEqual(self.meetings(), [(3, 9, "ready")])

    def test_the_period_before_those_in_which_somebody_talked_is_part_of_it(self):
        self.heard("qqqqLLLLqqqq")
        self.assertEqual(self.delete(T0 + 3 * P, T0 + 3 * P + 10)["meetings"], 1)
        self.assertEqual(self.meetings(), [(3, 9, "waiting")])

    def test_one_that_loses_its_middle_becomes_two_wherever_the_second_begins(self):
        self.assertEqual(len(self.heard("qqqqLLLqLLqqqq")), 1)
        self.delete(T0 + 6 * P, T0 + 6 * P + 10)
        self.assertEqual(self.meetings(), [(3, 7, "waiting"), (7, 11, "waiting")])

    def test_what_is_left_of_one_can_end_where_the_first_recording_that_goes_begins(self):
        """Two calls with a period without sound between them, of which the second goes. The first
        keeps the meeting, and the record goes, which was written of both."""
        [meeting] = self.heard("qqqqLqLqqqq")
        document, _ = self.transcribed(meeting)
        self.written("meeting", "Both calls", meeting=meeting["id"], input=meeting["sound"])
        plan = self.plan(T0 + 6 * P, T0 + 6 * P + 10)["plan"]
        self.assertEqual([(one["id"], one["becomes"]) for one in plan["meetings"]],
                         [(meeting["id"], "changed")])
        self.assertEqual([one["title"] for one in plan["notes"]], ["Both calls"])
        self.delete(T0 + 6 * P, T0 + 6 * P + 10)
        self.assertEqual(self.meetings(), [(3, 6, "waiting")])
        self.assertEqual(self.store.meetings("acme")[0]["id"], meeting["id"])
        self.assertFalse(document.exists())
        self.assertEqual(self.store.notes.listed("acme")[0], [])

    def test_another_one_that_ends_there_is_left_alone(self):
        """The meeting that loses its first recording begins right behind it."""
        before, after = self.heard("qqqqLqqLqqqq")
        self.assertEqual(before["end"], after["start"])
        document, _ = self.transcribed(before)
        [before] = [one for one in self.store.meetings("acme") if one["id"] == before["id"]]
        self.now += 60
        with mock.patch.object(self.watch, "judge", wraps=self.watch.judge) as judged:
            answer = self.delete(T0 + 6 * P, T0 + 6 * P + 10)
        self.assertEqual(judged.call_args.args[2:], (T0 + 6 * P + 1, T0 + 9 * P))
        self.assertEqual(answer["meetings"], 1)
        self.assertEqual(self.store.meetings("acme")[0], before)
        self.assertTrue(document.exists())

    def test_one_of_another_time_keeps_its_identifier_and_its_transcript(self):
        first, second = self.heard("qqqqLLLLqqqqqLLLLqqqq")
        self.transcribed(first)
        document, _ = self.transcribed(second)
        [second] = [one for one in self.store.meetings("acme") if one["id"] == second["id"]]
        before = document.read_bytes()
        self.delete(T0 + 3 * P, T0 + 9 * P)
        self.assertEqual(self.store.meetings("acme"), [second])
        self.assertEqual(document.read_bytes(), before)

    def test_what_is_left_is_held_to_the_silence_of_its_own_time(self):
        """Weeks later another recorder writes, and its silence holds more. Against that the
        voices of today would read as silence."""
        self.heard("qqqqLLLLqqqqLLLLqqqq")
        self.now = NOW + 30 * DAY
        self.day(self.client, T0 + 20 * DAY, "Q" * 30)
        self.watch.once()
        self.delete(T0 + 8 * P, T0 + 8 * P + 10)
        self.assertEqual(self.meetings(), [(3, 9, "waiting"), (11, 17, "waiting")])

    def test_sound_that_the_pass_has_not_looked_at_yet_is_not_lost_to_it(self):
        self.heard("qqqqLLLLqqqq")
        self.day(self.client, T0 - 2 * DAY, "qqqqLLLLqqqq")     # it arrived late
        self.delete(T0 + 8 * P, T0 + 8 * P + 10)
        self.watch.once()
        self.assertEqual(len(self.meetings()), 2)

    def test_one_whose_digest_stays_the_same_has_its_transcript_made_again_as_well(self):
        """The recording that goes arrived late and was not measured yet."""
        [meeting] = self.heard("qqqqLL.LLqqqq")
        document, _ = self.transcribed(meeting)
        self.day(self.client, T0 + 6 * P, "L", measured=False)
        self.assertEqual(self.delete(T0 + 6 * P, T0 + 6 * P + 10)["meetings"], 1)
        [now] = self.store.meetings("acme")
        self.assertEqual((now["sound"], now["state"]), (meeting["sound"], "waiting"))
        self.assertFalse(document.exists())

    def test_a_computer_with_no_measurement_left_has_no_meeting_left(self):
        [meeting] = self.heard("qqqqLLLLqqqq")
        document, _ = self.transcribed(meeting)
        self.delete(T0, T0 + 12 * P)
        self.assertEqual((self.store.sound(self.client.id, 0), self.meetings()), ([], []))
        self.assertFalse(document.exists())

    def test_nothing_is_kept_of_a_measurement_that_is_made_while_the_deletion_runs(self):
        self.day(self.client, T0, "q", measured=False)
        measuring, done = threading.Event(), threading.Event()

        def measure(path, ffprobe):
            measuring.set()
            done.wait(WAIT)
            return {"far": 1, "near": 1, "seconds": 299.0}

        with mock.patch.object(meetings, "measure", measure):
            passing = Doing(self.watch.once)
            self.assertTrue(measuring.wait(WAIT))
            self.delete(T0, T0 + 10)
            done.set()
            self.assertTrue(passing.ended())
        self.assertEqual(self.store.sound(self.client.id, 0), [])

    def in_work(self) -> subprocess.Popen:
        """Have the maker begin with the first file of the oldest meeting that waits, with a child
        that would be at it for a minute."""
        real = subprocess.Popen

        def child(command, **named):
            return real([sys.executable, "-c", "import time; time.sleep(60)"], **named)

        with mock.patch.object(transcribe.subprocess, "Popen", child), \
                mock.patch.object(transcribe.engines, "choose", return_value=(object(), None)):
            self.maker.tend()
        return self.maker.child

    def test_a_file_that_is_being_heard_is_given_up_and_its_working_directory_is_gone(self):
        self.heard("qqqqLLLLqqqq")
        child = self.in_work()
        [work] = (self.state / "transcribe").iterdir()
        self.assertTrue((work / "task.json").exists())
        self.delete(T0 + 3 * P, T0 + 5 * P)
        self.assertIsNotNone(child.poll(), "the child goes on")
        self.assertIsNone(self.maker.child)
        self.assertFalse(work.exists())

    def test_a_file_that_is_being_heard_of_another_meeting_goes_on(self):
        self.heard("qqqqLLLLqqqqqLLLLqqqq")
        child = self.in_work()
        self.delete(T0 + 14 * P, T0 + 15 * P)
        self.assertIsNone(child.poll())
        self.assertIs(self.maker.child, child)
        self.assertTrue(self.maker.output.exists(), "what this child prints is of its file")

    def test_what_the_last_child_printed_goes_with_a_recording_of_sound(self):
        """A recognizer of a package can print there what it makes out. Nothing says which file
        that child heard."""
        self.heard("qqqqLLLLqqqq")
        self.maker.output.write_text("what was said")
        self.deliver(self.client, T0 - 2 * P)
        self.delete(T0 - 2 * P, T0 - 2 * P + 10)
        self.assertTrue(self.maker.output.exists(), "a picture was in that stretch")
        with mock.patch.object(transcribe.files, "remove", side_effect=PermissionError):
            self.assertFalse(self.maker.give_up({(self.client.id, "a-20260314T101500Z.mkv")}))
        self.delete(T0 + 4 * P, T0 + 5 * P)
        self.assertFalse(self.maker.output.exists())

    def test_a_transcript_made_as_a_whole_is_made_again_from_the_sound_that_is_left(self):
        [meeting] = self.heard("qqqqLLLLqqqq")
        self.transcribed(meeting)
        self.delete(T0 + 3 * P, T0 + 3 * P + 10)
        self.in_work()
        [work] = (self.state / "transcribe").iterdir()
        task = json.loads((work / "task.json").read_text(encoding="utf-8"))
        self.assertEqual(task["path"], str(self.file(self.client, ring.segment_name(
            ring.AUDIO, T0 + 4 * P))))


class Records(Case):
    """What was written of a meeting and of a day."""

    def setUp(self):
        super().setUp()
        self.client = self.paired()
        self.day(self.client, T0, "qqqqLLLLqqqq")
        self.watch.once()
        [self.meeting] = self.store.meetings("acme")
        self.of_meeting = self.written("meeting", "The plan", meeting=self.meeting["id"],
                                       input=self.meeting["sound"])
        self.of_day = self.written("day", "Saturday", day=self.date(T0))
        self.stretch = (T0 + 4 * P, T0 + 5 * P)

    def date(self, moment: int) -> str:
        """The day of a moment in this computer's own calendar."""
        return f"{datetime.fromtimestamp(moment):%Y-%m-%d}"

    def kept(self) -> list[str]:
        return sorted(note["id"] for note in self.store.notes.listed("acme")[0])

    def test_the_record_of_a_day_stays_and_is_named(self):
        plan = self.plan(*self.stretch)["plan"]
        self.assertEqual(plan["day_notes"], [{"id": self.of_day["id"], "title": "Saturday",
                                              "day": self.of_day["day"], "goes": False}])
        answer = self.delete(*self.stretch)
        self.assertEqual((answer["notes"], answer["plan"]["day_notes"]), (1, plan["day_notes"]))
        self.assertEqual(self.kept(), [self.of_day["id"]])

    def test_the_record_of_a_day_goes_at_the_owners_word(self):
        answer = self.delete(*self.stretch, day_notes=[self.of_day["id"]])
        self.assertEqual(answer["notes"], 2)
        self.assertTrue(answer["plan"]["day_notes"][0]["goes"])
        self.assertEqual(self.kept(), [])

    def test_no_note_goes_that_the_plan_does_not_show(self):
        others = [self.written("day", "Monday", day=self.date(T0 + 2 * DAY)),
                  self.written("day", "Thursday", day=self.date(T0 - 2 * DAY)),
                  self.written("fact", "The door code")]
        self.delete(*self.stretch, day_notes=[note["id"] for note in others])
        self.assertEqual(self.kept(), sorted(note["id"] for note in (self.of_day, *others)))

    def test_no_file_of_the_server_holds_a_word_of_a_record_that_went(self):
        """SQLite calls the place of a deleted row free and can leave what stood there, and the
        log that it writes beside the records holds the row as it was written."""
        first, later = "The first form of the record.", "The record as it was written later."

        def holding(said):
            return sorted(path.name for path in self.data.rglob("*")
                          if path.is_file() and said.encode() in path.read_bytes())

        def write(said):
            self.written("meeting", "The plan", meeting=self.meeting["id"],
                         input=self.meeting["sound"], text=said)

        write(first)
        self.store._connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        write(later)
        self.assertEqual((holding(first), holding(later)), (["server.db"], ["server.db-wal"]))
        self.delete(*self.stretch)
        self.assertEqual((holding(first), holding(later)), ([], []))

    def test_a_reader_of_the_records_does_not_keep_a_deletion_from_its_end(self):
        """SQLite cannot empty its log while another program reads the records."""
        reader = sqlite3.connect(self.store.path, isolation_level=None)
        self.addCleanup(reader.close)
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM notes").fetchall()
        self.store._connection.execute("PRAGMA busy_timeout = 10")
        self.assertEqual(self.delete(*self.stretch)["unfinished"], 0)
        self.assertEqual(self.store.deletions()[0]["state"], "done")

    def test_the_record_of_a_meeting_stays_where_the_owner_keeps_it(self):
        answer = self.delete(*self.stretch, keep_notes=True)
        self.assertEqual((answer["notes"], answer["plan"]["notes"]), (0, []))
        self.assertEqual(self.kept(), sorted([self.of_meeting["id"], self.of_day["id"]]))

    def test_a_computers_own_word_never_removes_the_record_of_a_day(self):
        answer = self.asks(self.client, *self.stretch)
        self.assertEqual((answer["meetings"], answer["notes"]), (1, 1))
        self.assertEqual(self.kept(), [self.of_day["id"]])

    def test_a_meeting_over_midnight_stands_in_the_record_of_the_day_on_which_it_began(self):
        # A midnight of this computer's own calendar with the records of its two days. It is
        # days before the recordings of the case: by some clocks the day of those begins among
        # them, and by others it is not 2026-03-14.
        midnight = int(datetime(2026, 3, 10).timestamp())
        before = self.written("day", "Monday", day="2026-03-09")
        after = self.written("day", "Tuesday", day="2026-03-10")
        self.day(self.client, midnight - 8 * P, "qqqqLLLLLLLLqqqq")
        self.watch.once()
        for first, days in ((midnight + 2 * P, [before["id"], after["id"]]),
                            (midnight + 6 * P, [after["id"]])):
            with self.subTest(periods=(first - midnight) // P):
                plan = self.plan(first, first + 10)["plan"]
                self.assertEqual([note["id"] for note in plan["day_notes"]], days)

    def test_a_stretch_that_ends_at_midnight_is_not_of_the_next_day(self):
        # The first second of the day of which the case has a record: the day of `T0` in this
        # computer's own calendar, whichever date that is.
        day = datetime.fromtimestamp(T0)
        midnight = int(datetime(day.year, day.month, day.day).timestamp())
        self.assertEqual(self.date(midnight), self.of_day["day"])
        self.assertEqual(self.plan(midnight - 3600, midnight)["plan"]["day_notes"], [])
        self.assertEqual(len(self.plan(midnight - 3600, midnight + 1)["plan"]["day_notes"]), 1)


class OlderRecords(Case):
    """The record of a meeting names the sound that it was written from, and its meeting by the
    identifier that it had then. The meeting can have another beginning or another end since."""

    def setUp(self):
        super().setUp()
        self.client = self.paired()

    def record(self, meeting: dict) -> dict:
        """The record is written a while after the recordings came, and before anything changes."""
        self.now += 60
        note = self.written("meeting", "What was said", meeting=meeting["id"],
                            input=meeting["sound"])
        self.now += 60
        return note

    def longer(self, *loud: int) -> tuple[dict, dict]:
        """The meeting of the periods 5 to 7 once was longer, because these periods counted as
        loud as well: what silence holds is judged by a week that goes on. The record was written
        then. The meeting as it is now, with its transcript, and the record."""
        self.day(self.client, T0, "qqqqqLLLqqqqqq")
        rows = self.store.sound(self.client.id, T0)
        then, _ = meetings.found([{**row, "far": max(one["far"] for one in rows)}
                                  if (row["start"] - T0) // P in loud else row for row in rows],
                                 self.now)
        self.store.set_meetings("acme", self.client.id, T0, then)
        note = self.record(self.store.meetings("acme")[0])
        self.watch.judge("acme", self.client.id, T0)
        [now] = self.store.meetings("acme")
        self.assertNotEqual(now["sound"], then[0]["sound"])
        self.transcribed(now)
        return now, note

    def silent(self, client) -> None:
        """The recordings of the periods 4 to 7 are delivered again with other bytes, in which
        nobody talks."""
        for start in range(T0 + 4 * P, T0 + 8 * P, P):
            name = self.deliver(client, start, start + P - 1, ring.AUDIO, size=101)
            self.store.note_sound(client.id, "acme", name, start,
                                  self.store.segment(client.id, name)["sha256"],
                                  {"far": SIZES["q"], "near": SIZES["q"], "seconds": float(P)})
        self.watch.once()

    def goes(self, note: dict, first: int, last: int) -> bool:
        """Have the stretch deleted. Whether the record went, as the plan had said it would."""
        shown = [one["id"] for one in self.plan(first, last)["plan"]["notes"]]
        self.delete(first, last)
        left = [one["id"] for one in self.store.notes.listed("acme")[0]]
        self.assertEqual(shown, [] if note["id"] in left else [note["id"]])
        return note["id"] not in left

    def test_one_of_a_meeting_that_began_later_then_goes_with_the_meeting(self):
        self.day(self.client, T0 - 8 * P, "qqqqqqqq")
        self.day(self.client, T0 + 4 * P, "LLLLqqqq")
        self.watch.once()
        [then] = self.store.meetings("acme")
        note = self.record(then)
        self.day(self.client, T0, "qLLL")       # it comes late
        self.watch.once()
        [now] = self.store.meetings("acme")
        self.assertEqual((now["id"], now["start"]), (then["id"], T0))
        self.assertTrue(self.goes(note, T0 + P, T0 + P + 10))

    def test_one_of_a_meeting_that_is_none_any_more_goes_where_it_began_in_the_stretch(self):
        self.day(self.client, T0, "qqqqLLLLqqqqqqqqLLLLqqqq")
        self.watch.once()
        note = self.record(self.store.meetings("acme")[0])
        self.silent(self.client)
        self.assertEqual(self.meetings(), [(15, 21, "waiting")])
        for period, goes in ((1, False), (9, False), (17, False), (3, True)):
            with self.subTest(period=period):
                start = T0 + period * P
                self.assertEqual(self.goes(note, start, start + 10), goes)

    def test_one_whose_sound_was_replaced_since_goes_with_all_that_its_meeting_can_have_held(self):
        """Nothing says any more how far the meeting went."""
        self.day(self.client, T0, "qqqqLLLLqqqqqqqqLLLLqqqq")
        self.watch.once()
        note = self.record(self.store.meetings("acme")[0])
        self.silent(self.client)
        self.assertTrue(self.goes(note, T0 + 6 * P, T0 + 6 * P + 10))

    def test_one_of_a_meeting_that_began_earlier_then_goes_by_the_sound_of_then(self):
        now, note = self.longer(4)
        self.assertEqual((note["meeting"], now["start"]), (now["id"], T0 + 4 * P))
        self.assertTrue(self.goes(note, T0 + 6 * P, T0 + 6 * P + 10), "from the middle of both")

    def test_one_of_a_meeting_that_ended_later_then_goes_by_the_sound_of_then(self):
        now, note = self.longer(8)
        self.assertEqual(note["meeting"], now["id"])
        self.assertFalse(self.goes(note, T0 + 10 * P, T0 + 10 * P + 10), "of neither")
        self.assertTrue(self.goes(note, T0 + 9 * P, T0 + 9 * P + 10), "of the longer one alone")
        self.assertEqual(self.store.meeting("acme", now["id"])["state"], "ready")

    def test_one_of_another_computer_stays(self):
        other = self.paired("tower")
        self.day(self.client, T0, "qqqqLLLLqqqq")
        self.day(other, T0, "qqqqLLLLqqqq")
        self.watch.once()
        [note] = [self.record(meeting) for meeting in self.store.meetings("acme")
                  if meeting["client"] == other.id]
        self.silent(other)
        self.delete(T0, T0 + 12 * P, clients=[self.client.id])
        self.assertEqual([one["id"] for one in self.store.notes.listed("acme")[0]], [note["id"]])

    def test_one_that_the_owner_keeps_stays(self):
        now, note = self.longer(4)
        self.delete(T0 + 6 * P, T0 + 6 * P + 10, keep_notes=True)
        self.assertEqual([one["id"] for one in self.store.notes.listed("acme")[0]], [note["id"]])


class ThePlan(Case):
    def test_looking_changes_nothing(self):
        client = self.paired()
        self.day(client, T0, "qqqqLLLLqqqq")
        self.watch.once()
        document, _ = self.transcribed(self.store.meetings("acme")[0])

        def everything():
            return list(self.store._connection.iterdump()), sorted(self.data.rglob("*"))

        before = everything()
        self.assertEqual(self.plan(T0, T0 + 12 * P)["recordings"], 12)
        self.assertEqual(everything(), before)
        self.assertTrue(document.exists())

    def test_it_says_what_each_computer_loses(self):
        client, other = self.paired(), self.paired("tower")
        self.paired("idle")
        self.deliver(client, T0 + 10, T0 + 200)
        self.deliver(client, T0 + 9, None, ring.AUDIO, size=50)
        self.deliver(other, T0 + 60, T0 + 120)
        answer = self.plan(T0 + 100, T0 + 110)
        self.assertEqual({key: answer[key] for key in answer if key != "plan"}, {
            "number": None, "removed": {"from": T0 + 9, "to": T0 + P}, "recordings": 3,
            "bytes": 250, "meetings": 0, "notes": 0, "statements": 0, "downloads": 0, "work": 0,
            "replies": 0, "unfinished": 0})
        # Both were paired in the same second, so nothing says which is listed first.
        self.assertEqual({one.pop("id"): one for one in answer["plan"]["clients"]}, {
            client.id: {"name": "laptop", "removed": {"from": T0 + 9, "to": T0 + P},
                        "recordings": 2, "bytes": 150, "without_end": 1},
            other.id: {"name": "tower", "removed": {"from": T0 + 60, "to": T0 + 120},
                       "recordings": 1, "bytes": 100, "without_end": 0}})

    def test_a_computer_that_is_named_is_listed_also_where_it_loses_nothing(self):
        client = self.paired()
        answer = self.plan(T0, T0 + 10, clients=[client.id])
        self.assertIsNone(answer["removed"])
        self.assertEqual(answer["plan"]["clients"], [
            {"id": client.id, "name": "laptop", "removed": None, "recordings": 0, "bytes": 0,
             "without_end": 0}])

    def test_what_is_deleted_is_what_the_plan_said(self):
        self.deliver(self.paired(), T0, T0 + 299)
        plan = self.plan(T0, T0 + 10)
        self.assertEqual(self.delete(T0, T0 + 10), {**plan, "number": 1})

    def test_more_than_was_confirmed_is_not_deleted_and_the_new_plan_is_answered(self):
        client = self.paired()
        self.deliver(client, T0 + 10, T0 + 200)
        shown = self.plan(T0 + 100, T0 + 110)["removed"]
        for name, start, ended in (("earlier", T0 + 9, T0 + 150), ("later", T0 + 20, T0 + 201)):
            with self.subTest(name):
                other = self.paired(name)
                self.deliver(other, start, ended)
                with self.assertRaises(deletion.DeletionError) as refused:
                    self.deletions.by_owner("acme", {"from": T0 + 100, "to": T0 + 110,
                                                     "within": shown})
                self.assertEqual((refused.exception.code, refused.exception.status),
                                 ("changed", 409))
                self.assertEqual(refused.exception.more["recordings"], 2)
                self.assertEqual(refused.exception.more, self.plan(T0 + 100, T0 + 110))
                self.assertEqual((len(self.held(client)), len(self.held(other))), (1, 1))
                self.assertEqual(self.store.deletions(), [])
                self.delete(T0, T0 + P, clients=[other.id])
                with self.store.transaction() as db:
                    db.execute("DELETE FROM deleted")
                    db.execute("DELETE FROM deletions")

    def test_what_arrived_since_within_what_was_confirmed_goes_too(self):
        client = self.paired()
        self.deliver(client, T0 + 10, T0 + 200)
        shown = self.plan(T0 + 100, T0 + 110)["removed"]
        self.deliver(client, T0 + 10, T0 + 200, ring.AUDIO)
        answer = self.deletions.by_owner("acme", {"from": T0 + 100, "to": T0 + 110,
                                                  "within": shown})
        self.assertEqual(answer["recordings"], 2)

    def test_copies_of_the_records_beside_them_are_named(self):
        for name in ("server.db.before-0.0.1", "server.db.old", "other.db"):
            (self.data / name).write_bytes(b"")
        (self.data / "server.db.directory").mkdir()
        self.assertEqual(self.plan(T0, T0 + 10)["plan"]["copies"], [
            str(self.data / "server.db.before-0.0.1"), str(self.data / "server.db.old")])


if __name__ == "__main__":
    unittest.main()
