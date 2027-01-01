"""A sentence that the end of a window cut and the built-in recognizer's model lost is heard again.

A stand-in takes the package's place. Its voice detection finds what a test names, the stretches of
speech and the voices in them, and its model hears one list of pieces after the other."""

import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import engines
from tests.test_server_engines import sound_file, stand_in_numpy

RATE = engines.RATE


def piece(*words, window=0.0, score=-0.2, silent=0.1, packs=1.5):
    """A piece as the package gives it, of words with their two times. The model heard it in the
    window that begins at `window`. Of that window are the other numbers: the score of its words,
    how likely the model takes the sound for silence, and how well the text packs."""
    said = [types.SimpleNamespace(start=start, end=end, word=" " + word, probability=0.9)
            for start, end, word in words]
    return types.SimpleNamespace(
        start=said[0].start, end=said[-1].end, text="".join(word.word for word in said), words=said,
        seek=round(100 * window), avg_logprob=score, no_speech_prob=silent,
        compression_ratio=packs)


def evenly(start, end, text, **how):
    """A piece whose words take the time from `start` to `end`, each as much of it."""
    words = text.split()
    each = (end - start) / len(words)
    return piece(*((start + at * each, start + (at + 1) * each, word)
                   for at, word in enumerate(words)), **how)


QUESTION, LATER = "When does the printer need the file?", "Last year we had three thousand of them."
SAID = "I will send it on Thursday."

WHOLE = "I will send it on Thursday, so that we have one day more."

ASKED = evenly(21, 24, QUESTION)
MORE = evenly(29.7, 31.4, "So that we have one day more.", window=29.6)
LAST = evenly(33, 40, LATER, window=29.6)
FOLLOWS = evenly(9, 16, LATER)
"""`LAST` where the model hears the sound from the end of `ASKED` on."""


def twice(*pieces, follows=FOLLOWS, earlier=5):
    """What the model writes of a place that it hears twice, where both times it is the same: these
    pieces and what follows. The second time the sound begins so many seconds `earlier`."""
    first = [*pieces, *([follows] if follows else [])]
    return [first, [types.SimpleNamespace(**{**vars(one), "words": [
        types.SimpleNamespace(start=word.start + earlier, end=word.end + earlier, word=word.word)
        for word in one.words]}) for one in first]]


class Missed(unittest.TestCase):
    """The speech of the sound goes from its tenth second to its eightieth, unless a test says
    otherwise, so what the model hears begins at the tenth. Somebody asks until the twenty-fourth
    second of that, and what the other one answers goes on over the thirtieth."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        # Each second of the sound holds its own number.
        self.sound = sound_file(Path(directory.name) / "far.wav",
                                [second for second in range(100) for _ in range(RATE)])
        self.speech, self.voices, self.hears = [(10, 80)], [(31, 34), (34.6, 41.4), (43, 50)], []
        self.looked, self.calls, self.given = [], [], 0
        detection = types.ModuleType("faster_whisper.vad")
        detection.VadOptions = lambda **options: options
        detection.get_speech_timestamps = self.detected
        package = types.ModuleType("faster_whisper")
        package.WhisperModel = lambda *_, **__: types.SimpleNamespace(transcribe=self.heard)
        modules = mock.patch.dict(sys.modules, {
            "faster_whisper": package, "faster_whisper.vad": detection, "numpy": stand_in_numpy()})
        modules.start()
        self.addCleanup(modules.stop)
        # The engine turns the reports of its libraries off in the environment.
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        self.engine = engines.FasterWhisper({})
        # An error where a place is heard again is caught, and the words stay right. So the log has
        # to say nothing, unless a test waits for it.
        self.enterContext(self.assertNoLogs("jobos.server.engines", "WARNING"))

    def detected(self, samples, options):
        self.looked.append((len(samples) / RATE, options))
        found = self.speech if options["min_silence_duration_ms"] == 2000 else self.voices
        if isinstance(found, Exception):
            raise found
        return [{"start": round(start * RATE), "end": round(end * RATE)} for start, end in found]

    def heard(self, samples, **options):
        """What the model writes of these samples: the next list of `hears`, piece by piece."""
        self.calls.append(
            (round(32768 * samples.values[0]), round(len(samples) / RATE, 3), options))
        pieces = self.hears.pop(0) if self.hears else []

        def one_by_one():
            for one in pieces:
                self.given += 1
                if isinstance(one, Exception):
                    raise one
                yield one
        return one_by_one(), types.SimpleNamespace(language="de")

    def said(self, *hears, words=None):
        """What the engine gives where the model hears these lists: when each piece begins and ends
        in the sound, and its text."""
        self.calls.clear()
        self.looked.clear()
        self.hears[:], self.given = hears, 0
        found = self.engine.transcribe(self.sound, None, words)
        return [(round(one["start"], 3), round(one["end"], 3), one["text"].strip())
                for one in found]

    def texts(self, *hears):
        return [text for _, _, text in self.said(*hears)]

    def again(self):
        """Of each further hearing the second of the sound in which it began, and its length."""
        return [(first, length) for first, length, _ in self.calls[1:]]

    def test_a_sentence_that_the_end_of_a_window_cut_is_heard_again(self):
        """The model wrote "I" for what it had of it, and the next window began behind that. Heard
        from the last word before on, and from five seconds earlier, the sentence is whole. The
        model is told the names and in which language it heard the first time, and nothing of what
        was said before. What it writes at its surest counts."""
        self.assertEqual(self.said(
            [ASKED, piece((24, 29.6, "I")), MORE, LAST],
            [evenly(0.6, 7.4, WHOLE), FOLLOWS],
            [evenly(2, 5, QUESTION), evenly(5.6, 12.4, WHOLE), evenly(14, 21, LATER)],
            words=["Acme", "Globex"]),
            [(31, 34, QUESTION), (34.6, 41.4, WHOLE), (43, 50, LATER)])
        self.assertEqual(self.calls, [
            (10, 70, {"language": None, "initial_prompt": "Acme, Globex", "word_timestamps": True}),
            *((begin, 30, {"language": "de", "initial_prompt": "Acme, Globex",
                           "word_timestamps": True, "temperature": 0.0}) for begin in (34, 29))])
        self.assertEqual(self.looked, [
            (100, {"min_silence_duration_ms": 2000, "speech_pad_ms": 400}),
            (100, {"min_silence_duration_ms": 200, "speech_pad_ms": 30})])

    # Which places can have lost a sentence

    def test_a_voice_that_a_window_held_whole_is_not_heard_again(self):
        """It is no word then. A window holds a voice whole where the next one begins more than a
        second and a half before its end or behind it, and where the next one begins at the end of
        the last word. The voice here ends 0.325 seconds before the "I" does."""
        self.voices = [(31, 50)]
        for ends, window, again in ((29.6, 29.27, True), (29.6, 27.78, True), (29.6, 27.77, False),
                                    (29.6, 30.77, True), (29.6, 30.78, False),
                                    (25.5, 24.01, True), (25.5, 24, False), (29.6, 0, False)):
            with self.subTest(ends=ends, window=window):
                self.said([ASKED, piece((24, ends, "I")), evenly(33, 40, LATER, window=window)])
                self.assertEqual(self.again(), [(34, 30)] if again else [])
        # With a single window there is nothing to look for.
        self.assertEqual(len(self.looked), 1)

    def test_a_second_of_voice_can_be_a_sentence(self):
        """More than the word needs that closes the place. That is a second for ten letters, more
        for a digit than for a letter, and nothing for what is neither."""
        for word, voices, again in (
                ("dictionary", [(35, 37)], True), ("dictionary", [(35, 36.875)], False),
                ("dictionary", [(30, 35), (36, 37)], True),
                ("dictionary", [(30, 35), (36, 36.875)], False),
                ("dictionary", [(36, 37), (38.5, 45)], True),
                ("dictionary", [(36, 36.875), (38.5, 45)], False),
                ("ab", [(35, 36.625)], True), ("12", [(35, 36.625)], False),
                ("ab?!...", [(35, 36.625)], True)):
            with self.subTest(word=word, voices=voices):
                self.voices = voices
                self.said([ASKED, piece((24, 29.5, word)), LAST])
                self.assertEqual(self.again(), [(34, 30)] if again else [])

    def test_what_is_longer_than_a_window_is_no_sentence(self):
        for start, again in ((1, [(11, 30)]), (0.9, [])):
            with self.subTest(start=start):
                self.voices = [(10, 80)]
                self.said([piece((0, start, "No.")), piece((start, 32, "dictionary"), window=30),
                           LAST])
                self.assertEqual(self.again(), again)

    def test_a_voice_is_looked_for_where_the_model_heard_it(self):
        """Forty seconds lie between the two stretches, and 0.6 in what the model hears. So the
        twenty-fourth second of that is 3.4 seconds into the second stretch."""
        self.speech = [(10, 30), (70, 100)]
        self.voices = [(10.4, 29.6), (70.4, 73.4), (74, 80.8)]
        self.assertEqual(self.said(
            [evenly(0.4, 19.6, QUESTION), evenly(21, 24, "On Friday at noon."),
             piece((24, 29.6, "I")), LAST], *twice(evenly(0.6, 5.5, SAID))), [
                (10.4, 29.6, QUESTION), (70.4, 73.4, "On Friday at noon."), (74, 78.9, SAID),
                (82.4, 89.4, LATER)])
        self.assertEqual(self.again(), [(73, 26.6), (29, 30)])

    def test_each_window_can_lose_one(self):
        self.voices = [(10, 80)]
        between, later = " ".join(["Last year we had three."] * 5), "Until then it stays as it is."
        called = "And somebody has to call the painter."
        self.assertEqual(self.texts(
            [ASKED, piece((24, 29.6, "I")), evenly(33, 54, between, window=29.6),
             piece((54, 59.1, "And"), window=29.6), evenly(60, 66, later, window=59.1)],
            *twice(evenly(0.6, 5.5, SAID), follows=evenly(9, 30, between)),
            *twice(evenly(0.3, 5.1, called), follows=evenly(6, 12, later))),
            [QUESTION, SAID, between, called, later])
        self.assertEqual(self.again(), [(34, 30), (29, 30), (64, 16), (59, 21)])

    def test_a_call_that_goes_on_is_heard_once(self):
        """There the recognizer is asked for no times of words, and the next words are waiting."""
        self.hears[:] = [[types.SimpleNamespace(start=0.4, end=24, text=" Need the file?", seek=0),
                          types.SimpleNamespace(start=33, end=40, text=" Last year.", seek=2960)]]
        self.assertEqual(self.engine.brief(bytes(2 * 50 * RATE)), "Need the file? Last year.")
        self.assertEqual((len(self.calls), len(self.looked)), (1, 1))

    def test_an_error_there_leaves_the_words_that_were_heard_first(self):
        """Be it in the finer look for voices, in a further hearing, or because a release of the
        package gives a piece without what is asked of it. What was found in an earlier place stays.
        The log names the kind of the error alone: its own words can repeat what was said."""
        first = [ASKED, piece((24, 29.6, "I")), LAST]
        before = self.texts(first)
        error = RuntimeError("no room for: I will send it on Thursday")
        lacks = evenly(0.6, 5.5, SAID)
        del lacks.compression_ratio
        between = evenly(33, 54, " ".join(["Last year we had three."] * 5), window=29.6)
        two = [ASKED, piece((24, 29.6, "I")), between, piece((54, 59.1, "And"), window=29.6),
               evenly(60, 66, "Until then it stays as it is.", window=59.1)]
        found = twice(evenly(0.6, 5.5, SAID), follows=evenly(9, 30, between.text))
        for voices, hears, words, kind in (
                (error, [first], before, "RuntimeError"),
                (self.voices, [first, [error]], before, "RuntimeError"),
                (self.voices, [first, twice(evenly(0.6, 5.5, SAID))[0], [error]], before,
                 "RuntimeError"),
                (self.voices, [first, [lacks]], before, "AttributeError"),
                ([(10, 80)], [two, *found, [error]],
                 [QUESTION, SAID, between.text.strip(), "And", "Until then it stays as it is."],
                 "RuntimeError"),
                ([(10, 80)], [two, *found, *twice(
                    evenly(3, 5, "And I will send it"), evenly(0.6, 3, "on Friday."),
                    follows=evenly(6, 12, "Until then it stays as it is."))],
                 [QUESTION, SAID, between.text.strip(), "And", "Until then it stays as it is."],
                 "EngineError")):
            with self.subTest(kind=kind, hears=len(hears)):
                self.voices = voices
                with self.assertLogs("jobos.server.engines", "WARNING") as logged:
                    self.assertEqual(self.texts(*hears), words)
                self.assertEqual([record.getMessage() for record in logged.records], [
                    f"the model could not hear again what it may have left out ({kind}), so its "
                    "words stand as it wrote them first"])

    def test_what_came_out_is_held_against_what_a_transcript_needs(self):
        """A piece that ends before it begins has the server refuse all that the engine heard, and
        the turns of a transcript stand in the order of their beginning. A sentence that comes back
        makes the words more. Where one of these does not hold, the words stay as they were."""
        first = [ASKED, piece((24, 29.6, "I")), LAST]
        before, woven = self.said(first), engines._woven
        whole = evenly(0.6, 5.5, SAID)
        for why, hears, weave in (
                ("the second half stands in front of the first",
                 twice(evenly(3, 5.5, "I will send it"), evenly(0.6, 3, "on Thursday.")), woven),
                ("a piece ends before it begins",
                 twice(evenly(0.6, 5, "I will send it on"), piece((5.2, 5.1, "Thursday."))), woven),
                ("what follows is lost", twice(whole), lambda _, found, then: found)):
            with self.subTest(why), mock.patch.object(engines, "_woven", weave):
                with self.assertLogs("jobos.server.engines", "WARNING") as logged:
                    self.assertEqual(self.said(first, *hears), before)
                self.assertEqual([record.getMessage() for record in logged.records], [
                    "the model could not hear again what it may have left out (EngineError), so "
                    "its words stand as it wrote them first"])
        self.assertIn(SAID, self.texts(first, *twice(whole)))

    # What counts of what the model writes there

    def test_what_the_model_is_unsure_of_is_left_out(self):
        """Or takes for silence, or writes again and again. It is so as well where that is the case
        in one of the two hearings alone, or with what follows."""
        first = [ASKED, piece((24, 29.6, "I")), MORE, LAST]
        before = self.texts(first)
        sure = evenly(0.6, 7.4, WHOLE)
        for how, kept in (({"score": -1.0}, True), ({"score": -1.01}, False),
                          ({"silent": 0.6}, True), ({"silent": 0.61}, False),
                          ({"packs": 2.4}, True), ({"packs": 2.41}, False)):
            unsure, later = evenly(0.6, 7.4, WHOLE, **how), evenly(9, 16, LATER, **how)
            for hears in ([twice(unsure)[0], twice(sure)[1]], [twice(sure)[0], twice(unsure)[1]],
                          twice(sure, follows=later)):
                with self.subTest(**how):
                    self.assertEqual(self.texts(first, *hears),
                                     [QUESTION, WHOLE, LATER] if kept else before)

    def test_a_sentence_that_it_writes_once_is_left_out(self):
        """Over a voice that says no word the model writes one sentence and then another, which can
        begin alike. In three of four words the two have to be the same."""
        first = [ASKED, piece((24, 29.6, "I")), LAST]
        before = self.texts(first)
        eight = "We will send them out tomorrow or Friday."
        for one, other, kept in (
                (eight, eight, True), (eight, eight.upper(), True),
                (eight, "We will send them out today or Friday.", True),
                (eight, "We will send them off today or Friday.", True),
                (eight, "We will send those off today or Friday.", False),
                ("We will send those off today or Friday.", eight, False),
                (eight, "We will send them out tomorrow.", True),
                (eight, "We will send them out.", False), ("We will send them out.", eight, False),
                (eight, "We will send them out tomorrow or Friday and then again.", False),
                (eight, "Nobody knows.", False)):
            with self.subTest(one=one, other=other):
                self.assertEqual(
                    self.texts(first, twice(evenly(0.6, 5, one))[0],
                               twice(evenly(0.6, 5, other))[1]),
                    [before[0], one, before[2]] if kept else before)
        for second in ([], [evenly(14, 21, LATER)]):
            self.assertEqual(self.texts(first, twice(evenly(0.6, 5, eight))[0], second), before)
        self.assertEqual(self.again(), [(34, 30), (29, 30)])
        # Where the first hearing has nothing new there is no second one.
        self.said(first, [])
        self.assertEqual(self.again(), [(34, 30)])

    def test_the_new_words_account_for_half_of_the_voice(self):
        """Of five seconds of voice the last word needs one. Each of the others needs one as well,
        and 0.925 where it has nine letters. Words are new that stand before the place and behind
        it. What the model writes behind it says nothing of it, and when it says that a word began
        does not either: it can be timed over the end of the place."""
        self.voices = [(31, 34), (34.5, 39.5)]
        first = [evenly(20, 23, "friendship basketball"),
                 piece((23, 24, "Good."), (24, 29.5, "dictionary")),
                 evenly(33, 36, "friendship basketball", window=29.6)]
        before = self.texts(first)
        for (one, two), times, kept in (
                (("friendship", "basketball"), (0.5, 2, 3.5), True),
                (("friendship", "Wednesday"), (0.5, 2, 3.5), False),
                (("Good.", "friendship"), (0.1, 2, 3.5), False),
                (("friendship", "basketball"), (0.5, 2, 5.2), False),
                (("friendship", "basketball"), (0.5, 4.4, 4.7), False)):
            with self.subTest(one=one, two=two, times=times):
                start, middle, end = times
                found = self.texts(first, *twice(
                    piece((start, middle, one), (middle, end, two), (end, end + 1, "dictionary")),
                    follows=evenly(9, 12, "friendship basketball")))
                self.assertEqual(found != before, kept)

    def test_a_noise_in_front_of_a_known_sentence_changes_nothing(self):
        """Somebody laughs for three seconds in front of it, and the next window begins in between.
        Heard again, the model writes the sentence that is known, and can put its first words into
        the laugh."""
        self.voices = [(31, 34), (35, 38), (39, 44)]
        first = [ASKED, evenly(29, 34, "Last year we had three.", window=28.5)]
        before = self.said(first)
        for second in (
                piece((0, 6, "Last"), (6, 7, "year"), (7, 8, "we"), (8, 9, "had"), (9, 10, "tea")),
                evenly(1, 10, "Last year we had tea.")):
            self.assertEqual(self.said(first, *twice(second, follows=None)), before)
            self.assertEqual(self.again(), [(34, 30)])

    def test_the_last_word_before_the_place_is_not_new(self):
        """Its end can lie in the place, and the model writes it once more."""
        self.voices = [(31, 34), (35, 37)]
        first = [ASKED, piece((24, 29.5, "dictionary")), LAST]
        before = self.texts(first)
        for word, kept in (("file?", False), ("book?", True)):
            self.assertEqual(
                self.texts(first, *twice(piece((0.1, 2, word), (4.5, 5.5, "dictionary")))),
                [before[0], word, *before[1:]] if kept else before)

    def test_the_same_words_are_known_in_both_hearings(self):
        """The model wrote three words of the sentence. The second hearing ends before the time of
        two of them, and the first one behind it."""
        first = [ASKED, piece((24, 28.9, "I"), (28.9, 29.3, "can"), (29.3, 29.6, "see")), LAST]
        said = "I can see people working about the table in here."
        self.assertEqual(
            self.texts(first, twice(evenly(0.6, 6, said))[0],
                       [evenly(5.6, 9.38, "I can see people working about the")])[1], said)

    def test_a_sentence_that_begins_like_the_next_one_is_new(self):
        """What the model writes behind the place tells them apart."""
        asked = [f"What can you tell me about the {what}?" for what in ("door", "river", "candle")]
        self.assertEqual(self.texts(
            [evenly(21, 24, asked[0]), piece((24, 29.6, "What")),
             evenly(29.7, 33, asked[2], window=29.6)],
            *twice(evenly(0.3, 5.5, asked[1]), follows=evenly(5.7, 9, asked[2]))), asked)

    def test_what_is_said_again_much_later_is_new_here(self):
        self.assertEqual(self.texts(
            [ASKED, piece((24, 29.6, "I")), LAST, evenly(60, 66, WHOLE, window=58)],
            *twice(evenly(0.6, 5.5, WHOLE))), [QUESTION, WHOLE, LATER, WHOLE])

    def test_the_model_writes_no_further_than_the_place_goes(self):
        """The package hears a window when its first piece is asked for. So no piece is asked for
        behind the first one that begins behind the place. One without words counts for nothing."""
        nothing = types.SimpleNamespace(start=0, end=0.5, text="", words=[])
        self.said([ASKED, piece((24, 29.6, "I")), LAST],
                  *twice(nothing, evenly(0.6, 5.5, SAID), evenly(5.2, 9, "Until then it stays.")))
        self.assertEqual(self.given, 3 + 2 * 3)

    # What goes in, and what gives way

    def test_two_sentences_can_be_lost_in_one_place(self):
        asked = ["What can you tell me about the door?", "What can you tell me about the river?"]
        for pieces in ([evenly(0.3, 2.5, asked[0]), evenly(2.6, 5.5, asked[1])],
                       [evenly(0.3, 5.5, " ".join(asked))]):
            self.assertEqual(" ".join(self.texts([ASKED, piece((24, 29.6, "I")), LAST],
                                                 *twice(*pieces))),
                             " ".join([QUESTION, *asked, LATER]))
        both = f"Yes, gladly. {WHOLE}"
        self.assertEqual(self.texts([ASKED, piece((24, 29.6, "I")), MORE, LAST],
                                    *twice(evenly(0.6, 7.4, both))), [QUESTION, both, LATER])

    def test_no_word_stands_there_twice(self):
        """The model wrote the first words of the sentence and timed them behind all that it lost.
        Heard again from the end of the last word on, it can begin with that word once more."""
        first = [ASKED, piece((24, 29.4, "I"), (29.4, 29.5, "can"), (29.5, 29.6, "send")),
                 evenly(33, 40, "I can print it then.", window=29.6)]
        said = "I can send it to you on Thursday."
        later = evenly(9, 16, "I can print it then.")
        for again in (said, f"file? {said}"):
            self.assertEqual(
                self.texts(first, twice(evenly(0.1, 4.5, again), follows=later)[0],
                           twice(evenly(0.2, 4.5, said), follows=later)[1]),
                [QUESTION, said, "I can print it then."])

    def test_the_sentence_begins_with_a_word_that_both_hearings_have(self):
        """The first time the sound begins at the end of the word before, and the model can take
        what is left of that for a word of its own. From five seconds earlier it hears it whole."""
        more = "So that we have one day more."
        rest = evenly(5.7, 7.4, more)
        tail = [evenly(0.1, 5.5, f"While {SAID}"), rest, FOLLOWS]
        again = twice(evenly(0.6, 5.5, SAID), rest)[1]
        for heard in ([piece((24, 29.6, "I"))], []):
            self.assertEqual(self.texts([ASKED, *heard, MORE, LAST], tail, again),
                             [QUESTION, SAID, more, LATER])

    def test_the_sentence_behind_it_stays_as_it_was(self):
        """The model writes on into it, and can write it worse the second time. A mark that closes
        a sentence can have another one behind it. Without a mark the last lost word closes it."""
        self.voices = [(31, 34), (34.6, 50)]
        first = [ASKED, piece((24, 29.6, "I")),
                 evenly(30, 34, "I could not love the dear so much.", window=29.6),
                 evenly(35, 42, LATER, window=29.6)]
        before = self.said(first)
        for said, closed in ((SAID, True), ("I will send it on Thursday?", True),
                             ('"I will send it on Thursday!"', True),
                             ("I will send it on Thursday。", True),
                             ("I will send it on Thursday,", False),
                             ("I will send it on 3.5", False)):
            for mark in (".", ""):
                with self.subTest(said=said, mark=mark):
                    follows = f"I could not love the deer so much{mark}"
                    second = evenly(0.6, 5.5, said)
                    second.words += evenly(6, 10, follows).words
                    second.text, second.end = f" {said} {follows}", 10
                    self.assertEqual(
                        self.said(first, *twice(second, follows=evenly(11, 18, LATER)))[1:],
                        [(34.6, 39.5, said), *before[2:]] if closed or not mark else
                        [(34.6, 44, f"{said} {follows}"), before[3]])

    def test_it_goes_on_with_the_first_word_that_both_hearings_have(self):
        """The next window began within the sentence, or within a word, and wrote that in another
        way. Up to where the two meet the second hearing counts, and a piece is given in part."""
        which = evenly(0.6, 5.1, "I will send it on Thursday")
        rest = ((5.7, 6.2, "is"), (6.2, 6.7, "before"), (6.7, 7.0, "they"), (7.0, 7.5, "need"),
                (7.5, 8.0, "it"))
        which.words += piece((5.1, 5.7, "which"), *rest).words
        which.text, which.end = " I will send it on Thursday which is before they need it", 8.0
        self.assertEqual(
            self.said([ASKED, piece((24, 29.6, "I")), piece(
                *((24 + start, 24 + end, word) for start, end, word in rest), window=29.6), LAST],
                *twice(which, follows=evenly(9, 16, LATER.rstrip(".")))),
            [(31, 34, QUESTION), (34.6, 39.7, "I will send it on Thursday which"),
             (39.7, 42, "is before they need it"), (43, 50, LATER)])
        home = ((6.3, 6.8, "brought"), (6.8, 7.0, "her"), (7.0, 7.5, "home."))
        wept = "Then she lifted up her voice and wept."
        self.assertEqual(
            self.said([ASKED, piece((29.2, 29.6, "wishing"), (29.6, 29.9, "her"),
                                    (29.9, 30.3, "eyes"), *((24 + start, 24 + end, word)
                                                            for start, end, word in home),
                                    window=29.1), LAST],
                      *twice(evenly(0.6, 4.6, wept), follows=piece(
                          (4.9, 5.4, "Her"), (5.4, 6.2, "cries"), *home))),
            [(31, 34, QUESTION), (34.6, 38.6, wept), (38.9, 40.2, "Her cries"),
             (40.3, 41.5, "brought her home."), (43, 50, LATER)])

    def test_the_word_that_closes_the_place_begins_behind_the_sentence(self):
        """The model timed it over all that it had lost. Its end can lie before that of the word
        that now stands in front of it. Then it begins with that word, or where it ends itself if
        its piece goes on."""
        again = twice(piece(*((0.6 + at * 0.8, 1.4 + at * 0.8, word) for at, word in
                              enumerate("I will send it on Thursday".split()))))
        for ends, window, begins in ((29.6, 29.6, 28.6), (28.5, 29, 27.8)):
            with self.subTest(ends=ends):
                self.assertEqual(
                    self.said([ASKED, piece((24, ends, "Thursday")),
                               evenly(33, 40, LATER, window=window)], *again),
                    [(31, 34, QUESTION), (34.6, 38.6, "I will send it on"),
                     (10 + begins, 10 + ends, "Thursday"), (43, 50, LATER)])
        self.assertEqual(
            self.said([ASKED, piece((24, 28.5, "Thursday"), (28.5, 29.4, "then.")),
                       evenly(33, 40, LATER, window=29)], *again),
            [(31, 34, QUESTION), (34.6, 38.6, "I will send it on"), (38.5, 39.4, "Thursday then."),
             (43, 50, LATER)])

    def test_a_word_without_a_length_gets_one_where_it_stands_alone(self):
        """The model gives some words none. One that stands by itself then would lie over no sound,
        and what lies over no sound is left out of the transcript. A piece without a length that
        nothing was taken from is left as it is."""
        said, house = "Of the shady arch that vaulted the alley.", "house is where we meet."
        nothing = evenly(60, 60, "Thank you.", window=29.6)
        self.assertEqual(
            self.said([ASKED, piece((24, 24, "So"), (24, 29.6, "of"), (29.6, 29.6, "this")),
                       evenly(29.6, 32.1, house, window=29.6), LAST, nothing],
                      *twice(evenly(0.6, 5, said), evenly(5.1, 8.1, "This " + house))),
            [(31, 34, QUESTION), (33.6, 34, "So"), (34.6, 39, said), (39.05, 39.6, "this"),
             (39.6, 42.1, house), (43, 50, LATER), (70, 70, "Thank you.")])

    def test_such_a_word_begins_behind_the_beginning_of_the_word_before_it(self):
        """The turns of a transcript stand in the order of their beginning."""
        long, rest = "notwithstanding", "that we meet today."
        self.assertEqual(
            self.said([evenly(21, 24, "When does it have to be there?"),
                       piece((24, 24, long), (24, 29.6, "I"), (29.6, 29.6, long)),
                       evenly(29.6, 31.6, rest, window=29.6), LAST],
                      *twice(evenly(0.7, 4.7, "I will send it on"), piece((4.7, 5.5, "Thursday.")),
                             piece((5.5, 5.9, long)), evenly(5.9, 7.9, rest))),
            [(31, 34, "When does it have to be there?"), (33.57, 34, long),
             (34.7, 38.7, "I will send it on"), (38.7, 39.5, "Thursday."), (38.7, 39.6, long),
             (39.6, 41.6, rest), (43, 50, LATER)])

    def test_what_follows_does_not_come_to_stand_before_the_end_of_the_sentence(self):
        """The model can time a word up to a second earlier the first time than the second time.
        Where it ends there before the word in front of it has begun, the two hearings do not meet
        in it, and nothing goes in."""
        first = [ASKED, piece((24, 29.6, "I")), MORE, LAST]
        late = evenly(6.5, 8.2, "So that we have one day more.")
        late.words = [*piece((6, 6.5, "Thursday.")).words, *late.words]
        late.start, late.text = 6, " Thursday." + late.text
        found = self.said(first, *twice(evenly(0.6, 5.6, "I will send the file to the printer on"),
                                        late))
        self.assertEqual([text for _, _, text in sorted(found, key=lambda one: one[0])],
                         self.texts(first))

    def test_where_the_two_hearings_do_not_meet_nothing_goes_in(self):
        """Nobody knows then what would have to give way. A word can end up to a second earlier or
        later the second time. The same word at another time is no such place: "we" is said three
        seconds later in what the model wrote first, and that the next word ends with another one
        says nothing. Within what was lost there is none either, though the "I" has nearly the time
        of the one that stood there."""
        first = [ASKED, piece((24, 29.6, "I")), LAST]
        before = self.texts(first)
        course = piece((6, 7, "Of"), (7, 8, "course"), (8, 8.5, "we"), (8.5, 12.5, "can"))
        for follows, kept in ((FOLLOWS, True), (evenly(9.9, 16.9, LATER), True),
                              (evenly(10.1, 17.1, LATER), False), (None, False), (course, False)):
            self.assertEqual(self.texts(first, *twice(evenly(0.6, 5.5, SAID), follows=follows)),
                             [before[0], SAID, before[2]] if kept else before)
        self.assertEqual(self.texts(first, *twice(piece(
            (0.6, 1.6, "Then"), (1.6, 2.6, "he"), (2.6, 3.6, "said"), (3.6, 4.3, "that"),
            (4.3, 4.7, "I"), (4.7, 5, "will")))),
            [before[0], "Then he said that I will", before[2]])

    def test_the_next_sentence_keeps_the_times_of_its_words(self):
        """The model times its first word right behind the one before, over a noise between the two.
        The words behind it say where it belongs."""
        later = "I could not love the dear so much."
        second = evenly(0.6, 5.5, SAID)
        second.words += [*piece((5.5, 6.2, "I")).words, *evenly(9, 16, later).words[1:]]
        second.text, second.end = f" {SAID} {later}", 16
        self.assertEqual(
            self.said([ASKED, piece((24, 29.6, "I")), evenly(33, 40, later, window=29.6)],
                      *twice(second, follows=None)),
            [(31, 34, QUESTION), (34.6, 39.5, SAID), (43, 50, later)])


if __name__ == "__main__":
    unittest.main()
