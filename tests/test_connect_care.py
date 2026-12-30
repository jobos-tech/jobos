"""What the rest of JobOS does with the entries in AI agents: an update brings them along, the
status names them, and the removal of JobOS can say which go and take them out."""

import json
import os
import unittest
from unittest import mock

from jobos import connect, files, mcp, update
from tests import care_client_support, care_update_support
from tests.connect_support import COMMANDS, FILES, SETTINGS, Account
from tests.test_connect import capital

MOVED = "/opt/another/bin/python"


class Refresh(Account):
    """`connect.refresh`, which `jobos update --finish` calls for each entry on the list."""

    def refresh(self):
        return [connect.refresh(self.dirs, entry) for entry in connect.entries(self.dirs)]

    def test_an_entry_goes_along_with_a_python_that_has_moved(self):
        self.has(*FILES)
        for agent in FILES:
            self.connected(agent)
        others = {agent: self.servers(agent) for agent in FILES}
        self.moves(MOVED)
        self.assertEqual(self.refresh(), [
            f"The entry `jobos-acme` in {self.file(agent)} was written anew, because it started "
            f"JobOS in another way. {capital(connect.AGENTS[agent].name)} has this JobOS once it "
            "is started anew." for agent in FILES])
        for agent in FILES:
            with self.subTest(agent=agent):
                others[agent]["jobos-acme"]["command"] = MOVED
                self.assertEqual(self.servers(agent), others[agent])
        self.assertEqual({entry.made["command"] for entry in connect.entries(self.dirs)}, {MOVED})

    def test_one_that_starts_this_jobos_is_not_written_again(self):
        self.has(*FILES)
        for agent in FILES:
            self.connected(agent)
        texts, calls = [self.text(agent) for agent in FILES], self.calls()
        self.assertEqual(self.refresh(), [
            f"The entry `jobos-acme` in the settings of {connect.AGENTS[agent].name} starts this "
            "JobOS. A session that is open has it once it is started anew." for agent in FILES])
        self.assertEqual(([self.text(agent) for agent in FILES], self.calls()), (texts, calls))

    def test_one_that_starts_another_jobos_is_left_to_that_one(self):
        """As a role is whose entry starts another one, and the line that is named takes it over."""
        self.has(*FILES)
        for agent in FILES:
            self.connected(agent)
        theirs = mcp.command("acme")[0]
        self.have_jobos.add(theirs)
        self.moves(MOVED)
        texts, calls, noted = [self.text(agent) for agent in FILES], self.calls(), self.noted()
        self.assertEqual(self.refresh(), [
            f"The entry `jobos-acme` in {self.file(agent)} starts another JobOS, that of {theirs}, "
            f"so the update leaves it as it is. `jobos connect acme {agent}` of this JobOS takes "
            "it over." for agent in FILES])
        self.assertEqual(([self.text(agent) for agent in FILES], self.calls(), self.noted()),
                         (texts, calls, noted))
        for agent in FILES:
            with self.subTest(agent=agent):
                self.connected(agent)
                self.assertEqual(self.servers(agent)["jobos-acme"]["command"], MOVED)
        self.assertNotIn("another JobOS", " ".join(self.refresh()))

    def test_one_that_the_person_has_changed_is_named_and_stays(self):
        self.has("cursor")
        self.connected("cursor")
        self.edit("cursor", '"acme"', '"acme", "more"')
        text = self.text("cursor")
        self.have_jobos.add(mcp.command("acme")[0])     # whichever JobOS made it
        self.moves(MOVED)
        self.assertEqual(self.refresh(), [
            f"The entry `jobos-acme` in {self.file('cursor')} was changed since JobOS made it, and "
            "is left as it is. `jobos mcp acme` prints what it has to start now."])
        self.assertEqual((self.text("cursor"), self.noted()), (text, [("cursor", "acme")]))

    def test_one_that_the_person_has_taken_out_is_not_put_back(self):
        self.has("cursor", "gemini")
        for agent in ("cursor", "gemini"):
            self.connected(agent)
            self.file(agent).write_bytes(SETTINGS[agent].encode("utf-8"))
        calls = self.calls()
        self.moves(MOVED)
        self.assertEqual(self.refresh(), [
            f"The entry `jobos-acme` is no longer in {self.file(agent)}, so JobOS has taken it off "
            "its list." for agent in ("cursor", "gemini")])
        self.assertEqual((self.noted(), self.calls()), ([], calls))

    def test_what_keeps_jobos_from_it_is_raised_and_the_entry_stays_on_the_list(self):
        self.has("cursor", "codex", "gemini")
        for agent in ("cursor", "codex", "gemini"):
            self.connected(agent)
        self.moves(MOVED)
        self.commands = {"gemini"}
        os.environ["FAKE_AGENT"] = "fails"
        self.file("cursor").write_text("{", encoding="utf-8")
        said = []
        for entry in connect.entries(self.dirs):
            with self.assertRaises(connect.NotDone) as failed:
                connect.refresh(self.dirs, entry)
            said.append(str(failed.exception))
        self.assertEqual(said, [
            f"{self.file('cursor')} is not as Cursor (Grok Build) keeps its settings: it is not "
            "JSON (line 1, column 2), so it is left alone.",
            "The command `codex`, with which Codex changes its settings, was not found.",
            f"`gemini mcp add` failed: the disk is on fire, and {self.file('gemini')} does not "
            "have the entry that JobOS gave it."])
        self.assertEqual(self.noted(), [(agent, "acme") for agent in ("cursor", "codex", "gemini")])


class Update(care_update_support.Computer):
    """`jobos update --finish` itself, with an agent whose file JobOS changes."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(connect, "program", lambda name: None)
        patch.start()
        self.addCleanup(patch.stop)
        self.have_jobos = set()
        patch = mock.patch.object(update, "_has_jobos", self.have_jobos.__contains__)
        patch.start()
        self.addCleanup(patch.stop)
        self.file = self.home / ".cursor" / "mcp.json"
        self.file.parent.mkdir()
        for job in ("acme", "globex"):
            connect.enter(self.dirs, connect.of(connect.AGENTS["cursor"], job))

    def started_by(self):
        found = json.loads(self.file.read_text(encoding="utf-8"))["mcpServers"]
        return {name: entry["command"] for name, entry in found.items()}

    def test_the_entries_are_brought_along(self):
        self.python = MOVED
        status, out, err = self.run_command("--finish")
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(self.started_by(), {"jobos-acme": MOVED, "jobos-globex": MOVED})
        for job in ("acme", "globex"):
            self.assertIn(f"The entry `jobos-{job}` in {self.file} was written anew, ", out)

    def test_those_that_start_another_jobos_stay_and_the_update_is_finished(self):
        before = self.started_by()
        self.have_jobos.update(before.values())
        self.python = MOVED
        status, out, err = self.run_command("--finish")
        self.assertEqual((status, err, self.started_by()), (0, "", before))
        for job in ("acme", "globex"):
            self.assertIn(f"The entry `jobos-{job}` in {self.file} starts another JobOS, that of "
                          f"{before[f'jobos-{job}']}, so the update leaves it as it is. ", out)

    def test_one_that_cannot_be_is_named_and_the_next_call_goes_on_with_it(self):
        before = self.file.read_text(encoding="utf-8")
        self.file.write_text("{", encoding="utf-8")
        self.python = MOVED
        status, _, err = self.run_command("--finish")
        self.assertEqual(status, 1)
        self.assertTrue(err.startswith(
            "jobos: the entry `jobos-acme` in the settings of Cursor (Grok Build) could not be "
            f"brought up to date: {self.file} is not as Cursor (Grok Build) keeps its settings: "
            "it is not JSON (line 1, column 2), so it is left alone.\n"), err)
        self.assertIn("jobos: the update is not finished. ", err)
        self.file.write_text(before, encoding="utf-8")
        status, _, err = self.run_command("--finish")
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(set(self.started_by().values()), {MOVED})

    def test_a_damaged_list_is_said_and_the_entries_stay_as_they_are(self):
        file, before = connect.entries_file(self.dirs), self.started_by()
        file.write_text("[{", encoding="utf-8")
        self.python = MOVED
        status, _, err = self.run_command("--finish")
        self.assertEqual(status, 1)
        self.assertTrue(err.startswith(
            f"jobos: JobOS's list of its entries in AI agents, {file}, cannot be used: it does not "
            "hold a list. Take the entries whose names begin with `jobos-` out of "), err)
        self.assertIn("jobos: the update is not finished. ", err)
        self.assertEqual((self.started_by(), file.read_text(encoding="utf-8")), (before, "[{"))


class Status(care_client_support.Computer):
    """`jobos client status` names what is on JobOS's list, and looks into no agent's file."""

    def note(self, *entries):
        files.write_json(connect.entries_file(self.dirs), [
            {"agent": agent, "job": job, "file": str(self.home / agent), "made": {}}
            for agent, job in entries])

    def status(self):
        with mock.patch.object(connect.Agent, "read", side_effect=AssertionError("it was read")):
            _, out, _ = self.command("status")
            return out.splitlines()[-1], json.loads(self.command("status", "--json")[1])

    def test_the_jobs_and_the_agents_in_one_line(self):
        self.note(("claude-code", "globex"), ("codex", "acme"), ("cursor", "acme"),
                  ("vscode", "acme"))
        line, found = self.status()
        self.assertEqual(line, (
            "JobOS has entered the job acme into Codex, Cursor (Grok Build) and VS Code, and the "
            "job globex into Claude Code. `jobos connect` says how these entries stand."))
        self.assertEqual(found["agent_entries"], [
            {"agent": agent, "job": job, "file": str(self.home / agent)} for agent, job in (
                ("claude-code", "globex"), ("codex", "acme"), ("cursor", "acme"),
                ("vscode", "acme"))])

    def test_one_job_in_one_agent(self):
        """Also where it stands in two files of that agent."""
        self.note(("gemini", "acme"))
        [entry] = connect.entries(self.dirs)
        files.write_json(connect.entries_file(self.dirs), [
            entry._asdict(), entry._replace(file=str(self.home / "another"))._asdict()])
        self.assertEqual(self.status()[0], (
            "JobOS has entered the job acme into Gemini CLI. `jobos connect` says how these "
            "entries stand."))

    def test_without_an_entry_nothing_is_said(self):
        line, found = self.status()
        self.assertTrue(line.startswith("The reader of your chats is "), line)
        self.assertEqual(found["agent_entries"], [])


class Removal(Account):
    """`connect.entered` and `connect.take_out`, with which the removal of JobOS names the entries
    and takes them out."""

    def test_the_look_changes_nothing_and_says_what_goes(self):
        self.has(*FILES)
        for agent in FILES:
            self.connected(agent)
        self.moves(MOVED)       # what an older JobOS made goes as well
        texts, calls = [self.text(agent) for agent in FILES], self.calls()
        goes, kept, left, theirs = connect.entered(self.dirs)
        self.assertEqual(([(one.agent, one.name, one.file) for one in goes], kept, left, theirs), (
            [(agent, "jobos-acme", str(self.file(agent))) for agent in FILES], [], [], []))
        self.assertEqual(([self.text(agent) for agent in FILES], self.calls()), (texts, calls))
        for entry in goes:
            done, kept, left = connect.take_out(self.dirs, entry)
            self.assertEqual((len(done), kept, left), (1, [], []))
            self.assertNotIn("jobos-acme", self.servers(entry.agent))
        self.assertEqual(connect.entered(self.dirs), ([], [], [], []))
        self.assertFalse(connect.entries_file(self.dirs).exists())

    def test_what_does_not_go_is_said_with_the_way_to_take_it_out(self):
        self.has("claude-code", "codex", "claude-app", "cursor", "gemini")
        for agent in ("claude-code", "codex", "claude-app", "cursor", "gemini"):
            self.connected(agent)
        self.commands = {"claude", "gemini"}
        self.edit("cursor", '"acme"', '"acme", "more"')
        self.file("claude-app").write_text("[]", encoding="utf-8")
        self.file("gemini").write_bytes(SETTINGS["gemini"].encode("utf-8"))
        goes, kept, left, theirs = connect.entered(self.dirs)
        self.assertEqual(([one.agent for one in goes], theirs), (["claude-code"], []))
        self.assertEqual(left, [
            "The entry `jobos-acme` cannot be taken out of the settings of Codex, "
            f"{self.file('codex')}. The command `codex`, with which Codex changes its settings, "
            "was not found. To take it out yourself, take `jobos-acme` under `mcp_servers` out of "
            f"{self.file('codex')}.",
            "The entry `jobos-acme` cannot be taken out of the settings of the Claude application, "
            f"{self.file('claude-app')}. {self.file('claude-app')} is not as the Claude "
            "application keeps its settings: it does not hold an object, so it is left alone. To "
            "take it out yourself, take `jobos-acme` under `mcpServers` out of "
            f"{self.file('claude-app')}."])
        self.assertEqual(kept, [
            f"Cursor (Grok Build) has an entry `jobos-acme` in {self.file('cursor')} that this "
            "JobOS did not make, or that was changed since. It is left alone. To take it out, take "
            f"`jobos-acme` under `mcpServers` out of {self.file('cursor')}."])
        # And that is what becomes of them.
        for entry in connect.entries(self.dirs):
            done, kept, left = connect.take_out(self.dirs, entry)
            with self.subTest(agent=entry.agent):
                self.assertEqual([bool(said) for said in (done, kept, left)], {
                    "claude-code": [True, False, False], "gemini": [True, False, False],
                    "cursor": [False, True, False]}.get(entry.agent, [False, False, True]))
        self.assertEqual([agent for agent, _ in self.noted()], ["codex", "claude-app", "cursor"])

    def test_an_agent_without_its_program_whose_file_jobos_changes_is_no_hindrance(self):
        """The settings of VS Code stay when VS Code has gone, and GitHub Copilot CLI reads them."""
        self.has("vscode")
        self.connected("vscode")
        self.commands = set()
        [entry], *others = connect.entered(self.dirs)
        self.assertEqual(others, [[], [], []])
        self.assertEqual(len(connect.take_out(self.dirs, entry).done), 1)
        self.assertEqual(self.text("vscode"), SETTINGS["vscode"])

    @unittest.skipUnless(os.name == "posix" and os.geteuid(), "the rights of a directory")
    def test_one_that_is_out_and_still_on_the_list(self):
        """Where the list cannot be changed, that is what is said, and not that the entry stays."""
        self.has("cursor")
        self.connected("cursor")
        self.dirs.state.chmod(0o500)
        self.addCleanup(self.dirs.state.chmod, 0o700)
        status, out, err = self.jobos("disconnect", "acme")
        self.assertEqual((status, self.text("cursor")), (1, SETTINGS["cursor"]))
        self.assertTrue(out.startswith("The entry `jobos-acme` is out of the settings of Cursor "),
                        out)
        self.assertEqual(err, (
            "jobos: JobOS's list of its entries still has `jobos-acme`. "
            f"{connect.entries_file(self.dirs)} cannot be used: Permission denied.\n"))
        self.dirs.state.chmod(0o700)
        self.assertEqual(self.jobos("disconnect", "acme"), (0, (
            "There was no entry `jobos-acme` any more in the settings of Cursor (Grok Build), "
            f"{self.file('cursor')}.\n"), ""))
        self.assertEqual(self.noted(), [])

    def test_an_account_without_an_entry(self):
        self.assertEqual(connect.entered(self.dirs), ([], [], [], []))
        self.assertEqual(sorted(COMMANDS), ["claude-code", "codex", "gemini"])


if __name__ == "__main__":
    unittest.main()
