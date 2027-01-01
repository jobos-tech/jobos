"""What `jobos update` finds before it changes anything, what it says of it, and its journal."""

import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from jobos import autostart, files, update
from tests.care_update_support import NEW, OLD, PIDS, SYSTEMS, Computer
from tests.documents import read

PROGRAM = update.program
PROGRAMS = update._programs
"""The functions themselves, in whose place the fixture puts stand-ins."""

OTHER_MEANS = (" After an update by other means, `jobos update --finish` brings everything that "
               "runs or was copied from JobOS in line with it.\n")


class Look(Computer):
    """How each role stands, on each of the three systems."""

    def role(self, role="client"):
        before = self.standing()
        found = update.look(self.dirs)
        self.assertEqual(self.standing(), before, "the look changed something")
        self.assertEqual((found.installed, found.uv, found.of_uv), (self.installed, self.uv, True))
        return found.roles[role]

    def test_a_role_that_its_entry_started(self):
        for system in SYSTEMS:
            for role in autostart.ROLES:
                with self.on(system), self.subTest(role):
                    self.entry(role)
                    self.starts(role, jobos=OLD)
                    self.assertEqual(self.role(role),
                                     update.Role(True, OLD, True, True, PIDS[role], None))
                    self.forget()

    def test_a_role_that_a_person_started(self):
        """Beside its entry or without one. On a Mac launchd keeps the agent loaded after its
        program has ended well, so that it is loaded says nothing about the role that runs."""
        for system in SYSTEMS:
            for entry in (True, False):
                with self.on(system), self.subTest(entry=entry):
                    if entry:
                        self.entry("client")
                        self.loaded.add("client")
                    self.starts("client", by="hand", jobos=OLD)
                    self.assertEqual(self.role(),
                                     update.Role(True, OLD, entry, False, PIDS["client"], None))
                    self.forget()

    def test_a_role_that_does_not_run(self):
        for system in SYSTEMS:
            for entry in (True, False):
                with self.on(system), self.subTest(entry=entry):
                    if entry:
                        self.entry("client")
                    self.starts("client", jobos=OLD)
                    self.ends("client")         # what it wrote about itself is there still
                    self.assertEqual(self.role(),
                                     update.Role(False, None, entry, False, None, None))
                    self.forget()

    def test_an_entry_that_is_switched_off_has_started_the_role_that_runs(self):
        """As after `systemctl --user disable`, which does not end the unit."""
        self.entry("client", switched_on=False)
        self.starts("client", jobos=OLD)
        self.assertEqual(self.role(), update.Role(True, OLD, True, True, PIDS["client"], None))

    def test_a_role_that_does_not_say_from_which_jobos_it_runs(self):
        self.entry("client")
        self.starts("client")
        files.write_json(self.told_by("client"), {"pid": PIDS["client"]})
        self.assertIsNone(self.role().jobos)

    def test_where_the_registry_is_refused_no_entry_is_known(self):
        with self.on("win32"):
            self.starts("client", by="hand")
            self.registry.refuses = True
            self.assertEqual((self.role().runs, self.role().entry), (True, False))

    def test_a_system_without_a_start_at_login(self):
        with self.on("sunos5"):
            self.starts("server", by="hand", jobos=OLD)
            self.assertEqual(self.role("server"),
                             update.Role(True, OLD, False, False, PIDS["server"], None))


class Uv(Computer):
    """uv is found as the install scripts find it."""

    def put(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / ("uv.cmd" if os.name == "nt" else "uv")
        path.write_text("", encoding="utf-8")
        path.chmod(0o755)
        return path

    def found(self):
        with mock.patch.object(update, "program", PROGRAM):
            [path] = update._uv() or [None]
        return path and Path(path)

    def test_the_path_comes_first_and_then_where_its_installer_puts_it(self):
        self.assertIsNone(self.found())
        in_the_home = self.put(self.home / ".local" / "bin")
        self.assertEqual(self.found(), in_the_home)
        elsewhere = self.put(self.tmp / "other bin")
        with mock.patch.dict(os.environ, {"XDG_BIN_HOME": str(elsewhere.parent)}):
            self.assertEqual(self.found(), elsewhere)
            on_the_path = self.put(self.bin)
            self.assertEqual(self.found(), on_the_path)

    def test_the_home_is_looked_into_where_the_named_directory_has_none(self):
        in_the_home = self.put(self.home / ".local" / "bin")
        with mock.patch.dict(os.environ, {"XDG_BIN_HOME": str(self.tmp / "empty")}):
            self.assertEqual(self.found(), in_the_home)


class Says(Computer):
    """What the command says before it changes anything."""

    def plan(self):
        return update._plan(update.look(self.dirs))

    def test_both_were_started_by_their_entries(self):
        for system in SYSTEMS:
            with self.on(system):
                self.set_up()
                self.assertEqual(self.plan(), (
                    f"JobOS {OLD} is installed. The server and the recorder run and were started "
                    "by their entries; both are started again after the update, and the recorder "
                    "stops for a moment."))

    def test_one_of_the_two(self):
        self.entry("server")
        self.starts("server")
        self.assertEqual(self.plan(), f"JobOS {OLD} is installed. The server runs and was started "
                                      "by its entry; it is started again after the update.")
        self.ends("server")
        self.entry("client")
        self.starts("client")
        self.assertEqual(self.plan(), (
            f"JobOS {OLD} is installed. The recorder runs and was started by its entry; it is "
            "started again after the update, and stops for a moment. The server does not run, and "
            "the update does not start it."))

    def test_a_role_that_a_person_started_is_left(self):
        self.set_up()
        self.starts("client", by="hand")
        self.assertEqual(self.plan(), (
            f"JobOS {OLD} is installed. The server runs and was started by its entry; it is "
            "started again after the update. The recorder runs and was started by hand, so it is "
            "left running: it goes on with the JobOS that it was started from until you start it "
            "again."))

    def test_nothing_runs(self):
        self.assertEqual(self.plan(), f"JobOS {OLD} is installed. Neither the server nor the "
                                      "recorder runs, and the update starts neither.")

    def test_only_a_server_is_here(self):
        """Nothing is said of a recorder that this computer does not have."""
        self.entry("server")
        self.starts("server", by="hand")
        self.assertNotIn("recorder", self.plan())


class Stops(Computer):
    """Where the update cannot go on it says why, and nothing has changed."""

    def refused(self, said):
        before = self.standing()
        code, out, err = self.run_command()
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, f"jobos: {said}")
        self.assertEqual(self.standing(), before, "something was changed")
        self.assertIsNone(self.journal())

    def test_without_uv(self):
        self.set_up()
        main = "https://raw.githubusercontent.com/jobos-tech/jobos/main"
        for system, line in (("linux", f"curl -LsSf {main}/install.sh | sh"),
                             ("darwin", f"curl -LsSf {main}/install.sh | sh"),
                             ("win32", f"irm {main}/install.ps1 | iex")):
            with self.on(system):
                self.uv = None
                self.refused("`uv`, with which JobOS is brought up to date, was not found: neither "
                             "on the PATH nor where its installer puts it. The install line "
                             "installs it, and brings JobOS up to date as well:\n"
                             f"    {line}\n" + OTHER_MEANS.lstrip())

    def test_the_install_lines_are_the_guides(self):
        for name in ("docs/install.md", "docs/update.md"):
            for line in update.INSTALL_LINES.values():
                with self.subTest(document=name, line=line):
                    self.assertIn(f"```\n{line}\n```", read(name))

    def test_a_jobos_that_is_no_tool_of_uvs(self):
        self.set_up()
        (self.tool / "uv-receipt.toml").unlink()
        self.refused(f"this JobOS was not installed with uv, whose receipt is not in {self.tool}. "
                     "Bring it up to date in the way in which it was installed. Nothing was "
                     "changed." + OTHER_MEANS)

    def test_a_tool_whose_receipt_uv_has_lost_is_the_install_lines_to_bring_back(self):
        """It lies where uv keeps it, and uv upgrades nothing without a receipt."""
        self.set_up()
        (self.tool / "uv-receipt.toml").unlink()
        main = "https://raw.githubusercontent.com/jobos-tech/jobos/main"
        for system, line in (("linux", f"curl -LsSf {main}/install.sh | sh"),
                             ("darwin", f"curl -LsSf {main}/install.sh | sh"),
                             ("win32", f"irm {main}/install.ps1 | iex")):
            with self.on(system), mock.patch.dict(os.environ,
                                                  {"UV_TOOL_DIR": str(self.tool.parent)}):
                self.refused("uv has lost its receipt of this JobOS, and upgrades nothing without "
                             "one. Nothing was changed. The install line installs JobOS anew:\n"
                             f"    {line}\n" + OTHER_MEANS.lstrip())
        (self.tool / "uv-receipt.toml").touch()
        with self.on("linux"), mock.patch.dict(os.environ, {"UV_TOOL_DIR": str(self.tool.parent)}):
            self.assertIsNone(update._hindrance(update.look(self.dirs), copy=False))

    def test_on_windows_a_program_of_another_kind_that_runs_from_the_directory_of_the_tool(self):
        """As an agent keeps one running that was given `jobos mcp`."""
        self.system = "win32"
        self.set_up()
        self.others = [(70, 50, str(self.tmp / "agent.exe")), (71, 70, self.python),
                       (72, 71, str(self.tmp / "python.exe"))]
        self.refused(
            "Windows cannot replace a program that runs, and from the directory of JobOS runs: "
            f"{self.python} (process 71). Nothing was changed. Close every AI agent that was given "
            "`jobos mcp`: it keeps a program of JobOS running for as long as it is open. Let a "
            "setup that is still at work come to its end, and end every other `jobos` command too. "
            "Then run `jobos update` again. Once its window asks for Enter, the agents can be "
            "opened again.\n")

    def test_on_windows_a_role_that_a_person_started(self):
        self.system = "win32"
        self.set_up()
        self.starts("client", by="hand")
        self.refused(
            "Windows cannot replace a program that runs, and from the directory of JobOS runs: "
            "the recorder, which was started by hand. Nothing was changed. `jobos client stop` "
            "ends the recorder. Then run `jobos update` again. Once its window asks for Enter, "
            "`jobos client run` starts the recorder again.\n")

    def test_on_windows_everything_that_is_in_the_way_is_named_at_once(self):
        self.system = "win32"
        self.set_up(by="hand")
        self.others = [(71, 50, self.python)]
        _, _, err = self.run_command()
        for part in ("the server, which was started by hand; the recorder, which was started by "
                     f"hand; {self.python} (process 71). ", "`jobos server stop` ends the server. "
                     "`jobos client stop` ends the recorder. Close every AI agent",
                     "Once its window asks for Enter, `jobos server run` starts the server again, "
                     "`jobos client run` starts the recorder again and the agents can be opened "
                     "again.\n"):
            self.assertIn(part, err)

    def test_elsewhere_neither_is_in_the_way(self):
        for system in ("linux", "darwin"):
            with self.on(system):
                self.set_up(by="hand")
                self.others = [(71, 50, self.python)]
                found = update.look(self.dirs)
                self.assertEqual((found.others, update._hindrance(found, copy=False)),
                                 ([], None))


class Others(Computer):
    """Which programs of the directory are neither this command's nor a role's."""

    def setUp(self):
        super().setUp()
        self.system = "win32"

    def found(self, *others):
        self.others = list(others)
        return update.look(self.dirs).others

    def test_this_command_and_the_roles_with_what_they_started_are_not_named(self):
        self.set_up()
        self.assertEqual(self.found(), [])

    def test_a_setup_that_started_the_roles_is_named_for_as_long_as_it_is_at_work(self):
        """It stands above them in the list, as the launcher of each does, and is no part of them:
        uv could not replace the program from which it runs."""
        self.set_up()
        self.starter = 82
        self.assertEqual(self.found((80, 50, str(self.bin / "jobos.exe")), (81, 80, self.python),
                                    (82, 81, str(self.tmp / "python.exe"))),
                         [f"{self.python} (process 81)"])

    def test_every_launcher_of_a_role_belongs_to_it(self):
        """One that was started in a terminal by the program of the tool's own directory."""
        self.set_up()
        self.starter = 90
        self.assertEqual(self.found((90, 50, str(self.tool / "Scripts" / "jobos.exe"))), [])

    def test_what_a_role_left_behind_is_named(self):
        """A role that has ended keeps no program out of the list."""
        self.set_up()
        self.ends("client")
        left = str(self.tool / "Scripts" / "pythonw.exe")
        number = PIDS["client"] + 2000
        self.assertEqual(self.found((number, PIDS["client"], left)),
                         [f"{left} (process {number})"])

    def test_only_what_lies_in_the_directory_counts_however_it_is_spelled(self):
        beside = str(self.tool.with_name("jobos-of-another") / "python.exe")
        around = str(self.home / "another" / ".." / "uv tools" / "jobos" / "python.exe")
        self.assertEqual(self.found((71, 50, beside), (72, 50, None), (73, 50, around)),
                         [f"{around} (process 73)"])

    def test_numbers_that_windows_gave_out_again_make_no_endless_line(self):
        """The process that started one can have ended, and its number be a later one's."""
        self.assertEqual(self.found((71, 72, self.python), (72, 71, str(self.tmp / "a.exe"))),
                         [f"{self.python} (process 71)"])

    @unittest.skipUnless(sys.platform == "win32", "asks Windows for its processes")
    def test_windows_tells_the_programs_that_run_with_who_started_them(self):
        child = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
        try:
            listed = {pid: (parent, path) for pid, parent, path in PROGRAMS()}
            parent, path = listed[child.pid]
        finally:
            child.communicate(b"\n", timeout=30)
        self.assertEqual(parent, os.getpid())
        self.assertTrue(os.path.samefile(path, sys.executable), path)


class Journal(Computer):
    """What is written down before anything is changed."""

    def test_it_names_what_was_found_and_the_roles_that_the_update_ends(self):
        self.set_up()
        self.starts("client", by="hand", jobos=OLD)
        found = update.look(self.dirs)
        self.assertEqual(update._begin(self.dirs, found, found.by_entry), self.journal())
        self.assertEqual(self.journal(), {
            "jobos": OLD, "command": None, "copy_records": False, "ends": {"server": None},
            "roles": {role: state._asdict() for role, state in found.roles.items()}})

    def test_it_is_for_the_account_alone(self):
        update._begin(self.dirs, update.look(self.dirs), [])
        if os.name == "posix":
            self.assertEqual(update.journal_file(self.dirs).stat().st_mode & 0o777, 0o600)
        self.assertEqual(update.journal_file(self.dirs), self.dirs.state / "update.json")

    def test_a_role_that_an_earlier_update_ended_is_the_next_ones_to_start(self):
        """That role does not run, and an update starts none that did not run before it. The
        earlier journal says that it did."""
        self.set_up()
        self.ends("client")
        files.write_json(update.journal_file(self.dirs), {
            "jobos": OLD, "ends": {"client": 1000.5, "server": 1001.5, "another": 7}})
        found = update.look(self.dirs)
        self.assertEqual((found.roles["client"].ended, found.roles["server"].ended), (1000.5, None))
        self.assertIn("The recorder was ended by an update that did not come to its end; it is "
                      "started again after this one.", update._plan(found))
        update._begin(self.dirs, found, found.by_entry)
        self.assertEqual(self.journal()["ends"], {"server": None, "client": 1000.5})

    def test_a_role_that_an_earlier_update_did_not_end_is_no_matter_of_the_next(self):
        self.entry("client")
        files.write_json(update.journal_file(self.dirs), {"jobos": OLD, "ends": {"client": None}})
        found = update.look(self.dirs)
        update._begin(self.dirs, found, found.by_entry)
        self.assertEqual(self.journal()["ends"], {})

    def test_a_file_that_is_no_journal_is_none(self):
        for held in ([], {}, {"ends": []}, {"ends": None}, "text"):
            with self.subTest(held):
                files.write_json(update.journal_file(self.dirs), held)
                self.assertIsNone(update.read_journal(self.dirs))
                self.assertIsNone(update.look(self.dirs).roles["client"].ended)
        files.write_json(update.journal_file(self.dirs), {"jobos": NEW, "ends": {
            "client": "a moment", "server": 5, "another": 6}})
        self.assertEqual(update.read_journal(self.dirs), {"jobos": NEW, "ends": {"server": 5}})


if __name__ == "__main__":
    unittest.main()
