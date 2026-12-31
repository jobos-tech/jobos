"""That a statement goes with the recording in which its words were heard, however much sound the
recordings have (`jobos.server.statements.gone_with`), and that one is known again afterward."""

import unittest

from jobos.server import meetings
from tests.statements_case import T0, Case, P

LENGTHS = (299.3, 300.3, 301.0, 302.2)
"""How many seconds of sound a recording of five minutes has. Real ones had 295.4 to 302.7."""

GOES = 12
"""The recording that is deleted, by its number in the meeting. An hour lies before it."""

LAID_APART = 3
"""An earlier JobOS laid the sound of each recording right behind that of the one before it, unless
it was due more than so many seconds after that."""


def quote(name: str) -> str:
    return f"these are the words {name}"


def statement(name: str) -> dict:
    return {"kind": "fact", "text": name, "quote": quote(name)}


def spoken(seconds: float) -> dict[str, tuple[int, float]]:
    """What is said, by its name: the recording that has it, and the second of its sound."""
    return {"before": (GOES - 1, 150.0), "first": (GOES, 1.0),
            "last": (GOES, seconds - 4.0), "behind": (GOES + 1, 150.0)}


NAMES = tuple(spoken(0.0))


class Hour(Case):
    """A meeting of more than an hour, whose recordings have the same length of sound each. By the
    clock of the computer each of them ended in the second in which the next one began."""

    def setUp(self):
        super().setUp()
        self.now = T0 + 200 * P

    def hour(self, seconds: float, start: int = T0) -> dict:
        self.day(self.client, start, "q" * 12 + "L" * 12 + "q" * 12)
        with self.store.transaction() as db:
            db.execute("UPDATE segments SET ended = start + ?", (P,))
        [identifier] = self.watch.once()["added"]
        self.files = self.recordings(self.store.meeting("acme", identifier))
        self.heard_by_itself(seconds)
        return self.store.meeting("acme", identifier)

    def heard_by_itself(self, seconds: float) -> None:
        """Each of the recordings is heard by itself."""
        for number, file in enumerate(self.files):
            self.hear(file, [(second, 2, "me", quote(name))
                             for name, (its, second) in spoken(seconds).items() if its == number],
                      seconds)

    def hours(self):
        """Such a meeting for each of the lengths, each with nothing of the one before."""
        for number, self.seconds in enumerate(LENGTHS):
            start = T0 + 40 * number * P
            with self.subTest(seconds=self.seconds):
                yield self.hour(self.seconds, start)
            self.delete(start, start + 40 * P)
            self.assertEqual(self.rows(), [])

    def within(self, number: int) -> tuple[int, int]:
        """A second in which only the recording with this number was made."""
        moment = self.files[0]["start"] + number * P + P // 2
        return moment, moment + 1

    def going(self, number: int) -> list[str]:
        """What the owner is told that would go with this recording."""
        return [one["text"] for one in self.plan(*self.within(number))["plan"]["statements"]]

    def without(self, number: int) -> list[str]:
        """The texts that are left once this recording was deleted."""
        self.assertEqual(self.delete(*self.within(number))["recordings"], 1)
        return [row["text"] for row in self.rows()]

    def again(self, name: str) -> dict:
        """The same statement is written once more, from the meeting as it is now. The answer."""
        moment = self.files[GOES]["start"]
        [meeting] = [one for one in self.store.meetings("acme")
                     if one["start"] <= moment < one["end"]]
        [answer] = self.quoted(meeting, statement(name))
        return answer

    def withdrawn(self, meeting: dict, name: str) -> dict:
        [one] = self.stated(meeting, statement(name))
        return self.store.statements.withdraw("acme", one["id"], "command")

    def assertKnown(self, one: dict, answer: dict) -> None:
        self.assertEqual([(key, given["id"], given["withdrawn"]) for key, given in answer.items()],
                         [("there", one["id"], one["withdrawn"])])


class ByRecording(Hour):
    def test_a_statement_goes_with_its_recording_and_those_beside_it_stay(self):
        """From its first second and from its last ones."""
        for meeting in self.hours():
            self.stated(meeting, *map(statement, NAMES))
            self.assertEqual(self.without(GOES), ["before", "behind"])

    def test_one_that_was_withdrawn_stays_so_when_an_earlier_recording_goes(self):
        for meeting in self.hours():
            one = self.withdrawn(meeting, "last")
            self.assertEqual(self.without(5), ["last"])
            self.assertKnown(one, self.again("last"))

    def test_words_behind_the_end_that_the_computer_named_go_as_well(self):
        """Its clock was set back by half a minute while it recorded, so there is as much more sound
        than the time that it names."""
        meeting = self.hour(P + 30.3)
        self.stated(meeting, *map(statement, NAMES))
        self.assertEqual(self.without(GOES), ["before", "behind"])

    def test_a_statement_goes_while_its_recording_waits_to_be_heard_once_more(self):
        """The records do not know how much sound the recording has then. It counts up to its end,
        or as far as it can reach where its computer did not say when it ended."""
        for start, ended in ((T0, f"start + {P}"), (T0 + 40 * P, "NULL")):
            meeting = self.hour(LENGTHS[0], start)
            self.stated(meeting, *map(statement, NAMES))
            with self.store.transaction() as db:
                db.execute(f"UPDATE segments SET ended = {ended}")
            self.store.heard.anew("acme", meeting["id"])
            with self.subTest(ended=ended):
                self.assertEqual(self.without(GOES), ["before", "behind"])
            self.delete(start, start + 40 * P)

    def test_a_recording_counts_whose_sound_reaches_over_the_whole_of_the_next_one(self):
        meeting = self.hour(P + 30.3)
        self.stated(meeting, statement("last"))
        with self.store.transaction() as db:
            db.execute("UPDATE segments SET ended = start + 10 WHERE start = ?",
                       (self.files[GOES + 1]["start"],))
        self.hear(self.files[GOES + 1], (), 10.0)
        begins = self.files[GOES + 1]["start"]
        self.assertEqual(self.delete(begins - 5, begins + 5)["recordings"], 2)
        self.assertEqual(self.rows(), [])


class OverABorder(Case):
    """A sentence goes on over the border of two recordings. Each was heard by itself and has a part
    of it, and the transcript gives the two as one turn (`jobos.server.hearing`)."""

    HALVES = "so we start the pilot", "with the two northern yards"

    def setUp(self):
        super().setUp()
        self.meeting = self.met(said=())
        self.files = self.recordings(self.meeting)[2:4]

    def say(self, seconds: float) -> None:
        """The one recording ends with the first half, and the other begins with the second."""
        (first, second), (one, other) = self.HALVES, self.files
        self.hear(one, [(20, 2, "them", "Good morning."), (seconds - 2.5, 2.3, "me", first)],
                  seconds)
        self.hear(other, [(0.4, 2.1, "me", second), (20, 2, "them", "Very well.")])

    def test_a_quote_from_it_goes_with_either_of_the_two(self):
        """Also one that has the words of one half alone. Nothing tells in which recording a word
        of the turn was heard."""
        for seconds in LENGTHS:
            self.say(seconds)
            turns = self.store.heard.transcript(self.meeting)["turns"]
            self.assertEqual([turn["text"] for turn in turns][1:-1], [" ".join(self.HALVES)])
            given = [{"kind": "fact", "text": f"{number}", "quote": words} for number, words in
                     enumerate((*self.HALVES, "the pilot with the two"))]
            self.stated(self.meeting, *given)
            for file in self.files:
                with self.subTest(seconds=seconds, recording=self.files.index(file)):
                    self.assertEqual(self.going(file), ["0", "1", "2"])
            with self.store.transaction() as db:
                db.execute("DELETE FROM statements")

    def one_after_the_other(self, *order: int) -> None:
        """A quote from both halves goes with the first of the recordings that is deleted, and one
        from the half that is left with the second."""
        self.say(P)
        for quoted, which in ((" ".join(self.HALVES), order[0]), (self.HALVES[order[1]], order[1])):
            [meeting] = self.store.meetings("acme")
            self.stated(meeting, {"kind": "fact", "text": quoted, "quote": quoted})
            begins = self.files[which]["start"]
            self.assertEqual(self.delete(begins + 100, begins + 101)["statements"], 1)
            self.assertEqual(self.rows(), [])

    def test_nothing_of_it_is_left_where_the_first_is_deleted_and_then_the_second(self):
        self.one_after_the_other(0, 1)

    def test_nothing_of_it_is_left_where_the_second_is_deleted_and_then_the_first(self):
        self.one_after_the_other(1, 0)

    def going(self, file: dict) -> list[str]:
        """The texts of the statements that would go with a recording."""
        plan = self.plan(file["start"] + 100, file["start"] + 101)["plan"]
        return sorted(one["text"] for one in plan["statements"])


class BehindTheEnd(Case):
    """Somebody goes on talking in the last seconds of a meeting's last recording, which has more
    sound than its period. The turn begins behind the end of the meeting, and the next meeting of
    the computer begins at that end."""

    ORDER = {"kind": "action", "text": "Order the parts.",
             "quote": "we also have to order the parts"}
    SAYS = "me", "We also have to order the parts."

    def setUp(self):
        super().setUp()
        self.day(self.client, T0, "qqqLLLqqLLLqqq")
        self.watch.once()
        self.first, self.second = sorted(self.store.meetings("acme"),
                                         key=lambda one: one["start"])
        self.assertEqual(self.first["end"], self.second["start"])
        for meeting in (self.first, self.second):
            self.transcript(meeting["id"], [(700, 2, "them", "Good morning.")])
        self.last = self.recordings(self.first)[-1]

    def assertOfTheFirst(self, after: float) -> None:
        """A turn that begins so many seconds `after` the end of the first meeting gives a statement
        of that one, also where the request names its time."""
        first = self.store.meeting("acme", self.first["id"])
        begins = first["end"] + after
        [one] = self.stated(first, {**self.ORDER, "at": begins})
        self.assertEqual((one["meeting"], one["began"], one["source_now"], one["until"]),
                         (first["id"], meetings.told(self.store, first)["began"], "same",
                          begins + 1))
        self.assertTrue(first["end"] - 1 < one["at"] < first["end"])
        self.assertEqual([[of["id"] for of in self.store.statements.listed(
            "acme", meeting=meeting)["statements"]] for meeting in (first, self.second)],
            [[one["id"]], []])
        self.assertEqual(self.quoted(first, self.ORDER), [{"there": one}])
        [answer] = self.quoted(first, {**self.ORDER, "at": begins + 1})
        self.assertEqual(answer["refused"]["error"], "bad_statement")
        self.assertEqual(self.delete(self.last["start"] + 100,
                                     self.last["start"] + 101)["statements"], 1)

    def test_a_statement_from_there_is_of_the_meeting_whose_recording_has_the_words(self):
        self.hear(self.last, [(P + 0.5, 1, *self.SAYS)], P + 2.2)
        self.assertOfTheFirst(0.5)

    def test_so_is_one_from_a_transcript_that_was_made_as_a_whole_and_runs_late(self):
        """By half a minute after an hour."""
        first = self.store.meeting("acme", self.first["id"])
        self.made_whole(first, [(first["end"] - first["start"] + 26, 1, *self.SAYS)])
        self.assertOfTheFirst(26)


class OfATranscriptThatWasMadeAsAWhole(Hour):
    """Its times go by the sound of all recordings laid end to end, so they run late."""

    def hour(self, seconds: float, start: int = T0) -> dict:
        meeting = super().hour(seconds, start)
        laid: list[float] = []
        for number in range(len(self.files)):
            reached = laid[-1] + seconds if laid else 0
            laid.append(number * P if number * P - reached > LAID_APART else reached)
        self.made_whole(meeting, [(laid[its] + second, 2, "me", quote(name))
                                  for name, (its, second) in spoken(seconds).items()])
        return self.store.meeting("acme", meeting["id"])

    def test_a_statement_goes_with_its_recording_and_one_that_was_said_before_stays(self):
        """Nobody can tell whether the words behind were not heard in it too."""
        for meeting in self.hours():
            self.stated(meeting, *map(statement, NAMES))
            self.assertEqual(self.going(GOES), ["first", "last", "behind"])
            self.assertEqual(self.without(GOES), ["before"])

    def test_every_recording_of_the_meeting_up_to_the_quote_takes_it_and_no_other(self):
        meeting = self.hour(LENGTHS[-1])
        self.stated(meeting, *map(statement, NAMES))
        for number, goes in ((-1, ()), (0, NAMES), (GOES - 1, NAMES), (GOES, NAMES[1:]),
                             (GOES + 1, NAMES[2:]), (GOES + 2, ())):
            with self.subTest(number=number):
                self.assertEqual(self.going(number), list(goes))

    def test_one_that_was_withdrawn_is_known_again_once_the_recordings_are_heard_one_by_one(self):
        """The time of its words is another one then, by up to half a minute here."""
        for meeting in self.hours():
            one = self.withdrawn(meeting, "last")
            self.heard_by_itself(self.seconds)
            self.assertKnown(one, self.again("last"))

    def test_the_same_words_in_an_earlier_meeting_are_another_statement(self):
        earlier = self.met(T0 - 20 * P, said=[(700, 2, "me", quote("last"))])
        self.withdrawn(self.hour(LENGTHS[-1]), "last")
        self.stated(earlier, statement("last"))


if __name__ == "__main__":
    unittest.main()
