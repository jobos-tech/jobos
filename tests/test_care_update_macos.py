"""`jobos update` on a Mac whose helper application is built again: both roles run again before
macOS is asked about it, and a recorder that macOS keeps from the screen is never called up to date.

The Mac is the stand-in of `tests.test_macos_permissions`, which keeps for each build of the
application what a person allowed it, and the account with its roles is the one of
`tests.care_update_support`. The builds are signed ad hoc, so that macOS asks after each of them;
those with the certificate of the Mac are in `tests.test_macos_sign_build`.
"""

import contextlib
import io
import os
import sys
import unittest
from unittest import mock

from jobos import files, update
from jobos.client import cli as client_cli
from jobos.client import pairing
from jobos.client.recorder import macos, macos_build
from tests.care_update_support import NEW, OLD
from tests.test_care_update_finish import GOES_ON as FINISH
from tests.test_care_update_finish import PATH, Finishing
from tests.test_macos_permissions import (APPLICATION, GOES_ON, NO_RESTART, NOT_ASKED, Mac,
                                          on_a_stand_in_mac)

BOTH_ASKED = [[APPLICATION, "microphone"], [APPLICATION, "screen"]]

STAYS = ("The application JobOS, through which the recorder works, is built again now. Where it "
         "comes out different, macOS asks again whether JobOS may record, and nothing is recorded "
         "until somebody at this Mac has answered. So stay at the Mac until this command has "
         "ended.\n")

ALLOWED = ("macOS lets JobOS record the screen, the sound the Mac plays and the microphone.\n")

QUESTIONS = (
    "for the microphone (choose Allow), for the screen (choose Open System Settings, turn JobOS on "
    "in the list there and give the password of the account). Where macOS does not ask about the "
    "screen, as after a Deny, the list is open already: turn JobOS on in it. Two more windows can "
    "follow, and either can lie on top of the other. Where macOS says that JobOS \"is requesting "
    "to bypass the system private window picker\", choose Allow. Where it says that JobOS \"may "
    "not be able to record the contents of your screen until it is quit\", choose Later, because "
    "JobOS needs no new start")

NOTHING = ("jobos: nothing is recorded: the recorder runs, and macOS does not let it record the "
           "screen. ")

ANSWER = (
    f"{NOTHING}Somebody at the Mac has to answer macOS's questions about JobOS: {QUESTIONS}. The "
    "recording begins by itself a few seconds after the last answer. Where it does not, run `jobos "
    "client allow` at the Mac: macOS asks again then, or the list opens, as after a Deny. "
    f"{NO_RESTART}\n")
"""Where macOS has been asked just now and the command does not wait for the answers."""

ASK = f"{NOTHING}{GOES_ON} The recording begins by itself a few seconds later.\n"
"""Where it has asked nothing, and behind its wait: no list is open then. The microphone has its
answer here."""

ASK_BOTH = ASK.replace("\n", f" {NO_RESTART}\n")
"""The same while the microphone has none."""


class Killed(BaseException):
    """What the end of the command from outside is here, as by a tool that ends it."""


@on_a_stand_in_mac
class OnAMac(Finishing):
    """Both roles run by their entries, and an update has installed a JobOS whose application comes
    out different from the one that is there, which macOS lets record."""

    def setUp(self):
        super().setUp()
        self.system = "darwin"
        (self.tmp / "mac").mkdir()
        with mock.patch.dict(os.environ, {"PATH": PATH}):
            self.mac = Mac(self.tmp / "mac", self.home)
        os.environ.update(self.mac.environment(), STAND_IN_BUILD="the second build",
                          JOBOS_SIGN_IDENTITY="-")
        self.app = self.home / "Applications" / "JobOS.app"
        self.program = self.mac.install(self.app)
        self.terminal = True
        for patch in (mock.patch.object(macos_build, "_recorder_runs",
                                        lambda: "client" in self.roles),
                      mock.patch.object(client_cli, "_at_a_terminal", lambda: self.terminal),
                      mock.patch.object(client_cli, "_system", lambda: self.system)):
            patch.start()
            self.addCleanup(patch.stop)
        self.allow()
        self.updated()

    def allow(self):
        """What `jobos client allow` does, answered by the person at the Mac."""
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(client_cli._allow_macos({"app": str(self.program)}), 0)
        self.mac.change(asked=[], calls=[])

    def assert_both_run_and_nothing_is_left(self):
        self.assertEqual(self.roles, {"server": "entry", "client": "entry"})
        self.assertIsNone(self.journal())


class TheQuestion(OnAMac):
    def test_both_roles_run_again_before_macos_is_asked_and_the_update_is_done_by_then(self):
        ask, seen = macos.ask, []

        def asks(app, wait):
            seen.append((app, dict(self.roles), list(self.events), self.journal(),
                         files.read_json(self.dirs.state / "helper.json")))
            ask(app, wait)

        with mock.patch.object(macos, "ask", asks):
            out = self.finish()
        self.assertEqual(self.mac.kept["asked"], BOTH_ASKED)
        self.assertEqual(seen, [(str(self.program), {"server": "entry", "client": "entry"},
                                 ["end server", "end client", "start server", "start client"],
                                 None, update._built(self.program))])
        self.assertTrue(out.endswith(f"\n{client_cli._macos_asks({}, True)}\n{ALLOWED}"), out)

    def test_what_is_said_comes_in_the_order_in_which_it_happens(self):
        """The person is told to stay at the Mac while everything runs still."""
        said, end = [], update._Finish.end

        def ends(finish, role):
            said.append(sys.stdout.getvalue())
            end(finish, role)

        with mock.patch.object(update._Finish, "end", ends):
            out = self.finish()
        self.assertEqual(said[0], f"Installed: JobOS {NEW}, in the place of {OLD}.\n{STAYS}")
        at = [out.find(part) for part in (
            STAYS, "Building the JobOS helper application.", "It is a different build ",
            "The server and the recorder were started again ", "Up to date already: ",
            client_cli._macos_asks({}, True), ALLOWED)]
        self.assertNotIn(-1, at, out)
        self.assertEqual(at, sorted(at))
        self.assertIn(", and nothing is recorded until macOS has been answered).\n", out,
                      "the recorder runs, and that alone records nothing yet")

    def test_where_the_person_does_not_allow_it_the_last_words_are_that_nothing_is_recorded(self):
        self.mac.change(allows=[])
        code, out, err = self.run_command("--finish")
        self.assertEqual((code, err), (1, ASK))
        self.assertTrue(out.endswith(f"\n{client_cli._macos_asks({}, True)}\n"), out)
        self.assert_both_run_and_nothing_is_left()

    def test_a_microphone_that_has_its_answer_is_no_question_of_an_update(self):
        """The answer about the microphone stays where the build is signed as the one before it."""
        for answer, more in (("granted", ""), ("denied", f". {NOT_ASKED}")):
            for self.terminal in (True, False):
                with self.subTest(answer, terminal=self.terminal), \
                        mock.patch.object(macos, "ask"), \
                        mock.patch.object(macos, "allowed", lambda app, answer=answer: {
                            "screen": False, "microphone": answer}):
                    self.program.write_text("an older build\n", encoding="utf-8")
                    _, out, err = self.run_command("--finish")
                    asked = out if self.terminal else err
                    self.assertIn(f": {client_cli.MACOS_SCREEN}{more}. ".rstrip(), asked)
                    self.assertNotIn(client_cli.MACOS_MICROPHONE, out + err)
                    self.assertNotIn(NO_RESTART, err)

    def test_a_command_that_is_ended_while_it_waits_leaves_both_roles_running(self):
        with mock.patch.object(macos, "ask", side_effect=Killed), self.assertRaises(Killed):
            self.run_command("--finish")
        self.assert_both_run_and_nothing_is_left()

    def test_a_ctrl_c_ends_the_wait_and_the_answer_that_macos_has_by_then_counts(self):
        with mock.patch.object(macos, "ask", side_effect=KeyboardInterrupt):
            code, out, err = self.run_command("--finish")
        self.assertEqual((code, err), (1, ASK_BOTH))
        self.assertTrue(out.endswith(f"\n{client_cli._macos_asks({}, True)}\n\n"), out)
        self.assert_both_run_and_nothing_is_left()
        ask = macos.ask

        def leaves(app, wait):
            ask(app, wait)
            raise KeyboardInterrupt

        self.program.write_text("an older build\n", encoding="utf-8")
        with mock.patch.object(macos, "ask", leaves):
            self.assertTrue(self.finish().endswith(f"\n\n{ALLOWED}"))

    def test_an_application_that_macos_does_not_open_is_named_and_nothing_is_recorded(self):
        with mock.patch.object(macos, "ask", side_effect=OSError("The file does not exist.")):
            code, _, err = self.run_command("--finish")
        self.assertEqual((code, err), (1, (
            f"jobos: macOS did not open the helper application at {self.app}: The file does not "
            f"exist.\n{ASK_BOTH}")))

    def test_where_no_recorder_runs_that_is_not_said_of_one(self):
        self.ends("client")
        self.mac.change(allows=[])
        code, _, err = self.run_command("--finish")
        self.assertEqual((code, err), (
            1, f"{client_cli.MACOS_REFUSES.format('jobos client allow')}\n"))

    def test_a_step_that_failed_is_said_before_the_question_and_keeps_its_journal(self):
        self.mac.change(allows=[])
        self.falls.add("server")
        code, _, err = self.run_command("--finish")
        self.assertEqual(code, 1)
        self.assertTrue(err.endswith(f"{FINISH}{ASK}"), err)
        self.assertEqual(list(self.journal()["ends"]), ["server"])


class WithoutATerminal(OnAMac):
    """As an agent's tool runs the command, which ends it after two or three minutes."""

    def setUp(self):
        super().setUp()
        self.terminal = False
        self.mac.change(calls=[])

    def asked_with(self):
        """The calls that opened the application to ask, without those that asked for its state."""
        return [words for words in self.mac.calls("open") if "state" not in words]

    def test_macos_asks_and_nobody_is_waited_for(self):
        code, out, err = self.run_command("--finish")
        self.assertEqual((code, err), (1, ANSWER))
        self.assertEqual(self.asked_with(), [["-n", str(self.app)]])
        self.assertEqual(self.mac.kept["asked"], BOTH_ASKED)
        self.assertTrue(out.endswith(
            "\nmacOS asks about the application JobOS now, on the screen of this Mac. This "
            "command has no terminal, so it does not wait for the answers.\n"), out)
        self.assertNotIn("stay at the Mac", out)
        self.assertIn("nothing is recorded until somebody at this Mac has answered.\n", out)
        self.assert_both_run_and_nothing_is_left()
        self.finish()       # once it is answered

    def test_a_later_one_that_asks_nothing_names_the_command(self):
        """No question stands on the screen then, and no list is open."""
        self.mac.change(allows=[])
        self.run_command("--finish")
        self.assertEqual(self.run_command("--finish")[::2], (1, ASK))

    def test_at_a_terminal_it_is_waited_for(self):
        self.terminal = True
        self.finish()
        self.assertEqual(self.asked_with(), [["-n", "-W", str(self.app)]])


class ATerminal(unittest.TestCase):
    def test_it_is_told_by_the_input(self):
        for stdin, there in ((None, False), (io.StringIO(), False),
                             (mock.Mock(isatty=lambda: True), True)):
            with self.subTest(stdin), mock.patch.object(sys, "stdin", stdin):
                self.assertIs(client_cli._at_a_terminal(), there)


class ALaterUpdate(OnAMac):
    """The state in which an earlier one has left the Mac: the application is in place, the recorder
    runs, and macOS has not been answered."""

    def setUp(self):
        super().setUp()
        self.mac.change(allows=[])
        self.run_command("--finish")
        self.mac.change(asked=[], calls=[])
        self.events.clear()

    def test_a_recorder_that_macos_keeps_from_the_screen_is_not_called_up_to_date(self):
        for words in (["--finish"], ["--finish", "--copy-records"]):
            with self.subTest(words):
                code, out, err = self.run_command(*words)
                self.assertEqual((code, err, self.events), (1, ASK, []),
                                 "a question that stands can be one that leads nowhere")
                self.assertIn(f"\nUp to date already: the helper application at {self.app}, ", out)
                self.assertTrue(out.endswith(" and the server.\n"), out)
                self.assertEqual(self.mac.kept["asked"], [], "the question that stands is enough")

    def test_a_recorder_that_was_started_again_is_not_said_to_begin_recording(self):
        self.starts("client", jobos=OLD)
        code, out, err = self.run_command("--finish")
        self.assertEqual((code, err, self.events), (1, ASK, ["end client", "start client"]))
        self.assertIn("The recorder was started again from the installed JobOS (it had stopped for "
                      "5 s, and nothing is recorded until macOS has been answered).\n", out)

    def test_once_it_is_allowed_the_recorder_is_up_to_date(self):
        self.mac.change(allows=["microphone", "screen"])
        self.allow()
        self.assertTrue(self.finish().endswith(", the server and the recorder.\n"))

    def test_a_recorder_that_a_person_started_has_the_permissions_of_the_terminal(self):
        self.starts("client", by="hand")
        self.loaded.discard("client")
        self.finish()

    def test_an_application_that_does_not_answer_is_not_said_to_be_refused(self):
        self.mac.change(fails=["open"])
        self.finish()

    def test_a_recorder_that_does_not_run_is_not_what_macos_keeps_from_the_screen(self):
        self.ends("client")
        self.finish()


class ThePrivateWindows(OnAMac):
    """An update says that those of some browsers are recorded (`told.tell`), and not before macOS
    lets JobOS record the screen: the setup asks about them then."""

    def setUp(self):
        super().setUp()
        pairing.save(self.dirs, pairing.Pairing(
            server="http://192.0.2.10:8760", client="c_0123456789ab", token="a token",
            job={"slug": "acme", "name": "Acme Ltd"}))

    def told_of(self):
        """Whether they are among what an update says, each time that it says something."""
        with mock.patch.object(update.told, "tell") as tell:
            self.run_command("--finish")
        return [call.args[3] for call in tell.call_args_list]

    def test_they_come_behind_the_answer_that_allows_the_screen(self):
        self.assertEqual(self.told_of(), [False, True])
        self.assertEqual(self.told_of(), [True], "nothing is built, and macOS allows it")

    def test_they_do_not_come_where_it_is_refused(self):
        self.mac.change(allows=[])
        self.assertEqual(self.told_of(), [False], "behind the question")
        self.assertEqual(self.told_of(), [False], "and in a later update, which asks nothing")


class TheSameBuild(OnAMac):
    """The application was built and never allowed, by an update of an older JobOS that ended while
    it waited: nothing notes from which sources it is."""

    def setUp(self):
        super().setUp()
        self.finish()
        (self.dirs.state / "helper.json").unlink()
        self.mac.change(asked=[], calls=[], screen={}, noted=False)

    def test_macos_is_asked_anew(self):
        out = self.finish()
        self.assertEqual(self.mac.kept["asked"], [[APPLICATION, "screen"]])
        self.assertNotIn("stays", out)
        self.assertTrue(out.endswith(ALLOWED), out)

    def test_what_macos_allows_stays_where_it_does(self):
        self.allow()
        out = self.finish()
        self.assertIn("\nIt is the same as the one that was there, so what macOS allows it "
                      "stays.\n", out)
        self.assertEqual(self.mac.kept["asked"], [])


class NothingIsBuilt(OnAMac):
    """Nobody is told to stay at the Mac for nothing."""

    def test_where_the_application_is_the_installed_one(self):
        self.finish()
        self.first_half()
        self.assertNotIn(STAYS, self.finish())

    def test_beside_a_recorder_that_a_person_started(self):
        self.starts("client", by="hand")
        self.loaded.discard("client")
        self.assertNotIn(STAYS, self.finish())
        self.assertNotIn(["swiftc"], [call[:1] for call in self.mac.kept["calls"]])


if __name__ == "__main__":
    unittest.main()
