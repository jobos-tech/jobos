"""The tasks that a person hands to their agent on the page of JobOS: the requests that the page may
make for that, asked of a real listener, and what its view of a task shows of them in a headless
Chrome. No agent runs: `tests/autopilot_case.py` plays it.

Where no Chrome is found, or the one found does not start, the tests of the view are skipped.
"""

import unittest
from unittest import mock

from tests.autopilot_case import DONE, INSTRUCTIONS, Agent
from tests.page_replies_case import NORTH, Replied
from tests.test_page_browser import chrome
from tests.test_page_changes import PageCase
from tests.test_page_tasks_looks import PASSING
from tests.test_page_tasks_word import SAYING
from tests.test_server_tasks_api import OWNER

PILOT = "/v1/owner/jobs/acme/autopilot"
STEP = {"outcome": "needs", "question": "May I send Ada the sheet?", "hangs": "She waits for it.",
        "step": "Send Ada the <b>sheet</b> by mail."}
NEEDS = {"outcome": "needs", "question": "How does it go to her?"}


class Requests(PageCase):
    def setUp(self):
        super().setUp()
        self.autopilot = self.store.autopilot
        self.autopilot.set("acme", on=True, instructions=INSTRUCTIONS, folder=str(self.root))
        self.agent = Agent(self.store, self.root)

    def sends(self, what, body, status=200, **more):
        """What the page is answered to one of the three changes."""
        given = {"token": self.key, "headers": self.own, **more}
        found, answer = self.ask("POST", f"{PILOT}/{what}", body, **given)
        self.assertEqual(found, status, answer)
        return answer if status == 200 else answer["error"]

    def rows(self):
        return [tuple(row) for row in self.store._all("SELECT * FROM autopilot_turns")]

    def test_a_task_is_handed_over_answered_and_stopped(self):
        with mock.patch.object(self.service, "waking") as waking:
            turn = self.sends("work", {"task": self.task, "words": "Week 51."})["turn"]
            self.assertEqual((turn["task"], turn["state"], turn["words"], turn["way"]),
                             (self.task, "waits", "Week 51.", "page"))
            waking.wake.assert_called_once_with()
        self.agent.will(self.task, STEP)
        self.agent.work()
        yes = self.sends("answer", {"turn": turn["turn"], "words": "yes"})["turn"]
        self.assertEqual((yes["answers"], yes["yes"], yes["way"]), (turn["turn"], True, "page"))
        stopped = self.sends("stop", {"turn": yes["turn"]})["turn"]
        self.assertEqual((stopped["how"], self.tasks.task("acme", self.task)["state"]),
                         ("stopped", "yours"))
        self.assertEqual([(line["way"], line["what"]) for line in
                          self.store.changes.listed("acme", 3)], [
            ("page", "turn_stopped"), ("page", "turn_answered"), ("page", "task_handed")])

    def over(self, turn, status=200, **more):
        """What the plugin in the agent is told of whether a turn goes on."""
        found, answer = self.ask("GET", f"{PILOT}/turn/{turn}", **{"token": OWNER, **more})
        self.assertEqual(found, status, answer)
        return answer.get("over")

    def test_the_plugin_is_told_whether_a_turn_goes_on(self):
        turn = self.sends("work", {"task": self.task})["turn"]["turn"]
        self.assertEqual(self.over(turn), "waits")
        [begun] = self.agent.begin()
        self.assertEqual((begun.turn, self.over(turn)), (turn, ""))
        self.sends("stop", {"turn": turn})
        self.assertEqual(self.over(turn), "stopped")
        self.over(turn + 1, 404)
        self.over(turn, 403, token=self.key, headers=self.own)

    def test_a_program_of_the_owner_does_the_same(self):
        turn = self.sends("work", {"task": self.task}, token=OWNER, headers=None)["turn"]
        self.assertEqual((turn["words"], turn["way"]), ("", "program"))

    def test_while_the_switch_is_off_nothing_is_handed_over_and_nothing_answered(self):
        """What the agent is at can still be stopped."""
        turn = self.sends("work", {"task": self.task})["turn"]["turn"]
        self.agent.will(self.task, STEP)
        self.agent.work()
        other = self.filed(6)
        runs = self.sends("work", {"task": other})["turn"]["turn"]
        self.agent.begin()
        self.autopilot.set("acme", on=False)
        before = self.rows()
        self.assertEqual(self.sends("work", {"task": self.filed(7)}, 409), "off")
        self.assertEqual(self.sends("answer", {"turn": turn, "words": "yes"}, 409), "off")
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.sends("stop", {"turn": runs})["turn"]["how"], "stopped")

    def test_a_key_that_only_reads_changes_none_of_it(self):
        turn = self.autopilot.hand_over("acme", self.task, None, "command")
        before = self.rows()
        for what, body in (("work", {"task": self.filed(6)}), ("stop", {"turn": turn}),
                           ("answer", {"turn": turn, "words": "yes"})):
            with self.subTest(what=what):
                self.assertEqual(self.sends(what, body, 403, token=self.looking()), "read_only")
        self.assertEqual(self.rows(), before)

    def test_the_page_has_no_way_to_the_switch_the_instructions_and_the_folder(self):
        before = self.autopilot.settings("acme")
        for body in ({"on": True}, {"instructions": "Send it."}, {"folder": "/"}):
            for path in (PILOT, f"{PILOT}/set", f"{PILOT}/on"):
                with self.subTest(path=path, body=body):
                    self.refused((403, "page_reads"), "POST", path, body, token=self.key,
                                 headers=self.own)
                    self.refused((404, "not_found"), "POST", path, body)
            self.assertEqual(self.sends("work", {"task": self.task, **body}, 403), "page_sends")
        self.assertEqual(self.autopilot.settings("acme"), before)

    def test_what_names_no_task_and_no_turn_is_refused(self):
        for task in (None, "1", [1], 1.0, True):
            with self.subTest(task=task):
                self.assertEqual(self.sends("work", {"task": task}, 400), "bad_request")
        self.assertEqual(self.sends("work", {"task": 99}, 404), "no_task")
        for turn in (None, [1], 99, True):
            with self.subTest(turn=turn):
                self.assertEqual(self.sends("stop", {"turn": turn}, 404), "no_turn")
        self.assertEqual(self.sends("work", {"task": self.task, "way": "bot"}, 400, token=OWNER),
                         "bad_request")

    def test_a_task_is_told_with_its_turn_and_what_can_be_done(self):
        def told():
            return self.ask("GET", f"/v1/owner/jobs/acme/tasks/{self.task}", token=self.key,
                            headers=self.own)[1]["task"].get("autopilot")
        self.assertEqual(told(), {"turn": None, "can": ["work"]})
        turn = self.sends("work", {"task": self.task})["turn"]
        self.assertEqual(told(), {"turn": turn, "can": ["stop"]})
        self.sends("stop", {"turn": turn["turn"]})
        self.autopilot.set("acme", on=False)
        self.assertEqual((told()["turn"]["how"], told()["can"]), ("stopped", []))


class Piloted(Replied):
    """A job whose autopilot is on, with a task of a colleague."""

    @classmethod
    def filed(cls):
        cls.task = cls.ask(5, "Can you count the shelves?", title="Ben Sample")
        cls.agent = Agent(cls.store, cls.store.path.parent)
        cls.store.autopilot.set("acme", on=True, instructions=INSTRUCTIONS,
                                folder=str(cls.store.path.parent))

    @classmethod
    def ends(cls, outcome):
        """The agent of the last turn that began stores this, and its program ends."""
        cls.agent.will(cls.task, outcome)
        cls.agent.end(cls.agent.begun[-1])


SEES = SAYING + PASSING + """
    /* What stands in the place of the agent's work at a task: each sentence and label, the words of
       the agent and of the person, and the buttons that are in sight. */
    function turns(number) {
      const block = item(number).querySelector(".turns");
      return !block ? null : {
        says: texts(block.querySelectorAll("p:not(.hint, .controls, .trouble, .words)")),
        words: texts(block.querySelectorAll(".words")),
        hint: texts(block.querySelectorAll(".hint")), bold: block.querySelectorAll("b").length,
        buttons: texts(block.querySelectorAll("button")),
        trouble: texts(block.querySelectorAll(".trouble")).filter(Boolean) };
    }
"""


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OnThePage(Piloted):
    """A task from the hand-over to its end, as the person sees it who has it open."""

    STEPS = SEES + """
    await open(<task>);
    seen.before = turns(<task>);
    await press(button(<task>, "Have it worked"));
    const adds = item(<task>).querySelector("#adds-<task>");
    seen.form = [adds.labels[0].textContent, document.activeElement === adds, sent.length];
    type(adds, "Week <b>51</b> alone.");
    await press(button(<task>, "Hand it over"));
    seen.waits = [turns(<task>), sent.splice(0), one("#copied").textContent];

    await change();
    await again();
    seen.runs = turns(<task>);

    await change();
    await again();
    seen.asks = turns(<task>);
    await press(button(<task>, "Answer"));
    seen.empty = [turns(<task>).trouble, sent.splice(0)];
    await press(button(<task>, "Yes, to this step"));
    seen.sure = [button(<task>, "Yes, to this step").textContent, sent.length];
    await press(button(<task>, "Yes, to this step"));
    seen.yes = [turns(<task>), sent.splice(0), one("#copied").textContent];

    await change();
    await again();
    seen.words = turns(<task>);
    type(item(<task>).querySelector("#answer-<task>"), "By <i>mail</i>.");
    await press(button(<task>, "Answer"));
    seen.words = [seen.words, sent.splice(0), turns(<task>).words];

    await change();
    await again();
    seen.done = turns(<task>);
    """

    @classmethod
    def filed(cls):
        super().filed()
        cls.changes = iter((
            cls.agent.begin, lambda: cls.ends(STEP), lambda: (cls.agent.begin(), cls.ends(NEEDS)),
            lambda: (cls.agent.begin(), cls.ends({**DONE, "see": ["/home/ada/a.ods", "/b"]}))))

    def test_a_task_can_be_handed_over_with_words(self):
        """The words are the person's own and are shown as they typed them."""
        self.assertEqual(self.seen["before"], {
            "says": [], "words": [], "hint": [], "bold": 0, "buttons": ["Have it worked"],
            "trouble": []})
        self.assertEqual(self.seen["form"], ["What you want to say with it, if anything", True, 0])
        waits, sent, aloud = self.seen["waits"]
        self.assertEqual(sent, [["autopilot/work", {"task": self.task,
                                                    "words": "Week <b>51</b> alone."}]])
        self.assertRegex(waits["says"][0], r"^It waits since \d\d:\d\d\.$")
        self.assertEqual((waits["says"][1:], waits["words"], waits["bold"], waits["buttons"]),
                         (["You said with it:"], ["Week <b>51</b> alone."], 0, ["Stop"]))
        self.assertEqual(aloud, f"Your agent has task {self.task} now.")

    def test_while_the_agent_has_it_the_person_reads_since_when_and_can_stop_it(self):
        runs = self.seen["runs"]
        self.assertRegex(runs["says"][0], r"^Your agent has it since \d\d:\d\d\.$")
        self.assertEqual(runs["buttons"], ["Stop"])
        self.assertRegex(runs["hint"][0], f"^Its chat in Hermes: JobOS acme, task {self.task}, ")

    def test_a_question_has_a_field_for_the_answer_and_a_yes_is_asked_for_twice(self):
        asks = self.seen["asks"]
        self.assertRegex(asks["says"][0], r"^Your agent asks you something \(\d\d:\d\d\)\.$")
        self.assertEqual(asks["says"][1:], ["You said with it:", "It asks:", "What hangs on it:",
                                            "It asks for your yes to this step:"])
        self.assertEqual(asks["words"][1:], [STEP["question"], STEP["hangs"], STEP["step"]])
        self.assertEqual((asks["bold"], asks["buttons"]),
                         (0, ["Answer", "Yes, to this step", "No"]))
        self.assertEqual(self.seen["empty"], [
            ["The server answered: An answer has a word at least."],
            [["autopilot/answer", {"turn": 1, "words": ""}]]])
        self.assertEqual(self.seen["sure"], ["Yes, to this step?", 0])
        yes, sent, aloud = self.seen["yes"]
        self.assertEqual(sent, [["autopilot/answer", {"turn": 1, "words": "yes"}]])
        self.assertEqual((yes["words"], yes["buttons"]), (["yes"], ["Stop"]))
        self.assertEqual(aloud, "Your answer goes to your agent.")

    def test_a_question_without_a_step_is_answered_in_words_alone(self):
        asks, sent, words = self.seen["words"]
        self.assertRegex(asks["says"][0], r"\)\. It did not say that it took the step to which you "
                                          r"said yes\.$")
        self.assertEqual((asks["words"], asks["buttons"]), (["yes", NEEDS["question"]], ["Answer"]))
        self.assertEqual(sent, [["autopilot/answer", {"turn": 2, "words": "By <i>mail</i>."}]])
        self.assertEqual(words, ["By <i>mail</i>."])

    def test_what_was_done_is_said_with_its_places(self):
        done = self.seen["done"]
        self.assertRegex(done["says"][0], r"^Your agent did it \(\d\d:\d\d\)\.$")
        self.assertEqual(done["says"][1:], ["You answered:", "It did:", "Look at it in:"])
        self.assertEqual((done["words"][1:], done["buttons"]),
                         ([DONE["what"], "/home/ada/a.ods", "/b"], []))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WordsBesideAButton(Piloted):
    """The person has typed into the field for the answer, and presses a button beside it."""

    STEPS = SEES + """
    await open(<task>);
    const answer = item(<task>).querySelector("#answer-<task>");
    type(answer, "To Eve <i>alone</i>.");
    await press(button(<task>, "Yes, to this step"));
    await press(button(<task>, "Yes, to this step"));
    seen.yes = [turns(<task>).trouble, sent.splice(0), answer.value];
    await press(button(<task>, "No"));
    seen.no = [sent.splice(0), turns(<task>).words, turns(<task>).trouble];
    await change();
    await again();
    await press(button(<task>, "No"));
    seen.bare = sent.splice(0);
    """

    @classmethod
    def filed(cls):
        super().filed()
        cls.store.autopilot.hand_over("acme", cls.task, None, "command")
        cls.agent.begin()
        cls.ends(STEP)
        cls.changes = iter((lambda: (cls.agent.begin(), cls.ends(STEP)),))

    def test_a_yes_is_not_sent_while_words_stand_there_that_the_agent_would_not_read(self):
        self.assertEqual(self.seen["yes"], [
            ["Your agent would not read what you typed with a yes. Choose Answer to send it, or "
             "empty the field."], [], "To Eve <i>alone</i>."])

    def test_a_no_takes_them_along(self):
        self.assertEqual(self.seen["no"], [
            [["autopilot/answer", {"turn": 1, "words": "No. To Eve <i>alone</i>."}]],
            ["No. To Eve <i>alone</i>."], []])
        self.assertEqual(self.seen["bare"], [["autopilot/answer", {"turn": 2, "words": "no"}]])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Stopped(Piloted):
    """The person stops the agent, and has the switch turned off by a command."""

    STEPS = SEES + """
    await change();
    await again();
    await open(<task>);
    await press(button(<task>, "Stop"));
    seen.sure = [button(<task>, "Stop").textContent, sent.length];
    await press(button(<task>, "Stop"));
    seen.stopped = [turns(<task>), sent.splice(0), one("#copied").textContent];
    await change();
    await press(button(<task>, "Have it worked"));
    await press(button(<task>, "Hand it over"));
    seen.off = turns(<task>);
    await open(<other>);
    seen.other = turns(<other>);
    """

    @classmethod
    def filed(cls):
        super().filed()
        cls.other = cls.ask(6, "And the returns?", "Dee Sample", "19:dee@thread.v2", "Dee Sample")
        cls.changes = iter((
            lambda: cls.store.autopilot.hand_over("acme", cls.task, None, "command"),
            lambda: cls.store.autopilot.set("acme", on=False)))

    def test_the_task_is_the_persons_again_and_can_be_handed_over_once_more(self):
        self.assertEqual(self.seen["sure"], ["Stop?", 0])
        stopped, sent, aloud = self.seen["stopped"]
        self.assertEqual(sent, [["autopilot/stop", {"turn": 1}]])
        self.assertRegex(stopped["says"][0], r"^It was stopped \(\d\d:\d\d\)\.$")
        self.assertEqual(stopped["buttons"], ["Have it worked"])
        self.assertEqual(aloud, f"Task {self.task} is yours again.")

    def test_once_the_switch_is_off_the_page_offers_nothing_more_and_says_why(self):
        off = self.seen["off"]
        self.assertEqual(off["buttons"], [])
        self.assertIn("The autopilot of acme is off", off["trouble"][0])
        self.assertIsNone(self.seen["other"], "no agent was at that task")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OnlyLooked(Piloted):
    """The same on a page that only reads."""

    READ_ONLY = True
    STEPS = SEES + """
    await open(<task>);
    seen.asks = turns(<task>);
    """

    @classmethod
    def filed(cls):
        super().filed()
        cls.store.autopilot.hand_over("acme", cls.task, None, "command")
        cls.agent.begin()
        cls.ends(STEP)

    def test_it_says_how_it_stands_and_has_no_button(self):
        asks = self.seen["asks"]
        self.assertRegex(asks["says"][0], r"^Your agent asks you something \(\d\d:\d\d\)\.$")
        self.assertEqual((asks["words"][0], asks["buttons"]), (STEP["question"], []))


if __name__ == "__main__":
    unittest.main()
