"""`jobos server brief` and `jobos server note`: what the commands print, what they write
into the server's records, and what they refuse."""

import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from jobos import cli, paths
from jobos.server import notes as notes_module
from jobos.server import run
from jobos.server.store import Store

T0 = 1773483300   # 2026-03-14 10:15:00 UTC
INPUT = "3f" * 32
DAY = "2026-03-14"
MISSING = "n_000000000000"


def local(seconds, form="%Y-%m-%d %H:%M"):
    return datetime.fromtimestamp(seconds).strftime(form)


class CommandCase(unittest.TestCase):
    """A server's directories in a temporary place, with the jobs `acme` and `globex`."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.store = Store(run.store_path(paths.prepare(paths.dirs())))
        self.addCleanup(self.store.close)
        self.store.add_job("acme", "Acme Ltd")
        self.store.add_job("globex")
        self.kept = self.store.notes

    def run_command(self, *words, stdin=b""):
        """Run `jobos server ...` with `stdin` as its standard input. Returns the status,
        what it printed, and what it said on stderr."""
        out, err = io.StringIO(), io.StringIO()
        given = None if stdin is None else io.TextIOWrapper(io.BytesIO(stdin))
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(sys, "stdin", given):
            try:
                code = cli.main(["server", *words])
            except SystemExit as stop:     # argparse ends so, for wrong usage and for help
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def refused(self, *words, **more):
        """That a command fails with one line on stderr and prints nothing. Returns the
        line."""
        code, out, err = self.run_command(*words, **more)
        self.assertEqual((code, out), (1, ""), err)
        self.assertTrue(err.startswith("jobos: "), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        return err.strip()

    def file(self, name, content):
        """A file of that name with that content: text is written as UTF-8, byte for
        byte on every system."""
        path = self.tmp / name
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return str(path)

    def notes(self, job="acme"):
        """The job's notes, whole, the newest change first."""
        return [self.kept.note(job, note["id"]) for note in self.kept.listed(job)[0]]

    def write(self, job="acme", **note):
        return self.kept.write(job, note)[0]

    def at(self, moment):
        """Have the notes written from here on carry this moment."""
        self.kept.clock = lambda: moment

    def a_meeting(self, job="acme"):
        """A meeting whose transcript is ready."""
        client, _ = self.store.pair(self.store.invite(job), "laptop", "linux")
        [identifier] = self.store.set_meetings(job, client.id, T0, [
            {"start": T0, "end": T0 + 900, "sound": INPUT}])["added"]
        self.store.mark_meeting(job, identifier, "ready")
        return identifier


class Brief(CommandCase):
    def test_a_job_without_a_brief_is_said_to_have_none_and_how_to_set_one(self):
        code, out, err = self.run_command("brief", "acme")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.strip(), "The job acme has no brief yet. Set one with: "
                                      "jobos server brief acme FILE")

    def test_the_brief_is_set_to_the_text_of_a_file_and_printed(self):
        path = self.file("brief.txt", "Acme Ltd makes anvils.\nIt sells them, too.\n")
        code, out, err = self.run_command("brief", "acme", path)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.strip(), "The brief of acme is set: 42 characters.")
        [note] = self.notes()
        self.assertEqual((note["kind"], note["title"], note["text"]),
                         ("brief", "Brief", "Acme Ltd makes anvils.\nIt sells them, too."))
        self.assertEqual(notes_module.BRIEF_TITLE, "Brief")
        code, out, err = self.run_command("brief", "acme")
        self.assertEqual((code, out, err),
                         (0, "Acme Ltd makes anvils.\nIt sells them, too.\n", ""))
        self.assertEqual(self.notes("globex"), [])

    def test_the_brief_is_set_from_the_standard_input_and_replaced_by_the_next(self):
        code, out, _ = self.run_command("brief", "acme", "-", stdin=b"x\n")
        self.assertEqual((code, out.strip()), (0, "The brief of acme is set: 1 character."))
        [first] = self.notes()
        code, out, _ = self.run_command("brief", "acme", self.file("brief.txt", "Anvils."))
        self.assertEqual((code, out.strip()), (0, "The brief of acme is set: 7 characters."))
        [second] = self.notes()
        self.assertEqual((second["id"], second["text"]), (first["id"], "Anvils."))

    def test_a_brief_longer_than_2000_characters_is_said_to_be_shown_in_part(self):
        self.assertEqual(notes_module.BRIEF_SHOWN, 2000)
        code, out, _ = self.run_command("brief", "acme", self.file("brief.txt", "a" * 2000))
        self.assertEqual((code, out.splitlines()), (0, ["The brief of acme is set: 2000 "
                                                        "characters."]))
        code, out, _ = self.run_command("brief", "acme", self.file("brief.txt", "a" * 2001))
        first, second = out.splitlines()
        self.assertEqual((code, first), (0, "The brief of acme is set: 2001 characters."))
        self.assertEqual(second, "A chat of the job's agent starts with its first 2000 "
                                 "characters, and the agent reads the rest when it asks.")

    def test_a_file_is_read_as_utf8_text_whatever_system_wrote_it(self):
        """An editor may put a byte order mark at the start, and end its lines with a
        carriage return and a line feed."""
        path = self.file("brief.txt", b"\xef\xbb\xbfAnvils at 20 \xc2\xb0C.\r\nSold.\r\n")
        self.assertEqual(self.run_command("brief", "acme", path)[0], 0)
        self.assertEqual(self.notes()[0]["text"], "Anvils at 20 \u00b0C.\nSold.")
        self.assertEqual(self.run_command("brief", "acme", "-", stdin=b"one\rtwo\r\n")[0], 0)
        self.assertEqual(self.notes()[0]["text"], "one\ntwo")

    def test_what_cannot_be_the_brief_is_said_in_one_sentence_and_nothing_is_written(self):
        folder = self.tmp / "folder"
        folder.mkdir()
        for given, says in ((self.file("brief.txt", b"Anvils \xff\xfe"), "not UTF-8 text"),
                            (str(self.tmp / "absent.txt"), "cannot be read"),
                            (str(folder), "cannot be read"),
                            (self.file("empty.txt", b""), "holds no text"),
                            (self.file("blank.txt", " \n\t\n"), "holds no text")):
            said = self.refused("brief", "acme", given)
            self.assertIn(says, said)
            self.assertIn(Path(given).name, said)
        said = self.refused("brief", "acme", self.file("long.txt", "a" * 30_001))
        self.assertIn("30001", said, "how long it is")
        self.assertIn("30000", said, "and how long it may be")
        said = self.refused("brief", "acme", "-", stdin=b"\xff")
        self.assertIn("the standard input is not UTF-8 text", said)
        said = self.refused("brief", "acme", "-", stdin=b"\n")
        self.assertIn("the standard input holds no text", said)
        said = self.refused("brief", "acme", "-", stdin=None)
        self.assertIn("the standard input cannot be read", said)
        self.assertEqual(self.notes(), [])
        self.assertEqual(self.run_command("brief", "acme", self.file("b.txt", "a" * 30_000))[0],
                         0)

    def test_a_job_that_the_server_does_not_have_is_said_before_anything_is_read(self):
        for words in (("brief", "nowhere"), ("brief", "nowhere", "-"),
                      ("brief", "nowhere", str(self.tmp / "absent.txt")),
                      ("note", "add", "nowhere", "--kind", "fact"),
                      ("note", "list", "nowhere"), ("note", "search", "nowhere", "anvils"),
                      ("note", "show", "nowhere", MISSING),
                      ("note", "remove", "nowhere", MISSING)):
            said = self.refused(*words, stdin=None)
            self.assertEqual(said, 'jobos: there is no job called nowhere. Your jobs are acme '
                                   '("Acme Ltd") and globex.', words)


class Adding(CommandCase):
    def test_a_fact_is_added_from_a_file_and_its_identifier_is_printed(self):
        path = self.file("builds.txt", "The build runs every night.\nIt takes an hour.\n")
        code, out, err = self.run_command("note", "add", "acme", "--kind", "fact", path)
        self.assertEqual((code, err), (0, ""))
        [note] = self.notes()
        self.assertEqual(out, note["id"] + "\n")
        self.assertRegex(note["id"], r"\An_[0-9a-f]{12}\Z")
        self.assertEqual((note["kind"], note["title"], note["text"]),
                         ("fact", "The build runs every night.",
                          "The build runs every night.\nIt takes an hour."))
        self.assertEqual(self.notes("globex"), [])

    def test_the_file_is_named_after_the_options_or_before_them(self):
        path = self.file("builds.txt", "The build runs every night.")
        for words in (("acme", "--kind", "fact", "--title", "After", path),
                      ("acme", path, "--kind", "fact", "--title", "Before"),
                      ("--kind", "fact", "acme", "--title", "Between", path)):
            code, out, err = self.run_command("note", "add", *words)
            self.assertEqual((code, err), (0, ""), words)
            self.assertEqual(self.kept.note("acme", out.strip())["text"],
                             "The build runs every night.")
        self.assertEqual(sorted(note["title"] for note in self.notes()),
                         ["After", "Before", "Between"])
        # Two files are one too many, and an option that does not exist is no file.
        for words in (("acme", "--kind", "fact", path, path),
                      ("acme", path, "--kind", "fact", path),
                      ("acme", "--kind", "fact", path, "--pinned"),
                      ("acme", "--kind", "fact", "--pinned")):
            code, out, err = self.run_command("note", "add", *words, stdin=b"A fact.")
            self.assertEqual((code, out), (2, ""), words)
        self.assertEqual(len(self.notes()), 3)
        # A word too many is wrong usage of the other commands as it was.
        for words in (("list", "acme", "more"), ("show", "acme", MISSING, "more"),
                      ("remove", "acme", MISSING, "more")):
            code, out, err = self.run_command("note", *words)
            self.assertEqual((code, out), (2, ""), words)

    def test_a_fact_without_a_title_is_titled_by_the_first_line_of_its_text(self):
        for stdin, title in ((b"One line.", "One line."), (b"\n\n  First.  \nSecond.\n", "First."),
                             (b"t" * 250 + b"\nmore", "t" * 200),
                             (b"First.\r\nSecond.", "First.")):
            code, out, _ = self.run_command("note", "add", "acme", "--kind", "fact",
                                            stdin=stdin)
            self.assertEqual(code, 0)
            self.assertEqual(self.kept.note("acme", out.strip())["title"], title)
        code, out, _ = self.run_command("note", "add", "acme", "--kind", "fact", "-",
                                        stdin=b"From a hyphen.")
        self.assertEqual(self.kept.note("acme", out.strip())["title"], "From a hyphen.")
        code, out, _ = self.run_command("note", "add", "acme", "--kind", "fact", "--title",
                                        "Builds", stdin=b"Every night.")
        note = self.kept.note("acme", out.strip())
        self.assertEqual((note["title"], note["text"]), ("Builds", "Every night."))
        self.assertEqual(len(self.notes()), 6, "every fact is a note of its own")

    def test_a_document_is_titled_by_the_name_of_its_file_or_by_the_title_given(self):
        path = self.file("handbook.txt", "How anvils are tested.\n")
        code, out, _ = self.run_command("note", "add", "acme", "--kind", "document", path)
        note = self.kept.note("acme", out.strip())
        self.assertEqual((code, note["kind"], note["title"], note["text"]),
                         (0, "document", "handbook.txt", "How anvils are tested."))
        code, out, _ = self.run_command("note", "add", "acme", "--kind", "document",
                                        "--title", "The handbook", path)
        self.assertEqual(self.kept.note("acme", out.strip())["title"], "The handbook")
        code, out, _ = self.run_command("note", "add", "acme", "--kind", "document",
                                        "--title", "From a pipe", stdin=b"Piped words.")
        note = self.kept.note("acme", out.strip())
        self.assertEqual((code, note["title"], note["text"]), (0, "From a pipe", "Piped words."))
        self.assertEqual(len(self.notes()), 3)

    def test_a_document_from_the_standard_input_needs_a_title(self):
        for words in (("note", "add", "acme", "--kind", "document"),
                      ("note", "add", "acme", "--kind", "document", "-")):
            said = self.refused(*words, stdin=b"Piped words.")
            self.assertIn("--title", said)
        self.assertEqual(self.notes(), [])

    def test_what_cannot_be_a_note_is_said_in_one_sentence_and_nothing_is_written(self):
        add = ("note", "add", "acme", "--kind")
        self.assertIn("not UTF-8 text", self.refused(*add, "fact", self.file("f.txt", b"\xff")))
        self.assertIn("cannot be read", self.refused(*add, "document",
                                                     str(self.tmp / "absent.txt")))
        self.assertIn("holds no text", self.refused(*add, "fact", self.file("e.txt", b" \n")))
        said = self.refused(*add, "document", self.file("long.txt", "a" * 30_001))
        self.assertIn("30001", said)
        self.assertIn("30000", said)
        self.assertIn("title", self.refused(*add, "fact", "--title", " ", stdin=b"A fact."))
        self.assertIn("201", self.refused(*add, "fact", "--title", "t" * 201, stdin=b"A fact."))
        self.assertIn("NUL", self.refused(*add, "fact", stdin=b"A fact\x00."))
        self.assertEqual(self.notes(), [])

    def test_the_other_three_kinds_are_not_added_here_and_the_help_says_whence_they_come(self):
        for kind in ("brief", "meeting", "day", "note"):
            code, out, err = self.run_command("note", "add", "acme", "--kind", kind,
                                              stdin=b"Words.")
            self.assertEqual((code, out), (2, ""), kind)
            self.assertIn("--kind", err)
        code, out, err = self.run_command("note", "add", "acme", stdin=b"Words.")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("--kind", err)
        self.assertEqual(self.notes(), [])
        code, out, _ = self.run_command("note", "add", "--help")
        said = " ".join(out.split())
        self.assertEqual(code, 0)
        self.assertIn("jobos server brief", said)
        self.assertIn("meetings and of days are written by the job's agent", said)


class Listing(CommandCase):
    def one_of_each(self):
        """A note of every kind, a minute apart, the brief first. Returns them newest
        first."""
        meeting = self.a_meeting()
        written = []
        for number, note in enumerate((
                {"kind": "brief", "title": "Brief", "text": "Acme Ltd makes anvils."},
                {"kind": "meeting", "title": "Weekly planning", "text": "The week was planned.",
                 "meeting": meeting, "input": INPUT},
                {"kind": "day", "title": "A day of deliveries", "text": "Two meetings.",
                 "day": DAY},
                {"kind": "fact", "title": "Builds", "text": "The build runs every night."},
                {"kind": "document", "title": "handbook.txt", "text": "How anvils are made."})):
            self.at(T0 + 60.0 * number)
            written.append(self.write(**note))
        return written[::-1]

    def test_a_job_without_notes_is_said_to_have_none(self):
        code, out, err = self.run_command("note", "list", "acme")
        self.assertEqual((code, out.strip(), err), (0, "No notes are kept for acme yet.", ""))

    def test_the_notes_are_listed_newest_change_first_with_kind_time_length_and_title(self):
        paper, fact, day, meeting, brief = self.one_of_each()
        self.write("globex", kind="fact", title="Rockets", text="They are heavy.")
        code, out, err = self.run_command("note", "list", "acme")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines(), [
            f"{paper['id']}  document  {local(T0 + 240)}      20 characters  handbook.txt",
            f"{fact['id']}  fact      {local(T0 + 180)}      27 characters  Builds",
            f"{day['id']}  day       {local(T0 + 120)}      13 characters  A day of deliveries"
            f"  (day {DAY})",
            f"{meeting['id']}  meeting   {local(T0 + 60)}      21 characters  Weekly planning"
            f"  (meeting {meeting['meeting']})",
            f"{brief['id']}  brief     {local(T0)}      22 characters  Brief"])

    def test_a_note_of_one_character_is_not_said_to_have_several(self):
        note = self.write(kind="fact", title="Short", text="x")
        _, out, _ = self.run_command("note", "list", "acme")
        self.assertIn("       1 character   Short", out)
        _, out, _ = self.run_command("note", "show", "acme", note["id"])
        self.assertIn(", 1 character, ", out.splitlines()[1])

    def test_every_note_is_listed_and_not_the_first_twenty(self):
        for number in range(25):
            self.write(kind="fact", title=f"note {number}", text="A fact.")
        code, out, _ = self.run_command("note", "list", "acme")
        self.assertEqual((code, len(out.splitlines())), (0, 25))
        code, out, _ = self.run_command("note", "search", "acme", "fact")
        self.assertEqual((code, len(out.splitlines())), (0, 25))

    def test_kind_and_days_narrow_the_list(self):
        newest_first = self.one_of_each()
        for note in newest_first:
            code, out, _ = self.run_command("note", "list", "acme", "--kind", note["kind"])
            self.assertEqual([line.split()[0] for line in out.splitlines()], [note["id"]])
        now = time.time()
        self.at(now - 3 * 86400 - 3600)
        old = self.write(kind="fact", title="Old", text="From days ago.")
        self.at(now - 3600)
        new = self.write(kind="fact", title="New", text="From this hour.")
        for days, expected in (("1", [new]), ("3", [new]), ("4", [new, old])):
            code, out, _ = self.run_command("note", "list", "acme", "--days", days)
            self.assertEqual([line.split()[0] for line in out.splitlines()],
                             [note["id"] for note in expected], days)
        for words, says in (
                (("--days", "4", "--kind", "day"),
                 "No note of acme of the kind day was changed in the last 4 days."),
                (("--days", "1", "--kind", "brief"),
                 "No note of acme of the kind brief was changed in the last day."),
                (("--kind", "fact"), "No note of globex is of the kind fact.")):
            job = "globex" if "globex" in says else "acme"
            code, out, _ = self.run_command("note", "list", job, *words)
            self.assertEqual((code, out.strip()), (0, says))
        self.at(now - 5 * 86400)
        self.write("globex", kind="fact", title="Rockets", text="They are heavy.")
        code, out, _ = self.run_command("note", "list", "globex", "--days", "2")
        self.assertEqual((code, out.strip()),
                         (0, "No note of globex was changed in the last 2 days."))
        self.assertIn("--days", self.refused("note", "list", "acme", "--days", "0"))
        code, _, err = self.run_command("note", "list", "acme", "--kind", "note")
        self.assertEqual(code, 2)
        self.assertIn("--kind", err)

    def test_json_lists_the_notes_as_the_owners_address_does(self):
        self.one_of_each()
        code, out, _ = self.run_command("note", "list", "acme", "--json")
        self.assertEqual((code, json.loads(out)), (0, self.kept.listed("acme")[0]))
        self.assertEqual(len(json.loads(out)), 5)
        code, out, _ = self.run_command("note", "list", "globex", "--json")
        self.assertEqual((code, json.loads(out)), (0, []))

    def test_a_search_lists_the_notes_that_hold_every_word(self):
        self.one_of_each()
        both = self.write(kind="fact", title="Planning", text="The budget is decided.")
        code, out, err = self.run_command("note", "search", "acme", "PLANNING", "budget")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines(), [
            f"{both['id']}  fact      {local(T0 + 240)}      22 characters  Planning"])
        code, out, _ = self.run_command("note", "search", "acme", "planning")
        self.assertEqual([line.split()[1] for line in out.splitlines()], ["fact", "meeting"])
        code, out, _ = self.run_command("note", "search", "acme", "planning", "--kind",
                                        "meeting")
        self.assertEqual([line.split()[1] for line in out.splitlines()], ["meeting"])
        # Words given as one argument are words all the same.
        code, out, _ = self.run_command("note", "search", "acme", "budget  planning")
        self.assertEqual([line.split()[0] for line in out.splitlines()], [both["id"]])
        code, out, _ = self.run_command("note", "search", "acme", "planning", "--json")
        self.assertEqual(json.loads(out), self.kept.listed("acme", words=["planning"])[0])
        code, out, err = self.run_command("note", "search", "acme", "planning", "absent")
        self.assertEqual((code, out.strip(), err),
                         (0, "No note of acme holds every one of the words: planning absent",
                          ""))
        code, out, _ = self.run_command("note", "search", "globex", "planning")
        self.assertIn("No note of globex", out)
        code, _, err = self.run_command("note", "search", "acme")
        self.assertEqual(code, 2, "a search without a word is wrong usage")


class Showing(CommandCase):
    def test_a_note_is_shown_with_its_title_and_kind_above_its_text(self):
        self.at(float(T0))
        note = self.write(kind="fact", title="Builds", text="Every night.\n\nIt takes an hour.")
        code, out, err = self.run_command("note", "show", "acme", note["id"])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, "Builds\n"
                              f"A fact of acme, changed {local(T0)}, 31 characters, "
                              f"{note['id']}\n\nEvery night.\n\nIt takes an hour.\n")

    def test_the_kind_is_said_in_words_with_the_meeting_or_the_day(self):
        meeting = self.a_meeting()
        for note, says in (
                ({"kind": "brief", "title": "Brief", "text": "Anvils."}, "The brief of acme, "),
                ({"kind": "meeting", "title": "Weekly planning", "text": "Planned.",
                  "meeting": meeting, "input": INPUT},
                 f"The record of the meeting {meeting} of acme, "),
                ({"kind": "day", "title": "A day", "text": "Two meetings.", "day": DAY},
                 f"The record of the day {DAY} of acme, "),
                ({"kind": "document", "title": "handbook.txt", "text": "How."},
                 "A document of acme, ")):
            written = self.write(**note)
            code, out, _ = self.run_command("note", "show", "acme", written["id"])
            title, kind, empty, *text = out.splitlines()
            self.assertEqual((code, title, empty, text), (0, note["title"], "", [note["text"]]))
            self.assertTrue(kind.startswith(says), kind)

    def test_json_gives_the_note_whole(self):
        note = self.write(kind="document", title="handbook.txt", text="How anvils are made.")
        code, out, _ = self.run_command("note", "show", "acme", note["id"], "--json")
        self.assertEqual((code, json.loads(out)), (0, note))

    def test_a_note_that_the_job_does_not_have_is_one_line_and_a_failure(self):
        theirs = self.write("globex", kind="fact", title="Rockets", text="They are heavy.")
        for identifier in (MISSING, theirs["id"]):
            for action in ("show", "remove"):
                said = self.refused("note", action, "acme", identifier)
                self.assertEqual(said, f"jobos: the job acme has no note {identifier}")
        self.assertEqual(self.notes("globex"), [theirs])


class Removing(CommandCase):
    def test_a_note_is_removed_and_said_to_be_by_kind_and_title(self):
        meeting = self.a_meeting()
        kept = self.write(kind="fact", title="Kept", text="This one stays.")
        for note, says in (
                ({"kind": "fact", "title": "Builds", "text": "Nightly."}, "a fact of acme"),
                ({"kind": "brief", "title": "Brief", "text": "Anvils."}, "the brief of acme"),
                ({"kind": "meeting", "title": "Weekly planning", "text": "Planned.",
                  "meeting": meeting, "input": INPUT},
                 f"the record of the meeting {meeting} of acme"),
                ({"kind": "day", "title": "A day", "text": "Two meetings.", "day": DAY},
                 f"the record of the day {DAY} of acme")):
            written = self.write(**note)
            code, out, err = self.run_command("note", "remove", "acme", written["id"])
            self.assertEqual((code, err), (0, ""))
            stays = ["It stays away until you ask your agent for it or much more is said in that "
                     "meeting."] if note["kind"] == "meeting" else []
            self.assertEqual(out.splitlines(),
                             [f"Removed {says}: {note['title']} ({written['id']})", *stays])
            self.assertEqual(self.notes(), [kept])
        self.assertIn(written["id"], self.refused("note", "remove", "acme", written["id"]))


if __name__ == "__main__":
    unittest.main()
