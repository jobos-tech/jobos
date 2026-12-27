"""What a page key asks for the page's view of tasks. It reads the list of a job's tasks, one
task, and the state of the job's readers, each with `GET` and from this computer. Of the requests
that change a task it makes the one that dismisses it (`tests/test_page_changes.py`). Asked of a
real listener, as the page asks."""

import unittest

from jobos.server import page
from tests import test_server_tasks_api as served
from tests.test_server_tasks import listed, read, said

TASKS = "/v1/owner/jobs/acme/tasks"
READER = "/v1/owner/jobs/acme/reader"
SENTENCE = "Chrome is closed or the extension is not connected."


class WithAPageKey(served.OwnerCase):
    """The job `acme` has a task, a conversation whose unread mark was lost, and a reader
    whose last three deliveries failed. A browser is signed in to the page."""

    def setUp(self):
        super().setUp()
        self.task = self.filed()
        self.deliver(read(said(6, "And the chart, please."), mark="lost"),
                     **{"list": [listed()]})
        for _ in range(3):
            self.deliver(ok=False, error="not_connected", detail=SENTENCE)
        self.key = self.page_key()

    def test_the_key_reads_the_state_of_a_jobs_readers(self):
        status, answer = self.ask("GET", READER, token=self.key)
        self.assertEqual((status, answer), self.ask("GET", READER), "as the owner is answered")
        self.assertEqual(status, 200)
        self.assertEqual([(reader["client"], reader["error"], reader["detail"], reader["failed"])
                          for reader in answer["readers"]],
                         [(self.laptop.id, "not_connected", SENTENCE, 3)])
        self.assertEqual([event["kind"] for event in answer["events"]],
                         ["failing", "mark_lost"])
        status, answer = self.ask("GET", READER + "?events=1", token=self.key)
        self.assertEqual((status, [event["kind"] for event in answer["events"]]),
                         (200, ["failing"]), "the key asks for a number of events as well")
        self.assertEqual(self.ask("GET", "/v1/owner/jobs/globex/reader", token=self.key),
                         (200, {"readers": [], "events": []}))
        self.refused((404, "no_job"), "GET", "/v1/owner/jobs/nowhere/reader", token=self.key)
        self.refused((400, "bad_request"), "GET", READER + "?events=0", token=self.key)

    def test_the_key_reads_what_the_view_of_tasks_asks_for(self):
        for path in (TASKS + "?state=open", f"{TASKS}/{self.task}", READER + "?events=10"):
            status, answer = self.ask("GET", path, token=self.key)
            self.assertEqual((status, answer), self.ask("GET", path), path)
            self.assertEqual(status, 200, path)

    def test_the_key_reads_the_state_of_the_readers_on_this_computer_only(self):
        port = self.server.server_address[1]
        for headers in ({"X-Forwarded-For": "192.0.2.7"}, {"Forwarded": "for=192.0.2.7"},
                        {"Host": f"example.com:{port}"}):
            why = self.refused((403, "page_is_local"), "GET", READER, token=self.key,
                               headers=headers)
            self.assertNotIn(SENTENCE, why)

    def test_the_key_asks_for_the_state_of_the_readers_with_get_alone(self):
        self.assertTrue(page.reads("GET", READER))
        for method in ("POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "get"):
            self.assertFalse(page.reads(method, READER), method)
        before = self.tasks.reader("acme"), self.tasks.events("acme")
        for method in ("POST", "PUT"):
            self.refused((403, "page_reads"), method, READER, {"events": 1}, token=self.key)
        self.assertEqual((self.tasks.reader("acme"), self.tasks.events("acme")), before)

    def test_the_key_reads_nothing_beside_the_state_of_the_readers(self):
        for path in (READER + "/", READER + "/events", READER + "s", READER + "\n",
                     "/v1/owner/jobs//reader", "/v1/owner/jobs/a/b/reader", "/v1/owner/reader",
                     "/v1/owner/jobs/acme/reader/plan", "/v1/reader/plan", "/v1/reader/pass"):
            self.assertFalse(page.reads("GET", path), path)
        for path in (READER + "/", READER + "/events", READER + "s"):
            self.refused((403, "page_reads"), "GET", path, token=self.key)
        # A key is no client's token: it neither asks for a reader's plan nor delivers.
        self.refused((401, "unauthorized"), "GET", "/v1/reader/plan?source=teams",
                     token=self.key)
        self.refused((401, "unauthorized"), "POST", "/v1/reader/pass", {"source": "teams"},
                     token=self.key)

    def test_of_the_three_requests_that_change_a_task_the_key_makes_the_one_that_dismisses_it(self):
        one = f"{TASKS}/{self.task}"
        page_of_the_server = {"Origin": f"http://127.0.0.1:{self.server.server_address[1]}"}
        for what, body, methods in (
                ("draft", {"text": "Written by another."}, ("POST", "PUT", "GET")),
                ("close", {"why": "dismissed"}, ("PUT", "GET")),
                ("card", {"card": "card-9", "state": "working"}, ("POST", "PUT", "GET"))):
            for method in methods:
                self.unchanged(self.task, self.refused, (403, "page_reads"), method,
                               f"{one}/{what}", None if method == "GET" else body,
                               token=self.key, headers=page_of_the_server)
        self.assertEqual(self.one(self.task)["state"], "new")
        status, answer = self.change(self.task, "close", {"why": "dismissed"}, token=self.key,
                                     headers=page_of_the_server)
        self.assertEqual((status, answer["task"]["why"]), (200, "dismissed"))
        self.assertEqual(self.change(self.task, "draft", {"text": "Too late."})[0], 409)


if __name__ == "__main__":
    unittest.main()
