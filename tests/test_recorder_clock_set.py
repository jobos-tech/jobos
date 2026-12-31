"""What becomes of the recordings where the clock of the computer is set while they are written, back
or forward: which file is open, and which ones the uploader takes for finished.

The recorder is that of `tests/test_recorder_first_film.py`, with a stand-in for its programs and a
clock that the tests move.
"""

import unittest
from pathlib import Path

from jobos import files, ring
from jobos.client import uploader
from tests import test_recorder_first_film as films
from tests import test_recorder_supervisor as recorders

T0 = films.T0       # the start of a period


class TheOpenFile(films.Asked):
    def taken(self, track):
        """The files of a track that the uploader takes for finished by now, by the last status."""
        said = files.read_json(Path(self.root, "status.json"))
        found = ring.closed(ring.list_segments(self.root), self.t,
                            writing=uploader.open_files(said))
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

    def test_programs_that_go_on_over_a_step_back_and_write_nothing_are_ended_in_time(self):
        """A screen that ffmpeg reads itself has no feeder that ends there."""
        self.begin()
        self.t -= 3600
        self.one_pass()
        self.t += self.made.cfg["stall_seconds"] + 1
        self.one_pass()
        self.assertEqual([writer.alive() for writer in self.made.writers], [False] * 2)

    def test_the_status_never_says_that_nothing_is_written_since_a_moment_to_come(self):
        self.one_pass()
        self.t -= 3600
        status = self.one_pass()
        self.assertEqual([status[kind]["silent_since"] for kind in ("video", "audio")],
                         [self.t] * 2)

    def test_nor_where_later_ones_are_there_from_before_the_clock_was_behind(self):
        self.recorded(2700, 3000)
        self.begin()
        self.t += 3600
        self.assertEqual([self.taken(track) for track in "va"], [[2700]] * 2,
                         "the last of them once the recorder has the next one open")


class BehindTheLeap(TheOpenFile):
    """The feeders end where the clock was set (`shared.Rounds`), and the encoders behind them. The
    recorder begins new files, in a ring that can have later names than theirs."""

    def leaps(self, seconds):
        """The clock is set while both are recorded. Returns the second of the new files."""
        for writer in self.made.writers:
            for program in (writer.proc, writer.feeder):
                program.poll.return_value = 0
        self.t += seconds
        self.assertEqual(self.one_wait(), 0, "the next pass comes at once")
        self.one_pass()
        self.both_begin()
        return int(self.t) - T0

    def goes_on(self, began, seconds):
        """Both are written for so long, and ffmpeg cuts their files at the full five minutes. Holds
        after every second that the uploader takes no open file for finished, also in the seconds in
        which the recorder's status still names the one before. Returns when each was begun."""
        opened, until = [began], self.t + seconds
        while self.t < until:
            self.t += 1
            second = int(self.t) - T0
            if second % ring.PERIOD == 0:
                opened.append(second)
            self.grows(opened[-1], size=0 if second == opened[-1] else second)
            for track in "va":
                self.assertNotIn(opened[-1], self.taken(track), f"after {self.t - T0} s")
            if second % 5 == 3:
                status = self.one_pass()
                self.assertEqual([status[kind]["state"] for kind in ("video", "audio")],
                                 ["running"] * 2)
        self.assertEqual(status["writing"], {
            track: ring.segment_name(track, T0 + opened[-1]) for track in "va"})
        self.assertEqual([status[kind]["silent_since"] for kind in ("video", "audio")], [None] * 2)
        return opened

    def both_go_on(self, leap):
        """In the minutes behind it, over the next changes of files, and for longer than the
        recorder lets a writer go on whose file does not grow."""
        self.t = T0 + 3700.0
        self.recorded(3000, 3300)
        self.begin()
        began = self.leaps(leap)
        programs = [writer.proc for writer in self.made.writers]
        opened = self.goes_on(began, 700)
        self.assertGreater(len(opened), 2)
        self.assertEqual([writer.proc for writer in self.made.writers], programs)
        for track in "va":
            self.assertEqual(sorted(self.taken(track)), sorted([3000, 3300, 3700, *opened[:-1]]))
        self.assertNotIn("no output", self.log_text())

    def test_an_hour_back(self):
        self.both_go_on(-3600)

    def test_six_minutes_back(self):
        self.both_go_on(-360)

    def test_an_hour_forward(self):
        self.both_go_on(3600)

    def test_a_wait_from_before_the_step_is_over(self):
        """Programs that were ended because nothing came of them are started again some seconds
        later. An hour back, that moment is one that has still to come."""
        self.begin()
        self.t += self.made.cfg["stall_seconds"] + 1
        self.one_pass()
        self.t += self.made.cfg["idle_retry_seconds"]
        self.one_pass()
        self.both_begin()
        self.t += 60
        self.leaps(-3600)
        self.assertEqual([writer.alive() for writer in self.made.writers], [True] * 2)

    def test_a_wait_is_waited_for_where_the_clock_goes_on(self):
        self.begin()
        self.t += self.made.cfg["stall_seconds"] + 1
        self.one_pass()
        self.t += self.made.cfg["idle_retry_seconds"] - 1
        self.one_pass()
        self.assertEqual([writer.alive() for writer in self.made.writers], [False] * 2)


class WhileTheNextFilmHasNoPicture(films.OfAStillScreen):
    def test_that_wait_is_over_behind_a_step_back(self):
        """All of the programs end there, those of the next film as well."""
        for program in (*self.before, *self.next):
            program.poll.return_value = 0
        self.t -= 3600
        self.one_pass()
        self.assertEqual((self.film.ahead, self.film.goes_on_until), (None, 0.0))
        begun = self.film.proc
        for _ in range(3):
            self.t += 5
            self.one_pass()
        self.assertEqual((self.film.proc, self.film.alive()), (begun, True))


for _name in dir(films.OfAStillScreen):     # which are run in their own classes
    if _name.startswith("test_"):
        setattr(WhileTheNextFilmHasNoPicture, _name, None)
for _name in dir(films.Asked):
    if _name.startswith("test_"):
        setattr(TheOpenFile, _name, None)
for _name in dir(TheOpenFile):
    if _name.startswith("test_"):
        setattr(BehindTheLeap, _name, None)


if __name__ == "__main__":
    unittest.main()
