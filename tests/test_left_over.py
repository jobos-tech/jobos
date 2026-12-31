"""What an agent left over of a task, as tasks (`jobos.server.left_over`): whose they are, where
they are worked, how often the agent looks again by itself, and how the words go."""

import unittest

from jobos.server import autopilot, clock, forgetting, left_over
from jobos.server.workstreams import ADDS, Choice
from tests import rests_case
from tests.autopilot_case import DONE, INSTRUCTIONS, Agent
from tests.test_later import NOW, moment
from tests.workstreams_case import ALONE, DAY, REPORT, WorkstreamsCase

LINE = "Ask Ben for the numbers of December."
LINES = ("Count the stock on 4 January.", "Ask Ida who has the second key.",
         "The forklift is booked for 12 January.")


class LeftCase(WorkstreamsCase):
    def setUp(self):
        super().setUp()
        self.clock.now = NOW        # Thursday, 12:00 by UTC

    def leaves(self, *lines, choice=REPORT, **more):
        """A task that the agent does and of which it leaves these lines over. -> its number, and
        the numbers of the tasks that were made of them."""
        task, _ = self.given(choice, outcome={**DONE, "left": list(lines), **more})
        before = self.newest()
        self.agent.work()
        return task, list(range(before + 1, self.newest() + 1))

    def newest(self):
        return self.store._one("SELECT MAX(id) FROM tasks")[0]

    @staticmethod
    def again(days, what="Look whether the sheet is there."):
        """A line that the agent looks at again so many days after `NOW`."""
        at = clock.by_zone("acme", "UTC").at(moment(2026, 12, 31, 9) + days * DAY)
        return {"what": what, "at": f"{at:%Y-%m-%d %H:%M} UTC"}

    def runs(self, outcome):
        """Every task that the agent works from now on, day after day, where each ends like this.
        -> their numbers."""
        found = []
        for day in range(1, 12):
            self.clock.now = NOW + day * DAY
            for task in range(1, self.newest() + 2):
                self.agent.will(task, outcome(day))
            found += [one.task for one in self.agent.work()]
        return found


class Filed(LeftCase):
    def test_each_line_is_a_task_of_the_person_in_the_same_workstream(self):
        task, left = self.leaves(LINE, "Count the boxes.")
        self.assertEqual(len(left), 2)
        for number, words in zip(left, (LINE, "Count the boxes.")):
            told = self.tasks.task("acme", number)
            self.assertEqual((told["state"], told["author"], told["text"], told["asked"]["text"]),
                             ("yours", f"Left over from task {task}", words, words))
            self.assertEqual(self.place(number), (1, "past"))
        self.assertEqual(self.agent.begin(), [], "they are the person's until they hand one over")
        self.assertEqual(self.workstreams.asks("acme"), [])

    def test_one_that_is_handed_over_is_worked_in_the_same_chat(self):
        """Also where that is the chat of the one task alone."""
        for choice in (REPORT, ALONE):
            with self.subTest(choice=choice.kind):
                task, [left] = self.leaves(LINE, choice=choice)
                chat = self.agent.begun[-1].chat
                turn = self.autopilot.hand_over("acme", left, "Now, please.", "page")
                self.assertEqual(self.workstreams.asks("acme"), [])
                [one] = self.agent.begin()
                self.assertEqual((one.turn, one.chat), (turn, chat))
                self.assertIn(f"> Task {left}, left over from task {task}, ",
                              self.agent.texts[turn])
                self.agent.end(one)

    def test_what_has_no_words_is_no_task(self):
        self.assertEqual(self.leaves("", " ")[1], [])
        self.assertEqual(self.leaves()[1], [])

    def test_an_outcome_that_is_refused_leaves_nothing(self):
        task, turn = self.given(REPORT)
        [one] = self.agent.begin()
        for left in ([LINE] * 4, ["x" * 201], [{"what": LINE, "at": "2026-12-01 09:00 UTC"}]):
            before = self.newest()
            self.assertEqual(self.agent.store_it(one, outcome={**DONE, "left": left}).status, 400)
            self.assertEqual(self.newest(), before)

    def test_a_reply_goes_with_it(self):
        task, [left] = self.leaves(LINE, reply={"text": "It is in the sheet."})
        self.assertEqual((self.state(task), self.state(left)), ("ready", "yours"))

    def test_the_log_says_it_without_a_word_of_the_agent(self):
        task, [left] = self.leaves(LINE)
        said = [line["says"] for line in self.autopilot.log("acme") if line["task"] == left]
        self.assertCountEqual(said, [f"Has its place: it stays where task {task} was.",
                                     f"Left over: your agent left it over from task {task}."])


class Again(LeftCase):
    """A line with a time."""

    def test_the_agent_looks_again_at_that_time_without_being_asked(self):
        task, [left] = self.leaves(self.again(7))
        self.assertEqual((self.state(left), self.agent.begin()), ("working", []))
        [later] = self.store.later.told("acme")
        self.assertEqual((later["task"], later["at"], later["who"]),
                         (left, moment(2027, 1, 7, 9), "agent"))
        [waits] = self.autopilot.told("acme")["working"]
        self.assertEqual(waits["held"],
                         "your agent looks again on Thursday 2027-01-07 09:00 UTC")
        self.clock.now = later["at"]
        [one] = self.agent.begin()
        self.assertEqual((one.task, one.chat), (left, self.chat(1)))
        self.assertIn("> Look whether the sheet is there.", self.agent.texts[one.turn])
        self.assertIn(autopilot.AGAIN, self.agent.texts[one.turn])
        self.assertNotIn(autopilot.BEFORE, self.agent.texts[one.turn])

    def test_the_time_stands_with_the_line_and_not_in_the_task(self):
        task, [left] = self.leaves(self.again(7))
        self.assertEqual(self.tasks.task("acme", left)["text"], "Look whether the sheet is there.")
        [came] = self.autopilot.told("acme")["came"]
        self.assertEqual((came["task"], came["left"]), (
            task, ["Look whether the sheet is there. (Thursday 2027-01-07 09:00 UTC)"]))

    def test_it_does_so_three_times_in_a_row_and_then_asks(self):
        task, [first] = self.leaves(self.again(1))
        done = self.runs(lambda day: {**DONE, "left": [self.again(day + 1)]})
        self.assertEqual(done, [first, first + 1, first + 2])
        asks = self.tasks.task("acme", first + 3)
        self.assertEqual((asks["state"], asks["to_do"]), (
            "yours", "Say whether your agent is to look again on Monday 2027-01-04 09:00 UTC. It "
                     "has done so 3 times by itself."))
        # With the word of the person it goes on, as often as before.
        self.store.later.hand_over("acme", first + 3, None, "2027-01-20 09:00", "page")
        self.clock.now = moment(2027, 1, 20, 9)
        self.agent.will(first + 3, {**DONE, "left": [self.again(21)]})
        self.agent.work()
        self.assertEqual(self.state(first + 4), "working")

    def test_several_lines_of_one_task_count_together(self):
        """Each could leave over three more otherwise. One without a time is none that it looks
        at."""
        _, [*left] = self.leaves(LINE, self.again(1), self.again(1))
        self.assertEqual([self.state(task) for task in left], ["yours", "working", "working"])
        self.agent.will(left[1], {**DONE, "left": [self.again(2), self.again(2)]})
        self.clock.now = NOW + DAY
        self.agent.work()
        self.assertEqual([self.state(left[2] + more) for more in (1, 2)], ["working", "yours"])
        self.clock.now = NOW
        lines = [self.again(1, f"Look at sheet {number}.") for number in range(3)]
        _, left = self.leaves(*lines, choice=self.there(1))
        self.assertEqual([self.state(task) for task in left], ["working"] * 3)
        for task in range(1, left[0]):
            if self.state(task) != "closed":
                self.tasks.close("acme", task, "dismissed")
        done = self.runs(lambda day: {**DONE, "left": [self.again(day + 1)]})
        self.assertEqual(done, left)
        self.assertEqual([self.state(task + 3) for task in left], ["yours"] * 3)

    def test_an_answer_of_the_person_begins_the_count_anew(self):
        _, [first] = self.leaves(self.again(1))
        for day in (1, 2):
            self.clock.now = NOW + day * DAY
            self.agent.will(self.newest(), {**DONE, "left": [self.again(day + 1)]})
            self.agent.work()
        third = self.newest()
        self.clock.now = NOW + 3 * DAY
        self.agent.will(third, {"outcome": "needs", "question": "Is it the one of December?"})
        [asked] = self.agent.work()
        self.agent.will(third, {**DONE, "left": [self.again(4)]})
        self.autopilot.answer("acme", asked.turn, "It is.", "page")
        self.agent.work()
        self.assertEqual(self.state(self.newest()), "working")
        self.assertEqual(self.tasks.task("acme", self.newest())["to_do"], "")

    def test_one_that_is_not_needed_is_closed_and_worked_by_nobody(self):
        _, [left] = self.leaves(self.again(1))
        self.tasks.close("acme", left, "dismissed", way="command")
        self.clock.now = NOW + 2 * DAY
        self.assertEqual((self.agent.begin(), self.state(left)), ([], "closed"))

    def test_the_person_can_take_it_or_have_it_at_once(self):
        _, [left] = self.leaves(self.again(7))
        self.store.later.now("acme", left, "page")
        self.assertEqual([one.task for one in self.agent.work()], [left])
        _, [left] = self.leaves(self.again(7), choice=self.there(1))
        self.tasks.mine("acme", left, "page")
        self.clock.now = NOW + 8 * DAY
        self.assertEqual((self.agent.begin(), self.state(left)), ([], "yours"))

    def test_a_line_without_words_takes_no_time_from_the_others_and_gives_them_none(self):
        """A model fills in a list with an empty line, and that line can have a time too."""
        look = self.again(7)
        for blank in ("", " ", None, "\u2067\u2069", {"what": " ", "at": look["at"]}):
            with self.subTest(blank=blank):
                _, left = self.leaves(blank, look, LINE, choice=self.there(1) if self.streams()
                                      else REPORT)
                self.assertEqual([(self.tasks.task("acme", one)["text"], self.state(one))
                                  for one in left], [(look["what"], "working"), (LINE, "yours")])
                self.assertEqual([one["at"] for one in self.store.later.told("acme")
                                  if one["task"] == left[0]], [moment(2027, 1, 7, 9)])


class Repeated(LeftCase):
    """Somebody asks about a task again, and what the agent says then names what was left over
    before."""

    def follows(self, task, *lines, leads=False, takes=0):
        """A message about the task, after which the agent leaves these lines over, so many seconds
        later as it `takes`. It adds to the task, or with `leads` a look says that it asks for the
        same, and the task is a part of it then. -> the words of the tasks that were made of the
        lines."""
        self.clock.now += 60
        outcome = {**DONE, "left": list(lines)}
        if leads:
            again, _ = self.given(self.there(1), "Did you get to it?", outcome=outcome)
            with self.store.transaction() as db:
                self.tasks.join(db, again, [task], self.clock.now)
        else:
            self.given(Choice(ADDS, number=task, reason="It asks about that."), "And, is it done?")
            self.agent.will(task, outcome)
            self.store.additions.look()
        before = self.newest()
        [one] = self.agent.begin()
        self.assertEqual(one.task, before if leads else task)
        self.clock.now += takes
        self.agent.end(one)
        return [self.tasks.task("acme", number)["text"]
                for number in range(before + 1, self.newest() + 1)]

    def test_what_is_named_again_is_on_the_list_once(self):
        for leads in (False, True):
            with self.subTest(leads=leads):
                task, left = self.leaves(*LINES, choice=self.there(1) if leads else REPORT)
                self.assertEqual(self.follows(task, *LINES, leads=leads), [])
                self.assertEqual([self.state(one) for one in left], ["yours"] * 3)
                said = [line["what"] for line in self.autopilot.log("acme") if line["task"] in left]
                self.assertEqual(said.count("left_over"), 3)

    def test_what_is_new_among_it_is_filed(self):
        task, _ = self.leaves(*LINES[:2])
        self.assertEqual(self.follows(task, LINES[0], LINES[2], LINES[1]), [LINES[2]])

    def test_what_the_person_closed_does_not_come_back(self):
        task, left = self.leaves(*LINES)
        for one, why in zip(left, ("dismissed", "done")):
            self.tasks.close("acme", one, why, way="command")
        self.assertEqual(self.follows(task, *LINES), [])

    def test_spaces_capitals_and_a_full_stop_at_the_end_do_not_count(self):
        task, _ = self.leaves("Ask Ida who has the second key.")
        for words in ("ask Ida  who has the second KEY", "Ask Ida who has the second key ."):
            self.assertEqual(self.follows(task, words), [], words)
        for words in ("Ask Ida, who has the second key.", "Ask Ida who has the key."):
            self.assertEqual(self.follows(task, words), [words])

    def test_the_same_words_are_left_over_of_another_task_as_well(self):
        for line in (LINE, self.again(7)):
            for choice in (REPORT if line == LINE else self.there(1), self.there(1)):
                self.assertEqual(len(self.leaves(line, choice=choice)[1]), 1)

    def test_one_whose_words_are_gone_is_compared_with_nothing(self):
        task, [left] = self.leaves(LINE)
        forgetting.forget_words(self.store, "acme", left, NOW, "page")
        self.assertEqual(self.follows(task, LINE, "."), [LINE, "."])

    def looks(self):
        """What waits for its time: the task, how many days after `NOW` it is due, and who says
        so."""
        return [(one["task"], (one["at"] - moment(2026, 12, 31, 9)) / DAY, one["who"])
                for one in self.store.later.told("acme")]

    def test_a_look_that_waits_gets_the_time_that_the_agent_said_last(self):
        """It has just told somebody when it looks. Thursday becomes Monday, and the other way
        round."""
        for first, then, says in ((7, 4, "Monday 2027-01-04"), (4, 7, "Thursday 2027-01-07")):
            with self.subTest(says=says):
                self.clock.now = NOW
                task, [left] = self.leaves(self.again(first), choice=self.there(1)
                                           if self.streams() else REPORT)
                self.assertEqual(self.agent.begin(), [])
                self.assertEqual(self.follows(task, self.again(then)), [])
                self.assertEqual(self.looks(), [(left, then, "agent")])
                at = moment(2026, 12, 31, 9) + then * DAY
                for self.clock.now, begins in ((at - 1, []), (at, [left])):
                    self.assertEqual([one.task for one in self.agent.work()], begins)
                self.assertIn(f"Held back: your agent looks again on {says} 09:00 UTC.", [
                    line["says"] for line in self.autopilot.log("acme") if line["task"] == left])

    def test_a_look_at_something_else_keeps_its_time(self):
        task, [sheet, key] = self.leaves(self.again(7), self.again(8, "Look for the key."))
        self.assertEqual(self.follows(task, self.again(4, "Look for the key.")), [])
        self.assertEqual(self.looks(), [(key, 4, "agent"), (sheet, 7, "agent")])

    def test_the_time_that_the_person_gave_to_a_look_stays(self):
        task, [left] = self.leaves(self.again(7))
        self.store.later.hand_over("acme", left, None, "2027-01-20 09:00", "page")
        self.assertEqual(self.follows(task, self.again(4), self.again(8)), [])
        self.assertEqual(self.looks(), [(left, 20, "you")])

    def test_the_same_words_without_a_time_leave_a_look_as_it_is(self):
        task, [left] = self.leaves(self.again(7))
        self.assertEqual(self.follows(task, self.again(7)["what"]), [])
        self.assertEqual(self.looks(), [(left, 7, "agent")])

    def test_two_looks_of_one_outcome_are_two(self):
        """One that waits takes the time of one line, and the next line is another look."""
        task, [left] = self.leaves(self.again(7))
        self.assertEqual(self.follows(task, self.again(4), self.again(8)), [self.again(8)["what"]])
        self.assertEqual(self.looks(), [(left, 4, "agent"), (self.newest(), 8, "agent")])
        self.assertEqual(self.follows(task, self.again(5), self.again(9)), [])
        self.assertEqual([days for _, days, _ in self.looks()], [5, 9])

    def test_a_look_whose_time_has_come_meanwhile_is_not_put_off(self):
        """It waits for its turn by then and for no time."""
        task, [left] = self.leaves(self.again(1))
        self.assertEqual(self.follows(task, self.again(4), takes=DAY), [self.again(4)["what"]])
        self.assertEqual(self.looks(), [(self.newest(), 4, "agent")])
        self.assertEqual([one.task for one in self.agent.work()], [left])

    def test_another_time_is_none_of_the_three(self):
        """No look has run by it."""
        task, [left] = self.leaves(self.again(7))
        self.assertEqual(self.follows(task, self.again(1)), [])
        done = self.runs(lambda day: {**DONE, "left": [self.again(day + 1)]})
        self.assertEqual(done, [left, left + 2, left + 3])
        self.assertEqual(self.state(left + 4), "yours")

    def test_it_is_planned_again_after_it_ran_or_where_the_person_has_it(self):
        def ran(left):
            self.clock.now = NOW + 7 * DAY
            self.assertEqual([one.task for one in self.agent.work()], [left])

        for ends in (ran, lambda left: self.tasks.close("acme", left, "dismissed", way="command"),
                     lambda left: self.tasks.mine("acme", left, "page")):
            self.clock.now = NOW
            task, [left] = self.leaves(self.again(7), choice=self.there(1) if self.streams()
                                       else REPORT)
            ends(left)
            self.assertEqual(self.follows(task, self.again(14)), [self.again(14)["what"]])
            self.assertEqual(self.state(self.newest()), "working")

    def test_a_look_is_planned_beside_the_same_words_that_wait_for_the_person(self):
        task, _ = self.leaves(LINE)
        self.assertEqual(self.follows(task, self.again(7, LINE)), [LINE])


class Forgotten(LeftCase):
    """The words are the agent's, made of what the task had."""

    def words(self, task):
        return self.tasks.task("acme", task)["text"]

    def test_they_go_at_the_persons_word_and_with_the_age_of_the_task_itself(self):
        task, [left] = self.leaves(LINE)
        forgetting.forget_words(self.store, "acme", task, NOW, "page")
        self.assertEqual(self.words(left), LINE, "it is a task of its own")
        self.tasks.close("acme", task, "done")
        forgetting.age(self.store, NOW + 91 * DAY)
        self.assertEqual(self.words(left), LINE, "it is open still")
        self.assertEqual(forgetting.forget_words(self.store, "acme", left, NOW, "page")["tasks"],
                         [left])
        self.assertEqual(self.words(left), "")
        task, [left] = self.leaves(LINE, choice=self.there(1) if self.streams("open") else REPORT)
        self.tasks.close("acme", left, "done")
        self.clock.now = NOW + 91 * DAY
        forgetting.age(self.store, self.clock.now)
        self.assertEqual(self.words(left), "")

    def test_the_words_of_somebodys_message_and_of_what_repeats_stay(self):
        task, _ = self.leaves(LINE)
        said = self.words(task)
        run = self.store.series.add("acme", "Count.", "day", "08:00", None, "command")["task"]
        forgetting.forget_words(self.store, "acme", None, NOW, "page")
        self.assertEqual((self.words(task), self.words(run)), (said, "Count."))


    def test_they_are_found_through_every_task_between(self):
        first, [second] = self.leaves(LINE)
        self.agent.will(second, {**DONE, "left": ["Say it to Ben."]})
        self.autopilot.hand_over("acme", second, None, "page")
        self.agent.work()
        third = self.newest()
        with self.store.transaction() as db:
            for tasks, found in (([first], {second, third}), ([second], {third}), ([third], set()),
                                 ([first, third], {second})):
                self.assertEqual(left_over.made_of(db, "acme", tasks), found)
            self.assertEqual(left_over.made_of(db, "globex", [first]), set())


class Deleted(rests_case.Case):
    """What was left over can repeat what the outcome rests on."""

    def test_a_deletion_that_takes_the_outcome_takes_all_that_was_made_of_it(self):
        """Through every task that was left over of another one, and no other task."""
        folder = self.data / "work"
        folder.mkdir()
        pilot, tasks = self.store.autopilot, self.store.tasks
        pilot.set("acme", on=True, instructions=INSTRUCTIONS, folder=str(folder))
        self.store.workstreams.serve(pilot)
        agent, note = Agent(self.store, self.data), self.note("The numbers of May are late.")
        first = self.asked()["id"]
        agent.will(first, {**DONE, "left": ["Ask why those of May are late."], "rests_on": [
            {"from": "note", "id": note, "quote": "numbers of May are late"}]})

        def works(task):
            pilot.hand_over("acme", task, None, "page")
            self.store.workstreams.placed("acme", task, ALONE)
            agent.work()
        works(first)
        second = first + 1
        agent.will(second, {**DONE, "left": ["Say it to Ben.", "Say it to Ada."]})
        works(second)
        third, fourth = second + 1, second + 2
        pilot.hand_over("acme", fourth, None, "page")
        said = tasks.task("acme", first)["text"]
        self.store.notes.remove("acme", note)
        self.assertEqual([tasks.task("acme", task)["text"] for task in
                          (first, second, third, fourth)], [said, "", "", ""])
        self.assertEqual(tasks.task("acme", fourth)["state"], "yours")
        self.assertIsNotNone(tasks.task("acme", fourth)["lost"])
        self.assertEqual(agent.begin(), [])


if __name__ == "__main__":
    unittest.main()
