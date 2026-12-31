"""What JobOS makes is closed to the other accounts of a computer, whatever the directory is in
which it lies (`programs.close_files`), what an earlier JobOS left open is closed at a start
(`own_files.close_to_others`), and a program of somebody else that JobOS starts makes its files as
it would without JobOS. On Windows a mode says nothing, so nothing here is about it."""

import contextlib
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import accounts, connect, files, hermes, own_files, paths, programs, talk, uninstall
from jobos import update, words
from jobos.server import asking, page

TREE = Path(__file__).resolve().parent.parent
OTHERS = stat.S_IRWXG | stat.S_IRWXO


def mode(path) -> int:
    return stat.S_IMODE(os.lstat(path).st_mode)


@unittest.skipUnless(os.name == "posix", "mode bits are a POSIX matter")
class Case(unittest.TestCase):
    """A home whose three directories a person has made beforehand, open to every account."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.dirs = paths.Dirs(*(self.home / name for name in ("config", "data", "state")))
        for directory in (self.dirs.config, self.dirs.data, self.dirs.state):
            directory.mkdir()
            directory.chmod(0o755)

    def environment(self, **more) -> dict:
        kept = {name: os.environ[name] for name in ("PATH", "TMPDIR", "LANG") if name in os.environ}
        return {**kept, "HOME": str(self.home), "JOBOS_HOME": str(self.home),
                "PYTHONPATH": str(TREE), "PYTHONDONTWRITEBYTECODE": "1", **more}

    def python(self, *words: str, umask: int = 0o022, **more) -> str:
        """What a Python program prints that is started with this umask."""
        done = subprocess.run([sys.executable, "-P", *words], env=self.environment(**more),
                              cwd=self.home, umask=umask, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def jobos(self, *words: str, **more) -> str:
        return self.python("-m", "jobos", *words, **more)

    @contextlib.contextmanager
    def a_server(self):
        """A server that runs in this home, until the end of the block. It is known by its number:
        one that is ended before it listens to signals leaves its file behind."""
        (self.dirs.config / "server.json").write_text(
            json.dumps({"listen": "127.0.0.1:0", "min_free_gb": 0}), encoding="utf-8")
        with open(self.home / "said", "w", encoding="utf-8") as said:
            server = subprocess.Popen([sys.executable, "-P", "-m", "jobos", "server", "run"],
                                      env=self.environment(), cwd=self.home, umask=0o022,
                                      stdin=subprocess.DEVNULL, stdout=said, stderr=said)
        try:
            until = time.monotonic() + 30
            running = self.dirs.state / "server.json"
            while files.read_json(running, default={}).get("pid") != server.pid:
                self.assertIsNone(server.poll(), (self.home / "said").read_text(encoding="utf-8"))
                self.assertLess(time.monotonic(), until, "the server does not start")
                time.sleep(0.05)
            yield
        finally:
            server.send_signal(signal.SIGTERM)
            server.wait(30)

    def open_ones(self) -> list[str]:
        """What another account could read or change in the three directories, by its place."""
        found = []
        for top in (self.dirs.config, self.dirs.data, self.dirs.state):
            for where, directories, names in os.walk(top):
                found += [str(Path(where, name).relative_to(self.home))
                          for name in directories + names if mode(Path(where, name)) & OTHERS]
        return sorted(found)


class WhatIsMadeNow(Case):
    def test_a_server_and_the_commands_leave_nothing_open_in_an_open_directory(self):
        self.jobos("server", "job", "add", "acme", "--name", "Acme")
        with self.a_server():
            port = json.loads((self.dirs.state / "server.json").read_text())["port"]
            code = json.loads(self.jobos("server", "invite", "acme", "--json"))["code"]
            self.jobos("client", "join", f"http://127.0.0.1:{port}", code)
            self.jobos("client", "pause")
            made = {path.relative_to(self.home).as_posix() for path in self.home.rglob("*")}
            self.assertLessEqual({"data/server.db", "data/server.db-wal", "config/owner-token",
                                  "config/client.json", "state/server.json", "state/paired",
                                  "state/paused"}, made)
            # The person wrote this one.
            self.assertEqual(self.open_ones(), ["config/server.json"])
        self.assertEqual([mode(top) for top in (self.dirs.config, self.dirs.data, self.dirs.state)],
                         [0o755] * 3, "the directories are the person's")

    def test_what_a_program_of_jobos_starts_makes_closed_files_too(self):
        """An ffmpeg writes the recordings."""
        self.python("-c", "import subprocess; from jobos import programs; programs.close_files()\n"
                          "subprocess.run(['sh', '-c', 'mkdir data/made; echo x > data/made/one'])")
        self.assertEqual((mode(self.dirs.data / "made"), mode(self.dirs.data / "made/one")),
                         (0o700, 0o600))

    def test_a_caller_of_main_keeps_its_umask(self):
        self.assertEqual(self.python("-c", "import os; from jobos import cli; cli.main([])\n"
                                           "print(oct(os.umask(0)), 'JOBOS_UMASK' in os.environ)")
                         .splitlines()[-1], "0o22 False")


class WhatAnEarlierOneLeft(Case):
    def left(self) -> list[str]:
        """What an earlier JobOS made at the top of the three, and below. Returns its places."""
        there = ("config/owner-token", "config/client.json", "data/server.db", "data/server.db-wal",
                 "data/server.db.before-0.8.1", "data/jobs/acme/recordings/one.mkv",
                 "data/ring/status.json", "data/incoming/", "state/server.json",
                 "state/server.log", "state/front/list.json", "state/transcribe/")
        for name in there:
            path = self.home / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.mkdir() if name.endswith("/") else path.write_text("x", encoding="utf-8")
        return sorted({"/".join(name.split("/")[:2]) for name in there})

    def test_all_that_it_made_is_closed_at_the_top_and_so_below_that(self):
        left = self.left()
        for path in self.home.rglob("*"):
            path.chmod(0o755 if path.is_dir() else 0o644)
        self.assertEqual(own_files.close_to_others(self.dirs), len(left))
        self.assertEqual([name for name in left if mode(self.home / name) & OTHERS], [])
        self.assertEqual((mode(self.dirs.data / "jobs"), mode(self.dirs.data / "server.db")),
                         (0o700, 0o600))
        self.assertEqual(mode(self.dirs.data), 0o755, "the directory is the person's")
        self.assertEqual(own_files.close_to_others(self.dirs), 0, "once is enough")

    def test_what_it_did_not_make_stays_as_it_is(self):
        elsewhere = self.home / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "one").write_text("x", encoding="utf-8")
        for name in ("data/letter.pdf", "data/server.db.mine", "config/server.json",
                     "config/recorder.json"):
            (self.home / name).write_text("x", encoding="utf-8")
        for name in ("data/photos", "data/passes"):
            (self.home / name).mkdir()
        (self.dirs.data / "jobs").symlink_to(elsewhere)
        (self.dirs.data / "server.db").symlink_to(elsewhere / "one")
        (self.dirs.state / "server.log").mkdir()        # a name of JobOS's, and no file
        before = {path: mode(path) for path in self.home.rglob("*")}
        self.assertEqual(own_files.close_to_others(self.dirs), 0)
        self.assertEqual({path: mode(path) for path in self.home.rglob("*")}, before)

    def test_a_directory_that_is_closed_is_not_looked_through(self):
        self.left()
        for top in (self.dirs.config, self.dirs.data, self.dirs.state):
            top.chmod(0o700)
        with mock.patch.object(os, "chmod", side_effect=AssertionError):
            self.assertEqual(own_files.close_to_others(self.dirs), 0)

    def test_what_cannot_be_closed_stops_nothing(self):
        """There are disks that keep no rights of files, and files of another account."""
        left = self.left()
        with mock.patch.object(os, "chmod", side_effect=PermissionError):
            self.assertEqual(own_files.close_to_others(self.dirs), 0)
        with mock.patch.object(os, "getuid", return_value=os.getuid() + 1):
            self.assertEqual(own_files.close_to_others(self.dirs), 0)
        change = os.chmod

        def but_one(path, mode):
            if os.path.basename(path) == "server.db":
                raise PermissionError
            change(path, mode)

        with mock.patch.object(os, "chmod", side_effect=but_one):
            self.assertEqual(own_files.close_to_others(self.dirs), len(left) - 1)
        self.assertEqual(own_files.close_to_others(self.dirs), 1)
        nowhere = paths.Dirs(*[self.home / "nowhere"] * 3)
        self.assertEqual(own_files.close_to_others(nowhere), 0)

    def test_the_start_of_a_server_and_of_a_recorder_closes_it(self):
        def opened():
            for path in (self.dirs.data / "server.db", self.dirs.config / "owner-token"):
                path.chmod(0o644)

        self.jobos("server", "job", "add", "acme")
        with self.a_server():
            pass
        opened()
        with self.a_server():
            self.assertEqual(self.open_ones(), ["config/server.json"])
        self.assertIn("that are closed now: 2\n", (self.home / "said").read_text(encoding="utf-8"))
        opened()
        (self.dirs.config / "recorder.json").write_text('{"capture": "nothing"}', encoding="utf-8")
        done = subprocess.run([sys.executable, "-P", "-m", "jobos", "client", "run"], timeout=60,
                              env=self.environment(), cwd=self.home, umask=0o022,
                              stdin=subprocess.DEVNULL, capture_output=True)
        self.assertNotEqual(done.returncode, 0, "there is no such capture module")
        self.assertEqual(self.open_ones(), ["config/recorder.json", "config/server.json"])


    def test_a_disk_that_says_yes_and_keeps_no_rights_counts_as_open(self):
        """So Linux answers for a disk with FAT or exFAT."""
        self.left()
        with mock.patch.object(os, "chmod"), self.assertNoLogs("jobos.own_files"):
            self.assertEqual(own_files.close_to_others(self.dirs), 0)


class ARingInAnotherPlace(Case):
    """The recordings that wait for the server can be in a directory that a person has made, as on
    another disk. The recorder's settings name it, or a link leads there."""

    LEFT = ("a-20260314T101500.mkv", "recorder.lock", "recorder.log", "status.json",
            "status.json.ab3d_f7h.tmp", "tracks.json", "v-20260314T101500.mkv")
    THEIRS = ("holiday.mkv", "letter.pdf", "status.json.mine", "v-20260314T102000.mkv")

    def setUp(self):
        super().setUp()
        self.ring = self.home / "disk"
        self.ring.mkdir()
        for name in (*self.LEFT, *self.THEIRS[:-1]):
            (self.ring / name).write_text("x", encoding="utf-8")
        (self.ring / self.THEIRS[-1]).mkdir()       # a name of JobOS's, and no file
        (self.ring / "v-20260314T102500.mkv").symlink_to(self.ring / "letter.pdf")
        self.opened()

    def opened(self) -> None:
        self.ring.chmod(0o755)
        for path in self.ring.iterdir():
            if not path.is_symlink():
                path.chmod(0o755 if path.is_dir() else 0o644)

    def still_open(self) -> list[str]:
        return sorted(path.name for path in self.ring.iterdir()
                      if not path.is_symlink() and mode(path) & OTHERS)

    def test_what_jobos_has_in_it_is_closed_and_nothing_else(self):
        with self.assertLogs("jobos.own_files") as said:
            self.assertEqual(own_files.close_ring(self.ring, self.dirs.state), len(self.LEFT))
        self.assertIn("that are closed now: 7", said.output[0])
        self.assertEqual(self.still_open(), sorted(self.THEIRS))
        self.assertEqual(mode(self.ring), 0o755, "the directory is the person's")
        self.assertEqual(own_files.close_ring(self.ring, self.dirs.state), 0, "once is enough")

    def a_recorder_starts(self, **settings) -> None:
        """One that takes its ring and ends again. It records nothing: this computer is not paired,
        and there are no such devices."""
        (self.dirs.config / "recorder.json").write_text(json.dumps({
            "capture": "none", "display": ":7", "far_source": "far", "near_source": "near",
            "ffmpeg": sys.executable, **settings}), encoding="utf-8")
        with open(self.home / "said", "w", encoding="utf-8") as said:
            recorder = subprocess.Popen([sys.executable, "-P", "-m", "jobos", "client", "run"],
                                        env=self.environment(), cwd=self.home, umask=0o022,
                                        stdin=subprocess.DEVNULL, stdout=said, stderr=said)
        try:
            until = time.monotonic() + 60
            while (files.read_json(self.ring / "status.json", {}).get("pid") != recorder.pid):
                self.assertIsNone(recorder.poll(), (self.home / "said").read_text("utf-8"))
                self.assertLess(time.monotonic(), until, "the recorder does not take its ring")
                time.sleep(0.05)
        finally:
            recorder.send_signal(signal.SIGTERM)
            recorder.wait(30)

    def test_the_start_of_a_recorder_does_it(self):
        for what, settings in (("the settings name it", {"root": str(self.ring)}), ("a link", {})):
            with self.subTest(what):
                self.opened()
                if not settings:
                    (self.dirs.data / "ring").symlink_to(self.ring)
                self.a_recorder_starts(**settings)
                self.assertEqual(self.still_open(), sorted(self.THEIRS))
                self.assertEqual(mode(self.ring), 0o755)

    def test_one_that_is_closed_or_not_there_is_not_looked_through(self):
        self.ring.chmod(0o700)
        with mock.patch.object(os, "chmod", side_effect=AssertionError):
            self.assertEqual(own_files.close_ring(self.ring, self.dirs.state), 0)
            self.assertEqual(own_files.close_ring(self.home / "nowhere", self.dirs.state), 0)


class TheProgramsOfOthers(Case):
    """Hermes, uv, a browser and a program of the person: their files are not JobOS's."""

    def setUp(self):
        super().setUp()
        self.addCleanup(os.umask, os.umask(0o077))
        self.enterContext(mock.patch.dict(os.environ, {
            **self.environment(), programs.UMASK: "027"}))
        self.note = self.home / "note"
        self.tells = self.home / "tells"
        self.tells.write_text(f"#!/bin/sh\numask >> '{self.note}'\necho '{{}}'\n", encoding="utf-8")
        self.tells.chmod(0o755)

    def test_each_start_gives_the_umask_of_the_person_back(self):
        tells, env = [str(self.tells)], dict(os.environ)
        agent = mock.Mock(command="tells", takes=("a",), for_file=lambda file: {})
        work = mock.Mock(log=self.home / "log", dirs=self.dirs, stopped=False,
                         _lock=contextlib.nullcontext())

        def in_a_browser():
            with mock.patch.dict(os.environ, {"BROWSER": f"{self.tells} %s"}):
                self.python("-c", "from unittest import mock\nfrom jobos.server import page, run, "
                            "running\nfrom jobos import paths\nwith mock.patch.object(running, "
                            "'find', lambda dirs: {'host': '127.0.0.1', 'port': 1}), "
                            "mock.patch.object(run, 'owner_token', lambda dirs: 't'), "
                            "mock.patch.object(page, 'address', lambda *a: 'http://127.0.0.1:1'):"
                            "\n    page.show(paths.dirs())", umask=0o077,
                            BROWSER=f"{self.tells} %s", JOBOS_UMASK="027")

        starts = {
            "a command of Hermes": lambda: hermes.Hermes(tells).ask("status"),
            "a program in the terminal": lambda: hermes.in_terminal(tells),
            "a program that signs in": lambda: accounts._run(tells, env, 30),
            "one that is talked to": lambda: self.ended(talk.Program(
                tells, env, False, subprocess.DEVNULL)),
            "a question of the page": lambda: asking._run(
                tells, "", env, self.home, time.monotonic() + 30, mock.Mock(
                    is_set=lambda: False, wait=lambda seconds: time.sleep(seconds))),
            "the command of an agent": lambda: connect._ByCommand._run(agent, self.home, "add"),
            "uv in an update": lambda: update._ask_uv(tells),
            "uv in an uninstall": lambda: uninstall._do("uv", start=tells),
            "uv for the words": lambda: words.Install._run(work, tells, lambda row: None),
            "a browser": in_a_browser,
        }
        with mock.patch.object(connect, "program", lambda name: tells):
            for what, start in starts.items():
                with self.subTest(what):
                    self.note.unlink(missing_ok=True)
                    start()
                    self.assertEqual(self.note.read_text(encoding="utf-8").strip(), "0027")
        self.assertEqual(os.umask(0o077), 0o077, "this process makes closed files as before")

    @staticmethod
    def ended(program) -> None:
        with program:
            until = time.monotonic() + 30
            while program.status() is None and time.monotonic() < until:
                time.sleep(0.02)

    def test_a_trial_of_jobos_itself_has_closed_files(self):
        work = mock.Mock(log=self.home / "log", dirs=self.dirs, stopped=False,
                         _lock=contextlib.nullcontext())
        words.Install._run(work, [str(self.tells)], lambda row: None, given="{}")
        self.assertEqual(self.note.read_text(encoding="utf-8").strip(), "0077")

    def test_a_program_that_the_person_gives_variables(self):
        self.jobos("server", "job", "add", "acme")
        for umask in (0o022, 0o027, 0o077):
            said = self.jobos("server", "env", "run", "acme", "--", "sh", "-c",
                              "umask; env | grep JOBOS_UMASK; true", umask=umask)
            self.assertEqual(said, f"0{umask:03o}\n")


class HandingOn(Case):
    """JobOS's programs start each other, and the last one can start a browser."""

    ASKS = ("import os, subprocess, sys\nfrom jobos import programs\nprograms.close_files()\n"
            "print(programs.of_the_person()['umask'])\n")

    def test_the_umask_of_the_person_is_known_to_each_of_them(self):
        then = f"subprocess.run([sys.executable, '-P', '-c', {self.ASKS!r}])"
        for umask in (0o022, 0o002, 0o077):
            self.assertEqual(self.python("-uc", self.ASKS + then, umask=umask).split(),
                             [str(umask)] * 2)

    def test_what_was_handed_on_does_not_go_before_what_the_person_has_set_since(self):
        self.assertEqual(self.python("-c", self.ASKS, umask=0o027, JOBOS_UMASK="022").split(),
                         [str(0o027)])
        for odd in ("", "x", "9", "0o22", "022222"):
            self.assertEqual(self.python("-c", self.ASKS, umask=0o077, JOBOS_UMASK=odd).split(),
                             [str(0o077)])

    def test_a_process_that_goes_on_as_the_person_makes_closed_files_again_after_it(self):
        self.addCleanup(os.umask, os.umask(0o077))
        with mock.patch.dict(os.environ, {programs.UMASK: "027"}):
            with programs.as_the_person():
                self.assertEqual(os.umask(0o027), 0o027)
            self.assertEqual(os.umask(0o077), 0o077)

    def test_a_process_that_is_not_jobos_gives_its_programs_what_it_has(self):
        with mock.patch.dict(os.environ):
            os.environ.pop(programs.UMASK, None)
            self.assertEqual(programs.of_the_person(), {})
            before = os.umask(0o022)
            self.addCleanup(os.umask, before)
            with programs.as_the_person():
                self.assertEqual(os.umask(0o022), 0o022)


if __name__ == "__main__":
    unittest.main()
