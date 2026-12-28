"""The commands that print what is kept of a job by the clock of the job: its meetings and what was
said in them, its tasks and the readers of its chats, its notes and what was changed of it. And
the text file beside a transcript, which a child process of the server writes."""

import json
import unittest
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.server import transcribe
from jobos.server.clock import by_zone
from tests.clock_case import NOBODYS_ZONE
from tests.job_times_case import (BACK, CASE, FORWARD, SAID, START, UNKNOWN, TimesCase, session,
                                  shown, this_computer, told)
from tests.test_clock import clock, own_clock, zone_file, zones
from tests.test_server_transcribe import MakerCase, needs_tools

COMMANDS = ("meetings", "transcript", "task", "reader", "note list", "note search", "changes")


def headed(printed: str, case, start: int = START, said: str = SAID) -> str:
    """What `note show` prints in place of a text of the session. The text of the note is the last,
    and whose clock it is stands above it, under the line that has the time."""
    head, between, text = printed.partition("\n\n")
    return f"{told(head, case, start)}\n{said}\n{text}"


class WhatIsKeptOfAJob(TimesCase):
    def test_every_command_prints_the_times_of_the_job_and_says_so_last(self):
        self.goes_by_the_clock_of_the_job(*COMMANDS)

    def test_a_note_says_whose_clock_it_is_above_its_text(self):
        self.goes_by_the_clock_of_the_job("note show", says=headed)

    def test_where_the_zone_is_not_known_they_go_on_by_this_computers_clock_and_say_so(self):
        self.goes_on_by_this_computers_clock(*COMMANDS)

    def test_what_is_printed_for_a_program_stays_seconds_since_1970(self):
        self.prints_the_same_for_a_program(
            "meetings acme", "transcript acme 20260714T1030-ab12", "task acme 1", "reader acme",
            "note list acme", "note search acme count", "note show acme n_ab0000000002",
            "changes acme")

    def test_a_command_that_prints_no_time_says_nothing_of_a_clock(self):
        with self.zone(FORWARD):
            for line in ("meetings acme", "tasks acme", "reader acme", "note list acme",
                         "note search acme count", "changes acme"):
                with self.subTest(line=line):
                    printed = self.run_line(line)
                    self.assertEqual((printed.count("\n"), "clock" in printed), (1, False), printed)
            self.lay()
            [(line, printed)] = session("tasks")
            self.assertEqual(self.run_line(line), printed)

    def test_a_transcript_without_a_turn_says_nothing_of_a_clock(self):
        self.lay()
        file, _ = transcribe.kept(self.data, "acme", self.meeting["id"])
        document = json.loads(file.read_text(encoding="utf-8"))
        file.write_text(json.dumps({**document, "turns": []}), encoding="utf-8")
        with self.zone(FORWARD):
            self.assertEqual(self.run_line(f"transcript acme {self.meeting['id']}"),
                             "Nothing was said that the recognizer made out.\n")

    def test_the_changes_of_several_jobs_stay_on_this_computers_clock(self):
        self.lay()
        [(_, printed)] = session("changes")
        time, way = printed[:19], printed[19:]
        with self.zone(FORWARD), this_computer():
            self.assertEqual(self.run_line("changes"), f"{time}  acme{way}")


class TheTextBesideATranscript(TimesCase):
    """`<meeting>.txt`, which is for a person to read."""

    def document(self, start: int) -> dict:
        return {"meeting": {"id": "20260714T1015-ab12", "job": "acme", "client": "c_ab1200000001",
                            "start": start, "end": start + 1500},
                "turns": [{"start": start + second, "end": start + second + 2, "side": side,
                           "text": text} for second, side, text in (
                               (61.5, "them", "Good morning."), (1200, "me", "Hi."))]}

    def text(self, case, start: int, said: str) -> str:
        """The text that is expected of that transcript."""
        until = "%H:%M"
        return (f"Meeting 20260714T1015-ab12 of acme, {shown(case, start, '%Y-%m-%d %H:%M')} to "
                f"{shown(case, start + 1500, until)}\n{said}\n"
                f"{shown(case, start + 61, '%H:%M:%S')}  them  Good morning.\n"
                f"{shown(case, start + 1200, '%H:%M:%S')}  me    Hi.\n")

    def test_its_head_says_whose_clock_its_times_are_by(self):
        for case, start in ((CASE["none"], START), (FORWARD, FORWARD.change - 600),
                            (BACK, BACK.change - 600)):
            document = self.document(start)
            with self.subTest(case=case.name):
                by = clock(case.offset)
                self.assertEqual(transcribe.text(document, by),
                                 self.text(case, start, f"{by.said()}\n"))
                self.assertEqual(transcribe.lines(document, by),
                                 self.text(case, start, "").splitlines()[2:])
                without = clock(case.offset, name=None, known=False)
                self.assertEqual(transcribe.text(document, without), self.text(case, start, ""))

    def left_by_the_child(self, **task) -> str:
        """The text that the child leaves for a task with these keys beside those that it needs."""
        work = self.tmp / "work"
        work.mkdir(exist_ok=True)
        (self.tmp / "task.json").write_text(json.dumps({"work": str(work), **task}),
                                            encoding="utf-8")
        with mock.patch.object(transcribe, "make", return_value=self.document(START)):
            self.assertEqual(transcribe.main([str(self.tmp / "task.json")]), 0)
        return (work / "transcript.txt").read_text(encoding="utf-8")

    def test_the_child_writes_it_by_the_zone_that_its_task_names(self):
        with zones({NOBODYS_ZONE: zone_file(BACK)}), own_clock(FORWARD):
            self.assertEqual(self.left_by_the_child(zone=NOBODYS_ZONE),
                             self.text(BACK, START, SAID))
            # The job has none, or the server that wrote the task knew of none yet.
            for task in ({"zone": None}, {}):
                with self.subTest(task=task):
                    self.assertEqual(self.left_by_the_child(**task), self.text(FORWARD, START, ""))
        with self.zone_that_is_not_known(), own_clock(FORWARD):
            self.assertEqual(self.left_by_the_child(zone=NOBODYS_ZONE),
                             self.text(FORWARD, START, UNKNOWN))

    def test_the_server_names_the_zone_of_the_job_in_the_task(self):
        self.lay()
        tasks = []

        def write_json(path: Path, what: dict) -> None:
            tasks.append((path.name, what))

        with mock.patch.object(transcribe.files, "write_json", write_json), \
                mock.patch.object(transcribe.subprocess, "Popen", side_effect=OSError("not here")):
            self.maker._start(self.meeting)
            with self.zone(FORWARD):
                self.maker._start(self.meeting)
        self.assertEqual([(name, task["zone"]) for name, task in tasks],
                         [("task.json", None), ("task.json", NOBODYS_ZONE)])

    def test_one_that_is_there_stays_and_the_command_prints_by_the_clock_of_now(self):
        self.lay()
        _, file = transcribe.kept(self.data, "acme", self.meeting["id"])
        file.write_text("as it was", encoding="utf-8")
        [(line, printed)] = session("transcript")
        for case in (FORWARD, BACK):
            with self.subTest(case=case.name), self.zone(case):
                self.assertEqual(self.run_line(line), told(printed, case) + SAID)
        self.assertEqual(file.read_text(encoding="utf-8"), "as it was")


@needs_tools
class ByTheChildOfAServer(MakerCase):
    def test_the_text_that_it_leaves_is_by_the_zone_of_the_job(self):
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        identifier = self.meeting()
        self.maker.tend()
        self.until(lambda: self.state_of(identifier) != "running")
        document, file = transcribe.kept(self.archive.root, "acme", identifier)
        by = by_zone("acme", "UTC")
        text = file.read_text(encoding="utf-8")
        self.assertEqual(text, transcribe.text(files.read_json(document), by))
        self.assertIn(f"\n{by.said()}\n\n10:15:", text)


if __name__ == "__main__":
    unittest.main()
