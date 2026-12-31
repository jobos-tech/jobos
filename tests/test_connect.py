"""`jobos connect` and `jobos disconnect`: a job goes into the settings of an AI agent and out of
them again, and nothing else in them changes."""

import functools
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, connect, jsontext, mcp
from jobos.server import run, which_job
from tests.connect_support import COMMANDS, FILES, SETTINGS, Account

MADE = {
    "claude-code": {"type": "stdio", "env": {}}, "claude-app": {}, "codex": {}, "gemini": {},
    "cursor": {"type": "stdio"}, "vscode": {"type": "stdio", "tools": ["*"]}}
"""What the entry of JobOS holds in each agent beside the program and its arguments."""


def capital(text):
    return text[:1].upper() + text[1:]


class Places(Account):
    """Where each agent keeps its settings, as its maker's pages say."""

    def test_on_each_system(self):
        for system, app in (("linux", ".config/Claude/claude_desktop_config.json"),
                            ("darwin", "Library/Application Support/Claude/"
                                       "claude_desktop_config.json"), ("win32", None)):
            self.system = system
            for word, place in (FILES | {"claude-app": app}).items():
                with self.subTest(system=system, agent=word):
                    self.assertEqual(connect.AGENTS[word].file(), place and self.home / place)

    def test_where_a_variable_names_another_place(self):
        other = self.tmp / "other"
        for word, name, place in (
                ("claude-code", "CLAUDE_CONFIG_DIR", ".claude.json"),
                ("codex", "CODEX_HOME", "config.toml"),
                ("vscode", "COPILOT_HOME", "mcp-config.json"),
                ("gemini", "GEMINI_CLI_HOME", ".gemini/settings.json"),
                ("claude-app", "XDG_CONFIG_HOME", "Claude/claude_desktop_config.json")):
            with self.subTest(agent=word):
                with mock.patch.dict(os.environ, {name: str(other)}):
                    self.assertEqual(connect.AGENTS[word].file(), other / place)
                with mock.patch.dict(os.environ, {name: ""}):
                    self.assertEqual(connect.AGENTS[word].file(), self.home / FILES[word])

    def test_a_directory_that_a_variable_names_from_here_is_the_one_that_is_meant(self):
        """The command of an agent is started in the home, where the same words name another."""
        self.has("codex")
        (self.tmp / "here").mkdir()
        with mock.patch.dict(os.environ, {"CODEX_HOME": "here"}):
            self.connected("codex")
        self.assertIn("jobos-acme", (self.tmp / "here" / "config.toml").read_text())
        self.assertEqual(self.noted(), [("codex", "acme")])

    def test_a_sentence_names_every_agent(self):
        self.assertEqual(sorted(connect.AGENTS), sorted(FILES))
        self.assertEqual(connect.EVERY_ONE, "Claude Code, the Claude application, Codex, Cursor "
                                            "(Grok Build), VS Code or Gemini CLI")


class Finding(Account):
    def here(self):
        return [word for word, agent in connect.AGENTS.items() if agent.is_here()]

    def test_an_agent_is_here_by_what_it_leaves_on_a_computer(self):
        self.assertEqual(self.here(), [])
        for word, trace in (*((word, FILES[word]) for word in COMMANDS),
                            ("claude-app", ".config/Claude/x"), ("cursor", ".cursor/x"),
                            ("vscode", ".config/Code/x")):
            with self.subTest(agent=word):
                before, file = self.here(), self.home / trace
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text("{}")
                self.assertEqual(sorted(self.here()), sorted([*before, word]))

    def test_an_agent_is_here_by_its_command(self):
        for word, command in (COMMANDS | {"vscode": "code"}).items():
            with self.subTest(agent=word):
                self.commands = {command}
                self.assertEqual(self.here(), [word])

    def test_the_directories_of_the_other_systems(self):
        for system, word, place in (
                ("darwin", "claude-app", "Library/Application Support/Claude"),
                ("darwin", "vscode", "Library/Application Support/Code"),
                ("win32", "vscode", "AppData/Roaming/Code"),
                ("win32", "claude-app", "AppData/Roaming/Claude"),
                ("win32", "claude-app", "AppData/Local/Claude-Data"),
                ("win32", "claude-app", "AppData/Local/Packages/Claude_pzs8sxrjxfjjc")):
            with self.subTest(system=system, place=place):
                self.system, directory = system, self.home / place
                self.assertNotIn(word, self.here())
                directory.mkdir(parents=True)
                self.assertIn(word, self.here())
                directory.rmdir()


class TheirCommands(unittest.TestCase):
    def test_one_is_looked_for_on_the_path_and_where_its_installer_puts_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, on_path = Path(tmp).resolve() / "account", Path(tmp).resolve() / "bin"
            suffix = ".exe" if os.name == "nt" else ""
            late, early = (directory / f"claude{suffix}"
                           for directory in (home / ".local" / "bin", on_path))
            for file in (late, early):
                file.parent.mkdir(parents=True)
            with mock.patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home),
                                              "LOCALAPPDATA": "", "PATH": str(on_path)}):
                self.assertIsNone(connect.program("claude"))
                for file in (late, early):
                    shutil.copy(os.path.realpath(sys.executable), file)
                    file.chmod(0o755)
                    self.assertEqual([os.path.normcase(word) for word in connect.program("claude")],
                                     [os.path.normcase(str(file))])


class Entering(Account):
    def test_the_job_is_entered_and_the_rest_stays(self):
        self.has(*FILES)
        for agent, before in SETTINGS.items():
            with self.subTest(agent=agent):
                others = self.servers(agent)
                out = self.connected(agent)
                command, *args = self.words()
                entry = {**MADE[agent], "command": command, "args": args}
                self.assertEqual(self.servers(agent), {**others, "jobos-acme": entry})
                self.assertIn(f"`jobos-acme` in {self.file(agent)}.\n", out)
                self.assertIn(connect.AGENTS[agent].anew, out)
                self.assertIn(f"`jobos disconnect acme {agent}`", out)
                self.assertEqual(self.noted()[-1], (agent, "acme"))
                if agent not in COMMANDS:
                    # Without the entry the text is the one that was there, byte for byte.
                    self.assertEqual(
                        jsontext.drop(self.text(agent), "mcpServers", "jobos-acme"), before)

    def test_gemini_cli_starts_nothing_in_a_folder_that_is_not_trusted(self):
        """Not even what stands in the person's own settings, and `/mcp` says `Disabled`."""
        self.has("gemini")
        self.assertIn("\nStart Gemini CLI anew, in a folder that you have told it to trust. In "
                      "another one it starts no program. `/mcp` lists the tools.\n",
                      self.connected("gemini"))

    def test_an_agent_with_a_command_of_its_own_is_changed_by_that_command(self):
        self.has(*COMMANDS)
        for agent in COMMANDS:
            self.connected(agent)
        words = self.words()
        self.assertEqual(self.calls(), [
            ["claude", "mcp", "add", "--scope", "user", "--transport", "stdio", "jobos-acme",
             "--", *words],
            ["codex", "mcp", "add", "jobos-acme", "--", *words],
            ["gemini", "mcp", "add", "--scope", "user", "--transport", "stdio", "jobos-acme",
             words[0], "--", *words[1:]]])
        for call in self.every_call():
            self.assertEqual((Path(call["in"]).resolve(), call["reads"]), (self.home, ""),
                             "started in a project, or with an input that it can wait on")
        # The other settings of Claude Code are not in the home, where its variable would have it
        # look for them. Codex refuses a variable that names a directory which is not there yet.
        self.assertEqual([call["set"] for call in self.every_call()], [
            {}, {}, {"GEMINI_CLI_HOME": str(self.home)}])

    def test_where_there_are_no_settings_yet_they_are_made(self):
        self.commands = {"code", *COMMANDS.values()}
        for name in (".cursor", ".config/Claude"):
            (self.home / name).mkdir(parents=True)
        for agent in FILES:
            with self.subTest(agent=agent):
                self.connected(agent)
                self.assertEqual(list(self.servers(agent)), ["jobos-acme"])

    def test_two_jobs_have_an_entry_each(self):
        self.has("claude-code", "cursor")
        for agent in ("claude-code", "cursor"):
            self.connected(agent)
            self.connected(agent, "globex")
            servers = self.servers(agent)
            self.assertEqual(list(servers), ["files", "jobos-acme", "jobos-globex"])
            self.assertEqual(servers["jobos-globex"]["args"][-2:], ["mcp", "globex"])
        self.assertEqual(self.noted(), [(agent, job) for agent in ("claude-code", "cursor")
                                        for job in ("acme", "globex")])

    def test_the_entry_of_a_second_copy_names_its_home(self):
        self.has("cursor")
        self.connected("cursor")
        args = self.servers("cursor")["jobos-acme"]["args"]
        self.assertEqual(args[args.index("jobos") + 1:][:2], ["--home", str(self.tmp / "jobos")])

    def test_a_second_time_nothing_changes_and_nobody_is_asked(self):
        self.has(*FILES)
        for agent in FILES:
            self.connected(agent)
            text, calls = self.text(agent), self.calls()
            with self.subTest(agent=agent):
                status, out, err = self.jobos("connect", "acme", agent)
                self.assertEqual((status, err), (0, ""))
                self.assertIn(" already, as `jobos-acme` in ", out)
                self.assertEqual((self.text(agent), self.calls()), (text, calls))

    def test_one_that_a_person_put_in_from_the_printed_entry_is_known_from_then_on(self):
        self.has("claude-app", "codex")
        self.file("claude-app").write_text(mcp.stanza("acme"), encoding="utf-8")
        with self.file("codex").open("a", encoding="utf-8") as out:
            out.write("\n" + connect.AGENTS["codex"].shown(self.entry("codex")))
        for agent in ("claude-app", "codex"):
            text = self.text(agent)
            self.assertIn(" already, ", self.connected(agent))
            self.assertEqual(self.text(agent), text)
        self.assertEqual(self.noted(), [("claude-app", "acme"), ("codex", "acme")])

    def test_the_entry_of_a_python_that_has_moved_is_replaced(self):
        self.has(*FILES)
        for agent in FILES:
            self.connected(agent)
        before = {agent: self.text(agent) for agent in FILES}
        old = self.words()[0]
        self.moves()
        for agent in FILES:
            with self.subTest(agent=agent):
                self.assertNotIn(" already, ", self.connected(agent))
                self.assertEqual(self.servers(agent)["jobos-acme"]["command"],
                                 "/opt/another/bin/python")
                if agent not in COMMANDS:
                    self.assertEqual(self.text(agent), before[agent].replace(
                        json.dumps(old, ensure_ascii=False), '"/opt/another/bin/python"'))
        self.assertEqual({entry.made["command"] for entry in connect.entries(self.dirs)},
                         {"/opt/another/bin/python"})
        self.assertEqual(len(self.noted()), len(FILES), "an entry is listed twice")


class Asking(Account):
    def test_one_sentence_says_what_a_yes_is_for(self):
        self.has("claude-code")
        self.answers = ["y"]
        status, out, err = self.jobos("connect", "acme", "claude-code")
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(self.asked, [
            f"JobOS enters the job acme into Claude Code, in {self.file('claude-code')}, and what "
            "Claude Code then reads of the job's recordings goes to its AI provider. Go on? "
            "[y/N] "])
        self.assertIn("jobos-acme", self.servers("claude-code"))

    def test_anything_but_a_yes_changes_nothing(self):
        self.has(*FILES)
        for agent in FILES:
            for answer in ("", "n", "no", "maybe", "yess", KeyboardInterrupt, EOFError):
                with self.subTest(agent=agent, answer=answer):
                    self.answers = [answer]
                    status, out, err = self.jobos("connect", "acme", agent)
                    self.assertEqual((status, err), (1, ""))
                    self.assertTrue(out.endswith("Nothing was entered.\n"), out)
                    self.assertEqual(self.text(agent), SETTINGS[agent])
        self.assertEqual((self.calls(), self.noted()), ([], []))

    def test_without_a_person_the_yes_has_to_be_in_the_command(self):
        self.has("codex")
        status, out, err = self.jobos("connect", "acme", "codex")
        self.assertEqual((status, out), (1, ""))
        self.assertEqual(err, "jobos: this lets Codex read the recordings of acme, and nobody is "
                              "there to be asked. `--yes` enters the job without the question.\n")
        self.assertEqual((self.text("codex"), self.noted()), (SETTINGS["codex"], []))

    def test_with_the_yes_in_the_command_the_same_is_said(self):
        self.has("vscode")
        out = self.connected("vscode")
        self.assertTrue(out.startswith("JobOS enters the job acme into VS Code, in "), out)
        self.assertIn(" goes to its AI provider.\n", out)


class Choosing(Account):
    def test_the_person_chooses_among_the_agents_that_are_here(self):
        self.has("codex", "cursor", "gemini")
        self.answers = ["2", "y"]
        status, out, err = self.jobos("connect", "acme")
        self.assertEqual((status, err), (0, ""))
        self.assertIn("Which AI agent is to look into the job acme?\n  1  Codex\n"
                      "  2  Cursor (Grok Build)\n  3  Gemini CLI\n", out)
        self.assertEqual(self.noted(), [("cursor", "acme")])

    def test_where_there_is_one_it_is_that_one(self):
        self.has("gemini")
        self.answers = ["y"]
        self.assertEqual(self.jobos("connect", "acme")[0], 0)
        self.assertEqual((len(self.asked), self.noted()), (1, [("gemini", "acme")]))

    def test_without_a_person_they_are_named(self):
        self.has("codex", "cursor")
        self.assertEqual(self.jobos("connect", "acme", "--yes"), (
            1, "", "jobos: name the AI agent, as in `jobos connect acme codex`. On this computer "
                   "are codex, cursor.\n"))
        self.assertEqual(self.noted(), [])

    def test_a_choice_that_is_broken_off_enters_nothing(self):
        self.has("codex", "cursor")
        for pressed in (KeyboardInterrupt, EOFError):
            with self.subTest(pressed=pressed):
                self.answers = [pressed]
                status, _, err = self.jobos("connect", "acme")
                self.assertEqual((status, err),
                                 (1, "jobos: no agent was chosen, and nothing was entered.\n"))
        self.assertEqual(self.noted(), [])

    def test_where_there_is_none_the_way_for_another_one_is_named(self):
        self.assertEqual(self.jobos("connect", "acme"), (
            1, "", "jobos: none of the AI agents that JobOS knows was found on this computer: "
                   f"{connect.EVERY_ONE}. `jobos mcp acme` prints the entry for another one.\n"))


class Words(Account):
    """What is said of a word that names no agent or no job."""

    KNOWN = "claude-code, claude-app, codex, cursor, vscode, gemini"
    JOIN = " To pair this computer with a server: `jobos client join SERVER CODE`.\n"
    JOBS = 'Your jobs are acme ("Acme Ltd") and globex ("Globex").'

    def test_an_agent_that_jobos_does_not_know(self):
        for command in ("connect", "disconnect"):
            with self.subTest(command=command):
                self.assertEqual(self.jobos(command, "acme", "claude"), (
                    2, "", "jobos: JobOS knows no AI agent called claude. It knows "
                           f"{self.KNOWN}.\n"))

    def test_an_address_or_a_code_leads_to_the_pairing_of_a_computer(self):
        for words in (("http://192.0.2.10:8760", "ABCD-EFGH-JKMN"), ("acme", "abcd-efgh-jkmn"),
                      ("acme", "ABCDEFGHJKMN"), ("acme", "server.example.com"),
                      ("acme", "https://server/")):
            with self.subTest(words=words):
                status, out, err = self.jobos("connect", *words)
                self.assertEqual((status, out), (2, ""))
                self.assertTrue(err.endswith(f"{self.KNOWN}.{self.JOIN}"), err)
        for word in ("http://192.0.2.10:8760", "192.0.2.10", "ABCD-EFGH-JKMN"):
            with self.subTest(word=word):
                self.assertEqual(self.jobos("connect", word), (
                    1, "", f"jobos: there is no job called {word}. {self.JOBS}{self.JOIN}"))

    def test_the_two_words_in_the_other_order(self):
        for words, status in ((("connect", "codex"), 1), (("connect", "codex", "acme"), 2),
                              (("disconnect", "codex", "acme"), 2)):
            with self.subTest(words=words):
                got, out, err = self.jobos(*words)
                self.assertEqual((got, out), (status, ""))
                self.assertTrue(err.endswith(f". The job comes first, as in `jobos {words[0]} JOB "
                                             "codex`.\n"), err)

    def test_a_job_that_the_server_does_not_have(self):
        self.has("cursor")
        self.assertEqual(self.jobos("connect", "acm", "cursor", "--yes"),
                         (1, "", f"jobos: there is no job called acm. {self.JOBS}\n"))
        self.assertEqual(self.text("cursor"), SETTINGS["cursor"])

    def test_a_computer_without_a_server(self):
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / "nothing")}):
            status, out, err = self.jobos("connect", "acme", "cursor")
        self.assertEqual((status, out), (1, ""))
        self.assertIn("this account has no JobOS server on this computer", err)
        self.assertTrue(err.endswith("as the account that owns it.\n"), err)

    def test_the_help_says_at_once_that_it_is_about_an_agent(self):
        said = " ".join(cli.build_parser().format_help().split())
        self.assertIn(" connect let an AI agent, such as Claude Code or Codex, look into a job's "
                      "recordings ", said)
        self.assertIn(" disconnect take a job out of an AI agent into which `jobos connect` "
                      "entered it ", said)


class LeftAlone(Account):
    """Settings that are not what they should be, and entries that are the person's."""

    def by_hand(self, agent, why):
        """Connecting changes nothing, says why, and prints the entry with its place."""
        file, calls = self.file(agent), self.calls()
        before = file.read_bytes() if file.exists() else None
        status, out, err = self.jobos("connect", "acme", agent, "--yes")
        self.assertEqual(status, 1)
        self.assertEqual(err, f"jobos: {why} The job acme was not entered. To enter it yourself, "
                              f"add this to {connect.AGENTS[agent].place()}:\n")
        self.assertEqual(file.read_bytes() if file.exists() else None, before)
        self.assertEqual((self.calls(), self.noted()), (calls, []))
        found = (tomllib.loads(out[out.index("["):]) if agent == "codex" else
                 json.loads(out[out.index("{"):]))
        [entry] = found["mcp_servers" if agent == "codex" else "mcpServers"].items()
        command, *args = self.words()
        self.assertEqual(entry, ("jobos-acme", {
            **{key: value for key, value in MADE[agent].items()
               if (agent, key) not in (("claude-code", "type"), ("claude-code", "env"))},
            "command": command, "args": args}))

    def test_a_file_that_cannot_be_read_as_what_it_should_be(self):
        self.has(*FILES)
        for agent, text, why in (
                ("claude-code", b'{"mcpServers": {', "it is not JSON (line 1, column 17)"),
                ("claude-app", b"{\n  // mine\n}", "it is not JSON (line 2, column 3)"),
                ("cursor", b'{"mcpServers": []}', "`mcpServers` in it is not an object"),
                ("vscode", b"[]", "it does not hold an object"),
                ("codex", b"mcp_servers = 1", "`mcp_servers` in it is not a table"),
                ("gemini", b"// mine\nnothing", "it is not JSON (line 2, column 1)"),
                ("cursor", b"{}\xff", "it is not text in UTF-8"),
                ("codex", b"\xff", "it is not text in UTF-8")):
            with self.subTest(agent=agent, text=text):
                self.file(agent).write_bytes(text)
                self.by_hand(agent, f"{self.file(agent)} is not as {connect.AGENTS[agent].name} "
                                    f"keeps its settings: {why}, so it is left alone.")

    def test_settings_of_codex_that_are_no_toml(self):
        self.has("codex")
        self.file("codex").write_text("model = \n", encoding="utf-8")
        status, _, err = self.jobos("connect", "acme", "codex", "--yes")
        self.assertEqual(status, 1)
        self.assertIn(" is not as Codex keeps its settings: it is not TOML (", err)

    def test_an_agent_that_is_not_here(self):
        for agent in FILES:
            with self.subTest(agent=agent):
                self.by_hand(agent, f"{capital(connect.AGENTS[agent].name)} was not found on this "
                                    "computer.")

    def test_an_agent_whose_command_is_not_here(self):
        self.has(*COMMANDS)
        self.commands = set()
        for agent, command in COMMANDS.items():
            with self.subTest(agent=agent):
                self.by_hand(agent, f"The command `{command}`, with which "
                                    f"{connect.AGENTS[agent].name} changes its settings, was not "
                                    "found.")

    def test_the_claude_application_on_windows(self):
        self.system = "win32"
        (self.home / "AppData" / "Local" / "Claude-Data").mkdir(parents=True)
        places = " or ".join(str(self.home / "AppData" / place / "claude_desktop_config.json")
                             for place in ("Roaming/Claude", "Local/Packages/Claude_pzs8sxrjxfjjc/"
                                                             "LocalCache/Roaming/Claude"))
        status, out, err = self.jobos("connect", "acme", "claude-app", "--yes")
        self.assertEqual(status, 1)
        self.assertEqual(err, (
            "jobos: The pages of its maker name more than one place for the settings of the Claude "
            "application on Windows, and JobOS cannot tell which of them counts. The job acme was "
            "not entered. To enter it yourself, add this to the file that the application opens "
            f"under Settings, Developer, Edit Config ({places}):\n"))
        self.assertEqual(list(json.loads(out)["mcpServers"]), ["jobos-acme"])
        status, out, err = self.jobos("disconnect", "acme", "claude-app")
        self.assertEqual((status, out), (1, ""))
        self.assertTrue(err.endswith("take `jobos-acme` under `mcpServers` out of the file that "
                                     "the application opens under Settings, Developer, Edit "
                                     f"Config ({places}).\n"), err)
        self.assertEqual([path for path in self.home.rglob("*") if path.is_file()], [])

    def test_an_entry_of_that_name_that_jobos_did_not_make(self):
        """It is a person's, or that of another JobOS on the account."""
        self.has(*FILES)
        for agent in FILES:
            with self.subTest(agent=agent):
                if agent == "codex":
                    with self.file(agent).open("a", encoding="utf-8") as out:
                        out.write('\n[mcp_servers.jobos-acme]\ncommand = "mine"\n')
                else:
                    head, brace, rest = self.text(agent).partition("{")
                    found = json.loads(brace + rest)
                    found.setdefault("mcpServers", {})["jobos-acme"] = {"command": "mine"}
                    self.file(agent).write_text(head + json.dumps(found), encoding="utf-8")
                text = self.text(agent)
                for words in (("connect", "acme", agent, "--yes"), ("disconnect", "acme", agent)):
                    status, out, err = self.jobos(*words)
                    self.assertEqual((status, out), (1, ""))
                    self.assertTrue(err.startswith(
                        f"jobos: {capital(connect.AGENTS[agent].name)} has an entry `jobos-acme` "
                        f"in {self.file(agent)} that this JobOS did not make, or that was changed "
                        "since. It is left alone. To take it out, "), err)
                    self.assertEqual(self.text(agent), text)
        self.assertEqual((self.calls(), self.noted()), ([], []))


class ChangedSince(Account):
    """An entry that the person has changed since is theirs."""

    CHANGES = {"env": {"A": "b"}, "enabled": False, "disabled": True, "timeout": 5,
               "command": "/opt/mine/python", "args": [], "type": "http", "tools": ["jobos_said"]}

    def change(self, agent, key, value):
        found = json.loads(self.text(agent))
        found["mcpServers"]["jobos-acme"][key] = value
        self.file(agent).write_text(json.dumps(found, indent=2), encoding="utf-8")

    def test_whatever_it_is_that_was_changed(self):
        self.has("claude-code", "claude-app", "cursor", "vscode")
        for agent in ("claude-code", "claude-app", "cursor", "vscode"):
            self.connected(agent)
            text, calls = self.text(agent), self.calls()
            for key, value in self.CHANGES.items():
                with self.subTest(agent=agent, key=key):
                    self.change(agent, key, value)
                    changed = self.text(agent)
                    for words in (("connect", "acme", agent, "--yes"),
                                  ("disconnect", "acme", agent)):
                        status, _, err = self.jobos(*words)
                        self.assertEqual(status, 1)
                        self.assertIn(" or that was changed since. It is left alone. ", err)
                    self.assertEqual((self.text(agent), self.calls()), (changed, calls))
                    self.assertIn((agent, "acme"), self.noted())
                self.file(agent).write_bytes(text.encode("utf-8"))

    def test_what_a_program_writes_out_that_says_nothing_new_is_no_change(self):
        self.has("claude-app", "vscode")
        for agent, key, value in (("claude-app", "type", "stdio"), ("claude-app", "env", {}),
                                  ("vscode", "type", "local"), ("claude-app", "enabled", True)):
            with self.subTest(agent=agent, key=key):
                self.connected(agent)
                self.change(agent, key, value)
                self.assertEqual(self.jobos("disconnect", "acme", agent)[0], 0)
                self.assertNotIn("jobos-acme", self.servers(agent))

    def test_what_the_agents_own_command_adds_is_no_change_and_what_is_added_later_is(self):
        """A later release can write more into an entry than it was given."""
        self.has(*COMMANDS)
        os.environ["FAKE_AGENT"] = "adds more"
        for agent in COMMANDS:
            with self.subTest(agent=agent):
                self.connected(agent)
                self.assertEqual(self.servers(agent)["jobos-acme"]["startup"], 10)
                self.assertIn(" already, ", self.connected(agent))
                before = self.text(agent)
                # By its key: the path of the temporary directory in the entry can have a 10 too.
                key = "startup = " if agent == "codex" else '"startup": '
                self.edit(agent, f"{key}10", f"{key}99")
                for words in (("connect", "acme", agent), ("disconnect", "acme", agent)):
                    status, _, err = self.jobos(*words)
                    self.assertEqual(status, 1)
                    self.assertIn(" or that was changed since. ", err)
                self.file(agent).write_bytes(before.encode("utf-8"))
        self.moves()
        for agent in COMMANDS:
            with self.subTest(agent=agent):
                self.assertNotIn(" already, ", self.connected(agent))
                self.assertEqual(self.servers(agent)["jobos-acme"]["command"],
                                 "/opt/another/bin/python")
                self.assertEqual(self.jobos("disconnect", "acme", agent)[0], 0)
                self.assertNotIn("jobos-acme", self.servers(agent))

    def test_the_tools_that_codex_need_not_ask_about_are_no_change(self):
        self.has("codex")
        self.connected("codex")
        allowed = '\n[mcp_servers.jobos-acme.tools.jobos_screen]\napproval_mode = "approve"\n'
        with self.file("codex").open("a", encoding="utf-8", newline="") as out:
            out.write(allowed)
        self.assertIn(" already, ", self.connected("codex"))
        self.assertTrue(self.text("codex").endswith(allowed))
        self.assertEqual(self.jobos("disconnect", "acme", "codex")[0], 0)
        self.assertEqual(self.servers("codex"), tomllib.loads(SETTINGS["codex"])["mcp_servers"])


class TakingOut(Account):
    def test_what_was_entered_goes_and_the_rest_stays(self):
        self.has(*FILES)
        for agent in FILES:
            self.connected(agent)
        for agent in FILES:
            with self.subTest(agent=agent):
                status, out, err = self.jobos("disconnect", "acme", agent)
                self.assertEqual((status, err), (0, ""))
                name = connect.AGENTS[agent].name
                self.assertEqual(out, (
                    f"The entry `jobos-acme` is out of the settings of {name}, "
                    f"{self.file(agent)}. {capital(name)} has the tools of JobOS until it is "
                    "started anew.\n"))
                self.assertNotIn("jobos-acme", self.text(agent))
                if agent not in COMMANDS:
                    self.assertEqual(self.text(agent), SETTINGS[agent])
        self.assertEqual(self.noted(), [])
        self.assertFalse(connect.entries_file(self.dirs).exists())
        self.assertEqual(self.calls()[-3:], [
            ["claude", "mcp", "remove", "--scope", "user", "jobos-acme"],
            ["codex", "mcp", "remove", "jobos-acme"],
            ["gemini", "mcp", "remove", "--scope", "user", "jobos-acme"]])

    def test_without_an_agent_it_goes_out_of_every_one_that_has_it(self):
        self.has("claude-code", "cursor", "codex")
        for agent in ("claude-code", "cursor"):
            self.connected(agent)
            self.connected(agent, "globex")
        self.assertEqual(self.jobos("disconnect", "acme")[0], 0)
        self.assertEqual(self.noted(), [("claude-code", "globex"), ("cursor", "globex")])
        for agent in ("claude-code", "cursor"):
            self.assertEqual(list(self.servers(agent)), ["files", "jobos-globex"])
        self.assertNotIn("codex", [call[0] for call in self.calls()])
        self.assertEqual(self.jobos("disconnect", "acme"),
                         (0, "JobOS has entered the job acme into no AI agent. It has entered "
                             "globex.\n", ""))
        self.jobos("disconnect", "globex")
        self.assertEqual(self.jobos("disconnect", "acme"),
                         (0, "JobOS has entered the job acme into no AI agent.\n", ""))

    def test_an_entry_that_is_gone_is_forgotten(self):
        self.has("claude-code", "cursor")
        for agent in ("claude-code", "cursor"):
            self.connected(agent)
            self.file(agent).write_bytes(SETTINGS[agent].encode("utf-8"))
        calls = self.calls()
        status, out, err = self.jobos("disconnect", "acme")
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(out.count("There was no entry `jobos-acme` any more in the settings of "),
                         2)
        self.assertEqual((self.noted(), self.calls()), ([], calls))

    def test_a_job_by_its_name_goes_in_and_out_by_its_short_name(self):
        """The entry has the short name, by which the tools ask for the job."""
        self.has("cursor")
        out = self.connected("cursor", "ACME  ltd")
        self.assertIn("`jobos disconnect acme cursor`", out)
        self.assertEqual(list(self.servers("cursor")), ["files", "jobos-acme"])
        self.assertEqual(self.servers("cursor")["jobos-acme"]["args"][-2:], ["mcp", "acme"])
        self.assertEqual(self.noted(), [("cursor", "acme")])
        self.assertEqual(self.jobos("disconnect", "Acme ltd", "cursor")[::2], (0, ""))
        self.assertEqual((self.noted(), self.text("cursor")), ([], SETTINGS["cursor"]))
        self.connected("cursor", "Acme Ltd")
        self.assertEqual(self.jobos("disconnect", "Acme Ltd")[::2], (0, ""))
        self.assertEqual((self.noted(), self.text("cursor")), ([], SETTINGS["cursor"]))

    def test_an_entry_goes_before_the_name_of_another_job(self):
        """Its own job can be gone from the records, and another one have its name since."""
        self.has("cursor")
        self.connected("cursor")
        run.store_path(self.dirs).unlink()
        self.add_job("acme-2", "Acme")
        self.assertEqual(self.jobos("disconnect", "acme")[::2], (0, ""))
        self.assertEqual((self.noted(), self.text("cursor")), ([], SETTINGS["cursor"]))

    def test_where_the_records_cannot_say_whose_name_it_is_the_entries_are_named(self):
        self.has("cursor")
        self.connected("cursor")
        said = "JobOS has entered the job Acme Ltd into no AI agent. It has entered acme.\n"
        records = run.store_path(self.dirs)
        for kind in ("no records", "a file that is none"):
            with self.subTest(kind):
                records.write_bytes(b"The words of a person. " * 200)
                if kind == "no records":
                    records.unlink()
                self.assertEqual(self.jobos("disconnect", "Acme Ltd"), (0, said, ""))
        self.assertEqual(self.jobos("disconnect", "acme")[0], 0)

    def test_a_job_that_is_not_entered_there_is_no_reason_to_think_that_all_is_out(self):
        """With a slip, the agent goes on with the job that is entered, and the person thinks that
        they have taken it out."""
        self.has("cursor", "codex")
        self.connected("cursor")
        self.connected("cursor", "globex")
        before = self.noted(), self.text("cursor")
        self.assertEqual(self.jobos("disconnect", "acm", "cursor"),
                         (0, "There is no entry `jobos-acm` in the settings of Cursor (Grok "
                             f"Build), {self.file('cursor')}. JobOS has entered acme and globex "
                             "there.\n", ""))
        self.assertEqual(self.jobos("disconnect", "acme", "codex"),
                         (0, "There is no entry `jobos-acme` in the settings of Codex, "
                             f"{self.file('codex')}.\n", ""))
        self.assertEqual((self.noted(), self.text("cursor")), before)

    def test_one_that_jobos_no_longer_knows_of_goes_where_it_is_as_jobos_makes_it(self):
        self.has("cursor", "gemini")
        for agent in ("cursor", "gemini"):
            self.connected(agent)
        connect.entries_file(self.dirs).unlink()
        for agent in ("cursor", "gemini"):
            self.assertEqual(self.jobos("disconnect", "acme", agent)[0], 0)
            self.assertNotIn("jobos-acme", self.servers(agent))

    def test_a_job_that_the_server_no_longer_has_goes_as_well(self):
        self.has("cursor")
        self.connected("cursor")
        with mock.patch.object(which_job, "known", side_effect=AssertionError("was asked")):
            self.assertEqual(self.jobos("disconnect", "acme")[0], 0)
        self.assertEqual(self.text("cursor"), SETTINGS["cursor"])

    def test_the_settings_are_those_in_which_it_was_entered(self):
        """The shell of today can name another directory than the one of that day."""
        self.has(*COMMANDS)
        for agent, name in (("claude-code", "CLAUDE_CONFIG_DIR"), ("codex", "CODEX_HOME"),
                            ("gemini", "GEMINI_CLI_HOME")):
            other = {name: str(self.tmp / f"other {agent}")}
            Path(other[name]).mkdir()
            for first, then in (({}, other), (other, {})):
                with self.subTest(agent=agent, first=first):
                    with mock.patch.dict(os.environ, first):
                        self.connected(agent)
                        file = connect.AGENTS[agent].file()
                    self.assertIn("jobos-acme", file.read_text(encoding="utf-8"))
                    with mock.patch.dict(os.environ, then):
                        self.assertEqual(self.jobos("disconnect", "acme")[0], 0)
                    self.assertNotIn("jobos-acme", file.read_text(encoding="utf-8"))


class TheirCommandFails(Account):
    """The agent's settings tell what its command did, whatever the command says."""

    def how(self, how):
        os.environ["FAKE_AGENT"] = how

    def test_an_error_is_said_in_the_commands_own_words(self):
        self.has(*COMMANDS)
        self.how("fails")
        for agent, command in COMMANDS.items():
            with self.subTest(agent=agent):
                status, out, err = self.jobos("connect", "acme", agent, "--yes")
                self.assertEqual(status, 1)
                self.assertTrue(err.startswith(
                    f"jobos: `{command} mcp add` failed: the disk is on fire, and "
                    f"{self.file(agent)} does not have the entry that JobOS gave it. The job acme "
                    "was not entered. To enter it yourself, add this to "), err)
                self.assertIn("jobos-acme", out)
        self.assertEqual(self.noted(), [])

    def test_an_end_without_an_error_is_not_believed(self):
        self.has(*COMMANDS)
        for how in ("lies", "garbles"):
            self.how(how)
            for agent, command in COMMANDS.items():
                with self.subTest(agent=agent, how=how):
                    status, _, err = self.jobos("connect", "acme", agent, "--yes")
                    self.assertEqual(status, 1)
                    self.assertTrue(err.startswith(
                        f"jobos: `{command} mcp add` ended well, and {self.file(agent)} does not "
                        "have the entry that JobOS gave it. "), err)
                    self.assertEqual("jobos-acme" in self.servers(agent), how == "garbles")
            # One that is there and is not as it was given is known, and left to the person.
            self.assertEqual(len(self.noted()), 3 if how == "garbles" else 0)
        self.assertEqual(self.jobos("disconnect", "acme")[2].count("It is left alone. "), 3)

    def test_an_error_after_the_work_was_done_is_none(self):
        self.has(*COMMANDS)
        self.how("complains")
        for agent in COMMANDS:
            with self.subTest(agent=agent):
                self.connected(agent)
                self.assertEqual(self.jobos("disconnect", "acme", agent)[0], 0)
                self.assertNotIn("jobos-acme", self.servers(agent))

    def test_what_could_not_be_taken_out_stays_on_the_list(self):
        self.has(*COMMANDS)
        for agent in COMMANDS:
            self.connected(agent)
        for how, said in (("fails", " failed: the disk is on fire, and the entry is still there."),
                          ("lies", " ended well, and the entry is still there.")):
            self.how(how)
            for agent, command in COMMANDS.items():
                with self.subTest(agent=agent, how=how):
                    status, out, err = self.jobos("disconnect", "acme", agent)
                    self.assertEqual((status, out), (1, ""))
                    self.assertIn(f". `{command} mcp remove`{said}", err)
                    self.assertIn(f"To take it out yourself, run `{command} mcp remove ", err)
        self.commands = set()
        status, _, err = self.jobos("disconnect", "acme", "codex")
        self.assertEqual(status, 1)
        self.assertIn("The command `codex`, with which Codex changes its settings, was not found. "
                      "To take it out yourself, take `jobos-acme` under `mcp_servers` out of "
                      f"{self.file('codex')}.\n", err)
        self.assertEqual(len(self.noted()), 3)

    def test_an_older_entry_that_went_without_the_new_one_is_said_and_forgotten(self):
        self.has("claude-code")
        self.connected("claude-code")
        self.moves()
        self.how("no add")
        status, _, err = self.jobos("connect", "acme", "claude-code", "--yes")
        self.assertEqual(status, 1)
        self.assertIn(" does not have the entry that JobOS gave it. The one of an older JobOS was "
                      "taken out before. ", err)
        self.assertEqual(self.noted(), [])

    def test_an_older_entry_that_could_not_be_replaced_stays_known(self):
        self.has(*COMMANDS)
        for agent in COMMANDS:
            self.connected(agent)
        old = self.words()[0]
        self.moves()
        self.how("fails")
        for agent, verb in zip(COMMANDS, ("remove", "add", "add")):
            status, _, err = self.jobos("connect", "acme", agent, "--yes")
            self.assertEqual(status, 1)
            self.assertIn(f" mcp {verb}` failed: the disk is on fire, and ", err)
        self.assertEqual([entry.made["command"] for entry in connect.entries(self.dirs)],
                         [old] * 3)
        for agent in COMMANDS:
            self.assertEqual(self.servers(agent)["jobos-acme"]["command"], old)

    def test_a_command_that_does_not_end_or_does_not_start(self):
        self.has("codex")
        gone = str(self.tmp / "gone")
        for patch, said in (
                (mock.patch.object(connect, "SECONDS", 0.001),
                 "`codex mcp add` did not end within 0.001 seconds"),
                (mock.patch.object(connect, "program", lambda name: [gone]),
                 "`codex mcp add` could not be started: ")):
            with self.subTest(said=said), patch:
                status, _, err = self.jobos("connect", "acme", "codex", "--yes")
                self.assertEqual(status, 1)
                self.assertIn(said, err)
                self.assertEqual(self.noted(), [])


class Files(Account):
    """The three agents whose file JobOS changes itself."""

    AGENTS = ("claude-app", "cursor", "vscode")

    @unittest.skipUnless(os.name == "posix", "the rights of a file are others on this system")
    def test_the_rights_stay_and_a_new_file_is_the_persons_alone(self):
        self.has(*self.AGENTS)
        for agent, mode in zip(self.AGENTS, (0o600, 0o664, 0o640)):
            with self.subTest(agent=agent):
                self.file(agent).chmod(mode)
                self.connected(agent)
                self.assertEqual(stat.S_IMODE(self.file(agent).stat().st_mode), mode)
                self.jobos("disconnect", "acme", agent)
                self.assertEqual(stat.S_IMODE(self.file(agent).stat().st_mode), mode)
                self.file(agent).unlink()
                self.connected(agent)
                self.assertEqual(stat.S_IMODE(self.file(agent).stat().st_mode), 0o600)

    @unittest.skipUnless(os.name == "posix" and os.geteuid() != 0,
                         "nothing is closed to this account, or not in this way")
    def test_a_file_that_may_not_be_written_is_not_replaced(self):
        self.has("cursor")
        self.file("cursor").chmod(0o444)
        status, _, err = self.jobos("connect", "acme", "cursor", "--yes")
        self.assertEqual(status, 1)
        self.assertTrue(err.startswith(f"jobos: {self.file('cursor')} cannot be used: "), err)
        self.assertEqual((self.text("cursor"), self.noted()), (SETTINGS["cursor"], []))

    @unittest.skipUnless(os.name == "posix", "an account may make no links on this system")
    def test_a_link_stays_and_what_it_leads_to_is_changed(self):
        self.has("vscode")
        real = self.tmp / "dotfiles" / "copilot.json"
        real.parent.mkdir()
        self.file("vscode").rename(real)
        self.file("vscode").symlink_to(real)
        self.connected("vscode")
        self.assertTrue(self.file("vscode").is_symlink())
        self.assertIn("jobos-acme", json.loads(real.read_text())["mcpServers"])
        self.assertEqual(os.listdir(real.parent), ["copilot.json"], "something was left beside it")

    def test_a_file_that_cannot_be_replaced_stays_as_it_was(self):
        self.has("claude-app")
        replace, last = os.replace, "claude_desktop_config.json"

        def full(source, target):
            if str(target).endswith(last):
                raise OSError(28, "No space left on device", str(target))
            replace(source, target)

        with mock.patch("jobos.files.os.replace", full):
            status, _, err = self.jobos("connect", "acme", "claude-app", "--yes")
        self.assertEqual(status, 1)
        self.assertIn(f"{last} cannot be used: No space left on device. ", err)
        self.assertEqual(self.text("claude-app"), SETTINGS["claude-app"])
        self.assertEqual(os.listdir(self.file("claude-app").parent), [last])
        self.assertEqual(self.noted(), [])

    def test_a_byte_order_mark_stays_in_front(self):
        self.has("cursor")
        marked = b"\xef\xbb\xbf" + SETTINGS["cursor"].encode()
        self.file("cursor").write_bytes(marked)
        self.connected("cursor")
        self.assertTrue(self.file("cursor").read_bytes().startswith(b"\xef\xbb\xbf{"))
        self.jobos("disconnect", "acme", "cursor")
        self.assertEqual(self.file("cursor").read_bytes(), marked)

    def test_a_file_that_its_program_has_just_emptied_is_not_taken_for_an_empty_one(self):
        """A program that writes its settings in place empties the file and then fills it."""
        self.has(*self.AGENTS)
        for agent in self.AGENTS:
            with self.subTest(agent=agent):
                self.file(agent).write_bytes(b"")
                fills = threading.Timer(0.2, self.file(agent).write_bytes,
                                        [SETTINGS[agent].encode("utf-8")])
                fills.start()
                self.connected(agent)
                fills.join()
                self.assertEqual({*self.servers(agent)},
                                 {*json.loads(SETTINGS[agent])["mcpServers"], "jobos-acme"})

    def test_a_file_that_stays_empty_is_an_empty_one(self):
        self.has("cursor")
        self.file("cursor").write_bytes(b"")
        with mock.patch.object(connect, "EMPTY_SECONDS", 0.1):
            self.connected("cursor")
        self.assertEqual([*self.servers("cursor")], ["jobos-acme"])

    def meanwhile(self, *acts):
        """The agent does one of these each time, after JobOS has read the settings and before it
        has put its own change in their place."""
        acts = iter(acts)
        for name in ("put", "drop"):
            change = getattr(jsontext, name)

            def changed(text, *rest, change=change):
                made = change(text, *rest)
                next(acts, lambda: None)()
                return made

            self.enterContext(mock.patch.object(jsontext, name, changed))

    def test_what_its_program_writes_meanwhile_is_not_replaced(self):
        for word in ("connect", "disconnect"):
            with self.subTest(word):
                self.has("cursor")
                if word == "disconnect":
                    self.connected("cursor")
                now = self.text("cursor").replace('"files"', '"mail"').encode("utf-8")
                fills = threading.Timer(0.2, self.file("cursor").write_bytes, [now])

                def writes(empties=self.file("cursor").write_bytes, fills=fills):
                    empties(b"")
                    fills.start()

                self.meanwhile(writes)
                status, _, err = self.jobos(word, "acme", "cursor",
                                            *(["--yes"] if word == "connect" else []))
                fills.join()
                self.assertEqual((status, err), (0, ""))
                self.assertEqual({*self.servers("cursor")},
                                 {"mail"} | ({"jobos-acme"} if word == "connect" else set()))

    def test_a_file_that_is_written_again_and_again_is_left_to_its_program(self):
        self.has("cursor")
        texts = [SETTINGS["cursor"].encode("utf-8") + b" " * count for count in range(1, 50)]
        self.meanwhile(*(functools.partial(self.file("cursor").write_bytes, text)
                         for text in texts))
        status, _, err = self.jobos("connect", "acme", "cursor", "--yes")
        self.assertEqual(status, 1)
        self.assertIn(f"Another program goes on writing {self.file('cursor')}. Try it again later.",
                      err)
        self.assertEqual(self.file("cursor").read_bytes(), texts[connect.TRIES - 1])
        self.assertEqual(os.listdir(self.file("cursor").parent), ["mcp.json"])
        self.assertEqual(self.noted(), [])


class TheList(Account):
    def test_what_is_no_entry_on_it_is_passed_over(self):
        self.has("cursor")
        self.connected("cursor")
        file = connect.entries_file(self.dirs)
        [good] = json.loads(file.read_text(encoding="utf-8"))
        self.assertEqual(sorted(good), ["agent", "file", "job", "made"])
        bad = [good | change for change in (
            {"agent": "another"}, {"agent": 1}, {"agent": ["cursor"]}, {"job": None},
            {"file": "mcp.json"}, {"file": None}, {"made": []}, {"made": None})]
        lacking = [{key: value for key, value in good.items() if key != name} for name in good]
        for listed, found in (([*bad, *lacking, None, 3, good], 1), ({}, 0), ("x", 0), (None, 0)):
            file.write_text(json.dumps(listed), encoding="utf-8")
            self.assertEqual(len(connect.entries(self.dirs)), found)
        file.write_text("no JSON", encoding="utf-8")
        self.assertEqual(connect.entries(self.dirs), [])

    @unittest.skipUnless(os.name == "posix", "the rights of a file are others on this system")
    def test_it_is_for_the_account_alone(self):
        self.has("cursor")
        self.connected("cursor")
        self.assertEqual(stat.S_IMODE(connect.entries_file(self.dirs).stat().st_mode), 0o600)

    def test_an_entry_that_cannot_be_noted_is_not_made(self):
        self.has(*FILES)
        connect.entries_file(self.dirs).mkdir()
        for agent in FILES:
            with self.subTest(agent=agent):
                status, _, err = self.jobos("connect", "acme", agent, "--yes")
                self.assertEqual(status, 1)
                self.assertIn("agent-entries.json, cannot be used: ", err)
                self.assertEqual(self.text(agent), SETTINGS[agent])
        self.assertEqual(self.calls(), [])

    BY_HAND = ("Take the entries whose names begin with `jobos-` out of the settings of your AI "
               "agents yourself, and then delete the list.\n")

    def test_one_that_is_damaged_is_said_and_stays_as_it_is(self):
        """It is all that JobOS knows of the entries, so a new one is not written over it."""
        self.has("cursor", "vscode")
        self.connected("cursor")
        file, before = connect.entries_file(self.dirs), self.text("cursor")
        cannot = (f"jobos: JobOS's list of its entries in AI agents, {file}, cannot be used: it "
                  "does not hold a list.")
        for held in ("", "[{", "{}", "null"):
            with self.subTest(held):
                file.write_text(held, encoding="utf-8")
                status, out, err = self.jobos("connect")
                self.assertEqual((status, err), (0, f"{cannot} {self.BY_HAND}"))
                self.assertIn("nothing entered", out)
                self.assertEqual(self.jobos("disconnect", "acme"),
                                 (1, "", f"{cannot} {self.BY_HAND}"))
                for agent in ("cursor", "vscode"):
                    status, _, err = self.jobos("connect", "acme", agent, "--yes")
                    self.assertEqual(status, 1)
                    self.assertTrue(err.startswith(f"{cannot} The job acme was not entered. "), err)
                self.assertEqual(file.read_text(encoding="utf-8"), held)
                self.assertEqual((self.text("cursor"), self.text("vscode")),
                                 (before, SETTINGS["vscode"]))
        status, out, err = self.jobos("disconnect", "acme", "cursor")
        self.assertEqual((status, err), (0, ""))
        self.assertEqual({*self.servers("cursor")}, {"files"})
        file.unlink()
        self.connected("vscode")
        self.assertEqual(self.jobos("connect")[2], "")

    def test_what_only_a_newer_jobos_knows_stays_on_it(self):
        self.has("cursor", "vscode")
        self.connected("cursor")
        file = connect.entries_file(self.dirs)
        [ours] = json.loads(file.read_text(encoding="utf-8"))
        newer = ours | {"agent": "another"}
        file.write_text(json.dumps([newer, ours]), encoding="utf-8")
        self.connected("vscode")
        self.assertEqual(self.noted(), [("cursor", "acme"), ("vscode", "acme")])
        self.assertEqual(self.jobos("disconnect", "acme")[0], 0)
        self.assertEqual(json.loads(file.read_text(encoding="utf-8")), [newer])
        said = (f"jobos: JobOS's list of its entries in AI agents, {file}, has something on it "
                f"that this JobOS does not know. {self.BY_HAND}")
        self.assertEqual(self.jobos("connect")[2], said)
        self.assertEqual(self.jobos("disconnect", "acme"), (1, "", said))


class Together(Account):
    """What other code relies on when it calls the functions of the commands."""

    def test_an_entry_that_came_since_the_look_is_not_replaced(self):
        self.has("cursor")
        entry = self.entry("cursor")
        self.assertIs(connect.stand(self.dirs, entry), connect.Stand.NONE)
        self.file("cursor").write_text('{"mcpServers": {"jobos-acme": {"command": "mine"}}}',
                                       encoding="utf-8")
        text = self.text("cursor")
        with self.assertRaisesRegex(connect.NotDone, "that this JobOS did not make"):
            connect.enter(self.dirs, entry)
        self.assertEqual((self.text("cursor"), self.noted()), (text, []))

    def test_what_is_noted_of_one_agent_says_nothing_of_another(self):
        self.has("cursor", "claude-app")
        for agent in ("cursor", "claude-app"):
            self.connected(agent)
        connect.take_out(self.dirs, connect.entries(self.dirs)[0])
        older = {"command": self.words()[0], "args": self.words()[1:]}
        self.moves()
        self.file("cursor").write_text(json.dumps({"mcpServers": {"jobos-acme": older}}),
                                       encoding="utf-8")
        for agent, stand in (("cursor", connect.Stand.OTHER),
                             ("claude-app", connect.Stand.OLDER)):
            with self.subTest(agent=agent):
                self.assertIs(connect.stand(self.dirs, self.entry(agent)), stand)


class Showing(Account):
    def test_every_agent_that_is_here_and_what_it_has(self):
        self.has("claude-code", "claude-app", "codex", "cursor", "gemini")
        for agent, job in (("claude-code", "acme"), ("claude-code", "globex"), ("codex", "acme"),
                           ("cursor", "acme"), ("gemini", "acme")):
            self.connected(agent, job)
        self.edit("cursor", '"mcp"', '"mcp", "more"')
        self.file("gemini").write_bytes(SETTINGS["gemini"].encode("utf-8"))
        self.file("codex").write_text("= no TOML", encoding="utf-8")
        status, out, err = self.jobos("connect")
        self.assertEqual((status, err), (0, ""))
        what, claude, second, app, codex, cursor, gemini, how = out.splitlines()
        self.assertEqual(what, "The AI agents of this computer, and the jobs that JobOS has "
                               "entered in them:")
        at = self.file("claude-code")
        self.assertEqual((claude, second), (f"  claude-code  Claude Code: acme in {at}",
                                            f"  claude-code  Claude Code: globex in {at}"))
        self.assertEqual(app, "  claude-app   The Claude application: nothing entered")
        self.assertTrue(codex.startswith(f"  codex        Codex: acme in {self.file('codex')}, "
                                         "which cannot be read now, because it is not TOML ("),
                        codex)
        self.assertEqual(cursor, "  cursor       Cursor (Grok Build): acme in "
                                 f"{self.file('cursor')}, changed since JobOS entered it")
        self.assertEqual(gemini, f"  gemini       Gemini CLI: acme in {self.file('gemini')}, which "
                                 "is no longer there")
        self.assertEqual(how, "`jobos connect JOB AGENT` enters a job, and `jobos disconnect JOB "
                              "AGENT` takes it out.")

    def test_one_from_an_older_jobos(self):
        self.has("cursor")
        self.connected("cursor")
        self.moves()
        self.assertIn(f"acme in {self.file('cursor')}, from an older JobOS\n",
                      self.jobos("connect")[1])

    def test_one_that_starts_another_jobos_of_the_account(self):
        self.has("cursor")
        self.connected("cursor")
        self.have_jobos.add(self.servers("cursor")["jobos-acme"]["command"])
        self.moves()
        self.assertIn(f"acme in {self.file('cursor')}, which starts another JobOS\n",
                      self.jobos("connect")[1])

    def test_an_agent_that_has_gone_is_named_as_long_as_jobos_knows_an_entry_in_it(self):
        self.has("cursor")
        self.connected("cursor")
        self.file("cursor").unlink()
        self.file("cursor").parent.rmdir()
        self.assertIn("which is no longer there\n", self.jobos("connect")[1])

    def test_a_computer_without_an_agent_and_without_a_server(self):
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / "nothing")}):
            self.assertEqual(self.jobos("connect"), (0, (
                "None of the AI agents that JobOS knows was found on this computer: "
                f"{connect.EVERY_ONE}. `jobos mcp JOB` prints the entry for another one.\n"), ""))
        self.assertFalse((self.tmp / "nothing").exists(), "a look made a directory")


if __name__ == "__main__":
    unittest.main()
