"""Hermes in the background after a yes to the question about the records: which command of Hermes
is run for it, what is said of how it ended, and where nothing is run."""

import contextlib
import io
import json
import os
import subprocess
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from jobos import hermes, hermes_records
from tests import test_hermes_install_records as records
from tests.test_hermes_install import as_on

RUN = ["-p", "default", "gateway", "install", "--start-now", "--start-on-login"]
"""The command as Hermes is given it. The two options answer what it would ask."""

BEGINS = ("Hermes starts in the background now, by its own command `hermes -p default gateway "
          "install`:")
ANSWER = ("If it asks whether to open the UAC prompt, press Enter: that is a no, and Hermes needs "
          "no administrator for this.")
"""What stands under it on Windows."""

RUNS = "Hermes runs in the background now, and starts by itself after each login."
NOTICE = " macOS shows one notice about it, which names \"osascript\": that is Hermes."
"""What stands behind it on macOS."""

WITH_THE_CHAT = ("Hermes runs in the background now for as long as a chat is open in it, and for "
                 "good from your next login on.")
FAILED = ("Hermes does not run in the background: its command did not end well, and what it said "
          "last stands above. What you chose stays, and the records come once it runs. This tries "
          "it again: hermes -p default gateway install")
NOT_YET = ("Hermes does not run in the background yet, and the records come once it does. This "
           "starts it: hermes -p default gateway start")
STARTS = "Hermes is starting. The first time that can take a minute."


class AfterAYes(records.Records):
    """The whole command at a terminal, with a stand-in for Hermes whose gateway looks at the
    scheduled jobs of each agent as soon as it is started."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(hermes, "in_terminal", self.run_quietly))

    @staticmethod
    def run_quietly(command):
        """What Hermes prints is not for the terminal of the tests."""
        return subprocess.run(command, capture_output=True).returncode

    def looks(self, home=None, writer=os.getpid()):
        """Have a scheduler of Hermes look at the jobs of the agent. The process of these tests is
        the one that writes so."""
        cron = (home or self.root) / "cron"
        cron.mkdir(exist_ok=True)
        (cron / "ticker_heartbeat").write_text(f"{time.time()} {writer}", encoding="utf-8")

    def noted(self, home=None, *words):
        """Have Hermes note the gateway that runs, with the words with which it was started. The
        process of these tests is the gateway here."""
        noted = {"pid": os.getpid(), "argv": ["gateway", "run", *words]}
        ((home or self.root) / "gateway.pid").write_text(json.dumps(noted), encoding="utf-8")

    def runs(self):
        """How often the gateway was started, and what Hermes was asked to do before."""
        calls = self.calls()
        return calls.count(RUN), calls[:calls.index(RUN)] if RUN in calls else calls

    def test_hermes_starts_once_the_plugin_is_on_with_what_was_chosen(self):
        """As on each system. The other tests of an install have the words of Linux."""
        for system, begins, runs in (("linux", [BEGINS], RUNS), ("darwin", [BEGINS], RUNS + NOTICE),
                                     ("win32", [BEGINS, ANSWER], RUNS)):
            with self.subTest(system=system), as_on(system):
                (self.root / "set.json").unlink(missing_ok=True)
                (self.root / "calls.json").unlink(missing_ok=True)
                printed = self.at_a_terminal(answers=["1"])
                count, before = self.runs()
                self.assertEqual((count, before[-1]), (1, ["plugins", "enable", "jobos"]))
                self.assertEqual(self.kept(), (True, "local"))
                self.assertEqual(printed[-5 - len(begins):], [
                    *begins, "", "", records.Question.WRITES, records.Question.CHANGES, runs])

    def test_it_is_the_gateway_of_all_agents_that_starts_for_one_with_a_name_too(self):
        printed = self.at_a_terminal("--profile", "acme-agent", answers=["1"])
        self.assertEqual((self.runs()[0], printed[-1]), (1, RUNS))

    def test_where_one_runs_already_none_is_started_and_the_question_says_so(self):
        self.looks()
        self.noted()
        printed = self.at_a_terminal(answers=["1"])
        self.assertEqual(self.runs()[0], 0)
        self.assertEqual(printed[-2:], [records.Question.WRITES, records.Question.CHANGES])
        self.assertIn(" They come only while Hermes runs in the background, as it does now.",
                      "\n".join(printed))

    def test_what_hermes_has_not_noted_as_a_gateway_does_not_count(self):
        """One that has ended a moment ago is noted no more, and what it wrote last is still young.
        Hermes's desktop application looks at the jobs too, for as long as it is open."""
        self.lists({})
        for name, writer in (("ended", self.gone()), ("open", os.getpid())):
            with self.subTest(name=name):
                self.looks(writer=writer)
                (self.root / "set.json").unlink(missing_ok=True)
                (self.root / "calls.json").unlink(missing_ok=True)
                printed = self.at_a_terminal(answers=["1"])
                self.assertEqual((self.runs()[0], printed[-1]), (1, RUNS))
                self.assertIn("After a yes Hermes runs in the background, now and after each "
                              "login.", "\n".join(printed))

    def test_one_that_does_not_look_at_the_jobs_does_not_count(self):
        """As one that was started a moment ago. The command changes nothing for it."""
        self.noted()
        self.assertEqual((self.at_a_terminal(answers=["1"])[-1], self.runs()[0]), (RUNS, 1))

    @staticmethod
    def gone():
        """The number of a process that has ended."""
        with subprocess.Popen([sys.executable, "-S", "-c", ""]) as ended:
            pass
        return ended.pid

    def test_what_one_wrote_that_has_ended_is_not_taken_for_the_new_one(self):
        """The command can end well without anything having started. An older Hermes does not say
        which process wrote it."""
        for writer, says in ((self.gone(), NOT_YET), ("", RUNS)):
            with self.subTest(says=says):
                self.looks(writer=writer)
                (self.root / "set.json").unlink(missing_ok=True)
                with mock.patch.object(hermes, "in_terminal", lambda command: 0), \
                        mock.patch.object(hermes_records, "STARTS_WITHIN", 0):
                    self.assertEqual(self.at_a_terminal(answers=["1"])[-1], says)

    def test_one_that_a_chat_has_started_does_not_count_because_it_ends_by_itself(self):
        """Hermes notes the words with which a gateway was started. The process of these tests is
        the gateway here."""
        self.lists({})
        for words, count in ((["gateway", "run", "--quiet", "--idle-exit"], 1),
                             (["gateway", "run"], 0), (None, 0)):
            with self.subTest(words=words):
                self.looks()
                noted = {"pid": os.getpid(), "argv": words}
                (self.root / "gateway.pid").write_text(json.dumps(noted), encoding="utf-8")
                (self.root / "set.json").unlink(missing_ok=True)
                (self.root / "calls.json").unlink(missing_ok=True)
                printed = self.at_a_terminal(answers=["1"])
                self.assertEqual((self.runs()[0], printed[-1]),
                                 (count, RUNS if count else records.Question.CHANGES))
                self.assertEqual(count, "\n".join(printed).count(
                    "After a yes Hermes runs in the background, now and after each login."))

    def test_one_that_stays_is_enough_beside_one_for_a_chat(self):
        """An agent with a name can have a gateway of its own beside the one for all agents."""
        home = self.root / "profiles" / "acme-agent"
        self.looks(home)
        chat = ["--quiet", "--idle-exit"]
        for of_all, own, stays in ((chat, [], True), ([], chat, True), (chat, chat, False)):
            with self.subTest(of_all=of_all, own=own):
                self.noted(self.root, *of_all)
                self.noted(home, *own)
                self.assertEqual(hermes.runs_in_background(
                    {"home": str(home), "profile": "acme-agent"}), stays)

    def test_that_no_account_is_there_is_said_once(self):
        """In the question where it is asked and Hermes tells it, and otherwise in the last line."""
        self.lists({})
        self.answers_with("auto")
        (self.root / "model.json").write_text(json.dumps({"provider": "auto", "default": "m"}))
        key = "openrouter (1 credentials):\n  #1  A_KEY api_key id=1 priority=0 env\n"
        for stored, words, answers, asked in (
                ("", (), ["1"], True), ("", (), ["2"], True), (key, (), ["1"], False),
                ("", ("--records", "on"), [], False)):
            with self.subTest(stored=stored, words=words, answers=answers):
                (self.root / "auth_list.txt").write_text(stored)
                (self.root / "set.json").unlink(missing_ok=True)
                printed = self.at_a_terminal(*words, answers=answers)
                self.assertEqual("\n".join(printed).count("jobos hermes sign-in"), 1)
                self.assertEqual([number for number, line in enumerate(printed)
                                  if "before `jobos hermes sign-in`" in line] != [], asked)
                self.assertEqual(printed[-1].endswith(": jobos hermes sign-in"), not asked)

    def test_the_question_names_the_sign_in_of_an_agent_with_a_name(self):
        home = self.root / "profiles" / "acme-agent"
        self.answers_with("auto", "acme-agent")
        (home / "auth_list.txt").write_text("")
        self.assertIn("before `jobos hermes sign-in --profile acme-agent`.", "\n".join(
            self.at_a_terminal("--profile", "acme-agent", answers=[""])))

    def test_without_a_yes_none_is_started(self):
        self.lists({})
        for answer in (EOFError(), "2"):
            with self.subTest(answer=answer):
                self.at_a_terminal(answers=[answer])
                self.assertEqual(self.runs()[0], 0)
        self.at_a_terminal("--records", "on", "--evening", "18:30")
        self.at_a_terminal()        # which asks nothing, because the records are on now
        self.assertEqual(self.runs()[0], 0)

    def test_a_command_that_ends_badly_leaves_what_was_chosen_and_is_named(self):
        """At once: no gateway is waited for."""
        own = SimpleNamespace(sleep=self.fail, monotonic=lambda: 0.0)
        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "gateway install"}), \
                mock.patch.object(hermes_records, "time", own):
            printed = self.at_a_terminal(answers=["1"])
        self.assertEqual((self.kept(), self.set_to()["evening"]), ((True, "local"), "18:30"))
        self.assertEqual(printed[-3:], [records.Question.WRITES, records.Question.CHANGES, FAILED])

    def test_a_command_that_ends_well_and_starts_nothing_is_not_taken_for_one_that_runs(self):
        """As in a container, or where the service was stopped by hand on macOS."""
        with mock.patch.object(hermes, "in_terminal", lambda command: 0), \
                mock.patch.object(hermes_records, "STARTS_WITHIN", 0):
            printed = self.at_a_terminal(answers=["1"])
        self.assertEqual(printed[-3:], [records.Question.WRITES, records.Question.CHANGES, NOT_YET])

    def test_the_scheduler_is_waited_for(self):
        """The command ends before the gateway has read the scheduled jobs, and what the one before
        it wrote is still young. The clock moves only while it is waited, and it is the module's
        alone: Python's `subprocess` sleeps too."""
        for comes, says in ((2, RUNS), (89, RUNS), (91, NOT_YET)):
            with self.subTest(comes=comes):
                clock = [100.0]

                def sleep(seconds):
                    clock[0] += seconds
                    if clock[0] >= 100 + comes:
                        self.looks()

                self.looks(writer=self.gone())
                (self.root / "set.json").unlink(missing_ok=True)
                own = SimpleNamespace(sleep=sleep, monotonic=lambda: clock[0])
                with mock.patch.object(hermes, "in_terminal", lambda command: 0), \
                        mock.patch.object(hermes_records, "time", own):
                    printed = self.at_a_terminal(answers=["1"])
                self.assertEqual(printed[-1], says)
                self.assertLessEqual(clock[0], 191)
                self.assertEqual(printed.count(STARTS), comes > 5, "once, and not in a moment")


class TheCommand(records.Direct):
    """One that is installed and was stopped is started by the same command as a new one, but not
    on macOS. There Hermes answers that it is installed, and its other command starts it."""

    def setUp(self):
        super().setUp()
        self.launched = self.home / "launched.plist"
        self.enterContext(mock.patch.object(hermes, "LAUNCHED", self.launched))

    def runs(self, system):
        """What Hermes is asked to do after a yes on this system."""
        ran = []
        self.question("1")
        with mock.patch.object(hermes, "in_terminal", lambda command: ran.append(command) or 1), \
                contextlib.redirect_stdout(io.StringIO()) as printed:
            self.made.start(["hermes"], self.home, system)
        [words] = ran
        self.assertIn(f"`hermes {' '.join(words[1:5])}`:", printed.getvalue())
        self.assertTrue(self.made.started.endswith(f": hermes {' '.join(words[1:5])}"))
        return words[1:]

    def test_after_a_yes(self):
        for system in ("darwin", "linux", "win32"):
            with self.subTest(system=system):
                self.launched.unlink(missing_ok=True)
                self.assertEqual(self.runs(system), RUN)
                self.launched.touch()
                self.assertEqual(self.runs(system), RUN if system != "darwin" else
                                 ["-p", "default", "gateway", "start"])

    def test_what_macos_shows_then_is_told_where_it_comes(self):
        """Once, when the gateway is installed, and by the name of a program that says nothing."""
        for system, there, tells in (("darwin", False, True), ("darwin", True, False),
                                     ("linux", False, False), ("win32", False, False)):
            with self.subTest(system=system, there=there):
                self.launched.unlink(missing_ok=True)
                if there:
                    self.launched.touch()
                self.question("1")
                with mock.patch.object(hermes, "in_terminal", lambda command: self.looks() or 0), \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.made.start(["hermes"], self.home, system)
                self.assertEqual(self.made.started, RUNS + (NOTICE if tells else ""))
                (self.home / "cron" / "ticker_heartbeat").unlink()

    def test_it_is_named_wherever_no_gateway_runs(self):
        for words, does in (("gateway install", "has one start by itself"),
                            ("gateway start", "starts the one that is installed")):
            with self.subTest(words=words), \
                    mock.patch.object(hermes, "brings_gateway", return_value=words):
                self.assertTrue(hermes_records.no_gateway(True, False).endswith(
                    f" runs its scheduled jobs. `hermes -p default {words}` {does}."))


class OnWindows(records.Direct):
    def test_a_gateway_of_a_chat_ends_with_it_where_no_job_is_scheduled(self):
        """Hermes starts no other one beside it there. It goes on while a job is scheduled, and the
        daily pass is one."""
        chat = ["gateway", "run", "--idle-exit"]
        for system, day, words, says in (
                ("win32", "off", chat, WITH_THE_CHAT), ("win32", None, chat, RUNS),
                ("win32", "off", ["gateway", "run"], RUNS), ("win32", "off", None, RUNS),
                ("linux", "off", chat, RUNS)):
            with self.subTest(system=system, day=day, words=words):
                self.question("1", evening=day)
                self.looks()
                noted = {"pid": os.getpid(), "argv": words} if words else {}
                (self.home / "gateway.pid").write_text(json.dumps(noted), encoding="utf-8")
                with mock.patch.object(hermes, "in_terminal", lambda command: 0), \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.made.start(["hermes"], self.home, system)
                self.assertEqual(self.made.started, says)

    def test_one_that_was_set_before_is_a_pass_as_well(self):
        for day, option, says in (("18:30", None, RUNS), ("", None, WITH_THE_CHAT),
                                  ("18:30", "off", WITH_THE_CHAT)):
            with self.subTest(day=day, option=option):
                self.question("1", had={"evening": day}, evening=option)
                self.looks()
                (self.home / "gateway.pid").write_text(json.dumps(
                    {"pid": os.getpid(), "argv": ["gateway", "run", "--idle-exit"]}))
                with mock.patch.object(hermes, "in_terminal", lambda command: 0), \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.made.start(["hermes"], self.home, "win32")
                self.assertEqual(self.made.started, says)

    def test_it_says_which_answer_hermes_needs(self):
        """There Hermes asks for the rights of an administrator, and goes on without them."""
        for system, there in (("win32", True), ("linux", False), ("darwin", False)):
            with self.subTest(system=system):
                self.question("1")
                printed = io.StringIO()
                with mock.patch.object(hermes, "in_terminal", lambda command: 1), \
                        contextlib.redirect_stdout(printed):
                    self.made.start(["hermes"], self.home, system)
                self.assertEqual(printed.getvalue().splitlines(), [
                    BEGINS, *([ANSWER] if there else []), "", ""])


if __name__ == "__main__":
    unittest.main()
