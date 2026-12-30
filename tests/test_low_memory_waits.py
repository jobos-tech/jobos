"""The two passes of the server on a Linux computer with too little free memory: neither begins
before there is enough, and nothing is lost by it."""

from __future__ import annotations

import errno
import json
import time
import unittest
from unittest import mock

from jobos.hermes_plugin import tools
from jobos.server import engines, meetings, memory, said_search, text_engines, text_pass
from jobos.server import meetings_cli, transcribe
from tests.test_low_memory import LINUX, tells
from tests.test_server_transcribe import MakerCase, needs_tools
from tests.text_pass_case import Reading, Said

QUARTER = 900

NONE_LEFT = OSError(errno.ENOMEM, "Cannot allocate memory")
"""With this Linux refuses to start a program where the memory has run out."""


class Screens(Reading):
    """The words on the screens."""

    NEED = text_engines.NEEDS["rapidocr"]

    WAITS = ("The server goes on when there is more memory: {free} GB of it are free on this "
             f"computer, and reading a recording needs {NEED / 1e9:.1f} GB.")
    ENDED = ("The memory of this computer ran out, and the server tries again a quarter of an hour "
             "later at the earliest: 0.0 GB of it were free after that, and reading a recording "
             f"needs {NEED / 1e9:.1f} GB.")

    def setUp(self):
        super().setUp()
        self.info = self.tmp / "meminfo"
        self.free(self.NEED + 1024)
        self.said = Said(self)
        self.name = self.recorded()

    def free(self, amount: int) -> None:
        tells(self.info, amount)

    def test_no_process_is_started_before_what_it_needs_is_free(self):
        self.free(300_000_000)
        self.looks()
        self.assertEqual(self.started, [])
        self.assertEqual(self.texts.state()["sentence"], self.WAITS.format(free="0.2"))
        self.free(self.NEED + 1024)
        self.looks(9)
        self.assertEqual(self.started, [], "it is looked at every twenty seconds")
        self.looks()
        self.assertEqual(self.begun(), [(self.name, 1)])

    def test_it_is_said_once_in_the_log_and_is_over_with_the_first_words(self):
        for amount in (300_000_000, 500_000_000):
            self.free(amount)
            self.looks(11)
        self.assertEqual(self.texts.state()["sentence"], self.WAITS.format(free="0.4"))
        self.assertEqual(self.said.lines, ["WARNING the words on the screens are not read: "
                                           + self.WAITS.format(free="0.2")])
        self.free(self.NEED + 1024)
        self.looks(11)
        self.child.reads((0, "read"))
        self.looks()
        self.assertIsNone(self.texts.state()["sentence"])

    def test_nothing_is_said_where_no_recording_waits(self):
        self.reading.end()
        self.child_is_none()
        self.free(0)
        with mock.patch.object(self.reading, "_waits", return_value=None):
            self.looks(3)
        self.assertIsNone(self.texts.state())

    def child_is_none(self):
        self.assertIsNone(self.reading.child)

    def test_an_engine_that_needs_less_begins_with_less(self):
        self.assertLess(text_engines.NEEDS["tesseract"], self.NEED)
        for name, need in (("rapidocr", self.NEED), ("hooked", self.NEED),
                           ("tesseract", text_engines.NEEDS["tesseract"])):
            engine = text_engines.Engine()
            engine.name = name
            self.assertEqual(text_engines.need(engine), need)

    def ended(self, status: int, stage: str = "picture") -> None:
        """The process that runs ends with this status while it is in a stage."""
        self.child.stage(stage, 0)
        self.free(0)
        self.child.ends(status)
        self.looks()
        self.free(self.NEED + 1024)

    def test_an_end_for_want_of_memory_is_no_fault_of_the_recording_or_the_picture(self):
        for status in (memory.KILLED, memory.SHORT):
            for stage in ("pictures", "engine", "picture", "rest"):
                with self.subTest(status=status, stage=stage):
                    self.reading.end()
                    self.reading = self.server()
                    self.looks()
                    self.ended(status, stage)
                    self.assertIsNone(self.reading.child)
                    self.assertEqual(self.rows(), [])
                    self.assertEqual(self.texts.state()["sentence"], self.ENDED)

    def test_what_was_read_before_it_is_kept(self):
        self.looks()
        self.child.reads((10000, "read"))
        self.ended(memory.KILLED)
        self.assertEqual(self.read(self.name), {0: "waiting", 10000: "read"})

    def test_after_it_a_quarter_of_an_hour_goes_by_whatever_arrives_and_whoever_waits(self):
        self.looks()
        self.ended(memory.KILLED)
        count = len(self.started)
        until = self.ticks.now - text_pass.LOOK + QUARTER
        name = self.recorded(1)
        self.reading.wake()
        self.reading.wait_for(self, [(self.studio.id, name)])
        while self.ticks.now < until:
            self.looks()
        self.assertEqual(len(self.started), count)
        self.looks()
        self.assertEqual(self.begun()[count:], [(name, 1)])

    def test_nor_does_the_next_one_begin_then_where_the_memory_is_short_still(self):
        self.looks()
        self.ended(memory.KILLED)
        self.free(0)
        self.looks(QUARTER // 2 + 1)
        self.assertEqual(len(self.started), 1)
        self.assertEqual(self.texts.state()["sentence"], self.WAITS.format(free="0.0"))

    def test_a_process_that_the_server_ends_itself_is_judged_as_before(self):
        self.looks()
        child = self.child
        child.stage("pictures")
        self.looks(301)
        self.assertEqual((child.was_ended, child.returncode), (True, memory.KILLED))
        self.assertNotEqual(self.rows(), [], "the recording is to blame")
        self.assertIsNone(self.texts.state(), "nothing is said of the memory")

    def test_so_is_one_that_said_what_became_of_it(self):
        self.looks()
        self.child.is_done(failure=text_pass.UNREAD)
        self.child.ends(memory.KILLED)
        self.looks()
        self.assertEqual(len(self.started), 2)

    def test_so_is_every_other_status_and_every_other_system(self):
        self.looks()
        self.ended(-11, "engine")
        self.assertIn("ended with status -11", self.texts.state()["sentence"])
        self.info.unlink()
        self.looks(int(text_pass.AGAIN) // 2 + 1)
        self.child.stage("engine")
        self.child.ends(memory.KILLED)
        self.looks()
        self.assertIn("ended with status -9", self.texts.state()["sentence"])

    def test_what_a_process_holds_is_given_back_with_its_end(self):
        room = self.reading.room
        self.free(self.NEED + 1024)
        self.looks()
        self.assertIsNotNone(room.takes("calls", self.NEED))
        self.child.reads((0, "read"), (10000, "read"))
        self.child.is_done()
        self.looks()
        self.assertIsNone(room.takes("calls", self.NEED))

    def test_and_where_none_could_be_started(self):
        with mock.patch.object(text_pass, "start_child", side_effect=OSError("no")):
            self.looks()
        self.assertIsNone(self.reading.child)
        self.assertIsNone(self.reading.room.takes("calls", self.NEED))

    def test_and_where_an_error_comes_before_it_is_started(self):
        with mock.patch.object(self.reading, "_start", side_effect=RuntimeError("no")), \
                self.assertRaises(RuntimeError):
            self.reading._go_on()
        self.assertIsNone(self.reading.room.takes("calls", self.NEED))

    def test_one_that_cannot_be_started_for_want_of_memory_waits_as_long_as_after_an_end(self):
        def start(*_):
            self.free(0)
            raise NONE_LEFT

        with mock.patch.object(text_pass, "start_child", start):
            self.looks()
        self.assertEqual((self.rows(), self.texts.state()["sentence"]), ([], self.ENDED))
        self.free(self.NEED + 1024)
        self.looks(QUARTER // 2 - 1)
        self.assertEqual(self.started, [])
        self.looks(2)
        self.assertEqual(self.begun(), [(self.name, 1)])


@needs_tools
class Calls(MakerCase):
    """What is said in calls."""

    WAITS = ("The server goes on when there is more memory: 0.2 GB of it are free on this "
             "computer, and writing a recording down needs "
             f"{engines.NEED / 1e9:.1f} GB.")

    def setUp(self):
        super().setUp()
        self.info = self.tmp / "meminfo"
        self.said = Said(self)
        self.free(engines.NEED + 1024)

    def free(self, amount: int) -> None:
        tells(self.info, amount)

    def now(self) -> None:
        """The time until the next look at the memory is over."""
        self.assertLess(time.monotonic(), self.maker._next)
        self.maker._next = time.monotonic()

    def given(self, identifier: str) -> dict:
        return meetings.given(self.store, self.store.meeting("acme", identifier))

    def test_a_recording_waits_until_what_its_child_needs_is_free(self):
        identifier = self.meeting()
        self.free(300_000_000)
        self.maker.tend()
        self.assertIsNone(self.maker.child)
        self.assertAlmostEqual(self.maker._next - time.monotonic(), 20, delta=5)
        given = self.given(identifier)
        self.assertEqual((given["transcript"], given["reason"]), ("waiting", self.WAITS))
        self.free(engines.NEED + 1024)
        self.maker.tend()
        self.assertIsNone(self.maker.child, "it is looked at every twenty seconds")
        self.now()
        self.maker.tend()
        self.assertIsNotNone(self.maker.child)
        self.assertIsNone(self.store.heard.held())
        self.until(lambda: self.state_of(identifier) == "ready")
        self.assertIsNone(self.given(identifier)["reason"])

    def test_the_log_says_it_once(self):
        self.meeting()
        for amount in (300_000_000, 500_000_000):
            self.free(amount)
            self.maker.tend()
            self.now()
        self.assertEqual(self.said.of("not written down"),
                         [f"WARNING what is said in calls is not written down now: {self.WAITS}"])
        self.assertIn("0.4 GB", self.store.heard.held())

    def test_it_is_not_said_where_no_recording_waits(self):
        self.free(0)
        self.maker.tend()
        self.assertIsNone(self.store.heard.held())
        self.assertEqual(self.said.lines, [])
        identifier = self.meeting()
        self.maker.tend()
        self.assertIsNotNone(self.store.heard.held())
        self.store.set_meetings("acme", self.laptop.id, 0, [])
        self.now()
        self.maker.tend()
        self.assertIsNone(self.store.heard.held(), f"{identifier} is gone")

    @unittest.skipUnless(LINUX, "Linux alone ends a process for want of memory")
    def test_an_end_for_want_of_memory_is_no_failure(self):
        """The recognizer is a program here, which is what takes the memory."""
        identifier = self.meeting(periods=1)
        for tries in range(3):
            self.mode("waits")
            self.maker.tend()
            called = self.called()
            self.free(0)
            transcribe.os.kill(called["pid"], 9)
            self.maker.child.wait(60)
            self.maker.tend()
            self.assertIsNone(self.maker.child)
            self.assertIsNone(self.row(), "nothing is noted against the recording")
            given = self.given(identifier)
            self.assertEqual(given["transcript"], "waiting")
            self.assertTrue(given["reason"].startswith("The memory of this computer ran out, "))
            self.assertAlmostEqual(self.maker._next - time.monotonic(), QUARTER, delta=5)
            self.free(engines.NEED + 1024)
            self.maker.tend()
            self.assertIsNone(self.maker.child, "a quarter of an hour goes by first")
            self.now()
        self.assertEqual(len(self.said.of("because the memory ran out; it waits again")), 3)
        self.mode("pieces")
        self.until(lambda: self.state_of(identifier) == "ready")

    @unittest.skipUnless(LINUX, "Linux alone ends a process for want of memory")
    def test_nor_is_that_of_the_child_itself(self):
        self.meeting(periods=1)
        self.mode("hangs")
        self.maker.tend()
        self.called()
        self.maker.child.kill()
        self.maker.child.wait(60)
        self.maker.tend()
        self.assertIsNone(self.row())
        self.assertIsNotNone(self.store.heard.held())

    def test_nor_is_a_child_that_cannot_be_started_for_it(self):
        identifier = self.meeting(periods=1)
        with mock.patch.object(transcribe.subprocess, "Popen", side_effect=NONE_LEFT):
            self.maker.tend()
        self.assertIsNone(self.maker.child)
        self.assertIsNone(self.row(), "nothing is noted against the recording")
        given = self.given(identifier)
        self.assertEqual(given["transcript"], "waiting")
        self.assertTrue(given["reason"].startswith("The memory of this computer ran out, "))
        self.assertAlmostEqual(self.maker._next - time.monotonic(), QUARTER, delta=5)
        self.assertEqual(len(self.said.of("not begun, because the memory ran out")), 1)
        self.assertIsNone(self.maker.room.takes("screens", engines.NEED), "it holds nothing")

    def test_on_another_system_it_is_the_failure_that_it_was(self):
        """On a Mac signal 9 leaves the same status, and nothing there says that it was for want of
        memory."""
        self.info.unlink()
        self.meeting(periods=1)
        self.mode("hangs")
        self.maker.tend()
        self.called()
        self.maker.child.kill()
        self.maker.child.wait(60)
        self.maker.tend()
        self.assertEqual(self.row()["tries"], 1)
        self.assertIsNone(self.store.heard.held())

    def test_what_a_child_holds_is_given_back_with_its_end(self):
        identifier = self.meeting(periods=1)
        self.maker.tend()
        self.assertIsNotNone(self.maker.room.takes("screens", engines.NEED))
        self.until(lambda: self.state_of(identifier) == "ready")
        self.assertIsNone(self.maker.room.takes("screens", engines.NEED))

    def test_an_error_before_the_child_runs_gives_it_back_too(self):
        self.meeting(periods=1)
        for thing, name in ((self.store.heard, "begin"), (self.maker, "_start")):
            with self.subTest(name), \
                    mock.patch.object(thing, name, side_effect=RuntimeError("no")), \
                    self.assertRaises(RuntimeError):
                self.maker.tend()
            self.assertIsNone(self.maker.room.takes("screens", engines.NEED))
            self.maker.room.gives_back("screens")

    def test_nothing_is_said_of_the_memory_once_the_server_has_ended_in_order(self):
        self.meeting()
        self.free(0)
        self.maker.tend()
        self.assertIsNotNone(self.store.heard.held())
        self.maker.end()
        self.assertIsNone(self.store.heard.held())

    def test_nor_while_it_is_a_call_that_the_recordings_wait_for(self):
        self.maker.during_calls = False
        self.meeting()
        self.free(300_000_000)
        self.maker.tend()
        self.assertEqual(self.store.heard.held(), self.WAITS)
        self.now()
        self.maker.called = lambda: True
        self.maker.tend()
        self.assertIsNone(self.store.heard.held())
        self.maker.called = lambda: False
        self.maker.tend()
        self.assertEqual(self.store.heard.held(), self.WAITS, "the call is over")

    def test_a_server_that_starts_looks_anew(self):
        self.meeting()
        self.free(0)
        self.maker.tend()
        self.assertIsNotNone(self.store.heard.held())
        transcribe.Maker(self.store, self.archive, self.state, self.settings).begin()
        self.assertIsNone(self.store.heard.held())

    def test_the_commands_the_search_and_the_words_say_it(self):
        identifier = self.meeting()
        self.free(300_000_000)
        self.maker.tend()
        given = self.given(identifier)
        self.assertEqual(meetings_cli._standing("acme", {**given, "said_until": None}, None),
                         f"waiting for its transcript: {self.WAITS}")
        found = said_search.search(self.store, self.archive.root, "acme", self.settings, "morning")
        self.assertEqual(found["missing"]["sentence"], self.WAITS)
        self.assertEqual(engines.standing(self.settings, held=self.store.heard.held()),
                         f"What is said in calls is not written down now: {self.WAITS}")
        lacks = meetings.given(self.store, self.store.meeting("acme", identifier), "None is here.")
        self.assertEqual((lacks["transcript"], lacks["reason"]), ("unavailable", "None is here."))

    def test_the_agent_is_told_it(self):
        identifier = self.meeting()
        self.free(300_000_000)
        self.maker.tend()
        server = mock.Mock(job="acme")
        server.about_job.return_value = json.dumps({"meeting": self.given(identifier), "turns": []})
        with self.assertRaises(tools.No) as told:
            tools.transcribed(server, identifier)
        self.assertEqual(str(told.exception),
                         f"The transcript of this meeting is not made yet. {self.WAITS}")
