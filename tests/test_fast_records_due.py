"""When the record of a meeting is due (`jobos.server.records.due`): a table of made-up meetings,
with one for each clause of the rule that it just holds and one that misses it by a hair."""

import json
import math
import unittest

from jobos import ring
from jobos.server import hearing, records
from tests.care_records_case import P, T0

HOUR = 3600
EVER = -math.inf

TEN = "Yes, I will send you the new plan on Friday."
"""Ten words of the person."""


def turn(start, end, text, side="them"):
    return {"start": float(start), "end": float(end), "side": side, "text": text}


def file(period, *turns, seconds=300.0, late=0, **other):
    """A sound file that was heard, `late` seconds after its period began, with what was said in
    it."""
    return {"start": T0 + period * P + late, "ended": None, "heard": True, "tries": 0,
            "reason": None, "seconds": seconds, "turns": json.dumps(list(turns)), **other}


def waits(period, tries=0):
    return file(period, heard=False, tries=tries, seconds=None, turns=None)


def failed(period):
    return waits(period, hearing.TRIES)


TALK = [file(0, turn(0, 200, "Good morning. " * 50), turn(210, 220, TEN, "me")),
        file(1, turn(0, 299, "So this is the plan."))]
"""The beginning of a meeting, in which the person has said just enough."""

LAST = file(2)
"""The file that it ends with: five minutes of silence."""

END = T0 + 3 * P


def message(last, first=T0):
    """A message that went up to this moment."""
    return {"first": first, "last": last}


def said(count, side="them", start=10):
    return turn(start, start + 60, " ".join(["word"] * count), side)


class TheRule(unittest.TestCase):
    def due(self, files, open=True, current=False, told=(), after=60):
        return records.due(files, open, current, list(told), files[-1]["start"] + P + after)

    def holds(self, *cases):
        """Each case is what it shows, whether the record is due, and what the rule is given."""
        for why, wanted, files, *given in cases:
            with self.subTest(why):
                self.assertIs(self.due(files, **(given[0] if given else {})), wanted)

    def test_a_record_is_due_when_both_sides_have_been_silent_at_the_end_of_the_sound(self):
        over, rest = {"open": False}, file(3, seconds=270.0)
        self.holds(
            ("the usual end of a call", True, [*TALK, LAST]),
            ("five minutes after the last word of the others", True,
             [*TALK, file(2, turn(0, 270, "That is all.")), rest]),
            ("a little less", False, [*TALK, file(2, turn(0, 270.01, "That is all.")), rest]),
            ("five minutes after the last word of the person", True,
             [*TALK, file(2, turn(0, 100, "That is all."), turn(260, 270, "Yes.", "me")), rest]),
            ("the last of two turns counts, whichever is given first", False,
             [*TALK, file(2, turn(260, 270.01, "Yes.", "me"), turn(0, 100, "That is all.")), rest]),
            ("somebody speaks at the end, and the mark has gone", True,
             [*TALK, file(2, turn(0, 299, "That is all."))], over))

    def test_no_record_is_due_while_the_person_speaks_on_alone(self):
        self.holds(("the others have been silent for ten minutes", False,
                    [*TALK, file(2, turn(0, 1, "Bye.")), file(3, turn(0, 299, TEN, "me"))]))

    def test_the_silence_reaches_back_into_the_file_before_a_short_one(self):
        def short(ends, late=0, seconds=290.0, before=300.0):
            return [*TALK, file(2, turn(0, ends, "That is all."), seconds=before),
                    file(3, seconds=seconds, late=late)]

        self.holds(
            ("ten seconds less than five minutes, and ten before them", True, short(290)),
            ("a little less", False, short(290.01)),
            ("five minutes by itself, and somebody speaks up to its beginning", True,
             short(300, seconds=300.0)),
            ("a little less", False, short(300, seconds=299.99)),
            ("three seconds lie between the two, as between two files of a recorder", True,
             short(287, before=297.0)),
            ("more than that is a stretch that is missing", False, short(200, before=296.9)),
            ("the two share some seconds", True, short(290, late=-15, seconds=305.0)),
            ("over three files", True, [
                *TALK, file(2, turn(0, 280, "That is all."), seconds=280.0),
                file(2, seconds=11.0, late=280), file(2, seconds=289.0, late=291)]),
            ("a little less", False, [
                *TALK, file(2, turn(0, 280, "That is all."), seconds=280.0),
                file(2, seconds=11.0, late=280), file(2, seconds=288.99, late=291)]))

    def test_the_sound_goes_as_far_as_the_furthest_of_the_files(self):
        """A second recorder was started beside the first for a moment."""
        def beside(ends, **more):
            return [*TALK, file(2, turn(0, ends, "That is all."), seconds=570.0), {
                **file(2, seconds=1.0, late=100), **more}]

        self.holds(
            ("five minutes after the last word", True, beside(270)),
            ("a little less", False, beside(270.01)),
            ("the short one has failed", True, beside(270, heard=False, tries=hearing.TRIES,
                                                      turns=None, ended=T0 + 2 * P + 101)))
        self.assertIs(self.due(beside(270), after=24 * HOUR + 170), True)
        self.assertIs(self.due(beside(270), after=24 * HOUR + 171), False)

    def test_a_missing_or_failed_last_file_is_no_silence(self):
        silent = [*TALK, file(2)]
        self.holds(
            ("a silent file", True, silent),
            ("one behind it has failed", False, [*silent, failed(3)]),
            ("and the mark has gone", True, [*silent, failed(3)], {"open": False}),
            ("a failed one lies before less than five silent minutes", False,
             [*TALK, failed(2), file(3, seconds=299.9)]),
            ("a failed one lies before five", True, [*TALK, failed(2), file(3)]),
            ("nothing is there before less than five silent minutes", False,
             [*TALK, file(3, seconds=299.9)]))

    def test_a_meeting_of_which_a_file_is_still_to_be_heard_is_not_due(self):
        for open in (True, False):
            self.holds(
                ("the last one waits", False, [*TALK, LAST, waits(3)], {"open": open}),
                ("one in the middle waits", False, [TALK[0], waits(1), LAST], {"open": open}),
                ("one that failed once is tried again", False,
                 [TALK[0], waits(1, hearing.TRIES - 1), LAST], {"open": open}),
                ("one has failed for good", True, [TALK[0], failed(1), LAST], {"open": open}),
                ("all have failed for good", False, [failed(0), failed(1)], {"open": open}))

    def test_a_video_without_a_word_of_the_person_is_never_handed_out(self):
        def person(text, *later):
            return [file(0, turn(0, 200, "word " * 200), turn(210, 220, text, "me")),
                    file(1, *later), file(2)]

        for open in (True, False):
            self.holds(
                ("a video", False, [file(0, turn(0, 200, "word " * 200)), file(1)],
                 {"open": open}),
                ("ten words", True, person(TEN), {"open": open}),
                ("nine words", False, person(TEN.partition(" ")[2]), {"open": open}),
                ("signs are no words", False,
                 person("One two three four five six seven eight nine ... - ?"), {"open": open}),
                ("five words in each of two files", True,
                 person("One two three four five.",
                        turn(1, 2, "One two three four five.", "me")), {"open": open}),
                ("somebody who writes without spaces", True, person("はい、金曜日に新しい計画を送ります。"),
                 {"open": open}))

    def test_nothing_is_due_of_a_meeting_whose_record_is_there(self):
        self.holds(("a chat has written it", False, [*TALK, LAST], {"current": True}),
                   ("and the mark has gone", False, [*TALK, LAST],
                    {"current": True, "open": False}))

    def test_a_meeting_of_the_day_before_yesterday_is_left_to_the_daily_pass(self):
        """The sound of it ends at the end of its last file, and not with that file's period."""
        short = [TALK[0], file(1, turn(0, 200, "That is all.")), file(2, seconds=200.0)]
        for open in (True, False):
            for told in ((), [message(T0 - 1)]):
                files = [*short[:-1], file(2, said(100), seconds=200.0)] if told else short
                given = {"open": False if told else open, "told": told}
                self.holds(("a day ago", True, files, {**given, "after": 24 * HOUR - 100}),
                           ("a second more", False, files, {**given, "after": 24 * HOUR - 99}))

    def test_the_second_message_waits_for_the_mark_and_a_hundred_words(self):
        """The first went up to the end of the second file."""
        def later(*turns, **more):
            return [*TALK, file(2, *turns), file(3)], {
                "open": False, "told": [message(T0 + P + 299)], **more}

        self.holds(
            ("a hundred words of the others", True, *later(said(100))),
            ("one less", False, *later(said(99))),
            ("in two files", True, [*TALK, file(2, said(50)), file(3, said(50))],
             later()[1]),
            ("the mark is still there", False, *later(said(100), open=True)),
            ("the words are the person's", False, *later(said(200, "me"))),
            ("they were told already", False, [*TALK, file(2, said(100))],
             {"open": False, "told": [message(T0 + 2 * P + 70)]}),
            ("one word less was told", True, [*TALK, file(2, said(1), said(100, start=80))],
             {"open": False, "told": [message(T0 + 2 * P + 70)]}),
            ("the record is there", False, *later(said(100), current=True)),
            ("a file waits", False, [*TALK, file(2, said(100)), waits(3)], later()[1]),
            ("the person hardly spoke", True, [file(1), file(2, said(100))],
             {"open": False, "told": [message(T0 + P + 299)]}))

    def test_a_word_in_the_seconds_that_two_files_share_was_told_with_the_first(self):
        """The message went up to the last word of a file, and the next one had begun by then."""
        files = [*TALK, file(2, turn(0, 5, "word " * 99), said(100), late=-20)]
        self.assertIs(self.due(files, open=False, told=[message(T0 + 2 * P - 1)]), True)
        files = [*TALK, file(2, turn(0, 5, "word " * 99), late=-20)]
        self.assertIs(self.due(files, open=False, told=[message(T0 + 2 * P - 1)]), False)

    def test_there_is_never_a_third_message(self):
        for count in (2, 3):
            self.holds((f"after {count}", False, [*TALK, file(2, said(1000))], {
                "open": False, "told": [message(T0 + number) for number in range(count)]}))


class TheNumbers(unittest.TestCase):
    def test_they_are_those_that_were_decided(self):
        self.assertEqual((records.TOOK_PART, records.SILENCE_SECONDS, records.MORE_WORDS,
                          records.RECENT), (10, 300, 100, 24 * HOUR))
        # A meeting goes on for one period behind the last one in which somebody spoke.
        self.assertLessEqual(records.SILENCE_SECONDS, ring.PERIOD)


class WhereTheWordsLie(unittest.TestCase):
    def test_the_stretch_of_the_words_goes_from_the_first_to_the_last(self):
        """Whoever speaks, and whatever order the turns of a file are in."""
        files = [file(0), file(1, turn(7, 9, "Hello.", "me"), turn(5.004, 6, "Good morning.")),
                 failed(2), file(3, turn(20, 40.127, "Bye."), turn(30, 32, "Bye.", "me")), file(4)]
        self.assertEqual(records.stretch(files), (T0 + P + 5.0, T0 + 3 * P + 40.13))
        self.assertIsNone(records.stretch([file(0), failed(1)]))
        self.assertIsNone(records.stretch([]))


if __name__ == "__main__":
    unittest.main()
