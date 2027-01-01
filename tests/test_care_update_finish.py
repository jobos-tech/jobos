"""`jobos update --finish`: what runs or was copied from JobOS is brought in line with the installed
one, and a step that fails leaves no role ended without a word."""

import contextlib
import json
import os
import shutil
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

from jobos import app_control, autostart, files, hermes, hermes_plugin, update
from jobos.client import cli as client_cli
from jobos.client.recorder import macos, macos_build
from jobos.server import engines, run, store
from tests.care_update_support import NEW, OLD, PIDS, SYSTEMS, Computer
from tests.test_about import receipt
from tests.test_app_control import ON, Policy
from tests.test_autostart_windows_switch import OFF
from tests.test_recorder_macos_build import Tools, with_a_shell
from tests.test_words import were_read

BOTH = ["end server", "end client", "start client", "start server"]

GOES_ON = ("jobos: the update is not finished. Once that is put right, `jobos update --finish` "
           "goes on from here.\n")

NEXT_LOGIN = " Its entry tries again at the next login."

PATH = os.environ.get("PATH", os.defpath)
"""Where the programs of this computer are, which the account of these tests does not see."""


class Finishing(Computer):
    """An account on which `jobos update` has done its first half: the journal is written, and
    another JobOS is installed than the one that runs."""

    def first_half(self):
        found = update.look(self.dirs)
        update._begin(self.dirs, found, found.by_entry, command=app_control.written())
        self.installed = NEW

    def updated(self):
        """Both roles run by their entries, and the first half of an update is done."""
        self.set_up()
        self.first_half()

    def how(self, role):
        return autostart._way(role).how

    def finish(self):
        """The command, which has to come to its end. Returns what it printed."""
        code, out, err = self.run_command("--finish")
        self.assertEqual((code, err), (0, ""))
        self.assertIsNone(self.journal(), "the journal is still there")
        return out

    def fails(self):
        """The command, which has to say that something failed. Returns its output and errors."""
        code, out, err = self.run_command("--finish")
        self.assertEqual(code, 1)
        self.assertTrue(err.endswith(GOES_ON), err)
        self.assertIsNotNone(self.journal(), "the journal is gone")
        return out, err.removesuffix(GOES_ON)

    def assert_in_line(self):
        """Both roles run from the installed JobOS, by their entries."""
        self.assertEqual(self.roles, {"server": "entry", "client": "entry"})
        for role in autostart.ROLES:
            self.assertEqual(files.read_json(self.told_by(role))["jobos"], self.installed, role)


class Command(Finishing):
    """The command `jobos` on a Windows that runs only programs that it trusts. The window of
    `jobos update` ends with this step, and that of `jobos words install` does as well."""

    def setUp(self):
        super().setUp()
        self.system, self.registry = "win32", Policy(ON)
        command = (self.bin / "jobos.exe").as_posix()
        (self.tool / "uv-receipt.toml").write_text(receipt(
            entrypoints=f'{{ name = "jobos", install-path = "{command}", from = "jobos" }}'),
            encoding="utf-8")
        self.enterContext(mock.patch.object(sys, "prefix", str(self.tool)))
        self.updated()
        (self.bin / "jobos.exe").touch()

    def there(self):
        return sorted(one.name for one in self.bin.glob("jobos*"))

    def test_one_that_uv_has_written_for_this_makes_room_for_files_that_windows_runs(self):
        self.finish()
        self.assertEqual(self.there(), ["jobos", "jobos.cmd"])

    def test_one_that_was_there_before_stays(self):
        """Windows keeps to what it has decided about it. uv writes none where the number of the
        version stays the same, and nobody has asked it where the finish is typed by hand."""
        self.finish()
        (self.bin / "jobos.exe").touch()
        self.ends("server")
        self.first_half()
        self.finish()
        self.assertEqual(self.there(), ["jobos", "jobos.cmd", "jobos.exe"], "uv wrote none")
        self.finish()
        self.assertEqual(self.there(), ["jobos", "jobos.cmd", "jobos.exe"], "typed by hand")
        self.first_half()
        self.older_journal()
        self.finish()
        self.assertEqual(self.there(), ["jobos", "jobos.cmd", "jobos.exe"], "nothing tells")

    def older_journal(self):
        """The journal is that of a JobOS which did not note the program."""
        journal = self.journal()
        del journal["command"]
        files.write_json(update.journal_file(self.dirs), journal)

    def test_a_command_that_cannot_be_made_good_is_said_and_every_role_runs_again(self):
        refused = OSError(28, "No space left on device", str(self.bin / "jobos.cmd"))
        with mock.patch.object(app_control, "renewed", side_effect=refused):
            _, err = self.fails()
        self.assertEqual(err, "jobos: the command `jobos` could not be made one that Windows "
                              f"runs: {update._refused(refused)}.\n")
        self.assert_in_line()
        self.finish()
        self.assertEqual(self.there(), ["jobos", "jobos.cmd"], "the journal lost what was there")


class EndsAndStarts(Finishing):
    """What the update may end and start, on each of the three systems."""

    def test_roles_that_their_entries_started_are_ended_and_started_once(self):
        for system in SYSTEMS:
            with self.on(system):
                self.updated()
                out = self.finish()
                self.assertEqual(self.events, BOTH)
                self.assert_in_line()
                self.assertEqual(out, (
                    f"Installed: JobOS {NEW}, in the place of {OLD}.\n"
                    "The server and the recorder were started again from the installed JobOS (the "
                    "recorder had stopped for 5 s, and the recording begins some seconds after its "
                    "start).\n"
                    f"Up to date already: {self.how('server')} and {self.how('client')}.\n"))
                self.forget()

    def test_one_role_alone(self):
        for role, said in (("server", "The server was started again from the installed JobOS.\n"),
                           ("client", "The recorder was started again from the installed JobOS (it "
                                      "had stopped for 5 s, and the recording begins some seconds "
                                      "after its start).\n")):
            with self.subTest(role):
                self.entry(role)
                self.starts(role)
                self.first_half()
                self.assertIn(f"\n{said}", self.finish())
                self.assertEqual(self.events, [f"end {role}", f"start {role}"])
                self.forget()

    def test_a_role_that_a_person_started_is_left_and_named(self):
        for system in SYSTEMS:
            for entry in (True, False):
                with self.on(system), self.subTest(entry=entry):
                    self.set_up(by="hand", entry=entry)
                    self.first_half()
                    out = self.finish()
                    self.assertEqual((self.events, self.roles),
                                     ([], {"server": "hand", "client": "hand"}))
                    for role, noun in (("server", "server"), ("client", "recorder")):
                        self.assertIn(f"The {noun} was started by hand and goes on with JobOS "
                                      f"{OLD}. To start it again from the installed one: `jobos "
                                      f"{role} stop`, then `jobos {role} run`.\n", out)
                    self.forget()

    def test_a_role_that_a_person_started_from_a_jobos_that_it_does_not_name(self):
        self.starts("client", by="hand")
        files.write_json(self.told_by("client"), {"pid": PIDS["client"]})
        self.assertIn("The recorder was started by hand and goes on with an older JobOS. ",
                      self.finish())

    def test_a_role_that_did_not_run_is_not_started(self):
        for system in SYSTEMS:
            with self.on(system):
                for role in autostart.ROLES:
                    self.entry(role)
                self.first_half()
                out = self.finish()
                self.assertEqual((self.events, self.roles), ([], {}))
                self.assertNotIn("started", out)
                self.forget()

    def test_a_role_that_was_ended_by_a_person_since_is_not_started(self):
        """As by `jobos client stop` in another terminal while uv fetched the newer JobOS."""
        self.updated()
        self.ends("client")
        self.finish()
        self.assertEqual(self.events, ["end server", "start server"])

    def test_an_entry_that_is_switched_off_stays_off(self):
        """Its role runs, as after `systemctl --user disable`, and is started again."""
        self.entry("client", text="[Unit]\nDescription=an older text\n", switched_on=False)
        self.starts("client")
        self.first_half()
        self.assertIn("\nThe recorder does not start when you log in: its entry is switched off. "
                      "`jobos client autostart on` switches it on again.\n", self.finish())
        self.assertEqual(self.events, ["end client", "reload", "start client"])
        self.assertEqual(self.enabled, set(), "the unit was enabled")

    def test_a_role_that_was_started_again_and_that_the_next_login_does_not_start_is_named(self):
        """Behind the sentence that it was started, and of that role alone."""
        noun = {"server": "server", "client": "recorder"}
        listed = {"server": "python.exe", "client": "JobOS"}
        """What macOS lists: the program of the entry, which for the recorder is the application."""
        why = {"linux": "its entry is switched off. `jobos {role} autostart on` switches it on "
                        "again.",
               "darwin": "{listed} is switched off in System Settings, under General, Login "
                         "Items. Switch it on there.",
               "win32": "it is switched off in Windows' settings, under Apps, Startup, where "
                        "Windows lists it as \"Python\". `jobos {role} autostart on` switches it "
                        "on again."}
        for system in SYSTEMS:
            for off in (["server"], ["client"], ["server", "client"]):
                with self.on(system), self.subTest(off=off):
                    self.updated()
                    for role in off:
                        self.enabled.discard(role)
                        self.registry.keys.setdefault(autostart.APPROVED_KEY, {})[
                            f"JobOS {role}"] = OFF
                    out = self.finish()
                    said = "".join(
                        f"The {noun[role]} does not start when you log in: "
                        f"{why[system].format(role=role, listed=listed[role])}\n" for role in off)
                    self.assertIn(f" seconds after its start).\n{said}Up to date already: ", out)
                    self.assertEqual(out.count("does not start"), len(off))
                    self.forget()

    def test_of_a_role_that_was_not_started_again_that_is_not_said(self):
        self.updated()
        self.enabled.clear()
        self.starts("client", by="hand", jobos=NEW)
        self.ends("server")
        self.assertNotIn("does not start", self.finish())

    def test_where_there_was_no_entry_there_is_none_afterward(self):
        for system in SYSTEMS:
            with self.on(system):
                self.set_up(by="hand", entry=False)
                self.first_half()
                self.finish()
                self.assertEqual([self.written(role) for role in autostart.ROLES], [None, None])
                self.forget()

    def test_an_entry_that_was_removed_while_its_role_was_ended_is_not_made_again(self):
        for system in SYSTEMS:
            with self.on(system):
                self.entry("client")
                self.starts("client")
                self.first_half()
                self.falls.add("client")
                self.fails()
                started = list(self.events)
                self.forget_entry("client")
                out = self.finish()
                self.assertEqual((self.events, self.roles), (started, {}))
                self.assertIsNone(self.written("client"))
                self.assertIn("The recorder was ended by the update, and nothing starts it at "
                              "login any more. So it was not started: `jobos client run` starts "
                              "it.\n", out)
                self.forget()

    def forget_entry(self, role):
        if self.system == "win32":
            self.registry.keys.clear()
        else:
            files.remove(autostart._way(role).path)

    def test_entries_of_an_older_jobos_are_written_anew_and_nothing_is_started_for_it(self):
        """Of a role that is started again, and of one that did not run."""
        older = {"linux": "[Unit]\nDescription=an older text\n", "win32": "pythonw.exe -m jobos",
                 "darwin": "<plist version='1.0'><dict/></plist>"}
        for system in SYSTEMS:
            with self.on(system):
                written = {}
                for role in autostart.ROLES:
                    self.entry(role)
                    written[role] = self.written(role)
                    self.entry(role, text=older[system])
                self.starts("server")
                self.first_half()
                out = self.finish()
                self.assertEqual({role: self.written(role) for role in autostart.ROLES}, written)
                self.assertEqual([event for event in self.events if event != "reload"],
                                 ["end server", "start server"])
                for role in autostart.ROLES:
                    self.assertIn(f"{autostart._capital(self.how(role))} was not as this JobOS "
                                  "writes it, and was written anew.\n", out)
                self.assertNotIn("Up to date already", out)
                self.forget()

    def test_the_recorder_is_ended_last_and_started_first(self):
        """And how long it had stopped counts neither the server's end nor its start."""
        self.updated()
        with mock.patch.object(update._Finish, "open_records", self.takes_a_minute):
            self.assertIn("(the recorder had stopped for 1 min, ", self.finish())
        self.assertEqual(self.events, BOTH)

    def takes_a_minute(self):
        self.now += 60

    def test_an_update_that_found_nothing_new_leaves_what_runs(self):
        """Ending it would cost a recording for nothing."""
        for system in SYSTEMS:
            with self.on(system):
                self.set_up()
                self.first_half()
                self.installed = OLD
                out = self.finish()
                self.assertEqual(self.events, [])
                self.assertEqual(out, (
                    f"Installed as before: JobOS {OLD}.\nUp to date already: "
                    f"{self.how('server')}, {self.how('client')}, the server and the recorder.\n"))
                self.forget()

    def test_a_version_that_names_no_commit_does_not_tell_so_the_roles_are_started_again(self):
        """Every state of a clone or of a directory has the same one."""
        self.installed = "0.0.1"
        self.set_up(jobos="0.0.1")
        found = update.look(self.dirs)
        update._begin(self.dirs, found, found.by_entry)
        out = self.finish()
        self.assertTrue(out.startswith("Installed: JobOS 0.0.1.\n"), out)
        self.assertEqual(self.events, BOTH)

    def test_a_journal_that_does_not_name_the_jobos_before_the_update(self):
        self.updated()
        journal = self.journal()
        del journal["jobos"]
        files.write_json(update.journal_file(self.dirs), journal)
        self.assertTrue(self.finish().startswith(f"Installed: JobOS {NEW}.\n"))


class WithoutAJournal(Finishing):
    """As after the install line, or after an update by other means."""

    def test_roles_that_run_from_another_jobos_are_ended_and_started(self):
        for system in SYSTEMS:
            with self.on(system):
                self.set_up()
                self.installed = NEW
                out = self.finish()
                self.assertEqual(self.events, BOTH)
                self.assert_in_line()
                self.assertTrue(out.startswith(
                    f"JobOS {NEW} is installed.\nThe server and the recorder run and were started "
                    "by their entries; both are started again now, and the recorder stops for a "
                    "moment.\n"), out)
                self.forget()

    def test_only_the_role_that_runs_from_another_jobos(self):
        self.set_up()
        self.installed = NEW
        self.starts("server")
        out = self.finish()
        self.assertEqual(self.events, ["end client", "start client"])
        self.assertIn("The recorder runs and was started by its entry; it is started again now, "
                      "and stops for a moment.\n", out)
        self.assertIn(" and the server.\n", out)

    def test_a_role_that_does_not_say_which_jobos_it_runs_is_taken_for_an_older_one(self):
        self.entry("server")
        self.starts("server")
        files.write_json(self.told_by("server"), {"pid": PIDS["server"]})
        self.finish()
        self.assertEqual(self.events, ["end server", "start server"])

    def test_a_role_that_a_person_started_is_left(self):
        self.set_up(by="hand")
        self.installed = NEW
        self.finish()
        self.assertEqual(self.events, [])

    def test_neither_uv_nor_its_receipt_is_needed(self):
        self.uv = None
        (self.tool / "uv-receipt.toml").unlink()
        self.set_up()
        self.installed = NEW
        self.finish()
        self.assert_in_line()

    def test_on_a_computer_where_nothing_runs(self):
        self.assertEqual(self.finish(), f"JobOS {OLD} is installed.\n")

    def test_what_it_ends_is_written_down_as_by_an_update(self):
        self.set_up()
        self.installed = NEW
        self.falls.add("server")
        self.fails()
        self.assertEqual(list(self.journal()["ends"]), ["server"])
        self.falls.clear()
        self.finish()
        self.assert_in_line()


class Fails(Finishing):
    """Each step failing in turn. Every role that was ended runs again or is named with the reason,
    the journal stays, and a second `jobos update --finish` does what is left."""

    def assert_second_completes(self, events=()):
        """After what was wrong is put right."""
        self.refuses.clear()
        self.deaf.clear()
        self.falls.clear()
        self.events.clear()
        out = self.finish()
        self.assertEqual(self.events, list(events))
        self.assert_in_line()
        return out

    def test_a_role_that_the_system_does_not_end(self):
        for role, noun, went in (
                ("server", "server", ["end client", "start client"]),
                ("client", "recorder", ["end server", "start server"])):
            for system, verb, asked in (
                    ("linux", "stop", f"systemctl --user stop jobos-{role}.service"),
                    ("darwin", "bootout", f"launchctl bootout gui/4242/tech.jobos.{role}")):
                with self.on(system), self.subTest(role):
                    self.updated()
                    self.refuses[(verb, role)] = "It is not to be ended."
                    out, err = self.fails()
                    self.assertEqual(err, f"jobos: the {noun} could not be ended: `{asked}` "
                                          "failed: It is not to be ended.\n")
                    self.assertEqual(self.events, went)
                    self.assertEqual(self.roles, {"server": "entry", "client": "entry"})
                    self.assertIn(" started again from the installed JobOS", out)
                    self.assert_second_completes([f"end {role}", f"start {role}"])
                    self.forget()

    def test_a_role_that_was_told_to_end_and_still_runs_is_not_started_beside_itself(self):
        self.updated()
        self.deaf.add("server")
        _, err = self.fails()
        self.assertEqual(err, "jobos: the server could not be ended: it was told to end, and still "
                              "runs.\n")
        self.assertEqual(self.events, ["end server", "end client", "start client"])
        self.assert_second_completes(["end server", "start server"])

    def test_on_windows_a_server_that_does_not_end_in_time(self):
        self.system = "win32"
        self.updated()
        self.deaf.add("server")
        _, err = self.fails()
        self.assertEqual(err, "jobos: the server could not be ended: the server did not end within "
                              "15 seconds.\n")
        self.assert_second_completes(["end server", "start server"])

    def test_a_role_that_ended_later_than_it_was_waited_for_is_started_all_the_same(self):
        self.updated()
        with mock.patch.object(update, "_gone", lambda role: False):
            self.fails()
        self.assertEqual(self.events, BOTH)
        self.assert_in_line()
        self.assert_second_completes()

    def test_an_update_that_cannot_write_down_what_it_ends_does_not_end_it(self):
        self.updated()
        write, calls = update._write_journal, []

        def full(dirs, journal):
            calls.append(journal)
            if len(calls) == 2:
                raise OSError(28, "No space left on device", str(update.journal_file(dirs)))
            write(dirs, journal)

        with mock.patch.object(update, "_write_journal", full):
            _, err = self.fails()
        self.assertEqual(err, "jobos: the server could not be ended: the disk is full.\n")
        self.assertEqual(self.events, ["end client", "start client"])
        self.assert_second_completes(["end server", "start server"])

    def test_records_that_cannot_be_opened_keep_the_server_ended_and_not_the_recorder(self):
        for system in SYSTEMS:
            with self.on(system):
                path = self.records()
                path.write_text("no records", encoding="utf-8")
                self.updated()
                out, err = self.fails()
                self.assertEqual(err, (
                    f"jobos: the server's records could not be opened: the server's records in "
                    f"{path} cannot be used: file is not a database.\n"
                    "jobos: the server was not started again: its records could not be opened."
                    f"{NEXT_LOGIN}\n"))
                self.assertEqual(self.events, ["end server", "end client", "start client"])
                self.assertEqual(self.roles, {"client": "entry"})
                self.assertIn("The recorder was started again ", out)
                self.assertNotIn("records", out)
                path.unlink()
                self.assert_second_completes(["start server"])
                self.forget()
                path.unlink(missing_ok=True)

    def test_an_entry_that_cannot_be_written_anew_starts_its_role_as_it_is(self):
        self.updated()
        for role in autostart.ROLES:
            self.entry(role, text="[Unit]\nDescription=an older text\n")
        self.refuses["daemon-reload"] = "Connection refused."
        _, err = self.fails()
        self.assertEqual(err, "".join(
            f"jobos: the systemd user unit jobos-{role}.service could not be brought up to date: "
            "`systemctl --user daemon-reload` failed: Connection refused.\n"
            for role in autostart.ROLES))
        self.assertEqual(self.events, BOTH)
        self.assert_in_line()
        self.assert_second_completes(["reload", "reload"])

    def test_a_role_that_the_system_does_not_start(self):
        for role, noun in (("server", "server"), ("client", "recorder")):
            with self.subTest(role):
                self.updated()
                self.refuses[("restart", role)] = "Unit is masked."
                _, err = self.fails()
                self.assertEqual(err, (
                    f"jobos: the {noun} was not started again: `systemctl --user restart "
                    f"jobos-{role}.service` failed: Unit is masked.{NEXT_LOGIN}\n"))
                self.assertEqual(list(self.roles), [other for other in autostart.ROLES
                                                    if other != role])
                self.assertEqual(list(self.journal()["ends"]), [role])
                self.assert_second_completes([f"start {role}"])
                self.forget()

    def test_a_role_that_ends_right_after_its_start(self):
        log = f"What it printed is in {self.dirs.state / 'client.log'}."
        for system, where in (("linux", "`journalctl --user -u jobos-client.service` shows what it "
                                        "printed."), ("darwin", log), ("win32", log)):
            with self.on(system):
                self.updated()
                self.falls.add("client")
                _, err = self.fails()
                self.assertEqual(err, "jobos: the recorder was not started again: it ended right "
                                      f"after its start. {where}{NEXT_LOGIN}\n")
                if system == "darwin":
                    self.loaded.discard("client")
                self.assert_second_completes(["start client"])
                self.forget()

    def test_the_next_login_is_named_only_where_the_entry_is_switched_on(self):
        """On a Mac a person switches an agent off under Login Items, and its file stays."""
        for system in ("linux", "darwin"):
            with self.on(system):
                self.updated()
                self.enabled.discard("client")
                self.falls.add("client")
                _, err = self.fails()
                self.assertIn("jobos: the recorder was not started again: ", err)
                self.assertNotIn(NEXT_LOGIN, err)
                self.forget()

    def test_a_role_whose_settings_the_newer_jobos_refuses_is_not_started(self):
        """It would be started again and again for nothing."""
        self.updated()
        settings = self.dirs.config / "server.json"
        files.write_json(settings, {"listen": 5})
        _, err = self.fails()
        self.assertIn("jobos: the server was not started again: ", err)
        self.assertIn(str(settings), err)
        self.assertEqual(self.events, ["end server", "end client", "start client"])
        settings.unlink()
        self.assert_second_completes(["start server"])

    def test_a_role_that_is_slow_to_come_up_is_no_failure(self):
        for system in SYSTEMS:
            with self.on(system):
                self.updated()
                self.slow.add("server")
                self.assertIn("The server was started again and had not come up within 0.05 "
                              "seconds. `jobos server autostart status` says later whether it "
                              "runs.\n", self.finish())
                self.forget()

    def test_an_update_that_is_broken_off_says_what_does_not_run(self):
        self.records()
        self.updated()
        with mock.patch.object(store, "Store", side_effect=KeyboardInterrupt):
            code, _, err = self.run_command("--finish")
        self.assertEqual((code, err), (1, (
            "\njobos: the update was broken off, and the server and the recorder did not start "
            "again. `jobos update --finish` goes on from there.\n")))
        self.assert_second_completes(["start client", "start server"])

    def test_an_update_that_is_broken_off_names_no_role_that_runs_again(self):
        self.updated()

        def refusal(role):
            if role == "server":
                raise KeyboardInterrupt

        with mock.patch.object(autostart, "_refusal", refusal):
            _, _, err = self.run_command("--finish")
        self.assertEqual(err, "\njobos: the update was broken off, and the server did not start "
                              "again. `jobos update --finish` goes on from there.\n")
        self.assert_second_completes(["start server"])

    def test_an_update_that_is_broken_off_before_a_role_was_ended(self):
        self.updated()
        with mock.patch.object(update._Finish, "end", side_effect=KeyboardInterrupt):
            code, _, err = self.run_command("--finish")
        self.assertEqual((code, err), (1, "\njobos: the update was broken off. `jobos update "
                                          "--finish` goes on from there.\n"))
        self.assert_second_completes(BOTH)

    def test_a_role_that_a_person_started_after_it_was_ended_is_theirs(self):
        self.updated()
        self.falls.add("client")
        self.fails()
        self.starts("client", by="hand")
        self.falls.clear()
        self.events.clear()
        self.finish()
        self.assertEqual((self.events, self.roles["client"]), ([], "hand"))

    def test_a_role_that_was_started_is_no_longer_named_in_a_journal_that_stays(self):
        """Or an update days later would start it, though a person has ended it since."""
        self.updated()
        self.falls.add("server")
        self.fails()
        self.assertEqual(list(self.journal()["ends"]), ["server"])
        self.ends("client")
        self.falls.clear()
        self.events.clear()
        self.finish()
        self.assertEqual(self.events, ["start server"])


class Records(Finishing):
    """The server's records are brought to the form of the installed JobOS."""

    def form(self, path):
        return update._form(path)

    def test_the_person_is_told_before_the_form_changes(self):
        path = self.records(form=3)
        self.updated()
        said, opened = [], store.Store

        def opens(where):
            said.append((self.form(where), dict(self.roles)))
            return opened(where)

        with mock.patch.object(store, "Store", opens):
            out = self.finish()
        self.assertEqual(said, [(3, {})], "opened after both roles had ended, in the older form")
        self.assertEqual(self.form(path), store.SCHEMA)
        self.assertIn(f"\nThe server's records in {path} are brought to the form of this JobOS "
                      "now. A JobOS older than this one cannot open them afterward.\n", out)

    def test_beside_an_older_server_that_goes_on_they_are_brought_to_the_form_as_well(self):
        """As by every other command of the installed JobOS that opens them."""
        path = self.records(form=3)
        self.set_up(by="hand")
        self.installed = NEW
        out = self.finish()
        self.assertEqual((self.form(path), self.events), (store.SCHEMA, []))
        self.assertIn(f"The server was started by hand and goes on with JobOS {OLD}. ", out)

    def test_nothing_is_said_of_records_that_have_the_form_already(self):
        self.records()
        self.updated()
        self.assertNotIn("records", self.finish())

    def test_a_computer_without_records_gets_none(self):
        self.updated()
        self.finish()
        self.assertFalse(run.store_path(self.dirs).exists())

    def test_reading_the_form_changes_nothing(self):
        """Also of records whose server was killed, with a part of them in SQLite's log still."""
        path, killed = self.records(form=3), self.tmp / "killed"
        killed.mkdir()
        with contextlib.closing(sqlite3.connect(path, isolation_level=None)) as server:
            server.execute("UPDATE meta SET value = '2' WHERE key = 'schema'")
            for name in ("server.db", "server.db-wal"):
                shutil.copy(path.with_name(name), killed / name)
        held = {file.name: file.read_bytes() for file in killed.iterdir()}
        self.assertEqual(self.form(killed / "server.db"), 2)
        self.assertEqual({name: (killed / name).read_bytes() for name in held}, held)

    def test_words_that_nothing_reads_any_more_are_told_of_until_they_are_read_again(self):
        """An install over JobOS removed what read them. The records have what was read before."""
        were_read(self.dirs, "calls")
        beside = set()
        self.enterContext(mock.patch.object(engines, "_importable", beside.__contains__))
        self.updated()
        said = ("\nWhat is said in calls is not written down: no speech recognition is installed.\n"
                "Such words were read here before. ")
        for _ in range(2):
            self.assertIn(said, self.finish())
        beside.add("faster_whisper")
        self.assertNotIn("read here before", self.finish())

    def test_records_that_tell_no_form_are_left_to_the_opening_to_judge(self):
        path = self.records()
        path.write_text("no records", encoding="utf-8")
        self.assertIsNone(self.form(path))
        self.updated()
        out, err = self.fails()
        self.assertNotIn("records", out)
        self.assertIn(f"the server's records in {path} cannot be used: ", err)


@with_a_shell
class Helper(Finishing):
    """The Mac's helper application, built with the stand-ins of `tests.test_recorder_macos_build`
    for the Mac's tools, which know the ad hoc signature alone."""

    def setUp(self):
        super().setUp()
        self.system = "darwin"
        (self.tmp / "mac").mkdir()
        with mock.patch.dict(os.environ, {"PATH": PATH}):
            tools = Tools(self.tmp / "mac")
        os.environ.update(tools.environment(), STAND_IN_BUILD="a build", JOBOS_SIGN_IDENTITY="-")
        self.app = self.home / "Applications" / "JobOS.app"
        self.program = self.app / macos.PROGRAM
        for patch in (mock.patch.object(macos_build, "_recorder_runs",
                                        lambda: "client" in self.roles),
                      mock.patch.object(macos_build, "_ask_anew", self.asks),
                      mock.patch.object(client_cli, "_at_a_terminal", lambda: True),
                      mock.patch.object(macos, "ask", lambda app, wait: None),
                      mock.patch.object(macos, "allowed", lambda app: {
                          "screen": True, "microphone": "granted"})):
            patch.start()
            self.addCleanup(patch.stop)
        self.asked = []

    def asks(self, program, ask, same):
        self.asked.append(program)
        ask({"app": str(program)})

    def put(self, app=None):
        """An application that an older JobOS built."""
        program = (app or self.app) / macos.PROGRAM
        program.parent.mkdir(parents=True)
        program.write_text("an older build\n", encoding="utf-8")

    def built(self):
        return self.program.read_text(encoding="utf-8")

    def changed_sources(self):
        """Another JobOS, in which one source of the application is another."""
        source = macos_build.source

        def other(name):
            if name != "main.swift":
                return source(name)
            changed = self.tmp / "changed.swift"
            changed.write_text("a newer source", encoding="utf-8")
            return changed

        return mock.patch.object(macos_build, "source", other)

    def test_one_that_an_older_jobos_built_is_built_again_between_the_end_and_the_start(self):
        self.put()
        self.updated()
        command = macos_build._command

        def build(args, ask):
            self.events.append("build")
            return command(args, ask)

        with mock.patch.object(macos_build, "_command", build):
            out = self.finish()
        self.assertEqual(self.events, [*BOTH[:2], "start server", "build", "start client"],
                         "the server does not wait for the build")
        self.assertEqual((self.built(), self.asked), ("a build\n", [self.program]))
        self.assertIn(f"The helper application is at {self.app}.\n", out)

    def test_one_that_was_built_from_the_same_sources_is_left(self):
        self.put()
        self.updated()
        self.finish()
        os.environ["STAND_IN_BUILD"] = "another build"
        self.events.clear()
        self.set_up()
        self.first_half()
        out = self.finish()
        self.assertEqual((self.built(), self.events), ("a build\n", BOTH))
        self.assertIn(f"Up to date already: the helper application at {self.app}, ", out)

    def test_one_whose_sources_changed_is_built_again(self):
        self.put()
        self.updated()
        self.finish()
        os.environ["STAND_IN_BUILD"] = "another build"
        with self.changed_sources():
            self.finish()
            self.assertEqual(self.built(), "another build\n")
            self.assertIn(f"the helper application at {self.app}", self.finish())

    def test_one_that_was_replaced_since_is_not_known_and_is_built_again(self):
        self.put()
        self.updated()
        self.finish()
        self.program.write_text("a build of a person's\n", encoding="utf-8")
        self.finish()
        self.assertEqual(self.built(), "a build\n")

    def test_a_recorder_of_the_installed_jobos_is_ended_for_the_build(self):
        """It works through the application, which is not replaced under it."""
        self.put()
        self.set_up()
        self.finish()
        self.assertEqual((self.events, self.built()), (["end client", "start client"], "a build\n"))

    def test_beside_a_recorder_that_a_person_started_it_is_left_and_named(self):
        self.put()
        self.starts("client", by="hand")
        out = self.finish()
        self.assertEqual((self.built(), self.events), ("an older build\n", []))
        self.assertIn(f"The helper application at {self.app} is not known to be made from this "
                      "JobOS, and it is not replaced while a recorder runs. To have it built "
                      "again, end the recorder with `jobos client stop`, run `jobos update "
                      "--finish`, and start the recorder again.\n", out)
        self.ends("client")
        self.finish()
        self.assertEqual(self.built(), "a build\n")

    def test_a_build_that_fails_leaves_the_one_that_is_there_and_the_roles_run_again(self):
        self.put()
        self.updated()
        with mock.patch.dict(os.environ, {"STAND_IN_FAILS": "swiftc"}):
            _, err = self.fails()
        self.assertIn(f"The one at {self.app} is as it was.\n", err)
        self.assertEqual((self.built(), self.events), (
            "an older build\n", [*BOTH[:2], "start server", "start client"]))
        self.events.clear()
        self.finish()
        self.assertEqual((self.built(), self.events), ("a build\n", ["end client", "start client"]))

    def test_no_recording_is_ended_for_a_build_that_cannot_be_made(self):
        """Without Apple's tools the command says what is missing, and is not finished."""
        self.put()
        for by in ("entry", "hand"):
            with self.subTest(by=by):
                self.set_up(by=by)
                with mock.patch.object(macos_build, "_has_tools", return_value=False):
                    _, err = self.fails()
                self.assertIn("this Mac has none. Install them with `xcode-select --install`, then "
                              "run this again.", err)
                self.assertEqual((self.built(), self.events), ("an older build\n", []))
                self.forget()
        self.set_up()
        self.finish()
        self.assertEqual((self.built(), self.events), ("a build\n", ["end client", "start client"]))

    def test_a_build_after_which_the_person_left_the_question_of_macos_is_done(self):
        self.put()
        self.updated()
        with mock.patch.object(macos_build, "_ask_anew", side_effect=KeyboardInterrupt), \
                mock.patch.object(client_cli, "_system", lambda: "darwin"):
            code, _, err = self.run_command("--finish")
        self.assertEqual((code, self.built(), self.journal()), (0, "a build\n", None))
        self.assertIn(client_cli.MACOS_GOES_ON.format(client_cli.ALLOW), err)
        self.assertIn(f"the helper application at {self.app}", self.finish())

    def test_one_at_another_place_is_built_again_where_it_is(self):
        """That is the one that the recorder works through."""
        for app, settings in ((self.tmp / "Applications" / "JobOS.app", None),
                              (self.home / "apps" / "JobOS.app", True)):
            with self.subTest(app):
                self.put(app)
                if settings:
                    files.write_json(self.dirs.config / "recorder.json",
                                     {"app": str(app / macos.PROGRAM)})
                self.finish()
                self.assertEqual((app / macos.PROGRAM).read_text(encoding="utf-8"), "a build\n")
                self.assertFalse(self.app.exists(), "a second application was made")

    def test_a_mac_without_the_application_gets_none(self):
        self.updated()
        self.assertNotIn("helper", self.finish())
        self.assertFalse(self.app.exists())

    def test_a_program_that_is_in_no_application_of_jobos_is_left(self):
        for program in (self.home / "jobos-helper", self.home / "Other.app" / macos.PROGRAM):
            with self.subTest(program):
                program.parent.mkdir(parents=True, exist_ok=True)
                program.write_text("a person's own\n", encoding="utf-8")
                files.write_json(self.dirs.config / "recorder.json", {"app": str(program)})
                self.assertNotIn("helper", self.finish())
                self.assertEqual(program.read_text(encoding="utf-8"), "a person's own\n")

    def test_on_another_system_there_is_nothing_to_build(self):
        self.put()
        for system in ("linux", "win32"):
            with self.on(system):
                self.assertNotIn("helper", self.finish())
        self.assertEqual(self.built(), "an older build\n")


HERMES = '''"""A stand-in for `hermes`: its default agent lives in the directory after this script's
name, and what is not asked for by its test is an error."""
import sys
home, *words = sys.argv[1:]
if words == ["config", "path"]:
    print(home + "/config.yaml")
elif words == ["config", "get", "plugins.entries.jobos.settings", "--json"]:
    print(open(home + "/settings.json", encoding="utf-8").read())
else:
    sys.exit(f"hermes: unknown command {words}")
'''


class Agents(Finishing):
    """Each agent that JobOS knows gets the plugin's files again."""

    def agent(self, name, listed=True):
        home = self.home / name
        plugin = home / "plugins" / "jobos" / "plugin.yaml"
        plugin.parent.mkdir(parents=True)
        plugin.write_text("an older plugin", encoding="utf-8")
        if listed:
            known = hermes.known_agents(self.dirs)
            files.write_json(hermes.agents_file(self.dirs), [
                *known, {"home": str(home), "profile": name, "job": "acme"}])
        return home

    def assert_refreshed(self, home, refreshed=True):
        source = Path(hermes_plugin.__file__).with_name("plugin.yaml").read_bytes()
        held = (home / "plugins" / "jobos" / "plugin.yaml").read_bytes()
        self.assertEqual(held == source, refreshed, home)

    def test_each_agent_of_the_list_has_the_plugin_of_the_installed_jobos_afterward(self):
        homes = [self.agent("one"), self.agent("two")]
        out = self.finish()
        for home in homes:
            self.assert_refreshed(home)
            self.assertIn(f"The Hermes agent at {home} has the plugin of this JobOS. A gateway "
                          "that is running has it after `hermes -p default gateway restart`", out)

    def test_an_agent_that_cannot_be_written_to_is_named_and_the_others_are_done(self):
        broken, whole = self.agent("one"), self.agent("two")
        (broken / "plugins" / "jobos" / "plugin.yaml").unlink()
        (broken / "plugins" / "jobos").rmdir()
        (broken / "plugins" / "jobos").write_text("a file", encoding="utf-8")
        self.updated()
        _, err = self.fails()
        self.assertTrue(err.startswith(f"jobos: the plugin of the Hermes agent at {broken} could "
                                       "not be brought up to date: "), err)
        self.assertNotIn("Errno", err)
        self.assert_refreshed(whole)
        self.assert_in_line()
        (broken / "plugins" / "jobos").unlink()
        self.events.clear()
        self.finish()
        self.assert_refreshed(broken)
        self.assertEqual(self.events, [])

    def standing_in(self, home, settings):
        script = self.tmp / "hermes.py"
        script.write_text(HERMES, encoding="utf-8")
        self.hermes = [sys.executable, str(script), home.as_posix()]
        (home / "settings.json").write_text(json.dumps(settings), encoding="utf-8")

    def test_the_default_agent_from_before_there_was_a_list_is_found_through_hermes(self):
        home = self.agent("unlisted", listed=False)
        self.standing_in(home, hermes.own_files(self.dirs))
        out = self.finish()
        self.assert_refreshed(home)
        self.assertIn("That agent was given JobOS before JobOS kept a list of its agents: `jobos "
                      "hermes install JOB` puts it on the list. An agent of another profile from "
                      "that time is not known here, and has the older plugin until `jobos hermes "
                      "install JOB --profile NAME`.\n", out)

    @unittest.skipUnless(os.name == "posix", "makes a link")
    def test_the_default_agent_of_a_home_that_was_named_in_another_way_is_found_too(self):
        """A link was on the way to JobOS's home when the agent was given JobOS."""
        home = self.agent("unlisted", listed=False)
        own = Path(hermes.own_files(self.dirs)["token_file"])
        os.symlink(own.parent, self.tmp / "way")
        self.standing_in(home, {"token_file": str(self.tmp / "way" / own.name)})
        self.assertIn(f"The Hermes agent at {home} has the plugin of this JobOS. ", self.finish())
        self.assert_refreshed(home)

    def test_an_agent_whose_settings_do_not_name_this_jobos_is_not_touched(self):
        """Another JobOS on the account, or another program with a plugin of that name. A path that
        is not whole is for the directory in which the agent runs, and not for that of this command,
        from which this one would lead to the file of this JobOS."""
        home = self.agent("unlisted", listed=False)
        from_here = os.path.relpath(hermes.own_files(self.dirs)["token_file"], self.tmp)
        for settings in ({"token_file": "/another/owner-token"}, {"token_file": from_here},
                         {"token_file": 7}, {}, None, ["token_file"]):
            with self.subTest(settings):
                self.standing_in(home, settings)
                self.assertEqual(self.finish(), f"JobOS {OLD} is installed.\n")
                self.assert_refreshed(home, False)

    def test_an_agent_that_is_on_the_list_is_brought_up_to_date_once(self):
        home = self.agent("one")
        self.standing_in(home, hermes.own_files(self.dirs))
        out = self.finish()
        self.assertEqual(out.count("has the plugin of this JobOS"), 1)
        self.assertNotIn("before JobOS kept a list", out)

    def test_hermes_is_not_asked_where_the_default_agent_is_on_the_list(self):
        home = self.agent("one", listed=False)
        files.write_json(hermes.agents_file(self.dirs), [
            {"home": str(home), "profile": None, "job": "acme"}])
        self.hermes = [str(self.tmp / "no such program")]
        with mock.patch.object(hermes, "Hermes", side_effect=AssertionError("it was asked")):
            self.finish()
        self.assert_refreshed(home)

    def test_a_default_agent_without_the_plugin_gets_none(self):
        home = self.home / "hermes"
        home.mkdir()
        self.standing_in(home, hermes.own_files(self.dirs))
        self.assertEqual(self.finish(), f"JobOS {OLD} is installed.\n")
        self.assertEqual([path.name for path in home.iterdir()], ["settings.json"])

    def test_a_hermes_that_does_not_answer_is_no_failure(self):
        self.agent("unlisted", listed=False)
        self.hermes = [sys.executable, "-c", "raise SystemExit('hermes: broken')"]
        self.assertEqual(self.finish(), f"JobOS {OLD} is installed.\n")


if __name__ == "__main__":
    unittest.main()
