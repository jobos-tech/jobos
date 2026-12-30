"""`jobos uninstall` and the entries that `jobos connect` made in the settings of AI agents: it takes
them out before the tool goes, and says which stay and how a person takes those out."""

import contextlib
import json
import os
import re
import tomllib
import unittest
from unittest import mock

from jobos import connect, uninstall
from tests.connect_support import FILES, SETTINGS
from tests.test_care_uninstall_tool import BUT_THE_TOOL, NOT_WHOLLY, Ends
from tests.test_connect import capital

THEIRS = "/opt/theirs/bin/python3"
"""The Python of another JobOS of the account."""

TOOL = [["tool", "uninstall", "jobos"]]


class Entries(Ends):
    def servers(self, agent):
        """The entries in an agent's settings, read with other means than those of JobOS."""
        text = (self.home / FILES[agent]).read_text(encoding="utf-8")
        if agent == "codex":
            return tomllib.loads(text).get("mcp_servers", {})
        return json.loads(re.sub(r"(?m)^//.*$", "", text)).get("mcpServers", {})

    def entered_by_another(self, agent):
        """The other JobOS, which has the same home, has entered a job into an agent."""
        with mock.patch.object(self, "python", THEIRS):
            self.enters(agent)
        self.have_jobos.add(THEIRS)

    def changed(self, agent="cursor"):
        file = self.home / FILES[agent]
        file.write_text(file.read_text(encoding="utf-8").replace('"acme"', '"acme", "more"'),
                        encoding="utf-8")

    def out(self, agent, job="acme"):
        """What the summary says of an entry that was taken out."""
        name = connect.AGENTS[agent].name
        return (f"The entry `jobos-{job}` is out of the settings of {name}, "
                f"{self.home / FILES[agent]}. {capital(name)} has the tools of JobOS until it is "
                "started anew.")

    def of_the_person(self, agent="cursor"):
        return (f"Cursor (Grok Build) has an entry `jobos-acme` in {self.home / FILES[agent]} that "
                "this JobOS did not make, or that was changed since. It is left alone. To take it "
                f"out, take `jobos-acme` under `mcpServers` out of {self.home / FILES[agent]}.")

    def all_stays(self):
        """That the home stays for the other JobOS, with all that is in it."""
        there = [str(one) for one in dict.fromkeys(uninstall._three(self.dirs)) if one.exists()]
        return (f"This stays for the other JobOS, that of {THEIRS}: everything in "
                f"{uninstall._and(there)}.")

    def list_stays(self):
        return (f"JobOS's list of its entries in AI agents stays in "
                f"{connect.entries_file(self.dirs)}, for those that are still there.")


class Goes(Entries):
    def test_the_plan_names_each_and_a_no_changes_nothing(self):
        for agent, job in (("claude-code", "acme"), ("claude-code", "globex"), ("cursor", "acme")):
            self.enters(agent, job)
        before = self.all_there()
        status, out, err = self.uninstall(answers=["n"])
        self.assertEqual((status, err), (1, ""))
        plan = out.partition("Not JobOS's to remove: ")[0]
        for agent, job, name in (("claude-code", "acme", "Claude Code"),
                                 ("claude-code", "globex", "Claude Code"),
                                 ("cursor", "acme", "Cursor (Grok Build)")):
            self.assertIn(f"  the entry `jobos-{job}` in the settings of {name}, "
                          f"{self.home / FILES[agent]}\n", plan)
        self.assertEqual(self.asked, ["Remove JobOS: JobOS's entries in AI agents, logs and working "
                                      "files and the tool? [y/N] "])
        self.assertEqual(self.all_there(), before)

    def test_a_yes_takes_them_out_and_leaves_all_else_in_the_settings(self):
        for agent in FILES:
            self.enters(agent)
        there = []

        def becomes(command, _):
            there.extend(agent for agent in FILES if "jobos-acme" in self.servers(agent))
            self.became.append(command[-3:])

        with mock.patch.object(uninstall, "_become", becomes):
            status, out, err = self.uninstall("--yes")
        self.assertEqual((status, err, self.became, there), (0, "", TOOL, []))
        lines = out.splitlines()
        self.assertIn("Taking the entry `jobos-acme` out of the Claude application.", lines)
        self.assertEqual(self.group(lines, "Removed:")[:len(FILES)], list(map(self.out, FILES)))
        for agent in ("claude-app", "cursor", "vscode"):
            self.assertEqual((self.home / FILES[agent]).read_bytes().decode("utf-8"),
                             SETTINGS[agent])
        for agent in ("claude-code", "codex"):
            self.assertEqual(list(self.servers(agent)), ["files"])
        self.assertFalse(self.dirs.state.exists())

    def test_one_from_an_older_jobos_goes_as_well(self):
        """Its Python is gone, so it is no other one's."""
        with mock.patch.object(self, "python", THEIRS):
            self.enters("cursor")
        self.assertIn(self.out("cursor"), self.group(self.ends(), "Removed:"))
        self.assertEqual(self.became, TOOL)

    def test_they_go_as_well_where_the_server_runs_on_and_keeps_the_files(self):
        """The list was in one of the directories, and it is said that a file there is gone."""
        self.server_is_here()
        self.enters("cursor")
        with mock.patch.multiple(uninstall, _stop=lambda *_: ["it did not"],
                                 _runs=lambda role, *_: role == "server"):
            lines = self.ends(status=1)
        removed = self.group(lines, "Removed:")
        self.assertEqual(removed[0], self.out("cursor"))
        self.assertTrue(removed[1].startswith("The logs and working files: 1 of 2 are removed from "),
                        removed)
        there = dict.fromkeys(map(str, uninstall._three(self.dirs)))
        self.assertIn("JobOS's directories stay, with everything else that is in them: "
                      f"{uninstall._and(there)}.", self.group(lines, "Kept:"))
        self.assertFalse(connect.entries_file(self.dirs).exists())

    def test_one_that_the_person_has_taken_out_is_not_spoken_of(self):
        self.enters("cursor").write_text(SETTINGS["cursor"], encoding="utf-8")
        _, out, _ = self.uninstall("--yes")
        self.assertNotIn("jobos-acme", out)
        self.assertNotIn("AI agents", out)
        self.assertEqual((self.became, self.dirs.state.exists()), (TOOL, False))

    def test_without_an_entry_nothing_is_said_of_any(self):
        self.server_is_here()
        status, out, _ = self.uninstall(answers=["y", "n"])
        self.assertEqual(status, 0)
        self.assertNotIn("AI agents", out + self.asked[0])


class Stays(Entries):
    def test_one_that_the_person_has_changed(self):
        self.enters("cursor")
        self.enters("gemini")
        self.changed()
        said = self.of_the_person()
        status, out, _ = self.uninstall("--yes")
        plan, _, end = out.partition(BUT_THE_TOOL)
        self.assertIn(f"\n{said}\n", plan)
        self.assertNotIn("the entry `jobos-acme` in the settings of Cursor", plan)
        self.assertEqual(self.group(end.splitlines(), "Kept:"), [said])
        self.assertEqual((status, self.became), (0, TOOL))
        self.assertEqual((list(self.servers("cursor")), "jobos-acme" in self.servers("gemini")),
                         (["files", "jobos-acme"], False))
        self.assertFalse(self.dirs.state.exists())

    def test_one_that_is_changed_while_the_question_stands(self):
        """What becomes of it is told from how it stands when its turn comes."""
        self.enters("cursor")

        def agrees(*_):
            self.changed()
            return True

        with mock.patch.object(uninstall, "_agrees", agrees):
            _, out, _ = self.uninstall(answers=[])
        self.assertIn("  the entry `jobos-acme` in the settings of Cursor (Grok Build), ", out)
        self.assertEqual(self.group(out.splitlines(), "Kept:"), [self.of_the_person()])
        self.assertIn("jobos-acme", self.servers("cursor"))

    def test_one_that_starts_another_jobos_and_the_list_for_that_one(self):
        """The two have one home, so the other one finds its entry by the same list."""
        self.entered_by_another("cursor")
        self.enters("gemini")
        file = self.home / FILES["cursor"]
        before = file.read_bytes()
        said = (f"The entry `jobos-acme` in the settings of Cursor (Grok Build), {file}, starts "
                f"another JobOS, that of {THEIRS}, and stays for that one. To take it out, take "
                f"`jobos-acme` under `mcpServers` out of {file}.")
        status, out, _ = self.uninstall("--yes")
        plan, _, end = out.partition(BUT_THE_TOOL)
        self.assertIn(f"\n{said}\n", plan)
        self.assertEqual(self.group(end.splitlines(), "Kept:"), [said, self.all_stays()])
        self.assertEqual((status, self.became, file.read_bytes()), (0, TOOL, before))
        self.assertEqual([(one.agent, one.made["command"]) for one in connect.entries(self.dirs)],
                         [("cursor", THEIRS)])

    def test_one_of_another_jobos_that_the_person_has_changed(self):
        """It is the person's, and the other JobOS is to say so as well."""
        self.entered_by_another("cursor")
        self.changed()
        _, out, _ = self.uninstall("--yes")
        self.assertEqual(self.group(out.partition(BUT_THE_TOOL)[2].splitlines(), "Kept:"),
                         [self.of_the_person(), self.all_stays()])
        self.assertEqual(self.became, TOOL)

    def test_the_data_as_well_where_nothing_but_an_agent_starts_the_other_jobos(self):
        """The agent of the other one goes on looking into the same recordings and records."""
        self.server_is_here()
        self.entry("server")
        self.entered_by_another("cursor")
        before = {path: path.read_bytes() for directory in uninstall._three(self.dirs)
                  for path in directory.rglob("*") if path.is_file()}
        self.assertIn(self.dirs.data / "server.db", before)
        status, out, _ = self.uninstall("--yes", "--delete-data")
        self.assertEqual((status, self.became), (0, TOOL))
        self.assertIn("are not deleted, although `--delete-data` was typed, because the other "
                      "JobOS uses them.", out)
        self.assertIn("  what starts the server at login\n", out)
        self.assertEqual({path: path.read_bytes() for path in before if path.exists()}, before)

    def test_one_that_another_jobos_takes_over_while_the_question_stands(self):
        """The plan was to take it out. What counts is what it starts when the yes has come."""
        self.enters("cursor")
        plan = uninstall.look(self.dirs)
        self.assertEqual([one.agent for one in plan.entered.goes], ["cursor"])
        self.entered_by_another("cursor")
        file = self.home / FILES["cursor"]
        before, terminal = file.read_bytes(), mock.Mock()
        with contextlib.chdir(self.here):
            self.assertEqual(uninstall._remove(plan, False, False, terminal), 0)
        self.assertEqual(file.read_bytes(), before)
        self.assertEqual([one.agent for one in connect.entries(self.dirs)], ["cursor"])
        said = "".join(call.args[0] for call in terminal.say.mock_calls)
        self.assertIn(f"starts another JobOS, that of {THEIRS}, and stays for that one.", said)

    def test_the_list_goes_once_the_person_has_taken_out_the_entry_of_the_other_jobos(self):
        self.entered_by_another("cursor")
        (self.home / FILES["cursor"]).write_text(SETTINGS["cursor"], encoding="utf-8")
        _, out, _ = self.uninstall("--yes")
        self.assertNotIn("AI agents", out)
        self.assertEqual((self.became, self.dirs.state.exists()), (TOOL, False))

    def test_one_whose_agent_has_lost_its_command_until_it_is_taken_out_by_hand(self):
        file = self.enters("codex")
        self.agent_commands.clear()
        said = (f"The entry `jobos-acme` cannot be taken out of the settings of Codex, {file}. The "
                "command `codex`, with which Codex changes its settings, was not found. To take it "
                f"out yourself, take `jobos-acme` under `mcp_servers` out of {file}.")
        status, out, _ = self.uninstall("--yes")
        plan, _, end = out.partition(NOT_WHOLLY)
        self.assertIn(f"\n{said}\n", plan)
        self.assertEqual(self.group(end.splitlines(), "Could not be removed:"), [
            said, "The tool stays, so that `jobos uninstall` can go on once what is named here is "
                  f"put right. `{self.uvs_line}` removes it without that."])
        self.assertEqual(self.group(end.splitlines(), "Kept:"), [self.list_stays()])
        self.assertEqual((status, self.became, "jobos-acme" in self.servers("codex")),
                         (1, [], True))
        file.write_text(SETTINGS["codex"], encoding="utf-8")
        self.ends()
        self.assertEqual((self.became, self.dirs.state.exists()), (TOOL, False))

    def test_one_that_the_agents_own_command_does_not_take_out(self):
        file = self.enters("gemini")
        os.environ["FAKE_AGENT"] = "fails"
        left = self.group(self.ends(status=1), "Could not be removed:")
        self.assertEqual(left[0], (
            f"The entry `jobos-acme` could not be taken out of the settings of Gemini CLI, {file}. "
            "`gemini mcp remove` failed: the disk is on fire, and the entry is still there. To take "
            "it out yourself, run `gemini mcp remove --scope user jobos-acme`."))
        self.assertEqual((self.became, len(connect.entries(self.dirs))), ([], 1))
        del os.environ["FAKE_AGENT"]
        self.assertIn(self.out("gemini"), self.group(self.ends(), "Removed:"))
        self.assertEqual(self.became, TOOL)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_all_of_them_where_a_link_stands_in_the_place_of_the_list(self):
        """To take one out is to change the list, and what a link leads to is the person's."""
        file, listed = self.enters("cursor"), connect.entries_file(self.dirs)
        there = self.tmp / "mine.json"
        listed.rename(there)
        listed.symlink_to(there)
        before = file.read_bytes(), there.read_bytes()
        said = (f"The entry `jobos-acme` stays in the settings of Cursor (Grok Build), {file}: "
                f"taking it out changes JobOS's list of its entries, and {listed} is a link. `jobos "
                "disconnect acme cursor` takes it out.")
        status, out, _ = self.uninstall("--yes")
        plan, _, end = out.partition(NOT_WHOLLY)
        self.assertIn(f"\n{said}\n", plan)
        self.assertIn(said, self.group(end.splitlines(), "Could not be removed:"))
        self.assertEqual((status, self.became), (1, []))
        self.assertEqual((file.read_bytes(), there.read_bytes()), before)
        self.assertTrue(listed.is_symlink())

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_where_nothing_else_can_go_it_is_said_what_comes_first(self):
        """The state directory is on another disk, with a link in its place, and uv has no tool."""
        self.enters("cursor")
        self.dirs.state.rename(self.tmp / "disk")
        self.dirs.state.symlink_to(self.tmp / "disk")
        (self.prefix / "uv-receipt.toml").unlink()
        status, out, _ = self.uninstall(answers=["y"])
        self.assertEqual((status, self.asked), (1, []))
        self.assertTrue(out.startswith("Nothing of JobOS can be removed from this computer now.\n"))
        self.assertIn(f"and {self.dirs.state} is a link. `jobos disconnect acme cursor` takes it "
                      "out.\n", out)
        self.assertTrue(out.endswith("Nothing was removed. Once what stands above is put right, "
                                     "`jobos uninstall` goes on.\n"), out)

    def test_all_of_them_and_the_tool_where_the_list_is_damaged(self):
        """The entries start this JobOS, and nothing else tells where they are."""
        self.enters("cursor")
        file = connect.entries_file(self.dirs)
        ours = json.loads(file.read_text(encoding="utf-8"))
        for held, why in (("[{", ", cannot be used: it does not hold a list."),
                          (json.dumps([ours[0] | {"agent": "another"}]),
                           ", has something on it that this JobOS does not know.")):
            with self.subTest(held):
                file.write_text(held, encoding="utf-8")
                said = (f"JobOS's list of its entries in AI agents, {file}{why} Take the entries "
                        "whose names begin with `jobos-` out of the settings of your AI agents "
                        "yourself, and then delete the list.")
                _, out, _ = self.uninstall(answers=["n"])
                self.assertIn(said, out)
                lines = self.ends(status=1)
                left = self.group(lines, "Could not be removed:")
                self.assertEqual(left[0], said)
                self.assertTrue(left[1].startswith(
                    "The tool stays, so that `jobos uninstall` can go on once what is named here "
                    "is put right. "), left)
                self.assertIn(self.list_stays(), self.group(lines, "Kept:"))
                self.assertEqual((self.became, file.read_text(encoding="utf-8")), ([], held))
                self.assertIn("jobos-acme", self.servers("cursor"))
        file.unlink()
        self.leaves_a_log()
        self.ends()
        self.assertEqual(self.became, TOOL)

    @unittest.skipUnless(os.name == "posix" and os.geteuid(), "the rights of a directory")
    def test_the_list_alone_where_its_directory_takes_no_change(self):
        """The entry is out then, and the summary does not say that it is not."""
        self.enters("cursor")
        self.dirs.state.chmod(0o500)
        self.addCleanup(lambda: self.dirs.state.exists() and self.dirs.state.chmod(0o700))
        lines = self.ends(status=1)
        self.assertIn(self.out("cursor"), self.group(lines, "Removed:"))
        left = self.group(lines, "Could not be removed:")
        self.assertTrue(left[0].startswith(f"{connect.entries_file(self.dirs)} stays, because the "
                                           "system does not let it be removed from its directory: "),
                        left)
        self.assertNotIn("jobos-acme", " ".join(left))
        self.dirs.state.chmod(0o700)
        _, out, _ = self.uninstall("--yes")
        self.assertNotIn("jobos-acme", out)
        self.assertEqual(self.became, TOOL)


if __name__ == "__main__":
    unittest.main()
