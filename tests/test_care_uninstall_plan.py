"""`jobos uninstall` before it changes anything: what it finds, the plan and the two questions."""

import contextlib
import hashlib
import io
import itertools
import json
import os
import plistlib
import re
import shutil
import socket
import subprocess
import sys
import time
import unittest
from dataclasses import replace
from pathlib import Path, PureWindowsPath
from unittest import mock

import jobos
from jobos import about, autostart, files, hermes, paths, programs, ring, uninstall
from jobos.client import deletions, pairing
from jobos.client import run as client_run
from jobos.client.describe import moment
from jobos.client.reader import run as reader_run
from jobos.client.recorder import macos, macos_build
from jobos.server import run as server_run
from jobos.server import running
from jobos.server.store import Store
from jobos.setup import Terminal
from tests.care_uninstall_support import (
    POWERSHELLS, T0, Computer, in_powershell, listing, placed_one_by_one, words_in_cmd,
    words_in_windows_powershell)

EVERYTHING = "the recordings, the records and the settings"
ELSEWHERE = ("Pictures of the recorded screen that another Hermes agent looked at are not in this "
             "plan: they lie in cache/scratch/jobos-screens below the home of that agent, or in "
             "jobos-screens in the temporary directory that it was started with.")
BOTH = ("what starts the recorder and the server at login, the pairing with Acme Ltd, JobOS's "
        "plugin in Hermes, logs and working files")
FIRST, SECOND = (f"Remove JobOS: {BOTH} and the tool? [y/N] ",
                 f"Delete {EVERYTHING} as well? It cannot be undone. [y/N] ")
"""The two questions of a computer that `Plan.both` has set up."""
WITH_DATA = (f"Remove JobOS: {BOTH}, the tool, the recordings, the records and the settings? "
             "[y/N] ")


class Plan(Computer):
    def look(self):
        return uninstall.look(self.dirs)

    def told(self, things):
        """The lines of a group of the plan, with the test's own directory left out."""
        return [str(thing).replace(str(self.tmp) + os.sep, "") for thing in things]

    def both(self):
        """A server with two computers, one of them this one, a recorder with something in its
        ring, an agent, and an entry for each role."""
        [(own, token), _] = self.server_is_here(["desk", "laptop"])
        self.paired(client=own.id, token=token)
        self.recording()
        self.recording("a")
        self.agent()
        for role in uninstall.ROLES:
            self.entry(role)


class Look(Plan):
    def test_a_home_with_both_roles_an_agent_and_a_pairing(self):
        self.both()
        self.recorder_runs()
        plan = self.look()
        self.assertEqual([(role.name, role.runs, role.entry) for role in plan.roles], [
            ("client", True, "the systemd user unit jobos-client.service"),
            ("server", False, "the systemd user unit jobos-server.service")])
        state = self.dirs.state
        logs = sum(path.stat().st_size for path in state.rglob("*") if path.is_file())
        status = (self.dirs.data / "ring" / "status.json").stat().st_size
        self.assertEqual([str(thing) for thing in plan.removed], [
            "the recorder, which runs now, and what starts it at login",
            "what starts the server at login",
            "the pairing with Acme Ltd (its server does not run now, so it is not told and takes "
            "none of the last 2 recordings)",
            f"the plugin of the Hermes agent at {self.agents}, with its settings and its daily job",
            f"logs and working files, {logs} bytes in {state}",
            f"the recorder's working files, {status} bytes in {self.dirs.data / 'ring'}"])
        records = (self.dirs.data / "server.db").stat().st_size
        settings = sum((self.dirs.config / name).stat().st_size
                       for name in ("server.json", "owner-token", "agents.json"))
        self.assertEqual([(thing.what, thing.path, thing.size) for thing in plan.kept], [
            ("the recordings and the records", self.dirs.data, records + 5000 + 4000),
            ("the settings", self.dirs.config, settings)])
        self.assertEqual(plan.data, ("the recordings", "the records", "the settings"))
        self.assertEqual(plan.foreign, ("uv", "ffmpeg", "Hermes"))
        self.assertEqual(plan.notes, (
            "The server that this computer is paired with does not run now, so it takes none of "
            f"the last 2 recordings, which stay in {self.dirs.data / 'ring'} unless you have the "
            "recordings deleted. To have it do its part first, answer no, start it with `jobos "
            "server run` in a terminal of its own, and run `jobos uninstall` again.",
            "A computer is still paired with this server: laptop (acme). It goes on recording "
            "after this and can no longer deliver. `jobos client leave` ends that, typed on that "
            "computer and not on this one.", ELSEWHERE))
        self.assertEqual((plan.sharing, plan.tool), ("", uninstall.Tool(
            self.prefix, tuple(self.a_program("uv")))))

    def test_two_roles_of_which_the_same_is_true_stand_in_one_line(self):
        self.server_runs()
        self.recorder_runs()
        for role in uninstall.ROLES:
            self.entry(role)
        self.assertEqual(str(self.look().removed[0]), "the recorder and the server, which run "
                                                      "now, and what starts them at login")

    def test_a_server_alone(self):
        self.server_is_here(["desk", "laptop"])
        self.entry("server")
        plan = self.look()
        self.assertEqual(self.told(plan.removed), [
            "what starts the server at login",
            *self.told([f"logs and working files, 700 bytes in {self.dirs.state}"])])
        self.assertEqual(plan.data, ("the recordings", "the records", "the settings"))
        self.assertEqual(plan.notes, (
            "2 computers are still paired with this server: desk (acme) and laptop (acme). They go "
            "on recording after this and can no longer deliver. `jobos client leave` ends that, "
            "typed on each of them and not on this one.", ELSEWHERE))
        self.hermes = None
        self.assertNotIn(ELSEWHERE, self.look().notes, "this computer has no agents")

    NOT_TOLD = ("Whether other computers are paired with this server is not told here: %s. `jobos "
                "server clients` lists each one that is. Another computer on that list goes on "
                "recording after this and can no longer deliver. `jobos client leave` ends that, "
                "typed on that computer and not on this one.")
    """Of this computer it would not be true: if it is one of them, the command has it leave."""

    def test_the_records_of_a_server_that_may_run_are_not_opened(self):
        """SQLite would write files beside them, and take part in the server's locks."""
        self.server_is_here(["desk"])
        before = listing(self.dirs.data)
        for runs, self.listed in ((True, []), (None, None)):
            with self.subTest(runs), mock.patch.object(running, "runs", return_value=runs), \
                    mock.patch.object(uninstall.sqlite3, "connect") as opens:
                self.assertEqual(self.look().notes[0], self.NOT_TOLD % (
                    "its records are not read while it can be writing them"))
                opens.assert_not_called()
        self.assertEqual(listing(self.dirs.data), before)

    def test_records_that_a_server_did_not_close_are_not_opened(self):
        """What it wrote last is in a log beside them, and SQLite would work it in, or make a file
        for the readers of it."""
        self.server_is_here(["desk"])
        records = server_run.store_path(self.dirs)
        for ending in ("-wal", "-journal"):
            with self.subTest(ending):
                log = records.with_name(records.name + ending)
                log.write_bytes(b"x")
                before = listing(self.dirs.data)
                self.assertEqual(self.look().notes[0], self.NOT_TOLD % (
                    f"it was ended before it had put everything into its records, as {log} says"))
                self.assertEqual(listing(self.dirs.data), before)
                log.unlink()
        before = listing(self.dirs.data)
        self.assertIn("desk (acme)", self.look().notes[0])
        self.assertEqual(listing(self.dirs.data), before, "SQLite made no file there for a moment")

    def test_a_pairing_with_this_homes_own_server_is_known_without_its_records(self):
        """By the directory in which the server keeps what this computer delivered, or by where it
        says that it listens."""
        [(own, token)] = self.server_is_here(["desk"])
        records, wrote = server_run.store_path(self.dirs), running.state_file(self.dirs)
        self.put(records.with_name(records.name + "-wal"))
        kept = self.dirs.data / "jobs" / "acme" / "recordings" / own.id / "20260314"
        for server, listens, is_there, own_server in (
                ("http://desk.example:8760", None, True, True),
                ("http://desk.example:8760", None, False, False),
                ("http://127.0.0.1:8760", {"host": "0.0.0.0", "port": 8760}, False, True),
                ("http://192.0.2.10:8760", {"host": "192.0.2.10", "port": 8760}, False, True),
                ("http://192.0.2.11:8760", {"host": "192.0.2.10", "port": 8760}, False, False),
                ("http://127.0.0.1:8760", {"host": "127.0.0.1", "port": 8761}, False, False),
                ("http://localhost", {"host": "127.0.0.1", "port": 80}, False, True),
                ("https://localhost", {"host": "127.0.0.1", "port": 443}, False, True),
                ("http://127.0.0.1:x", {"host": "127.0.0.1", "port": 80}, False, False),
                ("http://127.0.0.1:8760", "damaged", False, False)):
            with self.subTest(server=server, listens=listens, is_there=is_there):
                self.paired(server, client=own.id, token=token)
                if listens is None:
                    wrote.unlink(missing_ok=True)
                else:
                    files.write_json(wrote, {**listens, "pid": 2**22 + 1}
                                     if isinstance(listens, dict) else [])
                if is_there:
                    self.put(kept / ring.segment_name("v", T0))
                elif kept.exists():
                    uninstall.shutil.rmtree(kept.parent)
                self.assertEqual(self.look().own_server, own_server)

    def test_a_computer_that_has_left_or_was_revoked_is_not_named(self):
        [(desk, token), (laptop, _)] = self.server_is_here(["desk", "laptop"])
        records = Store(server_run.store_path(self.dirs))
        records.revoke(desk.id)
        records.leave(laptop.id)
        records.close()
        self.assertEqual(self.look().notes, (ELSEWHERE,))

    def test_a_client_alone(self):
        self.paired()
        self.recording()
        plan = self.look()
        self.assertEqual([thing.what for thing in plan.removed], [
            "the pairing with Acme Ltd (the server is told; 1 recording is offered to it first, "
            "for at most 30 seconds)",
            "logs and working files"])
        self.assertEqual([str(thing) for thing in plan.kept],
                         [f"the recordings, 2.0 KB in {self.dirs.data}", self.notes()])
        self.assertEqual(plan.data, ("the recordings",), "the pairing is none of the settings")

    def notes(self):
        """What the plan says of the notes about the ring where the server is offered some of it, or
        has some."""
        size = pairing.recorded_for_file(self.dirs).stat().st_size
        return f"the notes of which recordings a server has, {size} bytes in {self.dirs.state}"

    def test_what_an_earlier_pairing_has_left_in_the_ring_is_offered_to_no_server(self):
        """A pass of the recorder sets that aside. It is delivered under no pairing."""
        self.paired()
        self.recording()
        for start in (T0 - 2 * 86400, T0 - 3 * 86400):
            self.recording(start=start)
        plan = self.look()
        self.assertEqual(plan.removed[0].what, "the pairing with Acme Ltd (the server is told; 1 "
                                               "recording is offered to it first, for at most 30 "
                                               "seconds)")
        self.assertEqual([str(thing) for thing in plan.kept], [
            f"the recordings, 6.0 KB in {self.dirs.data}",
            "among them 2 recordings of an earlier pairing that no server has, 4.0 KB in "
            f"{self.dirs.data / 'ring'}", self.notes()])

    def test_nothing_is_set_up(self):
        plan = self.look()
        self.assertEqual((plan.roles, plan.removed, plan.kept, plan.data, plan.notes),
                         ((), (), (), (), (ELSEWHERE,)))
        self.assertFalse(plan.set_up)
        self.hermes = None
        self.assertEqual(self.look().notes, ())

    def test_a_deletion_that_waits_is_named_with_its_stretch_and_its_server(self):
        known = self.paired()
        deletions.add(self.dirs, T0, T0 + 600, known)
        done = deletions.add(self.dirs, T0 + 900, T0 + 1200, known)
        deletions.note(self.dirs, done, request=deletions.DONE)
        named = [str(thing) for thing in self.look().removed if "deletion" in thing.what]
        self.assertEqual(named, [
            "a deletion that waits for the server at http://192.0.2.10:8760, of what this computer "
            f"recorded from {moment(T0, time.time())} to {moment(T0 + 600, time.time())} (the "
            "server is asked once more)"])
        [waits] = [one for one in deletions.entries(self.dirs) if one.id != done.id]
        deletions.note(self.dirs, waits, answer={"number": 1, "recordings": 2, "bytes": 3000,
                                                 "meetings": 1, "notes": 0, "unfinished": 1,
                                                 "removed": None})
        [named] = [str(thing) for thing in self.look().removed if "deletion" in thing.what]
        self.assertTrue(named.startswith("a deletion that the server at http://192.0.2.10:8760 has "
                                         "not finished yet, of what this computer recorded from "),
                        named)

    def test_a_server_that_this_computer_has_left_is_not_asked(self):
        """The request can be made only under the pairing that the deletion was asked under."""
        known = self.paired()
        for more in ({"server": "http://192.0.2.77:8760"}, {"client": "c_earlier"}):
            deletions.note(self.dirs, deletions.add(self.dirs, T0, T0 + 600, known), **more)
        for paired in (True, False):
            with self.subTest(paired=paired):
                self.assertEqual([str(thing).rpartition(" (")[2] for thing in self.look().removed
                                  if thing.what.startswith("a deletion that waits ")],
                                 ["this computer is no longer paired with it, so it is not "
                                  "asked)"] * 2)
            pairing.clear(self.dirs)

    def test_recordings_that_no_server_has_are_named_where_they_are(self):
        paths.prepare(self.dirs)
        self.recording()
        aside = client_run.set_aside_dir(self.dirs)
        for start in (T0, T0 + 300, T0 + 600):
            self.recording(start=start, where=aside / "20260313T080000-globex")
        plan = self.look()
        data = self.dirs.data
        self.assertEqual([str(thing) for thing in plan.kept], [
            f"the recordings, 8.0 KB in {data}",
            f"among them 1 recording that no server has, 2.0 KB in {data / 'ring'}",
            "among them 3 recordings of an earlier pairing that no server has, 6.0 KB in "
            f"{data / 'set-aside'}"])

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "needs a directory that is shut")
    def test_a_directory_that_cannot_be_read_ends_the_command_before_a_question(self):
        """What is in it could not be named, and there would seem to be nothing."""
        self.server_is_here()
        self.paired()
        for directory in (self.dirs.config, self.dirs.data, self.dirs.state):
            for mode in (0, 0o300):
                with self.subTest(directory=directory, mode=mode):
                    directory.chmod(mode)
                    try:
                        status, out, err = self.uninstall(answers=["y", "y"])
                    finally:
                        directory.chmod(0o700)
                    self.assertEqual((status, out, self.asked), (1, "", []))
                    self.assertRegex(err, f"^jobos: {re.escape(str(directory))}.* cannot be used: "
                                          "Permission denied\n$")

    def test_what_jobos_has_in_the_data_directory_is_named_and_asked_about(self):
        paths.prepare(self.dirs)
        files.write_json(self.dirs.config / "recorder.json", {"fps": 5})
        for name, called in (("server.db.before-0.0.1", "the records"),
                             ("jobs/acme/meetings/20260314T1015-0123.txt", "the recordings"),
                             ("old ring/v-20260314T101500.mkv", "the recordings")):
            with self.subTest(name=name):
                path = self.put(self.dirs.data / name, 40)
                plan = self.look()
                self.assertEqual(plan.data, (called, "the settings"))
                self.assertEqual(plan.kept[0], uninstall.Thing(called, self.dirs.data, 40))
                _, out, _ = self.uninstall(answers=["y", "n"])
                self.assertEqual(self.asked[1:], [
                    f"Delete {called} and the settings as well? It cannot be undone. [y/N] "])
                self.assertEqual(path.stat().st_size, 40)
                path.unlink()

    def test_a_file_of_the_persons_among_the_data_is_named_and_not_asked_about(self):
        self.server_is_here()
        self.put(self.dirs.data / "films" / "summer.mkv")
        self.put(self.dirs.data / "ring" / "notes.txt")
        plan = self.look()
        self.assertEqual(plan.data, ("the recordings", "the records", "the settings"))
        self.assertEqual(plan.others, (f"films in {self.dirs.data}",
                                       f"notes.txt in {self.dirs.data / 'ring'}"))
        _, out, _ = self.uninstall(answers=["n"])
        self.assertIn(f"Not JobOS's, and left where it is:\n  films in {self.dirs.data}\n"
                      f"  notes.txt in {self.dirs.data / 'ring'}\n", out)

    def test_a_pairing_whose_file_is_damaged_is_named_and_is_none_of_the_settings(self):
        paths.prepare(self.dirs)
        self.put(self.dirs.config / "client.json", 60)
        self.put(self.dirs.config / "reader.json", 20)
        plan = self.look()
        self.assertEqual(plan.removed, (uninstall.Thing("what is left of a pairing",
                                                        self.dirs.config, 80),))
        self.assertEqual((plan.known, plan.kept, plan.data), (None, (), ()))

    def test_the_reader_that_is_on_has_its_tab_in_the_plan(self):
        self.paired()
        reader_run.switch_on(self.dirs, ["You"])
        self.assertIn("the tab of the reader of chats in Chrome",
                      [str(thing) for thing in self.look().removed])
        self.assertEqual((self.look().sessions, self.look().reads), (("jobos-acme",), True))
        self.put(self.dirs.state / "reader" / "jobos-globex" / "recorder.lock")
        self.put(self.dirs.state / "reader" / "mine.txt")
        self.assertEqual(self.look().sessions, ("jobos-globex", "jobos-acme"))
        reader_run.switch_off(self.dirs)
        plan = self.look()
        self.assertEqual((plan.sessions, plan.reads), (("jobos-globex",), False))
        self.assertNotIn("reader", " ".join(map(str, plan.removed)))

    def test_what_a_pass_keeps_is_named_and_stays_in_any_case(self):
        paths.prepare(self.dirs)
        self.put(self.dirs.data / "passes" / "minutes" / "notes.db", 40)
        plan = self.look()
        self.assertEqual(plan.kept, (uninstall.Thing(
            "what the passes of installed packages keep", self.dirs.data / "passes", 40),))
        self.assertEqual(plan.data, (), "there is nothing to ask the second question about")

    def test_the_directories_that_the_recorders_settings_name_are_read(self):
        ringed, logs = self.tmp / "elsewhere", self.tmp / "logs"
        files.write_json(self.dirs.config / "recorder.json", {
            "root": str(ringed), "log_path": str(logs / "recorder.log"), "state_dir": "beside",
            "status_path": 7})
        self.recording(where=ringed)
        self.bookkeeping(ringed)
        self.put(logs / "recorder.log", 50)
        plan = self.look()
        self.assertEqual(plan.removed, (), "a setting says where a file is, and not whose it is")
        self.assertEqual(self.told(plan.kept)[0], "the recorder's recordings, 2.0 KB in elsewhere")
        self.assertEqual(plan.data, (f"the 1 recording in {ringed}", "the settings"))
        names = [ringed / name for name in ("recorder.lock", "status.json", "tracks.json")]
        self.assertEqual(plan.notes, (
            ELSEWHERE,
            "The recorder's settings name beside as `state_dir`, which is not a whole path. JobOS "
            "cannot tell where that is and leaves what is there.",
            "The recorder's settings name places outside JobOS's directories. What it wrote there "
            "stays, because a file of yours can have the name: "
            f"{names[0]}, {names[1]}, {names[2]} and {logs / 'recorder.log'}."))

    def test_recordings_in_the_directory_of_the_logs_are_no_logs(self):
        """The recorder's settings can put the ring anywhere."""
        paths.prepare(self.dirs)
        files.write_json(self.dirs.config / "recorder.json",
                         {"root": str(self.dirs.state / "ring")})
        self.recording()
        self.put(self.dirs.state / "recorder.log", 30)
        plan = self.look()
        self.assertEqual([(thing.what, thing.size) for thing in plan.removed],
                         [("logs and working files", 30)])
        self.assertIn(uninstall.Thing("the recorder's recordings", self.dirs.state / "ring", 2000),
                      plan.kept)

    @placed_one_by_one
    def test_logs_in_the_directory_of_the_data_go_without_it(self):
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": os.environ["XDG_DATA_HOME"]}):
            self.recording()
            self.put(self.dirs.data / "recorder.log", 30)
            plan = self.look()
            self.assertEqual(plan.removed,
                             (uninstall.Thing("logs and working files", self.dirs.data, 30),))
            self.assertEqual(plan.kept, (
                uninstall.Thing("the recordings", self.dirs.data, 2000),
                uninstall.Thing("among them 1 recording that no server has",
                                self.dirs.data / "ring", 2000)))

    def test_what_lies_beside_the_three_in_the_directory_around_them_is_named(self):
        """That one has JobOS's name on a Mac and on Windows, so a person takes it for JobOS's. One
        that `JOBOS_HOME` names is the person's, with what is in it."""
        for system in ("darwin", "win32"):
            with self.subTest(system):
                dirs = paths.dirs({}, platform=system, home=self.tmp / system)
                around = dirs.state.parent
                for name in ("state/server.log", "state/mine.txt", "notes.txt", "films/x.mkv"):
                    self.put(around / name)
                plan, report = uninstall.look(dirs), uninstall.Report()
                there = (f"films and notes.txt in {around}", f"mine.txt in {dirs.state}")
                self.assertEqual(plan.others, there)
                uninstall._remove_files(plan, True, report)
                self.assertEqual(report.foreign, [f"{one}." for one in there])
                self.assertEqual(sorted(os.listdir(around)), ["films", "notes.txt", "state"])
        with self.copy(self.tmp / "named"):
            self.put(self.dirs.state / "server.log")
            self.put(self.dirs.state.parent / "notes.txt")
            self.assertEqual(self.look().others, ())

    def test_what_lies_in_the_temporary_directory_is_known_by_its_whole_name(self):
        played = self.put(self.temp / "jobos-play-1773483300-ab_9xy01.mp4", 300)
        seen = [self.put(self.temp / "jobos-screens" / "acme" / name, 20)
                for name in ("c_0123456789ab-1773483300.jpg", "screen-1773483300.4711.tmp")]
        for name in ("jobos-play-birthday.mp4", "jobos-play-1773483300-ab_9xy01.mp4.txt",
                     "my-jobos-play-1773483300-ab_9xy01.mp4", "jobos-play-1773483300-cut.mp4"):
            self.neighbor(played, name)
        for name in ("holiday.jpg", "c_0-1773483300.png", "screen-1.jpg.bak"):
            self.neighbor(seen[0], name)
        self.assertEqual(uninstall._made_to_play(), [played])
        self.assertEqual(sorted(uninstall._looked_at()), sorted(seen))
        self.assertEqual(self.told(self.look().removed), [
            "copies of recordings that were made to be played, 300 bytes in temp",
            f"pictures of the recorded screen that an agent looked at, 40 bytes in "
            f"temp{os.sep}jobos-screens"])

    @unittest.skipUnless(os.name == "posix", "sockets with a name in a directory")
    def test_a_socket_is_a_leftover_once_its_recorder_is_gone(self):
        gone, another = (subprocess.Popen([sys.executable, "-c", ""]) for _ in range(2))
        gone.wait()
        another.wait()
        with contextlib.chdir(self.runtime):        # the name of a socket is short
            for number in (gone.pid, os.getpid()):
                with socket.socket(socket.AF_UNIX) as made:
                    made.bind(f"jobos-ring-{number}.sock")
        left = self.runtime / f"jobos-ring-{gone.pid}.sock"
        self.neighbor(left, "jobos-ring-1.sock.txt")
        self.put(self.runtime / f"jobos-ring-{another.pid}.sock")        # no socket
        self.assertEqual(uninstall._sockets(), [left])
        self.assertIn(uninstall.Thing("what a recorder that was killed has left", self.runtime),
                      self.look().removed)
        with mock.patch.object(autostart, "_system", lambda: "darwin"):
            self.assertEqual(uninstall._sockets(), [])
        with mock.patch.object(uninstall.os, "getuid", return_value=os.getuid() + 1):
            self.assertEqual(uninstall._sockets(), [], "it is another account's")

    def test_only_what_the_plugin_would_write_is_a_picture_that_an_agent_looked_at(self):
        """A person's pictures are left, in a directory of their own or beside JobOS's, and so are
        directories of whichever other name, also empty ones."""
        top = self.temp / "jobos-screens"
        job, client = "a" * 63, "c" * 64
        ours = [self.put(top / name) for name in (
            f"{job}/{client}-1773483300.jpg", "acme-2/screen-1773483300.4711.tmp",
            "acme-2/c_0123456789ab-1773483300.jpg", "screen-1773483300.jpg")]
        for name in ("My Photos/holiday-1.jpg", "Acme/screen-1773483300.jpg", "-a/screen-1.jpg",
                     f"{job}a/screen-1773483300.jpg", f"acme-2/{client}c-1773483300.jpg",
                     "acme-2/holiday.jpg", "acme-2/a b-1.jpg", "acme-2/screen-1.jpg.tmp",
                     "acme-2/2026/screen-1773483300.jpg"):
            self.put(top / name)
        for name in ("My Notes", "acme_3", "empty"):
            (top / name).mkdir()
        self.put(top / "a-file")
        self.assertEqual(sorted(uninstall._looked_at()), sorted(ours))
        self.assertEqual([path.name for path in uninstall._screens()],
                         [job, "acme-2", "empty", "jobos-screens"])

    @unittest.skipUnless(os.name == "posix", "an account has a number there")
    def test_what_another_account_has_put_into_the_temporary_directory_is_left(self):
        self.put(self.temp / "jobos-play-1773483300-ab_9xy01.mp4")
        self.put(self.temp / "jobos-screens" / "acme" / "screen-1773483300.jpg")
        self.assertEqual(len(self.look().removed), 2)
        with mock.patch.object(uninstall.os, "getuid", return_value=os.getuid() + 1):
            self.assertEqual((uninstall._made_to_play(), uninstall._screens()), ([], []))

    def test_the_agent_that_hermes_uses_is_found_where_no_list_names_it(self):
        """An older JobOS kept no list of the agents."""
        self.agent()
        hermes.agents_file(self.dirs).unlink()
        self.assertEqual(self.look().agents,
                         ({"home": str(self.agents), "profile": None, "job": ""},))
        settings = self.agents / "settings.json"
        settings.write_text(settings.read_text(encoding="utf-8").replace(
            "owner-token", "another").replace("server.json", "another.json"), encoding="utf-8")
        self.assertEqual(self.look().agents, (), "it works for another JobOS")
        self.hermes = None
        self.agent()
        self.assertEqual([agent["home"] for agent in self.look().agents], [str(self.agents)])

    def test_the_agent_of_the_list_is_named_once(self):
        self.agent()
        self.assertEqual(len(self.look().agents), 1)

    def of_another_jobos(self, home):
        """The settings of an agent name the files of another JobOS. Returns the first of them."""
        file, other = home / "settings.json", self.tmp / "other"
        held = json.loads(file.read_text(encoding="utf-8"))
        told = held["plugins"]["entries"]["jobos"]["settings"]
        for name, path in hermes.own_files(self.dirs).items():
            above = "config" if Path(path).parent == self.dirs.config else "state"
            self.assertEqual(told[name], path)
            told[name] = str(other / above / Path(path).name)
        file.write_text(json.dumps(held), encoding="utf-8")
        return other / "config" / "owner-token"

    def test_the_plugin_of_another_jobos_is_told_of_as_one_that_stays(self):
        home, theirs = self.agent(), self.agent(self.agents / "profiles" / "work", "work")
        file, plan = self.of_another_jobos(theirs), self.look()
        self.assertEqual([thing.what for thing in plan.removed if "plugin" in thing.what], [
            f"the plugin of the Hermes agent at {home}, with its settings and its daily job"])
        self.assertIn(f"The plugin in the Hermes agent at {theirs} stays: the settings of that "
                      f"agent name {file}, so it works for another JobOS.", plan.notes)
        with mock.patch.object(uninstall, "_become"):
            status, out, _ = self.uninstall("--yes")
        self.assertEqual(status, 0)
        removed, _, kept = out.partition("\nRemoved:\n")[2].partition("Kept:\n")
        said = f"  The Hermes agent at {theirs} works for another JobOS: its settings name {file}."
        self.assertEqual((said in removed, said in kept), (False, True), out)
        self.assertTrue((theirs / "plugins" / "jobos" / "plugin.yaml").exists())
        self.assertEqual(hermes.known_agents(self.dirs), [])

    @unittest.skipUnless(os.name == "posix", "makes a link")
    def test_it_is_told_of_also_where_no_plugin_goes(self):
        """The line that is given there takes out what is for this JobOS alone."""
        home, theirs = self.agent(), self.agent(self.agents / "profiles" / "work", "work")
        file, listed = self.of_another_jobos(theirs), hermes.agents_file(self.dirs)
        listed.rename(self.tmp / "list")
        os.symlink(self.tmp / "list", listed)
        self.assertEqual([said for said in self.look().notes if said.startswith("The plugin ")], [
            f"The plugin stays in the Hermes agent at {home} and the Hermes agent at {theirs}: "
            f"taking it out changes JobOS's list of agents, and {listed} is a link. `jobos hermes "
            "remove` takes it out.",
            f"The plugin in the Hermes agent at {theirs} stays: the settings of that agent name "
            f"{file}, so it works for another JobOS."])

    def test_the_daily_job_of_an_agent_is_promised_where_a_time_is_set(self):
        """Without one it is said that it goes if there is one: a time that was taken back leaves
        its job until Hermes loads the plugin again."""
        home, settings = self.agent(), self.agents / "settings.json"
        held = settings.read_text(encoding="utf-8")
        for evening, fails, daily in (
                ('"18:30"', "", "its settings and its daily job"),
                ('""', "", "its settings, and with its daily job if one is set"),
                ('"18:30"', "config get", "its settings, and with its daily job if one is set")):
            settings.write_text(held.replace('"18:30"', evening), encoding="utf-8")
            with self.subTest(daily, fails=fails), \
                    mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": fails}):
                self.assertIn(f"the plugin of the Hermes agent at {home}, with {daily}",
                              [thing.what for thing in self.look().removed])

    def test_what_a_person_has_put_beside_the_plugin_is_among_what_is_left(self):
        """As the summary has it. What Python keeps there goes with the plugin."""
        plugin = self.agent() / "plugins" / "jobos"
        for name in ("mine.txt", "notes/today.txt", "__pycache__/tools.cpython-311.pyc"):
            self.put(plugin / name)
        self.assertEqual(self.look().others,
                         (f"mine.txt in {plugin}", f"today.txt in {plugin / 'notes'}"))
        _, out, _ = self.uninstall("--yes")
        self.assertIn(f"  What JobOS did not put there stays: {plugin / 'mine.txt'}, "
                      f"{plugin / 'notes' / 'today.txt'}.\n", out)
        self.assertEqual(sorted(path.name for path in plugin.rglob("*")),
                         ["mine.txt", "notes", "today.txt"])

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "needs a directory that is shut")
    def test_beside_a_plugin_that_cannot_be_looked_into_nothing_is_named(self):
        plugin = self.agent() / "plugins" / "jobos"
        self.put(plugin / "mine.txt")
        self.addCleanup(plugin.chmod, 0o700)
        for mode in (0, 0o400):         # the second lets the names be read, and nothing else
            plugin.chmod(mode)
            self.assertEqual(self.look().others, ())

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_plugin_that_a_person_has_linked_is_among_what_is_left(self):
        home, disk = self.agent(), self.tmp / "disk"
        (home / "plugins" / "jobos").rename(disk)
        os.symlink(disk, home / "plugins" / "jobos")
        self.assertEqual(self.look().others, (f"jobos, a link, in {home / 'plugins'}",))

    UNLISTED = ("The Hermes agent `{0}` has JobOS's plugin and is not on JobOS's list, so it is "
                "not in this plan. `jobos hermes remove --profile {0}` takes JobOS out of it, as "
                "long as the tool is there.")

    HOW_TO = ("A Hermes agent with a name of its own that an older JobOS was installed for is not "
              "on JobOS's list, and is not in this plan. `jobos hermes remove --profile NAME` "
              "takes JobOS out of it, as long as the tool is there.")

    def test_an_agent_with_a_name_that_has_the_plugin_and_is_on_no_list_is_named(self):
        """An older JobOS kept no list. The line that is given takes the plugin out."""
        profiles = self.agents / "profiles"
        self.agent()
        for name in ("work", "at-home", "of-another"):
            self.agent(profiles / name, name)
        self.of_another_jobos(profiles / "of-another")
        for name in ("no-plugin", ".deleted"):
            (profiles / name).mkdir()
        shutil.copytree(profiles / "work", profiles / "work.bak")     # Hermes takes no such name
        listed = hermes.agents_file(self.dirs)
        files.write_json(listed, hermes.known_agents(self.dirs)[:1])
        self.assertEqual([said for said in self.look().notes if "on JobOS's list" in said],
                         [self.UNLISTED.format(name) for name in ("at-home", "work")])
        for name in ("at-home", "work"):
            self.assertEqual(self.run_command("hermes", "remove", "--profile", name)[0], 0)
            self.assertFalse((profiles / name / "plugins" / "jobos").exists())
        self.assertNotIn("on JobOS's list", str(self.look().notes))

    def test_the_agent_without_a_name_is_named_where_hermes_uses_another_one(self):
        self.agent()
        self.agent(self.agents / "profiles" / "work", "work")
        hermes.agents_file(self.dirs).unlink()
        (self.agents / "active_profile").write_text("work", encoding="utf-8")
        plan = self.look()
        self.assertEqual([agent["home"] for agent in plan.agents],
                         [str(self.agents / "profiles" / "work")])
        self.assertIn(self.UNLISTED.format("default"), plan.notes)

    def test_where_the_agents_cannot_be_looked_for_the_person_is_told_how_to(self):
        """Hermes does not say where it has them, or what is there cannot be read."""
        self.assertNotIn(self.HOW_TO, self.look().notes)
        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "config path"}):
            self.assertIn(self.HOW_TO, self.look().notes)
        (self.agents / "profiles").write_text("no directory", encoding="utf-8")
        self.assertIn(self.HOW_TO, self.look().notes)
        self.hermes = None
        self.assertNotIn(self.HOW_TO, self.look().notes)

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "needs a directory that is shut")
    def test_an_agent_that_this_account_cannot_look_into_ends_nothing(self):
        """Nobody can tell whether it has the plugin. The others are named as before."""
        profiles = self.agents / "profiles"
        self.agent()
        for name in ("shut", "work"):
            self.agent(profiles / name, name)
        listed = hermes.agents_file(self.dirs)
        files.write_json(listed, hermes.known_agents(self.dirs)[:1])
        for shut in (profiles / "shut" / "plugins" / "jobos", profiles / "shut"):
            shut.chmod(0)
            self.addCleanup(shut.chmod, 0o700)
            self.assertEqual([said for said in self.look().notes if "on JobOS's list" in said],
                             [self.UNLISTED.format("work"), self.HOW_TO])
            shut.chmod(0o700)

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "needs a directory that is shut")
    def test_of_an_agent_on_no_list_that_cannot_be_looked_into_its_settings_tell(self):
        home = self.agent()
        hermes.agents_file(self.dirs).unlink()
        (home / "plugins").chmod(0)
        self.addCleanup((home / "plugins").chmod, 0o700)
        self.assertEqual([agent["home"] for agent in self.look().agents], [str(home)])

    def test_an_agent_without_the_plugin_is_not_asked_for_its_settings(self):
        self.agents.joinpath("settings.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self.look().agents, ())
        made = (self.agents / "calls.json").read_text(encoding="utf-8")
        self.assertEqual(made, '[["config", "path"]]')

    def test_what_keeps_the_agents_from_being_told_is_said(self):
        self.agent()
        path = hermes.agents_file(self.dirs)
        self.assertEqual(self.look().untold, ())
        damaged = (f"JobOS's list of Hermes agents, {path}, cannot be used: it does not hold a "
                   "list of agents. An agent that only the list names is not in this plan, and the "
                   "list stays.")
        for held in ("{", "{}", "null", '[{"home": "somewhere"}]'):
            with self.subTest(held):
                path.write_text(held, encoding="utf-8")
                self.assertEqual(self.look().untold, (damaged,))
                self.assertIn(damaged, self.look().notes)
        path.write_text("[]", encoding="utf-8")
        self.assertEqual(self.look().untold, ())
        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "config path"}):
            plan = self.look()
        self.assertEqual(len(plan.untold), 1)
        self.assertTrue(plan.untold[0].startswith(
            "Whether the Hermes agent that `hermes` uses when none is named has JobOS's plugin "
            "cannot be told: "), plan.untold)
        self.assertIn(plan.untold[0], plan.notes)
        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "config get"}):
            self.assertEqual(len(self.look().untold), 1, "nor whose plugin it is")

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "needs a file that is shut")
    def test_a_list_of_agents_that_the_system_does_not_let_be_read_does_not_tell_them(self):
        self.agent()
        path = hermes.agents_file(self.dirs)
        path.chmod(0)
        self.addCleanup(path.chmod, 0o600)
        self.assertIn(f"{path}, cannot be used: Permission denied. ", self.look().untold[0])

    def test_what_works_with_jobos_and_is_there_is_named_as_not_its_own(self):
        self.programs = {"chrome-use"}
        self.hermes = None
        self.receipt("faster-whisper")
        self.entry("server")
        with mock.patch.dict(os.environ, {"FAKE_LINGER": "yes"}):
            self.assertEqual(self.look().foreign, ("chrome-use", (
                "the setting by which your programs run without a login (Hermes, another program "
                "or you switched it on, and `loginctl disable-linger` switches it off)")))
        with mock.patch.dict(os.environ, {"FAKE_LINGER": "no"}):
            self.assertEqual(self.look().foreign, ("chrome-use",),
                             "whether the recognizer has fetched a model, nobody has looked")

    def test_records_that_cannot_be_read_are_said_and_end_nothing(self):
        paths.prepare(self.dirs)
        self.put(self.dirs.data / "server.db", 4000)
        self.assertEqual(self.look().notes, (
            "Which computers are paired with this server could not be read: file is not a "
            "database.", ELSEWHERE))

    def test_a_server_that_does_not_answer_and_whose_process_is_there_runs(self):
        """Under load a server can take longer than the question waits."""
        paths.prepare(self.dirs)
        files.write_json(self.dirs.state / "server.json", {"pid": 4711, "port": 1})
        self.assertEqual(self.look().roles, ())
        self.listed = [uninstall.Process(4711, 1, "server", None)]
        self.assertEqual(self.look().roles, (uninstall.Role("server", True, ""),))
        self.assertEqual(self.look().sharing, "")

    def test_a_role_of_which_it_cannot_be_told_is_named_as_that(self):
        """Where the system lists the programs that run, the list tells."""
        with mock.patch.object(autostart, "runs", side_effect=PermissionError(13, "no", "x")):
            self.assertEqual(self.look().roles, ())
            self.listed = None
            plan = self.look()
            self.assertEqual([(role.name, role.runs) for role in plan.roles], [("client", None)])
            self.assertIn("the recorder, if it runs, which cannot be told",
                          map(str, plan.removed))
            self.entry("client")
            self.assertIn("the recorder, if it runs, which cannot be told, and what starts it at "
                          "login", map(str, self.look().removed))
            paths.prepare(self.dirs)
            self.put(self.dirs.state / "server.json")
            self.assertIn("the server, if it runs, which cannot be told", str(self.look().removed))
            self.entry("server")
            self.assertIn("the recorder and the server, if they run, which cannot be told, and "
                          "what starts them at login", str(self.look().removed))


class List(Plan):
    """What the plan and the second question say of files is made from one list, on which each file
    is once and has one class (`own_files.walk`)."""

    def notes(self):
        self.hermes = None      # what is said of agents is no matter here
        return self.look().notes

    def test_what_is_not_jobos_own_is_named_by_the_directory_that_holds_it(self):
        dirs = paths.prepare(self.dirs)
        for path in (dirs.state / "server.log", dirs.state / "server.log.2", dirs.state / "x" / "y",
                     dirs.state / "x" / "z", dirs.config / "client.json.bak",
                     dirs.data / "server.db.old", dirs.data / "set-aside" / "mine.txt",
                     dirs.data / "passes" / "minutes" / "theirs.txt"):
            self.put(path)
        self.assertEqual(self.look().others, (
            f"server.db.old in {dirs.data}", f"mine.txt in {dirs.data / 'set-aside'}",
            f"client.json.bak in {dirs.config}", f"server.log.2 and x in {dirs.state}"))
        self.assertEqual(self.look().data, ())
        for number in range(uninstall.NAMED + 5):
            self.put(dirs.state / f"y{number:02}")
        [said] = [line for line in self.look().others if str(dirs.state) in line]
        self.assertTrue(said.startswith("server.log.2, x, y00, y01, "))
        self.assertTrue(said.endswith(f"y17 and 7 more in {dirs.state}"))

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_link_is_named_with_what_it_leads_to(self):
        self.server_is_here()
        elsewhere, dirs = self.tmp.resolve() / "elsewhere", self.dirs
        self.put(elsewhere / "status.json")
        for path, target in ((dirs.data / "ring", elsewhere), (dirs.state / "mine", elsewhere),
                             (dirs.state / "archive", dirs.data / "jobs"),
                             (dirs.config / "all", self.home), (dirs.data / "gone", "nowhere"),
                             (dirs.state / "my directory" / "x", elsewhere)):
            path.parent.mkdir(exist_ok=True)
            os.symlink(target, path)
        said = [note for note in self.notes() if " is a link to " in note]
        there = os.path.realpath(dirs.data)
        self.assertEqual(said, [
            f"{dirs.data / 'gone'} is a link to {there}{os.sep}nowhere. {uninstall.LEADS_NOWHERE}",
            f"{dirs.data / 'ring'} is a link to {elsewhere}. {uninstall.NOT_FOLLOWED}",
            f"{dirs.config / 'all'} is a link to {os.path.realpath(self.home)}. "
            f"{uninstall.LEADS_ABOVE}",
            f"{dirs.state / 'archive'} is a link to {there}{os.sep}jobs. "
            f"{uninstall.STAYS_A_LINK}",
            f"{dirs.state / 'mine'} is a link to {elsewhere}. {uninstall.NOT_FOLLOWED}",
            f"{dirs.state / 'my directory' / 'x'} is a link to {elsewhere}. "
            f"{uninstall.NOT_FOLLOWED}"])
        self.assertEqual(self.look().others, (f"my directory in {dirs.state}",))
        for number in range(uninstall.NAMED):
            os.symlink(elsewhere, dirs.state / f"y{number}")
        self.assertEqual(self.notes()[-1],
                         "6 more links are in JobOS's directories, and stay as well.")

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_the_question_names_what_a_link_of_another_name_leads_to(self):
        """The link stands in the place of a working file, and what it leads to is the records."""
        self.server_is_here()
        (self.dirs.data / "jobs").rename(self.tmp / "away")
        (self.dirs.data / "ring").mkdir()
        os.symlink(Path("..", "server.db"), self.dirs.data / "ring" / "status.json")
        os.symlink(self.dirs.config / "server.json", self.dirs.config / "client.json")
        plan = self.look()
        self.assertEqual(plan.data, ("the records", "the settings"))
        size = (self.dirs.data / "server.db").stat().st_size
        self.assertEqual(plan.kept[0], uninstall.Thing("the records", self.dirs.data, size))

    def settings(self, text):
        path = paths.prepare(self.dirs).config / "recorder.json"
        path.write_text(text, encoding="utf-8")
        return path

    def not_known(self, why, begins=None, waits=False):
        """That nothing works on the recordings is said once, and nothing is promised of what is
        there. With `begins`, which is the beginning of what is said, their place is known, and a
        link keeps the command away from it. That no deletion goes on is said where one `waits`."""
        plan = self.look()
        self.assertIsNone(plan.ring.place)
        first = begins or "Where the recorder keeps its recordings is not known"
        said = f"{first}, because {why}"
        if begins:
            said += ", and no deletion goes on." if waits else "."
        else:
            said += (". Recordings outside JobOS's directories are not counted or deleted, "
                     + ("nothing is delivered, and no deletion goes on." if waits else
                        "and nothing is delivered."))
        self.assertEqual([note for note in plan.notes if note.startswith(first)], [said])
        self.assertEqual("no deletion goes on" in "\n".join(plan.notes), waits)
        told = " ".join(map(str, plan.removed))
        self.assertIn("the pairing with Acme Ltd (the server is told)", told)
        self.assertNotIn("which you have had deleted", told)
        self.assertNotIn("that no server has", " ".join(map(str, plan.kept)))
        return plan

    def test_the_place_of_the_ring_is_not_known_where_the_settings_do_not_tell_it(self):
        self.paired()
        self.recording()
        deletions.add(self.dirs, T0, T0 + 300, None)
        self.assertIn("which you have had deleted", str(self.look().removed))
        for text, told in (('{"root": "recordings"}', "recordings"), ('{"root": 7}', "7"),
                           ('{"root": ["x"]}', '["x"]'), ('{"root": null}', "null"),
                           ('{"root": ""}', '""'), ('{"root": "~/ring"}', "~/ring")):
            with self.subTest(text):
                self.settings(text)
                plan = self.not_known(f"its settings name {told} as `root`, which is not a whole "
                                      "path", waits=True)
                # What is in JobOS's own directories is told by its name there. The deletion does
                # not go on, and its list stays whatever is answered: there can be more of what it
                # covers in a place that nobody knows.
                self.assertEqual(plan.data, ("the recordings", "the settings"))
                self.assertIn(uninstall.LIST, str(plan.kept))
        for text in ("{", "[]", "7", "\x00"):
            with self.subTest(text):
                path = self.settings(text)
                self.not_known(f"its settings in {path} cannot be read", waits=True)
        for text in ("{}", '{"fps": 5}', f'{{"root": "{(self.dirs.data / "ring").as_posix()}"}}'):
            with self.subTest(text):
                self.settings(text)
                self.assertEqual(self.look().ring,
                                 uninstall.Ring(Path((self.dirs.data / "ring").as_posix())))

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "needs a file that is shut")
    def test_settings_that_the_system_does_not_let_be_read_do_not_tell_it(self):
        self.paired()
        path = self.settings("{}")
        path.chmod(0)
        self.not_known(f"its settings in {path} cannot be read")

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_nothing_works_on_the_ring_where_a_link_is_on_the_way(self):
        """What a link leads to is not on the list. Recordings beside a link are."""
        elsewhere, away = self.tmp / "elsewhere", "are not counted, delivered or deleted"
        self.recording(where=elsewhere)
        segment = "v-20260314T101500.mkv"
        for number, (name, target) in enumerate((
                ("ring", elsewhere), ("set-aside", elsewhere), ("set-aside/x", elsewhere),
                (f"ring/{segment}", elsewhere / segment), ("ring/tracks.json", elsewhere / "x"))):
            with self.subTest(name), self.copy(self.tmp / f"copy {number}"):
                self.paired()
                (self.dirs.data / "ring").rmdir()
                link = self.dirs.data / name
                link.parent.mkdir(exist_ok=True)
                os.symlink(target, link)
                listed = name.startswith("ring/")
                self.assertEqual(self.not_known(
                    f"{link} is a link", f"The recordings in {self.dirs.data / 'ring'} "
                    f"{'are not delivered' if listed else away}").data, ())
        with self.copy(self.tmp / "copy"):
            self.paired()
            os.symlink(elsewhere, self.dirs.data / "ring" / "mine")
            self.assertEqual(self.look().ring, uninstall.Ring(self.dirs.data / "ring"),
                             "nothing works on what is under another name")
            self.dirs.data.rename(self.tmp / "disk")
            os.symlink(self.tmp / "disk", self.dirs.data)
            self.not_known(f"{self.dirs.data} is a link",
                           f"The recordings in {self.dirs.data / 'ring'} {away}")

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_recordings_behind_a_link_that_leads_to_one_of_the_three_are_on_the_list(self):
        """They are among the logs at their own place, and go or stay as such."""
        self.paired()
        (self.dirs.data / "ring").rmdir()
        self.recording(where=self.dirs.state / "disk")
        os.symlink(self.dirs.state / "disk", self.dirs.data / "ring")
        plan = self.not_known(f"{self.dirs.data / 'ring'} is a link",
                              f"The recordings in {self.dirs.data / 'ring'} are not delivered")
        self.assertEqual(plan.data, ("the recordings",))
        self.assertIn(uninstall.Thing("recordings among the logs", self.dirs.state / "disk", 2000),
                      plan.kept)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_nothing_works_on_a_ring_below_a_link_in_one_of_the_three(self):
        """Also where the link leads out of them, and the settings write the way differently. A link
        above the three is how the person has laid out the disk."""
        disk, alias = self.tmp / "disk", self.tmp / "alias"
        kept = self.recording(where=disk / "ring")
        os.symlink(self.tmp, alias)
        for number, name in enumerate(("config", "data", "state")):
            with self.subTest(name), self.copy(self.tmp / f"copy {number}"):
                paths.prepare(self.dirs)
                deep = getattr(self.dirs, name) / "deep"
                os.symlink(disk, deep)
                for link in (deep, alias / deep.relative_to(self.tmp)):
                    files.write_json(self.dirs.config / "recorder.json",
                                     {"root": str(link / "ring")})
                    plan = self.look()
                    self.assertEqual(plan.ring, uninstall.Ring(
                        None, f"{link} is a link", behind=link / "ring"))
                    self.assertEqual(plan.data, ("the settings",))
                os.symlink(self.dirs.data, self.tmp / f"shortcut {number}")
                (self.dirs.data / "ring").mkdir()
                for above in (alias / self.dirs.data.relative_to(self.tmp),
                              self.tmp / f"shortcut {number}"):
                    files.write_json(self.dirs.config / "recorder.json",
                                     {"root": str(above / "ring")})
                    self.assertEqual(self.look().ring, uninstall.Ring(above / "ring"))
        self.assertTrue(kept.exists())

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_nothing_works_on_a_ring_in_one_of_the_three_that_is_a_link(self):
        alias = self.tmp / "alias"
        os.symlink(self.tmp, alias)
        for number, name in enumerate(("config", "data", "state")):
            with self.subTest(name), self.copy(self.tmp / f"copy {number}"):
                paths.prepare(self.dirs)
                directory, disk = getattr(self.dirs, name), self.tmp / f"disk {number}"
                directory.rename(disk)
                os.symlink(disk, directory)
                for link in (directory, alias / directory.relative_to(self.tmp)):
                    files.write_json(self.dirs.config / "recorder.json",
                                     {"root": str(link / "ring")})
                    found = self.look().ring
                    self.assertEqual((found.place, found.why, found.behind),
                                     (None, f"{link} is a link", link / "ring"))

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_nothing_works_on_a_ring_outside_that_is_a_link_or_holds_one(self):
        self.paired()
        outside, link = self.tmp / "disk" / "ring", self.tmp / "ring"
        name = self.recording(where=outside).name
        os.symlink(outside, link)
        files.write_json(self.dirs.config / "recorder.json", {"root": str(link)})
        self.assertEqual(self.not_known(
            f"{link} is a link", f"The recordings in {link} are not counted, delivered or deleted"
        ).data, ("the settings",))
        files.write_json(self.dirs.config / "recorder.json", {"root": str(outside)})
        self.assertEqual(self.look().data, (f"the 1 recording in {outside}", "the settings"))
        for other in (name.replace("v-", "a-"), "status.json"):
            os.symlink(self.tmp / "x", outside / other)
            self.not_known(f"{outside / other} is a link",
                           f"The recordings in {outside} are not counted, delivered or deleted")
            (outside / other).unlink()
        # A link above it is the person's way to that place.
        os.symlink(outside.parent, self.tmp / "way")
        files.write_json(self.dirs.config / "recorder.json",
                         {"root": str(self.tmp / "way" / "ring")})
        self.assertEqual([one.path for one in self.look().ring.outside],
                         [str(self.tmp / "way" / "ring" / name)])

    def test_recordings_are_the_only_thing_in_a_ring_outside_that_is_asked_about(self):
        outside = self.tmp / "films"
        self.recording(where=outside)
        self.recording("a", where=outside)
        for name in ("status.json", "summer.mkv", "v-summer.mkv"):
            self.put(outside / name)
        (outside / "a-20260314T102000.mkv").mkdir()
        paths.prepare(self.dirs)
        files.write_json(self.dirs.config / "recorder.json", {"root": str(outside)})
        self.uninstall(answers=["y", "n"])
        self.assertEqual(self.asked[1:], [f"Delete the 2 recordings in {outside} and the settings "
                                          "as well? It cannot be undone. [y/N] "])
        self.assertEqual(self.look().kept[0],
                         uninstall.Thing("the recorder's recordings", outside, 4000))

    def test_the_settings_of_the_recorder_are_read_once(self):
        paths.prepare(self.dirs)
        files.write_json(self.dirs.config / "recorder.json", {"state_dir": str(self.tmp)})
        with mock.patch.object(uninstall, "_recorder_settings",
                               wraps=uninstall._recorder_settings) as reads:
            self.uninstall(answers=["y", "y"])
        self.assertEqual(reads.call_count, 1)

    def test_a_recorder_without_a_whole_path_for_its_ring_is_told_by_the_list_of_programs(self):
        """Its lock and its status would be looked for wherever this command was started."""
        self.paired()
        self.entry("client")
        for text in ('{"root": "recordings"}', '{"root": 7}'):
            self.settings(text)
            for listed, there in (([], False), (None, None), (
                    [uninstall.Process(4711, 1, "client", self.dirs)], True), (
                    [uninstall.Process(4711, 1, "client", None)], None), (
                    [uninstall.Process(4711, 1, "server", None)], False)):
                with self.subTest(text=text, listed=listed), \
                        mock.patch.object(autostart, "runs", return_value=False) as asked:
                    self.listed = listed
                    [role] = [one for one in self.look().roles if one.name == "client"]
                    self.assertIs(role.runs, there)
                    self.assertNotIn(mock.call("client"), asked.mock_calls)

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "needs a directory that is shut")
    def test_a_place_that_cannot_be_looked_at_is_not_known(self):
        self.server_is_here()
        shut = self.dirs.data / "jobs" / "acme"
        shut.chmod(0)
        self.addCleanup(shut.chmod, 0o700)
        self.assertIn(f"What is in {shut} is not known, because it cannot be read: Permission "
                      "denied. It is left.", self.notes())

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_where_jobos_is_behind_a_link_it_is_not_said_to_be_nowhere(self):
        self.server_is_here()
        for name in ("config", "state"):
            shutil.rmtree(getattr(self.dirs, name))
        self.dirs.data.rename(self.tmp / "disk")
        os.symlink(self.tmp / "disk", self.dirs.data)
        _, out, _ = self.uninstall(answers=["n"])
        self.assertNotIn("not set up", out)
        self.assertIn(f"{self.dirs.data} is a link to {self.tmp.resolve() / 'disk'}. "
                      f"{uninstall.NOT_FOLLOWED}\n", out)


class Tool(Plan):
    """Whether `uv tool uninstall jobos` is what removes this JobOS."""

    def test_the_tool_of_uv_that_runs_this_command(self):
        self.receipt("faster-whisper", "jobos-pass-minutes")
        self.assertEqual(self.look().tool, uninstall.Tool(
            self.prefix, tuple(self.a_program("uv")), ("faster-whisper", "jobos-pass-minutes")))

    def test_a_jobos_that_the_tools_python_finds_elsewhere_is_not_the_tool(self):
        """As `python -m jobos` does in a directory with the source."""
        self.package = self.tmp / "a checkout" / "jobos"
        self.assertEqual(self.look().tool.stays,
                         f"uv keeps JobOS as a tool in {self.prefix}, and the JobOS that runs is "
                         f"another one, in {self.tmp / 'a checkout'}.")
        self.assertEqual(PACKAGE(), Path(jobos.__file__).parent)

    def test_the_tool_stays_where_it_and_what_jobos_keeps_are_one_in_the_other(self):
        """uv removes the environment with all that is in it."""
        for home, place, how in (
                (self.prefix / "home", self.prefix / "home" / "config", "is in it"),
                (self.tmp / "tools" / "jobos", self.prefix / "config", "is in it")):
            for programs in (self.programs, set()):     # uv's line would do so later as well
                with self.subTest(home, programs=programs), self.copy(home), \
                        mock.patch.object(self, "programs", programs):
                    tool = self.look().tool
                    self.assertEqual((tool.stays, tool.waits), (
                        f"uv keeps JobOS as a tool in {self.prefix}, and {place}, which JobOS "
                        f"uses, {how}.", ""))
        state, tools = self.dirs.state, self.tmp / "tools"
        for prefix, how in ((state / "tools" / "jobos", "is around it"),
                            (state, "is that directory")):
            with self.subTest(how):
                self.prefix, self.package = prefix, prefix / "lib" / "jobos"
                self.receipt()
                self.assertEqual(self.look().tool.stays,
                                 f"uv keeps JobOS as a tool in {prefix}, and {state}, which JobOS "
                                 f"uses, {how}.")
        self.prefix, self.package = tools / "jobos", tools / "jobos" / "jobos"
        for root, stays in ((self.prefix / "films", True), (tools, False), (self.tmp, False)):
            with self.subTest(root=root):
                files.write_json(self.dirs.config / "recorder.json", {"root": str(root)})
                self.assertEqual(self.look().tool.stays, (
                    f"uv keeps JobOS as a tool in {self.prefix}, and {root}, which JobOS uses, is "
                    "in it.") if stays else "")

    def test_an_environment_without_a_receipt_is_no_tool_of_uvs(self):
        for text in (None, "[tool", "[tool]\nrequirements = 3\n"):
            with self.subTest(text=text):
                if text is None:
                    (self.prefix / "uv-receipt.toml").unlink()
                else:
                    self.receipt(text=text)
                self.assertEqual(self.look().tool.stays,
                                 f"JobOS runs from {self.prefix}, which is no tool of uv's.")

    def test_jobos_beside_another_tool_is_not_the_tool(self):
        self.receipt(text='[tool]\nrequirements = [{ name = "another" }]\n')
        self.assertEqual(self.look().tool.stays,
                         f"uv's receipt in {self.prefix} does not name JobOS.")

    def test_a_tool_that_uv_would_look_for_elsewhere_is_left(self):
        self.prefix = self.tmp / "older" / "jobos"
        self.package = self.prefix / "lib" / "jobos"
        self.receipt()
        self.assertEqual(self.look().tool.stays,
                         f"JobOS runs from {self.prefix}, and uv keeps its tools in "
                         f"{self.tmp / 'tools'}.")
        with mock.patch.dict(os.environ, {"FAKE_REFUSES": "uv tool dir"}):
            tool = self.look().tool
        self.assertEqual((tool.stays, tool.waits), (
            "uv keeps JobOS as a tool, and `uv tool dir` failed: that did not work.",
            "Once uv works again"))

    def test_without_uv_the_tool_is_left(self):
        self.programs = set()
        tool = self.look().tool
        self.assertEqual((tool.stays, tool.waits),
                         ("uv keeps JobOS as a tool, and `uv` was not found.",
                          "Once uv is there again"))


REAL_PROGRAM, PACKAGE = uninstall.program, uninstall._package


class Program(Plan):
    """How a program is found, with the function that the other tests replace."""

    def find(self, name, system="linux"):
        with mock.patch.object(autostart, "_system", lambda: system):
            return REAL_PROGRAM(name)

    def test_uv_is_looked_for_where_its_installer_puts_it_too(self):
        ending = ".exe" if os.name == "nt" else ""
        system = "win32" if os.name == "nt" else "linux"
        self.uv.unlink()
        self.assertIsNone(self.find("uv", system))
        own = self.home / ".local" / "bin" / f"uv{ending}"
        named = self.tmp / "named" / f"uv{ending}"
        for path in (own, named):
            self.put(path).chmod(0o755)
        with mock.patch.object(Path, "home", lambda: self.home):
            self.assertEqual(self.find("uv", system), [str(own)])
            with mock.patch.dict(os.environ, {"XDG_BIN_HOME": str(named.parent)}):
                self.assertEqual(self.find("uv", system), [str(named)])
            self.assertIsNone(self.find("tccutil", system), "only uv is looked for there")

    def test_the_uv_of_a_hermes_agent_removes_the_tool_where_there_is_no_other(self):
        """It is needed now and at no other time, and JobOS may have been installed with it."""
        self.uv.unlink()
        ending = ".exe" if os.name == "nt" else ""
        hers = self.home / ".hermes" / "tools" / "uv-0.9" / f"uv{ending}"
        own = self.home / ".local" / "bin" / f"uv{ending}"
        self.put(hers).chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": str(hers.parent), "HOME": str(self.home),
                                          "USERPROFILE": str(self.home)}):
            [found] = self.find("uv", sys.platform)
            self.assertEqual(os.path.normcase(found), os.path.normcase(hers))
            self.put(own).chmod(0o755)
            self.assertEqual(self.find("uv", sys.platform), [str(own)])

    def test_a_program_is_named_by_its_whole_path(self):
        """The command goes into another directory before it removes anything."""
        with mock.patch.object(programs, "find", return_value=os.path.join("bin", "uv")):
            self.assertEqual(self.find("uv"), [os.path.join(os.getcwd(), "bin", "uv")])

    def test_another_program_is_the_one_of_the_path(self):
        self.assertEqual(self.find("ffmpeg", sys.platform), [programs.find("ffmpeg")])
        self.assertEqual(REAL_PROGRAM("hermes"), self.hermes)
        with mock.patch.object(uninstall.browser, "program", return_value=["/x/chrome-use"]):
            self.assertEqual(REAL_PROGRAM("chrome-use"), ["/x/chrome-use"])


class Others(Plan):
    """Another JobOS on the account: what it has at login, and what of it runs."""

    def setUp(self):
        super().setUp()
        self.other = self.tmp / "another copy"
        self.name = hashlib.sha256(str(self.other).encode()).hexdigest()[:8]

    def test_an_entry_of_another_home_is_found_by_its_name_and_its_home_is_read(self):
        with self.copy(self.other):
            self.entry("server")
        self.entry("client")
        self.neighbor(autostart._way("client").path, "jobos-mine.service")
        plan = self.look()
        self.assertEqual(plan.sharing, f"the JobOS in {self.other} (the systemd user unit "
                                       f"jobos-{self.name}-server.service)")
        with self.copy(self.other):
            self.assertEqual(self.look().sharing, "the JobOS that has no `--home` (the systemd "
                                                  "user unit jobos-client.service)")

    def test_an_entry_that_cannot_be_read_counts_by_its_name(self):
        self.put(self.home / ".config" / "systemd" / "user" / "jobos-0123abcd-client.service")
        self.assertEqual(self.look().sharing, "a JobOS whose home cannot be told (the systemd user "
                                              "unit jobos-0123abcd-client.service)")
        self.assertEqual(self.look().roles, (), "it holds nothing of this home")

    def test_a_role_that_runs_for_another_home_is_found(self):
        elsewhere = paths.dirs({"JOBOS_HOME": str(self.other)})
        self.listed = [uninstall.Process(11, 1, "server", elsewhere),
                       uninstall.Process(12, 11, "server", elsewhere),
                       uninstall.Process(13, 1, "client", elsewhere)]
        plan = self.look()
        self.assertEqual(plan.sharing,
                         f"the JobOS in {self.other} (its server runs, its recorder runs)")
        self.assertEqual((plan.roles, plan.removed), ((), ()), "nothing of this home runs")

    def test_a_role_of_this_home_is_none_of_another(self):
        paths.prepare(self.dirs)
        files.write_json(self.dirs.state / "server.json", {"pid": 4712, "port": 1})
        self.listed = [uninstall.Process(4700, 1, "client", self.dirs),
                       uninstall.Process(4711, 1, "server", None),
                       uninstall.Process(4712, 4711, "server", None)]
        self.assertEqual(self.look().sharing, "", "a command is the parent of its program")
        self.listed += [uninstall.Process(4713, 1, "server", None),
                        uninstall.Process(4714, 4713, "server", None)]
        self.assertEqual(self.look().sharing, "a JobOS whose home cannot be told (its server runs "
                                              "as process 4713)")

    def test_a_role_counts_for_the_home_without_a_name_only_where_something_tells_it(self):
        """The system does, or the role has written its number down there. On Windows and on a Mac
        the three directories of that home have one around them, as here."""
        plain = {name: str(self.tmp / "around") for name in (
            "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME")}
        with mock.patch.dict(os.environ, plain):
            theirs = paths.prepare(paths.dirs())
            files.write_json(theirs.state / "server.json", {"pid": 4712, "port": 1})
            with self.copy(self.other):
                for listed, said in (
                        ([uninstall.Process(4711, 1, "server", None),
                          uninstall.Process(4712, 4711, "server", None)], self.PLAIN),
                        # The one that a role of the other kind has started is told as well.
                        ([uninstall.Process(4712, 1, "server", None),
                          uninstall.Process(4715, 4712, "client", None)],
                         f"{self.PLAIN} and a JobOS whose home cannot be told (its recorder runs "
                         "as process 4715)"),
                        ([uninstall.Process(4715, 1, "server", theirs)], self.PLAIN),
                        ([uninstall.Process(4715, 1, "server", None)],
                         "a JobOS whose home cannot be told (its server runs as process 4715)"),
                        ([uninstall.Process(4712, 1, "server", None),
                          uninstall.Process(4715, 1, "client", None)],
                         f"{self.PLAIN} and a JobOS whose home cannot be told (its recorder runs "
                         "as process 4715)")):
                    with self.subTest(listed):
                        self.listed = listed
                        self.assertEqual(self.look().sharing, said)

    PLAIN = "the JobOS that has no `--home` (its server runs)"

    def test_where_the_files_of_that_home_cannot_be_read_nothing_tells_it(self):
        with self.copy(self.other):
            self.listed = [uninstall.Process(4712, 1, "server", None)]
            with mock.patch.object(pairing, "ring_dir", side_effect=PermissionError(13, "no")):
                self.assertEqual(uninstall._written_down(uninstall._without_home(), self.listed),
                                 frozenset())

    def test_every_process_in_the_line_that_leads_to_a_role_is_that_of_the_role(self):
        """On Windows a command starts the Python of the tool's environment, and that one starts
        the Python that it was made from. The role knows the number of the last."""
        paths.prepare(self.dirs)
        files.write_json(self.dirs.state / "server.json", {"pid": 4713, "port": 1})
        self.listed = [uninstall.Process(4711, 90, "server", None),
                       uninstall.Process(4712, 4711, "server", None),
                       uninstall.Process(4713, 4712, "server", None)]
        plan = self.look()
        self.assertEqual((plan.sharing, plan.pids), ("", {4711, 4712, 4713}))
        self.listed[0] = uninstall.Process(4711, 4713, "server", None)      # a number given again
        self.assertEqual(self.look().pids, {4711, 4712, 4713})
        self.listed[0] = uninstall.Process(4711, 90, "", None)
        self.assertEqual((self.look().pids, self.look().sharing), ({4712, 4713}, ""),
                         "a program whose command line is not shown is nobody's")

    def test_a_recording_has_its_end_only_where_no_recorder_can_have_it_open(self):
        """Up to there it counts among what a deletion covers."""
        paths.prepare(self.dirs)
        deletions.add(self.dirs, T0, T0 + 200, None)
        for runs, closed in ((False, True), (None, False), (True, False)):
            with self.subTest(runs), mock.patch.object(
                    uninstall, "_runs", lambda role, *_: runs if role == "client" else False), \
                    mock.patch.object(deletions, "held_for", return_value=[]) as asked:
                self.look()
                self.assertEqual({call.args[2] for call in asked.mock_calls
                                  if len(call.args) > 2}, {closed})

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_home_that_is_written_in_two_ways_is_one(self):
        os.symlink(self.tmp, self.tmp / "link")
        with self.copy(self.tmp / "copy"):
            self.listed = [uninstall.Process(11, 1, "server", paths.dirs(
                {"JOBOS_HOME": str(self.tmp / "link" / "copy")}))]
            plan = self.look()
        self.assertEqual((plan.sharing, [role.name for role in plan.roles]), ("", ["server"]))

    def test_an_entry_is_for_the_home_that_its_command_names(self):
        """A home that is no whole path is known to nobody but the system that starts the entry."""
        def entry(home):
            return uninstall.Start("server", "how", "by hand", False, home)

        with self.copy(self.home / "a home"), contextlib.chdir(self.home):
            for home, for_it in ((str(self.home / "a home"), True), ("~/a home", True),
                                 ("a home", False), ("%h/a home", False), ("", False),
                                 (None, False), (str(self.home / "another"), False)):
                with self.subTest(home):
                    self.assertIs(entry(home).is_for(self.dirs), for_it)
        self.assertTrue(entry("").is_for(self.dirs))
        dirs = self.dirs
        for name in ("config", "data", "state"):
            self.assertFalse(uninstall._is_one_home(dirs, replace(dirs, **{name: self.tmp})), name)

    def test_a_unit_is_read_in_the_form_of_today_and_in_that_of_an_older_jobos(self):
        """The older one names the Python as the program itself."""
        self.python = "/it's 100% \"my\" $HOME\\x/python"
        with self.copy(self.other):
            way = self.entry("server")
            today = way.path.read_text(encoding="utf-8")
            older = today.replace("ExecStart=/usr/bin/env ", "ExecStart=")
            self.assertNotEqual(older, today)
            for text in (today, older):
                way.path.write_text(text, encoding="utf-8")
                with self.subTest(text):
                    [found] = uninstall._starts()
                    self.assertEqual((found.role, found.own, found.home),
                                     ("server", True, str(self.other)))

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "needs a directory that is shut")
    def test_a_directory_of_entries_that_cannot_be_read_is_no_empty_one(self):
        for system, below in (("linux", Path(".config") / "systemd" / "user"),
                              ("darwin", Path("Library") / "LaunchAgents")):
            with self.subTest(system), mock.patch.object(autostart, "_system", lambda: system):
                directory = self.home / below
                self.assertEqual(uninstall._starts(), [])
                directory.parent.mkdir(parents=True)
                self.put(directory)
                self.assertEqual(uninstall._starts(), [], "a file holds no entry")
                directory.unlink()
                directory.mkdir()
                self.assertEqual(uninstall._starts(), [])
                directory.chmod(0)
                self.addCleanup(directory.chmod, 0o700)
                self.assertIsNone(uninstall._starts())
        self.assertEqual(self.look().sharing,
                         "another JobOS of this account, should there be one: this system did not "
                         "say what starts at login")

    def test_where_the_system_does_not_say_what_runs_one_is_taken_to_be_there(self):
        self.listed = None
        self.assertEqual(self.look().sharing,
                         "another JobOS of this account, should there be one: this system did not "
                         "say which programs run")

    def test_what_is_shared_stands_in_the_plan_as_what_stays(self):
        self.put(self.temp / "jobos-play-1773483300-ab_9xy01.mp4", 300)
        self.server_is_here()
        with self.copy(self.other):
            self.entry("server")
        _, out, _ = self.uninstall(answers=["n"])
        self.assertEqual(out.count("JobOS itself, the tool "), 1)
        self.assertTrue(out.replace(str(self.tmp), "").replace(os.sep, "/").endswith(
            f"This stays for the JobOS in /another copy (the systemd user unit "
            f"jobos-{self.name}-server.service):\n"
            "  copies of recordings that were made to be played, 300 bytes in /temp\n"
            "  JobOS itself, the tool `jobos` of uv, "
            f"{(self.prefix / 'uv-receipt.toml').stat().st_size} bytes in /tools/jobos\n\n"
            "Nothing was removed.\n"), out)


PROCESSES, PROGRAM, PATH = uninstall._processes, uninstall.program, os.environ.get("PATH", "")
ASK, OF_LINUX = uninstall._ask, uninstall._processes_of_linux


class Processes(Plan):
    """What the system says that runs, with the function that the other tests replace."""

    def started(self, *words, cwd=None, python=sys.executable, **env):
        """The number of a program that has begun with these words after the Python's own. It is a
        stand-in: Python looks for a module where it is started first, and in the directory of the
        tests that is JobOS itself."""
        process = subprocess.Popen(
            [python, *words], cwd=cwd or self.stand_in(), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            env={**{name: os.environ[name] for name in ("SYSTEMROOT",) if name in os.environ},
                 "HOME": str(self.home), "PYTHONPATH": str(self.stand_in()), **env})
        self.addCleanup(self.ended, process)
        self.assertIn(process.stdout.readline(), (b"\n", b"\r\n"), "it is not the stand-in")
        return process.pid

    def asked(self, numbers, system=sys.platform):
        """What the command makes of the list of this system. It is asked for these programs alone,
        which the test has started: JobOS can be in use on the computer that runs the tests, and
        its words and its environment are not theirs to read."""
        def of_linux(proc):
            self.assertEqual(proc, Path("/proc"))
            own = self.tmp / "proc"
            own.mkdir(exist_ok=True)
            for number in map(str, numbers):
                if not os.path.lexists(own / number):
                    os.symlink(proc / number, own / number)
            return OF_LINUX(own)

        def ask(program, *words):
            *words, last = words
            if program == "ps" and last.isdecimal():
                # One program with its environment. The `ps` of Linux has another word for that.
                self.assertIn(int(last), numbers)
                if sys.platform != "darwin":
                    words[0] = words[0].replace("-xwwE", "eww")
                words.append(last)
            elif program == "ps":
                # With `-x` the one of Linux tells of every program of the account all the same.
                words = [word for word in words if word != "-xww" or sys.platform == "darwin"]
                words += [last, "-ww", "-p", ",".join(map(str, numbers))]
            else:
                self.assertEqual(last.count("Win32_Process |"), 1)
                only = " or ".join(f"ProcessId = {number}" for number in numbers)
                words += [last.replace("Win32_Process |", f"Win32_Process -Filter '{only}' |")]
            return ASK(program, *words)

        with mock.patch.object(uninstall, "program", PROGRAM), \
                mock.patch.object(uninstall, "_ask", ask), \
                mock.patch.object(uninstall, "_processes_of_linux", of_linux), \
                mock.patch.object(autostart, "_system", lambda: system), \
                mock.patch.dict(os.environ, {"PATH": PATH}):
            return PROCESSES()

    def stand_in(self):
        """A directory with a `jobos` that does nothing for a minute."""
        directory = self.tmp / "stand-in"
        directory.mkdir(exist_ok=True)
        for name in ("jobos", "jobos.py", "server"):
            (directory / name).write_text("import time\nprint(flush=True)\ntime.sleep(60)\n",
                                          encoding="utf-8")
        return directory

    @unittest.skipUnless(sys.platform.startswith("linux"), "reads /proc")
    def test_linux_tells_the_home_of_a_process_from_its_words_and_its_environment(self):
        started, stand_in = [], self.stand_in()

        def start(*words, **more):
            started.append(self.started(*words, **more))
            return started[-1]

        one, two, command = self.tmp / "one home", self.tmp / "two", str(stand_in / "jobos")
        two.mkdir()
        expected = {
            start(command, "server", "run"): ("server", paths.dirs({}, "linux", self.home)),
            start("-m", "jobos", "--home", str(one), "client", "run"):
                ("client", paths.dirs({"JOBOS_HOME": str(one)})),
            start("-B", command, "server", "run", "--listen", "a:1", JOBOS_HOME=str(two)):
                ("server", paths.dirs({"JOBOS_HOME": str(two)})),
            start("-m", "jobos", "--home=two", "server", "run", cwd=self.tmp):
                ("server", paths.dirs({"JOBOS_HOME": str(two.resolve())}))}
        for words in ((command, "client", "status"), ("-m", "jobos", "uninstall"),
                      (str(stand_in / "server"), "run"),
                      # Programs that were handed the line of a role.
                      ("-c", "import time; print(flush=True); time.sleep(60)", command, "client",
                       "run"), (str(stand_in / "server"), "-m", "jobos", "client", "run")):
            start(*words)
        found = self.asked(started)
        self.assertEqual({one.pid: (one.role, one.dirs) for one in found}, expected)
        self.assertEqual({one.parent for one in found}, {os.getpid()})
        with mock.patch.object(uninstall.os, "getuid", return_value=os.getuid() + 1):
            self.assertEqual(self.asked(started), [], "they are another account's")

    @unittest.skipUnless(sys.platform == "win32" or shutil.which("ps"), "there is no `ps`")
    def test_the_systems_own_tool_tells_the_role_and_the_home_of_a_process(self):
        """In the forms in which a person, an entry at login or the tool's own command starts one.
        The list of a Mac marks no blank in a word, and the `ps` of Linux gives the same one. Both
        show the environment of one program, and nothing on Windows does."""
        one, two, python = self.tmp / "one  home", self.tmp / "two", sys.executable
        for home in (one, two):
            home.mkdir()
        if os.name == "posix":
            python = str(self.tmp / "a tool" / "python")
            os.mkdir(os.path.dirname(python))
            os.symlink(sys.executable, python)
        command = str(self.stand_in() / "jobos")
        expected = {
            # `--home` counts and not the variable, as for JobOS itself.
            self.started(*words, python=python, cwd=cwd, JOBOS_HOME=str(self.tmp)): (
                role, home and paths.dirs({"JOBOS_HOME": str(home)}))
            for role, home, cwd, words in (
                ("client", one, None, ("-m", "jobos", "--home", str(one), "client", "run")),
                ("server", one, None, ("-m", "jobos", f"--home={one}", "server", "run")),
                ("server", two, None, ("-B", "-X", "utf8", command, "--home", str(two), "server",
                                       "run", "--listen", "a:1")),
                ("client", None, self.tmp, ("-m", "jobos", "--home", "two", "client", "run")))}
        plain, named = (self.started(*words, "run", python=python, **more) for words, more in (
            (("-m", "jobos", "client"), {}),
            ((command, "server"), {"JOBOS_HOME": str(one), "ANOTHER": "a b=c", "LAST": "z"})))
        # A Mac may keep the environment of a program to itself, and then it is not told.
        shown = sys.platform.startswith("linux") or sys.platform == "darwin" and (
            "LAST=z" in subprocess.run(["ps", "-xwwE", "-o", "command=", "-p", str(named)],
                                       capture_output=True, text=True, env={"PATH": PATH}).stdout)
        account = {name: value for name, value in os.environ.items() if name != "JOBOS_HOME"}
        expected |= {plain: ("client", paths.dirs(account) if shown else None),
                     named: ("server", paths.dirs({"JOBOS_HOME": str(one)}) if shown else None)}
        others = [self.started(*words) for words in (
            (command, "client", "status"),
            (str(self.stand_in() / "server"), "-m", "jobos", "server", "run"))]
        found = self.asked([*expected, *others], "win32" if sys.platform == "win32" else "darwin")
        self.assertEqual({one.pid: (one.role, one.dirs) for one in found}, expected)
        self.assertEqual({one.parent for one in found}, {os.getpid()})

    def listed_as(self, system, text, environments=None):
        self.programs = {"ps", "powershell"}
        with mock.patch.object(autostart, "_system", lambda: system), \
                mock.patch.dict(os.environ, {
                    "FAKE_LISTS": text, "FAKE_ENVIRONMENTS": json.dumps(environments or {})}):
            return PROCESSES()

    LINES = {
        "darwin": (
            "    1     0 /sbin/launchd\n"
            "  501     1 /Users/you/Applications/JobOS.app/Contents/MacOS/JobOS run "
            "/x/jobos/bin/python -m jobos client run\n"
            "  502   501 /x/jobos/bin/python -m jobos --home {root} server run\n"
            "  503   501 {root}/bin/python3.14 {root}/bin/jobos --home={root} client run\n"
            "  504   501 /Library/Frameworks/Python.framework/Versions/3.14/Resources/Python.app/"
            "Contents/MacOS/Python -X utf8 -m jobos server run --listen a:1\n"
            "  505   501 vi jobos server.txt run\n"
            "  506   501 /x/jobos/bin/python /x/bin/jobos client status\n"
            "  507   501 ssh box jobos server run\n"
            "  508   501 jobos client run\n"
            "  509   501 /usr/bin/ssh box /usr/local/bin/jobos server run\n"
            "  510   501 \n"),
        "win32": (
            "    4     0 \n"
            "  501     1 C:\\x\\JobOS.EXE client run\n"
            "  502   501 C:\\x\\python.exe -m jobos --home \"{root}\" server run\n"
            "  503   501 \"C:\\x y\\pythonw.exe\" C:\\x\\jobos.exe \"--home={root}\" client run\n"
            "  504   501 \"C:\\Users\\you\\.local\\bin\\jobos.exe\" server run --listen a:1\n"
            "  505   501 notepad jobos server.txt run\n"
            "  506   501 \"C:\\x\\jobos.exe\" client status\n"
            "  507   501 ssh box python -m jobos server run\n"
            "  508   501 jobos  client run\n"
            "  509   501 cmd /c \"C:\\x\\jobos.exe server run\"\n"
            "  510   501 \n")}

    def test_a_mac_and_windows_tell_it_in_a_list_of_command_lines(self):
        """A line of which nothing is shown is there with its number alone."""
        root = self.tmp / "two of them"
        (root / "bin").mkdir(parents=True)
        for name in ("python3.14", "jobos"):
            self.put(root / "bin" / name)
        there = paths.dirs({"JOBOS_HOME": str(root)})
        for system, program, words in (
                ("darwin", "ps", ["-xww", "-o", "pid=,ppid=,command="]),
                ("win32", "powershell", ["-NoProfile", "-NonInteractive", "-Command"])):
            with self.subTest(system=system):
                if system == "darwin" and os.name != "posix":
                    self.skipTest("the paths in a Mac's list are those of a Mac")
                before = len(self.calls(program))
                found = self.listed_as(system, self.LINES[system].replace("{root}", str(root)),
                                       {"504": f" A=b JOBOS_HOME={root} C=d"})
                self.assertEqual([one for one in found if one.role], [
                    uninstall.Process(501, 1, "client", None),
                    uninstall.Process(502, 501, "server", there),
                    uninstall.Process(503, 501, "client", there),
                    uninstall.Process(504, 501, "server", there if system == "darwin" else None),
                    uninstall.Process(508, 501, "client", None)])
                self.assertEqual([one.pid for one in found if not one.role],
                                 [510] if system == "darwin" else [4, 510])
                asked, *more = self.calls(program)[before:]
                self.assertEqual([each[-1] for each in more],
                                 ["501", "504", "508"] if system == "darwin" else [],
                                 "each role without `--home` is asked for, and no other program")
                self.assertEqual(asked[1:len(words) + 1], words)
                self.assertEqual("GetOwnerSid" in asked[-1], system == "win32",
                                 "the list of Windows has the programs of every account")

    @unittest.skipUnless(os.name == "posix", "the paths in a Mac's list are those of a Mac")
    def test_a_mac_shows_the_environment_of_one_role_and_the_home_in_it(self):
        """With a blank before each variable, and no sign where a value has one in it."""
        root, line = self.tmp / "two of them", "/x/python -P -m jobos server run"
        for directory in (root, self.tmp / "two", self.tmp / "third"):
            directory.mkdir()
        own, there = f" HOME={self.home}", paths.dirs({"JOBOS_HOME": str(root)})
        for shown, found in (
                ("", None), (" PATH=/usr/bin", None), (" and more words", None),
                (f" PATH=/usr/bin{own} SHELL=/bin/zsh", self.dirs),
                (f"{own} JOBOS_HOME=", self.dirs),
                (" HOME=/another/account PATH=/usr/bin", None),
                (f"{own} JOBOS_HOME={root}", there), (f" JOBOS_HOME={root} PATH=/usr/bin", there),
                (f" JOBOS_HOME={root} BASH_FUNC_x%%=() {{ :; }}{own}", there),
                (f"{own} NOT_JOBOS_HOME={self.tmp / 'two'} A=b=c d JOBOS_HOME={root}", there),
                (f"{own} JOBOS_HOME={self.tmp / 'gone'}", None), (f"{own} JOBOS_HOME=two", None),
                (f"{own} A=cd x JOBOS_HOME={self.tmp / 'third'} B=c JOBOS_HOME={root}", None)):
            with self.subTest(shown), contextlib.chdir(self.tmp):
                told = self.listed_as("darwin", f"  501     1 {line}\n", {"501": shown})
                self.assertEqual(told, [uninstall.Process(501, 1, "server", found)])
                self.assertEqual(self.calls("ps")[-1][1:],
                                 ["-xwwE", "-o", "command=", "-p", "501"])
        ask = uninstall._ask
        with mock.patch.object(uninstall, "_ask", lambda *words: (
                f"vi letter{own}" if "-p" in words else ask(*words))):
            self.assertIsNone(self.listed_as("darwin", f"  501     1 {line}\n")[0].dirs,
                              "the number is another program's by now")

    def test_the_form_of_a_command_that_runs_a_role(self):
        for words, told in (
                (["/x/bin/jobos", "server", "run"], ("server", "")),
                (["jobos", "--home", "/a b", "client", "run", "--fps", "5"], ("client", "/a b")),
                (["jobos", "--home=/a b", "client", "run"], ("client", "/a b")),
                (["/x/python3.11", "-I", "-W", "error", "-m", "jobos", "server", "run"],
                 ("server", "")),
                (["python", "/x/bin/jobos", "client", "run"], ("client", "")),
                (["/x/python3.14t", "-m", "jobos", "client", "run"], ("client", "")),
                (["/x/python", "-P", "-m", "jobos", "client", "run"], ("client", "")),
                (["C:\\x\\pythonw.exe", "-m", "jobos", "client", "run"], ("client", "")),
                (["pypy3", "-m", "jobos", "client", "run"], ("client", "")),
                (["/A/JobOS.app/Contents/MacOS/JobOS", "run", "/x/python", "-m", "jobos", "client",
                  "run"], ("client", "")),
                (["/usr/bin/env", "/x/python", "-P", "-m", "jobos", "--home", "/a b", "client",
                  "run"], ("client", "/a b")),
                (["/usr/bin/env"], None), (["env", "vi", "jobos", "client", "run"], None),
                ([], None), ([""], None), (["jobos"], None), (["jobos", "server"], None),
                (["jobos", "run"], None), (["jobos", "run", "python"], None),
                (["jobos", "--home"], None), (["jobos", "--home", "/a"], None),
                (["jobos", "server", "stop"], None), (["jobos", "agents", "run"], None),
                (["jobos", "--ho", "/a", "client", "run"], None),
                (["python", "-m"], None), (["python", "-W"], None), (["python"], None),
                (["python", "-c", "x", "/x/bin/jobos", "client", "run"], None),
                (["python", "-m", "jobos.cli", "client", "run"], None),
                (["bash", "/x/bin/jobos", "client", "run"], None),
                (["sudo", "python", "-m", "jobos", "client", "run"], None),
                (["timeout", "60", "jobos", "client", "run"], None),
                (["sh", "-c", "jobos client run"], None)):
            with self.subTest(words):
                self.assertEqual(uninstall._role_of(words), told)

    def test_both_shells_of_windows_read_the_words_of_a_line_unchanged(self):
        """`cmd` knows no single quotation marks, so a word that needs some has double ones."""
        words = ["tool", "--home=C:\\x", "D:\\", "a b", "", "it's",
                 "Bob\u2019s \u2018PC\u201a \u201b", "C:\\x y\\z", "--home=a b", "(1);&|<>^", "@a",
                 "#c", "a,b", "\u0141\u00f3d\u017a"]
        with mock.patch.object(autostart, "_system", lambda: "win32"):
            line = uninstall._quoted(*words)
        self.assertEqual(line, "tool --home=C:\\x D:\\ \"a b\" \"\" \"it's\" "
                               "\"Bob\u2019s \u2018PC\u201a \u201b\" \"C:\\x y\\z\" \"--home=a b\" "
                               "\"(1);&|<>^\" \"@a\" \"#c\" \"a,b\" \u0141\u00f3d\u017a")
        self.assertEqual(words_in_cmd(line), words)
        self.assertEqual(words_in_windows_powershell(line), [word for word in words if word],
                         "that hands no empty word on")

    def test_a_word_in_which_one_of_them_reads_something_is_for_powershell(self):
        """PowerShell reads nothing between its single quotation marks but five signs that it takes
        for one, each of which has to stand there twice."""
        for word in ("a $HOME", "a `b`", "\u201ca b\u201d", "\u201ea b", "a %OS%", "a !OS!",
                     "C:\\a(b)\\", "$HOME'\u2018\u2019\u201a\u201b"):
            with self.subTest(word), mock.patch.object(autostart, "_system", lambda: "win32"):
                line = uninstall._quoted(word, "c")
                self.assertEqual(line, f"{about.for_powershell(word)} c")
                self.assertEqual(words_in_windows_powershell(line), [word, "c"])
                double = f'"{word}" c'
                self.assertNotEqual((words_in_cmd(double), words_in_windows_powershell(double)),
                                    ([word, "c"], [word, "c"]), "double ones would do")
        with mock.patch.object(autostart, "_system", lambda: "win32"):
            self.assertEqual(uninstall._quoted('say "a b"', "$'\u2018\u2019\u201a\u201b"),
                             "'say \"a b\"' '$''\u2018\u2018\u2019\u2019\u201a\u201a\u201b\u201b'")

    def read_by(self, powershell, words):
        """The words that a program gets of these, as they are written in a line of PowerShell."""
        code = "import json, sys; print(json.dumps(sys.argv[1:]))"
        return json.loads(in_powershell(powershell, " ".join(
            ["&", *map(about.for_powershell, (sys.executable, "-c", code)), words])))

    @unittest.skipUnless(POWERSHELLS, "needs a PowerShell")
    def test_powershell_reads_the_words_of_a_line_unchanged(self):
        """It takes the quotation marks of a text for such marks as well. That of every Windows and
        the newer one differ in what they hand on, so each is asked that is there."""
        words = ["a", "b c", "it's", "Bob\u2019s \u2018PC\u201a \u201b", "$HOME `x` (1);&|",
                 "\u201cd e\u201d", "5% f!", "C:\\x y", "D:\\", "--home=a b", "@a", "#c", "a,b",
                 "\u0141\u00f3d\u017a"]
        share = str(PureWindowsPath("\\\\nas\\my share"))
        with mock.patch.object(autostart, "_system", lambda: "win32"):
            line = uninstall._quoted(*words, share, "uninstall")
        for powershell in POWERSHELLS:
            with self.subTest(powershell=powershell):
                self.assertEqual(self.read_by(powershell, line), [*words, share[:-1], "uninstall"])

    @unittest.skipUnless(os.name == "nt", "Windows alone has `cmd`")
    def test_cmd_reads_the_words_of_a_line_unchanged(self):
        words = ["a", "b c", "it's", "Bob\u2019s \u2018PC\u201a \u201b", "(1);&|<>^", "C:\\x y",
                 "D:\\", "--home=a b", "", "@a", "#c", "a,b", "\u0141\u00f3d\u017a"]
        code = "import json, sys; print(json.dumps(sys.argv[1:]))"
        with mock.patch.object(autostart, "_system", lambda: "win32"):
            line = uninstall._quoted(*words)
        # With `/s` it takes the first quotation mark and the last one away, and reads the rest.
        said = subprocess.run(f'cmd /d /s /c ""{sys.executable}" -c "{code}" {line}"',
                              capture_output=True, text=True)
        self.assertEqual(json.loads(said.stdout), words, said.stderr)

    def test_what_windows_powershell_makes_of_a_word_that_ends_in_a_backslash(self):
        """What stands for it in the tests says the same as the one of a Windows 11 did. On Windows
        it is asked again."""
        for words, read in (
                (["it's", "C:\\x y\\", "--home=a b", "@a", "", "#c", "a,b"],
                 ["it's", 'C:\\x y" --home=a', "b @a  #c a,b"]),
                (["C:\\a\u00a0b\\", "c", "d e"], ['C:\\a\u00a0b" c d', "e"]),
                (["C:\\a(b)$\\", "c", "d e"], ["C:\\a(b)$\\", "c", "d e"])):
            with self.subTest(words):
                line = " ".join(map(about.for_powershell, words))
                self.assertEqual(words_in_windows_powershell(line), read)
                if os.name == "nt":     # the first one, which every Windows has
                    self.assertEqual(self.read_by(POWERSHELLS[0], line), read)

    @unittest.skipUnless(os.name == "posix", "runs a shell")
    def test_a_shell_reads_the_words_of_a_line_unchanged(self):
        words = ["a", "b c", "it's", "$HOME `x` (1);&|", "-x", "", "#c", "*"]
        said = subprocess.run(["/bin/sh", "-c", f"printf '%s\\0' {uninstall._quoted(*words)}"],
                              capture_output=True, text=True)
        self.assertEqual(said.stdout.split("\0")[:-1], words)

    def test_windows_takes_a_command_line_apart_by_its_quotation_marks(self):
        for words in (["a", "b c", ""], ["C:\\x y\\z.exe", 'a "quoted" word', "C:\\end\\"],
                      ["C:\\an end\\", "\\\\server\\share", '\\"', "a\\\\b"]):
            with self.subTest(words):
                self.assertEqual(uninstall._words_of_windows(subprocess.list2cmdline(words)), words)

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "needs files that are shut")
    def test_what_linux_does_not_show_of_a_process_cannot_be_told(self):
        """One that has ended meanwhile is none."""
        def process(number, *words, shut=(), without=()):
            at = self.tmp / "proc" / str(number)
            at.mkdir(parents=True)
            (at / "cmdline").write_bytes("\0".join([*words, ""]).encode())
            (at / "stat").write_text(f"{number} (a program) S 90 1 1", encoding="utf-8")
            (at / "environ").write_bytes(f"HOME={self.home}\0".encode())
            for name in without:
                (at / name).unlink()
            for name in shut:
                (at / name).chmod(0)

        run = ("jobos", "server", "run")
        process(11, *run)
        process(12, *run, shut=["environ"])
        process(13, *run, shut=["cmdline"])
        process(14, *run, without=["environ"])
        process(15, "vi", *run, shut=["environ"])
        self.assertEqual(sorted(uninstall._processes_of_linux(self.tmp / "proc"),
                                key=lambda one: one.pid), [
            uninstall.Process(11, 90, "server", paths.dirs({}, "linux", self.home)),
            uninstall.Process(12, 90, "server", None), uninstall.Process(13, 0, "", None)])
        self.assertIsNone(uninstall._processes_of_linux(self.tmp / "none"))

    def test_a_system_that_gives_no_list_does_not_tell(self):
        self.assertIsNone(self.listed_as("darwin", ""))
        with mock.patch.dict(os.environ, {"FAKE_REFUSES": "powershell"}):
            self.assertIsNone(self.listed_as("win32", "1 0 x"))
        self.assertIsNone(uninstall._processes_of_linux(self.tmp / "none"))


class Questions(Plan):
    def test_a_plan_from_which_nothing_goes_does_not_say_that_nothing_starts(self):
        """Only recordings are there. Then something starts a role that this command leaves."""
        self.recording()

        def first():
            return uninstall._told(self.look(), delete=False, keep_tool=True)[0]

        self.assertEqual(first(), "Nothing of JobOS runs on this computer or starts at login.")
        with mock.patch.object(uninstall, "_at_login", lambda *_: ("", ("Mine starts it.",))):
            self.assertEqual(first(), "Nothing of JobOS can be removed from this computer now.")

    def test_where_nothing_can_go_now_nothing_is_asked(self):
        """A yes would change nothing. The plan says what is to be done first."""
        kept = self.recording()
        for words, there in itertools.product(((), ("--yes",), ("--yes", "--delete-data")),
                                              (True, False)):
            with self.subTest(words, there=there), mock.patch.object(
                    uninstall, "_at_login", lambda *_: ("", ("Mine starts it.",))):
                before = listing(self.home)
                status, out, err = self.uninstall(*words, answers=["y", "y"] if there else None)
                self.assertEqual((status, err, self.asked, listing(self.home)),
                                 (1, "", [], before))
                lines = out.splitlines()
                self.assertEqual(lines[0],
                                 "Nothing of JobOS can be removed from this computer now.")
                self.assertIn("Mine starts it.", out)
                again = uninstall._go_on(words[1:])
                self.assertEqual(lines[-1], "Nothing was removed. Once what stands above is put "
                                            f"right, {again} goes on.")
        self.uninstall("--yes", "--delete-data")
        self.assertFalse(kept.exists())

    def test_an_agent_of_another_jobos_on_the_list_is_no_reason_to_ask(self):
        """JobOS is gone but for what the person has kept, and another home has the tool. A yes took
        the agent off the list, which nothing had named."""
        self.server_is_here()
        (self.dirs.state / "server.log").unlink()
        with self.copy(self.tmp / "another"):
            home = self.agent()
        files.write_json(hermes.agents_file(self.dirs),
                         [{"home": str(home), "profile": None, "job": "acme"}])
        self.listed = [uninstall.Process(11, 1, "server", paths.dirs(
            {"JOBOS_HOME": str(self.tmp / "another")}))]
        before = listing(self.home, self.agents)
        for words, there in (((), True), (("--yes",), False), ((), False)):
            with self.subTest(words, there=there):
                status, out, err = self.uninstall(*words, answers=["y", "y"] if there else None)
                self.assertEqual((status, err, self.asked), (0, "", []))
                self.assertTrue(out.startswith("Nothing of JobOS runs on this computer or starts "
                                               "at login.\nKept, unless you say otherwise:\n"))
                self.assertIn(f"\nThe plugin in the Hermes agent at {home} stays: ", out)
                self.assertTrue(out.endswith(
                    "\nNothing was removed. `jobos uninstall --delete-data` deletes the "
                    "recordings, the records and the settings.\n"), out)
                after = listing(self.home, self.agents)
                for found in (before, after):
                    found.pop(str(self.agents / "calls.json"), None)
                self.assertEqual(after, before)
        status, out, _ = self.uninstall("--delete-data", answers=["y"])
        self.assertEqual((status, self.asked), (0, [
            "Remove JobOS: the recordings, the records and the settings? [y/N] "]))
        self.assertFalse(self.dirs.data.exists())

    def test_what_is_said_of_a_list_that_cannot_be_used_is_broken_between_words(self):
        """A terminal does not break a path behind a colon at the end of a sentence, because a
        person copies it, also where a directory has a blank in its name, as on every Mac. The file
        is named once."""
        far = paths.dirs({"JOBOS_HOME": str(self.tmp / "Application Support" / ("deep" * 12))})
        for dirs, link in itertools.product((self.dirs, far), (True, False)):
            file = deletions.deletions_file(dirs)
            said = uninstall._not_used(dirs, (
                f"{file} is a link to {self.tmp / 'away'}, and nothing is found there" if link else
                "it does not hold a list of deletions"))
            with self.subTest(said), \
                    mock.patch.object(sys, "stdout", mock.Mock(isatty=lambda: True)), \
                    mock.patch.object(shutil, "get_terminal_size",
                                      lambda: os.terminal_size((80, 24))):
                rows = Terminal()._rows(said)
                self.assertEqual([str(file) in row for row in rows].count(True), 1)
                self.assertEqual([row for row in rows if len(row) > 79
                                  and " " in row.replace(str(file), "")], [])

    def test_the_plan_in_three_groups_and_the_first_question(self):
        self.both()
        status, out, err = self.uninstall(answers=["n"])
        self.assertEqual((status, err, self.asked), (1, "", [FIRST]))
        lines = out.splitlines()
        self.assertEqual([line for line in lines if not line.startswith("  ")], [
            "JobOS will be removed from this computer:",
            "Kept, unless you say otherwise:",
            "Not JobOS's to remove: uv, ffmpeg, Hermes",
            "The system keeps: the journal of the recorder, the journal of the server",
            *uninstall.look(self.dirs).notes, "", "Nothing was removed."])
        self.assertEqual(lines[1], "  what starts the recorder and the server at login")
        self.assertEqual(lines[lines.index("Kept, unless you say otherwise:") - 1],
                         "  JobOS itself, the tool `jobos` of uv, "
                         f"{(self.prefix / 'uv-receipt.toml').stat().st_size} bytes in "
                         f"{self.prefix}")

    def test_the_first_question_names_everything_that_the_yes_is_for(self):
        """By its name and once, in the order of the plan. That has more rows than a terminal, and
        its beginning has scrolled away when the question stands."""
        known = self.paired()
        self.server_is_here()
        self.recorder_runs()
        self.entry("server")
        self.recording(start=T0)
        deletions.add(self.dirs, T0, T0 + 300, known)
        for name in ("work", "at-home"):
            home = self.agent(self.agents / "profiles" / name, name)
            self.put(home / "cache" / "scratch" / "jobos-screens" / "screen-1773483300.jpg")
        self.put(self.temp / "jobos-play-1773483300-ab_9xy01.mp4")
        reader_run.switch_on(self.dirs, ["You"])
        plan = self.look()
        names = ["the recorder", "what starts the server at login", "the pairing with Acme Ltd",
                 "a deletion that waits for the server", "recordings that you have had deleted",
                 "JobOS's plugin in Hermes", "pictures that an agent looked at",
                 "logs and working files", "the recorder's working files",
                 "the tab of the reader of chats",
                 "copies of recordings that were made to be played"]
        self.assertEqual(uninstall._first_question(plan, False, True),
                         f"Remove JobOS: {', '.join(names[:-1])} and {names[-1]}?")
        self.assertEqual(uninstall._first_question(plan, True, False), (
            f"Remove JobOS: {', '.join(names)}, the tool, the recordings, the records and the "
            "settings?"))
        nothing = replace(plan, removed=(), stuck="It stays.")
        self.assertEqual(uninstall._first_question(nothing, False, False), "Remove JobOS?")

    def test_a_no_and_everything_that_is_no_yes_leave_every_file_as_it_was(self):
        self.both()
        before = self.all_there()
        for answers in (["n"], [""], ["no"], ["ye"], ["yes please"], ["j"], ["1"], [],
                        [KeyboardInterrupt()], None):
            with self.subTest(answers=answers), \
                    mock.patch.object(uninstall, "_remove") as remove:
                status, out, err = self.uninstall(answers=answers)
                self.assertEqual((status, remove.mock_calls), (1, []))
                if answers is None:
                    self.assertEqual(self.asked, [])
                    self.assertEqual(err, "jobos: nobody is there to be asked, so nothing was "
                                     "removed. `--yes` removes JobOS without the question, and "
                                     "`--delete-data` deletes the recordings, the records and the "
                                     "settings as well.\n")
                else:
                    self.assertEqual((self.asked, err), ([FIRST], ""))
                    self.assertEqual(out.splitlines()[-1], "Nothing was removed.")
                self.assertEqual(self.all_there(), before)
        self.assertEqual(self.changes(), [["systemctl", "--user", "daemon-reload"],
                                          ["systemctl", "--user", "enable", "jobos-client.service"],
                                          ["systemctl", "--user", "daemon-reload"],
                                          ["systemctl", "--user", "enable",
                                           "jobos-server.service"]], "what the test itself set up")

    def answered(self, *words, answers=None):
        """What the removal is called with, or None: whether the data goes, and whether the tool
        is to stay."""
        with mock.patch.object(uninstall, "_remove", return_value=0) as remove:
            self.uninstall(*words, answers=answers)
        if not remove.mock_calls:
            return None
        plan, delete, keep_tool, _ = remove.call_args.args
        self.assertIsInstance(plan, uninstall.Plan)
        return delete, keep_tool

    def test_each_of_the_two_answers_is_asked_for_once_and_none_answers_the_other(self):
        self.both()
        for words, answers, asked, given in (
                ((), ["y", "n"], [FIRST, SECOND], (False, False)),
                ((), ["y", "y"], [FIRST, SECOND], (True, False)),
                ((), [" YES ", "Yes"], [FIRST, SECOND], (True, False)),
                ((), ["y", ""], [FIRST, SECOND], (False, False)),
                ((), ["y"], [FIRST, SECOND], (False, False)),
                ((), ["y", KeyboardInterrupt()], [FIRST, SECOND], None),
                (("--yes",), ["n"], [SECOND], (False, False)),
                (("--yes",), ["y"], [SECOND], (True, False)),
                (("--yes",), None, [], (False, False)),
                (("--delete-data",), ["n"], [WITH_DATA], None),
                (("--delete-data",), ["y"], [WITH_DATA], (True, False)),
                (("--keep-tool",), ["n"], [
                    "Remove JobOS: what starts the recorder and the server at login, the pairing "
                    "with Acme Ltd, JobOS's plugin in Hermes and logs and working files? [y/N] "],
                 None),
                (("--delete-data",), None, [], None),
                (("--yes", "--delete-data"), None, [], (True, False)),
                (("--yes", "--delete-data", "--keep-tool"), None, [], (True, True))):
            with self.subTest(words=words, answers=answers):
                self.assertEqual(self.answered(*words, answers=answers), given)
                self.assertEqual(self.asked, asked)

    def test_the_second_question_names_what_is_there_and_is_not_asked_for_nothing(self):
        self.paired()
        self.assertEqual(self.answered(answers=["y"]), (False, False))
        self.assertEqual(self.asked, ["Remove JobOS: the pairing with Acme Ltd, logs and working "
                                      "files and the tool? [y/N] "])
        self.recording()
        self.answered(answers=["y"])
        self.assertEqual(self.asked[1:], ["Delete the recordings as well? It cannot be undone. "
                                          "[y/N] "])
        files.write_json(self.dirs.config / "recorder.json", {"fps": 5})
        self.answered(answers=["y"])
        self.assertEqual(self.asked[1:], ["Delete the recordings and the settings as well? It "
                                          "cannot be undone. [y/N] "])

    def test_with_the_option_the_data_stands_among_what_goes_and_a_pass_does_not(self):
        self.server_is_here()
        self.put(self.dirs.data / "passes" / "minutes" / "notes.db", 40)
        _, out, _ = self.uninstall("--delete-data", answers=["n"])
        lines = out.splitlines()
        at = lines.index("Deleted with it, as `--delete-data` says:")
        self.assertTrue(lines[at + 1].startswith("  the recordings and the records, "))
        self.assertTrue(lines[at + 2].startswith("  the settings, "))
        always = ["Kept in any case:", "  what the passes of installed packages keep, 40 bytes in "
                                       f"{self.dirs.data / 'passes'}"]
        self.assertEqual(lines[at + 3:at + 5], always)
        self.assertNotIn("Kept, unless you say otherwise:", lines)
        _, out, _ = self.uninstall(answers=["n"])
        lines = out.splitlines()
        at = lines.index("Kept, unless you say otherwise:")
        self.assertEqual(lines[at + 3:at + 5], always)

    def test_where_nothing_is_set_up_the_tool_alone_is_offered(self):
        size = (self.prefix / "uv-receipt.toml").stat().st_size
        before = self.all_there()
        status, out, err = self.uninstall(answers=["n"])
        self.assertEqual((status, err, self.asked), (1, "", ["Remove the tool? [y/N] "]))
        self.assertEqual(out, (
            "JobOS is not set up on this computer: nothing of it runs or starts at login, and "
            "there are no recordings, no records and no settings of it.\n"
            "The installed tool can be removed:\n"
            f"  JobOS itself, the tool `jobos` of uv, {size} bytes in {self.prefix}\n"
            f"Not JobOS's to remove: uv, ffmpeg, Hermes\n{ELSEWHERE}\n\n"
            "Nothing was removed.\n"))
        self.assertEqual(self.all_there(), before, "a look makes no directory")
        self.assertEqual(self.answered(answers=["y"]), (False, False))
        self.assertEqual(self.asked, ["Remove the tool? [y/N] "])

    def test_where_there_is_nothing_at_all_to_remove_nothing_is_asked(self):
        self.assertEqual(self.uninstall("--keep-tool", answers=["y"])[0], 0)
        self.assertEqual(self.asked, [])
        (self.prefix / "uv-receipt.toml").unlink()
        status, out, _ = self.uninstall(answers=["y"])
        self.assertEqual((status, self.asked), (0, []))
        self.assertEqual(out.splitlines()[-1], f"JobOS runs from {self.prefix}, which is no tool "
                                               "of uv's. It is left as it is.")

    def test_a_ctrl_c_during_the_look_is_a_no(self):
        with mock.patch.object(uninstall, "look", side_effect=KeyboardInterrupt):
            self.assertEqual(self.uninstall(answers=["y"]), (1, "\nNothing was removed.\n", ""))

    def test_an_input_that_is_a_pipe_is_nobody(self):
        self.server_is_here()
        with mock.patch.object(sys, "stdin", io.StringIO("y\ny\n")), \
                mock.patch.object(uninstall, "_remove") as remove:
            self.assertFalse(Terminal().interactive())
            self.assertFalse(uninstall._agrees(Terminal(), "Remove JobOS?"))
        self.assertEqual(remove.mock_calls, [])


class Application(Plan):
    """The helper application of a Mac."""

    SYSTEM = "darwin"
    TOOLS = ("launchctl",)

    def setUp(self):
        super().setUp()
        self.macs = self.tmp / "Applications of the Mac"
        self.macs.mkdir()
        patch = mock.patch.object(macos, "app_dirs",
                                  lambda: (self.home / "Applications", self.macs))
        patch.start()
        self.addCleanup(patch.stop)
        self.place = self.home / "Applications" / "JobOS.app"

    def test_the_place_and_the_identifier_are_those_of_the_build(self):
        self.assertEqual(macos_build.place(), self.place)
        sources = plistlib.loads(macos_build.source("Info.plist").read_bytes())
        self.assertEqual(sources["CFBundleIdentifier"], "tech.jobos.recorder")

    def test_an_application_has_the_identifier_that_its_own_file_names(self):
        self.assertEqual(macos_build.identifier(self.place), "")
        self.app(self.place)
        self.assertEqual(macos_build.identifier(self.place), "tech.jobos.recorder")
        for broken in (b"", b"<plist><dict></dict></plist>", b"\xff\x00", b"<a", b"bplist00"):
            (self.place / "Contents" / "Info.plist").write_bytes(broken)
            self.assertEqual(macos_build.identifier(self.place), "", broken)

    def test_the_application_and_what_a_build_left_are_in_the_plan(self):
        self.app(self.place)
        self.put(self.place.parent / ".jobos-build-ab_9xy01" / "JobOS.swift", 60)
        self.put(self.place.parent / ".jobos-build-mine" / "file")
        [application, left] = self.look().removed
        self.assertEqual(application.what, "the application JobOS.app, with what macOS allows it "
                                           "and what it has noted")
        self.assertEqual(application.path, self.place.parent)
        self.assertEqual(left, uninstall.Thing("what was left of a build of the application",
                                               self.place.parent, 60))

    def test_another_application_is_named_as_not_jobos_own(self):
        self.app(self.place, identifier="com.example.another")
        self.app(self.macs / "JobOS.app")
        named = self.tmp / "own" / "JobOS.app"
        self.app(named)
        files.write_json(self.dirs.config / "recorder.json",
                         {"app": str(named / "Contents" / "MacOS" / "JobOS")})
        plan = self.look()
        self.assertEqual([thing.what for thing in plan.removed], [])
        self.assertEqual(plan.foreign[3:], (
            f"the application {self.place}", f"the application {self.macs / 'JobOS.app'}",
            f"the application {named}"))

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_link_and_a_directory_that_is_the_macs_own_are_a_persons(self):
        self.app(self.macs / "JobOS.app")
        self.place.parent.mkdir()
        self.place.symlink_to(self.macs / "JobOS.app")
        self.assertEqual(self.look().removed, ())
        self.place.unlink()
        self.place.parent.rmdir()
        self.place.parent.symlink_to(self.macs)
        self.assertEqual(self.look().removed, ())


if __name__ == "__main__":
    unittest.main()
