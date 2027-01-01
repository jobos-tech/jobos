"""What the documents say of a reply to a colleague holds of the code: what an agent is given of the
chats, who may store what, what a look is kept from, and that no agent sends anything."""

import re
import unittest
from unittest import mock

from jobos import hermes_plugin
from jobos.hermes_plugin import schemas, section, tasks
from jobos.server import drafts, rests
from jobos.server import tasks as kept
from tests.documents import read
from tests.test_fast_told_documents import section as part
from tests.test_hermes_plugin_evening import Context, load

NUMBERS = "no one two three four five six seven eight nine".split()


class Case(unittest.TestCase):
    def says(self, text, *sentences):
        for sentence in sentences:
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, text)


class TheGuide(Case):
    def setUp(self):
        self.reply = part("docs/agents.md", "### A reply to a colleague")
        self.daily = part("docs/agents.md", "### The daily pass")

    def test_no_agent_sends_anything(self):
        self.says(self.reply, "**No agent sends anything.**", "you read it, change it and send it "
                                                              "yourself")
        self.says(schemas.SETTLE["description"], "It sends nothing to anybody else")
        # What comes of a task is stored. None of the outcomes is that something was sent.
        self.assertNotIn("sent", drafts.OUTCOMES)

    def test_what_an_agent_is_given_for_a_reply(self):
        self.says(self.reply,
                  f"up to {rests.BEFORE} messages from before it",
                  f"each cut to its first {rests.EACH} characters",
                  f"at most {rests.MOST:,} characters in all",
                  "goes to the provider of the agent's model")

    def test_what_the_pass_is_given_every_day(self):
        self.assertEqual(set(drafts.GUESSES), {"own_words", "short"})
        self.says(self.daily,
                  f"in the last {kept.LOOKED_AT // 3600} hours",
                  f"the first {kept.PREVIEW} characters of each message and of what you wrote "
                  "after it go to the agent's AI provider every day",
                  "This has no switch of its own.", "The pass writes no reply.",
                  "So such a pass does not look at the messages that JobOS set aside either.")
        self.assertNotIn("reply", drafts.WRITERS["pass"])

    def test_who_else_stores_nothing(self):
        self.assertEqual(drafts.WRITERS["unattended"], ())
        self.says(self.reply, "no other scheduled job stores anything")

    def test_the_skill_by_its_name(self):
        [skill] = tasks.SKILLS
        self.says(self.reply, f"`{skill}`")
        self.says(part("docs/agents.md", "### What is not as in Hermes"),
                  "what the descriptions of `jobos_tasks` and `jobos_settle` say",
                  "and `jobos_settle` stores a reply")

    def test_with_how_many_sentences_a_chat_begins(self):
        """The guide counts them, and says what each of them is about."""
        always = " ".join((section.INFORMATION, section.CLOCK, section.NOW, section.PASS,
                           section.REPLY, section.OPENS))
        many = len(re.findall(r"\.(?= |$)", always))
        self.says(part("docs/agents.md", "### What the agent knows and remembers"),
                  f"Either way it begins with {NUMBERS[many]} more sentences.",
                  "what a colleague wrote", *(f"`{name}`" for name in ("jobos:evening",
                                                                       *tasks.SKILLS)))

    def test_what_nobody_has_tried_is_said(self):
        self.says(self.reply, "Not tried: the messages of a real account.")


class TheArchitecture(Case):
    def setUp(self):
        self.told = part("ARCHITECTURE.md", "### A reply to a colleague")

    def test_who_may_store_what(self):
        """The table has a row for each writer of the server that an agent can be."""
        text = read("ARCHITECTURE.md").split("\n### A reply to a colleague\n", 1)[1]
        table = text.split("|---|---|---|\n", 1)[1].split("\n\n", 1)[0]
        rows = dict(re.findall(r"^\| [^|]+ \| `(\w+)` \| ([^|]+) \|$", table, re.MULTILINE))
        self.assertEqual(len(rows), len(table.splitlines()))
        self.assertEqual(set(rows), set(drafts.WRITERS) - {"package"})
        for writer, may in rows.items():
            with self.subTest(writer=writer):
                stores = drafts.WRITERS[writer]
                if stores == drafts.OUTCOMES:
                    self.assertTrue(may.startswith("every result"), may)
                elif not stores:
                    self.assertEqual(may, "nothing")
                else:
                    self.assertEqual(set(re.findall(r"`(\w+)`", may)), set(stores))

    def test_the_names_and_the_numbers(self):
        self.says(self.told, "`jobos/hermes_plugin/tasks.py`", "`jobos/server/rests.py`",
                  "`jobos/server/drafts.py`", f"the newest {tasks.MOST_GIVEN}",
                  f"the skill `{tasks.SKILLS[0]}`", "`jobos-reply-` and a number")
        *others, last = (f"`{name}`" for name in tasks.KEEPING)
        self.says(self.told, f"{', '.join(others)} and {last} refuse")

    def test_the_chapter_on_the_tools_says_what_a_tool_is_told(self):
        """`register` gives each call more than the settings, and the document names every key."""
        told = {}
        probe = ({"name": "jobos_probe"}, lambda settings, args: told.update(settings))
        context = Context({})
        with mock.patch.object(hermes_plugin, "TOOLS", (probe,)):
            load(context)
        context.tools["jobos_probe"][2]({})
        [chapter] = [part for part in read("ARCHITECTURE.md").split("\n\n")
                     if "`register` gives every tool" in part]
        beside = set(told) - set(hermes_plugin.SETTINGS)
        self.assertIn("look", beside)
        for key in beside:
            with self.subTest(key=key):
                self.assertRegex(chapter, rf"`{key}`\s")

    def test_the_status_says_that_no_model_has_used_them(self):
        rows = {row.split(" | ")[0]: row for row in read("ARCHITECTURE.md").splitlines()
                if row.startswith("| ")}
        self.says(rows["| Tasks"], "`jobos_tasks`", "`jobos_settle`", "with no model")
        self.says(rows["| Other agents"].split("none has used", 1)[1].split("through it, ", 1)[1],
                  "`jobos_tasks` and `jobos_settle`")
        self.says(rows["| Hermes plugin"].split("not tried either: ", 1)[1], "`jobos_settle`")


if __name__ == "__main__":
    unittest.main()
