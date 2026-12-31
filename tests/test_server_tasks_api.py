"""The server's side of tasks: the records of tasks as a part of the server's records, and
the two addresses of a reader and the six of the owner's side, asked of a real listener:
what each one answers, what it refuses, who may ask, and that two jobs never see each
other's messages and tasks."""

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
from jobos.server import tasks as tasks_module
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store
from jobos.server.tasks import Tasks
from tests.test_server_tasks import (CHAT, OTHER_CHAT, SINCE, UNSOURCED, Clock, Failing, delivery,
                                     listed, own, read, said)

OWNER = "owner-token-for-tests"
PLAN, PASS = "/v1/reader/plan?source=teams", "/v1/reader/pass"
KIB, MIB = 1024, 1024 ** 2
LIMITS = {"reads": 5, "rotation": 3, "seconds": 40}
ICON = {"front": 0, "say": []}
"""What a plan has for JobOS's icon where no task is the person's to do."""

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
        self.assertEqual(again.tasks.task("acme", task["id"])["drafts"], [{**draft, **UNSOURCED}])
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
                         (200, {"since": 0, "known": {}, "force": [], "limits": LIMITS, **ICON}))
        self.deliver(read(said(5)), **{"list": [listed(), listed(OTHER_CHAT, 1, unread=True)]})
        task = self.tasks.tasks("acme")[0]["id"]
        self.tasks.card("acme", task, "card-1", "working")
        self.clock.now += 61.5
        answer = self.plan()
        self.assertEqual(answer, {
            **ICON, "since": SINCE, "force": [CHAT], "limits": LIMITS, "known": {
                CHAT: {"index": 0, "section": "chats", "unread": False, "age": 70.75,
                       "last": str(SINCE + 5)},
                OTHER_CHAT: {"index": 1, "section": "chats", "unread": True, "age": None,
                             "last": ""}}})
        self.assertEqual(answer, {**self.tasks.plan("acme", "teams"), **ICON},
                         "as the records give it")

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
                         {"since": 0, "known": {}, "force": [], "limits": LIMITS, **ICON})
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


TASKS, READER = "/v1/owner/jobs/acme/tasks", "/v1/owner/jobs/acme/reader"
UNSAID = {"who": "nobody", "whom": "", "what": "", "missing": "", "to_do": "", "by": None,
          "kind": "", "follow": None, "link": "", "own": None, "lost": None, "replaces": None,
          "part_of": None, "standing": None}
"""What the list says of a new task beside its message, where the reader told nothing more."""
LISTED = {"id", "state", "why", "note", "card", "filed", "closed", "source", "conversation",
          "title", "message", "version", "author", "text", "draft", *UNSAID}
"""What the list says of a task, and what one task says besides."""
WHOLE = LISTED | {"asked", "earlier", "later", "drafts", "rests_on", "parts"}


class OwnerCase(AddressCase):
    """The owner's side: a task of `acme` is filed through the reader's address, and asked
    for and changed through the owner's."""

    def filed(self, number=5, text="Please send the report.", chat=CHAT, token=None):
        """The id of a task that waits: a message of somebody else was delivered."""
        self.deliver(read(said(number, text), chat=chat), token=token,
                     **{"list": [listed(chat)]})
        job = "globex" if token == self.other_token else "acme"
        [task] = [task for task in self.tasks.tasks(job)
                  if (task["conversation"], task["message"]) == (chat, str(SINCE + number))]
        return task["id"]

    def listing(self, query="", job="acme"):
        status, answer = self.ask("GET", f"/v1/owner/jobs/{job}/tasks{query}")
        self.assertEqual((status, set(answer)),
                         (200, {"tasks", "aside", "looks", "not_sent", "told", "last",
                                "read_meetings", "zone"}), answer)
        return answer["tasks"]

    def one(self, identifier, job="acme"):
        status, answer = self.ask("GET", f"/v1/owner/jobs/{job}/tasks/{identifier}")
        self.assertEqual((status, set(answer)), (200, {"task"}), answer)
        return answer["task"]

    def change(self, identifier, what, body=None, job="acme", **more):
        """One request that changes a task. Returns `(status, answer)`."""
        return self.ask("POST", f"/v1/owner/jobs/{job}/tasks/{identifier}/{what}", body, **more)

    def unchanged(self, identifier, call, *args, **more):
        """That a request leaves a task as it was. Returns what the request returned."""
        before = self.tasks.task("acme", identifier)
        result = call(*args, **more)
        self.assertEqual(self.tasks.task("acme", identifier), before)
        return result


class Listing(OwnerCase):
    def test_the_tasks_of_a_job_are_answered_as_the_records_give_them(self):
        looks = {"used": 0, "most": 20, "asked_at": None, "tells": False}
        self.assertEqual(self.ask("GET", TASKS), (200, {
            "tasks": [], "aside": {}, "looks": looks, "not_sent": [], "told": [], "last": None,
            "read_meetings": False, "zone": None}))
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.assertEqual(self.ask("GET", TASKS)[1]["zone"], "UTC",
                         "a page that is open learns by it that another zone was set")
        first = self.filed(5)
        self.clock.now += 60
        second = self.filed(6, "And the chart, please.", OTHER_CHAT)
        self.tasks.draft("acme", second, "Both are attached.")
        found = self.listing()
        self.assertEqual([task["id"] for task in found], [second, first], "newest first")
        stands = [task.pop("standing") for task in found]
        self.assertEqual([one and one["word"] for one in stands], [None, "old"])
        found = [{**task, "standing": None} for task in found]
        self.assertEqual(found, self.tasks.tasks("acme"))
        self.assertEqual(found[1], {
            "id": first, "state": "new", "why": None, "note": "", "card": None,
            "filed": self.clock.now - 60, "closed": None, "source": "teams",
            "conversation": CHAT, "title": "Ben Sample", "message": str(SINCE + 5),
            "version": 1, "author": "Ben Sample", "text": "Please send the report.",
            "draft": None, **UNSAID, "kind": "two"})
        self.assertEqual((set(found[0]), found[0]["state"], found[0]["draft"]),
                         (LISTED, "ready", "Both are attached."))
        self.assertEqual(self.listing(job="globex"), [])

    def test_a_state_narrows_the_list_and_without_one_all_are_given(self):
        ids = {}
        for number, state in enumerate(("new", "working", "ready", "closed")):
            ids[state] = self.filed(5 + number, chat=f"19:{state}@thread.v2")
            self.clock.now += 1
        self.tasks.card("acme", ids["working"], "card-1", "working")
        self.tasks.draft("acme", ids["ready"], "It is attached.")
        self.tasks.close("acme", ids["closed"], "dismissed")
        for state, identifier in ids.items():
            self.assertEqual([task["id"] for task in self.listing(f"?state={state}")],
                             [identifier], state)
        self.assertEqual([task["id"] for task in self.listing("?state=open")],
                         [ids["ready"], ids["working"], ids["new"]])
        self.assertEqual(len(self.listing()), 4)
        self.assertEqual(len(self.listing("?states=new")), 4, "another key asks for no state")
        self.assertEqual([task["id"] for task in self.listing("?state=closed&state=new")],
                         [ids["closed"]], "of a key that is given twice the first value counts")
        for query in ("?state=done", "?state=", "?state=NEW", "?state=new,ready",
                      "?state=&state=new"):
            why = self.refused((400, "bad_request"), "GET", TASKS + query)
            self.assertEqual(why, "state must be one of: open, answered, new, working, "
                                  "ready, yours, waiting, aside, closed")

    def test_one_task_is_answered_whole_or_as_not_found(self):
        self.deliver(read(said(3, "Good morning."), own(4, "Good morning to you."), said(5),
                          said(6, "Today, if you can.")))
        identifier = self.tasks.tasks("acme")[1]["id"]
        draft = self.tasks.draft("acme", identifier, "It is attached.")
        task = self.one(identifier)
        self.assertEqual(task, self.tasks.task("acme", identifier))
        self.assertEqual(set(task), WHOLE)
        self.assertEqual((task["asked"]["text"], task["asked"]["author"], task["asked"]["own"]),
                         ("Please send the report.", "Ben Sample", False))
        self.assertEqual([(said["text"], said["own"]) for said in task["earlier"]],
                         [("Good morning.", False), ("Good morning to you.", True)])
        self.assertEqual([said["text"] for said in task["later"]], ["Today, if you can."])
        self.assertEqual(task["drafts"], [{**draft, **UNSOURCED}])
        for missing in ("999", "0", "abc", "1.0", "-1", f"{identifier}x"):
            why = self.refused((404, "not_found"), "GET", f"{TASKS}/{missing}")
            self.assertEqual(why, "this job has no task of that number")
        self.refused((404, "not_found"), "GET", f"/v1/owner/jobs/globex/tasks/{identifier}")

    def test_of_a_message_that_its_author_deleted_nothing_is_given_of_what_it_held(self):
        """What somebody took back is shown to nobody again. That they wrote, and when, stays: what
        follows it can be the answer to it. The message of a task itself is as the task holds it,
        because its deletion closes the task."""
        held = {"quote": "Ada Example 10:02 Where are they?", "files": ["plan.pdf"], "images": 1}
        first, other = said(3, "The returns are in the south.", **held), said(6, "In May.", **held)
        self.deliver(read(first, own(4, "Thank you."), said(5), other, said(7, "Or in June?")))
        tasks = {task["message"]: task["id"] for task in self.tasks.tasks("acme")}
        task, taken_back = tasks[str(SINCE + 5)], tasks[str(SINCE + 6)]
        before, its = self.one(task), self.one(taken_back)
        self.assertEqual([set(one) for one in (*before["earlier"], *before["later"])],
                         [{"id", "author", "own", "sent", "text", "quote", "files", "images",
                           "edited", "context"}] * 4)
        self.deliver(read(*({**said(number, "", author=""), "gone": True} for number in (3, 6))))
        after = self.one(task)
        for part, number in (("earlier", 3), ("later", 6)):
            [deleted, *others] = after[part]
            self.assertEqual((deleted["author"], deleted["sent"]), ("Ben Sample", SINCE + number))
            self.assertEqual(deleted, {**before[part][0], "text": "", "quote": "", "files": [],
                                       "images": 0, "gone": True})
            self.assertEqual(others, before[part][1:])
        self.assertEqual(self.one(taken_back)["asked"], its["asked"])
        self.deliver(read(first, other))
        self.assertEqual([self.one(task)[part] for part in ("earlier", "later")],
                         [before["earlier"], before["later"]], "the reader found their words again")

    def test_a_job_that_the_server_does_not_have_is_said_at_every_address(self):
        identifier = self.filed()
        nowhere = "/v1/owner/jobs/nowhere"
        for method, path, body in (
                ("GET", f"{nowhere}/tasks", None), ("GET", f"{nowhere}/tasks/{identifier}", None),
                ("POST", f"{nowhere}/tasks/{identifier}/draft", {"text": "It is attached."}),
                ("POST", f"{nowhere}/tasks/{identifier}/close", {"why": "dismissed"}),
                ("POST", f"{nowhere}/tasks/{identifier}/card",
                 {"card": "card-1", "state": "working"}),
                ("GET", f"{nowhere}/reader", None)):
            why = self.refused((404, "no_job"), method, path, body)
            self.assertIn("nowhere", why)
        self.assertEqual(self.one(identifier)["state"], "new")

    def test_nothing_else_is_served_under_these_addresses(self):
        identifier = self.filed()
        one = f"{TASKS}/{identifier}"
        for method, path in (("POST", TASKS), ("PUT", TASKS), ("POST", one), ("PUT", one),
                             ("GET", f"{one}/draft"), ("GET", f"{one}/close"),
                             ("GET", f"{one}/card"), ("PUT", f"{one}/draft"),
                             ("POST", f"{one}/draft/again"), ("POST", f"{one}/dismiss"),
                             ("POST", f"{one}/remove"), ("GET", f"{TASKS}/"),
                             ("POST", READER), ("GET", f"{READER}/events"),
                             ("GET", "/v1/owner/jobs/acme/readers")):
            body = None if method == "GET" else {"text": "Anew.", "why": "dismissed"}
            status, answer = self.unchanged(identifier, self.ask, method, path, body)
            self.assertEqual((status, answer["error"]), (404, "not_found"), (method, path))
            self.assertEqual(answer["message"], "there is nothing at this address")


class Changing(OwnerCase):
    def test_a_draft_is_stored_and_answered_and_its_task_is_ready(self):
        identifier = self.filed()
        self.clock.now += 30
        status, answer = self.change(identifier, "draft", {"text": "It is attached."})
        self.assertEqual((status, answer), (201, {"draft": {
            "id": answer["draft"]["id"], "task": identifier, "conversation": CHAT,
            "state": "ready", "text": "It is attached.", "created": self.clock.now,
            "replaced": None, "sent": None}}))
        [task] = self.listing("?state=ready")
        self.assertEqual((task["id"], task["draft"]), (identifier, "It is attached."))
        status, newer = self.change(identifier, "draft", {"text": "It is attached, anew."})
        self.assertEqual(status, 201)
        self.assertEqual([(draft["state"], draft["text"]) for draft in
                          self.one(identifier)["drafts"]],
                         [("superseded", "It is attached."), ("ready", "It is attached, anew.")])

    def test_a_draft_that_cannot_be_stored_is_refused_and_nothing_is_kept(self):
        identifier = self.filed()
        for body, says in (({}, "text must be text"), ({"text": None}, "text must be text"),
                           ({"text": 5}, "text must be text"),
                           ({"text": " \n"}, "text must hold the words of the draft"),
                           ({"text": "x" * 6001}, "text is longer than 6000 characters"),
                           (b"", "text must be text")):
            status, answer = self.unchanged(identifier, self.change, identifier, "draft", body)
            self.assertEqual((status, answer), (400, {"error": "bad_request", "message": says}))
        self.assertEqual(self.change(identifier, "draft", {"text": "x" * 6000})[0], 201)
        self.refused((404, "not_found"), "POST", f"{TASKS}/999/draft", {"text": "Words."})
        self.tasks.close("acme", identifier, "dismissed")
        status, answer = self.unchanged(identifier, self.change, identifier, "draft",
                                        {"text": "Too late."})
        self.assertEqual((status, answer["error"]), (409, "not_allowed"))

    def test_a_long_draft_of_characters_beyond_the_basic_plane_has_to_be_sent_as_utf8(self):
        """A request that stores a draft keeps the 64 KiB of the others. A draft of 6,000
        characters fits in them, but for one whose characters are written as escapes of
        twelve bytes each."""
        identifier = self.filed()
        text = "\U0001f600" * 6000
        escaped = json.dumps({"text": text}).encode()
        self.assertEqual(len(escaped), 6000 * 12 + 12)
        self.unchanged(identifier, self.refused, (413, "too_large"), "POST",
                       f"{TASKS}/{identifier}/draft", escaped)
        as_utf8 = json.dumps({"text": text}, ensure_ascii=False).encode("utf-8")
        self.assertEqual(len(as_utf8), 6000 * 4 + 12)
        status, answer = self.change(identifier, "draft", as_utf8)
        self.assertEqual((status, answer["draft"]["text"]), (201, text))

    def test_a_task_is_closed_as_dismissed_or_as_needing_no_reply(self):
        first, second = self.filed(5), self.filed(6, chat=OTHER_CHAT)
        self.clock.now += 60
        status, answer = self.change(first, "close", {"why": "dismissed",
                                                      "note": "Answered by telephone."})
        self.assertEqual((status, set(answer), set(answer["task"])), (200, {"task"}, LISTED))
        self.assertEqual(answer["task"], self.tasks.tasks("acme", "closed")[0])
        self.assertEqual((answer["task"]["id"], answer["task"]["why"], answer["task"]["note"],
                          answer["task"]["closed"]),
                         (first, "dismissed", "Answered by telephone.", self.clock.now))
        status, answer = self.change(second, "close", {"why": "no_reply"})
        self.assertEqual((status, answer["task"]["state"], answer["task"]["why"],
                          answer["task"]["note"]), (200, "closed", "no_reply", ""))
        again = self.unchanged(first, self.change, first, "close", {"why": "no_reply",
                                                                    "note": "Nothing to send."})
        self.assertEqual((again[0], again[1]["task"]["why"]), (200, "dismissed"),
                         "closing a closed task answers what it is")

    def test_a_closing_that_the_records_do_not_allow_is_refused(self):
        identifier = self.filed()
        words = "why must be one of: dismissed, no_reply, done"
        for body, says in (({}, words), ({"why": "sent"}, words), ({"note": "Not for me."}, words),
                           ({"why": "dismissed", "note": None}, "note must be text"),
                           ({"why": "dismissed", "note": "n" * 1001},
                            "note has 1001 characters and may have 1000")):
            status, answer = self.unchanged(identifier, self.change, identifier, "close", body)
            self.assertEqual((status, answer), (400, {"error": "bad_request", "message": says}))
        self.refused((404, "not_found"), "POST", f"{TASKS}/999/close", {"why": "dismissed"})
        self.tasks.draft("acme", identifier, "It is attached.")
        status, answer = self.unchanged(identifier, self.change, identifier, "close",
                                        {"why": "no_reply"})
        self.assertEqual((status, answer["error"]), (409, "not_allowed"))
        self.assertIn("draft", answer["message"])

    def test_what_is_reported_of_a_card_is_taken_to_its_task(self):
        identifier = self.filed()
        steps = (({"card": "card-1", "state": "queued"}, ("new", None, "")),
                 ({"card": "card-1", "state": "working"}, ("working", None, "")),
                 ({"card": "card-1", "state": "blocked", "note": "The sign-in was refused."},
                  ("working", None, "The sign-in was refused.")),
                 ({"card": "card-1", "state": "ended"},
                  ("closed", "no_reply", "The sign-in was refused.")))
        for body, (state, why, note) in steps:
            status, answer = self.change(identifier, "card", body)
            self.assertEqual((status, set(answer), set(answer["task"])), (200, {"task"}, LISTED))
            task = answer["task"]
            self.assertEqual((task["id"], task["card"], task["state"], task["why"], task["note"]),
                             (identifier, "card-1", state, why, note), body)
        self.assertEqual(self.change(self.filed(6), "card", {"card": 17, "state": "queued"})[1][
            "task"]["card"], "17", "a card may be named by a number")

    def test_a_report_about_a_card_that_the_records_do_not_allow_is_refused(self):
        identifier = self.filed()
        states = "state must be one of: queued, working, blocked, ended"
        for body, says in (({}, states), ({"card": "card-1"}, states),
                           ({"card": "card-1", "state": "done"}, states),
                           ({"state": "working"}, "card must be text"),
                           ({"card": " ", "state": "working"}, "card must be the id of the card"),
                           ({"card": "c" * 101, "state": "working"},
                            "card has 101 characters and may have 100"),
                           ({"card": "card-1", "state": "working", "note": "n" * 1001},
                            "note has 1001 characters and may have 1000")):
            status, answer = self.unchanged(identifier, self.change, identifier, "card", body)
            self.assertEqual((status, answer), (400, {"error": "bad_request", "message": says}))
        self.refused((404, "not_found"), "POST", f"{TASKS}/999/card",
                     {"card": "card-1", "state": "working"})
        self.assertEqual(self.change(identifier, "card", {"card": "card-1",
                                                          "state": "working"})[0], 200)
        status, answer = self.unchanged(identifier, self.change, identifier, "card",
                                        {"card": "card-2", "state": "blocked"})
        self.assertEqual((status, answer), (409, {"error": "not_allowed",
                                                  "message": "this task has another card"}))

    def test_a_key_that_an_address_does_not_name_is_refused_so_that_it_is_noticed(self):
        identifier = self.filed()
        for what, body, unknown in (
                ("draft", {"text": "It is attached.", "txt": "It is."}, "txt"),
                ("draft", {"text": "It is attached.", "note": "A note."}, "note"),
                ("close", {"why": "dismissed", "notes": "Not for me."}, "notes"),
                ("close", {"why": "dismissed", "text": "Not for me."}, "text"),
                ("card", {"card": "card-1", "state": "working", "status": "working"}, "status"),
                ("card", {"card": "card-1", "state": "working", "why": "no_reply"}, "why")):
            status, answer = self.unchanged(identifier, self.change, identifier, what, body)
            self.assertEqual((status, answer["error"]), (400, "bad_request"), body)
            self.assertIn(f"not: {unknown}", answer["message"])
            for named in set(body) - {unknown}:
                self.assertIn(named, answer["message"].partition(" and not: ")[0])
        status, answer = self.change(identifier, "close", {"b": 1, "why": "dismissed", "a": 2})
        self.assertEqual(answer["message"], "this request takes why, note and not: a, b")

    def test_a_body_that_is_no_json_object_is_refused_as_everywhere(self):
        identifier = self.filed()
        for what in ("draft", "close", "card"):
            for body in (b"not JSON", b"[1]", b'"words"'):
                status, answer = self.unchanged(identifier, self.change, identifier, what, body)
                self.assertEqual((status, answer["error"]), (400, "bad_json"), what)

    def test_the_three_requests_that_change_a_task_keep_the_64_kib_of_the_others(self):
        for number, (what, body, done) in enumerate((
                ("draft", {"text": "It is attached."}, 201),
                ("close", {"why": "dismissed"}, 200),
                ("card", {"card": "card-1", "state": "working"}, 200))):
            identifier = self.filed(5 + number)
            why = self.unchanged(identifier, self.refused, (413, "too_large"), "POST",
                                 f"{TASKS}/{identifier}/{what}", padded(body, 64 * KIB + 1))
            self.assertIn("64 KiB", why)
            refusal, connection = self.head_only(f"{TASKS}/{identifier}/{what}", OWNER,
                                                 64 * KIB + 1)
            self.assertEqual((refusal, connection), ((413, "too_large"), "close"), what)
            self.assertEqual(self.change(identifier, what, padded(body, 64 * KIB))[0], done)

    def test_a_write_that_fails_is_the_servers_fault_and_the_same_request_is_done_after_it(self):
        for number, (what, body, statement, done) in enumerate((
                ("draft", {"text": "It is attached."}, "INTO drafts", 201),
                ("close", {"why": "dismissed"}, "UPDATE tasks SET state", 200),
                ("card", {"card": "card-1", "state": "working"}, "SET card", 200))):
            identifier = self.filed(5 + number)
            failing = Failing(self.store._connection, statement, once=True)
            with mock.patch.object(self.tasks, "_connection", failing), \
                    self.assertLogs("jobos.server", "ERROR"):
                status, answer = self.unchanged(identifier, self.change, identifier, what, body)
                self.assertEqual((status, answer["error"]), (500, "server"), what)
                self.assertFalse(self.store._connection.in_transaction)
                self.assertEqual(self.change(identifier, what, body)[0], done, what)


class Readers(OwnerCase):
    def test_the_health_and_the_events_of_a_jobs_readers_come_in_one_answer(self):
        self.assertEqual(self.ask("GET", READER), (200, {"readers": [], "events": []}))
        self.deliver(read(said(5), mark="lost"), **{"list": [listed()]})
        self.clock.now += 60
        for _ in range(3):
            self.deliver(ok=False, error="signed_out",
                         detail="The application asks for a sign-in.")
        status, answer = self.ask("GET", READER)
        self.assertEqual((status, set(answer)), (200, {"readers", "events"}))
        self.assertEqual(answer, {"readers": self.tasks.reader("acme"),
                                  "events": self.tasks.events("acme")})
        [reader] = answer["readers"]
        self.assertEqual((reader["client"], reader["source"], reader["last"], reader["good"],
                          reader["error"], reader["detail"], reader["failed"]),
                         (self.laptop.id, "teams", self.clock.now, self.clock.now - 60,
                          "signed_out", "The application asks for a sign-in.", 3))
        self.assertEqual([(event["kind"], event["client"], event["title"])
                          for event in answer["events"]],
                         [("failing", self.laptop.id, ""), ("mark_lost", self.laptop.id,
                                                            "Ben Sample")])
        self.assertEqual(self.ask("GET", "/v1/owner/jobs/globex/reader"),
                         (200, {"readers": [], "events": []}))

    def test_the_newest_50_events_are_given_unless_another_number_is_asked_for(self):
        chats = [f"19:{number}@thread.v2" for number in range(30)]
        for _ in range(2):
            self.deliver(*[read(chat=chat, mark="lost") for chat in chats])

        def events(query=""):
            status, answer = self.ask("GET", READER + query)
            self.assertEqual(status, 200, answer)
            return [event["id"] for event in answer["events"]]

        self.assertEqual(events(), list(range(60, 10, -1)))
        self.assertEqual(tasks_api.EVENTS, 50)
        self.assertEqual(events("?events=1"), [60])
        self.assertEqual(events("?events=007"), list(range(60, 53, -1)))
        self.assertEqual(len(events("?events=500")), 60)
        self.assertEqual(len(events("?event=1")), 50, "another key asks for no number")
        self.assertEqual(tasks_module.EVENTS_LIMIT, 500)
        for query in ("?events=0", "?events=501", "?events=ten", "?events=", "?events=-1",
                      "?events=1.5", "?events=%2B5", "?events=5%0A", "?events=1e2",
                      "?events=" + "9" * 30, "?events=%D9%A5", "?events=0x10"):
            why = self.refused((400, "bad_request"), "GET", READER + query)
            self.assertEqual(why, "events must be a whole number from 1 to 500", query)


class WhoMayAskAsTheOwner(OwnerCase):
    def requests(self, identifier):
        """A request to each of the six addresses, with the word that refuses it to a page key,
        and None where the key reads. The page may close a task, and its browser names it as the
        origin of that request, which nothing here does."""
        one = f"{TASKS}/{identifier}"
        return (("GET", TASKS, None, None), ("GET", one, None, None),
                ("POST", f"{one}/draft", {"text": "Written by another."}, "page_reads"),
                ("POST", f"{one}/close", {"why": "dismissed"}, "other_origin"),
                ("POST", f"{one}/card", {"card": "card-9", "state": "working"}, "page_reads"),
                ("GET", READER, None, None))

    def test_every_address_is_the_owners_on_this_computer(self):
        identifier = self.filed()
        for method, path, body, _ in self.requests(identifier):
            for token, headers, refusal in (
                    (None, {}, (401, "unauthorized")), ("wrong", {}, (401, "unauthorized")),
                    (self.laptop_token, {}, (401, "unauthorized")),
                    (OWNER, {"X-Forwarded-For": "192.0.2.7"}, (403, "owner_is_local")),
                    (OWNER, {"Forwarded": "for=192.0.2.7"}, (403, "owner_is_local"))):
                self.unchanged(identifier, self.refused, refusal, method, path, body,
                               token=token, headers=headers)

    def test_a_page_key_reads_there_and_changes_nothing_without_the_origin_of_its_page(self):
        identifier = self.filed()
        key = self.page_key()
        for method, path, body, refusal in self.requests(identifier):
            if refusal is None:
                status, answer = self.ask(method, path, token=key)
                self.assertEqual((status, answer), self.ask(method, path), path)
                self.assertEqual(status, 200)
                self.refused((403, "page_is_local"), method, path, token=key,
                             headers={"X-Forwarded-For": "192.0.2.7"})
                for other in ("POST", "PUT"):
                    self.unchanged(identifier, self.refused, (403, "page_reads"), other, path,
                                   {"text": "Written by another."}, token=key)
            else:
                self.unchanged(identifier, self.refused, (403, refusal), method, path, body,
                               token=key)
        for path in (f"{TASKS}/{identifier}/draft", f"{TASKS}/{identifier}/close",
                     f"{TASKS}/{identifier}/card", f"{TASKS}/", f"{READER}/"):
            self.refused((403, "page_reads"), "GET", path, token=key)
        self.assertEqual(self.ask("GET", f"{TASKS}?state=new", token=key)[1]["tasks"][0]["id"],
                         identifier, "the key reads a narrowed list as well")

    def test_two_jobs_neither_sees_nor_changes_a_task_of_the_other(self):
        ours = self.filed(5, "This is for acme.")
        theirs = self.filed(5, "This is for globex.", token=self.other_token)
        self.assertEqual(ours, 1)
        self.assertEqual(theirs, 2)
        for identifier, job, other in ((ours, "acme", "globex"), (theirs, "globex", "acme")):
            self.assertEqual([task["id"] for task in self.listing(job=job)], [identifier])
            there = f"/v1/owner/jobs/{other}/tasks/{identifier}"
            self.refused((404, "not_found"), "GET", there)
            self.refused((404, "not_found"), "POST", f"{there}/draft", {"text": "Taken over."})
            self.refused((404, "not_found"), "POST", f"{there}/close", {"why": "dismissed"})
            self.refused((404, "not_found"), "POST", f"{there}/card",
                         {"card": "card-1", "state": "ended"})
            self.assertEqual(self.one(identifier, job)["state"], "new")
        status, answer = self.ask("GET", "/v1/owner/jobs/globex/reader")
        self.assertEqual([reader["client"] for reader in answer["readers"]], [self.other.id])
        self.assertEqual(self.change(theirs, "close", {"why": "dismissed"}, job="globex")[0], 200)
        self.assertEqual(self.one(ours)["state"], "new")


class TheWholeWay(OwnerCase):
    def test_from_a_colleagues_message_to_a_task_that_is_closed_as_sent(self):
        # A computer is paired and its reader asks what is known: nothing yet.
        status, paired = self.ask("POST", "/v1/pair", {
            "code": self.store.invite("acme"), "name": "desk", "system": "linux"}, token=None)
        self.assertEqual(status, 201, paired)
        token = paired["token"]
        self.assertEqual(self.ask("GET", PLAN, token=token),
                         (200, {"since": 0, "known": {}, "force": [], "limits": LIMITS, **ICON}))
        # Its first pass reads a message of somebody else, which becomes a task.
        asked = said(5, "Please send the report by Friday.")
        status, answer = self.ask("POST", PASS, delivery(read(asked), **{"list": [listed()]}),
                                  token=token)
        self.assertEqual((status, answer), (200, {"ok": True, "filed": 1, "closed": 0}))
        [task] = self.listing("?state=new")
        self.assertEqual((task["author"], task["title"], task["text"], task["draft"]),
                         ("Ben Sample", "Ben Sample", "Please send the report by Friday.", None))
        # An agent takes it and stores the reply that the person is to send.
        self.assertEqual(self.change(task["id"], "card", {"card": "card-1",
                                                          "state": "working"})[0], 200)
        self.assertEqual(self.one(task["id"])["asked"]["text"],
                         "Please send the report by Friday.")
        self.clock.now += 30
        status, answer = self.change(task["id"], "draft",
                                     {"text": "It is attached.\nThe chart is on page two."})
        self.assertEqual(status, 201, answer)
        [ready] = self.listing("?state=open")
        self.assertEqual((ready["id"], ready["state"], ready["draft"]),
                         (task["id"], "ready", "It is attached.\nThe chart is on page two."))
        # The next plan has the conversation read at once, for the answer that is awaited.
        self.assertEqual(self.ask("GET", PLAN, token=token)[1]["force"], [CHAT])
        # The person sends the draft, and the pass after that reads it as their own message.
        sent = own(after(self.clock), "It is attached.\nThe chart is on page two.")
        status, answer = self.ask("POST", PASS, delivery(read(sent)), token=token)
        self.assertEqual((status, answer), (200, {"ok": True, "filed": 0, "closed": 1}))
        self.assertEqual(self.listing("?state=open"), [])
        closed = self.one(task["id"])
        self.assertEqual((closed["state"], closed["why"], closed["closed"], closed["draft"]),
                         ("closed", "sent", self.clock.now, None))
        [draft] = closed["drafts"]
        self.assertEqual((draft["state"], draft["sent"]), ("sent", {
            "conversation": CHAT, "message": sent["id"], "share": 1.0, "how": "same"}))
        self.assertEqual([(said["id"], said["own"]) for said in closed["later"]],
                         [(sent["id"], True)])
        self.assertEqual(self.ask("GET", PLAN, token=token)[1]["force"], [])
        [reader] = self.ask("GET", READER)[1]["readers"]
        self.assertEqual((reader["client"], reader["failed"]), (paired["client"], 0))


if __name__ == "__main__":
    unittest.main()
