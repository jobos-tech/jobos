"""The commands of `jobos server statement` that write a statement down or change one, run as a
person runs them: what they print, what they leave in the records, and what they refuse."""

import contextlib
import re
import sqlite3
import time
import unittest
from unittest import mock

from jobos.hermes_plugin import clock as plugin_clock
from jobos.server import clock, statements
from jobos.server.statements import Statements, wording_of
from tests import test_statements_commands
from tests.statements_case import CREW, P, PILOT, SAID, SIGNS, T0
from tests.test_statements_commands import DAY, FRIDAYS, HOUR, RULES, SOUND

QUOTE = "no delivery is taken after four on Fridays"


class Case(test_statements_commands.Case):
    def setUp(self):
        super().setUp()
        # A time within a meeting is read by the clock of the agent's tools.
        self.enterContext(mock.patch.object(
            plugin_clock, "_own", lambda: lambda seconds: 0))

    def add(self, *words: str) -> dict:
        """The statement that `jobos server statement add acme` writes, which prints its
        identifier."""
        said = self.says("add", "acme", *words)
        self.assertRegex(said, r"\As_[0-9a-f]{12}\n\Z")
        return self.store.statements.one("acme", said[:-1])

    def lines(self) -> list[tuple[str, str, str]]:
        """The record of changes, the oldest line first: by which way, what, and of which name."""
        return [(line["way"], line["what"], line["name"])
                for line in reversed(self.store.changes.listed("acme"))]

    def everything(self) -> list:
        """What the records hold of the statements and of what was changed."""
        return [self.rows(table) for table in ("statements", "statement_changes",
                                               "statement_readings", "changes")]


class AsTheDesignShowsIt(Case):
    """The commands of the design that write, one after another on the morning after the
    meeting."""

    def test_the_session(self):
        self.store.job_settings.change("acme", {"read_meetings": True}, "command")
        self.now = T0 + 8 * HOUR + 17 * 60
        meeting = self.met(SOUND, said=(
            SAID[0], (701, 4.5, "me", "so we start the pilot on the twenty third with the two "
                                      "northern yards"),
            *SAID[2:], (1085, 3, "them", "Who signs for those?")))["id"]
        pilot, signs, crew = (one["id"] for one in self.stated(
            self.store.meeting("acme", meeting), PILOT,
            {**SIGNS, "quote": "Who signs for those", "whose": "Ada"},
            {**CREW, "text": "Send Ada the crew list by Friday."}, writer="pass"))
        self.now = T0 + 22 * HOUR
        self.assertEqual(self.says("correct", "acme", crew,
                                   "Send Ada the crew list by Friday noon."),
                         f"Corrected {crew}. The earlier wording is kept with it.\n")
        self.assertEqual(self.says("accept", "acme", "--meeting", meeting), f"""\
Accepted 2 statements:
{signs}  question    2026-03-14 10:33  Ada  Who signs for parts that arrive early?
{pilot}  decision    2026-03-14 10:26       The pilot starts on 23 March in two yards.
""")
        added = self.says("add", "acme", "--kind", "constraint", "--day", "2026-03-12", FRIDAYS)
        self.assertRegex(added, r"\As_[0-9a-f]{12}\n\Z")
        self.assertEqual(
            self.refused("add", "acme", "--kind", "decision", "--meeting", meeting, "--quote",
                         "we start the pilot on the twenty fourth", "The pilot starts on 24 "
                                                                    "March."),
            f'this quote does not stand in the meeting {meeting}, whose transcript has "so we '
            'start the pilot on the twenty third with the two northern yards" at 10:26:41. Quote '
            "the words as the transcript has them, without leaving any out")
        self.assertEqual(self.says("withdraw", "acme", signs), (
            f"Withdrew {signs}: Who signs for parts that arrive early? The agent does not find it "
            f"any more, and `jobos server statement restore acme {signs}` brings it back.\n"))
        self.assertEqual(self.says("restore", "acme", signs),
                         f"Brought back {signs}: Who signs for parts that arrive early?\n")
        self.assertEqual(
            self.says("remove", "acme", signs),
            f"Removed {signs} of acme for good: Who signs for parts that arrive early?\n")
        self.assertEqual({one["id"] for one in self.store.statements.every("acme", True)},
                         {pilot, crew, added[:-1]})
        self.assertEqual(self.lines()[1:], [
            ("command", "statement_corrected", crew), ("command", "statements_accepted", "2"),
            ("command", "statement_withdrawn", signs), ("command", "statement_restored", signs)],
            "neither what was added nor what was removed leaves a line")


class Adding(Case):
    def test_what_the_person_writes_is_accepted_and_from_today_where_no_day_is_named(self):
        self.store.job_settings.change("acme", {"zone": "Etc/GMT-12"}, "command")
        self.now = T0 + 4 * HOUR        # two in the morning of the 15th on that clock
        one = self.add("--kind", "fact", "  The gate\n is green. ")
        self.assertEqual(
            (one["writer"], one["standing"], one["accepted"], one["recorded"], one["source"],
             one["day"], one["kind"], one["text"], one["whose"], one["quote"]),
            ("person", "accepted", self.now, self.now, "day", "2026-03-15", "fact",
             "The gate is green.", "", None))
        other = self.add("--day", "2026-01-02", "It is blue.", "--whose", "Ada", "--kind",
                         "decision")
        self.assertEqual((other["day"], other["kind"], other["whose"], other["at"]),
                         ("2026-01-02", "decision", "Ada", 1767312000 - 12 * HOUR))

    def test_one_from_a_meeting_rests_on_the_words_that_its_transcript_has_now(self):
        meeting = self.met(SOUND)
        one = self.add("--kind", "decision", "--meeting", meeting["id"], "--quote",
                       PILOT["quote"], PILOT["text"])
        self.assertEqual((one["writer"], one["standing"], one["meeting"], one["at"], one["quote"]),
                         ("person", "accepted", meeting["id"], T0 + 701,
                          "So we start the pilot on the twenty-third"))
        self.assertEqual(self.rows("statement_readings"), [], "nobody has read it whole")
        self.transcript(meeting["id"], SAID[2:])
        self.assertIn("this quote does not stand in the meeting", self.refused(
            "add", "acme", "--kind", "decision", "--meeting", meeting["id"], "--quote",
            PILOT["quote"], "Another text."))

    def test_one_can_be_from_a_transcript_that_an_earlier_jobos_made_as_a_whole(self):
        """The records have no word of such a meeting, so the command reads the file."""
        meeting = self.met(SOUND)
        self.made_whole(meeting)
        one = self.add("--kind", "decision", "--meeting", meeting["id"], "--quote", PILOT["quote"],
                       PILOT["text"])
        self.assertEqual((one["meeting"], one["source_now"]), (meeting["id"], "same"))

    def test_a_meeting_without_a_transcript_is_told_apart_from_one_without_the_words(self):
        meeting = self.met(SOUND)
        words = ("add", "acme", "--kind", "decision", "--meeting", meeting["id"], "--quote",
                 PILOT["quote"], PILOT["text"])
        self.store.mark_meeting("acme", meeting["id"], "failed", "the recognizer ended")
        self.assertEqual(self.refused(*words),
                         f"the meeting {meeting['id']} has no transcript now, so its words cannot "
                         "be quoted: the recognizer ended")
        self.assertEqual(self.rows(), [])

    def test_a_time_as_the_transcript_shows_it_says_which_place_is_meant(self):
        """Its lines begin with the time and the side."""
        words = "We begin at eight."
        meeting = self.met(SOUND, said=(
            (100, 2, "me", words), (100, 2, "them", words), (900, 2, "me", words),
            (960.5, 2, "them", words)))
        for zone, hour in ((None, 10), ("Etc/GMT+12", 22), ("Etc/GMT-14", 0)):
            self.store.job_settings.change("acme", {"zone": zone}, "command")
            for at, second, side in ((None, 100, "me"), (f"{hour:02}:16:40", 100, "me"),
                                     (f"{hour:02}:16:40  them", 100, "them"),
                                     (f"{hour:02}:31:00", 960.5, "them"),
                                     (f"{hour:02}:29", 900, "me"),
                                     (f"{hour:02}:31:00 me", 900, "me")):
                with self.subTest(zone=zone, at=at):
                    one = self.add("--kind", "fact", "--meeting", meeting["id"], "--quote",
                                   "we begin at eight", f"{zone} {at}",
                                   *([] if at is None else ["--at", at]))
                    self.assertEqual((one["at"], one["side"]), (T0 + second, side))

    def test_a_time_that_comes_twice_in_a_meeting_is_named_with_its_offset(self):
        """As the transcript has it. Here the clock is put back by ten minutes at 10:30."""
        words = "We begin at eight."
        meeting = self.met(SOUND, said=((600, 2, "me", words), (1200, 2, "me", words)))["id"]
        words = ("--kind", "fact", "--meeting", meeting, "--quote", "we begin at eight", "--at")

        def offset(seconds: float) -> int:
            return 600 if seconds < T0 + 900 else 0

        with mock.patch.object(plugin_clock, "_own", lambda: offset), \
                mock.patch.object(clock, "_own", offset):
            self.assertEqual(
                self.refused("add", "acme", *words, "10:35:00", "It is so."),
                "10:35:00 comes twice on 2026-03-14 by this computer's clock: write "
                "10:35:00+00:10 for the first or 10:35:00+00:00 for the second")
            for at, second in (("10:35:00 +00:10", 600), ("10:35:00 +00:00 me", 1200),
                               ("10:35:00+00:00", 1200)):
                with self.subTest(at=at):
                    self.assertEqual(self.add(*words, at, f"At {at}.")["at"], T0 + second)

    def test_a_line_that_begins_behind_the_end_of_the_meeting_is_named_like_every_other(self):
        """The last recording can have some seconds more of sound than its period, and a transcript
        that was made as a whole runs late."""
        def written(moment: float) -> str:
            return time.strftime("%H:%M:%S", time.gmtime(moment))

        meeting = self.met(SOUND)
        end, seconds = meeting["end"], meeting["end"] - meeting["start"]
        words = ("--kind", "fact", "--meeting", meeting["id"], "--quote", "we begin at eight")
        said = [(second, 2, "me", "We begin at eight.") for second in (100, seconds + 6.5)]
        for made in ("by its recordings", "as a whole"):
            with self.subTest(made=made):
                if made == "as a whole":
                    self.made_whole(meeting, said)
                else:
                    last = self.recordings(meeting)[-1]
                    self.transcript(meeting["id"], said)
                    self.hear(last, [(second - last["start"] + meeting["start"], *more)
                                     for second, *more in said[1:]], P + 9)
                first = self.add(*words, f"First, {made}.")
                late = self.add(*words, "--at", written(end + 6), f"Late, {made}.")
                self.assertEqual((first["until"], late["until"], late["meeting"]),
                                 (T0 + 102, end + 8.5, meeting["id"]))
                self.assertEqual(
                    self.refused("add", "acme", *words, "--at", written(end + 7), "Later."),
                    f"{written(end + 7)} is not between 2026-03-14T{written(T0)} and 2026-03-14T"
                    f"{written(end + 6)} by this computer's clock")

    def test_a_time_between_the_last_line_and_the_end_means_the_nearest_place(self):
        meeting = self.met(SOUND)["id"]
        one = self.add("--kind", "decision", "--meeting", meeting, "--quote", PILOT["quote"],
                       PILOT["text"], "--at", "10:39:59")
        self.assertEqual((one["meeting"], one["at"]), (meeting, T0 + 701))

    def test_a_time_that_is_none_of_the_meeting_is_refused(self):
        meeting = self.met(SOUND)["id"]
        words = ("add", "acme", "--kind", "decision", "--meeting", meeting, "--quote",
                 PILOT["quote"], PILOT["text"], "--at")
        self.assertRegex(self.refused(*words, "09:26:41"),
                         "^09:26:41 is not between 2026-03-14T10:15:00 and 2026-03-14T.* by this "
                         "computer's clock$")
        for at in ("", "me", "10:26:41 you", "half past ten"):
            with self.subTest(at=at):
                self.assertIn(" is not a time like 10:26:41", self.refused(*words, at))
        self.assertEqual(self.refused("add", "acme", "--kind", "fact", "It is so.", "--at",
                                      "10:26:41"),
                         "--at says which place of a meeting is meant, so it goes with --meeting")

    def test_one_from_a_document_holds_from_its_day_or_from_when_the_document_was_added(self):
        note = self.written("document", "Rules of the yard", text=RULES)["id"]
        words = ("--kind", "constraint", "--document", note, "--quote", QUOTE)
        self.now += DAY
        one = self.add(*words, FRIDAYS)
        self.assertEqual((one["source"], one["document"], one["day"], one["at"], one["quote"]),
                         ("document", note, None, self.now - DAY,
                          "No delivery is taken after four on Fridays"))
        dated = self.add(*words, "--day", "2026-01-02", FRIDAYS)
        self.assertEqual((dated["day"], dated["at"]), ("2026-01-02", 1767312000))
        self.assertIn(f"in the document {note}, which has", self.refused(
            "add", "acme", *words[:-1], "no delivery is taken after five", FRIDAYS))

    def test_one_that_an_agent_has_written_before_is_accepted_by_it(self):
        """The person says it as well. It stays the one that the agent wrote."""
        words = ("add", "acme", "--kind", "constraint", "--day", "2026-03-12", FRIDAYS)
        one = self.told(FRIDAYS, "constraint", person=False)
        self.now += 60
        self.assertEqual(self.says(*words),
                         f"{one['id']} is there already, and is accepted now.\n")
        self.assertEqual(self.store.statements.every("acme"), [
            {**one, "standing": "accepted", "accepted": self.now, "changed": self.now}])
        self.assertEqual(self.lines(), [("command", "statement_accepted", one["id"])])
        held = self.everything()
        self.now += 60
        self.assertEqual(self.says(*words), f"{one['id']} is there already.\n")
        self.assertEqual(self.everything(), held)

    def test_one_that_was_withdrawn_stays_so_and_is_named_with_what_brings_it_back(self):
        for kind, person in (("constraint", True), ("fact", False)):
            one = self.told(FRIDAYS, kind, person=person)["id"]
            self.store.statements.withdraw("acme", one, "page")
            held = self.everything()
            self.now += 60
            with self.subTest(person=person):
                self.assertEqual(
                    self.says("add", "acme", "--kind", kind, "--day", "2026-03-12", FRIDAYS),
                    f"{one} is there already, and withdrawn. `jobos server statement restore acme "
                    f"{one}` brings it back.\n")
                self.assertEqual(self.everything(), held)

    def test_what_breaks_a_rule_is_refused_with_its_sentence(self):
        meeting = self.met(SOUND)["id"]
        fact = self.written("fact", "Gates")["id"]
        document = self.written("document", "Rules of the yard", text=RULES)["id"]
        for words, sentence in (
                (("--day", "2026-02-30", "It is so."),
                 "day is a date that exists, written YYYY-MM-DD"),
                (("--day", "", "It is so."), "day is a date that exists, written YYYY-MM-DD"),
                ((" ",), "the text is empty"), (("x" * 501,), "the text has 501 characters and "
                                                              "may have 500"),
                (("It is so.", "--whose", "x" * 81), "whose has 81 characters and may have 80"),
                (("It is so.", "--quote", "it is so"),
                 "a statement for a day has no quote: there is nothing to hold it against"),
                (("It is so.", "--meeting", meeting),
                 "a statement from a meeting or a document needs its quote"),
                (("It is so.", "--meeting", meeting, "--quote", "it is"),
                 "a quote has three words at least"),
                (("It is so.", "--meeting", meeting, "--quote", PILOT["quote"], "--day",
                  "2026-03-12"), "only a statement from a document has a day of its own"),
                (("It is so.", "--meeting", "20260101T0000-none", "--quote", "it is so"),
                 "the job acme has no meeting 20260101T0000-none"),
                (("It is so.", "--document", "n_000000000000", "--quote", "it is so"),
                 "the job acme has no note n_000000000000"),
                (("It is so.", "--document", fact, "--quote", "it is so"),
                 f"the note {fact} is of the kind fact and not of the kind document")):
            with self.subTest(sentence=sentence):
                self.assertEqual(self.refused("add", "acme", "--kind", "fact", *words), sentence)
        self.assertEqual(self.refused("add", "nowhere", "--kind", "fact", "It is so."),
                         'there is no job called nowhere. Your job is acme ("Acme Ltd").')
        for words in (("acme", "It is so."), ("acme", "--kind", "fact"),
                      ("acme", "--kind", "note", "It is so."),
                      ("acme", "--kind", "fact", "It is so.", "--meeting", meeting, "--document",
                       document)):
            with self.subTest(words=words):
                self.assertEqual(self.command("add", *words)[0], 2)
        self.assertEqual(self.rows(), [])


class Accepting(Case):
    def accepted(self, *words: str) -> list[str]:
        """The identifiers of the statements that a command accepts and prints, in their order."""
        first, *lines = self.says("accept", "acme", *words).splitlines()
        self.assertEqual(first, "Accepted 1 statement:" if len(lines) == 1 else
                         f"Accepted {len(lines)} statements:")
        return [line[:14] for line in lines]

    def unread(self) -> set[str]:
        return {one["id"] for one in self.store.statements.every("acme")
                if one["standing"] == "unread"}

    def test_single_ones_are_accepted_and_what_was_accepted_before_is_not_named(self):
        ones = [self.told(f"The gate {number} is green.", person=False)["id"]
                for number in range(4)]
        self.now += 60
        [listed] = self.accepted(ones[1])
        self.assertEqual(listed, ones[1])
        self.assertEqual(self.store.statements.one("acme", ones[1])["accepted"], self.now)
        self.assertEqual(set(self.accepted(ones[0], ones[1], ones[0], ones[2])),
                         {ones[0], ones[2]})
        self.assertEqual(self.unread(), {ones[3]})
        held = self.everything()
        self.assertEqual(self.says("accept", "acme", *ones[:3]), "There is nothing unread there.\n")
        self.assertEqual(self.everything(), held)
        self.assertEqual(self.lines(), [("command", "statement_accepted", ones[1]),
                                        ("command", "statements_accepted", "2")])

    def test_an_identifier_that_the_job_does_not_have_accepts_nothing(self):
        one = self.told("The gate is green.", person=False)["id"]
        self.assertEqual(self.refused("accept", "acme", one, "s_000000000000"),
                         "the job acme has no statement s_000000000000")
        self.assertEqual(self.unread(), {one})

    def test_a_source_and_a_day_accept_what_is_unread_of_them_and_nothing_else(self):
        meeting, later = self.met(SOUND), self.met(SOUND + 24 * HOUR)
        spoken = {one["id"] for one in self.stated(meeting, PILOT, SIGNS, CREW)}
        others = {one["id"] for one in self.stated(later, PILOT, SIGNS)}
        rules, dated = self.ruled(), self.ruled(day="2026-03-12", words=RULES + " So it is.")
        told = self.told("The gate is green.", person=False)["id"]
        gone = self.told("The gate is blue.", person=False)
        self.changed("withdraw", gone)
        for words, ones in ((("--meeting", meeting["id"]), spoken),
                            (("--document", rules["document"]), {rules["id"]}),
                            (("--day", "2026-03-12"), {dated["id"], told}),
                            (("--day", "2026-03-15"), others)):
            with self.subTest(words=words):
                before = self.unread()
                self.assertEqual(set(self.accepted(*words)), ones)
                self.assertEqual(self.unread(), before - ones)
                self.assertEqual(self.says("accept", "acme", *words),
                                 "There is nothing unread there.\n")
        self.assertEqual(self.store.statements.one("acme", gone["id"])["accepted"], None)

    def test_a_day_is_that_of_the_job(self):
        [pilot] = self.stated(self.met(SOUND), PILOT)
        self.store.job_settings.change("acme", {"zone": "Etc/GMT+12"}, "command")
        self.assertEqual(self.says("accept", "acme", "--day", "2026-03-14"),
                         "There is nothing unread there.\n")
        self.assertEqual(self.says("accept", "acme", "--day", "2026-03-13").splitlines(), [
            "Accepted 1 statement:",
            f"{pilot['id']}  decision    2026-03-13 22:26       {PILOT['text']}",
            "Times are acme's clock, Etc/GMT+12."])

    def test_accepting_a_source_or_a_day_leaves_what_came_meanwhile_unread(self):
        """The command looks up what is unread and accepts just that. In between an agent can write
        another one."""
        meeting = self.met(SOUND)
        note = self.written("document", "Rules of the yard", text=RULES)["id"]
        accept = Statements.accept
        for words, source, quote in (
                (("--meeting", meeting["id"]), {"meeting": meeting["id"],
                                                "wording": self.its_wording(meeting)},
                 PILOT["quote"]),
                (("--document", note), {"document": note, "wording": wording_of(RULES)}, QUOTE),
                (("--day", "2026-03-12"), {"day": "2026-03-12"}, None)):
            def written(text: str) -> str:
                [answer] = self.write(writer="chat", **source, statements=[
                    {"kind": "fact", "text": text, "quote": quote}])
                return answer["written"]["id"]

            def meanwhile(*given):
                late.append(written("It came meanwhile."))
                return accept(*given)

            with self.subTest(words=words):
                before, late = written("It was there."), []
                with mock.patch.object(Statements, "accept", meanwhile):
                    self.assertEqual(self.accepted(*words), [before])
                self.assertEqual(self.unread(), set(late))
                self.assertEqual(self.accepted(*words), late)

    def test_one_way_to_name_them_is_asked_for(self):
        one = self.told("The gate is green.", person=False)["id"]
        for words in ((), (one, "--day", "2026-03-12"),
                      ("--day", "2026-03-12", "--document", "n_000000000000")):
            with self.subTest(words=words):
                self.assertEqual(self.refused("accept", "acme", *words),
                                 "name what is accepted in one way: by its identifiers, or with "
                                 "--meeting, --document or --day")
        self.assertEqual(self.refused("accept", "acme", "--day", "2026-02-30"),
                         "--day is a date that exists, written YYYY-MM-DD")
        self.assertEqual(self.refused("accept", "acme", "--meeting", "20260101T0000-none"),
                         "the job acme has no meeting 20260101T0000-none")
        self.assertEqual(self.unread(), {one})


class OneAfterAnother(Case):
    def setUp(self):
        super().setUp()
        [self.crew] = self.stated(self.met(SOUND), CREW)
        self.id = self.crew["id"]
        self.now += 60

    def one(self) -> dict:
        return self.store.statements.one("acme", self.id)

    def test_a_correction_takes_its_words_in_any_order_and_leaves_the_others(self):
        corrected = f"Corrected {self.id}. The earlier wording is kept with it.\n"
        for words, kind, whose, text in (
                (("--kind", "commitment"), "commitment", "me", CREW["text"]),
                (("--whose", "Bryn", "Send it."), "commitment", "Bryn", "Send it."),
                (("Send it now.", "--kind", "action"), "action", "Bryn", "Send it now."),
                (("--whose", ""), "action", "", "Send it now.")):
            with self.subTest(words=words):
                self.assertEqual(self.says("correct", "acme", self.id, *words), corrected)
                one = self.one()
                self.assertEqual((one["kind"], one["whose"], one["text"], one["standing"]),
                                 (kind, whose, text, "accepted"))
        self.assertEqual({line for line in self.lines()},
                         {("command", "statement_corrected", self.id)})

    def test_a_correction_that_changes_nothing_says_so_and_accepts_it(self):
        words = ("correct", "acme", self.id, "--whose", "me", CREW["text"])
        self.assertEqual(self.says(*words), f"{self.id} says this already. It is accepted now.\n")
        self.assertEqual((self.one()["standing"], self.one()["changes"]), ("accepted", []))
        held = self.everything()
        self.assertEqual(self.says(*words),
                         f"{self.id} says this already, so nothing was changed.\n")
        self.assertEqual(self.everything(), held)

    def test_what_is_no_correction_is_refused(self):
        self.assertEqual(self.refused("correct", "acme", self.id),
                         "there is nothing to correct: give a text, a kind or whose it is")
        self.assertEqual(self.refused("correct", "acme", self.id, " "), "the text is empty")
        for words in (("--kind", "note"), ("One.", "Two."), ("--quote", "it is so")):
            with self.subTest(words=words):
                status, out, err = self.command("correct", "acme", self.id, *words)
                self.assertEqual((status, out, err[:6]), (2, "", "usage:"))
        self.assertEqual(self.one(), {**self.crew, "changes": []})

    def test_what_is_as_it_is_to_be_is_not_changed_and_says_so(self):
        self.assertEqual(self.says("restore", "acme", self.id),
                         f"{self.id} is not withdrawn, so nothing was changed.\n")
        self.says("withdraw", "acme", self.id)
        held = self.everything()
        self.assertEqual(self.says("withdraw", "acme", self.id),
                         f"{self.id} is withdrawn already, so nothing was changed.\n")
        self.assertEqual(self.everything(), held)

    def test_a_text_without_an_end_is_not_run_together_with_what_is_said_behind_it(self):
        for text, shown in (("Gate code 4711", "Gate code 4711."), ("Really?!", "Really?!"),
                            ("He said \u201cno.\u201d", "He said \u201cno.\u201d")):
            self.changed("correct", self.crew, {"text": text})
            with self.subTest(text=text):
                self.assertIn(f"Withdrew {self.id}: {shown} The agent does not",
                              self.says("withdraw", "acme", self.id))
                self.assertEqual(self.says("restore", "acme", self.id),
                                 f"Brought back {self.id}: {text}\n")

    def test_a_removal_takes_the_statement_with_what_it_said_before(self):
        self.says("correct", "acme", self.id, "Send it.")
        self.assertEqual(self.says("remove", "acme", self.id),
                         f"Removed {self.id} of acme for good: Send it.\n")
        self.assertEqual(self.everything()[:2], [[], []])
        self.assertEqual(self.refused("remove", "acme", self.id),
                         f"the job acme has no statement {self.id}")

    def test_a_removal_whose_words_can_still_be_read_says_so(self):
        """Another program reads the records, so SQLite keeps the log in which they stand."""
        with contextlib.closing(sqlite3.connect(self.store.path, isolation_level=None)) as other:
            other.execute("BEGIN")
            other.execute("SELECT * FROM statements").fetchall()
            with mock.patch.object(statements, "SETTLE_SECONDS", 0):
                said = self.says("remove", "acme", self.id)
        self.assertEqual(said, f"Removed {self.id} of acme for good: {CREW['text']}\n"
                               "What it said can still be read in the files of the records, "
                               "because another program had them open. JobOS tries again at the "
                               "next deletion and when the server next starts.\n")

    def test_each_refuses_one_that_the_job_does_not_have(self):
        self.store.add_job("globex")
        for action in ("correct", "withdraw", "restore", "remove"):
            words = ("It is so.",) if action == "correct" else ()
            self.assertEqual(self.refused(action, "globex", self.id, *words),
                             f"the job globex has no statement {self.id}")
        self.assertEqual(self.one(), {**self.crew, "changes": []})

    def test_nothing_in_a_text_drives_the_terminal(self):
        hostile, shown = "It \x1b[31mis\x07 so.", "It \\x1b[31mis\\x07 so."
        self.changed("correct", self.crew, {"text": hostile})
        [unread] = self.stated(self.met(SOUND + 24 * HOUR), {**CREW, "text": hostile})
        for words in (("accept", "acme", unread["id"]), ("withdraw", "acme", self.id),
                      ("restore", "acme", self.id), ("remove", "acme", self.id)):
            with self.subTest(words=words[0]):
                said = self.says(*words)
                self.assertIn(shown, said)
                self.assertIsNone(re.search("[\0-\x09\x0b-\x1f]", said))


if __name__ == "__main__":
    unittest.main()
