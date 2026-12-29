"""`jobos uninstall` on an account with another JobOS that has the entry for a role of the same
home: all that the two share stays with that one, and this one takes along what it alone has."""

import contextlib
import unittest
from pathlib import Path
from unittest import mock

from jobos import autostart, connect, hermes, uninstall, update
from jobos.client import icon, icon_windows, pairing
from jobos.client.reader import browser
from jobos.client.reader import run as reader_run
from jobos.client.recorder import macos
from tests.care_uninstall_support import RunKeys
from tests.connect_support import SETTINGS
from tests.test_care_uninstall_tool import NOT_WHOLLY, Ends

STAYS = " What it shares with another one stays."

NOUN = {"client": "recorder", "server": "server", "icon": "icon"}


class Another(Ends):
    """Two JobOS of one account with one home, each with a Python of its own."""

    def setUp(self):
        super().setUp()
        python = self.tmp / "it's here" / "jobos" / "bin" / "python3"
        self.theirs = str(python)
        # On Windows an entry names the Python that opens no window.
        self.named = str(python.with_name("pythonw.exe") if self.SYSTEM == "win32" else python)
        self.have = {self.named}
        self.registry = RunKeys()
        self.place = self.home / "Applications" / "JobOS.app"
        self.programs |= {"tccutil", "defaults", "chrome-use"}
        for change in (
                mock.patch.object(update, "_has_jobos", lambda python: python in self.have),
                mock.patch.object(autostart, "_winreg", lambda: self.registry),
                mock.patch.object(autostart, "_detached"),
                mock.patch.object(macos, "app_dirs", lambda: (
                    self.place.parent, self.tmp / "Applications of the Mac")),
                mock.patch.object(macos, "allowed")):
            self.enterContext(change)
        self.chrome = self.enterContext(mock.patch.object(browser, "ChromeUse"))
        self.stopped = self.enterContext(mock.patch.object(uninstall, "_stop", return_value=[]))

    def entry_of(self, python, role):
        """The entry for a role as the JobOS of this Python writes it."""
        with mock.patch.object(autostart, "_python", lambda: python):
            return self.entry(role)

    def everything(self, *theirs):
        """A home with all that JobOS keeps, and what lies outside it. The other JobOS has the
        entries for these roles, which run, and this one those for the rest, which do not."""
        self.server_is_here()
        self.paired()
        self.recording()
        self.bookkeeping()
        self.agent()
        reader_run.switch_on(self.dirs, ["You"])
        self.put(self.temp / "jobos-play-1773483300-ab_9xy01.mp4", 300)
        if self.SYSTEM == "darwin":
            self.app(self.place)
        for role in uninstall.ROLES:
            self.entry_of(self.theirs if role in theirs else self.python, role)
        self.runs(*theirs)

    def runs(self, *roles):
        self.listed = [uninstall.Process(at, 1, role, self.dirs)
                       for at, role in enumerate(roles, 11)]

    def files_there(self):
        """What each file of the account holds, with the values of the registry."""
        found = {path: held for path, (*_, held) in self.all_there().items()
                 if not Path(path).is_dir()}
        return {**found, **{(key, name): value for key, values in self.registry.keys.items()
                            for name, value in values.items()}}

    def entry_file(self, role):
        """What `files_there` has the entry for a role under."""
        way = autostart._way(role)
        return ((autostart.RUN_KEY, way.name) if self.SYSTEM == "win32" else str(way.path))

    def assert_the_tool_goes(self, out):
        """uv removes it, or on Windows the line that the person runs at the end."""
        if self.SYSTEM == "win32":
            self.assertTrue(out.endswith(" tool uninstall jobos\n"), out)
        self.assertEqual(self.became,
                         [] if self.SYSTEM == "win32" else [["tool", "uninstall", "jobos"]])

    def shared(self, *theirs):
        """What the plan names as that of the other JobOS, which has these roles."""
        several, nouns = len(theirs) > 1, uninstall._and(f"the {NOUN[role]}" for role in theirs)
        *before, last = [str(one) for one in uninstall._three(self.dirs)]
        size = uninstall.describe.size(uninstall._size(uninstall._files_in(self.place)))
        return [
            f"{nouns}, which {'run' if several else 'runs'} now, and what starts "
            f"{'them' if several else 'it'} at login",
            "the recordings, the records, the settings and the pairing, with everything else in "
            f"{', '.join(before)} and {last}",
            f"the plugin in the Hermes agent at {self.agents}",
            "the tab of the reader of chats in Chrome",
            *(["the application JobOS.app, with what macOS allows it and what it has noted, "
               f"{size} in {self.place.parent}"] if self.SYSTEM == "darwin" else []),
            f"copies of recordings that were made to be played, 300 bytes in {self.temp}"]


class Tests:
    """What holds on each of the three systems."""

    def test_nothing_that_the_two_share_goes_whatever_is_typed(self):
        self.everything("client", "server")
        before, calls = self.files_there(), self.changes()
        for words, answers in ((["--yes"], None), (["--yes", "--delete-data"], None), ([], ["y"]),
                               (["--delete-data"], ["y"]), ([], ["y", "y"])):
            with self.subTest(words=words, answers=answers):
                self.became.clear()
                status, out, err = self.uninstall(*words, answers=answers)
                self.assertEqual((status, err), (0, ""), out)
                self.assertEqual(self.files_there(), before)
                self.assertEqual(self.changes(), calls)
                self.assertEqual(len(self.asked), 0 if answers is None else 1)
                self.assert_the_tool_goes(out)
        self.stopped.assert_not_called()
        self.chrome.assert_not_called()

    def test_the_plan_names_what_stays_with_the_path_of_the_other(self):
        self.everything("client", "server")
        status, out, _ = self.uninstall(answers=["n"])
        lines = out.splitlines()
        self.assertEqual(status, 1)
        self.assertEqual(lines[0], "This JobOS will be removed from this computer:")
        self.assertTrue(lines[1].startswith("  JobOS itself, the tool `jobos` of uv"), lines[1])
        self.assertEqual(lines[2], f"This stays for the other JobOS, that of {self.named}:")
        shared = [f"  {one}" for one in self.shared("client", "server")]
        self.assertEqual(lines[3:3 + len(shared)], shared)
        self.assertTrue(lines[3 + len(shared)].startswith("Not JobOS's to remove: uv, "), lines)
        self.assertEqual(self.asked, ["Remove this JobOS: the tool? [y/N] "])

    def test_the_end_names_it_too(self):
        self.everything("client", "server")
        _, out, _ = self.uninstall("--yes")
        lines = out.splitlines()
        first = ("This JobOS is removed from this computer, but for its tool, which "
                 f"{'the last line removes' if self.SYSTEM == 'win32' else 'uv removes now'}.")
        self.assertEqual(self.group(lines[lines.index(first + STAYS):], "Kept:"), [
            f"This stays for the other JobOS, that of {self.named}: "
            f"{'; '.join(self.shared('client', 'server'))}."])
        self.assertNotIn("Removed:", lines)
        self.assertNotIn("What the system keeps:", lines)

    def test_what_uv_is_followed_by_speaks_of_this_jobos_alone(self):
        self.everything("client", "server")
        self.uninstall("--yes")
        self.assertEqual(self.gone, [] if self.SYSTEM == "win32" else [f"This {uninstall.GONE}"])

    def own_role_goes(self, own, theirs):
        self.everything(theirs)
        before, known = self.files_there(), pairing.load(self.dirs)
        how = autostart._way(own).how
        status, out, err = self.uninstall("--yes", "--delete-data")
        self.assertEqual((status, err), (0, ""), out)
        del before[self.entry_file(own)]
        self.assertEqual(self.files_there(), before)
        self.assertEqual(pairing.load(self.dirs), known)
        lines = out.splitlines()
        self.assertEqual(lines[1], f"  what starts the {NOUN[own]} at login")
        self.assertIn(f"This stays for the other JobOS, that of {self.named}:", lines)
        self.assertIn(f"  {self.shared(theirs)[0]}", lines)
        self.assertIn(f"The {NOUN[own]} ends with this JobOS. `jobos {own} autostart on` of the "
                      "other one starts it again.", lines)
        self.assertEqual(self.group(lines, "Removed:"), [
            f"Nothing starts the {NOUN[own]} at login any more: {how} is removed."])
        self.assert_the_tool_goes(out)

    def test_a_recorder_of_its_own_goes_and_the_pairing_stays(self):
        self.own_role_goes("client", "server")

    def test_a_server_of_its_own_goes_and_its_records_stay(self):
        self.own_role_goes("server", "client")

    def test_a_role_of_its_own_that_does_not_end_keeps_the_tool(self):
        self.everything("client")
        self.runs("client", "server")
        before = self.files_there()
        status, out, _ = self.uninstall("--yes")
        lines = out.splitlines()
        self.assertEqual((status, self.became), (1, []))
        self.assertIn(NOT_WHOLLY, lines)
        left = self.group(lines, "Could not be removed:")
        self.assertTrue(left[0].startswith("The server still runs. "), left)
        self.assertTrue(left[1].startswith("The tool stays, so that `jobos uninstall` can go on"))
        del before[self.entry_file("server")]
        self.assertEqual(self.files_there(), before)
        self.assertEqual([call.args[0] for call in self.stopped.mock_calls], ["server"])

    def test_the_plan_says_that_the_data_is_not_deleted(self):
        said = ("The recordings, the records and the settings are not deleted, although "
                "`--delete-data` was typed, because the other JobOS uses them. Its own `jobos "
                "uninstall` asks about them.")
        self.everything("client", "server")
        self.assertIn(said, self.uninstall("--delete-data", answers=["n"])[1].splitlines())
        self.assertNotIn("--delete-data", self.uninstall(answers=["n"])[1])

    def test_where_the_tool_is_to_stay_nothing_goes(self):
        self.everything("client", "server")
        before = self.files_there()
        status, out, err = self.uninstall("--keep-tool", answers=["y"])
        self.assertEqual((status, err, self.asked, self.became), (0, "", [], []))
        self.assertTrue(out.startswith(
            "Nothing of this JobOS runs on this computer or starts at login.\n"
            f"This stays for the other JobOS, that of {self.named}:\n"), out)
        self.assertTrue(out.endswith("\nNothing was removed.\n"), out)
        self.assertEqual(self.files_there(), before)

    def test_a_tool_that_another_home_uses_stays_for_that_one(self):
        self.everything("client", "server")
        with self.copy(self.tmp / "another copy"):
            self.entry("client")
        before = self.files_there()
        status, out, err = self.uninstall("--yes")
        self.assertEqual((status, err, self.became), (0, "", []))
        lines = out.splitlines()
        [at] = [at for at, line in enumerate(lines)
                if line.startswith(f"This stays for the JobOS in {self.tmp / 'another copy'} (")]
        self.assertTrue(lines[at + 1].startswith("  JobOS itself, the tool `jobos` of uv"))
        self.assertEqual(lines[at + 2:], ["Nothing was removed."])
        self.assertEqual(self.files_there(), before)

    def test_one_that_breaks_off_keeps_the_tool_to_go_on_with(self):
        self.everything("client")
        before = self.files_there()
        for broken, said in ((KeyboardInterrupt(), "The command was ended before it was done. "),
                             (OSError(5, "Input/output error"),
                              "The command could not go on: Input/output error. ")):
            with self.subTest(broken), \
                    mock.patch.object(uninstall, "_end_roles", side_effect=broken):
                status, out, _ = self.uninstall("--yes")
                self.assertEqual((status, self.became), (1, []))
                self.assertEqual(self.group(out.splitlines(), "Could not be removed:"), [
                    f"{said}Run again, `jobos uninstall` removes what is still there."])
                self.assertEqual(self.files_there(), before)

    def test_an_entry_whose_python_is_gone_or_has_no_jobos_goes_as_this_ones(self):
        self.everything("client", "server")
        self.recording().unlink()       # it would be offered to the server first
        self.listed = []
        self.have.clear()
        status, out, err = self.uninstall("--yes", "--delete-data")
        self.assertEqual((status, err), (0, ""), out)
        self.assertTrue(out.startswith("JobOS will be removed from this computer:\n"), out)
        self.assertNotIn("other JobOS", out)
        for role in uninstall.ROLES:
            self.assertFalse(autostart._way(role).exists())
        self.assertEqual([one for one in uninstall._three(self.dirs) if one.exists()], [])
        self.assertEqual(hermes.known_agents(self.dirs), [])

    def test_a_role_that_the_other_takes_over_while_the_question_stands_is_left(self):
        """A person can think about the question for as long as they want."""
        self.everything()
        self.runs("client")
        plan = uninstall.look(self.dirs)
        self.assertEqual(plan.other, "")
        for role in uninstall.ROLES:
            self.entry_of(self.theirs, role)
        before, terminal = self.files_there(), mock.Mock()
        with contextlib.chdir(self.here):
            self.assertEqual(uninstall._remove(plan, True, False, terminal), 1)
        after = self.files_there()
        for role in uninstall.ROLES:
            self.assertEqual(after[self.entry_file(role)], before[self.entry_file(role)])
        self.assertIsNotNone(pairing.load(self.dirs))
        self.assertTrue((self.dirs.data / "server.db").exists())
        self.stopped.assert_not_called()
        self.assertEqual(self.became, [])
        said = [call.args[0] for call in terminal.say.mock_calls]
        self.assertEqual(said.count(
            f"  The entry for the recorder starts another JobOS now, that of {self.named}. So the "
            "recorder is left as it is, and all that it uses stays."), 1, said)


    def test_the_records_of_a_server_that_the_other_takes_over_then_stay(self):
        """No recorder keeps them here by running on."""
        self.server_is_here()
        self.entry("server")
        plan = uninstall.look(self.dirs)
        self.entry_of(self.theirs, "server")
        before = self.files_there()
        with contextlib.chdir(self.here):
            self.assertEqual(uninstall._remove(plan, True, False, mock.Mock()), 1)
        self.assertEqual((self.files_there(), self.became), (before, []))

    def test_an_entry_of_the_other_is_none_that_this_command_removes(self):
        self.everything("client")
        roles = uninstall.look(self.dirs).roles
        self.assertEqual({role.name: (bool(role.entry), role.other) for role in roles},
                         {"client": (False, self.named), "server": (True, "")})


    def test_the_entry_of_each_in_an_ai_agent_goes_or_stays_with_its_jobos(self):
        """All in one plan. That of this JobOS would start nothing once the tool is gone, and the
        other one goes on with its own, which it finds by the list that is in the home."""
        self.everything("client", "server")
        with mock.patch.object(self, "python", self.theirs):
            theirs = self.enters("cursor")
        mine = self.enters("vscode")
        self.have.add(self.theirs)
        before = self.files_there()
        status, out, err = self.uninstall("--yes", "--delete-data")
        self.assertEqual((status, err), (0, ""), out)
        lines = out.splitlines()
        self.assertEqual(lines[:2], [
            "This JobOS will be removed from this computer:",
            f"  the entry `jobos-acme` in the settings of VS Code, {mine}"])
        shared = [f"  {one}" for one in self.shared("client", "server")]
        at = lines.index(f"This stays for the other JobOS, that of {self.named}:")
        self.assertEqual(lines[at + 1:at + 1 + len(shared)], shared)
        stays = (f"The entry `jobos-acme` in the settings of Cursor (Grok Build), {theirs}, starts "
                 f"another JobOS, that of {self.theirs}, and stays for that one. To take it out, "
                 f"take `jobos-acme` under `mcpServers` out of {theirs}.")
        self.assertIn(stays, lines)
        self.assertEqual(self.group(lines, "Removed:"), [
            f"The entry `jobos-acme` is out of the settings of VS Code, {mine}. VS Code has the "
            "tools of JobOS until it is started anew."])
        self.assertEqual(self.group(lines, "Kept:")[0], stays)
        after, listed = self.files_there(), str(connect.entries_file(self.dirs))
        self.assertEqual({path for path in before if after.get(path) != before[path]},
                         {str(mine), listed})
        self.assertEqual(mine.read_text(encoding="utf-8"), SETTINGS["vscode"])
        self.assertEqual([one.agent for one in connect.entries(self.dirs)], ["cursor"])
        self.assert_the_tool_goes(out)

    def test_an_entry_of_its_own_that_cannot_be_taken_out_keeps_the_tool(self):
        self.everything("client", "server")
        file = self.enters("cursor")
        file.write_text("{", encoding="utf-8")
        status, out, _ = self.uninstall("--yes")
        self.assertEqual((status, self.became), (1, []))
        lines = out.splitlines()
        left = self.group(lines, "Could not be removed:")
        self.assertTrue(left[0].startswith("The entry `jobos-acme` cannot be taken out of the "
                                           "settings of Cursor (Grok Build), "), left)
        self.assertIn(left[0], lines)       # which is the plan, where nothing is indented
        self.assertEqual([one.agent for one in connect.entries(self.dirs)], ["cursor"])


class OnLinux(Tests, Another):
    SYSTEM, TOOLS = "linux", ("systemctl", "loginctl")

    def test_an_entry_that_can_be_the_persons_own_keeps_the_tool(self):
        """Nothing tells what it starts, so it can need the tool."""
        self.everything("client")
        autostart._way("server").path.write_text("[Service]\nExecStart=/x/mine\n",
                                                 encoding="utf-8")
        before = self.files_there()
        status, out, _ = self.uninstall("--yes")
        self.assertEqual((status, self.became), (1, []))
        self.assertTrue(out.startswith("Nothing of this JobOS can be removed from this computer "
                                       "now.\nThis stays for the other JobOS, "), out)
        self.assertIn("The systemd user unit jobos-server.service does not run the server as JobOS "
                      "has it run, so it can be yours and is left as it is.", out)
        self.assertNotIn("The server ends with this JobOS", out)
        self.assertIn("\nNothing was removed. Once what stands above is put right, `jobos "
                      "uninstall` goes on.\n", out)
        self.assertEqual(self.files_there(), before)

    def test_a_link_that_leads_to_no_unit_of_this_home_goes_with_this_one(self):
        self.everything("client")
        unit = autostart._way("server").path
        unit.unlink()
        before = self.files_there()
        link = unit.parent / "default.target.wants" / unit.name
        link.parent.mkdir(exist_ok=True)
        link.symlink_to(f"../{unit.name}")
        status, out, _ = self.uninstall("--yes")
        self.assertEqual((status, self.files_there()), (0, before), out)
        plan, _, end = out.partition("This stays for the other JobOS, ")
        self.assertIn(f"  the link {link.name}, with which systemd started the server at login",
                      plan)
        self.assertIn(f"  {link} is removed. ", end)


class OnAMac(Tests, Another):
    SYSTEM, TOOLS = "darwin", ("launchctl",)


class OnWindows(Tests, Another):
    SYSTEM, TOOLS = "win32", ()

    def test_a_registry_that_does_not_tell_takes_the_entry_for_this_ones(self):
        """As `jobos uninstall` takes one to be there where it cannot look."""
        self.everything("client", "server")
        with mock.patch.object(autostart._RunKey, "value", side_effect=PermissionError(13, "no")):
            self.assertEqual(uninstall.look(self.dirs).other, "")

    def test_the_name_of_the_icon_in_the_registry_stays_too(self):
        self.everything("client", "server")
        key = icon_windows.name_key()
        self.registry.keys[key] = {"DisplayName": "JobOS"}
        _, out, _ = self.uninstall("--yes")
        self.assertIn(f"\n  the registry key HKCU\\{key}, which has Windows sign the icon's "
                      "notifications as JobOS's\n", out)
        self.assertEqual(self.registry.keys[key], {"DisplayName": "JobOS"})


class TheIcon(Another):
    """It is a third role, whose entry can be the one's or the other's as well."""

    SYSTEM, TOOLS = "darwin", ("launchctl",)

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.dict(icon._FACES, {"darwin": icon._of_the_application}))

    def test_that_of_the_other_stays(self):
        self.everything("client", "server")
        self.entry_of(self.theirs, "icon")
        self.runs("client", "server", "icon")
        before = self.files_there()
        status, out, _ = self.uninstall("--yes", "--delete-data")
        self.assertEqual((status, self.files_there()), (0, before), out)
        self.assertIn(f"\n  {self.shared('client', 'server', 'icon')[0]}\n", out)
        self.stopped.assert_not_called()
        self.assert_the_tool_goes(out)

    def test_one_of_its_own_goes_alone(self):
        self.everything("client", "server")
        self.entry("icon")
        before = self.files_there()
        status, out, _ = self.uninstall("--yes", "--delete-data")
        del before[self.entry_file("icon")]
        self.assertEqual((status, self.files_there()), (0, before), out)
        self.assertIn("The icon ends with this JobOS. `jobos client icon on` of the other one "
                      "starts it again.\n", out)
        self.assert_the_tool_goes(out)


if __name__ == "__main__":
    unittest.main()
