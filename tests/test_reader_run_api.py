"""The two requests with which a reader asks for its plan and delivers what it read."""

import unittest
from unittest import mock

from jobos.client import api as client_api
from jobos.client.api import Api, Refused, Unreachable
from jobos.server import tasks, tasks_api
from tests.reader_run_support import Served
from tests.test_server_tasks import CHAT, SINCE, delivery, listed, read, said


class TheTwoRequests(Served):
    def setUp(self):
        super().setUp()
        self.client, token = self.computer()
        self.reader = self.api(token)

    def refused(self, ask, *arguments):
        with self.assertRaises(Refused) as caught:
            ask(*arguments)
        return caught.exception.status, caught.exception.error

    def test_the_plan_is_what_the_server_knows_of_the_chats_of_the_computers_job(self):
        self.assertEqual(self.reader.reader_plan("teams"),
                         {"since": 0, "known": {}, "force": [], "limits": tasks.LIMITS,
                          "front": 0, "say": []})
        self.tasks.file("acme", self.client.id, delivery(read(said(5)), list=[listed()]))
        plan = self.reader.reader_plan("teams")
        self.assertEqual(plan["since"], SINCE)
        self.assertEqual(plan["known"][CHAT]["last"], str(SINCE + 5))

    def test_what_a_pass_read_is_filed_and_the_answer_says_what_came_of_it(self):
        answer = self.reader.reader_pass(delivery(read(said(5), said(6)), list=[listed()]))
        self.assertEqual(answer, {"ok": True, "filed": 2, "closed": 0})
        self.assertEqual([task["message"] for task in self.tasks.tasks("acme")],
                         [str(SINCE + 6), str(SINCE + 5)])
        [health] = self.tasks.reader("acme")
        self.assertEqual((health["client"], health["error"]), (self.client.id, ""))

    def test_a_delivery_that_is_sent_again_files_nothing_twice(self):
        """A request whose connection had gone stale is sent a second time."""
        made = delivery(read(said(5)))
        self.assertEqual(self.reader.reader_pass(made)["filed"], 1)
        self.assertEqual(self.reader.reader_pass(made)["filed"], 0)

    def test_what_the_server_refuses_comes_with_its_word(self):
        self.assertEqual(self.refused(self.reader.reader_plan, "another"), (400, "bad_request"))
        self.assertEqual(self.refused(self.reader.reader_pass, delivery(names=())),
                         (400, "bad_request"))
        self.assertEqual(self.refused(self.api("wrong").reader_plan, "teams"),
                         (401, "unauthorized"))
        self.store.revoke(self.client.id)
        self.assertEqual(self.refused(self.reader.reader_plan, "teams"), (410, "revoked"))
        self.assertEqual(self.refused(self.reader.reader_pass, delivery()), (410, "revoked"))

    def test_the_name_of_an_application_stays_one_value_of_the_question(self):
        with mock.patch.object(Api, "_send", return_value=(200, b"{}")) as sent:
            self.reader.reader_plan("a/b &source=teams#c")
        self.assertEqual(sent.call_args.args[:3],
                         ("GET", "/v1/reader/plan?source=a%2Fb%20%26source%3Dteams%23c", None))

    def test_a_server_that_is_away_is_unreachable(self):
        away = Api("http://127.0.0.1:9", "token", timeout=2)
        for ask, argument in ((away.reader_plan, "teams"), (away.reader_pass, delivery())):
            with self.assertRaises(Unreachable):
                ask(argument)

    def padded(self, size):
        """A delivery whose body is exactly `size` bytes long."""
        made = delivery(padding="")
        made["padding"] = "x" * (size - len(client_api.encoded(made)))
        self.assertEqual(len(client_api.encoded(made)), size)
        return made

    def test_the_limit_of_a_delivery_is_the_servers(self):
        self.assertEqual(client_api.PASS_BYTES, tasks_api.PASS_BYTES)
        whole = self.padded(client_api.PASS_BYTES)
        self.assertEqual(self.reader.reader_pass(whole)["ok"], True)
        self.assertEqual(self.refused(self.reader.reader_pass,
                                      self.padded(client_api.PASS_BYTES + 1)),
                         (413, "too_large"))

    def test_what_is_measured_is_what_is_sent(self):
        """A body is held against the limit before it is sent, so both have to be one."""
        made = delivery(read(said(5, "21 \N{DEGREE SIGN} \N{WAVING HAND SIGN}")))
        with mock.patch.object(Api, "_send", return_value=(200, b"{}")) as sent:
            self.reader.reader_pass(made)
        method, path, body, headers = sent.call_args.args
        self.assertEqual((method, path, body),
                         ("POST", "/v1/reader/pass", client_api.encoded(made)))
        self.assertEqual(headers["Content-Type"], "application/json")


if __name__ == "__main__":
    unittest.main()
