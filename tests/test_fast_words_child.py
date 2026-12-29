"""The child of the server hears one sound file, and what becomes of its words: when a meeting
grows, when a file is replaced, removed or asked for anew while it is heard, when it is damaged, and
when the server ends. And the two files of a whole transcript, for people and programs that read
files."""

import hashlib
import io
import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from jobos import files, ring
from jobos.server import engines, hearing, transcribe
from jobos.server.store import Store
from tests.care_records_case import P, T0, Case, content


class Engine:
    """Stands for a recognizer: it hears one word on each side."""

    name, model = "example", None

    def transcribe(self, path, language=None, words=None):
        return [{"start": 1.0, "end": 2.0, "text": f"on {Path(path).stem}"}]


def joined(segments, start, work, ffmpeg, ffprobe):
    """Stands for the joining of the sound, which needs ffmpeg: four seconds and a half of it on
    both sides."""
    paths = {side: Path(work) / f"{side}.wav" for side in transcribe.SIDES}
    for path in paths.values():
        with wave.open(str(path), "wb") as sound:
            sound.setnchannels(1)
            sound.setsampwidth(2)
            sound.setframerate(transcribe.RATE)
            sound.writeframes(b"\x00\x10" * (transcribe.RATE * 9 // 2))
    return paths


class Child:
    """Stands for the process that hears a file. The test says how it ends."""

    def __init__(self, task):
        self.task, self.pid, self.returncode, self.stdin = task, 2 ** 22 + 7, None, io.BytesIO()

    def poll(self):
        return self.returncode


class Hearing(Case):
    """The pass and the maker of a server, over sound that was measured already."""

    def setUp(self):
        super().setUp()
        self.client = self.paired()
        self.children = []
        for patch in (mock.patch.object(transcribe.subprocess, "Popen", self.start),
                      mock.patch.object(transcribe.Maker, "_stop", self.stop),
                      mock.patch.object(engines, "choose", return_value=(Engine(), None))):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(lambda: self.maker.end())

    def start(self, command, **_):
        self.children.append(Child(files.read_json(command[-1])))
        return self.children[-1]

    @staticmethod
    def stop(maker):
        maker.child.returncode = -9

    def begun(self):
        """The periods of the files that were given to a child, in that order."""
        return [(ring.parse_name(Path(child.task["path"]).name)[1] - T0) // P
                for child in self.children]

    def says(self, text=None, seconds=300.0):
        """Let the child that runs end with a word for its file: the number of its period."""
        work = Path(self.children[-1].task["work"])
        files.write_json(work / "words.json", {
            "turns": [{"start": 10.0, "end": 12.0, "side": "them",
                       "text": text or f"file {self.begun()[-1]}"}],
            "seconds": seconds, "engine": "example", "model": None, "language": None})
        files.write_json(work / "outcome.json", {"ok": True})
        self.children[-1].returncode = 0

    def fails(self, reason="It could not be read."):
        files.write_json(Path(self.children[-1].task["work"]) / "outcome.json", {"error": reason})
        self.children[-1].returncode = 1

    def hear(self):
        """Have everything heard that waits. The periods whose files were begun for it."""
        before = len(self.children)
        self.maker.tend()
        self.to_the_end()
        return self.begun()[before:]

    def to_the_end(self, text=None, look=lambda: None):
        """Let every child end with a word for its file, until none is begun any more. `look` is
        called whenever the server has seen to one."""
        before = len(self.children)
        while self.maker.child is not None:
            self.assertLess(len(self.children) - before, 60, "this has no end")
            self.says(text)
            self.maker.tend()
            look()

    def arrives(self, period, kind):
        """Have the file of a period arrive when the period is over, and the server see to it."""
        self.now = max(self.now, T0 + (period + 1) * P + 5)
        self.day(self.client, T0 + period * P, kind)
        return self.watch.once()

    def file(self, period):
        return self.store.segment(self.client.id, ring.segment_name("a", T0 + period * P))

    def row(self, period):
        return self.store.heard.row(self.client.id, ring.segment_name("a", T0 + period * P))

    def meeting(self):
        [meeting] = self.store.meetings("acme", open=True)
        return meeting

    def words(self):
        document = self.store.heard.transcript(self.meeting())
        return [turn["text"] for turn in document["turns"]] if document else []

    def papers(self):
        """The two files of the one meeting that are there."""
        return [path for path in transcribe.kept(self.data, "acme", self.meeting()["id"])
                if path.exists()]


class WhileAMeetingGoesOn(Hearing):
    def setUp(self):
        super().setUp()
        self.now = T0

    def test_an_hour_of_meeting_needs_one_file_heard_after_its_end(self):
        """The one with the last words. Every other was heard when it had arrived."""
        self.day(self.client, T0 - 40 * P, "q" * 40)
        for period, kind in enumerate("qqqqqq" + "L" * 11):
            self.arrives(period, kind)
            self.hear()
        self.assertEqual(self.meeting()["open"], 1)
        self.assertEqual(self.begun(), list(range(5, 17)))
        self.arrives(17, "L")               # the call ended in this period
        self.assertEqual(self.hear(), [17])
        self.assertEqual(self.words(), [f"file {period}" for period in range(5, 18)])
        for period in (18, 19):
            self.arrives(period, "q")
            self.hear()
        self.assertEqual((self.meeting()["open"], self.meeting()["state"]), (0, "ready"))
        self.assertEqual(self.begun(), list(range(5, 19)), "each of them once")

    def test_a_child_goes_on_when_its_meeting_grows(self):
        for period, kind in enumerate("qqqqLL"):
            self.arrives(period, kind)
        self.maker.tend()
        before = self.meeting()
        self.assertEqual((self.begun(), before["state"]), ([3], "running"))
        self.assertEqual(self.arrives(6, "L")["changed"], [before["id"]])
        self.assertNotEqual(self.meeting()["sound"], before["sound"])
        self.maker.tend()
        self.assertIsNone(self.children[0].returncode)
        self.assertEqual((self.begun(), self.meeting()["state"]), ([3], "running"))
        self.says("yes")
        self.maker.tend()
        self.assertEqual((self.words(), self.begun()), (["yes"], [3, 4]))

    def test_the_two_files_are_written_only_when_the_mark_has_gone_and_every_file_is_heard(self):
        for period, kind in enumerate("qqqqLLLq"):
            self.arrives(period, kind)
        self.hear()
        self.assertEqual((self.meeting()["open"], self.meeting()["state"]), (1, "ready"))
        self.assertEqual(self.papers(), [], "it can go on")
        self.arrives(8, "q")
        self.assertEqual(self.meeting()["open"], 0)
        self.maker.tend()
        document, words = self.papers()
        self.assertEqual([turn["text"] for turn in json.loads(document.read_text())["turns"]],
                         [f"file {period}" for period in range(3, 8)])
        self.assertIn("  them  file 7\n", words.read_text())

        self.day(self.client, T0 + 20 * P, "qqqqLLqqqq")
        self.now = T0 + 40 * P
        self.watch.once()
        self.maker.tend()
        first, second = self.store.meetings("acme")
        for _ in range(4):
            self.assertFalse(transcribe.kept(self.data, "acme", second["id"])[0].exists())
            self.says()
            self.maker.tend()
        self.assertTrue(transcribe.kept(self.data, "acme", second["id"])[0].exists())

    def test_a_pass_of_a_package_that_reads_the_two_files_never_finds_half_a_meeting(self):
        """It looks for them whenever the server has done something."""
        kept, looked = [], []

        def look():
            for path in self.data.glob("jobs/acme/meetings/*.json"):
                document = json.loads(path.read_text())
                [meeting] = [one for one in self.store.meetings("acme", open=True)
                             if one["id"] == path.stem]
                there = self.store.segments("acme", meeting["start"], meeting["end"])
                self.assertEqual((meeting["open"], meeting["state"]), (0, "ready"))
                self.assertEqual((document["input"], len(document["turns"])),
                                 (meeting["sound"], len(there)))
                kept.append(path.stem)
            looked.append(len(kept))

        for period, kind in enumerate("qqqqLLLLLLqqqqLLqqq"):
            if period != 7:             # that one comes late
                self.arrives(period, kind)
                look()
            self.maker.tend()
            look()
            self.to_the_end(look=look)
        self.assertEqual(len(set(kept)), 2, "both meetings were whole at a time")
        self.arrives(7, "L")
        look()
        self.maker.tend()
        look()
        self.says()
        self.maker.tend()
        look()
        self.assertGreater(looked[-1], looked[-2])

    def test_a_server_that_ends_leaves_the_file_waiting(self):
        for period, kind in enumerate("qqqqLL"):
            self.arrives(period, kind)
        self.maker.tend()
        self.maker.end()
        self.assertEqual((self.children[0].returncode, self.maker.child), (-9, None))
        self.assertEqual((self.meeting()["state"], self.row(3)), ("waiting", None))
        self.assertEqual(self.store.heard.due()["start"], T0 + 3 * P)
        self.assertEqual(list((self.state / "transcribe").iterdir()), [], "nor its copy")


class OfAMeetingThatIsOver(Hearing):
    def setUp(self):
        super().setUp()
        self.day(self.client, T0, "qqqqLLLLqqqq")
        self.watch.once()

    def test_a_file_that_is_added_is_the_only_one_that_is_heard(self):
        self.day(self.client, T0 + 20 * P, "qqqqLL.LLqqqq")
        self.watch.once()
        self.hear()
        self.assertEqual(sorted(self.begun()), [*range(3, 9), 23, 24, 25, 27, 28, 29])
        self.day(self.client, T0 + 26 * P, "L")
        self.watch.once()
        self.assertEqual(self.hear(), [26])
        later = self.store.meetings("acme")[-1]
        self.assertEqual([turn["text"] for turn in self.store.heard.transcript(later)["turns"]],
                         [f"file {period}" for period in range(23, 30)])

    def test_the_child_is_given_the_delivery_that_segments_names(self):
        self.maker.tend()
        task, file = self.children[0].task, self.file(3)
        self.assertEqual(task, {
            "path": str(self.archive.path("acme", self.client.id, file["name"])),
            "sha256": file["sha256"], "settings": {}, "work": task["work"]})
        self.assertTrue(Path(task["work"]).is_relative_to(self.state / "transcribe"))

    def test_a_file_replaced_while_it_is_heard_gets_no_words_of_the_delivery_before(self):
        for seen in (False, True):
            with self.subTest(seen=seen):
                self.maker.tend()
                child = self.children[-1]
                self.says("of the bytes before")
                child.returncode = 0 if seen else None      # at work, or not looked at yet
                self.deliver(self.client, T0 + 3 * P, None, ring.AUDIO, size=200 + 100 * seen)
                self.maker.tend()
                self.assertEqual(child.returncode, -9)
                self.assertIsNone(self.row(3))
                self.assertIsNot(self.children[-1], child)
                self.assertEqual(self.begun()[-1], 3)
                self.assertEqual(self.children[-1].task["sha256"], self.file(3)["sha256"])
                self.assertNotEqual(self.children[-1].task["sha256"], child.task["sha256"])
        self.says("of the bytes now")
        self.maker.tend()
        self.assertEqual(self.words(), ["of the bytes now"])

    def test_a_file_replaced_in_the_moment_in_which_its_words_are_kept_gets_none_either(self):
        self.maker.tend()
        self.says("of the bytes before")
        real = self.store.heard.write

        def late(*given):
            self.deliver(self.client, T0 + 3 * P, None, ring.AUDIO, size=200)
            return real(*given)

        with mock.patch.object(self.store.heard, "write", late):
            self.maker.tend()
        self.assertEqual((self.row(3), self.begun()), (None, [3, 3]))

    def test_a_file_replaced_before_it_is_measured_again_is_heard_from_its_new_bytes(self):
        self.hear()
        self.deliver(self.client, T0 + 5 * P, None, ring.AUDIO, size=200)
        [measured] = [row for row in self.store.sound(self.client.id, T0 + 5 * P)
                      if row["start"] == T0 + 5 * P]
        self.assertNotEqual(measured["sha256"], self.file(5)["sha256"])
        self.assertEqual(self.hear(), [5])
        self.assertEqual(self.children[-1].task["sha256"], self.file(5)["sha256"])
        self.assertEqual(self.row(5)["sha256"], self.file(5)["sha256"])

    def test_transcribe_asked_for_during_a_hearing_drops_what_that_child_makes(self):
        """The command is a process of its own."""
        other = Store(self.store.path, clock=self.clock)
        self.addCleanup(other.close)
        self.maker.tend()
        self.says()
        self.maker.tend()
        self.assertEqual((self.words(), self.begun()), (["file 3"], [3, 4]))
        for number in (1, 2):
            with self.subTest(number=number):
                child = self.children[-1]
                self.now += 60
                other.heard.anew("acme", self.meeting()["id"])
                self.assertEqual(self.meeting()["state"], "waiting")
                self.says("before it was asked for")
                child.returncode = None
                self.maker.tend()
                self.assertEqual((child.returncode, self.words(), self.begun()[-1]), (-9, [], 3))
                self.assertEqual(self.meeting()["state"], "running")
        self.says("after")
        self.maker.tend()
        self.assertEqual(self.words(), ["after"])

    def test_who_asks_for_one_meeting_has_no_other_heard_again(self):
        """Neither the one before it nor the one behind it, whenever somebody asked for those."""
        self.day(self.client, T0 + 20 * P, "qqqqLLqqqq")
        self.watch.once()
        self.hear()
        periods = [range(3, 9), range(23, 27)]
        for number in (1, 0, 1):
            with self.subTest(number=number):
                self.now += 60
                asked, other = self.store.meetings("acme")[::1 - 2 * number]
                self.store.heard.anew("acme", asked["id"])
                for meeting, state in ((asked, "waiting"), (other, "ready")):
                    self.assertEqual(self.store.meeting("acme", meeting["id"])["state"], state)
                self.assertEqual(self.store.meeting("acme", asked["id"])["anew_at"], self.now)
                self.assertEqual([turn["text"] for turn
                                  in self.store.heard.transcript(other)["turns"]],
                                 [f"file {period}" for period in periods[1 - number]])
                self.assertEqual(self.hear(), list(periods[number]))

    def test_one_meeting_waits_while_a_file_of_another_is_heard(self):
        self.day(self.client, T0 + 20 * P, "qqqqLLqqqq")
        self.watch.once()
        self.maker.tend()
        self.deliver(self.client, T0 + 24 * P, None, ring.AUDIO, size=200)
        self.assertEqual([one["state"] for one in self.store.meetings("acme")],
                         ["running", "waiting"])

    def test_a_child_whose_meeting_gets_another_beginning_goes_on(self):
        """The meeting has another identifier then, and nobody has asked for that one anew."""
        self.store.heard.anew("acme", self.meeting()["id"])
        self.maker.tend()
        old = self.meeting()["id"]
        # The period in which it begins is no longer the quiet one that it was.
        self.store.note_sound(self.client.id, "acme", self.file(3)["name"], T0 + 3 * P,
                              self.file(3)["sha256"],
                              {"far": 900_000, "near": 60_000, "seconds": 300.0})
        done = self.watch.once()
        self.assertEqual((done["removed"], len(done["added"])), ([old], 1))
        self.maker.tend()
        self.assertIsNone(self.children[0].returncode)
        self.says("yes")
        self.maker.tend()
        self.assertEqual(self.words(), ["yes"])

    def test_the_words_of_a_file_whose_meeting_is_gone_stay_with_the_recording(self):
        self.maker.tend()
        self.store.set_meetings("acme", self.client.id, 0, [])
        self.says("yes")
        self.maker.tend()
        self.assertEqual(json.loads(self.row(3)["turns"])[0]["text"], "yes")
        self.assertEqual((self.begun(), self.maker.child), ([3], None))

    def test_a_file_that_fails_is_tried_once_more_and_not_again(self):
        self.maker.tend()
        for reason in ("The recognizer ended.", "The recognizer ended again."):
            self.assertEqual(self.begun()[-1], 3)
            self.fails(reason)
            self.maker.tend()
            self.assertEqual(self.row(3)["reason"], reason)
        self.to_the_end()
        self.assertEqual(self.begun(), [3, *range(3, 9)])
        self.assertEqual(self.meeting()["state"], "ready")
        [document, words] = self.papers()
        [hole] = json.loads(document.read_text())["missing"]
        self.assertEqual((hole["start"], hole["reason"]),
                         (T0 + 3 * P, "The recognizer ended again."))
        self.assertIn(": this stretch could not be made into words: The recognizer ended again.",
                      words.read_text())
        self.store.heard.anew("acme", self.meeting()["id"])
        self.assertEqual(self.hear(), [*range(3, 9)])
        self.assertEqual(json.loads(self.papers()[0].read_text())["missing"], [])

    def test_a_child_may_take_as_long_as_its_file_allows(self):
        """Half an hour, and six seconds for each second of its sound. One that nobody has
        measured counts as a whole period."""
        self.deliver(self.client, T0 + 4 * P, None, ring.AUDIO, size=200)
        self.store.note_sound(self.client.id, "acme", self.file(3)["name"], T0 + 3 * P,
                              self.file(3)["sha256"],
                              {"far": 1000, "near": 1000, "seconds": 100.0})
        self.maker.tend()
        for period, seconds in ((3, 2400), (4, 3600)):
            with self.subTest(period=period):
                self.assertEqual(self.begun()[-1], period)
                child = self.children[-1]
                self.maker.started -= seconds - 30
                self.maker.tend()
                self.assertIs(self.children[-1], child)
                self.maker.started -= 31
                self.maker.tend()
                self.assertEqual(child.returncode, -9)
                self.assertEqual(self.row(period)["reason"], "The transcription took longer than "
                                 f"{seconds // 60} minutes and was ended.")
                self.assertEqual(self.begun()[-1], period, "it is tried once more")
                self.says()
                self.maker.tend()


class TheTwoFiles(Hearing):
    """`jobs/<job>/meetings/<meeting>.json` and `.txt`."""

    def setUp(self):
        super().setUp()
        self.day(self.client, T0, "qqqqLL.Lqqqq")
        self.watch.once()
        self.hear()
        self.assertEqual(len(self.papers()), 2)

    def another_maker(self):
        """The maker of a server that starts."""
        self.maker = self.watch.maker = transcribe.Maker(self.store, self.archive, self.state, {})
        self.maker.sweep()
        self.maker.begin()

    def test_the_two_files_go_when_a_file_of_the_meeting_changes(self):
        """One more, one that is replaced, and one that is deleted. They are written again when
        the words are whole again."""
        def late():
            self.day(self.client, T0 + 6 * P, "L")

        def replaced():
            self.deliver(self.client, T0 + 5 * P, None, ring.AUDIO, size=200)
            self.store.note_sound(self.client.id, "acme", self.file(5)["name"], T0 + 5 * P,
                                  self.file(5)["sha256"],
                                  {"far": 900_000, "near": 60_000, "seconds": 300.0})

        for change, heard in ((late, [6]), (replaced, [5])):
            with self.subTest(change.__name__):
                before = self.papers()[0].read_bytes()
                change()
                self.maker.tend()           # a child is begun before the pass comes round
                self.watch.once()
                self.assertEqual(self.papers(), [])
                self.says(f"{change.__name__}")
                self.maker.tend()
                self.assertEqual(self.begun()[-1:], heard)
                self.assertIn(change.__name__, self.papers()[1].read_text())
                self.assertNotEqual(self.papers()[0].read_bytes(), before)
        begun = len(self.children)
        self.delete(T0 + 5 * P + 10, T0 + 5 * P + 20)
        self.assertEqual(self.papers(), [])
        self.maker.tend()
        document, words = self.papers()
        self.assertNotIn("replaced", document.read_text() + words.read_text())
        self.assertIn("late", words.read_text())
        self.assertEqual(len(self.children), begun)

    def test_they_have_the_form_that_they_had_and_what_is_missing(self):
        document = json.loads(self.papers()[0].read_text())
        meeting = self.meeting()
        self.assertEqual({key: value for key, value in document.items() if key != "turns"}, {
            "meeting": {key: meeting[key] for key in ("id", "job", "client", "start", "end")},
            "engine": "example", "model": None, "language": None, "made_at": self.now,
            "input": meeting["sound"], "missing": []})
        self.assertEqual(document["turns"][0], {
            "start": T0 + 3 * P + 10.0, "end": T0 + 3 * P + 12.0, "side": "them",
            "text": "file 3"})
        self.assertEqual(self.papers()[1].read_text(), transcribe.text(
            document, transcribe.clock.of(self.store, "acme")))

    def test_a_meeting_that_is_asked_for_anew_keeps_them_until_it_is_whole_again(self):
        before = [path.read_bytes() for path in self.papers()]
        self.now += 60
        self.store.heard.anew("acme", self.meeting()["id"])
        self.maker.tend()
        for _ in range(5):
            self.assertEqual([path.read_bytes() for path in self.papers()], before)
            self.says("again")
            self.maker.tend()
        self.assertIsNone(self.maker.child)
        self.assertEqual(self.words(), ["again"] * 5)
        self.assertEqual(json.loads(self.papers()[0].read_text())["made_at"], self.now)

    def test_a_server_that_starts_leaves_those_that_are_there(self):
        for path in self.papers():
            path.write_text("{}")
        self.another_maker()
        self.maker.tend()
        self.assertEqual([path.read_text() for path in self.papers()], ["{}", "{}"])

    def test_a_server_that_starts_writes_those_that_are_not_or_may_be_of_the_words_before(self):
        """An earlier one ended between the last word of a meeting and its two files."""
        for number in (0, 1):
            self.papers()[number].unlink()
            self.another_maker()
            self.maker.tend()
            self.assertEqual(len(self.papers()), 2)
        with mock.patch.object(self.maker, "_write_whole"):
            self.store.heard.anew("acme", self.meeting()["id"])
            self.maker.tend()
            self.to_the_end("again")
        self.assertNotIn("again", self.papers()[1].read_text())
        self.another_maker()
        self.maker.tend()
        self.assertIn("again", self.papers()[1].read_text())

    def test_a_file_that_arrives_as_they_are_written_is_waited_for(self):
        self.day(self.client, T0 + 20 * P, "qqqqL.Lqqqq")
        self.watch.once()
        second = self.store.meetings("acme")[1]
        document = transcribe.kept(self.data, "acme", second["id"])[0]
        real, arrived = self.store.heard.whole, []

        def whole():
            found = real()
            if ("acme", second["id"]) in found and not arrived:
                arrived.append(self.deliver(self.client, T0 + 25 * P, None, ring.AUDIO))
            elif self.store.meeting("acme", second["id"])["state"] != "ready":
                self.assertFalse(document.exists())
            return found

        with mock.patch.object(self.store.heard, "whole", whole):
            self.assertEqual(self.hear(), [23, 24, 26, 27, 25])
        self.assertEqual([turn["text"] for turn in json.loads(document.read_text())["turns"]],
                         [f"file {period}" for period in range(23, 28)])

    def test_what_cannot_be_written_is_said_once_and_is_no_reason_to_hear_nothing(self):
        self.day(self.client, T0 + 20 * P, "qqqqLLqqqq")
        self.watch.once()
        first, second = self.store.meetings("acme")
        real = files.write_atomic

        def full(path, data, **more):
            if Path(path).suffix == ".txt":
                raise OSError(28, "No space left on device")
            return real(path, data, **more)

        with mock.patch.object(files, "write_atomic", full), \
                self.assertLogs("jobos.server", "WARNING") as logged:
            self.assertEqual(self.hear(), [23, 24, 25, 26])
            self.maker.tend()
        [said] = [record.getMessage() for record in logged.records]
        document = transcribe.kept(self.data, "acme", second["id"])[0]
        self.assertEqual(said, f"the transcript {document} could not be written: [Errno 28] No "
                               "space left on device")

    def test_a_transcript_that_was_made_as_a_whole_stays_as_it_is(self):
        self.day(self.client, T0 + 20 * P, "qqqqLLqqqq")
        self.watch.once()
        papers = self.transcribed(self.store.meetings("acme")[1])
        before = [path.read_bytes() for path in papers]
        for _ in range(2):
            self.assertEqual(self.hear(), [])
            self.assertEqual([path.read_bytes() for path in papers], before)
            self.another_maker()


class ADeletion(Hearing):
    def setUp(self):
        super().setUp()
        self.day(self.client, T0, "qqqqLLLLqqqq")
        self.watch.once()

    def remove(self, period):
        self.assertEqual(self.delete(T0 + period * P + 10, T0 + period * P + 20)["unfinished"], 0)

    def test_a_child_on_a_removed_file_is_ended_and_one_on_another_goes_on(self):
        self.maker.tend()
        child, work = self.children[0], Path(self.children[0].task["work"])
        self.assertEqual(self.begun(), [3])
        self.remove(5)
        self.assertIsNone(child.returncode)
        self.assertTrue(work.exists() and self.maker.output.exists())
        self.assertEqual(self.meeting()["state"], "running")
        self.remove(3)
        self.assertEqual((child.returncode, self.maker.child), (-9, None))
        self.assertFalse(work.exists() or self.maker.output.exists())
        self.assertEqual(self.meeting()["state"], "waiting")

    def test_a_copy_that_an_earlier_child_left_goes_with_the_recording(self):
        """It is that of a server that was killed, and a command deletes without a server."""
        works = [self.state / "transcribe" / f"{self.client.id}-{self.file(period)['name']}"
                 for period in (4, 5)]
        for work in works:
            work.mkdir(parents=True)
            (work / "sound.mkv").write_bytes(b"what was said")
        self.remove(4)
        self.assertEqual([work.exists() for work in works], [False, True])

    def test_words_that_are_ready_while_the_deletion_runs_are_dropped(self):
        """The child has ended, and nobody has looked at it."""
        self.maker.tend()
        self.says("what was deleted")
        with mock.patch.object(self.maker, "give_up", return_value=True):
            self.delete(T0 + 3 * P + 10, T0 + 3 * P + 20)
        self.maker.tend()
        self.assertEqual((self.row(3), self.words(), self.begun()), (None, [], [3, 4]))
        held = b"".join(path.read_bytes() for path in self.data.rglob("*") if path.is_file())
        self.assertNotIn(b"what was deleted", held)

    def test_the_files_beside_a_removed_one_keep_their_words_and_are_not_heard_again(self):
        """The transcript is there at once, and so are its two files, without the words."""
        self.hear()
        self.remove(5)
        self.assertEqual(self.meeting()["state"], "ready")
        self.assertEqual(self.words(), [f"file {period}" for period in (3, 4, 6, 7, 8)])
        self.assertEqual(self.hear(), [])
        for path in self.papers():
            self.assertIn("file 6", path.read_text())
            self.assertNotIn("file 5", path.read_text())

    def test_the_two_files_hold_none_of_the_deleted_words_right_after_the_deletion(self):
        """The second recording was heard before it was measured. So the meeting names the same
        sound after its deletion as before, and it is ready again at once."""
        self.hear()
        self.deliver(self.client, T0 + 5 * P + 7, None, ring.AUDIO)
        self.maker.tend()
        self.says("a sentence of the second")
        self.maker.tend()
        kept = transcribe.kept(self.data, "acme", self.meeting()["id"])

        def held():
            return b"".join(path.read_bytes() for path in kept if path.exists())

        for start, words in ((T0 + 5 * P + 7, b"a sentence of the second"),
                             (T0 + 5 * P, b"file 5")):
            with self.subTest(words=words):
                self.assertEqual(held().count(words), 2, "one in each file")
                with mock.patch("jobos.ring.may_hold", lambda began, *_: began == start):
                    self.assertEqual(self.delete(start, start + 1)["recordings"], 1)
                self.assertEqual(self.meeting()["state"], "ready")
                self.assertNotIn(words, held())
                self.maker.tend()
                self.assertTrue(all(path.exists() for path in kept))
                self.assertNotIn(words, held())
                self.assertEqual(held().count(b"file 6"), 2)

    def test_a_transcript_of_the_older_kind_has_the_files_heard_that_are_left(self):
        self.transcribed(self.meeting())
        self.assertEqual(self.hear(), [])
        self.remove(5)
        self.assertEqual((self.meeting()["state"], self.papers()), ("waiting", []))
        self.assertEqual(self.hear(), [3, 4, 6, 7, 8])
        self.assertEqual(self.meeting()["state"], "ready")


class ADamagedFile(Hearing):
    def start(self, command, **_):
        """The child does its work in this process, before anybody looks at it."""
        child = super().start(command)
        with mock.patch.object(transcribe, "join", joined):
            child.returncode = transcribe.main([command[-1]])
        return child

    def hear(self):
        before = len(self.children)
        for _ in range(12):
            self.maker.tend()
        self.assertIsNone(self.maker.child)
        return self.begun()[before:]

    def test_a_damaged_file_is_a_hole_that_a_new_delivery_takes_away_and_has_heard(self):
        """The computer delivers what it has: the same bytes, or a recording that is longer now."""
        self.day(self.client, T0, "qqqqLLLLqqqq")
        self.watch.once()
        path = self.archive.path("acme", self.client.id, self.file(5)["name"])
        damaged = ("The file in the archive is damaged: it does not hold what the computer "
                   "delivered.")
        for what, spoil, size, reason in (
                ("cut short", lambda: path.write_bytes(path.read_bytes()[:60]), 100, damaged),
                ("other bytes", lambda: path.write_bytes(b"?" * 100), 200, damaged),
                ("gone", path.unlink, 200,
                 "The file of this recording is missing from the archive.")):
            with self.subTest(what):
                self.store.heard.anew("acme", self.meeting()["id"])
                spoil()
                self.assertEqual(self.hear(), [3, 4, 5, 5, 6, 7, 8])
                self.assertEqual(self.meeting()["state"], "ready")
                document, words = self.papers()
                [hole] = json.loads(document.read_text())["missing"]
                self.assertEqual((hole["start"], hole["reason"]), (T0 + 5 * P, reason))
                self.assertIn(f": this stretch could not be made into words: {reason}\n",
                              words.read_text())
                self.deliver(self.client, T0 + 5 * P, T0 + 6 * P - 1, ring.AUDIO, size)
                self.assertEqual((self.meeting()["state"], self.row(5)), ("waiting", None))
                self.assertEqual(self.hear(), [5], "and none of the others")
                self.assertEqual(self.meeting()["state"], "ready")
                self.assertEqual(json.loads(self.papers()[0].read_text())["missing"], [])
                self.assertNotIn("could not be made", self.papers()[1].read_text())


class TheChildItself(unittest.TestCase):
    """`transcribe.make` and `main`, which run in the child, in this process and without ffmpeg."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.path = self.tmp / "sound.mkv"
        self.path.write_bytes(content("the sound", 200_000))
        self.sha256 = hashlib.sha256(self.path.read_bytes()).hexdigest()
        self.joined = []
        patch = mock.patch.object(transcribe, "join", self.join)
        patch.start()
        self.addCleanup(patch.stop)

    def join(self, segments, start, work, ffmpeg, ffprobe):
        [segment] = segments
        self.joined.append((Path(segment["path"]), segment["start"] - start,
                            Path(segment["path"]).read_bytes()))
        return joined(segments, start, work, ffmpeg, ffprobe)

    def task(self, **more):
        return {"path": str(self.path), "sha256": self.sha256, "settings": {},
                "work": str(self.work), **more}

    def test_a_copy_is_heard_whose_times_begin_with_the_file(self):
        self.assertEqual(transcribe.make(self.task(), Engine()), {
            "turns": [{"start": 1.0, "end": 2.0, "side": "them", "text": "on far"},
                      {"start": 1.0, "end": 2.0, "side": "me", "text": "on near"}],
            "seconds": 4.5, "engine": "example", "model": None, "language": None})
        [(path, after, data)] = self.joined
        self.assertEqual((path.parent, after, data), (self.work, 0, self.path.read_bytes()))

    def test_no_other_bytes_are_heard_than_those_that_were_asked_for(self):
        """The archive can hold another delivery by then, or none."""
        other = self.tmp / "other.mkv"
        other.write_bytes(b"another delivery")
        for path, reason in ((other, transcribe.DAMAGED),
                             (self.tmp / "gone.mkv", transcribe.MISSING)):
            with self.subTest(path.name), mock.patch.object(
                    engines, "choose", return_value=(Engine(), None)):
                task = self.tmp / "task.json"
                files.write_json(task, self.task(path=str(path)))
                self.assertEqual(transcribe.main([str(task)]), 1)
                self.assertEqual(files.read_json(self.work / "outcome.json"), {"error": reason})
                self.assertFalse((self.work / "words.json").exists())
        self.assertEqual(self.joined, [])


class WhereItStands(Hearing):
    def test_a_server_that_starts_works_out_what_the_one_before_it_did_not(self):
        """That one can have ended between the change of a meeting and the look at its files."""
        self.day(self.client, T0, "qqqqLLqqqq")
        self.watch.once()
        self.hear()
        for state, open_ in (("waiting", 0), ("running", 0), ("waiting", 1)):
            with self.subTest(state=state, open=open_):
                with self.store.transaction() as db:
                    db.execute("UPDATE meetings SET state = ?, open = ?", (state, open_))
                self.maker.begin()
                self.assertEqual(self.meeting()["state"], "ready")
        self.assertEqual(hearing.TRIES, 2)


if __name__ == "__main__":
    unittest.main()
