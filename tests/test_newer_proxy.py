"""The look for a newer JobOS goes through the proxy that uv goes through (`newer._connection`).

A stand-in for a proxy notes what it is told and leads to the stand-in for GitHub. Behind a real one
the connection is encrypted before the request is sent. Most tests here leave that out, so that they
can read what arrives, and one of them looks at how it begins."""

import base64
import os
import re
import socket
import threading
import unittest
import urllib.request
from unittest import mock

from jobos import newer
from tests import test_newer
from tests.test_newer import CONNECTION, NOW, REQUEST

VARIABLES = [name for proxy in ("https_proxy", "http_proxy", "all_proxy", "no_proxy", "ftp_proxy")
             for name in (proxy, proxy.upper())]


class Proxy:
    """`told` has the head of each request, and `passed` every byte that was sent through it.
    `answer` is what it says to a request."""

    def __init__(self, test, port):
        self.told, self.passed, self.port_behind = [], [], port
        self.answer = b"HTTP/1.1 200 Connection established\r\n\r\n"
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port, self.over = self.listener.getsockname()[1], False
        thread = threading.Thread(target=self.serve, daemon=True)
        thread.start()
        test.addCleanup(self.end, thread)

    def serve(self):
        while True:
            peer, _ = self.listener.accept()
            with peer:
                if self.over:
                    return
                head = b""
                while not head.endswith(b"\r\n\r\n") and (more := peer.recv(1)):
                    head += more
                self.told.append(head.decode("ascii"))
                if head.startswith(b"CONNECT "):
                    peer.sendall(self.answer)
                    if b" 200 " in self.answer:
                        self.passes(peer)

    def passes(self, peer):
        said = peer.recv(65536)
        self.passed.append(said)
        if said.endswith(b"\r\n\r\n"):
            with socket.create_connection(("127.0.0.1", self.port_behind), timeout=10) as there:
                there.sendall(said)
                while more := there.recv(65536):
                    peer.sendall(more)

    def end(self, thread):
        self.over = True
        socket.create_connection(("127.0.0.1", self.port), timeout=10).close()
        thread.join(10)
        self.listener.close()


class Case(test_newer.Looking):
    """`straight` counts the looks that go to GitHub without a proxy."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.dict(os.environ))
        for name in VARIABLES:
            os.environ.pop(name, None)
        # What the settings of the computer say on which the tests run is no part of them.
        self.enterContext(mock.patch.multiple(
            urllib.request, getproxies=urllib.request.getproxies_environment,
            proxy_bypass=urllib.request.proxy_bypass_environment))
        newer.want(self.dirs, True)
        self.proxy = Proxy(self, self.github.port)
        self.address = f"http://127.0.0.1:{self.proxy.port}"
        self.straight, self.encrypted = 0, False
        self.enterContext(mock.patch.object(newer, "_connection", self.connection))

    def connection(self):
        """The connection that the look makes by itself. One that would go to GitHub goes to the
        stand-in."""
        made = CONNECTION()
        if made.host == newer.HOST:
            made.close()
            self.straight += 1
            return self.github.connection()
        self.assertEqual(made.timeout, newer.SECONDS)
        if not self.encrypted:
            made._context = mock.Mock(wrap_socket=lambda sock, server_hostname: sock)
        return made

    def goes(self, **variables):
        """How a look goes in this environment: whether through the proxy. It gets its answer."""
        for name in VARIABLES:
            os.environ.pop(name, None)
        os.environ.update(variables)
        self.now += test_newer.DAY
        before = len(self.proxy.told), self.straight
        self.assertEqual(self.look(), 1)
        self.assertIsNone(newer.last(self.dirs).silent_since)
        through, straight = len(self.proxy.told) - before[0], self.straight - before[1]
        self.assertEqual(through + straight, 1)
        return bool(through)


class Through(Case):
    def test_github_is_sent_the_same_bytes(self):
        self.assertTrue(self.goes(HTTPS_PROXY=self.address))
        self.assertEqual(self.github.requests, [REQUEST])
        self.assertEqual(newer.last(self.dirs).newest, test_newer.NEW)

    def test_the_proxy_is_told_the_name_of_the_host_and_nothing_else(self):
        """Python 3.12 and later say it twice."""
        self.goes(HTTPS_PROXY=self.address)
        [told] = self.proxy.told
        self.assertRegex(told, r"\ACONNECT api\.github\.com:443 HTTP/1\.[01]\r\n"
                               r"(Host: api\.github\.com:443\r\n)?\r\n\Z")

    def test_what_goes_through_it_is_encrypted_and_for_github_alone(self):
        self.encrypted = True
        os.environ["HTTPS_PROXY"] = self.address
        self.assertEqual(self.look(), 0)
        [passed] = self.proxy.passed
        self.assertEqual(passed[:2], b"\x16\x03", "the first words of an encrypted connection")
        self.assertIn(b"api.github.com", passed, "whose certificate has to be there")
        self.assertNotIn(b"jobos", passed)
        self.assertEqual(newer.last(self.dirs).silent_since, NOW)

    def test_each_variable_that_uv_knows(self):
        for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
            with self.subTest(name):
                self.assertTrue(self.goes(**{name: self.address}))
        self.assertTrue(self.goes(HTTPS_PROXY=self.address, ALL_PROXY="http://127.0.0.1:9"))
        self.assertTrue(self.goes(HTTPS_PROXY=self.address.removeprefix("http://")))

    def test_the_settings_of_the_system(self):
        """Python reads them on macOS and Windows where no variable is set."""
        socks = "http://127.0.0.1:9"
        for found, past, through in (({"https": self.address}, False, True),
                                     ({"https": self.address}, True, False), ({}, False, False),
                                     ({"https": self.address, "socks": socks}, False, True),
                                     ({"all": self.address, "socks": socks}, False, True),
                                     ({"socks": socks}, True, False)):
            with self.subTest(found=found, past=past), \
                    mock.patch.object(urllib.request, "getproxies", lambda: found), \
                    mock.patch.object(urllib.request, "proxy_bypass", lambda host: past):
                self.assertEqual(self.goes(), through)

    def test_a_name_and_a_password_are_for_the_proxy_alone(self):
        self.goes(HTTPS_PROXY=self.address.replace("//", "//ada:p%40ss%3Aword@"))
        [word] = re.findall(r"(?m)^Proxy-Authorization: Basic (\S+)\r$", self.proxy.told[0])
        self.assertEqual(base64.b64decode(word), b"ada:p@ss:word")
        self.assertEqual(self.github.requests, [REQUEST])

    def test_a_proxy_without_a_port_has_that_of_http(self):
        with mock.patch.dict(os.environ, {"HTTPS_PROXY": "http://proxy.example.com"}):
            made = CONNECTION()
        self.assertEqual((made.host, made.port), ("proxy.example.com", 80))


class PastIt(Case):
    def test_the_exceptions_count(self):
        for exception, through in (("api.github.com", False), (".github.com", False),
                                   ("example.com, github.com", False), ("*", False),
                                   ("example.com", True), ("", True)):
            for name in ("NO_PROXY", "no_proxy"):
                with self.subTest(exception=exception, name=name):
                    self.assertEqual(self.goes(HTTPS_PROXY=self.address, **{name: exception}),
                                     through)

    def test_one_for_other_addresses_is_none(self):
        self.assertFalse(self.goes())
        self.assertFalse(self.goes(HTTP_PROXY=self.address, FTP_PROXY=self.address))

    def test_an_exception_holds_for_one_that_python_cannot_speak_to_as_well(self):
        self.assertFalse(self.goes(ALL_PROXY=self.address.replace("http", "socks5"),
                                   NO_PROXY="github.com"))


class NoAnswer(Case):
    """Nothing fails, and nothing is said of the address, which can hold a password."""

    def silent(self, address):
        os.environ["HTTPS_PROXY"] = address
        self.now += test_newer.DAY
        self.assertEqual(self.look(), 0)
        self.assertIsNotNone(newer.last(self.dirs).silent_since)

    def test_a_proxy_that_refuses(self):
        for said in (b"HTTP/1.1 407 Proxy Authentication Required\r\n\r\n",
                     b"HTTP/1.1 403 Forbidden\r\n\r\n", b"220 ready\r\n", b""):
            with self.subTest(said):
                self.proxy.answer = said
                self.silent(self.address)
        self.assertEqual((self.straight, self.proxy.passed), (0, []))

    def test_one_that_python_cannot_speak_to_is_not_gone_around(self):
        """Whoever set it can want that GitHub does not learn the address of their network."""
        for scheme in ("socks4", "socks5", "socks5h", "https"):
            with self.subTest(scheme):
                self.silent(self.address.replace("http", scheme))
        self.assertEqual((self.straight, self.proxy.told), (0, []))

    def test_nor_is_one_that_is_named_as_one_of_socks_alone(self):
        """As in the settings of a Mac, whose Python gives it an address like that of any other. To
        speak to it as to one of HTTP would be no way to GitHub either."""
        for found in ({"socks": self.address}, {"socks": self.address.replace("http", "socks")},
                      {"http": self.address, "ftp": self.address, "socks": self.address}):
            with self.subTest(found), \
                    mock.patch.object(urllib.request, "getproxies", lambda: found):
                self.now += test_newer.DAY
                self.assertEqual(self.look(), 0)
                self.assertIsNotNone(newer.last(self.dirs).silent_since)
        self.assertEqual((self.straight, self.proxy.told), (0, []))

    def test_an_address_that_is_none(self):
        """A password with a sign in it that has to be written another way ends the name of the
        host, and a part of it stands where the port should."""
        self.silent("http://ada:pass/word@127.0.0.1:3128")
        self.assertEqual((self.straight, self.proxy.told), (0, []))


if __name__ == "__main__":
    unittest.main()
