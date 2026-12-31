"""What the commands say of the statements that a deletion takes, on the server's computer and on a
recorded one, and what a server does that was started from a JobOS before there were statements."""

import contextlib
import json
import sqlite3
import unittest
from unittest import mock

from jobos import paths, ring
from jobos.client import deletions, pairing
from jobos.client.api import Api, Refused
from jobos.server import deletion
from jobos.server.store import Store
from tests import statements_case, tasks_before
from tests.statements_case import CREW, P, PILOT, SIGNS
from tests.test_care_client_command import Deletes
from tests.test_care_records_commands import CommandCase, counted, span, table


class AtTheServer(CommandCase, statements_case.Case):
    """A meeting of which two statements were written whose words were heard in one recording."""

    def setUp(self):
        super().setUp()
        self.meeting = self.met()
        self.words = self.stretch(self.meeting["start"] + 700, self.meeting["start"] + 701)
        self.gone = self.meeting["start"] + 2 * P, self.meeting["start"] + 3 * P - 1

    def said(self, *words) -> list[str]:
        """What `jobos server delete` prints of that recording, line by line."""
        status, out, err = self.deletes(*self.words, *words, "--yes")
        self.assertEqual((status, err), (0, ""))
        return counted(out).splitlines()

    def of_another_meeting(self) -> None:
        """From now on it is a recording of another meeting, which has no statement."""
        start = self.met(self.meeting["start"] + 30 * P)["start"]
        self.words = self.stretch(start, start + 1)

    LISTED = "These statements from the meetings are deleted:"

    def test_the_plan_lists_them_and_what_is_printed_afterward_counts_them(self):
        signs, pilot, _ = self.stated(self.meeting, SIGNS, PILOT, CREW)
        lines = self.said()
        at = lines.index(self.LISTED)
        self.assertEqual(lines[at + 1:at + 3], table((pilot["id"], PILOT["text"]),
                                                     (signs["id"], SIGNS["text"])))
        self.assertEqual(lines[-1], (
            "Deleted: 1 recording (0.0 MB), from "
            f"{span(*self.gone)}; 1 meeting loses the words of that time; 2 statements are "
            "deleted."))
        self.assertEqual([row["text"] for row in self.rows()], [CREW["text"]])

    def test_one_is_counted_as_one_and_none_is_not_named(self):
        self.stated(self.meeting, PILOT)
        self.assertTrue(self.said()[-1].endswith("; 1 statement is deleted."))
        self.of_another_meeting()
        lines = self.said()
        self.assertNotIn(self.LISTED, lines)
        self.assertTrue(lines[-1].endswith("; 1 meeting loses the words of that time."), lines[-1])

    def test_with_keep_notes_they_stay_and_none_is_listed(self):
        self.stated(self.meeting, PILOT)
        lines = self.said("--keep-notes")
        self.assertIn("What was written about these meetings is kept.", lines)
        self.assertNotIn(self.LISTED, lines)
        self.assertTrue(lines[-1].endswith("; 1 meeting loses the words of that time."), lines[-1])
        self.assertEqual([row["text"] for row in self.rows()], [PILOT["text"]])

    def test_nothing_in_a_text_drives_the_terminal(self):
        """An agent wrote it."""
        [one] = self.stated(self.meeting, {**PILOT, "text": "It \x1b[31mstarts.\x07"})
        lines = self.said()
        self.assertEqual(lines[lines.index(self.LISTED) + 1],
                         f"  {one['id']}  It \\x1b[31mstarts.\\x07")

    def test_the_list_of_the_deletions_counts_them_where_there_were_some(self):
        self.stated(self.meeting, PILOT, SIGNS)
        self.said()
        self.of_another_meeting()
        self.said()
        for number in (0, None):        # which one from before there were statements has
            with self.store.transaction() as db:
                db.execute("UPDATE deletions SET statements = ? WHERE number = 2", (number,))
            with self.subTest(number=number):
                status, out, _ = self.command("deletions", "acme")
                self.assertEqual((status, [line.split(", ", 1)[1:]
                                           for line in out.splitlines()[1::2]]),
                                 (0, [["1 meeting"], ["1 meeting, 2 statements"]]))
                listed = json.loads(self.command("deletions", "acme", "--json")[1])
                self.assertEqual([one["statements"] for one in listed], [number, 2])


class AtARecordedComputer(Deletes):
    def test_it_says_how_many_went_on_the_server(self):
        self.enterContext(mock.patch("jobos.autostart.runs", return_value=False))
        _, start = ring.parse_name(self.within[0])
        for count, said in ((3, "; 3 statements from meetings are deleted"),
                            (1, "; 1 statement from a meeting is deleted"), (0, ""), (None, "")):
            self.server.counts.update(notes=0, statements=count)
            self.server.kept[self.within[0]] = start, start + 299
            with self.subTest(count=count):
                status, out, _err = self.delete("--last", "10m")
                self.assertEqual(status, 0)
                self.assertIn("Deleted on the server: ", out)
                self.assertIn(f"; 1 meeting loses the words of that time{said}.\n", out)


class Older(deletion.Deletions):
    """What deletes in a server from before there were statements. `_write_down` is that of then,
    word for word, and an answer of it names no statements and no work."""

    def by_owner(self, job, body):
        answer = super().by_owner(job, body)
        for key in ("statements", "work"):
            del answer[key], answer["plan"][key]
        return answer

    def _write_down(self, db, plan, job, first, last, clients, keep_notes, asked_by, request):
        now, counted = self.clock(), plan.counted()
        days = [note["id"] for note in plan.day_notes if note["goes"]]
        number = db.execute(
            "INSERT INTO deletions (job, clients, first, last, keep_notes, day_notes, asked_by, "
            "request, asked_at, state, removed, recordings, bytes, meetings, notes) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'started', ?, ?, ?, ?, ?)",
            (job, json.dumps(clients) if clients is not None else None, first, last, keep_notes,
             json.dumps(days), asked_by.id if asked_by else None, request, now,
             json.dumps(plan.removed), counted["recordings"], counted["bytes"],
             counted["meetings"], counted["notes"])).lastrowid
        covered = clients if clients is not None else [
            client.id for client in self.store.clients() if client.job == job]
        work = [*(("child", meeting["client"], meeting["id"]) for meeting in plan.meetings),
                *(("meetings", client, json.dumps(span)) for client, span in plan.judged.items()),
                *(("transcript", meeting["client"], meeting["id"]) for meeting in plan.meetings),
                *([("reading", None, None)] if plan.rows else []),
                *(("recording", row["client"], row["name"]) for row in plan.rows),
                *(("rest", client, None) for client in covered),
                *([("pictures", None, json.dumps(plan.reach))] if plan.rows else [])]
        db.executemany("INSERT INTO deletion_work (deletion, kind, client, what) "
                       "VALUES (?, ?, ?, ?)", [(number, *line) for line in work])
        gone = [(row["client"], row["name"]) for row in plan.rows]
        db.executemany("INSERT OR IGNORE INTO deleted (client, name, deletion) VALUES (?, ?, ?)",
                       [(*one, number) for one in gone])
        for table in ("segments", "sound"):
            db.executemany(f"DELETE FROM {table} WHERE client = ? AND name = ?", gone)
        db.executemany("DELETE FROM notes WHERE job = ? AND id = ?",
                       [(job, note) for note in (*(one["id"] for one in plan.notes), *days)])
        db.executemany("UPDATE meetings SET state = 'waiting', reason = NULL, changed_at = ? "
                       "WHERE job = ? AND id = ?",
                       [(now, job, meeting["id"]) for meeting in plan.meetings])
        return number


class ByAnOlderServer(CommandCase, statements_case.Case):
    """A server runs that was started before a newer JobOS was installed. It has the records open
    and goes on with the code that it loaded. A command of the newer JobOS has brought the records
    to their new form since."""

    def setUp(self):
        super().setUp()
        self.service.deletions = Older(self.store, self.archive, self.watch, self.state,
                                       clock=self.clock)
        # What the step to the form with statements brings is taken out, and brought anew.
        with contextlib.closing(sqlite3.connect(self.store.path)) as raw, raw:
            for change in ("DROP TRIGGER deletions_name_work",
                           "ALTER TABLE deletions DROP COLUMN work",
                           "DROP TRIGGER deletions_name_statements", "DROP TABLE statements",
                           "DROP TABLE statement_changes", "DROP TABLE statement_readings",
                           "ALTER TABLE deletions DROP COLUMN statements",
                           "ALTER TABLE notes DROP COLUMN wording", "DROP TABLE handouts",
                           "ALTER TABLE deletions DROP COLUMN downloads",
                           "DROP TABLE download_recordings", "DROP TABLE downloads",
                           *tasks_before.ALL, tasks_before.SOUND,
                           "UPDATE meta SET value = '7' WHERE key = 'schema'"):
                raw.execute(change)
        Store(self.store.path).close()

    def everything(self) -> tuple:
        """What is in the records, and which files are beside them."""
        return (list(self.store._connection.iterdump()),
                sorted(path for path in self.data.rglob("*")
                       if not path.name.startswith("server.db")))

    def stands(self) -> tuple[int, int]:
        """A stretch in which the words of a statement were heard."""
        meeting = self.met()
        self.stated(meeting, PILOT)
        return meeting["start"] + 700, meeting["start"] + 702

    def test_a_server_of_the_older_form_that_has_the_records_open_deletes_nothing(self):
        """The command sees by the plan that the server names no statements. A program that does
        not look at that is told that the server failed, and the log says why."""
        first, last = self.stands()
        before = self.everything()
        self.assertEqual(self.deletes(*self.stretch(first, last), "--yes"), (
            1, "", "jobos: the server that runs was started from an older JobOS, which cannot "
            "delete a stretch. Start it again: with `jobos server autostart on` where it starts "
            "at login, and otherwise with `jobos server stop` and `jobos server run`\n"))
        with self.assertLogs("jobos.server", "ERROR") as logged:
            self.assertEqual(self.ask(
                "POST", "/v1/owner/jobs/acme/deletions", self.service.owner_token,
                {"from": first, "to": last, "within": {"from": 0, "to": last + P}}),
                (500, {"error": "server", "message": "the server failed on this request"}))
        # Of the work and the replies it says nothing either, and SQLite does not say which of the
        # three comes first.
        self.assertRegex("".join(logged.output), "this deletion does not say what it did with the "
                                                 "(statements|names of the work|replies)")
        self.assertEqual(self.everything(), before)

    def test_the_request_of_a_recorded_computer_waits_there_for_the_next_server(self):
        first, last = self.stands()
        before, token = self.everything(), self.tokens["laptop"]
        api = Api(f"http://127.0.0.1:{self.port}", token)
        self.addCleanup(api.close)
        dirs = paths.prepare(paths.dirs())
        entry = deletions.add(dirs, first, last, pairing.Pairing(
            api.server, self.client.id, token, {"slug": "acme"}))
        with self.assertLogs("jobos.server", "ERROR"), self.assertRaises(Refused) as caught:
            deletions.ask(dirs, entry, api)
        self.assertEqual((caught.exception.status, caught.exception.error), (500, "server"))
        self.assertEqual((deletions.waiting(dirs), self.everything()), ([entry], before))
        self.service.deletions = self.another()
        done = deletions.ask(dirs, entry, api)
        self.assertEqual((done.request, done.answer["statements"], self.rows()),
                         (deletions.DONE, 1, []))

    def test_without_the_trigger_it_would_delete_and_leave_the_statement(self):
        first, last = self.stands()
        with self.store.transaction() as db:
            for named in ("statements", "work", "replies"):
                db.execute(f"DROP TRIGGER deletions_name_{named}")
        answer = self.service.deletions.by_client(self.client, {
            "id": "0" * 32, "from": first, "to": last})
        self.assertEqual((answer["recordings"], answer["statements"],
                          [row["text"] for row in self.rows()]), (1, None, [PILOT["text"]]))


if __name__ == "__main__":
    unittest.main()
