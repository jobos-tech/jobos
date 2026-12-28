"""Which pairings are one computer: the rule, the owner's answer that tells it, and the
command that goes by it.

A computer that is paired anew leaves its earlier pairing behind as ended. `jobos server
frame --client NAME` takes a name for the computer across those pairings, and the server's
page draws one bar for it. Both go by `timeline.computers`.
"""

import contextlib
import io
import itertools
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, paths
from jobos.server import run, timeline
from jobos.server.store import Client, Store
from tests.test_server_app import OWNER, ListenerCase


class Rule(unittest.TestCase):
    """`timeline.computers`, asked about pairings that are made here."""

    def paired(self, identifier, created, name="laptop", job="acme", **ended):
        """A pairing that was made at the moment `created`, with `left_at` or `revoked_at`
        where it has ended."""
        return Client(id=identifier, name=name, system="linux", job=job, created_at=created,
                      seen_at=None, status=None, revoked_at=ended.get("revoked_at"),
                      left_at=ended.get("left_at"))

    def test_the_pairing_in_force_stands_for_those_that_ended(self):
        """In whatever order they are given."""
        pairings = [self.paired("c_left", 1.0, left_at=10.0),
                    self.paired("c_force", 31.0),
                    self.paired("c_revoked", 11.0, revoked_at=30.0)]
        for order in itertools.permutations(pairings):
            with self.subTest(order=[client.id for client in order]):
                self.assertEqual(timeline.computers(order), {
                    "c_left": "c_force", "c_force": "c_force", "c_revoked": "c_force"})

    def test_the_newest_stands_for_all_where_all_have_ended(self):
        """The newest is the one that was paired last."""
        pairings = [self.paired("c_b", 1.0, left_at=10.0),
                    self.paired("c_a", 60.0, revoked_at=90.0),
                    self.paired("c_c", 20.0, left_at=50.0)]
        for order in itertools.permutations(pairings):
            with self.subTest(order=[client.id for client in order]):
                self.assertEqual(timeline.computers(order), {
                    "c_a": "c_a", "c_b": "c_a", "c_c": "c_a"})

    def test_each_stands_for_itself_where_each_was_made_beside_another(self):
        """They are computers that share a name."""
        self.assertEqual(timeline.computers([self.paired("c_old", 1.0, left_at=10.0),
                                             self.paired("c_one", 2.0),
                                             self.paired("c_two", 3.0)]),
                         {"c_old": "c_old", "c_one": "c_one", "c_two": "c_two"})

    def test_another_name_or_another_job_is_another_computer(self):
        """A computer that left one job and records for another has a pairing in each."""
        self.assertEqual(timeline.computers([
            self.paired("c_acme", 1.0, left_at=10.0),
            self.paired("c_desk", 2.0, name="desktop"),
            self.paired("c_globex", 5.0, job="globex"),
            self.paired("c_before", 3.0, job="globex", left_at=4.0)]), {
                "c_acme": "c_acme", "c_desk": "c_desk", "c_globex": "c_globex",
                "c_before": "c_globex"})

    def test_no_pairing_is_no_computer(self):
        self.assertEqual(timeline.computers([]), {})


class OwnersAnswer(ListenerCase):
    """`GET /v1/owner/clients`, from a real listener."""

    KEYS = {"id", "name", "system", "job", "created_at", "seen_at", "status", "revoked_at",
            "left_at"}

    def setUp(self):
        super().setUp()
        # Every look at the clock is a second later, so each pairing is newer than the last.
        self.store.clock = itertools.count(1_000_000).__next__

    def test_each_pairing_names_the_one_that_stands_for_its_computer(self):
        first, first_token = self.paired()
        self.ask("POST", "/v1/leave", token=first_token)
        second, _ = self.paired()
        self.store.revoke(second)
        third, third_token = self.paired()
        self.ask("POST", "/v1/status", {"recorder": {"state": "recording"}}, token=third_token)
        other, _ = self.paired(name="desktop")
        status, answer = self.ask("GET", "/v1/owner/clients", token=OWNER)
        self.assertEqual(status, 200)
        self.assertEqual([(found["id"], found["computer"]) for found in answer["clients"]],
                         [(first, third), (second, third), (third, third), (other, other)])
        for found in answer["clients"]:
            with self.subTest(client=found["name"]):
                self.assertEqual(set(found), self.KEYS | {"computer", "state"},
                                 "nothing else of the answer is new")
                kept = self.store.client(found["id"])
                self.assertEqual({key: found[key] for key in self.KEYS},
                                 {key: getattr(kept, key) for key in self.KEYS})

    def test_a_job_does_not_stand_for_another(self):
        """The answer lists the pairings of every job, and the page shows one job."""
        self.store.add_job("globex")
        here, token = self.paired()
        self.ask("POST", "/v1/leave", token=token)
        there, _ = self.paired(job="globex")
        _, answer = self.ask("GET", "/v1/owner/clients", token=OWNER)
        self.assertEqual({found["id"]: found["computer"] for found in answer["clients"]},
                         {here: here, there: there})

    def test_the_answer_to_a_revocation_is_as_it_was(self):
        client, _ = self.paired()
        _, answer = self.ask("POST", f"/v1/owner/clients/{client}/revoke", token=OWNER)
        self.assertEqual(set(answer["client"]), self.KEYS)


class Command(unittest.TestCase):
    """`jobos server frame JOB --client NAME`, on records without a recording."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(Path(tmp.name) / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        # Every look at the clock is a second later, so each pairing is newer than the last.
        self.store = Store(run.store_path(paths.prepare(paths.dirs())),
                           clock=itertools.count(1_000_000).__next__)
        self.addCleanup(self.store.close)
        self.store.add_job("acme")

    def pair(self, name="laptop"):
        client, _ = self.store.pair(self.store.invite("acme"), name, "linux")
        return client.id

    def refused(self, *words):
        """What the command complains of, which here is that nothing is recorded where the
        name was taken for a computer."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["server", "frame", "acme", *words])
        self.assertEqual((code, out.getvalue()), (1, ""))
        return err.getvalue()

    def test_a_name_that_two_computers_share_is_refused_with_every_identifier(self):
        ended = self.pair()
        self.store.leave(ended)
        one, two = self.pair(), self.pair()
        self.assertEqual(self.refused("--client", "laptop"),
                         "jobos: more than one computer is named laptop; give the identifier "
                         f"of one: {ended}, {one}, {two}\n")
        for identifier in (ended, one, two):
            self.assertEqual(self.refused("--client", identifier),
                             "jobos: nothing is recorded for this job yet\n")

    def test_a_name_is_taken_for_all_the_pairings_that_the_rule_calls_one_computer(self):
        """The command has no rule of its own beside `timeline.computers`."""
        ended = self.pair()
        self.store.leave(ended)
        force = self.pair()
        self.pair("desktop")
        self.assertEqual(self.refused("--client", "laptop"),
                         "jobos: nothing is recorded for this job yet\n")
        with mock.patch.object(timeline, "computers",
                               side_effect=lambda paired: {one.id: one.id for one in paired}):
            self.assertEqual(self.refused("--client", "laptop"),
                             "jobos: more than one computer is named laptop; give the "
                             f"identifier of one: {ended}, {force}\n")


if __name__ == "__main__":
    unittest.main()
