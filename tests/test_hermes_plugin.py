"""The Hermes plugin's tools, called the way Hermes calls them, against a server that runs here."""

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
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


def local(seconds):
    return datetime.fromtimestamp(seconds).strftime("%Y-%m-%dT%H:%M:%S")


class Wire:
    """A stand-in for `http.client.HTTPConnection` as the plugin uses it, which opens no
    connection. It notes where every connection was meant to go and what every request
    carried, and answers a request from `answers` by its path: a status and what to say,
    as bytes or as something to write as JSON. It is the connection and the answer in one.
    """

    def __init__(self, answers):
        self.answers = answers
        self.opened = []        # (host, port) of every connection the plugin made
        self.asked = []         # (host, port, path, credential) of every request it sent

    def __call__(self, host, port=None, timeout=None):
        self.opened.append((host, port))
        self.host, self.port = host, port
        return self

    def request(self, method, target, headers=None):
        self.path = target.partition("?")[0]
        self.asked.append((self.host, self.port, self.path,
                           (headers or {}).get("Authorization")))

    def getresponse(self):
        self.status, said = self.answers.get(self.path, (404, {"error": "not_found"}))
        self.body = said if isinstance(said, bytes) else json.dumps(said).encode()
        return self

    def read(self):
        return self.body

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
        hermes_plugin.register(context)
        self.assertEqual(self.under("provides_tools"), list(context.tools))
        self.assertEqual({toolset for toolset, _, _ in context.tools.values()}, {"jobos"})
        for name, (_, schema, _) in context.tools.items():
            self.assertEqual(schema["name"], name)
            self.assertEqual(schema["parameters"]["type"], "object")

    def test_it_declares_the_settings_that_are_read(self):
        self.assertEqual(self.under("config_schema"), list(hermes_plugin.SETTINGS))

    def test_its_version_is_the_packages(self):
        self.assertIn(f"version: {jobos.__version__}", self.lines)
        self.assertIn("name: jobos", self.lines)

    def test_no_tool_takes_a_job(self):
        """One agent serves one job. A tool that took a job as an argument would reach others."""
        for schema in (schemas.COMPUTERS, schemas.TIMELINE, schemas.SCREEN):
            self.assertNotIn("job", schema["parameters"]["properties"])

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

        stop, ready = threading.Event(), threading.Event()
        thread = threading.Thread(target=run.serve, args=(self.dirs,), kwargs={
            "listen": "127.0.0.1:0", "stop": stop, "ready": ready})
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(stop.set)
        self.assertTrue(ready.wait(10))
        running = json.loads((self.dirs.state / "server.json").read_text())
        self.url = f"http://127.0.0.1:{running['port']}"

        self.store = Store(run.store_path(self.dirs))
        self.addCleanup(self.store.close)
        self.store.add_job("acme", "Acme Ltd")
        self.store.add_job("globex", "Globex")
        self.laptop, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        self.elsewhere, _ = self.store.pair(self.store.invite("globex"), "other", "windows")
        # A recent moment on a period's boundary, and never one that is still to come.
        self.t0 = int(time.time()) // ring.PERIOD * ring.PERIOD - 2 * ring.PERIOD
        self.settings = {"job": "acme", "server": self.url,
                         "token_file": str(self.dirs.config / "owner-token")}

    def call(self, name, settings=None, **args):
        context = Context(self.settings if settings is None else settings)
        hermes_plugin.register(context)
        # Hermes passes what it knows of the call as keywords.
        answer = context.tools[name][2](args, task_id="t1", session_id="s1")
        self.assertIsInstance(answer, str)
        return json.loads(answer)

    def index(self, client, track, start, job="acme", size=1_500_000, ended=None):
        name = ring.segment_name(track, start)
        self.store.record_segment(client.id, job, name, track, start, size, "0" * 64,
                                  ended=ended)
        return name

    def video(self, client, start, source="testsrc"):
        """An archived video segment of four seconds, 320 by 240, made here."""
        path = Archive(self.dirs.data).path("acme", client.id, self.index(client, "v", start))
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
        self.assertEqual(path.parent, tools.pictures_dir())
        self.assertEqual(path.parent.parent, self.tmp)
        self.assertEqual(answer["at"], local(self.t0 + 2))
        if os.name == "posix":
            self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)

        newest = self.call("jobos_screen")
        self.assertEqual(newest["at"], local(self.t0 + ring.PERIOD), "the newest recording")
        self.assertNotEqual(Path(newest["path"]).read_bytes(), path.read_bytes())

        refused = self.call("jobos_screen", at=local(self.t0 + 200))
        self.assertIn("stopped", refused["error"])
        self.assertNotIn("path", refused)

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
        self.assertEqual(self.call("jobos_screen", computer="tower")["at"], local(self.t0))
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
        self.assertIn(str(where), refused["error"])
        self.assertNotIn("path", refused)

        shutil.rmtree(where)
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        where.symlink_to(elsewhere, target_is_directory=True)
        refused = self.call("jobos_screen")
        self.assertIn(str(where), refused["error"])
        self.assertEqual(list(elsewhere.iterdir()), [], "nothing is written through a link")

    def test_a_picture_that_is_no_longer_kept_is_said_so_with_the_setting(self):
        self.index(self.laptop, "v", self.t0)
        # As a server that keeps video for one day does, two days from now.
        retention.prune(self.store, Archive(self.dirs.data), 1, time.time() + 2 * 86400)
        for args in ({"at": local(self.t0 + 2)}, {}):
            refused = self.call("jobos_screen", **args)
            self.assertIn("no longer kept", refused.get("error", ""), args)
            self.assertIn("keep_video_days", refused["error"])
            self.assertEqual(refused.get("code"), "not_kept")
            self.assertNotIn("path", refused)
        [stretch] = self.call("jobos_timeline", days=2)["stretches"]
        self.assertEqual(stretch["from"], local(self.t0), "the stretch is still listed")

    def test_nothing_recorded_lately_is_said_so(self):
        self.index(self.laptop, "v", self.t0 - 5 * 24 * 3600)
        refused = self.call("jobos_screen")
        self.assertIn("jobos_timeline", refused["error"])

    def test_what_is_wrong_with_the_settings_is_said_with_what_to_do(self):
        for change, said in (
                ({"job": ""}, "hermes plugins config jobos"),
                ({"job": "nowhere"}, "nowhere"),
                ({"server": "tower"}, "http://127.0.0.1:8760"),
                ({"server": "https://127.0.0.1:8760"}, "http://127.0.0.1:8760"),
                ({"server": "http://127.0.0.1:port"}, "http://127.0.0.1:8760"),
                ({"server": "http://127.0.0.1:9"}, "jobos server run"),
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
        hermes_plugin.register(context)
        handler = context.tools["jobos_computers"][2]
        self.assertEqual(json.loads(handler({}))["job"], "acme")
        context.settings["job"] = "globex"
        answer = json.loads(handler({}))
        self.assertEqual((answer["job"], answer["computers"][0]["name"]), ("globex", "other"))

    def test_a_handler_never_raises(self):
        with mock.patch.object(tools.Server, "clients", side_effect=RuntimeError("a fault")):
            self.assertEqual(self.call("jobos_computers"), {"error": "RuntimeError: a fault"})


class Wired(unittest.TestCase):
    """The plugin with a stand-in for its connection, so that a test sees where a request
    was meant to go and no request leaves, whatever the settings say."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.token_file = self.tmp / "owner-token"
        self.token_file.write_text("the-owner-token\n", encoding="utf-8")
        self.wire = Wire({"/v1/owner/jobs": (200, {"jobs": [{"slug": "acme"}]}),
                          "/v1/owner/clients": (200, {"clients": []})})
        patch = mock.patch.object(tools.http.client, "HTTPConnection", self.wire)
        patch.start()
        self.addCleanup(patch.stop)
        self.settings = {"job": "acme", "server": "http://127.0.0.1:8760",
                         "token_file": str(self.token_file)}

    def call(self, name, change, **args):
        context = Context(self.settings | change)
        hermes_plugin.register(context)
        return json.loads(context.tools[name][2](args))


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
            for name, args in (("jobos_computers", {}), ("jobos_timeline", {}),
                               ("jobos_screen", {}), ("jobos_meetings", {}),
                               ("jobos_transcript", {"meeting": "m"})):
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
                              ("http://localhost:8760", "localhost"),
                              ("http://LOCALHOST:8760/", "localhost"),
                              ("http://[::1]:8760", "::1")):
            with self.subTest(address=address):
                del self.wire.asked[:]
                self.assertEqual(self.call("jobos_computers", {"server": address}),
                                 {"job": "acme", "computers": []})
                self.assertEqual({(asked[0], asked[1]) for asked in self.wire.asked},
                                 {(host, 8760)})
                self.assertIn((host, 8760, "/v1/owner/clients", "Bearer the-owner-token"),
                              self.wire.asked)


if __name__ == "__main__":
    unittest.main()
