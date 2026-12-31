"""The requests of the page about the questions to the job's agent, asked of a real listener as the
page and a program of the owner ask them, and the questions of a server that runs as a whole. What
becomes of a question is in `tests/test_asking.py`."""

import http.client
import json
import threading
import time
import unittest
from unittest import mock

from jobos.server import app, page, run
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from tests.asking_case import Case, gone

OWNER = "owner-token"
QUESTIONS = "/v1/owner/jobs/acme/questions"
STOP = f"{QUESTIONS}/stop"


class Asked(Case):
    """A listener for the job `acme`, and the ways to ask it."""

    def setUp(self):
        super().setUp()
        self.service = Service(self.store, Archive(self.root), OWNER, clock=self.clock)
        self.service.asking = self.asking
        self.server = make_server(self.service)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.key, self.looks = (self.service.page.exchange(self.service.page.ticket(read_only))
                                for read_only in (False, True))

    def send(self, method, path, body=None, token=OWNER, origin=None):
        """One request: its status, its answer, and the head of the answer."""
        host, port = self.server.server_address[:2]
        headers = {"Authorization": f"Bearer {token}"}
        if token != OWNER and method == "POST":
            headers["Origin"] = origin or f"http://{host}:{port}"
        connection = http.client.HTTPConnection(host, port, timeout=30)
        try:
            connection.request(method, path, body=None if body is None else json.dumps(body),
                               headers=headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read()), response.headers
        finally:
            connection.close()

    def refused(self, expected, method, path, body=None, **more):
        status, answer, _ = self.send(method, path, body, **more)
        self.assertEqual((status, answer.get("error")), expected, answer)
        return answer


class Requests(Asked):
    def test_a_question_goes_to_the_agent_and_its_answer_is_there_to_be_looked_at(self):
        for token in (self.key, OWNER):
            with self.subTest(of_page=token != OWNER):
                status, told, _ = self.send("POST", QUESTIONS, {"question": "tell a"}, token=token)
                self.assertEqual((status, told["questions"][-1]["question"]), (201, "tell a"))
                self.over()
                status, told, _ = self.send("GET", QUESTIONS, token=token)
                self.assertEqual((status, told["questions"][-1]["answer"]), (200, "a"))
                self.assertEqual(sorted(told), ["chats", "forget", "hindered", "questions"])

    def test_stop_ends_it(self):
        self.send("POST", QUESTIONS, {"question": "wait a"}, token=self.key)
        self.waits()
        status, told, _ = self.send("POST", STOP, {"number": 1}, token=self.key)
        self.assertEqual(status, 200)
        self.assertIn(told["questions"][-1]["state"], ("stopping", "stopped"))
        self.assertEqual(self.over()["state"], "stopped")

    def test_a_sign_in_that_only_reads_sees_them_and_asks_nothing(self):
        """A question costs the person's plan."""
        self.answered("tell a")
        status, told, _ = self.send("GET", QUESTIONS, token=self.looks)
        self.assertEqual((status, told["questions"][-1]["answer"]), (200, "a"))
        self.refused((403, "read_only"), "POST", QUESTIONS, {"question": "tell b"},
                     token=self.looks)
        self.refused((403, "read_only"), "POST", STOP, {"number": 1}, token=self.looks)
        self.assertEqual(len(self.calls()), 1)

    def test_another_page_and_another_body_ask_nothing(self):
        self.refused((403, "other_origin"), "POST", QUESTIONS, {"question": "tell a"},
                     token=self.key, origin="http://example.com")
        self.refused((403, "page_sends"), "POST", QUESTIONS,
                     {"question": "tell a", "toolsets": "terminal"}, token=self.key)
        self.refused((403, "page_sends"), "POST", STOP, {"number": 1, "job": "globex"},
                     token=self.key)
        self.refused((400, "bad_question"), "POST", QUESTIONS, {}, token=self.key)
        self.assertEqual(self.calls(), [])

    def test_a_refusal_says_what_to_do(self):
        answer = self.refused((409, "hindered"), "POST", "/v1/owner/jobs/globex/questions",
                              {"question": "tell a"}, token=self.key)
        self.assertEqual(answer["does"], "jobos hermes install globex --profile globex")

    def test_a_job_that_is_not_there_and_another_way_of_asking_are_refused(self):
        self.refused((404, "no_job"), "GET", "/v1/owner/jobs/initech/questions")
        self.refused((404, "no_job"), "POST", "/v1/owner/jobs/initech/questions",
                     {"question": "tell a"})
        self.refused((404, "not_found"), "GET", STOP)
        self.refused((404, "not_found"), "PUT", QUESTIONS)
        self.refused((403, "page_reads"), "GET", STOP, token=self.key)

    def test_no_answer_is_kept_on_its_way(self):
        """The page's own header says so, also to a program with the owner token."""
        for token in (self.key, OWNER):
            for method, path, body in (("GET", QUESTIONS, None), ("POST", STOP, {"number": 7})):
                with self.subTest(method=method, of_page=token != OWNER):
                    _, _, headers = self.send(method, path, body, token=token)
                    self.assertEqual(headers["Cache-Control"], page.HEADERS["Cache-Control"])

    def test_the_log_has_the_address_and_no_word_of_a_question(self):
        with self.assertLogs("jobos.server", "INFO") as logged:
            self.send("POST", QUESTIONS, {"question": "tell Rutabaga"}, token=self.key)
            self.over()
            self.send("GET", QUESTIONS, token=self.key)
        lines = "\n".join(logged.output)
        self.assertIn(f"POST {QUESTIONS}", lines)
        self.assertNotIn("Rutabaga", lines)

    def test_a_change_of_the_job_is_not_noted_and_a_reading_is_the_agents_own(self):
        self.answered("tell a")
        self.send("GET", QUESTIONS)
        self.store.reads.write()
        self.assertEqual(self.store.reads.asked("acme", [0, 2_000_000_000])["agents"], [])
        self.assertEqual(self.store._all("SELECT * FROM changes", ()), [])

    def test_a_question_that_hangs_holds_up_no_other_request(self):
        for job in ("acme", "globex"):
            self.has("acme", "globex")
            self.on(job)
            with mock.patch.object(self.asking, "_unfit", return_value=""):
                self.asking.begin(job, "deaf")
                self.until(lambda: len(self.calls()) == (1 if job == "acme" else 2))
        began = time.monotonic()
        for _ in range(20):
            self.assertEqual(self.send("GET", "/v1/owner/jobs")[0], 200)
            self.assertEqual(self.send("GET", QUESTIONS, token=self.key)[0], 200)
        self.assertLess(time.monotonic() - began, 5)
        self.refused((409, "asking"), "POST", QUESTIONS, {"question": "tell b"})


class Serving(Case):
    """`run.serve`, with a question that is under way."""

    SETTLES = 1.0

    def test_a_server_that_ends_takes_the_question_with_it(self):
        (self.dirs.config / "server.json").write_text(json.dumps(
            {"listen": "127.0.0.1:0", "min_free_gb": 0, "transcribe": {"engine": "off"},
             "screen_text": {"engine": "off"}}))
        stop, ready, kept = threading.Event(), threading.Event(), []
        made = app.Service.__init__

        def init(service, *given, **more):
            made(service, *given, **more)
            kept.append(service)
        with mock.patch.object(app.Service, "__init__", init):
            thread = threading.Thread(target=run.serve, args=(self.dirs, None, stop, ready))
            thread.start()
            self.addCleanup(thread.join, 60)
            self.addCleanup(stop.set)
            self.assertTrue(ready.wait(60))
        [service] = kept
        service.store.add_job("acme")
        service.asking.begin("acme", "deaf")
        self.waits()
        self.assertGreaterEqual(len(self.pids()), 2)
        stop.set()
        thread.join(60)
        self.assertFalse(thread.is_alive())
        self.assertTrue(all(map(gone, self.pids("jobos"))), "they are gone when the server is")
        self.all_gone(self.that_end())


if __name__ == "__main__":
    unittest.main()
