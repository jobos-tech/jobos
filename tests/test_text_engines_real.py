"""The built-in recognizers themselves, where they are installed: each reads the picture with known
words, on this computer and with the settings that JobOS gives it.

Few who run these tests have the package `rapidocr`, and not everybody has Tesseract, so the tests
of each are skipped without it. An engine runs in a process of its own, which has the environment
that the server gives to the one that reads: a library takes its number of threads from there, and
whether it may report its use to its maker. The package `rapidocr` is a copy in a temporary
directory, so that a model can be taken away.
"""

import importlib.metadata
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from jobos.server import engines, text_engines

ROOT = Path(__file__).resolve().parent.parent

CHILD = '''"""Has the engine show that it works, as the server's child does, and tells of it."""
import json
import os
import shutil
import sys
from pathlib import Path

asked = []
sys.addaudithook(lambda event, given: asked.append(event)
                 if event in ("socket.connect", "socket.getaddrinfo", "socket.gethostbyname",
                              "socket.gethostbyaddr", "socket.sendto") else None)

from jobos.server import text_engines

settings, directory, more = json.loads(sys.argv[1]), Path(sys.argv[2]), json.loads(sys.argv[3])
text_engines.Rapidocr.SETTINGS = text_engines.Rapidocr.SETTINGS | more
engine, sentence = text_engines.choose(settings)
told = {"named": engine and text_engines.named(engine), "sentence": sentence, "lines": None}
if engine:
    try:
        text_engines.prove(engine, directory)
        # A copy, because an engine may write files beside the picture that it reads. Beside the
        # package's own they would meet those of another run of these tests in the same checkout.
        copy = directory / "copy.jpg"
        shutil.copyfile(Path(text_engines.__file__).with_name("probe.jpg"), copy)
        try:
            told["lines"] = engine.read(copy)
        finally:
            copy.unlink()
    except text_engines.EngineError as error:
        told["sentence"] = str(error)
told["imported"] = "rapidocr" in sys.modules
told["asked"] = asked
threads = Path("/proc/self/task")
told["threads"] = len(os.listdir(threads)) if threads.is_dir() else None
print(json.dumps(told))
'''


class Listener:
    """Stands where the environment names a proxy, and counts who comes."""

    def __init__(self, case):
        self.came = 0
        self.socket = socket.create_server(("127.0.0.1", 0))
        self.thread = threading.Thread(target=self._listen)
        self.thread.start()
        case.addCleanup(self._end)
        self.address = "http://127.0.0.1:%d" % self.socket.getsockname()[1]

    def _listen(self):
        while True:
            peer, _ = self.socket.accept()
            with peer:
                if peer.recv(3) == b"end":
                    return
                self.came += 1

    def _end(self):
        with socket.create_connection(self.socket.getsockname()) as last:
            last.sendall(b"end")
        self.thread.join()
        self.socket.close()


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home, self.work = self.tmp / "home", self.tmp / "work"
        self.home.mkdir()
        self.work.mkdir()

    def told(self, settings, packages=None, **more):
        """How the engine that `settings` choose shows that it works, in a process with the
        environment for one that reads. Nothing on the way asked for anything over a network."""
        proxy = Listener(self)
        given = {name: proxy.address if value == text_engines.NOBODY else value
                 for name, value in text_engines.environment().items()}
        self.assertIn(proxy.address, given.values())
        home = dict.fromkeys(("HOME", "USERPROFILE", "LOCALAPPDATA", "XDG_CACHE_HOME"),
                             str(self.home))
        path = os.pathsep.join(str(place) for place in (packages, ROOT) if place)
        done = subprocess.run(
            [sys.executable, "-B", "-c", CHILD, json.dumps(settings), str(self.work),
             json.dumps(more)],
            env={**os.environ, **given, **home, "PYTHONPATH": path}, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stderr)
        told = json.loads(done.stdout.splitlines()[-1])
        self.assertEqual((told.pop("asked"), proxy.came), ([], 0))
        # ONNX Runtime keeps an identifier of the computer there when it is to report.
        self.assertEqual([str(found) for found in self.home.rglob("*")], [])
        self.assertEqual(list(self.work.iterdir()), [])
        return told

    def assertReads(self, told, name):
        self.assertEqual((told["named"], told["sentence"]), (name, None))
        words = {word for line in told["lines"] for word in line["text"].lower().split()}
        self.assertEqual(words & text_engines.KNOWN, text_engines.KNOWN)
        self.assertEqual([line["text"] for line in sorted(told["lines"], key=lambda x: x["top"])],
                         ["market window", "yellow paper", "seven letters", "second answer"])
        for line in told["lines"]:
            # The words stand in the left half of the picture, in lines of about 21 pixels.
            self.assertLess(line["left"] + line["width"], 240)
            self.assertTrue(10 <= line["left"] <= 30 and 10 <= line["height"] <= 30, line)


@unittest.skipUnless(engines._importable("rapidocr") and engines._importable("onnxruntime"),
                     "the packages rapidocr and onnxruntime are not installed")
class Rapidocr(Case):
    def setUp(self):
        super().setUp()
        [place] = importlib.util.find_spec("rapidocr").submodule_search_locations
        self.package = self.tmp / "packages" / "rapidocr"
        shutil.copytree(place, self.package, ignore=shutil.ignore_patterns("__pycache__"))
        self.name = "rapidocr " + importlib.metadata.version("rapidocr")

    def test_it_reads_the_picture_with_known_words_with_one_thread(self):
        told = self.told({}, self.package.parent)
        self.assertReads(told, self.name)
        self.assertIn(told["threads"], (1, None), "threads of the process, where they are seen")

    def test_a_model_that_was_given_a_second_thread_is_noticed(self):
        for within, between in ((2, 1), (1, 2)):
            with self.subTest(within=within, between=between):
                told = self.told({}, self.package.parent, **{
                    "EngineConfig.onnxruntime.intra_op_num_threads": within,
                    "EngineConfig.onnxruntime.inter_op_num_threads": between})
                self.assertTrue(told["sentence"].startswith(
                    f"{self.name} does not keep to one thread, so JobOS does not use it."),
                    told["sentence"])

    def assertNotWhole(self):
        told = self.told({}, self.package.parent)
        self.assertTrue(told["sentence"].startswith(
            f"The models of {self.name} are not whole: install it again with: "), told["sentence"])
        self.assertFalse(told["imported"], "the package was asked for something")

    def test_a_model_that_was_taken_away_is_not_fetched(self):
        for name in text_engines.Rapidocr.MODELS:
            with self.subTest(name=name):
                model = self.package / "models" / name
                kept = model.rename(self.tmp / name)
                self.assertNotWhole()
                self.assertFalse(model.exists())
                kept.rename(model)
        self.assertReads(self.told({}, self.package.parent), self.name)

    def test_a_model_that_is_damaged_is_not_fetched_anew(self):
        for name in text_engines.Rapidocr.MODELS:
            with self.subTest(name=name):
                model = self.package / "models" / name
                held = model.read_bytes()
                damaged = bytearray(held)
                damaged[len(held) // 2] ^= 1
                model.write_bytes(damaged)
                self.assertNotWhole()
                self.assertEqual(model.read_bytes(), bytes(damaged))
                model.write_bytes(held)


@unittest.skipUnless(shutil.which("tesseract") and shutil.which("ffmpeg"),
                     "Tesseract and ffmpeg are not both here")
class Tesseract(Case):
    def test_it_reads_the_picture_with_known_words(self):
        told = self.told({"screen_text": {"engine": "tesseract"}})
        self.assertReads(told, "tesseract eng")

    def test_data_that_is_not_there_is_told_by_the_programs_own_words(self):
        told = self.told({"screen_text": {"engine": "tesseract", "language": "nosuchdata"}})
        self.assertEqual(told["sentence"], (
            "tesseract is installed, and has no data named `nosuchdata`. Install that data with "
            "your system's packages, or name data that is there with `screen_text.language` in "
            "the server's settings."))


if __name__ == "__main__":
    unittest.main()
