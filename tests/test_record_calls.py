"""A meeting can be several calls that followed each other closely, with other people in each. The
server tells of them (`jobos.server.meetings.several`), and the agent that writes the record is
told, so that the record has a part for each."""

import json
import unittest
from unittest import mock

from jobos import ring
from jobos.hermes_plugin import schemas, tools
from jobos.server import transcribe
from tests.test_call_times import SOUND, T0, VOICE, TimeCase, at, times
from tests.test_fast_words_told import NOTHING
from tests.test_fast_words_transcript import BEGAN, turn
from tests.test_so_far_agent import ANOTHER, DAY, ENDED, GOES_ON, PART, WHOLE, SoFar

P = ring.PERIOD


class OfAMeeting(TimeCase):
    """The calls that the server tells of its one meeting."""

    def several(self):
        """When each began and ended, and the minute by which its end is told."""
        self.watch.judge("acme", self.client.id, T0)
        [meeting] = self.store.meetings("acme", open=True)
        answer = transcribe.shown(self.store, self.store.path.parent, "acme", meeting["id"],
                                  open=True)["meeting"]
        self.assertNotEqual(answer.get("calls"), [], "the key is there for two or more alone")
        return [times(one, "began", "ended", "until") for one in answer.get("calls", ())]

    def test_one_call_is_none_of_several(self):
        self.records({3: VOICE, 4: VOICE})
        self.call("10:31:10", "10:39:20")
        self.assertEqual(self.several(), [])

    def test_two_are_told_with_their_times(self):
        self.records({3: VOICE, 5: VOICE})
        self.call("10:31:13", "10:32:37")
        self.call("10:41:44", "10:44:20")
        self.assertEqual(self.several(), [("10:31:13", "10:32:37", "10:33:00"),
                                          ("10:41:44", "10:44:20", "10:44:00")])

    def test_two_with_less_than_two_minutes_between_them_are_one(self):
        """A person takes another headset, or is cut off and comes back."""
        self.records({3: VOICE, 4: VOICE})
        self.call("10:31:00", "10:33:00")
        self.call("10:34:59", "10:38:00")
        self.assertEqual(self.several(), [])
        self.call("10:34:59", "10:36:00")
        self.call("10:38:00", "10:39:10")
        self.assertEqual(self.several(), [("10:31:00", "10:36:00", "10:36:00"),
                                          ("10:38:00", "10:39:10", "10:39:00")])

    def test_one_that_nobody_answered_is_none(self):
        self.records({3: VOICE, 4: VOICE})
        self.call("10:31:00", "10:31:40")
        self.call("10:35:10", "10:39:00")
        self.assertEqual(self.several(), [])

    def test_a_computer_that_tells_of_none(self):
        self.records({3: SOUND, 4: SOUND})
        self.assertEqual(self.several(), [])

    def test_a_program_that_holds_the_microphone_all_day(self):
        self.records({3: SOUND, 4: SOUND})
        self.call("10:16:00", "12:10:00")
        self.assertEqual(self.several(), [])

    def test_a_talk_in_which_somebody_was_called_twice_is_no_meeting_of_two_calls(self):
        """A record in two parts would have no place for what was said in the talk."""
        self.records(dict.fromkeys(range(2, 14), SOUND))
        self.call("10:46:00", "10:48:00")
        self.call("10:53:00", "10:55:00")
        self.assertEqual(self.several(), [])

    def test_a_call_that_a_deletion_took_is_none(self):
        self.records({3: VOICE, 4: VOICE, 5: VOICE})
        self.call("10:31:13", "10:37:20")
        self.call("10:41:44", "10:44:20")
        self.assertEqual(len(self.several()), 2)
        self.delete(T0 + at("10:42:00"), T0 + at("10:43:00"))
        self.assertEqual(self.store.calls.of(self.client.id, 0),
                         [(T0 + at("10:31:13"), T0 + at("10:37:20"))])
        self.assertEqual(self.several(), [])

    def test_the_two_ends_of_a_call_whose_middle_was_deleted_are_one(self):
        self.records(dict.fromkeys(range(3, 10), VOICE))
        self.call("10:31:00", "10:58:00")
        self.delete(T0 + at("10:41:00"), T0 + at("10:42:00"))
        self.assertEqual(len(self.store.calls.of(self.client.id, 0)), 2)
        self.assertEqual(self.several(), [])
        self.call("11:03:00", "11:05:00")
        self.assertEqual(self.several(), [("10:31:00", "10:58:00", "10:58:00"),
                                          ("11:03:00", "11:05:00", "11:05:00")])

    def test_none_is_told_beyond_the_time_of_the_meeting(self):
        """A microphone was held long before anybody spoke. The meeting begins with its first word
        then, and so does the first of its calls."""
        self.records({6: VOICE, 7: VOICE})
        self.call("10:16:00", "10:49:00")
        self.call("10:52:00", "10:54:30")
        self.watch.once()
        self.words(("10:45:20", "them"), ("10:53:00", "me"))
        self.assertEqual(self.several(), [("10:45:20", "10:49:00", "10:49:00"),
                                          ("10:52:00", "10:54:30", "10:55:00")])

    def test_a_part_of_less_than_a_minute_is_no_call_of_it(self):
        self.records({6: VOICE, 7: VOICE})
        self.call("10:16:00", "10:45:59")
        self.call("10:52:00", "10:54:30")
        self.watch.once()
        self.words(("10:45:20", "them"), ("10:53:00", "me"))
        self.assertEqual(self.several(), [])


class InTheAnswer(SoFar):
    """What the tool says of them: six recordings from 10:30 to 11:00."""

    CALLS = "This meeting was 2 calls, 10:31 to 10:37 and 10:47 to 10:54. Its record has a part " \
            "for each of them."

    def setUp(self):
        super().setUp()
        self.goes(open=False, periods=6)

    def says(self, since, ended):
        """The computer tells of its last call, in seconds after 10:30."""
        self.service.status(self.client, {"call": {"since": BEGAN + since, "ended": BEGAN + ended}})

    def two(self):
        self.says(73, 6 * 60 + 50)
        self.says(17 * 60 + 4, 24 * 60 + 11)

    def test_each_is_told_with_its_time_and_so_is_what_a_record_has_of_them(self):
        self.heard_up_to(6)
        self.two()
        answer = self.call()
        self.assertEqual(answer["calls"], [
            {"from": f"{DAY}T10:31:00", "to": f"{DAY}T10:37:00"},
            {"from": f"{DAY}T10:47:00", "to": f"{DAY}T10:54:00"}])
        self.assertEqual((answer["from"], answer["to"]),
                         (answer["calls"][0]["from"], answer["calls"][1]["to"]))
        self.assertEqual(answer["note"], f"{self.CALLS} {PART.format(1, 1)}")

    def test_every_part_has_them(self):
        """A run can begin with a later one."""
        self.heard_up_to(6, turns=lambda number: [turn(at, at + 5, "a sentence of the meeting")
                                                  for at in range(0, 300, 10)])
        self.two()
        with mock.patch.object(tools, "PART_CHARACTERS", 4000):
            for part in (1, 2):
                with self.subTest(part=part):
                    answer = self.call(part=part)
                    self.assertEqual(len(answer["calls"]), 2)
                    self.assertTrue(answer["note"].startswith(f"{self.CALLS} Part {part} of 2."))

    def test_one_that_began_late_in_a_minute_is_told_with_that_minute(self):
        """The bot and the page say 10:47 of it. With its seconds a model rounds it up to 10:48."""
        self.heard_up_to(6)
        self.says(1 * 60 + 58, 6 * 60 + 50)
        self.says(17 * 60 + 57, 24 * 60 + 11)
        answer = self.call()
        self.assertEqual([one["from"] for one in answer["calls"]],
                         [f"{DAY}T10:31:00", f"{DAY}T10:47:00"])
        self.assertEqual(answer["from"], f"{DAY}T10:31:00")

    def test_of_more_than_two_each_is_named(self):
        self.heard_up_to(6)
        self.two()
        self.says(10 * 60 + 5, 12 * 60 + 40)
        self.assertTrue(self.call()["note"].startswith(
            "This meeting was 3 calls, 10:31 to 10:37, 10:40 to 10:43 and 10:47 to 10:54. "))

    def test_nothing_of_it_is_said_of_one_call_or_none(self):
        self.heard_up_to(6)
        for _ in range(2):
            answer = self.call()
            self.assertNotIn("calls", answer)
            self.assertEqual(answer["note"], PART.format(1, 1))
            self.says(73, 24 * 60)

    def test_where_nothing_was_made_out_there_is_nothing_to_write_a_part_of(self):
        self.heard_up_to(6, turns=lambda number: [])
        self.two()
        answer = self.call()
        self.assertEqual((answer["note"], answer.get("calls")), (NOTHING, None))

    def test_a_call_that_has_no_word_yet_has_no_part_yet(self):
        self.goes()
        self.heard_up_to(3)
        self.two()
        answer = self.call()
        self.assertNotIn("calls", answer)
        self.assertNotIn("2 calls", answer["note"])
        self.say(3, turn(130, 133, "Hello."))
        answer = self.call()
        self.assertEqual(len(answer["calls"]), 2)
        self.assertTrue(answer["note"].startswith(ENDED.format("10:54")), answer["note"])
        self.assertIn(f"{ANOTHER} {self.CALLS} Part 1", answer["note"])

    def test_that_the_last_one_has_ended_is_said_before_it(self):
        self.goes()
        self.heard_up_to(6)
        self.assertTrue(self.call()["note"].startswith(GOES_ON.format("11:00")))
        self.two()
        self.assertEqual(self.call()["note"], f"{ENDED.format('10:54')}{WHOLE}{ANOTHER} "
                                              f"{self.CALLS} {PART.format(1, 1)}")

    def test_an_older_server_tells_of_none(self):
        about = tools.Server.about_job

        def older(server, what, *more, **query):
            answer = json.loads(about(server, what, *more, **query))
            answer.get("meeting", {}).pop("calls", None)
            return json.dumps(answer).encode()

        self.heard_up_to(6)
        self.two()
        with mock.patch.object(tools.Server, "about_job", older):
            answer = self.call()
        self.assertEqual((answer["note"], answer.get("calls")), (PART.format(1, 1), None))

    def test_the_model_is_told_what_the_key_is(self):
        self.assertIn("Calls that followed each other closely are one meeting: `calls` then has "
                      "the times of each.", schemas.TRANSCRIPT["description"])


if __name__ == "__main__":
    unittest.main()
