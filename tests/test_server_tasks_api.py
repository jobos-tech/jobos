"""The server's side of tasks: the records of tasks as a part of the server's records, and
the two addresses of a reader, asked of a real listener: what each one answers, what it
refuses, who may ask, and that a client reads and files for its own job alone."""

import contextlib
import gc
import http.client
import json
import math
import socket
import sqlite3
import sys
import tempfile
import threading
import unittest
import warnings
from pathlib import Path
from unittest import mock

from jobos.server import app, tasks_api
from jobos.server import notes as notes_module
from jobos.server import store as store_module
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store
from jobos.server.tasks import Tasks
from tests.test_server_tasks import (CHAT, OTHER_CHAT, SINCE, Clock, Failing, delivery, listed,
                                     own, read, said)

OWNER = "owner-token-for-tests"
PLAN, PASS = "/v1/reader/plan?source=teams", "/v1/reader/pass"
KIB, MIB = 1024, 1024 ** 2
LIMITS = {"reads": 5, "rotation": 3, "seconds": 40}

TABLES = {"conversations", "messages", "tasks", "drafts", "readers", "reader_events",
          "reader_since"}
"""The tables of the records of tasks."""


def after(clock, seconds=60):
    """Move the clock on, and give the moment it then shows as a reader counts a message:
    in milliseconds after `SINCE`."""
    clock.now += seconds
    return math.floor(clock.now * 1000) - SINCE


class InTheRecords(unittest.TestCase):
    """The records of tasks as a part of the server's records (`jobos.server.store`)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "server.db"
        self.clock = Clock()

    def open(self):
        store = Store(self.path, clock=self.clock)
        self.addCleanup(store.close)
        return store

    def with_a_task(self, store):
        """The job `acme` with one task, of a message that somebody else sent."""
        store.add_job("acme", "Acme Ltd")
        answer = store.tasks.file("acme", "c_1", delivery(read(said(5))))
        self.assertEqual(answer, {"ok": True, "filed": 1, "closed": 0})
        [task] = store.tasks.tasks("acme")
        return task

    def dump(self):
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            return list(raw.iterdump())

    def tables(self):
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            return {name for name, in raw.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}

    def test_the_store_has_the_tasks_of_its_file_on_its_own_clock(self):
        store = self.open()
        self.assertIsInstance(store.tasks, Tasks)
        self.clock.now += 5
        task = self.with_a_task(store)
        self.assertEqual((task["state"], task["filed"]), ("new", self.clock.now))
        self.assertLessEqual(TABLES, self.tables())

    def test_the_tasks_of_the_store_know_a_draft_that_the_person_sent(self):
        """The store gives its tasks the function that says which draft a message of the
        person's own is. Without that function no message closes a task."""
        store = self.open()
        task = self.with_a_task(store)
        store.tasks.draft("acme", task["id"], "It is attached.")
        sent = own(after(self.clock), "It is attached.")
        self.assertEqual(store.tasks.file("acme", "c_1", delivery(read(sent))),
                         {"ok": True, "filed": 0, "closed": 1})
        [task] = store.tasks.tasks("acme")
        self.assertEqual((task["state"], task["why"]), ("closed", "sent"))

    def test_the_tasks_wait_while_the_stores_connection_is_in_use(self):
        store = self.open()
        store.add_job("acme")
        done = threading.Event()

        def file():
            store.tasks.file("acme", "c_1", delivery(read(said(5))))
            done.set()

        thread = threading.Thread(target=file)
        with store._lock:
            thread.start()
            self.assertFalse(done.wait(0.3), "a delivery went past the lock of the records")
        thread.join(30)
        self.assertTrue(done.is_set())

    def test_a_file_without_tasks_gets_the_tables_when_it_is_opened_and_keeps_what_it_held(self):
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            raw.executescript(store_module._TABLES)
            notes_module.install(raw)
            raw.execute("INSERT INTO meta (key, value) VALUES ('schema', ?)",
                        (str(store_module.SCHEMA),))
            raw.execute("INSERT INTO jobs VALUES ('acme', 'Acme Ltd', 100.0)")
            raw.commit()
        held = self.dump()
        self.assertFalse(TABLES & self.tables())
        store = self.open()
        self.assertLessEqual(TABLES, self.tables())
        self.assertEqual(store.job("acme")["name"], "Acme Ltd")
        self.assertEqual(store.tasks.tasks("acme"), [])
        self.assertEqual(store.tasks.file("acme", "c_1", delivery(read(said(5))))["filed"], 1)
        store.close()
        kept = self.dump()
        for line in held:
            self.assertIn(line, kept)
        self.assertIn(f"INSERT INTO \"meta\" VALUES('schema','{store_module.SCHEMA}');", kept,
                      "new tables are no new schema")

    def test_a_file_that_has_the_tables_is_opened_again_unchanged(self):
        store = self.open()
        task = self.with_a_task(store)
        draft = store.tasks.draft("acme", task["id"], "It is attached.")
        store.close()
        before = self.dump()
        again = self.open()
        [found] = again.tasks.tasks("acme")
        self.assertEqual((found["id"], found["state"], found["draft"]),
                         (task["id"], "ready", "It is attached."))
        self.assertEqual(again.tasks.task("acme", task["id"])["drafts"], [draft])
        again.close()
        self.assertEqual(self.dump(), before)

    def test_the_store_closes_cleanly_with_the_tasks_in_it(self):
        """The tasks work on the store's one connection and open nothing of their own, so
        closing the store leaves nothing open behind them."""
        raised = []
        with mock.patch.object(sys, "unraisablehook", raised.append), \
                warnings.catch_warnings():
            warnings.simplefilter("error", ResourceWarning)
            store = Store(self.path, clock=self.clock)
            try:
                self.with_a_task(store)
                kept = store.tasks
            finally:
                store.close()
            del store
            gc.collect()
            with self.assertRaises(sqlite3.ProgrammingError):
                kept.tasks("acme")
            del kept
            gc.collect()
        self.assertEqual([str(unraisable.exc_value) for unraisable in raised], [])


def padded(body, size):
    """A request's body of exactly `size` bytes: the JSON of `body` and white space."""
    data = json.dumps(body).encode()
    return data + b" " * (size - len(data))


class AddressCase(unittest.TestCase):
    """A real listener on a free loopback port, with records in a temporary place and a
    clock that the test moves. The jobs `acme` and `globex` have a paired computer each."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.clock = Clock()
        self.store = Store(self.root / "server.db", clock=self.clock)
        self.addCleanup(self.store.close)
        self.service = Service(self.store, Archive(self.root), OWNER, clock=self.clock)
        self.server = make_server(self.service)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.store.add_job("acme", "Acme Ltd")
        self.store.add_job("globex")
        self.laptop, self.laptop_token = self.paired("acme", "laptop")
        self.other, self.other_token = self.paired("globex", "other")
        self.tasks = self.store.tasks

    def paired(self, job="acme", name="computer"):
        """A computer that is paired with a job: the client and its token."""
        return self.store.pair(self.store.invite(job), name, "linux")

    def ask(self, method, path, body=None, token=OWNER, headers=None):
        """One request. Returns `(status, answer)`."""
        headers = dict(headers or {})
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        connection = http.client.HTTPConnection(*self.server.server_address[:2], timeout=30)
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def refused(self, expected, method, path, body=None, **more):
        """That a request is refused with this status and word. Returns the sentence."""
        status, answer = self.ask(method, path, body, **more)
        self.assertEqual((status, answer.get("error")), expected, (method, path, answer))
        self.assertEqual(set(answer), {"error", "message"})
        self.assertTrue(answer["message"])
        return answer["message"]

    def deliver(self, *reads, token=None, **more):
        """What a pass read, delivered through the address: by the laptop of `acme` unless
        another token is given."""
        status, answer = self.ask("POST", PASS, delivery(*reads, **more),
                                  token=token or self.laptop_token)
        self.assertEqual(status, 200, answer)
        return answer

    def plan(self, token=None, query=""):
        status, answer = self.ask("GET", PLAN + query, token=token or self.laptop_token)
        self.assertEqual(status, 200, answer)
        return answer

    def head_only(self, path, token, size):
        """The head of a `POST` whose body would have `size` bytes, and none of that body:
        what the server answers to it, and whether it closes the connection afterward."""
        host, port = self.server.server_address[:2]
        sender = socket.create_connection((host, port), timeout=30)
        self.addCleanup(sender.close)
        sender.sendall(f"POST {path} HTTP/1.1\r\nHost: server\r\n"
                       f"Authorization: Bearer {token}\r\n"
                       f"Content-Length: {size}\r\n\r\n".encode())
        response = http.client.HTTPResponse(sender)
        response.begin()
        answer = json.loads(response.read())
        return (response.status, answer["error"]), response.getheader("Connection")

    def page_key(self):
        status, answer = self.ask("POST", "/v1/owner/page-ticket")
        self.assertEqual(status, 201, answer)
        status, answer = self.ask("POST", "/v1/page/session", {"ticket": answer["ticket"]},
                                  token=None)
        self.assertEqual(status, 201, answer)
        return answer["key"]

    def kept(self, job="acme"):
        """How many rows each table of tasks holds for a job."""
        with self.store._lock:
            return {table: self.store._connection.execute(
                f"SELECT COUNT(*) FROM {table} WHERE job = ?", (job,)).fetchone()[0]
                for table in sorted(TABLES)}


class Planning(AddressCase):
    def test_a_client_is_answered_with_the_plan_of_its_job(self):
        self.assertEqual(self.ask("GET", PLAN, token=self.laptop_token),
                         (200, {"since": 0, "known": {}, "force": [], "limits": LIMITS}))
        self.deliver(read(said(5)), **{"list": [listed(), listed(OTHER_CHAT, 1, unread=True)]})
        task = self.tasks.tasks("acme")[0]["id"]
        self.tasks.card("acme", task, "card-1", "working")
        self.clock.now += 61.5
        answer = self.plan()
        self.assertEqual(answer, {
            "since": SINCE, "force": [CHAT], "limits": LIMITS, "known": {
                CHAT: {"index": 0, "section": "chats", "unread": False, "age": 70.75,
                       "last": str(SINCE + 5)},
                OTHER_CHAT: {"index": 1, "section": "chats", "unread": True, "age": None,
                             "last": ""}}})
        self.assertEqual(answer, self.tasks.plan("acme", "teams"), "as the records give it")

    def test_a_plan_is_asked_for_an_application_that_a_reader_delivers_from(self):
        for query in ("", "?source=mail", "?source=", "?sources=teams", "?source=TEAMS",
                      "?source=mail&source=teams"):
            why = self.refused((400, "bad_request"), "GET", "/v1/reader/plan" + query,
                               token=self.laptop_token)
            self.assertEqual(why, "source must be one of: teams", query)
        self.assertEqual(self.plan(query="&source=mail")["since"], 0,
                         "of a key that is given twice the first value counts")

    def test_nothing_else_is_served_at_the_two_addresses(self):
        body = delivery(read(said(5)))
        for method, path in (("POST", PLAN), ("PUT", PLAN), ("GET", PASS), ("PUT", PASS),
                             ("GET", "/v1/reader"), ("GET", "/v1/reader/plan/teams"),
                             ("POST", "/v1/reader/pass/"),
                             ("GET", "/v1/reader/plans?source=teams")):
            status, answer = self.ask(method, path, None if method == "GET" else body,
                                      token=self.laptop_token)
            self.assertEqual((status, answer["error"]), (404, "not_found"), (method, path))
        self.assertEqual(self.kept()["readers"], 0)


class Delivering(AddressCase):
    def test_a_delivery_is_filed_for_the_job_and_the_computer_of_its_token(self):
        body = delivery(read(said(5), said(6, "And the chart, please.")),
                        **{"list": [listed()]})
        self.assertEqual(self.ask("POST", PASS, body, token=self.laptop_token),
                         (200, {"ok": True, "filed": 2, "closed": 0}))
        self.assertEqual([task["text"] for task in self.tasks.tasks("acme")],
                         ["And the chart, please.", "Please send the report."])
        [reader] = self.tasks.reader("acme")
        self.assertEqual((reader["client"], reader["last"], reader["good"]),
                         (self.laptop.id, self.clock.now, self.clock.now))
        self.assertIs(type(reader["client"]), str)
        self.assertEqual(self.ask("POST", PASS, body, token=self.laptop_token),
                         (200, {"ok": True, "filed": 0, "closed": 0}), "read again, the same")

    def test_a_message_of_the_persons_own_that_is_a_draft_closes_its_task(self):
        self.deliver(read(said(5)))
        [task] = self.tasks.tasks("acme")
        self.tasks.draft("acme", task["id"], "It is attached.")
        sent = own(after(self.clock), "It is attached.")
        self.assertEqual(self.deliver(read(sent)), {"ok": True, "filed": 0, "closed": 1})
        [task] = self.tasks.tasks("acme")
        self.assertEqual((task["state"], task["why"], task["closed"]),
                         ("closed", "sent", self.clock.now))

    def test_what_the_records_refuse_of_a_delivery_is_answered_400_and_nothing_is_kept(self):
        for change, names in (({"self": []}, "self"), ({"since": "now"}, "since"),
                              ({"source": "mail"}, "source"), ({"seconds": None}, "seconds"),
                              ({"reads": [read({**said(5), "sent": 5})]},
                               "reads[0].messages[0].sent")):
            body = {**delivery(read(said(5))), **change}
            why = self.refused((400, "bad_request"), "POST", PASS, body,
                               token=self.laptop_token)
            self.assertTrue(why.startswith(names), why)
        self.assertEqual(self.refused((400, "bad_request"), "POST", PASS, b"",
                                      token=self.laptop_token), "source must be one of: teams",
                         "no body is an empty object, which is no delivery")
        self.assertEqual(set(self.kept().values()), {0})
        self.assertEqual(self.plan()["since"], 0)

    def test_a_body_that_is_no_json_object_is_refused_as_everywhere(self):
        for body in (b"not JSON", b"[1]", b'"words"', b"\xff\xfe"):
            self.refused((400, "bad_json"), "POST", PASS, body, token=self.laptop_token)
        self.assertEqual(set(self.kept().values()), {0})

    def test_a_delivery_may_say_more_than_the_records_read(self):
        """The records read the keys they know of a delivery and pass over any other."""
        body = {**delivery(read(said(5))), "ended": 1798120000000, "version": "9"}
        self.assertEqual(self.ask("POST", PASS, body, token=self.laptop_token),
                         (200, {"ok": True, "filed": 1, "closed": 0}))


class WhoMayAskAsAClient(AddressCase):
    def test_two_jobs_neither_reads_the_others_plan_nor_files_into_the_others_records(self):
        """Whatever the body and the query say of a job or a computer."""
        theirs = {"job": "globex", "slug": "globex", "client": self.other.id,
                  "computer": self.other.id}
        body = {**delivery(read(said(5, "For acme.")), **{"list": [listed()]}), **theirs}
        self.assertEqual(self.ask("POST", PASS, body, token=self.laptop_token),
                         (200, {"ok": True, "filed": 1, "closed": 0}))
        self.assertEqual([task["text"] for task in self.tasks.tasks("acme")], ["For acme."])
        self.assertEqual([reader["client"] for reader in self.tasks.reader("acme")],
                         [self.laptop.id])
        self.assertEqual(set(self.kept("globex").values()), {0})
        query = f"&job=acme&client={self.laptop.id}&computer={self.laptop.id}"
        self.assertEqual(self.plan(self.other_token, query),
                         {"since": 0, "known": {}, "force": [], "limits": LIMITS})
        ours = {"job": "acme", "client": self.laptop.id}
        body = {**delivery(read(said(7, "For globex."), chat=OTHER_CHAT), since=SINCE + 1),
                **ours}
        self.assertEqual(self.ask("POST", PASS, body, token=self.other_token)[0], 200)
        self.assertEqual([task["text"] for task in self.tasks.tasks("globex")], ["For globex."])
        self.assertEqual([reader["client"] for reader in self.tasks.reader("globex")],
                         [self.other.id])
        self.assertEqual([task["text"] for task in self.tasks.tasks("acme")], ["For acme."])
        mine = self.plan(self.laptop_token, f"&job=globex&client={self.other.id}")
        self.assertEqual((mine["since"], list(mine["known"])), (SINCE, [CHAT]))
        theirs = self.plan(self.other_token)
        self.assertEqual((theirs["since"], list(theirs["known"])), (SINCE + 1, [OTHER_CHAT]))

    def test_a_client_that_was_revoked_and_one_that_left_are_refused_at_both_addresses(self):
        revoked, revoked_token = self.paired(name="revoked")
        left, left_token = self.paired(name="left")
        self.assertEqual(self.ask("GET", PLAN, token=revoked_token)[0], 200)
        self.assertEqual(self.ask("GET", PLAN, token=left_token)[0], 200)
        self.store.revoke(revoked.id)
        self.store.leave(left.id)
        for token, refusal in ((revoked_token, (410, "revoked")), (left_token, (410, "left"))):
            self.refused(refusal, "GET", PLAN, token=token)
            self.refused(refusal, "POST", PASS, delivery(read(said(5))), token=token)
        self.assertEqual(set(self.kept().values()), {0})

    def test_only_a_clients_token_asks_at_the_two_addresses(self):
        key = self.page_key()
        for token in (None, "wrong", OWNER, key):
            self.refused((401, "unauthorized"), "GET", PLAN, token=token)
            self.refused((401, "unauthorized"), "POST", PASS, delivery(read(said(5))),
                         token=token)
        self.assertEqual(set(self.kept().values()), {0})


class Sizes(AddressCase):
    def test_a_delivery_of_exactly_4_mib_is_parsed_and_one_byte_more_is_refused_unread(self):
        self.assertEqual(tasks_api.PASS_BYTES, 4 * MIB)
        body = delivery(read(said(5)))
        self.assertEqual(self.ask("POST", PASS, padded(body, 4 * MIB), token=self.laptop_token),
                         (200, {"ok": True, "filed": 1, "closed": 0}))
        # Of a longer one the server reads nothing: it answers the head alone, at once.
        refusal, connection = self.head_only(PASS, self.laptop_token, 4 * MIB + 1)
        self.assertEqual((refusal, connection), ((413, "too_large"), "close"))
        why = self.refused((413, "too_large"), "POST", PASS,
                           padded(delivery(read(said(6))), 4 * MIB + 1), token=self.laptop_token)
        self.assertIn("4096 KiB", why)
        self.assertEqual(self.kept()["tasks"], 1, "nothing of it was filed")

    def test_the_other_requests_of_a_client_keep_their_64_kib(self):
        self.assertEqual(self.ask("POST", "/v1/status", padded({}, 64 * KIB),
                                  token=self.laptop_token)[0], 200)
        why = self.refused((413, "too_large"), "POST", "/v1/status", padded({}, 64 * KIB + 1),
                           token=self.laptop_token)
        self.assertIn("64 KiB", why)
        self.assertEqual(app.MAX_JSON_BYTES, 64 * KIB)

    def test_a_delivery_is_refused_for_its_token_before_its_size(self):
        refusal, _ = self.head_only(PASS, "wrong", 4 * MIB + 1)
        self.assertEqual(refusal, (401, "unauthorized"))


class Faults(AddressCase):
    """What is the server's own fault is answered 500, keeps nothing of the request and
    leaves the records free for the next one."""

    def test_a_draft_named_that_was_not_offered_is_the_servers_fault_and_keeps_nothing(self):
        self.deliver(read(said(5)))
        [task] = self.tasks.tasks("acme")
        self.tasks.draft("acme", task["id"], "It is attached.")
        before, filed_at = self.kept(), self.tasks.reader("acme")[0]["last"]
        rows = [own(after(self.clock), "It is attached."), said(after(self.clock, 1), "Thanks.")]
        with mock.patch.object(self.tasks, "_answered", return_value={
                "draft": 999, "share": 1.0, "how": "same"}), \
                self.assertLogs("jobos.server", "ERROR"):
            why = self.refused((500, "server"), "POST", PASS, delivery(read(*rows)),
                               token=self.laptop_token)
        self.assertEqual(why, "the server failed on this request")
        self.assertEqual(self.kept(), before)
        self.assertEqual(self.tasks.reader("acme")[0]["last"], filed_at)
        self.assertEqual(self.tasks.tasks("acme")[0]["state"], "ready")
        self.assertEqual(self.deliver(read(*rows)), {"ok": True, "filed": 1, "closed": 1})

    def test_a_write_that_fails_is_the_servers_fault_and_a_good_delivery_is_filed_after_it(self):
        failing = Failing(self.store._connection, "INTO tasks", once=True)
        with mock.patch.object(self.tasks, "_connection", failing), \
                self.assertLogs("jobos.server", "ERROR"):
            self.refused((500, "server"), "POST", PASS, delivery(read(said(5))),
                         token=self.laptop_token)
            self.assertIn("BEGIN IMMEDIATE", failing.statements)
            self.assertFalse(self.store._connection.in_transaction)
            self.assertEqual(set(self.kept().values()), {0})
            self.assertEqual(self.plan()["since"], 0)
            self.assertEqual(self.deliver(read(said(5))), {"ok": True, "filed": 1, "closed": 0})
        self.assertEqual(self.kept()["tasks"], 1)


if __name__ == "__main__":
    unittest.main()
