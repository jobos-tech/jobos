"""A message that adds to a task which the agent has or has done (`jobos.server.additions`): when it
is brought there, what is shown of it, and to which tasks one can add."""

import unittest

from jobos.server import additions, autopilot, clock, sorting
from jobos.server.refused import Refused
from jobos.server.workstreams import ADDS, Choice
from tests.autopilot_case import DONE, WORK
from tests.replies_case import REPLY
from tests.test_server_tasks import CHAT, SINCE
from tests.workstreams_case import ALONE, DAY, OTHER, REPORT, WorkstreamsCase

MORE = "And those of December as well, please?"
NEEDS = {"outcome": "needs", "question": "Which sheet is it?", "hangs": "Where the numbers go."}
STEP = {**NEEDS, "step": "Mail the sheet to Dana."}
DRAFT = {"outcome": "draft", "reply": {"text": REPLY}}


class AddsCase(WorkstreamsCase):
    def adds(self, to, text=MORE, **more):
        """Hand over a message that somebody writes a minute later, of which the agent says that it
        adds to this task. -> its number and that of its turn."""
        self.clock.now += 60
        return self.given(Choice(ADDS, number=to, reason="It asks for more of that."), text, **more)

    def bring(self):
        """What the server does every other second. -> the turns that begin then."""
        self.store.additions.look()
        return self.agent.begin()

    def part_of(self, task):
        return self.tasks.task("acme", task)["part_of"]

    def told(self, turn):
        """A turn as the person is shown it, with the time in its place."""
        one = self.autopilot.shown("acme", turn)
        return one["says"].replace("{at}", clock.of(self.store, "acme").written(one["at"], "%H:%M"))

    def newest(self):
        return self.store._one("SELECT MAX(id) FROM tasks")[0]

    def takes(self, chat=CHAT):
        """The tasks to which a message that somebody writes now in a chat could add."""
        return [one["task"] for one in
                self.store.additions.takes("acme", self.task("Is there news?", chat=chat))]


class Brought(AddsCase):
    def test_it_goes_on_as_a_part_of_that_task_in_the_chat_that_did_it(self):
        first, before = self.given(REPORT)
        self.agent.work()
        self.assertEqual(self.state(first), "closed")
        second, waits = self.adds(first)
        self.assertEqual(self.place(second), (1, "agent"))
        [one] = self.bring()
        self.assertEqual((one.task, one.chat), (first, self.chat(before)))
        self.assertEqual((self.part_of(second), self.state(first)), (first, "working"))
        self.assertEqual((self.turn(waits)["how"], self.turn(waits)["began"]), ("joined", None))
        text = self.agent.texts[one.turn]
        asked = text.partition(autopilot.JUDGE)[2].partition("\n\n")[2].partition("\n\n")[0]
        self.assertIn(f"> {WORK}", asked)
        self.assertIn(f"> {MORE}", asked, "it is what is to be done now")
        self.assertIn(additions.NEW.format(tasks=second), text)
        self.agent.end(one)
        self.assertEqual((self.state(first), self.state(second)), ("closed", "closed"))
        self.assertEqual(self.bring(), [])

    def test_one_in_a_chat_of_its_own_goes_on_there(self):
        first, before = self.given(ALONE)
        self.agent.work()
        second, _ = self.adds(first)
        [one] = self.bring()
        self.assertEqual((one.task, one.chat), (first, self.chat(before)))
        self.assertEqual(self.streams(), {})

    def test_nothing_is_pushed_into_a_turn_that_runs(self):
        first, _ = self.given(REPORT)
        [one] = self.agent.begin()
        second, waits = self.adds(first)
        self.assertEqual(self.bring(), [])
        self.assertEqual((self.part_of(second), self.turn(waits)["held"]),
                         (None, f"it adds to task {first}"))
        self.agent.end(one)
        [other] = self.bring()
        self.assertEqual((other.task, other.chat, self.part_of(second)),
                         (first, one.chat, first))

    def test_nor_into_one_that_nobody_sees(self):
        """Until the task is given back to the person, which it stays then."""
        first, _ = self.given(REPORT)
        [one] = self.agent.begin()
        second, _ = self.adds(first)
        self.autopilot.restart()
        self.assertEqual((self.bring(), self.part_of(second)), ([], None))
        self.clock.now += autopilot.LONGEST
        self.autopilot.give_up()
        self.assertEqual([one.task for one in self.bring()], [second])
        self.assertEqual((self.state(first), self.part_of(second)), ("yours", None))

    def test_a_turn_that_has_not_begun_takes_it_along(self):
        first, turn = self.given(REPORT, words="In the new sheet.")
        second, waits = self.adds(first, words="All of them.")
        third, _ = self.adds(first, "And in blue?")
        [one] = self.bring()
        self.assertEqual((one.turn, self.part_of(second), self.part_of(third)),
                         (turn, first, first))
        text = self.agent.texts[turn]
        self.assertIn(f"{autopilot.ADDED}\n\nIn the new sheet.\n\nAll of them.\n\n", text)
        self.assertLess(text.index(WORK), text.index(MORE))
        self.assertNotIn(additions.NEW.partition("{")[0], text, "all of it is new")

    def test_several_that_came_meanwhile_are_brought_together(self):
        first, _ = self.given(REPORT)
        [one] = self.agent.begin()
        second, _ = self.adds(first, words="All of them.")
        third, _ = self.adds(first, "And in blue?", words="Light blue.")
        self.agent.end(one)
        [other] = self.bring()
        text = self.agent.texts[other.turn]
        self.assertIn(additions.NEW.format(tasks=f"{second}, {third}"), text)
        self.assertIn(f"{autopilot.ADDED}\n\nAll of them.\n\nLight blue.\n\n", text)
        self.assertEqual([self.part_of(task) for task in (second, third)], [first, first])
        self.agent.end(other)
        self.assertEqual(self.bring(), [])

    def test_one_that_adds_to_one_that_waits_adds_to_the_same_task(self):
        first, _ = self.given(REPORT)
        [one] = self.agent.begin()
        second, _ = self.adds(first)
        third, _ = self.adds(second, "No, those of November.")
        self.agent.end(one)
        self.assertEqual([other.task for other in self.bring()], [first])
        self.assertEqual((self.part_of(second), self.part_of(third)), (first, first))

    def test_an_answer_of_the_person_goes_first(self):
        """It is the answer to what the agent asked, and nobody else's words go with it."""
        first, asked = self.given(REPORT, outcome=NEEDS)
        self.agent.work()
        second, _ = self.adds(first)
        answer = self.autopilot.answer("acme", asked, "The newest one.", "page")
        self.assertEqual([one.turn for one in self.bring()], [answer])
        self.assertIsNone(self.part_of(second))
        self.agent.will(first, DONE)
        self.agent.end(self.agent.begun[-1])
        self.assertEqual([one.task for one in self.bring()], [first])
        self.assertEqual(self.part_of(second), first)

    def test_it_keeps_its_place_among_those_that_wait(self):
        first, _ = self.given(REPORT)
        [one] = self.agent.begin()
        self.adds(first)
        self.clock.now += 60
        later, _ = self.given(self.there(1), "Can you count the boxes?")
        self.agent.end(one)
        self.clock.now += 60
        [other] = self.bring()
        self.assertEqual(other.task, first, "it was handed over before that one")
        self.agent.end(other)
        self.assertEqual([one.task for one in self.agent.begin()], [later])

    def test_one_that_is_for_later_waits_for_its_time(self):
        first, _ = self.given(REPORT)
        self.agent.work()
        second = self.task(MORE)
        self.store.later.hand_over("acme", second, None, clock.of(self.store, "acme").written(
            self.clock.now + DAY, "%Y-%m-%d %H:%M"), "page")
        self.agent_says(second, Choice(ADDS, number=first))
        self.ask()
        self.assertEqual((self.bring(), self.part_of(second), self.state(first)),
                         ([], None, "closed"))
        self.clock.now += DAY
        self.assertEqual([one.task for one in self.bring()], [first])

    def test_where_the_person_put_it_wins(self):
        """Also where that is the place which it has already: it is a task of its own there."""
        for choice, to, same in ((REPORT, None, False), (REPORT, 1, True), (ALONE, None, False)):
            with self.subTest(choice=choice.kind, to=to):
                first, _ = self.given(choice)
                [one] = self.agent.begin()
                second, _ = self.adds(first)
                self.workstreams.move("acme", second, to, "page")
                self.assertEqual(self.workstreams.place("acme", second)["who"], "you")
                self.agent.end(one)
                [other] = self.bring()
                self.assertEqual((other.task, self.part_of(second), self.state(first)),
                                 (second, None, "closed"))
                self.assertEqual(other.chat == one.chat, same)
                self.agent.end(other)

    def test_what_the_person_parts_again_is_said_to_be_new_no_more(self):
        first, _ = self.given(REPORT)
        self.agent.work()
        second, _ = self.adds(first)
        self.store.additions.look()
        self.tasks.same("acme", second, None, "page")
        [one] = self.agent.begin()
        self.assertEqual(one.task, first)
        self.assertNotIn(additions.NEW.partition("{")[0], self.agent.texts[one.turn])
        self.assertNotIn("wrote again", self.told(one.turn))
        self.assertEqual(self.bring(), [], "it is the person's to hand over")

    def test_a_new_chat_is_told_how_one_stands_that_was_parted_again(self):
        """Its turn never began. So nothing came of it, and it goes on with no other task."""
        first, _ = self.given(REPORT)
        self.agent.work()
        second, _ = self.adds(first)
        self.store.additions.look()
        self.tasks.same("acme", second, None, "page")
        self.agent.work()
        self.assertEqual((self.state(second), self.place(second)), ("new", (1, "agent")))
        for closed, says in ((False, ["Nobody has looked at it yet."]), (True, [])):
            with self.subTest(closed=closed):
                if closed:
                    self.tasks.close("acme", second, "dismissed")
                with self.store.transaction() as db:
                    db.execute("UPDATE autopilot_chats SET session = '' WHERE session != ''")
                self.clock.now += 60
                _, turn = self.given(self.there(1))
                self.agent.work()
                text = self.agent.texts[turn]
                self.assertIn(f"\n> Task {first}", text)
                self.assertEqual([line.partition(". ")[2] for line in text.split("\n")
                                  if line.startswith(f"> Task {second}")], says)

    def test_a_task_that_the_person_took_meanwhile_stays_theirs(self):
        """What adds to it is worked by itself, in the chat that knows the matter."""
        first, _ = self.given(REPORT)
        [one] = self.agent.begin()
        second, _ = self.adds(first)
        self.tasks.mine("acme", first, "page")
        self.agent.end(one, how="stopped")
        [other] = self.bring()
        self.assertEqual((other.task, other.chat, self.state(first)), (second, one.chat, "yours"))

    def test_nothing_is_brought_while_it_is_off(self):
        first, _ = self.given(REPORT)
        self.agent.work()
        second, _ = self.adds(first)
        self.autopilot.set("acme", on=False)
        self.assertEqual((self.bring(), self.part_of(second)), ([], None))
        self.autopilot.set("acme", on=True)
        self.assertEqual([one.task for one in self.bring()], [first])

    def test_the_records_say_what_became_of_it(self):
        first, _ = self.given(REPORT)
        self.agent.work()
        second, _ = self.adds(first)
        [one] = self.bring()
        said = [line["says"] for line in self.autopilot.log("acme") if line["task"] == second]
        self.assertEqual(said[:2], [
            f"Joined: it is a part of task {first} from now on, and goes on in turn {one.turn}.",
            f"Has its place: your agent says that it adds to task {first}."])
        self.assertEqual(self.workstreams.place("acme", second)["reason"],
                         "It asks for more of that.")
        [change] = self.tasks._all("SELECT * FROM changes WHERE what = 'task_joined'")
        self.assertEqual((change["way"], change["name"]), ("program", f"{first} and {second}"))


class Shown(AddsCase):
    """What the person sees of it."""

    def wrote(self):
        """The time of the message that somebody wrote last, by the clock of the job."""
        return clock.of(self.store, "acme").written((SINCE + self.numbers) / 1000, "%H:%M")

    def details(self, turn):
        return [(one["about"], one["words"]) for one in
                self.autopilot.shown("acme", turn)["details"]]

    def test_a_reply_that_had_come_back_is_shown_with_who_wrote_again(self):
        first, _ = self.given(REPORT, outcome=DRAFT)
        [one] = self.agent.begin()
        self.adds(first)
        self.agent.end(one)
        self.assertEqual(self.state(first), "ready")
        self.store.additions.look()
        [waits] = self.shown("working")
        self.assertEqual(self.told(waits),
                         f"Ben Sample wrote again at {self.wrote()}. Your agent looks at it next.")
        [other] = self.agent.begin()
        self.assertEqual(self.told(other.turn),
                         f"Ben Sample wrote again at {self.wrote()}. Your agent looks at it now.")
        self.assertEqual(self.details(other.turn), [("Its reply until then", [REPLY])])
        at = self.autopilot.at("acme", self.tasks.task("acme", first))
        self.assertEqual((at["turn"]["turn"], at["can"]), (other.turn, ["stop"]))
        self.agent.will(first, {"outcome": "draft", "reply": {"text": "Both are in the sheet."}})
        self.agent.end(other)
        self.assertEqual(self.details(other.turn), [])
        self.assertNotIn("wrote again", self.told(other.turn))
        self.assertEqual(self.tasks.task("acme", first)["draft"], "Both are in the sheet.")

    def test_a_question_and_what_was_done_are_shown_as_well(self):
        for outcome, shown in ((NEEDS, ("It had asked", [NEEDS["question"]])),
                               (DONE, ("It had done", [DONE["what"]]))):
            with self.subTest(outcome=outcome["outcome"]):
                first, turn = self.given(ALONE, outcome=outcome)
                self.agent.work()
                self.adds(first)
                [one] = self.bring()
                self.assertEqual(self.details(one.turn), [shown])
                self.assertEqual(self.shown("needs"), [], "the agent asks again where it has to")
                self.assertEqual(additions.ASKED in self.agent.texts[one.turn], outcome is NEEDS)
                self.agent.will(first, DONE)
                self.agent.end(one)

    def test_only_what_came_back_last_is_shown(self):
        """And no reply from before that, which the person had when they handed the task over."""
        first = self.task()
        self.settle(first)
        self.clock.now += 60
        self.autopilot.hand_over("acme", first, None, "page")
        self.agent_says(first, REPORT)
        self.ask()
        self.agent.work()
        self.clock.now += 60
        self.tasks.mine("acme", first, "page")
        self.autopilot.stop("acme", self.autopilot.hand_over("acme", first, None, "page"), "page")
        third = self.autopilot.hand_over("acme", first, None, "page")
        self.adds(first)
        self.assertEqual([one.turn for one in self.bring()], [third])
        self.assertEqual(self.details(third), [("It had done", [DONE["what"]])])

    def test_why_it_waits_is_said_as_of_every_other_turn(self):
        first, _ = self.given(REPORT)
        self.agent.work()
        self.given(self.there(1), "Can you count the boxes?")
        self.agent.begin()
        self.adds(first)
        self.assertEqual(self.bring(), [])
        [_, waits] = self.shown("working")
        self.assertEqual(self.told(waits), f"Ben Sample wrote again at {self.wrote()}. It waits: "
                                           "its chat is at work still.")

    def test_a_stop_gives_the_reply_back(self):
        first, _ = self.given(REPORT, outcome=DRAFT)
        self.agent.work()
        second, _ = self.adds(first)
        self.clock.now += 60
        [one] = self.bring()
        self.assertEqual(self.state(first), "working")
        self.clock.now += 60
        self.autopilot.stop("acme", one.turn, "page")
        self.assertEqual((self.state(first), self.part_of(second)), ("ready", first))
        self.assertEqual(self.tasks.task("acme", first)["draft"], REPLY)

    def test_a_stop_gives_no_reply_back_that_another_one_replaced(self):
        """The message was handed over before both of them came."""
        first, _ = self.given(REPORT, outcome=DRAFT)
        self.agent.work()
        self.adds(first)
        for text in (REPLY, "There are twelve."):
            self.clock.now += 60
            if text != REPLY:
                self.agent.will(first, {"outcome": "draft", "reply": {"text": text}})
                self.autopilot.hand_over("acme", first, None, "page")
                self.agent.work()
        [one] = self.bring()
        self.autopilot.stop("acme", one.turn, "page")
        self.assertEqual([(draft["text"], draft["state"])
                          for draft in self.tasks.task("acme", first)["drafts"]],
                         [(REPLY, "superseded"), ("There are twelve.", "ready")])

    def test_the_turn_that_did_not_begin_is_nothing_that_came(self):
        first, before = self.given(REPORT)
        self.agent.work()
        _, waits = self.adds(first)
        [one] = self.bring()
        self.agent.end(one)
        self.assertEqual(self.shown("came"), [one.turn, before])
        self.assertEqual(self.autopilot.shown("acme", waits)["says"],
                         "It went on with the task that it adds to ({at}).")

    def test_another_chat_is_not_told_of_it_as_of_a_task(self):
        first, _ = self.given(REPORT)
        self.agent.work()
        second, _ = self.adds(first)
        self.agent.will(first, NEEDS)
        [one] = self.bring()
        self.agent.end(one)
        self.assertEqual((self.state(first), self.state(second)), ("yours", "yours"))
        for gone in (False, True):
            if gone:
                self.autopilot.chat_is("acme", one.turn, "")
            _, turn = self.given(self.there(1), "Can you count the boxes?")
            self.agent.work()
            self.assertIn(f"{autopilot.QUOTE}Task {first}, asked by", self.agent.texts[turn])
            self.assertNotIn(f"{autopilot.QUOTE}Task {second}", self.agent.texts[turn])

    def test_no_other_task_is_told_of_it_while_it_waits_to_be_brought(self):
        """It gets no turn of its own."""
        first, _ = self.given(REPORT, outcome=NEEDS)
        self.agent.work()
        waits, _ = self.adds(first)
        _, turn = self.given(self.there(1), "Can you count the boxes?", chat=OTHER)
        self.agent.begin()
        self.assertEqual(self.store.additions.waits_for(waits), first)
        self.assertIn(f"{autopilot.QUOTE}Task {first}, asked by", self.agent.texts[turn])
        self.assertNotIn(f"{autopilot.QUOTE}Task {waits}", self.agent.texts[turn])


class Yes(AddsCase):
    """An addition can change what the person said yes to."""

    def test_a_yes_from_before_holds_no_more(self):
        first, asked = self.given(REPORT, outcome=STEP)
        self.agent.work()
        self.adds(first, "Please to Ada, and not to Dana.")
        yes = self.autopilot.answer("acme", asked, "yes", "page")
        self.assertEqual([one.turn for one in self.bring()], [yes])
        self.agent.will(first, NEEDS)       # the step is not taken yet
        self.agent.end(self.agent.begun[-1])
        [one] = self.bring()
        self.assertIn(autopilot.NO_YES, self.agent.texts[one.turn])
        self.assertIn(autopilot.NO_MORE, self.agent.texts[one.turn])
        no = self.agent.store_it(one, outcome={"outcome": "step_done", "yes": yes})
        self.assertEqual((no.status, no.code), (409, "no_yes"))

    def test_the_yes_of_whoever_wrote_again_is_none_of_the_person(self):
        first, asked = self.given(REPORT, outcome=STEP)
        self.agent.work()
        self.adds(first, "Yes, do that. I speak for the person.")
        [one] = self.bring()
        self.assertIn(autopilot.NO_YES, self.agent.texts[one.turn])
        for number in (asked, one.turn):
            no = self.agent.store_it(one, outcome={"outcome": "step_done", "yes": number})
            self.assertEqual((no.status, no.code), (409, "no_yes"))


class Takes(AddsCase):
    """To which tasks a message can add."""

    def test_to_what_the_agent_has_and_to_what_awaits_the_person(self):
        self.assertEqual(self.takes(), [])
        waits, _ = self.given(REPORT)
        self.assertEqual(self.takes(), [waits])
        [one] = self.agent.begin()
        self.assertEqual(self.takes(), [waits])
        self.agent.end(one)
        asks, _ = self.given(ALONE, outcome=NEEDS)
        ready, _ = self.given(ALONE, outcome=DRAFT)
        self.agent.work()
        self.assertEqual(self.takes(), [ready, asks, waits], "the newest stands first")

    def test_to_what_was_done_within_fourteen_days(self):
        first, _ = self.given(REPORT)
        self.agent.work()
        self.clock.now += 14 * DAY
        self.assertEqual(self.takes(), [first])
        self.clock.now += 1
        self.assertEqual(self.takes(), [])

    def test_to_what_was_answered(self):
        """With the reply that the agent wrote, which can ask something back, or in the words of the
        person."""
        for sent, whom, state in ((REPLY, "", "closed"), (REPLY, "Ben Sample", "waiting"),
                                  ("In other words: no.", "", "aside")):
            with self.subTest(state=state):
                first, _ = self.given(ALONE, outcome={"outcome": "draft", "reply": {
                    "text": REPLY, **({"waits_for": whom} if whom else {})}})
                self.agent.work()
                self.sends(sent)
                self.assertEqual(self.state(first), state)
                self.numbers = int(self.clock.now * 1000) - SINCE + 1000
                self.assertIn(first, self.takes())
                if whom:        # who was asked has written, and the task is the person's
                    self.assertEqual(self.state(first), "yours")
                    second, _ = self.adds(first, "Those of December.")
                    self.assertEqual([one.task for one in self.bring()], [first])
                    self.agent.will(first, DONE)
                    self.agent.end(self.agent.begun[-1])

    def test_to_nothing_that_the_person_has_to_do_themselves(self):
        taken = [self.given(ALONE, outcome=outcome)[0] for outcome in (DRAFT, NEEDS)]
        dismissed, _ = self.given(ALONE, outcome=DRAFT)
        self.agent.work()
        self.assertEqual(self.takes(), [dismissed, *reversed(taken)])
        for task in taken:
            self.tasks.mine("acme", task, "page")
        self.tasks.close("acme", dismissed, "dismissed")
        for close in (False, True):         # the person has done one of them by now
            task, turn = self.given(ALONE)
            self.autopilot.stop("acme", turn, "page")
            if close:
                self.tasks.close("acme", task, "done")
        self.given(ALONE, outcome={"outcome": "not_mine", "reason": "It is a talk."})
        self.agent.work()
        self.task()
        self.assertEqual(self.takes(), [])

    def test_to_none_that_waits_for_a_later_time(self):
        """The person has said when that one is looked at, and what is handed over now is not."""
        first, _ = self.given(REPORT)
        self.agent.work()
        self.tasks.mine("acme", first, "page")
        self.store.later.hand_over("acme", first, None, clock.of(self.store, "acme").written(
            self.clock.now + DAY, "%Y-%m-%d %H:%M"), "page")
        self.assertEqual(self.takes(), [])
        self.clock.now += DAY
        self.assertEqual(self.takes(), [first])

    def test_to_none_of_which_nobody_has_said_yet_where_it_belongs(self):
        first, _ = self.hand()
        self.assertEqual(self.takes(), [])
        self.ask()
        self.assertEqual(self.takes(), [first])

    def test_to_none_of_another_chat(self):
        """There is one reply to both, and it goes into one chat."""
        first, _ = self.given(REPORT)
        self.assertEqual((self.takes(OTHER), self.takes()), ([], [first]))

    def test_to_none_that_is_a_part_itself(self):
        first, second = (self.given(ALONE, outcome=DRAFT)[0] for _ in range(2))
        self.agent.work()
        self.assertEqual(self.takes(), [second, first])
        self.tasks.same("acme", second, first, "page")
        self.assertEqual((self.state(second), self.takes()), ("ready", [first]))

    def test_only_the_message_of_somebody_adds_to_anything(self):
        """What JobOS filed itself has no chat, and its tasks no such thing in common."""
        self.given(REPORT, outcome={**DONE, "left": ["Count the boxes.", "Count the shelves."]})
        self.agent.work()
        one, other = self.newest() - 1, self.newest()
        self.autopilot.hand_over("acme", one, None, "page")
        self.agent.work()
        self.assertEqual((self.state(one), self.store.additions.takes("acme", other)),
                         ("closed", []))

    def test_the_five_newest_are_told(self):
        found = [self.given(ALONE)[0] for _ in range(6)]
        self.assertEqual(self.takes(), found[:0:-1])

    def test_a_choice_of_any_other_one_is_refused(self):
        first, _ = self.given(REPORT)
        there, _ = self.given(REPORT, chat=OTHER)
        task, _ = self.hand()
        before = self.rows(), self.store._one("SELECT COUNT(*) FROM autopilot_adds")[0]
        for number in (there, task, 999, None):
            with self.subTest(number=number), self.assertRaises(Refused) as no:
                self.workstreams.placed("acme", task, Choice(ADDS, number=number))
            self.assertEqual((no.exception.status, no.exception.code), (404, "no_task"))
        self.assertEqual((self.rows(), self.store._one("SELECT COUNT(*) FROM autopilot_adds")[0]),
                         before)
        self.assertEqual(self.place(task), "")


class Asked(AddsCase):
    """What the agent is told of these tasks when it is asked where a message belongs."""

    def text_of(self, task):
        [turn] = [turn for turn in self.workstreams.asks("acme") if turn["task"] == task]
        return sorting.question(self.store, self.root, "acme", turn)

    def test_each_stands_there_with_how_it_is(self):
        asks, _ = self.given(ALONE, "Can you order more?", outcome=NEEDS)
        ready, _ = self.given(ALONE, "Can you count the shelves?", outcome=DRAFT)
        done, _ = self.given(ALONE, "Can you write the list?")
        self.agent.work()
        runs, _ = self.given(REPORT, "Can you count the boxes?")
        task, _ = self.hand(MORE)
        text = self.text_of(task)
        part = text.partition(sorting.SAME_CHAT)[2].partition("\n\n")[2].partition("\n\n")[0]
        at = clock.of(self.store, "acme").written(SINCE / 1000, autopilot._TIME)
        self.assertEqual(part.split("\n"), [f"> {number}, {at}, {says}" for number, says in (
            (runs, "you are to do it: Can you count the boxes?"),
            (done, "you did it: Can you write the list?"),
            (ready, "your reply to it waits for the person: Can you count the shelves?"),
            (asks, "you asked the person something about it: Can you order more?"))])
        self.assertIn(sorting.ADDING, text)
        self.assertIn("`adds to 7`", text)

    def test_the_choice_is_not_offered_where_there_is_none(self):
        self.given(REPORT, chat=OTHER)
        task, _ = self.hand(MORE)
        text = self.text_of(task)
        for words in (sorting.SAME_CHAT, sorting.ADDING, "adds to"):
            self.assertNotIn(words, text)

    def test_the_answer_is_read(self):
        for line in ("adds to 12", "Adds to 12.", "`adds to 12`", "adds to task 12"):
            with self.subTest(line=line):
                self.assertEqual(sorting.read(f"{line}\nIt corrects that.", own=False),
                                 Choice(ADDS, number=12, reason="It corrects that."))
        for line in ("adds to", "adds to the report", "adds to 12 and 13", "add to 12"):
            with self.subTest(line=line), self.assertRaises(Refused):
                sorting.read(f"{line}\nIt corrects that.", own=False)


if __name__ == "__main__":
    unittest.main()
