"""What becomes of the recordings where the clock of the computer is set while they are written, back
or forward: which file is open, and which ones the uploader takes for finished.

The recorder is that of `tests/test_recorder_first_film.py`, with a stand-in for its programs and a
clock that the tests move.
"""

import unittest
from pathlib import Path

from jobos import ring
from jobos.client import uploader
from tests import test_recorder_first_film as films
from tests import test_recorder_supervisor as recorders

T0 = films.T0       # the start of a period


class TheOpenFile(films.Asked):
    def taken(self, track):
        """The files of a track that the uploader takes for finished by now."""
        found = ring.closed(ring.list_segments(self.root), self.t,
                            writing=uploader.being_written(Path(self.root)))
        return [segment.start - T0 for segment in found if segment.track == track]

    def recorded(self, *starts):
        """Files from before, each written for its five minutes."""
        for start in starts:
            for track in "va":
                recorders.put(self.root, track, T0 + start, mtime=T0 + start + 300)

    def begin(self):
        self.one_pass()
        self.both_begin()
        self.t += 5
        self.one_pass()

    def test_a_clock_that_is_set_forward_ends_no_file_that_is_still_written(self):
        """All of them were last written an hour ago at once."""
        self.begin()
        self.t += 3600
        self.assertEqual([self.taken(track) for track in "va"], [[], []])

    def test_nor_where_later_ones_are_there_from_before_the_clock_was_behind(self):
        self.recorded(2700, 3000)
        self.begin()
        self.t += 3600
        self.assertEqual([self.taken(track) for track in "va"], [[2700]] * 2,
                         "the last of them once the recorder has the next one open")


for _name in dir(films.Asked):      # which are run in their own class
    if _name.startswith("test_"):
        setattr(TheOpenFile, _name, None)


if __name__ == "__main__":
    unittest.main()
