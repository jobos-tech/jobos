import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from jobos import ring

T0 = 1773483300  # 2026-03-14 10:15:00 UTC


class Names(unittest.TestCase):
    def test_name_states_track_and_start_in_utc(self):
        self.assertEqual(ring.segment_name("v", T0), "v-20260314T101500.mkv")
        self.assertEqual(ring.segment_name("a", T0 + ring.PERIOD), "a-20260314T102000.mkv")

    def test_name_from_an_aware_datetime_is_converted_to_utc(self):
        local = datetime(2026, 3, 14, 12, 15, tzinfo=timezone(timedelta(hours=2)))
        self.assertEqual(ring.segment_name("v", local), "v-20260314T101500.mkv")

    def test_a_segment_ends_where_the_clock_passes_the_next_period(self):
        self.assertEqual(T0 % ring.PERIOD, 0)
        self.assertEqual(ring.period_end(T0), T0 + ring.PERIOD)
        self.assertEqual(ring.period_end(T0 + 143), T0 + ring.PERIOD, "a short first segment")
        self.assertEqual(ring.period_end(T0 + ring.PERIOD - 1), T0 + ring.PERIOD)

    def test_a_track_is_one_lower_case_letter(self):
        for bad in ("", "V", "va", "1", "-"):
            with self.assertRaises(ValueError, msg=bad):
                ring.segment_name(bad, T0)

    def test_parse_reverses_name(self):
        for track in "vam":
            self.assertEqual(ring.parse_name(ring.segment_name(track, T0)), (track, T0))

    def test_a_name_is_read_whole(self):
        """The `$` of a pattern also stands before a line feed that ends the text, so a
        name that is checked up to it is taken with a line feed after it."""
        name = ring.segment_name("v", T0)
        self.assertEqual(ring.parse_name(name), ("v", T0))
        self.assertIsNone(ring.parse_name(name + "\n"))

    def test_parse_refuses_what_is_not_a_segment(self):
        for name in (
            "status.json",
            "v-20260314T101500.mkv.part",
            "v-20260314T101500.mp4",
            "V-20260314T101500.mkv",
            "v-2026-03-14T10:15:00.mkv",
            "v-20261341T101500.mkv",   # month 13
            "v-20260314T256000.mkv",   # hour 25
            "../v-20260314T101500.mkv",
            "dir/v-20260314T101500.mkv",
        ):
            self.assertIsNone(ring.parse_name(name), name)


class Listing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def put(self, track, start, size=10, mtime=None):
        path = self.root / ring.segment_name(track, start)
        path.write_bytes(b"x" * size)
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        return path

    def test_a_missing_directory_is_an_empty_ring(self):
        self.assertEqual(ring.list_segments(self.root / "absent"), [])

    def test_segments_come_oldest_first_and_other_files_are_ignored(self):
        self.put("v", T0 + 300)
        self.put("a", T0 + 300, size=3)
        self.put("v", T0)
        (self.root / "status.json").write_text("{}")
        (self.root / "v-20260314T101500.mkv.part").write_text("x")
        got = ring.list_segments(self.root)
        self.assertEqual([(s.track, s.start) for s in got],
                         [("v", T0), ("a", T0 + 300), ("v", T0 + 300)])
        self.assertEqual(got[1].size, 3)
        self.assertEqual(got[0].end, T0 + 300)

    def test_a_file_pruned_during_the_listing_is_left_out(self):
        kept = self.put("v", T0)
        gone = self.put("v", T0 + 300)
        real_stat = os.stat

        def stat(path, *args, **kwargs):
            if os.fspath(path) == os.fspath(gone):
                raise FileNotFoundError(path)
            return real_stat(path, *args, **kwargs)

        with mock.patch("jobos.ring.os.stat", stat):
            got = ring.list_segments(self.root)
        self.assertEqual([s.name for s in got], [kept.name])


class Closed(unittest.TestCase):
    def segment(self, track, start, mtime):
        return ring.Segment(ring.segment_name(track, start), track, start, 10, mtime)

    def found(self, segments, now, **more):
        return [(s.track, s.start) for s in ring.closed(segments, now, **more)]

    def after_a_change(self, now):
        """Both tracks have a new file, and the last write of every file was a moment ago."""
        return [self.segment(track, start, now - 1) for start in (T0, T0 + 300) for track in "va"]

    def test_a_segment_with_a_later_one_is_closed_a_minute_after_that_one_began(self):
        """Where nobody says more: the next file is begun before the writer of the one before is
        ended. The last write tells nothing, neither one of just now nor one of long ago."""
        for now, closed in ((T0 + 300, []), (T0 + 301, []), (T0 + 359.9, []),
                            (T0 + 360, [("v", T0), ("a", T0)])):
            self.assertEqual(self.found(self.after_a_change(now), now), closed, now)
            still = [self.segment("v", T0, T0), self.segment("v", T0 + 300, now)]
            self.assertEqual(self.found(still, now), closed[:1], now)

    def test_the_recorder_says_it_at_once(self):
        """By naming a later file as the one that it has open, for each track by itself."""
        now = T0 + 301
        segments = [self.segment("v", T0 - 300, now - 300), *self.after_a_change(now)]
        self.assertEqual(self.found(segments, now, writing={"v": T0 + 300}),
                         [("v", T0 - 300), ("v", T0)])
        self.assertEqual(self.found(segments, now, writing={"v": T0 + 300, "a": T0 + 300}),
                         [("v", T0 - 300), ("v", T0), ("a", T0)])

    def test_the_segment_that_the_recorder_has_open_is_not_closed_however_late_it_is(self):
        for now in (T0 + 301, T0 + 360, T0 + 86400):
            segments = [self.segment("v", T0 - 300, now - 300), *self.after_a_change(now)]
            closed = self.found(segments, now, writing={"v": T0})
            self.assertEqual([start for track, start in closed if track == "v"], [T0 - 300], now)

    def test_nor_is_it_where_no_later_one_is_there_and_it_has_not_grown_for_long(self):
        """The clock can have been set forward a moment ago, by an hour."""
        for now in (T0 + 60, T0 + 3600):
            segments = [self.segment(track, T0, T0) for track in "va"]
            self.assertEqual(self.found(segments, now, writing={"v": T0}), [("a", T0)], now)

    def test_a_segment_after_the_one_that_is_named_is_judged_by_the_next(self):
        """The recorder's word is behind there, as where its status can no longer be written."""
        for now, closed in ((T0 + 301, [("v", T0 - 600)]),
                            (T0 + 360, [("v", T0 - 600), ("v", T0)])):
            segments = [self.segment("v", start, now - 1)
                        for start in (T0 - 600, T0 - 300, T0, T0 + 300)]
            self.assertEqual(self.found(segments, now, writing={"v": T0 - 300}), closed, now)

    def test_after_the_clock_was_set_back(self):
        """The file that is open bears an earlier name than those before it. When the next of
        those began is a moment that has still to come, and tells nothing of how long ago it is."""
        now = T0 - 3000
        segments = [self.segment("v", start, written) for start, written in (
            (now - 10, now), (T0, T0 + 300), (T0 + 300, T0 + 450))]
        for named in ({}, {"v": now - 10}):
            self.assertEqual(self.found(segments, now, writing=named), [("v", T0), ("v", T0 + 300)])

    def test_a_name_that_is_still_to_come_says_nothing_of_the_others(self):
        """The clock was set back since. The newest one from after that has no later one by it, and
        the one before that has no other than the newest."""
        for named, closed in (({}, []), ({"v": T0}, []), ({"v": T0 + 300}, [("v", T0)]),
                              ({"v": T0 + 3000}, [])):
            for now in (T0 + 301, T0 + 359.9):
                with self.subTest(named=named, now=now):
                    segments = [self.segment("v", T0, now - 1), self.segment("v", T0 + 300, now),
                                self.segment("v", T0 + 3000, now - 1500)]
                    found = self.found(segments, now, writing=named)
                    self.assertEqual([one for one in found if one[1] < now], closed)
        for now, closed in ((T0 + 360, [("v", T0)]), (T0 + 419.9, [("v", T0), ("v", T0 + 300)])):
            for named in ({}, {"v": T0 + 3000}):
                with self.subTest(named=named, now=now):
                    found = self.found(segments, now, writing=named)
                    self.assertEqual([one for one in found if one[1] < now], closed)

    def test_a_file_of_such_a_name_is_closed_by_its_last_write(self):
        """A minute after that, or at once where that was by the clock from before as well. The one
        that the recorder names is open: its encoder has yet to end."""
        now = T0 + 301
        for written, closed in ((now - 1500, True), (now - 60, True), (now - 59.9, False),
                                (now, False), (now + 0.1, True), (now + 3500, True)):
            with self.subTest(written=written - now):
                segments = [self.segment("v", T0 + 3000, written)]
                whole = [("v", T0 + 3000)] if closed else []
                for named in ({}, {"v": T0 + 300}, {"a": T0 + 3000}):
                    self.assertEqual(self.found(segments, now, writing=named), whole, named)
                self.assertEqual(self.found(segments, now, writing={"v": T0 + 3000}), [])
                self.assertEqual(self.found(segments, now, quiet=0.0), [("v", T0 + 3000)])

    def test_nor_is_the_newest_closed_by_its_age_while_the_recorder_names_an_earlier_one(self):
        """It has begun since the recorder has said so. The clock can have been set since, too."""
        now = T0 + 3900
        segments = [self.segment("v", T0, T0 + 300), self.segment("v", T0 + 300, T0 + 301)]
        self.assertEqual(self.found(segments, now, writing={"v": T0}), [])
        self.assertEqual(self.found(segments, now, writing={"v": T0 + 300}), [("v", T0)])
        self.assertEqual(self.found(segments, now), [("v", T0), ("v", T0 + 300)])

    def test_a_caller_that_knows_that_nothing_is_written_waits_for_nothing(self):
        now = T0 + 300
        self.assertEqual(len(self.found(self.after_a_change(now), now, quiet=0.0)), 4)

    def test_they_come_in_the_order_in_which_they_were_given(self):
        now = T0 + 86400
        segments = [self.segment(track, start, T0) for track, start in (
            ("v", T0 + 300), ("a", T0), ("v", T0), ("a", T0 + 300), ("v", T0 + 600))]
        self.assertEqual(ring.closed(segments, now), segments)

    def test_the_newest_is_closed_once_it_stopped_growing(self):
        now = T0 + 400
        growing = self.segment("v", T0, now - 2)
        still = self.segment("a", T0, now - ring.QUIET)
        self.assertEqual(ring.closed([growing, still], now), [still])

    def test_tracks_are_judged_separately(self):
        now = T0 + 700
        segments = [self.segment("v", T0, now - 5), self.segment("a", T0 + 300, now - 5)]
        self.assertEqual(ring.closed(segments, now), [])

    def test_nothing_in_nothing_out(self):
        self.assertEqual(ring.closed([], 0), [])


class HoldsNothing(unittest.TestCase):
    """A segment whose writer got nothing to write is a header without a cluster."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "v-20260314T101500.mkv"

    def holding(self, data):
        self.path.write_bytes(data)
        return not ring.holds_nothing(self.path)

    def test_a_file_without_a_cluster_holds_nothing(self):
        self.assertFalse(self.holding(b""))
        self.assertFalse(self.holding(b"\x1a\x45\xdf\xa3" + bytes(582)))

    def test_a_file_with_a_cluster_holds_something_however_small(self):
        self.assertTrue(self.holding(b"\x1a\x45\xdf\xa3" + bytes(582) + ring.CLUSTER))
        self.assertTrue(self.holding(bytes(ring.HEADER_BYTES - 4) + ring.CLUSTER))

    def test_a_file_larger_than_any_header_is_not_read_to_find_out(self):
        self.assertTrue(self.holding(bytes(ring.HEADER_BYTES + 1)))
        with mock.patch("builtins.open", side_effect=AssertionError("the file was opened")):
            self.assertFalse(ring.holds_nothing(self.path))

    def test_a_file_that_cannot_be_read_is_not_said_to_hold_nothing(self):
        self.assertFalse(ring.holds_nothing(self.path))
        self.assertFalse(ring.holds_nothing(self.path.parent))


if __name__ == "__main__":
    unittest.main()
