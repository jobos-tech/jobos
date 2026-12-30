"""The way of the log of the windows to the server, as the upload loop of a recorded computer takes
it: with the report of each minute, after the recordings.

The server is the stand-in of `care_client_support`, which takes the log here once it is new enough.
What is sent is held against the server's own rule for a stretch.
"""

import json
import logging
import os
import threading
import unittest
from unittest import mock

from jobos import files, own_files, ring
from jobos.client import deletions, front_log, pairing, uploader
from jobos.client import run as client_run
from jobos.client.api import Refused, Unreachable, encoded
from jobos.server import text_search
from tests import care_client_support as support

try:
    from jobos.server.front_api import _stretch as read
except ImportError:         # a server that does not take the log yet
    def read(sent):
        """An entry of a request by the rule of `POST /v1/front`, None where it is none."""
        if not isinstance(sent, dict) or not isinstance(sent.get("rows"), list):
            return None
        first, last = sent.get("from"), sent.get("to")
        if not is_moment(first) or not is_moment(last) or first > last:
            return None
        return None if any(not is_row(row) for row in sent["rows"]) else sent

    def is_row(sent):
        if not isinstance(sent, list) or len(sent) != 4 or not is_moment(sent[0]):
            return False
        _at, app, name, title = sent
        return app is name is title is None or (
            isinstance(app, str) and isinstance(name, str) and isinstance(title, str | None))

    def is_moment(value):
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and 0 <= value <= text_search.LATEST)

T0, NOW = support.T0, support.NOW
MAIL = {"app": "firefox", "name": "Firefox", "title": "Mail - user@example.com"}
COUNT = {"app": "calc", "name": "LibreOffice Calc"}
OLDER = ("The server is older than this JobOS and does not take the log of the windows yet. It is "
         "kept here for 30 days.\n")
FULL = (507, {"error": "storage", "message": "the server could not store this"})


class Server(support.Server):
    def __init__(self, clock):
        super().__init__(clock)
        self.takes = True           # whether it knows the log
        self.refusal = None         # the status and the body of another refusal of the log
        self.bodies = []            # what each request with the log had
        self.stretches_kept = []

    def send(self, api, method, path, body, headers):
        if path == "/v1/front" and self.takes is None and not self.away:
            self.requests.append((method, path))
            return 404, b"<html>404 Not Found</html>"       # a proxy that keeps it back
        return super().send(api, method, path, body, headers)

    def answer(self, method, path, body, headers):
        if (method, path) != ("POST", "/v1/front") or not self.takes or self.ended:
            return super().answer(method, path, body, headers)
        self.bodies.append(body)
        if self.refusal:
            return self.refusal
        sent = json.loads(body)["stretches"]
        damaged = [place for place, one in enumerate(sent) if read(one) is None]
        self.stretches_kept += [one for one in sent if read(one) is not None]
        return 200, {"taken": len(sent) - len(damaged), **({"damaged": damaged} if damaged else {})}


class Case(support.Computer):
    def setUp(self):
        self.enterContext(mock.patch.object(support, "Server", Server))
        super().setUp()
        self.enterContext(mock.patch.object(client_run, "time", self.clock))
        self.front = self.dirs.state / "front"
        self.front.mkdir()

    def log(self, start, *windows, ended=None, where=None):
        """A file of the log that begins in the second `start`, with these windows ten seconds
        apart. Returns its name."""
        path = (where or self.front) / front_log.file_name(start)
        path.write_text("".join(json.dumps({"at": start + 10.0 * place, **window}) + "\n"
                                for place, window in enumerate(windows)), "utf-8")
        ended = ring.period_end(start) + 0.4 if ended is None else ended
        os.utime(path, (ended, ended))
        return path.name

    def there(self):
        return sorted(path.name for path in self.front.glob("w-*"))

    def asked(self, path="/v1/front"):
        """How often the server was asked at this address."""
        return [address for _, address in self.server.requests].count(path)


class TheWay(Case):
    def test_a_file_is_a_stretch_from_its_name_to_its_last_write(self):
        self.log(T0 + 2, MAIL, {"left_out": True}, COUNT, ended=T0 + 299.6)
        self.loop().step()
        self.assertEqual(json.loads(self.server.bodies[0]), {"stretches": [
            {"from": T0 + 2, "to": T0 + 299.6, "rows": [
                [T0 + 2.0, "firefox", "Firefox", "Mail - user@example.com"],
                [T0 + 12.0, None, None, None],
                [T0 + 22.0, "calc", "LibreOffice Calc", None]]}]})
        self.assertEqual(self.there(), [])

    def test_what_the_log_itself_writes_is_taken(self):
        writer = front_log.Log(self.front)
        for at in range(T0, T0 + 9):
            writer.look(at, ("firefox", "Firefox", "Mail") if at < T0 + 4 else front_log.LEFT_OUT)
        writer.write()
        self.loop().step()
        self.assertEqual([(one["from"], one["to"], len(one["rows"]))
                          for one in self.server.stretches_kept], [(T0, T0 + 8, 2)])

    def test_the_times_in_which_nobody_touched_the_computer_go_beside_the_windows(self):
        """The lines that say when such a time begins and ends name the window that is there
        already, and that is one window."""
        self.log(T0, MAIL, {**MAIL, "untouched": T0 - 50.0}, {**COUNT, "untouched": T0 - 50.0},
                 COUNT, {"left_out": True}, {"left_out": True, "untouched": T0 + 41.5},
                 ended=T0 + 120.5)
        self.loop().step()
        self.assertEqual(json.loads(self.server.bodies[0]), {"stretches": [
            {"from": T0, "to": T0 + 120.5, "rows": [
                [T0, "firefox", "Firefox", "Mail - user@example.com"],
                [T0 + 20.0, "calc", "LibreOffice Calc", None],
                [T0 + 40.0, None, None, None]],
             "untouched": [[T0 - 50.0, T0 + 30.0], [T0 + 41.5, T0 + 120.5]]}]})

    def test_a_time_without_a_window_has_no_row(self):
        """On a bare desktop the log says that nobody touches the computer, and nothing else. The
        system can stop saying it meanwhile."""
        for ends in ({"untouched": None}, {}):
            with self.subTest(ends=ends):
                self.log(T0, {"untouched": T0 - 60.0}, ends, ended=T0 + 10.5)
                self.loop().step()
                self.assertEqual(json.loads(self.server.bodies.pop()), {"stretches": [
                    {"from": T0, "to": T0 + 10.5, "rows": [],
                     "untouched": [[T0 - 60.0, T0 + 10.0]]}]})

    def test_a_computer_that_was_touched_all_the_time_says_that_there_are_none(self):
        """Of one that says nothing of it nothing is said."""
        self.log(T0, MAIL, {**COUNT, "untouched": None})
        self.log(T0 + 300, MAIL, COUNT)
        self.loop().step()
        self.assertEqual([one.get("untouched") for one in self.server.stretches_kept], [[], None])

    def test_it_goes_with_the_report_of_each_minute_and_after_the_recordings(self):
        loop = self.loop(report_every=60.0)
        for start in (T0, T0 + 300):
            self.recording("v", start)
            self.log(start, MAIL)
            loop.step()
            addresses = [path for _, path in self.server.requests]
            self.assertTrue(addresses[0].startswith("/v1/segments/"))
            self.assertEqual(addresses[-2:], ["/v1/status", "/v1/front"])
            self.server.requests.clear()
            self.log(start + 1, MAIL)
            self.clock.now += 59
            loop.step()
            self.assertEqual(self.asked(), 0)       # no report is due
            self.clock.now += 1

    def test_a_file_that_is_still_written_waits(self):
        """Also where a later one is there: two feeders overlap at the end of a period."""
        self.log(T0 + 900, MAIL, ended=NOW - 9.9)
        self.log(T0 + 901, MAIL, ended=NOW - 10)
        self.log(T0 + 950, MAIL, ended=NOW + 3600)      # the clock was set back since
        self.loop().step()
        self.assertEqual(self.there(), [front_log.file_name(T0 + 900)])

    def asked_for(self, loop):
        """Make the pass that somebody asks for, as the recorder does once it has closed its film
        for a question about the last minutes."""
        client_run.ask_for_a_pass(self.dirs)
        loop.wait(threading.Event(), 0)
        loop.step()

    def test_a_pass_that_was_asked_for_brings_what_is_in_it_up_to_now(self):
        """After what nobody writes any more. The files that somebody can still be writing stay."""
        loop = self.loop()
        loop.step()
        self.log(T0, MAIL)
        names = [self.log(T0 + 900, MAIL, ended=NOW - 9.9), self.log(T0 + 930, COUNT, ended=NOW)]
        self.asked_for(loop)
        self.assertEqual([[(one["from"], one["to"]) for one in json.loads(body)["stretches"]]
                          for body in self.server.bodies],
                         [[(T0, T0 + 300.4)], [(T0 + 900, NOW - 9.9), (T0 + 930, NOW)]])
        self.assertEqual(self.there(), names)

    def test_they_go_again_once_nobody_writes_them(self):
        """With what was written meanwhile, which takes the place of what came first."""
        loop = self.loop(report_every=60.0)
        self.log(T0 + 900, MAIL, ended=NOW - 1)
        self.asked_for(loop)
        self.clock.now += 60
        self.log(T0 + 900, MAIL, COUNT, ended=self.clock.now)
        self.server.requests.clear()
        loop.step()
        self.assertEqual((self.asked("/v1/status"), self.asked()), (1, 0), "nobody asked for it")
        self.clock.now += 60
        loop.step()
        self.assertEqual([len(one["rows"]) for one in self.server.stretches_kept], [1, 2])
        self.assertEqual(self.there(), [])

    def test_of_those_none_is_deleted_that_says_nothing_yet_or_cannot_be_read(self):
        """Somebody can be about to write the first line."""
        loop = self.loop()
        for start, words in ((900, ""), (910, "no line of the log\n")):
            path = self.front / front_log.file_name(T0 + start)
            path.write_text(words, "utf-8")
            os.utime(path, (NOW, NOW))
        with self.assertNoLogs("jobos.client", "WARNING"):
            self.asked_for(loop)
        self.assertEqual((self.asked(), len(self.there())), (0, 2))

    def test_nor_does_one_go_of_which_a_deletion_is_about_to_take_the_time(self):
        self.log(T0 + 900, MAIL, ended=NOW)
        with mock.patch.object(deletions, "stretches", return_value=[(T0 + 900, NOW)]):
            self.asked_for(self.loop())
        self.assertEqual(self.asked(), 0)

    def test_a_server_that_does_not_take_the_log_is_asked_once(self):
        self.server.takes = False
        self.log(T0 + 900, MAIL, ended=NOW)
        self.asked_for(self.loop())
        self.assertEqual((self.asked(), len(self.there())), (1, 1))
        self.assertEqual(files.read_json(client_run.untaken_file(self.dirs))["older"], True)

    def test_once_a_pause_has_closed_the_files_the_log_goes_at_once(self):
        """`jobos client leave` pauses the recording and waits only for the recordings."""
        loop = self.loop()
        loop.step()
        self.log(T0 + 900, MAIL, ended=NOW)
        loop.step()
        self.assertEqual(self.asked(), 0)
        self.paused_and_closed()
        loop.step()
        self.assertEqual((self.asked(), self.there()), (1, []))

    def test_a_recorder_that_has_ended_sends_the_last_file_too(self):
        self.log(T0 + 900, MAIL, ended=NOW)
        client_run.deliver_the_rest(self.dirs)
        self.assertEqual(self.there(), [])
        self.log(T0 + 901, MAIL, ended=NOW)
        self.server.refusal = FULL
        client_run.deliver_the_rest(self.dirs)      # raises nothing: it goes at the next start
        self.assertEqual(self.there(), [front_log.file_name(T0 + 901)])

    def test_the_command_that_makes_one_pass_sends_it(self):
        self.log(T0, MAIL)
        self.assertEqual(self.command("upload", "--once")[0], 0)
        self.assertEqual(self.there(), [])

    def test_the_log_is_where_the_settings_of_the_recorder_have_it(self):
        other = self.home / "elsewhere"
        (other / "front").mkdir(parents=True)
        files.write_json(self.dirs.config / "recorder.json", {"state_dir": str(other)})
        self.log(T0, MAIL, where=other / "front")
        self.loop().step()
        self.assertEqual((self.asked(), list((other / "front").iterdir())), (1, []))

    def test_no_other_file_is_sent_or_deleted(self):
        others = ["list.json", "now.json", "w-20260314T101500.jsonl.bak", "w-20261399T101500.jsonl",
                  "x-20260314T101500.jsonl"]
        for name in others:
            (self.front / name).write_text("{}\n")
        self.loop().step()
        self.assertEqual(self.asked(), 0)
        self.assertEqual(sorted(path.name for path in self.front.iterdir()), sorted(others))


class WhatHappens(Case):
    """The table of what can come between the log and the server."""

    def test_an_older_server_leaves_the_files_and_the_recordings_go_on_as_before(self):
        self.server.takes = False
        name, loop = self.log(T0, MAIL), self.loop(report_every=60.0)
        for minute in range(61):
            sent = self.recording("v", T0 + minute)
            self.assertIn(loop.step(), (0.0, 15.0))         # and raises nothing
            self.assertIn(sent, self.server.kept)
            self.assertEqual(self.asked(), 1 if minute < 60 else 2)     # again after an hour
            self.clock.now += 60
        self.assertEqual(self.there(), [name])
        self.assertFalse(client_run.unanswered_file(self.dirs).exists())
        self.loop().step()                                  # and at the next start of the recorder
        self.assertEqual(self.asked(), 3)
        self.assertIn(OLDER, self.command("status")[1])

    def test_once_that_server_is_brought_up_to_date_what_has_waited_goes(self):
        self.server.takes = False
        for start in range(T0 - 3000, T0, 300):
            self.log(start, MAIL)
        self.loop().step()
        self.server.takes = True
        self.loop().step()
        self.assertEqual(([one["from"] for one in self.server.stretches_kept], self.there()),
                         ([*range(T0 - 3000, T0, 300)], []))
        self.assertNotIn("log of the windows", self.command("status")[1])

    def test_a_proxy_that_does_not_pass_the_log_on_holds_up_no_recording(self):
        self.server.takes = None
        name, loop = self.log(T0, MAIL), self.loop(report_every=0.0)
        for _ in range(3):
            loop.step()
        self.assertEqual((self.asked(), self.asked("/v1/status"), self.there()), (1, 3, [name]))
        self.assertFalse(client_run.unanswered_file(self.dirs).exists())
        self.assertIn("The log of the windows does not reach the server: what stands in front of "
                      "it does not pass on `/v1/front`. It is kept here for 30 days.\n",
                      self.command("status")[1])

    def test_an_answer_that_is_not_that_of_a_server_which_took_the_log_deletes_nothing(self):
        for answer in ({}, {"taken": "2"}, {"taken": True}, {"taken": 1, "damaged": 0}):
            with self.subTest(answer):
                name, self.server.refusal = self.log(T0, MAIL), (200, answer)
                self.loop().step()
                self.assertEqual(self.there(), [name])

    def test_what_is_noted_of_one_pairing_is_not_said_of_the_next(self):
        client_run.untaken_file(self.dirs).write_text('{"client": "c_other", "older": true}')
        self.assertIsNone(client_run.windows_wait(self.dirs, self.known))
        for damaged in ("[]", "{"):
            client_run.untaken_file(self.dirs).write_text(damaged)
            self.assertIsNone(client_run.windows_wait(self.dirs, self.known))

    def test_a_day_without_a_server_goes_in_one_request_and_nothing_is_missing(self):
        """Eight hours of work. The first pass that reaches the server has a second for the
        recordings, and brings the whole log all the same."""
        self.server.away, loop, starts = True, self.loop(report_every=60.0), range(
            T0, T0 + 8 * 3600, ring.PERIOD)
        self.clock.now = T0 + 9 * 3600
        for start in starts:
            self.recording("v", start)
            self.log(start, MAIL, COUNT, {"left_out": True}, MAIL)
        for _ in range(3):
            with self.assertRaises(Unreachable):
                loop.step()
            loop.failures += 1
            self.clock.now += 60
        self.server.away = False
        with mock.patch.object(uploader.Uploader, "run_once", autospec=True,
                               return_value=uploader.Pass(waiting=96)) as passes:
            loop.step()
        self.assertEqual(passes.call_args.kwargs["budget_seconds"], client_run.TRY_BUDGET)
        self.assertEqual((self.asked(), self.there()), (1, []))
        self.assertEqual([(one["from"], one["to"], [row[1] for row in one["rows"]])
                          for one in self.server.stretches_kept],
                         [(start, start + 300.4, ["firefox", "calc", None, "firefox"])
                          for start in starts])

    def test_more_than_one_request_can_have_goes_in_several(self):
        for start in range(T0, T0 + 450):
            self.log(start, MAIL)
        self.clock.now = T0 + 3600
        self.loop().step()
        self.assertEqual([len(json.loads(body)["stretches"]) for body in self.server.bodies],
                         [200, 200, 50])
        self.server.bodies.clear()
        for start in range(T0, T0 + 10):
            self.log(start, *[{**MAIL, "title": one * 300} for one in "\u00e9\u00e8"] * 15)
        self.loop().step()
        self.assertEqual(self.there(), [])
        self.assertGreater(len(self.server.bodies), 1)
        self.assertLessEqual(max(map(len, self.server.bodies)), 256 * 1024)
        self.assertGreater(len(self.server.bodies[0]), 200 * 1024)
        self.assertEqual([one["from"] for one in self.server.stretches_kept][-10:],
                         [*range(T0, T0 + 10)])

    def noted(self, *windows, first=T0):
        """What the program that judges the pictures writes where each of these windows is in front
        for a second and a half."""
        noted = front_log.Log(self.front)
        for place, window in enumerate(windows):
            for at in (first + 2 * place, first + 2 * place + 1.5):
                noted.look(at, window)
        noted.write()

    def test_a_title_arrives_whole_so_that_the_server_can_take_out_what_is_secret(self):
        """The server takes the number of a card out of a title and shortens it after that. Nobody
        can tell the half of a number, so half of one would be kept."""
        title = "x" * 285 + " 4111" + " 1111" * 3
        self.noted(("firefox", "Firefox", title))
        self.loop().step()
        self.assertEqual(self.server.stretches_kept[0]["rows"], [[T0, "firefox", "Firefox", title]])

    def test_the_longest_titles_are_sent_as_well(self):
        """Each of these characters takes twelve bytes in a file and in a request."""
        name, title = "\U0001f511" * 300, "\U0001f511" * 4000
        self.noted(*[(f"{place}{name[1:]}", name, title) for place in range(3)])
        self.loop().step()
        self.assertEqual([len(row[3]) for one in self.server.stretches_kept for row in one["rows"]],
                         [4000] * 3)
        self.assertEqual(self.there(), [])

    def test_a_server_whose_disk_is_full_gets_them_again_as_it_gets_recordings(self):
        name, self.server.refusal = self.log(T0, MAIL), FULL
        loop = self.loop(report_every=60.0)
        with self.assertRaises(Refused):
            loop.step()
        self.assertEqual(self.there(), [name])
        self.server.refusal = None
        self.clock.now += 60
        loop.step()
        self.assertEqual((self.asked(), self.there()), (2, []))

    def test_a_damaged_file_does_not_hold_up_the_others(self):
        """One is damaged so that this computer finds it out, and one so that the server does."""
        good, odd, bad, also = (T0 + 60 * place for place in range(4))
        self.log(good, MAIL)
        self.log(odd, {**MAIL, "name": 7})
        (self.front / self.log(bad)).write_bytes(b"\0" * 40 + b"\nMail - user@example.com\n")
        os.utime(self.front / front_log.file_name(bad), (T0, T0))
        self.log(also, COUNT)
        with self.assertLogs("jobos.client", logging.WARNING) as said:
            self.loop().step()
        self.assertEqual([one["from"] for one in self.server.stretches_kept], [good, also])
        self.assertEqual(self.there(), [])
        self.assertEqual([record.getMessage().partition(":")[0] for record in said.records],
                         [f"deleted {front_log.file_name(one)} of the log of the windows"
                          for one in (bad, odd)])
        self.assertNotIn("Mail", str(said.output))

    def test_a_file_with_anything_else_than_lines_of_the_log_is_damaged(self):
        for other in (b"Mail", b"7", b"[]", b"\xff", b"", b'{"app": "Mail"}',
                      b'{"at": 1, "app": "Mail"}',
                      b'{"at": 1, "app": "Mail", "name": "Mail", "untouched": "then"}'):
            with self.subTest(other):
                path = self.front / self.log(T0, COUNT)
                path.write_bytes(path.read_bytes() + other + b"\n")
                one, = front_log.written(self.front)
                with self.assertRaisesRegex(ValueError, "^it holds something else than lines of"):
                    front_log.entry(one)

    def test_a_line_at_which_the_program_was_ended_costs_no_other(self):
        path = self.front / self.log(T0, MAIL, COUNT)
        path.write_bytes(path.read_bytes() + b'{"at": 1773')
        os.utime(path, (T0 + 30, T0 + 30))
        (self.front / self.log(T0 + 60)).write_bytes(b'{"at": 1773')
        self.loop().step()
        self.assertEqual([(one["from"], one["to"], len(one["rows"]))
                          for one in self.server.stretches_kept], [(T0, T0 + 30, 2)])
        self.assertEqual(self.there(), [])

    def test_a_file_that_is_larger_than_any_is_not_read(self):
        name = self.log(T0, *[MAIL] * 3000)
        with self.assertLogs("jobos.client", logging.WARNING) as said:
            self.loop().step()
        self.assertIn(f"deleted {name}", said.output[0])
        self.assertEqual((self.asked(), self.there()), (0, []))

    def test_what_a_line_has_beside_left_out_is_not_sent(self):
        self.log(T0, {**MAIL, "left_out": True})
        self.loop().step()
        self.assertEqual(self.server.stretches_kept[0]["rows"], [[T0, None, None, None]])
        self.assertNotIn(b"Mail", self.server.bodies[0])

    def test_a_file_that_was_written_last_before_its_name_is_a_stretch_all_the_same(self):
        """Where two programs began one in the same second, the later one has the next name."""
        self.log(T0 + 1, {"left_out": True}, ended=T0 + 0.6)
        self.loop().step()
        self.assertEqual([(one["from"], one["to"]) for one in self.server.stretches_kept],
                         [(T0 + 1, T0 + 1)])

    def test_files_from_before_the_pairing_are_not_sent(self):
        since = pairing.recorded_since(self.dirs, self.known)
        self.log(since - 1, MAIL)
        self.log(since, COUNT)
        self.loop().step()
        self.assertEqual([one["from"] for one in self.server.stretches_kept], [since])

    def test_nothing_goes_to_a_server_whose_pairing_has_just_ended(self):
        """The person leaves and pairs the computer anew while the files are looked for."""
        self.log(T0, MAIL)
        api, found = client_run.Api(self.known.server, support.TOKEN), front_log.written

        def written(directory):
            files_there = found(directory)
            pairing.save(self.dirs, pairing.Pairing("http://192.0.2.20:8760", "c_fedcba987654",
                                                    "another", {"slug": "globex"}))
            return files_there
        with mock.patch.object(front_log, "written", written), \
                self.assertRaises(pairing.Undated):
            client_run.send_windows(self.dirs, self.known, api)
        self.assertEqual(self.asked(), 0)

    def test_a_pairing_that_the_server_has_ended_is_forgotten(self):
        self.log(T0, MAIL)
        self.server.sees = lambda path: setattr(
            self.server, "ended", "revoked" if path == "/v1/front" else None)
        with self.assertLogs("jobos.client"):
            self.assertEqual(self.loop().step(), 0.0)
        self.assertIsNone(pairing.load(self.dirs))


class ANewPairing(Case):
    def test_its_server_is_asked_at_once(self):
        """The one before it did not take the log, and would be asked again in an hour."""
        self.server.takes, loop = False, self.loop()
        self.log(T0, MAIL)
        loop.step()
        self.server.takes = True
        pairing.save(self.dirs, pairing.Pairing("http://192.0.2.20:8760", "c_fedcba987654",
                                                support.TOKEN, {"slug": "acme"}))
        loop.step()
        self.assertEqual(self.asked(), 2)

    def test_what_is_noted_is_a_working_file_of_jobos(self):
        self.server.takes = False
        self.log(T0, MAIL)
        self.loop().step()
        path = str(client_run.untaken_file(self.dirs))
        self.assertEqual([entry.what for entry in own_files.walk(self.dirs) if entry.path == path],
                         [own_files.Class.WORKING])


class TheMeasure(unittest.TestCase):
    def test_the_limits_are_those_of_the_server(self):
        try:
            from jobos.server import front_api
        except ImportError:
            self.skipTest("this server does not take the log yet")
        self.assertEqual(
            (client_run.FRONT_STRETCHES, client_run.FRONT_BYTES, front_log.TITLE_LONGEST),
            (front_api.STRETCHES, front_api.BODY_BYTES, front_api.BOUND))

    def test_the_largest_file_fits_into_a_request(self):
        self.assertLess(len(encoded({"stretches": []})) + front_log.LARGEST_BYTES,
                        client_run.FRONT_BYTES)


if __name__ == "__main__":
    unittest.main()
