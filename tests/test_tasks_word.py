"""What the person says of a task and of its conversation: that it is theirs, that it is done, and
which messages of a chat are meant for them. By a command, by a program and on the page."""

import unittest

from jobos.server import changes, page
from tests import test_page_changes as signed_in
from tests import test_server_tasks_api as served
from tests.test_server_tasks import OTHER_CHAT, listed, own, read, said
from tests.test_tasks_states import OPEN, StatesCase

TASKS = served.TASKS


class Lines(StatesCase):
    def lines(self):
        """The lines of the record of what was changed, the oldest first."""
        rows = self.connection.execute("SELECT way, what, name FROM changes ORDER BY number")
        return [tuple(row) for row in rows]


class ThePersonsOwn(Lines):
    def test_it_is_theirs_from_whatever_state(self):
        for number, state in enumerate((*OPEN, "aside", "closed"), 1):
            with self.subTest(state=state):
                task = self.filed(number)
                self.tasks.draft("acme", task, "It is attached.")
                self.put(task, state, why="own_words" if state == "aside" else "gone"
                         if state == "closed" else None, to_do="the report")
                shown = self.tasks.mine("acme", task)
                self.assertEqual((shown["state"], shown["who"], shown["why"], shown["closed"],
                                  shown["draft"], shown["to_do"]),
                                 ("yours", "you", None, None, None, "the report"))
                self.assertEqual([draft["state"] for draft
                                  in self.tasks.task("acme", task)["drafts"]], ["superseded"])
                self.assertEqual(self.row(task)["kept"], int(state in ("aside", "closed")),
                                 "what was off the list is not taken off it again")
                self.assertEqual(self.tasks.tasks("acme", "yours")[0], shown)

    def test_what_was_brought_back_once_stays_so(self):
        """Also when an agent had it in between."""
        task = self.filed()
        self.put(task, "aside", why="own_words")
        self.tasks.mine("acme", task)
        self.put(task, "working")
        self.tasks.mine("acme", task)
        self.assertEqual(self.row(task)["kept"], 1)

    def test_it_leaves_one_line_however_often_it_is_said(self):
        task = self.filed()
        for way in ("page", "command", "program"):
            self.tasks.mine("acme", task, way)
        self.assertEqual(self.lines(), [("page", "task_taken", str(task))])
        self.assertEqual(changes.WHAT["task_taken"].format(task), f"took the task {task}")

    def test_what_an_agent_left_with_the_person_is_theirs_already(self):
        task = self.filed()
        self.put(task, "yours", missing="the count itself")
        [before] = self.tasks.tasks("acme")
        self.assertEqual(self.tasks.mine("acme", task), before)
        self.assertEqual((self.row(task)["kept"], self.lines()), (0, []))

    def test_a_task_of_another_job_or_of_none_is_refused(self):
        task = self.filed()
        for job, number in (("globex", task), ("acme", 99), ("acme", "x")):
            self.refused("not_found", self.tasks.mine, job, number)
        self.assertEqual((self.tasks.task("acme", task)["state"], self.lines()), ("new", []))


class OneChat(Lines):
    def test_the_word_on_a_chat_is_kept_with_it_and_answered_for_each_of_its_tasks(self):
        first, second = self.filed(1), self.filed(2)
        self.deliver(read(said(3), chat=OTHER_CHAT))
        other = self.whole(OTHER_CHAT)["id"]
        for how in ("named", "all", "none", None):
            with self.subTest(how=how):
                self.assertEqual(self.tasks.follow("acme", first, how)["follow"], how)
                self.assertEqual({task["id"]: task["follow"]
                                  for task in self.tasks.tasks("acme")},
                                 {first: how, second: how, other: None})
        self.assertEqual([task["state"] for task in self.tasks.tasks("acme")], ["new"] * 3)

    def test_a_chat_of_another_job_with_the_same_id_is_left_alone(self):
        self.deliver(read(said(5)), job="globex")
        self.tasks.follow("acme", self.filed(), "none")
        self.assertIsNone(self.whole(job="globex")["follow"])

    def test_each_word_leaves_a_line_and_the_same_word_again_leaves_none(self):
        task = self.filed()
        for how in (None, "named", "named", None):
            self.tasks.follow("acme", task, how, "page")
        self.assertEqual(self.lines(), [("page", "task_chat", str(task))] * 2)
        self.assertEqual(changes.WHAT["task_chat"].format(task),
                         f"set what counts in the chat of the task {task}")

    def test_another_word_is_refused_and_changes_nothing(self):
        task = self.filed()
        self.tasks.follow("acme", task, "named")
        for how in ("", "every", "All", 1, True, ["all"]):
            with self.subTest(how=how):
                self.assertEqual(self.refused("bad_request", self.tasks.follow, "acme", task, how),
                                 "follow must be one of: all, named, none, or null for none of "
                                 "these")
        self.refused("not_found", self.tasks.follow, "globex", task, "all")
        self.assertEqual((self.tasks.task("acme", task)["follow"], len(self.lines())),
                         ("named", 1))


class Done(Lines):
    def test_a_task_is_closed_as_done_from_every_open_state_and_from_aside(self):
        for number, state in enumerate((*OPEN, "aside"), 1):
            with self.subTest(state=state):
                task = self.filed(number)
                self.put(task, state)
                shown = self.tasks.close("acme", task, "done")
                self.assertEqual((shown["state"], shown["why"], shown["who"]),
                                 ("closed", "done", "nobody"))
        self.assertEqual({what for _, what, _ in self.lines()}, {"task_closed"})

    def test_an_agent_that_finds_nothing_to_send_closes_no_task_that_is_the_persons(self):
        for number, (state, words) in enumerate((("ready", "a draft of this task awaits"),
                                                 ("yours", "this task is the person's")), 1):
            with self.subTest(state=state):
                task = self.filed(number)
                self.put(task, state)
                self.assertIn(words, self.refused("not_allowed", self.tasks.close, "acme", task,
                                                  "no_reply"))
                self.assertEqual(self.tasks.task("acme", task)["state"], state)
                self.assertEqual(self.tasks.close("acme", task, "dismissed")["why"], "dismissed")


class SetAside(Lines):
    def test_what_was_set_aside_is_counted_by_its_reason(self):
        self.assertEqual(self.tasks.aside("acme"), {})
        for number, (state, why) in enumerate((("aside", "short"), ("aside", "not_named"),
                                               ("aside", "short"), ("closed", "short"),
                                               ("new", None)), 1):
            self.put(self.filed(number), state, why=why)
        self.deliver(read(said(9)), job="globex")
        self.assertEqual(self.tasks.aside("acme"), {"not_named": 1, "short": 2})
        self.assertEqual(self.tasks.aside("globex"), {})

    def test_when_a_message_was_last_read(self):
        self.assertIsNone(self.tasks.last("acme"))
        self.deliver(list=[listed()])
        self.assertIsNone(self.tasks.last("acme"), "a list has no message")
        self.deliver(read(said(5)))
        first = self.clock.now - 9.25
        self.assertEqual(self.tasks.last("acme"), first)
        self.clock.now += 60
        self.deliver(read(chat=OTHER_CHAT, ok=False, error="slow"),
                     list=[listed(OTHER_CHAT, 1)])
        self.assertEqual(self.tasks.last("acme"), first, "a read that failed gave none")
        self.deliver(read(own(6), chat=OTHER_CHAT))
        self.assertEqual(self.tasks.last("acme"), first + 60)
        self.assertIsNone(self.tasks.last("globex"))


class TheRequests(served.OwnerCase):
    def test_the_list_says_what_was_set_aside_and_when_it_was_last_read(self):
        _, answer = self.ask("GET", TASKS)
        self.assertEqual((answer["tasks"], answer["aside"], answer["last"]), ([], {}, None))
        task = self.filed()
        with self.store.transaction() as db:
            self.tasks.put(db, task, "aside", self.clock.now, why="short")
        status, answer = self.ask("GET", TASKS + "?state=open")
        self.assertEqual((status, answer["tasks"], answer["aside"], answer["last"]),
                         (200, [], {"short": 1}, self.clock.now - 9.25))
        status, answer = self.ask("GET", TASKS + "?state=aside")
        self.assertEqual(([one["id"] for one in answer["tasks"]], answer["aside"]),
                         ([task], {"short": 1}))

    def test_a_task_is_taken_and_a_chat_is_set(self):
        task = self.filed()
        status, answer = self.change(task, "mine", {})
        self.assertEqual((status, answer), (200, {"task": self.tasks.tasks("acme")[0]}))
        self.assertEqual(answer["task"]["state"], "yours")
        for how in ("named", None):
            status, answer = self.change(task, "chat", {"follow": how})
            self.assertEqual((status, answer), (200, {"task": self.tasks.tasks("acme")[0]}))
            self.assertEqual(answer["task"]["follow"], how)
        self.assertEqual([(line["way"], line["what"]) for line in self.store.changes.listed()],
                         [("program", "task_chat")] * 2 + [("program", "task_taken")])

    def test_a_body_that_says_something_else_is_refused(self):
        task = self.filed()
        for what, body, says in (
                ("mine", {"why": "done"}, "this request takes no key and not: why"),
                ("chat", {}, "follow must be one of: all, named, none, or null for none of these"),
                ("chat", {"follow": "every"},
                 "follow must be one of: all, named, none, or null for none of these"),
                ("chat", {"how": "all"}, "this request takes follow and not: how")):
            with self.subTest(what=what, body=body):
                status, answer = self.unchanged(task, self.change, task, what, body)
                self.assertEqual((status, answer), (400, {"error": "bad_request",
                                                          "message": says}))


class FromThePage(signed_in.PageCase):
    def send(self, what, body, **more):
        return self.change(self.task, what, body, **{"token": self.key, "headers": self.own,
                                                     **more})

    def test_a_key_that_may_change_takes_a_task_sets_its_chat_and_closes_it_as_done(self):
        for what, body, wanted in (("mine", {}, ("yours", None, None)),
                                   ("chat", {"follow": "named"}, ("yours", None, "named")),
                                   ("chat", {"follow": None}, ("yours", None, None)),
                                   ("close", {"why": "done"}, ("closed", "done", None)),
                                   ("mine", {}, ("yours", None, None)),
                                   ("close", {"why": "dismissed"}, ("closed", "dismissed", None))):
            with self.subTest(what=what, body=body):
                status, answer = self.send(what, body)
                self.assertEqual(status, 200, answer)
                task = answer["task"]
                self.assertEqual((task["state"], task["why"], task["follow"]), wanted)
        self.assertEqual({line["way"] for line in self.store.changes.listed()}, {"page"})
        self.assertEqual(len(self.store.changes.listed()), 6)

    def test_it_sends_no_other_body(self):
        for what, body, says in (
                ("mine", {"why": "done"}, "`{}` and nothing else"),
                ("chat", {"follow": "all", "note": "x"}, "follow and not: note"),
                ("close", {"why": "no_reply"},
                 '`{"why": "dismissed"}` or `{"why": "done"}` and nothing else'),
                ("close", {}, '`{"why": "dismissed"}` or `{"why": "done"}` and nothing else')):
            with self.subTest(what=what, body=body):
                status, answer = self.unchanged(self.task, self.send, what, body)
                self.assertEqual((status, answer), (403, {
                    "error": "page_sends", "message": f"from the page this request takes {says}"}))

    def test_a_key_that_only_looks_changes_nothing(self):
        for what, body in (("mine", {}), ("chat", {"follow": "all"}), ("close", {"why": "done"})):
            with self.subTest(what=what):
                status, answer = self.unchanged(self.task, self.send, what, body,
                                                token=self.looking())
                self.assertEqual((status, answer["error"]), (403, "read_only"))

    def test_no_key_of_the_page_stores_a_reply(self):
        for what, body in (("draft", {"text": "It is attached."}),
                           ("card", {"card": "card-1", "state": "working"})):
            status, answer = self.unchanged(self.task, self.send, what, body)
            self.assertEqual((status, answer["error"]), (403, "page_reads"), what)
            self.assertFalse(page.reads("POST", f"{TASKS}/{self.task}/{what}"))


if __name__ == "__main__":
    unittest.main()
