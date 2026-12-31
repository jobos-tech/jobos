"""The Hermes plugin asks before it sends the owner token.

What listens at the server's address has to show that it holds the token itself (`GET
/v1/owner/proof`), and a listener that does not is sent nothing by any tool. The tools are
called the way Hermes calls them, beside a stand-in listener that notes what it is sent.
"""

import base64
import hmac
import http.client
import json
import os
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos.hermes_plugin import tools
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store
from tests.proof_stand_in import STRANGERS, StandIn, holder, passing_on, proof
from tests.test_hermes_plugin import EVERY_TOOL, Context
from tests.test_hermes_plugin_evening import load

TOKEN = "the-owner-token-of-these-tests"
ANSWERED = {"job": "acme", "computers": []}

WAYS = {
    "another status": lambda *asked: (500, {"proof": proof(TOKEN, *asked)}),
    "no JSON": STRANGERS["no JSON"],
    "no proof": lambda *asked: (200, {"ok": True, "version": "0.0.1"}),
    "a wrong proof": STRANGERS["a wrong proof"],
}
"""The four ways in which an answer to the question is no proof."""

NO_TOKEN = ("The file {file} does not hold an owner token. The setting `token_file` names the "
            "file that holds the owner token of the JobOS server on this computer, and `jobos "
            "hermes install` sets it.")

NO_JOB = "This agent has no job set. Set one with: hermes plugins config jobos"
NO_TEXT = ("The setting `job` is not text: Hermes kept the job's short name as a number or as "
           "a switch. `jobos hermes install JOB` writes the name so that it stays text.")

RUN = 6
"""How many characters of a file in a row, found in an answer, are the file being quoted."""


def key_lines():
    """Text as the file of a private key holds it. It is made here, and no key is in it."""
    body = base64.b64encode(bytes(range(7, 151))).decode("ascii")
    lines = [body[at:at + 64] for at in range(0, len(body), 64)]
    return "\n".join(["-----BEGIN PRIVATE KEY-----", *lines, "-----END PRIVATE KEY-----", ""])


def as_a_server(method, path):
    """What a JobOS server with the job `acme` and no paired computer answers the owner."""
    if (method, path) == ("GET", "/v1/owner/jobs"):
        return 200, {"jobs": [{"slug": "acme", "name": "Acme Ltd"}]}
    if (method, path) == ("GET", "/v1/owner/clients"):
        return 200, {"clients": []}
    return 404, {"error": "not_found", "message": "there is nothing at this address"}


class Case(unittest.TestCase):
    """The plugin, set to the job `acme`, with a token file of the test's own and a stand-in
    for what listens where its settings say the server is."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.token_file = self.tmp / "owner-token"
        self.token_file.write_text(TOKEN + "\n", encoding="utf-8")
        self.state_file = self.tmp / "server.json"

    def found(self, port, host="127.0.0.1"):
        """The settings of an agent that is to find a listener on `port`, in the two ways
        there are: by the file a running server writes about itself, which then names
        `host`, and by the older setting `server`."""
        self.state_file.write_text(json.dumps({"pid": os.getpid(), "host": host, "port": port}),
                                   encoding="utf-8")
        common = {"job": "acme", "token_file": str(self.token_file)}
        return {"the state file": common | {"server": "http://127.0.0.1:9",
                                            "state_file": str(self.state_file)},
                "the setting `server`": common | {"server": self.address(port, host),
                                                  "state_file": ""}}

    @staticmethod
    def address(port, host="127.0.0.1"):
        """The address of a listener as a setting and a sentence show it: an address of
        IPv6 stands in brackets."""
        return f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"

    def said(self, name, settings, **args):
        """The whole answer of a tool, as the text that Hermes is given."""
        context = Context(settings)
        load(context)
        # Hermes passes what it knows of the call as keywords.
        answer = context.tools[name][2](args, task_id="t1", session_id="s1")
        self.assertIsInstance(answer, str)
        return answer

    def call(self, name, settings, **args):
        return json.loads(self.said(name, settings, **args))

    def not_shown(self, port, host="127.0.0.1"):
        """What a tool answers where what listens on `port` did not show that it holds the
        token of the test's token file."""
        return {"error": tools.Server._unshown(self.address(port, host), str(self.token_file),
                                               os.name == "nt"), "failed": True}

    def closed_port(self):
        """A port at which nobody listens. It stays taken, so that no other test gets it."""
        bound = socket.socket()
        self.addCleanup(bound.close)
        bound.bind(("127.0.0.1", 0))
        return bound.getsockname()[1]


class Asking(Case):
    def test_no_tool_sends_the_token_to_a_listener_that_does_not_show_that_it_holds_it(self):
        """A listener that answers `GET /v1/health` as a JobOS server does was sent the
        token. It is now asked the question, and whatever it answers but the proof, every
        tool says the same sentence and nothing more is sent."""
        for way, answers in WAYS.items():
            stand_in = StandIn(self, answers, other=as_a_server)
            for by, settings in self.found(stand_in.port).items():
                for name, args in EVERY_TOOL:
                    with self.subTest(answer=way, found_by=by, tool=name):
                        del stand_in.asked[:]
                        self.assertEqual(self.call(name, settings, **args),
                                         self.not_shown(stand_in.port))
                        self.assertEqual(stand_in.requests(), [("GET", "/v1/owner/proof")])
                        self.assertEqual(stand_in.credentials(), [])
        self.assertEqual(len(EVERY_TOOL), 18)

    def test_an_answer_that_is_no_proof_or_a_wrong_one_is_none_whatever_it_is(self):
        def right(nonce, address, port):
            return proof(TOKEN, nonce, address, port)

        # `asked` is the nonce of the question, and the address and the port of the
        # stand-in's end of the connection: what the right proof is made of.
        answers = dict(STRANGERS) | {
            "a proof that is no text": lambda *asked: (200, {"proof": 7}),
            "a proof that is a list": lambda *asked: (200, {"proof": [right(*asked)]}),
            "an empty proof": lambda *asked: (200, {"proof": ""}),
            "the proof in a list": lambda *asked: (200, [right(*asked)]),
            "the proof and no object": lambda *asked: (200, right(*asked)),
            "the right proof in capital letters":
                lambda *asked: (200, {"proof": right(*asked).upper()}),
            "the right proof and one digit more":
                lambda *asked: (200, {"proof": right(*asked) + "0"}),
            "the right proof but for its last digit":
                lambda *asked: (200, {"proof": right(*asked)[:-1]}),
            "the proof of another nonce":
                lambda nonce, address, port: (200, {"proof": right("0" * 32, address, port)}),
            "the proof of another address":
                lambda nonce, address, port: (200, {"proof": right(nonce, "127.0.0.2", port)}),
            "the proof of another port":
                lambda nonce, address, port: (200, {"proof": right(nonce, address, port + 1)}),
            "the proof of another token":
                lambda *asked: (200, {"proof": proof(TOKEN + "x", *asked)}),
            "a proof that is no ASCII": lambda *asked: (200, {"proof": "\u00e9" * 64}),
            "a proof that is half a character":
                lambda *asked: (200, b'{"proof": "\\ud83d"}'),
            "an answer that is not UTF-8": lambda *asked: (200, b'{"proof": "\xff"}'),
            "an empty answer": lambda *asked: (200, b""),
            "an answer that is no HTTP":
                lambda *asked: (None, b"220 mail.example.com ready\r\n"),
        }
        stand_in = StandIn(self, None, other=as_a_server)
        for way, how in answers.items():
            stand_in.answers = how
            for by, settings in self.found(stand_in.port).items():
                with self.subTest(answer=way, found_by=by):
                    self.assertEqual(self.call("jobos_computers", settings),
                                     self.not_shown(stand_in.port))
        self.assertEqual(len(stand_in.nonces), 2 * len(answers), "each was asked once")
        self.assertEqual(stand_in.credentials(), [])
        stand_in.answers = holder(TOKEN)        # the control: the listener itself can be asked
        for settings in self.found(stand_in.port).values():
            self.assertEqual(self.call("jobos_computers", settings), ANSWERED)

    def test_a_listener_that_shows_that_it_holds_the_token_is_asked_with_it(self):
        stand_in = StandIn(self, holder(TOKEN), other=as_a_server)
        for by, settings in self.found(stand_in.port).items():
            with self.subTest(found_by=by):
                del stand_in.asked[:], stand_in.over[:]
                self.assertEqual(self.call("jobos_computers", settings), ANSWERED)
                # One question when the tool begins, and one before each request with the token,
                # over the connection of that request. What the listener is was asked at
                # `/v1/health` before, and is no longer.
                self.assertEqual(stand_in.requests(), [
                    ("GET", "/v1/owner/proof"),
                    ("GET", "/v1/owner/proof"), ("GET", "/v1/owner/jobs"),
                    ("GET", "/v1/owner/proof"), ("GET", "/v1/owner/clients")])
                self.assertEqual([headers.get("authorization") for _, _, headers in stand_in.asked],
                                 [None] + [None, f"Bearer {TOKEN}"] * 2)
                begins, first, second = stand_in.over[::2]
                self.assertEqual(stand_in.over, [begins, first, first, second, second])
                self.assertEqual(len({begins, first, second}), 3)

    def test_what_has_the_port_by_the_next_request_shows_it_anew_or_gets_no_token(self):
        """A tool can take half a minute from its first request to its last, and the server can end
        in between."""
        def then_another(method, path):
            stand_in.answers = STRANGERS["a wrong proof"]
            return as_a_server(method, path)

        stand_in = StandIn(self, None, other=then_another)
        for by, settings in self.found(stand_in.port).items():
            with self.subTest(found_by=by):
                stand_in.answers = holder(TOKEN)
                del stand_in.asked[:]
                self.assertEqual(self.call("jobos_computers", settings),
                                 self.not_shown(stand_in.port))
                self.assertEqual(stand_in.requests(), [
                    ("GET", "/v1/owner/proof"),
                    ("GET", "/v1/owner/proof"), ("GET", "/v1/owner/jobs"),
                    ("GET", "/v1/owner/proof")])
                self.assertEqual(len(stand_in.credentials()), 1)

    def test_a_server_that_has_another_token_by_the_next_request_is_sent_that_one(self):
        """What is sent is the token that the listener has shown, and no earlier one."""
        def then_another(method, path):
            self.token_file.write_text(TOKEN[::-1], encoding="utf-8")
            stand_in.answers = holder(TOKEN[::-1])
            return as_a_server(method, path)

        stand_in = StandIn(self, holder(TOKEN), other=then_another)
        self.assertEqual(self.call("jobos_computers", self.found(stand_in.port)["the state file"]),
                         ANSWERED)
        self.assertEqual(stand_in.credentials(), [f"Bearer {TOKEN}", f"Bearer {TOKEN[::-1]}"])

    def test_a_server_that_ends_after_its_proof_is_not_followed_by_whoever_has_its_port(self):
        """Here the listener ends each connection, and what comes over another one is somebody
        else's."""
        stand_in = StandIn(self, holder(TOKEN), other=as_a_server, keeps=False)
        for by, settings in self.found(stand_in.port).items():
            with self.subTest(found_by=by):
                said = self.call("jobos_computers", settings)
                self.assertEqual(said, {"error": (
                    f"The JobOS server does not answer at http://127.0.0.1:{stand_in.port} (it has "
                    "ended). Start it with `jobos server run` or, where it starts at login, with "
                    "`jobos server autostart on`."), "failed": True})
                self.assertEqual(set(stand_in.requests()), {("GET", "/v1/owner/proof")})

    def test_the_nonce_is_new_at_every_question(self):
        stand_in = StandIn(self, holder(TOKEN), other=as_a_server)
        settings = self.found(stand_in.port)["the state file"]
        for _ in range(3):
            self.assertEqual(self.call("jobos_computers", settings), ANSWERED)
        self.assertEqual(len(set(stand_in.nonces)), 9, stand_in.nonces)
        for nonce in stand_in.nonces:
            self.assertRegex(nonce, r"\A[0-9a-f]{32}\Z")

    def test_the_proof_is_compared_in_constant_time(self):
        stand_in = StandIn(self, holder(TOKEN), other=as_a_server)
        settings = self.found(stand_in.port)["the state file"]
        with mock.patch.object(tools.hmac, "compare_digest",
                               wraps=hmac.compare_digest) as compared:
            self.assertEqual(self.call("jobos_computers", settings), ANSWERED)
        expected = [proof(TOKEN, nonce, "127.0.0.1", stand_in.port).encode()
                    for nonce in stand_in.nonces]
        self.assertEqual([call.args for call in compared.call_args_list],
                         [(one, one) for one in expected])

    def server(self):
        """A JobOS server with the job `acme` whose owner token is the one of the token
        file, on a free port of 127.0.0.1. The port."""
        store = Store(self.tmp / "server.db")
        self.addCleanup(store.close)
        server = make_server(Service(store, Archive(self.tmp), TOKEN))
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.shutdown)
        store.add_job("acme", "Acme Ltd")
        return server.server_address[1]

    def test_a_listener_that_passes_the_question_on_to_the_server_gets_no_token(self):
        """The server answers for the port that the question reached it at, so its answer is
        of no use to a program that listens on another port and hands the question on."""
        real = self.server()
        stand_in = StandIn(self, passing_on(real), other=as_a_server)
        for by, settings in self.found(stand_in.port).items():
            with self.subTest(found_by=by):
                self.assertEqual(self.call("jobos_computers", settings),
                                 self.not_shown(stand_in.port))
        self.assertEqual(len(stand_in.nonces), 2, "the stand-in was asked")
        self.assertEqual(stand_in.credentials(), [])
        # The control: the server itself, where the settings name its own port.
        for settings in self.found(real).values():
            self.assertEqual(self.call("jobos_computers", settings), ANSWERED)

    def test_a_listener_on_the_servers_port_at_another_address_gets_no_token(self):
        """A program of another account can listen on the server's port at another address
        of this computer, here `::1`, and hand the question on to the server. The port of
        the server's answer is then the one that was asked. The address is not: the server
        answers for its own end of the connection from that program, at 127.0.0.1."""
        real = self.server()
        stand_in = StandIn(self, passing_on(real), other=as_a_server, bound=("::1", real))
        for by, settings in self.found(real, "::1").items():
            with self.subTest(found_by=by):
                self.assertEqual(self.call("jobos_computers", settings),
                                 self.not_shown(real, "::1"))
        self.assertEqual(stand_in.requests(), [("GET", "/v1/owner/proof")] * 2)
        self.assertEqual(stand_in.credentials(), [])
        # The controls: what it handed back is the server's own proof, made for the
        # server's address, and the server is taken by it where it is asked itself.
        status, handed = passing_on(real)("0" * 32, "::1", real)
        self.assertEqual((status, json.loads(handed)),
                         (200, {"proof": proof(TOKEN, "0" * 32, "127.0.0.1", real)}))
        for settings in self.found(real).values():
            self.assertEqual(self.call("jobos_computers", settings), ANSWERED)

    def test_what_the_proof_names_is_the_address_that_the_connection_reached(self):
        """The address is read from the connection and not from the text that named it, so
        a listener that holds the token is taken however its address was written. An
        address of IPv6 can be written in more than one way, so the stand-in listens on
        `::1`, where the server itself never does."""
        stand_in = StandIn(self, holder(TOKEN), other=as_a_server, bound=("::1", 0))
        for written in ("::1", "0:0:0:0:0:0:0:1"):
            for by, settings in self.found(stand_in.port, written).items():
                with self.subTest(written=written, found_by=by):
                    self.assertEqual(self.call("jobos_computers", settings), ANSWERED)
        stand_in.answers = STRANGERS["a wrong proof"]
        for settings in self.found(stand_in.port, "0:0:0:0:0:0:0:1").values():
            self.assertEqual(self.call("jobos_computers", settings),
                             self.not_shown(stand_in.port, "0:0:0:0:0:0:0:1"))

    def test_where_nothing_answers_the_token_file_is_not_opened(self):
        """A file that cannot be read stands where the token file belongs. The sentence is
        the one about the server all the same: the token is read only once something has
        answered."""
        self.token_file.unlink()
        self.token_file.mkdir()
        stand_in = StandIn(self, lambda *asked: None, other=as_a_server)
        for what, port in (("nothing listens", self.closed_port()),
                           ("a listener that closes without an answer", stand_in.port)):
            by_file, by_setting = self.found(port).values()
            with self.subTest(what=what):
                self.assertEqual(self.call("jobos_computers", by_file), {"error": (
                    f"{tools.STOPPED} This is according to {self.state_file}."), "failed": True})
                said = self.call("jobos_computers", by_setting)["error"]
                self.assertTrue(said.startswith(
                    f"{tools.STOPPED} Nothing answers at http://127.0.0.1:{port} ("), said)
                self.assertTrue(said.endswith(")."), said)
        # The control: once something answers, the file is read, and stands in the way.
        stand_in.answers = holder(TOKEN)
        for settings in self.found(stand_in.port).values():
            said = self.call("jobos_computers", settings)["error"]
            self.assertTrue(said.startswith(
                f"The owner token cannot be read from {self.token_file}: "), said)
        self.assertEqual(stand_in.credentials(), [])

    def test_the_name_localhost_is_connected_to_as_127_0_0_1(self):
        """What the name stands for is the system's to say. The server listens on IPv4, so
        the name is never resolved, and the sentences keep what was written."""
        stand_in = StandIn(self, holder(TOKEN), other=as_a_server)       # on 127.0.0.1 only
        by_file, by_setting = self.found(stand_in.port, "localhost").values()
        capitals = by_setting | {"server": f"http://LOCALHOST:{stand_in.port}/"}
        for settings in (by_file, by_setting, capitals):
            with self.subTest(settings=settings), \
                    mock.patch.object(tools.http.client, "HTTPConnection",
                                      wraps=http.client.HTTPConnection) as connected:
                self.assertEqual(self.call("jobos_computers", settings), ANSWERED)
                self.assertEqual([call.args for call in connected.call_args_list],
                                 [("127.0.0.1", stand_in.port)] * 3)
        stand_in.answers = STRANGERS["a wrong proof"]
        for settings in (by_file, by_setting):
            self.assertEqual(self.call("jobos_computers", settings),
                             self.not_shown(stand_in.port, "localhost"))
        self.assertEqual(self.call("jobos_computers", capitals),
                         self.not_shown(stand_in.port, "LOCALHOST"))

    def test_the_sentence_says_what_was_found_and_what_the_person_does(self):
        for windows in (False, True):
            with self.subTest(windows=windows):
                said = tools.Server._unshown("http://127.0.0.1:8760", "the-token-file", windows)
                self.assertTrue(said.startswith(
                    "What answers at http://127.0.0.1:8760 did not show that it holds the "
                    "owner token in the-token-file, so the JobOS tools sent it nothing. "), said)
                for part in ("Another program may be using the server's port.",
                             "started before JobOS was upgraded or before that file was "
                             "replaced", "`jobos server stop` cannot end",
                             "Ctrl-C in the terminal it runs in", "`jobos server run`"):
                    self.assertIn(part, said)
        elsewhere = tools.Server._unshown("http://127.0.0.1:8760", "the-token-file", False)
        self.assertTrue(elsewhere.endswith(
            "or, if it starts at login, with `jobos server autostart off` and `jobos server "
            "autostart on`."), elsewhere)
        # On Windows the entry's server is ended as `jobos server stop` ends one.
        windows = tools.Server._unshown("http://127.0.0.1:8760", "the-token-file", True)
        self.assertTrue(windows.endswith("or, if it starts at login, by logging out and in "
                                         "again."), windows)
        self.assertNotIn("autostart", windows)


class TokenFile(Case):
    """The setting `token_file` can name any file. Only one that holds a line shaped as an
    owner token is taken for the token file, and no answer quotes what another one holds."""

    NOT_ONE = {
        "the lines of a private key": key_lines().encode("ascii"),
        "nothing": b"",
        "white space alone": b" \n\t\r\n",
        "a space inside the line": b"Zq9Zq9Zq9Zq9 Zq9Zq9Zq9Zq9\n",
        "19 characters": b"Zq9" * 6 + b"Z\n",
        "201 characters": b"Zq9" * 67 + b"\n",
        "two lines that are each shaped as a token": b"Zq9" * 8 + b"\n" + b"Xw7" * 8 + b"\n",
        "bytes that are not UTF-8": b"\xff\xfe" + b"Zq9" * 8 + b"\n",
        "a letter that is no ASCII": ("Zq9" * 8 + "\u00e9\n").encode("utf-8"),
        "characters that no token has": b"Zq9" * 8 + b"+/=\n",
        "a byte that is no character": b"Zq9" * 4 + b"\x00" + b"Zq9" * 4 + b"\n",
    }

    def test_a_file_that_holds_no_token_is_said_to_hold_none_and_is_not_quoted(self):
        for what, content in self.NOT_ONE.items():
            self.token_file.write_bytes(content)
            written = content.decode("latin-1")
            # A listener that would be taken if what the file holds were taken for a token.
            stand_in = StandIn(self, holder(written.strip()), other=as_a_server)
            by_file, by_setting = self.found(stand_in.port).values()
            for by, settings, tools_asked in (("the state file", by_file, EVERY_TOOL),
                                              ("the setting `server`", by_setting,
                                               EVERY_TOOL[:1])):
                for name, args in tools_asked:
                    with self.subTest(file=what, found_by=by, tool=name):
                        said = self.said(name, settings, **args)
                        self.assertEqual(json.loads(said), {
                            "error": NO_TOKEN.format(file=self.token_file), "failed": True})
                        for at in range(len(written) - RUN + 1):
                            self.assertNotIn(written[at:at + RUN], said)
            with self.subTest(file=what):
                self.assertEqual(set(stand_in.requests()), {("GET", "/v1/owner/proof")})
                self.assertEqual(stand_in.credentials(), [])

    def test_one_line_of_20_to_200_such_characters_is_the_token(self):
        for what, content in (
                ("20 characters", b"Zq9" * 6 + b"Zq\n"),
                ("200 characters", b"Zq9" * 66 + b"Zq\n"),
                ("every kind of character a token has", b"AZaz09-_" * 5 + b"-_-\n"),
                ("white space around the line", b" \t" + b"Zq9" * 8 + b" \r\n\n"),
                ("no line end", b"Zq9" * 8)):
            token = content.decode("ascii").strip()
            self.token_file.write_bytes(content)
            stand_in = StandIn(self, holder(token), other=as_a_server)
            for by, settings in self.found(stand_in.port).items():
                with self.subTest(file=what, found_by=by):
                    del stand_in.asked[:]
                    self.assertEqual(self.call("jobos_computers", settings), ANSWERED)
                    self.assertEqual(stand_in.credentials(), [f"Bearer {token}"] * 2)

    def test_a_file_that_cannot_be_read_is_named_with_what_the_system_says(self):
        self.token_file.unlink()
        stand_in = StandIn(self, holder(TOKEN), other=as_a_server)
        settings = self.found(stand_in.port)["the state file"]
        said = self.call("jobos_computers", settings)["error"]
        self.assertTrue(said.startswith(f"The owner token cannot be read from {self.token_file}: "),
                        said)
        self.assertEqual(self.call("jobos_computers", settings | {"token_file": " "}), {
            "error": "The setting `token_file` is empty. `jobos hermes install` sets it.",
            "failed": True})
        self.assertEqual(stand_in.credentials(), [])


class Job(Case):
    """What the setting `job` holds, as Hermes stores it, and the job that a tool then asks
    the server about. `jobos hermes install` hands Hermes a short name such as `off` or
    `007` in double quotes, and Hermes stores that text with its quotes."""

    def asked(self, stored, tool="jobos_timeline", **args):
        """What a tool of an agent whose setting `job` holds `stored` answers, the addresses
        of jobs that the listener was asked at, and every request it was sent."""
        stand_in = StandIn(self, holder(TOKEN), other=as_a_server)
        settings = self.found(stand_in.port)["the state file"] | {"job": stored}
        answer = self.call(tool, settings, **args)
        return answer, [path for _, path in stand_in.requests()
                        if path.startswith("/v1/owner/jobs/")], stand_in.requests()

    def test_a_name_is_taken_without_the_space_and_one_pair_of_quotes_around_it(self):
        for stored, job in (('"off"', "off"), ('"007"', "007"), ("acme", "acme"),
                            (" acme ", "acme"), (' "off"\n', "off"), ('"a"', "a"),
                            # One pair, and only a pair: what is left is asked as it is.
                            ('"', "%22"), ('""off""', "%22off%22"), ('"off', "%22off"),
                            ('off"', "off%22"), ("'off'", "%27off%27"), ('o"f"f', "o%22f%22f")):
            with self.subTest(stored=stored):
                _, jobs, _ = self.asked(stored)
                self.assertEqual(jobs, [f"/v1/owner/jobs/{job}/{what}"
                                        for what in ("clock", "timeline")])

    def test_the_job_of_an_answer_is_the_name_without_its_quotes(self):
        answer, _, _ = self.asked('"acme"', "jobos_computers")
        self.assertEqual(answer, ANSWERED)
        answer, _, _ = self.asked('"off"', "jobos_computers")
        self.assertEqual(answer, {"error": "The JobOS server has no job 'off'. Set this agent's "
                                           "job with: hermes plugins config jobos",
                                  "failed": True})

    def test_no_job_and_an_empty_one_are_no_job_set_and_nothing_is_asked(self):
        for stored in (None, "", "   ", '""', ' "" '):
            with self.subTest(stored=stored):
                answer, _, requests = self.asked(stored)
                self.assertEqual((answer, requests), ({"error": NO_JOB, "failed": True}, []))
        stand_in = StandIn(self, holder(TOKEN), other=as_a_server)
        settings = self.found(stand_in.port)["the state file"]
        del settings["job"]         # a setting that is not there at all
        self.assertEqual(self.call("jobos_timeline", settings),
                         {"error": NO_JOB, "failed": True})
        self.assertEqual(stand_in.asked, [])

    def test_a_job_that_hermes_kept_as_a_number_or_a_switch_is_refused_with_what_to_do(self):
        """`hermes config set` stores `off` as false, `on` as true, `007` as 7 and `1e5` as
        100000.0. What the name was cannot be told from that."""
        for stored in (False, True, 7, 100000.0, 0, 0.0, ["acme"], {"slug": "acme"}):
            for name, args in EVERY_TOOL:
                with self.subTest(stored=stored, tool=name):
                    answer, _, requests = self.asked(stored, name, **args)
                    self.assertEqual((answer, requests),
                                     ({"error": NO_TEXT, "failed": True}, []))


if __name__ == "__main__":
    unittest.main()
