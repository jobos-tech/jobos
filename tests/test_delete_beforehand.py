"""What `jobos client delete` says of the server before it asks, and the request by which it knows:
the one for a deletion with `dry`, which deletes nothing.

A server runs beside the command, and the computer is paired with it."""

import contextlib
import io
import socket
import unittest
from unittest import mock

from jobos import cli, ring
from jobos.client import api, deletions, pairing
from jobos.server import deletion
from tests.care_records_case import P, T0
from tests.test_care_records_commands import CommandCase, Keyboard, at

FIRST, LAST = T0 + 8 * P, T0 + 10 * P
NUMBERS = {"number", "removed", "recordings", "bytes", "meetings", "notes", "statements",
           "downloads", "work", "replies", "unfinished"}
MORE = {"windows", "promises", "tasks", "with_words", "calendars", "preparations", "so_far"}
"""Of which only the question is told a 0."""


class Case(CommandCase):
    """The server has the picture and the sound of twelve periods of this computer."""

    def setUp(self):
        super().setUp()
        self.pair(self.client)
        for number in range(12):
            for track in (ring.VIDEO, ring.AUDIO):
                self.deliver(self.client, T0 + number * P, T0 + (number + 1) * P - 1, track)

    def pair(self, client, name="laptop"):
        pairing.save(self.dirs, pairing.Pairing(
            f"http://127.0.0.1:{self.port}", client.id, self.tokens[name],
            {"slug": "acme", "name": "Acme Ltd"}))

    def api(self):
        known = pairing.load(self.dirs)
        made = api.Api(known.server, known.token)
        self.addCleanup(made.close)
        return made

    def asked(self, *words, first=FIRST, last=LAST, types="n"):
        """Run `jobos client delete` for a stretch and a person who types this. The status, and what
        was printed with the question in it."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.stdin", Keyboard(types)), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            status = cli.main(["client", "delete", "--from", str(first), "--to", str(last), *words])
        self.error = err.getvalue()
        return status, out.getvalue()

    def nothing_was_deleted(self):
        self.assertEqual((len(self.names(self.client)), self.store.deletions("acme")), (24, []))


class TheQuestion(Case):
    def test_it_counts_what_the_server_has_and_says_how_far_that_reaches(self):
        status, out = self.asked(first=FIRST + 60)
        self.assertEqual(status, 1)
        self.assertIn(": no recordings here, and on its server (Acme Ltd) 4 recordings (400 bytes) "
                      "of that time. ", out)
        self.assertIn(" any other stays. What is deleted on the server reaches from "
                      f"{at(FIRST)} to {at(LAST - 1)}. It cannot be undone. Go on? [y/N] ", out)
        self.nothing_was_deleted()

    def test_where_no_recording_reaches_further_nothing_is_said_of_it(self):
        _, out = self.asked()
        self.assertIn(" of that time. It cannot be undone. Go on? [y/N] ", out)

    def test_after_yes_the_server_deletes_what_was_said(self):
        status, out = self.asked(types="y")
        self.assertEqual((status, self.error), (0, ""))
        self.assertIn(f"Deleted on the server: 4 recordings from {at(FIRST)} to {at(LAST - 1)}.",
                      out)
        self.assertEqual(len(self.names(self.client)), 20)

    def test_a_server_that_has_nothing_of_it(self):
        _, out = self.asked(first=T0 + 13 * P, last=T0 + 14 * P)
        self.assertTrue(out.endswith(
            ": no recordings here. Its server (Acme Ltd) has no recording of that time, and takes "
            "none later. It cannot be undone. Go on? [y/N] Nothing was deleted.\n"), out)

    def test_a_server_that_leaves_it_to_its_owner_keeps_what_it_has(self):
        for hours, words in ((0, "on this server only the owner deletes recordings"),
                             (1, "this stretch begins more than 1 hour ago by the server's clock, "
                                 "and what is older is deleted by the server's owner, with `jobos "
                                 "server delete`")):
            self.service.deletions.hours = hours
            with self.subTest(hours):
                _, out = self.asked()
                self.assertTrue(out.endswith(
                    ": no recordings here. Its server (Acme Ltd) does not delete it and says: "
                    f"{words}. What it has of that time stays there until its owner deletes it. It "
                    "cannot be undone. Go on? [y/N] Nothing was deleted.\n"), out)
        self.nothing_was_deleted()

    def test_a_pairing_that_has_ended(self):
        self.store.revoke(self.client.id)
        _, out = self.asked()
        self.assertIn(". Its server (Acme Ltd) does not delete it: the server ended this "
                      "computer's pairing. What it has of that time stays there until ", out)

    def test_a_server_that_is_away(self):
        """The question says so, and after a yes the deletion waits for it as before."""
        closed = socket.socket()        # which nobody listens to and nobody else can take
        self.addCleanup(closed.close)
        closed.bind(("127.0.0.1", 0))
        self.port = closed.getsockname()[1]
        self.pair(self.client)
        status, out = self.asked(types="y")
        self.assertIn(" and on its server (Acme Ltd) the recordings of that time, the words", out)
        self.assertRegex(out, "What is deleted on the server can reach from .* http://127.0.0.1:"
                              f"{self.port} did not answer: .*, so what it has of that time is not "
                              "known now. While the recorder runs, it asks the server again by "
                              "itself until that is deleted. It cannot be undone. Go on[?] ")
        self.assertEqual(status, 1)
        [waits] = deletions.entries(self.dirs)
        self.assertEqual((waits.first, waits.last, waits.request), (FIRST, LAST, deletions.WAITING))

    def test_a_server_that_does_not_say_it_now(self):
        for error, words in (("busy", "come back later."), ("bad_stretch", "it has not ended")):
            refusal = deletion.DeletionError(error, words, 503)
            with self.subTest(error), \
                    mock.patch.object(deletion.Deletions, "by_client", side_effect=refusal):
                _, out = self.asked()
                self.assertIn(" The server does not say now what it has of that time: "
                              f"{words.rstrip('.')}. It cannot be undone. ", out)

    def test_something_else_that_answers_at_its_address(self):
        with mock.patch.object(deletion.Deletions, "by_client", return_value={"ok": True}):
            _, out = self.asked()
        self.assertIn(f" http://127.0.0.1:{self.port} did not answer as a JobOS server, so what it "
                      "has of that time is not known now. ", out)

    def test_ctrl_c_while_the_server_is_asked(self):
        with mock.patch.object(api.Api, "would_delete", side_effect=KeyboardInterrupt):
            self.assertEqual(self.asked(), (1, "\nNothing was deleted.\n"))
        self.assertEqual((self.error, deletions.entries(self.dirs)), ("", []))

    def test_the_server_is_not_waited_for_long(self):
        with mock.patch.object(api.Api, "of", side_effect=api.Api.of) as made:
            self.asked()
        self.assertEqual(made.call_args.kwargs, {"timeout": deletions.LOOK_SECONDS})
        self.assertLessEqual(deletions.LOOK_SECONDS, 5)

    def test_a_computer_that_is_not_paired_asks_nobody(self):
        pairing.clear(self.dirs)
        with mock.patch.object(deletions, "look", side_effect=AssertionError):
            _, out = self.asked()
        self.assertEqual(self.error[:28], "jobos: nothing was deleted. ")


class WhatStays(Case):
    """What the server keeps of a stretch that it deletes for this computer."""

    def test_what_the_computer_delivered_under_an_earlier_pairing(self):
        """The owner alone deletes it. What another computer delivered is not counted."""
        self.deliver(self.client, T0 + 13 * P, T0 + 14 * P - 1)
        self.deliver(self.paired("tower"), T0 + 11 * P, T0 + 12 * P - 1)
        self.store.leave(self.client.id)
        self.now += 60
        again = self.paired()
        self.pair(again)
        self.deliver(again, T0 + 12 * P, T0 + 13 * P - 1)
        _, out = self.asked(first=T0 + 11 * P, last=T0 + 13 * P)
        self.assertIn(" on its server (Acme Ltd) 1 recording (100 bytes) of that time. ", out)
        self.assertIn(" 2 recordings of that time, which this computer delivered under an earlier "
                      "pairing, stay there until the server's owner deletes them. It cannot ", out)
        _, out = self.asked(first=T0 + 13 * P, last=T0 + 14 * P)
        self.assertIn(". Its server (Acme Ltd) has no recording of that time from the present "
                      "pairing, and takes none later. 1 recording of that time, which this "
                      "computer delivered under an earlier pairing, stays there until the server's "
                      "owner deletes it. It cannot be undone. ", out)
        _, out = self.asked(first=T0 + 12 * P, last=T0 + 13 * P)
        self.assertNotIn("earlier pairing", out)

    def test_what_agents_have_read_and_titles_that_were_given_for_it(self):
        told = {"titles_left": 1, "read_by": 2}
        with mock.patch.object(deletion, "_out_of_reach", return_value=told):
            _, out = self.asked()
        self.assertIn(" 1 title of a piece of work was given for that time and stays: on the "
                      "server's computer `jobos server work acme --week ", out)
        self.assertIn(" 2 agents have read some of that time, and no deletion reaches what they "
                      "have kept of it: on the server's computer `jobos server reads acme --of ",
                      out)


class TheRequest(Case):
    """`POST /v1/delete` with `dry`."""

    def refused(self, body) -> tuple[int, str]:
        with self.assertRaises(api.Refused) as raised:
            self.api()._ask("POST", "/v1/delete", body)
        return raised.exception.status, raised.exception.error

    def test_it_answers_in_numbers_and_deletes_nothing(self):
        answer = self.api().would_delete(FIRST, LAST)
        self.assertEqual(set(answer), NUMBERS | MORE)
        self.assertEqual((answer["number"], answer["recordings"], answer["removed"]),
                         (None, 4, {"from": FIRST, "to": LAST - 1}))
        self.nothing_was_deleted()

    def test_it_counts_what_the_deletion_then_removes(self):
        said = self.api().would_delete(FIRST, LAST)
        done = self.api().delete("0" * 32, FIRST, LAST)
        self.assertEqual({key: said[key] for key in NUMBERS} | {"number": 1}, done)

    def test_a_deletion_is_never_taken_from_a_request_with_the_word(self):
        for body in ({"dry": False}, {"dry": 1}, {"dry": "yes"}, {"dry": True, "id": "0" * 32},
                     {"dry": False, "id": "0" * 32}):
            with self.subTest(body):
                self.assertEqual(self.refused({"from": FIRST, "to": LAST, **body}),
                                 (400, "bad_request"))
        self.nothing_was_deleted()

    def test_the_server_of_an_older_jobos_refuses_it(self):
        """Its request took these three fields and no others, from its first version on."""
        def older(service, client, body):
            deletion._takes(body, ("id", "from", "to"))
            raise AssertionError("it would have deleted")

        with mock.patch.object(deletion.Deletions, "by_client", older):
            self.assertEqual(self.refused({"from": FIRST, "to": LAST, "dry": True}),
                             (400, "bad_request"))
            _, out = self.asked()
        self.assertIn(" and on its server (Acme Ltd) the recordings of that time, the words", out)
        self.assertIn(" The server's JobOS is an older one, which does not say beforehand what it "
                      "has of that time. It cannot be undone. Go on? ", out)
        self.nothing_was_deleted()

    def test_a_server_that_cannot_delete_at_all(self):
        with mock.patch.object(api.Api, "would_delete", side_effect=api.Refused(
                404, {"error": "not_found"})):
            _, out = self.asked()
        self.assertIn(" does not delete it: its JobOS is an older one, which cannot delete a "
                      "stretch. What it has of that time stays there until ", out)


if __name__ == "__main__":
    unittest.main()
