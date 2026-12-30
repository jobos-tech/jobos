"""What the person says of a task themselves: that they wait for somebody, that a reply was wrong,
and that the words of the replies are to be forgotten. By a program, by a command and on the page.
"""

import unittest
from unittest import mock

from jobos.server import changes, drafts, forgetting
from tests import test_page_changes as signed_in
from tests import test_server_tasks_api as served
from tests.replies_case import ASKED, REPLY, RepliesCase, with_the_others
from tests.test_server_tasks import SINCE, own

FORGET = "/v1/owner/jobs/acme/drafts/forget"
STATES = ("new", "working", "ready", "yours", "aside", "closed")
"""Every state in which a task waits for nobody."""


class OwnWord(RepliesCase):
    def wait(self, task, whom="Ben Sample", job="acme", way="page"):
        return drafts.wait(self.store, job, task, whom, self.clock.now, way)

    def wrong(self, task, job="acme", way="page"):
        return drafts.wrong(self.store, job, task, self.clock.now, way)

    def kept_there(self, task):
        """Whether no later message of the person's own takes this task off the list."""
        [row] = self.tasks._all("SELECT kept FROM tasks WHERE id = ?", (task,))
        return bool(row["kept"])

    def replies(self, task):
        """The replies to a task: the round, the words, the state and whether each was wrong."""
        return [(one["round"], one["text"], one["state"], one["wrong"])
                for one in self.tasks.task("acme", task)["drafts"]]


class Waiting(OwnWord):
    def test_a_task_waits_from_whatever_state(self):
        for number, state in enumerate(STATES, 1):
            with self.subTest(state=state):
                task = self.filed(number)
                self.settle(task, to_do="send the list")
                with self.store.transaction() as db:
                    self.tasks.put(db, task, state, self.clock.now,
                                   why={"aside": "short", "closed": "done"}.get(state))
                shown = self.wait(task)
                self.assertEqual((shown["state"], shown["who"], shown["whom"], shown["why"],
                                  shown["closed"], shown["draft"], shown["to_do"]),
                                 ("waiting", "other", "Ben Sample", None, None, None,
                                  "send the list"))
                self.assertEqual(self.replies(task), [(1, REPLY, "superseded", False)])
                self.assertEqual(self.kept_there(task), state in ("aside", "closed"))
                self.assertEqual(shown, next(one for one in self.tasks.tasks("acme", "waiting")
                                             if one["id"] == task))

    def test_what_is_taken_with_an_agent_after_it_was_set_aside_is_brought_back_too(self):
        for number, state in enumerate(("aside", "new"), 1):
            task = self.filed(number)
            with self.store.transaction() as db:
                self.tasks.put(db, task, state, self.clock.now)
            self.settle(task, outcome="taken")
            self.assertEqual(self.kept_there(task), state == "aside")

    def test_each_name_leaves_a_line_and_the_same_name_again_leaves_none(self):
        task = self.filed()
        for whom in ("Ben Sample", "Ben Sample", " Ben Sample ", "Ada Example"):
            self.wait(task, whom)
        self.assertEqual(self.lines(), [("page", "task_waiting", str(task))] * 2)
        self.assertEqual(self.tasks.task("acme", task)["whom"], "Ada Example")
        self.assertEqual(changes.WHAT["task_waiting"].format(task),
                         f"put the task {task} to wait for somebody")

    def test_a_name_is_one_line_of_1_to_80_characters(self):
        task = self.filed()
        for whom in (None, "", " ", 5, True, ["Ben Sample"], "x" * 81, "Ben\nSample", "Ben\x00",
                     "Ben\u2028Sample"):
            with self.subTest(whom=whom):
                refused = self.refused(400, "bad_request", self.wait, task, whom)
                self.assertEqual(str(refused), "`whom` is the name of somebody, on one line of 1 "
                                               "to 80 characters.")
        self.assertEqual(self.wait(task, "x" * 80)["whom"], "x" * 80)

    def test_a_task_of_another_job_or_of_none_is_refused(self):
        task = self.filed()
        for call in (self.wait, self.wrong):
            for job, number in (("globex", task), ("acme", 99), ("acme", "99"), ("acme", "x"),
                                ("acme", "")):
                refused = self.refused(404, "no_task", call, number, job=job)
                self.assertEqual(str(refused), f"This job has no task {number}."
                                 if isinstance(number, int) else "This job has no task of that "
                                                                 "number.")
        self.assertEqual(self.wait(str(task))["id"], task, "an address has the number as a text")


class Wrong(OwnWord):
    def test_the_reply_that_was_sent_is_marked_and_nothing_else_changes(self):
        task = self.filed()
        self.settle(task)
        self.settle(task, text="No, not since Monday.")
        self.sends("No, not since Monday.")
        before = self.tasks.tasks("acme", "closed")
        self.clock.now += 60
        self.assertEqual(([self.wrong(task)], before[0]["why"]), (before, "sent"))
        self.assertEqual(self.replies(task), [(1, REPLY, "superseded", False),
                                              (2, "No, not since Monday.", "sent", True)])
        self.assertEqual([row["wrong_at"] for row in self.tasks._all(
            "SELECT wrong_at FROM drafts ORDER BY id")], [None, self.clock.now])
        self.assertEqual(self.lines(), [("page", "draft_wrong", str(task))])
        self.assertEqual(changes.WHAT["draft_wrong"].format(task),
                         f"called the reply to the task {task} wrong")

    def test_it_is_the_one_that_was_sent_whichever_call_wrote_it(self):
        """The person had sent one that was read only after a newer one was written. Of two that
        they sent it is the later one, and the newest where they sent none."""
        texts = (REPLY, "No, not since Monday.", "Ask Ben Sample, please.")
        for sent, marked in ((1, 0), (2, 1), (0, 2)):
            with self.subTest(sent=sent):
                chat, messages = f"19:{sent}@thread.v2", []
                task = self.filed(sent + 1, chat=chat)
                for text in texts:
                    self.clock.now += 60
                    self.settle(task, text=text)
                    messages.append(own(int(self.clock.now * 1000) + 30_000 - SINCE, text))
                for message in messages[:sent]:
                    self.deliver(message, chat=chat)
                self.wrong(task)
                self.assertEqual([text for _, text, _, wrong in self.replies(task) if wrong],
                                 [texts[marked]])

    def test_a_second_time_changes_nothing(self):
        task = self.filed()
        self.settle(task)
        self.wrong(task)
        before = self.kept()
        self.clock.now += 60
        self.wrong(task)
        self.assertEqual(self.kept(), before)

    def test_of_several_to_choose_from_it_is_the_one_that_was_sent_or_all(self):
        choices = [{"label": "Thursday", "text": "I can come on Thursday."},
                   {"label": "Friday", "text": "The room is booked, so Friday it is."}]
        sent, other = self.filed(1), self.filed(20, chat="19:other@thread.v2")
        for task in (sent, other):
            self.settle(task, choices=choices)
        self.sends(choices[1]["text"])
        for task, marked in ((sent, [False, True]), (other, [True, True])):
            self.wrong(task)
            self.assertEqual([one[3] for one in self.replies(task)], marked)

    def test_a_part_has_the_reply_of_the_task_that_leads(self):
        first, second = self.filed(1), self.filed(2)
        self.settle(first, second)
        self.assertEqual(self.wrong(second)["id"], second)
        self.assertEqual(([one[3] for one in self.replies(first)], self.replies(second)),
                         ([True], []))
        self.assertEqual(self.lines(), [("page", "draft_wrong", str(first))])

    def test_a_task_without_a_reply_has_none_that_was_wrong(self):
        task = self.filed()
        self.settle(task, outcome="missing", text="The date.")
        refused = self.refused(409, "not_allowed", self.wrong, task)
        self.assertEqual(str(refused), f"Task {task} never had a reply that could be wrong.")

    def test_a_reply_that_came_without_its_sources_can_be_wrong_as_well(self):
        task = self.filed()
        self.tasks.draft("acme", task, REPLY)
        self.wrong(task)
        self.assertEqual([one[3] for one in self.replies(task)], [True])


class TheRequests(served.OwnerCase):
    def setUp(self):
        super().setUp()
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        with_the_others(self)
        self.task = self.filed(text=ASKED)
        self.tasks.draft("acme", self.task, REPLY)

    def test_a_task_waits_for_somebody(self):
        status, answer = self.change(self.task, "wait", {"whom": "Ben Sample"})
        self.assertEqual((status, answer), (200, {"task": self.tasks.tasks("acme")[0]}))
        self.assertEqual((answer["task"]["state"], answer["task"]["whom"]),
                         ("waiting", "Ben Sample"))

    def test_a_reply_is_called_wrong(self):
        status, answer = self.change(self.task, "wrong", {})
        self.assertEqual((status, answer), (200, {"task": self.tasks.tasks("acme")[0]}))
        self.assertTrue(self.one(self.task)["drafts"][0]["wrong"])

    def test_the_words_of_the_replies_are_forgotten_of_one_task_or_of_all(self):
        other = self.filed(9)
        self.tasks.draft("acme", other, REPLY)
        for body, left in (({"task": other}, [REPLY, ""]), ({"all": True}, ["", ""])):
            self.assertEqual(self.ask("POST", FORGET, body), (200, {"forgotten": 1, "tasks": 0}))
            self.assertEqual([self.one(task)["drafts"][0]["text"]
                              for task in (self.task, other)], left)
        self.assertEqual(changes.WHAT["drafts_forgotten"].format(1),
                         "forgot the words of 1 replies")

    def test_who_forgets_is_told_the_task_or_that_it_is_every_one(self):
        gone = {"replies": 3, "of": [12], "tasks": [14, 15]}
        with mock.patch.object(forgetting, "forget_words", return_value=gone) as asked:
            for body, which in (({"task": 12}, 12), ({"all": True}, None)):
                self.assertEqual(self.ask("POST", FORGET, body),
                                 (200, {"forgotten": 3, "tasks": 2}))
                asked.assert_called_with(self.store, "acme", which, self.clock.now, "program")
            for body in ({}, {"task": 12, "all": True}, {"task": None}, {"task": "12"},
                         {"task": True}, {"task": 1.0}, {"all": False}, {"all": 1}, {"all": None},
                         {"tasks": [12]}):
                with self.subTest(body=body):
                    self.assertEqual(self.refused((400, "bad_request"), "POST", FORGET, body),
                                     'The words are forgotten of one task, `{"task": 12}`, or of '
                                     'every one, `{"all": true}`.')
        self.assertEqual(asked.call_count, 2)
        self.refused((404, "no_job"), "POST", "/v1/owner/jobs/nowhere/drafts/forget",
                     {"all": True})
        self.refused((404, "not_found"), "GET", FORGET)

    def test_a_request_that_is_refused_changes_nothing(self):
        for what, body, expected in (("wait", {}, (400, "bad_request")),
                                     ("wait", {"whom": "Ben", "note": "x"}, (400, "bad_request")),
                                     ("wrong", {"why": "x"}, (400, "bad_request"))):
            with self.subTest(what=what, body=body):
                self.unchanged(self.task, self.refused, expected, "POST",
                               f"{served.TASKS}/{self.task}/{what}", body)
            self.refused((404, "no_task"), "POST", f"{served.TASKS}/999/{what}",
                         {"whom": "Ben"} if what == "wait" else {})
        other = self.filed(9)
        self.unchanged(other, self.refused, (409, "not_allowed"), "POST",
                       f"{served.TASKS}/{other}/wrong", {})


class FromThePage(signed_in.PageCase):
    """The page sends each of the three with a key that may change something, and none of them with
    one that only looks."""

    def setUp(self):
        super().setUp()
        with_the_others(self)
        self.tasks.draft("acme", self.task, REPLY)
        self.sends = {"token": self.key, "headers": self.own}

    def test_a_key_that_may_change_sends_each_of_the_three(self):
        self.assertEqual(self.change(self.task, "wrong", {}, **self.sends)[0], 200)
        self.assertEqual(self.change(self.task, "wait", {"whom": "Ben Sample"}, **self.sends)[0],
                         200)
        for body, forgotten in (({"task": self.task}, 1), ({"all": True}, 0)):
            self.assertEqual(self.ask("POST", FORGET, body, **self.sends),
                             (200, {"forgotten": forgotten, "tasks": 0}))
        self.assertEqual({line["way"] for line in self.store.changes.listed()}, {"page"})

    def test_it_sends_no_other_body_and_a_key_that_looks_sends_none(self):
        address = f"{served.TASKS}/{self.task}/"
        for path, body, others in ((address + "wait", {"whom": "Ben", "note": "x"}, {"whom": "B"}),
                                   (address + "wrong", {"why": "x"}, {}),
                                   (FORGET, {"every": True}, {"all": True})):
            with self.subTest(path=path):
                self.unchanged(self.task, self.refused, (403, "page_sends"), "POST", path, body,
                               **self.sends)
                self.unchanged(self.task, self.refused, (403, "read_only"), "POST", path, others,
                               token=self.looking(), headers=self.own)


if __name__ == "__main__":
    unittest.main()
