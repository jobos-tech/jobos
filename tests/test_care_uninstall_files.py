"""`jobos uninstall`: which files go and which stay, each with a file of the person's beside it."""

import contextlib
import errno
import io
import itertools
import json
import os
import re
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import time
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jobos import autostart, cli, files, hermes, own_files, paths, ring, uninstall
from jobos.client import api, deletions, describe, front_log, leaving, pairing, uploader
from jobos.client import cli as client_cli
from jobos.client import run as client_run
from jobos.client.reader import run as reader_run
from jobos.client.recorder import supervisor
from jobos.server.store import Store
from tests.care_uninstall_support import (
    POWERSHELLS, T0, Computer, begins, in_powershell, listing, placed_one_by_one)

STATE = {
    "what the running server wrote about itself": "server.json",
    "the server's log": "server.log",
    "the older part of the server's log": "server.log.1",
    "the number of the process that writes the server's log": "server.log.pid",
    "the working directory of a transcript": "transcribe/acme-20260314T1015-0123/far.wav",
    "the log of the recognizer": "transcribe.log",
    "the first picture that the setup showed": "acme-20260314T101500.jpg",
    "a copy of a recording that was made to be played":
        "play/jobos-play-acme-1773483300-ab_9xy01.mp4",
    "the flag of a paired computer": "paired",
    "the flag of a pause": "paused",
    "when the person has resumed last": "resumed",
    "what the application of a Mac was writing when it was ended":
        "front/now.json.00005164.tmp.sb-f974af26-5r6w3E",
    "whom the ring was recorded for": "recorded-for.json",
    "which ring the recorder has claimed": "recorder-ring.json",
    "what the uploader has delivered": "uploaded.json",
    "since when the server has not answered": "unanswered.json",
    "what the last pass of the reader was": "reader-status.json",
    "the reader's directory for a job": "reader/jobos-acme/recorder.lock",
    "the recorder's log": "recorder.log",
    "the log of the client": "client.log",
    "the last report of the capture module": "capture.json",
    "a request to ask for the screen": "allow-screen.request",
    "the desktop's permission to go on without asking": "portal-token",
    "one for each set of screens": "portal-tokens.json",
    "a token that was not written to its end": "portal-token.ab_9xy01.tmp",
    "the journal of an update": "update.json",
    "the token of a job's bot": "bots/acme.token",
    "one that was not written to its end": "bots/acme.token.ab_9xy01.tmp",
}
"""What the state directory holds, each by its place in it."""

DATA = {
    "the records": "server.db",
    "a copy of the records": "server.db.before-0.0.1",
    "a recording of the archive":
        "jobs/acme/recordings/c_0123456789ab/20260314/v-20260314T101500.mkv",
    "a transcript": "jobs/acme/meetings/20260314T1015-0123.json",
    "an upload that is not finished":
        "incoming/c_0123456789ab/v-20260314T102000.mkv.0123456789abcdef.part",
    "a recording in the ring": "ring/v-20260314T101500.mkv",
    "a recording of an earlier pairing": "set-aside/20260313T080000-globex/v-20260313T075500.mkv",
}
"""What the data directory holds and a person can want to keep."""

SETTINGS = {
    "the server's settings": "server.json",
    "the owner token": "owner-token",
    "the recorder's settings": "recorder.json",
    "the list of agents": "agents.json",
}


class Files(Computer):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(uninstall, "GONE_SECONDS", 0))
        self.hermes = None
        self.beside = [self.neighbor(directory, name)
                       for directory in (self.dirs.config, self.dirs.data, self.dirs.state)
                       for name in ("mine.txt", "jobos.txt", "jobos-mine/notes.txt",
                                    ".jobos/notes.txt")]
        # What is said of them: on Windows and on a Mac the three are in one directory of JobOS's.
        around = {path.parent for path in (self.dirs.config, self.dirs.data, self.dirs.state)}
        self.near = [f".jobos, jobos-mine, jobos.txt and mine.txt in {one}." for one in around
                     if len(around) == 1]

    def removed(self, *words):
        """Run the removal, and check that what is beside JobOS's files is as it was, to the
        byte. Returns what was printed."""
        before = {path: (path.stat().st_mtime_ns, path.read_bytes()) for path in self.beside}
        _, out, _ = self.uninstall("--yes", *words)
        self.whole(*self.beside)
        self.assertEqual({path: (path.stat().st_mtime_ns, path.read_bytes())
                          for path in self.beside}, before)
        return out

    @staticmethod
    def goes_on(role, runs=True):
        """The role runs whoever asks it to end, or nobody can tell whether it does."""
        return mock.patch.multiple(uninstall, _stop=lambda *_: ["it did not"],
                                   _runs=lambda one, *_: runs if one == role else False)

    def meanwhile(self, change):
        """Have something happen after the roles have ended and before the files go."""
        ends = uninstall._end_reader

        def happens(*arguments):
            change()
            return ends(*arguments)

        return mock.patch.object(uninstall, "_end_reader", happens)

    def group(self, out, heading):
        """The sentences below a heading of the summary."""
        rows = out[out.rindex("JobOS is "):].splitlines()
        if heading not in rows:
            return []
        below = rows[rows.index(heading) + 1:]
        return [row[2:] for row in below[:next(
            (at for at, row in enumerate(below) if not row.startswith("  ")), len(below))]]

    def there(self, directory, name):
        """A file of JobOS's in one of its directories. Its content is no more than its name
        needs."""
        path = directory / name
        if name.endswith(".json"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("[]\n" if name == "agents.json" else "{}\n", encoding="utf-8")
            return path
        if name == "server.db":
            path.parent.mkdir(parents=True, exist_ok=True)
            Store(path).close()
            return path
        if name.endswith(".mkv"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(ring.CLUSTER + bytes(100))
            return path
        return self.put(path, 30)


class Each(Files):
    """One test for each thing: it is there before, and gone or kept afterward."""

    def goes(self, *paths_of_it):
        for words in ((), ("--delete-data",)):
            with self.subTest(words=words):
                made = [make() for make in paths_of_it]
                self.assertTrue(all(os.path.lexists(path) for path in made))
                self.removed(*words)
                for path in made:
                    self.assertFalse(os.path.lexists(path), path)

    def stays_unless_asked(self, make):
        path = make()
        held = path.read_bytes()
        self.removed()
        self.assertEqual(path.read_bytes(), held)
        self.removed("--delete-data")
        self.assertFalse(path.exists())
        self.assertFalse(self.dirs.data.exists() or self.dirs.config.exists())


def _each(what, name, group):
    """A test for a file of a directory, which names what the file is."""
    if group == "state":
        def test(self):
            self.goes(lambda: self.there(self.dirs.state, name))
            self.assertFalse(self.dirs.state.exists())
    else:
        def test(self):
            self.stays_unless_asked(lambda: self.there(getattr(self.dirs, group), name))
    test.__doc__ = f"{what}: `{name}`"
    return test


for _group, _things in (("state", STATE), ("data", DATA), ("config", SETTINGS)):
    for _what, _name in _things.items():
        _words = "".join(letter if letter.isalnum() else "_" for letter in _what)
        setattr(Each, f"test_{_words}_{'goes' if _group == 'state' else 'stays_unless_asked'}",
                _each(_what, _name, _group))


class Counted(Files):
    """What the job's agent has asked of a model is counted in files that the server takes into its
    records. Those that wait for that stay as long as the records and the settings do."""

    NAMES = (f"{'0a' * 16}.json", f"{'1b' * 16}.tmp", f"{'2c' * 16}.odd", "waiting", "dropped",
             "unattributed")

    def setUp(self):
        super().setUp()
        self.directory = self.dirs.state / "usage"
        self.counts = [self.put(self.directory / name, 30) for name in self.NAMES]
        self.log = self.put(self.dirs.state / "server.log")
        self.token = self.put(self.dirs.config / "owner-token")

    def beside_them(self):
        self.beside += [self.neighbor(self.counts[0], name)
                        for name in ("notes.txt", "0a0a.json", "waiting.txt")]

    def test_the_second_question_is_about_them_too(self):
        self.beside_them()
        plan = uninstall.look(self.dirs)
        self.assertEqual(plan.data, ("the records", "the settings"))
        [group] = [one for one in uninstall._groups(self.dirs, plan.found, plan.ring)
                   if one.what == "the records"]
        self.assertEqual((group.path, sorted(one.path for one in group.files)),
                         (self.directory, sorted(map(str, self.counts))))
        self.assertIn(f"notes.txt and waiting.txt in {self.directory}", " ".join(plan.others))

    def test_they_stay_with_the_settings(self):
        self.beside_them()
        out = self.removed()
        self.assertEqual([path.exists() for path in (*self.counts, self.token, self.log)],
                         [True] * 7 + [False])
        self.assertIn(f"  The records, 180 bytes in {self.directory}. They are `{self.NAMES[0]}`, ",
                      out)

    @unittest.skipUnless(os.name == "posix", "a line removes a directory")
    def test_a_line_removes_their_directory_and_nothing_else_of_the_state(self):
        out = self.removed()
        self.assertIn(f"  The records, 180 bytes in {self.directory}. "
                      f"`{uninstall._by_hand(self.directory, whole=True)}` deletes that.\n", out)

    def test_they_go_with_the_settings(self):
        self.beside_them()
        out = self.removed("--delete-data")
        self.assertEqual([path.exists() for path in (*self.counts, self.token, self.log)],
                         [False] * 8)
        self.assertIn(f"  The records are removed from {self.directory}, 180 bytes in 6 files.\n",
                      out)

    def test_their_directory_goes_with_them_where_nothing_else_is_in_it(self):
        self.removed("--delete-data")
        self.assertFalse(self.directory.exists())


class Named(Files):
    """What goes by its name out of a directory that stays."""

    def test_what_the_recorder_keeps_beside_the_recordings_goes_and_they_stay(self):
        kept = [self.recording(), self.recording("a")]
        found = self.bookkeeping()
        unfinished = self.put(found[0].parent / "tracks.json.ab_9xy01.tmp")
        self.beside += [self.neighbor(found[0], name) for name in (
            "mine.txt", "status.json.bak", "my-status.json", "tracks.json.tmp",
            "status.json.ab_9xy012.tmp", "status.json.AB_9XY01.tmp")]
        out = self.removed()
        self.assertEqual([path.exists() for path in (*found, unfinished)], [False] * 4)
        self.assertEqual([path.stat().st_size for path in kept], [2000, 2000])
        self.assertIn(f"  The recorder's working files are removed from {found[0].parent}, 40 "
                      "bytes in 4 files.\n", out)
        self.assertIn(f"  Among them 2 recordings that no server has, 4.0 KB in "
                      f"{found[0].parent}.\n", out)

    def test_the_pairing_and_the_reader_go_and_what_was_not_written_to_its_end(self):
        known = self.paired()
        reader_run.switch_on(self.dirs, ["You"])
        config = self.dirs.config
        unfinished = [self.put(config / f"{name}.ab_9xy01.tmp")
                      for name in ("client.json", "reader.json", "owner-token", "agents.json")]
        self.beside += [self.neighbor(config / "x", name)
                        for name in ("mine.json", "client.json.bak", "client.json.tmp")]
        with mock.patch.object(api.Api, "leave", return_value=api.TOLD) as told:
            self.removed()
        [call] = told.call_args_list
        self.assertEqual(call.args, (known.server, known.token))
        self.assertEqual([path.exists() for path in unfinished], [False, False, True, True],
                         "what is left of a setting is asked about with the settings")
        self.assertEqual(self.removed("--delete-data").count("ettings are removed from "), 1)
        self.assertEqual(sorted(path.name for path in config.iterdir()),
                         ["client.json.bak", "client.json.tmp", "mine.json"])

    def test_a_pairing_whose_file_is_damaged_goes_and_the_settings_stay(self):
        config = paths.prepare(self.dirs).config
        self.there(config, "recorder.json")
        for name in ("client.json", "reader.json"):
            self.put(config / name)
        self.beside.append(self.neighbor(config / "x", "my-client.json"))
        out = self.removed()
        self.assertEqual(sorted(path.name for path in config.iterdir()),
                         ["my-client.json", "recorder.json"])
        self.assertIn(f"  The files of a pairing are removed from {config}, 20 bytes in 2 files."
                      "\n", out)

    @unittest.skipUnless(os.name == "posix", "sockets with a name in a directory")
    def test_the_socket_of_a_killed_recorder_goes_and_one_in_use_stays(self):
        gone = subprocess.Popen([sys.executable, "-c", ""])
        gone.wait()
        left, used = (self.runtime / f"jobos-ring-{number}.sock"
                      for number in (gone.pid, os.getpid()))
        self.enterContext(contextlib.chdir(self.runtime))
        for path in (left, used, self.runtime / "other.sock"):
            with socket.socket(socket.AF_UNIX) as made:
                made.bind(path.name)
        self.beside.append(self.neighbor(left))
        self.removed()
        self.assertEqual(sorted(path.name for path in self.runtime.iterdir()),
                         sorted([used.name, "mine.txt", "other.sock"]))

    def test_what_is_in_the_temporary_directory_goes(self):
        played = self.put(self.temp / "jobos-play-1773483300-ab_9xy01.mp4", 300)
        top = self.temp / "jobos-screens"
        seen = [self.put(top / name, 20) for name in (
            "acme/c_0123456789ab-1773483300.jpg", "acme/screen-1773483300.4711.tmp",
            "globex/screen-1773483300.jpg", "c_0-1773483300.jpg")]
        self.beside += [self.neighbor(played, "jobos-play-birthday.mp4"),
                        self.neighbor(seen[0], "holiday.jpg"), self.neighbor(played, "x/y.mp4")]
        out = self.removed()
        self.assertFalse(any(path.exists() for path in (played, *seen)))
        self.assertEqual(sorted(path.name for path in top.iterdir()), ["acme"], "one was empty")
        self.assertIn(f"  The copies of recordings that were made to be played are removed from "
                      f"{self.temp}.\n", out)
        self.assertIn("  The pictures that an agent looked at are removed from ", out)

    def test_only_what_was_in_the_temporary_directory_is_said_to_be_removed(self):
        """Of recordings above all."""
        name = "jobos-play-1773483300-ab_9xy01.mp4", "jobos-screens/acme/screen-1773483300.jpg"
        for path, said, other in ((name[0], "copies of recordings", "pictures"),
                                  (name[1], "pictures", "ecordings")):
            with self.subTest(path=path):
                left = self.put(self.temp / path, 30)
                out = self.removed()
                self.assertFalse(left.exists())
                self.assertIn(said, out)
                self.assertNotIn(other, out)

    def test_a_directory_of_pictures_that_is_empty_goes(self):
        """An agent removes its older pictures itself, and not their directories."""
        (self.temp / "jobos-screens" / "acme").mkdir(parents=True)
        self.listed = [uninstall.Process(11, 1, "server", paths.dirs(
            {"JOBOS_HOME": str(self.tmp / "another")}))]
        self.assertNotIn(str(self.temp), self.removed())
        self.assertTrue((self.temp / "jobos-screens" / "acme").is_dir(), "another home's as well")
        self.listed = []
        self.removed()
        self.assertEqual(os.listdir(self.temp), [])

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_link_in_the_temporary_directory_leads_nowhere(self):
        """Every account can write there, and a link can have any name."""
        pictures = self.neighbor(self.tmp / "holidays" / "x", "screen-1773483300.jpg")
        os.symlink(pictures.parent, self.temp / "jobos-screens")
        os.symlink(pictures, self.temp / "jobos-play-1773483300-ab_9xy01.mp4")
        self.beside.append(pictures)
        self.removed()
        self.assertEqual(len(os.listdir(self.temp)), 2)

    def test_what_is_in_the_temporary_directory_stays_for_another_home(self):
        self.server_is_here()
        played = self.put(self.temp / "jobos-play-1773483300-ab_9xy01.mp4", 300)
        seen = self.put(self.temp / "jobos-screens" / "acme" / "screen-1773483300.jpg", 20)
        with self.copy(self.tmp / "another"):
            self.entry("server")
        out = self.removed("--delete-data")
        self.assertTrue(played.exists() and seen.exists())
        for said in (f"Copies of recordings that were made to be played stay in {self.temp}",
                     "Pictures of the recorded screen that an agent looked at stay in "
                     f"{self.temp / 'jobos-screens'}"):
            self.assertIn(f"  {said} for the JobOS in {self.tmp / 'another'} (the systemd user "
                          "unit ", out)
        self.assertFalse(self.dirs.state.exists() or self.dirs.data.exists())


class Moved(Files):
    """Where the recorder's settings name other directories."""

    def setUp(self):
        super().setUp()
        self.ringed, self.logs = self.tmp / "disk" / "ring", self.tmp / "logs"
        self.states = self.tmp / "states"
        files.write_json(self.dirs.config / "recorder.json", {
            "root": str(self.ringed), "status_path": str(self.logs / "how.json"),
            "log_path": str(self.logs / "what.log"), "state_dir": str(self.states),
            "pause_path": str(self.logs / "do-not-disturb")})
        self.own = self.bookkeeping(self.dirs.data / "ring")
        self.files = [*self.bookkeeping(self.ringed),
                      *(self.put(self.logs / name) for name in ("how.json", "what.log")),
                      self.put(self.logs / "how.json.ab_9xy01.tmp"),
                      *(self.put(self.states / name) for name in uninstall.CAPTURE_FILES)]
        self.segment = self.recording(where=self.ringed)
        # A pause can be the flag of another program.
        self.beside.append(self.neighbor(self.logs / "x", "do-not-disturb"))

    def test_of_the_places_that_the_settings_name_only_recordings_go_and_on_the_second_yes(self):
        """A setting says where a file is, and not whose it is: each of these names could be one of
        the person's."""
        self.beside += [self.neighbor(directory / "x") for directory in (
            self.ringed, self.logs, self.states)]
        self.beside.append(self.neighbor(self.ringed / "x", "v-holiday.mkv"))
        places = (self.ringed, self.logs, self.states)
        before = listing(*places)
        out = self.removed()
        self.assertEqual(listing(*places), before)
        self.assertEqual([path for path in self.own if path.exists()], [])
        self.assertIn(f"  The recorder's recordings, 2.0 KB in {self.ringed}. They are the files "
                      "with names like `v-20260314T101500.mkv`.\n", out)
        self.removed("--delete-data")
        self.assertEqual([path for path in self.files if not path.exists()], [])
        self.assertFalse(self.segment.exists())

    def test_a_directory_that_the_settings_name_stays_when_it_is_empty(self):
        for path in self.files:
            path.unlink()
        self.removed("--delete-data")
        self.assertEqual((os.listdir(self.ringed), os.listdir(self.states)), ([], []))

    def test_what_came_into_a_ring_outside_since_the_look_stays_and_is_named(self):
        """The question had named how many there are."""
        later = []
        with self.meanwhile(lambda: later.append(
                self.recording(start=T0 + 300, where=self.ringed))):
            out = self.removed("--delete-data")
        self.assertEqual([self.segment.exists(), later[0].exists()], [False, True])
        self.assertIn(f"  {later[0].name} in {self.ringed} came after the plan was shown, and "
                      "stays. `jobos uninstall --delete-data` goes on with it.\n", out)

    def test_a_setting_that_names_the_records_or_a_file_of_the_persons_removes_neither(self):
        """The records as the recorder's status, and a file of the person's as its log."""
        for place in (self.logs, self.dirs.state, self.dirs.config):
            with self.subTest(place=place):
                self.server_is_here()
                mine = self.neighbor(place / "x", "my log.txt")
                records = self.dirs.data / "server.db"
                files.write_json(self.dirs.config / "recorder.json", {
                    "status_path": str(records), "log_path": str(mine)})
                before = records.read_bytes()
                self.beside.append(mine)
                self.removed()
                self.assertEqual(records.read_bytes(), before)
                self.removed("--delete-data")
                self.assertFalse(records.exists())
                mine.unlink()
                self.beside.pop()

    def test_a_path_that_is_not_whole_is_not_followed(self):
        """It is meant from the directory in which the recorder was started. Neither the directory
        in which this command was started nor the account's home is that one."""
        self.server_is_here()
        deletions.add(self.dirs, T0, T0 + 300, None)
        self.here = self.tmp / "here"
        places = (self.here, self.home / "recordings")
        for root in ("recordings", "."):
            for words in ((), ("--delete-data",)):
                with self.subTest(root=root, words=words):
                    for directory in (self.here, self.home):
                        for start in (T0, T0 + 900):
                            self.recording(start=start, where=directory / root)
                        self.neighbor(directory / root / "x", "status.json")
                    paths.prepare(self.dirs)
                    files.write_json(self.dirs.config / "recorder.json",
                                     {"root": root, "log_path": "what.log"})
                    self.neighbor(self.here / "x", "what.log")
                    before = listing(*places)
                    self.removed(*words)
                    self.assertEqual(listing(*places), before)


class Whole(Files):
    """All of JobOS's files at once, and what stays among them."""

    def everything(self):
        for directory, things in ((self.dirs.state, STATE), (self.dirs.data, DATA),
                                  (self.dirs.config, SETTINGS)):
            for name in things.values():
                self.there(directory, name)

    def files_of(self, directory):
        return {path.relative_to(directory).as_posix() for path in directory.rglob("*")
                if path.is_file() or path.is_symlink()}

    def test_what_a_pass_keeps_stays_also_when_everything_else_is_deleted(self):
        self.everything()
        notes = self.put(self.dirs.data / "passes" / "minutes" / "deep" / "notes.db", 40)
        self.beside.append(self.neighbor(self.dirs.data / "passes" / "x"))
        out = self.removed("--delete-data")
        self.assertEqual(notes.stat().st_size, 40)
        self.assertEqual(os.listdir(self.dirs.data), ["passes"])
        self.assertFalse(self.dirs.state.exists() or self.dirs.config.exists())
        self.assertIn("  What the passes of installed packages keep, ", out)
        self.assertIn(f"  The recordings and the records are removed from {self.dirs.data}, ", out)

    def test_a_persons_file_stays_wherever_it_is_and_so_does_its_directory(self):
        self.everything()
        mine = [self.neighbor(directory / name) for directory in (
            self.dirs.config, self.dirs.data, self.dirs.state) for name in ("x", "notes/deep/x")]
        mine += [self.neighbor(self.dirs.data / name / "x") for name in (
            "ring", "jobs", "jobs/acme", "jobs/acme/recordings/c_0123456789ab/20260314",
            "incoming/c_0123456789ab", "set-aside", "set-aside/20260313T080000-globex")]
        mine += [self.neighbor(self.dirs.state / name / "x") for name in (
            "reader", "transcribe", "deletions")]
        self.beside += mine
        (self.dirs.data / "empty of mine").mkdir()
        self.removed()
        self.assertEqual({path for name in DATA.values() if not (
            path := self.dirs.data / name).exists()}, set())
        self.removed("--delete-data")
        self.assertEqual({path for directory in (self.dirs.config, self.dirs.data, self.dirs.state)
                          for path in directory.rglob("*") if path.is_file()}, set(mine))
        self.assertTrue((self.dirs.data / "empty of mine").is_dir())

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_home_behind_a_link_is_cleared_and_named_as_it_is_written(self):
        """The temporary directory of a Mac is behind one, and so are some accounts' homes."""
        (self.tmp / "disk").mkdir()
        os.symlink(self.tmp / "disk", self.tmp / "link")
        with self.copy(self.tmp / "link" / "copy"):
            self.everything()
            notes = self.put(self.dirs.data / "passes" / "minutes" / "notes.db", 40)
            out = self.removed("--delete-data")
            self.assertTrue(notes.exists())
            self.assertEqual(os.listdir(self.dirs.data), ["passes"])
            self.assertEqual(os.listdir(self.dirs.data.parent), ["data"])
            self.assertIn(f"  The recordings and the records are removed from {self.dirs.data}, ",
                          out)
            self.assertNotIn(str(self.tmp / "disk"), out)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_link_to_what_a_pass_keeps_stays_a_link(self):
        self.everything()
        notes = self.put(self.tmp / "disk" / "minutes" / "notes.db", 40)
        os.symlink(self.tmp / "disk", self.dirs.data / "passes")
        out = self.removed()
        self.assertNotIn(f"`{uninstall._by_hand(self.dirs.data, whole=True)}`", out,
                         "which would take the link with it")
        self.removed("--delete-data")
        self.assertEqual(os.listdir(self.dirs.data), ["passes"])
        self.assertTrue(os.path.islink(self.dirs.data / "passes") and notes.exists())

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_of_logs_and_data_in_one_directory_under_two_names_the_logs_go(self):
        """One is a link to the other, and stays."""
        for name, other in (("data", "state"), ("state", "data")):
            with self.subTest(the_link=name), self.copy(self.tmp / f"{name} is a link"):
                self.everything()
                link, held = getattr(self.dirs, name), getattr(self.dirs, other)
                for path in list(link.iterdir()):
                    os.rename(path, held / path.name)
                link.rmdir()
                os.symlink(held, link)
                out = self.removed()
                self.assertEqual(self.files_of(held), set(DATA.values()))
                self.assertRegex(out, "  The recordings and the records, [0-9.]+ KB in ")
                self.removed("--delete-data")
                self.assertTrue(os.path.islink(link))
                self.assertFalse(held.exists())

    @placed_one_by_one
    def test_of_logs_and_data_in_one_directory_the_logs_go(self):
        """The variables that place the directories can name one for two of them."""
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": os.environ["XDG_DATA_HOME"]}):
            self.assertEqual(self.dirs.state, self.dirs.data)
            self.everything()
            notes = self.put(self.dirs.data / "passes" / "minutes" / "notes.db", 40)
            self.removed()
            self.assertEqual(self.files_of(self.dirs.data),
                             {*DATA.values(), "passes/minutes/notes.db"})
            self.removed("--delete-data")
            self.assertEqual(self.files_of(self.dirs.data), {"passes/minutes/notes.db"})
        self.assertTrue(notes.exists())

    @placed_one_by_one
    def test_of_three_directories_in_one_another_none_stays_empty(self):
        """The one that holds another goes after it, whichever they are."""
        for outer, inner in itertools.permutations(("config", "data", "state"), 2):
            with self.subTest(outer=outer, inner=inner), mock.patch.dict(os.environ, {
                    f"XDG_{name.upper()}_HOME": str(self.tmp / f"{outer} {inner}" / name)
                    for name in ("config", "data", "state")}):
                os.environ[f"XDG_{inner.upper()}_HOME"] = str(getattr(self.dirs, outer))
                self.everything()
                self.removed("--delete-data")
                self.assertEqual([name for name in ("config", "data", "state")
                                  if getattr(self.dirs, name).exists()], [])

    @placed_one_by_one
    def test_settings_in_the_directory_of_the_logs_stay_there(self):
        for places in ({"XDG_STATE_HOME": os.environ["XDG_CONFIG_HOME"]},
                       {"XDG_CONFIG_HOME": str(self.dirs.state)}):
            with self.subTest(places=places), mock.patch.dict(os.environ, places):
                settings = self.there(self.dirs.config, "owner-token")
                self.assertTrue(settings.is_relative_to(self.dirs.state))
                self.removed()
                self.assertTrue(settings.exists())
                self.removed("--delete-data")
                self.assertFalse(settings.exists())

    def test_the_directory_that_was_named_for_jobos_stays_when_it_is_empty(self):
        with self.copy(self.tmp / "copy"):
            self.everything()
            self.removed("--delete-data")
        self.assertEqual(os.listdir(self.tmp / "copy"), [])

    def test_the_one_that_is_made_around_the_three_goes_once_it_is_empty(self):
        """As on a Mac, where nobody has named it. The account is one of its own, because in that of
        the test files of a person lie beside the three (`setUp`)."""
        for left in (True, False):
            with self.subTest(left=left):
                dirs = paths.dirs({}, platform="darwin", home=self.tmp / "account of a Mac")
                self.put(dirs.state / "server.log")
                mine = self.neighbor(dirs.state)
                if not left:
                    mine.unlink()
                uninstall._remove_files(uninstall.look(dirs), False, uninstall.Report())
                self.assertEqual(dirs.state.parent.exists(), left)
                self.assertTrue(dirs.state.parent.parent.exists())

    @placed_one_by_one
    def test_a_directory_that_the_variables_name_stays_when_it_is_empty(self):
        """There the three are one, and what is above it was there before."""
        above = self.tmp / "above"
        with mock.patch.dict(os.environ, {f"XDG_{name}_HOME": str(above) for name in (
                "CONFIG", "DATA", "STATE")}):
            self.put(self.dirs.state / "server.log")
            self.removed()
        self.assertEqual(os.listdir(above), [])

    def test_on_a_computer_that_has_delivered_everything_no_empty_directory_stays(self):
        with self.copy(self.tmp / "copy"):
            self.paired()
            self.bookkeeping()
            with mock.patch.object(api.Api, "leave", return_value=api.TOLD):
                out = self.removed()
        self.assertEqual(os.listdir(self.tmp / "copy"), [])
        self.assertNotIn("Kept:", out)

    def test_a_ring_among_the_logs_loses_nothing(self):
        """What is beside its recordings has no name of JobOS's there: only the setting tells."""
        files.write_json(self.dirs.config / "recorder.json",
                         {"root": str(self.dirs.state / "deep" / "ring")})
        segment = self.recording()
        beside = [*self.bookkeeping(), self.put(self.dirs.state / "deep" / "other")]
        log = self.put(self.dirs.state / "recorder.log")
        out = self.removed()
        self.assertFalse(log.exists())
        self.assertEqual(out.count("ecorder's recordings, 2.0 KB in "), 2, "plan and summary")
        self.assertNotIn("ecordings among the logs", out, "which names them a second time")
        self.assertEqual({path for path in self.dirs.state.rglob("*") if path.is_file()},
                         {segment, *beside})
        self.assertEqual(segment.stat().st_size, 2000)
        self.removed("--delete-data")
        self.assertEqual({path for path in self.dirs.state.rglob("*") if path.is_file()},
                         set(beside))

    def test_recordings_of_a_ring_that_the_settings_name_no_longer_do_not_go_with_the_logs(self):
        """The setting put the ring among the logs once and was changed later."""
        self.everything()
        old = self.dirs.state / "old ring"
        segments = {self.recording(where=old), self.recording("a", where=old)}
        out = self.removed()
        self.assertEqual({path for path in self.dirs.state.rglob("*") if path.is_file()},
                         segments)
        for said in ("  recordings among the logs, 4.0 KB in ", "  Recordings among the logs, "):
            self.assertIn(said, out)
        shutil.rmtree(self.dirs.data)
        shutil.rmtree(self.dirs.config)
        self.assertEqual(uninstall.look(self.dirs).data, ("the recordings",))
        self.removed("--delete-data")
        self.assertEqual(os.listdir(old), [], "JobOS did not make it")

    def test_the_log_of_the_windows_stays_and_goes_with_the_recordings(self):
        """It says what the person did, and waits for the server among the working files."""
        self.everything()
        log = self.put(self.dirs.state / "front" / "w-20260314T101500.jsonl", 3000)
        working = self.put(self.dirs.state / "front" / "now.json")
        out = self.removed()
        self.assertEqual((log.exists(), working.exists()), (True, False))
        self.assertIn(f"  the log of the windows that were in front, 3.0 KB in {log.parent}\n", out)
        self.assertNotIn("ecordings among the logs", out)
        self.assertIn("w-20260314T101500.jsonl", uninstall.EXAMPLES)
        self.removed("--delete-data")
        self.assertFalse(log.parent.exists())

    def test_a_log_of_the_windows_in_another_place_is_named_once(self):
        """The settings of the recorder have it there. A day has a hundred files."""
        states = self.tmp / "states"
        for minute in range(3):
            self.put(states / "front" / f"w-20260314T10150{minute}.jsonl")
        self.assertEqual(uninstall._moved_files({"state_dir": str(states)}, self.dirs), [
            "The recorder's settings name places outside JobOS's directories. What it wrote there "
            "stays, because a file of yours can have the name: "
            f"{states / 'front' / 'w-*.jsonl'}."])

    def test_the_home_of_the_account_stays_also_where_it_is_one_of_the_directories(self):
        """An account whose home is a directory `jobos`, beside which a variable places JobOS's
        files. It stays when nothing else is in it, too."""
        for name in ("state", "data"):
            with self.subTest(name), self.copy(self.tmp / f"copy {name}"):
                home = getattr(self.dirs, name)
                log = self.put(self.dirs.state / "server.log")
                records = self.put(self.dirs.data / "server.db")
                with mock.patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home)}):
                    self.removed("--delete-data")
                self.assertFalse(log.exists() or records.exists())
                self.assertEqual([path.name for path in home.parent.iterdir()], [name])

    NOT = "What a link leads to is not removed, because other things of yours can be there."

    def no_line_names(self, directory, out):
        """No command among what was printed has this directory in it."""
        self.assertEqual([line for line in re.findall("`([^`]*)`", out) if str(directory) in line],
                         [])

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_link_stays_with_the_directory_that_holds_it(self):
        """To a directory in the place of one of JobOS's, to one of JobOS's directories, to a file,
        and to nothing."""
        self.everything()
        disk = self.tmp.resolve() / "disk"
        os.rename(self.dirs.data / "jobs", disk)
        links = {self.dirs.data / "jobs": disk, self.dirs.data / "jobs2": self.tmp / "nowhere",
                 self.dirs.state / "archive": self.dirs.data / "ring",
                 self.dirs.state / "reader" / "x": disk,
                 self.dirs.config / "mine": self.dirs.config / "owner-token"}
        for link, target in links.items():
            os.symlink(target, link)
        before = listing(disk)
        for words in ((), ("--delete-data",)):
            out = self.removed(*words)
            self.assertEqual({link: os.readlink(link) for link in links},
                             {link: str(target) for link, target in links.items()})
            self.assertEqual(listing(disk), before)
            self.no_line_names(disk, out)
        self.assertEqual({path for directory in (self.dirs.config, self.dirs.data, self.dirs.state)
                          for path in directory.rglob("*") if not path.is_dir()
                          or path.is_symlink()}, set(links))

    def on_another_disk(self):
        """The archive is on another disk, with something of the person's beside it, and a pass
        keeps something here. Returns the directory there."""
        self.everything()
        self.put(self.dirs.data / "passes" / "minutes" / "notes.db")
        disk = self.tmp.resolve() / "disk"
        os.rename(self.dirs.data / "jobs", disk)
        self.beside.append(self.neighbor(disk / "x"))
        return disk

    @unittest.skipUnless(os.name == "nt", "Windows alone has junctions")
    def test_a_junction_is_a_link(self):
        import _winapi
        disk = self.on_another_disk()
        _winapi.CreateJunction(str(disk), str(self.dirs.data / "jobs"))
        before = listing(disk)
        out = self.removed("--delete-data")
        self.assertEqual(listing(disk), before)
        self.assertEqual(sorted(os.listdir(self.dirs.data)), ["jobs", "passes"])
        self.no_line_names(disk, out)

    @unittest.skipUnless(os.name == "posix", "a link stands in for the junction")
    def test_what_the_system_marks_as_a_junction_is_a_link(self):
        """To Python a junction is a directory. The mark that Windows gives it tells."""
        disk, looks = self.on_another_disk(), os.lstat
        os.symlink(disk, self.dirs.data / "jobs")
        before = listing(disk)

        def as_windows_does(path, **more):
            found = looks(path, **more)
            if not stat.S_ISLNK(found.st_mode):
                return found
            return SimpleNamespace(st_mode=stat.S_IFDIR | 0o700, st_size=0, st_uid=found.st_uid,
                                   st_dev=found.st_dev, st_ino=found.st_ino,
                                   st_reparse_tag=0xA0000003)

        with mock.patch.object(os, "lstat", as_windows_does):
            self.assertFalse(own_files.of_this_account(self.dirs.data / "jobs", stat.S_ISDIR))
            self.uninstall("--yes", "--delete-data")
        self.assertEqual(listing(disk), before)
        self.assertEqual(sorted(os.listdir(self.dirs.data)), ["jobs", "passes"])

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_directory_that_is_a_link_itself_stays_with_what_is_behind_it(self):
        self.everything()
        self.put(self.dirs.data / "passes" / "minutes" / "notes.db", 40)
        moved = {}
        for name in ("config", "data", "state"):
            where = getattr(self.dirs, name)
            moved[name] = self.tmp.resolve() / f"disk-{name}"
            os.rename(where, moved[name])
            os.symlink(moved[name], where)
        before = listing(*moved.values())
        for name, where in moved.items():
            self.assertIn(f"{getattr(self.dirs, name)} is a link to {where}. {self.NOT}",
                          uninstall.look(self.dirs).notes)
        for words in ((), ("--delete-data",)):
            out = self.removed(*words)
            self.assertEqual(listing(*moved.values()), before)
            for name, where in moved.items():
                self.assertTrue(os.path.islink(getattr(self.dirs, name)))
                self.no_line_names(where, out)
            self.assertNotIn("Deleted with them", out)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_link_is_not_removed_as_an_empty_directory(self):
        """What removes an empty directory on Windows removes a link to a full one as well."""
        self.everything()
        links = (self.dirs.data / "ring", self.dirs.data, self.dirs.config)
        for number, link in enumerate(links):
            os.rename(link, self.tmp / f"disk-{number}")
            os.symlink(self.tmp / f"disk-{number}", link)
        removes = os.rmdir

        def as_windows_does(path, **more):
            (os.unlink if os.path.islink(path) else removes)(path, **more)

        with mock.patch.object(os, "rmdir", as_windows_does):
            self.removed()
        self.assertEqual([link for link in links if not os.path.islink(link)], [])
        self.assertTrue((self.dirs.data / "ring" / "v-20260314T101500.mkv").exists())

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "needs a directory that is shut")
    def test_what_the_system_refuses_is_named_and_the_rest_goes(self):
        self.everything()
        shut = self.dirs.state / "transcribe" / "acme-20260314T1015-0123"
        shut.chmod(0o500)
        self.addCleanup(lambda: shut.exists() and shut.chmod(0o700))
        out = self.removed("--delete-data")
        self.assertEqual([path for path in self.dirs.state.rglob("*") if path.is_file()],
                         [shut / "far.wav"])
        self.assertIn(f"  {shut / 'far.wav'} stays, because the system does not let it be removed "
                      "from its directory: Permission denied. Once that is put right, `jobos "
                      "uninstall --delete-data` goes on with it.\n", out)
        self.assertFalse(self.dirs.data.exists() or self.dirs.config.exists())

    def test_a_file_by_name_that_the_system_refuses_is_named_and_the_others_go(self):
        found = self.bookkeeping()
        remove = files.remove

        def refuses(path):
            if Path(path).name == "tracks.json":
                raise PermissionError(13, "Permission denied", str(path))
            return remove(path)

        with mock.patch.object(files, "remove", refuses):
            out = self.removed()
        self.assertEqual([path.exists() for path in found], [False, True, False])
        self.assertIn(f"  {found[1]} stays, because the system does not let it be removed from its "
                      "directory: Permission denied. Once that is put right, `jobos uninstall` "
                      "goes on with it.\n", out)
        self.assertNotIn("came after the plan was shown", out)

    def test_of_many_files_that_the_system_refuses_the_first_are_named_and_the_rest_counted(self):
        self.server_is_here()
        names = [f"acme-20260314T1015{number:02}.jpg" for number in range(uninstall.NAMED + 3)]
        for name in names:
            self.put(self.dirs.state / name)
        remove = files.remove

        def refuses(path):
            if str(path).endswith(".jpg"):
                raise OSError(errno.EIO, "Input/output error", str(path))
            return remove(path)

        with mock.patch.object(files, "remove", refuses):
            out = self.removed()
        self.assertEqual([name for name in names if f"{name} cannot be used" in out],
                         names[:uninstall.NAMED])
        self.assertIn("  3 more files were refused as well. `jobos uninstall` names them once "
                      "these are put right.\n", out)
        self.assertIn(f"  The logs and working files: 1 of {len(names) + 1} are removed from "
                      f"{self.dirs.state}, 700 bytes.\n", out)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_deletion_does_not_go_on_through_a_link_in_the_place_of_its_notes(self):
        paths.prepare(self.dirs)
        kept = self.recording()
        deletions.add(self.dirs, T0, T0 + 300, None)
        notes, away = deletions.deletions_file(self.dirs), self.tmp / "elsewhere.json"
        notes.rename(away)
        os.symlink(away, notes)
        before = listing(self.tmp / "elsewhere.json", self.dirs.data)
        self.assertEqual(uninstall.look(self.dirs).data, ("the recordings",))
        out = self.removed()
        self.assertEqual((kept.exists(), os.readlink(notes)), (True, str(away)))
        self.assertEqual(listing(self.tmp / "elsewhere.json", self.dirs.data), before)
        self.assertIn(f"No deletion goes on, because {notes} is a link. What is still here of the "
                      "recordings that one was for stays with the others.\n", out)
        self.assertNotIn("which you have had deleted", out)


class Unplanned(Files):
    """Computers on which a removal by directories took what nobody was asked about."""

    def held(self, *kept):
        """What is at these places: each file with its contents, each directory and link."""
        return {path: known[0::3] for path, known in listing(*map(str, kept)).items()}

    def test_a_personal_file_as_the_log_and_the_records_as_the_status(self):
        self.server_is_here()
        mine = self.neighbor(self.home / "Documents" / "x", "diary.txt")
        files.write_json(self.dirs.config / "recorder.json", {
            "log_path": str(mine), "status_path": str(self.dirs.data / "server.db")})
        before = self.held(mine.parent, self.dirs.data)
        self.uninstall(answers=["y", "n"])
        self.assertEqual(self.held(mine.parent, self.dirs.data), before)

    def test_a_ring_without_a_whole_path_and_a_deletion_that_was_not_finished(self):
        """The same names are in the directory in which the command is started and in the
        account's home."""
        paths.prepare(self.dirs)
        self.here = self.tmp / "work"
        for directory in (self.here, self.home):
            for start in (T0, T0 + 300):
                self.recording(start=start, where=directory / "recordings")
        deletions.add(self.dirs, T0, T0 + 300, None)
        files.write_json(self.dirs.config / "recorder.json", {"root": "recordings"})
        before = self.held(self.here, self.home / "recordings")
        self.uninstall(answers=["y", "n"])
        self.assertEqual(self.held(self.here, self.home / "recordings"), before)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_deletion_that_was_not_finished_does_not_go_on_behind_a_link(self):
        """The ring is a link to a directory that is on another disk."""
        paths.prepare(self.dirs)
        disk = self.tmp / "disk"
        for start in (T0, T0 + 300):
            self.recording(start=start, where=disk)
        os.symlink(disk, self.dirs.data / "ring")
        deletions.add(self.dirs, T0, T0 + 300, None)
        before = self.held(disk)
        self.uninstall(answers=["y", "n"])
        self.assertEqual(self.held(disk), before)

    STAYS = (r"What is still here of the recordings from .+, which you had had deleted, stays, "
             r"because %s\.")

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "needs a directory that is shut")
    def test_a_deletion_does_not_go_on_where_the_state_directory_takes_no_file(self):
        """Nobody could note there what has gone, or that one up to the present ends. One that a
        server refused long ago is told of as well where its recording is here again."""
        long_ago = {"here": False, "request": deletions.CLOSED, "reason": "too_old",
                    "closed": int(time.time()) - deletions.SAID_SECONDS}
        for number, (last, noted) in enumerate(((T0 + 300, {}), (None, {}),
                                                (T0 + 300, long_ago))):
            with self.subTest(last, **noted), self.copy(self.tmp / f"copy {number}"):
                paths.prepare(self.dirs)
                recorded, state = self.recording(), self.dirs.state
                deletions.note(self.dirs, deletions.add(self.dirs, T0, last, None), **noted)
                before = deletions.deletions_file(self.dirs).read_bytes()
                state.chmod(0o500)
                self.addCleanup(state.chmod, 0o700)
                _, out, _ = self.uninstall("--yes")
                plan, _, summary = out.partition("Removing the files.")
                why = f"no file can be made in {state}"
                self.assertIn(f"No deletion goes on, because {why}. What is still here of the "
                              "recordings that one was for stays with the others.\n", plan)
                self.assertNotIn("which you have had deleted", plan)
                self.assertRegex(summary, self.STAYS % re.escape(why))
                self.assertNotIn("could not go on", summary)
                self.assertTrue(recorded.exists())
                self.assertEqual(deletions.deletions_file(self.dirs).read_bytes(), before)

    def test_a_deletion_does_not_go_on_where_its_list_cannot_be_locked(self):
        """No look tells that a disk locks no file. The recordings stay with the list."""
        for last in (T0 + 300, None):
            with self.subTest(last), self.copy(self.tmp / f"up to {last}"):
                paths.prepare(self.dirs)
                recorded, listed = self.recording(), deletions.deletions_file(self.dirs)
                deletions.add(self.dirs, T0, last, None)
                before = listed.read_bytes()
                with mock.patch.object(supervisor, "_lock", side_effect=OSError(
                        errno.ENOLCK, "No locks available")):
                    status, out, _ = self.uninstall("--yes")
                self.assertRegex(out, self.STAYS % re.escape(
                    f"{listed} cannot be used: No locks available"))
                self.assertIn("The list of what you asked to be deleted, which keeps a JobOS", out)
                self.assertNotIn("could not go on", out)
                self.assertEqual((status, recorded.exists()), (0, True))
                self.assertEqual(listed.read_bytes(), before)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_what_was_set_aside_behind_a_link_while_the_ring_is_elsewhere(self):
        """The link is the directory of the data, or that of what was set aside."""
        for number, name in enumerate(("", "set-aside")):
            with self.subTest(name), self.copy(self.tmp / f"copy {number}"):
                paths.prepare(self.dirs)
                films, disk = self.tmp / f"films {number}", self.tmp / f"disk {number}"
                files.write_json(self.dirs.config / "recorder.json", {"root": str(films)})
                for where in (films, client_run.set_aside_dir(self.dirs) / "20260313T080000-x"):
                    self.recording(where=where)
                (self.dirs.data / name).rename(disk)
                os.symlink(disk, self.dirs.data / name)
                deletions.add(self.dirs, T0, T0 + 300, None)
                before = self.held(films, disk)
                for answers in (["y", "n"], ["y", "y"]):
                    self.uninstall(answers=answers)
                    self.assertEqual(self.held(films, disk), before)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_ring_below_a_link_among_the_logs(self):
        """The plan says of the link that what it leads to is not removed, and names that by its
        real place: a link is on the way there too, as on the way to a Mac's temporary directory."""
        (self.tmp / "disk").mkdir()
        os.symlink(self.tmp / "disk", self.tmp / "way")
        films = self.tmp / "way" / "films"
        for answers in (["y", "n"], ["y", "y"]):
            with self.subTest(answers), self.copy(self.tmp / f"copy {answers[1]}"):
                paths.prepare(self.dirs)
                self.recording(where=films / "ring")
                deep = self.dirs.state / "deep"
                os.symlink(films, deep)
                files.write_json(self.dirs.config / "recorder.json", {"root": str(deep / "ring")})
                deletions.add(self.dirs, T0, T0 + 300, None)
                before = self.held(films)
                _, out, _ = self.uninstall(answers=answers)
                self.assertEqual(self.held(films), before)
                self.assertIn(f"{deep} is a link to {os.path.realpath(films)}. "
                              f"{uninstall.NOT_FOLLOWED}\n", out)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_ring_that_is_a_link_to_files_of_the_persons(self):
        self.paired()
        films = self.tmp / "films"
        for name in ("status.json", "tracks.json", "summer.mkv"):
            self.put(films / name)
        self.recording(where=films)
        (self.dirs.data / "ring").rmdir()
        os.symlink(films, self.dirs.data / "ring")
        before = self.held(films)
        with mock.patch.object(api.Api, "leave", return_value=api.TOLD):
            self.uninstall(answers=["y", "n"])
        self.assertEqual(self.held(films), before)
        self.assertEqual(os.readlink(self.dirs.data / "ring"), str(films))

    @placed_one_by_one
    def test_the_logs_in_a_directory_in_which_a_pass_keeps_its_files(self):
        minutes = self.dirs.data / "passes" / "minutes"
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(minutes / "deep")}):
            self.server_is_here()
            theirs = [self.put(path) for path in (
                minutes / "notes.db", minutes / "deep" / "notes.txt",
                self.dirs.state / "notes.txt", self.dirs.state / "screen-text" / "words.json")]
            before = self.held(minutes.parent)
            self.uninstall("--yes", "--delete-data")
            log = str(self.dirs.state / "server.log")
            self.assertEqual(self.held(minutes.parent), {
                path: known for path, known in before.items() if path != log})
            self.assertTrue(all(path.exists() for path in theirs))
            self.assertFalse((self.dirs.data / "server.db").exists())


class Since(Files):
    """What changes between the plan and the removal."""

    def setUp(self):
        super().setUp()
        self.server_is_here()

    def test_a_file_of_the_persons_that_came_stays(self):
        mine = []
        with self.meanwhile(lambda: mine.extend(self.neighbor(directory / "x") for directory in (
                self.dirs.config, self.dirs.data / "ring", self.dirs.state))):
            self.removed("--delete-data")
        self.whole(*mine)

    def test_what_jobos_wrote_until_its_roles_had_ended_goes_with_its_kind(self):
        """The recorder closes a file that it had begun, and delivers it to a server on the same
        computer. The person has said yes to the recordings and to the logs."""
        with self.meanwhile(lambda: (self.recording(start=T0 + 300),
                                     self.put(self.dirs.state / "recorder.log"))):
            out = self.removed("--delete-data")
        self.assertFalse(self.dirs.data.exists() or self.dirs.state.exists())
        self.assertNotIn("Could not be removed", out)

    def test_what_the_last_pass_sets_aside_goes_with_the_rest_on_a_yes(self):
        """An earlier pairing has left a recording in the ring. The question had it in the ring,
        also where that is outside JobOS's directories."""
        for name in ("ring", "films"):
            with self.subTest(name), self.copy(self.tmp / f"with {name}"), mock.patch.multiple(
                    api.Api, leave=mock.Mock(return_value=api.TOLD),
                    status=mock.Mock(return_value={"time": 0}),
                    upload_stands=mock.Mock(return_value={"complete": True})):
                paths.prepare(self.dirs)
                if name == "films":
                    files.write_json(self.dirs.config / "recorder.json",
                                     {"root": str(self.tmp / name)})
                self.paired()
                place = pairing.ring_dir(self.dirs)
                for start in (T0 - 2 * 86400, T0):
                    self.recording(start=start)
                status, out, _ = self.uninstall("--yes", "--delete-data")
                self.assertEqual((ring.list_segments(place), self.dirs.data.exists()), ([], False))
                self.assertNotIn("Could not be removed", out)
                self.assertIn("  Deleted with them: 1 recording of an earlier pairing that no "
                              "server has, 2.0 KB.\n", out)
                self.assertIn(f"  The recordings are removed from {self.dirs.data}, 4.0 KB in 2 "
                              "files.\n" if name == "ring" else
                              f"  The recorder's recordings are removed from {place}, 2.0 KB in 1 "
                              "file.\n", out)

    def test_only_what_is_in_the_place_for_it_counts_as_set_aside(self):
        """Another file with the name of a recording outside came into JobOS's directories, where
        the plan had seen none."""
        shutil.rmtree(self.dirs.data)
        files.write_json(self.dirs.config / "recorder.json", {"root": str(self.tmp / "films")})
        made, came = self.recording(), []
        with self.meanwhile(lambda: came.append(self.recording(where=self.dirs.data / "ring"))):
            status, out, _ = self.uninstall("--yes", "--delete-data")
        self.assertEqual((status, made.exists(), came[0].exists()), (1, False, True), out)
        self.assertIn(f"  {came[0].name} in {came[0].parent} came after the plan was shown, and "
                      "stays. `jobos uninstall --delete-data` goes on with it.\n", out)

    def test_of_a_kind_that_the_question_did_not_name_nothing_goes(self):
        shutil.rmtree(self.dirs.data)
        came = []
        with self.meanwhile(lambda: came.append(self.recording())):
            status, out, _ = self.uninstall(answers=["y", "y"])
        self.assertEqual(self.asked[1:], ["Delete the settings as well? It cannot be undone. "
                                          "[y/N] "])
        self.assertTrue(came[0].exists())
        self.assertFalse(self.dirs.config.exists() or self.dirs.state.exists())
        self.assertIn(f"  {came[0].name} in {came[0].parent} came after the plan was shown, and "
                      "stays. `jobos uninstall` goes on with it.\n"
                      "  The tool stays, so that `jobos uninstall` can go on ", out)
        self.assertEqual(status, 1)

    def test_a_directory_that_the_plan_left_to_the_person_is_left(self):
        """One that another program fills holds a recording, so nothing tells whose the rest is. It
        would count as JobOS's again once the recording is gone: with a yes to all, or by the
        person's own hand while the question waits."""
        place = self.dirs.state / "screen-text"
        for words, change in ((("--delete-data",), lambda: None),
                              ((), lambda: self.recorded.unlink())):
            with self.subTest(words):
                self.put(self.dirs.state / "server.log")
                self.recorded = self.recording(where=place)
                self.beside = [self.neighbor(self.recorded, name) for name in ("1.jpg", "a/2.jpg")]
                self.assertEqual([f"{one}." for one in uninstall.look(self.dirs).others],
                                 [*self.near, f"screen-text in {self.dirs.state}."])
                with self.meanwhile(change):
                    out = self.removed(*words)
                self.assertFalse(self.recorded.exists())
                self.assertNotIn("came after the plan was shown", out)
                self.assertIn(f"screen-text in {self.dirs.state}.",
                              self.group(out, "Not JobOS's, and left:"))

    def test_a_file_that_is_another_thing_now_stays(self):
        """In its place is a directory with a file in it, or a pipe."""
        log, records = self.dirs.state / "server.log", self.dirs.data / "server.db"

        def change():
            for path in (log, records):
                path.unlink()
            self.neighbor(log / "x")
            if hasattr(os, "mkfifo"):
                os.mkfifo(records)
            else:
                records.mkdir()

        with self.meanwhile(change):
            self.removed("--delete-data")
        self.whole(log / "mine.txt")
        self.assertTrue(records.exists())

    def test_a_file_that_becomes_another_thing_after_the_last_look_stays(self):
        takes, log = uninstall._take, self.dirs.state / "server.log"

        def change(one):
            if one.path == str(log):
                log.unlink()
                log.mkdir()
            return takes(one)

        with mock.patch.object(uninstall, "_take", change):
            out = self.removed()
        self.assertTrue(log.is_dir())
        self.assertIn(f"  {log} is no longer what the plan was made from, and stays.\n", out)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_nothing_goes_behind_a_link_that_came(self):
        """In the place of a directory on the way to a recording, and after the last look."""
        disk, looks, takes = self.tmp / "disk", [], uninstall._take

        def change(one):
            if not looks:
                looks.append(one)
                os.rename(self.dirs.data / "jobs", disk)
                os.symlink(disk, self.dirs.data / "jobs")
            return takes(one)

        with mock.patch.object(uninstall, "_take", change):
            out = self.removed("--delete-data")
        [there] = [path for path in disk.rglob("*") if path.is_file()]
        self.assertEqual(there.name, "v-20260314T101500.mkv")
        self.assertTrue(os.path.islink(self.dirs.data / "jobs"))
        path = self.dirs.data / "jobs" / there.relative_to(disk)
        self.assertIn(f"  {path} is no longer what the plan was made from, and stays.\n", out)

    def test_a_file_that_went_by_itself_is_no_failure(self):
        """Before the last look, or after it."""
        with self.meanwhile((self.dirs.data / "server.db").unlink):
            out = self.removed("--delete-data")
        self.assertFalse(self.dirs.data.exists())
        self.assertNotIn("Could not be removed", out)
        log, takes = self.put(self.dirs.state / "server.log"), uninstall._take

        def went(one):
            log.unlink()
            return takes(one)

        with mock.patch.object(uninstall, "_take", went):
            out = self.removed()
        self.assertFalse(self.dirs.state.exists())
        self.assertNotIn("Could not be removed", out)


class Data(Files):
    """What becomes of what the person can want to keep."""

    @unittest.skipUnless(os.name == "posix", "Windows gets no line that removes a directory")
    def test_what_is_kept_is_named_with_the_line_that_deletes_it(self):
        self.server_is_here()
        out = self.removed()
        config, data = self.dirs.config, self.dirs.data
        self.assertRegex(re.sub(r"[\d.]+ (?:KB|bytes)", "SIZE", out), re.escape(
            f"Kept:\n  The recordings and the records, SIZE in {data}. "
            f"`{uninstall._by_hand(data, whole=True)}` deletes that.\n"
            f"  The settings, SIZE in {config}. "
            f"`{uninstall._by_hand(config, whole=True)}` deletes that.\n"))
        self.assertIn(f"  The logs and working files are removed from {self.dirs.state}, 700 "
                      "bytes in 1 file.\n", out)

    def after(self, out, begins):
        """What the summary says of something that is kept after its size and its place."""
        [said] = [row for row in out.splitlines() if row.startswith(f"  {begins}")]
        return said.partition(". ")[2]

    def line(self, out, begins):
        """Run the line by hand that the summary gives for what is kept, by the beginning of its
        sentence, in a shell of the account."""
        [line] = re.findall("^`(rm -r [^`]*)` deletes that.$", self.after(out, begins))
        subprocess.run(line, shell=True, check=True, env={"PATH": "/usr/bin:/bin"})

    SEGMENTS = "the files with names like `v-20260314T101500.mkv`"

    @unittest.skipUnless(os.name == "posix", "runs a shell")
    def test_what_a_pass_keeps_has_a_line_and_the_data_around_it_the_names(self):
        self.server_is_here()
        notes = self.put(self.dirs.data / "passes" / "minutes" / "notes.db", 40)
        (notes.parent / "empty").mkdir()
        out = self.removed()
        self.assertEqual(self.after(out, "The recordings and the records, "),
                         f"They are `server.db` and {self.SEGMENTS}.")
        before = [path for path in self.dirs.data.rglob("*") if path.is_file() and path != notes]
        self.line(out, "What the passes of installed packages keep, ")
        self.assertEqual([path for path in self.dirs.data.rglob("*") if path.is_file()], before)
        self.assertFalse((self.dirs.data / "passes").exists())

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_with_a_link_among_what_a_pass_keeps_no_line_is_given(self):
        notes = self.put(self.dirs.data / "passes" / "minutes" / "notes.db", 40)
        os.symlink(self.tmp, notes.parent / "x")
        self.assertIn("  What the passes of installed packages keep, 40 bytes in "
                      f"{self.dirs.data / 'passes'}.\n", self.removed())

    def test_recordings_beside_the_settings_are_told_by_their_names_and_so_are_the_settings(self):
        """The recorder's settings can have the ring there. Its directory is not one that JobOS
        gives a name, and is named as such, so no line removes it either."""
        ring_dir = self.dirs.config / "deep"
        self.server_is_here()
        files.write_json(self.dirs.config / "recorder.json", {"root": str(ring_dir)})
        self.recording()
        out = self.removed()
        self.assertEqual(self.after(out, "The settings, "),
                         "They are `owner-token`, `recorder.json` and `server.json`.")
        self.assertEqual(self.after(out, "The recorder's recordings, "),
                         f"They are {self.SEGMENTS}.")
        self.assertIn(f"  deep in {self.dirs.config}.\n", out)

    def test_beside_something_of_the_persons_no_line_is_given(self):
        """A file at the top, one in a directory of JobOS's, a directory with nothing in it, and a
        link. The settings, beside which nothing is, have their line."""
        changes = [lambda: self.neighbor(self.dirs.data / "x"),
                   lambda: self.neighbor(self.dirs.data / "jobs" / "acme" / "recordings" / "x"),
                   lambda: (self.dirs.data / "x").mkdir()]
        if os.name == "posix":
            changes.append(lambda: os.symlink(self.tmp, self.dirs.data / "jobs" / "x"))
        for number, change in enumerate(changes):
            with self.subTest(number), self.copy(self.tmp / f"copy {number}"):
                self.server_is_here()
                change()
                out = self.removed()
                self.assertEqual(self.after(out, "The recordings and the records, "),
                                 f"They are `server.db` and {self.SEGMENTS}.")
                line = uninstall._by_hand(self.dirs.config, whole=True)
                self.assertEqual(self.after(out, "The settings, "), f"`{line}` deletes that." if
                                 line else "They are `owner-token` and `server.json`.")

    @placed_one_by_one
    def test_no_line_names_a_directory_with_another_of_the_three_or_with_the_home(self):
        """Also where nothing of the other is in it: the other leads to it, or it is the home."""
        records = "It is `server.db`."
        self.put(self.dirs.data / "server.db")
        with mock.patch.dict(os.environ, {"HOME": str(self.dirs.data),
                                          "USERPROFILE": str(self.dirs.data)}):
            self.assertEqual(self.after(self.removed(), "The records, "), records)
        if os.name == "posix":
            for name in ("config", "state"):
                self.assertFalse(getattr(self.dirs, name).exists())
                os.symlink(self.dirs.data, getattr(self.dirs, name))
                self.assertEqual(self.after(self.removed(), "The records, "), records)
                getattr(self.dirs, name).unlink()
            self.line(self.removed(), "The records, ")
            self.assertFalse(self.dirs.data.exists())

    @placed_one_by_one
    def test_no_line_names_a_directory_among_what_a_pass_keeps(self):
        with mock.patch.dict(os.environ, {
                "XDG_STATE_HOME": str(self.dirs.data / "passes" / "minutes")}):
            self.recording(where=self.dirs.state)
            self.put(self.dirs.data / "passes" / "minutes" / "notes.db")
            out = self.removed()
            self.assertEqual(self.after(out, "Recordings among the logs, "),
                             f"They are {self.SEGMENTS}.")
            self.assertNotIn("deletes that", out)

    @placed_one_by_one
    def test_no_line_names_a_directory_in_which_other_programs_keep_theirs_too(self):
        """The directory in which each program of the account has its settings, or its state, is
        among what a pass keeps. JobOS has nothing of its own there, or not any more. With a home
        that was named, systemd still has there what starts at login."""
        keeps = "What the passes of installed packages keep, "
        for variable, named in (("XDG_CONFIG_HOME", False), ("XDG_STATE_HOME", False),
                                ("XDG_CONFIG_HOME", True)):
            with (self.subTest(variable, named=named),
                  self.copy(self.tmp / "named") if named else contextlib.nullcontext()):
                there = self.dirs.data / "passes" / "minutes"
                self.put(there / "notes.db")
                self.put(there / "editor" / "settings.ini")
                with mock.patch.dict(os.environ, {variable: str(there)}):
                    self.assertEqual(self.after(self.removed(), keeps), "")
                self.line(self.removed(), keeps)
                self.assertFalse(there.exists())

    def test_the_records_are_named_each_and_a_name_beside_them_is_not_among_them(self):
        beside = self.neighbor(self.dirs.data / "x", "server.db.old")
        for name in ("server.db", "server.db.before-0.0.1"):
            self.put(self.dirs.data / name)
        out = self.removed()
        self.assertEqual(self.after(out, "The records, "),
                         "They are `server.db` and `server.db.before-0.0.1`.")
        self.assertIn(f"  server.db.old in {self.dirs.data}.\n", out)
        self.whole(beside)

    def test_each_form_of_a_recording_and_of_a_transcript_is_named(self):
        beside = self.neighbor(self.dirs.data / "x")
        archive = self.dirs.data / "jobs" / "acme"
        meeting = archive / "meetings" / "20260314T1015-0123.json"
        for path, said in (
                (archive / "recordings" / "c_0123456789ab" / "20260314" / "v-20260314T101500.mkv",
                 "They are the files with names like `v-20260314T101500.mkv`."),
                (self.dirs.data / "incoming" / "c_0123456789ab"
                 / "v-20260314T101500.mkv.0123456789abcdef.part",
                 "They are the files with names like "
                 "`v-20260314T101500.mkv.0123456789abcdef.part`."),
                (meeting, "They are the files with names like `20260314T1015-0123.json`."),
                (meeting.with_suffix(".txt"),
                 "They are the files with names like `20260314T1015-0123.txt`."),
                (meeting.with_name(f"{meeting.name}.ab_9xy01.tmp"),
                 "They are the files with names like `20260314T1015-0123.txt.ab12cd34.tmp`."),
                (archive / "downloads" / "12-3.mp4",
                 "They are the files with names like `3-1.mp4`."),
                (self.dirs.data / "server.db-wal", "It is `server.db-wal`."),
                (self.dirs.data / "server.db.before-0.0.1.tmp",
                 "It is `server.db.before-0.0.1.tmp`.")):
            with self.subTest(path.name):
                self.put(path)
                self.assertEqual(self.after(self.removed(), "The reco"), said)
                path.unlink()
        self.whole(beside)

    @placed_one_by_one
    def test_where_one_directory_holds_the_data_and_the_settings_no_line_is_given(self):
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": os.environ["XDG_DATA_HOME"]}):
            self.assertEqual(self.dirs.config, self.dirs.data)
            self.server_is_here()
            out = self.removed()
            self.assertNotIn("deletes that", out)
            self.assertEqual(self.after(out, "The recordings and the records, "),
                             f"They are `server.db` and {self.SEGMENTS}.")
            self.assertEqual(self.after(out, "The settings, "),
                             "They are `owner-token` and `server.json`.")
            self.assertTrue((self.dirs.data / "server.db").exists())

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_where_the_settings_are_a_link_to_the_data_no_line_is_given(self):
        self.server_is_here()
        for path in self.dirs.config.iterdir():
            os.rename(path, self.dirs.data / path.name)
        self.dirs.config.rmdir()
        os.symlink(self.dirs.data, self.dirs.config)
        before = listing(self.dirs.data)
        self.assertNotIn("deletes that", self.removed())
        self.assertEqual(listing(self.dirs.data), before)

    @placed_one_by_one
    def test_where_no_line_deletes_only_what_it_is_for_none_is_given(self):
        """All that is beside the settings is in one directory with them."""
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.dirs.data / "deep")}):
            settings = self.there(self.dirs.config, "server.json")
            self.put(self.dirs.data / "deep" / "notes.txt", 30)
            out = self.removed()
            self.assertIn(f"  deep in {self.dirs.data}\n", out)
            self.assertIn(f"`{uninstall._by_hand(settings.parent, whole=True)}` deletes that.",
                          out)

    def test_recordings_that_no_server_has_stay_and_are_counted(self):
        """The server is away. What a server has confirmed is not counted."""
        def recorded():
            self.paired("http://127.0.0.1:1")
            have = self.recording(start=T0)
            for start in (T0 + 300, T0 + 600):
                self.recording(start=start)
            files.write_json(client_run.uploaded_file(self.dirs),
                             {have.name: uploader._mark(ring.list_segments(have.parent)[0])})

        recorded()
        aside = client_run.set_aside_dir(self.dirs) / "20260313T080000-globex"
        for start in (T0, T0 + 300, T0 + 600):
            self.recording(start=start, where=aside)
        out = self.removed()
        ring_dir = pairing.ring_dir(self.dirs)
        self.assertEqual(len(ring.list_segments(ring_dir)), 3)
        self.assertIn(f"  Among them 2 recordings that no server has, 4.0 KB in {ring_dir}.\n", out)
        self.assertIn("  Among them 3 recordings of an earlier pairing that no server has, 6.0 KB "
                      f"in {client_run.set_aside_dir(self.dirs)}.\n", out)
        recorded()
        out = self.removed("--delete-data")
        self.assertFalse(self.dirs.data.exists())
        self.assertIn("  Deleted with them: 2 recordings that no server has, 4.0 KB.\n"
                      "  Deleted with them: 3 recordings of an earlier pairing that no server has, "
                      "6.0 KB.\n", out)

    def test_without_the_note_since_when_it_is_paired_they_count_as_this_pairings(self):
        """Nothing tells then which of them an earlier pairing has left."""
        self.paired("http://127.0.0.1:1")
        for number in range(2):
            self.recording(start=T0 + 300 * number)
        pairing.recorded_for_file(self.dirs).unlink()
        self.assertIn("  Deleted with them: 2 recordings that no server has, 4.0 KB.\n",
                      self.removed("--delete-data"))

    def test_a_recording_that_the_system_refuses_is_not_said_to_be_deleted(self):
        paths.prepare(self.dirs)
        first, second = (self.recording(start=T0 + 300 * number) for number in range(2))
        remove = files.remove

        def refuses(path):
            if Path(path) == first:
                raise PermissionError(13, "Permission denied", str(path))
            return remove(path)

        with mock.patch.object(files, "remove", refuses):
            out = self.removed("--delete-data")
        self.assertEqual((first.exists(), second.exists()), (True, False))
        self.assertIn("  Deleted with them: 1 recording that no server has, 2.0 KB.\n", out)
        self.assertIn(f"  The recordings: 1 of 2 are removed from {self.dirs.data}, 2.0 KB.\n",
                      out)

    def test_a_stretch_that_was_deleted_and_is_still_here_goes_at_the_persons_earlier_word(self):
        """The recorder would have removed it as soon as it could."""
        paths.prepare(self.dirs)
        gone = [self.recording(start=T0), self.recording("a", start=T0)]
        kept = self.recording(start=T0 + 900)
        entry = deletions.add(self.dirs, T0, T0 + 300, None)
        self.assertTrue(entry.here)
        [named] = [str(one) for one in uninstall.look(self.dirs).removed if "deleted" in one.what]
        stretch = uninstall._stretch(entry, time.time())
        self.assertEqual(named, f"2 recordings {stretch}, which you have had deleted and which "
                                "are still here, 4.0 KB")
        plan = uninstall.look(self.dirs)
        self.assertEqual([(one.what, one.size) for one in plan.kept], [
            ("the recordings", 2000), ("among them 1 recording that no server has", 2000)],
            "what goes with the first yes is not said to be kept")
        self.assertEqual(plan.data, ("the recordings",))
        out = self.removed()
        self.assertEqual([path.exists() for path in (*gone, kept)], [False, False, True])
        self.assertIn(f"  2 recordings {stretch}, which you had had deleted, went now.\n", out)
        self.assertNotIn("list of what", out)
        self.assertFalse(self.dirs.state.exists())

    def test_a_disk_without_room_for_a_note_keeps_nothing_from_going(self):
        """What the person has had deleted goes first. What cannot be noted of it then is in files
        that go as well."""
        paths.prepare(self.dirs)
        gone, kept = self.recording(start=T0), self.recording(start=T0 + 900)
        entry = deletions.add(self.dirs, T0, T0 + 300, None)
        files.write_json(client_run.uploaded_file(self.dirs), {gone.name: [1, 2]})
        with mock.patch.object(files, "write_json",
                               side_effect=OSError(errno.ENOSPC, "No space left on device")):
            out = self.removed()
        stretch = uninstall._stretch(entry, time.time())
        self.assertIn(f"  1 recording {stretch}, which you had had deleted, went now.\n", out)
        self.assertNotIn("Could not be removed", out)
        self.assertEqual((gone.exists(), kept.exists()), (False, True))
        self.assertFalse(self.dirs.state.exists())

    def test_nothing_is_asked_about_recordings_that_go_at_the_persons_earlier_word(self):
        """In the ring, outside JobOS's directories as well, and among what was set aside."""
        outside = self.tmp / "films"
        for number, root in enumerate((None, outside)):
            with self.subTest(root=root), self.copy(self.tmp / f"copy {number}"):
                paths.prepare(self.dirs)
                if root:
                    files.write_json(self.dirs.config / "recorder.json", {"root": str(root)})
                gone = [self.recording(), self.recording(
                    where=client_run.set_aside_dir(self.dirs) / "20260313T080000-globex")]
                deletions.add(self.dirs, T0, T0 + 300, None)
                plan = uninstall.look(self.dirs)
                self.assertEqual(plan.data, ("the settings",) if root else ())
                self.assertEqual([one.what for one in plan.kept],
                                 ["the settings"] if root else [])
                self.removed()
                self.assertEqual([path.exists() for path in gone], [False, False])

    def test_what_was_recorded_after_a_deletion_that_was_broken_off_stays(self):
        """Its stretch reached to the moment at which it was asked for."""
        paths.prepare(self.dirs)
        gone, kept = self.recording(start=T0), self.recording(start=T0 + 900)
        deletions.note(self.dirs, deletions.add(self.dirs, T0, None, None), asked=T0 + 600)
        self.removed()
        self.assertEqual([gone.exists(), kept.exists()], [False, True])

    def test_a_recording_that_was_deleted_on_the_server_goes_with_the_first_yes(self):
        """The recorder could not remove it when it learned of that, and has noted its name."""
        paths.prepare(self.dirs)
        gone, kept = self.recording(start=T0), self.recording(start=T0 + 900)
        self.deleted_on_the_server(gone)
        plan = uninstall.look(self.dirs)
        [named] = [str(one) for one in plan.removed if "deleted" in one.what]
        self.assertEqual(named, "1 recording whose time was deleted on the server and which is "
                                "still here, 2.0 KB")
        self.assertEqual([(one.what, one.size) for one in plan.kept], [
            ("the recordings", 2000), ("among them 1 recording that no server has", 2000)])
        out = self.removed()
        self.assertEqual([gone.exists(), kept.exists()], [False, True])
        self.assertIn("  1 recording whose time was deleted on the server went now.\n", out)

    def test_an_agent_in_which_something_is_left_keeps_the_list(self):
        self.agent()
        self.hermes = [sys.executable, str(self.tmp / "hermes.py")]
        self.there(self.dirs.config, "server.json")
        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "cron remove"}):
            out = self.removed("--delete-data")
        self.assertEqual(os.listdir(self.dirs.config), ["agents.json"])
        self.assertEqual(len(hermes.known_agents(self.dirs)), 1)
        self.assertIn("  JobOS's list of agents stays in "
                      f"{self.dirs.config / 'agents.json'}, for the agents in which something is "
                      "left.\n", out)
        self.removed("--delete-data")
        self.assertFalse(self.dirs.config.exists())

    def test_an_agent_that_an_older_jobos_did_not_list_is_on_the_list_as_long_as_it_needs_to(self):
        """When its settings are gone, nothing else tells that it had the plugin."""
        self.agent()
        self.hermes = [sys.executable, str(self.tmp / "hermes.py")]
        self.there(self.dirs.config, "server.json")
        hermes.agents_file(self.dirs).unlink()
        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "cron remove"}):
            out = self.removed("--delete-data")
        self.assertIn("The daily job `jobos-evening` ", out)
        self.assertIn(f"JobOS's list of agents stays in {hermes.agents_file(self.dirs)}, ", out)
        out = self.removed("--delete-data")
        self.assertIn("The daily job `jobos-evening` of the Hermes agent at ", out)
        self.assertFalse(self.dirs.config.exists())


class Notes(Files):
    """With a no, what says which of the recordings a server has stays with them, for a later plan
    and for a JobOS that comes again."""

    NOTES = "the notes of which recordings a server has"

    def setUp(self):
        super().setUp()
        self.of_the_client = (client_run.uploaded_file(self.dirs),
                              pairing.recorded_for_file(self.dirs))

    def kept(self, takes=3, *, answers=("y", "n"), before=lambda: None):
        """Three recordings of a paired computer. The server is asked for them and takes the first
        `takes`, and the person keeps them. Returns the summary."""
        self.paired()
        self.made = [self.recording(start=T0 + 300 * number) for number in range(3)]
        before()
        stands = [{"complete": True}] * takes + [api.Unreachable("away")] * 3
        self.tells = mock.Mock(return_value=api.TOLD)
        with mock.patch.multiple(
                api.Api, leave=self.tells, status=mock.Mock(return_value={"time": 0}),
                upload_stands=mock.Mock(side_effect=stands)):
            _, out, _ = self.uninstall(answers=answers)
        self.told, _, summary = out.partition("Offering the last recordings")
        return summary

    def test_they_stay_with_a_ring_of_which_a_server_has_some(self):
        self.assertIn(f"  {self.NOTES}, ", (out := self.kept(2), self.told)[1])
        size, state = sum(path.stat().st_size for path in self.of_the_client), self.dirs.state
        self.assertIn(f"  {uninstall._capital(self.NOTES)}, {size} bytes in {state}. "
                      f"`{uninstall._by_hand(state, whole=True)}` deletes that.\n", out)
        self.assertEqual(sorted(state.iterdir()), sorted(self.of_the_client))
        self.assertTrue(pairing.is_kept(self.dirs))

    def test_the_next_plan_tells_apart_what_a_server_has(self):
        for takes, said in ((3, []), (2, ["among them 1 recording that no server has"]),
                            (1, ["among them 2 recordings that no server has"])):
            with self.subTest(takes), self.copy(self.tmp / f"copy {takes}"):
                self.of_the_client = (client_run.uploaded_file(self.dirs),
                                      pairing.recorded_for_file(self.dirs))
                self.kept(takes)
                plan = uninstall.look(self.dirs)
                self.assertEqual([one.what for one in plan.kept],
                                 ["the recordings", *said, self.NOTES])
                self.assertEqual(plan.data, ("the recordings",))
                self.assertNotIn(uninstall.LOGS, [one.what for one in plan.removed])
                # With another no they stay once more, and with a yes they go.
                self.uninstall("--yes")
                self.assertTrue(all(path.exists() for path in self.of_the_client))
                _, out, _ = self.uninstall("--yes", "--delete-data")
                self.assertEqual(re.findall("Deleted with them: (.+), ", out),
                                 [one.removeprefix("among them ") for one in said])
                self.assertFalse(self.dirs.state.exists() or self.dirs.data.exists())

    def test_they_go_where_no_server_has_any(self):
        out = self.kept(0)
        self.assertNotIn(uninstall._capital(self.NOTES), out)
        self.assertFalse(self.dirs.state.exists())

    def test_and_with_a_yes_to_the_recordings(self):
        out = self.kept(answers=("y", "y"))
        self.assertIn(f"  {self.NOTES}, ", self.told)
        self.assertNotIn(uninstall._capital(self.NOTES), out)
        self.assertFalse(self.dirs.state.exists() or self.dirs.data.exists())

    def test_the_question_does_not_name_them(self):
        """They are about the recordings, and go or stay with those."""
        self.kept()
        self.assertEqual(self.asked[1:],
                         ["Delete the recordings as well? It cannot be undone. [y/N] "])

    def for_acme_again(self):
        """The same server and the same job, for which a ring that is not kept goes on."""
        return pairing.Pairing("http://192.0.2.10:8760", "c_ab12cd34ef56", "tok",
                               {"slug": "acme", "name": "Acme Ltd"})

    def test_the_no_holds_also_where_the_files_stay_for_a_role_that_may_run(self):
        """Of the server that cannot be told, and the pairing has ended. A later one deletes nothing
        and sends nothing, whether a server has some of them or none."""
        for takes in (3, 1, 0):
            with self.subTest(takes), self.copy(self.tmp / f"copy {takes}"), mock.patch.object(
                    uninstall, "_runs", lambda role, *_: None if role == "server" else False):
                self.assertIn(", with everything else that is in them: ", self.kept(takes))
                self.assertEqual((pairing.load(self.dirs), pairing.is_kept(self.dirs)),
                                 (None, True))
                moved, _ = client_run.set_aside(self.dirs, self.for_acme_again())
                self.assertEqual([one.name for one in moved], [path.name for path in self.made])

    def test_a_yes_that_cannot_be_carried_out_yet_has_none_sent_either(self):
        """The recordings stay with the other files until the command goes on. A pairing in between
        sends none of what the person wants to be deleted."""
        with mock.patch.object(uninstall, "_runs",
                               lambda role, *_: None if role == "server" else False):
            self.assertIn(", with everything else that is in them: ",
                          self.kept(1, answers=("y", "y")))
        there = [one.name for one in ring.list_segments(pairing.ring_dir(self.dirs))]
        self.assertEqual(there, [path.name for path in self.made[1:]], "the server has the first")
        moved, _ = client_run.set_aside(self.dirs, self.for_acme_again())
        self.assertEqual([one.name for one in moved], there)

    def without_room(self):
        """No room on the disk for the note that the ring is kept."""
        write = files.write_json

        def writes(path, value, *more, **how):
            if isinstance(value, dict) and "kept" in value:
                raise OSError(errno.ENOSPC, "No space left on device", str(path))
            write(path, value, *more, **how)

        return mock.patch.object(files, "write_json", writes)

    def test_where_the_files_stay_and_the_no_cannot_be_noted_the_notes_go_too(self):
        with self.without_room(), mock.patch.object(
                uninstall, "_runs", lambda role, *_: None if role == "server" else False):
            self.assertIn(", with everything else that is in them: ", self.kept())
        self.assertFalse(any(path.exists() for path in self.of_the_client))
        moved, _ = client_run.set_aside(self.dirs, self.for_acme_again())
        self.assertEqual([one.name for one in moved], [path.name for path in self.made])

    def test_what_a_server_has_is_counted_all_the_same_where_they_go_first(self):
        """It has the first of the three by the note, also where that is from an earlier pairing. It
        takes the second now."""
        def noted():
            files.write_json(self.of_the_client[0], {
                self.made[0].name: uploader._mark(ring.list_segments(self.made[0].parent)[0])})
            begins(self.dirs, since)

        for since, (answer, said) in itertools.product((T0 - 86400, T0 + 150), (
                ("n", "  Among them 1 recording that no server has, "),
                ("y", "  Deleted with them: 1 recording that no server has, "))):
            with self.subTest(answer, since=since), self.without_room(), \
                    self.copy(self.tmp / f"copy {answer} {since}"):
                self.of_the_client = (client_run.uploaded_file(self.dirs),
                                      pairing.recorded_for_file(self.dirs))
                out = self.kept(1, answers=("y", answer), before=noted)
                self.assertFalse(any(path.exists() for path in self.of_the_client))
                self.assertIn(said, out)
                self.assertEqual(out.count("that no server has"), 1)

    def test_a_recorder_that_has_not_ended_keeps_its_note_as_it_is(self):
        """It is on a computer that is paired no more. Nothing that it uses is changed, and the
        command notes the no once it goes on."""
        self.paired()
        self.recording()
        pairing.clear(self.dirs)
        note = pairing.recorded_for_file(self.dirs)
        before = note.read_bytes()
        with mock.patch.object(uninstall, "_runs", lambda role, *_: role == "client"):
            _, out, _ = self.uninstall(answers=["y", "n"])
        self.assertIn("  The recorder still runs. ", out)
        self.assertEqual((len(self.asked), note.read_bytes()), (2, before))
        self.uninstall(answers=["y", "n"])
        self.assertTrue(not note.exists() or pairing.is_kept(self.dirs))

    def test_a_computer_that_was_never_paired_gets_no_note(self):
        self.recording()
        with mock.patch.object(uninstall, "_runs",
                               lambda role, *_: None if role == "server" else False):
            self.uninstall(answers=["y", "n"])
        self.assertEqual(len(self.asked), 2)
        self.assertFalse(any(path.exists() for path in self.of_the_client))

    def held(self, role="server"):
        """An entry that the command leaves can start this role, so the files stay."""
        return mock.patch.object(uninstall, "_at_login", lambda one, _: (
            "", ("It has to go first.",) if one == role else ()))

    def none_is_sent(self, *there):
        """The computer is paired no more, and a pairing for the same job leaves nothing in the ring
        that a pass could send."""
        self.assertIsNone(pairing.load(self.dirs))
        moved, _ = client_run.set_aside(self.dirs, self.for_acme_again())
        self.assertEqual([one.name for one in moved], [path.name for path in there])
        self.assertEqual(ring.list_segments(pairing.ring_dir(self.dirs)), [])

    def test_they_hold_too_where_what_starts_a_role_has_to_go_first(self):
        """There is no question about the recordings then. The pairing has ended all the same."""
        for role, takes in itertools.product(uninstall.ROLES, (0, 1)):
            with self.subTest(role, takes=takes), self.copy(self.tmp / f"copy {role} {takes}"), \
                    self.held(role):
                out = self.kept(takes)
                self.assertIn(", with everything else that is in them: ", out)
                self.assertNotIn("not deleted", out)
                self.assertEqual((len(self.asked), pairing.is_kept(self.dirs)), (1, True))
                self.none_is_sent(*self.made)

    def not_deleted(self, those, role, them="them"):
        """The sentence of the summary, of `those` recordings and the role that needs the files."""
        return (f"  The {those} in {pairing.ring_dir(self.dirs)} {'is' if them == 'it' else 'are'} "
                f"not deleted, because JobOS's files stay as long as the {role} runs or starts at "
                f"login; no later pairing sends {them}, and "
                f"`{uninstall._jobos('uninstall', '--delete-data')}` deletes {them} after that.\n")

    def test_a_yes_to_the_recordings_that_such_an_entry_holds_up_is_answered(self):
        for role, noun in (("server", "server"), ("client", "recorder")):
            with self.subTest(role), self.copy(self.tmp / f"copy {role}"), self.held(role):
                self.paired()
                made = [self.recording(start=T0 + 300 * number) for number in range(2)]
                with mock.patch.multiple(
                        api.Api, leave=mock.Mock(return_value=api.NOT_TOLD),
                        upload_stands=mock.Mock(side_effect=api.Unreachable("away"))):
                    _, out, _ = self.uninstall("--delete-data", answers=["y"])
                self.assertIn(self.not_deleted("2 recordings", noun), out)
                self.none_is_sent(*made)

    def test_and_one_that_a_role_holds_up_which_may_run(self):
        with mock.patch.object(uninstall, "_runs",
                               lambda role, *_: None if role == "server" else False):
            out = self.kept(2, answers=("y", "y"))
        self.assertIn(self.not_deleted("1 recording", "server", "it"), out)

    def test_nothing_is_said_so_of_a_ring_without_a_recording(self):
        self.paired()
        with self.held(), mock.patch.object(api.Api, "leave", return_value=api.TOLD):
            _, out, _ = self.uninstall("--delete-data", answers=["y"])
        self.assertIn("  This computer no longer records for Acme Ltd.\n", out)
        self.assertNotIn("not deleted", out)

    STEPS = ("_end_server", "_end_reader", "_remove_application", "_leave_agents", "_end_roles",
             "_remove_files", "_take", "_started_since", "_may_remove_the_tool")

    def test_it_holds_whatever_step_the_person_ends_the_command_at(self):
        """The pairing has ended, and the files are there or go at that moment."""
        for name, answers in itertools.product(self.STEPS, (("y", "n"), ("y", "y"))):
            def step(*words, goes_on=getattr(uninstall, name), **more):
                if pairing.load(self.dirs) is None:
                    raise KeyboardInterrupt
                return goes_on(*words, **more)

            with self.subTest(name, answers=answers), \
                    self.copy(self.tmp / f"copy {name} {answers[1]}"), \
                    mock.patch.object(uninstall, name, step):
                self.assertIn("  The command was ended before it was done. ",
                              self.kept(0, answers=answers))
                self.none_is_sent(*(path for path in self.made if path.exists()))

    def test_it_is_noted_while_the_pairing_is_still_there(self):
        """Then it holds after a power cut as well."""
        clear, noted = pairing.clear, []

        def clears(dirs):
            noted.append((pairing.load(dirs) is not None, pairing.is_kept(dirs)))
            clear(dirs)

        with mock.patch.object(pairing, "clear", clears):
            self.kept(1)
        self.assertEqual(noted, [(True, True)])

    def test_and_where_the_pairing_had_ended_before(self):
        self.paired()
        made = [self.recording()]
        pairing.clear(self.dirs)
        with mock.patch.object(uninstall, "_runs",
                               lambda role, *_: None if role == "server" else False):
            _, out, _ = self.uninstall("--delete-data", answers=["y"])
        self.assertIn(self.not_deleted("1 recording", "server", "it"), out)
        self.none_is_sent(*made)

    def test_beside_a_recorder_that_still_runs_no_such_thing_is_said(self):
        self.paired()
        self.recording()
        pairing.clear(self.dirs)
        with mock.patch.object(uninstall, "_runs", lambda role, *_: role == "client"):
            _, out, _ = self.uninstall("--delete-data", answers=["y"])
        self.assertIn(" is not deleted, because JobOS's files stay as long as the recorder runs or "
                      "starts at login; `jobos uninstall --delete-data` deletes it after that.\n",
                      out)
        self.assertFalse(pairing.is_kept(self.dirs))

    def test_nothing_is_noted_where_the_notes_say_nothing(self):
        """Every later pairing sets such a ring aside. A note that is made then would only be one
        more file."""
        self.paired()
        made, note = self.recording(), pairing.recorded_for_file(self.dirs)
        pairing.clear(self.dirs)
        for said in ("{}", "[]", "no list"):
            with self.subTest(said):
                client_run.uploaded_file(self.dirs).write_text(said, encoding="utf-8")
                note.unlink(missing_ok=True)
                uninstall._keep_the_ring(self.dirs)
                self.assertFalse(note.exists())
        self.none_is_sent(made)

    def test_but_it_is_where_they_only_say_what_a_server_has(self):
        """An older JobOS noted nothing else. A pairing would remove that from the ring."""
        self.paired()
        made = self.recording()
        files.write_json(client_run.uploaded_file(self.dirs),
                         {made.name: uploader._mark(ring.list_segments(made.parent)[0])})
        pairing.clear(self.dirs)
        pairing.recorded_for_file(self.dirs).unlink()
        uninstall._keep_the_ring(self.dirs)
        self.none_is_sent(made)

    def test_nothing_is_noted_where_nothing_goes(self):
        """The pairing had ended before, and the files stay for an entry. The command asks nothing
        and changes nothing, so a pairing for the same job goes on with the ring."""
        self.paired()
        self.recording()
        pairing.clear(self.dirs)
        with self.held():
            _, out, _ = self.uninstall("--delete-data", answers=["y"])
        self.assertIn("\nNothing was removed. ", out)
        self.assertEqual((self.asked, pairing.is_kept(self.dirs)), ([], False))

    def refused(self, *names):
        """The notes with these names can be neither written nor removed."""
        write, remove = files.write_json, files.remove

        def writes(path, *more, **how):
            if os.path.basename(path) in names:
                raise PermissionError(errno.EACCES, "Permission denied", str(path))
            write(path, *more, **how)

        def removes(path, *more, **how):
            if os.path.basename(path) in names:
                raise PermissionError(errno.EACCES, "Permission denied", str(path))
            return remove(path, *more, **how)

        return mock.patch.multiple(files, write_json=writes, remove=removes)

    def test_where_neither_can_be_done_the_computer_stays_paired(self):
        note = pairing.recorded_for_file(self.dirs)
        out = self.kept(0, before=lambda: self.enterContext(self.refused(note.name)))
        self.assertIn(f"  This computer is still paired: {note} cannot be used: Permission denied. "
                      "Once that is put right, `jobos uninstall` goes on.\n", out)
        self.assertEqual((pairing.load(self.dirs) is None, pairing.is_kept(self.dirs)),
                         (False, False))
        self.tells.assert_not_called()
        self.assertTrue(all(path.exists() for path in self.made))

    def test_and_where_it_was_paired_no_more_that_is_said(self):
        self.paired()
        made, note = self.recording(), pairing.recorded_for_file(self.dirs)
        pairing.clear(self.dirs)
        with self.refused(note.name), mock.patch.object(
                uninstall, "_runs", lambda role, *_: None if role == "server" else False):
            _, out, _ = self.uninstall("--delete-data", answers=["y"])
        self.assertIn("  A later pairing for the same job on the same server sends what is in "
                      f"{pairing.ring_dir(self.dirs)}. That it is kept could not be noted: {note} "
                      "cannot be used: Permission denied.\n", out)
        self.assertNotIn("no later pairing sends it", out)
        self.assertIn(f"The 1 recording in {made.parent} is not deleted, because ", out)

    def test_that_is_said_whatever_ends_the_command_afterward(self):
        self.paired()
        made, note = self.recording(), pairing.recorded_for_file(self.dirs)
        pairing.clear(self.dirs)
        for ends in (KeyboardInterrupt, PermissionError(errno.EACCES, "Permission denied", "/x")):
            with self.subTest(ends), self.refused(note.name), \
                    mock.patch.object(uninstall, "_leave_agents", side_effect=ends):
                _, out, _ = self.uninstall("--yes")
            self.assertIn("A later pairing for the same job on the same server sends what is in "
                          f"{made.parent}. That it is kept could not be noted: {note} cannot be "
                          "used: Permission denied.", self.group(out, "Kept:"))

    def test_where_the_no_cannot_be_noted_they_go(self):
        """A later pairing would take a note without it for that of a job that the person has only
        left, and remove what a server has."""
        write = files.write_json

        def writes(path, value, *more, **how):
            if isinstance(value, dict) and "kept" in value:
                raise OSError(errno.ENOSPC, "No space left on device", str(path))
            write(path, value, *more, **how)

        with mock.patch.object(files, "write_json", writes):
            out = self.kept()
        self.assertNotIn(uninstall._capital(self.NOTES), out)
        self.assertFalse(self.dirs.state.exists())
        self.assertTrue(all(path.exists() for path in self.made))

    @unittest.skipUnless(os.name == "posix", "makes a link")
    def test_a_link_in_the_place_of_that_note_is_left_as_it_is(self):
        """It is the person's, so nothing can be noted there, and a later pairing would go by what
        it leads to. The computer stays paired, which the plan says. Once the person has ended the
        pairing, the command says that a later one can send what stays."""
        self.paired()
        made, place, mine = self.recording(), pairing.recorded_for_file(self.dirs), \
            self.tmp / "mine.json"
        place.rename(mine)
        os.symlink(mine, place)
        noted = mine.read_bytes()
        _, out, _ = self.uninstall(answers=["y", "n"])
        self.assertIn(f"This computer stays paired with Acme Ltd, because {place} is a link, ", out)
        self.assertIsNotNone(pairing.load(self.dirs))
        pairing.clear(self.dirs)
        _, out, _ = self.uninstall(answers=["y", "n"])
        self.assertIn("A later pairing for the same job on the same server sends what is in "
                      f"{made.parent}. That it is kept could not be noted: {place} cannot be used: "
                      "it is a link.", self.group(out, "Kept:"))
        self.assertEqual((os.readlink(place), mine.read_bytes()), (str(mine), noted))
        self.assertTrue(made.exists())
        self.assertFalse(client_run.uploaded_file(self.dirs).exists())

    def test_what_a_later_pairing_has_set_aside_is_counted_by_whether_a_server_has_it(self):
        self.kept(2)
        later = pairing.Pairing("http://192.0.2.11:8760", "c_ab12cd34ef56", "tok",
                                {"slug": "globex", "name": "Globex"})
        moved, _ = client_run.set_aside(self.dirs, later)
        self.assertEqual(len(moved), 3)
        self.assertEqual([str(one).rpartition(", ")[0] for one in uninstall.look(self.dirs).kept], [
            "the recordings", "among them 1 recording of an earlier pairing that no server has"])
        out = self.removed("--delete-data")
        self.assertIn("  Deleted with them: 1 recording of an earlier pairing that no server has, "
                      "2.0 KB.\n", out)
        self.assertFalse(self.dirs.data.exists())


class Covered(Files):
    """A recording that the person has had deleted is still here, because the deletion could not go
    on. No server gets it, now or from a JobOS that is installed later: the list of deletions stays
    with it."""

    LIST = "the list of what you asked to be deleted"
    WITH = f"{LIST}, which keeps a JobOS installed later from delivering it"

    def setUp(self):
        super().setUp()
        self.beside = []

    def one_of_two(self):
        """Two recordings, and a deletion of the first. Returns both."""
        paths.prepare(self.dirs)
        recorded = [self.recording(start=T0 + 600 * number) for number in range(2)]
        deletions.add(self.dirs, T0, T0 + 300, None)
        return recorded

    def sentence(self):
        """The sentence about the list, up to where it says how to delete it."""
        path = deletions.deletions_file(self.dirs)
        return f"{self.WITH}, {path.stat().st_size} bytes in {path.parent}"

    def a_later_jobos_delivers(self, before=lambda known: None, root=None):
        """The names that it sends, to a server that takes everything. It is paired with the same
        server for the same job, and its settings give the place of the recordings. `before` is
        what happens before the pairing is in force."""
        files.remove(self.dirs.config / "recorder.json")
        if root:
            files.write_json(self.dirs.config / "recorder.json", {"root": str(root)})
        before(self.paired())
        self.paired()
        with mock.patch.object(api.Api, "status", return_value={"time": 0}), mock.patch.object(
                api.Api, "upload_stands", return_value={"complete": True}) as asked:
            client_run.deliver_the_rest(self.dirs)
        return [call.args[0] for call in asked.mock_calls]

    def sets_aside(self, known):
        """What `jobos client pair` does first. Nothing tells it for whom the ring was recorded,
        because the state directory went."""
        files.remove(pairing.recorded_for_file(self.dirs))
        client_run.set_aside(self.dirs, known)

    def windows(self, start):
        """A file of the log of the windows that begins in the second `start`."""
        return self.put(self.dirs.state / "front" / front_log.file_name(start), 30)

    def test_the_log_of_a_deleted_time_goes_with_the_first_yes(self):
        """Also where nothing but the log is left of that time."""
        for recorded in (True, False):
            with self.subTest(recorded), self.copy(self.tmp / f"copy {recorded}"):
                paths.prepare(self.dirs)
                if recorded:
                    self.recording()
                gone, stays = self.windows(T0), self.windows(T0 + 600)
                entry = deletions.add(self.dirs, T0, T0 + 300, None)
                stretch = uninstall._stretch(entry, time.time())
                plan = uninstall.look(self.dirs)
                self.assertIn(f"the log of the windows {stretch}, which you have had deleted and "
                              "which is still here, 30 bytes", [str(one) for one in plan.removed])
                self.assertEqual([one.size for one in plan.kept if one.what == uninstall.WINDOWS],
                                 [30], "what goes with the first yes is not said to be kept")
                out = self.removed()
                self.assertEqual((gone.exists(), stays.exists()), (False, True))
                self.assertIn(f"  The log of the windows {stretch}, which you had had deleted, "
                              "went now.\n", out)
                self.assertNotIn("list of what", out)
                self.assertIn("  The log of the windows that were in front is removed from "
                              f"{stays.parent}, 30 bytes in 1 file.\n",
                              self.removed("--delete-data"))

    def test_a_log_of_a_deleted_time_that_is_refused_is_named_and_keeps_the_list(self):
        """Also where the person has everything deleted."""
        remove = files.remove
        for number, words in enumerate(((), ("--delete-data",))):
            with self.subTest(words), self.copy(self.tmp / f"copy {number}"):
                paths.prepare(self.dirs)
                log = self.windows(T0)
                deletions.add(self.dirs, T0, T0 + 300, None)

                def refuses(path, log=log):
                    if Path(path) == log:
                        raise PermissionError(13, "Permission denied", str(path))
                    return remove(path)

                with mock.patch.object(files, "remove", refuses):
                    out = self.removed(*words)
                self.assertTrue(log.exists())
                self.assertIn(f"  {log} stays, because the system does not let it be removed", out)
                self.assertNotIn("went now", out)
                self.assertTrue(deletions.deletions_file(self.dirs).exists())

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_the_list_stays_where_a_deletion_does_not_go_on(self):
        """And with a yes to the second question, which names it, it goes with the recordings. It
        stays then as well where those are that nobody could look at or delete."""
        def unknown():
            files.write_json(self.dirs.config / "recorder.json", {"root": "recordings"})

        def behind(name):
            def moves():
                path = self.dirs.data / name if name == "ring" else self.dirs.state / name
                there = self.tmp / f"elsewhere {self.dirs.data.parent.name}"
                if path.exists():
                    path.rename(there)
                else:
                    files.write_json(there, {})
                os.symlink(there, path)
            return moves

        for name, happens, goes in (("not-known", unknown, False), ("ring", behind("ring"), False),
                                    ("uploaded", behind("uploaded.json"), True)):
            for words in ((), ("--delete-data",)):
                with self.subTest(name, words=words), \
                        self.copy(self.tmp / f"{name}-{len(words)}"):
                    covered, other = self.one_of_two()
                    happens()
                    path, listed = deletions.deletions_file(self.dirs), self.sentence()
                    before, plan = path.read_bytes(), uninstall.look(self.dirs)
                    self.assertIn(listed, map(str, plan.kept))
                    self.assertEqual(self.LIST in plan.data, goes)
                    self.assertEqual([one.size for one in plan.removed
                                      if one.what == uninstall.LOGS], [0], "an empty lock alone")
                    out = self.removed(*words)
                    kept = self.group(out, "Kept:")
                    plan, _, summary = out.partition("Removing the files.")
                    self.assertEqual(f"Kept in any case:\n  {listed}\n" in plan, not goes)
                    if words and goes:
                        self.assertFalse(path.exists())
                        self.assertNotIn(self.LIST, summary)
                    else:
                        self.assertEqual(path.read_bytes(), before)
                        self.assertIn(f"T{listed[1:]}. " + (
                            "It is `deletions.json`." if goes
                            else f"`rm -r {self.dirs.state}` deletes that."), kept)
                    # What is still behind a link is set aside by the next `jobos client pair`.
                    self.assertEqual(covered.exists(), not words or name == "ring")
                    self.assertEqual(self.a_later_jobos_delivers(self.sets_aside if words
                                                                 else lambda known: None),
                                     [] if words else [other.name])

    def away(self, ring_):
        return (f"The recordings in {ring_} stay as they are, because that directory is not there "
                "now, as where a disk is not attached.")

    def put_away(self, name="usb"):
        """The recordings of this home are on a disk that is taken away, with a file of the person's
        beside them. Returns that directory, and what puts the disk back."""
        disk, away = self.tmp / name, self.tmp / f"{name} that is away"
        files.write_json(paths.prepare(self.dirs).config / "recorder.json",
                         {"root": str(disk / "ring")})
        for number in range(2):
            self.recording(start=T0 + 300 * number)
        self.recording(start=T0, track="a")
        for mine in ("v-Trip.mkv", "a-film.mkv", "v-20260314T101500.mkv.txt", "notes"):
            self.put(disk / "ring" / mine, 10)
        disk.rename(away)
        return disk / "ring", lambda: away.rename(disk)

    MINE = ["a-film.mkv", "notes", "v-20260314T101500.mkv.txt", "v-Trip.mkv"]

    def test_no_deletion_is_spoken_of_where_none_waits(self):
        ring_, _ = self.put_away()
        self.assertIn(f"The recordings in {ring_} are not counted, delivered or deleted, because "
                      "that directory is not there now, as where a disk is not attached. They stay "
                      "as they are.", uninstall.look(self.dirs).notes)
        files.write_json(self.dirs.config / "recorder.json", {"root": "ring"})
        self.assertIn("Where the recorder keeps its recordings is not known, because its settings "
                      "name ring as `root`, which is not a whole path. Recordings outside JobOS's "
                      "directories are not counted or deleted, and nothing is delivered.",
                      uninstall.look(self.dirs).notes)

    def line_of(self, said, ring_):
        """The line that deletes what is on the disk once that is there again."""
        begins, line, ends = said.split("`")
        self.assertEqual((begins, ends), (
            f"{self.away(ring_)} Once it is there again, ",
            " deletes them, and leaves the directory itself and whatever else is in it."))
        return line

    @unittest.skipUnless(os.name == "posix", "runs the line of a shell")
    def test_with_a_yes_a_line_deletes_the_recordings_once_the_disk_is_there_again(self):
        """What else is in that directory nobody can tell before. It can be the whole disk."""
        for name in ("usb", "a disk's [name]"):
            with self.subTest(name), self.copy(self.tmp / f"home of {name}"):
                ring_, back = self.put_away(name)
                kept = self.group(self.removed("--delete-data"), "Kept:")
                line = self.line_of(*[one for one in kept if str(ring_) in one], ring_)
                self.assertEqual(line, f"rm {shlex.quote(str(ring_))}/[av]-20??????T??????.mkv")
                back()
                subprocess.run(["/bin/sh", "-c", line], check=True, env={"PATH": "/usr/bin:/bin"})
                self.assertEqual(sorted(os.listdir(ring_)), self.MINE)

    def test_and_so_does_the_one_for_powershell(self):
        for number, powershell in enumerate(["", *POWERSHELLS]):
            with self.subTest(powershell), self.copy(self.tmp / f"home {number}"):
                ring_, back = self.put_away(f"a disk's [name] {number}")
                found = uninstall.look(self.dirs).ring
                with mock.patch.object(autostart, "_system", return_value="win32"):
                    line = self.line_of(*uninstall._ring_stays(found, delete=True), ring_)
                self.assertEqual(line, "Get-ChildItem -LiteralPath '{}' | Where-Object Name -Match "
                                       r"'^[av]-20\d{{6}}T\d{{6}}\.mkv$' | Remove-Item -Force"
                                       .format(str(ring_).replace("'", "''")))
                back()
                if powershell:
                    in_powershell(powershell, line)
                    self.assertEqual(sorted(os.listdir(ring_)), self.MINE)

    def test_a_no_leaves_them_without_a_line(self):
        ring_, _ = self.put_away()
        self.assertIn(self.away(ring_), self.group(self.removed(), "Kept:"))

    def test_the_list_stays_for_recordings_on_a_disk_that_is_not_attached(self):
        """Whatever is answered: they are there again once it is."""
        for words in ((), ("--delete-data",)):
            with self.subTest(words=words), self.copy(self.tmp / f"copy {len(words)}"):
                disk, away = self.tmp / f"disk {len(words)}", self.tmp / f"away {len(words)}"
                paths.prepare(self.dirs)
                files.write_json(self.dirs.config / "recorder.json", {"root": str(disk / "ring")})
                _, other = self.one_of_two()
                held = deletions.deletions_file(self.dirs).read_bytes()
                disk.rename(away)
                plan = uninstall.look(self.dirs)
                self.assertIn(f"The recordings in {disk / 'ring'} are not counted, delivered or "
                              "deleted, because that directory is not there now, as where a disk "
                              "is not attached, and no deletion goes on. They stay as they are.",
                              plan.notes)
                self.assertIn(self.sentence(), map(str, plan.kept))
                self.assertNotIn(self.LIST, plan.data)
                kept = self.group(self.removed(*words), "Kept:")
                [said] = [one for one in kept if str(disk) in one]
                self.assertTrue(said.startswith(self.away(disk / "ring")), said)
                self.assertEqual("Once it is there again, " in said, bool(words))
                self.assertIn(self.sentence()[1:], " ".join(kept))
                self.assertEqual(deletions.deletions_file(self.dirs).read_bytes(), held)
                away.rename(disk)
                self.assertEqual(self.a_later_jobos_delivers(root=disk / "ring"), [other.name])

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_list_behind_a_link_is_not_written(self):
        """The end of a deletion up to now would be written down in it."""
        self.one_of_two()
        path, there = deletions.deletions_file(self.dirs), self.tmp / "a list of mine.json"
        [made] = deletions.entries(self.dirs)
        files.write_json(there, [{**asdict(made), "last": None}])
        path.unlink()
        os.symlink(there, path)
        held = there.read_bytes()
        for words in ((), ("--delete-data",)):
            self.removed(*words)
            self.assertEqual((path.is_symlink(), there.read_bytes()), (True, held))

    def test_a_damaged_list_stays_after_a_yes_with_any_recording_that_does_not_go(self):
        """Any can be one that it covers."""
        def refused(where):
            def happens():
                if where:
                    files.write_json(self.dirs.config / "recorder.json", {"root": str(where)})
                recorded, remove = self.recording(where=where), files.remove

                def refuses(path):
                    if Path(path) == recorded:
                        raise PermissionError(13, "Permission denied", str(path))
                    return remove(path)

                return mock.patch.object(files, "remove", refuses)
            return happens

        def not_known():
            files.write_json(self.dirs.config / "recorder.json", {"root": "recordings"})
            return contextlib.nullcontext()

        for number, happens in enumerate((refused(None), refused(self.tmp / "films"), not_known,
                                          contextlib.nullcontext)):
            with self.subTest(number=number), self.copy(self.tmp / f"copy {number}"):
                paths.prepare(self.dirs)
                path = self.damaged("{")
                with happens():
                    out = self.removed("--delete-data").partition("Removing the files.")[2]
                self.assertEqual((path.exists(), self.LIST[1:] in out), (number < 3,) * 2)

    def test_the_list_stays_with_a_recording_that_the_system_refuses(self):
        """The plan could not know that. The next `jobos uninstall` goes on with both."""
        covered, other = self.one_of_two()
        remove = files.remove

        def refuses(path):
            if path == covered:
                raise PermissionError(13, "Permission denied", str(path))
            return remove(path)

        self.assertNotIn(self.LIST, uninstall.look(self.dirs).data)
        with mock.patch.object(files, "remove", refuses):
            out = self.removed()
        self.assertIn(f"T{self.sentence()[1:]}.", " ".join(self.group(out, "Kept:")))
        self.assertIn(f"{covered} stays, because the system does not let it be removed",
                      " ".join(self.group(out, "Could not be removed:")))
        self.removed()
        self.assertEqual((covered.exists(), other.exists(), self.dirs.state.exists()),
                         (False, True, False))

    def test_the_list_stays_after_a_yes_too_with_a_recording_that_the_system_refuses(self):
        """It goes after every recording, and not where one that it covers did not go."""
        for number, stays in ((0, True), (1, False)):
            with self.subTest(number=number), self.copy(self.tmp / f"copy {number}"):
                recorded = self.one_of_two()
                path, remove = deletions.deletions_file(self.dirs), files.remove

                def refuses(one):
                    if Path(one) == recorded[number]:
                        raise PermissionError(13, "Permission denied", str(one))
                    self.assertTrue(Path(one) != path or number == 1 and not recorded[0].exists())
                    return remove(one)

                with mock.patch.object(files, "remove", refuses):
                    out = self.removed("--delete-data")
                self.assertEqual([one.exists() for one in (*recorded, path)],
                                 [number == 0, number == 1, stays])
                self.assertEqual(self.WITH[1:] in out.partition("Removing the files.")[2], stays)
                self.removed("--delete-data")
                self.assertFalse(self.dirs.state.exists() or self.dirs.data.exists())

    def test_a_deletion_up_to_now_ends_when_it_was_asked_for(self):
        """Its command was broken off a moment ago, and the person has paused recording for a reason
        of their own. The recorder ends such a stretch in the same way."""
        for paired in (False, True):
            with self.subTest(paired=paired), self.copy(self.tmp / f"copy {paired}"):
                known = self.paired() if paired else None
                paths.prepare(self.dirs)
                now = int(time.time())
                before, after = self.recording(start=now - 1800), self.recording(start=now - 20)
                os.utime(after, (now - 5,) * 2)
                made = deletions.add(self.dirs, now - 3600, None, known)
                files.write_json(deletions.deletions_file(self.dirs),
                                 [{**asdict(made), "asked": now - 30}])
                pairing.pause(pairing.paused_flag(self.dirs))
                plan, stretch = uninstall.look(self.dirs), uninstall._stretch(
                    replace(made, last=now - 30), now)
                self.assertIn(f"1 recording {stretch}, which you have had deleted and which is "
                              "still here, 2.0 KB", map(str, plan.removed))
                self.assertIn(("among them 1 recording that no server has" if not paired
                               else "the recordings", 2000),
                              [(one.what, one.size) for one in plan.kept])
                self.assertEqual("; 1 recording is offered to it first" in str(plan.removed[0]),
                                 paired)
                asked = []
                with mock.patch.object(api.Api, "leave", return_value=api.TOLD), \
                        mock.patch.object(api.Api, "upload_stands",
                                          return_value={"complete": True}) as sent, \
                        mock.patch.object(api.Api, "delete", lambda _, *words: asked.append(words)
                                          or {"number": 1, "recordings": 0, "bytes": 0, "notes": 0,
                                              "meetings": 0, "unfinished": 0, "removed": None}):
                    out = self.removed()
                self.assertEqual((before.exists(), after.exists()), (False, True))
                self.assertIn(f"  1 recording {stretch}, which you had had deleted, went now.\n",
                              out)
                self.assertEqual(asked, [(made.id, now - 3600, now - 30)] if paired else [])
                self.assertEqual([call.args[0] for call in sent.mock_calls],
                                 [after.name] if paired else [])
                self.assertEqual([*map(str, sorted(self.dirs.state.glob("*")))], [
                    str(self.dirs.state / name) for name in ("recorded-for.json", "uploaded.json")
                ] if paired else [], "the server has the one that stays")

    def server_ends_it(self):
        """The server does its part of a deletion in this run, and takes each recording."""
        return mock.patch.multiple(
            api.Api, leave=mock.Mock(return_value=api.TOLD),
            status=mock.Mock(return_value={"time": 0}),
            upload_stands=mock.Mock(return_value={"complete": True}),
            delete=mock.Mock(return_value={"number": 1, "recordings": 0, "bytes": 0, "notes": 0,
                                           "meetings": 0, "unfinished": 0, "removed": None}))

    def finished_here(self):
        """Two recordings, and a deletion of the first that was finished on this computer before.
        The server has not done its part of it yet. Returns the deletion and both."""
        paths.prepare(self.dirs)
        both = [self.recording(start=T0 + 600 * number, where=pairing.ring_dir(self.dirs))
                for number in range(2)]
        made = deletions.add(self.dirs, T0, T0 + 300, self.paired())
        return deletions.note(self.dirs, made, here=False, shut=True), *both

    def test_what_is_here_again_of_a_finished_one_goes_also_where_the_server_ends_it_now(self):
        """As from a disk that was away. The list drops a deletion of which nothing is here once the
        server has done its part, and that is before the files go."""
        for words in ((), ("--delete-data",)):
            with self.subTest(words=words), self.copy(self.tmp / f"copy {len(words)}"):
                made, back, other = self.finished_here()
                stretch = uninstall._stretch(made, time.time())
                self.assertIn(f"1 recording {stretch}, which you have had deleted and which is "
                              "still here, 2.0 KB",
                              map(str, uninstall.look(self.dirs).removed))
                with self.server_ends_it():
                    out = self.removed(*words)
                    self.assertEqual(api.Api.delete.call_args.args, (made.id, T0, T0 + 300))
                    self.assertEqual([call.args[0] for call in api.Api.upload_stands.mock_calls],
                                     [other.name])
                self.assertEqual((back.exists(), other.exists()), (False, not words), out)
                self.assertIn(f"  The recordings are removed from {self.dirs.data}, 4.0 KB in 2 "
                              "files.\n" if words else
                              f"  1 recording {stretch}, which you had had deleted, went now.\n",
                              out)
                self.assertNotIn("that no server has", out)
                self.assertFalse(deletions.deletions_file(self.dirs).exists())

    def test_the_list_stays_with_a_finished_one_where_the_disk_is_away(self):
        """Nobody can tell what is on it, so the plan keeps the list, and the server's part does not
        take the deletion off it."""
        for words in ((), ("--delete-data",)):
            with self.subTest(words=words), self.copy(self.tmp / f"copy {len(words)}"):
                films = self.tmp / f"films {len(words)}"
                (films / "ring").mkdir(parents=True)
                paths.prepare(self.dirs)
                files.write_json(self.dirs.config / "recorder.json", {"root": str(films)})
                made, *_ = self.finished_here()
                films.rename(self.tmp / f"away {len(words)}")
                self.assertIn(self.sentence(), map(str, uninstall.look(self.dirs).kept))
                with self.server_ends_it():
                    out = self.removed(*words)
                [entry] = deletions.entries(self.dirs)
                self.assertEqual((entry.id, entry.request, entry.here),
                                 (made.id, deletions.DONE, True))
                self.assertIn(self.sentence()[1:], " ".join(self.group(out, "Kept:")))

    LISTS = {
        "no JSON": "{", "no list": {"deletions": []}, "no entry": ["x"],
        "no identifier": [{"first": T0, "last": T0 + 300, "asked": T0 + 900}],
        "text for a moment": [{"first": str(T0)}], "no request of JobOS's": [{"request": "later"}],
        "an end that is still to come": [{"last": 2 ** 40}],
        "all time, asked for in the future": [{"first": 0, "asked": 2 ** 40}],
        "an end before the beginning": [{"last": T0 - 1}],
        "a stretch of no length": [{"last": T0}],
        "a beginning after it was asked for": [{"first": T0 + 900, "last": T0 + 1200}],
        "a beginning before 1970": [{"first": -5}],
        "names and a stretch": [{"names": ["v-20260314T101500.mkv"]}],
        "no names": [{"first": 0, "last": 0, "names": []}],
        "one of two": [{"id": "1" * 32}, {"last": 2 ** 40}],
        "the other one up to now": [{"id": "1" * 32, "last": None}, {"last": 2 ** 40}],
    }

    def damaged(self, held):
        """The list holds this. An entry has what is right but for what is given."""
        if isinstance(held, list) and all(isinstance(one, dict) and "asked" not in one
                                          or one == {"first": 0, "asked": 2 ** 40}
                                          for one in held):
            held = [{"id": "0" * 32, "first": T0, "last": T0 + 300, "asked": T0 + 900, **one}
                    for one in held]
        path = deletions.deletions_file(self.dirs)
        path.write_text(held if isinstance(held, str) else json.dumps(held), encoding="utf-8")
        return path

    def test_nothing_goes_on_of_a_list_that_jobos_has_not_written(self):
        """The computer leaves its server all the same. The list stays until the recordings go."""
        for number, (told, held) in enumerate(self.LISTS.items()):
            with self.subTest(told), self.copy(self.tmp / f"copy {number}"):
                self.paired()
                recorded = [self.recording(start=T0 + 600 * number) for number in range(2)]
                path = self.damaged(held)
                before = path.read_bytes()
                with mock.patch.object(api.Api, "leave", return_value=api.TOLD), \
                        mock.patch.object(api.Api, "upload_stands") as sent, \
                        mock.patch.object(api.Api, "delete") as asked:
                    plan = uninstall.look(self.dirs)
                    out = self.removed()
                    self.assertEqual((sent.mock_calls, asked.mock_calls), ([], []))
                self.assertIsNone(pairing.load(self.dirs))
                self.assertEqual([one.exists() for one in recorded], [True, True])
                self.assertEqual(path.read_bytes(), before)
                self.assertEqual(os.listdir(self.dirs.state), [path.name])
                self.assertIn(plan.unused, ("it does not hold a list of deletions",
                                            "it holds a deletion that JobOS has not written"))
                said = (f"The list of what you asked to be deleted, {path}, cannot be used now: "
                        f"{plan.unused}. ")
                shown, _, summary = out.partition("Removing the files.")
                self.assertIn(said, shown)
                self.assertIn(said, summary)
                self.assertIn(f"  T{self.LIST[1:]}, which cannot be used and keeps a JobOS "
                              f"installed later from delivering anything, {len(before)} bytes in "
                              f"{path.parent}. ", summary)
                self.assertNotIn("offered to it first", shown)
                self.assertIn(self.LIST, plan.data)
                self.removed("--delete-data")
                self.assertFalse(self.dirs.state.exists() or self.dirs.data.exists())

    def test_the_recorder_makes_no_pass_where_the_list_cannot_be_used_and_all_is_to_go(self):
        """An older one takes such a list for an empty one, and would deliver what it covers."""
        self.paired()
        self.recording()
        self.damaged("{")
        ends, held = uninstall._end_recorder, []

        def ended(*words):
            held.append(ends(*words))
            return held[-1]

        with mock.patch.object(uninstall, "_end_recorder", ended), \
                mock.patch.object(api.Api, "leave", return_value=api.TOLD):
            self.removed("--delete-data")
        self.assertEqual(held, [set()])
        self.assertFalse(self.dirs.data.exists())

    def test_a_recorder_that_nothing_keeps_from_the_ring_is_not_ended_beside_such_a_list(self):
        """At its end an older one would deliver what the list covers, also where all is to go."""
        self.paired()
        made = self.recording()
        self.damaged("{")
        with mock.patch.object(uninstall, "_hold", return_value=uninstall.Unheld("it is shut")), \
                mock.patch.object(uninstall, "_runs", lambda role, *_: role == "client"), \
                mock.patch.object(uninstall, "_stop") as asked:
            status, out, _ = self.uninstall("--yes", "--delete-data")
        self.assertEqual((status, asked.mock_calls, made.exists()), (1, [], True), out)
        self.assertIsNotNone(pairing.load(self.dirs))

    def finished(self):
        """A deletion of the first of two recordings, after which nothing was here. The server has
        refused it for good a moment ago."""
        entry = deletions.add(self.dirs, T0, T0 + 300, self.paired())
        deletions.note(self.dirs, entry, here=False, shut=True, request=deletions.CLOSED,
                       reason="too_old", words="It is too old.", closed=int(time.time()))
        self.assertEqual([one.here for one in deletions.entries(self.dirs)], [False])
        pairing.clear(self.dirs)
        return entry

    def test_a_list_that_covers_nothing_here_goes_with_the_working_files(self):
        """Where nobody can tell whether it does, because the settings of the recorder do not say
        where the recordings are or cannot be read, it stays."""
        settings = {"none": None, "of no whole path": lambda path: files.write_json(
            path, {"root": "recordings"}), "not to be read": Path.mkdir}
        for number, (told, make) in enumerate(settings.items()):
            with self.subTest(told), self.copy(self.tmp / f"copy {number}"):
                stretch = uninstall._stretch(self.finished(), time.time())
                if make:
                    make(self.dirs.config / "recorder.json")
                plan, stays = uninstall.look(self.dirs), make is not None
                self.assertEqual(any(self.LIST in one.what for one in plan.kept), stays)
                self.assertNotIn(self.LIST, plan.data)
                named, out = self.sentence()[1:], self.removed()
                self.assertEqual(named in out, stays)
                self.assertEqual(f"What is still here of the recordings {stretch}, which you had "
                                 "had deleted, stays, because where the recorder keeps its "
                                 "recordings is not known.\n" in out, stays)
                self.assertEqual(deletions.deletions_file(self.dirs).exists(), stays)

    def test_a_look_goes_through_the_ring_once_for_all_deletions_and_not_for_each(self):
        """The list keeps them for good."""
        self.paired()
        self.recording()
        counts = []
        for many in (1, 12):
            files.write_json(deletions.deletions_file(self.dirs), [asdict(deletions.Deletion(
                f"{number:032x}", T0 - 900 * number, T0 - 900 * number + 60, T0, here=False,
                request=deletions.CLOSED, closed=T0)) for number in range(1, many + 1)])
            with mock.patch.object(ring, "list_segments", side_effect=ring.list_segments) as listed:
                uninstall.look(self.dirs)
            counts.append(listed.call_count)
        self.assertEqual(*counts)

    def commands(self):
        """Each command that reads the list, with what it prints and asks. `jobos server` has
        none."""
        def of_the_client(*words):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                cli.main(["client", *words])
            return out.getvalue()

        def joins():
            pairing.clear(self.dirs)
            return of_the_client("join", "http://192.0.2.20:8760", "ABCD-EFGH")

        def uninstalls(*answers):
            _, *said = self.uninstall(answers=answers)
            return "\n".join((*said, *self.asked))

        return {"status": lambda: of_the_client("status"),
                "status --json": lambda: of_the_client("status", "--json"),
                "delete": lambda: of_the_client("delete", "--last", "10m", "--yes"),
                "leave": lambda: of_the_client("leave"), "join": joins,
                "uninstall, n": lambda: uninstalls("n"),
                "uninstall, y, n": lambda: uninstalls("y", "n"),
                "uninstall, y, y": lambda: uninstalls("y", "y")}

    def test_no_command_speaks_of_a_refused_one_after_seven_days_unless_something_is_here(self):
        """It is on the list for good, as one is that was made while the computer was not paired.
        With the disk of the recordings there, with it away, and where the settings do not say where
        they are."""
        self.enterContext(mock.patch.object(client_cli, "_starts_at_login", lambda: False))
        self.enterContext(mock.patch.multiple(
            api.Api, health=lambda _: {}, status=lambda *_: {"time": time.time()},
            leave=lambda *_, **more: api.TOLD, upload_stands=lambda *_: {"complete": True},
            delete=lambda *_: {"number": 1, "recordings": 0, "bytes": 0, "meetings": 0, "notes": 0,
                               "unfinished": 0, "removed": None},
            pair=lambda *_: {"client": "c_ba9876543210", "token": "x" * 40,
                             "job": {"slug": "globex", "name": "Globex"}}))
        refused = {"request": deletions.CLOSED, "reason": "too_old", "words": "It is too old."}
        kinds = {"refused": refused, "of no pairing": {"request": None}}
        places = {"there": None, "away": "away", "not named": "recordings"}
        for number, (name, kind, place, back) in enumerate(itertools.product(
                self.commands(), kinds, places, (False, True))):
            if back and place != "there":
                continue
            with self.subTest(name, kind=kind, place=place, back=back), \
                    self.copy(self.tmp / f"copy {number}"):
                entry = deletions.add(self.dirs, T0, T0 + 300, self.paired())
                deletions.note(self.dirs, entry, here=False, shut=True, **kinds[kind],
                               closed=int(time.time()) - deletions.SAID_SECONDS)
                self.recording(start=T0 if back else T0 + 600)
                if places[place]:
                    root = self.tmp / "away" if place == "away" else places[place]
                    files.write_json(self.dirs.config / "recorder.json", {"root": str(root)})
                said = self.commands()[name]()
                self.assertGreater(len(said), 40)
                told = [word for word in (str(T0), describe.moment(T0, time.time()))
                        if word in said]
                self.assertEqual(bool(told), back and name in (
                    "status", "status --json", "uninstall, n", "uninstall, y, n",
                    "uninstall, y, y"), said)

    def test_what_is_still_here_of_a_deletion_that_ends_in_an_error_is_named(self):
        paths.prepare(self.dirs)
        gone, stays = self.recording(start=T0), self.recording("a", start=T0)
        entry = deletions.add(self.dirs, T0, T0 + 300, None)

        def clear(*_, **__):
            files.remove(gone)
            raise OSError(errno.EIO, "Input/output error", "a list")

        with mock.patch.object(deletions, "clear", clear):
            status, out, _ = self.uninstall("--yes")
        self.assertEqual((status, gone.exists(), stays.exists()), (1, False, True))
        self.assertIn(f"  1 recording {uninstall._stretch(entry, time.time())}, which you had had "
                      "deleted, went now.\n", out)
        self.assertIn(f"Could not be removed:\n  {stays} cannot be used: Input/output error. "
                      f"`{uninstall._by_hand(stays)}` removes it.\n", out)
        self.assertIn(self.sentence()[1:], out)
        self.assertEqual(self.a_later_jobos_delivers(), [])

    def test_what_a_disk_brings_back_after_a_deletion_goes_and_the_list_after_it(self):
        """No pass delivers it, so it is neither offered to the server nor said to be one that no
        server has."""
        entry = self.finished()
        back, other = (self.recording(start=T0 + 600 * number) for number in range(2))
        self.assertEqual(deletions.covered(self.dirs), {back.name})
        self.paired()
        self.assertIn("; 1 recording is offered to it first",
                      str(uninstall.look(self.dirs).removed[0]))
        pairing.clear(self.dirs)
        plan, stretch = uninstall.look(self.dirs), uninstall._stretch(entry, time.time())
        self.assertIn(f"1 recording {stretch}, which you have had deleted and which is still here, "
                      "2.0 KB", map(str, plan.removed))
        self.assertEqual([one.what for one in plan.kept],
                         ["the recordings", "among them 1 recording that no server has"])
        out = self.removed()
        self.assertIn(f"  1 recording {stretch}, which you had had deleted, went now.\n", out)
        self.assertEqual((back.exists(), other.exists()), (False, True))
        self.assertNotIn(self.LIST, out)
        self.assertFalse(self.dirs.state.exists())

    def test_the_list_stays_after_a_deletion_whose_recordings_are_on_a_disk_that_is_away(self):
        """After a yes and a no and after two yeses. What the disk brings back is not delivered."""
        for number, words in enumerate(((), ("--delete-data",))):
            with self.subTest(words), self.copy(self.tmp / f"copy {number}"):
                disk, away = self.tmp / f"disk {number}", self.tmp / f"away {number}"
                self.finished()
                files.write_json(self.dirs.config / "recorder.json", {"root": str(disk)})
                _, other = (self.recording(start=T0 + 600 * one, where=disk) for one in range(2))
                disk.rename(away)
                self.assertIn(self.sentence()[1:], self.removed(*words))
                away.rename(disk)
                self.assertEqual(self.a_later_jobos_delivers(root=disk), [other.name])

    @unittest.skipUnless(os.name == "posix", "makes a link")
    def test_what_is_back_behind_a_link_stays_with_the_list_and_is_told_of(self):
        """Where nothing of a finished deletion is there, nothing is said of it, and its list
        goes."""
        for back in (True, False):
            with self.subTest(back), self.copy(self.tmp / f"copy {back}"):
                stretch = uninstall._stretch(self.finished(), time.time())
                one = self.recording(start=T0 if back else T0 + 600)
                ring_dir, there = pairing.ring_dir(self.dirs), self.tmp / f"elsewhere {back}"
                ring_dir.rename(there)
                os.symlink(there, ring_dir)
                named, out = self.sentence()[1:], self.removed()
                self.assertTrue(one.exists())
                self.assertEqual(f"What is still here of the recordings {stretch}, which you had "
                                 f"had deleted, stays, because {ring_dir} is a link.\n" in out,
                                 back)
                self.assertEqual(named in out, back)
                self.assertEqual(deletions.deletions_file(self.dirs).exists(), back)

    @unittest.skipUnless(os.name == "posix", "makes a link")
    def test_the_list_stays_where_the_recorders_settings_are_on_a_disk_that_is_away(self):
        """They can name another ring than the default one, and it can hold what the list covers."""
        for number, words in enumerate(((), ("--delete-data",))):
            with self.subTest(words), self.copy(self.tmp / f"copy {number}"):
                paths.prepare(self.dirs)
                films, disk = self.tmp / f"films {number}", self.tmp / f"disk {number}"
                files.write_json(self.dirs.config / "recorder.json", {"root": str(films)})
                _, other = (self.recording(start=T0 + 600 * one, where=films) for one in range(2))
                deletions.add(self.dirs, T0, T0 + 300, None)
                self.dirs.config.rename(disk)
                os.symlink(self.tmp / "away", self.dirs.config)
                out = self.removed(*words)
                self.assertIn(self.sentence()[1:], out)
                self.assertIn(
                    "\n  Where the recorder keeps its recordings is not known, because its "
                    f"settings in {self.dirs.config / 'recorder.json'} cannot be read. Recordings "
                    "outside JobOS's directories stay.\n", out)
                self.dirs.config.unlink()
                disk.rename(self.dirs.config)
                self.assertEqual(self.a_later_jobos_delivers(root=films), [other.name])

    @placed_one_by_one
    def test_a_list_on_a_disk_that_is_away_is_not_an_empty_one(self):
        """Nobody can tell which recordings it covers, so none is offered to the server. A link
        above the state directory leads to that disk, and the pairing ends all the same."""
        above, disk = self.dirs.state.parent, self.tmp / "disk"
        for words in (("--delete-data",), ()):
            with self.subTest(words):
                known = self.paired()
                recorded = [self.recording(start=T0 + 600 * number) for number in range(2)]
                deletions.add(self.dirs, T0, T0 + 300, known)
                above.rename(disk)
                os.symlink(self.tmp / "away", above)
                with mock.patch.object(api.Api, "leave", return_value=api.TOLD), \
                        mock.patch.object(api.Api, "upload_stands") as asked:
                    out = self.removed(*words)
                self.assertEqual((asked.mock_calls, pairing.load(self.dirs)), ([], None))
                self.assertEqual([one.exists() for one in recorded], [not words] * 2)
                said = ("The list of what you asked to be deleted cannot be used now, because "
                        f"{above} is a link to {os.path.realpath(self.tmp / 'away')}, and nothing "
                        "is found there. ")
                for part in out.split("Removing the files."):
                    self.assertIn(said, part)
                    self.assertNotIn("offered to it first", part)
                above.unlink()
                disk.rename(above)

    def test_the_newest_recording_before_a_finished_deletion_is_one_that_no_server_has(self):
        """It has its end, because that deletion had found no recording open, and is delivered.
        Under one that is not finished it can reach into the stretch as far as anybody knows."""
        ends = mock.patch.object(deletions, "recording_end", lambda _, start, *__: start + 100)
        for here, unsent in ((False, 1), (True, 0)):
            with self.subTest(here), self.copy(self.tmp / f"copy {here}"), ends:
                self.recording(start=T0 - 200)
                deletions.note(self.dirs, self.finished(), here=here)
                self.assertEqual(len(client_run.unsent(self.dirs)), unsent)
                ring_ = uninstall.look(self.dirs).ring
                self.assertEqual(len(uninstall._unsent(self.dirs, ring_, 0)[0]), unsent)


@unittest.skipUnless(os.name == "posix", "makes links")
class OutOfReach(Files):
    """The list of deletions is on a disk that was taken away, with a link to it in its place or
    above it. Nobody can tell what the person has had deleted. So no command and no pass takes the
    list for an empty one: nothing is delivered and nothing removed, and the pairing stays."""

    def away(self, name="", there=False):
        """This computer is paired and has a deletion of the first of two recordings. A link is in
        the place of the state directory, of the file `name` in it, or of the directory `above` it.
        `there` is whether the disk is. Returns the link and where it leads."""
        known = self.paired("http://127.0.0.1:9")
        self.recorded = [self.recording(start=T0 + 900 * number) for number in range(2)]
        deletions.add(self.dirs, T0, T0 + 300, known)
        link = self.dirs.state.parent if name == "above" else self.dirs.state / name
        disk = self.tmp / f"disk {len(os.listdir(self.tmp))}"
        link.rename(disk)
        os.symlink(disk, link)
        if not there:
            disk.rename(f"{disk}, away")
        return link, disk

    def test_a_list_that_is_not_found_behind_a_link_is_no_empty_one(self):
        self.assertEqual(deletions.entries(self.dirs), [], "nothing was ever set up")
        for number, name in enumerate(("", "deletions.json", "above")):
            home = self.tmp / f"copy {number}"
            place = contextlib.nullcontext() if name == "above" else self.copy(home)
            with self.subTest(name), place:
                link, disk = self.away(name)
                with self.assertRaises(deletions.Unreadable) as raised:
                    deletions.entries(self.dirs)
                self.assertEqual((raised.exception.strerror, raised.exception.filename), (
                    f"{link} is a link to {os.path.realpath(disk)}, and nothing is found there",
                    str(deletions.deletions_file(self.dirs))))
                Path(f"{disk}, away").rename(disk)
                self.assertEqual(len(deletions.entries(self.dirs)), 1)
                if name != "deletions.json":
                    files.remove(deletions.deletions_file(self.dirs))
                    self.assertEqual(deletions.entries(self.dirs), [], "the disk has no list")

    def test_nothing_is_delivered_or_removed_and_the_computer_stays_paired(self):
        """By any command, by a pass of the recorder and by its last one."""
        def goes_round():
            client_run._Loop(self.dirs, 60, 60).step()

        def ends():
            client_run.deliver_the_rest(self.dirs)

        for number, (name, step) in enumerate(itertools.product(("", "deletions.json"), (
                ("client", "leave"), ("client", "leave", "--delete-recordings"),
                ("client", "delete", "--last", "10m", "--yes"), ("client", "status"),
                ("client", "status", "--json"), ("client", "upload", "--once"),
                goes_round, ends))):
            words = getattr(step, "__name__", step)
            with self.subTest(words, name=name), self.copy(self.tmp / f"copy {number}"), \
                    mock.patch.object(api.Api, "leave", return_value=api.TOLD) as told, \
                    mock.patch.object(api.Api, "status", return_value={"time": 0}), \
                    mock.patch.object(api.Api, "delete") as asked, mock.patch.object(
                        api.Api, "upload_stands", return_value={"complete": True}) as offered:
                self.away(name)
                if callable(step):
                    with self.assertRaises(OSError), self.assertLogs("jobos.client") if (
                            step is goes_round) else contextlib.nullcontext():
                        step()
                else:
                    status, _, err = self.run_command(*step)
                    self.assertEqual(status, 1)
                    self.assertTrue(err.startswith("jobos: "), err)
                self.assertEqual((offered.mock_calls, told.mock_calls, asked.mock_calls),
                                 ([], [], []))
                self.assertIsNotNone(pairing.load(self.dirs))
                self.assertEqual([one.exists() for one in self.recorded], [True] * 2)


class Said(Files):
    """What the summary says of what is there at the end."""

    def others(self, out):
        """What is named of JobOS's directories as not JobOS's. The programs are named there too,
        and what uv keeps."""
        return [one for one in self.group(out, "Not JobOS's, and left:")
                if not one.startswith("uv")]

    def test_what_is_not_jobos_is_named_where_it_is(self):
        self.server_is_here()
        self.beside += [self.neighbor(self.dirs.data / name / "x") for name in ("jobs", "y")]
        self.beside.append(self.neighbor(self.dirs.state / "x"))
        for words in ((), ("--delete-data",)):
            self.assertEqual(self.others(self.removed(*words)), [
                *self.near, f"mine.txt in {self.dirs.data / 'jobs'}.", f"y in {self.dirs.data}.",
                f"mine.txt in {self.dirs.state}."])

    def test_where_many_directories_hold_something_the_first_are_named_and_the_rest_counted(self):
        paths.prepare(self.dirs)
        aside = client_run.set_aside_dir(self.dirs)
        names = [f"20260313T0800{number:02}-globex" for number in range(uninstall.NAMED + 3)]
        for name in names:
            self.neighbor(aside / name / "x")
        self.assertEqual(self.others(self.removed()), [
            *self.near, *(f"mine.txt in {aside / name}." for name in names[:uninstall.NAMED]),
            "more in 3 other directories of JobOS."])

    def test_what_the_settings_name_outside_is_said_to_stay(self):
        """What is behind a link in the place of the ring is named with the link alone."""
        paths.prepare(self.dirs)
        log = self.put(self.tmp / "disk" / "what.log")
        self.bookkeeping(self.tmp / "films")
        if os.name == "posix":
            os.symlink(self.tmp / "films", self.dirs.data / "ring")
        files.write_json(self.dirs.config / "recorder.json", {"log_path": str(log)})
        for words in ((), ("--delete-data",)):
            self.assertIn("The recorder's settings name places outside JobOS's directories. What "
                          "it wrote there stays, because a file of yours can have the name: "
                          f"{log}.", self.group(self.removed(*words), "Kept:"))
            files.write_json(self.dirs.config / "recorder.json", {"log_path": str(log)})

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_link_is_named_with_what_it_leads_to(self):
        """What is behind a link in the place of one of the three directories stays, unless that
        is in another of the three."""
        disk = self.tmp.resolve() / "disk"
        self.put(disk / "server.db")
        paths.prepare(self.dirs)
        self.dirs.data.rmdir()
        os.symlink(disk, self.dirs.data)
        os.symlink(disk, self.dirs.state / "x")
        self.assertEqual(self.others(self.removed("--delete-data")), [
            *self.near, f"{self.dirs.data}, a link to {disk}. {uninstall.NOT_FOLLOWED}",
            f"{self.dirs.state / 'x'}, a link to {disk}."])
        self.dirs.data.unlink()
        inside = Path(os.path.realpath(self.dirs.state)) / "deep"
        self.recording(where=inside)
        os.symlink(inside, self.dirs.data)
        self.assertEqual(self.others(self.removed("--delete-data")), [
            *self.near, f"deep in {self.dirs.state}.", f"{self.dirs.data}, a link to {inside}.",
            f"{self.dirs.state / 'x'}, a link to {disk}."])
        self.assertEqual(os.listdir(inside), [])
        for number in range(uninstall.NAMED):
            os.symlink(disk, self.dirs.state / f"y{number:02}")
        said = self.others(self.removed())
        self.assertEqual((len(said), said[-1]), (
            len(self.near) + uninstall.NAMED + 2, "2 more links in JobOS's directories."))

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "needs a directory that is shut")
    def test_what_cannot_be_read_is_said_to_be_not_known(self):
        """One that JobOS filled is for the next removal. One of the person's is only told."""
        self.server_is_here()
        told = "is not known, because it cannot be read: Permission denied. It is left."
        for name, heading in (("transcribe", "Could not be removed:"), ("mine", "Kept:")):
            shut = self.put(self.dirs.state / name / "x").parent
            shut.chmod(0)
            try:
                with self.subTest(name):
                    status, out, _ = self.uninstall("--yes")
                    self.assertIn(f"What is in {shut} {told}", self.group(out, heading))
                    self.assertEqual(status, heading != "Kept:")
                    self.assertTrue(shut.is_dir())
            finally:
                shut.chmod(0o700)
                shutil.rmtree(shut)

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "needs a directory that is shut")
    def test_an_empty_directory_that_the_system_keeps_is_named(self):
        """As one that is the top of a disk, or that lies in a directory that may not be
        changed. Nothing is left to do there, so the tool goes."""
        self.server_is_here()
        self.addCleanup(self.dirs.state.parent.chmod, 0o700)
        self.dirs.state.parent.chmod(0o500)
        status, out, _ = self.uninstall("--yes")
        self.assertIn(f"{self.dirs.state} stays, with nothing in it: Permission denied.",
                      self.group(out, "Kept:"))
        self.assertEqual((status, os.listdir(self.dirs.state)), (0, []))

    def test_where_the_place_of_the_recordings_is_not_known_the_others_go_and_that_is_said(self):
        """Recordings in JobOS's directories are what their names say, whatever the settings are."""
        paths.prepare(self.dirs)
        for root in ("recordings", 7):
            segment = self.recording(where=self.dirs.data / "ring")
            entry = deletions.add(self.dirs, T0, T0 + 300, None)
            files.write_json(self.dirs.config / "recorder.json", {"root": root})
            for words in ((), ("--delete-data",)):
                kept = self.group(self.removed(*words), "Kept:")
                self.assertIn("Where the recorder keeps its recordings is not known, because its "
                              f"settings name {root} as `root`, which is not a whole path. "
                              "Recordings outside JobOS's directories stay.", kept)
                self.assertEqual(segment.exists(), not words)
                stretch = uninstall._stretch(entry, time.time())
                self.assertEqual(
                    f"What is still here of the recordings {stretch}, which you had had deleted, "
                    "stays, because where the recorder keeps its recordings is not known." in kept,
                    not words)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_recordings_behind_a_link_are_said_to_stay_and_a_deletion_not_to_go_on(self):
        paths.prepare(self.dirs)
        ring_dir, disk = self.dirs.data / "ring", self.tmp / "disk"
        self.recording(where=disk)
        os.symlink(disk, ring_dir)
        entry = deletions.add(self.dirs, T0, T0 + 300, None)
        self.deleted_on_the_server(self.recording("a"))
        kept = self.group(self.removed(), "Kept:")
        self.assertIn("What is still here of 1 recording whose time was deleted on the server "
                      f"stays, because {ring_dir} is a link.", kept)
        self.assertIn(f"The recordings in {ring_dir} stay, because {ring_dir} is a link.", kept)
        stretch = uninstall._stretch(entry, time.time())
        self.assertIn(f"What is still here of the recordings {stretch}, which you had had deleted, "
                      f"stays, because {ring_dir} is a link.", kept)
        kept = self.group(self.removed("--delete-data"), "Kept:")
        self.assertIn(f"The recordings in {ring_dir} stay, because {ring_dir} is a link.", kept)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_recordings_beside_a_link_go_with_the_others(self):
        paths.prepare(self.dirs)
        ring_dir = self.recording().parent
        os.symlink(self.tmp, ring_dir / "status.json")
        self.assertNotIn(f"The recordings in {ring_dir} stay", self.removed())
        self.assertNotIn(f"The recordings in {ring_dir} stay", self.removed("--delete-data"))
        self.assertEqual(os.listdir(ring_dir), ["status.json"])

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_recordings_behind_a_link_are_said_to_stay_also_where_the_directories_do(self):
        self.paired()
        ring_dir = self.dirs.data / "ring"
        ring_dir.rmdir()
        os.symlink(self.tmp, ring_dir)
        with self.goes_on("server"), \
                mock.patch.object(api.Api, "leave", return_value=api.TOLD):
            self.assertIn(f"The recordings in {ring_dir} stay, because {ring_dir} is a link.",
                          self.group(self.removed(), "Kept:"))

    def test_recordings_outside_that_stay_with_the_directories_are_counted_as_they_are(self):
        """The recorder still runs, and one of three went meanwhile."""
        paths.prepare(self.dirs)
        outside = self.tmp / "films"
        files.write_json(self.dirs.config / "recorder.json", {"root": str(outside)})
        there = [self.recording(start=T0 + 300 * number) for number in range(3)]
        with self.goes_on("client"):
            for left, said, first in ((3, "The 3 recordings in {} stay as well.",
                                       "The 3 recordings in {} are not deleted, because "),
                                      (1, "The 1 recording in {} stays as well.",
                                       "The 1 recording in {} is not deleted, because ")):
                with self.meanwhile(lambda: [path.unlink() for path in there[left:]]):
                    out = self.removed("--delete-data")
                [said_of] = [one for one in self.group(out, "Kept:") if str(outside) in one]
                self.assertTrue(said_of.startswith(first.format(outside)), said_of)
                self.assertIn("; no later pairing sends ", said_of)
                self.assertIn(said.format(outside), self.group(self.removed(), "Kept:"))
                there = [path for path in there if path.exists()]
            with self.meanwhile(there[0].unlink):
                out = self.removed("--delete-data")
                self.assertNotIn("as well.", out)
                self.assertNotIn("not deleted", out)


class Asked(Files):
    """What the command says of the options that it was given."""

    def is_paired(self):
        """This computer is paired with its own server, which does not run, and one recording waits
        for it."""
        [(own, token)] = self.server_is_here(["desk"])
        self.paired("http://127.0.0.1:9", own.id, token)
        self.recording()

    def told(self, *words, held=("server",), answers=("y",)):
        """The plan and the summary of a run with these words, where an entry that the command
        leaves can start the roles `held`."""
        with mock.patch.object(uninstall, "_at_login", lambda role, _: (
                "", ("It has to go first.",) if role in held else ())):
            _, out, _ = self.uninstall(*words, answers=list(answers))
        plan, _, summary = out.partition("Offering the last recordings")
        self.assertTrue(summary, out)
        return plan, summary

    UNLESS = " unless you have the recordings deleted"

    def test_the_plan_says_what_a_deletion_that_was_asked_for_does_there(self):
        """It is said before the question: nothing is deleted now, and why."""
        for number, (words, held, needs) in enumerate((
                (("--delete-data",), ("server",), "server"),
                (("--delete-data",), ("client",), "recorder"),
                (("--delete-data",), uninstall.ROLES, " or the ".join(
                    uninstall._NOUN[role] for role in uninstall.ROLES)),
                ((), ("server",), ""), ((), (), ""), (("--delete-data",), (), ""))):
            with self.subTest(words, held=held), self.copy(self.tmp / f"copy {number}"):
                self.is_paired()
                plan, _ = self.told(*words, held=held, answers=("y", "n"))
                self.assertIn(f", which stays in {pairing.ring_dir(self.dirs)}"
                              f"{'' if held else self.UNLESS}. ", plan)
                said = ("\nThe recordings, the records and the settings are not deleted now, "
                        f"although `--delete-data` was typed, because the {needs} needs JobOS's "
                        "files as long as something starts it at login.\n")
                self.assertEqual((said in plan, "not deleted now" in plan),
                                 (bool(needs), bool(needs)), plan)

    def test_a_line_to_go_on_with_repeats_what_was_typed(self):
        """Without `--yes`, because the next plan can name something else."""
        both = ("--keep-tool", "--delete-data")
        for number, (typed, repeats) in enumerate((
                ((), ()), (("--delete-data", "--yes"), both[1:]), (("--keep-tool",), both[:1]),
                (("--delete-data", "--keep-tool"), both))):
            with self.subTest(typed), self.copy(self.tmp / f"copy {number}"):
                self.is_paired()
                out = "\n".join(self.told(*typed, answers=("y", "n")))
                given = re.findall("`(jobos [^`]*uninstall[^`]*)`", out)
                self.assertGreater(len(given), 2, out)
                self.assertEqual({*given}, {uninstall._jobos("uninstall", *repeats)}, out)

    def test_a_second_run_that_keeps_the_tool_is_told_so_as_well(self):
        """The recordings were kept in the first."""
        self.is_paired()
        self.removed("--keep-tool")
        _, out, _ = self.uninstall("--keep-tool")
        line = uninstall._jobos("uninstall", "--keep-tool", "--delete-data")
        self.assertTrue(out.endswith(f"Nothing was removed. `{line}` deletes the recordings, the "
                                     "records and the settings.\n"), out)

    def test_its_own_server_that_does_not_run_is_asked_all_the_same(self):
        """The plan says that it takes nothing. It can have been started since."""
        self.is_paired()
        self.assertTrue(self.told()[1].startswith(
            f" to the server all the same, because it can run again by now, for at most "
            f"{leaving.LEAVE_SECONDS} seconds.\n"))

    def test_what_its_own_server_has_of_a_deletion_is_with_the_records(self):
        """The person who reads that is its owner."""
        self.is_paired()
        deletions.add(self.dirs, T0 - 900, T0 - 600, pairing.load(self.dirs))
        [said] = [line for line in self.told()[1].splitlines() if " has not deleted what " in line]
        self.assertTrue(said.endswith(": this computer is no longer paired with it. What it has of "
                                      "that time is with the records on this computer."), said)


class Shut(Files):
    """A directory lets nothing go, as on a disk that takes no change. Once that is put right the
    person types the line that the summary gives, and it goes on with what is left."""

    def shut(self, directory):
        directory.chmod(0o500)
        self.addCleanup(lambda: directory.exists() and directory.chmod(0o700))

    def goes_on(self, out):
        """Type what is given of JobOS where something could not be removed. Returns the status."""
        return self.types_it(out)[0]

    def types_it(self, out):
        lines = {*re.findall("`(jobos [^`]*)`", " ".join(self.group(out, self.LEFT)))}
        self.assertEqual(len(lines), 1, lines)
        words = shlex.split(*lines)
        return self.uninstall("--yes", *words[words.index("uninstall") + 1:])

    LEFT = "Could not be removed:"
    SHUTS = unittest.skipUnless(os.name == "posix" and os.getuid() != 0,
                                "needs a directory that is shut")

    @SHUTS
    def test_what_stays_in_it_is_said_once(self):
        """No command of the shell is given for it, which the system refuses as well."""
        for number, (typed, count) in enumerate((((), 2), (("--delete-data",), 4))):
            with self.subTest(typed), self.copy(self.tmp / f"copy {number}"):
                paths.prepare(self.dirs)
                made = [self.recording(start=T0 + 300 * one) for one in range(2)]
                there = made[0].parent
                files_ = [*made, *(self.put(there / name) for name in uninstall.RING_FILES[:2])]
                self.shut(there)
                left = self.group(out := self.removed(*typed), self.LEFT)
                self.assertEqual(left[0], (
                    f"{count} files in {there} stay, because the system does not let them be "
                    "removed from that directory: Permission denied. Once that is put right, "
                    f"{uninstall._go_on(typed)} goes on with them."))
                self.assertNotIn("`rm ", left[0])
                self.assertNotIn("came after the plan was shown", out)
                there.chmod(0o700)
                self.assertEqual(self.goes_on(out), 0)
                self.assertEqual([path.exists() for path in files_], [not typed] * 2 + [False] * 2)

    def test_which_reasons_lie_in_the_directory(self):
        """Any other lies in the file, as each does on Windows, and the line for that is given."""
        for number, (code, windows, lies) in enumerate((
                (errno.EACCES, None, True), (errno.EPERM, None, True), (errno.EROFS, None, True),
                (errno.EIO, None, False), (errno.EACCES, 32, False))):
            with self.subTest(errno.errorcode[code], windows=windows), \
                    self.copy(self.tmp / f"copy {number}"):
                paths.prepare(self.dirs)
                made = [self.recording(start=T0 + 300 * one) for one in range(2)]
                remove = files.remove

                def refuses(path):
                    if Path(path) in made:
                        error = OSError(code, os.strerror(code), str(path))
                        error.winerror = windows
                        raise error
                    return remove(path)

                with mock.patch.object(files, "remove", refuses):
                    left = self.group(self.removed("--delete-data"), self.LEFT)
                self.assertEqual([one for one in left if str(made[0].parent) in one], [
                    f"2 files in {made[0].parent} stay, because the system does not let them be "
                    f"removed from that directory: {os.strerror(code)}. Once that is put right, "
                    f"{uninstall._go_on(['--delete-data'])} goes on with them."] if lies else [
                    f"{path} cannot be used: {os.strerror(code)}. `{uninstall._by_hand(path)}` "
                    "removes it." for path in made])

    def test_of_many_directories_the_first_are_named_and_the_files_in_the_others_counted(self):
        archive = paths.prepare(self.dirs).data / "jobs/acme/recordings/c_0123456789ab"
        for day in range(20260301, 20260301 + uninstall.NAMED + 3):
            for track in "av":
                self.recording(track, where=archive / str(day))
        with mock.patch.object(uninstall, "_take", lambda one: PermissionError(
                errno.EACCES, "Permission denied", one.path)):
            left = self.group(self.removed("--delete-data"), self.LEFT)
        self.assertEqual(sum(one.startswith("2 files in ") for one in left), uninstall.NAMED)
        self.assertIn("6 more files were refused as well. `jobos uninstall --delete-data` names "
                      "them once these are put right.", left)

    @SHUTS
    def test_the_settings_stay_that_tell_where_a_ring_outside_is(self):
        """Nothing else does, and the line to go on with has to find what is left there: what the
        system refused, and what came since."""
        for came in (False, True):
            with self.subTest(came=came), self.copy(self.tmp / f"copy {came}"):
                there = self.tmp / f"films {came}"
                settings = paths.prepare(self.dirs).config / "recorder.json"
                files.write_json(settings, {"root": str(there)})
                self.server_is_here()
                made = [self.recording()]
                if came:
                    with self.meanwhile(lambda: made.append(self.recording(start=T0 + 300))):
                        out = self.removed("--delete-data")
                else:
                    self.shut(there)
                    out = self.removed("--delete-data")
                    there.chmod(0o700)
                self.assertEqual([path.exists() for path in made], [False, True][not came:])
                self.assertEqual(list(self.dirs.config.iterdir()), [settings])
                self.assertIn(f"The recorder's settings stay in {settings}, because "
                              f"{uninstall._go_on(['--delete-data'])} finds {there} by them.",
                              self.group(out, "Kept:"))
                self.assertRegex(out, "  The settings: 2 of 3 are removed from ")
                self.assertEqual(self.goes_on(out), 0)
                self.assertFalse(any(path.exists() for path in (*made, self.dirs.config)))

    def sent(self):
        """Two recordings that a server has, in a directory that takes no change, after a yes to
        everything. Returns them, the notes about them, and what was said."""
        self.paired("http://127.0.0.1:1")
        made = [self.recording(start=T0 + 300 * number) for number in range(2)]
        notes = [pairing.recorded_for_file(self.dirs), client_run.uploaded_file(self.dirs)]
        files.write_json(notes[1], {one.name: uploader._mark(one)
                                    for one in ring.list_segments(made[0].parent)})
        self.shut(made[0].parent)
        return made, notes, self.removed("--delete-data")

    @SHUTS
    def test_the_notes_of_what_a_server_has_stay_with_a_recording(self):
        """A server has both. The line counts none that no server has, also where it is typed too
        early. With the recordings go the notes."""
        made, notes, out = self.sent()
        there = made[0].parent
        for early in (True, False):
            self.assertEqual([path.exists() for path in (*made, *notes)], [True] * 4)
            size = describe.size(sum(path.stat().st_size for path in notes))
            self.assertIn(f"The notes of which recordings a server has, {size} in "
                          f"{self.dirs.state}. `jobos uninstall --delete-data` counts by them, and "
                          "removes them with the recordings.", self.group(out, "Kept:"))
            self.assertNotIn("no server has", out)
            if not early:
                there.chmod(0o700)
            status, out, _ = self.types_it(out)
            self.assertEqual(status, int(early), out)
        self.assertNotIn("no server has", out)
        self.assertFalse(self.dirs.data.exists() or self.dirs.state.exists())

    @SHUTS
    def test_a_later_pairing_tells_by_them_what_a_server_has(self):
        made, _, _ = self.sent()
        made[0].parent.chmod(0o700)
        answers = {"client": "c_ab12cd34ef56", "token": "tok",
                   "job": {"slug": "acme", "name": "Acme Ltd"}}
        out = io.StringIO()
        with mock.patch.multiple(api.Api, health=lambda _: {}, pair=lambda *_: answers), \
                contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["client", "join", "http://192.0.2.10:8760", "ABCD-EFGH"]), 0)
        self.assertRegex(out.getvalue(), "\n2 recordings .+ moved to .+ A server has them\\. "
                                         "Nothing there is sent to this server\\.\n")

    @SHUTS
    def test_a_picture_in_the_temporary_directory_is_said_too(self):
        """It is on no list of the three directories, and is removed by its name."""
        self.server_is_here()
        picture = self.put(self.temp / "jobos-screens" / "acme" / "screen-1773483300.jpg")
        self.shut(picture.parent)
        out = self.removed()
        self.assertIn(f"{picture} stays, because the system does not let it be removed from its "
                      "directory: Permission denied. Once that is put right, `jobos uninstall` "
                      "goes on with it.", self.group(out, self.LEFT))
        picture.parent.chmod(0o700)
        self.assertEqual((self.goes_on(out), picture.exists()), (0, False))

    @SHUTS
    def test_a_yes_to_the_second_question_is_in_the_line(self):
        """Nothing but recordings is there then, and a run without the option asks about nothing."""
        self.server_is_here()
        archive = self.dirs.data / "jobs/acme/recordings/c_0123456789ab/20260301"
        self.shut((kept := self.recording(where=archive)).parent)
        out = self.uninstall("--keep-tool", answers=["y", "y"])[1]
        archive.chmod(0o700)
        self.assertIn("goes on with it.", out)
        self.assertEqual((self.goes_on(out), kept.exists()), (0, False))

    @SHUTS
    def test_a_computer_that_cannot_leave_goes_on_with_the_same_line(self):
        """`jobos client leave` is not named. It would end the pairing without a note of what is to
        become of the ring, and a later pairing for the same job would send that."""
        for number, typed in enumerate(((), ("--delete-data",))):
            with self.subTest(typed), self.copy(self.tmp / f"copy {number}"), \
                    mock.patch.multiple(api.Api, leave=mock.Mock(return_value=api.TOLD),
                                        upload_stands=mock.Mock(side_effect=api.Unreachable("x")),
                                        status=mock.Mock(side_effect=api.Unreachable("x"))):
                self.paired()
                made, state = self.recording(), self.dirs.state
                self.shut(state)
                out = self.removed(*typed)
                self.assertEqual(self.group(out, self.LEFT)[0], (
                    f"This computer is still paired: {pairing.recorded_for_file(self.dirs)} cannot "
                    f"be used: Permission denied. Once files can be made in {state}, "
                    f"{uninstall._go_on(typed)} goes on."))
                state.chmod(0o700)
                self.assertEqual(self.goes_on(out), 0)
                self.assertEqual((pairing.load(self.dirs), made.exists()), (None, not typed))
                self.assertTrue(uninstall._is_never_sent(self.dirs))


class Held(Files):
    """While a role of this home is there, nothing goes that it uses."""

    def setUp(self):
        super().setUp()
        self.server_is_here()
        self.bookkeeping()
        self.recording()
        self.played = self.put(self.temp / "jobos-play-1773483300-ab_9xy01.mp4", 300)

    def held(self, *words):
        """Everything of the three directories is as it was, and the summary says so."""
        everything = (self.dirs.config, self.dirs.data, self.dirs.state, self.temp)
        before = listing(*everything)
        out = self.removed(*words)
        self.assertEqual(listing(*everything), before)
        self.assertIn(f"  JobOS's directories stay as they are: {self.dirs.config}, "
                      f"{self.dirs.data} and {self.dirs.state}.\n", out)
        self.assertNotIn("deletes that", out)

    def test_a_role_that_still_runs_keeps_every_file(self):
        for role in uninstall.ROLES:
            for words in ((), ("--delete-data",)):
                with self.subTest(role=role, words=words), self.goes_on(role):
                    self.held(*words)
                with self.subTest(role=role, words=words, told=False), self.goes_on(role, None):
                    self.held(*words)

    def test_an_entry_that_is_still_there_keeps_every_file(self):
        for role in uninstall.ROLES:
            self.entry(role)
            with self.subTest(role=role), mock.patch.dict(os.environ, {"FAKE_FAILS": "disable"}):
                self.held("--delete-data")
            uninstall.autostart._way(role).path.unlink()

    def test_a_role_that_was_started_again_meanwhile_keeps_every_file(self):
        """An agent can take minutes."""
        leaves = uninstall._leave_agents

        def starts(*arguments):
            self.enterContext(self.goes_on("client"))
            return leaves(*arguments)

        with mock.patch.object(uninstall, "_leave_agents", starts):
            self.held("--delete-data")

    def test_a_computer_that_could_not_leave_keeps_every_file(self):
        self.paired()
        refused = PermissionError(13, "Permission denied", str(self.dirs.config / "client.json"))
        with mock.patch.object(uninstall.leaving, "leave", side_effect=refused), \
                mock.patch.object(client_run, "deliver_the_rest"):
            self.held("--delete-data")


if __name__ == "__main__":
    unittest.main()
