"""`jobos server delete --app`: what was recorded while one application was in front goes, by the
log of the windows, with one plan and one question."""

import unittest
from unittest import mock

from jobos import ring
from jobos.server import building
from jobos.server.downloads import Downloads
from tests.care_records_case import P, T0, content
from tests.front_case import MAIL, NOTES, OUT, SHEET, Log
from tests.test_care_records_commands import (LATER, STAYS, CommandCase, Keyboard, at, span,
                                              table)

SIGNAL = ("signal", "Signal", "A chat")
MERGE = ("merge", "Mail Merge", "Letters")
BESIDE = ("Only the window in front is noted. What was recorded of Signal beside another window "
          "stays")
TIMES = "These are the times of the recordings that go:"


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
                 "4 recordings (0.0 MB) and the words read from them.", TIMES,
                 *self.times(("laptop", P, 2 * P - 1), ("laptop", 3 * P, 4 * P - 1),
                             ("laptop", 8 * P, 10 * P - 1)),
                 f"{BESIDE}, unless it lies in one of these recordings.", STAYS, LATER]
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
            "Go on? [y/N] Deleted: 4 recordings (0.0 MB) and the words read from them, in 3 "
            f"stretches from {span(T0 + P, T0 + 10 * P - 1)}.\n"), out[-300:])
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
            "5 recordings (0.0 MB) and the words read from them."])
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
            "These records of the meetings are deleted:", f"  {note['id']}  The plan",
            "These records of days may mention that time and are kept. `--day-notes` deletes them "
            "as well:", f"  {day['id']}  {day['day']}  Saturday", ""]), out)
        self.assertNotIn(other["id"], out)
        _, out, _ = self.deletes("--app", "signal", "--day-notes", "--yes")
        self.assertIn("; 1 meeting loses the words of that time; 2 records are deleted.\n", out)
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
        """The recorder was started anew twice within a period, and the sound went on. The picture
        between the two times stays, so they are two deletions, and both plans have the sound."""
        self.deliver(self.client, T0 + 12 * P, T0 + 13 * P - 1, ring.AUDIO, size=2_000_000)
        first, between, last = (self.deliver(self.client, T0 + 12 * P + begins, T0 + 12 * P + ends)
                                for begins, ends in ((0, 90), (105, 195), (210, 299)))
        self.noted((12 * P, SIGNAL), (12 * P + 50, SHEET), (12 * P + 220, SIGNAL),
                   (12 * P + 230, SHEET), end=13 * P)
        _, out, _ = self.deletes("--app", "signal", *self.stretch(T0 + 12 * P, T0 + 13 * P),
                                 "--yes")
        self.assertEqual(out.count(": 3 recordings (2.0 MB) and the words read from them"), 2, out)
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
        self.assertIn("The server has no recording of that time. What it has noted of the windows "
                      f"is deleted.\n{BESIDE}.\n", out)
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
            "Go on? [y/N] Nothing more was deleted.\nDeleted: 1 recording (0.0 MB) and the words "
            f"read from it, from {span(T0 + P, T0 + 2 * P - 1)}.\n"), again[-300:])
        self.assertEqual(self.stretches(), [(400, 500)])

    def test_at_the_second_y_the_rest_goes_and_all_of_it_is_counted(self):
        status, out, err = self.deletes("--app", "signal", keyboard=Keyboard(self.later, "y"))
        self.assertEqual((status, err), (0, ""))
        self.assertTrue(out.endswith("Deleted: 3 recordings (0.0 MB) and the words read from them, "
                                     f"in 2 stretches from {span(T0 + P, T0 + 4 * P + 7)}.\n"), out)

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
            "Nothing more was deleted.\nDeleted: 2 recordings (0.0 MB) and the words read from "
            f"them, from {span(T0 + P, T0 + 2 * P - 1)}.\n"), out[-300:])

    def test_a_command_that_is_ended_says_that_the_rest_is_there(self):
        def deletion(dirs, job, body):
            """In the place of the request: Ctrl-C at the second one that deletes."""
            if "within" in body and self.store.deletions():
                raise KeyboardInterrupt
            return 200, self.deletions.by_owner(job, body)

        with mock.patch("jobos.server.cli._deletion", deletion):
            status, _, err = self.deletes("--app", "signal", "--yes")
        self.assertEqual((status, err), (
            1, "\njobos: the command was ended before everything was deleted. The server goes on "
               "with what it was asked for: `jobos server deletions acme` says where it stands, "
               "and the same command deletes the rest\n"))
        self.assertEqual(self.stretches(), [(400, 500)])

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
