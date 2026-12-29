"""The words of a meeting have a wording while it goes on as well: a text that stands for the words
so far, by which they are found again when more was said (`jobos.server.hearing`)."""

import hashlib
import json
import unittest

from jobos import files, ring
from jobos.server import clock, meetings, transcribe
from tests.care_records_case import P
from tests.test_fast_finding_asked import A_RECOGNIZER
from tests.test_fast_words_transcript import BEGAN, OfAMeeting, turn

MEETINGS = "/v1/owner/jobs/acme/meetings"
TOKEN = "the owner's token"

REFUSED = ("the meeting {} has other words now than those that were read: a recording of it was "
           "deleted, replaced or heard anew since, or one came late. Read its transcript again "
           "from the beginning")


def plan(number):
    return turn(10 + number, 12 + number, f"Point {number} of the plan.")


class Worded(OfAMeeting):
    """The meeting of six files, the periods 3 to 8, of which nothing was heard yet."""

    def setUp(self):
        super().setUp()
        self.service.settings = A_RECOGNIZER

    def goes_on(self, open=1):
        with self.store.transaction() as db:
            db.execute("UPDATE meetings SET open = ?", (open,))

    def wording(self):
        """What stands for the words so far."""
        return transcribe.wording(self.store, self.data, self.meeting(), True)

    def up_to(self, wording):
        """The numbers of the files that a wording names, None where it names none."""
        found = self.store.heard.up_to(self.meeting(), wording)
        return found if found is None else [round(file["start"] - BEGAN) // P for file in found]

    def said(self, *numbers):
        """Have one point of the plan be said in each of these files."""
        for number in numbers:
            self.say(number, plan(number))

    def anew(self):
        """Have every file of the meeting be heard again."""
        self.now += 1
        self.store.heard.anew("acme", self.meeting()["id"])
        self.files = [{**file, "anew_at": self.now} for file in self.files]


class TheWordsSoFar(Worded):
    def test_there_is_none_before_a_file_was_heard(self):
        self.assertIsNone(self.wording())
        self.fails(2, "The recognizer ended.")
        self.assertIsNone(self.wording(), "that file is tried once more")
        self.fails(2, "The recognizer ended.")
        self.assertIsNotNone(self.wording())

    def test_it_is_another_one_with_every_file_in_which_somebody_speaks(self):
        seen = []
        for number in range(6):
            self.said(number)
            seen.append(self.wording())
        self.assertEqual(len(set(seen)), 6)
        self.assertRegex(seen[0], "^[0-9a-f]{64}$")
        self.assertEqual([self.up_to(one) for one in seen],
                         [list(range(number + 1)) for number in range(6)])

    def test_that_of_a_meeting_of_which_every_file_was_heard_is_as_it_always_was(self):
        """A statement names the wording that it was read with, so none that is kept may change its
        form: the starts of the files with words, each with the digest of what was said in it."""
        self.said(0, 1, 3, 4)
        self.quiet(2, 5)
        spoken = [[file["start"], self.row(file)["digest"]]
                  for number, file in enumerate(self.files) if number not in (2, 5)]
        written = json.dumps(spoken, separators=(",", ":")).encode()
        self.assertEqual(self.wording(), hashlib.sha256(written).hexdigest())
        self.quiet(0, 1, 3, 4)
        written = json.dumps([[BEGAN, None]], separators=(",", ":")).encode()
        self.assertEqual(self.wording(), hashlib.sha256(written).hexdigest())

    def test_a_silent_file_behind_the_words_leaves_it(self):
        self.said(0, 1)
        before = self.wording()
        self.quiet(2, 3)
        self.assertEqual((self.wording(), self.up_to(before)), (before, [0, 1, 2, 3]))
        self.said(4)
        self.assertNotEqual(self.wording(), before)
        self.assertEqual(self.up_to(before), [0, 1, 2, 3])

    def test_a_file_that_waits_at_the_end_is_none_of_the_words_so_far(self):
        self.said(0, 1)
        before = self.wording()
        self.fails(2, "The recognizer ended.")
        self.assertEqual((self.wording(), self.up_to(before)), (before, [0, 1]))

    def test_a_late_file_in_the_middle_changes_the_wording(self):
        """From when it is there: until it is heard, nobody knows what was said in it."""
        self.said(0, 2)
        with_a_hole = self.wording()
        self.said(1)
        with_its_words = self.wording()
        self.assertNotEqual(with_a_hole, with_its_words)
        self.assertIsNone(self.up_to(with_a_hole))
        late = self.deliver(self.client, BEGAN + P + 100, None, ring.AUDIO)
        self.assertNotIn(self.wording(), (with_a_hole, with_its_words, None))
        self.assertIsNone(self.up_to(with_its_words))
        self.keep(self.store.segment(self.client.id, late), [])
        self.assertEqual(self.wording(), with_its_words, "nobody spoke in it")

    def test_a_stretch_without_words_counts_with_why_it_has_none(self):
        """A record can say that five minutes are missing. Once they are there it is another one
        that is to be written, also where nobody spoke in them."""
        self.said(0, 2)
        seen = [self.wording()]
        self.fails(1, "The recognizer ended.", "The recognizer ended.")
        seen.append(self.wording())
        self.anew()
        self.said(0, 2)
        self.quiet(1)
        seen.append(self.wording())
        self.assertEqual(len(set(seen)), 3, "it waits, it has failed, nobody spoke in it")
        for gone in seen[:2]:
            self.assertIsNone(self.up_to(gone))

    def test_which_file_has_no_words_counts_as_well(self):
        self.said(0, 3)
        self.fails(1, "It ended.", "It ended.")
        self.quiet(2)
        first = self.wording()
        self.anew()
        self.said(0, 3)
        self.fails(2, "It ended.", "It ended.")
        self.quiet(1)
        self.assertNotEqual(self.wording(), first)

    def test_the_last_file_that_has_failed_for_good_is_one_of_them(self):
        self.said(0)
        before = self.wording()
        self.fails(1, "It ended.", "It ended.")
        self.assertNotEqual(self.wording(), before)
        self.assertEqual((self.up_to(before), self.up_to(self.wording())), ([0], [0, 1]))

    def test_a_run_of_files_that_ends_with_one_that_waits_is_named_by_no_wording(self):
        """The words of three files with a hole between them are not those of the first two."""
        self.said(0, 2)
        begins = [[self.files[0]["start"], self.row(self.files[0])["digest"]],
                  [self.files[1]["start"], "waits"]]
        written = json.dumps(begins, separators=(",", ":")).encode()
        self.assertIsNone(self.up_to(hashlib.sha256(written).hexdigest()))
        self.assertEqual(self.up_to(self.wording()), [0, 1, 2])


class WhoIsToldOfThem(Worded):
    def setUp(self):
        super().setUp()
        self.listening()
        self.said(0, 1)

    def list(self, query=""):
        status, answer = self.ask("GET", MEETINGS + query, TOKEN)
        self.assertEqual(status, 200)
        return answer["meetings"]

    def one(self, query="", status=200):
        found, answer = self.ask("GET", f"{MEETINGS}/{self.meeting()['id']}{query}", TOKEN)
        self.assertEqual(found, status, answer)
        return answer

    def test_who_knows_of_open_meetings_is_told_the_wording_of_the_words_that_are_there(self):
        for open, given in ((1, []), (0, [None])):
            self.goes_on(open)
            with self.subTest(open=open):
                [listed] = self.list("?open=1")
                self.assertEqual((listed["wording"], listed["transcript"], listed["so_far"]),
                                 (self.wording(), "waiting", bool(open)))
                self.assertEqual(self.one("?open=1")["meeting"], listed)
                self.assertEqual([one["wording"] for one in self.list()], given)
                self.assertIsNone(self.one()["meeting"]["wording"])

    def test_nobody_is_told_of_one_before_there_are_words(self):
        self.anew()
        self.assertEqual([one["wording"] for one in self.list("?open=1")], [None])
        self.assertIsNone(self.one("?open=1")["meeting"]["wording"])

    def test_a_reading_in_parts_stays_the_same_while_the_meeting_grows(self):
        self.goes_on()
        first = self.one("?open=1")
        named = first["meeting"]["wording"]
        self.assertEqual([one["text"] for one in first["turns"]],
                         ["Point 0 of the plan.", "Point 1 of the plan."])
        self.now += 60
        self.say(2, turn(0, 1, "Not to be shown."))
        for query in (f"?open=1&wording={named}", f"?wording={named}&open=1&start=7"):
            self.assertEqual(self.one(query), {**first, "meeting": {
                **first["meeting"], "said_until": BEGAN + 2 * P}})
        now = self.one("?open=1")
        self.assertEqual((len(now["turns"]), now["meeting"]["said_until"]), (3, BEGAN + 3 * P))
        self.assertNotEqual(now["meeting"]["wording"], named)

    def test_no_word_of_the_next_file_shows_where_the_two_files_meet(self):
        self.say(1, turn(290, 299.5, "And then we"))
        named = self.one("?open=1")["meeting"]["wording"]
        self.say(2, turn(0, 2, "go home."))
        self.assertEqual(self.one("?open=1")["turns"][-1]["text"], "And then we go home.")
        last = self.one(f"?open=1&wording={named}")["turns"][-1]
        self.assertEqual((last["text"], last["end"]), ("And then we", BEGAN + P + 299.5))

    def test_a_silent_file_since_moves_the_moment_up_to_which_these_are_all_the_words(self):
        named = self.one("?open=1")["meeting"]["wording"]
        self.quiet(2)
        self.said(3)
        given = self.one(f"?open=1&wording={named}")
        self.assertEqual((given["meeting"]["wording"], given["meeting"]["said_until"],
                          len(given["turns"]), given["missing"]), (named, BEGAN + 3 * P, 2, []))

    def test_a_stretch_without_words_is_told_with_the_words_that_it_lies_in(self):
        self.said(3)
        first = self.one("?open=1")
        self.assertEqual([one["start"] for one in first["missing"]], [BEGAN + 2 * P])
        self.fails(4, "It ended.", "It ended.")
        self.assertEqual(len(self.one("?open=1")["missing"]), 2)
        self.assertEqual(self.one(f"?open=1&wording={first['meeting']['wording']}"), first)

    def test_words_that_are_others_by_now_are_refused(self):
        for why, change in (
                ("one file is heard anew", lambda: self.say(0, turn(1, 2, "Something else."))),
                ("there is one word more", lambda: self.say(1, plan(1), turn(20, 21, "Yes."))),
                ("one comes late", lambda: self.deliver(self.client, BEGAN + 100, None,
                                                        ring.AUDIO)),
                ("somebody asks for all of them anew", self.anew),
                ("one is delivered with other bytes", lambda: self.deliver(
                    self.client, BEGAN, None, ring.AUDIO, 200)),
                ("one is deleted", lambda: self.delete(BEGAN + P + 10, BEGAN + P + 20))):
            with self.subTest(why=why):
                named = self.one("?open=1")["meeting"]["wording"]
                self.one(f"?open=1&wording={named}")
                change()
                self.assertEqual(self.one(f"?open=1&wording={named}", 409), {
                    "error": "other_words", "message": REFUSED.format(self.meeting()["id"])})
            if why == "somebody asks for all of them anew":
                self.said(0, 1)

    def test_what_is_no_wording_of_the_meeting_is_refused(self):
        named = self.wording()
        for other in (named.upper(), named[:-1], "0" * 64, "x"):
            with self.subTest(other=other):
                self.assertEqual(self.one(f"?open=1&wording={other}", 409)["error"],
                                 "other_words")

    def test_who_does_not_know_of_open_meetings_is_given_no_words_for_a_wording_either(self):
        named = self.wording()
        self.quiet(2, 3, 4)
        for open, whole in ((1, False), (0, False), (1, True), (0, True)):
            if whole:
                self.quiet(5)
            self.goes_on(open)
            with self.subTest(open=open, whole=whole):
                answer = self.one(f"?wording={named}")
                given = whole and not open
                self.assertEqual((len(answer["turns"]), answer["meeting"]["wording"],
                                  "said_until" in answer["meeting"]),
                                 (2 if given else 0, named if given else None, False))

    def test_the_marks_of_a_meeting_go_by_all_of_its_words(self):
        """Also in the answer that has fewer. Whether the words of a meeting were read says
        something of the meeting, and nothing of this answer."""
        self.quiet(2, 3, 4, 5)
        named = self.wording()
        self.store.statements.write("acme", {
            "writer": "chat", "meeting": self.meeting()["id"], "wording": named, "whole": True,
            "statements": []}, self.data, clock.by_zone("acme", None))
        self.assertEqual(self.one("?open=1")["meeting"]["statements"], "read")
        self.say(3, turn(1, 2, "One more thing."))
        now = self.one("?open=1")["meeting"]
        then = self.one(f"?open=1&wording={named}")["meeting"]
        self.assertEqual((now["statements"], then["statements"]), ("older", "older"))
        self.assertEqual({**then, "wording": now["wording"], "said_until": now["said_until"]}, now)
        self.assertEqual((then["wording"], then["said_until"]), (named, BEGAN + 3 * P))


class WhatIsReadForStatements(Worded):
    """Statements are taken from a meeting that is over and of which every file was heard, whatever
    wording it has before that."""

    def setUp(self):
        super().setUp()
        self.listening()
        now, self.now = self.now, BEGAN - 3600
        self.store.job_settings.change("acme", {"read_meetings": True}, "page")
        self.now = now
        self.said(0, 1)
        self.quiet(2, 3, 4, 5)
        self.written("meeting", "The plan", meeting=self.meeting()["id"],
                     input=self.meeting()["sound"])

    def to_read(self):
        [listed] = self.ask("GET", MEETINGS + "?open=1", TOKEN)[1]["meetings"]
        self.assertEqual((listed["record"], listed["wording"] is None), ("current", False))
        return listed["to_read"]

    def test_a_meeting_is_to_be_read_once_it_is_over_and_no_file_of_it_waits(self):
        self.assertIs(self.to_read(), True)
        self.goes_on()
        self.assertIs(self.to_read(), False)
        self.goes_on(0)
        self.store.mark_meeting("acme", self.meeting()["id"], "waiting")
        self.assertIs(self.to_read(), False)

    def test_no_words_are_quoted_from_what_there_is_so_far(self):
        named = self.wording()
        self.assertEqual(len(transcribe.read_as(self.store, self.data, self.meeting(), named)), 2)
        self.say(3, turn(1, 2, "One more thing."))
        self.assertIsNone(transcribe.read_as(self.store, self.data, self.meeting(), named),
                          "these are no longer all of its words")
        self.goes_on()
        self.assertIsNone(transcribe.read_as(self.store, self.data, self.meeting(),
                                             self.wording()))


class OfATranscriptThatWasMadeAsAWhole(Worded):
    """An earlier JobOS made it, and its words are in its own file alone."""

    TURNS = [{"start": BEGAN + 1.0, "end": BEGAN + 2.0, "side": "them", "text": "Good morning."}]

    def setUp(self):
        super().setUp()
        self.listening()
        self.path = transcribe.kept(self.data, "acme", self.meeting()["id"])[0]
        files.write_json(self.path, {"input": self.meeting()["sound"], "turns": self.TURNS,
                                     "engine": "example"})
        self.store.mark_meeting("acme", self.meeting()["id"], "ready")
        self.whole = hashlib.sha256(self.path.read_bytes()).hexdigest()

    def one(self, query):
        return self.ask("GET", f"{MEETINGS}/{self.meeting()['id']}?open=1{query}", TOKEN)

    def test_it_is_found_by_the_digest_of_its_file(self):
        self.assertEqual(self.wording(), self.whole)
        status, answer = self.one(f"&wording={self.whole}")
        self.assertEqual((status, answer), self.one(""))
        self.assertEqual((status, answer["turns"], answer["meeting"]["wording"]),
                         (200, self.TURNS, self.whole))
        self.assertEqual(self.one(f"&wording={'0' * 64}")[0], 409)

    def test_it_is_none_of_the_meetings_words_once_a_file_is_heard_by_itself(self):
        self.deliver(self.client, BEGAN + P + 100, None, ring.AUDIO)
        self.assertEqual((self.stands()[0], self.wording()), ("waiting", None))
        self.said(0)
        self.assertNotIn(self.wording(), (None, self.whole))
        self.assertEqual(self.one(f"&wording={self.whole}")[0], 409)


class TheFunctionsForTheCommands(Worded):
    def test_the_two_take_open_as_before_and_have_no_key_more_without_a_wording(self):
        self.said(0, 1)
        self.goes_on()
        [listed] = meetings.listed(self.store, "acme", None, None, A_RECOGNIZER, True)
        self.assertEqual(listed["wording"], self.wording())
        shown = transcribe.shown(self.store, self.data, "acme", listed["id"], A_RECOGNIZER, True)
        self.assertEqual(set(shown), {"meeting", "engine", "model", "language", "made_at", "turns",
                                      "missing"})
        self.assertEqual(shown["meeting"], listed)


if __name__ == "__main__":
    unittest.main()
