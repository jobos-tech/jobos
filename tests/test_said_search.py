"""Finding what was said in the meetings of a job (`jobos.server.said_search`): what a place is,
which of its turns are given, in which order the places come, and what is said to be missing."""

import contextlib
import json
import math
import random
import threading
import unittest
from unittest import mock

from jobos import files, ring
from jobos.server import engines, notes, said_search, transcribe
from jobos.server.text_search import WORDS, TextError
from tests.said_case import HOUR, SETTLED, SaidCase, turn
from tests.text_search_case import T0

DAY = 24 * HOUR


class WhatIsFound(SaidCase):
    def test_a_place_has_its_ends_its_meeting_and_its_turns(self):
        meeting = self.meeting(T0, (5.2, "them", "The budget has to be with me by Friday.", 5.8),
                               (12, "me", "Good."), (30.5, "me", "Then the budget is done.", 2.25))
        self.assertEqual(self.search("budget"), {
            "places": [{
                "client": self.studio.id, "meeting": meeting,
                "from": T0 + 5.2, "to": T0 + 32.75, "at": T0 + 5.2,
                "turns": [turn(T0 + 5.2, "them", "The budget has to be with me by Friday.", 5.8),
                          turn(T0 + 30.5, "me", "Then the budget is done.", 2.25)],
                "more_turns": 0, "left_out": 0, "then": [turn(T0 + 12, "me", "Good.")],
                "then_missing": None}],
            "next": None,
            "missing": {"meetings": 1, "without": 0, "in_part": 0, "open": 0, "open_until": [],
                        "sentence": engines.choose({})[1]}})

    def test_a_turn_is_given_with_the_four_keys_that_it_has_today(self):
        meeting = self.meeting(T0)
        self.write(meeting, turns=[{**turn(T0, "me", "One."), "sure": 0.7}])
        self.assertEqual(self.search("one")["places"][0]["turns"], [turn(T0, "me", "One.")])

    def test_a_word_is_found_inside_of_a_longer_one_and_whatever_its_case(self):
        self.meeting(T0, (0, "them", "The BUDGETS are done."))
        for question in ("budget", "Budget", "udge", "BUDGETS", "  done.  the "):
            with self.subTest(question=question):
                self.assertEqual(self.said(question), [["The BUDGETS are done."]])
        for question in ("budgeted", "budget x", "arc"):
            with self.subTest(question=question):
                self.assertEqual(self.said(question), [])

    def test_an_accent_is_one_character_or_two(self):
        texts = ["The caf\u00e9.", "The cafe\u0301.", "The CAFE\u0301.", "The CAF\u00c9."]
        for hour, text in enumerate(texts):
            self.meeting(T0 + 2 * hour * HOUR, (0, "me", text))
        for question in ("caf\u00e9", "cafe\u0301", "CAF\u00c9", "\u00e9"):
            with self.subTest(question=ascii(question)):
                self.assertEqual(self.said(question), [[text] for text in reversed(texts)])
        self.assertEqual(self.said("cafe"), [], "a letter without its accent is another one")

    def test_words_that_the_two_sides_say_one_after_the_other_are_found_together(self):
        self.meeting(T0, (0, "them", "Is the budget done?"), (44, "me", "It went out on Friday."))
        self.assertEqual(self.said("budget friday"),
                         [["Is the budget done?", "It went out on Friday."]])

    def test_words_that_are_said_seventy_seconds_apart_are_not(self):
        self.meeting(T0, (0, "them", "Is the budget done?"), (74, "me", "It went out on Friday."))
        self.assertEqual(self.said("budget friday"), [])
        self.assertEqual([len(self.said(word)) for word in ("budget", "friday")], [1, 1])

    def test_a_minute_from_the_end_of_the_one_to_the_beginning_of_the_other_is_together(self):
        """Whatever the hundredths of the two are, which a number of this size does not hold
        exactly."""
        for part in range(100):
            start = T0 + 2 * part * HOUR
            self.meeting(start, (part / 100, "them", "One.", 3.3),
                         (part / 100 + 63.3, "me", "Two."), lasts=HOUR)
        self.assertEqual(len(self.said("one two", limit=100)), 100)
        self.meeting(T0 - DAY, (0, "them", "Three.", 3.3), (63.31, "me", "Four."))
        self.assertEqual(self.said("three four"), [])

    def test_only_the_turns_with_a_word_say_how_far_apart_they_are(self):
        self.meeting(T0, (0, "them", "One."), (30, "me", "And so on."), (65, "them", "Two."))
        self.assertEqual(self.said("one two"), [])

    def test_a_turn_that_goes_on_under_the_next_one_holds_them_together(self):
        """Both sides can talk at once, and the one that began first can end last."""
        self.meeting(T0, (0, "them", "One, and all of that.", 100), (10, "me", "One.", 2),
                     (150, "me", "Two."), (300, "them", "One.", 100), (310, "me", "One.", 2))
        [later, place] = self.places("one")
        self.assertEqual((later["from"] - T0, later["to"] - T0), (300, 400))
        self.assertEqual((place["from"] - T0, place["to"] - T0), (0, 100))
        self.assertEqual(self.said("one two"), [["One, and all of that.", "One.", "Two."]])

    def test_a_word_that_is_said_all_over_an_hour_is_one_place_or_several(self):
        self.meeting(T0, *((50 * number, "me", f"Budget {number}.") for number in range(72)))
        [place] = self.places("budget")
        self.assertEqual((place["from"], place["to"]), (T0, T0 + 71 * 50 + 4))
        self.assertEqual((len(place["turns"]), place["more_turns"]), (3, 69))
        self.meeting(T0 + DAY, *((70 * number, "me", f"Forecast {number}.")
                                 for number in range(50)))
        self.assertEqual(self.said("forecast", limit=100),
                         [[f"Forecast {number}."] for number in reversed(range(50))])

    def test_two_meetings_are_never_one_place(self):
        self.meeting(T0, (HOUR - 6, "them", "One."))
        self.meeting(T0 + HOUR, (0, "me", "Two."))
        self.assertEqual(self.said("one two"), [])

    def test_the_question_is_cut_at_its_blanks_and_has_a_word_at_least(self):
        self.meeting(T0, (0, "them", "One and two."))
        self.assertEqual(self.said("\ttwo\n one  "), [["One and two."]])
        self.assertEqual(self.said(" ".join(["one"] * WORDS)), [["One and two."]])
        for question in ("", " \t\n", " ".join(["one"] * (WORDS + 1))):
            with self.subTest(question=question[:9]), self.assertRaises(TextError) as refused:
                self.search(question)
            self.assertEqual(refused.exception.code, "bad_query")


class TheTurnsThatAreGiven(SaidCase):
    def given(self, question: str, *said: str) -> tuple[list[str], int]:
        """Which of these turns are given, ten seconds apart, and how many others there are."""
        self.studio = self.paired(f"computer {len(self.store.clients())}")
        self.meeting(T0, *((10 * number, "me", text) for number, text in enumerate(said)))
        [place] = self.places(question, clients=[self.studio.id])
        self.assertEqual(place["at"], place["turns"][0]["start"])
        return [turn["text"] for turn in place["turns"]], place["more_turns"]

    def test_those_that_bring_a_word_come_before_the_earliest_of_the_others(self):
        for question, said, given, more in (
                ("one", "one a, one b, one c, one d", "one a, one b, one c", 1),
                ("one two", "one a, one b, one c, two d", "one a, one b, two d", 1),
                ("one two", "one a, one b, one two c, two d", "one a, one b, one two c", 1),
                ("one two", "one two a, one b, two c, one d", "one two a, one b, two c", 1),
                ("one two six", "one a, one b, two c, one d, six e", "one a, two c, six e", 2),
                ("one two six", "one a, one b, one c, two d, two e, six f", "one a, two d, six f",
                 3),
                ("one two", "one a, two b", "one a, two b", 0),
                ("one two six", "one two a, one b, one c, six d", "one two a, one b, six d", 1)):
            with self.subTest(question=question, said=said):
                self.assertEqual(self.given(question, *said.split(", ")), (given.split(", "), more))

    def test_of_more_than_three_that_bring_a_word_the_first_three_are_given(self):
        self.assertEqual(self.given("a1 b2 c3 d4 e5", "a1", "b2", "a1 b2", "c3", "d4", "e5"),
                         (["a1", "b2", "c3"], 3))

    def test_a_turn_without_a_word_is_neither_given_nor_counted(self):
        self.assertEqual(self.given("one", "one a", "other", "one b", "other"),
                         (["one a", "one b"], 0))


class WhatWasSaidNext(SaidCase):
    """Beside its turns a place has the two that came next after each of them. A question has its
    answer there, which need not have a word of the search."""

    ASKED = "How many copies do we order?"

    def then(self, question: str = "copies", **more) -> list[str]:
        """What follows at the newest place."""
        place = self.places(question, **more)[0]
        self.assertIsNone(place["then_missing"])
        return [one["text"] for one in place["then"]]

    def test_what_was_settled_between_two_of_the_turns_is_there(self):
        """The turns after the last one alone say nothing of it, however many they are."""
        self.meeting(T0, *SETTLED)
        [place] = self.places("boiler plumber")
        self.assertEqual(
            [[one["text"] for one in place[key]] for key in ("turns", "then")],
            [[SETTLED[number][2] for number in numbers] for numbers in ((0, 1, 6), (2, 3, 7, 8))])
        self.assertEqual((place["more_turns"], place["left_out"]), (0, 2))

    def test_the_two_turns_after_one_stand_beside_it_as_the_turns_do(self):
        meeting = self.meeting(T0)
        said = [turn(T0, "them", self.ASKED), turn(T0 + 5, "me", "Last year it was a thousand."),
                turn(T0 + 10.5, "them", "Then half of it is enough.", 2.25),
                turn(T0 + 14, "me", "Agreed.")]
        self.write(meeting, turns=[{**one, "sure": 0.7} for one in said])
        [place] = self.places("copies")
        self.assertEqual((place["turns"], place["then"]), (said[:1], said[1:3]))
        self.assertEqual((place["to"], place["more_turns"], place["left_out"]), (T0 + 4, 0, 0))

    def test_each_turn_is_there_once_and_those_between_that_are_not_are_counted(self):
        """Of more than three turns with a word the later ones are not given, and can be what came
        next or be left out. What lies before the first turn or after the last is not counted."""
        for said, turns, then, more, out in (
                ("x 1a b 1c 1d 1e f g", "1a 1c 1d", "b 1e f", 1, 0),
                ("x 1a 1b 1c d e f", "1a 1b 1c", "d e", 0, 0),
                ("x 1a b c 1d e f g 1h i j k", "1a 1d 1h", "b c e f i j", 0, 1),
                ("x 1a b c d 1e f g h 1i j k l", "1a 1e 1i", "b c f g j k", 0, 2),
                ("x 1a 1b 1c 1d 1e 1f 2g h i j", "1a 1b 2g", "1c 1d h i", 4, 2)):
            with self.subTest(said=said):
                self.studio = self.paired(f"computer {said}")
                self.meeting(T0, *((6 * number, "me", text)
                                   for number, text in enumerate(said.split())))
                [place] = self.places("1 2" if "2" in said else "1", clients=[self.studio.id])
                self.assertEqual([" ".join(one["text"] for one in place[key])
                                  for key in ("turns", "then")], [turns, then])
                self.assertEqual((place["more_turns"], place["left_out"]), (more, out))

    def test_a_minute_in_which_nobody_speaks_ends_them(self):
        """It counts from the end of what was said before, whichever turn that was."""
        for at, second, then in (
                ((64, 4), (70, 4), ["First.", "Second."]), ((64.01, 4), (70, 4), []),
                ((64, 4), (128, 4), ["First.", "Second."]), ((64, 4), (128.01, 4), ["First."]),
                # The first one goes on under the second and ends after it.
                ((10, 60), (12, 1), ["First.", "Second."])):
            with self.subTest(at=at, second=second):
                self.studio = self.paired(f"computer {at} {second}")
                self.meeting(T0, (0, "them", self.ASKED), (at[0], "me", "First.", at[1]),
                             (second[0], "them", "Second.", second[1]))
                self.assertEqual(self.then(clients=[self.studio.id]), then)
        self.studio = self.paired("the last computer")
        self.meeting(T0, (0, "them", self.ASKED, 100), (6, "me", "Two hundred.", 1),
                     (160, "me", "And no more."))
        self.assertEqual(self.then(clients=[self.studio.id]), ["Two hundred.", "And no more."])

    def test_they_are_there_also_where_they_lie_behind_the_end_of_the_search(self):
        """A question that was asked in the stretch is not without an answer for that."""
        self.meeting(T0, (0, "them", self.ASKED), (6, "me", "A hundred."), (12, "them", "Good."))
        self.assertEqual(self.then(end=T0 + 5), ["A hundred.", "Good."])
        self.assertEqual(self.then(start=T0 - 5, end=T0 + 8), ["A hundred.", "Good."])

    def test_what_another_meeting_begins_with_is_not_among_them(self):
        self.meeting(T0, (HOUR - 6, "them", self.ASKED))
        self.meeting(T0 + HOUR, (1, "me", "Good morning."))
        self.assertEqual(self.then(), [])

    def test_a_turn_with_a_time_that_is_no_moment_ends_them_and_costs_nothing(self):
        for wrong in ({"start": math.nan}, {"start": -math.inf}, {"start": math.inf},
                      {"end": math.nan}, {"end": math.inf}):
            with self.subTest(wrong=wrong):
                self.studio = self.paired(f"computer {wrong}")
                meeting = self.meeting(T0)
                self.write(meeting, turns=[turn(T0, "them", self.ASKED), turn(T0 + 5, "me", "No."),
                                           {**turn(T0 + 9, "me", "Yes."), **wrong}])
                self.assertEqual(self.then(clients=[self.studio.id]), ["No."])


class TheStretchAndTheComputers(SaidCase):
    def test_only_what_was_said_in_the_stretch_counts(self):
        """A turn counts that has a moment of it, and it is given whole."""
        self.meeting(T0, (0, "them", "One a."), (20, "me", "One b."), (40, "them", "Two c."))
        both = [["One a.", "One b."]]
        for start, end, question, said in (
                (None, None, "one", both),
                (T0 + 4, None, "one", [["One b."]]), (T0 + 3.99, None, "one", both),
                (None, T0 + 20, "one", [["One a."]]), (None, T0 + 20.01, "one", both),
                (T0 + 21, T0 + 22, "one", [["One b."]]), (T0 + 24, T0 + 40, "one", []),
                (None, T0 + 30, "one two", []), (T0 + 10, None, "one two", [["One b.", "Two c."]])):
            with self.subTest(start=start, end=end, question=question):
                self.assertEqual(self.said(question, start=start, end=end), said)
        [place] = self.places("one", start=T0 + 22, end=T0 + 23)
        self.assertEqual((place["from"], place["to"]), (T0 + 20, T0 + 24))

    def test_the_meetings_of_a_stretch_are_those_with_a_moment_of_it(self):
        self.meeting(T0, lasts=2 * DAY, state="waiting")
        self.meeting(T0 + 3 * DAY, state="waiting")
        for start, end, meetings in (
                (None, None, 2), (T0 + DAY, None, 2), (T0 + DAY, T0 + DAY + 60, 1),
                (T0 + 2 * DAY, None, 1), (T0 + 2 * DAY - 1, None, 2), (None, T0, 0),
                (None, T0 + 1, 1), (T0 + 3 * DAY + HOUR, None, 0)):
            with self.subTest(start=start, end=end):
                self.assertEqual(self.missing(start=start, end=end), (meetings, meetings))

    def test_only_the_computers_that_are_asked_for_count(self):
        laptop = self.paired("laptop")
        self.meeting(T0, (0, "them", "One a."))
        self.meeting(T0, (0, "them", "One b."), client=laptop)
        self.meeting(T0 + DAY, client=laptop, state="waiting")
        for clients, said, missing in (
                (None, 2, (3, 1)), ([], 0, (0, 0)), ([self.studio.id], 1, (1, 0)),
                ([laptop.id], 1, (2, 1)), ([laptop.id, self.studio.id], 2, (3, 1)),
                (["c_000000000000"], 0, (0, 0))):
            with self.subTest(clients=clients):
                self.assertEqual(len(self.said("one", clients=clients)), said)
                self.assertEqual(self.missing(clients=clients), missing)

    def test_nothing_of_another_job_is_found(self):
        self.store.add_job("globex")
        self.meeting(T0, (0, "them", "One a."))
        answer = said_search.search(self.store, self.data, "globex", {}, "one")
        self.assertEqual((answer["places"], answer["missing"]["meetings"]), ([], 0))


class Pages(SaidCase):
    def pages(self, question: str, limit: int, between=None, **more) -> list[list[dict]]:
        """Every answer to a question, one after the other. `between` is called before each one but
        the first."""
        pages, words = [], [None]
        while not pages or words[-1] is not None:
            if pages and between is not None:
                between()
            answer = self.search(question, limit=limit, after=words[-1], **more)
            pages.append(answer["places"])
            self.assertNotIn(answer["next"], words[1:], "the answers come to no end")
            words.append(answer["next"])
        return pages


class TheOrder(Pages):
    def test_the_newest_place_comes_first_within_a_meeting_and_among_them(self):
        for number in (2, 0, 3, 1):
            self.meeting(T0 + 2 * number * HOUR, (0, "me", f"One {number}a."),
                         (900, "me", f"One {number}b."))
        self.assertEqual(self.said("one"), [[f"One {number}{part}."] for number in (3, 2, 1, 0)
                                            for part in "ba"])

    def test_the_places_of_two_computers_that_were_in_meetings_at_once_go_by_their_beginning(self):
        """The one meeting goes on around the other, so neither has all of its places first."""
        laptop = self.paired("laptop")
        self.meeting(T0, *((600 * number, "me", f"One long {number}.") for number in range(18)),
                     lasts=3 * HOUR)
        self.meeting(T0 + HOUR, *((600 * number + 300, "me", f"One short {number}.")
                                  for number in range(6)), client=laptop)
        every = self.places("one", limit=100)
        self.assertEqual(len(every), 24)
        begun = [place["from"] for place in every]
        self.assertEqual(begun, sorted(begun, reverse=True))
        for limit in (1, 4, 23, 24):
            with self.subTest(limit=limit):
                self.assertEqual([place for page in self.pages("one", limit) for place in page],
                                 every)

    def test_of_two_places_that_begin_at_once_the_smaller_identifier_comes_first(self):
        """Also where an answer ends between the two."""
        self.studio = self.paired("studio", identifier="c_bbbbbbbbbbbb")
        laptop = self.paired("laptop", identifier="c_aaaaaaaaaaaa")
        for client in (self.studio, laptop):
            self.meeting(T0, *((120 * number, "me", "One.") for number in range(5)), client=client)
        for limit in (1, 2, 3, 100):
            with self.subTest(limit=limit):
                every = [place for page in self.pages("one", limit) for place in page]
                self.assertEqual([(place["from"] - T0, place["client"]) for place in every],
                                 [(120 * number, client.id) for number in reversed(range(5))
                                  for client in (laptop, self.studio)])

    def test_two_meetings_of_one_computer_can_hold_the_same_moment(self):
        """The sound of a meeting can go on a little after its end, and the next one begins there.
        So what was said at that moment can be in the transcripts of both."""
        self.meeting(T0, (HOUR + 3, "me", "One a."))
        self.meeting(T0 + HOUR, (3, "me", "One b."))
        for limit in (1, 2):
            with self.subTest(limit=limit):
                found = [place["turns"][0]["text"] for page in self.pages("one", limit)
                         for place in page]
                self.assertEqual(sorted(found), ["One a.", "One b."])

    def test_what_was_said_after_the_end_of_a_meeting_has_its_place_in_the_order(self):
        """A long meeting ends before a short one whose words are older than its last ones."""
        laptop = self.paired("laptop")
        self.meeting(T0, (6 * HOUR + 600, "me", "One late."), lasts=6 * HOUR)
        self.meeting(T0 + 6 * HOUR - 60, (120, "me", "One early."), client=laptop)
        for limit in (1, 2):
            with self.subTest(limit=limit):
                self.assertEqual([place["turns"][0]["text"] for page in self.pages("one", limit)
                                  for place in page], ["One late.", "One early."])

    def test_the_latest_moment_that_the_sound_of_a_meeting_can_have_counts_as_well(self):
        """No sound is twice as long as its meeting. What is said at that very moment still stands
        before what another computer has of the same moment."""
        self.studio = self.paired("studio", identifier="c_bbbbbbbbbbbb")
        laptop = self.paired("laptop", identifier="c_aaaaaaaaaaaa")
        self.meeting(T0, (2 * HOUR, "me", "One of the laptop."), client=laptop)
        self.meeting(T0 + HOUR, (HOUR, "me", "One of the studio."))
        self.assertEqual(self.said("one"), [["One of the laptop."], ["One of the studio."]])


class GoingOn(Pages):
    def setUp(self):
        super().setUp()
        for day in range(9):
            self.meeting(T0 + day * DAY, *((300 * number, "me", f"One {day}.{number}.")
                                           for number in range(5)))
        self.whole = self.places("one", limit=100)

    def test_twenty_places_are_given_unless_the_question_says_another_number(self):
        answer = self.search("one")
        self.assertEqual(answer["places"], self.whole[:20])
        self.assertEqual(len(self.whole), 45)
        self.assertIsNone(self.search("one", limit=45)["next"])
        self.assertIsNotNone(self.search("one", limit=44)["next"])

    def test_all_answers_together_are_the_whole_list(self):
        for limit in (1, 7, 15, 44, 45, 46):
            with self.subTest(limit=limit):
                pages = self.pages("one", limit)
                self.assertEqual([place for page in pages for place in page], self.whole)
                self.assertEqual({len(page) for page in pages[:-1]} - {limit}, set())
                self.assertTrue(pages[-1])

    def test_what_is_said_in_the_stretch_alone_is_gone_through_in_the_same_way(self):
        asked = {"start": T0 + DAY, "end": T0 + 3 * DAY + 700, "clients": [self.studio.id]}
        self.assertEqual([place for page in self.pages("one", 4, **asked) for place in page],
                         self.whole[25 + 2:40])

    def test_a_transcript_that_arrives_between_two_answers_changes_nothing_of_the_others(self):
        """Its own places are given where they are older than the last one that was."""
        laptop = self.paired("laptop")
        waiting = [self.meeting(T0 + day * DAY + 100, client=laptop, state="waiting")
                   for day in range(9)]
        arriving = iter(waiting)

        def arrives() -> None:
            meeting = next(arriving, None)
            if meeting:
                self.write(meeting, (0, "them", "One more."), (450, "me", "One more."))
                self.store.mark_meeting("acme", meeting, "ready")

        found = [place for page in self.pages("one", 4, between=arrives) for place in page]
        self.assertEqual([place for place in found if place["client"] == self.studio.id],
                         self.whole)
        begun = [(place["from"], place["client"], place["meeting"]) for place in found]
        self.assertEqual(len(set(begun)), len(begun), "a place is given twice")
        self.assertEqual([one[0] for one in begun], sorted((one[0] for one in begun), reverse=True))
        arrived = [place["meeting"] for place in found if place["client"] == laptop.id]
        self.assertTrue(arrived, "nothing that arrived was still to come")
        self.assertLess(set(arrived), set(waiting))

    def test_the_word_to_go_on_with_takes_no_place_from_another_question(self):
        """It names a moment, and whoever has another question goes on from there with it."""
        after = self.search("one", limit=7)["next"]
        self.assertEqual(self.places("one", after=after, limit=100), self.whole[7:])
        self.assertEqual(self.places("7.", after=after, limit=100), [
            place for place in self.whole[7:] if "7." in place["turns"][0]["text"]])

    def test_a_word_of_another_form_is_refused(self):
        client, meeting = self.studio.id, self.whole[0]["meeting"]
        good = f"{T0 + DAY}000:{client}:{meeting}"
        self.assertEqual(self.search("one", after=good)["places"][0]["from"], T0 + 1200)
        for after in ("", "next", client, f"{T0}000", f"{T0}000:{client}", f"{good}\n", f" {good}",
                      f"{good},{good}", f"-{good}", f"{T0}.5:{client}:{meeting}",
                      f"{'9' * 16}:{client}:{meeting}", f"{T0}000:{client.upper()}:{meeting}",
                      f"{T0}000:{client}:{meeting.lower()}", f"{T0}000:{client}:../{meeting}",
                      f"\u0661:{client}:{meeting}", f"{client}:{T0}000"):
            with self.subTest(after=ascii(after)), self.assertRaises(TextError) as refused:
                self.search("one", after=after)
            self.assertEqual(refused.exception.code, "bad_query")


class WhatIsMissing(SaidCase):
    def test_a_meeting_that_waits_and_one_that_failed_have_no_transcript(self):
        self.meeting(T0, (0, "me", "One."))
        self.meeting(T0 + DAY, state="waiting")
        self.meeting(T0 + 2 * DAY, state="running")
        failed = self.meeting(T0 + 3 * DAY, state="failed", reason="The sound could not be read.")
        self.assertEqual(self.missing("one"), (4, 3))
        # The transcript of a meeting that is made anew stays until the new one is there.
        self.write(failed, (0, "me", "One of before."))
        self.assertEqual(self.said("one"), [["One."]])
        self.assertEqual(self.missing("one"), (4, 3))

    def test_a_meeting_without_a_transcript_counts_also_where_the_answer_ends_before_it(self):
        self.meeting(T0, state="waiting")
        for day in range(1, 5):
            self.meeting(T0 + day * DAY, (0, "me", "One."))
        self.assertEqual(self.missing("one", limit=1), (5, 1))

    def test_a_transcript_of_other_sound_is_none(self):
        """Whether the word that is asked for stands in it or not."""
        meeting = self.meeting(T0, (0, "me", "One."))
        self.write(meeting, (0, "me", "One."), input="0" * 64)
        self.assertEqual(self.said("one"), [])
        self.assertEqual((self.missing("one"), self.missing("two")), ((1, 1), (1, 1)))

    def test_a_meeting_whose_sound_changed_waits(self):
        self.meeting(T0, (0, "me", "One."))
        self.store.set_meetings("acme", self.studio.id, 0, [
            {"start": T0, "end": T0 + HOUR, "sound": "f" * 64}])
        self.assertEqual((self.said("one"), self.missing("one")), ([], (1, 1)))

    def test_a_meeting_in_which_nothing_was_made_out_has_a_transcript(self):
        self.meeting(T0)
        self.write(self.meeting(T0 + DAY), turns=None)
        # The JSON of a file is read for the second word, which stands in it as a key.
        for word in ("one", "turns"):
            self.assertEqual((self.said(word), self.missing(word)), ([], (2, 0)))

    def test_a_damaged_file_costs_its_own_meeting_alone(self):
        self.meeting(T0, (0, "me", "One."))
        meeting = self.meeting(T0 + DAY, (0, "me", "One."), (9, "me", "One more."))
        path = self.path(meeting)
        whole = files.patiently(path.read_bytes)
        document = json.loads(whole)
        for name, damaged in (
                ("empty", b""), ("zeros", bytes(len(whole))), ("no JSON", b"One.\n}\n"),
                ("cut", whole[:-40]), ("cut by its last line", whole[:-2]),
                ("no text", b'{"one": "\xff"}\n'), ("a list", b"[]\n"), ("nothing", b"null\n"),
                *((name, json.dumps({**document, "turns": turns}).encode()) for name, turns in (
                    ("a turn without a text", [{"start": T0, "end": T0 + 1, "side": "me"}]),
                    ("a turn that is none", ["One."]), ("turns that are no list", 7),
                    ("a moment that is none", [turn(T0, "me", "One.") | {"start": "10:14"}]),
                    ("a moment that is no number", [turn(T0, "me", "One.") | {"start": math.nan}]),
                    ("an end that is no number", [turn(T0, "me", "One.") | {"end": math.nan}]),
                    ("a moment before all time", [turn(T0, "me", "One.") | {"start": -math.inf}]),
                    ("an end after all time", [turn(T0, "me", "One.") | {"end": math.inf}]),
                    ("a moment of 400 digits", [turn(10 ** 400, "me", "One.")]),
                    ("words that are none", [turn(T0, "me", "One.") | {"text": None}])))):
            path.write_bytes(damaged)
            with self.subTest(name):
                self.assertEqual(self.said("one"), [["One."]])
                self.assertEqual(self.missing("one"), (2, 1))
                if not damaged.startswith(b"{"):
                    self.assertEqual(self.missing("two"), (2, 1), "also of a word it has nowhere")
        path.unlink()
        self.assertEqual((self.missing("one"), self.missing("two")), ((2, 1), (2, 1)))

    def test_a_turn_that_ends_before_it_begins_costs_nothing(self):
        """JobOS writes none, and somebody who changes a file by hand can."""
        self.meeting(T0, (0, "me", "One."))
        self.write(self.meeting(T0 + DAY), (0, "me", "One a.", -500), (0, "me", "One b.", -500))
        self.assertEqual(self.said("one"), [["One a.", "One b."], ["One."]])

    def test_a_file_that_the_system_refuses_costs_its_own_meeting_alone(self):
        self.meeting(T0, (0, "me", "One."))
        refused = self.path(self.meeting(T0 + DAY, (0, "me", "One.")))
        read = type(refused).read_bytes

        def reading(path):
            if path == refused:
                raise OSError(5, "Input/output error", str(path))
            return read(path)

        with mock.patch.object(type(refused), "read_bytes", reading):
            self.assertEqual((self.said("one"), self.missing("one")), ([["One."]], (2, 1)))

    def test_a_meeting_that_may_still_be_going_on_counts_by_itself(self):
        """It is no meeting of the search, whose words are not searched before it is over. The end
        that the records have for it lies ahead."""
        self.meeting(T0, (0, "me", "One."))
        laptop = self.paired("laptop")
        self.store.set_meetings("acme", laptop.id, T0 + DAY, [
            {"start": T0 + DAY, "end": T0 + DAY + HOUR, "sound": "0" * 64, "open": True}])
        for more, missing in (
                ({}, (1, 1)), ({"clients": [laptop.id]}, (0, 1)),
                ({"clients": [self.studio.id]}, (1, 0)), ({"start": T0 + DAY + 60}, (0, 1)),
                ({"start": T0 + DAY + HOUR}, (0, 0)), ({"end": T0 + DAY + 1}, (1, 1)),
                ({"end": T0 + DAY}, (1, 0))):
            with self.subTest(**more):
                found = self.search("one", **more)["missing"]
                self.assertEqual((found["meetings"], found["open"]), missing)

    def test_the_sentence_is_the_one_that_a_list_of_the_meetings_has(self):
        self.settings = {"transcribe": {"engine": "off"}}
        self.meeting(T0, state="waiting")
        sentence = self.search("one")["missing"]["sentence"]
        self.assertIn("turned off", sentence)
        self.assertEqual(transcribe.meetings.listed(self.store, "acme", settings=self.settings)[0][
            "reason"], sentence)
        with mock.patch.object(engines, "choose", return_value=(object(), None)):
            self.assertIsNone(self.search("one")["missing"]["sentence"])


class WhatIsDeleted(SaidCase):
    def setUp(self):
        super().setUp()
        self.gone = self.recorded_meeting()
        self.kept = self.meeting(T0 - DAY, (0, "me", "One b."))

    def recorded_meeting(self) -> str:
        """The meeting that loses the recording from `T0 + 300` on, in which its words are."""
        self.recorded(T0 + 300, T0 + 600, track=ring.AUDIO)
        return self.meeting(T0, (310, "me", "One a."))

    def test_a_meeting_whose_recordings_were_deleted_is_found_by_nobody(self):
        self.assertEqual(self.said("one"), [["One a."], ["One b."]])
        self.delete(T0 + 300, T0 + 400)
        self.assertEqual((self.said("one"), self.missing("one")), ([["One b."]], (1, 0)))

    def test_a_transcript_that_could_not_be_removed_is_found_by_nobody(self):
        with mock.patch.object(files, "remove", side_effect=PermissionError(13, "in use")), \
                self.assertLogs("jobos.server", "WARNING"):
            self.delete(T0 + 300, T0 + 400)
        self.assertTrue(self.path(self.gone).exists())
        self.assertEqual(self.said("one"), [["One b."]])

    def test_a_deletion_between_the_list_of_the_meetings_and_the_reading_of_a_file(self):
        """The file is read before it goes, or it is gone when it is looked for."""
        published = transcribe.published
        for when in ("before", "after"):
            with self.subTest(when=when):
                self.doCleanups()
                self.setUp()
                left = iter([self.gone])

                def reading(store, root, meeting, open, named):
                    due = meeting["id"] == self.gone and next(left, None)
                    if due and when == "before":
                        self.delete(T0 + 300, T0 + 400)
                    document = published(store, root, meeting, open, named=named)
                    if due and when == "after":
                        self.delete(T0 + 300, T0 + 400)
                    return document

                with mock.patch.object(transcribe, "published", reading):
                    self.assertEqual(self.said("one"), [["One b."]])
                self.assertIsNone(next(left, None), "nothing was deleted")

    def test_a_deletion_while_older_meetings_are_read(self):
        """The words were found by then, and the answer is not given yet. Windows removes no file
        that a program has open, so the transcript of the meeting can stay for now."""
        published = transcribe.published
        for stays in (False, True):
            with self.subTest(stays=stays):
                self.doCleanups()
                self.setUp()
                left = iter([self.kept])

                def reading(store, root, meeting, open, named):
                    if meeting["id"] == self.kept and next(left, None):
                        with mock.patch.object(
                                files, "remove", side_effect=PermissionError(13, "in use")) if \
                                stays else contextlib.nullcontext():
                            self.delete(T0 + 300, T0 + 400)
                    return published(store, root, meeting, open, named=named)

                with mock.patch.object(transcribe, "published", reading), \
                        self.assertLogs("jobos.server") if stays else contextlib.nullcontext():
                    self.assertEqual(self.said("one"), [["One b."]])
                self.assertIsNone(next(left, None), "nothing was deleted")


class WhatIsDeletedOfWordsSoFar(WhatIsDeleted):
    """The same of a meeting whose last recording waits to be heard. The transcript that was made
    of it before somebody asked for a new one still has its file."""

    def recorded_meeting(self) -> str:
        meeting, _ = self.heard(T0, [], [(10, "me", "One a.")], None)
        self.write(meeting, (310, "me", "One of before."))
        return meeting


class WhatIsDeletedOfACallThatGoesOn(WhatIsDeleted):
    """The same of a meeting that may still be going on."""

    def recorded_meeting(self) -> str:
        meeting, _ = self.heard(T0, [], [(10, "me", "One a.")], None)
        self.write(meeting, (310, "me", "One of before."))
        self.goes_on(meeting)
        return meeting


class HowItReads(SaidCase):
    def reading(self) -> mock.Mock:
        """Has every file that is read noted, by the identifier of its meeting."""
        self.read, patiently = [], files.patiently

        def noting(action, *arguments):
            path = getattr(action, "__self__", None)
            if path is not None and path.suffix == ".json" and path.stem not in self.read:
                self.read.append(path.stem)
            return patiently(action, *arguments)

        return mock.patch.object(files, "patiently", noting)

    def test_it_reads_from_the_newest_back_and_no_farther_than_the_answer_needs(self):
        made = [self.meeting(T0 + day * DAY, (0, "me", "One.")) for day in range(12)]
        for limit, read in ((1, 2), (5, 6), (11, 12), (100, 12)):
            with self.subTest(limit=limit), self.reading():
                self.search("one", limit=limit)
                self.assertEqual(self.read, made[::-1][:read])
        after = self.search("one", limit=5)["next"]
        with self.reading():
            self.search("one", limit=2, after=after)
            self.assertEqual(self.read, made[::-1][4:8],
                             "the meeting of the last place that was given, and those before it")

    def test_nobody_waits_for_the_records_while_a_file_is_read(self):
        self.meeting(T0, (0, "me", "One."))
        published, asked = transcribe.published, []

        def reading(store, root, meeting, open, named):
            other = threading.Thread(target=lambda: asked.append(self.store.jobs()), daemon=True)
            other.start()
            other.join(30)
            return published(store, root, meeting, open, named=named)

        with mock.patch.object(transcribe, "published", reading):
            self.said("one")
        self.assertEqual(len(asked), 1)


class TheLookAtTheRawText(SaidCase):
    """A file whose raw text shows that a word is nowhere in it is passed over without its JSON
    being read. Every answer has to be the one that reading each file gives."""

    def parsed(self, question: str) -> tuple[list[list[str]], int]:
        """What is found, and how many files had their JSON read for it."""
        with mock.patch.object(transcribe, "published", wraps=transcribe.published) as published:
            return self.said(question, limit=100), published.call_count

    def test_a_file_without_the_word_is_passed_over(self):
        street = "Stra\u00dfe and \u00dcbung."
        self.meeting(T0, (0, "me", "Nothing of it."), (9, "them", street))
        self.meeting(T0 + DAY, (0, "me", "The budget."))
        for question, said, read in (
                ("budget", [["The budget."]], 1), ("zebra", [], 0), ("budget zebra", [], 0),
                ("budgets", [], 0), ("the budget.", [["The budget."]], 1), ("maus", [], 0),
                ("nothing", [["Nothing of it."]], 1), ("strasse", [[street]], 1),
                ("\u00fcbung", [[street]], 1), ("gr\u00fc\u00dfe", [], 0),
                # Of a word without a letter of ASCII the raw text says nothing.
                ("\u0437\u0435\u0431\u0440\u0430", [], 2)):
            with self.subTest(question=ascii(question)):
                self.assertEqual(self.parsed(question), (said, read))
        with mock.patch.object(said_search, "_lacks") as look:
            self.said("\u0437\u0435\u0431\u0440\u0430")
        look.assert_not_called()

    def test_every_character_in_which_the_comparison_finds_one_of_ascii(self):
        """Such as the ligature of f and i. They are asked of Python, and each has a transcript of
        its own, because one of them has a file read."""
        odd = [chr(code) for code in range(0x80, 0x110000)
               if any(sign.isascii() for sign in notes.compared(chr(code)))]
        self.assertGreater(len(odd), 10)
        for number, sign in enumerate(odd):
            self.meeting(T0 + number * DAY, (0, "me", f"Q{sign}x{number}."))
        for number, sign in enumerate(odd):
            with self.subTest(sign=ascii(sign)):
                self.assertEqual(self.said(f"q{notes.compared(sign)}x{number}."),
                                 [[f"Q{sign}x{number}."]])

    def test_what_json_writes_with_a_backslash(self):
        said = ('He said "no" to it.', "The path is C:\\users\\new.", "A bell\x07rings.",
                "Type \\u00df9 there.", "\ud83d is half of it.", "An \U0001f600 emoji.", "a/b", "~",
                "The rub\x7fout key.")
        for number, text in enumerate(said):
            self.meeting(T0 + number * DAY, (0, "me", text))
        for question, text in (('"no"', 0), ('no" to', 0), ("c:\\users\\new", 1), ("s\\n", 1),
                               ("bell\x07rings", 2), ("\\u00df9", 3), ("u00df9", 3), ("half", 4),
                               ("\U0001f600", 5), ("a/b", 6), ("~", 7), ("rub\x7fout", 8)):
            with self.subTest(question=ascii(question)):
                self.assertEqual(self.said(question), [[said[text]]])

    def test_a_transcript_that_another_program_wrote_is_read(self):
        """Such a file can hold a letter as itself, and `compared` changes some of these."""
        meeting = self.meeting(T0)
        document = self.write(meeting, (0, "me", "Die Stra\u00dfe, \ufb01ve"))
        for name, text in (("letters", json.dumps(document, indent=2, ensure_ascii=False) + "\n"),
                           ("one line", json.dumps(document)),
                           ("a byte order mark", "\ufeff" + json.dumps(document, indent=2) + "\n")):
            self.path(meeting).write_bytes(text.encode("utf-8"))
            with self.subTest(name):
                for question in ("strasse", "five", "die"):
                    self.assertEqual(self.said(question), [["Die Stra\u00dfe, \ufb01ve"]])


class AgainstTheRule(Pages):
    """The places of meetings that are made by chance, held against the rule as it is worked out
    here: with every transcript read, and the times in hundredths of a second."""

    SAID = ("budget", "BUDGETS", "Stra\u00dfe", "STRASSE", "caf\u00e9", "cafe\u0301", "CAF\u00c9",
            "\ufb01ve", "five", "so on", 'a "b" c', "\u0437\u0435\u0431\u0440\u0430",
            "\u0417\u0415\u0411\u0420\u0410", "and", "")
    ASKED = ("budget", "strasse", "stra\u00dfe", "cafe\u0301", "caf\u00e9", "five", '"b"', "udge",
             "\u0437\u0435\u0431\u0440\u0430", "a", "s", "never")

    def chance(self, rng: random.Random) -> list[dict]:
        """The meetings of three computers. Those of one computer do not overlap, and some touch.
        Each turn is its two ends, who spoke and the words."""
        made = []
        for client in (self.studio, self.laptop, self.desk):
            start = T0 + 300 * rng.randrange(12)
            for _ in range(rng.randint(0, 3)):
                lasts, at, turns = 300 * rng.randint(3, 9), 0, []
                while at < 100 * lasts and len(turns) < 40:
                    ends = at + rng.randint(1, 900)
                    turns.append((100 * start + at, 100 * start + ends, rng.choice(("me", "them")),
                                  " ".join(rng.choices(self.SAID, k=rng.randint(1, 2)))))
                    at = max(at, ends + rng.choice((-300, 0, 100, 1500, 5990, 6000, 6001, 9000)))
                made.append({"client": client, "start": start, "lasts": lasts, "turns": turns,
                             "ready": rng.random() < 0.9})
                start += lasts + 300 * rng.choice((0, 1, 5))
        return made

    @staticmethod
    def by_the_rule(made: list[dict], words: list[str], first: int, last: int) -> list[tuple]:
        """The places, the newest first: when each begins and ends, whose it is, which turns are
        given, how many others there are, what came next and how many turns are left out. `first`
        and `last` are in hundredths as well."""
        found = []
        for meeting in made:
            talks: list[list[tuple]] = []
            for one in meeting["turns"]:
                has = [word for word in words if word in notes.compared(one[3])]
                if not meeting["ready"] or not has or one[1] <= first or one[0] >= last:
                    continue
                if talks and one[0] <= max(before[0][1] for before in talks[-1]) + 6000:
                    talks[-1].append((one, has))
                else:
                    talks.append([(one, has)])
            for talk in talks:
                if any(all(word not in has for _, has in talk) for word in words):
                    continue
                bring = [one for number, (one, has) in enumerate(talk) if any(
                    all(word not in earlier for _, earlier in talk[:number]) for word in has)]
                others = [one for one, _ in talk if one not in bring]
                given = sorted([*bring, *others][:3], key=[one for one, _ in talk].index)
                said, then = meeting["turns"], set()
                lines = [said.index(one) for one in given]
                for line in lines:
                    for after in (line + 1, line + 2):
                        if after == len(said) or said[after][0] > 6000 + max(
                                one[1] for one in said[line:after]):
                            break
                        then.add(after)
                shown = {*lines, *then}
                found.append((talk[0][0][0], max(one[1] for one, _ in talk), meeting["client"].id,
                              given, len(talk) - len(given), [said[one] for one in sorted(then)
                                                              if one not in lines],
                              len({*range(min(shown), max(shown))} - shown)))
        return sorted(found, key=lambda place: (-place[0], place[2]))

    def test_the_answers_are_those_of_the_rule_with_the_look_at_the_raw_text_and_without(self):
        self.laptop, self.desk = self.paired("laptop"), self.paired("desk")
        found = 0
        for number in range(40):
            rng = random.Random(number)
            self.began = {}
            for client in self.store.clients():
                self.store.set_meetings("acme", client.id, 0, [])
            made = self.chance(rng)
            for one in made:
                identifier = self.meeting(one["start"], lasts=one["lasts"], client=one["client"],
                                          state="ready" if one["ready"] else "waiting")
                if one["ready"]:
                    self.write(identifier, turns=[
                        {"start": begins / 100, "end": ends / 100, "side": side, "text": text}
                        for begins, ends, side, text in one["turns"]])
            for _ in range(4):
                words = rng.choices(self.ASKED, k=rng.choice((1, 1, 2, 3)))
                first, last = sorted(rng.sample(range(T0, T0 + 5 * HOUR), 2))
                asked = rng.choice(({}, {"start": first}, {"end": last},
                                    {"start": first, "end": last}))
                rule = self.by_the_rule(made, [notes.compared(word) for word in words],
                                        100 * asked.get("start", 0), 100 * asked.get("end", 10**10))
                limit = rng.choice((1, 4, 100))
                for look in (True, False):
                    with self.subTest(number=number, words=ascii(words), look=look, limit=limit,
                                      **asked):
                        with (mock.patch.object(said_search, "_lacks", return_value=False)
                              if not look else mock.patch.object(self, "maxDiff", None)):
                            pages = self.pages(" ".join(words), limit, **asked)
                        self.assertEqual([(
                            round(100 * place["from"]), round(100 * place["to"]), place["client"],
                            [(round(100 * one["start"]), round(100 * one["end"]), one["side"],
                              one["text"]) for one in place["turns"]], place["more_turns"],
                            [(round(100 * one["start"]), round(100 * one["end"]), one["side"],
                              one["text"]) for one in place["then"]], place["left_out"])
                            for page in pages for place in page], rule)
                found += len(rule)
        self.assertGreater(found, 300, "chance made too little to be found")


if __name__ == "__main__":
    unittest.main()
