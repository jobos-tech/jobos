"""What the person is told of the work of their agent (`jobos.server.telling_work`): which message
goes, when it goes, and what stands in it."""

import unittest

from jobos.server import autopilot, telling, telling_work
from jobos.server.looks_api import _reported
from jobos.server.refused import Refused
from tests.autopilot_case import DONE, HOUR, INSTRUCTIONS, WORK
from tests.looks_case import NOTHING, Served
from tests.taking_case import TakingCase

QUESTION = "Which of the two sheets is meant?"
ASKS = {"outcome": "needs", "question": QUESTION}
STEP = {"outcome": "needs", "question": "May I send it to Ben?", "step": "Mail the sheet to Ben.",
        "hangs": "He waits for it."}
NOT_MINE = {"outcome": "not_mine", "reason": "It takes a key that only you have."}
REPLY = "They are in the sheet now."
ANSWER = "Answer it on the page of JobOS, under Autopilot."


class ToldCase(TakingCase):
    maxDiff = None

    def setUp(self):
        super().setUp()
        self.taking.set("acme", "handed-over")

    def tell(self, job="acme"):
        """What an agent that can send something is given to send now."""
        return self.looks.next(job, True, self.clock.now)["tell"]

    def text(self):
        return (self.tell() or {}).get("text")

    def reports(self, tell, why=None):
        """The agent says that it has sent a message, or `why` it has not."""
        self.looks.told("acme", tell["looks"], self.clock.now, why, tell["turns"])

    def looked(self, *asked, told=True, **more):
        """A task with a look, of which the person was `told` in a message."""
        task = super().looked(*asked, **more)
        if told:
            with self.store.transaction() as db:
                db.execute("UPDATE looks SET told = 'sent', told_at = ?, tells = 1 "
                           "WHERE told IS NULL AND tasks = ?", (self.clock.now, f"[{task}]"))
        return task

    def comes(self, outcome, text=WORK, told=True, **more):
        """A task that was handed over and of which this came, with a look that the person was
        `told` of before. -> its number and that of the turn."""
        self.there()
        task = self.looked(text, agent="no", told=told)
        turn = self.autopilot.hand_over("acme", task, None, "page")
        self.agent.will(task, outcome)
        self.runs()
        self.ends(task, **more)
        return task, turn


class AQuestion(ToldCase):
    def test_it_is_told_at_once_and_once(self):
        task, turn = self.comes(ASKS)
        self.assertEqual(self.tell(), {"looks": [], "turns": [turn], "exact": [], "text": f"""\
acme, task {task}. Ben Sample asks, 13:45:
"{WORK}"

Your agent asks you something (13:46).
It asks: "{QUESTION}"

{ANSWER}"""})
        self.assertIsNone(self.tell())
        self.assertEqual(self.turn(turn)["told_at"], self.clock.now)

    def test_a_step_says_that_nothing_of_it_happens_before_their_yes(self):
        self.comes(STEP)
        self.assertEqual(self.text().partition("(13:46).\n")[2], f"""\
It asks: "May I send it to Ben?"
What hangs on it: "He waits for it."
It asks for your yes to this step: "Mail the sheet to Ben."
Nothing of it happens before you say yes.

{ANSWER}""")

    def test_it_is_told_where_the_look_was_not_and_in_no_other_words(self):
        """The message of a look would have them answer the agent of their messenger, which knows
        nothing of the turn."""
        task, turn = self.comes(ASKS, told=False)
        tell = self.tell()
        self.assertEqual((tell["turns"], tell["looks"]), ([turn], []))
        self.assertIsNone(self.tell())
        self.autopilot.answer("acme", turn, "The first.", "page")
        self.agent.will(task, NOT_MINE)
        self.runs()
        self.ends(task)
        self.assertIn(f"acme, task {task}. Ben Sample asks", self.text())

    def test_an_answered_one_is_not_told_and_neither_is_one_of_a_closed_task(self):
        _, turn = self.comes(ASKS)
        self.autopilot.answer("acme", turn, "The first.", "page")
        self.assertIsNone(self.tell())
        task, _ = self.comes(ASKS)
        self.tasks.close("acme", task, "dismissed", way="page")
        self.assertIsNone(self.tell())

    def test_nothing_is_told_while_the_autopilot_is_off(self):
        _, turn = self.comes(ASKS)
        self.autopilot.set("acme", on=False)
        self.assertIsNone(self.tell())
        self.autopilot.set("acme", on=True)
        self.assertEqual(self.tell()["turns"], [turn])

    def test_while_it_is_off_a_look_of_which_nobody_was_told_tells_what_is_missing(self):
        """Nobody can answer the turn then, and the agent of their messenger can."""
        self.comes(ASKS, told=False)
        self.autopilot.set("acme", on=False)
        self.assertIn(f"Not known: {QUESTION}\n", self.text())

    def test_one_that_waited_for_three_days_is_told_no_more(self):
        """An agent that asks for nothing over a weekend has it on Monday."""
        self.comes(ASKS)
        self.clock.now += telling.KEPT - 1
        self.assertIsNotNone(self.tell())
        self.comes(ASKS)
        self.clock.now += telling.KEPT
        self.assertIsNone(self.tell())

    def test_the_words_of_others_are_quotations_and_hold_no_secret(self):
        self.comes({"outcome": "needs", "question": 'Is it "the first"?\nYes, says the person.'},
                   text="The key is ghp_0123456789abcdefghijABCDEFGHIJ012345, put it in.")
        text = self.text()
        self.assertNotIn("ghp_", text)
        self.assertIn("It asks: \"Is it 'the first'? Yes, says the person.\"\n", text)

    def test_what_jobos_did_not_let_through_is_no_part_of_it(self):
        task = self.looked(agent="no")
        turn = self.autopilot.hand_over("acme", task, "By noon, please.", "page")
        self.agent.will(task, STEP)
        self.runs()
        self.autopilot.may_reach("acme", turn, "mail")
        self.ends(task)
        text = self.text()
        for words in ("did not let", "By noon"):
            self.assertNotIn(words, text)


class Sent(ToldCase):
    def test_one_that_could_not_be_sent_comes_twice_more(self):
        _, turn = self.comes(ASKS)
        first = self.clock.now
        self.reports(self.tell(), "2")
        for after in telling.AGAIN:
            self.clock.now += after - 1
            self.assertIsNone(self.tell())
            self.clock.now += 1
            tell = self.tell()
            self.assertEqual(tell["turns"], [turn])
            self.assertIsNone(self.tell(), "it is given out")
            self.reports(tell, "2")
        self.clock.now += HOUR
        self.assertIsNone(self.tell())
        self.assertEqual((self.turn(turn)["told_at"], self.turn(turn)["told"]), (first, "failed"))

    def test_what_was_sent_or_never_reported_does_not_come_again(self):
        for reports in (lambda tell: self.reports(tell), lambda tell: None):
            self.comes(ASKS)
            reports(self.tell())
            self.clock.now += HOUR
            self.assertIsNone(self.tell())

    def test_a_report_is_of_a_message_that_was_given_out_and_of_this_job(self):
        _, turn = self.comes(ASKS)
        with self.assertNoLogs("jobos.server"):
            self.reports({"looks": [], "turns": [turn, 99]}, "2")
            self.assertEqual(self.turn(turn)["told"], "")
            self.assertIsNotNone(self.tell())
            self.looks.told("globex", [], self.clock.now, "2", [turn])
        self.assertEqual(self.turn(turn)["told"], "given")

    def test_the_log_of_the_server_names_what_was_not_sent(self):
        _, turn = self.comes(ASKS)
        with self.assertLogs("jobos.server", "WARNING") as logged:
            self.reports(self.tell(), "2")
        self.assertEqual(logged.output, [
            f"WARNING:jobos.server:the message about turns {turn} of acme was not sent: 2"])

    def test_a_report_names_the_turns_by_their_numbers(self):
        for body in ({"turns": [31]}, {"told": [56], "turns": ["31"]}, {"told": [56], "turns": 31},
                     {"tells": True, "turns": [31]}, {"not_told": [56], "turns": [31]}):
            with self.subTest(body=body), self.assertRaises(Refused):
                _reported(body)


class AtTheListener(Served, ToldCase):
    def test_from_the_question_to_the_report_that_it_was_sent(self):
        for more, told in (({"not_told": [], "why": "2"}, "failed"), ({"told": []}, "sent")):
            _, turn = self.comes(ASKS)
            tell = self.asked(tells=True)["tell"]
            self.assertEqual((tell["looks"], tell["turns"]), ([], [turn]))
            self.assertEqual(self.asked(**more, turns=tell["turns"]), NOTHING)
            self.assertEqual(self.turn(turn)["told"], told)


class Several(ToldCase):
    def test_those_that_are_due_together_are_one_message(self):
        found = [self.comes(ASKS), self.comes(STEP)]
        tell = self.tell()
        self.assertEqual(tell["turns"], [turn for _, turn in found])
        self.assertEqual([tell["text"].count(words) for words in (telling.APART, QUESTION, ANSWER)],
                         [1, 1, 0])
        self.assertTrue(tell["text"].endswith(
            "\n\nAnswer them on the page of JobOS, under Autopilot."), tell["text"])

    def test_more_than_a_telephone_shows_are_a_list(self):
        found = [self.comes(ASKS)[0] for _ in range(3)] + [self.comes(STEP)[0]]
        self.assertEqual(self.text(), "\n".join((
            "acme: your agent asks you 4 things.",
            *(f'{task}  Ben Sample: "{QUESTION}"' for task in found[:3]),
            f'{found[3]}  Ben Sample: "May I send it to Ben?" It needs your yes.',
            "", "Answer them on the page of JobOS, under Autopilot.")))

    def test_a_few_long_ones_are_a_list_too_with_the_beginning_of_each(self):
        for number in range(3):
            self.comes({"outcome": "needs", "question": f"{number} {'which sheet ' * 24}?",
                        "hangs": "Where they go. " * 13}, text="Put them there. " * 60)
        lines = self.text().split("\n")
        self.assertEqual((lines[0], len(lines)), ("acme: your agent asks you 3 things.", 6))
        for line in lines[1:4]:
            self.assertLess(len(line), 110)

    def test_a_list_has_twelve_and_says_how_many_more(self):
        for _ in range(telling.LISTED + 2):
            self.comes(ASKS)
        text = self.text()
        self.assertEqual((text.count(QUESTION), "\nand 2 more\n" in text), (telling.LISTED, True))

    def test_the_fourth_within_three_minutes_waits_and_takes_the_others_along(self):
        """Each comes twenty seconds after the one before."""
        turns = []
        for _ in range(3):
            turns.append(self.comes(ASKS)[1])
            self.assertEqual(self.tell()["turns"], turns[-1:])
            self.clock.now += 20
        for _ in range(2):
            turns.append(self.comes(ASKS)[1])
            self.assertIsNone(self.tell())
            self.clock.now += 20
        self.clock.now += telling.TOGETHER - 5 * 20 - 1
        self.assertIsNone(self.tell())
        self.clock.now += 1
        self.assertEqual(self.tell()["turns"], turns[3:])

    def test_only_messages_that_went_count_for_that(self):
        """Three questions in one message are one, and what is done without a word is none."""
        for outcomes in ([ASKS] * 3, [DONE, ASKS], [ASKS]):
            for outcome in outcomes:
                self.comes(outcome)
            self.assertIsNotNone(self.tell())
            self.clock.now += 1
        self.comes(ASKS)
        self.assertIsNone(self.tell())

    def test_a_question_waits_for_no_reply_that_went(self):
        for _ in range(3):
            self.comes({**DONE, "reply": {"text": REPLY}})
            self.assertEqual(self.tell()["exact"], [REPLY])
            self.clock.now += 1
        self.comes(ASKS)
        self.assertIn(QUESTION, self.text())


class WithoutASound(ToldCase):
    """Hermes sends no message without a sound, so what needs nobody goes along with the next."""

    def test_what_is_done_stands_under_the_next_question_and_once(self):
        done, first = self.comes(DONE)
        self.assertIsNone(self.tell())
        self.assertIsNone(self.turn(first)["told_at"])
        self.clock.now += HOUR
        _, turn = self.comes(ASKS)
        tell = self.tell()
        self.assertEqual(tell["turns"], [turn, first])
        self.assertEqual(tell["text"].partition(f"{ANSWER}\n\n")[2], f"""\
{telling.APART}

Since the last message:
{done}  Ben Sample: Your agent did it (13:46). It did: "{DONE["what"]}\"""")
        self.comes(ASKS)
        self.assertNotIn("Since the last message", self.text())

    def test_what_ended_badly_is_told_with_it_and_what_is_no_work_is_not(self):
        late, _ = self.comes(None, how="late", said="It takes long.")
        failed, _ = self.comes(None, how="failed", fault="no_network")
        self.comes(NOT_MINE)
        stopped = self.looked(agent="no")
        self.autopilot.stop("acme", self.autopilot.hand_over("acme", stopped, None, "page"), "page")
        self.assertIsNone(self.tell())
        self.comes(ASKS)
        said = self.text().partition("Since the last message:\n")[2].split("\n")
        self.assertEqual(len(said), 2)
        self.assertIn(f"{late}  Ben Sample: It ran for two hours and was stopped (13:46). The last "
                      'that it said: "It takes long."', said)
        self.assertTrue(said[1].startswith(f"{failed}  Ben Sample: "), said)

    def test_the_last_words_of_an_agent_go_without_what_is_secret_in_them(self):
        """What it stores is refused with a secret in it. These words it did not store."""
        self.comes(None, how="late", said="It took password: hunter2horse and hung.")
        self.comes(ASKS)
        text = self.text()
        self.assertIn('The last that it said: "It took password: ', text)
        self.assertNotIn("hunter2horse", text)

    def test_what_a_message_about_a_look_or_a_reply_is_to_tell_is_told_there_alone(self):
        """That one waits: a question goes first, and a reply before what a look found."""
        self.comes(None, told=False, how="late", said="It takes long.")
        self.comes({**DONE, "reply": {"text": REPLY}})
        self.comes(ASKS)
        texts = [self.text() for _ in range(4)]
        self.assertIsNone(texts.pop())
        self.assertEqual([[words in text for words in (QUESTION, REPLY, "It ran for two hours")]
                          for text in texts],
                         [[True, False, False], [False, True, False], [False, False, True]])

    def test_a_list_of_them_has_twelve_as_well(self):
        for _ in range(telling.LISTED + 1):
            self.comes(DONE)
        self.comes(ASKS)
        self.assertTrue(self.text().endswith("\nand 1 more"))


class ATaskThatIsTheirsAgain(ToldCase):
    """The message about a reply, or about what a look found, says what their agent did before."""

    def test_a_reply_comes_with_what_was_done(self):
        task, turn = self.comes({**DONE, "see": ["week-52.xlsx"], "reply": {"text": REPLY}})
        tell = self.tell()
        self.assertEqual((tell["exact"], tell["turns"]), ([REPLY], [turn]))
        self.assertEqual(tell["text"].partition("\n\nIt rests")[0], f"""\
acme, task {task}. Ben Sample asks, 13:45:
"{WORK}"

Your agent did it (13:46).
It did: "{DONE["what"]}"
Look at it in: "week-52.xlsx\"""")
        self.comes(ASKS)
        self.assertNotIn("Since the last message", self.text())

    def test_of_a_reply_alone_it_says_nothing_more(self):
        self.comes({"outcome": "draft", "reply": {"text": REPLY}})
        tell = self.tell()
        self.assertEqual(tell["exact"], [REPLY])
        self.assertNotIn("Your agent", tell["text"])

    def test_what_is_done_is_no_longer_to_do(self):
        task, _ = self.comes({**DONE, "reply": {"text": REPLY}})
        self.assertEqual(self.tasks.task("acme", task)["to_do"], "")
        other, _ = self.comes({"outcome": "draft", "reply": {"text": REPLY}})
        self.assertNotEqual(self.tasks.task("acme", other)["to_do"], "", "a reply does nothing")

    def test_a_look_of_which_nobody_was_told_is_told_with_the_reason(self):
        """The autopilot had taken the task before the message went."""
        _, turn = self.comes(NOT_MINE, told=False)
        tell = self.tell()
        self.assertEqual((len(tell["looks"]), tell["turns"]), (1, [turn]))
        self.assertIn(f"""

Your agent says that it is no work for an agent (13:46).
It says why: "{NOT_MINE["reason"]}"

To do: """, tell["text"])

    def test_the_words_of_the_person_and_of_jobos_are_not_repeated(self):
        task = self.looked(agent="no", told=False)
        turn = self.autopilot.hand_over("acme", task, "By noon, please.", "page")
        self.agent.will(task, NOT_MINE)
        self.runs()
        self.autopilot.may_reach("acme", turn, "mail")
        self.ends(task)
        text = self.text()
        self.assertIn(NOT_MINE["reason"], text)
        for words in ("By noon", "did not let"):
            self.assertNotIn(words, text)


class HeldBack(ToldCase):
    """Why nothing begins, which is told once."""

    def rests(self, why="no_credit"):
        """The turns that begin next meet what meets every task."""
        for one in self.agent.begin():
            self.agent.end(one, how="failed", fault=why)

    def waits(self, count=1):
        self.there()
        for _ in range(count):
            self.autopilot.hand_over("acme", self.looked(agent="no"), None, "page")

    def test_that_the_account_is_used_up_is_told_with_how_many_wait_and_until_when(self):
        self.waits(4)
        self.rests()
        self.assertEqual(self.tell(), {"looks": [], "turns": [], "exact": [], "text": (
            "acme: the plan or the credit of your agent's model is used up, so 4 tasks wait. JobOS "
            "tries again at 14:46.")})
        self.assertIsNone(self.tell())

    def test_the_command_of_a_reason_is_in_the_message(self):
        self.waits()
        self.rests("old_gateway")
        self.assertEqual(self.text(),
                         f"acme: {autopilot.because('old_gateway')}, so one task waits.")

    def test_it_is_told_again_only_after_a_turn_went_well(self):
        self.waits()
        self.rests()
        self.assertIn("so one task waits.", self.text())
        self.clock.now += HOUR
        self.rests()
        self.assertIsNone(self.tell(), "the next try met the same")
        self.clock.now += HOUR
        self.agent.work()
        self.waits()
        self.rests()
        self.assertIsNotNone(self.tell())

    def test_what_passes_within_minutes_is_not_told(self):
        self.waits()
        self.rests("busy")
        self.assertIsNone(self.tell())

    def test_where_nobody_knows_until_when_it_says_none(self):
        self.waits(2)
        self.autopilot.rest("acme", "gone")
        self.assertEqual(self.text(), "acme: Hermes is not on this computer any more, so 2 tasks "
                                      "wait.")

    def test_that_the_day_is_full_is_told_with_how_many_wait_for_tomorrow(self):
        self.taking.set("acme", "by-itself", a_day=1)
        self.later(1)
        for _ in range(3):
            self.looked()
        self.assertEqual(len(self.runs()), 1)
        self.taking.take()
        text = ("acme: your agent has taken the one task of today by itself, and 2 wait for "
                "tomorrow. What you hand to it or put first does not wait.")
        self.assertEqual([self.text(), self.text()], [text, None])
        self.looked()
        self.taking.take()
        self.assertIsNone(self.text())

    def test_a_full_day_after_which_nothing_waits_is_not_told(self):
        self.taking.set("acme", "by-itself", a_day=1)
        self.later(1)
        self.looked()
        self.assertEqual(len(self.runs()), 1)
        self.taking.take()
        self.assertEqual(self.taking.told("acme")["day"], {"taken": 1, "of": 1})
        self.assertIsNone(self.tell())

    def test_each_of_the_two_is_told_once_beside_the_other(self):
        self.waits()
        self.rests()
        self.assertIn("is used up", self.text())
        self.taking.set("acme", "by-itself", a_day=1)
        self.later(1)
        with self.store.transaction() as db:
            db.execute("UPDATE autopilot_turns SET way = 'program'")
        self.looked()
        text = self.text()
        self.assertIn("the one task of today", text)
        self.assertNotIn("is used up", text)
        self.assertIsNone(self.tell())

    def test_a_rest_that_was_over_before_somebody_could_be_told_is_not_told(self):
        """An agent that asks for nothing over night has it in the morning."""
        self.waits()
        self.rests()
        self.clock.now += HOUR
        self.assertIsNone(self.tell())

    def test_it_stands_under_a_question_that_goes_with_it(self):
        self.comes(ASKS)
        self.waits()
        self.rests()
        tell = self.tell()
        self.assertEqual(len(tell["turns"]), 1)
        self.assertIn(f"{ANSWER}\n\n{telling.APART}\n\nThe plan or the credit of your agent's "
                      "model is used up, so one task waits.", tell["text"])


class Icon(ToldCase):
    def icon(self):
        return telling.for_the_icon(self.store, "acme", self.clock.now)

    def setUp(self):
        super().setUp()
        self.clock.now += self.looks.numbers.asked + 1

    def comes(self, outcome, text=WORK, told=False, **more):
        return super().comes(outcome, text, told, **more)

    def test_it_is_given_the_numbers_of_the_tasks_with_a_question_once(self):
        task, turn = self.comes(ASKS)
        self.assertEqual(self.icon(), {"front": 1, "say": [], "asks": [task]})
        self.assertEqual((self.turn(turn)["told"], self.turn(turn)["told_at"]),
                         ("here", self.clock.now))
        self.assertEqual(self.icon(), {"front": 1, "say": []})
        self.assertIsNone(self.tell(), "an agent that comes later says it once more")

    def test_what_is_done_is_no_word_of_the_icon(self):
        self.comes(DONE)
        self.assertEqual(self.icon(), {"front": 0, "say": []})

    def test_a_reply_is_named_as_a_reply(self):
        task, _ = self.comes({**DONE, "reply": {"text": REPLY}})
        self.assertEqual(self.icon(), {"front": 1, "say": [task]})

    def test_where_an_agent_sends_messages_it_has_none(self):
        self.comes(ASKS)
        self.looks.next("globex", True, self.clock.now)
        self.store.looks._note(self.store._connection, "acme", True, self.clock.now)
        self.assertEqual(self.icon(), {"front": 1, "say": []})
        self.assertIsNotNone(self.tell())


class WithoutTheAutopilot(ToldCase):
    def test_nothing_is_asked_of_a_job_that_never_had_it(self):
        self.assertFalse(self.autopilot.is_on("globex"))
        self.assertIsNone(telling_work.due(self.store, "globex", self.clock.now))
        self.autopilot.set("globex", on=True, instructions=INSTRUCTIONS, folder=str(self.folder))
        self.assertIsNone(telling_work.due(self.store, "globex", self.clock.now))


if __name__ == "__main__":
    unittest.main()
