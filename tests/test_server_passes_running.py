"""The server runs the passes that its settings name: how a pass is made, run and run again,
what a broken one costs, and how a server ends beside one that does not.

`Served` starts a real server, in a thread of this process, for the stand-in packages of
`tests.test_server_passes`. `Again` runs the thread's work of one pass on a clock of its own."""

import hashlib
import http.client
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import types
import unittest
import weakref
from pathlib import Path
from unittest import mock

from jobos import files, ring
from jobos.server import passes, retention, run, running
from jobos.server.store import Store
from tests import test_server_passes as registered

ROOT = Path(__file__).resolve().parent.parent
T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period

LIMIT = 60
"""Seconds a test waits at most for what is due soon."""

STAND_IN = '''"""A stand-in for the module of a package that registers passes.

What it does it notes in files beside itself, one line each time: `imported`, `made`, `saw`,
`hung`, `asked` and `ended`. The file `mode`, where there is one, says what goes wrong.
"""
import http.client
import json
import socket
import stat
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

here = Path(__file__).parent
noting = threading.Lock()


def note(name, *what):
    # One line at a time. Two passes are made at the same moment, each in a thread of its
    # own, and Windows can write two lines that are added to a file at once over each other.
    with noting, open(here / name, "a", encoding="utf-8") as notes:
        notes.write(json.dumps(what) + "\\n")


def mode():
    try:
        return (here / "mode").read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


note("imported", __name__)


class Pass:
    """Notes every recording that arrives, with what its file holds."""

    def __init__(self, context):
        note("made", context.name, context.options, str(context.directory),
             stat.S_IMODE(context.directory.stat().st_mode), context.ffmpeg)
        self.context = context

    def run(self, stop):
        if mode() == "running fails":
            raise RuntimeError("the disk is full")
        last = 0
        while not stop.is_set():
            for row in self.context.arrived(last):
                last = row["arrival"]
                note("saw", row["job"], row["name"], last, row["path"].read_text())
            stop.wait(0.02)
        # As a pass that still has something to look up when the server ends.
        time.sleep(0.2)
        note("ended", len(self.context.jobs()))


class Asking:
    """Asks the server what its owner can: reads the meetings of `acme` and writes them into a
    note of that job. It asks for the first time when it is made."""

    def __init__(self, context):
        self.server, self.token = urlsplit(context.server), context.owner_token
        note("asked", self.ask("GET", "/v1/owner/jobs")[0])

    def ask(self, method, path, body=None):
        connection = http.client.HTTPConnection(self.server.netloc, timeout=60)
        try:
            connection.request(method, path, body and json.dumps(body),
                               {"Authorization": f"Bearer {self.token}"})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def run(self, stop):
        status, found = self.ask("GET", "/v1/owner/jobs/acme/meetings")
        heard = ", ".join(meeting["id"] for meeting in found["meetings"])
        note("asked", status, self.ask("POST", "/v1/owner/jobs/acme/notes", {
            "kind": "fact", "title": "Meetings so far", "text": heard})[0])
        stop.wait()
        # Without the token: whatever listens here from now on is not known.
        while True:
            try:
                socket.create_connection((self.server.hostname, self.server.port), 5).close()
            except OSError:
                note("ended", "nothing listens")
                return
            time.sleep(0.02)


class Hanging:
    """Does not return when it is told to, but only once the file `go` is there."""

    def __init__(self, context):
        pass

    def run(self, stop):
        note("hung")
        while not (here / "go").exists():
            time.sleep(0.02)


class Choosy:
    def __init__(self, context):
        raise ValueError("the option `every`\\n  is not set.")


class Quitting:
    def __init__(self, context):
        sys.exit("no license")


class Still:
    """No pass: it cannot be run."""

    run = "later"

    def __init__(self, context):
        pass


def nothing(context):
    return None


WORD = "not something to call"
'''


def package(name):
    return f"The pass {name} of the package {registered.PACKAGE} 1.0"


def begins(record):
    """The first line of what the log has of it. The code follows that an error came through."""
    return record.getMessage().partition("\n")[0]


class Served(registered.Case):
    """A real server for a home in a temporary place. The jobs `acme` and `globex` have a
    paired computer each."""

    def setUp(self):
        super().setUp()
        self.configure({})
        store = Store(run.store_path(self.dirs))
        self.tokens = {}
        for job in ("acme", "globex"):
            store.add_job(job)
            _, self.tokens[job] = store.pair(store.invite(job), "laptop", "linux")
        store.close()

    def add(self, **entries):
        """Install the stand-in package with these entries; `_` stands for a hyphen."""
        self.packages.add(entries={name.replace("_", "-"): f"stand_in_pass:{value}"
                                   for name, value in entries.items()},
                          modules={"stand_in_pass": STAND_IN})

    def serve(self, *names, **settings):
        """Start a server with these settings and, where there are any, these passes in
        them. It ends with the test at the latest."""
        self.configure(({"passes": dict.fromkeys(names, {})} if names else {}) | settings)
        self.stop, ready = threading.Event(), threading.Event()
        self.server = threading.Thread(target=run.serve, args=(self.dirs,), kwargs={
            "listen": "127.0.0.1:0", "stop": self.stop, "ready": ready})
        self.server.start()
        self.addCleanup(self.server.join, LIMIT)
        self.addCleanup(self.stop.set)
        self.assertTrue(ready.wait(LIMIT))

    def end(self):
        """End the server as the command `jobos server stop` does, and see it end."""
        self.stop.set()
        self.server.join(LIMIT)
        self.assertFalse(self.server.is_alive(), "the server did not end")
        self.assertFalse((self.dirs.state / "server.json").exists())

    def ask(self, method, path, body=None, headers=None):
        """One request to the server. Returns `(status, answer)`."""
        port = json.loads((self.dirs.state / "server.json").read_text())["port"]
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=LIMIT)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def deliver(self, job, start, data=b"a recording", track="v", ended=None):
        """Deliver one segment, as the uploader of the job's computer does. Its name."""
        name = ring.segment_name(track, start)
        headers = {"Authorization": f"Bearer {self.tokens[job]}",
                   "Content-Range": f"bytes 0-{len(data) - 1}/{len(data)}",
                   "X-JobOS-SHA256": hashlib.sha256(data).hexdigest()}
        if ended is not None:
            headers["X-JobOS-Ended"] = str(ended)
        self.assertEqual(self.ask("PUT", f"/v1/segments/{name}", data, headers)[0], 201)
        return name

    def until(self, holds, what):
        deadline = time.monotonic() + LIMIT
        while not holds():
            self.assertLess(time.monotonic(), deadline, f"in vain waited for {what}")
            time.sleep(0.01)

    def notes(self, name):
        """The lines that the stand-in noted under this name, as lists."""
        return [json.loads(line) for line in self.packages.notes(name)]

    def running(self):
        """The names of the threads that run passes now."""
        return sorted(thread.name for thread in threading.enumerate()
                      if thread.name.startswith("jobos-pass-"))


class Serving(Served):
    def test_a_pass_sees_a_recording_that_is_delivered_while_the_server_runs(self):
        self.add(stand_in="Pass")
        early = "2026-03-14T10:15 of globex"
        self.serve("stand-in")
        self.until(lambda: self.notes("made"), "the pass to be made")
        first = self.deliver("globex", T0, early.encode())
        self.until(lambda: self.notes("saw"), "the pass to see the first delivery")
        second = self.deliver("acme", T0, b"the same period of acme")
        self.until(lambda: len(self.notes("saw")) > 1, "the pass to see the second one")
        self.assertEqual(self.running(), ["jobos-pass-stand-in"])
        with self.assertNoLogs("jobos.server.passes"):
            self.end()
        self.assertEqual(self.notes("saw"), [["globex", first, 1, early],
                                             ["acme", second, 2, "the same period of acme"]])
        self.assertEqual(self.notes("ended"), [[2]],
                         "the records are open until the pass has returned")
        self.assertEqual(self.running(), [])
        # It was made once, and its directory was there already.
        [[name, options, directory, mode, _]] = self.notes("made")
        self.assertEqual((name, options, directory),
                         ("stand-in", {}, str(self.dirs.data / "passes" / "stand-in")))
        if os.name == "posix":
            self.assertEqual(mode, 0o700)

    def test_a_pass_is_given_its_own_options_and_the_servers_ffmpeg(self):
        self.add(stand_in="Pass", other="Pass")
        self.serve(ffmpeg=sys.executable, passes={"stand-in": {"every": 5}, "other": {"a": []}})
        self.until(lambda: len(self.notes("made")) == 2, "both passes to be made")
        self.end()
        ffmpeg = shutil.which(sys.executable)
        self.assertEqual(sorted([name, options, found] for name, options, *_, found in
                                self.notes("made")),
                         [["other", {"a": []}, ffmpeg], ["stand-in", {"every": 5}, ffmpeg]])

    def test_a_pass_reads_the_meetings_and_writes_a_note_that_the_owner_finds(self):
        store = Store(run.store_path(self.dirs))
        [laptop] = [client for client in store.clients() if client.job == "acme"]
        [meeting] = store.set_meetings("acme", laptop.id, T0, [
            {"start": T0, "end": T0 + 900, "sound": "0" * 64}])["added"]
        store.close()
        self.add(asking="Asking")
        self.serve("asking")
        self.until(lambda: len(self.notes("asked")) == 2, "the pass to write its note")
        self.assertEqual(self.notes("asked"), [[200], [200, 201]],
                         "the server answered from when the pass was made")
        owner = {"Authorization": f"Bearer {run.owner_token(self.dirs)}"}
        [found] = self.ask("GET", "/v1/owner/jobs/acme/notes", headers=owner)[1]["notes"]
        whole = self.ask("GET", f"/v1/owner/jobs/acme/notes/{found['id']}", headers=owner)[1]
        self.assertEqual([whole["note"][what] for what in ("kind", "title", "text")],
                         ["fact", "Meetings so far", meeting])
        with self.assertNoLogs("jobos.server.passes"):
            self.end()
        self.assertEqual(self.notes("ended"), [["nothing listens"]],
                         "the listener ends before the passes have")

    def test_the_address_is_the_one_that_a_program_on_this_computer_reaches(self):
        """As the server's commands have it: every address is none that can be asked."""
        real, addresses = run.listener, []

        def start(*given):
            addresses.extend(one for one in given if str(one).startswith("http"))
            return []

        def bound_to(host):
            def listener(service, *_):
                server = real(service, "127.0.0.1", 0)
                server.server_address = (host, 8760)
                return server
            return listener

        for host, reached in (("127.0.0.1", "127.0.0.1"), ("0.0.0.0", "127.0.0.1"),
                              ("127.0.0.2", "127.0.0.2")):
            addresses.clear()
            with self.subTest(host=host), mock.patch.object(run, "listener", bound_to(host)), \
                    mock.patch.object(passes, "start", start):
                self.serve("stand-in")
                self.end()
                self.assertEqual(addresses, [f"http://{reached}:8760"])

    def test_a_pass_that_raises_is_run_again_and_the_listener_answers_meanwhile(self):
        self.add(stand_in="Pass")
        self.packages.mode("running fails")
        with mock.patch.object(passes, "PAUSE", 0.01), \
                self.assertLogs("jobos.server", "WARNING") as logged:
            self.serve("stand-in")
            self.until(lambda: len(self.notes("made")) > 2, "the pass to be made a third time")
            self.assertEqual(self.ask("GET", "/v1/health")[0], 200)
            name = self.deliver("acme", T0)
            self.assertEqual(self.notes("saw"), [])
            self.packages.mode("")
            self.until(lambda: self.notes("saw"), "the pass to run again")
            self.end()
        self.assertEqual(self.notes("saw"), [["acme", name, 1, "a recording"]])
        self.assertEqual(len(logged.records), len(self.notes("made")) - 1)
        for record in logged.records:
            self.assertTrue(begins(record).startswith(f"{package('stand-in')} failed. "))
            self.assertTrue(begins(record).endswith(" RuntimeError, raised at:"))

    def test_a_server_that_ends_between_two_runs_does_not_wait_for_the_second(self):
        self.add(stand_in="Pass")
        self.packages.mode("running fails")
        with mock.patch.object(passes, "PAUSE", 300.0), mock.patch.object(run, "ENDING", 5.0), \
                self.assertLogs("jobos.server", "WARNING") as logged:
            self.serve("stand-in")
            self.until(lambda: logged.records, "the pass to fail")
            self.end()
        self.assertEqual([begins(record) for record in logged.records],
                         [f"{package('stand-in')} failed. It is tried again in 300 seconds. "
                          "RuntimeError, raised at:"])
        self.assertEqual(self.running(), [])

    def test_without_the_setting_nothing_is_read_imported_or_started(self):
        self.add(stand_in="Pass")
        for start, settings in ((T0, {}), (T0 + 300, {"passes": {}})):
            with self.subTest(settings=settings), mock.patch.object(
                    passes, "registered", side_effect=AssertionError("the group was read")):
                self.serve(**settings)
                self.deliver("acme", start)
                self.assertEqual(self.running(), [])
                self.end()
        self.assertEqual(self.notes("imported"), [])
        self.assertNotIn("stand_in_pass", sys.modules)
        self.assertFalse((self.dirs.data / "passes").exists())

    def test_a_pass_that_the_settings_do_not_name_is_not_imported(self):
        self.add(stand_in="Pass")
        self.packages.add("jobos-pass-other", entries={"other": "stand_in_other:Pass"},
                          modules={"stand_in_other": STAND_IN})
        self.serve("stand-in")
        self.until(lambda: self.notes("made"), "the pass to be made")
        self.assertEqual(self.running(), ["jobos-pass-stand-in"])
        self.end()
        self.assertEqual(self.notes("imported"), [["stand_in_pass"]])

    def test_a_broken_pass_costs_one_sentence_and_neither_the_server_nor_another_pass(self):
        self.add(stand_in="Pass", absent="Absent", choosy="Choosy", quitting="Quitting",
                 still="Still", nothing="nothing", word="WORD", twice="Pass")
        self.packages.add("jobos-pass-other", entries={"damaged": "stand_in_damaged:Pass",
                                                       "twice": "stand_in_damaged:Pass"},
                          modules={"stand_in_damaged": "raise SystemExit('no model')"})
        names = ("absent", "choosy", "damaged", "minutes", "nothing", "quitting", "still",
                 "twice", "word", "stand-in")
        lacks = "is no pass: what its entry point gave has no method `run`."
        sentences = [
            f"{package('absent')} could not be loaded: AttributeError: module 'stand_in_pass' has "
            "no attribute 'Absent'.",
            f"{package('choosy')} could not be made: ValueError: the option `every` is not set.",
            "The pass damaged of the package jobos-pass-other 1.0 could not be loaded: "
            "SystemExit: no model.",
            f"{package('nothing')} {lacks}",
            f"{package('quitting')} could not be made: SystemExit: no license.",
            f"{package('still')} {lacks}",
            f"{package('word')} could not be made: TypeError: 'str' object is not callable.",
            "The setting `passes` names 'minutes', and no pass is registered under that name: "
            "there are absent, choosy, damaged, nothing, quitting, stand-in, still and word. "
            f"{registered.AGAIN}",
            "The setting `passes` names 'twice'. The name twice is registered more than once, by "
            f"jobos-pass-other 1.0 and {registered.PACKAGE} 1.0, so it is used from none of them. "
            "Uninstall all but one."]
        with self.assertLogs("jobos.server", "WARNING") as logged:
            self.serve(*names)
            name = self.deliver("acme", T0)
            self.until(lambda: self.notes("saw") and self.running() == ["jobos-pass-stand-in"],
                       "the pass that is whole to run, and every other to be given up")
            self.end()
        self.assertEqual(sorted(record.getMessage() for record in logged.records),
                         sorted(sentences))
        self.assertEqual(self.notes("saw"), [["acme", name, 1, "a recording"]])

    def test_a_group_that_cannot_be_read_costs_the_passes_and_not_the_server(self):
        self.add(stand_in="Pass")
        with mock.patch.object(passes, "registered", return_value=([], registered.UNREAD)), \
                self.assertLogs("jobos.server", "WARNING") as logged:
            self.serve("stand-in")
            self.assertEqual(self.ask("GET", "/v1/health")[0], 200)
            self.end()
        self.assertEqual([record.getMessage() for record in logged.records], [registered.UNREAD])
        self.assertEqual(self.notes("imported"), [])

    def test_the_passes_are_started_after_what_the_server_does_by_itself(self):
        started = []

        def start(*given):
            started.append({thread.name for thread in threading.enumerate()})
            return []

        with mock.patch.object(passes, "start", start):
            self.serve("stand-in", keep_video_days=30)
            self.end()
        self.assertEqual(len(started), 1)
        self.assertLessEqual({"keep", "jobos-meetings"}, started[0])


class Ending(Served):
    """A server that ends beside a pass that does not."""

    def hang(self):
        """Serve a pass that goes on when it is told to end, and one that ends."""
        self.add(hanging="Hanging", stand_in="Pass")
        self.addCleanup(self.release)
        self.serve("hanging", "stand-in")
        self.until(lambda: self.notes("hung") and self.notes("made"), "both passes to run")

    def release(self):
        (self.packages.root / "go").touch()
        for thread in threading.enumerate():
            if thread.name == "jobos-pass-hanging":
                thread.join(LIMIT)

    def test_a_pass_that_does_not_return_is_named_and_the_server_ends_without_it(self):
        with mock.patch.object(run, "ENDING", 3.0), \
                self.assertLogs("jobos.server", "WARNING") as logged:
            self.hang()
            self.end()
        self.assertEqual([record.getMessage() for record in logged.records], [
            f"{package('hanging')} has not ended, and the server ends without it."])
        self.assertEqual(self.notes("ended"), [[2]], "the other pass ended in time")
        self.assertEqual(self.running(), ["jobos-pass-hanging"])

    def test_nor_does_it_keep_the_process_alive(self):
        self.add(hanging="Hanging")
        self.configure({"passes": {"hanging": {}}})
        code = ("import sys; from jobos import cli; from jobos.server import run; "
                "run.ENDING = 1.0; "
                "sys.exit(cli.main(['server', 'run', '--listen', '127.0.0.1:0']))")
        log = self.packages.root / "server.log"
        with open(log, "wb") as out:
            process = subprocess.Popen([sys.executable, "-B", "-c", code], cwd=ROOT,
                                       stdin=subprocess.DEVNULL, stdout=out, stderr=out)
        self.addCleanup(process.wait, LIMIT)
        self.addCleanup(process.kill)
        self.until(lambda: self.notes("hung"), "the pass to run")
        self.assertTrue(running.stop(self.dirs), "the server still says that it runs")
        try:
            status = process.wait(LIMIT / 3)
        except subprocess.TimeoutExpired:
            status = "the process goes on"
        said = log.read_text(encoding="utf-8")
        self.assertEqual(status, 0, said)
        self.assertIn(f"{package('hanging')} has not ended, and the server ends without it.", said)

    def test_the_passes_have_the_seconds_that_the_deletion_of_old_video_leaves(self):
        """All of them were told to end at the same moment, so the seconds are not theirs one
        after the other. What starts the server gives it a minute to end."""
        waited = []

        class Keeper:
            def join(self, timeout):
                waited.append(timeout)
                time.sleep(0.2)

        with mock.patch.object(retention, "start", lambda *given: Keeper()), \
                mock.patch.object(passes, "join", lambda threads, seconds: waited.append(seconds)):
            self.serve()
            self.end()
        self.assertEqual((len(waited), waited[0]), (2, 30.0))
        self.assertLess(waited[1], 29.9)
        self.assertGreater(waited[1], 0.0)

    def test_of_several_passes_that_do_not_return_all_together_are_waited_for_so_long(self):
        now, waited = [1000.0], []

        class Hung:
            def __init__(self, name, ends=False):
                self.who, self.ends = name, ends

            def join(self, timeout):
                waited.append(timeout)
                now[0] += 0.0 if self.ends else timeout

            def is_alive(self):
                return not self.ends

        with mock.patch.object(passes, "time", types.SimpleNamespace(monotonic=lambda: now[0])), \
                self.assertLogs("jobos.server.passes", "WARNING") as logged:
            passes.join([Hung("one"), Hung("two"), Hung("three", ends=True)], 30.0)
            passes.join([], 30.0)
            passes.join([Hung("four")], -1.0)
        self.assertEqual(waited, [30.0, 0.0, 0.0, 0.0])
        self.assertEqual([record.getMessage() for record in logged.records], [
            f"{name} has not ended, and the server ends without it."
            for name in ("one", "two", "four")])


class Time:
    """A clock that stands still but for what a test adds and what is waited."""

    def __init__(self):
        self.now, self.waited = 1000.0, []

    def __call__(self):
        return self.now

    def wait(self, seconds):
        self.waited.append(seconds)
        self.now += seconds
        if len(self.waited) > 50:
            raise AssertionError("the pass is made again without an end")


class Again(unittest.TestCase):
    """A pass whose run ends while the server goes on, on a clock of its own."""

    WHO = "The pass stand-in of the package jobos-pass-stand-in 1.0"

    def setUp(self):
        self.time, self.stop, self.made = Time(), threading.Event(), []

    def through(self, make):
        """Do the whole work of the thread for the pass that `make` makes."""
        entry = types.SimpleNamespace(name="stand-in", source="jobos-pass-stand-in 1.0",
                                      point=types.SimpleNamespace(load=lambda: make))
        passes.Runner(entry, lambda: f"context {len(self.made) + 1}", self.stop, self.time,
                      self.time.wait).run()

    def runs(self, *lasting, ending=lambda: None):
        """A pass whose runs last so many seconds each and end by `ending`. The run after
        the last of them ends with the server."""
        case = self

        class Pass:
            def __init__(self, context):
                case.made.append(context)

            def run(self, stop):
                if len(case.made) > len(lasting):
                    stop.set()
                    return
                case.time.now += lasting[len(case.made) - 1]
                ending()

        return Pass

    @staticmethod
    def fail():
        raise RuntimeError("the disk is full")

    def pauses(self, *lasting):
        with self.assertLogs("jobos.server.passes", "ERROR"):
            self.through(self.runs(*lasting, ending=self.fail))
        return self.time.waited

    def test_the_pause_begins_at_five_seconds_and_doubles_up_to_five_minutes(self):
        self.assertEqual(self.pauses(*[0] * 9), [5, 10, 20, 40, 80, 160, 300, 300, 300])
        self.assertEqual(self.made, [f"context {number}" for number in range(1, 11)],
                         "it is made anew each time, with a context of its own")

    def test_after_a_run_of_ten_minutes_the_pause_is_five_seconds_again(self):
        self.assertEqual(self.pauses(0, 0, 599, 600, 0, 7200, 0), [5, 10, 20, 5, 10, 5, 10])

    def test_a_run_that_raises_is_logged_with_the_kind_and_the_place_of_the_error(self):
        with self.assertLogs("jobos.server.passes") as logged:
            self.through(self.runs(0, 0, ending=self.fail))
        self.assertEqual([begins(record) for record in logged.records], [
            f"{self.WHO} failed. It is tried again in {pause} seconds. RuntimeError, raised at:"
            for pause in (5, 10)])
        for line in logged.output:
            self.assertIn(", in fail\n", line)

    def test_so_is_one_that_ends_its_thread(self):
        """`sys.exit` in a thread ends that thread without a word."""
        with self.assertLogs("jobos.server.passes") as logged:
            self.through(self.runs(0, ending=lambda: sys.exit("done")))
        self.assertIn(" SystemExit, raised at:\n", logged.output[0])
        self.assertEqual((len(logged.output), self.time.waited), (1, [5]))

    def test_a_run_that_returns_is_said_in_a_sentence_and_run_again(self):
        with self.assertLogs("jobos.server.passes") as logged:
            self.through(self.runs(0, 0, 600))
        self.assertEqual([(record.getMessage(), record.exc_info) for record in logged.records], [
            (f"{self.WHO} returned while the server runs. It is tried again in {pause} seconds.",
             None) for pause in (5, 10, 5)])
        self.assertEqual(self.time.waited, [5, 10, 5])

    def test_a_run_that_returns_because_the_server_ends_is_nothing_to_say(self):
        with self.assertNoLogs("jobos.server.passes"):
            self.through(self.runs())
        self.assertEqual((self.time.waited, len(self.made)), ([], 1))

    def test_one_that_raises_as_the_server_ends_is_logged_and_not_run_again(self):
        def fail():
            self.stop.set()
            self.fail()

        with self.assertLogs("jobos.server.passes") as logged:
            self.through(self.runs(0, ending=fail))
        self.assertEqual([begins(record) for record in logged.records],
                         [f"{self.WHO} failed. RuntimeError, raised at:"])
        self.assertIn(", in fail\n", logged.output[0])
        self.assertEqual((self.time.waited, len(self.made)), ([], 1))

    def test_a_pass_that_is_made_when_the_server_has_ended_is_not_run(self):
        """A package can take longer to import than the server lives."""
        whole = self.runs(0, ending=self.fail)

        def make(context):
            self.stop.set()
            return whole(context)

        with self.assertNoLogs("jobos.server.passes"):
            self.through(make)
        self.assertEqual((len(self.made), self.time.now), (1, 1000.0))

    def test_a_server_that_ends_during_the_pause_does_not_make_the_pass_again(self):
        wait = self.time.wait
        self.time.wait = lambda seconds: (wait(seconds), self.stop.set())
        self.assertEqual(self.pauses(0, 0, 0), [5])
        self.assertEqual(len(self.made), 1)

    def test_a_pass_that_ran_once_is_tried_again_also_where_it_cannot_be_made(self):
        """What keeps it from being made then, such as a full disk, can pass. One that could
        never be made is broken, and is given up at once."""
        whole = self.runs(0, 0, 0, ending=self.fail)

        def make(context):
            if len(self.made) == 1 and len(self.time.waited) < 3:
                raise OSError("no space is left")
            return whole(context)

        with self.assertLogs("jobos.server.passes") as logged:
            self.through(make)
        again = "It is tried again in {} seconds.".format
        lacks = f"{self.WHO} could not be made: OSError: no space is left."
        failed = f"{self.WHO} failed. {{}} RuntimeError, raised at:".format
        self.assertEqual([begins(record) for record in logged.records], [
            failed(again(5)), f"{lacks} {again(10)}", f"{lacks} {again(20)}",
            failed(again(40)), failed(again(80))])

    def test_what_a_failed_run_held_is_let_go_before_the_pause(self):
        """The next pass may need it: a file that is open cannot be replaced on Windows."""
        held, left = [], []

        class Pass:
            def run(self, stop):
                held.append(weakref.ref(self))
                if len(held) > 1:
                    stop.set()
                    return
                raise RuntimeError("the disk is full")

        self.time.wait = lambda seconds: left.append(held[0]())
        with mock.patch.object(passes.log, "error", lambda *said, **more: None):
            self.through(lambda context: Pass())
        self.assertEqual((len(held), left), (2, [None]))


if __name__ == "__main__":
    unittest.main()
