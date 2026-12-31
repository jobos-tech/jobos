"""The autopilot in the bot of a job (`jobos.server.bot.autopilot`): who sees it, what stands there,
what a press does, whose the yes to a step is, and what the bot tells.

What stands under which heading, and what can be done about it, is held by
`tests/test_autopilot_view.py`. No agent runs: `tests/autopilot_case.py` plays it. Who tells the
person of a reply is a matter of the part that shows the tasks, which a server can lack, so a
stand-in says here whether it is the bot.
"""

import tempfile
import threading
import unittest
from unittest import mock

from jobos import files, paths
from jobos.server import run
from jobos.server.bot import autopilot, bots
from jobos.server.bot.feature import Feature, Screen
from tests.autopilot_case import DONE, HOUR, INSTRUCTIONS, WORK, Agent
from tests.bot_case import ADMIN, KEEPER, OWNER, READER, BotCase
from tests.taking_case import due
from tests.test_server_tasks import delivery, read, said

QUESTION = {"outcome": "needs", "question": "Which of the two sheets?", "hangs": "Where they go."}
STEP = {**QUESTION, "question": "May I send Ben the sheet?", "step": "Mail the sheet to Ben."}
NOT_MINE = {"outcome": "not_mine", "reason": "Somebody has to carry it."}
PASSWORD = "hunter2horse"


class PilotCase(BotCase):
    """`acme` has the autopilot switched on, and `globex` has not."""

    def features(self):
        return (autopilot.Autopilot(),)

    def setUp(self):
        super().setUp()
        case = self

        class Clock:
            """The clock of the bot's test, by the name that other tests have for it."""
            now = property(lambda _: case.now, lambda _, moment: setattr(case, "now", moment))
        self.clock, self.numbers = Clock(), 0
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.client, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        self.pilot, self.taking = self.store.autopilot, self.store.taking
        self.pilot.set("acme", on=True, instructions=INSTRUCTIONS, folder=str(self.home))
        self.agent = Agent(self.store, self.home)

    def asked(self, text=WORK, author="Ben Sample"):
        """The number of the task of a message that somebody just wrote, in a chat of its own."""
        self.numbers += 1
        self.now += 60
        self.store.tasks.file("acme", self.client.id, delivery(read(
            said(self.numbers, text, author), chat=f"19:{self.numbers}@thread.v2", title=author)))
        return max(task["id"] for task in self.store.tasks.tasks("acme"))

    def comes(self, outcome, task=None, **more):
        """A task that was handed over and of which this came."""
        task = task or self.asked()
        self.pilot.hand_over("acme", task, None, "page")
        self.agent.will(task, outcome)
        for one in self.agent.begin():
            self.agent.end(one, **more)
        return task

    def due(self, by=None, **said_of_it):
        """A task that the autopilot takes by itself."""
        return due(self.store, self.asked(), by, **said_of_it)

    def turn(self, number):
        return dict(self.pilot._turn("acme", number))

    def line_up(self):
        """The tasks that wait, in their order."""
        return [one["task"] for one in self.taking.told("acme")["waits"]]

    def changed(self):
        """The newest change, with the way by which it was made."""
        [change] = self.store.changes.listed("acme", 1)
        return change["way"], change["what"], change["name"]

    def opens(self, who=OWNER):
        self.write(who, "/menu")
        self.press(who, "Autopilot")
        return self.last(who)

    def card(self, task, who=OWNER):
        """The card of a task, as somebody has it who opened it."""
        self.write(who, "/menu")
        self.press_data(who, f"auto:show:{task}", self.last(who).number)
        return self.last(who)


class Who(PilotCase):
    def test_the_menu_has_it_for_the_owner_and_the_admins_where_it_is_on(self):
        for who, there in ((OWNER, True), (ADMIN, True), (READER, False), (KEEPER, False)):
            self.write(who, "/menu")
            self.assertEqual("Autopilot" in self.last(who).buttons, there, who)
        self.pilot.set("acme", on=False)
        self.write(OWNER, "/menu")
        self.assertNotIn("Autopilot", self.last(OWNER).buttons)

    def test_so_do_the_settings_with_its_switch(self):
        self.write(OWNER, "/settings")
        self.assertIn("Your agent asks or did something: on", self.last(OWNER).buttons)
        self.press(OWNER, "Your agent asks or did something: on")
        self.assertIn("Your agent asks or did something: off", self.last(OWNER).buttons)
        self.pilot.set("acme", on=False)
        self.write(OWNER, "/settings")
        self.assertEqual(self.last(OWNER).rows, [["Menu"]])

    def test_nobody_else_sees_or_does_any_of_it(self):
        task = self.comes(STEP)
        before = self.store.changes.listed("acme", 9)
        for who in (READER, KEEPER):
            for data in ("", "log", f"show:{task}", "answer:1", "yes:1", "yes:1:sure", "no:1",
                         f"work:{task}:sure", f"done:{task}:sure", f"keep:{task}"):
                self.assertEqual(self.press_data(who, f"auto:{data}"), bots.NOT_YOURS, data)
            self.assertEqual(self.texts(who), [])
        self.assertEqual(self.store.changes.listed("acme", 9), before)


class TheList(PilotCase):
    def test_it_says_how_it_stands_and_what_needs_them_is_worked_and_waits(self):
        self.taking.set("acme", "by-itself", a_day=5)
        self.now += 60
        asks = self.comes(QUESTION)
        runs = self.asked("Can you print the labels?", "Eve Example")
        self.pilot.hand_over("acme", runs, None, "page")
        self.agent.begin()
        waits = self.due(urgency="high")
        shown = self.opens()
        self.assertEqual(shown.text, (
            "Autopilot\n"
            "The autopilot of acme is on. Your agent takes by itself what is work for it, and "
            "works the tasks that you hand to it. By itself it takes 5 a day at the most, and has "
            "taken 0 today. No agent looks at what colleagues ask just now, and without a look "
            "nothing is taken.\n\n"
            "Needs you \u00b7 1\n"
            f'{asks}  Ben Sample: "{WORK}"\nYour agent asks you something (14:55).\n\n'
            "Being worked \u00b7 1\n"
            f'{runs}  Eve Example: "Can you print the labels?"\nYour agent has it since 14:56.\n\n'
            "Waits \u00b7 1\n"
            f'{waits}  Ben Sample: "{WORK}"\n'
            "It waits since 14:57, and your agent takes it by itself."))
        self.assertEqual([words for mark, words in shown.marks if mark == "bold"], [
            "Autopilot", "Needs you \u00b7 1", "Being worked \u00b7 1", "Waits \u00b7 1"])
        self.assertEqual(shown.rows, [[f"{asks} Ben Sample", f"{runs} Eve Example"],
                                      [f"{waits} Ben Sample"], ["The log", "Menu"]])

    def test_with_nothing_there_it_says_how_a_task_gets_to_the_agent(self):
        shown = self.opens()
        self.assertTrue(shown.text.endswith(
            "\n\nNothing needs you now, and nothing waits. To hand a task to your agent, open it "
            "under Tasks and choose Have it worked."), shown.text)
        self.assertEqual(shown.rows, [["The log", "Menu"]])

    def test_of_many_a_page_is_shown(self):
        tasks = [self.comes(NOT_MINE) for _ in range(autopilot.PAGE)]
        self.assertNotIn("More", self.opens().buttons, "all of them fit")
        tasks += [self.comes(NOT_MINE) for _ in range(2)]
        shown = self.opens()
        self.assertEqual((shown.text.count("Ben Sample"), shown.rows[-2:]),
                         (autopilot.PAGE, [["More"], ["The log", "Menu"]]))
        self.assertEqual(shown.text.count("Needs you"), 1, "one heading is above all of them")
        self.press(OWNER, "More")
        shown = self.last(OWNER)
        self.assertEqual(shown.rows[-3:], [[f"{task} Ben Sample" for task in tasks[-2:]],
                                           ["Back"], ["The log", "Menu"]])
        self.assertIn(f"Needs you \u00b7 {len(tasks)}\n", shown.text)
        self.press(OWNER, "Back")
        self.assertIn(f"{tasks[0]} Ben Sample", self.last(OWNER).buttons)
        self.press_data(OWNER, f"auto:list:{len(tasks)}", self.last(OWNER).number)
        self.assertIn(f"{tasks[0]} Ben Sample", self.last(OWNER).buttons, "a page that is no more")

    def test_an_old_button_of_a_job_that_has_it_off_says_so(self):
        self.opens()
        self.pilot.set("acme", on=False)
        self.press_data(OWNER, "auto:", self.last(OWNER).number)
        self.assertEqual(self.last(OWNER).text, "Autopilot\nThe autopilot of acme is off.\n\n"
                                                "Nothing needs you now, and nothing waits.")

    def test_what_is_secret_in_a_chat_does_not_go_through_telegram(self):
        task = self.asked(f"The password is {PASSWORD}. Can you load the list?")
        self.pilot.hand_over("acme", task, f"Log in with password: {PASSWORD}", "page")
        self.opens()
        self.card(task)
        self.agent.begin()
        self.agent.end(self.agent.begun[-1], how="failed", said=f"password: {PASSWORD} was wrong")
        self.card(task)
        self.assertNotIn(PASSWORD, "".join(self.texts(OWNER)))
        self.assertIn("The last that it said:", self.last(OWNER).text)

    def test_the_log_is_a_screen_of_its_own(self):
        task = self.comes(QUESTION)
        self.opens()
        self.press(OWNER, "The log")
        shown = self.last(OWNER)
        self.assertEqual(shown.text, (
            "The log\n"
            f"14:54  Task {task}: Asked you: it asks you something.\n"
            f"14:54  Task {task}: Given to a chat: turn 1 works it in chat 1.\n"
            f"14:54  Task {task}: Handed over: you asked for it.\n"
            "14:53  Switched on: you set it with a command.\n\n"
            "jobos server autopilot acme log has every line of the last ninety days."))
        self.assertEqual(shown.rows, [["Autopilot", "Menu"]])

    def test_it_has_what_a_look_said_without_what_is_secret_in_it(self):
        """The beginning of it, so that fifteen lines are no message too long. The person made a
        secret variable of the word after the look."""
        self.taking.set("acme", "by-itself")
        task = self.due(agent="no", agent_why=f"The shop asks for {PASSWORD}, and Sam alone can "
                                              "stand at its counter and say that to them.")
        self.store.variables.set("acme", "default", "SHOP_PASSWORD", "page", 0, PASSWORD)
        self.opens()
        self.press(OWNER, "The log")
        self.assertIn(f"  Task {task}: Left to you: an agent cannot do it without you. Your agent "
                      "says why: \"The shop asks for [variable left out], and Sam alone can stand "
                      "at its counter...\"\n", self.last(OWNER).text)


class ACard(PilotCase):
    def test_a_question_is_answered_with_the_next_message(self):
        task = self.comes(QUESTION)
        self.opens()
        self.press(OWNER, f"{task} Ben Sample")
        shown = self.last(OWNER)
        self.assertEqual(shown.text, (
            f'acme, task {task}. Ben Sample asks, 23 December 04:26:\n"{WORK}"\n\n'
            "Your agent asks you something (14:54).\n"
            'It asks: "Which of the two sheets?"\nWhat hangs on it: "Where they go."'))
        self.assertEqual(shown.rows, [["Answer"], ["Autopilot", "Menu"]])
        self.press(OWNER, "Answer")
        self.assertEqual(self.last(OWNER).rows, [["Cancel"]])
        self.write(OWNER, "The north one.")
        self.assertEqual((self.turn(2)["words"], self.turn(2)["way"]), ("The north one.", "bot"))
        self.assertEqual(self.changed(), ("bot", "turn_answered", str(task)))
        self.assertIn("It waits since 14:54.", self.last(OWNER).text)
        self.assertEqual(self.last(OWNER).rows, [["First", "Not for the agent"],
                                                 ["Priority and size"], ["Autopilot", "Menu"]])

    def test_an_answer_without_words_is_asked_for_again(self):
        self.card(self.comes(QUESTION))
        self.press(OWNER, "Answer")
        self.write(OWNER, None, picture=b"\xff\xd8")
        self.assertEqual(self.last(OWNER).text, autopilot.NO_WORDS)
        self.write(OWNER, "The north one.")
        self.assertEqual(self.turn(2)["words"], "The north one.")

    def test_what_is_refused_of_an_answer_is_said(self):
        self.card(self.comes(QUESTION))
        self.press(OWNER, "Answer")
        self.write(OWNER, "a" * 1001)
        self.assertIn("1,000", self.last(OWNER).text)
        self.assertEqual(self.last(OWNER).rows[-1], ["Autopilot", "Menu"])
        self.press(OWNER, "Answer")
        self.pilot.answer("acme", 1, "The south one.", "page")
        self.write(OWNER, "The north one.")
        self.assertEqual(self.turn(2)["words"], "The south one.")
        self.assertIn("asks you nothing", self.last(OWNER).text)

    def test_the_owner_says_yes_to_a_step_and_is_asked_once_more(self):
        task = self.comes(STEP)
        shown = self.card(task)
        self.assertTrue(shown.text.endswith(
            'It asks for your yes to this step: "Mail the sheet to Ben."\n'
            "Nothing of it happens before the owner of this bot says yes."), shown.text)
        self.assertEqual(shown.rows[:-1], [["Answer", "Yes, to this step"], ["No"]])
        self.press(OWNER, "Yes, to this step")
        self.assertEqual(self.turn(1)["settled_at"], None, "it was only asked")
        self.assertEqual(self.last(OWNER).rows, [["Yes, take the step", "No, not yet"]])
        self.press(OWNER, "No, not yet")
        self.assertEqual(self.last(OWNER).rows, shown.rows)
        self.press(OWNER, "Yes, to this step")
        self.press(OWNER, "Yes, take the step")
        self.assertEqual((self.turn(2)["words"], self.turn(2)["yes"]), ("yes", 1))

    def test_a_step_that_is_asked_for_no_more_says_nothing_of_a_yes(self):
        task = self.comes(STEP)
        self.taking.keep("acme", task, "page")
        shown = self.card(task)
        self.assertIn(STEP["step"], shown.text)
        self.assertNotIn("before the owner", shown.text)
        self.assertEqual(shown.rows, [["Have it worked again"], ["Autopilot", "Menu"]])

    def test_what_jobos_did_not_let_the_agent_do_stands_there(self):
        task = self.asked()
        turn = self.pilot.hand_over("acme", task, None, "page")
        self.agent.will(task, STEP)
        [one] = self.agent.begin()
        self.pilot.may_reach("acme", turn, "mail")
        self.agent.end(one)
        self.assertIn("did not let", self.card(task).text)

    def test_an_old_yes_is_none_to_the_step_that_is_asked_for_now(self):
        task = self.comes(STEP)
        self.card(task)
        self.pilot.answer("acme", 1, "To Eve, and not to Ben.", "page")
        self.agent.will(task, {**STEP, "step": "Mail the sheet to Eve."})
        [one] = self.agent.begin()
        self.agent.end(one)
        self.assertIn("asks you nothing", self.press(OWNER, "Yes, to this step"))
        self.assertIn("Mail the sheet to Eve.", self.last(OWNER).text)
        self.assertEqual(self.last(OWNER).rows[0], ["Answer", "Yes, to this step"])

    def test_a_no_goes_to_the_agent_at_once(self):
        self.card(self.comes(STEP), ADMIN)
        self.press(ADMIN, "No")
        self.assertEqual((self.turn(2)["words"], self.turn(2)["yes"]), ("no", 0))

    def test_an_admin_has_no_yes_neither_as_a_button_nor_as_a_word(self):
        task = self.comes(STEP)
        self.assertEqual(self.card(task, ADMIN).rows[:-1], [["Answer"], ["No"]])
        for data in ("auto:yes:1", "auto:yes:1:sure"):
            self.assertEqual(self.press_data(ADMIN, data, self.last(ADMIN).number), bots.NOT_YOURS)
        for word in ("yes", " Yes. ", "YES!"):
            self.press(ADMIN, "Answer")
            self.write(ADMIN, word)
            self.assertEqual(self.last(ADMIN).text, autopilot.THEIRS)
            self.assertEqual(self.store._one("SELECT COUNT(*) FROM autopilot_turns")[0], 1, word)
        self.press(ADMIN, "Answer")
        self.write(ADMIN, "Yes, but to Eve.")
        self.assertEqual((self.turn(2)["words"], self.turn(2)["yes"]), ("Yes, but to Eve.", 0))

    def test_an_admin_says_yes_to_a_question_without_a_step_and_the_owner_types_it(self):
        self.card(self.comes(QUESTION), ADMIN)
        self.press(ADMIN, "Answer")
        self.write(ADMIN, "yes")
        self.assertEqual(self.turn(2)["yes"], 0)
        self.card(self.comes(STEP))
        self.press(OWNER, "Answer")
        self.write(OWNER, "Yes.")
        self.assertEqual((self.turn(4)["words"], self.turn(4)["yes"]), ("Yes.", 1))

    def test_what_is_being_worked_can_be_stopped(self):
        task = self.asked()
        self.pilot.hand_over("acme", task, None, "page")
        self.agent.begin()
        self.assertEqual(self.card(task).rows, [["Stop"], ["Autopilot", "Menu"]])
        self.press(OWNER, "Stop")
        self.assertEqual((self.turn(1)["state"], self.last(OWNER).rows),
                         ("running", [["Yes, stop it", "No"]]))
        self.press(OWNER, "Yes, stop it")
        self.assertEqual((self.turn(1)["how"], self.changed()),
                         ("stopped", ("bot", "turn_stopped", str(task))))
        self.assertEqual(self.last(OWNER).rows, [["Have it worked again"], ["Autopilot", "Menu"]])

    def test_what_came_back_undone_is_worked_again_or_done(self):
        task = self.comes(NOT_MINE)
        shown = self.card(task)
        self.assertIn('It says why: "Somebody has to carry it."', shown.text)
        self.assertEqual(shown.rows[:-1], [["Have it worked again", "Done"]])
        self.press(OWNER, "Done")
        self.assertEqual(self.store.tasks.task("acme", task)["state"], "yours")
        self.press(OWNER, "Yes, it is done")
        self.assertEqual(self.store.tasks.task("acme", task)["why"], "done")
        self.assertIn(f"\n\nTask {task} is closed.", self.last(OWNER).text)
        self.press(OWNER, "Open again")
        self.assertEqual(self.store.tasks.task("acme", task)["state"], "yours")
        self.assertIn(f"\n\nTask {task} is not with your agent.", self.last(OWNER).text)
        self.assertEqual(self.changed()[0], "bot")

    def test_what_is_done_can_be_opened_again(self):
        shown = self.card(self.comes(DONE))
        self.assertIn(f'It did: "{DONE["what"]}"', shown.text)
        self.assertEqual(shown.rows[:-1], [["Open again"]])

    def test_of_a_reply_the_part_of_the_tasks_has_the_words_and_the_buttons(self):
        task = self.comes({"outcome": "draft", "reply": {"text": "They are in."}})
        self.assertEqual(self.card(task).rows[:-1], [["Done"]], "this bot shows no tasks")

        class Tasks(Feature):
            name = "tasks"

            def pressed(self, press):
                return Screen((f"The card of {press.data}",))
        self.bots.add(Tasks())
        self.assertEqual(self.card(task).rows[:-1], [["The reply", "Done"]])
        self.press(OWNER, "The reply")
        self.assertEqual(self.last(OWNER).text, f"The card of show:{task}")

    def test_the_order_of_what_waits_is_set(self):
        self.taking.set("acme", "by-itself", a_day=5)
        self.now += 60
        first, second = self.due(by="2026-03-20"), self.due()
        self.assertTrue(self.card(first).text.endswith(
            "\nPriority normal, size medium. To be done by Friday, 20 March."),
            self.last(OWNER).text)
        shown = self.card(second)
        self.assertTrue(shown.text.endswith("\nPriority normal, size medium."), shown.text)
        self.press(OWNER, "First")
        self.assertIn("\nPriority normal, size medium. You put it first.", self.last(OWNER).text)
        self.assertEqual(self.line_up(), [second, first])
        self.card(first)
        self.press(OWNER, "Priority and size")
        self.assertEqual(self.last(OWNER).rows, [["Urgent", "High"], ["Normal", "Low"],
                                                 ["Small", "Medium", "Large"], [f"Task {first}"]])
        self.press(OWNER, "Urgent")
        self.press(OWNER, "Priority and size")
        self.press(OWNER, "Large")
        self.assertIn("\nPriority urgent, size large.", self.last(OWNER).text)
        self.assertEqual(self.changed(), ("bot", "task_ranked", str(first)))
        self.press(OWNER, "Not for the agent")
        self.assertEqual(self.line_up(), [second])

    def test_a_press_that_comes_too_late_says_so_and_shows_how_it_stands(self):
        task = self.comes(QUESTION)
        self.card(task)
        self.pilot.answer("acme", 1, "The north one.", "page")
        self.assertIn("asks you nothing", self.press(OWNER, "Answer"))
        self.assertIn("It waits since", self.last(OWNER).text)
        self.assertEqual(self.press_data(OWNER, "auto:show:99", self.last(OWNER).number),
                         "This job has no task of that number.")
        self.assertTrue(self.last(OWNER).text.startswith("Autopilot\n"))
        for data in ("auto:stop:99:sure", "auto:work:x", "auto:nothing:1"):
            self.press_data(OWNER, data, self.last(OWNER).number)
            self.assertTrue(self.last(OWNER).text.startswith("Autopilot\n"), data)

    def test_a_task_that_is_part_of_another_one_is_shown_as_that_one(self):
        first, second = self.comes(QUESTION), self.asked()
        self.store.tasks.same("acme", second, first)
        shown = self.card(second)
        self.assertTrue(shown.text.startswith(f"acme, tasks {first} and {second}. "), shown.text)
        self.assertIn("Answer", shown.buttons)


class HaveItWorked(PilotCase):
    """The button that the part of the tasks shows at a task (`offers`), and what it does."""

    def setUp(self):
        super().setUp()
        self.number = self.asked()

    def offered(self):
        """What the card of the task has in the part that shows the tasks."""
        return [(one.text, one.data, one.of) for one in autopilot.offers(
            self.store, "acme", self.store.tasks.task("acme", self.number))]

    def test_a_task_has_one_button_by_what_the_agent_is_at_there(self):
        works, sees = f"work:{self.number}", f"show:{self.number}"
        self.assertEqual(self.offered(), [("Have it worked", works, "auto")])
        self.pilot.hand_over("acme", self.number, None, "page")
        self.assertEqual(self.offered(), [("What the agent does", sees, "auto")])
        self.agent.will(self.number, QUESTION)
        [one] = self.agent.begin()
        self.assertEqual(self.offered(), [("What the agent does", sees, "auto")])
        self.agent.end(one)
        self.assertEqual(self.offered(), [("What the agent asks", sees, "auto")])
        self.taking.keep("acme", self.number, "page")
        self.assertEqual(self.offered(), [("Have it worked again", works, "auto")])

    def test_it_has_none_where_the_autopilot_is_off_or_nothing_can_be_done(self):
        self.store.tasks.close("acme", self.number, "done", "", "page")
        self.assertEqual(self.offered(), [])
        self.store.tasks.mine("acme", self.number, "page")
        self.pilot.set("acme", on=False)
        self.assertEqual(self.offered(), [])

    def test_a_turn_that_runs_on_when_it_is_switched_off_can_be_stopped(self):
        self.pilot.hand_over("acme", self.number, None, "page")
        self.agent.begin()
        self.pilot.set("acme", on=False)
        self.assertEqual(self.offered(), [("What the agent does", f"show:{self.number}", "auto")])
        self.card(self.number)
        self.press(OWNER, "Stop")
        self.press(OWNER, "Yes, stop it")
        self.assertEqual(self.turn(1)["how"], "stopped")

    def starts(self, who=OWNER):
        self.write(who, "/menu")
        self.press_data(who, f"auto:work:{self.number}", self.last(who).number)
        return self.last(who)

    def test_it_is_asked_once_more_because_the_agent_has_every_tool(self):
        shown = self.starts(ADMIN)
        self.assertTrue(shown.text.endswith("Have your agent work it? It has every tool that it "
                                            "has in a chat with you."), shown.text)
        self.assertEqual(shown.rows, [["Yes, have it worked", "No"], ["Say something with it"]])
        self.press(ADMIN, "No")
        self.assertEqual(self.pilot.log("acme")[0]["what"], "on", "nothing was handed over")
        self.assertEqual(self.last(ADMIN).rows, [["Have it worked"], ["Autopilot", "Menu"]])

    def test_with_a_yes_the_agent_has_it(self):
        self.starts()
        self.press(OWNER, "Yes, have it worked")
        self.assertEqual((self.turn(1)["task"], self.turn(1)["way"], self.turn(1)["words"]),
                         (self.number, "bot", ""))
        self.assertIn("It waits since 14:54.", self.last(OWNER).text)

    def test_what_they_say_with_it_goes_along(self):
        self.starts()
        self.press(OWNER, "Say something with it")
        self.write(OWNER, "Week 51 alone.")
        self.assertEqual((self.turn(1)["task"], self.turn(1)["words"]),
                         (self.number, "Week 51 alone."))
        self.assertNotIn("Week 51", self.last(OWNER).text, "it was in the chat already")

    def test_where_it_is_off_that_is_refused_in_the_words_of_the_records(self):
        self.pilot.set("acme", on=False)
        self.write(OWNER, "/menu")
        notice = self.press_data(OWNER, f"auto:work:{self.number}:sure", self.last(OWNER).number)
        self.assertIn("off", notice)
        self.assertEqual(self.last(OWNER).rows, [["Autopilot", "Menu"]])


class Told(PilotCase):
    def setUp(self):
        super().setUp()
        self.store.looks.bot_tells = lambda job: self.tells
        self.tells = True

    def told(self, who=OWNER):
        """What the bot sent somebody since the last time, each with whether it had a sound."""
        self.bots.have_looked()
        before = len(self.chat(who))
        self.deliver()
        return [(shown.text, "quiet" if shown.quiet else "sound")
                for shown in self.chat(who)[before:]]

    def test_a_question_is_told_at_once_and_once_with_what_answers_it(self):
        task = self.comes(STEP)
        [(text, sound)] = self.told()
        self.assertEqual((text, sound), (self.card(task).text, "sound"))
        self.press(OWNER, "Yes, to this step")
        self.press(OWNER, "Yes, take the step")
        self.assertEqual((self.turn(2)["yes"], self.told()), (1, []))
        self.assertEqual((self.turn(1)["told"], self.turn(1)["told_at"]), ("bot", self.now))

    def test_the_admins_get_it_without_the_yes_and_nobody_else(self):
        self.comes(STEP)
        for who, buttons in ((ADMIN, ["Answer", "No", "Autopilot", "Menu"]), (READER, None),
                             (KEEPER, None)):
            self.told(who)
            self.assertEqual(list(self.last(who).buttons) if self.chat(who) else None, buttons)

    def test_where_another_place_tells_the_bot_says_nothing(self):
        self.comes(QUESTION)
        self.tells = False
        self.assertEqual((self.told(), self.turn(1)["told_at"]), ([], None))
        del self.store.looks.bot_tells
        self.assertEqual((self.told(), self.turn(1)["told_at"]), ([], None))

    def test_with_the_switch_off_nobody_gets_a_message(self):
        self.store.outbox.turn("acme", "asks", False)
        self.comes(QUESTION)
        self.assertEqual(self.told(), [])

    def test_what_came_of_the_work_has_no_sound(self):
        task = self.comes(DONE)
        [(text, sound)] = self.told()
        self.assertEqual((text, sound), (self.card(task).text, "quiet"))
        self.assertEqual(self.last(OWNER).rows[0], ["Open again"])
        self.comes(NOT_MINE)
        self.assertEqual(self.told(), [], "that stands in the list alone")

    def test_several_at_once_are_one_message(self):
        tasks = [self.comes(outcome) for outcome in (QUESTION, STEP, DONE, DONE)]
        (asks, sound), (done, quiet) = self.told()
        self.assertTrue(asks.startswith("Your agent asks you 2 things.\n"), asks)
        self.assertEqual((sound, quiet), ("sound", "quiet"))
        self.assertTrue(done.startswith("Since the last message:\n"), done)
        self.assertEqual([task in tasks[:2] for task in tasks if f"{task}  Ben" in asks],
                         [True, True])
        self.press(OWNER, f"{tasks[1]} Ben Sample")
        self.assertIn(STEP["question"], self.chat(OWNER)[-2].text)

    def test_a_message_lists_eight_and_says_how_many_more(self):
        for _ in range(autopilot.PAGE + 2):
            self.comes(DONE)
        [(text, _)] = self.told()
        self.assertEqual((text.count("Your agent did it"), text.splitlines()[-1]),
                         (autopilot.PAGE, "and 2 more"))

    def test_the_fourth_within_three_minutes_waits_and_goes_with_the_next(self):
        self.now += HOUR
        for number in range(5):
            self.comes(QUESTION)
            self.now -= 59          # a second later, and not a minute
            self.assertEqual(len(self.told()), int(number < 3))
        self.now += 180
        [(text, _)] = self.told()
        self.assertIn("asks you 2 things", text)

    def test_that_nothing_begins_is_told_once(self):
        self.pilot.hand_over("acme", self.asked(), None, "page")
        self.pilot.rest("acme", "no_credit")
        [(text, sound)] = self.told()
        self.assertEqual((text, sound), (
            "The plan or the credit of your agent's model is used up, so one task waits. JobOS "
            "tries again at 15:54.", "sound"))
        self.assertEqual((self.last(OWNER).rows, self.told()), ([["Autopilot", "Menu"]], []))

    def test_what_was_there_before_the_bot_is_not_told(self):
        self.comes(QUESTION)
        self.now += 60
        with self.store.transaction() as db:
            db.execute("UPDATE bots SET connected_at = ?", (self.now,))
        self.assertEqual(self.told(), [])
        self.comes(QUESTION)
        self.assertEqual(len(self.told()), 1)

    def test_of_a_job_that_has_it_off_nothing_is_told(self):
        self.comes(QUESTION)
        self.pilot.set("acme", on=False)
        self.assertEqual(self.told(), [])


class OnAServer(unittest.TestCase):
    def test_a_server_has_it_in_its_bots(self):
        home, stop, taken = tempfile.TemporaryDirectory(), threading.Event(), []
        self.addCleanup(files.patiently, home.cleanup)
        stop.set()      # it starts, and ends at once
        take = bots.Bots.add
        with mock.patch.object(bots.Bots, "add", lambda its, *parts: (taken.extend(parts),
                                                                      take(its, *parts))):
            run.serve(paths.prepare(paths.dirs({"JOBOS_HOME": home.name})), "127.0.0.1:0",
                      stop=stop)
        self.assertEqual([type(one) for one in taken if one.name == "auto"],
                         [autopilot.Autopilot])


if __name__ == "__main__":
    unittest.main()
