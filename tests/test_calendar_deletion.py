"""Every way by which what was read of a calendar goes away (`jobos.server.calendar_weeks`): with
the time in which the picture was taken, and with the days for which the words on the screens are
kept."""

import unittest

from jobos import ring
from jobos.server import front_delete, text_pass
from tests.calendar_case import COUNT, MONDAY, STAND_UP, WEEK, Case, at, said, shifted
from tests.care_records_case import P, content

DAY = 24 * 3600
START = at("2026-12-28T10:00")
"""The beginning of the recording in which the picture was taken."""

PICTURE = START + 100
FAILED = {"unreadable": "It is too small."}


class Deleted(Case):
    def setUp(self):
        super().setUp()
        self.deliver(self.client, START, START + P - 1)

    def there(self) -> list[str]:
        """The weeks of which something is kept, and what."""
        return [f"{table} {week}" for table in ("weeks", "failures") for week, in self.store._all(
            f"SELECT week FROM calendar_{table} ORDER BY week")]

    def test_what_was_read_goes_with_the_recording_of_its_picture(self):
        """Also where the stretch does not hold the moment of the picture itself."""
        self.keeps(picture=PICTURE)
        self.keeps({**FAILED, "days": shifted(WEEK, 7)["days"]}, picture=PICTURE)
        self.assertEqual(self.there(), ["weeks 2026-12-28", "failures 2027-01-04"])
        self.assertEqual(self.plan(START + 10, START + 20)["plan"]["calendars"], ["2026-12-28"])
        self.assertEqual(len(self.there()), 2)
        self.delete(START + 10, START + 20)
        self.assertEqual(self.there(), [])

    def test_a_recorded_computer_takes_out_what_was_read_off_its_screen(self):
        other = self.paired("tower")
        self.keeps(picture=PICTURE)
        self.keeps(shifted(WEEK, 7), picture=PICTURE, client=other)
        self.asks(self.client, START + 10, START + 20)
        self.assertEqual(self.there(), ["weeks 2027-01-04"])

    def test_what_was_read_from_another_time_stays(self):
        self.keeps(picture=START + P + 100)
        self.deliver(self.client, START + P, START + 2 * P - 1)
        self.assertEqual(self.plan(START + 10, START + 20)["plan"]["calendars"], [])
        self.delete(START + 10, START + 20)
        self.assertEqual(self.there(), ["weeks 2026-12-28"])

    def test_it_goes_where_the_recording_has_not_come_yet(self):
        """The picture of this moment is there before the server has its recording."""
        self.keeps(picture=self.now - 5)
        self.delete(self.now - 30, self.now)
        self.assertEqual(self.there(), [])

    def test_with_a_recording_that_is_turned_away_goes_what_was_read_then(self):
        """The picture lies in a recording that stays, and in the time of one that does not."""
        start = START + 2 * P
        self.deliver(self.client, start + 30, start + P - 1)
        self.keeps(picture=start + 100)
        self.delete(start + 10, start + 20)
        self.assertEqual(self.there(), ["weeks 2026-12-28"])
        sound = ring.segment_name(ring.AUDIO, start)
        self.assertEqual(self.request(self.client, sound, content(sound), start + P - 1)[0], 200)
        self.assertEqual(self.there(), [])

    def test_a_picture_of_a_deleted_time_is_not_read_any_more(self):
        """An agent looks at it for a minute, and the person deletes that time meanwhile."""
        self.delete(START + 10, START + 20)
        for given in (WEEK, FAILED):
            refused = self.refused("was deleted, so nothing of it is kept", given, picture=PICTURE)
            self.assertEqual((refused.status, refused.code), (409, "deleted"))
        self.assertEqual(self.there(), [])
        self.keeps(picture=START + P + 100)
        self.assertEqual(self.there(), ["weeks 2026-12-28"])

    def test_no_word_of_it_can_be_read_in_the_files_of_the_records(self):
        self.keeps(said(COUNT), picture=PICTURE)
        self.keeps({**FAILED, "days": shifted(WEEK, 7)["days"]}, picture=PICTURE)
        self.delete(START + 10, START + 20)
        written = b"".join(path.read_bytes() for path in self.data.glob("server.db*"))
        for word in (COUNT["title"], FAILED["unreadable"]):
            self.assertNotIn(word.encode(), written)

    def test_of_several_stretches_each_week_is_named_once(self):
        self.keeps(picture=PICTURE)
        plan = self.plan(START + 10, START + 20)
        self.assertEqual(front_delete._as_one([plan, plan])["plan"]["calendars"], ["2026-12-28"])


class TheDays(Case):
    """`screen_text.keep_days`: the title of a meeting is a word that stood on the screen."""

    def passes(self, **settings) -> None:
        reader = text_pass.Pass(self.store, self.archive, self.state,
                                {"screen_text": {"engine": "off", **settings}})
        self.addCleanup(reader.end)
        reader.look()

    def states(self) -> list[str]:
        return [self.week(day)["state"] for day in (MONDAY, "2027-01-04", "2027-01-11")]

    def test_what_is_past_them_goes(self):
        self.keeps(said(STAND_UP), picture=PICTURE)
        self.keeps(shifted(WEEK, 7), picture=PICTURE + 1)
        self.keeps({**FAILED, "days": shifted(WEEK, 14)["days"]}, picture=PICTURE)
        self.now = PICTURE + 30 * DAY
        self.passes(keep_days=30)
        self.assertEqual(self.states(), ["read", "read", "failed"])
        self.now += 0.5
        self.passes(keep_days=30)
        self.assertEqual(self.states(), ["unread", "read", "unread"])

    def test_without_them_nothing_goes(self):
        self.keeps(picture=PICTURE)
        self.now = PICTURE + 9999 * DAY
        for settings in ({}, {"keep_days": 0}):
            self.passes(**settings)
            self.assertEqual(self.store.calendar.expire(0), 0)
            self.assertEqual(self.states()[0], "read")


if __name__ == "__main__":
    unittest.main()
