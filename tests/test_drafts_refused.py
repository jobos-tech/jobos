"""What a reply is refused for (`jobos.server.drafts`): the six checks with their sentences, in
their order, and that a result which is refused leaves nothing behind."""

import threading
import unittest
from unittest import mock

from jobos.server import clock, drafts, forgetting, rests, tasks, tasks_cli
from jobos.server.refused import Refused
from tests.replies_case import ASKED, REPLY, RepliesCase
from tests.test_server_tasks import CHAT, OTHER_CHAT, own, said

IN_THE_CHAT = {"from": "chat", "quote": "the count of the north shelves"}
KEY = "The key is AKIAIOSFODNN7EXAMPLE, use it."
"""A text with a key as the documents of its maker print one."""


class TheRequest(RepliesCase):
    """What cannot be read is refused before anything else."""

    def test_a_request_that_cannot_be_read_says_what_it_takes(self):
        task = self.filed()
        one = "`tasks` is a list of 1 to 50 numbers of tasks"
        choices = [{"label": "Yes", "text": "Yes."}, {"label": "No", "text": "No."}]
        for more, says in (
                ({"writer": "somebody"}, "`writer` is one of look, pass, chat, mcp, package, "
                                         "autopilot, unattended"),
                ({"writer": None}, "`writer` is one of"), ({"writer": ["chat"]}, "`writer` is"),
                ({"outcome": "answer"}, "`outcome` is one of reply, missing, nothing, to_do, "
                                        "waiting, taken, done, open"),
                ({"outcome": None}, "`outcome` is one of"), ({"outcome": {}}, "`outcome` is one"),
                ({"tasks": []}, one), ({"tasks": None}, one), ({"tasks": 12}, one),
                ({"tasks": ["12"]}, one), ({"tasks": [True]}, one), ({"tasks": [1.0]}, one),
                ({"tasks": [task] * 51}, one),
                ({"texts": "x"}, "A result takes tasks, outcome, what, text, choices, rests_on, "
                                 "to_do, by, waits_for, same_as, word, writer, look, seen and not: "
                                 "texts"),
                ({"text": 5}, "`text` is a text"), ({"what": 5}, "`what` is a text"),
                ({"to_do": []}, "`to_do` is a text"), ({"by": 5}, "`by` is a text"),
                ({"word": 5}, "`word` is a text"), ({"waits_for": 5}, "`waits_for` is a text"),
                ({"text": " \n"}, "A reply has 1 to 1,500 characters, and this has none"),
                ({"text": None}, "A reply has 1 to 1,500 characters, and this has none"),
                ({"waits_for": "x" * 81}, "`waits_for` is the name of somebody, on one line of 1 "
                                          "to 80 characters"),
                ({"waits_for": "Ben\nSample"}, "`waits_for` is the name of somebody"),
                ({"rests_on": IN_THE_CHAT}, "`rests_on` is a list of things, each an object"),
                ({"rests_on": ["the chat"]}, "`rests_on` is a list of things, each an object"),
                ({"rests_on": [IN_THE_CHAT] * 9}, "`rests_on` has 9 things and may have 0 to 8"),
                ({"choices": "yes"}, "`choices` is a list of replies, each an object"),
                ({"choices": choices[:1]}, "`choices` has 1 replies and may have 2 to 3"),
                ({"choices": choices * 2}, "`choices` has 4 replies and may have 2 to 3"),
                ({"choices": [{**choices[0], "label": "no"}, choices[1]]},
                 "Each of the `choices` has a `label` of its own"),
                ({"choices": [{"text": "Yes."}, choices[1]]},
                 "Each of the `choices` has a `label` of its own"),
                ({"choices": [{"label": 5, "text": "Yes."}, choices[1]]},
                 "The label of a choice is a text"),
                ({"choices": [{"label": "Yes"}, choices[1]]}, "A reply has 1 to 1,500"),
                ({"choices": [{"label": "a", "text": "It is in."},
                              {"label": "b", "text": "It  is\nin."}]},
                 "Two of the `choices` are the same reply"),
                ({"choices": [{"label": "Yes", "text": 5}, choices[1]]}, "A choice is a text"),
                ({"choices": choices, "text": REPLY}, "`choices` stand in the place of the `text`"),
                ({"choices": choices, "outcome": "missing"}, "`choices` stand in the place of"),
                ({"same_as": task}, "`same_as` is the number of another task, and goes with a "
                                    "reply, with what is missing or with what is to be done"),
                ({"same_as": "9"}, "`same_as` is the number"), ({"same_as": True}, "`same_as` is"),
                ({"same_as": 9, "outcome": "done"}, "`same_as` is the number of another task"),
                ({"outcome": "missing"}, "`text` says what has to be known for a reply, and this "
                                         "has none"),
                ({"outcome": "missing", "text": " "}, "`text` says what has to be known"),
                ({"outcome": "to_do"}, "`to_do` says what is to be done, and this has none"),
                ({"outcome": "to_do", "to_do": ""}, "`to_do` says what is to be done"),
                ({"outcome": "waiting"}, "`waits_for` says whose answer the person waits for, and "
                                         "this has none")):
            with self.subTest(more=str(more)[:60]):
                body = {"tasks": [task], "outcome": "reply", "writer": "chat",
                        "seen": self.for_chat(task)["seen"], **more}
                if "outcome" not in more and "choices" not in more:
                    body = {"text": REPLY, **body}
                refused = self.refused(400, "bad_request", self.sent, body)
                self.assertTrue(str(refused).startswith(says), str(refused))
                self.assertTrue(str(refused).endswith("."), str(refused))

    def test_what_an_outcome_does_not_store_is_refused_and_not_dropped(self):
        """An agent would tell the person of a day that is written down nowhere."""
        task, full = self.filed(), {"what": "The count", "text": "It is done.", "to_do": "call Ben",
                                    "by": "2026-12-24", "waits_for": "Ben"}
        for outcome, stores in (("to_do", {"what", "to_do", "by", "waits_for"}),
                                ("nothing", {"text"}), ("waiting", {"waits_for"}),
                                ("done", set()), ("taken", set()), ("open", set())):
            body = {"tasks": [task], "outcome": outcome, "writer": "chat",
                    **{key: full[key] for key in stores}}
            for key in full.keys() - stores:
                with self.subTest(outcome=outcome, key=key):
                    refused = self.refused(400, "bad_request", self.sent, {**body, key: full[key]})
                    self.assertEqual(str(refused), f"`{outcome}` stores no `{key}`. Leave it out, "
                                     "and tell the person that it is not kept with the task.")
            self.sent({**body, **dict.fromkeys(full.keys() - stores, "")})
            self.tasks.mine("acme", task)
        refused = self.refused(400, "bad_request", self.sent, {
            "tasks": [task], "outcome": "waiting", "writer": "chat", **full})
        self.assertIn("`waiting` stores no `what` and no `text` and no `to_do` and no `by`. ",
                      str(refused))

    def test_a_key_that_is_null_is_one_that_is_left_out(self):
        task = self.filed()
        self.sent({**dict.fromkeys(drafts._KEYS), "tasks": [task], "outcome": "reply",
                   "writer": "chat", "text": REPLY, "seen": self.for_chat(task)["seen"]})
        self.assertEqual(self.tasks.task("acme", task)["draft"], REPLY)

    def test_a_reply_has_to_say_what_its_writer_had_read(self):
        task = self.filed()
        for more in ({}, {"seen": None}, {"seen": ""}, {"seen": 1798000000005},
                     {"seen": "1798000000005."}, {"seen": "1798000000005.9f2c"},
                     {"seen": "the newest"}, {"seen": "1798000000005\n"}):
            refused = self.refused(400, "bad_request", self.sent, {
                "tasks": [task], "outcome": "reply", "writer": "chat", "text": REPLY, **more})
            self.assertEqual(str(refused), "A reply names in `seen` the newest message that its "
                                           "writer was given.")
        for outcome in ("nothing", "taken", "done", "open"):
            self.sent({"tasks": [task], "outcome": outcome, "writer": "chat"})
            self.tasks.mine("acme", task)

    def test_a_number_that_the_job_has_no_task_of_is_named(self):
        task, other = self.filed(), self.filed(job="globex")
        for number in (other, 999, 0, -1, 2 ** 70):
            for refused in (self.refused(404, "no_task", self.settle, task, number),
                            self.refused(404, "no_task", self.settle, task, same_as=number)):
                self.assertEqual(str(refused), f"This job has no task {number}.")


class OpenOnes(RepliesCase):
    """The first check: each task is open."""

    def test_a_closed_task_says_why_it_is_closed(self):
        self.assertEqual(set(drafts._CLOSED), set(tasks_cli.WHY),
                         "every word by which a task is closed")
        for number, (why, says) in enumerate(drafts._CLOSED.items(), 1):
            with self.subTest(why=why):
                task = self.filed(number)
                seen = self.for_chat(task)["seen"]
                with self.store.transaction() as db:
                    self.tasks.put(db, task, "closed", self.clock.now, why=why)
                for more in ({"seen": seen}, {"outcome": "missing", "text": "The date."},
                             {"outcome": "to_do", "to_do": "send it"}, {"outcome": "taken"},
                             {"outcome": "waiting", "waits_for": "Ben Sample"},
                             {"outcome": "done"}, {"outcome": "nothing"}):
                    refused = self.refused(409, "closed", self.settle, task, **more)
                    self.assertEqual(str(refused), f"Task {task} is closed by now: {says}.")
        self.assertEqual(drafts._CLOSED["answered"], "the person has answered")

    def test_an_edited_message_names_the_task_that_has_the_new_words(self):
        task = self.filed()
        self.settle(task)
        seen = self.for_chat(task)["seen"]
        self.deliver(said(5, "Did the count of the south shelves include the returns?"))
        [newer] = self.tasks.tasks("acme", "open")
        refused = self.refused(409, "closed", self.settle, task, seen=seen)
        self.assertEqual(str(refused), f"Task {task} is closed by now: its message was edited, and "
                                       f"task {newer['id']} has the new words.")

    def test_a_version_that_has_a_newer_one_is_not_opened_beside_it(self):
        """One message has one task that is open, whatever closed the earlier version. The sentence
        names the newest."""
        first = self.filed()
        self.settle(first)
        self.deliver(said(5, "Did the count of the south shelves include the returns?"))
        [second] = [task["id"] for task in self.tasks.tasks("acme", "open")]
        self.settle(second, outcome="done")
        self.deliver(said(5, "Did the count of the west shelves include the returns?"))
        [third] = [task["id"] for task in self.tasks.tasks("acme", "open")]
        for task, says in ((first, f"its message was edited, and task {third}"),
                           (second, f"it is done. Its message was edited since, and task {third}")):
            for outcome in ("open", "taken"):
                refused = self.refused(409, "closed", self.settle, task, outcome=outcome)
                self.assertEqual(str(refused),
                                 f"Task {task} is closed by now: {says} has the new words.")
        self.settle(third, outcome="done")
        self.settle(third, outcome="open")
        self.assertEqual([task["id"] for task in self.tasks.tasks("acme", "open")], [third])

    def test_a_task_whose_message_was_deleted_can_be_opened(self):
        """The person can still want to answer it."""
        task = self.filed()
        self.deliver(said(5, "", author="", gone=True))
        self.assertEqual(self.tasks.task("acme", task)["why"], "gone")
        self.settle(task, outcome="open")
        self.assertEqual(self.tasks.task("acme", task)["state"], "yours")

    def test_one_closed_task_refuses_the_reply_to_all(self):
        first, second = self.filed(5), self.filed(6)
        self.tasks.close("acme", second, "dismissed")
        for refused in (self.refused(409, "closed", self.settle, first, second),
                        self.refused(409, "closed", self.settle, first, same_as=second)):
            self.assertEqual(str(refused), f"Task {second} is closed by now: the person said that "
                                           "it needs no reply.")


class WentOn(RepliesCase):
    """The second check: the conversation is as the writer was given it."""

    def went_on(self, call, *args, **more):
        """That a reply is refused because the conversation went on. -> the refusal."""
        refused = self.refused(409, "went_on", call, *args, **more)
        self.assertEqual(set(refused.more) - {"tasks"}, {"said", "seen"})
        return refused

    def test_what_came_since_is_given_and_the_next_reply_is_taken(self):
        task = self.filed()
        seen = self.for_chat(task)["seen"]
        self.deliver(said(6, "And the south ones?"), own(7, "One moment."), said(8, "Sure."))
        for mark, since in ((seen, (6, 7, 8)), ("1798000000005", (6, 7, 8)),
                            ("1798000000006", (7, 8)), ("1798000000007", (8,))):
            refused = self.went_on(self.settle, task, seen=mark)
            self.assertEqual(str(refused), "The conversation went on meanwhile. What came since "
                                           "stands under `said`.")
            self.assertEqual([one["id"] for one in refused.more["said"]],
                             [f"179800000000{number}" for number in since])
        self.assertEqual(refused.more["seen"], self.for_chat(task)["seen"])
        self.assertEqual(self.settle(task, seen=refused.more["seen"])["stored"], [task])

    def test_an_edit_or_a_deletion_of_any_message_is_told_with_all_words_as_they_are_now(self):
        self.deliver(said(3, "Hall 3 is done."), said(5, ASKED), said(7, "Hall 4 is not."))
        task = self.tasks.tasks("acme")[1]["id"]
        self.assertEqual(self.tasks.task("acme", task)["message"], "1798000000005")
        for change in (said(3, "Hall 3 is not done."), said(5, "Did it include the returns?"),
                       {**said(7, "", author=""), "gone": True}):
            with self.subTest(change=change["id"]):
                seen = self.for_chat(task)["seen"]
                self.deliver(change)
                refused = self.went_on(self.settle, task, seen=seen)
                self.assertEqual(str(refused), "The conversation is not as it was: a message of it "
                                 "was edited, deleted or read only now. `tasks` and `said` have it "
                                 "as it is.")
                now = self.for_chat(task)
                self.assertEqual((refused.more["tasks"], refused.more["said"],
                                  refused.more["seen"]), (now["tasks"], now["said"], now["seen"]))
        self.assertEqual(refused.more["tasks"][0]["text"], "Did it include the returns?")
        self.settle(task, seen="1798000000007")        # by the id alone nobody can tell

    def test_a_message_that_is_read_late_counts_whenever_it_was_sent(self):
        task = self.filed(8)
        seen = self.for_chat(task)["seen"]
        self.deliver(said(6, "Ada has answered it."))
        self.went_on(self.settle, task, seen=seen)

    def test_a_message_of_another_chat_or_one_that_is_still_being_drawn_does_not_count(self):
        task = self.filed()
        seen = self.for_chat(task)["seen"]
        self.deliver(said(9), chat=OTHER_CHAT)
        self.deliver(said(9), job="globex")
        self.deliver(said(3, ""), said(6, ""))
        self.settle(task, seen=seen)

    def test_an_edit_before_the_newest_200_messages_does_not_count(self):
        """No reader sees one that is so far back, and the records are not read to their end."""
        self.assertEqual(drafts.WINDOW, 200)
        self.deliver(*(own(number, f"The hall {number}.") for number in range(1, 202)))
        task = self.filed(300)
        for number, counts in ((2, False), (3, True)):
            seen = self.for_chat(task)["seen"]
            self.deliver(own(number, "Another hall."))
            if counts:
                self.went_on(self.settle, task, seen=seen)
            else:
                self.settle(task, seen=seen)

    def test_what_the_person_says_holds_whatever_was_written_meanwhile(self):
        task = self.filed()
        for outcome, more in (("missing", {"text": "The date."}), ("to_do", {"to_do": "call"}),
                              ("taken", {}), ("waiting", {"waits_for": "Ben Sample"}),
                              ("nothing", {}), ("open", {}), ("done", {})):
            self.deliver(said(10 + len(self.tasks.tasks("acme"))))
            self.sent({"tasks": [task], "outcome": outcome, "writer": "chat",
                       "seen": "1798000000005", **more})

    def test_a_message_between_the_answer_and_the_write_refuses_the_reply(self):
        """The quotes were found, and before the reply is written somebody writes, edits a message,
        or the person answers."""
        looked, goes = threading.Event(), threading.Event()
        look_up = rests.look_up

        def held(*args):
            found = look_up(*args)
            looked.set()
            self.assertTrue(goes.wait(60))
            return found

        for number, (change, code) in enumerate((
                (lambda at: said(at + 1, "It is settled, thanks."), "went_on"),
                (lambda at: said(at, "Did the count of the north shelves include it?"), "went_on"),
                (lambda at: own(at + 1, "No, it does not.", quote=ASKED), "closed")), 1):
            with self.subTest(change=number), \
                    mock.patch.object(rests, "look_up", side_effect=held):
                looked.clear()
                goes.clear()
                task = self.filed(number * 10, chat=f"19:{number}@thread.v2")
                before, answers = self.kept()["drafts"], []

                def write():
                    try:
                        answers.append(self.settle(task, rests_on=[IN_THE_CHAT]))
                    except Refused as refused:
                        answers.append(refused)

                writer = threading.Thread(target=write)
                writer.start()
                self.assertTrue(looked.wait(60))
                self.deliver(change(number * 10), chat=f"19:{number}@thread.v2")
                goes.set()
                writer.join(60)
                [answer] = answers
                self.assertIsInstance(answer, Refused, answer)
                self.assertEqual(answer.code, code)
                self.assertEqual(self.kept()["drafts"], before)
                self.assertEqual(self.tasks._all("SELECT * FROM draft_sources"), [])


class WhatIsStored(RepliesCase):
    """The checks from the third to the sixth."""

    def test_a_quote_that_is_not_there_refuses_the_reply(self):
        task = self.filed()
        refused = self.refused(400, "not_there", self.settle, task, rests_on=[
            IN_THE_CHAT, {"from": "chat", "quote": "the count of the south shelves"}])
        self.assertEqual(refused.more["number"], 2)
        for outcome, more in (("missing", {"text": "The date."}), ("to_do", {"to_do": "call"}),
                              ("nothing", {"text": "It is settled."})):
            self.refused(400, "not_there", self.settle, task, outcome=outcome, rests_on=[
                {"from": "chat", "quote": "the count of the south shelves"}], **more)

    def test_what_is_deleted_between_the_answer_and_the_write_refuses_the_reply(self):
        """A reply would otherwise repeat the words of something that no deletion finds there."""
        [note, _] = self.store.notes.write("acme", {
            "kind": "fact", "title": "Counting", "text": "The returns are counted apart."})
        task, look_up = self.filed(), rests.look_up

        def removed(*args):
            found = look_up(*args)
            self.store.notes.remove("acme", note["id"])
            return found

        with mock.patch.object(rests, "look_up", side_effect=removed):
            refused = self.refused(400, "not_there", self.settle, task, rests_on=[
                IN_THE_CHAT, {"from": "note", "id": note["id"], "quote": "returns are counted"}])
        self.assertEqual((str(refused), refused.more), (
            "The second thing that it rests on is not there any more: it was deleted meanwhile.",
            {"number": 2}))

    def test_the_newest_deletion_is_that_of_before_the_quotes_were_looked_up(self):
        task, asked = self.filed(), []
        for module, name, answer in ((forgetting, "newest", 41), (rests, "look_up", []),
                                     (forgetting, "gone", None)):
            patch = mock.patch.object(module, name, side_effect=lambda *args, name=name,
                                      answer=answer: asked.append((name, args[1:])) or answer)
            patch.start()
            self.addCleanup(patch.stop)
        self.settle(task, rests_on=[IN_THE_CHAT])
        self.assertEqual([name for name, _ in asked], ["newest", "look_up", "gone"])
        self.assertEqual((asked[0][1], asked[2][1]), (("acme",), ("acme", [], 41)))

    def test_what_a_result_without_a_reply_rests_on_is_not_looked_up(self):
        task = self.filed()
        with mock.patch.object(rests, "look_up") as asked:
            self.settle(task, outcome="done", rests_on=[IN_THE_CHAT])
        asked.assert_not_called()

    def test_each_text_has_a_most_and_the_refusal_says_both_numbers(self):
        task = self.filed()
        two = {"label": "No", "text": "No."}
        for most, says, more in (
                (1500, "The reply has 1,501 characters and may have 1,500.",
                 lambda text: {"text": text}),
                (1500, "The reply has 1,501 characters and may have 1,500.",
                 lambda text: {"choices": [two, {"label": "Yes", "text": text}]}),
                (40, "The label of a choice has 41 characters and may have 40.",
                 lambda text: {"choices": [two, {"label": text, "text": "Yes."}]}),
                (120, "`what` has 121 characters and may have 120.", lambda text: {"what": text}),
                (200, "`to_do` has 201 characters and may have 200.", lambda text: {"to_do": text}),
                (1500, "`word` has 1,501 characters and may have 1,500.",
                 lambda text: {"word": text}),
                (300, "What is missing has 301 characters and may have 300.",
                 lambda text: {"outcome": "missing", "text": text}),
                (200, "`to_do` has 201 characters and may have 200.",
                 lambda text: {"outcome": "to_do", "to_do": text}),
                (120, "The reason has 121 characters and may have 120.",
                 lambda text: {"outcome": "nothing", "text": text})):
            with self.subTest(says=says):
                refused = self.refused(400, "too_long", self.settle, task, **more("x" * (most + 1)))
                self.assertEqual(str(refused), says)
                self.settle(task, **more("x" * most))
                self.tasks.mine("acme", task)
        self.assertEqual((drafts.MOST, drafts.CHOICES, drafts.RESTS), (
            {"text": 1500, "what": 120, "why": 120, "missing": 300, "to_do": 200, "label": 40},
            3, 8))
        self.settle(task, rests_on=[IN_THE_CHAT] * 8)

    def test_a_reply_that_holds_a_key_is_refused(self):
        task = self.filed()
        for more in ({"text": KEY}, {"choices": [{"label": "Yes", "text": KEY},
                                                 {"label": "No", "text": "No."}]},
                     {"choices": [{"label": "Yes", "text": "Yes."},
                                  {"label": "AKIAIOSFODNN7EXAMPLE", "text": "No."}]}):
            refused = self.refused(400, "secret", self.settle, task, **more)
            self.assertEqual(str(refused), "The result holds what looks like a password or a key.")
            self.assertNotIn("AKIA", str(refused))

    def test_so_is_every_text_that_an_agent_stores_with_one_sentence_for_all(self):
        """They stand on the page and go to the next agent as a reply does."""
        task, two = self.filed(), [{"label": "Yes", "text": "Yes."}, {"label": "No", "text": "No."}]
        for more in ({"what": KEY}, {"to_do": KEY}, {"waits_for": KEY}, {"word": KEY},
                     {"choices": two, "word": KEY}, {"outcome": "missing", "text": KEY},
                     {"outcome": "missing", "text": "The date.", "what": KEY},
                     {"outcome": "nothing", "text": KEY}, {"outcome": "to_do", "to_do": KEY},
                     {"outcome": "waiting", "waits_for": KEY}, {"outcome": "done", "word": KEY}):
            with self.subTest(more=sorted(more)):
                refused = self.refused(400, "secret", self.settle, task, **more)
                self.assertEqual(str(refused),
                                 "The result holds what looks like a password or a key.")

    def test_each_text_is_looked_at_by_itself(self):
        """What is asked can be about a password, and the text beside it is none for that."""
        self.settle(self.filed(), what="Which sheet has the new password:", text="Ask Ben Sample.",
                    to_do="NorthHall2027")

    def test_a_quote_with_a_key_is_no_text_of_the_agent(self):
        """It is looked up, and kept as the place has it without what is secret."""
        task = self.filed(text="Is this one right? " + KEY)
        self.settle(task, rests_on=[{"from": "chat", "quote": "Is this one right? " + KEY}])
        [draft] = self.tasks.task("acme", task)["drafts"]
        self.assertNotIn("AKIA", draft["rests_on"][0]["quote"])
        self.assertIn("Is this one right?", draft["rests_on"][0]["quote"])

    def test_so_is_one_that_holds_the_value_of_a_secret_variable_of_the_job(self):
        """Which looks like nothing that is secret, so only the job can tell."""
        task = self.filed()
        self.store.pair(self.store.invite("acme"), "studio", "linux")
        for job, value in (("acme", "north-shelves-2"), ("globex", "south-shelves-3")):
            self.store.variables.set(job, "default", "SHOP_PASSWORD", "page", 0, value)
        refused = self.refused(400, "secret", self.settle, task, text="It is north-shelves-2.")
        self.assertNotIn("north", str(refused))
        self.refused(400, "secret", self.settle, task, outcome="missing", text="Is it "
                                                                               "north-shelves-2?")
        self.settle(task, text="It is south-shelves-3.")

    def test_the_day_by_which_is_one_from_yesterday_to_a_year_ahead(self):
        task = self.filed()     # on 2026-12-24
        self.assertEqual(str(clock.of(self.store, "acme").date(self.clock.now)), "2026-12-24")
        for by in ("2026-12-23", "2026-12-24", "2027-12-24", "2027-12-25"):
            self.settle(task, to_do="send the list", by=by)
            self.assertEqual(self.tasks.task("acme", task)["by"], by)
        for by, says in (("2026-12-22", "2026-12-22, which is over"),
                         ("2025-03-13", "2025-03-13, which is over"),
                         ("2027-12-26", "2027-12-26, which is more than a year ahead"),
                         ("2026-02-30", "no day"), ("Friday", "no day"), ("20261225", "no day"),
                         ("2026-W52-5", "no day"), ("2026-12-25T10:00", "no day"),
                         ("\u0662\u0660\u0662\u0666-12-25", "no day")):
            refused = self.refused(400, "bad_day", self.settle, task, to_do="call", by=by)
            self.assertEqual(str(refused), f"`by` is {says}. A day is written YYYY-MM-DD.")

    def test_the_day_is_that_of_the_job(self):
        """At 14:26 UTC on 24 December it is the 25th where the clock is 14 hours ahead."""
        self.store.job_settings.change("acme", {"zone": "Etc/GMT-14"}, "command")
        task = self.filed()
        self.refused(400, "bad_day", self.settle, task, to_do="call", by="2026-12-23")
        self.settle(task, to_do="call", by="2026-12-24")

    def test_the_checks_are_made_in_their_order(self):
        """A result that fails them all is refused for the first, and once that is put right for
        the next."""
        task, seen = self.filed(), "1798000000004"
        body = {"tasks": [task], "outcome": "reply", "writer": "chat", "seen": seen,
                "text": KEY + "x" * 1500, "to_do": "call", "by": "2020-01-01",
                "rests_on": [{"from": "chat", "quote": "words that nobody wrote"}]}
        self.tasks.close("acme", task, "dismissed")
        self.refused(409, "closed", self.sent, body)
        self.tasks.mine("acme", task)
        self.refused(409, "went_on", self.sent, body)
        body["seen"] = "1798000000005"
        self.refused(400, "not_there", self.sent, body)
        body["rests_on"] = [IN_THE_CHAT]
        self.refused(400, "too_long", self.sent, body)
        body["text"] = KEY
        self.refused(400, "secret", self.sent, body)
        body["text"] = REPLY
        self.refused(400, "bad_day", self.sent, body)
        body["by"] = "2026-12-25"
        self.assertEqual(self.sent(body)["stored"], [task])

    def test_a_write_that_fails_keeps_nothing_of_the_reply(self):
        """The disk is full at the last thing that is written."""
        task = self.filed()
        before = self.kept()
        with mock.patch.object(tasks.Tasks, "put", side_effect=OSError("no space")), \
                self.assertRaises(OSError):
            self.settle(task, rests_on=[IN_THE_CHAT], word="shorter")
        self.assertEqual(self.kept(), before)


if __name__ == "__main__":
    unittest.main()
