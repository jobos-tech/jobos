"""`GET /v1/owner/proof`: how a listener shows that it holds the owner token.

A program that is about to send the owner token asks this first, so what is held here is the
contract between the two: what the proof is made of, that it is given without a token, and
what is refused.
"""

import hashlib
import hmac
import http.client
import threading
import types
import unittest
from urllib.parse import urlsplit

from jobos.server.app import Refusal, Service, make_server
from tests import test_server_app as listener

OWNER = listener.OWNER
NONCE = "0123456789abcdef" * 2      # 32 characters, the shortest that is taken
HERE = "127.0.0.1"      # where the listeners of these tests listen and are asked
BAD_NONCE = (400, {"error": "bad_nonce",
                   "message": "the nonce is 32 to 64 hexadecimal digits in lower case"})


def expected(token, nonce, address, port):
    """What a listener that holds `token` has to answer to `nonce` over a connection whose
    end on its own side has the address `address` and the port `port`, worked out here from
    the contract and from nothing of the server's code."""
    message = "jobos proof\n" + nonce + "\n" + address + "\n" + str(port)
    return hmac.new(token.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()


class Proof(listener.ListenerCase):
    def proof(self, nonce=NONCE, **more):
        return self.ask("GET", f"/v1/owner/proof?nonce={nonce}", **more)

    def second(self, service=None):
        """Another listener, on a port of its own. Returns it."""
        other = make_server(service or self.service)
        self.addCleanup(other.server_close)
        threading.Thread(target=other.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(other.shutdown)
        return other

    def routed(self, peer, end):
        """What the listener's handler answers to the question over a connection from
        `peer` whose end on the server's side is `end`. Every connection of these tests
        comes from this computer and reaches the listener at 127.0.0.1, so another one is
        handed to the handler as it would arrive."""
        handler = self.server.RequestHandlerClass.__new__(self.server.RequestHandlerClass)
        handler.client_address, handler.server = (peer, 50000), self.server
        handler.connection = types.SimpleNamespace(getsockname=lambda: end)
        handler.headers = http.client.HTTPMessage()
        return handler._route("GET", urlsplit(f"/v1/owner/proof?nonce={NONCE}"))

    def test_the_proof_is_the_hmac_of_nonce_address_and_port_under_the_owner_token(self):
        """Asked through the listener, which listens on 127.0.0.1: the address and the port
        are those of its end of the connection the question came over."""
        status, answer = self.proof()
        self.assertEqual((status, answer),
                         (200, {"proof": expected(OWNER, NONCE, "127.0.0.1", self.port)}))
        self.assertRegex(answer["proof"], r"\A[0-9a-f]{64}\Z")

    def test_two_addresses_give_two_proofs_for_one_nonce_and_port(self):
        """Each side signs what it sees of the one connection. A program in between, on the
        same port at another address of this computer, is answered for the address that it
        reached, and that answer is no proof at the address the asker reached."""
        asked = {"nonce": [NONCE]}
        one = self.service.proof(asked, "127.0.0.1", False, "127.0.0.1", 8760)
        other = self.service.proof(asked, "127.0.0.1", False, "127.0.0.2", 8760)
        self.assertEqual(one, {"proof": expected(OWNER, NONCE, "127.0.0.1", 8760)})
        self.assertEqual(other, {"proof": expected(OWNER, NONCE, "127.0.0.2", 8760)})
        self.assertNotEqual(one, other)
        # Address and port are two lines: the end of one is not the beginning of the other.
        self.assertNotEqual(self.service.proof(asked, "127.0.0.1", False, "127.0.0.18", 760), one)

    def test_the_address_and_the_port_are_those_of_the_connection_and_not_of_the_listener(self):
        """A listener on every address is bound to none of them, and a connection reaches
        it at one. The proof names that one, with the port the connection reached."""
        self.assertEqual(self.server.server_address[:2], ("127.0.0.1", self.port))
        self.assertEqual(self.routed("127.0.0.1", ("127.0.0.2", 4321)),
                         (200, {"proof": expected(OWNER, NONCE, "127.0.0.2", 4321)}))
        # A socket of IPv6 names its end in four parts, of which the first two are these.
        self.assertEqual(self.routed("::1", ("::1", 4321, 0, 0)),
                         (200, {"proof": expected(OWNER, NONCE, "::1", 4321)}))

    def test_the_key_is_the_token_as_utf_8(self):
        token = "t\u00f8ken-\u2713-for-tests"
        other = self.second(Service(self.store, self.archive, token))
        self.host, self.port = other.server_address[:2]
        self.assertEqual(self.proof(),
                         (200, {"proof": expected(token, NONCE, HERE, self.port)}))

    def test_it_is_given_without_a_token_and_with_a_wrong_one(self):
        _, client_token = self.paired()
        right = (200, {"proof": expected(OWNER, NONCE, HERE, self.port)})
        for token in (None, "not the token", client_token, OWNER):
            with self.subTest(token=token):
                self.assertEqual(self.proof(token=token), right)
        # The control: every other address of the owner asks for the token.
        status, answer = self.ask("GET", "/v1/owner/jobs")
        self.assertEqual((status, answer["error"]), (401, "unauthorized"))

    def test_only_a_get_is_the_question(self):
        status, answer = self.ask("POST", f"/v1/owner/proof?nonce={NONCE}")
        self.assertEqual((status, answer["error"]), (401, "unauthorized"))
        self.assertEqual(self.ask("POST", f"/v1/owner/proof?nonce={NONCE}", token=OWNER)[0], 404)

    def test_a_request_that_was_passed_on_is_refused_as_the_owner_is(self):
        with self.assertRaises(Refusal) as owner:
            self.service.owner(f"Bearer {OWNER}", "127.0.0.1", True)
        for headers in ({"X-Forwarded-For": "192.0.2.7"}, {"Forwarded": "for=192.0.2.7"}):
            for token in (None, OWNER):
                with self.subTest(headers=headers, token=token):
                    self.assertEqual(self.proof(headers=headers, token=token),
                                     (403, owner.exception.body))
        self.assertEqual(owner.exception.body, {
            "error": "owner_is_local", "message": "the owner is served on this computer only"})

    def test_a_peer_that_is_not_on_this_computer_is_refused_as_the_owner_is(self):
        asked = {"nonce": [NONCE]}
        for peer in ("192.0.2.7", "2001:db8::1", "not-an-address", ""):
            with self.subTest(peer=peer):
                with self.assertRaises(Refusal) as owner:
                    self.service.owner(f"Bearer {OWNER}", peer, False)
                with self.assertRaises(Refusal) as refused:
                    self.service.proof(asked, peer, False, HERE, self.port)
                self.assertEqual((refused.exception.status, refused.exception.body),
                                 (403, owner.exception.body))
                self.assertEqual(refused.exception.body["error"], "owner_is_local")
        for peer in ("127.0.0.1", "127.8.9.10", "::1"):
            with self.subTest(peer=peer):
                self.assertEqual(self.service.proof(asked, peer, False, HERE, self.port),
                                 {"proof": expected(OWNER, NONCE, HERE, self.port)})

    def test_the_peer_that_is_asked_about_is_the_one_of_the_connection(self):
        end = (HERE, self.port)
        with self.assertRaises(Refusal) as refused:
            self.routed("192.0.2.7", end)
        self.assertEqual((refused.exception.status, refused.exception.body["error"]),
                         (403, "owner_is_local"))
        self.assertEqual(self.routed("127.0.0.1", end),
                         (200, {"proof": expected(OWNER, NONCE, HERE, self.port)}))

    def test_a_nonce_is_32_to_64_hexadecimal_digits_in_lower_case(self):
        for nonce in ("", "0" * 31, "0" * 65, "0" * 31 + "A", "0" * 31 + "g",
                      "0" * 31 + "F" + "0" * 8, "0" * 32 + "%0A", "%20" + "0" * 32,
                      "0" * 16 + "-" + "0" * 16, "0x" + "0" * 32, "0" * 128):
            with self.subTest(nonce=nonce):
                self.assertEqual(self.proof(nonce), BAD_NONCE)
        self.assertEqual(self.ask("GET", "/v1/owner/proof"), BAD_NONCE, "no nonce at all")
        self.assertEqual(self.ask("GET", "/v1/owner/proof?once=" + NONCE), BAD_NONCE)
        # The controls: the shortest and the longest, and every digit there is.
        for nonce in ("0" * 32, "f" * 64, "0123456789abcdef" * 3, "9" * 33, "a" * 63):
            with self.subTest(nonce=nonce):
                self.assertEqual(self.proof(nonce),
                                 (200, {"proof": expected(OWNER, nonce, HERE, self.port)}))

    def test_a_refusal_of_the_place_comes_before_one_of_the_nonce(self):
        status, answer = self.proof("not a nonce".replace(" ", "+"),
                                    headers={"X-Forwarded-For": "192.0.2.7"})
        self.assertEqual((status, answer["error"]), (403, "owner_is_local"))

    def test_two_nonces_give_two_proofs(self):
        one, other = "0" * 32, "0" * 31 + "1"
        self.assertNotEqual(self.proof(one)[1]["proof"], self.proof(other)[1]["proof"])
        self.assertEqual(self.proof(one), self.proof(one), "the same nonce, the same proof")
        # A nonce is not read as a number: one more digit in front is another nonce.
        self.assertNotEqual(self.proof("0" * 33)[1]["proof"], self.proof(one)[1]["proof"])

    def test_a_listener_on_another_port_gives_another_proof_for_the_same_nonce(self):
        """So a listener on another port cannot pass the question on to the server and
        hand back its answer: the server answers for the port that the question reached."""
        here = self.proof()[1]["proof"]
        other = self.second()
        self.assertNotEqual(other.server_address[1], self.port)
        self.host, self.port = other.server_address[:2]
        there = self.proof()[1]["proof"]
        self.assertNotEqual(here, there)
        self.assertEqual(there, expected(OWNER, NONCE, HERE, self.port))

    def test_another_token_gives_another_proof(self):
        asked = {"nonce": [NONCE]}
        answer = self.service.proof(asked, "127.0.0.1", False, HERE, 8760)
        other = Service(self.store, self.archive, OWNER + "x")
        self.assertNotEqual(other.proof(asked, "127.0.0.1", False, HERE, 8760), answer)
        self.assertEqual(answer, {"proof": expected(OWNER, NONCE, HERE, 8760)})


if __name__ == "__main__":
    unittest.main()
