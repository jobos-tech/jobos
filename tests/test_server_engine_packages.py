"""Engines that Python packages register: the registry, the one engine that is loaded, what
a broken one costs, the listing, and a transcript that a child process makes with one.

Nothing is installed here. An installed package is found through its metadata, a directory
`NAME-VERSION.dist-info` on the path that holds the files `METADATA` and `entry_points.txt`.
`Packages` writes such directories into a temporary one, with the modules that their entry
points name beside them, and puts it on the path for the length of one test. So
`importlib.metadata` reads here what it reads of a real package.
"""

import contextlib
import http.client
import importlib
import io
import json
import os
import sys
import tempfile
import threading
import tomllib
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, files, paths
from jobos.server import engines, run, transcribe
from jobos.server.store import Store
from tests import test_server_engines as built_in
from tests import test_server_transcribe as transcripts

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "jobos-engine-fixed"

ENGINE = '''"""A stand-in for the module of a package that registers engines.

Each time it is imported it adds its name to the file `imported` beside itself, each time
an engine is made the settings that were given to `made`, and each time an engine is asked
what it hears how it was asked to `heard`. The file `mode`, where there is one, says what
goes wrong.
"""
import json
from pathlib import Path

here = Path(__file__).parent


def note(name, line):
    with open(here / name, "a", encoding="utf-8") as notes:
        notes.write(line + "\\n")


def mode():
    try:
        return (here / "mode").read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


note("imported", __name__)
if mode() == "import fails":
    raise RuntimeError("the model file\\n   is damaged.")


class Engine:
    name = "a name of its own"
    model = "tiny-stand-in"

    def __init__(self, settings):
        note("made", json.dumps(settings, sort_keys=True))
        if mode() == "making fails":
            raise ValueError("the setting `voice` is not set")

    def missing(self):
        if mode() == "asking fails":
            raise OSError("the model cannot be looked for")
        return "The stand-in engine lacks its model." if mode() == "lacks" else None

    def transcribe(self, path, language, words):
        note("heard", json.dumps([Path(path).name, language, words]))
        if mode() == "hearing fails":
            raise RuntimeError("the model gave up")
        pieces = here / (Path(path).stem + ".json")
        if pieces.exists():
            return json.loads(pieces.read_text(encoding="utf-8"))
        return [{"start": 0.5, "end": 2, "text": " Good morning."}]


class Bare:
    """An engine with the two methods and nothing else."""

    def __init__(self, settings):
        pass

    def missing(self):
        return None

    def transcribe(self, path, language, words):
        return []


class Numbered(Bare):
    model = 3


class Deaf:
    """No engine: it cannot be asked what it hears."""

    transcribe = "later"

    def __init__(self, settings):
        pass

    def missing(self):
        return None


def nothing(settings):
    return None


WORD = "not something to call"
'''

PACKAGE = "jobos-engine-stand-in"
WHO = f"The engine stand-in of the package {PACKAGE} 1.0"
LACKS = ("No speech recognition is installed. Install it with: uv tool install --python "
         "3.13 --with faster-whisper "
         "https://github.com/jobos-tech/jobos/archive/refs/heads/main.tar.gz")
OFF = "Speech recognition is turned off: `transcribe.engine` is `off` in the server's settings."
UNREAD = ("The engines that installed packages register could not be read, so only the "
          "built-in ones are known: TypeError: Pair.__new__() missing 1 required positional "
          "argument: 'value'.")


@contextlib.contextmanager
def no_recognizer(before=None):
    """As on a computer that has neither the recognizer's package nor pip, with a JobOS
    whose metadata does not say what it was installed from. Nothing has to be done there
    before the line that installs the recognizer is run, unless `before` says what."""
    with mock.patch.object(engines, "_importable", lambda name: False), \
            built_in.installed(None), built_in.nothing_before(before):
        yield


class Packages:
    """Stand-ins for installed packages, for the length of one test.

    They are on the path of this process and, through `PYTHONPATH`, of the programs that it
    starts. The registry is as new for the test, as in a process that has just started, and
    afterward the path, the imported modules and the registry are what they were.
    """

    def __init__(self, case):
        self.case = case
        tmp = tempfile.TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.modules = set()
        fresh = mock.patch.object(engines, "_known", engines._Known())
        fresh.start()
        case.addCleanup(fresh.stop)
        case.addCleanup(self._forget)
        self.on_path(self.root)

    def on_path(self, directory):
        """Put a directory on the path of this process and of the programs it starts."""
        directory = str(directory)
        sys.path.insert(0, directory)
        self.case.addCleanup(self._off_path, directory)
        others = os.environ.get("PYTHONPATH")
        patch = mock.patch.dict(os.environ, {
            "PYTHONPATH": os.pathsep.join(filter(None, [directory, others]))})
        patch.start()
        self.case.addCleanup(patch.stop)
        importlib.invalidate_caches()

    def _off_path(self, directory):
        sys.path.remove(directory)
        sys.path_importer_cache.pop(directory, None)
        importlib.invalidate_caches()

    def _forget(self):
        for name in self.modules:
            sys.modules.pop(name, None)

    def add(self, package=PACKAGE, version="1.0", entries=None, modules=None, metadata=None,
            points=None):
        """Install a stand-in package: its metadata, and its modules beside it.

        `entries` are what it registers in the group, the name and the object of each.
        Without any it is the one entry `stand-in`, the engine of the stand-in module, and
        without `modules` that module is the one it brings. `metadata` and `points` give
        the two files of the metadata as they are to be, where a test needs them damaged.
        """
        if entries is None:
            entries = {"stand-in": "stand_in_engine:Engine"}
        if modules is None:
            modules = {"stand_in_engine": ENGINE}
        if metadata is None:
            metadata = f"Metadata-Version: 2.1\nName: {package}\nVersion: {version}\n"
        if points is None:
            points = f"[{engines.GROUP}]\n" + "".join(
                f"{name} = {value}\n" for name, value in entries.items())
        info = self.root / f"{package.replace('-', '_')}-{version}.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(metadata, encoding="utf-8")
        (info / "entry_points.txt").write_text(points, encoding="utf-8")
        for name, source in modules.items():
            (self.root / f"{name}.py").write_text(source, encoding="utf-8")
            self.modules.add(name)
        importlib.invalidate_caches()

    def restart(self):
        """What a process knows of the registry when it has just started: nothing."""
        engines._known = engines._Known()

    def mode(self, word):
        """Have the stand-in module go wrong in the way that `word` names."""
        (self.root / "mode").write_text(word, encoding="utf-8")

    def notes(self, name):
        """The lines that the stand-in modules have added to the file `name`."""
        try:
            return (self.root / name).read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []


def settings(engine=None, **more):
    return {"transcribe": ({"engine": engine} if engine else {}) | more}


class Case(unittest.TestCase):
    def setUp(self):
        self.packages = Packages(self)

    def choose(self, engine=None, **more):
        return engines.choose(settings(engine, **more))

    def registry(self):
        return [(entry.name, entry.source, entry.unused) for entry in engines.registered()]


class Registry(Case):
    def test_without_packages_the_registry_holds_the_two_built_in_engines(self):
        self.assertEqual(self.registry(), [("faster-whisper", "built in", None),
                                           ("command", "built in", None)])
        self.assertEqual([entry.make for entry in engines.registered()],
                         [engines.FasterWhisper, engines.Command])

    def test_a_package_registers_an_engine_and_the_settings_choose_it_by_the_entrys_name(self):
        self.packages.add()
        self.assertEqual(self.registry(), [("faster-whisper", "built in", None),
                                           ("command", "built in", None),
                                           ("stand-in", f"{PACKAGE} 1.0", None)])
        with self.assertNoLogs("jobos.server", "WARNING"):
            engine, missing = self.choose("stand-in", voice="low")
        self.assertIsNone(missing)
        self.assertIsNone(engine.missing())
        self.assertEqual(engine.transcribe(Path("far.wav"), "en", ["Acme"]),
                         [{"start": 0.5, "end": 2, "text": " Good morning."}])
        self.assertEqual(self.packages.notes("heard"), ['["far.wav", "en", ["Acme"]]'])
        # The entry's object was called with the `transcribe` part of the settings.
        self.assertEqual([json.loads(line) for line in self.packages.notes("made")],
                         [{"engine": "stand-in", "voice": "low"}])

    def test_the_registrys_name_is_the_engines_name_and_its_own_is_not_read(self):
        self.packages.add(entries={"stand-in": "stand_in_engine:Engine",
                                   "bare": "stand_in_engine:Bare",
                                   "numbered": "stand_in_engine:Numbered"})
        engine, _ = self.choose("stand-in")
        self.assertEqual((engine.name, engine.model), ("stand-in", "tiny-stand-in"))
        # An engine needs neither a name nor a model, and a model is named as text.
        engine, missing = self.choose("bare")
        self.assertEqual((engine.name, engine.model, missing), ("bare", None, None))
        self.assertEqual(self.choose("numbered")[0].model, "3")

    def test_the_names_of_packages_come_in_their_order_after_the_built_in_ones(self):
        self.packages.add("jobos-engine-b", "2.0", entries={"zebra": "stand_in_b:Engine",
                                                            "apple": "stand_in_b:Engine"},
                          modules={"stand_in_b": ENGINE})
        self.packages.add("jobos-engine-a", entries={"mango": "stand_in_a:Engine"},
                          modules={"stand_in_a": ENGINE})
        self.assertEqual([name for name, _, _ in self.registry()],
                         ["faster-whisper", "command", "apple", "mango", "zebra"])

    def test_reading_the_group_and_choosing_another_engine_run_nothing_of_a_package(self):
        self.packages.add()
        engines.registered()
        self.choose("command", command=[sys.executable])
        self.choose("off")
        with no_recognizer():
            self.choose()
            engines.listed(settings())
        engines.listed(settings("command", command=[sys.executable]))
        _, said = self.choose("no-such-engine")
        self.assertIn("stand-in", said, "an error text names it all the same")
        self.assertEqual(self.packages.notes("imported"), [])
        self.assertNotIn("stand_in_engine", sys.modules)

    def test_the_chosen_engine_is_imported_and_made_once_in_a_process(self):
        self.packages.add()
        with self.assertNoLogs("jobos.server", "WARNING"):
            first, _ = self.choose("stand-in")
            second, _ = self.choose("stand-in", voice="low")
        self.assertIs(first, second)
        self.assertEqual(self.packages.notes("imported"), ["stand_in_engine"])
        self.assertEqual(self.packages.notes("made"), ['{"engine": "stand-in"}'])

    def test_what_a_packages_engine_says_is_missing_is_asked_each_time(self):
        self.packages.add()
        self.packages.mode("lacks")
        self.assertEqual(self.choose("stand-in"),
                         (None, "The stand-in engine lacks its model."))
        self.packages.mode("")
        engine, missing = self.choose("stand-in")
        self.assertEqual((engine.name, missing), ("stand-in", None))
        self.assertEqual(len(self.packages.notes("made")), 1)

    def test_a_package_cannot_take_a_built_in_word(self):
        self.packages.add(entries={"command": "stand_in_engine:Engine",
                                   "faster-whisper": "stand_in_engine:Engine",
                                   "off": "stand_in_engine:Engine"})
        engine, _ = self.choose("command", command=[sys.executable])
        self.assertIsInstance(engine, engines.Command)
        with mock.patch.dict(sys.modules, {"faster_whisper": types.ModuleType("stand_in")}):
            engine, _ = self.choose("faster-whisper")
        self.assertIsInstance(engine, engines.FasterWhisper)
        self.assertEqual(self.choose("off"), (None, OFF))
        self.assertEqual(self.packages.notes("imported"), [])
        taken = "an engine of a package needs a name of its own."
        built_in = f"is that of a built-in engine, which is the one used; {taken}"
        self.assertEqual(self.registry()[2:], [
            ("command", f"{PACKAGE} 1.0", f"The name command {built_in}"),
            ("faster-whisper", f"{PACKAGE} 1.0", f"The name faster-whisper {built_in}"),
            ("off", f"{PACKAGE} 1.0", "The name off turns recognition off and names no "
                                      f"engine; {taken}")])
        self.assertEqual([entry.point for entry in engines.registered()], [None] * 5)

    def test_a_name_that_two_packages_register_is_used_from_neither(self):
        self.packages.add("jobos-engine-b", "2.0", modules={"stand_in_b": ENGINE},
                          entries={"same": "stand_in_b:Engine", "only-b": "stand_in_b:Bare"})
        self.packages.add("jobos-engine-a", modules={"stand_in_a": ENGINE},
                          entries={"same": "stand_in_a:Engine"})
        twice = ("The name same is registered more than once, by jobos-engine-a 1.0 and "
                 "jobos-engine-b 2.0, so it is used from none of them. Uninstall all but one.")
        self.assertEqual(self.registry()[2:], [
            ("only-b", "jobos-engine-b 2.0", None),
            ("same", "jobos-engine-a 1.0, jobos-engine-b 2.0", twice)])
        with self.assertNoLogs("jobos.server", "WARNING"):
            self.assertEqual(self.choose("same"),
                             (None, f"The setting `transcribe.engine` is 'same'. {twice}"))
        self.assertEqual(self.packages.notes("imported"), [])
        # The other name of one of the two packages is used as any other.
        self.assertEqual(self.choose("only-b")[0].name, "only-b")
        _, said = self.choose("no-such-engine")
        self.assertIn("command and only-b,", said, "a name that is not used is not offered")

    def test_one_package_that_holds_a_line_twice_registers_its_engine_once(self):
        """The same name from the same package, by its name and its version, for the same
        object is one registration that was read twice, and nothing to choose between."""
        self.packages.add(points=f"[{engines.GROUP}]\n"
                                 + "stand-in = stand_in_engine:Engine\n" * 2)
        self.assertEqual(self.registry()[2:], [("stand-in", f"{PACKAGE} 1.0", None)])
        with self.assertNoLogs("jobos.server", "WARNING"):
            engine, missing = self.choose("stand-in")
        self.assertEqual((engine.name, missing), ("stand-in", None))
        self.assertEqual(self.packages.notes("imported"), ["stand_in_engine"])
        self.assertEqual(engines.listed(settings("stand-in"))[2:], [
            {"name": "stand-in", "source": f"{PACKAGE} 1.0", "chosen": True, "used": True,
             "says": None}])

    def test_one_package_that_the_environment_lists_twice_registers_its_engine_once(self):
        self.packages.add()
        # Read twice, the entry points are what two listings of the one package give.
        listings = [engines._points(), engines._points()]
        twice = {name: [point for listing in listings for point in listing[name]]
                 for name in listings[0]}
        self.assertEqual([len(points) for points in twice.values()], [2])
        with mock.patch.object(engines, "_points", return_value=twice):
            self.assertEqual(self.registry()[2:], [("stand-in", f"{PACKAGE} 1.0", None)])
            self.assertEqual(self.choose("stand-in")[0].name, "stand-in")

    def test_a_name_that_one_package_registers_for_two_objects_is_used_for_neither(self):
        self.packages.add(points=f"[{engines.GROUP}]\nstand-in = stand_in_engine:Engine\n"
                                 "stand-in = stand_in_engine:Bare\n")
        twice = (f"The name stand-in is registered more than once, by {PACKAGE} 1.0 and "
                 f"{PACKAGE} 1.0, so it is used from none of them. Uninstall all but one.")
        self.assertEqual(self.registry()[2:],
                         [("stand-in", f"{PACKAGE} 1.0, {PACKAGE} 1.0", twice)])
        self.assertEqual(self.choose("stand-in"),
                         (None, f"The setting `transcribe.engine` is 'stand-in'. {twice}"))
        self.assertEqual(self.packages.notes("imported"), [])

    def test_a_name_that_two_packages_register_for_one_object_is_used_from_neither(self):
        self.packages.add("jobos-engine-b", entries={"same": "stand_in_engine:Engine"})
        self.packages.add("jobos-engine-a", entries={"same": "stand_in_engine:Engine"},
                          modules={})
        twice = ("The name same is registered more than once, by {}, so it is used from "
                 "none of them. Uninstall all but one.")
        self.assertEqual(self.registry()[2:], [
            ("same", "jobos-engine-a 1.0, jobos-engine-b 1.0",
             twice.format("jobos-engine-a 1.0 and jobos-engine-b 1.0"))])
        self.assertEqual(self.choose("same")[0], None)
        self.assertEqual(self.packages.notes("imported"), [])
        # Two versions of one package are two packages. An environment lists them both
        # where they lie in two of its directories, which is stood in for here.
        self.packages.restart()
        versions = [types.SimpleNamespace(
            name="same", value="stand_in_engine:Engine",
            dist=types.SimpleNamespace(name="jobos-engine-a", version=version))
            for version in ("1.0", "2.0")]
        with mock.patch.object(engines, "_points", return_value={"same": versions}):
            self.assertEqual(self.registry()[2:], [
                ("same", "jobos-engine-a 1.0, jobos-engine-a 2.0",
                 twice.format("jobos-engine-a 1.0 and jobos-engine-a 2.0"))])

    def test_a_name_that_is_not_registered_is_said_with_those_that_are(self):
        said = ("The setting `transcribe.engine` is 'stand-in', and no engine is registered "
                "under that name: there are faster-whisper and command, and `off` turns "
                "recognition off. An engine of a package that was installed since the server "
                "started is found when the server is started again.")
        self.assertEqual(self.choose("stand-in"), (None, said))
        # A package that is installed now is not seen by the process that already runs.
        self.packages.add()
        self.assertEqual(self.choose("stand-in"), (None, said))
        self.assertEqual(self.packages.notes("imported"), [])
        self.packages.restart()
        engine, missing = self.choose("stand-in")
        self.assertEqual((engine.name, missing), ("stand-in", None))
        _, said = self.choose("another")
        self.assertIn("there are faster-whisper, command and stand-in, and `off`", said)

    def test_the_group_is_read_once_in_a_process(self):
        self.packages.add()
        with mock.patch.object(engines, "_points", wraps=engines._points) as read:
            first = engines.registered()
            self.choose("stand-in")
            self.choose("command")
            engines.listed(settings("another"))
            self.assertIs(engines.registered(), first)
            self.assertIsNone(engines.unread())
        self.assertEqual(read.call_count, 1)

    def test_metadata_that_cannot_be_read_costs_the_engines_of_packages_and_a_warning(self):
        """One line without `=` in the `entry_points.txt` of any installed package makes
        `importlib.metadata` fail for every package. Whether it does is that module's
        business, so its failure is stood in for here."""
        self.packages.add()
        damaged = TypeError("Pair.__new__() missing 1 required positional argument: 'value'")
        with mock.patch.object(engines, "_points", side_effect=damaged), \
                self.assertLogs("jobos.server", "WARNING") as logged:
            self.assertEqual(self.registry(), [("faster-whisper", "built in", None),
                                               ("command", "built in", None)])
            engine, _ = self.choose("command", command=[sys.executable])
            self.assertIsInstance(engine, engines.Command)
            self.assertEqual(engines.unread(), UNREAD)
        self.assertEqual([record.getMessage() for record in logged.records], [UNREAD])

    def test_a_package_whose_metadata_lacks_its_name_is_listed_all_the_same(self):
        self.packages.add("jobos-engine-nameless", "3", metadata="Metadata-Version: 2.1\n"
                                                                 "Version: 3\n")
        self.assertEqual(self.registry()[2:], [("stand-in", "an unnamed package 3", None)])
        self.assertEqual(self.choose("stand-in")[0].name, "stand-in")
        # A Python that raises for metadata without a name, and an entry without a package.
        self.assertEqual(engines._package(types.SimpleNamespace(dist=None)),
                         "an unnamed package")


class Broken(Case):
    """Each way in which the engine of a package can be broken costs one sentence and one
    line in the log, however often it is asked for."""

    def broken(self, sentence, name="stand-in"):
        with self.assertLogs("jobos.server", "WARNING") as logged:
            self.assertEqual(self.choose(name), (None, sentence))
            self.assertEqual(self.choose(name, voice="low"), (None, sentence))
        self.assertEqual([(record.levelname, record.getMessage()) for record in logged.records],
                         [("WARNING", sentence)])

    def test_a_module_that_fails_when_it_is_imported(self):
        self.packages.add()
        self.packages.mode("import fails")
        # The error's text is put on one line, and its full stop is not doubled.
        self.broken(f"{WHO} could not be loaded: RuntimeError: the model file is damaged.")
        self.assertEqual(self.packages.notes("imported"), ["stand_in_engine"],
                         "it is not imported a second time")

    def test_an_entry_that_names_what_is_not_there(self):
        self.packages.add(entries={"stand-in": "no_such_module_of_jobos:Engine",
                                   "absent": "stand_in_engine:Absent"})
        self.broken(f"{WHO} could not be loaded: ModuleNotFoundError: No module named "
                    "'no_such_module_of_jobos'.")
        who = f"The engine absent of the package {PACKAGE} 1.0"
        self.broken(f"{who} could not be loaded: AttributeError: module 'stand_in_engine' "
                    "has no attribute 'Absent'.", "absent")

    def test_an_entry_that_is_no_reference_at_all(self):
        """What a Python makes of such an entry differs. Up to 3.14 it is read like any
        other and found to name nothing when it is loaded, which costs that engine alone.
        From 3.15 on the metadata that holds it is refused when it is read, and that costs
        the engines of every package, as other metadata that cannot be read does."""
        self.packages.add(entries={"words": "not a reference at all"})
        self.packages.add("jobos-engine-other", entries={"other": "stand_in_engine:Engine"},
                          modules={})
        with self.assertLogs("jobos.server", "WARNING"):
            engine, said = self.choose("words")
        self.assertIsNone(engine)
        if engines.unread() is None:
            self.assertTrue(said.startswith(f"The engine words of the package {PACKAGE} 1.0 "
                                            "could not be loaded: "), said)
            self.assertEqual(self.choose("other")[0].name, "other")
        else:
            self.assertIn("not a reference at all", engines.unread())
            self.assertEqual([name for name, _, _ in self.registry()],
                             ["faster-whisper", "command"])
            self.assertIn("no engine is registered under that name", said)
            self.assertIsInstance(self.choose("command", command=[sys.executable])[0],
                                  engines.Command)

    def test_an_entry_whose_object_raises_or_cannot_be_called(self):
        self.packages.add(entries={"stand-in": "stand_in_engine:Engine",
                                   "word": "stand_in_engine:WORD"})
        self.packages.mode("making fails")
        self.broken(f"{WHO} could not be made: ValueError: the setting `voice` is not set.")
        self.assertEqual(len(self.packages.notes("made")), 1, "it is not called a second time")
        self.broken(f"The engine word of the package {PACKAGE} 1.0 could not be made: "
                    "TypeError: 'str' object is not callable.", "word")

    def test_an_entry_whose_object_gives_no_engine(self):
        self.packages.add(entries={"stand-in": "stand_in_engine:nothing",
                                   "deaf": "stand_in_engine:Deaf"})
        self.broken(f"{WHO} is no engine: what its entry point gave has no method `missing` "
                    "and no method `transcribe`.")
        self.broken(f"The engine deaf of the package {PACKAGE} 1.0 is no engine: what its "
                    "entry point gave has no method `transcribe`.", "deaf")

    def test_an_engine_that_fails_when_it_is_asked_what_it_is_missing(self):
        self.packages.add()
        self.packages.mode("asking fails")
        self.broken(f"{WHO} failed when it was asked what it is missing: OSError: the model "
                    "cannot be looked for.")
        # It is asked each time, so it is an engine again once it answers.
        self.packages.mode("")
        self.assertEqual(self.choose("stand-in")[0].name, "stand-in")

    def test_a_long_error_is_cut_and_one_without_a_text_is_named_by_its_kind(self):
        self.assertEqual(engines._said(ValueError("x" * 400)), f"ValueError: {'x' * 300}.")
        self.assertEqual(engines._said(KeyError()), "KeyError.")
        self.assertEqual(engines._said(OSError("no\n\tanswer...")), "OSError: no answer.")


class Home(Case):
    """A server's directories in a temporary place."""

    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)

    def configure(self, engine=None, **more):
        self.dirs = paths.prepare(paths.dirs())
        files.write_json(self.dirs.config / "server.json", settings(engine, **more))


class Listing(Home):
    """`jobos server engines`."""

    def listing(self, *more, fails=""):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["server", "engines", *more])
        self.assertEqual((code, err.getvalue()), (1 if fails else 0, fails))
        return out.getvalue()

    def lines(self, *more):
        return self.listing(*more).splitlines()

    def test_every_name_is_a_line_and_the_chosen_one_says_what_it_is_missing(self):
        self.packages.add()
        with no_recognizer():
            # Without a settings file the choice is the built-in recognizer, and the
            # listing leaves nothing behind.
            self.assertEqual(self.lines(), [
                f"faster-whisper   {'built in':25}   chosen   {LACKS}",
                "command          built in",
                f"stand-in         {PACKAGE} 1.0"])
            self.assertFalse(self.home.exists())
            self.assertEqual(json.loads(self.listing("--json")), [
                {"name": "faster-whisper", "source": "built in", "chosen": True, "used": True,
                 "says": LACKS},
                {"name": "command", "source": "built in", "chosen": False, "used": True,
                 "says": None},
                {"name": "stand-in", "source": f"{PACKAGE} 1.0", "chosen": False, "used": True,
                 "says": None}])
        self.assertEqual(self.packages.notes("imported"), [], "the listing loads no engine")

    def test_what_has_to_be_done_before_the_line_is_run_follows_it_on_its_line(self):
        with no_recognizer(built_in.ANEW):
            self.assertEqual(self.lines()[0], f"faster-whisper   built in   chosen   {LACKS} "
                                              f"{built_in.ANEW}")
            self.assertEqual(json.loads(self.listing("--json"))[0]["says"],
                             f"{LACKS} {built_in.ANEW}")

    def test_a_chosen_engine_that_lacks_nothing_says_nothing(self):
        self.packages.add()
        self.configure("stand-in")
        self.assertEqual(self.lines(), ["faster-whisper   built in",
                                        "command          built in",
                                        f"stand-in         {PACKAGE} 1.0   chosen"])
        self.assertEqual([(line["name"], line["chosen"], line["says"])
                          for line in json.loads(self.listing("--json"))],
                         [("faster-whisper", False, None), ("command", False, None),
                          ("stand-in", True, None)])
        self.assertEqual(self.packages.notes("imported"), ["stand_in_engine"],
                         "the chosen engine is the one that is loaded")

    def test_a_chosen_engine_that_is_broken_says_so_on_its_line_and_nowhere_else(self):
        self.packages.add()
        self.packages.mode("import fails")
        self.configure("stand-in")
        sentence = f"{WHO} could not be loaded: RuntimeError: the model file is damaged."
        # `listing` holds that nothing went to the standard error: the warning is the
        # running server's to write, and a command says the sentence itself.
        self.assertEqual(self.lines()[2], f"stand-in         {PACKAGE} 1.0   chosen   {sentence}")
        self.packages.restart()
        self.assertEqual(json.loads(self.listing("--json"))[2], {
            "name": "stand-in", "source": f"{PACKAGE} 1.0", "chosen": True, "used": True,
            "says": sentence})

    def test_a_built_in_engine_that_is_chosen_says_what_it_is_missing(self):
        self.packages.add()
        self.configure("command", command=["no-such-recognizer"])
        self.assertEqual(self.lines()[:2], [
            "faster-whisper   built in",
            f"command          {'built in':25}   chosen   The recognizer no-such-recognizer, "
            "which the setting `transcribe.command` names, was not found."])

    def test_a_name_that_is_not_used_has_its_reason_on_its_line(self):
        self.packages.add("jobos-engine-b", "2.0", modules={"stand_in_b": ENGINE},
                          entries={"same": "stand_in_b:Engine", "off": "stand_in_b:Engine"})
        self.packages.add("jobos-engine-a", modules={"stand_in_a": ENGINE},
                          entries={"same": "stand_in_a:Engine", "command": "stand_in_a:Engine"})
        self.configure("command", command=[sys.executable])
        both = "jobos-engine-a 1.0, jobos-engine-b 2.0"
        taken = "an engine of a package needs a name of its own."
        twice = ("The name same is registered more than once, by jobos-engine-a 1.0 and "
                 "jobos-engine-b 2.0, so it is used from none of them. Uninstall all but one.")
        self.assertEqual(self.lines(), [
            "faster-whisper   built in",
            f"command          {'built in':{len(both)}}   chosen",
            f"command          {'jobos-engine-a 1.0':{len(both)}}            The name command "
            f"is that of a built-in engine, which is the one used; {taken}",
            f"off              {'jobos-engine-b 2.0':{len(both)}}            The name off "
            f"turns recognition off and names no engine; {taken}",
            f"same             {both}            {twice}"])
        self.assertEqual([(line["name"], line["source"], line["chosen"], line["used"])
                          for line in json.loads(self.listing("--json"))], [
            ("faster-whisper", "built in", False, True), ("command", "built in", True, True),
            ("command", "jobos-engine-a 1.0", False, False),
            ("off", "jobos-engine-b 2.0", False, False), ("same", both, False, False)])
        # Chosen, the name that is registered twice is marked, and its reason stays.
        self.configure("same")
        self.assertEqual(self.lines()[4], f"same             {both}   chosen   {twice}")
        self.assertEqual(self.packages.notes("imported"), [])

    def test_with_recognition_turned_off_no_line_is_chosen_and_a_last_line_says_so(self):
        self.packages.add(entries={"stand-in": "stand_in_engine:Engine",
                                   "off": "stand_in_engine:Engine"})
        self.configure("off")
        lines = self.lines()
        self.assertEqual(lines[:3], ["faster-whisper   built in", "command          built in",
                                     f"off              {PACKAGE} 1.0            The name off "
                                     "turns recognition off and names no engine; an engine "
                                     "of a package needs a name of its own."])
        self.assertEqual(lines[3:], [f"stand-in         {PACKAGE} 1.0", OFF])
        self.assertEqual([line["chosen"] for line in json.loads(self.listing("--json"))],
                         [False] * 4)

    def test_a_chosen_name_that_is_not_registered_is_said_in_a_last_line(self):
        self.configure("whisper")
        lines = self.lines()
        self.assertEqual(lines[:2], ["faster-whisper   built in", "command          built in"])
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[2].startswith("The setting `transcribe.engine` is 'whisper', and "
                                            "no engine is registered under that name"))

    def test_where_the_engines_of_packages_cannot_be_read_the_listing_says_so_and_fails(self):
        self.packages.add()
        damaged = TypeError("Pair.__new__() missing 1 required positional argument: 'value'")
        for more in ((), ("--json",)):
            self.packages.restart()
            with mock.patch.object(engines, "_points", side_effect=damaged):
                out = self.listing(*more, fails=f"jobos: {UNREAD}\n")
            if more:
                self.assertEqual([line["name"] for line in json.loads(out)],
                                 ["faster-whisper", "command"])
            else:
                self.assertEqual([line.split()[0] for line in out.splitlines()],
                                 ["faster-whisper", "command"])

    def test_the_other_commands_say_what_is_broken_once(self):
        """A command prints what `choose` says. The warning is for the server's log."""
        self.packages.add()
        self.packages.mode("import fails")
        self.configure("stand-in")
        store = Store(run.store_path(self.dirs))
        self.addCleanup(store.close)
        store.add_job("acme")
        laptop, _ = store.pair(store.invite("acme"), "laptop", "linux")
        start = transcripts.T0
        [meeting] = store.set_meetings("acme", laptop.id, start, [
            {"start": start, "end": start + 900, "sound": "0" * 16}])["added"]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["server", "transcribe", "acme", meeting])
        self.assertEqual((code, out.getvalue(), err.getvalue()), (
            1, "", f"jobos: {WHO} could not be loaded: RuntimeError: the model file is "
                   "damaged.\n"))

    def test_the_command_is_listed_with_the_servers_others(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(["server", "--help"])
        self.assertRegex(out.getvalue(), r"\n\s+engines\s+list the engines")


class Serving(Home):
    def test_a_broken_engine_is_in_the_log_from_the_start_and_the_server_serves(self):
        self.packages.add()
        self.packages.mode("import fails")
        self.configure("stand-in")
        stop, ready = threading.Event(), threading.Event()
        thread = threading.Thread(target=run.serve, args=(self.dirs,), kwargs={
            "listen": "127.0.0.1:0", "stop": stop, "ready": ready})
        with self.assertLogs("jobos.server", "WARNING") as logged:
            thread.start()
            try:
                self.assertTrue(ready.wait(10))
                # No meeting waits for a transcript, and the engine was asked for already.
                said = [record.getMessage() for record in logged.records]
                running = json.loads((self.dirs.state / "server.json").read_text())
                connection = http.client.HTTPConnection("127.0.0.1", running["port"], timeout=30)
                self.addCleanup(connection.close)
                connection.request("GET", "/v1/health")
                response = connection.getresponse()
                status, answer = response.status, json.loads(response.read())
            finally:
                stop.set()
                thread.join(30)
        self.assertFalse(thread.is_alive())
        self.assertEqual(said, [f"{WHO} could not be loaded: RuntimeError: the model file "
                                "is damaged."])
        self.assertEqual((status, answer["ok"]), (200, True))


@transcripts.needs_tools
class FromAPackage(transcripts.MakerCase):
    """Transcripts that the server's child process makes with the engine of a package."""

    def setUp(self):
        super().setUp()
        self.packages = Packages(self)
        self.packages.add()
        for side, pieces in transcripts.HEARD.items():
            (self.packages.root / f"{side}.json").write_text(json.dumps(pieces),
                                                              encoding="utf-8")
        self.maker.settings = settings("stand-in", language="en", words=["Acme"])

    def test_the_child_makes_a_transcript_with_the_engine_under_the_registrys_name(self):
        identifier = self.meeting()
        self.until(lambda: self.state_of(identifier) not in ("waiting", "running"))
        meeting = self.store.meeting("acme", identifier)
        self.assertEqual((meeting["state"], meeting["reason"]), ("ready", None))
        document = self.document(identifier)
        self.assertEqual(document["turns"], transcripts.TURNS)
        self.assertEqual((document["engine"], document["model"], document["language"]),
                         ("stand-in", "tiny-stand-in", "en"))
        self.assertEqual([json.loads(line) for line in self.packages.notes("heard")],
                         [["far.wav", "en", ["Acme"]], ["near.wav", "en", ["Acme"]]])
        # The server asked for the engine and so did its child, each of them once.
        self.assertEqual(self.packages.notes("imported"), ["stand_in_engine"] * 2)

    def test_an_engine_that_fails_at_its_work_costs_that_meetings_transcript(self):
        first, second = self.meeting(), self.meeting(transcripts.T0 + 20 * transcripts.P)
        self.packages.mode("hearing fails")
        self.until(lambda: self.state_of(first) == "failed")
        self.assertEqual(self.store.meeting("acme", first)["reason"],
                         "The transcription failed: RuntimeError: the model gave up.")
        self.packages.mode("")
        self.until(lambda: self.state_of(second) == "ready")
        self.assertEqual(self.document(second)["engine"], "stand-in")

    def test_a_broken_engine_starts_no_child_and_its_sentence_is_the_meetings_reason(self):
        self.packages.mode("import fails")
        identifier = self.meeting()
        with self.assertLogs("jobos.server", "WARNING") as logged:
            for _ in range(3):
                self.maker.tend()
                self.assertIsNone(self.maker.child)
            shown = transcribe.shown(self.store, self.archive.root, "acme", identifier,
                                     self.maker.settings)
        sentence = f"{WHO} could not be loaded: RuntimeError: the model file is damaged."
        self.assertEqual([record.getMessage() for record in logged.records], [sentence])
        self.assertEqual(self.state_of(identifier), "waiting")
        self.assertEqual((shown["meeting"]["transcript"], shown["meeting"]["reason"]),
                         ("unavailable", sentence))


class Example(unittest.TestCase):
    """The package under `examples/`, found through metadata that is written here from its
    own `pyproject.toml`. It is neither built nor installed."""

    def setUp(self):
        self.project = tomllib.loads((EXAMPLE / "pyproject.toml").read_text(encoding="utf-8"))
        described = self.project["project"]
        self.entries = described["entry-points"][engines.GROUP]
        # Its module is imported from the repository, where a test leaves nothing behind.
        quiet = mock.patch.object(sys, "dont_write_bytecode", True)
        quiet.start()
        self.addCleanup(quiet.stop)
        self.packages = Packages(self)
        self.packages.add(described["name"], described["version"], entries=self.entries,
                          modules={})
        self.packages.on_path(EXAMPLE)
        self.packages.modules.update(value.partition(":")[0] for value in self.entries.values())

    def test_it_registers_the_engine_fixed_words(self):
        self.assertEqual(list(self.entries), ["fixed-words"])
        self.assertEqual([(entry.name, entry.source, entry.unused)
                          for entry in engines.registered()][2:],
                         [("fixed-words", "jobos-engine-fixed 0.1", None)])
        with self.assertNoLogs("jobos.server", "WARNING"):
            engine, missing = engines.choose(settings("fixed-words"))
        self.assertEqual((engine.name, engine.model, missing), ("fixed-words", None, None))
        far = built_in.sound_file(self.packages.root / "far.wav", [3000] * 16000)
        near = built_in.sound_file(self.packages.root / "near.wav", [-200] * 48000)
        heard = engine.transcribe(far, "en", ["Acme"])
        self.assertEqual(heard, engine.transcribe(near, None, []), "the same for any sound")
        self.assertEqual(engines.pieces(heard, "The example"), heard)
        self.assertTrue(heard[0]["text"].strip())
        # The words are a setting of its own, which reaches it with the others.
        self.packages.restart()
        engine, _ = engines.choose(settings("fixed-words", fixed_words="Other words."))
        self.assertEqual([piece["text"] for piece in engine.transcribe(far)], ["Other words."])

    def test_its_module_is_the_one_file_that_its_pyproject_packs(self):
        module = self.entries["fixed-words"].partition(":")[0]
        self.assertEqual(self.project["tool"]["setuptools"]["py-modules"], [module])
        self.assertTrue((EXAMPLE / f"{module}.py").is_file())
        self.assertEqual(self.project["project"]["dependencies"], [])
        self.assertEqual([path.name for path in EXAMPLE.glob("*.py")], [f"{module}.py"])

    def test_it_is_no_part_of_the_jobos_package(self):
        packed = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(packed["tool"]["setuptools"]["packages"]["find"]["include"], ["jobos*"])
        self.assertFalse(EXAMPLE.is_relative_to(ROOT / "jobos"))

    def test_its_readme_says_how_it_is_installed_beside_jobos(self):
        readme = (EXAMPLE / "README.md").read_text(encoding="utf-8")
        for said in ("uv tool install --with ./jobos/examples/jobos-engine-fixed ./jobos",
                     "pip install ./jobos/examples/jobos-engine-fixed",
                     '{"transcribe": {"engine": "fixed-words"}}', "jobos server engines"):
            self.assertIn(said, readme)
        self.assertLessEqual(len(readme.splitlines()), 30)

    @transcripts.needs_tools
    def test_a_transcript_is_made_with_it(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        work = Path(tmp.name) / "work"
        work.mkdir()
        start, period = transcripts.T0, transcripts.P
        transcripts.tone(work.parent / "a.mkv", far=True)
        transcripts.tone(work.parent / "b.mkv", near=True)
        task = {"meeting": {"id": "20260314T1015-abcd", "job": "acme", "client": "c_abcd",
                            "start": start, "end": start + 3 * period, "state": "running",
                            "sound": "0" * 16},
                "segments": [{"path": str(work.parent / "a.mkv"), "start": start},
                             {"path": str(work.parent / "b.mkv"), "start": start + period}],
                "settings": settings("fixed-words"), "work": str(work)}
        document = transcribe.make(task)
        self.assertEqual((document["engine"], document["model"]), ("fixed-words", None))
        # The engine says the same of both sides, each time where the side's sound begins.
        self.assertEqual([turn["side"] for turn in document["turns"]], ["them", "me"])
        for turn, begins in zip(document["turns"], (start, start + period)):
            self.assertAlmostEqual(turn["start"], begins, delta=0.1)
            self.assertIn("fixed", turn["text"])


if __name__ == "__main__":
    unittest.main()
