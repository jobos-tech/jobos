"""`jobos server delete` and `jobos server deletions`, with a server that runs beside them."""

import contextlib
import io
import json
import os
import re
import threading
import unittest
from datetime import datetime, timedelta
from unittest import mock

from jobos import autostart, cli, files, paths, ring
from jobos.server import app, clock, deletion, run, running
from jobos.server import cli as server_cli
from tests.care_records_case import NOW, P, T0, Case, content

STAYS = ("What an agent or an AI provider has kept of an answer, what a person has saved or copied "
         "and what a package keeps for itself is out of reach. Pictures that an agent has looked "
         "at and that lie where this server does not look go when that agent next uses one of its "
         "JobOS tools. The facts, the documents, the statements for a day or from a document and "
         "the brief of the job, what was read of its chats and the server's log, which names a "
         "meeting by its first minute, are kept.")
LATER = ("A recording of that time that a computer has not delivered yet is turned away when it "
         "comes. It can hold up to five minutes before or after the time you asked for as well.")
WHOLE = "A recording that holds some of that time is deleted as a whole, and any other stays. "
"""What stands before how far the recordings reach, where that is further than was asked."""

OWN = clock.by_zone("acme", None)
"""The clock of a job without a time zone: this computer's own."""


def at(moment: float, form: str = "%Y-%m-%d %H:%M:%S", sure: bool = False) -> str:
    """A moment as this computer's clock shows it, with `sure` as somebody confirms it: its offset
    behind it."""
    shown = datetime.fromtimestamp(moment)
    if not sure:
        return shown.strftime(form)
    # Only the offset needs the zone, which Windows refuses to name for the first days of 1970.
    shown = shown.astimezone()
    return f"{shown.strftime(form)} {shown.isoformat()[-6:]}"


def span(first: float, last: float, sure: bool = False, form: str = "%H:%M:%S") -> str:
    """A stretch as a command prints it by this computer's clock, with `form` for the time of
    each end. The end has its day where that is another one, and whether it is depends on the
    clock: half an hour that lies within a day by one clock crosses midnight by another."""
    same = at(first, "%Y-%m-%d") == at(last, "%Y-%m-%d")
    until = form if same else f"%Y-%m-%d {form}"
    return f"{at(first, f'%Y-%m-%d {form}', sure)} to {at(last, until, sure)}"


def table(*rows: tuple[str, ...]) -> list[str]:
    """The lines of a table as a command prints them: each column is as wide as its widest text,
    and a stretch is wider where it has the day of its end."""
    wide = [max(len(row[column]) for row in rows) for column in range(len(rows[0]))]
    return ["  " + "  ".join(text.ljust(width) for text, width in zip(row, wide)).rstrip()
            for row in rows]


class Keyboard(io.StringIO):
    """A person at a terminal. Each of the `lines` is typed when it is asked for, and one that is
    a function is called then and gives the line."""

    def __init__(self, *lines):
        super().__init__()
        self.lines = list(lines)
        self.asked = 0

    def isatty(self):
        return True

    def readline(self, *_):
        self.asked += 1
        if not self.lines:
            return ""
        line = self.lines.pop(0)
        return f"{line() if callable(line) else line}\n"


def counted(said: str) -> str:
    """What `jobos server delete` has said, without how far the recordings reach that went. In most
    tests the stretch begins and ends within one, and the test is about something else."""
    return re.sub(r" Recordings go whole, so a part of what was recorded .* went too\.", "", said)


class CommandCase(Case):
    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp)})
        patch.start()
        self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())
        self.service.owner_token = run.owner_token(self.dirs)
        self.listening()
        files.write_json(running.state_file(self.dirs),
                         {"pid": os.getpid(), "host": "127.0.0.1", "port": self.port})
        self.client = self.paired()

    def command(self, *words, keyboard=None):
        """Run a command of `jobos server` at the moment `NOW`. Without a keyboard nobody is
        there. Its status, what it printed and what it printed as an error."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.stdin", keyboard or io.StringIO()), \
                mock.patch.object(server_cli.time, "time", self.clock), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                status = cli.main(["server", *words])
            except SystemExit as ended:
                status = ended.code
        return status, out.getvalue(), err.getvalue()

    def deletes(self, *words, keyboard=None):
        return self.command("delete", "acme", *words, keyboard=keyboard)

    def stretch(self, first: int, last: int) -> list[str]:
        return ["--from", at(first, "%Y-%m-%dT%H:%M:%S"), "--to", at(last, "%Y-%m-%dT%H:%M:%S")]


class ThePlan(CommandCase):
    def setUp(self):
        super().setUp()
        self.day(self.client, T0, "qqqqLLLLqqqqLLLqqqq")
        self.watch.once()
        self.longer, self.shorter = self.store.meetings("acme")
        self.other = self.paired("tower", system="macos")
        self.deliver(self.other, T0 + 8 * P + 3, None, size=2_000_000)
        self.note = self.written("meeting", "The plan", meeting=self.shorter["id"],
                                 input=self.shorter["sound"])
        # The record of the day on which the stretch begins by this computer's clock, which by
        # some clocks is the day after that of `T0`.
        self.saturday = self.written("day", "Saturday", day=at(T0 + 8 * P, "%Y-%m-%d"))
        (self.data / "server.db.before-0.0.1").write_bytes(b"")
        # The last period of the longer meeting, all of the shorter one, and what is between.
        self.asked = (T0 + 8 * P + 60, T0 + 15 * P)
        self.words = self.stretch(*self.asked)

    def shown(self, *, records=(), days=()) -> str:
        """The plan as it is printed."""
        gone = span(T0 + 8 * P, T0 + 15 * P - 1, sure=True)
        tower = span(T0 + 8 * P + 3, T0 + 9 * P, sure=True)
        lines = [
            f"This deletes what was recorded for acme from {span(*self.asked, sure=True)}: 8 "
            "recordings (2.0 MB).",
            f"{WHOLE}What is deleted reaches from {gone}.",
            *sorted(table(
                (f"laptop ({self.client.id})", gone, "7 recordings (0.0 MB)"),
                (f"tower ({self.other.id})", tower,
                 "1 recording (2.0 MB), 1 without a known end")),
                key=lambda line: self.order.index(line.split("(")[1].split(")")[0])),
            "A recording without a known end counts to the end of its five minutes.",
            "The transcripts of these meetings are deleted:",
            *table(
                (self.longer["id"], span(T0 + 3 * P, T0 + 9 * P, True, "%H:%M"), "laptop",
                 "has a new transcript with the words of the recordings that are left"),
                (self.shorter["id"], span(T0 + 11 * P, T0 + 16 * P, True, "%H:%M"), "laptop",
                 "what is left of it is no meeting, or one with another beginning")),
            *records, *days,
            "These copies of the server's records keep what they hold of that time:",
            f"  {self.data / 'server.db.before-0.0.1'}",
            STAYS, LATER]
        return "".join(f"{line}\n" for line in lines)

    @property
    def order(self) -> list[str]:
        """The computers in the order in which the server lists them. The two were paired in the
        same second, so nothing else says which comes first."""
        return [client.id for client in self.store.clients()]

    def records(self) -> list[str]:
        return ["These records of the meetings are deleted:",
                f"  {self.note['id']}  {self.time(sure=True)}  The plan"]

    def time(self, sure: bool = False) -> str:
        """When the meeting was of which there is a record."""
        return span(self.shorter["start"], self.shorter["end"], sure, "%H:%M")

    def days(self, said: str) -> list[str]:
        return [said, f"  {self.saturday['id']}  {self.saturday['day']}  Saturday"]

    KEPT = ("These records of days may mention that time and are kept. `--day-notes` deletes them "
            "as well:")
    GO = "These records of days are deleted:"

    def everything(self):
        return list(self.store._connection.iterdump()), sorted(self.data.rglob("*"))

    def test_the_plan_is_shown_and_nothing_is_changed_at_n(self):
        before = self.everything()
        for typed in ("n", "", "yes please", "N"):
            with self.subTest(typed=typed):
                keyboard = Keyboard(typed)
                self.assertEqual(self.deletes(*self.words, keyboard=keyboard), (
                    1, self.shown(records=self.records(), days=self.days(self.KEPT))
                    + "\nIt cannot be undone. Go on? [y/N] Nothing was deleted.\n", ""))
                self.assertEqual(keyboard.asked, 1)
                self.assertEqual(self.everything(), before)

    def test_a_record_is_named_by_itself_where_nothing_tells_whether_it_is_of_that_time(self):
        """All that it was written from came again with other bytes, in which nobody talks."""
        for start in range(T0 + 12 * P, T0 + 15 * P, P):
            name = self.deliver(self.client, start, start + P - 1, ring.AUDIO, size=101)
            self.store.note_sound(self.client.id, "acme", name, start,
                                  self.store.segment(self.client.id, name)["sha256"],
                                  {"far": 60_000, "near": 60_000, "seconds": float(P)})
        self.watch.once()
        self.assertEqual([one["id"] for one in self.store.meetings("acme")], [self.longer["id"]])
        shown = self.deletes(*self.words, keyboard=Keyboard("n"))[1]
        self.assertIn("\nJobOS cannot tell any more whether these records of meetings hold words "
                      f"of that time, so they are deleted:\n  {self.note['id']}  The plan\n", shown)
        self.assertNotIn("These records of the meetings are deleted:", shown)
        said = self.deletes(*self.words, keyboard=Keyboard("y"))[1]
        self.assertIn("; 1 record is deleted because JobOS cannot tell any more whether it holds "
                      f"words of that time: {self.note['id']}. ", said)
        self.assertNotIn("1 record is deleted;", said)
        self.assertEqual([one["id"] for one in self.store.notes.listed("acme")[0]],
                         [self.saturday["id"]])

    def test_several_records_are_counted_by_what_is_known_of_them(self):
        answer = self.plan(*self.asked)
        known, *others = ({"id": f"n_{number}", "title": "The plan"} for number in range(3))
        answer["plan"]["notes"] = [known, *({**one, "unsure": True} for one in others)]
        self.assertIn("; 1 record is deleted; 2 records are deleted because JobOS cannot tell any "
                      "more whether they hold words of that time: n_1 and n_2.",
                      server_cli._deleted({**answer, "notes": 3}, clock.of(self.store, "acme")))

    def test_the_end_of_the_input_and_ctrl_c_are_no_yes(self):
        def interrupted():
            raise KeyboardInterrupt

        before = self.everything()
        for keyboard in (Keyboard(), Keyboard(interrupted)):
            status, out, err = self.deletes(*self.words, keyboard=keyboard)
            self.assertEqual((status, err), (1, ""))
            self.assertTrue(out.endswith("Go on? [y/N] \nNothing was deleted.\n"), out[-60:])
        self.assertEqual(self.everything(), before)

    def test_at_y_the_stretch_is_deleted_and_counted(self):
        for typed in ("y", "Yes"):
            with self.subTest(typed=typed):
                status, out, err = self.deletes(*self.words, keyboard=Keyboard(typed))
                self.assertEqual((status, err), (0, ""))
                if typed == "y":
                    said = ("Deleted: 8 recordings (2.0 MB), from "
                            f"{span(T0 + 8 * P, T0 + 15 * P - 1)}; 2 meetings lose the words "
                            f"of that time; the record of the meeting of {self.time()} is "
                            "deleted.\n")
                else:
                    said = ("Deleted: the server had no recording of that time, and turns away "
                            "what comes of it later.\n")
                self.assertTrue(counted(out).endswith(f"Go on? [y/N] {said}"), out[-300:])
        self.assertEqual((len(self.names(self.client)), self.names(self.other)), (12, []))
        self.assertEqual([note["id"] for note in self.store.notes.listed("acme")[0]],
                         [self.saturday["id"]])

    def test_how_far_the_recordings_went_beyond_the_stretch_is_said_as_a_part(self):
        """In the words of `jobos client delete` and of the icon, by the clock of the job."""
        begins, _, ends = span(T0 + 8 * P, T0 + 15 * P - 1).partition(" to ")
        ends = f"{begins.partition(' ')[0]} {ends}"
        for first, last, further in (
                (T0 + 8 * P + 60, T0 + 15 * P - 60, f"from {begins} on and up to {ends}"),
                (T0 + 8 * P, T0 + 15 * P - 60, f"up to {ends}"),
                (T0 + 8 * P + 60, T0 + 15 * P, f"from {begins} on")):
            answer = {"from": T0 + 8 * P, "to": T0 + 15 * P - 1}
            with self.subTest(further):
                said = server_cli._went_whole(answer, clock.of(self.store, "acme"), first, last)
                self.assertEqual(said, "Recordings go whole, so a part of what was recorded "
                                       f"{further} went too.")
        status, out, err = self.deletes(*self.stretch(T0 + 8 * P + 60, T0 + 15 * P - 60), "--yes")
        self.assertEqual((status, err), (0, ""))
        self.assertTrue(out.endswith(
            f"; the record of the meeting of {self.time()} is deleted. Recordings go whole, so a "
            "part of what was recorded from "
            f"{begins} on and up to {ends} went too.\n"), out[-300:])

    def test_yes_shows_the_plan_and_asks_nothing(self):
        status, out, err = self.deletes(*self.words, "--yes")
        self.assertEqual((status, err), (0, ""))
        self.assertTrue(out.startswith(
            self.shown(records=self.records(), days=self.days(self.KEPT))
            + "It cannot be undone.\nDeleted: 8 recordings"), out)

    def test_without_a_terminal_and_without_yes_it_refuses_before_it_asks_the_server(self):
        with mock.patch.object(self.deletions, "by_owner") as asked:
            self.assertEqual(self.deletes(*self.words), (
                1, "", "jobos: this deletes recordings, and nobody is there to be asked. `--yes` "
                "deletes them without the question\n"))
        asked.assert_not_called()

    def test_the_records_of_days_go_with_day_notes(self):
        status, out, _ = self.deletes(*self.words, "--day-notes", "--yes")
        self.assertEqual(status, 0)
        self.assertTrue(out.startswith(self.shown(records=self.records(),
                                                  days=self.days(self.GO))), out)
        self.assertIn(f"; the record of the meeting of {self.time()} is deleted; 1 other record "
                      "is deleted.\n", counted(out))
        self.assertEqual(self.store.notes.listed("acme")[0], [])

    def test_the_records_of_meetings_stay_with_keep_notes(self):
        status, out, _ = self.deletes(*self.words, "--keep-notes", "--yes")
        self.assertEqual(status, 0)
        self.assertTrue(out.startswith(self.shown(
            records=["What was written about these meetings is kept."],
            days=self.days(self.KEPT))), out)
        self.assertTrue(counted(out).endswith("; 2 meetings lose the words of that time.\n"), out)
        self.assertEqual(len(self.store.notes.listed("acme")[0]), 2)

    def test_one_computer_is_named_by_its_name_or_its_identifier(self):
        for named in ("tower", self.other.id):
            with self.subTest(named=named):
                status, out, _ = self.deletes(*self.words, "--client", named,
                                              keyboard=Keyboard("n"))
                self.assertEqual(status, 1)
                gone = span(T0 + 8 * P + 3, T0 + 9 * P, sure=True)
                self.assertTrue(out.startswith(
                    f"This deletes what tower recorded for acme from {span(*self.asked, sure=True)}"
                    f": 1 recording (2.0 MB).\n{WHOLE}What is deleted "
                    f"reaches from {gone}.\n  tower ({self.other.id})  {gone}  1 recording"), out)
                self.assertNotIn("laptop", out)
        status, out, err = self.deletes(*self.words, "--client", "tablet", "--yes")
        self.assertEqual((status, out), (1, ""))
        self.assertIn("no computer of this job is named tablet; there are: laptop, tower", err)
        self.assertEqual(self.store.deletions(), [])

    def test_every_pairing_of_a_named_computer_is_meant(self):
        self.store.leave(self.other.id)
        self.now += 1
        anew = self.paired("tower", system="macos")
        self.deliver(anew, T0 + 10 * P, T0 + 11 * P)
        self.assertEqual(self.deletes(*self.words, "--client", "tower", "--yes")[0], 0)
        self.assertEqual((self.names(self.other), self.names(anew)), ([], []))
        [made] = self.store.deletions()
        self.assertEqual(sorted(made["clients"]), sorted([self.other.id, anew.id]))

    def test_a_plan_that_has_grown_is_shown_and_asked_again(self):
        def later():
            """While the person reads, a recording arrives that ends after what is shown."""
            self.deliver(self.client, T0 + 14 * P + 10, T0 + 15 * P + 7)
            return "y"

        for second, status in (("n", 1), ("y", 0)):
            with self.subTest(second=second):
                keyboard = Keyboard(later if second == "n" else "y", second)
                had, out, err = self.deletes(*self.words, keyboard=keyboard)
                self.assertEqual((had, err), (status, ""))
                if second == "n":
                    self.assertEqual(keyboard.asked, 2)
                    _, between, again = out.partition(
                        "By now more would go than you were shown, so nothing was deleted. This is "
                        "what goes now:\n")
                    self.assertTrue(between, out)
                    self.assertTrue(again.startswith(
                        "This deletes what was recorded for acme from "
                        f"{span(*self.asked, sure=True)}: 9 recordings (2.0 MB).\n"
                        f"{WHOLE}What is deleted reaches from "
                        f"{span(T0 + 8 * P, T0 + 15 * P + 7, True)}.\n"), again)
                    self.assertTrue(again.endswith("Go on? [y/N] Nothing was deleted.\n"))
                    self.assertEqual(self.store.deletions(), [])
        self.assertEqual(len(self.names(self.client)), 12)

    def test_with_yes_a_plan_that_has_grown_is_shown_and_carried_out(self):
        real, grown = self.deletions.by_owner, []

        def by_owner(job, body):
            if "within" in body and not grown:
                grown.append(self.deliver(self.client, T0 + 14 * P + 10, T0 + 15 * P + 7))
            return real(job, body)

        with mock.patch.object(self.deletions, "by_owner", by_owner):
            status, out, err = self.deletes(*self.words, "--yes")
        self.assertEqual((status, err), (0, ""))
        self.assertIn("This is what goes now:\n", out)
        self.assertIn("Deleted: 9 recordings", out)
        self.assertEqual(self.store.deletions()[0]["recordings"], 9)

    def test_a_record_of_a_day_that_the_plan_did_not_show_stays(self):
        added = []

        def later():
            added.append(self.written("day", "Sunday", day=at(T0 + 15 * P + 86400, "%Y-%m-%d")))
            return "y"

        first, last = self.asked[0], T0 + 15 * P + 86400
        self.now = last + 60
        self.assertEqual(self.deletes(*self.stretch(first, last), "--day-notes",
                                      keyboard=Keyboard(later))[0], 0)
        self.assertEqual([note["id"] for note in self.store.notes.listed("acme")[0]],
                         [added[0]["id"]])


class TheStretch(CommandCase):
    def made(self, *words) -> tuple[int, int]:
        """The stretch that a command had deleted."""
        status, _, err = self.deletes(*words, "--yes")
        self.assertEqual((status, err), (0, ""))
        made = self.store.deletions()[0]
        return made["first"], made["last"]

    def refused(self, *words) -> str:
        """The one line with which a command refuses, and nothing is deleted."""
        status, out, err = self.deletes(*words, "--yes")
        self.assertEqual((status, out, self.store.deletions()), (1, "", []))
        self.assertTrue(err.startswith("jobos: ") and err.endswith("\n"), err)
        return err.removeprefix("jobos: ").strip()

    def test_the_last_seconds_minutes_or_hours(self):
        for said, seconds in (("90s", 90), ("15m", 900), ("2h", 7200)):
            with self.subTest(said=said):
                self.assertEqual(self.made("--last", said), (NOW - seconds, NOW))
        self.assertEqual(self.made("--last", "9999999h"), (0, NOW))

    def test_a_moment_and_the_one_at_which_it_ends(self):
        self.assertEqual(self.made(*self.stretch(T0, T0 + 60)), (T0, T0 + 60))
        self.assertEqual(self.made("--from", str(T0), "--to", str(T0 + 61)), (T0, T0 + 61))
        self.assertEqual(self.made("--from", str(T0)), (T0, NOW), "and otherwise to now")
        self.assertEqual(self.made("--from", "-5", "--to", str(T0)), (0, T0))

    def test_a_day_is_one_of_this_computers_own_calendar(self):
        midnight = int(datetime(2026, 3, 13).timestamp())
        self.assertEqual(self.made("--day", "2026-03-13"),
                         (midnight, int(datetime(2026, 3, 14).timestamp())))

    def test_today_is_the_day_so_far(self):
        today = datetime.fromtimestamp(NOW)
        midnight = int(datetime(today.year, today.month, today.day).timestamp())
        self.assertEqual(self.made("--day", f"{today:%Y-%m-%d}"), (midnight, NOW))

    def test_a_stretch_that_is_none_is_refused_with_what_is_wrong(self):
        for said in ("15", "m", "0m", "1.5h", "-5m", "15 m", "3d", ""):
            with self.subTest(said=said):
                self.assertEqual(self.refused(f"--last={said}"),
                                 f"not a duration: {said} (try 15m, 90s or 2h)")
        # The day that the refusal offers is the one before today by the clock of the job, which
        # is this computer's own for a job without a time zone.
        yesterday = datetime.fromtimestamp(NOW).date() - timedelta(days=1)
        for words, said in (
                (["--day", "noon"], f"not a day: noon (try {yesterday})"),
                (["--day", at(NOW + 86400, "%Y-%m-%d")],
                 f"{at(NOW + 86400, '%Y-%m-%d')} is still to come"),
                (["--from", "noon"], "not a moment: noon (try 2026-03-14T10:17:30)"),
                (["--from", str(NOW)], f"a stretch begins in the past, and {NOW} is not"),
                (["--from", str(T0), "--to", str(T0)], "--to has to be later than --from"),
                (["--from", str(T0), "--to", str(NOW + 1)],
                 f"{NOW + 1} is still to come. Without --to a stretch ends now")):
            with self.subTest(words=words):
                self.assertEqual(self.refused(*words), said)

    def test_everything_up_to_a_moment_where_the_system_has_no_local_time_before_1970(self):
        """So it is on Windows, also for the first day of 1970. The clock of a job counts from it.
        `jobos client delete` goes by the system alone, and refuses a time of that day."""
        class There(datetime):
            def astimezone(self, *given):
                if self.year <= 1970:
                    raise OSError(22, "Invalid argument")
                return super().astimezone(*given)

        with mock.patch.object(server_cli, "datetime", There):
            for words, first in ((["--last", "9999999h"], 0),
                                 (["--from", "0", "--to", str(T0)], 0),
                                 (["--from", "1970-01-01"], max(0, OWN.moment("1970-01-01")))):
                self.assertEqual(self.made(*words)[0], first)
                status, out, err = self.command("deletions", "acme")
                self.assertEqual((status, err), (0, ""))
                self.assertIn(f"from {span(first, self.store.deletions()[0]['last'])} deleted",
                              out)
            with self.assertRaises(ValueError) as refused:
                server_cli._moment("1970-01-01")
            self.assertEqual(str(refused.exception),
                             "not a moment: 1970-01-01 (try 2026-03-14T10:17:30)")

    def test_exactly_one_stretch_is_asked_for(self):
        for words in ([], ["--last", "5m", "--day", "2026-03-13"],
                      ["--last", "5m", "--to", str(T0)], ["--day", "2026-03-13", "--to", "5"]):
            with self.subTest(words=words):
                status, out, err = self.deletes(*words, "--yes")
                self.assertEqual((status, out), (2, ""))
                self.assertIn("usage: jobos server delete", err)
        self.assertEqual(self.store.deletions(), [])

    def test_a_time_of_which_nothing_was_recorded_can_be_deleted_as_well(self):
        first, last = T0 + 5, T0 + 65
        status, out, err = self.deletes(*self.stretch(first, last), keyboard=Keyboard("y"))
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(out, (
            f"The server has no recording for acme from {span(first, last, True)}.\n"
            f"{STAYS}\n{LATER}\n\nIt cannot be undone. Go on? [y/N] Deleted: the server had no "
            "recording of that time, and turns away what comes of it later.\n"))
        self.assertEqual(len(self.store.deletions()), 1)

    def test_the_recording_that_is_being_made_is_turned_away_as_the_plan_says(self):
        """The server does not know of it yet, so the plan cannot count it."""
        self.now = T0 + P + 60
        self.assertEqual(self.deletes("--last", "90s", "--yes")[0], 0)
        for start, taken in ((T0 + P, False), (T0 + 2 * P, True)):
            name = ring.segment_name(ring.VIDEO, start)
            self.now = start + P + 1
            answer = self.request(self.client, name, content(name), start + P - 1)[1]
            self.assertEqual("deleted" not in answer, taken, name)

    def test_a_named_computer_of_which_nothing_was_recorded(self):
        _, out, _ = self.deletes(*self.stretch(T0, T0 + 60), "--client", "laptop",
                                 keyboard=Keyboard("n"))
        self.assertTrue(out.startswith(f"The server has no recording of laptop for acme from "
                                       f"{span(T0, T0 + 60, sure=True)}.\n"), out)

    def test_a_whole_recording_that_lies_in_the_stretch_reaches_no_further(self):
        self.deliver(self.client, T0 + 10, T0 + 20)
        gone = span(T0 + 10, T0 + 20, sure=True)
        for first, last in ((T0, T0 + 60), (T0 + 10, T0 + 20)):
            with self.subTest(first=first - T0):
                _, out, _ = self.deletes(*self.stretch(first, last), keyboard=Keyboard("n"))
                self.assertTrue(out.startswith(
                    f"This deletes what was recorded for acme from {span(first, last, sure=True)}: "
                    "1 recording (0.0 MB).\n"
                    f"  laptop ({self.client.id})  "
                    f"{gone}  1 recording (0.0 MB)\n"), out)

    def test_a_recording_that_holds_nothing_of_the_asked_time_is_not_said_to_go(self):
        """It is of the same five minutes as one that goes, and lies within what that one holds."""
        other = self.paired("tower", system="macos")
        self.deliver(self.client, T0, T0 + P - 1)
        stays = self.deliver(other, T0 + 10, T0 + 60)
        gone = span(T0, T0 + P - 1, sure=True)
        # It reaches further on both sides, on the one, and on the other.
        for first, last in ((T0 + 100, T0 + 200), (T0 + 100, T0 + P + 50), (T0, T0 + 5)):
            with self.subTest(first=first - T0, last=last - T0):
                _, out, _ = self.deletes(*self.stretch(first, last), keyboard=Keyboard("n"))
                self.assertTrue(out.startswith(
                    f"This deletes what was recorded for acme from {span(first, last, sure=True)}: "
                    f"1 recording (0.0 MB).\n{WHOLE}What is deleted "
                    f"reaches from {gone}.\n  laptop ({self.client.id})  {gone}  "), out)
                self.assertNotIn("tower", out)
        self.assertEqual(self.deletes(*self.stretch(T0 + 100, T0 + 200), "--yes")[0], 0)
        self.assertEqual((self.names(self.client), self.names(other)), ([], [stays]))

    def test_a_stretch_over_midnight_is_shown_with_both_days(self):
        _, out, _ = self.deletes("--day", "2026-03-13", keyboard=Keyboard("n"))
        ends = [at(datetime(2026, 3, day).timestamp(), sure=True) for day in (13, 14)]
        self.assertTrue(out.startswith("The server has no recording for acme from "
                                       f"{ends[0]} to {ends[1]}.\n"), out)
        self.assertEqual([end[:19] for end in ends], ["2026-03-13 00:00:00", "2026-03-14 00:00:00"])


class TheServer(CommandCase):
    """What the command does where the server cannot be asked, or does not do it."""

    def setUp(self):
        super().setUp()
        self.deliver(self.client, T0, T0 + 299)
        self.words = [*self.stretch(T0, T0 + 60), "--yes"]

    def test_a_server_that_does_not_run(self):
        running.state_file(self.dirs).unlink()
        self.assertEqual(self.deletes(*self.words), (
            1, "", "jobos: no server runs on this computer, and only a running server deletes: "
            "start it with `jobos server run`\n"))
        with mock.patch.object(autostart, "has_entry", {"server": True}.get):
            self.assertTrue(self.deletes(*self.words)[2].endswith(
                "start it with `jobos server autostart on`\n"))

    def test_a_server_of_an_older_jobos(self):
        unknown = app.Refusal(404, "not_found", "there is nothing at this address")
        with mock.patch.object(self.deletions, "by_owner", side_effect=unknown):
            self.assertEqual(self.deletes(*self.words), (
                1, "", "jobos: the server that runs was started from an older JobOS, which cannot "
                "delete a stretch. Start it again: with `jobos server autostart on` where it "
                "starts at login, and otherwise with `jobos server stop` and `jobos server run`"
                "\n"))

    def test_the_owner_token_goes_to_no_other_program(self):
        self.service.owner_token = "that of another"
        with mock.patch.object(self.deletions, "by_owner") as asked:
            status, out, err = self.deletes(*self.words)
        self.assertEqual((status, out), (1, ""))
        self.assertIn("did not show that it holds this installation's owner token", err)
        asked.assert_not_called()

    def test_what_the_server_refuses_is_one_line(self):
        refused = deletion.DeletionError("bad_stretch", "this stretch is none")
        with mock.patch.object(self.deletions, "by_owner", side_effect=refused):
            self.assertEqual(self.deletes(*self.words), (1, "", "jobos: this stretch is none\n"))
        self.assertEqual(self.command("delete", "globex", *self.words),
                         (1, "", 'jobos: there is no job called globex. Your job is acme ("Acme '
                                 'Ltd").\n'))

    def test_a_server_that_gives_no_answer(self):
        real, asked = self.deletions.by_owner, []

        def by_owner(job, body):
            asked.append(body)
            if len(asked) > breaks:
                raise ConnectionResetError      # the listener closes the connection
            return real(job, body)

        for breaks, more in ((0, "Nothing was deleted"),
                             (1, "`jobos server deletions acme` says whether it has deleted "
                                 "something")):
            asked.clear()
            with self.subTest(breaks=breaks), \
                    mock.patch.object(self.deletions, "by_owner", by_owner):
                status, _, err = self.deletes(*self.words)
                self.assertEqual(status, 1)
                self.assertRegex(err, r"^jobos: the server at 127\.0\.0\.1:\d+ gave no answer: ")
                self.assertTrue(err.endswith(f". {more}\n"), err)

    def test_a_server_that_fails_on_the_request(self):
        """Its disk can be full before the deletion is written down, and after that."""
        with mock.patch.object(self.deletions, "by_owner", side_effect=OSError(28, "no room")):
            status, _, err = self.deletes(*self.words)
        self.assertEqual((status, err), (
            1, "jobos: the server could not store this. `jobos server deletions acme` says "
            "whether it has deleted something, and the server's log says more\n"))

    def test_a_command_that_is_ended_while_the_server_works(self):
        real = self.deletions.by_owner

        def by_owner(job, body):
            answer = real(job, body)
            if "within" in body:
                raise KeyboardInterrupt
            return answer

        with mock.patch.object(server_cli, "_deletion", lambda dirs, job, body: (
                200, by_owner(job, body))):
            status, _, err = self.deletes(*self.words)
        self.assertEqual((status, err), (
            1, "\njobos: the command was ended before the server had answered. The server goes on: "
            "`jobos server deletions acme` says where it stands\n"))

    def test_what_could_not_be_removed_is_said_and_the_status_says_it_too(self):
        with mock.patch.object(self.archive, "remove", side_effect=PermissionError):
            status, out, err = self.deletes(*self.words)
        self.assertEqual(status, 1)
        self.assertIn("Removed from the records: 1 recording (0.0 MB)", out)
        self.assertEqual(err, (
            "jobos: 2 things could not be removed yet, such as a file that another program has "
            "open. The server tries it again every hour and when it starts; `jobos server "
            "deletions acme` says when it is done\n"))


class TheList(CommandCase):
    def test_each_deletion_with_who_asked_for_it_the_newest_first(self):
        self.deliver(self.client, T0, T0 + 299)
        self.day(self.client, T0 + P, "qqqqLLLLqqqq")
        self.watch.once()
        [meeting] = self.store.meetings("acme")
        self.written("meeting", "The plan", meeting=meeting["id"], input=meeting["sound"])
        self.delete(T0 + 10, T0 + 20)
        self.now += 60
        self.asks(self.client, T0 + 6 * P, T0 + 7 * P)
        self.now += 60
        with mock.patch.object(self.archive, "remove", side_effect=PermissionError):
            self.delete(T0 + P, T0 + P + 1, clients=[self.client.id])
        self.now += 60
        self.delete(NOW - 60, NOW)
        laptop = f"laptop ({self.client.id})"
        self.assertEqual(self.command("deletions", "acme"), (0, (
            f"4  {at(NOW + 180)}  the owner had all recordings from {span(NOW - 60, NOW)} deleted\n"
            "   the server had none of that time\n"
            f"3  {at(NOW + 120)}  the owner had the recordings of {laptop} from "
            f"{span(T0 + P, T0 + P + 1)} deleted\n"
            f"   1 recording (0.0 MB) from {span(T0 + P, T0 + 2 * P - 1)}\n"
            "   not done: 2 things are left, which the running server tries again every hour\n"
            f"2  {at(NOW + 60)}  {laptop} had its recordings from "
            f"{span(T0 + 6 * P, T0 + 7 * P)} deleted\n"
            f"   1 recording (0.0 MB) from {span(T0 + 6 * P, T0 + 7 * P - 1)}, 1 meeting, "
            "1 record\n"
            f"1  {at(NOW)}  the owner had all recordings from {span(T0 + 10, T0 + 20)} deleted\n"
            f"   1 recording (0.0 MB) from {span(T0, T0 + 299)}\n"), ""))
        status, out, _ = self.command("deletions", "acme", "--json")
        self.assertEqual((status, json.loads(out)), (0, deletion.listed(self.store, "acme")))

    def test_several_computers_of_one_name_are_listed_with_their_identifiers(self):
        other = self.paired("tower")
        self.delete(T0, T0 + 1, clients=[self.client.id, other.id])
        self.assertIn(f"the recordings of laptop ({self.client.id}) and tower ({other.id}) from ",
                      self.command("deletions", "acme")[1])

    def test_the_list_needs_no_running_server(self):
        self.delete(T0, T0 + 1)
        running.state_file(self.dirs).unlink()
        self.assertEqual(self.command("deletions", "acme")[0], 0)

    def test_a_job_of_which_nothing_was_deleted_and_one_that_is_none(self):
        self.assertEqual(self.command("deletions", "acme"),
                         (0, "Nothing was deleted of acme.\n", ""))
        self.assertEqual(self.command("deletions", "acme", "--json"), (0, "[]\n", ""))
        self.assertEqual(self.command("deletions", "globex"),
                         (1, "", 'jobos: there is no job called globex. Your job is acme ("Acme '
                                 'Ltd").\n'))


if __name__ == "__main__":
    unittest.main()
