"""What the server's passes do on a Linux computer whose memory runs short."""

from __future__ import annotations

import errno
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import words
from jobos.server import engines, memory, text_engines, text_pass, transcribe

LINUX = sys.platform.startswith("linux")

GB = 1_000_000_000 // 1024 * 1024
"""A gigabyte in whole kilobytes, in which Linux counts."""


def tells(info: Path, free: int, total: int = 4_110_606_336, swap: int = 0,
          swap_free: int = 0) -> None:
    """Have the system say in the file `info` that so many bytes are free."""
    info.write_text(f"MemTotal: {total // 1024} kB\nMemAvailable:   {free // 1024} kB\n"
                    f"SwapTotal:  {swap // 1024} kB\nSwapFree:  {swap_free // 1024} kB\n"
                    "HugePages_Total:       0\n")


class EndsFirst(unittest.TestCase):
    """The number by which Linux chooses what it ends, in a file of the test's own."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.own = Path(tmp.name) / "oom_score_adj"
        patch = mock.patch.object(memory, "OWN", self.own)
        patch.start()
        self.addCleanup(patch.stop)

    def of(self, before: str) -> str:
        self.own.write_text(before)
        memory.end_first()
        return self.own.read_text()

    def test_a_process_with_a_lower_number_gets_that_of_the_first(self):
        for before in ("200\n", "0\n", "-500\n", "799\n"):
            with self.subTest(before=before):
                self.assertEqual(self.of(before), "800")

    def test_a_higher_number_stays(self):
        for before in ("801\n", "1000\n"):
            with self.subTest(before=before):
                self.assertEqual(self.of(before), before)

    def test_a_process_goes_on_where_the_system_does_not_take_it(self):
        self.assertFalse(self.own.exists())
        memory.end_first()
        self.assertFalse(self.own.exists(), "no other system has such a file, and gets none")
        self.assertEqual(self.of("not a number"), "not a number")
        self.own.write_text("200\n")
        with mock.patch.object(Path, "write_text", side_effect=PermissionError("not permitted")):
            memory.end_first()

    @unittest.skipUnless(LINUX, "only Linux ends a process by such a number")
    def test_linux_takes_it_and_gives_it_to_what_the_process_starts(self):
        mine = int(Path("/proc/self/oom_score_adj").read_text())
        look = "import pathlib; print(pathlib.Path('/proc/self/oom_score_adj').read_text())"
        done = subprocess.run(
            [sys.executable, "-B", "-c", "import subprocess, sys\n"
             "from jobos.server import memory\nmemory.end_first()\n"
             f"subprocess.run([sys.executable, '-c', {look!r}])"],
            cwd=Path(memory.__file__).parents[2], capture_output=True, text=True, timeout=60)
        self.assertEqual((done.stderr, int(done.stdout)), ("", max(mine, memory.ENDED_FIRST)))


class WhoEndsFirst(unittest.TestCase):
    """Every process that loads a recognizer asks for it, before it loads anything."""

    def setUp(self):
        self.done: list[str] = []
        patch = mock.patch.object(memory, "end_first", lambda: self.done.append("ends first"))
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_two_processes_of_the_server(self):
        for module in (text_pass, transcribe):
            with self.subTest(module=module.__name__), \
                    mock.patch.object(module.os, "setpriority", create=True), \
                    mock.patch.object(module.os, "PRIO_PROCESS", 0, create=True), \
                    mock.patch.object(transcribe, "_end_with_server"), \
                    mock.patch.object(module, "main", lambda: self.done.append("works") or 7):
                self.done.clear()
                self.assertEqual(module._as_child(), 7)
                self.assertEqual(self.done, ["ends first", "works"])

    def test_the_process_in_which_a_recognizer_is_tried(self):
        self.assertEqual(self.tried(lambda *_: self.done.append("tries") or None),
                         (0, {"failed": None}))
        self.assertEqual(self.done, ["ends first", "tries"])

    def test_one_that_was_given_no_memory_says_so_with_its_status(self):
        self.assertEqual(self.tried(mock.Mock(side_effect=memory.Short)), (memory.SHORT, None))

    def tried(self, tries) -> tuple[int, dict | None]:
        """The status of that process and what it answers, with a stand-in for the trial."""
        answers = io.StringIO()
        with mock.patch.object(os, "fdopen", return_value=answers), \
                mock.patch.object(os, "dup"), mock.patch.object(os, "dup2"), \
                mock.patch.object(sys, "stdin", io.StringIO("{}")), \
                mock.patch.object(words, "_try_calls", tries):
            status = words._child("calls")
        return status, json.loads(answers.getvalue() or "null")


class Told(unittest.TestCase):
    """What the system tells of its memory, in a file of the test's own."""

    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.info = Path(tmp.name) / "meminfo"
        patch = mock.patch.object(memory, "INFO", self.info)
        patch.start()
        self.addCleanup(patch.stop)

    def free(self, amount: int) -> None:
        tells(self.info, amount)


class Figures(Told):
    def test_they_are_bytes_under_the_names_of_linux(self):
        self.free(1_024_000)
        self.assertEqual(memory.figures(), {
            "MemTotal": 4_110_606_336, "MemAvailable": 1_024_000, "SwapTotal": 0, "SwapFree": 0})

    def test_a_system_that_does_not_tell_has_none(self):
        self.assertEqual(memory.figures(), {})
        self.assertIsNone(memory.free())
        self.info.write_text("MemAvailable:   many kB\n")
        self.assertEqual(memory.figures(), {})
        self.info.write_text("MemTotal:   4014264 kB\nSwapFree:   4014264 kB\n")
        self.assertIsNone(memory.free(), "a Linux before 3.14 does not say what can be had")

    def test_what_is_free_of_the_swap_is_free_as_well(self):
        tells(self.info, GB, swap=4 * GB, swap_free=3 * GB)
        self.assertEqual(memory.free(), 4 * GB)
        self.info.write_text(f"MemAvailable: {GB // 1024} kB\n")
        self.assertEqual(memory.free(), GB, "a system that says nothing of a swap")

    def test_a_computer_has_little_with_less_than_six_gigabytes_and_no_swap(self):
        self.assertIsNone(memory.little(), "a system that does not tell")
        for total, swap, little in ((4_110_606_336, 0, True), (6_000_000_000 - 1024, 0, True),
                                    (6_000_000_000 + 1024, 0, False), (4 * GB, 1024, False)):
            tells(self.info, GB, total=total, swap=swap)
            with self.subTest(total=total, swap=swap):
                self.assertEqual(memory.little(), total // 1024 * 1024 if little else None)

    @unittest.skipUnless(LINUX, "only Linux has the file")
    def test_linux_tells_them(self):
        with mock.patch.object(memory, "INFO", Path("/proc/meminfo")):
            told = memory.figures()
        self.assertLess(0, told["MemAvailable"])
        self.assertLessEqual(told["MemAvailable"], told["MemTotal"])
        self.assertIn("SwapTotal", told)

    def test_an_end_for_want_of_memory_is_known_by_its_status_and_on_linux_alone(self):
        for status in (memory.KILLED, memory.SHORT):
            self.info.unlink(missing_ok=True)
            self.assertFalse(memory.was_ended(status), "it can be anything there")
            self.free(GB)
            self.assertTrue(memory.was_ended(status))
        for status in (None, 0, 1, 9, -11, -15):
            self.assertFalse(memory.was_ended(status), status)

    @unittest.skipIf(LINUX, "Linux tells them")
    def test_no_other_system_does_and_no_end_counts_for_one_there(self):
        """Signal 9 ends a process on a Mac with the same status."""
        with mock.patch.object(memory, "INFO", Path("/proc/meminfo")):
            self.assertEqual((memory.figures(), memory.free(), memory.little()), ({}, None, None))
            self.assertFalse(memory.was_ended(memory.KILLED))


class Shortage(Told):
    """The errors with which a program says that it was given no memory."""

    WANTS = (MemoryError(), OSError(errno.ENOMEM, "Cannot allocate memory"))

    def raised(self, error: Exception) -> Exception:
        """What comes out of a `shortage` in which this error is raised."""
        with self.assertRaises(Exception) as out, memory.shortage():
            raise error
        return out.exception

    def test_they_are_one_error_on_linux_and_stay_what_they_are_elsewhere(self):
        for error in self.WANTS:
            with self.subTest(error=error):
                self.info.unlink(missing_ok=True)
                self.assertIs(self.raised(error), error)
                self.free(GB)
                self.assertIsInstance(self.raised(error), memory.Short)

    def test_also_where_another_error_stands_for_one_of_them(self):
        """As where an engine says that its model could not be loaded."""
        self.free(GB)
        for error in self.WANTS:
            with self.subTest(error=error):
                try:
                    try:
                        raise error
                    except Exception:
                        raise engines.EngineError("It could not be loaded.") from None
                except engines.EngineError as told:
                    self.assertIsInstance(self.raised(told), memory.Short)

    def test_no_other_error_is_one(self):
        self.free(GB)
        for error in (ValueError("no"), OSError(errno.ENOSPC, "No space left on device"),
                      engines.EngineError("It could not be loaded.")):
            with self.subTest(error=error):
                self.assertIs(self.raised(error), error)

    def test_a_program_that_cannot_be_started_for_it(self):
        refused = self.WANTS[1]
        with mock.patch.object(engines.subprocess, "Popen", side_effect=refused):
            self.free(GB)
            with self.assertRaises(memory.Short):
                engines.run(["ffmpeg"])
            self.info.unlink()
            with self.assertRaises(OSError) as raised:
                engines.run(["ffmpeg"])
        self.assertIs(raised.exception, refused)

    def test_an_engine_that_was_given_none_is_not_to_blame_and_neither_is_the_picture(self):
        engine = text_engines.Engine()
        engine.name = "tesseract"
        with mock.patch.object(engine, "_answer", side_effect=MemoryError):
            self.free(GB)
            with self.assertRaises(memory.Short):
                engine.read("a picture")
            self.info.unlink()
            with self.assertRaisesRegex(text_engines.EngineError, "a picture: MemoryError.$"):
                engine.read("a picture")

    def test_the_two_processes_say_it_with_their_status(self):
        work = self.info.parent
        task, outcome = work / "task.json", work / "outcome.json"
        task.write_text(json.dumps({"form": text_pass.FORM, "settings": {}, "work": str(work)}))
        for thing, name, main in ((text_pass.Go, "make", text_pass.main),
                                  (transcribe, "make", transcribe.main)):
            with self.subTest(main=main.__module__), \
                    mock.patch.object(thing, name, side_effect=MemoryError):
                self.free(GB)
                self.assertEqual(main([str(task)]), memory.SHORT)
                self.assertFalse(outcome.exists())

    def test_elsewhere_the_recording_fails_with_the_error(self):
        work = self.info.parent
        task, outcome = work / "task.json", work / "outcome.json"
        task.write_text(json.dumps({"settings": {}, "work": str(work)}))
        with mock.patch.object(transcribe, "make", side_effect=MemoryError), \
                mock.patch.object(transcribe.traceback, "print_exc"):
            self.assertEqual(transcribe.main([str(task)]), 1)
        self.assertEqual(json.loads(outcome.read_text()),
                         {"error": "The transcription failed: MemoryError: ."})


class Share(Told):
    """The memory that the two passes share."""

    def setUp(self):
        super().setUp()
        self.room = memory.Room()

    def test_a_pass_begins_where_what_it_needs_is_free(self):
        self.free(GB)
        self.assertIsNone(self.room.takes("calls", GB))
        self.room.gives_back("calls")
        self.assertEqual(self.room.takes("calls", GB + 1024), GB)

    def test_with_swap_it_begins_beside_programs_that_fill_the_memory(self):
        tells(self.info, 1024, swap=GB, swap_free=GB - 1024)
        self.assertIsNone(self.room.takes("calls", GB))
        self.room.gives_back("calls")
        tells(self.info, 1024, swap=GB, swap_free=0)
        self.assertEqual(self.room.takes("calls", GB), 1024)

    def test_what_is_held_for_one_is_not_free_for_the_other(self):
        """Both begin in the same moment as a rule, when neither has taken anything."""
        self.free(2 * GB)
        self.assertIsNone(self.room.takes("calls", GB))
        self.assertEqual(self.room.takes("screens", 2 * GB), GB)
        self.assertIsNone(self.room.takes("screens", GB))
        self.assertEqual(self.room.takes("third", 1024), 0)
        self.room.gives_back("calls")
        self.assertIsNone(self.room.takes("third", GB))

    def test_nothing_is_held_for_one_that_has_to_wait(self):
        self.free(GB)
        self.assertEqual(self.room.takes("calls", 2 * GB), GB)
        self.assertIsNone(self.room.takes("screens", GB))

    def test_less_than_nothing_is_never_free(self):
        self.free(2 * GB)
        self.assertIsNone(self.room.takes("calls", 2 * GB))
        self.free(GB)
        self.assertEqual(self.room.takes("screens", 1024), 0)

    def test_what_a_process_has_taken_already_is_not_counted_twice(self):
        self.free(2 * GB)
        self.assertIsNone(self.room.takes("calls", GB))
        self.room.began("calls", 4711)
        with mock.patch.object(memory, "_has", {4711: 600 * 1024 * 1000}.get):
            self.assertEqual(self.room.takes("screens", 2 * GB), GB + 600 * 1024 * 1000)
        self.free(GB)
        with mock.patch.object(memory, "_has", {4711: 3 * GB}.get):
            self.assertEqual(self.room.takes("screens", 2 * GB), GB, "it took more than it needs")

    def test_a_pass_that_asks_again_is_not_in_its_own_way(self):
        self.free(GB)
        for _ in range(2):
            self.assertIsNone(self.room.takes("calls", GB))

    def test_a_system_that_does_not_tell_holds_nothing_back(self):
        for who in ("calls", "screens"):
            self.assertIsNone(self.room.takes(who, 10 ** 15))

    @unittest.skipUnless(LINUX, "only Linux tells it in this way")
    def test_linux_tells_what_a_process_has(self):
        self.assertLess(5_000_000, memory._has(os.getpid()))
        self.assertEqual((memory._has(None), memory._has(2 ** 30)), (0, 0))


class Sentences(Told):
    def test_they_say_what_it_waits_for_and_how_much_is_free(self):
        self.assertEqual(
            memory.waits("reading a recording", 800_000_000, 799_999_999),
            "The server goes on when there is more memory: 0.7 GB of it are free on this "
            "computer, and reading a recording needs 0.8 GB.")
        self.free(150_000_000 // 1024 * 1024)
        self.assertEqual(
            memory.waits("writing a recording down", 1_300_000_000),
            "The memory of this computer ran out, and the server tries again a quarter of an hour "
            "later at the earliest: 0.1 GB of it were free after that, and writing a recording "
            "down needs 1.3 GB.")

    def test_on_a_computer_with_swap_they_say_that_it_is_counted(self):
        tells(self.info, 200_000_000, swap=GB, swap_free=200_000_000)
        self.assertEqual(
            memory.waits("reading a recording", 800_000_000, memory.free()),
            "The server goes on when there is more memory: 0.3 GB of it are free on this "
            "computer, its swap included, and reading a recording needs 0.8 GB.")
        self.assertIn(": 0.3 GB of it were free after that, its swap included, and reading",
                      memory.waits("reading a recording", 800_000_000))


@unittest.skipUnless(os.name == "posix", "no program ends by a signal on Windows")
class ProgramsOfAPass(Told):
    """The end of a program that a pass has started, which takes the memory in its place."""

    KILLED = [sys.executable, "-c", "import os; os.kill(os.getpid(), 9)"]

    def test_it_is_told_apart_from_a_failure_of_the_program(self):
        self.free(GB)
        with self.assertRaises(memory.Short):
            engines.run(self.KILLED)
        self.assertEqual(engines.run([sys.executable, "-c", "raise SystemExit(3)"]).returncode, 3)
        self.info.unlink()
        self.assertEqual(engines.run(self.KILLED).returncode, -9, "on another system")

    def test_no_engine_and_no_picture_is_blamed_for_it(self):
        engine = text_engines.Engine()
        engine.name = "tesseract"
        with mock.patch.object(engine, "_answer", side_effect=memory.Short):
            with self.assertRaises(memory.Short):
                engine.read("a picture")

    def test_the_processes_say_it_with_their_status_and_write_no_outcome(self):
        work = self.info.parent
        task = work / "task.json"
        task.write_text(json.dumps({"form": text_pass.FORM, "settings": {}, "work": str(work)}))
        with mock.patch.object(text_pass.Go, "make", side_effect=memory.Short):
            self.assertEqual(text_pass.main([str(task)]), memory.SHORT)
        with mock.patch.object(transcribe, "make", side_effect=memory.Short):
            self.assertEqual(transcribe.main([str(task)]), memory.SHORT)
        self.assertFalse((work / "outcome.json").exists())


if __name__ == "__main__":
    unittest.main()
