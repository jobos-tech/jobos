"""What `jobos server invite` says after a pairing line whose address only the server's
own computer reaches.

A server listens on its own computer unless its settings say otherwise, and the line then
names a loopback address. Run on another computer, that line asks the other computer
itself. One sentence after the line says so and names the two settings and their file. An
address that the person wrote, with `--url` or as `url` in the settings, is theirs to
know, and nothing follows it.
"""

import contextlib
import io
import ipaddress
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, paths
from jobos.server import run

CODE = re.compile(r"[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}")

LOOPBACK = ipaddress.ip_network("127.0.0.0/8")
BESIDE = (str(LOOPBACK.network_address - 1), str(LOOPBACK.broadcast_address + 1))
"""The last address below the loopback net and the first one above it."""


class Invited(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())
        self.settings = self.dirs.config / "server.json"
        self.assertEqual(self.run_command("server", "job", "add", "acme")[0], 0)

    def run_command(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(words))
        return code, out.getvalue(), err.getvalue()

    def invited(self, settings=None, *words):
        """What `jobos server invite acme` prints beside these settings, as its lines with
        the pairing code read as the word CODE. It ends well and complains of nothing."""
        if settings is None:
            self.settings.unlink(missing_ok=True)
        else:
            self.settings.write_text(json.dumps(settings), encoding="utf-8")
        code, out, err = self.run_command("server", "invite", "acme", *words)
        self.assertEqual((code, err), (0, ""))
        return CODE.sub("CODE", out).splitlines()

    def line(self, address):
        """The lines that the command has always printed, for this address."""
        return ["On the computer that records for acme, within 15 minutes, run:", "",
                f"    jobos client join {address} CODE"]

    def sentence(self):
        return ["", "This address reaches the server from this computer only: another computer "
                    "needs the server to listen on an address that it can reach, which `listen` "
                    f"and `url` in the settings file {self.settings} set."]

    def test_a_server_without_settings_gets_the_sentence_after_its_line(self):
        self.assertEqual(self.invited(), self.line("http://127.0.0.1:8760") + self.sentence())
        self.assertEqual(self.invited({}), self.line("http://127.0.0.1:8760") + self.sentence())

    def test_every_address_to_listen_on_that_only_this_computer_reaches_gets_it(self):
        for listen in ("127.0.0.1:9000", "127.0.0.2:9000", "127.255.255.254:9000",
                       "localhost:9000", "LocalHost:9000"):
            with self.subTest(listen=listen):
                self.assertEqual(self.invited({"listen": listen}),
                                 self.line(f"http://{listen}") + self.sentence())

    def test_an_address_that_other_computers_reach_gets_the_line_alone(self):
        for listen in ("192.0.2.10:9000", "tower:9000", "localhost.example.com:9000",
                       *(f"{address}:9000" for address in BESIDE)):
            with self.subTest(listen=listen):
                self.assertEqual(self.invited({"listen": listen}), self.line(f"http://{listen}"))

    def test_a_server_on_every_address_is_named_by_its_computer_and_gets_the_line_alone(self):
        with mock.patch("jobos.server.run.socket.gethostname", return_value="tower"):
            self.assertEqual(self.invited({"listen": "0.0.0.0:9000"}),
                             self.line("http://tower:9000"))

    def test_an_address_that_the_person_gave_is_their_own_and_gets_the_line_alone(self):
        for address in ("http://127.0.0.1:8760", "http://localhost:8760", "http://[::1]:8760",
                        "http://192.0.2.10:8760"):
            with self.subTest(address=address, how="--url"):
                self.assertEqual(self.invited(None, "--url", address), self.line(address))
            with self.subTest(address=address, how="url"):
                self.assertEqual(self.invited({"url": address + "/", "listen": "127.0.0.1:1"}),
                                 self.line(address))

    def test_an_empty_address_in_the_settings_is_none_and_the_sentence_follows(self):
        self.assertEqual(self.invited({"url": ""}),
                         self.line("http://127.0.0.1:8760") + self.sentence())

    def test_the_sentence_follows_an_address_that_was_made_without_a_setting_left_out(self):
        """An address in the settings that is no text is left out, which the command says
        on its standard error, and the line is the one of a server without it."""
        self.settings.write_text(json.dumps({"url": 5}), encoding="utf-8")
        code, out, err = self.run_command("server", "invite", "acme")
        self.assertEqual(code, 0)
        self.assertEqual(CODE.sub("CODE", out).splitlines(),
                         self.line("http://127.0.0.1:8760") + self.sentence())
        self.assertEqual(len(err.splitlines()), 1, err)

    def test_as_json_the_command_prints_what_it_printed_before(self):
        for words in ((), ("--url", "http://127.0.0.1:8760")):
            with self.subTest(words=words):
                code, out, err = self.run_command("server", "invite", "acme", "--json", *words)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(len(out.splitlines()), 1, out)
                shown = json.loads(out)
                self.assertEqual(sorted(shown), ["code", "command", "job", "url"])
                self.assertEqual(shown["command"],
                                 f"jobos client join http://127.0.0.1:8760 {shown['code']}")


class Reached(unittest.TestCase):
    """Which addresses lead to the computer they are used on and to no other."""

    def test_the_loopback_addresses_and_the_name_of_this_computer_do(self):
        for address in ("http://127.0.0.1:8760", "http://127.0.0.1", "http://127.9.8.7:1",
                        "http://127.255.255.255:8760", "http://localhost:8760",
                        "http://LOCALHOST:8760", "https://localhost", "http://[::1]:8760",
                        "http://[0:0:0:0:0:0:0:1]:8760", "http://127.0.0.1:8760/"):
            with self.subTest(address=address):
                self.assertIs(run.reaches_only_this_computer(address), True)

    def test_every_other_address_and_what_is_no_address_do_not(self):
        for address in ("http://192.0.2.10:8760", "http://0.0.0.0:8760",
                        *(f"http://{address}:8760" for address in BESIDE),
                        "http://tower:8760", "http://localhost.example.com:8760",
                        "http://notlocalhost:8760", "http://[::2]:8760",
                        "http://[2001:db8::1]:8760", "https://jobos.example.com",
                        "http://127.0.0.1.example.com:8760", "127.0.0.1:8760", "localhost",
                        "http://[::1:8760", "http://[tower]:8760", "http://", ""):
            with self.subTest(address=address):
                self.assertIs(run.reaches_only_this_computer(address), False)


if __name__ == "__main__":
    unittest.main()
