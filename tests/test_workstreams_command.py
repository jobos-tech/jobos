"""What a person says of the workstreams in a terminal (`jobos.server.workstreams_cli`), and what
their page and their own programs ask of the server (`jobos.server.workstreams_api`)."""

import contextlib
import http.client
import io
import json
import threading
import unittest
from unittest import mock

from jobos import cli
from jobos.server import clock, tasks_cli
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store
from tests.test_autopilot_command import CommandCase
from tests.workstreams_case import ALONE, MOVE, REPORT, WorkstreamsCase

OWNER = "owner-token"


class Case(CommandCase, WorkstreamsCase):
    def written(self, moment):
        return clock.of(self.store, "acme").written(moment, "%Y-%m-%d %H:%M")

    def two(self):
        """A report of two tasks that are done, and a move of one. -> their tasks."""
        first, _ = self.given(REPORT)
        second, _ = self.given(self.there(1))
        third, _ = self.given(MOVE)
        self.agent.work()
        return first, second, third


class Command(Case):
    def test_without_any_it_says_how_one_begins(self):
        self.assertEqual(self.says("acme", "workstreams"), """\
acme has no workstream. Your agent begins one with a task that you hand to it, where that belongs \
to a matter that will bring more of them.
""")

    def test_it_lists_the_open_ones_with_their_tasks_and_then_the_finished_ones(self):
        first, second, third = self.two()
        now, called = self.written(self.clock.now), self.streams()[2]["called"]
        self.clock.now += 3600
        self.workstreams.finish("acme", 1, "page")
        self.assertEqual(self.says("acme", "workstreams"), f"""\
Workstreams of acme:

   2  Office move
      What has to be done before the move in May.
      Its last task was on {now}. Task: {third}.
      Its chat in Hermes: {called}
   1  Monthly report, finished on {self.written(self.clock.now)}

`jobos server autopilot acme move TASK 2` puts a task into one of them. In the place of the \
number, `new "TITLE"` begins another one and `alone` gives the task a chat of its own.
Times are acme's clock, UTC.
""")
        self.workstreams.reopen("acme", 1, "page")
        self.assertIn(f"Tasks: {second}, {first}.\n", self.says("acme", "workstreams"))
        self.workstreams.move("acme", self.task(), "Stock take", "page", new=True)
        self.assertEqual(self.says("acme", "workstreams").count("Its chat in Hermes: "), 2,
                         "the third has none before its first turn")

    def test_the_newest_ten_of_many_tasks_are_named(self):
        tasks = [self.task(f"Number {number}?") for number in range(12)]
        self.workstreams.move("acme", tasks[0], "Monthly report", "page", new=True)
        for task in tasks[1:]:
            self.workstreams.move("acme", task, 1, "page")
        named = ", ".join(map(str, tasks[:1:-1]))
        self.assertIn(f"Tasks: {named} and 2 more.\n", self.says("acme", "workstreams"))

    def test_what_an_agent_wrote_cannot_act_on_the_terminal(self):
        self.given(REPORT._replace(title="Report \x1b[2J now", covers="All\x07of it."))
        said = self.says("acme", "workstreams")
        self.assertNotIn("\x1b", said)
        self.assertNotIn("\x07", said)
        self.assertIn("Report \\x1b[2J now", said)

    def test_a_program_gets_all_of_it(self):
        self.two()
        self.assertEqual(json.loads(self.says("acme", "workstreams", "--json")),
                         {"workstreams": self.workstreams.told("acme")})

    def test_a_task_is_moved_in_one_step(self):
        task = self.task()
        self.assertEqual(self.says("acme", "move", task, "new", "Monthly report"),
                         f"Task {task} is in workstream 1, Monthly report.\n")
        self.workstreams.move("acme", self.task(), "Office move", "page", new=True)
        self.assertEqual(self.says("acme", "move", task, "2"),
                         f"Task {task} is in workstream 2, Office move.\n")
        self.assertEqual(self.says("acme", "move", task, "monthly report"),
                         f"Task {task} is in workstream 1, Monthly report.\n")
        self.assertEqual(self.says("acme", "move", task, "alone"),
                         f"Task {task} has a chat of its own.\n")
        self.assertEqual(self.place(task), (None, "you"))
        self.assertEqual([one["way"] for one in self.store.changes.listed("acme")
                          if one["what"] == "task_moved"],
                         ["command"] * 3 + ["page", "command"])

    def test_an_answer_that_is_typed_goes_where_the_task_was_moved_to(self):
        """A command has records of its own open, beside those of the server."""
        task, asks = self.given(REPORT, outcome={
            "outcome": "needs", "question": "Which sheet do you mean?", "hangs": "Where they go."})
        _, moves = self.given(MOVE)
        self.agent.work()
        self.says("acme", "move", task, "2")
        self.says("acme", "answer", asks, "The newest one.")
        [answer] = self.agent.work()
        self.assertEqual((answer.task, answer.chat), (task, self.chat(moves)))
        self.assertNotEqual(answer.chat, self.chat(asks))

    def test_a_part_is_moved_as_the_task_that_it_is_part_of(self):
        whole, part = self.task(), self.task()
        self.tasks.same("acme", part, whole, "page")
        self.assertEqual(self.says("acme", "move", part, "new", "Monthly report"),
                         f"Task {part} is part of task {whole}, and that is in workstream 1, "
                         "Monthly report.\n")

    def test_what_cannot_be_moved_is_refused_with_the_reason(self):
        task, _ = self.given(REPORT)
        for words, says in (((99, "1"), "no task of that number"),
                            ((task, "9"), "no workstream of that number or title"),
                            ((task, "new"), "needs a title"),
                            ((task, "1", "Monthly report"), "`new`"),
                            ((task, "new", "x" * 61), "61 characters")):
            with self.subTest(words=words):
                self.assertIn(says, self.fails("acme", "move", *words))
        [begun] = self.agent.begin()
        self.assertIn("Stop it first", self.fails("acme", "move", task, "alone"))

    def test_one_is_finished_opened_again_and_called_something_else(self):
        task, _ = self.given(REPORT)
        self.assertIn("Stop it first, or wait for its end",
                      self.fails("acme", "finish", "1"))
        self.agent.work()
        self.assertEqual(self.says("acme", "finish", "Monthly report"),
                         "Workstream 1, Monthly report, is finished. A task that belongs to it "
                         "opens it again.\n")
        self.assertEqual(self.streams()[1]["state"], "finished")
        self.assertEqual(self.says("acme", "reopen", "1"),
                         "Workstream 1, Monthly report, is open.\n")
        self.assertEqual(self.says("acme", "rename", "1", "Numbers for the board"),
                         "Workstream 1 is called Numbers for the board.\n")
        self.assertEqual(self.workstreams.place("acme", task)["title"], "Numbers for the board")

    def test_the_task_in_a_terminal_says_where_it_is(self):
        """Only where the agent of the job works tasks."""
        task, small, mine, nobody = self.task(), self.task(), self.task(), self.task()
        self.autopilot.hand_over("acme", task, None, "page")
        self.autopilot.hand_over("acme", small, None, "page")
        self.workstreams.placed("acme", task, REPORT)
        self.workstreams.placed("acme", small, ALONE)
        self.workstreams.move("acme", mine, 1, "page")
        for one, line in ((task, "Workstream: 1, Monthly report. Your agent put it there: \"It "
                                 "asks for the numbers of the report.\""),
                          (small, "Workstream: none, it has a chat of its own. Your agent said so: "
                                  "\"It belongs to nothing else.\""),
                          (mine, "Workstream: 1, Monthly report. You put it there."),
                          (nobody, "Workstream: none yet. Your agent is asked once you hand the "
                                   "task to it.")):
            with self.subTest(line=line):
                self.assertIn(f"{line}\n", self.shown_in_a_terminal(one))
        self.assertNotIn("Workstream", self.shown_in_a_terminal(self.task(job="globex"), "globex"))

    def test_beside_a_reply_stands_from_where_else_its_chat_has_tasks(self):
        """What was asked there, of the person alone perhaps, can stand in it."""
        first, _ = self.given(REPORT)
        draft = {"outcome": "draft", "reply": {"text": "They are in."}}
        says = "Your agent wrote this in a chat that also has tasks from {}. Look that nothing " \
               "of them is in it before you send it.\n"
        for number, title, names in (
                (1, "Office \x1b[2J move", '"Office \\x1b[2J move"'),
                (2, "", 'a chat without a title and "Office \\x1b[2J move"'),
                (3, "Purchasing",
                 '"Purchasing", a chat without a title and "Office \\x1b[2J move"'),
                (4, "Numbers", '"Numbers", "Purchasing", a chat without a title and 1 more')):
            with self.subTest(title=title):
                self.given(self.there(1), chat=f"19:{number}@thread.v2")
                task, _ = self.given(self.there(1), outcome=draft)
                self.agent.work()
                with self.store.transaction() as db:
                    db.execute("UPDATE conversations SET title = ? WHERE id = ?",
                               (title, f"19:{number}@thread.v2"))
                self.assertIn(says.format(names), self.shown_in_a_terminal(task))
        self.assertNotIn("also has tasks", self.shown_in_a_terminal(first))

    def shown_in_a_terminal(self, task, job="acme"):
        """What `jobos server task` prints."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                mock.patch.object(tasks_cli, "Store", lambda path: Store(path, clock=self.clock)):
            self.assertEqual(cli.main(["server", "task", job, str(task)]), 0)
        return out.getvalue()


class Rename(Case):
    def test_another_title_is_shown_and_told_and_changes_nothing_else(self):
        task, _ = self.given(REPORT)
        [turn] = self.agent.begin()
        name = turn.title
        before = self.streams()[1]
        self.assertEqual(self.workstreams.rename("acme", "monthly  REPORT", " Board  numbers ",
                                                 "page"), {**before, "title": "Board numbers"})
        self.assertEqual(self.store._one("SELECT title FROM autopilot_chats")["title"], name,
                         "Hermes has the chat under the name with which it began")
        self.agent.end(turn)
        self.given(self.there(1))
        [other] = self.agent.begin()
        self.assertEqual(other.chat, turn.chat)
        self.assertIn(("page", "workstream_renamed", "1"),
                      [(one["way"], one["what"], one["name"])
                       for one in self.store.changes.listed("acme")])

    def test_the_title_of_another_one_or_of_none_is_refused(self):
        self.two()
        for title, status, code in (("office move", 409, "taken"), ("", 400, "bad_request"),
                                    ("12", 400, "bad_request"), (None, 400, "bad_request"),
                                    ("x" * 61, 400, "too_long")):
            with self.subTest(title=title):
                self.refused(status, code, self.workstreams.rename, "acme", 1, title, "page")
        self.refused(404, "no_workstream", self.workstreams.rename, "acme", 9, "Board", "page")
        self.refused(404, "no_workstream", self.workstreams.rename, "globex", 1, "Board", "page")
        self.assertEqual(self.workstreams.rename("acme", 1, "Monthly Report", "page")["title"],
                         "Monthly Report", "its own title with other capitals is no other one's")
        made = self.store.changes.listed("acme")
        self.workstreams.rename("acme", 1, "Monthly Report", "page")
        self.assertEqual(self.store.changes.listed("acme"), made)


class Listening(Case):
    """A listener for the jobs, and the way to ask it."""

    def setUp(self):
        super().setUp()
        self.service = Service(self.store, Archive(self.root), OWNER, clock=self.clock)
        self.server = make_server(self.service)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.key, self.looks = (self.service.page.exchange(self.service.page.ticket(read_only))
                                for read_only in (False, True))

    def send(self, method, path, body=None, token=OWNER):
        """One request about a job: its status and its answer."""
        host, port = self.server.server_address[:2]
        headers = {"Authorization": f"Bearer {token}"}
        if token != OWNER and method == "POST":
            headers["Origin"] = f"http://{host}:{port}"
        connection = http.client.HTTPConnection(host, port, timeout=30)
        try:
            connection.request(method, f"/v1/owner/jobs/{path}",
                               body=None if body is None else json.dumps(body), headers=headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()


class Requests(Listening):
    """The addresses of the workstreams, as the page asks them."""

    def call(self, method, address="", body=None, **more):
        return self.send(method, f"acme/autopilot/workstreams{address}", body, **more)

    def test_the_list_is_what_the_records_tell(self):
        self.two()
        self.assertEqual(self.call("GET"), (200, {"workstreams": self.workstreams.told("acme")}))
        self.assertEqual(self.send("GET", "globex/autopilot/workstreams"),
                         (200, {"workstreams": []}))
        self.assertEqual(self.send("GET", "nobody/autopilot/workstreams")[0], 404)

    def test_a_task_is_moved_and_the_answer_says_where_it_is(self):
        task = self.task()
        status, answer = self.call("POST", "/move", {"task": task, "new": "Monthly report"})
        self.assertEqual((status, answer), (200, {"workstream": self.workstreams.place("acme",
                                                                                       task)}))
        self.assertEqual(answer["workstream"]["title"], "Monthly report")
        status, answer = self.call("POST", "/move", {"task": task, "to": None})
        self.assertEqual((status, answer["workstream"]["workstream"]), (200, None))
        status, answer = self.call("POST", "/move", {"task": task, "to": 1})
        self.assertEqual((status, answer["workstream"]["workstream"]), (200, 1))

    def test_a_body_that_does_not_say_where_to_moves_nothing(self):
        task = self.task()
        self.workstreams.move("acme", task, "Monthly report", "page", new=True)
        for body in ({"task": task}, {"task": task, "to": 1, "new": "Other"}, {"to": None},
                     {"task": task, "to": True}, {"task": task, "to": [1]},
                     {"task": task, "new": None}, {"task": task, "new": 7},
                     {"task": task, "to": None, "why": "x"}, {"task": [task], "to": None}):
            with self.subTest(body=body):
                self.assertIn(self.call("POST", "/move", body)[0], (400, 404))
        self.assertEqual(self.place(task), (1, "you"))
        self.assertEqual(len(self.streams()), 1)

    def test_one_is_called_something_else_finished_and_opened_again(self):
        self.two()
        for address, body, state, title in (
                ("/title", {"workstream": 1, "title": "Board"}, "open", "Board"),
                ("/finish", {"workstream": 1}, "finished", "Board"),
                ("/reopen", {"workstream": 1}, "open", "Board")):
            status, answer = self.call("POST", address, body)
            with self.subTest(address=address):
                self.assertEqual((status, answer["workstream"]), (200, self.streams()[1]))
                self.assertEqual((answer["workstream"]["state"], answer["workstream"]["title"]),
                                 (state, title))
        self.assertEqual(self.call("POST", "/finish", {"workstream": 9})[0], 404)
        self.assertEqual(self.call("POST", "/title", {"workstream": 1, "title": "Office move"})[0],
                         409)

    def test_the_page_may_do_so_where_its_key_may_change_something(self):
        self.two()
        task = self.task()
        asks = (("/move", {"task": task, "to": 2}), ("/title", {"workstream": 2, "title": "Rooms"}))
        for token, status in ((self.looks, 403), (self.key, 200)):
            self.assertEqual(self.call("GET", token=token)[0], 200)
            for address, body in asks:
                with self.subTest(address=address, status=status):
                    self.assertEqual(self.call("POST", address, body, token=token)[0], status)
        self.assertEqual([one["what"] for one in self.store.changes.listed("acme")
                          if one["way"] == "page"][:2], ["workstream_renamed", "task_moved"])

    def test_a_task_says_where_it_is(self):
        task = self.task()

        def told(job="acme", number=task):
            status, answer = self.send("GET", f"{job}/tasks/{number}")
            self.assertEqual(status, 200)
            return answer["task"].get("workstream")
        self.assertEqual(told(), {**dict.fromkeys(told()), "knows": []}, "nobody has said it")
        self.workstreams.move("acme", task, "Monthly report", "page", new=True)
        self.assertEqual(told(), {**self.workstreams.place("acme", task), "knows": []})
        self.autopilot.set("acme", on=False)
        self.assertEqual(told()["title"], "Monthly report")
        self.assertIsNone(told("globex", self.task(job="globex")),
                          "nothing is shown of it in a job that has no use for it")

    def test_a_program_that_asks_for_the_titles_has_read_of_the_tasks(self):
        """They are made of what others wrote. The page leaves no such line. One is left once the
        answer has gone out."""
        left = threading.Event()
        with mock.patch.object(self.store.reads, "leave",
                               side_effect=lambda *_: left.set()) as leave:
            self.call("GET")
            leave.assert_not_called()       # there is none to read
            self.two()
            self.call("GET", token=self.looks)
            leave.assert_not_called()
            self.call("GET")
            self.assertTrue(left.wait(30))
        self.assertEqual([call.args[2] for call in leave.call_args_list], ["tasks"])


if __name__ == "__main__":
    unittest.main()
