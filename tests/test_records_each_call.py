"""The end of each call of a meeting makes a record due (`jobos.server.records`), also while the
next call goes on. Calls that follow each other closely are one meeting, and whoever has them all
morning is not to wait until noon for the first record."""

import unittest

from jobos import ring
from jobos.server import records, transcribe
from tests import test_fast_records_due as rule
from tests.care_records_case import P, T0, Case
from tests.test_fast_records_due import TEN, file, message, said, turn, waits
from tests.test_fast_records_next import Handed
from tests.test_fast_words_transcript import BEGAN

NINE = TEN.partition(" ")[2]

FIRST, SECOND = (T0, T0 + P + 200), (T0 + P + 240, T0 + 3 * P + 100)
"""Two calls with forty seconds between them. The first ends in the second file."""

A_CALL = [file(0, turn(0, 200, "Good morning. " * 50), turn(210, 220, TEN, "me")),
          file(1, turn(0, 199, "So this is the plan."))]
"""The first call, in which the person has said just enough."""


class OfTheRule(unittest.TestCase):
    """`records.due` with the calls that a computer had before its last one."""

    holds = rule.TheRule.holds

    def due(self, files, open=True, current=False, told=(), call=SECOND, ended=False,
            before=(FIRST,)):
        return records.due(files, open, current, list(told), files[-1]["start"] + P + 60,
                           {"since": call[0], "ended": call[1] if ended else None}, before)

    def test_the_record_is_due_while_the_next_call_goes_on(self):
        self.holds(
            ("every word of the first is there", True, A_CALL),
            ("and some of the second", True, [*A_CALL, file(2, said(50))]),
            ("a file of the second waits", True, [*A_CALL, waits(2)]),
            ("so does one that begins with the end of the first", True,
             [A_CALL[0], file(1, turn(0, 199, "So."), seconds=200.0),
              file(1, late=200, heard=False, seconds=None, turns=None)]),
            ("one of the second waits, and the meeting is over", False, [*A_CALL, waits(2)],
             {"open": False}),
            ("the one with the end of the first waits", False, [A_CALL[0], waits(1), file(2)]),
            ("one before it waits", False, [waits(0), A_CALL[1], file(2)]),
            ("the sound that was heard does not reach that end", False,
             [A_CALL[0], file(1, turn(0, 199, "So."), seconds=199.0)]),
            ("the record is there", False, A_CALL, {"current": True}),
            ("nobody knows of the first", False, A_CALL, {"before": ()}))
        self.assertIs(records.due([], True, False, [], T0, None, (FIRST,)), False,
                      "its recordings were deleted a moment ago")

    def test_the_person_has_taken_part_in_it(self):
        def spoken(*turns):
            return [file(0, turn(0, 200, "word " * 500)), file(1, *turns), file(2, said(50))]

        self.holds(
            ("ten words", True, spoken(turn(180, 199, TEN, "me"))),
            ("nine", False, spoken(turn(180, 199, NINE, "me"))),
            ("the tenth is of the next call", False,
             spoken(turn(180, 199, NINE, "me"), turn(250, 260, TEN, "me"))))

    def test_the_first_message_has_what_they_said_in_both(self):
        def spoken(first, second):
            return [file(0, turn(0, 9, first, "me")), file(1), file(2),
                    file(3, turn(0, 9, second, "me"))], {"ended": True}

        self.holds(("ten words together", True, *spoken(NINE, "yes")),
                   ("nine", False, *spoken(NINE.partition(" ")[2], "yes")))

    def test_a_second_call_counts_by_what_the_person_said_in_it(self):
        """It is a talk of its own, and no rest of the first."""
        def second(*turns, last=T0 + P + 199):
            return [*A_CALL, file(2), file(3, *turns)], {"ended": True, "told": [message(last)]}

        self.holds(
            ("ten words, and hardly one of the others", True,
             *second(turn(1, 9, TEN, "me"), turn(10, 12, "Fine."))),
            ("nine, and a thousand of the others", False,
             *second(turn(1, 9, NINE, "me"), said(1000))),
            ("the last ones are said when it is over", False, *second(turn(101, 110, TEN, "me"))),
            ("the message about the first had them already", False,
             *second(turn(1, 9, TEN, "me"), last=T0 + 3 * P + 9)),
            ("it had all but the goodbye of the others", True,
             *second(turn(1, 9, TEN, "me"), turn(90, 95, "Bye."), last=T0 + 3 * P + 9)),
            ("it had all but that of the person", True,
             *second(turn(1, 9, TEN, "me"), turn(90, 95, "Bye.", "me"), last=T0 + 3 * P + 9)))

    def test_where_the_person_hardly_spoke_in_it_the_rest_waits_until_the_meeting_is_over(self):
        for open in (True, False):
            self.holds((f"open {open}", not open,
                        [*A_CALL, file(2), file(3, turn(1, 9, NINE, "me"), said(100)), file(4)],
                        {"ended": True, "told": [message(T0 + P + 199)], "open": open}))

    def test_what_follows_a_message_in_the_same_call_counts_by_the_words_of_the_others(self):
        def rest(words):
            return [*A_CALL, file(2), file(3, said(words), turn(80, 90, TEN, "me"))], {
                "ended": True, "told": [message(T0 + P + 199)], "before": (),
                "call": (T0, T0 + 3 * P + 100)}

        self.holds(("a hundred", True, *rest(100)), ("one less", False, *rest(99)))

    def test_a_call_of_less_than_a_minute_is_no_talk_of_its_own(self):
        for seconds, wanted in ((60, True), (59, False)):
            self.holds((f"{seconds} seconds", wanted, [
                *A_CALL, file(2, turn(1, 9, TEN, "me"))], {
                    "call": (T0 + 2 * P, T0 + 2 * P + seconds), "ended": True,
                    "told": [message(T0 + P + 199)]}))


class OfTheServer(Handed):
    """A meeting of six files, in which the computer tells of its calls."""

    def reports(self, first, last, over=True):
        """A call from the beginning of one file until 110 seconds after that of another."""
        until = BEGAN + last * P + 110
        status, _ = self.ask("POST", "/v1/status", self.tokens["laptop"], {
            "call": {"since": BEGAN + first * P, "ended": until if over else None}})
        self.assertEqual(status, 200)

    def setUp(self):
        super().setUp()
        self.goes_on()
        self.reports(0, 1)

    def test_the_first_is_handed_out_as_so_far(self):
        self.say(2, turn(0, 299, "Good morning."))
        self.reports(2, 5, over=False)
        answer = self.next()
        self.assertEqual((answer["meeting"]["id"], answer["again"], answer["call_ended"]),
                         (self.meeting()["id"], None, False))
        self.assertTrue(answer["meeting"]["so_far"])
        self.record(answer["meeting"]["wording"])
        self.assertIsNone(self.given())

    def test_while_the_sound_of_the_next_is_still_made_into_words(self):
        self.reports(2, 5, over=False)
        late = self.deliver(self.client, BEGAN + 5 * P + 100, None, ring.AUDIO)
        self.assertEqual(self.meeting()["state"], "waiting")
        answer = self.next()
        self.assertEqual(answer["meeting"]["id"], self.meeting()["id"])
        self.record(answer["meeting"]["wording"])
        self.assertIsNone(self.given())
        self.keep(self.store.segment(self.client.id, late), [])
        self.assertIsNone(self.given())

    def test_also_where_the_computer_has_fallen_silent_since(self):
        """It went off in the next call, of which nobody knows whether it goes on."""
        self.reports(2, 5, over=False)
        self.now += 181
        answer = self.next()
        self.assertEqual((answer["meeting"]["id"], answer["call_ended"]),
                         (self.meeting()["id"], False))

    def test_the_one_that_goes_on_is_never_taken_for_one_that_has_ended(self):
        """The records have a call up to the last word of it. A computer that is silent has said
        nothing of its end."""
        self.say(0, turn(10, 200, "Good morning. " * 20))
        self.say(3, turn(1, 9, TEN, "me"))
        self.reports(2, 3, over=False)
        with self.store.transaction() as db:
            db.execute("UPDATE calls SET until = ? WHERE since = ?",
                       (BEGAN + 3 * P + 110, BEGAN + 2 * P))
        self.say(5, turn(1, 299, "Hello?"))
        self.assertIsNone(self.given())
        self.now += 181
        self.assertIsNone(self.given())
        self.reports(2, 3)
        self.assertEqual(self.next()["call_ended"], True)

    def test_a_short_one_before_it_makes_nothing_due(self):
        """Somebody rang in the wrong room, and said so."""
        for seconds, wanted in ((59, None), (60, self.meeting()["id"])):
            with self.store.transaction() as db:
                db.execute("UPDATE calls SET until = since + ?", (seconds,))
            self.say(0, turn(1, 9, TEN, "me"))
            self.reports(2, 5, over=False)
            with self.subTest(seconds=seconds):
                self.assertEqual(self.given(), wanted)

    def test_a_call_that_is_no_part_of_the_meeting_makes_nothing_due(self):
        """Neither one before it, nor one behind it."""
        self.say(0, turn(10, 200, "Good morning. " * 20))
        self.say(5, turn(1, 299, "So we go on."), turn(100, 110, TEN, "me"))
        self.reports(-3, -1)
        self.reports(0, 1)
        self.reports(7, 8)
        self.reports(9, 10, over=False)
        self.assertIsNone(self.given())


class AMorning(Case):
    """Calls as a computer records them. Every half minute it is asked what is due, a record is
    written a minute later, and words are there some minutes after their file is closed."""

    TAKES = 120

    def setUp(self):
        super().setUp()
        self.client, self.waiting = self.paired(), []

    def morning(self, *calls, tells=True, one=None):
        """The messages about these calls, each from when to when in seconds from `T0` on. When each
        came, up to when its words go, and what it says of the one before. A computer `tells` of its
        calls, or of `one` that holds them all."""
        closed = [until + 8 for _, until in calls]
        ends = closed[-1] + 5 * P
        borders = sorted({0, *closed, *range(0, ends + 1, P)})
        files, came = list(zip(borders, borders[1:])), []
        writes = None
        for t in range(0, ends + self.TAKES, 30):
            self.now = T0 + t
            told = [one] if one else [(since, until) for since, until in calls if since + 12 <= t]
            if tells and told:
                since, until = told[-1]
                self.service.status(self.client, {"call": {
                    "since": T0 + since, "ended": T0 + until if t >= until + 8 else None}})
            for first, last in [one for one in files if one[1] <= t]:
                self.arrives(first, last, calls)
            files = [one for one in files if one[1] > t]
            self.heard(t)
            self.watch.once()
            if writes and t >= writes[0]:
                self.written("meeting", "The plan", meeting=writes[1]["id"],
                             input=writes[1]["input"], wording=writes[1]["wording"])
                writes = None
            answer = self.store.records.next("acme")
            if meeting := answer["meeting"]:
                came.append((t, round(meeting["last"] - T0), answer["again"] and
                             round(answer["again"] - T0), answer["call_ended"]))
                writes = t + 60, meeting
        return came

    def arrives(self, first, last, calls):
        """The file from one second to another is on the server. The far side of a call is loud."""
        name = self.deliver(self.client, T0 + first, T0 + last, ring.AUDIO)
        file = self.store.segment(self.client.id, name)
        loud = sum(max(0, min(last, until) - max(first, since)) for since, until in calls) // 2
        self.store.note_sound(self.client.id, "acme", name, file["start"], file["sha256"], {
            "far": 6_500 * loud + 150 * (last - first - loud), "near": 45_000,
            "seconds": float(last - first), "loud": loud})
        self.waiting.append((last + self.TAKES, file, [
            turn(at - first, at - first + 20, words, side)
            for since, until in calls for at in range(since, until - 40, 60)
            for side, words, at in (("them", "one two three four five", at),
                                    ("me", "six seven eight nine ten", at + 20))
            if first <= at < last]))

    def heard(self, t):
        for _, file, turns in [one for one in self.waiting if one[0] <= t]:
            self.assertTrue(self.store.heard.write(file, {
                "turns": turns, "seconds": float(file["ended"] - file["start"]),
                "engine": "command", "model": None, "language": "en"}))
        self.waiting = [one for one in self.waiting if one[0] > t]

    def test_of_two_calls_that_touch_each_has_its_message(self):
        """Thirteen minutes each, and forty seconds between them."""
        first, second = (60, 840), (880, 1660)
        [one, other] = self.morning(first, second)
        self.assertLess(one[0], second[1], "while the second goes on")
        self.assertLessEqual(one[0], first[1] + 8 + self.TAKES + 30)
        self.assertEqual((one[2], one[3]), (None, False))
        self.assertLessEqual(other[0], second[1] + 8 + self.TAKES + 30)
        self.assertEqual((other[2], other[3]), (one[1], True))
        [meeting] = self.store.meetings("acme", open=True)
        [mark] = self.store.notes.marked("acme", [{
            "id": meeting["id"], "input": meeting["sound"], "so_far": bool(meeting["open"])}])
        self.assertEqual(mark["record"], "current")

    def test_of_three_that_touch_each_has_one(self):
        calls = (60, 840), (880, 1660), (1700, 2480)
        came = self.morning(*calls)
        self.assertEqual(len(came), 3)
        for (at, *_), (_, until) in zip(came, calls):
            self.assertLessEqual(at, until + 8 + self.TAKES + 30)
        self.assertEqual([over for *_, over in came], [False, False, True])

    def test_of_a_call_that_is_over_before_the_words_of_the_first_are_there(self):
        self.TAKES = 240
        first, second = (60, 840), (880, 990)
        came = self.morning(first, second)
        self.assertEqual([over for *_, over in came], [False, True])
        self.assertGreater(came[0][0], second[1])

    def test_one_message_has_both_where_the_words_of_both_are_there(self):
        """Nobody asked meanwhile."""
        def asks_late(job, ask=self.store.records.next):
            return ask(job) if self.now >= T0 + 1300 else {"meeting": None}

        self.store.records.next = asks_late
        self.assertEqual([one[2:] for one in self.morning((60, 840), (880, 990))], [(None, True)])

    def test_without_a_word_of_the_calls_nothing_comes_before_the_meeting_is_over(self):
        [one] = self.morning((60, 840), (880, 1660), tells=False)
        self.assertGreaterEqual(one[0], 1660 + records.SILENCE_SECONDS)

    def test_nor_in_a_voice_channel_in_which_somebody_stays_all_day(self):
        [one] = self.morning((60, 840), (880, 1660), one=(10, 10 ** 6))
        self.assertGreaterEqual(one[0], 1660 + 2 * P)


if __name__ == "__main__":
    unittest.main()
