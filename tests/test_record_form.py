"""The record of a meeting has its tasks where a person looks for them: the form that the skills and
the tool ask for, and what the page, the bot and the terminal show of a record that has it.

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
from tests import test_page_records_browser as page
from tests.test_hermes_plugin_evening import SKILLS
from tests.test_page_browser import chrome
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
        self.tool = schemas.REMEMBER["parameters"]["properties"]["text"]["description"]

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
                      "`me` of the transcript is \"You\"",
                      "or else \"The other side\"", "A task has a day only where one was said."):
            with self.subTest(words=words):
                self.assertIn(words, self.skill)

    def test_nobody_is_to_write_an_empty_frame(self):
        self.assertIn("Leave out a heading that has nothing under it.", self.skill)
        self.assertIn("that came to one task and nothing else has no heading", self.skill)

    def test_a_record_speaks_of_the_meeting_and_not_of_itself(self):
        """A model writes the remarks of the tool into the record where nobody forbids it."""
        order = [self.skill.index(words) for words in (
            "Write only what was said",
            "Never write about the transcript, a tool or the record itself, and never that "
            "something was not said.",
            "One thing is named although nobody said it: where a line of the transcript says "
            "that a stretch could not be made into words, the record names that stretch with its "
            "times.")]
        self.assertEqual(order, sorted(order))
        self.assertIn("never of the transcript or of itself", self.tool)

    def test_a_chat_that_writes_a_record_is_told_the_same(self):
        self.assertEqual(self.named(self.tool), self.named(self.skill))
        for words in ("one to three sentences", "- You: send Martin the sketch by Friday.",
                      "left out where it would be empty"):
            with self.subTest(words=words):
                self.assertIn(words, self.tool)


class InTheBot(unittest.TestCase):
    def test_the_headings_are_bold_and_the_lines_stay_lines(self):
        parts = records.marked(ONE)
        self.assertEqual([str(part) for part in parts if isinstance(part, Bold)],
                         [line.lstrip("# ") for line in headings(ONE)])
        lines = "".join(parts).split("\n")
        self.assertEqual(lines[lines.index("To do") + 1:][:len(TASKS)],
                         [f"- {task}" for task in TASKS])


class InTheTerminal(CommandCase):
    def test_a_record_is_printed_as_it_was_written(self):
        """A heading has the signs that a text file has for one, on a line of its own."""
        note = self.write(kind="meeting", meeting=self.a_meeting(), input=INPUT,
                          title="Last steps", text=ONE)
        code, out, err = self.run_command("note", "show", "acme", note["id"])
        self.assertEqual((code, err, out.partition("\n\n")[2]), (0, "", f"{ONE}\n"))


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


if __name__ == "__main__":
    unittest.main()
