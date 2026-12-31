"""The programs by which a person's agent works the tasks that were handed to it
(`jobos.server.waking`), with a stand-in for `hermes`."""

import logging
import os
import subprocess
import threading
import unittest
from unittest import mock

from jobos import accounts
from jobos.server import autopilot, run, waking
from jobos.server.refused import Refused
from jobos.server.store import Store
from tests.asking_case import gone
from tests.autopilot_case import DONE, HOUR, INSTRUCTIONS
from tests.test_asking import SEEN
from tests.waking_case import WakingCase

POSIX = os.name == "posix"
NEEDS = {"outcome": "needs", "question": "Which of the two sheets?"}


class Working(WakingCase):
    def test_a_turn_is_worked_in_an_ordinary_chat_of_the_agent(self):
        task, turn = self.at_work()
        [call] = self.calls()
        chat = self.store._one("SELECT * FROM autopilot_chats")
        self.assertEqual(call["words"], [
            "-p", "default", "chat", "-Q", "--query-file", "-", "--source", "cli",
            "-c", chat["title"], "--create-if-missing"])
        self.assertEqual(os.path.realpath(call["cwd"]), os.path.realpath(self.folder))
        self.assertEqual(call["said"], self.autopilot.text("acme", turn, self.dirs.data))
        self.assertIn(INSTRUCTIONS, call["said"])
        self.assertEqual((self.state(task), self.turn(turn)["state"]), ("working", "running"))
        self.stores(turn)
        self.go()
        [row] = self.ended(turn)
        self.assertEqual((row["state"], row["how"], self.state(task)), ("over", "done", "closed"))

    def test_no_word_of_a_workstream_stands_in_the_command_line(self):
        """Every account of a computer can read there what a program was given."""
        self.store.workstreams.serve(self.autopilot)
        task = self.task()
        self.store.workstreams.move("acme", task, "Office move", "page", new=True)
        self.does({"waits": True, "says": "Done."})
        turn = self.autopilot.hand_over("acme", task, None, "page")
        self.waking.look()
        self.waits(0)
        [call] = self.calls()
        self.assertIn("JobOS acme, workstream 1, 2026-12-24 13:46:45", call["words"])
        self.assertNotIn("move", " ".join(call["words"]))
        self.assertIn("Office move", call["said"])
        self.stores(turn)
        self.go()
        self.ended(turn)

    def test_a_chat_has_a_name_by_which_the_person_knows_it(self):
        task, turn = self.at_work()
        [(session, chat)] = self.chats().items()
        self.assertEqual(chat["title"], f"JobOS acme, task {task}, 2026-12-24 13:46:45")
        self.until(lambda: self.turn(turn)["session"], "the identifier of the chat")
        [told] = self.autopilot.told("acme")["working"]
        self.assertEqual((told["title"], told["session"]), (chat["title"], session))

    def test_the_chat_is_known_while_the_agent_is_at_work(self):
        """So what another chat of the agent stores for this turn is refused from the first turn
        on."""
        _, turn = self.at_work()
        self.until(lambda: self.turn(turn)["session"], "the identifier of the chat")
        with self.assertRaises(Refused) as caught:
            self.autopilot.outcome("acme", turn, DONE, self.dirs.data, "local-other")
        self.assertEqual(caught.exception.code, "not_yours")

    def test_a_hermes_that_names_no_chat_before_the_end_works_as_well(self):
        _, turn = self.at_work(nameless=True)
        self.assertEqual(self.turn(turn)["session"], "")
        self.stores(turn)
        self.go()
        [row] = self.ended(turn)
        self.assertEqual([row["session"]], list(self.chats()))

    def test_the_next_turn_of_a_task_goes_on_in_its_chat(self):
        task, turn = self.at_work()
        self.stores(turn, NEEDS)
        self.go()
        [row] = self.ended(turn)
        answered = self.autopilot.answer("acme", turn, "The newer one.", "page")
        self.waking.look()
        self.waits(1)
        call = self.calls()[1]
        self.assertEqual(call["words"][-2:], ["--resume", row["session"]])
        self.assertIn("The newer one.", call["said"])
        self.assertNotIn("in another chat", call["said"])
        self.stores(answered)
        self.go(1)
        self.ended(answered)
        self.assertEqual((len(self.chats()), self.state(task)), (1, "closed"))

    def test_nothing_starts_while_the_switch_is_off(self):
        _, turn = self.hand()
        self.autopilot.set("acme", on=False)
        self.waking.look()
        self.assertEqual((self.turn(turn)["state"], self.logged()[-1][0]), ("waits", "off"))
        self.autopilot.set("acme", on=True)
        self.waking.look()
        self.until(self.calls, "the program")

    def test_nothing_is_said_of_a_missing_agent_while_the_switch_is_off(self):
        self.hand()
        self.autopilot.set("acme", on=False)
        self.has("globex")
        self.waking.look()
        self.assertEqual((self.autopilot.rests("acme"), self.logged()[-1][0]), (None, "off"))

    def test_a_turn_that_runs_goes_on_when_it_is_switched_off(self):
        task, turn = self.at_work()
        _, other = self.hand()
        self.autopilot.set("acme", on=False)
        self.waking.look()
        self.stores(turn)
        self.go()
        [row] = self.ended(turn)
        self.waking.look()
        self.assertEqual((row["how"], self.state(task)), ("done", "closed"))
        self.assertEqual((self.turn(other)["state"], len(self.calls())), ("waits", 1))

    def test_three_run_at_once_and_the_next_one_when_a_place_is_free(self):
        self.does({"waits": True})
        turns = [self.hand()[1] for _ in range(5)]
        self.waking.look()
        for number in range(3):
            self.waits(number)
        self.waking.look()
        self.assertEqual([self.turn(turn)["state"] for turn in turns],
                         ["running"] * 3 + ["waits"] * 2)
        self.assertEqual(len(self.calls()), 3)
        self.stores(turns[1])
        [second] = [number for number, call in enumerate(self.calls())
                    if f"`turn` {turns[1]} " in call["said"]]
        self.go(second)
        self.ended(turns[1])
        self.waking.look()
        self.waits(3)
        self.assertIn(f"`turn` {turns[3]} ", self.calls()[3]["said"])
        self.assertEqual(self.turn(turns[4])["state"], "waits")

    def test_the_jobs_take_turns_by_how_long_their_tasks_have_waited(self):
        self.has("acme", "globex")
        self.autopilot.set("globex", on=True, instructions=INSTRUCTIONS, folder=str(self.folder))
        self.does({"waits": True})
        turns = []
        for job in ("acme", "globex", "globex", "acme", "acme"):
            self.clock.now += 1
            turns.append((job, self.autopilot.hand_over(job, self.task(job=job), None, "page")))
        with mock.patch.object(self.waking, "_unfit", return_value=None):
            self.waking.look()
            self.until(lambda: len(self.calls()) == 3, "three of them")
        self.assertEqual([self.turn(turn, job)["state"] for job, turn in turns],
                         ["running"] * 3 + ["waits"] * 2)

    def test_an_agent_that_stored_nothing_is_asked_once_more_in_the_same_chat(self):
        self.does({"says": "I have put them in."}, {"waits": True, "says": "As I said."})
        task, turn = self.hand()
        self.waking.look()
        self.waits(1)
        first, second = self.calls()
        self.assertEqual(second["said"], self.autopilot.again(turn))
        self.assertLess(len(second["said"]), len(first["said"]) / 2)
        [session] = self.chats()
        self.assertEqual(second["words"][-2:], ["--resume", session])
        self.stores(turn)
        self.go(1)
        [row] = self.ended(turn)
        self.assertEqual((row["how"], self.state(task), len(self.calls())), ("done", "closed", 2))

    def test_one_that_stored_nothing_twice_gives_the_task_back_with_its_last_words(self):
        self.does({"says": "I have put them in."}, {"says": "As I said, " + "they are in. " * 60})
        task, turn = self.hand()
        self.waking.look()
        [row] = self.ended(turn)
        self.assertEqual((row["how"], self.state(task), len(self.calls())), ("silent", "yours", 2))
        self.assertTrue(row["said"].endswith("they are in."))
        self.assertLessEqual(len(row["said"]), 500)

    def test_a_chat_that_the_person_deleted_begins_anew(self):
        """The agent is told that it was at this task before, because the new chat shows nothing."""
        task, turn = self.at_work()
        self.stores(turn, NEEDS)
        self.go()
        self.ended(turn)
        for path in (self.place / "chats").iterdir():
            path.unlink()
        answered = self.autopilot.answer("acme", turn, "The newer one.", "page")
        self.waking.look()
        self.waits(2)
        refused, call = self.calls()[1:]
        self.assertIn("--resume", refused["words"])
        self.assertEqual(call["words"][-3], "-c")
        self.assertIn("You were at this task before in another chat, the last time on Thursday "
                      "2026-12-24 13:46", call["said"])
        self.assertIn("The newer one.", call["said"])
        [session] = self.chats()
        self.until(lambda: self.turn(answered)["session"] == session, "the new chat")
        self.stores(answered)
        self.go(2)
        self.ended(answered)
        self.assertEqual(self.state(task), "closed")

    def test_what_the_agent_is_given_stands_among_what_it_has_read(self):
        self.at_work()
        self.store.reads.write()
        now = int(self.clock.now)
        [day] = self.store.reads.asked("acme", [now - 60, now + 60])["days"]
        self.assertEqual([(line["agent"], line["what"]) for line in day["lines"]],
                         [("Hermes", "tasks")])

    def test_a_new_task_says_nothing_of_another_chat(self):
        self.at_work()
        self.assertNotIn("before in another chat", self.calls()[0]["said"])

    def test_no_variable_of_hermes_comes_with_it_but_its_home(self):
        """One of them has Hermes ask nobody before a dangerous command. A server that an agent
        started in its shell has what that shell had."""
        with mock.patch.dict(os.environ, {"HERMES_YOLO_MODE": "1", "HERMES_SESSION_ID": "x"}):
            self.at_work()
        self.assertEqual(self.calls()[0]["hermes"], {"HERMES_HOME": str(self.home)})

    def test_an_agent_with_a_name_is_asked_by_it(self):
        self.has("acme", profile="work")
        self.marked(agent="work")
        self.at_work()
        self.assertEqual(self.calls()[0]["words"][:2], ["-p", "work"])


class Ending(WakingCase):
    @unittest.skipUnless(POSIX, "Windows has no interrupt for a program without a window")
    def test_a_turn_that_is_stopped_is_interrupted(self):
        task, turn = self.at_work()
        other, second = self.at_work()
        self.autopilot.stop("acme", turn, "page")
        self.waking.look()
        [row] = self.ended(turn)
        self.assertEqual((row["how"], self.state(task)), ("stopped", "yours"))
        self.all_gone([self.calls()[0]["pid"]])
        self.assertFalse(gone(self.calls()[1]["pid"]), "the other one goes on")
        self.assertEqual((self.turn(second)["state"], self.state(other)), ("running", "working"))
        self.assertIsNone(self.store._one("SELECT left_at FROM autopilot_chats")[0])

    def test_one_that_is_stopped_while_its_text_is_written_starts_no_program(self):
        """The server has seen the stop by then, and Hermes was not started yet."""
        writes = self.autopilot.text

        def stopped(job, turn, *more):
            self.autopilot.stop(job, turn, "page")
            self.waking.look()
            return writes(job, turn, *more)
        with mock.patch.object(self.autopilot, "text", stopped), \
                mock.patch.object(subprocess, "Popen", wraps=subprocess.Popen) as started:
            task, turn = self.hand()
            self.waking.look()
            [row] = self.ended(turn)
        self.assertEqual((row["how"], self.state(task)), ("stopped", "yours"))
        self.assertEqual([call.args for call in started.call_args_list if "chat" in call.args[0]],
                         [])

    def test_a_task_that_is_taken_away_stops_its_turn(self):
        task, turn = self.at_work()
        self.tasks.close("acme", task, "dismissed", way="page")
        self.waking.look()
        [row] = self.ended(turn)
        self.assertEqual((row["how"], self.state(task)), ("stopped", "closed"))
        self.all_gone([self.calls()[0]["pid"]])

    def test_what_does_not_end_is_killed_and_its_chat_gets_no_other_turn(self):
        """Hermes's gateway works on at such a turn, and nobody sees when it ends."""
        with mock.patch.object(waking.asking, "SETTLES", 0.3):
            task, turn = self.at_work(deaf=True, nameless=True)
            self.autopilot.stop("acme", turn, "page")
            self.waking.look()
            self.ended(turn)
        self.all_gone(self.pids())
        self.does({"waits": True})
        self.clock.now += 1     # the name of a chat has the second in which it was made
        self.autopilot.hand_over("acme", task, None, "page")
        self.waking.look()
        self.waits(1)
        self.assertEqual(len(self.chats()), 2)
        self.assertIn("before in another chat", self.calls()[1]["said"])
        [told] = self.autopilot.told("acme")["came"]
        self.assertEqual(told["says"], "It was stopped ({at})." + waking.asking.GOES_ON)
        self.clock.now += 2 * HOUR
        [told] = self.autopilot.told("acme")["came"]
        self.assertEqual(told["says"], "It was stopped ({at}).")

    def test_nothing_goes_on_where_the_gateway_has_ended_too(self):
        with mock.patch.object(waking.asking, "SETTLES", 0.3):
            task, turn = self.at_work(deaf=True)
            self.gateway(False)
            self.autopilot.stop("acme", turn, "page")
            self.waking.look()
            self.ended(turn)
        [told] = self.autopilot.told("acme")["came"]
        self.assertEqual(told["says"], "It was stopped ({at}).")
        self.does({"waits": True})
        self.clock.now += 1
        self.autopilot.hand_over("acme", task, None, "page")
        self.waking.look()
        self.waits(1)
        self.assertEqual(len(self.chats()), 1)

    @unittest.skipUnless(POSIX, "Windows has no interrupt for a program without a window")
    def test_an_interrupt_that_reached_the_command_alone_ends_no_agent(self):
        """Hermes says so itself. A chat in which the agent can be at work gets no other turn."""
        task, turn = self.at_work(detaches=True)
        self.autopilot.stop("acme", turn, "page")
        self.waking.look()
        self.ended(turn)
        [told] = self.autopilot.told("acme")["came"]
        self.assertEqual(told["says"], "It was stopped ({at})." + waking.asking.GOES_ON)

    def test_one_that_is_over_its_time_is_ended_and_the_task_is_the_persons(self):
        with mock.patch.object(autopilot, "LONGEST", 0.5):
            task, turn = self.at_work()
            [row] = self.ended(turn)
        self.assertEqual((row["how"], self.state(task)), ("late", "yours"))
        self.all_gone([self.calls()[0]["pid"]])

    def test_both_goes_at_a_turn_have_its_time_together(self):
        with mock.patch.object(autopilot, "LONGEST", 1.5):
            self.does({"says": "Done."}, {"waits": True})
            _, turn = self.hand()
            self.waking.look()
            [row] = self.ended(turn)
        self.assertEqual((row["how"], row["tries"], len(self.calls())), ("late", 2, 2))

    def test_an_agent_that_goes_on_after_its_outcome_is_ended_in_the_end(self):
        """The person is told that the turn is over, and could stop it no more."""
        task, turn = self.at_work()
        self.stores(turn)
        self.waking.look()
        self.clock.now += waking.AFTER - 1
        self.waking.look()
        self.assertFalse(self.waking._runs[turn].stop.is_set(), "it has its last words to say")
        self.clock.now += 1
        self.waking.look()
        [row] = self.ended(turn)
        self.assertEqual((row["how"], self.state(task)), ("done", "closed"))


class Restarting(WakingCase):
    def waits_no_more(self):
        """Wait until no server of this process waits for a program."""
        self.until(lambda: not any(one.name == "jobos-turn" for one in threading.enumerate()),
                   "the end of the threads")

    def test_a_server_that_ends_leaves_the_turn_alone(self):
        _, turn = self.at_work()
        self.until(lambda: self.turn(turn)["session"], "the identifier of the chat")
        before = self.turn(turn)
        self.waking.end()
        self.waits_no_more()
        self.assertFalse(gone(self.calls()[0]["pid"]))
        self.go()
        self.all_gone([self.calls()[0]["pid"]])
        self.assertEqual(self.turn(turn), before, "it writes nothing of it")

    def test_a_server_that_ends_begins_nothing_more(self):
        self.waking.end()
        _, turn = self.hand()
        self.waking.look()
        self.assertEqual(self.turn(turn)["state"], "waits")

    def test_no_turn_begins_twice_however_often_the_server_starts_anew(self):
        task, turn = self.at_work()
        self.does({"waits": True})
        for _ in range(3):
            self.waking.end()
            self.waking = self.server()
            self.waking.look()
            self.assertEqual((self.turn(turn)["state"], len(self.calls())), ("unknown", 1))
        self.assertEqual([what for what, _ in self.logged() if what == "unknown"], ["unknown"])
        self.stores(turn)
        self.assertEqual((self.turn(turn)["how"], self.state(task)), ("done", "closed"))
        self.waking.look()
        self.assertEqual(len(self.calls()), 1)

    def test_the_answer_to_what_it_asked_goes_to_the_same_chat(self):
        _, turn = self.at_work()
        self.until(lambda: self.turn(turn)["session"], "the identifier of the chat")
        self.waking.end()
        self.waking = self.server()
        self.stores(turn, NEEDS)
        self.does({"waits": True})
        self.autopilot.answer("acme", turn, "The newer one.", "page")
        self.waking.look()
        self.waits(1)
        self.assertEqual(self.calls()[1]["words"][-2:], ["--resume", self.turn(turn)["session"]])

    def test_a_chat_whose_identifier_is_not_known_is_found_by_its_name(self):
        _, turn = self.at_work(nameless=True)
        self.waking.end()
        self.waking = self.server()
        self.stores(turn, NEEDS)
        self.does({"waits": True})
        self.autopilot.answer("acme", turn, "The newer one.", "page")
        self.waking.look()
        self.waits(1)
        self.assertEqual(len(self.chats()), 1)

    def test_after_two_hours_the_person_is_told(self):
        task, turn = self.at_work()
        self.waking.end()
        self.waking = self.server()
        self.clock.now += 2 * HOUR - 1
        self.waking.look()
        self.assertEqual((self.shown("working"), self.state(task)), ([turn], "working"))
        self.clock.now += 1
        self.waking.look()
        [told] = self.autopilot.told("acme")["needs"]
        self.assertEqual((told["turn"], told["says"], self.state(task)),
                         (turn, "Nobody knows what came of this turn.", "yours"))
        self.assertEqual(len(self.calls()), 1)

    def test_a_place_is_free_where_only_the_end_of_the_program_was_not_seen(self):
        """The outcome had come, and the server ended before the agent had said its last words."""
        _, turn = self.at_work()
        self.stores(turn)
        self.waking.end()
        self.waking = self.server()
        self.assertIsNotNone(self.turn(turn)["ended"])
        self.does({"waits": True})
        for _ in range(3):
            self.hand()
        self.waking.look()
        self.until(lambda: len(self.calls()) == 4, "three more")


class Unseen(WakingCase):
    """The program ends, and the agent works on in Hermes's gateway."""

    LOST = {"status": 1, "notes": "Error: Gateway disconnected; turn outcome is unknown."}

    def test_a_turn_out_of_sight_is_unknown_and_what_comes_of_it_is_taken(self):
        for does in (self.LOST, {"dies": True}):
            with self.subTest(does=does):
                task, turn = self.at_work(**does)
                number = len(self.calls()) - 1
                self.go(number)
                self.until(lambda: self.turn(turn)["state"] == "unknown", "the state of the turn")
                self.assertEqual((self.state(task), self.shown("working")), ("working", [turn]))
                self.assertEqual(self.logged()[-1], ("unknown", task))
                self.waking.look()
                self.assertEqual(len(self.calls()), number + 1, "nothing begins it again")
                self.stores(turn)
                self.assertEqual((self.turn(turn)["how"], self.state(task)), ("done", "closed"))

    def test_without_a_gateway_nothing_can_come_of_it(self):
        task, turn = self.at_work(**self.LOST)
        self.gateway(False)
        self.go()
        [row] = self.ended(turn)
        self.assertEqual((row["how"], row["fault"], self.state(task)),
                         ("failed", "nothing", "yours"))

    def test_an_outcome_that_was_stored_is_not_doubted(self):
        task, turn = self.at_work(**self.LOST)
        self.stores(turn)
        self.go()
        [row] = self.ended(turn)
        self.assertEqual((row["state"], row["how"], self.state(task)), ("over", "done", "closed"))
        self.assertIsNone(row["unseen"])


class OpenElsewhere(WakingCase):
    """Hermes refuses a chat before the agent begins, as where the person has it open."""

    OPEN = {"status": 1, "refuses": "SESSION_NOT_OWNED"}
    WHY = "its chat is open in another window of Hermes"

    def asked(self, *does):
        """A turn that brings an answer to its chat, where the calls after the first do this."""
        self.does({"waits": True}, *does, {"waits": True})
        task, turn = self.hand()
        self.waking.look()
        self.waits(0)
        self.stores(turn, NEEDS)
        self.go()
        self.ended(turn)
        answered = self.autopilot.answer("acme", turn, "The newer one.", "page")
        self.waking.look()
        self.until(lambda: self.turn(answered)["not_before"], "the refusal")
        return task, answered

    def test_a_turn_waits_until_the_person_has_closed_its_chat(self):
        task, turn = self.asked(self.OPEN, self.OPEN)
        [told] = self.autopilot.told("acme")["working"]
        self.assertEqual((told["state"], told["held"], told["until"], self.state(task)),
                         ("waits", self.WHY, self.clock.now + 60, "working"))
        self.clock.now += 59
        self.waking.look()
        self.assertEqual(self.turn(turn)["state"], "waits")
        self.clock.now += 1
        self.waking.look()
        self.until(lambda: self.turn(turn)["not_before"] == self.clock.now + 60, "the second one")
        self.clock.now += 60
        self.waking.look()
        self.waits(3)
        self.assertIn("The newer one.", self.calls()[3]["said"])
        [told] = self.autopilot.told("acme")["working"]
        self.assertEqual((told["state"], told["held"]), ("running", ""))
        self.assertEqual([what for what, _ in self.logged()], [
            "on", "handed_over", "given", "asked", "answered", "given", "held"], "each once")
        self.stores(turn)
        self.go(3)
        [row] = self.ended(turn)
        self.assertEqual((row["how"], self.state(task)), ("done", "closed"))

    def test_the_longer_it_waits_the_more_seldom_it_is_tried(self):
        _, turn = self.asked(*[self.OPEN] * 9)
        waited, after = 0, []
        while len(after) < 7:
            until = self.turn(turn)["not_before"]
            after.append(until - self.clock.now)
            waited += after[-1]
            self.clock.now = until
            self.waking.look()
            self.until(lambda: self.turn(turn)["not_before"] not in (None, until), "the next one")
        self.assertEqual(after, [60, 60, 120, 240, 480, 600, 600])

    def test_the_others_are_not_held_up_by_it(self):
        self.asked(self.OPEN)
        _, other = self.hand()
        self.waking.look()
        self.waits(2)
        self.assertEqual(self.turn(other)["state"], "running")

    def test_each_word_of_hermes_has_a_reason(self):
        self.asked({"status": 1, "refuses": "MAX_CONCURRENT_SESSIONS"})
        [told] = self.autopilot.told("acme")["working"]
        self.assertEqual(told["held"], "Hermes has as many chats open as its settings allow")

    def test_a_word_that_is_new_has_one_too(self):
        self.asked({"status": 1, "refuses": "SOMETHING_NEW"})
        [told] = self.autopilot.told("acme")["working"]
        self.assertEqual(told["held"], waking.ELSE)

    def test_one_that_is_stopped_meanwhile_is_over(self):
        task, turn = self.asked(self.OPEN)
        self.autopilot.stop("acme", turn, "page")
        self.clock.now += 60
        self.waking.look()
        self.assertEqual((self.turn(turn)["how"], self.state(task), len(self.calls())),
                         ("stopped", "yours", 2))

    def test_a_chat_that_was_opened_before_the_second_go_has_said_all(self):
        """The work can be done, and the text would have the agent do it again."""
        self.does({"says": "I have put them in."}, self.OPEN)
        task, turn = self.hand()
        self.waking.look()
        [row] = self.ended(turn)
        self.assertEqual((row["how"], row["said"], self.state(task), len(self.calls())),
                         ("silent", "I have put them in.", "yours", 2))


class Failing(WakingCase):
    def test_nothing_begins_while_nobody_can_be_asked(self):
        """The tasks wait, and nothing of them comes back: the agent will be there again."""
        for why, breaks, mends in (
                ("no_agent", lambda: self.has("globex"), lambda: self.has("acme")),
                ("gone", self.command.stop, self.command.start),
                ("gone", lambda: self.has("acme", home=self.root / "none"),
                 lambda: self.has("acme")),
                ("old_gateway", lambda: self.marked(False), self.marked)):
            with self.subTest(why=why):
                breaks()
                _, turn = self.hand()
                with mock.patch.object(accounts, "hermes_command", return_value=None) \
                        if breaks == self.command.stop else mock.MagicMock():
                    self.waking.look()
                    self.waking.look()
                self.assertEqual((self.autopilot.rests("acme")["why"], self.turn(turn)["state"]),
                                 (why, "waits"))
                self.assertEqual(self.logged()[-1], ("held", None))
                self.assertEqual(self.logged()[-2][0], "handed_over", "it is said once")
                before = len(self.calls())
                mends()
                self.waking.look()
                self.ended(turn)
                self.assertGreater(len(self.calls()), before)
                self.assertIsNone(self.autopilot.rests("acme"))

    def test_one_begins_where_no_gateway_runs(self):
        """Hermes starts one then, which loads the plugin as it is now."""
        self.marked(False)
        self.gateway(False)
        _, turn = self.hand()
        self.waking.look()
        self.ended(turn)
        self.assertEqual((len(self.calls()), self.autopilot.rests("acme")), (2, None))

    def test_what_hermes_says_at_its_end_is_told_and_what_meets_every_task_has_all_wait(self):
        for why, (words, *_) in SEEN.items():
            with self.subTest(why=why):
                self.does({"status": 1, "says": words})
                tasks = [self.hand() for _ in range(5)]
                self.waking.look()
                turns = [turn for _, turn in tasks]
                if why == "nothing":        # a fault of each alone, for all that is known
                    rows = self.ended(*turns[:3])
                    self.assertEqual({(row["how"], row["fault"]) for row in rows},
                                     {("failed", why)})
                    self.assertEqual(self.state(tasks[0][0]), "yours")
                    told = self.autopilot.told("acme")["needs"][-1]["says"]
                    self.assertEqual(told, waking.asking.SAYS[why][0])
                    self.waking.look()
                    self.ended(*turns[3:])
                else:
                    self.cut_off(*turns[:3])
                    calls = len(self.calls())
                    self.waking.look()
                    self.assertEqual([self.turn(turn)["state"] for turn in turns], ["waits"] * 5)
                    self.assertEqual((self.autopilot.told("acme")["needs"], len(self.calls()),
                                      self.autopilot.rests("acme")["why"]), ([], calls, why))
                for task, _ in tasks:
                    self.tasks.close("acme", task, "dismissed", way="page")
                self.autopilot.rest("acme", None)

    def resting(self):
        """Two tasks: the model of the agent had no credit for one, and the other one waits."""
        self.does({"status": 1, "says": SEEN["no_credit"][0]})
        with mock.patch.object(autopilot, "AT_ONCE", 1):
            tasks = self.hand(), self.hand()
            self.waking.look()
            self.cut_off(tasks[0][1])
        self.does({"waits": True})
        self.waking.look()
        self.assertEqual(self.turn(tasks[1][1])["state"], "waits")
        return tasks

    def test_all_of_them_are_tried_again_after_an_hour(self):
        (_, cut), (_, waits) = self.resting()
        self.assertEqual(self.autopilot.told("acme")["rests"], {
            "why": "no_credit", "when": self.clock.now, "until": self.clock.now + HOUR,
            "says": "the plan or the credit of your agent's model is used up"})
        self.clock.now += HOUR - 1
        self.waking.look()
        self.assertEqual(self.turn(waits)["state"], "waits")
        self.clock.now += 1
        self.waking.look()
        self.assertEqual([self.turn(turn)["state"] for turn in (cut, waits)], ["running"] * 2)

    def test_the_time_that_hermes_names_holds_where_it_names_one(self):
        """It is told as so many hours and minutes, which needs no clock and no zone."""
        for says, why, seconds in (
                (SEEN["no_credit"][2], "no_credit", 2 * HOUR), (SEEN["busy"][0], "busy", 60),
                (SEEN["no_credit"][2].replace("(in 2h 00m)", "(in 75h 12m)"), "no_credit",
                 75.2 * HOUR),
                (SEEN["no_credit"][2].replace("(in 2h 00m)", "(in 2 weeks)"), "no_credit", HOUR),
                (SEEN["busy"][1], "busy", HOUR / 6),
                (SEEN["no_sign_in"][0] + " Limit resets at 12:32 (in 2h 00m).", "no_sign_in",
                 HOUR)):
            with self.subTest(says=says[-60:]):
                self.does({"status": 1, "says": says})
                task, turn = self.hand()
                self.waking.look()
                self.cut_off(turn)
                rests = self.autopilot.rests("acme")
                self.assertEqual((rests["why"], round(rests["until"] - self.clock.now)),
                                 (why, round(seconds)))
                self.tasks.close("acme", task, "dismissed", way="page")
                self.autopilot.rest("acme", None)

    def test_a_task_that_the_person_hands_over_ends_the_rest_at_once(self):
        self.resting()
        self.autopilot.hand_over("acme", self.task(), None, "program", why="it is due today")
        self.assertIsNotNone(self.autopilot.rests("acme"), "a program has mended nothing")
        self.waking.look()
        self.hand()
        self.waking.look()
        self.until(lambda: len(self.calls()) == 4, "three of the four that waited")

    def test_an_end_that_was_good_ends_the_rest(self):
        (task, turn), _ = self.resting()
        self.clock.now += HOUR
        with mock.patch.object(autopilot, "AT_ONCE", 1):
            self.waking.look()
            self.waits(1)
        session = self.turn(turn)["session"]
        self.assertEqual(self.calls()[1]["words"][-2:], ["--resume", session], "in its chat")
        self.assertIn(autopilot.CUT_OFF.partition("{at}")[0], self.calls()[1]["said"])
        self.stores(turn)
        self.go(1)
        self.ended(turn)
        self.assertEqual((self.state(task), self.autopilot.rests("acme")), ("closed", None))

    def test_an_agent_without_our_tools_for_this_job_is_not_asked(self):
        """What it stored would be of the other job, and it is given no word of this one."""
        for why, kept in (("no_tools", lambda: self.plugins(None)),
                          ("other_job", lambda: self.on("globex"))):
            with self.subTest(why=why):
                self.on()
                kept()
                _, turn = self.hand()
                self.waking.look()
                self.cut_off(turn)
                self.assertEqual((self.autopilot.rests("acme")["why"], self.calls()), (why, []))

    def test_the_settings_are_asked_for_once_until_they_are_written_anew(self):
        for _ in range(2):
            _, turn = self.hand()
            self.waking.look()
            self.ended(turn)
        self.assertEqual(len(list((self.place / "asked").iterdir())), 1)
        self.on("globex")
        _, turn = self.hand()
        self.waking.look()
        self.cut_off(turn)
        self.assertEqual(self.autopilot.rests("acme")["why"], "other_job")
        self.assertEqual(len(list((self.place / "asked").iterdir())), 2)

    def test_a_program_that_cannot_be_started_is_a_fault_without_a_word_in_the_log(self):
        with mock.patch.object(waking.subprocess, "Popen", side_effect=OSError("Send it to Ada")), \
                self.assertLogs("jobos.server", logging.ERROR) as logged:
            task, turn = self.hand()
            self.waking.look()
            [row] = self.ended(turn)
        self.assertEqual((row["how"], row["fault"], self.state(task)),
                         ("failed", "nothing", "yours"))
        self.assertNotIn("Ada", str(logged.output))


class Looking(WakingCase):
    def looks(self, every):
        """Have a thread look every so many seconds, as the server does."""
        stop = threading.Event()
        thread = waking.start(self.waking, stop, every)

        def end():
            stop.set()
            self.waking.end()
            thread.join(10)
            self.assertFalse(thread.is_alive())
        self.addCleanup(end)

    def test_what_a_command_writes_is_seen_without_a_word_of_it(self):
        self.does({"waits": True})
        self.looks(0.05)
        other = Store(self.root / "server.db", clock=self.clock)
        self.addCleanup(other.close)
        turn = other.autopilot.hand_over("acme", self.task(), None, "command")
        self.waits(0)
        other.autopilot.stop("acme", turn, "command")
        [row] = self.ended(turn)
        self.assertEqual(row["how"], "stopped")

    def test_who_says_so_need_not_wait_for_the_next_look(self):
        self.looks(600)
        self.does({"waits": True})
        self.hand()
        self.waking.wake()
        self.waits(0)

    def test_a_turn_that_ends_lets_the_next_one_begin_at_once(self):
        self.does({"says": "Done."})
        with mock.patch.object(autopilot, "AT_ONCE", 1):
            turns = [self.hand()[1] for _ in range(3)]
            self.looks(600)
            self.ended(*turns)

    def test_a_look_that_fails_ends_nothing_and_is_named_once(self):
        real, looks = self.waking.look, []

        def fails():
            looks.append(True)
            if len(looks) < 4:
                raise ValueError("Send it to Ada")
            real()
        self.does({"waits": True})
        self.hand()
        with mock.patch.object(self.waking, "look", fails), \
                self.assertLogs("jobos.server", logging.ERROR) as logged:
            self.looks(0.01)
            self.waits(0)
        self.assertEqual(len(logged.output), 1)
        self.assertIn("ValueError", logged.output[0])
        self.assertNotIn("Ada", logged.output[0])


class Serving(WakingCase):
    """The same in a server that runs."""

    def serve(self):
        real, stop, ready = waking.Waking, threading.Event(), threading.Event()

        def made(*given):
            self.servers.append(real(*given))
            return self.servers[-1]

        patch = mock.patch.object(waking, "Waking", made)
        patch.start()
        self.addCleanup(patch.stop)
        thread = threading.Thread(target=run.serve, args=(self.dirs, "127.0.0.1:0", stop, ready))
        thread.start()

        def end():
            stop.set()
            thread.join(60)
            self.assertFalse(thread.is_alive(), "the server does not end")
        self.addCleanup(end)
        self.assertTrue(ready.wait(30))
        return end

    def test_a_server_works_what_waits_and_ends_while_the_agent_is_at_work(self):
        self.does({"waits": True})
        _, turn = self.hand()
        with mock.patch.object(run, "store_path", lambda dirs: self.root / "server.db"), \
                mock.patch.object(threading, "excepthook") as raised:
            end = self.serve()
            self.waits(0)
            end()
            self.assertFalse(gone(self.calls()[0]["pid"]))
            self.assertEqual(self.turn(turn)["state"], "running")
            self.serve()()
            self.go()
            self.all_gone([self.calls()[0]["pid"]])
            self.until(lambda: not any(one.name == "jobos-turn" for one in threading.enumerate()),
                       "the end of the threads")
        raised.assert_not_called()      # as where one writes into records that are closed
        self.assertEqual((self.turn(turn)["state"], len(self.calls())), ("unknown", 1))


if __name__ == "__main__":
    unittest.main()
