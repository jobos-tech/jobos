"""`docs/protocol.md`, held to the code.

Somebody writes a client from that document and reads nothing else, so what it says is
compared here with what the listener does. The requests it describes are the ones a client
is served, the headers it names are the ones the code reads, every refusal it lists is had
from a listener here and every one the code can give is listed, and the delivery it prints
in full is made as it is printed. The lists below are what cannot be read out of the code.
"""

import ast
import hashlib
import http.client
import inspect
import io
import json
import os
import re
import socket
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import paths, ring
from jobos.client import api, uploader
from jobos.client import run as client_run
from jobos.server import (app, archive, deletion, front_api, run, store, tasks, tasks_api, timeline)
from tests import test_server_app as listener

DOCUMENT = Path(__file__).resolve().parent.parent / "docs" / "protocol.md"

# What the listener serves without the owner's token to somebody who is not a client. A
# request of this kind is no part of the client's protocol and is left out of the document.
OTHERS = set()

# What the listener serves to a client and the document does not describe yet: what a reader
# of the person's chats can ask before it reads. It can deliver without having asked.
LATER = {"GET /v1/reader/plan"}

# Words that the code on a client's way can raise and that no client is ever answered with,
# each with the reason.
NEVER = {
    "bad_client": "a client's identifier is made by the server and read from its records",
    "bad_job": "a job's short name is checked when the job is added",
}

# The code on the way of a client's request: every refusal that is written in it is one
# the document has to list.
ON_THE_WAY = (app.Service.client, app.Service.pair, app.Service.status, app.Service.leave,
              app.Service.upload, app.Handler._handle, app.Handler._route, app.Handler._json,
              app._Counted, store.Store.pair, archive, deletion.Deletions.by_client,
              deletion.Deletions._stretch, deletion._bad, front_api.delivery)

# What the document says in numbers, each with the place in the code that it is said of.
NUMBERS = [
    ("of at most 64 KiB", app.MAX_JSON_BYTES, 64 * 1024),
    ("nested in at most 20 levels", store.NESTED_MOST, 20),
    ("One piece holds at most 64 MiB", app.MAX_PIECE_BYTES, 64 * 1024 ** 2),
    ("from 1 byte to 4 GiB", archive.MAX_SEGMENT_BYTES, 4 * 1024 ** 3),
    ("nothing arrives for 120 seconds", app.Handler.timeout, 120),
    ("brought less than 60 KiB in a minute", (app.PACE_BYTES, app.SLOW_SECONDS), (60 * 1024, 60)),
    ("listens on `127.0.0.1:8760`", run.DEFAULT_LISTEN, "127.0.0.1:8760"),
    ("good for fifteen minutes", store.PAIRING_SECONDS, 15 * 60),
    ("periods of 300 seconds", ring.PERIOD, 300),
    ("10 seconds after the end of that period", timeline.LATE_SECONDS, 10),
    ("no more than 10 seconds after that stretch ends", timeline.LATE_SECONDS, 10),
    ("reports every 60 seconds", client_run.REPORT_EVERY, 60),
    ("the report is more than three minutes old", timeline.SILENT_SECONDS, 180),
    ("which a report says for three minutes", timeline.SILENT_SECONDS, 180),
    ("in at most twelve digits", timeline.END_DIGITS, 12),
    ("sends pieces of 4 MiB", uploader.PIECE, 4 * 1024 ** 2),
    ("waits 15, 30, 60 and 120 seconds after failures that follow each other, and 300 seconds "
     "from then on", client_run._WAITS, (15, 30, 60, 120, 300)),
    ("leaves a file that fails twice", uploader._CHECKSUM_TRIES, 2),
    ("waits 5 seconds for the answer", api.LEAVE_SECONDS, 5),
    ("JSON object of at most 4 MiB", tasks_api.PASS_BYTES, 4 * 1024 ** 2),
    ("which is below 3,600", tasks.SECONDS_LIMIT, 3600),
    ("the application shows, 200 at most", tasks.LIST_LIMIT, 200),
    ("chats that were opened, 50 at most", tasks.READS_LIMIT, 50),
    ("the messages, 500 at most", tasks.MESSAGES_LIMIT, 500),
    ("its words, at most 6,000 characters", tasks.TEXT_LIMIT, 6000),
    ("that it quotes, at most 600 characters", tasks.QUOTE_LIMIT, 600),
    ("the names of its files, ten at most", tasks.FILES_LIMIT, 10),
]

TOKEN = "the-token-from-pairing"


def text():
    return DOCUMENT.read_text(encoding="utf-8")


def sections():
    """The document's sections of the second level, by their headings."""
    found, heading = {}, None
    for line in text().splitlines():
        if line.startswith("## "):
            heading = line[3:].strip()
            found[heading] = []
        elif heading is not None:
            found[heading].append(line)
    return {heading: "\n".join(lines) for heading, lines in found.items()}


def requests():
    """The sections that describe a request, by the request: `METHOD /address`."""
    return {heading.strip("`"): body for heading, body in sections().items()
            if re.fullmatch(r"`[A-Z]+ /\S+`", heading)}


def rows(section, first):
    """The rows of every table in `section` whose head begins with the cell `first`, each
    as its cells."""
    found, inside = [], False
    for line in section.splitlines():
        if not line.startswith("|"):
            inside = False
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if cells[0] == first:
            inside = True
        elif inside and cells[0].strip("-: "):
            found.append(cells)
    return found


def blocks(section, kind):
    """The fenced blocks of one kind in a section, in their order."""
    return re.findall(rf"```{kind}\n(.*?)\n```", section, flags=re.S)


def refusals(section):
    """The refusals a section lists: `(status, error)` of each."""
    return {(int(cells[0]), cells[1].strip("`")) for cells in rows(section, "Status")
            if re.fullmatch(r"`[a-z_]+`", cells[1])}


def answers(section):
    """The statuses of the answers a section lists that are no refusals."""
    return {int(cells[0]) for cells in rows(section, "Status")
            if not re.fullmatch(r"`[a-z_]+`", cells[1])}


def served():
    """What `Handler._route` serves before it asks for the owner's token, as the document
    writes a request. A request that is served for every address under a prefix stands
    with `<name>` after the prefix."""
    source = inspect.getsource(app.Handler._route)
    before, owner, _ = source.partition('if path.startswith("/v1/owner/")')
    assert owner, "the owner's addresses are no longer told apart as they were"
    exact = re.findall(r'\(method, path\) == \("([A-Z]+)", "([^"]+)"\)', before)
    under = re.findall(r'method == "([A-Z]+)" and path\.startswith\("([^"]+)"\)', before)
    # Every `if` of that part is one of the two forms, so none was overlooked.
    assert len(re.findall(r"\n        if ", before)) == len(exact) + len(under), before
    return ({f"{method} {path}" for method, path in exact}
            | {f"{method} {path}<name>" for method, path in under})


def read_of_a_client():
    """The headers that the listener's own code reads of a client's request: in what it
    does for every request, and in what it does before it asks for the owner's token."""
    route = inspect.getsource(app.Handler._route)
    source = (route.partition('if path.startswith("/v1/owner/")')[0]
              + inspect.getsource(app.Handler._handle) + inspect.getsource(app.Handler._length))
    return set(re.findall(r'headers\.get\(\s*"([^"]+)"', source))


def written(function):
    """Every `error` word that is written in a function or a module: in a refusal that is
    raised there, or in an answer that is made there."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", None)
            at = {"Refusal": 1, "Refused": 1, "StoreError": 0, "ArchiveError": 0,
                  "DeletionError": 0}.get(name)
            if at is not None and isinstance(node.args[at], ast.Constant):
                found.add(node.args[at].value)
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if (isinstance(key, ast.Constant) and key.value == "error"
                        and isinstance(value, ast.Constant)):
                    found.add(value.value)
    return found


def slug(heading):
    """The anchor that a heading of a Markdown file gets where the repository is shown."""
    kept = re.sub(r"[^a-z0-9 _-]", "", heading.lower())
    return kept.replace(" ", "-")


class Reading(unittest.TestCase):
    """What can be held by reading the document and the code."""

    def test_the_requests_it_describes_are_the_ones_served_without_the_owners_token(self):
        self.assertEqual(set(requests()), served() - OTHERS - LATER)
        self.assertFalse(OTHERS & set(requests()))
        for request in LATER:
            self.assertNotIn(request.split()[1], text())
        # The table at its head names the same ones.
        head = text().split("\n## ")[0]
        self.assertEqual({cells[0].partition("]")[0].strip("[`") for cells in
                          rows(head, "Request")}, set(requests()))

    def test_the_other_documents_name_and_count_every_request_of_a_client(self):
        """A proxy that is set up by the guide passes on the addresses that stand there and no
        others, so a computer behind it never reaches one that is missing."""
        asked = served() - OTHERS
        guide = " ".join((DOCUMENT.parent / "setup.md").read_text(encoding="utf-8").split())
        listed = re.search(r"Pass on the addresses of a client, and no others: (.*?)\. ", guide)[1]
        self.assertEqual(sorted(re.findall("`([^`]+)`", listed)),
                         sorted(request.split()[1].removesuffix("<name>") for request in asked))
        counts = "no one two three four five six seven eight nine ten eleven twelve".split()
        document = (DOCUMENT.parent.parent / "ARCHITECTURE.md").read_text(encoding="utf-8")
        architecture = " ".join(document.split())
        for told in (f"A client has {counts[len(asked)]} requests.",
                     f"describes {counts[len(requests())]} of them one by one",
                     f"it passes on the {counts[len(asked)]} addresses of a client"):
            with self.subTest(told):
                self.assertIn(told, architecture)
        # Its list has a line for each request, at whose end a query can stand.
        listed = {f"{method} {address}" for method, address
                  in re.findall(r"^([A-Z]+) +(/v1/[^\s?]+)", document, re.MULTILINE)}
        self.assertEqual(asked - listed, set())

    def test_it_describes_no_address_of_the_owner(self):
        for request, section in requests().items():
            self.assertNotIn("/v1/owner", request)
            self.assertNotIn("/v1/owner", section)
        self.assertEqual(text().count("/v1/owner/"), 1, "named once, as what is not promised")
        self.assertIn("/v1/owner/", sections()["What is not promised"])
        self.assertIn("may change until JobOS has a first release",
                      " ".join(sections()["What is not promised"].split()))

    def test_the_headers_it_names_are_the_ones_the_code_reads(self):
        common = sections()["What every request has in common"]
        named = [cells[0].strip("`") for cells in rows(common, "Header")]
        read = read_of_a_client()
        self.assertIn("X-JobOS-SHA256", read)
        self.assertEqual(sorted(named), sorted(read))
        # The delivery that is printed in full carries those and the one HTTP asks for.
        for request in blocks(sections()["A delivery in two pieces"], "http")[::2]:
            sent = {line.partition(":")[0] for line in request.split("\n\n")[0].splitlines()[1:]}
            self.assertEqual(sent - set(named), {"Host"})

    def test_every_refusal_that_is_written_on_a_clients_way_is_listed(self):
        in_code = set().union(*(written(function) for function in ON_THE_WAY))
        common = sections()["What every request has in common"]
        listed = {error for _, error in refusals(common)}
        for section in requests().values():
            listed |= {error for _, error in refusals(section)}
        self.assertEqual(listed | set(NEVER), in_code)
        self.assertFalse(listed & set(NEVER))

    def test_a_number_it_gives_is_the_number_in_the_code(self):
        said = " ".join(text().split())
        for phrase, found, meant in NUMBERS:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, said)
                self.assertEqual(found, meant)

    def test_the_names_it_gives_are_names_of_recordings(self):
        named = sections()["What a recording is"]
        self.assertEqual({cells[0].strip("`") for cells in rows(named, "Track")},
                         {ring.VIDEO, ring.AUDIO})
        names = set(re.findall(r"\b[a-z]-\d{8}T\d{6}\.mkv\b", text()))
        self.assertEqual(names, {"v-20260314T101500.mkv", "a-20260314T101500.mkv"})
        for name in names:
            self.assertEqual(ring.parse_name(name), (name[0], 1773483300))
        self.assertIn("10:15:00 UTC on 14 March 2026 on, which is 1773483300",
                      " ".join(named.split()))
        self.assertEqual(tuple(time.gmtime(1773483300))[:6], (2026, 3, 14, 10, 15, 0))
        # The recorder of its example: a first file that is shorter than a period.
        started = ring.parse_name("v-20260314T101742.mkv")[1]
        self.assertEqual(time.strftime("%H:%M:%S", time.gmtime(ring.period_end(started))),
                         "10:20:00")
        self.assertIn("starts at 10:17:42 writes a file named for 10:17:42 until 10:20:00",
                      " ".join(named.split()))

    def test_the_systems_it_names_are_the_ones_the_server_takes(self):
        [row] = [cells for cells in rows(requests()["POST /v1/pair"], "Field")
                 if cells[0] == "`system`"]
        self.assertEqual(tuple(re.findall(r"`([a-z]+)`", row[1])), store.SYSTEMS)

    def test_every_link_within_it_leads_to_one_of_its_headings(self):
        anchors = {slug(line.lstrip("#").strip()) for line in text().splitlines()
                   if line.startswith("#")}
        pointed = re.findall(r"\]\(#([^)]+)\)", text())
        self.assertGreater(len(pointed), 8)
        for anchor in pointed:
            with self.subTest(anchor=anchor):
                self.assertIn(anchor, anchors)
        self.assertEqual(re.findall(r"\]\((?!#)", text()), [], "it leads nowhere else")


class Case(listener.ListenerCase):
    """A listener, and the requests of a client as the document describes them."""

    def error(self, method, path, body=None, token=None, headers=None):
        status, answer = self.ask(method, path, body, token, headers)
        self.assertTrue(answer["message"], "a refusal has a sentence for a person")
        return status, answer["error"]

    def deliver(self, token, content_range, body=b"", digest="0" * 64, name=listener.NAME):
        headers = {"Content-Range": content_range, "X-JobOS-SHA256": digest}
        headers = {name: value for name, value in headers.items() if value is not None}
        return self.ask("PUT", f"/v1/segments/{name}", body, token, headers)

    def refused(self, *given, **more):
        status, answer = self.deliver(*given, **more)
        return status, answer["error"]

    def head_only(self, token, size):
        """The head of a piece of `size` bytes and none of its body: what the server
        answers to it, and whether the connection is closed after the answer."""
        sender = socket.create_connection((self.host, self.port), timeout=10)
        self.addCleanup(sender.close)
        sender.sendall(f"PUT /v1/segments/{listener.NAME} HTTP/1.1\r\nHost: server\r\n"
                       f"Authorization: Bearer {token}\r\nContent-Length: {size}\r\n"
                       f"Content-Range: bytes 0-{size - 1}/{size}\r\n"
                       f"X-JobOS-SHA256: {'0' * 64}\r\n\r\n".encode())
        response = http.client.HTTPResponse(sender)
        response.begin()
        answer = json.loads(response.read())
        return (response.status, answer["error"]), response.getheader("Connection")

    def ended(self, how):
        """The token of a client whose pairing was ended by the owner or by itself."""
        client, token = self.paired(name=how)
        (self.store.revoke if how == "revoked" else self.store.leave)(client)
        return token


class Refusals(Case):
    """Every refusal the document lists for a request is had here from a listener, and
    nothing else is: the two sets are compared for each request."""

    def listed(self, request):
        return refusals(requests()[request])

    def without_a_pairing(self, ask):
        """What a request that needs a token is refused with when it has none that counts."""
        return {ask(None), ask("wrong"), ask(listener.OWNER), ask(self.ended("revoked")),
                ask(self.ended("left"))}

    def test_of_every_request(self):
        _, token = self.paired()
        had = {self.error("GET", "/v1/nothing"), self.error("GET", "/v1/pair"),
               self.error("POST", "/v1/health"), self.error("PUT", "/v1/status", {}, token),
               self.error("GET", "/v1/segments/" + listener.NAME, token=token)}
        connection = http.client.HTTPConnection(self.host, self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request("POST", "/v1/status", body=iter([b"{}"]),
                           headers={"Authorization": f"Bearer {token}"})
        response = connection.getresponse()
        had.add((response.status, json.loads(response.read())["error"]))
        with mock.patch.object(self.service, "status", side_effect=RuntimeError("a fault")), \
                self.assertLogs("jobos.server", "ERROR"):
            had.add(self.error("POST", "/v1/status", {}, token))
        # SQLite is told that the records may not be written.
        self.store._connection.execute("PRAGMA query_only = 1")
        with self.assertLogs("jobos.server", "ERROR"):
            had.add(self.error("POST", "/v1/status", {}, token))
        self.assertEqual(had, refusals(sections()["What every request has in common"]))

    def test_of_health(self):
        self.assertEqual(self.listed("GET /v1/health"), set())
        self.assertEqual(self.ask("GET", "/v1/health", token="wrong")[0], 200)

    def test_of_pair(self):
        def pair(body):
            return self.error("POST", "/v1/pair", body)
        used = self.store.invite("acme")
        self.assertEqual(self.ask("POST", "/v1/pair", {"code": used, "system": "linux"})[0], 201)
        had = {pair(b"not JSON"), pair(b"[1]"), pair(b"{" + b" " * app.MAX_JSON_BYTES + b"}"),
               pair({"code": self.store.invite("acme"), "system": "another"}),
               pair({"code": self.store.invite("acme")}),
               pair({"code": "AAAA-AAAA-AAAA", "system": "linux"}),
               pair({"code": used, "system": "linux"}),
               pair({"code": self.store.invite("acme", seconds=-1), "system": "linux"}),
               pair({"system": "linux"})}
        self.assertEqual(had, self.listed("POST /v1/pair"))

    def test_of_status_and_of_leave(self):
        for request in ("POST /v1/status", "POST /v1/leave"):
            path = request.split()[1]
            _, token = self.paired(name=path)
            had = self.without_a_pairing(lambda token: self.error("POST", path, {}, token))
            had |= {self.error("POST", path, b"not JSON", token),
                    self.error("POST", path, b'"words"', token),
                    self.error("POST", path, b"{" + b" " * app.MAX_JSON_BYTES + b"}", token)}
            self.assertEqual(had, self.listed(request), request)

    def test_of_a_readers_pass(self):
        path = "/v1/reader/pass"
        _, token = self.paired()
        had = self.without_a_pairing(lambda token: self.error("POST", path, {}, token))
        had |= {self.error("POST", path, b"not JSON", token),
                self.error("POST", path, b'"words"', token),
                self.error("POST", path, {"source": "teams"}, token)}
        with mock.patch.object(tasks_api, "PASS_BYTES", 64):
            had.add(self.error("POST", path, {"source": "teams" * 20}, token))
        self.assertEqual(had, self.listed("POST /v1/reader/pass"))

    def test_of_a_delivery(self):
        _, token = self.paired()
        data = bytes(range(256)) * 16
        digest = listener.sha(data)
        size = len(data)
        had = self.without_a_pairing(lambda token: self.refused(token, f"bytes */{size}"))
        had |= {self.refused(token, f"bytes */{size}", name=name) for name in (
            "status.json", "V-20260314T101500.mkv", "v-20261314T101500.mkv",
            "v-20260314T101500.mp4")}
        had |= {self.refused(token, None), self.refused(token, f"bytes 0-9 of {size}"),
                self.refused(token, f"bytes */{size}", b"a body"),
                self.refused(token, f"bytes 0-9/{size}", data[:9]),
                self.refused(token, f"bytes {size - 5}-{size + 4}/{size}", data[:10], digest)}
        too_large, connection = self.head_only(token, app.MAX_PIECE_BYTES + 1)
        self.assertEqual(connection, "close", "the body was not read")
        had.add(too_large)
        had |= {self.refused(token, f"bytes */{size}", digest=None),
                self.refused(token, f"bytes 0-9/{size}", data[:10], digest="abc"),
                self.refused(token, "bytes 0-0/0", b"x", digest),
                self.refused(token, f"bytes 0-0/{archive.MAX_SEGMENT_BYTES + 1}", b"x", digest)}
        # A piece that does not begin where the delivery stands, which is at its start.
        status, answer = self.deliver(token, f"bytes 10-19/{size}", data[10:20], digest)
        self.assertEqual(answer["received"], 0)
        had.add((status, answer["error"]))
        status, answer = self.deliver(token, f"bytes 0-{size - 1}/{size}", b"X" + data[1:],
                                      digest)
        self.assertEqual(answer["received"], 0)
        had.add((status, answer["error"]))
        # Another request has taken the delivery away between this one's two steps.
        with mock.patch.object(self.archive, "append", return_value=size):
            had.add(self.refused(token, f"bytes 0-{size - 1}/{size}", data, digest))
        # The server keeps a gigabyte free, and no more than that is.
        with mock.patch.object(self.archive, "reserve", archive.GIGABYTE), \
                mock.patch.object(archive, "free_room", return_value=archive.GIGABYTE):
            had.add(self.refused(token, f"bytes 0-{size - 1}/{size}", data, digest))
        # A piece gets a minute at a time, and here none at all.
        with mock.patch.object(app, "SLOW_SECONDS", -1.0):
            had.add(self.refused(token, f"bytes 0-{size - 1}/{size}", data, digest))
        # The place for what arrives cannot be written.
        (self.root / "incoming").rename(self.root / "aside")
        (self.root / "incoming").write_text("a file where a directory has to be")
        with self.assertLogs("jobos.server", "ERROR"):
            had.add(self.refused(token, f"bytes 0-{size - 1}/{size}", data, digest))
        self.assertEqual(had, self.listed("PUT /v1/segments/<name>"))


class Answers(Case):
    """What the document says a request is answered with when it is done."""

    def shape(self, value):
        if isinstance(value, dict):
            return {key: self.shape(item) for key, item in value.items()}
        return type(value)

    def example(self, request, at=-1):
        return json.loads(blocks(requests()[request], "json")[at])

    def test_the_statuses_and_the_examples_of_health_pair_status_and_leave(self):
        status, answer = self.ask("GET", "/v1/health")
        self.assertEqual(self.shape(answer), self.shape(self.example("GET /v1/health")))
        had = {"GET /v1/health": {status}}
        status, answer = self.ask("POST", "/v1/pair", self.example("POST /v1/pair", 0) | {
            "code": self.store.invite("acme")})
        self.assertEqual(self.shape(answer), self.shape(self.example("POST /v1/pair")))
        self.assertEqual(answer["job"], self.example("POST /v1/pair")["job"])
        had["POST /v1/pair"] = {status}
        token = answer["token"]
        report = self.example("POST /v1/status", 0)
        status, answer = self.ask("POST", "/v1/status", report, token)
        self.assertEqual(self.shape(answer), self.shape(self.example("POST /v1/status")))
        self.assertEqual(self.store.client_by_token(token).status, report, "kept as it came")
        had["POST /v1/status"] = {status}
        # A request without a body is a report too, and no body is needed to leave.
        self.assertEqual(self.ask("POST", "/v1/status", token=token)[0], 200)
        self.assertEqual(self.store.client_by_token(token).status, {})
        status, answer = self.ask("POST", "/v1/leave", token=token)
        self.assertEqual(answer, self.example("POST /v1/leave"))
        had["POST /v1/leave"] = {status}
        for request, statuses in had.items():
            self.assertEqual(answers(requests()[request]), statuses, request)

    def test_the_readers_pass_that_it_prints(self):
        request = "POST /v1/reader/pass"
        printed = self.example(request, 0)
        _, token = self.paired()
        status, answer = self.ask("POST", "/v1/reader/pass", printed, token)
        self.assertEqual((answer, {status}), (self.example(request), answers(requests()[request])))
        [task] = self.store.tasks.tasks("acme")
        [asked, gone] = printed["reads"][0]["messages"]
        self.assertEqual((task["message"], task["text"]), (asked["id"], asked["text"]))
        # A key that the server does not know is passed over, as the document says, and a value
        # that it takes is refused where it is of another kind.
        self.assertEqual(self.ask("POST", "/v1/reader/pass", {**printed, "weather": "fair"},
                                  token)[0], 200)
        self.assertEqual(self.error("POST", "/v1/reader/pass", {**printed, "seconds": "3"},
                                    token), (400, "bad_request"))

    def test_the_report_it_prints_is_what_the_client_of_jobos_says_of_itself(self):
        def keys(value):
            return {key: keys(item) for key, item in value.items()} if isinstance(
                value, dict) else None
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        with mock.patch.dict(os.environ, {"JOBOS_HOME": home.name}):
            own = client_run.report(paths.dirs())
        self.assertEqual(keys(own), keys(json.loads(
            blocks(requests()["POST /v1/status"], "json")[0])))

    def test_what_it_says_of_pairing(self):
        code = self.store.invite("acme")
        status, answer = self.ask("POST", "/v1/pair", {"code": code, "system": "another"})
        self.assertEqual((status, answer["error"]), (400, "bad_system"))
        spoken = code.lower().replace("-", " ")
        status, answer = self.ask("POST", "/v1/pair", {
            "code": spoken, "name": "  a   laptop " + "x" * 100, "system": "macos",
            "version": "9"})
        self.assertEqual(status, 201, "the refusal before left the code good")
        self.assertEqual(self.store.client(answer["client"]).name, "a laptop " + "x" * 71)
        self.assertRegex(answer["client"], r"^c_[0-9a-f]+$")
        _, answer = self.ask("POST", "/v1/pair", {"code": self.store.invite("acme"),
                                                  "system": "linux"})
        self.assertEqual(self.store.client(answer["client"]).name, "computer")
        # The server keeps a digest of the token and not the token.
        for kept in self.root.glob("server.db*"):
            self.assertNotIn(answer["token"].encode(), kept.read_bytes(), kept.name)

    def test_the_answers_of_a_delivery(self):
        _, token = self.paired()
        data = bytes(range(256)) * 16
        digest, size = listener.sha(data), len(data)
        said = {(int(cells[0]), cells[1].strip("`"))
                for cells in rows(requests()["PUT /v1/segments/<name>"], "Status")
                if cells[1].startswith("`{") and "deleted" not in cells[1]}
        had = set()

        def answered(content_range, body=b"", used=digest, name=listener.NAME):
            status, answer = self.deliver(token, content_range, body, used, name)
            had.add((status, '{"complete": true, "received": <total>}' if answer["complete"]
                     else '{"complete": false, "received": <n>}'))
            return status, answer

        # The digest counts whatever the case of its letters.
        self.assertEqual(answered(f"bytes */{size}", used=digest.upper()),
                         (200, {"complete": False, "received": 0}))
        self.assertEqual(answered(f"bytes 0-999/{size}", data[:1000]),
                         (202, {"complete": False, "received": 1000}))
        self.assertEqual(answered(f"bytes */{size}"),
                         (200, {"complete": False, "received": 1000}))
        # A piece that begins elsewhere is told where the delivery stands.
        status, answer = self.deliver(token, f"bytes 0-999/{size}", data[:1000], digest)
        self.assertEqual((status, answer["error"], answer["received"]),
                         (409, "out_of_step", 1000))
        self.assertEqual(answered(f"bytes 1000-{size - 1}/{size}", data[1000:]),
                         (201, {"complete": True, "received": size}))
        self.assertEqual(answered(f"bytes */{size}"), (200, {"complete": True, "received": size}))
        # Of a piece of a file that the server holds nothing is read.
        sender = socket.create_connection((self.host, self.port), timeout=10)
        self.addCleanup(sender.close)
        sender.sendall(f"PUT /v1/segments/{listener.NAME} HTTP/1.1\r\nHost: server\r\n"
                       f"Authorization: Bearer {token}\r\nContent-Length: {size}\r\n"
                       f"Content-Range: bytes 0-{size - 1}/{size}\r\n"
                       f"X-JobOS-SHA256: {digest}\r\n\r\n".encode())
        response = http.client.HTTPResponse(sender)
        response.begin()
        self.assertEqual((response.status, json.loads(response.read())),
                         (200, {"complete": True, "received": size}))
        self.assertEqual(response.getheader("Connection"), "close")
        # A file is taken as a single piece, and under a track that the server does not use.
        other = "z-20260314T101500.mkv"
        self.assertEqual(answered(f"bytes 0-{size - 1}/{size}", data, name=other)[0], 201)
        self.assertEqual(self.archive.path("acme", self.store.client_by_token(token).id,
                                           other).read_bytes(), data)
        self.assertEqual(had, said)
        self.assertEqual(len(said), 4)

    def test_another_method_is_answered_by_the_http_library_and_not_in_json(self):
        connection = http.client.HTTPConnection(self.host, self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request("DELETE", "/v1/health")
        response = connection.getresponse()
        body = response.read()
        self.assertEqual(response.status, 501)
        with self.assertRaises(ValueError):
            json.loads(body)


class Statements(Case):
    """Sentences of the document that say what the server does with a request, each
    compared with what a listener does."""

    def whole(self, token, data, name=listener.NAME, ended=None):
        """Deliver a file as a single piece."""
        self.assertEqual(self.put(token, data, first=0, name=name, ended=ended),
                         (201, {"complete": True, "received": len(data)}))

    def kept(self, client, name=listener.NAME):
        return self.archive.path("acme", client, name).read_bytes()

    def test_the_end_of_a_recording_is_kept_only_where_it_can_be_true(self):
        client, token = self.paired()
        start = ring.parse_name(listener.NAME)[1]
        last = ring.period_end(start) + timeline.LATE_SECONDS
        said = {"b": (start, start), "c": (last, last), "d": (start - 1, None),
                "e": (last + 1, None), "f": (f"{start + 60}.5", None), "g": ("soon", None),
                "h": (None, None)}
        for track, (ended, kept) in said.items():
            with self.subTest(ended=ended):
                name = track + listener.NAME[1:]
                # The delivery is taken whatever the header says.
                self.whole(token, b"a recording", name, ended)
                self.assertEqual(self.store.segment(client, name)["ended"], kept)

    def test_the_end_is_taken_from_the_request_that_completes_the_delivery(self):
        client, token = self.paired()
        start = ring.parse_name(listener.NAME)[1]
        data = b"a recording in two pieces"
        for track, last, kept in (("b", start + 200, start + 200), ("c", None, None)):
            name = track + listener.NAME[1:]
            self.assertEqual(self.put(token, data, first=0, piece=data[:10], name=name,
                                      ended=start + 100)[0], 202)
            self.assertEqual(self.put(token, data, first=10, piece=data[10:], name=name,
                                      ended=last)[0], 201)
            self.assertEqual(self.store.segment(client, name)["ended"], kept)

    def test_a_file_that_changed_begins_anew_and_replaces_the_one_of_its_name(self):
        client, token = self.paired()
        old, new = b"what was recorded", b"what was recorded, and more"
        self.whole(token, old)
        self.assertEqual(self.put(token, new), (200, {"complete": False, "received": 0}))
        self.whole(token, new)
        self.assertEqual(self.kept(client), new)
        self.assertEqual(self.put(token, new), (200, {"complete": True, "received": len(new)}))

    def test_a_question_finishes_a_delivery_whose_last_byte_arrived_earlier(self):
        client, token = self.paired()
        data = b"a recording"
        # Every byte arrived in a request that ended before the delivery was finished.
        self.archive.append(client, listener.NAME, listener.sha(data), 0, len(data),
                            io.BytesIO(data), len(data))
        self.assertEqual(self.put(token, data),
                         (201, {"complete": True, "received": len(data)}))
        self.assertEqual(self.kept(client), data)

    def test_a_file_that_is_gone_from_the_archive_is_not_said_to_be_held(self):
        client, token = self.paired()
        data = b"a recording"
        self.whole(token, data)
        self.archive.path("acme", client, listener.NAME).unlink()
        self.assertEqual(self.put(token, data), (200, {"complete": False, "received": 0}))
        self.whole(token, data)
        self.assertEqual(self.kept(client), data)

    def test_a_name_is_a_clients_own(self):
        first, token = self.paired()
        second, other = self.paired(name="another")
        self.whole(token, b"from the first")
        self.assertEqual(self.put(other, b"from the first"),
                         (200, {"complete": False, "received": 0}))
        self.whole(other, b"from the second")
        self.assertEqual((self.kept(first), self.kept(second)),
                         (b"from the first", b"from the second"))

    def test_after_leaving_every_request_is_refused_and_what_was_delivered_stays(self):
        client, token = self.paired()
        self.whole(token, b"a recording")
        # Nothing of a body is read.
        self.assertEqual(self.ask("POST", "/v1/leave", {"why": "done"}, token),
                         (200, {"ok": True}))
        for path in ("/v1/leave", "/v1/status"):
            self.assertEqual(self.error("POST", path, {}, token), (410, "left"), path)
        status, answer = self.put(token, b"a recording")
        self.assertEqual((status, answer["error"]), (410, "left"))
        self.assertEqual(self.kept(client), b"a recording")

    def test_a_report_is_kept_with_its_time_whatever_its_content_type(self):
        client, token = self.paired()
        before = time.time()
        status, answer = self.ask("POST", "/v1/status", b'{"paused": true}', token,
                                  {"Content-Type": "text/plain"})
        self.assertEqual(status, 200)
        kept = self.store.client(client)
        self.assertEqual(kept.status, {"paused": True})
        self.assertTrue(before - 1 <= kept.seen_at <= answer["time"] + 1 <= time.time() + 2,
                        (before, kept.seen_at, answer["time"]))


class Printed(Case):
    """The delivery that the document prints in full."""

    def setUp(self):
        super().setUp()
        self.section = sections()["A delivery in two pieces"]
        self.printed = blocks(self.section, "http")
        self.client, self.token = self.paired()

    def send(self, request, connection):
        """Send a request as it is printed, with this client's token in place of the
        printed one. Returns the answer as it would be printed: without its `Date`."""
        head, _, body = request.partition("\n\n")
        self.assertIn(f"Authorization: Bearer {TOKEN}\n", head)
        head = head.replace(TOKEN, self.token)
        connection.sendall((head.replace("\n", "\r\n") + "\r\n\r\n" + body).encode("ascii"))
        response = http.client.HTTPResponse(connection)
        response.begin()
        body = response.read().decode("ascii")
        headers = dict(response.getheaders())
        self.assertIn("Date", headers)
        del headers["Date"]
        lines = [f"HTTP/1.1 {response.status} {response.reason}"]
        lines += [f"{name}: {value.strip()}" for name, value in headers.items()]
        return "\n".join(lines) + "\n\n" + body

    def test_the_two_requests_get_the_answers_that_are_printed(self):
        first, accepted, second, created = self.printed
        connection = socket.create_connection((self.host, self.port), timeout=10)
        self.addCleanup(connection.close)
        self.assertEqual(self.send(first, connection), accepted)
        self.assertEqual(self.send(second, connection), created)
        # What it says of the file is so: its bytes, its digest and where it ends.
        data = (first.partition("\n\n")[2] + second.partition("\n\n")[2]).encode("ascii")
        self.assertIn(f"`{data.decode()}`", self.section)
        self.assertIn(f"the {len(data)} characters", self.section)
        self.assertIn(f"X-JobOS-SHA256: {hashlib.sha256(data).hexdigest()}\n", first)
        name = first.split()[1].removeprefix("/v1/segments/")
        self.assertEqual(self.archive.path("acme", self.client, name).read_bytes(), data)
        kept = self.store.segment(self.client, name)
        self.assertEqual((kept["track"], kept["bytes"]), (ring.AUDIO, len(data)))
        self.assertIn(f"X-JobOS-Ended: {kept['ended']}\n", first)
        self.assertEqual(kept["ended"], ring.period_end(kept["start"]))
        self.assertIn(time.strftime("last written at %H:%M:%S UTC", time.gmtime(kept["ended"])),
                      " ".join(self.section.split()))

    def test_a_client_that_lost_its_connection_learns_where_to_go_on(self):
        first, _, second, created = self.printed
        connection = socket.create_connection((self.host, self.port), timeout=10)
        self.addCleanup(connection.close)
        self.send(first, connection)
        head = second.partition("\n\n")[0].splitlines()
        asked = "\n".join(line for line in head if not line.startswith("Content-"))
        self.assertIn("`Content-Range: bytes */24` and no body", " ".join(self.section.split()))
        asked += "\nContent-Range: bytes */24\nContent-Length: 0\n\n"
        answer = self.send(asked, connection)
        self.assertEqual(answer.partition("\n\n")[2], '{"complete": false, "received": 16}')
        self.assertTrue(answer.startswith("HTTP/1.1 200 OK\n"))
        self.assertEqual(self.send(second, connection), created)


if __name__ == "__main__":
    unittest.main()
