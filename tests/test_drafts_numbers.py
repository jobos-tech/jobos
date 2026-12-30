"""How good the replies of an agent were, in numbers (`jobos.server.drafts_numbers`)."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.server import clock, drafts, drafts_numbers, forgetting
from tests.numbers_case import DAY, FIRST, HOUR, LAST, MINUTE, NUMBERS, Fortnight

NOBODY = {"all": 0, "answered": 0}


def flat(numbers):
    """Each number of the answer by itself."""
    for value in numbers.values():
        yield from flat(value) if isinstance(value, dict) else [value]


class Counting(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lived = Fortnight(Path(tmp.name) / "server.db", Path(tmp.name) / "state")
        self.store = self.lived.store
        self.addCleanup(self.store.close)

    def counted(self, job="acme", first=FIRST, last=LAST, by=None):
        return drafts_numbers.counted(self.store, job, first, last,
                                      by or clock.of(self.store, job), self.lived.state)


class TheFortnight(Counting):
    def test_each_number_of_an_invented_fortnight(self):
        numbers = [number for number in flat(NUMBERS) if number is not False]
        self.assertEqual(len(set(numbers)), len(numbers), "two numbers are the same")
        with self.assertLogs("jobos.server", "WARNING"):    # of the messages that were not sent
            self.lived.live()
        before = "\n".join(self.store._connection.iterdump()), self.lived.lines()
        self.assertEqual(self.counted(), NUMBERS)
        self.assertEqual(("\n".join(self.store._connection.iterdump()), self.lived.lines()), before)


class WhatIsLeft(Counting):
    """What is told from what the records keep of a task, on a morning on which little happens."""

    def setUp(self):
        super().setUp()
        self.lived.clock.now = FIRST + 8 * HOUR
        self.lived.there()
        self.chat = self.lived.chat()

    def look(self, *asked, chat=None):
        """A look at these messages, or at a new one. -> the numbers of the tasks."""
        tasks = []
        for text in asked or [()]:
            tasks.append(self.lived.comes(chat or self.chat, *text)[0])
            self.lived.passes(1)
        self.lived.look = self.lived.next()
        self.lived.passes(MINUTE)
        return tasks

    def test_without_records_nothing_is_said_that_nobody_knows(self):
        numbers = self.counted()
        self.assertEqual({key for key, value in numbers.items() if value is None},
                         {"changed_by", "loose", "unread", "seconds", "tokens"})
        self.assertEqual({number for number in flat(numbers) if number is not None}, {0})

    def test_a_day_is_one_of_the_jobs_clock(self):
        for hour in (23, 25):
            self.lived.clock.now = FIRST + hour * HOUR
            self.lived.comes(self.chat)
        behind = clock.Clock("acme", None, True, lambda moment: -5 * HOUR)
        self.assertEqual([self.counted()["days"], self.counted(by=behind)["days"]], [2, 1])

    def test_a_task_that_is_no_message_of_a_chat_counts_nowhere(self):
        """What the person owes can come from elsewhere, and has no moment for an identifier."""
        nothing = self.counted()
        task, *_ = self.lived.comes(self.chat)
        self.assertEqual(self.counted()["messages"]["all"], 1)
        self.store._connection.execute(
            "UPDATE tasks SET source = 'memory', conversation = '', message = 's_1' WHERE id = ?",
            (task,))
        self.assertEqual(self.counted(), nothing)

    def test_a_look_that_nobody_was_given_is_none(self):
        task, *_ = self.lived.comes(self.chat)
        self.lived.passes(HOUR)         # no agent asks for work any more
        self.lived.asks(task)
        self.assertEqual(self.counted()["looks"]["all"], 0)
        self.lived.there()
        self.lived.next()
        self.assertEqual(self.counted()["looks"], {
            "all": 1, "asked": 1, "reply": 0, "open": 0, "no_reply": 0, "given_up": 0,
            "overtaken": 0, "at_work": 1})

    # Of a message that needs no reply

    def none(self, *what):
        """Hold what is counted of the messages that need no reply against these three numbers."""
        self.assertEqual(self.counted()["no_reply"],
                         dict(zip(("all", "answered", "brought_back"), what)))

    def test_it_is_known_whatever_happens_to_the_message_then(self):
        text = f"{self.lived.words(6)}?"
        first, second, third, fourth = self.look((text,), (), (), ())
        for task in (first, second, third, fourth):
            self.lived.stores(task, outcome="nothing")
            self.lived.passes(1)
        message = self.store.tasks.task("acme", second)["asked"]
        kept = {key: message[key] for key in ("id", "author", "sent", "images", "context")}
        self.lived.reads(self.chat, {**kept, "text": self.lived.words(5), "quote": "",
                                     "files": []})
        message = self.store.tasks.task("acme", third)["asked"]
        kept = {key: message[key] for key in ("id", "author", "sent", "images", "context")}
        self.lived.deletes(self.chat, kept)
        self.store.tasks.close("acme", fourth, "dismissed", way="page")
        self.assertEqual([self.store.tasks.task("acme", task)["why"]
                          for task in (first, second, third, fourth)],
                         ["no_reply", "replaced", "gone", "dismissed"])
        self.none(4, 0, 0)
        self.lived.writes(self.chat, self.lived.words(3), quote=text)
        self.assertEqual(self.store.tasks.task("acme", first)["why"], "answered")
        self.none(4, 1, 0)
        self.assertEqual(self.counted()["looks"]["no_reply"], 1)

    def test_one_that_was_brought_back_is_not_answered_as_well(self):
        """The person asked for a look at it, and puts it back on the list at once."""
        task, *_ = self.lived.comes(self.chat)
        self.lived.asks(task)
        self.lived.look = self.lived.next()
        self.lived.passes(MINUTE)
        self.lived.stores(task, outcome="nothing")
        drafts.wait(self.store, "acme", task, self.lived.words(2), self.lived.clock.now, "page")
        self.lived.writes(self.chat, self.lived.words(3))
        self.none(1, 0, 1)

    def test_a_second_look_can_say_what_the_first_one_did_not(self):
        task, = self.look()
        self.lived.stores(task, outcome="missing", text=self.lived.words(4))
        self.lived.passes(MINUTE)
        self.lived.asks(task)
        self.lived.look = self.lived.next()
        self.lived.passes(MINUTE)
        self.lived.stores(task, outcome="nothing")
        self.none(1, 0, 0)
        looks = self.counted()["looks"]
        self.assertEqual((looks["open"], looks["no_reply"]), (1, 1))

    def test_a_look_is_named_by_the_reply_that_it_wrote(self):
        replied, lacking = self.look((), ())
        self.lived.stores(lacking, outcome="missing", text=self.lived.words(4))
        self.lived.stores(replied)
        looks = self.counted()["looks"]
        self.assertEqual((looks["reply"], looks["open"]), (1, 0))

    def test_what_had_a_reply_first_is_none_of_them(self):
        """A look at two messages stores the reply to one, and then that the other needs none."""
        text = f"{self.lived.words(6)}?"
        replied, needless = self.look((text,), ())
        self.lived.stores(replied)
        self.lived.passes(1)
        self.lived.stores(needless, outcome="nothing")
        self.lived.passes(MINUTE)
        self.lived.writes(self.chat, self.lived.words(5), quote=text)
        self.assertEqual(self.store.tasks.task("acme", replied)["why"], "answered")
        self.none(1, 0, 0)          # the message that the person quotes is the one they answer
        self.store.tasks.mine("acme", replied, "page")
        self.none(1, 0, 0)
        self.assertEqual(self.counted()["looks"]["reply"], 1)

    def test_a_part_that_the_person_takes_out_of_a_reply_is_none_of_them(self):
        first, second = self.look((), ())
        self.lived.stores(first, second)
        self.lived.passes(MINUTE)
        self.store.tasks.mine("acme", second, "page")
        self.none(0, 0, 0)

    def test_what_was_missing_is_open_whatever_happens_then(self):
        text = f"{self.lived.words(6)}?"
        chats = [self.lived.chat() for _ in range(3)]
        tasks = []
        for chat in chats:
            tasks += self.look((text,), chat=chat)
            self.lived.stores(tasks[-1], outcome="missing", text=self.lived.words(4))
        self.lived.passes(MINUTE)
        self.lived.writes(chats[0], self.lived.words(3), quote=text)
        self.lived.writes(chats[1], self.lived.words(3))
        self.assertEqual([self.store.tasks.task("acme", task)["why"] for task in tasks],
                         ["answered", "own_words", None])
        self.none(0, 0, 0)
        self.lived.passes(MINUTE)
        self.store.tasks.mine("acme", tasks[1], "page")
        self.lived.stores(tasks[2], writer="chat", outcome="nothing")
        self.assertEqual(self.store.tasks.task("acme", tasks[2])["why"], "no_reply")
        self.none(0, 0, 0)
        self.assertEqual(self.counted()["looks"]["open"], 3)

    # Of a message that a rule left out

    def test_what_a_rule_left_out_is_known_when_it_is_closed(self):
        group = self.lived.chat("group")
        for chat, words in ((self.chat, 2), (group, 2), (group, 5)):
            _, message, _ = self.lived.comes(chat, self.lived.words(words))
            self.lived.passes(MINUTE)
            self.lived.deletes(chat, message)
        for chat, words in ((self.chat, 2), (group, 5)):
            task, *_ = self.lived.comes(chat, self.lived.words(words))
            self.lived.passes(MINUTE)
            self.store.tasks.close("acme", task, "dismissed", way="page")
        self.assertEqual([self.counted()[why] for why in ("short", "not_named")],
                         [{**NOBODY, "all": 2}, {**NOBODY, "all": 3}])

    def short(self, *what):
        """Hold what is counted of the short messages against these two numbers."""
        self.assertEqual(self.counted()["short"], dict(zip(("all", "answered"), what)))

    def test_an_answer_is_one_that_stands(self):
        """What was deleted is no answer and stands between no other two messages, and of a row
        that no read gave whole nobody knows what it is."""
        for between in ({"text": "", "files": [], "gone": True}, {"text": "", "files": []}):
            self.lived.comes(self.chat, self.lived.words(2), ago=30)
            self.lived.reads(self.chat, {**self.lived.message(
                self.chat["author"], self.lived.words(2), 20), **between})
            self.lived.writes(self.chat, self.lived.words(3), ago=10)
            self.lived.passes(HOUR)
        self.lived.comes(self.chat, self.lived.words(2), ago=30)
        own = self.lived.message(self.lived.person, self.lived.words(3), 10)
        self.lived.reads(self.chat, own)
        self.short(3, 3)
        self.lived.deletes(self.chat, own)
        self.short(3, 2)

    def test_an_answer_is_to_what_it_quotes(self):
        """A message with few letters is shown by no quote that `Tasks` knows it by."""
        quoted, *_, text = self.lived.comes(self.chat, self.lived.words(2), ago=30)
        self.lived.writes(self.chat, self.lived.words(3), ago=20,
                          quote=f"{self.chat['author']} 10:04\n{text}")
        self.assertEqual(self.store.tasks.task("acme", quoted)["why"], "short")
        self.short(1, 1)
        self.lived.passes(HOUR)
        self.lived.comes(self.chat, self.lived.words(2), ago=30)
        self.lived.writes(self.chat, self.lived.words(3), quote=self.lived.words(2))
        self.short(2, 1)

    def test_what_the_person_writes_later_than_in_an_hour_is_something_else(self):
        """But for what quotes the message, whenever that comes."""
        for later, quotes, answered in ((HOUR, False, 1), (HOUR + 1, False, 1), (DAY, True, 2)):
            *_, text = self.lived.comes(self.chat, self.lived.words(2), ago=0)
            self.lived.passes(later)
            self.lived.writes(self.chat, self.lived.words(3), quote=text if quotes else "")
            self.assertEqual(self.counted()["short"]["answered"], answered)
            self.lived.passes(1)

    def test_the_next_message_is_one_of_the_same_chat(self):
        self.lived.comes(self.chat, self.lived.words(2))
        self.lived.writes(self.lived.chat(), self.lived.words(3))
        self.short(1, 0)

    # Of a reply

    def replies(self, **what):
        """Hold what became of the replies against these numbers. The others are 0."""
        self.assertEqual({key: value for key, value in self.counted()["replies"].items() if value},
                         what)

    def test_a_reply_that_was_overtaken_stays_so_when_another_one_comes(self):
        task, = self.look()
        self.lived.stores(task)
        self.lived.passes(MINUTE)
        forgetting.forget_words(self.store, "acme", task, self.lived.clock.now, "command")
        self.replies(all=1, overtaken=1)
        self.lived.passes(MINUTE)
        text = self.lived.stores(task, writer="chat")
        self.replies(all=2, in_a_chat=1, overtaken=1, waiting=1)
        self.lived.passes(MINUTE)
        self.lived.writes(self.chat, text)
        self.replies(all=2, in_a_chat=1, overtaken=1, as_written=1)
        self.assertEqual(self.counted()["sent_later"], 0)

    def test_one_that_was_not_used_before_its_message_went_was_not_overtaken(self):
        task, message, _ = self.lived.comes(self.chat)
        self.lived.look = self.lived.next()
        self.lived.stores(task)
        self.lived.passes(MINUTE)
        self.store.tasks.mine("acme", task, "page")
        self.lived.passes(MINUTE)
        self.lived.deletes(self.chat, message)
        self.assertEqual(self.store.tasks.task("acme", task)["why"], "gone")
        self.replies(all=1, not_used=1)

    def test_one_that_awaits_the_person_again_was_not_sent_back(self):
        """They asked for another one without a word, and nothing came of that look."""
        task, = self.look()
        self.lived.stores(task)
        self.lived.passes(MINUTE)
        self.lived.asks(task)
        self.lived.next()
        self.replies(all=1, not_used=1)
        self.lived.gives_up()
        self.replies(all=1, waiting=1)

    def test_a_third_version_that_was_sent_counts_for_both_before_it(self):
        task, = self.look()
        self.lived.stores(task)
        for _ in range(2):
            self.lived.passes(MINUTE)
            text = self.lived.stores(task, writer="chat", word=self.lived.words(2))
        self.lived.passes(MINUTE)
        self.assertEqual(self.counted()["sent_later"], 0)
        self.lived.writes(self.chat, text)
        self.replies(all=3, in_a_chat=2, sent_back=2, as_written=1)
        self.assertEqual(self.counted()["sent_later"], 2)

    def test_a_message_of_which_nobody_reported_anything_was_told(self):
        """The time to read a reply begins with it, as it can have arrived."""
        for reported, unread in ((None, 1), ("2", 1)):
            chat = self.lived.chat()
            task, = self.look(chat=chat)
            text = self.lived.stores(task)
            self.lived.passes(MINUTE)
            tell = self.store.looks.next("acme", True, self.lived.clock.now)["tell"]
            if reported:
                with self.assertLogs("jobos.server", "WARNING"):
                    self.store.looks.told("acme", tell["looks"], self.lived.clock.now, reported)
            self.lived.passes(3)
            self.lived.writes(chat, text)
            self.assertEqual(self.counted()["unread"]["all"], unread)
        self.assertEqual(self.counted()["seconds"]["of"], 1)

    def test_a_reply_before_the_end_of_its_look_was_told_when_its_own_message_went(self):
        """The message of the end is about the other one, and says nothing of the first."""
        first, second = self.look((None, 60), (None, 59))
        text = self.lived.stores(first)
        self.lived.passes(MINUTE)
        self.lived.tells()
        self.lived.passes(9 * MINUTE)
        self.lived.stores(second)
        self.lived.tells()
        self.assertEqual(self.counted()["seconds"], {"half": 182, "most": 720, "of": 2})
        self.assertEqual({key: value for key, value in self.counted()["looks"].items() if value},
                         {"all": 1, "reply": 1})
        self.lived.writes(self.chat, text)
        self.assertEqual(self.counted()["unread"], {"all": 0, "of": 1})

    def test_one_whose_own_message_did_not_go_was_not_told_with_the_end_of_its_look(self):
        first, second = self.look((None, 60), (None, 59))
        self.lived.stores(first)
        with self.assertLogs("jobos.server", "WARNING"):
            self.lived.tells(why="2")
        self.lived.passes(9 * MINUTE)
        self.store._connection.execute("UPDATE looks SET tells = 3")
        self.lived.stores(second)
        self.lived.tells()
        self.assertEqual(self.counted()["seconds"], {"half": 660, "most": 660, "of": 1})

    def test_nobody_knows_when_a_message_was_edited(self):
        task, message, _ = self.lived.comes(self.chat)
        self.lived.look = self.lived.next()
        self.lived.stores(task)
        self.lived.tells()
        self.lived.passes(HOUR)
        self.lived.there()
        self.lived.reads(self.chat, {**message, "text": f"{self.lived.words(6)}?"})
        self.lived.passes(MINUTE)
        self.lived.look = self.lived.next()
        self.lived.stores(self.lived.newest("tasks"))
        self.lived.tells()
        self.replies(all=2, overtaken=1, waiting=1)
        self.assertEqual(self.counted()["seconds"], {"half": 90, "most": 90, "of": 1})

    def test_the_person_was_there_where_their_screen_was_recorded(self):
        """Without an end that the computer said, a recording goes to the end of its five minutes.
        Sound alone says nothing of the person."""
        computer = self.lived.computers["acme"]
        for hour, track, start, ended, number in (
                (10, ring.VIDEO, 2000, 1800, 1), (12, ring.VIDEO, 2000, 1801, 1),
                (14, ring.AUDIO, 200, 100, 1), (16, ring.VIDEO, 1900, None, 2)):
            moment = self.lived.clock.now = FIRST + hour * HOUR
            self.store.record_segment(
                computer.id, "acme", ring.segment_name(track, moment - start), track,
                moment - start, 10, f"{hour:064x}", ended and moment - ended)
            chat = self.lived.chat()
            task, *_ = self.lived.comes(chat, ago=0)
            self.lived.passes(5 * MINUTE)
            self.lived.there()
            self.lived.look = self.lived.next()
            self.lived.stores(task)
            self.lived.tells()
            self.assertEqual(self.counted()["seconds"]["of"], number, (hour, track))

    # Of the models

    def test_what_the_looks_took_is_said_where_both_are_known(self):
        self.look()
        self.assertIsNone(self.counted()["tokens"])
        self.lived.takes(FIRST, new=900, output=100)
        self.assertEqual(self.counted()["tokens"],
                         {"a_look": 1000, "new": 900, "output": 100, "at_least": False})
        self.assertIsNone(self.counted(last=FIRST + HOUR)["tokens"])

    def test_a_request_without_one_of_its_counts_took_more_than_is_known(self):
        for day, lacks in enumerate(("new", "written", "output"), 1):
            begins = self.lived.clock.now = FIRST + day * DAY
            self.lived.there()
            self.lived.stores(*self.look(chat=self.lived.chat()))
            self.lived.takes(begins, **{"new": 1, "written": 1, "output": 1, lacks: None})
            self.assertEqual(self.counted(first=begins, last=begins + DAY)["tokens"], {
                "a_look": 2, "new": 2 - (lacks != "output"), "output": int(lacks != "output"),
                "at_least": True})

    def test_a_line_that_the_server_has_not_taken_in_yet_counts_once(self):
        self.look()
        self.lived.takes(FIRST, new=900, output=100)
        self.lived.clock.now = LAST
        self.lived.takes(FIRST, waits=True, new=40, output=5)
        # Of another time, for something else and of another job.
        self.lived.takes(FIRST - 1, waits=True, new=1)
        self.lived.takes(LAST, waits=True, new=1)
        self.lived.takes(FIRST, "chats", waits=True, new=1)
        self.lived.job = "globex"
        self.lived.takes(FIRST, waits=True, new=1)
        tokens = {"a_look": 1045, "new": 940, "output": 105, "at_least": False}
        self.assertEqual(self.counted()["tokens"], tokens)

        read, lay = self.store.usage.not_taken, self.lived.lines()

        def late(state):
            """The server took everything in at the moment before."""
            self.store.usage.take(state)
            return read(state)

        with mock.patch.object(self.store.usage, "not_taken", late):
            self.assertEqual(self.counted()["tokens"], tokens)
        # A server that ended before it had removed what it took in.
        for name, held in lay.items():
            (self.lived.state / "usage" / name).write_bytes(held)
        self.assertEqual(self.counted()["tokens"], tokens)

    def test_where_nobody_knows_the_state_directory_the_records_are_counted(self):
        self.look()
        self.lived.takes(FIRST, new=900, output=100)
        self.lived.takes(FIRST, waits=True, new=40, output=5)
        by = clock.of(self.store, "acme")
        self.assertEqual(
            drafts_numbers.counted(self.store, "acme", FIRST, LAST, by, None)["tokens"]["a_look"],
            1000)

    def test_a_request_that_failed_lacks_no_count(self):
        self.look()
        self.lived.takes(FIRST, new=900, output=100)
        self.lived.takes(FIRST, ended="time", new=None, written=None, output=None)
        self.assertIs(self.counted()["tokens"]["at_least"], False)


if __name__ == "__main__":
    unittest.main()
