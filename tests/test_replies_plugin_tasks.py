"""`jobos_tasks`: the list of what others ask of the person, one task whole, and what was given of a
conversation, which the plugin keeps for the reply."""

import json
import unittest
from unittest import mock

from jobos.hermes_plugin import evening, schemas, tasks, tools
from jobos.server import app, drafts, rests, tasks_api
from jobos.server.refused import Refused
from tests import replies_plugin_case
from tests.replies_plugin_case import ASKED, OTHER_CHAT, PASS, QUOTE, REPLY, message, own
from tests.test_rests_secrets import PASSWORD, VALUE

THIRD, FOURTH, FIFTH = (f"19:{name}@thread.v2" for name in ("ghi", "jkl", "mno"))
READ = "The chats were last read on Saturday 2026-03-14 16:14."
"""What the note of a list says of when it is from."""

OLDER = ("This JobOS server does not hand the tasks of a job to an agent yet. `jobos update` on "
         "its computer brings it up to date.")


class TheList(replies_plugin_case.Case):
    def test_each_has_its_number_who_asks_what_is_asked_and_the_reply_that_is_ready(self):
        new = self.filed()
        ready = self.filed("Which day is it?", 120, chat=OTHER_CHAT, title="Stock count")
        self.stored(ready, text="It is Thursday.", what="which day the count is",
                    to_do="book the room", by="2026-03-16")
        self.assertEqual(self.tasks(), {
            "today": "2026-03-14", "clock": "the job's clock, UTC", "job": "acme", "tasks": [
                {"task": ready, "from": "Ben Sample", "chat": "Stock count",
                 "sent": "Saturday 2026-03-14 10:17", "asks": "which day the count is",
                 "state": "a reply is ready", "to_do": "book the room", "by": "2026-03-16",
                 "reply": "It is Thursday."},
                {"task": new, "from": "Ben Sample", "sent": "Saturday 2026-03-14 10:16",
                 "asks": ASKED, "state": "nobody has looked at it yet"}],
            "note": READ})

    def test_those_that_are_the_persons_to_do_come_first(self):
        to_do, ready, new, taken, waiting = (
            self.filed(f"{ASKED} {number}", 60 * number, chat=chat) for number, chat in enumerate(
                ("19:abc@thread.v2", OTHER_CHAT, THIRD, FOURTH, FIFTH), 1))
        self.stored(waiting, outcome="waiting", waits_for="Ada Example")
        self.stored(taken, outcome="taken")
        self.stored(ready)
        self.stored(to_do, outcome="to_do", to_do="send the list")
        listed = self.tasks()["tasks"]
        self.assertEqual([(one["task"], one["state"], one.get("waits_for")) for one in listed], [
            (ready, "a reply is ready", None), (to_do, "the person's to do", None),
            (new, "nobody has looked at it yet", None), (taken, "an agent works on it", None),
            (waiting, "the person waits for somebody", "Ada Example")])

    def test_what_is_missing_for_a_reply_stands_there(self):
        task = self.filed()
        self.stored(task, outcome="missing", text="whether the north shelves were counted twice")
        [one] = self.tasks()["tasks"]
        self.assertEqual((one["state"], one["missing"]),
                         ("the person's to do", "whether the north shelves were counted twice"))

    def test_a_message_without_words(self):
        self.wrote(message(60, "", images=1))
        [one] = self.tasks(list="answered")["tasks"]
        self.assertEqual(one["asks"], "(no words: a picture, a file or a quote)")

    def test_a_long_reply_has_its_beginning_there(self):
        task = self.filed()
        self.stored(task, text="w" * 1500)
        [one] = self.tasks()["tasks"]
        self.assertEqual(one["reply"], "w" * 297 + "...")
        self.stored(task, text="w" * 300)
        [one] = self.tasks()["tasks"]
        self.assertEqual(one["reply"], "w" * 300)

    def test_a_list_has_so_much_room_and_counts_what_it_leaves_out(self):
        for number in range(60):
            self.filed(f"{number} {ASKED * 4}", number, chat=f"19:{number}@thread.v2")
        given = self.tasks()
        told = given["tasks"]
        self.assertLessEqual(len(tools.as_text({"tasks": told})), tasks.ROOM + 100)
        self.assertGreater(len(tools.as_text({"tasks": told})), tasks.ROOM - 1000)
        self.assertEqual(given["note"], f"There is no room here for {60 - len(told)} more: with "
                                        f"`skip` {len(told)} the list goes on. {READ}")
        # The newest are those that are there.
        self.assertEqual([one["asks"].split()[0] for one in told],
                         [str(number) for number in range(59, 59 - len(told), -1)])

    def test_a_long_list_comes_whole_in_parts_and_in_its_order(self):
        """What nobody has looked at stands behind what is the person's, so with a long list it is
        the newest message for which there is no room. An agent takes the first for the newest,
        unless the note says where that is."""
        mine = [self.filed(f"{number} {ASKED * 4}", number, chat=f"19:{number}@thread.v2")
                for number in range(90)]
        for task in mine[:80]:
            self.stored(task, outcome="to_do", to_do="send the list")
        found, calls = [], 0
        while len(found) < 90 and calls < 9:
            given, calls = self.tasks(skip=len(found)), calls + 1
            self.assertNotEqual(given["tasks"], [])
            found += [one["task"] for one in given["tasks"]]
            newest = "" if mine[89] in found else \
                f", among them the newest message, task {mine[89]}"
            left = f"There is no room here for {90 - len(found)} more{newest}: with `skip` " \
                   f"{len(found)} the list goes on. "
            self.assertEqual(given["note"], (left if len(found) < 90 else "") + READ)
        self.assertGreater(calls, 2)
        self.assertEqual(found, [*mine[79::-1], *mine[:79:-1]])

    def test_a_short_list_says_nothing_of_the_newest_message(self):
        older, newest = self.filed(), self.filed("Which day is it?", 120, chat=OTHER_CHAT)
        self.stored(older)
        given = self.tasks()
        self.assertEqual(([one["task"] for one in given["tasks"]], given["note"]),
                         ([older, newest], READ))

    def test_a_promise_is_not_the_newest_message(self):
        """Nobody wrote it. What it has in the place of a message is no time."""
        self.filed(ASKED * 4)
        whole = tools.Server.about_job

        def many(server, what, *args, **more):
            found = json.loads(whole(server, what, *args, **more))
            if what == "tasks":
                [one] = found["tasks"]
                found["tasks"] = [one | {"id": number, "who": "you"} for number in range(1, 90)]
                found["tasks"] += [one | {"id": 90, "source": tasks.MEMORY, "message": "9" * 16}]
            return json.dumps(found).encode()
        with mock.patch.object(tools.Server, "about_job", many):
            self.assertNotIn("newest", self.tasks()["note"])

    def test_a_list_of_promises_alone_says_what_it_leaves_out_as_well(self):
        """Where no chat is read, the promises of the meetings are the list."""
        self.filed(ASKED * 4)
        whole = tools.Server.about_job

        def many(server, what, *args, **more):
            found = json.loads(whole(server, what, *args, **more))
            if what == "tasks":
                found |= {"last": None, "tasks": [
                    found["tasks"][0] | {"id": number} for number in range(1, 91)]}
            return json.dumps(found).encode()
        with mock.patch.object(tools.Server, "about_job", many):
            given = self.tasks()
        there = len(given["tasks"])
        self.assertEqual(given["note"], f"There is no room here for {90 - there} more: with "
                                        f"`skip` {there} the list goes on. {tasks.NEVER_READ}")

    def test_passing_over_all_of_a_list_says_that_there_is_nothing_more(self):
        numbers = [self.filed(chat=f"19:{number}@thread.v2") for number in range(3)]
        for skip, there in ((0, 3), ("0", 3), (None, 3), (1, 2), ("2", 1), (3, 0), (1000, 0)):
            with self.subTest(skip=skip):
                given = self.tasks(skip=skip)
                self.assertEqual(len(given["tasks"]), there)
                self.assertEqual(given["note"], READ if there else
                                 f"There is nothing more: the list has 3. {READ}")
        self.assertEqual(self.tasks(task=numbers[0], skip=2), self.tasks(task=numbers[0]))
        self.assertEqual(self.tasks(list="answered", skip=2)["note"],
                         f"Nothing was set aside in the last 24 hours. {READ}")

    def test_a_model_is_told_of_the_number(self):
        takes = schemas.TASKS["parameters"]["properties"]
        self.assertEqual(sorted(takes), ["list", "skip", "task"])
        self.assertEqual(takes["skip"]["type"], "integer")
        self.assertIn("`note` says where one goes on", takes["skip"]["description"])

    def test_what_is_no_number_of_tasks_is_refused(self):
        for skip in (-1, "-1", "all", [2], 0.5):
            with self.subTest(skip=skip):
                self.assertEqual(self.tasks(skip=skip)["error"],
                                 f"`skip` is {skip!r}, and is how many of the list to pass over, "
                                 "such as 38.")
        self.assertEqual(self.asked(), [])

    def test_a_list_that_has_nothing_says_so_and_of_when_that_is(self):
        self.assertEqual(self.tasks()["tasks"], [])
        never = "No chat of this job was read yet, so nobody knows what was asked there."
        self.assertEqual(self.tasks()["note"], never)
        self.assertEqual(self.tasks(list="answered")["note"], never)
        self.wrote(own(60, "Good morning."))
        self.assertEqual(self.tasks()["note"], f"Nothing is open. {READ}")
        self.assertEqual(self.tasks(list="answered")["note"],
                         f"Nothing was set aside in the last 24 hours. {READ}")

    def test_those_that_were_set_aside_have_what_the_person_wrote(self):
        self.wrote(message(60, ASKED), own(90, "Sure, I'll send it tomorrow."))
        self.wrote(message(120, "ok"), chat=OTHER_CHAT)
        self.filed(chat=THIRD)
        given = self.tasks(list="answered")
        self.assertEqual([(one["asks"], one["state"], one.get("wrote")) for one in given["tasks"]],
                         [("ok", "set aside: it has a word or two", None),
                          (ASKED, "set aside: the person wrote in that chat after it",
                           {"sent": "Saturday 2026-03-14 10:16",
                            "text": "Sure, I'll send it tomorrow."})])
        self.assertEqual(given["note"], READ)

    def test_the_server_is_asked_for_the_list_of_an_agent_and_tells_the_person_of_it(self):
        self.filed()
        self.tasks()
        self.tasks(list="open")
        self.tasks(task=None, list="answered")
        self.assertEqual(self.asked(), [("GET", "tasks", {"state": state, "as": "chat"})
                                        for state in ("open", "open", "answered")])

    def test_what_is_secret_is_in_neither(self):
        self.store.variables.set("acme", "default", "SHOP_PASSWORD", "page", 0, VALUE)
        task = self.filed(f"Try password: {PASSWORD} or {VALUE}")
        for given in (self.tasks(), self.tasks(task=task)):
            self.assertIn("Try password: [password left out] or [variable left out]",
                          json.dumps(given))
            self.assertNotIn(PASSWORD, json.dumps(given))
            self.assertNotIn(VALUE, json.dumps(given))

    def test_another_list_is_refused(self):
        for which in ("closed", "all", 7, ["open"]):
            with self.subTest(which=which):
                self.assertEqual(self.tasks(list=which)["error"],
                                 f"`list` is {which!r}, and can be `open` or `answered`.")
        self.assertEqual(self.asked(), [])


class OneTask(replies_plugin_case.Case):
    def test_it_is_given_as_the_server_gives_it_before_a_reply(self):
        self.known("The count of the north shelves is on Thursday.")
        self.store.job_settings.change("acme", {"style": "Short, no greeting."}, "command")
        self.wrote(message(30, "Good morning."), own(40, "Hello Ben."))
        task = self.filed()
        given = self.tasks(task=task)
        whole = drafts.for_chat(self.store, self.data, "acme", task, self.by)
        self.assertEqual({key: given[key] for key in given if key not in ("today", "stands")},
                         {key: whole[key] for key in whole
                          if key not in ("seen", "stands", "drafts", "rests_on", "word")})
        self.assertEqual((given["today"], given["stands"], given["style"]),
                         ("2026-03-14", {"state": "nobody has looked at it yet"},
                          "Short, no greeting."))
        self.assertTrue(given["known"] and given["said"])
        self.assertEqual(self.asked(), [("GET", f"tasks/{task}", {"as": "chat"})])

    def test_where_it_stands_is_said_as_a_result_names_it(self):
        task = self.filed()
        self.stored(task, outcome="to_do", what="whether it has them", to_do="ask again",
                    by="2026-03-16")
        self.stored(task, outcome="waiting", waits_for="Ada Example")
        self.assertEqual(self.tasks(task=task)["stands"], {
            "state": "the person waits for somebody", "waits_for": "Ada Example",
            "what": "whether it has them", "to_do": "ask again", "by": "2026-03-16"})
        self.stored(task, outcome="done")
        self.assertEqual(self.tasks(task=task)["stands"]["state"], "closed: done")

    def test_the_reply_stands_there_with_what_it_rests_on_and_what_stands_nowhere(self):
        task = self.filed()
        self.stored(task, text="No, they are counted apart, says Ada.",
                    rests_on=[{"from": "chat", "quote": "the count of the north shelves"}])
        given = self.tasks(task=task)
        self.assertEqual(given["drafts"], [{"text": "No, they are counted apart, says Ada.",
                                            "stands_nowhere": ["Ada"]}])
        self.assertEqual(given["rests_on"], [{"from": "chat", "at": "2026-03-14T10:16:00",
                                              "quote": "the count of the north shelves"}])
        self.stored(task, choices=[{"label": "Thursday", "text": "On that day."},
                                   {"label": "later", "text": "Next week."}])
        given = self.tasks(task=task)
        self.assertEqual(given["drafts"], [{"label": "Thursday", "text": "On that day."},
                                           {"label": "later", "text": "Next week."}])
        self.assertNotIn("rests_on", given)

    def test_what_the_person_said_of_the_last_reply(self):
        task = self.filed()
        self.stored(task)
        self.store.tasks.mine("acme", task)
        with self.store.transaction() as db:
            db.execute("UPDATE drafts SET state = 'superseded', back = 'shorter', back_at = 1")
        given = self.tasks(task=task)
        self.assertEqual((given["word"], given["before"]), ("shorter", REPLY))
        self.assertFalse({"word", "before"} & set(self.tasks(task=self.filed(second=90))))

    def test_what_a_reply_rests_on_goes_back_as_it_is_given(self):
        """The person can ask for a shorter reply in another chat, where the agent knows nothing of
        this one but what the tool gives."""
        meeting, note = self.held(), self.note("The returns have a shelf of their own.")
        said, at = self.statement(meeting), self.screen("204 boxes in all")
        things = [{"from": "meeting", "id": meeting["id"], "quote": QUOTE},
                  {"from": "screen", "at": at, "quote": "204 boxes in all"},
                  {"from": "note", "id": note, "quote": "a shelf of their own"},
                  {"from": "statement", "id": said},
                  {"from": "chat", "quote": "the count of the north shelves"}]
        task = self.filed()
        self.stored(task, rests_on=things)
        rests_on = self.of(task)["drafts"][0]["rests_on"]
        given = self.tasks(task=task)["rests_on"]
        self.assertEqual([(one["from"], one.get("id"), one.get("at")) for one in given], [
            ("meeting", meeting["id"], "2026-03-14T10:34:20"),
            ("screen", None, "2026-03-14T12:15:00.000"), ("note", note, None),
            ("statement", said, "2026-03-14T10:34:20"), ("chat", None, "2026-03-14T10:16:00")])
        for one in given:       # as `jobos_settle` sends it
            if one["from"] == "screen":
                one["at"] = tools._in_seconds(tools._moment(one["at"], "at", self.when))
        self.stored(task, rests_on=given)
        self.assertEqual(self.of(task)["drafts"][-1]["rests_on"], rests_on)

    def test_a_number_that_is_none_and_one_of_another_job(self):
        client = self.globex()
        other = self.wrote(message(60, ASKED), job="globex", client=client)["id"]
        for number in (other, 99):
            with self.subTest(number=number):
                self.assertEqual(self.tasks(task=number)["error"],
                                 f"This job has no task {number}.")
        self.assertNotIn("failed", self.tasks(task=99))

    def test_only_a_task_that_is_left_out_gives_the_list(self):
        """A model that names a task and gets the list instead takes that for its answer."""
        task = self.filed()
        self.asked()
        for number in (0, "", [], {}, False, "the first", "12 and 13", [task]):
            with self.subTest(number=number):
                given = self.tasks(task=number)
                self.assertEqual(given["error"], f"`task` is {number!r}, and is the number of one "
                                                 "task, such as 12. Without it the tasks are "
                                                 "listed.")
                self.assertNotIn("tasks", given)
        self.assertEqual(self.asked(), [])
        for args in ({}, {"task": None}):       # as a model fills in what it leaves out
            with self.subTest(args=args):
                self.assertEqual([one["task"] for one in self.tasks(**args)["tasks"]], [task])

    def test_the_letters_of_every_script_stand_as_they_are(self):
        text = "Hat Zoë die \u0417\u0430\u043f\u0438\u0441\u043a\u0430 \u4e09\u6708?"
        task = self.filed(text)
        for args in ({}, {"task": task}):
            self.assertIn(text, self.context.tools["jobos_tasks"][2](args, session_id="s1"))

    def test_a_pass_without_the_screens_has_nothing_of_the_chats(self):
        """Neither from the list nor from the refusal of a quote, which says what stands there."""
        self.wrote(message(60, ASKED), own(90, "I'll count them again tomorrow."))
        [task] = self.tasks(list="answered", run=PASS)["tasks"]
        self.asked()
        self.context.settings["evening_screens"] = "without"
        wrong = [{"from": "chat", "quote": "I will count them again tomorrow"}]
        for given in (self.tasks(list="answered", run=PASS),
                      self.tasks(task=task["task"], run=PASS),
                      self.call("jobos_settle", tasks=[task["task"]], outcome="to_do",
                                to_do="count", rests_on=wrong)):
            self.assertEqual(given, {"error": evening.REFUSED})
        self.assertEqual(self.asked(), [])
        self.assertIn("tasks", self.tasks())
        self.assertIn("count them again", self.settle(task["task"], outcome="to_do", to_do="count",
                                                      rests_on=wrong)["error"])


class WhatWasGiven(replies_plugin_case.Case):
    def seen(self, *numbers, chat="s1", job="acme"):
        return tasks.seen({"chat": chat}, job, list(numbers))

    def test_the_plugin_keeps_it_for_this_chat_and_no_answer_has_it(self):
        task, other = self.filed(), self.filed(chat=OTHER_CHAT)
        self.assertNotIn("seen", self.tasks(task=task))
        was = drafts.for_chat(self.store, self.data, "acme", task, self.by)["seen"]
        self.assertEqual(self.seen(task), was)
        for nothing in (self.seen(other), self.seen(task, chat="s2"), self.seen(task, chat=""),
                        self.seen(task, job="globex")):
            self.assertIsNone(nothing)

    def test_an_answer_that_failed_was_not_given(self):
        """The reply rests on a meeting, which is looked up after the talk was read. Where that
        fails the agent has the talk as it was before, and no reply to what came since."""
        meeting, task = self.held(), self.filed()
        self.stored(task, rests_on=[{"from": "meeting", "id": meeting["id"], "quote": QUOTE}])
        self.tasks(task=task)
        was = self.seen(task)
        self.wrote(message(120, "Leave the returns out, please."))
        with mock.patch.object(app.Service, "meetings", side_effect=ValueError):
            self.assertIs(self.tasks(task=task)["failed"], True)
        self.assertEqual(self.seen(task), was)
        refused = self.settle(task)
        self.assertEqual((refused["code"], [one["text"] for one in refused["said"]]),
                         ("went_on", ["Leave the returns out, please."]))
        self.tasks(task=task)
        self.assertNotEqual(self.seen(task), was)

    def test_the_list_keeps_nothing(self):
        task = self.filed()
        self.tasks()
        self.assertIsNone(self.seen(task))

    def test_of_several_tasks_it_is_what_was_given_last(self):
        first = self.filed()
        self.tasks(task=first)
        second = self.filed("And the south ones?", 90)
        was = self.seen(first)
        self.assertEqual(self.seen(first, second), was)
        self.tasks(task=second)
        self.assertNotEqual(self.seen(first, second), was)
        self.assertEqual(self.seen(first, second), self.seen(second))
        self.assertEqual(self.seen(first), was)
        self.tasks(task=first)
        self.assertEqual(self.seen(first), self.seen(second))

    def test_a_part_is_given_as_the_task_that_it_belongs_to(self):
        """The answer has both numbers, and the agent can name either."""
        first, second = self.filed(), self.filed("And the south ones?", 90)
        self.stored(first, second)
        self.tasks(task=second)
        self.assertIsNotNone(self.seen(first))
        self.assertEqual(self.seen(first), self.seen(second))

    def test_so_many_are_kept_and_the_oldest_goes_first(self):
        numbers = [self.filed(f"{ASKED} {number}", 60 + number) for number in range(3)]
        with mock.patch.object(tasks, "MOST_GIVEN", 2):
            for number in (numbers[0], numbers[1], numbers[0], numbers[2]):
                self.tasks(task=number)
        self.assertEqual([self.seen(number) is None for number in numbers], [False, True, False])


class AnOlderServer(replies_plugin_case.Case):
    """It has no list for an agent and gives what was read, with whatever is secret in it."""

    def older(self, *args, **more):
        """What a tool answers while the server passes over `as=chat`."""
        with mock.patch.object(tasks_api, "_for_chat", return_value=False):
            return self.tasks(*args, **more)

    def test_an_older_server_is_told_in_one_sentence(self):
        task = self.filed(f"Try password: {PASSWORD} today")
        for args in ({}, {"list": "answered"}, {"task": task}):
            with self.subTest(args=args):
                given = self.older(**args)
                self.assertEqual({key: given[key] for key in given
                                  if key not in ("today", "clock")}, {"error": OLDER})

    def test_one_that_does_not_say_what_the_person_was_told_of_last(self):
        task, about = self.filed(), tools.Server.about_job

        def without(server, what, **query):
            answer = json.loads(about(server, what, **query))
            return json.dumps({key: answer[key] for key in answer if key != "told"}).encode()

        with mock.patch.object(tools.Server, "about_job", without):
            given = self.tasks()
        self.assertEqual(([one["task"] for one in given["tasks"]], "last" in given),
                         ([task], False))

    def test_one_that_has_no_tasks_at_all(self):
        with mock.patch.object(app, "OWNERS", app.OWNERS[1:]):
            for args in ({}, {"list": "answered"}, {"task": 12}):
                with self.subTest(args=args):
                    given = self.tasks(**args)
                    self.assertEqual((given["error"], "failed" in given), (OLDER, False))

    def test_a_server_that_fails_is_not_called_older(self):
        with mock.patch.object(tasks_api, "_for_chat", side_effect=ValueError):
            for args in ({}, {"task": 12}):
                with self.subTest(args=args):
                    given = self.tasks(**args)
                    self.assertNotEqual(given["error"], OLDER)
                    self.assertIs(given["failed"], True)
        with mock.patch.object(rests, "listed", side_effect=Refused(409, "busy", "Not now.")):
            self.assertEqual(self.tasks()["error"], "Not now.")


if __name__ == "__main__":
    unittest.main()
