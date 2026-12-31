"""What JobOS trusts, and what it has uv and the package of the models trust (`jobos.network`)."""

import json
import math
import os
import ssl
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos import network, newer
from jobos.client.api import Api, Unreachable
from tests import company
from tests.company import DAY, Authority

DEFAULT = ssl.create_default_context
PROXIES = [name for word in ("https_proxy", "http_proxy", "all_proxy", "no_proxy")
           for name in (word, word.upper())]


def as_since_313(*words, **more):
    """Python's default context as Python 3.13 and later have it."""
    made = DEFAULT(*words, **more)
    made.verify_flags |= ssl.VERIFY_X509_STRICT
    return made


class Case(unittest.TestCase):
    """Python's default context is that of 3.13 here, with every Python. `trusts` puts an authority
    into the store of this system, as far as this process goes: it is the file that OpenSSL reads in
    the store's place."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name)
        self.enterContext(mock.patch.dict(os.environ))
        self.enterContext(mock.patch.multiple(ssl, create_default_context=as_since_313,
                                              _create_default_https_context=as_since_313))
        for name in (*PROXIES, *network.UV_STORE, "SSL_CERT_FILE", "SSL_CERT_DIR"):
            os.environ.pop(name, None)

    def trusts(self, authority):
        store = self.tmp / "store.pem"
        store.write_text(authority.pem, encoding="ascii")
        os.environ["SSL_CERT_FILE"] = str(store)

    def shakes(self, certificate, name="tower.example.com", context=None):
        """The handshake in memory of a client that asks for `name` with a server that shows
        `certificate`. Raises what the client raises."""
        there, back = ssl.MemoryBIO(), ssl.MemoryBIO()
        server = company.shows(self.tmp, certificate).wrap_bio(there, back, server_side=True)
        client = (context or network.context()).wrap_bio(back, there, server_hostname=name)
        for _ in range(4):
            for end in (client, server):
                try:
                    end.do_handshake()
                except ssl.SSLWantReadError:
                    pass
        return client

    def refused(self, *asked, **more):
        with self.assertRaises(ssl.SSLCertVerificationError) as raised:
            self.shakes(*asked, **more)
        return raised.exception.verify_message


class Context(Case):
    def test_an_authority_of_the_store_is_trusted(self):
        authority = Authority()
        self.trusts(authority)
        self.assertEqual(self.shakes(authority.signs("tower.example.com")).version(), "TLSv1.3")

    def test_one_that_lacks_what_those_of_many_companies_lack_is_trusted_with_every_python(self):
        older = Authority(older=True)
        self.trusts(older)
        shown = older.signs("tower.example.com")
        self.shakes(shown)
        self.assertIn("Missing", self.refused(shown, context=ssl.create_default_context()),
                      "else this authority does not show what the flag is for")

    def test_an_authority_that_nobody_knows_is_refused(self):
        for older in (False, True):
            with self.subTest(older=older):
                self.trusts(Authority(older=older))
                other = Authority(older=older)          # of the same name, with another key
                self.assertRegex(self.refused(other.signs("tower.example.com")),
                                 "issuer certificate|signature failure|self.signed")

    def test_a_certificate_for_another_name_is_refused(self):
        for older in (False, True):
            with self.subTest(older=older):
                authority = Authority(older=older)
                self.trusts(authority)
                self.assertIn("ostname mismatch",
                              self.refused(authority.signs("elsewhere.example.com")))

    def test_a_certificate_that_is_old_or_not_valid_yet_is_refused(self):
        for older in (False, True):
            authority = Authority(older=older)
            self.trusts(authority)
            for first, last, word in ((-3 * DAY, -DAY, "expired"), (DAY, 3 * DAY, "not yet valid")):
                with self.subTest(older=older, word=word):
                    self.assertIn(word, self.refused(
                        authority.signs("tower.example.com", first, last)))

    def test_nothing_but_that_one_flag_differs_from_what_python_has(self):
        ours, theirs = network.context(), ssl.create_default_context()
        self.assertEqual(ours.verify_flags, theirs.verify_flags & ~ssl.VERIFY_X509_STRICT)
        for what in ("check_hostname", "verify_mode", "options", "minimum_version", "protocol"):
            self.assertEqual(getattr(ours, what), getattr(theirs, what), what)
        self.assertEqual((ours.check_hostname, ours.verify_mode), (True, ssl.CERT_REQUIRED))


class Connection(Case):
    """The way to a server, which `tests/test_newer_proxy.py` goes to its end."""

    def test_the_exceptions_are_asked_for_the_server_that_is_meant(self):
        os.environ.update(HTTPS_PROXY="http://192.0.2.20:3128", NO_PROXY="files.example.com")
        through = network.connection("github.com", 7)
        self.assertEqual((through.host, through.port, through._tunnel_host, through.timeout),
                         ("192.0.2.20", 3128, "github.com", 7))
        straight = network.connection("files.example.com", 7)
        self.assertEqual((straight.host, straight.port, straight._tunnel_host, straight.timeout),
                         ("files.example.com", 443, None, 7))

    def test_a_proxy_that_python_cannot_speak_to_is_said(self):
        for address in ("socks5://192.0.2.20:1080", "https://192.0.2.20", "http://"):
            with self.subTest(address), self.assertRaises(OSError) as raised:
                os.environ["ALL_PROXY"] = address
                network.connection("github.com", 7)
            self.assertEqual(raised.exception.strerror,
                             "Python cannot speak to the proxy that is set here")


class Standing(Case):
    """A connection that stands, to a server whose authority the store does not have. Windows puts
    it there once it is had to ask."""

    def setUp(self):
        super().setUp()
        self.authority, self.asked, self.made = Authority(), [], []
        self.proxy = company.Proxy(self, self.tmp, self.authority, answer=b"here")
        os.environ["HTTPS_PROXY"] = self.proxy.address
        self.trusts(Authority())

    def make(self):
        self.made.append(network.connection("github.com", 7))
        self.addCleanup(self.made[-1].close)
        return self.made[-1]

    def stands(self, make=None, learns=True, windows=True, **more):
        def asks(*words):
            self.asked.append(words)
            if learns:
                self.trusts(self.authority)
            return windows

        with mock.patch.object(network, "have_windows_ask", asks):
            return network.standing(make or self.make, "github.com", 7, **more)

    def test_what_windows_has_learned_counts_for_a_connection_that_is_made_anew(self):
        """And not for the first one, which goes by the store as it was."""
        def over():
            return False

        stands = self.stands(over=over, straight=True)
        stands.request("GET", "/there")
        self.assertEqual(stands.getresponse().read(), b"here")
        self.assertEqual((self.asked, len(self.proxy.told)), ([("github.com", 7, over, True)], 2))
        self.assertEqual(self.proxy.asked, ["github.com GET /there HTTP/1.1"])
        self.assertIs(stands, self.made[1])
        self.assertIsNone(self.made[0].sock, "the first one is closed")

    def test_a_second_refusal_is_raised(self):
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.stands(learns=False)
        self.assertEqual((len(self.asked), len(self.proxy.told)), (1, 2))

    def test_where_windows_is_not_asked_the_first_one_is(self):
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.stands(windows=False)
        self.assertEqual(len(self.proxy.told), 1)

    def test_nobody_is_asked_about_a_certificate_that_is_known_or_another_error(self):
        self.trusts(self.authority)
        self.stands()
        os.environ["HTTPS_PROXY"] = "socks5://192.0.2.20:1080"
        with self.assertRaisesRegex(OSError, "Python cannot speak to the proxy"):
            self.stands()
        self.assertEqual(self.asked, [])

    def test_one_that_is_connected_already_is_left_as_it_is(self):
        self.trusts(self.authority)
        there = self.make()
        there.connect()
        self.assertIs(self.stands(lambda: there), there)
        self.assertEqual(len(self.proxy.told), 1)


class HavingWindowsAsk(Case):
    """`curl` of Windows is had to connect, which has Windows check the certificate. A Python that
    does what `does` says is started in its place, or `fails` is raised."""

    def setUp(self):
        super().setUp()
        self.calls, self.does, self.fails, self.now = [], "", None, float(
            math.ceil(time.monotonic()))
        before, start = dict(os.environ), subprocess.Popen
        root = self.tmp / "Windows"
        (root / "System32").mkdir(parents=True)
        self.curl = root / "System32" / "curl.exe"
        self.curl.write_bytes(b"")
        os.environ["SystemRoot"] = str(root)

        def popen(command, creationflags=0, env=None, **more):
            self.calls.append((command, creationflags, env))
            if self.fails:
                raise self.fails
            self.process = start([sys.executable, "-c", self.does], env=before, **more)
            return self.process

        self.enterContext(mock.patch.object(network.subprocess, "Popen", popen))
        self.enterContext(mock.patch.dict(network._asked, clear=True))

    def asks(self, address="github.com", system="win32", seconds=7, **more):
        with mock.patch.object(network.sys, "platform", system):
            return network.have_windows_ask(address, seconds, **more)

    def test_it_is_the_one_of_windows_and_asks_for_nothing_but_the_connection(self):
        self.assertTrue(self.asks())
        [(command, flags, variables)] = self.calls
        self.assertEqual(command, [str(self.curl), "--silent", "--head", "--max-time", "7",
                                   "https://github.com/"])
        self.assertEqual(flags, 0x08000000, "no window opens for it")
        self.assertNotIn("HTTPS_PROXY", variables)
        self.assertEqual(variables["NO_PROXY"], "*", "where Python goes straight, so does it")
        self.assertEqual(self.process.returncode, 0, "it is waited for")

    def test_it_takes_the_proxy_that_the_settings_of_windows_name(self):
        """It knows the variables alone."""
        with mock.patch("urllib.request.getproxies", lambda: {"https": "http://192.0.2.20:3128"}), \
                mock.patch("urllib.request.proxy_bypass", lambda host: False):
            self.asks()
        self.assertEqual(self.calls[0][2]["HTTPS_PROXY"], "http://192.0.2.20:3128")
        self.assertNotIn("NO_PROXY", self.calls[0][2])

    def test_a_server_can_stand_at_another_port_and_past_the_proxy(self):
        os.environ.update(HTTPS_PROXY="http://192.0.2.20:3128", NO_PROXY="tower.example.com")
        self.asks("tower.example.com:8443")
        self.asks("files.example.com", straight=True)
        self.assertEqual([call[0][-1] for call in self.calls],
                         ["https://tower.example.com:8443/", "https://files.example.com/"])
        self.assertEqual([call[2]["NO_PROXY"] for call in self.calls], ["*", "*"])

    def test_one_that_does_not_start_holds_nothing_up(self):
        self.fails = FileNotFoundError(2, "not there")
        self.assertTrue(self.asks())

    def test_one_that_does_not_end_is_ended_with_the_time_or_with_whoever_waits_for_it(self):
        self.does, began = "import time; time.sleep(60)", time.monotonic()
        for more in ({"seconds": 60, "over": lambda: True}, {"seconds": 0.25}):
            with self.subTest(more):
                network._asked.clear()
                self.assertTrue(self.asks(**more))
                self.assertIsNotNone(self.process.returncode)
        self.assertLess(time.monotonic() - began, 30)

    def test_a_server_is_asked_once_in_ten_minutes(self):
        """However often somebody tries in which the certificate is refused for good."""
        clock = types.SimpleNamespace(monotonic=lambda: self.now, sleep=time.sleep)
        with mock.patch.object(network, "time", clock):
            self.assertEqual([self.asks(), self.asks()], [True, False])
            self.assertTrue(self.asks("api.github.com"), "another one is asked all the same")
            self.now += 599.875
            self.assertFalse(self.asks())
            self.now += 0.125
            self.assertTrue(self.asks())
        self.assertEqual(len(self.calls), 3)

    def test_no_other_system_has_one(self):
        for system in ("linux", "darwin"):
            self.assertFalse(self.asks(system=system))
        self.assertEqual((self.calls, network._asked), ([], {}))


class Requests(Case):
    """Each https request that JobOS makes itself, with an authority of the older kind."""

    def setUp(self):
        super().setUp()
        # On a Windows that runs the tests, `curl` would ask for these as well.
        self.windows = self.enterContext(mock.patch.object(network, "have_windows_ask",
                                                           return_value=False))

    def test_the_look_of_each_day_goes_through_a_proxy_that_opens_connections(self):
        commit = "0123456789abcdef0123456789abcdef01234567"
        older = Authority(older=True)
        self.trusts(older)
        proxy = company.Proxy(self, self.tmp, older, answer=json.dumps([{
            "sha": commit, "commit": {"committer": {"date": "2026-12-30T10:00:00Z"}}}]).encode())
        os.environ["HTTPS_PROXY"] = proxy.address
        self.assertEqual(newer._newest(), (commit, 1798624800))
        self.assertEqual([line.rpartition(" ")[0] for line in proxy.told],
                         ["CONNECT api.github.com:443"])
        self.assertEqual(proxy.asked, [f"api.github.com GET {newer.NEWEST} HTTP/1.1"])
        self.trusts(Authority(older=True))
        self.assertIsNone(newer._newest(), "an authority that nobody knows")

    def test_a_look_without_a_proxy_and_a_paired_server_have_the_same_context(self):
        made = mock.Mock(side_effect=ConnectionRefusedError("nobody"))
        with mock.patch.object(newer.http.client, "HTTPSConnection", made), \
                mock.patch.object(network, "context", return_value="the context"):
            self.assertIsNone(newer._newest())
            with self.assertRaises(Unreachable):
                Api("https://tower.example.com").health()
            Api("http://192.0.2.10:9").close()
        self.assertEqual([call.kwargs["context"] for call in made.call_args_list],
                         ["the context"] * 2)
        self.assertEqual([call.args[0] for call in made.call_args_list],
                         ["api.github.com", "tower.example.com"])


class Client:
    """In the place of the client of the package `httpx2`, as far as it is needed here."""

    def __init__(self, *, verify=None, event_hooks=None, follow_redirects=False, timeout=5.0):
        self.verify, self.closed = verify or sys.modules["httpx2"].create_ssl_context(), False
        self.event_hooks, self.follow_redirects = event_hooks or {}, follow_redirects
        self.timeout = timeout

    def close(self):
        self.closed = True


Client.__module__ = "httpx2"


class ForModels(Case):
    """The package that fetches the models, as a stand-in that makes its client as the package
    does."""

    def setUp(self):
        super().setUp()
        self.asks = {"request": [print]}
        self.httpx2, self.hub = types.ModuleType("httpx2"), types.ModuleType("huggingface_hub")
        self.httpx2.Client = Client
        self.httpx2.create_ssl_context = lambda: ssl.create_default_context()
        self.hub.get_session, self.hub.set_client_factory = self.session, self.takes
        self.takes(self.own)
        self.enterContext(mock.patch.dict(sys.modules, {
            "httpx2": self.httpx2, "huggingface_hub": self.hub}))

    def own(self):
        return self.httpx2.Client(event_hooks=self.asks, follow_redirects=True, timeout=None)

    def takes(self, factory):
        self.factory, self.client = factory, None

    def session(self):
        self.client = self.client or self.factory()
        return self.client

    def test_it_trusts_the_authorities_that_jobos_trusts(self):
        older = Authority(older=True)
        self.trusts(older)
        shown = older.signs("tower.example.com")
        self.assertIn("Missing", self.refused(shown, context=self.session().verify),
                      "else its own client would do")
        network.for_models()
        self.shakes(shown, context=self.session().verify)
        self.assertIn("ostname mismatch", self.refused(shown, "elsewhere.example.com",
                                                       self.session().verify))
        self.assertIn("expired", self.refused(older.signs("tower.example.com", -3 * DAY, -DAY),
                                              context=self.session().verify))
        self.assertRegex(self.refused(Authority(older=True).signs("tower.example.com"),
                                      context=self.session().verify),
                         "issuer certificate|signature failure|self.signed")

    def test_its_client_keeps_what_the_package_has_set(self):
        for times in (1, 2):
            with self.subTest(times=times):
                network.for_models()
                client = self.session()
                self.assertEqual((client.event_hooks, client.follow_redirects, client.timeout),
                                 (self.asks, True, None))
                self.assertFalse(client.closed)

    def test_the_package_gets_a_new_client_whenever_it_asks_for_one(self):
        """It closes the one that it has and asks for another, as after an error of the network."""
        network.for_models()
        self.assertIsNot(self.factory(), self.factory())

    def test_where_that_cannot_be_the_package_keeps_its_own_client(self):
        class Older(Client):
            def __init__(self, *, event_hooks=None, follow_redirects=False, timeout=5.0):
                super().__init__(event_hooks=event_hooks, follow_redirects=follow_redirects,
                                 timeout=timeout)

        Older.__module__ = "httpx2"
        for name, broken in (("no package", {"huggingface_hub": None}),
                             ("an older package", {"huggingface_hub": types.ModuleType("older")}),
                             ("no client library", {"httpx2": types.ModuleType("other")})):
            with self.subTest(name), mock.patch.dict(sys.modules, broken):
                network.for_models()
                self.assertEqual(self.factory, self.own)
        self.takes(self.own)
        with mock.patch.object(self.httpx2, "Client", Older):
            network.for_models()
            self.assertEqual(self.factory, self.own, "a client that takes no context")
            self.assertIsNone(self.session().timeout)


class ForUv(Case):
    def test_each_system_has_the_words_that_its_uv_needs(self):
        self.assertEqual(network.for_uv("linux"), {
            "UV_TLS_CA_STORE": "system,bundled", "UV_SYSTEM_CERTS": "true",
            "UV_NATIVE_TLS": "true"})
        self.assertEqual(network.for_uv("darwin"),
                         {"UV_SYSTEM_CERTS": "true", "UV_NATIVE_TLS": "true"})
        self.assertEqual(network.for_uv("win32"), {"UV_SYSTEM_CERTS": "true"})

    def test_what_the_person_has_said_to_uv_stays(self):
        for name, value in (("UV_TLS_CA_STORE", "bundled"), ("UV_SYSTEM_CERTS", "false"),
                            ("UV_NATIVE_TLS", "0")):
            for system in ("linux", "darwin", "win32"):
                with self.subTest(name, system=system), \
                        mock.patch.dict(os.environ, {name: value}):
                    self.assertEqual(network.for_uv(system), {})
        os.environ["UV_SYSTEM_CERTS"] = ""          # which is none to uv
        self.assertIn("UV_SYSTEM_CERTS", network.for_uv("linux"))


if __name__ == "__main__":
    unittest.main()
