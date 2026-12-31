"""How the built-in recognizer hears a few seconds of a call that goes on
(`engines.FasterWhisper.brief`): in a window of ten seconds where the package lets it, and as it
hears a recording where the package does not. A stand-in takes the package's place."""

import sys
import types
import unittest
from unittest import mock

from jobos.server import engines
from tests.test_server_engines import Piece, stand_in_numpy

SECOND = 2 * engines.RATE
"""The bytes of a second of sound."""


class Features:
    """What the stand-in's `feature_extractor` makes of samples, as far as it is cut."""

    def __init__(self, frames):
        self.frames = frames

    def __getitem__(self, place):
        every, first = place
        if every != slice(None) or first.start is not None:
            raise AssertionError(f"the features are cut at {place}")
        return Features(min(self.frames, first.stop))


class Heard(types.SimpleNamespace):
    """One answer of the model's `generate`."""


def package(calls, says=" Shall we start?", tongues=(("<|en|>", 0.9), ("<|de|>", 0.1)),
            silence=0.0, score=-0.2, many_tongues=True):
    """A module that takes the place of `faster_whisper`, with the parts that `brief` uses. What it
    is asked stands in `calls`."""
    class Model:
        is_multilingual = many_tongues

        def detect_language(self, heard):
            calls.append(("detect", heard))
            return [list(next(tongues) if hasattr(tongues, "__next__") else tongues)]

        def generate(self, heard, prompts, **options):
            calls.append(("generate", heard, prompts, options))
            return [Heard(sequences_ids=[says.split()], scores=[score], no_speech_prob=silence)]

    class WhisperModel:
        def __init__(self, *args, **kwargs):
            calls.append(("model", args, kwargs))
            self.model, self.hf_tokenizer = Model(), "the tokens of the model"

        def feature_extractor(self, samples):
            calls.append(("features", len(samples.values)))
            return Features(len(samples.values) // 160 + 1)

        def encode(self, features):
            calls.append(("encode", features.frames))
            return "encoded"

        def get_prompt(self, tokenizer, before, without_timestamps):
            return [*before, "start", tokenizer.language, without_timestamps]

        def transcribe(self, samples, **options):
            calls.append(("transcribe", len(samples.values), options))
            return iter([Piece(0, 1, " Good"), Piece(1, 2, " morning.")]), None

    class Tokenizer:
        def __init__(self, tokenizer, multilingual, task, language):
            if tokenizer != "the tokens of the model" or task != "transcribe":
                raise AssertionError(f"a tokenizer of {tokenizer} for {task}")
            self.language = language if multilingual else None

        def encode(self, text):
            return [f"before:{text}"]

        def decode(self, ids):
            return " " + " ".join(ids)

    whole, tokens = types.ModuleType("faster_whisper"), types.ModuleType("faster_whisper.tokenizer")
    whole.WhisperModel, whole.tokenizer, tokens.Tokenizer = WhisperModel, tokens, Tokenizer
    return {"faster_whisper": whole, "faster_whisper.tokenizer": tokens}


class Brief(unittest.TestCase):
    def setUp(self):
        self.calls = []

    def engine(self, **how):
        modules = mock.patch.dict(sys.modules, {**package(self.calls, **how),
                                                "numpy": stand_in_numpy()})
        modules.start()
        self.addCleanup(modules.stop)
        return engines.FasterWhisper({"model": "base"})

    def of(self, name):
        return [call for call in self.calls if call[0] == name]

    def test_a_few_seconds_are_heard_in_a_window_of_ten(self):
        """The rest of the window is silence. The model may write nothing three words long twice,
        and no more than a person says in that time: in a short window it can go on for ever."""
        said = self.engine().brief(b"\1\0" * engines.RATE * 4, "en", ["Maria", "Globex"])
        self.assertEqual(said, "Shall we start?")
        self.assertEqual(self.of("features"), [("features", 10 * engines.RATE)])
        self.assertEqual(self.of("encode"), [("encode", 1000)])
        [(_, heard, prompts, options)] = self.of("generate")
        self.assertEqual((heard, prompts), ("encoded", [["before: Maria, Globex", "start", "en",
                                                         True]]))
        self.assertEqual(options, {"beam_size": 1, "no_repeat_ngram_size": 3, "max_length": 36,
                                   "return_scores": True, "return_no_speech_prob": True})
        self.assertEqual(self.of("transcribe"), [])

    def test_the_model_is_loaded_once(self):
        engine = self.engine()
        engine.brief(bytes(SECOND), "en")
        engine.brief(bytes(SECOND), "en")
        self.assertEqual(len(self.of("model")), 1)
        self.assertEqual(self.of("generate")[0][2], [["start", "en", True]])

    def test_without_a_language_the_one_counts_that_the_call_had_so_far(self):
        """A word or two can sound like another language. So what each piece sounds like is added
        up, and one that differs does not change the language of the call."""
        heard = iter([(("<|de|>", 0.9), ("<|en|>", 0.1)), (("<|en|>", 0.6), ("<|de|>", 0.4)),
                      (("<|en|>", 0.95), ("<|de|>", 0.05))])
        engine = self.engine(tongues=heard)
        for _ in range(3):
            engine.brief(bytes(SECOND))
        self.assertEqual([call[2][0][1] for call in self.of("generate")], ["de", "de", "en"])

    def test_a_model_of_one_language_is_asked_for_none(self):
        self.engine(many_tongues=False).brief(bytes(SECOND))
        self.assertEqual(self.of("detect"), [])

    def test_what_the_model_takes_for_no_speech_is_nothing(self):
        """Both have to say so, as the package has it for a recording. Of noise the model can be
        sure that somebody speaks, and is not sure of a single word then."""
        for silence, score, said in ((0.9, -1.2, ""), (0.9, -0.3, "Shall we start?"),
                                     (0.2, -1.2, "Shall we start?"), (0.2, -1.9, "")):
            with self.subTest(silence=silence, score=score):
                self.assertEqual(self.engine(silence=silence, score=score)
                                 .brief(bytes(SECOND), "en"), said)

    def test_what_is_longer_is_heard_as_a_recording_is(self):
        said = self.engine().brief(bytes(int(9.6 * SECOND)), None, ["Maria"])
        self.assertEqual(said, "Good morning.")
        [(_, samples, options)] = self.of("transcribe")
        self.assertEqual(samples, 9.6 * engines.RATE)
        self.assertEqual((options["language"], options["vad_filter"], options["initial_prompt"]),
                         (None, True, "Maria"))
        self.assertEqual(self.of("generate"), [])

    def test_a_package_without_these_parts_hears_it_as_a_recording(self):
        """They are none that the package promises to keep. It is tried once and not each time."""
        engine = self.engine()
        del sys.modules["faster_whisper"].WhisperModel.get_prompt
        self.assertEqual(engine.brief(bytes(SECOND), "en"), "Good morning.")
        self.assertEqual(engine.brief(bytes(SECOND), "en"), "Good morning.")
        self.assertEqual(len(self.of("encode")), 1)

    def test_the_engine_reads_samples_as_a_recording_is_written(self):
        """Low byte first, 16 bits, and the last one is dropped where half of it is missing."""
        engine = self.engine()
        engine.brief(bytes(int(9.6 * SECOND) + 1), "en")
        self.assertEqual(self.of("transcribe")[0][1], 9.6 * engines.RATE)


if __name__ == "__main__":
    unittest.main()
