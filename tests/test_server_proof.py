"""`GET /v1/owner/proof`: how a listener shows that it holds the owner token.

A program that is about to send the owner token asks this first, so what is held here is the
contract between the two: what the proof is made of, that it is given without a token, and
what is refused.
"""

import hashlib
import hmac
import http.client
import threading
import unittest
from urllib.parse import urlsplit

from jobos.server.app import Refusal, Service, make_server
from tests import test_server_app as listener

OWNER = listener.OWNER
NONCE = "0123456789abcdef" * 2      # 32 characters, the shortest that is taken
BAD_NONCE = (400, {"error": "bad_nonce",
                   "message": "the nonce is 32 to 64 hexadecimal digits in lower case"})


def expected(token, nonce, port):
    """What a listener that holds `token` and is bound to `port` has to answer to `nonce`,
    worked out here from the contract and from nothing of the server's code."""
    message = "jobos proof\n" + nonce + "\n" + str(port)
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

    def test_the_proof_is_the_hmac_of_the_nonce_and_the_port_under_the_owner_token(self):
        status, answer = self.proof()
        self.assertEqual((status, answer), (200, {"proof": expected(OWNER, NONCE, self.port)}))
        self.assertRegex(answer["proof"], r"\A[0-9a-f]{64}\Z")

    def test_the_key_is_the_token_as_utf_8(self):
        token = "t\u00f8ken-\u2713-for-tests"
        other = self.second(Service(self.store, self.archive, token))
        self.host, self.port = other.server_address[:2]
        self.assertEqual(self.proof(), (200, {"proof": expected(token, NONCE, self.port)}))

    def test_it_is_given_without_a_token_and_with_a_wrong_one(self):
        _, client_token = self.paired()
        right = (200, {"proof": expected(OWNER, NONCE, self.port)})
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
                    self.service.proof(asked, peer, False, self.port)
                self.assertEqual((refused.exception.status, refused.exception.body),
                                 (403, owner.exception.body))
                self.assertEqual(refused.exception.body["error"], "owner_is_local")
        for peer in ("127.0.0.1", "127.8.9.10", "::1"):
            with self.subTest(peer=peer):
                self.assertEqual(self.service.proof(asked, peer, False, self.port),
                                 {"proof": expected(OWNER, NONCE, self.port)})

    def test_the_peer_that_is_asked_about_is_the_one_of_the_connection(self):
        """Every connection of these tests comes from this computer, so a request of
        another one is handed to the listener's handler as it would arrive."""
        def routed(peer):
            handler = self.server.RequestHandlerClass.__new__(self.server.RequestHandlerClass)
            handler.client_address, handler.server = (peer, 50000), self.server
            handler.headers = http.client.HTTPMessage()
            return handler._route("GET", urlsplit(f"/v1/owner/proof?nonce={NONCE}"))

        with self.assertRaises(Refusal) as refused:
            routed("192.0.2.7")
        self.assertEqual((refused.exception.status, refused.exception.body["error"]),
                         (403, "owner_is_local"))
        self.assertEqual(routed("127.0.0.1"),
                         (200, {"proof": expected(OWNER, NONCE, self.port)}))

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
                                 (200, {"proof": expected(OWNER, nonce, self.port)}))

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
        """So a listener elsewhere cannot pass the question on to the server and hand back
        its answer: the server answers for the port it is itself bound to."""
        here = self.proof()[1]["proof"]
        other = self.second()
        self.assertNotEqual(other.server_address[1], self.port)
        self.host, self.port = other.server_address[:2]
        there = self.proof()[1]["proof"]
        self.assertNotEqual(here, there)
        self.assertEqual(there, expected(OWNER, NONCE, self.port))

    def test_another_token_gives_another_proof(self):
        answer = self.service.proof({"nonce": [NONCE]}, "127.0.0.1", False, 8760)
        other = Service(self.store, self.archive, OWNER + "x")
        self.assertNotEqual(other.proof({"nonce": [NONCE]}, "127.0.0.1", False, 8760), answer)
        self.assertEqual(answer, {"proof": expected(OWNER, NONCE, 8760)})


if __name__ == "__main__":
    unittest.main()
