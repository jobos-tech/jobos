"""What the server does with a recording whose words are read (`jobos.server.text_pass.Pass`): what
it takes over, what becomes of a go that something went wrong with, the directory in which the
pictures lie, the words that are past their limit, and what stands in the log."""

import contextlib
import io
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, paths
from jobos.server import archive, deletion, run, text_engines, text_pass
from jobos.server.store import Store
from tests.care_records_case import P, T0, Doing, content
from tests.text_pass_case import (KNOWN, SCREEN, WAIT, Reading, Records, Said, ffmpeg, line,
                                  pictures, remove_patiently, settings)

DAY = 86400
GB = archive.GIGABYTE
MORE = ((0, 0, 10000, 1), (10000, 10000, 20000, 1), (20000, 20000, 30000, 2))
AGAIN = int(text_pass.AGAIN / text_pass.LOOK)
"""How many looks lie between two tries where nothing can be read."""


class WhatIsTakenOver(Reading):
    def test_what_was_read_is_in_the_records_while_the_process_reads_on(self):
        name = self.recorded()
        self.looks()
        self.assertIsNone(self.read(name))
        for read, kept in (((), {0: "waiting", 10000: "waiting"}),
                           (((10000, "last"),), {0: "waiting", 10000: "last"}),
                           (((10000, "last"), (0, "first")), {0: "first", 10000: "last"})):
            self.child.reads(*read)
            self.looks()
            self.assertEqual(self.read(name), kept)
        self.assertIsNone(self.child.returncode, "it is not ended")

    def test_what_it_read_last_is_taken_over_when_it_has_ended(self):
        name = self.recorded()
        self.looks()
        self.child.reads((10000, "last"), (0, "first"))
        self.child.is_done()
        self.looks()
        self.assertEqual(self.read(name), {0: "first", 10000: "last"})
        self.assertIsNone(self.reading.child)

    def test_a_process_that_goes_on_after_its_outcome_is_ended(self):
        """An engine can keep it from ending, with a thread of its own."""
        self.recorded()
        self.looks()
        child = self.child
        child.reads((0, "read"), (10000, "read"))
        child.is_done()
        child.returncode = None
        self.looks()
        self.assertTrue(child.was_ended)
        self.assertIsNone(self.reading.child)

    def test_nothing_is_written_where_nothing_was_read_since_the_last_look(self):
        self.recorded()
        self.looks()
        self.child.reads((0, "read"))
        self.looks()
        with mock.patch.object(self.texts, "write", side_effect=AssertionError("written")):
            self.looks(5)


class TheServerEnds(Reading):
    def test_in_the_middle_of_a_picture(self):
        name = self.recorded()
        self.looks()
        child = self.child
        child.reads((10000, "last"))        # since the thread looked last
        child.stage("picture", 0)
        self.reading.end()
        self.assertTrue(child.was_ended)
        self.assertEqual(self.read(name), {0: "waiting", 10000: "last"})
        self.assertFalse(self.work.exists())
        self.reading = self.server()
        self.looks()
        self.assertEqual((self.begun()[-1], self.child.task["chosen"]),
                         ((name, 1), [[0, 0, 10000]]), "the picture is read by the next server")

    def test_while_the_pictures_are_got_out(self):
        self.recorded()
        self.looks()
        self.child.stage("pictures")
        self.reading.end()
        self.assertEqual(self.rows(), [], "that is no fault of the recording")

    def test_and_the_directory_goes_also_where_the_records_take_nothing_more(self):
        self.recorded()
        self.looks()
        self.child.reads((0, "read"))
        with mock.patch.object(self.texts, "write", side_effect=sqlite3.OperationalError):
            with self.assertRaises(sqlite3.OperationalError):
                self.reading.end()
        self.assertTrue(self.started[-1].was_ended)
        self.assertFalse(self.work.exists())

    def test_what_a_killed_server_left_goes_at_the_next_start_whatever_the_engine_is(self):
        self.recorded()
        for engine in ("hooked", "off", "not_there"):
            with self.subTest(engine):
                self.reading = self.server()
                self.looks()
                self.child.reads((0, "read"))
                self.assertTrue((self.work / "001.jpg").exists())
                self.reading = self.server(engine)
                self.assertFalse(self.work.exists())
        self.assertEqual(self.rows(), [], "what was not taken over is read again")


class TenMinutesInOneStage(Reading):
    def setUp(self):
        super().setUp()
        self.name = self.recorded()
        self.looks()

    def test_the_looks_are_counted(self):
        child = self.child
        child.stage("pictures")
        self.looks(300)
        self.assertIsNone(child.returncode)
        self.looks()
        self.assertTrue(child.was_ended)
        self.assertEqual(text_pass.LOOK * text_pass.LOOKS, 600)

    def test_a_computer_that_slept_in_the_middle_of_a_picture_has_lost_nothing(self):
        child = self.child
        child.reads()
        child.stage("picture", 0)
        self.looks(2)
        self.ticks.now += 8 * 3600
        self.looks(200)
        self.assertIsNone(child.returncode)
        child.reads((0, "read"))
        self.looks()
        self.assertEqual(self.read(self.name)[0], "read")

    def test_each_stage_has_its_own(self):
        child = self.child
        child.reads()
        for at in (0, 10000):
            child.stage("picture", at)
            self.looks(300)
        self.assertIsNone(child.returncode)
        self.looks()
        self.assertTrue(child.was_ended)

    def test_a_rest_is_no_stage_before_it_is_over(self):
        child = self.child
        child.reads((0, "read"))
        child.rests(600)
        self.looks(300 + 299)
        self.assertIsNone(child.returncode)
        self.looks()
        self.assertTrue(child.was_ended, "as in a stage that began with the last look at the rest")


class WhoIsToBlame(Reading):
    """What a go comes to that something went wrong with: the picture, the recording, or nobody."""

    def setUp(self):
        super().setUp()
        self.name = self.recorded()
        self.looks()

    def comes_back(self, looks: int) -> None:
        """No process is started before the look with this number."""
        count = len(self.started)
        self.looks(looks - 1)
        self.assertEqual(len(self.started), count)
        self.looks()
        self.assertEqual(len(self.started), count + 1)

    def ends(self, late: bool = False, status: int = -11) -> None:
        """Have the process end by itself, or by the ten minutes."""
        child = self.child
        if late:
            self.looks(301)
            self.assertTrue(child.was_ended)
        else:
            child.ends(status)
            self.looks()
        self.assertIsNot(self.reading.child, child)

    # The picture

    def test_a_picture_that_ends_the_process_waits_for_the_second_go_and_has_failed_then(self):
        for late in (False, True):
            with self.subTest(late=late):
                self.reading.end()
                self.name = self.recorded(1 + late)
                self.reading = self.server(share=100)
                self.looks()
                self.child.reads(chosen=MORE)
                self.child.stage("picture", 0)
                self.ends(late)
                self.assertEqual(self.read(self.name),
                                 {0: "waiting", 10000: "waiting", 20000: "waiting"})
                self.assertEqual((self.child.task["go"], self.child.task["chosen"]),
                                 (1, [[10000, 10000, 20000]]))
                self.child.reads((10000, "read"), chosen=())
                self.child.is_done()
                self.recorded_before(1 + late)
                self.looks()
                self.assertEqual((self.child.task["go"], self.child.task["chosen"]),
                                 (2, [[0, 0, 10000], [20000, 20000, 30000]]))
                self.child.reads(chosen=())
                self.child.stage("picture", 0)
                self.ends(late)
                self.assertEqual(self.read(self.name),
                                 {0: "failed", 10000: "read", 20000: "waiting"})
                self.assertEqual(self.child.task["chosen"], [[20000, 20000, 30000]])

    def recorded_before(self, period: int) -> None:
        """Every recording of an earlier period is read, so that none waits for its first go."""
        for row in self.store.segments("acme"):
            if row["start"] < T0 + period * P:
                self.texts.write(row, "hooked 1.0", chosen=[[0, 0, 1000, 1]], read=[[0, []]])

    def test_one_that_the_engine_raises_on_has_failed_at_once(self):
        self.child.reads((10000, None), (0, "read"))
        self.child.is_done()
        self.looks()
        self.assertEqual(self.read(self.name), {0: "read", 10000: "failed"})
        self.looks(50)
        self.assertEqual(len(self.started), 1, "it is not read again")

    # The recording

    def test_pictures_that_cannot_be_got_out_are_tried_once_more_and_given_up_with_the_reason(self):
        said = Said(self)
        self.child.is_done(failure=text_pass.UNREAD)
        self.looks()
        self.assertIsNone(self.texts.recording(self.studio.id, self.name)["reason"])
        self.assertEqual((self.begun(), said.lines), ([(self.name, 1)] * 2, []))
        self.child.is_done(failure=text_pass.UNREAD)
        self.looks()
        self.assertEqual(self.texts.recording(self.studio.id, self.name)["reason"],
                         text_pass.UNREAD)
        self.looks(50)
        self.assertEqual(len(self.started), 2)
        self.assertEqual(said.lines, [
            f"WARNING the words on the screens: {self.name} of {self.studio.id} is given up. "
            "The pictures of this recording could not be got out."])
        self.recorded(size=120)     # it is delivered again, with other bytes
        self.looks(10)
        self.assertEqual(len(self.started), 3)

    def test_also_where_that_stage_ends_the_process_or_takes_ten_minutes(self):
        for late, how in ((False, "ended with status -11"),
                          (True, "took longer than ten minutes and was ended")):
            with self.subTest(late=late):
                self.reading.end()
                self.name = self.recorded(1 + late)
                self.reading = self.server(share=100)
                self.looks()
                for _ in range(2):
                    self.assertEqual(self.begun()[-1], (self.name, 1))
                    self.child.stage("pictures")
                    self.ends(late)
                self.assertEqual(self.texts.recording(self.studio.id, self.name)["reason"],
                                 "The pictures of this recording could not be got out: the "
                                 f"process that does it {how}.")
                self.assertNotEqual(self.begun()[-1], (self.name, 1))

    def test_a_recording_whose_name_the_archive_does_not_know_holds_up_no_other(self):
        self.reading.end()
        self.store.record_segment(self.studio.id, "acme", "v-tomorrow.mkv", "v", T0 + P, 10,
                                  "a" * 64)
        self.reading = self.server()
        self.looks(3)
        self.assertEqual(self.begun()[-1], (self.name, 1))
        self.assertEqual(self.texts.recording(self.studio.id, "v-tomorrow.mkv")["reason"],
                         text_pass.UNREAD)

    # Nobody

    def is_broken(self, sentence: str, engine: str = "hooked 1.0") -> None:
        """Nothing is noted on any recording, the records say why, and the log says it once.
        Ten minutes later it is tried again."""
        self.assertIsNone(self.reading.child)
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.texts.state(),
                         {"engine": engine, "sentence": sentence, "since": self.now})
        self.assertEqual(self.said.lines,
                         [f"WARNING the words on the screens are not read: {sentence}"])
        self.said.lines.clear()
        self.assertEqual(text_pass.AGAIN, 600)
        self.comes_back(AGAIN)

    def test_an_engine_that_does_not_work(self):
        self.said = Said(self)
        self.child.is_done(broken="It reads none of the words.")
        self.looks()
        self.is_broken("It reads none of the words.")
        self.child.is_done(broken="It reads none of the words.")
        self.looks(5)
        self.assertEqual(self.said.lines, [], "it is said once")
        self.assertEqual(self.rows(), [])

    def test_a_process_that_ends_before_its_first_stage(self):
        self.said = Said(self)
        self.ends(status=1)
        self.is_broken("The process that reads the pictures ended with status 1 and did not say "
                       "why.")

    def test_one_that_does_not_come_to_its_first_stage(self):
        self.said = Said(self)
        self.ends(late=True)
        self.is_broken("The process that reads the pictures did nothing for ten minutes and was "
                       "ended.")

    def test_one_that_ends_while_it_rests_keeps_what_it_has_read(self):
        self.child.reads((10000, "read"))
        self.child.rests(60)
        self.ends(status=-9)
        self.assertEqual(self.read(self.name), {0: "waiting", 10000: "read"})
        self.assertEqual(self.texts.state()["sentence"], "The process that reads the pictures "
                         "ended with status -9 and did not say why.")
        self.comes_back(AGAIN)
        self.assertEqual(self.child.task["chosen"], [[0, 0, 10000]])

    def test_an_engine_that_ends_the_process_over_the_known_words(self):
        self.said = Said(self)
        self.child.stage("engine")
        self.ends(status=3)
        self.is_broken("hooked 1.0 did not read the picture that JobOS tries it with: the process "
                       "that reads ended with status 3.")

    def test_one_that_does_not_come_back_from_them(self):
        self.said = Said(self)
        self.child.stage("engine")
        self.ends(late=True)
        self.assertEqual(self.said.lines, [
            "WARNING the words on the screens are not read: hooked 1.0 did not read the picture "
            "that JobOS tries it with: the process that reads took longer than ten minutes and "
            "was ended."])
        self.assertEqual(self.rows(), [])

    def test_a_process_of_another_jobos_than_the_server(self):
        self.said = Said(self)
        self.ends(status=text_pass.OTHER_FORM)
        self.is_broken("JobOS was brought up to date while its server was running, and the two do "
                       "not fit together. Start the server again: with `jobos server autostart "
                       "on` where it starts at login, and otherwise with `jobos server stop` and "
                       "`jobos server run`.")

    def test_that_status_of_a_process_that_had_begun_is_not_taken_for_it(self):
        self.child.reads()
        self.child.stage("picture", 0)
        self.ends(status=text_pass.OTHER_FORM)
        self.assertIsNone(self.texts.state()["sentence"])
        self.assertEqual(self.child.task["chosen"], [[10000, 10000, 20000]])

    def test_a_process_that_cannot_write(self):
        self.said = Said(self)
        self.child.stage("pictures")
        self.ends(status=text_pass.NOT_WRITTEN)
        self.is_broken(f"The process that reads the pictures cannot write into {self.work}.")

    def test_one_that_cannot_write_for_want_of_room(self):
        self.child.stage("pictures")
        self.free_room.return_value = 0
        self.ends(status=text_pass.NOT_WRITTEN)
        self.assertIn("The server reads on when there is more room: 0.0 GB are free on its disk",
                      self.texts.state()["sentence"])
        self.assertEqual(self.rows(), [])

    def test_a_process_that_cannot_be_started(self):
        self.said = Said(self)
        self.reading.end()
        refused = OSError(11, "Resource temporarily unavailable")
        with mock.patch.object(text_pass, "start_child", side_effect=refused):
            self.reading = self.server()
            self.looks()
        self.assertFalse(self.work.exists())
        self.is_broken("The process that reads the pictures cannot be started: Resource "
                       "temporarily unavailable.")


class WithoutAnEngine(Reading):
    def test_what_is_missing_is_said_and_no_process_is_started(self):
        said = Said(self)
        self.recorded()
        self.reading = self.server("not_there")
        self.looks(3 * AGAIN)
        self.assertEqual(self.started, [])
        [line] = said.lines
        self.assertIn("The setting `screen_text.engine` is 'not_there', and no engine is "
                      "registered under that name", line)
        state = self.texts.state()
        self.assertEqual(state["engine"], None)
        self.assertTrue(line.endswith(state["sentence"]))

    def test_nothing_is_said_of_it_where_no_recording_waits(self):
        said = Said(self)
        self.reading = self.server("not_there")
        with mock.patch.object(text_pass.text_engines, "choose", side_effect=AssertionError):
            self.looks(3 * AGAIN)
        self.assertEqual((said.lines, self.texts.state()), ([], None))

    def test_turned_off_it_reads_nothing_and_the_log_says_nothing_of_it(self):
        said = Said(self)
        self.recorded()
        self.reading = self.server("off")
        self.looks(AGAIN)
        self.assertEqual((self.started, said.lines), ([], []))

    def test_a_recognizer_that_was_just_installed_is_found_within_half_a_minute(self):
        """As after `jobos words install`. The question costs a look for the files: it starts no
        process, and imports nothing of the packages that it finds."""
        self.recorded()
        self.reading = self.server("rapidocr")
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(sys, "path", [directory, *sys.path]), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError):
            self.looks(int(text_pass.IDLE / text_pass.LOOK) * 5)
            self.assertIn("No text recognition is installed", self.texts.state()["sentence"])
            for name in ("rapidocr", "onnxruntime"):
                Path(directory, name).mkdir()
                Path(directory, name, "__init__.py").write_text("raise AssertionError\n")
            self.looks(int(text_pass.IDLE / text_pass.LOOK))
            self.assertEqual(len(self.started), 1)
            self.assertEqual({"rapidocr", "onnxruntime"} & set(sys.modules), set())
        self.assertEqual(text_pass.IDLE, 20)

    def test_one_that_went_while_the_server_ran_is_found_as_soon_once_it_is_back(self):
        """An install of JobOS over an older version takes the recognizer away beside the server. The
        process that reads finds none then, and `jobos words install` brings it back."""
        self.recorded()
        self.reading, sentence = self.server("rapidocr"), "No text recognition is installed."
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(sys, "path", [directory, *sys.path]):
            packages = [Path(directory, name) for name in ("rapidocr", "onnxruntime")]

            def installs():
                for package in packages:
                    package.mkdir()
                    (package / "__init__.py").write_text("")

            installs()
            self.looks()
            for package in packages:
                shutil.rmtree(package)
            self.child.is_done(broken=sentence)
            self.looks()
            state = self.texts.state()
            self.assertEqual((state["engine"], state["sentence"]), (None, sentence))
            installs()
            self.looks(int(text_pass.IDLE / text_pass.LOOK))
            self.assertEqual(len(self.started), 2)

    def test_ten_minutes_stay_where_something_is_there_and_cannot_be_used(self):
        """An engine of a package that lacks something, a name that nobody has registered, and a
        reading that is turned off."""
        self.recorded()
        engine, _ = text_pass.text_engines.choose(settings())
        real, asked = text_pass.text_engines.choose, []
        for name in (None, "not_there", "off"):
            self.reading = self.server(name) if name else self.server()
            asked.clear()
            with self.subTest(name), \
                    mock.patch.object(engine, "missing", return_value="Its model is missing."), \
                    mock.patch.object(text_pass.text_engines, "choose",
                                      lambda given: asked.append(given) or real(given)):
                self.looks(AGAIN)
                self.assertEqual(len(asked), 1)
                self.looks()
                self.assertEqual(len(asked), 2)
        self.assertEqual(self.started, [])

    def test_an_engine_that_is_there_again_is_found_within_ten_minutes(self):
        said = Said(self)
        self.recorded()
        engine, _ = text_pass.text_engines.choose(settings())
        with mock.patch.object(engine, "missing", return_value="Its model is missing."):
            self.looks(AGAIN)
            self.assertEqual(self.started, [])
            self.assertEqual(self.texts.state()["sentence"], "Its model is missing.")
        self.looks()
        self.assertEqual(len(self.started), 1)
        self.assertEqual(said.lines,
                         ["WARNING the words on the screens are not read: Its model is missing."],
                         "that they are read again is said when they are")
        self.child.reads((0, "read"))
        self.looks()
        self.assertEqual(said.lines[1:],
                         ["INFO the words on the screens are read again, with hooked 1.0"])


class RoomOnTheDisk(Reading):
    SENTENCE = ("The server reads on when there is more room: {free} GB are free on its disk, and "
                "it keeps 5 GB free. Reading a recording needs 0.2 GB beside them.")

    def test_no_process_is_started_where_less_than_the_reserve_and_a_little_is_free(self):
        said = Said(self)
        self.archive.reserve = 5 * GB
        self.recorded()
        self.free_room.return_value = 5_199_999_999
        self.looks()
        self.free_room.assert_called_with(self.state)
        self.assertEqual(self.started, [])
        self.assertEqual(self.texts.state()["sentence"], self.SENTENCE.format(free="5.2"))
        self.free_room.return_value = 3 * GB
        self.looks(AGAIN)
        self.assertEqual(self.texts.state()["sentence"], self.SENTENCE.format(free="3.0"))
        self.assertEqual(said.lines, ["WARNING the words on the screens are not read: "
                                      + self.SENTENCE.format(free="5.2")],
                         "once, though the numbers are others")
        self.assertEqual((self.started, self.rows()), ([], []))
        self.free_room.return_value = 5_200_000_000
        self.looks(AGAIN)
        self.assertEqual(len(self.started), 1)

    def test_nothing_is_said_of_it_where_no_recording_waits(self):
        self.free_room.return_value = 0
        self.looks(3)
        self.assertIsNone(self.texts.state())


class TheRecordingChanges(Reading):
    def setUp(self):
        super().setUp()
        self.name = self.recorded()
        self.looks()

    def test_one_that_is_delivered_again_with_other_bytes_is_read_anew(self):
        first = self.child
        first.reads((10000, "old"))
        self.looks()
        self.recorded(size=120)
        self.assertEqual(self.rows(), [], "its words go in the moment of the delivery")
        first.reads((10000, "old"), (0, "old"))
        self.looks()
        self.assertTrue(first.was_ended)
        self.assertEqual(self.rows(), [])
        self.assertEqual((self.begun(), self.child.task["chosen"]),
                         ([(self.name, 1)] * 2, None))
        self.assertNotEqual(first.task["sha256"], self.child.task["sha256"])

    def test_its_old_words_go_with_the_reading_off_and_broken_as_well(self):
        for period, engine in enumerate(("hooked", "off", "not_there"), 1):
            with self.subTest(engine):
                self.reading.end()
                name = self.recorded(period)
                self.texts.write(self.store.segment(self.studio.id, name), "hooked 1.0",
                                 chosen=[[0, 0, 1000, 1]], read=[[0, []]])
                self.reading = self.server(engine)
                self.recorded(period, size=60)      # a shorter one
                self.assertIsNone(self.read(name))
                self.looks(3)
                self.assertIsNone(self.read(name))

    def test_a_delivery_of_the_same_bytes_changes_nothing(self):
        self.child.reads((10000, "read"))
        self.looks()
        kept = self.rows()
        status, _ = self.request(self.studio, self.name, content(self.name), T0 + 299)
        self.assertEqual((status, self.rows()), (200, kept))
        self.child.reads((10000, "read"), (0, "read"))
        self.looks()
        self.assertEqual(len(self.started), 1)
        self.assertEqual(self.read(self.name), {0: "read", 10000: "read"})

    def test_one_whose_file_goes_for_its_age_is_finished_with_the_pictures_that_are_out(self):
        self.store.mark_pruned(self.store.segment(self.studio.id, self.name))
        self.child.reads((0, "read"), (10000, "read"), chosen=MORE)
        self.child.is_done()
        self.looks(30)
        self.assertEqual(self.read(self.name), {0: "read", 10000: "read", 20000: "waiting"})
        self.assertEqual(self.texts.recording(self.studio.id, self.name)["state"], "in_part")
        self.assertEqual(len(self.started), 1, "a second go has nothing to read")


class Interrupted(BaseException):
    """The process ends here, as one that is killed."""


class TheKeptChoice(Reading):
    """A go that is ended after each of its steps in turn, and what the next ones make of it. The
    process is the real one, run in this process, with pictures that the test gives it."""

    SCREENS = "aabbbccddeeffgg"
    CHOSEN = [5000, 20000, 30000, 40000, 50000, 60000, 70000]

    def setUp(self):
        super().setUp()
        self.hooked.read = lambda path: KNOWN if path.name == text_engines.PROBE else [
            line(path.stem)]
        patch = mock.patch.object(
            text_pass, "get_out",
            side_effect=lambda path, work, ffmpeg: pictures(work, self.SCREENS))
        patch.start()
        self.addCleanup(patch.stop)

    def goes(self, steps: int | None = None) -> bool:
        """Have the process that runs make its go, or end it after so many files that it has
        written. Whether it came to its end."""
        child, real, written = self.child, text_pass.Go._write, []
        # The stand-in for the process has laid a picture there, and a task without its form.
        (self.work / "001.jpg").unlink()
        files.write_json(self.work / "task.json", {"form": text_pass.FORM, **child.task})

        def write(go, name, value):
            real(go, name, value)
            written.append(name)
            if len(written) == steps:
                raise Interrupted

        with mock.patch.object(text_pass.Go, "_write", write):
            try:
                child.ends(text_pass.main([str(self.work / "task.json")], self.ticks,
                                          self.ticks.sleep))
            except Interrupted:
                child.ends(-9)
                return False
        return True

    def chosen(self) -> list[int]:
        kept = self.texts.recording(self.studio.id, self.name)
        return [round((one["at"] - kept["start"]) * 1000) for one in kept["pictures"]]

    def test_an_interrupted_go_is_finished_with_the_pictures_that_were_chosen_first(self):
        steps = 0
        while True:
            steps += 1
            with self.subTest(steps=steps):
                self.reading.end()
                self.name = self.recorded(steps)
                self.reading = self.server(share=100)
                self.looks()
                over = self.goes(steps)
                self.reading.end()
                kept = self.chosen() if self.read(self.name) else None
                # The next server is of a JobOS that chooses by another rule.
                self.reading = self.server(share=100)
                with mock.patch.object(text_pass, "SAME", -1), \
                        mock.patch.object(text_pass, "MANY", 0):
                    self.looks()
                    while self.reading.child is not None and self.begun()[-1][0] == self.name:
                        self.assertTrue(self.goes())
                        self.looks()
                read = self.read(self.name)
                if kept is None:
                    self.assertNotEqual(self.chosen(), self.CHOSEN, "by the other rule")
                else:
                    self.assertEqual((kept, self.chosen()), (self.CHOSEN, self.CHOSEN))
                self.assertEqual(read, {at: f"{at // 5000 + 1:03}" for at in read},
                                 "every one of them was read, and as the picture that it is")
            if over:
                break
        self.assertGreater(steps, 10)


class HowItBegins(Reading):
    """The three steps in which a process is begun, for a recording that was looked for before."""

    def begins(self, change) -> None:
        """Something happens between the question what is due and the start of its process."""
        real = self.texts.due

        def due(*given):
            found = real(*given)
            if change and found is not None and found["name"] == self.newest:
                change.pop()()
            return found

        with mock.patch.object(self.texts, "due", due):
            self.looks()

    def setUp(self):
        super().setUp()
        self.other, self.newest = self.recorded(0), self.recorded(1)

    def test_a_recording_that_is_gone_by_then_is_not_begun_and_the_next_one_is(self):
        self.begins([lambda: self.delete(T0 + P, T0 + P + 10)])
        self.assertEqual(self.begun(), [(self.other, 1)])

    def test_nor_is_one_whose_file_is_gone(self):
        self.begins([lambda: self.store.mark_pruned(
            self.store.segment(self.studio.id, self.newest))])
        self.assertEqual(self.begun(), [(self.other, 1)])

    def test_one_that_is_another_delivery_by_then_is_begun_as_that(self):
        self.begins([lambda: self.recorded(1, size=120)])
        self.assertEqual(self.begun(), [(self.newest, 1)])
        self.assertEqual(self.child.task["sha256"],
                         self.store.segment(self.studio.id, self.newest)["sha256"])

    def test_what_lies_in_the_directory_goes_first(self):
        self.work.mkdir()
        (self.work / "read.json").write_text("{}")
        self.looks()        # the stand-in for the process looks that its directory is empty
        self.assertEqual(len(self.started), 1)

    def test_nothing_is_begun_while_that_cannot_be_removed(self):
        self.work.mkdir()
        with mock.patch.object(shutil, "rmtree"):
            self.looks(5)
            self.assertEqual(self.started, [])
        self.looks()
        self.assertEqual(len(self.started), 1)

    @unittest.skipUnless(os.name == "posix", "the bits of the mode say it")
    def test_the_directory_is_closed_to_other_accounts(self):
        before = os.umask(0)
        try:
            self.looks()
        finally:
            os.umask(before)
        self.assertEqual(self.work.stat().st_mode & 0o777, 0o700)


class WhatCannotBeRemoved(Reading):
    """A directory in which something is held open, as Windows has it."""

    SAYS = "in which the pictures of a recording were read, stays for now: it could not be removed"

    @contextlib.contextmanager
    def held(self, times: int = 10 ** 6):
        """Have the next so many attempts to remove the directory refused, as Windows does it.
        Gives the list of them, each with whether it was to pass over what cannot be removed."""
        real, refused = shutil.rmtree, []

        def rmtree(path, ignore_errors=False):
            if len(refused) >= times:
                real(path, ignore_errors)
                return
            refused.append(ignore_errors)
            if not ignore_errors:
                raise PermissionError(13, "in use", str(path))

        with mock.patch.object(shutil, "rmtree", rmtree), \
                mock.patch.object(files, "WINDOWS", True), mock.patch.object(files.time, "sleep"):
            yield refused

    def test_what_is_refused_for_a_moment_is_waited_out(self):
        """So it can be after the end of a program that had a file open. A person who deletes would
        hear that something is left, and a server that ends would leave the pictures behind."""
        said, name = Said(self), self.recorded()
        for ends in (lambda: self.assertTrue(self.reading.forget([(self.studio.id, name)])),
                     self.reading.end):
            self.looks()
            self.assertTrue(self.work.exists())
            with self.held(5) as refused:
                ends()
            self.assertEqual(len(refused), 5)
            self.assertFalse(self.work.exists())
        self.assertEqual(said.lines, [])

    def test_it_is_tried_again_at_each_look_and_said_once_and_nothing_is_begun_meanwhile(self):
        said = Said(self)
        self.recorded()
        self.recorded(1)
        self.looks()
        self.child.reads((0, "read"), chosen=((0, 0, 10000, 1),))
        self.child.is_done()
        with self.held() as refused:
            self.looks(4)
        self.assertEqual(refused.count(True), 4)
        self.assertEqual(said.lines, [f"WARNING {self.work}, {self.SAYS}"])
        self.assertEqual(len(self.started), 1)
        self.looks()
        self.assertEqual(len(self.started), 2)

    def test_one_that_stayed_goes_with_the_engine_off_as_well(self):
        self.recorded()
        self.looks()
        with mock.patch.object(shutil, "rmtree"):
            self.reading = self.server("off")
            self.looks(2)
        self.assertTrue(self.work.exists())
        self.looks()
        self.assertFalse(self.work.exists())


class Forgetting(Reading):
    """`forget`, by which a deletion ends the work on what it has deleted."""

    def setUp(self):
        super().setUp()
        self.name = self.recorded()
        self.mine, self.other = (self.studio.id, self.name), (self.studio.id, "v-another.mkv")
        self.looks()

    def test_the_process_that_reads_one_of_them_is_ended_and_what_it_read_is_not_written(self):
        child = self.child
        child.reads((0, "read"))
        self.assertTrue(self.reading.forget([self.other, self.mine]))
        self.assertTrue(child.was_ended)
        self.assertFalse(self.work.exists())
        with mock.patch.object(self.texts, "due", return_value=None):
            self.looks(5)
        self.assertEqual(self.rows(), [])

    def test_one_that_reads_another_recording_goes_on(self):
        self.assertTrue(self.reading.forget([self.other]))
        self.assertTrue(self.reading.forget([("another pairing", self.name)]))
        self.assertTrue(self.reading.forget([]))
        self.assertIsNone(self.child.returncode)
        self.assertTrue((self.work / "001.jpg").exists())

    def test_with_nothing_to_forget_it_says_yes(self):
        self.reading.end()
        self.assertTrue(self.reading.forget([self.mine]))

    def test_a_directory_that_stays_is_a_no_until_it_is_gone(self):
        with mock.patch.object(shutil, "rmtree"):
            self.assertFalse(self.reading.forget([self.mine]))
            self.assertFalse(self.reading.forget([self.mine]))
            self.assertTrue(self.reading.forget([self.other]), "it holds nothing of that one")
        self.assertTrue(self.reading.forget([self.mine]))

    def test_one_that_an_earlier_server_left_can_be_of_any_recording(self):
        with mock.patch.object(shutil, "rmtree"):
            self.reading = self.server()
            self.assertFalse(self.reading.forget([self.other]))
        self.assertTrue(self.reading.forget([self.other]))
        self.assertFalse(self.work.exists())

    def test_a_look_that_waited_for_it_has_nothing_to_look_after(self):
        lock = self.reading.lock

        @contextlib.contextmanager
        def later():
            self.reading.lock = lock
            self.assertTrue(self.reading.forget([self.mine]))
            with lock:
                yield

        self.child.reads((0, "read"))
        self.reading.lock = later()
        with mock.patch.object(self.texts, "due", return_value=None):
            self.looks()
        self.assertTrue(self.started[0].was_ended)
        self.assertEqual(self.rows(), [])

    def test_it_waits_for_a_process_that_is_being_started_and_ends_it(self):
        self.reading.end()
        begun, goes_on = threading.Event(), threading.Event()

        def start(work, task):
            begun.set()
            self.assertTrue(goes_on.wait(WAIT))
            return self.start_child(work, task)

        with mock.patch.object(text_pass, "start_child", start):
            look = Doing(self.reading.look)
            self.addCleanup(goes_on.set)
            self.assertTrue(begun.wait(WAIT))
            forget = Doing(self.reading.forget, [self.mine])
            self.assertTrue(forget.waits())
            goes_on.set()
            self.assertTrue(look.ended() and forget.ended())
        self.assertTrue(forget.answer)
        self.assertTrue(self.started[-1].was_ended)
        self.assertFalse(self.work.exists())


class PastTheLimit(Reading):
    """`screen_text.keep_days`."""

    def setUp(self):
        super().setUp()
        self.names = [self.recorded(0), self.recorded(1)]
        for name in self.names:
            self.texts.write(self.store.segment(self.studio.id, name), "hooked 1.0",
                             chosen=[[0, 0, 1000, 1]], read=[[0, []]])

    def kept(self) -> list[str]:
        return [name for name in self.names if self.read(name) is not None]

    def test_what_is_past_it_goes_at_the_start_and_once_an_hour_whatever_the_engine_is(self):
        for engine in ("hooked", "off", "not_there"):
            with self.subTest(engine):
                self.setUp()
                self.now = T0 + 30 * DAY + 1
                self.reading = self.server(engine, keep_days=30)
                self.assertEqual(self.kept(), self.names)
                self.looks()
                self.assertEqual(self.kept(), self.names[1:])
                self.now += P
                self.looks(1799)
                self.assertEqual(self.kept(), self.names[1:])
                self.looks()
                self.assertEqual(self.kept(), [])

    def test_a_removal_that_fails_is_done_at_the_next_look(self):
        self.now = T0 + 30 * DAY + P + 1
        self.reading = self.server(keep_days=30)
        with mock.patch.object(self.texts, "expire", side_effect=sqlite3.OperationalError):
            with self.assertRaises(sqlite3.OperationalError):
                self.reading.look()
        self.assertEqual(self.kept(), self.names)
        self.looks()
        self.assertEqual(self.kept(), [])

    def test_what_went_is_not_read_again(self):
        self.now = T0 + 30 * DAY + P + 1
        self.reading = self.server(keep_days=30, back_days=100)
        self.looks(20)
        self.assertEqual((self.kept(), self.started), ([], []))

    def test_without_one_nothing_goes(self):
        self.now = T0 + 10000 * DAY
        for given in ({}, {"keep_days": 0}):
            self.reading = self.server(**given)
            self.looks(2)
            self.assertEqual(self.kept(), self.names)

    def test_a_recording_that_passes_it_while_it_is_read_is_not_written(self):
        name = self.recorded(2)
        self.now = T0 + 2 * P + DAY
        self.reading = self.server(keep_days=1)
        self.looks()
        child = self.child
        child.reads((0, "read"))
        self.now += 1
        self.looks()
        self.assertTrue(child.was_ended)
        self.assertIsNone(self.read(name))
        self.assertFalse(self.work.exists())


class HowItStands(Reading):
    """What `Texts.state` gives, which is written where it changes and at no other time."""

    def setUp(self):
        super().setUp()
        self.recorded()

    def changes(self) -> int:
        """How many rows were written since the records were opened."""
        return self.store._connection.total_changes

    def test_a_reading_that_works_is_written_down_once(self):
        self.looks()
        self.assertIsNone(self.texts.state(), "nobody knows yet whether it works")
        self.child.reads((0, "read"))
        self.looks()
        self.assertEqual(self.texts.state(),
                         {"engine": "hooked 1.0", "sentence": None, "since": self.now})
        begun, self.now = self.now, self.now + 60
        with mock.patch.object(self.texts, "write", return_value=True):
            before = self.changes()
            self.child.reads((0, "read"), (10000, "read"))
            self.looks()
            self.assertEqual(self.changes(), before)
        self.assertEqual(self.texts.state()["since"], begun)

    def test_one_that_does_not_is_written_down_once_for_each_sentence(self):
        begun = self.now
        for sentence in ("One.", "One.", "Another."):
            self.looks(2)
            self.child.is_done(broken=sentence)
            self.looks()
            before = self.changes()
            self.looks(AGAIN - 2)
            self.assertEqual(self.changes(), before)
            self.assertEqual(self.texts.state(),
                             {"engine": "hooked 1.0", "sentence": sentence, "since": begun})
            self.now += 600

    def test_what_is_said_of_another_engine_is_over_once_this_one_is_to_be_had(self):
        for was in (None, "another 2.0"):
            with self.subTest(was=was):
                self.reading.end()
                self.texts.note_state(was, "It is broken.")
                self.now += 60
                self.reading = self.server()
                self.looks()
                self.assertEqual(self.texts.state(), {
                    "engine": "hooked 1.0", "sentence": None, "since": self.now})

    def test_what_is_said_of_this_one_stays_until_it_works(self):
        self.texts.note_state("hooked 1.0", "It is broken.")
        self.reading = self.server()
        self.looks(5)
        self.assertEqual(self.texts.state()["sentence"], "It is broken.")


class TheLog(Reading):
    def setUp(self):
        super().setUp()
        self.name = self.recorded()
        self.said = Said(self)

    def test_a_program_that_has_set_no_log_up_gets_none_of_it_on_its_standard_error(self):
        printed = io.StringIO()
        logger = logging.getLogger("jobos.server")
        with mock.patch.object(logger, "handlers", []), \
                mock.patch.object(logging.getLogger(), "handlers", []), \
                contextlib.redirect_stderr(printed):
            self.reading = self.server("not_there")
            self.looks()
        self.assertEqual((self.texts.state()["engine"], printed.getvalue()), (None, ""))

    def test_one_line_when_the_reading_breaks_and_one_when_it_works_again(self):
        self.looks()
        for sentence in ("One.", "One.", "Another."):
            self.child.is_done(broken=sentence)
            self.looks(AGAIN + 1)
        self.child.reads((0, "read"))
        self.looks()
        self.child.reads((0, "read"), (10000, "read"))
        self.looks()
        self.assertEqual(self.said.lines, [
            "WARNING the words on the screens are not read: One.",
            "WARNING the words on the screens are not read: Another.",
            "INFO the words on the screens are read again, with hooked 1.0"])

    def test_a_server_that_starts_says_that_they_are_read_again_where_the_last_could_not(self):
        self.texts.note_state("hooked 1.0", "It is broken.")
        self.reading = self.server()
        self.looks()
        self.assertEqual(self.said.lines, [])
        self.child.reads((0, "read"))
        self.looks()
        self.assertEqual(self.said.lines,
                         ["INFO the words on the screens are read again, with hooked 1.0"])

    def test_and_says_why_they_are_not_read_where_the_last_said_it_as_well(self):
        self.texts.note_state("hooked 1.0", "It is broken.")
        self.reading = self.server()
        self.looks()
        self.child.is_done(broken="It is broken.")
        self.looks()
        self.assertEqual(self.said.lines,
                         ["WARNING the words on the screens are not read: It is broken."])

    def test_where_all_goes_well_there_is_one_line_a_day_with_the_counts(self):
        self.looks()
        self.child.reads((0, "read"), (10000, None))
        self.child.is_done()
        self.looks()
        self.recorded(1)
        self.looks(10)
        self.child.reads(*((at, "read") for at in range(0, 50000, 10000)), chosen=[
            [at, at, at + 10000, 1] for at in range(0, 50000, 10000)])
        self.child.is_done()
        self.looks()
        self.assertEqual(self.said.lines, [])
        first = time.strftime("%Y-%m-%d", time.localtime(self.now))
        self.now += DAY
        self.looks()
        self.assertEqual(self.said.lines, [f"INFO the words on the screens on {first}: pictures "
                                           "read 6, failed 1; recordings read 2, given up 0"])
        self.now += DAY
        self.looks()
        self.assertEqual(len(self.said.lines), 1, "nothing was read on that day")
        self.recorded(2)
        self.looks(10)
        self.child.reads((0, "read"), chosen=((0, 0, 10000, 1),))
        self.child.is_done()
        self.looks()
        self.now += DAY
        self.looks()
        self.assertEqual([said.partition("pictures ")[2] for said in self.said.lines[1:]],
                         ["read 1, failed 0; recordings read 1, given up 0"])

    def test_a_server_that_ends_says_what_it_has_read_of_the_day(self):
        self.looks()
        self.child.reads((0, "read"))
        self.reading.end()
        self.assertEqual([line.partition(": ")[2] for line in self.said.lines],
                         ["pictures read 1, failed 0; recordings read 1, given up 0"])

    def test_the_counts_have_what_was_given_up_and_the_pictures_that_ended_the_process(self):
        self.looks()
        for _ in range(2):
            self.child.is_done(failure=text_pass.UNREAD)
            self.looks()
        self.recorded(1)
        self.looks(10)
        self.child.reads(chosen=((0, 0, 10000, 2),))
        self.child.is_done()
        self.looks()
        self.assertEqual(self.child.task["go"], 2)
        self.child.stage("picture", 0)
        self.child.ends(9)
        self.looks()
        self.reading.end()
        self.assertEqual(self.said.lines[-1].partition(": ")[2],
                         "pictures read 0, failed 1; recordings read 0, given up 1")

    def test_a_look_that_fails_is_said_once_by_the_kind_of_the_error_and_the_place(self):
        stop, looked = threading.Event(), []

        def look():
            looked.append(None)
            if len(looked) == 7:
                stop.set()
            if len(looked) != 4:
                raise ValueError(f"cannot take {SCREEN!r}")

        with mock.patch.object(self.reading, "look", look):
            self.reading.run(stop, 0)
        self.assertEqual(len(looked), 7)
        self.assertEqual(len(self.said.lines), 2, "before and after the one that went well")
        for line in self.said.lines:
            self.assertTrue(line.startswith("ERROR reading the words on the screens failed "
                                            "(ValueError) and is tried again:\n"), line)
            self.assertIn("test_text_pass.py", line)
            self.assertNotIn(SCREEN, line)

    def test_what_the_records_did_not_take_is_taken_over_at_the_next_look(self):
        self.looks()
        self.child.reads((0, "read"))
        self.child.is_done()
        with mock.patch.object(self.store.screen_text, "write",
                               side_effect=sqlite3.OperationalError("database or disk is full")):
            with self.assertRaises(sqlite3.OperationalError):
                self.reading.look()
        self.assertIsNotNone(self.reading.child)
        self.looks()
        self.assertEqual(self.read(self.name)[0], "read")


class WithProcesses(Records):
    """The thread with processes of its own. The engine is the stand-in `scripted`, and an ffmpeg
    of the test's own gives the pictures `001` and `003`, of which the first go reads the second
    one first."""

    def setUp(self):
        super().setUp()
        remove_patiently(self, self.tmp)
        self.addCleanup(self.store.close)       # before that
        self.said = Said(self)
        self.settings = settings("scripted", share=100) | {"ffmpeg": ffmpeg(self.tmp)}
        # The looks are quick here, so that many more of them are allowed.
        for name, value in (("LOOK", 0.02), ("LOOKS", 10 ** 6), ("IDLE", 0.05), ("AGAIN", 0.05)):
            patch = mock.patch.object(text_pass, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.name = self.recorded()
        self.stop = threading.Event()

    def runs(self) -> threading.Thread:
        """Have a server read. Its thread, which is ended when the test is over."""
        reading = text_pass.Pass(self.store, self.archive, self.state, self.settings)
        reading.begin()
        thread = text_pass.start(reading, self.stop)
        self.addCleanup(self.ended, thread)
        return thread

    def ended(self, thread: threading.Thread) -> None:
        self.stop.set()
        thread.join(WAIT)
        self.assertFalse(thread.is_alive())

    def until(self, holds, what: str) -> None:
        deadline = time.monotonic() + WAIT
        while not holds():
            self.assertLess(time.monotonic(), deadline, what)
            time.sleep(0.02)

    def comes_to(self, kept: dict) -> None:
        self.until(lambda: self.read(self.name) == kept, f"the records do not come to {kept}")

    def nowhere(self, words: str) -> None:
        """The words are in no line of the server's log and in no file, but in the one by which
        the stand-in for the engine has them. The index that SQLite keeps beside its files holds
        no text, and Windows lets nobody read the bytes of it that SQLite has locked."""
        self.assertEqual(self.said.of(words), [])
        for file in self.tmp.rglob("*"):
            if (file.is_file() and file != self.packages.root / "script"
                    and not file.name.endswith("-shm")):
                self.assertNotIn(words.encode(), files.patiently(file.read_bytes), str(file))


class Processes(WithProcesses):
    def test_a_recording_is_read_from_its_delivery_to_its_words(self):
        thread = self.runs()
        self.comes_to({5000: f"{SCREEN} 002", 15000: f"{SCREEN} 004"})
        self.assertEqual(self.texts.recording(self.studio.id, self.name)["engine"],
                         "scripted 1.0")
        self.until(lambda: not self.work.exists(), "the directory stays")
        self.assertEqual([note["name"] for note in self.notes()],
                         ["probe.jpg", "004.jpg", "002.jpg"])
        self.assertEqual((thread.name, thread.daemon), ("jobos-text", True))
        self.ended(thread)
        self.assertEqual(len(self.said.lines), 1, self.said.lines)
        self.assertIn("pictures read 2, failed 0; recordings read 1, given up 0",
                      self.said.lines[0])

    def test_an_engine_that_ends_its_process_over_a_picture_loses_that_picture_alone(self):
        self.script(_004="ends")
        self.runs()
        self.comes_to({5000: f"{SCREEN} 002", 15000: "failed"})
        self.assertEqual([note["name"] for note in self.notes() if note["name"] != "probe.jpg"],
                         ["004.jpg", "002.jpg", "004.jpg"])

    def test_one_that_never_comes_back_is_ended_with_what_it_started(self):
        self.script(_004="hangs")
        self.runs()
        note = self.noted("004.jpg")
        self.script()
        ended, end_child = threading.Event(), text_pass.end_child

        def end(child):
            end_child(child)
            ended.set()

        # The looks are few until the server has ended the process, which it says itself here.
        # `gone` cannot be waited for in its place: on Windows it answers at once and asks nothing.
        with mock.patch.object(text_pass, "end_child", end), \
                mock.patch.object(text_pass, "LOOKS", 2):
            self.assertTrue(ended.wait(WAIT), "the process that hangs was not ended")
        self.assertTrue(self.gone(note["pid"]))
        self.assertTrue(self.gone(note["child"]))
        self.comes_to({5000: f"{SCREEN} 002", 15000: f"{SCREEN} 004"})

    def test_a_server_that_ends_in_the_middle_of_a_picture_leaves_nothing_behind(self):
        self.script(_002="hangs")
        thread = self.runs()
        note = self.noted("002.jpg")
        self.ended(thread)
        self.assertTrue(self.gone(note["pid"]))
        self.assertTrue(self.gone(note["child"]))
        self.assertFalse(self.work.exists())
        self.assertEqual(self.read(self.name), {5000: "waiting", 15000: f"{SCREEN} 004"})
        self.stop.clear()
        self.script()
        self.runs()
        self.comes_to({5000: f"{SCREEN} 002", 15000: f"{SCREEN} 004"})

    def test_what_an_engine_raises_and_prints_over_a_picture_is_nowhere(self):
        self.script(_002="raises", _004="raises")
        self.runs()
        self.comes_to({5000: "failed", 15000: "failed"})
        self.until(lambda: not self.work.exists(), "the directory stays")
        self.nowhere(SCREEN)

    def test_nor_is_what_it_raises_over_the_known_words(self):
        self.script(probe="raises")
        thread = self.runs()
        self.until(lambda: self.texts.state(), "the reading's state is not written")
        self.ended(thread)      # which would try again and again, each time in a new directory
        self.assertEqual(self.texts.state()["sentence"],
                         "scripted failed on the picture that JobOS tries it with: ValueError.")
        self.assertEqual(self.said.of("not read"), [
            "WARNING the words on the screens are not read: " + self.texts.state()["sentence"]])
        self.nowhere(SCREEN)
        self.assertEqual(self.rows(), [])


class TheServer(WithProcesses):
    """The thread as a part of the server that `run.serve` runs."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp)})
        patch.start()
        self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())
        self.assertEqual((self.dirs.data, self.dirs.state), (self.data, self.state))
        # The server goes by the clock of the computer.
        self.name = self.deliver(self.studio, int(time.time()) // P * P - P)

    def serves(self, **more) -> tuple[Doing, threading.Event]:
        """Start the server. It has ended when the test is over. With the event that ends it."""
        (self.dirs.config / "server.json").write_text(json.dumps(
            self.settings | {"min_free_gb": 0} | more))
        stop, ready = threading.Event(), threading.Event()
        server = Doing(run.serve, self.dirs, "127.0.0.1:0", stop=stop, ready=ready)
        self.addCleanup(server.ended)
        self.addCleanup(stop.set)
        self.assertTrue(ready.wait(WAIT), server.error)
        return server, stop

    @staticmethod
    def reads() -> bool:
        return "jobos-text" in {thread.name for thread in threading.enumerate()}

    def test_it_reads_what_was_delivered_with_the_engine_of_its_settings(self):
        self.serves()
        self.comes_to({5000: f"{SCREEN} 002", 15000: f"{SCREEN} 004"})

    def test_the_directory_of_an_earlier_one_goes_before_it_deletes_or_answers(self):
        real, seen = deletion.Deletions.finish, []

        def finish(deletions, stop=None):
            seen.append(self.work.exists())
            return real(deletions, stop)

        for engine in ("scripted", "off"):
            with self.subTest(engine):
                files.write_atomic(self.work / "001.jpg", b"a picture")
                seen.clear()
                with mock.patch.object(deletion.Deletions, "finish", finish):
                    server, stop = self.serves(**settings(engine))
                self.assertFalse(seen[0])
                self.assertTrue(self.reads())
                stop.set()
                self.assertTrue(server.ended())

    def test_it_ends_the_reading_before_it_closes_the_records(self):
        self.script(_002="hangs")
        there, closed = [], threading.Event()
        end, close = text_pass.Pass.end, Store.close

        def late(reading):
            closed.wait(1)      # longer than the rest of the server takes to end
            end(reading)

        def noted(store):
            there.append((self.reads(), self.work.exists()))
            closed.set()
            close(store)

        server, stop = self.serves()
        self.noted("002.jpg")
        with mock.patch.object(text_pass.Pass, "end", late), \
                mock.patch.object(Store, "close", noted):
            stop.set()
            self.assertTrue(server.ended())
        self.assertEqual((server.error, there), (None, [(False, False)]))


if __name__ == "__main__":
    unittest.main()
