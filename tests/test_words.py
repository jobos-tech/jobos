"""`jobos words`: how the words on the screens and those said in calls stand, and the install of
what reads them.

The JobOS of these tests was installed by uv, as its receipt in a temporary directory says. uv, the
two recognizers and the network are stand-ins: uv is a program that copies stand-ins for the
packages out of a directory, and keeps the receipt as the real one does. It removes from beside
JobOS what it is not told of, as the real one does too. The recognizers are tried in processes of
their own, as on a person's computer.
"""

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import webbrowser
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jobos import (about, app_control, autostart, cli, files, network, own_files, paths, ring,
                   setup, update, words)
from jobos.client import pairing
from jobos.client.recorder import supervisor
from jobos.server import engines, memory, page, run, running, text_engines
from jobos.server.store import Store
from tests.test_low_memory import tells
from tests.test_about import installed
from tests.test_autostart import Registry
from tests.test_repairs8_server_install_line import JOBOS, SOURCE, receipt

UV = r"""
import json, os, re, shutil, sys, time
from pathlib import Path

here = Path(__file__).resolve().parent
words = sys.argv[1:]
with open(here / "asked", "a", encoding="utf-8") as asked:
    asked.write(json.dumps(words) + "\n")
mode = json.loads((here / "mode").read_text(encoding="utf-8"))
if os.environ.get("UV_TOOL_DIR") != str(here / "uv tools"):
    sys.exit("error: this is the JobOS of another directory")
if os.environ.get("UV_SYSTEM_CERTS") != "true":
    sys.exit("error: uv was not told to trust what the system trusts")


def says(row):
    print(row, file=sys.stderr, flush=True)


def lay(names, target):
    for name in names:
        source = here / "index" / re.split("[=<>]", name)[0].replace("-", "_")
        if source.is_dir():
            shutil.copytree(source, target, dirs_exist_ok=True)


if words[:2] == ["pip", "install"]:
    target = Path(words[words.index("--target") + 1])
    names = words[words.index("--python") + 2:]
    says("Resolved 35 packages in 771ms")
    for name in names:
        says(f"Downloading {name} (100.0MiB)")
    while (here / "held").exists():     # until the test lets it go on, or ends it
        time.sleep(0.02)
    time.sleep(mode.get("fetching", 0))
    if mode.get("fetch"):
        says("warning: something else")
        says("error: Failed to fetch: `https://index.example/simple/`")
        says("  cause: " + mode["fetch"])
        sys.exit(2)
    lay(names, target)
    for name in names:
        says(f" Downloaded {name}")
    sys.exit(0)

if words[:2] == ["tool", "upgrade"]:
    # It keeps what the receipt names, and installs that anew.
    named = re.findall(r"name = ['\"]([a-z-]+)", (
        here / "uv tools" / "jobos" / "uv-receipt.toml").read_text(encoding="utf-8"))
    shutil.rmtree(here / "site")
    lay([name for name in named if name != "jobos"], here / "site")
    sys.exit(0)

offline = "--offline" in words
if offline and mode.get("cache") == "gone":
    says("error: not in the cache")
    sys.exit(1)
if mode.get("beside"):
    says("error: " + mode["beside"])
    sys.exit(2)
time.sleep(mode.get("placing", 0))
site, tool = here / "site", here / "uv tools" / "jobos"
named = ["jobos_pass_minutes" if before == "--with-editable" else word
         for before, word in zip(words, words[1:]) if before in ("--with", "--with-editable")]
shutil.rmtree(site)
site.mkdir()
lay(named, site)
entries = ['{ name = "jobos", url = "%s" }' % words[-1]]
for before, word in zip(words, words[1:]):
    if before == "--with":
        name = re.match("[a-z-]+", word)[0]
        entries.append('{ name = "%s", specifier = "%s" }' % (name, word[len(name):]))
    elif before == "--with-editable":
        entries.append("{ name = 'jobos-pass-minutes', editable = '%s' }" % word)
(tool / "uv-receipt.toml").write_text(
    "[tool]\nrequirements = [" + ", ".join(entries) + "]\n", encoding="utf-8")
says("Installed 1 executable: jobos")
"""

RAPIDOCR = """
import os
from types import SimpleNamespace

if os.environ.get("STAND_IN_SCREENS") == "import":
    raise ImportError("a library was not found")
if os.environ["HTTPS_PROXY"] != "http://127.0.0.1:9" or os.environ["OMP_NUM_THREADS"] != "1":
    raise ImportError("it could take the whole processor, and fetch something")
threads = SimpleNamespace(intra_op_num_threads=1, inter_op_num_threads=1)
part = SimpleNamespace(session=SimpleNamespace(session=SimpleNamespace(
    get_session_options=lambda: threads)))


class RapidOCR:
    def __init__(self, params):
        self.text_det = self.text_rec = part

    def __call__(self, picture, use_cls):
        said = "nothing" if os.environ.get("STAND_IN_SCREENS") == "blind" else "Market window"
        return SimpleNamespace(boxes=[[[9, 9], [99, 9], [99, 30], [9, 30]]], txts=(said,))
"""

WHISPER = """
import os, time
from pathlib import Path

mode = os.environ.get("STAND_IN_CALLS")
if os.environ["ORT_DISABLE_TELEMETRY"] != "1" or "HTTPS_PROXY" in os.environ:
    raise ImportError("it could report to somebody, or cannot fetch its model")


class WhisperModel:
    def __init__(self, name, device, compute_type, local_files_only=False):
        folder = Path(os.environ["HF_HUB_CACHE"]) / "models--Systran--faster-whisper-small"
        whole = folder / "snapshots" / "1" / "model.bin"
        if whole.exists():
            return
        if local_files_only:
            raise RuntimeError("the model is not here")
        half = folder / "blobs" / "1234.incomplete"
        half.parent.mkdir(parents=True, exist_ok=True)
        half.write_bytes(bytes(20_000_000))
        time.sleep(1.5 if mode == "slow" else 0)
        if mode == "no network":
            raise ConnectionError("the network is unreachable")
        if mode == "killed":
            os.kill(os.getpid(), 9)
        whole.parent.mkdir(parents=True)
        half.replace(whole)

    def transcribe(self, samples, **options):
        if mode == "deaf":
            raise ValueError("no such option")
        return [], None
"""

CV2 = """
IMREAD_COLOR = 1


class Picture:
    def __getitem__(self, places):
        return self


def setNumThreads(count):
    pass


def imdecode(data, flags):
    return Picture()
"""

NUMPY = """
float32, uint8 = "f", "b"


class Array:
    def astype(self, form):
        return self

    def __truediv__(self, by):
        return self


def frombuffer(data, dtype):
    return Array()
"""

SCREENS = "The words on the screen are read with rapidocr 3.10.1, at a quarter of one processor."
CALLS = "What is said in calls is written down with faster-whisper and its model small."
NO_SCREENS = "The words on the screen are not read: no text recognition is installed."
NO_CALLS = "What is said in calls is not written down: no speech recognition is installed."
AT_IT = ("Another `jobos words install` or a setup is installing what reads the words on this "
         "computer. Nothing was begun beside it, and `jobos words` says how both stand once it has "
         "ended.")
MINUTES = "{ name = 'jobos-pass-minutes', editable = '/opt/minutes' }"


def were_read(dirs, *kinds):
    """Give the server of `dirs` records with a picture and a sound recording, and with the words
    of these kinds in them."""
    store = Store(run.store_path(dirs))
    try:
        store.add_job("acme", "Acme Ltd")
        client, _ = store.pair(store.invite("acme"), "studio", "linux")
        start = int(store.clock()) // ring.PERIOD * ring.PERIOD - ring.PERIOD
        for track in (ring.VIDEO, ring.AUDIO):
            store.record_segment(client.id, "acme", ring.segment_name(track, start), track, start,
                                 100, "0" * 64, start + ring.PERIOD - 1)
        if "screens" in kinds:
            store.screen_text.write(store.screen_text.due(1, 7), "rapidocr 3.10.1", size=[1, 1],
                                    chosen=[[0, 0, 299000, 1]], read=[[0, []]])
        if "calls" in kinds:
            store.heard.write(store.segment(client.id, ring.segment_name(ring.AUDIO, start)), {
                "turns": [], "seconds": 299.0, "engine": "faster-whisper", "model": "small",
                "language": "en"})
    finally:
        store.close()


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.tool, self.site = self.tmp / "uv tools" / "jobos", self.tmp / "site"
        for directory in (self.tool, self.site, self.tmp / "hub"):
            directory.mkdir(parents=True)
        self.hub, self.python = self.tmp / "hub", self.tmp / "python3.13"
        self.python.touch()
        self.make_index()
        (self.tmp / "uv.py").write_text(UV, encoding="utf-8")
        self.mode()
        self.holds()
        self.pip, self.free, self.runs, self.system = False, 10**12, True, "linux"
        account = {"JOBOS_HOME": str(self.tmp / "home"), "HOME": str(self.tmp),
                   "USERPROFILE": str(self.tmp), "HF_HUB_CACHE": str(self.hub),
                   "UV_CACHE_DIR": str(self.tmp / "cache"), "PYTHONPATH": str(self.site)}
        for patch in (
                mock.patch.dict(os.environ, account),
                mock.patch.object(sys, "prefix", str(self.tool)),
                mock.patch.object(sys, "_base_executable", str(self.python), create=True),
                mock.patch.object(sys, "path", [str(self.site), *sys.path]),
                mock.patch.object(words.sysconfig, "get_platform", lambda: "linux-x86_64"),
                mock.patch.object(sys, "platform", self.system),
                mock.patch.object(engines, "_python", lambda: engines.PYTHON),
                mock.patch.object(engines, "_importable", lambda name: (
                    self.pip if name == "pip" else (self.site / name).is_dir())),
                mock.patch.object(text_engines, "_version", lambda package: "3.10.1"),
                mock.patch.object(update, "_uv", lambda: [sys.executable, "-B",
                                                          str(self.tmp / "uv.py")]),
                mock.patch.object(autostart, "runs", lambda role: self.runs),
                mock.patch.object(autostart, "_system", lambda: self.system),
                mock.patch.object(autostart, "_winreg", Registry),
                # A system that does not tell how much memory it has. A test of that writes it.
                mock.patch.object(memory, "INFO", self.tmp / "meminfo"),
                mock.patch.object(shutil, "disk_usage",
                                  lambda place: SimpleNamespace(free=self.free))):
            patch.start()
            self.addCleanup(patch.stop)
        for name in ("STAND_IN_SCREENS", "STAND_IN_CALLS", "UV_TOOL_DIR", "XDG_CACHE_HOME",
                     "HF_HOME", "HTTPS_PROXY", *network.UV_STORE):
            os.environ.pop(name, None)
        origin = installed({"url": SOURCE, "archive_info": {}})
        origin.__enter__()
        self.addCleanup(origin.__exit__, None, None, None)
        self.dirs = paths.prepare(paths.dirs())

    def make_index(self):
        """What the stand-in for uv installs from: each package by its name, with everything that
        it brings along."""
        index = self.tmp / "index"
        model = b"a model"
        listed = "".join(f"  model_dir: https://index.example/{name}\n"
                         f"  SHA256: {hashlib.sha256(model).hexdigest()}\n"
                         for name in text_engines.Rapidocr.MODELS)
        for package, held in {
                "rapidocr": {"rapidocr/__init__.py": RAPIDOCR, "cv2/__init__.py": CV2,
                             "numpy/__init__.py": NUMPY,
                             "rapidocr/default_models.yaml": listed,
                             **{f"rapidocr/models/{name}": model.decode()
                                for name in text_engines.Rapidocr.MODELS}},
                "onnxruntime": {"onnxruntime/__init__.py": ""},
                "faster_whisper": {"faster_whisper/__init__.py": WHISPER,
                                   "numpy/__init__.py": NUMPY},
                "jobos_pass_minutes": {"jobos_pass_minutes/__init__.py": ""}}.items():
            for name, text in held.items():
                path = index / package / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
        self.index = index

    def mode(self, **said):
        (self.tmp / "mode").write_text(json.dumps(said), encoding="utf-8")

    def holds(self, *beside):
        """uv holds these beside JobOS, and what they bring lies there."""
        (self.tool / "uv-receipt.toml").write_text(receipt(JOBOS, *beside), encoding="utf-8")

    def puts(self, *packages):
        """These packages lie beside JobOS."""
        for package in packages:
            shutil.copytree(self.index / package, self.site, dirs_exist_ok=True)

    def asked(self):
        """What uv was asked, each time without the program and with ASIDE for the directory."""
        try:
            rows = (self.tmp / "asked").read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []
        return [[re.sub(r".*words-\w+$", "ASIDE", word) for word in json.loads(row)]
                for row in rows]

    def run_command(self, *more):
        """`jobos words` with these words. Returns its status, its output and its errors."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["words", *more])
        return code, out.getvalue(), err.getvalue()

    def settings(self, **settings):
        files.write_json(self.dirs.config / "server.json", settings)

    def assertUntouched(self):
        """Nothing beside JobOS changed, and nothing of the install is left."""
        self.assertEqual([words for words in self.asked() if words[0] == "tool"], [])
        self.assertEqual(sorted(path.name for path in self.site.iterdir()), self.before)
        self.assertEqual(list(self.dirs.state.glob("words-*")), [])


class Stands(Case):
    def test_it_says_how_both_stand_before_and_after(self):
        code, out, err = self.run_command()
        self.assertEqual((code, err), (1, ""))
        self.assertEqual(out, f"{NO_SCREENS}\n{NO_CALLS}\n"
                              "`jobos words install` brings both. About 730 MB are fetched for it, "
                              "and 1.1 GB of the disk are taken. They are read on this computer "
                              "alone, and nothing of your recordings leaves it.\n")
        code, out, err = self.run_command("install")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith(
            f"\n{SCREENS}\n{CALLS}\nThe server finds them within half a minute, and begins with "
            "the newest recordings.\n"), out)
        self.assertEqual(self.run_command(), (0, f"{SCREENS}\n{CALLS}\n", ""))

    def test_without_a_server_that_runs_it_says_so(self):
        self.runs = False
        self.assertTrue(self.run_command("install", "calls")[1].endswith(
            f"\n{CALLS}\nNo server runs here now. Once one does, it begins with the newest "
            "recordings.\n"))

    def test_of_one_that_is_missing_the_command_for_it_is_named(self):
        for there, brings in (("rapidocr onnxruntime", "calls"), ("faster_whisper", "screens")):
            with self.subTest(brings):
                shutil.rmtree(self.site)
                self.site.mkdir()
                self.puts(*there.split())
                self.holds(*(f'{{ name = "{name.replace("_", "-")}" }}' for name in there.split()))
                code, out, _ = self.run_command()
                self.assertEqual(code, 1)
                self.assertIn(f"\n`jobos words install {brings}` brings it. About ", out)

    def test_one_that_is_turned_off_is_not_missing(self):
        self.puts("faster_whisper")
        self.holds('{ name = "faster-whisper" }')
        self.settings(screen_text={"engine": "off"})
        code, out, err = self.run_command()
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("Reading the words on the screen is turned off: "), out)
        self.settings(transcribe={"engine": "off"})
        self.puts("rapidocr", "onnxruntime")
        self.assertEqual(self.run_command()[0], 0)
        shutil.rmtree(self.site / "rapidocr")
        code, out, err = self.run_command()
        self.assertEqual(code, 1)
        self.assertIn("\nWriting down what is said in calls is turned off: `transcribe.engine` is "
                      "`off` in the server's settings.\n`jobos words install screens` ", out)

    def test_what_the_settings_read_with_something_else_is_not_brought(self):
        self.settings(transcribe={"engine": "command", "command": ["no-such-recognizer"]})
        code, out, err = self.run_command("install", "calls")
        self.assertEqual((code, self.asked()), (1, []))
        self.assertTrue(out.startswith("What is said in calls is not written down: "), out)
        self.assertNotIn("no speech recognition is installed", out)

    def test_what_the_server_noted_before_the_install_is_over(self):
        """The server looks again within half a minute, and until then its records say of the
        engine that nothing is installed."""
        store = Store(run.store_path(self.dirs))
        store.screen_text.note_state(None, "No text recognition is installed. Something of it.")
        store.close()
        self.puts("rapidocr", "onnxruntime")
        self.assertEqual(self.run_command()[1].partition("\n")[0], SCREENS)
        store = Store(run.store_path(self.dirs))
        store.screen_text.note_state("rapidocr 3.10.1", "It failed.")
        store.close()
        self.assertIn(" are not read since ", self.run_command()[1].partition("\n")[0])

    def test_a_computer_whose_server_is_another_one_is_sent_there(self):
        known = SimpleNamespace(server="http://192.0.2.10:8760")
        for more in ((), ("install",)):
            with mock.patch.object(pairing, "load", lambda dirs: known):
                self.assertEqual(self.run_command(*more), (1, "", (
                    "jobos: this computer sends its recordings to the JobOS server at "
                    "http://192.0.2.10:8760, and the words in them are read there: run `jobos "
                    "words` on that computer.\n")))
        for server, records in (("http://127.0.0.1:8760", False), (known.server, True)):
            if records:
                Store(run.store_path(self.dirs)).close()
            with self.subTest(server), mock.patch.object(
                    pairing, "load", lambda dirs: SimpleNamespace(server=server)):
                self.assertEqual(self.run_command()[1].partition("\n")[0], NO_SCREENS)

    def test_where_the_command_cannot_run_the_line_it_prints_it_and_says_why(self):
        both = "--with rapidocr==3.10.1 --with onnxruntime --with faster-whisper"
        line = f"uv tool install --python 3.13 {both} {SOURCE}"

        def pip():
            self.pip = True

        def no_receipt():
            (self.tool / "uv-receipt.toml").unlink()

        def odd_receipt():
            self.holds('{ name = "later", of-later = "/opt/one" }')

        def other_python():
            patch = mock.patch.object(engines, "_python", lambda: "3.14")
            patch.start()
            self.addCleanup(patch.stop)

        for how, why, printed in (
                (pip, "This JobOS was not installed with uv: the Python that runs it has pip",
                 "-m pip install rapidocr==3.10.1 onnxruntime faster-whisper"),
                (no_receipt, f"This JobOS was not installed with uv, whose receipt is not in "
                             f"{self.tool}.", line),
                (odd_receipt, f"JobOS cannot read uv's receipt in {self.tool}, so it cannot tell",
                 line),
                (other_python, "This JobOS runs on Python 3.14, and the packages are built for "
                               "3.13: uv installs JobOS anew for them.", line)):
            with self.subTest(how.__name__):
                self.pip = False
                self.holds()
                how()
                code, out, err = self.run_command()
                self.assertEqual((code, err), (1, ""))
                self.assertIn(f"\n{why}", out)
                self.assertIn(printed, out)
                self.assertNotIn("jobos words install", out)
                code, out, err = self.run_command("install")
                self.assertEqual((code, out), (1, ""))
                self.assertTrue(err.startswith(f"jobos: {why}"), err)
                self.assertIn(printed, err)
                self.assertEqual(self.asked(), [])

    def test_the_line_is_forced_where_uv_has_lost_its_receipt_of_this_jobos(self):
        """uv takes the command of such a JobOS for another program's. Without `--force` it says so
        and removes the environment, and with that JobOS."""
        (self.tool / "uv-receipt.toml").unlink()
        both = "--with rapidocr==3.10.1 --with onnxruntime --with faster-whisper"
        for tools, why, forced in (
                (self.tool.parent, "uv has lost its receipt of this JobOS, and installs JobOS anew "
                                   "for the packages.", "--force "),
                (self.tmp, "This JobOS was not installed with uv, whose receipt is not in "
                           f"{self.tool}.", "")):
            line = f"uv tool install --python 3.13 {forced}{both} {SOURCE}"
            with self.subTest(tools=tools), mock.patch.dict(os.environ,
                                                            {"UV_TOOL_DIR": str(tools)}):
                for words, printed in (((), 1), (("install",), 2)):
                    done = self.run_command(*words)
                    self.assertEqual((done[0], self.asked()), (1, []))
                    self.assertIn(why, done[printed])
                    # Alone: a word behind it would be a package more for uv.
                    self.assertIn(f"what is missing:\n\n    {line}\n\nuv installs what that line "
                                  "names and nothing else", done[printed])

    def test_what_jobos_was_installed_from_has_to_be_known(self):
        with installed({"url": "ftp://example.com/jobos.tar.gz", "archive_info": {}}):
            code, out, err = self.run_command("install")
        self.assertEqual((code, self.asked()), (1, []))
        self.assertIn("JobOS cannot tell what it was installed from.", err)

    def test_without_uv_the_line_is_printed(self):
        with mock.patch.object(update, "_uv", lambda: None):
            code, out, err = self.run_command("install")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("jobos: uv, which installed JobOS, was not found"), err)
        self.assertIn(" --with faster-whisper ", err)


class Lost(Case):
    """What an update says where words were read before and nothing reads them any more
    (`words.lost`): an install over JobOS had uv remove what was beside it."""

    BEFORE = ("Such words were read here before. An install over JobOS, unlike an update, leaves "
              "out what was installed beside it. What is recorded until they are read again is "
              "read afterward{}.")

    def test_both_are_named_with_what_brings_them_back(self):
        were_read(self.dirs, "screens", "calls")
        for days, said in ((None, "7 days"), (3, "3 days"), (1, "day")):
            with self.subTest(days=days):
                self.settings(screen_text={"back_days": days} if days else {})
                screens, calls, before, *way = words.lost(self.dirs)
                self.assertEqual((screens, calls), (NO_SCREENS, NO_CALLS))
                self.assertEqual(before, self.BEFORE.format(f", of the screens the last {said}"))
                self.assertEqual("\n".join([screens, calls, *way]) + "\n", self.run_command()[1],
                                 "`jobos words` says the same of them")

    def test_of_one_that_was_never_read_nothing_is_said(self):
        were_read(self.dirs, "calls")
        calls, before, way = words.lost(self.dirs)
        self.assertEqual((calls, before), (NO_CALLS, self.BEFORE.format("")))
        self.assertTrue(way.startswith("`jobos words install calls` brings it. About "), way)

    def test_nothing_is_said_where_no_word_was_read_before(self):
        self.assertEqual(words.lost(self.dirs), [])
        self.assertFalse(run.store_path(self.dirs).exists())
        were_read(self.dirs)
        self.assertEqual(words.lost(self.dirs), [])

    def test_nothing_is_said_of_what_is_read_still_or_is_turned_off(self):
        were_read(self.dirs, "screens", "calls")
        self.puts("rapidocr", "onnxruntime")
        self.assertEqual(words.lost(self.dirs)[0], NO_CALLS)
        self.settings(transcribe={"engine": "off"})
        self.assertEqual(words.lost(self.dirs), [])

    def test_what_the_command_does_not_bring_is_named_without_it(self):
        were_read(self.dirs, "calls")
        self.settings(transcribe={"engine": "of-a-package"})
        what, before = words.lost(self.dirs)
        self.assertIn("'of-a-package'", what)
        self.assertEqual(before, self.BEFORE.format(""))

    def test_records_that_this_jobos_cannot_open_say_nothing(self):
        run.store_path(self.dirs).write_text("no records", encoding="utf-8")
        self.assertEqual(words.lost(self.dirs), [])


class Beside(Case):
    """A JobOS that has two packages beside it already."""

    def setUp(self):
        super().setUp()
        self.puts("jobos_pass_minutes")
        self.holds(MINUTES, '{ name = "jobos-pass-days", specifier = ">=2" }')
        self.before = ["jobos_pass_minutes"]


class Installs(Beside):
    TOOL = ["--with-editable", "/opt/minutes", "--with", "jobos-pass-days>=2"]

    def test_it_runs_the_line_with_what_uv_holds_already_and_loses_no_package(self):
        line, places = (engines.line_for(*text_engines.PACKAGES, engines.PACKAGE),
                        about.line_start())
        code, out, err = self.run_command("install")
        self.assertEqual((code, err), (0, ""), out)
        three = ["--with", "rapidocr==3.10.1", "--with", "onnxruntime", "--with", "faster-whisper"]
        placed = ["tool", "install", "--python", "3.13", *self.TOOL, *three, SOURCE]
        self.assertEqual(line, f"{places}uv {' '.join(map(engines._quoted, placed))}")
        self.assertEqual(self.asked(), [
            ["pip", "install", "--target", "ASIDE", "--python", sys.executable,
             "rapidocr==3.10.1", "onnxruntime", "faster-whisper"],
            ["tool", "install", "--offline", "--python", str(self.python), *placed[4:]]])
        self.assertTrue((self.site / "jobos_pass_minutes").is_dir())
        held = (self.tool / "uv-receipt.toml").read_text(encoding="utf-8")
        for entry in ("name = 'jobos-pass-minutes', editable = '/opt/minutes'",
                      'name = "jobos-pass-days", specifier = ">=2"', 'name = "faster-whisper"',
                      'name = "rapidocr", specifier = "==3.10.1"'):
            self.assertIn(entry, held)
        self.assertEqual(list(self.dirs.state.glob("words-*")), [])

    def test_where_windows_judges_programs_no_package_is_a_new_one(self):
        """Neither of those that are tried, nor of those that come beside JobOS, nor by the line
        that a person runs. What is there already may be too new, so uv chooses all anew."""
        with mock.patch.object(app_control, "state", lambda: app_control.ON):
            limit = app_control.of_age()
            line = engines.line_for(engines.PACKAGE)
            code, out, err = self.run_command("install", "calls")
        self.assertEqual((code, err), (0, ""), out)
        fetched, placed = self.asked()
        self.assertEqual(fetched[:4], ["pip", "install", *limit])
        self.assertEqual(placed[5:8], [*limit, "--reinstall"])
        self.assertIn(f" --python 3.13 {' '.join(limit)} --reinstall ", line)

    def test_without_the_python_that_jobos_was_made_from_its_version_is_named(self):
        self.python.unlink()
        self.assertEqual(self.run_command("install", "calls")[0], 0)
        self.assertEqual(self.asked()[-1][2:5], ["--offline", "--python", "3.13"])

    def test_what_a_killed_one_left_goes_with_the_next(self):
        """However young it is: the system gave up the lock when that one ended."""
        (self.dirs.state / "words-abcd_123" / "rapidocr").mkdir(parents=True)
        (self.dirs.state / "words-of-somebody").mkdir()
        self.assertEqual(self.run_command("install")[0], 0)
        self.assertEqual([path.name for path in self.dirs.state.glob("words-*")],
                         ["words-of-somebody"])

    def test_only_one_works_at_a_time(self):
        """Another one that works in its directory keeps that and its log."""
        self.puts("rapidocr", "onnxruntime")
        self.holds('{ name = "rapidocr", specifier = "==3.10.1" }', '{ name = "onnxruntime" }')
        theirs, log = self.dirs.state / "words-abcd_123", self.dirs.state / "words.log"
        theirs.mkdir(parents=True)
        log.write_text("theirs", encoding="utf-8")
        with supervisor.claim(self.dirs.state, words.LOCK):
            code, out, err = self.run_command("install")
        self.assertEqual((code, err), (1, f"jobos: {AT_IT}\n"))
        self.assertEqual((self.asked(), theirs.is_dir(), log.read_text(encoding="utf-8")),
                         ([], True, "theirs"))
        self.assertEqual(self.run_command("install")[0], 0)

    def test_the_uninstall_knows_everything_that_the_install_writes(self):
        """Also the directory that is left where the command was killed."""
        self.assertEqual(self.run_command("install")[0], 0)
        first = (self.tmp / "asked").read_text(encoding="utf-8").splitlines()[0]
        Path(json.loads(first)[3], "rapidocr").mkdir(parents=True)
        found = {Path(one.path).name: one.what for one in own_files.walk(self.dirs)}
        self.assertEqual(found["words.log"], own_files.Class.WORKING)
        self.assertNotIn(own_files.Class.UNKNOWN, found.values(), found)

    def test_an_update_keeps_what_was_installed(self):
        """`jobos update` asks uv to upgrade JobOS. An install that does not name them would
        remove them."""
        self.assertEqual(self.run_command("install")[0], 0)
        there = sorted(path.name for path in self.site.iterdir())
        asked = subprocess.run([*update._uv(), *update.UPGRADE], capture_output=True, text=True,
                               env={**os.environ, **network.for_uv(), **about.tool_places()})
        self.assertEqual((asked.returncode, asked.stderr), (0, ""))
        self.assertEqual(sorted(path.name for path in self.site.iterdir()), there)
        self.assertEqual(self.run_command(), (0, f"{SCREENS}\n{CALLS}\n", ""))

    def test_the_steps_are_said_as_they_begin(self):
        code, out, _ = self.run_command("install")
        steps = ["About 730 MB are fetched for it, and 1.1 GB of the disk are taken.",
                 "Fetching the packages ...",
                 "Trying the recognizer for the screens on a picture ...",
                 "Fetching the model for calls and trying the recognizer for calls on a second of "
                 "silence ...", "Putting beside JobOS what works ...",
                 "Trying what was put beside JobOS ..."]
        places = [out.find(step) for step in steps]
        self.assertNotIn(-1, places, out)
        self.assertEqual(places, sorted(places))

    def test_a_computer_with_little_memory_is_told_what_that_means(self):
        tells(self.tmp / "meminfo", 0)
        for words, need in (((), "1.0"), (("install",), "1.0"), (("install", "screens"), "0.8")):
            with self.subTest(words):
                self.setUp()
                tells(self.tmp / "meminfo", 0)
                _, out, _ = self.run_command(*words)
                self.assertIn("of the disk are taken. This computer has 4.1 GB of memory and no "
                              f"swap, so the words are read only while {need} GB of it are free: ",
                              out)

    def test_one_kind_alone(self):
        code, out, err = self.run_command("install", "screens")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual([word for words in self.asked() for word in words
                          if "whisper" in word], [])
        self.assertIn("About 160 MB are fetched for it, and 400 MB of the disk are taken.", out)
        self.assertIn(f"\n{SCREENS}\n", out)
        self.assertNotIn("calls", out.partition(words.ALONE)[2])

    def test_what_uv_has_no_more_in_its_cache_it_fetches(self):
        self.mode(cache="gone")
        code, out, err = self.run_command("install")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual([words[:3] for words in self.asked()[1:]],
                         [["tool", "install", "--offline"], ["tool", "install", "--python"]])

    def test_without_a_network_jobos_is_as_it_was(self):
        self.mode(fetch="the network is unreachable")
        code, out, err = self.run_command("install")
        self.assertEqual(code, 1)
        self.assertUntouched()
        self.assertEqual(err, (
            "jobos: the recognizer for the screens and the recognizer for calls are not installed. "
            "uv did not fetch the packages. uv said: error: Failed to fetch: "
            "`https://index.example/simple/` cause: the network is unreachable\n"
            "jobos: Nothing of JobOS was changed, and what runs goes on. `jobos words install` "
            "tries it again.\n"))
        self.assertIn("error: Failed", (self.dirs.state / "words.log").read_text("utf-8"))

    def test_one_that_is_there_is_tried_where_the_other_does_not_come(self):
        self.puts("rapidocr", "onnxruntime")
        self.holds(MINUTES, '{ name = "rapidocr" }', '{ name = "onnxruntime" }')
        self.mode(fetch="the network is unreachable")
        code, out, err = self.run_command("install")
        self.assertEqual(code, 1)
        self.assertIn(f"\n{SCREENS}\n", out)
        self.assertTrue(err.startswith("jobos: the recognizer for calls is not installed. uv did "
                                       "not fetch the packages. "), err)

    def leaves_out(self, mode, why):
        with mock.patch.dict(os.environ, STAND_IN_SCREENS=mode):
            code, out, err = self.run_command("install")
        self.assertEqual(code, 1)
        self.assertIn(f"\n{CALLS}\n", out)
        self.assertNotIn(SCREENS, out)
        self.assertEqual(err, f"jobos: the recognizer for the screens is not installed. {why}\n"
                              "jobos: `jobos words install` tries it again.\n")
        self.assertNotIn("rapidocr", json.dumps(self.asked()[-1]))
        self.assertIn("faster-whisper", self.asked()[-1])
        self.assertFalse((self.site / "rapidocr").exists())

    def test_one_that_cannot_be_loaded_is_left_out_and_the_other_installed(self):
        self.leaves_out("import", "rapidocr could not be loaded: ImportError: a library was not "
                                  "found.")

    def test_one_that_reads_nothing_is_left_out_and_the_other_installed(self):
        self.leaves_out("blind", "rapidocr reads none of the words in the picture that JobOS "
                                 "tries it with.")

    def test_a_model_that_does_not_come_costs_nothing_and_leaves_no_half_file(self):
        other = self.hub / "models--Systran--faster-whisper-small" / "blobs" / "9.incomplete"
        other.parent.mkdir(parents=True)
        other.write_bytes(b"of another program")
        with mock.patch.dict(os.environ, STAND_IN_CALLS="no network"):
            code, out, err = self.run_command("install", "calls")
        self.assertEqual(code, 1)
        self.assertUntouched()
        self.assertTrue(err.startswith(
            "jobos: the recognizer for calls is not installed. The model small could not be "
            "fetched: ConnectionError: the network is unreachable.\n"), err)
        self.assertEqual([path.name for path in self.hub.rglob("*.incomplete")], ["9.incomplete"])

    def test_an_error_on_the_silence_is_told(self):
        with mock.patch.dict(os.environ, STAND_IN_CALLS="deaf"):
            code, out, err = self.run_command("install", "calls")
        self.assertEqual(code, 1)
        self.assertIn("faster-whisper failed on a second of silence: ValueError: no such option.",
                      err)

    @unittest.skipIf(os.name == "nt", "Windows has no signals that end a process")
    def test_a_recognizer_that_ends_its_process_is_told_of(self):
        with mock.patch.dict(os.environ, STAND_IN_CALLS="killed"):
            code, out, err = self.run_command("install", "calls")
        self.assertEqual(code, 1)
        self.assertIn("The process that tried the recognizer was ended by the signal SIGKILL. What "
                      f"it said last is in {self.dirs.state / 'words.log'}.", err)

    @unittest.skipIf(os.name == "nt", "Windows has no signals that end a process")
    def test_one_that_linux_ended_for_want_of_memory_says_so(self):
        tells(self.tmp / "meminfo", 0)
        with mock.patch.dict(os.environ, STAND_IN_CALLS="killed"):
            code, out, err = self.run_command("install", "calls")
        self.assertEqual(code, 1)
        self.assertIn("The memory of this computer ran out while the recognizer was tried. With "
                      "fewer programs open there is more of it.\n", err)
        self.assertUntouched()

    def test_where_uv_cannot_put_them_beside_jobos_it_says_so(self):
        self.mode(beside="the disk is full")
        code, out, err = self.run_command("install")
        self.assertEqual(code, 1)
        self.assertIn("uv did not put the packages beside JobOS. uv said: error: the disk is full\n"
                      "jobos: Nothing of JobOS was changed", err)

    def test_what_fails_beside_jobos_only_is_told_as_there(self):
        """As where another package beside JobOS brings another library."""
        real = words.Install._try

        def tries(self, kind, aside):
            return real(self, kind, aside) or (None if aside else "It fails here.")

        with mock.patch.object(words.Install, "_try", tries):
            code, out, err = self.run_command("install", "calls")
        self.assertEqual((code, err), (1, (
            "jobos: the recognizer for calls was put beside JobOS and does not work there. It "
            "fails here.\njobos: `jobos words install` tries it again.\n")))
        self.assertNotIn(CALLS, out)

    def test_what_is_there_is_tried_and_nothing_is_fetched(self):
        self.run_command("install")
        (self.tmp / "asked").unlink()
        code, out, err = self.run_command("install")
        self.assertEqual((code, err, self.asked()), (0, "", []))
        self.assertNotIn("fetched for it", out)
        self.assertTrue(out.endswith(f"\n{SCREENS}\n{CALLS}\n"), out)
        with mock.patch.dict(os.environ, STAND_IN_SCREENS="blind"):
            code, out, err = self.run_command("install")
        self.assertEqual((code, err), (1, (
            "jobos: the recognizer for the screens is installed and does not work. rapidocr is "
            "installed, and reads none of the words in the picture that JobOS tries it with.\n"
            "jobos: `jobos words install` tries it again.\n")))

    def test_only_the_model_is_fetched_where_it_alone_is_missing(self):
        self.puts("faster_whisper")
        self.holds('{ name = "faster-whisper" }')
        code, out, err = self.run_command("install", "calls")
        self.assertEqual((code, err, self.asked()), (0, "", []))
        self.assertIn("About 490 MB are fetched for it, and 490 MB of the disk are taken.", out)

    def test_what_an_install_that_broke_off_left_is_installed_again(self):
        """uv was ended while it put the packages beside JobOS: they can be imported, and uv's
        receipt does not know them."""
        self.puts("rapidocr", "onnxruntime", "faster_whisper")
        code, out, err = self.run_command("install")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual([words[0] for words in self.asked()], ["pip", "tool"])

    def test_a_damaged_model_of_the_screens_is_installed_anew(self):
        self.run_command("install", "screens")
        (self.site / "rapidocr" / "models" / text_engines.Rapidocr.MODELS[0]).write_bytes(b"")
        (self.tmp / "asked").unlink()
        code, out, err = self.run_command("install", "screens")
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("--reinstall-package", self.asked()[-1])


class BrokenOff(Beside):
    """Ctrl-C, which reaches the command and not the programs that it has started."""

    def interrupt(self, step, asked=0):
        """The command, for which the person presses Ctrl-C in this step, once uv was asked so many
        times. A program that is told to end has longer for it than the test has patience."""
        def follow(work, terminal):
            while work.step != step or len(self.asked()) < asked:
                if work.done.wait(0.01):
                    raise AssertionError(f"there was no step {step}")
            self.work = work
            self.held = supervisor.claimed(self.dirs.state, words.LOCK)
            raise KeyboardInterrupt

        with mock.patch.object(words, "follow", follow), \
                mock.patch.object(words, "END_SECONDS", 100):
            begun = time.monotonic()
            answer = self.run_command("install")
            self.assertLess(time.monotonic() - begun, 40)
        return answer

    def test_while_uv_fetches_nothing_is_left(self):
        self.mode(fetching=60)
        code, out, err = self.interrupt("packages", asked=1)
        self.assertEqual((code, err), (1, (
            "\njobos: the install was broken off. Nothing of JobOS was changed, and what runs goes "
            "on. `jobos words install` begins again, and does not fetch again what uv has "
            "whole.\n")))
        self.assertTrue(self.work.done.is_set())
        self.assertUntouched()

    def test_while_the_model_is_fetched_nothing_is_left(self):
        with mock.patch.dict(os.environ, STAND_IN_CALLS="slow"):
            code, out, err = self.interrupt("calls")
        self.assertEqual(code, 1)
        self.assertUntouched()
        self.assertEqual(list(self.hub.rglob("*.incomplete")), [])

    def test_the_second_step_comes_to_its_end(self):
        self.mode(placing=1)
        code, out, err = self.interrupt("beside", asked=2)
        self.assertEqual((code, err), (1, (
            "\njobos: the install was broken off. What reads the words is beside JobOS by now, and "
            "`jobos words install` tries it.\n")))
        self.assertEqual(len(self.asked()), 2, "uv was not cut off and asked once more")
        self.assertIs(self.held, True, "nobody else begins until the second step is done")
        self.assertTrue((self.site / "rapidocr").is_dir())
        self.assertIn("rapidocr", (self.tool / "uv-receipt.toml").read_text("utf-8"))
        self.assertEqual(self.run_command()[0], 0)

    def test_nothing_is_started_after_the_end(self):
        work = words.Install(self.dirs, {}, words.Plan((), (), None, None), [])
        work.stop()
        with self.assertRaises(words._Stopped):
            work._run([sys.executable, str(self.tmp / "uv.py")], print)
        self.assertEqual(self.asked(), [])

    def test_the_command_ends_as_by_ctrl_c_where_it_is_told_to_end(self):
        """As by a tool that ends what it has started, or a terminal that is closed."""
        with mock.patch.object(words, "install", side_effect=AssertionError) as install, \
                mock.patch.object(update, "_ends_as_by_ctrl_c") as ends, \
                self.assertRaises(AssertionError):
            self.run_command("install")
        self.assertEqual((ends.call_count, install.call_count), (1, 1))


class Windows(Beside):
    """On Windows, where the second step is that of the window (`tests.test_words_window`). Nobody
    is at the terminal, unless a test says so."""

    def setUp(self):
        super().setUp()
        self.system, self.put, self.hindered, self.status = "win32", [], None, 0
        self.at_the_terminal = False
        for owner, name, value in (
                (update, "hindered_beside", lambda dirs: self.hindered),
                (update, "put_beside", self.put_beside),
                (setup.Terminal, "interactive", lambda terminal: self.at_the_terminal)):
            patch = mock.patch.object(owner, name, value)
            patch.start()
            self.addCleanup(patch.stop)


    def put_beside(self, dirs, beside, say):
        """The stand-in for the window. What it says goes through the terminal, which breaks a
        long sentence between its words."""
        self.assertIsInstance(say.__self__, setup.Terminal)
        self.put.append(beside)
        return self.status


class InAWindow(Windows):
    def test_the_window_gets_what_works_and_nothing_beside_jobos_has_changed_by_then(self):
        code, out, err = self.run_command("install")
        self.assertEqual((code, err), (0, ""), out)
        self.assertUntouched()
        three = ["--with", "rapidocr==3.10.1", "--with", "onnxruntime", "--with", "faster-whisper"]
        self.assertEqual(self.put, [update.Beside(
            ["tool", "install", "--python", str(self.python), *Installs.TOOL, *three, SOURCE],
            ["words", "install", "--placed"])])
        self.assertNotIn(SCREENS, out)
        self.assertNotIn("The server finds them", out)

    def test_what_does_not_work_does_not_get_there(self):
        with mock.patch.dict(os.environ, STAND_IN_SCREENS="blind"):
            code, out, err = self.run_command("install")
        self.assertEqual(code, 1)
        [(asks, then)] = self.put
        self.assertNotIn("rapidocr==3.10.1", asks)
        self.assertEqual(then, ["words", "install", "calls", "--placed"])
        self.assertTrue(err.startswith("jobos: the recognizer for the screens is not installed."))
        self.assertTrue(err.endswith("\njobos: `jobos words install` tries it again.\n"), err)

    def test_where_nothing_works_no_window_opens(self):
        self.mode(fetch="the network is unreachable")
        code, out, err = self.run_command("install")
        self.assertEqual((code, self.put), (1, []))
        self.assertIn("\njobos: Nothing of JobOS was changed, and what runs goes on. ", err)

    def test_what_the_window_comes_to_is_the_status(self):
        self.status = 1
        self.assertEqual(self.run_command("install")[0], 1)

    def test_a_windows_without_the_runtime_that_the_packages_need_is_told_of_it_first(self):
        """As a new Windows 11 is. Both recognizers would be fetched and then fail."""
        self.at_the_terminal = True
        with mock.patch.object(engines, "has_runtime", lambda: False), \
                mock.patch.object(words.programs, "find", lambda name: None), \
                mock.patch.object(setup.Terminal, "choose", side_effect=AssertionError):
            self.assertEqual(self.run_command("install"), (1, "", (
                "jobos: What reads the words needs Microsoft's Visual C++ runtime, and this "
                "Windows does not have it. Nothing was fetched. Microsoft's installer at "
                "https://aka.ms/vs/17/release/vc_redist.x64.exe installs it, and Windows asks for "
                "your consent then. After that, `jobos words install` brings the rest.\n")),
                "no line of a winget that is not there, and no question about it")
        self.assertEqual((self.asked(), self.put), ([], []))

    def test_what_is_in_the_way_is_said_before_anything_is_fetched(self):
        self.hindered = "Windows cannot replace a program that runs."
        self.assertEqual(self.run_command("install"),
                         (1, "", "jobos: Windows cannot replace a program that runs.\n"))
        self.assertEqual((self.asked(), self.put), ([], []))

    def test_another_install_that_is_at_work_is_named_before_anything_else(self):
        """The programs of that one run from the directory of JobOS as well, and what it has fetched
        can be what the room is missing for."""
        self.hindered = "Windows cannot replace a program that runs."
        for free in (10**12, 10**9):
            self.free = free
            with self.subTest(free=free), supervisor.claim(self.dirs.state, words.LOCK):
                self.assertEqual(self.run_command("install"), (1, "", f"jobos: {AT_IT}\n"))
        self.assertEqual((self.asked(), self.put), ([], []))
        self.free = 10**12
        self.assertEqual(self.run_command("install"), (1, "", f"jobos: {self.hindered}\n"),
                         "once that one has ended")

    def test_at_the_end_of_the_window_it_is_tried_where_it_is_now(self):
        self.puts("rapidocr", "onnxruntime", "faster_whisper")
        self.holds('{ name = "rapidocr" }', '{ name = "onnxruntime" }',
                   '{ name = "faster-whisper" }')
        self.hindered = "What runs is in the way of a second window only."
        code, out, err = self.run_command("install", "--placed")
        self.assertEqual((code, err, self.asked(), self.put), (0, "", [], []))
        self.assertTrue(out.endswith(f"\n{SCREENS}\n{CALLS}\n"), out)

    def test_the_end_of_the_window_opens_no_other_one(self):
        code, out, err = self.run_command("install", "--placed")
        self.assertEqual((code, self.asked(), self.put), (1, [], []))
        self.assertTrue(err.startswith("jobos: uv has ended well, and what reads the words is not "
                                       "beside JobOS. So nothing was installed. "), err)


class ThePageAgain(Windows):
    """The end of the window where the setup had opened the server's page. The server that answers
    again and the browser are stand-ins."""

    SAID = ("The page opens in your browser once more, because JobOS's server has started "
            "again.\n")

    def setUp(self):
        super().setUp()
        self.puts("rapidocr", "onnxruntime", "faster_whisper")
        self.holds('{ name = "rapidocr" }', '{ name = "onnxruntime" }',
                   '{ name = "faster-whisper" }')
        store = Store(run.store_path(self.dirs))
        store.add_job("acme", "Acme Ltd")
        store.close()
        known = SimpleNamespace(server="http://127.0.0.1:8760",
                                job={"slug": "acme", "name": "Acme Ltd"})
        here = {"host": "127.0.0.1", "port": 8760}
        self.looks, self.opened, self.starts_one = [None, None, here], [], True
        for owner, name, value in (
                (pairing, "load", lambda dirs: known),
                (running, "find", self.find), (autostart, "POLL_SECONDS", 0.001),
                (page, "address", lambda host, port, *_: f"http://{host}:{port}/#ticket=new"),
                (webbrowser, "open", self.browser)):
            patch = mock.patch.object(owner, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def find(self, dirs):
        """What each look for the server finds. The last one holds from then on."""
        return self.looks.pop(0) if len(self.looks) > 1 else self.looks[0]

    def browser(self, address):
        self.opened.append(address)
        return self.starts_one

    def ends(self, *more):
        return self.run_command("install", "--placed", *more)

    def test_it_opens_at_the_very_end_once_the_server_answers(self):
        days = [time.strftime("%Y-%m-%d")]
        code, out, err = self.ends("--page-again")
        days.append(time.strftime("%Y-%m-%d"))
        self.assertEqual((code, err), (0, ""), out)
        self.assertTrue(out.endswith(f"\n{SCREENS}\n{CALLS}\n{self.SAID}"), out)
        [address] = self.opened
        self.assertIn(address, ["http://127.0.0.1:8760/#ticket=new&job=acme&view=timeline&day="
                                f"{day}" for day in days])

    def test_without_that_word_no_page_opens(self):
        """As where the setup had opened none, and after `jobos words install` typed by hand."""
        code, out, err = self.ends()
        self.assertEqual((code, err, self.opened), (0, "", []))
        self.assertTrue(out.endswith(f"\n{SCREENS}\n{CALLS}\n"), out)

    def test_where_no_browser_starts_the_install_has_come_out_well(self):
        self.starts_one = False
        code, out, err = self.ends("--page-again")
        self.assertEqual((code, len(self.opened)), (0, 1))
        self.assertEqual(err, "jobos: no browser could be started. `jobos server page` prints an "
                              "address to open in one\n")
        self.assertNotIn(self.SAID, out)

    def test_where_the_server_does_not_come_back_the_command_for_later_is_named(self):
        self.looks = [None]
        with mock.patch.object(setup, "WAIT_SECONDS", 0.02):
            code, out, err = self.ends("--page-again")
        self.assertEqual((code, err, self.opened), (0, "", []))
        self.assertTrue(out.endswith(
            f"\n{CALLS}\nJobOS's server does not answer yet. Once it does, `jobos server page "
            "--open` opens its page.\n"), out)

    def test_where_the_install_has_failed_nothing_is_said_of_the_page(self):
        with mock.patch.dict(os.environ, STAND_IN_SCREENS="blind"):
            code, out, err = self.ends("--page-again")
        self.assertEqual((code, self.opened, len(self.looks)), (1, [], 3), err)
        self.assertNotIn("page", out + err)

    def test_the_help_names_no_word_of_the_windows(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(["words", "install", "--help"])
        self.assertNotRegex(out.getvalue(), "--(placed|page-again)")


WINGET = """
import sys
from pathlib import Path

here = Path(__file__).parent
(here / "winget").write_text(" ".join(sys.argv[1:]), encoding="utf-8")
if not (here / "refused").exists():
    (here / "runtime").touch()
"""


class Runtime(Windows):
    """A Windows without Microsoft's Visual C++ runtime, somebody at its terminal, and a stand-in
    for winget."""

    LINE = "install Microsoft.VCRedist.2015+.x64 --source winget"

    def setUp(self):
        super().setUp()
        (self.tmp / "winget.py").write_text(WINGET, encoding="utf-8")
        self.winget = [sys.executable, "-B", str(self.tmp / "winget.py")]
        self.at_the_terminal, self.questions, self.answer = True, [], 0

        def choose(terminal, question, choices, default=0):
            self.questions.append((question, choices, default))
            if isinstance(self.answer, type):
                raise self.answer
            return default if self.answer is None else self.answer

        for owner, name, value in (
                (engines, "has_runtime", lambda: (self.tmp / "runtime").exists()),
                (engines.programs, "find", lambda name: self.winget and self.winget[0]),
                (words, "_winget", lambda: self.winget), (setup.Terminal, "choose", choose)):
            patch = mock.patch.object(owner, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def ran(self):
        """What winget was told, or None."""
        said = self.tmp / "winget"
        return said.read_text(encoding="utf-8") if said.exists() else None

    def assertNothing(self, asked):
        """The runtime is named and nothing was fetched. `asked` is how often it was asked for."""
        code, out, err = self.run_command("install")
        self.assertEqual((code, err), (1, f"jobos: {words.no_runtime()}\n"))
        self.assertIn(f"Nothing was fetched. `winget {self.LINE}` installs it" if self.winget else
                      "Nothing was fetched. Microsoft's installer at https://aka.ms/", err)
        self.assertEqual((self.asked(), self.put, len(self.questions)), ([], [], asked))

    def test_after_a_yes_winget_installs_it_and_the_install_goes_on_by_itself(self):
        code, out, err = self.run_command("install")
        self.assertEqual((code, err), (0, ""), out)
        [(question, choices, default)] = self.questions
        for said in ("the Visual C++ runtime, a part of Microsoft's", "for the whole computer",
                     "Windows asks for your consent",
                     "without it JobOS records, and no words are read"):
            self.assertIn(said, question)
        self.assertEqual(choices[default], "Yes, install Microsoft's Visual C++ runtime.",
                         "whoever is asked has chosen the words")
        self.assertEqual(self.ran(), self.LINE, "nothing is accepted for the person")
        self.assertEqual(len(self.put), 1)

    def test_enter_is_a_yes(self):
        self.answer = None
        self.assertEqual(self.run_command("install")[0], 0)
        self.assertEqual(self.ran(), self.LINE)

    def test_after_a_no_winget_is_not_started(self):
        self.answer = 1
        self.assertNothing(1)
        self.assertIsNone(self.ran())

    def test_where_winget_does_not_bring_it_the_line_is_named(self):
        """As after a no to the question of Windows, or without a network."""
        (self.tmp / "refused").touch()
        self.assertNothing(1)
        self.assertEqual(self.ran(), self.LINE)
        self.winget = [str(self.tmp / "gone.exe")]
        self.assertNothing(2)

    def test_without_winget_or_without_somebody_to_ask_the_line_is_named(self):
        self.at_the_terminal = False
        self.assertNothing(0)
        self.at_the_terminal, self.winget = True, None
        self.assertNothing(0)
        self.assertIsNone(self.ran())

    def test_a_question_that_is_left_ends_the_command(self):
        for self.answer in (KeyboardInterrupt, EOFError):
            code, out, err = self.run_command("install")
            self.assertEqual((code, err, self.asked()), (
                1, "\njobos: nothing was fetched. `jobos words install` begins again.\n", []))

    def test_where_it_is_there_or_nothing_is_to_be_installed_nobody_is_asked(self):
        (self.tmp / "runtime").touch()
        self.assertEqual(self.run_command("install")[0], 0)
        (self.tmp / "runtime").unlink()
        self.puts("rapidocr", "onnxruntime", "faster_whisper")
        self.holds('{ name = "rapidocr" }', '{ name = "onnxruntime" }',
                   '{ name = "faster-whisper" }')
        self.assertEqual(self.run_command("install")[0], 0)
        self.assertEqual((self.questions, self.ran()), ([], None))


class Room(Case):
    def test_with_too_little_room_nothing_is_fetched(self):
        for free, enough in ((5_729_000_000, False), (5_730_000_000, True)):
            with self.subTest(free=free):
                self.free = free
                code, out, err = self.run_command("install")
                self.assertEqual((code == 0, bool(self.asked())), (enough, enough), err)
                if not enough:
                    self.assertRegex(err, r"^jobos: There is too little room for it: 5\.7 GB are "
                                     r"free on the disk of .+\. About 730 MB would be fetched, and "
                                     r"5\.0 GB are to stay free for the recordings\. Nothing was "
                                     r"fetched\.\n$")

    def test_each_disk_that_is_written_to_counts(self):
        """The nearest directory above one that is not there yet tells the disk."""
        for place in (self.tmp / "cache", self.tool, self.hub, self.dirs.state):
            place.mkdir(exist_ok=True)

            def usage(one, place=place):
                return SimpleNamespace(free=10 if Path(one) == place else 10**12)

            with self.subTest(place), mock.patch.object(shutil, "disk_usage", usage):
                self.assertIn(f"0 MB are free on the disk of {place}.",
                              self.run_command("install")[2])
        self.assertEqual(self.asked(), [])

    def test_where_the_disk_cannot_be_asked_the_install_goes_on(self):
        with mock.patch.object(shutil, "disk_usage", side_effect=OSError):
            self.assertEqual(self.run_command("install")[0], 0)


class Amounts(Case):
    def test_they_are_those_of_the_system_and_of_what_is_missing(self):
        settings = {}
        for system, arm, kinds, said in (
                ("linux", False, words.KINDS, (730, 1130)),
                ("linux", True, ("calls",), (580, 730)),
                ("darwin", True, words.KINDS, (660, 920)),
                ("darwin", False, ("screens",), (150, 440)),
                ("win32", False, words.KINDS, (690, 980)),
                ("freebsd14", False, ("screens",), (160, 400))):
            platform = "x-arm64" if arm else "x-x86_64"
            with self.subTest(system=system, kinds=kinds), mock.patch.object(
                    sys, "platform", system), mock.patch.object(
                    words.sysconfig, "get_platform", lambda: platform):
                found = words.stands(settings, self.dirs)
                self.assertEqual(words.plan(settings, kinds, found).megabytes(), said)

    def test_a_model_that_the_settings_name_is_said_without_its_size(self):
        self.settings(transcribe={"model": "large-v3"})
        self.assertIn("About 130 MB are fetched for it, and 390 MB of the disk are taken, and with "
                      "it the model large-v3 that the settings name, whose size JobOS does not "
                      "know.", self.run_command("install", "calls")[1])

    def test_a_model_in_a_directory_is_not_fetched(self):
        (self.tmp / "mine").mkdir()
        self.settings(transcribe={"model": str(self.tmp / "mine")})
        self.assertIn("About 130 MB are fetched for it, and 390 MB of the disk are taken.",
                      self.run_command("install", "calls")[1])

    def test_a_directory_with_the_name_of_the_model_is_not_the_model(self):
        """It lies where the command is run, and says nothing of what has to be fetched."""
        found = words.stands({}, self.dirs)
        with contextlib.chdir(self.tmp):
            Path("small").mkdir()
            self.assertEqual(words.plan({}, words.KINDS, found).model, "small")
            Path("small", "model.bin").touch()
            self.assertIsNone(words.plan({}, words.KINDS, found).model)


class Progress(Case):
    def install(self, settings=None):
        self.settings(**(settings or {}))
        found = words.stands(settings or {}, self.dirs)
        return words.Install(self.dirs, settings or {}, words.plan(settings or {}, words.KINDS,
                                                                   found), [])

    def test_it_counts_what_uv_says_has_arrived(self):
        work = self.install()
        work.step = "packages"
        for row in ("Resolved 35 packages in 771ms", "Downloading numpy (15.6MiB)",
                    "Downloading av (28.3MiB)", "Downloading small-one (512.0KiB)",
                    "Downloading odd (some)", " Downloaded numpy", " Downloaded small-one",
                    " Downloaded unknown"):
            work._of_uv(row)
        self.assertEqual(work.progress(), "Words: fetched 17 of 730 MB.")
        work._arrived = 1000
        self.assertEqual(work.progress(), "Words: fetched 240 of 730 MB.")

    def test_the_model_counts_behind_the_packages(self):
        work = self.install()
        work.step, work._arrived, work._model = "calls", 240, 100.4
        self.assertEqual(work.progress(), "Words: fetched 340 of 730 MB.")
        work._model = 0
        self.assertEqual(work.progress(), "Words: trying what reads them.")
        work._model, work.beside = 100.4, ["calls"]
        self.assertEqual(work.progress(), "Words: trying what reads them.")

    def test_without_the_size_of_the_model_the_whole_is_not_said(self):
        work = self.install({"transcribe": {"model": "large-v3"}})
        work.step, work._arrived, work._model = "calls", 240, 1200
        self.assertEqual(work.progress(), "Words: 1440 MB fetched.")

    def test_no_row_is_too_long_for_the_wait_of_the_setup(self):
        work = self.install()
        work._arrived = work._model = 999_999
        for step in ("packages", "screens", "calls", "beside", ""):
            work.step = step
            self.assertLessEqual(len(work.progress()), 34)

    def test_what_has_arrived_of_the_model_is_told_once_a_second(self):
        said = []
        (self.hub / "of another model").write_bytes(bytes(1_000_000))
        with words._watched("small", lambda **more: said.append(more["fetched"])):
            half = self.hub / "models--Systran--faster-whisper-small" / "blobs" / "1.incomplete"
            half.parent.mkdir(parents=True)
            half.write_bytes(bytes(3_000_000))
            deadline = time.monotonic() + 20
            while not said and time.monotonic() < deadline:
                time.sleep(0.05)
        self.assertEqual(said[0], 3.0)
        self.assertNotIn("model", [thread.name for thread in threading.enumerate()])

    def test_a_model_that_is_here_is_not_watched(self):
        whole = self.hub / "models--Systran--faster-whisper-small" / "snapshots" / "1"
        whole.mkdir(parents=True)
        (whole / "model.bin").write_bytes(b"")
        with mock.patch.object(threading, "Thread", side_effect=AssertionError), \
                words._watched("small", self.fail):
            pass


if __name__ == "__main__":
    unittest.main()
