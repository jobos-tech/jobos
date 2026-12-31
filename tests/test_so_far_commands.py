"""What the commands print of a meeting that may still be going on: the list with the end so far and
up to when there are words, and the words that are there with a last line that says how far they go.
A script that takes the JSON is given such a meeting only where it says that it knows of them."""

import json
import shlex
import unittest
from unittest import mock

from jobos import autostart, files, ring
from jobos.server import engines, meetings, transcribe
from tests.test_server_meetings import LOUD, QUIET, T0, Home, P

BEGAN = T0 + 21 * P
"""12:00 in UTC, when the meeting of these tests begins."""

GOES_ON = "The meeting may still be going on. These are its words up to {}."
MORE = "These are its words up to {}, and more of its sound waits to be made into words."
NO_WORDS = "No words of this meeting are there yet."
YET = ("The meeting may still be going on. Its sound was listened to up to {}, and later words "
       "come some minutes after they were said.")
LISTENED = "Its sound was listened to up to {}, and more of it waits to be made into words."
TO_COME = ", and some are not there yet: more of its sound waits to be made into words"
CLOCK = "Times are acme's clock, UTC."


def turn(start, text, side="them"):
    return {"start": float(start), "end": start + 1.5, "side": side, "text": text}


class GoesOn(Home):
    """Four recordings of a call are there, from 12:00 to 12:20. The records end the meeting at
    12:25, because the recording that comes next belongs to it as well."""

    def setUp(self):
        super().setUp()
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.files = [self.recorded(BEGAN + number * P) for number in range(4)]
        [self.id] = self.judged(open=True)["added"]

    def recorded(self, start, seconds=300.4):
        name = ring.segment_name("a", start)
        self.store.record_segment(self.laptop.id, "acme", name, "a", start, 1000, "0" * 64,
                                  start + P - 1)
        self.store.note_sound(self.laptop.id, "acme", name, start, "0" * 64,
                              {"far": LOUD, "near": QUIET, "seconds": seconds})
        return self.store.segment(self.laptop.id, name)

    def judged(self, open, sound="0" * 64):
        return self.store.set_meetings("acme", self.laptop.id, BEGAN, [
            {"start": BEGAN, "end": BEGAN + 5 * P, "sound": sound, "open": open}])

    def say(self, number, *turns, seconds=300.4):
        self.store.heard.write(self.files[number], {
            "turns": list(turns), "seconds": seconds, "engine": "example", "model": "small",
            "language": "en"})

    def fails(self, number):
        for _ in range(2):
            self.store.heard.failed(self.files[number], "The recognizer ended.")

    def without_a_recognizer(self):
        """Have the settings turn recognition off. The sentence that says so."""
        settings = {"transcribe": {"engine": "off"}}
        files.write_json(self.dirs.config / "server.json", settings)
        return engines.choose(settings)[1]

    def listed(self, *more):
        code, out, err = self.run_command("server", "meetings", "acme", *more)
        self.assertEqual((code, err), (0, ""))
        return out

    def printed(self, *more):
        code, out, err = self.run_command("server", "transcript", "acme", self.id, *more)
        self.assertEqual((code, err), (0, ""))
        return out

    def refused(self, *more):
        code, out, err = self.run_command("server", "transcript", "acme", self.id, *more)
        self.assertEqual((code, out), (1, ""))
        return err


class TheList(GoesOn):
    def line(self, *more):
        *_, line, clock = self.listed(*more).splitlines()
        self.assertEqual(clock, CLOCK)
        return line

    def test_an_open_meeting_is_said_to_be_so_far(self):
        """With the end of the sound that is there. The end in the records lies ahead, and no place
        names it, nor when the meeting is over and nothing more was recorded."""
        for number, says in enumerate(("12:05", "12:10", "12:15", "12:20")):
            with self.subTest(number=number):
                self.say(number)
                self.assertEqual(self.line(), f"{self.id}  2026-03-14 12:00 to 12:20 so far    "
                                              f"20 min  laptop                words up to {says}")
        self.assertEqual(self.store.meeting("acme", self.id)["state"], "ready",
                         "all that was recorded was heard, and more of the call can come")
        self.judged(open=False)
        self.assertEqual(self.line(), f"{self.id}  2026-03-14 12:00 to 12:20    20 min  laptop"
                                      "                transcript ready")

    def test_before_its_first_words_it_says_what_it_waits_for(self):
        self.assertTrue(self.line().endswith("waiting for its transcript"), self.line())
        self.store.heard.begin(self.store.heard.due())
        self.assertTrue(self.line().endswith("its transcript is being made"), self.line())
        self.store.heard.failed(self.files[0], "It was cut off.")
        self.assertNotIn("words up to", self.line(), "that recording is tried once more")

    def test_what_is_being_heard_takes_nothing_from_the_words_that_are_there(self):
        self.say(0)
        self.store.heard.begin(self.store.heard.due())
        self.assertEqual(self.store.meeting("acme", self.id)["state"], "running")
        self.assertTrue(self.line().endswith("words up to 12:05"), self.line())

    def test_the_end_so_far_is_given_to_the_nearest_minute_as_every_end_of_a_recording_is(self):
        """A recording can have a little less sound than its five minutes, and one that was closed
        early has much less."""
        for seconds, minute, long in ((299.3, "12:20", 20), (100.7, "12:17", 17),
                                      (89.9, "12:16", 16)):
            with self.subTest(seconds=seconds):
                self.files[3] = self.recorded(BEGAN + 3 * P, seconds)
                self.say(3, seconds=seconds)
                self.assertIn(f" 12:00 to {minute} so far    {long} min ", self.line())
                self.assertIn(f"words up to {minute}", self.line())

    def test_a_meeting_whose_words_are_not_all_there_says_how_far_they_go_without_the_mark_too(
            self):
        """The recognizer can be slower than the call. What was to be read a minute ago does not
        go when the mark does."""
        self.say(0)
        self.judged(open=False)
        self.assertIn(" 12:00 to 12:20    20 min ", self.line())
        self.assertNotIn("so far", self.line())
        self.assertTrue(self.line().endswith(f"words up to 12:05{TO_COME}"), self.line())

    def test_of_a_meeting_that_is_over_it_says_what_the_other_words_wait_for(self):
        """In the words of the search, which names this list. A recording can also wait between two
        that were heard."""
        self.say(0)
        self.say(3)
        self.judged(open=False)
        self.assertTrue(self.line().endswith(f"words up to 12:20{TO_COME}"), self.line())
        self.store.heard.begin(self.store.heard.due())
        self.assertTrue(self.line().endswith(
            "words up to 12:20, and some are not there yet: more of its sound is being made into "
            "words"), self.line())
        self.store.heard.rest()
        self.store.heard.hold("The disk is full.")
        self.assertTrue(self.line().endswith(
            "words up to 12:20, and some are not there yet: The disk is full."), self.line())
        lacks = self.without_a_recognizer()
        self.assertTrue(self.line().endswith(
            f"words up to 12:20, and some are not there yet: {lacks}"), self.line())

    def test_the_words_of_an_open_meeting_are_named_beside_what_keeps_the_others_waiting(self):
        self.say(0)
        self.store.heard.hold("The disk is full.")
        self.assertTrue(self.line().endswith("words up to 12:05: The disk is full."), self.line())
        lacks = self.without_a_recognizer()
        self.assertTrue(self.line().endswith(f"words up to 12:05: {lacks}"), self.line())

    def test_where_no_transcript_can_be_made_or_none_could_the_list_says_why(self):
        for number in range(4):
            self.fails(number)
        self.assertTrue(self.line().endswith("no transcript: The recognizer ended. Try again "
                                             f"with: jobos server transcribe acme {self.id}"))
        self.store.heard.anew("acme", self.id)
        lacks = self.without_a_recognizer()
        self.assertTrue(self.line().endswith(f"12:20 so far    20 min  laptop                "
                                             f"no transcript: {lacks}"), self.line())

    def test_an_open_meeting_that_has_a_record_is_listed_with_it(self):
        """The mark can come back, with a recording that comes late."""
        self.judged(open=False)
        for number in range(4):
            self.say(number)
        note = self.store.notes.write("acme", {
            "kind": "meeting", "title": "The plan", "text": "They agreed.", "meeting": self.id,
            "input": "0" * 64})[0]["id"]
        self.judged(open=True, sound="1" * 64)
        self.assertIn(f"  record {note}, written before", self.line())

    def test_the_json_of_the_list_keeps_its_keys_and_leaves_open_meetings_out(self):
        self.say(0)
        self.store.set_meetings("acme", self.laptop.id, T0, [
            {"start": T0, "end": T0 + 3 * P, "sound": "2" * 64}], until=T0 + 3 * P)
        over, going = self.store.meetings("acme", open=True)
        [given] = json.loads(self.listed("--json"))
        self.assertEqual(given["id"], over["id"])
        self.assertEqual(set(given), {"id", "client", "start", "end", "began", "ended", "until",
                                      "minutes", "long", "transcript", "reason", "input",
                                      "wording", "record", "note"})
        both = json.loads(self.listed("--json", "--open"))
        self.assertEqual([one["id"] for one in both], [over["id"], going["id"]])
        self.assertEqual(both, self.store.notes.marked("acme", meetings.listed(
            self.store, "acme", None, None, self.settings, True)))
        self.assertEqual([(one["so_far"], one["said_until"]) for one in both],
                         [(False, None), (True, BEGAN + P)])
        self.assertEqual(both[1]["end"], BEGAN + 4 * P)

    def test_a_person_is_given_them_with_the_option_and_without_it(self):
        self.assertEqual(self.listed("--open"), self.listed())
        self.assertIn(self.id, self.listed("--open"))


class TheWords(GoesOn):
    def test_the_words_that_are_there_are_printed_and_the_last_line_says_how_far_they_go(self):
        self.say(0, turn(10, "Good morning."), turn(12, "Yes.", "me"))
        self.say(1, turn(20, "Shall we begin?"))
        self.assertEqual(self.printed().splitlines(), [
            "12:00:10  them  Good morning.", "12:00:12  me    Yes.",
            "12:05:20  them  Shall we begin?", CLOCK, GOES_ON.format("12:10")])

    def test_it_says_so_as_well_where_every_recording_so_far_was_heard(self):
        for number in range(4):
            self.say(number, turn(1, f"file {number}"), seconds=299.4)
        *_, clock, last = self.printed().splitlines()
        self.assertEqual((clock, last), (CLOCK, GOES_ON.format("12:20")))

    def test_a_job_without_a_time_zone_has_the_same_last_line(self):
        self.store.job_settings.change("acme", {"zone": None}, "command")
        self.say(0, turn(10, "Good morning."))
        by = transcribe.clock.by_zone("acme", None)
        self.assertEqual(self.printed().splitlines(), [
            f"{by.written(BEGAN + 10, '%H:%M:%S')}  them  Good morning.",
            GOES_ON.format(by.written(BEGAN + P, "%H:%M"))])

    def test_where_nothing_was_made_out_yet_that_is_said_with_how_far_it_holds(self):
        """Somebody can have talked since the first minute. It is so of a meeting that is over too,
        while some of its sound waits."""
        self.say(0)
        self.assertEqual(self.printed().splitlines(), [NO_WORDS, CLOCK, YET.format("12:05")])
        self.judged(open=False)
        self.assertEqual(self.printed().splitlines(), [NO_WORDS, CLOCK, LISTENED.format("12:05")])

    def test_no_clock_is_named_where_no_time_is_printed(self):
        for number in range(4):
            self.say(number)
        self.assertEqual(self.printed().splitlines(), [NO_WORDS, CLOCK, YET.format("12:20")])
        self.judged(open=False)
        self.assertEqual(self.printed(), f"{transcribe.NOTHING}\n")

    def test_a_hole_is_said_in_its_place_and_one_that_waits_is_told_from_one_that_failed(self):
        """The second recording failed, and the third came later than the fourth."""
        self.say(0, turn(1, "one"))
        self.fails(1)
        self.say(3, turn(0, "four"))
        self.assertEqual(self.printed().splitlines(), [
            "12:00:01  them  one",
            "12:05 to 12:10: this stretch could not be made into words: The recognizer ended.",
            "12:10 to 12:15: this stretch is being made into words",
            "12:15:00  them  four", CLOCK, GOES_ON.format("12:20")])

    def test_without_a_recognizer_a_hole_that_waits_says_what_is_missing(self):
        self.say(1, turn(1, "two"))
        lacks = self.without_a_recognizer()
        self.assertEqual(self.printed().splitlines()[0],
                         f"12:00 to 12:05: this stretch could not be made into words: {lacks}")

    def test_a_meeting_without_the_mark_is_not_said_to_go_on_while_a_recording_waits(self):
        self.say(0, turn(1, "one"))
        self.judged(open=False)
        self.assertEqual(self.printed().splitlines(),
                         ["12:00:01  them  one", CLOCK, MORE.format("12:05")])

    def test_a_meeting_that_is_over_and_whose_words_are_all_there_is_printed_as_before(self):
        for number in range(4):
            self.say(number, turn(1, f"file {number}"))
        self.judged(open=False)
        lines = self.printed().splitlines()
        self.assertEqual((len(lines), lines[-2:]), (5, ["12:15:01  them  file 3", CLOCK]))
        self.assertEqual(self.printed("--open"), self.printed())

    def test_a_meeting_without_any_words_is_refused_as_before(self):
        waits = (f"jobos: the meeting {self.id} waits for its transcript, which the running "
                 "server makes: jobos server run\n")
        self.assertEqual([self.refused(), self.refused("--json"), self.refused("--json", "--open")],
                         [waits] * 3)
        with mock.patch.object(autostart, "has_entry", {"server": True}.get):
            self.assertEqual(self.refused(), waits.replace("run\n", "autostart on\n"))
        self.store.heard.failed(self.files[0], "It was cut off.")
        self.assertEqual(self.refused(), waits, "that recording is tried once more")
        for number in range(1, 4):
            self.fails(number)
        self.store.heard.failed(self.files[0], "It was cut off.")
        self.assertEqual(self.refused(), f"jobos: the meeting {self.id} has no transcript: It was "
                                         "cut off. Try again with: jobos server transcribe acme "
                                         f"{self.id}\n")

    def test_a_state_that_only_a_later_jobos_writes_is_told_as_the_list_tells_it(self):
        """With words and without them, for a person and for a script."""
        for open, reason, why in ((True, None, "."), (False, "It was put aside.",
                                                      ": It was put aside.")):
            self.judged(open=open)
            says = f"no transcript{why} Try again with: jobos server transcribe acme {self.id}"
            for number in (0, 1):
                with self.subTest(open=open, words=bool(number)):
                    self.store.mark_meeting("acme", self.id, "put_aside", reason)
                    self.assertIn(f"  {says}\n", self.listed())
                    # A script that does not ask for open meetings is told that this one waits.
                    for more in ((), ("--json", "--open"), *([] if open else [("--json",)])):
                        self.assertEqual(self.refused(*more),
                                         f"jobos: the meeting {self.id} has {says}\n")
                    if open:
                        self.assertIn(" waits for its transcript, ", self.refused("--json"))
                    self.say(number, turn(1, "one"))
            self.store.heard.anew("acme", self.id)

    def test_a_transcript_from_before_is_given_with_the_mark_as_well(self):
        """One that an earlier JobOS made of the meeting as a whole, whose mark has come back."""
        files.write_json(transcribe.kept(self.dirs.data, "acme", self.id)[0], {
            "input": "0" * 64, "turns": [turn(BEGAN + 1, "one")], "missing": []})
        self.store.mark_meeting("acme", self.id, "ready")
        self.assertEqual(self.printed().splitlines(),
                         ["12:00:01  them  one", CLOCK, GOES_ON.format("12:20")])

    def test_a_kept_transcript_goes_to_the_end_of_its_meeting_once_the_recordings_are_gone(self):
        files.write_json(transcribe.kept(self.dirs.data, "acme", self.id)[0], {
            "input": "0" * 64, "turns": [turn(BEGAN + 1, "one")], "missing": []})
        self.judged(open=False)
        with self.store.transaction() as db:
            db.execute("DELETE FROM segments")
        self.store.mark_meeting("acme", self.id, "ready")
        self.assertEqual(self.printed().splitlines(), ["12:00:01  them  one", CLOCK])
        self.assertEqual(json.loads(self.printed("--json", "--open"))["said_until"],
                         BEGAN + 5 * P)

    def test_the_json_refuses_it_and_names_the_command_that_gives_what_is_there(self):
        """While the meeting may go on, and while a recording of it waits once it is over."""
        self.say(0, turn(1, "one"))
        for open in (True, False):
            self.judged(open=open)
            with self.subTest(open=open):
                said, _, command = self.refused("--json").partition(": jobos ")
                self.assertEqual(said, f"jobos: the meeting {self.id} has no whole transcript yet. "
                                       "The words that are there so far")
                code, out, err = self.run_command(*shlex.split(command))
                self.assertEqual((code, err, json.loads(out)["said_until"]), (0, "", BEGAN + P))

    def test_the_json_gives_it_where_it_is_asked_for(self):
        self.say(0, turn(1, "one"))
        document = json.loads(self.printed("--json", "--open"))
        self.assertEqual(
            {key: document[key] for key in ("meeting", "so_far", "said_until", "missing")}, {
                "meeting": {"id": self.id, "job": "acme", "client": self.laptop.id,
                            "start": BEGAN, "end": BEGAN + 4 * P, "began": BEGAN + 1,
                            "ended": BEGAN + 4 * P},
                "so_far": True, "said_until": BEGAN + P, "missing": []})
        self.assertEqual([one["text"] for one in document["turns"]], ["one"])

    def test_the_json_of_a_meeting_that_is_over_keeps_its_keys(self):
        for number in range(4):
            self.say(number)
        self.judged(open=False)
        document = json.loads(self.printed("--json"))
        self.assertEqual(set(document), {"meeting", "engine", "model", "language", "made_at",
                                         "input", "turns", "missing"})
        more = json.loads(self.printed("--json", "--open"))
        self.assertEqual((more.pop("so_far"), more.pop("said_until")), (False, BEGAN + 4 * P))
        self.assertEqual(more, document)


if __name__ == "__main__":
    unittest.main()
