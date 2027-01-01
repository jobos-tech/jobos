"""The search in what was said (`jobos.server.said_search`) where the records keep the words of each
sound file (`jobos.server.hearing`). It reads them there, whatever the transcript's own file has."""

import unittest
from unittest import mock

from jobos import files, ring
from jobos.server import said_search, transcribe
from tests.care_records_case import P
from tests.said_case import SaidCase
from tests.said_case import turn as said_turn
from tests.test_fast_words_transcript import BEGAN, OfAMeeting, turn
from tests.text_search_case import T0

DAY = 24 * 3600


class WordsInTheRecords(OfAMeeting):
    """A meeting of six files. In the second one something is said, and nothing in the others."""

    def setUp(self):
        super().setUp()
        self.speak("The budget is done.")
        self.path = transcribe.kept(self.data, "acme", self.meeting()["id"])[0]

    def speak(self, text):
        self.quiet(0, 2, 3, 4, 5)
        self.say(1, turn(10, 14, text))

    def anew(self):
        """Have the meeting heard again. A file that was given out before is not taken any more."""
        self.store.heard.anew("acme", self.meeting()["id"])
        self.files = [{**file, "anew_at": self.meeting()["anew_at"]} for file in self.files]

    def search(self, question):
        """What was said at each place, and how many meetings there are and lack a transcript."""
        answer = said_search.search(self.store, self.data, "acme", {}, question)
        return ([[one["text"] for one in place["turns"]] for place in answer["places"]],
                (answer["missing"]["meetings"], answer["missing"]["without"]))

    def test_they_are_found_while_the_transcript_has_no_file(self):
        """The server writes it some seconds later, and not at all where its disk is full."""
        self.assertFalse(self.path.exists())
        self.assertEqual(self.search("budget"), ([["The budget is done."]], (1, 0)))
        [place] = said_search.search(self.store, self.data, "acme", {}, "budget")["places"]
        self.assertEqual((place["from"], place["to"]), (BEGAN + P + 10, BEGAN + P + 14))
        for word in ("zebra", "\u0437\u0435\u0431\u0440\u0430"):
            with self.subTest(word=ascii(word)):
                self.assertEqual(self.search(word), ([], (1, 0)))

    def test_newer_words_are_found_beside_a_file_from_before(self):
        """Somebody had the meeting heard again, and the file is not written anew yet."""
        self.maker.tend()
        self.anew()
        self.speak("The project is done.")
        self.assertIn(b"budget", files.patiently(self.path.read_bytes))
        self.assertEqual(self.search("project"), ([["The project is done."]], (1, 0)))
        self.assertEqual(self.search("budget"), ([], (1, 0)))

    def test_only_a_transcript_that_can_have_the_word_is_put_together(self):
        with mock.patch.object(transcribe, "published", wraps=transcribe.published) as published:
            for word, read in (("zebra", 0), ("budgets", 0), ("budget", 1)):
                published.reset_mock()
                self.search(word)
                self.assertEqual((word, published.call_count), (word, read))

    def test_words_on_the_two_sides_of_a_border_are_found_together_and_make_no_new_word(self):
        """One sentence goes on from file to file, and the transcript gives it as one turn."""
        self.say(2, turn(290, 299.5, "And then we sent the pay"))
        self.say(3, turn(0, 3, "ment home."))
        whole = [["And then we sent the pay ment home."]]
        self.assertEqual(self.search("sent home")[0], whole)
        for look in (True, False):
            with self.subTest(look=look), (
                    mock.patch.object(said_search, "_lacks", return_value=False) if not look
                    else mock.patch.object(self, "maxDiff", None)):
                self.assertEqual(self.search("payment")[0], [])

    def test_a_file_that_could_not_be_heard_costs_the_words_of_the_others_nothing(self):
        """The meeting has a transcript, which says which stretch has no words. The search does not
        say it. Where no file could be heard, the meeting has none."""
        self.anew()
        for number in (0, 2, 3, 4, 5):
            self.fails(number, "It could not be read.", "It could not be read.")
        self.say(1, turn(10, 14, "The budget is done."))
        self.assertEqual(self.search("budget"), ([["The budget is done."]], (1, 0)))
        self.assertEqual(self.search("zebra"), ([], (1, 0)))
        self.anew()
        for number in range(6):
            self.fails(number, "It could not be read.", "It could not be read.")
        self.assertEqual(self.stands()[0], "failed")
        self.assertEqual(self.search("budget"), ([], (1, 1)))

    def test_a_deletion_of_one_recording_while_the_words_so_far_are_searched(self):
        """The meeting stays, with the recordings that are left. Of the one that went nothing is
        given, although its words were read by then."""
        self.anew()
        self.say(3, turn(10, 14, "The budget is done."))
        self.assertEqual(self.search("budget"), ([["The budget is done."]], (1, 1)))
        identifier, published, left = self.meeting()["id"], transcribe.published, iter([3])

        def reading(*asked):
            document = published(*asked)
            for number in left:
                self.delete(BEGAN + number * P, BEGAN + number * P + 60)
            return document

        with mock.patch.object(transcribe, "published", reading):
            self.assertEqual(self.search("budget"), ([], (1, 1)))
        self.assertEqual((self.meeting()["id"], self.stands()[0]), (identifier, "waiting"))


class WordsSoFar(SaidCase):
    """A meeting that is over, of which some recordings are heard and others wait. On a slow
    computer that lasts for hours after a call."""

    def told(self, question):
        """What was said at each place, and of how many meetings there are how many have no whole
        transcript, and how many of these have words so far."""
        answer = self.search(question)
        return ([[one["text"] for one in place["turns"]] for place in answer["places"]],
                [answer["missing"][key] for key in ("meetings", "without", "in_part")])

    def stands(self, meeting):
        return self.store.meeting("acme", meeting)["state"]

    def test_they_are_found_while_the_last_recording_waits_and_stay_the_same(self):
        meeting, files = self.heard(T0, [(221, "them", "The telescope is on the roof.")], None)
        self.assertEqual(self.stands(meeting), "waiting")
        [place] = self.places("telescope")
        self.assertEqual(place, {
            "client": self.studio.id, "meeting": meeting, "from": T0 + 221, "to": T0 + 225,
            "at": T0 + 221, "more_turns": 0, "left_out": 0, "then": [], "then_missing": None,
            "turns": [said_turn(T0 + 221, "them", "The telescope is on the roof.")]})
        self.assertEqual(self.told("telescope")[1], [1, 1, 1])
        self.assertEqual(self.told("zebra"), ([], [1, 1, 1]))
        self.hear(files[1], (3, "me", "And the zebra."))
        self.assertEqual(self.stands(meeting), "ready")
        self.assertEqual(self.places("telescope"), [place])
        self.assertEqual(self.told("zebra"), ([["And the zebra."]], [1, 0, 0]))

    def test_they_are_found_while_the_next_recording_is_being_heard(self):
        meeting, _ = self.heard(T0, [(1, "me", "One.")], None)
        self.store.heard.begin(self.store.heard.due())
        self.assertEqual(self.stands(meeting), "running")
        self.assertEqual(self.told("one"), ([["One."]], [1, 1, 1]))

    def test_a_recording_that_waits_between_two_others_takes_nothing_from_them(self):
        """It came late, or it could not be heard and is tried once more."""
        _, files = self.heard(T0, [(1, "me", "One a.")], None, [(1, "me", "One c.")])
        for tried in (False, True):
            with self.subTest(tried=tried):
                self.assertEqual(self.told("one"), ([["One c."], ["One a."]], [1, 1, 1]))
            self.store.heard.failed(files[1], "It was cut off.")

    def test_a_meeting_of_which_nothing_was_heard_has_none(self):
        """Nor has one of which nothing could be heard, or whose state only a later JobOS knows. The
        list of the meetings says of each that it has no transcript."""
        meeting, files = self.heard(T0, None, None)
        self.assertEqual(self.told("one"), ([], [1, 1, 0]))
        self.store.heard.failed(files[0], "It was cut off.")
        self.assertEqual(self.told("one"), ([], [1, 1, 0]))
        for number in (0, 1, 1):
            self.store.heard.failed(files[number], "It was cut off.")
        self.assertEqual(self.stands(meeting), "failed")
        self.assertEqual(self.told("one"), ([], [1, 1, 0]))
        later, _ = self.heard(T0 + DAY, [(1, "me", "One.")], None)
        self.store.mark_meeting("acme", later, "put_aside")
        self.assertEqual(self.told("one"), ([], [2, 2, 0]))

    def test_words_that_arrive_between_two_answers_move_no_place_that_was_given(self):
        """A sentence that goes on in the recording that arrives becomes one turn. It begins when
        it began, so its place keeps its own in the order."""
        self.meeting(T0 - DAY, (0, "me", "One c."))
        _, files = self.heard(T0, [(1, "me", "One b."), (290, "them", "One of them sent the pay",
                                                         9.5)], None)
        newest, *older = self.places("one")
        first = self.search("one", limit=1)
        self.assertEqual((first["places"], len(older)), ([newest], 2))
        self.hear(files[1], (0, "them", "ment home.", 3), (200, "me", "One more."))
        self.assertEqual(self.places("one", after=first["next"]), older)
        added, joined, *rest = self.places("one")
        self.assertEqual((added["turns"][0]["text"], rest), ("One more.", older))
        self.assertEqual(newest["then_missing"], {"start": T0 + 300, "waits": True})
        self.assertEqual(joined, {**newest, "to": T0 + 303, "then_missing": None, "turns": [
            said_turn(T0 + 290, "them", "One of them sent the pay ment home.", 13)]})


class WhatIsStillToCome(SaidCase):
    """Where the words after a place are not there, it says so. Whoever reads it would take a
    question without an answer for one that nobody answered."""

    def next(self):
        """What follows the question, and from when on words are missing there and whether they are
        still to come, in seconds from `T0`."""
        [place] = self.places("copies", clients=[self.studio.id])
        missing = place["then_missing"]
        return ([one["text"] for one in place["then"]],
                missing and (missing["start"] - T0, missing["waits"]))

    def asked(self, at, *recordings):
        """A question at this second of the first recording, and the recordings after that one."""
        return self.heard(T0, [(at, "them", "How many copies?")], *recordings)

    def test_the_recording_with_the_next_words_waits(self):
        _, files = self.asked(290, None)
        self.assertEqual(self.next(), ([], (P, True)))
        self.hear(files[1], (3, "me", "Two hundred."))
        self.assertEqual(self.next(), (["Two hundred."], None))

    def test_one_of_the_two_turns_is_there(self):
        _, files = self.heard(T0, [(280, "them", "How many copies?"), (290, "me", "Let me see.")],
                              None)
        self.assertEqual(self.next(), (["Let me see."], (P, True)))
        self.hear(files[1], (3, "me", "Two hundred."))
        self.assertEqual(self.next(), (["Let me see.", "Two hundred."], None))

    def test_both_turns_are_there_and_nothing_else_is_asked_for(self):
        self.heard(T0, [(280, "them", "How many copies?"), (285, "me", "Let me see."),
                        (290, "me", "Two hundred.")], None)
        self.assertEqual(self.next(), (["Let me see.", "Two hundred."], None))

    def test_after_a_minute_in_which_nobody_spoke_nothing_is_to_come(self):
        """The question ends 60 seconds before the recording that waits, or a little more."""
        for at, missing in ((236, (P, True)), (235.9, None)):
            with self.subTest(at=at):
                self.studio = self.paired(f"computer {at}")
                self.asked(at, None)
                self.assertEqual(self.next(), ([], missing))

    def test_while_the_call_goes_on_its_next_recording_has_not_arrived(self):
        """All that arrived is heard. Once the call is over, nobody waits for more."""
        meeting, _ = self.asked(290)
        self.goes_on(meeting)
        self.assertEqual(self.store.meeting("acme", meeting)["state"], "ready")
        self.assertEqual(self.next(), ([], (P, True)))
        self.goes_on(meeting, False)
        self.assertEqual(self.next(), ([], None))

    def test_what_lies_behind_a_recording_that_waits_is_not_what_was_said_next(self):
        """A recorder that is started again begins a short one."""
        made = [self.recorded(start, ended, track=ring.AUDIO) for start, ended in (
            (T0, T0 + 300), (T0 + 300, T0 + 320), (T0 + 320, T0 + 600))]
        self.meeting(T0, lasts=600, state="waiting")
        self.hear(made[0], (290, "them", "How many copies?"))
        self.hear(made[2], (1, "them", "Thank you."))
        self.assertEqual(self.next(), ([], (P, True)))
        self.hear(made[1], (3, "me", "Two hundred."))
        self.assertEqual(self.next(), (["Two hundred.", "Thank you."], None))

    def test_words_that_are_missing_between_two_turns_of_a_place(self):
        """The place says so, and where they are missing behind a later turn as well, it says it of
        that one: what was asked last can be answered there. Behind the end of a meeting that is
        over nothing is missing, also while a recording before it waits."""
        made = [self.recorded(start, ended, track=ring.AUDIO) for start, ended in (
            (T0, T0 + 300), (T0 + 300, T0 + 320), (T0 + 320, T0 + 360))]
        meeting = self.meeting(T0, lasts=360, state="waiting")
        self.hear(made[0], (290, "them", "How many copies?"))
        self.hear(made[2], (1, "me", "So many copies, then."), (6, "them", "Thank you."),
                  seconds=40)
        self.assertEqual(self.next(), (["Thank you."], (P, True)))
        self.goes_on(meeting)
        self.assertEqual(self.next(), (["Thank you."], (P + 60, True)))
        self.goes_on(meeting, False)
        self.hear(made[1], (3, "me", "Two hundred."), seconds=20)
        self.assertEqual(self.next(), (["Two hundred.", "Thank you."], None))

    def test_a_recording_that_could_not_be_heard_is_no_silence_either(self):
        _, files = self.asked(290, None, [(1, "me", "Goodbye.")])
        for _ in range(2):
            self.store.heard.failed(files[1], "It was cut off.")
        self.assertEqual(self.next(), ([], (P, False)))

    def test_a_recording_that_waits_before_the_place_changes_nothing(self):
        self.heard(T0, None, [(10, "them", "How many copies?"), (20, "me", "Two hundred.")])
        self.assertEqual(self.next(), (["Two hundred."], None))


class ACallThatGoesOn(SaidCase):
    """A meeting that may still be going on, as it is in the middle of a call and for a quarter of
    an hour after it. It is searched as far as its words are there."""

    def told(self, question, **more):
        """What was said at each place, how many meetings may still be going on, and up to when
        those of them are searched that have words, in seconds from `T0`."""
        answer = self.search(question, **more)
        missing = answer["missing"]
        self.assertEqual([missing[key] for key in ("meetings", "without", "in_part")], [0, 0, 0])
        return ([[one["text"] for one in place["turns"]] for place in answer["places"]],
                missing["open"], [moment - T0 for moment in missing["open_until"]])

    def call(self, *recordings, start=T0, client=None):
        meeting, files = self.heard(start, *recordings, client=client)
        self.goes_on(meeting)
        return meeting, files

    def stands(self, meeting):
        return self.store.meeting("acme", meeting)["state"]

    def test_in_the_middle_of_a_call_it_is_searched_up_to_the_recording_that_waits(self):
        meeting, files = self.call([(221, "them", "The birch is out.")],
                                   [(3, "me", "So the oak.")], None)
        self.assertEqual(self.told("birch"), ([["The birch is out."]], 1, [2 * P]))
        self.assertEqual(self.told("zebra"), ([], 1, [2 * P]))
        [place] = self.places("birch")
        self.assertEqual((place["meeting"], place["from"]), (meeting, T0 + 221))
        self.store.heard.begin(self.store.heard.due())
        self.assertEqual(self.stands(meeting), "running")
        self.assertEqual(self.told("oak"), ([["So the oak."]], 1, [2 * P]))
        self.hear(files[2], (9, "me", "And the zebra."))
        self.assertEqual(self.told("zebra"), ([["And the zebra."]], 1, [3 * P]))
        self.assertEqual(self.places("birch"), [place])

    def test_a_minute_after_the_call_all_of_its_words_are_found(self):
        """The server takes it for going on for another quarter of an hour. Once it does not, the
        places are the same ones."""
        meeting, _ = self.call([(221, "them", "The birch is out.")], [(3, "me", "Goodbye.")])
        self.assertEqual(self.stands(meeting), "ready")
        self.assertEqual(self.told("goodbye"), ([["Goodbye."]], 1, [2 * P]))
        found = self.places("birch")
        self.goes_on(meeting, False)
        answer = self.search("birch")
        self.assertEqual(answer["places"], found)
        self.assertEqual([answer["missing"][key] for key in ("meetings", "open", "open_until")],
                         [1, 0, []])

    def test_before_its_first_word_is_there_it_has_no_moment(self):
        """Also where the quiet minutes before the call were heard, or nothing could be, and where
        only a later JobOS knows how its transcript stands."""
        meeting, files = self.call(None, None)
        self.assertEqual(self.told("one"), ([], 1, []))
        self.hear(files[0])
        self.assertEqual(self.told("one"), ([], 1, []))
        for _ in range(2):
            self.store.heard.failed(files[1], "It was cut off.")
        self.assertEqual(self.told("one"), ([], 1, []))
        self.hear(files[1], (1, "me", "One."))
        self.assertEqual(self.told("one"), ([["One."]], 1, [2 * P]))
        self.store.mark_meeting("acme", meeting, "put_aside")
        self.assertEqual(self.told("one"), ([], 1, []))

    def test_a_recording_that_waits_between_two_others_is_where_the_moment_is(self):
        """It came late, or it is tried once more. What lies behind it is searched as well."""
        self.call([(1, "me", "One a.")], None, [(1, "me", "One c.")])
        self.assertEqual(self.told("one"), ([["One c."], ["One a."]], 1, [P]))

    def test_each_of_several_calls_at_once_has_its_own_the_earliest_first(self):
        self.call(None, client=self.paired("tablet"))
        for number in (3, 1, 5, 2, 4):
            self.call(*[[(9, "them", "One.")]] * number, None, client=self.paired(f"pc {number}"))
        self.call([(1, "me", "One.")], None)
        self.assertEqual(self.told("one")[1:], (7, [P, P, 2 * P, 3 * P, 4 * P, 5 * P]))
        self.assertEqual(self.told("one", clients=[self.studio.id])[1:], (1, [P]))

    def test_the_next_answer_goes_on_where_the_call_has_grown_or_is_over_meanwhile(self):
        """Nothing comes twice and nothing is left out."""
        words = [[(at, "me", f"One {number}.{at}.") for at in (0, 100, 200)] for number in range(3)]
        for over in (False, True):
            with self.subTest(over=over):
                self.doCleanups()
                self.setUp()
                meeting, files = self.call(*words[:2], None)
                whole = self.places("one")
                self.assertEqual(len(whole), 6)
                first = self.search("one", limit=2)
                self.hear(files[2], *words[2])
                self.goes_on(meeting, not over, end=T0 + 4 * P, sound="f" * 64)
                second = self.search("one", limit=2, after=first["next"])
                rest = self.search("one", after=second["next"])
                self.assertEqual(first["places"] + second["places"] + rest["places"], whole)
                self.assertIsNone(rest["next"])

    def test_a_row_that_changes_all_the_time_does_not_keep_the_search_from_its_end(self):
        """It changes with every recording that arrives, is measured, begun and heard. None of
        that takes a word away that was found."""
        meeting, files = self.call([(1, "me", "One a.")], *[None] * 6)
        published, more = transcribe.published, iter(range(1, 7))

        def reading(*asked, **named):
            number = next(more, None)
            if number is None:
                self.fail("the search begins anew without end")
            document = published(*asked, **named)
            self.now += 1
            self.hear(files[number], (1, "me", f"One {number}."))
            self.goes_on(meeting, number % 2, end=T0 + (9 + number) * P, sound=f"{number:064x}")
            return document

        with mock.patch.object(transcribe, "published", reading):
            self.assertEqual(self.told("one"), ([["One a."]], 1, [P]))
        self.assertEqual(next(more), 2, "it was read more often than once")

    def test_a_call_that_turns_out_to_be_part_of_another_is_given_by_the_name_of_that_one(self):
        """A recording that came late joins the two while the answer is made. The words are all
        still there, but nobody would find them by the name that is gone."""
        whole, _ = self.heard(T0, [(1, "me", "One a.")])
        part, _ = self.call([(1, "me", "One c.")], start=T0 + 2 * P)
        published, left = transcribe.published, iter([1])

        def reading(*asked, **named):
            document = published(*asked, **named)
            for _ in left:
                self.recorded(T0 + P, T0 + 2 * P, None, ring.AUDIO)
                self.began[self.studio.id] = [{"start": T0, "end": T0 + 2 * P, "sound": ""}]
                self.goes_on(whole, end=T0 + 3 * P, sound="f" * 64)
            return document

        with mock.patch.object(transcribe, "published", reading):
            places = self.places("one")
        self.assertEqual([one["id"] for one in self.store.meetings("acme", open=True)], [whole])
        self.assertEqual([(place["meeting"], place["turns"][0]["text"]) for place in places],
                         [(whole, "One c."), (whole, "One a.")])

    def test_words_that_are_others_by_the_time_they_are_read_are_looked_for_anew(self):
        """Somebody has the meeting heard again between the look at which words there are and the
        reading of them. That is no meeting without words."""
        meeting, files = self.call([(1, "me", "One a.")], None)
        published, left = transcribe.published, iter([1])

        def reading(*asked, **named):
            for _ in left:
                self.store.heard.anew("acme", meeting)
                self.hear({**files[0], "anew_at": self.now}, (1, "me", "One b."))
            return published(*asked, **named)

        with mock.patch.object(transcribe, "published", reading):
            self.assertEqual(self.told("one"), ([["One b."]], 1, [P]))


class DeletedDuringACall(OfAMeeting):
    """What a person deletes of a call that may still be going on. Its sound is measured, and the
    server looks for the call again in what is left of it."""

    def setUp(self):
        super().setUp()
        for number in range(5):
            self.say(number, turn(10, 14, f"The budget, {number}."))
        self.open()

    def open(self):
        """Have the call be one that may still be going on."""
        meeting = self.meeting()
        self.store.set_meetings("acme", self.client.id, 0, [
            {**{key: meeting[key] for key in ("start", "end", "sound")}, "open": True}])

    def found(self):
        answer = said_search.search(self.store, self.data, "acme", {}, "budget")
        self.assertEqual(answer["missing"]["open"], bool(self.store.goes_on(self.client.id)))
        self.assertLessEqual({place["meeting"] for place in answer["places"]},
                             {one["id"] for one in self.store.meetings("acme", open=True)})
        return [place["turns"][0]["text"] for place in answer["places"]]

    def test_once_the_deletion_has_ended_nobody_finds_it(self):
        """The end of the call, the whole of it, or all that there is of the job."""
        for name, first, last, left in (
                ("its end", BEGAN + 3 * P, BEGAN + 6 * P, [2, 1, 0]),
                ("the call", BEGAN, BEGAN + 6 * P, []), ("the job", 0, None, [])):
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                self.assertEqual(len(self.found()), 5)
                self.delete(first, int(self.now) if last is None else last)
                self.assertEqual(self.found(), [f"The budget, {number}." for number in left])

    def test_what_goes_while_the_answer_is_made_is_not_in_it(self):
        """Its words were read by then: one recording, of a call whose row looks as it did in every
        other way, or the call itself. Where it has lost its beginning, what is left is another
        meeting, and the places are in that one."""
        published = transcribe.published
        for first, last, stays in ((3, 4, (4, 2, 1, 0)), (0, 2, (4, 3, 2)), (0, 6, ())):
            with self.subTest(stays=len(stays)):
                self.doCleanups()
                self.setUp()
                left = iter([1])

                def reading(*asked, **named):
                    document = published(*asked, **named)
                    for _ in left:
                        self.delete(BEGAN + first * P, BEGAN + last * P)
                        if stays:
                            self.open()
                    return document

                with mock.patch.object(transcribe, "published", reading):
                    self.assertEqual(self.found(), [f"The budget, {number}." for number in stays])
                self.assertIsNone(next(left, None), "nothing was deleted")


if __name__ == "__main__":
    unittest.main()
