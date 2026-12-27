"""Which pairings are one computer. Each is judged as of the moment at which it was made, so a
deletion that names a computer covers the same pairings whoever is paired or leaves afterward."""

import dataclasses
import random
import unittest

from jobos import ring
from jobos.server import timeline
from jobos.server.store import Client
from tests.care_records_case import T0, Case, content
from tests.test_delete_records_a import STRETCH


def pairing(identifier: str, made: float, left: float | None = None, name: str = "laptop",
            job: str = "acme", revoked: float | None = None) -> Client:
    """A pairing that was made at the moment `made`, and that ended at the others that are given."""
    return Client(id=identifier, name=name, system="linux", job=job, created_at=made, seen_at=None,
                  status=None, revoked_at=revoked, left_at=left)


class Rule(unittest.TestCase):
    """`timeline.computers`, asked about pairings that are made here."""

    def are(self, expected: dict[str, str], *paired: Client) -> None:
        """That each pairing has the one that `expected` names stand for it, in whatever order
        they are given."""
        for shuffle in range(6):
            order = list(paired)
            random.Random(shuffle).shuffle(order)
            with self.subTest(order=[client.id for client in order]):
                self.assertEqual(timeline.computers(order), expected)

    def test_a_third_that_is_made_beside_the_second_takes_nothing_from_the_first_two(self):
        first, second = pairing("c_1", 1, left=10), pairing("c_2", 20)
        self.are({"c_1": "c_2", "c_2": "c_2"}, first, second)
        together = {"c_1": "c_2", "c_2": "c_2", "c_3": "c_3"}
        self.are(together, first, second, pairing("c_3", 30))
        self.are(together, first, pairing("c_2", 20, left=40), pairing("c_3", 30))
        self.are(together, first, second, pairing("c_3", 30, left=40))
        # Two computers have had the name by now, and nothing says which of them comes back.
        self.are({**together, "c_4": "c_4"}, first, pairing("c_2", 20, left=40),
                 pairing("c_3", 30, left=40), pairing("c_4", 50))

    def test_one_that_is_made_beside_one_in_force_stays_another_when_that_one_ends(self):
        apart = {"c_1": "c_1", "c_2": "c_2"}
        self.are(apart, pairing("c_1", 1), pairing("c_2", 20))
        self.are(apart, pairing("c_1", 1, left=30), pairing("c_2", 20))
        self.are(apart, pairing("c_1", 1, revoked=20.5), pairing("c_2", 20))

    def test_leaving_and_pairing_anew_three_times_is_one_computer(self):
        paired = [pairing("c_9", 1, left=2), pairing("c_5", 3, revoked=4),
                  pairing("c_7", 5, left=8, revoked=6)]
        self.are(dict.fromkeys(("c_9", "c_5", "c_7", "c_1"), "c_1"), *paired, pairing("c_1", 6))
        self.are(dict.fromkeys(("c_9", "c_5", "c_7"), "c_7"), *paired)

    def test_one_that_ended_at_the_moment_at_which_the_next_was_made_had_ended(self):
        self.are({"c_1": "c_2", "c_2": "c_2"}, pairing("c_1", 1, left=5), pairing("c_2", 5))

    def test_a_job_and_a_name_have_computers_of_their_own(self):
        self.are({"c_1": "c_4", "c_2": "c_2", "c_3": "c_3", "c_4": "c_4"},
                 pairing("c_1", 1, left=10), pairing("c_2", 2, job="globex"),
                 pairing("c_3", 3, name="tower"), pairing("c_4", 11))

    def test_of_two_that_were_made_at_one_moment_the_first_by_its_identifier_came_first(self):
        first, second = pairing("c_b", 5), pairing("c_c", 5)
        self.are({"c_x": "c_b", "c_b": "c_b", "c_c": "c_c"},
                 pairing("c_x", 1, left=2), first, second)
        self.are({"c_b": "c_b", "c_c": "c_c", "c_a": "c_a"},
                 first, second, pairing("c_a", 9, left=10))

    def test_what_was_reckoned_for_a_pairing_stays_whatever_is_made_or_ends_later(self):
        """Histories of one name, in which a computer is paired or leaves at each moment."""
        for seed in range(60):
            chance, held = random.Random(seed), {}
            paired: list[Client] = []
            for moment in range(1, 13):
                in_force = [number for number, client in enumerate(paired)
                            if client.left_at is None]
                if in_force and chance.random() < 0.5:
                    number = chance.choice(in_force)
                    paired[number] = dataclasses.replace(paired[number], left_at=moment)
                else:
                    paired.append(pairing(f"c_{chance.randrange(16 ** 6):06x}", moment))
                stands = timeline.computers(chance.sample(paired, len(paired)))
                for number, client in enumerate(paired):
                    # The pairings before it that are its computer's.
                    now = [one.id for one in paired[:number]
                           if stands[one.id] == stands[client.id]]
                    self.assertEqual(now, held.setdefault(client.id, now), (seed, moment, number))


class WhatADeletionCovers(Case):
    """A deletion that names one pairing, and the recordings that others deliver afterward."""

    def setUp(self):
        super().setUp()
        self.first = self.paired_later()

    def paired_later(self):
        """A computer named laptop that is paired a while later."""
        self.now += 60
        return self.paired()

    def leaves(self, client) -> None:
        self.now += 60
        self.store.leave(client.id)

    def is_covered(self, client, second: int) -> bool:
        """Whether a recording of this pairing that holds a moment of the stretch, and which began
        this many seconds after `T0`, is turned away."""
        name = ring.segment_name(ring.VIDEO, T0 + second)
        status, answer = self.request(client, name, content(name), T0 + 150)
        self.assertEqual(status, 200 if answer.get("deleted") else 201)
        self.assertEqual(name in self.names(client), "deleted" not in answer)
        return "deleted" in answer

    def test_the_computer_goes_on_being_covered_when_another_takes_its_name_beside_it(self):
        self.leaves(self.first)
        second = self.paired_later()
        self.delete(*STRETCH, clients=[self.first.id])
        self.assertTrue(self.is_covered(second, 1))
        third = self.paired_later()
        self.assertTrue(self.is_covered(second, 2))
        self.assertFalse(self.is_covered(third, 3))
        self.leaves(third)
        self.assertTrue(self.is_covered(second, 4))

    def test_another_of_its_name_is_not_covered_when_the_computer_leaves(self):
        second = self.paired_later()
        self.delete(*STRETCH, clients=[self.first.id])
        self.assertFalse(self.is_covered(second, 1))
        self.leaves(self.first)
        self.assertFalse(self.is_covered(second, 2))


if __name__ == "__main__":
    unittest.main()
