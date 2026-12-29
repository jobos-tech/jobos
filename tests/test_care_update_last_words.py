"""Wherever `jobos update` ends, a server or a recorder that is to run on this computer and does
not is named with the one line that starts it."""

import unittest
from unittest import mock

from jobos import autostart, files, update
from jobos.client import describe, pairing
from tests.care_update_support import OLD, SYSTEMS
from tests.test_care_update_finish import NEXT_LOGIN, Finishing
from tests.test_care_update_window import Window

ELSEWHERE, HERE = "http://192.0.2.10:8760", "http://127.0.0.1:8760"

SERVER = "The server does not run, and no recording reaches it until it does. `{}` starts it.\n"
RECORDER = "The recorder does not run, and nothing is recorded until it does. `{}` starts it.\n"

SERVER_AT_LOGIN = SERVER.format("jobos server autostart on")
RECORDER_AT_LOGIN = RECORDER.format("jobos client autostart on")
SERVER_BY_HAND = SERVER.format("jobos server run")
RECORDER_BY_HAND = RECORDER.format("jobos client run")

PAUSED = f"{describe.PAUSED}\n"


class Words(Finishing):
    def pair(self, server):
        """This computer records for a server at this address."""
        pairing.save(self.dirs, pairing.Pairing(server=server, client="c_0123456789ab",
                                                token="a token", job={"slug": "acme"}))

    def entries(self, *roles, **how):
        """Entries for these roles, none of which runs."""
        for role in roles or autostart.ROLES:
            self.entry(role, **how)

    def said(self):
        """What `jobos update --finish` says below the JobOS that is installed."""
        return self.finish().partition("\n")[2]


class AfterTheFinish(Words):
    """As after the install line, for which a person had to end both, and after `jobos update` for
    one who had ended a role before it."""

    def test_roles_that_start_at_login_and_do_not_run(self):
        for system in SYSTEMS:
            with self.on(system):
                self.entries()
                self.assertTrue(self.said().endswith(f"\n{SERVER_AT_LOGIN}{RECORDER_AT_LOGIN}"))
                self.assertEqual(self.events, [], "the update starts none of them")
                self.forget()

    def test_only_the_one_that_does_not_run(self):
        self.entries("client")
        self.entry("server")
        self.starts("server")
        out = self.said()
        self.assertTrue(out.endswith(f" and the server.\n{RECORDER_AT_LOGIN}"), out)

    def test_nothing_is_said_where_both_run_or_nothing_is_to_run_here(self):
        self.assertEqual(self.said(), "")
        self.pair(HERE)
        self.set_up()
        self.assertNotIn("does not run", self.said())

    def test_without_an_entry_the_recorder_of_a_paired_computer_is_started_by_hand(self):
        """As a person started it who had to end it for an update on Windows."""
        self.pair(ELSEWHERE)
        self.assertEqual(self.said(), RECORDER_BY_HAND)

    def test_so_is_the_server_that_this_computer_records_for_itself(self):
        self.pair(HERE)
        self.assertEqual(self.said(), f"{SERVER_BY_HAND}{RECORDER_BY_HAND}")

    def test_an_entry_that_is_switched_off_does_not_start_its_role_at_login(self):
        for system in ("linux", "darwin"):
            with self.on(system):
                self.entries(switched_on=False)
                self.assertNotIn("does not run", self.said())
                self.pair(ELSEWHERE)
                self.assertTrue(self.said().endswith(f".\n{RECORDER_BY_HAND}"))
                pairing.clear(self.dirs)
                self.forget()

    def test_a_role_that_cannot_be_looked_for_is_not_said_to_be_down(self):
        self.entries()

        def refuses(role):
            raise PermissionError(13, "Permission denied", "ring")

        found = update.look(self.dirs)
        with mock.patch.object(autostart, "runs", refuses):
            self.assertEqual(update._idle(self.dirs), [])
            self.assertEqual(found.roles["client"].entry, True)

    def test_a_role_that_was_started_and_has_ended_since(self):
        self.updated()
        with mock.patch.object(update._Finish, "refresh_agents", lambda _: self.ends("client")):
            out = self.finish()
        self.assertIn("The server and the recorder were started again ", out)
        self.assertTrue(out.endswith(f".\n{RECORDER_AT_LOGIN}"), out)


class NamedOnce(Words):
    """What the update had ended itself, and says itself how it is started."""

    def test_a_role_that_does_not_start_again(self):
        for falls in autostart.ROLES:
            with self.subTest(falls):
                self.updated()
                self.falls.add(falls)
                out, err = self.fails()
                self.assertIn(NEXT_LOGIN, err)
                self.assertNotIn("does not run", out + err)
                self.forget()

    def test_a_role_that_is_slow_to_come_up(self):
        self.updated()
        self.slow.add("client")
        self.assertNotIn("does not run", self.finish())

    def test_a_role_whose_entry_is_gone(self):
        self.pair(ELSEWHERE)
        self.updated()
        self.falls.add("client")
        self.fails()
        files.remove(autostart._way("client").path)
        out = self.finish()
        self.assertIn("So it was not started: `jobos client run` starts it.\n", out)
        self.assertNotIn("does not run", out)


class Paused(Words):
    """A person who paused the recording is told that, and nothing of the recorder."""

    def setUp(self):
        super().setUp()
        self.pair(ELSEWHERE)
        pairing.pause(pairing.paused_flag(self.dirs))

    def test_whether_the_recorder_runs_or_not(self):
        self.entries()
        self.assertTrue(self.said().endswith(f"\n{SERVER_AT_LOGIN}{PAUSED}"))
        self.starts("server")
        self.starts("client")
        self.assertTrue(self.said().endswith(f" and the recorder.\n{PAUSED}"))

    def test_no_recording_is_said_to_begin(self):
        self.updated()
        out = self.finish()
        self.assertIn(" (the recorder had stopped for 5 s).\n", out)
        self.assertTrue(out.endswith(f".\n{PAUSED}"), out)

    def test_a_pause_for_a_deletion_ends_by_itself(self):
        files.remove(pairing.paused_flag(self.dirs))
        pairing.pause_for(self.dirs, "0123456789abcdef" * 2)
        self.assertEqual(self.said(), RECORDER_BY_HAND)


class WhereNothingWasChanged(Words):
    """The command has ended nothing, and what a person had ended before it does not run still."""

    def setUp(self):
        super().setUp()
        self.entries()
        self.both = f"{SERVER_AT_LOGIN}{RECORDER_AT_LOGIN}"

    def assert_named_last(self, done, words=None):
        code, _, err = done
        self.assertEqual(code, 1)
        self.assertTrue(err.endswith(f"\n{words or self.both}"), err)

    def test_where_the_update_cannot_begin(self):
        self.uv = None
        self.assert_named_last(self.run_command())
        self.uv = [str(self.bin / "uv")]
        (self.tool / "uv-receipt.toml").unlink()
        self.assert_named_last(self.run_command())

    def test_on_windows_beside_a_program_that_is_in_the_way(self):
        with self.on("win32"):
            self.entries()
            self.starts("server", by="hand")
            self.assert_named_last(self.run_command(), RECORDER_AT_LOGIN)

    def test_where_uv_fails(self):
        with mock.patch.object(update, "_ask_uv", return_value=2):
            self.assert_named_last(self.run_command())

    def test_a_role_that_an_earlier_update_ended_is_started_by_the_finish(self):
        files.write_json(update.journal_file(self.dirs), {"jobos": OLD, "ends": {"client": 5.5}})
        with mock.patch.object(update, "_ask_uv", return_value=2):
            code, _, err = self.run_command()
        self.assertEqual(code, 1)
        self.assertTrue(err.endswith(
            " `jobos update --finish` starts the recorder again, which an earlier update had "
            f"ended.\n{SERVER_AT_LOGIN}"), err)

    def test_where_the_window_does_not_open(self):
        with self.on("win32"):
            self.entries()
            self.assert_named_last(self.run_command())

    def test_where_the_person_breaks_it_off(self):
        with mock.patch.object(update, "_ask_uv", side_effect=KeyboardInterrupt):
            self.assert_named_last(self.run_command())

    def test_a_role_that_was_ended_by_the_update_is_named_with_the_finish_alone(self):
        self.starts("server")
        self.first_half()
        with mock.patch.object(update._Finish, "open_records", side_effect=KeyboardInterrupt):
            code, _, err = self.run_command("--finish")
        self.assertEqual((code, err), (1, (
            "\njobos: the update was broken off, and the server did not start again. `jobos update "
            f"--finish` goes on from there.\n{RECORDER_AT_LOGIN}")))


class BeforeTheWindowIsThrough(Words):
    def test_no_line_is_named_that_would_get_in_its_way(self):
        """A role that runs again keeps uv from its work. The window names it at its end."""
        self.system = "win32"
        self.entries()
        self.shell = ["powershell.exe"]
        program = {"uv": self.uv, "powershell": self.shell}
        with mock.patch.object(update, "program", lambda name, path=None: program.get(name)), \
                mock.patch.object(update, "_open_window", Window(self).opens):
            code, out, err = self.run_command()
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("autostart on", out)

    def test_what_is_in_its_way_is_ended_before_the_same_command(self):
        for copy, named in ((False, "`jobos update`"), (True, "`jobos update --copy-records`")):
            self.assertIn(f"Run {named} again once that has ended.", update._window_lines(
                ["uv"], "python", self.tool, [1], self.tmp / "mark", copy))


if __name__ == "__main__":
    unittest.main()
