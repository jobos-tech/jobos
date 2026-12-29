"""That the invented Tuesday of `tests/work_case.py` is in the records as that module says: other
tests take its times, its words and its meeting for granted."""

import unittest
from collections import Counter

from jobos.server import digest, transcribe
from jobos.server.store import Store
from tests import work_case
from tests.work_case import DESK, MEETING, RACK, at, shown


class Tuesday(work_case.Case):
    def test_the_screen_was_recorded_but_for_two_breaks(self):
        [computer] = self.asked()["computers"]
        self.assertEqual((computer["client"], computer["name"]), (DESK, "desk"))
        self.assertEqual([[shown(begins), shown(ends)] for begins, ends in computer["recorded"]],
                         [["09:01", "09:48"], ["09:55", "11:40"], ["12:24", "16:30"]])
        self.assertEqual((computer["deleted"], computer["unread"], computer["failed"]),
                         ([], [], []))

    def test_a_recording_ends_where_the_next_one_begins(self):
        for track in "va":
            rows = self.store.segments("acme", track=track)
            for one, other in zip(rows, rows[1:]):
                if other["start"] % work_case.P == 0:
                    self.assertEqual(one["ended"] + 1, other["start"])

    def test_nothing_but_the_clock_changes_from_the_break_on(self):
        def letters(picture):
            return ["".join(filter(str.isalpha, line["text"])).replace(wrong, right)
                    for line in picture["lines"]]

        time, right, wrong = work_case.MISREAD
        [computer] = self.asked()["computers"]
        standing = [picture for picture in computer["pictures"]
                    if at("13:54") <= picture["from"] < at("14:10:10")]
        self.assertEqual([shown(picture["from"]) for picture in standing],
                         ["13:55", "14:00", "14:05", "14:10"])
        self.assertEqual({tuple(letters(picture)) for picture in standing},
                         {tuple(letters(standing[0]))})
        self.assertEqual([shown(picture["from"]) for picture in standing
                          if any(wrong in line["text"] for line in picture["lines"])], [time])

    def test_somebody_does_something_in_all_the_rest_of_the_day(self):
        [computer] = self.asked()["computers"]
        changes = [picture["from"] for picture in computer["pictures"]
                   if picture["from"] % work_case.P]
        apart = [later - earlier for earlier, later in zip(changes, changes[1:])
                 if not at("13:53") <= earlier < at("14:10")
                 and not at("11:39") <= earlier < at("12:25")]
        self.assertLess(max(apart), 480)

    def test_the_meeting_is_listed_with_five_minutes_more_on_both_sides(self):
        [meeting] = self.store.meetings("acme")
        self.assertEqual((meeting["id"], meeting["client"], meeting["state"]),
                         (MEETING, DESK, "ready"))
        self.assertEqual((shown(meeting["start"]), shown(meeting["end"])), ("10:20", "11:05"))
        turns = transcribe.published(self.store, self.data, meeting)["turns"]
        self.assertEqual((len(turns), shown(turns[0]["start"]), shown(turns[-1]["end"])),
                         (len(work_case.SAID), "10:25", "10:59"))
        [note] = self.store.notes.listed("acme", kind="meeting")[0]
        self.assertEqual((note["title"], note["meeting"]), ("Weekly planning", MEETING))

    def test_each_head_is_the_title_that_stood_there_the_longest(self):
        [computer] = self.asked()["computers"]
        pictures = computer["pictures"]
        desktop = digest._desktop(digest._scenes(pictures))
        for stretch, head in zip(work_case.cut()["stretches"], work_case.heads()):
            stood: Counter = Counter()
            for picture in pictures:
                title = digest._title(digest._rows(picture["lines"], desktop))
                for _, begins, ends in stretch["times"]:
                    stood[title] += max(0, min(ends, picture["to"]) - max(begins, picture["from"]))
            with self.subTest(stretch=shown(stretch["from"])):
                self.assertEqual(stood.most_common(1)[0][0], head or "Weekly planning - Call")

    def test_the_counted_time_is_that_of_the_pieces_and_of_the_private_mail(self):
        counted = work_case.times("09:02", "16:30")
        named = [part for *_, times in work_case.PIECES for span in times
                 for part in work_case.times(*span.split())]
        self.assertEqual(sum(until - since for _, since, until in counted), 379 * 60)
        self.assertEqual(sum(until - since for _, since, until in named), 370 * 60)
        self.assertEqual(sum(one["minutes"] for one in work_case.cut()["stretches"]), 379)

    def test_a_deletion_takes_whole_recordings_and_no_neighbor_of_them(self):
        self.delete(at("09:10"), at("09:20"))
        [computer] = self.asked()["computers"]
        self.assertEqual(computer["deleted"], [[at("09:10"), at("09:20") - 1]])

    def test_it_is_evening_by_the_clock_of_the_job(self):
        self.assertEqual(self.by.written(self.now, "%H:%M"), "18:30")
        self.assertEqual(self.by.said(), "Times are acme's clock, Region/City.")
        self.assertEqual(self.by.day(work_case.DAY), (at("00:00"), at("24:00")))

    def test_a_test_changes_its_own_records_alone(self):
        self.store.add_job("globex")
        other = Store(work_case.records(self.root / "other.db"))
        self.addCleanup(other.close)
        self.assertEqual([job["slug"] for job in other.jobs()], ["acme"])


class TwoComputers(work_case.Case):
    SECOND = True

    def test_more_happens_on_the_second_one_in_a_quarter_of_an_hour_alone(self):
        desk, rack = sorted(self.asked()["computers"], key=lambda one: one["name"])
        self.assertEqual((desk["client"], rack["client"]), (DESK, RACK))
        self.assertEqual([[shown(begins), shown(ends)] for begins, ends in rack["recorded"]],
                         [["15:04", "16:30"]])

        def taken(computer):
            return Counter(shown(picture["from"] // work_case.P * work_case.P)
                           for picture in computer["pictures"])

        one, other = taken(desk), taken(rack)
        self.assertEqual([period for period in other if other[period] >= one[period]],
                         ["15:20", "15:25", "15:30"])

    def test_the_part_of_the_second_one_is_told_apart(self):
        self.assertEqual([[client, shown(since), shown(until)] for client, since, until
                          in work_case.times("15:05", "15:48", second=True)],
                         [[DESK, "15:05", "15:20"], [RACK, "15:20", "15:35"],
                          [DESK, "15:35", "15:48"]])


if __name__ == "__main__":
    unittest.main()
