"""`jobos server delete --app`: what was recorded while one application was in front goes, by the
log of the windows, with one plan and one question."""

import math
import random
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from jobos import ring
from jobos.server import building, front_delete
from jobos.server.downloads import Downloads
from jobos.server.store import Store
from tests.care_records_case import P, T0, content
from tests.front_case import MAIL, NOTES, OUT, SHEET, Log
from tests.test_care_records_commands import (LATER, STAYS, CommandCase, Keyboard, at, span,
                                              table)

SIGNAL = ("signal", "Signal", "A chat")
MERGE = ("merge", "Mail Merge", "Letters")
BESIDE = ("Only the window in front is noted. What was recorded of Signal beside another window "
          "stays")
TIMES = "These are the times of the recordings that go:"
LOG_WENT = "; the log of the windows of that time is deleted"
REST = ("The same command may not find the rest any more, because the log goes with the "
        "recordings. These delete it:")


class Case(Log, CommandCase):
    maxDiff = None

    def setUp(self):
        super().setUp()
        for number in range(12):
            self.period(number)

    def period(self, number: int, client=None, track: str = ring.VIDEO) -> str:
        """Have the server take the recording of a whole period."""
        return self.deliver(client or self.client, T0 + number * P, T0 + (number + 1) * P - 1,
                            track)

    def left(self, client=None) -> list[int]:
        """The periods, counted from `T0`, of which a computer has a recording of the picture."""
        client = client or self.client
        return [(row["start"] - T0) // P for row in self.store.segments("acme", track=ring.VIDEO)
                if row["client"] == client.id]

    def windows(self, client=None) -> set:
        """The names of the applications in the log of a computer."""
        return {row["name"] for row in self.store._all(
            "SELECT name FROM front WHERE client = ?", ((client or self.client).id,))}

    def times(self, *rows: tuple[str, int, int]) -> list[str]:
        """The lines of the plan that say from when to when recordings go, each given with its
        computer and in seconds after `T0`."""
        return table(*((name, span(T0 + first, T0 + last, sure=True))
                       for name, first, last in rows))

    def restarted(self) -> str:
        """Have a period in which the recorder was started anew twice while the sound went on.
        Signal was in front in the first recording of the picture and in the last. The name of the
        one between them, which stays and keeps the two times apart."""
        self.deliver(self.client, T0 + 12 * P, T0 + 13 * P - 1, ring.AUDIO, size=2_000_000)
        _, between, _ = (self.deliver(self.client, T0 + 12 * P + begins, T0 + 12 * P + ends)
                         for begins, ends in ((0, 90), (105, 195), (210, 299)))
        self.noted((12 * P, SIGNAL), (12 * P + 50, SHEET), (12 * P + 220, SIGNAL),
                   (12 * P + 230, SHEET), end=13 * P)
        return between

    def stretches(self) -> list[tuple[int, int]]:
        """From when to when each deletion went, in seconds after `T0`, the oldest first."""
        return sorted((made["first"] - T0, made["last"] - T0) for made in self.store.deletions())


class Deleting(Case):
    def setUp(self):
        super().setUp()
        self.noted((0, SHEET), (400, SIGNAL), (500, SHEET), (1000, SIGNAL), (1010.5, MAIL),
                   (2500, SIGNAL), (2800, SHEET), end=12 * P)

    def shown(self) -> str:
        """The plan as it is printed."""
        lines = [f"Signal was in front of laptop for 7 min, 3 times, from "
                 f"{span(T0 + 400, T0 + 2800, sure=True)}.",
                 "Whole recordings of five minutes are deleted, with all else that they show: "
                 "4 recordings (0.0 MB).", TIMES,
                 *self.times(("laptop", P, 2 * P - 1), ("laptop", 3 * P, 4 * P - 1),
                             ("laptop", 8 * P, 10 * P - 1)),
                 f"{BESIDE}, unless it lies in one of these recordings.",
                 "The log of the windows of that time is deleted.", STAYS, LATER]
        return "".join(f"{line}\n" for line in lines)

    def test_the_plan_says_for_how_long_it_was_in_front_and_what_goes(self):
        keyboard = Keyboard("n")
        self.assertEqual(self.deletes("--app", "signal", keyboard=keyboard), (
            1, f"{self.shown()}\nIt cannot be undone. Go on? [y/N] Nothing was deleted.\n", ""))
        self.assertEqual((keyboard.asked, self.store.deletions(), self.left()),
                         (1, [], list(range(12))))

    def test_at_y_the_recordings_go_in_which_it_was_in_front_and_no_other(self):
        status, out, err = self.deletes("--app", "Signal", keyboard=Keyboard("y"))
        self.assertEqual((status, err), (0, ""))
        self.assertTrue(out.endswith(
            "Go on? [y/N] Deleted: 4 recordings (0.0 MB), in 3 "
            f"stretches from {span(T0 + P, T0 + 10 * P - 1)}{LOG_WENT}.\n"), out[-300:])
        self.assertEqual(self.left(), [0, 2, 4, 5, 6, 7, 10, 11])
        self.assertEqual(self.windows(), {"LibreOffice Calc", "Mail"})
        self.assertEqual(self.stretches(), [(400, 500), (1000, 1011), (2500, 2800)])
        self.assertEqual({made["state"] for made in self.store.deletions()}, {"done"})

    def test_yes_shows_the_plan_and_asks_nothing(self):
        status, out, err = self.deletes("--app", "signal", "--yes")
        self.assertEqual((status, err), (0, ""))
        self.assertTrue(out.startswith(f"{self.shown()}It cannot be undone.\nDeleted: 4 "), out)

    def test_a_recording_of_that_time_that_comes_later_is_turned_away(self):
        self.deletes("--app", "signal", "--yes")
        name = ring.segment_name(ring.AUDIO, T0 + P)
        self.request(self.client, name, content(name), T0 + 2 * P - 1)
        self.assertNotIn(name, self.names(self.client))
        self.assertIn(self.period(2, track=ring.AUDIO), self.names(self.client))

    def test_a_stretch_narrows_it(self):
        words = self.stretch(T0 + 900, T0 + 2600)
        self.assertEqual(self.deletes("--app", "signal", *words, "--yes")[0], 0)
        self.assertEqual(self.stretches(), [(1000, 1011), (2500, 2600)])
        self.assertEqual(self.left(), [0, 1, 2, 4, 5, 6, 7, 9, 10, 11])
        self.assertIn("Signal", self.windows())

    def test_only_the_computer_on_which_it_was_in_front_loses_something(self):
        tower = self.paired("tower")
        for number in range(12):
            self.period(number, tower)
        self.noted((0, SHEET), end=6 * P, client=tower)
        self.noted((6 * P, SIGNAL), end=7 * P, client=tower)
        _, out, _ = self.deletes("--app", "signal", keyboard=Keyboard("n"))
        self.assertEqual(out.split("\n")[1:3], [
            "Signal was in front of tower for 5 min, once, from "
            f"{span(T0 + 6 * P, T0 + 7 * P, sure=True)}.",
            "Whole recordings of five minutes are deleted, with all else that they show: "
            "5 recordings (0.0 MB)."])
        self.assertIn("\n".join([TIMES, *self.times(
            ("laptop", P, 2 * P - 1), ("laptop", 3 * P, 4 * P - 1), ("laptop", 8 * P, 10 * P - 1),
            ("tower", 6 * P, 7 * P - 1)), BESIDE]), out)
        self.assertEqual(self.deletes("--app", "signal", "--client", "tower", "--yes")[0], 0)
        self.assertEqual((self.left(), len(self.left(tower))), (list(range(12)), 11))
        self.assertEqual(self.deletes("--app", "signal", "--yes")[0], 0)
        self.assertEqual((len(self.left()), len(self.left(tower))), (8, 11))

    def test_the_plan_names_what_goes_with_the_recordings_each_thing_once(self):
        """The first meeting loses the words of two of the stretches, and the second one none."""
        self.day(self.client, T0, "qqqqLLLLqqqqLLLqqqq")
        self.watch.once()
        meeting, other = self.store.meetings("acme")
        note = self.written("meeting", "The plan", meeting=meeting["id"], input=meeting["sound"])
        day = self.written("day", "Saturday", day=at(T0 + 1000, "%Y-%m-%d"))
        _, out, _ = self.deletes("--app", "signal", keyboard=Keyboard("n"))
        self.assertIn("\n".join([
            "The transcripts of these meetings are deleted:",
            *table((meeting["id"], span(T0 + 3 * P, T0 + 9 * P, True, "%H:%M"), "laptop",
                    "what is left of it has a new transcript, where it still is a meeting")),
            "These records of the meetings are deleted:",
            f"  {note['id']}  {span(T0 + 3 * P, T0 + 9 * P, True, '%H:%M')}  The plan",
            "These records of days may mention that time and are kept. `--day-notes` deletes them "
            "as well:", f"  {day['id']}  {day['day']}  Saturday", ""]), out)
        self.assertNotIn(other["id"], out)
        _, out, _ = self.deletes("--app", "signal", "--day-notes", "--yes")
        self.assertIn("; 1 meeting loses the words of that time; the record of the meeting of "
                      f"{span(T0 + 3 * P, T0 + 9 * P, False, '%H:%M')} is deleted; 1 other record "
                      "is deleted.\n", out)
        self.assertEqual(self.store.notes.listed("acme")[0], [])

    def test_the_time_between_two_visits_is_none_of_its(self):
        """However short another application was in front there. In capitals it is the same one, and
        is called as it was called last."""
        self.noted((0, SHEET), (400, SIGNAL), (420, MAIL), (428, ("signal", "SIGNAL", "A call")),
                   (448, SHEET), end=12 * P)
        _, out, _ = self.deletes("--app", "Signal", keyboard=Keyboard("n"))
        self.assertEqual(out.split("\n")[0],
                         "SIGNAL was in front of laptop for 40 s, 2 times, from "
                         f"{span(T0 + 400, T0 + 448, sure=True)}.")

    def test_a_download_that_is_made_of_two_of_the_stretches_is_named_once(self):
        """The first of them takes it, and the plan of the second has it as well."""
        asks = Downloads(self.store, self.archive).ask
        with mock.patch.object(building, "cut", lambda archive, job, picture, first, ffmpeg:
                               max(picture["start"], first)):
            number, other = (asks("acme", T0 + first * P, T0 + last * P, None, "page")[0]["number"]
                             for first, last in ((1, 4), (5, 7)))
        _, out, _ = self.deletes("--app", "signal", "--yes")
        self.assertIn("\n".join([
            "These downloads are made from recordings of that time and are deleted:",
            *table((str(number), span(T0 + P, T0 + 4 * P, sure=True))), STAYS, ""]), out)
        self.assertTrue(out.endswith(f"; 1 download is deleted: {number}.\n"), out[-300:])
        self.assertEqual([row["number"] for row in self.store._all("SELECT * FROM downloads")],
                         [other])

    def test_a_record_that_is_being_written_is_named_once(self):
        """The plans of two stretches can name it, and so can the answers."""
        writing = [{"from": T0, "to": T0 + 9 * P}]
        with mock.patch.object(self.store.records, "being_written", lambda *_: writing):
            _, out, _ = self.deletes("--app", "signal", "--yes")
        for sure, part in zip((True, False), out.partition("It cannot be undone.")[::2]):
            said = (f"A record of the meeting of {span(T0, T0 + 9 * P, sure, '%H:%M')} was being "
                    "written. It is not kept, but its message may still arrive.")
            self.assertEqual((part.count("being written"), part.count(said)), (1, 1), part)

    def test_up_to_eight_times_are_told_of_each_computer(self):
        """And then how many more there are."""
        tower = self.paired("tower")
        for number in range(40):
            self.period(number, tower)
            if number >= 12:        # those before are there (`Case.setUp`)
                self.period(number)
        looks = [(number * P + at, window) for number in range(0, 40, 2)
                 for at, window in ((0, SIGNAL), (10, SHEET))]
        for count, client in ((20, self.client), (17, tower)):
            self.noted(*looks[:2 * count], end=40 * P, client=client)
        _, out, _ = self.deletes("--app", "signal", keyboard=Keyboard("n"))
        told = [("laptop", number * P, (number + 1) * P - 1) for number in range(0, 16, 2)]
        lines = [*self.times(*told), "  laptop  and 12 more",
                 *(line.replace("laptop", "tower ") for line in self.times(*told)),
                 "  tower   and 9 more"]
        self.assertIn("\n".join([TIMES, *lines, BESIDE]), out)
        self.noted(*looks[:18], end=40 * P, client=tower)
        self.assertIn("  tower   and 1 more\n", self.deletes("--app", "signal",
                                                             keyboard=Keyboard("n"))[1])
        self.noted(*looks[:16], end=40 * P, client=tower)
        self.assertNotIn("  tower   and", self.deletes("--app", "signal",
                                                       keyboard=Keyboard("n"))[1])

    def test_a_recording_that_two_of_the_times_share_counts_once(self):
        """The two times are two deletions, and the plans of both have the sound."""
        between = self.restarted()
        _, out, _ = self.deletes("--app", "signal", *self.stretch(T0 + 12 * P, T0 + 13 * P),
                                 "--yes")
        self.assertEqual(out.count(": 3 recordings (2.0 MB)"), 2, out)
        self.assertIn("\n".join([TIMES, *self.times(("laptop", 12 * P, 13 * P - 1)), BESIDE]), out)
        self.assertEqual(self.names(self.client)[-1], between)

    def test_two_recordings_are_of_one_time_with_ten_seconds_between_them(self):
        """That is the rule for the moments between two files (`ring.LATE_SECONDS`)."""
        for first, last in ((0, 90), (100, 299), (300, 390), (401, 599)):
            self.deliver(self.client, T0 + 12 * P + first, T0 + 12 * P + last)
        self.noted((12 * P, SIGNAL), end=14 * P)
        _, out, _ = self.deletes("--app", "signal", *self.stretch(T0 + 12 * P, T0 + 14 * P),
                                 keyboard=Keyboard("n"))
        self.assertIn("\n".join([TIMES, *self.times(
            ("laptop", 12 * P, 13 * P + 90), ("laptop", 13 * P + 101, 14 * P - 1)), BESIDE]), out)

    def test_a_recording_without_a_known_end_is_told_to_count_to_the_end_of_its_period(self):
        self.deliver(self.client, T0 + 12 * P + 7)
        self.noted((12 * P + 20, SIGNAL), (12 * P + 30, SHEET), end=13 * P)
        words = self.stretch(T0 + 12 * P, T0 + 13 * P)
        said = "A recording without a known end counts to the end of its five minutes."
        _, out, _ = self.deletes("--app", "signal", *words, keyboard=Keyboard("n"))
        self.assertIn("\n".join([TIMES, *self.times(("laptop", 12 * P + 7, 13 * P)), said, BESIDE]),
                      out)
        self.assertNotIn(said, self.deletes("--app", "signal", *self.stretch(T0, T0 + 12 * P),
                                            keyboard=Keyboard("n"))[1])

    def test_a_time_without_a_recording_loses_what_is_noted_of_it(self):
        self.noted((20 * P, SIGNAL), (20 * P + 60, SHEET), end=21 * P)
        status, out, _ = self.deletes("--app", "signal", *self.stretch(T0 + 20 * P, T0 + 21 * P),
                                      "--yes")
        self.assertEqual(status, 0)
        self.assertIn(f"The server has no recording of that time.\n{BESIDE}.\n"
                      "The log of the windows of that time is deleted.\n", out)
        self.assertEqual(self.stretches(), [(20 * P, 20 * P + 60)])
        self.assertEqual([one for one in self.kept() if one[0] >= 20 * P], [])


class WhichApplication(Case):
    def refused(self, *words) -> str:
        status, out, err = self.deletes(*words, "--yes")
        self.assertEqual((status, out, self.store.deletions()), (1, "", []))
        return err

    def test_a_part_of_several_names_deletes_nothing_and_lists_them(self):
        self.noted((0, MAIL), (300, MERGE), (600, NOTES), end=900)
        self.assertEqual(self.refused("--app", "MAI"), (
            'jobos: more than one application has "MAI" in its name: Mail, Mail Merge. Give the '
            "whole name of one\n"))

    def test_a_whole_name_is_the_application_that_has_it(self):
        self.noted((0, MAIL), (300, MERGE), (600, NOTES), end=900)
        self.assertEqual(self.deletes("--app", " mail ", "--yes")[0], 0)
        self.assertEqual((self.left()[:3], self.windows()), ([1, 2, 3], {"Mail Merge",
                                                                         "Text Editor"}))
        self.assertEqual(self.deletes("--app", "merge", "--yes")[0], 0)
        self.assertEqual(self.windows(), {"Text Editor"})

    def test_one_that_was_never_in_front_is_told(self):
        self.noted((0, MAIL), (300, OUT), end=12 * P)
        for words in (("--app", "signal"), ("--app", "sig\x1bnal")):
            shown = words[1].replace("\x1b", "\\x1b")
            self.assertEqual(self.refused(*words), (
                f'jobos: no application with "{shown}" in its name was in front of a recorded '
                "computer of acme, as far as that is noted\n"))
        self.assertEqual(self.refused("--app", " "),
                         "jobos: an application is asked for by a part of its name\n")

    def test_where_it_is_not_found_it_says_of_which_times_nothing_is_noted(self):
        """Of each computer, also of a short time."""
        tower = self.paired("tower")
        self.period(1, tower)
        self.noted((0, MAIL), end=2 * P)
        nowhere = ('jobos: no application with "signal" in its name was in front of a recorded '
                   "computer of acme, as far as that is noted. Nothing is noted of the windows of ")
        there = "so `--app` finds nothing there"
        self.assertEqual(self.refused("--app", "signal"), (
            f"{nowhere}laptop from {span(T0 + 2 * P, T0 + 12 * P - 1)}, {there}. Nothing is noted "
            f"of the windows of tower from {span(T0 + P, T0 + 2 * P - 1)}, {there}\n"))
        first, last = T0 + 2 * P - 5, T0 + 2 * P + 4
        self.assertEqual(
            self.refused("--app", "signal", "--client", "laptop", *self.stretch(first, last)),
            f"{nowhere}laptop from {span(T0 + 2 * P, last)}, {there}\n")

    def test_without_a_log_it_says_that_nothing_is_noted(self):
        said = ("jobos: nothing is noted of the windows of acme in that time, so nothing can be "
                "found by the name of an application. Without --app a stretch is deleted, whatever "
                "was in front\n")
        self.assertEqual(self.refused("--app", "signal"), said)
        self.noted((0, SIGNAL), end=300)
        self.assertEqual(self.refused("--app", "signal", *self.stretch(T0 + 600, T0 + 900)), said)

    def test_one_line_says_where_the_log_does_not_reach(self):
        self.noted((3 * P, SIGNAL), end=12 * P)
        _, out, _ = self.deletes("--app", "signal", keyboard=Keyboard("n"))
        self.assertIn(f"{BESIDE}, unless it lies in one of these recordings.\nNothing is noted "
                      f"of the windows of laptop from {span(T0, T0 + 3 * P)}, so `--app` finds "
                      "nothing there.\n", out)

    def test_a_stretch_or_an_application_has_to_be_named(self):
        for words in ((), ("--client", "laptop"), ("--to", str(T0), "--app", "x")):
            status, out, err = self.deletes(*words, "--yes")
            self.assertEqual((status, out), (2, ""), words)
            self.assertIn("usage: jobos server delete", err)

    def test_a_name_does_not_drive_the_terminal(self):
        self.noted((0, ("a", "Chat\x1b[2J", "t")), end=300)
        _, out, _ = self.deletes("--app", "chat", keyboard=Keyboard("n"))
        self.assertTrue(out.startswith("Chat\\x1b[2J was in front of laptop for 5 min, "), out)
        self.assertNotIn("\x1b", out)


class SeveralStretches(unittest.TestCase):
    def test_a_record_that_surely_goes_with_one_of_them_is_in_no_doubt(self):
        sure = {"id": "n_1", "title": "The plan", "meeting": "20260314T1015-4998"}
        unsure = {**sure, "unsure": True}
        for first, then in ((sure, unsure), (unsure, sure)):
            with self.subTest(first=first):
                whole = front_delete._as_one([{"removed": None, "replies": 0, "plan": {
                    "notes": [note], "copies": [], "read": {},
                    "replies": {"of": [], "tasks": [], "unnamed": 0, "unnamed_tasks": 0},
                    "work": {"pieces": [], "minutes": 0, "sentences": []}}}
                    for note in (first, then)])
                self.assertEqual(whole["plan"]["notes"], [sure])


class Together(Case):
    """Which times are one deletion."""

    def test_two_times_in_one_recording_or_in_neighboring_ones_are_one(self):
        self.noted((0, SHEET), (310, SIGNAL), (320, MAIL), (500, SIGNAL), (510, MAIL),
                   (650, SIGNAL), (660, MAIL), (1300, SIGNAL), (1310, MAIL), end=12 * P)
        self.deletes("--app", "signal", "--yes")
        self.assertEqual(self.stretches(), [(310, 660), (1300, 1310)])
        self.assertEqual(self.left(), [0, 3, 5, 6, 7, 8, 9, 10, 11])

    def test_the_recordings_of_another_computer_do_not_keep_them_apart(self):
        self.deliver(self.paired("tower"), T0 + 430, T0 + 480)
        self.noted((0, SHEET), (310, SIGNAL), (320, MAIL), (500, SIGNAL), (510, MAIL), end=600)
        self.deletes("--app", "signal", "--yes")
        self.assertEqual(self.stretches(), [(310, 510)])

    def test_what_lies_between_two_times_far_apart_can_still_come(self):
        """Nothing of it has arrived yet. One deletion of all of it would turn that away."""
        self.noted((20 * P, SIGNAL), (20 * P + 60, SHEET), (25 * P, SIGNAL), (25 * P + 60, SHEET),
                   end=26 * P)
        self.deletes("--app", "signal", "--yes")
        self.assertEqual(self.stretches(), [(20 * P, 20 * P + 60), (25 * P, 25 * P + 60)])
        self.assertIn(self.period(22), self.names(self.client))

    def test_each_pairing_of_the_computer_loses_its_recordings_of_that_time(self):
        """A pairing also delivers what the one before it had left on the computer."""
        self.noted((0, SIGNAL), end=2 * P)
        self.store.leave(self.client.id)
        self.now += 1
        anew = self.paired()
        self.period(1, anew, ring.AUDIO)
        self.deletes("--app", "signal", "--yes")
        self.assertEqual((self.left()[0], self.names(anew)), (2, []))

    def test_no_recording_goes_in_which_it_was_not_in_front(self):
        """Within a period too: where the recorder was started anew, one of them has several."""
        between = self.deliver(self.client, T0 + 12 * P + 100, T0 + 12 * P + 199)
        self.deliver(self.client, T0 + 12 * P, T0 + 12 * P + 90)
        self.period(13)
        self.noted((12 * P, SIGNAL), (12 * P + 50, SHEET), (13 * P + 20, SIGNAL), end=14 * P)
        self.deletes("--app", "signal", "--yes")
        self.assertEqual(self.stretches(), [(12 * P, 12 * P + 50), (13 * P + 20, 14 * P)])
        self.assertEqual(self.names(self.client)[-1], between)

    def test_a_long_time_is_read_as_often_however_often_the_application_was_in_front(self):
        """Once to find the stretches, once for the server's plan and once for the question."""
        self.noted(*((number * P + at, window) for number in range(12)
                     for at, window in ((0, SIGNAL), (10, SHEET), (20, SIGNAL), (30, SHEET))),
                   end=12 * P)
        real, read = Store.segments, []

        def segments(store, *words):
            rows = real(store, *words)
            read.extend(rows)
            return rows

        with mock.patch.object(Store, "segments", segments):
            _, out, _ = self.deletes("--app", "signal", keyboard=Keyboard("n"))
        self.assertIn("for 4 min, 24 times, from ", out)
        self.assertEqual(len(read), 3 * 12)

    def test_the_stretches_are_those_of_the_rule(self):
        """Which is written here as it reads, and goes through all recordings each time."""
        rng = random.Random(19)
        for _ in range(400):
            rows, start = [], 0
            while start < 6 * P:
                end = min(start + rng.choice((3, 80, P)), (start // P + 1) * P - 1)
                rows += [{"client": rng.choice("ab"), "name": f"{start} {track}", "start": start,
                          "ended": rng.choice((end, end, end, None))}
                         for track in range(rng.choice((0, 1, 1, 2)))]
                start = end + rng.choice((1, 1, 15, 200))
            edges = sorted(rng.sample(range(6 * P), 2 * rng.randint(1, 8)))
            visits = [{"start": first + rng.random(), "until": until + rng.random()}
                      for first, until in zip(edges[::2], edges[1::2])]
            store = SimpleNamespace(segments=lambda job, first, last: [
                {**row} for row in rows if first <= row["start"] < last])
            with self.subTest(rows=rows, visits=visits):
                self.assertEqual(front_delete._stretches(store, "acme", ["a"], visits),
                                 self.by_the_rule([row for row in rows if row["client"] == "a"],
                                                  visits))

    def test_a_recording_without_a_known_end_can_hold_the_first_seconds_of_the_next_period(self):
        """So the second of these visits takes it, and it does not keep the two apart."""
        self.deliver(self.client, T0 + 12 * P + 5)
        self.noted((12 * P + 1, SIGNAL), (12 * P + 3, SHEET), (13 * P + 8, SIGNAL),
                   (13 * P + 9, SHEET), end=14 * P)
        self.deletes("--app", "signal", "--yes")
        self.assertEqual(self.stretches(), [(12 * P + 1, 13 * P + 9)])

    def by_the_rule(self, rows: list[dict], visits: list[dict]) -> list[tuple[int, int]]:
        def held(first: int, last: int) -> set[str]:
            return {row["name"] for row in rows
                    if ring.may_hold(row["start"], row["ended"], first, last)}

        found, goes = [], set()
        for visit in visits:
            first, last = math.floor(visit["start"]), math.ceil(visit["until"])
            begins = found[-1][0] if found else first
            near = bool(found) and first // P - (found[-1][1] - 1) // P <= 1
            if near and held(begins, last) == goes | held(first, last):
                found[-1], goes = (begins, max(found[-1][1], last)), goes | held(first, last)
            else:
                found.append((first, last))
                goes = held(first, last)
        return found


class InBetween(Case):
    """What happens while the person reads or the server works."""

    def setUp(self):
        super().setUp()
        self.noted((0, SHEET), (400, SIGNAL), (500, SHEET), (1000, SIGNAL), (1010.5, MAIL),
                   end=12 * P)

    def later(self) -> str:
        """While the person reads, a recording comes that reaches further than what is shown."""
        self.deliver(self.client, T0 + 990, T0 + 4 * P + 7)
        return "y"

    def test_a_plan_that_has_grown_is_shown_and_asked_again(self):
        """What was deleted by then stays deleted, and is said."""
        keyboard = Keyboard(self.later, "n")
        status, out, err = self.deletes("--app", "signal", keyboard=keyboard)
        self.assertEqual((status, err, keyboard.asked), (1, "", 2))
        _, between, again = out.partition("By now more would go than you were shown, so this was "
                                          "stopped there. This is what goes now:\n")
        self.assertTrue(between, out)
        self.assertTrue(again.startswith("Signal was in front of laptop for 10 s, once, from "),
                        again)
        self.assertTrue(again.endswith(
            "Go on? [y/N] Nothing more was deleted.\nDeleted: 1 recording (0.0 MB), "
            f"from {span(T0 + P, T0 + 2 * P - 1)}{LOG_WENT}.\n"), again[-300:])
        self.assertEqual(self.stretches(), [(400, 500)])

    def test_at_the_second_y_the_rest_goes_and_all_of_it_is_counted(self):
        status, out, err = self.deletes("--app", "signal", keyboard=Keyboard(self.later, "y"))
        self.assertEqual((status, err), (0, ""))
        self.assertTrue(out.endswith("Deleted: 3 recordings (0.0 MB), "
                                     f"in 2 stretches from {span(T0 + P, T0 + 4 * P + 7)}"
                                     f"{LOG_WENT}.\n"), out)

    def grown(self, meanwhile=lambda: None, after: int = 1):
        """In the place of the request to the server: `after` so many deletions more would go,
        once, and something else happens `meanwhile`."""
        asked = []

        def deletion(dirs, job, body):
            if "within" in body:
                asked.append(body)
                if len(asked) == after + 1:
                    meanwhile()
                    return 409, {}
            return 200, self.deletions.by_owner(job, body)
        return mock.patch("jobos.server.cli._deletion", deletion)

    def gone(self) -> None:
        """Somebody deletes the second time at which the application was in front."""
        self.deletions.by_owner("acme", {"from": T0 + 1000, "to": T0 + 1011,
                                         "within": {"from": T0 + 3 * P, "to": T0 + 4 * P}})

    def test_what_is_left_is_of_the_application_that_was_shown(self):
        """And of no other one that has the name in its own."""
        self.noted((0, SHEET), (400, MAIL), (500, SHEET), (1000, MAIL), (1010.5, MERGE),
                   end=12 * P)
        with self.grown(self.gone):
            status, out, err = self.deletes("--app", "mail", "--yes")
        self.assertEqual((status, err), (0, ""))
        self.assertTrue(out.endswith(
            "By now more would go than you were shown, so this was stopped there. Nothing is left "
            "of Mail.\nDeleted: 1 recording (0.0 MB), from "
            f"{span(T0 + P, T0 + 2 * P - 1)}{LOG_WENT}.\n"), out)
        self.assertEqual(self.left(), [0, 2, *range(4, 12)])
        self.assertIn("Mail Merge", self.windows())

    def test_where_somebody_else_has_deleted_all_of_it_nothing_is(self):
        with self.grown(self.gone, after=0):
            status, out, err = self.deletes("--app", "signal", *self.stretch(T0 + 900, T0 + 1500),
                                            "--yes")
        self.assertEqual((status, err), (0, ""))
        self.assertTrue(out.endswith("Nothing is left of Signal.\nNothing was deleted.\n"), out)

    def test_what_was_shown_goes_also_where_the_log_has_it_no_longer(self):
        """A recording of the sound takes the log of all its time with it, and a recording of the
        picture in that time can go later than that."""
        between = self.restarted()
        with self.grown():
            status, out, _ = self.deletes("--app", "signal", *self.stretch(
                T0 + 12 * P, T0 + 13 * P), "--yes")
        again = out.partition("This is what goes now:\n")[2]
        self.assertTrue(again.startswith("Signal was in front of laptop for 10 s, once, from "),
                        out)
        self.assertEqual((status, self.names(self.client)[12:]), (0, [between]))

    def test_what_the_log_has_since_goes_too(self):
        """Also where it goes on from what was shown."""
        def meanwhile():
            self.noted((990, SHEET), (995.5, SIGNAL), (1005, SHEET), (1006, SIGNAL),
                       (1008, SHEET), (3000, SIGNAL), (3005, SHEET), end=12 * P)

        with self.grown(meanwhile):
            _, out, _ = self.deletes("--app", "signal", "--yes")
        self.assertIn("This is what goes now:\nSignal was in front of laptop for 20 s, 2 times, "
                      f"from {span(T0 + 995, T0 + 3005, sure=True)}.\n", out)
        self.assertEqual(self.left(), [0, 2, *range(4, 10), 11])

    def test_a_meeting_counts_once_however_often_it_was_asked(self):
        """At the first `y` more would go of the first stretch, so nothing is deleted, and both
        plans have the meeting."""
        self.day(self.client, T0, "qLLLLqqqqq")
        self.watch.once()

        def later():
            self.deliver(self.client, T0 + 390, T0 + 2 * P + 7)
            return "y"

        _, out, _ = self.deletes("--app", "signal", keyboard=Keyboard(later, "y"))
        self.assertEqual(out.count("The transcripts of these meetings are deleted:\n"), 2)
        self.assertTrue(out.endswith("; 1 meeting loses the words of that time.\n"), out[-300:])

    def test_a_meeting_that_was_not_reached_does_not_count(self):
        """Only the second stretch lies in it, and that has grown."""
        self.day(self.client, T0, "qqqLLLqqqq")
        self.watch.once()
        _, out, _ = self.deletes("--app", "signal", keyboard=Keyboard(self.later, "n"))
        self.assertEqual(out.count("The transcripts of these meetings are deleted:\n"), 2)
        self.assertTrue(out.endswith(
            "Nothing more was deleted.\nDeleted: 2 recordings (0.0 MB), "
            f"from {span(T0 + P, T0 + 2 * P - 1)}{LOG_WENT}.\n"), out[-300:])

    def ended(self, *words, by=KeyboardInterrupt, body=lambda body: "within" in body, client=None):
        """Run the command, and have it end by Ctrl-C at the second request that deletes, or at the
        first one after a deletion of which `body` says so. What it printed as an error."""
        def deletion(dirs, job, asked):
            if body(asked) and self.store.deletions():
                raise by
            return 200, self.deletions.by_owner(job, asked)

        with mock.patch("jobos.server.cli._deletion", deletion):
            status, _, err = self.deletes("--app", "signal", *words)
        self.assertEqual(status, 1)
        return err

    def command_for(self, first: int, last: int, *more) -> str:
        """The line that deletes a stretch, given in seconds after `T0`."""
        begins, ends = (datetime.fromtimestamp(T0 + at).astimezone().isoformat()
                        for at in (first, last))
        return " ".join(["  jobos server delete acme --from", begins, "--to", ends, *more])

    def run_the_lines(self, err: str) -> None:
        for line in err.split("\n"):
            if line.startswith("  jobos server delete "):
                self.assertEqual(self.command(*line.split()[2:])[::2], (0, ""), line)

    def test_a_command_that_is_ended_names_what_deletes_the_rest(self):
        self.noted((0, SHEET), (400, SIGNAL), (500, SHEET), (1000, SIGNAL), (1010.5, MAIL),
                   (2500, SIGNAL), (2800, SHEET), end=12 * P)
        self.assertEqual(self.ended("--yes"), "\n".join([
            "\njobos: the command was ended before everything was deleted. The server goes on with "
            "what it was asked for: `jobos server deletions acme` says where it stands. " + REST,
            self.command_for(1000, 1011, "--client laptop --yes"),
            self.command_for(2500, 2800, "--client laptop --yes"), ""]))
        self.assertEqual(self.stretches(), [(400, 500)])

    def test_they_delete_what_the_same_command_no_longer_finds(self):
        """The sound that went took the log of all its time."""
        between = self.restarted()
        words = self.stretch(T0 + 12 * P, T0 + 13 * P)
        err = self.ended(*words, "--yes")
        self.assertEqual(len(self.names(self.client)), 12 + 2)
        self.assertIn("jobos: nothing is noted of the windows of acme in that time",
                      self.deletes("--app", "signal", *words, "--yes")[2])
        self.run_the_lines(err)
        self.assertEqual(self.names(self.client)[12:], [between])

    def test_they_ask_and_keep_what_the_command_was_to_keep(self):
        for words in ([], ["--keep-notes"], ["--day-notes"]):
            with self.subTest(words=words):
                self.noted((400, SIGNAL), (500, SHEET), end=600)
                with mock.patch("jobos.server.cli._agreed", lambda terminal: True), \
                        mock.patch("jobos.setup.Terminal.interactive", lambda _: True):
                    err = self.ended(*words)
                self.assertIn(self.command_for(1000, 1011, "--client laptop", *words) + "\n", err)

    def test_they_name_a_computer_so_that_it_is_the_one_that_is_meant(self):
        """By its name where that is one word for a shell and no other computer has it, and else by
        the pairing that brought the log."""
        for name in ("tower", "Anna's tower", "-tower", "$HOME", "laptop"):
            with self.subTest(name=name):
                other = self.paired(name)
                self.period(1, other)
                self.noted((400, SIGNAL), (500, SHEET), end=600, client=other)
                err = self.ended("--yes")
                self.assertIn(self.command_for(400, 500, "--client", "tower" if name == "tower"
                                               else other.id, "--yes") + "\n", err)
                self.run_the_lines(err)
                self.assertEqual(self.names(other), [])

    def test_they_name_one_pairing_where_the_command_was_about_one(self):
        """The name would stand for every pairing of the computer."""
        err = self.ended("--client", self.client.id, "--yes")
        self.assertIn(self.command_for(1000, 1011, "--client", self.client.id, "--yes"), err)
        self.assertIn(self.command_for(1000, 1011, "--client laptop"),
                      self.ended("--client", "laptop", "--yes"))

    def test_an_error_in_between_names_them_too(self):
        err = self.ended("--yes", by=ValueError("the server at 127.0.0.1:1 gave no answer"))
        self.assertTrue(err.startswith("jobos: the server at 127.0.0.1:1 gave no answer. " + REST
                                       + "\n" + self.command_for(1000, 1011)), err)

    def test_so_does_one_that_is_ended_before_it_asks_again(self):
        def deletion(dirs, job, body):
            if not self.store.deletions():
                return 200, self.deletions.by_owner(job, body)
            if "within" in body:
                return 409, {}      # more would go
            raise KeyboardInterrupt

        with mock.patch("jobos.server.cli._deletion", deletion):
            _, _, err = self.deletes("--app", "signal", "--yes")
        self.assertIn(REST + "\n" + self.command_for(1000, 1011), err)

    def test_before_anything_is_deleted_there_is_no_rest(self):
        with mock.patch("jobos.server.cli._deletion", side_effect=KeyboardInterrupt):
            status, _, err = self.deletes("--app", "signal", "--yes")
        self.assertEqual((status, err), (130, "\njobos: ended by Ctrl-C, before it was done.\n"))

    def test_what_could_not_be_removed_yet_is_said(self):
        real = self.deletions.by_owner
        with mock.patch.object(self.deletions, "by_owner", lambda job, body: {
                **real(job, body), "unfinished": 0 if body.get("dry") else 1}):
            status, out, err = self.deletes("--app", "signal", "--yes")
        self.assertEqual(status, 1)
        self.assertIn("Removed from the records: 2 recordings", out)
        self.assertIn("jobos: 2 things could not be removed yet, such as a file that another "
                      "program has open.", err)


if __name__ == "__main__":
    unittest.main()
