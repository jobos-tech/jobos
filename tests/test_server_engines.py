"""The engines of speech recognition: which one the settings choose, what each needs, and
how each is called. No recognizer runs here: a stand-in module takes the place of the
`faster-whisper` package, and a stand-in program that of a recognizer of the person's own."""

import concurrent.futures
import json
import os
import platform
import struct
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import types
import unittest
import wave
from pathlib import Path
from unittest import mock

from jobos import app_control, programs
from jobos.server import engines, transcribe
from tests.test_about import installed, not_installed

ROOT = Path(__file__).resolve().parent.parent

UV = "uv tool install --python 3.13 --with faster-whisper "
"""How the line begins that installs the recognizer with uv: on the Python for which the
recognizer's packages are built on every system. What JobOS was installed from follows."""

REPOSITORY = "https://github.com/jobos-tech/jobos/archive/refs/heads/main.tar.gz"

ANEW = ("That line installs JobOS anew on Python 3.13: before you run it, end the recorder, the "
        "server and the icon with `jobos client stop`, `jobos server stop` and `jobos client icon "
        "off`, and start them again afterward.")
"""What follows the line for uv where JobOS runs on another Python than the line names."""

HELD = ("Before you run that line, end the recorder, the server and the icon with `jobos client "
        "stop`, `jobos server stop` and `jobos client icon off`, because Windows cannot replace a "
        "program that runs, and start them again afterward.")
"""What follows the line for uv on Windows, whatever Python JobOS runs on."""

COMMIT = "0123456789abcdef0123456789abcdef01234567"

# A directory as this system writes it, the same with a space in its name, and the address
# of each as an installer writes it into the metadata of what it installs from there.
if os.name == "nt":
    DIRECTORY, SPACED = "C:\\opt\\jobos", "C:\\opt\\my jobos"
    DIRECTORY_ADDRESS, SPACED_ADDRESS = "file:///C:/opt/jobos", "file:///C:/opt/my%20jobos"
else:
    DIRECTORY, SPACED = "/opt/jobos", "/opt/my jobos"
    DIRECTORY_ADDRESS, SPACED_ADDRESS = "file:///opt/jobos", "file:///opt/my%20jobos"

RECOGNIZER = '''"""A stand-in for a recognizer. It notes how it was called in `called.json` beside
itself, and then does what the file `mode` beside it says: print pieces, fail, or print
something that is no list of pieces."""
import json
import sys
from pathlib import Path

here = Path(__file__).parent
(here / "called.json").write_text(json.dumps(sys.argv[1:]))
mode = (here / "mode").read_text() if (here / "mode").exists() else "pieces"
if mode == "fails":
    print("loading the model")
    print("a line of noise", file=sys.stderr)
    print("the model is not there", file=sys.stderr)
    sys.exit(3)
if mode == "silent":
    sys.exit(4)
if mode == "words":
    print("this is not JSON")
elif mode == "shape":
    print(json.dumps([{"start": 1, "text": "no end"}]))
else:
    print(json.dumps([{"start": 0.5, "end": 2, "text": " Good morning."},
                      {"start": 3, "end": 4.25, "text": "Shall we start?"}]))
'''


class Piece:
    """A piece as the package gives it. Its words are None where the model was not asked for
    them, as the package has it."""

    def __init__(self, start, end, text, words=None):
        self.start, self.end, self.text, self.words = start, end, text, words


class Word:
    """A word of a piece as the package gives it: its two times, and the word with the space
    that stands before it."""

    def __init__(self, start, end, word):
        self.start, self.end, self.word = start, end, word


def timed(*words):
    """Words from `(start, end, word)`, with the space before each."""
    return [Word(start, end, " " + word) for start, end, word in words]


def on_python(version):
    """Stand in for the Python that runs JobOS, for the length of a `with`. `version` is how
    uv names one, such as `3.13`."""
    return mock.patch.object(engines, "_python", lambda: version)


def nothing_before(sentence=None):
    """As where nothing has to be done before the line that installs the recognizer is run,
    which is so on the Python that the line names and on a system other than Windows; or
    as where `sentence` says what has to be done. uv holds nothing beside JobOS there. For
    the length of a `with`."""
    return mock.patch.multiple(engines, before_install=lambda system=None: sentence,
                               _beside=lambda: {})


def stand_in_package(calls, hears=()):
    """A module that takes the place of `faster_whisper` and notes how it is used. Its model
    hears the pieces of `hears`, as they are when it is asked, and two pieces of its own
    where there are none."""
    class WhisperModel:
        def __init__(self, *args, **kwargs):
            calls.append(("model", args, kwargs))

        def transcribe(self, *args, **kwargs):
            calls.append(("transcribe", args, kwargs))
            heard = list(hears) or [Piece(0.0, 1.5, " Good morning."), Piece(2, 3, " Yes.")]
            # The package gives what it hears one piece at a time, as it gets to it.
            return iter(heard), object()

    module = types.ModuleType("faster_whisper")
    module.WhisperModel = WhisperModel
    return module


class Samples:
    """What the stand-in for numpy makes of the bytes of a file: the numbers, and of which
    kind they are said to be."""

    def __init__(self, values, kind):
        self.values, self.kind = values, kind

    def __len__(self):
        return len(self.values)

    def __getitem__(self, place):
        return Samples(self.values[place], self.kind)

    def astype(self, kind):
        return Samples([float(value) for value in self.values], kind)

    def __truediv__(self, by):
        return Samples([value / by for value in self.values], self.kind)


def stand_in_numpy():
    """A module that takes the place of `numpy`, as far as the recognizer's samples are made
    with it. It reads 16-bit numbers that are written low byte first, and nothing else."""
    def frombuffer(data, dtype):
        if dtype != "<i2":
            raise TypeError(f"the stand-in reads <i2 and not {dtype}")
        return Samples(list(struct.unpack(f"<{len(data) // 2}h", data)), dtype)

    def concatenate(parts):
        [kind] = {part.kind for part in parts}
        return Samples([value for part in parts for value in part.values], kind)

    module = types.ModuleType("numpy")
    module.float32 = "float32"
    module.frombuffer, module.concatenate = frombuffer, concatenate
    module.zeros = lambda count, dtype: Samples([0.0] * count, dtype)
    return module


def sound_file(path, numbers, channels=1, width=2, rate=16000):
    """Write `numbers` as the samples of a WAV file, mono at 16 bits and 16 kHz unless told
    otherwise, which is how JobOS writes the sound that it has transcribed."""
    with wave.open(str(path), "wb") as sound:
        sound.setnchannels(channels)
        sound.setsampwidth(width)
        sound.setframerate(rate)
        sound.writeframes(struct.pack(f"<{len(numbers)}h", *numbers) if width == 2
                          else bytes(number % 256 for number in numbers))
    return path


class Choosing(unittest.TestCase):
    def choose(self, **given):
        return engines.choose({"transcribe": given})

    def without_the_package(self):
        return mock.patch.object(engines, "_importable", lambda name: False)

    def test_the_engine_named_in_the_settings_is_used(self):
        engine, missing = self.choose(engine="command", command=[sys.executable, "x.py"])
        self.assertIsInstance(engine, engines.Command)
        self.assertEqual((engine.name, engine.model, missing), ("command", None, None))
        self.assertEqual(engine.command, [sys.executable, "x.py"])
        with mock.patch.dict(sys.modules, {"faster_whisper": stand_in_package([])}):
            engine, missing = self.choose(engine="faster-whisper", model="tiny")
        self.assertIsInstance(engine, engines.FasterWhisper)
        self.assertEqual((engine.name, engine.model, missing), ("faster-whisper", "tiny", None))

    def test_without_a_choice_it_is_faster_whisper_with_the_small_model(self):
        with mock.patch.dict(sys.modules, {"faster_whisper": stand_in_package([])}):
            for settings in ({}, {"transcribe": {}}, {"transcribe": "yes"}, {"listen": "x:1"}):
                engine, missing = engines.choose(settings)
                self.assertEqual((engine.name, engine.model, missing),
                                 ("faster-whisper", "small", None), settings)

    def test_without_the_package_no_engine_is_chosen_and_the_line_that_installs_it_is_said(self):
        with self.without_the_package(), installed(None), nothing_before():
            for given in ({}, {"engine": "faster-whisper"}):
                engine, missing = self.choose(**given)
                self.assertIsNone(engine)
                self.assertEqual(missing, "No speech recognition is installed. Install it "
                                          f"with: {UV}{REPOSITORY}")

    def test_the_line_that_installs_is_for_the_python_that_runs_jobos(self):
        # With pip the recognizer is added to what is there, wherever that came from.
        with mock.patch.object(engines, "_importable", lambda name: name == "pip"), \
                installed({"url": DIRECTORY_ADDRESS, "dir_info": {}}):
            self.assertEqual(engines.install_line(),
                             f"{sys.executable} -m pip install faster-whisper"
                             if " " not in sys.executable else
                             f'"{sys.executable}" -m pip install faster-whisper')
            with mock.patch.object(sys, "executable", "/opt/my tools/python"):
                self.assertEqual(engines.install_line(),
                                 '"/opt/my tools/python" -m pip install faster-whisper')

    def test_whether_a_package_can_be_imported_is_found_without_importing_it(self):
        self.assertTrue(engines._importable("json"))
        self.assertFalse(engines._importable("no_such_package_of_jobos"))
        # A stand-in module has no specification, which the search for one refuses.
        with mock.patch.dict(sys.modules, {"faster_whisper": types.ModuleType("stand_in")}):
            self.assertTrue(engines._importable("faster_whisper"))

    def test_two_threads_can_look_for_a_package_at_the_same_moment(self):
        """Python forgets the places without a package as each search begins, in two steps: it lists
        them and takes one after the other out of its table. Where a second thread has listed the
        same place in between, taking it out fails."""
        both = threading.Barrier(2)

        class Places(dict):
            def items(self):
                listed = list(super().items())
                try:
                    both.wait(0.3)      # until the other thread has listed them as well
                except threading.BrokenBarrierError:
                    pass
                return listed

        places = Places({**sys.path_importer_cache, str(ROOT / "no such place"): None})
        with mock.patch.object(sys, "path_importer_cache", places), \
                concurrent.futures.ThreadPoolExecutor(2) as threads:
            found = list(threads.map(engines._importable, ["no_such_package_of_jobos"] * 2))
        self.assertEqual(found, [False, False])

    def test_recognition_can_be_turned_off(self):
        engine, missing = self.choose(engine="off", command=[sys.executable])
        self.assertIsNone(engine)
        self.assertIn("turned off", missing)

    def test_an_engine_that_is_not_known_is_named_with_those_that_are(self):
        engine, missing = self.choose(engine="whisper")
        self.assertIsNone(engine)
        for word in ("'whisper'", "faster-whisper", "command", "off"):
            self.assertIn(word, missing)

    def test_a_command_that_names_no_program_or_one_that_is_not_there(self):
        for command in (None, [], "recognize"):
            engine, missing = self.choose(engine="command", command=command)
            self.assertIsNone(engine)
            self.assertIn("names no program", missing)
        engine, missing = self.choose(engine="command", command=["no-such-recognizer", "-x"])
        self.assertIsNone(engine)
        self.assertIn("no-such-recognizer", missing)
        self.assertIn("was not found", missing)

    def test_the_language_and_the_words_of_the_settings(self):
        settings = {"transcribe": {"language": "en", "words": ["Acme", "Globex", 7]}}
        self.assertEqual(engines.language(settings), "en")
        self.assertEqual(engines.words(settings), ["Acme", "Globex", "7"])
        for settings in ({}, {"transcribe": {"language": "", "words": "Acme"}},
                         {"transcribe": None}):
            self.assertIsNone(engines.language(settings))
            self.assertEqual(engines.words(settings), [])


class InstalledFrom(unittest.TestCase):
    """Where the Python that runs JobOS has no pip, uv installs JobOS anew with the
    recognizer beside it. The line that says so names what that JobOS was installed from,
    as its metadata has it."""

    def source(self, said):
        """What the line names for a JobOS whose metadata says `said`."""
        with mock.patch.object(engines, "_importable", lambda name: False), installed(said):
            line = engines.install_line()
        self.assertEqual(line[:len(UV)], UV)
        return line[len(UV):]

    def test_a_git_repository_is_named_by_its_address(self):
        said = {"url": "https://example.com/user/jobos.git",
                "vcs_info": {"vcs": "git", "commit_id": COMMIT}}
        # The commit that was installed is not named: nobody asked for that one.
        self.assertEqual(self.source(said), "git+https://example.com/user/jobos.git")

    def test_a_revision_is_named_where_one_was_asked_for_at_the_install(self):
        said = {"url": "https://example.com/user/jobos.git",
                "vcs_info": {"vcs": "git", "commit_id": COMMIT, "requested_revision": "v0.1"}}
        self.assertEqual(self.source(said), "git+https://example.com/user/jobos.git@v0.1")

    def test_a_directory_is_named_by_its_path(self):
        for kind in ({}, {"editable": True}):
            self.assertEqual(self.source({"url": DIRECTORY_ADDRESS, "dir_info": kind}),
                             DIRECTORY)

    def test_a_path_with_a_space_in_it_is_quoted(self):
        self.assertEqual(self.source({"url": SPACED_ADDRESS, "dir_info": {}}), f'"{SPACED}"')

    def test_where_the_metadata_does_not_say_the_public_repository_is_named(self):
        for said in (None, "", "this is not JSON", '{"url": "https://example.com/user/jobos"',
                     # JSON, and no object.
                     "[]", "null", "7", '"https://example.com/user/jobos.git"',
                     # An object without the address, and one that does not say what kind
                     # of thing the address names.
                     {}, {"vcs_info": {"vcs": "git", "commit_id": COMMIT}},
                     {"dir_info": {}}, {"url": "https://example.com/user/jobos.git"},
                     {"url": "https://example.com/user/jobos.git", "vcs_info": {}},
                     {"url": "https://example.com/user/jobos.git", "vcs_info": "git"},
                     {"url": 7, "vcs_info": {"vcs": "git", "commit_id": COMMIT}},
                     {"url": 7, "dir_info": {}},
                     {"url": "https://example.com/user/jobos.git",
                      "vcs_info": {"vcs": "git", "commit_id": COMMIT,
                                   "requested_revision": 7}}):
            self.assertEqual(self.source(said), REPOSITORY, said)

    def test_what_is_neither_a_git_repository_nor_a_directory_here_is_not_named(self):
        for said in (
                # uv installs from no other version control than Git.
                {"url": "https://example.com/user/jobos", "vcs_info": {"vcs": "hg",
                                                                        "commit_id": COMMIT}},
                # A directory that is not one of this computer, and one that is written
                # as a path where its address belongs.
                {"url": "https://example.com/user/jobos", "dir_info": {}},
                {"url": "file://files.example.com/share/jobos", "dir_info": {}},
                {"url": DIRECTORY, "dir_info": {}}):
            self.assertEqual(self.source(said), REPOSITORY, said)

    def test_a_jobos_that_is_not_installed_names_the_public_repository(self):
        with mock.patch.object(engines, "_importable", lambda name: False), not_installed():
            self.assertEqual(engines.install_line(), UV + REPOSITORY)

    def test_the_public_repository_is_what_the_install_scripts_install(self):
        self.assertEqual(engines.REPOSITORY, REPOSITORY)
        for script in ("install.sh", "install.ps1"):
            self.assertIn(REPOSITORY, (ROOT / script).read_text(encoding="utf-8"))


class BeforeTheLine(unittest.TestCase):
    """The sentence that follows the line for uv where the recorder, the server and the icon have
    to be ended before the line is run: uv then makes the environment anew that they run from."""

    def said(self, system, python, pip=False):
        """What follows the line on that system, for a JobOS on that Python."""
        with mock.patch.object(engines, "_importable", lambda name: pip and name == "pip"), \
                on_python(python):
            return engines.before_install(system)

    def test_on_the_python_that_the_line_names_nothing_follows_it(self):
        for system in ("linux", "darwin"):
            self.assertIsNone(self.said(system, "3.13"), system)

    def test_on_another_python_the_line_is_said_to_install_jobos_anew(self):
        for system in ("linux", "darwin"):
            for python in ("3.11", "3.12", "3.14", "3.15", "3.1", "3.130", "4.13"):
                self.assertEqual(self.said(system, python), ANEW, (system, python))

    def test_on_windows_the_sentence_is_there_on_every_python(self):
        for python in ("3.13", "3.11", "3.15"):
            self.assertEqual(self.said("win32", python), HELD, python)

    def test_the_line_for_pip_has_no_such_sentence(self):
        # pip adds the recognizer to the environment that is there, on every system.
        for system in ("linux", "darwin", "win32"):
            for python in ("3.13", "3.15"):
                self.assertIsNone(self.said(system, python, pip=True), (system, python))

    def test_the_python_that_runs_jobos_is_named_as_uv_names_one(self):
        self.assertEqual(engines._python(), ".".join(platform.python_version_tuple()[:2]))
        self.assertRegex(engines._python(), r"^3\.\d+$")

    def test_without_a_system_named_it_is_the_one_that_jobos_runs_on(self):
        with mock.patch.object(engines, "_importable", lambda name: False), on_python("3.13"):
            with mock.patch.object(sys, "platform", "win32"):
                self.assertEqual(engines.before_install(), HELD)
            with mock.patch.object(sys, "platform", "linux"):
                self.assertIsNone(engines.before_install())
                # A system that is named counts, whatever JobOS runs on.
                self.assertEqual(engines.before_install("win32"), HELD)

    def test_the_sentence_names_the_python_that_the_line_names(self):
        with mock.patch.object(engines, "PYTHON", "3.99"):
            self.assertEqual(self.said("linux", "3.13"), ANEW.replace("3.13", "3.99"))
            self.assertIsNone(self.said("linux", "3.99"))

    def test_the_sentence_stands_below_the_line_in_what_the_engine_says_it_lacks(self):
        """With a sentence behind it the line stands alone. Whoever copies it has no word more."""
        lead, line = "No speech recognition is installed. Install it with:", f"{UV}{REPOSITORY}"

        def lacks(system, python):
            """What the engine says on that system, for a JobOS on that Python that uv
            holds nothing beside."""
            with mock.patch.object(engines, "_importable", lambda name: False), \
                    mock.patch.object(engines, "_beside", lambda: {}), \
                    installed(None), on_python(python), \
                    mock.patch.object(app_control, "state", lambda: 0), \
                    mock.patch.object(sys, "platform", system):
                return engines.FasterWhisper({}).missing()

        self.assertEqual(lacks("linux", "3.13"), f"{lead} {line}")
        self.assertEqual(lacks("linux", "3.15"), f"{lead}\n\n    {line}\n\n{ANEW}")
        self.assertEqual(lacks("win32", "3.13"), f"{lead}\n\n    {line}\n\n{HELD}")

    def test_with_the_package_installed_nothing_is_said_at_all(self):
        with mock.patch.dict(sys.modules, {"faster_whisper": stand_in_package([])}), \
                on_python("3.15"):
            self.assertIsNone(engines.FasterWhisper({}).missing())


# An engine that is used turns the reports of its libraries off in the environment.
@mock.patch.dict(os.environ)
class FasterWhisper(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)
        self.calls, self.hears = [], []
        package = stand_in_package(self.calls, self.hears)
        modules = mock.patch.dict(sys.modules, {"faster_whisper": package,
                                                "numpy": stand_in_numpy()})
        modules.start()
        self.addCleanup(modules.stop)

    def heard_by_the_model(self):
        """What each call of the model's `transcribe` was given to hear."""
        return [args[0] for name, args, _ in self.calls if name == "transcribe"]

    def test_it_is_called_as_a_processor_needs_it(self):
        far = sound_file(self.work / "far.wav", [0, 16384, -32768, 32767])
        near = sound_file(self.work / "near.wav", [-16384])
        engine = engines.FasterWhisper({"model": "small"})
        heard = engine.transcribe(far, "en", ["Acme", "Globex"])
        again = engine.transcribe(str(near))
        self.assertEqual(heard, [{"start": 0.0, "end": 1.5, "text": " Good morning."},
                                 {"start": 2.0, "end": 3.0, "text": " Yes."}])
        self.assertEqual(again, heard)
        # This stand-in has no voice detection that JobOS could ask itself. So the package is
        # told how long a silence it takes out (`tests.test_engine_pauses` has the other way),
        # and the model is asked for the time of every word: `test_a_piece_is_cut_...` says
        # what for.
        always = {"vad_filter": True, "vad_parameters": {"min_silence_duration_ms": 2000},
                  "word_timestamps": True}
        self.assertEqual([(name, kwargs) for name, _, kwargs in self.calls], [
            ("model", {"device": "cpu", "compute_type": "int8", "local_files_only": True}),
            ("transcribe", {"language": "en", "initial_prompt": "Acme, Globex", **always}),
            # The model is loaded once for both sides. Without a language the package
            # decides, and without words it is told nothing.
            ("transcribe", {"language": None, "initial_prompt": None, **always})])
        self.assertEqual(self.calls[0][1], ("small",))

    def heard(self, *pieces):
        """What the engine gives when the model hears these pieces."""
        self.hears[:] = pieces
        return engines.FasterWhisper({}).transcribe(sound_file(self.work / "far.wav", [0]))

    def test_a_piece_whose_words_follow_each_other_is_given_as_the_model_gave_it(self):
        whole = Piece(10.0, 13.0, " Good morning, everyone.", timed(
            (10.0, 10.4, "Good"), (10.4, 11.0, "morning,"), (12.99, 13.0, "everyone.")))
        self.assertEqual(self.heard(whole, Piece(20.0, 20.5, " Yes.", timed((20.0, 20.5, "Yes."))),
                                    Piece(30.0, 31.0, " No.", []), Piece(40, 41, " So.")),
                         [{"start": 10.0, "end": 13.0, "text": " Good morning, everyone."},
                          {"start": 20.0, "end": 20.5, "text": " Yes."},
                          {"start": 30.0, "end": 31.0, "text": " No."},
                          {"start": 40.0, "end": 41.0, "text": " So."}])

    def test_a_piece_is_cut_where_two_of_its_words_lie_a_silence_apart(self):
        """Where the package takes the silences out itself, it moves every time back to where
        it lies in the whole sound, by the words. Words on the two sides of a silence that was
        taken out then lie about as far apart as that silence was long, which is `QUIET`
        seconds or more. The piece here runs on from one stretch into two more."""
        across = Piece(5.0, 19.0, " I will check the numbers again.", timed(
            (5.0, 5.2, "I"), (5.2, 5.5, "will"), (5.5, 6.0, "check"),
            (8.0, 8.2, "the"), (8.2, 8.7, "numbers"), (18.7, 19.0, "again.")))
        self.assertEqual(engines.QUIET, 2.0)
        self.assertEqual(self.heard(across),
                         [{"start": 5.0, "end": 6.0, "text": " I will check"},
                          {"start": 8.0, "end": 8.7, "text": " the numbers"},
                          {"start": 18.7, "end": 19.0, "text": " again."}])

    def test_a_first_word_that_was_placed_before_the_silence_is_given_with_the_rest(self):
        """The first word of a piece can be heard across the join of two stretches, and the
        package then places it at the end of the earlier one: the piece is said to begin
        when the silence began. The times are those that a recognizer gave such a piece,
        with the middle of its sentence left out: it was said from 355.8 on, after eleven
        seconds of silence."""
        early = Piece(344.22, 360.26, " Good morning, everyone: this is the review.", timed(
            (344.22, 345.30, "Good"), (355.92, 356.34, "morning,"), (356.56, 356.86, "everyone"),
            (357.58, 357.82, "this"), (357.82, 358.00, "is"), (358.00, 358.16, "the"),
            (359.54, 360.26, "review.")))
        # Nothing of it is cut, so its words stay as the model wrote them, which is not
        # always what its timed words add up to.
        self.assertEqual(self.heard(early), [
            {"start": 355.92, "end": 360.26,
             "text": " Good morning, everyone: this is the review."}])
        # Only a first part of a single word is taken for a word that was misplaced. And it
        # is given with the part that follows it, whatever follows that.
        self.assertEqual(self.heard(Piece(1.0, 30.0, " Well then. So it is. Yes.", timed(
            (1.0, 1.5, "Well"), (9.0, 9.4, "then."), (9.6, 9.9, "So"), (20.0, 20.2, "it"),
            (20.2, 20.4, "is."), (29.5, 30.0, "Yes.")))), [
            {"start": 9.0, "end": 9.9, "text": " Well then. So"},
            {"start": 20.0, "end": 20.4, "text": " it is."},
            {"start": 29.5, "end": 30.0, "text": " Yes."}])
        self.assertEqual(self.heard(Piece(1.0, 9.4, " Well now then.", timed(
            (1.0, 1.5, "Well"), (1.5, 1.9, "now"), (9.0, 9.4, "then.")))), [
            {"start": 1.0, "end": 1.9, "text": " Well now"},
            {"start": 9.0, "end": 9.4, "text": " then."}])

    def test_a_pause_shorter_than_the_silence_that_is_taken_out_cuts_nothing(self):
        pause = Piece(1.0, 5.0, " Yes. No.", timed((1.0, 1.5, "Yes."), (3.49, 5.0, "No.")))
        self.assertEqual(self.heard(pause), [{"start": 1.0, "end": 5.0, "text": " Yes. No."}])
        longer = Piece(1.0, 5.0, " Yes. No. So.", timed(
            (1.0, 1.5, "Yes."), (1.5, 2.0, "No."), (4.0, 5.0, "So.")))
        self.assertEqual(self.heard(longer), [{"start": 1.0, "end": 2.0, "text": " Yes. No."},
                                              {"start": 4.0, "end": 5.0, "text": " So."}])

    def test_the_model_is_given_the_samples_of_the_file_and_not_the_file(self):
        """Given a file, the package decodes it with a decoder of its own, which is one more
        package that has to fit. JobOS wrote the file and knows its form, so it hands over
        what the file holds: each sample as a number from -1 to 1, in 32-bit floats."""
        far = sound_file(self.work / "far.wav", [0, 16384, -32768, 32767])
        engines.FasterWhisper({}).transcribe(far)
        [samples] = self.heard_by_the_model()
        self.assertIsInstance(samples, Samples)
        self.assertEqual(samples.kind, "float32")
        self.assertEqual(samples.values, [0.0, 0.5, -1.0, 32767 / 32768])

    def test_a_file_of_another_form_is_given_as_a_file(self):
        """The samples of a file with two channels, with 8 bits or at another rate are not
        what the model takes: such a file is left to the package's decoder, as is a file
        that is no WAV file at all."""
        others = [sound_file(self.work / "two.wav", [1, 2, 3, 4], channels=2),
                  sound_file(self.work / "narrow.wav", [1, 2], width=1),
                  sound_file(self.work / "slow.wav", [1, 2], rate=8000),
                  self.work / "other.wav", self.work / "empty.wav"]
        others[3].write_bytes(b"this is no sound at all, whatever its name says")
        others[4].write_bytes(b"")
        engine = engines.FasterWhisper({})
        for path in others:
            engine.transcribe(path)
        self.assertEqual(self.heard_by_the_model(), [str(path) for path in others])

    def test_the_engine_reads_at_the_rate_the_sound_is_written_at(self):
        self.assertEqual(engines.RATE, transcribe.RATE)

    def test_the_package_is_imported_by_nothing_but_a_transcript_being_made(self):
        """JobOS has to start, list meetings and say what is missing without the package,
        and where the package is installed it must not be loaded by any of that."""
        code = ("import sys\n"
                "import jobos.cli, jobos.server.run, jobos.server.transcribe\n"
                "from jobos.server import engines\n"
                "engines.choose({})\n"
                "engines.FasterWhisper({}).missing()\n"
                "print('faster_whisper' in sys.modules)\n")
        done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True,
                              text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "False"), done.stderr)


# An engine that is used turns the reports of its libraries off in the environment.
@mock.patch.dict(os.environ)
class Command(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.program = self.tmp / "recognizer.py"
        self.program.write_text(RECOGNIZER, encoding="utf-8")
        self.engine = engines.Command({"command": [sys.executable, str(self.program), "-x"]})

    def mode(self, word):
        (self.tmp / "mode").write_text(word, encoding="utf-8")

    def test_the_program_gets_the_file_and_the_language_and_prints_the_pieces(self):
        self.assertIsNone(self.engine.missing())
        heard = self.engine.transcribe(self.tmp / "far.wav", "en", ["Acme"])
        self.assertEqual(heard, [{"start": 0.5, "end": 2.0, "text": " Good morning."},
                                 {"start": 3.0, "end": 4.25, "text": "Shall we start?"}])
        called = json.loads((self.tmp / "called.json").read_text())
        self.assertEqual(called, ["-x", str(self.tmp / "far.wav"), "en"])
        # Without a language the program still gets two arguments, the second one empty.
        self.engine.transcribe(self.tmp / "far.wav")
        called = json.loads((self.tmp / "called.json").read_text())
        self.assertEqual(called, ["-x", str(self.tmp / "far.wav"), ""])

    def test_a_program_that_fails_is_said_with_its_last_word(self):
        self.mode("fails")
        with self.assertRaises(engines.EngineError) as caught:
            self.engine.transcribe(self.tmp / "far.wav")
        self.assertIn("ended with status 3: the model is not there", str(caught.exception))
        self.mode("silent")
        with self.assertRaises(engines.EngineError) as caught:
            self.engine.transcribe(self.tmp / "far.wav")
        self.assertIn("ended with status 4: it said nothing", str(caught.exception))

    def test_a_program_that_prints_something_else_is_refused(self):
        for mode, said in (("words", "did not print JSON"), ("shape", "`start`, `end`")):
            self.mode(mode)
            with self.assertRaises(engines.EngineError) as caught:
                self.engine.transcribe(self.tmp / "far.wav")
            self.assertIn(said, str(caught.exception))
            self.assertIn(sys.executable, str(caught.exception))

    def test_a_program_that_cannot_be_started_is_said(self):
        engine = engines.Command({"command": [str(self.tmp / "no-such-program")]})
        self.assertIn("was not found", engine.missing())
        with self.assertRaises(engines.EngineError) as caught:
            engine.transcribe(self.tmp / "far.wav")
        self.assertIn("could not be started", str(caught.exception))

    def started(self, engine, find, *more):
        """Ask the engine what it is missing and for what it hears in a file, with `find`
        in the place of `programs.find` and nothing started. Returns what it is missing,
        and the commands that would have been started."""
        started = []

        def start(command):
            started.append(command)
            return subprocess.CompletedProcess(command, 0, "[]", "")

        with mock.patch.object(programs, "find", find), \
                mock.patch.object(engines, "run", start):
            missing = engine.missing()
            self.assertEqual(engine.transcribe(self.tmp / "far.wav", *more), [])
        return missing, started

    def test_the_program_is_found_as_jobos_finds_programs_and_started_by_that_path(self):
        """As on Windows right after winget has installed the recognizer: the `PATH` of
        the terminal that the server was started in does not lead to it, and it is found
        among the links of winget."""
        link = str(self.tmp / "Links" / "stand-in-recognizer.exe")
        engine = engines.Command({"command": ["stand-in-recognizer", "-x"]})
        missing, started = self.started(
            engine, lambda name, platform=None: link if name == "stand-in-recognizer" else None,
            "en")
        self.assertIsNone(missing)
        self.assertEqual(started, [[link, "-x", str(self.tmp / "far.wav"), "en"]])

    def test_a_program_that_is_not_found_that_way_is_missing_and_started_by_its_name(self):
        """The `PATH` alone does not decide: the Python that runs this is on it."""
        engine = engines.Command({"command": [sys.executable, "-x"]})
        missing, started = self.started(engine, lambda name, platform=None: None)
        self.assertEqual(missing, f"The recognizer {sys.executable}, which the setting "
                                  "`transcribe.command` names, was not found.")
        # The start is then left to say what is wrong with the program.
        self.assertEqual(started, [[sys.executable, "-x", str(self.tmp / "far.wav"), ""]])


class Packaging(unittest.TestCase):
    def test_the_recognizer_is_an_optional_group_and_no_dependency(self):
        project = tomllib.loads((Path(__file__).parent.parent / "pyproject.toml")
                                .read_text(encoding="utf-8"))["project"]
        self.assertEqual(project["dependencies"], ["tzdata"])
        self.assertEqual(project["optional-dependencies"], {"transcribe": ["faster-whisper"]})


class Pieces(unittest.TestCase):
    def test_what_an_engine_heard_is_a_list_of_pieces_with_seconds(self):
        self.assertEqual(engines.pieces([{"start": 1, "end": 2.5, "text": "Yes.", "x": 1}],
                                        "It"), [{"start": 1.0, "end": 2.5, "text": "Yes."}])
        self.assertEqual(engines.pieces([], "It"), [])
        self.assertEqual(engines.pieces([{"start": 2, "end": 2, "text": ""}], "It"),
                         [{"start": 2.0, "end": 2.0, "text": ""}])
        for wrong in ({"start": 0, "end": 1, "text": "x"}, "text", None, [["x"]], [None],
                      [{"start": 0, "end": 1}], [{"start": "soon", "end": 1, "text": "x"}],
                      [{"start": 0, "end": 1, "text": 5}], [{"start": 2, "end": 1, "text": "x"}],
                      [{"start": -1, "end": 1, "text": "x"}],
                      # Numbers, not words for them and not what stands in for a number.
                      [{"start": 0, "end": "2.5", "text": "x"}],
                      [{"start": False, "end": True, "text": "x"}],
                      [{"start": 0, "end": float("inf"), "text": "x"}],
                      [{"start": float("nan"), "end": 1, "text": "x"}]):
            with self.assertRaises(engines.EngineError, msg=wrong) as caught:
                engines.pieces(wrong, "The stand-in")
            self.assertTrue(str(caught.exception).startswith("The stand-in did not give"))


class Children(unittest.TestCase):
    def test_a_program_that_is_waited_for_can_be_ended_from_elsewhere(self):
        done = []
        thread = threading.Thread(target=lambda: done.append(engines.run(
            [sys.executable, "-c", "import time; print('up', flush=True); time.sleep(600)"])))
        thread.start()
        deadline = time.monotonic() + 20
        while not engines._children and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(len(engines._children), 1)
        # Whatever this test finds, the program does not outlive it.
        self.addCleanup(lambda children=list(engines._children): [
            child.kill() for child in children if child.poll() is None])
        engines.stop_children()
        thread.join(20)
        self.assertFalse(thread.is_alive())
        self.assertNotEqual(done[0].returncode, 0)
        self.assertEqual(engines._children, set())

    def test_a_program_that_ends_gives_what_it_printed(self):
        done = engines.run([sys.executable, "-c",
                            "import sys; print('out'); print('err', file=sys.stderr)"])
        self.assertEqual((done.returncode, done.stdout.strip(), done.stderr.strip()),
                         (0, "out", "err"))
        engines.stop_children()      # nothing runs: nothing happens
        with self.assertRaises(FileNotFoundError):
            engines.run(["no-such-program-of-jobos"])


if __name__ == "__main__":
    unittest.main()
