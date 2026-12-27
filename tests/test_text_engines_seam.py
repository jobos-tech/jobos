"""What `jobos.server.text_engines` gives to whoever has the words read out of pictures: the
engine that the settings choose, the check of what an engine returns, the picture with known
words, the size of a picture, and which computers are not read. No recognizer runs here.

The engines are those of stand-in packages. `Packages` lays them out as
`tests/test_server_engine_packages.py` does for speech, in the group for text.
"""

import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import tomllib
import traceback
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import programs
from jobos.server import engines, text_engines
from jobos.server.store import Client
from tests import test_server_engine_packages as speech

ROOT = Path(__file__).resolve().parent.parent

ENGINE = '''"""A stand-in for the module of a package that registers engines for text.

It adds a line to the file `imported` beside itself when it is imported, to `made` when an
engine is made and to `read` for each picture. The file `mode`, where there is one, says what
goes wrong, and `answer` holds what a picture gives, as a Python expression.
"""
import hashlib
import json
from pathlib import Path

here = Path(__file__).parent


def note(name, line):
    with open(here / name, "a", encoding="utf-8") as notes:
        notes.write(line + "\\n")


def held(name, otherwise=""):
    try:
        return (here / name).read_text(encoding="utf-8")
    except FileNotFoundError:
        return otherwise


note("imported", __name__)
if held("mode") == "import fails":
    raise RuntimeError("the model file\\n   is damaged.")
if held("mode") == "import ends":
    raise SystemExit("a library is missing")


class Stop(BaseException):
    """An error that is no `Exception`, as the one with which `asyncio` ends a task."""


class Engine:
    name = "a name of its own"
    model = "tiny-stand-in"

    def __init__(self, settings):
        note("made", json.dumps(settings, sort_keys=True))
        if held("mode") == "making fails":
            raise ValueError("the setting `voice` is not set")

    def missing(self):
        if held("mode") == "asking fails":
            raise OSError("the model cannot be looked for")
        return "The stand-in engine lacks its model." if held("mode") == "lacks" else None

    def read(self, path):
        note("read", f"{path.name} {hashlib.sha256(path.read_bytes()).hexdigest()}")
        mode = held("mode")
        if mode in ("leaves files", "leaves files and fails"):
            path.with_name(path.name + ".txt").write_text("a line of the screen")
            path.with_name(path.name + "-2.ppm").write_text("a picture of the screen")
            path.with_name("enough").write_text("")
        if mode == "takes the picture away":
            path.unlink()
        if mode in ("reading fails", "leaves files and fails"):
            raise ValueError("cannot read 'a line of the screen'")
        if mode == "reading ends":
            raise SystemExit("a line of the screen")
        if mode == "reading stops":
            raise Stop("a line of the screen")
        if mode == "reading is interrupted":
            raise KeyboardInterrupt("a line of the screen")
        if mode == "an error of JobOS":
            from jobos.server.text_engines import EngineError
            raise EngineError("a line of the screen")
        return eval(held("answer", "[]"))


class Bare:
    """An engine with the two methods and nothing else."""

    def __init__(self, settings):
        pass

    def missing(self):
        return None

    def read(self, path):
        return []


class Numbered(Bare):
    model = 3


class Blind:
    """No engine: it cannot be asked what it reads."""

    read = "later"

    def __init__(self, settings):
        pass

    def missing(self):
        return None


def nothing(settings):
    return None


WORD = "not something to call"
'''

PACKAGE = "jobos-text-engine-stand-in"
MODULE = "stand_in_text_engine"
WHO = f"The engine stand-in of the package {PACKAGE} 1.0"
OFF = "Text recognition is turned off: `screen_text.engine` is `off` in the server's settings."
SCREEN = "a line of the screen"
"""What the stand-in's errors repeat. No sentence may hold it."""


class Packages(speech.Packages):
    """Stand-ins for installed packages that register engines for text, for the length of one
    test. They are on the path of this process and of the programs that it starts."""

    def __init__(self, case):
        super().__init__(case)
        fresh = mock.patch.object(text_engines, "_known", engines._Known())
        fresh.start()
        case.addCleanup(fresh.stop)

    def add(self, package=PACKAGE, version="1.0", entries=None, modules=None, metadata=None,
            points=None):
        if entries is None:
            entries = {"stand-in": f"{MODULE}:Engine"}
        if modules is None:
            modules = {MODULE: ENGINE}
        if points is None:
            points = f"[{text_engines.GROUP}]\n" + "".join(
                f"{name} = {value}\n" for name, value in entries.items())
        super().add(package, version, entries, modules, metadata, points)

    def restart(self):
        text_engines._known = engines._Known()

    def answer(self, given):
        """What the stand-in engine returns for a picture: a value, or the text of a Python
        expression for one that has no such text of its own."""
        (self.root / "answer").write_text(given if isinstance(given, str) else repr(given),
                                          encoding="utf-8")


def settings(engine=None, **more):
    return {"screen_text": ({"engine": engine} if engine else {}) | more}


def line(text="found stock", left=10, top=20, width=30, height=12, **more):
    return {"text": text, "left": left, "top": top, "width": width, "height": height} | more


def frame(width, height, kind=0xC0):
    """The frame header of a JPEG, which holds its size, as the segment of the marker `kind`."""
    return b"\xff" + bytes([kind]) + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\1\x11\0"


def jpeg(path, width=640, height=480, before=b"", kind=0xC0):
    """Write what a JPEG begins with, its size within, and nothing of a picture."""
    path.write_bytes(b"\xff\xd8" + before + frame(width, height, kind) + b"\xff\xd9")
    return path


class Case(unittest.TestCase):
    def setUp(self):
        self.packages = Packages(self)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def choose(self, engine=None, **more):
        return text_engines.choose(settings(engine, **more))

    def registry(self):
        return [(entry.name, entry.source, entry.unused) for entry in text_engines.registered()]

    def engine(self, answer=None, mode=""):
        """The stand-in engine as the settings choose it, which returns `answer`."""
        self.packages.add()
        self.packages.answer([] if answer is None else answer)
        self.packages.mode(mode)
        engine, sentence = self.choose("stand-in")
        self.assertIsNone(sentence)
        return engine

    def refused(self, call, *given):
        """The sentence of the `EngineError` that `call` ends with. Neither it nor anything
        that Python would print of the error holds what the engine's error said."""
        with self.assertRaises(text_engines.EngineError) as caught:
            call(*given)
        told = "".join(traceback.format_exception(caught.exception))
        self.assertNotIn(SCREEN, told)
        return str(caught.exception)


class Registry(Case):
    def test_without_packages_the_registry_holds_the_two_built_in_names(self):
        self.assertEqual(self.registry(), [("rapidocr", "built in", None),
                                           ("tesseract", "built in", None)])

    def test_a_package_registers_an_engine_and_the_settings_choose_it_by_the_entrys_name(self):
        self.packages.add()
        self.assertEqual(self.registry()[2:], [("stand-in", f"{PACKAGE} 1.0", None)])
        with self.assertNoLogs("jobos.server", "WARNING"):
            engine, sentence = text_engines.choose(
                settings("stand-in", voice="low") | {"ffmpeg": "/opt/ffmpeg", "transcribe": {}})
        self.assertIsNone(sentence)
        self.assertIsNone(engine.missing())
        # The entry's object was called with the `screen_text` part of the settings alone.
        self.assertEqual([json.loads(made) for made in self.packages.notes("made")],
                         [{"engine": "stand-in", "voice": "low"}])

    def test_the_registrys_name_is_the_engines_name_and_its_own_is_not_read(self):
        self.packages.add(entries={"stand-in": f"{MODULE}:Engine", "bare": f"{MODULE}:Bare",
                                   "numbered": f"{MODULE}:Numbered"})
        engine, _ = self.choose("stand-in")
        self.assertEqual((engine.name, engine.model), ("stand-in", "tiny-stand-in"))
        self.assertEqual(text_engines.named(engine), "stand-in tiny-stand-in")
        # An engine needs neither a name nor a model, and a model is named as text.
        engine, sentence = self.choose("bare")
        self.assertEqual((engine.name, engine.model, sentence), ("bare", None, None))
        self.assertEqual(text_engines.named(engine), "bare")
        self.assertEqual(self.choose("numbered")[0].model, "3")

    def test_reading_the_group_and_choosing_another_engine_run_nothing_of_a_package(self):
        self.packages.add()
        text_engines.registered()
        for name in (None, "rapidocr", "tesseract", "off"):
            self.choose(name)
        _, said = self.choose("no-such-engine")
        self.assertIn("stand-in", said, "an error text names it all the same")
        self.assertEqual(self.packages.notes("imported"), [])
        self.assertNotIn(MODULE, sys.modules)

    def test_the_chosen_engine_is_imported_and_made_once_in_a_process(self):
        self.packages.add()
        with self.assertNoLogs("jobos.server", "WARNING"):
            first, _ = self.choose("stand-in")
            second, _ = self.choose("stand-in", voice="low")
        self.assertIs(first, second)
        self.assertEqual(self.packages.notes("imported"), [MODULE])
        self.assertEqual(self.packages.notes("made"), ['{"engine": "stand-in"}'])

    def test_what_a_packages_engine_says_is_missing_is_asked_each_time(self):
        self.packages.add()
        self.packages.mode("lacks")
        self.assertEqual(self.choose("stand-in"), (None, "The stand-in engine lacks its model."))
        self.packages.mode("")
        self.assertEqual(self.choose("stand-in")[1], None)
        self.assertEqual(len(self.packages.notes("made")), 1)

    def test_a_package_cannot_take_a_built_in_word(self):
        self.packages.add(entries={name: f"{MODULE}:Engine"
                                   for name in ("rapidocr", "tesseract", "off")})
        taken = "an engine of a package needs a name of its own."
        built_in = f"is that of a built-in engine, which is the one used; {taken}"
        self.assertEqual(self.registry()[2:], [
            ("off", f"{PACKAGE} 1.0", "The name off turns recognition off and names no engine; "
                                      f"{taken}"),
            ("rapidocr", f"{PACKAGE} 1.0", f"The name rapidocr {built_in}"),
            ("tesseract", f"{PACKAGE} 1.0", f"The name tesseract {built_in}")])
        self.assertEqual(self.choose("off"), (None, OFF))
        for name in (None, "rapidocr", "tesseract"):
            self.choose(name)
        self.assertEqual(self.packages.notes("imported"), [])
        self.assertEqual([entry.point for entry in text_engines.registered()], [None] * 5)

    def test_a_name_that_two_packages_register_is_used_from_neither(self):
        self.packages.add("jobos-text-b", "2.0", modules={"stand_in_b": ENGINE},
                          entries={"same": "stand_in_b:Engine", "only-b": "stand_in_b:Bare"})
        self.packages.add("jobos-text-a", modules={"stand_in_a": ENGINE},
                          entries={"same": "stand_in_a:Engine"})
        twice = ("The name same is registered more than once, by jobos-text-a 1.0 and "
                 "jobos-text-b 2.0, so it is used from none of them. Uninstall all but one.")
        self.assertEqual(self.registry()[2:], [
            ("only-b", "jobos-text-b 2.0", None),
            ("same", "jobos-text-a 1.0, jobos-text-b 2.0", twice)])
        self.assertEqual(self.choose("same"),
                         (None, f"The setting `screen_text.engine` is 'same'. {twice}"))
        self.assertEqual(self.packages.notes("imported"), [])
        # The other name of one of the two packages is used as any other.
        self.assertEqual(self.choose("only-b")[0].name, "only-b")
        _, said = self.choose("no-such-engine")
        self.assertIn("tesseract and only-b,", said, "a name that is not used is not offered")

    def test_one_package_that_names_one_object_twice_has_registered_it_once(self):
        self.packages.add(points=f"[{text_engines.GROUP}]\n"
                                 + f"stand-in = {MODULE}:Engine\n" * 2)
        self.assertEqual(self.registry()[2:], [("stand-in", f"{PACKAGE} 1.0", None)])
        self.assertEqual(self.choose("stand-in")[0].name, "stand-in")

    def test_a_name_that_one_package_registers_for_two_objects_is_used_for_neither(self):
        self.packages.add(points=f"[{text_engines.GROUP}]\nstand-in = {MODULE}:Engine\n"
                                 f"stand-in = {MODULE}:Bare\n")
        [(_, _, unused)] = self.registry()[2:]
        self.assertIn("is registered more than once", unused)
        self.assertEqual(self.choose("stand-in")[0], None)
        self.assertEqual(self.packages.notes("imported"), [])

    def test_a_name_that_is_not_registered_is_said_with_those_that_are(self):
        said = ("The setting `screen_text.engine` is 'stand-in', and no engine is registered "
                "under that name: there are rapidocr and tesseract, and `off` turns "
                "recognition off. An engine of a package that was installed since the server "
                "started is found when the server is started again.")
        self.assertEqual(self.choose("stand-in"), (None, said))
        # A package that is installed now is not seen by the process that already runs.
        self.packages.add()
        self.assertEqual(self.choose("stand-in"), (None, said))
        self.packages.restart()
        self.assertEqual(self.choose("stand-in")[1], None)

    def test_the_group_is_read_once_in_a_process(self):
        self.packages.add()
        with mock.patch.object(text_engines.entrypoints, "points",
                               wraps=text_engines.entrypoints.points) as read:
            first = text_engines.registered()
            self.choose("stand-in")
            self.choose("another")
            self.assertIs(text_engines.registered(), first)
        self.assertEqual([call.args for call in read.call_args_list], [("jobos.text_engines",)])

    def test_the_groups_for_speech_and_for_text_are_two(self):
        self.packages.add()
        self.packages.add("jobos-engine-stand-in", modules={}, entries={"heard": "stand:In"},
                          points=f"[{engines.GROUP}]\nheard = stand:In\n")
        self.assertEqual([name for name, *_ in self.registry()],
                         ["rapidocr", "tesseract", "stand-in"])
        self.assertEqual([entry.name for entry in engines.registered()],
                         ["faster-whisper", "command", "heard"])

    def test_a_package_that_cannot_be_read_costs_its_own_engines_and_a_warning(self):
        self.packages.add()
        # A line with no `=` in it, as in a file that was cut off when it was written.
        self.packages.add("jobos-text-damaged", modules={},
                          points=f"[{text_engines.GROUP}]\nx = y:Z\nstan")
        with self.assertLogs("jobos.server", "WARNING") as logged:
            self.assertEqual(self.registry()[2:], [("stand-in", f"{PACKAGE} 1.0", None)])
            self.registry()
        [record] = logged.records
        self.assertTrue(record.getMessage().startswith(
            "What the package jobos-text-damaged 1.0 registers could not be read, so any engine "
            "for text recognition that it brings is missing here: install that package anew ("),
            record.getMessage())

    def test_where_no_package_can_be_read_the_built_in_names_are_left_and_a_warning(self):
        self.packages.add()
        failed = TypeError("the search for packages failed")
        with mock.patch.object(text_engines.entrypoints, "points", side_effect=failed), \
                self.assertLogs("jobos.server", "WARNING") as logged:
            self.assertEqual([name for name, *_ in self.registry()], ["rapidocr", "tesseract"])
        self.assertEqual([record.getMessage() for record in logged.records], [
            "The engines for text recognition that installed packages register could not be "
            "read, so only the built-in ones are known: TypeError: the search for packages "
            "failed."])


class Choosing(Case):
    def test_reading_can_be_turned_off(self):
        self.assertEqual(self.choose("off"), (None, OFF))

    def test_without_a_choice_the_engine_is_rapidocr(self):
        """A setting of another kind is taken as not set: the start of the server is where such
        a value is refused."""
        chosen = self.choose("rapidocr")
        self.assertIn("rapidocr", chosen[1] or text_engines.named(chosen[0]))
        for given in ({}, None, {"screen_text": {}}, {"screen_text": "off"}, {"screen_text": None},
                      settings(engine=""), {"screen_text": {"engine": 5}},
                      {"screen_text": {"engine": ["off"]}}, {"listen": "x:1"}):
            with self.subTest(given=given):
                engine, sentence = text_engines.choose(given)
                self.assertEqual(sentence, chosen[1])
                self.assertEqual(engine and engine.name, chosen[0] and "rapidocr")

    def test_the_part_of_the_settings_is_a_dict_whatever_stands_there(self):
        self.assertEqual(text_engines.options({"screen_text": {"share": 5}}), {"share": 5})
        for given in (None, {}, {"screen_text": None}, {"screen_text": ["off"]}):
            self.assertEqual(text_engines.options(given), {})


class Broken(Case):
    """Each way in which the engine of a package can be broken before it reads a picture costs
    one sentence and one line in the log, however often it is asked for."""

    def broken(self, sentence, name="stand-in"):
        with self.assertLogs("jobos.server", "WARNING") as logged:
            self.assertEqual(self.choose(name), (None, sentence))
            self.assertEqual(self.choose(name, voice="low"), (None, sentence))
        self.assertEqual([(record.levelname, record.getMessage()) for record in logged.records],
                         [("WARNING", sentence)])

    def test_a_module_that_fails_when_it_is_imported(self):
        self.packages.add()
        self.packages.mode("import fails")
        self.broken(f"{WHO} could not be loaded: RuntimeError: the model file is damaged.")
        self.assertEqual(self.packages.notes("imported"), [MODULE],
                         "it is not imported a second time")

    def test_a_module_that_ends_the_process_does_not_end_the_server(self):
        self.packages.add()
        self.packages.mode("import ends")
        self.broken(f"{WHO} could not be loaded: SystemExit: a library is missing.")

    def test_an_entry_that_names_what_is_not_there(self):
        self.packages.add(entries={"stand-in": "no_such_module_of_jobos:Engine"})
        self.broken(f"{WHO} could not be loaded: ModuleNotFoundError: No module named "
                    "'no_such_module_of_jobos'.")

    def test_an_entry_whose_object_raises_or_cannot_be_called(self):
        self.packages.add(entries={"stand-in": f"{MODULE}:Engine", "word": f"{MODULE}:WORD"})
        self.packages.mode("making fails")
        self.broken(f"{WHO} could not be made: ValueError: the setting `voice` is not set.")
        self.assertEqual(len(self.packages.notes("made")), 1, "it is not called a second time")
        self.broken(f"The engine word of the package {PACKAGE} 1.0 could not be made: "
                    "TypeError: 'str' object is not callable.", "word")

    def test_an_entry_whose_object_gives_no_engine(self):
        self.packages.add(entries={"stand-in": f"{MODULE}:nothing", "blind": f"{MODULE}:Blind"})
        self.broken(f"{WHO} is no engine: what its entry point gave has no method `missing` "
                    "and no method `read`.")
        self.broken(f"The engine blind of the package {PACKAGE} 1.0 is no engine: what its "
                    "entry point gave has no method `read`.", "blind")

    def test_an_engine_that_fails_when_it_is_asked_what_it_is_missing(self):
        self.packages.add()
        self.packages.mode("asking fails")
        self.broken(f"{WHO} failed when it was asked what it is missing: OSError: the model "
                    "cannot be looked for.")
        # It is asked each time, so it is an engine again once it answers.
        self.packages.mode("")
        self.assertEqual(self.choose("stand-in")[0].name, "stand-in")


class Reading(Case):
    """What `read` returns, for a picture of 640 by 480 pixels."""

    def setUp(self):
        super().setUp()
        self.picture = jpeg(self.tmp / "001.jpg")

    def read(self, *answer):
        """What the engine of a package gives for the picture where its own code returns this."""
        self.packages.answer(list(answer))
        return self.made.read(self.picture)

    def test_a_line_is_given_with_its_text_and_its_box_and_nothing_else(self):
        self.made = self.engine()
        self.assertEqual(self.read(line(score=0.98), line("QF-20817", 0, 0, 640, 480)),
                         [line(), line("QF-20817", 0, 0, 640, 480)])
        self.assertEqual(self.read(), [], "a picture without words")
        # The engine is given a `Path`, whatever the caller has.
        self.made.read(str(self.picture))
        self.assertEqual({noted.split()[0] for noted in self.packages.notes("read")}, {"001.jpg"})

    def test_blanks_and_line_feeds_become_one_blank_and_those_at_the_ends_go(self):
        self.made = self.engine()
        self.assertEqual([found["text"] for found in self.read(
            line("  found   stock "), line("found\nstock"), line("\tfound \r\n stock\n"),
            line("found\u00a0stock"))], ["found stock"] * 4)

    def test_a_line_without_a_text_is_dropped(self):
        self.made = self.engine()
        self.assertEqual(self.read(line(""), line(" \n "), line("a")), [line("a")])

    def test_a_box_that_reaches_over_an_edge_is_cut_there(self):
        self.made = self.engine()
        for given, cut in (
                ((-5, 20, 30, 12), (0, 20, 25, 12)), ((10, -5, 30, 12), (10, 0, 30, 7)),
                ((620, 20, 30, 12), (620, 20, 20, 12)), ((10, 475, 30, 12), (10, 475, 30, 5)),
                ((-5, -5, 700, 700), (0, 0, 640, 480)), ((639, 479, 9, 9), (639, 479, 1, 1)),
                ((-5, -5, 6, 6), (0, 0, 1, 1))):
            with self.subTest(given=given):
                self.assertEqual(self.read(line("a", *given)), [line("a", *cut)])

    def test_a_line_whose_box_has_no_part_in_the_picture_is_dropped(self):
        self.made = self.engine()
        for given in ((640, 20, 30, 12), (10, 480, 30, 12), (-30, 20, 30, 12), (10, -12, 30, 12),
                      (10, 20, 0, 12), (10, 20, 30, 0), (900, 900, 1, 1), (10, 20, -5, 12),
                      (10, 20, 30, -5)):
            with self.subTest(given=given):
                self.assertEqual(self.read(line("a", *given), line("b")), [line("b")])

    def test_numbers_that_count_as_whole_ones(self):
        """A number of another library that says what whole number it is, as numpy's do."""
        self.made = self.engine()
        self.packages.answer("[{'text': 'a', 'top': 20, 'width': 30, 'height': 12, 'left': "
                             "type('Whole', (), {'__index__': lambda self: 10})()}]")
        [found] = self.made.read(self.picture)
        self.assertEqual(found, line("a"))
        self.assertEqual({type(found[key]) for key in ("left", "top", "width", "height")}, {int})

    def test_every_other_form_is_refused_with_a_sentence_that_says_what_is_wrong(self):
        self.made = self.engine()

        def refused(answer, wrong):
            """`answer` is the text of the expression that the engine returns."""
            with self.subTest(answer=answer):
                self.packages.answer(answer)
                self.assertEqual(self.refused(self.made.read, self.picture),
                                 "stand-in gave something else than a list of lines, each with "
                                 f"`text`, `left`, `top`, `width` and `height`: {wrong}.")

        whole = line(SCREEN)
        for answer in ("None", repr(SCREEN), "5", repr(whole), f"({whole},)", f"iter([{whole}])"):
            refused(answer, "it is no list")
        for one in (repr(SCREEN), "None", f"[{SCREEN!r}, 1, 2, 3, 4]", "{}",
                    *(repr({name: value for name, value in whole.items() if name != key})
                      for key in whole)):
            refused(f"[{line()}, {one}]", "a line is no object with all five")
        for text in ("None", "5", repr(SCREEN.encode()), f"[{SCREEN!r}]"):
            refused(f"[{whole} | {{'text': {text}}}]", "the `text` of a line is no text")
        for key in ("left", "top", "width", "height"):
            for number in ("True", "False", "2.5", "2.0", "'2'", "None", "[2]", "float('nan')"):
                refused(f"[{whole} | {{{key!r}: {number}}}]",
                        f"the `{key}` of a line is no whole number")
        # A line that would be dropped for its text is looked at all the same.
        refused(f"[{line('')} | {{'left': None}}]", "the `left` of a line is no whole number")

    def test_what_the_engine_raises_is_told_by_its_kind_alone(self):
        self.made = self.engine()
        for mode, kind in (("reading fails", "ValueError"), ("reading ends", "SystemExit"),
                           ("reading stops", "Stop"), ("an error of JobOS", "EngineError"),
                           ("reading is interrupted", "KeyboardInterrupt")):
            with self.subTest(mode=mode):
                self.packages.mode(mode)
                with self.assertNoLogs("jobos.server", "DEBUG"):
                    said = self.refused(self.made.read, self.picture)
                self.assertEqual(said, f"stand-in failed on a picture: {kind}.")

    def test_a_file_that_is_no_picture_fails_and_is_not_given_to_the_engine(self):
        self.made = self.engine()
        self.picture.write_bytes(b"no picture")
        self.assertEqual(self.refused(self.made.read, self.picture),
                         "stand-in failed on a picture: ValueError.")
        self.assertEqual(self.refused(self.made.read, self.tmp / "none.jpg"),
                         "stand-in failed on a picture: FileNotFoundError.")
        self.assertEqual(self.packages.notes("read"), [])

    def test_an_engine_that_takes_the_picture_away_has_read_it_all_the_same(self):
        self.made = self.engine([line()], mode="takes the picture away")
        self.assertEqual(self.made.read(self.picture), [line()])

    def test_what_the_engine_leaves_beside_the_picture_is_gone(self):
        """Files whose names begin with that of the picture, but for those that were there. One
        of another name is not the engine's: the server writes into the same directory."""
        self.made = self.engine([line()], mode="leaves files")
        jpeg(self.tmp / "002.jpg")
        for name in ("001.jpg.kept", "times.txt"):
            (self.tmp / name).write_text("kept", encoding="utf-8")
        there = ["001.jpg", "001.jpg.kept", "002.jpg", "enough", "times.txt"]
        self.assertEqual(self.made.read(self.picture), [line()])
        self.assertEqual(sorted(os.listdir(self.tmp)), there)
        self.packages.mode("leaves files and fails")
        self.assertEqual(self.refused(self.made.read, self.picture),
                         "stand-in failed on a picture: ValueError.")
        self.assertEqual(sorted(os.listdir(self.tmp)), there)


class Proving(Case):
    """The picture with known words, which an engine reads before the first real one."""

    def prove(self, engine):
        """Has the engine read it in a directory that holds two files. They are all that is
        there afterward, however it ends."""
        for name in ("001.jpg", "enough"):
            (self.tmp / name).write_bytes(b"\0")
        try:
            return text_engines.prove(engine, self.tmp)
        finally:
            self.assertEqual(sorted(os.listdir(self.tmp)), ["001.jpg", "enough"])

    def test_an_engine_that_reads_one_of_the_words_works(self):
        engine = self.engine()
        for text in ("answer", "a MARKET stall", "Yellow", "(seven)", *text_engines.KNOWN):
            with self.subTest(text=text):
                self.packages.answer([line("no such word"), line(text)])
                self.assertIsNone(self.prove(engine))

    def test_it_reads_a_copy_of_the_picture_that_jobos_brings(self):
        self.prove(self.engine([line("answer")]))
        [noted] = self.packages.notes("read")
        held = (Path(text_engines.__file__).parent / "probe.jpg").read_bytes()
        self.assertEqual(noted, f"probe.jpg {hashlib.sha256(held).hexdigest()}")

    def test_an_engine_that_reads_none_of_the_words_is_broken(self):
        sentence = ("stand-in is installed, and reads none of the words in the picture that "
                    "JobOS tries it with.")
        engine = self.engine()
        for answer in ([], [line("marketwindow")], [line("a"), line("other words")],
                       # Words outside of the picture, which is 480 by 160 pixels.
                       [line("answer", 480, 0)]):
            with self.subTest(answer=answer):
                self.packages.answer(answer)
                self.assertEqual(self.refused(self.prove, engine), sentence)

    def test_an_engine_that_raises_on_it_is_broken_and_leaves_nothing(self):
        engine = self.engine(mode="reading fails")
        for mode, kind in (("reading fails", "ValueError"), ("reading stops", "Stop"),
                           ("leaves files and fails", "ValueError")):
            with self.subTest(mode=mode):
                self.packages.mode(mode)
                self.assertEqual(self.refused(self.prove, engine), "stand-in failed on the "
                                 f"picture that JobOS tries it with: {kind}.")

    def test_an_engine_that_answers_in_another_form_is_broken_for_that(self):
        engine = self.engine([SCREEN])
        self.assertIn("a line is no object with all five", self.refused(self.prove, engine))

    def test_where_the_copy_cannot_be_made_the_sentence_has_the_systems_words(self):
        engine = self.engine([line("answer")])
        said = self.refused(text_engines.prove, engine, self.tmp / "none")
        self.assertTrue(said.startswith("The picture that JobOS tries stand-in with could not be "
                                        f"laid out: {self.tmp / 'none' / 'probe.jpg'} cannot be "
                                        "used: "), said)
        self.assertNotIn("Errno", said)
        self.assertEqual(self.packages.notes("read"), [])

    def test_the_picture_has_the_size_that_it_is_said_to_have_and_travels_with_the_package(self):
        held = Path(text_engines.__file__).parent / "probe.jpg"
        self.assertEqual(text_engines.size(held), (480, 160))
        self.assertLess(held.stat().st_size, 30_000)
        self.assertEqual(sorted(text_engines.KNOWN), sorted(
            "market window yellow paper seven letters second answer".split()))
        packed = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertIn("probe.jpg",
                      packed["tool"]["setuptools"]["package-data"]["jobos.server"])


class Size(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "001.jpg"

    def written(self, data):
        self.path.write_bytes(data)
        return self.path

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg makes the pictures")
    def test_of_pictures_that_ffmpeg_makes(self):
        lossless = ["-pix_fmt", "yuvj420p", "-c:v", "ljpeg"]
        for more, wide, high in ((["-q:v", "4"], 1920, 1080), (["-q:v", "4"], 641, 359),
                                 (["-q:v", "4"], 16, 3000), (lossless, 320, 200)):
            with self.subTest(more=more, wide=wide):
                subprocess.run([programs.find("ffmpeg"), "-v", "error", "-nostdin", "-y", "-f",
                                "lavfi", "-i", f"color=c=gray:s={wide}x{high}:r=1", "-frames:v",
                                "1", *more, str(self.path)], check=True)
                self.assertEqual(text_engines.size(self.path), (wide, high))
                self.assertEqual(text_engines.size(str(self.path)), (wide, high))

    def test_every_kind_of_frame_header_is_read(self):
        kinds = [kind for kind in range(0xC0, 0xD0) if kind not in (0xC4, 0xC8, 0xCC)]
        self.assertEqual(len(kinds), 13)
        for kind in kinds:
            with self.subTest(kind=hex(kind)):
                self.assertEqual(text_engines.size(jpeg(self.path, 300, 200, kind=kind)),
                                 (300, 200))

    def test_what_stands_before_the_frame_header_is_passed_over(self):
        """Among it the tables whose markers lie between those of the frame headers, a smaller
        picture that a camera puts there whole, and bytes that fill up."""
        small = b"\xff\xd8" + frame(16, 12) + b"\xff\xd9"
        for before in (b"\xff\xe0" + struct.pack(">H", 2 + len(small)) + small,
                       *(b"\xff" + bytes([kind]) + struct.pack(">H", 11) + bytes(9)
                         for kind in (0xC4, 0xC8, 0xCC, 0xDB, 0xDD, 0xEE, 0xFE)),
                       b"\xff\xff\xff"):
            with self.subTest(before=before[:4]):
                self.assertEqual(text_engines.size(jpeg(self.path, 300, 200, before)), (300, 200))

    def test_a_file_that_is_cut_off_before_its_size_is_refused(self):
        whole = b"\xff\xd8\xff\xe0\0\x04ab" + frame(300, 200)
        enough = len(whole) - len(frame(300, 200)) + 9
        for length in range(len(whole)):
            with self.subTest(length=length):
                self.written(whole[:length])
                if length < enough:
                    with self.assertRaises(ValueError):
                        text_engines.size(self.path)
                else:
                    self.assertEqual(text_engines.size(self.path), (300, 200))

    def test_what_is_no_jpeg_is_refused(self):
        """Among it files that would have a size if what stands before the frame header were
        passed over: bytes that are no marker, and the markers that end the search."""
        inside = frame(300, 200)
        for data in (b"", b"no picture at all", b"\x89PNG\r\n\x1a\n" + inside, inside,
                     b"no" + inside, b"\xff\xd8\x0a\xe0\0\2" + inside,
                     *(b"\xff\xd8\xff" + bytes([kind]) + b"\0\2" + inside
                       for kind in (0x00, 0x01, 0xD0, 0xD7, 0xD8, 0xD9, 0xDA)),
                     b"\xff\xd8\xff\xe0\0\0" + inside,          # a length that leads nowhere
                     b"\xff\xd8\xff\xe0\0\1" + inside,
                     b"\xff\xd8" + frame(0, 200), b"\xff\xd8" + frame(300, 0)):
            with self.subTest(data=data[:12]):
                with self.assertRaises(ValueError):
                    text_engines.size(self.written(data))

    def test_a_file_that_is_not_there_is_the_systems_error(self):
        with self.assertRaises(FileNotFoundError):
            text_engines.size(self.path)


def client(identifier, name, job="acme", ended=None):
    return Client(identifier, name, "linux", job, 0.0, None, None, None, ended)


class WhatIsNotRead(unittest.TestCase):
    CLIENTS = (client("c_1", "studio", ended=5.0), client("c_2", "studio"),
               client("c_3", "laptop"), client("c_4", "laptop"),
               client("c_5", "studio", "globex"), client("c_6", "tower", "globex"))

    def skipped(self, **more):
        return text_engines.skipped(settings(**more), iter(self.CLIENTS))

    def test_a_job_covers_every_computer_of_it(self):
        self.assertEqual(self.skipped(skip_jobs=["globex"]), {"c_5", "c_6"})
        self.assertEqual(self.skipped(skip_jobs=["globex", "acme"]),
                         {found.id for found in self.CLIENTS})

    def test_a_computers_name_covers_its_every_pairing(self):
        """Also the one that ended when it was paired anew, one for another job, and two
        computers that share the name."""
        self.assertEqual(self.skipped(skip_computers=["studio"]), {"c_1", "c_2", "c_5"})
        self.assertEqual(self.skipped(skip_computers=["laptop"]), {"c_3", "c_4"})

    def test_an_identifier_covers_its_one_pairing(self):
        self.assertEqual(self.skipped(skip_computers=["c_1"]), {"c_1"})
        self.assertEqual(self.skipped(skip_computers=["c_1"], skip_jobs=["globex"]),
                         {"c_1", "c_5", "c_6"})

    def test_a_name_is_looked_for_in_its_own_list_and_as_it_is_written(self):
        self.assertEqual(self.skipped(skip_jobs=["studio", "c_1"],
                                      skip_computers=["acme", "Studio", "stud", ""]), set())

    def test_without_the_settings_and_with_another_kind_of_value_nothing_is_skipped(self):
        for more in ({}, {"skip_jobs": "acme", "skip_computers": "studio"},
                     {"skip_jobs": {"acme": True}, "skip_computers": None},
                     {"skip_jobs": ["acme", 5]}):
            with self.subTest(more=more):
                self.assertEqual(self.skipped(**more), set())
        self.assertEqual(text_engines.skipped({}, self.CLIENTS), set())

    def unmatched(self, **more):
        return text_engines.unmatched(settings(**more), iter(["acme", "globex", "empty"]),
                                      iter(self.CLIENTS))

    def test_entries_that_name_nothing_are_told_as_they_are_written(self):
        self.assertEqual(self.unmatched(skip_jobs=["acme", "Acme", "empty", "studio"],
                                        skip_computers=["tower", "c_1", "old tower", "acme"]),
                         ["Acme", "studio", "old tower", "acme"])

    def test_where_every_entry_names_something_there_is_nothing_to_tell(self):
        self.assertEqual(self.unmatched(skip_jobs=["acme", "empty"], skip_computers=["studio"]), [])
        for more in ({}, {"skip_jobs": "none", "skip_computers": [5]}):
            self.assertEqual(self.unmatched(**more), [])


class Environment(unittest.TestCase):
    def test_one_thread_no_reports_and_a_proxy_at_which_nobody_listens(self):
        nobody = "http://127.0.0.1:9"
        self.assertEqual(text_engines.environment(), {
            "OMP_NUM_THREADS": "1", "OMP_THREAD_LIMIT": "1", "OPENBLAS_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1", "ORT_DISABLE_TELEMETRY": "1",
            "HTTP_PROXY": nobody, "HTTPS_PROXY": nobody,
            "ALL_PROXY": nobody, "http_proxy": nobody, "https_proxy": nobody, "all_proxy": nobody,
            "NO_PROXY": "", "no_proxy": ""})

    def test_each_caller_gets_a_dict_of_its_own(self):
        text_engines.environment()["OMP_NUM_THREADS"] = "8"
        self.assertEqual(text_engines.environment()["OMP_NUM_THREADS"], "1")

    def test_a_python_that_has_them_from_its_start_asks_the_proxy_for_every_address(self):
        code = ("import json, urllib.request as r\n"
                "print(json.dumps([r.getproxies().get(kind) for kind in ('http', 'https')]\n"
                "                 + [bool(r.proxy_bypass('files.example.com'))]))\n")
        done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True,
                              env={**os.environ, "NO_PROXY": "*", "no_proxy": "*",
                                   **text_engines.environment()}, timeout=60)
        self.assertEqual(json.loads(done.stdout),
                         ["http://127.0.0.1:9", "http://127.0.0.1:9", False], done.stderr)


class Naming(unittest.TestCase):
    def test_the_model_stands_behind_the_name_where_there_is_one(self):
        for model, said in (("3.10.1", "one 3.10.1"), (None, "one"), ("", "one")):
            engine = types.SimpleNamespace(name="one", model=model)
            self.assertEqual(text_engines.named(engine), said)


if __name__ == "__main__":
    unittest.main()
