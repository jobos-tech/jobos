"""`jobos server statement`, run as a person runs it, on a server's records in a temporary place:
what the commands print that list, find and show statements, and what they refuse."""

import contextlib
import functools
import io
import json
import os
import unittest
from unittest import mock

from jobos import cli
from jobos.server import clock, statements_api, statements_cli
from jobos.server.statements import wording_of
from jobos.server.store import Store
from tests import statements_case
from tests.statements_case import CREW, P, PILOT, SAID, SIGNS, T0

SOUND = T0 - 2 * P
"""Where the sound of a computer begins in which a meeting is found that begins at 10:15."""

HOUR = 3600
DAY = 24 * HOUR
FRIDAYS = "No delivery after 16:00 on Fridays."
RULES = ("The yard takes deliveries from six in the morning. No delivery is taken after four on "
         "Fridays. Whoever comes later waits at the gate until Monday.")
UNREAD = "Unread: an agent wrote these, and nobody has checked them."
ACCEPT = ("Accept one with `jobos server statement accept acme ID`, or all of a meeting with "
          "`--meeting ID`.")


class Case(statements_case.Case):
    """The commands open the records of the server for themselves, at the time that the test says.
    The job has no time zone, so its times are by this computer's clock, which is at UTC here."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp)}))
        self.enterContext(mock.patch.object(statements_cli, "Store",
                                            functools.partial(Store, clock=self.clock)))
        self.enterContext(mock.patch.object(clock, "_own", lambda seconds: 0))

    def command(self, *words: str, encoding: str = "utf-8") -> tuple[int, str, str]:
        """Run `jobos server statement ...`. Its status, what it printed, and what it printed as an
        error."""
        out = io.TextIOWrapper(io.BytesIO(), encoding=encoding, newline="\n")
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                status = cli.main(["server", "statement", *words])
            except SystemExit as ended:     # argparse ends so, for wrong usage and for help
                status = ended.code
        out.flush()
        return status, out.buffer.getvalue().decode(encoding), err.getvalue()

    def says(self, *words: str, **more) -> str:
        """What a command prints that does what it was asked for."""
        status, out, err = self.command(*words, **more)
        self.assertEqual((status, err), (0, ""))
        return out

    def refused(self, *words: str) -> str:
        """The one line with which a command fails that prints nothing else."""
        status, out, err = self.command(*words)
        self.assertEqual((status, out), (1, ""), err)
        self.assertEqual((err[:7], err.count("\n")), ("jobos: ", 1), err)
        return err[7:-1]

    # Statements

    def told(self, text: str, kind: str = "fact", day: str = "2026-03-12", person: bool = True,
             **more) -> dict:
        """A statement for a day, which the person writes, or without `person` an agent."""
        [answer] = self.write(person, day=day, statements=[{"kind": kind, "text": text, **more}],
                              **({} if person else {"writer": "chat"}))
        return answer["written"]

    def ruled(self, words: str = RULES, title: str = "Rules of the yard", **more) -> dict:
        """A statement that an agent has made of a document with these words."""
        note = self.written("document", title, text=words)
        [answer] = self.write(writer="chat", document=note["id"], wording=wording_of(words),
                              statements=[{"kind": "constraint", "text": FRIDAYS,
                                           "quote": "no delivery is taken after four on Fridays",
                                           **more}])
        return answer["written"]

    def changed(self, what: str, one: dict, *given) -> dict:
        """What the person does with a statement on the page."""
        return getattr(self.store.statements, what)("acme", one["id"], *given, "page")

    def accept(self, *ones: dict) -> None:
        self.store.statements.accept("acme", [one["id"] for one in ones], "page")


class AsTheDesignShowsIt(Case):
    """What was said on 14 March 2026 and written down that evening by the daily pass, which the
    person read the next morning."""

    def setUp(self):
        super().setUp()
        self.now = T0 - 22 * DAY
        self.fact = self.written("fact", "Crew list: where it is kept", text="In the office.")
        self.now = T0 - 2 * DAY
        self.fridays = self.told(FRIDAYS, "constraint")
        self.store.job_settings.change("acme", {"read_meetings": True}, "command")
        self.now = T0 + 8 * HOUR + 17 * 60
        self.meeting = self.met(SOUND, said=(*SAID, (1085, 3, "them", "Who signs for those?")))
        self.pilot, self.signs, self.crew = self.stated(
            self.meeting, PILOT, {**SIGNS, "quote": "Who signs for those", "whose": "Ada"},
            {**CREW, "text": "Send Ada the crew list by Friday.",
             "quote": "I'll send you the crew list by Friday noon"}, writer="pass")
        self.now = T0 + 21 * HOUR + 55 * 60
        self.changed("correct", self.crew, {"text": "Send Ada the crew list by Friday noon."})
        self.now += 10 * 60

    def test_the_list_has_the_accepted_ones_and_then_the_unread_ones(self):
        self.assertEqual(self.says("list", "acme", "--days", "7"), f"""\
{self.crew["id"]}  action      2026-03-14 10:31  me   Send Ada the crew list by Friday noon.
{self.fridays["id"]}  constraint  2026-03-12             No delivery after 16:00 on Fridays.

Unread: an agent wrote these, and nobody has checked them.
{self.signs["id"]}  question    2026-03-14 10:33  Ada  Who signs for parts that arrive early?
{self.pilot["id"]}  decision    2026-03-14 10:26       The pilot starts on 23 March in two yards.
Accept one with `jobos server statement accept acme ID`, or all of a meeting with `--meeting ID`.
""")

    def test_one_is_shown_whole_with_its_earlier_wording(self):
        self.assertEqual(self.says("show", "acme", self.crew["id"]), f"""\
Send Ada the crew list by Friday noon.
A next action of acme from 2026-03-14 10:31. Whose: me. Accepted on 2026-03-15 at 08:10.

    I'll send you the crew list by Friday noon

From the computer's microphone, in the meeting {self.meeting["id"]} at 10:31:08.
Written by the daily pass on 2026-03-14 at 18:32. Corrected on 2026-03-15 at 08:10; until then:
Send Ada the crew list by Friday.
""")

    def test_words_are_looked_for_in_the_statements_and_in_the_facts(self):
        self.assertEqual(self.says("search", "acme", "crew", "list"), f"""\
{self.crew["id"]}  action      2026-03-14 10:31  me   Send Ada the crew list by Friday noon.
{self.fact["id"]}  a note of the kind fact, 2026-02-20  Crew list: where it is kept
""")


class Listing(Case):
    def lines(self, *words: str) -> list[str]:
        return self.says("list", "acme", *words).splitlines()

    def texts(self, *words: str) -> list[str]:
        """The texts of a list as `--json` gives it, the newest first."""
        return [one["text"] for one in json.loads(self.says("list", "acme", "--json", *words))]

    def test_only_unread_ones_stand_under_their_sentence_without_an_empty_line(self):
        [pilot] = self.stated(self.met(SOUND), PILOT)
        self.assertEqual(self.lines(), [
            UNREAD, f"{pilot['id']}  decision    2026-03-14 10:26       {PILOT['text']}", ACCEPT])
        self.accept(pilot)
        self.assertEqual(self.lines(), [
            f"{pilot['id']}  decision    2026-03-14 10:26       {PILOT['text']}"])

    def test_the_names_stand_in_a_column_that_is_as_wide_as_the_longest_of_them(self):
        ones = [self.told("It is so.", whose=whose) for whose in ("", "me", "Ada and Bryn")]
        for one, whose in zip(ones, ("            ", "me          ", "Ada and Bryn")):
            self.assertIn(f"{one['id']}  fact        2026-03-12        {whose}  It is so.",
                          self.lines())

    def test_it_is_narrowed_by_each_of_its_words(self):
        meeting = self.met(SOUND)
        self.stated(meeting, PILOT, SIGNS, CREW)
        self.told("The gate is green.", whose="Ada Byron")
        self.now += 2 * DAY
        self.told("The gate has a flag.", "decision")
        pilot, signs, crew, green, flag = (PILOT["text"], SIGNS["text"], CREW["text"],
                                           "The gate is green.", "The gate has a flag.")
        for words, texts in (
                ((), {pilot, signs, crew, green, flag}),
                (("--kind", "decision"), {pilot, flag}),
                (("--whose", "ada  BYRON"), {green}), (("--whose", "Ada"), set()),
                (("--whose", ""), {pilot, signs, flag}),
                (("--unread",), {pilot, signs, crew}),
                (("--meeting", meeting["id"]), {pilot, signs, crew}),
                (("--days", "1"), {flag}), (("--days", "2"), {pilot, signs, crew, green, flag}),
                (("--unread", "--kind", "decision", "--days", "3"), {pilot})):
            with self.subTest(words=words):
                self.assertEqual(set(self.texts(*words)), texts)
        self.accept(*self.store.statements.every("acme")[1:2])
        self.assertEqual(len(self.texts("--days", "1")), 2,
                         "one that was changed on that day is given as well")

    def test_a_withdrawn_one_is_given_where_it_is_asked_for_and_says_so(self):
        gone, unread = self.told("The gate is blue."), self.told("The gate is red.", person=False)
        self.changed("withdraw", gone)
        self.changed("withdraw", unread)
        self.assertEqual(self.lines(), ["acme has no such statement."])
        self.assertEqual(self.lines("--withdrawn"), [
            f"{gone['id']}  fact        2026-03-12             The gate is blue. (withdrawn)", "",
            UNREAD, f"{unread['id']}  fact        2026-03-12             The gate is red. "
            "(withdrawn)", ACCEPT])

    def test_one_whose_source_is_another_one_now_says_so_behind_its_text(self):
        meeting, later = self.met(SOUND), self.met(SOUND + 3 * HOUR)
        [pilot], [crew] = self.stated(meeting, PILOT), self.stated(later, CREW)
        rules, old = self.ruled(), self.ruled(RULES + " So it was.", "Old rules")
        self.accept(pilot, crew, rules, old)
        ends = [("two yards.", ""), ("Friday noon.", ""), ("Fridays.", ""), ("Fridays.", "")]
        ones = (pilot, crew, rules, old)

        def hold():
            lines = {line[:14]: line for line in self.lines()}
            for one, (end, said) in zip(ones, ends):
                with self.subTest(end=end, said=said):
                    self.assertTrue(lines[one["id"]].endswith(end + said), lines[one["id"]])

        hold()
        self.transcript(meeting["id"], SAID[1:])
        self.store.notes.write("acme", {"kind": "document", "id": rules["document"],
                                        "title": "Rules", "text": "Others."})
        self.store.notes.remove("acme", old["document"])
        with self.store.transaction() as db:
            db.execute("DELETE FROM meetings WHERE id = ?", (later["id"],))
        self.changed("withdraw", old)
        self.assertEqual(len(self.lines()), 3)
        self.changed("restore", old)
        changed, gone = " (its source was changed)", " (its source is gone)"
        ends = [("two yards.", changed), ("Friday noon.", gone), ("Fridays.", changed),
                ("Fridays.", gone)]
        hold()

    def test_nothing_to_list_and_nothing_in_the_memory_are_told_apart(self):
        self.assertEqual(self.lines(), ["Nothing is in the memory of acme yet."])
        self.assertEqual(self.lines("--unread"), ["Nothing is in the memory of acme yet."])
        self.assertEqual(self.texts(), [])
        one = self.told("The gate is green.")
        self.assertEqual(self.lines("--unread"), ["acme has no such statement."])
        self.changed("withdraw", one)
        self.assertEqual(self.lines(), ["acme has no such statement."])

    def test_the_times_are_those_of_the_job_and_the_last_line_says_so(self):
        [pilot] = self.stated(self.met(SOUND), PILOT)
        self.store.job_settings.change("acme", {"zone": "Etc/GMT+12"}, "command")
        self.assertEqual(self.lines(), [
            UNREAD, f"{pilot['id']}  decision    2026-03-13 22:26       {PILOT['text']}", ACCEPT,
            "Times are acme's clock, Etc/GMT+12."])

    def test_a_program_gets_each_statement_as_the_request_gives_it(self):
        self.stated(self.met(SOUND), PILOT, CREW)
        self.told("The gate is green.")
        self.assertEqual(json.loads(self.says("list", "acme", "--json")),
                         self.store.statements.every("acme"))

    def test_a_kind_that_a_later_jobos_wrote_is_listed_by_its_word(self):
        one = self.told("The gate is green.")
        with self.store.transaction() as db:
            db.execute("UPDATE statements SET kind = 'risk'")
        self.assertEqual(self.lines(), [
            f"{one['id']}  risk        2026-03-12             The gate is green."])

    def test_what_cannot_be_asked_for_is_refused(self):
        self.assertEqual(self.refused("list", "acme", "--days", "0"),
                         "--days is a whole number of days, 1 or more")
        self.assertEqual(self.refused("list", "acme", "--meeting", "20260101T0000-none"),
                         "the job acme has no meeting 20260101T0000-none")
        for action in ("list", "search", "show", "chat"):
            words = () if action == "list" else ("s_000000000000",)
            self.assertEqual(self.refused(action, "nowhere", *words),
                             'there is no job called nowhere. Your job is acme ("Acme Ltd").')
        for words in (("list", "acme", "--kind", "note"), ("list", "acme", "--days", "week"),
                      ("list",), ("search", "acme"), ("show", "acme"), ("chat", "acme"), ()):
            with self.subTest(words=words):
                status, out, err = self.command(*words)
                self.assertEqual((status, out, err[:6]), (2, "", "usage:"))


class Searching(Case):
    def test_the_unread_ones_stand_below_the_facts_under_their_sentence(self):
        fact = self.written("fact", "The pilot", text="It has a flag.")
        [pilot] = self.stated(self.met(SOUND), PILOT)
        mine = self.told("The pilot has a sign.")
        self.assertEqual(self.says("search", "acme", "PILOT").splitlines(), [
            f"{mine['id']}  fact        2026-03-12             The pilot has a sign.",
            f"{fact['id']}  a note of the kind fact, 2026-03-14  The pilot", "", UNREAD,
            f"{pilot['id']}  decision    2026-03-14 10:26       {PILOT['text']}", ACCEPT])

    def test_every_word_is_looked_for_and_a_kind_leaves_the_others_out(self):
        fact = self.written("fact", "The gate", text="It is green.")
        self.written("document", "The gate", text="It is green.")
        green = self.told("The gate is green.")
        decided = self.told("The gate becomes green.", "decision")
        for words, found in ((("gate", "green"), [decided, green, fact]), (("gate green",), [
                decided, green, fact]), (("gate", "blue"), []),
                             (("green", "--kind", "decision"), [decided]),
                             (("green", "--kind", "fact"), [green, fact]),
                             (("becomes", "--kind", "fact"), [])):
            with self.subTest(words=words):
                answer = json.loads(self.says("search", "acme", *words, "--json"))
                self.assertEqual(set(answer), {"statements", "facts"})
                self.assertEqual(
                    sorted(one["id"] for one in (*answer["statements"], *answer["facts"])),
                    sorted(one["id"] for one in found))
                if not found:
                    self.assertEqual(self.says("search", "acme", *words),
                                     "Nothing in the memory of acme holds these words.\n")

    def test_a_fact_alone_is_found_and_no_statement_that_was_withdrawn(self):
        fact = self.written("fact", "The gate", text="It is green.")
        self.changed("withdraw", self.told("The gate is green."))
        self.store.job_settings.change("acme", {"zone": "Etc/GMT+12"}, "command")
        self.assertEqual(self.says("search", "acme", "gate"),
                         f"{fact['id']}  a note of the kind fact, 2026-03-14  The gate\n"
                         "Times are acme's clock, Etc/GMT+12.\n")


class Showing(Case):
    def shown(self, one: dict) -> list[str]:
        return self.says("show", "acme", one["id"]).splitlines()

    def test_one_that_nobody_has_checked_says_so(self):
        meeting = self.met(SOUND)
        [signs] = self.stated(meeting, SIGNS, writer="mcp")
        self.assertEqual(self.shown(signs), [
            "Who signs for parts that arrive early?",
            "An open question of acme from 2026-03-14 10:27. Unread: nobody has checked it.", "",
            "    Who signs for parts that arrive early", "",
            f"From what the computer played, in the meeting {meeting['id']} at 10:27:20.",
            "Written by an agent over MCP on 2026-03-14 at 16:15."])

    def test_one_for_a_day_has_no_quote_and_no_source(self):
        one = self.told("The gate is green.", whose="Ada")
        self.assertEqual(self.shown(one), [
            "The gate is green.",
            "A fact of acme from 2026-03-12. Whose: Ada. Accepted on 2026-03-14 at 16:15.", "",
            "Written by the person on 2026-03-14 at 16:15."])

    def test_one_from_a_document_names_it_and_keeps_the_lines_of_its_quote(self):
        one = self.ruled("No delivery is taken\n\nafter four on Fridays.",
                         quote="No delivery is taken after four on Fridays")
        self.assertEqual(self.shown(one), [
            FRIDAYS, "A constraint of acme from 2026-03-14. Unread: nobody has checked it.", "",
            "    No delivery is taken", "", "    after four on Fridays", "",
            f'From the document "Rules of the yard", {one["document"]}.',
            "Written by the agent in a chat on 2026-03-14 at 16:15."])

    def test_one_whose_source_is_another_one_now_has_the_sentence_on_it(self):
        meeting = self.met(SOUND)
        [pilot] = self.stated(meeting, PILOT)
        rules = self.ruled()
        self.transcript(meeting["id"], SAID[1:])
        self.store.notes.remove("acme", rules["document"])
        for one, source, since in (
                (pilot, f"From the computer's microphone, in the meeting {meeting['id']} at "
                        "10:26:41.", "The transcript of this meeting was made again since; the "
                                     "quote is of the earlier one."),
                (rules, f"From a document, {rules['document']}.",
                 "This document was removed since; the quote is of its text.")):
            lines = self.shown(one)
            self.assertEqual(lines[-3:-1], [source, since])

    def test_each_correction_has_what_was_there_until_then(self):
        one = self.told("The gate is green.", "question", person=False)
        minute = self.now
        for step, given in enumerate((
                {"text": "The gate is blue."}, {"kind": "decision", "whose": "Ada"},
                {"text": "The gate is red.", "whose": ""}), 1):
            self.now = minute + 60 * step
            self.changed("correct", one, given)
        self.now += 60
        self.changed("withdraw", one)
        self.now += 60
        self.changed("restore", one)
        self.assertEqual(self.shown(one), [
            "The gate is red.",
            "A decision of acme from 2026-03-12. Accepted on 2026-03-14 at 16:16.", "",
            "Written by the agent in a chat on 2026-03-14 at 16:15. Corrected on 2026-03-14 at "
            "16:16; until then:", "The gate is green.",
            "Corrected on 2026-03-14 at 16:17; until then:", "An open question. Whose: nobody.",
            "Corrected on 2026-03-14 at 16:18; until then:", "The gate is blue.", "Whose: Ada."])

    def test_one_that_was_withdrawn_says_since_when(self):
        one = self.told("The gate is green.")
        self.now += 60
        self.changed("withdraw", one)
        self.assertEqual(self.shown(one)[1], "A fact of acme from 2026-03-12. Accepted on "
                                             "2026-03-14 at 16:15. Withdrawn on 2026-03-14 at "
                                             "16:16.")

    def test_a_program_gets_it_as_the_request_gives_it(self):
        one = self.told("The gate is green.")
        self.changed("correct", one, {"text": "The gate is blue."})
        self.assertEqual(json.loads(self.says("show", "acme", one["id"], "--json")),
                         self.store.statements.one("acme", one["id"]))

    def test_the_times_are_those_of_the_job_and_the_last_line_says_so(self):
        [pilot] = self.stated(self.met(SOUND), PILOT)
        self.store.job_settings.change("acme", {"zone": "Etc/GMT+12"}, "command")
        lines = self.shown(pilot)
        self.assertIn(" from 2026-03-13 22:26.", lines[1])
        self.assertTrue(lines[5].endswith(" at 22:26:41."), lines[5])
        self.assertEqual(lines[6:], ["Written by the agent in a chat on 2026-03-14 at 04:15.",
                                     "Times are acme's clock, Etc/GMT+12."])

    def test_what_a_later_jobos_wrote_is_called_by_its_word(self):
        one = self.told("The gate is green.", whose="Ada")
        with self.store.transaction() as db:
            db.execute("UPDATE statements SET kind = 'offer', writer = 'import'")
        self.assertEqual(self.shown(one)[1:], [
            "An offer of acme from 2026-03-12. Whose: Ada. Accepted on 2026-03-14 at 16:15.", "",
            "Written by import on 2026-03-14 at 16:15."])

    def test_one_that_the_job_does_not_have_is_refused(self):
        self.store.add_job("globex")
        one = self.told("The gate is green.")
        self.assertEqual(self.refused("show", "globex", one["id"]),
                         f"the job globex has no statement {one['id']}")


class ForAChat(Case):
    def test_it_prints_the_text_that_the_page_gets(self):
        self.stated(self.met(SOUND), PILOT, CREW)
        ones = [one["id"] for one in self.store.statements.every("acme")]
        for zone in (None, "Etc/GMT+12"):
            self.store.job_settings.change("acme", {"zone": zone}, "command")
            text = statements_api.for_chat(self.store, "acme", ones[::-1], True,
                                           clock.of(self.store, "acme"))
            self.assertEqual(self.says("chat", "acme", "--unread", *ones[::-1]), text + "\n")
            self.assertIn("\n1. UNREAD, written by the agent in a chat and checked by nobody.\n"
                          "   Decision from ", text)

    def test_an_unread_one_is_taken_along_only_where_it_is_asked_for(self):
        one = self.told("The gate is green.", person=False)["id"]
        self.assertEqual(self.refused("chat", "acme", one),
                         f"{one} is unread: nobody has checked it. `--unread` takes it along and "
                         "marks it")

    def test_it_takes_forty_at_the_most(self):
        one = self.told("The gate is green.")["id"]
        self.says("chat", "acme", *[one] * 40)
        self.assertEqual(self.refused("chat", "acme", *[one] * 41),
                         "a text for a chat takes 40 statements at the most")


class WhatOthersWrote(Case):
    """An agent writes most of the statements, and quotes what somebody else said or wrote."""

    HOSTILE = "It \x1b[31mis\x07 so."
    SHOWN = "It \\x1b[31mis\\x07 so."

    def setUp(self):
        super().setUp()
        self.one = self.ruled(f"No delivery {self.HOSTILE}\x9b\nRule", title="A\x1b[2J title",
                              quote=f"No delivery {self.HOSTILE}", text=self.HOSTILE,
                              whose="Ada\x1b]0;x\x07")

    def every(self, **more) -> list[str]:
        return [self.says(*words, **more) for words in (
            ("list", "acme"), ("search", "acme", "so"), ("show", "acme", self.one["id"]),
            ("chat", "acme", "--unread", self.one["id"]))]

    def test_nothing_in_it_drives_the_terminal(self):
        self.written("fact", "It is so\x1b[2J", text="Yes.")
        self.changed("correct", self.one, {"whose": "Bryn\x07"})
        printed = self.every()
        for text in printed:
            self.assertIn(self.SHOWN, text)
            self.assertEqual([sign for sign in text if sign < " " and sign != "\n"], [])
        self.assertIn("It is so\\x1b[2J\n", printed[1])
        self.assertIn("Whose: Ada\\x1b]0;x\\x07.\n", printed[2])
        self.assertIn('From the document "A\\x1b[2J title"', printed[2])

    def test_a_terminal_that_lacks_a_character_gets_it_as_an_escape(self):
        self.changed("correct", self.one, {"text": "The key \U0001f511 is so."})
        # On Windows only an encoding that somebody has named is kept for what is no console.
        with mock.patch.dict(os.environ, {"PYTHONIOENCODING": "cp1252"}):
            printed = self.every(encoding="cp1252")
        for text in printed:
            self.assertIn("The key \\U0001f511 is so.", text)


if __name__ == "__main__":
    unittest.main()
