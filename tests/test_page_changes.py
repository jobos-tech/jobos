"""What the page may change, and how the listener hands the owner's requests to the modules that
answer them. Asked of a real listener, as the page and a program of the owner ask."""

import argparse
import contextlib
import http.client
import io
import json
import re
import unittest
from unittest import mock

from jobos.server import app, cli, deletion, page, tasks_api, text_api
from jobos.server.refused import Refused
from tests import test_server_tasks_api as served
from tests.test_server_tasks import Clock

HOUR = 3600
DISMISSED = {"why": "dismissed"}
TASKS = "/v1/owner/jobs/acme/tasks"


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
        self.assertEqual((status, sorted(answer)),
                         (201, ["at_login", "changes", "expires_in", "key"]), answer)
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


class PageCase(served.OwnerCase):
    """The job `acme` has a task, and a browser is signed in to the page of the server that
    listens here, with a key that may change something."""

    def setUp(self):
        super().setUp()
        self.task = self.filed()
        self.key = self.page_key()
        self.own = {"Origin": f"http://127.0.0.1:{self.server.server_address[1]}"}

    def looking(self):
        """A key that changes nothing."""
        return self.service.page.exchange(self.service.page.ticket(read_only=True))

    def close(self, body=None, task=None, **more):
        """The request that closes a task, as the page sends it unless `more` says otherwise."""
        given = {"token": self.key, "headers": self.own, **more}
        return self.change(task or self.task, "close", DISMISSED if body is None else body, **given)

    def turned_away(self, expected, body=None, **more):
        """That this request is refused with this status and word, and that the task stays as it
        was. Returns the sentence."""
        status, answer = self.unchanged(self.task, self.close, body, **more)
        self.assertEqual((status, answer.get("error")), expected, answer)
        self.assertEqual(set(answer), {"error", "message"})
        return answer["message"]

    def by_the_owner(self, body=None, **more):
        """The same request for another task that waits, with the owner token. -> its status and
        its answer, and in the records the task as it then is."""
        number = 100 + len(self.tasks.tasks("acme"))
        task = self.filed(number, chat=f"19:{number}@thread.v2")
        status, answer = self.close(body, task, token=served.OWNER, **more)
        return status, answer, self.tasks.task("acme", task)


class TheOneChange(PageCase):
    """What the second list has: a task is closed as dismissed."""

    def test_a_key_that_may_change_closes_a_task_and_is_answered_as_the_owner_is(self):
        self.clock.now += 60
        status, answer = self.close()
        self.assertEqual((status, set(answer), set(answer["task"])), (200, {"task"}, served.LISTED))
        [closed] = self.tasks.tasks("acme", "closed")
        self.assertEqual(answer["task"], closed)
        self.assertEqual((closed["id"], closed["why"], closed["note"], closed["closed"]),
                         (self.task, "dismissed", "", self.clock.now))
        status, theirs, task = self.by_the_owner()
        self.assertEqual((status, set(theirs["task"]), task["why"]),
                         (200, served.LISTED, "dismissed"))

    def test_the_page_closes_a_task_as_dismissed_or_done_and_sends_no_other_body(self):
        """The owner token keeps the whole body that the request takes."""
        only = ('from the page this request takes `{"why": "dismissed"}` or `{"why": "done"}` '
                "and nothing else")
        for body, theirs in (
                ({"why": "no_reply"}, (200, "no_reply")),
                ({"why": "dismissed", "note": "Not for me."}, (200, "dismissed")),
                ({"why": "dismissed", "note": ""}, (200, "dismissed")),
                ({"why": "dismissed", "client": "c_1"}, (400, "bad_request")),
                ({}, (400, "bad_request")), (b"", (400, "bad_request")),
                ({"note": "Not for me."}, (400, "bad_request")),
                ({"why": None}, (400, "bad_request")), ({"why": "Dismissed"}, (400, "bad_request")),
                ({"why": ["dismissed"]}, (400, "bad_request"))):
            with self.subTest(body=body):
                self.assertEqual(self.turned_away((403, "page_sends"), body), only)
                status, answer, task = self.by_the_owner(body)
                self.assertEqual((status, answer.get("error") or task["why"]), theirs)

    def test_a_body_that_the_listener_refuses_is_refused_as_everywhere(self):
        long = served.padded(DISMISSED, 64 * 1024 + 1)
        for body, refusal, says in (
                (["dismissed"], (400, "bad_json"), "the request is not a JSON object"),
                ([], (400, "bad_json"), "the request is not a JSON object"),
                (b'"dismissed"', (400, "bad_json"), "the request is not a JSON object"),
                (b"why=dismissed", (400, "bad_json"), "the request is not JSON"),
                (long, (413, "too_large"), "this request is at most 64 KiB")):
            with self.subTest(body=body[:20]):
                self.assertEqual(self.turned_away(refusal, body), says)
                status, answer, task = self.by_the_owner(body)
                self.assertEqual((status, answer["error"], answer["message"], task["state"]),
                                 (*refusal, says, "new"))
        self.assertEqual(self.close(long[:-1])[0], 200, "one byte less is taken")

    def test_a_task_that_is_not_there_is_said_as_to_the_owner(self):
        for task, job, refusal in ((999, "acme", (404, "not_found")),
                                   (self.task, "globex", (404, "not_found")),
                                   (self.task, "nowhere", (404, "no_job"))):
            for token in (self.key, served.OWNER):
                status, answer = self.close(task=task, job=job, token=token)
                self.assertEqual((status, answer["error"]), refusal, (task, job))
        self.assertEqual(self.one(self.task)["state"], "new")


class TheFiveChecks(PageCase):
    """What every change from the page passes, in the order of the checks: the first one that
    fails answers."""

    ELSEWHERE = ({"X-Forwarded-For": "192.0.2.7"}, {"Forwarded": "for=192.0.2.7"},
                 {"Host": "example.com"}, {"Host": "127.0.0.1"}, {"Host": "192.0.2.7:{port}"},
                 {"Host": "example.com:{port}"})

    def test_a_request_from_elsewhere_is_refused_before_anything_else_is_looked_at(self):
        port = self.server.server_address[1]
        for change in self.ELSEWHERE:
            headers = {name: value.format(port=port) for name, value in change.items()}
            with self.subTest(headers=headers):
                self.turned_away((403, "page_is_local"), headers={**self.own, **headers})
                self.turned_away((403, "page_is_local"), {"why": "no_reply"}, token=self.looking(),
                                 headers=headers)
                self.refused((403, "page_is_local"), "POST", "/v1/owner/stop", token=self.key,
                             headers=headers)
        # The owner's own rule asks where the request came from, and not for a name.
        for headers, theirs in (({"Host": "example.com"}, 200), ({"Forwarded": "for=x"}, 403)):
            self.assertEqual(self.by_the_owner(headers=headers)[0], theirs)

    def test_every_other_address_of_the_owner_is_refused_also_with_the_right_body(self):
        """The owner token is bound by neither list: with it each of them is answered as before,
        with the status that stands beside it here."""
        self.service.deletions = deletion.Deletions(self.store, self.service.archive, None,
                                                    self.root)
        others = {"/v1/owner/jobs": 400, "/v1/owner/invites": 404, "/v1/owner/stop": 200,
                  "/v1/owner/nothing": 404, "/v1/owner/page-ticket": 400,
                  f"/v1/owner/clients/{self.laptop.id}/revoke": 200,
                  "/v1/owner/jobs/acme/notes": 400, "/v1/owner/jobs/acme/deletions": 400,
                  TASKS: 404, f"{TASKS}/{self.task}": 404, f"{TASKS}/{self.task}/draft": 400,
                  f"{TASKS}/{self.task}/card": 400, f"{TASKS}/{self.task}/closed": 404,
                  f"{TASKS}/{self.task}/close/": 404, f"{TASKS}/{self.task}/close/again": 404,
                  f"{TASKS}//close": 404, f"/v1/owner/jobs/a/b/tasks/{self.task}/close": 404,
                  f"/v1/owner/tasks/{self.task}/close": 404}
        for path in others:
            with self.subTest(path=path):
                said = self.unchanged(self.task, self.refused, (403, "page_reads"), "POST", path,
                                      DISMISSED, token=self.key, headers=self.own)
                self.assertEqual(said, "a page key opens what the page shows and changes, and "
                                       "nothing else")
        self.assertFalse(self.service.stopping.is_set())
        self.assertIsNone(self.store.client(self.laptop.id).revoked_at)
        for path, status in others.items():
            self.assertEqual(self.ask("POST", path, DISMISSED)[0], status, path)

    def test_a_change_by_get_or_put_is_refused_whatever_the_body(self):
        path = f"{TASKS}/{self.task}/close"
        for method in ("GET", "PUT"):
            for body in (DISMISSED, None):
                self.unchanged(self.task, self.refused, (403, "page_reads"), method, path, body,
                               token=self.key, headers=self.own)
            self.refused((404, "not_found"), method, path, DISMISSED)

    def test_a_read_only_key_reads_everything_and_changes_nothing(self):
        key = self.looking()
        self.assertEqual(self.turned_away((403, "read_only"), token=key),
                         "this browser was signed in with `jobos server page --read-only`, which "
                         "changes nothing")
        for path in ("/v1/owner/jobs", "/v1/owner/clients", TASKS, f"{TASKS}/{self.task}",
                     "/v1/owner/jobs/acme/reader", "/v1/owner/jobs/acme/timeline",
                     "/v1/owner/jobs/acme/meetings", "/v1/owner/jobs/acme/search?words=report",
                     "/v1/owner/jobs/acme/text", "/v1/owner/jobs/acme/changes"):
            status, answer = self.ask("GET", path, token=key)
            self.assertEqual((status, answer), self.ask("GET", path, token=self.key), path)
            self.assertEqual(status, 200, path)
        self.assertEqual(self.close()[0], 200, "the key of another browser may")

    def test_a_change_without_an_origin_with_null_and_from_another_port_is_refused(self):
        """And one from another host, by another scheme or with more than an origin. A read is
        asked for none of it."""
        port = self.server.server_address[1]
        for origin in (None, "", "null", f"http://127.0.0.1:{port + 1}", "http://127.0.0.1",
                       f"http://example.com:{port}", "http://example.com",
                       f"http://localhost:{port}", f"http://[::1]:{port}",
                       f"https://127.0.0.1:{port}", f"127.0.0.1:{port}", f"//127.0.0.1:{port}",
                       f"http://127.0.0.1:{port}/", f"http://user@127.0.0.1:{port}",
                       f"http://127.0.0.1:{port}.example.com",
                       f"http://127.0.0.1:{port} http://example.com",
                       f"http://example.com http://127.0.0.1:{port}"):
            headers = {} if origin is None else {"Origin": origin}
            with self.subTest(origin=origin):
                self.assertEqual(self.turned_away((403, "other_origin"), headers=headers),
                                 "a change is taken from the server's own page only")
                self.assertEqual(self.ask("GET", TASKS, token=self.key, headers=headers)[0], 200)
                self.assertEqual(self.by_the_owner(headers=headers)[0], 200)

    def test_an_origin_in_capitals_is_the_same_origin_and_each_name_has_its_own(self):
        port = self.server.server_address[1]
        for number, (host, origin) in enumerate((
                (f"127.0.0.1:{port}", f"HTTP://127.0.0.1:{port}"),
                (f"localhost:{port}", f"http://LocalHost:{port}"),
                (f"LOCALHOST:{port}", f"http://localhost:{port}"),
                (f"[::1]:{port}", f"http://[::1]:{port}"))):
            with self.subTest(host=host, origin=origin):
                task = self.filed(10 + number, chat=f"19:{number}@thread.v2")
                self.turned_away((403, "other_origin"),
                                 headers={"Host": host, "Origin": "http://example.com"})
                self.assertEqual(self.close(task=task, headers={"Host": host, "Origin": origin})[0],
                                 200)

    def test_the_port_80_may_be_left_out_where_the_server_listens_on_it(self):
        """Nothing can listen on that port here, so the server is told that it does. The first
        check asks for the port in `Host` there too."""
        connection = http.client.HTTPConnection(*self.server.server_address[:2], timeout=30)
        self.addCleanup(connection.close)

        def close(origin):
            connection.request("POST", f"{TASKS}/{self.task}/close", json.dumps(DISMISSED), {
                "Authorization": "Bearer " + self.key, "Host": "127.0.0.1:80", "Origin": origin})
            response = connection.getresponse()
            return response.status, json.loads(response.read()).get("error")

        with mock.patch.object(self.server, "server_address", ("127.0.0.1", 80)):
            for origin in ("http://127.0.0.1:8080", "https://127.0.0.1", "http://localhost"):
                self.assertEqual(self.unchanged(self.task, close, origin), (403, "other_origin"))
            self.assertEqual(close("http://127.0.0.1"), (200, None))
            self.assertEqual(close("http://127.0.0.1:80"), (200, None), "a closed one is no error")

    def test_the_first_check_that_fails_answers(self):
        """Each request here is wrong in one thing less than the one before it."""
        card, looking = f"{TASKS}/{self.task}/card", self.looking()
        wrong = {"why": "no_reply"}
        self.refused((403, "page_is_local"), "POST", card, wrong, token=looking,
                     headers={"Host": "example.com"})
        self.refused((403, "page_reads"), "POST", card, wrong, token=looking)
        self.turned_away((403, "read_only"), wrong, token=looking, headers={})
        self.turned_away((403, "other_origin"), wrong, headers={})
        self.turned_away((403, "page_sends"), wrong)
        self.assertEqual(self.close()[0], 200)

    def test_a_key_that_is_not_known_is_answered_as_any_wrong_token(self):
        for token in (None, "wrong", self.key + "A", self.laptop_token):
            self.turned_away((401, "unauthorized"), token=token)
        self.clock.now += 12 * HOUR + 1
        self.turned_away((401, "unauthorized"))

    def test_an_answer_to_a_change_carries_the_headers_of_the_page(self):
        connection = http.client.HTTPConnection(*self.server.server_address[:2], timeout=30)
        self.addCleanup(connection.close)
        for body, status in (({"why": "no_reply"}, 403), (DISMISSED, 200)):
            connection.request("POST", f"{TASKS}/{self.task}/close", json.dumps(body),
                               {"Authorization": "Bearer " + self.key, **self.own})
            response = connection.getresponse()
            response.read()
            self.assertEqual(response.status, status)
            for name, value in page.HEADERS.items():
                self.assertEqual(response.headers.get_all(name), [value], (body, name))
            self.assertEqual([name for name in response.headers
                              if name.lower().startswith("access-control-")], [])


class WhatAnOriginIs(unittest.TestCase):
    def test_it_is_read_in_lower_case_and_with_the_port_of_its_scheme(self):
        for text, read in (("http://127.0.0.1", ("http", "127.0.0.1", 80)),
                           ("HTTP://LocalHost:80", ("http", "localhost", 80)),
                           ("http://localhost", ("http", "localhost", 80)),
                           ("https://example.com", ("https", "example.com", 443)),
                           ("https://example.com:80", ("https", "example.com", 80)),
                           ("http://[::1]", ("http", "[::1]", 80)),
                           ("http://[::1]:8760", ("http", "[::1]", 8760))):
            self.assertEqual(page.origin(text), read, text)

    def test_what_names_no_origin_or_more_than_one_is_none(self):
        for text in ("", "null", "http", "http:", "http://", "://127.0.0.1", "127.0.0.1:8760",
                     "http://:8760", "http://127.0.0.1:", "http://127.0.0.1:x",
                     "http://127.0.0.1:876000", "http://127.0.0.1:-1", "http://127.0.0.1:87\u0666",
                     "http://127.0.0.1:8760/", "http://127.0.0.1:8760/page", "http://127.0.0.1?x",
                     "http://127.0.0.1#x", "http://user@127.0.0.1", "http://user:x@127.0.0.1:8760",
                     "http://::1", "http://[::1", "http://[::1]x", " http://127.0.0.1",
                     "http://127.0.0.1 ", "http://127.0.0.1\n", "http://127.0.0.1:\t8760",
                     "http://127.0.0.1, http://127.0.0.1", "file://127.0.0.1"):
            self.assertIsNone(page.origin(text), ascii(text))


class WhatTheHandlerIsGiven(PageCase):
    """`handler.way` and `handler.sent`, by which the module that answers a request tells who asks
    and finds the body that was held against the list."""

    THINGS = "/v1/owner/things"

    def setUp(self):
        super().setUp()
        self.seen = []
        lists = (*page.CHANGES, page.Change(re.compile(self.THINGS), ("environment", "name"),
                                            most=100 * 1024))
        for patch in (mock.patch.object(page, "CHANGES", lists),
                      mock.patch.object(app, "OWNERS", (*app.OWNERS, self.owner))):
            patch.start()
            self.addCleanup(patch.stop)

    def owner(self, handler, method, path, query):
        if (method, path) != ("POST", self.THINGS):
            return None
        self.seen.append((handler.way, handler._json(), handler._json(), handler._unread))
        return 200, {}

    def send(self, body, token=None, connection=None):
        """One request to the address of the test, over `connection` where it is given."""
        if connection is None:
            return self.ask("POST", self.THINGS, body, token=token or self.key, headers=self.own)
        connection.request("POST", self.THINGS, json.dumps(body),
                           {"Authorization": "Bearer " + (token or self.key), **self.own})
        response = connection.getresponse()
        return response.status, json.loads(response.read())

    def test_the_body_that_was_checked_is_the_one_that_the_request_works_with(self):
        body = {"environment": "default", "name": "x" * (80 * 1024)}
        self.assertEqual(self.send(body), (200, {}), "longer than a request is without its entry")
        self.assertEqual(self.seen, [("page", body, body, 0)])

    def test_the_owner_token_sends_what_it_wants_and_its_body_is_read_as_before(self):
        for body in ({"note": "Not on the list."}, {}):
            self.assertEqual(self.send(body, token=served.OWNER), (200, {}))
            self.assertEqual(self.seen.pop(), ("program", body, {}, 0), "read once")

    def test_nothing_of_a_request_stays_for_the_next_one_on_its_connection(self):
        connection = http.client.HTTPConnection(*self.server.server_address[:2], timeout=30)
        self.addCleanup(connection.close)
        self.assertEqual(self.send({"name": "one"}, connection=connection)[0], 200)
        held = connection.sock
        self.assertEqual(self.send({"note": "two"}, served.OWNER, connection)[0], 200)
        self.assertEqual(self.send({"name": "three"}, connection=connection)[0], 200)
        self.assertIs(connection.sock, held, "one connection carried all three")
        self.assertEqual([(way, body) for way, body, *_ in self.seen], [
            ("page", {"name": "one"}), ("program", {"note": "two"}), ("page", {"name": "three"})])

    def test_a_key_that_an_entry_does_not_name_is_refused_so_that_it_is_noticed(self):
        for body in ({}, {"name": "x"}, {"environment": "default", "name": "x"}):
            self.assertEqual(self.send(body)[0], 200, body)
        self.seen.clear()
        for body, others in (({"name": "x", "note": "y"}, "note"),
                             ({"value": 1, "note": "y"}, "note, value"), ({"Name": "x"}, "Name")):
            status, answer = self.send(body)
            self.assertEqual((status, answer), (403, {"error": "page_sends", "message": (
                f"from the page this request takes environment, name and not: {others}")}))
        self.assertEqual(self.seen, [])

    def test_an_entry_says_how_long_its_body_may_be(self):
        exact = served.padded({"name": "x"}, 100 * 1024)
        self.assertEqual(self.send(exact)[0], 200)
        status, answer = self.send(exact + b" ")
        self.assertEqual((status, answer), (413, {"error": "too_large", "message": (
            "this request is at most 100 KiB")}))


class EveryAddress(PageCase):
    """The docstring of the listener lists every address of the owner. A page key is let through to
    those that are on one of its two lists, and refused at every other one."""

    READS = {"/v1/owner/jobs", "/v1/owner/clients", *(f"/v1/owner/jobs/acme/{kind}" for kind in (
        "timeline", "frame", "play", "meetings", "meetings/1", "record", "tasks", "tasks/1",
        "reader", "search", "text", "changes", "settings",
        "variables", "usage", "front",
        "pieces", "said",
        "activity", "statements", "statements/1", "statements/1/source", "downloads",
        "work", "work/hours", "work/piece", "reads", "questions", "bot", "autopilot/workstreams",
        "autopilot/view",
    ))}
    CHANGES = {
        *(f"{TASKS}/1/{what}" for what in ("close", "mine", "wait", "same", "ask", "wrong",
                                           "chat")),
        "/v1/owner/jobs/acme/drafts/forget", "/v1/owner/jobs/acme/settings",
        *(f"/v1/owner/jobs/acme/variables{what}" for what in ("", "/remove", "/value")),
        *(f"/v1/owner/jobs/acme/statements/{what}" for what in (
            "accept", "1/correct", "1/withdraw", "1/restore")),
        *(f"/v1/owner/jobs/acme/downloads{what}"
          for what in ("", "/1/cancel", "/1/delete", "/1/pass")),
        *(f"/v1/owner/jobs/acme/work/{what}" for what in ("set", "join", "put")),
        "/v1/owner/jobs/acme/reads/clear",
        "/v1/owner/jobs/acme/questions", "/v1/owner/jobs/acme/questions/stop",
        *(f"/v1/owner/jobs/acme/bot/{what}" for what in ("connect", "wrote", "owner", "cancel",
                                                         "role", "disconnect")),
        *(f"/v1/owner/jobs/acme/autopilot/{what}" for what in ("work", "answer", "stop", "first",
                                                               "rank", "keep")),
        *(f"/v1/owner/jobs/acme/autopilot/workstreams/{what}" for what in ("move", "title")),
    }
    PROOF = "/v1/owner/proof"
    """What asks nobody for a token: a program learns by it whether to send one."""

    def listed(self):
        """The method and the path of each, with an example for the parts that are left open."""
        found = re.findall(r"\b(GET|POST|PUT) +(/v1/owner/[^\s?]+)", app.__doc__)
        return {(method, path.replace("<job>", "acme").replace("<id>", "1")
                 .replace("<number>", "1")) for method, path in found}

    def test_every_address_of_the_owner_that_is_on_neither_list_is_refused_to_a_page_key(self):
        listed, through = self.listed(), set()
        self.assertGreater(len(listed), 25)
        for method, path in sorted(listed):
            with self.subTest(method=method, path=path):
                self.assertNotRegex(path, "[<>]", "a part that has no example here")
                body = DISMISSED if method == "POST" else None
                status, answer = self.ask(method, path, body, token=self.key, headers=self.own)
                if (status, answer.get("error")) != (403, "page_reads"):
                    through.add((method, path))
        self.assertEqual(through, {*(("GET", path) for path in (self.PROOF, *self.READS)),
                                   *(("POST", path) for path in self.CHANGES)})

    def test_every_entry_of_the_two_lists_is_an_address_that_the_listener_lists(self):
        listed = self.listed()
        for method, patterns in (("GET", page.READS), ("POST", [one.path for one in page.CHANGES])):
            for pattern in patterns:
                with self.subTest(method=method, pattern=pattern.pattern):
                    self.assertTrue(any(kind == method and pattern.fullmatch(path)
                                        for kind, path in listed))


if __name__ == "__main__":
    unittest.main()
