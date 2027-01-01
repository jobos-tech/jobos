"""The Hermes plugin's tools, called the way Hermes calls them, against a server that runs here."""

import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import jobos
from jobos import hermes_plugin, paths, ring
from jobos.hermes_plugin import schemas, tools
from jobos.server import retention, run
from jobos.server.archive import Archive
from jobos.server.store import Store
from tests.proof_stand_in import proof
from tests.test_hermes_plugin_evening import load

FFMPEG = shutil.which("ffmpeg")
MANIFEST = Path(hermes_plugin.__file__).with_name("plugin.yaml")


class Context:
    """What the plugin uses of the context Hermes gives `register`."""

    def __init__(self, settings):
        self.settings, self.tools = settings, {}

    def get_config(self, key, default=None):
        return self.settings.get(key, default)

    def register_tool(self, name, toolset, schema, handler):
        self.tools[name] = (toolset, schema, handler)

    def register_hook(self, name, callback):
        self.hooks = getattr(self, "hooks", {}) | {name: callback}

    def on_unload(self, callback):
        callback()      # so the thread that asks for due meetings, which has its own tests, ends

    def register_skill(self, name, path):
        self.skills = getattr(self, "skills", {}) | {name: path}

    cron = types.SimpleNamespace(list_jobs=lambda: [])      # the plugin has no cron job


def local(seconds):
    return datetime.fromtimestamp(seconds).strftime("%Y-%m-%dT%H:%M:%S")


NO_ZONE = "this computer's clock: the job has no time zone"
OLDER = "this computer's clock: the JobOS server is older than these tools"
"""What an answer says in `clock` of a job for which nobody set a time zone, and beside a server
from before a job had a clock."""

EVERY_TOOL = (("jobos_computers", {}), ("jobos_timeline", {}), ("jobos_activity", {}),
              ("jobos_search", {"words": "found"}), ("jobos_screen", {}),
              ("jobos_meetings", {}), ("jobos_said", {"words": "found"}),
              ("jobos_transcript", {"meeting": "m"}), ("jobos_recall", {}),
              ("jobos_remember", {"kind": "fact", "title": "A fact", "text": "It holds."}),
              ("jobos_add_statements", {"day": "today", "statements": [
                  {"kind": "fact", "text": "It holds."}]}), ("jobos_work", {}),
              ("jobos_name_work", {"day": "2026-03-14"}), ("jobos_tasks", {}),
              ("jobos_settle", {"tasks": [12], "outcome": "done"}), ("jobos_calendar", {}),
              ("jobos_keep_week", {"moment": "2026-03-14T10:17:30",
                                   "unreadable": "It is too small."}),
              ("jobos_outcome", {"turn": 3, "outcome": "done", "what": "Counted them again."}))
"""Every tool of the plugin, each with arguments that it takes."""

AT_ONCE = tuple(one for one in EVERY_TOOL if one[0] != "jobos_outcome")
"""Those that say at once that no server runs. `jobos_outcome` waits for one to come back, and says
something else in the end (`tests.test_autopilot_tool.Waiting`)."""

BY_MCP = tuple(one for one in EVERY_TOOL if one[0] not in hermes_plugin.ALONE)
"""Those that `jobos mcp` offers to another agent."""


class Wire:
    """A stand-in for `http.client.HTTPConnection` as the plugin uses it, which opens no
    connection. It notes where every connection was meant to go and what every request
    carried, and answers a request from `answers` by its path, or by its method and its
    path where a test tells the two apart: a status and what to say, as bytes or as
    something to write as JSON, or an exception that the connection raises instead. It is
    the connection, its socket and the answer in one.

    Asked to show that it holds the owner token, it answers as a listener does that holds
    `token`, which is what the tests write into their token file, unless `answers` has
    another answer for that address. The other end of a connection is where the connection
    was meant to go, and the proof is made for that end.
    """

    def __init__(self, answers, token="the-owner-token-of-tests"):
        self.answers, self.token = answers, token
        self.opened = []        # (host, port) of every connection the plugin made
        self.waits = []         # how long each was to wait, in seconds, and anew at each change
        self.asked = []         # (host, port, path, credential) of every request it sent
        self.sent = []          # and (method, path, body) of each, the body as it was given
        self.kinds = []         # and what each said its body is, None for a request without

    def __call__(self, host, port=None, timeout=None):
        self.opened.append((host, port))
        self.waits.append(timeout)
        self.host, self.port = host, port
        self.sock = None        # as `http.client` has it until the connection is made
        return self

    def connect(self):
        self.sock = self

    def getpeername(self):
        return self.host, self.port

    def settimeout(self, seconds):
        self.waits.append(seconds)

    def request(self, method, target, body=None, headers=None):
        self.method, self.path = method, target.partition("?")[0]
        self.nonce = target.partition("?nonce=")[2]
        self.asked.append((self.host, self.port, self.path,
                           (headers or {}).get("Authorization")))
        self.sent.append((method, self.path, body))
        self.kinds.append((headers or {}).get("Content-Type"))

    def getresponse(self):
        unknown = 404, {"error": "not_found"}
        if self.path == "/v1/owner/proof":
            unknown = 200, {"proof": proof(self.token, self.nonce, *self.getpeername())}
        answer = self.answers.get((self.method, self.path), self.answers.get(self.path, unknown))
        if isinstance(answer, Exception):
            raise answer
        self.status, said = answer
        self.body = said if isinstance(said, bytes) else json.dumps(said).encode()
        return self

    def read(self):
        return self.body

    def getheader(self, name):
        return None             # What stands beside an answer is never more than its body here.

    def close(self):
        pass


class Manifest(unittest.TestCase):
    """`plugin.yaml` is read by Hermes and by the catalog; it has to say what the code does."""

    def setUp(self):
        self.lines = MANIFEST.read_text(encoding="utf-8").splitlines()

    def under(self, key):
        """The entries of the list or the keys of the mapping under a top-level key."""
        start = self.lines.index(f"{key}:") + 1
        found = []
        for line in self.lines[start:]:
            if not line.startswith("  "):
                break
            if line.startswith("  - "):
                found.append(line[4:].strip())
            elif not line.startswith("   "):
                found.append(line.strip().rstrip(":"))
        return found

    def test_it_declares_the_tools_that_are_registered(self):
        context = Context({})
        load(context)
        self.assertEqual(self.under("provides_tools"), list(context.tools))
        self.assertEqual({toolset for toolset, _, _ in context.tools.values()}, {"jobos"})
        for name, (_, schema, _) in context.tools.items():
            self.assertEqual(schema["name"], name)
            self.assertEqual(schema["parameters"]["type"], "object")

    def test_a_description_begins_with_a_whole_sentence_of_at_most_80_characters(self):
        """Hermes Agent 1.1.1 lists the tools of a plugin in a catalog, with a line of about that
        length from each description, and a model chooses by it."""
        context = Context({})
        load(context)
        for name, (_, schema, _) in context.tools.items():
            with self.subTest(tool=name):
                self.assertRegex(schema["description"], r"\A[A-Z][^.]{,78}\.(?= |\Z)")

    def test_it_declares_the_settings_that_are_read(self):
        self.assertEqual(self.under("config_schema"), list(hermes_plugin.SETTINGS))

    def test_it_declares_the_defaults_that_the_code_has(self):
        for key, default in hermes_plugin.SETTINGS.items():
            start = self.lines.index(f"  {key}:")
            [declared] = [line.split(":", 1)[1] for line in self.lines[start + 1:start + 6]
                          if line.startswith("    default:")][:1]
            self.assertEqual(json.loads(declared), default, key)

    def test_its_version_is_the_packages(self):
        self.assertIn(f"version: {jobos.__version__}", self.lines)
        self.assertIn("name: jobos", self.lines)

    def test_no_tool_takes_a_job(self):
        """One agent serves one job. A tool that took a job as an argument would reach others."""
        context = Context({})
        load(context)
        self.assertIn("jobos_screen", context.tools)
        for _, schema, _ in context.tools.values():
            self.assertNotIn("job", schema["parameters"]["properties"], schema["name"])

    def test_the_plugin_stands_alone(self):
        """In Hermes's plugins directory there is no `jobos` package to import from."""
        for path in MANIFEST.parent.glob("*.py"):
            for line in path.read_text(encoding="utf-8").splitlines():
                self.assertNotRegex(line, r"^\s*(from|import) jobos\b", f"{path.name}: {line}")


class Tools(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        # The plugin writes pictures into the temporary directory, which here is the test's.
        patch = mock.patch.object(tempfile, "tempdir", str(self.tmp))
        patch.start()
        self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())
        self.state_file = self.dirs.state / "server.json"
        self.serve()
        self.url = f"http://127.0.0.1:{json.loads(self.state_file.read_text())['port']}"

        self.store = Store(run.store_path(self.dirs))
        self.addCleanup(self.store.close)
        self.store.add_job("acme", "Acme Ltd")
        self.store.add_job("globex", "Globex")
        self.laptop, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        self.elsewhere, _ = self.store.pair(self.store.invite("globex"), "other", "windows")
        # A recent moment on a period's boundary, and never one that is still to come.
        self.t0 = int(time.time()) // ring.PERIOD * ring.PERIOD - 2 * ring.PERIOD
        # As `jobos hermes install` sets an agent up. The port in `server` is the one the
        # server's settings named then, and nothing listens there: the state file says
        # where the server listens now.
        self.settings = {"job": "acme", "server": "http://127.0.0.1:9",
                         "token_file": str(self.dirs.config / "owner-token"),
                         "state_file": str(self.state_file)}
        # As an agent that was set up before there was a `state_file`.
        self.earlier = {"server": self.url, "state_file": ""}

    def serve(self):
        """Start the server of this home on a free port. It ends with the test at the latest,
        or when a test sets `self.stop`."""
        self.stop, ready = threading.Event(), threading.Event()
        self.thread = threading.Thread(target=run.serve, args=(self.dirs,), kwargs={
            "listen": "127.0.0.1:0", "stop": self.stop, "ready": ready})
        self.thread.start()
        self.addCleanup(self.thread.join, 10)
        self.addCleanup(self.stop.set)
        self.assertTrue(ready.wait(10))

    def call(self, name, settings=None, **args):
        context = Context(self.settings if settings is None else settings)
        load(context)
        # Hermes passes what it knows of the call as keywords.
        answer = context.tools[name][2](args, task_id="t1", session_id="s1")
        self.assertIsInstance(answer, str)
        return json.loads(answer)

    def test_the_server_is_found_wherever_it_listens_now(self):
        """The server can be started again on another port after an agent was set up, and
        the port the agent was given then is not asked."""
        self.assertEqual(self.call("jobos_computers").get("job"), "acme")
        self.stop.set()
        self.thread.join(10)
        self.assertFalse(self.state_file.exists(), "the server did not end")
        for name, args in AT_ONCE:
            refused = self.call(name, **args)
            self.assertIn("The JobOS server on this computer does not run",
                          refused.get("error", ""), name)
            self.assertIn("`jobos server run`", refused["error"])
        self.serve()
        self.assertEqual(self.call("jobos_computers").get("job"), "acme")

    def test_an_agent_that_was_set_up_earlier_asks_at_the_address_it_was_given(self):
        self.assertEqual(self.call("jobos_computers", settings=self.settings | self.earlier),
                         {"job": "acme", "clock": NO_ZONE, "computers": [mock.ANY]})

    def index(self, client, track, start, job="acme", size=1_500_000, ended=None):
        name = ring.segment_name(track, start)
        self.store.record_segment(client.id, job, name, track, start, size, "0" * 64,
                                  ended=ended)
        return name

    def video(self, client, start, source="testsrc"):
        """An archived video segment of four seconds, 320 by 240, made here."""
        path = Archive(self.dirs.data).path(
            client.job, client.id, self.index(client, "v", start, job=client.job))
        path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"{source}=size=320x240:rate=5", "-t", "4", "-c:v", "libx264",
                        "-preset", "ultrafast", "-g", "5", str(path)], check=True)

    def test_the_computers_of_the_job_and_of_no_other(self):
        self.store.report(self.laptop.id, {"paused": False, "waiting": 2,
                                           "recorder": {"capture": {"gate": "recording"}}})
        answer = self.call("jobos_computers")
        self.assertEqual(answer["job"], "acme")
        [computer] = answer["computers"]
        self.assertEqual((computer["name"], computer["system"], computer["state"]),
                         ("laptop", "linux", "recording"))
        self.assertEqual(computer["waiting_to_be_sent"], 2)
        self.assertLess(computer["seconds_since_report"], 60)
        self.assertEqual(computer["last_report"][:10], local(time.time())[:10])

        self.store.report(self.laptop.id, {"paused": True, "recorder": None})
        self.assertEqual(self.call("jobos_computers")["computers"][0]["state"], "paused")
        self.store.revoke(self.laptop.id)
        self.assertEqual(self.call("jobos_computers")["computers"], [],
                         "a computer whose pairing was ended is not listed")

    def test_a_computer_that_ended_its_pairing_is_not_listed(self):
        tower, _ = self.store.pair(self.store.invite("acme"), "tower", "windows")
        self.store.leave(self.laptop.id)
        self.assertEqual([found["name"] for found in self.call("jobos_computers")["computers"]],
                         ["tower"])

    def state(self):
        return self.call("jobos_computers")["computers"][0]["state"]

    def test_a_computer_that_stopped_or_fell_silent_is_not_said_to_record(self):
        def said(state, paused=False):
            return {"paused": paused, "recorder": {
                "capture": {"gate": "recording"},
                "video": {"state": state}, "audio": {"state": state}}}

        def report(status, seconds_ago=0):
            self.store.clock = lambda: time.time() - seconds_ago
            self.store.report(self.laptop.id, status)

        report(said("running"), tools.SILENT_SECONDS - 30)
        self.assertEqual(self.state(), "recording")
        # A computer reports once a minute. One that has not for a while is off, asleep or
        # offline, and what it said last is no longer known to be so.
        report(said("running"), tools.SILENT_SECONDS + 30)
        self.assertEqual(self.state(), "silent")
        report(said("running", paused=True), tools.SILENT_SECONDS + 30)
        self.assertEqual(self.state(), "silent")
        # A recorder that said it stopped has stopped, however long ago it said so.
        report(said("stopped"))
        self.assertEqual(self.state(), "stopped")
        report(said("stopped"), 5 * 24 * 3600)
        self.assertEqual(self.state(), "stopped")
        # One track that stopped is a recorder that still runs.
        mixed = said("running")
        mixed["recorder"]["audio"]["state"] = "stopped"
        report(mixed)
        self.assertEqual(self.state(), "recording")

    def test_a_report_that_is_no_report_does_not_break_the_list(self):
        for status in ({"recorder": [1, 2], "paused": 1}, {"recorder": {"capture": "x"}},
                       {"recorder": {"video": "stopped", "audio": 5}}, [3]):
            with self.subTest(status=status):
                self.store.report(self.laptop.id, status)
                [computer] = self.call("jobos_computers")["computers"]
                self.assertEqual(computer["name"], "laptop")

    def test_a_computer_that_never_reported(self):
        [computer] = self.call("jobos_computers")["computers"]
        self.assertEqual((computer["last_report"], computer["state"]), (None, None))

    def test_the_timeline_of_the_days_asked_for(self):
        for start in (self.t0, self.t0 + ring.PERIOD):
            self.index(self.laptop, "v", start)
            self.index(self.laptop, "a", start, size=40_000)
        self.index(self.elsewhere, "v", self.t0, job="globex")
        answer = self.call("jobos_timeline", days=2)
        self.assertEqual(answer["job"], "acme")
        [stretch] = answer["stretches"]
        self.assertEqual(stretch, {"computer": "laptop", "from": local(self.t0),
                                   "to": local(self.t0 + 2 * ring.PERIOD), "minutes": 10})
        self.assertEqual(answer["to_day"], datetime.now().date().isoformat())

        long_ago = (datetime.now().date() - timedelta(days=40)).isoformat()
        answer = self.call("jobos_timeline", day=long_ago)
        self.assertEqual((answer["from_day"], answer["stretches"]), (long_ago, []))

    def test_a_stretch_ends_where_the_recording_really_ended(self):
        self.index(self.laptop, "v", self.t0, ended=self.t0 + 170)
        [stretch] = self.call("jobos_timeline", days=2)["stretches"]
        self.assertEqual((stretch["to"], stretch["minutes"]), (local(self.t0 + 170), 3))

    def test_a_stretch_that_is_still_recorded_does_not_end_in_time_to_come(self):
        now = int(time.time())
        self.index(self.laptop, "v", now // ring.PERIOD * ring.PERIOD)
        [stretch] = self.call("jobos_timeline", days=2)["stretches"]
        self.assertLessEqual(stretch["to"], local(time.time() + 1))

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_the_screen_at_a_moment_is_a_file_the_agent_can_look_at(self):
        self.video(self.laptop, self.t0)
        self.video(self.laptop, self.t0 + ring.PERIOD, source="smptebars")
        answer = self.call("jobos_screen", at=local(self.t0 + 2), width=160)
        path = Path(answer["path"])
        self.assertEqual(path.read_bytes()[:2], b"\xff\xd8")
        # In the directory of the agent's job. No computer was named, so the file is not
        # named after one.
        self.assertEqual(path, tools.pictures_dir() / "acme" / f"screen-{self.t0 + 2}.jpg")
        self.assertEqual(tools.pictures_dir().parent, self.tmp)
        self.assertEqual(answer["at"], local(self.t0 + 2))
        if os.name == "posix":
            for where in (path.parent, tools.pictures_dir()):
                self.assertEqual(where.stat().st_mode & 0o777, 0o700)

        newest = self.call("jobos_screen")
        self.assertEqual(newest["at"], local(self.t0 + ring.PERIOD), "the newest recording")
        self.assertNotEqual(Path(newest["path"]).read_bytes(), path.read_bytes())

        self.assertEqual(self.call("jobos_screen", at=local(self.t0 + 200)), {
            "recorded": False, "at": local(self.t0 + 200), "clock": NO_ZONE,
            "note": "the recording had stopped by that moment"})

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_with_two_computers_the_agent_is_told_their_names(self):
        tower, _ = self.store.pair(self.store.invite("acme"), "tower", "windows")
        self.video(self.laptop, self.t0)
        self.video(tower, self.t0, source="smptebars")
        refused = self.call("jobos_screen", at=local(self.t0 + 2))
        self.assertIn("computer", refused["error"])
        self.assertEqual(sorted(refused["computers"]), ["laptop", "tower"])
        for named in ("tower", tower.id):
            answer = self.call("jobos_screen", at=local(self.t0 + 2), computer=named)
            self.assertEqual(answer["computer"], "tower")
            self.assertEqual(Path(answer["path"]).read_bytes()[:2], b"\xff\xd8")
        # Without a moment, the newest recording of the named computer is meant.
        self.video(self.laptop, self.t0 + ring.PERIOD)
        newest = self.call("jobos_screen", computer="tower")
        self.assertEqual(newest["at"], local(self.t0))
        self.assertEqual(Path(newest["path"]).name, f"{tower.id}-{self.t0}.jpg")
        refused = self.call("jobos_screen", computer="nobody")
        self.assertIn("nobody", refused["error"])
        self.assertEqual(sorted(refused["computers"]), ["laptop", "tower"])
        refused = self.call("jobos_screen", computer="other")
        self.assertIn("other", refused["error"], "another job's computer is not this job's")

    def screen(self, **args):
        """The answer of `jobos_screen` and the picture it wrote, if it wrote one."""
        answer = self.call("jobos_screen", **args)
        return answer, Path(answer["path"]).read_bytes() if "path" in answer else None

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_a_name_stands_for_a_computer_across_its_pairings(self):
        """The laptop ended its pairing and was paired anew, so the server knows it under
        two identifiers and one name."""
        before = self.t0 - 10 * ring.PERIOD
        self.video(self.laptop, before, source="testsrc")
        self.store.leave(self.laptop.id)
        self.store.clock = lambda: time.time() + 60
        again, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        self.assertEqual([found["id"] for found in self.call("jobos_computers")["computers"]],
                         [again.id], "the pairing in force is the computer that is listed")

        # Without a moment, the newest recording of all its pairings is meant.
        answer, earlier = self.screen(computer="laptop")
        self.assertEqual((answer.get("at"), answer.get("computer")), (local(before), "laptop"))
        self.video(again, self.t0, source="smptebars")
        answer, later = self.screen(computer="laptop")
        self.assertEqual((answer.get("at"), answer.get("computer")), (local(self.t0), "laptop"))
        self.assertNotEqual(later, earlier)

        # With a moment, the pairing that recorded around it.
        for at, client in ((before + 2, self.laptop), (self.t0 + 2, again)):
            answer, by_name = self.screen(computer="laptop", at=local(at))
            self.assertEqual(answer.get("at"), local(at))
            # The file is named after the newest pairing of the name, whichever recorded.
            self.assertEqual(Path(answer["path"]).name, f"{again.id}-{at}.jpg")
            self.assertEqual(by_name, self.screen(computer=client.id, at=local(at))[1])

        # The timeline names the computer, whichever pairing recorded the stretch.
        stretches = self.call("jobos_timeline", days=2)["stretches"]
        self.assertEqual([(found["computer"], found["from"]) for found in stretches],
                         [("laptop", local(before)), ("laptop", local(self.t0))])

        # Where both recorded around one moment, only an identifier tells them apart.
        self.video(self.laptop, self.t0 - 100, source="testsrc")
        for args in ({"computer": "laptop"}, {}):
            refused, written = self.screen(at=local(self.t0 + 2), **args)
            self.assertIn("identifier", refused.get("error", ""), args)
            self.assertEqual((sorted(refused.get("computers", [])), written),
                             (sorted([self.laptop.id, again.id]), None))
        answer, written = self.screen(computer=again.id, at=local(self.t0 + 2))
        self.assertEqual((answer.get("computer"), written[:2]), ("laptop", b"\xff\xd8"))
        # The newest recording is the newest, whatever else was recorded around it.
        answer, newest = self.screen(computer="laptop")
        self.assertEqual(answer.get("at"), local(self.t0))
        self.assertEqual(newest, self.screen(computer=again.id)[1])

    def test_two_computers_that_share_a_name_are_told_apart_by_identifier_only(self):
        self.store.leave(self.laptop.id)
        again, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        twin, _ = self.store.pair(self.store.invite("acme"), "laptop", "windows")
        refused = self.call("jobos_screen", computer="laptop")
        self.assertIn("More than one computer is named", refused.get("error", ""))
        self.assertEqual(sorted(refused["computers"]),
                         sorted([self.laptop.id, again.id, twin.id]))
        refused = self.call("jobos_screen", computer="nobody")
        self.assertEqual(refused.get("computers"), ["laptop"], "each name once")

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_two_jobs_and_two_computers_never_write_the_same_file(self):
        """A file was named after the job and the computer, with every character that a file
        name may not hold replaced. Two names that differ only in such characters became
        one, and so did a job and a computer whose names join to the same text."""
        self.store.add_job("acme-ltd", "Acme Ltd")
        ours, _ = self.store.pair(self.store.invite("acme"), "ltd-laptop", "linux")
        theirs, _ = self.store.pair(self.store.invite("acme-ltd"), "laptop", "linux")
        desk, _ = self.store.pair(self.store.invite("acme"), "front desk", "linux")
        twin, _ = self.store.pair(self.store.invite("acme"), "front_desk", "windows")
        recorded = (ours, theirs, desk, twin)
        for client, source in zip(recorded, ("testsrc", "smptebars", "testsrc2", "rgbtestsrc")):
            self.video(client, self.t0, source=source)
        taken = []      # the file and the picture of each, all of the same second
        for client in recorded:
            answer, picture = self.screen(settings=self.settings | {"job": client.job},
                                          computer=client.name, at=local(self.t0 + 2))
            self.assertIsNotNone(picture, answer)
            taken.append((Path(answer["path"]), picture))
        self.assertEqual(len({picture for _, picture in taken}), 4, "the screens differ")
        with self.subTest("each picture has a file of its own"):
            self.assertEqual(len({path for path, _ in taken}), 4)
        with self.subTest("no picture was written over by a later one"):
            for path, picture in taken:
                self.assertEqual(path.read_bytes(), picture, path)
        with self.subTest("a file is in its job's directory, named after its computer"):
            self.assertEqual([path for path, _ in taken], [
                tools.pictures_dir() / client.job / f"{client.id}-{self.t0 + 2}.jpg"
                for client in recorded])
        with self.subTest("an agent that lists its job's pictures sees no other job's"):
            self.assertEqual(sorted(tools.pictures_dir().iterdir()), [
                tools.pictures_dir() / "acme", tools.pictures_dir() / "acme-ltd"])
            self.assertEqual(list((tools.pictures_dir() / "acme-ltd").iterdir()), [taken[1][0]])

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_old_pictures_are_dropped_when_a_new_one_is_written(self):
        self.video(self.laptop, self.t0)
        where = tools.pictures_dir()
        where.mkdir(parents=True)
        old, recent = where / "old.jpg", where / "recent.jpg"
        for path, age in ((old, tools.KEEP_SECONDS + 60), (recent, 60)):
            path.write_bytes(b"\xff\xd8")
            os.utime(path, (time.time() - age, time.time() - age))
        self.assertIn("path", self.call("jobos_screen"))
        self.assertFalse(old.exists())
        self.assertTrue(recent.exists())

    @unittest.skipUnless(FFMPEG and os.name == "posix", "needs ffmpeg and POSIX permissions")
    def test_pictures_go_only_into_a_directory_of_this_account(self):
        """Other accounts can write to the temporary directory too. One of them could make
        the directory for pictures first and be handed the job's screens."""
        self.video(self.laptop, self.t0)
        where = tools.pictures_dir()
        where.mkdir()
        os.chmod(where, 0o755)      # as an earlier run under another umask may have left it
        self.assertIn("path", self.call("jobos_screen"))
        self.assertEqual(where.stat().st_mode & 0o777, 0o700)

        theirs = where.stat().st_uid + 1
        with mock.patch.object(os, "getuid", lambda: theirs):
            refused = self.call("jobos_screen", at=local(self.t0 + 1))
        self.assertIn(f"{where} is not a directory of this account", refused.get("error", ""))
        self.assertNotIn("path", refused)

        shutil.rmtree(where)
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        where.symlink_to(elsewhere, target_is_directory=True)
        refused = self.call("jobos_screen")
        self.assertIn(f"{where} is not a directory of this account", refused.get("error", ""))
        self.assertEqual(list(elsewhere.iterdir()), [], "nothing is written through a link")

    def test_a_picture_that_is_no_longer_kept_is_said_so_with_the_setting(self):
        self.index(self.laptop, "v", self.t0)
        # As a server that keeps video for one day does, two days from now.
        retention.prune(self.store, Archive(self.dirs.data), 1, time.time() + 2 * 86400)
        for args, at in (({"at": local(self.t0 + 2)}, self.t0 + 2), ({}, self.t0)):
            refused = self.call("jobos_screen", **args)
            self.assertIn("no longer kept", refused.get("error", ""), args)
            self.assertIn("keep_video_days", refused["error"])
            self.assertEqual(refused.get("code"), "not_kept")
            self.assertEqual((refused.get("at"), refused.get("clock")), (local(at), NO_ZONE))
            self.assertNotIn("path", refused)
        [stretch] = self.call("jobos_timeline", days=2)["stretches"]
        self.assertEqual(stretch["from"], local(self.t0), "the stretch is still listed")

    def test_nothing_recorded_lately_is_said_so(self):
        self.index(self.laptop, "v", self.t0 - 5 * 24 * 3600)
        answer = self.call("jobos_screen")
        self.assertEqual(sorted(answer), ["note", "recorded"])
        self.assertIs(answer["recorded"], False)
        self.assertIn("jobos_timeline", answer["note"])

    def test_what_is_wrong_with_the_settings_is_said_with_what_to_do(self):
        for change, said in (
                ({"job": ""}, "hermes plugins config jobos"),
                ({"job": "nowhere"}, "nowhere"),
                (self.earlier | {"server": "tower"}, "http://127.0.0.1:8760"),
                (self.earlier | {"server": "https://127.0.0.1:8760"}, "http://127.0.0.1:8760"),
                (self.earlier | {"server": "http://127.0.0.1:port"}, "http://127.0.0.1:8760"),
                (self.earlier | {"server": "http://127.0.0.1:9"},
                 "Nothing answers at http://127.0.0.1:9 ("),
                (self.earlier | {"server": "http://127.0.0.1:9"},
                 "The JobOS server on this computer does not run, and `jobos server autostart on` "
                 "starts it: "),
                ({"state_file": str(self.tmp / "no-such-state")}, "`jobos server run` starts it "),
                ({"token_file": ""}, "jobos hermes install"),
                ({"token_file": str(self.tmp / "no-such-file")}, "no-such-file")):
            for name in ("jobos_computers", "jobos_timeline", "jobos_screen"):
                with self.subTest(change=change, tool=name):
                    refused = self.call(name, settings=self.settings | change)
                    self.assertIn(said, refused["error"])
        wrong = self.tmp / "wrong-token"
        wrong.write_text("not the token\n", encoding="utf-8")
        refused = self.call("jobos_timeline", settings=self.settings | {"token_file": str(wrong)})
        self.assertIn("owner token", refused["error"])

    def test_no_answer_of_any_tool_names_another_job(self):
        """An agent is set to one job so that it has no way to another. What a tool answers,
        also where it cannot answer, names no job but the agent's own."""
        for client, job in ((self.laptop, "acme"), (self.elsewhere, "globex")):
            self.index(client, "v", self.t0, job=job)
            self.index(client, "a", self.t0, job=job, size=40_000)
        theirs = self.store.set_meetings("globex", self.elsewhere.id, self.t0, [
            {"start": self.t0, "end": self.t0 + ring.PERIOD, "sound": "0" * 16}])["added"][0]
        asked = (("jobos_computers", {}),
                 ("jobos_timeline", {}), ("jobos_timeline", {"days": 2}),
                 ("jobos_timeline", {"day": "tuesday"}),
                 ("jobos_screen", {}), ("jobos_screen", {"at": local(self.t0 + 2)}),
                 ("jobos_screen", {"computer": "nobody"}),
                 ("jobos_screen", {"computer": self.elsewhere.id}),
                 ("jobos_meetings", {}), ("jobos_meetings", {"days": 2}),
                 ("jobos_transcript", {}), ("jobos_transcript", {"meeting": theirs}),
                 ("jobos_recall", {}),
                 ("jobos_remember", {"kind": "meeting", "meeting": theirs,
                                     "title": "A meeting", "text": "It was held."}))
        for job in ("acme", "nowhere", ""):
            for name, args in asked:
                with self.subTest(job=job, tool=name, args=args):
                    answer = json.dumps(
                        self.call(name, settings=self.settings | {"job": job}, **args))
                    self.assertNotIn("globex", answer)
                    self.assertNotIn("Globex", answer)
                    if self.elsewhere.id not in args.values():
                        self.assertNotIn(self.elsewhere.id, answer)
        # The controls: the server does tell this agent's token of the other job, and the
        # tools do answer for the job the agent is set to.
        self.assertIn("globex", tools.Server(self.settings).get("/v1/owner/jobs").decode())
        self.assertEqual(len(self.call("jobos_timeline", days=2)["stretches"]), 1)
        self.assertEqual(
            self.call("jobos_computers", settings=self.settings | {"job": "nowhere"}),
            {"error": "The JobOS server has no job 'nowhere'. Set this agent's job with: "
                      "hermes plugins config jobos", "failed": True})

    def test_arguments_that_make_no_sense_are_refused_in_words(self):
        for name, args, said in (
                ("jobos_timeline", {"day": "tuesday"}, "2026-03-14"),
                ("jobos_timeline", {"days": "many"}, "1 to 31"),
                ("jobos_timeline", {"days": 400}, "1 to 31"),
                ("jobos_screen", {"at": "teatime"}, "2026-03-14T10:17:30"),
                ("jobos_screen", {"at": local(self.t0), "width": "wide"}, "pixels")):
            with self.subTest(tool=name, args=args):
                self.assertIn(said, self.call(name, **args)["error"])

    def test_the_settings_are_read_at_every_call(self):
        context = Context(dict(self.settings))
        load(context)
        handler = context.tools["jobos_computers"][2]
        self.assertEqual(json.loads(handler({}))["job"], "acme")
        context.settings["job"] = "globex"
        answer = json.loads(handler({}))
        self.assertEqual((answer["job"], answer["computers"][0]["name"]), ("globex", "other"))

    def test_a_handler_never_raises(self):
        with mock.patch.object(tools.Server, "clients", side_effect=RuntimeError("a fault")):
            self.assertEqual(self.call("jobos_computers"),
                             {"error": "RuntimeError: a fault", "failed": True})


class Pictures(unittest.TestCase):
    """Where the plugin puts a picture for the agent to look at."""

    AT = 1_765_432_100      # a moment, in seconds since 1970

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # The plugin writes pictures into the temporary directory, which here is the test's.
        patch = mock.patch.object(tempfile, "tempdir", str(self.tmp))
        patch.start()
        self.addCleanup(patch.stop)
        self.top = self.tmp / "jobos-screens"

    def test_each_job_has_a_directory_and_each_computer_a_name_of_its_own(self):
        laptop, tower = "c_0123456789ab", "c_ba9876543210"
        written = {tools._keep(b"the laptop", "acme", self.AT, laptop): b"the laptop",
                   tools._keep(b"the tower", "acme", self.AT, tower): b"the tower",
                   tools._keep(b"the one there is", "acme", self.AT, None): b"the one there is",
                   tools._keep(b"another job's", "globex", self.AT, None): b"another job's"}
        self.assertEqual(sorted(written), [self.top / "acme" / f"{laptop}-{self.AT}.jpg",
                                           self.top / "acme" / f"{tower}-{self.AT}.jpg",
                                           self.top / "acme" / f"screen-{self.AT}.jpg",
                                           self.top / "globex" / f"screen-{self.AT}.jpg"])
        for path, picture in written.items():
            self.assertEqual(path.read_bytes(), picture, path)
        self.assertEqual(tools.pictures_dir(), self.top)
        self.assertEqual(sorted(found.name for found in self.top.iterdir()), ["acme", "globex"])
        if os.name == "posix":
            for where in (self.top, self.top / "acme", self.top / "globex"):
                self.assertEqual(where.stat().st_mode & 0o777, 0o700, where)

    def test_a_name_that_is_not_safe_in_a_path_is_refused_and_not_rewritten(self):
        for job in ("../elsewhere", "acme/..", "acme/sub", "", ".", "..", "Acme", "acme ltd",
                    "acme_ltd", "acme.", "-acme", "acme\n", "a" * 64):
            with self.subTest(job=job):
                with self.assertRaises(tools.Failed) as refused:
                    tools._keep(b"a picture", job, self.AT, None)
                self.assertIn(f"The setting `job` is {job!r}", str(refused.exception))
                self.assertIn("hermes plugins config jobos", str(refused.exception))
        for client in ("../c_1", "c_1/2", "c 1", "", "c.1", "c_1\n", "c" * 65):
            with self.subTest(client=client):
                with self.assertRaises(tools.Failed) as refused:
                    tools._keep(b"a picture", "acme", self.AT, client)
                self.assertIn(repr(client), str(refused.exception))
        self.assertEqual(list(self.tmp.iterdir()), [], "something was written all the same")
        # The control: the longest names that are safe are taken.
        try:
            kept = tools._keep(b"a picture", "a" * 63, self.AT, "c" * 64)
        except tools.Failed as refused:
            self.fail(f"a name that is safe in a path was refused: {refused}")
        self.assertEqual(kept, self.top / ("a" * 63) / f"{'c' * 64}-{self.AT}.jpg")

    def test_old_pictures_are_dropped_for_the_job_that_writes_a_new_one(self):
        def aged(path, seconds):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"\xff\xd8")
            os.utime(path, (time.time() - seconds, time.time() - seconds))
            return path

        long_ago = tools.KEEP_SECONDS + 60
        old, recent = aged(self.top / "acme" / "old.jpg", long_ago), \
            aged(self.top / "acme" / "recent.jpg", 60)
        theirs = aged(self.top / "globex" / "old.jpg", long_ago)
        # The directory above the jobs' can hold what a plugin of an earlier version wrote
        # there for every job. Its old pictures go as well, and nothing else in it does.
        left, lately = aged(self.top / "acme-laptop-1.jpg", long_ago), \
            aged(self.top / "acme-laptop-2.jpg", 60)
        notes = aged(self.top / "notes.txt", long_ago)
        tools._keep(b"a picture", "acme", self.AT, None)
        self.assertEqual({path.name: path.exists()
                          for path in (old, recent, left, lately, notes)},
                         {"old.jpg": False, "recent.jpg": True, "acme-laptop-1.jpg": False,
                          "acme-laptop-2.jpg": True, "notes.txt": True})
        self.assertTrue(theirs.exists(), "another job's pictures are that job's to drop")

    @unittest.skipUnless(os.name == "posix", "needs POSIX permissions")
    def test_the_directory_of_a_job_is_checked_as_the_one_above_it(self):
        """Other accounts can write to the temporary directory. What holds for the directory
        of all pictures holds for each job's: it is this account's alone, or nothing is
        written."""
        mine = self.top / "acme"
        mine.mkdir(parents=True)
        for where in (self.top, mine):
            os.chmod(where, 0o755)      # as an earlier run under another umask may have left it
        tools._keep(b"a picture", "acme", self.AT, None)
        self.assertEqual([where.stat().st_mode & 0o777 for where in (self.top, mine)],
                         [0o700, 0o700])

        really = os.lstat

        def of_another_account(path):
            found = really(path)
            if Path(path) != mine:
                return found
            return types.SimpleNamespace(st_mode=found.st_mode, st_uid=found.st_uid + 1)

        with mock.patch.object(tools.os, "lstat", of_another_account), \
                self.assertRaises(tools.Failed) as refused:
            tools._keep(b"a picture", "acme", self.AT + 1, None)
        self.assertIn(f"{mine} is not a directory of this account", str(refused.exception))
        self.assertFalse((mine / f"screen-{self.AT + 1}.jpg").exists())

        shutil.rmtree(mine)
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        mine.symlink_to(elsewhere, target_is_directory=True)
        with self.assertRaises(tools.Failed) as refused:
            tools._keep(b"a picture", "acme", self.AT + 2, None)
        self.assertIn(f"{mine} is not a directory of this account", str(refused.exception))
        self.assertEqual(list(elsewhere.iterdir()), [], "nothing is written through a link")


class Wired(unittest.TestCase):
    """The plugin with a stand-in for its connection, so that a test sees where a request
    was meant to go and no request leaves, whatever the settings say."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.token_file = self.tmp / "owner-token"
        self.token_file.write_text("the-owner-token-of-tests\n", encoding="utf-8")
        self.wire = Wire({"/v1/health": (200, {"ok": True, "version": jobos.__version__}),
                          "/v1/owner/jobs": (200, {"jobs": [{"slug": "acme"}]}),
                          "/v1/owner/clients": (200, {"clients": []})})
        patch = mock.patch.object(tools.http.client, "HTTPConnection", self.wire)
        patch.start()
        self.addCleanup(patch.stop)
        self.settings = {"job": "acme", "server": "http://127.0.0.1:8760",
                         "token_file": str(self.token_file)}

    def call(self, name, change, **args):
        context = Context(self.settings | change)
        load(context)
        return json.loads(context.tools[name][2](args))


class TheState(Wired):
    """The `state` of a computer, beside a server that says it and one that does not."""

    def told(self, **more):
        """What the list has as the state of a computer that said half a minute ago that it records,
        where the server gives `more` of it."""
        self.wire.answers["/v1/owner/clients"] = 200, {"clients": [{
            "id": "c_1", "name": "laptop", "job": "acme", "seen_at": time.time() - 30,
            "status": {"recorder": {"capture": {"gate": "recording"}}}} | more]}
        [computer] = self.call("jobos_computers", {})["computers"]
        return computer["state"]

    def test_the_state_of_the_server_is_taken_as_it_is_null_too(self):
        """Also a word that the tool does not know."""
        for state in ("recording", "paused", "silent", "a_word_to_come", None):
            with self.subTest(state=state):
                self.assertEqual(self.told(state=state), state)

    def test_with_a_server_that_sends_none_the_tool_says_what_it_says_today(self):
        locked = {"recorder": {"capture": {"gate": "locked"}}}
        stopped = {"recorder": {track: {"state": "stopped"} for track in ("video", "audio")}}
        for state, more in (
                ("recording", {}), ("locked", {"status": locked}),
                ("paused", {"status": locked | {"paused": True}}),
                ("silent", {"seen_at": time.time() - tools.SILENT_SECONDS - 30}),
                ("stopped", {"status": stopped, "seen_at": 5.0}),
                (None, {"status": None, "seen_at": None})):
            with self.subTest(state=state):
                self.assertEqual(self.told(**more), state)


class ALockedMac(Wired):
    """macOS's questions stand behind the lock, and the state names the lock alone."""

    NOTE = ("macOS does not let JobOS record the screen either, so unlocking it is not enough: "
            "after that, somebody at the Mac has to answer macOS's questions. Where none is on the "
            "screen, the command `jobos client allow` there has macOS ask.")

    def listed(self, capture, system="macos", **more):
        """What the list has of a computer whose recorder reported this half a minute ago."""
        self.wire.answers["/v1/owner/clients"] = 200, {"clients": [{
            "id": "c_1", "name": "laptop", "job": "acme", "system": system,
            "seen_at": time.time() - 30, "status": {"recorder": {"capture": capture}}} | more]}
        [computer] = self.call("jobos_computers", {})["computers"]
        return computer

    def test_unlocking_is_not_said_to_be_enough_where_macos_keeps_jobos_from_the_screen(self):
        for more in ({"state": "locked"}, {}):      # a server that says the state, and an older one
            with self.subTest(more):
                told = self.listed({"gate": "locked", "consent": "needed"}, **more)
                self.assertEqual((told["state"], told["note"]), ("locked", self.NOTE))

    def test_nothing_else_brings_the_sentence(self):
        locked = {"gate": "locked", "consent": "needed"}
        for capture, system, more in (
                *(({"gate": "locked", "consent": word}, "macos", {})
                  for word in ("granted", "unknown", None)),
                ({"gate": "locked"}, "macos", {}), ("a word", "macos", {"state": "locked"}),
                ({"gate": "consent_needed", "consent": "needed"}, "macos", {}),
                (locked, "linux", {}), (locked, "windows", {}), (locked, None, {}),
                (locked, "macos", {"state": "silent"}), (locked, "macos", {"state": None})):
            with self.subTest(capture=capture, system=system, more=more):
                self.assertNotIn("note", self.listed(capture, system, **more))


class OnThisComputerOnly(Wired):
    """The owner token opens the whole server. The plugin sends it to this computer and
    nowhere else, whatever the setting `server` says."""

    ELSEWHERE = (
        "http://192.0.2.7:8760",                # another computer, by its address
        "http://tower:8760",                    # and by its name
        "http://example.com",
        "http://[2001:db8::7]:8760",
        "http://0.0.0.0:8760",                  # every address is not this computer alone
        "http://localhost.example.com:8760",    # names that only begin like this computer's
        "http://127.0.0.1.example.com:8760",
        "http://127.0.0.1@192.0.2.7:8760",      # the host is what follows the @
        "http://[::ffff:192.0.2.7]:8760",
        "http://[::ffff:127.0.0.1]:8760",       # not one of the three forms that are taken
        "http://2130706433:8760")               # 127.0.0.1 written as one number

    def test_an_address_that_is_not_loopback_is_refused_and_nothing_is_sent(self):
        for address in self.ELSEWHERE:
            for name, args in EVERY_TOOL:
                with self.subTest(address=address, tool=name), \
                        mock.patch.object(Path, "read_text", autospec=True) as read:
                    del self.wire.opened[:]
                    refused = self.call(name, {"server": address}, **args)
                    self.assertIn(repr(address), refused.get("error", ""))
                    self.assertIn("not a loopback address", refused.get("error", ""))
                    self.assertIn("jobos hermes install", refused.get("error", ""))
                    self.assertEqual(self.wire.opened, [], "a connection was made")
                    read.assert_not_called()        # the token file, which nothing else reads

    def test_the_addresses_of_this_computer_are_asked_with_the_token(self):
        for address, host in (("http://127.0.0.1:8760", "127.0.0.1"),
                              ("http://127.8.9.10:8760", "127.8.9.10"),
                              # The name is connected to as the address it stands for.
                              ("http://localhost:8760", "127.0.0.1"),
                              ("http://LOCALHOST:8760/", "127.0.0.1"),
                              ("http://[::1]:8760", "::1")):
            with self.subTest(address=address):
                del self.wire.asked[:]
                self.assertEqual(self.call("jobos_computers", {"server": address}),
                                 {"job": "acme", "computers": []})
                self.assertEqual({(asked[0], asked[1]) for asked in self.wire.asked},
                                 {(host, 8760)})
                self.assertIn((host, 8760, "/v1/owner/clients", "Bearer the-owner-token-of-tests"),
                              self.wire.asked)


class WhereTheServerListens(Wired):
    """The port in the setting `server` is the one the server's settings named when the
    agent was set up. The server says where it listens now in the file it writes about
    itself, and the plugin reads that file at every call."""

    NOT_RUNNING = "The JobOS server on this computer does not run"
    ANSWERED = {"job": "acme", "computers": []}

    def setUp(self):
        super().setUp()
        self.state_file = self.tmp / "state" / "server.json"
        self.state_file.parent.mkdir()
        self.settings |= {"state_file": str(self.state_file)}
        # A token file that is not there: where a call is to be refused before the token is
        # read, the refusal is still the one that is expected, and not that of the token.
        self.no_token = {"token_file": str(self.tmp / "no-such-token")}

    def wrote(self, **changed):
        """Have the state file say what a running server writes, but for what is `changed`."""
        said = {"pid": os.getpid(), "host": "127.0.0.1", "port": 8899,
                "started_at": time.time(), "version": jobos.__version__} | changed
        self.state_file.write_text(json.dumps(said), encoding="utf-8")

    def asked_at(self):
        return {asked[:2] for asked in self.wire.asked}

    def test_host_and_port_are_read_from_the_file_at_every_call(self):
        self.wrote()
        context = Context(self.settings)
        load(context)
        handler = context.tools["jobos_computers"][2]
        self.assertEqual(json.loads(handler({})), self.ANSWERED)
        self.assertEqual(self.asked_at(), {("127.0.0.1", 8899)},
                         "the port in the setting `server` is 8760, and is not asked")
        del self.wire.asked[:]
        self.wrote(port=8901)       # the server was started again and listens elsewhere
        self.assertEqual(json.loads(handler({})), self.ANSWERED)
        self.assertEqual(self.asked_at(), {("127.0.0.1", 8901)})

    def test_without_the_file_no_server_runs_and_nothing_is_sent(self):
        for name, args in AT_ONCE:
            with self.subTest(tool=name):
                del self.wire.opened[:]
                refused = self.call(name, self.no_token, **args)
                self.assertIn(self.NOT_RUNNING, refused.get("error", ""))
                self.assertIn(str(self.state_file), refused["error"])
                self.assertIn("`jobos server run`", refused["error"])
                self.assertIn("`jobos server autostart on`", refused["error"])
                self.assertEqual(self.wire.opened, [])

    def test_a_file_that_is_not_what_a_server_writes_names_no_server(self):
        def unusable(what):
            with self.subTest(what=what):
                del self.wire.opened[:]
                refused = self.call("jobos_computers", self.no_token)
                self.assertIn(self.NOT_RUNNING, refused.get("error", ""))
                self.assertEqual(self.wire.opened, [])

        for content in (b"", b"not JSON", b"[1, 2]", b'"127.0.0.1:8899"', b"\xff\xfe{}"):
            self.state_file.write_bytes(content)
            unusable(content)
        for changed in ({"pid": None}, {"pid": "7"}, {"pid": 2.5}, {"pid": True}, {"pid": 0},
                        {"pid": -1}, {"port": None}, {"port": "8899"}, {"port": 88.5},
                        {"port": True}, {"port": 0}, {"port": 65536}, {"host": 7},
                        {"host": ["127.0.0.1"]}):
            self.wrote(**changed)
            unusable(changed)
        self.state_file.unlink()
        self.state_file.mkdir()
        unusable("a directory")

    def test_a_listener_on_every_address_is_asked_on_this_computer(self):
        for host in ("0.0.0.0", "::", "", None):
            with self.subTest(host=host):
                del self.wire.asked[:]
                self.wrote(host=host)
                self.assertEqual(self.call("jobos_computers", {}), self.ANSWERED)
                self.assertEqual(self.asked_at(), {("127.0.0.1", 8899)})

    def test_any_other_host_in_the_file_has_to_be_a_loopback_address(self):
        for host in ("192.0.2.10", "tower", "example.com", "2001:db8::7", "::ffff:127.0.0.1"):
            with self.subTest(host=host):
                del self.wire.opened[:]
                self.wrote(host=host)
                refused = self.call("jobos_computers", self.no_token)
                self.assertIn(f"listens on {host}, which is not a loopback address",
                              refused.get("error", ""))
                self.assertIn(str(self.state_file), refused["error"])
                self.assertEqual(self.wire.opened, [])
        # The name `localhost` is connected to as 127.0.0.1, where the server listens.
        for host, reached in (("127.0.0.1", "127.0.0.1"), ("127.8.9.10", "127.8.9.10"),
                              ("localhost", "127.0.0.1"), ("::1", "::1")):
            with self.subTest(host=host):
                del self.wire.asked[:]
                self.wrote(host=host)
                self.assertEqual(self.call("jobos_computers", {}), self.ANSWERED)
                self.assertEqual(self.asked_at(), {(reached, 8899)})

    def test_the_listener_is_asked_what_it_is_before_each_request_and_without_the_token(self):
        self.wrote()
        for change, port in (({}, 8899), ({"state_file": ""}, 8760)):
            with self.subTest(change=change):
                del self.wire.asked[:], self.wire.waits[:]
                self.assertEqual(self.call("jobos_computers", change), self.ANSWERED)
                self.assertEqual(self.wire.asked, [
                    ("127.0.0.1", port, "/v1/owner/proof", None),
                    ("127.0.0.1", port, "/v1/owner/proof", None),
                    ("127.0.0.1", port, "/v1/owner/jobs", "Bearer the-owner-token-of-tests"),
                    ("127.0.0.1", port, "/v1/owner/proof", None),
                    ("127.0.0.1", port, "/v1/owner/clients", "Bearer the-owner-token-of-tests")])
                # A program that took the server's port may never answer: it is not waited
                # for as long as a server that cuts a picture out of a recording.
                shown = tools.Server.ANSWER_SECONDS
                self.assertEqual(self.wire.waits,
                                 [shown, shown, tools.TIMEOUT, shown, tools.TIMEOUT])
                self.assertLess(tools.Server.ANSWER_SECONDS, tools.TIMEOUT)

    def test_a_listener_that_does_not_answer_as_a_jobos_server_gets_no_token(self):
        """A server that was killed leaves its file behind, and another program may listen
        by now where it did."""
        self.wrote()
        # Something answers, and not with the proof that it holds the token of the file.
        for answer in ((404, {"error": "not_found"}), (500, {"proof": "0" * 64}),
                       (200, {"ok": True}), (200, {"proof": 1}), (200, {"proof": "0" * 64}),
                       (200, {}), (200, [True]), (200, b"<html></html>"), (200, b""),
                       http.client.BadStatusLine("not HTTP")):
            self.wire.answers["/v1/owner/proof"] = answer
            for change, address in (({}, "http://127.0.0.1:8899"),
                                    ({"state_file": ""}, "http://127.0.0.1:8760")):
                with self.subTest(answer=answer, change=change):
                    del self.wire.asked[:]
                    self.assertEqual(self.call("jobos_computers", change), {
                        "error": tools.Server._unshown(address, str(self.token_file),
                                                       os.name == "nt"), "failed": True})
                    self.assertEqual([asked[2:] for asked in self.wire.asked],
                                     [("/v1/owner/proof", None)])
        # Nothing answers: no server runs, and the token file is not so much as read.
        for answer, why in ((ConnectionRefusedError(111, "Connection refused"),
                             "[Errno 111] Connection refused"),
                            (TimeoutError("timed out"), "timed out")):
            self.wire.answers["/v1/owner/proof"] = answer
            # An agent without a state file is told where nothing answers, and why.
            earlier = f"{tools.STOPPED} Nothing answers at http://127.0.0.1:8760 ({why})."
            for change, said in (({}, self.NOT_RUNNING), ({"state_file": ""}, earlier)):
                with self.subTest(answer=answer, change=change):
                    del self.wire.asked[:]
                    refused = self.call("jobos_computers", change | self.no_token)
                    self.assertIn(said, refused.get("error", ""))
                    self.assertIn("jobos server run", refused["error"])
                    self.assertEqual([asked[2:] for asked in self.wire.asked],
                                     [("/v1/owner/proof", None)])
        self.assertEqual(self.call("jobos_computers", {"state_file": ""} | self.no_token),
                         {"error": earlier, "failed": True})

    def test_the_process_that_the_file_names_has_to_exist(self):
        ended = subprocess.Popen([sys.executable, "-c", "pass"])
        ended.wait(30)
        self.wrote(pid=ended.pid)
        refused = self.call("jobos_computers", self.no_token)
        self.assertIn(self.NOT_RUNNING, refused.get("error", ""))
        self.assertEqual(self.wire.opened, [], "its listener was asked all the same")
        self.wrote()        # the control: the process of this test exists
        self.assertEqual(self.call("jobos_computers", {}), self.ANSWERED)

    def test_a_process_is_asked_after_only_where_that_cannot_end_it(self):
        """What asks POSIX whether a process exists ends the process on Windows."""
        # A process that has ended keeps its number while somebody holds it open, and then it
        # has a status of its own. Of one that has more rights Windows tells nothing but that.
        for held, error, asked, status, expected in (
                (77, 0, 1, 259, True), (77, 0, 1, 0, False), (77, 0, 0, 0, True),
                (None, 87, 0, 0, False), (None, 5, 0, 0, True)):
            def told(process, at, asked=asked, status=status):
                at._obj.value = status
                return asked
            kernel = mock.Mock()
            kernel.OpenProcess.return_value = held
            kernel.GetExitCodeProcess.side_effect = told
            with self.subTest(held=held, error=error, asked=asked, status=status), \
                    mock.patch.object(tools.os, "name", "nt"), \
                    mock.patch.object(tools.os, "kill") as kill, \
                    mock.patch("ctypes.WinDLL", return_value=kernel, create=True), \
                    mock.patch("ctypes.get_last_error", return_value=error, create=True):
                self.assertIs(tools.Server._exists(4242), expected)
                kill.assert_not_called()
                kernel.OpenProcess.assert_called_once_with(0x1000, False, 4242)
                self.assertEqual(kernel.CloseHandle.call_args_list, [mock.call(77)] * bool(held))
        for raised, expected in ((None, True), (ProcessLookupError(), False),
                                 (PermissionError(), True)):
            with mock.patch.object(tools.os, "name", "posix"), \
                    mock.patch.object(tools.os, "kill", side_effect=raised) as kill:
                exists = tools.Server._exists(4242)
            self.assertIs(exists, expected, raised)
            kill.assert_called_once_with(4242, 0)


class BesideTheTools(Wired):
    """What fails beside the tools leaves the tools: settings that Hermes cannot give at
    the moment of a call, and a section of the system prompt that Hermes does not take."""

    ANSWERED = {"job": "acme", "computers": []}

    def test_settings_that_cannot_be_read_are_told_in_an_error_and_nothing_is_sent(self):
        context = Context(self.settings)
        load(context)
        context.get_config = mock.Mock(side_effect=OSError("config.yaml cannot be read"))
        for name, args in EVERY_TOOL:
            with self.subTest(tool=name):
                try:
                    answer = context.tools[name][2](args, task_id="t1", session_id="s1")
                except Exception as error:
                    self.fail(f"the tool raised {error!r}")
                self.assertEqual(json.loads(answer), {
                    "error": "The JobOS plugin could not read its settings from Hermes "
                             "(OSError: config.yaml cannot be read).",
                    "failed": True})
        self.assertEqual(self.wire.opened, [], "a connection was made")
        # The settings are read at every call: once Hermes gives them again, a tool answers.
        del context.get_config
        self.assertEqual(json.loads(context.tools["jobos_computers"][2]({})), self.ANSWERED)

    def test_a_section_that_hermes_does_not_take_leaves_the_tools(self):
        context = Context(self.settings)
        context.register_system_prompt_section = mock.Mock(
            side_effect=TypeError("unexpected keyword argument 'position'"))
        with self.assertLogs("jobos.hermes_plugin", "WARNING") as logged:
            try:
                load(context)
            except Exception as error:
                self.fail(f"`register` raised {error!r}")
        self.assertEqual([record.getMessage() for record in logged.records], [
            "The JobOS plugin could not register its section of the system prompt (TypeError: "
            "unexpected keyword argument 'position'). Its tools work all the same."])
        self.assertEqual(len(context.tools), len(EVERY_TOOL))
        self.assertEqual(json.loads(context.tools["jobos_computers"][2]({})), self.ANSWERED)


if __name__ == "__main__":
    unittest.main()
