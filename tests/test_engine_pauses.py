"""What the built-in recognizer is given to hear of a sound in which somebody pauses, and where in
the sound it puts the words that it heard. A stand-in takes the package's place: its voice detection
finds the stretches of speech that a test names, and its model hears the pieces that it names."""

import itertools
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import engines
from tests.test_server_engines import Piece, sound_file, stand_in_numpy, stand_in_package, timed

RATE = engines.RATE


def package(calls, hears, speech):
    """The stand-in for `faster_whisper` with its voice detection, which finds the stretches of
    `speech`, in seconds. Each stretch has the 0.4 seconds of sound at both its ends already, as the
    package gives it."""
    def get_speech_timestamps(samples, options):
        calls.append(("speech", len(samples), options))
        calls.append(("reports", os.environ.get("ORT_DISABLE_TELEMETRY"), None))
        return [{"start": round(start * RATE), "end": round(end * RATE)} for start, end in speech]

    detection = types.ModuleType("faster_whisper.vad")
    detection.VadOptions = lambda **options: options
    detection.get_speech_timestamps = get_speech_timestamps
    return {"faster_whisper": stand_in_package(calls, hears), "faster_whisper.vad": detection}


class Pauses(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)
        self.calls, self.hears, self.speech = [], [], []
        modules = mock.patch.dict(sys.modules, {**package(self.calls, self.hears, self.speech),
                                                "numpy": stand_in_numpy()})
        modules.start()
        self.addCleanup(modules.stop)
        self.engine = engines.FasterWhisper({})

    def of(self, name):
        return [(args, options) for named, args, options in self.calls if named == name]

    def said(self, *pieces):
        """What the engine gives when the model hears these pieces."""
        self.hears[:] = pieces
        return self.engine.transcribe(sound_file(self.work / "far.wav", [1]))

    def test_a_long_silence_is_heard_as_a_short_one(self):
        """Each second of the sound holds its own number, so what the model was given says from
        where it was taken. It hears 0.6 seconds of nothing between two stretches. With the 0.4
        that are left at both ends of a stretch that makes `PAUSE`."""
        self.speech[:] = [(1, 3), (9, 10), (13, 16)]
        path = sound_file(self.work / "far.wav",
                          [second for second in range(20) for _ in range(RATE)])
        self.engine.transcribe(path, "en", ["Acme"])
        self.assertEqual(self.of("speech"), [
            (20 * RATE, {"min_silence_duration_ms": 2000, "speech_pad_ms": 400})])
        [((heard,), options)] = self.of("transcribe")
        self.assertEqual(
            [(round(32768 * number), len([*same]) / RATE)
             for number, same in itertools.groupby(heard.values)],
            [(1, 1), (2, 1), (0, 0.6), (9, 1), (0, 0.6), (13, 1), (14, 1), (15, 1)])
        self.assertEqual(heard.kind, "float32")
        # The package is not asked to take anything out of it.
        self.assertEqual(options, {"language": "en", "initial_prompt": "Acme",
                                   "word_timestamps": True})
        self.assertEqual((engines.QUIET, engines.PAUSE), (2.0, 1.4))

    def test_a_sound_without_speech_is_given_to_the_model_as_nothing(self):
        """It still is given to the model: `jobos words` proves by a second of silence that the
        recognizer works."""
        self.engine.transcribe(sound_file(self.work / "far.wav", [0] * RATE))
        [((heard,), _)] = self.of("transcribe")
        self.assertEqual(heard.values, [])

    def test_the_library_that_finds_the_voices_is_told_first_not_to_report(self):
        """It looks for the variable when it is loaded, which is when the voice detection runs."""
        with mock.patch.dict(os.environ):
            os.environ.pop("ORT_DISABLE_TELEMETRY", None)
            self.engine.transcribe(sound_file(self.work / "far.wav", [1]))
        self.assertEqual(self.of("reports"), [("1", None)])

    def test_the_words_are_put_back_to_where_they_were_said(self):
        self.speech[:] = [(1, 3), (9, 10), (13, 16)]
        # To the model the stretches begin at 0, at 2.6 and at 4.2 seconds.
        self.assertEqual(self.said(
            Piece(0.4, 1.5, " Closing at six.", timed(
                (0.4, 0.8, "Closing"), (0.8, 1.0, "at"), (1.0, 1.5, "six."))),
            Piece(3.0, 3.4, " Eight.", timed((3.0, 3.4, "Eight."))),
            Piece(4.6, 6.55, " Yes, today.", timed((4.6, 4.9, "Yes,"), (6.05, 6.55, "today.")))), [
                {"start": 1.4, "end": 2.5, "text": " Closing at six."},
                {"start": 9.4, "end": 9.8, "text": " Eight."},
                {"start": 13.4, "end": 15.35, "text": " Yes, today."}])

    def test_a_piece_is_cut_at_every_pause_that_it_runs_across(self):
        self.speech[:] = [(1, 3), (9, 10), (13, 16)]
        self.assertEqual(self.said(Piece(0.4, 4.9, " Closing at six, eight, yes", timed(
            (0.4, 0.8, "Closing"), (0.8, 1.0, "at"), (1.0, 1.5, "six,"), (3.0, 3.4, "eight,"),
            (4.6, 4.9, "yes")))), [
                {"start": 1.4, "end": 2.5, "text": " Closing at six,"},
                {"start": 9.4, "end": 9.8, "text": " eight,"},
                {"start": 13.4, "end": 13.7, "text": " yes"}])

    def test_it_is_cut_there_also_where_the_words_lie_closer_together_than_the_pause(self):
        """The silence between these two is as short as one that parts them, and the model lets the
        one word end late and the other begin early. They lie 1.3 seconds apart."""
        self.speech[:] = [(1, 3), (4.2, 6)]
        self.assertEqual(self.said(Piece(0.4, 3.4, " at six, eight", timed(
            (0.4, 0.8, "at"), (0.8, 1.95, "six,"), (2.65, 3.4, "eight")))), [
                {"start": 1.4, "end": 2.95, "text": " at six,"},
                {"start": 4.25, "end": 5.0, "text": " eight"}])

    def test_a_word_that_was_timed_across_the_pause_was_said_behind_it(self):
        """The model has no word for a silence. Where it writes on in one sentence, the word behind
        the silence is timed as if it had begun where the one before it ended. It is in the
        next turn, from where the speech begins again."""
        self.speech[:] = [(1, 3), (13, 16)]
        self.assertEqual(self.said(Piece(0.4, 3.6, " There, we can", timed(
            (0.4, 1.5, "There,"), (1.5, 3.1, "we"), (3.1, 3.6, "can")))), [
                {"start": 1.4, "end": 2.5, "text": " There,"},
                {"start": 13.0, "end": 14.0, "text": " we can"}])

    def test_a_word_belongs_to_the_last_stretch_that_had_begun_when_it_ended(self):
        """The voice detection hears the beginning of a word a little late, so a short one can be
        over before it: that lies in the 0.4 seconds that a stretch has in front. A word before a
        pause can run out into it, and does not reach that far."""
        self.speech[:] = [(1, 3), (13, 16)]
        for start, end, first, last in ((1.5, 2.6, 2.5, 3.0), (1.5, 2.65, 13.0, 13.05),
                                        (0.0, 0.0, 1.0, 1.0)):
            with self.subTest(end=end):
                self.assertEqual(self.said(Piece(start, end, " I", timed((start, end, "I")))),
                                 [{"start": first, "end": last, "text": " I"}])

    def test_a_first_word_that_ends_behind_the_last_voice_goes_with_the_one_behind_it(self):
        """Where the first two words of a piece have a pause in front, the package gives each a part
        of it. The first one then ends where nobody speaks. To the model the first stretch has its
        last voice at 1.6 seconds here and its last sound at 2.0, and the second begins at 2.6."""
        self.speech[:] = [(1, 3), (13, 16)]
        for ends in (1.65, 2.3):
            with self.subTest(ends=ends):
                self.assertEqual(self.said(Piece(1.2, 3.6, " Of course it", timed(
                    (1.2, ends, "Of"), (ends, 3.1, "course"), (3.1, 3.6, "it")))),
                    [{"start": 13.0, "end": 14.0, "text": " Of course it"}])
        # A word that nothing follows in its piece ran out into the silence, and so did one that
        # is not the first. One that ends with the last voice does not end behind it.
        self.assertEqual(self.said(Piece(1.4, 2.5, " Yes.", timed((1.4, 2.5, "Yes.")))),
                         [{"start": 2.4, "end": 3.0, "text": " Yes."}])
        self.assertEqual(self.said(Piece(1.0, 3.6, " Oh, yes, it", timed(
            (1.0, 1.4, "Oh,"), (1.4, 2.5, "yes,"), (3.0, 3.6, "it")))), [
                {"start": 2.0, "end": 3.0, "text": " Oh, yes,"},
                {"start": 13.4, "end": 14.0, "text": " it"}])
        self.assertEqual(self.said(Piece(1.2, 3.6, " Yes, it", timed(
            (1.2, 1.6, "Yes,"), (3.0, 3.6, "it")))), [
                {"start": 2.2, "end": 2.6, "text": " Yes,"},
                {"start": 13.4, "end": 14.0, "text": " it"}])

    def test_the_last_word_of_a_turn_stays_there_when_the_next_piece_begins_with_it(self):
        """The model hears thirty seconds at a time, and the last word of a turn can be the first
        one of the next thirty."""
        self.speech[:] = [(1, 3), (13, 16)]
        self.assertEqual(self.said(
            Piece(0.4, 1.2, " It is picked up", timed(
                (0.4, 0.6, "It"), (0.6, 0.8, "is"), (0.8, 1.0, "picked"), (1.0, 1.2, "up"))),
            Piece(1.2, 3.6, " there. We can", timed(
                (1.2, 1.5, "there."), (3.0, 3.2, "We"), (3.2, 3.6, "can")))), [
                    {"start": 1.4, "end": 2.2, "text": " It is picked up"},
                    {"start": 2.2, "end": 2.5, "text": " there."},
                    {"start": 13.4, "end": 14.0, "text": " We can"}])

    def test_what_the_model_writes_over_the_rest_behind_the_last_word_is_nothing(self):
        """The package can give the model what is left behind the last sentence in a window of its
        own: the end of the last word and a breath. The model takes that for silence, can write
        "Thank you" over it, and finds the first word of that next to impossible itself. Where the
        end of a recording cuts a sentence, its last words can be in such a window as well. The
        sound that the model hears here is 4.4 seconds long."""
        self.speech[:] = [(1, 3), (13, 14.8)]
        for start, silent, likely, kept in (
                (3.5, 0.7, 0.05, False), (3.41, 0.61, 0.09, False), (3.39, 0.97, 0.01, True),
                (3.5, 0.6, 0.01, True), (4.0, 0.97, 0.1, True)):
            with self.subTest(start=start, silent=silent, likely=likely):
                first, second = timed((start, start, "Thank"), (start, start + 0.1, "you."))
                first.probability, second.probability = likely, 1.0 - likely
                rest = Piece(start, start + 0.1, " Thank you.", [first, second])
                rest.no_speech_prob = silent
                said = Piece(3.0, 3.5, " Goodbye.", timed((3.0, 3.5, "Goodbye.")))
                self.assertEqual([one["text"] for one in self.said(said, rest)],
                                 [" Goodbye."] + [" Thank you."] * kept)

    def test_in_a_call_that_goes_on_nobody_knows_how_likely_the_last_words_are(self):
        """The recognizer is asked for no times of words there, and gives no probabilities. So
        nothing is dropped."""
        self.speech[:] = [(1, 3), (13, 14.8)]
        self.hears[:] = [Piece(3.0, 3.5, " Goodbye."), Piece(3.5, 3.6, " Thank you.")]
        self.hears[1].no_speech_prob = 0.97
        self.assertEqual(self.engine.brief(bytes(2 * 12 * RATE)), "Goodbye. Thank you.")

    def test_a_piece_without_the_times_of_its_words_is_put_back_by_its_own(self):
        self.speech[:] = [(1, 3), (13, 16)]
        self.assertEqual(self.said(Piece(0.4, 1.5, " Six.", []), Piece(3.0, 3.4, " Eight.")), [
            {"start": 1.4, "end": 2.5, "text": " Six."},
            {"start": 13.4, "end": 13.8, "text": " Eight."}])

    def test_a_long_piece_of_a_call_that_goes_on_is_heard_with_the_same_pauses(self):
        self.speech[:] = [(1, 3), (9, 10)]
        self.hears[:] = [Piece(0.4, 1.5, " Closing at six."), Piece(3.0, 3.4, " Eight. ")]
        self.assertEqual(self.engine.brief(bytes(2 * 12 * RATE), "en", ["Acme"]),
                         "Closing at six. Eight.")
        [((heard,), options)] = self.of("transcribe")
        self.assertEqual(len(heard), 3.6 * RATE)
        self.assertEqual(options, {"language": "en", "initial_prompt": "Acme"})

    def test_a_file_that_the_package_decodes_is_left_to_it_whole(self):
        """Its samples are not here, so nobody can look for the voices in it but the package."""
        slow = sound_file(self.work / "slow.wav", [1, 2], rate=8000)
        self.engine.transcribe(slow)
        [((heard,), options)] = self.of("transcribe")
        self.assertEqual((heard, options["vad_filter"]), (str(slow), True))
        self.assertEqual(self.of("speech"), [])

    def test_a_package_without_these_parts_takes_the_silences_out_itself(self):
        """They are none that the package promises to keep. It moves the times back itself then."""
        def without_options():
            del sys.modules["faster_whisper.vad"].VadOptions

        def with_others():
            sys.modules["faster_whisper.vad"].VadOptions = lambda silence: silence

        def of_another_form():
            def finds(samples, options):
                return options.min_silence
            sys.modules["faster_whisper.vad"].VadOptions = lambda **options: options
            sys.modules["faster_whisper.vad"].get_speech_timestamps = finds

        def without_the_module():
            sys.modules["faster_whisper.vad"] = None

        for change in (with_others, of_another_form, without_options, without_the_module):
            with self.subTest(change=change.__name__):
                change()
                self.assertEqual(self.said(Piece(1.4, 9.8, " At six. Eight.", timed(
                    (1.4, 1.9, "At"), (1.9, 2.5, "six."), (9.4, 9.8, "Eight.")))), [
                        {"start": 1.4, "end": 2.5, "text": " At six."},
                        {"start": 9.4, "end": 9.8, "text": " Eight."}])
                [((heard,), options)] = self.of("transcribe")
                self.assertEqual(len(heard), 1)
                self.assertEqual(options, {
                    "language": None, "initial_prompt": None, "word_timestamps": True,
                    "vad_filter": True, "vad_parameters": {"min_silence_duration_ms": 2000}})
                self.calls.clear()


if __name__ == "__main__":
    unittest.main()
