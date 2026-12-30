"""How a pass makes the owner's requests through its context (`passes.Context.request`).

The owner's token goes with each of them, and it opens every recording of every job. So what
listens at the server's address has to show that it holds the token before it is sent it. These
tests ask a real server, and listeners that are none, and see what each of them was sent.
"""

import http.client
import json
import os
import re
import socket
import socketserver
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import passes, run, running
from jobos.server.store import Store
from tests import test_server_app as listener
from tests import test_server_passes_context as contexts
from tests import test_server_passes_running as served
from tests.proof_stand_in import STRANGERS, StandIn, holder

ROOT = Path(__file__).resolve().parent.parent

PROOF, HEALTH = ("GET", "/v1/owner/proof"), ("GET", "/v1/health")
JOBS, NOTES = "/v1/owner/jobs", "/v1/owner/jobs/acme/notes"

NOTE = {"kind": "fact", "title": "Hours", "text": "Two hours were recorded."}


def yes_to_all(nonce, address, port):
    """The answer of a program that answers every request with 200."""
    return 200, {"ok": True}


STAND_IN = '''"""A stand-in for the module of a package with a pass that asks what the owner can.

It notes what it was answered in files beside itself, one line each time.
"""
import json
import time
from pathlib import Path

here = Path(__file__).parent


def note(name, *what):
    with open(here / name, "a", encoding="utf-8") as notes:
        notes.write(json.dumps(what) + "\\n")


class Asking:
    """Reads the meetings of `acme` and writes them into a note of that job. It asks for the
    first time when it is made, and goes on asking when the server has ended."""

    def __init__(self, context):
        self.ask = context.request
        note("asked", self.ask("GET", "/v1/owner/jobs")[0])

    def run(self, stop):
        status, found = self.ask("GET", "/v1/owner/jobs/acme/meetings")
        heard = ", ".join(meeting["id"] for meeting in found["meetings"])
        note("asked", status, self.write(heard)[0])
        stop.wait()
        note("late", self.refused())
        while not (here / "go").exists():
            time.sleep(0.02)
        note("late", self.refused())

    def write(self, text):
        return self.ask("POST", "/v1/owner/jobs/acme/notes", {
            "kind": "fact", "title": "Meetings so far", "text": text})

    def refused(self):
        """Ask until that ends with an error, as the server may answer for a moment after
        `stop` is set. The word for why."""
        while True:
            try:
                self.write("a late note")
            except Exception as error:
                return error.code
            time.sleep(0.02)
'''


class ThroughServe(served.Served):
    """A pass of an installed package, in a server as `jobos server run` runs it."""

    def setUp(self):
        super().setUp()
        store = Store(run.store_path(self.dirs))
        [laptop] = [client for client in store.clients() if client.job == "acme"]
        [self.meeting] = store.set_meetings("acme", laptop.id, served.T0, [
            {"start": served.T0, "end": served.T0 + 900, "sound": "0" * 64}])["added"]
        store.close()
        self.packages.add(entries={"asking": "stand_in_pass:Asking"},
                          modules={"stand_in_pass": STAND_IN})
        self.serve("asking")
        self.addCleanup((self.packages.root / "go").touch)      # else the pass would go on
        self.until(lambda: len(self.notes("asked")) == 2, "the pass to write its note")
        self.port = json.loads((self.dirs.state / "server.json").read_text())["port"]

    def test_a_pass_reads_the_meetings_and_writes_a_note_that_the_owner_finds(self):
        self.assertEqual(self.notes("asked"), [[200], [200, 201]],
                         "the server answered from when the pass was made")
        owner = {"Authorization": f"Bearer {run.owner_token(self.dirs)}"}
        [found] = self.ask("GET", NOTES, headers=owner)[1]["notes"]
        whole = self.ask("GET", f"{NOTES}/{found['id']}", headers=owner)[1]["note"]
        self.assertEqual([whole[what] for what in ("kind", "title", "text")],
                         ["fact", "Meetings so far", self.meeting])

    def test_what_takes_the_port_once_the_server_has_stopped_is_not_sent_the_token(self):
        """The server stops listening before it waits for the passes."""
        self.stop.set()
        self.until(lambda: self.notes("late"), "the pass to find that nothing listens")
        self.assertEqual(self.notes("late"), [["no_answer"]])
        stranger = StandIn(self, yes_to_all, bound=("127.0.0.1", self.port))
        (self.packages.root / "go").touch()
        self.until(lambda: len(self.notes("late")) == 2, "the pass to ask the stranger")
        self.assertEqual(self.notes("late"), [["no_answer"], ["no_proof"]])
        self.server.join(served.LIMIT)
        self.assertFalse(self.server.is_alive(), "the server did not end")
        self.assertEqual(set(stranger.requests()), {PROOF, HEALTH})
        self.assertNotIn(run.owner_token(self.dirs), repr(stranger.asked))


class Requests(contexts.Case):
    """The context alone, before a real listener of a server."""

    def test_the_answer_is_the_status_and_what_it_holds(self):
        self.assertEqual(self.context.request("GET", JOBS),
                         (200, {"jobs": [{**job, "zone": None} for job in self.context.jobs()]}))
        status, wrote = self.context.request("POST", NOTES, NOTE)
        self.assertEqual(status, 201)
        status, found = self.context.request("GET", f"{NOTES}/{wrote['note']['id']}")
        self.assertEqual((status, {key: found["note"][key] for key in NOTE}), (200, NOTE))
        for word, many in (("hours", 1), ("days", 0)):
            _, answer = self.context.request("GET", f"{NOTES}?words={word}")
            self.assertEqual(len(answer["notes"]), many)

    def test_a_refusal_of_the_server_is_an_answer(self):
        for asked, status, error in ((("GET", "/v1/owner/jobs/nowhere/notes"), 404, "no_job"),
                                     (("GET", "/v1/owner/nothing"), 404, "not_found"),
                                     (("POST", NOTES, {"kind": "fact"}), 400, "bad_note")):
            with self.subTest(asked=asked):
                answered = self.context.request(*asked)
                self.assertEqual((answered[0], answered[1]["error"]), (status, error))
                self.assertIn("message", answered[1])

    def test_no_proxy_is_asked(self):
        """The token goes to the server's address itself, whatever the environment names."""
        proxy = StandIn(self, yes_to_all)
        named = dict.fromkeys(("http_proxy", "HTTP_PROXY", "all_proxy"),
                              f"http://127.0.0.1:{proxy.port}")
        with mock.patch.dict(os.environ, {**named, "no_proxy": "", "NO_PROXY": ""}):
            self.assertEqual(self.context.request("GET", JOBS)[0], 200)
        self.assertEqual(proxy.asked, [])

    def test_the_examples_of_the_document_work(self):
        section = Document.section()
        for example in re.findall(r"^```python\n(.*?)^```$", section, re.M | re.S):
            with self.subTest(example=example):
                exec(compile(example, "docs/passes.md", "exec"), {"context": self.context})
        [note] = self.context.request("GET", NOTES)[1]["notes"]
        self.assertIn(note["title"], section)


class Listeners(contexts.Case):
    """The context before a listener that is not the server, or that holds the token as the
    server does and is told what to answer."""

    def at(self, port):
        """A context whose server is expected at this port."""
        return passes.Context("stand-in", {}, self.store, self.archive, "ffmpeg",
                              f"http://127.0.0.1:{port}", listener.OWNER)

    def assertRefused(self, port, code, *asked):
        """The request ends with this word, and the error says at which address."""
        with self.assertRaises(passes.RequestError) as raised:
            self.at(port).request(*(asked or ("POST", NOTES, NOTE)))
        self.assertEqual(raised.exception.code, code)
        self.assertIn(f"127.0.0.1:{port}", str(raised.exception))
        return raised.exception

    def test_a_listener_that_is_not_the_server_is_never_sent_the_token(self):
        for how, answers in {**STRANGERS, "yes to all": yes_to_all}.items():
            with self.subTest(how=how):
                stranger = StandIn(self, answers)
                self.assertRefused(stranger.port, "no_proof")
                self.assertEqual(stranger.requests(), [PROOF, HEALTH])
                self.assertNotIn(listener.OWNER, repr(stranger.asked))
                # The control: once it holds the token, it is sent the request.
                stranger.answers = holder(listener.OWNER)
                self.assertEqual(self.at(stranger.port).request("GET", JOBS), (200, {"ok": True}))
                self.assertEqual(stranger.credentials(), [f"Bearer {listener.OWNER}"])

    def test_every_request_asks_for_a_proof_of_its_own(self):
        holds = StandIn(self, holder(listener.OWNER))
        context = self.at(holds.port)
        for _ in range(2):
            context.request("GET", JOBS)
        self.assertEqual(holds.requests(), [PROOF, ("GET", JOBS)] * 2)
        self.assertEqual(len(set(holds.nonces)), 2)
        holds.answers = yes_to_all
        with self.assertRaises(passes.RequestError):
            context.request("GET", JOBS)
        self.assertEqual(len(holds.credentials()), 2, "an old proof was enough")

    def test_a_body_is_sent_as_json_where_there_is_one(self):
        holds = StandIn(self, holder(listener.OWNER))
        for body, length in ((None, None), ({}, "2"), ({"a": "\u00e9"}, "15")):
            with self.subTest(body=body):
                self.at(holds.port).request("GET", JOBS, body)
                headers = holds.asked[-1][2]
                self.assertEqual(headers.get("content-length"), length)
                self.assertEqual(headers.get("content-type"),
                                 None if body is None else "application/json")

    def test_nothing_listens(self):
        with socket.create_server(("127.0.0.1", 0)) as probe:
            closed = probe.getsockname()[1]
        error = self.assertRefused(closed, "no_answer")
        self.assertIsInstance(error.__cause__, OSError)

    def raw(self, says, seconds=0):
        """The port of a listener that sends every peer `says` after so many seconds, or once
        the test has ended, and closes the connection. It speaks no HTTP."""
        over = threading.Event()

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                self.request.recv(65536)
                over.wait(seconds)
                self.request.sendall(says)

        server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        for action in (server.server_close, thread.join, server.shutdown, over.set):
            self.addCleanup(action)
        return server.server_address[1]

    def test_what_speaks_no_http_is_a_listener_without_a_proof(self):
        self.assertRefused(self.raw(b"SSH-2.0-stand-in\r\n"), "no_proof")

    def test_what_closes_the_connection_without_a_word_does_not_answer(self):
        self.assertRefused(self.raw(b""), "no_answer")

    def test_what_says_nothing_has_the_time_that_the_commands_of_jobos_give_the_server(self):
        silent, began = self.raw(b"", seconds=20), time.monotonic()
        with mock.patch.object(running, "ANSWER_SECONDS", 0.3):
            self.assertRefused(silent, "no_answer")
        self.assertLess(time.monotonic() - began, 10, "it was waited for")

    def test_the_server_has_longer_for_a_request_than_for_the_proof(self):
        """It shows the proof at once, and a long list takes it some seconds."""
        holds = StandIn(self, holder(listener.OWNER))
        with mock.patch.object(http.client, "HTTPConnection",
                               wraps=http.client.HTTPConnection) as made:
            self.at(holds.port).request("GET", JOBS)
        self.assertEqual([call.kwargs["timeout"] for call in made.call_args_list],
                         [running.ANSWER_SECONDS, passes.REQUEST_SECONDS])
        self.assertLess(running.ANSWER_SECONDS, passes.REQUEST_SECONDS)

    def test_a_request_that_takes_too_long_has_no_answer(self):
        release, began = threading.Event(), time.monotonic()
        holds = StandIn(self, holder(listener.OWNER),
                        other=lambda method, path: release.wait(20) and None)
        self.addCleanup(release.set)
        with mock.patch.object(passes, "REQUEST_SECONDS", 0.3):
            self.assertRefused(holds.port, "no_answer")
        self.assertLess(time.monotonic() - began, 10, "it was waited for")
        self.assertEqual(holds.requests(), [PROOF, ("POST", NOTES)], "the server had it")

    def test_a_server_that_ends_between_the_proof_and_its_answer_gives_none(self):
        holds = StandIn(self, holder(listener.OWNER), other=lambda method, path: None)
        self.assertRefused(holds.port, "no_answer")
        self.assertEqual(holds.requests(), [PROOF, ("POST", NOTES)])

    def test_an_answer_that_is_no_json_is_an_error_without_a_word(self):
        """As that of a picture. The server did answer."""
        holds = StandIn(self, holder(listener.OWNER),
                        other=lambda method, path: (200, b"\xff\xd8\xff a picture"))
        with self.assertRaises(ValueError):
            self.at(holds.port).request("GET", "/v1/owner/jobs/acme/frame?at=0")

    def test_a_path_that_cannot_be_sent_is_not_said_to_have_no_answer(self):
        with self.assertRaises(http.client.InvalidURL):
            self.context.request("GET", f"{NOTES}?words=two words")


class Document(unittest.TestCase):
    """`docs/passes.md`, "The owner's requests"."""

    @staticmethod
    def section():
        text = (ROOT / "docs" / "passes.md").read_text(encoding="utf-8")
        rest = text.split("\n### The owner's requests\n", 1)[1]
        return re.split(r"\n##+ ", rest, maxsplit=1)[0]

    def test_it_names_the_method_its_words_and_its_time(self):
        self.assertIn("context.request(", self.section())
        self.assertEqual(re.findall(r"^\| `(\w+)` \|", self.section(), re.M),
                         ["code", "no_answer", "no_proof"])
        self.assertIn("longer than half a minute", self.section())
        self.assertEqual(passes.REQUEST_SECONDS, 30)


if __name__ == "__main__":
    unittest.main()
