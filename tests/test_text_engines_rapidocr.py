"""The built-in engine `rapidocr`: when it is there, what its package is asked for, what becomes
of the answer, and what is said where the package's models are not whole or a model takes more
than one thread. The line that installs it is here as well.

The packages that it runs on are stand-ins, which the tests write into a temporary directory.
`tests/test_text_engines_real.py` has the real ones.
"""

import hashlib
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import engines, text_engines
from tests import test_text_engines_seam as seam
from tests.test_repairs8_server_install_line import JOBOS, RECOGNIZER, SOURCE, UV, Line, receipt

RAPIDOCR = '''"""A stand-in for the package `rapidocr`.

It sees the lines in the file `lines` beside the package, each with its text and its four corners
where they stand in the whole picture. Of a piece of a picture it gives the lines that lie in it,
with corners that count from the piece's own edge, as a recognizer does. It adds a line to the file
`imported` when it is imported, to `made` with its settings when a recognizer is made, and to
`read` with what it was given for each picture. The file `mode`, where there is one, says what goes
wrong.
"""
import json
from pathlib import Path
from types import SimpleNamespace

here = Path(__file__).resolve().parent.parent


def note(name, what):
    with open(here / name, "a", encoding="utf-8") as notes:
        notes.write(json.dumps(what) + "\\n")


def held(name, otherwise=""):
    try:
        return (here / name).read_text(encoding="utf-8")
    except FileNotFoundError:
        return otherwise


note("imported", __name__)
if held("mode") == "import fails":
    raise ImportError("a library that the runtime needs was not found")


class Model:
    """A model that is loaded, with the session of ONNX Runtime that runs it."""

    def __init__(self, part, params):
        note("loaded", part)
        within = params["EngineConfig.onnxruntime.intra_op_num_threads"]
        between = params["EngineConfig.onnxruntime.inter_op_num_threads"]
        if held("mode") == part + " takes two threads within":
            within = 2
        if held("mode") == part + " takes two threads between":
            between = 2
        options = SimpleNamespace(intra_op_num_threads=within, inter_op_num_threads=between)
        self.session = SimpleNamespace(session=SimpleNamespace(
            get_session_options=lambda: options))
        if held("mode") == part + " cannot be asked":
            del self.session


class RapidOCR:
    def __init__(self, config_path=None, params=None):
        note("made", {"config_path": config_path, "params": params})
        if held("mode") == "making fails":
            raise ValueError("Det.engine_type is not a valid key.")
        self.params = params
        self.text_det = self.text_cls = self.text_rec = None

    def __call__(self, picture, use_cls=None):
        whole = isinstance(picture, str)
        note("read", {"picture": picture if whole else [picture.left, picture.width],
                      "use_cls": use_cls, "threads": held("threads")})
        if held("mode") == "reading fails":
            raise RuntimeError("cannot read 'a line of the screen'")
        self.text_det = self.text_det or Model("finder", self.params)
        left, right = (0, 10**6) if whole else (picture.left, picture.left + picture.width)
        seen = [(text, corners) for text, corners in json.loads(held("lines", "[]"))
                if left <= corners[0][0] < right]
        if not seen:
            return SimpleNamespace(boxes=None, txts=None, scores=None)
        self.text_rec = self.text_rec or Model("reader", self.params)
        return SimpleNamespace(
            boxes=[[[x - left, y] for x, y in corners] for _, corners in seen],
            txts=tuple(text for text, _ in seen), scores=(0.9,) * len(seen))
'''

CV2 = '''"""A stand-in for OpenCV: a picture is its size, and a piece of it knows its left edge."""
import struct
from pathlib import Path

IMREAD_COLOR = 1


def setNumThreads(count):
    (Path(__file__).parent / "threads").write_text(str(count))


class Picture:
    def __init__(self, left, width, height):
        self.left, self.width, self.height = left, width, height

    def __getitem__(self, places):
        rows, columns = places
        if rows != slice(None) or columns.step is not None:
            raise IndexError("a stand-in is cut from its top to its bottom alone")
        return Picture(self.left + columns.start, columns.stop - columns.start, self.height)


def imdecode(data, flags):
    if flags != IMREAD_COLOR:
        raise ValueError("a picture without its colors")
    height, width = struct.unpack(">HH", data[data.index(b"\\xff\\xc0") + 5:][:4])
    return Picture(0, width, height)
'''

NUMPY = '''"""A stand-in for numpy, of which the bytes of a file are asked."""
uint8 = "bytes"


def frombuffer(data, dtype):
    if dtype != uint8:
        raise TypeError("a file is a row of bytes")
    return data
'''

PACKAGES = ("rapidocr", "onnxruntime", "cv2", "numpy")
LINE = f"{UV}--with rapidocr==3.10.1 --with onnxruntime {SOURCE}"
"""The line that installs the recognizer, for a JobOS that uv installed with nothing beside it."""

AGAIN = LINE.replace("--with rapidocr", "--reinstall-package rapidocr --with rapidocr")
MEASURED = {"EngineConfig.onnxruntime.intra_op_num_threads": 1,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1, "Global.log_level": "error"}

KNOWN = [["market window", 22, 21, 125, 21], ["yellow paper", 20, 55, 110, 21],
         ["seven letters", 21, 89, 112, 20], ["second answer", 21, 122, 128, 20]]
"""The lines of the picture with known words."""


def corners(left, top, width, height):
    return [[left, top], [left + width, top], [left + width, top + height], [left, top + height]]


class Installed(seam.Packages):
    """The packages of the engine, as an install leaves them."""

    def __init__(self, case):
        super().__init__(case)
        # A computer on which the tests run can have the real packages. They are neither found
        # beside the stand-ins nor taken for them, and are left as they were.
        path = [place for place in sys.path
                if not any((Path(place or ".") / name).is_dir() for name in PACKAGES)]
        for patch in (mock.patch.object(sys, "path", path), mock.patch.dict(sys.modules)):
            patch.start()
            case.addCleanup(patch.stop)
        for name in PACKAGES:
            sys.modules.pop(name, None)
        self.package = self.root / "rapidocr"

    def runtime(self):
        (self.root / "onnxruntime").mkdir()
        (self.root / "onnxruntime" / "__init__.py").write_text("", encoding="utf-8")
        self.add("onnxruntime", "1.32.0", modules={"cv2": CV2, "numpy": NUMPY}, points="")

    def recognizer(self, version="3.10.1", metadata=None):
        """The package `rapidocr` with its models and with its list of checksums, in which other
        files stand as well."""
        (self.package / "models").mkdir(parents=True)
        (self.package / "__init__.py").write_text(RAPIDOCR, encoding="utf-8")
        for name in (*text_engines.Rapidocr.MODELS, "ch_ppocr_mobile_v2.0_cls_mobile.onnx"):
            (self.package / "models" / name).write_bytes(f"the network of {name}".encode() * 99)
        self.listed()
        self.add("rapidocr", version, modules={}, metadata=metadata, points="")

    def listed(self, *left_out, sums=None):
        """Write the package's list, without the models that are `left_out` and with other
        checksums where `sums` has some."""
        text = "fonts:\n  ch:\n    path: https://example.com/fonts/one.ttf\n    SHA256: 0a1b\n\n"
        for runtime in ("onnxruntime", "openvino"):
            text += f"{runtime}:\n  PP-OCRv6:\n    det:\n"
            for name in sorted((self.package / "models").iterdir()):
                if name.name not in left_out:
                    found = hashlib.sha256(name.read_bytes()).hexdigest()
                    text += (f"      multi_{name.stem}:\n"
                             f"        model_dir: https://example.com/v3/onnx/det/{name.name}\n"
                             f"        SHA256: {(sums or {}).get(name.name, found)}\n")
        (self.package / "default_models.yaml").write_text(text, encoding="utf-8")

    def lines(self, given):
        """What stands in the picture: each line's text and its box."""
        (self.root / "lines").write_text(json.dumps(
            [[text, corners(*box)] for text, *box in given]), encoding="utf-8")

    def noted(self, name):
        return [json.loads(line) for line in self.notes(name)]


class Case(seam.Case):
    def setUp(self):
        super().setUp()
        self.packages = Installed(self)
        # JobOS as uv installs it: without pip, from this address, with nothing beside it, and
        # with nothing that has to be said beside the line.
        importable = engines._importable
        for name, value in (("_source", lambda: SOURCE), ("_beside", lambda: {}),
                            ("before_install", lambda: None),
                            ("_importable", lambda name: name != "pip" and importable(name))):
            patch = mock.patch.object(engines, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def installed(self, **more):
        """The engine as the settings choose it, with both packages there."""
        self.packages.runtime()
        self.packages.recognizer(**more)
        self.packages.lines(KNOWN)
        engine, sentence = self.choose()
        self.assertIsNone(sentence)
        return engine

    def prove(self, engine):
        try:
            return text_engines.prove(engine, self.tmp)
        finally:
            self.assertEqual(list(self.tmp.iterdir()), [])


class WhereItIs(Case):
    def test_it_is_there_where_python_finds_both_packages_and_neither_is_imported(self):
        engine = self.installed()
        self.assertEqual((engine.name, engine.model), ("rapidocr", "3.10.1"))
        self.assertEqual(text_engines.named(engine), "rapidocr 3.10.1")
        self.assertIsNone(engine.missing())
        self.assertEqual(self.choose("rapidocr")[0].name, "rapidocr")
        self.assertEqual(self.packages.notes("imported"), [])
        self.assertEqual([name for name in PACKAGES if name in sys.modules], [])

    def test_each_package_alone_is_not_enough(self):
        lacks = (None, f"No text recognition is installed. Install it with: {LINE}")
        self.assertEqual(self.choose(), lacks)
        self.assertEqual(self.choose("rapidocr"), lacks)
        self.packages.recognizer()
        self.assertEqual(self.choose(), lacks)
        # A process that runs already finds a package that was installed a moment ago.
        self.packages.runtime()
        self.assertEqual(text_engines.named(self.choose()[0]), "rapidocr 3.10.1")

    def test_the_runtime_alone_is_not_enough(self):
        """The recognizer for speech brings it as well."""
        self.packages.runtime()
        self.assertEqual(self.choose()[1],
                         f"No text recognition is installed. Install it with: {LINE}")

    def test_what_has_to_be_known_before_the_line_is_run_stands_below_it(self):
        with mock.patch.object(engines, "_left_out", lambda: "It may lack a package."), \
                mock.patch.object(engines, "before_install", lambda: "End the server first."):
            self.assertEqual(self.choose()[1], "No text recognition is installed. Install it with:"
                             f"\n\n    {LINE}\n\nIt may lack a package. End the server first.")

    def test_a_package_that_does_not_say_its_version_is_named_without_one(self):
        engine = self.installed(metadata="Metadata-Version: 2.1\nName: rapidocr\n")
        self.assertIsNone(engine.model)
        self.assertEqual(text_engines.named(engine), "rapidocr")


class Reading(Case):
    def picture(self, width=1920, height=1080):
        return seam.jpeg(self.tmp / "001.jpg", width, height)

    def test_the_package_is_asked_as_it_was_measured(self):
        """With one thread, and without its step for lines that stand upside down."""
        engine, picture = self.installed(), self.picture()
        engine.read(picture)
        engine.read(str(picture))
        self.assertEqual(self.packages.noted("made"), [{"config_path": None, "params": MEASURED}],
                         "it is made once")
        self.assertEqual(self.packages.noted("read"), [
            {"picture": str(picture), "use_cls": False, "threads": "1"}] * 2)

    def test_the_four_corners_of_a_line_become_the_box_that_holds_them(self):
        engine = self.installed()
        (self.packages.root / "lines").write_text(json.dumps([
            ["level", corners(10, 20, 30, 12)],
            ["falling", [[12.6, 40.2], [90.1, 44.9], [89.4, 60.3], [11.9, 55.6]]],
            ["rising", [[11.9, 144.9], [89.4, 140.2], [90.1, 155.6], [12.6, 160.3]]]]),
            encoding="utf-8")
        self.assertEqual(engine.read(self.picture()), [
            seam.line("level"), seam.line("falling", 11, 40, 80, 21),
            seam.line("rising", 11, 140, 80, 21)])

    def test_a_picture_in_which_the_package_finds_nothing_has_no_words(self):
        engine = self.installed()
        self.packages.lines([])
        self.assertEqual(engine.read(self.picture()), [])
        self.assertEqual(self.packages.noted("loaded"), ["finder"])

    def test_what_the_package_raises_on_a_picture_is_told_by_its_kind_alone(self):
        engine = self.installed()
        self.packages.mode("reading fails")
        self.assertEqual(self.refused(engine.read, self.picture()),
                         "rapidocr failed on a picture: RuntimeError.")

    def assertPieces(self, width, height, *pieces):
        """Has a picture of this size read, with a line at the left edge of each piece that is
        expected and one at its right, and holds the lines and the pieces to it. No piece stands
        for a picture that is read whole."""
        self.packages.lines([])
        spots = [spot for left, wide in pieces or [(0, width)] for spot in (left, left + wide - 9)]
        lines = [[f"line at {spot}", spot, 30, 9, 12] for spot in spots]
        self.packages.lines(lines)
        (self.packages.root / "read").unlink(missing_ok=True)
        picture = self.picture(width, height)
        self.assertEqual(self.engine_.read(picture),
                         [seam.line(text, *box) for text, *box in lines])
        self.assertEqual([noted["picture"] for noted in self.packages.noted("read")],
                         [list(piece) for piece in pieces] or [str(picture)])

    def test_two_screens_in_one_picture_are_read_apart_and_stand_where_they_stood(self):
        self.engine_ = self.installed()
        self.assertPieces(3840, 1080, (0, 1920), (1920, 1920))
        self.assertPieces(2161, 1080, (0, 1080), (1080, 1081))
        self.assertPieces(4000, 1000, (0, 2000), (2000, 2000))
        self.assertPieces(1000, 400, (0, 500), (500, 500))

    def test_a_picture_whose_halves_are_still_too_wide_is_read_in_more_pieces(self):
        self.engine_ = self.installed()
        self.assertPieces(5760, 1080, (0, 1920), (1920, 1920), (3840, 1920))
        self.assertPieces(4001, 1000, (0, 1333), (1333, 1334), (2667, 1334))
        self.assertPieces(8001, 1000, (0, 1600), (1600, 1600), (3200, 1600), (4800, 1600),
                          (6400, 1601))

    def test_a_picture_that_is_no_more_than_twice_as_wide_as_high_is_read_whole(self):
        self.engine_ = self.installed()
        self.assertPieces(2160, 1080)
        self.assertPieces(3840, 2160)
        self.assertPieces(6400, 3200)


class NothingIsFetched(Case):
    """The package fetches a model that is missing or damaged as soon as it is asked to load it.
    So it is asked for nothing, and is not even imported, unless its models are whole."""

    SENTENCE = f"The models of rapidocr 3.10.1 are not whole: install it again with: {AGAIN}"

    def models(self):
        return [self.packages.package / "models" / name for name in text_engines.Rapidocr.MODELS]

    def assertNotWhole(self, engine, sentence=SENTENCE):
        self.assertEqual(self.refused(self.prove, engine), sentence)
        self.assertEqual(self.refused(engine.read, seam.jpeg(self.tmp / "001.jpg")), sentence)
        (self.tmp / "001.jpg").unlink()
        for name in ("imported", "made", "loaded", "read"):
            self.assertEqual(self.packages.notes(name), [])
        self.assertEqual([name for name in PACKAGES if name in sys.modules], [])

    def test_models_that_are_whole(self):
        self.assertIsNone(self.prove(self.installed()))
        self.assertEqual(self.packages.noted("loaded"), ["finder", "reader"])

    def test_a_model_that_is_missing(self):
        engine = self.installed()
        for model in self.models():
            with self.subTest(model=model.name):
                held = model.read_bytes()
                model.unlink()
                self.assertNotWhole(engine)
                model.write_bytes(held)
        self.assertIsNone(self.prove(engine), "it works again once it is whole again")

    def test_a_model_that_is_damaged(self):
        engine = self.installed()
        for model in self.models():
            held = model.read_bytes()
            for damaged in (b"", held[:-1], held + b"\0", held[:50] + b"\0" + held[51:]):
                with self.subTest(model=model.name, size=len(damaged)):
                    model.write_bytes(damaged)
                    self.assertNotWhole(engine)
            model.write_bytes(held)

    def test_a_model_that_is_not_loaded_need_not_be_there(self):
        """The one for lines that stand upside down."""
        engine = self.installed()
        (self.packages.package / "models" / "ch_ppocr_mobile_v2.0_cls_mobile.onnx").unlink()
        self.assertIsNone(self.prove(engine))

    def test_a_list_that_does_not_name_a_model_or_has_another_checksum_for_it(self):
        engine = self.installed()
        for name in text_engines.Rapidocr.MODELS:
            with self.subTest(name=name):
                self.packages.listed(name)
                self.assertNotWhole(engine)
                self.packages.listed(sums={name: "0" * 64})
                self.assertNotWhole(engine)

    def test_two_models_under_each_others_name(self):
        engine = self.installed()
        one, other = self.models()
        held = one.read_bytes()
        one.write_bytes(other.read_bytes())
        other.write_bytes(held)
        self.assertNotWhole(engine)

    def test_a_list_that_is_not_there_or_has_another_form(self):
        engine = self.installed()
        place = self.packages.package / "default_models.yaml"
        text = place.read_text(encoding="utf-8")
        for given in (b"", b"\xff\xfe\0", text.replace("SHA256", "sha256").encode(),
                      text.replace("model_dir", "address").encode()):
            with self.subTest(given=given[:20]):
                place.write_bytes(given)
                self.assertNotWhole(engine)
        place.unlink()
        self.assertNotWhole(engine)

    def test_what_an_uninstall_left_of_the_package(self):
        """A directory without the package's own files, which Python still finds by its name."""
        engine = self.installed()
        (self.packages.package / "__init__.py").unlink()
        (self.packages.package / "default_models.yaml").unlink()
        self.assertNotWhole(engine)

    def test_another_version_of_the_package_is_named_with_the_line_for_the_one_that_fits(self):
        engine = self.installed(version="3.4.0")
        self.packages.listed(*text_engines.Rapidocr.MODELS)
        self.assertNotWhole(engine, self.SENTENCE.replace("of rapidocr 3.10.1",
                                                          "of rapidocr 3.4.0"))

    def test_what_has_to_be_known_before_the_line_is_run_stands_below_it_here_too(self):
        engine = self.installed()
        self.models()[0].unlink()
        with mock.patch.object(engines, "before_install", lambda: "End the server first."):
            self.assertNotWhole(engine, "The models of rapidocr 3.10.1 are not whole: install it "
                                        f"again with:\n\n    {AGAIN}\n\nEnd the server first.")


class Proving(Case):
    def test_the_picture_with_known_words_is_read_and_a_second_picture_loads_nothing_more(self):
        engine = self.installed()
        self.assertIsNone(self.prove(engine))
        engine.read(seam.jpeg(self.tmp / "001.jpg"))
        self.assertEqual(self.packages.noted("loaded"), ["finder", "reader"])
        self.assertEqual(len(self.packages.notes("made")), 1)

    def test_a_package_that_cannot_be_loaded_is_said_with_the_errors_words(self):
        """No picture of a screen has been read by then, so the error can hold nothing of one."""
        engine = self.installed()
        for mode, said in (
                ("import fails", "ImportError: a library that the runtime needs was not found."),
                ("making fails", "ValueError: Det.engine_type is not a valid key.")):
            with self.subTest(mode=mode):
                self.packages.mode(mode)
                self.assertEqual(self.refused(self.prove, engine), "rapidocr 3.10.1 is installed "
                                 f"and could not be loaded: {said}")

    def test_what_windows_is_usually_missing_for_the_package_is_named(self):
        self.packages.mode("import fails")
        engine = self.installed()
        with mock.patch.object(engines, "lacks_runtime",
                               lambda error: f" It is a {type(error).__name__}."):
            self.assertEqual(self.refused(self.prove, engine),
                             "rapidocr 3.10.1 is installed and could not be loaded: ImportError: a "
                             "library that the runtime needs was not found. It is a ImportError.")

    def test_an_engine_that_raises_on_the_picture_or_reads_none_of_its_words(self):
        engine = self.installed()
        self.packages.lines([["other words", 1, 1, 9, 9]])
        self.assertEqual(self.refused(self.prove, engine), "rapidocr is installed, and reads none "
                         "of the words in the picture that JobOS tries it with.")
        self.packages.mode("reading fails")
        self.assertEqual(self.refused(self.prove, engine), "rapidocr failed on the picture that "
                         "JobOS tries it with: RuntimeError.")

    def test_a_model_that_takes_more_than_one_thread(self):
        sentence = ("rapidocr 3.10.1 does not keep to one thread, so JobOS does not use it. JobOS "
                    f"is made for rapidocr 3.10.1; install that with: {LINE}")
        self.installed()
        for part in ("finder", "reader"):
            for wrong in ("takes two threads within", "takes two threads between",
                          "cannot be asked"):
                with self.subTest(part=part, wrong=wrong):
                    self.packages.mode(f"{part} {wrong}")
                    self.assertEqual(self.refused(self.prove, self.choose()[0]), sentence)

    def test_the_version_that_takes_more_threads_is_the_one_that_is_named(self):
        engine = self.installed(version="3.11.0")
        self.packages.mode("reader takes two threads within")
        with mock.patch.object(engines, "before_install", lambda: "End the server first."):
            self.assertEqual(self.refused(self.prove, engine),
                             "rapidocr 3.11.0 does not keep to one thread, so JobOS does not use "
                             "it. JobOS is made for rapidocr 3.10.1; install that with:"
                             f"\n\n    {LINE}\n\nEnd the server first.")


class SeveralPackages(Line):
    """The line for more than one package. That for one is in the tests of the recognizer for
    speech, which it was made for."""

    def line(self, **more):
        return engines.line_for(*text_engines.PACKAGES, **more)

    def test_each_is_named_in_the_order_given_after_what_is_there(self):
        self.keep(receipt(JOBOS))
        self.assertEqual(self.line(), LINE)
        self.keep(receipt(JOBOS, RECOGNIZER, '{ name = "one", specifier = ">=2" }'))
        self.assertEqual(self.line(), f'{UV}--with faster-whisper --with "one>=2" '
                                      f"--with rapidocr==3.10.1 --with onnxruntime {SOURCE}")

    def test_one_with_a_version_takes_the_place_of_the_one_that_is_there(self):
        self.keep(receipt(JOBOS, '{ name = "rapidocr", specifier = "==3.4.0" }', RECOGNIZER,
                          '{ name = "onnxruntime", specifier = "==1.23.2" }'))
        self.assertEqual(self.line(), f"{UV}--with rapidocr==3.10.1 --with faster-whisper "
                                      f"--with onnxruntime==1.23.2 {SOURCE}")

    def test_the_line_for_pip_names_them_and_nothing_else(self):
        self.pip = True
        with mock.patch.object(sys, "executable", "/opt/python"):
            self.assertEqual(self.line(),
                             "/opt/python -m pip install rapidocr==3.10.1 onnxruntime")
            self.assertEqual(self.line(anew="rapidocr"), "/opt/python -m pip install "
                             "--force-reinstall rapidocr==3.10.1 onnxruntime")

    def test_a_package_that_is_to_be_installed_again_is_named_so(self):
        self.keep(receipt(JOBOS, RECOGNIZER, '{ name = "rapidocr", specifier = "==3.10.1" }',
                          '{ name = "onnxruntime" }'))
        self.assertEqual(self.line(anew="rapidocr"),
                         f"{UV}--reinstall-package rapidocr --with faster-whisper "
                         f"--with rapidocr==3.10.1 --with onnxruntime {SOURCE}")


# The tests of the line for one package belong to the module that they come from.
del Line


if __name__ == "__main__":
    unittest.main()
