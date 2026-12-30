"""What JobOS trusts, and what it tells uv to trust (`jobos.network`)."""

import json
import os
import ssl
import tempfile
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


class Context(Case):
    """Two ends that speak TLS with each other in memory."""

    def shakes(self, certificate, name="tower.example.com", context=None):
        """The handshake of a client that asks for `name` with a server that shows `certificate`.
        Raises what the client raises."""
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


class Requests(Case):
    """Each https request that JobOS makes itself, with an authority of the older kind."""

    def test_the_look_of_each_day_goes_through_a_proxy_that_opens_connections(self):
        commit = "0123456789abcdef0123456789abcdef01234567"
        older = Authority(older=True)
        self.trusts(older)
        proxy = company.Proxy(self, self.tmp, older, answer=json.dumps([{
            "sha": commit, "commit": {"committer": {"date": "2026-12-30T10:00:00Z"}}}]).encode())
        os.environ["HTTPS_PROXY"] = proxy.address
        self.assertEqual(newer._newest(), (commit, 1798624800))
        self.assertEqual(proxy.told, ["CONNECT api.github.com:443 HTTP/1.1"
                                      if "HTTP/1.1" in proxy.told[0] else
                                      "CONNECT api.github.com:443 HTTP/1.0"])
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
