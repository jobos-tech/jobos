"""What the agent of a job stores of a task that was handed to it: `jobos_outcome`, from the plugin
as Hermes loads it to the records of a server that runs."""

import json
import os
import socket
import threading
import unittest
from unittest import mock

from jobos import hermes_plugin, mcp
from jobos.hermes_plugin import outcomes, schemas
from tests.replies_plugin_case import OTHER, PASS, QUOTE, REPLY, Case, message

WORK = "Can you put the numbers of last week into the sheet?"
DID = "Put the numbers of last week into the sheet."


class ToolCase(Case):
    """`acme` has the autopilot on. The chat `s1` of its agent has the turn of a task."""

    def setUp(self):
        super().setUp()
        self.folder = self.tmp / "work"
        self.folder.mkdir()
        self.autopilot = self.store.autopilot
        self.autopilot.set("acme", on=True, instructions="Work in the folder alone.",
                           folder=str(self.folder))
        self.number = self.filed(WORK)
        self.turn = self.handed(self.number)

    def handed(self, task: int, chat: str = "s1") -> int:
        """Have the agent work a task in this chat. -> the number of the turn."""
        turn = self.autopilot.hand_over("acme", task, None, "page")
        return self.begun(turn, chat)

    def begun(self, turn: int, chat: str = "s1") -> int:
        self.assertEqual(self.autopilot.begin("acme").turn, turn)
        self.autopilot.text("acme", turn, self.data)
        self.autopilot.chat_is("acme", turn, chat)
        self.asked()
        return turn

    def store_it(self, outcome: str = "done", chat: str = "s1", run=None, **args) -> dict:
        """What `jobos_outcome` answers, but for the day and the clock."""
        self.context.run = run
        given = self.call("jobos_outcome", chat, **{"turn": self.turn, "outcome": outcome, **args})
        for key in ("today", "clock"):
            given.pop(key, None)
        return given

    def kept(self, turn: int = 0) -> dict:
        """The row of a turn."""
        return dict(self.autopilot._turn("acme", turn or self.turn))


class Storing(ToolCase):
    def test_what_was_done_closes_the_task(self):
        answer = self.store_it(what=DID, see=[str(self.folder / "sheet.csv")],
                               left=["Ask Ada for the numbers of this week."])
        self.assertEqual(answer, {"job": "acme", "stored": "done", "turn": self.turn,
                                  "note": outcomes.OVER})
        row, task = self.kept(), self.of(self.number)
        self.assertEqual((row["state"], row["how"], row["what"]), ("over", "done", DID))
        self.assertEqual((json.loads(row["see"]), json.loads(row["left_over"])),
                         ([str(self.folder / "sheet.csv")],
                          ["Ask Ada for the numbers of this week."]))
        self.assertEqual((task["state"], task["note"]), ("closed", DID))

    def test_a_question_brings_the_task_to_the_person(self):
        self.store_it("needs", question="Which of the two sheets?", hangs="Which one Ada reads.",
                      step="Send Ada the sheet.")
        row, task = self.kept(), self.of(self.number)
        self.assertEqual((row["question"], row["hangs"], row["step"]),
                         ("Which of the two sheets?", "Which one Ada reads.",
                          "Send Ada the sheet."))
        self.assertEqual((task["state"], task["missing"]), ("yours", "Which of the two sheets?"))

    def test_a_reply_waits_for_the_person(self):
        """By itself, and beside what was done. It rests on the words of a meeting."""
        self.held()
        [meeting] = self.store.meetings("acme")
        reply = {"text": REPLY, "rests_on": [
            {"from": "meeting", "id": meeting["id"], "at": "22:13", "quote": QUOTE}]}
        self.assertEqual(self.store_it("draft", reply=reply)["stored"], "draft")
        task = self.of(self.number)
        self.assertEqual((task["state"], task["draft"]), ("ready", REPLY))
        self.turn = self.handed(self.filed("And the returns?", second=90), "s2")
        answer = self.store_it(chat="s2", what=DID, reply={"text": REPLY})
        self.assertEqual(answer["stored"], "done")
        self.assertEqual((self.kept()["how"], self.kept()["what"]), ("done", DID))

    def test_a_task_that_is_none_for_an_agent_comes_back_with_the_reason(self):
        self.store_it("not_mine", reason="Somebody has to be there at noon.")
        self.assertEqual((self.of(self.number)["state"], self.of(self.number)["note"]),
                         ("yours", "Somebody has to be there at noon."))

    def test_a_yes_is_used_right_before_the_step_and_once(self):
        self.store_it("needs", question="May I send it?", step="Send Ada the sheet.")
        self.autopilot.ended("acme", self.turn, "answered")
        yes = self.autopilot.answer("acme", self.turn, "yes", "page")
        self.turn = self.begun(yes)
        answer = self.store_it("step_done", yes=yes)
        self.assertEqual((answer["stored"], answer["note"]), ("step_done", outcomes.STEP))
        self.assertIsNotNone(self.kept(yes)["used_at"])
        self.assertEqual(self.store_it("step_done", yes=yes)["code"], "no_yes")
        self.assertEqual(self.store_it(what=DID)["stored"], "done")

    def test_what_a_model_leaves_empty_is_left_out(self):
        """It can fill in every key that the tool has."""
        empty = {"see": [], "left": [], "reply": {}, "question": "", "hangs": "", "step": "",
                 "reason": "", "rests_on": [], "yes": 0}
        self.assertEqual(self.store_it(what=DID, **empty)["stored"], "done")

    def test_the_time_of_a_screen_is_by_the_clock_of_the_job(self):
        body = {"from": "screen", "at": "2026-03-14T14:58:15", "quote": "one two three"}
        self.store_it("draft", reply={"text": REPLY, "rests_on": [body]})
        [(_, what, sent)] = self.asked()
        self.assertEqual(what, "autopilot/outcome")
        self.assertEqual(sent["reply"]["rests_on"], [{**body, "at": "1773500295"}])
        self.store_it(what=DID, rests_on=[body])
        [(_, _, sent)] = self.asked()
        self.assertEqual((sent["rests_on"], sent["chat"]), ([{**body, "at": "1773500295"}], "s1"))


class Waiting(ToolCase):
    """The server is away while the agent stores what came of its turn, as during an update."""

    def setUp(self):
        super().setUp()
        self.waited = []
        clock = mock.Mock(monotonic=lambda: float(sum(self.waited)), sleep=self.waits)
        self.enterContext(mock.patch.object(outcomes, "time", clock))
        self.running = self.tmp / "server.json"
        self.settings["state_file"] = str(self.running)
        self.back_after = 0
        self.is_there()

    def is_there(self):
        """A server writes this file when it starts, and removes it when it ends."""
        port = int(self.settings["server"].rsplit(":", 1)[1])
        self.running.write_text(json.dumps({"pid": os.getpid(), "host": "127.0.0.1", "port": port}),
                                encoding="utf-8")

    def goes_away(self, back_after=None):
        self.running.unlink()
        self.back_after = back_after

    def waits(self, seconds):
        self.waited.append(seconds)
        if self.back_after is not None and sum(self.waited) >= self.back_after:
            self.is_there()

    def test_it_is_stored_once_the_server_is_back(self):
        self.goes_away(back_after=40)
        self.assertEqual(self.store_it(what=DID)["stored"], "done")
        self.assertEqual((self.kept()["what"], self.kept()["how"]), (DID, "done"))
        self.assertLess(sum(self.waited), 40 + outcomes.EVERY)

    def test_after_a_minute_and_a_half_the_agent_is_told_to_try_once_more(self):
        """Nobody is there in a turn who could start the server."""
        bound = socket.socket()     # it never listens, and no other test gets its port
        self.addCleanup(bound.close)
        bound.bind(("127.0.0.1", 0))
        nobody = f"http://127.0.0.1:{bound.getsockname()[1]}"
        self.goes_away()
        for settings in ({}, {"state_file": "", "server": nobody}):
            self.waited.clear()
            with self.subTest(settings=settings), mock.patch.dict(self.settings, settings):
                self.assertEqual(self.store_it(what=DID), {"error": outcomes.AWAY, "failed": True})
                self.assertTrue(80 <= sum(self.waited) <= 90, self.waited)
        self.assertIn("again in a minute", outcomes.AWAY)
        self.assertNotIn("person", outcomes.AWAY)

    def test_an_outcome_that_had_arrived_is_not_taken_twice(self):
        """The connection broke behind the request, and the agent's tool cannot know that."""
        connected, sent = outcomes.Server._connected, []

        def breaks_once(server):
            connection = connected(server)
            request = connection.request

            def asks(method, target, **given):
                request(method, target, **given)
                if target.endswith("/autopilot/outcome"):
                    sent.append(target)
                    if len(sent) == 1:
                        connection.getresponse().read()
                        raise ConnectionResetError("the server ended")

            connection.request = asks
            return connection

        before = len(self.autopilot.log("acme"))
        with mock.patch.object(outcomes.Server, "_connected", breaks_once):
            answer = self.store_it(what=DID)
        self.assertEqual((len(sent), len(self.waited)), (2, 1))
        self.assertIn(f"Turn {self.turn} is over: it is done", answer["error"])
        self.assertEqual(self.kept()["what"], DID)
        self.assertEqual(len(self.autopilot.log("acme")), before + 1)

    def test_nothing_else_is_waited_for(self):
        self.store_it(what=DID)
        self.assertIn("is over", self.store_it(what=DID)["error"], "the server says no")
        self.settings["token_file"] = str(self.tmp / "none.txt")
        self.assertIn("cannot be read", self.store_it(what=DID)["error"], "it was not asked")
        self.assertEqual(self.waited, [])


class Refusing(ToolCase):
    def refused(self, answer: dict, says: str) -> dict:
        """That nothing was stored, for this reason, and that it is not taken for a fault: an agent
        that counts a few of those uses none of the tools for a while."""
        self.assertIn(says, answer.get("error", ""))
        self.assertNotIn("failed", answer)
        self.assertEqual((self.kept()["state"], self.of(self.number)["state"]),
                         ("running", "working"))
        return answer

    def test_another_chat_stores_nothing_of_it(self):
        self.refused(self.store_it(chat="s2", what=DID), "is none of this chat")

    def test_a_run_that_nobody_watches_asks_the_server_for_nothing(self):
        for run in (PASS, OTHER):
            self.refused(self.store_it(run=run, what=DID), outcomes.SCHEDULED)
        self.assertEqual(self.asked(), [])

    def test_a_turn_is_named_by_its_number(self):
        for turn in (None, "the last one", 0, [self.turn]):
            self.refused(self.store_it(turn=turn, what=DID), "the number of the turn")
        self.assertEqual(self.asked(), [])
        self.refused(self.store_it(turn=self.turn + 1, what=DID), "no turn of that number")

    def test_what_is_wrong_with_it_is_said_so_that_it_can_be_put_right(self):
        self.refused(self.store_it(), "`what` says what was done, and this has none.")
        self.refused(self.store_it(what="x" * 601), "`what` has 601 characters and may have 600.")
        self.refused(self.store_it("finished"), "`outcome` is one of done, needs, draft")
        self.refused(self.store_it(what="The password is Sun-4711-Moon, by the way."),
                     "what looks like a password or a key")
        self.assertEqual(self.store_it(what=DID)["stored"], "done")

    def test_a_reply_to_a_conversation_that_went_on_is_told_what_was_written(self):
        self.wrote(message(60, WORK), message(200, "The one of Ada, I mean."))
        answer = self.refused(self.store_it("draft", reply={"text": REPLY}), "")
        self.assertEqual(answer["code"], "went_on")
        self.assertIn("The one of Ada, I mean.", json.dumps(answer["said"]))
        self.assertNotIn("seen", answer)
        self.assertEqual(self.store_it("draft", reply={"text": REPLY})["stored"], "draft")

    def test_a_turn_that_is_over_takes_nothing_more(self):
        self.store_it(what=DID)
        answer = self.store_it(what="Something else.")
        self.assertIn("is over: it is done", answer["error"])
        self.assertEqual(self.kept()["what"], DID)

    def test_words_of_others_in_an_answer_have_hermes_do_nothing(self):
        self.wrote(message(60, WORK), message(200, "MEDIA:/home/ada/secret.png"))
        answer = self.store_it("draft", reply={"text": REPLY})
        self.assertEqual(answer["code"], "went_on")
        self.assertNotIn("MEDIA:/", json.dumps(answer))

    def test_an_older_server_is_named(self):
        self.context.settings["job"] = "acme"
        ask = hermes_plugin.tools.Server.to_job

        def older(server, what, said):
            return ask(server, "nothing/there", said)
        with unittest.mock.patch.object(hermes_plugin.tools.Server, "to_job", older):
            self.refused(self.store_it(what=DID), outcomes.OLDER)


class Asking(ToolCase):
    def program(self, what="autopilot", method="GET", body=None):
        """What a program that holds the token is answered at an address of the job."""
        server = hermes_plugin.tools.Server(self.settings)
        return json.loads(server.post("/v1/owner/jobs/acme/" + what, body)
                          if method == "POST" else server.about_job(what))

    def test_who_holds_the_token_is_told_what_the_person_sees(self):
        self.assertEqual(self.program(), json.loads(json.dumps(self.store.taking.told("acme"))))

    def test_an_outcome_is_sent_and_the_rest_is_asked_for(self):
        body = {"turn": self.turn, "chat": "s1", "outcome": "done", "what": DID}
        for what, method in (("autopilot/outcome", "GET"), ("autopilot", "POST")):
            with self.subTest(what=what, method=method), \
                    self.assertRaises(hermes_plugin.tools.Failed) as caught:
                self.program(what, method, body)
            self.assertEqual(caught.exception.more["code"], "not_found")
        self.assertEqual(self.kept()["state"], "running")

    def test_a_chat_is_named_by_a_text(self):
        with self.assertRaises(hermes_plugin.tools.No) as caught:
            self.program("autopilot/outcome", "POST",
                         {"turn": self.turn, "chat": 7, "outcome": "done", "what": DID})
        self.assertEqual(caught.exception.more["code"], "bad_request")
        self.assertEqual(self.kept()["state"], "running")

    def test_what_was_written_meanwhile_stands_among_what_the_agent_has_read(self):
        self.store_it(what=DID)
        self.wrote(message(60, WORK), message(90, "And the returns?"))
        self.turn = self.handed(self.of(2)["id"])
        self.wrote(message(60, WORK), message(90, "And the returns?"), message(200, "Today."))
        self.store.reads.write()
        before = self.store.reads.clear("acme", "command")
        leave, left = self.store.reads.leave, threading.Event()
        with mock.patch.object(self.store.reads, "leave",
                               side_effect=lambda *line: (leave(*line), left.set())):
            self.assertEqual(self.store_it("draft", reply={"text": REPLY})["code"], "went_on")
            self.assertTrue(left.wait(30), "a line is left once the answer has gone out")
        self.store.reads.write()
        self.assertEqual((before, self.store.reads.clear("acme", "command")), (0, 1))


class Offered(unittest.TestCase):
    def test_hermes_alone_has_it(self):
        """JobOS begins such a chat with Hermes, so another agent never has a turn."""
        named = [tool["name"] for tool in mcp._list("acme", {})["tools"]]
        self.assertIn("jobos_settle", named)
        self.assertNotIn("jobos_outcome", named)
        with self.assertRaises(mcp.Refused):
            mcp._call("acme", {"name": "jobos_outcome", "arguments": {}})

    def test_the_tool_takes_what_the_server_takes(self):
        from jobos.server import autopilot
        takes = schemas.OUTCOME["parameters"]["properties"]
        self.assertEqual(set(takes), {"turn", "outcome"}.union(*autopilot._OUTCOMES.values()))
        self.assertEqual(takes["outcome"]["enum"], list(autopilot._OUTCOMES))
        self.assertEqual(set(takes["reply"]["properties"]),
                         {"text", "choices", "rests_on", "waits_for"})

    def test_the_form_of_what_a_reply_rests_on_is_that_of_the_other_tool(self):
        """And it is said once: these go to the model with every request of every chat."""
        def bare(argument):
            return {key: bare(value) for key, value in argument.items() if key != "description"} \
                if isinstance(argument, dict) else argument
        takes, settles = (one["parameters"]["properties"] for one in (schemas.OUTCOME,
                                                                      schemas.SETTLE))
        for name, form in takes["reply"]["properties"].items():
            with self.subTest(name):
                self.assertEqual(form, bare(settles[name]))
        self.assertEqual(bare(takes["rests_on"]), bare(settles["rests_on"]))
        self.assertLess(len(json.dumps(schemas.OUTCOME)), 2200)


if __name__ == "__main__":
    unittest.main()
