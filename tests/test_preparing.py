"""Having the agent prepare a meeting (`jobos.server.preparing`): what it is asked, what of its
answer is kept, and what the person is told where nothing is. The agent is the stand-in of
`tests/test_bot_records.py`. What `fitting` finds without an agent is here too."""

import json
import unittest
from types import SimpleNamespace
from unittest import mock

from jobos.hermes_plugin import schemas
from jobos.server import asking, preparing
from jobos.server.preparing import SIZES
from tests import rests_case
from tests.care_records_case import P
from tests.rests_case import T0
from tests.test_bot_records import Agent

BEGINS = T0 + 7 * 3600
"""The meeting that is prepared: 17:15 on Saturday, 14 March 2026."""

SAID = "returns are counted apart from Monday on"
"""Words of the meeting that `Case.held` makes, at 10:34."""


def entry(quote: str = SAID, **more) -> dict:
    return {"text": "The returns are counted apart from Monday on.", "from": "meeting",
            "quote": quote, **more}


def answer(**parts) -> str:
    return json.dumps(parts)


class Case(rests_case.Case):
    def setUp(self):
        super().setUp()
        self.agent, self.sent = Agent(), []
        self.preparing = preparing.Preparing(self.store, self.agent,
                                             SimpleNamespace(ask=self.sent.append))
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.met = self.held()

    def entry(self, *given, **more) -> dict:
        return entry(*given, **{"id": self.met["id"], **more})

    def prepares(self, *answers, title: str = "Shelves", start: float | None = BEGINS,
                 about: str = "", size: str = "standard") -> preparing.Came:
        self.agent.answers = list(answers)
        return self.preparing.prepare("acme", title, start, about, size)

    def text(self, *answers, **more) -> str:
        came = self.prepares(*answers, **more)
        self.assertEqual(came.sentence, "")
        return came.kept["text"]

    def questions(self) -> list[str]:
        return [text for _, text, _, _ in self.agent.asked]

    def wrong(self, *parts: str, **given) -> None:
        """That an answer is asked for again, with these words on what is wrong with it."""
        self.agent.asked.clear()
        came = self.prepares(given["said"] if "said" in given else answer(**given),
                             answer(say=[self.entry()]))
        self.assertIsNotNone(came.kept)
        [_, again] = self.questions()
        for part in parts:
            self.assertIn(part, again)


class HowMuch(unittest.TestCase):
    def test_the_size_that_fits_the_time_that_is_left(self):
        for minutes, name in ((0, None), (1.99, None), (2, "essentials"), (4.99, "essentials"),
                              (5, "catch-up"), (9.99, "catch-up"), (10, "standard"),
                              (29.99, "standard"), (30, "full"), (2880, "full")):
            with self.subTest(minutes=minutes):
                self.assertEqual(preparing.fits(minutes * 60), name)

    def test_the_agent_is_done_before_the_meeting_that_a_size_fits(self):
        for name, size in SIZES.items():
            self.assertLessEqual(size.seconds, size.minutes * 60, name)

    def test_a_larger_one_has_more_of_everything(self):
        sizes = [(size.minutes, size.seconds, size.points, size.questions)
                 for size in SIZES.values()]
        for smaller, larger in zip(sizes, sizes[1:]):
            self.assertTrue(all(one < other for one, other in zip(smaller, larger)))


class TheQuestion(Case):
    def test_it_says_which_meeting_what_it_is_about_and_how_much(self):
        self.prepares(answer(say=[self.entry()]), title='The "north"\nshelves',
                      about="Whether Ada  can start", size="catch-up")
        [asked] = self.questions()
        for part in ("It is Saturday 2026-03-14 at ",
                     "The meeting: \"The 'north' shelves\", which begins Saturday 2026-03-14 at "
                     "17:15.\nWhat the person says it is about: \"Whether Ada can start\"\n\nLook "
                     "into the record first, with eight calls of tools at the most:",
                     "the most important first, 4 at the most",
                     "likely to ask, 3 at the most",
                     '{"say": [{"text": "", "from": "", "id": "", "quote": ""}],'):
            self.assertIn(part, asked)
        self.assertNotIn("{{", asked)

    def test_what_is_not_known_is_not_said(self):
        self.prepares(answer(say=[self.entry()]), start=None)
        [asked] = self.questions()
        self.assertIn('The meeting: "Shelves".\n\nLook into the record', asked)

    def test_what_was_corrected_goes_along(self):
        note = self.prepares(answer(say=[self.entry()])).kept["note"]
        self.store.preparations.correct("acme", note, 'Ada is "away".')
        text = self.text(answer(say=[self.entry()]))
        self.assertIn("It holds, whatever the record says:\n- Ada is 'away'.\n\nLook",
                      self.questions()[-1])
        self.assertTrue(text.endswith('\n\n## What you corrected\n- Ada is "away".'), text)

    def test_what_a_record_has_a_task_or_a_decision_for_is_not_open(self):
        """The person would hear that nobody sends the papers which they are to send themselves."""
        self.assertIn("Nothing is open for which a record has a task or a decision: look under "
                      "`## To do` of every record before you call something open, and where it is "
                      "the person's own task, name it as that.", preparing.QUESTION)
        self.assertIn("`## To do`", schemas.REMEMBER["parameters"]["properties"]["text"][
            "description"])

    def test_the_tools_that_it_names_take_what_it_names(self):
        takes = {one["name"]: one["parameters"]["properties"]
                 for one in vars(schemas).values() if isinstance(one, dict) and "name" in one}
        self.assertIn("Where one says with which `skip` its list goes on, what is older comes with "
                      "that: ask for it where you have calls left.", preparing.QUESTION)
        for tool, key in (("jobos_recall", "days"), ("jobos_recall", "words"),
                          ("jobos_recall", "skip"),
                          ("jobos_meetings", "days"), ("jobos_transcript", "meeting")):
            self.assertIn(f"`{tool}`", preparing.QUESTION)
            self.assertIn(key, takes[tool])
        for kind in ("commitment", "question", "action", "decision", "preparation"):
            self.assertIn(f"`{kind}`", preparing.QUESTION)
            self.assertIn(kind, takes["jobos_recall"]["kind"]["enum"])


class WhatIsKept(Case):
    def test_each_entry_with_the_place_on_which_it_rests(self):
        statement = self.statement(self.met)
        note = self.note("The north shelves were counted twice.", "The count")
        at = self.screen("Shelf 14 is empty again")
        self.assertEqual(self.text(answer(
            say=[self.entry(), entry("were counted twice", **{"from": "note", "id": note})],
            asked=[{"question": "Since when?", "answer": "From Monday on.", "from": "statement",
                    "id": statement, "quote": SAID}],
            open=[entry("Shelf 14 is empty", text="Shelf 14.", **{"from": "screen", "at": at})]),
            about="The returns"), "\n".join((
                "It is about: The returns",
                "",
                "## Say",
                "- The returns are counted apart from Monday on.",
                "  (a meeting, Saturday 2026-03-14 at 10:34, said by the others: "
                "\"returns are counted apart from Monday on\")",
                "- The returns are counted apart from Monday on.",
                "  (note \"The count\": \"were counted twice\")",
                "",
                "## You may be asked",
                "- Since when?",
                "  You can say: From Monday on.",
                "  (a statement that nobody has checked, Saturday 2026-03-14 at 10:34, said by the "
                "others: \"returns are counted apart from Monday on\")",
                "",
                "## Open",
                "- Shelf 14.",
                "  (your screen, Saturday 2026-03-14 at 12:15: \"Shelf 14 is empty\")")))
        self.assertEqual(self.store.notes.listed("acme", kind="preparation")[0][0]["title"],
                         "Shelves, 2026-03-14 17:15")
        self.store.statements.accept("acme", [statement], "command")
        self.assertIn("(a statement, Saturday", self.text(answer(say=[
            entry(**{"from": "statement", "id": statement})])))
        self.store.notes.remove("acme", note)       # the first one quoted it, and this one does not
        self.assertEqual(len(self.store.preparations.every("acme")), 1)
        self.store.statements.remove("acme", statement)
        self.assertEqual(self.store.preparations.every("acme"), [])

    def test_no_more_than_was_asked_for(self):
        """Also where one that is too many is wrong."""
        text = self.text(answer(say=[*[self.entry()] * 3, self.entry("never said by anybody")],
                                asked=[{**self.entry(), "question": "A?", "answer": "B."}] * 3),
                         size="essentials")
        self.assertEqual((text.count("- The returns"), text.count("- A?")), (3, 2))

    def test_whatever_stands_around_the_json(self):
        said = answer(open=[self.entry()])
        for given in (f"```json\n{said}\n```", f"Here it is:\n\n{said}\nGood luck!"):
            self.assertTrue(self.text(given).startswith("## Open\n- The returns"))

    def test_each_text_is_one_line_of_a_length(self):
        text = self.text(answer(say=[self.entry(text="## So\n\n- it " + "goes on " * 80)]))
        line = text.split("\n")[1]
        self.assertTrue(line.startswith("- ## So - it goes on goes on "), line)
        self.assertEqual(len(line), 402)

    def test_a_long_quote_is_cut(self):
        note = self.note("counted " * 60)
        text = self.text(answer(say=[entry("counted " * 40, **{"from": "note", "id": note})]))
        self.assertIn('"' + ("counted " * 25).strip() + ' ...")', text)

    def test_what_is_secret_is_left_out(self):
        key = "xoxb-" + "1234567890-" * 2 + "abcdefghijklmnop"
        text = self.text(answer(say=[self.entry(text=f"The key is {key} now.")]),
                         about=f"The key {key}")
        self.assertNotIn(key, text)
        self.assertIn("- The key is ", text)
        self.assertNotIn(key, self.store.preparations.every("acme")[0]["text"])

    def test_nor_does_the_title_of_a_note_tell_it(self):
        note = self.note("The count is over.", "Yard door, password: Kiln-4417-Bark")
        text = self.text(answer(say=[self.entry("The count is over", **{"from": "note",
                                                                        "id": note})]))
        self.assertIn('  (note "Yard door, password: [password left out]": "The count is over")',
                      text.split("\n"))


class WhatIsWrong(Case):
    def test_a_quote_that_stands_nowhere_is_asked_for_again(self):
        self.wrong("That was not kept: entry 2 of `say`: its source is not there. The meeting has: "
                   "\"The returns are counted apart from Monday on.\" at 10:34. Give all of it "
                   "again as JSON",
                   say=[self.entry(), self.entry("returns are counted twice from Monday on")])
        self.assertEqual(self.agent.left, ["preparation"])      # the same chat goes on

    def test_everything_that_is_not_as_it_was_asked_for(self):
        whole = self.entry()
        note = self.note("The north shelves are counted.")
        self.preparing.prepare("acme", "Other", BEGINS, "", "full")
        draft = self.store.preparations.keep("acme", "Other", BEGINS, "Other", "Say this to them.",
                                             [], 0)["note"]
        for given, says in (
                ({"said": "I could not find much."}, "it is no JSON in the form"),
                ({"said": "[1, 2]"}, "it is no JSON in the form"),
                ({"said": "{" * 100_000 + "}"}, "it is no JSON in the form"),
                ({}, "it has no entry under `say`, `asked` or `open`"),
                ({"say": "The returns", "open": []}, "it has no entry under"),
                ({"say": ["The returns"]}, "entry 1 of `say`: it has no text"),
                ({"open": [{**whole, "text": " "}]}, "entry 1 of `open`: it has no text"),
                ({"asked": [{**whole, "question": "When?"}]}, "it has no question or no answer"),
                ({"say": [{**whole, "from": "chat"}]},
                 "`from` is meeting, note, statement or screen"),
                ({"say": [{**whole, "id": "nowhere"}]}, "its source is not there: acme has no"),
                ({"say": [{**whole, "quote": "on"}]}, "its source cannot be looked up: "),
                ({"say": [{**whole, "from": "screen"}]}, "its source has no time"),
                ({"say": [entry("Say this to them", **{"from": "note", "id": draft})]},
                 "that note is a draft for a meeting, and nobody has said what it says"),
                ({"say": [entry("The north shelves are empty", **{"from": "note", "id": note})]},
                 "The note has: \"The north shelves are counted.\". Give")):
            with self.subTest(given=str(given)[:80]):
                self.wrong(says, **given)

    def test_no_more_are_named_than_can_be_looked_at(self):
        bad = self.entry("said by nobody at all")
        self.wrong("entry 3 of `say`", "entry 2 of `open`", "; and 1 more. Give",
                   say=[bad] * 3, open=[bad] * 3)
        self.wrong("entry 2 of `open`: its source is not there. Give", say=[bad] * 3,
                   open=[bad] * 2)

    def test_after_two_tries_nothing_is_kept_and_what_was_there_stays(self):
        bad = answer(say=[self.entry("said by nobody at all")])
        came = self.prepares(bad, bad, answer(say=[self.entry()]))
        self.assertEqual(came, (None, preparing.FAILED))
        self.assertEqual(len(self.agent.asked), 2)
        self.assertEqual(self.store.preparations.every("acme"), [])
        kept = self.prepares(answer(say=[self.entry()])).kept
        came = self.prepares(bad, bad)
        self.assertEqual(came, (None, f"{preparing.FAILED} What was prepared before is still "
                                      "there."))
        self.assertEqual(self.store.preparations.every("acme"), [kept])

    def test_where_the_record_has_nothing(self):
        """That is an answer, and is not asked for again."""
        came = self.prepares(answer(nothing="No meeting was about  shelves."))
        self.assertEqual(came, (None, "Your agent found nothing for this meeting in the record. It "
                                      "says: No meeting was about shelves."))
        self.assertEqual(len(self.agent.asked), 1)
        self.wrong("it has no entry under", nothing=" ")

    def test_what_was_deleted_meanwhile_is_not_kept(self):
        def deletes():
            self.delete(T0 + 550, T0 + 580)
            return "{}"

        came = self.prepares(deletes, answer(nothing="It is gone."))
        self.assertIn("It is gone.", came.sentence)

        note = self.note("The north shelves are counted.")

        def removes():
            self.delete(T0 + 5000, T0 + 5010)
            return answer(say=[entry("shelves are counted", **{"from": "note", "id": note})])

        self.assertEqual(self.prepares(removes), (None, preparing.preparations.GONE))
        self.assertEqual(self.store.preparations.every("acme"), [])

    def test_a_deletion_of_what_was_recorded_while_it_wrote_takes_it_out(self):
        """The largest size takes a quarter of an hour, and the agent sees the screen as it is. The
        recording begins more than what a clock can be ahead after the agent was asked."""
        begins = int(self.now) - int(self.now) % P + 3 * P

        def writes():
            self.now = begins + P + 60
            self.deliver(self.client, begins, begins + P - 1)
            return answer(say=[self.entry()])

        kept = self.prepares(writes, size="full").kept
        self.assertEqual(kept["made"], self.now)
        self.assertEqual([one["id"] for one in self.plan(begins + 10, begins + 20)["plan"]
                          ["preparations"]], [kept["note"]])
        self.delete(begins + 10, begins + 20)
        self.assertEqual(self.store.preparations.every("acme"), [])


class TheAgent(Case):
    def test_it_is_asked_in_a_chat_of_its_own_for_whoever_reads_along(self):
        self.prepares("{}", answer(say=[self.entry()]), size="essentials")
        self.assertEqual([(chat, picture, reads) for chat, _, picture, reads in self.agent.asked],
                         [("preparation", None, True)] * 2)
        self.assertEqual((self.agent.left, self.sent), (["preparation"], ["acme"]))
        first, second = self.agent.seconds
        self.assertTrue(119 < first <= 120 and 118 < second <= 120, (first, second))

    def test_the_second_try_has_a_minute_at_the_least(self):
        with mock.patch.object(preparing.time, "monotonic", iter(
                (1000.0, 1000.0, 1110.0)).__next__):
            self.prepares("{}", answer(say=[self.entry()]), size="essentials")
        self.assertEqual(self.agent.seconds, [120.0, 60])

    def test_why_there_is_no_answer(self):
        late = asking.SAYS[asking.LATE][0].replace("five", "nine")
        self.assertIn(preparing.ASK_LESS, late)
        for state, says, told in (
                ("failed", late, "Your agent was at this for nine minutes and was ended. Take a "
                                 "smaller size, or press Join now, which asks no agent."),
                ("stopped", asking.SAYS[asking.STOPPED][0], "You stopped it."),
                ("hindered", "No agent has this job yet.", "No agent has this job yet.")):
            came = self.prepares(asking.Answer(state, "", says))
            self.assertEqual(came, (None, told))
        self.prepares(answer(say=[self.entry()]))
        came = self.prepares(asking.Answer("failed", "", "It said nothing."))
        self.assertEqual(came.sentence, "It said nothing." + preparing.STAYS)

    def test_it_prepares_one_meeting_at_a_time(self):
        def second():
            self.assertEqual(self.preparing.prepare("acme", "B", None, "", "full"),
                             (None, preparing.BUSY))
            self.assertEqual(self.agent.answers, [])
            self.assertEqual([self.preparing.at(job) for job in ("acme", "globex")],
                             [BEGINS, None])
            return answer(say=[self.entry()])

        self.assertIsNotNone(self.prepares(second).kept)
        self.assertIsNone(self.preparing.at("acme"))
        with self.assertRaises(ZeroDivisionError):
            self.prepares(lambda: 1 / 0)
        self.assertIsNotNone(self.prepares(answer(say=[self.entry()])).kept)

    def test_whether_it_can_be_asked(self):
        self.assertEqual(self.preparing.hindered("acme"), "")
        self.agent.no_gateway = {"says": "Hermes's gateway does not run:", "does": "hermes x"}
        self.assertEqual(self.preparing.hindered("acme"),
                         "Hermes's gateway does not run: hermes x")
        self.agent.nobody = {"says": "No agent has this job yet. This gives it:", "does": "jobos x"}
        self.assertEqual(self.preparing.hindered("acme"),
                         "No agent has this job yet. This gives it: jobos x")

    def test_stopping_it(self):
        self.assertFalse(self.preparing.stop("acme"))
        self.prepares(lambda: str(self.preparing.stop("acme")), answer(nothing="None."))
        self.assertIn("no JSON", self.questions()[1])
        self.assertEqual(self.agent.ended, ["preparation"] * 2)


class WithoutAnAgent(Case):
    def fits(self, title: str) -> tuple[list[str], bool]:
        found, fits = preparing.fitting(self.store, "acme", title, self.by)
        return [one.text for one in found], fits

    def test_those_with_the_most_words_of_the_title_and_then_the_newest(self):
        self.note("Nobody has counted them.", "Shelves")
        self.now += 60
        self.note("The north shelves are counted.", "The count")
        self.now += 60
        self.note("They are empty.", "The south shelves")
        self.now += 60
        self.note("Lunch.", "Other")
        statement = self.statement(self.met)
        self.assertEqual(self.fits("Shelves in the north"), ([
            "The count: The north shelves are counted.",
            "The south shelves: They are empty.",
            "Shelves: Nobody has counted them."], True))
        self.assertEqual(self.fits("Weekly: returns"),
                         (["Returns are counted apart from Monday on."], True))
        self.store.statements.withdraw("acme", statement, "command")
        self.assertEqual(self.fits("Returns"), (["Other: Lunch.", "The south shelves: They are "
                                                 "empty.", "The count: The north shelves are "
                                                 "counted.", "Shelves: Nobody has counted them."],
                                                False))

    def test_what_is_secret_is_left_out(self):
        """Also what is so long that the beginning which is shown has a part of it alone."""
        self.store.variables.set("acme", "default", "GATE_PASSWORD", "command", 0,
                                 "north " * 90 + "Kiln")
        self.note(f"It opens with {'north ' * 90}Kiln.", "The gate, password: Kiln-4417-Bark")
        self.assertEqual(self.fits("Gate"), ([
            "The gate, password: [password left out]: It opens with [variable left out]."], True))
        self.assertEqual(self.fits(""), (self.fits("Gate")[0], False))

    def test_words_that_say_nothing_of_a_meeting_find_nothing(self):
        self.note("A meeting about the team.", "The daily call")
        self.note("P7 and the old one.", "Parts")
        for title in ("Daily team meeting", "Call about it", "the old"):
            self.assertFalse(self.fits(title)[1], title)
        self.assertEqual(self.fits("P7"), (["Parts: P7 and the old one."], True))

    def test_what_is_none_of_them(self):
        """The person knows what the job is about, and another draft is no record."""
        self.store.notes.write("acme", {"kind": "brief", "title": "Acme", "text": "Shelves."})
        self.store.preparations.keep("acme", "Shelves", BEGINS, "Shelves", "Say shelves.", [], 0)
        self.assertEqual(self.fits("Shelves"), ([], False))

    def test_there_are_so_many_and_each_says_when_it_is_from(self):
        for number in range(10):
            self.now += 60
            self.note("shelves " * 40, f"Note {number}")
        for title, does_fit in (("Shelves", True), ("", False)):
            found, fits = preparing.fitting(self.store, "acme", title, self.by)
            self.assertEqual(([one.text.split(":")[0] for one in found], fits),
                             ([f"Note {number}" for number in range(9, 1, -1)], does_fit))
        self.assertTrue(found[0].text.endswith("shelves ..."))
        self.assertLess(len(found[0].text), 180)
        self.assertEqual(found[0].where, "fact, Saturday 2026-03-14")


if __name__ == "__main__":
    unittest.main()
