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


class WhatIsMissing(Case):
    """In a trial a model stored a question itself as what is missing, and found the answer in the
    memory three seconds later, in the same look."""

    SAYS = {"error": "This look has looked nothing up yet, so nothing was stored. Ask "
                     "jobos_recall, jobos_said or jobos_search for what has to be known, and store "
                     "what comes of it. Where a message asks for what is no business of the chat, "
                     "look for nothing, and store the same once more."}

    def setUp(self):
        super().setUp()
        self.other = self.filed("Which day is it?", 120)
        given = self.tasks(run=self.run_of_it)
        self.assertEqual([one["number"] for one in given["tasks"]], [self.task, self.other])
        self.asked()

    def lacks(self, *numbers, chat="s1"):
        """What the look is answered that says of these tasks that something is missing: the
        numbers that it has stored, or the refusal."""
        answer = self.settle(*numbers, outcome="missing", run=self.run_of_it, chat=chat,
                             text="whether the returns are in the count")
        return answer.get("stored", answer)

    def seeks(self, name="jobos_recall", chat="s1", **args):
        self.context.run = self.run_of_it
        return self.call(name, chat, **{"words": "returns", **args})

    def test_a_look_that_has_looked_nothing_up_is_told_to(self):
        self.assertEqual(self.lacks(self.task), self.SAYS)
        self.assertEqual(self.asked(), [], "the server is not sent it")
        self.assertEqual(self.of(self.task)["state"], "working")

    def test_a_tool_that_was_asked_is_enough_also_where_it_found_nothing(self):
        for name in ("jobos_recall", "jobos_said", "jobos_search"):
            with self.subTest(tool=name):
                self.assertFalse(self.seeks(name, chat=name, words="helicopter").get("places"))
                self.asked()
                self.lacks(self.task, chat=name)
                self.assertEqual(self.sent()["outcome"], "missing")

    def test_what_was_asked_is_no_look_at_what_is_recorded(self):
        self.tasks(run=self.run_of_it)
        self.settle(self.other, outcome="nothing", run=self.run_of_it)
        self.assertEqual(self.lacks(self.task), self.SAYS)

    def test_each_of_two_messages_is_held_back_and_one_look_up_is_for_both(self):
        self.assertEqual(self.lacks(self.task), self.SAYS)
        self.assertEqual(self.lacks(self.other), self.SAYS)
        self.seeks()
        self.assertEqual([self.lacks(self.task), self.lacks(self.other)],
                         [[self.task], [self.other]])

    def test_a_second_time_it_is_stored_as_it_is(self):
        """What is no business of the chat is not looked for, and no model goes in a circle."""
        self.assertEqual(self.lacks(self.task), self.SAYS)
        self.assertEqual(self.lacks(self.task, self.other), self.SAYS)
        self.assertEqual(self.lacks(self.task, self.other), [self.task, self.other])

    def test_a_later_try_of_the_look_knows_nothing_of_the_one_before(self):
        self.seeks()
        self.assertEqual(self.lacks(self.task, chat="s2"), self.SAYS)
        self.assertEqual(self.lacks(self.task), [self.task])

    def test_every_other_result_is_stored_at_once(self):
        for number, more in ((self.task, {}),
                             (self.other, {"outcome": "to_do", "to_do": "count them"})):
            self.assertEqual(self.settle(number, run=self.run_of_it, **more)["stored"], [number])

    def test_the_person_who_asks_in_a_chat_is_there(self):
        """It says of what was asked for what is missing, and the person has just said it."""
        self.tasks(task=self.other)
        self.call("jobos_recall", words="returns")
        self.assertEqual(self.settle(self.other, outcome="missing", text="the day")["stored"],
                         [self.other])
        self.assertEqual(tasks.LACKS, {}, "a chat takes the place of no look")

    def test_what_is_kept_of_it_is_bounded(self):
        self.enterContext(mock.patch.object(tasks, "MOST_GIVEN", 3))
        for chat in "abcde":
            self.seeks(chat=chat)
        self.assertEqual(len(tasks.LACKS), 3)
        self.assertEqual(self.lacks(self.task, chat="a"), self.SAYS)
        self.assertEqual(self.lacks(self.task, chat="e"), [self.task])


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
        self.assertNotIn("told", self.tasks(), "nothing was told yet")
        self.stores()
        self.assertEqual(self.once(), [], "the other look begins")
        self.now += 180         # as long as a message waits for it
        self.assertEqual(len(self.once()), 1)
        given = self.tasks()
        self.assertEqual((given["told"], len(given["tasks"])), ([self.task], 2))
        # Asked what somebody wrote last, a model took these numbers for the last messages.
        self.assertNotIn("last", given)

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
