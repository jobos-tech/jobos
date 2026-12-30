"""`jobos_settle`: what the server is told of a result, and what the agent is told of the answer."""

import json
import re
import unittest
from pathlib import Path
from unittest import mock

from jobos import mcp
from jobos.hermes_plugin import schemas, tasks
from jobos.server import app, drafts, looks
from jobos.server.refused import Refused
from tests import replies_plugin_case
from tests.replies_plugin_case import (ASKED, OTHER, OTHER_CHAT, PASS, QUOTE, REPLY, message, own)
from tests.test_prepared import ASKS
from tests.test_replies_plugin_tasks import OLDER
from tests.test_rests_secrets import PASSWORD

TEXT = schemas.SETTLE["description"]
PUT_RIGHT = "Where it refuses, nothing is stored and the answer says why: put that right"


class Storing(replies_plugin_case.Case):
    def test_a_reply_is_stored_with_what_it_rests_on(self):
        meeting, task = self.held(), self.filed()
        self.tasks(task=task)
        self.assertEqual(
            self.settle(task, what="whether the count has the returns", to_do="send the list",
                        by="2026-03-16", waits_for="Ada Example",
                        rests_on=[{"from": "meeting", "id": meeting["id"], "quote": QUOTE}]),
            {"job": "acme", "stored": [task], "left": [], "comes": "page"})
        now = self.of(task)
        [draft] = now["drafts"]
        self.assertEqual(
            [now[key] for key in ("state", "what", "to_do", "by", "whom")],
            ["ready", "whether the count has the returns", "send the list", "2026-03-16",
             "Ada Example"])
        self.assertEqual((draft["text"], draft["writer"], [one["quote"] for one in
                                                           draft["rests_on"]]),
                         (REPLY, "chat", [QUOTE]))

    def test_one_reply_answers_several(self):
        first, second = self.filed(), self.filed("And the south ones?", 90)
        self.tasks(task=second)
        self.assertEqual(self.settle(first, second)["stored"], [first, second])
        self.assertEqual([part["id"] for part in self.of(first)["parts"]], [second])

    def test_the_person_chooses_between_two(self):
        task = self.filed("Is Thursday or Friday better?")
        self.tasks(task=task)
        choices = [{"label": "Thursday", "text": "Thursday, please."},
                   {"label": "Friday", "text": "Friday, please."}]
        self.assertEqual(self.settle(task, choices=choices)["comes"], "page")
        self.assertEqual([(one["label"], one["text"]) for one in self.of(task)["drafts"]],
                         [("Thursday", "Thursday, please."), ("Friday", "Friday, please.")])

    def test_each_other_outcome_and_none_of_them_comes_to_the_person(self):
        for outcome, more, state in (
                ("missing", {"text": "whether they were counted twice"}, "yours"),
                ("to_do", {"to_do": "count them again"}, "yours"),
                ("waiting", {"waits_for": "Ada Example"}, "waiting"), ("taken", {}, "working"),
                ("open", {}, "yours"), ("nothing", {"text": "It was thanks."}, "closed"),
                ("open", {}, "yours"), ("done", {}, "closed")):
            with self.subTest(outcome=outcome):
                task = self.filed()
                self.assertEqual(self.settle(task, outcome=outcome, **more),
                                 {"job": "acme", "stored": [task], "left": []})
                self.assertEqual(self.of(task)["state"], state)

    def test_a_model_that_takes_a_task_is_given_the_reply_that_is_still_to_be_sent(self):
        task = self.filed()
        self.tasks(task=task)
        self.settle(task, to_do="count them again")
        self.assertEqual(self.settle(task, outcome="taken"),
                         {"job": "acme", "stored": [task], "left": [],
                          "to_send": [{"task": task, "label": "", "text": REPLY}]})
        self.assertEqual(self.of(task)["state"], "ready")

    def test_what_a_result_leaves_out_stays_and_an_empty_text_takes_it_away(self):
        task = self.filed()
        self.settle(task, outcome="to_do", what="whether it has them", to_do="count them again")
        self.tasks(task=task)
        self.settle(task)
        self.assertEqual((self.of(task)["what"], self.of(task)["to_do"]),
                         ("whether it has them", "count them again"))
        self.settle(task, to_do="", what="")
        self.assertEqual((self.of(task)["what"], self.of(task)["to_do"]),
                         ("whether it has them", ""))

    def test_an_empty_day_takes_the_day_away_and_leaves_what_is_to_be_done(self):
        """So a person who says in a chat that the day no longer holds is rid of it."""
        task = self.filed()
        day = "2026-03-16"
        for given, kept in (({"by": day}, day), ({}, day), ({"by": None}, day), ({"by": ""}, None)):
            with self.subTest(given):
                self.settle(task, outcome="to_do", to_do="count them again", **given)
                self.assertEqual((self.of(task)["to_do"], self.of(task)["by"]),
                                 ("count them again", kept))

    def test_a_word_of_the_person_stays_with_the_reply_that_it_is_about(self):
        task = self.filed()
        self.tasks(task=task)
        self.settle(task)
        self.settle(task, text="No, apart from Monday on.", word="shorter")
        self.assertEqual([(one["text"], one["back"] and one["back"]["word"])
                          for one in self.of(task)["drafts"]],
                         [(REPLY, "shorter"), ("No, apart from Monday on.", None)])

    def test_the_letters_of_every_script_are_stored_as_they_are(self):
        task = self.filed()
        self.tasks(task=task)
        text = "Ja, Zo\u00eb: \u4e09\u6708. \U0001f600"
        self.settle(task, text=text)
        self.assertEqual(self.of(task)["drafts"][0]["text"], text)


class WhatIsSent(replies_plugin_case.Case):
    def test_a_key_that_a_model_filled_in_with_nothing_is_left_out(self):
        task = self.filed()
        self.tasks(task=task)
        self.settle(task, what="", choices=[], rests_on=[], by=None, waits_for="", same_as=0,
                    word="")
        self.assertEqual(set(self.sent()), {"tasks", "outcome", "text", "writer", "seen"})

    def test_a_day_stays_where_a_model_filled_in_every_key_with_nothing(self):
        """Nobody is told that a day is gone, so it goes only where that can be meant."""
        for more, goes in (({}, True), ({"to_do": ""}, True), ({"what": None}, True),
                           ({"what": ""}, False), ({"choices": []}, False), ({"same_as": 0}, False)):
            with self.subTest(more):
                task = self.filed()
                self.settle(task, outcome="to_do", by="", **({"to_do": "count them"} | more))
                self.assertEqual(self.sent().get("by", "left out"), "" if goes else "left out")

    def test_a_model_says_nothing_of_who_writes_or_of_what_was_given(self):
        task = self.filed()
        was = self.given(task)
        self.settle(task, writer="pass", seen="1798000000000", look=57)
        body = self.sent()
        self.assertEqual((body["writer"], body["seen"], "look" in body), ("chat", was, False))

    def given(self, task, chat="s1"):
        """Give a chat the task. What the server says of the conversation then."""
        self.tasks(task=task, chat=chat)
        self.asked()
        return drafts.for_chat(self.store, self.data, "acme", task, self.by)["seen"]

    def test_the_plugin_sends_the_newest_message_that_it_gave_in_this_chat(self):
        task = self.filed()
        was = self.given(task)
        self.wrote(message(90, "It is for the order."))
        now = self.given(task, chat="s2")
        self.assertNotEqual(now, was)
        self.settle(task)
        self.assertEqual(self.sent()["seen"], was)
        self.settle(task, chat="s2")
        self.assertEqual(self.sent()["seen"], now)

    def test_a_reply_to_what_this_chat_was_not_given_is_none(self):
        """The list gives the beginning of a message and nothing of the talk around it."""
        task, other = self.filed(), self.filed(chat=OTHER_CHAT)
        self.given(task, chat="s2")
        self.given(other)
        self.tasks()
        self.asked()
        self.assertEqual(self.settle(task), {
            "error": f"This chat was not given task {task} by jobos_tasks, or JobOS was started "
                     "anew since. A reply is stored only to a conversation that the chat was "
                     "given."})
        self.assertEqual(self.asked(), [])
        self.assertEqual(self.of(task)["drafts"], [])
        self.assertEqual(self.settle(task, outcome="done")["stored"], [task])

    def test_the_time_of_a_screen_is_sent_as_a_moment(self):
        """The server reads a time without its offset by a clock of its own."""
        at, task = self.screen("204 boxes in all"), self.filed()
        self.tasks(task=task)
        rests_on = [{"from": "screen", "at": "2026-03-14T12:15:00.000",
                     "quote": "204 boxes in all"}]
        self.assertEqual(self.settle(task, rests_on=rests_on)["stored"], [task])
        self.assertEqual(self.sent()["rests_on"][0]["at"], at)
        self.settle(task, rests_on=[{**rests_on[0], "at": "2026-03-14T13:15:00.000+01:00"}])
        self.assertEqual(self.sent()["rests_on"][0]["at"], at)
        self.assertEqual(self.settle(task, rests_on=[{**rests_on[0], "at": "noon"}])["error"],
                         "`at` is 'noon', which is not a moment like 2026-03-14T10:17:30.")

    def test_a_time_of_anything_else_can_be_one_that_nobody_reads(self):
        """A line of a transcript begins with the time of the day alone."""
        meeting, task = self.held(), self.filed()
        self.tasks(task=task)
        for at, sent in (("10:34:20", None), ("2026-03-14T10:34:20", "1773484460")):
            with self.subTest(at=at):
                self.assertEqual(self.settle(task, rests_on=[
                    {"from": "meeting", "id": meeting["id"], "at": at, "quote": QUOTE}])["stored"],
                    [task])
                self.assertEqual(self.sent()["rests_on"][0].get("at"), sent)

    def test_what_is_no_list_or_no_number_is_refused(self):
        self.context.run = None
        for given in (None, "the first", [], ["the first"], [0]):
            with self.subTest(tasks=given):
                self.assertEqual(self.call("jobos_settle", tasks=given, outcome="done")["error"],
                                 f"`tasks` is {given!r}, which is not a list of the numbers of "
                                 "tasks.")
        task = self.filed()
        for given in (task, str(task), [str(task)]):
            with self.subTest(tasks=given):
                self.assertEqual(self.call("jobos_settle", tasks=given, outcome="done")["stored"],
                                 [task])
                self.settle(task, outcome="open")
        self.tasks(task=task)
        for things in ("the meeting", ["the meeting"], {"from": "chat"}, 7):
            with self.subTest(rests_on=things):
                self.assertEqual(self.settle(task, rests_on=things)["error"],
                                 "`rests_on` is a list of things, each an object.")


class Refusals(replies_plugin_case.Case):
    """Each refusal of the server, as the agent is told it."""

    def refusals(self):
        """The words of the server for each refusal that can come of a result, with what is stored
        in what run, and what the agent is told."""
        task = self.filed()
        self.tasks(task=task)
        thing = {"from": "chat", "quote": "the count of the south shelves"}
        rows = {
            "bad_request": ({"outcome": "send"}, "`outcome` is one of reply, missing, nothing, "
                                                 "to_do, waiting, taken, done, open."),
            "unattended": ({"outcome": "done", "run": OTHER},
                           "JobOS takes a reply from a chat with the person and from its own runs. "
                           "This run is none of these, or Hermes did not say what it is, so "
                           "nothing was stored."),
            "not_here": ({"outcome": "nothing", "run": PASS},
                         "`nothing` is not stored from here. This run may store `done`, `to_do`, "
                         "`open`."),
            "not_yours": ({"outcome": "done", "run": PASS},
                          f"Task {task} is none of those that were set aside as answered or as too "
                          "short."),
            "not_there": ({"rests_on": [thing]},
                          "The first thing that it rests on is not there. The chat has: \"Did the "
                          "count of the north shelves include the returns?\" at 2026-03-14 10:16."),
            "too_long": ({"text": "w" * 1612},
                         "The reply has 1,612 characters and may have 1,500."),
            "secret": ({"text": f"It is password: {PASSWORD}"},
                       "The result holds what looks like a password or a key."),
            "bad_day": ({"by": "2025-03-13"},
                        "`by` is 2025-03-13, which is over. A day is written YYYY-MM-DD.")}
        for code, (args, sentence) in rows.items():
            yield code, sentence, self.settle(task, **args)
        yield "no_task", "This job has no task 99.", self.settle(99, outcome="done")
        self.wrote(message(90, "It is for the order."))
        yield ("went_on", "The conversation went on meanwhile. What came since stands under "
                          "`said`.", self.settle(task))
        self.wrote(message(60, f"{ASKED} And the south ones?", edited=True))
        yield ("went_on", "The conversation is not as it was: a message of it was edited, deleted "
                          "or read only now. `tasks` and `said` have it as it is.",
               self.settle(task))
        self.stored(task, outcome="done")
        yield "closed", f"Task {task} is closed by now: it is done.", self.settle(
            task, outcome="to_do", to_do="count them")

    def test_each_answer_of_the_server_reaches_the_model_as_a_sentence(self):
        met = []
        for code, sentence, given in self.refusals():
            with self.subTest(code=code, sentence=sentence):
                self.assertEqual((given["code"], given["error"]), (code, sentence))
                # The server has done its work. An agent counts a failure against all of the tools.
                self.assertNotIn("failed", given)
                self.assertNotIn("seen", given)
            met.append(code)
        source = "".join(Path(module.__file__).read_text(encoding="utf-8")
                         for module in (drafts, looks))
        named = set(re.findall(r'Refused\(4\d\d, "(\w+)"', source))
        self.assertEqual(named - set(met) - {"not_allowed"}, {"no_look"})

    def test_no_answer_asks_the_model_for_anything(self):
        for code, _, given in self.refusals():
            with self.subTest(code=code):
                self.assertNotRegex(given["error"], ASKS)
        for text in (*tasks.LISTS.values(), tasks.NEVER_READ, tasks.NOT_GIVEN,
                     *tasks.STATES.values(), *tasks.WHY.values()):
            with self.subTest(text=text):
                self.assertNotRegex(text, ASKS)

    def test_the_text_of_the_tool_says_what_to_do_after_each_refusal(self):
        of = {"went_on": "Where the conversation went on meanwhile, read the new messages under "
                         "`said` and decide again.",
              "closed": "A task that is closed needs nothing more."}
        for code, _, _ in self.refusals():
            with self.subTest(code=code):
                self.assertIn(of.get(code, PUT_RIGHT), TEXT)

    def test_a_word_that_an_outcome_does_not_keep(self):
        """The sentence asks something, and so the text of the tool does as well."""
        refused = Refused(400, "bad_request", "`waiting` stores no `by`. Leave it out, and tell "
                                              "the person that it is not kept with the task.")
        with mock.patch.object(drafts, "settle", side_effect=refused):
            self.assertEqual(self.settle(12, outcome="waiting", waits_for="Ada Example",
                                         by="2026-03-16"),
                             {"code": "bad_request", "error": str(refused)})
        self.assertIn(
            "a `to_do` keeps all but `text`, a `nothing` keeps `text` alone and a `waiting` "
            "`waits_for` alone, and `taken`, `done` and `open` keep none: leave the others out, "
            "and tell the person that they are not kept with the task.",
            schemas.SETTLE["parameters"]["properties"]["outcome"]["description"])

    def test_where_the_conversation_went_on_the_agent_is_given_what_came(self):
        task = self.filed()
        self.tasks(task=task)
        self.wrote(message(90, f"Try password: {PASSWORD}"), own(95, "Wait."))
        given = self.settle(task)
        self.assertEqual([(one["own"], one["text"]) for one in given["said"]],
                         [(False, "Try password: [password left out]"), (True, "Wait.")])
        self.assertEqual(self.of(task)["drafts"], [])

    def test_the_next_reply_is_held_against_what_the_refusal_gave(self):
        task = self.filed()
        self.tasks(task=task)
        self.wrote(message(90, "It is for the order."))
        self.assertEqual(self.settle(task)["code"], "went_on")
        self.assertEqual(self.settle(task, chat="s2")["error"][:14], "This chat was ")
        self.assertEqual(self.settle(task)["stored"], [task])
        self.wrote(message(90, "It is for the order of May.", edited=True))
        given = self.settle(task)
        self.assertEqual((given["code"], [one["text"] for one in given["tasks"]],
                          [one["text"] for one in given["said"]]),
                         ("went_on", [ASKED], ["It is for the order of May."]))
        self.assertEqual(self.settle(task)["stored"], [task])

    def test_a_day_that_is_over_is_told_with_the_day_that_it_is(self):
        """A model takes the day from when it was trained, or from when the chat began."""
        given = self.call("jobos_settle", tasks=[self.filed()], outcome="to_do", to_do="count",
                          by="2025-03-13")
        self.assertEqual((given["code"], given["today"]), ("bad_day", "2026-03-14"))

    def test_an_older_server_is_told_in_one_sentence(self):
        with mock.patch.object(app, "OWNERS", app.OWNERS[1:]):
            self.assertEqual({"error": OLDER}, self.settle(12, outcome="done"))

    def test_a_server_that_fails_is_a_failure(self):
        with mock.patch.object(drafts, "settle", side_effect=ValueError):
            self.assertIs(self.settle(12, outcome="done")["failed"], True)


class OverMcp(replies_plugin_case.Case):
    def test_an_agent_that_is_not_hermes_reads_a_task_and_stores_a_reply(self):
        """`jobos mcp` serves one agent and names no chat."""
        task = self.filed()
        settings = self.settings | {"writer": "mcp", "mcp": True, "scheduled": False}
        with mock.patch.object(mcp, "_settings", return_value=settings):
            for name, args, found in (
                    ("jobos_tasks", {"task": task}, "said"),
                    ("jobos_settle", {"tasks": [task], "outcome": "reply", "text": REPLY},
                     "stored")):
                answer = mcp._call("acme", {"name": name, "arguments": args})
                self.assertIs(answer["isError"], False)
                self.assertIn(found, json.loads(answer["content"][0]["text"]))
        self.assertEqual([one["writer"] for one in self.of(task)["drafts"]], ["mcp"])


class TheText(unittest.TestCase):
    def test_what_is_said_of_what_is_left_out(self):
        for key in ("to_do", "by"):
            self.assertIn("Left out, it stays as it was, and an empty text takes it away.",
                          schemas.SETTLE["parameters"]["properties"][key]["description"])

    def test_it_sends_nothing_and_the_reply_is_not_written_out(self):
        for words in (
                "It sends nothing to anybody else: the person reads the reply, changes it and "
                "sends it.",
                "`comes` says how: `message`, within a minute, or `page`, on the page of JobOS "
                "under Tasks. Tell them that in one line, and do not write the reply out."):
            self.assertIn(words, TEXT)

    def test_the_outcomes_and_the_places_are_those_of_the_server(self):
        properties = schemas.SETTLE["parameters"]["properties"]
        self.assertEqual(tuple(properties["outcome"]["enum"]), drafts.OUTCOMES)
        self.assertEqual(properties["rests_on"]["items"]["properties"]["from"]["enum"],
                         ["chat", "meeting", "screen", "note", "statement"])
        self.assertEqual(set(properties), set(drafts._KEYS) - {"writer", "look", "seen"})


if __name__ == "__main__":
    unittest.main()
