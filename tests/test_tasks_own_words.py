"""What takes a task off the list by itself: what the person writes, an edit and a deletion by the
author of the message, and two days aside. And what does not. And who has it again after a day in
which an agent said nothing of it."""

import threading
import unittest

from jobos.server import matching
from jobos.server import tasks as tasks_module
from jobos.server.tasks import Tasks
from tests import test_server_tasks as records
from tests.test_server_tasks import CHAT, OTHER_CHAT, delivery, listed, own, read, said
from tests.test_tasks_states import OPEN, StatesCase

DAY = 24 * 3600
COUNT = "Did the count of the north shelves include the returns?"
INVOICE = "Where is the invoice for the second order of this month?"
QUOTE = "Ben Sample\n14:03\nDid the count of the north shelves include"


class WritingCase(StatesCase):
    def setUp(self):
        super().setUp()
        self.tasks = Tasks(self.connection, threading.RLock(), self.clock, matching.answered)

    def task(self, number, chat=CHAT):
        """The newest task of the message with this number."""
        [newest, *_] = [task for task in self.tasks.tasks("acme") if task["conversation"] == chat
                        and task["message"] == said(number)["id"]]
        return newest

    def stands(self, *numbers):
        """The state and the reason of the task of each of these messages."""
        return [(self.task(number)["state"], self.task(number)["why"]) for number in numbers]

    def group(self, *messages, **more):
        self.deliver(read(*messages, **{"kind": "group", "title": "Release", "chat": CHAT,
                                        **more}))

    def follow(self, how):
        self.connection.execute("UPDATE conversations SET follow = ?", (how,))

    def drafted(self, number, words, asked=COUNT, **columns):
        """A task with a draft that awaits the person, written before what they write next."""
        self.clock.now = (records.SINCE + number) / 1000 + 0.001
        self.deliver(read(said(number, asked)))
        task = self.task(number)["id"]
        self.tasks.draft("acme", task, words)
        if columns:
            with self.tasks._write() as db:
                self.tasks.put(db, task, "ready", self.clock.now, **columns)
        return task


class InHisOwnWords(WritingCase):
    def test_his_own_words_set_aside_what_waited_in_a_chat_of_two(self):
        for number, state in enumerate(("new", "working", "yours", "ready"), 1):
            task = self.filed(number, COUNT)
            self.tasks.draft("acme", task, "The returns are counted apart from Monday on.")
            self.put(task, state)
        self.clock.now += 60
        answer = self.deliver(read(own(50, "sure, later today")))
        self.assertEqual(answer, {"ok": True, "filed": 0, "closed": 0}, "nothing is certain")
        self.assertEqual(self.stands(1, 2, 3, 4), [("aside", "own_words")] * 4)
        for number in (1, 2, 3, 4):
            task = self.task(number)
            self.assertEqual((task["own"], task["draft"], task["who"]),
                             ({"sent": own(50)["sent"], "text": "sure, later today"}, None,
                              "nobody"))
        self.assertEqual(self.tasks.aside("acme"), {"own_words": 4})

    def test_a_reply_that_is_ready_stays_where_something_else_was_asked_since(self):
        """What he writes is taken for the answer to that, and the reply that JobOS told him of
        would be off the list without a word."""
        self.drafted(5, "The returns are counted apart from Monday on.")
        self.deliver(read(said(60_000, INVOICE), own(60_001, "It was paid on Monday.")))
        self.assertEqual(self.stands(5, 60_000), [("ready", None), ("aside", "own_words")])
        self.deliver(read(own(60_002, "And one thing more: the plan is done.")))
        self.assertEqual(self.stands(5), [("ready", None)])

    def test_what_is_nothing_else_that_was_asked(self):
        """What has a word or two, what its author deleted, and what came after his answer."""
        reply = "The returns are counted apart from Monday on."
        for number, since in enumerate((
                [said(60_000, "Thanks!")],
                [said(60_000, INVOICE), {**said(60_000, ""), "author": "", "gone": True}],
                [said(60_002, INVOICE)]), 1):
            with self.subTest(text=since[0]["text"], number=number):
                chat = f"19:{number}@thread.v2"
                self.deliver(read(said(5, COUNT), chat=chat))
                self.tasks.draft("acme", self.task(5, chat)["id"], reply)
                for message in since:
                    self.deliver(read(message, chat=chat))
                self.deliver(read(own(60_001, "It did not."), chat=chat))
                self.assertEqual(self.task(5, chat)["why"], "own_words")

    def test_nor_in_a_group_what_is_for_others_or_somebody_else_asked(self):
        self.group(said(1, "Hello."))
        for number, asked in ((5, "Ada Example, " + INVOICE), (7, "User Name, " + INVOICE)):
            with self.subTest(asked=asked):
                self.group(said(number, "User Name, " + COUNT))
                self.tasks.draft("acme", self.task(number)["id"], "It is counted apart.")
                self.group(said(60_000 + number, asked,
                                author="Ben Sample" if number == 5 else "Ada Example"),
                           own(60_001 + number, "It did not.", quote="Ben Sample\n14:03\nUser"))
                self.assertEqual(self.stands(number), [("aside", "own_words")])

    def test_what_the_same_reply_answers_is_nothing_else_that_was_asked(self):
        first = self.drafted(5, "It is counted apart, and the invoice was paid.")
        self.deliver(read(said(60_000, INVOICE)))
        with self.tasks._write() as db:
            self.tasks.join(db, first, [self.task(60_000)["id"]], self.clock.now)
            self.tasks.put(db, first, "ready", self.clock.now)
        self.deliver(read(own(60_001, "Yes to both.")))
        self.assertEqual(self.stands(5), [("aside", "own_words")])

    def test_what_comes_after_his_message_waits(self):
        self.deliver(read(said(5, COUNT), own(6, "sure"), said(7, INVOICE)))
        self.assertEqual(self.stands(5, 7), [("aside", "own_words"), ("new", None)])

    def test_a_message_that_is_read_late_is_held_against_what_was_before_it(self):
        self.deliver(read(said(5, COUNT), said(7, INVOICE)))
        self.deliver(read(own(6, "sure")))
        self.assertEqual(self.stands(5, 7), [("aside", "own_words"), ("new", None)])

    def test_what_he_wrote_before_the_reader_was_switched_on_answers_nothing(self):
        self.filed(5, COUNT)
        self.deliver(read(own(6, "sure", context=True)))
        self.assertEqual(self.stands(5), [("new", None)])

    def test_in_a_group_they_set_aside_the_one_before_and_no_other(self):
        self.group(said(1, "Hello."))
        self.follow("all")
        self.group(said(5, COUNT), said(6, INVOICE, author="Ada Example"),
                   said(7, "And the chart, please.", author="Ada Example"), own(8, "yes"))
        self.assertEqual(self.stands(5, 6, 7),
                         [("new", None), ("aside", "own_words"), ("aside", "own_words")])

    def test_where_he_wrote_last_himself_nothing_more_goes_aside_in_a_group(self):
        self.group(said(1, "Hello."))
        self.follow("all")
        self.group(said(5, COUNT))
        self.put(self.task(5)["id"], "yours", kept=1)
        self.group(own(6, "yes"))
        self.put(self.task(5)["id"], "yours", kept=0)
        self.group(own(7, "and one thing more"))
        self.assertEqual(self.stands(5), [("yours", None)])

    def test_who_wrote_a_row_that_is_not_drawn_yet_is_not_known(self):
        """The one before it is then not the one who wrote directly before him."""
        self.group(said(1, "Hello."))
        self.follow("all")
        self.group(said(5, COUNT), said(6, "", author=""), own(7, "yes"))
        self.assertEqual(self.stands(5), [("new", None)])

    def test_where_nothing_is_stored_before_his_message_nobody_wrote_before_him(self):
        self.group(said(1, "Hello."))
        self.follow("all")
        self.group(said(5, COUNT))
        self.connection.execute("DELETE FROM messages")
        self.group(own(6, "yes"))
        self.assertEqual(self.stands(5), [("new", None)])

    def test_in_a_group_he_answers_whom_he_quotes_and_not_who_wrote_before_him(self):
        """A quote of a short message says who is quoted and ties to no task."""
        self.group(said(1, "Hello."))
        self.follow("all")
        self.group(said(5, "Can you review?", author="Ada Example"), said(6, COUNT),
                   own(7, "yes", quote="Ada Example\n14:03\nCan you review?"))
        self.assertEqual(self.stands(5, 6), [("aside", "own_words"), ("new", None)])

    def test_a_chat_that_is_called_like_who_asked_is_one_of_two(self):
        self.deliver(read(said(5, COUNT), said(6, "Thanks, all is well.", author="Ada Example"),
                          own(7, "yes"), kind="", title="Ben Sample"))
        self.assertEqual(self.stands(5), [("aside", "own_words")])

    def test_another_chat_and_another_job_are_left_alone(self):
        self.deliver(read(said(5, COUNT), chat=OTHER_CHAT))
        self.deliver(read(said(5, COUNT)), job="globex")
        self.deliver(read(own(6, "yes")))
        self.assertEqual(self.whole(OTHER_CHAT)["state"], "new")
        self.assertEqual(self.whole(job="globex")["state"], "new")

    def test_what_is_aside_already_keeps_its_reason(self):
        self.deliver(read(said(5, "Thanks!"), own(6, "yes")))
        self.assertEqual(self.stands(5), [("aside", "short")])

    def test_an_answer_of_somebody_else_in_a_group_takes_nothing_off_the_list(self):
        """No rule can tell whether it was one."""
        self.group(said(5, "User Name, " + COUNT),
                   said(6, "Yes, it did.", author="Ada Example", quote=QUOTE))
        self.assertEqual(self.stands(5), [("new", None)])


class WithAQuote(WritingCase):
    def test_a_quote_closes_a_task_that_never_had_a_draft(self):
        self.deliver(read(said(5, COUNT), said(6, INVOICE)))
        answer = self.deliver(read(own(7, "No, it did not.", quote=QUOTE)))
        self.assertEqual(answer["closed"], 1)
        self.assertEqual(self.stands(5, 6), [("closed", "answered"), ("new", None)],
                         "what he did not quote still waits")

    def test_of_several_drafts_it_closes_the_task_that_it_quotes(self):
        self.drafted(5, "The numbers of Monday have it apart.")
        self.drafted(6, "It was paid on the second of the month.", INVOICE)
        self.deliver(read(own(60_000, "No, it did not.", quote=QUOTE)))
        self.assertEqual(self.stands(5, 6), [("closed", "answered"), ("ready", None)])

    def test_a_task_that_was_set_aside_is_closed_as_answered(self):
        self.group(said(5, COUNT), own(7, "No, it did not.", quote=QUOTE))
        self.assertEqual(self.stands(5), [("closed", "answered")])

    def test_a_quote_that_shows_two_messages_closes_neither(self):
        self.deliver(read(said(5, COUNT), said(6, COUNT + " Please say.")))
        self.assertEqual(self.deliver(read(own(7, "No, it did not.", quote=QUOTE)))["closed"], 0)
        self.assertEqual(self.stands(5, 6), [("aside", "own_words")] * 2)

    def test_an_answer_that_names_other_work_is_not_taken_for_certain(self):
        asked = "Can you look at PR 12 today, before the others do?"
        self.deliver(read(said(5, asked), own(6, "PR 13 is done.", quote=asked)))
        self.assertEqual(self.stands(5), [("aside", "own_words")])
        asked = "Is PR 14 ready for the release of this Friday?"
        self.deliver(read(said(7, asked), own(8, "PR 14 is ready.", quote=asked)))
        self.assertEqual(self.stands(7), [("closed", "answered")])

    def test_a_quote_alone_says_nothing(self):
        self.assertIsNone(matching.quoted({"text": " \U0001f44d", "quote": COUNT},
                                          [{"id": "1", "text": COUNT}]))
        self.assertEqual(matching.quoted({"text": "Yes", "quote": COUNT},
                                         [{"id": "1", "text": COUNT}]), "1")

    def test_messages_that_cannot_be_told_apart_are_quoted_by_nothing(self):
        asked = [{"id": "1", "text": COUNT}, {"id": "2", "text": COUNT}]
        self.assertIsNone(matching.quoted({"text": "Yes", "quote": COUNT}, asked))


class ReadBeforeTheQuestion(WritingCase):
    """A pass reached the end of a chat alone, and a later one brings what stood before it."""

    def test_an_answer_that_quotes_it_settles_it(self):
        self.deliver(read(own(9, "No, it did not.", quote=QUOTE), complete=False))
        answer = self.deliver(read(said(5, COUNT), said(6, INVOICE)))
        self.assertEqual((answer["filed"], answer["closed"]), (2, 1))
        self.assertEqual(self.stands(5, 6), [("closed", "answered"), ("new", None)],
                         "to what he does not quote he said nothing")

    def test_his_own_words_set_it_aside_in_a_chat_of_two(self):
        self.deliver(read(own(9, "sure, later today")))
        self.assertEqual(self.deliver(read(said(5, COUNT)))["closed"], 0)
        self.assertEqual(self.stands(5), [("aside", "own_words")])
        self.assertEqual(self.task(5)["own"]["text"], "sure, later today")

    def test_in_a_group_it_is_for_whom_he_wrote_to(self):
        ada = {"author": "Ada Example"}
        self.group(said(8, "Is the plan ready, User Name?", **ada), own(9, "sure"))
        self.group(said(5, f"User Name, {COUNT}"), said(6, f"User Name, {INVOICE}", **ada))
        self.assertEqual(self.stands(8, 5, 6), [("aside", "own_words"), ("new", None),
                                                ("aside", "own_words")])

    def test_what_he_wrote_before_it_is_no_answer(self):
        self.deliver(read(own(4, "sure")))
        self.deliver(read(said(5, COUNT)))
        self.assertEqual(self.stands(5), [("new", None)])

    def test_a_draft_that_he_sent_answered_its_own_task(self):
        words = "The returns are counted apart from Monday on."
        self.drafted(7, words)
        self.deliver(read(own(60_000, words)))
        self.deliver(read(said(5, INVOICE)))
        self.assertEqual(self.stands(7, 5), [("closed", "sent"), ("new", None)])

    def test_one_that_is_gone_answers_nothing(self):
        self.deliver(read(own(9, "sure")))
        self.deliver(read({**own(9, ""), "author": "", "gone": True}))
        self.deliver(read(said(5, COUNT)))
        self.assertEqual(self.stands(5), [("new", None)])

    def test_no_other_task_is_judged_again(self):
        """The person's agent found that an answer was none, which is no word of the person's."""
        self.deliver(read(said(5, COUNT), own(9, "sure")))
        with self.tasks._write() as db:
            self.tasks.take(db, db.execute("SELECT * FROM tasks").fetchone(), self.clock.now,
                            "program", keep=False)
        self.deliver(read(said(6, INVOICE)))
        self.assertEqual(self.stands(5, 6), [("yours", None), ("aside", "own_words")])


class WhatStays(WritingCase):
    def test_what_he_brought_back_no_later_message_takes_away(self):
        self.deliver(read(said(5, COUNT), own(6, "sure")))
        self.tasks.mine("acme", self.task(5)["id"])
        self.deliver(read(own(7, "and one thing more")))
        self.assertEqual(self.stands(5), [("yours", None)])
        self.deliver(read(own(8, "No, it did not.", quote=QUOTE)))
        self.assertEqual(self.stands(5), [("yours", None)])

    def test_what_he_took_from_the_list_his_answer_takes_off_it_like_any_other(self):
        """To say "I do it myself" is no word against a rule. To bring the task back then is."""
        task = self.filed(5, COUNT)
        self.tasks.mine("acme", task)
        self.deliver(read(own(6, "sure")))
        self.assertEqual(self.stands(5), [("aside", "own_words")])
        self.deliver(read({**own(6, ""), "author": "", "gone": True}))
        self.assertEqual(self.stands(5), [("yours", None)], "it is his again without his answer")
        self.deliver(read(own(7, "sure")))
        self.tasks.mine("acme", task)
        self.deliver(read(own(8, "and one thing more")))
        self.assertEqual(self.stands(5), [("yours", None)])

    def test_a_draft_that_he_sends_closes_what_he_brought_back(self):
        words = "The returns are counted apart from Monday on."
        self.drafted(5, words, kept=1)
        self.assertEqual(self.deliver(read(own(60_000, words)))["closed"], 1)
        self.assertEqual(self.stands(5), [("closed", "sent")])

    def test_a_task_in_which_he_waits_for_somebody_stays(self):
        self.put(self.filed(5, COUNT), "waiting", whom="Ada Example")
        self.deliver(read(own(6, "sure"), own(7, "Any news?", quote=QUOTE)))
        self.assertEqual(self.stands(5), [("waiting", None)])

    def test_a_thing_to_do_stays_when_he_writes(self):
        words = "The returns are counted apart from Monday on."
        for number, mine in ((5, own(60_000, "sure, later today")),
                             (6, own(60_000, "It did not.", quote=QUOTE)),
                             (7, own(60_000, words))):
            with self.subTest(text=mine["text"]):
                self.connection.execute("DELETE FROM drafts")
                self.connection.execute("DELETE FROM tasks")
                self.connection.execute("DELETE FROM messages")
                task = self.drafted(number, words, to_do="the report on the returns")
                self.assertEqual(self.deliver(read(mine))["closed"], 0)
                shown = self.tasks.task("acme", task)
                self.assertEqual((shown["state"], shown["to_do"], shown["draft"]),
                                 ("yours", "the report on the returns", None))
        self.assertEqual(shown["drafts"][0]["state"], "sent")

    def test_a_reply_that_asks_back_leaves_him_waiting(self):
        words = "Which of the two counts do you mean, the first or the second?"
        task = self.drafted(5, words, whom="Ben Sample")
        self.assertEqual(self.deliver(read(own(60_000, words)))["closed"], 0)
        shown = self.tasks.task("acme", task)
        self.assertEqual((shown["state"], shown["who"], shown["whom"]),
                         ("waiting", "other", "Ben Sample"))

    def test_an_answer_in_his_own_words_waits_for_nobody(self):
        self.drafted(5, "Which of the two counts do you mean?", whom="Ben Sample")
        self.deliver(read(own(60_000, "No, it did not.", quote=QUOTE)))
        self.assertEqual(self.stands(5), [("closed", "answered")])


class HisMessageIsGone(WritingCase):
    def test_what_it_had_set_aside_is_what_it_was(self):
        words = "The returns are counted apart from Monday on."
        self.deliver(read(said(4, INVOICE)))
        ready = self.drafted(5, words)
        self.deliver(read(own(60_000, "Wrong chat, sorry.")))
        self.assertEqual(self.stands(5, 4), [("aside", "own_words")] * 2)
        self.clock.now += 60
        answer = self.deliver(read({**own(60_000, ""), "author": "", "gone": True}))
        self.assertEqual(answer["closed"], 0)
        self.assertEqual(self.stands(5, 4), [("ready", None), ("new", None)])
        shown = self.tasks.task("acme", ready)
        self.assertEqual((shown["draft"], shown["own"]), (words, None))
        self.assertEqual((shown["drafts"][0]["state"], shown["drafts"][0]["replaced"]),
                         ("ready", None))


class AnEdit(WritingCase):
    def test_an_edited_message_leaves_one_open_task(self):
        for number, state in enumerate((*OPEN[1:], "aside"), 1):
            with self.subTest(state=state):
                task = self.filed(number, COUNT)
                self.put(task, state, why="own_words" if state == "aside" else None)
                self.clock.now += 60
                answer = self.deliver(read(said(number, COUNT + " By noon, please.")))
                self.assertEqual(answer, {"ok": True, "filed": 1, "closed": 1})
                newer, older = self.task(number), self.tasks.task("acme", task)
                self.assertEqual((older["state"], older["why"], older["text"], older["closed"]),
                                 ("closed", "replaced", COUNT, self.clock.now))
                self.assertEqual((newer["state"], newer["version"], newer["replaces"]),
                                 ("yours" if state == "yours" else "new", 2, task))

    def test_what_was_closed_before_the_edit_stays_what_it_was(self):
        task = self.filed(5, COUNT)
        self.tasks.close("acme", task, "dismissed")
        answer = self.deliver(read(said(5, COUNT + " By noon, please.")))
        self.assertEqual(answer, {"ok": True, "filed": 1, "closed": 0})
        self.assertEqual(self.tasks.task("acme", task)["why"], "dismissed")
        self.assertEqual((self.task(5)["state"], self.task(5)["replaces"]), ("new", None))

    def test_the_next_version_of_what_he_made_his_is_his(self):
        """Also where the message does not name him, for which it was set aside once."""
        self.group(said(5, COUNT))
        self.tasks.mine("acme", self.task(5)["id"])
        self.group(said(5, COUNT + " By noon, please."))
        self.assertEqual(self.stands(5), [("yours", None)])
        self.group(own(6, "sure"))
        self.assertEqual(self.stands(5), [("yours", None)])

    def test_so_is_that_of_one_that_he_brought_back_and_that_has_a_draft_since(self):
        """No rule sets the message aside again, and no answer of his does."""
        self.group(said(5, COUNT))
        task = self.task(5)["id"]
        self.tasks.mine("acme", task)
        self.tasks.draft("acme", task, "The returns are counted apart.")
        self.assertEqual(self.stands(5), [("ready", None)])
        self.group(said(5, COUNT + " By noon, please."), own(6, "sure"))
        self.assertEqual((self.task(5)["version"], self.stands(5)), (2, [("yours", None)]))

    def test_so_is_that_of_one_that_he_took_from_the_list_and_his_answer_takes_it_off(self):
        self.filed(5, COUNT)
        self.tasks.mine("acme", self.task(5)["id"])
        self.deliver(read(said(5, COUNT + " By noon, please.")))
        self.assertEqual((self.task(5)["version"], self.stands(5)), (2, [("yours", None)]))
        self.deliver(read(own(6, "sure")))
        self.assertEqual(self.stands(5), [("aside", "own_words")])

    def test_where_no_task_is_filed_any_more_the_one_that_is_there_stays(self):
        task = self.filed(5, COUNT)
        self.put(task, "ready")
        self.follow("none")
        answer = self.deliver(read(said(5, COUNT + " By noon, please.")))
        self.assertEqual(answer, {"ok": True, "filed": 0, "closed": 0})
        self.assertEqual((self.task(5)["id"], self.task(5)["state"]), (task, "ready"))


class ItsAuthorDeletedIt(WritingCase):
    @staticmethod
    def gone(number):
        """The row that stands where a deleted message stood, as a reader delivers it."""
        return {**said(number, "", author=""), "gone": True}

    def marked(self, number):
        [row] = self.connection.execute("SELECT gone_at, text, waiting FROM messages WHERE id = ?",
                                        (said(number)["id"],)).fetchall()
        return tuple(row)

    def test_its_task_is_closed_and_its_words_are_kept(self):
        for number, state in enumerate((*OPEN, "aside"), 1):
            with self.subTest(state=state):
                task = self.filed(number, COUNT)
                self.put(task, state, why="short" if state == "aside" else None)
                self.clock.now += 60
                self.assertEqual(self.deliver(read(self.gone(number))),
                                 {"ok": True, "filed": 0, "closed": 1})
                self.assertEqual(self.stands(number), [("closed", "gone")])
                self.assertEqual(self.marked(number), (self.clock.now, COUNT, 0))
                self.clock.now += 60
                self.assertEqual(self.deliver(read(self.gone(number)))["closed"], 0)
                self.assertEqual(self.marked(number)[0], self.clock.now - 60,
                                 "the moment is that of the first time")

    def test_a_message_whose_words_come_back_is_a_task_again(self):
        """A page that was slow has cost nothing then."""
        words = "The returns are counted apart from Monday on."
        for number, state in enumerate((*OPEN, "aside"), 1):
            with self.subTest(state=state):
                task = self.filed(number, COUNT)
                self.tasks.draft("acme", task, "An earlier draft of it.")
                self.clock.now += 1
                self.tasks.draft("acme", task, words)
                self.clock.now += 1
                before = self.put(task, state, to_do="the report", kept=1,
                                  why="own_words" if state == "aside" else None)
                self.clock.now += 60
                self.deliver(read(self.gone(number)))
                self.clock.now += 60
                answer = self.deliver(read(said(number, COUNT)))
                self.assertEqual(answer, {"ok": True, "filed": 0, "closed": 0})
                after = self.tasks.task("acme", task)
                self.assertEqual({**after, "asked": None, "earlier": None, "later": None},
                                 {**before, "asked": None, "earlier": None, "later": None})
                self.assertIsNone(self.marked(number)[0])

    def test_words_that_come_back_changed_are_an_edit(self):
        task = self.filed(5, COUNT)
        self.tasks.draft("acme", task, "It is attached.")
        self.deliver(read(self.gone(5)))
        self.deliver(read(said(5, COUNT + " By noon, please.")))
        self.assertEqual(self.tasks.task("acme", task)["why"], "replaced")
        self.assertEqual((self.task(5)["state"], self.task(5)["replaces"]), ("new", task))

    def test_what_was_closed_before_stays_what_it_was(self):
        self.tasks.close("acme", self.filed(5, COUNT), "done")
        self.assertEqual(self.deliver(read(self.gone(5)))["closed"], 0)
        self.deliver(read(said(5, COUNT)))
        self.assertEqual(self.stands(5), [("closed", "done")])

    def test_a_row_of_which_no_words_were_ever_read_waits_for_them(self):
        """That it was deleted is kept, and goes when they come."""
        self.deliver(read(self.gone(5)))
        self.assertEqual(self.marked(5), (None, "", 1))
        self.deliver(read(self.gone(5)))
        self.assertEqual(self.marked(5), (self.clock.now, "", 1))
        self.assertEqual(self.deliver(read(said(5, COUNT)))["filed"], 1)
        self.assertEqual(self.marked(5), (None, COUNT, 0))

    def test_a_row_without_words_that_nobody_calls_deleted_changes_nothing(self):
        self.filed(5, COUNT)
        self.deliver(read(said(5, "", author="")))
        self.assertEqual((self.stands(5), self.marked(5)), ([("new", None)], (None, COUNT, 0)))

    def test_what_was_part_of_it_is_a_task_of_its_own(self):
        """It is another message, and its author took nothing back."""
        first, second = self.filed(5, COUNT), self.filed(6, INVOICE)
        self.put(second, "new", part_of=first)
        self.deliver(read(self.gone(5)))
        self.assertEqual(self.stands(5, 6), [("closed", "gone"), ("new", None)])
        self.assertIsNone(self.row(second)["part_of"])

    def test_the_mark_is_true_or_false(self):
        why = self.refused("bad_request", self.tasks.file, "acme", "c_1",
                           delivery(read(said(5, gone="yes"))))
        self.assertEqual(why, "reads[0].messages[0].gone must be true or false")


class TwoDays(WritingCase):
    def test_what_is_aside_closes_after_two_days(self):
        began = self.clock.now
        self.group(said(5, COUNT))
        self.deliver(read(said(6, "Thanks!"), chat=OTHER_CHAT))
        self.clock.now = began + 2 * DAY - 1
        self.deliver(list=[listed()])
        self.assertEqual(self.stands(5), [("aside", "not_named")])
        self.clock.now = began + 2 * DAY
        self.assertEqual(self.deliver(list=[listed()]), {"ok": True, "filed": 0, "closed": 0})
        self.assertEqual({(task["state"], task["why"], task["closed"])
                          for task in self.tasks.tasks("acme")},
                         {("closed", "not_named", self.clock.now),
                          ("closed", "short", self.clock.now)})

    def test_a_pass_that_failed_closes_it_too_and_never_that_of_another_job(self):
        for job in ("acme", "globex"):
            self.deliver(read(said(5, "Thanks!")), job=job)
        self.clock.now += 3 * DAY
        self.deliver(ok=False, error="no_browser")
        self.assertEqual([self.whole(job=job)["state"] for job in ("acme", "globex")],
                         ["closed", "aside"])

    def test_a_delivery_that_has_the_answer_closes_it_as_answered(self):
        self.deliver(read(said(5, COUNT), own(6, "sure")))
        self.clock.now += 3 * DAY
        self.deliver(read(own(7, "No, it did not.", quote=QUOTE)))
        self.assertEqual(self.stands(5), [("closed", "answered")])

    def test_what_waits_is_not_closed_however_long_it_does(self):
        self.filed(5, COUNT)
        self.clock.now += 30 * DAY
        self.deliver(list=[listed()])
        self.assertEqual(self.stands(5), [("new", None)])


class ADay(WritingCase):
    """A chat that takes a task and forgets it would leave the person with one that they owe and
    that does not stand among their own."""

    def working(self, *numbers, job="acme"):
        """Tasks that an agent took just now."""
        for number in numbers:
            self.deliver(read(said(number, COUNT)), job=job)
            with self.tasks._write() as db:
                self.tasks.put(db, self.whole(job=job)["id"], "working", self.clock.now,
                               to_do="the list")
        return [task["id"] for task in reversed(self.tasks.tasks(job))]

    def test_what_an_agent_took_and_said_nothing_more_of_is_the_persons_after_a_day(self):
        [task], began = self.working(5), self.clock.now
        self.clock.now = began + DAY - 1
        self.deliver(list=[listed()])
        self.assertEqual(self.stands(5), [("working", None)])
        self.clock.now = began + DAY
        self.assertEqual(self.deliver(list=[listed()]), {"ok": True, "filed": 0, "closed": 0})
        shown = self.tasks.task("acme", task)
        self.assertEqual((shown["state"], shown["who"], shown["to_do"], shown["closed"]),
                         ("yours", "you", "the list", None))
        self.assertEqual(self.row(task)["kept"], 0, "it is not the person who said so")
        self.assertEqual(self.connection.execute("SELECT * FROM changes").fetchall(), [])

    def test_a_pass_that_failed_does_it_too_and_never_that_of_another_job(self):
        for job in ("acme", "globex"):
            self.working(5, job=job)
        self.clock.now += DAY
        self.deliver(ok=False, error="no_browser")
        self.assertEqual([self.whole(job=job)["state"] for job in ("acme", "globex")],
                         ["yours", "working"])

    def test_whatever_is_said_of_it_begins_the_day_anew(self):
        """Also a report that its card is blocked. One that nobody has taken stays that."""
        self.deliver(read(said(5, COUNT)))
        task = self.whole()["id"]
        for state in ("working", "blocked", "queued", "working"):
            self.tasks.card("acme", task, "card-1", state)
            self.clock.now += DAY - 1
            self.deliver(list=[listed()])
            self.assertEqual(self.stands(5), [("working", None)], state)
        self.clock.now += 1
        self.deliver(list=[listed()])
        self.assertEqual(self.stands(5), [("yours", None)])

    def test_what_the_agent_took_before_this_was_kept_stays_with_it(self):
        self.working(5)
        self.connection.execute("UPDATE tasks SET working_at = NULL")
        self.clock.now += 30 * DAY
        self.deliver(list=[listed()])
        self.assertEqual(self.stands(5), [("working", None)])

    def test_what_awaits_the_person_awaits_them_however_long_it_does(self):
        [task] = self.working(5)
        self.tasks.draft("acme", task, "No, it did not.")
        self.clock.now += 30 * DAY
        self.deliver(list=[listed()])
        self.assertEqual(self.stands(5), [("ready", None)])


class Listening:
    """A connection that keeps every statement with its values."""

    def __init__(self, connection):
        self.connection, self.asked = connection, []

    @property
    def in_transaction(self):
        return self.connection.in_transaction

    def execute(self, statement, values=()):
        self.asked.append((statement, values))
        return self.connection.execute(statement, values)


class ByAnIndex(WritingCase):
    def test_a_delivery_never_reads_every_task_or_every_message(self):
        """The tasks of years are kept, and a delivery holds the records for as long as it
        takes."""
        self.listening = Listening(self.connection)
        self.tasks = Tasks(self.listening, threading.RLock(), self.clock, matching.answered)
        gone = {**said(8, "", author=""), "gone": True}
        self.deliver(read(said(5, COUNT), said(6, INVOICE), said(8, INVOICE)))
        self.tasks.draft("acme", self.task(6)["id"], "It is attached.")
        self.tasks.card("acme", self.task(8)["id"], "card-1", "working")
        self.deliver(read(said(5, COUNT + " Now?"), said(6, INVOICE + " Now?"), gone,
                          said(9, "Why?", quote=QUOTE), own(10, "yes")))
        self.deliver(read(said(8, INVOICE), own(11, "No, it did not.", quote=QUOTE)))
        self.tasks.mine("acme", self.task(8)["id"])
        self.tasks.close("acme", self.task(8)["id"], "done")
        self.assertGreater(len(self.listening.asked), 60)
        for statement, values in self.listening.asked:
            if statement.startswith(("SELECT", "UPDATE", "INSERT")):
                for step in self.connection.execute("EXPLAIN QUERY PLAN " + statement, values):
                    self.assertNotRegex(step["detail"], r"^SCAN (tasks|t|messages|m)\b", statement)

    def test_his_messages_are_asked_for_only_where_something_is_quoted(self):
        for quote, times in (("", 0), (QUOTE, 1)):
            listening = Listening(self.connection)
            self.tasks = Tasks(listening, threading.RLock(), self.clock, matching.answered)
            self.deliver(read(said(5 + times, INVOICE, quote=quote), kind="group"))
            self.assertEqual(sum(statement.startswith("SELECT text FROM messages")
                                 for statement, _ in listening.asked), times)


class ThePlan(WritingCase):
    def test_the_chats_in_which_he_alone_is_at_work_come_behind(self):
        chats = [f"19:{number}@thread.v2" for number in range(6)]
        for chat, state in zip(chats, ("yours", "ready", "waiting", "working", "yours", "aside")):
            self.deliver(read(said(5, COUNT), chat=chat))
            self.put(self.task(5, chat)["id"], state)
            self.clock.now += 60
        self.deliver(read(said(6, INVOICE), chat=chats[4]))
        self.put(self.task(6, chats[4])["id"], "ready")
        self.assertEqual(self.tasks.plan("acme", "teams")["force"],
                         [chats[1], chats[3], chats[4], chats[0]])


class TheWords(unittest.TestCase):
    def test_each_word_of_why_is_said_in_the_description_of_the_records(self):
        for why in ("sent", "answered", "no_reply", "dismissed", "done", "replaced", "gone",
                    "own_words", "not_named", "short"):
            self.assertIn(f"`{why}`", tasks_module.__doc__)


if __name__ == "__main__":
    unittest.main()
