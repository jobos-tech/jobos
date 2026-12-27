"""What the page may change, and how the listener hands the owner's requests to the modules that
answer them. Asked of a real listener, as the page and a program of the owner ask."""

import argparse
import contextlib
import io
import unittest
from unittest import mock

from jobos.server import app, cli, page, tasks_api, text_api
from jobos.server.refused import Refused
from tests import test_server_tasks_api as served
from tests.test_server_tasks import Clock

HOUR = 3600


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


class AKeyThatChangesNothing(unittest.TestCase):
    """The two kinds of tickets and keys as the server holds them. Nothing listens here."""

    def setUp(self):
        self.clock = Clock()
        self.access = page.Access(self.clock)

    def key(self, **asked):
        return self.access.exchange(self.access.ticket(**asked))

    def test_a_ticket_for_a_read_only_key_gives_no_other_one(self):
        ticket = self.access.ticket(read_only=True)
        key = self.access.exchange(ticket)
        self.assertEqual((self.access.holds(key), self.access.may_change(key)), (True, False))
        self.assertIsNone(self.access.exchange(ticket), "it is good once, as the other kind is")
        other = self.key()
        self.assertEqual((self.access.may_change(other), self.access.may_change(key)),
                         (True, False), "each key goes by its own ticket")
        another = self.key(read_only=True)
        self.assertEqual((self.access.may_change(other), self.access.may_change(another)),
                         (True, False))

    def test_a_ticket_that_says_nothing_of_it_gives_a_key_that_may_change(self):
        for asked in ({}, {"read_only": False}):
            self.assertTrue(self.access.may_change(self.key(**asked)), asked)

    def test_what_is_no_key_that_is_good_now_changes_nothing(self):
        ticket, key, other = self.access.ticket(), self.key(), page.Access(self.clock)
        for wrong in ("", "key", ticket, key[:-1], key + "A", "\u00e9",
                      other.exchange(other.ticket())):
            self.assertFalse(self.access.may_change(wrong), wrong)
        self.clock.now += 12 * HOUR - 1
        self.assertTrue(self.access.may_change(key))
        self.clock.now += 2
        self.assertFalse(self.access.may_change(key), "it ran out")
        self.clock.now -= 2
        self.assertFalse(self.access.may_change(key), "and was forgotten")

    def test_both_kinds_are_good_for_two_minutes_and_for_twelve_hours(self):
        for read_only in (False, True):
            with self.subTest(read_only=read_only):
                early = self.access.ticket(read_only)
                late = self.access.ticket(read_only)
                self.clock.now += 119
                key = self.access.exchange(early)
                self.clock.now += 2
                self.assertIsNone(self.access.exchange(late))
                self.clock.now += 12 * HOUR - 3
                self.assertTrue(self.access.holds(key))
                self.clock.now += 2
                self.assertFalse(self.access.holds(key))

    def test_the_question_compares_every_key_in_constant_time(self):
        key, _, _ = self.key(), self.key(read_only=True), self.key()
        with mock.patch.object(page.hmac, "compare_digest",
                               wraps=page.hmac.compare_digest) as compared:
            self.assertTrue(self.access.may_change(key))
            self.assertFalse(self.access.may_change("another"))
        self.assertEqual(compared.call_count, 6)


class SigningIn(served.AddressCase):
    """The owner's request for a ticket, and the exchange that says which kind the key is."""

    TICKET, SESSION = "/v1/owner/page-ticket", "/v1/page/session"

    def session(self, body=None):
        """The answer of the exchange for a ticket that was asked for with `body`."""
        status, answer = self.ask("POST", self.TICKET, body)
        self.assertEqual((status, sorted(answer)), (201, ["expires_in", "ticket"]), answer)
        status, answer = self.ask("POST", self.SESSION, {"ticket": answer["ticket"]}, token=None)
        self.assertEqual((status, sorted(answer)), (201, ["changes", "expires_in", "key"]), answer)
        self.assertEqual(answer["expires_in"], 12 * HOUR)
        self.assertIs(self.service.page.may_change(answer["key"]), answer["changes"])
        return answer

    def test_the_exchange_says_whether_the_key_may_change_something(self):
        for body, changes in ((None, True), ({}, True), ({"read_only": False}, True),
                              ({"read_only": True}, False)):
            with self.subTest(body=body):
                answer = self.session(body)
                self.assertIs(answer["changes"], changes)
                self.assertEqual(self.ask("GET", "/v1/owner/jobs", token=answer["key"])[0], 200,
                                 "both kinds read")

    def test_a_request_for_a_ticket_that_says_something_else_gets_none(self):
        """A word that is spelled wrong would otherwise give a key that changes something to a
        person who asked for one that does not."""
        for body in ({"read_only": 1}, {"read_only": 0}, {"read_only": None},
                     {"read_only": "true"}, {"read_only": [True]}, {"readonly": True},
                     {"read-only": True}, {"read_only": True, "job": "acme"},
                     {"read_only": False, "job": "acme"}):
            with self.subTest(body=body), \
                    mock.patch.object(self.service.page, "ticket") as given:
                said = self.refused((400, "bad_request"), "POST", self.TICKET, body)
                self.assertIn("read_only", said)
                self.assertEqual(given.call_count, 0)
        for body in (b"read_only", b"[true]", b"true"):
            self.refused((400, "bad_json"), "POST", self.TICKET, body)
        self.refused((413, "too_large"), "POST", self.TICKET,
                     served.padded({"read_only": True}, 64 * 1024 + 1))

    def test_a_ticket_for_a_read_only_key_is_exchanged_once_and_for_nothing_else(self):
        """Whatever the browser says of the key that it wants."""
        _, given = self.ask("POST", self.TICKET, {"read_only": True})
        asked = {"ticket": given["ticket"], "read_only": False, "changes": True}
        status, answer = self.ask("POST", self.SESSION, asked, token=None)
        self.assertEqual((status, answer["changes"]), (201, False))
        self.refused((403, "bad_ticket"), "POST", self.SESSION, asked, token=None)


if __name__ == "__main__":
    unittest.main()
