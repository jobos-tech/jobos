"""The line that a promise of the person has among the tasks (`jobos.server.promises`): that it
comes and goes with its statement, that it has no word of it, and that what is read in the chats and
what an agent guesses takes it off no list."""

import contextlib
import sqlite3
import time
import unittest
from unittest import mock

from jobos.server import drafts, forgetting, promises, statements, telling
from jobos.server import store as store_module
from jobos.server.refused import Refused
from jobos.server.store import Store, StoreError
from jobos.server.tasks import TasksError
from tests import tasks_before
from tests.promises_case import (ASKED, CREW, GONE, OTHER_CHAT, PILOT, SIGNS, T0, Case, message)

YOURS = {"state": "yours", "why": None}


class WithItsStatement(Case):
    def test_a_promise_comes_and_goes_with_its_statement(self):
        """Withdrawn, somebody else's, or neither a commitment nor an action any more: the line
        closes with a word of its own, and opens again under its number."""
        decided, left_open, promised = self.said(PILOT, SIGNS, CREW)
        [line] = self.tasks.tasks("acme", "open")
        self.assertEqual({key: line[key] for key in (
            "source", "message", "conversation", "state", "who", "text", "author", "title", "by",
            "draft", "filed")}, {
                "source": "memory", "message": promised["id"], "conversation": "",
                "state": "yours", "who": "you", "text": CREW["text"], "author": "", "title": "",
                "by": None, "draft": None, "filed": self.now})
        number, identifier = line["id"], promised["id"]
        for change, back in (
                (lambda: self.statements.withdraw("acme", identifier, "page"),
                 lambda: self.statements.restore("acme", identifier, "page")),
                (lambda: self.statements.correct("acme", identifier, {"whose": "Ada"}, "page"),
                 lambda: self.statements.correct("acme", identifier, {"whose": "me"}, "page")),
                (lambda: self.statements.correct("acme", identifier, {"kind": "fact"}, "page"),
                 lambda: self.statements.correct("acme", identifier, {"kind": "commitment"},
                                                 "page"))):
            self.now += 60
            change()
            self.assertEqual((self.open(), self.of(number), self.of(number, "closed")),
                             ([], GONE, {"closed": self.now}))
            back()
            self.assertEqual((self.open(), self.of(number), self.of(number, "closed")),
                             ([number], YOURS, {"closed": None}))
        self.assertEqual([self.line_of(one["id"]) for one in (decided, left_open)], [None, None])

    def test_a_correction_of_the_words_shows_at_once(self):
        number = self.promise()
        self.statements.correct("acme", self.noted["id"], {"text": "Send Ada both lists."}, "page")
        self.assertEqual(self.of(number, "text", "state"),
                         {"text": "Send Ada both lists.", "state": "yours"})

    def test_a_commitment_and_an_action_of_the_person_have_a_line_and_nothing_else_has(self):
        written = [(kind, whose) for kind in statements.KINDS for whose in ("me", "Me", "", "Ada")]
        answers = [self.write(person=True, day="2026-03-14", statements=[
            {"kind": kind, "whose": whose, "text": f"It is a {kind} of {whose or 'nobody'}."}])[0]
            for kind, whose in written]
        self.assertEqual([one for one, answer in zip(written, answers)
                          if self.line_of(answer["written"]["id"])],
                         [(kind, whose) for kind in ("commitment", "action")
                          for whose in ("me", "Me")])

    def test_one_that_becomes_the_persons_has_a_line_from_then_on(self):
        [hers] = self.said({**CREW, "whose": "Ada"})
        self.assertIsNone(self.line_of(hers["id"]))
        self.statements.correct("acme", hers["id"], {"whose": "me"}, "page")
        self.assertEqual(self.open(), [self.line_of(hers["id"])["id"]])

    def test_one_that_is_written_twice_has_one_line(self):
        number = self.promise()
        self.assertEqual(list(self.quoted(self.meeting, CREW)[0]), ["there"])
        self.assertEqual(self.open(), [number])

    def test_the_day_from_which_a_statement_holds_is_none_by_which_it_is_due(self):
        """One that is noted by hand holds from today, and would be overdue tomorrow. By which day
        it is to be done an agent can say."""
        [answer] = self.write(person=True, day="2026-03-14", statements=[
            {"kind": "action", "whose": "me", "text": "Send the crew list by Friday."}])
        number = self.line_of(answer["written"]["id"])["id"]
        self.assertEqual(self.of(number, "by"), {"by": None})
        self.settles(number, to_do="Send it.", by="2026-03-20")
        self.assertEqual(self.of(number, "by"), {"by": "2026-03-20"})

    def test_of_several_that_are_written_at_once_the_later_one_is_the_newer(self):
        """Their identifiers are in no order."""
        written = self.said(*({**CREW, "text": f"Send Ada list {number}."} for number in range(9)))
        lines = [self.line_of(one["id"])["id"] for one in written]
        self.assertEqual((lines, self.open()), (sorted(lines), sorted(lines, reverse=True)))

    def test_a_line_is_of_the_job_of_its_statement(self):
        self.globex()
        number = self.promise()
        self.assertEqual((self.open("globex"), self.open()), ([], [number]))
        with self.assertRaises(TasksError):
            self.tasks.task("globex", number)

    def test_there_is_no_statement_without_its_line(self):
        """Both are written in one transaction."""
        meeting = self.met()
        with mock.patch.object(promises, "follow", side_effect=sqlite3.OperationalError("full")), \
                self.assertRaises(sqlite3.OperationalError):
            self.stated(meeting, CREW)
        self.assertEqual((self.table("statements"), self.table("tasks")), ([], []))


class NoWordOfIt(Case):
    """The list reads the words from the statement. So what is taken out of the memory is gone from
    the list too, and nothing is to be taken out of a second place."""

    def words(self, *texts: str) -> list[str]:
        """Which of these texts can be read in the files of the records."""
        held = b"".join(path.read_bytes() for path in self.data.glob("server.db*"))
        return [text for text in texts if text.encode() in held]

    def test_the_row_has_the_identifier_and_no_word(self):
        row = self.row(self.promise())
        self.assertEqual({key: value for key, value in row.items() if value}, {
            "id": row["id"], "job": "acme", "source": "memory", "message": self.noted["id"],
            "version": 1, "files": "[]", "state": "yours", "filed_at": self.now})

    def test_a_statement_that_is_removed_takes_its_line_and_what_was_said_of_it(self):
        number = self.promise()
        self.settles(number, to_do="Mail the roster to Ada.", what="the roster", by="2026-03-20")
        self.settles(number, outcome="waiting", waits_for="Cleo Sample")
        self.statements.remove("acme", self.noted["id"])
        self.assertEqual((self.open(), self.of(number)), ([], GONE))
        self.assertEqual(self.of(number, "text", "what", "to_do", "by", "whom", "promised"), {
            "text": "", "what": "", "to_do": "", "by": None, "whom": "", "promised": None})
        self.assertEqual(self.words(CREW["text"], "Mail the roster", "the roster", "Cleo Sample"),
                         [])

    def test_so_does_the_name_of_whoever_it_waited_for(self):
        """Also where nothing else was said of it. A message goes on waiting for them."""
        asked, number = self.asks(), self.promise()
        for task in (asked, number):
            self.settles(task, outcome="waiting", waits_for="Cleo Sample")
        self.statements.remove("acme", self.noted["id"])
        self.assertEqual([self.of(task, "state", "whom") for task in (asked, number)], [
            {"state": "waiting", "whom": "Cleo Sample"}, {"state": "closed", "whom": ""}])

    def test_a_deletion_of_the_meeting_takes_it_as_well(self):
        number = self.promise()
        self.settles(number, to_do="Mail the roster to Ada.")
        at = int(self.noted["at"])
        self.assertEqual(self.plan(at, at + 1)["plan"]["statements"][0]["id"], self.noted["id"])
        self.delete(at, at + 1)
        self.assertEqual((self.open(), self.of(number), self.of(number, "text", "lost")),
                         ([], GONE, {"text": "", "lost": self.now}))
        self.assertEqual(self.words(CREW["text"], "Mail the roster"), [])

    def test_a_deletion_of_another_time_takes_nothing_of_it(self):
        number = self.promise()
        self.settles(number, to_do="Mail the roster to Ada.")
        self.delete(T0 + 10, T0 + 20)
        self.assertEqual(self.of(number, "state", "text", "to_do"), {
            "state": "yours", "text": CREW["text"], "to_do": "Mail the roster to Ada."})

    def test_a_meeting_whose_record_is_kept_keeps_its_promises_on_the_list(self):
        """The statements stay then."""
        number, at = self.promise(), int(self.noted["at"])
        self.delete(at, at + 1, keep_notes=True)
        self.assertEqual(self.of(number, "state", "text"),
                         {"state": "yours", "text": CREW["text"]})

    def test_the_reply_to_the_message_that_it_belongs_to_goes_with_it(self):
        """Whoever wrote it had been given the promise."""
        asked, number = self.asks(), self.promise()
        self.settles(asked, outcome="reply", same_as=number)
        at = int(self.noted["at"])
        self.delete(at, at + 1)
        whole = self.tasks.task("acme", asked)
        self.assertEqual((whole["state"], whole["text"], whole["parts"]), ("yours", ASKED, []))
        self.assertEqual([(one["text"], one["gone"]) for one in whole["drafts"]], [("", self.now)])
        self.assertEqual((whole["lost"], self.of(number)), (self.now, GONE))

    def test_a_message_that_never_had_a_reply_lost_none_with_it(self):
        asked, number = self.asks(), self.promise()
        with self.store.transaction() as db:
            self.tasks.join(db, asked, [number], self.now)
        self.statements.remove("acme", self.noted["id"])
        self.assertEqual((self.of(asked, "state", "lost"), self.of(number)),
                         ({"state": "new", "lost": None}, GONE))

    def test_the_words_of_the_replies_can_be_forgotten_and_the_line_stays(self):
        number = self.promise()
        self.settles(number, to_do="Mail the roster to Ada.")
        self.assertEqual(forgetting.forget_words(self.store, "acme", None, self.now, "page"),
                         {"replies": 0, "of": [], "tasks": [number]})
        self.assertEqual(self.of(number, "state", "to_do", "text"),
                         {"state": "yours", "to_do": "", "text": CREW["text"]})


class TheWordOfThePerson(Case):
    def test_done_closes_the_line_and_changes_nothing_in_the_memory(self):
        """That they promised it stays true. What becomes of the statement later opens nothing."""
        number = self.promise()
        before = self.table("statements"), self.table("statement_changes")
        self.now += 60
        self.tasks.close("acme", number, "done", way="page")
        done = {"state": "closed", "why": "done"}
        self.assertEqual((self.open(), self.of(number)), ([], done))
        self.assertEqual((self.table("statements"), self.table("statement_changes")), before)
        self.statements.withdraw("acme", self.noted["id"], "page")
        self.statements.restore("acme", self.noted["id"], "page")
        self.assertEqual(self.of(number), done)
        self.assertEqual(self.of(number, "closed"), {"closed": self.now})

    def test_one_that_is_done_can_be_opened_again(self):
        number = self.promise()
        self.tasks.close("acme", number, "done")
        self.tasks.mine("acme", number)
        self.assertEqual(self.of(number), YOURS)

    def test_what_is_no_promise_any_more_is_opened_by_nobody(self):
        """Also one that was done before. The way back is the statement."""
        first, second = self.promise(), None
        self.tasks.close("acme", first, "done")
        self.statements.withdraw("acme", self.noted["id"], "page")
        second = self.promise({**CREW, "text": "Send Ada the names."})
        self.statements.correct("acme", self.noted["id"], {"whose": "Ada"}, "page")
        before = self.table("tasks"), self.table("changes")
        for number in (first, second):
            for call in (lambda: self.tasks.mine("acme", number),
                         lambda: self.settles(number, outcome="open"),
                         lambda: self.settles(number, outcome="waiting", waits_for="Ada"),
                         lambda: self.settles(number, outcome="taken")):
                with self.subTest(number=number), \
                        self.assertRaises((TasksError, Refused)) as caught:
                    call()
                self.assertIn(caught.exception.code, ("closed", "not_allowed"))
        self.assertEqual((self.table("tasks"), self.table("changes")), before)

    def test_it_waits_for_somebody_until_they_write(self):
        """The time of a message is its identifier, and a promise has none that is one."""
        number = self.promise()
        with self.store.transaction() as db:
            self.tasks.wait(db, self.tasks._found("acme", number), "Cleo Sample", self.now, "page")
        self.asks(60, "This was written before.", OTHER_CHAT, "Cleo Sample")
        self.assertEqual(self.of(number, "state", "whom"),
                         {"state": "waiting", "whom": "Cleo Sample"})
        self.now += 120
        self.asks(self.now - T0 - 60, "Here are the names.", OTHER_CHAT, "Cleo Sample")
        self.assertEqual(self.of(number), YOURS)

    def test_one_that_an_agent_took_is_the_persons_after_a_day_without_any_reader(self):
        """A job can have meetings and no chat that is read."""
        number = self.promise()
        self.settles(number, outcome="taken")
        self.now += 24 * 3600 - 1
        self.store.looks.over("acme")
        self.assertEqual(self.of(number, "state"), {"state": "working"})
        self.now += 1
        self.store.looks.over("acme")
        self.assertEqual(self.of(number), YOURS)

    def test_a_card_that_ended_gives_it_back(self):
        number = self.promise()
        self.settles(number, outcome="taken")
        self.tasks.card("acme", number, "c1", "ended")
        self.assertEqual(self.of(number), YOURS)


class NoLookAndNoReply(Case):
    def test_no_reply_is_stored_to_it_and_no_chat_is_set(self):
        number = self.promise()
        before = self.table("tasks"), self.table("changes")
        for call in (lambda: self.tasks.draft("acme", number, "You have it."),
                     lambda: self.tasks.follow("acme", number, "all"),
                     lambda: drafts.ask(self.store, "acme", number, None, self.now, "page"),
                     lambda: self.settles(number, outcome="reply")):
            with self.subTest(call=call), self.assertRaises((TasksError, Refused)) as caught:
                call()
            self.assertEqual(caught.exception.code, "not_allowed")
            self.assertIn("promised", str(caught.exception))
        self.assertEqual((self.table("tasks"), self.table("changes")), before)
        self.assertEqual((self.table("drafts"), self.table("looks")), ([], []))

    def test_that_no_reply_is_needed_closes_none(self):
        """That is the word of an agent on a message. What the person owes stays, whoever has it."""
        number = self.promise()
        for outcome, more in ((None, {}), ("taken", {}), ("waiting", {"waits_for": "Ada Example"})):
            if outcome:
                self.settles(number, outcome=outcome, **more)
            before = self.of(number, "state", "whom")
            with self.subTest(**before), self.assertRaises(TasksError) as caught:
                self.tasks.close("acme", number, "no_reply")
            self.assertEqual((caught.exception.code, self.of(number, "state", "whom")),
                             ("not_allowed", before))

    def test_it_is_told_by_the_words_of_its_statement(self):
        """An agent says of a message what is asked in it. The person can correct what was noted,
        and an agent's words of before would stand in front of that."""
        number = self.promise()
        self.settles(number, to_do="Mail the roster.", what="a roster for Ada")
        self.assertEqual(self.of(number, "what", "to_do"),
                         {"what": "", "to_do": "Mail the roster."})

    def test_an_agent_that_asks_for_work_is_handed_out_none_for_it(self):
        self.looked_for()
        self.promise()
        self.now += 3600
        self.assertIsNone(self.looks())
        self.assertEqual(self.store.looks.standings("acme", self.now), {})

    def test_the_message_that_goes_with_it_is_looked_at_and_the_promise_is_not_in_the_look(self):
        """Else it would be said to have been looked at in vain once it is a line of its own."""
        self.looked_for()
        asked, number = self.asks(), self.promise()
        with self.store.transaction() as db:
            self.tasks.join(db, asked, [number], self.now)
        look = self.looks()
        self.assertEqual((self.look_at(look), self.of(number, "state")),
                         ([asked], {"state": "working"}))
        for _ in range(self.store.looks.numbers.tries):
            self.now += self.store.looks.numbers.try_seconds + 60
            self.looks()
        self.assertEqual(self.of(asked, "state"), {"state": "yours"})
        self.tasks.mine("acme", number)
        self.assertEqual({task: one["word"] for task, one in
                          self.store.looks.standings("acme", self.now).items()}, {asked: "tried"})


class BesideAMessage(Case):
    """A promise that is part of the task of a message goes where that goes, but for this: what is
    read and what an agent finds by itself takes it off no list."""

    def setUp(self):
        super().setUp()
        self.asked_for, self.number = self.asks(), self.promise()

    def test_done_and_no_reply_needed_close_both(self):
        for why in ("done", "dismissed"):
            with self.subTest(why=why):
                self.joined(self.asked_for, self.number)
                self.tasks.close("acme", self.asked_for, why)
                self.assertEqual([self.of(task) for task in (self.asked_for, self.number)],
                                 [{"state": "closed", "why": why}] * 2)
                self.tasks.mine("acme", self.asked_for)
                self.assertEqual(self.of(self.number, "state", "part_of"),
                                 {"state": "yours", "part_of": self.asked_for})

    def alone(self, state: str, why: str | None) -> None:
        """The message is where it is said to be, and the promise is a line of its own."""
        self.assertEqual(self.of(self.asked_for), {"state": state, "why": why})
        self.assertEqual(self.of(self.number, "state", "why", "part_of"),
                         {**YOURS, "part_of": None})

    def test_what_the_person_writes_in_the_chat_does_not_settle_it(self):
        """That can be the answer to the message, and is not the thing that was promised."""
        self.joined(self.asked_for, self.number, outcome="missing", to_do="", text="Which list?")
        self.answers()
        self.alone("aside", "own_words")

    def test_neither_does_an_answer_that_quotes_the_message(self):
        self.joined(self.asked_for, self.number, outcome="missing", to_do="", text="Which list?")
        self.answers(quote=f"Ada Example\n{ASKED}")
        self.alone("closed", "answered")

    def test_neither_does_the_reply_that_they_send(self):
        self.settles(self.asked_for, outcome="reply", same_as=self.number)
        self.assertEqual(self.of(self.number, "state", "part_of"),
                         {"state": "ready", "part_of": self.asked_for})
        self.now += 60
        self.answers(self.now - T0)
        self.alone("closed", "sent")

    def test_a_message_that_is_deleted_or_edited_leaves_it(self):
        for text, why in (("", "gone"), ("Can you send me both lists?", "replaced")):
            with self.subTest(why=why):
                asked = self.asks(61, chat=f"19:{why}@thread.v2")
                self.settles(asked, to_do="Send it.", same_as=self.number)
                gone = {"gone": True} if not text else {}
                self.wrote(message(61, text, "Ada Example", **gone), chat=f"19:{why}@thread.v2",
                           title="Ada Example")
                self.assertEqual(self.of(asked, "why"), {"why": why})
                self.assertEqual(self.of(self.number, "state", "part_of"),
                                 {"state": "yours", "part_of": None})

    def test_one_whose_reply_was_ready_is_the_persons_and_not_new(self):
        """What is new is handed out to an agent, by the time in the identifier of its message."""
        self.looked_for()
        self.settles(self.asked_for, outcome="reply", same_as=self.number)
        self.wrote(message(60, "", "Ada Example", gone=True), title="Ada Example")
        self.alone("closed", "gone")
        self.now += 60
        self.assertIsNone(self.looks())

    def test_a_look_that_finds_no_reply_needed_leaves_it(self):
        self.looked_for()
        asked = self.asks(self.now - T0, chat=OTHER_CHAT)
        with self.store.transaction() as db:
            self.tasks.join(db, asked, [self.number], self.now)
        self.now += 120
        look = self.looks()
        self.assertEqual(self.look_at(look), [asked])
        drafts.for_look(self.store, self.data, "acme", look, self.by)
        self.settles(asked, outcome="nothing", writer="look", look=look, text="Thanks alone.")
        self.assertEqual(self.of(asked), {"state": "aside", "why": "no_reply"})
        self.assertEqual(self.of(self.number, "state", "part_of"),
                         {"state": "yours", "part_of": None})

    def test_one_that_is_withdrawn_leaves_the_message(self):
        self.joined(self.asked_for, self.number)
        self.statements.withdraw("acme", self.noted["id"], "page")
        self.assertEqual((self.of(self.asked_for), self.of(self.number),
                          self.of(self.number, "part_of")), (YOURS, GONE, {"part_of": None}))

    def test_one_that_is_withdrawn_after_both_were_done_comes_back_with_nothing(self):
        """The message can be opened again, and what is part of it goes where it goes."""
        self.joined(self.asked_for, self.number)
        self.tasks.close("acme", self.asked_for, "done")
        self.statements.withdraw("acme", self.noted["id"], "page")
        self.tasks.mine("acme", self.asked_for)
        self.assertEqual((self.of(self.asked_for), self.of(self.number)),
                         (YOURS, {"state": "closed", "why": "done"}))

    def test_a_promise_never_leads_a_message(self):
        """The message has the chat."""
        self.settles(self.number, to_do="Send it.", same_as=self.asked_for)
        self.assertEqual((self.of(self.number, "part_of"), self.of(self.asked_for, "part_of")),
                         ({"part_of": self.asked_for}, {"part_of": None}))
        self.assertEqual(self.of(self.asked_for, "to_do"), {"to_do": "Send it."})

    def test_of_two_promises_the_one_that_stays_has_its_own_line_again(self):
        other = self.promise({**CREW, "text": "Send Ada the names."})
        self.settles(self.number, to_do="Send both.", same_as=other)
        self.assertEqual(self.of(other, "part_of"), {"part_of": self.number})
        first = self.line_of(self.tasks.task("acme", self.number)["message"])
        self.statements.withdraw("acme", first["message"], "page")
        self.assertEqual((self.of(self.number), self.of(other, "state", "part_of")),
                         (GONE, {"state": "yours", "part_of": None}))


class WhoIsTold(Case):
    def setUp(self):
        super().setUp()
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")

    def test_the_icon_counts_it_like_every_other_one_that_is_the_persons(self):
        self.looked_for()
        self.assertEqual(telling.for_the_icon(self.store, "acme", self.now)["front"], 0)
        self.promise()
        self.assertEqual(telling.for_the_icon(self.store, "acme", self.now),
                         {"front": 1, "say": []})

    def test_no_message_goes_out_about_it(self):
        """Also where an agent said something of it."""
        self.looked_for()
        number = self.promise()
        self.settles(number, to_do="Mail the roster to Ada.")
        self.now += 600
        self.assertIsNone(telling.due(self.store, "acme", self.now))

    def test_the_message_about_what_was_asked_says_that_it_was_promised(self):
        """The promise is no message in another chat, and nobody asks for it."""
        self.looked_for()
        asked, number = self.asks(), self.promise()
        self.settles(asked, outcome="reply", same_as=number)
        self.now += 1
        said = telling.due(self.store, "acme", self.now)["text"]
        self.assertTrue(said.startswith(f"acme, task {asked}. Ada Example asks"), said)
        self.assertIn("\n\nYou promised it in the meeting of 10:26 too.\n\n", said)
        self.assertNotIn("another chat", said)
        self.assertNotIn(CREW["text"], said)


class FromBefore(Case):
    """The records say from when on there are lines."""

    def older(self) -> None:
        """Have the records be as the JobOS before this one left them."""
        with self.store.transaction() as db:
            db.execute("DELETE FROM tasks WHERE source = 'memory'")
            db.execute("DELETE FROM meta WHERE key = ?", (promises.SINCE,))
            db.execute(tasks_before.SOUND)
            db.execute("UPDATE meta SET value = ? WHERE key = 'schema'", (str(self.step - 1),))
        self.store.close()

    def setUp(self):
        super().setUp()
        self.step = next(number for number, made in store_module._STEPS.items()
                         if any(promises.SINCE in one for one in made))
        self.now = time.time() - 3600

    def test_a_promise_from_before_this_version_is_not_on_the_list(self):
        """Whoever opens it after the update would find those of half a year. Whatever is done with
        one of them, it gets no line, and what is promised from then on has one."""
        self.promise()
        old = self.noted["id"]
        self.older()
        self.store = Store(self.data / "server.db", clock=self.clock)
        self.addCleanup(self.store.close)
        self.tasks, self.statements = self.store.tasks, self.store.statements
        self.now = time.time() + 1
        self.assertEqual(self.tasks.tasks("acme"), [])
        self.statements.correct("acme", old, {"text": "Send Ada the list."}, "page")
        self.statements.withdraw("acme", old, "page")
        self.statements.restore("acme", old, "page")
        self.statements.correct("acme", old, {"whose": "Ada"}, "page")
        self.statements.correct("acme", old, {"whose": "me"}, "page")
        self.assertEqual(self.tasks.tasks("acme"), [])
        [answer] = self.write(writer="chat", day="2026-03-14", statements=[
            {"kind": "action", "whose": "me", "text": "Send Ada the names."}])
        self.assertEqual([line["message"] for line in self.tasks.tasks("acme")],
                         [answer["written"]["id"]])

    def test_an_older_jobos_refuses_the_records(self):
        """It takes the identifier of every task for the time of a message."""
        self.store.close()
        with mock.patch.object(store_module, "SCHEMA", self.step - 1), \
                self.assertRaises(StoreError) as caught:
            Store(self.data / "server.db")
        self.assertEqual(caught.exception.code, "schema")

    def test_the_moment_is_kept_when_the_records_are_opened_again(self):
        self.older()
        path, kept = self.data / "server.db", []
        for _ in range(2):
            Store(path).close()
            with contextlib.closing(sqlite3.connect(path)) as raw:
                kept += raw.execute("SELECT value FROM meta WHERE key = ?", (promises.SINCE,))
        self.assertEqual(kept[0], kept[1])
        self.assertLess(abs(float(kept[0][0]) - time.time()), 60)


if __name__ == "__main__":
    unittest.main()
