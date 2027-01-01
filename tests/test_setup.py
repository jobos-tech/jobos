"""`jobos setup`: the first run, with a person made of scripted answers.

The server is the real one, in a thread on a free port under a temporary JOBOS_HOME. The
recorder is its status file, written as a recorder would write it. Starting a role at login is
a stand-in, and the clock is one that the tests move, so that no test waits.
"""

import contextlib
import errno
import io
import json
import os
import random
import re
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import jobos
from jobos import about, cli, connect, files, hermes, paths, ring, setup
from jobos.client import cli as client_cli
from jobos.client import (banners_mac, describe, dialog, icon, leave_out, pairing, plasma,
                          private_mac, told, uploader)
from jobos.client import run as client_run
from jobos.client.recorder import needs
from jobos.server import run as server_run
from jobos.server import running
from jobos.server import store as server_store
from jobos.server.archive import Archive
from jobos.server.store import Store
from tests.proof_stand_in import STRANGERS, StandIn

FFMPEG = shutil.which("ffmpeg")
T0 = 1773483300   # 2026-03-14 10:15:00 UTC, the start of a period
NOW = T0 + 107    # when the tests begin: 193 seconds before the period ends
CODE = re.compile(r"[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}")
LEAVE = "Ctrl-C ends the waiting, and the recorder goes on."
ASKS = setup.Setup.answers      # how the setup asks whether a server answers, unreplaced
OTHER = setup.Setup.other       # how it asks what else answers at the port, unreplaced
LACKS = leave_out.lacks_extension       # how it asks for the extension of GNOME, unreplaced
TOLD = told.now                 # and for what there is to say of the windows, unreplaced
HIDES = plasma.hides            # and for KDE's rule for notifications, unreplaced

HERMES = '''"""A stand-in for `hermes`: it notes what it is asked, and names the home of its agent,
which has no plugin and no settings."""
import os
import sys
import time
from pathlib import Path

root = Path(os.environ["STAND_IN_HERMES"])
with open(root / "calls.txt", "a", encoding="utf-8") as calls:
    calls.write(" ".join(sys.argv[1:]) + "\\n")
if sys.argv[1:] == ["config", "path"]:
    print(root / "config.yaml")
elif sys.argv[1:3] == ["config", "get"]:
    sys.exit(f"Config key not set: {sys.argv[3]}")
elif sys.argv[3:5] == ["gateway", "install"]:       # and it looks at the scheduled jobs at once
    (root / "cron").mkdir(exist_ok=True)
    (root / "cron" / "ticker_heartbeat").write_text(str(time.time()))
'''


def free_port():
    """A port of this computer at which nobody listens. It is below those that a system gives to
    whoever asks for any port, which begin at 32768 or higher: another test can be given such a one
    before the server has it, and keep it for as long as it runs."""
    while True:
        port = random.randrange(20000, 32768)
        with socket.socket() as probe, contextlib.suppress(OSError):
            probe.bind(("127.0.0.1", port))
            return port


def clock_time(seconds, form):
    """A moment as this computer's clock shows it, which is how the setup says it."""
    return time.strftime(form, time.localtime(seconds))


class Clock:
    """A clock that moves only when somebody sleeps, with a list of what happens when."""

    def __init__(self, start):
        self.now = float(start)
        self.began = self.now
        self.due = []       # (when, action): run once, when the clock has reached `when`
        self.passes = []    # run after every sleep, as a program that keeps running would

    def __call__(self):
        return self.now

    def after(self, seconds, action):
        self.due.append((self.now + seconds, action))

    def sleep(self, seconds):
        self.now += seconds
        if self.now > self.began + 3600:
            raise AssertionError("an hour has passed: something waits without an end")
        for entry in sorted(self.due, key=lambda entry: entry[0]):
            if entry[0] <= self.now:
                self.due.remove(entry)
                entry[1]()
        for action in self.passes:
            action()


class Person:
    """The terminal's stand-in. Questions are answered from a list, in order: a choice by a
    part of its text, a line by the line, and None presses Enter. An answer may be a function
    that does something first and returns the answer. What is said goes to standard output,
    where the commands that the setup shares its code with print too."""

    def __init__(self, answers=(), terminal=True):
        self.answers = list(answers)
        self.terminal = terminal
        self.questions = []
        self.progressed = []
        self.heard = []     # ("say", text) and ("progress", text), in the order they came

    def interactive(self):
        return self.terminal

    def say(self, text=""):
        self.heard.append(("say", text))
        print(text)

    def progress(self, text):
        self.heard.append(("progress", text))
        self.progressed.append(text)

    def answer(self, question):
        self.questions.append(question)
        if not self.answers:
            raise AssertionError(f"a question that nobody expected: {question}")
        answer = self.answers.pop(0)
        return answer() if callable(answer) else answer

    def choose(self, question, choices, default=0):
        print(question)
        for number, choice in enumerate(choices, 1):
            print(f"  {number}  {choice}")
        answer = self.answer(question)
        if answer is None:
            return default
        found = [index for index, choice in enumerate(choices) if answer in choice]
        if len(found) != 1:
            raise AssertionError(f"{answer!r} does not choose one of {choices}")
        return found[0]

    def line(self, question):
        print(question)
        answer = self.answer(question)
        if not isinstance(answer, str):
            raise AssertionError(f"{answer!r} is no line to answer with: {question}")
        return answer


class Starts:
    """The stand-in for starting a role at login. It starts the role as the system would,
    here in the test, and notes that it was asked."""

    def __init__(self, computer):
        self.computer = computer
        self.roles = []
        self.refuses = {}       # role: the exception that `start` raises for it
        self.forgets = set()    # roles that are said to be started and are not
        self.entries = set()    # roles whose entry is installed, before this setup or by it
        self.switched_off = set()       # those that a person has switched off, as on a Mac
        self.asked = []         # the roles whose entry the setup asked about

    def installed(self, role):
        self.asked.append(role)
        return role in self.entries

    def starts_at_login(self, role):
        return self.installed(role) and role not in self.switched_off

    def unheard(self, role):
        failed = getattr(self.refuses.get(role), "started", False)
        return (f"The {role} ended right after its start, says the stand-in." if failed else
                f"The {role} was started, says the stand-in." if role in self.forgets else "")

    def start(self, role):
        self.roles.append(role)
        refused = self.refuses.get(role)
        if refused is None or isinstance(refused, setup.NotRunning):
            self.entries.add(role)
        if refused is not None:
            raise refused
        if role not in self.forgets:
            {"server": self.computer.serve, "client": self.computer.recorder}[role]()
        return f"The {role} is started and starts at every login, says the stand-in."

    def icon(self):
        """This computer has none. One that has is in `tests/test_icon_setup.py`."""
        return ""

    def icon_shown(self):
        return False


class Computer(unittest.TestCase):
    """This computer: a temporary JOBOS_HOME, a port for its server, and stand-ins for all
    that the setup must not touch on the machine that runs the tests."""

    system = "linux"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home = self.tmp / "home"
        self.needs = [needs.Need("ffmpeg", True, "/usr/bin/ffmpeg")]
        self.checked = []       # the systems the needs were checked for
        self.allowed = []       # what kept the recorder from recording when `allow` ran
        self.allows = True      # whether the person allows the recording when asked
        self.gate = "recording"
        self.recorder_says = None
        self.picture = None     # what the recorder says the picture's newest files hold, if
                                # it says so: an older recorder does not
        self.served = False     # whether this test has started a server
        for patch in (
                mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)}),
                # Windows takes two seconds to refuse a connection to a port where nothing
                # listens, and a setup that waits for a server asks once a second by its
                # clock, which the tests move: a wait of five minutes was three hundred
                # refusals. Until a test has started a server, the setup is told at once
                # what a refusal would tell it. One test below does the asking.
                mock.patch.object(setup.Setup, "answers",
                                  lambda flow: self.served and ASKS(flow)),
                mock.patch.object(setup.Setup, "other",
                                  lambda flow: OTHER(flow) if self.served else ""),
                mock.patch.object(hermes, "program", lambda: None),
                # What it says in a terminal that finds no `jobos` is in
                # `tests/test_setup_new_terminal.py`.
                mock.patch.object(setup, "_finds", lambda name: True),
                # What the setup does with other agents, and where there is none, is in
                # `tests/test_setup_agents.py`.
                mock.patch.object(connect, "able", lambda: []),
                mock.patch.object(setup.Setup, "hermes_installed", lambda flow: False),
                # And the look at the first recording in `tests/test_setup_first_look.py`.
                mock.patch.object(setup, "_browser_has_a_window", lambda system: False),
                mock.patch("webbrowser.open", side_effect=AssertionError("a real browser")),
                mock.patch.object(needs, "check", self.check),
                # What the setup says of an icon is in `tests/test_icon_setup.py`.
                mock.patch.dict(icon._FACES, clear=True),
                # And of the windows and the screens in `tests/test_leave_out_commands.py` and
                # `tests/test_screens_command.py`. Those of the computer on which the tests run are
                # not asked for.
                mock.patch.object(told, "now", lambda _dirs: told.Now([], [], [])),
                # And of the extension of GNOME in `tests/test_gnome_extension.py`.
                mock.patch.object(leave_out, "lacks_extension", lambda _dirs: False),
                mock.patch.object(leave_out, "extension_is_off", lambda _dirs: False),
                # And what is asked on a Mac for the private windows of some browsers in
                # `tests/test_private_mac.py`.
                mock.patch.object(private_mac, "at_the_setup", lambda *_: None),
                # And of KDE's rule for notifications in `tests/test_plasma.py`, and of the switch
                # of macOS in `tests/test_banners_mac.py`.
                mock.patch.object(plasma, "hides", lambda: False),
                mock.patch.object(banners_mac, "at_the_setup", lambda *_: None),
                mock.patch.object(client_cli, "_allow", self.allow)):
            patch.start()
            self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())
        # Never the default port: a real server of this machine may listen there.
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        (self.dirs.config / "server.json").write_text(
            json.dumps({"listen": f"127.0.0.1:{self.port}"}), encoding="utf-8")
        self.clock = Clock(NOW)
        self.clock.passes.append(self.recorder_writes)
        self.starts = Starts(self)

    # What stands in for the rest of the computer

    def check(self, cfg, system):
        self.checked.append(system)
        self.assertLess(len(self.checked), 6, "the needs are checked over and over")
        return list(self.needs)

    def allow(self, args):
        """`jobos client allow`, with a person who allows the recording or does not."""
        self.allowed.append(self.recorder_says["capture"]["gate"])
        self.assertLess(len(self.allowed), 4, "the system is asked over and over")
        if not self.allows:
            print("jobos: the screen is not shared: the dialog was closed", file=sys.stderr)
            return 1
        self.recorder("recording")
        print("The stand-in for the system allows the recording.")
        return 0

    def serve(self, dirs=None):
        """Run a server, as the system or a person in another terminal would start it.

        The port it listens on was chosen when the test began. Until the server has it, another
        run of these tests on the same computer can choose it as well and have it for a moment,
        so a start that finds the address taken is made again."""
        dirs, deadline = dirs or self.dirs, time.monotonic() + 30
        self.served = True
        while True:
            stop, ready, ended = threading.Event(), threading.Event(), []

            def run():
                try:
                    server_run.serve(dirs, stop=stop, ready=ready)
                except Exception as error:      # for the test to show, not lost with the thread
                    ended.append(error)

            thread = threading.Thread(target=run)
            thread.start()
            while thread.is_alive() and not ready.wait(0.02):
                pass
            if ready.is_set():
                break
            thread.join()
            taken = bool(ended) and isinstance(ended[0].__cause__, OSError)
            if not taken or time.monotonic() > deadline:
                self.fail(f"the server did not start: {ended}")
            time.sleep(0.1)
        self.addCleanup(thread.join, 10)
        self.addCleanup(stop.set)

    def recorder(self, gate=None, state="running"):
        """Let a recorder run on this computer: its status file says this from now on, and
        is written anew whenever the clock moves."""
        self.recorder_says = {"jobos": about.version(),
                              "video": {"state": state}, "audio": {"state": state},
                              "capture": {"gate": gate or self.gate, "error": ""}}
        self.recorder_writes()

    def recorder_writes(self):
        if self.recorder_says is None:
            return
        root = pairing.ring_dir(self.dirs)
        root.mkdir(parents=True, exist_ok=True)
        says = dict(self.recorder_says,
                    written_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.clock.now)))
        if self.picture is not None:
            says["video"] = dict(says["video"], newest_bytes=self.picture)
        (root / "status.json").write_text(json.dumps(says), encoding="utf-8")

    def hermes_is_installed(self):
        """Put a stand-in for the `hermes` command on this computer. Returns its agent's
        home, where it also notes its calls."""
        root = self.tmp / "hermes"
        root.mkdir()
        program = self.tmp / "stand_in_hermes.py"
        program.write_text(HERMES, encoding="utf-8")
        for patch in (mock.patch.dict(os.environ, {"STAND_IN_HERMES": str(root)}),
                      mock.patch.object(hermes, "program",
                                        lambda: [sys.executable, str(program)])):
            patch.start()
            self.addCleanup(patch.stop)
        return root

    # Running the setup and looking at what it did

    def first_run(self, answers=(), terminal=True, **options):
        """Run the setup with a person who gives `answers`. Returns its status, what it
        printed and what it wrote to the errors."""
        self.person = Person(answers, terminal)
        options.setdefault("system", self.system)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = setup.Setup(self.person, self.starts, clock=self.clock,
                                   sleep=self.clock.sleep, **options).run()
            except KeyboardInterrupt:
                # Left to itself it would end the test run, and not as a failure.
                self.fail("a Ctrl-C at the wait went through the whole setup")
        self.assertEqual(self.person.answers, [], "every answer was asked for")
        return code, out.getvalue(), err.getvalue()

    def records(self, dirs=None):
        store = Store(server_run.store_path(dirs or self.dirs))
        self.addCleanup(store.close)
        return store

    def add_jobs(self, *jobs):
        store = Store(server_run.store_path(self.dirs))
        for slug, name in jobs:
            store.add_job(slug, name)
        store.close()

    def assertInOrder(self, text, parts):
        at = 0
        for part in parts:
            found = text.find(part, at)
            self.assertNotEqual(found, -1, f"{part!r} is missing or comes too early in:\n{text}")
            at = found + len(part)


class OnOneComputer(Computer):
    """The recordings stay on this computer, which is then the server too."""

    def test_two_answers_set_up_the_server_the_pairing_and_the_recorder(self):
        code, out, err = self.first_run(["On this computer", "Acme Ltd", None, None], wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.starts.roles, ["server", "client"])
        paired = pairing.load(self.dirs)
        self.assertEqual((paired.server, paired.job),
                         (self.url, {"slug": "acme-ltd", "name": "Acme Ltd"}))
        store = self.records()
        self.assertEqual([(job["slug"], job["name"]) for job in store.jobs()],
                         [("acme-ltd", "Acme Ltd")])
        [client] = store.clients()
        self.assertEqual((client.id, client.job), (paired.client, "acme-ltd"))
        self.assertInOrder(out, [
            "The job's short name is acme-ltd.",
            "The server is started and starts at every login, says the stand-in.",
            "This computer is paired for Acme Ltd: ",
            "The client is started and starts at every login, says the stand-in.",
            "The recorder is recording the screen and the sound.",
            "The JobOS server starts at every login.", "The recorder starts at every login.",
            "jobos client status", "jobos client pause", "jobos server invite acme-ltd",
            "jobos server timeline acme-ltd"])
        self.assertNotRegex(out, CODE, "the person never sees a pairing code")
        self.assertEqual(len(self.person.questions), 4, self.person.questions)
        self.assertEqual(self.checked, ["linux"])
        self.assertEqual(self.allowed, [], "X11 has nothing to allow")
        self.assertNotIn("allow", out.lower(), "and nothing is said about allowing")
        self.assertNotIn("Starting the", out, "what a question said is not said again")
        self.assertNotIn("Waiting for the recorder", out, "it recorded at the first look")

    def test_the_commands_for_afterward_end_with_the_page_of_a_day_and_the_words(self):
        """The timeline says when the job was recorded and the page shows it. Both are named, each
        with what it is for. The command for the words is the last, where nothing reads them yet."""
        _, out, _ = self.first_run(job="Acme Ltd", yes=True, wait=False)
        rows = out[out.index("What you may need afterward:"):].splitlines()[1:]
        self.assertEqual([" ".join(row.split()) for row in rows], [
            "jobos client status says what the recorder is doing",
            "jobos client pause stops the recording until `jobos client resume`",
            "jobos server invite acme-ltd adds another computer to this server",
            "jobos server timeline acme-ltd shows when the job was recorded",
            "jobos server page --open shows the recordings of a day in your browser",
            "jobos words says how the words on your screens and in calls can be read"])
        # One column of commands and one of what each is for.
        self.assertEqual({row.index("jobos") for row in rows}, {2})
        self.assertEqual(len({row.index(use) for row, use in zip(rows, (
            "says", "stops", "adds", "shows when", "shows the recordings", "says how"))}), 1)

    def test_it_begins_with_what_jobos_does_here_and_how_to_stop_it(self):
        _, out, _ = self.first_run(job="Acme Ltd", yes=True, wait=False)
        first, second, third = out.splitlines()[:3]
        for part in ("records the screen", "both sides of its sound", "logged in", "not locked"):
            self.assertIn(part, first)
        self.assertIn("a computer that you choose", second)
        self.assertIn("are sent nowhere else", second)
        self.assertIn("`jobos client pause`", third)
        self.assertIn("`jobos client autostart off`", third)

    def test_it_says_once_that_the_sound_of_a_call_is_what_the_other_people_say(self):
        """Where it says that the sound is recorded, in one sentence, before any question."""
        _, out, _ = self.first_run(job="Acme Ltd", yes=True, wait=False)
        said = "In a call, that includes what the other people say."
        self.assertEqual(out.count("other people"), 1)
        self.assertTrue(out.splitlines()[0].endswith(f"the screen is not locked. {said}"))

    def test_a_new_jobs_name_is_kept_without_its_stray_blanks(self):
        code, out, _ = self.first_run(job="  Acme \t Ltd ", yes=True, wait=False)
        self.assertEqual(code, 0)
        self.assertEqual(self.records().jobs()[0]["name"], "Acme Ltd")
        self.assertIn("Added the job acme-ltd (Acme Ltd).", out)

    def deliver(self, start, client=None, picture=True):
        """File a recording in the server's archive, as an upload of it would: four seconds
        of a generated picture, or its entry in the index alone."""
        client = client or pairing.load(self.dirs).client
        job = self.records().client(client).job
        name = ring.segment_name("v", start)
        if picture:
            path = Archive(self.dirs.data).path(job, client, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                            "testsrc=size=320x240:rate=5", "-t", "4", "-c:v", "libx264",
                            "-preset", "ultrafast", "-g", "5", str(path)], check=True)
        self.records().record_segment(client, job, name, "v", start, 1_500_000, "0" * 64)

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_the_first_recording_is_waited_for_and_shown_as_a_picture(self):
        # The recorder opened its file three seconds from now. The period ends 193 seconds
        # from now, and the file is with the server seven seconds after that. The one that
        # was begun since is there by then too, and it is not the first. Before either, a
        # recording arrives that this computer made a quarter of an hour ago: it was still
        # in the ring, and it is not a recording of this setup.
        self.clock.after(100, lambda: self.deliver(T0 - 600))
        self.clock.after(200, lambda: self.deliver(T0 + 302, picture=False))
        self.clock.after(200, lambda: self.deliver(NOW + 3))
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([path.name for path in self.dirs.state.glob("*.jpg")],
                         [f"acme-ltd-{clock_time(NOW + 3, '%Y%m%dT%H%M%S')}.jpg"],
                         "the older picture is not shown")
        self.assertIn(f"The first one arrives shortly after {clock_time(T0 + 300, '%H:%M')} "
                      f"or after {clock_time(T0 + 600, '%H:%M')}.", out)
        picture = self.dirs.state / f"acme-ltd-{clock_time(NOW + 3, '%Y%m%dT%H%M%S')}.jpg"
        self.assertEqual(picture.read_bytes()[:2], b"\xff\xd8", "a JPEG")
        self.assertIn("This is your screen as it was recorded at "
                      f"{clock_time(NOW + 3, '%H:%M:%S')}: {picture}", out)
        self.assertEqual(self.clock.now, NOW + 200, "the waiting ends when the file is there")
        # No short first film comes, for which it waits fifty seconds before that
        # (`tests/test_setup_first_minute.py`).
        said = self.person.progressed
        self.assertEqual(said[50], "The next recording is closed in 2 min 23 s.")
        self.assertEqual(said[192], "The next recording is closed in 0 min 01 s.")
        # The period has ended. Whether this computer made a recording in it is not known
        # before the recording is there.
        on_its_way = (f"If this computer closed a recording at {clock_time(T0 + 300, '%H:%M')}, "
                      "it is on its way to the server.")
        self.assertEqual(said[193:], [on_its_way] * 7)
        self.assertInOrder(out, ["This is your screen", "jobos client status"])

    def test_the_wait_counts_down_to_every_end_of_a_period_until_a_recording_arrives(self):
        """On a slow computer the first picture is written after the end of the period in
        which the setup began to wait. Its recording is closed at the end after that, five
        minutes later, and until then the wait says what the clock tells and no more."""
        # The picture began five seconds into the next period, and the server has its
        # recording seven seconds after that period's end.
        self.clock.after(500, lambda: self.deliver(T0 + 305, picture=False))
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.clock.now, NOW + 500)
        first, second = clock_time(T0 + 300, "%H:%M"), clock_time(T0 + 600, "%H:%M")
        said = self.person.progressed
        self.assertEqual(len(said), 500, "a line for every second")

        def closed_at(end):
            return f"If this computer closed a recording at {end}, it is on its way to the server."

        def closes_in(minutes, seconds):
            return f"The next recording is closed in {minutes} min {seconds:02d} s."

        self.assertEqual(said[50], closes_in(2, 23), "after the wait for a short first film")
        self.assertEqual(said[192], closes_in(0, 1))
        self.assertEqual(said[193:223], [closed_at(first)] * 30, "for half a minute")
        self.assertEqual(said[223:493], [closes_in(left // 60, left % 60)
                                         for left in range(270, 0, -1)],
                         "then to the next end, and not a word of a recording on its way")
        self.assertEqual(said[493:], [closed_at(second)] * 7)
        self.assertInOrder(out, [
            f"The first one arrives shortly after {first} or after {second}.",
            "The first recording has arrived"])

    def test_how_to_end_the_waiting_is_said_once_before_it_begins(self):
        """The line of the wait is replaced every second and has to fit into a row of the
        terminal. What Ctrl-C does is the same at every second, so it is said once, in a
        line of its own that stays above the one that changes."""
        self.clock.after(200, lambda: self.deliver(NOW + 3, picture=False))
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (0, ""))
        heard, shown = self.person.heard, self.person.progressed
        self.assertEqual(len(shown), 200, "a line for every second of the wait")
        self.assertEqual([kind for kind, text in heard if "Ctrl-C" in text], ["say"])
        self.assertLess(heard.index(("say", LEAVE)), heard.index(("progress", shown[0])),
                        "said as a line of its own, before the waiting begins")
        self.assertEqual([line for line in shown if len(line) > 79], [])

    def test_where_nothing_is_waited_for_nothing_is_said_about_ending_the_waiting(self):
        code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("Ctrl-C", out)

    def test_the_wait_lasts_until_a_recording_of_the_second_named_end_can_have_arrived(self):
        """The wait begins ten seconds into a period, so the second end that it names is
        almost ten minutes away. A recorder whose first picture came after the first end
        closes its first recording at the second, and the server has it a minute later."""
        self.clock.now = T0 + 10
        self.clock.after(650, lambda: self.deliver(T0 + 305, picture=False))
        with mock.patch.object(setup.timeline, "frame", return_value=b"\xff\xd8 a picture"):
            code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("has not arrived", out)
        self.assertEqual(self.clock.now, T0 + 660, "a minute after the second end")
        picture = self.dirs.state / f"acme-ltd-{clock_time(T0 + 305, '%Y%m%dT%H%M%S')}.jpg"
        self.assertInOrder(out, [
            f"The first one arrives shortly after {clock_time(T0 + 300, '%H:%M')} or after "
            f"{clock_time(T0 + 600, '%H:%M')}.",
            f"This is your screen as it was recorded at {clock_time(T0 + 305, '%H:%M:%S')}: "
            f"{picture}"])
        self.assertEqual(picture.read_bytes(), b"\xff\xd8 a picture")

    def test_a_wait_in_which_nothing_arrives_ends_two_minutes_after_the_second_named_end(self):
        """A recording reaches the server within about a minute and a half of its end. Two
        minutes after the second end that was named, none of this setup is to come, and
        the sentence that ends the wait names that moment."""
        self.clock.now = T0 + 10
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.clock.now, T0 + 720)
        self.assertInOrder(out, [
            f"or after {clock_time(T0 + 600, '%H:%M')}.",
            f"The first recording has not arrived by {clock_time(T0 + 720, '%H:%M')}. `jobos "
            "client status` says what the recorder is doing, and `jobos server timeline "
            "acme-ltd` shows when a recording has arrived."])
        self.assertEqual(len(self.person.progressed), 710, "a line for every second")

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_the_picture_is_asked_for_among_the_recordings_of_this_pairing(self):
        """The pairings to look in are given as a collection of identifiers. One identifier
        given as text is a collection too, of its letters, and must not be passed for one."""
        self.clock.after(200, lambda: self.deliver(NOW + 3))
        with mock.patch.object(setup.timeline, "frame", wraps=setup.timeline.frame) as cut:
            code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("This is your screen", out)
        self.assertEqual(cut.call_args.args[4], [pairing.load(self.dirs).client])

    def mode_of_the_first_picture(self, there=None):
        """Run the setup as far as its first picture, and return the mode of that file.
        `there` is the mode of a file that has the picture's name before the setup runs."""
        picture = self.dirs.state / f"acme-ltd-{clock_time(NOW + 3, '%Y%m%dT%H%M%S')}.jpg"
        if there is not None:
            picture.write_bytes(b"what was there before")
            picture.chmod(there)
        self.clock.after(200, lambda: self.deliver(NOW + 3, picture=False))
        with mock.patch.object(setup.timeline, "frame", return_value=b"\xff\xd8 a picture"):
            code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"This is your screen as it was recorded at "
                      f"{clock_time(NOW + 3, '%H:%M:%S')}: {picture}", out)
        self.assertEqual(picture.read_bytes(), b"\xff\xd8 a picture")
        return oct(stat.S_IMODE(picture.stat().st_mode))

    @unittest.skipUnless(os.name == "posix", "the mode bits of a file mean nothing on Windows")
    def test_the_first_picture_is_written_for_its_owner_alone(self):
        """A picture of the screen is recorded content, as the one is that `jobos server
        frame` writes."""
        self.assertEqual(self.mode_of_the_first_picture(), "0o600")

    @unittest.skipUnless(os.name == "posix", "the mode bits of a file mean nothing on Windows")
    def test_the_first_picture_is_for_its_owner_alone_where_a_file_was_open_to_others(self):
        self.assertEqual(self.mode_of_the_first_picture(there=0o664), "0o600")

    def test_the_wait_for_the_first_recording_ends_by_itself(self):
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (0, ""), "the recorder records, which was achieved")
        self.assertEqual(self.clock.now, T0 + 720, "two minutes after the second named end")
        self.assertInOrder(out, ["The first recording has not arrived", "`jobos client status`",
                                 "`jobos server timeline acme-ltd`",
                                 "What you may need afterward"])
        self.assertNotIn("This is your screen", out)
        self.assertEqual(list(self.dirs.state.glob("*.jpg")), [])

    def test_a_recording_of_another_computer_is_not_this_computers_first(self):
        self.add_jobs(("acme", "Acme Ltd"))
        store = self.records()
        other, _ = store.pair(store.invite("acme"), "tower", "linux")
        # It begins after this setup did, and it is the other computer's all the same.
        self.clock.after(100, lambda: self.deliver(NOW + 3, client=other.id, picture=False))
        code, out, err = self.first_run(job="acme", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.clock.now, T0 + 600 + setup.DELIVERY_SECONDS)
        self.assertIn("The first recording has not arrived", out)
        self.assertNotRegex(out, "This is your screen|The first recording has arrived",
                            "nothing was shown, and nothing was tried")
        self.assertEqual(list(self.dirs.state.glob("*.jpg")), [])

    def test_an_older_recording_of_this_computer_is_not_the_first_of_this_setup(self):
        """What an earlier pairing for the same job left in the ring goes to the server
        under the new pairing. This setup did not record it, were it a second old."""
        self.clock.after(100, lambda: self.deliver(NOW - 1, picture=False))
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.clock.now, T0 + 600 + setup.DELIVERY_SECONDS)
        self.assertIn("The first recording has not arrived", out)
        self.assertNotRegex(out, "This is your screen|The first recording has arrived",
                            "nothing was shown, and nothing was tried")

    def test_recordings_of_an_earlier_pairing_that_cannot_be_moved_end_the_setup(self):
        """The server has made the pairing by then, and is told that it has ended. This
        computer is not paired, and a recorder that was started all the same would have
        nothing to record for."""
        root = pairing.ring_dir(self.dirs)
        root.mkdir(parents=True)
        left = root / ring.segment_name("v", T0)
        left.write_bytes(ring.CLUSTER + os.urandom(1996))
        pairing.recorded_for_file(self.dirs).write_text(
            json.dumps({"server": "http://192.0.2.10:8760", "job": "globex"}), encoding="utf-8")
        # Nothing can be moved to a directory that cannot be made.
        client_run.set_aside_dir(self.dirs).write_text("in the way", encoding="utf-8")
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual(code, 1)
        self.assertIn("could not be moved out of the ring", err)
        self.assertIn("This computer was not paired.", err)
        self.assertEqual(self.starts.roles, ["server"], "the recorder is not started")
        self.assertIsNone(pairing.load(self.dirs))
        [made] = self.records().clients()
        self.assertIsNotNone(made.left_at, "the server made the pairing and knows it has ended")
        self.assertTrue(left.exists(), "and the recording is where it was")
        self.assertNotIn("afterward", out, "no summary of what was not done")

    def test_a_pairing_that_cannot_be_saved_ends_the_setup(self):
        """The disk is full by the time the pairing is saved: its first file is written, and
        the next is not. The server has made the pairing by then, and is told that it has
        ended."""
        write = files.write_json

        def full(path, value, private=False):
            if Path(path) == pairing.recorded_for_file(self.dirs):
                raise OSError(errno.ENOSPC, "No space left on device", str(path))
            return write(path, value, private=private)

        with mock.patch.object(files, "write_json", full):
            code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", err)
        said = err.strip().splitlines()
        self.assertEqual(len(said), 2, err)
        self.assertTrue(said[0].startswith("jobos: the pairing could not be saved ([Errno 28] "
                                           "No space left on device: "), err)
        self.assertIn("This computer was not paired.", said[0])
        self.assertTrue(said[1].startswith("jobos: this computer is not paired"), err)
        self.assertEqual(self.starts.roles, ["server"], "the recorder is not started")
        self.assertIsNone(pairing.load(self.dirs))
        self.assertFalse(pairing.settings_file(self.dirs).exists())
        [made] = self.records().clients()
        self.assertIsNotNone(made.left_at, "the server made the pairing and knows it has ended")
        self.assertNotIn("afterward", out, "no summary of what was not done")

    def test_a_recording_that_no_picture_can_be_cut_from_is_said_to_be_one(self):
        # Its entry is in the index, and the file is not in the archive.
        self.clock.after(200, lambda: self.deliver(NOW + 3, picture=False))
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertInOrder(out, ["no picture could be cut from it", "jobos client status"])
        self.assertEqual(list(self.dirs.state.glob("*.jpg")), [])

    def test_ctrl_c_ends_the_waiting_and_leaves_the_recorder_running(self):
        def ctrl_c():
            raise KeyboardInterrupt

        self.clock.after(30, ctrl_c)
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.clock.now, NOW + 30)
        self.assertInOrder(out, ["The waiting has ended. The recorder goes on recording.",
                                 "`jobos server frame acme-ltd`", "jobos client status"])
        self.assertEqual(self.starts.roles, ["server", "client"], "nothing was asked to stop")
        status = json.loads((pairing.ring_dir(self.dirs) / "status.json").read_text())
        self.assertEqual(status["video"]["state"], "running")
        self.assertIsNotNone(pairing.load(self.dirs))
        self.assertFalse(pairing.paused_flag(self.dirs).exists())

    def test_without_wait_the_first_recording_is_not_waited_for(self):
        code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.clock.now, NOW)
        self.assertEqual(self.person.progressed, [])
        self.assertInOrder(out, [
            "JobOS makes a short first recording now, and closes one every 5 minutes on the clock "
            "after that.", "`jobos server frame acme-ltd`", "jobos client status"])

    def test_without_autostart_the_two_commands_are_named_and_waited_for(self):
        # A person needs longer to start a program than the system does: more than a minute.
        self.clock.after(90, self.serve)
        self.clock.after(200, self.recorder)
        code, out, err = self.first_run(job="Acme Ltd", yes=True, autostart=False, wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.starts.roles, [], "nothing is installed that starts at login")
        self.assertInOrder(out, [
            "    jobos server run", f"Waiting for the server to answer at {self.url}.",
            "This computer is paired for Acme Ltd: ", "    jobos client run",
            "Waiting for the recorder to record.",
            "The recorder is recording the screen and the sound.",
            "The JobOS server runs for as long as `jobos server run` runs in its terminal. "
            "Nothing starts it at login.",
            "The recorder runs for as long as `jobos client run` runs in its terminal. "
            "Nothing starts it at login."])
        self.assertEqual(self.clock.now, NOW + 200)

    def test_a_server_and_a_recorder_that_run_already_are_not_started_again(self):
        self.serve()
        self.recorder()
        code, out, err = self.first_run(job="Acme Ltd", yes=True, autostart=False, wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((self.starts.roles, self.clock.now), ([], NOW))
        self.assertInOrder(out, [f"The JobOS server answers at {self.url}.",
                                 "The recorder runs already.",
                                 "The JobOS server ran already", "The recorder ran already"])
        self.assertNotIn("    jobos server run", out)
        self.assertNotIn("    jobos client run", out)

    def test_a_server_that_runs_already_is_not_asked_about(self):
        self.serve()
        code, out, err = self.first_run(["On this computer", "Acme Ltd", None], wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.starts.roles, ["client"])
        self.assertIn("The JobOS server ran already", out)

    def test_a_recorder_that_runs_already_is_not_named_to_be_started_by_hand(self):
        self.recorder()
        code, out, err = self.first_run([None, "No"], job="Acme Ltd", wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.starts.roles, ["server"])
        self.assertInOrder(out, ["The recorder runs already.", "The recorder ran already"])
        self.assertNotIn("    jobos client run", out)

    def test_a_port_where_nothing_listens_is_asked_and_does_not_answer(self):
        flow = setup.Setup(Person([], True), self.starts)
        flow.dirs, flow.url = self.dirs, self.url
        self.assertIs(ASKS(flow), False)

    def test_a_server_that_nobody_starts_ends_the_setup(self):
        code, out, err = self.first_run(job="Acme Ltd", yes=True, autostart=False)
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("jobos: "), err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertIn(f"no server answers at {self.url}", err)
        self.assertIn("`jobos server run`", err)
        self.assertEqual(self.clock.now, NOW + setup.BY_HAND_SECONDS)
        self.assertIsNone(pairing.load(self.dirs))
        self.assertNotIn("afterward", out, "no summary of what was not done")
        self.assertFalse(server_run.store_path(self.dirs).exists(),
                         "looking for jobs makes no records where there are none")

    def test_an_address_to_listen_on_that_is_none_ends_the_setup(self):
        (self.dirs.config / "server.json").write_text(json.dumps({"listen": "somewhere"}),
                                                      encoding="utf-8")
        code, _, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("jobos: an address to listen on is HOST:PORT"), err)
        self.assertEqual(self.starts.roles, [])

    def test_a_server_that_goes_away_before_the_pairing_ends_the_setup(self):
        def away(owner, slug):
            raise setup.Unreachable(f"{self.url} did not answer: it went away")

        with mock.patch.object(setup._Owner, "invite", away):
            code, _, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual(code, 1)
        self.assertEqual(err, f"jobos: {self.url} did not answer: it went away\n")
        self.assertIsNone(pairing.load(self.dirs))
        self.assertEqual(self.starts.roles, ["server"], "no recorder without a pairing")

    def test_a_server_that_was_started_and_does_not_answer_ends_the_setup(self):
        self.starts.forgets.add("server")
        code, _, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("jobos: the server was started and does not answer at "
                                       f"{self.url}"), err)
        self.assertEqual(self.clock.now, NOW + setup.WAIT_SECONDS)
        self.assertEqual(self.starts.roles, ["server"])
        self.assertIsNone(pairing.load(self.dirs))

    def test_a_server_of_another_account_on_the_port_is_no_server_of_this_one(self):
        other = self.tmp / "another"
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(other)}):
            theirs = paths.prepare(paths.dirs())
        (theirs.config / "server.json").write_text(
            json.dumps({"listen": f"127.0.0.1:{self.port}"}), encoding="utf-8")
        self.serve(theirs)
        code, _, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual(code, 1)
        # It holds a token of its own and not this account's, so it is sent nothing.
        self.assertTrue(err.startswith(f"jobos: {running.no_proof('127.0.0.1', self.port)} "),
                        err)
        self.assertIsNone(pairing.load(self.dirs))
        self.assertEqual(self.records(theirs).jobs(), [], "nothing was added there")

    def test_the_owner_token_goes_to_no_listener_that_does_not_show_that_it_holds_it(self):
        """Another program may listen where the server of this computer would, and answer
        as a JobOS server does when the setup asks whether one runs."""
        for name, how in STRANGERS.items():
            with self.subTest(answer=name):
                stand_in = StandIn(self, how)
                self.port, self.url = stand_in.port, f"http://127.0.0.1:{stand_in.port}"
                (self.dirs.config / "server.json").write_text(
                    json.dumps({"listen": f"127.0.0.1:{self.port}"}), encoding="utf-8")
                self.served = True      # something listens, and the setup asks it itself
                code, out, err = self.first_run(job="Acme Ltd", yes=True)
                self.assertEqual(code, 1)
                self.assertTrue(err.startswith(
                    f"jobos: {running.no_proof('127.0.0.1', self.port)} "), err)
                self.assertNotIn(f"The JobOS server answers at {self.url}.", out)
                self.assertEqual(stand_in.credentials(), [])
                self.assertEqual(stand_in.requests(),
                                 [("GET", "/v1/health"), ("GET", "/v1/owner/proof")])
                self.assertIsNone(pairing.load(self.dirs))
                self.assertEqual(self.starts.roles, [], "no recorder without a pairing")
                self.assertNotIn("afterward", out, "no summary of what was not done")

    def test_where_nothing_starts_a_role_at_login_the_command_is_named_instead(self):
        self.starts.refuses = {
            "server": setup.Unsupported("This login has no service manager of its own."),
            "client": setup.Failed("The service manager answered: no such unit.")}
        self.clock.after(90, self.serve)
        self.clock.after(200, self.recorder)
        code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.starts.roles, ["server", "client"])
        self.assertInOrder(out, [
            "This login has no service manager of its own.", "    jobos server run",
            "The service manager answered: no such unit.", "    jobos client run",
            "The recorder is recording the screen and the sound.",
            "The JobOS server runs for as long as", "The recorder runs for as long as"])
        self.assertEqual(self.clock.now, NOW + 200)

    def test_an_offer_to_start_at_login_can_be_declined(self):
        self.clock.after(20, self.serve)
        self.clock.after(40, self.recorder)
        code, out, err = self.first_run(["On this computer", "Acme Ltd", "No", "No"], wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.starts.roles, [])
        self.assertInOrder(out, ["    jobos server run", "    jobos client run",
                                 "Nothing starts it at login.", "Nothing starts it at login."])
        self.assertEqual(self.person.questions[2:], [
            "Start the JobOS server now and at every login?",
            "Start the recorder now and at every login?"])

    def test_what_is_started_unasked_is_said_before_it_is_started(self):
        _, out, _ = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertInOrder(out, ["Starting the JobOS server, now and at every login.",
                                 "The server is started", "Pairing this computer for Acme Ltd.",
                                 "This computer is paired for Acme Ltd: ",
                                 "Starting the recorder, now and at every login.",
                                 "The client is started"])

    def test_the_jobs_the_server_has_are_offered_with_a_new_one(self):
        self.add_jobs(("acme", "Acme Ltd"), ("globex", "Globex"))
        code, out, err = self.first_run(["On this computer", "Globex (globex)", None, None],
                                    wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertInOrder(out, ["Acme Ltd (acme)", "Globex (globex)", "A new job."])
        self.assertEqual(pairing.load(self.dirs).job, {"slug": "globex", "name": "Globex"})
        self.assertEqual([job["slug"] for job in self.records().jobs()], ["acme", "globex"])
        self.assertNotIn("short name is", out, "nothing is made up for a job that exists")

    def test_a_new_job_can_be_added_beside_the_ones_the_server_has(self):
        self.add_jobs(("acme", "Acme Ltd"))
        code, _, err = self.first_run(["On this computer", "A new job.", "Globex", None, None],
                                  wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(pairing.load(self.dirs).job, {"slug": "globex", "name": "Globex"})
        self.assertEqual([job["slug"] for job in self.records().jobs()], ["acme", "globex"])

    def test_pressing_enter_takes_the_first_of_the_jobs_the_server_has(self):
        self.add_jobs(("acme", "Acme Ltd"), ("globex", "Globex"))
        code, _, _ = self.first_run(["On this computer", None, None, None], wait=False)
        self.assertEqual(code, 0)
        self.assertEqual(pairing.load(self.dirs).job["slug"], "acme")

    def test_a_name_whose_short_name_a_job_has_already_means_that_job(self):
        self.add_jobs(("acme-ltd", "Acme Ltd"))
        code, out, err = self.first_run(job="ACME  ltd", yes=True, wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([(job["slug"], job["name"]) for job in self.records().jobs()],
                         [("acme-ltd", "Acme Ltd")])
        self.assertEqual(pairing.load(self.dirs).job["name"], "Acme Ltd")
        self.assertIn("acme-ltd already (Acme Ltd)", out)

    def test_a_name_that_gives_no_short_name_is_asked_for_again(self):
        code, out, err = self.first_run(["On this computer", "!!!", "Acme Ltd", None, None],
                                    wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("No short name can be made", out)
        self.assertEqual(pairing.load(self.dirs).job["slug"], "acme-ltd")

    def test_a_job_option_that_gives_no_short_name_is_wrong_usage(self):
        code, out, err = self.first_run(job="!!!", yes=True)
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("jobos: "), err)
        self.assertIn("!!!", err)
        self.assertEqual(self.starts.roles, [])

    def test_a_name_whose_short_name_the_records_refuse_is_asked_for_again(self):
        """The records refuse the names that Windows keeps for its devices as a job's short
        name. The setup says so where it takes the name, and not after it has started a
        server that refuses the job."""
        code, out, err = self.first_run(["On this computer", "Con", "Acme Ltd", None, None],
                                        wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertInOrder(out, [
            "A job cannot have the short name con: Windows keeps that name for a device, and "
            "a job's recordings are kept in a directory of that name.",
            "The job's short name is acme-ltd."])
        self.assertNotIn("short name is con", out)
        self.assertEqual(len([question for question in self.person.questions
                              if question.startswith("What is the job called?")]), 2)
        self.assertEqual(pairing.load(self.dirs).job, {"slug": "acme-ltd", "name": "Acme Ltd"})
        self.assertEqual([job["slug"] for job in self.records().jobs()], ["acme-ltd"])

    def test_a_job_option_that_the_records_refuse_is_asked_about_where_somebody_can_answer(self):
        code, out, err = self.first_run(["Acme Ltd", None, None], job="Con", wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertInOrder(out, ["A job cannot have the short name con: Windows keeps that "
                                 "name for a device", "The job's short name is acme-ltd."])
        self.assertTrue(self.person.questions[0].startswith("What is the job called?"),
                        self.person.questions)
        self.assertEqual(pairing.load(self.dirs).job["slug"], "acme-ltd")

    def test_a_job_option_that_the_records_refuse_is_wrong_usage_where_nobody_can_answer(self):
        """It ends as a job option that gives no short name does: before anything is said
        or started, and here before any records are made."""
        for options in ({"terminal": False}, {"yes": True}):
            with self.subTest(options):
                code, out, err = self.first_run(job="Con", **options)
                self.assertEqual(err, "jobos: a job cannot have the short name con: Windows "
                                      "keeps that name for a device, and a job's recordings "
                                      "are kept in a directory of that name. Give the job "
                                      "another name with --job.\n")
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(self.starts.roles, [])
                self.assertEqual(self.person.questions, [])
                self.assertFalse(server_run.store_path(self.dirs).exists())

    def job_with_the_name_of_a_device(self):
        """Records that hold a job of such a name, as a JobOS from before the rule made it."""
        self.add_jobs(("acme", "Acme Ltd"))
        raw = sqlite3.connect(server_run.store_path(self.dirs))
        raw.execute("INSERT INTO jobs (slug, name, created_at) VALUES ('con', 'Con', 9.0)")
        raw.commit()
        raw.close()

    def test_a_job_that_has_such_a_name_already_is_recorded_for_as_before(self):
        """The records refuse a new job of such a name, and leave one that they hold as it
        is: a computer can still be paired for it."""
        self.job_with_the_name_of_a_device()
        code, out, err = self.first_run(["On this computer", "A new job.", "Con", None, None],
                                        wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("There is a job with the short name con already (Con).", out)
        self.assertNotIn("A job cannot have", out)
        self.assertEqual(pairing.load(self.dirs).job, {"slug": "con", "name": "Con"})

    def test_nor_is_its_name_refused_as_an_option_where_nobody_can_answer(self):
        self.job_with_the_name_of_a_device()
        code, out, err = self.first_run(job="Con", yes=True, wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("There is a job with the short name con already (Con).", out)
        self.assertEqual(pairing.load(self.dirs).job, {"slug": "con", "name": "Con"})

    def test_with_yes_or_without_a_terminal_every_offer_is_taken_as_its_default(self):
        root = self.hermes_is_installed()
        self.needs.append(needs.Need("xdpyinfo", False, "it tells whether the display answers"))
        code, out, err = self.first_run(terminal=False, job="Acme Ltd", wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.person.questions, [])
        self.assertEqual(self.starts.roles, ["server", "client"], "started at login")
        self.assertEqual(len(self.checked), 1, "gone on without what is missing")
        self.assertFalse((root / "calls.txt").exists(), "and Hermes is left as it is")
        self.assertIn("jobos hermes install acme-ltd", out)

    def test_where_nobody_can_answer_and_no_option_does_the_usage_is_printed(self):
        for options in ({"terminal": False}, {"yes": True}, {"terminal": False, "wait": False,
                                                              "autostart": False}):
            with self.subTest(options):
                code, out, err = self.first_run(**options)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("usage: jobos setup\n", err)
                self.assertIn("jobos setup --job NAME [--words] [--yes] [--no-autostart] "
                              "[--no-wait]", err)
                self.assertIn('jobos setup --join "SERVER CODE" [--name NAME] [--yes] '
                              "[--no-autostart]", err)
                self.assertIn("\njobos: ", err)
                self.assertEqual(self.person.questions, [])
                self.assertEqual(self.starts.roles, [])

    def test_what_is_missing_is_shown_as_check_shows_it_and_can_be_checked_again(self):
        missing = needs.Need("xdpyinfo", False, "it tells whether the display answers; the "
                                                 "package x11-utils brings it")
        self.needs.append(missing)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(["client", "check"])
        shown = out.getvalue().splitlines()[1:]
        self.assertIn("xdpyinfo", shown[0])
        self.checked.clear()

        def installs_it():
            self.needs[-1] = needs.Need("xdpyinfo", True, "/usr/bin/xdpyinfo")
            return "check again"

        code, out, err = self.first_run([installs_it, None, None], job="Acme Ltd", wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertInOrder(out, shown + ["This computer has what the recorder needs.",
                                         "This computer is paired for Acme Ltd: "])
        self.assertEqual(out.count("xdpyinfo"), 1, "only what is missing is shown")
        self.assertEqual(len(self.checked), 2)

    def test_the_setup_goes_on_without_what_is_missing_when_told_to(self):
        self.needs.append(needs.Need("xdpyinfo", False, "it tells whether the display answers"))
        code, out, err = self.first_run(["Go on without", None, None], job="Acme Ltd", wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(self.checked), 1)
        self.assertIn("1 of 2 missing.", out)
        self.assertNotIn("has what the recorder needs", out)
        self.assertEqual(self.starts.roles, ["server", "client"],
                         "the recorder is started all the same")

    def test_recorder_settings_that_cannot_be_read_end_the_setup(self):
        settings = self.dirs.config / "recorder.json"
        settings.write_text("[1, 2]", encoding="utf-8")
        code, _, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith(f"jobos: cannot read {settings}"), err)
        self.assertEqual(self.starts.roles, [])

    def test_a_computer_that_is_paired_is_left_as_it_is(self):
        made = pairing.Pairing(server="http://192.0.2.10:8760", client="c_0123456789ab",
                               token="a token", job={"slug": "acme", "name": "Acme Ltd"})
        pairing.save(self.dirs, made)
        self.recorder()
        self.starts.entries.add("client")

        def files_here():
            return {str(path): path.read_bytes() for path in self.home.rglob("*")
                    if path.is_file()}

        before = files_here()
        for options in ({}, {"job": "Globex", "yes": True},
                        {"join": f"{self.url} AAAA-AAAA-AAAA", "terminal": False}):
            with self.subTest(options):
                code, out, err = self.first_run(**options)
                self.assertEqual((code, err), (0, ""))
                self.assertInOrder(out, ["is for Acme Ltd", "http://192.0.2.10:8760",
                                         "There is nothing to set up.",
                                         "`jobos client status`"])
                self.assertEqual(self.person.questions, [])
        self.assertEqual(self.starts.roles, [])
        self.assertEqual(self.checked, ["linux"] * 3, "to name what is missing")
        self.assertEqual(pairing.load(self.dirs), made)
        self.assertEqual(files_here(), before)

    def test_a_recorder_that_does_not_record_says_why_and_the_setup_ends_all_the_same(self):
        self.gate = "locked"
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.clock.now, NOW + setup.WAIT_SECONDS,
                         "a minute for the recorder, and no waiting for a recording")
        self.assertInOrder(out, ["The recorder runs. The screen is locked, so nothing is "
                                 "recorded.", "`jobos client check`",
                                 "jobos client status", "jobos client pause"])
        self.assertNotIn("arrives", out)
        self.assertEqual(self.person.progressed, [])
        self.assertIsNotNone(pairing.load(self.dirs), "what was achieved stays")

    def test_the_recorder_is_waited_for_until_it_has_written_a_picture(self):
        """The writers of a recorder run from the moment their programs are started. The
        first picture may be written much later, and nothing is recorded until then."""
        self.picture = -1
        self.clock.after(20, lambda: setattr(self, "picture", 0))
        self.clock.after(40, lambda: setattr(self, "picture", 181_000))
        code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.clock.now, NOW + 40, "until the picture was there, and no longer")
        self.assertInOrder(out, ["Waiting for the recorder to record.",
                                 "The recorder is recording the screen and the sound.",
                                 "`jobos server frame acme-ltd`"])
        self.assertNotIn("no picture of the screen", out)

    def test_a_recorder_that_writes_no_picture_in_its_minute_is_not_said_to_record(self):
        self.picture = -1
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.clock.now, NOW + setup.WAIT_SECONDS,
                         "the minute a recorder has, and no waiting for a recording")
        self.assertInOrder(out, ["Waiting for the recorder to record.",
                                 "The recorder has started, and no picture of the screen has "
                                 "been written yet.", "`jobos client status` says later",
                                 "What you may need afterward"])
        self.assertNotIn("is recording", out)
        self.assertNotIn("arrives", out)
        self.assertEqual(self.person.progressed, [])

    def test_a_recorder_that_does_not_come_up_is_said_not_to_run(self):
        self.starts.forgets.add("client")
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.clock.now, NOW + setup.WAIT_SECONDS,
                         "a minute to come up, and none to record for a recorder that is away")
        # The setup has installed the entry that starts the recorder at login and has started it.
        # It says what `jobos client status` says then, and names no command that it has run.
        self.assertEqual(out.count("The client was started, says the stand-in.\n"), 2)
        self.assertNotIn("The recorder has not run yet.", out)
        self.assertNotIn("Start it with", out)

    def test_a_recorder_that_was_to_be_started_by_hand_is_said_to_start_with_run(self):
        """The setup installed no entry for the recorder, so nothing but `jobos client run`
        starts it. What the setup did itself decides the command, and the system is not
        asked."""
        code, out, err = self.first_run([None, "No"], job="Acme Ltd")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.starts.roles, ["server"], "no entry for the recorder")
        self.assertIn("The recorder has not run yet. Start it with: jobos client run\n", out)
        self.assertNotIn("jobos client autostart on", out)

    def test_hermes_is_offered_where_it_is_installed_and_given_the_job_on_a_yes(self):
        root = self.hermes_is_installed()
        code, out, err = self.first_run([None, None, "Yes"], job="Acme Ltd", wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("recordings of Acme Ltd", self.person.questions[-1])
        self.assertTrue((root / "plugins" / "jobos" / "plugin.yaml").is_file())
        self.assertIn("config set plugins.entries.jobos.settings.job acme-ltd\n",
                      (root / "calls.txt").read_text(encoding="utf-8"))
        self.assertInOrder(out, ["The Hermes agent at", "jobos client status"])

    def test_pressing_enter_at_the_offer_leaves_hermes_as_it_is(self):
        root = self.hermes_is_installed()
        code, out, _ = self.first_run([None, None, None], job="Acme Ltd", wait=False)
        self.assertEqual(code, 0)
        self.assertFalse((root / "calls.txt").exists())
        self.assertFalse((root / "plugins").exists())
        self.assertIn("jobos hermes install acme-ltd", out)

    def test_where_nobody_is_asked_the_command_for_later_says_what_it_is_for(self):
        """The offer is not shown then, so nothing before the line says it."""
        self.hermes_is_installed()
        code, out, _ = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual(code, 0)
        self.assertNotIn("Hermes Agent is installed on this computer.", out)
        self.assertIn("\nTo give a Hermes agent the recordings later: jobos hermes install "
                      "acme-ltd\n", out)

    def test_without_hermes_the_command_for_later_is_named(self):
        code, out, _ = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual(code, 0)
        self.assertInOrder(out, ["Hermes Agent is installed", "jobos hermes install acme-ltd",
                                 "jobos client status"])


class WhereTheSystemHasToBeAsked(Computer):
    """Wayland and macOS let no program see the screen before the person has allowed it."""

    def setUp(self):
        super().setUp()
        self.gate = "consent_needed"

    def test_on_wayland_the_dialog_is_explained_and_asked_for(self):
        code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.allowed, ["consent_needed"], "asked once, while it was needed")
        self.assertInOrder(out, ["The client is started", "The desktop has to be asked",
                                 "its dialog for sharing the screen",
                                 "The stand-in for the system allows the recording.",
                                 "The recorder is recording the screen and the sound."])
        self.assertNotIn("macOS", out)

    def test_the_dialog_does_not_come_before_the_person_has_read_what_it_is(self):
        """It covers the terminal, and GNOME's names no program."""
        def enter():
            self.assertEqual(self.allowed, [], "the dialog is there already")
            return ""

        with mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "GNOME"}):
            code, out, err = self.first_run([None, None, enter], job="Acme Ltd", wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.person.questions[2], "Press Enter to see the dialog:")
        self.assertInOrder(out, [
            'GNOME\'s says "An app wants to share your screen", and that app is JobOS: choose the '
            "whole screen there, if it is not chosen yet, and click Share.\nPress Enter",
            "The stand-in for the system allows the recording."])
        self.assertEqual(self.allowed, ["consent_needed"])

    def test_the_dialog_is_explained_in_the_words_of_the_desktop_that_shows_it(self):
        with mock.patch.object(dialog, "before_it", return_value="How it looks here."), \
                mock.patch.object(client_cli, "_allow", side_effect=self.allow) as asked:
            _, out, _ = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertInOrder(out, ["and remembers the answer. How it looks here.\n",
                                 "The stand-in for the system allows the recording."])
        self.assertTrue(asked.call_args.args[0].explained)

    def test_on_macos_its_questions_are_explained_and_asked_for(self):
        code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False, system="darwin")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.allowed, ["consent_needed"])
        self.assertEqual(self.checked, ["darwin"])
        self.assertInOrder(out, ["macOS has to be asked",
                                 "The stand-in for the system allows the recording.",
                                 "The recorder is recording the screen and the sound."])
        self.assertNotIn("desktop", out)

    def test_a_person_who_does_not_allow_it_is_asked_once_and_told_how_to_be_asked_again(self):
        self.allows = False
        code, out, err = self.first_run(job="Acme Ltd", yes=True, system="darwin")
        self.assertEqual(code, 0)
        self.assertEqual(self.allowed, ["consent_needed"])
        self.assertIn("the dialog was closed", err)
        self.assertIn("The recorder runs, but macOS does not let it record the screen. To allow "
                      "the screen, run `jobos client allow` at the Mac. macOS asks about it only "
                      "once: ", out)
        self.assertEqual(self.clock.now, NOW,
                         "no waiting for a recorder that waits for the person")

    def test_the_time_the_person_takes_to_answer_is_not_the_recorders(self):
        def allow(args):
            self.clock.sleep(240)       # four minutes at the dialog
            self.recorder_says = None   # and the recorder needs a moment after the answer
            self.clock.after(30, lambda: self.recorder("recording"))
            return 0

        with mock.patch.object(client_cli, "_allow", allow):
            code, out, _ = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual(code, 0)
        self.assertIn("The recorder is recording the screen and the sound.", out)
        self.assertEqual(self.clock.now, NOW + 270)


class WithAServerOnAnotherComputer(Computer):
    """The recordings go to a server that runs elsewhere, here under a second JOBOS_HOME."""

    def setUp(self):
        super().setUp()
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / "server")}):
            self.server_dirs = paths.prepare(paths.dirs())
        (self.server_dirs.config / "server.json").write_text(
            json.dumps({"listen": f"127.0.0.1:{self.port}"}), encoding="utf-8")
        self.serve(self.server_dirs)
        store = self.records(self.server_dirs)
        store.add_job("acme", "Acme Ltd")
        self.code = store.invite("acme")

    def test_the_pasted_line_pairs_this_computer_and_the_recorder_is_started(self):
        hermes_home = self.hermes_is_installed()
        line = f"jobos client join {self.url} {self.code}"
        with mock.patch.object(connect, "able", side_effect=AssertionError):
            code, out, err = self.first_run(["On a JobOS server on another computer", line, None])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.starts.roles, ["client"], "this computer is no server")
        paired = pairing.load(self.dirs)
        self.assertEqual((paired.server, paired.job["slug"]), (self.url, "acme"))
        self.assertFalse(server_run.store_path(self.dirs).exists(), "and keeps no records")
        self.assertInOrder(out, [
            "`jobos server invite JOB`", f"Pairing this computer with {self.url}.",
            "This computer is paired for Acme Ltd: ", "The client is started",
            "The recorder is recording the screen and the sound.",
            "The words on the screens and in calls are read on the server's computer: `jobos "
            "words` says there whether they are.\n",
            "An AI agent looks into the recordings on the server's computer, with `jobos hermes "
            "install acme` for Hermes Agent, and with `jobos connect acme` for another one.\n",
            "The recorder starts at every login.", "jobos client status", "jobos client pause",
            "On the server", "jobos server timeline acme"])
        self.assertEqual(self.clock.now, NOW, "the first recording is the server's to show")
        self.assertEqual(out.count("Hermes"), 1, "one sentence, and no offer")
        self.assertFalse((hermes_home / "calls.txt").exists(),
                         "this computer has no server for its own Hermes to ask")
        self.assertNotIn("jobos server invite acme", out)
        self.assertEqual(len(self.person.questions), 3, self.person.questions)

    def test_the_sentence_about_the_server_names_its_timeline_and_its_page(self):
        code, out, err = self.first_run([None],
                                        join=f"jobos client join {self.url} {self.code}")
        self.assertEqual((code, err), (0, ""))
        self.assertIn(
            "On the server, `jobos server timeline acme` shows when the job was recorded, "
            "and `jobos server page` shows the recordings of a day in a browser.",
            " ".join(out.split()))

    def test_no_browser_is_opened_here(self):
        """The page of that server opens there."""
        with mock.patch.object(setup, "_browser_has_a_window", return_value=True):
            code, out, err = self.first_run([None],
                                            join=f"jobos client join {self.url} {self.code}")
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("your browser", out)

    def test_a_line_that_is_not_the_line_is_asked_for_again(self):
        code, out, err = self.first_run(["another computer", "which line?",
                                     f"  {self.url}   {self.code} ", None])
        self.assertEqual((code, err), (0, ""))
        self.assertIn("That is not the line", out)
        self.assertEqual(pairing.load(self.dirs).job["slug"], "acme")

    def test_the_line_is_taken_with_the_command_or_without(self):
        self.assertEqual(setup.pairing_line("jobos client join http://192.0.2.10:8760 AB-CD"),
                         ("http://192.0.2.10:8760", "AB-CD"))
        self.assertEqual(setup.pairing_line("  https://jobos.example.com\tAB-CD\n"),
                         ("https://jobos.example.com", "AB-CD"))
        for text in ("", "jobos client join", "http://192.0.2.10:8760", "AB-CD",
                     "tower AB-CD", "http://192.0.2.10:8760 AB CD",
                     "jobos server invite acme"):
            self.assertIsNone(setup.pairing_line(text), text)

    def test_the_join_option_answers_where_the_recordings_go(self):
        code, _, err = self.first_run([None], join=f"jobos client join {self.url} {self.code}",
                                  name="laptop")
        self.assertEqual((code, err), (0, ""))
        [client] = self.records(self.server_dirs).clients()
        self.assertEqual((client.name, client.job), ("laptop", "acme"))
        self.assertEqual(self.person.questions, ["Start the recorder now and at every login?"])

    def test_a_join_option_that_is_not_the_line_is_wrong_usage(self):
        code, out, err = self.first_run(join="tower", yes=True)
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("jobos: "), err)
        self.assertIn("--join", err)
        self.assertEqual(self.starts.roles, [])

    def test_a_code_the_server_refuses_ends_the_setup(self):
        code, out, err = self.first_run(join=f"{self.url} AAAA-AAAA-AAAA", yes=True)
        self.assertEqual(code, 1)
        self.assertIn("jobos: this pairing code is unknown, used or expired", err)
        self.assertIn("is not paired", err)
        self.assertIsNone(pairing.load(self.dirs))
        self.assertEqual(self.starts.roles, [], "no recorder for a computer that is not paired")
        self.assertNotIn("afterward", out, "no summary of what was not done")

    def test_a_server_that_does_not_answer_ends_the_setup(self):
        code, _, err = self.first_run(join=f"http://127.0.0.1:{free_port()} {self.code}", yes=True)
        self.assertEqual(code, 1)
        self.assertIn("did not answer", err)
        self.assertIsNone(pairing.load(self.dirs))
        self.assertEqual(self.starts.roles, [])

    def test_recordings_made_for_an_earlier_pairing_are_set_aside_as_join_does(self):
        root = pairing.ring_dir(self.dirs)
        root.mkdir(parents=True)
        (root / ring.segment_name("v", T0)).write_bytes(ring.CLUSTER + os.urandom(1996))
        pairing.recorded_for_file(self.dirs).write_text(
            json.dumps({"server": "http://192.0.2.10:8760", "job": "globex"}), encoding="utf-8")
        code, out, err = self.first_run(join=f"{self.url} {self.code}", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("1 recording (2.0 KB) that was made for globex and never sent was moved "
                      "to", out)
        self.assertEqual(ring.list_segments(root), [])

    def test_of_recordings_that_were_kept_when_jobos_was_taken_off_it_says_who_has_them(self):
        """`jobos uninstall` leaves the notes with them."""
        root = pairing.ring_dir(self.dirs)
        root.mkdir(parents=True)
        for number in range(2):
            (root / ring.segment_name("v", T0 + 300 * number)).write_bytes(
                ring.CLUSTER + os.urandom(1996))
        pairing.recorded_for_file(self.dirs).write_text(
            json.dumps({"server": self.url, "job": "acme"}), encoding="utf-8")
        there = ring.list_segments(root)[0]
        client_run.uploaded_file(self.dirs).write_text(
            json.dumps({there.name: uploader._mark(there)}), encoding="utf-8")
        pairing.keep(self.dirs)
        code, out, err = self.first_run(join=f"{self.url} {self.code}", yes=True)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("2 recordings (4.0 KB) that were made for acme were moved to "
                      f"{client_run.set_aside_dir(self.dirs)}: 1 that a server has, and 1 that "
                      "was never sent. Nothing there is sent to this server.\n", out)
        self.assertEqual(ring.list_segments(root), [])


class CommandLine(Computer):
    """`jobos setup` as a command: its options, and the real terminal's place in it."""

    def setUp(self):
        super().setUp()
        # The command reads the real clock, so the stand-in recorder writes by it too.
        self.clock.now = time.time()

    def run_command(self, *words, stdin=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(setup, "Starter", lambda: self.starts), \
                mock.patch.object(sys, "stdin", stdin or io.StringIO("")):
            try:
                code = cli.main(list(words))
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def test_setup_is_a_command_of_jobos(self):
        waits = []
        # The command's clock is the real one, so a wait would be one of five real minutes.
        with mock.patch.object(setup.Setup, "first_recording",
                               lambda first_run: waits.append(first_run.wait)):
            code, out, err = self.run_command("setup", "--job", "Acme Ltd", "--yes",
                                              "--no-wait")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(waits, [False])
        self.assertEqual(self.starts.roles, ["server", "client"])
        self.assertEqual(pairing.load(self.dirs).job["slug"], "acme-ltd")
        self.assertIn("jobos client status", out)

    def test_the_options_reach_the_setup(self):
        made = []

        class Noted:
            def __init__(self, terminal, starter, **options):
                made.append((type(terminal), starter, options))

            def run(self):
                return 7

            def where_to_type(self):
                pass

        with mock.patch.object(setup, "Setup", Noted):
            self.assertEqual(self.run_command("setup")[0], 7)
            self.run_command("setup", "--job", "Acme Ltd", "--yes", "--no-autostart",
                             "--no-wait", "--name", "laptop", "--words")
            self.run_command("setup", "--join", "http://192.0.2.10:8760 AB-CD")
            self.run_command("setup", "--join", "jobos", "client", "join",
                             "http://192.0.2.10:8760", "AB-CD", "--yes")
        plain = {"job": None, "join": None, "name": None, "yes": False, "autostart": True,
                 "wait": True, "words": False}
        self.assertEqual([options for _, _, options in made], [
            plain,
            {"job": "Acme Ltd", "join": None, "name": "laptop", "yes": True,
             "autostart": False, "wait": False, "words": True},
            dict(plain, join="http://192.0.2.10:8760 AB-CD"),
            dict(plain, join="jobos client join http://192.0.2.10:8760 AB-CD", yes=True)])
        self.assertEqual({(kind, starter) for kind, starter, _ in made},
                         {(setup.Terminal, self.starts)})

    def test_its_help_shows_the_three_ways_to_run_it(self):
        code, out, _ = self.run_command("setup", "--help")
        self.assertEqual(code, 0)
        self.assertIn("usage: jobos setup\n", out)
        self.assertIn("jobos setup --job NAME [--words] [--yes] [--no-autostart] [--no-wait]\n",
                      out)
        self.assertIn('jobos setup --join "SERVER CODE" [--name NAME] [--yes] '
                      "[--no-autostart]\n", out)
        self.assertIn("setup", self.run_command("--help")[1])

    def test_input_that_is_no_terminal_gets_the_usage_and_no_question(self):
        code, out, err = self.run_command("setup")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("usage: jobos setup", err)
        self.assertEqual(self.starts.roles, [])
        self.assertIsNone(pairing.load(self.dirs))

    def test_a_job_and_a_server_elsewhere_are_not_given_together(self):
        code, _, err = self.run_command("setup", "--job", "acme", "--join", "http://tower AB-CD")
        self.assertEqual(code, 2)
        self.assertIn("not allowed with", err)

    def test_a_setup_that_is_left_at_a_question_ends_with_one_line(self):
        for leaving in (KeyboardInterrupt, EOFError):
            class Leaves(Person):
                def choose(self, question, choices, default=0):
                    raise leaving

            with self.subTest(leaving), mock.patch.object(setup, "Terminal", Leaves):
                code, out, err = self.run_command("setup")
                self.assertEqual(code, 1)
                self.assertIn("JobOS records the screen", out)
                self.assertTrue(err.strip().startswith("jobos: "), err)
                self.assertEqual(len(err.strip().splitlines()), 1, err)
                self.assertIn("`jobos setup`", err)
                self.assertEqual(self.starts.roles, [])

    def test_records_that_a_newer_jobos_wrote_end_the_setup_with_one_line(self):
        """The setup reads the server's records for the jobs before it starts anything. A
        file of a newer schema is refused, and the setup says so as the server's own
        commands do."""
        self.add_jobs(("acme", "Acme Ltd"))
        raw = sqlite3.connect(server_run.store_path(self.dirs))
        raw.execute("UPDATE meta SET value = ? WHERE key = 'schema'",
                    (str(server_store.SCHEMA + 1),))
        raw.commit()
        raw.close()
        code, out, err = self.run_command("setup", "--job", "acme", "--yes")
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("jobos: "), err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertNotIn("Traceback", err)
        self.assertIn(f"has schema {server_store.SCHEMA + 1}", err)
        self.assertIn("a newer JobOS wrote it", err)
        self.assertEqual(self.starts.roles, [], "nothing was started")
        self.assertIsNone(pairing.load(self.dirs))
        self.assertNotIn("afterward", out, "no summary of what was not done")

    def test_records_that_are_refused_at_a_later_step_end_the_setup_the_same_way(self):
        """The records are opened again where the first recording is waited for."""
        refusal = server_store.StoreError("schema", "the records are of a newer JobOS")

        def refused(first_run):
            raise refusal

        with mock.patch.object(setup.Setup, "first_recording", refused):
            code, out, err = self.run_command("setup", "--job", "Acme Ltd", "--yes")
        self.assertEqual((code, err), (1, "jobos: the records are of a newer JobOS\n"))
        self.assertEqual(self.starts.roles, ["server", "client"], "it came as far as the wait")


class Tty(io.StringIO):
    def isatty(self):
        return True


class TheTerminal(unittest.TestCase):
    """The real terminal, with a keyboard that the test types on."""

    def setUp(self):
        # How wide the terminal is, is asked of the system, and the answer is that of
        # whatever runs the tests. A stand-in answers: 80 columns, or what a test sets.
        self.columns = 80
        size = mock.patch.object(shutil, "get_terminal_size",
                                 lambda *fallback: os.terminal_size((self.columns, 24)))
        size.start()
        self.addCleanup(size.stop)

    def typing(self, *lines):
        typed = iter(lines)
        self.prompts = []

        def read(prompt=""):
            self.prompts.append(prompt)
            return next(typed)

        return mock.patch("builtins.input", read)

    def test_a_choice_is_made_by_its_number_or_by_enter(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.typing("", "2", " 1 "):
            terminal = setup.Terminal()
            chosen = [terminal.choose("Which one?", ["The first.", "The second."], 1),
                      terminal.choose("Which one?", ["The first.", "The second."]),
                      terminal.choose("Which one?", ["The first.", "The second."], 1)]
        self.assertEqual(chosen, [1, 1, 0])
        self.assertEqual(out.getvalue().splitlines()[:4],
                         ["", "Which one?", "  1  The first.", "  2  The second."])
        self.assertEqual(self.prompts, ["Your choice [2]: ", "Your choice [1]: ",
                                        "Your choice [2]: "])

    def test_what_is_no_number_of_a_choice_is_asked_for_again(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.typing("yes", "0", "3", "-1", "²", "2"):
            chosen = setup.Terminal().choose("Which one?", ["The first.", "The second."])
        self.assertEqual(chosen, 1)
        self.assertEqual(len(self.prompts), 6)
        self.assertEqual(out.getvalue().count("Type a number from 1 to 2"), 5)

    def test_a_line_is_given_without_the_blanks_around_it(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.typing("  Acme Ltd  "):
            self.assertEqual(setup.Terminal().line("Its name:"), "Acme Ltd")
        self.assertEqual(self.prompts, ["Its name: "])
        self.assertEqual(out.getvalue(), "\n", "a blank line sets the question apart")

    @unittest.skipUnless(os.name == "posix", "a terminal of POSIX")
    def test_what_was_typed_before_a_question_is_there_answers_none(self):
        """As an Enter, or two of them, while the first recording is waited for."""
        import pty

        screen, keys = pty.openpty()
        self.addCleanup(os.close, screen)
        with open(keys, encoding="utf-8") as typed, mock.patch.object(sys, "stdin", typed), \
                contextlib.redirect_stdout(io.StringIO()):

            def read(_prompt=""):
                os.write(screen, b"2\n")
                return typed.readline()

            terminal = setup.Terminal()
            for asks in (lambda: terminal.choose("Which one?", ["The first.", "The second."]),
                         lambda: terminal.line("Its number:")):
                os.write(screen, b"\n\n1")
                with mock.patch("builtins.input", read):
                    self.assertIn(asks(), (1, "2"))

    def test_the_same_on_windows(self):
        waiting = ["\r", "\r", "1"]
        console = types.SimpleNamespace(kbhit=lambda: bool(waiting), getwch=lambda: waiting.pop(0))
        with mock.patch.dict(sys.modules, {"msvcrt": console}), \
                mock.patch.object(setup.os, "name", "nt"), mock.patch.object(sys, "stdin", Tty()):
            setup.Terminal()._forget_what_was_typed()
        self.assertEqual(waiting, [])

    def test_an_input_that_is_no_terminal_or_does_not_answer_ends_nothing(self):
        for stdin in (None, io.StringIO("1\n"), Tty("1\n")):
            with self.subTest(stdin), mock.patch.object(sys, "stdin", stdin):
                setup.Terminal()._forget_what_was_typed()
                self.assertEqual(stdin and stdin.read(), stdin and "1\n")

    def test_only_a_terminal_can_be_asked(self):
        for stdin, asked in ((Tty(), True), (io.StringIO(), False), (None, False)):
            with self.subTest(stdin), mock.patch.object(sys, "stdin", stdin):
                self.assertIs(setup.Terminal().interactive(), asked)

    def test_progress_replaces_its_line_on_a_terminal(self):
        out = Tty()
        with contextlib.redirect_stdout(out):
            terminal = setup.Terminal()
            terminal.progress("three minutes")
            terminal.progress("a minute")
            terminal.say("It is here.")
            terminal.say("Done.")
        self.assertEqual(out.getvalue(), "\rthree minutes\ra minute     \r" + " " * 79
                         + "\rIt is here.\nDone.\n")

    def test_an_empty_progress_removes_the_line_and_the_next_one_begins_in_its_place(self):
        out = Tty()
        with contextlib.redirect_stdout(out):
            terminal = setup.Terminal()
            terminal.progress("three")
            terminal.progress("")
            terminal.say("Done.")
        self.assertEqual(out.getvalue(), "\rthree\r     \rDone.\n")

    def test_progress_cuts_a_line_that_is_wider_than_the_terminal(self):
        """A carriage return takes the cursor to the start of the row it is in. A line that
        reaches the last column has wrapped into a second row, and the line after it would
        replace that row alone: every second would leave a row behind. So a window of 40
        columns gets 39 characters, and a text that is shorter gets all of its own."""
        self.columns = 40
        wide = "The next recording is closed in 3 min 13 s, and more is said after that."
        out = Tty()
        with contextlib.redirect_stdout(out):
            terminal = setup.Terminal()
            terminal.progress(wide)
            terminal.progress("a minute")
            terminal.say("It is here.")
        self.assertEqual(out.getvalue(), "\r" + wide[:39] + "\r" + "a minute".ljust(39)
                         + "\r" + " " * 39 + "\rIt is here.\n")
        self.assertEqual(len(wide[:39]), 39, "the text was longer than the window is wide")

    def test_progress_cuts_the_blanks_that_cover_the_line_before_as_well(self):
        """The window was made narrower after a line was written. The blanks that are to
        cover that line are written as far as the window reaches now."""
        out = Tty()
        with contextlib.redirect_stdout(out):
            terminal = setup.Terminal()
            terminal.progress("The next recording is closed in 3 min 13 s, and more is said.")
            self.columns = 40
            terminal.progress("a minute")
        self.assertEqual(out.getvalue().rpartition("\r")[2], "a minute".ljust(39))

    def test_progress_is_not_shown_where_a_line_cannot_be_replaced(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            terminal = setup.Terminal()
            terminal.progress("three minutes")
            terminal.say("It is here.")
        self.assertEqual(out.getvalue(), "It is here.\n")


class WhatTheWaitSays(unittest.TestCase):
    """The line that the wait for the first recording shows, at every second."""

    def test_no_line_is_longer_than_a_terminal_of_80_columns_can_replace(self):
        """A line that fills all 80 columns has wrapped, so 79 characters are the most that
        such a terminal shows in a row and replaces."""
        kinds = set()
        for hour in range(24):      # every hour of a day, those of two digits among them
            for second in range(ring.PERIOD):
                line = setup._waiting(T0 + hour * 3600 + second)
                self.assertLessEqual(len(line), 79, line)
                kinds.add(re.sub("[0-9]", "0", line))
        self.assertEqual(len(kinds), 2, "the half minute after an end, and the countdown")


class StartingARole(unittest.TestCase):
    """The setup's own way to start a role, against a stand-in for `jobos.autostart`."""

    def setUp(self):
        self.asked = []
        self.answer = "The server starts at every login."
        module = types.ModuleType("jobos.autostart")

        class Unsupported(Exception):
            pass

        class Failed(Exception):
            pass

        def on(role, asks):
            self.asked.append(role)
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer

        module.Unsupported, module.Failed, module.on = Unsupported, Failed, on
        self.module = module
        # In both places a module is found in, so that the real one is never reached.
        for patch in (mock.patch.dict(sys.modules, {"jobos.autostart": module}),
                      mock.patch.object(jobos, "autostart", module, create=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_role_is_started_through_the_autostart_module(self):
        self.assertEqual(setup.Starter().start("server"), "The server starts at every login.")
        self.assertEqual(setup.Starter().start("client"), "The server starts at every login.")
        self.assertEqual(self.asked, ["server", "client"])

    def test_what_the_module_refuses_is_raised_as_the_setup_knows_it(self):
        for theirs, ours in ((self.module.Unsupported, setup.Unsupported),
                             (self.module.Failed, setup.Failed)):
            with self.subTest(ours):
                self.answer = theirs("A sentence that says why.")
                with self.assertRaises(ours) as raised:
                    setup.Starter().start("client")
                self.assertEqual(str(raised.exception), "A sentence that says why.")


class WhatTheStatusSays(unittest.TestCase):
    def test_a_status_file_that_is_missing_or_holds_no_status_says_nothing(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"JOBOS_HOME": tmp}):
            first_run = setup.Setup(Person(), None)
            first_run.dirs = paths.prepare(paths.dirs())
            file = pairing.ring_dir(first_run.dirs) / "status.json"
            file.parent.mkdir()
            self.assertEqual(first_run.status(), {}, "no file")
            for text in ("[1, 2]", '{"video": {"sta', "\xff\xfe"):
                file.write_bytes(text.encode("latin-1"))
                self.assertEqual(first_run.status(), {}, text)
            file.write_text('{"video": {"state": "running"}}', encoding="utf-8")
            self.assertEqual(first_run.status(), {"video": {"state": "running"}})
            file.unlink()
            file.mkdir()
            self.assertEqual(first_run.status(), {}, "something else by that name")

    def status(self, **more):
        status = {"written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW)),
                  "video": {"state": "running"}, "audio": {"state": "running"},
                  "capture": {"gate": "recording", "error": ""}}
        status.update(more)
        return status

    def test_a_recorder_records_exactly_where_status_says_that_it_does(self):
        cases = [self.status(), self.status(video={"state": "idle"}),
                 self.status(audio={"state": "idle"}),
                 self.status(capture={"gate": "locked"}),
                 self.status(capture={"gate": "consent_needed"}),
                 self.status(capture={"error": "a fault that is over"}),
                 self.status(written_at="2026-03-14T09:00:00Z"),
                 self.status(written_at=None),
                 self.status(video={"state": "stopped"}, audio={"state": "stopped"}),
                 self.status(capture=None, signal=":0"), self.status(capture=None, signal=""),
                 {}, None, [1, 2]]
        for status in cases:
            with self.subTest(status):
                said = describe.lines(status, NOW + 5)[0]
                self.assertEqual(setup.records(status, NOW + 5),
                                 said == "The recorder is recording the screen and the sound.")
        self.assertTrue(setup.records(cases[0], NOW + 5))
        self.assertEqual([setup.records(status, NOW + 5) for status in cases[1:]],
                         [False, False, False, False, True, False, False, False, True, False,
                          False, False, False])

    def test_a_recorder_does_not_record_before_it_has_written_a_picture(self):
        def wrote(size, **more):
            return self.status(video={"state": "running", "newest_bytes": size}, **more)

        cases = [wrote(-1), wrote(0), wrote(1), wrote(250_000),
                 wrote(250_000, audio={"state": "running", "newest_bytes": -1}),
                 # An older recorder does not tell the size, and is judged as it was.
                 self.status(), wrote(None), wrote("much")]
        for status in cases:
            with self.subTest(status):
                said = describe.lines(status, NOW + 5)[0]
                self.assertEqual(setup.records(status, NOW + 5),
                                 said == "The recorder is recording the screen and the sound.")
        self.assertEqual([setup.records(status, NOW + 5) for status in cases],
                         [False, False, True, True, True, True, True, True])


class ShortNames(unittest.TestCase):
    def test_a_short_name_is_made_from_what_the_job_is_called(self):
        for name, short in (
                ("Acme Ltd", "acme-ltd"), ("ACME", "acme"), ("acme-ltd", "acme-ltd"),
                ("  Globex   Corporation  ", "globex-corporation"),
                ("Project 42", "project-42"), ("3D Shop", "3d-shop"),
                ("R&D: Phase #2!", "r-d-phase-2"), ("--acme--", "acme"),
                ("Ünïcödé Wïdgets", "unicode-widgets"),
                ("Acme ø 7", "acme-7"), ("Acme²", "acme2"),
                ("", ""), ("   ", ""), ("!!!", ""), ("øø", ""),
                ("a" * 80, "a" * 63), ("a" * 62 + " b c", "a" * 62),
                ("!" + "a" * 80, "a" * 63)):
            with self.subTest(name):
                self.assertEqual(setup.short_name(name), short)
                if short:
                    self.assertRegex(short, server_store._SLUG, "the server takes it")


if __name__ == "__main__":
    unittest.main()
