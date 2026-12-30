"""The package `examples/jobos-capture-pattern`: what it registers, what its module answers, and
what is recorded with it, up to a picture that a server cuts from the recording.

The package is found through metadata that is written here from its own `pyproject.toml`. It is
neither built nor installed.
"""

import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, paths, ring
from jobos.client import pairing
from jobos.client.recorder import modules as M
from jobos.client.recorder import supervisor as S
from jobos.server import run as server_run
from jobos.server.store import Store
from tests import test_recorder_modules as packaged
from tests import test_recorder_modules_recording as recording
from tests import test_recorder_supervisor as recorders

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "jobos-capture-pattern"
WHO = "The capture module pattern of the package jobos-capture-pattern 0.1"
REAL = unittest.skipUnless(recorders.TOOLS and os.name == "posix",
                           "needs ffmpeg, ffprobe and POSIX signals")


def register(case):
    """Have the example found as an installed package is, for the length of one test."""
    project = tomllib.loads((EXAMPLE / "pyproject.toml").read_text(encoding="utf-8"))
    entries = project["project"]["entry-points"][M.GROUP]
    # Its module is imported from the repository, where a test leaves nothing behind.
    case.enterContext(mock.patch.object(sys, "dont_write_bytecode", True))
    packages = packaged.Packages(case)
    packages.add(project["project"]["name"], project["project"]["version"], entries=entries,
                 modules={})
    packages.on_path(EXAMPLE)
    packages.modules.update(value.partition(":")[0] for value in entries.values())
    return project, packages


def said_by_ffprobe(path, *asked):
    """What ffprobe says of the first picture stream of a file or of all its sound streams."""
    return subprocess.run(["ffprobe", "-v", "error", *asked, "-of", "csv=p=0", str(path)],
                          capture_output=True, text=True, check=True, timeout=60).stdout.split()


class Case(packaged.Case):
    def setUp(self):
        super().setUp()
        self.project, self.example = register(self)
        Path(self.cfg["bound_path"]).touch()
        self.cfg["capture"] = "pattern"


class Package(Case):
    def test_it_registers_the_capture_module_pattern(self):
        self.assertEqual(self.group(), [("pattern", "jobos-capture-pattern 0.1", None)])
        self.assertIsNone(self.reason("pattern"))

    def test_its_module_is_the_one_file_that_its_pyproject_packs(self):
        [entry] = self.project["project"]["entry-points"][M.GROUP].values()
        module = entry.partition(":")[0]
        self.assertEqual(self.project["tool"]["setuptools"]["py-modules"], [module])
        self.assertEqual([path.name for path in EXAMPLE.glob("*.py")], [f"{module}.py"])
        # JobOS is there, because the package is installed beside it. An installer that was
        # told its name would look for it in an index, where that name can be another's.
        self.assertEqual(self.project["project"]["dependencies"], [])

    def test_it_imports_the_base_class_and_nothing_else_of_jobos(self):
        [module] = EXAMPLE.glob("*.py")
        lines = [line for line in module.read_text(encoding="utf-8").splitlines()
                 if line.lstrip().startswith(("import ", "from "))]
        self.assertEqual([line for line in lines if "jobos" in line],
                         ["from jobos.client.recorder import shared"])

    def test_it_is_no_part_of_the_jobos_package(self):
        packed = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(packed["tool"]["setuptools"]["packages"]["find"]["include"], ["jobos*"])
        self.assertFalse(EXAMPLE.is_relative_to(ROOT / "jobos"))

    def test_its_readme_shows_the_whole_way(self):
        readme = (EXAMPLE / "README.md").read_text(encoding="utf-8")
        for said in ("uv tool install --with ./jobos/examples/jobos-capture-pattern ./jobos",
                     "python -m pip install ./jobos/examples/jobos-capture-pattern",
                     '{"capture": "pattern"}', '{"capture": "pattern", "pattern": {"size": "',
                     "jobos client modules", "jobos client check", "jobos client join",
                     "jobos client run", "jobos client autostart on", "loginctl enable-linger"):
            self.assertIn(said, readme)
        self.assertLessEqual(len(readme.splitlines()), 80)
        # The commands that it names are commands of the client.
        for word in ("modules", "check", "join", "run", "autostart"):
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as shown:
                cli.main(["client", word, "--help"])
            self.assertEqual(shown.exception.code, 0, word)


class Answers(Case):
    def test_it_records_while_the_computer_is_paired_and_not_paused(self):
        made = self.new_ring()
        capture = made.capture
        self.assertEqual(capture.signal(None), "test picture 1280x720")
        self.assertEqual(capture.gate, "recording")
        Path(self.cfg["pause_path"]).touch()
        self.assertEqual((capture.signal(None), capture.gate), ("", "paused"))
        os.remove(self.cfg["bound_path"])
        self.assertEqual((capture.signal(None), capture.gate), ("", "unbound"))

    def test_its_status_claims_nobody_at_a_screen(self):
        made = self.new_ring()
        made.capture.signal(None)
        status = made.status([{}, {}])
        self.assertEqual(status["profile"], "pattern")
        self.assertEqual((status["capture"]["session_type"], status["capture"]["seat"]),
                         ("pattern", False))
        self.assertNotIn("sentences", status, "it answers with no word of its own")

    def test_it_needs_no_feeder_and_makes_both_sides_with_ffmpeg(self):
        made = self.new_ring(fps=15, gop_seconds=4, video_crf=30, video_preset="fast",
                             pattern={"size": "640x360"})
        video, audio = made.writers
        self.assertEqual((video.feeder_command(), audio.feeder_command()), (None, None))
        command = " ".join(video.video_command("v.mkv"))
        self.assertIn(" -re -f lavfi -i testsrc2=size=640x360:rate=15 -c:v libx264 ", command)
        self.assertIn(" -preset fast -crf 30 -g 60 -keyint_min 60 -pix_fmt yuv420p ", command)
        self.assertEqual(video.encoder, "libx264")
        self.assertIn(" -re -f lavfi -i sine=frequency=440:sample_rate=48000"
                      " -re -f lavfi -i anullsrc=r=48000:cl=mono -map 0:a -map 1:a ",
                      " ".join(audio.audio_command("a.mkv")))

    def test_a_size_that_no_picture_can_have_is_said_and_nothing_is_recorded(self):
        for option, shown in (({"size": "wide"}, "'wide'"), ({"size": "641x360"}, "'641x360'"),
                              ({"size": "640x361"}, "'640x361'"), ({"size": "0x0"}, "'0x0'"),
                              ({"size": 640}, "640"), ({"size": "640x360:rate=1"},
                                                       "'640x360:rate=1'"), ("640x360", "None")):
            with self.subTest(option), self.assertRaises(M.Unusable) as refused:
                self.new_ring(pattern=option)
            self.assertEqual(str(refused.exception),
                             f"{WHO} could not be made: ValueError: the setting `pattern.size` is "
                             f"{shown}, and a picture needs two even numbers such as 1280x720")
        self.assertEqual(self.new_ring(pattern={}).capture.size, "1280x720")


@REAL
class Check(Case):
    def needs(self, **settings):
        self.cfg.update(ffmpeg=shutil.which("ffmpeg"), **settings)
        return M.needs(self.cfg)

    def test_an_ffmpeg_that_makes_and_encodes_both_is_what_it_needs(self):
        [(what, there, detail)] = self.needs()
        self.assertEqual((there, detail), (True, ""))
        self.assertIn("libx264", what)
        self.assertIn("libopus", what)

    def test_what_ffmpeg_says_about_its_failure_is_told(self):
        ffmpeg = Path(self.tmp, "ffmpeg")
        ffmpeg.write_text("#!/bin/sh\necho \"Unknown encoder 'libx264'\" >&2\necho more >&2\n"
                          "exit 8\n", encoding="utf-8")
        ffmpeg.chmod(0o755)
        self.cfg.update(ffmpeg=str(ffmpeg))
        [(_what, there, detail)] = M.needs(self.cfg)
        self.assertEqual((there, detail), (False, "Unknown encoder 'libx264'"))

    def test_a_size_that_no_picture_can_have_is_found_before_the_start(self):
        [(what, there, detail)] = self.needs(pattern={"size": "wide"})
        self.assertEqual((what, there), (WHO.replace("The", "the", 1), False))
        self.assertIn("ValueError: the setting `pattern.size` is 'wide'", detail)


@REAL
class Recorded(recording.RealWriters):
    def test_both_tracks_are_recorded_with_the_picture_that_was_asked_for(self):
        register(self)
        Path(self.cfg["bound_path"]).touch()
        self.cfg.update(capture="pattern", segment_seconds=2, ffmpeg=shutil.which("ffmpeg"),
                        pattern={"size": "320x180"})
        self.assertIsNone(S.cannot_start(self.cfg))
        self.record(self.new_ring(), lambda path: not ring.holds_nothing(path))
        pictures, sounds = self.files(ring.VIDEO), self.files(ring.AUDIO)
        self.assertEqual((len(pictures), len(sounds)), (2, 2))
        for path in pictures:
            self.assertEqual(said_by_ffprobe(path, "-select_streams", "v:0", "-show_entries",
                                             "stream=codec_name,width,height"),
                             ["h264,320,180"], path)
        for path in sounds:
            self.assertEqual(said_by_ffprobe(path, "-show_entries", "stream=codec_name,channels"
                                             ":stream_tags=title"),
                             ["opus,1,far", "opus,1,near"], path)
            self.assertGreater(self.loudest(path, 0), 2000, "a tone on the far side")
            self.assertLess(self.loudest(path, 1), 10, "silence on the near side")


@REAL
class TheWholeWay(unittest.TestCase):
    """A server, a pairing, `jobos client run` with the example as its module, the delivery, and
    a picture that the server cuts. The recorder is a process of its own, which finds the
    module as it would find an installed one."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.homes = {role: Path(tmp.name) / role for role in ("server", "client")}
        self.dirs = {}
        for role, home in self.homes.items():
            with self.at(role):
                self.dirs[role] = paths.prepare(paths.dirs())
        _, self.packages = register(self)
        stop, ready = threading.Event(), threading.Event()
        thread = threading.Thread(target=server_run.serve, args=(self.dirs["server"],), kwargs={
            "listen": "127.0.0.1:0", "stop": stop, "ready": ready})
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(stop.set)
        self.assertTrue(ready.wait(10))

    def at(self, role):
        return mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.homes[role])})

    def command(self, role, *words):
        out, err = io.StringIO(), io.StringIO()
        with self.at(role), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main([role, *words])
        self.assertEqual((code, err.getvalue()), (0, ""))
        return out.getvalue()

    def recorder(self):
        """`jobos client run`, as a person starts it."""
        env = dict(os.environ, JOBOS_HOME=str(self.homes["client"]), PYTHONPATH=os.pathsep.join(
            map(str, (ROOT, self.packages.root, EXAMPLE))))
        process = subprocess.Popen([sys.executable, "-B", "-m", "jobos", "client", "run"],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, env=env,
                                   start_new_session=True)

        def end():
            """A recorder that a failed test left running ends with all that it started."""
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
        self.addCleanup(end)
        return process

    def until(self, there, what, process):
        patience = time.monotonic() + 60
        while not there():
            self.assertIsNone(process.poll(), f"the recorder ended before {what}")
            self.assertLess(time.monotonic(), patience, f"waited a minute for {what}")
            time.sleep(0.1)

    def test_a_server_cuts_a_picture_from_what_was_recorded_and_delivered(self):
        store = Store(server_run.store_path(self.dirs["server"]))
        self.addCleanup(store.close)
        store.add_job("acme")
        port = json.loads((self.dirs["server"].state / "server.json").read_text())["port"]
        self.command("client", "join", f"http://127.0.0.1:{port}", store.invite("acme"),
                     "--name", "pattern")
        (self.dirs["client"].config / "recorder.json").write_text(json.dumps(
            {"capture": "pattern", "pattern": {"size": "320x180"}, "min_free_bytes": 0}),
            encoding="utf-8")

        process = self.recorder()
        kept = pairing.ring_dir(self.dirs["client"])

        def both_recorded():
            """Whether each track has a file with something in it, and the status says so."""
            tracks = {segment.track for segment in ring.list_segments(kept)
                      if not ring.holds_nothing(kept / segment.name)}
            return tracks == {ring.VIDEO, ring.AUDIO} and (kept / "status.json").exists()
        self.until(both_recorded, "a picture and sound", process)
        status = json.loads((kept / "status.json").read_text(encoding="utf-8"))
        self.assertEqual((status["profile"], status["capture"]["gate"]), ("pattern", "recording"))
        self.assertIn("The recorder has ended.", self.command("client", "stop"))
        out, err = process.communicate(timeout=60)
        self.assertEqual(process.returncode, 0, err)
        self.assertNotIn("jobos:", err)

        # What the recorder wrote last was delivered before it ended.
        self.assertEqual({segment["track"] for segment in store.segments("acme")}, {"v", "a"})
        [client] = store.clients()
        self.assertEqual(client.status["recorder"]["profile"], "pattern")
        [stretch] = json.loads(self.command("server", "timeline", "acme", "--json"))
        self.assertEqual(stretch["client"], client.id)
        picture = self.homes["client"] / "picture.jpg"
        self.command("server", "frame", "acme", "-o", str(picture))
        self.assertEqual(said_by_ffprobe(picture, "-show_entries", "stream=width,height"),
                         ["320,180"])
        # The six bars of the test picture, as the bottom of the picture shows them.
        bars = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(picture), "-vf",
                               "crop=iw:8:0:ih-8,format=rgb24,scale=6:1:flags=area", "-f",
                               "rawvideo", "-"], capture_output=True, check=True,
                              timeout=60).stdout
        self.assertEqual([tuple(level > 127 for level in bars[n:n + 3]) for n in range(0, 18, 3)],
                         [(1, 0, 0), (0, 1, 0), (1, 1, 0), (0, 0, 1), (1, 0, 1), (0, 1, 1)])


if __name__ == "__main__":
    unittest.main()
