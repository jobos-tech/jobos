"""What becomes of a task once the person has sent something: a reply that an agent wrote, one of
two to choose from, one that answers several messages, and words of their own. And of one that waits
for somebody, once that one writes again."""

import unittest

from tests.replies_case import ASKED, REPLY, RepliesCase
from tests.test_server_tasks import CHAT, OTHER_CHAT, SINCE, own, said

THURSDAY, FRIDAY = "I can come on Thursday at ten.", "The room is booked, so Friday it is."
CHOICES = [{"label": "Thursday", "text": THURSDAY}, {"label": "Friday", "text": FRIDAY}]
SOUTH = "And does the one of the south shelves include them as well?"
INVOICE = "Where is the invoice for the second order of this month?"


class SentCase(RepliesCase):
    def stands(self, *tasks):
        """The state of each of these tasks, and why it is off the list where it is."""
        return [(one["state"], one["why"]) for one in (self.tasks.task("acme", task)
                                                       for task in tasks)]

    def replies(self, task):
        """The replies to a task: the label and the state of each."""
        return [(one["label"], one["state"]) for one in self.tasks.task("acme", task)["drafts"]]

    def listed(self, state="open"):
        return [task["id"] for task in self.tasks.tasks("acme", state)]

    def group(self, *messages):
        """What was read of a group in which every message is for the person."""
        self.deliver(*messages, chat=OTHER_CHAT, kind="group", title="Release")

    def writes(self, author, text="I have it now.", **more):
        """Somebody else writes a message a minute later, and the reader reads it."""
        self.clock.now += 60
        return self.deliver(said(int(self.clock.now * 1000) - SINCE, text, author=author), **more)


class Choices(SentCase):
    def test_of_two_choices_the_one_that_was_sent_settles_the_task(self):
        for number, (text, states) in enumerate((
                (THURSDAY, ["sent", "superseded"]), (FRIDAY, ["superseded", "sent"]),
                (FRIDAY + " See you there.", ["superseded", "sent"])), 1):
            with self.subTest(text=text):
                chat = f"19:{number}@thread.v2"
                task = self.filed(number, chat=chat)
                self.settle(task, choices=CHOICES)
                self.assertEqual(self.sends(text, chat=chat)["closed"], 1)
                self.assertEqual(self.stands(task), [("closed", "sent")])
                self.assertEqual(self.replies(task), list(zip(("Thursday", "Friday"), states)))

    def test_where_a_message_carries_both_alike_the_first_one_counts(self):
        """Two that differ in a word more or less, or that were both sent, one after the other."""
        for number, (choices, text) in enumerate((
                (CHOICES, f"{FRIDAY} {THURSDAY}"),
                ([{"label": "Short", "text": REPLY},
                  {"label": "Long", "text": REPLY + " The south ones are not."}],
                 REPLY + " The south ones are not.")), 1):
            with self.subTest(text=text):
                chat = f"19:{number}@thread.v2"
                task = self.filed(number, chat=chat)
                self.settle(task, choices=choices)
                self.sends(text, chat=chat)
                self.assertEqual(self.stands(task), [("closed", "sent")])
                self.assertEqual([state for _, state in self.replies(task)],
                                 ["sent", "superseded"])

    def test_the_list_shows_the_first(self):
        task = self.filed()
        self.settle(task, choices=CHOICES)
        [shown] = self.tasks.tasks("acme", "ready")
        self.assertEqual((shown["id"], shown["draft"]), (task, THURSDAY))

    def test_words_of_their_own_with_a_quote_answer_it_and_neither_was_sent(self):
        task = self.filed()
        self.settle(task, choices=CHOICES)
        self.sends("I am away the whole week.", quote=ASKED)
        self.assertEqual(self.stands(task), [("closed", "answered")])
        self.assertEqual(self.replies(task), [("Thursday", "superseded"), ("Friday", "superseded")])

    def test_two_replies_to_two_tasks_that_a_message_carries_alike_are_neither(self):
        """Nobody can tell which of the two it was, so both only go aside."""
        first, second = self.filed(5), self.filed(6, SOUTH)
        for task in (first, second):
            self.settle(task)
        self.sends(REPLY)
        self.assertEqual(self.stands(first, second), [("aside", "own_words")] * 2)
        self.assertEqual(self.replies(first), [("", "superseded")])


class WhatIsLeft(SentCase):
    def test_a_reply_that_promises_leaves_the_thing_to_do(self):
        task = self.filed()
        self.settle(task, text="Will do, you have the list tomorrow.", to_do="send the list",
                    by="2026-12-25", waits_for="Ben Sample")
        self.assertEqual(self.sends("Will do, you have the list tomorrow.")["closed"], 0)
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["state"], whole["to_do"], whole["by"], whole["draft"]),
                         ("yours", "send the list", "2026-12-25", None))
        self.assertEqual(self.replies(task), [("", "sent")])
        self.assertEqual(self.listed(), [task])

    def test_a_reply_that_asks_has_the_person_wait_until_that_one_writes(self):
        task = self.filed()
        self.settle(task, text="Which of the two halls do you mean?", waits_for="Ben Sample")
        self.sends("Which of the two halls do you mean?")
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["state"], whole["who"], whole["whom"]),
                         ("waiting", "other", "Ben Sample"))
        self.writes("Ben Sample", "The one with the new shelves.")
        self.assertEqual((self.stands(task), self.tasks.task("acme", task)["whom"]),
                         ([("yours", None)], "Ben Sample"))
        self.assertEqual(len(self.listed("new")), 1, "what was written is a task of its own")

    def test_words_of_their_own_leave_what_is_to_be_done_and_wait_for_nobody(self):
        for number, (more, state) in enumerate((
                ({"to_do": "send the list"}, ("yours", None)),
                ({"waits_for": "Ben Sample"}, ("aside", "own_words"))), 1):
            chat = f"19:{number}@thread.v2"
            task = self.filed(number, chat=chat)
            self.settle(task, **more)
            self.sends("I look into it.", chat=chat)
            self.assertEqual(self.stands(task), [state])
            self.assertEqual(self.replies(task), [("", "superseded")])

    def test_a_reply_that_the_person_never_sent_does_not_count_as_sent(self):
        """Not when somebody else writes its words, not when it was sent before it was written,
        and not once its words were forgotten."""
        task = self.filed()
        self.writes("Ben Sample", REPLY)
        self.settle(task)
        self.writes("Ben Sample", REPLY)
        self.assertEqual(self.replies(task), [("", "ready")])
        with self.store.transaction() as db:
            db.execute("UPDATE drafts SET text = '', gone_at = 1.0")
        for text in ("", "\U0001f44d", "I look into it."):
            self.sends(text)
        self.assertEqual(self.replies(task), [("", "superseded")])


class Waiting(SentCase):
    def waits(self, number=5, whom="Ben Sample", chat=CHAT):
        task = self.filed(number, chat=chat)
        self.settle(task, outcome="waiting", waits_for=whom)
        return task

    def test_it_is_the_persons_again_once_that_one_writes_in_any_chat(self):
        for number, (whom, author) in enumerate((
                ("Ben Sample", "Ben Sample"), ("Ben", "Ben Sample"), ("ben sample", "Ben Sample"),
                ("Ben Sample", "Sample, Ben (Acme)")), 1):
            with self.subTest(whom=whom, author=author):
                task = self.waits(number, whom)
                self.writes("Ada Example", chat=OTHER_CHAT)
                self.assertEqual(self.stands(task), [("waiting", None)])
                self.writes(author, chat=OTHER_CHAT)
                self.assertEqual(self.stands(task), [("yours", None)])
        self.assertEqual({what for _, what, _ in self.lines()}, {"task_waiting"},
                         "it is not the person who says so")

    def test_what_is_no_new_message_of_that_one_changes_nothing(self):
        self.deliver(said(3, "The count is done."), said(5, ASKED))
        [task, _] = self.listed()
        self.settle(task, outcome="waiting", waits_for="Ben Sample")
        self.deliver(said(3, "The count is not done."))                  # an edit
        self.sends("Did you get to it?")
        self.deliver(said(4, "I am on it."))                             # older than the question
        self.deliver(said(9, "From last year.", context=True), chat=OTHER_CHAT)
        self.deliver(said(10), job="globex")
        self.assertEqual(self.stands(task), [("waiting", None)])

    def test_what_was_written_before_the_reply_that_asks_is_no_answer_to_it(self):
        """Another chat is read later, and what stands there can be older than the reply."""
        task = self.filed()
        self.settle(task, text="Which of the two halls do you mean?", waits_for="Ben Sample")
        before = int(self.clock.now * 1000) - SINCE
        self.sends("Which of the two halls do you mean?")
        self.deliver(said(before, "Lunch?"), chat=OTHER_CHAT)
        self.assertEqual(self.stands(task), [("waiting", None)])
        self.writes("Ben Sample", chat=OTHER_CHAT)
        self.assertEqual(self.stands(task), [("yours", None)])

    def test_a_reply_that_was_not_sent_yet_awaits_the_person_whoever_writes(self):
        task = self.filed()
        self.settle(task, waits_for="Ben Sample")
        self.writes("Ben Sample", "Are you there?")
        self.assertEqual((self.stands(task), self.replies(task)),
                         ([("ready", None)], [("", "ready")]))

    def test_a_name_that_nobody_has_waits_on(self):
        task = self.waits(whom="the bank")
        self.writes("Ben Sample")
        self.writes("")
        self.assertEqual(self.stands(task), [("waiting", None)])


class ForSeveral(SentCase):
    def three(self):
        """Three messages that one reply answers."""
        tasks = [self.filed(number, text) for number, text in ((5, ASKED), (6, SOUTH),
                                                               (7, INVOICE))]
        self.settle(*tasks)
        return tasks

    def test_one_reply_to_three_messages_settles_three(self):
        tasks = self.three()
        self.sends(REPLY)
        self.assertEqual(self.stands(*tasks), [("closed", "sent")] * 3)

    def test_the_list_has_the_first_of_them_alone(self):
        first, second, third = self.three()
        other = self.filed(9, chat=OTHER_CHAT)
        self.assertEqual((self.listed(), self.listed("ready"), self.listed(None)),
                         ([other, first], [first], [other, first]))
        self.assertEqual([part["id"] for part in self.tasks.task("acme", first)["parts"]],
                         [second, third])
        self.sends("I look into it.")
        self.assertEqual((self.listed("aside"), self.listed("answered"),
                          self.tasks.aside("acme")), ([first], [first], {"own_words": 1}))

    def test_what_is_to_be_done_stays_on_the_list_with_its_parts(self):
        first, second = self.filed(5), self.filed(6, SOUTH)
        self.settle(first, second, to_do="send the list")
        self.sends("I look into it.")
        self.assertEqual(self.stands(first, second), [("yours", None)] * 2)

    def test_words_that_quote_one_of_them_answer_that_one_alone(self):
        first, second, third = self.three()
        self.sends("It is on its way.", quote=INVOICE)
        self.assertEqual(self.stands(first, second, third),
                         [("ready", None), ("ready", None), ("closed", "answered")])

    def test_words_behind_one_of_them_in_a_group_leave_the_reply_to_all(self):
        """What the person writes there can be the answer to whoever wrote last, and the others
        still wait for theirs."""
        self.group(said(5, ASKED, author="Ada Example", mentions=["User Name"]),
                   said(6, SOUTH, author="Ben Sample", mentions=["User Name"]))
        second, first = self.listed()
        self.settle(first, second)
        self.clock.now += 60
        self.group(own(int(self.clock.now * 1000) - SINCE, "I look into it."))
        self.assertEqual(self.stands(first, second), [("ready", None)] * 2)

    def test_what_was_part_of_a_message_that_is_gone_or_was_edited_waits_by_itself(self):
        """The reply to all of them went with the message that led, and nobody answered the
        others."""
        for number, (change, why) in enumerate((
                (lambda at: said(at, "", author="", gone=True), "gone"),
                (lambda at: said(at, "Did the count of the west shelves include them?"),
                 "replaced")), 1):
            with self.subTest(why=why):
                chat = f"19:{number}@thread.v2"
                tasks = [self.filed(number * 10 + more, text, chat=chat)
                         for more, text in ((0, ASKED), (1, SOUTH), (2, INVOICE))]
                self.settle(*tasks)
                self.tasks.close("acme", tasks[2], "done")
                self.deliver(change(number * 10), chat=chat)
                self.assertEqual(self.stands(*tasks),
                                 [("closed", why), ("new", None), ("closed", "done")])
                self.assertIn(tasks[1], self.listed("new"))
                self.assertEqual(self.tasks.task("acme", tasks[0])["parts"], [])

    def test_what_was_part_of_something_to_be_done_is_the_persons_by_itself(self):
        first, second = self.filed(5), self.filed(6, SOUTH)
        self.settle(first, second, outcome="to_do", to_do="send both lists")
        self.deliver(said(5, "", author="", gone=True))
        self.assertEqual(self.stands(first, second), [("closed", "gone"), ("yours", None)])
        self.assertEqual(self.listed(), [second])

    def test_a_part_that_the_person_takes_is_a_task_of_its_own(self):
        for number, (outcome, more, state) in enumerate((
                ("open", {}, "yours"), ("taken", {}, "working"),
                ("waiting", {"waits_for": "Ben Sample"}, "waiting")), 1):
            with self.subTest(outcome=outcome):
                chat = f"19:{number}@thread.v2"
                first, second = (self.filed(number * 10 + more, chat=chat) for more in (0, 1))
                self.settle(first, second)
                self.settle(second, outcome=outcome, **more)
                self.assertEqual(self.stands(first, second), [("ready", None), (state, None)])
                self.assertIn(second, self.listed())
                self.assertEqual(self.tasks.task("acme", first)["parts"], [])

    def test_a_draft_that_names_no_sources_is_on_the_list_also_where_its_task_was_a_part(self):
        first, second = self.filed(5), self.filed(6, SOUTH)
        self.settle(first, second)
        self.tasks.draft("acme", second, "The south ones are not.")
        self.assertEqual([(one["id"], one["draft"]) for one in self.tasks.tasks("acme", "ready")],
                         [(second, "The south ones are not."), (first, REPLY)])
        self.assertEqual(self.tasks.task("acme", first)["parts"], [])

    def test_a_part_of_what_is_the_persons_can_be_taken_out_of_it_too(self):
        first, second = self.filed(5), self.filed(6, SOUTH)
        self.settle(first, second, outcome="to_do", to_do="send both lists")
        self.tasks.mine("acme", second)
        self.assertEqual(self.listed(), [second, first])
        self.assertEqual(self.lines(), [("program", "task_taken", str(second))])

    def test_a_part_that_waited_for_the_same_one_can_wait_by_itself_again(self):
        first, second = self.filed(5), self.filed(6, SOUTH)
        self.settle(second, outcome="waiting", waits_for="Ben Sample")
        self.settle(first, second, outcome="missing", text="Which halls.")
        for task in (first, second, second):
            self.settle(task, outcome="waiting", waits_for="Ben Sample")
        self.assertEqual(self.listed("waiting"), [second, first])
        self.assertEqual(self.lines(), [("program", "task_waiting", str(task))
                                        for task in (second, first, second)])

    def test_what_the_pass_opens_again_is_on_the_list_also_where_it_was_a_part(self):
        first, second = self.filed(5), self.filed(6, SOUTH)
        self.settle(first, second)
        self.sends("I look into it.")
        self.settle(second, outcome="open", writer="pass")
        self.assertEqual(self.listed(), [second])


if __name__ == "__main__":
    unittest.main()
