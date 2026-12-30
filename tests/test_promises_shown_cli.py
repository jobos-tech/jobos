"""What `jobos server tasks` and `task` say of something that the person promised
(`jobos.server.promises`), and that they say of everything else what they said before."""

import json
import unittest

from tests import documents
from tests.promises_case import CREW, noted
from tests.test_server_tasks_cli import QUOTED, when
from tests.test_tasks_reply_cli import Replied

BEGAN = 1773482580
"""2026-03-14 10:03 UTC."""


class Promised(Replied):
    def promise(self, **more) -> int:
        """An agent notes what the person promised in a meeting. The number of the line."""
        number = noted(self.store, self.laptop, BEGAN + 2305, began=BEGAN, **more)
        self.statement = self.kept.task("acme", number)["message"]
        return number

    def its(self, does: str) -> str:
        return f"`jobos server statement {does} acme {self.statement}"

    def said(self, task: int) -> list[str]:
        return self.printed("task", "acme", str(task)).splitlines()


class OnTheList(Promised):
    def line(self, task: int, *words: str) -> str:
        """The line of a task in the list, with one blank between two words."""
        [line] = [line for line in self.printed("tasks", "acme", *words).splitlines()
                  if line.split()[:1] == [str(task)]]
        return " ".join(line.split())

    def test_a_promise_stands_among_the_persons_own_and_says_where_it_was_made(self):
        number = self.promise()
        self.assertEqual(self.heads(), [["Yours", number]])
        self.assertEqual(self.line(number), f"{number} yours you promised it meeting of "
                                            f"{when(BEGAN)} {CREW['text']} not checked by you")
        self.store.statements.accept("acme", [self.statement], "command")
        self.assertTrue(self.line(number).endswith(CREW["text"]))
        self.settle(number, outcome="to_do", to_do="Mail the roster.")
        self.assertTrue(self.line(number).endswith(f"{CREW['text']} to do"))
        self.settle(number, outcome="waiting", waits_for="Cleo Sample")
        self.assertIn("waiting Cleo Sample meeting of", self.line(number))

    def test_each_source_is_named(self):
        """A meeting that was deleted by the moment of the words, and a document that was removed as
        one that is gone."""
        note, _ = self.store.notes.write("acme", {"kind": "document", "title": "Call  with  Ada",
                                                  "text": "I send it."})
        lines = [self.promise(), noted(self.store, self.laptop, BEGAN + 9000),
                 noted(self.store, self.laptop, 1.0, source="document", client=None, side=None,
                       note=note["id"]),
                 noted(self.store, self.laptop, 1.0, source="document", client=None, side=None,
                       note="n_gone"),
                 noted(self.store, self.laptop, 1.0, source="day", client=None, side=None,
                       day="2026-03-13", quote=None)]
        self.assertEqual([self.line(number).partition("it ")[2].partition(" Send")[0]
                          for number in lines],
                         [f"meeting of {when(BEGAN)}", f"meeting of {when(BEGAN + 9000)}",
                          "document Call with Ada", "document that is gone",
                          "noted for 2026-03-13"])

    def test_a_message_that_it_belongs_to_says_so(self):
        asked, number = self.filed(), self.promise()
        self.settle(asked, outcome="to_do", to_do="Send it.", same_as=number)
        self.assertEqual(self.heads(), [["Yours", asked]])
        self.assertTrue(self.line(asked).endswith("to do, you promised it too"))
        self.settle(asked, text="You have it by Friday.")
        self.assertTrue(self.line(asked).endswith("a reply is ready, you promised it too"))

    def test_a_closed_one_says_why(self):
        number = self.promise()
        self.store.statements.withdraw("acme", self.statement, "command")
        self.assertTrue(self.line(number, "--state", "closed").endswith(
            "it is no promise of yours any more"))
        self.store.statements.remove("acme", self.statement)
        self.assertEqual(self.line(number, "--state", "closed"),
                         f"{number} closed you promised it (no words) "
                         "it is no promise of yours any more")


class Opened(Promised):
    def test_it_has_the_words_where_they_were_said_and_the_ways_off_the_list(self):
        number = self.promise()
        self.assertEqual(self.said(number), [
            f"{number:>4}  yours    you promised it  {CREW['text']}", "",
            f"You promised it, meeting of {when(BEGAN)}:", f"{QUOTED}{CREW['text']}",
            "    in the words:", f"{QUOTED}{CREW['quote']}",
            f"Noted by your agent, not checked by you. {self.its('accept')}` accepts it.",
            f"`jobos server task acme {number} --done` takes it off the list. The memory keeps it.",
            f"{self.its('correct')} --whose NAME` says whose it is, where it is not yours."])

    def test_nothing_is_said_of_a_reply_where_an_agent_looks_at_the_chats(self):
        """Nobody looks at a promise, and nobody can ask for that."""
        number = self.promise()
        self.store.looks.next("acme", False, self.clock.now)
        self.assertNotIn("reply", self.printed("task", "acme", str(number)))
        self.assertIn("something that the person promised",
                      self.refused("task", "acme", str(number), "--draft"))

    def test_what_is_to_be_done_stands_under_it(self):
        number = self.promise(quote=None)
        self.store.statements.accept("acme", [self.statement], "command")
        self.settle(number, outcome="to_do", to_do="Mail the roster to Ada.")
        said = self.said(number)
        self.assertEqual((said[2:5], said[-2:]), (
            [f"You promised it, meeting of {when(BEGAN)}:", f"{QUOTED}{CREW['text']}",
             f"`jobos server task acme {number} --done` takes it off the list. The memory keeps "
             "it."], ["", "To do: Mail the roster to Ada."]))

    def test_done_takes_it_off_and_it_can_be_opened_again(self):
        number = self.promise()
        self.assertEqual(self.printed("task", "acme", str(number), "--done"),
                         f"Task {number} is done.\n")
        said = self.said(number)
        self.assertEqual(said[1], f"It is closed: it is done. `jobos server task acme {number} "
                                  "--mine` opens it again.")
        self.assertFalse([line for line in said if "--done" in line])

    def test_one_that_is_no_promise_any_more_says_where_that_is_written(self):
        """It is opened by the statement alone."""
        number = self.promise()
        self.printed("statement", "correct", "acme", self.statement, "--whose", "Ada")
        said = self.said(number)
        self.assertEqual((said[1], said[3], said[-1]), (
            "It is closed: it is no promise of yours any more.",
            f"It was noted as a promise of yours, meeting of {when(BEGAN)}:",
            f"{self.its('show')}` says what has become of it."))
        self.assertIn("no promise of the person any more",
                      self.refused("task", "acme", str(number), "--mine"))
        self.store.statements.remove("acme", self.statement)
        self.assertEqual(self.said(number)[-1], "The statement is no longer in the memory.")

    def test_one_that_is_part_of_a_message_stands_there_with_its_words(self):
        asked, number = self.filed(), self.promise()
        self.settle(asked, outcome="to_do", to_do="Send it.", same_as=number)
        said = self.said(asked)
        at = said.index("Also part of this task:")
        self.assertEqual(said[at + 1:at + 3], [
            f"{number:>4}  yours    you promised it  {CREW['text']}",
            "`jobos server task acme ID --mine` makes one of them a task of its own."])
        self.assertIn(f"This is part of task {asked} and goes where that one goes. "
                      f"`jobos server task acme {number} --mine` makes it a task of its own.",
                      self.said(number))


class TheSame(Promised):
    def test_two_are_joined_and_parted_with_two_options(self):
        asked, number = self.filed(), self.promise()
        for one, other in ((number, asked), (asked, number)):
            with self.subTest(named=one):
                self.assertEqual(self.printed("task", "acme", str(one), "--same", str(other)),
                                 f"Tasks {one} and {other} are one line now, that of task {asked}.\n")
                self.assertEqual(self.heads(), [["New", asked]])
                self.assertEqual(self.printed("task", "acme", str(one), "--not-same"),
                                 f"Task {one} is one line with no other task.\n")
                self.assertEqual(sorted(line[-1] for line in self.heads()), [asked, number])
        self.assertEqual(self.changed(), [f"command  parted the task {number} from another one",
                                          f"command  joined the tasks {asked} and {number}"] * 2)

    def test_with_json_the_task_that_leads_is_printed(self):
        asked, number = self.filed(), self.promise()
        self.assertEqual(json.loads(self.printed("task", "acme", str(number), "--same", str(asked),
                                                 "--json"))["id"], asked)

    def test_what_cannot_be_joined_is_refused_with_a_sentence(self):
        number = self.promise()
        for words, said in ((("--same", str(number)), "not as itself"),
                            (("--same", "99"), "no task of that number")):
            with self.subTest(words=words):
                self.assertIn(said, self.refused("task", "acme", str(number), *words))


class Guide(Promised):
    def setUp(self):
        super().setUp()
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")

    def test_the_example_of_the_guide_is_what_the_command_prints(self):
        """With the number that such a task can have there."""
        self.promise()
        heading, line, blank, last = self.printed("tasks", "acme").splitlines()
        self.assertEqual((heading, blank, last), ("Yours", "", "Times are acme's clock, UTC."))
        self.assertIn(f"\n```\n{heading}\n{line.replace('   1  ', '  14  ', 1)}\n```\n",
                      documents.read("docs/tasks.md"))

    def test_the_sentence_of_the_guide_is_the_one_under_the_list(self):
        self.assertIn(f"\n```\n{NoneOnTheList.SAYS}\n```\n", documents.read("docs/tasks.md"))


class NoneOnTheList(Promised):
    SAYS = ("Promises in meetings are not on this list. `jobos server job set acme --read-meetings on` "
            "has the daily pass find them.")

    def setUp(self):
        super().setUp()
        self.reads(False)

    def reads(self, on: bool) -> None:
        self.store.job_settings.change("acme", {"read_meetings": on}, "command")

    def last(self, *words: str) -> list[str]:
        """The last two lines of a list."""
        return self.printed("tasks", "acme", *words).splitlines()[-2:]

    def test_the_list_says_so_once_where_no_agent_looks_for_them(self):
        self.assertEqual(self.last(), ["", self.SAYS])
        self.filed()
        self.assertEqual(self.last(), ["", self.SAYS])
        self.assertEqual(self.printed("tasks", "acme").count("Promises"), 1)
        self.reads(True)
        self.assertNotIn(self.SAYS, self.last())

    def test_it_says_nothing_of_that_where_there_is_one_or_another_list_is_asked_for(self):
        asked = self.filed()
        for words in (("--state", "new"), ("--state", "closed"), ("--state", "aside"), ("--json",)):
            with self.subTest(words=words):
                self.assertNotIn("Promises", self.printed("tasks", "acme", *words))
        number = self.promise()
        self.assertNotIn(self.SAYS, self.last())
        self.kept.same("acme", asked, number)
        self.assertNotIn(self.SAYS, self.last())


if __name__ == "__main__":
    unittest.main()
