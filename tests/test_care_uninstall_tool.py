"""`jobos uninstall` to its end: the tool goes last, any step can fail, and what a person reads."""

import contextlib
import json
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from jobos import about, app_control, autostart, files, hermes, paths, uninstall
from jobos.client import cli as client_cli
from jobos.client import deletions, leaving, pairing
from jobos.client import run as client_run
from jobos.client.api import TOLD, Api, Unreachable
from jobos.client.reader import browser
from jobos.client.reader import run as reader_run
from jobos.client.recorder import macos, macos_sign
from jobos.server import running
from tests.care_uninstall_support import (
    POWERSHELLS, PYTHON, T0, Computer, RunKeys, in_powershell, listing)
from tests.test_autostart import RUN

BECOMES, PROCESSES = uninstall._become, uninstall._processes
BUT_THE_TOOL = "JobOS is removed from this computer, but for its tool, which uv removes now."
BY_HAND = "JobOS is removed from this computer, but for its tool, which the last line removes."
THE_TOOL_STAYS = "JobOS is removed from this computer, but for its tool, which stays."
SHARED = "This JobOS is removed from this computer. What it shares with another one stays."
NOT_WHOLLY = "JobOS is not wholly removed from this computer."
MCP = ("An AI agent to which you gave `jobos mcp` yourself keeps the entry for it in its own "
       "settings. Without the tool the entry starts nothing. Take it out there.")


class Ends(Computer):
    def setUp(self):
        super().setUp()
        for change in (mock.patch.object(uninstall, "GONE_SECONDS", 0),
                       mock.patch.object(Api, "leave", return_value=TOLD)):
            self.enterContext(change)

    def ends(self, *words, status=0):
        """Run the removal to its end. Returns the summary, line by line."""
        ended, out, err = self.uninstall("--yes", *words)
        self.assertEqual((ended, err), (status, ""), out)
        lines = out.splitlines()
        return lines[next(at for at, line in enumerate(lines) if line in (
            BUT_THE_TOOL, BY_HAND, THE_TOOL_STAYS, SHARED, NOT_WHOLLY)):]

    def leaves_a_log(self):
        """Something goes with a yes then, also where an earlier run has removed all else."""
        self.put(self.dirs.state / "server.log", 700)

    def group(self, lines, heading):
        """The sentences below one heading of the summary."""
        found = lines[lines.index(heading) + 1:] if heading in lines else []
        end = next((at for at, line in enumerate(found) if not line.startswith("  ")), len(found))
        return [line[2:] for line in found[:end]]

    def another_home(self):
        elsewhere = paths.dirs({"JOBOS_HOME": str(self.tmp / "another")})
        return [uninstall.Process(11, 1, "server", elsewhere)]


class Last(Ends):
    """Each condition under which the tool goes."""

    GOES = [["tool", "uninstall", "jobos"]]

    def test_it_goes_once_everything_else_is_gone_and_said(self):
        self.server_is_here()
        self.entry("server")
        self.agent()
        self.here = self.dirs.state         # which goes, and uv runs in none that is gone
        seen = []

        def becomes(command, gone):
            seen.append((command, gone, os.path.samefile(os.getcwd(), self.home),
                         self.dirs.state.exists(), self.entry_is_there(),
                         hermes.known_agents(self.dirs), sys.stdout.getvalue().splitlines()[-2:]))

        with mock.patch.object(uninstall, "_become", becomes):
            lines = self.ends("--delete-data")
        self.assertEqual(seen, [([*self.a_program("uv"), "tool", "uninstall", "jobos"],
                                 uninstall.GONE, True, False, False, [],
                                 [MCP, "The last step is uv's, which removes the tool now. If it "
                                       "breaks off, the `jobos` command may no longer start. "
                                       f"`{self.uvs_line}` then removes what is left of the tool."
                                  ])])
        self.assertEqual(lines[0], BUT_THE_TOOL)
        self.assertFalse(self.dirs.data.exists() or self.dirs.config.exists())

    def entry_is_there(self):
        return autostart._way("server").exists()

    def test_it_goes_where_only_a_server_only_a_client_or_nothing_was_set_up(self):
        for sets_up in (self.server_is_here, self.paired, lambda: None):
            with self.subTest(sets_up=sets_up):
                sets_up()
                self.became.clear()
                self.assertEqual(self.ends("--delete-data")[0], BUT_THE_TOOL)
                self.assertEqual(self.became, self.GOES)
                self.assertEqual([path for path in self.home.rglob("*") if path.is_file()], [])

    def stays(self, *words, title, said, group="Kept:", status=0):
        lines = self.ends(*words, status=status)
        self.assertEqual(self.became, [])
        self.assertEqual((lines[0], self.group(lines, group)[-1]), (title, said))
        self.assertNotIn(MCP, lines)
        self.assertNotIn("The last step is uv's", "\n".join(lines))

    def test_it_stays_when_the_person_says_so(self):
        self.server_is_here()
        self.stays("--keep-tool", title=THE_TOOL_STAYS,
                   said=f"The tool stays, as `--keep-tool` says. `{self.uvs_line}` removes it.")

    def test_it_stays_where_uv_would_not_remove_it(self):
        self.server_is_here()
        (self.prefix / "uv-receipt.toml").unlink()
        self.stays(title=THE_TOOL_STAYS, said=f"JobOS runs from {self.prefix}, which is no tool of "
                                            "uv's. It is left as it is.")
        self.receipt()
        self.programs = set()
        self.leaves_a_log()
        self.stays(title=THE_TOOL_STAYS, said="uv keeps JobOS as a tool, and `uv` was not found. "
                                              "It is left as it is. Once uv is there again, "
                                              "`uv tool uninstall jobos` removes it.")

    def test_it_stays_for_another_home_with_an_entry(self):
        self.server_is_here()
        with self.copy(self.tmp / "another"):
            unit = self.entry("client").unit
        self.stays(title=SHARED, said=f"The tool stays for the JobOS in {self.tmp / 'another'} "
                                      f"(the systemd user unit {unit}).")

    def test_it_stays_for_another_home_that_runs_or_that_nobody_can_rule_out(self):
        for listed, whom in (
                (self.another_home(), f"the JobOS in {self.tmp / 'another'} (its server runs)"),
                (None, "another JobOS of this account, should there be one: this system did not "
                       "say which programs run")):
            with self.subTest(listed=listed):
                self.listed = listed
                self.server_is_here(["desk"] if listed is None else [])
                self.stays("--delete-data", title=SHARED,
                           said=f"The tool stays for {whom}.")

    def server_is_here(self, computers=()):
        with contextlib.suppress(FileNotFoundError):
            files.remove(self.dirs.data / "server.db")
        return super().server_is_here(computers)

    def test_it_stays_for_another_home_that_appears_while_the_command_is_at_work(self):
        self.server_is_here()
        removes = uninstall._remove_files

        def appears(*arguments):
            self.assertEqual(self.listed, [])
            self.listed = self.another_home()
            return removes(*arguments)

        with mock.patch.object(uninstall, "_remove_files", appears):
            self.stays(title=SHARED, said=(
                f"The tool stays for the JobOS in {self.tmp / 'another'} (its server runs)."))

    def test_no_line_removes_a_tool_that_another_home_uses(self):
        """Whatever keeps it here."""
        self.listed = self.another_home()
        self.agent()
        damaged = self.dirs.config / "agents.json"
        for words, status, prepares, said in (
                (["--keep-tool"], 0, lambda: None, "The tool stays, as `--keep-tool` says."),
                ([], 1, lambda: (files.write_atomic(autostart._way("server").path, "[Service]\n"),
                                 self.entry("client")),
                 "The tool stays, so that `jobos uninstall` can go on once what is named here is "
                 "put right."),
                ([], 0, lambda: (files.remove(autostart._way("server").path),
                                 files.write_atomic(damaged, "{")),
                 "The tool stays, because it could not be told whether every Hermes agent that has "
                 "JobOS's plugin was found, and `jobos uninstall` looks for them again.")):
            with self.subTest(said):
                paths.prepare(self.dirs)
                prepares()
                self.leaves_a_log()
                lines = self.ends(*words, status=status)
                self.assertIn(f"  {said}", lines)
                self.assertNotIn(self.uvs_line, "\n".join(lines))

    def test_what_a_leaving_took_is_said_where_the_files_stay(self):
        """Something can start the recorder again, so nothing else of its files goes."""
        self.paired()
        self.recording()
        self.recording("a")
        paths.prepare(self.dirs)
        self.put(self.dirs.state / "recorder.log", 60)
        ring_ = pairing.ring_dir(self.dirs)
        [one, _] = sorted(path.name for path in ring_.glob("*.mkv"))
        files.write_json(self.dirs.state / "uploaded.json", {one: {}})
        noted = (self.dirs.state / "paired").stat().st_size
        three = uninstall._and(map(str, uninstall._three(self.dirs)))
        ended = []
        with mock.patch.object(uninstall, "_stop", lambda *_: ended.append("client") or []), \
                mock.patch.object(uninstall, "_runs", lambda role, *_: (
                    role == "client" and not ended)), \
                mock.patch.object(uninstall, "_at_login", lambda role, *_: (
                    "", ("Mine starts it.",) if role in ended else ())), \
                mock.patch.object(client_run, "delivered", return_value={one}), \
                mock.patch.object(client_run, "deliver_the_rest"):
            lines = self.ends("--delete-data", status=1)
        size = uninstall.describe.size
        self.assertEqual(self.group(lines, "Removed:"), [
            "The recorder has ended.", "This computer no longer records for Acme Ltd.",
            f"The logs and working files: 1 of 4 are removed from {self.dirs.state}, "
            f"{size(noted)}.",
            f"The recordings: 1 of 2 are removed from {self.dirs.data}, {size(2000)}."])
        self.assertIn(f"JobOS's directories stay, with everything else that is in them: {three}.",
                      self.group(lines, "Kept:"))

    def test_directories_of_which_nothing_went_stay_as_they_are(self):
        self.server_is_here()
        self.entry("client")
        files.write_atomic(autostart._way("server").path, "[Service]\n")
        lines = self.ends(status=1)
        [entry] = self.group(lines, "Removed:")
        self.assertTrue(entry.startswith("Nothing starts the recorder at login any more: "), entry)
        self.assertIn(f"JobOS's directories stay as they are: "
                      f"{uninstall._and(map(str, uninstall._three(self.dirs)))}.",
                      self.group(lines, "Kept:"))

    def test_another_home_is_named_in_the_first_line_whatever_keeps_the_tool(self):
        self.listed = self.another_home()
        self.server_is_here()
        self.assertEqual(self.ends("--keep-tool")[0], SHARED)

    def test_it_stays_where_nobody_can_tell_which_agents_have_the_plugin(self):
        """With a yes to everything the damaged list stays as well: the next run would else find
        nothing amiss and remove the tool, with which the plugin is taken out of an agent."""
        self.agent()
        path, said, typed = hermes.agents_file(self.dirs), *(
            "The tool stays, because it could not be told whether every Hermes agent that has "
            f"JobOS's plugin was found, and `{line}` looks for them again. `{self.uvs_line}` "
            "removes it." for line in ("jobos uninstall", "jobos uninstall --delete-data"))
        path.write_text("{", encoding="utf-8")
        for number in range(2):
            with self.subTest(number=number):
                kept = self.group(self.ends("--delete-data"), "Kept:")
                self.assertEqual(kept[0], (
                    f"JobOS's list of agents stays in {path}, because it cannot be used (it does "
                    "not hold a list of agents) and can name an agent that has the plugin. Once it "
                    "is put right or deleted, `jobos uninstall --delete-data` goes on."))
                self.assertEqual(kept[-1], typed)
                self.assertEqual([one.name for one in self.dirs.config.iterdir()], [path.name])
        path.unlink()
        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "config path"}):
            self.server_is_here()
            self.stays("--delete-data", title=THE_TOOL_STAYS, said=typed)
            status, out, _ = self.uninstall("--yes")
            self.assertIn("JobOS is not set up on this computer: ", out)
            self.assertNotIn("The installed tool can be removed", out)
            self.assertEqual((status, out.splitlines()[-1], self.became), (0, said, []))
            self.assertNotIn(said[:said.index(", and")], self.uninstall("--yes", "--keep-tool")[1])
        self.ends()
        self.assertEqual(self.became, self.GOES)

    def test_it_stays_as_long_as_something_else_is_left(self):
        self.agent()
        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "cron remove"}):
            self.stays(title=NOT_WHOLLY, group="Could not be removed:", status=1,
                       said="The tool stays, so that `jobos uninstall` can go on once what is "
                            f"named here is put right. `{self.uvs_line}` removes it without that.")
        self.ends()
        self.assertEqual(self.became, self.GOES)

    def test_an_error_that_no_step_expects_ends_with_the_summary_and_keeps_the_tool(self):
        self.server_is_here()
        self.entry("server")
        with mock.patch.object(uninstall, "_leave_agents", side_effect=PermissionError(
                13, "Permission denied", "/x/y")):
            lines = self.ends("--delete-data", status=1)
        self.assertEqual((lines[0], self.became), (NOT_WHOLLY, []))
        self.assertEqual(len(self.group(lines, "Removed:")), 1)
        self.assertEqual(self.group(lines, "Could not be removed:"), [
            "The command could not go on: /x/y cannot be used: Permission denied. Run again, "
            "`jobos uninstall --delete-data` removes what is still there."])
        self.assertTrue((self.dirs.data / "server.db").exists())

    def test_a_uv_that_cannot_be_started_is_said(self):
        self.server_is_here()
        with mock.patch.object(uninstall, "_become", side_effect=PermissionError(
                13, "Permission denied")):
            status, out, err = self.uninstall("--yes")
        self.assertEqual((status, err), (1, (
            f"jobos: {sys.executable} could not be started: Permission denied. `{self.uvs_line}` "
            "removes the tool.\n")))
        self.assertFalse(self.dirs.state.exists())

    def test_the_process_goes_on_as_uv_when_all_that_was_said_is_out(self):
        order, out = [], mock.Mock()
        out.flush.side_effect = lambda: order.append("said")
        with mock.patch.object(uninstall.sys, "stdout", out), mock.patch.object(
                uninstall.sys, "stderr", out), mock.patch.object(
                uninstall.os, "execve", lambda *words: order.append(words)):
            for shell in (sys.executable, "/there/is/none"):
                with mock.patch.object(uninstall, "SHELL", shell):
                    BECOMES([sys.executable, "tool", "uninstall", "jobos"])
        words = [sys.executable, "tool", "uninstall", "jobos"]
        path, given, _ = order[2]
        self.assertEqual((order[:2], path, given[0], given[-5:]),
                         (["said", "said"], sys.executable, sys.executable, ["jobos", *words]))
        self.assertEqual(order[3:], ["said", "said", (sys.executable, words, os.environ)])

    @unittest.skipUnless(os.path.exists("/bin/sh"), "there is no shell that could say it")
    def test_the_last_word_is_not_uvs(self):
        """The summary is out of sight by then in a window of ordinary height. Where uv ends badly
        its own words are the last, with its status."""
        for status, more in ((0, f"{uninstall.GONE}\n"), (2, "")):
            with self.subTest(status):
                uv = self.put(self.tmp / "a b" / "uv")
                uv.write_text(f"#!/bin/sh\necho \"uv: $*\"\nexit {status}\n", encoding="utf-8")
                uv.chmod(0o755)
                ended = subprocess.run([sys.executable, "-c", (
                    "import sys; from jobos import uninstall; print('the summary'); "
                    "uninstall._become(sys.argv[1:])"), str(uv), "tool", "uninstall", "jobos"],
                    capture_output=True, encoding="utf-8", cwd=Path(__file__).parent.parent)
                self.assertEqual((ended.returncode, ended.stdout, ended.stderr), (
                    status, f"the summary\nuv: tool uninstall jobos\n{more}", ""))
        uv.unlink()
        ended = subprocess.run([sys.executable, "-c", (
            "import sys; from jobos import uninstall\n"
            "try: uninstall._become(sys.argv[1:])\n"
            "except OSError: print('the person gets the line for it')"), str(uv)],
            capture_output=True, encoding="utf-8", cwd=Path(__file__).parent.parent)
        self.assertEqual((ended.returncode, ended.stdout, ended.stderr),
                         (0, "the person gets the line for it\n", ""))

    def test_the_line_names_the_uv_that_was_found(self):
        for system, uv, line in (
                ("linux", "/x/y/bin/uv", "/x/y/bin/uv tool uninstall jobos"),
                ("darwin", "/x y/uv", "'/x y/uv' tool uninstall jobos"),
                ("win32", r"C:\it's\uv.exe", r"& 'C:\it''s\uv.exe' tool uninstall jobos")):
            with self.subTest(system=system), \
                    mock.patch.object(autostart, "_system", lambda: system):
                self.assertEqual(uninstall._uninstall(uninstall.Tool(self.prefix, (uv,))), line)
                self.assertEqual(uninstall._uninstall(uninstall.Tool(self.prefix)),
                                 "uv tool uninstall jobos")

    def test_the_uv_that_was_found_for_the_plan_is_the_one_that_is_asked_and_run(self):
        """Another one can be the first on the `PATH` a moment later."""
        self.server_is_here()
        look, found = uninstall.look, self.a_program

        def looks(*given):
            plan = look(*given)
            self.enterContext(mock.patch.object(uninstall, "program", lambda name: (
                ["/another/uv"] if name == "uv" else found(name))))
            return plan

        with mock.patch.object(uninstall, "look", looks), \
                mock.patch.object(uninstall, "_become") as becomes:
            lines = self.ends()
        becomes.assert_called_once_with([*found("uv"), "tool", "uninstall", "jobos"],
                                        uninstall.GONE)
        self.assertNotIn("another", str(lines))
        self.assertIn(f"  uv keeps its tools in {self.tmp / 'tools'}, ", "\n".join(lines))

    def test_a_tool_that_uv_does_not_find_any_more_at_the_end_is_left(self):
        """It is asked once more before the last step."""
        self.server_is_here()
        does = uninstall._do

        def asks(*words, **start):
            home = Path.cwd().samefile(self.home)
            return str(self.home / "tools") if words[1:] == ("tool", "dir") and home else does(
                *words, **start)

        with mock.patch.object(uninstall, "_do", asks):
            lines = self.ends(status=1)
        self.assertEqual((lines[0], self.became), (NOT_WHOLLY, []))
        self.assertEqual(self.group(lines, "Could not be removed:"), [
            f"JobOS runs from {self.prefix}, and uv keeps its tools in {self.home / 'tools'}. It "
            "is left as it is."])

    @unittest.skipUnless(os.name == "posix", "a script stands for uv")
    def test_a_tool_that_was_to_go_and_stays_is_told_of_with_the_cause(self):
        """uv was there for the plan, and something became of it before it was the tool's turn. The
        line that removes the tool is given where uv would do it, and with uv there again a further
        run ends as the plan had said."""
        script, removes = "#!/bin/sh\n{}\n", uninstall._remove_files
        works = script.format(f'exec {shlex.join([PYTHON, str(self.script), "uv"])} "$@"')
        found, line = self.a_program, f"{shlex.quote(str(self.uv))} tool uninstall jobos"
        self.enterContext(mock.patch.object(uninstall, "program", lambda name: (
            [str(self.uv)] if name == "uv" else found(name))))
        keeps, left = "uv keeps JobOS as a tool, and ", " It is left as it is."
        then = f"{left} Once uv works again, `{line}` removes it."
        for change, said in (
                (self.uv.unlink, f"{keeps}`uv` was not found.{left} Once uv is there again, "
                                 f"`{line}` removes it."),
                (lambda: self.uv.chmod(0o644), f"{keeps}`uv tool dir` failed: {self.uv} cannot be "
                                               f"used: Permission denied.{then}"),
                (lambda: self.uv.write_text(script.format("echo no >&2; exit 2")),
                 f"{keeps}`uv tool dir` failed: no.{then}"),
                (lambda: self.uv.write_text(script.format("")), f"JobOS runs from {self.prefix}, "
                 f"and uv keeps its tools in a place that it did not name.{left}")):
            def happens(*arguments, change=change):
                removes(*arguments)
                change()

            with self.subTest(said):
                self.server_is_here()
                self.uv.write_text(works)
                self.uv.chmod(0o755)
                with mock.patch.object(uninstall, "_remove_files", happens):
                    lines = self.ends("--delete-data", status=1)
                self.assertEqual((lines[0], self.became), (NOT_WHOLLY, []))
                self.assertEqual(self.group(lines, "Could not be removed:"), [said])
                self.uv.write_text(works)
                self.uv.chmod(0o755)
                self.ends()
                self.assertEqual(self.became, self.GOES)
                self.became.clear()

    def test_a_tool_that_was_not_to_go_is_no_fault_whatever_became_of_uv(self):
        self.server_is_here()
        removes = uninstall._remove_files

        def happens(*arguments):
            removes(*arguments)
            os.environ["FAKE_REFUSES"] = "uv tool dir"

        with mock.patch.object(uninstall, "_remove_files", happens), \
                mock.patch.dict(os.environ):
            lines = self.ends("--keep-tool")
        self.assertEqual((lines[0], self.became), (THE_TOOL_STAYS, []))
        self.assertTrue(self.group(lines, "Kept:")[-1].startswith(
            "uv keeps JobOS as a tool, and `uv tool dir` failed: "))

    def test_a_certificate_of_a_mac_goes_file_by_file_on_another_system(self):
        """As in a home that the two share. Nothing there deletes a keychain for JobOS."""
        self.server_is_here()
        made = self.put(self.dirs.config / macos_sign.DIRECTORY / macos_sign.KEYCHAIN, 30)
        with mock.patch.object(macos_sign, "remove") as asks:
            self.ends()
        asks.assert_not_called()
        self.assertFalse(made.parent.exists())

    def test_the_tool_of_a_home_that_is_in_its_environment_stays_with_everything_in_it(self):
        with self.copy(self.prefix / "home"):
            self.server_is_here()
            lines = self.ends()
            self.assertTrue((self.dirs.data / "server.db").exists())
        self.assertEqual((lines[0], self.became), (THE_TOOL_STAYS, []))
        self.assertNotIn("tool uninstall", "\n".join(lines))


class TwoTools(Ends):
    """uv keeps this JobOS in directories that a person chose, and another one in those that are
    usual for the account."""

    def setUp(self):
        super().setUp()
        self.usual = self.prefix
        self.put(self.usual / "bin" / "jobos")
        self.others = listing(self.usual)
        self.commands = self.tmp / "disk 2" / "its commands"
        self.prefix = self.tmp / "disk 2" / "tools" / "jobos"
        self.package = self.prefix / "lib" / "jobos"
        self.place = {"UV_TOOL_DIR": str(self.prefix.parent), "UV_TOOL_BIN_DIR": str(self.commands)}
        for change in (mock.patch.dict(os.environ), mock.patch.object(
                about, "_usual_place", lambda: str(self.usual.parent))):
            self.enterContext(change)
        for name in self.place:
            os.environ.pop(name, None)
        self.is_installed()

    def is_installed(self, *beside):
        """The receipt names the command's directory, which uv writes with slashes everywhere."""
        self.receipt(*beside)
        path = self.prefix / "uv-receipt.toml"
        path.write_text(path.read_text(encoding="utf-8").replace(
            "/home/you/.local/bin", self.commands.as_posix()), encoding="utf-8")
        self.enterContext(mock.patch.object(sys, "prefix", str(self.prefix)))

    def names(self, prefix):
        """How a line for the shell of Linux or macOS names the place of the tool in `prefix`."""
        return f"UV_TOOL_DIR={shlex.quote(str(prefix.parent))} "

    def test_uv_removes_the_one_that_runs_whatever_the_terminal_names(self):
        def goes_on(path, words, environment):
            subprocess.run([path, *words[1:]], env=environment, check=True, capture_output=True)

        self.server_is_here()
        for named in ({}, {"UV_TOOL_DIR": str(self.usual.parent), "UV_TOOL_BIN_DIR": "/x/bin"}):
            with self.subTest(named=named), mock.patch.dict(os.environ, named), \
                    mock.patch.object(uninstall, "_become", BECOMES), \
                    mock.patch.object(uninstall.os, "execve", goes_on):
                lines = self.ends()
                self.assertEqual((lines[0], self.prefix.exists()), (BUT_THE_TOOL, False))
                self.assertEqual(listing(self.usual), self.others)
                self.assertIn(f"  uv keeps its tools in {self.prefix.parent}, ", "\n".join(lines))
            self.is_installed()
            self.leaves_a_log()

    @unittest.skipUnless(os.name == "posix", "types a line in a shell of Linux or macOS")
    def test_a_line_removes_the_one_that_printed_it(self):
        self.server_is_here()
        line = (f"{self.names(self.prefix)}UV_TOOL_BIN_DIR={shlex.quote(str(self.commands))} "
                f"{self.uvs_line}")
        said = f"The tool stays, as `--keep-tool` says. `{line}` removes it."
        for named in ({}, {"UV_TOOL_DIR": str(self.usual.parent)}):
            with self.subTest(named=named), mock.patch.dict(os.environ, named):
                self.assertEqual(self.group(self.ends("--keep-tool"), "Kept:")[-1], said)
                subprocess.run(["/bin/sh", "-c", line], check=True, capture_output=True)
                self.assertFalse(self.prefix.exists())
                self.assertEqual(listing(self.usual), self.others)
            self.is_installed()
            self.leaves_a_log()

    def test_the_line_names_the_usual_place_only_to_a_terminal_that_names_another(self):
        tool = uninstall.Tool(self.usual, tuple(self.a_program("uv")))
        self.enterContext(mock.patch.object(sys, "prefix", str(self.usual)))
        self.assertEqual(uninstall._uninstall(tool), self.uvs_line)
        with mock.patch.dict(os.environ, {"UV_TOOL_DIR": str(self.prefix.parent)}):
            line = uninstall._uninstall(tool)
        self.assertTrue(line.startswith(self.names(self.usual)), line)
        self.assertTrue(line.endswith(f" {self.uvs_line}"), line)

    def test_a_jobos_beside_another_tool_there_is_left(self):
        """uv has no tool with the name `jobos` there."""
        self.server_is_here()
        self.prefix = self.prefix.with_name("another")
        self.package = self.prefix / "lib" / "jobos"
        self.is_installed("another")
        lines = self.ends()
        self.assertEqual((lines[0], self.became), (THE_TOOL_STAYS, []))
        self.assertEqual(self.group(lines, "Kept:")[-1], (
            f"JobOS runs from {self.prefix}, and uv keeps its tools in {self.prefix.parent}. It is "
            "left as it is."))

    def test_on_windows_each_directory_is_named_in_a_line_of_its_own(self):
        """As with `jobos update`: one line with both is longer than a terminal is wide."""
        self.server_is_here()
        registry, uv = RunKeys(), self.a_program("uv")
        typed = os.name == "posix"      # where a script can stand for uv, and its line be typed
        if typed:
            self.uv.write_text(f'#!/bin/sh\nexec {shlex.join(uv)} "$@"\n')
            uv = [str(self.uv)]
        for change in (mock.patch.object(autostart, "_system", lambda: "win32"),
                       mock.patch.object(autostart, "_winreg", lambda: registry),
                       mock.patch.object(uninstall, "program", lambda name: (
                           uv if name == "uv" else None))):
            self.enterContext(change)
        lines = self.ends()
        self.assertEqual((lines[0], self.became), (BY_HAND, []))
        self.assertTrue(lines[-4].endswith(f" in {self.prefix} running. Then run these three "
                                           "lines, one after the other in PowerShell:"), lines[-4])
        self.assertEqual(lines[-3:], [f"    $env:UV_TOOL_DIR = '{self.prefix.parent}'",
                                      f"    $env:UV_TOOL_BIN_DIR = '{self.commands}'",
                                      f"    & '{uv[0]}' tool uninstall jobos"])
        for powershell in POWERSHELLS if typed else ():
            in_powershell(powershell, "\n".join(lines[-3:]))
            self.assertFalse(self.prefix.exists())
            self.assertEqual(listing(self.usual), self.others)
            self.is_installed()
        self.leaves_a_log()
        self.assertTrue(self.group(self.ends("--keep-tool"), "Kept:")[-1].endswith(
            f" `{'; '.join(line.strip() for line in lines[-3:])}` removes it."))


class Home(Ends):
    @unittest.skipUnless(os.name == "posix", "ends a program with a signal")
    def test_a_home_that_is_named_from_this_directory_is_the_same_one_to_the_end(self):
        """The command goes into another directory before it removes anything."""
        with self.copy(self.tmp / "copy"):
            here = self.dirs
            recorder = self.recorder(minds=False)
            self.recording()
            self.put(here.state / "recorder.log")
            before = listing(here.state, here.config)
        with self.copy("copy"), mock.patch.object(client_cli, "STOP_SECONDS", 0.5):
            lines = self.ends("--delete-data", status=1)
        self.assertIsNone(recorder.poll())
        self.assertEqual(lines[0], NOT_WHOLLY)
        self.assertEqual(listing(here.state, here.config), before)
        self.assertEqual(len(uninstall.ring.list_segments(here.data / "ring")), 1)


class Words(Ends):
    """The summary."""

    def test_its_groups_stand_in_this_order(self):
        self.server_is_here()
        self.paired()
        self.agent()
        self.entry("client")
        self.put(self.dirs.state / "portal-token")
        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "cron remove"}):
            lines = self.ends(status=1)
        self.assertEqual([line for line in lines if not line.startswith("  ")], [
            NOT_WHOLLY, "Removed:", "Kept:", "Could not be removed:", "What the system keeps:",
            "What the server keeps of this computer:", "Not JobOS's, and left:"])

    def test_what_was_never_jobos_own_and_where_uv_keeps_what_is_its_own(self):
        self.server_is_here()
        self.assertEqual(self.group(self.ends(), "Not JobOS's, and left:"), [
            "uv, ffmpeg, Hermes.",
            f"uv keeps its tools in {self.tmp / 'tools'}, the Pythons that it has fetched in "
            f"{self.tmp / 'pythons'} and its downloads in {self.tmp / 'cache'}."])
        self.leaves_a_log()
        with mock.patch.dict(os.environ, {"FAKE_REFUSES": "uv cache"}):
            self.assertEqual(self.group(self.ends(), "Not JobOS's, and left:")[1],
                             f"uv keeps its tools in {self.tmp / 'tools'} and the Pythons that it "
                             f"has fetched in {self.tmp / 'pythons'}.")
        self.leaves_a_log()
        self.programs, self.hermes = set(), None
        self.assertEqual(self.group(self.ends(), "Not JobOS's, and left:"), [])

    def test_what_linux_keeps(self):
        self.entry("server")
        self.assertEqual(uninstall.look(self.dirs).system, ((
            "the journal of the server",
            "What the server printed is in the journal, for as long as the system keeps it: "
            "`journalctl --user -u jobos-server.service`."),))
        moved = self.tmp / "states"
        files.write_json(self.dirs.config / "recorder.json", {"state_dir": str(moved)})
        for directory in (self.dirs.state, moved):
            token = self.put(directory / "portal-token")
            self.leaves_a_log()
            with self.subTest(directory=directory):
                self.assertEqual(self.group(self.ends("--keep-tool"), "What the system keeps:")[-1],
                                 "The desktop has noted that JobOS may record the screen. Where "
                                 "its settings list such permissions, it is taken back there.")
                self.assertEqual(token.exists(), directory == moved, "a setting names that place")
        token.unlink()
        self.leaves_a_log()
        self.assertNotIn("What the system keeps:", self.ends("--keep-tool"), "there is no more")

    KEEPS = "What the server keeps of this computer:"

    def its_own_server(self):
        """This computer is paired with the server of this home. Returns the pairing."""
        [(desk, token)] = self.server_is_here(["desk"])
        return self.paired(client=desk.id, token=token)

    def test_what_a_server_on_this_computer_keeps_is_not_said_to_be_somebody_elses(self):
        """The summary names it as the recordings and the records."""
        for words in ("--delete-data", "--keep-tool"):
            with self.subTest(words=words):
                self.its_own_server()
                self.assertEqual(self.group(self.ends(words), self.KEEPS), [])
        for words in ("--keep-tool", "--delete-data"):
            self.paired()
            self.assertEqual(len(self.group(self.ends(words), self.KEEPS)), 1, "it is another's")

    def test_a_deletion_that_it_did_not_take_is_said_as_long_as_it_has_the_recordings(self):
        for words, count in (("--delete-data", 0), ("--keep-tool", 1)):
            with self.subTest(words=words):
                deletions.add(self.dirs, T0, T0 + 600, self.its_own_server())
                with mock.patch.object(Api, "delete", side_effect=Unreachable("away")):
                    said = self.group(self.ends(words), self.KEEPS)
                self.assertEqual(len(said), count, said)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_deletion_that_it_did_not_take_is_said_where_the_recordings_are_behind_a_link(self):
        deletions.add(self.dirs, T0, T0 + 600, self.its_own_server())
        os.rename(self.dirs.data, self.tmp / "disk")
        os.symlink(self.tmp / "disk", self.dirs.data)
        with mock.patch.object(Api, "delete", side_effect=Unreachable("away")):
            lines = self.ends("--delete-data")
        self.assertEqual(len(self.group(lines, self.KEEPS)), 1)
        self.assertTrue((self.tmp / "disk" / "server.db").exists())

    def test_a_picture_that_a_person_saved_is_named_where_there_was_a_server(self):
        said = ("A picture that was saved with `jobos server frame` is where the person who saved "
                "it had it written. JobOS keeps no list of them.")
        self.paired()
        self.assertNotIn(f"  {said}", self.ends())
        self.server_is_here()
        self.assertIn(said, self.group(self.ends("--delete-data"), "Kept:"))

    def test_a_second_run_finds_nothing_that_goes_and_fails_for_nothing(self):
        """What the person has kept is there, and the way to delete it is said. Nothing is asked."""
        self.server_is_here()
        self.paired()
        self.recording()
        self.agent()
        for role in uninstall.ROLES:
            self.entry(role)
        with mock.patch.object(uninstall, "_send"):
            first = self.ends("--keep-tool")
        self.assertEqual(len(self.group(first, "Removed:")), 8)
        before, changes = listing(self.home), self.changes()
        for words, there in ((["--yes"], None), ([], ["y", "y"]), ([], None)):
            status, out, err = self.uninstall("--keep-tool", *words, answers=there)
            self.assertEqual((status, err, self.asked), (0, "", []))
            self.assertEqual((listing(self.home), self.changes()), (before, changes))
            self.assertTrue(out.startswith("Nothing of JobOS runs on this computer or starts at "
                                           "login.\nKept, unless you say otherwise:\n"), out)
            self.assertEqual(out.splitlines()[-1], (
                "Nothing was removed. `jobos uninstall --keep-tool --delete-data` deletes the "
                "recordings, the records and the settings."))
        third = self.ends("--delete-data")
        self.assertEqual(third[0], BUT_THE_TOOL)
        self.assertEqual([path for path in self.home.rglob("*") if path.is_file()], [])
        _, out, _ = self.uninstall("--yes", "--keep-tool")
        self.assertTrue(out.startswith("JobOS is not set up on this computer: "))


class SpeechModels(Ends):
    """The model for the words of calls. It lies where the package that fetches it keeps its models,
    with those that other programs have fetched."""

    def setUp(self):
        super().setUp()
        self.hub = self.tmp / "models"
        self.enterContext(mock.patch.dict(os.environ, {"HF_HUB_CACHE": str(self.hub)}))

    def fetched(self, name, size=3_000_000):
        return self.put(self.hub / f"models--{name}" / "blobs" / "1", size).parent.parent

    def named(self, *options):
        """The directories that the summary names, each with the size of what is in it."""
        said = [line for line in self.group(self.ends(*options), "Not JobOS's, and left:")
                if "model" in line]
        begins, ends = "The speech model for the words of calls is in ", (
            ". Another program can use it too, so it stays. If none does, delete that directory.")
        self.assertTrue(all(line.startswith(begins) and line.endswith(ends) for line in said), said)
        return [tuple(line.removeprefix(begins).removesuffix(ends).rsplit(", ", 1))
                for line in said]

    def test_the_one_that_jobos_fetches_is_named_with_its_size_and_stays(self):
        """Also where the settings go in the same run."""
        self.server_is_here()
        place = self.fetched("Systran--faster-whisper-small")
        self.fetched("openai--another-one")
        for options in ((), ("--delete-data",)):
            self.assertEqual(self.named(*options), [(str(place), "3.0 MB")], options)
        self.assertTrue((place / "blobs" / "1").exists())

    def shared(self, place, number=0x42, size=4_000_000):
        """Have the package keep a large file of a model as its newer versions do: once for the
        whole cache, with a link to it in the directory of the model and one to that link."""
        name = f"{number:02x}{'0' * 62}"
        file = self.put(self.hub / "blobs" / name[:2] / name, size)
        self.put(file.with_name(f"{name}.refs"))
        own = place / "blobs" / f"of {number}"
        os.symlink(Path("..", "..", *file.parts[-3:]), own)
        (place / "snapshots" / name).mkdir(parents=True)
        for one in (own.name, "1"):     # the small file in the directory has a link as well
            os.symlink(Path("..", "..", "blobs", one), place / "snapshots" / name / one)
        return file

    def said(self):
        """What the summary says of the models."""
        return [line for line in self.group(self.ends(), "Not JobOS's, and left:")
                if "model" in line]

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_file_that_lies_beside_the_directory_is_named_and_counted_too(self):
        """Otherwise a person deletes the directory and keeps nearly all of it."""
        self.server_is_here()
        place = self.fetched("Systran--faster-whisper-small")
        first = self.shared(place)
        stays = "Another program can use it too, so it stays. If none does, delete that directory"
        self.assertEqual(self.said(), [
            f"The speech model for the words of calls is in {place}, and a part of it in {first}, "
            f"7.0 MB together. {stays} and that file."])
        other = self.shared(place, 0x7, 1_000_000)
        self.assertEqual(self.said(), [
            f"The speech model for the words of calls is in {place}, and parts of it in {other} "
            f"and {first}, 8.0 MB together. {stays} and those files."])
        self.assertTrue(first.exists() and other.exists())

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_the_cache_can_be_on_another_disk(self):
        """Its files are named where the person finds the cache, and not where that leads."""
        self.server_is_here()
        disk, self.hub = self.hub, self.tmp / "cache" / "hub"
        disk.mkdir()
        self.hub.parent.mkdir()
        os.symlink(disk, self.hub)
        with mock.patch.dict(os.environ, {"HF_HUB_CACHE": str(self.hub)}):
            place = self.fetched("Systran--faster-whisper-small")
            file = self.shared(place)
            [said] = self.said()
        self.assertIn(f" is in {place}, and a part of it in {file}, 7.0 MB together. ", said)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_what_a_link_leads_to_outside_of_the_cache_is_not_counted_and_not_named(self):
        """Nor is a file that is not there any more."""
        self.server_is_here()
        place = self.fetched("Systran--faster-whisper-small")
        for number, target in enumerate((self.put(self.tmp / "mine" / "model.bin", 5_000_000),
                                         self.hub / "blobs" / "42" / "gone")):
            os.symlink(target, place / "blobs" / f"to {number}")
        self.assertEqual(self.named(), [(str(place), "3.0 MB")])

    def test_the_one_that_the_settings_name_is_named_as_well(self):
        for name, folder in (("medium", "Systran--faster-whisper-medium"),
                             ("acme/for-calls", "acme--for-calls")):
            with self.subTest(name):
                self.server_is_here()
                files.write_json(self.dirs.config / "server.json", {"transcribe": {"model": name}})
                place = self.fetched(folder, 5_000_000)
                self.assertEqual(self.named(), [(str(place), "5.0 MB")])
                small = self.fetched("Systran--faster-whisper-small")
                self.assertEqual(self.named("--delete-data"),
                                 [(str(place), "5.0 MB"), (str(small), "3.0 MB")])
                shutil.rmtree(self.hub)

    def test_the_one_with_which_a_call_is_heard_while_it_goes_on_is_named_as_well(self):
        self.server_is_here()
        small = self.fetched("Systran--faster-whisper-small")
        base = self.fetched("Systran--faster-whisper-base", 1_000_000)
        self.assertEqual(self.named(), [(str(small), "3.0 MB"), (str(base), "1.0 MB")])
        files.write_json(self.dirs.config / "server.json",
                         {"transcribe": {"live_model": "acme/for-calls"}})
        own = self.fetched("acme--for-calls", 2_000_000)
        self.assertEqual(self.named(), [(str(small), "3.0 MB"), (str(own), "2.0 MB")])

    def test_where_the_settings_cannot_be_read_the_one_that_jobos_fetches_is_named(self):
        self.server_is_here()
        place = self.fetched("Systran--faster-whisper-small")
        refused = PermissionError(13, "Permission denied")
        with mock.patch.object(uninstall.server_run, "settings", side_effect=refused):
            self.assertEqual(self.named(), [(str(place), "3.0 MB")])

    def test_none_is_named_that_is_not_there_or_that_jobos_had_no_use_for(self):
        self.server_is_here()
        self.assertEqual(self.named(), [])
        (self.hub / "models--Systran--faster-whisper-small" / "refs").mkdir(parents=True)
        self.assertEqual(self.named("--delete-data"), [])
        self.fetched("Systran--faster-whisper-small")
        self.paired()
        self.assertEqual(self.named(), [], "this computer was recorded and had no server")


class AtLogin(Ends):
    """What can start a role of this home at login, and is not the entry that was made from here."""

    def setUp(self):
        super().setUp()
        self.enterContext(self.copy(self.tmp / "a home"))
        self.enterContext(mock.patch.object(client_run, "deliver_the_rest"))
        self.fill()

    def fill(self):
        self.server_is_here()
        self.paired()
        self.recording()
        self.mine = [self.neighbor(one) for one in uninstall._three(self.dirs)]

    def named(self, way, sentence, goes=False):
        """The plan and the summary say it, nothing of the three directories goes and the second
        question is not asked. `goes` is whether another entry for the role does. Returns the
        summary."""
        before = listing(*uninstall._three(self.dirs))
        with mock.patch.object(uninstall, "_send"):
            status, out, err = self.uninstall(answers=["y", "y"])
        self.assertEqual((status, err, len(self.asked)), (1, "", 1))
        plan, _, lines = out.partition(NOT_WHOLLY)
        until = (f"{sentence} Until then everything that the {uninstall._NOUN[way.role]} uses "
                 f"stays. `{uninstall._jobos('uninstall')}` then goes on with it.")
        there = uninstall._and(map(str, uninstall._three(self.dirs)))
        self.assertIn(f"\n{until}\nSo JobOS's directories stay for now, with everything but the "
                      f"pairing in them: {there}.\n", plan)
        for absent in ("Kept, unless", "logs and working files", "JobOS itself, the tool"):
            self.assertNotIn(absent, plan)
        at_login = f"what starts the {uninstall._NOUN[way.role]} at login"
        self.assertEqual((f"  {at_login}\n" in plan, f"Removing {at_login}.\n" in plan),
                         (goes, goes))
        lines = lines.splitlines()
        self.assertEqual(self.group(lines, "Could not be removed:")[0], until)
        after = listing(*uninstall._three(self.dirs))
        self.assertEqual({Path(path).name for path in before.keys() - after.keys()},
                         {"client.json", "paired"}, "the pairing has ended")
        self.assertEqual((self.became, pairing.load(self.dirs)), ([], None))
        return lines

    @unittest.skipUnless(os.name == "posix", "makes a link, and runs a line in a shell")
    def test_an_entry_by_another_path_to_this_home_stays_and_holds_the_files(self):
        """It is named with the line that removes it, and once it is gone everything goes."""
        link = self.tmp / "another way"
        os.symlink(self.tmp / "a home", link)
        for role in uninstall.ROLES:
            with self.subTest(role):
                if not self.dirs.data.exists():
                    self.fill()
                self.became.clear()
                self.entry(role)
                with self.copy(link):
                    way = self.entry(role)
                lines = self.named(way, (
                    f"The systemd user unit {way.unit} starts the {uninstall._NOUN[role]} of this "
                    f"home too, which it names as {link}. `systemctl --user disable --now "
                    f"{way.unit}` and then `rm {shlex.quote(str(way.path))}` remove it."),
                    goes=True)
                own = autostart._way(role)
                self.assertFalse(own.exists())
                self.assertIn(f"The systemd user unit {own.unit} is removed. It started the "
                              f"{uninstall._NOUN[role]} at login.", self.group(lines, "Removed:"))
                subprocess.run(["/bin/sh", "-c", f"rm {shlex.quote(str(way.path))}"], check=True,
                               env={"PATH": "/usr/bin:/bin"})
                self.assertEqual(self.ends("--delete-data")[0], BUT_THE_TOOL)
                self.whole(*self.mine)

    def test_an_entry_under_this_homes_name_that_runs_something_else_is_left(self):
        way = autostart._way("server")
        said = (f"The systemd user unit {way.unit} does not run the server as JobOS has it run, so "
                "it can be yours and is left as it is. Remove it, or give it a name of its own.")
        for text in ("[Service]\nExecStart=/x/start the server\n", "[Service]\n", "",
                     way.text().replace(" server run", " client run"),
                     way.text().replace("-m jobos", "-m jobos.mine"), "ExecStart='no end\n"):
            with self.subTest(text):
                self.paired()
                files.write_atomic(way.path, text)
                before = len(self.changes())
                self.named(way, said)
                self.assertEqual(way.path.read_text(encoding="utf-8"), text)
                self.assertEqual(self.changes()[before:], [], "systemd is asked for nothing")

    def test_no_recording_goes_with_the_pairing_where_the_files_stay(self):
        """Also with `--delete-data`, and also none that the server has."""
        files.write_atomic(autostart._way("server").path, "[Service]\n")
        with mock.patch.object(client_run, "delivered", return_value={
                path.name for path in pairing.ring_dir(self.dirs).iterdir()}):
            self.ends("--delete-data", status=1)
        self.assertEqual(len(list(pairing.ring_dir(self.dirs).glob("*.mkv"))), 1)
        self.assertIsNone(pairing.load(self.dirs))

    @unittest.skipUnless(os.name == "posix", "makes a link")
    def test_a_link_in_the_place_of_the_entry_is_left(self):
        way = self.entry("server")
        away = self.tmp / "my units" / way.unit
        away.parent.mkdir()
        way.path.rename(away)
        os.symlink(away, way.path)
        self.named(way, f"The systemd user unit {way.unit} does not run the server as JobOS has "
                        "it run, so it can be yours and is left as it is. Remove it, or give it a "
                        "name of its own.")
        self.assertTrue(way.path.is_symlink() and away.exists())

    def test_an_entry_under_this_homes_name_for_another_home_is_that_ones(self):
        """It is left, and it holds nothing but what the two share."""
        way = self.entry("server")
        with self.copy(self.tmp / "another"):
            text = autostart._way("server").text()
        way.path.write_text(text, encoding="utf-8")
        lines = self.ends("--delete-data")
        self.assertEqual(lines[0], SHARED)
        self.assertEqual(way.path.read_text(encoding="utf-8"), text)
        self.assertIn(f"The tool stays for the JobOS in {self.tmp / 'another'} (the systemd user "
                      f"unit {way.unit}).", self.group(lines, "Kept:"))
        self.assertFalse(self.dirs.state.joinpath("server.log").exists())

    def test_the_last_recordings_are_delivered_and_the_readers_tab_is_closed_all_the_same(self):
        """The recorder has ended, whatever starts it at the next login."""
        way = autostart._way("client")
        files.write_atomic(way.path, "[Service]\nExecStart=/x/mine\n")
        reader_run.switch_on(self.dirs, ["You"])
        self.programs |= {"chrome-use"}
        with mock.patch.object(uninstall, "_send") as sends, \
                mock.patch.object(browser, "ChromeUse") as chrome:
            chrome.return_value.configure_mock(
                session="jobos-acme", directory=self.dirs.state / "reader" / "jobos-acme")
            lines = self.ends(status=1)
        self.assertEqual((len(sends.mock_calls), chrome.return_value.end.call_count), (1, 1))
        self.assertIn("The reader's tab in Chrome is closed, and what `chrome-use` ran for it has "
                      "ended.", self.group(lines, "Removed:"))


class Mac(Ends):
    SYSTEM = "darwin"
    TOOLS = ("launchctl",)

    def setUp(self):
        super().setUp()
        self.programs |= {"tccutil", "defaults", "chrome-use"}
        self.place = self.home / "Applications" / "JobOS.app"
        self.chrome = mock.Mock(session="jobos-acme",
                                directory=self.dirs.state / "reader" / "jobos-acme")
        for change in (
                mock.patch.object(macos, "app_dirs", lambda: (
                    self.home / "Applications", self.tmp / "Applications of the Mac")),
                mock.patch.object(macos, "allowed"),
                mock.patch.object(browser, "ChromeUse", return_value=self.chrome)):
            self.enterContext(change)
        self.agents_of = self.home / "Library" / "LaunchAgents"

    def everything(self):
        """A server, a paired recorder and its application, an agent and a reader that is on, with
        what starts both roles, all of it known to launchd."""
        self.app(self.place)
        self.server_is_here()
        self.paired()
        self.bookkeeping()
        self.put(self.dirs.state / "recorder.log", 60)
        self.agent()
        reader_run.switch_on(self.dirs, ["You"])
        for role in uninstall.ROLES:
            way = self.entry(role)
            self.tool("launchctl", "bootstrap", "gui/4242", str(way.path))
        self.beside = [self.neighbor(self.place), self.neighbor(self.agents_of / "x", "my.plist"),
                       *(self.neighbor(directory) for directory in (
                           self.dirs.config, self.dirs.data, self.dirs.state))]

    def there(self):
        """What is there of what `everything` has set up."""
        return {name for name, is_there in (
            ("config", self.dirs.config.exists()), ("data", self.dirs.data.exists()),
            ("state", self.dirs.state.exists()), ("application", self.place.exists()),
            ("plugin", (self.agents / "plugins" / "jobos").exists()),
            ("agents", bool(hermes.known_agents(self.dirs))),
            ("pairing", pairing.load(self.dirs) is not None),
            *((role, autostart._way(role).exists()) for role in uninstall.ROLES),
            ("tool", not self.became)) if is_there}

    def fails(self, *stays, named):
        """The removal with one step that fails: these things are still there, the summary names
        the step, and a second run, in which nothing fails, removes the rest."""
        lines = self.ends("--delete-data", status=1)
        self.assertEqual(self.there(), {*stays, "tool"})
        left = self.group(lines, "Could not be removed:")
        self.assertIn(named, left[0])
        self.assertEqual((lines[0], len(left)), (NOT_WHOLLY, 2), left)
        self.assertTrue(left[1].startswith(
            "The tool stays, so that `jobos uninstall --delete-data` can go on "))
        self.whole(*self.beside)

    def goes_on(self):
        self.assertEqual(self.ends("--delete-data")[0], BUT_THE_TOOL)
        self.assertEqual(self.there(), set())
        self.whole(*self.beside)

    def test_everything_goes_and_what_is_beside_it_stays(self):
        self.everything()
        self.assertEqual(self.there(), {
            "config", "data", "state", "application", "plugin", "agents", "pairing", "client",
            "server", "tool"})
        lines = self.ends("--delete-data")
        self.assertEqual((lines[0], self.there()), (BUT_THE_TOOL, set()))
        self.whole(*self.beside)
        self.chrome.end.assert_called_once_with()
        self.assertEqual(self.group(lines, "What the system keeps:"), [
            "System Settings can go on listing JobOS under Privacy & Security and, for what "
            "started at login, under General, Login Items. There a row is selected and removed "
            "with the minus sign. A recorder that was started in a terminal has recorded with the "
            "terminal's permissions, which are the terminal's and stay."])

    OWN = ("config", "data", "state")

    def test_a_computer_that_cannot_leave_keeps_its_files(self):
        self.everything()
        with mock.patch.object(leaving, "leave", side_effect=PermissionError(
                13, "Permission denied", "/x/client.json")):
            self.fails(*self.OWN, "pairing", named="This computer is still paired: /x/client.json ")
        self.goes_on()

    def test_a_recorder_whose_entry_stays_keeps_its_files_and_the_application(self):
        self.everything()
        self.tool("launchctl", "bootout", "gui/4242/tech.jobos.server")
        with mock.patch.dict(os.environ, {"FAKE_FAILS": "bootout"}):
            self.fails(*self.OWN, "client", "application",
                       named="What starts the recorder at login is still there: the launchd agent "
                             "tech.jobos.client. ")
        self.assertEqual(self.calls("tccutil", "defaults"), [])
        self.chrome.end.assert_called_once()
        self.goes_on()

    def test_an_agent_of_launchd_that_runs_something_else_is_left(self):
        """With it stays the application, by which the entry of the recorder starts it."""
        self.everything()
        way = autostart._way("client")
        entry = plistlib.loads(way.path.read_bytes())
        mine = plistlib.dumps({**entry, "ProgramArguments": ["/usr/local/bin/mine"]})
        way.path.write_bytes(mine)
        self.assertNotIn("the application JobOS.app", str(uninstall.look(self.dirs).removed))
        self.fails("client", "application", *self.OWN,
                   named="The launchd agent tech.jobos.client does not run the recorder as JobOS "
                         "has it run, so it can be yours and is left as it is. ")
        self.assertEqual(way.path.read_bytes(), mine)
        way.path.write_bytes(plistlib.dumps(entry))
        self.goes_on()

    def test_a_server_that_runs_on_keeps_its_files_and_not_the_application(self):
        self.everything()
        with mock.patch.object(running, "runs", return_value=True), \
                mock.patch.object(running, "stop", return_value=False):
            self.fails(*self.OWN, named="The server still runs. ")
        self.goes_on()

    def test_a_reader_whose_tab_stays_open_is_named_and_everything_else_goes(self):
        self.everything()
        self.chrome.end.side_effect = browser.BrowserError("not_connected", browser.CLOSED)
        for _ in range(2):      # the second run has no pairing any more that names the job
            self.fails("config", "state",
                       named="The reader's tab in Chrome, and what `chrome-use` runs for it: ")
        self.chrome.end.side_effect = None
        self.goes_on()

    def test_an_application_that_macos_does_not_forget_stays(self):
        self.everything()
        with mock.patch.dict(os.environ, {"FAKE_REFUSES": "tccutil"}):
            self.fails("application", named="stays, because macOS did not forget what it allowed ")
        self.goes_on()

    def test_an_agent_in_which_something_is_left_stays_on_the_list(self):
        self.everything()
        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "cron remove"}):
            self.fails("agents", "config", named="The daily job `jobos-evening` of the Hermes ")
        self.assertEqual(os.listdir(self.dirs.config), ["agents.json"])
        self.goes_on()

    def signed(self, refuses=False):
        """The certificate of this Mac, the home directory of `codesign`, in which macOS has made
        more than its list of keychains, a file that macOS keeps beside the keychain, and what a
        making left that was ended. In the place of `security` is what deletes the keychain, as
        macOS does, or `refuses`. Returns the files, and what is asked of it, each with whether the
        keychain was there."""
        place, asked = self.dirs.config / macos_sign.DIRECTORY, []
        library = f"{macos_sign.HOME}/Library"
        made = [self.put(place / name, 30) for name in (
            macos_sign.KEYCHAIN, macos_sign.PASSWORD, ".fl1A2B3C4D", ".new-ab_9xy01/key.pem",
            f"{library}/Preferences/com.apple.security.plist", f"{library}/Caches/0A1B/more.db")]

        def ask(*words, **_):
            asked.append([*words, made[0].exists()])
            if refuses:
                raise macos_sign.Unusable("`security` said: no.")
            made[0].unlink()
            return ""

        self.enterContext(mock.patch.object(macos_sign, "_ask", ask))
        return made, asked

    CERTIFICATE = "the certificate of the helper application and its key"

    def test_macos_deletes_the_keychain_of_the_certificate_and_the_settings_stay(self):
        """macOS takes it out of the account's list of keychains with that."""
        self.everything()
        made, asked = self.signed()
        _, out, _ = self.uninstall(answers=["y", "n"])
        self.assertIn(f"  {self.CERTIFICATE}, 180 bytes in {made[0].parent}\n", out)
        self.assertIn(f", {self.CERTIFICATE}", self.asked[0])
        self.assertEqual(asked, [["security", "delete-keychain", str(made[0]), True]])
        self.assertIn(f"  {uninstall._capital(self.CERTIFICATE)} are removed from "
                      f"{made[0].parent}, 180 bytes in 6 files.\n", out)
        self.assertFalse(made[0].parent.exists())
        self.assertIn("  The settings, ", out)
        self.assertNotIn("Could not be removed:", out)

    def test_it_goes_as_well_where_macos_does_not_delete_it(self):
        self.everything()
        made, asked = self.signed(refuses=True)
        self.goes_on()
        self.assertEqual((len(asked), made[0].parent.exists()), (1, False))

    def test_it_stays_with_the_other_files_of_a_recorder_that_can_start(self):
        self.everything()
        made, asked = self.signed()
        self.tool("launchctl", "bootout", "gui/4242/tech.jobos.server")
        with mock.patch.dict(os.environ, {"FAKE_FAILS": "bootout"}):
            self.fails(*self.OWN, "client", "application",
                       named="What starts the recorder at login is still there: ")
        self.assertEqual((asked, all(path.exists() for path in made)), ([], True))
        self.goes_on()
        self.assertEqual((len(asked), made[0].parent.exists()), (1, False))

    @unittest.skipUnless(os.name == "posix", "makes a link")
    def test_where_a_link_is_beside_it_nothing_of_the_directory_goes(self):
        """What removes the certificate removes the directory whole."""
        self.everything()
        made, asked = self.signed()
        mine = made[0].parent / "mine"
        os.symlink(self.home, mine)
        out = self.ends("--delete-data")
        self.assertEqual((asked, all(path.exists() for path in (*made, mine))), ([], True), out)
        self.assertTrue([line for line in out if str(mine) in line], out)

    def test_a_file_that_the_system_refuses_is_named_and_the_rest_goes(self):
        self.everything()
        remove, refused = files.remove, self.dirs.data / "ring" / "status.json"

        def refuses(path):
            if Path(path) == refused:
                raise PermissionError(13, "Permission denied", str(path))
            return remove(path)

        whole = uninstall._remove_whole

        def but_that(path, report):
            """The directory cannot go as a whole either."""
            if path == self.dirs.data and refused.exists():
                return False
            return whole(path, report)

        with mock.patch.object(files, "remove", refuses), \
                mock.patch.object(uninstall, "_remove_whole", but_that):
            self.fails("data", named=f"{refused} stays, because the system does not let it be ")
        self.goes_on()

    def test_the_agent_of_another_home_keeps_the_application_and_the_tool(self):
        self.everything()
        with self.copy(self.tmp / "another copy"):
            way = self.entry("server")
        self.neighbor(way.path, "tech.jobos.server.old.plist")
        lines = self.ends("--delete-data")
        self.assertEqual((lines[0], self.there()), (SHARED, {"application", "tool"}))
        self.assertTrue(way.exists())
        whom = f"the JobOS in {self.tmp / 'another copy'} (the launchd agent {way.label})"
        self.assertEqual(self.group(lines, "Kept:"), [
            f"The reader's tab in Chrome stays for {whom}.",
            f"{self.place} stays for {whom}, with what macOS allows it.",
            "A picture that was saved with `jobos server frame` is where the person who saved it "
            "had it written. JobOS keeps no list of them.",
            f"The tool stays for {whom}."])
        self.assertEqual(self.calls("tccutil", "defaults"), [])

    def test_what_the_compiler_of_the_application_keeps_is_named(self):
        """Every program that is built in Swift uses it. It can be more than all that JobOS and uv
        have brought."""
        self.programs.add("getconf")
        kept = self.put(self.tmp / "caches of the Mac/clang/ModuleCache/x.pcm", 2_000_000)
        said = (f"Apple's Swift compiler, which built the application, keeps modules in "
                f"{kept.parent.parent}, 2.0 MB. Every program that is built in Swift on this Mac "
                "uses them, so they stay.")
        heading = "Not JobOS's, and left:"
        self.everything()
        self.assertEqual(self.group(self.ends(), heading)[-1], said)
        self.assertTrue(kept.exists())
        self.assertNotIn(said, self.group(self.ends("--delete-data"), heading),
                         "no application is here that JobOS has built")
        shutil.rmtree(kept.parent.parent)
        self.app(self.place)
        self.assertNotIn("Swift", "\n".join(self.ends()))

    def test_what_macos_keeps_for_the_graphics_of_the_application_is_named(self):
        """It is macOS's own, in a directory that has the identifier of the application."""
        self.programs.add("getconf")
        kept = self.put(self.tmp / "caches of the Mac/tech.jobos.recorder/x.metallib", 248_000)
        heading = "Not JobOS's, and left:"
        self.everything()
        said = self.group(self.ends("--delete-data"), heading)
        self.assertEqual(said[-1], "macOS keeps a cache for the graphics of the application in "
                                   f"{kept.parent}, 248.0 KB. Nothing that was recorded is in it. "
                                   "If you want it gone, delete that directory.")
        self.assertNotIn("Swift", " ".join(said), "there are no modules")
        self.assertTrue(kept.exists())
        self.assertNotIn(str(kept.parent), "\n".join(self.ends("--delete-data")),
                         "no application is here that JobOS has built")

    def test_a_home_that_only_the_environment_names_is_told_and_nothing_else_of_it(self):
        """A server that was started with `JOBOS_HOME` in a terminal. An environment can have
        secrets in it."""
        self.everything()
        third, others = self.tmp / "a third", ("for-no-line", "a b=c", "/x/of the person")
        third.mkdir()
        self.programs.add("ps")
        self.enterContext(mock.patch.object(uninstall, "_processes", PROCESSES))
        self.enterContext(mock.patch.dict(os.environ, {
            "FAKE_LISTS": "  501     1 /x/python -P -m jobos server run\n",
            "FAKE_ENVIRONMENTS": json.dumps({"501": (
                f" KEY={others[0]} JOBOS_HOME={third} NOTE={others[1]} HOME={others[2]}")})}))
        _, out, err = self.uninstall(answers=["y", "n"])
        whom = f"the JobOS in {third} (its server runs)"
        self.assertIn(f"\nThis stays for {whom}:\n", out)
        self.assertIn(f"\n  The tool stays for {whom}.\n", out)
        self.assertNotIn("that has no `--home`", out)
        written = [path.read_bytes().decode("utf-8", "replace")
                   for path in self.tmp.rglob("*") if path.is_file()]
        for other in others:
            self.assertNotIn(other, "\n".join((out, err, *self.asked, *written)))

    def test_an_agents_file_that_cannot_be_read_counts_by_its_name(self):
        self.server_is_here()
        for held in (b"", plistlib.dumps({"Label": "x"}), plistlib.dumps(["x"])):
            with self.subTest(held=held):
                self.put(self.agents_of / "tech.jobos.client.0123abcd.plist").write_bytes(held)
                self.assertEqual(uninstall.look(self.dirs).sharing,
                                 "a JobOS whose home cannot be told (the launchd agent "
                                 "tech.jobos.client.0123abcd)")


class Windows(Ends):
    SYSTEM = "win32"
    TOOLS = ()

    def setUp(self):
        super().setUp()
        self.registry = RunKeys()
        for change in (mock.patch.object(autostart, "_winreg", lambda: self.registry),
                       mock.patch.object(autostart, "_detached")):
            self.enterContext(change)

    def test_the_values_go_and_the_line_that_removes_the_tool_is_left_to_the_person(self):
        self.server_is_here()
        for role in uninstall.ROLES:
            self.entry(role)
        self.registry.keys[RUN].update({"JobOS notes": "x.exe", "My JobOS server": "y.exe"})
        lines = self.ends()
        self.assertEqual(self.registry.keys, {
            RUN: {"JobOS notes": "x.exe", "My JobOS server": "y.exe"}})
        self.assertEqual(self.became, [], "this process runs from the tool's environment")
        self.assertEqual(lines[0], BY_HAND)
        self.assertEqual(lines[-3:], [
            MCP, "One thing is left to run, because Windows removes no program that is running. "
                 "Close each AI agent that has the tools of JobOS first: as long as it is open, it "
                 f"keeps a `python.exe` in {self.prefix} running. Then run:",
            f"    & '{sys.executable}' tool uninstall jobos"])
        self.assertNotIn("What the system keeps:", lines)

    def stand_for_the_command(self):
        """The two files that stand for `jobos.exe` where Windows judges programs."""
        found = [self.put(self.tmp / "bin" / name, 40) for name in app_control.COMMANDS]
        self.enterContext(mock.patch.object(
            app_control, "standing", lambda: [one for one in found if one.exists()]))
        return found

    def test_the_line_takes_the_files_along_that_stand_for_the_command(self):
        """uv knows nothing of them. Where uv fails they stay, because `jobos uninstall` is what
        names the line again."""
        self.server_is_here()
        found = self.stand_for_the_command()
        gone = "; ".join(["", f"if ($?) {{ Remove-Item -Force -LiteralPath '{found[0]}', "
                              f"'{found[1]}' }}"])
        lines = self.ends()
        self.assertEqual((lines[0], lines[-1]), (
            BY_HAND, f"    & '{sys.executable}' tool uninstall jobos{gone}"))
        self.assertTrue(lines[-2].endswith(" running. Then run:"), lines[-2])
        for powershell in POWERSHELLS:
            for status, stay in ((3, True), (0, False)):
                typed = lines[-1].replace(
                    "tool uninstall jobos", f"-c 'raise SystemExit({status})'", 1)
                with contextlib.suppress(AssertionError):
                    in_powershell(powershell, typed)
                self.assertEqual([one.exists() for one in found], [stay, stay], powershell)
            self.stand_for_the_command()

    def test_the_python_of_another_that_jobos_ran_on_is_named_and_stays(self):
        self.server_is_here()
        python = self.tmp / "Python313"
        said = (f"The Python in {python}, on which JobOS ran, stays, because other programs may "
                "use it. Where none does, remove it in the settings of Windows, among the "
                "installed apps.")
        self.enterContext(mock.patch.object(sys, "base_prefix", str(python)))
        self.assertEqual(self.group(self.ends(), "Not JobOS's, and left:")[-1], said)
        self.leaves_a_log()
        with mock.patch.object(sys, "base_prefix", str(self.tmp / "pythons" / "cpython-3.13")):
            self.assertNotIn("on which JobOS ran", "".join(self.ends()), "uv's are named by then")

    def test_what_windows_notes_of_an_entry_that_is_switched_off_goes_with_it(self):
        self.server_is_here()
        off, mine = b"\x03" + bytes(11), {"JobOS notes": b"\x02" + bytes(11)}
        self.registry.keys[autostart.APPROVED_KEY] = {self.entry("client").name: off, **mine}
        self.assertEqual(self.ends()[0], BY_HAND)
        self.assertEqual(self.registry.keys, {RUN: {}, autostart.APPROVED_KEY: mine})

    def test_no_line_removes_a_directory_and_what_is_kept_is_told_by_its_names(self):
        """Nobody has seen yet what such a line does in PowerShell with a junction."""
        self.server_is_here()
        kept = self.group(self.ends(), "Kept:")
        self.assertRegex(kept[0], r"^The recordings and the records, .*\. They are `server\.db` "
                                  r"and the files with names like `v-20260314T101500\.mkv`\.$")
        self.assertRegex(kept[1], r"^The settings, .*\. They are `owner-token` and "
                                  r"`server\.json`\.$")
        self.assertNotIn("Remove-Item", "\n".join(kept))

    def test_the_plan_says_that_the_tool_takes_a_line(self):
        size = (self.prefix / "uv-receipt.toml").stat().st_size
        _, out, _ = self.uninstall(answers=["n"])
        self.assertIn("  JobOS itself, the tool `jobos` of uv, with a line that you run at the "
                      f"end, {size} bytes in {self.prefix}\n", out)

    def test_a_value_of_another_home_keeps_the_tool(self):
        self.server_is_here()
        with self.copy(self.tmp / "another copy"):
            way = self.entry("client")
        size = (self.prefix / "uv-receipt.toml").stat().st_size
        _, out, _ = self.uninstall(answers=["n"])
        self.assertIn("\n  JobOS itself, the tool `jobos` of uv, "
                      f"{size} bytes in {self.prefix}\n", out, "no line is run for what stays")
        lines = self.ends()
        self.assertEqual(lines[0], SHARED)
        self.assertEqual(self.group(lines, "Kept:")[-1], (
            f"The tool stays for the JobOS in {self.tmp / 'another copy'} (the value \"{way.name}\""
            f" of the registry key HKCU\\{RUN})."))
        self.assertIn(way.name, self.registry.keys[RUN])

    def test_a_registry_that_refuses_to_be_read_is_taken_to_hold_every_entry(self):
        self.server_is_here()
        self.registry.refuses = True
        lines = self.ends("--delete-data", status=1)
        self.assertEqual(lines[0], NOT_WHOLLY)
        left = self.group(lines, "Could not be removed:")
        self.assertEqual([said.partition(":")[0] for said in left[:2]], [
            f"What starts the {noun} at login can still be there, because this system does not say "
            "what is" for noun in ("recorder", "server")])
        self.assertTrue((self.dirs.data / "server.db").exists() and self.dirs.state.exists())
        self.assertEqual(uninstall.look(self.dirs).sharing,
                         "another JobOS of this account, should there be one: this system did not "
                         "say what starts at login")

    def test_a_registry_that_breaks_off_did_not_tell_what_starts_at_login(self):
        """Its list ends with an error of its own, and any other is none."""
        self.registry.keys[autostart.RUN_KEY] = {}
        self.assertEqual(uninstall._starts(), [])
        over = OSError(22, "No more data is available")
        over.winerror = 259     # as Windows says it
        for error, told in ((over, []),
                            (OSError(259, "No more data is available"), []),
                            (OSError(1018, "Illegal operation attempted"), None),
                            (PermissionError(13, "Access is denied"), None)):
            with self.subTest(error), \
                    mock.patch.object(self.registry, "EnumValue", side_effect=error):
                self.assertEqual(uninstall._starts(), told)

    def test_a_value_under_this_homes_name_that_runs_something_else_is_left(self):
        self.server_is_here()
        self.registry.keys[RUN] = {"JobOS server": '"C:\\my things\\serve.exe" --all'}
        status, out, _ = self.uninstall("--yes", "--delete-data")
        self.assertEqual((status, self.registry.keys[RUN]),
                         (1, {"JobOS server": '"C:\\my things\\serve.exe" --all'}))
        self.assertIn(
            f"The value \"JobOS server\" of the registry key HKCU\\{RUN} does not run the server "
            "as JobOS has it run, so it can be yours and is left as it is. Remove it, or give it a "
            "name of its own. Until then everything that the server uses stays. `jobos uninstall "
            "--delete-data` then goes on with it.", out.splitlines())
        self.assertTrue((self.dirs.data / "server.db").exists())

    def test_a_value_by_another_path_to_this_home_is_named_with_the_line_that_removes_it(self):
        """The same three directories, once by the variables of the account and once by name."""
        self.server_is_here()
        home = str(self.tmp / "a home")
        with self.copy(home):
            way = self.entry("client")
        with mock.patch.object(uninstall, "_is_one_home", lambda one, other: True):
            status, out, _ = self.uninstall("--yes", "--delete-data")
        self.assertEqual(status, 1)
        self.assertIn(
            f"The value \"{way.name}\" of the registry key HKCU\\{RUN} starts the recorder of this "
            f"home too, which it names as {home}. In PowerShell, `Remove-ItemProperty -Path "
            f"'HKCU:\\{RUN}' -Name '{way.name}'` removes it. Until then everything that the "
            "recorder uses stays. `jobos uninstall --delete-data` then goes on with it.",
            out.splitlines())
        self.assertIn(way.name, self.registry.keys[RUN])

    def test_a_value_that_cannot_be_taken_apart_counts_by_its_name(self):
        self.registry.keys[RUN] = {"JobOS client 0123abcd": '"no end', "JobOS client 0123": "x"}
        self.assertEqual(uninstall.look(self.dirs).sharing,
                         "a JobOS whose home cannot be told (the value \"JobOS client 0123abcd\" "
                         f"of the registry key HKCU\\{RUN})")


if __name__ == "__main__":
    unittest.main()
