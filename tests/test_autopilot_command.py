"""`jobos server autopilot`: what a person sets, hands over and is told in a terminal
(`jobos.server.autopilot_cli`). The command opens the records beside the server, as it does on a
person's computer."""

import argparse
import contextlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli
from jobos.server import autopilot_cli, run, tasks_cli
from jobos.server.store import Store
from tests.autopilot_case import DONE, INSTRUCTIONS, WORK, AutopilotCase


class CommandCase(AutopilotCase):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.root / "home")}),
                      mock.patch.object(run, "store_path", lambda dirs: self.root / "server.db"),
                      mock.patch.object(autopilot_cli, "Store",
                                        lambda path: Store(path, clock=self.clock))):
            patch.start()
            self.addCleanup(patch.stop)

    def command(self, *words, stdin=b""):
        """Run `jobos server autopilot`. Its status, what it printed, and what it printed as an
        error."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.stdin", io.TextIOWrapper(io.BytesIO(stdin))), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                status = cli.main(["server", "autopilot", *map(str, words)])
            except SystemExit as ended:
                status = ended.code
        return status, out.getvalue(), err.getvalue()

    def says(self, *words, **more):
        """What the command prints where nothing goes wrong."""
        status, out, err = self.command(*words, **more)
        self.assertEqual((status, err), (0, ""))
        return out

    def fails(self, *words, status=1, **more):
        """What the command prints as an error, where it changes nothing."""
        before = self.stands()
        found, out, err = self.command(*words, **more)
        self.assertEqual((found, out), (status, ""))
        self.assertEqual(self.stands(), before)
        return err

    def settings(self):
        return [self.autopilot.settings(job) for job in ("acme", "globex")]

    def stands(self):
        """All that a command could have changed."""
        return self.kept(), self.rows(), self.settings(), [
            self.store.taking.settings(job) for job in ("acme", "globex")]


class Setting(CommandCase):
    def test_without_anything_it_says_how_it_stands(self):
        self.assertEqual(self.says("globex"), """\
The autopilot of globex is off.

Instructions: none. `jobos server autopilot globex --instructions TEXT` sets them.
Folder: none. `jobos server autopilot globex --folder PATH` sets it.

With both, `jobos server autopilot globex on` switches it on: your own Hermes agent then works \
the tasks that you hand to it, in chats of its own and with all of its tools.
""")
        self.assertEqual(self.says("acme"), f"""\
The autopilot of acme is on. Your agent works the tasks that you hand to it.

Instructions:
        {INSTRUCTIONS}
Folder: {self.folder}
""")
        self.assertEqual(self.settings()[1], {"on": False, "instructions": "", "folder": ""})

    def test_it_is_switched_on_with_instructions_and_a_folder(self):
        said = self.says("globex", "on", "--instructions", "Notes only.", "--folder", self.folder)
        self.assertEqual(said, f"""\
Set for globex: the instructions, the folder.
The autopilot of globex is on. Your agent works the tasks that you hand to it, with all of its \
tools, in {self.folder}. Whoever can open your page of JobOS can give your agent work now.
""")
        self.assertEqual(self.settings()[1],
                         {"on": True, "instructions": "Notes only.", "folder": str(self.folder)})
        self.assertEqual(self.says("globex", "on"), "The autopilot of globex is on already.\n")

    def test_the_options_stand_before_the_word_or_behind_it(self):
        self.says("globex", "--folder", self.folder, "--instructions", "Notes only.", "on")
        self.assertTrue(self.autopilot.is_on("globex"))
        self.says("globex", "--folder", self.root, "off", "--instructions", "Nothing.")
        self.assertEqual(self.settings()[1],
                         {"on": False, "instructions": "Nothing.", "folder": str(self.root)})

    def test_one_can_be_set_without_the_switch(self):
        self.assertEqual(self.says("globex", "--instructions", "Notes only."),
                         "Set for globex: the instructions.\n")
        self.assertFalse(self.autopilot.is_on("globex"))
        self.assertEqual(self.says("globex", "--instructions", "Notes only."),
                         "Nothing to change for globex: it is all set so.\n")

    def test_what_is_missing_is_said_with_what_sets_it(self):
        self.assertEqual(self.fails("globex", "on"), """\
jobos: The autopilot of globex has no instructions yet. They say how far your agent goes without \
you, and `jobos server autopilot globex --instructions TEXT` sets them.
""")
        self.assertEqual(self.fails("globex", "on", "--instructions", "Notes only."), """\
jobos: The autopilot of globex has no folder that is there. Your agent works in it, and `jobos \
server autopilot globex --folder PATH` sets it.
""")
        self.assertIn("There is no folder", self.fails("globex", "--folder", self.root / "none"))
        self.assertIn("may have 1,500 characters, and there are 1,501",
                      self.fails("globex", "--instructions", "x" * 1501))
        self.assertIn("no job called initech", self.fails("initech"))
        self.assertIn("not allowed with", self.fails(
            "globex", "--instructions", "a", "--instructions-file", "b", status=2))

    def test_the_instructions_can_be_a_file_or_the_standard_input(self):
        file = self.root / "far.txt"
        file.write_bytes("\ufeffNotes only.\r\nNothing for Ada.\r\n".encode())
        self.says("globex", "--instructions-file", file)
        self.assertEqual(self.settings()[1]["instructions"], "Notes only.\nNothing for Ada.")
        self.says("globex", "--instructions-file", "-", stdin=b"Ask first.\n")
        self.assertEqual(self.settings()[1]["instructions"], "Ask first.")
        file.write_bytes(b"\xff\xfe\xfa")
        self.assertIn("is not UTF-8 text", self.fails("globex", "--instructions-file", file))
        self.assertIn("cannot be read",
                      self.fails("globex", "--instructions-file", self.root / "none.txt"))

    def test_a_folder_is_kept_whole_wherever_the_command_is_run(self):
        was = Path.cwd()
        self.addCleanup(os.chdir, was)
        os.chdir(self.root)
        self.says("globex", "--folder", "work")
        os.chdir(was)
        self.assertEqual(Path(self.settings()[1]["folder"]).resolve(), self.folder.resolve())

    def test_switched_off_the_running_turns_go_on_and_no_other_begins(self):
        for _ in range(5):
            self.hand()
        ran = self.agent.begin()
        self.assertEqual(self.says("acme", "off"), """\
The autopilot of acme is off. No task is given to your agent any more. The 3 that it is at go on \
to their end, and the 2 that wait begin when it is on again.
""")
        self.assertEqual(self.says("acme", "off"), "The autopilot of acme is off already.\n")
        self.agent.end(ran[0])
        self.assertEqual(self.agent.begin(), [])
        self.agent.end(ran[1])
        self.says("acme", "on")
        self.assertIn(" The one that it is at goes on to its end, and the 2 that wait begin when "
                      "it is on again.", self.says("acme", "off"))

    def test_what_it_takes_is_set_by_a_word(self):
        self.assertEqual(self.says("acme", "takes", "by-itself"), """\
The autopilot of acme takes by itself what is work for your agent.
That holds for what colleagues ask from now on. What was there before is worked only where you \
hand it over.
""")
        self.assertTrue(self.store.taking.by_itself("acme"))
        self.assertEqual(self.says("acme", "takes", "by-itself"),
                         "The autopilot of acme takes by itself what is work for your agent "
                         "already.\n")
        self.assertTrue(self.says("acme").startswith(
            "The autopilot of acme is on. Your agent takes by itself what is work for it, and "
            "works the tasks that you hand to it. By itself it takes 10 a day at the most, and has "
            "taken 0 today. No agent looks at what colleagues ask just now, and without a look "
            "nothing is taken.\n"))
        self.assertEqual(json.loads(self.says("acme", "--json"))["takes"], "by-itself")
        self.assertEqual(self.says("acme", "takes", "handed-over"),
                         "The autopilot of acme works only what you hand to it.\n")
        self.assertFalse(self.store.taking.by_itself("acme"))
        self.assertEqual(json.loads(self.says("acme", "--json"))["takes"], "handed-over")

    def test_what_it_takes_can_be_set_before_it_is_on(self):
        self.assertIn("agent. It is off, and nothing is worked until it is on.\n",
                      self.says("globex", "takes", "by-itself"))
        self.assertIn("is on. Your agent takes by itself what is work for it, and works the tasks "
                      "that you hand to it, with all of its tools, in",
                      self.says("globex", "on", "--instructions", "Notes only.", "--folder",
                                self.folder))

    def test_how_many_it_takes_in_a_day_is_set_beside_the_way_or_alone(self):
        self.assertEqual(self.says("acme", "takes", "by-itself", "--a-day", 5), """\
The autopilot of acme takes by itself what is work for your agent.
That holds for what colleagues ask from now on. What was there before is worked only where you \
hand it over.
Set for acme: how many tasks it takes by itself in a day.
""")
        self.assertTrue(self.says("acme").startswith(
            "The autopilot of acme is on. Your agent takes by itself what is work for it, and "
            "works the tasks that you hand to it. By itself it takes 5 a day at the most, and has "
            "taken 0 today. No agent looks at what colleagues ask just now, and without a look "
            "nothing is taken.\n"))
        self.assertEqual(self.says("acme", "--a-day", 7),
                         "Set for acme: how many tasks it takes by itself in a day.\n")
        self.assertEqual(self.says("acme", "takes", "by-itself", "--a-day", 7),
                         "The autopilot of acme takes by itself what is work for your agent "
                         "already.\n")
        self.assertEqual(json.loads(self.says("acme", "--json"))["day"], {"taken": 0, "of": 7})
        self.assertIn("no instructions yet", self.fails("globex", "on", "--a-day", 9))
        self.assertIn("Set for globex: the instructions, the folder, how many tasks it takes by "
                      "itself in a day.\n",
                      self.says("globex", "on", "--instructions", "Notes only.", "--folder",
                                self.folder, "--a-day", 3))
        self.assertEqual(self.store.taking.settings("globex")["a_day"], 3)
        for number in (0, 51, "many", "-3", "2.5"):
            self.assertIn(f"argument --a-day: '{number}' is no number from 1 to 50",
                          self.fails("acme", f"--a-day={number}", status=2))

    def test_there_is_no_third_way(self):
        self.assertIn("invalid choice: 'all'", self.fails("acme", "takes", "all", status=2))
        self.assertIn("arguments are required", self.fails("acme", "takes", status=2))
        self.assertIn("no job", self.fails("nobody", "takes", "by-itself"))

    def test_it_is_for_a_program_as_well(self):
        told = json.loads(self.says("acme", "--json"))
        self.assertEqual((told["on"], told["instructions"], told["folder"], told["needs"]),
                         (True, INSTRUCTIONS, str(self.folder), []))
        self.assertIn("sets nothing", self.fails("acme", "--json", "--instructions", "Nothing."))

    def test_every_change_of_the_settings_is_on_record(self):
        self.says("globex", "on", "--instructions", "Notes only.", "--folder", self.folder)
        self.says("globex", "on")
        self.says("globex", "off")
        self.assertEqual([(line["way"], line["what"], line["name"])
                          for line in self.store.changes.listed("globex")
                          if "autopilot" in line["name"]], [
            ("command", "setting_set", "the autopilot to off"),
            ("command", "setting_set", "the autopilot to on"),
            ("command", "setting_set", "the folder of the autopilot"),
            ("command", "setting_set", "the instructions of the autopilot")])
        self.assertEqual(self.logged("globex"), [("on", None), ("off", None)])



class Working(CommandCase):
    maxDiff = None
    """What the person hands over, answers, stops and opens again, and what they are told of it."""

    NEEDS = {"outcome": "needs", "question": "Which sheet do you mean?", "hangs": "Where they go."}
    STEP = {**NEEDS, "question": "May I send it?", "step": "Send Ada the sheet by mail."}

    def test_a_task_is_handed_over_with_words(self):
        task = self.task()
        said = self.says("acme", "work", task, "Week", "51", "alone.")
        [turn] = self.shown("working")
        self.assertEqual(said, f"""\
Handed to your agent, as turn {turn}:
{task:>4}  working  Ben Sample  {self.task_title(task)}  {WORK}
""")
        self.assertEqual((self.turn(turn)["words"], self.turn(turn)["way"]),
                         ("Week 51 alone.", "command"))
        self.assertIn(f"Your agent has task {task} already, in turn {turn}.",
                      self.fails("acme", "work", task))
        self.assertIn("The autopilot of globex is off", self.fails("globex", "work", 1))

    def task_title(self, task):
        return self.tasks.task("acme", task)["title"]

    def test_what_needs_the_person_what_is_worked_and_what_came_of_it(self):
        """The words of others stand deeper than those of JobOS, and drive no terminal."""
        asks, turn = self.hand("Can you count\x1b[31m the shelves?", outcome=self.NEEDS)
        self.agent.work()
        did, over = self.hand(outcome={**DONE, "see": ["/home/ada/sheet.ods"],
                                       "left": ["Ask Ada for week 52."]})
        self.agent.work()
        has, runs = self.hand("Can you print them?", words="Two copies.")
        self.agent.begin()
        waits, later = self.hand("Can you lay them out?")
        since = "2026-12-24 13:46"
        self.assertEqual(self.says("acme").partition(f"Folder: {self.folder}\n")[2], f"""\

It needs you:
  Turn {turn}, task {asks} of Ben Sample: Can you count\\x1b[31m the shelves?
    Your agent asks you something ({since}).
    It asks:
        Which sheet do you mean?
    What hangs on it:
        Where they go.
    Its chat in Hermes: {self.turn(turn)["title"]}
  `jobos server autopilot acme answer TURN WORDS` answers a question.

Your agent has:
  Turn {runs}, task {has} of Ben Sample: Can you print them?
    Your agent has it since {since}.
    You said with it:
        Two copies.
    Its chat in Hermes: {self.turn(runs)["title"]}
  `jobos server autopilot acme stop TURN` takes a task from your agent.

What waits, in the order in which it begins:
  1. Turn {later}, task {waits} of Ben Sample: Can you lay them out?
    It waits since {since}.
    Priority normal, size medium.
  `jobos server autopilot acme first TASK` puts one before the others, and `jobos server \
autopilot acme set TASK --priority PRIORITY --size SIZE` says how urgent and how large it is.
  `jobos server autopilot acme keep TASK` says that one is not for your agent.

What came of the last ones:
  Turn {over}, task {did} of Ben Sample: {WORK}
    Your agent did it ({since}).
    It did:
        {DONE["what"]}
    Look at it in:
        /home/ada/sheet.ods
    Left over:
        Ask Ada for week 52.
    Its chat in Hermes: {self.turn(over)["title"]}
  `jobos server autopilot acme open TASK` opens a task again.
Times are acme's clock, UTC.
""")

    def test_what_waits_stands_in_its_order_with_what_gives_it_its_place(self):
        self.store.taking.set("acme", "by-itself")
        self.clock.now += 60
        due, low = self.task("Can you count the \x1b[31mshelves?"), self.hand("Print them.")[0]
        with self.store.transaction() as db:
            self.store.taking.filed(db, "acme", due, lambda: True)
            db.execute("UPDATE tasks SET state = 'yours', to_do = 'Count them.', deadline = "
                       "'2026-12-28' WHERE id = ?", (due,))
            self.store.taking.judged(db, "acme", due, {"agent": "yes", "urgency": "high"},
                                     self.clock.now)
        self.assertIn(f"""
What waits, in the order in which it begins:
  1. Task {due} of Ben Sample: Can you count the \\x1b[31mshelves?
    It waits since 2026-12-24 13:47, and your agent takes it by itself.
    Priority high, size medium, by 2026-12-28.
  2. Turn 1, task {low} of Ben Sample: Print them.
    It waits since 2026-12-24 13:47.
    Priority normal, size medium.
""", self.says("acme"))
        self.assertEqual(self.says("acme", "set", low, "--priority", "low", "--size", "large"),
                         f"Set for task {low}: priority low, size large.\n")
        self.assertEqual(self.says("acme", "first", low),
                         f"Task {low} goes before the others, as turn 1.\n")
        waits = self.says("acme").partition("What waits, ")[2]
        self.assertIn(f"  1. Turn 1, task {low} of Ben Sample: Print them.\n"
                      "    It waits since 2026-12-24 13:47.\n"
                      "    Priority low, size large, as you set it. You put it first.\n", waits)
        self.assertIn(f"  2. Task {due} of", waits)
        self.assertEqual([one["task"] for one in json.loads(self.says("acme", "--json"))["waits"]],
                         [low, due])
        self.assertEqual(self.says("acme", "keep", due),
                         f"Task {due} is yours. Your agent gets it only where you hand it over.\n")
        self.assertEqual([one["task"] for one in json.loads(self.says("acme", "--json"))["waits"]],
                         [low])
        self.assertIn("no task of that number", self.fails("acme", "keep", 99))

    def test_what_is_set_of_a_task_is_one_word_or_two(self):
        task, _ = self.hand()
        self.assertEqual(self.says("acme", "set", task, "--size", "small"),
                         f"Set for task {task}: priority normal, size small.\n")
        self.assertIn("Say one of these or both.", self.fails("acme", "set", task))
        self.assertIn("invalid choice: 'huge'",
                      self.fails("acme", "set", task, "--size", "huge", status=2))
        self.assertIn("no task of that number", self.fails("acme", "set", 99, "--size", "small"))
        self.assertIn("The autopilot of globex is off", self.fails("globex", "first", 1))
        self.assertEqual([(line["way"], line["what"]) for line in
                          self.store.changes.listed("acme", 1)], [("command", "task_ranked")])

    def test_what_came_back_without_an_outcome_says_what_can_be_done(self):
        task, turn = self.hand(outcome=None)
        self.agent.work()
        said = self.says("acme")
        self.assertIn("    Your agent ended twice without saying what came of it (", said)
        self.assertIn("    The last that it said:\n        I have looked at it.\n", said)
        self.assertIn("  `jobos server autopilot acme work TASK` hands a task over again, and "
                      "`jobos server task acme TASK --done` closes it.\n", said)
        self.assertNotIn("answers a question", said)

    def test_a_chat_of_more_than_two_is_named_beside_who_asked(self):
        for who, where, said in (("Ben Sample", "Night crew", " of Ben Sample in Night crew"),
                                 ("Ben Sample", "Ben Sample", " of Ben Sample"),
                                 ("Ben Sample", "", " of Ben Sample"), ("", "", "")):
            self.assertEqual(autopilot_cli._of({"from": who, "where": where}), said)

    def test_why_nothing_begins_is_said_at_the_top(self):
        self.hand()
        self.autopilot.rest("acme", "no_sign_in")
        self.assertTrue(self.says("acme").startswith(
            "The autopilot of acme is on. Your agent works the tasks that you hand to it. Nothing "
            "begins just now: your agent's model needs a sign-in or a key. JobOS tries again at "
            "2026-12-24 "
            "14:46.\n"))
        self.autopilot.rest("acme", "gone")
        self.assertIn("begins just now: Hermes is not on this computer any more.\n",
                      self.says("acme"))

    def test_an_answer_goes_to_the_agent_and_a_yes_is_named(self):
        _, turn = self.hand(outcome=self.NEEDS)
        self.agent.work()
        said = self.says("acme", "answer", turn, "The", "newer", "one.")
        [answered] = self.shown("working")
        self.assertEqual(said, f"Your answer goes to your agent, as turn {answered}.\n")
        self.assertEqual((self.turn(answered)["words"], self.turn(answered)["way"]),
                         ("The newer one.", "command"))
        self.agent.work()
        _, turn = self.hand(outcome=self.STEP)
        self.agent.work()
        said = self.says("acme", "answer", turn, "yes")
        self.assertEqual(said, f"""\
Your answer goes to your agent, as turn {self.shown("working")[0]}. It is your yes to this one step:
        Send Ada the sheet by mail.
""")
        self.assertIn(f"Turn {turn} asks you nothing.", self.fails("acme", "answer", turn, "yes"))

    def test_a_turn_is_stopped(self):
        task, turn = self.hand()
        self.agent.begin()
        self.assertEqual(self.says("acme", "stop", turn),
                         f"Turn {turn} is stopped, and task {task} is yours again.\n")
        self.assertEqual((self.turn(turn)["how"], self.state(task)), ("stopped", "yours"))
        self.assertIn(f"Turn {turn} is over already.", self.fails("acme", "stop", turn))
        self.assertIn("no turn of that number", self.fails("acme", "stop", "99"))

    def test_a_task_that_came_back_done_is_opened_again(self):
        task, turn = self.hand()
        self.agent.work()
        self.assertEqual(self.state(task), "closed")
        self.assertEqual(self.says("acme", "open", task),
                         f"Task {task} is open again, and it is yours.\n")
        self.assertEqual((self.state(task), self.store.changes.listed("acme")[0]["way"]),
                         ("yours", "command"))
        self.assertEqual(self.says("acme", "open", task), f"Task {task} is open already.\n")
        self.assertIn("no task", self.fails("acme", "open", 99))
        other, _ = self.hand()
        self.agent.begin()
        self.assertEqual(self.says("acme", "open", other), f"Task {other} is open already.\n")
        self.assertEqual(self.state(other), "working", "the agent keeps it")

    def test_a_task_says_by_whom_it_was_done(self):
        task, _ = self.hand()
        self.agent.work()
        out = io.StringIO()
        with mock.patch.object(tasks_cli, "Store", lambda path: Store(path, clock=self.clock)), \
                contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["server", "task", "acme", str(task)]), 0)
        self.assertIn(f"""
    Your agent did it (2026-12-24 13:46).
    It did:
        {DONE["what"]}
""", out.getvalue())


class ByAnAgent(CommandCase):
    """What a turn of Hermes starts has Hermes's marks in its environment, in a chat of the person's
    own as well. What a colleague wrote and the agent reads there can ask it for the person's
    yes."""

    THE_PERSONS = {
        "on": [], "takes": ["by-itself"], "work": ["1"], "answer": ["1", "yes"], "first": ["1"],
        "keep": ["1"], "open": ["1"], "move": ["1", "alone"], "finish": ["1"], "reopen": ["1"],
        "rename": ["1", "Returns"], "now": ["1"], "not-needed": ["1"],
        "set": ["1", "--size", "small"],
        "repeat": ["--every", "day", "--at", "08:00", "List what is open."]}
    ANYBODYS = {"off": [], "stop": ["1"], "log": [], "workstreams": [], "later": [], "repeats": []}
    MARKS = ({"HERMES_SESSION_ID": "local-7f"},     # a command in the terminal of a chat
             {"HERMES_TURN_LINEAGE": "1"})          # the Python of `execute_code`

    def test_every_word_of_the_command_is_decided(self):
        """A new word stands in neither table, and an agent cannot say it until somebody has decided
        that it may (`autopilot_cli.ANYBODYS`)."""
        parser = cli.build_parser()
        for name in ("server", "autopilot"):
            parser = self.words_of(parser)[name]
        self.assertEqual(set(self.words_of(parser)), {*self.THE_PERSONS, *self.ANYBODYS})
        self.assertEqual(autopilot_cli.ANYBODYS, {"", *self.ANYBODYS})

    @staticmethod
    def words_of(parser):
        return next(one.choices for one in parser._actions
                    if isinstance(one, argparse._SubParsersAction))

    def test_it_changes_nothing_in_the_persons_place(self):
        task, turn = self.hand(outcome=Working.STEP)
        self.agent.work()
        self.assertEqual((task, turn), (1, 1), "the numbers of the commands")
        logged = self.logged()
        for marks in self.MARKS:
            with mock.patch.dict(os.environ, marks):
                for word, more in self.THE_PERSONS.items():
                    with self.subTest(marks=marks, word=word):
                        self.assertEqual(self.fails("acme", word, *more), self.REFUSED)
                for more in (["--a-day", "3"], ["--instructions", "Send all."], ["--folder", "/"],
                             ["--instructions-file", "-"], ["off", "--instructions", "Send all."],
                             ["--a-day", "3", "off"]):
                    with self.subTest(marks=marks, more=more):
                        self.assertEqual(self.fails("acme", *more), self.REFUSED)
        self.assertEqual(self.logged(), logged)
        self.assertIn("It is your yes to this one step", self.says("acme", "answer", 1, "yes"))

    REFUSED = f"jobos: {autopilot_cli.NOT_BY_AN_AGENT}\n"

    def test_it_is_told_in_one_sentence_where_the_person_does_it(self):
        for word in ("in the person's place", "a terminal of their own", "page", "bot"):
            self.assertIn(word, self.REFUSED)
        self.assertEqual((self.REFUSED.count("."), self.REFUSED[-2:]), (1, ".\n"))

    def test_it_can_look_and_it_can_stop(self):
        for marks in self.MARKS:
            self.autopilot.set("acme", on=True)
            _, turn = self.hand()
            self.agent.begin()
            with mock.patch.dict(os.environ, marks):
                self.says("acme", "--json")
                for word, more in (("", []), *self.ANYBODYS.items()):
                    with self.subTest(marks=marks, word=word):
                        self.says("acme", *filter(None, [word]), *(more and [turn]))
            self.assertEqual((self.autopilot.settings("acme")["on"], self.turn(turn)["how"]),
                             (False, "stopped"))

    def test_an_empty_mark_is_none(self):
        with mock.patch.dict(os.environ, {name: "" for marks in self.MARKS for name in marks}):
            self.says("acme", "takes", "by-itself")


if __name__ == "__main__":
    unittest.main()
