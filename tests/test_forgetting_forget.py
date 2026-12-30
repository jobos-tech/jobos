"""The words of a reply go at the person's word, and by themselves 90 days after its task was closed
(`jobos.server.forgetting`)."""

import threading
import unittest
from unittest import mock

from jobos.server import changes, deletion, forgetting
from jobos.server.refused import Refused
from tests.forgetting_case import Case, heard
from tests.test_care_records_commands import CommandCase

DAY = 24 * 3600


class Forgets(Case):
    def setUp(self):
        super().setUp()
        self.asked, self.other = self.task(1), self.task(2)

    def forget(self, task: int | None, job: str = "acme") -> int:
        return forgetting.forget_words(self.store, job, task, self.now, "page")["replies"]

    def lines(self) -> list[tuple]:
        """What the record of changes has."""
        return [(row["way"], row["what"], row["job"], row["name"]) for row in self.rows("changes")]

    def quoted(self, task: int, text: str = "It did, all of them.") -> None:
        self.reply(task, {"kind": "chat", "message": "1", "quote": "counted twice over"}, text=text)


class AtHisWord(Forgets):
    def test_the_words_of_one_task_go_and_those_of_the_others_stay(self):
        self.quoted(self.asked, "First.")
        self.quoted(self.asked, "Second.")
        self.quoted(self.other, "Another.")
        self.says(self.asked, what="Whether the returns count", to_do="Ask Ada")
        self.now += 60
        self.assertEqual(self.forget(self.asked), 2)
        self.assertEqual((self.texts(self.asked), self.sources(self.asked), self.texts(self.other)),
                         (["", ""], [], ["Another."]))
        self.assertEqual({draft["gone_at"] for draft in self.drafts(self.asked)}, {self.now})
        task = self.of(self.asked)
        self.assertEqual([task[name] for name in ("state", "what", "to_do", "lost_at")],
                         ["yours", "", "", None])
        self.assertEqual(self.lines(), [("page", "drafts_forgotten", "acme", "2")])

    def test_nothing_of_it_is_left_in_the_files_of_the_records(self):
        self.quoted(self.asked, "All of the returns of March.")
        self.assertEqual(len(self.holding("All of the returns of March.", "counted twice over")), 2)
        self.forget(self.asked)
        self.assertEqual(self.holding("All of the returns of March.", "counted twice over"), [])

    def test_a_task_that_lost_a_reply_to_a_deletion_goes_on_saying_so(self):
        meeting = self.met()
        self.quoted(self.asked, "First.")
        self.reply(self.asked, heard(meeting, 701), text="Second.")
        self.gone(meeting, 701)
        lost, self.now = self.now, self.now + 60
        self.assertEqual(self.forget(self.asked), 1)
        self.assertEqual((self.texts(self.asked), self.of(self.asked)["lost_at"]), (["", ""], lost))

    def test_without_a_task_those_of_every_one_of_the_job_go(self):
        self.store.add_job("globex")
        elsewhere = self.task(job="globex")
        self.reply(elsewhere, job="globex")
        self.quoted(self.asked)
        self.reply(self.other)
        self.assertEqual(self.forget(None), 2)
        self.assertEqual([self.texts(task) for task in (self.asked, self.other, elsewhere)],
                         [[""], [""], ["It did, all of them."]])
        self.assertEqual(self.lines(), [("page", "drafts_forgotten", "acme", "2")])

    def words(self, task: int | None) -> tuple[int, list[int]]:
        """How many replies lost their words, and the tasks without one that lost what was said."""
        gone = forgetting.forget_words(self.store, "acme", task, self.now, "page")
        return gone["replies"], gone["tasks"]

    def test_what_was_said_of_a_task_goes_also_where_it_has_no_reply(self):
        """Whether it names what it rests on or not."""
        said = "Ask Ada for the day"
        self.rests(self.asked, 0, {"kind": "chat", "message": "1", "quote": "counted twice over"})
        for task in (self.asked, self.other):
            self.says(task, "yours", to_do=said, note="Nobody asks anything")
        before = self.of(self.asked)
        self.assertEqual(self.words(self.asked), (0, [self.asked]))
        self.assertEqual(self.of(self.asked), {**before, "to_do": "", "note": ""})
        self.assertEqual((self.sources(self.asked), self.of(self.other)["to_do"]), ([], said))
        self.assertEqual(self.words(None), (0, [self.other]))
        self.assertEqual(self.holding(said, "Nobody asks anything", "counted twice over"), [])
        self.assertEqual(self.lines(), [("page", "said_forgotten", "acme", "1")] * 2)
        self.assertEqual((self.words(None), self.words(self.asked), len(self.lines())),
                         ((0, []), (0, []), 2))

    def test_whoever_asks_for_the_replies_alone_is_told_their_number(self):
        """The request of the server has one number in its answer."""
        self.quoted(self.asked)
        self.says(self.other, "yours", to_do="Ask Ada")
        self.assertEqual((self.forget(None), self.of(self.other)["to_do"]), (1, ""))
        self.assertEqual(self.lines(), [("page", "drafts_forgotten", "acme", "1"),
                                        ("page", "said_forgotten", "acme", "1")])
        self.assertEqual([changes.WHAT[line["what"]].format(line["name"])
                          for line in self.rows("changes") if line["what"] in changes.WHAT][-1],
                         "forgot what was said of 1 tasks")

    def test_with_a_task_go_its_parts_and_with_a_part_the_reply_to_all_of_them(self):
        """A reply that one of the parts had before is that of another task."""
        self.quoted(self.other, "An earlier one.")
        self.quoted(self.asked, "For both.")
        self.says(self.other, "ready", part_of=self.asked, what="Whether May counts")
        self.assertEqual(self.words(self.asked), (1, [self.other]))
        self.assertEqual((self.texts(self.asked), self.texts(self.other),
                          self.of(self.other)["what"]), ([""], ["An earlier one."], ""))

    def test_whom_the_person_waits_for_is_nothing_that_goes(self):
        self.says(self.asked, "waiting", whom="Ada Example")
        before = self.of(self.asked)
        self.assertEqual((self.words(self.asked), self.words(None)), ((0, []), (0, [])))
        self.assertEqual((self.of(self.asked), self.lines()), (before, []))
        self.says(self.asked, "closed", why="done")
        self.says(self.other, "yours", to_do="Ask Ada")
        before = self.of(self.asked)
        self.assertEqual((self.words(self.asked), self.words(None)), ((0, []), (0, [self.other])))
        self.assertEqual(self.of(self.asked), before)

    def test_what_was_said_of_the_tasks_of_another_job_stays(self):
        self.store.add_job("globex")
        elsewhere = self.task(job="globex")
        self.says(elsewhere, "yours", to_do="Ask Ada")
        self.assertEqual((self.words(None), self.of(elsewhere)["to_do"]), ((0, []), "Ask Ada"))

    def test_what_is_gone_is_not_counted_again(self):
        self.quoted(self.asked)
        self.assertEqual([self.forget(self.asked), self.forget(self.asked)], [1, 0])
        self.assertEqual(len(self.lines()), 1)

    def test_a_task_that_answers_several_is_forgotten_with_each_of_them(self):
        self.quoted(self.asked, "For both.")
        self.says(self.other, "ready", part_of=self.asked, what="Whether May counts")
        self.assertEqual(self.forget(self.other), 1)
        self.assertEqual((self.texts(self.asked), self.of(self.other)["what"]), ([""], ""))

    def test_a_task_that_the_job_has_not_is_refused(self):
        self.store.add_job("globex")
        elsewhere = self.task(job="globex")
        self.reply(elsewhere, job="globex")
        for task in (elsewhere, 1000):
            with self.subTest(task=task), self.assertRaises(Refused) as refused:
                self.forget(task)
            self.assertEqual((refused.exception.status, refused.exception.code,
                              str(refused.exception)),
                             (404, "no_task", f"the job acme has no task {task}"))
        self.assertEqual(self.texts(elsewhere), ["It did, all of them."])


class ByAge(Forgets):
    def closed(self, task: int, days: float, **more) -> None:
        """Have a task be closed since so many days."""
        self.says(task, "closed", why="done", **more)
        with self.store.transaction() as db:
            db.execute("UPDATE tasks SET closed_at = ? WHERE id = ?", (self.now - days * DAY, task))

    def age(self) -> int:
        return forgetting.age(self.store, self.now)

    def test_ninety_days_after_its_task_was_closed_the_words_of_a_reply_go(self):
        self.assertEqual(forgetting.KEEP_DAYS, 90)
        for task in (self.asked, self.other):
            self.quoted(task, f"The reply to {task}.")
        self.closed(self.asked, 90, what="Whether the returns count", whom="Ada Example")
        self.closed(self.other, 89.99)
        before = self.of(self.asked)
        self.assertEqual(self.age(), 1)
        self.assertEqual((self.texts(self.asked), self.sources(self.asked), self.texts(self.other)),
                         ([""], [], [f"The reply to {self.other}."]))
        self.assertEqual(self.of(self.asked), {**before, "what": "", "whom": ""})
        self.assertEqual(self.holding(f"The reply to {self.asked}.", "Whether the returns count"),
                         [])
        self.assertEqual(self.lines(), [])

    def test_a_task_that_is_open_keeps_them_however_old_it_is(self):
        self.quoted(self.asked)
        self.now += 1000 * DAY
        self.assertEqual(self.age(), 0)
        self.assertEqual(self.texts(self.asked), ["It did, all of them."])

    def test_a_part_that_was_closed_takes_nothing_from_the_open_task_that_leads_it(self):
        self.quoted(self.asked)
        self.says(self.other, "ready", part_of=self.asked, what="Whether May counts")
        self.closed(self.other, 91)
        self.assertEqual(self.age(), 0)
        self.assertEqual((self.texts(self.asked), self.of(self.asked)["state"],
                          self.of(self.other)["what"]), (["It did, all of them."], "ready", ""))

    def test_what_was_said_of_a_task_goes_also_where_it_had_no_reply(self):
        self.closed(self.asked, 91, missing="The day", note="Two sources")
        self.rests(self.asked, 0, {"kind": "chat", "message": "1", "quote": "counted twice over"})
        self.closed(self.other, 91, note="Two sources")
        self.assertEqual(self.age(), 0)
        self.assertEqual([self.of(task)["note"] for task in (self.asked, self.other)], ["", ""])
        self.assertEqual((self.of(self.asked)["missing"], self.rows("draft_sources")), ("", []))

    def test_what_names_nothing_goes_by_age_whichever_of_the_four_it_is(self):
        said = {"what": "Whether May counts", "missing": "The day", "to_do": "Ask Ada",
                "note": "Nobody asks anything"}
        old = {name: self.task(number) for number, name in enumerate(said, 3)}
        for name, task in old.items():
            self.closed(task, 90, **{name: said[name]})
        self.closed(self.asked, 89.99, **said)
        self.says(self.other, "yours", **said)
        self.assertEqual(self.age(), 0)
        self.assertEqual([self.of(task)[name] for name, task in old.items()], [""] * 4)
        for task in (self.asked, self.other):
            self.assertEqual({name: self.of(task)[name] for name in said}, said)

    def test_it_reaches_every_job(self):
        self.store.add_job("globex")
        elsewhere = self.task(job="globex")
        self.reply(elsewhere, job="globex")
        self.closed(elsewhere, 91)
        self.quoted(self.asked)
        self.closed(self.asked, 91)
        self.assertEqual(self.age(), 2)

    def test_where_nothing_is_old_nothing_is_written(self):
        """This is asked once an hour, for years."""
        self.quoted(self.asked)
        self.closed(self.asked, 91)
        self.age()
        with mock.patch.object(forgetting, "take_out") as taken, \
                mock.patch.object(self.store, "settle") as settled:
            self.assertEqual(self.age(), 0)
        self.assertEqual((taken.call_count, settled.call_count), (0, 0))

    def test_a_reply_that_was_sent_keeps_how_and_when(self):
        self.quoted(self.asked)
        with self.store.transaction() as db:
            db.execute("UPDATE drafts SET state = 'sent', how = 'changed', share = 0.8, "
                       "sent_message = '1798000000009', sent_in = 'c'")
        self.closed(self.asked, 91)
        [before] = self.drafts(self.asked)
        self.age()
        self.assertEqual(self.drafts(self.asked), [{**before, "text": "", "gone_at": self.now}])


class InTheHourlyThread(Forgets):
    def runs(self, times: int) -> list:
        """Let the thread of the deletions run until it has asked so many times. What it asked."""
        stop, asked = threading.Event(), []

        def age(store, now):
            asked.append((store, now))
            if len(asked) == times:
                stop.set()
            if len(asked) == 1:
                raise OSError("the first one fails")

        with mock.patch.object(forgetting, "age", age), \
                self.assertLogs("jobos.server", "ERROR") as logged:
            self.deletions.run(stop, every=0.01)
        self.assertEqual(len(logged.records), 1)
        self.assertIn("the words of the old replies", logged.output[0])
        return asked

    def test_it_asks_as_it_starts_and_again_each_time_also_after_a_failure(self):
        """A server that never runs for an hour would otherwise keep them for good."""
        self.assertEqual(self.runs(1), [(self.store, self.now)])
        self.assertEqual(self.runs(3), [(self.store, self.now)] * 3)

    def test_where_none_is_old_enough_the_log_says_nothing(self):
        self.quoted(self.asked)
        stop = threading.Event()
        stop.set()
        with self.assertNoLogs("jobos.server"):
            self.deletions.run(stop)

    def test_the_words_go_there(self):
        self.quoted(self.asked)
        self.says(self.asked, "closed", why="done")
        self.now += 91 * DAY
        stop = threading.Event()
        stop.set()
        with self.assertLogs("jobos.server", "INFO") as logged:
            deletion.start(self.deletions, stop).join(10)
        self.assertEqual(self.texts(self.asked), [""])
        self.assertEqual(logged.output, ["INFO:jobos.server:the words of 1 replies went, 90 days "
                                         "after their tasks were closed"])


class TheCommand(CommandCase, Forgets):
    def test_it_says_how_many_it_forgot(self):
        for task in (self.asked, self.other):
            self.quoted(task)
        self.assertEqual(self.command("drafts", "acme", "--forget", str(self.asked)),
                         (0, "Forgot the words of 1 reply. Its numbers stay.\n", ""))
        self.quoted(self.asked)
        self.assertEqual(self.command("drafts", "acme", "--forget", "all"),
                         (0, "Forgot the words of 2 replies. Their numbers stay.\n", ""))
        self.assertEqual([line[0] for line in self.lines()], ["command"] * 2)

    def test_it_says_of_how_many_tasks_it_forgot_what_was_said(self):
        third = self.task(3)
        for task in (self.asked, self.other, third):
            self.says(task, "yours", to_do="Ask Ada")
        self.assertEqual(self.command("drafts", "acme", "--forget", str(third)),
                         (0, "Forgot what was said of 1 task. The task stays.\n", ""))
        self.assertEqual(self.command("drafts", "acme", "--forget", "all"),
                         (0, "Forgot what was said of 2 tasks. The tasks stay.\n", ""))
        self.quoted(self.asked)
        self.says(self.other, "yours", to_do="Ask Ada")
        self.assertEqual(self.command("drafts", "acme", "--forget", "all"),
                         (0, "Forgot the words of 1 reply. Its numbers stay.\n"
                             "Forgot what was said of 1 task. The task stays.\n", ""))

    def test_the_help_says_all_that_goes(self):
        out = " ".join(self.command("drafts", "--help")[1].split())
        for said in ("also of one that you have not sent yet", "and what was said of the task, or "
                     "of all tasks", "also a note that you gave one yourself"):
            self.assertIn(said, out)

    def test_where_there_is_none_it_says_so(self):
        for which in (str(self.asked), "all"):
            self.assertEqual(self.command("drafts", "acme", "--forget", which),
                             (0, "There is no reply whose words are left, and nothing that was "
                                 "said of a task.\n", ""))

    def test_what_is_no_task_is_refused(self):
        for which in ("some", "-1", "1.5", ""):
            with self.subTest(which=which):
                self.assertEqual(self.command("drafts", "acme", f"--forget={which}"), (
                    1, "", "jobos: --forget takes the number of a task, or all\n"))
        self.assertEqual(self.command("drafts", "acme", "--forget", "1000"),
                         (1, "", "jobos: the job acme has no task 1000\n"))
        self.assertEqual(self.command("drafts", "acme")[0], 2)

    def test_words_that_can_still_be_read_are_said_to_be(self):
        for says in (self.quoted, lambda task: self.says(task, "yours", to_do="Ask Ada")):
            says(self.asked)
            with mock.patch("jobos.server.store.Store.unsettled", return_value=True):
                _, out, _ = self.command("drafts", "acme", "--forget", "all")
            self.assertIn("The words can still be read in the files of the records", out)

    def test_the_plan_of_a_deletion_names_it_for_those_that_name_nothing(self):
        meeting = self.met()
        self.reply(self.asked)
        self.reply(self.other, heard(meeting, 970))
        first = meeting["start"] + 700
        _, out, _ = self.deletes(*self.stretch(first, first + 1), "--yes")
        self.assertIn("1 reply names nothing that it rests on, and stays. `jobos server drafts "
                      "acme --forget all` takes the words of all replies and what was said of all "
                      "tasks.\n", out)


if __name__ == "__main__":
    unittest.main()
