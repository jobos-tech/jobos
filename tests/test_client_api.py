import http.client
import os
import socket
import stat
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import network, paths
from jobos.client import api as api_module
from jobos.client import pairing
from jobos.client.api import Api, Refused, Unreachable
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store
from tests import company


class Addresses(unittest.TestCase):
    def test_a_server_address_is_http_or_https_with_a_host(self):
        for bad in ("", "tower:8760", "ftp://tower", "http://", "//tower"):
            with self.assertRaises(ValueError, msg=bad):
                Api(bad)

    def test_https_and_a_path_prefix_are_kept(self):
        api = Api("https://example.com/jobos/")
        self.assertTrue(api._secure)
        self.assertEqual((api._host, api._port, api._prefix), ("example.com", None, "/jobos"))
        self.assertEqual(api.server, "https://example.com/jobos")

    def test_systems_are_named_as_the_server_expects(self):
        names = [api_module.system_name(p) for p in ("linux", "darwin", "win32", "freebsd14")]
        self.assertEqual(names, ["linux", "macos", "windows", "linux"])


class Talking(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "server.db")
        self.addCleanup(self.store.close)
        self.server = make_server(Service(self.store, Archive(tmp.name), "owner"))
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.url = "http://%s:%s" % self.server.server_address[:2]
        self.store.add_job("acme", "Acme Ltd")

    def api(self, token=None):
        api = Api(self.url, token, timeout=5)
        self.addCleanup(api.close)
        return api

    def test_pairing_gives_a_token_that_works(self):
        answer = self.api().pair(self.store.invite("acme"), "laptop")
        self.assertEqual(answer["job"], {"slug": "acme", "name": "Acme Ltd"})
        self.assertEqual(self.store.client(answer["client"]).system, api_module.system_name())
        reported = self.api(answer["token"]).status({"recorder": None})
        self.assertTrue(reported["ok"])

    def test_a_refusal_carries_the_servers_word_for_it(self):
        with self.assertRaises(Refused) as caught:
            self.api().pair("AAAA-AAAA-AAAA", "laptop")
        self.assertEqual((caught.exception.status, caught.exception.error), (403, "bad_code"))
        with self.assertRaises(Refused) as caught:
            self.api("wrong").status({})
        self.assertEqual(caught.exception.error, "unauthorized")

    def test_over_plain_http_there_is_no_certificate_to_ask_about(self):
        with mock.patch.object(network, "standing", side_effect=AssertionError):
            self.assertTrue(self.api().health()["ok"])

    def test_a_connection_the_server_closed_is_opened_again(self):
        api = self.api()
        self.assertTrue(api.health()["ok"])
        api._connection.sock.close()          # as an idle timeout on the server would
        self.assertTrue(api.health()["ok"])

    def test_each_request_of_a_delivery_says_when_the_file_was_last_written(self):
        api, sent = self.api("token"), []

        def send(method, path, body, headers):
            sent.append(headers.get("X-JobOS-Ended"))
            return 200, b'{"complete": false, "received": 0}'

        with mock.patch.object(api, "_send", send):
            api.upload_stands("v-20260314T101500.mkv", "0" * 64, 8, 1773483420)
            api.upload_piece("v-20260314T101500.mkv", "0" * 64, 8, 0, b"recorded", 1773483420)
            api.upload_stands("v-20260314T101500.mkv", "0" * 64, 8)
            api.upload_piece("v-20260314T101500.mkv", "0" * 64, 8, 0, b"recorded")
        self.assertEqual(sent, ["1773483420", "1773483420", None, None])

    def test_leaving_tells_the_server_which_refuses_the_token_from_then_on(self):
        answer = self.api().pair(self.store.invite("acme"), "laptop")
        self.assertEqual(Api.leave(self.url, answer["token"]), api_module.TOLD)
        self.assertIsNotNone(self.store.client(answer["client"]).left_at)
        with self.assertRaises(Refused) as caught:
            self.api(answer["token"]).status({})
        self.assertEqual((caught.exception.status, caught.exception.error), (410, "left"))

    def test_a_server_that_cannot_be_told_is_said_so_and_nothing_is_raised(self):
        answer = self.api().pair(self.store.invite("acme"), "laptop")
        for server, token, why in (
                ("http://127.0.0.1:9", answer["token"], "nobody listens there"),
                ("not an address", answer["token"], "no address at all"),
                ("http://" + "a" * 64 + ".example.com", answer["token"], "no name can be this"),
                (self.url + "/older", answer["token"], "a server without this request")):
            try:
                told = Api.leave(server, token)
            except Exception as error:
                self.fail(f"leaving raised {error!r} where {why}")
            self.assertEqual(told, api_module.NOT_TOLD, why)
        self.assertIsNone(self.store.client(answer["client"]).left_at)

    def test_a_server_that_does_not_know_the_token_is_no_server_that_was_not_told(self):
        """Such a server holds no pairing that the token would end, and lists no computer
        for it: there is nothing that its owner would have to end by hand."""
        answer = self.api().pair(self.store.invite("acme"), "laptop")
        try:
            told = Api.leave(self.url, "not-a-token")
        except Exception as error:
            self.fail(f"leaving raised {error!r}")
        self.assertEqual(told, api_module.NOT_KNOWN)
        self.assertIsNone(self.store.client(answer["client"]).left_at,
                          "the pairing of another token is not touched")

    def test_the_three_answers_of_leaving_are_three(self):
        self.assertEqual(len({api_module.TOLD, api_module.NOT_TOLD, api_module.NOT_KNOWN}), 3)

    def test_a_server_that_ended_the_pairing_already_has_nothing_left_to_be_told(self):
        answer = self.api().pair(self.store.invite("acme"), "laptop")
        self.store.revoke(answer["client"])
        self.assertEqual(Api.leave(self.url, answer["token"]), api_module.TOLD)
        other = self.api().pair(self.store.invite("acme"), "desktop")
        self.assertEqual(Api.leave(self.url, other["token"]), api_module.TOLD)
        self.assertEqual(Api.leave(self.url, other["token"]), api_module.TOLD, "told twice")

    def test_a_server_that_falls_silent_is_not_waited_for_long(self):
        silent = socket.socket()
        self.addCleanup(silent.close)
        silent.bind(("127.0.0.1", 0))
        silent.listen(1)                  # connections are taken, and nothing ever answers
        self.assertLessEqual(api_module.LEAVE_SECONDS, 10)
        started = time.monotonic()
        with mock.patch.object(api_module, "LEAVE_SECONDS", 0.3):
            told = Api.leave("http://127.0.0.1:%d" % silent.getsockname()[1], "token")
        self.assertEqual(told, api_module.NOT_TOLD)
        self.assertLess(time.monotonic() - started, 5)

    def test_nobody_listening_is_unreachable(self):
        with self.assertRaises(Unreachable):
            Api("http://127.0.0.1:9", timeout=2).health()

    def test_something_else_answering_is_unreachable_too(self):
        api = self.api()
        with mock.patch.object(Api, "_send", return_value=(200, b"<html>hello</html>")):
            with self.assertRaises(Unreachable):
                api.health()

    def test_a_failure_on_a_new_connection_is_not_tried_twice(self):
        api = self.api()
        calls = []

        def failing(*args):
            calls.append(args)
            raise http.client.RemoteDisconnected("closed")

        with mock.patch.object(Api, "_send", side_effect=failing):
            with self.assertRaises(Unreachable):
                api.health()
        self.assertEqual(len(calls), 1)


class Secured(unittest.TestCase):
    """A server at an https address of its owner's. The store of a new Windows lacks the authority
    of its certificate, until Windows itself has needed that."""

    ADDRESS = "tower.example.com:8443"

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp, self.authority, self.learns, self.asked = (
            Path(directory.name), company.Authority(), True, [])
        self.store = Store(self.tmp / "server.db")
        self.addCleanup(self.store.close)
        self.store.add_job("acme", "Acme Ltd")
        server = make_server(Service(self.store, Archive(directory.name), "owner"))
        self.addCleanup(server.server_close)
        server.socket = company.shows(self.tmp, self.authority.signs("tower.example.com")) \
            .wrap_socket(server.socket, server_side=True)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.shutdown)
        connect, there = socket.create_connection, ("127.0.0.1", server.server_port)
        for patch in (
                mock.patch.dict(os.environ, {"SSL_CERT_FILE": str(self.tmp / "store.pem")}),
                mock.patch.object(network, "have_windows_ask", self.asks),
                mock.patch.object(socket, "create_connection",
                                  lambda _, *more, **words: connect(there, *more, **words))):
            self.enterContext(patch)
        self.trusts(company.Authority())

    def trusts(self, authority):
        (self.tmp / "store.pem").write_text(authority.pem, encoding="ascii")

    def asks(self, address, seconds, over, straight):
        self.asked.append((address, seconds, straight))
        if self.learns:
            self.trusts(self.authority)
        return self.learns is not None

    def api(self, **more):
        api = Api(f"https://{self.ADDRESS}", **more)
        self.addCleanup(api.close)
        return api

    def refused(self):
        with self.assertRaises(Unreachable) as caught:
            self.api().health()
        return str(caught.exception)

    def test_a_new_windows_is_paired_at_the_first_try(self):
        """Python is connected past every proxy, and Windows has to ask there the same way."""
        api = self.api(timeout=5)
        api.health()
        self.assertEqual(api.pair(self.store.invite("acme"), "laptop")["job"]["slug"], "acme")
        self.assertEqual(self.asked, [(self.ADDRESS, 5, True)], "and no longer than it may wait")

    def test_a_certificate_that_no_authority_signed_is_refused_in_the_same_words(self):
        self.learns = None              # as on a system that nobody has ask
        before = self.refused()
        self.assertRegex(before, r"\Ahttps://tower\.example\.com:8443 did not answer: \[SSL: "
                                 r"CERTIFICATE_VERIFY_FAILED\] certificate verify failed: ")
        self.learns = False
        self.assertEqual(self.refused(), before)

    def test_what_stands_before_the_name_in_an_address_is_not_told(self):
        api = Api(f"https://somebody:secret@{self.ADDRESS}/jobos")
        self.addCleanup(api.close)
        with self.assertRaises((Refused, Unreachable)):
            api.health()
        self.assertEqual([one[0] for one in self.asked], [self.ADDRESS])


class PairingFile(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch.dict(os.environ, {"JOBOS_HOME": tmp.name}):
            self.dirs = paths.prepare(paths.dirs())
        self.pairing = pairing.Pairing("http://127.0.0.1:8760", "c_0123456789ab", "secret",
                                       {"slug": "acme", "name": "Acme Ltd"})

    def test_a_pairing_is_saved_loaded_and_cleared_with_its_flag(self):
        self.assertIsNone(pairing.load(self.dirs))
        pairing.save(self.dirs, self.pairing)
        self.assertEqual(pairing.load(self.dirs), self.pairing)
        self.assertTrue(pairing.paired_flag(self.dirs).exists())
        pairing.clear(self.dirs)
        self.assertIsNone(pairing.load(self.dirs))
        self.assertFalse(pairing.paired_flag(self.dirs).exists())
        pairing.clear(self.dirs)   # clearing twice is not an error

    @unittest.skipUnless(os.name == "posix", "mode bits are a POSIX matter")
    def test_the_token_is_in_a_file_for_its_owner_alone(self):
        pairing.save(self.dirs, self.pairing)
        mode = stat.S_IMODE(pairing.settings_file(self.dirs).stat().st_mode)
        self.assertEqual(mode, 0o600)
        self.assertNotIn("secret", pairing.paired_flag(self.dirs).read_text())

    def test_a_damaged_file_is_no_pairing(self):
        for text in ("", "[]", "{}", '{"server": "x"}',
                     '{"server": 1, "client": 2, "token": 3, "job": 4}'):
            pairing.settings_file(self.dirs).write_text(text)
            self.assertIsNone(pairing.load(self.dirs), text)


if __name__ == "__main__":
    unittest.main()
