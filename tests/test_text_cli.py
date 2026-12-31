"""`jobos server search`, `activity` and `text` (`jobos.server.text_cli`): what they print for a
person, that `--json` prints what the owner's request of the same name answers, how a stretch and a
computer are named, and that they work beside a server that has the same records open."""

import contextlib
import io
import json
import os
import sqlite3
import threading
import time
import unittest
from datetime import datetime, timezone
from unittest import mock
from urllib.parse import urlencode

from jobos import cli, files, paths
from jobos.client import pairing
from jobos.server import clock, engines, text_cli, text_engines
from tests import text_digest_hour as hour
from tests.clock_case import signed
from tests.text_search_case import FAILED, P, T0, WAITS, Served, line

HOUR = 3600
DAY = 24 * HOUR


def at(moment: float, form: str = "%Y-%m-%d %H:%M:%S") -> str:
    """A moment as this computer's clock shows it."""
    return datetime.fromtimestamp(moment).strftime(form)


def span(first: float, last: float) -> str:
    same = at(first, "%Y-%m-%d") == at(last, "%Y-%m-%d")
    return f"{at(first)} to {at(last, '%H:%M:%S') if same else at(last)}"


def offset(moment: float) -> int:
    """How many minutes this computer's clock is from UTC at a moment."""
    return time.localtime(moment).tm_gmtoff // 60


@contextlib.contextmanager
def clocks_that_change():
    """This computer in an invented zone, whose clock goes ahead by an hour at the end of March, and
    back on the last Sunday of October at two in the morning."""
    try:
        with mock.patch.dict(os.environ, {"TZ": "ONE0TWO,M3.5.0,M10.5.0"}):
            time.tzset()
            yield
    finally:
        time.tzset()


class CommandCase(Served):
    """The commands beside a server that listens and has the records open, on a computer with the
    packages of `rapidocr`, as far as anybody looks for them."""

    FILE = "data/server.db"

    def setUp(self):
        super().setUp()
        self.there = True
        for patch in (mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.root)}),
                      mock.patch.object(engines, "_importable", lambda name: self.there),
                      mock.patch.object(text_engines, "_version", lambda package: "3.10.1")):
            patch.start()
            self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())
        self.assertEqual(self.dirs.data / "server.db", self.root / self.FILE)

    def command(self, *words) -> tuple[int, str, str]:
        """Run a command of `jobos server` at the moment `now`: its status, what it printed and what
        it printed as an error."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(text_cli.time, "time", lambda: self.now), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                status = cli.main(["server", *words])
            except SystemExit as ended:
                status = ended.code
        return status, out.getvalue(), err.getvalue()

    def printed(self, *words) -> list[str]:
        """The lines that a command prints, which has to succeed."""
        status, out, err = self.command(*words)
        self.assertEqual((status, err), (0, ""), out)
        self.assertTrue(out.endswith("\n"))
        return out.split("\n")[:-1]

    def refused(self, *words) -> str:
        """The one line with which a command refuses."""
        status, out, err = self.command(*words)
        self.assertEqual((status, out), (1, ""))
        self.assertTrue(err.startswith("jobos: ") and err.count("\n") == 1, err)
        return err.removeprefix("jobos: ").strip()

    def set(self, **screen_text) -> None:
        files.write_json(self.dirs.config / "server.json", {"screen_text": screen_text})
        self.service.settings = {"screen_text": screen_text}

    def answered(self, address: str, **query) -> dict:
        """What the server that runs answers the owner's request."""
        status, answer, _ = self.ask(f"/v1/owner/jobs/acme/{address}?{urlencode(query, True)}")
        self.assertEqual(status, 200, answer)
        return answer


class Search(CommandCase):
    """What stood on the screens, which `--screens` prints alone. `tests/test_said_cli.py` has what
    was said, and the two together."""

    def command(self, *words) -> tuple[int, str, str]:
        return super().command(*words, *(["--screens"] if words[0] == "search" else []))

    def setUp(self):
        super().setUp()
        self.shown(T0, (0, [line("north.md - Notes", 10, 700), "Booked as found stock on Friday."]),
                   (60, "nothing"), ended=T0 + 300)
        self.shown(T0 + 300, (0, [
            line("A guide - Browser", 10, 700), "Booking found stock",
            "What is stock and was found", "Stock that is found", "Found stock", "stock: FOUND"],
            0.204), ended=T0 + 600)
        self.recorded(T0 + 600, T0 + 900)

    def test_it_prints_the_places_how_far_the_screen_is_read_and_how_to_see_one(self):
        self.assertEqual(self.printed("search", "acme", "found", "stock"), [
            "\"found\" and \"stock\" stood on the screen together 2 times, the newest first:",
            "",
            f"{span(T0 + 300, T0 + 600)}  studio  A guide - Browser",
            "    Booking found stock",
            "    What is stock and was found",
            "    Stock that is found",
            "    (2 more lines)",
            f"{span(T0, T0 + 60)}  studio  north.md - Notes",
            "    Booked as found stock on Friday.",
            "",
            f"The screen of studio is read from {span(T0, T0 + 600)}, but for 1 recording that "
            "waits.",
            "See the first of these screens with:",
            "jobos server frame acme --client studio --at "
            f"{at(T0 + 300, '%Y-%m-%dT%H:%M:%S')}.204"])

    def test_with_json_it_prints_what_the_request_answers(self):
        for words, query in ((["found"], {"words": "found"}),
                             (["found", "stock", "--limit", "1"],
                              {"words": "found stock", "limit": 1}),
                             (["found", "--from", str(T0 + 30), "--to", str(T0 + 90)],
                              {"words": "found", "start": T0 + 30, "end": T0 + 90}),
                             (["found", "--client", "studio"],
                              {"words": "found", "client": self.studio.id}),
                             (["found", "--next", f"{self.studio.id}:{T0 + 300}000"],
                              {"words": "found", "next": f"{self.studio.id}:{T0 + 300}000"}),
                             (["zebra"], {"words": "zebra"})):
            with self.subTest(words=words):
                out = "\n".join(self.printed("search", "acme", *words, "--json"))
                self.assertEqual(json.loads(out), self.answered("search", **query))

    def test_how_often_the_words_stood_there_is_said_first(self):
        self.assertEqual(self.printed("search", "acme", "Friday")[0],
                         "\"Friday\" stood on the screen once:")
        self.assertEqual(self.printed("search", "acme", "found stock")[0],
                         "\"found\" and \"stock\" stood on the screen together 2 times, the "
                         "newest first:", "an argument can hold several words")
        self.assertEqual(self.printed("search", "acme", "a", "on", "Friday")[0],
                         "\"a\", \"on\" and \"Friday\" stood on the screen together once:")
        self.assertEqual(self.printed("search", "acme", "stock", "--from", str(T0 + 30))[0],
                         f"\"stock\" stood on the screen 2 times from {span(T0 + 30, self.now)}, "
                         "the newest first:")

    def test_where_there_are_older_ones_it_says_how_to_go_on(self):
        out = self.printed("search", "acme", "found", "--limit", "1")
        self.assertEqual(out[0], "\"found\" stood on the screen more than once. The newest:")
        after = f"{self.studio.id}:{T0 + 300}000"
        self.assertEqual(out[out.index("", 2) + 1],
                         f"There are older ones: ask again with --screens --next {after}")
        older = self.printed("search", "acme", "found", "--next", after)
        self.assertEqual(older[0], "Older times at which \"found\" stood on the screen, the newest "
                                   "first:")
        self.assertEqual(older[2], f"{span(T0, T0 + 60)}  studio  north.md - Notes")
        self.assertNotIn("--next", "\n".join(older))
        self.shown(T0 + 900, *((10 * place, "other" if place % 2 else "found")
                               for place in range(6)), ended=T0 + 1200)
        self.assertEqual(self.printed("search", "acme", "found", "--limit", "3")[0],
                         "\"found\" stood on the screen more than 3 times. The newest 3:")
        self.assertEqual(self.printed("search", "acme", "zebra", "--next", after)[0],
                         "No older screen of acme showed \"zebra\".")

    def test_what_is_not_found_is_told_with_how_far_the_screens_are_read(self):
        read = (f"The screen of studio is read from {span(T0, T0 + 600)}, but for 1 recording that "
                "waits.")
        self.assertEqual(self.printed("search", "acme", "zebra"),
                         ["No screen of acme showed \"zebra\".", read])
        self.recorded(T0, T0 + 300, client=self.paired("hall"))
        self.assertEqual(self.printed("search", "acme", "zebra", "found", "--client", "studio"),
                         ["No screen of studio showed \"zebra\" and \"found\" together.", read],
                         "of the computer that was asked for, and of no other")
        self.assertEqual(self.printed("search", "acme", "zebra", "--from", str(T0 + 30), "--to",
                                      str(T0 + 90)),
                         [f"No screen of acme showed \"zebra\" from {span(T0 + 30, T0 + 90)}.",
                          "The screen of hall is not read: there is 1 recording that waits.",
                          f"The screen of studio is read from {span(T0 + 30, T0 + 90)}."])

    def test_how_far_each_computer_is_read_has_a_sentence(self):
        def said(name):
            [one] = [line for line in self.printed("search", "acme", "zebra", *more)
                     if f" {name} " in line]
            return one

        more = []
        desk, hall, van = (self.paired(name) for name in ("desk", "hall", "van"))
        self.assertEqual(said("desk"), "Nothing is recorded of desk yet.")
        self.recorded(T0, T0 + 300, client=desk)
        self.assertEqual(said("desk"),
                         "The screen of desk is not read: there is 1 recording that waits.")
        self.recorded(T0 + 300, T0 + 600, client=desk)
        self.give_up(self.recorded(T0 + 600, T0 + 900, client=desk))
        self.assertEqual(said("desk"), "The screen of desk is not read: there are 2 recordings "
                                       "that wait and 1 that could not be read.")
        for number in range(3):
            self.shown(T0 + P * number, (0, "one"), (60, WAITS), ended=T0 + P * (number + 1),
                       client=hall)
        self.assertEqual(said("hall"), f"The screen of hall is read from {span(T0, T0 + 900)}, "
                                       "but for 3 recordings that are read in part.")
        for days in (20, 21):
            self.recorded(T0 - days * DAY, T0 - days * DAY + 300, client=hall)
        self.recorded(T0 + 900, T0 + 1200, client=hall)
        self.assertEqual(said("hall"), f"The screen of hall is read from {span(T0, T0 + 900)}, "
                                       "but for 1 recording that waits, 3 that are read in part "
                                       "and 2 that will not be read.")
        self.shown(T0, (0, "one"), ended=T0 + 300, client=van)
        self.assertEqual(said("van"), f"The screen of van is read from {span(T0, T0 + 300)}.")
        more = ["--last", "1h"]
        self.assertEqual(said("van"), "Nothing was recorded of van in that time.")

    def test_the_computers_go_by_their_names(self):
        for name, identifier in (("van", "c_111111111111"), ("desk", "c_222222222222"),
                                 ("hall", "c_333333333333")):
            self.recorded(T0, T0 + 300, client=self.paired(name, identifier=identifier))
        out = self.printed("search", "acme", "zebra")
        self.assertEqual([line.split()[3] for line in out[1:]], ["desk", "hall", "studio", "van"])
        self.assertEqual([line.split()[0] for line in self.printed("text", "acme")[1:]],
                         ["desk", "hall", "studio", "van"])

    def test_a_computer_that_the_settings_leave_out(self):
        self.recorded(T0, T0 + 300, client=self.paired("desk"))
        self.set(skip_computers=["desk", "studio"])
        out = self.printed("search", "acme", "zebra")
        self.assertIn("The screen of desk is not read: `screen_text.skip_computers` in the "
                      "server's settings names it.", out)
        self.assertIn(f"The screen of studio is read from {span(T0, T0 + 600)}, but for 1 "
                      "recording that will not be read.", out)
        self.set(skip_jobs=["acme"])
        self.assertIn("The screen of desk is not read: `screen_text.skip_jobs` in the server's "
                      "settings names the job.", self.printed("search", "acme", "zebra"))

    def test_what_keeps_the_screens_from_being_read_is_said(self):
        self.texts.note_state("rapidocr 3.10.1", "It reads none of the words.")
        since = at(self.now, "%Y-%m-%d %H:%M")
        self.assertIn(f"The words on the screen are not read since {since}: It reads none of the "
                      "words.", self.printed("search", "acme", "zebra"))
        self.there = False
        for words in (["zebra"], ["found"]):
            [said] = [line for line in self.printed("search", "acme", *words)
                      if line.startswith("The words on the screen")]
            self.assertTrue(said.startswith("The words on the screen are not read: no text "
                                            "recognition is installed. Install it with:"), said)

    def test_what_stood_on_a_screen_drives_no_terminal(self):
        """Nor does the name of a computer, which that computer gives itself."""
        odd = self.paired("x; reboot")
        self.shown(T0 + 1200, (0, [line("\x1b[2Jcleared", 10), "a bell\x07 and\u2028a break"]),
                   ended=T0 + 1500, client=odd)
        out = self.printed("search", "acme", "bell")
        self.assertEqual(out[2:4], [f"{span(T0 + 1200, T0 + 1500)}  x; reboot  \\x1b[2Jcleared",
                                    "    a bell\\x07 and a break"])
        self.assertEqual(out[-1], f"jobos server frame acme --client {odd.id} --at "
                                  f"{at(T0 + 1200, '%Y-%m-%dT%H:%M:%S')}.000",
                         "a name that a shell would take apart is not written into a command")

    def test_two_computers_of_one_name_are_told_apart(self):
        other = self.paired("studio")
        self.shown(T0 + 1200, (0, "found"), ended=T0 + 1500, client=other)
        # Two pairings of a name that recorded at the same time are two computers.
        self.shown(T0 + 1200, (0, "other"), ended=T0 + 1500)
        out = self.printed("search", "acme", "found")
        self.assertEqual(out[2], f"{span(T0 + 1200, T0 + 1500)}  studio ({other.id})  found")
        self.assertTrue(out[-1].startswith(f"jobos server frame acme --client {other.id} --at "))
        self.assertIn("more than one computer is named studio",
                      self.refused("search", "acme", "found", "--client", "studio"))
        self.assertEqual(self.printed("search", "acme", "found", "--client", other.id)[0],
                         "\"found\" stood on the screen once:")

    def test_what_a_search_does_not_take(self):
        bounds = "--limit is a whole number from 1 to 100"
        for words, said in ((["found", "--limit", "0"], bounds),
                            (["found", "--limit", "101"], bounds),
                            (["found", "--next", "older"],
                             "`next` is a word that an answer to the same search gave"),
                            ([" "], "a search needs a word that is looked for"),
                            (["found", "--client", "laptop"],
                             "no computer of this job is named laptop; there is: studio")):
            with self.subTest(words=words):
                self.assertEqual(self.refused("search", "acme", *words), said)
        self.assertIn(" 2 times", self.printed("search", "acme", "found", "--limit", "100")[0])
        self.assertIn(" more than once",
                      self.printed("search", "acme", "found", "--limit", "1")[0])

    @unittest.skipUnless(hasattr(time, "tzset"), "this system has no zone for one program alone")
    def test_a_moment_in_the_hour_that_comes_twice_has_its_distance_from_utc(self):
        back = int(datetime(2026, 10, 25, 1, tzinfo=timezone.utc).timestamp())
        with clocks_that_change():
            for moment, said in ((back - 1800, f"2026-10-25T01:30:00.204{signed(HOUR)}"),
                                 (back + 1800, "2026-10-25T01:30:00.204+00:00"),
                                 (back + 5400, "2026-10-25T02:30:00.204")):
                with self.subTest(said=said):
                    studio = self.paired(f"studio{moment}")
                    self.shown(moment, (0, "twice", 0.204), ended=moment + 60, client=studio)
                    self.now = moment + HOUR
                    out = self.printed("search", "acme", "twice", "--client", studio.name)
                    self.assertEqual(out[-1], "jobos server frame acme --client "
                                              f"{studio.name} --at {said}")
                    self.assertEqual(int(datetime.fromisoformat(said).astimezone().timestamp()),
                                     moment)


class Activity(CommandCase):
    def setUp(self):
        super().setUp()
        self.shown(T0 + 5, (0, ["north.md - Notes", "The count began at eight."]),
                   (600, ["Mail - user@example.com", "Two pallets went out."]), ended=T0 + 1205)
        self.stretch = ["--from", str(T0), "--to", str(T0 + HOUR)]

    def test_it_prints_the_text_of_the_stretch(self):
        told = [(T0 + 5, T0 + 605, "north.md - Notes", ["  = The count began at eight."]),
                (T0 + 605, T0 + 1205, "Mail - user@example.com", ["  = Two pallets went out."]),
                (T0 + 1205, T0 + HOUR, "(no recording of the screen)", [])]
        # By a clock whose midnight falls into the hour, the stretch has two days, and the date
        # then stands before what is told first of each.
        two_days = at(T0, "%Y-%m-%d") != at(T0 + HOUR - 1, "%Y-%m-%d")
        rows, day = [], None
        for begins, ends, said, below in told:
            if two_days and at(begins, "%Y-%m-%d") != day:
                day = at(begins, "%Y-%m-%d")
                rows.append(day)
            rows += [f"{at(begins, '%H:%M:%S')} to {at(ends, '%H:%M:%S')}  {said}", *below]
        self.assertEqual(self.printed("activity", "acme", *self.stretch), rows)

    def test_with_json_it_prints_what_the_request_answers(self):
        laptop = self.paired("laptop")
        self.shown(T0, (0, "one"), ended=T0 + 300, client=laptop)
        query = {"start": T0, "end": T0 + HOUR, "offset": offset(T0 + HOUR)}
        for words, more in (([], {}), (["--client", "laptop"], {"client": laptop.id})):
            out = "\n".join(self.printed("activity", "acme", *self.stretch, *words, "--json"))
            self.assertEqual(json.loads(out), self.answered("activity", **query, **more))

    def test_without_a_stretch_it_is_about_the_last_hour(self):
        self.now = T0 + 4000.7
        out = json.loads("\n".join(self.printed("activity", "acme", "--json")))
        self.assertEqual((out["start"], out["end"], out["now"]), (T0 + 400, T0 + 4000, T0 + 4000))
        self.assertEqual(self.printed("activity", "acme"),
                         self.printed("activity", "acme", "--last", "1h"))

    @unittest.skipUnless(hasattr(time, "tzset"), "this system has no zone for one program alone")
    def test_its_times_are_those_of_this_computers_clock(self):
        june = int(datetime(2026, 6, 14, 14, tzinfo=timezone.utc).timestamp())
        self.shown(june, (0, "in June"), ended=june + 300)
        with clocks_that_change():
            for begins, said in ((T0 + 5, "14:00:05"), (june, "15:00:00")):
                self.now = begins + HOUR
                out = self.printed("activity", "acme", "--from", str(begins))
                self.assertTrue(out[0].startswith(f"{said} to "), out[0])
            # One that begins an hour and a half before the clock goes ahead.
            begins = int(datetime(2026, 3, 29, 0, 30, tzinfo=timezone.utc).timestamp())
            self.now = begins + 3 * HOUR
            out = self.printed("activity", "acme", "--from", str(begins))
            self.assertEqual(out, [
                "2026-03-29 00:30:00 +00:00 to 01:59:59 +00:00:",
                "00:30:00 to 02:00:00  (no recording of the screen)",
                f"2026-03-29 03:00:00 {signed(HOUR)} to 04:29:59 {signed(HOUR)}:",
                "03:00:00 to 04:30:00  (no recording of the screen)"])

    def test_what_stood_on_a_screen_drives_no_terminal(self):
        self.shown(T0 + 1300, (0, ["Notes", "a bell\x07 and\x1b[2J"]), ended=T0 + 1500)
        self.assertIn("  = a bell\\x07 and\\x1b[2J",
                      self.printed("activity", "acme", *self.stretch))

    def test_a_text_covers_25_hours_at_the_most(self):
        self.assertEqual(self.refused("activity", "acme", "--last", "26h"),
                         "one text covers 25 hours at the most")
        self.printed("activity", "acme", "--last", "25h")

    def test_what_keeps_the_screens_from_being_read_is_said_after_the_text(self):
        self.set(engine="off")
        self.assertEqual(self.printed("activity", "acme", *self.stretch)[-2:], [
            "", "Reading the words on the screen is turned off: `screen_text.engine` is `off` in "
                "the server's settings."])

    def test_a_stretch_of_which_the_text_has_nothing_to_tell(self):
        """The digest says of more than ten seconds that nothing was recorded, and it does not list
        the pictures that wait beside others that were read."""
        self.assertEqual(self.printed("activity", "acme", "--last", "5s"),
                         ["Nothing was recorded in that time."])
        self.shown(T0 + 6900, (0, "one"), (60, WAITS), ended=T0 + 7200)
        self.assertEqual(self.printed("activity", "acme", "--last", "2m"),
                         ["What was recorded in that time is not read yet."])

    def test_a_job_without_a_computer_says_so(self):
        self.store.add_job("globex")
        for command in ("activity", "text"):
            self.assertEqual(self.printed(command, "globex")[-1],
                             "No computer is paired for globex yet. Make a pairing code with: "
                             "jobos server invite globex")

    def test_the_invented_hour_is_told_as_the_digest_tells_it(self):
        """On a computer whose clock shows UTC."""
        self.invented_hour()
        self.now = T0 + HOUR
        with mock.patch.object(text_cli.time, "localtime",
                               lambda moment: mock.Mock(tm_gmtoff=0)):
            self.assertEqual("\n".join(self.printed("activity", "acme", "--client", hour.CLIENT)),
                             hour.text("whole"))


class Text(CommandCase):
    STANDS = ("The words on the screen are read with rapidocr 3.10.1, at a quarter of one "
              "processor.")
    ALONE = ("The words on the screen are read with rapidocr 3.10.1. Nobody is at this computer "
             "now, so the reading has one whole processor, and a quarter of one while somebody is.")

    def test_it_prints_how_the_reading_stands_and_the_numbers_of_each_computer(self):
        laptop = self.paired("laptop")
        self.paired("hall")
        for number, shown in enumerate(("one", "one", [], WAITS)):
            self.shown(T0 + P * number, (0, shown), ended=T0 + P * (number + 1))
        self.shown(T0 + 4 * P, (0, "one"), (60, WAITS), ended=T0 + 5 * P)
        self.shown(T0 + 5 * P, (0, FAILED), ended=T0 + 6 * P)
        gone = self.recorded(T0 + 6 * P, T0 + 7 * P)
        self.store.mark_pruned(self.store.segment(gone["client"], gone["name"]))
        self.recorded(T0 - 8 * DAY)
        self.shown(T0, (0, "one"), ended=T0 + 300, client=laptop)
        self.assertEqual(self.printed("text", "acme"), [
            self.STANDS,
            "hall    no recording in the last 7 days",
            "laptop  1 recording in the last 7 days: 1 read",
            "studio  7 recordings in the last 7 days: 3 read, 1 read in part, 1 waiting, 1 that "
            "could not be read, 1 that will not be read; 1 without a word"])
        self.set(back_days=1, skip_computers=["laptop"])
        self.assertEqual(self.printed("text", "acme")[1:3], [
            "hall    no recording in the last day",
            "laptop  not read: `screen_text.skip_computers` in the server's settings names it"])

    def test_it_says_with_what_share_the_screens_are_read_at_this_moment(self):
        """By what the recorder of this computer says, as the server goes by it."""
        ring = pairing.ring_dir(self.dirs)
        ring.mkdir(parents=True, exist_ok=True)
        for gate, stands in (("recording", self.STANDS), ("locked", self.ALONE)):
            files.write_json(ring / "status.json", {
                "written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "capture": {"gate": gate}})
            for words in (["text", "acme"], ["text"]):
                with self.subTest(gate=gate, words=words):
                    self.assertEqual(self.printed(*words)[0], stands)

    def test_beside_the_records_of_a_newer_jobos_nobody_knows_it(self):
        newer = text_cli.StoreError("schema", "a newer JobOS wrote them")
        with mock.patch.object(text_cli, "Store", side_effect=newer):
            self.assertEqual(self.printed("text"), [self.STANDS])

    def test_with_json_it_prints_what_the_request_answers(self):
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.recorded(T0 - 6 * DAY)
        self.assertEqual(json.loads("\n".join(self.printed("text", "acme", "--json"))),
                         self.answered("text"))

    def test_without_a_job_it_says_how_the_reading_stands_on_this_computer(self):
        """It needs no records, so it makes no file either."""
        elsewhere = self.root / "elsewhere"
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(elsewhere)}):
            self.assertEqual(self.printed("text"), [self.STANDS])
            self.assertEqual(json.loads("\n".join(self.printed("text", "--json"))),
                             {"engine": "rapidocr 3.10.1", "sentence": None})
            self.there = False
            said = "\n".join(self.printed("text"))
            self.assertEqual(said, text_engines.standing({}, None, clock.by_zone("acme", None)))
            self.assertIn("no text recognition is installed. Install it with:", said)
            answer = json.loads("\n".join(self.printed("text", "--json")))
            self.assertEqual(answer, {"engine": None, "sentence": text_engines.choose({})[1]})
            self.assertFalse(elsewhere.exists())
        self.set(engine="off")
        self.assertIn("is turned off", self.printed("text")[0])


class TheStretch(CommandCase):
    """The words with which `jobos server delete` names a stretch, and what is another here: a
    stretch can reach past now."""

    def made(self, *words) -> tuple[int, int]:
        """The stretch that a command is about."""
        answer = json.loads("\n".join(self.printed("activity", "acme", *words, "--json")))
        return answer["start"], answer["end"]

    def test_the_last_seconds_minutes_or_hours(self):
        now = int(self.now)
        for said, seconds in (("90s", 90), ("15m", 900), ("2h", 7200)):
            self.assertEqual(self.made("--last", said), (now - seconds, now))

    def test_a_moment_and_the_one_at_which_it_ends(self):
        first, last = (at(moment, "%Y-%m-%dT%H:%M:%S") for moment in (T0, T0 + 60))
        self.assertEqual(self.made("--from", first, "--to", last), (T0, T0 + 60))
        self.assertEqual(self.made("--from", first), (T0, int(self.now)))
        self.assertEqual(self.made("--from", str(T0), "--to", str(T0 + 9000)), (T0, int(self.now)),
                         "it is cut at now")

    def test_a_day_of_this_computers_own_calendar_and_today_so_far(self):
        self.now = datetime(2026, 3, 14, 16).timestamp()
        first, second = (int(datetime(2026, 3, day).timestamp()) for day in (13, 14))
        self.assertEqual(self.made("--day", "2026-03-13"), (first, second))
        self.assertEqual(self.made("--day", "2026-03-14"), (second, int(self.now)))

    def test_today_at_midnight_holds_nothing_and_is_no_error(self):
        self.now = datetime(2026, 3, 14).timestamp()
        self.assertEqual(self.printed("activity", "acme", "--day", "2026-03-14"),
                         ["Nothing was recorded in that time."])
        self.assertIn("No screen of acme showed", self.printed("search", "acme", "one", "--day",
                                                               "2026-03-14")[0])

    def test_a_search_is_about_all_that_was_recorded_or_about_the_stretch(self):
        self.shown(T0 - 30 * DAY, (0, "one"), ended=T0 - 30 * DAY + 300)
        self.shown(T0, (0, "one"), ended=T0 + 300)
        for words, places in (([], 2), (["--last", "3h"], 1), (["--last", "10m"], 0),
                              (["--from", str(T0 - 30 * DAY), "--to", str(T0)], 1),
                              (["--day", at(T0 - 30 * DAY, "%Y-%m-%d")], 1),
                              (["--day", at(T0, "%Y-%m-%d")], 1)):
            with self.subTest(words=words):
                answer = json.loads("\n".join(self.printed("search", "acme", "one", *words,
                                                           "--json")))
                self.assertEqual(len(answer["places"]), places)

    def test_what_names_no_stretch_is_refused(self):
        now = int(self.now)
        for words, said in ((["--last", "3d"], "not a duration: 3d (try 15m, 90s or 2h)"),
                            (["--from", "noon"], "not a moment: noon (try 2026-03-14T10:17:30)"),
                            (["--from", str(now)],
                             f"a stretch begins in the past, and {now} is not"),
                            (["--from", str(T0), "--to", str(T0)],
                             "--to has to be later than --from"),
                            (["--day", at(now + DAY, "%Y-%m-%d")],
                             f"{at(now + DAY, '%Y-%m-%d')} is still to come")):
            for command in (["activity", "acme"], ["search", "acme", "one"]):
                with self.subTest(command=command[0], words=words):
                    self.assertEqual(self.refused(*command, *words), said)
        for words in (["--last", "5m", "--day", "2026-03-13"], ["--last", "5m", "--to", str(T0)],
                      ["--to", str(T0)], ["--from", str(T0), "--last", "5m"]):
            for command in (["activity", "acme"], ["search", "acme", "one"]):
                with self.subTest(command=command[0], words=words):
                    status, out, err = self.command(*command, *words)
                    self.assertEqual((status, out), (2, ""))
                    self.assertIn(f"usage: jobos server {command[0]}", err)


class TheComputer(CommandCase):
    def test_it_goes_by_its_name_over_its_pairings_or_by_one_identifier(self):
        self.shown(T0, (0, "one"), ended=T0 + 300)
        self.store.leave(self.studio.id)
        self.now += 1
        anew = self.paired("studio")
        self.shown(T0 + 600, (0, "one"), ended=T0 + 900, client=anew)
        self.shown(T0, (0, "one"), ended=T0 + 300, client=self.paired("laptop"))
        for named, clients in (("studio", [self.studio.id, anew.id]), (anew.id, [anew.id])):
            for command, address, query in (
                    (["search", "acme", "one"], "search", {"words": "one"}),
                    (["activity", "acme", "--from", str(T0), "--to", str(T0 + HOUR)], "activity",
                     {"start": T0, "end": T0 + HOUR, "offset": offset(T0 + HOUR)})):
                with self.subTest(named=named, command=command[0]):
                    out = "\n".join(self.printed(*command, "--client", named, "--json"))
                    self.assertEqual(json.loads(out),
                                     self.answered(address, client=clients, **query))


class BesideAServer(CommandCase):
    COMMANDS = (["search", "acme", "one"], ["activity", "acme", "--last", "3h"], ["text", "acme"])

    def test_each_command_works_while_the_server_takes_recordings(self):
        """Those of another job, so that the answers stay what they are."""
        self.shown(T0, (0, "one"), ended=T0 + 300)
        alone = [self.printed(*command) for command in self.COMMANDS]
        self.store.add_job("globex")
        other, over, taken = self.paired("tower", "globex"), threading.Event(), []

        def deliver():
            while not over.wait(0.005):
                self.recorded(T0 + P * len(taken), T0 + P * len(taken) + 300, client=other)
                taken.append(len(taken))

        thread = threading.Thread(target=deliver)
        thread.start()
        try:
            # The three can end before the other thread has had a turn. So they are asked again
            # until a recording was taken between the first of them and the last.
            until = time.monotonic() + 60
            while True:
                before = len(taken)
                self.assertEqual([self.printed(*command) for command in self.COMMANDS], alone)
                meanwhile = len(taken) - before
                if meanwhile or time.monotonic() > until:
                    break
        finally:
            over.set()
            thread.join(60)
        self.assertTrue(meanwhile, "a recording was taken while the commands ran")
        self.assertEqual(len(self.store.segments("globex")), len(taken), "each one was taken")

    def test_each_command_works_without_a_server(self):
        self.shown(T0, (0, "one"), ended=T0 + 300)
        beside = [self.printed(*command) for command in self.COMMANDS]
        self.store.close()
        self.assertEqual([self.printed(*command) for command in self.COMMANDS], beside)

    def test_a_job_that_is_not_there(self):
        for command in (["search", "globex", "one"], ["activity", "globex"], ["text", "globex"]):
            for more in ([], ["--json"]):
                self.assertIn("globex", self.refused(*command, *more))

    def test_records_that_cannot_be_used_are_told_in_one_line(self):
        with mock.patch.object(text_cli.text_search, "progress",
                               side_effect=sqlite3.OperationalError("disk I/O error")):
            self.assertIn("server.db", self.refused("text", "acme"))


if __name__ == "__main__":
    unittest.main()
