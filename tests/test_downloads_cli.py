"""`jobos server download`: what each command prints, what it refuses, and what it writes. The job's
clock is UTC, so the times stand here as they are printed. A stand-in makes the files."""

import json
import os
import shutil
import unittest
from pathlib import Path
from unittest import mock

from jobos import autostart, files, ring
from jobos.server import building, clock, downloads, downloads_cli, pieces, running
from jobos.server.building import Made
from jobos.server.downloads import GIGABYTE
from tests.care_records_case import P, T0
from tests.documents import flat, read
from tests.test_care_records_commands import CommandCase, Keyboard
from tests.test_downloads_deletion import Builds

ASKS = "\nBuild it? [y/N] "
WHOSE = "Times are acme's clock, UTC.\n"
STANDS = "Where it stands: jobos server download list acme\n"
WAITS = "Download 1 of acme is asked for. The running server builds it.\n" + STANDS


class Case(Builds, CommandCase):
    """`studio` recorded the picture of 10:15 to 10:20, of 10:21:40 to 10:25 and of 10:25 to 10:30,
    and the sound of 10:20 to 10:25."""

    def setUp(self):
        super().setUp()
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")

    def download(self, *words, keyboard=None):
        return self.command("download", *words, keyboard=keyboard)

    def add(self, *words, keyboard=None):
        return self.download("add", "acme", *words, keyboard=keyboard)

    def refuses(self, said, *words):
        """That a command prints this line alone and has the status 1."""
        self.assertEqual(self.download(*words), (1, "", f"jobos: {said}\n"))

    def recorded(self, name, start, ended):
        client = self.paired(name)
        self.deliver(client, T0 + start, T0 + ended)
        return client


class Adding(Case):
    STRETCH = ("--from", "2026-03-14T10:16:00", "--to", "2026-03-14T10:17:00")
    HOLDS = ("The file begins at 2026-03-14 10:16:00 +00:00 and ends at 2026-03-14 10:17:00 "
             "+00:00. It takes up to about 4 MB.\n" + WHOSE)

    def test_it_says_what_the_file_holds_and_asks_for_it_at_y(self):
        for typed in ("n", "", "yes please"):
            self.assertEqual(self.add(*self.STRETCH, keyboard=Keyboard(typed)),
                             (1, self.HOLDS + ASKS + "Nothing is built.\n", ""))
        self.assertEqual(self.states(), {})
        self.assertEqual(self.add(*self.STRETCH, keyboard=Keyboard("y")),
                         (0, self.HOLDS + ASKS + WAITS, ""))
        [made] = self.downloads.listed("acme")
        self.assertEqual((made["first"], made["last"], made["clients"], made["state"]),
                         (T0 + 60, T0 + 120, [self.laptop.id], "waiting"))
        [line] = self.store.changes.listed("acme", 1)
        self.assertEqual((line["way"], line["what"]), ("command", "download_asked"))

    def test_with_yes_it_does_not_ask_and_without_somebody_to_ask_it_needs_it(self):
        with mock.patch.object(building, "cut", side_effect=AssertionError("it looked")):
            self.assertEqual(self.add(*self.STRETCH), (
                1, "", "jobos: nobody is there to be asked whether the file is to be built. "
                       "`--yes` has it built without the question\n"))
        self.assertEqual(self.add(*self.STRETCH, "--yes"), (0, self.HOLDS + WAITS, ""))

    def test_without_a_server_it_says_what_builds_the_file(self):
        """A server that was killed has left its file behind."""
        with mock.patch.object(running, "alive", return_value=False):
            self.assertEqual(self.add(*self.STRETCH, "--yes"), (
                0, self.HOLDS + "Download 1 of acme is asked for. No server runs on this computer "
                                "now. It is built when one does: jobos server run\n" + STANDS, ""))
            with mock.patch.object(autostart, "has_entry", {"server": True}.get):
                self.assertIn(" when one does: jobos server autostart on\n",
                              self.add(*self.STRETCH, "--yes")[1])

    def test_it_says_how_far_before_the_stretch_the_file_begins_and_what_is_not_in_it(self):
        for before, begins, said in ((2.7, "10:15:57", "3 seconds"), (0.3, "10:15:59", "1 second")):
            with mock.patch.object(building, "cut",
                                   lambda archive, job, picture, first, ffmpeg: first - before):
                _, out, _ = self.add("--from", "2026-03-14T10:16:00", "--to",
                                     "2026-03-14T10:22:00", keyboard=Keyboard("n"))
            self.assertEqual(out, (
                f"The file begins at 2026-03-14 {begins} +00:00, {said} before the stretch, "
                "because the picture can be cut there, and ends at 2026-03-14 10:22:00 +00:00. It "
                "takes up to about 6 MB.\n"
                "Not in it: 10:19:59 to 10:21:40, where there is sound and no picture.\n"
                + WHOSE + ASKS + "Nothing is built.\n"))

    def test_a_time_that_comes_twice_has_its_offset_in_what_is_missing(self):
        """The clock is put back by an hour at 10:20, so 9:20 to 10:20 comes twice."""
        by = clock.Clock("acme", "Some/Where", True,
                         lambda seconds: 0 if seconds < T0 + P else -3600)
        self.assertEqual(downloads_cli._missing(
            {"from": T0 + P - 60, "to": T0 + 3 * P, "why": "nothing"}, by),
            "10:19:00 +00:00 to 09:30:00 -01:00, where there is no recording")

    def test_every_reason_for_a_gap_has_its_words(self):
        self.assertEqual(set(downloads_cli.WHY), set(pieces.WHY))

    def test_a_size_that_is_an_estimate_is_a_whole_number_of_megabytes(self):
        for count, said in ((1, "1 MB"), (1_499_999, "1 MB"), (61_300_000, "61 MB"),
                            (999_000_000, "999 MB"), (1_000_000_000, "1.0 GB"),
                            (2_340_000_000, "2.3 GB")):
            with self.subTest(count=count):
                self.assertEqual(downloads_cli._about(count), said)

    def test_a_stretch_up_to_now(self):
        self.now = T0 + 3 * P + 0.6
        self.assertEqual(self.add("--last", "10m", "--yes")[0], 0)
        self.assertEqual([(one["first"] - T0, one["last"] - T0)
                          for one in self.downloads.listed("acme")], [(P, 3 * P)])

    def test_a_meeting_names_its_stretch_and_its_computer(self):
        tower = self.paired("tower")
        self.day(self.laptop, T0 + 3 * P, "qqqqLLLLqqqq")
        for number in range(3, 15):
            for client in (self.laptop, tower):
                self.deliver(client, T0 + number * P, T0 + (number + 1) * P - 1)
        self.watch.once()
        [meeting] = self.store.meetings("acme")
        self.assertEqual(self.add("--meeting", meeting["id"], "--yes")[0], 0)
        self.assertEqual(self.add("--meeting", meeting["id"], "--client", "tower", "--yes")[0], 0)
        self.assertEqual([(one["clients"], one["first"], one["last"])
                          for one in self.downloads.listed("acme")],
                         [([client.id], meeting["start"], meeting["end"])
                          for client in (tower, self.laptop)])
        self.refuses("the job acme has no meeting 20260314T1015-ab12",
                     "add", "acme", "--meeting", "20260314T1015-ab12", "--yes")

    def test_a_meeting_that_may_still_be_going_on_is_taken_as_far_as_it_goes(self):
        """The records end it later than its last recording. What lies between is being recorded,
        and a file that said there was no recording would say something wrong."""
        self.day(self.laptop, T0 + 3 * P, "qqqqLLLL")
        for number in range(3, 11):
            self.deliver(self.laptop, T0 + number * P, T0 + (number + 1) * P - 1)
        self.now = T0 + 11 * P + 30
        self.watch.once()
        [meeting] = self.store.meetings("acme", open=True)
        self.assertEqual((meeting["open"], meeting["end"]), (1, T0 + 12 * P))
        status, said, _ = self.add("--meeting", meeting["id"], "--yes")
        self.assertEqual(status, 0)
        self.assertNotIn("Not in it", said)
        [made] = self.downloads.listed("acme")
        self.assertEqual((made["first"], made["last"]), (meeting["start"], T0 + 11 * P))

    def test_of_several_computers_one_has_to_be_named(self):
        tower = self.recorded("tower", 0, P)
        named = " and ".join(client.name for client in self.store.clients()
                             if client.id in (tower.id, self.laptop.id))
        status, out, err = self.add(*self.STRETCH, "--yes")
        self.assertEqual((status, out), (1, ""))
        self.assertIn("more than one computer was recorded then: ", err)
        self.assertIn("Name one with --client.", err)
        for name in named.split(" and "):
            self.assertIn(name, err)
        self.assertEqual(self.add(*self.STRETCH, "--client", "tower", "--yes")[0], 0)
        self.assertEqual(self.downloads.listed("acme")[0]["clients"], [tower.id])
        for name in ("", "nobody"):
            status, out, err = self.add(*self.STRETCH, "--client", name, "--yes")
            self.assertEqual((status, out), (1, ""))
            self.assertIn(f"no computer of this job is named {name}; there are: ", err)

    def test_what_is_refused_has_the_sentence_of_the_request(self):
        ten = ("add", "acme", "--from", "2026-03-14T10:16:00", "--to", "2026-03-14T10:16:10",
               "--yes")
        self.refuses("a file is 20 seconds long at the least, and this stretch has 10", *ten)
        self.refuses("no picture was recorded for acme in that stretch", "add", "acme", "--from",
                     "2026-03-14T08:00:00", "--to", "2026-03-14T08:10:00", "--yes")
        self.refuses('there is no job called globex. Your job is acme ("Acme Ltd").', "add",
                     "globex", "--last", "10m", "--yes")
        self.assertEqual(self.states(), {})

    def test_the_settings_of_the_server_hold_here_too(self):
        given, real = [], downloads_cli.Downloads

        def made(*arguments):
            given.append(arguments)
            return real(*arguments)

        with mock.patch.object(downloads_cli, "Downloads", made):
            self.download("list", "acme")
            files.write_json(self.dirs.config / "server.json", {
                "downloads_gb": 0, "min_free_gb": 7, "ffmpeg": "/opt/ffmpeg"})
            self.refuses("this server builds no downloads: downloads_gb in its server.json is 0",
                         "add", "acme", *self.STRETCH, "--yes")
        self.assertEqual([(archive.root, archive.reserve // GIGABYTE, ffmpeg, limit)
                          for _, archive, ffmpeg, limit in given],
                         [(self.data, 5, "ffmpeg", 10), (self.data, 7, "/opt/ffmpeg", 0)])

    def test_a_time_by_a_clock_that_this_computer_does_not_know_needs_its_offset(self):
        with self.store.transaction() as db:
            db.execute("UPDATE job_settings SET value = '\"Nowhere/Else\"' WHERE name = 'zone'")
        status, _, err = self.add(*self.STRETCH, "--yes")
        self.assertEqual(status, 1)
        self.assertIn("offset", err)
        self.assertEqual(self.add("--from", "2026-03-14T10:16+00:00", "--to",
                                  "2026-03-14T10:17+00:00", "--yes")[0], 0)

    def test_what_the_parser_refuses(self):
        for words in ((), ("--last", "10m", "--meeting", "x"), ("--last", "10m", "--to", "x")):
            with self.subTest(words=words):
                status, out, err = self.add(*words)
                self.assertEqual((status, out), (2, ""))
                self.assertIn("usage: jobos server download add", err)


class Listing(Case):
    def test_each_line_says_the_stretch_the_computer_and_how_it_stands(self):
        self.assertEqual(self.ready(2 * P + 60, 2 * P + 120), 1)
        for number in range(9):
            self.asked(20 * number, 20 * number + 60)
        three = json.dumps([{"begins": T0 + 60 * file} for file in range(3)])
        with self.store.transaction() as db:
            db.execute("UPDATE downloads SET bytes = 0")
            db.execute("UPDATE downloads SET bytes = 48100000 WHERE number = 1")
            db.execute("UPDATE downloads SET bytes = 1500000000, files = ?, state = 'ready' WHERE "
                       "number = 2", (three,))
            db.execute("UPDATE downloads SET state = 'failed', reason = 'ffmpeg was not found on "
                       "the server' WHERE number = 3")
            db.execute("UPDATE downloads SET state = 'canceled' WHERE number = 4")
            db.execute("UPDATE downloads SET state = 'removing' WHERE number BETWEEN 5 AND 8")
            db.execute("UPDATE downloads SET state = 'running', done = 2, count = 5 WHERE "
                       "number = 9")
        self.assertEqual(self.download("list", "acme"), (0, (
            "10  2026-03-14 10:17:40 to 10:18:40  studio  waits\n"
            "9   2026-03-14 10:17:20 to 10:18:20  studio  is being built, 2 of 5\n"
            "4   2026-03-14 10:15:40 to 10:16:40  studio  canceled\n"
            "3   2026-03-14 10:15:20 to 10:16:20  studio  failed: ffmpeg was not found on the "
            "server\n"
            "2   2026-03-14 10:15:00 to 10:16:00  studio  1.5 GB in 3 files, because the picture "
            "changed its form at 10:16:00 and at 10:17:00\n"
            "1   2026-03-14 10:26:00 to 10:27:00  studio  48.1 MB\n"
            "The downloads of all jobs take 1.5 GB of 10 GB, with what is reserved for those that "
            "are not built yet. Save one with: jobos server download save acme NUMBER\n" + WHOSE),
            ""))

    def test_nothing_is_said_of_saving_where_none_is_ready(self):
        self.asked(0, 60)
        self.assertEqual(self.download("list", "acme")[1].splitlines()[1],
                         f"The downloads of all jobs take {self.downloads.taken() / 1e6:.1f} MB of "
                         "10 GB, with what is reserved for those that are not built yet.")

    def test_json_is_the_answer_of_the_request(self):
        self.ready(0, 60)
        self.service.downloads = self.downloads
        status, out, _ = self.download("list", "acme", "--json")
        answer = self.ask("GET", "/v1/owner/jobs/acme/downloads", self.service.owner_token)
        self.assertEqual((200, json.loads(out)), answer)
        self.assertEqual(status, 0)

    def test_a_job_without_a_download_and_a_job_that_is_not_there(self):
        self.assertEqual(self.download("list", "acme"), (0, "acme has no download.\n", ""))
        self.refuses('there is no job called globex. Your job is acme ("Acme Ltd").', "list",
                     "globex")

    def test_a_computers_name_does_not_drive_the_terminal(self):
        with self.store.transaction() as db:
            db.execute("UPDATE clients SET name = ? WHERE id = ?", ("a\x1b[31m\nb", self.laptop.id))
        self.asked(0, 60)
        self.assertIn("  a [31m b  waits\n", self.download("list", "acme")[1])


class Saving(Case):
    NAME = "acme-2026-03-14-101600"
    TEXT = "  (which moment each part of it shows)\n"

    def setUp(self):
        super().setUp()
        self.into = self.tmp / "saved"
        self.into.mkdir()

    def saves(self, number, *words):
        return self.download("save", "acme", str(number), "--into", str(self.into), *words)

    def there(self):
        return {path.name: path.read_bytes() for path in self.into.iterdir()}

    def test_a_copy_of_the_file_and_its_text_are_written_for_the_account_alone(self):
        number = self.ready(60, 120)
        status, out, err = self.saves(number)
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(out, f"{self.into / self.NAME}.mp4  (6 bytes)\n"
                              f"{self.into / self.NAME}.txt{self.TEXT}")
        self.assertEqual(self.there(), {
            f"{self.NAME}.mp4": b"a file",
            f"{self.NAME}.txt": ("0:00:00  2026-03-14 10:16:00\n"
                                 "0:01:00  2026-03-14 10:17:00, the end\n" + WHOSE).encode()})
        if os.name == "posix":
            self.assertEqual({path.stat().st_mode & 0o777 for path in self.into.iterdir()}, {0o600})
        self.assertEqual(self.states(), {number: "ready"}, "the download stays")

    def test_several_files_have_a_number_and_each_has_the_text_of_its_pieces(self):
        self.deliver(self.laptop, T0 + 3 * P, T0 + 4 * P - 1, ring.AUDIO)
        self.asked(60, 4 * P)

        def two(archive, job, made_from, first, last, where, *_):
            for name in ("1.mp4", "2.mp4"):
                (where / name).write_bytes(name.encode())
            return [Made(where / "1.mp4", first - 2.7, T0 + 2 * P - 1,
                         [(0.0, first - 2.7), (241.72, T0 + P + 100)]),
                    Made(where / "2.mp4", T0 + 2 * P, T0 + 3 * P - 1, [(0.0, T0 + 2 * P)])]

        with mock.patch.object(building, "build", two):
            self.downloads.build(self.stop)
        self.assertEqual(self.saves(1)[0], 0)
        found = self.there()
        self.assertEqual(found, {
            "acme-2026-03-14-101557-1.mp4": b"1.mp4", "acme-2026-03-14-102500-2.mp4": b"2.mp4",
            "acme-2026-03-14-101557-1.txt": (
                "0:00:00  2026-03-14 10:15:57\n"
                "0:04:01  2026-03-14 10:21:40, not in it: 10:19:59 to 10:21:40, where there is "
                "sound and no picture\n"
                "0:07:20  2026-03-14 10:24:59, the end\n" + WHOSE).encode(),
            "acme-2026-03-14-102500-2.txt": (
                "0:00:00  2026-03-14 10:25:00\n"
                "0:04:59  2026-03-14 10:29:59, the end, not in it: 10:29:59 to 10:35:00, where "
                "there is sound and no picture\n" + WHOSE).encode()})

    def test_a_place_in_a_file_is_written_as_a_player_shows_it(self):
        for second, said in ((0.0, "0:00:00"), (59.99, "0:00:59"), (305.0, "0:05:05"),
                             (3905.9, "1:05:05"), (14400, "4:00:00")):
            with self.subTest(second=second):
                self.assertEqual(downloads_cli._place(second), said)

    def test_the_current_directory_is_meant_where_none_is_named(self):
        number, before = self.ready(60, 120), os.getcwd()
        os.chdir(self.into)
        self.addCleanup(os.chdir, before)
        self.assertEqual(self.download("save", "acme", str(number)),
                         (0, f"{self.NAME}.mp4  (6 bytes)\n{self.NAME}.txt{self.TEXT}", ""))
        self.assertEqual(set(self.there()), {f"{self.NAME}.mp4", f"{self.NAME}.txt"})

    def copies_nothing(self):
        """For the block the test fails where a copy is begun."""
        return mock.patch.object(downloads_cli, "_copy", side_effect=AssertionError("a copy"))

    def test_a_file_that_is_there_is_not_replaced_and_nothing_is_written_beside_it(self):
        """That is said before the first byte is copied."""
        number = self.ready(60, 120)
        for name in (f"{self.NAME}.mp4", f"{self.NAME}.txt"):
            with self.subTest(name=name), self.copies_nothing():
                (self.into / name).write_bytes(b"mine")
                self.assertEqual(self.saves(number), (1, "", f"jobos: {name} is there already\n"))
                self.assertEqual(self.there(), {name: b"mine"})
                (self.into / name).unlink()
        # One that comes in the moment between the look and the writing.
        with mock.patch.object(downloads_cli.os.path, "lexists", return_value=False):
            (self.into / f"{self.NAME}.txt").write_bytes(b"mine")
            self.assertEqual(self.saves(number),
                             (1, "", f"jobos: {self.NAME}.txt is there already\n"))
        self.assertEqual(self.there(), {f"{self.NAME}.txt": b"mine"})

    @unittest.skipUnless(hasattr(os, "symlink") and os.name == "posix", "needs links")
    def test_a_link_that_leads_nowhere_is_there_too(self):
        number = self.ready(60, 120)
        (self.into / f"{self.NAME}.txt").symlink_to(self.into / "elsewhere")
        with self.copies_nothing():
            self.assertEqual(self.saves(number)[2], f"jobos: {self.NAME}.txt is there already\n")
        self.assertFalse((self.into / "elsewhere").exists())

    def test_nothing_stays_of_a_copy_that_was_cut_off(self):
        number, real = self.ready(60, 120), shutil.copyfileobj
        for error, said in ((OSError(28, "No space left on device"),
                             f"jobos: {self.NAME}.txt cannot be written: No space left on "
                             "device\n"), (KeyboardInterrupt(), None)):
            calls = []

            def copied(source, out, *more):
                real(source, out, *more)
                calls.append(out)
                if len(calls) == 2:
                    raise error

            with self.subTest(error=error), \
                    mock.patch.object(downloads_cli.shutil, "copyfileobj", copied):
                if said:
                    self.assertEqual(self.saves(number), (1, "", said))
                else:
                    with self.assertRaises(KeyboardInterrupt):
                        self.saves(number)
                self.assertEqual((len(calls), self.there()), (2, {}))

    def test_what_cannot_be_saved(self):
        waits = self.asked(0, 60)
        self.refuses(f"download {waits} waits: only a finished one has a file", "save", "acme",
                     str(waits))
        self.refuses("acme has no download 7", "save", "acme", "7")
        self.refuses("there is no directory nowhere", "save", "acme", "7", "--into", "nowhere")
        self.downloads.cancel("acme", waits, "page")
        number = self.ready(60, 120)
        files.remove(self.where / f"{number}-1.mp4")
        self.assertEqual(self.saves(number), (
            1, "", f"jobos: a file of download {number} is not there any more\n"))
        self.assertEqual(self.there(), {})

    def test_what_is_no_number(self):
        for typed in ("0", "-1", "x", "1.0", "9" * 30):
            for action in ("save", "cancel", "delete"):
                with self.subTest(typed=typed, action=action):
                    status, out, err = self.download(action, "acme", typed)
                    self.assertEqual((status, out), (2, ""))
                    self.assertIn("usage: jobos server download", err)


class TakingBack(Case):
    def test_one_that_waits_is_canceled_and_the_others_are_deleted(self):
        waits = self.asked(0, 60)
        self.assertEqual(self.download("cancel", "acme", str(waits)),
                         (0, "Canceled the download 1 of acme.\n", ""))
        for number in (waits, self.ready(60, 120)):
            self.assertEqual(self.download("delete", "acme", str(number)), (
                0, f"Deleted the download {number} of acme. The recordings that it was made from "
                   "stay.\n", ""))
        self.assertEqual((self.states(), list(self.where.iterdir())), ({}, []))
        self.assertEqual({(line["way"], line["what"], line["name"])
                          for line in self.store.changes.listed("acme")
                          if line["what"] in ("download_canceled", "download_deleted")},
                         {("command", "download_canceled", "1"),
                          ("command", "download_deleted", "1"),
                          ("command", "download_deleted", "2")})
        self.assertEqual(len(self.held(self.laptop)), 4, "the recordings stay")

    def test_each_names_the_command_for_one_that_stands_otherwise(self):
        ready, waits = self.ready(60, 120), self.asked(0, 60)
        self.refuses(f"download {ready} is finished: delete it with `jobos server download delete "
                     f"acme {ready}`", "cancel", "acme", str(ready))
        self.refuses(f"download {waits} waits: cancel it first with `jobos server download cancel "
                     f"acme {waits}`", "delete", "acme", str(waits))
        for action in ("cancel", "delete"):
            self.refuses("acme has no download 7", action, "acme", "7")

    def test_a_file_that_another_program_has_open_is_said(self):
        number = self.ready(60, 120)
        with self.refuses_to_remove():
            self.assertEqual(self.download("delete", "acme", str(number)), (
                1, "A program has a file of it open. The running server removes it when that "
                   "program has let go.\n", ""))
        self.assertEqual(self.states(), {number: "removing"})
        self.downloads._sweep()
        self.assertEqual(self.states(), {})

    def refuses_to_remove(self):
        return Builds.refuses(self)


class TheGuide(unittest.TestCase):
    def test_the_text_beside_a_file_is_the_one_that_is_written(self):
        gap = {"from": T0 + 600, "to": T0 + 720, "why": "sound"}
        made = {"files": [{"ends": T0 + 1200, "gap": []}], "pieces": [
            {"file": 1, "second": second, "moment": moment, "gap": gaps}
            for second, moment, gaps in (
                (0.0, T0 - 2.7, []), (2.72, T0, []), (302.74, T0 + 300, []),
                (602.76, T0 + 720, [gap]), (782.78, T0 + 900, []))]}
        lines = downloads_cli._within(made, 1, clock.by_zone("acme", "UTC"))
        self.assertIn("\n```\n" + "\n".join(lines) + "\n```\n", read("docs/page.md"))

    def test_the_numbers_are_those_of_the_code(self):
        self.assertEqual((downloads.LIMIT_GB, downloads.SHORTEST_SECONDS, building.LONGEST_SECONDS),
                         (10, 20, 4 * 3600))
        self.assertIn("A file holds 20 seconds at the least and four hours at the most",
                      flat("docs/page.md"))
        self.assertIn("a stretch of less than 20 seconds or more than four hours",
                      flat("ARCHITECTURE.md"))
        self.assertIn("All downloads take 10 gigabytes together at most", flat("ARCHITECTURE.md"))
        self.assertIn("take 10 gigabytes together at the most, for all jobs, or as many as "
                      "`downloads_gb` in `server.json` says", flat("docs/privacy.md"))


if __name__ == "__main__":
    unittest.main()
