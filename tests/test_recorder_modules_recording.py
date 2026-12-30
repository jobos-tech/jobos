"""A recorder that records with the capture module of a package: what it asks of the module and
in which order, what it writes into its status of it, and two streams of sound of which one
comes from a program that the module runs itself.
"""

import array
import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, ring
from jobos.client import describe
from jobos.client.recorder import macos, shared, windows
from jobos.client.recorder import supervisor as S
from tests import test_client_describe as described
from tests import test_recorder_modules as packaged
from tests import test_recorder_supervisor as recorders

SOURCES = '''"""Stand-ins for capture modules that note what they are asked, in the order of the
asking."""
from jobos.client.recorder import shared


class Fed(shared.Capture):
    """A camera with a feeder for each writer."""

    kind = "stand-in"
    profile = "camera"
    sentences = {"no_light": "The recorder runs. The camera sees no light, so nothing is recorded.",
                 "locked": "A sentence for a word of JobOS."}

    def __init__(self, cfg, writers, die_with_parent):
        self.asked, self.lacks = ["made"], "recording"
        super().__init__(cfg, writers, die_with_parent)

    def login(self):
        self.asked.append("login")
        return True, False

    def ready(self):
        self.asked.append("ready")
        return self.lacks

    def screen(self):
        self.asked.append("screen")
        return "camera 1"

    def signal(self, desktop_signal):
        self.asked.append("signal")
        return super().signal(desktop_signal)

    def set_environment(self, env):
        self.asked.append("set_environment")
        env["CAMERA"] = "1"

    def video_arguments(self):
        self.asked.append("video_arguments")
        return "fake264", ["-f", "rawvideo", "-i", "-", "-c:v", "fake264"]

    def audio_inputs(self):
        self.asked.append("audio_inputs")
        return super().audio_inputs()

    def feeder_command(self, writer):
        self.asked.append(f"feeder_command {writer}")
        return ["feeder", writer]

    def feeder_exit(self, code, writer):
        self.asked.append(f"feeder_exit {code} {writer}")

    def report(self, segments):
        self.asked.append("report")
        return super().report(segments)

    def write_status(self, report):
        self.asked.append("write_status")
        super().write_status(report)

    def close(self):
        self.asked.append("close")


class ByFfmpeg(Fed):
    """A camera that ffmpeg reads by itself."""

    def video_arguments(self):
        self.asked.append("video_arguments")
        return "fake264", ["-f", "camera", "-i", "1", "-c:v", "fake264"]

    def feeder_command(self, writer):
        self.asked.append(f"feeder_command {writer}")
        return None


class Renamed(Fed):
    """A module whose object states something else than its class."""

    def __init__(self, cfg, writers, die_with_parent):
        super().__init__(cfg, writers, die_with_parent)
        self.profile, self.sentences = "My Camera", {"no_light": 7}


class Least(shared.Capture):
    """What a module has to have, and nothing else."""

    def login(self):
        return True, False

    def screen(self):
        return "the least"

    def video_arguments(self):
        return "fake264", ["-f", "rawvideo", "-i", "-", "-c:v", "fake264"]

    def feeder_command(self, writer):
        return ["feeder", writer]


class Bare(shared.Capture):
    pass


class HalfBare(Least):
    screen = shared.Capture.screen


class Loud(Least):
    profile = "My Camera"


class Long(Least):
    profile = "c" * 33


class JustShort(Least):
    profile = "a-camera-of-2026-with-32-letters"


class Wordless(Least):
    profile = ""


class Asked(Least):
    @property
    def profile(self):
        return "camera"


class Listed(Least):
    sentences = ["no_light"]


class Numbered(Least):
    sentences = {"no_light": 7}
'''

ENTRIES = {name.lower(): f"stand_in_sources:{name}" for name in (
    "Fed", "ByFfmpeg", "Renamed", "Least", "Bare", "HalfBare", "Loud", "Long", "JustShort",
    "Wordless", "Asked", "Listed", "Numbered")}

NO_LIGHT = "The recorder runs. The camera sees no light, so nothing is recorded."


class Case(packaged.Case):
    launcher = recorders.CaptureSeam.launcher

    def setUp(self):
        super().setUp()
        self.packages.add(entries=ENTRIES, modules={"stand_in_sources": SOURCES})
        Path(self.cfg["bound_path"]).touch()
        self.cfg.update(capture="fed", signal_poll_seconds=0.25)
        # One look at the clock between two passes.
        self.enterContext(mock.patch.object(S, "PASS_SECONDS", 0.25))
        # The recorder's clock stands still, so that no period ends between two passes. A writer
        # opens a new file when the clock has passed a period's boundary, which starts its
        # programs anew, and these tests count what is asked and started over several passes.
        self.enterContext(mock.patch.object(S, "now", recorders.Held(S.now()).now))

    def run_passes(self, made, *steps):
        """The recorder from its first pass to its end, with one of `steps` between two passes.
        Returns the status that it leaves."""
        steps = list(steps)

        def between(_seconds):
            if steps:
                steps.pop(0)()
            else:
                made.stop_flag = True

        saved = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT)}
        try:
            with mock.patch.object(S.time, "sleep", side_effect=between):
                self.assertEqual(made.run(), 0)
        finally:
            for number, handler in saved.items():
                signal.signal(number, handler)
        return json.loads(Path(self.cfg["status_path"]).read_text(encoding="utf-8"))


class Asking(Case):
    """The recorder asks the module of a package what it asks a built-in one, in the same
    order."""

    START = ["video_arguments", "feeder_command video", "set_environment", "set_environment",
             "audio_inputs", "feeder_command audio", "set_environment", "set_environment"]
    END = ["close", "report", "write_status"]

    def recorded(self, capture, *steps, **settings):
        """What was asked of the module, and the programs that were started."""
        children = self.launcher()
        built_in = types.SimpleNamespace(Capture=None)
        if capture == "auto":
            built_in.Capture = packaged.M.load(self.cfg)
        with mock.patch.object(S, "capture_module", return_value=built_in):
            made = self.new_ring(**{"capture": capture, **settings})
        status = self.run_passes(made, *[lambda step=step: step(made, children)
                                         for step in steps])
        made.lock.close()
        return made.capture.asked, [child.args[0] for child in children], status

    def test_one_pass_from_the_making_to_the_end(self):
        asked, started, _status = self.recorded("fed")
        self.assertEqual(asked, ["made", "signal", "login", "ready", "screen", *self.START,
                                 "report", "write_status", *self.END])
        self.assertEqual(started, ["feeder", "ffmpeg", "feeder", "ffmpeg"])

    def test_a_built_in_module_is_asked_the_same_in_the_same_order(self):
        def feeder_ends(_made, children):
            children[0].poll.return_value = 3

        def light_goes(made, _children):
            made.capture.lacks = "no_light"

        def light_is_back(made, _children):
            made.capture.lacks = "recording"

        steps = feeder_ends, light_goes, light_is_back
        asked, started, status = self.recorded("fed", *steps)
        self.assertIn("feeder_exit 3 video", asked)
        self.assertEqual(len(started), 10, "a pair replaced, and both started anew")
        asked_of_built_in, started_too, status_too = self.recorded("auto", *steps)
        self.assertEqual((asked, started), (asked_of_built_in, started_too))
        # What the status says of the module is the same as well. The rest are moments.
        for key in ("profile", "sentences", "signal", "display"):
            self.assertEqual(status[key], status_too[key], key)
        self.assertEqual(set(status), set(status_too))

    def test_a_source_that_ffmpeg_reads_itself_gets_no_feeder(self):
        """The writers are two ffmpeg processes. The X display, which the recorder watches
        where it grabs one, is not looked at, also where the settings happen to name one: the
        stand-in for that look fails the test."""
        def half_a_minute_later(made, _children):
            for writer in made.writers:
                writer.started_at -= 31

        asked, started, status = self.recorded("byffmpeg", half_a_minute_later, display=":7")
        self.assertEqual(asked[:5], ["made", "signal", "login", "ready", "screen"])
        self.assertEqual(asked[5:11], ["video_arguments", "feeder_command video",
                                       "set_environment", "audio_inputs", "feeder_command audio",
                                       "set_environment"])
        self.assertEqual(started, ["ffmpeg", "ffmpeg"])
        self.assertEqual(status["signal"], "camera 1")

    def test_what_a_module_need_not_have_is_there(self):
        """A module with the four methods that have no default records, and its feeder may end
        as it likes."""
        def feeder_ends(made, _children):
            made.writers[0].feeder.poll.return_value = 3

        children = self.launcher()
        made = self.new_ring(capture="least")
        status = self.run_passes(made, lambda: feeder_ends(made, children))
        self.assertEqual(len(children), 6)
        self.assertEqual((status["profile"], status["capture"]["gate"]), ("desktop", "recording"))
        self.assertNotIn("sentences", status)


class Told(Case):
    """What the status file says of the module."""

    def settings(self, **more):
        path = Path(self.home, "config", "recorder.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(more), encoding="utf-8")
        with mock.patch.dict(os.environ, {"JOBOS_HOME": self.home}):
            return S.load_config(path)

    def test_the_kind_of_source_is_the_modules_word_whatever_the_settings_say(self):
        self.launcher()
        cfg = self.settings(capture="fed", profile="another")
        self.assertEqual(cfg["profile"], "desktop", "until the module is chosen")
        made = self.new_ring(**cfg)
        self.assertEqual(made.cfg["profile"], "camera")
        self.assertEqual(made.capture.cfg["profile"], "camera")
        self.assertEqual(self.run_passes(made)["profile"], "camera")

    def test_the_status_holds_the_modules_report_and_its_sentences(self):
        self.launcher()
        status = self.run_passes(self.new_ring())
        report = status["capture"]
        self.assertEqual((report["session_type"], report["gate"], report["seat"]),
                         ("stand-in", "recording", True))
        self.assertEqual(status["sentences"], {"no_light": NO_LIGHT,
                                               "locked": "A sentence for a word of JobOS."})
        self.assertEqual(json.loads(Path(self.cfg["state_dir"], "capture.json").read_text(
            encoding="utf-8"))["gate"], "recording")

    def test_the_kind_and_the_sentences_are_the_ones_whose_form_was_checked(self):
        """The class is looked at before the start. What its object states instead is not."""
        self.launcher()
        self.assertIsNone(self.reason("renamed"))
        status = self.run_passes(self.new_ring(capture="renamed"))
        self.assertEqual((status["profile"], status["sentences"]["no_light"]),
                         ("camera", NO_LIGHT))

    def test_the_status_of_a_built_in_module_is_what_it_was(self):
        """The modules of macOS and Windows derive from the base class, and the one of Linux
        has the same methods without it. None of them states a kind of source of its own."""
        for built_in in (macos.Capture, windows.Capture, shared.Capture):
            self.assertEqual((built_in.profile, built_in.sentences), (S.PROFILE, {}))
        made = self.capturing_ring()
        self.assertFalse(hasattr(made.capture, "profile"))
        status = made.status([{}, {}])
        self.assertEqual(status["profile"], "desktop")
        self.assertNotIn("sentences", status)
        named = self.new_ring(capture="none", root=os.path.join(self.tmp, "other"),
                              display=":7").status([{}, {}])
        self.assertEqual((named["profile"], set(status) ^ set(named)), ("desktop", set()))
        # Without a module the recorder says the word for the gate itself, and nothing else there.
        self.assertEqual(sorted(named["capture"]), ["gate"])

    def said(self, gate):
        """What `jobos client status` says of a recorder that runs with this gate."""
        made = self.new_ring(**self.settings(capture="fed"))
        self.addCleanup(made.lock.close)
        made.capture.gate = gate
        made.write_status(made.status([{"state": "no_signal"}] * 2))
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"JOBOS_HOME": self.home}), \
                contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["client", "status"]), 0)
        made.lock.close()
        return [line for line in out.getvalue().splitlines() if line.startswith("The recorder")]

    def test_the_status_command_says_a_word_of_the_modules_own_with_its_sentence(self):
        self.assertEqual(self.said("no_light"), [NO_LIGHT])
        self.assertEqual(self.said("no_film"), ["The recorder runs and records nothing "
                                                "(no_film)."], "a word without a sentence")
        self.assertEqual(self.said("locked"), ["The recorder runs. The screen is locked, so "
                                               "nothing is recorded."], "a word that JobOS knows")


class Sentences(unittest.TestCase):
    """`describe.lines` with what a status holds of a module's sentences."""

    def said(self, gate, sentences):
        status = described.status(gate, video="no_signal", audio="no_signal")
        return describe.lines(dict(status, sentences=sentences), described.NOW, "linux")

    def test_a_word_that_jobos_knows_keeps_its_own_sentence(self):
        for gate in (*describe._NOT_RECORDING, "consent_needed", "recording"):
            with self.subTest(gate):
                self.assertEqual(self.said(gate, {gate: "Another sentence."}),
                                 self.said(gate, None))

    def test_a_status_that_holds_no_text_for_the_word_reads_as_one_without_it(self):
        for held in (None, [], "no_light", {"no_light": 7}, {"no_light": ""}, {"other": NO_LIGHT}):
            with self.subTest(held):
                self.assertEqual(self.said("no_light", held),
                                 ["The recorder runs and records nothing (no_light)."])
        self.assertEqual(self.said("no_light", {"no_light": NO_LIGHT}), [NO_LIGHT])


class Form(Case):
    """What a class lacks or has in another form is said before anything is started."""

    def test_a_module_that_lacks_a_method_without_a_default(self):
        who = f"of the package {packaged.PACKAGE} 1.0 lacks"
        self.assertEqual(self.reason("bare"), (
            f"The capture module bare {who} the method `login`, the method `screen`, the method "
            "`video_arguments` and the method `feeder_command`, which every capture module has"))
        self.assertEqual(self.reason("halfbare"), f"The capture module halfbare {who} the method "
                                                  "`screen`, which every capture module has")
        with self.assertRaises(packaged.M.Unusable):
            self.new_ring(capture="bare")
        self.assertFalse(Path(self.cfg["status_path"]).exists())

    def test_every_method_that_the_base_class_leaves_open_is_asked_for(self):
        cfg = {"state_dir": self.tmp, "pause_path": self.tmp}
        base = shared.Capture(cfg, (None, None), None)
        given = {"feeder_command": ["video"]}
        for name in shared.REQUIRED:
            with self.assertRaises(NotImplementedError, msg=name):
                getattr(base, name)(*given.get(name, []))
        # The others answer.
        self.assertIsNone(base.feeder_exit(3, "video"))
        self.assertIsNone(base.set_environment({}))
        self.assertIsNone(base.close())
        self.assertEqual(base.ready(), "recording")

    def test_a_kind_of_source_that_is_no_short_word(self):
        for name, word in (("loud", "'My Camera'"), ("long", f"'{'c' * 33}'"), ("wordless", "''")):
            self.assertEqual(self.reason(name), (
                f"The capture module {name} of the package {packaged.PACKAGE} 1.0 calls its kind "
                f"of source {word} (`profile`), which is no word of 1 to 32 lower-case letters, "
                "digits and hyphens"), name)
        self.assertIn("`profile`", self.reason("asked"), "it is an attribute of the class")
        self.assertIsNone(self.reason("justshort"))

    def test_sentences_that_are_not_one_text_for_each_word(self):
        for name in ("listed", "numbered"):
            self.assertEqual(self.reason(name), (
                f"The capture module {name} of the package {packaged.PACKAGE} 1.0 has "
                "`sentences` that do not give one sentence, as text, for each word"), name)


TWO_SIDES = '''"""A capture module whose far side is made by ffmpeg, and whose near side comes from
a program that the module runs itself, through a pipe with a name."""
import os
import subprocess
from pathlib import Path

from jobos.client.recorder import shared


class TwoSides(shared.Capture):
    audio_maps = ("0:a", "1:a")

    def __init__(self, cfg, writers, die_with_parent):
        super().__init__(cfg, writers, die_with_parent)
        self.pipe = os.path.join(cfg["state_dir"], "near")
        os.mkfifo(self.pipe)
        self.voice = subprocess.Popen(
            [cfg["python"], str(Path(__file__).with_name("stand_in_voice.py")), self.pipe],
            stdin=subprocess.DEVNULL, preexec_fn=die_with_parent)

    def login(self):
        return True, False

    def screen(self):
        return "a pattern"

    def feeder_command(self, writer):
        return None

    def video_arguments(self):
        return "libx264", ["-re", "-f", "lavfi", "-i", "testsrc2=size=128x72:rate=10",
                           "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]

    def audio_inputs(self):
        # Told to study next to nothing of the pipe, ffmpeg begins at once and not after the
        # first seconds of it.
        return ["-re", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
                "-probesize", "32", "-f", "s16le", "-ar", "48000", "-ac", "1", "-i", self.pipe]

    def close(self):
        self.voice.terminate()
        self.voice.wait()
'''

VOICE = '''"""Writes a tone of 500 Hz into the pipe that is named, at the speed of the clock, for
whoever opens the pipe to read."""
import array
import sys
import time

block = array.array("h", [9000 if n // 48 % 2 else -9000 for n in range(1920)]).tobytes()
while True:
    with open(sys.argv[1], "wb", buffering=0) as pipe:
        began, sent = time.monotonic(), 0
        try:
            while True:
                for _ in range(int((time.monotonic() - began) * 25) - sent):
                    pipe.write(block)
                    sent += 1
                time.sleep(0.02)
        except BrokenPipeError:
            pass
'''


class RealWriters(packaged.Case):
    """A recorder whose writers are real ffmpeg processes."""

    def files(self, track):
        """The paths of one track's segments, oldest first."""
        return [os.path.join(self.root, segment.name)
                for segment in ring.list_segments(self.root) if segment.track == track]

    def record(self, made, holds):
        """Run `made` for two files of each track, the second begun at a boundary, and until
        the newest file of each holds what `holds(path)` asks for.

        The supervisor's clock stands still meanwhile (`recorders.Held`) and is moved to the
        boundary once the first files are ready for it. So nothing here depends on how long
        this computer takes to start a program. ffmpeg would name the films by a clock that goes
        on, so it is given their names."""
        clock, period = recorders.Held(S.now()), made.cfg["segment_seconds"]
        tracks, trouble = (ring.VIDEO, ring.AUDIO), []

        def there(number):
            found = [self.files(track) for track in tracks]
            return all(len(paths) == number and holds(paths[-1]) for paths in found)

        def watch():
            try:
                for number in (1, 2):
                    patience = time.monotonic() + 60
                    while not there(number):
                        self.assertLess(time.monotonic(), patience, f"waited for file {number}")
                        time.sleep(0.05)
                    if number == 1:
                        clock.hold((clock.moment // period + 1) * period)
            except BaseException as error:
                trouble.append(error)
            finally:
                made.stop_flag = True

        saved = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT)}
        watcher = threading.Thread(target=watch)
        with mock.patch.object(S, "now", clock.now), \
                mock.patch.object(S, "PASS_SECONDS", 0.5), recorders.patient(), \
                mock.patch.object(S.Writer, "pattern", S.Writer.target):
            watcher.start()
            try:
                self.assertEqual(made.run(), 0)
            finally:
                made.stop_flag = True
                watcher.join()
                for number, handler in saved.items():
                    signal.signal(number, handler)
        self.assertEqual(trouble, [])

    def loudest(self, path, stream):
        """The largest sample of one of the streams of sound in a finished file."""
        heard = array.array("h", subprocess.run(
            [self.cfg["ffmpeg"], "-v", "error", "-nostdin", "-i", path, "-map", f"0:a:{stream}",
             "-f", "s16le", "-"], capture_output=True, check=True, timeout=60).stdout)
        return max(heard, default=0)


@unittest.skipUnless(recorders.TOOLS and os.name == "posix",
                     "needs ffmpeg, ffprobe and pipes that have a name")
class AProgramOfItsOwn(RealWriters):
    def test_a_side_of_the_sound_comes_from_a_program_that_the_module_runs(self):
        self.packages.add(entries={"two-sides": "stand_in_two_sides:TwoSides"},
                          modules={"stand_in_two_sides": TWO_SIDES, "stand_in_voice": VOICE})
        Path(self.cfg["bound_path"]).touch()
        self.cfg.update(capture="two-sides", segment_seconds=2, ffmpeg=shutil.which("ffmpeg"))
        self.assertIsNone(S.cannot_start(self.cfg))
        made = self.new_ring()
        voice = made.capture.voice
        self.addCleanup(voice.wait, 10)
        self.addCleanup(voice.kill)
        self.assertIsNone(voice.poll(), "the module's program runs")

        def holds(path):
            """Whether a file of sound has some of both sides."""
            return (not os.path.basename(path).startswith(f"{ring.AUDIO}-")
                    or min((S.track_bytes(path) or {"": 0}).values()) > 0)

        self.record(made, holds)
        self.assertIsNotNone(voice.poll(), "the module's program has ended with the recorder")
        # The second file as well: its writer began while the first one still read the pipe.
        self.assertEqual(len(self.files(ring.AUDIO)), 2)
        for path in self.files(ring.AUDIO):
            for stream, side in enumerate(("far", "near")):
                self.assertGreater(self.loudest(path, stream), 2000, f"{side} of {path}")


if __name__ == "__main__":
    unittest.main()
