"""What the guide says of the replies that come by themselves holds of the code: how they are
switched on and off, when the agent looks at a chat, where a reply goes, what a day costs, and what
was tried."""

import re
import unittest

from jobos import hermes_plugin, hermes_replies, replies_place
from jobos.hermes_plugin import following, replies, section
from jobos.server import job_settings, looks, telling, usage
from tests.documents import flat, read
from tests.test_fast_told_documents import section as part
from tests.test_replies_plugin_documents import NUMBERS, Case
from tests.test_telling_text import ONE

PAGE, TITLE = "docs/agents.md", "### Replies that come by themselves"


class TheGuide(Case):
    def setUp(self):
        self.told = part(PAGE, TITLE)

    def test_it_is_off_until_the_person_switches_it_on(self):
        self.says(self.told, "**It is off until you switch it on.** No command asks you about it, "
                             "and an update of JobOS does not turn it on.")
        self.assertFalse(replies.is_on(hermes_plugin.SETTINGS["replies"]))
        self.assertFalse(replies_place.OFFERED)

    def test_every_word_of_the_option(self):
        whole = read(PAGE).split(f"\n{TITLE}\n", 1)[1]
        table = whole.split("|---|---|\n", 1)[1].split("\n\n", 1)[0]
        place, *words = re.findall(r"^\| `([\w:]+)` \|", table, re.MULTILINE)
        self.assertEqual(tuple(words), hermes_replies.WORDS)
        self.assertEqual(hermes_replies.given(place), ("on", place, ""))
        self.says(self.told, "`jobos hermes install acme --replies off` ends it")
        self.assertLessEqual(following.EVERY_SECONDS, 30)
        self.says(self.told, "A gateway that runs goes by such a change within half a minute.")

    def test_the_message_is_one_that_the_server_writes(self):
        self.assertIn(f"```\n{ONE}\n```", read(PAGE))

    def test_when_the_agent_looks_at_a_chat(self):
        rule = looks.NUMBERS
        self.assertEqual((rule.settled, rule.longest, rule.live, rule.there), (60, 300, 600, 1800))
        self.assertEqual((rule.recent, rule.tries), (72 * 3600, 2))
        self.says(self.told, "once nobody has written there for a minute",
                  "After five minutes it looks at a chat that goes on without a pause as well.",
                  "within ten minutes after you wrote in the chat yourself",
                  "for half an hour after its last recording",
                  "older than three days", "it looks at a message twice at the most")
        self.assertEqual((telling.TOGETHER, telling.AGAIN, telling.IN_A_ROW, telling.SILENT),
                         (180, (60, 300), 3, 1800))
        self.assertEqual(replies.SEND_SECONDS, 60)
        self.assertEqual((telling.FEW, telling.SHORT), (3, 3000))
        self.says(self.told, "Up to three short ones stand whole in one message.")
        self.says(self.told, "waits up to three minutes",
                  "Where Hermes does not say within a minute that a message was sent, JobOS sends "
                  "it again, after one and after five minutes, so one can come twice.",
                  "when three looks in a row stored nothing",
                  "when nothing was read of your chats for half an hour while you were at work")

    def test_what_a_day_costs(self):
        """A look can answer several questions, and one that fails is a run all the same. So nothing
        says that a reply is a run."""
        many, runs = job_settings.LOOKS, job_settings.LOOKS * looks.NUMBERS.tries
        counted = f"counts looks, so {many} looks are at most {runs} runs."
        self.says(self.told, f"{many} looks a day at the most, and "
                             f"{NUMBERS[looks.NUMBERS.each]} in one chat",
                  "A look is one run of your agent's model and can answer several questions of "
                  "one chat. One that fails is tried a second time.", counted,
                  "`jobos server job set acme --looks 5`",
                  "with 0 the agent looks at nothing by itself",
                  replies_place.COSTS, "a trial with short chats, where a reply took about 3 cents",
                  "The second is reckoned for long chats",
                  f"in the line {usage.WHAT['replies'][0]}")
        [manifest] = [line for line in read("jobos/hermes_plugin/plugin.yaml").splitlines()
                      if "the replies that the person owes" in line]
        self.says(manifest, counted, "can answer several questions of that chat, and one that "
                                     "fails is tried a second time")

    def test_where_a_reply_goes(self):
        self.says(self.told, "**Nothing goes to a colleague.**",
                  "your colleague's question, the passages on which the reply rests, and the reply",
                  "leaves out of the question what looks like a password or a key, and the values "
                  "of the job's secret variables",
                  "What has gone to a messenger stays there: to delete a recording in JobOS takes "
                  "nothing out of a chat of the messenger.",
                  "With `on` and no messenger in either setting the [bot of the job in "
                  "Telegram](telegram.md#tasks-and-replies) tells you. Without a bot JobOS does "
                  "what it does with `here`")

    def test_the_replies_have_a_place_of_their_own(self):
        read_ = {"replies": "on", "replies_to": "", "deliver": "telegram"}
        self.assertEqual(replies.places(read_), ["telegram"])
        self.assertEqual(replies.places(read_ | {"replies_to": "ntfy"}), ["ntfy"])
        self.says(self.told, "**The replies have a place of their own.**",
                  "Only while you have named no chat for the replies, `on` sends them there as "
                  "well.",
                  "Beside `--replies` a `--deliver` turns no records of meetings on")
        self.says(part(PAGE, "### The record of each meeting"),
                  "Beside `--replies` a `--deliver` turns no records on.",
                  "where they are on without a chat of their own")

    def test_with_how_many_sentences_a_chat_begins_where_messages_come(self):
        many = [len(re.findall(r"\.(?= |$)", text)) for text in (section.REPLY, section.REPLIES)]
        self.says(part(PAGE, "### What the agent knows and remembers"),
                  f"Where JobOS sends you the replies, {NUMBERS[many[1]]} sentences stand in the "
                  f"place of the {NUMBERS[many[0]]} on a task and a reply")

    def test_what_nobody_has_tried_is_said(self):
        self.says(self.told, "does not say how good the replies are in life",
                  "Not tried: a real messenger", "the messages of a real account",
                  "macOS and Windows")

    def test_the_other_section_no_longer_says_that_nothing_asks_for_a_draft(self):
        text = part(PAGE, "### A reply to a colleague")
        self.assertNotIn("Nothing asks the agent", text)
        self.says(text, "or by a look of the agent where you have switched on the [replies that "
                        "come by themselves](#replies-that-come-by-themselves)")

    def test_what_the_status_says_of_them(self):
        self.says(part(PAGE, "### What comes by itself, and what stands in the way"),
                  "it says as well whether the replies are on and where they go.",
                  "JobOS has read none of your chats, no agent asks for a chat to look at, or the "
                  "message about a reply could not be sent")


class WhatGoesWhere(Case):
    def setUp(self):
        self.told = flat("docs/privacy.md")

    def test_to_whom_jobos_sends_a_reply(self):
        self.says(self.told, "JobOS sends it to none of your colleagues.",
                  "With `jobos hermes install acme --replies TARGET` a message about each reply "
                  "goes to the messenger that you named: your colleague's question, the passages "
                  "of your meetings, your screens and your notes on which the reply rests, and "
                  "the reply itself. The service behind that messenger has all of this then",
                  "What looks like a password or a key is left out of the question, and so are the "
                  "values of the job's secret variables.",
                  "What has gone to a messenger stays there",
                  "a notification with the number of the task and without a word of the chat")
        self.assertNotIn("JobOS sends it to nobody", self.told)

    def test_what_goes_to_the_provider_without_anybody_asking(self):
        self.says(self.told, "With the replies switched on, what somebody asks you in a work chat "
                             "goes there a few minutes later, with what was said around it")

    def test_a_deletion_does_not_reach_a_message_that_was_sent(self):
        self.says(part("docs/privacy.md", "## Deleting a stretch"),
                  "a message about a meeting or a reply that was sent to you")


if __name__ == "__main__":
    unittest.main()
