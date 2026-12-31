"""The process that reads the pictures of one recording (`jobos.server.text_pass`): which of them it
reads and in what order, what it leaves for the server, how long it rests, and how it ends."""

import errno
import os
import shutil
import signal
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.server import text_engines, text_pass, transcribe
from jobos.server.archive import GIGABYTE
from jobos.server.store import Store
from tests.text_pass_case import (KNOWN, SCREEN, WAIT, Clock, Engines, ffmpeg, line, pictures,
                                  settings)

FFMPEG = shutil.which("ffmpeg")
START = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period
PROBE = text_engines.PROBE

NO_ROOM = ("The server reads on when there is more room: 5.1 GB are free on its disk, and it keeps "
           "5 GB free. Reading a recording needs 0.2 GB beside them.")


class Case(Engines):
    """One go, made in this process by the engine `hooked` and by a clock that the test holds. The
    pictures of the recording are those of `self.screens`, and none of them is recorded."""

    screens = "aabbbcc"

    def setUp(self):
        super().setUp()
        self.clock = Clock()
        self.takes = {}         # the seconds that getting out, the probe or a moment takes
        self.fails = set()      # the moments at which the engine raises
        self.given = []         # what the engine was given, by its moment, `PROBE` first
        self.moments = None
        self.hooked.read = self.read
        patch = mock.patch.object(text_pass, "get_out", side_effect=self.get_out)
        self.got_out = patch.start()
        self.addCleanup(patch.stop)
        self.work = self.tmp / "screen-text"
        self.work.mkdir()
        self.before = {}        # at each picture, what is in the directory

    def get_out(self, path, directory, ffmpeg):
        self.clock.now += self.takes.get("out", 0)
        return pictures(directory, self.screens, self.moments)

    def read(self, path):
        at = path.name
        if at != PROBE:
            at = (self.moments or range(0, 5000 * 80, 5000))[int(path.stem) - 1]
        self.given.append(at)
        self.before[at] = sorted(one.name for one in self.work.iterdir())
        self.clock.now += self.takes.get(at, 0)
        if at in self.fails:
            raise ValueError(f"cannot read {SCREEN}")
        return KNOWN if at == PROBE else self.lines(at)

    def lines(self, at):
        return [line(f"the screen at {at}")]

    def go(self, go: int = 1, chosen=None, ended=None, form=text_pass.FORM, reserve=0,
           **options) -> int:
        """Make the go. The status with which the process would end."""
        task = {"form": form, "path": str(self.tmp / "v.mkv"), "start": START, "ended": ended,
                "sha256": "a" * 64, "go": go, "chosen": chosen, "reserve": reserve,
                "settings": settings(**options)}
        files.write_json(self.work / "task.json", task)
        return text_pass.main([str(self.work / "task.json")], self.clock, self.clock.sleep)

    def left(self, name: str):
        """What the child left in one of its files, None where it wrote none."""
        return files.read_json(self.work / name)

    def ended(self) -> dict:
        return self.left("outcome.json")

    def states(self) -> dict:
        """What became of each picture that the child tells of: its first line, or None."""
        return {at: what and what[0]["text"] for at, what in self.left("read.json")["read"]}


class OneGo(Case):
    def test_it_leaves_the_choice_what_it_read_and_how_it_ended(self):
        self.assertEqual(self.go(ended=START + 33), 0)
        self.assertEqual(self.left("read.json"), {
            "engine": "hooked 1.0", "size": [1920, 1080],
            "chosen": [[5000, 0, 10000, 1], [20000, 10000, 25000, 1], [30000, 25000, 33000, 1]],
            "read": [[at, self.lines(at)] for at in (30000, 20000, 5000)]})
        self.assertEqual(self.ended(), {"owes": 0, "broken": None, "failure": None})
        [[path, directory, ffmpeg], _] = self.got_out.call_args
        self.assertEqual((path, directory, ffmpeg), (self.tmp / "v.mkv", self.work, "ffmpeg"))

    def test_a_word_that_is_finished_behind_the_first_picture_of_its_screen_is_read(self):
        self.screens = "aabBBcc"
        self.lines = lambda at: [line("marigold" if at >= 15000 else "marigol")]
        self.go()
        self.assertEqual(self.states(), {5000: "marigol", 20000: "marigold", 30000: "marigold"})
        self.assertIn([20000, 10000, 25000, 1], self.left("read.json")["chosen"],
                      "for as long as the screen looked so")

    def test_a_word_that_stood_and_was_deleted_is_read_as_well(self):
        """By the small copies of the recording. The word came back once, and is read once. When it
        came for the third time it did not stay: a single picture has it."""
        def with_a_word(*arguments):
            got = pictures(*arguments)
            for number in (1, 2, 4, 5, 7):
                copy = bytearray(got.copies[number])
                copy[20:26] = bytes([20, 120, 30, 130, 40, 140])
                got.copies[number] = bytes(copy)
            return got

        self.screens = "aaaaaaaaaa"
        self.got_out.side_effect = lambda path, directory, ffmpeg: with_a_word(
            directory, self.screens, self.moments)
        self.go()
        self.assertEqual(self.left("read.json")["chosen"],
                         [[25000, 0, 30000, 1], [45000, 30000, 50000, 1]])

    def test_the_records_take_what_it_left(self):
        store = Store(self.tmp / "server.db", clock=lambda: START + 3600)
        self.addCleanup(store.close)
        store.add_job("acme")
        client = store.pair(store.invite("acme"), "studio", "linux")[0]
        store.record_segment(client.id, "acme", "v-20260314T101500.mkv", "v", START, 10, "a" * 64)
        begun = store.screen_text.due(1, 7)
        self.go()
        read = self.left("read.json")
        self.assertTrue(store.screen_text.write(begun, read.pop("engine"), **read))
        kept = store.screen_text.recording(client.id, begun["name"])
        self.assertEqual((kept["state"], kept["engine"], kept["size"]),
                         ("read", "hooked 1.0", [1920, 1080]))
        self.assertEqual([(picture["at"], picture["to"], picture["lines"])
                          for picture in kept["pictures"]],
                         [(START + 5, START + 10, self.lines(5000)),
                          (START + 20, START + 25, self.lines(20000)),
                          (START + 30, START + 35, self.lines(30000))])

    def test_the_last_stretch_ends_where_the_recording_is_known_to_have_ended(self):
        for ended, last in ((None, 35000), (START + 32, 32000), (START + 300, 35000)):
            with self.subTest(ended=ended):
                self.go(ended=ended)
                self.assertEqual(self.left("read.json")["chosen"][-1], [30000, 25000, last, 1])

    def test_the_program_that_gets_the_pictures_out_is_the_one_of_the_settings(self):
        task = {"form": text_pass.FORM, "path": "v.mkv", "start": START, "ended": None, "go": 1,
                "chosen": None, "reserve": 0, "settings": settings() | {"ffmpeg": "/a/ffmpeg"}}
        files.write_json(self.work / "task.json", task)
        text_pass.main([str(self.work / "task.json")], self.clock, self.clock.sleep)
        self.assertEqual(self.got_out.call_args.args[2], "/a/ffmpeg")

    def test_a_task_of_another_form_ends_it_with_a_status_of_its_own(self):
        for form in (text_pass.FORM + 1, None):
            self.assertEqual(self.go(form=form), text_pass.OTHER_FORM)
        self.got_out.assert_not_called()
        self.assertEqual([one.name for one in self.work.iterdir()], ["task.json"])
        self.assertGreater(text_pass.OTHER_FORM, 3, "an engine can end the process with these")


class InTwoGoes(Case):
    screens = "aabbbbccdddddeeffffffggghh"
    #           1   5 7    12 14    20 23 25   the last key frame of each screen

    FIRST = [125000, 100000, 60000, 25000, 115000]
    """The last one first, and then those that stood the longest: for 30, 25, 20 and 15 seconds."""

    def test_the_first_reads_the_last_picture_and_the_four_that_stood_the_longest(self):
        self.go()
        self.assertEqual(self.given, [PROBE, *self.FIRST])
        self.assertEqual({at: go for at, _, _, go in self.left("read.json")["chosen"]},
                         {5000: 2, 25000: 1, 35000: 2, 60000: 1, 70000: 2, 100000: 1, 115000: 1,
                          125000: 1})

    def test_of_two_that_stood_alike_the_earlier_one_is_read(self):
        self.screens = "aabbccddeeffgg"
        self.go()
        self.assertEqual(self.given, [PROBE, 65000, 5000, 15000, 25000, 35000])

    def test_five_are_the_whole_reading_and_the_sixth_waits_for_the_second(self):
        for screens, waiting in (("aabbccddee", 0), ("aabbccddeeff", 1)):
            self.screens = screens
            self.given.clear()
            self.go()
            self.assertEqual(len(self.given), 6)
            goes = [go for *_, go in self.left("read.json")["chosen"]]
            self.assertEqual((goes.count(1), goes.count(2)), (5, waiting))

    def test_the_second_reads_the_others_in_the_order_of_time_and_chooses_nothing_anew(self):
        kept = [[0, 0, 10000], [30000, 30000, 40000], [65000, 65000, 75000]]
        with mock.patch.object(text_pass, "choose", side_effect=AssertionError("chosen anew")):
            self.assertEqual(self.go(2, kept), 0)
        self.assertEqual(self.given, [PROBE, 0, 30000, 65000])
        read = self.left("read.json")
        self.assertEqual((read["size"], read["chosen"]), (None, []), "the records have both")
        self.assertEqual(self.states(), {at: f"the screen at {at}" for at in (0, 30000, 65000)})

    def test_a_first_go_that_goes_on_with_a_kept_choice_reads_that_and_no_other(self):
        kept = [[10000, 10000, 30000], [40000, 40000, 65000], [105000, 105000, 120000]]
        with mock.patch.object(text_pass, "choose", side_effect=AssertionError("chosen anew")):
            self.go(1, kept)
        self.assertEqual(self.given, [PROBE, 105000, 40000, 10000])

    def test_a_picture_that_ffmpeg_does_not_give_any_more_is_noted_as_failed(self):
        self.moments = [0, 5000, 10001, *range(15000, 130000, 5000)]
        self.go(2, [[0, 0, 10000], [10000, 10000, 30000], [30000, 30000, 40000]])
        self.assertEqual(self.states(), {10000: None, 0: "the screen at 0",
                                         30000: "the screen at 30000"})


class WhatIsInTheDirectory(Case):
    screens = InTwoGoes.screens

    def of_pictures(self, at) -> list[str]:
        """The pictures that lay in the directory when the one of the moment `at` was read."""
        return [name for name in self.before[at] if name.endswith(".jpg")]

    def test_a_picture_that_is_not_read_is_deleted_at_once_and_one_that_was_read_after_it(self):
        self.go()
        names = {at: f"{at // 5000 + 1:03}.jpg" for at in InTwoGoes.FIRST}
        self.assertEqual(self.of_pictures(PROBE), sorted([*names.values(), PROBE]))
        for number, at in enumerate(InTwoGoes.FIRST):
            self.assertEqual(self.of_pictures(at),
                             sorted(names[later] for later in InTwoGoes.FIRST[number:]))
        self.assertEqual(list(self.work.glob("*.jpg")), [])

    def test_the_picture_is_gone_before_the_child_rests(self):
        self.takes = {125000: 1}
        there = []
        sleep = self.clock.sleep
        self.clock.sleep = lambda seconds: (there.append((self.work / "026.jpg").exists()),
                                            sleep(seconds))
        self.go()
        self.assertEqual(there, [False] * 3)

    def test_a_picture_that_cannot_be_deleted_ends_nothing(self):
        """As one that is held open on Windows. It goes with the directory."""
        with mock.patch.object(files, "remove", side_effect=PermissionError):
            self.assertEqual(self.go(), 0)
        self.assertEqual(len(self.states()), 5)

    def test_what_was_read_is_written_after_each_picture(self):
        told = []

        def lines(at):
            told.append([at for at, _ in self.left("read.json")["read"]])
            return []

        self.lines = lines
        self.go()
        self.assertEqual(told, [InTwoGoes.FIRST[:number] for number in range(5)])

    def test_the_stage_is_written_before_it_begins(self):
        self.takes = {"out": 1, PROBE: 2, 125000: 3}
        seen = []
        self.got_out.side_effect = lambda *given: (seen.append(self.left("stage.json")),
                                                   self.get_out(*given))[1]
        read = self.hooked.read
        self.hooked.read = lambda path: (seen.append(self.left("stage.json")), read(path))[1]
        sleep = self.clock.sleep
        self.clock.sleep = lambda seconds: (seen.append(self.left("stage.json")), sleep(seconds))
        self.go()
        rests = [stage for stage in seen if "until" in stage]
        self.assertEqual({(stage["stage"], stage["until"]) for stage in rests},
                         {("rest", 5004), ("rest", 5012), ("rest", 5024)})
        self.assertEqual([stage for stage in seen if "until" not in stage], [
            {"stage": "pictures", "at": None, "since": 5000},
            {"stage": "engine", "at": None, "since": 5004},
            {"stage": "picture", "at": 125000, "since": 5012},
            *({"stage": "picture", "at": at, "since": 5024} for at in InTwoGoes.FIRST[1:])])


class TheEngine(Case):
    def test_one_that_raises_on_the_known_words_is_broken_and_the_recording_is_not_blamed(self):
        self.fails = {PROBE}
        self.takes = {"out": 2, PROBE: 1}
        self.assertEqual(self.go(), 0)
        self.assertEqual(self.ended(), {"owes": 3, "failure": None, "broken":
                                        "hooked failed on the picture that JobOS tries it with: "
                                        "ValueError."})
        self.assertIsNone(self.left("read.json"))
        self.assertEqual(self.given, [PROBE])

    def test_one_that_reads_none_of_the_known_words_is_broken_as_well(self):
        self.hooked.read = lambda path: []
        self.go()
        self.assertEqual(self.ended()["broken"], "hooked is installed, and reads none of the words "
                                                 "in the picture that JobOS tries it with.")
        self.assertIsNone(self.left("read.json"))

    def test_one_that_is_not_there_any_more_is_broken(self):
        self.go(engine="off")
        self.assertIn("is turned off", self.ended()["broken"])
        self.assertIsNone(self.left("read.json"))

    def test_one_that_raises_on_the_third_picture_reads_the_fourth(self):
        self.screens = "aabbccddee"
        self.fails = {15000}
        self.go()
        self.assertEqual(self.given, [PROBE, 45000, 5000, 15000, 25000, 35000])
        self.assertEqual(self.states(), {45000: "the screen at 45000", 5000: "the screen at 5000",
                                         15000: None, 25000: "the screen at 25000",
                                         35000: "the screen at 35000"})
        self.assertIsNone(self.ended()["broken"])
        for path in self.work.iterdir():
            self.assertNotIn(SCREEN, files.patiently(path.read_text, "utf-8"), path.name)

    def test_a_screen_without_words_is_read_and_has_none(self):
        self.lines = lambda at: []
        self.go()
        self.assertEqual(self.left("read.json")["read"], [[30000, []], [20000, []], [5000, []]])

    def test_it_has_to_show_that_it_works_before_the_first_picture(self):
        self.go()
        self.assertEqual(self.given[0], PROBE)
        self.assertNotIn(PROBE, [one.name for one in self.work.iterdir()])


class NoFaultOfTheRecording(Case):
    def test_pictures_that_cannot_be_got_out_are_told_as_the_fault_of_the_recording(self):
        self.got_out.side_effect = lambda *given: None
        self.assertEqual(self.go(), 0)
        self.assertEqual(self.ended(), {
            "owes": 0, "broken": None,
            "failure": "The pictures of this recording could not be got out."})
        self.assertEqual(self.given, [], "the engine is not asked")

    def test_with_too_little_room_on_the_disk_they_are_not(self):
        self.got_out.side_effect = lambda *given: None
        for free, broken in ((5_199_999_999, NO_ROOM.replace("5.1", "5.2")),
                             (5_100_000_000, NO_ROOM), (5_200_000_000, None)):
            with self.subTest(free=free):
                self.free_room.return_value = free
                self.go(reserve=5 * GIGABYTE)
                self.assertEqual(self.ended()["broken"], broken)
                self.assertEqual(self.ended()["failure"] is None, broken is not None)
        self.free_room.assert_called_with(self.work)

    def test_a_picture_that_fails_for_want_of_room_goes_on_waiting(self):
        """An engine may write files beside the picture, and fails where the disk is full."""
        self.fails = {20000}
        self.free_room.return_value = 5_100_000_000
        self.go(reserve=5 * GIGABYTE)
        self.assertEqual(self.states(), {30000: "the screen at 30000"})
        self.assertEqual(self.ended()["broken"], NO_ROOM)
        self.assertEqual(self.given, [PROBE, 30000, 20000])

    def test_an_ffmpeg_that_cannot_be_started_is_none_either(self):
        self.got_out.side_effect = FileNotFoundError(errno.ENOENT, "No such file or directory")
        self.go()
        self.assertEqual(self.ended()["broken"], "The pictures are got out of a recording with "
                         "ffmpeg, which cannot be started: No such file or directory.")

    def test_where_it_cannot_write_it_ends_with_a_status_of_its_own(self):
        real = files.write_json

        for name in ("stage.json", "read.json", "outcome.json"):
            def write(path, value, name=name):
                if path.name in (name, "outcome.json"):
                    raise OSError(errno.ENOSPC, "No space left on device", str(path))
                real(path, value)

            with self.subTest(name), mock.patch.object(files, "write_json", write):
                files.remove(self.work / "read.json")
                real(self.work / "task.json", {
                    "form": text_pass.FORM, "path": "v.mkv", "start": START, "ended": None,
                    "go": 1, "chosen": None, "reserve": 0, "settings": settings()})
                self.assertEqual(text_pass.main([str(self.work / "task.json")], self.clock,
                                                self.clock.sleep), text_pass.NOT_WRITTEN)
        self.assertGreater(text_pass.NOT_WRITTEN, text_pass.OTHER_FORM)


class Resting(Case):
    def test_three_seconds_follow_one_after_each_kind_of_stage(self):
        self.takes = {"out": 1, PROBE: 2, 30000: 4, 20000: 8, 5000: 16}
        self.go()
        self.assertEqual(self.clock.slept, [1.0] * (3 + 6 + 12 + 24))
        self.assertEqual(self.ended()["owes"], 48, "the thread takes the rest after the last")
        self.assertEqual(self.clock.now, 5000 + 4 * 1 + 4 * 2 + 4 * 4 + 4 * 8 + 16)

    def test_the_share_of_the_settings_decides(self):
        self.takes = {30000: 6.0, 5000: 1.5}
        for share, rest, owes in ((50, 6, 1.5), (5, 19 * 6, 19 * 1.5), (100, 0, 0)):
            with self.subTest(share=share):
                self.clock.slept.clear()
                self.go(share=share)
                self.assertAlmostEqual(sum(self.clock.slept), rest)
                self.assertAlmostEqual(self.ended()["owes"], owes)

    def test_where_no_rest_is_due_none_is_noted(self):
        noted, real = [], files.write_json

        def write(path, value):
            noted.append(value.get("stage"))
            real(path, value)

        self.takes = {"out": 1, PROBE: 2, 30000: 4}
        with mock.patch.object(files, "write_json", write):
            self.go(share=100)
        self.assertEqual([stage for stage in noted if stage],
                         ["pictures", "engine", "picture", "picture", "picture"])

    def test_without_a_share_it_is_the_one_of_the_engines(self):
        self.assertEqual(text_engines.SHARE, 25)
        with mock.patch.object(text_engines, "SHARE", 50):
            self.takes = {5000: 7}
            self.go()
        self.assertEqual(self.ended()["owes"], 7)

    def test_a_clock_that_jumps_by_eight_hours_costs_ten_minutes_and_no_picture(self):
        """A computer that slept in the middle of a picture, on a system whose clock goes on."""
        self.takes = {20000: 8 * 3600}
        self.go()
        self.assertEqual(sum(self.clock.slept), 600)
        self.assertEqual(self.states(), {at: f"the screen at {at}" for at in (30000, 20000, 5000)})

    def test_a_rest_is_over_when_its_time_has_come_though_it_was_slept_through(self):
        self.takes = {"out": 100}
        sleep = self.clock.sleep
        self.clock.sleep = lambda seconds: sleep(1000)
        self.go()
        self.assertEqual(len(self.clock.slept), 1)
        self.assertEqual(len(self.states()), 3)

    def test_a_stage_that_ended_in_a_failure_owes_its_rest_too(self):
        self.takes = {"out": 9}
        self.got_out.side_effect = lambda *given: (self.get_out(*given), None)[1]
        self.go()
        self.assertEqual(self.ended()["owes"], 27)


class Enough(Case):
    def enough(self):
        (self.work / "enough").write_bytes(b"")

    def test_it_ends_with_the_picture_that_it_reads(self):
        self.takes = {30000: 2, 20000: 5}
        self.lines = lambda at: (self.enough() if at == 20000 else None) or [line("read")]
        self.assertEqual(self.go(), 0)
        self.assertEqual(self.given, [PROBE, 30000, 20000])
        self.assertEqual(self.states(), {30000: "read", 20000: "read"}, "what it has read is kept")
        self.assertEqual(self.ended(), {"owes": 15, "broken": None, "failure": None})

    def test_it_ends_out_of_its_rest_and_owes_what_is_left_of_that(self):
        self.takes = {30000: 10}
        sleep = self.clock.sleep
        self.clock.sleep = lambda seconds: (sleep(seconds),
                                            self.enough() if len(self.clock.slept) == 4 else None)
        self.go()
        self.assertEqual(self.given, [PROBE, 30000])
        self.assertEqual(self.ended()["owes"], 26)

    def test_it_ends_where_no_rest_is_due_as_well(self):
        self.lines = lambda at: self.enough() or []
        self.go(share=100)
        self.assertEqual(self.given, [PROBE, 30000])


class AsAProcess(unittest.TestCase):
    """What the process does before its go, called in this one."""

    def as_child(self, lowering=None):
        with mock.patch.object(text_pass.os, "setpriority", create=True,
                               side_effect=lowering) as lowered, \
                mock.patch.object(text_pass.os, "PRIO_PROCESS", 0, create=True), \
                mock.patch.object(transcribe, "_end_with_server") as watched, \
                mock.patch.object(text_pass, "main", return_value=7):
            code = text_pass._as_child()
        return code, lowered, watched

    def test_it_takes_the_lowest_priority_and_watches_for_the_end_of_the_server(self):
        code, lowered, watched = self.as_child()
        self.assertEqual(code, 7)
        lowered.assert_called_once_with(0, 0, 19)
        watched.assert_called_once_with()

    def test_a_priority_that_the_system_does_not_give_is_no_reason_not_to_read(self):
        code, lowered, watched = self.as_child(lowering=PermissionError("not permitted"))
        self.assertEqual(code, 7)
        lowered.assert_called_once()
        watched.assert_called_once()


class Started(Engines):
    """How the process is started and ended, which only the system can show. Its engine is the
    stand-in `scripted`, and an ffmpeg of the test's own gives the pictures."""

    def setUp(self):
        super().setUp()
        self.work = self.tmp / "screen-text"
        self.work.mkdir()

    def start(self, **more):
        """Start the process as the server does. It is ended when the test is over."""
        child = text_pass.start_child(self.work, {
            "path": str(self.tmp / "v.mkv"), "start": START, "ended": None, "sha256": "a" * 64,
            "go": 1, "chosen": None, "reserve": 0,
            "settings": settings("scripted", share=100) | {"ffmpeg": ffmpeg(self.tmp)}, **more})
        self.addCleanup(text_pass.end_child, child)
        return child

    def test_it_reads_at_the_lowest_priority_with_what_the_engines_want_in_its_environment(self):
        with mock.patch.dict(os.environ, {"HTTPS_PROXY": "http://192.0.2.1:3128",
                                               "OMP_NUM_THREADS": "8", "JOBOS_TEST": "kept"}):
            child = self.start()
            self.assertEqual(child.wait(WAIT), 0)
        self.assertEqual([note["name"] for note in self.notes()], [PROBE, "004.jpg", "002.jpg"])
        for note in self.notes():
            self.assertEqual(note["variables"], text_engines.environment())
            self.assertIn(note["nice"], (19, None))
        read = files.read_json(self.work / "read.json")
        self.assertEqual([[at, [found["text"] for found in what]] for at, what in read["read"]],
                         [[15000, [f"{SCREEN} 004"]], [5000, [f"{SCREEN} 002"]]])
        self.assertEqual(files.read_json(self.work / "outcome.json"),
                         {"owes": 0, "broken": None, "failure": None})

    def test_linux_ends_it_before_the_programs_of_the_person(self):
        self.assertEqual(self.start().wait(WAIT), 0)
        for note in self.notes():
            self.assertGreaterEqual(int(note["ends_first"] or 800), 800)

    def test_the_rest_of_the_environment_is_the_servers_own(self):
        with mock.patch.dict(os.environ, {"JOBOS_TEST": "kept", "NO_PROXY": "example.com"}), \
                mock.patch.object(subprocess, "Popen") as started:
            text_pass.start_child(self.work, {})
        given = started.call_args.kwargs["env"]
        self.assertEqual(given["JOBOS_TEST"], "kept")
        self.assertEqual({name: given[name] for name in text_engines.environment()},
                         text_engines.environment())
        root = str(Path(text_pass.__file__).resolve().parent.parent.parent)
        self.assertEqual(given["PYTHONPATH"].split(os.pathsep)[0], root)

    def test_what_it_prints_goes_nowhere_and_the_task_has_its_form(self):
        with mock.patch.object(subprocess, "Popen") as started:
            text_pass.start_child(self.work, {"go": 2})
        given = started.call_args.kwargs
        self.assertEqual((given["stdin"], given["stdout"], given["stderr"]),
                         (subprocess.PIPE, subprocess.DEVNULL, subprocess.DEVNULL))
        self.assertEqual(files.read_json(self.work / "task.json"),
                         {"form": text_pass.FORM, "go": 2})

    def test_it_is_ended_with_all_that_it_started(self):
        self.script(_004="hangs")
        child = self.start()
        note = self.noted("004.jpg", child)
        text_pass.end_child(child)
        self.assertIsNotNone(child.returncode)
        self.assertTrue(child.stdin.closed)
        self.assertTrue(self.gone(note["pid"]))
        self.assertTrue(self.gone(note["child"]))

    def test_what_it_left_running_when_it_ended_by_itself_is_ended_too(self):
        if os.name != "posix":
            self.skipTest("nothing on Windows ends what a process that is gone had started")
        self.script(_004="hangs")
        child = self.start()
        note = self.noted("004.jpg", child)
        os.kill(child.pid, signal.SIGKILL)
        child.wait(WAIT)
        text_pass.end_child(child)
        self.assertTrue(self.gone(note["child"]))

    def test_it_is_ended_once(self):
        """Its number can be that of another process, once it is gone."""
        child = self.start()
        child.wait(WAIT)
        text_pass.end_child(child)
        with mock.patch.object(os, "killpg", create=True) as ended, \
                mock.patch.object(subprocess, "run") as ran:
            text_pass.end_child(child)
        ended.assert_not_called()
        ran.assert_not_called()

    def test_it_ends_itself_and_what_it_started_when_the_server_is_gone(self):
        self.script(_004="hangs")
        child = self.start()
        note = self.noted("004.jpg", child)
        child.stdin.close()         # as the system does where the server died
        self.assertIsNotNone(child.wait(WAIT))
        self.assertTrue(self.gone(note["child"]))

    def test_on_windows_it_has_a_group_of_its_own_no_window_and_the_lowest_priority(self):
        child = mock.Mock(pid=4242, returncode=None)
        child.poll.return_value, child.stdin.closed = None, False
        with mock.patch.object(text_pass, "WINDOWS", True), \
                mock.patch.object(subprocess, "Popen", return_value=child) as started, \
                mock.patch.object(subprocess, "run") as ran:
            text_pass.start_child(self.work, {})
            given = started.call_args.kwargs
            self.assertNotIn("start_new_session", given)
            for flag in (transcribe.NEW_GROUP, 0x08000000, 0x40):
                self.assertTrue(given["creationflags"] & flag, hex(flag))
            text_pass.end_child(child)
        self.assertEqual(ran.call_args.args[0], [
            text_pass.programs.of_windows("taskkill"), "/PID", "4242", "/T", "/F"])
        child.kill.assert_called_once_with()
        child.wait.assert_called_once_with()


@unittest.skipUnless(FFMPEG, "needs ffmpeg")
class WithFfmpeg(Case):
    """From a recording to what is in the picture, with the real ffmpeg."""

    def test_a_recording_is_read_from_its_file_to_its_words(self):
        path = self.tmp / "v.mkv"
        subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i",
                        "color=black:size=320x180:rate=1:duration=20", "-vf",
                        "drawbox=x=0:y=0:w=160:h=ih:color=white:t=fill:enable='gte(t,10)'",
                        "-c:v", "libx264", "-g", "5", "-pix_fmt", "yuv420p", str(path)],
                       check=True, timeout=60)
        self.got_out.side_effect = REAL
        self.hooked.read = lambda picture: KNOWN if picture.name == PROBE else [
            line(f"{picture.name} of {'x'.join(map(str, text_engines.size(picture)))}")]
        self.assertEqual(self.go(ended=START + 20), 0)
        read = self.left("read.json")
        self.assertEqual((read["size"], read["chosen"]),
                         ([320, 180], [[5000, 0, 10000, 1], [15000, 10000, 20000, 1]]))
        self.assertEqual(self.states(), {15000: "004.jpg of 320x180", 5000: "002.jpg of 320x180"})


REAL = text_pass.get_out


if __name__ == "__main__":
    unittest.main()
