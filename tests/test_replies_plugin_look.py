"""One look of an agent from the question of a colleague to the message to the person, with the
plugin and the server together. Hermes alone has a stand-in, which keeps the job that the plugin
makes, and nothing is sent. What a run of that job may do is held here with the job itself."""

import json
import unittest
from unittest import mock

from jobos.hermes_plugin import following, replies, tasks
from tests import replies_plugin_case
from tests.replies_plugin_case import ASKED, OTHER_CHAT, REPLY
from tests.test_hermes_plugin import EVERY_TOOL
from tests.test_hermes_plugin_evening_screens import Execution
from tests.test_hermes_plugin_following import Hermes, beats
from tests.test_replies_plugin_writers import KEEPS_NOTHING

PLACE = "telegram:123456"


class Case(replies_plugin_case.Case):
    """An agent that asks for work, and has a place to which it can send a message. Somebody asked
    something in two chats since it asked for the first time, and the person is at work. `run` is
    what Hermes says of a call that the run of the look at `task` makes."""

    SETTINGS = {"replies": "on", "deliver": PLACE}

    def setUp(self):
        super().setUp()
        self.home = self.tmp / "agent"
        beats(self.home)
        self.enterContext(mock.patch.object(following, "HOME", self.home))
        self.hermes = Hermes(self.home, **self.settings, **self.SETTINGS)
        self.hermes.profile_name = "acme-agent"
        self.agent = replies.Replies(self.hermes, self.hermes.read)
        self.once()
        self.now += 120
        self.recorded(int(self.now) - 420, int(self.now) - 120)
        self.task = self.filed()
        self.once()
        [job] = self.hermes.cron.stored()
        self.run_of_it = Execution(job["name"], job["id"])
        self.asked()

    def once(self):
        """The thread of the plugin asks for what is due. -> the texts that it had sent."""
        with mock.patch.object(replies, "send", return_value=None) as send, \
                self.assertNoLogs("jobos.hermes_plugin", "WARNING"):
            self.agent.once()
        self.assertLessEqual({call.args[:2] for call in send.call_args_list},
                             {("acme-agent", PLACE)})
        return [call.args[2] for call in send.call_args_list]

    def drafts(self, task):
        return [(draft["text"], draft["state"]) for draft in self.of(task)["drafts"]]


class WhatTheRunMayDo(Case):
    def test_it_is_given_its_own_conversation_whatever_the_model_asks_for(self):
        other = self.filed("Which day is it?", 120, chat=OTHER_CHAT)
        for args in ({}, {"task": other}, {"list": "answered"}):
            with self.subTest(args=args):
                given = self.tasks(run=self.run_of_it, **args)
                self.assertEqual([(one["number"], one["text"]) for one in given["tasks"]],
                                 [(self.task, ASKED)])
        self.assertEqual({what for _, what, _ in self.asked()}, {"looks/1"})

    def test_it_stores_for_its_own_tasks_and_for_no_other(self):
        """Whatever somebody has written to it: the server knows the tasks of a look."""
        other = self.filed("Which day is it?", 120, chat=OTHER_CHAT)
        self.tasks(run=self.run_of_it)
        self.assertEqual(self.settle(other, run=self.run_of_it)["code"], "not_yours")
        self.assertEqual((self.of(other)["state"], self.drafts(other)), ("new", []))
        self.assertEqual(self.settle(self.task, run=self.run_of_it),
                         {"job": "acme", "stored": [self.task], "left": []})
        self.assertEqual(self.drafts(self.task), [(REPLY, "ready")])
        self.assertEqual(self.settle(self.task, text="Another.", run=self.run_of_it)["code"],
                         "not_yours", "the look is over")
        self.assertEqual(self.drafts(self.task), [(REPLY, "ready")])

    def test_it_settles_nothing_that_the_person_says(self):
        self.tasks(run=self.run_of_it)
        for args in ({"outcome": "done"}, {"outcome": "open"}, {"outcome": "taken"},
                     {"outcome": "waiting", "waits_for": "Ada Example"}):
            with self.subTest(args=args):
                self.assertEqual(self.settle(self.task, run=self.run_of_it, **args)["code"],
                                 "not_here")
        self.assertEqual(self.of(self.task)["state"], "working")

    def test_the_tools_that_keep_something_refuse(self):
        def kept():
            return [tuple(row) for table in ("notes", "statements", "work", "work_times")
                    for row in self.store._all(f"SELECT * FROM {table}")]

        before = kept()
        for name, args in EVERY_TOOL:
            if name in tasks.KEEPING:
                with self.subTest(tool=name):
                    self.context.run = self.run_of_it
                    self.assertEqual(self.call(name, **args), KEEPS_NOTHING)
        self.assertEqual(self.asked(), [])
        self.assertEqual(kept(), before)


class ThePersonIsTold(Case):
    def stores(self, **more):
        self.tasks(run=self.run_of_it)
        self.settle(self.task, run=self.run_of_it, **more)

    def test_the_message_is_made_of_what_the_run_has_stored(self):
        self.assertEqual(self.once(), [], "the look goes on")
        self.stores()
        [text] = self.once()
        self.assertTrue(text.startswith(f"acme, task {self.task}. Ben Sample asks, 10:16:\n"), text)
        self.assertIn(f"\n```\n{REPLY}\n```\n", text)
        self.assertEqual([tuple(row) for row in self.store._all("SELECT how, told FROM looks")],
                         [("stored", "sent")])
        self.assertEqual(self.once(), [])

    def test_a_word_without_a_number_finds_the_task_that_it_is_about(self):
        """The person answers in the chat to which the message came. The agent there has not seen
        it, and asks for the tasks."""
        self.filed("Which day is it?", 120, chat=OTHER_CHAT)
        self.assertNotIn("last", self.tasks(), "nothing was told yet")
        self.stores()
        self.assertEqual(self.once(), [], "the other look begins")
        self.now += 180         # as long as a message waits for it
        self.assertEqual(len(self.once()), 1)
        given = self.tasks()
        self.assertEqual((given["last"], len(given["tasks"])), ([self.task], 2))

        self.tasks(task=self.task)
        self.assertEqual(self.settle(self.task, text="No, they are apart.", word="shorter"),
                         {"job": "acme", "stored": [self.task], "left": [], "comes": "message"})
        [again] = self.once()       # at once, although the other look is still at work
        self.assertTrue(again.startswith(f"acme, task {self.task} again, after your 'shorter'.\n"),
                        again)


class OnThePageAlone(Case):
    SETTINGS = {"replies": "here", "deliver": PLACE}

    def test_a_look_is_made_and_no_message_is_sent(self):
        self.tasks(run=self.run_of_it)
        self.settle(self.task, run=self.run_of_it)
        self.now += 60
        self.assertEqual(self.once(), [])
        self.assertEqual(self.drafts(self.task), [(REPLY, "ready")])
        self.assertEqual([row["told"] for row in self.store._all("SELECT told FROM looks")],
                         [None], "the icon still says it")
        self.assertNotIn(REPLY, json.dumps(self.hermes.cron.stored()))


if __name__ == "__main__":
    unittest.main()
