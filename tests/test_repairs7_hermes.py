"""`jobos hermes install` beside a settings file that the server refuses to start with."""

import json
import unittest

from jobos.server import run
from tests import test_hermes_install as their
from tests.test_repairs6_settings import READ, REFUSED, WENT_ON


class Agents(their.Install):
    """The computer of `tests/test_hermes_install.py`, with its stand-in for `hermes`. The
    tests of that module are run there and not here a second time."""

    def setUp(self):
        super().setUp()
        self.settings = self.dirs.config / "server.json"

    def write(self, wrote):
        """Write the settings file: these bytes, or these settings."""
        if not isinstance(wrote, bytes):
            wrote = json.dumps(wrote).encode("utf-8")
        self.settings.write_bytes(wrote)

    def install(self, *words):
        """`jobos hermes install acme`: what it did, and what it wrote to its standard error.
        What it did is its status, what it printed, what it asked Hermes, and the plugin's
        settings as it left them. The agent has nothing of JobOS in its settings before."""
        for name in ("calls.json", "set.json", "enabled.json"):
            (self.root / name).unlink(missing_ok=True)
        code, out, err = self.run_command("hermes", "install", "acme", *words)
        return (code, out, self.calls(), self.set_to()), err


for _name in dir(their.Install):
    if _name.startswith("test_"):
        setattr(Agents, _name, None)


class BesideTheServersSettings(Agents):
    def test_it_says_once_that_it_went_on_without_what_the_server_refuses(self):
        """And does and prints what it does beside a file that lacks what was left out."""
        for wrong, wrote in REFUSED.items():
            with self.subTest(wrong):
                self.write(wrote)
                with self.assertRaises(ValueError) as refused:
                    run.checked_settings(self.dirs)
                left = run.settings(self.dirs)
                did, said = self.install("--evening", "18:30")
                self.assertEqual(said, f"jobos: {refused.exception}{WENT_ON}")
                self.assertEqual(did[0], 0)
                self.write(left)
                self.assertEqual(self.install("--evening", "18:30"), (did, ""))

    def test_the_port_is_that_of_a_setting_of_its_kind_beside_one_that_was_left_out(self):
        self.write({"url": 5, "listen": "192.0.2.10:9000"})
        (_, _, _, given), said = self.install()
        self.assertEqual(given["server"], "http://127.0.0.1:9000")
        self.assertIn(" holds 5 as the setting url, ", said)
        self.write({"listen": 9000})
        (_, _, _, given), said = self.install()
        self.assertEqual(given["server"], "http://127.0.0.1:8760")
        self.assertIn(" holds 9000 as the setting listen, ", said)

    def test_it_says_nothing_where_the_server_refuses_nothing(self):
        for right, wrote in READ.items():
            with self.subTest(right):
                self.write(wrote)
                self.assertEqual(self.install()[1], "")
        self.settings.unlink()
        self.assertEqual(self.install()[1], "")

    def test_an_address_that_names_no_port_ends_it_as_before(self):
        """That is text, so it is of its kind, and nothing was left out."""
        self.write({"listen": "nowhere"})
        with self.assertRaises(ValueError) as unusable:
            run.parse_listen("nowhere")
        code, out, err = self.run_command("hermes", "install", "acme")
        self.assertEqual((code, out, err), (1, "", f"jobos: {unusable.exception}\n"))
        self.assertFalse((self.root / "calls.json").exists(), "Hermes was asked for something")


if __name__ == "__main__":
    unittest.main()
