"""The page's sign-in: a ticket that the owner asks for, the key a browser gets for it, and
what that key may read."""

import base64
import contextlib
import hmac
import http.client
import http.server
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos import autostart, cli, files, paths, ring
from jobos.server import page, run, running
from jobos.server.app import Refusal, Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store
from tests.proof_stand_in import STRANGERS, StandIn, holder, shown

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period
OWNER = "owner-token-for-tests"

HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; "
                               "media-src 'self' blob:; frame-ancestors 'none'",
}


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


class Tickets(unittest.TestCase):
    """Tickets and keys as the server holds them. Nothing listens here."""

    def setUp(self):
        self.clock = Clock()
        self.access = page.Access(self.clock)

    def test_a_ticket_is_exchanged_for_a_key_once(self):
        ticket = self.access.ticket()
        key = self.access.exchange(ticket)
        self.assertTrue(self.access.holds(key))
        self.assertIsNone(self.access.exchange(ticket), "a second time")
        self.assertTrue(self.access.holds(key), "the key of the first time stays good")

    def test_a_ticket_is_good_for_two_minutes(self):
        early, late = self.access.ticket(), self.access.ticket()
        self.clock.now += 119
        self.assertTrue(self.access.exchange(early))
        self.clock.now += 2
        self.assertIsNone(self.access.exchange(late))
        self.clock.now -= 121
        self.assertIsNone(self.access.exchange(late), "it was forgotten when it was too old")

    def test_a_key_is_good_for_twelve_hours(self):
        key = self.access.exchange(self.access.ticket())
        self.clock.now += 12 * 3600 - 1
        self.assertTrue(self.access.holds(key))
        self.clock.now += 2
        self.assertFalse(self.access.holds(key))

    def test_what_is_not_a_ticket_gets_no_key_and_what_is_not_a_key_is_not_held(self):
        ticket = self.access.ticket()
        key = self.access.exchange(self.access.ticket())
        other = page.Access(self.clock)
        for wrong in ("", "ticket", key, ticket[:-1], ticket + "A", other.ticket(), "\u00e9"):
            self.assertIsNone(self.access.exchange(wrong), wrong)
        for wrong in ("", "key", ticket, key[:-1], key + "A", "\u00e9",
                      other.exchange(other.ticket())):
            self.assertFalse(self.access.holds(wrong), wrong)
        self.assertTrue(self.access.exchange(ticket), "none of these used the ticket up")

    def test_tickets_and_keys_are_32_random_bytes_each(self):
        made = [self.access.ticket() for _ in range(3)]
        made += [self.access.exchange(ticket) for ticket in list(made)]
        self.assertEqual(len(set(made)), 6)
        for secret in made:
            self.assertEqual(len(base64.urlsafe_b64decode(secret + "=")), 32)
            self.assertRegex(secret, r"^[A-Za-z0-9_-]+$", "it stands in an address as it is")

    def test_they_are_compared_in_constant_time(self):
        ticket = self.access.ticket()
        with mock.patch.object(page.hmac, "compare_digest",
                               wraps=hmac.compare_digest) as compared:
            key = self.access.exchange(ticket)
            self.assertEqual(compared.call_count, 1)
            self.assertTrue(self.access.holds(key))
            self.assertFalse(self.access.holds("another"))
            self.assertEqual(compared.call_count, 3)

    def test_the_peer_is_this_computer_no_proxy_passed_it_on_and_the_host_is_a_loopback_name(
            self):
        for peer in ("127.0.0.1", "::1"):
            for host in ("127.0.0.1:8760", "localhost:8760", "[::1]:8760", "LocalHost:8760"):
                self.assertTrue(page.is_local(peer, False, host, 8760), (peer, host))
        for peer in ("192.0.2.7", "2001:db8::1", "not-an-address", ""):
            self.assertFalse(page.is_local(peer, False, "127.0.0.1:8760", 8760), peer)
        self.assertFalse(page.is_local("127.0.0.1", True, "127.0.0.1:8760", 8760))
        for host in (None, "", "127.0.0.1", "localhost", "127.0.0.1:8761", "example.com:8760",
                     "192.0.2.7:8760", "localhost.example.com:8760", "127.0.0.1:8760.",
                     "::1:8760", "127.0.0.1:8760, example.com"):
            self.assertFalse(page.is_local("127.0.0.1", False, host, 8760), host)

    def test_a_key_reads_each_kind_of_address_on_its_list_and_nothing_else(self):
        allowed = ["/v1/owner/jobs", "/v1/owner/clients", "/v1/owner/jobs/acme/timeline",
                   "/v1/owner/jobs/acme/frame", "/v1/owner/jobs/acme/play",
                   "/v1/owner/jobs/acme/meetings",
                   "/v1/owner/jobs/acme/meetings/20260314T1015-ab12",
                   "/v1/owner/jobs/acme/record",
                   "/v1/owner/jobs/acme/tasks", "/v1/owner/jobs/acme/tasks/12",
                   "/v1/owner/jobs/acme/reader", "/v1/owner/jobs/acme/search",
                   "/v1/owner/jobs/acme/text", "/v1/owner/jobs/acme/changes",
                   "/v1/owner/jobs/acme/settings",
                   "/v1/owner/jobs/acme/variables", "/v1/owner/jobs/acme/usage",
                   "/v1/owner/jobs/acme/front",
                   "/v1/owner/jobs/acme/pieces", "/v1/owner/jobs/acme/said",
                   "/v1/owner/jobs/acme/activity", "/v1/owner/jobs/acme/statements",
                   "/v1/owner/jobs/acme/statements/s_1",
                   "/v1/owner/jobs/acme/statements/s_1/source",
                   "/v1/owner/jobs/acme/downloads",
                   "/v1/owner/jobs/acme/work", "/v1/owner/jobs/acme/work/hours",
                   "/v1/owner/jobs/acme/work/piece",
                   "/v1/owner/jobs/acme/reads", "/v1/owner/jobs/acme/questions",
                   "/v1/owner/jobs/acme/bot", "/v1/owner/jobs/acme/autopilot/view",
                   "/v1/owner/jobs/acme/autopilot/workstreams",
                   ]
        self.assertEqual(len(page.READS), len(allowed))
        for path in allowed:
            self.assertTrue(page.reads("GET", path), path)
            for method in ("POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "get"):
                self.assertFalse(page.reads(method, path), (method, path))
        for path in ("/", "/v1/owner", "/v1/owner/", "/v1/owner/jobs/", "/v1/owner/jobs/acme",
                     "/v1/owner/jobs/acme/segments", "/v1/owner/jobs/acme/notes",
                     "/v1/owner/jobs/acme/activity/", "/v1/owner/jobs/acme/search/",
                     "/v1/owner/jobs/acme/front/", "/v1/owner/jobs/acme/front/x", "/v1/front",
                     "/v1/owner/jobs/acme/changes/7", "/v1/owner/jobs/acme/tasks/12/close",
                     "/v1/owner/jobs/acme/statements/", "/v1/owner/jobs/acme/statements/s_1/",
                     "/v1/owner/jobs/acme/statements/s_1/remove",
                     "/v1/owner/jobs/acme/settings/zone", "/v1/owner/jobs/acme/clock",
                     "/v1/owner/jobs/acme/timeline/", "/v1/owner/jobs/acme/frame/x",
                     "/v1/owner/jobs/acme/meetings/one/two", "/v1/owner/jobs//timeline",
                     "/v1/owner/jobs/a/b/timeline", "/v1/owner/clients/c_0123456789ab",
                     "/v1/owner/clients/c_0123456789ab/revoke", "/v1/owner/invites",
                     "/v1/owner/stop", "/v1/owner/page-ticket", "/v1/owner/jobs\n",
                     "/v1/owner/jobs/acme/timeline\n", "/v2/owner/jobs", "/v1/status",
                     "/v1/segments/v-20260314T101500.mkv", "/v1/pair", "/v1/leave",
                     "/v1/owner/jobs/acme/variables/value",
                     "/v1/owner/jobs/acme/downloads/3", "/v1/owner/jobs/acme/downloads/3/cancel",
                     "/v1/owner/jobs/acme/reads/clear", "/v1/owner/jobs/acme/reads/",
                     "/v1/owner/jobs/acme/bot/", "/v1/owner/jobs/acme/bot/connect"):
            self.assertFalse(page.reads("GET", path), path)


class Answer:
    def __init__(self, response):
        self.status = response.status
        self.headers = response.headers
        self.body = response.read()

    def json(self):
        return json.loads(self.body)

    @property
    def error(self):
        return (self.status, self.json().get("error"))


class PageCase(unittest.TestCase):
    """A real listener on a free loopback port, with records and archive in a temporary
    place, a clock that the test moves, and one paired computer."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root / "server.db")
        self.addCleanup(self.store.close)
        self.archive = Archive(self.root)
        self.clock = Clock()
        self.service = Service(self.store, self.archive, OWNER, clock=self.clock)
        self.server = make_server(self.service)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(self.server.shutdown)
        self.host, self.port = self.server.server_address[:2]
        self.store.add_job("acme", "Acme Ltd")
        self.client, self.client_token = self.store.pair(self.store.invite("acme"), "laptop",
                                                         "linux")

    def ask(self, method, path, body=None, token=None, headers=None):
        """One request. A `Host` among the headers is sent in place of the usual one."""
        headers = dict(headers or {})
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        connection = http.client.HTTPConnection(self.host, self.port, timeout=10)
        try:
            connection.putrequest(method, path, skip_host="Host" in headers)
            if body is not None:
                headers["Content-Length"] = str(len(body))
            for name, value in headers.items():
                connection.putheader(name, value)
            connection.endheaders(body)
            return Answer(connection.getresponse())
        finally:
            connection.close()

    def ticket(self):
        answer = self.ask("POST", "/v1/owner/page-ticket", token=OWNER)
        self.assertEqual(answer.status, 201, answer.body)
        return answer.json()["ticket"]

    def key(self):
        answer = self.ask("POST", "/v1/page/session", {"ticket": self.ticket()})
        self.assertEqual(answer.status, 201, answer.body)
        return answer.json()["key"]


class SigningIn(PageCase):
    def test_the_owner_gets_a_ticket_and_a_browser_exchanges_it_for_a_key_that_reads(self):
        answer = self.ask("POST", "/v1/owner/page-ticket", token=OWNER)
        self.assertEqual((answer.status, answer.json()["expires_in"]), (201, 120))
        ticket = answer.json()["ticket"]
        answer = self.ask("POST", "/v1/page/session", {"ticket": ticket})
        self.assertEqual((answer.status, answer.json()["expires_in"]), (201, 12 * 3600))
        key = answer.json()["key"]
        self.assertNotIn(key, (ticket, OWNER))
        answer = self.ask("GET", "/v1/owner/jobs", token=key)
        self.assertEqual((answer.status, [job["slug"] for job in answer.json()["jobs"]]),
                         (200, ["acme"]))

    def test_only_the_owner_on_this_computer_gets_a_ticket(self):
        key = self.key()
        for token, headers, refusal in (
                (None, {}, (401, "unauthorized")), ("wrong", {}, (401, "unauthorized")),
                (self.client_token, {}, (401, "unauthorized")),
                (key, {}, (403, "page_reads")),
                (OWNER, {"X-Forwarded-For": "192.0.2.7"}, (403, "owner_is_local"))):
            answer = self.ask("POST", "/v1/owner/page-ticket", token=token, headers=headers)
            self.assertEqual(answer.error, refusal)
            self.assertNotIn("ticket", answer.json())
        self.assertEqual(self.ask("GET", "/v1/owner/page-ticket", token=OWNER).status, 404)

    def test_a_ticket_is_exchanged_once(self):
        ticket = self.ticket()
        self.assertEqual(self.ask("POST", "/v1/page/session", {"ticket": ticket}).status, 201)
        answer = self.ask("POST", "/v1/page/session", {"ticket": ticket})
        self.assertEqual(answer.error, (403, "bad_ticket"))
        self.assertIn("jobos server page", answer.json()["message"])
        self.assertNotIn("key", answer.json())

    def test_a_wrong_ticket_and_a_late_one_get_no_key(self):
        ticket = self.ticket()
        for body in ({}, {"ticket": ""}, {"ticket": "wrong"}, {"ticket": OWNER},
                     {"ticket": ticket + "A"}, {"ticket": None}, {"ticket": [ticket]},
                     {"key": ticket}):
            answer = self.ask("POST", "/v1/page/session", body)
            self.assertEqual(answer.error, (403, "bad_ticket"), body)
        answer = self.ask("POST", "/v1/page/session", b"not json")
        self.assertEqual(answer.error, (400, "bad_json"))
        self.assertEqual(self.ask("GET", "/v1/page/session").status, 404)
        self.clock.now += 121
        answer = self.ask("POST", "/v1/page/session", {"ticket": ticket})
        self.assertEqual(answer.error, (403, "bad_ticket"), "after two minutes")

    def test_a_ticket_is_exchanged_by_a_browser_on_this_computer_only(self):
        ticket = self.ticket()
        for headers in ({"X-Forwarded-For": "192.0.2.7"}, {"Forwarded": "for=192.0.2.7"},
                        {"Host": f"example.com:{self.port}"}, {"Host": "127.0.0.1"},
                        {"Host": f"127.0.0.1:{self.port + 1}"},
                        {"Host": f"192.0.2.7:{self.port}"}):
            answer = self.ask("POST", "/v1/page/session", {"ticket": ticket}, headers=headers)
            self.assertEqual(answer.error, (403, "page_is_local"), headers)
        for name in ("localhost", "[::1]", "127.0.0.1"):
            answer = self.ask("POST", "/v1/page/session", {"ticket": self.ticket()},
                              headers={"Host": f"{name}:{self.port}"})
            self.assertEqual(answer.status, 201, name)
        answer = self.ask("POST", "/v1/page/session", {"ticket": ticket})
        self.assertEqual(answer.status, 201, "the refusals did not use the ticket up")

    def test_a_key_that_is_unknown_or_too_old_is_refused_as_any_wrong_token(self):
        key = self.key()
        self.assertEqual(self.ask("GET", "/v1/owner/jobs", token=key).status, 200)
        self.assertEqual(self.ask("GET", "/v1/owner/jobs", token=key + "A").error,
                         (401, "unauthorized"))
        self.clock.now += 12 * 3600 + 1
        self.assertEqual(self.ask("GET", "/v1/owner/jobs", token=key).error,
                         (401, "unauthorized"))
        self.assertEqual(self.ask("GET", "/v1/owner/jobs", token=OWNER).status, 200)

    def test_a_key_is_gone_when_the_server_starts_again(self):
        key = self.key()
        again = make_server(Service(self.store, self.archive, OWNER))
        self.addCleanup(again.server_close)
        threading.Thread(target=again.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(again.shutdown)
        connection = http.client.HTTPConnection(*again.server_address[:2], timeout=10)
        self.addCleanup(connection.close)
        connection.request("GET", "/v1/owner/jobs", headers={"Authorization": f"Bearer {key}"})
        response = connection.getresponse()
        self.assertEqual((response.status, json.loads(response.read())["error"]),
                         (401, "unauthorized"))

    def test_neither_a_ticket_nor_a_key_is_written_to_the_log(self):
        with self.assertLogs("jobos.server", logging.DEBUG) as logged:
            ticket = self.ticket()
            answer = self.ask("POST", "/v1/page/session", {"ticket": ticket})
            key = answer.json()["key"]
            self.ask("GET", "/v1/owner/jobs", token=key)
            self.ask("POST", "/v1/owner/jobs", {"slug": "globex"}, token=key)
            self.ask("POST", "/v1/page/session", {"ticket": ticket})
            self.ask("GET", "/v1/owner/jobs", token=key, headers={"Host": "example.com"})
        said = "\n".join(logged.output)
        self.assertIn("/v1/page/session", said, "the requests themselves are logged")
        self.assertNotIn(ticket, said)
        self.assertNotIn(key, said)


class Reading(PageCase):
    def setUp(self):
        super().setUp()
        name = ring.segment_name("v", T0)
        self.store.record_segment(self.client.id, "acme", name, "v", T0, 100, "0" * 64)
        self.store.set_meetings("acme", self.client.id, 0, [
            {"start": T0, "end": T0 + 900, "sound": "0" * 64}])
        [self.meeting] = self.store.meetings("acme")
        self.page_key = self.key()

    def read(self, path, **more):
        return self.ask("GET", path, token=self.page_key, **more)

    def test_a_key_reads_what_the_page_shows(self):
        answer = self.read("/v1/owner/jobs")
        self.assertEqual((answer.status, answer.json()["jobs"][0]["name"]), (200, "Acme Ltd"))
        answer = self.read("/v1/owner/clients")
        self.assertEqual((answer.status, [client["name"] for client in answer.json()["clients"]]),
                         (200, ["laptop"]))
        answer = self.read(f"/v1/owner/jobs/acme/timeline?start={T0}&end={T0 + 300}")
        self.assertEqual((answer.status, [found["start"] for found in answer.json()["stretches"]]),
                         (200, [T0]))
        answer = self.read("/v1/owner/jobs/acme/meetings")
        self.assertEqual((answer.status, [found["id"] for found in answer.json()["meetings"]]),
                         (200, [self.meeting["id"]]))
        answer = self.read(f"/v1/owner/jobs/acme/meetings/{self.meeting['id']}")
        self.assertEqual((answer.status, answer.json()["turns"]), (200, []))
        # Nothing was recorded an hour earlier. That the records were asked at all says that
        # the key was let through to these two.
        for kind in ("frame", "play"):
            answer = self.read(f"/v1/owner/jobs/acme/{kind}?at={T0 - 3600}")
            self.assertEqual(answer.error, (404, "no_picture"), kind)

    def test_a_key_is_refused_at_every_other_address_of_the_owner_and_changes_nothing(self):
        for method, path in (
                ("POST", "/v1/owner/jobs"), ("POST", "/v1/owner/invites"),
                ("POST", f"/v1/owner/clients/{self.client.id}/revoke"),
                ("GET", f"/v1/owner/clients/{self.client.id}/revoke"),
                ("GET", "/v1/owner/jobs/acme/segments"), ("POST", "/v1/owner/stop"),
                ("GET", "/v1/owner/stop"), ("POST", "/v1/owner/page-ticket"),
                ("GET", "/v1/owner/nothing"), ("GET", "/v1/owner/jobs/acme"),
                ("GET", "/v1/owner/jobs/acme/notes"),
                ("GET", "/v1/owner/jobs/acme/meetings/one/two")):
            answer = self.ask(method, path, {"slug": "globex", "job": "acme"},
                              token=self.page_key)
            self.assertEqual(answer.error, (403, "page_reads"), (method, path))
        self.assertEqual([job["slug"] for job in self.store.jobs()], ["acme"])
        self.assertIsNone(self.store.client(self.client.id).revoked_at)
        self.assertFalse(self.service.stopping.is_set())
        self.assertEqual(self.ask("GET", "/v1/owner/jobs/acme/segments", token=OWNER).status,
                         200, "the owner reads there as before")

    def test_a_key_reads_and_never_writes_whatever_the_address(self):
        for path in ("/v1/owner/jobs", "/v1/owner/clients", "/v1/owner/jobs/acme/timeline",
                     f"/v1/owner/jobs/acme/frame?at={T0}", f"/v1/owner/jobs/acme/play?at={T0}",
                     "/v1/owner/jobs/acme/meetings",
                     f"/v1/owner/jobs/acme/meetings/{self.meeting['id']}"):
            for method in ("POST", "PUT"):
                answer = self.ask(method, path, {"slug": "globex"}, token=self.page_key)
                self.assertEqual(answer.error, (403, "page_reads"), (method, path))
        self.assertEqual([job["slug"] for job in self.store.jobs()], ["acme"])

    def test_a_key_is_not_a_clients_token(self):
        answer = self.ask("POST", "/v1/status", {}, token=self.page_key)
        self.assertEqual(answer.error, (401, "unauthorized"))
        answer = self.ask("PUT", "/v1/segments/v-20260314T101500.mkv", b"data",
                          token=self.page_key, headers={"Content-Range": "bytes 0-3/4",
                                                        "X-JobOS-SHA256": "0" * 64})
        self.assertEqual(answer.error, (401, "unauthorized"))
        self.assertEqual(self.ask("POST", "/v1/leave", {}, token=self.page_key).status, 401)

    def test_a_key_is_served_on_this_computer_only(self):
        for headers in ({"X-Forwarded-For": "192.0.2.7"}, {"Forwarded": "for=192.0.2.7"},
                        {"Host": f"example.com:{self.port}"}, {"Host": "localhost"},
                        {"Host": f"192.0.2.7:{self.port}"}):
            answer = self.read("/v1/owner/jobs", headers=headers)
            self.assertEqual(answer.error, (403, "page_is_local"), headers)
            self.assertNotIn("jobs", answer.json())
        for name in ("localhost", "[::1]"):
            answer = self.read("/v1/owner/jobs", headers={"Host": f"{name}:{self.port}"})
            self.assertEqual(answer.status, 200, name)
        # The owner's own rule is as it was: it asks for the peer and for no proxy.
        answer = self.ask("GET", "/v1/owner/jobs", token=OWNER,
                          headers={"Host": f"example.com:{self.port}"})
        self.assertEqual(answer.status, 200)

    def test_every_answer_to_the_page_carries_its_headers(self):
        ticket = self.ticket()
        answers = {
            "the exchange": self.ask("POST", "/v1/page/session", {"ticket": ticket}),
            "a ticket used twice": self.ask("POST", "/v1/page/session", {"ticket": ticket}),
            "an exchange from elsewhere": self.ask(
                "POST", "/v1/page/session", {"ticket": ticket}, headers={"Host": "example.com"}),
            "what the key reads": self.read("/v1/owner/jobs"),
            "a job that is not there": self.read("/v1/owner/jobs/nowhere/timeline"),
            "a moment without a picture": self.read(f"/v1/owner/jobs/acme/frame?at={T0 - 3600}"),
            "a recording that is not there": self.read(f"/v1/owner/jobs/acme/play?at={T0 - 3600}"),
            "a question that is not whole": self.read("/v1/owner/jobs/acme/play"),
            "an address outside the list": self.read("/v1/owner/jobs/acme/segments"),
            "a key from elsewhere": self.read("/v1/owner/jobs", headers={"Host": "example.com"}),
        }
        self.assertEqual({why: answer.status for why, answer in answers.items()}, {
            "the exchange": 201, "a ticket used twice": 403, "an exchange from elsewhere": 403,
            "what the key reads": 200, "a job that is not there": 404,
            "a moment without a picture": 404, "a recording that is not there": 404,
            "a question that is not whole": 400, "an address outside the list": 403,
            "a key from elsewhere": 403})
        for why, answer in answers.items():
            for name, value in HEADERS.items():
                self.assertEqual(answer.headers.get_all(name), [value], (why, name))

    def test_no_answer_lets_a_page_of_another_origin_read_it(self):
        origin = {"Origin": "http://example.com"}
        asked = {**origin, "Access-Control-Request-Method": "GET",
                 "Access-Control-Request-Headers": "authorization"}
        answers = [
            self.ask("OPTIONS", "/v1/owner/jobs", headers=asked),
            self.ask("OPTIONS", "/v1/page/session", headers=asked),
            self.ask("OPTIONS", "/", headers=asked),
            self.read("/v1/owner/jobs", headers=origin),
            self.read("/v1/owner/jobs/acme/segments", headers=origin),
            self.read(f"/v1/owner/jobs/acme/play?at={T0 - 3600}", headers=origin),
            self.ask("POST", "/v1/page/session", {"ticket": self.ticket()}, headers=origin),
            self.ask("POST", "/v1/page/session", {"ticket": "wrong"}, headers=origin),
            self.ask("GET", "/v1/owner/jobs", token=OWNER, headers=origin),
            self.ask("GET", "/v1/health", headers=origin),
            self.ask("GET", "/v1/nothing", headers=origin),
        ]
        for answer in answers[:3]:
            self.assertGreaterEqual(answer.status, 400, "a preflight is refused")
        for answer in answers:
            permissions = [name for name in answer.headers
                           if name.lower().startswith("access-control-")]
            self.assertEqual(permissions, [])


class Files(PageCase):
    """The page itself: its files, served to a browser on this computer."""

    KINDS = {address: kind for address, (_, kind) in page.FILES.items()}

    def test_the_page_and_its_files_are_served_without_a_key(self):
        held = Path(page.__file__).parent / "pagefiles"
        for address, (name, _) in page.FILES.items():
            answer = self.ask("GET", address)
            self.assertEqual((answer.status, answer.headers["Content-Type"]),
                             (200, self.KINDS[address]), address)
            self.assertEqual(answer.body, (held / name).read_bytes(), address)
            self.assertEqual(int(answer.headers["Content-Length"]), len(answer.body))
            for header, value in HEADERS.items():
                self.assertEqual(answer.headers.get_all(header), [value], (address, header))
        self.assertIn(b"/page/page.js", self.ask("GET", "/").body)

    def test_the_page_asks_browsers_not_to_translate_it(self):
        """Chrome and Edge send the text of a page to Google or Microsoft for that. They offer it by
        themselves where a person's language is another one, and not where a page has both marks."""
        before, _, _ = self.ask("GET", "/").body.decode("utf-8").partition("</head>")
        self.assertRegex(before, r'\A<!doctype html>\s+<html [^>]*translate="no"')
        self.assertIn('<meta name="google" content="notranslate">', before)

    def test_nothing_else_lies_beside_them(self):
        for address in ("/index.html", "/page", "/page/", "/page/index.html", "/page/page.py",
                        "/page/../app.py", "/page/%2e%2e/app.py", "/page/page.css/",
                        "/page/page.js.map", "/pagefiles/page.js", "/favicon.ico"):
            answer = self.ask("GET", address)
            self.assertEqual(answer.error, (404, "not_found"), address)
        for address in self.KINDS:
            for method in ("POST", "PUT"):
                self.assertEqual(self.ask(method, address, b"").error, (404, "not_found"))

    def test_the_page_is_served_to_a_browser_on_this_computer_only(self):
        for address in self.KINDS:
            for headers in ({"X-Forwarded-For": "192.0.2.7"},
                            {"Host": f"example.com:{self.port}"}, {"Host": "127.0.0.1"}):
                answer = self.ask("GET", address, headers=headers)
                self.assertEqual(answer.error, (403, "page_is_local"), (address, headers))
                for header, value in HEADERS.items():
                    self.assertEqual(answer.headers.get_all(header), [value])
            answer = self.ask("GET", address, headers={"Host": f"localhost:{self.port}"})
            self.assertEqual(answer.status, 200, address)

    def test_the_address_of_the_page_takes_a_question_and_serves_the_same(self):
        # What follows the # never reaches the server; what follows a ? does, and is not
        # taken for another address.
        self.assertEqual(self.ask("GET", "/?job=acme").body, self.ask("GET", "/").body)


NOISY = """
import subprocess, sys, webbrowser
from jobos import cli

SAYS = "import sys; print('a warning', sys.stdin.read()); print('another', file=sys.stderr)"


def browser(address):
    subprocess.run([sys.executable, "-c", SAYS], check=True)
    return True


webbrowser.open = browser
status = cli.main(["server", "page", "--open"])
print(sys.stdin.read())
print("the errors of the command", file=sys.stderr)
sys.exit(status)
"""
"""`jobos server page --open` with a browser that reads what is typed and writes warnings."""


STREAMS = """
import json, os, sys
from jobos.server import page

closed, fails, told = json.loads(sys.argv[1]), json.loads(sys.argv[2]), sys.argv[3]


def leads_to(number):
    try:
        found = os.fstat(number)
    except OSError:
        return None
    return [found.st_dev, found.st_ino]


def failing(name, of):
    does = getattr(os, name)

    def one(first, *more, **named):
        if of is None or first == of:
            raise OSError(9, "Bad file descriptor")
        return does(first, *more, **named)
    return one


for number in closed:
    os.close(number)
before = [leads_to(number) for number in range(40)]
kept = {name: getattr(os, name) for name in fails}
for name, of in fails.items():
    setattr(os, name, failing(name, of))
with page._no_terminal():
    during = [leads_to(number) for number in range(3)]
after = [leads_to(number) for number in range(40)]
for name, does in kept.items():
    setattr(os, name, does)
with open(told, "w", encoding="utf-8") as file:
    json.dump({"before": before, "during": during, "after": after}, file)
os._exit(0)
"""
"""What the three streams of a program lead to while it starts a browser, and before and after
that. The program has closed some of them, and some of the system's calls fail for it."""


class TheStreamsOfABrowser(unittest.TestCase):
    """A program without a console and a service can lack each of them."""

    def streams(self, closed=(), **fails):
        """Which of the three still lead during the start to what they led to before it."""
        with tempfile.TemporaryDirectory() as directory:
            *own, told = (Path(directory) / name for name in ("in", "out", "err", "told.json"))
            own[0].touch()
            with open(own[0], "rb") as given, open(own[1], "wb") as out, open(own[2], "wb") as err:
                done = subprocess.run(
                    [sys.executable, "-c", STREAMS, json.dumps(closed), json.dumps(fails), told],
                    stdin=given, stdout=out, stderr=err, timeout=60,
                    cwd=Path(cli.__file__).parent.parent)
            self.assertEqual((done.returncode, own[2].read_text(encoding="utf-8")), (0, ""))
            said = json.loads(told.read_text(encoding="utf-8"))
        self.assertEqual(said["after"], said["before"], "it has its own again, and no more")
        self.assertEqual([number for number in range(3) if said["before"][number] is None],
                         list(closed))
        return [number for number in range(3)
                if said["before"][number] is not None and said["during"][number] in said["before"]]

    def test_the_browser_gets_none_of_those_that_are_open_and_the_program_keeps_them(self):
        """With two of them closed, a copy of the third must not take the number of one of these."""
        for closed in ((), (0,), (1,), (2,), (0, 1), (1, 2), (0, 2), (0, 1, 2)):
            with self.subTest(closed=closed):
                self.assertEqual(self.streams(closed), [])

    def test_one_that_cannot_be_copied_is_left_out(self):
        """As one that Windows has marked as leading to no console."""
        for number in range(3):
            with self.subTest(number=number):
                self.assertEqual(self.streams(dup=number), [number])

    def test_no_failure_keeps_the_browser_from_being_started(self):
        for call in ("open", "dup", "dup2"):
            with self.subTest(call=call):
                self.assertEqual(self.streams(**{call: None}), [0, 1, 2])


LAUNCHES = """
import sys
from jobos import paths
from jobos.server import page, run, running

page.LAUNCHED_SECONDS = float(sys.argv[1])
page.address = lambda *_: "http://127.0.0.1:8760/#ticket=a-ticket"
run.owner_token = lambda _: "a token"
running.find = lambda _: {"host": "127.0.0.1", "port": 8760}
print(page.show(paths.dirs())[1])
"""
"""Whether a browser was started with the page, by a Python of its own: `webbrowser` looks once for
the browsers of a computer."""


@unittest.skipUnless(sys.platform == "linux", "elsewhere the system says whether it opened it")
class ABrowserOnLinux(unittest.TestCase):
    """What Python calls a browser there is mostly a program that looks for one. The `PATH` of these
    tests has nothing but stand-ins, so no real one opens."""

    ADDRESS = "http://127.0.0.1:8760/#ticket=a-ticket"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.programs = self.tmp / "programs"

    def show(self, waits=5.0, without=(), term=None, **programs):
        """Whether a browser was started, and what was called for it, each once. `programs` are what
        there is on this computer, with `_` for `-`, and what each of them does: None is a file that
        is no program."""
        self.programs.mkdir()
        called = self.tmp / "called"
        for name, does in programs.items():
            path = self.programs / name.replace("_", "-")
            path.write_text("" if does is None else
                            f"#!/bin/sh\necho \"{path.name} $*\" >> {called}\n{does}\n")
            path.chmod(0o755)
        environment = {"PATH": str(self.programs), "DISPLAY": ":0", "HOME": str(self.tmp),
                       "JOBOS_HOME": str(self.tmp), "PYTHONDONTWRITEBYTECODE": "1"}
        if term:
            environment["TERM"] = term
        for name in without:
            del environment[name]
        done = subprocess.run([sys.executable, "-c", LAUNCHES, str(waits)], env=environment,
                              capture_output=True, text=True, timeout=60,
                              cwd=Path(cli.__file__).parent.parent)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        told = called.read_text().splitlines() if called.exists() else []
        called.unlink(missing_ok=True)
        shutil.rmtree(self.programs)
        return done.stdout.strip(), list(dict.fromkeys(told))

    def test_one_that_finds_no_browser_has_opened_nothing(self):
        """As from a shell that does not know where the desktop has its applications."""
        self.assertEqual(self.show(xdg_open="exit 4"), ("False", [f"xdg-open {self.ADDRESS}"]))
        self.assertEqual(self.show(xdg_open="exit 3", gio="exit 2", x_www_browser="exit 1"), (
            "False", [f"xdg-open {self.ADDRESS}", f"gio open -- {self.ADDRESS}",
                      f"x-www-browser {self.ADDRESS}"]))
        self.assertEqual(self.show(), ("False", []))

    def test_the_first_that_finds_one_is_the_last_that_is_called(self):
        self.assertEqual(self.show(xdg_open="exit 0", gio="exit 0"),
                         ("True", [f"xdg-open {self.ADDRESS}"]))
        self.assertEqual(self.show(xdg_open="exit 4", gio="exit 0", x_www_browser="exit 0"),
                         ("True", [f"xdg-open {self.ADDRESS}", f"gio open -- {self.ADDRESS}"]))
        opened, called = self.show(xdg_open="exit 4", firefox="exit 0")
        self.assertEqual((opened, [line.split()[0] for line in called]),
                         ("True", ["xdg-open", "firefox"]))

    def test_one_that_goes_on_has_become_the_browser(self):
        self.assertEqual(self.show(xdg_open="exec /bin/sleep 2", gio="exit 0", waits=0.3),
                         ("True", [f"xdg-open {self.ADDRESS}"]))

    def test_one_that_cannot_be_started_is_passed_over(self):
        self.assertEqual(self.show(xdg_open=None, gio="exit 0"),
                         ("True", [f"gio open -- {self.ADDRESS}"]))

    def test_without_a_display_none_is_called(self):
        self.assertEqual(self.show(xdg_open="exit 0", gio="exit 0", without=("DISPLAY",)),
                         ("False", []))

    def test_a_browser_for_a_terminal_is_none(self):
        """Debian's installer brings `lynx` with a desktop. It gets no terminal here and ends at
        once, so a login over SSH was told that the page opens in the browser."""
        there = {"www_browser": "exit 0", "lynx": "exit 0", "w3m": "exit 0"}
        self.assertEqual(self.show(**there, without=("DISPLAY",), term="xterm-256color"),
                         ("False", []))
        self.assertEqual(self.show(**there, xdg_open="exit 4", term="xterm-256color"),
                         ("False", [f"xdg-open {self.ADDRESS}"]))


class Command(unittest.TestCase):
    """`jobos server page`, against a server that runs for a temporary home."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())

    def serve(self):
        stop, ready = threading.Event(), threading.Event()
        thread = threading.Thread(target=run.serve, args=(self.dirs,), kwargs={
            "listen": "127.0.0.1:0", "stop": stop, "ready": ready})
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(stop.set)
        self.assertTrue(ready.wait(10))
        return json.loads((self.dirs.state / "server.json").read_text())["port"]

    def run_command(self, *words, browser=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch("webbrowser.open", browser or mock.Mock(return_value=True)) as opened:
            code = cli.main(list(words))
        return code, out.getvalue(), err.getvalue(), opened

    def exchange(self, port, ticket):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        self.addCleanup(connection.close)
        connection.request("POST", "/v1/page/session", body=json.dumps({"ticket": ticket}))
        response = connection.getresponse()
        return response.status, json.loads(response.read())

    def test_it_prints_an_address_whose_ticket_signs_a_browser_in(self):
        port = self.serve()
        code, out, err, opened = self.run_command("server", "page")
        self.assertEqual((code, err), (0, ""))
        [address] = re.findall(r"^\s+(http\S+)$", out, re.MULTILINE)
        ticket = address.removeprefix(f"http://127.0.0.1:{port}/#ticket=")
        self.assertRegex(ticket, r"^[A-Za-z0-9_-]{43}$", address)
        self.assertIn("two minutes", out)
        self.assertEqual(opened.call_count, 0, "a browser is opened only when asked for")
        status, answer = self.exchange(port, ticket)
        self.assertEqual((status, sorted(answer)), (201, ["at_login", "changes", "expires_in",
                                                          "key"]))
        self.assertIs(answer["at_login"], False)
        self.assertNotIn(run.owner_token(self.dirs), out, "the owner token stays where it is")

    def test_the_page_is_told_that_an_entry_starts_the_server(self):
        """With the sign-in, because a server that does not answer cannot be asked."""
        port = self.serve()
        with mock.patch.object(autostart, "has_entry", {"server": True}.get):
            out = self.run_command("server", "page")[1]
            status, answer = self.exchange(port, re.search("#ticket=(.*)", out)[1])
        self.assertEqual((status, answer["at_login"]), (201, True))

    def test_with_open_it_hands_the_address_to_the_browser(self):
        port = self.serve()
        code, out, err, opened = self.run_command("server", "page", "--open")
        self.assertEqual((code, err), (0, ""))
        [address] = re.findall(r"^\s+(http\S+)$", out, re.MULTILINE)
        opened.assert_called_once_with(address)
        self.assertTrue(out.endswith(f"    {address}\n"), "the option is not named to its user")
        self.assertEqual(self.exchange(port, address.partition("#ticket=")[2])[0], 201)

    def test_the_browser_has_no_terminal_and_the_command_keeps_its_own(self):
        """What a browser writes would stand in the middle of the setup's next question."""
        port = self.serve()
        done = subprocess.run([sys.executable, "-c", NOISY], input="typed by the person",
                              capture_output=True, text=True, timeout=60,
                              cwd=Path(cli.__file__).parent.parent)
        self.assertEqual((done.returncode, done.stderr), (0, "the errors of the command\n"))
        self.assertRegex(done.stdout, (
            r"\AThe page opens in this computer's browser\. .*\n\n"
            rf"    http://127\.0\.0\.1:{port}/#ticket=\S+\ntyped by the person\n\Z"))

    ONCE = "within two minutes. It signs one browser in, once, and that browser can "
    LOOK = ONCE + "look for twelve hours and changes nothing:"
    KINDS = (((), ONCE + "change what the page offers for twelve hours:", True),
             (("--read-only",), LOOK, False))
    """The words of the command, how it says until when and for what the address is good, and
    whether the key may change something."""

    def test_it_says_what_the_browser_can_do_and_signs_it_in_for_that(self):
        port = self.serve()
        for words, can, changes in self.KINDS:
            with self.subTest(words=words):
                code, out, err, _ = self.run_command("server", "page", *words)
                said, blank, address, below, last = out.splitlines()
                self.assertEqual((code, err, blank, below), (0, "", "", ""))
                self.assertEqual(last, "With `--open` the command opens it in this computer's "
                                       "browser itself.")
                self.assertEqual(said, f"Open this address in a browser on this computer {can}")
                status, answer = self.exchange(port, address.partition("#ticket=")[2])
                self.assertEqual((status, answer["changes"]), (201, changes))

    def test_with_open_it_says_the_same_of_the_address(self):
        port = self.serve()
        for words, can, changes in self.KINDS:
            with self.subTest(words=words):
                code, out, _, opened = self.run_command("server", "page", "--open", *words)
                self.assertEqual((code, out.splitlines()[0]), (
                    0, "The page opens in this computer's browser. If none appears, open this "
                       f"address yourself {can}"))
                [address] = opened.call_args.args
                self.assertIs(self.exchange(port, address.partition("#ticket=")[2])[1]["changes"],
                              changes)
                _, out, _, _ = self.run_command("server", "page", "--open", *words,
                                                browser=mock.Mock(return_value=False))
                self.assertEqual(out.splitlines()[0], "No browser could be started. Open this "
                                                      f"address in one on this computer {can}")

    MARKS = ({"HERMES_SESSION_ID": "local-7f"},     # a command in the terminal of a chat
             {"HERMES_TURN_LINEAGE": "1"})          # the Python of `execute_code`
    THEIRS = "the person runs `jobos server page --open{}` in a terminal of their own"

    def test_an_address_that_an_agent_asks_for_only_looks(self):
        """With a whole one it could say a yes on the page in the person's place."""
        port = self.serve()
        for marks in self.MARKS:
            with self.subTest(marks=marks), mock.patch.dict(os.environ, marks):
                code, out, err, opened = self.run_command("server", "page")
                said, _, address, _, last = out.splitlines()
                self.assertEqual((code, err, opened.call_count), (0, "", 0))
                self.assertEqual(said, "Open this address in a browser on this computer "
                                       + self.LOOK)
                self.assertEqual(last, (
                    "Because an agent asked for it, this address only looks: `jobos server page "
                    "--open` opens the page on which the person can change things, in this "
                    "computer's browser."))
                self.assertIs(self.exchange(port, address.partition("#ticket=")[2])[1]["changes"],
                              False)
                out = self.run_command("server", "page", "--read-only")[1]
                self.assertTrue(out.endswith("\nWith `--open` the command opens it in this "
                                             "computer's browser itself.\n"), "as it asked for it")

    def test_with_open_an_agent_opens_the_whole_page_for_the_person_and_sees_no_address(self):
        port = self.serve()
        for marks in self.MARKS:
            for words, changes in ((), True), (("--read-only",), False):
                with self.subTest(marks=marks, words=words), mock.patch.dict(os.environ, marks):
                    code, out, err, opened = self.run_command("server", "page", "--open", *words)
                    theirs = self.THEIRS.format("".join(f" {word}" for word in words))
                    self.assertEqual((code, out, err), (
                        0, "The page opens in this computer's browser. If none appears, "
                           f"{theirs}.\n", ""))
                    [address] = opened.call_args.args
                    self.assertIs(self.exchange(port, address.partition("#ticket=")[2])[1]
                                  ["changes"], changes)

    def test_with_open_and_no_browser_an_agent_is_told_who_opens_it(self):
        self.serve()
        with mock.patch.dict(os.environ, self.MARKS[0]):
            code, out, err, _ = self.run_command("server", "page", "--open",
                                                 browser=mock.Mock(return_value=False))
        self.assertEqual((code, out, err), (
            1, "", f"jobos: no browser could be started; {self.THEIRS.format('')}\n"))

    def test_a_server_that_does_not_know_the_word_gives_its_address_all_the_same(self):
        """A server that was started before an update goes on with the older code. It reads no
        body of this request, and each of its keys changes nothing."""
        port = self.serve()

        def older(handler):
            handler.of_page = True
            return {"ticket": handler.service.page.ticket(), "expires_in": page.TICKET_SECONDS}

        with mock.patch.object(page, "ticket", older):
            code, out, err, _ = self.run_command("server", "page", "--read-only")
        self.assertEqual((code, err), (0, ""))
        said, _, address = out.splitlines()[:3]
        self.assertTrue(said.endswith(self.LOOK), said)
        self.assertEqual(self.exchange(port, address.partition("#ticket=")[2])[0], 201)

    def test_with_open_and_no_browser_it_says_so_and_still_prints_the_address(self):
        port = self.serve()
        code, out, err, _ = self.run_command("server", "page", "--open",
                                             browser=mock.Mock(return_value=False))
        self.assertEqual((code, err), (0, ""))
        self.assertIn("No browser", out)
        self.assertIn(f"http://127.0.0.1:{port}/#ticket=", out)

    def test_without_a_server_it_says_so_in_one_sentence(self):
        code, out, err, opened = self.run_command("server", "page", "--open")
        self.assertEqual((code, out, err), (1, "", "jobos: no server runs on this computer; start "
                                                   "it with: jobos server run\n"))
        self.assertEqual(opened.call_count, 0)

    def test_without_a_server_that_starts_at_login_it_names_the_command_of_its_entry(self):
        """The other one fills the terminal, and the server ends with its window."""
        with mock.patch.object(autostart, "has_entry", {"server": True}.get):
            code, _, err, _ = self.run_command("server", "page")
        self.assertEqual((code, err), (1, "jobos: no server runs on this computer; start it with: "
                                          "jobos server autostart on\n"))

    def test_a_server_that_gives_no_ticket_is_said_plainly(self):
        """A server that has shown that it holds the owner token can still fail on the
        request for a ticket, and what it answers then is said as it is."""
        token = run.owner_token(self.dirs)

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"       # the request comes over the connection of the proof

            def answer(self, status, body):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                # It passes for the server of this home, so it holds the home's owner token.
                asked = self.path.startswith("/v1/owner/proof")
                self.answer(200, shown(token, self) if asked else {"ok": True})

            def do_POST(self):
                self.answer(500, {"error": "server",
                                  "message": "the server failed on this request"})

            def log_message(self, *arguments):
                pass

        listener = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        listener.daemon_threads = True
        self.addCleanup(listener.server_close)
        threading.Thread(target=listener.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(listener.shutdown)
        files.write_json(self.dirs.state / "server.json", {
            "pid": os.getpid(), "host": "127.0.0.1", "port": listener.server_address[1]})
        code, out, err, opened = self.run_command("server", "page", "--open")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("jobos: "), err)
        self.assertIn("gives no ticket for the page: the server failed on this request", err)
        self.assertEqual(opened.call_count, 0)

    def test_nothing_is_sent_to_a_listener_that_does_not_show_that_it_holds_the_token(self):
        """A server that was killed leaves its state file behind, and another program may
        listen by now where it did: one of another account, which cannot read the token
        file, or the server of another copy of JobOS, which has a token of its own."""
        token = run.owner_token(self.dirs)
        for name, how in STRANGERS.items():
            with self.subTest(answer=name):
                stand_in = StandIn(self, how)
                files.write_json(self.dirs.state / "server.json", {
                    "pid": os.getpid(), "host": "127.0.0.1", "port": stand_in.port})
                sentence = running.no_proof("127.0.0.1", stand_in.port)
                code, out, err, opened = self.run_command("server", "page", "--open")
                self.assertEqual((code, out, err), (1, "", f"jobos: {sentence}\n"))
                self.assertEqual(opened.call_count, 0)
                with self.assertRaises(ValueError) as refused:
                    page.address("127.0.0.1", stand_in.port, token)
                self.assertEqual(str(refused.exception), sentence)
                self.assertEqual(stand_in.credentials(), [])
                self.assertEqual(stand_in.requests(), [
                    ("GET", "/v1/health"), ("GET", "/v1/owner/proof"), ("GET", "/v1/owner/proof")])

    def test_a_ticket_is_asked_for_once_the_listener_has_shown_that_it_holds_the_token(self):
        token = run.owner_token(self.dirs)
        stand_in = StandIn(self, holder(token), other=lambda method, path: (
            201, {"ticket": "a-ticket", "expires_in": page.TICKET_SECONDS}))
        self.assertEqual(page.address("127.0.0.1", stand_in.port, token),
                         f"http://127.0.0.1:{stand_in.port}/#ticket=a-ticket")
        self.assertEqual(stand_in.requests(), [("GET", "/v1/owner/proof"),
                                               ("POST", "/v1/owner/page-ticket")])
        self.assertTrue(stand_in.credentials() == [f"Bearer {token}"],
                        "the request for a ticket did not carry the owner token of this home")
        # A listener that holds another token than the one that would be sent is no such one.
        with self.assertRaises(ValueError):
            page.address("127.0.0.1", stand_in.port, token + "x")
        self.assertEqual(len(stand_in.credentials()), 1, "a second request carried a token")


class Refusals(unittest.TestCase):
    def test_the_page_refuses_as_the_listener_does(self):
        """What the page refuses is raised as the listener's own refusal, so that it is
        answered as every other one."""
        with self.assertRaises(Refusal) as caught:
            page.local("192.0.2.7", False, "127.0.0.1:8760", 8760)
        self.assertEqual((caught.exception.status, caught.exception.body["error"]),
                         (403, "page_is_local"))
        self.assertIsNone(page.local("127.0.0.1", False, "127.0.0.1:8760", 8760))


if __name__ == "__main__":
    unittest.main()
