"""`jobos uninstall`: the computer leaves its server, and the roles end with what starts them."""

import ast
import contextlib
import errno
import http.client
import io
import itertools
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import unittest
from pathlib import Path, PureWindowsPath
from unittest import mock

from jobos import autostart, cli, files, paths, ring, uninstall
from jobos.client import api, deletions, leaving, pairing, uploader
from jobos.client import cli as client_cli
from jobos.client import run as client_run
from jobos.client.reader import run as reader_run
from jobos.client.recorder import supervisor
from jobos.server import running
from jobos.server import run as server_run
from jobos.server.store import Store
from jobos.setup import Terminal
from tests.care_uninstall_support import (
    POWERSHELLS, T0, TOKEN, Computer, in_powershell, listing, words_in_cmd,
    words_in_windows_powershell)

UNITS = {"client": "jobos-client.service", "server": "jobos-server.service"}

DELETED = {"number": 1, "recordings": 2, "bytes": 4000, "meetings": 0, "notes": 0,
           "unfinished": 0, "removed": {"from": T0, "to": T0 + 600}}
"""What a server answers that has carried out a deletion."""


def disabled(role):
    return [["systemctl", "--user", "disable", "--now", UNITS[role]],
            ["systemctl", "--user", "daemon-reload"]]


class Steps(Computer):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(uninstall, "GONE_SECONDS", 0))

    def report(self, delete=True):
        """What the first three steps of a removal note, without a word to the person. `delete` is
        whether the recordings go."""
        plan, report = uninstall.look(self.dirs), uninstall.Report()
        terminal = mock.Mock()
        self.still = uninstall._end_roles(plan, report, terminal, ("client",))
        self.left = uninstall._leave(plan, delete, report, terminal)
        self.still |= uninstall._end_server(plan, self.left, report, terminal)
        self.said = [call.args[0] for call in terminal.say.mock_calls]
        return report


class Leaving(Steps):
    def answers(self, *answers):
        """The server answers the computer's requests for `POST /v1/leave` with these words."""
        return mock.patch.object(api.Api, "leave", side_effect=list(answers))

    KEEPS = ("The server at http://192.0.2.10:8760 keeps the recordings that it has, the name of "
             "this computer, and what was read of chats. They are its owner's to delete.")

    def test_the_computer_leaves_and_what_the_server_was_told_is_said(self):
        for answer, said in (
                (api.TOLD, []),
                (api.NOT_TOLD, ["The server could not be told, so it still lists this computer as "
                                "paired; `jobos server revoke c_0123456789ab` ends the pairing "
                                "there."]),
                (api.NOT_KNOWN, ["The server no longer knows this computer: the pairing had "
                                 "already ended there."])):
            with self.subTest(answer=answer), self.answers(answer) as asked:
                self.paired()
                report = self.report()
                [call] = asked.call_args_list
                self.assertEqual(call.args, ("http://192.0.2.10:8760", TOKEN))
                self.assertTrue(self.left)
                self.assertIsNone(pairing.load(self.dirs))
                self.assertFalse(pairing.paired_flag(self.dirs).exists())
                self.assertEqual(report.removed, ["This computer no longer records for Acme Ltd."])
                self.assertEqual(report.server, [self.KEEPS, *said])
                self.assertEqual(report.left, [], "a server that is away keeps nobody")

    def test_the_last_recordings_are_delivered_first_and_the_person_is_told(self):
        self.paired()
        self.recording()
        with self.answers(api.TOLD), \
                mock.patch.object(client_run, "deliver_the_rest") as delivers:
            self.report()
        delivers.assert_called_once_with(self.dirs, 30, uploader.Pass())
        self.assertEqual(self.said, ["Offering the last recordings to the server first, for at "
                                     "most 30 seconds."])

    def test_of_this_computers_own_server_it_is_said_as_long_as_its_records_stay(self):
        said = "  The server took the last 2 recordings, 4.0 KB.\n"
        for delete in (False, True):
            with self.subTest(delete), self.copy(self.tmp / f"home {delete}"), \
                    self.answers(api.TOLD), \
                    mock.patch.object(api.Api, "status", return_value={"time": 0}), \
                    mock.patch.object(api.Api, "upload_stands", return_value={"complete": True}):
                [(own, token)] = self.server_is_here(["desk"])
                self.paired(client=own.id, token=token)
                for at in range(2):
                    self.recording(start=T0 + 300 * at)
                _, out, _ = self.uninstall("--yes", *["--delete-data"] * delete)
                self.assertEqual((said in out, "Offering the last recordings" in out),
                                 (not delete, True), out)

    def test_what_came_of_the_offer_is_said_where_the_pairing_stays_after_it(self):
        self.paired()
        self.recording()
        with mock.patch.object(api.Api, "upload_stands", return_value={"complete": True}), \
                mock.patch.object(leaving, "leave", side_effect=PermissionError(13, "x", "/x")):
            report = self.report(delete=False)
        self.assertEqual((self.left, report.server),
                         (False, ["The server took the last recording, 2.0 KB."]))

    def test_what_came_of_the_offer_is_said(self):
        """How many the server took of those that it did not have, how many it did not, and of how
        many of these it had deleted the time itself."""
        taken, away = {"complete": True}, api.Unreachable("away")
        gone = {"complete": True, "deleted": True}
        for number, (delete, (answers, had, said)) in enumerate(itertools.product((True, False), (
                ([taken, taken], 0, "The server took the last 2 recordings, 4.0 KB."),
                ([taken], 1, "The server took the last recording, 2.0 KB."),
                ([away] * 3, 0, "The server took none of the last 2 recordings, 4.0 KB."),
                ([away] * 3, 1, "The server did not take the last recording, 2.0 KB."),
                ([taken, *[away] * 3], 0, "The server took 1 of the last 2 recordings, 2.0 KB of "
                                          "4.0 KB."),
                ([gone, taken], 0, "The server took 1 of the last 2 recordings, 2.0 KB of 4.0 KB. "
                                   "The time of 1 of them was deleted there."),
                ([gone, gone], 0, "The server took none of the last 2 recordings, 4.0 KB. Their "
                                  "time was deleted there."),
                ([gone, *[away] * 3], 0, "The server took none of the last 2 recordings, 4.0 KB. "
                                         "The time of 1 of them was deleted there."),
                ([gone], 1, "The server did not take the last recording, 2.0 KB. Its time was "
                            "deleted there."),
                ([], 2, None)))):
            with self.subTest(said, delete=delete), self.copy(self.tmp / f"copy {number}"), \
                    self.answers(api.TOLD), \
                    mock.patch.object(api.Api, "status", return_value={"time": 0}), \
                    mock.patch.object(api.Api, "upload_stands", side_effect=answers):
                self.paired()
                for at in range(2):
                    self.recording(start=T0 + 300 * at)
                files.write_json(client_run.uploaded_file(self.dirs), {
                    one.name: uploader._mark(one) for one in ring.list_segments(
                        pairing.ring_dir(self.dirs))[:had]})
                self.assertEqual(self.report(delete).server,
                                 [*([said] if said else []), self.KEEPS])

    def test_what_the_server_took_and_the_ring_is_told_of_as_such_where_no_note_says_it(self):
        """The note cannot be written, as on a full disk. All of them are offered all the same, and
        none is said to be one that no server has."""
        write = files.write_json

        def writes(path, value, private=False):
            if path == client_run.uploaded_file(self.dirs):
                raise OSError(28, "No space left on device", str(path))
            write(path, value, private)

        for number, (delete, answers) in enumerate(itertools.product((True, False), (
                [{"complete": True}] * 3, [{"complete": True}, *[api.Unreachable("away")] * 3]))):
            with self.subTest(delete=delete, takes=len(answers)), \
                    self.copy(self.tmp / f"copy {number}"), self.answers(api.TOLD), \
                    mock.patch.object(api.Api, "status", return_value={"time": 0}), \
                    mock.patch.object(api.Api, "upload_stands", side_effect=answers), \
                    mock.patch.object(files, "write_json", writes):
                self.paired()
                for at in range(3):
                    self.recording(start=T0 + 300 * at)
                _, out, _ = self.uninstall("--yes", answers=["y" if delete else "n"])
                took = ("the last 3 recordings, 6.0 KB" if len(answers) == 3
                        else "1 of the last 3 recordings, 2.0 KB of 6.0 KB")
                note = client_run.uploaded_file(self.dirs)
                self.assertIn(f"  The server took {took}. This could not be noted here"
                              f"{'' if delete else ', so JobOS can count it later among what no '}"
                              f"{'' if delete else 'server has'}: {note} cannot be used: No space "
                              "left on device.\n", out)
                summary = out.partition("Offering the last recordings")[2]
                self.assertEqual(re.findall(r"(\d+) recordings? that no server has", summary),
                                 [] if len(answers) == 3 else ["2"], summary)

    def test_a_note_that_cannot_be_written_is_no_matter_where_the_server_took_nothing(self):
        """A pass also notes that a recording has left the ring since. Nobody has to know that."""
        write, note = files.write_json, client_run.uploaded_file(self.dirs)

        def writes(path, value, private=False):
            if path == note:
                raise OSError(28, "No space left on device", str(path))
            write(path, value, private)

        self.paired()
        gone = self.recording(start=T0 - 300)
        write(note, {one.name: uploader._mark(one)
                     for one in ring.list_segments(pairing.ring_dir(self.dirs))})
        gone.unlink()
        self.recording()
        with self.answers(api.TOLD), mock.patch.object(files, "write_json", writes), \
                mock.patch.object(api.Api, "status", return_value={"time": 0}), \
                mock.patch.object(api.Api, "upload_stands", side_effect=api.Unreachable("away")):
            self.assertEqual(self.report(False).server, [
                "The server did not take the last recording, 2.0 KB.", self.KEEPS])

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "needs a directory that is shut")
    def test_what_the_server_took_is_said_where_the_pairing_cannot_end_after_it(self):
        """The state directory takes no file, so that neither the note is written nor the pairing
        ended."""
        with self.answers(api.TOLD), \
                mock.patch.object(api.Api, "status", return_value={"time": 0}), \
                mock.patch.object(api.Api, "upload_stands", return_value={"complete": True}):
            self.paired()
            self.recording()
            self.dirs.state.chmod(0o500)
            self.addCleanup(self.dirs.state.chmod, 0o700)
            status, out, _ = self.uninstall("--yes", "--delete-data")
        note = client_run.uploaded_file(self.dirs)
        self.assertEqual(status, 1)
        self.assertIn("  This computer is still paired: ", out)
        self.assertIn("What the server keeps of this computer:\n  The server took the last "
                      f"recording, 2.0 KB. This could not be noted here: {note} cannot be used: "
                      "Permission denied.\n", out)

    def ring(self):
        """What is in the ring, each file with its contents."""
        return {path.name: path.read_bytes() for path in pairing.ring_dir(self.dirs).iterdir()}

    def has_one_of_three(self):
        """Of three recordings in the ring the server has the first. Returns their names."""
        names = [self.recording(start=T0 + 300 * number).name for number in range(3)]
        files.write_json(client_run.uploaded_file(self.dirs), {
            one.name: uploader._mark(one) for one in ring.list_segments(
                pairing.ring_dir(self.dirs)) if one.name == names[0]})
        return names

    def test_a_person_who_keeps_the_recordings_keeps_what_the_server_has_too(self):
        """Whether the server had it before or takes it now, and whether it says that it has
        deleted that stretch itself."""
        self.paired()
        for answer in ({"complete": True}, {"complete": True, "deleted": True}):
            with self.subTest(answer=answer):
                self.paired()
                _, *waiting = self.has_one_of_three()
                self.put(pairing.ring_dir(self.dirs) / "a-20260314T101500.mkv", 0)
                before = self.ring()
                with self.answers(api.TOLD) as told, mock.patch.object(
                        api.Api, "upload_stands", return_value=answer) as asked, \
                        mock.patch.object(client_run, "deliver_the_rest") as usual:
                    report = self.report(delete=False)
                self.assertEqual([call.args[0] for call in asked.mock_calls], waiting)
                self.assertEqual((self.ring(), usual.mock_calls), (before, []))
                told.assert_called_once()
                self.assertEqual(report.removed, ["This computer no longer records for Acme Ltd."])
                self.assertEqual(self.said, ["Offering the last recordings to the server first, "
                                             "for at most 30 seconds."])
                self.assertEqual("The server took none of the last 2 recordings, 4.0 KB. Their "
                                 "time was deleted there." in report.server,
                                 "deleted" in answer, report.server)

    def test_a_recording_that_a_deletion_covers_is_not_delivered(self):
        """Something of the stretch is still here, and the server would take it. The person had it
        deleted, so no server gets it now either."""
        for delete in (False, True):
            with self.subTest(delete=delete), self.copy(self.tmp / f"copy {delete}"), \
                    self.answers(api.TOLD), \
                    mock.patch.object(api.Api, "delete", side_effect=api.Unreachable("away")), \
                    mock.patch.object(api.Api, "status", return_value={"time": 0}), \
                    mock.patch.object(api.Api, "upload_stands",
                                      return_value={"complete": True}) as asked:
                known = self.paired()
                covered, *others = [self.recording(start=T0 + 300 * number) for number in range(3)]
                deletions.add(self.dirs, T0, T0 + 300, known)
                self.report(delete)
                self.assertEqual([call.args[0] for call in asked.mock_calls],
                                 [path.name for path in others])
                self.assertTrue(covered.exists(), "its removal is another step")

    def test_with_nothing_to_deliver_nothing_is_said_of_it(self):
        self.paired()
        with self.answers(api.TOLD), mock.patch.object(api.Api, "upload_stands") as asked:
            self.report(delete=False)
        self.assertEqual((self.said, asked.mock_calls), ([], []))

    def test_a_server_that_refuses_or_is_away_keeps_nobody_from_leaving(self):
        for error in (api.Unreachable("away"), api.Refused(507, {"error": "full"})):
            with self.subTest(error=error), self.answers(api.NOT_TOLD), \
                    mock.patch.object(api.Api, "upload_stands", side_effect=error):
                self.paired()
                self.recording()
                before = self.ring()
                self.report(delete=False)
                self.assertTrue(self.left)
                self.assertEqual(self.ring(), before)

    def test_nothing_is_delivered_or_removed_where_the_place_of_the_ring_is_not_known(self):
        self.paired()
        self.has_one_of_three()
        before = self.ring()
        for root in ("recordings", 7):
            for delete in (True, False):
                with self.subTest(root=root, delete=delete), self.answers(api.TOLD), \
                        mock.patch.object(api.Api, "upload_stands") as asked, \
                        mock.patch.object(client_run, "deliver_the_rest") as usual:
                    self.paired()
                    files.write_json(self.dirs.config / "recorder.json", {"root": root})
                    self.report(delete)
                    self.assertTrue(self.left)
                    self.assertIsNone(pairing.load(self.dirs))
                    self.assertEqual((asked.mock_calls, usual.mock_calls, self.said), ([], [], []))
                    (self.dirs.config / "recorder.json").unlink()
                    self.assertEqual(self.ring(), before)

    def test_leave_does_as_before_where_the_ring_is_not_to_be_kept(self):
        for keep in (False, True):
            with self.subTest(keep=keep), self.answers(api.TOLD):
                self.paired()
                first, *others = self.has_one_of_three()
                left = leaving.leave(self.dirs, deliver=lambda dirs: False, keep_ring=keep)
                self.assertEqual(sorted(self.ring()), sorted([first, *others] if keep else others))
                self.assertEqual([one.name for one in left.recordings], [] if keep else others)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_where_a_link_is_in_the_way_the_pairing_stays_and_nothing_changes(self):
        """In the place of each file that a leaving writes or removes, and of the directories."""
        away = self.tmp / "elsewhere"
        elsewhere = self.put(away / "x", 7)
        names = [("config", name) for name in ("client.json", "reader.json")] + [
            ("state", name) for name in (
                "paired", "paused", "uploaded.json", "unanswered.json", "deliver-now.request",
                "reader-status.json", "deletions.json", "deletions", "ring-kept")]
        for number, (group, name) in enumerate([*names, ("config", ""), ("state", "")]):
            with self.subTest(group=group, name=name), self.copy(self.tmp / f"copy {number}"):
                self.paired()
                self.recording()
                path = getattr(self.dirs, group) / name
                if name == "deletions.json":
                    files.write_json(path, [])
                if path.exists():
                    elsewhere = away / str(number)
                    path.rename(elsewhere)
                os.symlink(elsewhere, path)
                before = listing(self.tmp / f"copy {number}", away)
                with mock.patch.object(api.Api, "leave") as told:
                    status, out, _ = self.uninstall("--yes", "--delete-data")
                self.assertEqual(listing(self.tmp / f"copy {number}", away), before)
                self.assertEqual((told.mock_calls, status, self.became, self.asked),
                                 ([], 1, [], []))
                said = (f"\nThis computer stays paired with Acme Ltd, because {path} is a link, "
                        "and this command changes nothing at a link or behind one. JobOS's "
                        "directories and the recordings stay as they are until the pairing has "
                        f"ended. `{uninstall._jobos('client', 'leave', '--delete-recordings')}` "
                        f"ends it, and `{uninstall._jobos('uninstall', '--delete-data')}` then "
                        "goes on.\n")
                self.assertTrue(out.startswith("Nothing of JobOS can be removed from this "
                                               "computer now.\n"), out)
                self.assertIn(said, out)
                for untrue in ("the pairing with", "logs and working files", "the recordings, ",
                               "the tool `jobos` of uv", "Removing the files."):
                    self.assertNotIn(untrue, out)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_what_a_link_leads_to_has_to_be_there_again_before_the_pairing_can_end(self):
        """Where the list of the deletions cannot be read, or not be written, `jobos client leave`
        ends no pairing. Where the link is to another file it does."""
        for number, (name, needed) in enumerate((("", True), ("deletions.json", True),
                                                 ("deletions", True), ("unanswered.json", False))):
            with self.subTest(name), self.copy(self.tmp / f"copy {number}"), \
                    self.answers(api.TOLD), \
                    mock.patch.object(api.Api, "delete", return_value=DELETED):
                deletions.add(self.dirs, T0, T0 + 600, self.paired())
                link, away = self.dirs.state / name, os.path.realpath(self.tmp / f"away {number}")
                if link.exists():
                    link.rename(self.tmp / f"disk {number}")
                os.symlink(away, link)
                status, out, _ = self.uninstall("--yes")
                self.assertEqual(status, 1)
                once = f"Once {away} is there again, " * needed
                leave, again = (uninstall._jobos(*words) for words in (
                    ("client", "leave"), ("uninstall",)))
                said = (f"until the pairing has ended. {once}`{leave}` ends it, and `{again}` then "
                        "goes on.\n")
                self.assertEqual(out.count(said), 1, out)
                if needed:
                    status, _, err = self.run_command("client", "leave")
                    self.assertEqual((status, err.count("\n")), (1, 1), err)
                    self.assertTrue(err.startswith(
                        f"jobos: {self.dirs.state / (name or 'deletions.json')} cannot be used: "))
                    self.assertIsNotNone(pairing.load(self.dirs))
                    (self.tmp / f"disk {number}").rename(away)
                self.assertEqual(self.run_command("client", "leave")[0], 0)
                self.assertIsNone(pairing.load(self.dirs))
                self.assertEqual(self.uninstall("--yes")[0], 0)

    @unittest.skipUnless(os.name == "posix", "makes a link")
    def test_everything_that_has_to_be_so_before_the_pairing_can_end_is_named(self):
        """The recorder can end without either. The computer cannot leave without both."""
        known, away = self.paired(), os.path.realpath(self.tmp / "away")
        os.symlink(away, deletions.deletions_file(self.dirs))
        said = uninstall._stuck(self.dirs, known, uninstall.Unheld("x", self.dirs.state))
        self.assertTrue(said.endswith(
            f"`jobos client stop` ends the recorder. Once files can be made in {self.dirs.state} "
            f"and {away} is there again, `jobos client leave` ends the pairing, and `jobos "
            "uninstall` then goes on."), said)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_an_error_once_the_pairing_is_forgotten_is_not_said_as_still_paired(self):
        """The files stay, and the next run removes what is left of it."""
        self.paired()
        with self.answers(api.TOLD), mock.patch.object(
                reader_run, "forget", side_effect=PermissionError(13, "Permission denied", "/x/y")):
            report = self.report()
        self.assertEqual((self.left, pairing.load(self.dirs)), (False, None))
        self.assertEqual(report.removed, ["This computer no longer records for Acme Ltd."])
        self.assertEqual(report.left, [
            "What was noted of the pairing is not all removed: /x/y cannot be used: Permission "
            "denied. Run again, `jobos uninstall` removes what is still there."])

    def test_a_pairing_that_cannot_be_read_after_an_error_is_taken_to_be_there(self):
        self.paired()
        plan, report = uninstall.look(self.dirs), uninstall.Report()
        with mock.patch.object(pairing, "load", side_effect=PermissionError(13, "x")):
            self.assertFalse(uninstall._leave(plan, True, report, mock.Mock()))
        self.assertTrue(report.left[0].startswith("This computer is still paired: "))

    def test_what_one_server_did_not_take_is_said_although_the_records_of_this_one_go(self):
        """This computer is paired with the server that is on it, and a deletion waits for the one
        that it was paired with before."""
        for delete in (False, True):
            with self.subTest(delete), self.copy(self.tmp / f"home {delete}"):
                [(own, token)] = self.server_is_here(["desk"])
                self.paired(client=own.id, token=token)
                for server in ("http://192.0.2.10:8760", "http://192.0.2.77:8760"):
                    one = deletions.add(self.dirs, T0, T0 + 200, pairing.load(self.dirs))
                    deletions.note(self.dirs, one, server=server)
                with self.answers(api.NOT_TOLD), mock.patch.object(
                        api.Api, "delete", side_effect=api.Unreachable("away")):
                    _, out, _ = self.uninstall("--yes", "--keep-tool", *["--delete-data"] * delete)
                kept = out.partition("What the server keeps of this computer:")[2]
                self.assertIn("The server at http://192.0.2.77:8760 has not deleted ", kept)
                for sentence in ("The server at http://192.0.2.10:8760 has not deleted ",
                                 "The server could not be told, so it still lists this computer as "
                                 f"paired; `{uninstall._jobos('server', 'revoke', own.id)}` ends "
                                 "the pairing there."):
                    self.assertEqual(sentence in kept, not delete, sentence)
                if not delete:
                    self.assertEqual(self.run_command("server", "revoke", own.id)[0], 0)

    def test_the_line_for_a_server_on_another_computer_names_no_home_of_this_one(self):
        with self.copy(self.tmp / "named"), self.answers(api.NOT_TOLD):
            self.paired()
            self.assertIn("; `jobos server revoke c_0123456789ab` ends the pairing there.",
                          str(self.report().server))

    @unittest.skipUnless(os.name == "posix", "makes a link")
    def test_a_deletion_that_waits_is_given_up_without_a_change_at_a_link(self):
        """On a computer that is not paired, so that nobody can be asked. Of one that the server
        has carried out, and of which it has something left to remove, nothing is said."""
        known = self.paired()
        deletions.add(self.dirs, T0, T0 + 600, known)
        deletions.note(self.dirs, deletions.add(self.dirs, T0 + 900, T0 + 1200, known),
                       answer={**DELETED, "unfinished": 1})
        pairing.clear(self.dirs)
        path = deletions.deletions_file(self.dirs)
        path.rename(self.tmp / "elsewhere.json")
        os.symlink(self.tmp / "elsewhere.json", path)
        before = (self.tmp / "elsewhere.json").read_bytes()
        for delete in (True, False):
            [said] = self.report(delete).server
            self.assertIn("has not deleted what this computer recorded from", said)
            self.assertTrue(self.left)
            self.assertEqual(os.readlink(path), str(self.tmp / "elsewhere.json"))
            self.assertEqual((self.tmp / "elsewhere.json").read_bytes(), before)

    def test_a_deletion_that_the_server_did_not_take_is_said_with_its_stretch(self):
        known = self.paired()
        deletions.add(self.dirs, T0, T0 + 600, known)
        with self.answers(api.NOT_TOLD), \
                mock.patch.object(api.Api, "delete", side_effect=api.Unreachable("away")):
            report = self.report()
        [said] = report.server[2:]
        self.assertRegex(said, r"\AThe server at http://192\.0\.2\.10:8760 has not deleted what "
                               r"this computer recorded from .+ to .+: this computer is no longer "
                               r"paired with it\. What it has of that time stays there until its "
                               r"owner deletes it\.\Z")

    def test_of_a_deletion_only_the_servers_part_is_said_at_the_end(self):
        """What was still here of the stretch goes with the recorder's files."""
        known = self.paired()
        self.recording()
        self.assertTrue(deletions.add(self.dirs, T0, T0 + 600, known).here)
        with self.answers(api.NOT_TOLD), \
                mock.patch.object(api.Api, "delete", side_effect=api.Unreachable("away")):
            [said] = self.report().server[2:]
        self.assertTrue(said.endswith("What it has of that time stays there until its owner "
                                      "deletes it."), said)

    def test_a_deletion_that_the_server_takes_now_is_not_said_to_be_left(self):
        """Nor is one of which something is left to be removed there: the server goes on with it."""
        for unfinished in (0, 2):
            with self.subTest(unfinished=unfinished), self.answers(api.TOLD), \
                    mock.patch.object(api.Api, "delete", return_value={
                        **DELETED, "unfinished": unfinished}) as asked:
                deletions.add(self.dirs, T0, T0 + 600, self.paired())
                self.assertEqual(self.report().server, [self.KEEPS])
                self.assertEqual(asked.call_args.args[1:], (T0, T0 + 600))

    def test_a_deletion_that_waits_on_a_computer_that_is_not_paired_is_given_up(self):
        known = self.paired()
        deletions.add(self.dirs, T0, T0 + 600, known)
        pairing.clear(self.dirs)
        report = self.report()
        self.assertEqual((report.removed, len(report.server)), ([], 1))

    def test_a_computer_that_is_not_paired_leaves_nobody(self):
        self.server_is_here()
        with mock.patch.object(leaving, "leave") as leave:
            report = self.report()
        self.assertEqual((leave.mock_calls, report.server, self.left), ([], [], True))

    def test_a_leaving_that_fails_is_noted_and_the_roles_end_all_the_same(self):
        self.paired()
        self.entry("client")
        refused = PermissionError(13, "Permission denied", str(self.dirs.config / "client.json"))
        with mock.patch.object(leaving, "leave", side_effect=refused):
            report = self.report()
        self.assertFalse(self.left)
        self.assertEqual(report.left, [
            f"This computer is still paired: {self.dirs.config / 'client.json'} cannot be used: "
            "Permission denied. Once that is put right, `jobos uninstall` goes on."])
        self.assertEqual(report.removed, ["Nothing starts the recorder at login any more: the "
                                          "systemd user unit jobos-client.service is removed."])


class Keeping(Steps):
    """The recorder ends for a person who keeps the recordings."""

    def setUp(self):
        super().setUp()
        self.known, self.kept = self.paired(), []
        self.covered = self.recording()
        self.names = [self.recording(start=T0 + 300 * number).name for number in (1, 2)]
        self.waits = deletions.add(self.dirs, T0, T0 + 300, self.known)
        self.before = self.there()

    def there(self):
        """The ring, the pairing and the list of deletions, to the byte. The lock that keeps the
        ring is not looked at: Windows lets nobody read a file while it is locked."""
        found = listing(self.dirs.data, self.dirs.config, self.dirs.state,
                        but=client_run.kept_dir(self.dirs))
        return {path: known[1:] for path, known in found.items() if path != str(self.dirs.state)}

    def ends(self, runs=True, ending=lambda: None):
        """End the recorder. `ending` is what happens in that moment. Returns what is still
        there."""
        runs, held = [runs], contextlib.ExitStack()

        def stop(*_):
            self.kept.append(client_run.ring_is_kept(self.dirs))
            self.assertEqual(self.there(), self.before, "a kill now would leave it so")
            ending()
            runs.clear()
            return []

        with mock.patch.object(autostart, "runs", lambda role: role == "client" and any(runs)), \
                mock.patch.object(uninstall, "_stop", stop):
            return uninstall._end_recorder(uninstall.look(self.dirs), True, uninstall.Report(),
                                           mock.Mock(), held)

    def test_no_pass_is_made_and_every_file_is_in_its_place(self):
        """Neither the last one of a recorder that ends nor one of its loop."""
        def passes():
            loop = client_run._Loop(self.dirs, 15.0, 0.0)
            self.assertEqual((client_run.deliver_the_rest(self.dirs), loop.step()), (None, 15.0))
            loop.close()

        with mock.patch.object(api.Api, "of", side_effect=AssertionError("a server is asked")):
            self.assertEqual(self.ends(ending=passes), set())
        self.assertEqual((self.kept, client_run.ring_is_kept(self.dirs)), ([True], False))
        self.assertEqual(self.there(), self.before)
        self.assertFalse(client_run.kept_dir(self.dirs).exists())

    def test_a_pass_that_had_begun_takes_nothing_out(self):
        """The answer can come while the recorder delivers. At the end of the pass the server has
        the recordings, or it says of their stretch that it has deleted it. What an earlier pairing
        has left is set aside by a pass, and stays in the ring as well."""
        older = self.recording(start=T0 - 2 * 86400)
        for answer in ({"complete": True}, {"complete": True, "deleted": True}):
            with self.subTest(answer=answer), contextlib.ExitStack() as held:
                asked = []

                def stands(_, name, *more):
                    if not asked:
                        held.enter_context(client_run.ring_kept(self.dirs))
                    asked.append(name)
                    return answer

                with mock.patch.object(api.Api, "status", return_value={"time": 0}), \
                        mock.patch.object(api.Api, "upload_stands", stands):
                    client_run.deliver_the_rest(self.dirs)
                self.assertEqual(asked, self.names)
                self.assertEqual([one.name for one in ring.list_segments(self.covered.parent)],
                                 [older.name, self.covered.name, *self.names])
            files.remove(client_run.uploaded_file(self.dirs))

    def test_passes_are_made_again_after_an_interruption(self):
        def interrupted():
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            self.ends(ending=interrupted)
        self.assertFalse(client_run.ring_is_kept(self.dirs))
        self.assertEqual(self.there(), self.before)

    def test_a_command_that_is_killed_leaves_nothing_that_keeps_a_later_recorder_from_it(self):
        """The recorder that runs later delivers, and none of what the person had deleted."""
        holds = ("import time\nfrom jobos import paths\nfrom jobos.client import run\n"
                 "with run.ring_kept(paths.dirs()):\n    print('ready', flush=True)\n"
                 "    time.sleep(60)\n")
        command = subprocess.Popen([sys.executable, "-c", holds], stdout=subprocess.PIPE,
                                   cwd=Path(__file__).parent.parent)
        self.addCleanup(self.ended, command)
        self.assertEqual(command.stdout.readline().strip(), b"ready")
        self.assertTrue(client_run.ring_is_kept(self.dirs))
        self.ended(command)
        self.assertEqual(self.there(), self.before)
        with mock.patch.object(api.Api, "status", return_value={"time": 0}), mock.patch.object(
                api.Api, "upload_stands", return_value={"complete": True}) as asked:
            client_run.deliver_the_rest(self.dirs)
        self.assertEqual([call.args[0] for call in asked.mock_calls], self.names)

    @unittest.skipUnless(os.name == "posix", "makes a link")
    def test_no_pass_is_made_over_a_ring_behind_a_link_whatever_was_answered(self):
        """The plan says that nothing there is delivered or deleted. So the recorder ends before the
        server is told, and makes no pass."""
        away, order = self.tmp / "films", []
        self.covered.parent.rename(away)
        os.symlink(away, self.covered.parent)

        def stop(*_):
            order.append(client_run.ring_is_kept(self.dirs))
            self.assertIsNone(client_run.deliver_the_rest(self.dirs))
            return []

        def leave(*_, **more):
            order.append("told")
            return api.TOLD

        with mock.patch.object(autostart, "runs", lambda role: role == "client" and not order), \
                mock.patch.object(uninstall, "_stop", stop), \
                mock.patch.object(api.Api, "leave", side_effect=leave), \
                mock.patch.object(api.Api, "delete", return_value={"number": 1}), \
                mock.patch.object(api.Api, "upload_stands") as asked:
            self.uninstall("--yes", "--delete-data")
        self.assertEqual((order, asked.mock_calls), ([True, "told"], []))
        self.assertEqual([one.name for one in ring.list_segments(away)],
                         [self.covered.name, *self.names])

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_link_in_the_place_of_the_lock_is_not_followed(self):
        """The pairing stays then, and the recorder ends as it does without this command."""
        kept, away = client_run.kept_dir(self.dirs), self.tmp / "elsewhere"
        away.mkdir()
        kept.mkdir()
        for path, target in ((kept / "recorder.lock", away / "x"), (kept, away)):
            with self.subTest(path.name):
                if path == kept:
                    files.remove(kept / "recorder.lock")
                    kept.rmdir()
                os.symlink(target, path)
                self.kept.clear()
                self.assertEqual((self.ends(), self.kept), (set(), [False]))
                self.assertEqual((os.readlink(path), os.listdir(away)), (str(target), []))

    def test_the_lock_leaves_no_directory_that_was_not_there(self):
        """Somebody can have removed the state directory while the recorder runs."""
        shutil.rmtree(self.dirs.state)
        with client_run.ring_kept(self.dirs):
            self.assertTrue(client_run.ring_is_kept(self.dirs))
        self.assertFalse(self.dirs.state.exists())

    def test_a_lock_that_cannot_be_made_leaves_nothing_behind(self):
        """On a disk that locks no file, with a state directory there and without one."""
        for there in (True, False):
            with self.subTest(there):
                if not there:
                    shutil.rmtree(self.dirs.state)
                before = self.there()
                with mock.patch.object(supervisor, "_lock", side_effect=OSError(
                        errno.ENOLCK, "No locks available")), \
                        self.assertRaisesRegex(OSError, "No locks available"), \
                        client_run.ring_kept(self.dirs):
                    self.fail("the ring is not kept")
                self.assertEqual(self.there(), before)
                self.assertFalse(client_run.kept_dir(self.dirs).exists())
                self.assertEqual(self.dirs.state.exists(), there)

    def test_a_second_command_leaves_the_lock_of_the_first(self):
        with client_run.ring_kept(self.dirs):
            with self.assertRaisesRegex(OSError, "another program holds it"), \
                    client_run.ring_kept(self.dirs):
                self.fail("the ring is kept twice")
            self.assertTrue(client_run.ring_is_kept(self.dirs))

    def test_two_commands_at_once_do_not_both_go_on(self):
        with client_run.ring_kept(self.dirs):
            with self.assertRaisesRegex(OSError, "another program holds it"):
                self.ends()

    def test_without_a_recorder_that_runs_nothing_is_made_for_it(self):
        self.assertEqual((self.ends(runs=False), self.kept), (set(), []))
        self.assertFalse(client_run.kept_dir(self.dirs).exists())

    def test_a_recorder_that_does_not_end_delivers_nothing_for_the_command(self):
        """Its newest files are open, and its own loop has the ring. So the server is not told that
        the computer leaves either. It can also end only while the command goes on with the rest."""
        def agents(*_):
            self.kept.append(client_run.ring_is_kept(self.dirs))
            self.assertIsNone(client_run.deliver_the_rest(self.dirs))

        with mock.patch.object(autostart, "runs", lambda role: role == "client"), \
                mock.patch.object(uninstall, "_stop", return_value=["it did not"]), \
                mock.patch.object(uninstall, "_leave_agents", side_effect=agents), \
                mock.patch.object(api.Api, "leave", return_value=api.TOLD) as told, \
                mock.patch.object(api.Api, "delete", return_value={"number": 1}), \
                mock.patch.object(api.Api, "upload_stands") as asked:
            _, out, _ = self.uninstall("--yes")
        self.assertEqual((told.mock_calls, asked.mock_calls, self.kept), ([], [], [True]))
        self.assertFalse(client_run.kept_dir(self.dirs).exists())
        self.assertEqual(out.count("The recorder still runs."), 1)
        self.assertNotIn("Delivering", out)


class Unheld(Steps):
    """A recorder runs whose recordings stay, and the lock that keeps them in the ring while it ends
    cannot be made. It is not ended, and the computer stays paired as long as it runs."""

    NOT_ENDED = ("At its end it delivers once more, which can take recordings out of the ring that "
                 "stay, and the lock that keeps them there cannot be made: ")
    HEAD = "JobOS is not wholly removed from this computer.\n"
    PAIRED = "This computer stays paired with Acme Ltd, "
    STAY = "JobOS's directories and the recordings stay as they are"

    def refused(self, recorder, home, *words):
        """Run the command beside this recorder. Returns the plan, which is all that it says, after
        a look at what it must not have changed below `home`: everything, and that the recorder
        runs."""
        before = listing(home)
        status, plan, _ = self.uninstall("--yes", *words)
        self.assertEqual((status, recorder.poll(), listing(home)), (1, None, before))
        self.assertTrue(plan.startswith("Nothing of JobOS can be removed from this computer now."))
        self.assertTrue(plan.endswith(
            "\nNothing was removed. Once what stands above is put right, "
            f"`{uninstall._jobos('uninstall', *words)}` goes on.\n"), plan)
        for untrue in ("the recorder, which runs now", "the pairing with", "working files",
                       "the tool `jobos` of uv"):
            self.assertNotIn(untrue, plan)
        return plan

    def goes_on(self, said, *expected):
        """Do what a sentence says: run the commands of JobOS in it, in their order."""
        lines = re.findall("`(jobos [^`]*)`", said)
        self.assertEqual([line.partition(uninstall._jobos())[2].strip() for line in lines],
                         list(expected))
        for line in lines:
            # Nobody is there to answer what `--yes` does not, also where the tests have a window.
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.chdir(self.here), \
                    mock.patch.object(Terminal, "interactive", return_value=False):
                words = shlex.split(line)[1:]
                status = cli.main([*words, *["--yes"] * ("uninstall" in words)])
            self.assertEqual(status, 0, f"{line}\n{out.getvalue()}")

    def of_another_server(self):
        """This computer is paired with a server of another home, which runs. Returns the names of
        what that has of it, each time anew."""
        with self.copy(self.tmp / "of the server"):
            if not self.served:
                self.server_is_here()
                self.server_runs()
            store = Store(server_run.store_path(self.dirs))
            try:
                own, token = store.pair(store.invite("acme"), "desk", "linux")
            finally:
                store.close()
            address = f"http://127.0.0.1:{running.find(self.dirs)['port']}"
            archive = self.dirs.data / "jobs" / "acme" / "recordings" / own.id
        self.served = True
        self.paired(address, own.id, token)
        return lambda: [path.name for path in archive.rglob("*.mkv")]

    @unittest.skipUnless(os.name == "posix", "makes links, and ends a program with a signal")
    def test_a_disk_that_was_taken_away_while_the_recorder_runs(self):
        """A link to nothing is in the place of the state directory, or above it. The plan says so
        of both, and the way that it gives leads on. On that disk is the list of what the person has
        had deleted. No server gets that on the way, from the recorder at its end or from a
        command."""
        above = self.dirs.state.parent != self.dirs.data.parent     # of this directory alone
        self.served = False
        for number, words in enumerate(([], ["--delete-data"], *([[]] if above else []))):
            home = self.home if number == 2 else self.tmp / f"copy {number}"
            with self.subTest(number=number), \
                    contextlib.nullcontext() if number == 2 else self.copy(home):
                has = self.of_another_server()
                deleted, kept = self.recording(start=T0 - 900), self.recording()
                deletions.add(self.dirs, T0 - 900, T0 - 600, pairing.load(self.dirs))
                recorder = self.recorder(delivers=True)
                link = self.dirs.state.parent if number == 2 else self.dirs.state
                disk = self.tmp / f"disk {number}"
                away = os.path.realpath(self.tmp / f"away {number}")
                link.rename(disk)
                os.symlink(away, link)
                plan = self.refused(recorder, home, *words)
                leave = [] if number == 2 else ["client leave"]
                said = (f"The recorder is not ended. {self.NOT_ENDED}{link} is a link to "
                        f"{away}, and nothing is found there.\n")
                [stays] = [line for line in plan.splitlines() if line.startswith(self.PAIRED)]
                self.assertIn(f"{said}{stays}\n", plan)
                self.assertNotIn("no recording is delivered any more", plan)
                ends, again = "pairing" if leave else "recorder", " ".join(("uninstall", *words))
                self.assertIn(f"{self.STAY} until the {ends} has ended. ", stays)
                first, once, then = stays.partition(f" Once {away} is there again, ")
                self.assertEqual(bool(once), bool(leave))
                if leave:
                    self.goes_on(first, "client stop")
                    self.assertEqual((recorder.poll(), has()), (0, []))
                    disk.rename(away)
                    self.goes_on(then, "client leave" + " --delete-recordings" * bool(words), again)
                else:
                    self.goes_on(stays, "client stop", again)
                self.assertEqual((recorder.poll(), pairing.load(self.dirs)), (0, None))
                # A deletion does not go on behind a link. What it is for stays with the list, and
                # goes where the recordings were to be deleted. Then no server is offered one.
                self.assertEqual((has(), deleted.exists(), kept.exists()),
                                 ([] if words else [kept.name], not words, False) if leave else (
                                     [], True, True))

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "needs a directory that is shut")
    def test_a_state_directory_that_takes_no_file(self):
        """The pairing cannot end there without a recorder either, so what has to be put right comes
        first. Where the directory is gone, and the one above takes none, the recorder has to end
        and nothing else."""
        for name, leave, waits in (("there", [], True), ("behind-a-link", ["client leave"], True),
                                   ("gone", [], False)):
            with self.subTest(name), self.copy(self.tmp / name):
                self.paired("http://127.0.0.1:9")
                kept, recorder = self.recording(), self.recorder(delivers=True)
                state = shut = self.dirs.state
                if name == "gone":
                    shutil.rmtree(state)
                    shut = state.parent
                elif name == "behind-a-link":
                    state.rename(self.tmp / "disk")
                    os.symlink(self.tmp / "disk", state)
                shut.chmod(0o500)
                self.addCleanup(lambda shut=shut: shut.exists() and shut.chmod(0o700))
                plan = self.refused(recorder, self.tmp / name)
                said = (f"The recorder is not ended. {self.NOT_ENDED}no file can be made in "
                        f"{shut}.\n")
                [stays] = [line for line in plan.splitlines() if line.startswith(self.PAIRED)]
                self.assertIn(f"{said}{stays}\n", plan)
                first, _, then = stays.partition(f" Once files can be made in {state}, ")
                if waits:
                    self.goes_on(first, "client stop")
                    self.assertEqual(recorder.poll(), 0)
                    shut.chmod(0o700)
                    self.goes_on(then, *leave, "uninstall")
                else:
                    self.goes_on(first, "client stop", "uninstall")
                self.assertEqual((recorder.poll(), pairing.load(self.dirs), kept.exists()),
                                 (0, None, True))

    def refuses(self, error, *words, runs=True):
        """Run the command where the system refuses the lock with `error`, which no look tells.
        Returns the plan and the summary."""
        with mock.patch.object(uninstall, "_runs", lambda role, *_: role == "client" and runs), \
                mock.patch.object(supervisor, "_lock", side_effect=error), \
                mock.patch.object(uninstall, "_stop", return_value=[]) as self.stopped, \
                mock.patch.object(api.Api, "leave", return_value=api.TOLD) as self.told:
            status, out, _ = self.uninstall("--yes", *words)
        self.assertEqual(status, 1)
        plan, _, summary = out.partition(self.HEAD)
        self.assertNotIn("The recorder is not ended", plan)
        return plan, summary

    def test_a_disk_that_locks_no_file(self):
        """The plan cannot know it. Nothing is left of the lock, and nobody is asked anything."""
        self.paired()
        self.recording()
        self.entry("client")
        place = client_run.kept_dir(self.dirs)
        for error, says, then in (
                (OSError(errno.ENOLCK, "No locks available"),
                 f"{self.STAY} until the recorder has ended.",
                 "After that `jobos uninstall` goes on."),
                (PermissionError(errno.EACCES, "Permission denied"), f"{self.STAY}.",
                 f"Once files can be made in {self.dirs.state}, `jobos uninstall` goes on.")):
            with self.subTest(error):
                before = {path: known[0::3] for path, known in listing(self.home).items()}
                with mock.patch.object(uninstall, "_remove_application") as application:
                    _, summary = self.refuses(error)
                self.assertEqual({path: known[0::3] for path, known in listing(self.home).items()},
                                 before)
                self.assertEqual((self.stopped.mock_calls, self.told.mock_calls), ([], []))
                self.assertEqual(application.call_args.args[2], {"client"}, "it stays as well")
                self.assertIn(
                    "Could not be removed:\n  The recorder is not ended, and the systemd user unit "
                    "jobos-client.service stays, which starts it at login. "
                    f"{self.NOT_ENDED}{place} cannot be used: {error.strerror}.\n"
                    f"  {self.PAIRED}and {says} `jobos client stop` ends the recorder. {then}\n",
                    summary)

    @unittest.skipUnless(os.name == "posix", "makes a link, and ends a program with a signal")
    def test_a_recorder_of_a_computer_that_is_not_paired_ends(self):
        """It delivers nothing at its end, so nothing has to keep it from the ring."""
        paths.prepare(self.dirs)
        kept, recorder = self.recording(), self.recorder()
        self.dirs.state.rename(self.tmp / "disk")
        os.symlink(self.tmp / "away", self.dirs.state)
        _, out, _ = self.uninstall("--yes")
        self.assertIsNotNone(recorder.poll())
        self.assertTrue(kept.exists())
        self.assertNotIn("is not ended", out)

    def test_who_has_the_recordings_deleted_too_needs_no_lock(self):
        """What the recorder takes out of the ring at its end was to go. It ends as before."""
        self.paired()
        self.recording()
        with mock.patch.object(client_run, "deliver_the_rest"):
            _, summary = self.refuses(OSError(errno.ENOLCK, "No locks available"), "--delete-data")
        self.assertEqual(len(self.stopped.mock_calls), 1)
        self.assertNotIn("The recorder is not ended", summary)

    def test_a_recorder_of_which_it_cannot_be_told_is_not_ended_either(self):
        self.paired()
        _, summary = self.refuses(OSError(errno.ENOLCK, "No locks available"), runs=None)
        self.assertEqual(self.stopped.mock_calls, [])
        self.assertIn("  The recorder, if it runs, which cannot be told, is not ended. "
                      f"{self.NOT_ENDED}", summary)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_what_the_recorder_uses_beside_its_files_is_not_said_to_go(self):
        """The helper application of a Mac, and the tab in which the recorder reads chats."""
        self.paired()
        self.dirs.state.rename(self.tmp / "disk")
        os.symlink(self.tmp / "away", self.dirs.state)
        things = {"_about_application": "the application", "_about_reader": "the reader's tab"}
        for runs in (True, False):
            with self.subTest(runs), mock.patch.multiple(uninstall, **{
                    name: lambda *_, what=what: [uninstall.Thing(what)]
                    for name, what in things.items()}), \
                    mock.patch.object(uninstall, "_runs",
                                      lambda role, *_: role == "client" and runs):
                said = str(uninstall.look(self.dirs).removed)
                for what in things.values():
                    self.assertEqual(what in said, not runs)


class StillRuns(Steps):
    """A recorder has not ended, for whatever reason. Its files are open, so nothing of the ring can
    be offered to the server, and the computer stays paired until it has ended."""

    WAITS = "\n  This computer stays paired with Acme Ltd until the recorder has ended. "
    LATE = (" As long as it runs it delivers as before, and what the server has then leaves this "
            "computer.")

    def runs_beside(self, *words):
        """The command, beside a server that takes everything. Returns its status and its output,
        what was offered to the server and how often it was told that the computer leaves."""
        with mock.patch.object(api.Api, "leave", return_value=api.TOLD) as told, \
                mock.patch.object(api.Api, "status", return_value={"time": 0}), \
                mock.patch.object(api.Api, "upload_stands",
                                  return_value={"complete": True}) as asked:
            status, out, _ = self.uninstall("--yes", *words)
        return status, out, [call.args[0] for call in asked.mock_calls], len(told.mock_calls)

    @unittest.skipUnless(os.name == "posix", "a program that takes no signal is one of its own")
    def test_a_recorder_that_does_not_end_keeps_the_pairing_until_it_has(self):
        """The next run does with the recordings what the plan of the first one had said."""
        for number, words in enumerate(((), ("--delete-data",))):
            home = self.tmp / f"copy {number}"
            with self.subTest(words), self.copy(home), \
                    mock.patch.object(client_cli, "STOP_SECONDS", 0.5):
                self.paired()
                recorded = [self.recording(start=T0 + 300 * one) for one in range(2)]
                recorder = self.recorder(minds=False)
                again = uninstall._jobos("uninstall", *words)
                self.listed = [uninstall.Process(recorder.pid, 1, "client", self.dirs)]
                before = {path: known[0::3] for path, known in listing(home).items()}
                status, out, asked, told = self.runs_beside(*words)
                self.assertEqual((status, asked, told, recorder.poll()), (1, [], 0, None))
                self.assertEqual({path: known[0::3] for path, known in listing(home).items()},
                                 before)
                plan, _, summary = out.partition("JobOS is not wholly removed from this computer.")
                self.assertIn("; 2 recordings are offered to it first", plan)
                self.assertIn(
                    "\n  The recorder still runs. End it with Ctrl-C in the terminal that it runs "
                    "in. The reason: the recorder did not end within 0.5 seconds. Until then "
                    f"everything that the recorder uses stays. `{again}` then goes on with it."
                    f"{self.WAITS}2 recordings that no server has are offered to it when "
                    f"`{again}` goes on.{'' if words else self.LATE}\n", summary)
                self.assertIn("\n  JobOS's directories stay as they are: ", summary)
                self.ended(recorder)
                self.listed = []
                status, out, asked, told = self.runs_beside(*words)
                self.assertEqual((asked, told), ([one.name for one in recorded], 1))
                self.assertIsNone(pairing.load(self.dirs))
                self.assertEqual([one.exists() for one in recorded], [not words] * 2)

    def test_a_recorder_of_which_it_cannot_be_told_keeps_it_as_well(self):
        self.paired()
        self.recording()
        for words in ((), ("--delete-data",)):
            with self.subTest(words), mock.patch.object(
                    uninstall, "_runs", lambda role, *_: None if role == "client" else False):
                status, out, asked, told = self.runs_beside(*words)
                self.assertEqual((status, asked, told), (1, [], 0))
                self.assertIsNotNone(pairing.load(self.dirs))
                self.assertIn(f"{self.WAITS}1 recording that no server has is offered to it when "
                              f"`{uninstall._jobos('uninstall', *words)}` goes on."
                              f"{'' if words else self.LATE}\n", out)

    def test_a_recorder_that_has_ended_does_not_keep_it_whatever_can_start_it_again(self):
        """It is asked to end while the computer is still paired, and while it can make no pass of
        its own, whatever was answered."""
        for number, words in enumerate(((), ("--delete-data",))):
            with self.subTest(words), self.copy(self.tmp / f"copy {number}"):
                self.paired()
                recorded, ended = self.recording(), []

                def stop(*_):
                    ended.append((pairing.load(self.dirs) is not None,
                                  client_run.ring_is_kept(self.dirs)))
                    return []

                # Not in the look, after which no answer has the recordings removed.
                with mock.patch.object(uninstall, "_stop", stop), mock.patch.object(
                        uninstall, "_at_login", lambda *_: (
                            "", ("Mine starts it.",) if ended else ())), \
                        mock.patch.object(uninstall, "_runs", lambda role, *_: (
                            role == "client" and not ended)):
                    status, out, asked, told = self.runs_beside(*words)
                self.assertEqual((status, ended, asked, told),
                                 (1, [(True, True)], [recorded.name], 1))
                self.assertIsNone(pairing.load(self.dirs))
                self.assertNotIn("This computer stays paired", out)

    def test_it_is_asked_as_jobos_client_stop_asks_and_in_no_other_way(self):
        ring_ = uninstall.look(self.dirs).ring
        with mock.patch.object(client_cli, "_recorder_pid", return_value=4711), \
                mock.patch.object(client_cli, "_stop", return_value=0) as asked, \
                mock.patch.object(os, "kill") as sent:
            for system in ("win32", "darwin", "linux"):
                with self.subTest(system), \
                        mock.patch.object(autostart, "_system", return_value=system):
                    self.assertEqual(uninstall._stop("client", self.dirs, ring_), [])
                    self.assertEqual((sent.mock_calls, len(asked.mock_calls)), ([], 1))
                asked.reset_mock()

    def test_a_line_that_nobody_has_tried_is_given(self):
        """The list of the programs shows the recorder. It has not been sent the signal of `kill`
        yet where no status file names it, or where its settings do not say in which directory that
        file is. On Windows no signal is sent at all, and none to a server on any system."""
        self.listed = [uninstall.Process(4711, 1, "client", self.dirs)]
        way = ("The recorder still runs. End it with Ctrl-C in the terminal that it runs in, or "
               "with `kill 4711`. ")
        self.assertTrue(self.report().left[0].startswith(f"{way}Until then "))
        plan = uninstall.look(self.dirs)
        with mock.patch.object(client_cli, "_recorder_pid", return_value=4711):
            self.assertEqual(uninstall._or_with("client", 4711, plan), ".")
            self.assertEqual(uninstall._or_with("server", 4711, plan), ", or with `kill 4711`.")
            with mock.patch.object(autostart, "_system", return_value="win32"):
                self.assertEqual(uninstall._or_with("client", 4711, plan),
                                 ", or with `taskkill /T /F /PID 4711`.")
            files.write_json(self.dirs.config / "recorder.json", {"root": "recordings"})
            self.assertTrue(self.report().left[0].startswith(f"{way}The reason: "))


class Roles(Steps):
    def test_a_role_that_does_not_run_loses_what_starts_it(self):
        ways = [self.entry(role) for role in uninstall.ROLES]
        other = self.neighbor(ways[0].path, "mine.service")
        before = len(self.changes())
        report = self.report()
        self.assertEqual(report.removed, [
            "Nothing starts the recorder at login any more: the systemd user unit "
            "jobos-client.service is removed.",
            "Nothing starts the server at login any more: the systemd user unit "
            "jobos-server.service is removed."])
        self.assertEqual((report.left, self.still), ([], set()))
        self.assertEqual(self.said, ["Removing what starts the recorder at login.",
                                     "Removing what starts the server at login."])
        self.assertEqual(self.changes()[before:], disabled("client") + disabled("server"))
        self.assertEqual(os.listdir(other.parent), [other.name])
        self.whole(other)

    LINK = "the link {}, with which systemd started the {} at login and whose unit is gone, in {}"
    LINK_IS_GONE = ("{} is removed. With that link systemd started the {} at login, and the unit "
                    "that it leads to is not there any more.")

    def wanted(self, role, to=None):
        """The link that systemd makes for the unit of this role where it starts it at login. It
        leads to that unit, or to `to`."""
        path = autostart._Systemd(role).path
        link = path.parent / "default.target.wants" / path.name
        link.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(to or path, link)
        return link

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_the_links_of_systemd_go_also_where_somebody_has_removed_the_units(self):
        """They lead to nothing and are JobOS's own. One of that name that leads elsewhere is a
        person's, and one of another home is that one's."""
        for to in (None, f"../{autostart._Systemd('server').unit}"):
            with self.subTest(to):
                links = [self.wanted("client"), self.wanted("server", to)]
                other = links[0].with_name("jobos-0123abcd-client.service")
                os.symlink(links[0].parent.parent / other.name, other)
                self.assertEqual([str(thing) for thing in uninstall.look(self.dirs).removed], [
                    self.LINK.format(link.name, noun, link.parent)
                    for noun, link in zip(("recorder", "server"), links)])
                status, out, _ = self.uninstall("--yes")
                self.assertEqual((status, [os.path.lexists(one) for one in links]),
                                 (0, [False] * 2))
                for noun, link in zip(("recorder", "server"), links):
                    self.assertIn(f"  {self.LINK_IS_GONE.format(link, noun)}\n", out)
                self.assertTrue(other.is_symlink())
                other.unlink()
        link = self.wanted("client", self.tmp / "my own.service")
        self.assertEqual(uninstall.look(self.dirs).removed, ())
        self.uninstall("--yes")
        self.assertTrue(link.is_symlink())

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_the_link_of_a_role_that_is_not_ended_is_left_with_it(self):
        """A server that this computer is still paired with, or a recorder that is not ended. The
        next run finds the link."""
        for role, other in (("server", "client"), ("client", "server")):
            with self.subTest(role), self.copy(self.tmp / f"of the {role}"):
                [(own, token)] = self.server_is_here(["desk"])
                self.paired(client=own.id, token=token)
                left, goes = self.wanted(role), self.wanted(other)
                shut = mock.patch.object(uninstall, "_no_lock", lambda dirs: uninstall.Unheld(
                    "x", dirs.state))
                if role == "server":
                    self.dirs.state.rename(self.tmp / "disk")
                    os.symlink(self.tmp / "disk", self.dirs.state)
                    shut = contextlib.nullcontext()
                else:
                    self.recorder()
                    self.server_runs()
                with shut:
                    removed = str(uninstall.look(self.dirs).removed)
                    self.uninstall("--yes")
                self.assertEqual((left.name in removed, left.is_symlink()), (False, True))
                if role == "server":
                    self.assertEqual((goes.name in removed, goes.is_symlink()), (True, False))

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_link_whose_unit_is_there_goes_with_the_unit(self):
        """As systemd's own command removes it. Where the unit stays, the link does."""
        self.entry("client")
        link = self.wanted("client")
        self.assertNotIn("the link ", str(uninstall.look(self.dirs).removed))
        with mock.patch.dict(os.environ, {"FAKE_FAILS": "disable"}):
            self.uninstall("--yes")
        self.assertTrue(link.is_symlink())
        self.assertEqual(self.uninstall("--yes")[0], 0)
        self.assertFalse(link.is_symlink())

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "shuts a directory")
    def test_a_link_of_systemd_that_cannot_be_removed_is_named_with_its_line(self):
        link = self.wanted("server")
        link.parent.chmod(0o500)
        self.addCleanup(link.parent.chmod, 0o700)
        status, out, _ = self.uninstall("--yes")
        self.assertEqual(status, 1)
        self.assertEqual(out.count(
            f"  {link} cannot be used: Permission denied. With that link systemd started the "
            f"server at login. `rm {shlex.quote(str(link))}` removes it.\n"), 1, "it is said once")
        self.assertNotIn("is removed. With that link", out)

    def test_with_nothing_there_nothing_is_ended_and_nothing_is_said(self):
        report = self.report()
        self.assertEqual((report, self.still, self.said), (uninstall.Report(), set(), []))
        self.assertIsNone(self.manager())

    @unittest.skipUnless(os.name == "posix", "ends a program with a signal")
    def test_a_recorder_that_its_entry_started_ends_with_the_entry(self):
        recorder = self.recorder()
        self.entry("client")
        self.tool("systemctl", "--user", "restart", UNITS["client"])
        asked = autostart._do

        def systemd(name, *words):
            if "--now" in words:
                recorder.terminate()
                recorder.wait()
            asked(name, *words)

        with mock.patch.object(autostart, "_do", systemd), \
                mock.patch.object(client_cli, "_stop") as stop:
            report = self.report()
        self.assertEqual(stop.mock_calls, [], "there was nothing left to end")
        self.assertEqual(report.removed, [
            "The recorder has ended, and nothing starts it at login any more: the systemd user "
            "unit jobos-client.service is removed."])
        self.assertEqual((report.left, self.still), ([], set()))

    @unittest.skipUnless(os.name == "posix", "ends a program with a signal")
    def test_roles_that_a_person_started_are_ended_as_the_stop_commands_end_them(self):
        recorder, server = self.recorder(), self.server_runs()
        self.entry("server")
        report = self.report()
        self.assertEqual(recorder.poll(), -signal.SIGTERM)
        self.assertFalse(server.is_alive() and running.find(self.dirs))
        self.assertEqual(report.removed, [
            "The recorder has ended.",
            "The server has ended, and nothing starts it at login any more: the systemd user unit "
            "jobos-server.service is removed."])
        self.assertEqual(self.said, ["Ending the recorder.", "Ending the server."])
        self.assertEqual((report.left, self.still), ([], set()))

    @unittest.skipUnless(os.name == "posix", "ends a program with a signal")
    def test_a_recorder_that_does_not_end_is_named_with_the_way_to_end_it(self):
        recorder = self.recorder(minds=False)
        self.listed = [uninstall.Process(recorder.pid, 1, "client", self.dirs)]
        with mock.patch.object(client_cli, "STOP_SECONDS", 0.5):
            report = self.report()
        self.assertIsNone(recorder.poll())
        self.assertEqual(self.still, {"client"})
        self.assertEqual(report.removed, [])
        self.assertEqual(report.left, [
            "The recorder still runs. End it with Ctrl-C in the terminal that it runs in. The "
            "reason: the recorder did not end within 0.5 seconds. Until then everything that the "
            "recorder uses stays. `jobos uninstall` then goes on with it."])

    def test_a_server_that_does_not_end_is_named(self):
        self.server_runs()
        for ended, why in ((False, "the server did not end within 15 seconds"),
                           (running.Refused("what answers did not show it"),
                            "what answers did not show it"),
                           (PermissionError(13, "Permission denied", "/x/owner-token"),
                            "/x/owner-token cannot be used: Permission denied")):
            with self.subTest(why=why), mock.patch.object(
                    running, "stop", side_effect=[ended]):
                report = self.report()
                self.assertEqual(self.still, {"server"})
                self.assertEqual(report.left, [
                    "The server still runs. End it with Ctrl-C in the terminal that it runs in. "
                    f"The reason: {why}. Until then everything that the server uses stays. `jobos "
                    "uninstall` then goes on with it."])

    def wrote(self, held, name="server.json"):
        """The file in which the server says of itself that it runs."""
        path = paths.prepare(self.dirs).state / name
        path.write_text(held if isinstance(held, str) else json.dumps(held), encoding="utf-8")
        return path

    def test_whether_a_server_runs_is_told_or_not(self):
        ended = subprocess.Popen([sys.executable, "-c", ""])
        ended.wait()
        self.assertIs(running.runs(self.dirs), False)
        with socket.create_server(("127.0.0.1", 0)) as silent, \
                mock.patch.object(running, "ANSWER_SECONDS", 0.2):
            port = silent.getsockname()[1]
            for held, told in (({"pid": ended.pid, "port": port}, False),
                               ({"pid": os.getpid(), "port": port}, None),
                               ({"pid": os.getpid()}, None), ("{", None), ("[]", None), ({}, None),
                               ({"pid": "x", "port": port}, None)):
                with self.subTest(held):
                    self.wrote(held)
                    self.assertIs(running.runs(self.dirs), told)
                    self.assertIsNone(running.find(self.dirs))
        self.server_runs()
        self.assertIs(running.runs(self.dirs), True)
        with mock.patch.object(files, "read_json", side_effect=PermissionError(13, "x")):
            self.assertIsNone(running.runs(self.dirs))

    def test_a_server_that_does_not_answer_is_told_by_the_list_of_the_programs(self):
        """A number can belong to another program by now, which holds nothing. Where the list shows
        none, or shows no command line under the number, everything stays."""
        path = self.wrote({"pid": os.getpid(), "port": 1})
        untold = ("Whether the server runs cannot be told. End it with Ctrl-C in the terminal that "
                  f"it runs in. It says that it does in {path}, and nothing answers for it in "
                  "time. If it does not run, delete that file.")
        runs = "The server still runs. End it with Ctrl-C in the terminal that it runs in."
        for listed, said in (
                ([], None), ([uninstall.Process(os.getpid(), 1, "client", None)], None),
                ([uninstall.Process(os.getpid() + 1, 1, "", None)], None),
                (None, untold), ([uninstall.Process(os.getpid(), 1, "", None)], untold),
                ([uninstall.Process(os.getpid(), 1, "server", None)], runs)):
            with self.subTest(listed):
                self.listed = listed
                report = self.report()
                self.assertEqual(self.still, {"server"} if said else set())
                self.assertEqual(self.said, ["Ending the server."] if said else [])
                self.assertEqual(report.left, [] if said is None else [
                    f"{said} Until then everything that the server uses stays. `jobos uninstall` "
                    "then goes on with it."])

    def test_a_role_that_cannot_be_told_and_then_does_not_run_is_said_as_that(self):
        path, looks = self.wrote("{"), []

        def processes():
            looks.append(1)
            if len(looks) == 7:
                path.unlink()
            return None

        with mock.patch.object(uninstall, "_processes", processes), \
                mock.patch.object(uninstall, "GONE_SECONDS", 30), \
                mock.patch.object(uninstall.time, "sleep") as waits:
            report = self.report()
        self.assertEqual((report.removed, self.still), (["The server does not run."], set()))
        self.assertTrue(waits.mock_calls)

    def test_a_recorder_that_cannot_be_told_is_treated_as_one_that_runs(self):
        """Its ring is kept while it is asked to end, and what keeps it from being asked is said."""
        self.paired("http://127.0.0.1:1")
        plan, report, kept = uninstall.look(self.dirs), uninstall.Report(), []

        def stop(*_):
            kept.append(client_run.ring_is_kept(self.dirs))
            return []

        with mock.patch.multiple(uninstall, _stop=stop, _runs=lambda role, *_: None), \
                contextlib.ExitStack() as held:
            self.assertEqual(uninstall._end_recorder(plan, True, report, mock.Mock(), held),
                             {"client"})
            kept.append(client_run.ring_is_kept(self.dirs))
        self.assertEqual(kept, [True, True])
        self.assertEqual(report.left, [
            "Whether the recorder runs cannot be told. End it with Ctrl-C in the terminal that it "
            "runs in. Until then everything that the recorder uses stays. `jobos uninstall` then "
            "goes on with it."])
        files.write_json(self.dirs.config / "recorder.json", {"root": "recordings"})
        self.listed = None
        self.assertIn(" The reason: it is found by its ring, for which its settings give no whole "
                      "path. ", self.report().left[0])

    def test_a_process_whose_home_is_not_told_is_in_no_line_that_ends_one(self):
        """Unless the role has answered for the number: by now it can be another program's."""
        plan = uninstall.look(self.dirs)
        for listed, number in ((uninstall.Process(4711, 1, "server", self.dirs), 4711),
                               (uninstall.Process(4711, 1, "server", None), None),
                               (uninstall.Process(4712, 1, "server", None), None)):
            with self.subTest(listed):
                self.wrote({"pid": 4711, "port": 1})
                self.listed = [listed]
                self.assertEqual(uninstall._running("server", plan)[1], number)
        self.listed = [uninstall.Process(4700, 1, "server", None),
                       uninstall.Process(4711, 4700, "server", None)]
        with mock.patch.object(running, "find", return_value={"pid": 4711}):
            self.assertEqual(uninstall._running("server", plan), (True, 4700))

    @unittest.skipUnless(os.name == "posix", "ends a program with a signal")
    def test_a_recorder_is_named_by_when_its_process_started(self):
        recorder = self.recorder()
        plan = uninstall.look(self.dirs)
        self.listed = [uninstall.Process(recorder.pid, 1, "client", None)]
        self.assertEqual(uninstall._running("client", plan), (True, recorder.pid))
        status = pairing.ring_dir(self.dirs) / "status.json"
        files.write_json(status, {**files.read_json(status), "started": "another"})
        self.assertEqual(uninstall._running("client", plan), (True, None))

    def test_a_server_whose_process_takes_a_moment_to_go_has_ended(self):
        """A server removes its state file before its process has ended."""
        self.server_is_here()
        files.write_json(self.dirs.state / "server.json", {"pid": 4711, "port": 1})
        looks = []

        def processes():
            looks.append(1)
            if len(looks) == 3:
                (self.dirs.state / "server.json").unlink()
            return [uninstall.Process(4711, 1, "server", None)] if len(looks) < 6 else []

        with mock.patch.object(uninstall, "GONE_SECONDS", 30), \
                mock.patch.object(uninstall, "_processes", processes), \
                mock.patch.object(uninstall.time, "sleep"):
            report = self.report()
        self.assertEqual((report.removed, self.still), (["The server has ended."], set()))

    def test_an_entry_that_cannot_be_removed_is_named_with_the_way_to_remove_it(self):
        way = self.entry("server")
        with mock.patch.dict(os.environ, {"FAKE_FAILS": "disable"}):
            report = self.report()
        self.assertEqual(self.still, {"server"})
        self.assertTrue(way.exists())
        self.assertEqual(report.removed, [])
        self.assertEqual(report.left, [
            "What starts the server at login is still there: the systemd user unit "
            "jobos-server.service. `systemctl --user disable --now jobos-server.service` and then "
            f"`{uninstall._by_hand(way.path)}` remove it. The reason: `systemctl --user disable "
            "--now jobos-server.service` failed: Failed to disable unit: Access denied. Until then "
            "everything that the server uses stays. `jobos uninstall` then goes on with it."])

    def test_a_line_that_has_just_failed_says_where_it_works(self):
        """From a shell without the way to systemd that a login makes, as after `su`."""
        way = self.entry("server")
        with mock.patch.dict(os.environ, {"FAKE_NO_MANAGER": "yes"}):
            report = self.report()
        [left] = report.left
        self.assertIn(f"`{uninstall._by_hand(way.path)}` remove it. They work in a terminal of "
                      "your desktop, and not where this command ran: from there systemd is not "
                      "reached. The reason: ", left)
        self.assertIn("Failed to connect to bus: No medium found", left)

    def test_an_entry_that_went_is_said_where_its_role_runs_on(self):
        self.entry("server")
        self.server_runs()
        with mock.patch.object(running, "stop", side_effect=running.Refused("no")):
            report = self.report()
        self.assertEqual((report.removed, self.still), ([
            "The systemd user unit jobos-server.service is removed. It started the server at "
            "login."], {"server"}))

    def test_a_role_that_has_ended_is_said_where_its_entry_stays(self):
        self.entry("server")
        self.server_runs()
        with mock.patch.dict(os.environ, {"FAKE_FAILS": "disable"}):
            report = self.report()
        self.assertEqual((report.removed, self.still), (["The server has ended."], {"server"}))

    def test_an_entry_that_is_gone_although_a_step_failed_is_said_and_holds_nothing(self):
        self.entry("server")
        with mock.patch.dict(os.environ, {"FAKE_FAILS": "daemon-reload"}):
            report = self.report()
        self.assertEqual((self.still, report.removed), (set(), []))
        self.assertEqual(report.left, [
            "Of what started the server at login something may be left: `systemctl --user "
            "daemon-reload` failed: Failed to daemon-reload unit: Access denied."])

    def test_a_role_that_was_started_after_the_look_is_ended_too(self):
        plan, report = uninstall.look(self.dirs), uninstall.Report()
        self.assertEqual(plan.roles, ())
        self.server_runs()
        self.entry("client")
        self.assertEqual(uninstall._end_roles(plan, report, mock.Mock()), set())
        self.assertIsNone(running.find(self.dirs))
        self.assertEqual(len(report.removed), 2)

    @unittest.skipUnless(os.name == "posix", "ends a program with a signal")
    def test_a_role_that_was_started_again_meanwhile_is_said_once_to_have_ended(self):
        """While the plugin leaves an agent, which can take minutes. Something that starts it at
        login can have been made again as well."""
        leaves, has_entry, again = uninstall._leave_agents, False, []

        def starts(*arguments):
            again.append(self.recorder())
            if has_entry:
                self.entry("client")
            return leaves(*arguments)

        removed = f"the systemd user unit {UNITS['client']} is removed."
        for had_entry, has_entry, expected in (
                (False, False, ["The recorder has ended."]),
                (True, False, ["The recorder has ended, and nothing starts it at login any more: "
                               + removed]),
                (False, True, ["The recorder has ended.",
                               f"Nothing starts the recorder at login any more: {removed}"]),
                (True, True, ["The recorder has ended, and nothing starts it at login any more: "
                              + removed])):
            self.recorder()
            if had_entry:
                self.entry("client")
            with self.subTest(had_entry=had_entry, has_entry=has_entry), \
                    mock.patch.object(uninstall, "_leave_agents", starts):
                status, out, _ = self.uninstall("--yes")
                self.assertEqual((status, again[-1].poll()), (0, -signal.SIGTERM))
                self.assertEqual([line.strip() for line in out.splitlines()
                                  if " has ended" in line or " at login any more" in line],
                                 expected, out)

    def test_the_entry_and_the_role_of_another_home_are_left(self):
        other = self.tmp / "another"
        with self.copy(other):
            theirs = self.entry("server")
            self.server_runs()
        self.entry("server")
        self.report()
        self.assertEqual(self.still, set())
        with self.copy(other):
            self.assertTrue(theirs.exists())
            self.assertIsNotNone(running.find(paths.dirs()))


class Elsewhere(Steps):
    """The recorder is not at work in the ring that its settings name now: it waits in the default
    one for the disk of that ring, or they were changed since it was started. It has noted which
    ring it has claimed. The system does not show for which home it runs, as on a Mac."""

    def setUp(self):
        super().setUp()
        self.ring = self.dirs.data / "ring"
        (self.tmp / "other").mkdir()
        self.settings = {"a disk that is away": json.dumps({"root": str(self.tmp / "disk/ring")}),
                         "another ring": json.dumps({"root": str(self.tmp / "other")}),
                         "no whole path": json.dumps({"root": "recordings"}), "damaged": "{"}

    def runs_there(self, settings, **how):
        paths.prepare(self.dirs)
        recorder = self.recorder(root=self.ring, **how)
        files.write_json(pairing.ring_note(self.dirs), {"ring": str(self.ring)})
        self.put(self.dirs.config / "recorder.json").write_text(self.settings[settings])
        self.enterContext(mock.patch.object(uninstall, "_processes", lambda: [
            uninstall.Process(recorder.pid, 1, "client", None)] if recorder.poll() is None else []))
        return recorder

    def test_it_is_found_with_its_number(self):
        for settings in self.settings:
            with self.subTest(settings):
                recorder = self.runs_there(settings)
                plan = uninstall.look(self.dirs)
                self.assertEqual([(role.name, role.runs) for role in plan.roles],
                                 [("client", True)])
                self.assertEqual(uninstall._running("client", plan), (True, recorder.pid))
                self.ended(recorder)

    def test_where_no_start_is_told_its_lock_answers_for_its_number(self):
        """As on Windows. The one that holds the ring wrote the status there, with its number. Once
        it was ended from outside, the number can be that of another home's recorder."""
        self.settings["the ring that it is in"] = json.dumps({"root": str(self.ring)})
        self.enterContext(mock.patch.object(autostart, "_starts_are_told", lambda: False))
        self.enterContext(mock.patch.object(supervisor, "process_start", lambda _: None))
        for settings in ("another ring", "the ring that it is in"):
            with self.subTest(settings):
                recorder = self.runs_there(settings)
                plan = uninstall.look(self.dirs)
                self.assertEqual(uninstall._running("client", plan), (True, recorder.pid))
                self.ended(recorder)
                with mock.patch.object(uninstall, "_processes", lambda: [
                        uninstall.Process(recorder.pid, 1, "client", None)]):
                    self.assertEqual(uninstall._running("client", plan), (True, None))

    @unittest.skipUnless(os.name == "posix", "ends a program with a signal")
    def test_it_is_ended_as_any_other(self):
        for settings in self.settings:
            with self.subTest(settings):
                recorder = self.runs_there(settings)
                report = self.report()
                self.assertEqual((recorder.poll(), report.removed, report.left),
                                 (-signal.SIGTERM, ["The recorder has ended."], []))

    @unittest.skipUnless(os.name == "posix", "ends a program with a signal")
    def test_one_that_does_not_end_is_named(self):
        """Nobody is told to look for it by a ring that is not there."""
        for settings in self.settings:
            with self.subTest(settings), mock.patch.object(client_cli, "STOP_SECONDS", 1):
                recorder = self.runs_there(settings, minds=False)
                self.assertEqual(self.report().left, [
                    "The recorder still runs. End it with Ctrl-C in the terminal that it runs in. "
                    "The reason: the recorder did not end within 1 seconds. Until then everything "
                    "that the recorder uses stays. `jobos uninstall` then goes on with it."])
                self.ended(recorder)

    def test_a_note_that_a_recorder_has_left_is_none_of_one_that_runs(self):
        """A recorder that was killed leaves its note. One that runs now, and of which the system
        does not show the home, can be this home's all the same: nobody can look for it."""
        self.ended(self.runs_there("no whole path"))
        self.assertEqual(uninstall.look(self.dirs).roles, ())
        with mock.patch.object(uninstall, "_processes",
                               lambda: [uninstall.Process(4711, 1, "client", None)]):
            self.assertEqual([(role.name, role.runs) for role in uninstall.look(self.dirs).roles],
                             [("client", None)])


class ByHand(Steps):
    FOR_ANOTHER = ("`jobos mcp`", "`jobos server frame`", "an earlier `jobos uninstall` could",
                   "`jobos client leave` ends that, typed on ", "`jobos server revoke ")
    """What the texts of the command say of a command of JobOS that is not to be typed here: a name,
    one on another computer, and the one that `_jobos` takes the place of."""

    def test_each_command_of_jobos_is_for_the_home_of_this_run(self):
        self.assertEqual(uninstall._jobos("client", "leave"), "jobos client leave")
        home = self.tmp / "a home"
        for system, quoted in (("linux", f"'{home}'"), ("darwin", f"'{home}'"),
                               ("win32", f'"{home}"')):
            with self.copy(home), mock.patch.object(autostart, "_system", lambda: system):
                self.assertEqual(uninstall._jobos("uninstall"), f"jobos --home {quoted} uninstall")

    def test_a_home_that_is_named_from_where_the_command_starts_is_given_with_its_whole_path(self):
        """The line works from any directory. The system tells where a program was started by the
        real place, also where a link has led there, as to a Mac's temporary directory."""
        way, home = self.tmp, self.tmp / "a home"
        home.mkdir()
        if os.name == "posix":
            way = self.tmp / "way"
            os.symlink(self.tmp, way)
        if os.name == "nt":
            self.enterContext(mock.patch.object(autostart, "_system", lambda: "win32"))
        with contextlib.chdir(way), self.copy("a home"):
            line, dirs = uninstall._jobos("uninstall"), paths.dirs()
            quoted = "'{}'" if os.name == "posix" else '"{}"'
            self.assertEqual(line, f"jobos --home {quoted.format(Path.cwd() / 'a home')} uninstall")
        named = Path(shlex.split(line)[2] if os.name == "posix" else line.split('"')[1])
        self.assertTrue(named.is_absolute())
        self.assertTrue(os.path.samefile(named, home))
        with self.copy(named):
            self.assertEqual((uninstall._jobos("uninstall"), paths.dirs().config.resolve()),
                             (line, dirs.config.resolve()), "the same home, under the same names")

    def test_a_home_on_windows_is_read_as_it_was_named(self):
        """Also in Windows PowerShell 5.1, which every Windows has. Python writes the path of a
        whole share with a backslash at its end, in whichever way a person has named it."""
        for named, line in (
                ("C:\\a home\\", "jobos --home \"C:\\a home\" uninstall"),
                ("D:\\", "jobos --home D:\\ uninstall"),
                ("\\\\?\\D:\\", "jobos --home '\\\\?\\D:\\' uninstall"),
                ("\\\\nas\\films$", "jobos --home '\\\\nas\\films$\\' uninstall"),
                ("\\\\nas\\my share\\a", "jobos --home \"\\\\nas\\my share\\a\" uninstall"),
                ("\\\\nas\\my share", "jobos --home \"\\\\nas\\my share\" uninstall"),
                ("\\\\nas\\my\u00a0share", "jobos --home \"\\\\nas\\my\u00a0share\" uninstall"),
                ("\\\\?\\UNC\\nas\\my share\\",
                 "jobos --home \"\\\\?\\UNC\\nas\\my share\" uninstall")):
            home = str(PureWindowsPath(named))
            with self.subTest(home), mock.patch.object(autostart, "_system", lambda: "win32"), \
                    mock.patch.object(autostart, "_home", lambda: home):
                said = uninstall._jobos("uninstall")
                words = words_in_windows_powershell(said)
                self.assertEqual((said, len(words), words[1], str(PureWindowsPath(words[2]))),
                                 (line, 4, "--home", home))
                if '"' in said:
                    self.assertEqual(words_in_cmd(said), words)

    def test_no_text_has_a_command_of_jobos_without_that(self):
        tree = ast.parse(uninstall.Path(uninstall.__file__).read_text(encoding="utf-8"))
        told = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
        texts = [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)
                 and isinstance(node.value, str) and id(node) not in told]
        found = [text for text in texts if "`jobos " in text]
        self.assertEqual([text for text in found
                          if not any(one in text for one in self.FOR_ANOTHER)], [])
        self.assertGreater(len(found), 3)

    def test_a_file_that_was_refused_is_named_as_it_is_there(self):
        """The line removes the file with the name that the sentence gives."""
        path = self.tmp / "client.json.ab_9xy01.tmp"
        for error in (PermissionError(13, "Permission denied", str(path)),
                      PermissionError(13, "Permission denied.")):
            self.assertEqual(uninstall._refused(path, error),
                             f"{path} cannot be used: Permission denied. "
                             f"`{uninstall._by_hand(path)}` removes it.")

    @unittest.skipUnless(os.name == "posix", "the line of Linux and of a Mac")
    def test_a_name_that_begins_with_a_hyphen_is_no_option(self):
        path = uninstall.Path("-r f")
        self.assertEqual(uninstall._by_hand(path), "rm -- '-r f'")
        self.assertEqual(uninstall._by_hand(self.tmp, path, whole=True),
                         f"rm -r -- {self.tmp} '-r f'")

    def test_the_steps_by_hand_are_those_of_the_system(self):
        path = self.tmp / "it's here"
        for system, whole, line in (
                ("linux", False, "rm '{}'"), ("darwin", True, "rm -r '{}'"),
                ("win32", False, "Remove-Item -Force -LiteralPath '{}'"), ("win32", True, "")):
            with self.subTest(system=system), \
                    mock.patch.object(autostart, "_system", lambda: system):
                quoted = str(path).replace("'", "''" if system == "win32" else "'\"'\"'")
                self.assertEqual(uninstall._by_hand(path, whole=whole), line.format(quoted))
                self.assertEqual(uninstall._by_hand(path, path, whole=whole), line.replace(
                    "'{}'", "'{0}', '{0}'" if system == "win32" else "'{0}' '{0}'").format(quoted))
        self.assertEqual(uninstall._by_hand(uninstall.Path("/x/y")),
                         f"rm {uninstall.Path('/x/y')}" if os.name == "posix" else
                         f"rm '{uninstall.Path('/x/y')}'")

    @unittest.skipUnless(os.name == "posix", "runs a shell")
    def test_a_line_by_hand_removes_what_it_names(self):
        path = self.put(self.tmp / "it's $HOME" / "a b")
        subprocess.run(uninstall._by_hand(path.parent, whole=True), shell=True, check=True,
                       env={"PATH": "/usr/bin:/bin"})
        self.assertFalse(path.parent.exists())

    @unittest.skipUnless(POWERSHELLS, "needs a PowerShell")
    def test_the_lines_for_windows_do_in_powershell_what_they_say(self):
        """But for the one that takes a value out of the registry: the entries at login of the
        computer that runs the tests are there."""
        program = self.put(self.tmp / "it's here" / ("it.cmd" if os.name == "nt" else "it"))
        program.write_text("@echo %AGENT_BROWSER_SESSION% %*\n" if os.name == "nt" else
                           '#!/bin/sh\necho "$AGENT_BROWSER_SESSION $*"\n', encoding="utf-8")
        program.chmod(0o755)
        uv = mock.Mock(uv=[str(program)])
        for powershell in POWERSHELLS:
            with self.subTest(powershell=powershell), \
                    mock.patch.object(autostart, "_system", lambda: "win32"):
                at = self.tmp / "files of it's $HOME (1)"
                named = [self.put(at / name) for name in (
                    "a b", "[c] d.json", "it\u2019s", "\u2018e\u201a \u201b", "-f")]
                others = [self.put(at / name) for name in ("a", "c d.json", "its")]
                named[0].chmod(0o400)
                for found in (named[:1], named[1:]):
                    self.assertEqual(in_powershell(powershell, uninstall._by_hand(*found)), "")
                self.assertEqual(sorted(at.iterdir()), sorted(others))
                self.assertEqual(
                    [in_powershell(powershell, line).split() for line in (
                        uninstall._end_by_hand(str(program), "jobos-acme"),
                        uninstall._uninstall(uv))],
                    [["jobos-acme", "close"], ["tool", "uninstall", "jobos"]])

    def test_the_entries_of_a_mac_and_of_windows_are_named_in_the_words_of_their_tools(self):
        with mock.patch.object(autostart, "_system", lambda: "darwin"):
            plist = self.home / "Library" / "LaunchAgents" / "tech.jobos.client.plist"
            self.assertEqual(uninstall._own_by_hand("client"),
                             "`launchctl bootout gui/4242/tech.jobos.client` and then "
                             f"`{uninstall._by_hand(plist)}` remove it.")
        with mock.patch.object(autostart, "_system", lambda: "win32"):
            self.assertEqual(
                uninstall._own_by_hand("server"),
                "In PowerShell, `Remove-ItemProperty -Path 'HKCU:\\Software\\Microsoft\\Windows\\"
                "CurrentVersion\\Run' -Name 'JobOS server'` removes it.")


class Command(Steps):
    """The whole command, as far as it goes."""

    @unittest.skipUnless(os.name == "posix", "ends a program with a signal")
    def test_a_computer_leaves_the_server_that_runs_on_it_and_both_roles_end(self):
        """The recorder is asked to deliver while the server can still take it, and the server is
        told before it is ended."""
        [(own, token)] = self.server_is_here(["desk"])
        self.server_runs()
        address = running.find(self.dirs)
        self.paired(f"http://127.0.0.1:{address['port']}", own.id, token)
        recorder = self.recorder()
        status, out, _ = self.uninstall("--yes")
        self.assertIsNotNone(recorder.poll())
        self.assertIsNone(running.find(self.dirs))
        store = Store(server_run.store_path(self.dirs))
        self.addCleanup(store.close)
        self.assertIsNotNone(store.client(own.id).left_at)
        self.assertNotIn("could not be told", out)
        said = re.sub(r"(?s).*(Removed:.*)", r"\1", out).splitlines()
        self.assertEqual(said[:4], ["Removed:", "  The recorder has ended.",
                                    "  This computer no longer records for Acme Ltd.",
                                    "  The server has ended."])

    def its_own_server_has_one_of_two(self):
        """The server of this computer runs, and the computer is paired with it. Of the two
        recordings in the ring the server has the first. Returns their names, and the directory
        for this computer in the server's archive."""
        [(own, token)] = self.server_is_here(["desk"])
        self.server_runs()
        address = running.find(self.dirs)
        self.paired(f"http://127.0.0.1:{address['port']}", own.id, token)
        names = [self.recording(start=T0 + 300 * number).name for number in range(2)]
        [first, _] = ring.list_segments(pairing.ring_dir(self.dirs))
        files.write_json(client_run.uploaded_file(self.dirs), {first.name: uploader._mark(first)})
        return names, self.dirs.data / "jobs" / "acme" / "recordings" / own.id

    RUNS_ON = ("The server is not ended{}. This computer is paired with it. Leave it running until "
               "the pairing has ended: one that does not run takes no recordings and is not told "
               "that the computer leaves.")

    def its_server_knows(self):
        """Whether the server of this home has noted that its computer has left."""
        store = Store(server_run.store_path(self.dirs))
        try:
            return [one.left_at is not None for one in store.clients()]
        finally:
            store.close()

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0,
                         "makes links and shuts a directory, and ends programs with a signal")
    def test_the_server_runs_on_as_long_as_this_computer_is_paired_with_it(self):
        """Whatever keeps the pairing. The lines of the summary, or of the plan where nothing can
        go, then lead on in their order: the server takes the last recordings and is told, and the
        next run ends it."""
        for number, (cause, words) in enumerate(itertools.product(
                ("a link", "no change", "does not end", "away"), ((), ("--delete-data",)))):
            with self.subTest(cause, words=words), self.copy(self.tmp / f"copy {number}"), \
                    mock.patch.object(client_cli, "STOP_SECONDS",
                                      0.5 if cause == "does not end" else 30):
                names, archive = self.its_own_server_has_one_of_two()
                before = self.recording(start=T0 - 3000, where=archive / "20260314").name
                self.entry("server")
                recorder, disk = None, self.tmp / f"disk {number}"
                if cause in ("a link", "away"):
                    self.dirs.state.rename(disk)
                    os.symlink(disk, self.dirs.state)
                elif cause == "no change":
                    self.dirs.config.chmod(0o500)
                    self.addCleanup(self.dirs.config.chmod, 0o700)
                if cause in ("does not end", "away"):
                    recorder = self.recorder(minds=cause == "away", delivers=cause == "away")
                if cause == "away":     # the server's file is there, and the list has the server
                    disk.rename(f"{disk}, away")
                    self.listed = [uninstall.Process(os.getpid(), 1, "server", self.dirs)]
                status, out, _ = self.uninstall("--yes", *words)
                self.listed = []
                if cause == "away":
                    Path(f"{disk}, away").rename(disk)
                self.assertEqual(status, 1)
                self.assertIsNotNone(running.find(self.dirs))
                unit = autostart._way("server")
                self.assertTrue(unit.path.exists())
                self.assertIsNotNone(pairing.load(self.dirs))
                self.assertNotIn("nothing starts it at login any more", out)
                plan, _, summary = out.partition("JobOS is not wholly removed from this computer.")
                said = self.RUNS_ON.format(f", and the systemd user unit {unit.unit} stays, which "
                                           "starts it at login")
                nothing_goes = cause in ("a link", "away")      # and nothing is tried
                self.assertEqual((f"\n{said}\n" in plan, f"\n  {said}\n" in summary),
                                 (nothing_goes, not nothing_goes))
                self.assertEqual("  the server, which runs now" in plan
                                 or "  the recorder and the server, which run now" in plan,
                                 cause not in ("a link", "away"))
                if cause == "no change":
                    self.dirs.config.chmod(0o700)
                if recorder and cause == "does not end":
                    self.ended(recorder)
                again = [line for line in re.findall("`(jobos [^`]*)`", re.search(
                    "(?m)^ *This computer .*$", summary or plan)[0])]
                self.assertTrue(again[-1].endswith(" ".join((" uninstall", *words))), again)
                for line in again[:-1]:
                    self.assertEqual(self.run_command(*shlex.split(line)[1:])[::2], (0, ""), line)
                status, out, _ = self.uninstall("--yes")
                self.assertEqual((status, running.find(self.dirs)), (0, None), out)
                self.assertNotIn("could not be told", out)
                self.assertEqual(self.its_server_knows(), [True])
                # `jobos client leave --delete-recordings` offers the server none of them first.
                self.assertEqual(sorted(path.name for path in archive.rglob("*.mkv")), [
                    before, *(names[1:] if cause != "a link" or not words else [])])

    def test_a_server_that_does_not_run_is_to_be_started_before_the_pairing_ends(self):
        """It is the one that the last recordings are for."""
        [(own, token)] = self.server_is_here(["desk"])
        self.paired("http://127.0.0.1:9", own.id, token)
        self.recording()
        for there in (False, True):
            stays = ""
            if there:
                stays = (f"{uninstall._capital(self.entry('server').how)} stays, which starts the "
                         "server at login. ")
            with self.subTest(there=there), mock.patch.object(
                    leaving, "leave", side_effect=PermissionError(13, "Permission denied", "/x")):
                status, out, _ = self.uninstall("--yes")
                self.assertEqual(status, 1)
                self.assertIn(
                    f"\n  {stays}The server that this computer is paired with does not run now. "
                    "Start it before the pairing ends, with `jobos server run` in a terminal of "
                    "its own, so that it takes the last recordings and is told that the computer "
                    "leaves.\n  This computer is still paired: ", out)
                self.assertNotIn("The server is not ended", out)

    def test_nothing_is_promised_of_a_server_that_somebody_has_ended(self):
        """Nothing keeps the pairing from ending. The person reads before the question what this
        server does not do, and how it can do it first. The command starts none."""
        for number, (recordings, waits) in enumerate(itertools.product((2, 1, 0), (True, False))):
            with self.subTest(recordings=recordings, waits=waits), \
                    self.copy(self.tmp / f"copy {number}"):
                [(own, token)] = self.server_is_here(["desk"])
                self.paired("http://127.0.0.1:9", own.id, token)
                for one in range(recordings):
                    self.recording(start=T0 + 300 * one)
                if waits:
                    deletions.add(self.dirs, T0 - 900, T0 - 600, pairing.load(self.dirs))
                plan = uninstall.look(self.dirs)
                takes = {2: " and takes none of the last 2 recordings",
                         1: " and does not take the last recording", 0: ""}[recordings]
                said = [str(thing) for thing in plan.removed]
                self.assertEqual(said[0], "the pairing with Acme Ltd (its server does not run now, "
                                          f"so it is not told{takes})")
                self.assertNotIn("the server is told", str(plan))
                self.assertNotIn("the server is asked", str(plan))
                self.assertEqual([one.partition(" (")[2] for one in said
                                  if one.startswith("a deletion that waits for the server at ")],
                                 ["that server does not run now, so it is not asked)"] * waits)
                does = [f"it takes none of the last 2 recordings, which stay in {plan.ring.place} "
                        "unless you have the recordings deleted."] * (recordings == 2)
                does += [f"it does not take the last recording, which stays in {plan.ring.place} "
                         "unless you have the recordings deleted."] * (recordings == 1)
                does += [f"{'I' if recordings else 'i'}t carries out no deletion that "
                         "waits."] * waits
                self.assertEqual([one for one in plan.notes if "does not run now" in one], [
                    "The server that this computer is paired with does not run now, so "
                    f"{' '.join(does)} To have it do its part first, answer no, start it with "
                    f"`{uninstall._jobos('server', 'run')}` in a terminal of its own, and run "
                    f"`{uninstall._jobos('uninstall')}` again."] * bool(does))
                self.assertNotIn(uninstall.NOTES, str(plan.kept), "it takes none")
                if does:
                    self.assertIn("To have it do its part first, ", plan.notes[0])
                before = listing(self.dirs.data)
                for words in ((), ("--delete-data",)):
                    status, out, _ = self.uninstall(*words, answers=["n"])
                    self.assertEqual((status, listing(self.dirs.data)), (1, before))
                    self.assertEqual([one for one in out.splitlines() if "does not run now" in one
                                      or one == "Nothing was removed."], [
                        f"  {said[0]}", *(f"  {one}" for one in said
                                          if one.startswith("a deletion that waits ")),
                        *(one for one in uninstall.look(self.dirs, words).notes
                          if "does not run now" in one),
                        "Nothing was removed."])

    def test_a_deletion_for_the_server_before_is_not_this_ones_to_carry_out(self):
        [(own, token)] = self.server_is_here(["desk"])
        known = self.paired("http://127.0.0.1:9", own.id, token)
        deletions.note(self.dirs, deletions.add(self.dirs, T0, T0 + 600, known),
                       server="http://192.0.2.77:8760")
        plan = uninstall.look(self.dirs)
        self.assertEqual([one for one in plan.notes if "does not run now" in one], [])
        self.assertIn("(this computer is no longer paired with it, so it is not asked)",
                      str([str(thing) for thing in plan.removed]))

    def test_the_way_that_the_plan_gives_has_the_server_take_them(self):
        """The answer no, the server started, and the command again."""
        names, archive = self.its_own_server_has_one_of_two()
        running.stop(self.dirs)
        status, out, _ = self.uninstall(answers=["n"])
        self.assertIn("does not run now, so it does not take the last recording, which stays", out)
        self.server_runs()
        address = f"http://127.0.0.1:{running.find(self.dirs)['port']}"     # a new one in a test
        for file in (self.dirs.config / "client.json", pairing.recorded_for_file(self.dirs)):
            files.write_json(file, {**files.read_json(file), "server": address})
        status, out, _ = self.uninstall("--yes")
        self.assertEqual((status, self.its_server_knows()), (0, [True]), out)
        self.assertIn("(the server is told; 1 recording is offered to it first, for at most ", out)
        self.assertNotIn("does not run now", out)
        self.assertIn("\n  The server took the last recording, ", out)
        self.assertEqual([path.name for path in archive.rglob("*.mkv")], names[1:])

    def test_no_line_is_given_that_nobody_can_type_once_the_tool_is_gone(self):
        """Of a server of this computer that could not be told. Its records list the computer as
        long as they are there."""
        for number, (words, said) in enumerate((
                ((), "The server could not be told. Its records stay on this computer and still "
                     "list it as paired."),
                (("--keep-tool",), "The server could not be told, so it still lists this computer "
                                   "as paired; `{} {}` ends the pairing there."),
                (("--delete-data",), None), (("--delete-data", "--keep-tool"), None))):
            with self.subTest(words), self.copy(self.tmp / f"copy {number}"):
                [(own, token)] = self.server_is_here(["desk"])
                self.paired("http://127.0.0.1:9", own.id, token)
                self.recording()
                status, out, _ = self.uninstall("--yes", *words)
                self.assertEqual(status, 0)
                summary = out[out.index("JobOS is removed from this computer"):]
                line = said and said.format(uninstall._jobos("server", "revoke"), own.id)
                self.assertEqual([one.strip() for one in summary.splitlines()
                                  if "could not be told" in one], [line] if line else [])
                self.assertEqual("`jobos " in summary.replace("`jobos mcp`", "").replace(
                    "`jobos server frame`", ""), "--keep-tool" in words and bool(said))

    @unittest.skipUnless(os.name == "posix", "makes a link")
    def test_that_it_has_to_be_started_stands_above_the_line_that_ends_the_pairing(self):
        """In the plan and in the summary. A person types what stands there from the top."""
        [(own, token)] = self.server_is_here(["desk"])
        self.paired("http://127.0.0.1:9", own.id, token)
        self.recording()
        self.entry("server")
        self.entry("client")        # which can go now
        self.dirs.state.rename(self.tmp / "disk")
        os.symlink(self.tmp / "disk", self.dirs.state)
        status, out, _ = self.uninstall("--yes")
        parts = out.split("JobOS is not wholly removed from this computer.")
        self.assertEqual((status, len(parts)), (1, 2))
        for part in parts:
            start, leave = part.find("Start it before the pairing ends"), part.find("client leave")
            self.assertTrue(0 < start < leave, part)

    @unittest.skipUnless(os.name == "posix", "makes a link")
    def test_a_server_that_this_computer_is_not_paired_with_ends_all_the_same(self):
        """The pairing with another one stays."""
        for number, link in enumerate((False, True)):
            with self.subTest(link=link), self.copy(self.tmp / f"copy {number}"), \
                    mock.patch.object(leaving, "leave",
                                      side_effect=PermissionError(13, "x", "/x")):
                self.server_is_here(["laptop"])
                self.server_runs()
                self.paired(client="c_ba9876543210")
                self.entry("server")
                if link:
                    self.dirs.state.rename(self.tmp / "disk")
                    os.symlink(self.tmp / "disk", self.dirs.state)
                status, out, _ = self.uninstall("--yes")
                self.assertEqual((status, running.find(self.dirs)), (1, None))
                self.assertIn("This computer stays paired" if link else
                              "This computer is still paired: ", out)
                self.assertIn("\n  the server, which runs now, and what starts it at login\n", out)
                self.assertIn("  The server has ended, and nothing starts it at login any more: ",
                              out)
                self.assertNotIn("The server is not ended", out)

    def test_the_server_ends_once_the_pairing_has_although_something_of_it_is_left(self):
        [(own, token)] = self.server_is_here(["desk"])
        self.server_runs()
        self.paired(f"http://127.0.0.1:{running.find(self.dirs)['port']}", own.id, token)
        with mock.patch.object(reader_run, "forget",
                               side_effect=PermissionError(13, "Permission denied", "/x/y")):
            status, out, _ = self.uninstall("--yes")
        self.assertEqual((status, running.find(self.dirs)), (1, None))
        self.assertIn("\n  The server has ended.\n", out)
        self.assertNotIn("The server is not ended", out)

    @unittest.skipUnless(os.name == "posix", "makes a link")
    def test_of_a_server_that_runs_on_nothing_is_said_that_is_so_once_it_has_ended(self):
        """Of the other computers that are paired with it: they go on delivering."""
        [(own, token), _] = self.server_is_here(["desk", "laptop"])
        self.paired("http://127.0.0.1:9", own.id, token)
        self.recording(where=self.dirs.data / "jobs" / "acme" / "recordings" / own.id / "20260314")
        self.dirs.state.rename(self.tmp / "disk")
        told = "laptop (acme). It goes on recording after this and can no longer deliver."
        for link in (False, True):
            if link:
                os.symlink(self.tmp / "disk", self.dirs.state)
            for runs in (False, True):
                with self.subTest(link=link, runs=runs), mock.patch.object(
                        uninstall, "_runs", lambda role, *_: role == "server" and runs):
                    notes = "\n".join(uninstall.look(self.dirs).notes)
                    self.assertEqual(told in notes, not (link or runs))
                    self.assertEqual("Whether other computers are paired with this server is not "
                                     "told here" in notes, runs and not link)

    @unittest.skipUnless(os.name == "posix", "ends a program with a signal")
    def test_who_keeps_the_recordings_keeps_them_also_where_the_server_takes_them(self):
        """The recorder makes a last pass at its end, as `jobos client` does. A recording that the
        person has had deleted gets to no server on the way, and goes. A recorder that Ctrl-Z has
        stopped in its terminal goes on for that, while the command keeps it from the ring."""
        for number, stopped in enumerate((False, True)):
            with self.subTest(stopped=stopped), self.copy(self.tmp / f"copy {number}"):
                names, archive = self.its_own_server_has_one_of_two()
                deleted = self.recording(start=T0 + 900)
                deletions.add(self.dirs, T0 + 900, T0 + 1200, pairing.load(self.dirs))
                recorder = self.recorder(delivers=True)
                if stopped:
                    recorder.send_signal(signal.SIGSTOP)
                _, out, _ = self.uninstall("--yes")
                self.assertEqual(recorder.poll(), 0)
                self.assertEqual([one.name for one in ring.list_segments(self.dirs.data / "ring")],
                                 names)
                self.assertEqual([path.name for path in archive.rglob("*.mkv")], names[1:])
                self.assertFalse(deleted.exists())
                self.assertNotIn("Could not be removed:", out)

    @unittest.skipUnless(os.name == "posix", "makes a link, and ends a program with a signal")
    def test_where_the_pairing_stays_the_ring_stays_as_it_is(self):
        """The plan says so for every answer. The recorder ends all the same."""
        for number, words in enumerate((["--yes"], ["--yes", "--delete-data"])):
            with self.subTest(words), self.copy(self.tmp / f"copy {number}"):
                names, archive = self.its_own_server_has_one_of_two()
                away = self.tmp / f"disk {number}"
                self.dirs.state.rename(away)
                os.symlink(away, self.dirs.state)
                self.recorder(delivers=True)
                _, out, _ = self.uninstall(*words)
                self.assertIn("This computer stays paired with Acme Ltd, because ", out)
                self.assertIn("  The recorder has ended.\n", out)
                self.assertEqual([one.name for one in ring.list_segments(self.dirs.data / "ring")],
                                 names)
                self.assertEqual([*archive.rglob("*.mkv")], [])
                self.assertFalse((away / "ring-kept").exists())

    @unittest.skipUnless(os.name == "posix", "ends a program with a signal")
    def test_what_the_roles_wrote_until_their_end_goes_with_the_rest_on_a_yes(self):
        """The last recording is in the archive only since the plan was shown."""
        names, archive = self.its_own_server_has_one_of_two()
        ends, arrived = uninstall._end_reader, []

        def looks(*arguments):
            arrived.extend(path.name for path in archive.rglob("*.mkv"))
            return ends(*arguments)

        with mock.patch.object(uninstall, "_end_reader", looks):
            status, out, _ = self.uninstall("--yes", "--delete-data")
        self.assertEqual(arrived, names[1:])
        self.assertEqual([directory for directory in (self.dirs.config, self.dirs.data,
                                                      self.dirs.state) if directory.exists()], [])
        self.assertNotIn("Could not be removed:", out)
        self.assertEqual(status, 0)

    def test_a_ctrl_c_in_the_middle_says_what_was_done_and_how_to_go_on(self):
        self.entry("client")
        self.entry("server")
        off = autostart.off
        with mock.patch.object(autostart, "off", side_effect=lambda role: off(
                role) if role == "client" else self.interrupted()):
            status, out, _ = self.uninstall("--yes")
        self.assertEqual(status, 1)
        self.assertIn(
            "Removed:\n  Nothing starts the recorder at login any more: the systemd user unit "
            "jobos-client.service is removed.\nCould not be removed:\n  The command was ended "
            "before it was done. Run again, `jobos uninstall` removes what is still there.\n",
            out)

    SINCE = "  The {} runs: it was started after this command had looked for one. {}End it with " \
            "Ctrl-C in the terminal that it runs in, or with `kill {}`. {}\n"

    def started(self, role):
        """Somebody starts a role of this home. A program that does nothing stands for it, which
        the list of the programs shows."""
        process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"],
                                   stdout=subprocess.PIPE)
        self.addCleanup(self.ended, process)
        self.listed = [uninstall.Process(process.pid, 1, role, self.dirs)]
        return process

    @unittest.skipUnless(os.name == "posix", "ends programs with a signal")
    def test_a_role_that_is_started_after_the_last_look_is_named_and_not_ended(self):
        """Its files go from under it, or are gone when it starts. The person reads that it runs
        and how to go on, and that leads on."""
        for number, (role, before, words) in enumerate(itertools.product(
                uninstall.ROLES, (True, False), ((), ("--delete-data",)))):
            removes, processes = uninstall._remove_files, []

            def happens(*arguments):
                if before:
                    processes.append(self.started(role))
                removes(*arguments)
                if not before:
                    processes.append(self.started(role))

            with self.subTest(role=role, before=before, words=words), \
                    self.copy(self.tmp / f"copy {number}"):
                self.server_is_here()
                self.recording()
                with mock.patch.object(uninstall, "_remove_files", happens):
                    status, out, _ = self.uninstall("--yes", *words)
                [process] = processes
                self.assertEqual((process.poll(), status, self.became), (None, 1, []))
                _, _, summary = out.partition("JobOS is not wholly removed from this computer.\n")
                removed, _, left = summary.partition("Could not be removed:\n")
                self.assertIn("  The logs and working files are removed from ", removed)
                self.assertEqual("  The records are removed from " in removed
                                 or "  The recordings and the records are removed from " in removed,
                                 bool(words))
                self.assertTrue(left.startswith(self.SINCE.format(
                    uninstall._NOUN[role], "It works without the files that are named above as "
                    "removed, and what it writes now stays. ", process.pid,
                    f"{uninstall._go_on(words)} then removes what is left.")), left)
                self.put(self.dirs.state / f"{role}.log", 20)       # which it has written since
                process.terminate()
                process.wait(10)
                self.listed = []
                self.assertEqual(self.uninstall("--yes", *words)[0], 0)
                self.assertFalse(self.dirs.state.exists())
                self.became.clear()

    def test_of_a_role_that_is_started_where_the_files_stay_is_said_that_they_do(self):
        """The pairing stays, so none goes. A role that the summary names already is not named
        twice."""
        self.paired()
        self.server_is_here()
        leaves, refused = uninstall._leave_agents, PermissionError(13, "Permission denied", "/x")
        processes = []

        def happens(*arguments):
            processes.append(self.started("server"))
            leaves(*arguments)

        with mock.patch.object(uninstall, "_leave_agents", happens), \
                mock.patch.object(leaving, "leave", side_effect=refused):
            status, out, _ = self.uninstall("--yes")
        said = self.SINCE.format("server", "", processes[0].pid, uninstall._until(
            "server", uninstall._go_on(())))
        self.assertEqual((status, out.count(said), out.count("The server runs")), (1, 1, 1), out)
        with self.copy(self.tmp / "another"):
            self.server_is_here()
            self.started("server")
            with mock.patch.object(uninstall, "_stop", lambda *_: ["it did not"]):
                _, out, _ = self.uninstall("--yes")
        self.assertIn("  The server still runs. End it with ", out)
        self.assertNotIn("The server runs", out)

    def test_a_ctrl_c_while_a_server_answers_prints_no_traceback(self):
        """Python has begun to make an object for the answer then. It has no file yet, and when it
        goes Python prints a traceback of its own about that."""
        broken_off = mock.Mock(makefile=mock.Mock(side_effect=KeyboardInterrupt))

        def asks(*_):
            http.client.HTTPResponse(broken_off)

        self.server_is_here()
        for step in ("look", "_end_server"):
            with self.subTest(step), mock.patch.object(uninstall, step, asks):
                hook = sys.unraisablehook
                status, _, err = self.uninstall("--yes")
                self.assertEqual((status, err, sys.unraisablehook), (1, "", hook))

    @staticmethod
    def interrupted():
        raise KeyboardInterrupt

    def test_a_long_line_is_broken_between_words_and_what_is_copied_is_not(self):
        text = ("Something is still there. " * 3
                + "`rm -r '/a b/c d/e f/g h/i j/k l/m n'` removes it.")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(uninstall._item(text), f"  {text}")
        with mock.patch.object(uninstall.sys, "stdout") as out, mock.patch.object(
                uninstall.shutil, "get_terminal_size", return_value=os.terminal_size((60, 20))):
            out.isatty.return_value = True
            rows = uninstall._item(text).split("\n")
        self.assertEqual([len(row) - len(row.lstrip(" ")) for row in rows],
                         [2] + [4] * (len(rows) - 1))
        self.assertLess(max(map(len, rows)), 60)
        self.assertTrue(any("`rm -r '/a b/c d/e f/g h/i j/k l/m n'`" in row for row in rows))
        self.assertEqual(" ".join(row.strip() for row in rows), text)


if __name__ == "__main__":
    unittest.main()
