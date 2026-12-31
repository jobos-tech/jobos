"""`jobos server autopilot`: what a person sets, hands over and is told in a terminal
(`jobos.server.autopilot_cli`). The command opens the records beside the server, as it does on a
person's computer."""

import contextlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli
from jobos.server import autopilot_cli, run
from jobos.server.store import Store
from tests.autopilot_case import INSTRUCTIONS, AutopilotCase


class CommandCase(AutopilotCase):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.root / "home")}),
                      mock.patch.object(run, "store_path", lambda dirs: self.root / "server.db"),
                      mock.patch.object(autopilot_cli, "Store",
                                        lambda path: Store(path, clock=self.clock))):
            patch.start()
            self.addCleanup(patch.stop)

    def command(self, *words, stdin=b""):
        """Run `jobos server autopilot`. Its status, what it printed, and what it printed as an
        error."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.stdin", io.TextIOWrapper(io.BytesIO(stdin))), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                status = cli.main(["server", "autopilot", *map(str, words)])
            except SystemExit as ended:
                status = ended.code
        return status, out.getvalue(), err.getvalue()

    def says(self, *words, **more):
        """What the command prints where nothing goes wrong."""
        status, out, err = self.command(*words, **more)
        self.assertEqual((status, err), (0, ""))
        return out

    def fails(self, *words, status=1, **more):
        """What the command prints as an error, where it changes nothing."""
        before = self.kept(), self.rows(), self.settings()
        found, out, err = self.command(*words, **more)
        self.assertEqual((found, out), (status, ""))
        self.assertEqual((self.kept(), self.rows(), self.settings()), before)
        return err

    def settings(self):
        return [self.autopilot.settings(job) for job in ("acme", "globex")]


class Setting(CommandCase):
    def test_without_anything_it_says_how_it_stands(self):
        self.assertEqual(self.says("globex"), """\
The autopilot of globex is off.

Instructions: none. `jobos server autopilot globex --instructions TEXT` sets them.
Folder: none. `jobos server autopilot globex --folder PATH` sets it.

With both, `jobos server autopilot globex on` switches it on: your own Hermes agent then works \
the tasks that you hand to it, in chats of its own and with all of its tools.
""")
        self.assertEqual(self.says("acme"), f"""\
The autopilot of acme is on. Your agent works the tasks that you hand to it.

Instructions:
        {INSTRUCTIONS}
Folder: {self.folder}
""")
        self.assertEqual(self.settings()[1], {"on": False, "instructions": "", "folder": ""})

    def test_it_is_switched_on_with_instructions_and_a_folder(self):
        said = self.says("globex", "on", "--instructions", "Notes only.", "--folder", self.folder)
        self.assertEqual(said, f"""\
Set for globex: the instructions, the folder.
The autopilot of globex is on. Your agent works the tasks that you hand to it, with all of its \
tools, in {self.folder}. Whoever can open your page of JobOS can give your agent work now.
""")
        self.assertEqual(self.settings()[1],
                         {"on": True, "instructions": "Notes only.", "folder": str(self.folder)})
        self.assertEqual(self.says("globex", "on"), "The autopilot of globex is on already.\n")

    def test_the_options_stand_before_the_word_or_behind_it(self):
        self.says("globex", "--folder", self.folder, "--instructions", "Notes only.", "on")
        self.assertTrue(self.autopilot.is_on("globex"))
        self.says("globex", "--folder", self.root, "off", "--instructions", "Nothing.")
        self.assertEqual(self.settings()[1],
                         {"on": False, "instructions": "Nothing.", "folder": str(self.root)})

    def test_one_can_be_set_without_the_switch(self):
        self.assertEqual(self.says("globex", "--instructions", "Notes only."),
                         "Set for globex: the instructions.\n")
        self.assertFalse(self.autopilot.is_on("globex"))
        self.assertEqual(self.says("globex", "--instructions", "Notes only."),
                         "Nothing to change for globex: it is all set so.\n")

    def test_what_is_missing_is_said_with_what_sets_it(self):
        self.assertEqual(self.fails("globex", "on"), """\
jobos: The autopilot of globex has no instructions yet. They say how far your agent goes without \
you, and `jobos server autopilot globex --instructions TEXT` sets them.
""")
        self.assertEqual(self.fails("globex", "on", "--instructions", "Notes only."), """\
jobos: The autopilot of globex has no folder that is there. Your agent works in it, and `jobos \
server autopilot globex --folder PATH` sets it.
""")
        self.assertIn("There is no folder", self.fails("globex", "--folder", self.root / "none"))
        self.assertIn("may have 1,500 characters, and there are 1,501",
                      self.fails("globex", "--instructions", "x" * 1501))
        self.assertIn("no job called initech", self.fails("initech"))
        self.assertIn("not allowed with", self.fails(
            "globex", "--instructions", "a", "--instructions-file", "b", status=2))

    def test_the_instructions_can_be_a_file_or_the_standard_input(self):
        file = self.root / "far.txt"
        file.write_bytes("\ufeffNotes only.\r\nNothing for Ada.\r\n".encode())
        self.says("globex", "--instructions-file", file)
        self.assertEqual(self.settings()[1]["instructions"], "Notes only.\nNothing for Ada.")
        self.says("globex", "--instructions-file", "-", stdin=b"Ask first.\n")
        self.assertEqual(self.settings()[1]["instructions"], "Ask first.")
        file.write_bytes(b"\xff\xfe\xfa")
        self.assertIn("is not UTF-8 text", self.fails("globex", "--instructions-file", file))
        self.assertIn("cannot be read",
                      self.fails("globex", "--instructions-file", self.root / "none.txt"))

    def test_a_folder_is_kept_whole_wherever_the_command_is_run(self):
        was = Path.cwd()
        self.addCleanup(os.chdir, was)
        os.chdir(self.root)
        self.says("globex", "--folder", "work")
        os.chdir(was)
        self.assertEqual(Path(self.settings()[1]["folder"]).resolve(), self.folder.resolve())

    def test_switched_off_the_running_turns_go_on_and_no_other_begins(self):
        for _ in range(5):
            self.hand()
        ran = self.agent.begin()
        self.assertEqual(self.says("acme", "off"), """\
The autopilot of acme is off. No task is given to your agent any more. The 3 that it is at go on \
to their end, and the 2 that wait begin when it is on again.
""")
        self.assertEqual(self.says("acme", "off"), "The autopilot of acme is off already.\n")
        self.agent.end(ran[0])
        self.assertEqual(self.agent.begin(), [])
        self.agent.end(ran[1])
        self.says("acme", "on")
        self.assertIn(" The one that it is at goes on to its end, and the 2 that wait begin when "
                      "it is on again.", self.says("acme", "off"))

    def test_it_is_for_a_program_as_well(self):
        told = json.loads(self.says("acme", "--json"))
        self.assertEqual((told["on"], told["instructions"], told["folder"], told["needs"]),
                         (True, INSTRUCTIONS, str(self.folder), []))
        self.assertIn("sets nothing", self.fails("acme", "--json", "--instructions", "Nothing."))

    def test_every_change_of_it_is_on_record(self):
        self.says("globex", "on", "--instructions", "Notes only.", "--folder", self.folder)
        self.says("globex", "on")
        self.says("globex", "off")
        self.assertEqual([(line["way"], line["what"], line["name"])
                          for line in self.store.changes.listed("globex")
                          if "autopilot" in line["name"]], [
            ("command", "setting_set", "the autopilot to off"),
            ("command", "setting_set", "the autopilot to on"),
            ("command", "setting_set", "the folder of the autopilot"),
            ("command", "setting_set", "the instructions of the autopilot")])
        self.assertEqual(self.logged("globex"), [("on", None), ("off", None)])


if __name__ == "__main__":
    unittest.main()
