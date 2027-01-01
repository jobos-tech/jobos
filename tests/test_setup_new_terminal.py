"""What `jobos setup` says where the terminal finds no `jobos` by its name, as in the one in which
the install line has just brought uv: the commands that it names work in a new terminal. It says so
once, in front of the first command for afterward, or behind the last words of a setup that ends
early.

The computer is the one of `tests/test_setup.py`, with the agents of `tests/test_setup_agents.py`.
"""

import contextlib
import io
import os
import tempfile
import unittest
from unittest import mock

from jobos import cli, hermes, setup
from jobos.server.store import StoreError
from tests import test_setup_agents

FINDS = setup._finds        # unreplaced: whether a program is found by its name
SAID = "This terminal does not find `jobos` by its name yet: type these commands in a new one.\n"
WITH_UV = ("This terminal does not find `jobos` by its name yet: run `uv tool update-shell`, and "
           "type these commands in a new one.\n")


class AtTheEnd(test_setup_agents.Case):
    """A first run that goes through. Hermes Agent is not installed on the way."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(setup.Setup, "hermes_installed", lambda flow: False)
        patch.start()
        self.addCleanup(patch.stop)

    def finds(self, *names):
        patch = mock.patch.object(setup, "_finds", lambda name: name in names)
        patch.start()
        self.addCleanup(patch.stop)

    def test_it_stands_once_in_front_of_the_first_command_for_afterward(self):
        self.finds()
        self.has("cursor")
        out, _ = self.setup(None)
        self.assertIn(f"\n{SAID}To let Cursor (Grok Build) look into the recordings later: "
                      "jobos connect acme-ltd cursor\n", out)
        self.assertEqual(out.count("does not find"), 1, out)

    def test_it_stands_there_too_where_no_agent_is_on_the_computer(self):
        self.finds()
        out = self.at_the_step()
        self.assertTrue(out.startswith(f"{SAID}Once Hermes Agent is installed on this computer"),
                        out)
        self.assertEqual(out.count("does not find"), 1, out)

    def test_it_stands_in_front_of_whichever_comes_first(self):
        self.finds()
        with mock.patch.object(hermes, "program", lambda: ["hermes"]):
            self.assertIn(f"{SAID}To give a Hermes agent the recordings later: ",
                          self.at_the_step(None))
        with mock.patch.object(setup.Setup, "hermes_installed", lambda flow: True), \
                mock.patch.object(setup.Setup, "hermes_signed_in", lambda flow: False):
            self.assertIn(f"{SAID}To sign it in to your plan later: jobos hermes sign-in\n",
                          self.at_the_step(None))
        self.has("cursor")
        self.assertIn(f"\n{SAID}To have a Hermes agent also write the record ",
                      self.at_the_step("Yes."))

    def test_it_stands_above_the_last_list_where_no_command_came_before_that(self):
        """As where every agent of the computer got the recordings."""
        self.finds()
        with mock.patch.object(setup.Setup, "agent", lambda flow, local: None):
            out, _ = self.setup()
        self.assertIn(f"\n{SAID}What you may need afterward:\n", out)
        self.assertEqual(out.count("does not find"), 1, out)

    def test_where_uv_is_found_its_command_comes_first(self):
        """A new terminal finds none of uv's tools before their directory is on its PATH."""
        self.finds("uv")
        out, _ = self.setup()
        self.assertIn(WITH_UV, out)
        self.assertNotIn(SAID, out)

    def test_where_the_name_is_found_nothing_is_said(self):
        for names in (("jobos",), ("jobos", "uv")):
            with self.subTest(names=names):
                self.finds(*names)
                self.assertNotIn("does not find", self.at_the_step())
        out, _ = self.setup()
        self.assertNotIn("does not find", out)


class WhereItEndsEarly(unittest.TestCase):
    """The commands that go on with a setup are typed next, in the same terminal."""

    def ends(self, run, finds=()):
        """What a setup prints whose steps are these."""
        self.out = out = io.StringIO()
        with mock.patch.object(setup.Setup, "run", run), \
                mock.patch.object(setup, "_finds", lambda name: name in finds), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = setup._run(cli.build_parser().parse_args(["setup"]))
        return code, out.getvalue()

    def test_after_a_ctrl_c_it_stands_behind_the_command_to_run_it_again(self):
        def left(flow):
            raise KeyboardInterrupt

        code, out = self.ends(left)
        self.assertEqual(code, 1)
        self.assertTrue(out.endswith(f"and `jobos setup` can be run again.\n{SAID}"), out)
        self.assertNotIn("does not find", self.ends(left, finds=("jobos",))[1])

    def test_after_a_step_that_failed(self):
        code, out = self.ends(lambda flow: print("jobos: `jobos setup` tries again.") or 1)
        self.assertEqual((code, out), (1, f"jobos: `jobos setup` tries again.\n{SAID}"))

    def test_not_behind_what_names_no_command(self):
        def refused(flow):
            raise StoreError("unreadable", "the server's records: disk I/O error")

        def fails(flow):
            raise OSError(28, "No space left on device")

        self.assertEqual(self.ends(refused), (1, "jobos: the server's records: disk I/O error\n"))
        with self.assertRaises(OSError):
            self.ends(fails)
        self.assertEqual(self.out.getvalue(), "")

    def test_it_is_not_said_a_second_time(self):
        code, out = self.ends(lambda flow: flow.later("jobos client status") or 0)
        self.assertEqual((code, out), (0, f"{SAID}jobos client status\n"))


class TheLook(unittest.TestCase):
    def test_a_name_is_looked_for_on_the_path_of_this_terminal(self):
        there = tempfile.TemporaryDirectory()
        self.addCleanup(there.cleanup)
        with mock.patch.dict(os.environ, {"PATH": there.name}):
            self.assertFalse(FINDS("jobos"))
            name = os.path.join(there.name, "jobos.cmd" if os.name == "nt" else "jobos")
            with open(name, "w", encoding="utf-8") as file:
                file.write("")
            os.chmod(name, 0o755)
            self.assertTrue(FINDS("jobos"))
            self.assertFalse(FINDS("uv"))


if __name__ == "__main__":
    unittest.main()
