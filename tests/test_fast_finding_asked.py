"""Who is given a meeting that may still be going on: whoever says that it knows of such meetings.
Everybody else gets what they got before there was a mark: a list without it, and for the meeting
itself the answer for one whose transcript is not made yet."""

import sys
import unittest
from unittest import mock

from jobos import autostart, files, ring
from jobos.server import engines, meetings, notes, text_api, transcribe
from tests.test_fast_finding import OneGoesOn
from tests.test_server_meetings import T0, Home, P

MEETINGS = "/v1/owner/jobs/acme/meetings"
KEYS = {"id", "client", "start", "end", "began", "ended", "until", "minutes", "long", "transcript",
        "reason", "input", "wording", "record", "note", "statements", "to_read"}
"""What a meeting has for an asker who does not say that it knows of open ones."""

TURNS = [{"start": T0 + 8 * P, "end": T0 + 8 * P + 2, "side": "them", "text": "Shall we begin?"}]

A_RECOGNIZER = {"transcribe": {"engine": "command", "command": [sys.executable]}}
"""With it nothing that is said of a waiting meeting depends on what is installed here. It is never
started."""


class Asked(OneGoesOn):
    def setUp(self):
        super().setUp()
        self.service.settings = A_RECOGNIZER
        self.listening()
        self.one = f"/{self.meeting['id']}"

    def get(self, path=""):
        """What the owner is answered."""
        status, answer = self.ask("GET", MEETINGS + path, "the owner's token")
        self.assertEqual(status, 200, answer)
        return answer

    def transcript(self):
        """Have the meeting's transcript kept, as from a time at which its mark had gone."""
        files.write_json(transcribe.kept(self.data, "acme", self.meeting["id"])[0],
                         {"input": self.meeting["sound"], "engine": "command", "turns": TURNS})


class TheOwnersAddresses(Asked):
    def test_open_meetings_are_left_out_unless_they_are_asked_for(self):
        self.day(self.client, T0 - 20 * P, "qqqqLLqqqq")
        self.watch.once()
        [over] = self.store.meetings("acme")
        for query in ("", "?open=0", "?open=", "?open=true", "?open=1&open=0",
                      f"?start={T0 - 30 * P}"):
            with self.subTest(query=query):
                [given] = self.get(query)["meetings"]
                self.assertEqual((given["id"], set(given)), (over["id"], KEYS))
        given = self.get("?open=1")["meetings"]
        self.assertEqual([(one["id"], one["so_far"]) for one in given],
                         [(over["id"], False), (self.meeting["id"], True)])
        self.assertEqual([set(one) for one in given], [KEYS | {"so_far", "said_until"}] * 2)
        self.assertEqual([one["id"] for one in self.get(f"?start={T0}&open=1")["meetings"]],
                         [self.meeting["id"]])
        self.ends()
        both = [over["id"], self.meeting["id"]]
        self.assertEqual([one["id"] for one in self.get()["meetings"]], both)
        self.assertEqual([(one["id"], one["so_far"]) for one in self.get("?open=1")["meetings"]],
                         [(one, False) for one in both])

    def test_one_open_meeting_asked_for_without_open_answers_as_not_ready(self):
        """Whatever there is of its transcript: the mark can go and come back."""
        self.transcript()
        for state, reason in (("waiting", None), ("running", None), ("failed", "It failed."),
                              ("ready", None)):
            with self.subTest(state=state):
                self.store.mark_meeting("acme", self.meeting["id"], state, reason)
                for query in ("", "?open=0"):
                    answer = self.get(self.one + query)
                    given = answer["meeting"]
                    self.assertEqual(set(given), KEYS)
                    self.assertEqual((given["transcript"], given["reason"]), ("waiting", None))
                    self.assertEqual((answer["turns"], answer["engine"]), ([], None))
                answer = self.get(self.one + "?open=1")
                given = answer["meeting"]
                self.assertEqual(set(given), KEYS | {"so_far", "said_until"})
                self.assertIs(given["so_far"], True)
                self.assertEqual((given["transcript"], given["reason"]), (state, reason))
                self.assertEqual(answer["turns"], TURNS if state == "ready" else [])

    def test_a_meeting_that_is_over_is_answered_for_with_its_transcript_to_everybody(self):
        self.transcript()
        self.ends()
        self.store.mark_meeting("acme", self.meeting["id"], "ready")
        for query, keys in (("", KEYS), ("?open=1", KEYS | {"so_far", "said_until"})):
            answer = self.get(self.one + query)
            self.assertEqual((answer["turns"], set(answer["meeting"])), (TURNS, keys))
        self.assertIs(answer["meeting"]["so_far"], False)

    def test_where_no_transcript_can_be_made_that_is_said_of_an_open_meeting_as_well(self):
        lacks = "No recognizer is installed on the server."
        self.store.mark_meeting("acme", self.meeting["id"], "ready")
        with mock.patch.object(engines, "choose", return_value=(None, lacks)):
            given = self.get(self.one)["meeting"]
        self.assertEqual((given["transcript"], given["reason"]), ("unavailable", lacks))


class TheEndThatIsGiven(Asked):
    """The records hold the end that says which files belong to a meeting. While the meeting goes on
    that end lies ahead, and nobody is told it."""

    def sound(self, start, seconds, far=20_000):
        """One more sound file, of so many seconds. None for one that could not be measured."""
        name = self.deliver(self.client, start, None, ring.AUDIO)
        self.store.note_sound(self.client.id, "acme", name, start,
                              self.store.segment(self.client.id, name)["sha256"],
                              seconds and {"far": far, "near": far, "seconds": seconds})
        self.watch.once()

    def given(self):
        """The end in every answer that gives the meeting, in seconds after its last period with
        sound that was there at the beginning."""
        ends = {self.get("?open=1")["meetings"][0]["end"], self.get(self.one)["meeting"]["end"],
                self.get(self.one + "?open=1")["meeting"]["end"]}
        self.assertEqual(len(ends), 1, ends)
        return ends.pop() - (T0 + 10 * P)

    def test_it_is_the_end_of_the_sound_that_is_there(self):
        self.assertEqual(self.stands(), [(7, 11, "waiting", True)])
        self.assertEqual(self.given(), 0)
        self.sound(T0 + 10 * P, 100.7)
        self.assertEqual(self.given(), 100, "a whole second, and none that is still to come")
        self.sound(T0 + 10 * P + 101, None)
        self.assertEqual(self.given(), 100, "nobody knows how long that file is")
        self.sound(T0 + 10 * P + 150, 155.0)
        self.assertEqual(self.given(), P, "the meeting ends there, also where a file goes on")
        self.sound(T0 + 11 * P + 1, 60.0)
        self.assertEqual(self.given(), P)
        self.assertEqual(self.stands(), [(7, 11, "waiting", True)])

    def test_the_furthest_of_the_files_says_it(self):
        self.sound(T0 + 10 * P, 200.0)
        self.sound(T0 + 10 * P + 50, 20.0)
        self.assertEqual(self.given(), 200)

    def test_a_meeting_that_is_over_ends_with_its_recording(self):
        """No sound came after the last period in which somebody talked. A computer says of a
        recording in which whole second it ended."""
        self.assertEqual(self.given(), 0)
        self.ends()
        self.assertEqual(self.given(), -1)

    def test_a_meeting_counts_as_long_by_what_is_there_of_it(self):
        """Ninety minutes are there, and the five that make it a long one are still to come."""
        self.day(self.client, T0 - 40 * P, "q" * 40)
        for period in range(10, 25):
            self.now = T0 + (period + 1) * P + 13
            self.sound(T0 + period * P, 300.0, far=900_000)
        self.assertEqual(self.stands(), [(7, 26, "waiting", True)])
        self.assertEqual(self.given(), 15 * P)
        self.assertIs(self.get("?open=1")["meetings"][0]["long"], False)
        self.sound(T0 + 25 * P, 300.0)
        self.assertEqual(self.given(), 16 * P)
        self.assertIs(self.get("?open=1")["meetings"][0]["long"], True)

    def test_a_meeting_whose_sound_went_in_between_ends_where_it_began(self):
        """A deletion can come between the look at the meeting and the one at its sound."""
        with mock.patch.object(self.store, "sound", return_value=[]):
            self.assertEqual(meetings.so_far(self.store, self.meeting)["end"],
                             self.meeting["start"])


class EverybodyElse(OneGoesOn):
    """What reads the meetings inside the server and does not say that it knows of open ones."""

    def test_the_text_of_a_stretch_and_so_that_of_a_day_is_given_no_open_meeting(self):
        def told():
            answer = text_api.told(self.store, "acme", {}, T0, T0 + 12 * P, self.now)
            return ([one["id"] for one in answer["meetings"]],
                    self.meeting["id"] in answer["text"])

        self.assertEqual(told(), ([], False))
        self.ends()
        self.assertEqual(told(), ([self.meeting["id"]], True))

    def test_a_record_is_taken_of_a_meeting_that_is_over_and_of_no_other(self):
        """All that was said until now can be there while the meeting goes on. A record that is
        written from it lacks the rest."""
        def record():
            meeting = self.store.meeting("acme", self.meeting["id"])
            return self.store.notes.write("acme", {
                "kind": "meeting", "title": "The plan", "text": "They agreed on it.",
                "meeting": meeting["id"], "input": meeting["sound"]})

        for state in ("waiting", "ready"):
            with self.subTest(state=state):
                self.store.mark_meeting("acme", self.meeting["id"], state)
                with self.assertRaises(notes.NotesError) as refused:
                    record()
                self.assertEqual((refused.exception.code, str(refused.exception)), (
                    "stale", f"the meeting {self.meeting['id']} still goes on, as far as the "
                             "server can tell; write its record once it is over"))
                self.assertEqual(self.store.notes.listed("acme")[0], [])
        self.ends()
        self.store.mark_meeting("acme", self.meeting["id"], "ready")
        note, replaced = record()
        [listed] = self.service.meetings("acme", {})["meetings"]
        self.assertEqual((replaced, listed["record"], listed["note"]),
                         (False, "current", note["id"]))


class TheCommands(Home):
    """A person is told of an open meeting (`tests/test_so_far_commands.py`). A script that takes
    the JSON is not, unless it says that it knows of open ones."""

    def setUp(self):
        super().setUp()
        [self.open] = self.store.set_meetings("acme", self.laptop.id, T0, [
            {"start": T0, "end": T0 + 3 * P, "sound": "0" * 64, "open": True}])["added"]

    def test_the_json_of_the_list_is_as_before_the_meeting_was_over(self):
        self.assertEqual(self.run_command("server", "meetings", "acme", "--json"), (0, "[]\n", ""))
        code, out, _ = self.run_command("server", "meetings", "acme")
        self.assertEqual((code, out.split()[0]), (0, self.open))

    def test_the_json_of_the_transcript_is_not_there_yet_also_where_the_mark_came_back(self):
        files.write_json(transcribe.kept(self.dirs.data, "acme", self.open)[0],
                         {"input": "0" * 64, "turns": TURNS})
        waits = "waits for its transcript, which the running server makes: jobos server run"
        for state, says in (
                ("waiting", waits), ("running", waits), ("failed", waits),
                ("ready", "has no whole transcript yet. The words that are there so far: jobos "
                          f"server transcript acme {self.open} --json --open")):
            with self.subTest(state=state):
                self.store.mark_meeting("acme", self.open, state, "It failed.")
                self.assertEqual(
                    self.run_command("server", "transcript", "acme", self.open, "--json"),
                    (1, "", f"jobos: the meeting {self.open} {says}\n"))

    def test_a_transcript_that_is_asked_for_anew_is_made_while_the_meeting_goes_on(self):
        self.store.mark_meeting("acme", self.open, "failed", "It failed.")
        code, out, err = self.run_command("server", "transcribe", "acme", self.open)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(" will be made again when the server runs: jobos server run\n", out)
        with mock.patch.object(autostart, "has_entry", {"server": True}.get):
            _, out, _ = self.run_command("server", "transcribe", "acme", self.open)
        self.assertIn(" when the server runs: jobos server autostart on\n", out)
        meeting = self.store.meeting("acme", self.open)
        self.assertEqual((meeting["state"], meeting["open"]), ("waiting", 1))
        self.store.record_segment(meeting["client"], "acme", ring.segment_name(
            ring.AUDIO, meeting["start"]), ring.AUDIO, meeting["start"], 100, "0" * 64)
        self.assertEqual(self.store.heard.due()["meeting"], self.open)


class TheTwoFunctions(OneGoesOn):
    def test_each_takes_open_last_and_does_without_it(self):
        """The commands call them, and what they give is what the addresses give."""
        listed = meetings.listed(self.store, "acme", None, None, A_RECOGNIZER, True)
        self.assertEqual([(one["id"], one["so_far"]) for one in listed],
                         [(self.meeting["id"], True)])
        self.assertEqual(meetings.listed(self.store, "acme", None, None, A_RECOGNIZER), [])
        one = "acme", self.meeting["id"], A_RECOGNIZER
        self.assertEqual(transcribe.shown(self.store, self.data, *one, True)["meeting"], listed[0])
        self.assertNotIn("so_far", transcribe.shown(self.store, self.data, *one)["meeting"])


if __name__ == "__main__":
    unittest.main()
