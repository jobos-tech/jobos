"""What `jobos server delete` takes for the name of a computer, and what it says of a meeting, of a
deletion that is not done and of one that took records alone."""

import unittest
from unittest import mock

from jobos import ring
from jobos.server import meetings
from tests.care_records_case import NOW, P, T0
from tests.test_care_records_commands import CommandCase, Keyboard, at, counted, span

EMPTY = ("jobos server delete: error: --client takes the name of a computer of the job; leave the "
         "option out to delete for the whole job\n")
NOTHING_WAS_THERE = ("the server had no recording of that time, and turns away what comes of it "
                     "later.")


class TheComputer(CommandCase):
    def test_an_empty_name_is_refused_and_is_not_taken_for_the_whole_job(self):
        """A script gives one where the variable that holds the name was never set."""
        recording = self.deliver(self.client, T0, T0 + 299)
        for name in (["--client", ""], ["--client="]):
            for yes, keyboard in ((["--yes"], None), ([], Keyboard("y"))):
                with self.subTest(name=name, yes=yes):
                    status, out, err = self.deletes(*self.stretch(T0, T0 + 60), *name, *yes,
                                                    keyboard=keyboard)
                    self.assertEqual((self.names(self.client), self.store.deletions()),
                                     ([recording], []))
                    self.assertEqual((status, out), (2, ""))
                    self.assertTrue(err.startswith("usage: jobos server delete"), err)
                    self.assertTrue(err.endswith(EMPTY), err)


class WhatIsSaid(CommandCase):
    def last_line(self, *words) -> tuple[int, str, str]:
        """The status of a deletion that is confirmed, the last line that it prints, and what it
        prints as an error."""
        status, out, err = self.deletes(*words, "--yes")
        return status, counted(out).splitlines()[-1], err

    def in_use(self):
        """While this lasts, no recording can be removed, as on Windows where another program has
        it open."""
        return mock.patch.object(self.archive, "remove", side_effect=PermissionError("in use"))

    def test_deleted_is_said_only_where_nothing_is_left(self):
        self.day(self.client, T0, "qqqqLLLLqqqq")
        self.watch.once()
        [meeting] = self.store.meetings("acme")
        self.written("meeting", "The plan", meeting=meeting["id"], input=meeting["sound"])
        gone = (T0 + 4 * P, T0 + 5 * P - 1)
        with self.in_use():
            status, said, err = self.last_line(*self.stretch(gone[0], gone[0] + 60))
        self.assertEqual((status, said), (1, (
            "Removed from the records: 1 recording (0.0 MB), from "
            f"{span(*gone)}; 1 meeting loses the words of that time; the record of the meeting of "
            f"{span(meeting['start'], meeting['end'], False, '%H:%M')} is deleted.")))
        self.assertEqual(err, (
            "jobos: 2 things could not be removed yet, such as a file that another program has "
            "open. The server tries it again every hour and when it starts; `jobos server "
            "deletions acme` says when it is done\n"))

    def test_records_that_went_without_a_recording_are_counted(self):
        for days, records in ((1, "1 record"), (2, "2 records")):
            with self.subTest(days=days):
                begins = T0 - days * 10 * 86400
                for day in range(days):
                    self.written("day", "A day", day=at(begins + day * 86400, "%Y-%m-%d"))
                stretch = (begins, begins + (days - 1) * 86400 + 60)
                self.assertEqual(self.last_line(*self.stretch(*stretch), "--day-notes"),
                                 (0, f"Deleted: {records}; {NOTHING_WAS_THERE}", ""))
                self.assertEqual(self.store.notes.listed("acme"), ([], False))
                number = self.store.deletions()[0]["number"]
                self.assertTrue(self.command("deletions", "acme")[1].startswith(
                    f"{number}  {at(NOW)}  the owner had all recordings from {span(*stretch)} "
                    f"deleted\n   {records}; the server had no recording of that time\n"))

    def test_also_where_something_is_left_to_do(self):
        """An upload of that time that was not finished, and a record of the day."""
        self.written("day", "Saturday", day=at(T0, "%Y-%m-%d"))
        path = self.file(self.client, "v-20260314T101500.mkv")
        path.parent.mkdir(parents=True)
        path.write_bytes(b"without a row")
        with self.in_use():
            status, said, err = self.last_line(*self.stretch(T0, T0 + 60), "--day-notes")
        self.assertEqual((status, said),
                         (1, f"Removed from the records: 1 record; {NOTHING_WAS_THERE}"))
        self.assertTrue(err.startswith("jobos: 1 thing could not be removed yet, "), err)


class WhatBecomesOfAMeeting(CommandCase):
    """What the command says of a meeting of the periods 3 to 8, of which 4 to 7 have sound, held
    against what is there when it has ended."""

    HAS = "has a new transcript with the words of the recordings that are left"
    IS_NONE = "what is left of it is no meeting, or one with another beginning"

    def setUp(self):
        super().setUp()
        self.day(self.client, T0, "qqqqLLLLqqqq")
        self.watch.once()
        [self.meeting] = self.store.meetings("acme")

    def hears(self) -> None:
        """Have each recording of the meeting be heard, with its period for the words."""
        for file in self.store.segments("acme", T0 + 3 * P, T0 + 9 * P, ring.AUDIO):
            words = {"start": 1.0, "end": 2.0, "side": "them",
                     "text": f"period {(file['start'] - T0) // P}"}
            self.assertTrue(self.store.heard.write(file, {
                "turns": [words], "seconds": 299.0, "engine": "example", "model": "small",
                "language": "en"}))

    def loses(self, first: int, last: int, becomes: str) -> None:
        """Delete these periods, for which the plan says this of the meeting."""
        told = meetings.told(self.store, self.meeting)
        status, out, err = self.deletes(
            *self.stretch(T0 + first * P + 10, T0 + last * P + 20), "--yes")
        self.assertEqual((status, err), (0, ""))
        when = span(told["began"], meetings.until(told["began"], told["ended"]), True, "%H:%M")
        self.assertIn("The transcripts of these meetings are deleted:\n"
                      f"  {self.meeting['id']}  {when}  laptop  {becomes}\n", out)
        self.assertTrue(counted(out).endswith(
            f"{span(T0 + first * P, T0 + (last + 1) * P - 1)}; 1 meeting loses the words of that "
            "time.\n"), out)

    def left(self) -> list[tuple]:
        """The meetings now: the periods of each, where its transcript stands, and the periods
        whose words are in it."""
        return [((one["start"] - T0) // P, (one["end"] - T0) // P, one["state"],
                 [int(turn["text"].split()[1])
                  for turn in (self.store.heard.transcript(one) or {"turns": []})["turns"]])
                for one in self.store.meetings("acme")]

    def test_one_that_was_heard_by_its_recordings_has_the_words_of_the_others_at_once(self):
        self.hears()
        self.loses(5, 5, self.HAS)
        self.assertEqual(self.left(), [(3, 9, "ready", [3, 4, 6, 7, 8])])
        self.assertEqual(self.store.meetings("acme")[0]["id"], self.meeting["id"])
        self.assertIsNone(self.store.heard.due(), "none of them is heard again")

    def test_one_whose_transcript_was_made_as_a_whole_has_them_once_the_others_were_heard(self):
        """As an earlier JobOS made it. Nothing says which of its words were said when."""
        self.transcribed(self.meeting)
        self.loses(5, 5, self.HAS)
        self.assertEqual(self.left(), [(3, 9, "waiting", [])])
        self.hears()
        self.assertEqual(self.left(), [(3, 9, "ready", [3, 4, 6, 7, 8])])

    def test_one_of_which_too_little_is_left_is_no_meeting_any_more(self):
        self.hears()
        self.loses(4, 7, self.IS_NONE)
        self.assertEqual(self.left(), [])

    def test_one_that_loses_its_beginning_goes_on_as_another_one(self):
        """With the words of the recordings that are left, so whoever wants all of it gone has to
        be told that there may be a rest."""
        self.hears()
        self.loses(3, 4, self.IS_NONE)
        self.assertEqual(self.left(), [(4, 9, "ready", [5, 6, 7, 8])])
        self.assertNotEqual(self.store.meetings("acme")[0]["id"], self.meeting["id"])


if __name__ == "__main__":
    unittest.main()
