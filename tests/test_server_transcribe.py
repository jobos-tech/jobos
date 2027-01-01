"""Transcripts: the two sides of a sound file, what is dropped over silence, the order of the
turns, and the child process that hears one file at a time. A stand-in takes the place of the
recognizer everywhere."""

import contextlib
import hashlib
import http.client
import io
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from array import array
from datetime import datetime
from pathlib import Path
from unittest import mock

from jobos import cli, files, paths, ring
from jobos.server import clock, engines, meetings, memory, run, transcribe
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period
P = ring.PERIOD
RATE = transcribe.RATE
OWN = clock.by_zone("acme", None)
"""The clock of a job without a time zone: this computer's own."""

TOOLS = shutil.which("ffmpeg") and shutil.which("ffprobe")
needs_tools = unittest.skipUnless(TOOLS, "needs ffmpeg and ffprobe")

RECOGNIZER = '''"""A stand-in for a recognizer. For the side it is given (`far.wav` or
`near.wav`) it notes how it was called in `called-<side>.json` beside itself, and then does
what the file `mode` beside it says: print the pieces of `<side>.json`, fail, print
something that is no list of pieces, start a child of its own and never end, or wait until
the file says another thing and do that."""
import json
import os
import sys
import time
from pathlib import Path

here = Path(__file__).parent
side = Path(sys.argv[1]).stem
own = Path("/proc/self/oom_score_adj")
note = {"language": sys.argv[2], "pid": os.getpid(),
        "nice": os.nice(0) if hasattr(os, "nice") else None,
        "ends_first": own.read_text().strip() if own.exists() else None}
mode = (here / "mode").read_text() if (here / "mode").exists() else "pieces"
if mode == "hangs":
    # As a recognizer that is a script does: the work is done by a program it starts.
    import subprocess
    note["child"] = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)",
                                      str(here)]).pid
(here / f"called-{side}.json.new").write_text(json.dumps(note))
os.replace(here / f"called-{side}.json.new", here / f"called-{side}.json")
while mode == "waits":
    time.sleep(0.02)
    mode = (here / "mode").read_text() or mode
if mode == "fails":
    print("the model is not there", file=sys.stderr)
    sys.exit(3)
if mode == "hangs":
    time.sleep(600)
if mode == "shape":
    print(json.dumps([{"start": 1, "text": "a piece without an end"}]))
    sys.exit(0)
pieces = here / f"{side}.json"
print(pieces.read_text() if pieces.exists() else "[]")
'''


def tone(path, far=False, near=False, seconds=4, titles=("far", "near"), begins=(0, 0),
         stamps=""):
    """A sound segment as a recorder writes it. A side that is on carries a tone, a side
    that is off silence. `begins` says when each side has its first packet, and `stamps` is a
    filter for the times of the far side."""
    def source(on):
        return "sine=frequency=440:sample_rate=48000" if on else "anullsrc=r=48000:cl=mono"
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-itsoffset", str(begins[0]), "-f", "lavfi", "-i", source(far) + stamps,
         "-itsoffset", str(begins[1]), "-f", "lavfi", "-i", source(near),
         "-t", str(seconds), "-map", "0:a", "-map", "1:a",
         "-c:a", "libopus", "-b:a", "40k", "-application", "audio", "-ac", "1",
         "-metadata:s:a:0", "title=" + titles[0], "-metadata:s:a:1", "title=" + titles[1],
         "-flush_packets", "1", "-f", "matroska", "-cluster_time_limit", "1000", str(path)],
        check=True, capture_output=True)


def samples(path):
    with wave.open(str(path)) as sound:
        assert (sound.getnchannels(), sound.getsampwidth(), sound.getframerate()) == (1, 2, RATE)
        data = array("h")
        data.frombytes(sound.readframes(sound.getnframes()))
    if sys.byteorder == "big":
        data.byteswap()
    return data


def peak(data, first, last):
    """The largest sample between two moments, in seconds from the start."""
    part = data[int(first * RATE):int(last * RATE)]
    return max(max(part), -min(part)) if part else None


def local(seconds, form="%H:%M:%S"):
    return datetime.fromtimestamp(seconds).strftime(form)


@needs_tools
class Splitting(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.count = 0

    def segment(self, **sound):
        self.count += 1
        path = self.tmp / f"{self.count}.mkv"
        tone(path, **sound)
        return path

    def split(self, path):
        made = transcribe.split(path, self.work)
        self.assertEqual(sorted(path.name for path in made.values()), ["far.wav", "near.wav"])
        self.assertEqual(sorted(path.name for path in self.work.iterdir()),
                         ["far.wav", "near.wav"], "nothing else is left in the directory")
        return samples(made["far"]), samples(made["near"])

    def test_each_side_is_a_file_of_its_own_and_both_are_of_one_length(self):
        self.assertEqual(transcribe.RATE, 16000, "the rate recognizers take")
        for talks in ({"far": True}, {"near": True}):
            with self.subTest(talks):
                sides = dict(zip(("far", "near"), self.split(self.segment(**talks))))
                self.assertEqual(len(sides["far"]), len(sides["near"]))
                self.assertAlmostEqual(len(sides["far"]) / RATE, 4, delta=0.1)
                for side, sound in sides.items():
                    if side in talks:
                        self.assertGreater(peak(sound, 0.5, 3.5), 1000)
                    else:
                        self.assertEqual(peak(sound, 0, 4), 0)

    def test_a_side_that_begins_later_is_silent_until_then(self):
        """A microphone can take two seconds to give its first sound. The first file after a start
        of the recorder then has the others from its beginning and the person from there on."""
        for late in (0, 1):
            begins = [0, 0]
            begins[late] = 1.8
            with self.subTest(begins):
                sides = self.split(self.segment(far=True, near=True, begins=begins))
                self.assertEqual(len(sides[0]), len(sides[1]))
                self.assertAlmostEqual(len(sides[0]) / RATE, 4, delta=0.1)
                self.assertEqual(peak(sides[late], 0, 1.75), 0)
                self.assertGreater(peak(sides[late], 1.8, 1.85), 1000)
                self.assertGreater(peak(sides[1 - late], 0, 0.05), 1000)

    def test_what_came_late_in_the_middle_of_a_file_stands_where_its_samples_do(self):
        """In a file from before both sides had one clock, a side can have come in pieces whose
        times are late. None of its samples is missing, so their count is nearer to the truth."""
        far, near = self.split(self.segment(far=True, near=True,
                                            stamps=",asetpts='PTS+gte(T,1)*1.5/TB'"))
        for tenth in range(24):
            self.assertGreater(peak(far, tenth / 10, tenth / 10 + 0.1), 1000)
        self.assertEqual(peak(far, 2.6, 4), 0, "the file ends after four seconds of its times")
        self.assertGreater(peak(near, 0, 0.05), 1000)

    def test_a_segment_that_cannot_be_read_is_a_failure(self):
        broken = self.tmp / "broken.mkv"
        broken.write_bytes(b"not a Matroska file")
        for path in (broken, self.tmp / "no-such-file.mkv"):
            with self.subTest(path.name), self.assertRaises(transcribe.Failure) as caught:
                transcribe.split(path, self.work)
            self.assertEqual(str(caught.exception),
                             "The sound of this recording could not be read.")

    def test_a_segment_without_a_sample_is_a_failure(self):
        def empty(path, streams, work, ffmpeg):
            raw = {side: work / f"{side}.raw" for side in streams}
            for one in raw.values():
                one.touch()
            return raw

        segment = self.segment(far=True, begins=(0, 1.8))
        with (mock.patch.object(transcribe, "_decode", empty),
              self.assertRaises(transcribe.Failure)):
            transcribe.split(segment, self.work)

    def test_a_file_that_is_a_script_for_ffmpeg_adds_no_sound(self):
        """A paired computer decides what bytes its segments hold. Left to find out what a
        file is, ffmpeg takes this one for a list of files and plays the recording that it
        names."""
        real = self.segment(far=True)
        script = self.tmp / "script.mkv"
        script.write_text(f"ffconcat version 1.0\nfile '{real.name}'\n", encoding="utf-8")
        with self.assertRaises(transcribe.Failure):
            transcribe.split(script, self.work)

    def test_every_program_that_reads_a_segment_is_told_what_kind_of_file_it_is(self):
        ran = []

        def noted(command, run=engines.run):
            ran.append(command)
            return run(command)

        with mock.patch.object(engines, "run", noted):
            self.split(self.segment(far=True))
        self.assertEqual([Path(command[0]).name for command in ran], ["ffprobe", "ffmpeg"])
        for command in ran:
            at = command.index("-i")
            self.assertEqual(command[at - 4:at],
                             ["-f", "matroska", "-protocol_whitelist", "file"], command)
            self.assertEqual(command.count("-i"), 1, "a segment is the one input of its run")

    def test_a_side_is_found_by_its_title_and_a_stream_without_one_is_the_far_side(self):
        _, near = self.split(self.segment(far=True, titles=("near", "far")))
        self.assertGreater(peak(near, 0.5, 3.5), 1000)
        single = self.tmp / "single.mkv"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                        "sine=frequency=440:sample_rate=48000", "-t", "4", "-c:a", "libopus",
                        "-ac", "1", str(single)], check=True)
        far, near = self.split(single)
        self.assertGreater(peak(far, 0.5, 3.5), 1000)
        self.assertEqual((len(near), peak(near, 0, 4)), (len(far), 0))

    def test_the_sound_is_read_with_the_programs_that_were_found(self):
        """On Windows those need not be ones the system finds by their names."""
        found = {"ffmpeg": "/found/ffmpeg", "ffprobe": "/found/ffprobe"}
        with mock.patch.object(transcribe.programs, "find", found.get):
            self.assertEqual(transcribe.tools({}), ("/found/ffmpeg", "/found/ffprobe"))
        with mock.patch.object(transcribe.programs, "find", lambda name: None):
            self.assertEqual(transcribe.tools({}), ("ffmpeg", "ffprobe"),
                             "what is not found is named, so that the failure can say it")
        named = self.tmp / "ffmpeg"
        beside = self.tmp / "ffprobe"
        for program in (named, beside):
            program.write_bytes(b"")
            program.chmod(0o755)
        self.assertEqual(transcribe.tools({"ffmpeg": str(named)}), (str(named), str(beside)))

    def test_a_missing_ffmpeg_or_ffprobe_is_said_plainly(self):
        segment = self.segment(far=True)
        for program in ("ffmpeg", "ffprobe"):
            with self.assertRaises(transcribe.Failure) as caught:
                transcribe.split(segment, self.work,
                                 **{program: str(self.tmp / "no-such-program")})
            self.assertIn("no-such-program was not found", str(caught.exception))


class Hearing(unittest.TestCase):
    """What is dropped over silence, and how the pieces of two sides become turns."""

    def sound(self, *parts):
        """A WAV file made of stretches of two seconds, each of one value."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "side.wav"
        data = array("h")
        for value in parts:
            data.extend([value] * (2 * RATE))
        if sys.byteorder == "big":
            data.byteswap()
        with wave.open(str(path), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(RATE)
            out.writeframes(data.tobytes())
        return path

    def kept(self, path, *spans):
        heard = [{"start": start, "end": end, "text": f"{start} to {end}"}
                 for start, end in spans]
        return [(piece["start"], piece["end"]) for piece in transcribe.audible(heard, path)]

    def test_what_was_heard_over_silence_is_dropped(self):
        # Silence, silence as a decoder leaves it, the quietest sound, and a voice.
        path = self.sound(0, 1, 2, 3000, -1, -2)
        self.assertEqual(transcribe.SILENT_PEAK, 1)
        self.assertEqual(self.kept(path, (0, 2), (2, 4), (4, 6), (6, 8), (8, 10), (10, 12)),
                         [(4, 6), (6, 8), (10, 12)])
        self.assertEqual(self.kept(path, (0.5, 3.9), (0.5, 4.1), (1, 7)), [(0.5, 4.1), (1, 7)])

    def test_what_was_heard_past_the_end_of_the_sound_is_dropped(self):
        path = self.sound(0, 3000)
        self.assertEqual(self.kept(path, (4, 6), (9, 30), (3.5, 60), (3, 3)), [(3.5, 60)])
        self.assertEqual(transcribe.audible([], path), [])

    def test_the_turns_of_both_sides_are_put_in_the_order_of_their_start(self):
        heard = {
            "far": [{"start": 10.0, "end": 12.5, "text": " Good morning. "},
                    {"start": 30.004, "end": 31, "text": "- Shall we start?"},
                    {"start": 50, "end": 52.129, "text": "All right."}],
            "near": [{"start": 5, "end": 6, "text": "Hello?"},
                     {"start": 30.004, "end": 32, "text": "Yes (I think)."},
                     {"start": 20, "end": 21, "text": "Morning."}]}
        self.assertEqual(transcribe.turns(heard, T0), [
            {"start": T0 + 5.0, "end": T0 + 6.0, "side": "me", "text": "Hello?"},
            {"start": T0 + 10.0, "end": T0 + 12.5, "side": "them", "text": "Good morning."},
            {"start": T0 + 20.0, "end": T0 + 21.0, "side": "me", "text": "Morning."},
            {"start": T0 + 30.0, "end": T0 + 31.0, "side": "them", "text": "Shall we start?"},
            {"start": T0 + 30.0, "end": T0 + 32.0, "side": "me", "text": "Yes (I think)."},
            {"start": T0 + 50.0, "end": T0 + 52.13, "side": "them", "text": "All right."}])
        self.assertEqual(transcribe.turns({}, T0), [])
        self.assertEqual(transcribe.turns({"near": [{"start": 1, "end": 2, "text": "I."}]}, T0),
                         [{"start": T0 + 1.0, "end": T0 + 2.0, "side": "me", "text": "I."}])

    def test_a_note_about_noise_is_not_a_turn(self):
        said = ["(upbeat music)", "[BLANK_AUDIO]", " [ Silence ] ", "\u266a\u266a", "   ", "",
                "- (laughs)", "(So) we start.", "We start (I think)"]
        heard = {"far": [{"start": n, "end": n + 1, "text": text} for n, text in enumerate(said)]}
        self.assertEqual([turn["text"] for turn in transcribe.turns(heard, T0)],
                         ["(So) we start.", "We start (I think)"])

    def test_a_transcript_reads_as_one_line_for_each_turn(self):
        document = {"meeting": {"id": "20260314T1015-abcd", "job": "acme", "client": "c_abcd",
                                "start": T0, "end": T0 + 3 * P, "began": T0 + 61,
                                "ended": T0 + 3 * P - 20},
                    "turns": [{"start": T0 + 61.5, "end": T0 + 63, "side": "them",
                               "text": "Good morning."},
                              {"start": T0 + 64, "end": T0 + 65, "side": "me", "text": "Hi."}]}
        lines = [f"{local(T0 + 61)}  them  Good morning.", f"{local(T0 + 64)}  me    Hi."]
        self.assertEqual(transcribe.lines(document, OWN), lines)
        head = (f"Meeting 20260314T1015-abcd of acme, {local(T0 + 61, '%Y-%m-%d %H:%M')} to "
                f"{local(T0 + 3 * P, '%H:%M')}")
        self.assertEqual(transcribe.text(document, OWN), "\n".join([head, "", *lines]) + "\n")
        document["turns"] = []
        self.assertEqual(transcribe.text(document, OWN).splitlines()[2],
                         "Nothing was said that the recognizer made out.")

    def test_how_long_a_transcript_may_take_grows_with_the_meeting(self):
        self.assertEqual(transcribe.allowed(0), 30 * 60)
        self.assertEqual(transcribe.allowed(3600), 30 * 60 + 6 * 3600)


class Engine:
    """A stand-in engine: it says it heard what the test noted for each side."""

    name, model = "stand-in", "tiny"

    def __init__(self, heard):
        self.heard, self.calls = heard, []

    def transcribe(self, path, language, words):
        self.calls.append((Path(path).name, language, words))
        return self.heard[Path(path).stem]


HEARD = {
    # The second piece lies where the file has no sound any more.
    "far": [{"start": 1, "end": 3, "text": " Good morning."},
            {"start": 100, "end": 105, "text": "Thank you for watching."}],
    "near": [{"start": 1, "end": 3, "text": "Good morning to you."}],
}
"""What is heard in every file, whoever speaks in it. A side that is silent has none of it kept."""

SAID = [{"start": 1.0, "end": 3.0, "side": "them", "text": "Good morning."}]
"""The words of a file in which the others alone speak."""

TURNS = [{"start": T0 + 1.0, "end": T0 + 3.0, "side": "them", "text": "Good morning."},
         {"start": T0 + P + 1.0, "end": T0 + P + 3.0, "side": "me",
          "text": "Good morning to you."}]


# An engine that is used turns the reports of its libraries off in the environment.
@mock.patch.dict(os.environ)
@needs_tools
class Making(unittest.TestCase):
    """The words of one file, made in this process: the others speak and the person does not."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        (self.tmp / "work").mkdir()
        sound = self.tmp / "a.mkv"
        tone(sound, far=True)
        self.task = {
            "path": str(sound), "sha256": hashlib.sha256(sound.read_bytes()).hexdigest(),
            "settings": {"transcribe": {"language": "en", "words": ["Acme", "Globex"]}},
            "work": str(self.tmp / "work")}

    def test_both_sides_are_heard_and_only_what_lies_over_sound_is_kept(self):
        engine = Engine(HEARD)
        made = transcribe.make(self.task, engine)
        self.assertEqual(engine.calls, [("far.wav", "en", ["Acme", "Globex"]),
                                        ("near.wav", "en", ["Acme", "Globex"])])
        self.assertAlmostEqual(made.pop("seconds"), 4, delta=0.1)
        self.assertEqual(made, {"turns": SAID, "engine": "stand-in", "model": "tiny",
                                "language": "en"})

    def test_what_the_engine_says_in_its_log_while_it_hears_goes_to_the_server(self):
        """The process that hears has no log. What the choice of an engine says is left out: the
        server chooses as well, and has said it."""
        class Warns(Engine):
            def transcribe(self, *given):
                engines.log.warning("one thing of %s", Path(given[0]).name)
                engines.log.info("nothing to speak of")
                return super().transcribe(*given)

        def choose(settings):
            engines.log.warning("an engine is not known")
            return Warns(HEARD), None

        engines.log.setLevel(logging.INFO)
        self.addCleanup(engines.log.setLevel, logging.NOTSET)
        with mock.patch.object(engines, "choose", choose):
            made = transcribe.make(self.task)
        self.assertEqual(made["warnings"], ["one thing of far.wav", "one thing of near.wav"])
        self.assertEqual(made["turns"], SAID)
        engines.log.warning("nobody hears now")
        self.assertEqual(len(made["warnings"]), 2)

    def test_without_a_language_the_engine_decides(self):
        self.task["settings"] = {}
        engine = Engine({"far": [], "near": []})
        made = transcribe.make(self.task, engine)
        self.assertEqual(engine.calls, [("far.wav", None, []), ("near.wav", None, [])])
        self.assertEqual((made["language"], made["turns"]), (None, []))

    def test_the_sound_is_read_with_the_ffmpeg_that_the_settings_name(self):
        self.task["settings"] = {"ffmpeg": str(self.tmp / "no-such-ffmpeg")}
        with self.assertRaises(transcribe.Failure) as caught:
            transcribe.make(self.task, Engine(HEARD))
        self.assertIn("no-such-ffmpeg was not found", str(caught.exception))

    def test_an_engine_that_gives_something_else_than_pieces_fails_the_transcript(self):
        with self.assertRaises(engines.EngineError) as caught:
            transcribe.make(self.task, Engine({"far": "Good morning.", "near": []}))
        self.assertIn("The engine stand-in did not give", str(caught.exception))

    def test_without_an_engine_no_transcript_is_made_and_the_reason_is_said(self):
        self.task["settings"] = {"transcribe": {"engine": "off"}}
        with self.assertRaises(transcribe.Failure) as caught:
            transcribe.make(self.task)
        self.assertIn("turned off", str(caught.exception))
        self.assertEqual(os.listdir(self.tmp / "work"), [])

    def recognizer(self, mode="pieces"):
        program = self.tmp / "recognizer.py"
        program.write_text(RECOGNIZER, encoding="utf-8")
        (self.tmp / "mode").write_text(mode, encoding="utf-8")
        for side, pieces in HEARD.items():
            (self.tmp / f"{side}.json").write_text(json.dumps(pieces), encoding="utf-8")
        self.task["settings"]["transcribe"].update(engine="command",
                                                   command=[sys.executable, str(program)])
        task = self.tmp / "task.json"
        task.write_text(json.dumps(self.task), encoding="utf-8")
        return str(task)

    def test_the_program_leaves_the_words_and_says_that_they_are_there(self):
        self.assertEqual(transcribe.main([self.recognizer()]), 0)
        work = self.tmp / "work"
        self.assertEqual(json.loads((work / "outcome.json").read_text()), {"ok": True})
        made = json.loads((work / "words.json").read_text())
        self.assertEqual((made["turns"], made["engine"], made["model"]),
                         (SAID, "command", None))

    def test_the_program_says_in_one_sentence_why_there_is_no_transcript(self):
        self.assertEqual(transcribe.main([self.recognizer("fails")]), 1)
        work = self.tmp / "work"
        outcome = json.loads((work / "outcome.json").read_text())
        self.assertIn("ended with status 3: the model is not there", outcome["error"])
        self.assertFalse((work / "words.json").exists())
        # A fault nobody foresaw is said too, and its trace goes to the program's output.
        task = self.recognizer()
        del self.task["sha256"]
        Path(task).write_text(json.dumps(self.task), encoding="utf-8")
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            self.assertEqual(transcribe.main([task]), 1)
        outcome = json.loads((work / "outcome.json").read_text())
        self.assertEqual(outcome["error"], "The transcription failed: KeyError: 'sha256'.")
        self.assertIn("Traceback", said.getvalue())


#: The seconds a test waits for the child that makes a transcript. The child runs at the
#: lowest priority: where every processor is busy with work of a usual priority it gets a few
#: thousandths of one, and what takes it a third of a second by itself then takes minutes.
#: Only a child that hangs is still at work after a quarter of an hour. One that has ended
#: without what a test waits for fails the test at once.
PATIENCE = 900


class MakerCase(unittest.TestCase):
    """A server's records, archive and state in a temporary place; meetings whose sound is
    real files; and a stand-in program as the recognizer."""

    @classmethod
    def setUpClass(cls):
        cls.made = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.made.cleanup)
        if TOOLS:
            tone(Path(cls.made.name) / "far.mkv", far=True)
            tone(Path(cls.made.name) / "near.mkv", near=True)
            tone(Path(cls.made.name) / "none.mkv")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.state = self.tmp / "state"
        self.state.mkdir()
        self.store = Store(self.tmp / "data" / "server.db")
        self.addCleanup(self.store.close)
        self.archive = Archive(self.tmp / "data")
        self.store.add_job("acme", "Acme Ltd")
        self.laptop, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        self.control = self.tmp / "recognizer"
        self.control.mkdir()
        self.started = []
        self.addCleanup(self.sweep)
        (self.control / "recognizer.py").write_text(RECOGNIZER, encoding="utf-8")
        for side, pieces in HEARD.items():
            (self.control / f"{side}.json").write_text(json.dumps(pieces), encoding="utf-8")
        self.settings = {"transcribe": {
            "engine": "command", "language": "en",
            "command": [sys.executable, str(self.control / "recognizer.py")]}}
        # As on a system that does not tell what is free of its memory. A test of that writes it.
        told = mock.patch.object(memory, "INFO", self.tmp / "meminfo")
        told.start()
        self.addCleanup(told.stop)
        self.maker = transcribe.Maker(self.store, self.archive, self.state, self.settings)
        self.addCleanup(self.maker.end)
        # A transcript that fails is a warning in the server's log, and Python prints one that
        # no handler takes. `tests/test_repairs7_transcript_log.py` holds what the log says.
        handler = logging.NullHandler()
        transcribe.log.addHandler(handler)
        self.addCleanup(transcribe.log.removeHandler, handler)

    def mode(self, word):
        (self.control / "mode").write_text(word, encoding="utf-8")

    def sound(self, start, kind):
        """A sound segment of the laptop that was delivered, with its measurement: five minutes
        that hold four seconds of sound."""
        name = ring.segment_name("a", start)
        path = self.archive.path("acme", self.laptop.id, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(self.made.name) / f"{kind}.mkv", path)
        data = path.read_bytes()
        sha256 = hashlib.sha256(data).hexdigest()
        self.store.record_segment(self.laptop.id, "acme", name, "a", start, len(data), sha256)
        self.store.note_sound(self.laptop.id, "acme", name, start, sha256,
                              {"far": 1000, "near": 1000, "seconds": 300.0})

    def meeting(self, start=T0, periods=3, sound="0" * 16):
        """A meeting in which the others speak in the first period and the person in the second,
        where there is one."""
        for number, kind in zip(range(periods), ("far", "near")):
            self.sound(start + number * P, kind)
        done = self.store.set_meetings("acme", self.laptop.id, start, [
            {"start": start, "end": start + periods * P, "sound": sound}])
        return (done["added"] + done["changed"])[0]

    def row(self, start=T0):
        """What the records keep of the words of a segment."""
        return self.store.heard.row(self.laptop.id, ring.segment_name("a", start))

    def state_of(self, identifier):
        return self.store.meeting("acme", identifier)["state"]

    def until(self, condition, seconds=PATIENCE):
        """Tend the maker until the condition holds. A maker that a pass left without a child
        has nothing more to do: the condition holds by then, or it never will."""
        deadline, at_work = time.monotonic() + seconds, True
        while not condition():
            if not at_work or time.monotonic() > deadline:
                why = (f"waited {seconds} s for the maker and its child" if at_work
                       else "the maker has nothing left to do")
                stand = [(meeting["state"], meeting["reason"])
                         for meeting in self.store.meetings("acme")]
                self.fail(f"{why}, and the meetings are {stand}")
            time.sleep(0.05)
            self.maker.tend()
            at_work = self.maker.child is not None

    def wait_on_child(self, path, what):
        """Wait for a file that the maker's child, or what it starts, writes when it comes to
        do `what`. Nobody writes it where the maker starts no child, or once the child has
        ended."""
        begun, child, ended = time.monotonic(), None, False
        while not path.exists():
            self.assertFalse(ended, f"the child ended and did not {what}")
            waited = time.monotonic() - begun
            self.assertTrue(child or waited < 30, "waited 30 s for the maker to start a child")
            self.assertLess(waited, PATIENCE, f"waited {PATIENCE} s for the child to {what}")
            time.sleep(0.05)
            # Asked before the next look at the file, which is written before the child ends.
            child = self.maker.child or child
            ended = child is not None and child.poll() is not None

    def called(self, side="far"):
        """How the stand-in was called for a side, once it has been. The next call is waited for
        anew."""
        note = self.control / f"called-{side}.json"
        self.wait_on_child(note, "start the recognizer")
        # The stand-in has just put the note in its place, and for a moment after that Windows
        # can refuse to open it.
        self.started.append(json.loads(files.patiently(note.read_text)))
        files.patiently(note.unlink)
        return self.started[-1]

    def outcome(self, start=T0):
        """What the child of a segment says of its work, once it has written that down."""
        path = (self.state / "transcribe" / f"{self.laptop.id}-{ring.segment_name('a', start)}"
                / "outcome.json")
        self.wait_on_child(path, "write its outcome")
        return files.read_json(path)

    def sweep(self):
        """End what a stand-in left running, whatever the code under test did with it. Only
        a process whose command line names this test's own directory is ended."""
        if os.name != "posix":
            return
        notes = list(self.started)
        for note in self.control.glob("called-*.json"):
            try:
                notes.append(json.loads(note.read_text()))
            except (OSError, ValueError):
                pass
        for pid in {pid for note in notes for pid in (note.get("pid"), note.get("child"))}:
            seen = subprocess.run(["ps", "-o", "args=", "-p", str(pid)], capture_output=True,
                                  text=True).stdout if pid else ""
            if str(self.control) in seen:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass

    def gone(self, started, seconds=20):
        """Whether a stand-in that was started has ended with the child that it started
        itself, waiting a while for them."""
        if os.name != "posix":
            return True
        deadline = time.monotonic() + seconds
        left = [pid for pid in (started["pid"], started.get("child")) if pid]
        while left and time.monotonic() < deadline:
            try:
                os.kill(left[0], 0)
                time.sleep(0.05)
            except ProcessLookupError:
                left.pop(0)
        return not left

    def document(self, identifier):
        return transcribe.read(self.archive.root, "acme", identifier)


@needs_tools
class Makes(MakerCase):
    def test_a_waiting_meeting_gets_its_transcript_from_children_at_low_priority(self):
        identifier = self.meeting()
        self.maker.tend()
        self.assertEqual(self.state_of(identifier), "running")
        self.assertIsNotNone(self.maker.child)
        self.until(lambda: self.state_of(identifier) == "ready")
        self.assertEqual(self.store.meeting("acme", identifier)["reason"], None)
        document = self.document(identifier)
        self.assertEqual(document["turns"], TURNS)
        self.assertEqual((document["engine"], document["model"], document["language"]),
                         ("command", None, "en"))
        self.assertEqual(document["meeting"]["id"], identifier)
        kept = transcribe.kept(self.archive.root, "acme", identifier)
        self.assertEqual(kept[0].parent, self.archive.root / "jobs" / "acme" / "meetings")
        self.assertEqual(kept[1].read_text(), transcribe.text(document, OWN))
        called = json.loads((self.control / "called-near.json").read_text())
        self.assertEqual(called["language"], "en")
        if called["nice"] is not None:
            self.assertEqual(called["nice"], 19)
        self.assertGreaterEqual(int(called["ends_first"] or 800), 800)
        self.assertIsNone(self.maker.child)
        self.assertEqual(os.listdir(self.state / "transcribe"), [], "the work is cleared away")

    def test_one_transcript_is_made_at_a_time_the_newest_first(self):
        for start in (T0, T0 + 20 * P):
            self.sound(start, "far")
            self.sound(start + P, "near")
        # The earlier one is put into the records first: the order is that of their time.
        earlier, last = self.store.set_meetings("acme", self.laptop.id, T0, [
            {"start": T0, "end": T0 + 3 * P, "sound": "0" * 16},
            {"start": T0 + 20 * P, "end": T0 + 23 * P, "sound": "0" * 16}])["added"]
        self.maker.tend()
        self.assertEqual((self.state_of(last), self.state_of(earlier)), ("running", "waiting"))
        seen = set()

        def both_ready():
            seen.add((self.state_of(last), self.state_of(earlier)))
            return (self.state_of(last), self.state_of(earlier)) == ("ready", "ready")

        self.until(both_ready)
        self.assertNotIn(("running", "running"), seen)
        self.assertNotIn(("waiting", "running"), seen)

    def test_a_recognizer_that_fails_leaves_the_meeting_failed_and_the_next_is_made(self):
        second, first = self.meeting(T0), self.meeting(T0 + 20 * P)
        self.mode("fails")
        self.maker.tend()
        self.until(lambda: self.state_of(first) == "failed")
        failed = self.store.meeting("acme", first)
        self.assertIn("ended with status 3: the model is not there", failed["reason"])
        self.assertIsNone(self.document(first))
        self.mode("pieces")
        self.until(lambda: self.state_of(second) == "ready")
        # A meeting that failed is not tried again by itself ...
        for _ in range(3):
            self.maker.tend()
        self.assertEqual(self.store.meeting("acme", first), failed)
        self.assertIsNone(self.maker.child)
        # ... only when somebody asks for it, which is what `jobos server transcribe` does.
        self.store.heard.anew("acme", first)
        self.until(lambda: self.state_of(first) == "ready")
        self.assertEqual([turn["text"] for turn in self.document(first)["turns"]],
                         ["Good morning.", "Good morning to you."])

    def test_a_recognizer_that_never_ends_is_ended_and_the_meeting_fails(self):
        identifier = self.meeting(periods=1)
        self.mode("hangs")
        self.maker.tend()
        for tries in (1, 2):
            recognizer = self.called()
            self.assertIn("child", recognizer)
            # A second for every second of the file: five minutes are not over yet.
            with mock.patch.multiple(transcribe, TIMEOUT_FLOOR=0, TIMEOUT_PER_SECOND=1):
                self.maker.tend()
                self.assertEqual(self.state_of(identifier), "running")
            with mock.patch.multiple(transcribe, TIMEOUT_FLOOR=120, TIMEOUT_PER_SECOND=0):
                self.maker.tend()
                self.assertEqual(self.state_of(identifier), "running")
            with mock.patch.multiple(transcribe, TIMEOUT_FLOOR=0, TIMEOUT_PER_SECOND=0):
                self.maker.tend()
            self.assertTrue(self.gone(recognizer), "what the child started ended with it")
            self.assertEqual(self.row()["tries"], tries)
        failed = self.store.meeting("acme", identifier)
        self.assertEqual((failed["state"], failed["reason"]),
                         ("failed", "The transcription took longer than 0 minutes and was "
                                    "ended."))
        self.assertIsNone(self.maker.child)
        self.assertIsNone(self.document(identifier))

    def test_the_time_in_which_the_computer_slept_does_not_count_for_the_limit(self):
        """On Windows the seconds of `time.monotonic` go on meanwhile. What a child was at work
        counts in full, and nothing that was before it does."""
        identifier = self.meeting(periods=1)
        self.mode("hangs")
        now = [1e6]
        stands = mock.Mock(wraps=time, monotonic=lambda: now[0])
        with mock.patch.object(transcribe, "time", stands), mock.patch.multiple(
                transcribe, TIMEOUT_FLOOR=100, TIMEOUT_PER_SECOND=0):
            self.maker.tend()
            for tries, nights in ((1, 0), (2, 3)):
                self.called()
                for _ in range(nights):
                    now[0] += 14 * 3600
                    self.maker.tend()
                    self.assertEqual(self.state_of(identifier), "running")
                looks = 0
                while (self.row() or {}).get("tries", 0) < tries and looks < 100:
                    now[0] += meetings.TICK
                    self.maker.tend()
                    looks += 1
                # The first look at which it has been at work for more than 100 seconds.
                left = 100 - nights * transcribe.LOOK_SECONDS
                self.assertEqual(looks, left // meetings.TICK + 1)
        self.assertEqual(self.state_of(identifier), "failed")

    def test_a_child_that_dies_without_a_word_fails_its_meeting(self):
        identifier = self.meeting(periods=1)
        self.mode("hangs")
        self.maker.tend()
        for tries in (1, 2):
            recognizer = self.called()
            if os.name == "posix":
                os.killpg(self.maker.child.pid, signal.SIGKILL)
            else:
                self.maker.child.kill()
                for pid in (recognizer["pid"], recognizer["child"]):
                    os.kill(pid, signal.SIGTERM)
            self.until(lambda: (self.row() or {"tries": 0})["tries"] == tries)
        self.assertEqual(self.state_of(identifier), "failed")
        reason = self.store.meeting("acme", identifier)["reason"]
        self.assertIn("The transcription ended with status", reason)
        self.assertIn(str(self.maker.output), reason)

    def test_without_an_engine_nothing_is_started_and_the_meeting_waits(self):
        identifier = self.meeting()
        for given in ({"engine": "off"}, {"engine": "command", "command": ["no-such-program"]}):
            self.maker.settings = {"transcribe": given}
            self.maker.tend()
            self.assertIsNone(self.maker.child)
            self.assertEqual(self.state_of(identifier), "waiting")
        self.maker.settings = self.settings
        self.until(lambda: self.state_of(identifier) == "ready")

    def test_what_a_child_made_is_dropped_when_its_file_was_replaced_before_it_was_seen(self):
        identifier = self.meeting()
        self.maker.tend()
        self.assertEqual(self.outcome(), {"ok": True}, "the child heard the file")
        self.sound(T0, "near")          # the same recording, with other bytes
        self.maker.tend()
        self.assertIsNone(self.row(), "of other sound than the file has now")
        self.assertEqual(self.state_of(identifier), "running", "so it is heard anew")
        self.until(lambda: self.state_of(identifier) == "ready")
        self.assertEqual([turn["side"] for turn in self.document(identifier)["turns"]],
                         ["me", "me"])

    def test_what_a_child_made_is_not_kept_when_somebody_asks_anew_in_the_last_moment(self):
        """Between the look at the records and the note in them, a command of another
        process can ask for the meeting. The words are kept only where nobody has since the
        child was started."""
        identifier = self.meeting()
        self.maker.tend()
        self.assertEqual(self.outcome(), {"ok": True})
        # The child writes its outcome and then ends, which takes it a moment longer. Until
        # it has ended it is rightly left to run, and nothing would be noted of it.
        self.maker.child.wait(PATIENCE)
        other = Store(self.store.path)
        self.addCleanup(other.close)
        write = self.store.heard.write

        def late(*given):
            other.heard.anew("acme", identifier)
            return write(*given)

        with mock.patch.object(self.store.heard, "write", late), \
                mock.patch.object(self.maker, "_start") as started:
            self.maker.tend()
        self.assertIsNone(self.row(), "what was made was not asked for any more")
        self.assertEqual(self.state_of(identifier), "running")
        self.assertEqual(started.call_args.args[0]["start"], T0, "and it is due again")

    def test_a_transcript_made_as_a_whole_is_given_only_for_the_input_it_was_made_from(self):
        """An earlier JobOS made it so, and the records keep no words of its files."""
        identifier = self.meeting()
        self.store.mark_meeting("acme", identifier, "ready")
        meeting = self.store.meeting("acme", identifier)
        files.write_json(transcribe.kept(self.archive.root, "acme", identifier)[0],
                         {"input": meeting["sound"], "turns": TURNS})
        self.assertEqual(
            transcribe.published(self.store, self.archive.root, meeting)["turns"], TURNS)
        for other in ({"sound": "1" * 16}, {"state": "failed"}, {"state": "waiting"}):
            self.assertIsNone(
                transcribe.published(self.store, self.archive.root, meeting | other), other)
        answer = transcribe.shown(self.store, self.archive.root, "acme", identifier,
                                  self.settings)
        self.assertEqual((answer["turns"], answer["meeting"]["input"]),
                         (TURNS, meeting["sound"]))
        # The records call ready what was made from other sound: no turns are given for it.
        self.meeting(sound="1" * 16)
        self.store.mark_meeting("acme", identifier, "ready")
        answer = transcribe.shown(self.store, self.archive.root, "acme", identifier,
                                  self.settings)
        self.assertEqual((answer["turns"], answer["meeting"]["transcript"]), ([], "ready"))

    def test_a_recognizer_that_gives_something_else_than_pieces_fails_the_meeting(self):
        identifier = self.meeting()
        self.mode("shape")
        self.maker.tend()
        self.until(lambda: self.state_of(identifier) == "failed")
        self.assertIn("did not give a list of pieces",
                      self.store.meeting("acme", identifier)["reason"])
        self.assertIsNone(self.document(identifier))

    def test_the_child_ends_itself_and_what_it_started_when_the_server_is_gone(self):
        """A server that is killed cannot end its child. The child notices that the other
        end of its input is closed, which is what is left of a server that died."""
        self.meeting()
        self.mode("hangs")
        self.maker.tend()
        recognizer = self.called()
        self.maker.child.stdin.close()
        self.assertTrue(self.gone(recognizer))
        if os.name != "posix":
            os.kill(recognizer["child"], signal.SIGTERM)
        self.until(lambda: self.row() is not None)
        self.assertIn("ended with status", self.row()["reason"])

    def test_a_child_is_ended_when_its_meeting_is_asked_for_again_and_not_when_it_is_gone(self):
        """The words of a file whose meeting is gone stay with the recording."""
        identifier = self.meeting()
        self.mode("hangs")
        self.maker.tend()
        self.called()
        self.store.heard.anew("acme", identifier)
        first = self.maker.child
        self.maker.tend()
        self.assertIsNotNone(first.returncode)
        self.assertEqual(self.state_of(identifier), "running", "and it is begun again")
        self.called()
        second = self.maker.child
        self.store.set_meetings("acme", self.laptop.id, T0, [])     # no longer a meeting
        self.maker.tend()
        self.assertIs(self.maker.child, second)
        self.assertIsNone(second.returncode)
        self.assertEqual(self.store.meetings("acme"), [])
        self.assertEqual(os.listdir(self.archive.root / "jobs" / "acme"), ["recordings"])

    def test_the_child_ends_with_the_server_and_its_meeting_waits_again(self):
        identifier = self.meeting()
        self.mode("hangs")
        self.maker.tend()
        recognizer = self.called()
        child = self.maker.child
        self.maker.end()
        self.assertIsNotNone(child.returncode)
        self.assertTrue(self.gone(recognizer))
        self.assertEqual(self.state_of(identifier), "waiting")
        self.assertIsNone(self.maker.child)
        self.maker.end()        # nothing runs: nothing happens

    def test_a_server_that_starts_takes_up_what_the_one_before_left(self):
        identifier = self.meeting()
        self.store.mark_meeting("acme", identifier, "running")
        left = self.state / "transcribe" / f"{self.laptop.id}-{ring.segment_name('a', T0)}"
        left.mkdir(parents=True)
        (left / "far.wav").write_bytes(b"left over")
        self.maker.begin()
        self.assertEqual(self.state_of(identifier), "waiting")
        self.assertFalse(left.exists())

    def test_the_kept_transcript_of_a_meeting_can_be_forgotten(self):
        identifier = self.meeting()
        self.until(lambda: self.state_of(identifier) == "ready")
        kept = transcribe.kept(self.archive.root, "acme", identifier)
        self.assertTrue(all(path.exists() for path in kept))
        self.maker.forget("acme", identifier)
        self.assertFalse(any(path.exists() for path in kept))
        self.maker.forget("acme", identifier)
        self.assertIsNone(self.document(identifier))


@needs_tools
class WithThePass(MakerCase):
    """The pass that finds meetings and the maker of transcripts, together."""

    def setUp(self):
        super().setUp()
        self.now = T0 + 86400
        self.sizes = {}
        patch = mock.patch.object(meetings, "measure",
                                  lambda path, ffprobe: self.sizes[path.name])
        patch.start()
        self.addCleanup(patch.stop)
        self.watch = meetings.Pass(self.store, self.archive, clock=lambda: self.now,
                                   maker=self.maker)

    def segment(self, period, far=45_000, kind="far"):
        start = T0 + period * P
        name = ring.segment_name("a", start)
        path = self.archive.path("acme", self.laptop.id, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(self.made.name) / f"{kind}.mkv", path)
        self.store.record_segment(self.laptop.id, "acme", name, "a", start, 1000,
                                  hashlib.sha256(path.read_bytes()).hexdigest())
        self.sizes[name] = {"far": far, "near": 45_000, "seconds": 300.0}

    def test_a_late_segment_has_the_transcript_made_again_with_it(self):
        for period in range(12):
            if period != 6:
                self.segment(period, far=600_000 if period in (4, 5) else 45_000)
        [identifier] = self.watch.once()["added"]
        self.until(lambda: self.state_of(identifier) == "ready")
        before = self.document(identifier)
        self.assertEqual(before["meeting"]["end"], T0 + 6 * P, "the next period is missing")
        self.now += 3600
        self.segment(6, far=600_000, kind="near")
        self.assertEqual(self.watch.once()["changed"], [identifier])
        self.assertIsNone(self.document(identifier), "the old transcript is not kept")
        self.until(lambda: self.state_of(identifier) == "ready")
        self.assertEqual(self.document(identifier)["meeting"]["end"], T0 + 8 * P)

    def test_a_segment_delivered_again_has_the_transcript_made_from_the_new_file(self):
        for period in range(12):
            self.segment(period, far=600_000 if period in (4, 5) else 45_000)
        [identifier] = self.watch.once()["added"]
        self.until(lambda: self.state_of(identifier) == "ready")
        before = self.document(identifier)["input"]
        self.assertEqual(before, self.store.meeting("acme", identifier)["sound"])
        self.now += 3600
        self.segment(5, far=600_000, kind="near")       # the same period, other bytes
        self.assertEqual(self.watch.once()["changed"], [identifier])
        self.assertIsNone(self.document(identifier))
        self.until(lambda: self.state_of(identifier) == "ready")
        after = self.document(identifier)["input"]
        self.assertNotEqual(after, before)
        self.assertEqual(after, self.store.meeting("acme", identifier)["sound"])

    def test_a_meeting_extended_at_its_start_while_a_file_of_it_is_heard(self):
        """The meeting gets another start. What the child hears is a file of it all the
        same."""
        for period in range(12):
            if period != 4:
                self.segment(period, far=600_000 if period in (5, 6) else 45_000)
        [old] = self.watch.once()["added"]
        self.mode("waits")
        self.maker.tend()
        self.called()
        child = self.maker.child
        self.assertEqual(self.state_of(old), "running")
        self.now += 3600
        self.segment(4, far=600_000)
        done = self.watch.once()
        self.assertEqual((done["added"], done["changed"], done["removed"]), ([], [old], []))
        self.maker.tend()
        self.assertIs(self.maker.child, child)
        self.assertEqual((child.returncode, self.state_of(old)), (None, "running"))
        self.mode("pieces")
        self.until(lambda: self.state_of(old) == "ready")
        meeting, document = self.store.meeting("acme", old), self.document(old)
        self.assertEqual((document["meeting"]["id"], document["meeting"]["start"],
                          document["input"]), (old, T0 + 3 * P, meeting["sound"]))
        self.assertEqual([m["id"] for m in self.store.meetings("acme")], [old])

    def test_two_meetings_joined_while_the_transcript_of_one_is_made(self):
        for period in range(12):
            if period != 4:
                self.segment(period, far=600_000 if period in (2, 3, 6, 7) else 45_000)
        first, second = self.watch.once()["added"]
        before = self.store.meeting("acme", first)["sound"]
        self.mode("waits")
        self.maker.tend()
        self.called()
        child = self.maker.child
        self.assertEqual((self.state_of(first), self.state_of(second)), ("waiting", "running"))
        self.now += 3600
        self.segment(4, far=600_000)
        done = self.watch.once()
        self.assertEqual((done["changed"], done["removed"]), ([first], [second]))
        self.maker.tend()
        self.assertIs(self.maker.child, child)
        self.assertEqual(self.state_of(first), "running", "the file is one of its own now")
        self.mode("pieces")
        self.until(lambda: self.state_of(first) == "ready")
        joined, document = self.store.meeting("acme", first), self.document(first)
        self.assertNotEqual(joined["sound"], before)
        self.assertEqual((document["meeting"]["end"], document["input"]),
                         (T0 + 9 * P, joined["sound"]))
        self.assertIsNone(self.document(second))
        self.assertEqual([m["id"] for m in self.store.meetings("acme")], [first])

    def test_a_meeting_that_is_no_longer_one_loses_its_transcript(self):
        for period in range(12):
            if period != 6:
                self.segment(period, far=600_000 if period in (4, 5, 8, 9) else 45_000)
        first, second = self.watch.once()["added"]
        self.until(lambda: (self.state_of(first), self.state_of(second)) == ("ready", "ready"))
        self.now += 3600
        self.segment(6, far=600_000)
        done = self.watch.once()
        self.assertEqual((done["changed"], done["removed"]), ([first], [second]))
        self.assertIsNone(self.document(second))

    def test_a_fault_in_making_transcripts_does_not_end_the_passes(self):
        looks = []

        def failing():
            looks.append(time.monotonic())
            raise RuntimeError("a fault")

        self.maker.tend = failing
        stop = threading.Event()
        thread = threading.Thread(target=self.watch.run, args=(stop,),
                                  kwargs={"every": 3600, "tick": 0.01})
        with self.assertLogs("jobos.server", "ERROR") as logged:
            thread.start()
            deadline = time.monotonic() + 10
            while len(looks) < 3 and time.monotonic() < deadline:
                time.sleep(0.01)
            stop.set()
            thread.join(30)
        self.assertFalse(thread.is_alive())
        self.assertGreaterEqual(len(looks), 3, "the pass went on after the fault")
        self.assertIn("making transcripts failed: a fault", logged.output[0])

    def test_the_pass_tends_the_maker_between_its_rounds_and_ends_it_with_itself(self):
        for period in range(12):
            self.segment(period, far=600_000 if period in (4, 5) else 45_000)
        self.mode("hangs")
        left = self.state / "transcribe" / "left-by-an-earlier-server"
        left.mkdir(parents=True)
        stop = threading.Event()
        thread = threading.Thread(target=self.watch.run, args=(stop,),
                                  kwargs={"every": 3600, "tick": 0.05})
        thread.start()
        try:
            recognizer = self.called()
            self.assertFalse(left.exists())
            [meeting] = self.store.meetings("acme")
            self.assertEqual(meeting["state"], "running")
        finally:
            stop.set()
            thread.join(30)
        self.assertFalse(thread.is_alive())
        self.assertTrue(self.gone(recognizer))
        self.assertEqual(self.state_of(meeting["id"]), "waiting")


class Child(unittest.TestCase):
    """The program that the server starts for one transcript, called in this process."""

    def as_child(self, lowering=None):
        with mock.patch.object(transcribe.os, "setpriority", create=True,
                               side_effect=lowering) as lowered, \
                mock.patch.object(transcribe.os, "PRIO_PROCESS", 0, create=True), \
                mock.patch.object(transcribe.os, "nice", create=True) as stepped, \
                mock.patch.object(transcribe, "_end_with_server"), \
                mock.patch.object(transcribe, "main", return_value=7):
            code = transcribe._as_child()
        return code, lowered, stepped

    def test_it_takes_the_lowest_priority_whatever_the_servers_own_is(self):
        """A step of 19 below the server's own priority reaches the lowest only from the
        usual one. The child of a server that runs above it stayed above the lowest."""
        code, lowered, stepped = self.as_child()
        self.assertEqual(code, 7)
        lowered.assert_called_once_with(0, 0, 19)
        stepped.assert_not_called()

    def test_a_priority_that_the_system_does_not_give_is_no_reason_to_make_no_transcript(self):
        code, lowered, _ = self.as_child(lowering=PermissionError("not permitted"))
        self.assertEqual(code, 7)
        lowered.assert_called_once()


class OnWindows(MakerCase):
    """What can be seen of Windows from any system: how the child is started and ended
    there. A real child is neither started nor ended."""

    def test_the_child_has_a_process_group_of_its_own_and_is_ended_with_all_it_started(self):
        self.store.record_segment(self.laptop.id, "acme", ring.segment_name("a", T0), "a", T0,
                                  1000, "0" * 64)
        identifier = self.store.set_meetings("acme", self.laptop.id, T0, [
            {"start": T0, "end": T0 + 3 * P, "sound": "0" * 16}])["added"][0]
        child = mock.Mock(pid=4242, returncode=None)
        child.poll.return_value = None
        with mock.patch.object(transcribe, "WINDOWS", True), \
                mock.patch.object(transcribe.subprocess, "Popen", return_value=child) as start, \
                mock.patch.object(transcribe.subprocess, "run") as ran:
            self.maker.tend()
            self.assertEqual(self.state_of(identifier), "running")
            given = start.call_args.kwargs
            self.assertEqual(given["creationflags"] & transcribe.NEW_GROUP, transcribe.NEW_GROUP)
            self.assertTrue(given["creationflags"] & 0x08000000, "the child opens no window")
            self.assertNotIn("start_new_session", given)
            self.maker.end()
            self.assertEqual(ran.call_args.args[0], [
                transcribe.programs.of_windows("taskkill"), "/PID", "4242", "/T", "/F"])
            child.kill.assert_called_once_with()
        self.assertEqual(self.state_of(identifier), "waiting")
        self.assertIsNone(self.maker.child)


class Home(unittest.TestCase):
    """A server's directories in a temporary place, with a job, a computer and a meeting."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())
        self.store = Store(run.store_path(self.dirs))
        self.addCleanup(self.store.close)
        self.store.add_job("acme", "Acme Ltd")
        self.laptop, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        self.configure(engine="command", command=[sys.executable])
        done = self.store.set_meetings("acme", self.laptop.id, T0, [
            {"start": T0, "end": T0 + 3 * P, "sound": "0" * 16}])
        self.meeting = done["added"][0]

    def configure(self, **given):
        self.settings = {"transcribe": given}
        files.write_json(self.dirs.config / "server.json", self.settings)

    def ready(self):
        document = {"meeting": {"id": self.meeting, "job": "acme", "client": self.laptop.id,
                                "start": T0, "end": T0 + 3 * P},
                    "engine": "command", "model": None, "language": "en", "made_at": T0 + 9999,
                    "input": "0" * 16, "turns": TURNS}
        files.write_json(transcribe.kept(self.dirs.data, "acme", self.meeting)[0], document)
        self.store.mark_meeting("acme", self.meeting, "ready")
        return document

    def run_command(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(words))
        return code, out.getvalue(), err.getvalue()


class Commands(Home):
    def test_a_transcript_is_printed_one_line_for_each_turn(self):
        document = self.ready()
        code, out, err = self.run_command("server", "transcript", "acme", self.meeting)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines(), [
            f"{local(T0 + 1)}  them  Good morning.",
            f"{local(T0 + P + 1)}  me    Good morning to you."])
        code, out, _ = self.run_command("server", "transcript", "acme", self.meeting, "--json")
        document["meeting"] |= {"began": T0 + 1, "ended": T0 + P + 3}
        self.assertEqual((code, json.loads(out)), (0, document))

    def test_a_meeting_in_which_nothing_was_made_out_says_so(self):
        document = self.ready()
        document["turns"] = []
        files.write_json(transcribe.kept(self.dirs.data, "acme", self.meeting)[0], document)
        code, out, _ = self.run_command("server", "transcript", "acme", self.meeting)
        self.assertEqual((code, out.strip()),
                         (0, "Nothing was said that the recognizer made out."))

    def test_a_transcript_that_is_not_there_is_said_with_where_it_stands(self):
        def refused():
            code, out, err = self.run_command("server", "transcript", "acme", self.meeting)
            self.assertEqual((code, out), (1, ""))
            self.assertTrue(err.startswith(f"jobos: the meeting {self.meeting} "), err)
            self.assertEqual(len(err.strip().splitlines()), 1)
            return err

        # A transcript was made once, and the meeting changed: what is kept is not its.
        self.ready()
        self.store.mark_meeting("acme", self.meeting, "waiting")
        self.assertIn("waits for its transcript", refused())
        self.assertIn("jobos server run", refused())
        self.store.mark_meeting("acme", self.meeting, "running")
        self.assertIn("is being made", refused())
        self.store.mark_meeting("acme", self.meeting, "failed", "The recognizer said no.")
        said = refused()
        self.assertIn("has no transcript: The recognizer said no.", said)
        self.assertIn(f"jobos server transcribe acme {self.meeting}", said)
        self.store.mark_meeting("acme", self.meeting, "waiting")
        self.configure(engine="off")
        self.assertIn("has no transcript: Speech recognition is turned off", refused())
        # Ready by the records, and the file is gone.
        self.configure(engine="command", command=[sys.executable])
        self.store.mark_meeting("acme", self.meeting, "ready")
        transcribe.kept(self.dirs.data, "acme", self.meeting)[0].unlink()
        self.assertIn(f"jobos server transcribe acme {self.meeting}", refused())

    def test_the_list_says_what_is_missing_where_no_transcript_can_be_made(self):
        self.configure(engine="off")
        _, out, _ = self.run_command("server", "meetings", "acme")
        self.assertIn("no transcript: Speech recognition is turned off", out)
        self.assertNotIn("Try again", out)
        _, out, _ = self.run_command("server", "meetings", "acme", "--json")
        [listed] = json.loads(out)
        self.assertEqual(listed["transcript"], "unavailable")
        self.assertIn("turned off", listed["reason"])
        with mock.patch.object(engines, "_importable", lambda name: False), \
                mock.patch.object(engines, "_source", lambda: "git+https://example.com/jobos"):
            self.configure()
            _, out, _ = self.run_command("server", "meetings", "acme")
        self.assertIn("no transcript: No speech recognition is installed", out)
        self.assertIn("uv tool install --python 3.13 --with faster-whisper "
                      "git+https://example.com/jobos", out)
        # A transcript that was made before recognition went away is still there.
        self.ready()
        _, out, _ = self.run_command("server", "meetings", "acme")
        self.assertIn("transcript ready", out)

    def test_transcribe_has_a_transcript_made_again(self):
        self.ready()
        for state in ("ready", "failed", "running"):
            self.store.mark_meeting("acme", self.meeting, state, "It failed." if state ==
                                    "failed" else None)
            code, out, err = self.run_command("server", "transcribe", "acme", self.meeting)
            self.assertEqual((code, err), (0, ""), state)
            self.assertIn(self.meeting, out)
            self.assertIn("jobos server run", out, "the server is not running")
            again = self.store.meeting("acme", self.meeting)
            self.assertEqual((again["state"], again["reason"]), ("waiting", None))
        files.write_json(self.dirs.state / "server.json", {"pid": os.getpid()})
        code, out, _ = self.run_command("server", "transcribe", "acme", self.meeting)
        self.assertEqual(code, 0)
        self.assertNotIn("jobos server run", out)
        self.assertIn("jobos server meetings acme", out)

    def test_transcribe_without_an_engine_says_what_is_missing_and_changes_nothing(self):
        self.store.mark_meeting("acme", self.meeting, "failed", "It failed.")
        failed = self.store.meeting("acme", self.meeting)
        self.configure(engine="command", command=["no-such-recognizer"])
        code, out, err = self.run_command("server", "transcribe", "acme", self.meeting)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("no-such-recognizer", err)
        self.assertEqual(self.store.meeting("acme", self.meeting), failed)

    def test_a_job_or_a_meeting_that_does_not_exist_is_one_line_and_a_failure(self):
        for words in (("server", "transcript", "nowhere", self.meeting),
                      ("server", "transcript", "acme", "20260314T1015-none"),
                      ("server", "transcribe", "nowhere", self.meeting),
                      ("server", "transcribe", "acme", "20260314T1015-none")):
            code, out, err = self.run_command(*words)
            self.assertEqual((code, out), (1, ""), words)
            self.assertTrue(err.startswith("jobos: "), err)
            self.assertEqual(len(err.strip().splitlines()), 1, err)
            self.assertIn("nowhere" if words[2] == "nowhere" else "20260314T1015-none", err)

    def test_the_settings_of_transcripts_are_documented_where_the_others_are(self):
        for key in ("transcribe", "engine", "model", "language", "words", "command",
                    "faster-whisper", "off"):
            self.assertIn(f"`{key}`", run.settings.__doc__)
        self.assertEqual(run.settings(self.dirs), self.settings)


class OwnerAddresses(Home):
    def setUp(self):
        super().setUp()
        self.service = Service(self.store, Archive(self.dirs.data), "owner")
        self.service.settings = self.settings
        self.server = make_server(self.service)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def get(self, path):
        connection = http.client.HTTPConnection(*self.server.server_address[:2], timeout=30)
        self.addCleanup(connection.close)
        connection.request("GET", path, headers={"Authorization": "Bearer owner"})
        response = connection.getresponse()
        return response.status, json.loads(response.read())

    def test_the_owner_gets_a_meeting_with_its_turns(self):
        document = self.ready()
        kept, _ = transcribe.kept(self.dirs.data, "acme", self.meeting)
        status, answer = self.get(f"/v1/owner/jobs/acme/meetings/{self.meeting}")
        self.assertEqual(status, 200)
        self.assertEqual(answer, {
            "meeting": {"id": self.meeting, "client": self.laptop.id, "start": T0,
                        "end": T0 + 3 * P, "began": T0 + 1, "ended": T0 + P + 3,
                        "until": T0 + P, "minutes": 5, "long": False, "transcript": "ready",
                        "reason": None, "input": "0" * 16,
                        "wording": hashlib.sha256(kept.read_bytes()).hexdigest(),
                        "record": "none", "note": None, "statements": "none", "to_read": False},
            "engine": "command", "model": None, "language": "en",
            "made_at": document["made_at"], "turns": TURNS, "missing": []})

    def test_a_meeting_without_a_transcript_has_no_turns_and_says_where_it_stands(self):
        address = f"/v1/owner/jobs/acme/meetings/{self.meeting}"
        status, answer = self.get(address)
        self.assertEqual((status, answer["turns"], answer["engine"]), (200, [], None))
        self.assertEqual((answer["meeting"]["transcript"], answer["meeting"]["reason"]),
                         ("waiting", None))
        # What is kept of an earlier transcript is not given for a meeting that failed since.
        self.ready()
        self.store.mark_meeting("acme", self.meeting, "failed", "The recognizer said no.")
        _, answer = self.get(address)
        self.assertEqual((answer["meeting"]["transcript"], answer["meeting"]["reason"],
                          answer["turns"]), ("failed", "The recognizer said no.", []))
        # Ready by the records, and the file is gone: no turns, and no fault of the server.
        self.store.mark_meeting("acme", self.meeting, "ready")
        transcribe.kept(self.dirs.data, "acme", self.meeting)[0].unlink()
        status, answer = self.get(address)
        self.assertEqual((status, answer["turns"]), (200, []))

    def test_where_no_transcript_can_be_made_the_owner_is_told_what_is_missing(self):
        self.service.settings = {"transcribe": {"engine": "off"}}
        for address in ("/v1/owner/jobs/acme/meetings",
                        f"/v1/owner/jobs/acme/meetings/{self.meeting}"):
            _, answer = self.get(address)
            meeting = answer["meetings"][0] if "meetings" in answer else answer["meeting"]
            self.assertEqual(meeting["transcript"], "unavailable")
            self.assertIn("turned off", meeting["reason"])

    def test_a_job_or_a_meeting_that_does_not_exist_is_refused(self):
        self.store.add_job("globex")
        other, _ = self.store.pair(self.store.invite("globex"), "other", "windows")
        theirs = self.store.set_meetings("globex", other.id, T0, [
            {"start": T0, "end": T0 + 3 * P, "sound": "0" * 16}])["added"][0]
        for path, expected in (
                (f"/v1/owner/jobs/nowhere/meetings/{self.meeting}", (404, "no_job")),
                ("/v1/owner/jobs/acme/meetings/20260314T1015-none", (404, "no_meeting")),
                (f"/v1/owner/jobs/acme/meetings/{theirs}", (404, "no_meeting")),
                (f"/v1/owner/jobs/acme/meetings/{self.meeting}/more", (404, "not_found"))):
            status, answer = self.get(path)
            self.assertEqual((status, answer["error"]), expected, path)
            self.assertTrue(answer["message"])


class ServingWithoutAnEngine(Home):
    def test_the_running_server_says_what_its_own_settings_lack(self):
        self.configure(engine="off")
        stop, ready = threading.Event(), threading.Event()
        thread = threading.Thread(target=run.serve, args=(self.dirs,), kwargs={
            "listen": "127.0.0.1:0", "stop": stop, "ready": ready})
        thread.start()
        try:
            self.assertTrue(ready.wait(10))
            running = json.loads((self.dirs.state / "server.json").read_text())
            connection = http.client.HTTPConnection("127.0.0.1", running["port"], timeout=30)
            self.addCleanup(connection.close)
            connection.request("GET", "/v1/owner/jobs/acme/meetings", headers={
                "Authorization": f"Bearer {run.owner_token(self.dirs)}"})
            [meeting] = json.loads(connection.getresponse().read())["meetings"]
        finally:
            stop.set()
            thread.join(30)
        self.assertEqual(meeting["transcript"], "unavailable")
        self.assertIn("turned off", meeting["reason"])
        self.assertEqual(self.store.meeting("acme", self.meeting)["state"], "waiting")


@needs_tools
class Serving(MakerCase):
    """The running server from the sound to the transcript, with the stand-in recognizer."""

    def test_the_server_finds_a_meeting_and_makes_its_transcript(self):
        home = self.tmp / "home"
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(home)}):
            dirs = paths.prepare(paths.dirs())
        files.write_json(dirs.config / "server.json", self.settings)
        store = Store(run.store_path(dirs))
        self.addCleanup(store.close)
        store.add_job("acme")
        laptop, _ = store.pair(store.invite("acme"), "laptop", "linux")
        sizes = {}
        for period in range(12):
            start = T0 + period * P
            name = ring.segment_name("a", start)
            path = Archive(dirs.data).path("acme", laptop.id, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            kind = {4: "far", 5: "near"}.get(period, "none")
            shutil.copyfile(Path(self.made.name) / f"{kind}.mkv", path)
            store.record_segment(laptop.id, "acme", name, "a", start, 1000,
                                 hashlib.sha256(path.read_bytes()).hexdigest())
            sizes[name] = {"far": 600_000 if period in (4, 5) else 45_000, "near": 45_000,
                           "seconds": 300.0}
        stop, ready = threading.Event(), threading.Event()
        with mock.patch.object(meetings, "measure", lambda path, ffprobe: sizes[path.name]), \
                mock.patch.object(meetings, "TICK", 0.05):
            thread = threading.Thread(target=run.serve, args=(dirs,), kwargs={
                "listen": "127.0.0.1:0", "stop": stop, "ready": ready})
            thread.start()
            try:
                self.assertTrue(ready.wait(10))
                deadline = time.monotonic() + PATIENCE
                while time.monotonic() < deadline and not any(
                        meeting["state"] in ("ready", "failed")
                        for meeting in store.meetings("acme")):
                    time.sleep(0.05)
                [meeting] = store.meetings("acme")
                self.assertEqual((meeting["state"], meeting["reason"]), ("ready", None))
                running = json.loads((dirs.state / "server.json").read_text())
                connection = http.client.HTTPConnection("127.0.0.1", running["port"], timeout=30)
                self.addCleanup(connection.close)
                connection.request("GET", f"/v1/owner/jobs/acme/meetings/{meeting['id']}",
                                   headers={"Authorization": f"Bearer {run.owner_token(dirs)}"})
                answer = json.loads(connection.getresponse().read())
            finally:
                stop.set()
                thread.join(30)
        self.assertFalse(thread.is_alive())
        self.assertEqual([(turn["side"], turn["text"], turn["start"])
                          for turn in answer["turns"]],
                         [("them", "Good morning.", T0 + 4 * P + 1.0),
                          ("me", "Good morning to you.", T0 + 5 * P + 1.0)])
        self.assertEqual(answer["meeting"]["transcript"], "ready")
        self.assertTrue(transcribe.kept(dirs.data, "acme", meeting["id"])[1].is_file())


if __name__ == "__main__":
    unittest.main()
