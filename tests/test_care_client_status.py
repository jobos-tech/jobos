"""What `jobos client status` says of the deletions that the server has not carried out."""

import unittest

from jobos.client import deletions
from tests import care_client_support as support

T0, NOW = support.T0, support.NOW
DAY = 86400

FIRST, LAST = T0 + 300, T0 + 600


class OfADeletion(support.Computer):
    def says(self):
        """What `jobos client status` prints between the state of the recorder and the ring."""
        status, out, err = self.command("status")
        self.assertEqual((status, err), (0, ""))
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("Paired with "), lines)
        self.assertTrue(lines[1].startswith("The recorder "), lines)
        self.assertRegex(lines[-2], r"\A\d+ recordings? \(.*\) in the ring at ")
        return lines[2:-2]

    def refused(self, reason, words=None, ago=0):
        """A deletion that the server refused for good so many seconds ago."""
        return self.deletion(FIRST, LAST, here=False, request=deletions.CLOSED, reason=reason,
                             words=words, closed=NOW - ago)

    def test_nothing_is_said_where_there_is_none(self):
        self.assertEqual(self.says(), [])
        self.deletion(FIRST, LAST, request=deletions.DONE)
        self.assertEqual(self.says(), [], "what is still here is the recorder's to remove")

    def test_one_that_waits_for_the_server_with_its_stretch(self):
        said = (f"A deletion waits for the server at {self.known.server}: what this computer "
                "recorded from {} to {} is still to be deleted there. While the recorder runs, "
                "it asks the server again by itself.")
        self.deletion(FIRST, LAST, here=False)
        self.deletion(T0, None)
        self.assertEqual(self.says(), [said.format(self.at(FIRST), self.at(LAST)),
                                       said.format(self.at(T0), "now")])

    def test_one_that_the_server_refused_with_the_reason_and_who_can_delete_it(self):
        for reason, words, why in (
                ("too_old", "it began more than 24 hours ago",
                 " and says: it began more than 24 hours ago"),
                (deletions.NOT_SERVED, None,
                 ": its JobOS is an older one, which cannot delete a stretch"),
                ("revoked", None, ": the server ended this computer's pairing")):
            with self.subTest(reason):
                deletions.deletions_file(self.dirs).unlink(missing_ok=True)
                self.refused(reason, words)
                self.assertEqual(self.says(), [
                    f"The server at {self.known.server} has not deleted what this computer "
                    f"recorded from {self.at(FIRST)} to {self.at(LAST)}{why}. What it has of "
                    "that time stays there until its owner deletes it."])

    def test_a_refusal_is_said_for_seven_days(self):
        """Also on a computer on which no recorder runs that would drop it."""
        self.refused("not_allowed", "it does not")
        self.clock.now = NOW + 7 * DAY - 1
        [said] = self.says()
        self.assertIn(f" from {self.at(FIRST)} to ", said)
        self.assertEqual(len(self.at(FIRST)), len("2026-03-14 10:20:00"), "with its date by then")
        self.clock.now += 1
        self.assertEqual(self.says(), [])

    def test_it_is_said_of_a_computer_that_is_no_longer_paired(self):
        self.refused("left")
        self.assertEqual(self.command("leave")[0], 0)
        out = self.command("status")[1]
        self.assertIn(f"\nThe server at {self.known.server} has not deleted what this ", out)


if __name__ == "__main__":
    unittest.main()
