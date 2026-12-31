"""How the process that hears a call cuts the sound of a side into pieces, which of them it hears
when, and how it follows the files of the recorder while they are written."""

import json
import math
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from array import array
from pathlib import Path
from unittest import mock

from jobos import files, ring
from jobos.server import engines, live_hearing, transcribe
from jobos.server.live_hearing import RATE, Cutter, Piece, Waiting

FFMPEG = shutil.which("ffmpeg")

T0 = 1773483000
"""A moment at which a period of the recorder begins."""


def voice(seconds, loud=6000):
    """A sound as loud as a voice. The tests of the cutting need no words in it."""
    return array("h", (int(loud * math.sin(0.3 * at)) for at in range(int(seconds * RATE))))


def still(seconds, loud=0):
    return array("h", (loud if at % 2 else -loud for at in range(int(seconds * RATE))))


def sound(*parts):
    """The parts as one piece of sound, in bytes."""
    whole = array("h")
    for part in parts:
        whole.extend(part)
    return whole.tobytes()


def cut(*parts, at=T0, step=0.25, side="far"):
    """What a cutter makes of the parts that reach it in steps, and the cutter."""
    data, cutter, found = sound(*parts), Cutter(side), []
    size = 2 * int(step * RATE)
    for place in range(0, len(data), size):
        found += cutter.feed(at + place / 2 / RATE, data[place:place + size])
    return found, cutter


class Cutting(unittest.TestCase):
    def near(self, value, expected, by=0.1):
        self.assertLessEqual(abs(value - expected), by, f"{value} is not {expected}")

    def test_a_piece_is_what_was_said_between_two_pauses(self):
        found, _ = cut(still(1), voice(2), still(1.5), voice(1), still(1.5))
        self.assertEqual([piece.side for piece in found], ["far", "far"])
        # A little of the pause is left on both sides, so that no word is cut off.
        self.near(found[0].start, T0 + 0.7)
        self.near(found[0].end, T0 + 3.3)
        self.near(found[1].start, T0 + 4.2)
        self.near(found[1].end, T0 + 5.8)

    def test_a_short_pause_cuts_nothing(self):
        found, _ = cut(still(1), voice(1), still(0.4), voice(1), still(1))
        self.assertEqual(len(found), 1)
        self.near(found[0].end - found[0].start, 3.0)

    def test_silence_and_a_click_are_no_piece(self):
        self.assertEqual(cut(still(3))[0], [])
        self.assertEqual(cut(still(1), voice(0.03), still(2))[0], [])

    def test_whoever_speaks_on_is_cut_before_the_window_is_full(self):
        """It is cut where they are quietest in the last seconds, which is between two words as a
        rule, and nothing is lost or doubled there."""
        found, cutter = cut(still(1), voice(7.4), still(0.15), voice(6), still(1))
        self.assertEqual(len(found), 2)
        self.assertLessEqual(found[0].end - found[0].start, engines.FasterWhisper.BRIEF)
        self.near(found[0].end, T0 + 8.47)
        self.assertAlmostEqual(found[1].start, found[0].end, 6)
        self.near(found[1].end, T0 + 14.85)

    def test_the_noise_of_a_room_is_no_voice(self):
        """How loud somebody has to be hangs on how loud it is where nobody speaks."""
        found, _ = cut(still(6, 300), voice(2), still(3, 300))
        self.assertEqual(len(found), 1)
        self.near(found[0].end - found[0].start, 2.6)
        self.assertEqual(cut(still(12, 300))[0], [])

    def test_what_is_being_said_now_can_be_had(self):
        found, cutter = cut(still(1), voice(1.5))
        self.assertEqual(found, [])
        [piece] = cutter.rest()
        self.near(piece.end, T0 + 2.5)
        self.assertEqual(cutter.rest(), [])
        # The rest of the sentence is a piece of its own.
        [behind] = cutter.feed(T0 + 2.5, sound(voice(1), still(1)))
        self.near(behind.start, T0 + 2.5)

    def test_a_gap_in_the_sound_ends_the_piece(self):
        """Such a gap is there between two files, and where the recorder was paused."""
        cutter = Cutter("near")
        self.assertEqual(cutter.feed(T0, sound(still(1), voice(1))), [])
        [piece] = cutter.feed(T0 + 60, sound(voice(1)))
        self.near(piece.end, T0 + 2)
        [piece] = cutter.rest()
        self.near(piece.start, T0 + 60)

    def test_the_sound_can_come_in_any_pieces(self):
        """A pipe gives what it has, which can end in the middle of a sample."""
        parts = still(1), voice(2), still(1)
        whole = cut(*parts)[0]
        data, cutter, found = sound(*parts), Cutter("far"), []
        for place in range(0, len(data), 997):
            found += cutter.feed(None if place else T0, data[place:place + 997])
        self.assertEqual(found, whole)


def piece(start, end, side="far"):
    return Piece(side, T0 + start, bytes(2 * int((end - start) * RATE)))


class WhichPieceIsHeard(unittest.TestCase):
    """The model takes as long for a word as for ten seconds of talk. So pieces that follow each
    other are heard together, and for that a short one waits a little."""

    def setUp(self):
        self.waiting = Waiting()

    def next(self, now, hurry=False):
        """The span of the piece that is heard next, from `T0` on, with its side."""
        found = self.waiting.next({"far": T0 + now, "near": T0 + now}, hurry)
        return found and (found.side, round(found.start - T0, 2), round(found.end - T0, 2))

    def test_a_short_piece_waits_for_what_follows(self):
        self.waiting.add(piece(0, 2))
        self.assertIsNone(self.next(4.5))
        self.waiting.add(piece(3, 5))
        self.assertIsNone(self.next(5.7))
        self.assertEqual(self.next(8), ("far", 0, 5))
        self.assertIsNone(self.next(60))

    def test_a_long_one_is_heard_at_once(self):
        self.waiting.add(piece(0, 7))
        self.assertEqual(self.next(7.6), ("far", 0, 7))

    def test_what_does_not_fit_into_a_window_is_heard_after_it(self):
        self.waiting.add(piece(0, 5))
        self.waiting.add(piece(5.8, 10.5))
        self.assertEqual(self.next(11.1), ("far", 0, 5))
        self.assertIsNone(self.next(11.2))
        self.assertEqual(self.next(13.6), ("far", 5.8, 10.5))

    def test_nothing_waits_where_somebody_asks_for_an_answer(self):
        self.waiting.add(piece(0, 1))
        self.assertIsNone(self.next(1.6))
        self.assertEqual(self.next(1.6, hurry=True), ("far", 0, 1))

    def test_two_pieces_between_which_the_other_side_spoke_stay_apart(self):
        """Joined, an answer would stand before its question."""
        self.waiting.add(piece(0, 1))
        self.waiting.add(piece(1.5, 2.5, "near"))
        self.waiting.add(piece(3, 4))
        self.assertEqual([self.next(9) for _ in range(4)],
                         [("far", 0, 1), ("near", 1.5, 2.5), ("far", 3, 4), None])

    def test_one_to_which_nothing_can_be_added_does_not_wait(self):
        self.waiting.add(piece(0, 1))
        self.waiting.add(piece(1.2, 1.4, "near"))
        self.assertIsNone(self.next(1.9))
        self.waiting.add(piece(1.6, 2.4))
        self.assertEqual([self.next(2.9), self.next(2.9)], [("far", 0, 1), None])

    def test_that_holds_for_what_was_heard_already(self):
        self.waiting.add(piece(1.5, 2.5, "near"))
        self.assertEqual(self.next(2.6, hurry=True), ("near", 1.5, 2.5))
        self.waiting.add(piece(0, 1))
        self.waiting.add(piece(3, 4))
        self.assertEqual(self.next(9), ("far", 0, 1))

    def test_a_computer_that_falls_behind_hears_the_newest_first(self):
        """And more at once: thirty seconds of talk in one window cost half of what they cost in
        three."""
        for start in range(0, 40, 4):
            self.waiting.add(piece(start, start + 3.5))
        self.assertEqual(self.next(40), ("far", 12, 39.5))
        self.assertEqual(self.next(40), ("far", 0, 7.5), "it has caught up")

    def test_what_was_said_before_and_after_that_is_not_joined(self):
        """Joined, it would be one sentence around what was heard already."""
        for start in range(0, 40, 4):
            self.waiting.add(piece(start, start + 3.5))
        self.next(40)
        self.waiting.add(piece(40, 43.5))
        self.assertEqual([self.next(50) for _ in range(4)],
                         [("far", 0, 7.5), ("far", 8, 11.5), ("far", 40, 43.5), None])

    def test_each_side_has_its_turn_there(self):
        for start in range(0, 40, 4):
            self.waiting.add(piece(start, start + 3.5))
        self.waiting.add(piece(31.7, 31.9, "near"))
        self.assertEqual([self.next(40) for _ in range(4)],
                         [("far", 32, 39.5), ("near", 31.7, 31.9), ("far", 4, 31.5),
                          ("far", 0, 3.5)])

    def test_what_is_too_far_behind_is_given_up(self):
        """Whoever asks what is being said now has nothing of what was said two minutes ago."""
        for start in range(0, 200, 5):
            self.waiting.add(piece(start, start + 4.5))
        self.assertEqual(self.next(200)[2], 199.5)
        self.assertEqual(self.waiting.passed_over(), [(T0, T0 + 109.5)])
        self.assertEqual(self.waiting.passed_over(), [])

    def test_the_sound_between_two_pieces_is_silence_and_short(self):
        self.waiting.add(Piece("far", T0, sound(voice(1))))
        self.waiting.add(Piece("far", T0 + 2.5, sound(voice(1))))
        found = self.waiting.next({"far": T0 + 9, "near": T0 + 9})
        self.assertEqual(found.sound, sound(voice(1), still(live_hearing.BETWEEN), voice(1)))
        self.assertEqual((found.start, found.end), (T0, T0 + 3.5))


def recorded(path, far, near, seconds):
    """Write a file of the ring as the recorder does: two mono Opus streams with their titles, in
    clusters of a second. `far` and `near` are sources of ffmpeg."""
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"{far},atrim=0:{seconds}",
                    "-f", "lavfi", "-i", f"{near},atrim=0:{seconds}", "-map", "0:a", "-map", "1:a",
                    "-c:a", "libopus", "-b:a", "24k", "-ac", "1", "-metadata:s:a:0", "title=far",
                    "-metadata:s:a:1", "title=near", "-flush_packets", "1", "-f", "matroska",
                    "-cluster_time_limit", "1000", str(path)], check=True)
    return path.read_bytes()


SILENCE = "anullsrc=r=48000:cl=mono"


def beeps(*spans):
    """A tone in these spans of seconds and silence elsewhere."""
    on = "+".join(f"between(t,{first},{last})" for first, last in spans)
    return f"aevalsrc='0.4*sin(2*PI*300*t)*({on})':s=48000"


@unittest.skipUnless(FFMPEG, "ffmpeg makes and reads the sound here")
class Following(unittest.TestCase):
    """The files of the sound while they grow."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(files.patiently, directory.cleanup)
        self.ring = Path(directory.name)
        self.took: dict[str, list[tuple[float, bytes]]] = {"far": [], "near": []}
        self.stop = threading.Event()

    def follow(self, since):
        following = live_hearing.Following(self.ring, since, FFMPEG, self.take)
        thread = threading.Thread(target=following.run, args=(self.stop,))
        thread.start()

        def end():
            self.stop.set()
            thread.join()
        self.addCleanup(end)
        return following

    def take(self, side, at, data):
        self.took[side].append((at, data))

    def heard(self, side):
        """The spans in which there was a tone on this side, in seconds from `T0`."""
        cutter, found = Cutter(side), []
        for at, data in list(self.took[side]):
            found += cutter.feed(at, data)
        return [(round(one.start + live_hearing.LEAD - T0), round(one.end - live_hearing.LEAD - T0))
                for one in [*found, *cutter.rest()]]

    def waits_for(self, what, seconds=30):
        until = time.monotonic() + seconds
        while not what() and time.monotonic() < until:
            time.sleep(0.05)
        self.assertTrue(what())

    def test_both_sides_are_read_while_the_file_is_written(self):
        data = recorded(self.ring / "whole.mkv", beeps((1, 3), (6, 8)), beeps((4, 5)), 10)
        path = self.ring / ring.segment_name("a", T0)
        half = data.index(ring.CLUSTER, len(data) // 2)
        path.write_bytes(data[:half])
        self.follow(T0)
        self.waits_for(lambda: self.heard("far") == [(1, 3)] and self.heard("near") == [(4, 5)])
        with open(path, "ab") as file:
            file.write(data[half:])
        self.waits_for(lambda: self.heard("far") == [(1, 3), (6, 8)])

    def test_the_next_file_goes_on_where_this_one_ends(self):
        first = recorded(self.ring / "one.mkv", beeps((1, 2)), SILENCE, 5)
        second = recorded(self.ring / "two.mkv", beeps((1, 2)), beeps((3, 4)), 5)
        (self.ring / ring.segment_name("a", T0)).write_bytes(first)
        self.follow(T0)
        self.waits_for(lambda: self.heard("far") == [(1, 2)])
        (self.ring / ring.segment_name("a", T0 + 5)).write_bytes(second)
        self.waits_for(lambda: self.heard("far") == [(1, 2), (6, 7)]
                       and self.heard("near") == [(8, 9)])

    def test_nothing_is_taken_of_the_time_before_it_was_wanted(self):
        """A call can begin in the middle of a file, and older ones are of no use."""
        data = recorded(self.ring / "whole.mkv", beeps((1, 2), (5, 7)), SILENCE, 9)
        (self.ring / ring.segment_name("a", T0 - 300)).write_bytes(data)
        (self.ring / ring.segment_name("a", T0)).write_bytes(data)
        self.follow(T0 + 3)
        self.waits_for(lambda: self.heard("far") == [(5, 7)])
        self.assertGreaterEqual(self.took["far"][0][0], T0 + 3)

    def test_the_sides_are_told_apart_by_their_names(self):
        path = self.ring / ring.segment_name("a", T0)
        recorded(self.ring / "whole.mkv", beeps((1, 2)), SILENCE, 4)
        subprocess.run([FFMPEG, "-v", "error", "-i", str(self.ring / "whole.mkv"), "-map", "0:1",
                        "-map", "0:0", "-c", "copy", str(path)], check=True)
        self.follow(T0)
        self.waits_for(lambda: self.heard("far") == [(1, 2)])
        self.assertEqual(self.heard("near"), [])

    def test_a_film_and_a_damaged_file_are_passed_over(self):
        (self.ring / ring.segment_name("v", T0)).write_bytes(b"no sound")
        (self.ring / ring.segment_name("a", T0)).write_bytes(b"no sound either")
        data = recorded(self.ring / "whole.mkv", beeps((1, 2)), SILENCE, 4)
        self.follow(T0)
        (self.ring / ring.segment_name("a", T0 + 20)).write_bytes(data)
        self.waits_for(lambda: self.heard("far") == [(21, 22)])

    def test_nothing_is_left_when_it_ends(self):
        data = recorded(self.ring / "whole.mkv", beeps((1, 2)), SILENCE, 4)
        (self.ring / ring.segment_name("a", T0)).write_bytes(data)
        before = threading.active_count()
        following = live_hearing.Following(self.ring, T0, FFMPEG, self.take)
        stop = threading.Event()
        thread = threading.Thread(target=following.run, args=(stop,))
        thread.start()
        self.waits_for(lambda: self.heard("far") == [(1, 2)])
        stop.set()
        thread.join(20)
        self.assertFalse(thread.is_alive())
        self.assertEqual(threading.active_count(), before)

    def test_a_computer_without_ffmpeg_says_so(self):
        following = live_hearing.Following(self.ring, T0, "no-such-ffmpeg", self.take)
        (self.ring / ring.segment_name("a", T0)).write_bytes(b"sound")
        with self.assertRaisesRegex(transcribe.Failure, "no-such-ffmpeg was not found"):
            following.step()


class WhichModel(unittest.TestCase):
    def model(self, **options):
        given = {"transcribe": options, "ffmpeg": "ffmpeg"}
        before = json.dumps(given)
        found = live_hearing.chosen(given)
        self.assertEqual(json.dumps(given), before, "the settings of the recordings stay")
        self.assertEqual(found["ffmpeg"], "ffmpeg")
        return found["transcribe"].get("model")

    def test_a_call_is_heard_with_a_smaller_one_than_its_recordings(self):
        self.assertEqual(live_hearing.chosen({})["transcribe"]["model"], "base")
        self.assertEqual(self.model(model="small"), "base")
        self.assertEqual(self.model(model="/models/large"), "base")

    def test_one_that_is_as_small_is_used_for_both(self):
        for name in ("tiny", "tiny.en", "base", "base.en"):
            self.assertEqual(self.model(model=name), name)

    def test_the_setting_goes_before_that(self):
        self.assertEqual(self.model(model="tiny", live_model="small"), "small")

    def test_another_engine_keeps_its_own(self):
        """What a package does with a model is its own matter, and a program has none."""
        for name in ("command", "fixed-words"):
            self.assertIsNone(self.model(engine=name))
            self.assertEqual(self.model(engine=name, model="its-own"), "its-own")


class AnEar(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)

    def ear(self, engine, settings=None, names=("Maria",)):
        with mock.patch.object(engines, "choose", return_value=(engine, None)):
            return live_hearing.Ear(settings or {}, list(names), self.work)

    def test_the_built_in_recognizer_gets_the_sound_and_the_names(self):
        engine = engines.FasterWhisper({"model": "base"})
        ear = self.ear(engine, {"transcribe": {"language": "en", "words": ["Globex", "Maria"]}})
        heard = Piece("far", T0 + 0.25, sound(voice(2)), T0 + 4.25)
        with mock.patch.object(engine, "brief", return_value="Maria, are you there?") as brief:
            self.assertEqual(ear.hears(heard), [
                {"start": T0 + 0.25, "end": T0 + 4.25, "side": "them",
                 "text": "Maria, are you there?"}])
        brief.assert_called_once_with(heard.sound, "en", ["Maria", "Globex"])

    def test_nothing_and_a_note_about_noise_are_no_words(self):
        engine = engines.FasterWhisper({"model": "base"})
        ear = self.ear(engine)
        for said in ("", "(music)", "[BLANK_AUDIO]"):
            with mock.patch.object(engine, "brief", return_value=said):
                self.assertEqual(ear.hears(Piece("near", T0, sound(voice(1)))), [])

    def test_its_model_is_loaded_before_the_first_piece(self):
        engine = engines.FasterWhisper({"model": "base"})
        with mock.patch.object(engine, "loaded") as loaded:
            self.ear(engine).load()
        loaded.assert_called_once_with()

    def test_any_other_engine_gets_a_file_that_is_gone_afterward(self):
        """Its pieces lie where there is sound, as in a transcript."""
        seen = []

        class Engine:
            name = "of a package"

            def transcribe(self, path, language, words):
                seen.append((path, transcribe.audible([{"start": 0, "end": 2, "text": "x"}], path),
                             language, words))
                return [{"start": 0.0, "end": 1.0, "text": "Yes."},
                        {"start": 1.5, "end": 2.0, "text": "over silence"}]

        ear = self.ear(Engine(), {"transcribe": {"language": "de"}})
        ear.load()
        self.assertEqual(ear.hears(Piece("near", T0, sound(voice(1), still(1)))),
                         [{"start": T0, "end": T0 + 1, "side": "me", "text": "Yes."}])
        [(path, whole, language, words)] = seen
        self.assertEqual((len(whole), language, words), (1, "de", ["Maria"]))
        self.assertEqual(list(self.work.iterdir()), [], f"{path} is left")

    def test_the_file_goes_with_a_failure_too(self):
        class Engine:
            name = "of a package"

            def transcribe(self, path, language, words):
                raise engines.EngineError("It could not.")

        with self.assertRaises(engines.EngineError):
            self.ear(Engine()).hears(Piece("far", T0, sound(voice(1))))
        self.assertEqual(list(self.work.iterdir()), [])

    def test_without_an_engine_it_says_what_is_missing(self):
        with self.assertRaisesRegex(transcribe.Failure, "is turned off"):
            live_hearing.Ear({"transcribe": {"engine": "off"}}, [], self.work)


class TooSlow(unittest.TestCase):
    """The recognizer is at one piece for minutes, while the others talk on."""

    def setUp(self):
        self.said, self.at, self.meanwhile = [], 0, lambda: None
        self.hearing = live_hearing.Hearing(
            {"work": "", "ring": "", "since": T0, "ffmpeg": ""}, self, self.said.append)

    def hears(self, piece):
        self.meanwhile()
        return []

    def reads(self, seconds, speaks=False):
        """So many seconds of sound were read."""
        for _ in range(seconds):
            self.hearing._take("far", T0 + self.at, sound((voice if speaks else still)(1)))
            self.hearing._take("near", T0 + self.at, sound(still(1)))
            self.at += 1

    def slow(self):
        return [one["slow"] for one in self.said if "slow" in one]

    def test_it_says_so_while_it_is_at_the_piece_and_when_that_is_over(self):
        self.hearing._begin()
        self.reads(4, speaks=True)
        self.reads(1)

        def talk_goes_on():
            self.reads(54)
            self.assertEqual(self.slow(), [])
            self.reads(2)
            self.assertEqual(self.slow(), [True])
            self.reads(30)

        self.meanwhile = talk_goes_on
        self.assertTrue(self.hearing._hear(True))
        self.assertEqual(self.slow(), [True], "once")
        self.reads(1)
        self.assertEqual(self.slow(), [True, False])

    def test_what_waits_behind_it_counts_too(self):
        self.hearing._begin()
        for _ in range(3):
            self.reads(9, speaks=True)
            self.reads(1)
        self.assertTrue(self.hearing._hear(False))
        self.reads(34)
        self.assertEqual(self.slow(), [True])

    def test_what_was_said_while_the_model_was_loaded_does_not(self):
        self.reads(50, speaks=True)
        self.reads(1)
        self.hearing._begin()
        self.meanwhile = lambda: self.reads(55)
        self.assertTrue(self.hearing._hear(True))
        self.assertEqual(self.slow(), [])

    def test_nor_does_silence(self):
        self.hearing._begin()
        self.reads(200)
        self.assertEqual(self.slow(), [])


class Words:
    """Stands in the place of an `Ear`: it says of each piece when it lies."""

    def __init__(self, fails=None):
        self.fails, self.heard, self.loaded = fails, [], False

    def load(self):
        self.loaded = True

    def hears(self, one):
        if not self.loaded:
            raise AssertionError("the model was not loaded")
        if self.fails:
            raise self.fails
        self.heard.append(one)
        return [{"start": one.start, "end": one.end, "side": transcribe.SIDES[one.side],
                 "text": f"{round(one.start + live_hearing.LEAD - T0)}"}]


@unittest.skipUnless(FFMPEG, "ffmpeg makes and reads the sound here")
class TheProcess(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(files.patiently, directory.cleanup)
        self.home = Path(directory.name)
        self.ring, self.work = self.home / "ring", self.home / "work"
        self.ring.mkdir()
        self.work.mkdir()
        self.said: list[dict] = []
        self.changed = threading.Condition()
        self.stop = threading.Event()
        self.task = {"ring": str(self.ring), "work": str(self.work), "since": T0,
                     "ffmpeg": FFMPEG, "settings": {}, "names": ["Maria"]}

    def say(self, what):
        with self.changed:
            self.said.append(what)
            self.changed.notify_all()

    def recorder(self, far, near=SILENCE, seconds=10):
        """The recorder has written this much by now."""
        data = recorded(self.home / "whole.mkv", far, near, seconds)
        (self.ring / ring.segment_name("a", T0)).write_bytes(data)

    def hear(self, ear):
        self.hearing = live_hearing.Hearing(self.task, ear, self.say)
        thread = threading.Thread(target=self.hearing.run, args=(self.stop,))
        thread.start()

        def end():
            self.stop.set()
            thread.join()
        self.addCleanup(end)

    def waits_for(self, what, seconds=30):
        with self.changed:
            self.assertTrue(self.changed.wait_for(lambda: what(self.said), seconds), self.said)

    def turns(self):
        return [(one["side"], one["text"]) for one in self.said if "text" in one]

    def test_it_says_that_it_is_ready_then_the_words_and_how_far_it_is(self):
        self.recorder(beeps((1, 8)), beeps((9, 9.8)), 14)
        self.hear(Words())
        self.waits_for(lambda said: any(one.get("upto", 0) > T0 + 12 for one in said))
        self.assertEqual(self.said[0], {"ready": True})
        self.assertEqual(self.turns(), [("them", "1"), ("me", "9")])
        for one, two in zip(self.said, self.said[1:]):
            if "upto" in one and "text" in two:
                self.assertLessEqual(one["upto"], two["start"] + 0.1, "it was said too early")

    def test_how_far_it_is_is_said_after_each_piece(self):
        """Half a minute of talk waits when the model is there, and the newest is heard first. Up
        to a moment means that nothing from before it waits."""
        self.recorder(beeps(*((at, at + 3.4) for at in range(0, 32, 4))), seconds=36)
        ear = Words()
        load = ear.load
        ear.load = lambda: (load(), self.read_to(T0 + 35))
        with mock.patch.object(live_hearing, "LONG", 8.0):
            self.hear(ear)
            self.waits_for(lambda said: any(one.get("upto", 0) > T0 + 34 for one in said))
        said = [("text", one["start"] - T0) if "text" in one else ("upto", one["upto"] - T0)
                for one in self.said if "text" in one or "upto" in one]
        heard = [moment for what, moment in said if what == "text"]
        self.assertGreater(len(heard), 3)
        self.assertGreater(heard[0], heard[1], "the newest first")
        self.assertEqual(said[1][0], "upto", "right after the first one")
        for place, (what, moment) in enumerate(said):
            for later, start in said[place:]:
                if what == "upto" and later == "text":
                    self.assertLessEqual(moment, start + 0.1, "it was said too early")

    def test_whoever_asks_now_gets_what_is_being_said(self):
        """The person presses while the other one still speaks, or just after it."""
        self.recorder(beeps((7, 10)), seconds=10)
        ear = Words()
        self.hear(ear)
        self.waits_for(lambda said: any("upto" in one for one in said))
        self.assertEqual(self.turns(), [], "nobody has paused yet")
        (self.work / live_hearing.NOW).write_text(str(T0 + 9.9))
        self.waits_for(lambda said: {"now": T0 + 9.9} in said)
        self.assertEqual(self.turns(), [("them", "7")])
        self.assertFalse((self.work / live_hearing.NOW).exists())
        self.assertLess(self.said.index({"now": T0 + 9.9}), len(self.said))
        (self.work / live_hearing.NOW).write_text(str(T0 + 9.95))
        self.waits_for(lambda said: {"now": T0 + 9.95} in said)
        self.assertEqual(len(ear.heard), 1, "there was nothing more to hear")

    def test_whoever_asks_does_not_wait_for_what_is_old(self):
        """A question comes while a minute of talk waits, as at the end of the loading."""
        self.recorder(beeps(*((at, at + 3.4) for at in range(0, 60, 4))), seconds=62)
        ear = Words()
        load = ear.load
        ear.load = lambda: (load(), self.asked_before(T0 + 60.0))
        self.hear(ear)
        self.waits_for(lambda said: any(one.get("upto", 0) > T0 + 59 for one in said))
        texts = [one["start"] - T0 for one in self.said if "text" in one]
        self.assertGreater(texts[0], 30)
        self.assertLess(texts[-1], 30)
        before = self.said[:self.said.index({"now": T0 + 60.0})]
        self.assertEqual([one["start"] - T0 for one in before if "text" in one], texts[:1])

    def test_and_waits_for_both_sides(self):
        self.recorder(beeps((1, 5)), beeps((6, 9)), 12)
        ear = Words()
        load = ear.load
        ear.load = lambda: (load(), self.asked_before(T0 + 9.9))
        self.hear(ear)
        self.waits_for(lambda said: {"now": T0 + 9.9} in said)
        before = self.said[:self.said.index({"now": T0 + 9.9})]
        self.assertEqual([one["side"] for one in before if "text" in one], ["them", "me"])

    def asked_before(self, moment):
        """While the model is loaded the sound is read, and somebody asks. The decoder holds the
        last moments back until more comes, so the file has two seconds more than `moment`."""
        self.read_to(moment)
        (self.work / live_hearing.NOW).write_text(str(moment))

    def read_to(self, moment):
        until = time.monotonic() + 60
        while min(self.hearing._read.values()) < moment and time.monotonic() < until:
            time.sleep(0.05)

    def test_sound_that_does_not_come_keeps_nobody_waiting(self):
        self.recorder(beeps((1, 3)), seconds=4)
        self.hear(Words())
        self.waits_for(lambda said: {"ready": True} in said)
        began = time.monotonic()
        (self.work / live_hearing.NOW).write_text(str(T0 + 600))
        self.waits_for(lambda said: {"now": T0 + 600} in said)
        self.assertLess(time.monotonic() - began, 4 * live_hearing.PATIENCE)

    def test_what_it_did_not_get_to_is_said(self):
        self.recorder(beeps((1, 3)), seconds=6)
        with mock.patch.object(live_hearing, "LATEST", 1.0):
            self.hear(Words())
            self.waits_for(lambda said: any("passed" in one for one in said))
        [stretch] = [one["passed"] for one in self.said if "passed" in one]
        self.assertEqual([round(moment - T0) for moment in stretch], [1, 3])

    def main(self, ear, **task):
        path = self.work / "task.json"
        files.write_json(path, self.task | task)
        with mock.patch.object(live_hearing, "Ear", side_effect=lambda *_: ear):
            return live_hearing.main([str(path)], self.say, self.stop)

    def test_a_recognizer_that_fails_ends_it_with_a_sentence(self):
        self.recorder(beeps((1, 8)), seconds=10)
        before = threading.active_count()
        self.assertEqual(self.main(Words(engines.EngineError("It could not."))), 1)
        self.assertEqual(self.said[-1], {"error": "It could not."})
        self.said.clear()
        self.assertEqual(self.main(Words(ValueError("a tensor"))), 1)
        self.assertEqual(self.said[-1],
                         {"error": "The recognizer failed: ValueError: a tensor."})
        self.assertEqual(threading.active_count(), before)

    def test_a_missing_ffmpeg_ends_it_with_a_sentence(self):
        self.recorder(beeps((1, 2)), seconds=3)
        self.assertEqual(self.main(Words(), ffmpeg="no-such-ffmpeg"), 1)
        self.assertIn("no-such-ffmpeg was not found", self.said[-1]["error"])

    def test_no_memory_is_no_failure(self):
        """The server knows it by the status, and waits before it starts another one."""
        ear = Words()
        ear.load = mock.Mock(side_effect=live_hearing.memory.Short)
        self.assertEqual(self.main(ear), live_hearing.memory.SHORT)
        self.assertEqual(self.said, [])

    def test_the_end_that_was_asked_for_is_none(self):
        self.stop.set()
        self.assertEqual(self.main(Words()), 0)

    def test_it_takes_the_lowest_priority_and_ends_with_the_server(self):
        order = []
        with mock.patch.object(live_hearing.os, "setpriority", create=True) as lowered, \
                mock.patch.object(live_hearing.os, "PRIO_PROCESS", 0, create=True), \
                mock.patch.object(live_hearing.memory, "end_first",
                                  lambda: order.append("ends first")), \
                mock.patch.object(live_hearing, "_alone", lambda: order.append("alone") or print), \
                mock.patch.object(transcribe, "_end_with_server") as watched, \
                mock.patch.object(live_hearing, "main", lambda *_: order.append("hears") or 7):
            self.assertEqual(live_hearing.as_child(live_hearing.main), 7)
        lowered.assert_called_once_with(0, 0, 19)
        watched.assert_called_once_with()
        self.assertEqual(order, ["ends first", "alone", "hears"])

    def test_what_a_recognizer_prints_does_not_reach_the_server(self):
        script = ("import os, sys\nfrom jobos.server import live_hearing\n"
                  "say = live_hearing._alone()\nprint('Maria said something', flush=True)\n"
                  "print('to the errors', file=sys.stderr, flush=True)\n"
                  "os.system('echo from a program')\nsay({'text': '\\u00e9'})\n")
        done = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, text=True,
                              cwd=Path(live_hearing.__file__).parents[2], timeout=60)
        self.assertEqual((json.loads(done.stdout), done.stderr), ({"text": "\u00e9"}, ""))


if __name__ == "__main__":
    unittest.main()
