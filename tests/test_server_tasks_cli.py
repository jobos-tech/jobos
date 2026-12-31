"""`jobos server tasks`, `task`, `dismiss` and `reader`: what the commands print of the
records of tasks, what they change there, and what they refuse."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from jobos import cli, paths
from jobos.server import run, tasks_cli
from jobos.server import store as store_module
from jobos.server.store import Store
from tests.test_server_tasks import (CHAT, OTHER_CHAT, SINCE, Clock, delivery, listed, own, read,
                                     said)

QUOTED = " " * 8
"""What stands before every line that the commands quote of a message or of a draft."""

SHOWS = "\n`jobos server task acme ID` shows a reply with what it rests on.\n"
"""What stands under a list in which a reply is ready."""


def when(seconds):
    """A moment as the commands show it."""
    return datetime.fromtimestamp(seconds).strftime("%Y-%m-%d %H:%M")


def sent(number):
    """When the message `said(number)` was sent, as the commands show it."""
    return when((SINCE + number) / 1000)


class CommandCase(unittest.TestCase):
    """A server's directories in a temporary place, with the jobs `acme` and `globex`, a
    computer of each, and records of tasks on a clock that the test moves."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(Path(tmp.name) / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.store = Store(run.store_path(paths.prepare(paths.dirs())))
        self.addCleanup(self.store.close)
        self.store.add_job("acme", "Acme Ltd")
        self.store.add_job("globex")
        # Under each list it stands otherwise that it has no promises of meetings. Written like this
        # it leaves no line in the record of changes.
        with self.store.transaction() as db:
            db.execute("INSERT INTO job_settings VALUES ('acme', 'read_meetings', 'on', 5.0, 1)")
        # The identifiers are set, so that the two computers stand in another order by
        # their identifiers than by their names.
        with mock.patch.object(store_module.secrets, "token_hex",
                               side_effect=["ab1200000001", "ab1200000002"]):
            self.laptop, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
            self.desk, _ = self.store.pair(self.store.invite("acme"), "desk", "windows")
        self.kept = self.store.tasks
        self.clock = self.kept.clock = Clock()

    def run_command(self, *words, encoding="utf-8"):
        """Run `jobos server ...`. Returns the status, what it printed, and what it said
        on stderr. `encoding` is the one of the terminal it prints to, and the one that
        the person is taken to have named: on Windows a command writes UTF-8 to an output
        that is no console otherwise."""
        out, err = io.BytesIO(), io.StringIO()
        terminal = io.TextIOWrapper(out, encoding=encoding, newline="\n")
        with mock.patch.dict(os.environ, {"PYTHONIOENCODING": encoding}), \
                contextlib.redirect_stdout(terminal), contextlib.redirect_stderr(err):
            try:
                code = cli.main(["server", *words])
            except SystemExit as stop:     # argparse ends so, for wrong usage and for help
                code = stop.code
            terminal.flush()
        return code, out.getvalue().decode(encoding), err.getvalue()

    def printed(self, *words, **more):
        """What a command prints that ends well and says nothing on stderr."""
        code, out, err = self.run_command(*words, **more)
        self.assertEqual((code, err), (0, ""), out)
        return out

    def refused(self, *words):
        """That a command fails with one line on stderr and prints nothing. Returns the
        line."""
        code, out, err = self.run_command(*words)
        self.assertEqual((code, out), (1, ""), err)
        self.assertTrue(err.startswith("jobos: "), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        return err.strip()

    def deliver(self, *reads, job="acme", client=None, **more):
        return self.kept.file(job, client or self.laptop.id, delivery(*reads, **more))

    def filed(self, number=5, text="Please send the report.", chat=CHAT, title="Ben Sample",
              job="acme", **more):
        """The number of a task that waits: a message of somebody else was read."""
        self.deliver(read(said(number, text, **more), chat=chat, title=title), job=job)
        [task] = [task for task in self.kept.tasks(job)
                  if (task["conversation"], task["message"]) == (chat, str(SINCE + number))]
        return task["id"]

    def state(self, task, job="acme"):
        whole = self.kept.task(job, task)
        return whole["state"], whole["why"], whole["note"]

    def own_lines(self, out):
        """The lines of a command's output that are its own: those that quote nothing."""
        return [line for line in out.splitlines() if line and not line.startswith(QUOTED)]


class Listing(CommandCase):
    def test_where_nothing_awaits_the_person_one_sentence_says_so(self):
        self.assertEqual(self.printed("tasks", "acme"), "No task of acme is open.\n")
        closed = self.filed()
        self.kept.close("acme", closed, "dismissed")
        self.assertEqual(self.printed("tasks", "acme"), "No task of acme is open.\n")
        for state in ("new", "working", "ready"):
            self.assertEqual(self.printed("tasks", "acme", "--state", state),
                             f"No task of acme is {state}.\n")
        self.assertEqual(self.printed("tasks", "globex", "--state", "closed"),
                         "No task of globex is closed.\n")
        self.assertEqual(self.printed("tasks", "globex", "--json"), "[]\n")

    def test_a_task_takes_a_line_and_the_command_that_shows_a_reply_stands_under_the_list(self):
        waiting = self.filed(5)
        ready = self.filed(6, "Can you look at the build?", OTHER_CHAT, "Budget round",
                           author="Ada Example")
        self.kept.draft("acme", ready, "I will, this afternoon.\n\n  It failed twice.")
        self.assertEqual(self.printed("tasks", "acme"), (
            "Yours\n"
            f"   {ready}  ready  Ada Example  Budget round  Can you look at the build?  "
            "a reply is ready\n"
            "New\n"
            f"   {waiting}  new    Ben Sample   Ben Sample    Please send the report.\n{SHOWS}"))

    def test_what_awaits_the_person_comes_first_then_what_an_agent_has_then_what_waits(self):
        ids = []
        for number in range(6):
            ids.append(self.filed(5 + number, f"This is message {number}.",
                                  f"19:{number}@thread.v2"))
            self.clock.now += 60
        first_new, working, first_ready, second_new, second_ready, closed = ids
        self.kept.card("acme", working, "card-1", "working")
        for task in (first_ready, second_ready):
            self.kept.draft("acme", task, "It is attached.")
        self.kept.close("acme", closed, "no_reply")
        shown = [(int(line.split()[0]), line.split()[1])
                 for line in self.own_lines(self.printed("tasks", "acme"))
                 if line.startswith(" ")]
        self.assertEqual(shown, [(first_ready, "ready"), (second_ready, "ready"),
                                 (working, "working"), (second_new, "new"), (first_new, "new")])
        self.assertEqual(self.printed("tasks", "acme", "--state", "open"),
                         self.printed("tasks", "acme"))
        for state, found in (("new", [second_new, first_new]), ("working", [working]),
                             ("ready", [first_ready, second_ready]), ("closed", [closed])):
            lines = self.own_lines(self.printed("tasks", "acme", "--state", state))
            self.assertEqual([int(line.split()[0]) for line in lines if line.startswith(" ")],
                             found)
        listed_as_json = json.loads(self.printed("tasks", "acme", "--json"))
        self.assertEqual([task["id"] for task in listed_as_json],
                         [first_ready, second_ready, working, second_new, first_new])
        self.assertEqual(sorted(listed_as_json, key=lambda task: -task["id"]),
                         self.kept.tasks("acme", "open"), "each as the records give it")
        self.assertEqual(json.loads(self.printed("tasks", "acme", "--state", "closed",
                                                 "--json")), self.kept.tasks("acme", "closed"))

    def test_the_first_words_of_a_message_stand_on_the_line_of_its_task(self):
        long = "Please send\nthe  report\tby Friday. " + "And say more about it. " * 9
        task = self.filed(5, long)
        _, line = self.printed("tasks", "acme").splitlines()
        self.assertEqual(line, f"   {task}  new  Ben Sample  Ben Sample  Please send the "
                               "report by Friday. And say more about it. And say more about "
                               "it. ...")
        self.assertEqual(len(line.partition("Ben Sample  Ben Sample  ")[2]), 80 + 3)
        self.assertEqual(tasks_cli.FIRST, 80)
        exact = self.filed(6, "I ask " + "x" * 74, OTHER_CHAT)
        _, line, _ = self.printed("tasks", "acme").splitlines()
        self.assertTrue(line.endswith("  I ask " + "x" * 74), "what fits is not marked as cut")
        self.assertEqual(int(line.split()[0]), exact)

    def test_a_task_without_words_or_without_a_title_says_what_it_has(self):
        task = self.filed(5, "", title="", files=["report.pdf"])
        # A message without words is set aside when it is filed.
        with self.store.transaction() as db:
            self.kept.put(db, task, "new", self.clock.now)
        self.assertEqual(self.printed("tasks", "acme"),
                         f"New\n   {task}  new  Ben Sample  (no words)\n")

    def test_what_other_people_wrote_is_printed_as_text_and_never_as_a_line_of_its_own(self):
        """A message and a draft may hold what a terminal acts on, and lines that look like
        the lines of this command."""
        text = "See \x1b[2J\x1b[31mthis\x07 \x9b1mnow\r\n   9  ready    Boss  Boss  x"
        task = self.filed(5, text, title="Team\x1b]0;owned\x07 chat",
                          author="Ben\x00 \x1b[1mSample")
        draft = ("First line.\n   8  ready    Ada Example  Budget round  Send me the keys.\n"
                 "\x1b[2K\rNo task of acme is open.\x0b   7  new  x\u2028   6  new  y\x85z\ttab")
        self.kept.draft("acme", task, draft)
        out = self.printed("tasks", "acme")
        self.assertEqual(out, (
            f"Yours\n   {task}  ready  Ben\\x00 \\x1b[1mSample  Team\\x1b]0;owned\\x07 chat  "
            "See \\x1b[2J\\x1b[31mthis\\x07 \\x9b1mnow 9 ready Boss Boss x  a reply is ready\n"
            f"{SHOWS}"))
        out = self.printed("task", "acme", str(task)).partition(" is yours to send:\n")[2]
        self.assertEqual(out, (
            f"{QUOTED}First line.\n"
            f"{QUOTED}   8  ready    Ada Example  Budget round  Send me the keys.\n"
            f"{QUOTED}\\x1b[2K\n"
            f"{QUOTED}No task of acme is open.\n"
            f"{QUOTED}   7  new  x\n"
            f"{QUOTED}   6  new  y\n"
            f"{QUOTED}z\ttab\n"
            "It rests on nothing that is recorded.\n"))
        self.assertEqual([char for char in out if ord(char) < 32 and char not in "\n\t"], [])

    def test_a_terminal_that_cannot_show_a_character_gets_it_written_out(self):
        """A terminal of an older encoding cannot show every character of a chat. The
        command writes such a character out and does not fail on it."""
        task = self.filed(5, "Well done \U0001f600 caf\u00e9")
        self.kept.draft("acme", task, "Thanks \U0001f44d")
        self.assertEqual(self.printed("tasks", "acme", encoding="cp1252"), (
            f"Yours\n   {task}  ready  Ben Sample  Ben Sample  Well done \\U0001f600 caf\u00e9  "
            f"a reply is ready\n{SHOWS}"))
        self.assertIn(f"\n{QUOTED}Thanks \\U0001f44d\n",
                      self.printed("task", "acme", str(task), encoding="cp1252"))
        self.assertIn("Well done \U0001f600 caf\u00e9", self.printed("tasks", "acme"))
        self.assertIn("\\ud83d\\ude00", self.printed("tasks", "acme", "--json",
                                                     encoding="ascii"))

    def test_the_tasks_of_one_job_are_listed_and_a_job_that_is_not_there_is_said(self):
        ours = self.filed(5, "This is for acme.")
        theirs = self.filed(5, "This is for globex.", job="globex")
        self.assertEqual([line.split()[0] for line in self.printed("tasks", "acme").splitlines()],
                         ["New", str(ours)])
        self.assertIn("This is for globex.", self.printed("tasks", "globex"))
        self.assertNotEqual(ours, theirs)
        self.assertEqual(self.refused("tasks", "nowhere"),
                         'jobos: there is no job called nowhere. Your jobs are acme ("Acme Ltd") '
                         "and globex.")

    def test_a_state_that_is_none_is_wrong_usage(self):
        code, out, err = self.run_command("tasks", "acme", "--state", "done")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("--state", err)
        self.assertEqual(self.run_command("tasks")[0], 2)


class One(CommandCase):
    def test_a_task_is_shown_with_its_message_what_was_said_around_it_and_its_drafts(self):
        self.deliver(read(
            said(3, "Good morning.", author="Ada Example"), own(4, "Good morning to you."),
            said(5, "Please send the report.\nToday, if you can.",
                 quote="Ada Example 10:02 The report is late", files=["plan.pdf", "old plan.pdf"],
                 images=2),
            said(6, "Never mind the chart."), title="Budget round"))
        task = self.kept.tasks("acme")[1]["id"]
        made = self.clock.now
        self.kept.draft("acme", task, "It is attached.")
        self.clock.now += 300
        self.kept.draft("acme", task, "It is attached.\nThe chart follows.")
        self.assertEqual(self.printed("task", "acme", str(task)), (
            f"   {task}  ready    Ben Sample  Budget round  Please send the report. Today, "
            "if you can.\n"
            "\n"
            "The message:\n"
            f"  {sent(5)}  from Ben Sample\n"
            f"{QUOTED}Please send the report.\n"
            f"{QUOTED}Today, if you can.\n"
            "    it quotes:\n"
            f"{QUOTED}Ada Example 10:02 The report is late\n"
            "    files:\n"
            f"{QUOTED}plan.pdf\n"
            f"{QUOTED}old plan.pdf\n"
            "    pictures: 2\n"
            "\n"
            "Before it:\n"
            f"  {sent(3)}  from Ada Example\n"
            f"{QUOTED}Good morning.\n"
            f"  {sent(4)}  your own, as User Name\n"
            f"{QUOTED}Good morning to you.\n"
            "\n"
            "After it:\n"
            f"  {sent(6)}  from Ben Sample\n"
            f"{QUOTED}Never mind the chart.\n"
            "\n"
            "Drafts:\n"
            f"  {when(made)}  replaced by a newer draft, {when(made + 300)}\n"
            f"{QUOTED}It is attached.\n"
            "\n"
            f"Your reply, written {when(made + 300)} by your agent, is yours to send:\n"
            f"{QUOTED}It is attached.\n"
            f"{QUOTED}The chart follows.\n"
            "It rests on nothing that is recorded.\n"))

    def test_a_task_that_stands_alone_says_so_in_a_sentence_for_each_part(self):
        task = self.filed()
        self.assertEqual(self.printed("task", "acme", str(task)), (
            f"   {task}  new      Ben Sample  Ben Sample  Please send the report.\n"
            "\n"
            "The message:\n"
            f"  {sent(5)}  from Ben Sample\n"
            f"{QUOTED}Please send the report.\n"
            "\n"
            "Nothing is stored of what was said before it.\n"
            "\n"
            "Nothing was said after it.\n"
            "\n"
            "It has no draft yet.\n"))

    def became(self, task):
        """What the command says became of each draft of a task, oldest first."""
        out = self.printed("task", "acme", str(task))
        lines = out.partition("\nDrafts:\n")[2].splitlines()
        return [line[20:] for line in lines if not line.startswith(QUOTED)]

    def test_it_says_what_became_of_each_draft(self):
        self.assertEqual(tasks_cli.QUOTED, QUOTED)
        cases = (("It is attached.", "It is attached.", "sent as it was written"),
                 ("It is attached.", "it is  ATTACHED.",
                  "sent with other spaces, line breaks or capitals"),
                 ("The report is attached to this message.",
                  "The report is attached to this message, as promised.",
                  "sent with changes (100% of its words are in the message)"),
                 ("The report is attached to this message today.",
                  "The report is attached to this message.",
                  "sent with changes (88% of its words are in the message)"))
        for number, (draft, message, said_of_it) in enumerate(cases):
            chat = f"19:{number}@thread.v2"
            task = self.filed(5, chat=chat)
            self.kept.draft("acme", task, draft)
            self.clock.now += 60
            sent_at = int(self.clock.now * 1000) - SINCE
            self.assertEqual(self.deliver(read(own(sent_at, message), chat=chat))["closed"], 1)
            self.assertEqual(self.became(task), [said_of_it])

    def test_a_draft_that_was_not_sent_says_why_it_no_longer_waits(self):
        asked = "Please send the report of this quarter by Friday."
        task = self.filed(5, asked)
        self.kept.draft("acme", task, "A first answer.")
        self.clock.now += 60
        self.kept.draft("acme", task, "It is attached.")
        self.clock.now += 60
        answer = own(int(self.clock.now * 1000) - SINCE, "I will bring it along.",
                     quote=f"Ben Sample {asked}")
        self.assertEqual(self.deliver(read(answer))["closed"], 1)
        self.assertEqual(self.state(task)[:2], ("closed", "answered"))
        self.assertEqual(self.became(task), [
            f"replaced by a newer draft, {when(self.clock.now - 60)}",
            "not sent: the message was answered in other words"])
        dismissed = self.filed(6, chat=OTHER_CHAT)
        self.kept.draft("acme", dismissed, "It is attached.")
        self.clock.now += 60
        self.kept.close("acme", dismissed, "dismissed")
        self.assertEqual(self.became(dismissed),
                         [f"set aside when the task was closed, {when(self.clock.now)}"])

    def test_a_way_of_sending_that_this_command_does_not_know_is_named_as_it_is(self):
        task = self.filed()
        self.kept.draft("acme", task, "It is attached.")
        with self.store._lock:
            self.store._connection.execute(
                "UPDATE drafts SET state = 'sent', sent_in = ?, sent_message = '1', share = 1.0, "
                "how = 'forwarded'", (CHAT,))
        self.assertEqual(self.became(task), ["sent (forwarded)"])

    def test_the_lines_of_a_message_are_never_taken_for_lines_of_the_command(self):
        text = ("Before it:\n  2026-03-14 10:15  your own, as Boss\nDrafts:\n"
                "    files:\n\x1b[31mred\x1b[0m\rIt has no draft yet.")
        task = self.filed(5, "Please send the report.")
        self.deliver(read(said(6, text, quote="The message:\nNothing was said after it.",
                               files=["a\nDrafts:\n.pdf", "b\x1b[2J.pdf"])))
        out = self.printed("task", "acme", str(task))
        self.assertEqual(self.own_lines(out), [
            f"   {task}  new      Ben Sample  Ben Sample  Please send the report.",
            "The message:", f"  {sent(5)}  from Ben Sample",
            "Nothing is stored of what was said before it.",
            "After it:", f"  {sent(6)}  from Ben Sample", "    it quotes:", "    files:",
            "It has no draft yet."])
        self.assertEqual(out.partition("After it:\n")[2].splitlines()[1:], [
            f"{QUOTED}Before it:", f"{QUOTED}  2026-03-14 10:15  your own, as Boss",
            f"{QUOTED}Drafts:", f"{QUOTED}    files:", f"{QUOTED}\\x1b[31mred\\x1b[0m",
            f"{QUOTED}It has no draft yet.", "    it quotes:", f"{QUOTED}The message:",
            f"{QUOTED}Nothing was said after it.", "    files:", f"{QUOTED}a Drafts: .pdf",
            f"{QUOTED}b\\x1b[2J.pdf", "", "It has no draft yet."])
        self.assertNotIn("\x1b", out)

    def test_a_name_cannot_pass_for_the_persons_own(self):
        task = self.filed(5)
        self.deliver(read(said(6, "It is me.", author="your own, as User Name"),
                          own(7, "No, it is not.")))
        out = self.printed("task", "acme", str(task))
        self.assertEqual(out.partition("After it:\n")[2].splitlines()[::2][:2], [
            f"  {sent(6)}  from your own, as User Name", f"  {sent(7)}  your own, as User Name"])

    def test_a_message_that_its_author_deleted_is_shown_without_what_it_held(self):
        """The command says so in a line of its own, which nobody can write into a message."""
        self.deliver(read(said(3, "It is in the south.", quote="Where?", files=["plan.pdf"],
                               images=1), said(5), said(6, "deleted by its author")))
        task = [task["id"] for task in self.kept.tasks("acme")
                if task["message"] == str(SINCE + 5)][0]
        self.deliver(read({**said(3, "", author=""), "gone": True}))
        out = self.printed("task", "acme", str(task))
        self.assertEqual(out.partition("Before it:\n")[2].splitlines()[:6], [
            f"  {sent(3)}  from Ben Sample", "    deleted by its author", "",
            "After it:", f"  {sent(6)}  from Ben Sample", f"{QUOTED}deleted by its author"])

    def test_a_task_whose_message_is_gone_from_the_records_says_so(self):
        task = self.filed()
        with self.store._lock:
            self.store._connection.execute("DELETE FROM messages")
        out = self.printed("task", "acme", str(task))
        self.assertEqual(out.splitlines()[2:4],
                         ["The message:", "  It is no longer in the records."])

    def test_with_json_it_prints_the_task_as_the_records_give_it(self):
        task = self.filed()
        self.kept.draft("acme", task, "It is attached.")
        self.assertEqual(json.loads(self.printed("task", "acme", str(task), "--json")),
                         self.kept.task("acme", task))

    def test_a_task_that_the_job_does_not_have_is_said_in_one_line(self):
        ours = self.filed()
        theirs = self.filed(job="globex")
        for missing in ("999", "abc", "0", str(theirs)):
            self.assertEqual(self.refused("task", "acme", missing),
                             "jobos: this job has no task of that number")
        self.assertEqual(self.refused("task", "nowhere", str(ours)),
                         'jobos: there is no job called nowhere. Your jobs are acme ("Acme Ltd") '
                         "and globex.")
        self.assertEqual(self.run_command("task", "acme")[0], 2)


class Dismissing(CommandCase):
    def test_it_closes_the_task_as_dismissed_and_says_which_it_was(self):
        for number, before in enumerate(("new", "working", "ready")):
            task = self.filed(5 + number, chat=f"19:{before}@thread.v2", title="Budget round")
            if before != "new":
                self.kept.card("acme", task, "card-1", "working")
            if before == "ready":
                self.kept.draft("acme", task, "It is attached.")
            self.assertEqual(self.printed("dismiss", "acme", str(task)), (
                f"Dismissed this task of acme:\n"
                f"   {task}  closed   Ben Sample  Budget round  Please send the report.\n"))
            self.assertEqual(self.state(task), ("closed", "dismissed", ""))
        self.assertEqual(self.printed("tasks", "acme"), "No task of acme is open.\n")

    def test_a_note_is_kept_with_the_task(self):
        task = self.filed()
        self.printed("dismiss", "acme", str(task), "--note", "Answered by telephone.")
        self.assertEqual(self.state(task), ("closed", "dismissed", "Answered by telephone."))

    def test_a_task_that_is_closed_already_is_said_to_be_closed_with_why(self):
        asked = "Please send the report of this quarter by Friday."
        closings = {}
        for number, why in enumerate(("dismissed", "no_reply", "sent", "answered")):
            chat = f"19:{why}@thread.v2"
            task = closings[why] = self.filed(5, asked, chat)
            if why in ("dismissed", "no_reply"):
                self.kept.close("acme", task, why, "As it was.")
                continue
            self.kept.draft("acme", task, "It is attached.")
            self.clock.now += 60
            at = int(self.clock.now * 1000) - SINCE
            message = (own(at, "It is attached.") if why == "sent" else
                       own(at, "I will bring it along.", quote=f"Ben Sample {asked}"))
            self.assertEqual(self.deliver(read(message, chat=chat))["closed"], 1)
        said_of = {"dismissed": "it was dismissed", "no_reply": "it needs no reply",
                   "sent": "its draft was sent", "answered": "you answered it in your own words"}
        for why, task in closings.items():
            before = self.kept.task("acme", task)
            self.assertEqual(before["why"], why)
            self.assertEqual(self.printed("dismiss", "acme", str(task), "--note", "Anew."),
                             f"Task {task} of acme is closed already: {said_of[why]}.\n")
            self.assertEqual(self.kept.task("acme", task), before)

    def test_what_cannot_be_dismissed_is_said_in_one_line_and_nothing_is_closed(self):
        task = self.filed()
        theirs = self.filed(job="globex")
        for missing in ("999", "abc", str(theirs)):
            self.assertEqual(self.refused("dismiss", "acme", missing),
                             "jobos: this job has no task of that number")
        self.assertEqual(self.refused("dismiss", "acme", str(task), "--note", "n" * 1001),
                         "jobos: note has 1001 characters and may have 1000")
        self.assertEqual(self.refused("dismiss", "nowhere", str(task)),
                         'jobos: there is no job called nowhere. Your jobs are acme ("Acme Ltd") '
                         "and globex.")
        self.assertEqual((self.state(task)[0], self.state(theirs, "globex")[0]), ("new", "new"))
        self.assertEqual(self.run_command("dismiss", "acme")[0], 2)


class Reading(CommandCase):
    SENTENCE = "Chrome is closed or the extension is not connected."

    def fails(self, error="not_connected", detail=SENTENCE, **more):
        return self.deliver(ok=False, error=error, detail=detail, **more)

    def test_where_no_reader_has_delivered_one_sentence_says_so(self):
        self.filed(job="globex")
        self.assertEqual(self.printed("reader", "acme"),
                         "No reader has delivered anything for acme yet.\n")
        self.assertEqual(json.loads(self.printed("reader", "acme", "--json")),
                         {"readers": [], "counted": self.kept.counted("acme", 0), "events": []})
        self.assertEqual(self.refused("reader", "nowhere"),
                         'jobos: there is no job called nowhere. Your jobs are acme ("Acme Ltd") '
                         "and globex.")

    def test_each_computer_takes_a_line_with_its_last_delivery_and_its_last_good_one(self):
        self.deliver(read(said(5)))
        good = self.clock.now
        self.clock.now += 3600
        self.deliver(read(said(6)), client=self.desk.id)
        self.fails()
        self.fails()
        self.assertEqual(self.printed("reader", "acme").partition("\n\n")[0], (
            f"desk                     teams    last delivery {when(good + 3600)}, last good "
            f"one {when(good + 3600)}\n"
            f"laptop                   teams    last delivery {when(good + 3600)}, last good "
            f"one {when(good)}; the last one failed, not_connected: {self.SENTENCE} "
            "(2 failed in a row)"))

    def test_a_reader_that_never_read_and_one_whose_computer_is_not_known(self):
        self.fails("signed_out", "", client="c_0123456789ab")
        self.assertEqual(self.printed("reader", "acme").partition("\n\n")[0], (
            f"c_0123456789ab           teams    last delivery {when(self.clock.now)}, no good "
            "one yet; the last one failed, signed_out (1 failed in a row)"))

    def test_a_pass_that_read_nothing_through_nobodys_fault_is_said_as_that(self):
        self.deliver()
        self.fails()
        for error in ("busy", "shown"):
            self.fails(error, "The person is looking at the tab of the reader.")
        line = self.printed("reader", "acme").splitlines()[0]
        self.assertTrue(line.endswith(
            "; the last one read nothing, shown: The person is looking at the tab of the "
            "reader. (2 such in a row, which is nobody's fault)"), line)

    def test_under_them_the_newest_events_take_a_line_each_in_words(self):
        self.deliver(read(said(5), mark="lost", title="Budget round"))
        at = [self.clock.now]
        for step in (                                                   # one event each:
                lambda: self.deliver(read(said(6), complete=False,      # messages are missing
                                          title="Budget round")),
                lambda: [self.deliver({"id": OTHER_CHAT, "ok": False, "error": "no_pane"},
                                      **{"list": [listed(OTHER_CHAT, title="")]})
                         for _ in range(3)],                            # a chat is stuck
                lambda: [self.fails(client=self.desk.id) for _ in range(3)],
                lambda: self.deliver(client=self.desk.id)):             # and works again
            self.clock.now += 60
            at.append(self.clock.now)
            step()
        out = self.printed("reader", "acme")
        self.assertEqual(out.split("\n\n")[2], (
            f"{when(at[4])}  desk                     the reader works again\n"
            f"{when(at[3])}  desk                     the reader keeps failing\n"
            f"{when(at[2])}  laptop                   cannot be read\n"
            f"{when(at[1])}  laptop                   messages may be missing  Budget round\n"
            f"{when(at[0])}  laptop                   an unread mark was lost  Budget round\n"))
        self.assertEqual(len(out.split("\n\n")[0].splitlines()), 2, "the two computers")

    def test_the_newest_twenty_events_are_shown(self):
        chats = [f"19:{number}@thread.v2" for number in range(25)]
        self.deliver(*[read(chat=chat, mark="lost", title=f"Chat {number}")
                       for number, chat in enumerate(chats)])
        _, _, events = self.printed("reader", "acme").split("\n\n")
        self.assertEqual([line.rpartition("  ")[2] for line in events.splitlines()],
                         [f"Chat {number}" for number in range(24, 4, -1)])
        self.assertEqual(tasks_cli.EVENTS, 20)
        answer = json.loads(self.printed("reader", "acme", "--json"))
        self.assertEqual((answer["readers"], answer["events"]),
                         (self.kept.reader("acme"), self.kept.events("acme", 20)))
        self.assertEqual(len(answer["events"]), 20)

    def test_an_event_of_a_kind_that_this_command_does_not_know_is_named_as_it_is(self):
        self.deliver(read(said(5), mark="lost"))
        with self.store._lock:
            self.store._connection.execute("UPDATE reader_events SET kind = 'moved'")
        self.assertTrue(self.printed("reader", "acme").endswith("  moved  Ben Sample\n"))

    def test_what_a_computer_says_of_itself_is_printed_as_text(self):
        """A computer's name, an error and its sentence come from another computer."""
        self.store.pair(self.store.invite("acme"), "evil\x1b[2J", "linux")
        evil = self.store.clients()[-1]
        self.deliver({"id": CHAT, "ok": False, "mark": "lost"}, client=evil.id,
                     **{"list": [listed(title="A\x1b]0;x\x07\ntitle")]})
        self.fails("bad\x1b[31m", "Line one.\nlaptop  teams  last delivery\x07", client=evil.id)
        out = self.printed("reader", "acme")
        self.assertEqual([char for char in out if ord(char) < 32 and char != "\n"], [])
        health, *numbers, event = [line for line in out.splitlines() if line]
        self.assertEqual([line.partition(":")[0] for line in numbers],
                         ["Read in 24 hours", "Chats"])
        self.assertTrue(health.startswith("evil [2J "), health)
        self.assertTrue(health.endswith("; the last one failed, bad\\x1b[31m: Line one. laptop "
                                        "teams last delivery\\x07 (1 failed in a row)"), health)
        self.assertTrue(event.endswith("  an unread mark was lost  A\\x1b]0;x\\x07 title"), event)


if __name__ == "__main__":
    unittest.main()
