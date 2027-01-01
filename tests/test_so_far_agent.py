"""What an agent is told of a meeting that may still be going on: that it goes so far, up to when
its words can be read, and that nothing is written of it yet. The tools ask the server of the test,
and an answer without the server's new words is that of an older server."""

import json
import unittest
from unittest import mock

from jobos import ring
from jobos.hermes_plugin import schemas, statements, tools
from jobos.server import engines, hearing
from tests.test_fast_words_told import CUT, NOTHING, TOKEN, could_not
from tests.test_fast_words_transcript import BEGAN, OfAMeeting, turn
from tests.test_hermes_plugin_evening import SKILL, Context, load

P = ring.PERIOD
DAY = "2026-03-14"

PART = ("Part {} of {}. `me` is the person at the recorded computer, `them` the others in the "
        "meeting.")
GOES_ON = "This meeting may still be going on. These are its words up to {}."
MORE = "These are its words up to {}, and more of its sound waits to be made into words."
NO_WORDS = "No words of this meeting are there yet."
YET = ("This meeting may still be going on. Its sound was listened to up to {}, and later words "
       "come some minutes after they were said.")
LISTENED = "Its sound was listened to up to {}, and more of it waits to be made into words."
ENDED = "The last call of this meeting ended at {}"
WHOLE = ", and no more words of it are to come."
ANOTHER = " If another call follows soon, it becomes a part of this meeting."
MADE = "this stretch is being made into words"
NOT_YET = ("The transcript of this meeting is not made yet. The JobOS server makes it; ask again "
           "in a few minutes.")
NO_RECORD = ("This meeting may still be going on, so no record of it was written. Ask again a "
             "quarter of an hour after it has ended.")
TO_COME = ("The last call of this meeting has ended, and some of its words are still to come. So "
           "no record of it was written. Ask again in a few minutes.")
UNREAD = ("The transcript of this meeting was not read in this chat, so no record of it was "
          "written. jobos_transcript gives it.")
AGAIN = ("You have read this meeting while more of its words were to come. Read its transcript "
         "again from part 1, and write the record from that.")


class SoFar(OfAMeeting):
    """The six recordings of a call from 10:30 to 11:00, by the clock of a job in UTC. The records
    end it at 11:05, because the recording that comes next belongs to it as well."""

    def setUp(self):
        super().setUp()
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.service.owner_token = TOKEN
        self.listening()
        token = self.tmp / "owner-token"
        token.write_text(TOKEN, encoding="utf-8")
        self.settings = {"job": "acme", "token_file": str(token),
                         "server": f"http://127.0.0.1:{self.port}"}
        tools.READ.clear()
        self.addCleanup(tools.READ.clear)
        self.lacks = None       # what recognition lacks on the server
        patch = mock.patch.object(engines, "choose", lambda settings: (None, self.lacks))
        patch.start()
        self.addCleanup(patch.stop)
        with self.store.transaction() as db:        # what comes after the call is not there yet
            for table in ("sound", "segments"):
                db.execute(f"DELETE FROM {table} WHERE start >= ?", (BEGAN + 6 * P,))
        self.goes()

    def goes(self, open=True, sound="a" * 64, periods=7):
        self.store.set_meetings("acme", self.client.id, BEGAN, [
            {"start": BEGAN, "end": BEGAN + periods * P, "sound": sound, "open": open}])

    def heard_up_to(self, count, turns=lambda number: [turn(10, 12, f"file {number}")]):
        for number in range(count):
            self.say(number, *turns(number))

    def tool(self, name, **args):
        context = Context(self.settings)
        load(context)
        return json.loads(context.tools[name][2](args))

    def call(self, **args):
        return self.tool("jobos_transcript", meeting=self.meeting()["id"], **args)

    def reports(self, since, ended, client=None):
        """The computer tells of its last call, in seconds after 10:30."""
        self.service.status(client or self.client, {"call": {
            "since": BEGAN + since, "ended": ended and BEGAN + ended}})

    def listed(self):
        [meeting] = self.tool("jobos_meetings", day=DAY)["meetings"]
        return meeting

    def remember(self):
        return self.tool("jobos_remember", kind="meeting", title="The call", text="It was short.",
                         meeting=self.meeting()["id"])


class InTheList(SoFar):
    def test_an_open_meeting_is_said_to_be_so_far(self):
        """With the end of the sound that is there. The end in the records lies ahead, and no tool
        names it."""
        self.heard_up_to(5)
        told = self.listed()
        self.assertEqual(
            {key: told.get(key) for key in ("from", "to", "minutes", "transcript", "so_far",
                                            "words_until")},
            {"from": f"{DAY}T10:30:00", "to": f"{DAY}T11:00:00", "minutes": 30,
             "transcript": "waiting", "so_far": True, "words_until": f"{DAY}T10:55:00"})
        self.say(5)
        told = self.listed()
        self.assertEqual((told["transcript"], told["so_far"], told["words_until"]),
                         ("ready", True, f"{DAY}T11:00:00"))

    def test_before_its_first_words_it_has_no_time_of_them(self):
        told = self.listed()
        self.assertEqual((told["so_far"], told["transcript"]), (True, "waiting"))
        self.assertNotIn("words_until", told)
        for number in range(6):
            self.fails(number, CUT, CUT)
        told = self.listed()
        self.assertEqual((told["transcript"], told["reason"]), ("failed", CUT))
        self.assertNotIn("words_until", told, "there are none")
        self.assertEqual(self.call()["transcript"], "failed")

    def test_an_end_is_given_to_the_nearest_minute(self):
        """A recording can have a little less sound than its five minutes."""
        name = self.files[5]["name"]
        self.store.note_sound(
            self.client.id, "acme", name, self.files[5]["start"], self.files[5]["sha256"],
            {"far": 900_000, "near": 0, "seconds": 298.8})
        self.heard_up_to(4)
        self.say(4, turn(1, 2, "yes"), seconds=299.1)
        told = self.listed()
        self.assertEqual((told["to"], told["minutes"], told["words_until"]),
                         (f"{DAY}T11:00:00", 30, f"{DAY}T10:55:00"))
        answer = self.call()
        self.assertTrue(answer["note"].startswith(GOES_ON.format("10:55")), answer["note"])
        self.assertEqual((answer["to"], answer["words_until"]), (told["to"], told["words_until"]))

    def test_words_that_are_still_to_come_are_told_once_the_mark_has_gone(self):
        self.heard_up_to(5)
        self.goes(open=False)
        told = self.listed()
        self.assertNotIn("so_far", told)
        self.assertEqual((told["transcript"], told["words_until"]),
                         ("waiting", f"{DAY}T10:55:00"))

    def test_a_meeting_whose_words_are_all_there_is_told_as_by_an_older_server(self):
        self.goes(open=False, periods=6)
        self.heard_up_to(6)
        new = self.listed(), self.call()
        about = tools.Server.about_job

        def older(server, what, *more, **query):
            """An older server passes over what it does not know, and says nothing of it."""
            query.pop("open", None)
            answer = json.loads(about(server, what, *more, **query))
            for meeting in answer.get("meetings", [answer.get("meeting", {})]):
                self.assertNotIn("so_far", meeting)
            return json.dumps(answer).encode()

        with mock.patch.object(tools.Server, "about_job", older):
            self.assertEqual((self.listed(), self.call()), new)
            self.goes()
            self.assertEqual(self.tool("jobos_meetings", day=DAY)["meetings"], [])


class InTheWords(SoFar):
    def test_the_words_that_are_there_are_given_with_how_far_they_go(self):
        self.heard_up_to(4)
        answer = self.call()
        self.assertEqual(answer["text"].splitlines(), [
            "10:30:10 them: file 0", "10:35:10 them: file 1", "10:40:10 them: file 2",
            "10:45:10 them: file 3"])
        self.assertEqual(answer["note"], f"{GOES_ON.format('10:50')} {PART.format(1, 1)}")
        self.assertEqual((answer["so_far"], answer["to"], answer["words_until"]),
                         (True, f"{DAY}T11:00:00", f"{DAY}T10:50:00"))

    def test_every_part_says_so(self):
        self.heard_up_to(6, turns=lambda number: [turn(at, at + 5, "a sentence of the meeting")
                                                  for at in range(0, 300, 10)])
        with mock.patch.object(tools, "PART_CHARACTERS", 4000):
            for part in (1, 2):
                with self.subTest(part=part):
                    self.assertTrue(self.call(part=part)["note"].startswith(
                        f"{GOES_ON.format('11:00')} Part {part} of 2."))

    def test_a_hole_is_said_in_every_place_that_gives_words(self):
        """One that waits is told apart from one that failed, of which a record has to speak."""
        self.assertEqual(tools.BEING_MADE, hearing.BEING_MADE)
        self.say(0, turn(10, 12, "file 0"))
        self.fails(1, CUT)
        self.fails(2, CUT, CUT)
        self.say(3, turn(10, 12, "file 3"))
        answer = self.call()
        self.assertEqual(answer["text"].splitlines(), [
            "10:30:10 them: file 0", f"10:35 to 10:40: {MADE}",
            f"10:40 to 10:45: {could_not(CUT)}", "10:45:10 them: file 3"])
        self.assertTrue(answer["note"].endswith(
            " 5 minutes of this meeting could not be made into words, 10:40 to 10:45. Say so in "
            "what you write of it."), answer["note"])

    def test_where_nothing_was_made_out_so_far_the_words_are_said_to_be_still_to_come(self):
        """Somebody can have talked since the first minute. Else the agent would tell a person that
        nothing was said. It is so of a meeting that is over too, while some of its sound waits."""
        self.say(0)
        answer = self.call()
        self.assertEqual((answer["text"], answer["note"]),
                         ("", f"{NO_WORDS} {YET.format('10:35')}"))
        self.fails(1, CUT, CUT)
        self.say(2)
        self.assertEqual(self.call()["note"], (
            f"{NO_WORDS} {YET.format('10:45')} 5 minutes of this meeting could not be made into "
            "words, 10:35 to 10:40. Say so in what you write of it."))
        self.goes(open=False)
        self.assertTrue(self.call()["note"].startswith(f"{NO_WORDS} {LISTENED.format('10:45')} 5 "))

    def test_before_its_first_words_the_agent_is_asked_to_come_back(self):
        self.assertEqual(self.call(), {"error": NOT_YET, "transcript": "waiting"})

    def test_the_words_stay_when_the_mark_goes_and_say_that_more_of_them_come(self):
        self.heard_up_to(5)
        self.goes(open=False)
        answer = self.call()
        self.assertEqual(len(answer["text"].splitlines()), 5)
        self.assertTrue(answer["note"].startswith(f"{MORE.format('10:55')} Part 1 of 1."))
        self.assertNotIn("so_far", answer)
        self.assertEqual(answer["words_until"], f"{DAY}T10:55:00")

    def test_words_are_given_as_well_where_the_recognizer_is_gone(self):
        self.heard_up_to(5)
        self.lacks = "No recognizer is installed."
        told, answer = self.listed(), self.call()
        self.assertEqual((told["transcript"], told["reason"]), ("unavailable", self.lacks))
        self.assertTrue(answer["note"].startswith(GOES_ON.format("10:55")), answer)


class TheCallHasEnded(SoFar):
    """The mark of a meeting that may still be going on stays for some minutes after a call. A run
    that writes the record then is not to take the call for one that goes on."""

    def remark(self, **args):
        """What the note says before it counts the parts."""
        answer = self.call(**args)
        self.assertTrue(answer["so_far"])
        return answer["note"].partition(" Part ")[0]

    def test_it_is_said_to_have_ended_and_what_would_still_change_the_meeting(self):
        self.heard_up_to(5)
        self.reports(20, 23 * 60)
        self.assertEqual(self.remark(), ENDED.format("10:53") + WHOLE + ANOTHER)

    def test_every_part_says_so(self):
        self.heard_up_to(6, turns=lambda number: [turn(at, at + 5, "a sentence of the meeting")
                                                  for at in range(0, 300, 10)])
        self.reports(20, 23 * 60)
        with mock.patch.object(tools, "PART_CHARACTERS", 4000):
            for part in (1, 2):
                self.assertEqual(self.remark(part=part), ENDED.format("10:53") + WHOLE + ANOTHER)

    def test_words_that_are_still_to_come_of_it_are_told(self):
        """Up to its end, or of a recording before that."""
        self.heard_up_to(4)
        self.reports(20, 23 * 60)
        self.assertEqual(self.remark(),
                         f"{ENDED.format('10:53')}. {MORE.format('10:50')}{ANOTHER}")
        self.say(5)
        self.assertEqual(self.remark(),
                         f"{ENDED.format('10:53')}. {MORE.format('11:00')}{ANOTHER}")
        self.say(4)
        self.assertEqual(self.remark(), ENDED.format("10:53") + WHOLE + ANOTHER)

    def test_nothing_was_said_in_it_only_once_it_was_heard_to_its_end(self):
        self.heard_up_to(4, turns=lambda number: [])
        self.reports(20, 23 * 60)
        self.assertEqual(self.remark(), (
            f"{NO_WORDS} {ENDED.format('10:53')}. {LISTENED.format('10:50')}{ANOTHER}"))
        self.say(4)
        self.assertEqual(self.remark(), f"{ENDED.format('10:53')}{WHOLE}{ANOTHER} {NOTHING}")

    def test_a_recording_behind_it_that_waits_has_no_word_of_it(self):
        self.heard_up_to(4)
        self.say(5)
        self.reports(20, 19 * 60)
        self.assertEqual(self.remark(), ENDED.format("10:49") + WHOLE + ANOTHER)

    def test_none_is_to_come_of_a_recording_that_failed_for_good(self):
        self.heard_up_to(5)
        self.fails(2, CUT, CUT)
        self.reports(20, 23 * 60)
        self.assertEqual(self.remark(), ENDED.format("10:53") + WHOLE + ANOTHER)
        self.assertIn("5 minutes of this meeting could not be made into words", self.call()["note"])

    def test_the_server_tells_it_beside_the_mark_and_to_nobody_without_it(self):
        def told(**query):
            answer = self.service.meetings("acme", query, self.meeting()["id"])
            return answer["meeting"].get("so_far"), answer["meeting"].get("hung_up")

        self.heard_up_to(6)
        self.reports(20, 23 * 60)
        self.assertEqual((told(open=["1"]), told()), ((True, BEGAN + 23 * 60), (None, None)))
        self.goes(open=False, periods=6)
        self.assertEqual(told(open=["1"]), (False, None))

    def recorded(self):
        """The record is written of the words that are there. What the list says then."""
        meeting = self.meeting()
        self.store.notes.write("acme", {
            "kind": "meeting", "title": "The call", "text": "It was short.",
            "meeting": meeting["id"], "input": meeting["sound"],
            "wording": self.store.heard.wording(meeting)})
        listed = self.listed()
        self.assertEqual((listed["so_far"], listed["record"]), (True, "current"))
        return listed.get("call_ended")

    def test_the_list_says_so_where_the_record_has_all_of_the_call(self):
        """For the record of the day, which would say for good that the meeting goes on."""
        self.heard_up_to(5)
        self.assertIsNone(self.recorded())
        self.reports(20, 23 * 60)
        self.assertIs(self.recorded(), True)
        self.say(5, turn(10, 12, "and now something else"))
        self.assertEqual((self.listed()["record"], self.listed().get("call_ended")),
                         ("older", None))
        self.assertIs(self.recorded(), True)

    def test_the_list_does_not_where_words_of_it_are_still_to_come(self):
        self.heard_up_to(3)
        self.reports(20, 23 * 60)
        self.assertIsNone(self.recorded(), "the last minutes are not there")
        self.say(5)
        self.assertIsNone(self.recorded(), "two recordings before the end wait")
        self.say(3)
        self.say(4)
        self.assertIs(self.recorded(), True)
        self.reports(24 * 60, None)
        self.assertIsNone(self.recorded(), "another call has begun")

    def test_nor_where_the_recording_with_its_end_has_not_come(self):
        with self.store.transaction() as db:
            for table in ("sound", "segments"):
                db.execute(f"DELETE FROM {table} WHERE start >= ?", (BEGAN + 4 * P,))
        self.heard_up_to(4)
        self.reports(20, 23 * 60)
        self.assertIsNone(self.recorded())
        self.reports(20, 19 * 60)
        self.assertIs(self.recorded(), True)

    def test_who_does_not_know_of_open_meetings_is_not_told_it(self):
        self.heard_up_to(5)
        self.reports(20, 23 * 60)
        told = [self.service.meetings("acme", query)["meetings"]
                for query in ({"open": ["1"]}, {})]
        self.assertEqual([[one.get("call_ended") for one in listed] for listed in told],
                         [[True], []])
        for query, ended in (({"open": ["1"]}, True), ({}, None)):
            one = self.service.meetings("acme", query, self.meeting()["id"])["meeting"]
            self.assertIs(one.get("call_ended"), ended)

    def test_the_computer_can_be_off_since(self):
        self.heard_up_to(5)
        self.reports(20, 23 * 60)
        with mock.patch.object(self.store, "clock", lambda: self.now + 3600):
            self.assertEqual(self.remark(), ENDED.format("10:53") + WHOLE + ANOTHER)

    def test_of_a_call_that_goes_on_the_words_are_as_before(self):
        """So they are where another one has begun, and where nobody knows of one that ended."""
        self.heard_up_to(5)
        goes_on = GOES_ON.format("10:55")
        self.assertEqual(self.remark(), goes_on)
        self.reports(20, None)
        self.assertEqual(self.remark(), goes_on)
        with mock.patch.object(self.store, "clock", lambda: self.now + 3600):
            self.assertEqual(self.remark(), goes_on, "the computer is off, and did not say it")
        self.reports(20, 23 * 60)
        self.reports(24 * 60, None)
        self.assertEqual(self.remark(), goes_on)

    def test_a_ring_that_nobody_answered_was_no_call_of_the_meeting(self):
        self.heard_up_to(5)
        self.reports(20 * 60, 20 * 60 + 40)
        self.assertEqual(self.remark(), GOES_ON.format("10:55"))

    def test_nothing_is_said_of_it_once_the_meeting_is_over(self):
        self.goes(open=False, periods=6)
        self.heard_up_to(6)
        self.reports(20, 23 * 60)
        answer = self.call()
        self.assertEqual(answer["note"], PART.format(1, 1))
        self.assertNotIn("so_far", answer)

    def test_an_older_server_does_not_tell_it(self):
        about, told = tools.Server.about_job, []

        def older(server, what, *more, **query):
            answer = json.loads(about(server, what, *more, **query))
            told.append(answer.get("meeting", {}).pop("hung_up", None))
            return json.dumps(answer).encode()

        self.heard_up_to(5)
        self.reports(20, 23 * 60)
        with mock.patch.object(tools.Server, "about_job", older):
            self.assertEqual(self.remark(), GOES_ON.format("10:55"))
        self.assertIn(BEGAN + 23 * 60, told)


class InParts(SoFar):
    """A meeting that grows while an agent reads it part by part."""

    TURNS = [turn(at, at + 5, "a sentence of the meeting") for at in range(0, 300, 10)]

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(tools, "PART_CHARACTERS", 1500)
        patch.start()
        self.addCleanup(patch.stop)
        self.heard_up_to(3, turns=lambda number: self.TURNS)

    def test_words_that_come_behind_do_not_disturb_a_reading(self):
        """Nor does the sound that they were made from, with which the meeting is another one."""
        first = self.call()
        self.assertEqual(first["parts"], 3)
        self.say(3, *self.TURNS)
        self.goes(sound="b" * 64)
        second = self.call(part=2)
        self.assertEqual((second.get("part"), second.get("parts")), (2, 4), second)
        self.assertEqual(second["words_until"], f"{DAY}T10:50:00")

    def test_a_reading_goes_on_to_the_end_when_the_last_words_have_come(self):
        """It is one of the whole meeting then, and a record can be written from it."""
        self.call()
        self.goes(open=False, sound="b" * 64)
        for number in (3, 4, 5):
            self.say(number)
        self.assertNotIn("words_until", self.call(part=2))
        self.assertNotIn("error", self.remember())


class InTheRecord(SoFar):
    def refused(self, sentence, **more):
        self.assertEqual(self.remember(), {"error": sentence, **more})
        self.assertEqual(self.store.notes.listed("acme")[0], [])

    def test_a_meeting_that_may_go_on_gets_no_record(self):
        """Whether it was read or not, and also where every word of it is there."""
        self.heard_up_to(6)
        self.refused(NO_RECORD)
        self.call()
        self.refused(NO_RECORD)

    def test_nor_does_one_whose_words_are_not_all_there(self):
        """It is over, and what it waits for are its words."""
        self.heard_up_to(5)
        self.goes(open=False)
        self.call()
        self.refused(NOT_YET, transcript="waiting")

    def test_what_else_stands_in_the_way_is_said_first(self):
        """Without a recognizer no more words come, whether the meeting goes on or not."""
        self.heard_up_to(5)
        self.lacks = "No recognizer is installed."
        for read in (False, True):
            if read:
                self.call()
            self.assertEqual(self.remember().get("transcript"), "unavailable")
            self.assertIn(self.lacks, self.remember()["error"])

    def test_nobody_writes_a_record_from_the_words_that_were_there_so_far(self):
        """Although all of them are there by now, and also where no more sound has come."""
        self.heard_up_to(4)
        self.call()
        self.goes(open=False)
        for number in (4, 5):
            self.say(number)
        for _ in range(2):
            self.refused(AGAIN)
        self.assertNotIn("words_until", self.call())
        self.assertNotIn("error", self.remember())

    def test_a_meeting_that_was_read_as_a_whole_and_goes_on_has_to_be_read_again(self):
        self.heard_up_to(6)
        self.goes(open=False)
        self.call()
        self.goes()
        self.call()
        self.goes(open=False)
        self.refused(AGAIN)

    def test_no_statement_is_written_from_the_words_so_far_either(self):
        """The server holds a quote against the transcript of a meeting that is over, and the chat
        has to have read all of its words."""
        def add():
            return json.loads(statements.add({**self.settings, "writer": "chat"}, {
                "meeting": self.meeting()["id"], "statements": [
                    {"kind": "fact", "text": "It has a third part.", "quote": "this is file 3"}]}))

        self.heard_up_to(5, lambda number: [turn(10, 12, f"this is file {number}")])
        self.call()
        self.assertEqual(add()["code"], "no_transcript")
        self.say(5, turn(10, 12, "and that was all of it"))
        self.goes(open=False)
        self.assertEqual(add()["code"], "other_words")
        self.call()
        self.assertEqual(add()["added"], 1)


class RightAfterTheCall(SoFar):
    """A person asks for the record once they have hung up. The mark stays for some minutes more,
    but the computer has told that the last call ended."""

    def setUp(self):
        super().setUp()
        self.heard_up_to(5)
        self.reports(20, 23 * 60)

    def says(self, sentence):
        self.assertEqual(self.remember(), {"error": sentence})
        self.assertEqual(self.store.notes.listed("acme")[0], [])

    def test_the_record_is_written_from_all_of_its_words(self):
        self.assertTrue(self.call()["so_far"])
        self.assertNotIn("error", self.remember())
        told = self.listed()
        self.assertEqual((told["so_far"], told["record"], told.get("call_ended")),
                         (True, "current", True))

    def test_also_of_a_call_in_which_nothing_was_made_out(self):
        for number in range(5):
            self.say(number)
        self.assertIn(NOTHING, self.call()["note"])
        self.assertNotIn("error", self.remember())

    def test_who_has_not_read_it_is_told_to(self):
        """And not that it may still be going on, after which an agent gives up."""
        self.says(UNREAD)

    def test_while_some_of_its_words_are_to_come_that_is_said(self):
        self.reports(20, 27 * 60)
        for read in (False, True):
            with self.subTest(read=read):
                if read:
                    self.call()
                self.says(TO_COME)
        self.say(5, turn(10, 12, "the last words"))
        self.says(AGAIN)
        self.assertIn("the last words", self.call()["text"])
        self.assertNotIn("error", self.remember())

    def test_what_was_said_after_the_reading_makes_the_record_an_older_one(self):
        """The record has all of the call, and what came behind it can be anything."""
        self.call()
        self.say(5, turn(10, 12, "and now something else"))
        self.assertNotIn("error", self.remember())
        self.assertEqual(self.listed()["record"], "older")

    def test_while_the_next_call_goes_on_the_one_that_was_read_has_its_record(self):
        """As the run has it that writes one by itself."""
        self.call()
        self.reports(24 * 60, None)
        self.assertNotIn("error", self.remember())

    def test_a_meeting_that_goes_on_again_has_none(self):
        self.reports(24 * 60, None)
        self.says(NO_RECORD)
        self.call()
        self.says(NO_RECORD)


class TheDailyPass(unittest.TestCase):
    def step(self, number):
        said = " ".join(SKILL.read_text(encoding="utf-8").split())
        return said.split(f" {number}. **", 1)[1].split(f" {number + 1}. **", 1)[0]

    def test_the_daily_pass_is_told_to_leave_an_open_meeting(self):
        order = [self.step(1).index(words) for words in (
            "Take each meeting whose `transcript` is `ready` and whose `record` is `none` or "
            "`older`",
            "Leave every other meeting as it is, and so each that has `so_far`, whatever its "
            "`transcript` says: it may still be going on, and the pass of the next day takes it")]
        self.assertEqual(order, sorted(order))

    def test_the_record_of_the_day_names_it_as_one_that_may_go_on(self):
        self.assertIn("One that has `so_far` and no `call_ended` is named as one that may still be "
                      "going on.", self.step(5))


class Declared(unittest.TestCase):
    def test_the_model_is_told_what_the_marks_mean(self):
        for schema, words in (
                (schemas.MEETINGS, "While `so_far` is true it may still be going on"),
                (schemas.MEETINGS, "Where `call_ended` is true beside it, the call is over and its "
                                   "record has all of it."),
                (schemas.MEETINGS, "`words_until`, where it is there, says up to when"),
                (schemas.TRANSCRIPT, "Of a meeting that may still be going on it gives the words "
                                     "so far"),
                (schemas.REMEMBER, "A meeting gets a record once its transcript is ready and "
                                   "jobos_meetings lists it without `so_far`, and right after a "
                                   "call as soon as jobos_transcript says that its last call ended "
                                   "and that no more words of it are to come.")):
            with self.subTest(tool=schema["name"], words=words):
                self.assertIn(words, schema["description"])


if __name__ == "__main__":
    unittest.main()
