"""`jobos server delete` on a computer that records for the job itself: what its own ring still has
of the time goes with what the server has. What another program has open there is said to be left.

The server runs beside the command. The files of the ring are made of bytes, and one that another
program has open is one whose removal the system refuses, as Windows does."""

import errno
import os
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, ring
from jobos.client import deletions, describe, pairing
from jobos.client import run as client_run
from jobos.client.uploader import _mark
from tests.care_records_case import P, T0, content
from tests.front_case import MAIL, SHEET
from tests.test_care_records_commands import Keyboard
from tests.test_front_delete import SIGNAL, Case

LEFT = ("jobos: 2 recordings of that time are still on this computer, such as one that another "
        "program has open. They go by themselves as soon as nobody has them open, while the "
        "recorder runs, and `jobos client status` names them until then\n")
ONE = ("jobos: 1 recording of that time is still on this computer, such as one that another "
       "program has open. It goes by itself as soon as nobody has it open, while the recorder "
       "runs, and `jobos client status` names it until then\n")


class OwnRing(Case):
    """A computer that records for the job of the server that runs on it. Its recorder is paused, so
    the newest recording of each track stays in the ring although the server has it."""

    def setUp(self):
        super().setUp()
        self.pair(self.client.id)
        self.root = pairing.ring_dir(self.dirs)
        self.root.mkdir(parents=True, exist_ok=True)
        self.held: set[str] = set()
        remove = files.remove

        def refuses(path):
            if Path(path).parent == self.root and Path(path).name in self.held:
                raise PermissionError(errno.EACCES, "Permission denied", str(path))
            return remove(path)

        self.enterContext(mock.patch.object(files, "remove", refuses))
        self.last = [self.keeps(11, ring.VIDEO), self.keeps(11, ring.AUDIO)]

    def pair(self, client: str):
        """Pair this computer as this one. It can reach its own server at an address of any
        kind."""
        pairing.save(self.dirs, pairing.Pairing("https://recordings.example.com", client, "t",
                                                {"slug": "acme"}))

    def keeps(self, number: int, track: str, delivered: bool = True, seconds: int = P) -> str:
        """Have the ring hold the recording of a period, or of its first `seconds`, and the server
        too where it is `delivered`. Its name."""
        start = T0 + number * P
        name = ring.segment_name(track, start)
        path = self.root / name
        path.write_bytes(content(name))
        os.utime(path, (start + seconds - 1,) * 2)
        if delivered:
            if name not in self.names(self.client):
                self.deliver(self.client, start, start + seconds - 1, track)
            marks = files.read_json(client_run.uploaded_file(self.dirs), default={})
            marks |= {one.name: _mark(one) for one in ring.list_segments(self.root)
                      if one.name == name}
            files.write_json(client_run.uploaded_file(self.dirs), marks)
        return name

    def here(self) -> list[str]:
        return sorted(one.name for one in ring.list_segments(self.root))

    def last_period(self, *more):
        return self.deletes(*self.stretch(T0 + 11 * P, T0 + 12 * P), "--yes", *more)

    def says(self) -> str:
        """What `jobos client status` says of the deletions."""
        return " ".join(describe.undeleted(deletions.entries(self.dirs), 0))

    def test_what_its_ring_still_has_goes_at_once(self):
        status, out, err = self.last_period()
        self.assertEqual((status, err, self.here()), (0, "", []))
        self.assertIn("Deleted: 2 recordings", out)
        self.assertEqual(deletions.entries(self.dirs), [])
        self.assertEqual(files.read_json(client_run.uploaded_file(self.dirs)), {},
                         "a name says when this computer recorded")

    def test_what_another_program_has_open_is_counted_and_goes_once_nobody_has(self):
        self.held |= set(self.last)
        status, out, err = self.last_period()
        self.assertEqual((status, err, self.here()), (1, LEFT, sorted(self.last)))
        self.assertIn("Deleted: 2 recordings", out)
        self.assertIn("2 recordings whose time was deleted on the server are still on this "
                      "computer", self.says())
        # Nobody asks the server about them, and none is delivered again.
        self.assertLessEqual(set(self.last), deletions.covered(self.dirs))
        client_run.go_on_with_deletions(self.dirs, pairing.load(self.dirs), None, True)
        self.assertEqual(self.here(), sorted(self.last))
        self.held.clear()
        client_run.go_on_with_deletions(self.dirs, pairing.load(self.dirs), None, True)
        self.assertEqual((self.here(), self.says()), ([], ""))

    def test_one_is_said_as_one_and_is_not_written_down_twice(self):
        self.held.add(self.last[0])
        for _ in range(2):
            self.assertEqual((self.last_period()[::2], self.here()), ((1, ONE), [self.last[0]]))
        self.assertEqual([one.names for one in deletions.entries(self.dirs)], [[self.last[0]]])

    def test_what_the_server_has_left_is_said_too(self):
        """A program can have files of both open."""
        self.held.add(self.last[0])
        remove = files.remove
        there = self.file(self.client, self.last[1])

        def refuses(path):
            if Path(path) == there:
                raise PermissionError(errno.EACCES, "Permission denied", str(path))
            return remove(path)

        with mock.patch.object(files, "remove", refuses):
            status, _, err = self.last_period()
        self.assertEqual((status, err), (1, (
            "jobos: 2 things could not be removed yet, such as a file that another program has "
            "open. The server tries it again every hour and when it starts; `jobos server "
            "deletions acme` says when it is done. ") + ONE.removeprefix("jobos: ")))

    def test_what_is_not_delivered_waits_for_the_server_to_turn_it_away(self):
        """It can be the one that the recorder is writing."""
        name = self.keeps(12, ring.VIDEO, delivered=False)
        status, _, err = self.deletes(*self.stretch(T0 + 11 * P, T0 + 13 * P), "--yes")
        self.assertEqual((status, err, self.here()), (0, "", [name]))

    def test_what_holds_nothing_of_the_time_stays(self):
        status, _, err = self.deletes(*self.stretch(T0 + 10 * P, T0 + 11 * P), "--yes")
        self.assertEqual((status, err, self.here()), (0, "", sorted(self.last)))

    def test_the_newest_stays_where_it_ended_before_the_time(self):
        """As one that was recorded up to a pause."""
        name = self.keeps(12, ring.VIDEO, seconds=100)
        status, _, err = self.deletes(*self.stretch(T0 + 12 * P + 150, T0 + 13 * P), "--yes")
        self.assertEqual((status, err, self.here()), (0, "", sorted([*self.last, name])))

    def test_another_computer_is_not_this_one(self):
        self.period(11, self.paired("desk"))
        self.assertEqual(self.last_period("--client", "desk")[::2], (0, ""))
        self.assertEqual(self.here(), sorted(self.last))
        self.assertEqual(self.last_period("--client", "laptop")[::2], (0, ""))
        self.assertEqual(self.here(), [])

    def test_a_computer_that_is_paired_with_another_server_or_not_at_all(self):
        """The other server can have a job of the same name."""
        for leaves in (lambda: self.pair("c_000000000000"), lambda: pairing.clear(self.dirs)):
            leaves()
            self.assertEqual((self.last_period()[::2], self.here()), ((0, ""), sorted(self.last)))

    def test_nothing_goes_where_the_person_does_not_agree(self):
        words = self.stretch(T0 + 11 * P, T0 + 12 * P)
        self.assertEqual(self.deletes(*words, keyboard=Keyboard("n"))[0], 1)
        self.assertEqual(self.here(), sorted(self.last))

    def test_the_times_of_an_application(self):
        self.noted((0, SHEET), (11 * P + 30, SIGNAL), (11 * P + 60, MAIL), (11 * P + 200, SIGNAL),
                   (11 * P + 230, SHEET), end=12 * P)
        self.held.add(self.last[1])
        status, out, err = self.deletes("--app", "signal", "--yes")
        self.assertEqual((status, err, self.here()), (1, ONE, [self.last[1]]), out)

    def test_the_times_of_an_application_of_which_two_are_in_one_recording(self):
        """Such a recording is counted once."""
        self.keeps(9, ring.AUDIO)
        self.noted((0, SHEET), (9 * P + 30, SIGNAL), (9 * P + 40, SHEET), (11 * P + 30, SIGNAL),
                   (11 * P + 40, SHEET), end=12 * P)
        self.held |= set(self.here())
        status, out, err = self.deletes("--app", "signal", "--yes")
        self.assertEqual((status, err), (1, LEFT.replace("2 rec", "3 rec")), out)


if __name__ == "__main__":
    unittest.main()
