"""The record of a meeting and that of a day have what is to be done where a person looks for it:
the form that the skills and the tool ask for, and what the page, the bot and the terminal show of a
record that has it.

The two skills that have a record written say the same of it word for word
(`tests/test_hermes_plugin_following.py`), so that of one meeting is read here. The examples have
the headings that it names, so a form that is changed there changes what is shown here.

Where no Chrome is found, or the one found does not start, the tests of the page are skipped.
"""

import re
import unittest

from jobos.hermes_plugin import schemas
from jobos.server.bot import records
from jobos.server.bot.feature import Bold
from tests import test_bot_records as bot
from tests import test_page_records_browser as page
from tests.bot_case import READER
from tests.test_hermes_plugin_evening import SKILLS
from tests.test_page_browser import chrome
from tests.test_page_work_browser import Working
from tests.test_server_notes_cli import INPUT, CommandCase

ONE = """\
You and Owen went through what is left to do before the café opens. The countertop becomes oak, \
and the first day is the 14th of January.

## To do
- You: send Owen the papers of the insurance by Tuesday.
- Owen: order the oak tomorrow morning.
- Caitlin: have the back door repaired on Monday.
- You: tell the landlord about the new date.

## Decided
- The countertop is oak, for $3,680 with delivery. Birch would cost about $1,500 less.
- The first day is the 14th of January, and nobody works on a weekend for it.

## Open
- Whether the old shelves are sold or go to the second shop.

## What was said
The walls of the front room have been dry since Tuesday, so the painters can begin. Owen spoke for \
birch because it is lighter and cheaper, and you for oak because the counter gets wet every day.

There are 40 boxes in the cellar and not 14, as was said first."""
"""The record of one call."""

TWO = """\
# 15:11 to 15:13: menus at the print shop
You ordered 100 menus and a large print for the window. Both are ready on Monday.

## To do
- You: pick both up on Monday afternoon, before five, and pay $165.

## Decided
- The menus are on the thick paper, in the darker blue.

# 15:22 to 15:29: Martin, the front of the café
Martin showed three colors for the front, and the choice is still to be made.

## To do
- Martin: ask what an awning of three meters costs.

## Open
- The color: green, blue or red.
- Whether there is an awning, and of what kind.

## What was said
Green goes with the trees and was the color of the shop before. Blue is easy to see from the bridge.
The paint costs 400 dollars and takes two days."""
"""The record of a meeting that was two calls."""

DAY = """\
The day went to the last orders before the café opens and to the color of its front. The oak has \
to be ordered tomorrow morning.

## To do
- Owen: order the oak tomorrow morning.
- You: send Owen the papers of the insurance by Tuesday.
- You: pick the menus up on Monday, before five, and pay $165.

## Meetings
- 14:45, Owen: the countertop becomes oak, and the first day is the 14th of January.
- 15:11, the print shop and Martin: the menus are ready, and the front has no color yet.

## Open
- The color of the front: green, blue or red.

## Worked on
What countertops cost and how oak is cared for, and the list of what is left to do.

Recorded from 14:17 to 15:55 and from 16:10 to 16:15."""
"""The record of a day."""

TASKS = ["You: send Owen the papers of the insurance by Tuesday.",
         "Owen: order the oak tomorrow morning.",
         "Caitlin: have the back door repaired on Monday.",
         "You: tell the landlord about the new date."]


def headings(text):
    """The headings of a text, each with its signs."""
    return re.findall(r"(?m)^#+ .+$", text)


def step(skill, number):
    """The words of a step of a skill, however its lines break."""
    said = " ".join(SKILLS[skill].read_text(encoding="utf-8").split())
    return said.partition(f" {number}. **")[2].partition(f" {number + 1}. **")[0]


class Asked(unittest.TestCase):
    """What an agent is told of the form before it writes."""

    def setUp(self):
        self.skill = step("jobos:meeting", 2)
        self.tool = schemas.REMEMBER["parameters"]["properties"]["text"]["description"].partition(
            " That of a day ")[0]

    def named(self, text):
        """The headings that a text names, in their order."""
        return re.findall(r"`(## [^`]+)`", text)

    def test_the_tasks_come_right_after_what_the_meeting_was_about(self):
        order = [self.skill.index(words) for words in (
            "The text begins with one to three sentences", "`## To do`", "`## Decided`",
            "`## Open`", "`## What was said`")]
        self.assertEqual(order, sorted(order))
        self.assertEqual(self.named(self.skill), headings(ONE))

    def test_a_task_has_who_first_and_a_day_only_where_one_was_said(self):
        for words in ("`- You: send Martin the sketch by Friday.`",
                      "or else \"The other side\"", "A task has a day only where one was said."):
            with self.subTest(words=words):
                self.assertIn(words, self.skill)

    def test_nobody_is_to_write_an_empty_frame(self):
        self.assertIn("Leave out a heading that has nothing under it: in many meetings nothing is "
                      "decided.", self.skill)
        self.assertIn("that came to one task and nothing else has no heading", self.skill)

    def test_a_heading_takes_only_what_it_is_for(self):
        """A model that is given headings looks for something to put under each of them."""
        for text, said in ((self.skill, (
                "`## To do`: what somebody took on or somebody else waits for, a line each, who "
                "first", "Not what they will think about, and not \"I'll lock up here and go "
                "home\".",
                "`## Decided`: what was chosen or agreed to in this meeting, a line each. Not what "
                "somebody only told or what only follows.",
                "`## Open`: what somebody asked or left open, a line each. Not what you would "
                "ask.")), (self.tool, (
                "`## To do`, what somebody took on or somebody else waits for, a line each, who "
                "first", "`## Decided`, what was chosen or agreed to in this meeting",
                "`## Open`, what somebody asked or left open"))):
            for words in said:
                with self.subTest(words=words):
                    self.assertIn(words, text)

    def test_the_person_is_you_as_the_sentence_asks_for_it(self):
        self.assertIn("`me` of the transcript is \"You\", and within a sentence \"you\", as in "
                      "\"after you speak with the owner\".", self.skill)
        self.assertIn("`me` of the transcript is You, and you within a sentence.", self.tool)

    def test_several_calls_have_a_part_each_in_the_form_of_one(self):
        """With other people and about something else, so that nothing of a call that a person has
        read about is lost when the next one comes into the record."""
        order = [self.skill.index(words) for words in (
            "Where the answer of `jobos_transcript` has `calls`",
            "the record has a part for each, in their order.",
            "a heading of the call's times and what it was about",
            "the call has the form above for itself, with 600 words of its own.",
            "The other side of one call is not that of the next: name each from the words of its "
            "own call, and where no name was said, by what they are in it.",
            "The title names every call.")]
        self.assertEqual(order, sorted(order))
        [asked] = re.findall(r"`(# [^`]+)`", self.skill)
        self.assertEqual(asked, headings(TWO)[0])
        for words in ("Where jobos_transcript gives `calls`, there is such a part for each under a "
                      "heading with its times", "`# 15:11 to 15:13: the print shop`, and each has "
                      "another side of its own."):
            self.assertIn(words, self.tool)

    def test_a_record_speaks_of_the_meeting_and_not_of_itself(self):
        """A model writes the remarks of the tool into the record where nobody forbids it."""
        order = [self.skill.index(words) for words in (
            "Write only what was said",
            "Never write about the transcript, a tool or the record itself, and never that "
            "something was not said.",
            "Where the transcript says that a stretch could not be made into words, name that "
            "stretch with its times.")]
        self.assertEqual(order, sorted(order))
        self.assertIn("It speaks of the meeting and never of the transcript or of itself.",
                      self.tool)

    def test_a_record_is_in_the_language_of_its_meeting(self):
        self.assertIn("Write in the language of the meeting, the headings too.", self.skill)
        self.assertIn("A record is in the language of its meeting, its headings too.", self.tool)

    def test_a_chat_that_writes_a_record_is_told_the_same(self):
        self.assertEqual(self.named(self.tool), self.named(self.skill))
        for words in ("one to three sentences", "- You: send Martin the sketch by Friday.",
                      "left out where it would be empty"):
            with self.subTest(words=words):
                self.assertIn(words, self.tool)


class AskedOfADay(unittest.TestCase):
    def setUp(self):
        self.skill = step("jobos:evening", 5).partition("Write the day's record with ")[2]
        self.tool = schemas.REMEMBER["parameters"]["properties"]["text"]["description"].partition(
            " That of a day ")[2]

    def test_what_is_to_be_done_comes_right_after_what_the_day_went_to(self):
        named = re.findall(r"`(## [^`]+)`", self.skill)
        self.assertEqual(named, headings(DAY))
        self.assertEqual(re.findall(r"`(## [^`]+)`", self.tool), named)
        order = [self.skill.index(words) for words in (
            "`jobos_remember`, kind `day`.",
            "The text begins with one to three sentences: what the day went to and what matters "
            "next.", named[0], named[-1],
            "The last line says when work was recorded, to the minute.")]
        self.assertEqual(order, sorted(order))
        self.assertIn("as the last line when work was recorded", self.tool)

    def test_a_meeting_has_one_line_because_its_own_record_has_the_rest(self):
        for words in ("with its time to the minute and one sentence on what came of it.",
                      "Two about the same matter have one line.",
                      "One that has `so_far` and no `call_ended` is named as one that may still be "
                      "going on."):
            with self.subTest(words=words):
                self.assertIn(words, self.skill)

    def test_each_call_of_a_meeting_has_its_line_and_its_tasks(self):
        """Of two calls ten minutes apart the second was in neither the record of the day nor the
        message, and with it an appointment and what the person had to bring to it."""
        self.assertIn("Where its record has several parts, each is a call of its own: it has a line "
                      "with its own time, and its tasks stand above.", self.skill)
        self.assertIn("`## Meetings` with a line for each, and for each call of one that was "
                      "several", self.tool)

    def test_what_the_person_has_to_do_comes_first(self):
        self.assertIn("What the person has to do comes first.", self.skill)

    def test_a_meeting_in_which_nothing_was_made_out_is_not_named(self):
        """Three silent test pages stood in the record of a day as a meeting of ten minutes."""
        self.assertIn("Leave out one in which nothing was made out, also in the message.",
                      self.skill)

    def test_stretches_that_follow_each_other_closely_are_told_as_one(self):
        self.assertIn("The last line says when work was recorded, to the minute. Stretches with "
                      "less than five minutes between them are one.", self.skill)

    def test_it_is_about_the_day_and_not_about_jobos_or_the_record(self):
        for words in ("without the pages and the setup of JobOS unless they were the work",
                      "leave out an empty heading",
                      "say nothing of the record, of a tool or of what was not said or could not "
                      "be read yet"):
            with self.subTest(words=words):
                self.assertIn(words, self.skill)

    def test_it_speaks_as_the_record_of_a_meeting_does(self):
        self.assertIn("As in step 2, leave out an empty heading, call the person \"You\", write in "
                      "the language of the meetings", self.skill)


class TheMessageOfTheDay(unittest.TestCase):
    """The daily pass ends with it, and it goes where the person reads their messages."""

    def setUp(self):
        self.said = step("jobos:evening", 9)

    def test_it_is_the_record_up_to_its_meetings_with_the_list_of_the_work_behind(self):
        order = [self.said.index(words) for words in (
            "so that answer is the message and nothing else.",
            "It is the record of the day up to the end of its `## Meetings`, word for word, with a "
            "line more there for each earlier meeting that got its record now.",
            "Behind the meetings comes the `list` of today that `jobos_name_work` gave",
            "The last line says where the whole record is: in the view Work of the JobOS page, and "
            "in a chat with you.")]
        self.assertEqual(order, sorted(order))

    def test_it_does_not_tell_how_it_was_made(self):
        for words in ("It does not say when work was recorded or which records were written.",
                      "A `note` in a tool's answer is no error: name only what is lost by a step "
                      "that failed, once and in a plain sentence."):
            with self.subTest(words=words):
                self.assertIn(words, self.said)


class InTheBot(unittest.TestCase):
    def test_the_headings_are_bold_and_the_lines_stay_lines(self):
        for text in (ONE, TWO):
            with self.subTest(text[:20]):
                parts = records.marked(text)
                self.assertEqual([str(part) for part in parts if isinstance(part, Bold)],
                                 [line.lstrip("# ") for line in headings(text)])
                self.assertEqual("".join(parts).split("\n"),
                                 [line.lstrip("# ") for line in text.split("\n")])


class InTheDigest(bot.Case):
    def test_the_record_of_a_day_has_its_headings_in_bold(self):
        self.note("2026-03-14", "The front of the café", DAY)
        shown = self.opens(READER, "Digest")
        self.assertEqual(shown.marks, [("bold", words) for words in (
            "The front of the café", *(line[3:] for line in headings(DAY)))])
        self.assertIn("To do\n- Owen: order the oak tomorrow morning.\n", shown.text)
        self.assertNotIn("#", shown.text)


class InTheTerminal(CommandCase):
    def test_a_record_is_printed_as_it_was_written(self):
        """A heading has the signs that a text file has for one, on a line of its own."""
        meeting = self.a_meeting()
        for text in (ONE, TWO):
            note = self.write(kind="meeting", meeting=meeting, input=INPUT, title="Last steps",
                              text=text)
            code, out, err = self.run_command("note", "show", "acme", note["id"])
            self.assertEqual((code, err, out.partition("\n\n")[2]), (0, "", f"{text}\n"))


class OnThePage(page.Sized):
    """The record over the words of its meeting, in a window of the size `WINDOW`."""

    TEXT = ONE
    TEXTS = {**page.TEXTS, "older": ONE}

    STEPS = page.Kept.STEPS + page.Sized.MEASURED + """
    /* The lines of the record that are shown: those of its lists, those in bold, and all of it. */
    function record() {
      const text = byId("record").querySelector(".answer");
      const bold = Array.from(text.querySelectorAll("strong"));
      return {
        bold: bold.map(function (one) { return one.textContent; }),
        /* Those beside which something else stands. */
        beside: bold.filter(function (one) {
          const own = one.getBoundingClientRect();
          return Array.from(one.parentNode.childNodes).some(function (other) {
            const place = document.createRange();
            place.selectNodeContents(other);
            return other !== one && Array.from(place.getClientRects()).some(function (box) {
              return box.width > 0 && box.bottom > own.top + 1 && box.top < own.bottom - 1;
            });
          });
        }).map(function (one) { return one.textContent; }),
        items: Array.from(text.querySelectorAll("li")).map(function (one) {
          return one.textContent;
        }),
        all: text.textContent,
        beyond: beyond()
      };
    }
    await pick("older");
    await sleep(600);
    seen.first = record();
    byId("record").querySelector("button").click();
    seen.whole = record();
    seen.page = document.documentElement.scrollWidth - document.documentElement.clientWidth;
    """

    def shows(self):
        """That the whole of it is within the page, with each heading in bold on a line of its own
        and without its signs, and each line of a list as one."""
        whole = self.seen["whole"]
        self.assertEqual(whole["bold"], [line.lstrip("# ") for line in headings(self.TEXT)])
        self.assertEqual(whole["items"], re.findall(r"(?m)^- (.+)$", self.TEXT))
        self.assertNotIn("#", whole["all"])
        for name in ("first", "whole"):
            self.assertEqual((self.seen[name]["beside"], self.seen[name]["beyond"]), ([], []))
        self.assertEqual(self.seen["page"], 0, "it can be moved to the side")


class OneCall(OnThePage):
    """A record that is cut to its first lines until the person asks for all of it."""

    def looks(self):
        self.shows()
        first = self.seen["first"]
        self.assertEqual((first["bold"][0], first["items"][:len(TASKS)]), ("To do", TASKS),
                         "the tasks are there before the person asks for all")
        self.assertNotIn("What was said", first["bold"], "and it is one that is cut")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Narrow(OneCall):
    WINDOW, PAGE = (500, 844), 390

    def test_the_tasks_are_seen_at_once_at_390_pixels(self):
        self.looks()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Wide(OneCall):
    def test_the_tasks_are_seen_at_once_at_1280_pixels(self):
        self.looks()


class TwoCalls(OnThePage):
    TEXT = TWO
    TEXTS = {**page.TEXTS, "older": TWO}

    def looks(self):
        self.shows()
        first = self.seen["first"]
        self.assertEqual((first["bold"][:2], first["items"][0]), (
            [headings(TWO)[0][2:], "To do"],
            "You: pick both up on Monday afternoon, before five, and pay $165."))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NarrowWithTwo(TwoCalls):
    WINDOW, PAGE = (500, 844), 390

    def test_each_call_has_its_heading_and_its_lines_at_390_pixels(self):
        self.looks()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WideWithTwo(TwoCalls):
    def test_each_call_has_its_heading_and_its_lines_at_1280_pixels(self):
        self.looks()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class InWork(Working):
    """The record of a day over what the day went to."""

    STEPS = """
    function record() {
      const place = byId("view-work").querySelector(".record");
      return {
        bold: Array.from(place.querySelectorAll("strong")).map(function (one) {
          return one.textContent;
        }),
        items: Array.from(place.querySelectorAll("li")).map(function (one) {
          return one.textContent;
        }),
        last: Array.from(place.querySelectorAll(".answer > *")).pop().textContent
      };
    }
    seen.first = record();
    byId("view-work").querySelector(".record button").click();
    seen.whole = record();
    """

    @classmethod
    def records(cls):
        super().records()
        cls.store.notes.write("acme", {"kind": "day", "day": "2026-03-10",
                                       "title": "The front of the café", "text": DAY})

    def test_what_is_to_be_done_is_seen_at_once_and_the_times_of_the_recording_come_last(self):
        lines = re.findall(r"(?m)^- (.+)$", DAY)
        first, whole = self.seen["first"], self.seen["whole"]
        self.assertEqual((first["bold"][0], first["items"][:3]), ("To do", lines[:3]))
        self.assertEqual((whole["bold"], whole["items"]),
                         ([line[3:] for line in headings(DAY)], lines))
        self.assertEqual(whole["last"], "Recorded from 14:17 to 15:55 and from 16:10 to 16:15.")
        self.assertNotIn("Recorded", first["last"])


if __name__ == "__main__":
    unittest.main()
