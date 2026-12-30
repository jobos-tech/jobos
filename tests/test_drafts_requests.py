"""The requests about a reply, asked of a real listener as an agent's tools and as the page ask."""

import re
import types
import unittest
from pathlib import Path

from jobos.server import page
from tests import test_server_tasks_api as served
from tests.replies_case import ASKED, REPLY, with_the_others
from tests.test_server_tasks import CHAT, said

SETTLE = f"{served.TASKS}/settle"


class RequestsCase(served.OwnerCase):
    def setUp(self):
        super().setUp()
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        with_the_others(self)

    def for_chat(self, task):
        status, answer = self.ask("GET", f"{served.TASKS}/{task}?as=chat")
        self.assertEqual(status, 200, answer)
        return answer

    def reply(self, task, **more):
        """The body with which an agent stores a reply to a task that it was given just now."""
        return {"tasks": [task], "outcome": "reply", "text": REPLY, "writer": "chat",
                "seen": self.for_chat(task)["seen"], **more}

    def key(self, read_only=False):
        """What the page sends with a request: its key, and the origin that a browser names."""
        access = self.service.page
        return {"token": access.exchange(access.ticket(read_only)), "headers": {
            "Origin": f"http://127.0.0.1:{self.server.server_address[1]}"}}


class Storing(RequestsCase):
    def test_a_reply_is_stored_and_shown_with_what_it_rests_on(self):
        task = self.filed(text=ASKED)
        given = self.for_chat(task)
        self.assertLessEqual({"tasks", "said", "seen", "stands", "drafts", "word"}, set(given))
        self.assertEqual(self.ask("POST", SETTLE, self.reply(
            task, to_do="send the list", by="2026-12-25",
            rests_on=[{"from": "chat", "quote": "the count of the north shelves"}])),
            (200, {"stored": [task], "left": [], "comes": "page"}))
        whole = self.one(task)
        self.assertEqual(whole, self.tasks.task("acme", task))
        [draft] = whole["drafts"]
        self.assertEqual((whole["state"], whole["to_do"], draft["text"], draft["writer"],
                          [one["quote"] for one in draft["rests_on"]]),
                         ("ready", "send the list", REPLY, "chat",
                          ["the count of the north shelves"]))
        given = self.for_chat(task)
        self.assertEqual(given["rests_on"], draft.pop("rests_on"))
        self.assertEqual(given["drafts"], [draft])

    def test_a_refusal_has_its_status_its_word_its_sentence_and_what_it_carries(self):
        task = self.filed(text=ASKED)
        body = self.reply(task)
        for more, expected in (({"text": "x" * 1501}, (400, "too_long")),
                               ({"tasks": [999]}, (404, "no_task")),
                               ({"writer": "unattended"}, (403, "unattended")),
                               ({"writer": "pass"}, (403, "not_here")),
                               ({"writer": "look", "look": 57}, (404, "no_look")),
                               ({"by": "2020-01-01"}, (400, "bad_day"))):
            self.unchanged(task, self.refused, expected, "POST", SETTLE, {**body, **more})
        self.deliver(served.read(said(6, "And the south ones?")))
        status, answer = self.ask("POST", SETTLE, body)
        self.assertEqual((status, answer["error"], [one["text"] for one in answer["said"]],
                          answer["seen"]),
                         (409, "went_on", ["And the south ones?"], self.for_chat(task)["seen"]))
        self.assertEqual(self.one(task)["state"], "new")

    def test_a_job_has_only_its_own_tasks(self):
        task = self.filed(text=ASKED)
        body = self.reply(task)
        for what, expected in (("globex", (404, "no_task")), ("nowhere", (404, "no_job"))):
            self.refused(expected, "POST", f"/v1/owner/jobs/{what}/tasks/settle", body)
        self.refused((404, "not_found"), "GET", f"/v1/owner/jobs/globex/tasks/{task}?as=chat")
        self.refused((404, "no_job"), "GET", f"/v1/owner/jobs/nowhere/tasks/{task}?as=chat")

    def test_a_task_is_given_in_one_other_way_and_no_third(self):
        task = self.filed()
        for query in ("?as=", "?as=text", "?as=CHAT"):
            self.assertEqual(self.refused((400, "bad_request"), "GET",
                                          f"{served.TASKS}/{task}{query}"),
                             "as must be chat, or be left out")

    def test_the_example_for_a_pass_stores_a_reply(self):
        """The lines of the guide, run as they stand there."""
        guide = Path(__file__).parents[1].joinpath("docs", "passes.md").read_text("utf-8")
        [example] = [lines for lines in re.findall(r"```python\n(.*?)```", guide, re.DOTALL)
                     if "settle" in lines]
        for number in range(1, 12):
            self.filed(number, chat="19:other@thread.v2")
        self.assertEqual(self.filed(12, text="As we count the returns apart, are these in?"), 12)
        found = {"context": types.SimpleNamespace(request=self.ask)}
        exec(example, found)
        self.assertEqual((found["status"], found["answer"]),
                         (200, {"stored": [12], "left": [], "comes": None}))
        [draft] = self.one(12)["drafts"]
        self.assertEqual((draft["writer"], draft["text"], draft["rests_on"][0]["quote"]),
                         ("package", "No, the returns are counted apart.",
                          "we count the returns apart"))

    def test_another_method_is_no_request(self):
        for method, path in (("GET", SETTLE), ("PUT", SETTLE), ("POST", SETTLE + "/x")):
            self.refused((404, "not_found"), method, path, {} if method == "POST" else None)


class WhoMayAsk(RequestsCase):
    def test_no_page_key_can_store_a_reply(self):
        """A reply is what an agent wrote. What the page sends can only be the person's word."""
        task = self.filed(text=ASKED)
        for read_only in (False, True):
            for path, body in ((SETTLE, self.reply(task)),
                               (SETTLE, {"tasks": [task], "outcome": "done", "writer": "chat"}),
                               (f"{served.TASKS}/{task}/draft", {"text": REPLY}),
                               (f"{served.TASKS}/{task}/card", {"card": "c", "state": "working"})):
                with self.subTest(path=path, read_only=read_only):
                    self.unchanged(task, self.refused, (403, "page_reads"), "POST", path, body,
                                   **self.key(read_only))
        self.assertEqual(self.tasks._all("SELECT * FROM drafts"), [])
        self.assertFalse(any(entry.path.fullmatch(SETTLE) for entry in page.CHANGES))

    def test_only_the_owner_asks(self):
        task = self.filed(text=ASKED)
        body = self.reply(task)
        for token in (None, "wrong", self.laptop_token):
            self.unchanged(task, self.refused, (401, "unauthorized"), "POST", SETTLE, body,
                           token=token)
        self.unchanged(task, self.refused, (403, "owner_is_local"), "POST", SETTLE, body,
                       headers={"X-Forwarded-For": "192.0.2.7"})

    def test_the_page_may_read_what_an_agent_is_given(self):
        task = self.filed(text=ASKED)
        status, answer = self.ask("GET", f"{served.TASKS}/{task}?as=chat", **self.key(True))
        self.assertEqual((status, answer["stands"]["state"]), (200, "new"))
        self.assertEqual(self.tasks.task("acme", task)["conversation"], CHAT)


if __name__ == "__main__":
    unittest.main()
