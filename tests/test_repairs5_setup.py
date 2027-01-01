"""`jobos setup` where the entry of a role is installed and the role does not run.

The computer is that of `tests/test_setup.py`: a temporary JOBOS_HOME, a real server in a
thread, a recorder that is its status file, and a stand-in for starting a role at login.
"""

import contextlib
import io
import os
import shutil
import sys
import types
import unittest
from unittest import mock

import jobos
from jobos import hermes, setup, words
from jobos.client import pairing
from tests import test_setup as stand_ins

NOW = stand_ins.NOW
INSTALLED = "The stand-in's entry is installed: the role starts when you log in."
KEPT = ("the settings file of the role is refused\nThe role starts once the file is corrected, "
        "at the next login or with the stand-in's command again.")
ENDED = "the role ended right after its start. Its words are where the stand-in keeps them."


class StartsAndSaysThatItEnded(stand_ins.Starts):
    """A stand-in that starts the role as the system would, and says that it has ended: as
    of a role that takes longer to say that it runs than it was looked for."""

    def start(self, role):
        super().start(role)
        raise setup.NotRunning(INSTALLED, ENDED, True)


class ARoleThatItsSettingsKeepFromStarting(stand_ins.Computer):
    def test_without_the_server_the_setup_ends_and_waits_for_nothing(self):
        self.starts.refuses["server"] = setup.NotRunning(INSTALLED, KEPT, False)
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual(code, 1)
        self.assertIn(INSTALLED, out.splitlines())
        self.assertEqual(err.splitlines(), [
            "jobos: the settings file of the role is refused",
            "The role starts once the file is corrected, at the next login or with the "
            "stand-in's command again.",
            "jobos: the setup cannot go on without the server. Run `jobos setup` again once "
            "the file is corrected."])
        self.assertEqual(self.clock.now, NOW, "a server that was not started was waited for")
        self.assertEqual(self.starts.roles, ["server"])
        self.assertIsNone(pairing.load(self.dirs))
        # The entry is installed. A server in a terminal beside it would be a second one
        # at the next login.
        self.assertNotIn("jobos server run", out + err)
        self.assertNotIn("Waiting for the server", out)

    def test_without_the_recorder_the_setup_goes_on_and_says_that_the_entry_is_there(self):
        self.starts.refuses["client"] = setup.NotRunning(INSTALLED, KEPT, False)
        code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual(code, 0, "the computer is paired")
        self.assertIsNotNone(pairing.load(self.dirs))
        self.assertEqual(err.splitlines(), [
            "jobos: the settings file of the role is refused",
            "The role starts once the file is corrected, at the next login or with the "
            "stand-in's command again."])
        self.assertInOrder(out, [
            INSTALLED, "The recorder has not run yet. Start it with: jobos client autostart on",
            "The JobOS server starts at every login.", "The recorder starts at every login."])
        self.assertNotIn("    jobos client run", out)
        self.assertNotIn("Nothing starts it at login", out)

    def test_a_question_that_was_answered_is_followed_by_the_same_sentences(self):
        self.starts.refuses["server"] = setup.NotRunning(INSTALLED, KEPT, False)
        code, out, err = self.first_run(["On this computer", "Acme Ltd", None])
        self.assertEqual(code, 1)
        self.assertInOrder(out, ["Start the JobOS server now and at every login?", INSTALLED])
        self.assertIn("jobos: the settings file of the role is refused", err)


class ARoleThatEndedRightAfterItsStart(stand_ins.Computer):
    """The entry is installed and the role was started. Whether it runs by now is what the
    setup's own wait finds out, as after every start."""

    def test_a_server_that_does_not_answer_ends_the_setup_after_the_wait(self):
        self.starts.refuses["server"] = setup.NotRunning(INSTALLED, ENDED, True)
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual(code, 1)
        self.assertInOrder(out, [INSTALLED, "Waiting for the server to answer"])
        self.assertEqual(err.splitlines(), [
            f"jobos: {ENDED}",
            f"jobos: the server was started and does not answer at {self.url}. `jobos server "
            "run` in a terminal shows what keeps it; then run `jobos setup` again."])
        self.assertEqual(self.clock.now, NOW + setup.WAIT_SECONDS)
        self.assertNotIn("    jobos server run", out)

    def test_a_server_that_answers_by_then_is_paired_with(self):
        self.starts = StartsAndSaysThatItEnded(self)
        code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual(code, 0)
        self.assertIsNotNone(pairing.load(self.dirs))
        self.assertEqual(err.splitlines(), [f"jobos: {ENDED}"] * 2, "once for each role")
        self.assertInOrder(out, [
            INSTALLED, "This computer is paired for Acme Ltd: ", INSTALLED,
            "The recorder is recording the screen and the sound.",
            "The JobOS server starts at every login.", "The recorder starts at every login."])

    def test_a_recorder_that_does_not_come_up_is_said_not_to_run_and_the_setup_ends_well(self):
        self.starts.refuses["client"] = setup.NotRunning(INSTALLED, ENDED, True)
        code, out, err = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((code, err.splitlines()), (0, [f"jobos: {ENDED}"]))
        self.assertInOrder(out, [
            INSTALLED, "Waiting for the recorder to record.",
            "The client ended right after its start, says the stand-in.",
            "The recorder starts at every login."])
        self.assertNotIn("Start it with", out)
        self.assertNotIn("    jobos client run", out)


ALREADY = "The recorder runs, and it starts at every login already."
ASKS = "Start the recorder now and at every login?"


class ARecorderThatStartsAtLoginAlready(stand_ins.Computer):
    """The server of these tests runs, so that the setup asks nothing about it."""

    def setUp(self):
        super().setUp()
        self.serve()

    def test_the_setup_does_not_ask_and_says_so_in_one_sentence(self):
        self.recorder()
        self.starts.entries.add("client")
        code, out, err = self.first_run(job="Acme Ltd", wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.person.questions, [])
        self.assertEqual((self.starts.roles, self.starts.asked), ([], ["client", "client"]),
                         "the system is asked for the sentence and for the one at the end")
        self.assertInOrder(out, ["This computer is paired for Acme Ltd: ", ALREADY,
                                 "The recorder is recording the screen and the sound.",
                                 "The recorder starts at every login."])
        for other in ("is already installed", "The recorder runs already.",
                      "The recorder ran already", "Starting the recorder"):
            self.assertNotIn(other, out)
        self.assertEqual(self.clock.now, NOW, "a recorder that records is not waited for")

    def test_nobody_has_to_be_there_to_answer(self):
        self.recorder()
        self.starts.entries.add("client")
        for options in ({"yes": True}, {"terminal": False}):
            with self.subTest(options):
                pairing.clear(self.dirs)
                code, out, err = self.first_run(job="Acme Ltd", wait=False, **options)
                self.assertEqual((code, err), (0, ""))
                self.assertIn(ALREADY, out)
                self.assertEqual(self.starts.roles, [])

    def test_a_recorder_that_does_not_run_is_asked_about_and_started_as_before(self):
        self.starts.entries.add("client")
        code, out, err = self.first_run([None], job="Acme Ltd", wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.person.questions, [ASKS])
        self.assertEqual((self.starts.roles, self.starts.asked), (["client"], ["client"]),
                         "the system is asked about the entry at the end, and before that only "
                         "beside a recorder that runs")
        self.assertNotIn(ALREADY, out)

    def test_a_recorder_that_runs_without_the_entry_is_asked_about_as_before(self):
        self.recorder()
        code, out, err = self.first_run(["No"], job="Acme Ltd", wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.person.questions, [ASKS])
        self.assertInOrder(out, ["The recorder runs already.", "The recorder ran already"])
        self.assertNotIn(ALREADY, out)

    def test_a_recorder_whose_entry_is_switched_off_is_asked_about(self):
        self.recorder()
        self.starts.entries.add("client")
        self.starts.switched_off.add("client")
        for options, questions in (({}, [ASKS]), ({"yes": True}, [])):
            with self.subTest(options):
                pairing.clear(self.dirs)
                self.starts.roles.clear()
                code, out, err = self.first_run([None] * len(questions), job="Acme Ltd",
                                                wait=False, **options)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(self.person.questions, questions)
                self.assertEqual(self.starts.roles, ["client"])
                self.assertNotIn(ALREADY, out)
                self.assertNotIn("The recorder starts at every login.", out)

    def test_an_entry_that_stays_switched_off_is_not_said_to_start_the_recorder(self):
        """As on a Mac, where the person alone can switch it on, and `on` has said so."""
        self.starts.switched_off.add("client")
        code, out, err = self.first_run([None], job="Acme Ltd", wait=False)
        self.assertEqual((code, err, self.starts.roles), (0, "", ["client"]))
        self.assertInOrder(out, ["The client is started", "What you may need afterward:"])
        self.assertNotIn("The recorder starts at every login.", out)

    def test_a_setup_that_is_to_install_no_entry_does_not_ask_the_system_about_one(self):
        self.recorder()
        self.starts.entries.add("client")
        code, out, err = self.first_run(job="Acme Ltd", autostart=False, wait=False)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.starts.asked, [])
        self.assertInOrder(out, ["The recorder runs already.", "The recorder ran already"])
        self.assertNotIn(ALREADY, out)


class AComputerThatIsPairedAlready(stand_ins.Computer):
    LEAVE = ("There is nothing to set up. `jobos client status` says what the recorder is "
             "doing, and `jobos client leave` ends this pairing first where this computer is "
             "to record for another server.")
    AS_BEFORE = ("There is nothing to set up. `jobos client status` says what the recorder "
                 "is doing.")

    def setUp(self):
        super().setUp()
        self.serve()
        self.recorder()
        self.assertEqual(self.first_run(job="Acme Ltd", yes=True, wait=False)[0], 0)
        self.starts.entries.add("server")       # the setup found one that ran, and made no entry
        # It has what reads the words, and an agent. What is said where they are missing is in
        # `tests/test_setup_again.py`.
        self.enterContext(mock.patch.object(words, "stands", lambda *_: []))
        self.enterContext(mock.patch.object(hermes, "known_agents", lambda _dirs: [
            {"home": "/home/ada/.hermes", "profile": None, "job": "acme-ltd"}]))

    def test_a_join_is_told_what_ends_the_pairing_first(self):
        code, out, err = self.first_run(join="http://192.0.2.10:8760 AAAA-AAAA-AAAA")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines()[-1], self.LEAVE)

    def test_a_setup_that_names_no_other_server_and_no_other_job_says_what_it_said(self):
        for options in ({}, {"job": "Acme Ltd", "yes": True}):
            with self.subTest(options):
                code, out, err = self.first_run(**options)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(out.splitlines()[-1], self.AS_BEFORE)

    # The server of this computer has stopped, or was started by hand and is gone since a restart.
    # What the recorder makes then stays on the computer, and its icon says that it records.

    GONE = ("The JobOS server of this computer does not answer. What is recorded waits until it "
            "does.")

    def the_server_stops(self):
        self.served = False
        self.starts.roles.clear()

    def comes_back(self):
        self.served = True

    def test_its_own_server_that_does_not_answer_is_started_as_in_a_first_run(self):
        for state, options, answers in (("running", {"yes": True}, []),
                                        ("stopped", {"terminal": False}, []),
                                        ("running", {}, ["Yes"]), ("stopped", {}, ["Yes", "Yes"])):
            with self.subTest(recorder=state, options=options), \
                    mock.patch.object(self, "serve", self.comes_back):
                self.the_server_stops()
                self.recorder(state=state)
                code, out, err = self.first_run(answers, **options)
                self.assertEqual((code, err), (0, ""))
                self.assertInOrder(out, [self.GONE, "The server is started and starts at every "
                                                    "login, says the stand-in."])
                self.assertEqual(self.starts.roles,
                                 ["server", *(["client"] if state == "stopped" else [])])

    def test_a_server_that_does_not_come_back_is_no_success(self):
        self.the_server_stops()
        self.starts.forgets.add("server")
        code, out, err = self.first_run(yes=True)
        self.assertEqual((code, self.starts.roles), (1, ["server"]))
        self.assertIn("the server was started and does not answer", err)
        self.assertNotIn("There is nothing", out)

    def test_who_wants_to_leave_is_not_asked_about_the_server_either(self):
        self.the_server_stops()
        code, out, err = self.first_run(join="http://192.0.2.10:8760 AAAA-AAAA-AAAA")
        self.assertEqual((code, err, out.splitlines()[-1]), (0, "", self.LEAVE))
        self.assertNotIn(self.GONE, out)
        self.assertEqual(self.starts.roles, [])

    # The person switches the recorder's entry off in the settings of Windows or of macOS while
    # the recorder runs. Nothing shows that before the day on which nothing is recorded.

    OFF = ("The recorder runs, but the next login does not start it: its entry is switched off in "
           "the system's settings.")
    BY_COMMAND = " `jobos client autostart on` switches it on, or says where you do that."
    NOTHING_ELSE = AS_BEFORE.replace("nothing", "nothing else")

    def switch_off(self):
        self.starts.switched_off.add("client")
        self.starts.roles.clear()
        self.starts.asked.clear()

    def test_the_person_is_asked_about_an_entry_that_is_switched_off(self):
        self.switch_off()
        for answer, started in (("Yes", ["client"]), ("No", [])):
            with self.subTest(answer):
                self.starts.roles.clear()
                code, out, err = self.first_run([answer])
                self.assertEqual((code, err, self.starts.roles), (0, "", started))
                self.assertInOrder(out, [f"{self.OFF}\n", "Start the recorder now and at every "
                                         "login?", self.NOTHING_ELSE])
                self.assertEqual("The recorder runs already." in out, answer == "No")
                self.assertEqual(out.splitlines()[-1], self.NOTHING_ELSE)

    def test_where_nobody_is_asked_it_stays_off_and_the_command_is_named(self):
        self.switch_off()
        for options in ({"yes": True}, {"terminal": False}):
            with self.subTest(options):
                code, out, err = self.first_run(**options)
                self.assertEqual((code, err, self.starts.roles), (0, "", []))
                self.assertEqual(out.splitlines()[-2:],
                                 [self.OFF + self.BY_COMMAND, self.NOTHING_ELSE])

    def test_a_recorder_that_the_question_has_ended_is_no_success(self):
        """An entry that an older JobOS wrote is written anew, which starts the recorder again."""
        self.switch_off()
        self.starts.refuses["client"] = setup.NotRunning("The entry is installed.", "It ended.",
                                                         True)
        with mock.patch.object(setup.Setup, "recorder_runs", side_effect=[True, True, False]):
            code, out, err = self.first_run(["Yes"])
        self.assertEqual((code, err), (1, "jobos: It ended.\n"))
        self.assertNotIn("to set up", out)

    def test_nobody_is_asked_who_has_no_entry_or_wants_none_or_wants_to_leave(self):
        self.switch_off()
        join = "http://192.0.2.10:8760 AAAA-AAAA-AAAA"
        named = self.AS_BEFORE.removeprefix("There is nothing to set up. ")
        for entries, options, last, asked in (
                ({"server"}, {}, named, ["client", "server", "client"]),
                ({"server", "client"}, {"autostart": False}, self.AS_BEFORE, []),
                ({"server", "client"}, {"join": join}, self.LEAVE, [])):
            with self.subTest(entries=entries, options=options):
                self.starts.entries = set(entries)
                self.starts.asked.clear()
                code, out, err = self.first_run(**options)
                self.assertEqual((code, err, self.person.questions), (0, "", []))
                self.assertEqual((out.splitlines()[-1], self.starts.asked), (last, asked))
                self.assertNotIn(self.OFF, out)


class TheQuestionForAJobsName(stand_ins.Computer):
    def test_a_job_is_a_customer_and_a_client_is_a_computer(self):
        """A client is a computer that records and delivers. Whom a person works for is
        a customer."""
        self.serve()
        self.recorder()
        code, out, err = self.first_run(["On this computer", "Acme Ltd", "No"], wait=False)
        self.assertEqual((code, err), (0, ""))
        [question] = [asked for asked in self.person.questions if "job" in asked]
        self.assertEqual(question, "What is the job called? A job is a customer, an employer "
                                   "or a project that should not mix with the others. Its "
                                   "name:")
        self.assertNotIn("client", question)


class TheRowOfTheWait(unittest.TestCase):
    """The terminal, with a window whose width the test says."""

    WAITS = "If this computer closed a recording at 10:20, it is on its way to the server."
    PICTURE = "This is your screen as it was recorded at 10:15:02: /tmp/acme-20260314.jpg"

    def setUp(self):
        self.columns = 80
        size = mock.patch.object(shutil, "get_terminal_size",
                                 lambda *fallback: os.terminal_size((self.columns, 24)))
        size.start()
        self.addCleanup(size.stop)

    def shown(self, out, *steps):
        """What a terminal has written after `steps`, each a method of the terminal and
        what it is given."""
        with contextlib.redirect_stdout(out):
            terminal = setup.Terminal()
            for step, text in steps:
                getattr(terminal, step)(text)
        return out.getvalue()

    def rows(self, written):
        """What a window shows of `written`, row by row: a carriage return takes the
        cursor to the start of its row, and what is written there replaces what was."""
        rows = []
        for line in written.split("\n"):
            row = ""
            for part in line.split("\r"):
                row = part + row[len(part):]
            rows.append(row.rstrip())
        return rows

    def test_what_is_said_after_the_wait_takes_the_row_of_the_waits_line(self):
        written = self.shown(stand_ins.Tty(), ("say", stand_ins.LEAVE), ("progress", self.WAITS),
                             ("say", self.PICTURE), ("say", "Done."))
        self.assertEqual(self.rows(written), [stand_ins.LEAVE, self.PICTURE, "Done.", ""])
        self.assertEqual(written, f"{stand_ins.LEAVE}\n\r{self.WAITS}\r{' ' * 79}\r"
                                  f"{self.PICTURE}\nDone.\n")

    def test_the_whole_row_is_cleared_as_far_as_a_line_may_reach(self):
        """A line that is said may be shorter than the one that waited. And a Ctrl-C that
        ends the wait is echoed by the terminal behind the line."""
        self.columns = 40
        written = self.shown(stand_ins.Tty(), ("progress", "a minute"), ("say", "Here."))
        self.assertEqual(written, "\ra minute\r" + " " * 39 + "\rHere.\n")
        echoed = written.replace("a minute", "a minute^C")
        self.assertEqual(self.rows(echoed), ["Here.", ""])

    def test_a_row_is_cleared_once(self):
        written = self.shown(stand_ins.Tty(), ("progress", "a minute"), ("say", "Here."),
                             ("say", "And more."))
        self.assertEqual(written.count("\r"), 3)
        self.assertTrue(written.endswith("\rHere.\nAnd more.\n"))

    def test_where_the_output_is_no_terminal_nothing_changes(self):
        written = self.shown(io.StringIO(), ("say", stand_ins.LEAVE), ("progress", self.WAITS),
                             ("say", self.PICTURE))
        self.assertEqual(written, f"{stand_ins.LEAVE}\n{self.PICTURE}\n")

    def test_a_line_that_follows_no_wait_is_said_as_it_is(self):
        self.assertEqual(self.shown(stand_ins.Tty(), ("say", "One."), ("say", "Two.")),
                         "One.\nTwo.\n")


class TheStarter(unittest.TestCase):
    """The setup's own way to start a role, against a stand-in for `jobos.autostart`."""

    def setUp(self):
        module = types.ModuleType("jobos.autostart")

        class Unsupported(Exception):
            pass

        class Failed(Exception):
            pass

        class NotRunning(Exception):
            def __init__(self, installed, said, started):
                super().__init__(said)
                self.installed, self.started = installed, started

        def on(role, asks):
            raise self.answer

        def status(role):
            if isinstance(self.answer, Exception):
                raise self.answer
            return {"installed": self.answer, "starts": self.starts, "running": True,
                    "how": f"the entry of {role}", "detail": "The stand-in says nothing."}

        module.Unsupported, module.Failed, module.NotRunning = Unsupported, Failed, NotRunning
        module.on, module.status = on, status
        self.module = module
        for patch in (mock.patch.dict(sys.modules, {"jobos.autostart": module}),
                      mock.patch.object(jobos, "autostart", module, create=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_an_entry_whose_role_does_not_run_is_raised_as_the_setup_knows_it(self):
        for said, started in ((KEPT, False), (ENDED, True)):
            with self.subTest(started=started):
                self.answer = self.module.NotRunning(INSTALLED, said, started)
                with self.assertRaises(setup.NotRunning) as raised:
                    setup.Starter().start("server")
                found = raised.exception
                self.assertEqual((found.installed, str(found)), (INSTALLED, said))
                self.assertIs(found.started, started)
                self.assertNotIsInstance(found, (setup.Failed, setup.Unsupported))

    def test_whether_the_entry_is_installed_is_what_the_status_says(self):
        for self.answer in (True, False):
            self.starts = not self.answer
            self.assertIs(setup.Starter().installed("client"), self.answer)
            self.assertIs(setup.Starter().starts_at_login("client"), self.starts)

    def test_a_system_that_cannot_be_asked_about_the_entry_reads_as_one_without_it(self):
        for self.answer in (self.module.Unsupported("No way."), self.module.Failed("No."),
                            PermissionError(13, "Permission denied")):
            with self.subTest(self.answer):
                self.assertIs(setup.Starter().installed("client"), False)
                self.assertIs(setup.Starter().starts_at_login("client"), False)

    def test_what_the_module_refuses_is_still_raised_as_a_refusal(self):
        for theirs, ours in ((self.module.Unsupported, setup.Unsupported),
                             (self.module.Failed, setup.Failed)):
            with self.subTest(ours):
                self.answer = theirs("A sentence that says why.")
                with self.assertRaises(ours):
                    setup.Starter().start("client")


if __name__ == "__main__":
    unittest.main()
