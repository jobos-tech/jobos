"""What a reply rests on is looked for where it is said to stand: `rests.look_up`."""

import unittest
from datetime import timezone

from jobos.server import clock, rests, transcribe
from jobos.server.refused import Refused
from tests import rests_case
from tests.rests_case import CHAT, OTHER_CHAT, SCREEN, T0, message, own
from tests.text_search_case import FAILED, WAITS, line

WORDS = "The returns are counted apart from Monday on"
"""What stands in everything that `EachKind` makes, word for word."""


class EachKind(rests_case.Case):
    """One thing of each kind with the same words in it."""

    def things(self, client=None) -> dict[str, dict]:
        """For each kind the thing that a reply can rest on, without its quote."""
        client = client or self.client
        meeting = self.held(client=client)
        return {"chat": {}, "meeting": {"id": meeting["id"]},
                "screen": {"at": self.screen(WORDS, client=client)},
                "note": {"id": self.note(f"Since then: {WORDS}.", job=client.job)},
                "statement": {"id": self.statement(meeting)}}

    def talk(self, client=None) -> dict:
        client = client or self.client
        return self.wrote(message(60, f"{WORDS}. Right?"), client=client, job=client.job)

    def test_the_kinds_are_those_that_are_tried_here(self):
        self.assertEqual(tuple(self.things()), rests.KINDS)

    def test_a_quote_of_each_kind_is_found_and_with_one_word_changed_is_not(self):
        task, words = self.talk(), "returns are counted apart from Monday on".split()
        for kind, thing in self.things().items():
            thing["from"] = kind
            with self.subTest(kind=kind):
                row = self.row({**thing, "quote": " ".join(words)}, task=task)
                self.assertEqual((row["kind"], row["quote"].casefold()),
                                 (kind, " ".join(words).casefold()))
            for place in range(len(words)):
                changed = " ".join([*words[:place], "Friday", *words[place + 1:]])
                with self.subTest(kind=kind, quote=changed):
                    self.refused({**thing, "quote": changed}, task=task)

    def test_a_quote_with_a_word_more_or_less_within_is_not_found(self):
        task = self.talk()
        for kind, thing in self.things().items():
            for quote in ("returns are not counted apart", "returns are apart from Monday",
                          "counted are returns apart"):
                with self.subTest(kind=kind, quote=quote):
                    self.refused({**thing, "from": kind, "quote": quote}, task=task)

    def test_a_part_of_a_word_is_not_the_word(self):
        """The search of the screens finds a word inside of a longer one."""
        task = self.talk()
        for kind, thing in self.things().items():
            for quote in ("turns are counted apart", "returns are counted apart from Mon"):
                with self.subTest(kind=kind, quote=quote):
                    self.refused({**thing, "from": kind, "quote": quote}, task=task)

    def test_nothing_of_another_job_is_ever_found(self):
        tower = self.globex()
        others, their = self.things(tower), self.talk(tower)
        mine = self.wrote(message(60, "When does it move?"))
        for kind, thing in others.items():
            thing = {**thing, "from": kind, "quote": WORDS.removeprefix("The ")}
            with self.subTest(kind=kind):
                self.assertEqual(self.row(thing, task=their, job="globex")["job"], "globex")
                sentence = self.refused(thing, task=mine)
                self.assertNotIn("counted", sentence)
                self.assertNotIn("globex", sentence)

    def test_a_chat_of_the_same_id_in_another_job_is_another_chat(self):
        tower = self.globex()
        self.talk(tower)
        mine = self.wrote(message(60, "When does it move?"))
        self.assertEqual(mine["conversation"], CHAT)
        self.refused({"from": "chat", "quote": WORDS}, task=mine)

    def test_capitals_signs_and_line_breaks_do_not_count(self):
        task = self.talk()
        for kind, thing in self.things().items():
            for quote in ("RETURNS ARE COUNTED APART",
                          "\u201creturns, are \u2026 counted\napart\u201d",
                          "  returns are - counted | apart from Monday on. "):
                with self.subTest(kind=kind, quote=quote):
                    row = self.row({**thing, "from": kind, "quote": quote}, task=task)
                    self.assertIn("returns are counted apart", row["quote"].casefold())

    def test_each_row_has_the_same_keys(self):
        task = self.talk()
        given = [{**thing, "from": kind, "quote": "returns are counted apart"}
                 for kind, thing in self.things().items()]
        rows = self.rows(*given, task=task)
        self.assertEqual([(row["number"], row["kind"], row["job"]) for row in rows],
                         [(number, kind, "acme") for number, kind in enumerate(rests.KINDS, 1)])
        for row in rows:
            self.assertEqual(list(row), ["number", "job", "kind", "client", "at", "until", "side",
                                         "note", "statement", "message", "quote", "title",
                                         "earliest"])


class AMeeting(rests_case.Case):
    def rests(self, meeting: dict, quote: str, **more) -> dict:
        return self.row({"from": "meeting", "id": meeting["id"], "quote": quote, **more})

    def test_the_computer_the_moment_the_side_and_the_words_are_kept(self):
        meeting = self.held()
        row = self.rests(meeting, "returns are counted apart from monday")
        self.assertEqual(row, {
            "number": 1, "job": "acme", "kind": "meeting", "client": self.client.id,
            "at": meeting["start"] + 560, "until": meeting["start"] + 565, "side": "them",
            "note": None, "statement": None, "message": None,
            "quote": "returns are counted apart from Monday", "title": None, "earliest": None})

    def test_a_quote_goes_on_where_the_transcript_broke_the_line(self):
        meeting = self.held(said=((560, 3, "them", "The returns are"),
                                  (565, 3, "them", "counted apart from Monday on.")))
        row = self.rests(meeting, "returns are counted apart")
        self.assertEqual((row["quote"], row["at"], row["until"]),
                         ("returns are\ncounted apart", meeting["start"] + 560,
                          meeting["start"] + 568))

    def test_an_apostrophe_is_one_whichever_sign_is_written(self):
        meeting = self.held()
        for sign in "'\u2019\u02bc":
            with self.subTest(sign=sign):
                self.assertEqual(self.rests(meeting, f"I{sign}ll send you the crew")["side"], "me")

    def test_what_the_other_side_says_between_ends_the_quote(self):
        meeting = self.held(said=((560, 3, "them", "The returns are"), (564, 1, "me", "Yes."),
                                  (566, 3, "them", "counted apart from Monday on.")))
        self.refused({"from": "meeting", "id": meeting["id"],
                      "quote": "returns are counted apart"})

    def test_of_words_that_were_said_twice_the_ones_nearest_to_the_time_count(self):
        meeting = self.held(said=((560, 3, "them", "We count on Monday."),
                                  (900, 3, "me", "We count on Monday.")))
        self.assertEqual(self.rests(meeting, "we count on Monday")["side"], "them")
        near = f"{self.by.at(meeting['start'] + 890):%Y-%m-%dT%H:%M:%S}"
        self.assertEqual(self.rests(meeting, "we count on Monday", at=near)["side"], "me")
        self.assertEqual(self.rests(meeting, "we count on Monday", at="10:24")["side"], "them",
                         "a time is not asked for here, and one that is none costs nothing")

    def test_the_words_of_a_meeting_that_goes_on_are_there(self):
        meeting = self.held()
        with self.store.transaction() as db:
            db.execute("UPDATE meetings SET open = 1, state = 'waiting' WHERE id = ?",
                       (meeting["id"],))
        self.assertIsNone(transcribe.published(self.store, self.data,
                                               self.store.meeting("acme", meeting["id"])))
        self.assertEqual(self.rests(meeting, "returns are counted apart")["side"], "them")

    def test_a_transcript_that_was_made_as_a_whole_says_from_when_its_words_can_be(self):
        meeting = self.held()
        self.made_whole(meeting, rests_case.RETURNS)
        row = self.rests(meeting, "returns are counted apart")
        self.assertEqual((row["at"], row["earliest"]), (meeting["start"] + 560, meeting["start"]))

    def test_its_moment_lies_within_the_meeting(self):
        """A place is led to by the computer and the moment, and at the end of a meeting another one
        can begin."""
        meeting = self.held()
        lasts = meeting["end"] - meeting["start"]
        self.made_whole(meeting, ((lasts + 3, 2, "me", "See you on Monday then."),))
        self.assertEqual(self.rests(meeting, "see you on Monday")["at"], meeting["end"] - 0.01)

    def test_one_that_is_not_there_and_one_without_words_are_said(self):
        self.assertEqual(
            self.refused({"from": "meeting", "id": "20260314T1015-ab", "quote": "a b c"}),
            "The first thing that it rests on is not there: acme has no meeting of that id.")
        meeting = self.held()
        with self.store.transaction() as db:
            db.execute("DELETE FROM heard")
        self.assertEqual(
            self.refused({"from": "meeting", "id": meeting["id"], "quote": "returns are counted"}),
            "The first thing that it rests on is not there: that meeting has no words now.")

    def test_the_words_that_are_near_are_said_with_their_time(self):
        meeting = self.held()
        at = f"{self.by.at(meeting['start'] + 560):%H:%M}"
        self.assertEqual(
            self.refused({"from": "chat", "quote": "count of the north shelves"},
                         {"from": "meeting", "id": meeting["id"],
                          "quote": "returns are counted apart from Friday on"}, number=2),
            "The second thing that it rests on is not there. The meeting has: \"The returns are "
            f"counted apart from Monday on.\" at {at}.")

    def test_where_no_three_words_are_near_none_are_said(self):
        meeting = self.held()
        self.assertEqual(
            self.refused({"from": "meeting", "id": meeting["id"], "quote": "the release is on"}),
            "The first thing that it rests on is not there.")


class AScreen(rests_case.Case):
    def rests(self, at: str, quote: str) -> dict:
        return self.row({"from": "screen", "at": at, "quote": quote})

    def refused_at(self, at: str, quote: str, **more) -> str:
        return self.refused({"from": "screen", "at": at, "quote": quote}, **more)

    def test_the_computer_the_moment_and_the_title_of_the_window_are_kept(self):
        self.shown(SCREEN, (0, ["count.md", "1,204 without returns"], 2.25), ended=SCREEN + 60)
        row = self.rests(f"{SCREEN + 2}.250", "1,204 without returns")
        self.assertEqual(row, {
            "number": 1, "job": "acme", "kind": "screen", "client": self.client.id,
            "at": SCREEN + 2.25, "until": SCREEN + 2.25, "side": None, "note": None,
            "statement": None, "message": None, "quote": "1,204 without returns",
            "title": "count.md", "earliest": None})

    def test_the_time_is_read_as_it_is_given(self):
        """The tools give a time by the clock of the job, and ask the server in seconds."""
        self.screen("1,204 without returns")
        shows = f"{self.by.at(SCREEN):%Y-%m-%dT%H:%M:%S}"
        for at in (f"{SCREEN}.000", str(SCREEN), SCREEN, float(SCREEN), shows, f" {shows}.000 ",
                   f"{shows}+00:00"):
            with self.subTest(at=at):
                self.assertEqual(self.rests(at, "1,204 without returns")["at"], SCREEN)
        self.by = clock.Clock("acme", "XXX", True, lambda seconds: 3600)
        shows = f"{self.by.at(SCREEN):%Y-%m-%dT%H:%M:%S.000}"
        self.assertEqual(self.rests(shows, "1,204 without returns")["at"], SCREEN)

    def test_a_text_that_is_no_time_is_refused(self):
        self.screen("1,204 without returns")
        for at in ("", None, "Monday", "10:24", "nan", "1e999", "9" * 400, True):
            with self.subTest(at=at):
                self.assertEqual(
                    self.refused_at(at, "1,204 without returns", code="bad_request"),
                    "The first thing that it rests on has no time: of a screen, `at` is one such "
                    "as 2026-03-14T10:17:30.204.")

    def test_two_seconds_beside_it_are_looked_at_and_no_more(self):
        self.shown(SCREEN, (0, "one"), (10, "updating the test server"), (20, "two"),
                   ended=SCREEN + 60)
        for second, there in ((7.9, False), (8, True), (15, True), (22, True), (22.1, False)):
            with self.subTest(second=second):
                at = f"{SCREEN + second:.3f}"
                if there:
                    self.assertEqual(self.rests(at, "updating the test server")["at"], SCREEN + 10)
                else:
                    self.refused_at(at, "updating the test server")

    def test_the_words_stand_in_their_order_on_one_picture(self):
        """The search finds a picture that has each of the words somewhere."""
        at = self.screen("updating the test server, step 4 of 5", "step 13 of 20", "3 files")
        self.refused_at(at, "updating the test server, step 3 of 5")
        self.refused_at(at, "step 5 of 20")
        self.shown(SCREEN + 300, (0, "updating the"), (1, "test server"), ended=SCREEN + 360)
        self.refused_at(f"{SCREEN + 300}.000", "updating the test server")

    def test_a_later_picture_with_the_same_words_does_not_hide_the_one_that_has_the_quote(self):
        """What a terminal prints goes on: a second later all of the words can still be there, and
        not one after the other."""
        self.shown(SCREEN, (0, ["updating the test server", "step 3 of 5"]),
                   (1, ["updating the test server", "step 4 of 5", "3 files"]), ended=SCREEN + 60)
        row = self.rests(f"{SCREEN}.000", "server, step 3 of 5")
        self.assertEqual((row["at"], row["quote"]), (SCREEN, "server\nstep 3 of 5"))
        self.assertEqual(self.rests(f"{SCREEN + 1}.000", "server, step 3 of 5")["at"], SCREEN)

    def test_of_several_pictures_the_one_that_was_taken_nearest_to_the_time_counts(self):
        self.shown(SCREEN, (0, "test server is up"), (1, "a test server is up"),
                   (2, "the test server is up"), ended=SCREEN + 60)
        for second in (0, 1, 2):
            with self.subTest(second=second):
                self.assertEqual(self.rests(f"{SCREEN + second}.000", "test server is up")["at"],
                                 SCREEN + second)

    def test_what_stands_side_by_side_is_one_row(self):
        """Three words are what a quote has at the least, and a cell of a table can have one."""
        self.shown(SCREEN, (0, [line("count.md", 0), line("without returns", 100, 300),
                                line("a line below them", 140), line("1,204", 103, 500)]),
                   ended=SCREEN + 60)
        self.assertEqual(self.rests(f"{SCREEN}.000", "without returns 1,204")["quote"],
                         "without returns | 1,204")

    def test_the_lines_are_also_read_in_the_order_in_which_they_were_recognized(self):
        """A sentence goes on below in its own window, whatever another window has beside it."""
        self.shown(SCREEN, (0, [line("count.md", 0), line("the returns are", 100, 10),
                                line("counted apart", 140, 10), line("another window", 100, 900),
                                line("goes on here", 140, 900)]), ended=SCREEN + 60)
        self.assertEqual(self.rests(f"{SCREEN}.000", "returns are counted apart")["quote"],
                         "returns are\ncounted apart")

    def test_a_picture_that_waits_or_failed_has_no_words(self):
        self.shown(SCREEN, (0, WAITS), (10, FAILED), ended=SCREEN + 60)
        for second in (0, 10):
            self.assertEqual(
                self.refused_at(f"{SCREEN + second}.000", "1,204 without returns"),
                "The first thing that it rests on is not there: no words of a screen are kept of "
                "that time.")

    def test_an_apostrophe_and_a_mark_are_found_as_they_are_given(self):
        """The search has another word for each: it compares the sign of an apostrophe, and takes
        a mark for no word of the screen."""
        at = self.screen("It isn\u2019t done yet", "Copy it now: [key left out] (active)")
        self.assertEqual(self.rests(at, "it isn't done yet")["quote"], "It isn\u2019t done yet")
        for quote in ("Copy it now: [key left out] (active)", "now key left out active"):
            with self.subTest(quote=quote):
                self.assertEqual(self.rests(at, quote)["client"], self.client.id)
        self.refused_at(at, "[key left out]")

    def test_a_picture_whose_stretch_the_next_recording_ends_is_found_by_its_own_time(self):
        """A recording goes on for some seconds after the next one was begun. The search gives the
        moment at which its last picture was taken, also where that lies in these seconds."""
        self.shown(SCREEN, (0, "one"), (298, "updating the test server", 304), ended=SCREEN + 308)
        self.shown(SCREEN + 300, (0, "two"), ended=SCREEN + 360)
        self.assertEqual(self.rests(f"{SCREEN + 304}.000", "updating the test server")["at"],
                         SCREEN + 304)

    def test_a_picture_that_the_next_recording_covers_counts_for_nothing(self):
        self.shown(SCREEN, (0, "one"), (302, "updating the test server"), ended=SCREEN + 308)
        self.shown(SCREEN + 300, (0, "the server: updating the last test"), ended=SCREEN + 360)
        self.refused_at(f"{SCREEN + 302}.000", "updating the test server")

    def test_a_title_is_one_line_of_eighty_characters_and_none_where_nothing_stands_there(self):
        self.shown(SCREEN, (0, ["a" * 200, "1,204 without returns"]), ended=SCREEN + 60)
        self.assertEqual(self.rests(f"{SCREEN}.000", "1,204 without returns")["title"],
                         "a" * 77 + "...")
        # What stands at one place whatever else is shown is the desktop's own, and no title.
        panel = line("the 14th of March", 0)
        for number, shown in enumerate("bcde", 1):
            self.shown(SCREEN + 300 * number, (0, [panel, line(100 * shown, 40)]),
                       ended=SCREEN + 300 * number + 60)
        self.shown(SCREEN + 1500, (0, [panel]), ended=SCREEN + 1560)
        self.assertIsNone(self.rests(f"{SCREEN + 1500}.000", "the 14th of March")["title"])

    def test_the_words_that_are_near_are_said_with_their_time(self):
        at = self.screen("updating the test server, step 3 of 5")
        shows = f"{self.by.at(SCREEN):%H:%M}"
        self.assertEqual(self.refused_at(at, "updating the test server, step 4 of 5"),
                         "The first thing that it rests on is not there. The screen has: "
                         f"\"updating the test server, step 3 of 5\" at {shows}.")

    def test_the_time_is_that_of_the_picture_with_the_words_that_are_near(self):
        self.shown(SCREEN, (0, "one"), (59, ["two", "updating the test server, step 3 of 5"]),
                   ended=SCREEN + 60)
        self.shown(SCREEN + 60, (0, ["three", "four", "five"]), ended=SCREEN + 120)
        shows = f"{self.by.at(SCREEN + 59):%H:%M}"
        self.assertTrue(self.refused_at(f"{SCREEN + 60}.000", "updating the test server, step 4")
                        .endswith(f"step 3 of 5\" at {shows}."))


class ANote(rests_case.Case):
    def rests(self, note: str, quote: str) -> dict:
        return self.row({"from": "note", "id": note, "quote": quote})

    def test_the_note_and_its_own_words_are_kept_and_no_copy_of_its_title(self):
        note = self.note("From Monday on\nthe returns are counted apart.", "How we count")
        self.assertEqual(self.rests(note, "from monday on the returns"), {
            "number": 1, "job": "acme", "kind": "note", "client": None, "at": None, "until": None,
            "side": None, "note": note, "statement": None, "message": None,
            "quote": "From Monday on\nthe returns", "title": None, "earliest": None})

    def test_its_title_can_be_quoted_and_does_not_run_on_into_the_text(self):
        note = self.note("from Monday on.", "Returns are counted apart")
        self.assertEqual(self.rests(note, "returns are counted")["quote"], "Returns are counted")
        self.refused({"from": "note", "id": note, "quote": "counted apart from Monday"})

    def test_the_record_of_a_meeting_and_of_a_day_have_their_time(self):
        meeting = self.held()
        words = "The returns are counted apart."
        record = self.note(words, kind="meeting", meeting=meeting["id"], input=meeting["sound"])
        day = self.note(words, kind="day", day="2026-03-14")
        self.assertEqual(self.rests(record, "returns are counted")["at"],
                         meeting["start"] + rests_case.RETURNS[0][0])
        self.assertEqual(self.rests(day, "returns are counted")["at"], T0 - T0 % 86400)
        self.by = clock.Clock("acme", "XXX", True, lambda seconds: 3600)
        self.assertEqual(self.rests(day, "returns are counted")["at"], T0 - T0 % 86400 - 3600)

    def test_a_record_whose_time_is_not_known_any_more_has_none(self):
        meeting = self.held()
        record = self.note("The returns are counted apart.", kind="meeting",
                           meeting=meeting["id"], input=meeting["sound"])
        with self.store.transaction() as db:
            db.execute("DELETE FROM meetings")
        self.assertIsNone(self.rests(record, "returns are counted")["at"])
        first = self.note("The returns are counted apart.", kind="day", day="0001-01-01")
        self.by = clock.Clock("acme", "XXX", True,      # by the rules of a zone
                              lambda seconds: 0 * clock._in(timezone.utc, seconds).year)
        self.assertIsNone(self.rests(first, "returns are counted")["at"])

    def test_the_refusals(self):
        self.assertEqual(
            self.refused({"from": "note", "id": "n_0", "quote": "returns are counted"}),
            "The first thing that it rests on is not there: acme has no note of that id.")
        note = self.note("The returns are counted apart from Monday on.")
        self.assertEqual(
            self.refused({"from": "note", "id": note, "quote": "are counted apart from Friday"}),
            "The first thing that it rests on is not there. The note has: \"The returns are "
            "counted apart from Monday on.\".")


class AStatement(rests_case.Case):
    def test_it_is_kept_with_its_own_quote_and_moment_and_needs_none(self):
        meeting = self.held()
        statement = self.statement(meeting)
        for more in ({}, {"quote": None}, {"quote": ""}, {"quote": "returns are counted apart"},
                     {"quote": "from Monday on"}):
            with self.subTest(more=more):
                self.assertEqual(self.row({"from": "statement", "id": statement, **more}), {
                    "number": 1, "job": "acme", "kind": "statement", "client": None,
                    "at": meeting["start"] + 560, "until": meeting["start"] + 565, "side": "them",
                    "note": None, "statement": statement, "message": None,
                    "quote": "returns are counted apart from Monday on", "title": None,
                    "earliest": None})

    def test_a_quote_that_is_given_with_it_has_to_stand_in_it(self):
        statement = self.statement(self.held(), "They count what comes back by itself.")
        for quote in ("count what comes back", "counted apart from Monday"):
            self.assertEqual(self.row({"from": "statement", "id": statement, "quote": quote})
                             ["quote"], "returns are counted apart from Monday on")
        self.assertEqual(
            self.refused({"from": "statement", "id": statement,
                          "quote": "counted apart from Friday"}),
            "The first thing that it rests on is not there. The statement has: \"returns are "
            "counted apart from Monday on\".")

    def test_what_the_person_said_of_a_day_has_its_text_for_a_quote(self):
        [answer] = self.write(person=True, day="2026-03-14", statements=[
            {"kind": "fact", "text": "The north shelves are counted by hand."}])
        row = self.row({"from": "statement", "id": answer["written"]["id"]})
        self.assertEqual((row["quote"], row["at"], row["side"]),
                         ("The north shelves are counted by hand.", T0 - T0 % 86400, None))

    def test_one_that_is_not_there_and_one_that_was_withdrawn_are_refused(self):
        self.assertEqual(
            self.refused({"from": "statement", "id": "s_0"}),
            "The first thing that it rests on is not there: acme has no statement of that id.")
        statement = self.statement(self.held())
        self.store.statements.withdraw("acme", statement, "command")
        self.assertEqual(
            self.refused({"from": "statement", "id": statement}),
            "The first thing that it rests on is not there: that statement was withdrawn.")


class TheChat(rests_case.Case):
    def test_the_message_and_when_it_was_sent_are_kept(self):
        task = self.wrote(message(60, "Hello."), message(90.5, "The release is on Thursday."))
        self.assertEqual(self.row({"from": "chat", "quote": "release is on thursday"}, task=task), {
            "number": 1, "job": "acme", "kind": "chat", "client": None, "at": T0 + 90.5,
            "until": None, "side": None, "note": None, "statement": None,
            "message": str(1000 * T0 + 90500), "quote": "release is on Thursday", "title": None,
            "earliest": None})

    def test_every_message_of_this_chat_counts_and_none_of_another(self):
        task = self.wrote(message(60, "The release is on Thursday."), own(70, "It is on Friday."),
                          message(80, "Which one is it?"))
        self.wrote(message(90, "The other one is on Monday."), chat=OTHER_CHAT)
        for quote in ("release is on Thursday", "it is on Friday", "which one is it"):
            with self.subTest(quote=quote):
                self.assertEqual(self.row({"from": "chat", "quote": quote}, task=task)["kind"],
                                 "chat")
        self.assertEqual(self.refused({"from": "chat", "quote": "other one is on Monday"},
                                      task=task),
                         "The first thing that it rests on is not there.")

    def test_a_quote_does_not_go_on_from_one_message_to_the_next(self):
        task = self.wrote(message(60, "The release is"), message(61, "on Thursday, I think."))
        self.refused({"from": "chat", "quote": "release is on Thursday"}, task=task)

    def test_the_newest_message_with_the_words_counts_before_one_that_quotes_them(self):
        task = self.wrote(message(60, "It is on Thursday."), message(70, "It is on Thursday."),
                          message(80, "Sure?", quote="Ben Sample\nIt is on Thursday."))
        self.assertEqual(self.row({"from": "chat", "quote": "it is on Thursday"}, task=task)
                         ["message"], str(1000 * (T0 + 70)))

    def test_what_a_message_quotes_and_the_names_of_its_files_stand_in_the_chat(self):
        task = self.wrote(message(60, "Look.", quote="Ada Example\nIt is on Thursday.",
                                  files=["count of the shelves.xlsx", "two.pdf"]))
        for quote, there in (("it is on Thursday", "It is on Thursday"),
                             ("count of the shelves.xlsx", "count of the shelves.xlsx")):
            with self.subTest(quote=quote):
                self.assertEqual(self.row({"from": "chat", "quote": quote}, task=task)["quote"],
                                 there)

    def test_a_message_that_the_page_still_draws_is_not_there(self):
        task = self.wrote(message(60, "Hello."), message(70, "It is on Thursday.", author=""))
        self.refused({"from": "chat", "quote": "it is on Thursday"}, task=task)

    def test_what_its_author_took_back_is_not_there(self):
        task = self.wrote(message(60, "The release is on Thursday."), message(70, "Hello again."))
        self.wrote({**message(60, "", author=""), "gone": True})
        self.refused({"from": "chat", "quote": "release is on Thursday"}, task=task)

    def test_the_words_that_are_near_are_said_with_their_day_and_time(self):
        task = self.wrote(message(60, "The release is on Thursday."))
        self.assertEqual(
            self.refused({"from": "chat", "quote": "the release is on Friday"}, task=task),
            "The first thing that it rests on is not there. The chat has: \"The release is on "
            f"Thursday.\" at {self.by.at(T0 + 60):%Y-%m-%d %H:%M}.")


class WhatIsRefused(rests_case.Case):
    def test_nothing_at_all_is_no_fault(self):
        self.assertEqual(self.rows(), [])

    def test_eight_things_at_the_most(self):
        thing = {"from": "chat", "quote": "count of the north shelves"}
        self.assertEqual([row["number"] for row in self.rows(*[thing] * 8)], list(range(1, 9)))
        with self.assertRaises(Refused) as caught:
            self.rows(*[thing] * 9)
        self.assertEqual((caught.exception.status, caught.exception.code, str(caught.exception)),
                         (400, "too_long", "The reply rests on 9 things, and 8 are the most."))

    def test_the_first_that_is_not_there_is_named(self):
        good = {"from": "chat", "quote": "count of the north shelves"}
        for number, word in enumerate(("first", "second", "third", "fourth", "fifth", "sixth",
                                       "seventh", "eighth"), 1):
            given = [good] * (number - 1) + [{**good, "quote": "nobody wrote this"}] * 2
            with self.subTest(number=number):
                self.assertTrue(self.refused(*given[:8], number=number).startswith(
                    f"The {word} thing that it rests on is not there"))

    def test_a_thing_that_says_no_place_is_refused(self):
        for thing in ({}, {"quote": "a b c"}, {"from": "mail"}, {"from": ["chat"]}, "chat", None):
            with self.subTest(thing=thing):
                self.assertEqual(
                    self.refused(thing, code="bad_request"),
                    "The first thing that it rests on is from no place that is known: `from` is "
                    "chat, meeting, screen, note or statement.")

    def test_what_is_no_list_is_refused(self):
        for given in ({"from": "chat"}, "chat", 1):
            with self.subTest(given=given), self.assertRaises(Refused) as caught:
                rests.look_up(self.store, self.data, "acme", self.asked(), given, self.by)
            self.assertEqual((caught.exception.code, str(caught.exception)),
                             ("bad_request", "What the reply rests on is a list."))

    def test_a_quote_has_three_words_at_the_least_and_five_hundred_characters_at_the_most(self):
        for quote, says in (("north shelves", "a quote has three words at least"),
                            (None, "a quote has three words at least"),
                            ("a b " * 200, "the quote has 800 characters and may have 500")):
            for thing in ({"from": "chat"}, {"from": "meeting", "id": "x"},
                          {"from": "screen", "at": str(SCREEN)}, {"from": "note", "id": "x"}):
                with self.subTest(thing=thing, quote=quote):
                    self.assertEqual(
                        self.refused({**thing, "quote": quote}, code="bad_request"),
                        f"The first thing that it rests on cannot be looked up: {says}.")

    def test_a_value_that_is_no_text_is_refused_and_never_asked_of_the_records(self):
        for kind in ("meeting", "note", "statement"):
            for value in (None, "", 12, {"a": 1}, ["x"], "\ud800", "x\0"):
                with self.subTest(kind=kind, value=value):
                    self.assertIn(f"acme has no {kind} of that id",
                                  self.refused({"from": kind, "id": value, "quote": "a b c"}))
        words = "count of the north shelves"
        self.assertEqual(self.row({"from": "chat", "quote": words})["quote"], words)
        for quote in ({"a": words}, [words], 12):
            with self.subTest(quote=quote):
                self.refused({"from": "chat", "quote": quote}, code="bad_request")

    def test_no_refusal_repeats_what_was_given(self):
        for thing in ({"from": "meeting", "id": "SECRET", "quote": "SECRET a b"},
                      {"from": "note", "id": "SECRET", "quote": "SECRET a b"},
                      {"from": "statement", "id": "SECRET", "quote": "SECRET a b"},
                      {"from": "chat", "quote": "SECRET a b"},
                      {"from": "screen", "at": str(SCREEN), "quote": "SECRET a b"}):
            with self.subTest(thing=thing):
                self.assertNotIn("SECRET", self.refused(thing))
        for thing in ({"from": "SECRET"}, {"from": "screen", "at": "SECRET", "quote": "a b c"}):
            with self.subTest(thing=thing):
                self.assertNotIn("SECRET", self.refused(thing, code="bad_request"))


if __name__ == "__main__":
    unittest.main()
