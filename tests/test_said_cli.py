"""`jobos server search` where it tells what was said in a job's meetings: that it stands under what
stood on the screens, what `--screens` and `--said` leave out, and how a place is printed."""

import json
import unittest

from tests.clock_case import CASES
from tests.job_times_case import SAID, TimesCase
from tests.said_case import Meetings
from tests.test_text_cli import CommandCase, at, span
from tests.text_search_case import T0, line

HOUR = 3600
DAY = 24 * HOUR


class SaidCommand(Meetings, CommandCase):
    def said(self, *words) -> list[str]:
        return self.printed("search", "acme", *words, "--said")


class BothKinds(SaidCommand):
    def setUp(self):
        super().setUp()
        self.shown(T0, (0, [line("north.md - Notes", 10, 700), "Booked as found stock."]),
                   (60, "nothing"), ended=T0 + 300)
        self.held = self.meeting(T0, (5, "them", "We found the stock."), (9, "me", "All of it?"))

    def test_what_was_said_stands_under_what_stood_on_the_screens_each_with_a_heading(self):
        screens = self.printed("search", "acme", "found", "stock", "--screens")
        said = self.said("found", "stock")
        self.assertEqual(screens[0],
                         '"found" and "stock" stood on the screen together once:')
        self.assertEqual(said[0], '"found" and "stock" came up in meetings together once:')
        self.assertEqual(self.printed("search", "acme", "found", "stock"), [*screens, "", *said])

    def test_the_one_kind_or_the_other(self):
        for option, there, other in (("--screens", "north.md", self.held),
                                     ("--said", self.held, "north.md")):
            with self.subTest(option=option):
                printed = "\n".join(self.printed("search", "acme", "found", option))
                self.assertIn(there, printed)
                self.assertNotIn(other, printed)
        status, out, err = self.command("search", "acme", "found", "--screens", "--said")
        self.assertEqual((status, out), (2, ""))
        self.assertIn("not allowed with", err)

    def test_going_on_is_with_the_kind_whose_line_names_the_word(self):
        self.shown(T0 + 300, (0, "found"), ended=T0 + 600)
        self.meeting(T0 + DAY, (0, "me", "Found again."))
        self.now = T0 + 2 * DAY
        printed = self.printed("search", "acme", "found", "--limit", "1")
        lines = [one for one in printed if one.startswith("There are older ones")]
        after = {"--screens": f"{self.studio.id}:{T0 + 300}000",
                 "--said": f"{T0 + DAY}000:{self.studio.id}:"
                           f"{self.store.meetings('acme')[1]['id']}"}
        self.assertEqual(lines, [f"There are older ones: ask again with {option} --next {word}"
                                 for option, word in after.items()])
        for option, first in (("--screens", 'Older times at which "found" stood on the screen, the '
                                            "newest first:"),
                              ("--said", 'Older times at which "found" came up in meetings, the '
                                         "newest first:")):
            with self.subTest(option=option):
                older = self.printed("search", "acme", "found", option, "--next", after[option])
                self.assertEqual(older[0], first)
                self.assertNotIn("There are older ones", "\n".join(older))
        # Without the option the word is one for the screens, as before there was another kind.
        self.assertEqual(self.printed("search", "acme", "found", "--next", after["--screens"]),
                         self.printed("search", "acme", "found", "--screens", "--next",
                                      after["--screens"]))
        self.assertEqual(self.refused("search", "acme", "found", "--next", after["--said"]),
                         "`next` is a word that an answer to the same search gave")

    def test_with_json_it_prints_what_one_of_the_two_requests_answers(self):
        self.meeting(T0 + DAY, state="waiting")
        for words, address, query in (
                (["found"], "search", {}), (["found", "--screens"], "search", {}),
                (["found", "--said"], "said", {}),
                (["found", "--said", "--limit", "1", "--client", "studio"], "said",
                 {"limit": 1, "client": self.studio.id}),
                (["found", "--said", "--from", str(T0 + 30), "--to", str(T0 + 90)], "said",
                 {"start": T0 + 30, "end": T0 + 90}),
                (["found", "--said", "--next", f"{T0}000:{self.studio.id}:{self.held}"], "said",
                 {"next": f"{T0}000:{self.studio.id}:{self.held}"})):
            with self.subTest(words=words):
                out = "\n".join(self.printed("search", "acme", *words, "--json"))
                self.assertEqual(json.loads(out), self.answered(address, words="found", **query))

    def test_the_help_names_both_kinds(self):
        said = " ".join(self.command("search", "--help")[1].split())
        for words in ("stood on the screens", "said in its meetings", "--screens", "--said"):
            self.assertIn(words, said)


class APlace(SaidCommand):
    def test_it_has_its_time_its_computer_its_meeting_and_the_lines_of_the_transcript(self):
        meeting = self.meeting(
            T0, (5.2, "them", "The budget has to be with me by Friday.", 5.8), (20, "me", "Good."),
            (30, "me", "Then the budget is done."), (50, "them", "Budgets, plural."),
            (70, "me", "The budget."), (1000, "me", "A budget of its own."))
        self.assertEqual(self.said("budget"), [
            '"budget" came up in meetings 2 times, the newest first:',
            "",
            f"{span(T0 + 1000, T0 + 1004)}  studio  {meeting}",
            f"    {at(T0 + 1000, '%H:%M:%S')}  me    A budget of its own.",
            f"{span(T0 + 5, T0 + 74)}  studio  {meeting}",
            f"    {at(T0 + 5, '%H:%M:%S')}  them  The budget has to be with me by Friday.",
            f"    {at(T0 + 30, '%H:%M:%S')}  me    Then the budget is done.",
            f"    {at(T0 + 50, '%H:%M:%S')}  them  Budgets, plural.",
            "    (1 more turn)",
            "",
            "Read the first of these meetings with:",
            f"jobos server transcript acme {meeting}"])
        whole = self.printed(*self.said("budget")[-1].split()[2:])
        for turn in self.said("budget"):
            if turn.startswith("    ") and "more turn" not in turn:
                self.assertIn(turn.strip(), whole)

    def test_how_often_it_came_up_is_said_first(self):
        for number in range(4):
            self.meeting(T0 - number * DAY, (0, "me", "One and two."), (1000, "me", "One."))
        stretch = ["--from", str(T0 - 10), "--to", str(T0 + 60)]
        within = f" from {span(T0 - 10, T0 + 60)}"
        for words, heading in (
                (["one"], '"one" came up in meetings 8 times, the newest first:'),
                (["one", "two"],
                 '"one" and "two" came up in meetings together 4 times, the newest first:'),
                (["one", "--limit", "1"], '"one" came up in meetings more than once. The newest:'),
                (["one", "--limit", "3"],
                 '"one" came up in meetings more than 3 times. The newest 3:'),
                (["one", *stretch], f'"one" came up in meetings once{within}:'),
                (["zebra"], 'No transcript of acme has "zebra".'),
                (["zebra", "one", "--client", "studio"],
                 'No transcript of studio has "zebra" and "one" together.'),
                (["zebra", *stretch], f'No transcript of acme has "zebra"{within}.'),
                (["zebra", "--next", f"5:{self.studio.id}:20260314T1400-ab12"],
                 'No older transcript of acme has "zebra".')):
            with self.subTest(words=words):
                self.assertEqual(self.said(*words)[0], heading)

    def test_what_was_said_drives_no_terminal(self):
        """Nor does the name of a computer, which that computer gives itself."""
        odd = self.paired("x\x1b[2J reboot")
        meeting = self.meeting(T0, (0, "me", "\x1b[2Jcleared\x07 a\u2028  line\nand more \x9b"),
                               client=odd)
        self.write(meeting, turns=[{"start": T0, "end": T0 + 2, "side": "m\x1b[0m",
                                    "text": "\x1b[2Jcleared\x07 a\u2028  line\nand more \x9b1m"}])
        out = self.said("cleared")
        self.assertEqual(out[2:4], [
            f"{span(T0, T0 + 2)}  x [2J reboot  {meeting}",
            f"    {at(T0, '%H:%M:%S')}  m\\x1b[0m  \\x1b[2Jcleared\\x07 a line and more \\x9b1m"])

    def test_two_computers_of_one_name_are_told_apart(self):
        other = self.paired("studio")
        self.meeting(T0, (0, "me", "Found."), client=other)
        self.meeting(T0, (0, "them", "Found."))
        self.assertEqual({one.split("  ")[1] for one in self.said("found")
                          if one.startswith(at(T0, "%Y"))},
                         {f"studio ({client.id})" for client in (other, self.studio)})


class WhatIsMissing(SaidCommand):
    def last(self, *words) -> str:
        return self.said("zebra", *words)[-1]

    def test_how_many_meetings_have_no_transcript_is_said_with_the_command_that_says_why(self):
        self.assertEqual(self.said("zebra"), ['No transcript of acme has "zebra".',
                                              "No meetings are found for acme yet."])
        self.assertEqual(self.last("--client", "studio"), "No meetings are found for studio yet.")
        self.assertEqual(self.last("--last", "1h"), "No meetings are found for acme in that time.")
        self.meeting(T0, (0, "me", "Found."))
        self.assertEqual(self.said("zebra"), ['No transcript of acme has "zebra".'])
        self.meeting(T0 - DAY, state="failed", reason="The sound could not be read.")
        why = "Why: jobos server meetings acme"
        self.assertEqual(self.last(), f"1 of 2 meetings has no transcript. {why}")
        self.meeting(T0 - 2 * DAY, state="waiting")
        self.assertEqual(self.last(), f"2 of 3 meetings have no transcript. {why}")
        self.assertEqual(self.last("--from", str(T0 - 2 * DAY), "--to", str(T0 - DAY)),
                         f"1 of 1 meeting in that time has no transcript. {why}")
        self.assertIn("The sound could not be read.",
                      "\n".join(self.printed(*why.split()[3:])))

    def test_a_meeting_that_may_still_be_going_on_is_not_said_to_be_none(self):
        """It is in the list of the meetings, and none of its words are there yet."""
        def goes_on(client, going=True):
            self.store.set_meetings("acme", client.id, T0, [
                {"start": T0, "end": T0 + HOUR, "sound": "0" * 64, "open": going}])

        see = "What they wait for: jobos server meetings acme"
        ends = ("may still be going on, and none of its words are there yet. They are searched "
                f"once they are. {see}")
        goes_on(self.studio)
        self.assertEqual(self.said("zebra"), ['No transcript of acme has "zebra".',
                                              f"A meeting of acme {ends}"])
        self.assertEqual(self.last("--client", "studio"), f"A meeting of studio {ends}")
        self.assertEqual(self.last("--from", str(T0 + 60), "--to", str(T0 + 90)),
                         f"A meeting of acme in that time {ends}")
        self.assertEqual(self.last("--from", str(T0 - 60), "--to", str(T0)),
                         "No meetings are found for acme in that time.")
        goes_on(self.paired("laptop"))
        self.assertEqual(self.last(), "2 meetings of acme may still be going on, and none of "
                                      "their words are there yet. They are searched once they "
                                      f"are. {see}")
        self.assertEqual(sum(" so far " in one for one in self.printed(*see.split()[-2:])), 2)
        # Of one that is over the search says what it says of every other one.
        goes_on(self.studio, False)
        self.assertEqual(self.said("zebra")[1:], [
            "1 of 1 meeting has no transcript. Why: jobos server meetings acme",
            f"A meeting of acme {ends}"])

    def test_one_that_goes_on_is_named_beside_what_was_found_in_another(self):
        """Whoever looks for what was said a minute ago would otherwise take it for unsaid."""
        self.meeting(T0 - DAY, (0, "me", "Found."))
        self.store.set_meetings("acme", self.studio.id, T0, [
            {"start": T0, "end": T0 + HOUR, "sound": "0" * 64, "open": True}])
        goes_on = ("A meeting of acme may still be going on, and none of its words are there yet. "
                   "They are searched once they are. What they wait for: jobos server meetings "
                   "acme")
        self.assertEqual(self.said("zebra"), ['No transcript of acme has "zebra".', goes_on])
        out = self.said("found")
        self.assertEqual(out[4:7], ["", goes_on, "Read the first of these meetings with:"])

    def test_a_call_is_searched_and_the_sentence_says_up_to_when(self):
        """It holds in the middle of the call and for who hung up a minute ago: that person has
        the word that was said, and is not sent away until the server takes the call for over."""
        def searched(up_to: int, many: str = "A meeting of acme", are: str = "is",
                     least: str = "") -> str:
            return (f"{many} may still be going on, and {are} searched up to "
                    f"{at(up_to, '%H:%M')}{least}. Later words are searched once they are there.")

        meeting, files = self.heard(T0, [(10, "me", "Found.")], [(20, "them", "Good.")], None)
        self.goes_on(meeting)
        self.assertEqual(self.said("zebra"), ['No transcript of acme has "zebra".',
                                              searched(T0 + 600)])
        self.assertEqual(self.last("--from", str(T0 + 60), "--to", str(T0 + 90)),
                         searched(T0 + 600, "A meeting of acme in that time"))
        out = self.said("found")
        self.assertEqual(out[4:], [
            "", searched(T0 + 600), "Read the first of these meetings with:",
            f"jobos server transcript acme {meeting}"])
        # The command that it names prints the place, and up to when there are words.
        printed = self.printed(*out[-1].split()[2:])
        self.assertIn(out[3].strip(), printed)
        self.assertTrue(printed[-1].endswith(f"its words up to {at(T0 + 600, '%H:%M')}."))
        self.hear(files[2], (3, "me", "Goodbye."))
        self.assertEqual(self.last(), searched(T0 + 900))
        # A second computer in a call, and a third one of whose call no word is there yet.
        other, _ = self.heard(T0, [(9, "me", "Found.")], None, client=self.paired("laptop"))
        self.goes_on(other)
        self.assertEqual(self.last(), searched(T0 + 300, "2 meetings of acme", "are", " at least"))
        third, _ = self.heard(T0, None, client=self.paired("tablet"))
        self.goes_on(third)
        self.assertEqual(self.said("zebra")[1:], [
            searched(T0 + 300, "2 meetings of acme", "are", " at least"),
            "A meeting of acme may still be going on, and none of its words are there yet. They "
            "are searched once they are. What they wait for: jobos server meetings acme"])

    def test_a_meeting_of_which_some_words_are_still_to_come_has_a_sentence_of_its_own(self):
        """The list that it names says of the same meetings that some are not there yet, and what
        they wait for."""
        def some(meetings: str) -> str:
            return (f"Some words of {meetings} are not there yet, and are searched once they are. "
                    "What they wait for: jobos server meetings acme")

        self.heard(T0, [(10, "me", "Found.")], None)
        self.assertEqual(self.said("zebra"), ['No transcript of acme has "zebra".',
                                              some("1 meeting")])
        self.assertEqual(self.last("--from", str(T0 + 60), "--to", str(T0 + 90)),
                         some("1 meeting in that time"))
        self.assertEqual(self.said("found")[4:7],
                         ["", some("1 meeting"), "Read the first of these meetings with:"])
        self.heard(T0 - DAY, [(10, "me", "Found.")], None, None)
        self.meeting(T0 - 2 * DAY, state="waiting")
        self.store.set_meetings("acme", self.paired("laptop").id, T0, [
            {"start": T0, "end": T0 + HOUR, "sound": "0" * 64, "open": True}])
        said = self.said("zebra")
        self.assertEqual(said[1:3], [
            "1 of 3 meetings has no transcript. Why: jobos server meetings acme",
            some("2 meetings")])
        self.assertTrue(said[3].startswith("A meeting of acme may still be going on"), said[3])
        listed = self.printed(*some("").split()[-2:])
        self.assertEqual(sum(", and some are not there yet: " in one for one in listed), 2)

    def test_it_stands_below_the_places(self):
        self.meeting(T0, (0, "me", "Found."))
        self.meeting(T0 - DAY, state="waiting")
        out = self.said("found")
        self.assertEqual(out[4:6], ["", "1 of 2 meetings has no transcript. "
                                        "Why: jobos server meetings acme"])


class WhatItTakes(SaidCommand):
    def test_what_a_search_does_not_take(self):
        for words, said in ((["found", "--limit", "0"], "--limit is a whole number from 1 to 100"),
                            (["found", "--next", "older"],
                             "`next` is a word that an answer to the same search gave"),
                            ([" "], "a search needs a word that is looked for"),
                            (["found", "--client", "laptop"],
                             "no computer of this job is named laptop; there is: studio")):
            with self.subTest(words=words):
                self.assertEqual(self.refused("search", "acme", *words, "--said"), said)
        self.assertIn("globex", self.refused("search", "globex", "found", "--said"))


class ByTheClockOfTheJob(TimesCase):
    """The meeting of `TimesCase.lay`, whose clock is another one than this computer's."""

    def test_its_times_are_those_of_the_transcript_and_it_says_whose_clock_that_is(self):
        self.lay()
        for case in CASES:
            with self.subTest(case=case.name), self.zone(case):
                out = self.run_line("search acme count --said")
                transcript = self.run_line(f"transcript acme {self.meeting['id']}")
                [said] = [one for one in out.splitlines() if one.startswith("    ")]
                self.assertIn(said.strip(), transcript.splitlines())
                self.assertTrue(out.endswith(f"\n{SAID}"), out)
                both = self.run_line("search acme count")
                self.assertEqual(both.count(SAID), 1)
                self.assertTrue(both.endswith(out))


if __name__ == "__main__":
    unittest.main()
