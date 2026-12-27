"""What the page may change, and how the listener hands the owner's requests to the modules that
answer them. Asked of a real listener, as the page and a program of the owner ask."""

import argparse
import contextlib
import io
import unittest
from unittest import mock

from jobos.server import app, cli, tasks_api, text_api
from jobos.server.refused import Refused
from tests import test_server_tasks_api as served


def refusing(*_):
    """What a module does with a request that it knows and does not carry out."""
    raise Refused(409, "changed_since", "somebody changed it since", revision=7, by=["page"])


class TheOwnersFunctions(served.AddressCase):
    """`app.OWNERS`, the functions of other modules that answer the owner's addresses."""

    def setUp(self):
        super().setUp()
        self.asked = []

    def function(self, name, answer):
        """One such function, which notes that it was asked and gives `answer`."""
        def owner(handler, method, path, query):
            self.asked.append((name, handler.service is self.service, method, path, query))
            return answer
        return owner

    def test_what_one_refuses_has_its_status_its_word_its_sentence_and_what_it_carries(self):
        with mock.patch.object(app, "OWNERS", (refusing,)):
            self.assertEqual(self.ask("GET", "/v1/owner/things"), (409, {
                "error": "changed_since", "message": "somebody changed it since",
                "revision": 7, "by": ["page"]}))

    def test_they_are_asked_in_their_order_and_the_first_answer_holds(self):
        functions = (self.function("first", None), self.function("second", (202, {"by": 2})),
                     self.function("third", (200, {"by": 3})))
        with mock.patch.object(app, "OWNERS", functions):
            self.assertEqual(self.ask("POST", "/v1/owner/things?of=acme&of=globex", {}),
                             (202, {"by": 2}))
        request = (True, "POST", "/v1/owner/things", "of=acme&of=globex")
        self.assertEqual(self.asked, [("first", *request), ("second", *request)])

    def test_none_is_asked_for_a_request_that_is_not_the_owners(self):
        with mock.patch.object(app, "OWNERS", (self.function("first", (200, {})),)):
            for token in (None, "wrong", self.laptop_token):
                self.refused((401, "unauthorized"), "GET", "/v1/owner/things", token=token)
            self.refused((403, "owner_is_local"), "GET", "/v1/owner/things",
                         headers={"X-Forwarded-For": "192.0.2.7"})
            self.refused((404, "not_found"), "GET", "/v1/things")
        self.assertEqual(self.asked, [])

    def test_an_address_that_none_of_them_knows_is_answered_by_what_comes_after_them(self):
        functions = (self.function("first", None), self.function("second", None))
        with mock.patch.object(app, "OWNERS", functions):
            self.assertEqual(self.refused((404, "not_found"), "GET", "/v1/owner/things"),
                             "there is nothing at this address")
            self.assertEqual(self.ask("POST", "/v1/owner/page-ticket")[0], 201)
        self.assertEqual([name for name, *_ in self.asked], ["first", "second"] * 2)

    def test_the_tasks_are_asked_first_and_the_words_of_the_screens_second(self):
        self.assertEqual(app.OWNERS[:2], (tasks_api.owner, text_api.owner))


class TheCommands(unittest.TestCase):
    def run_command(self, function):
        """The status of a command that is guarded as those of `jobos server` are, and what it
        says on stderr."""
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            return cli._guarded(function)(argparse.Namespace()), err.getvalue()

    def test_a_command_says_the_sentence_of_a_refusal_as_one_line(self):
        def failing(_):
            raise ValueError("somebody changed it since")
        self.assertEqual(self.run_command(refusing), (1, "jobos: somebody changed it since\n"))
        self.assertEqual(self.run_command(refusing), self.run_command(failing))


if __name__ == "__main__":
    unittest.main()
