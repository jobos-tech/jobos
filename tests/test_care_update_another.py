"""`jobos update` on an account with another JobOS that has the entry for a role: the update leaves
the role to that one, with everything that belongs to it."""

import errno
import os
import shutil
import subprocess
import tempfile
import unittest
import venv
from pathlib import Path
from unittest import mock

import jobos
from jobos import autostart, files, hermes, update, update_window, words
from jobos.client.recorder import macos, macos_build
from jobos.server import run, store
from tests.care_update_support import NEW, OLD, PIDS, SYSTEMS
from tests.test_care_update_finish import Finishing
from tests.test_care_update_window import Clock, Window

OTHERS = "0.0.1 (cc1f5a3)"
"""The JobOS that the other one is, as `jobos --version` gives it."""

NOUN = {"server": "server", "client": "recorder"}

FORM = 3
"""The form of the server's records that an older JobOS wrote."""


class Another(Finishing):
    """Two JobOS that uv keeps in two places. The Pythons of its tools are links to one file, and
    on Windows, where the entries name `pythonw.exe`, files of their own."""

    def setUp(self):
        super().setUp()
        self.scripts = self.home / "it's here" / "jobos" / "Scripts"
        self.scripts.mkdir(parents=True)
        for name, put in (("python.exe", self.link), ("pythonw.exe", shutil.copy)):
            put(self.tool / "Scripts" / name, self.scripts / name)
        self.theirs = str(self.scripts / "python.exe")
        self.have = {self.tool / "Scripts", self.scripts}
        self.asked = []
        patch = mock.patch.object(update, "_has_jobos", self.has_jobos)
        patch.start()
        self.addCleanup(patch.stop)

    def link(self, file, link):
        """A link to a file, and a file of its own where not every account may make links."""
        if os.name == "posix":
            os.symlink(file, link)
        else:
            shutil.copy(file, link)

    def has_jobos(self, python):
        """The stand-in for the question to another Python."""
        self.asked.append(python)
        return os.path.exists(python) and Path(python).parent in self.have

    def entry_of(self, python, role):
        """The entry for a role as the JobOS of this Python writes it."""
        with mock.patch.object(autostart, "_python", lambda: python):
            self.entry(role)

    def has(self, *roles, runs=True):
        """The other JobOS has the entries for these roles, which run by them."""
        for role in roles:
            self.entry_of(self.theirs, role)
            if runs:
                self.starts(role, jobos=OTHERS)

    def python_of_the_entry(self):
        name = "pythonw.exe" if self.system == "win32" else "python.exe"
        return str(self.scripts / name)

    def left(self, role):
        """What is said of a role that the update leaves to the other JobOS."""
        what = ("the server, its records and the plugin of the Hermes agents as they are"
                if role == "server" else
                "the recorder and the application JobOS as they are" if self.system == "darwin"
                else "the recorder as it is")
        return (f"The entry for the {NOUN[role]} starts another JobOS, that of "
                f"{self.python_of_the_entry()}, so the update leaves {what}.")

    def left_at_the_end(self, role):
        return (f"{self.left(role)} `jobos {role} autostart on` of this JobOS takes it over.\n")

    def fill(self):
        """Everything that an update brings in line: records of an older form, an agent with an
        older plugin and, on a Mac, an application that an older JobOS built."""
        files.remove(run.store_path(self.dirs))
        self.records(FORM)
        self.plugin = self.home / "agent" / "plugins" / "jobos" / "plugin.yaml"
        self.app = self.home / "Applications" / "JobOS.app" / macos.PROGRAM
        for file in (self.plugin, self.app):
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("an older one", encoding="utf-8")
        files.write_json(hermes.agents_file(self.dirs), [
            {"home": str(self.home / "agent"), "profile": "one", "job": "acme"}])

    def form(self):
        return update._form(run.store_path(self.dirs))

    def assert_untouched(self, before):
        """The account stands as `before`. A file that differs is named, and not shown."""
        held, *more = self.standing()
        self.assertEqual((sorted(name for name in {*held, *before[0]}
                                 if held.get(name) != before[0].get(name)), more),
                         ([], list(before[1:])))

    def whole(self, *words):
        """The command with both of its halves: uv brings NEW, which goes on in the place of the
        JobOS that ran, on Windows in a window. Returns what each half printed."""
        done, window = [], Window(self)

        def becomes(words):
            self.installed = NEW
            done.append(self.run_command(*words[words.index("jobos") + 2:]))

        with mock.patch.object(update, "_ask_uv", return_value=0), \
                mock.patch.object(update, "_become", becomes), \
                mock.patch.object(update, "_open_window", window.opens), \
                mock.patch.object(update, "time", Clock()):
            done.insert(0, self.run_command(*words))
            if self.system == "win32":
                # Every command of JobOS looks at the mark first, which takes it away (`jobos.cli`).
                self.assertFalse(update_window.at_work(update_window.mark(self.dirs)))
                becomes(["jobos", "update", "--finish"])
        self.assertEqual([(code, err) for code, _, err in done], [(0, ""), (0, "")])
        self.assertIsNone(self.journal(), "the journal is still there")
        return [out for _, out, _ in done]

    def program(self, name, path=None):
        return {"uv": self.uv, "powershell": ["powershell.exe"]}.get(name)

    def programs(self):
        """A role of the other JobOS runs from the directory of that one."""
        mine, its = (str(scripts / "pythonw.exe") for scripts in (self.tool / "Scripts",
                                                                  self.scripts))
        of_it = {PIDS[role] + above for role in self.roles for above in (1000, 2000)
                 if files.read_json(self.told_by(role))["jobos"] == OTHERS}
        return [(pid, parent, its if path == mine and pid in of_it else path)
                for pid, parent, path in super().programs()]


class Both(Another):
    """The other JobOS has the entries for both roles, as where it was there first."""

    def test_an_update_changes_nothing_of_it(self):
        for system in SYSTEMS:
            for runs in (True, False):
                with self.on(system), self.subTest(runs=runs):
                    self.fill()
                    self.has("server", "client", runs=runs)
                    before = self.standing()
                    first, second = self.whole()
                    self.assert_untouched(before)
                    self.assertEqual(first.partition("\n")[0], (
                        f"JobOS {OLD} is installed. {self.left('server')} {self.left('client')}"))
                    self.assertEqual(second, (
                        f"Installed: JobOS {NEW}, in the place of {OLD}.\n"
                        f"{self.left_at_the_end('server')}{self.left_at_the_end('client')}"))
                    self.forget()

    def test_neither_does_the_finish_alone(self):
        for system in SYSTEMS:
            for runs in (True, False):
                with self.on(system), self.subTest(runs=runs):
                    self.fill()
                    self.has("server", "client", runs=runs)
                    before = self.standing()
                    self.assertEqual(self.finish(), (
                        f"JobOS {OLD} is installed.\n"
                        f"{self.left_at_the_end('server')}{self.left_at_the_end('client')}"))
                    self.assert_untouched(before)
                    self.forget()

    def test_of_the_words_in_the_records_of_its_server_nothing_is_said(self):
        """What reads them is beside the JobOS of that server, or is missing there."""
        with mock.patch.object(words, "lost", lambda dirs: ["No word is read."]):
            for theirs, told in (("server", False), ("client", True)):
                with self.subTest(theirs=theirs):
                    self.fill()
                    self.has(theirs)
                    self.assertIs("\nNo word is read.\n" in self.finish(), told)
                    self.forget()

    def test_no_application_is_built_where_one_could_be(self):
        self.system = "darwin"
        self.fill()
        self.has("server", "client")
        with mock.patch.object(update, "_can_build", lambda: True), \
                mock.patch.object(macos_build, "_command") as builds, \
                mock.patch.object(macos, "allowed", lambda app: {"screen": False}):
            self.whole()
        builds.assert_not_called()

    def test_a_copy_that_was_asked_for_is_said_not_to_be_made(self):
        self.has("server")
        records = self.records()
        no_copy = ("No copy of the server's records was made, because the update does not open "
                   "them.\n")
        for out in (self.whole("--copy-records")[1], self.finish_with("--copy-records")):
            self.assertIn(self.left_at_the_end("server") + no_copy, out)
        self.assertNotIn(no_copy, self.finish())
        self.assertEqual([path.name for path in records.parent.glob("*before*")], [])

    def finish_with(self, *words):
        code, out, err = self.run_command("--finish", *words)
        self.assertEqual((code, err), (0, ""))
        return out

    def test_a_role_of_it_that_a_person_started_is_left_too(self):
        """Also on Windows, where a program of this JobOS that runs is in the way of the update."""
        for system in SYSTEMS:
            with self.on(system):
                self.has("server", "client", runs=False)
                for role in autostart.ROLES:
                    self.starts(role, by="hand", jobos=OTHERS)
                before = self.standing()
                out = self.whole()[1]
                self.assert_untouched(before)
                self.assertNotIn("by hand", out)
                self.forget()


class One(Another):
    """The other JobOS has the entry for one role, and this one that for the other."""

    def test_only_this_ones_is_ended_and_started_and_written_anew(self):
        for system in SYSTEMS:
            for theirs, own in (("server", "client"), ("client", "server")):
                with self.on(system), self.subTest(theirs=theirs):
                    self.has(theirs)
                    self.entry(own)
                    self.starts(own)
                    entries = {role: self.written(role) for role in autostart.ROLES}
                    first, second = self.whole()
                    self.assertEqual(self.events, [f"end {own}", f"start {own}"])
                    self.assertEqual({role: self.written(role) for role in autostart.ROLES},
                                     entries)
                    self.assertIn(self.left(theirs), first)
                    self.assertIn(f"The {NOUN[own]} runs and was started by its entry; it is "
                                  "started again after the update", first)
                    self.assertIn(self.left_at_the_end(theirs), second)
                    self.assertIn(f"The {NOUN[own]} was started again from the installed JobOS",
                                  second)
                    self.assertTrue(second.endswith(
                        f"Up to date already: {self.how(own)}.\n"), second)
                    self.assertEqual(files.read_json(self.told_by(theirs))["jobos"], OTHERS)
                    self.forget()

    def test_what_belongs_to_the_server_goes_with_the_server_and_the_application_does_not(self):
        for system in SYSTEMS:
            for theirs, own in (("server", "client"), ("client", "server")):
                with self.on(system), self.subTest(theirs=theirs), \
                        mock.patch.object(update, "_can_build", lambda: True), \
                        mock.patch.object(macos, "allowed", lambda app: {"screen": True}), \
                        mock.patch.object(macos_build, "_command", return_value=0) as builds, \
                        mock.patch.object(update._Finish, "announce_build", lambda _: None):
                    self.fill()
                    self.has(theirs)
                    self.entry(own)
                    self.starts(own)
                    self.finish()
                    ours = own == "server"
                    self.assertEqual(self.form(), store.SCHEMA if ours else FORM)
                    self.assertEqual(self.plugin.read_text(encoding="utf-8") != "an older one",
                                     ours)
                    self.assertEqual(builds.call_count, int(system == "darwin" and not ours))
                    files.remove(self.dirs.state / "helper.json")
                    self.forget()

    def test_a_copy_that_fails_is_not_said_to_be_the_other_ones(self):
        self.has("client")
        self.entry("server")
        self.records()
        with mock.patch.object(update, "_copy", side_effect=OSError(errno.ENOSPC, "no room")):
            code, out, err = self.run_command("--finish", "--copy-records")
        self.assertEqual(code, 1)
        self.assertIn("could not be copied", err)
        self.assertNotIn("No copy of the server's records was made", out)

    def test_the_line_that_is_named_takes_the_role_over(self):
        for system in SYSTEMS:
            with self.on(system), mock.patch.object(autostart, "_lacks_ffmpeg",
                                                    return_value=False), \
                    mock.patch.object(autostart, "_refusal", return_value=None), \
                    mock.patch.object(autostart, "program", lambda name: [name]), \
                    mock.patch.object(macos, "app_program", lambda settings: self.theirs):
                self.has("client")
                self.assertIn("The recorder was started now.", autostart.on("client"))
                self.assertIsNone(update._role(self.dirs, "client", None).other)
                self.events.clear()
                self.starts("client", jobos=OTHERS)
                self.assertNotIn("another JobOS", self.finish())
                self.assertEqual(self.events, ["end client", "start client"])
                self.forget()


class Whose(Another):
    """Which JobOS an entry starts is told by the Python that it names."""

    def other(self, role="client"):
        return update.look(self.dirs).roles[role].other

    def test_the_other_is_named_by_the_path_that_the_entry_has(self):
        for system in SYSTEMS:
            for role in autostart.ROLES:
                with self.on(system), self.subTest(role):
                    self.has(role)
                    self.assertEqual(update.look(self.dirs).roles[role], update.Role(
                        True, OTHERS, True, True, PIDS[role], None, self.python_of_the_entry()))
                    self.forget()

    def test_a_unit_that_an_older_jobos_wrote_names_it_too(self):
        """The Python is the program itself there, and was once started without `-P`."""
        for options in ("-P -m", "-m"):
            python = self.theirs.replace("\\", "\\\\")
            self.entry("client",
                       text=f'[Service]\nExecStart="{python}" {options} jobos client run\n')
            self.assertEqual(self.other(), self.theirs, options)

    def test_a_python_that_is_gone_or_has_no_jobos_is_nobodys_and_the_entry_is_written_anew(self):
        """As after JobOS was installed anew in another place."""
        for system in SYSTEMS:
            for gone in (True, False):
                with self.on(system), self.subTest(gone=gone):
                    if gone:
                        aside = self.scripts.rename(self.scripts.with_name("gone"))
                    else:
                        self.have.discard(self.scripts)
                    self.has("server", "client")
                    out = self.whole()[1]
                    self.assertEqual([event for event in self.events if event != "reload"],
                                     ["end server", "end client", "start client", "start server"])
                    for role in autostart.ROLES:
                        written = self.written(role)
                        self.entry(role)
                        self.assertEqual(written, self.written(role))
                        self.assertIn(f"{autostart._capital(self.how(role))} was not as this JobOS "
                                      "writes it, and was written anew.\n", out)
                    self.assertNotIn("another JobOS", out)
                    if gone:
                        aside.rename(self.scripts)
                    self.have.add(self.scripts)
                    self.forget()

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_another_name_or_another_way_to_this_jobos_makes_no_other_one(self):
        """The script of a command starts `python3` where that of another uv started `python`."""
        mine = Path(self.python)
        os.symlink("python.exe", mine.with_name("python3"))
        os.symlink(self.tool, self.home / "a link")
        for python in (mine.with_name("python3"), self.home / "a link" / "Scripts" / mine.name):
            for system in ("linux", "darwin"):
                with self.on(system), self.subTest(python):
                    self.entry_of(str(python), "client")
                    self.assertIsNone(self.other())
        self.assertEqual(self.asked, [], "this JobOS was asked of itself")

    def test_two_pythons_of_one_directory_are_two(self):
        """As those of the system are."""
        second = self.scripts / "python3.14.exe"
        second.write_text("another program", encoding="utf-8")
        self.python = self.theirs
        for system in ("linux", "darwin"):
            with self.on(system):
                self.entry_of(str(second), "client")
                self.assertEqual(self.other(), str(second))

    def test_an_entry_that_does_not_run_the_role_as_jobos_writes_it_starts_no_program(self):
        """It can be a person's own program, which the question would start."""
        for system, text in (("linux", "[Service]\nExecStart=/x/python -P -m mine client run\n"),
                             ("linux", "[Service]\nExecStart=/x/mine client run\n"),
                             ("linux", "[Service]\nExecStart=/x/bin/jobos client run\n"),
                             ("linux", "[Unit]\n"),
                             ("darwin", "<plist version='1.0'><dict/></plist>"),
                             ("win32", "mine.exe client run"),
                             ("win32", "python.exe -m mine client run")):
            with self.on(system), self.subTest(text):
                self.entry("client", text=text)
                self.assertIsNone(self.other())
        self.assertEqual(self.asked, [])

    def test_nobody_is_asked_where_this_jobos_has_the_entries(self):
        for system in SYSTEMS:
            with self.on(system):
                self.set_up()
                self.finish()
                self.forget()
        self.assertEqual(self.asked, [])


class LastWords(Another):
    """No role of the other JobOS is said not to run, wherever the command ends."""

    def setUp(self):
        super().setUp()
        self.has("server", "client", runs=False)

    def test_where_uv_fails(self):
        for whole in (True, False):
            with self.subTest(whole=whole), mock.patch.object(update, "_ask_uv", return_value=2), \
                    mock.patch.object(update, "_is_whole", return_value=whole):
                code, _, err = self.run_command()
            self.assertEqual(code, 1)
            self.assertNotIn("does not run", err)
            self.assertIsNone(self.journal())

    def test_where_the_update_cannot_begin(self):
        self.uv = None
        code, _, err = self.run_command()
        self.assertEqual(code, 1)
        self.assertNotIn("does not run", err)

    def test_this_ones_is_said_not_to_run(self):
        self.entry("server")
        out = self.finish()
        self.assertTrue(out.endswith("The server does not run, and no recording reaches it until "
                                     "it does. `jobos server autostart on` starts it.\n"), out)
        self.assertNotIn("The recorder does not run", out)


class WhatAnUpdateHasEnded(Another):
    """A role of the other JobOS can have been ended by an update: by one of a JobOS that is older
    than this rule, as on Windows, where the older one ends both before uv is asked, or by one of
    the other JobOS that broke off. It runs again at the end, and from the other JobOS."""

    def setUp(self):
        super().setUp()
        self.started_with = []

    def detached(self, words):
        self.started_with.append(words)
        return super().detached(words)

    def ended(self, *roles):
        """The other JobOS has the entries for these roles, and the journal names them as ended."""
        self.has(*roles, runs=False)
        files.write_json(update.journal_file(self.dirs),
                         {"jobos": OLD, "ends": {role: self.now - 5 for role in roles}})
        self.installed = NEW

    def test_it_is_started_again_by_its_entry_as_that_stands(self):
        for system in SYSTEMS:
            with self.on(system):
                self.fill()
                self.ended("server", "client")
                held, entries, *_ = self.standing()
                out = self.finish()
                self.assertEqual(self.events, ["start client", "start server"])
                after, entries_after, *_ = self.standing()
                self.assertEqual(entries_after, entries)
                changed = {name for name in {*held, *after} if held.get(name) != after.get(name)}
                self.assertEqual({Path(name).name for name in changed} - {
                    "update.json", "server.json", "status.json", "server.log.pid",
                    "client.log.pid"}, set())
                self.assertEqual([words[0] for words in self.started_with],
                                 [self.python_of_the_entry()] * 2 if system == "win32" else [])
                self.assertEqual(out, (
                    f"Installed: JobOS {NEW}, in the place of {OLD}.\n"
                    f"{self.left_at_the_end('server')}{self.left_at_the_end('client')}"))
                self.started_with.clear()
                self.forget()

    def test_one_that_an_older_jobos_only_meant_to_end_runs_on(self):
        """As on Linux and a Mac, where the first half ends nothing."""
        for system in SYSTEMS:
            with self.on(system):
                self.has("server", "client")
                before = self.standing()
                files.write_json(update.journal_file(self.dirs),
                                 {"jobos": OLD, "ends": {"server": None, "client": None}})
                self.installed = NEW
                self.finish()
                self.assert_untouched(before)
                self.forget()

    def test_settings_that_this_jobos_refuses_are_no_matter_of_the_other(self):
        self.ended("client")
        with mock.patch.object(autostart, "_refusal", return_value="refused"):
            self.finish()
        self.assertEqual(self.events, ["start client"])

    def test_one_that_does_not_start_is_named_and_stays_in_the_journal(self):
        for system in SYSTEMS:
            with self.on(system):
                self.ended("client")
                self.falls.add("client")
                _, err = self.fails()
                self.assertTrue(err.startswith("jobos: the recorder was not started again: it "
                                               "ended right after its start. "), err)
                self.assertEqual(list(self.journal()["ends"]), ["client"])
                self.forget()

    def test_before_the_update_it_is_said_what_becomes_of_it(self):
        self.ended("client")
        with mock.patch.object(update, "_ask_uv", return_value=2):
            code, out, err = self.run_command()
        self.assertEqual((code, self.events), (1, []))
        self.assertIn(f"{self.left('client')} The recorder was ended by an update that did not "
                      "come to its end; it is started again after this one.\n", out)
        self.assertIn("`jobos update --finish` starts the recorder again", err)
        self.assertEqual(list(self.journal()["ends"]), ["client"])


class OnWindows(Another):
    """What runs from the directory of this JobOS is in the way of its update, and nothing else."""

    def setUp(self):
        super().setUp()
        self.system = "win32"
        self.has("client", runs=False)

    def in_the_way(self, jobos):
        """The person has started a recorder from this JobOS or from that one."""
        self.starts("client", by="hand", jobos=jobos)
        return update._hindrance(update.look(self.dirs), copy=False)

    def test_a_role_that_a_person_started_from_the_other_jobos_is_not(self):
        self.assertIsNone(self.in_the_way(OTHERS))

    def test_one_that_was_started_from_this_jobos_is_named_by_its_program(self):
        said = self.in_the_way(OLD)
        self.assertIn(f"{self.tool / 'Scripts' / 'pythonw.exe'} (process {PIDS['client'] + 1000})",
                      said)
        self.assertNotIn("the recorder", said)


class HasJobos(unittest.TestCase):
    """The question to another Python, asked of real ones."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()

    def tool(self, name, main=None):
        """An environment as uv makes one for a tool, with a package `jobos` whose program is
        `main`. Returns its Python."""
        place = self.tmp / name
        venv.EnvBuilder(symlinks=os.name == "posix").create(place)
        if main is not None:
            [library] = [*place.glob("lib/python3.*/site-packages"),
                         *place.glob("Lib/site-packages")][:1]
            (library / "jobos").mkdir()
            (library / "jobos" / "__init__.py").write_text("", encoding="utf-8")
            (library / "jobos" / "__main__.py").write_text(main, encoding="utf-8")
        return str(place / ("bin/python" if os.name == "posix" else r"Scripts\pythonw.exe"))

    def test_a_python_has_the_jobos_of_its_own_directory_alone(self):
        """The two are links to one file. A variable of the terminal, by which any Python finds a
        JobOS, is none that the start at login has."""
        with_it, without = self.tool("it's here", "print('0.0.1')"), self.tool("without")
        with mock.patch.dict(os.environ, {"PYTHONPATH": str(Path(jobos.__file__).parents[1])}):
            self.assertIs(update._has_jobos(with_it), True)
            self.assertIs(update._has_jobos(without), False)
        if os.name == "posix":
            self.assertTrue(os.path.samefile(with_it, without))

    def test_a_package_that_does_not_start_is_none(self):
        self.assertIs(update._has_jobos(self.tool("broken", "raise SystemExit(1)")), False)

    def test_a_python_that_is_gone_has_none(self):
        self.assertIs(update._has_jobos(str(self.tmp / "gone" / "python")), False)

    def test_one_that_does_not_answer_in_time_is_not_taken_to_be_gone(self):
        with mock.patch.object(subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("python", 60)):
            self.assertIs(update._has_jobos("python"), True)


if __name__ == "__main__":
    unittest.main()
