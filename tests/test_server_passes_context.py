"""What a pass is given when it is made (`passes.Context`): its name and its options, a logger,
a directory of its own, what the records and the archive hold, and the way to ask the server
as its owner does.

The recordings are delivered through a real listener, so the rows and the files are those that
a paired computer leaves."""

import http.client
import inspect
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from jobos import programs, ring
from jobos.server import passes, retention, timeline
from tests import test_server_app as listener

T0 = listener.T0
DAY = 24 * 3600
FFMPEG = shutil.which("ffmpeg")


class Case(listener.ListenerCase):
    """Two jobs, each with a paired computer."""

    def setUp(self):
        super().setUp()
        self.store.add_job("globex", "Globex")
        self.laptop, self.token = self.paired()
        self.tower, self.other = self.paired("globex", "tower")
        self.context = self.given()

    def given(self, name="stand-in", options=None, ffmpeg="ffmpeg"):
        return passes.Context(name, {} if options is None else options, self.store, self.archive,
                              ffmpeg, f"http://{self.host}:{self.port}", listener.OWNER)

    def deliver(self, start, data=b"a recording", track="v", token=None, ended=None):
        """Deliver one segment, as the uploader of a computer does. Returns its name."""
        name = ring.segment_name(track, start)
        status, answer = self.put(token or self.token, data, first=0, name=name, ended=ended)
        self.assertEqual((status, answer), (201, {"complete": True, "received": len(data)}))
        return name


class Own(Case):
    """What is the pass's alone."""

    def test_its_name_is_its_entrys_and_its_options_are_a_copy_of_the_settings(self):
        settings = {"every": 60, "words": ["Acme"]}
        context = self.given("minutes", settings)
        self.assertEqual((context.name, context.options), ("minutes", settings))
        # A pass that is made again finds its options as the settings have them.
        context.options["words"].append("Globex")
        del context.options["every"]
        self.assertEqual(settings, {"every": 60, "words": ["Acme"]})
        self.assertEqual(self.given().options, {})

    def test_its_logger_is_below_the_servers_and_has_its_name(self):
        self.assertEqual(self.context.log.name, "jobos.server.passes.stand-in")
        with self.assertLogs("jobos.server", "INFO") as logged:
            self.context.log.info("counted %d", 3)
        self.assertEqual(logged.output, ["INFO:jobos.server.passes.stand-in:counted 3"])
        # The engines have a logger there as well, and a pass can have their name.
        self.assertIsNot(self.given("engines").log, logging.getLogger("jobos.server.engines"))

    def test_its_directory_is_made_with_the_context_under_the_servers_data(self):
        self.assertEqual(self.context.directory, self.root / "passes" / "stand-in")
        self.assertEqual(list(self.context.directory.iterdir()), [])
        other = self.given("minutes").directory
        self.assertEqual(sorted((self.root / "passes").iterdir()),
                         [other, self.context.directory])

    def test_what_a_pass_keeps_there_is_left_alone(self):
        kept = self.context.directory / "kept.json"
        kept.write_text("{}", encoding="utf-8")
        self.assertEqual(self.given().directory, self.context.directory)
        self.assertEqual(kept.read_text(encoding="utf-8"), "{}")

    @unittest.skipUnless(os.name == "posix", "mode bits are a POSIX matter")
    def test_its_directory_is_closed_to_other_accounts(self):
        for directory in (self.context.directory, self.context.directory.parent):
            self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700, directory)

    def test_the_ffmpeg_is_the_path_at_which_the_server_finds_it(self):
        self.assertEqual(self.given(ffmpeg=sys.executable).ffmpeg, shutil.which(sys.executable))
        self.assertEqual(self.given(ffmpeg="ffmpeg").ffmpeg, programs.find("ffmpeg"))
        missing = self.root / ("later.exe" if os.name == "nt" else "later")
        context = self.given(ffmpeg=str(missing))
        self.assertIsNone(context.ffmpeg)
        missing.touch()
        missing.chmod(0o755)
        self.assertEqual(context.ffmpeg, str(missing), "one that is installed later is found")


class Asking(Case):
    """The address of the running server and the owner's token."""

    def test_with_them_a_pass_asks_the_server_what_its_owner_can(self):
        connection = http.client.HTTPConnection(urlsplit(self.context.server).netloc, timeout=10)
        self.addCleanup(connection.close)
        connection.request("GET", "/v1/owner/jobs", headers={
            "Authorization": f"Bearer {self.context.owner_token}"})
        response = connection.getresponse()
        self.assertEqual((response.status, json.loads(response.read())),
                         (200, {"jobs": [{**job, "zone": None} for job in self.context.jobs()]}))


class Records(Case):
    """What the records and the archive hold."""

    def test_the_jobs_and_the_computers_are_as_the_records_give_them(self):
        self.store.leave(self.tower)
        self.assertEqual([(job["slug"], job["name"]) for job in self.context.jobs()],
                         [("acme", "Acme Ltd"), ("globex", "Globex")])
        self.assertEqual(self.context.jobs(), self.store.jobs())
        self.assertEqual(self.context.clients(), self.store.clients())
        self.assertEqual({client.id: (client.name, client.job, client.ended_at is None)
                          for client in self.context.clients()},
                         {self.laptop: ("laptop", "acme", True),
                          self.tower: ("tower", "globex", False)})

    def test_the_recordings_above_an_arrival_come_with_the_path_of_the_file_of_each(self):
        self.assertEqual(self.context.arrived(0), [])
        wrote = {self.deliver(T0 + 600, b"one", ended=T0 + 700): b"one",
                 self.deliver(T0, b"two", "a", self.other): b"two",
                 self.deliver(T0, b"three"): b"three"}
        found = self.context.arrived(0)
        self.assertEqual([row["name"] for row in found], list(wrote), "the oldest arrival first")
        self.assertEqual([row["path"].read_bytes() for row in found], list(wrote.values()))
        self.assertEqual(found, [row | {"path": self.archive.path(row["job"], row["client"],
                                                                  row["name"])}
                                 for row in self.store.arrived(0, 9)],
                         "beside the path, all that the records have of each")
        self.assertEqual([(row["job"], row["client"], row["ended"]) for row in found],
                         [("acme", self.laptop, T0 + 700), ("globex", self.tower, None),
                          ("acme", self.laptop, None)])
        self.assertEqual(self.context.arrived(found[1]["arrival"]), found[2:])
        self.assertEqual(self.context.arrived(found[2]["arrival"]), [])

    def test_they_are_limited_in_number_and_to_a_job_when_asked(self):
        for place in range(3):
            self.deliver(T0 + place * ring.PERIOD, token=self.other)
            self.deliver(T0 + place * ring.PERIOD)

        def numbers(*asked, **more):
            return [row["arrival"] for row in self.context.arrived(*asked, **more)]

        self.assertEqual(numbers(1, 2), [2, 3])
        self.assertEqual(numbers(0, job="acme"), [2, 4, 6])
        self.assertEqual(numbers(2, 1, "acme"), [4])
        self.assertEqual(numbers(0, limit=4), [1, 2, 3, 4])

    def test_a_hundred_come_where_no_limit_is_given(self):
        for place in range(101):
            self.store.record_segment(self.laptop, "acme", ring.segment_name("v", T0 + place),
                                      "v", T0 + place, 10, "0" * 64)
        self.assertEqual(len(self.context.arrived(0)), 100)

    def test_a_recording_that_is_delivered_a_second_time_comes_again_under_a_new_arrival(self):
        name = self.deliver(T0, b"the first bytes")
        self.deliver(T0 + 300)
        [first, second] = self.context.arrived(0)
        self.assertEqual((first["name"], self.context.arrived(second["arrival"])), (name, []))
        self.deliver(T0, b"other bytes")
        [again] = self.context.arrived(second["arrival"])
        self.assertEqual((again["name"], again["path"]), (name, first["path"]))
        self.assertGreater(again["arrival"], second["arrival"])
        self.assertEqual(again["path"].read_bytes(), b"other bytes")
        self.assertEqual(self.context.arrived(0), [second, again],
                         "the earlier delivery is given no more")

    def test_one_that_is_delivered_twice_between_two_looks_is_seen_once_in_its_newer_form(self):
        self.deliver(T0 - 300)
        [seen] = self.context.arrived(0)
        name = self.deliver(T0, b"the first bytes", ended=T0 + 100)
        self.deliver(T0, b"the second bytes", ended=T0 + 200)
        [row] = self.context.arrived(seen["arrival"])
        self.assertEqual((row["name"], row["ended"], row["path"].read_bytes()),
                         (name, T0 + 200, b"the second bytes"))

    def test_the_order_of_arrival_is_not_the_order_of_recording(self):
        """A computer that was away delivers what it recorded meanwhile when it is back."""
        self.deliver(T0 + 600)
        for start in (T0 - DAY, T0 - DAY + 300):
            self.deliver(start)
        self.assertEqual([row["start"] for row in self.context.arrived(0)],
                         [T0 + 600, T0 - DAY, T0 - DAY + 300])

    def test_a_recording_whose_file_the_server_deleted_comes_without_a_path(self):
        self.deliver(T0 - 3 * DAY, b"old")
        self.deliver(T0 - 3 * DAY, b"sound", "a")
        self.deliver(T0, b"young")
        before = self.context.arrived(0)
        gone = before[0]["path"]
        self.assertEqual(retention.prune(self.store, self.archive, 1, T0 + 600), (1, 3))
        self.assertFalse(gone.exists())
        self.assertEqual(self.context.arrived(before[-1]["arrival"]), [],
                         "a deletion is no arrival")
        self.assertEqual([row["arrival"] for row in self.context.arrived(0)],
                         [row["arrival"] for row in before])
        self.assertEqual([(row["track"], row["path"] and row["path"].read_bytes())
                          for row in self.context.arrived(0)],
                         [("v", None), ("a", b"sound"), ("v", b"young")])

    def test_a_row_that_the_archive_cannot_name_comes_without_a_path(self):
        """An error in its place would come again each time, and a pass would never be given
        what lies behind that row."""
        odd = "v-2026\n0314T101500.mkv"
        self.store.record_segment(self.laptop, "acme", odd, "v", T0, 700, "0" * 64)
        self.deliver(T0)
        self.assertEqual([(row["name"], row["path"] is None) for row in self.context.arrived(0)],
                         [(odd, True), (ring.segment_name("v", T0), False)])


class Pictures(Case):
    """The screen of a job at a moment."""

    def test_a_moment_without_a_picture_is_an_error_with_a_code(self):
        for more in ({}, {"clients": [self.laptop]}):
            with self.assertRaises(Exception) as caught:
                self.context.frame("acme", T0, **more)
            self.assertEqual(getattr(caught.exception, "code", None), "no_picture")

    @unittest.skipUnless(FFMPEG, "needs ffmpeg")
    def test_it_is_the_picture_that_the_timeline_cuts(self):
        path = self.root / "screen.mkv"
        for token, source in ((self.token, "testsrc"), (self.second(), "testsrc2")):
            subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                            f"{source}=size=64x48:rate=5", "-t", "4", str(path)], check=True)
            self.deliver(T0, path.read_bytes(), token=token)
        context = self.given(ffmpeg=FFMPEG)
        with self.assertRaises(timeline.TimelineError) as caught:
            context.frame("acme", T0 + 2)
        self.assertEqual(caught.exception.code, "several_clients")
        pictures = [context.frame("acme", T0 + 2, [client]) for client in (
            self.laptop, caught.exception.more["clients"][0], caught.exception.more["clients"][1])]
        self.assertEqual(len(set(pictures)), 2, "each computer has a screen of its own")
        self.assertEqual(pictures[0], timeline.frame(self.store, self.archive, "acme", T0 + 2,
                                                     [self.laptop], ffmpeg=FFMPEG))
        narrow = context.frame("acme", T0 + 2, [self.laptop], width=32)
        self.assertEqual(narrow, timeline.frame(self.store, self.archive, "acme", T0 + 2,
                                                [self.laptop], 32, FFMPEG))
        self.assertNotEqual(narrow, pictures[0])

    def second(self):
        """The token of a second computer of the job `acme`."""
        return self.paired("acme", "netbook")[1]

    def test_it_is_cut_with_the_ffmpeg_of_the_server(self):
        self.deliver(T0, ended=T0 + 200)
        with self.assertRaises(timeline.TimelineError) as caught:
            self.given(ffmpeg="no-such-ffmpeg").frame("acme", T0 + 1)
        self.assertEqual(caught.exception.code, "no_ffmpeg")


class Document(Case):
    """`docs/passes.md` is what a person writes a pass by, so its tables name everything that
    a pass is given and nothing else."""

    TEXT = (Path(__file__).resolve().parent.parent / "docs" / "passes.md").read_text(
        encoding="utf-8")

    def named(self, heading):
        """What stands as code in the first column of the table under this heading."""
        section = self.TEXT.split(f"\n{heading}\n", 1)[1].split("\n#", 1)[0]
        return [name for row in re.findall(r"^\| (`[^|]*) \|", section, re.M)
                for name in re.findall(r"`([^`]*)`", row)]

    @staticmethod
    def public(thing):
        return [name for name in dir(thing) if not name.startswith("_")]

    def test_the_context(self):
        def written(name):
            found = getattr(self.context, name)
            if not callable(found):
                return f"context.{name}"
            takes = [str(one.replace(annotation=one.empty))
                     for one in inspect.signature(found).parameters.values()]
            return f"context.{name}({', '.join(takes)})"

        self.assertEqual(sorted(self.named("## What a pass is given")),
                         sorted(written(name) for name in self.public(self.context)))

    def test_a_recording(self):
        self.deliver(T0)
        [recording] = self.context.arrived(0)
        self.assertEqual(sorted(self.named("### The recordings")), sorted(recording))

    def test_a_computer(self):
        self.assertEqual(sorted(self.named("### The computers")),
                         sorted(self.public(self.context.clients()[0])))


if __name__ == "__main__":
    unittest.main()
