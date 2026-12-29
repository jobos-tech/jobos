"""What `jobos client status` says of the deletions that are not finished: what the server has not
carried out, and what is still on this computer."""

import json
import os
import unittest
from unittest import mock

from jobos import files
from jobos.client import deletions, describe, pairing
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
        found = json.loads(self.command("status", "--json")[1])["deletions"]
        self.assertEqual([said for one in found for said in one["says"]], lines[2:-2],
                         "a program is told of the same deletions, in the same words")
        return lines[2:-2]

    def refused(self, reason, words=None, ago=0):
        """A deletion that the server refused for good so many seconds ago."""
        return self.deletion(FIRST, LAST, here=False, request=deletions.CLOSED, reason=reason,
                             words=words, closed=NOW - ago)

    def test_nothing_is_said_where_there_is_none(self):
        self.assertEqual(self.says(), [])
        self.deletion(FIRST, LAST, request=deletions.DONE)
        self.assertEqual(self.says(), [], "no recording of it is here, whatever was noted")

    def test_one_that_waits_for_the_server_with_its_stretch(self):
        """The second one reached to the present, and its command is gone. It ends when it was asked
        for."""
        said = (f"A deletion waits for the server at {self.known.server}: what this computer "
                "recorded from {} to {} is still to be deleted there. While the recorder runs, "
                "it asks the server again by itself.")
        self.deletion(FIRST, LAST, here=False)
        self.deletion(T0, None)
        self.assertEqual(self.says(), [said.format(self.at(FIRST), self.at(LAST)),
                                       said.format(self.at(T0), self.at(NOW - support.MINUTES))])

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
        """Also on a computer on which no recorder runs. The deletion stays on the list."""
        self.refused("not_allowed", "it does not")
        self.clock.now = NOW + 7 * DAY - 1
        [said] = self.says()
        self.assertIn(f" from {self.at(FIRST)} to ", said)
        self.assertEqual(len(self.at(FIRST)), len("2026-03-14 10:20:00"), "with its date by then")
        self.clock.now += 1
        self.assertEqual(self.says(), [])

    def test_and_for_as_long_as_something_is_here(self):
        self.refused("not_allowed", "it does not")
        self.clock.now = NOW + 1000 * DAY
        self.recording("v", FIRST)
        [refusal, here] = self.says()
        self.assertIn(" has not deleted what this computer recorded from ", refusal)
        self.assertEqual(here, support.STILL_HERE.format(self.at(FIRST), self.at(LAST)))

    def test_one_of_which_something_is_still_on_this_computer(self):
        said = support.STILL_HERE.format(self.at(FIRST), self.at(LAST))
        for where in (None, self.aside()):
            with self.subTest(where):
                name = self.recording("v", FIRST, where=where)
                self.deletion(FIRST, LAST, request=deletions.DONE)
                self.assertEqual(self.says(), [said])
                files.remove((where or self.root) / name)
                self.assertEqual(self.says(), [], "it has gone since")
                files.remove(deletions.deletions_file(self.dirs))

    def test_both_sides_of_one_and_what_is_left_of_another(self):
        """Also while the command is at work, which is less than a minute old. The other one had
        found nothing more when it was finished."""
        self.recording("v", FIRST)
        self.deletion(FIRST, None, ago=0)
        self.refused("not_allowed", "it does not")
        waits, here, refused, turned_up = self.says()
        self.assertTrue(waits.startswith("A deletion waits for the server at "), waits)
        self.assertEqual(here, support.STILL_HERE.format(self.at(FIRST), "now"))
        self.assertTrue(refused.startswith("The server at "), refused)
        self.assertEqual(turned_up, support.STILL_HERE.format(self.at(FIRST), self.at(LAST)))

    def test_a_recording_that_turned_up_when_all_of_the_stretch_was_gone(self):
        """It was on a volume that was away. One that began in the stretch because the clock was
        set back is not told apart from it: its name says the same."""
        self.recording("v", FIRST)
        self.deletion(FIRST, LAST, here=False)
        waits, here = self.says()
        self.assertTrue(waits.startswith("A deletion waits for the server at "))
        self.assertEqual(here, support.STILL_HERE.format(self.at(FIRST), self.at(LAST)))

    def test_what_is_still_here_is_said_of_a_computer_that_is_not_paired(self):
        self.recording("v", FIRST)
        self.deletion(FIRST, LAST, known=None)
        pairing.clear(self.dirs)
        self.assertIn("\n" + support.STILL_HERE.format(self.at(FIRST), self.at(LAST)) + "\n",
                      self.command("status")[1])

    def test_entries_that_cannot_be_read_are_named(self):
        with self.unreadable():
            status, _out, err = self.command("status")
        self.assertEqual(status, 1)
        self.assertTrue(err.startswith(f"jobos: {deletions.deletions_file(self.dirs)} cannot be "
                                       "read: Input/output error. "), err)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_list_behind_a_link_that_leads_nowhere_is_to_be_brought_back(self):
        """There is no file that could be moved away. The link is of the list or of a directory
        above it."""
        self.deletion(FIRST, LAST)
        place, tmp = deletions.deletions_file(self.dirs), self.home.parent
        disk = tmp / "disk"
        disk.mkdir()
        for number, link in enumerate((place, self.dirs.state)):
            behind = disk / f"of {number}"
            link.rename(behind)
            os.symlink(behind, link)
            self.assertEqual((self.command("status")[0], self.command("status")[2]), (0, ""))
            disk.rename(tmp / "away")
            with self.subTest(link=link):
                status, _out, err = self.command("status")
                self.assertEqual((status, err), (1, (
                    f"jobos: {place} cannot be read: {link} is a link to "
                    f"{os.path.realpath(tmp)}/disk/of {number}, and nothing is found there. "
                    "It is the list of the deletions that are not finished. Until it can be read, "
                    "nothing of this computer is sent or removed. Bring back what the link leads "
                    "to, for example by connecting its disk, and all of that goes on. If it is "
                    "gone for good, removing the link lets recording and delivery go on and "
                    "forgets those deletions. So ask for them again before anything is sent: end "
                    "the recorder with `jobos client stop`, remove the link, run `jobos client "
                    "delete` for each of them, and start the recorder again.\n")))
            (tmp / "away").rename(disk)
            self.assertEqual(self.command("status")[0], 0)
            link.unlink()
            behind.rename(link)

    def test_it_is_said_of_a_computer_that_is_no_longer_paired(self):
        self.refused("left")
        self.assertEqual(self.command("leave")[0], 0)
        out = self.command("status")[1]
        self.assertIn(f"\nThe server at {self.known.server} has not deleted what this ", out)


class InJson(support.Computer):
    """`jobos client status --json`, for a program. It is told what the sentences tell a person."""

    KEYS = {"client", "paused", "ring", "waiting", "call", "recorder", "pairing"}

    def json(self):
        status, out, err = self.command("status", "--json")
        return status, json.loads(out), err

    def deletions(self):
        status, found, err = self.json()
        self.assertEqual((status, err, found["deletions_unreadable"]), (0, "", None))
        return found["deletions"]

    def test_nothing_is_said_where_there_is_none(self):
        status, found, err = self.json()
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(found.keys(), self.KEYS | {"deletions", "deletions_unreadable",
                                                    "agent_entries"})
        self.assertEqual((found["deletions"], found["deletions_unreadable"]), ([], None))
        self.deletion(FIRST, LAST, request=deletions.DONE)
        self.assertEqual(self.deletions(), [], "no recording of it is here, whatever was noted")

    def test_each_that_waits_for_the_server_or_is_not_finished_here(self):
        self.recording("v", FIRST)
        self.deletion(FIRST, None, ago=0)
        self.deletion(T0, T0 + 60, answer={"unfinished": 2})
        with mock.patch.object(describe, "moment", lambda at, now: str(at)):
            waits, left = self.deletions()
        self.assertEqual({name: waits[name] for name in waits if name != "says"}, {
            "from": FIRST, "to": None, "recordings": None, "server": self.known.server,
            "request": "waiting", "reason": None, "words": None, "left_there": None,
            "here": True})
        self.assertEqual([said.split(":")[0] for said in waits["says"]],
                         ["A deletion waits for the server at http", "A deletion is not finished"])
        self.assertEqual((left["from"], left["to"], left["left_there"], left["here"]),
                         (T0, T0 + 60, 2, False))
        self.assertIn(f" 2 things of what this computer recorded from {T0} to {T0 + 60} are "
                      "still to be removed there. ", left["says"][0])

    def test_a_refusal_with_its_reason_for_as_long_as_the_sentences_say_it(self):
        self.deletion(FIRST, LAST, here=False, request=deletions.CLOSED, reason="too_old",
                      words="it began more than 24 hours ago", closed=NOW)
        [refused] = self.deletions()
        self.assertEqual((refused["request"], refused["reason"], refused["words"]),
                         ("closed", "too_old", "it began more than 24 hours ago"))
        self.assertEqual((refused["here"], len(refused["says"])), (False, 1))
        self.clock.now = NOW + 7 * DAY
        self.assertEqual(self.deletions(), [])

    def test_recordings_whose_time_was_deleted_on_the_server(self):
        """They have no stretch here, and are told of together in a sentence."""
        name = self.recording("v", FIRST)
        with self.in_use(name):
            self.assertFalse(deletions.remove_named(self.dirs, name))
        [left] = self.deletions()
        self.assertEqual((left["from"], left["to"], left["recordings"], left["request"],
                          left["here"]), (None, None, 1, None, True))
        self.assertIn(": 1 recording whose time was deleted on the server is still on this ",
                      left["says"][0])

    def test_a_ring_that_is_not_found(self):
        missing = self.home / "volume"
        files.write_json(self.dirs.config / "recorder.json", {"root": str(missing)})
        self.deletion(FIRST, LAST, request=deletions.DONE)
        [left] = self.deletions()
        self.assertEqual((left["request"], left["here"]), ("done", True))
        self.assertIn(str(missing), left["says"][0])

    def test_a_list_that_cannot_be_read_ends_it_as_it_ends_the_sentences(self):
        deletions.deletions_file(self.dirs).write_text("{", encoding="utf-8")
        plain, _out, why = self.command("status")
        status, found, err = self.json()
        self.assertEqual((status, err), (1, why))
        self.assertEqual(plain, 1)
        self.assertIsNone(found["deletions"])
        self.assertEqual(f"jobos: {found['deletions_unreadable']}\n", why)
        self.assertEqual(found["pairing"]["server"], self.known.server, "the rest is told")


if __name__ == "__main__":
    unittest.main()
