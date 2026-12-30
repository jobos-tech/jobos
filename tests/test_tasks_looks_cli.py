"""What `jobos server tasks` and `task` say where an agent looks at the chats by itself: why a task
has no reply yet, how many looks of the day are used, and how the person asks for a reply or sends
one back. To somebody whose agent has never asked for such work they say nothing of all this. Every
message, name and reply here is made up."""

import json
import unittest
from unittest import mock

from jobos.server.looks import SENTENCES, Looks
from tests import documents
from tests.test_page_tasks_looks import MANY, TRIED, standings
from tests.test_server_tasks import OTHER_CHAT, SINCE, read, said
from tests.test_server_tasks_cli import QUOTED, SHOWS, when
from tests.test_tasks_reply_cli import NOTHING, Replied
from tests.test_tasks_shown_cli import MOVES

BEN = "19:ben@thread.v2"
OLD = "Older than three days, or from before your agent drafted replies."


class Looked(Replied):
    """The person is at a computer that records."""

    def setUp(self):
        super().setUp()
        for name, function in (("_there", lambda self, job, now: now), ("standings", standings)):
            instead = mock.patch.object(Looks, name, function)
            instead.start()
            self.addCleanup(instead.stop)

    def asks(self):
        """An agent asks for work, and no look is handed out to it."""
        with self.store.transaction() as db:
            self.store.looks._note(db, "acme", False, self.clock.now)

    def stopped(self, since):
        return (f"No agent asks for work since {when(since)}. Replies are drafted while they are "
                "on and Hermes's gateway runs.")

    def below(self):
        """What the command says under the list."""
        return self.printed("tasks", "acme").split("\n\n")[-1].splitlines()


class Says(Looked):
    def test_somebody_whose_agent_never_asked_reads_nothing_of_it(self):
        task, ready = self.filed(), self.filed(6, chat=BEN, title="Ben Sample")
        self.settle(ready, text="It moves soon.")
        self.assertEqual(self.printed("tasks", "acme"), (
            f"Yours\n   {ready}  ready  Ben Sample  Ben Sample   {MOVES}  a reply is ready\n"
            f"New\n   {task}  new    Ben Sample  Ada Example  {MOVES}\n{SHOWS}"))
        self.assertEqual(self.shown(task), ["It has no draft yet."])
        self.assertEqual(self.shown(ready), [self.written(), f"{QUOTED}It moves soon.", NOTHING])
        found = json.loads(self.printed("tasks", "acme", "--json"))
        found.append(json.loads(self.printed("task", "acme", str(task), "--json")))
        self.assertEqual([one["standing"] for one in found], [None] * 3)
        code, out, _ = self.run_command("task", "--help")
        self.assertEqual((code, "--wrong" in out), (0, True))
        self.assertNotRegex(out, "--draft|--back|look")

    def test_a_task_without_a_reply_says_why_in_the_list_and_by_itself(self):
        task = self.filed()
        self.asks()
        self.clock.now += 1
        late = self.filed(int((self.clock.now + 60) * 1000) - SINCE, chat=BEN, title="Ben Sample")
        writing = "Somebody may still be writing."
        self.assertEqual(self.printed("tasks", "acme"), (
            f"New\n   {late}  new  Ben Sample  Ben Sample   {MOVES}  {writing}\n"
            f"   {task}  new  Ben Sample  Ada Example  {MOVES}  {OLD}\n\n"
            "0 of the 20 looks of today are used.\n"))
        for one, sentence in ((task, OLD), (late, writing)):
            self.assertEqual(self.shown(one), [
                "It has no draft yet.", sentence,
                f"`jobos server task acme {one} --draft` asks for a reply."])
        listed = json.loads(self.printed("tasks", "acme", "--json"))
        self.assertEqual([one["standing"]["word"] for one in listed], ["writing", "old"])
        self.assertEqual(json.loads(self.printed("task", "acme", str(late), "--json"))["standing"],
                         {"word": "writing", "sentence": writing, "asked": False})

    def test_that_no_agent_asks_any_more_stands_once_under_the_list(self):
        """And at a task that is shown by itself."""
        task = self.filed()
        self.asks()
        since = self.clock.now
        self.put(task, "yours", missing="Which one?")
        new = self.filed(6, chat=BEN, title="Ben Sample")
        self.clock.now += 130
        self.assertEqual(self.below(), [self.stopped(since)])
        self.assertNotIn("No agent", self.printed("tasks", "acme").partition("\n\n")[0])
        self.assertEqual(self.shown(task), [
            "Something is missing: Which one?",
            f"`jobos server task acme {task} --draft` asks for a reply."])
        self.assertEqual(self.shown(new)[1:2], [OLD])

    def test_the_looks_of_the_day_are_counted_in_the_words_of_the_page(self):
        self.asks()
        today = Looks.today
        for (used, most), sentence in MANY:
            with self.subTest(used=used, most=most), mock.patch.object(
                    Looks, "today", lambda *asked: {**today(*asked), "used": used, "most": most}):
                self.assertEqual(self.printed("tasks", "acme"),
                                 f"No task of acme is open.\n\n{sentence}\n")
        self.assertEqual(self.printed("tasks", "acme", "--state", "closed"),
                         "No task of acme is closed.\n")

    def test_the_message_that_could_not_be_sent_is_named(self):
        self.asks()
        end = " could not be sent. The command hermes send --list shows the places."
        for unsent, said in (([12], "The message about task 12"),
                             ([3, 12, 14], "The messages about the tasks 3, 12 and 14")):
            with self.subTest(unsent=unsent), mock.patch.object(
                    Looks, "not_sent", lambda self, job: unsent):
                self.assertEqual(self.below()[1:], [said + end])


class Asks(Looked):
    def test_a_reply_that_is_asked_for_is_with_the_agent(self):
        task = self.filed()
        self.asks()
        self.assertEqual(self.printed("task", "acme", str(task), "--draft"),
                         f"Task {task} is with your agent.\n")
        self.assertEqual(self.kept.task("acme", task)["state"], "working")
        self.assertEqual(self.shown(task), [
            "It has no draft yet.", "It is looked at next, as you asked."])
        self.store.looks.next("acme", False, self.clock.now)
        self.assertEqual(self.shown(task), ["It has no draft yet.", "It is with your agent."])
        self.assertEqual(self.changed()[0], f"command  asked for a reply to the task {task}")

    def test_a_reply_goes_back_with_a_word(self):
        """What the person said stands at that draft from then on, on one line."""
        task = self.filed()
        self.settle(task, text="It moves soon, and that is all that I know.")
        self.asks()
        self.assertEqual(self.shown(task)[-1], (
            f"`jobos server task acme {task} --back \"shorter\"` sends it back, with a word on "
            "what should be different."))
        written, self.clock.now = self.clock.now, self.clock.now + 1
        self.assertEqual(self.printed("task", "acme", str(task), "--back", "shorter,\nplease"),
                         f"Task {task} is with your agent again.\n")
        self.assertEqual(self.shown(task), [
            "Drafts:", f"  {when(written)}  you sent it back {when(self.clock.now)}: "
                       '"shorter, please"',
            f"{QUOTED}It moves soon, and that is all that I know.", "",
            "It is looked at next, as you asked."])

    def test_where_no_agent_asks_what_was_asked_for_is_kept(self):
        """The reply stays as it is, with what the person said of it."""
        task, ready = self.filed(), self.filed(6, chat=BEN, title="Ben Sample")
        self.settle(ready, text="It moves soon.")
        written = self.written()
        never = ("No agent asks for work. Replies are drafted while they are on and Hermes's "
                 "gateway runs.")
        self.assertEqual(self.printed("task", "acme", str(task), "--draft"),
                         f"{never} Task {task} is looked at first once one does.\n")
        self.asks()
        since, self.clock.now = self.clock.now, self.clock.now + 130
        self.assertEqual(self.printed("task", "acme", str(ready), "--back", "shorter"), (
            f"{self.stopped(since)} Task {ready} is looked at first once one does.\n"))
        self.assertEqual(self.shown(ready)[:4], [
            written, f"{QUOTED}It moves soon.", NOTHING,
            f'You sent it back: "shorter". {self.stopped(since)}'])
        self.assertEqual(self.shown(task), [
            "It has no draft yet.", f"You asked for a reply. {self.stopped(since)}"])
        line = f"{MOVES}  You asked for a reply."
        self.assertIn(line, self.printed("tasks", "acme").partition("\n\n")[0])

    def test_a_reply_says_that_the_agent_stored_no_other_one(self):
        """The person wanted another one, with a word and without. This one awaits them again."""
        back, asked = self.filed(), self.filed(6, chat=BEN, title="Ben Sample")
        for task in (back, asked):
            self.settle(task, text="It moves soon.")
        self.asks()
        with self.store.transaction() as db:
            db.execute("UPDATE drafts SET back = 'shorter', back_at = 1 WHERE task = ?", (back,))
        nothing = "Your agent looked twice and stored nothing."
        with mock.patch.object(Looks, "standings",
                               lambda *_: dict.fromkeys((back, asked), TRIED)):
            self.assertIn(f'You sent it back: "shorter". {nothing}', self.shown(back))
            self.assertIn(f"You asked for another reply. {nothing}", self.shown(asked))
            self.assertEqual(self.printed("tasks", "acme").count("a reply is ready"), 2)

    def test_what_cannot_be_asked_for_is_said_in_one_line(self):
        task, closed = self.filed(), self.filed(6, chat=BEN, title="Ben Sample")
        self.kept.close("acme", closed, "done")
        self.asks()
        for words, said in (
                ((task, "--back", " "), "--back takes a word on what should be different"),
                ((task, "--back", "shorter"), f"Task {task} has no reply that could be sent back."),
                ((closed, "--draft"), f"Task {closed} is off the list. Open it again, and then ask "
                                      "for a reply.")):
            with self.subTest(words=words):
                code, out, err = self.run_command("task", "acme", *map(str, words))
                self.assertEqual((code, out, err.count("\n")), (1, "", 1))
                self.assertIn(said, err)
        self.assertEqual(self.kept.task("acme", task)["state"], "new")

    def test_neither_is_offered_where_it_would_change_nothing(self):
        """Not while an agent is at it, while the person waits for somebody, at a message that goes
        with another one, or at a task that is off the list."""
        task = self.filed()
        second = self.filed(6, author="Ada Example")
        self.asks()
        self.settle(task, second, text="It moves soon.")
        self.assertNotIn("--", "".join(self.shown(second)[1:]))
        for state in ("working", "waiting", "closed"):
            self.put(task, state)
            with self.subTest(state=state):
                self.assertNotIn("asks for a reply", self.printed("task", "acme", str(task)))
                self.assertNotIn("--back", self.printed("task", "acme", str(task)))


class Guide(Looked):
    def test_the_example_of_the_guide_is_what_the_command_prints(self):
        """And the guide has each sentence with which the list says why there is no reply."""
        self.asks()
        self.clock.now += 200
        self.deliver(read(said(6, "User, who opens the hall tomorrow?"), chat=OTHER_CHAT,
                          title="Budget round", kind="group"), names=("User Name", "User"))
        self.asks()
        today, guide = Looks.today, documents.read("docs/tasks.md")
        with mock.patch.object(Looks, "today", lambda *asked: {**today(*asked), "used": 3}), \
                mock.patch.object(Looks, "standings", lambda self, *_: {
                    1: {"word": "writing", "sentence": SENTENCES["writing"], "asked": False}}):
            printed = self.printed("tasks", "acme")
        self.assertIn("\n```\n" + printed + "```\n", guide)
        whole = " ".join(guide.split())
        for word, sentence in SENTENCES.items():
            with self.subTest(word=word):
                self.assertIn(sentence.partition("{since}")[0].format(most=20), whole)


if __name__ == "__main__":
    unittest.main()
