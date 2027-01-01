"""The calendar in the bot: what it says of a week that was read, of one that was not, and of what
is left out, how a week is read at a press, and when a meeting is told."""

import threading
import unittest
from unittest import mock

from jobos import files
from jobos.server import run
from jobos.server.bot import bots, calendar, telegram
from jobos.server.calendar_read import Read
from tests.bot_case import ADMIN, KEEPER, NAMES, OWNER, READER, BotCase
from tests.calendar_case import (BLURRED, CLOSED, COUNT, PARTY, REVIEW, STAND_UP, WEEK, at, said,
                                 shifted)
from tests.clock_case import NOBODYS_ZONE

SEEN = "It showed 07:00 to 20:00. What stands at another hour is not known."
TODAY = ("Today, Monday, 28 December\n09:00 to 09:15  Stand-up\n\n"
         f"As it stood on the screen at 08:30.\n{SEEN}")
CAPTURE = "Capture the week on screen"
DAY = 86400


class Reader:
    """Stands in for `calendar_read.Reader`: `comes` gives what a capture has read."""

    def __init__(self):
        self.why, self.comes, self.asked = "", None, []

    def hindered(self, job):
        return self.why

    def capture(self, job):
        self.asked.append(job)
        return self.comes()


class Case(BotCase):
    """The Monday of `calendar_case.WEEK`, at 08:50 by the clock of the job, which is UTC."""

    def features(self):
        self.reader = Reader()
        return (calendar.Calendar(self.reader),)

    def setUp(self):
        super().setUp()
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.client, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        self.now = at("2026-12-28T08:50")

    def keeps(self, given=WEEK, picture="2026-12-28T08:30"):
        return self.store.calendar.keep("acme", self.client.id, at(picture), given)

    def opens(self, who=READER, *buttons):
        self.write(who, "/menu")
        for words in ("Calendar", *buttons):
            self.press(who, words)
        return self.last(who)


class Today(Case):
    def test_what_stands_there_since_when_and_for_which_hours(self):
        self.keeps()
        shown = self.opens()
        self.assertEqual(shown.text, TODAY)
        self.assertEqual(shown.rows, [["Week"], [CAPTURE], ["Menu"]])

    def test_the_meeting_that_goes_on_or_comes_next_is_bold(self):
        self.keeps(said(STAND_UP, {**REVIEW, "day": "2026-12-28"}))
        for moment, line in (("08:50", "09:00 to 09:15  Stand-up"),
                             ("09:14", "09:00 to 09:15  Stand-up"),
                             ("09:15", "14:00  Review of the count"),
                             ("14:59", "14:00  Review of the count"), ("15:00", None)):
            self.now = at(f"2026-12-28T{moment}")
            with self.subTest(moment=moment):
                self.assertEqual([words for _, words in self.opens().marks[1:]],
                                 [line] if line else [])

    def test_a_day_with_nothing_in_it_and_one_that_nobody_read(self):
        """The one has no meeting. Of the other nobody knows."""
        self.assertEqual(self.opens().text,
                         f"Today, Monday, 28 December\n\n{calendar.NOT_READ}")
        self.keeps(said(COUNT))
        self.assertEqual(self.opens().text, "Today, Monday, 28 December\nNothing.\n\n"
                                            f"As it stood on the screen at 08:30.\n{SEEN}")

    def test_one_that_could_not_be_read_says_why(self):
        self.keeps({"unreadable": "It shows a month."})
        self.assertEqual(self.opens().text, (
            "Today, Monday, 28 December\n\nIt could not be read from the picture of 08:30: It "
            f"shows a month.\n\n{calendar.HOW}"))

    def test_one_that_was_not_on_the_picture(self):
        self.keeps(said(COUNT, days=[f"2026-12-{day}" for day in range(29, 32)] + ["2027-01-01"]))
        self.assertEqual(self.opens().text,
                         "Today, Monday, 28 December\nThis day was not on the picture.")

    def test_a_picture_of_the_whole_day_says_nothing_of_hours(self):
        self.keeps(said(STAND_UP, **{"from": "00:00", "to": "24:00"}))
        self.assertTrue(self.opens().text.endswith("\n\nAs it stood on the screen at 08:30."))
        self.keeps(said(STAND_UP, **{"from": "06:30", "to": "24:00"}), "2026-12-28T08:40")
        self.assertIn("\nIt showed 06:30 to 24:00. ", self.opens().text)

    def test_a_later_picture_that_could_not_be_read(self):
        self.keeps()
        self.keeps({"unreadable": "It shows a month."}, "2026-12-28T08:45")
        self.assertEqual(self.opens().text,
                         f"{TODAY}\nThe picture of 08:45 could not be read: It shows a month.")

    def test_one_before_the_picture_that_has_the_day(self):
        """The Sunday was read with the next week, after the picture of which nothing came."""
        self.now = at("2027-01-03T08:50")
        self.keeps({"unreadable": "It shows a month."}, "2027-01-03T08:30")
        self.keeps(shifted(said({**STAND_UP, "day": "2026-12-28"}), 6), "2027-01-03T08:40")
        self.assertEqual(self.opens().text, "Today, Sunday, 3 January\n09:00 to 09:15  Stand-up\n\n"
                                            f"As it stood on the screen at 08:40.\n{SEEN}")

    def test_what_jobos_reminds_of_no_more(self):
        self.keeps(picture="2026-12-21T08:49")
        self.assertTrue(self.opens().text.endswith(f"\n{calendar.OLD}"))
        self.keeps(picture="2026-12-21T08:50")
        self.assertTrue(self.opens().text.endswith(SEEN))
        self.store.job_settings.change("acme", {"zone": NOBODYS_ZONE}, "command")
        self.now = at("2026-12-28T13:00")       # after midnight there too
        self.assertTrue(self.opens().text.endswith(f"\n{calendar.NOT_SURE}"))

    def test_the_day_is_that_of_the_job(self):
        """There it is still the evening before."""
        self.store.job_settings.change("acme", {"zone": NOBODYS_ZONE}, "command")
        self.assertTrue(self.opens().text.startswith("Today, Sunday, 27 December\n"))

    def test_a_long_title_is_cut(self):
        self.keeps(said({**STAND_UP, "title": "a" * calendar.TITLE},
                        {**STAND_UP, "title": "b" * (calendar.TITLE + 1)}))
        text = self.opens().text
        self.assertIn("a" * calendar.TITLE + "\n", text)
        self.assertIn("b" * calendar.TITLE + " ...\n", text)

    def test_nobody_who_only_looks_after_the_computer(self):
        self.write(KEEPER, "/menu")
        self.assertNotIn("Calendar", self.last(KEEPER).buttons)
        for data in ("", "week", "read", "itself"):
            self.assertEqual(self.press_data(KEEPER, f"cal:{data}"), bots.NOT_YOURS)
        self.assertEqual(self.reader.asked, [])


class AWeek(Case):
    def test_every_kind_of_entry(self):
        self.keeps()
        shown = self.opens(READER, "Week")
        self.assertEqual(shown.text, (
            "The week from 28 December\n\nMon 28, today\n09:00 to 09:15  Stand-up\n\nTue 29\n"
            "10:30 to 12:00  Stock count, north\n\nWed 30\n14:00  Review of the count\n\nThu 31\n"
            "19:00 to 01:30 the day after  New Year at the lake\n\nFri 1\n"
            "The whole day: Office closed\n\nSat 2\nLeft out: a block whose title is too small to "
            f"read\n\nSun 3\nNothing.\n\nAs it stood on the screen at 08:30.\n{SEEN}"))
        self.assertEqual(shown.rows, [["The week before", "The week after"], ["Today"], [CAPTURE],
                                      ["Menu"]])
        self.assertEqual([words for _, words in shown.marks], [
            "The week from 28 December", "Mon 28, today", "09:00 to 09:15  Stand-up", "Tue 29",
            "Wed 30", "Thu 31", "Fri 1", "Sat 2", "Sun 3"])

    def test_an_end_at_midnight(self):
        self.keeps(said({**PARTY, "end": "24:00", "end_day": None}))
        self.assertIn("\n19:00 to 24:00  New Year at the lake\n", self.opens(READER, "Week").text)

    def test_what_was_left_out_of_no_day(self):
        self.keeps(said(COUNT, left_out=["a banner over the week"]))
        self.assertIn("\n\nSun 3\nNothing.\n\nLeft out: a banner over the week\n\nAs it stood",
                      self.opens(READER, "Week").text)

    def test_a_day_that_was_not_on_the_picture(self):
        self.keeps(said(COUNT, days=[f"2026-12-{day}" for day in range(28, 32)]))
        text = self.opens(READER, "Week").text
        self.assertIn("\n\nThu 31\nNothing.\n\nFri 1\nThis day was not on the picture.\n\nSat 2\n",
                      text)
        self.assertIn("\n\nMon 28 to Thu 31: as it stood on the screen at 08:30.\n", text)

    def test_one_that_nobody_read_and_the_ones_beside_it(self):
        self.keeps()
        self.assertEqual(self.opens(READER, "Week", "The week after").text,
                         f"The week from 4 January 2027\n\n{calendar.NOT_READ}")
        self.press(READER, "The week before")
        self.assertIn("Stand-up", self.last(READER).text)
        self.press(READER, "The week before")
        self.assertTrue(self.last(READER).text.startswith("The week from 21 December\n"))

    def test_a_sunday_that_only_the_next_week_has(self):
        """Many calendars begin a week with it."""
        self.keeps(shifted(said(STAND_UP, {**COUNT, "day": "2026-12-28"}), 6))
        text = self.opens(READER, "Week").text
        self.assertEqual(text, (
            "The week from 28 December\n\nSun 3\n09:00 to 09:15  Stand-up\n10:30 to 12:00  Stock "
            f"count, north\n\n{calendar.NOT_READ}\n\nSun 3: as it stood on the screen at 08:30.\n"
            f"{SEEN}"))
        self.keeps(said(STAND_UP, days=WEEK["days"][:6], **{"from": "08:00"}), "2026-12-28T08:40")
        self.assertTrue(self.opens(READER, "Week").text.endswith(
            "\n\nMon 28 to Sat 2: as it stood on the screen at 08:40.\nIt showed 08:00 to 20:00. "
            "What stands at another hour is not known.\n\nSun 3: as it stood on the screen at "
            f"08:30.\n{SEEN}"))

    def test_two_days_that_only_the_next_week_has(self):
        self.keeps(shifted(said(STAND_UP), 5))
        self.assertIn("\n\nSat 2 and Sun 3: as it stood on the screen at 08:30.\n",
                      self.opens(READER, "Week").text)

    def test_what_is_said_of_the_newest_of_two_pictures(self):
        """The Sunday was read long ago, and the days before it just now."""
        self.keeps(shifted(said(STAND_UP), 6), "2026-12-20T08:30")
        self.keeps(said(STAND_UP, days=WEEK["days"][:6]), "2026-12-28T08:40")
        text = self.opens(READER, "Week").text
        self.assertIn("Sun 3: as it stood on the screen at ", text)
        self.assertNotIn(calendar.OLD, text)

    def test_a_reading_that_a_later_one_covers(self):
        """The four days of the first are all on the second, whose week is the next one."""
        self.keeps(said(COUNT, days=[f"2026-12-{day}" for day in range(28, 32)]))
        self.keeps(shifted(said(STAND_UP), 1), "2026-12-28T08:40")
        self.keeps(shifted(said(STAND_UP, days=WEEK["days"][:4]), 1), "2026-12-28T08:35")
        self.assertIn("at 08:40.", self.opens(READER, "Week").text)

    def test_on_a_weekend_the_coming_one_once_it_was_read(self):
        self.keeps()
        self.now = at("2027-01-02T10:00")
        self.assertTrue(self.opens(READER, "Week").text.startswith("The week from 28 December"))
        self.keeps(shifted(WEEK, 7), "2027-01-02T09:00")
        self.assertTrue(self.opens(READER, "Week").text.startswith("The week from 4 January\n"))

    def test_a_day_in_a_button_that_is_none_is_this_week(self):
        for day in ("", "x", "2026-13-01", "0001-01-01x"):
            self.press_data(READER, f"cal:week:{day}", 1)
            self.assertTrue(self.last(READER).text.startswith("The week from 28 December\n"))


class Captured(Case):
    def setUp(self):
        super().setUp()
        self.reader.comes = lambda: Read(self.keeps())

    def test_the_week_takes_the_place_of_the_message_that_says_that_it_is_read(self):
        seen = []

        def comes():
            seen.append(self.last(READER))
            return Read(self.keeps())
        self.reader.comes = comes
        first = self.opens()
        self.press(READER, CAPTURE)
        self.assertEqual((seen[0].text, seen[0].rows, seen[0].number),
                         (calendar.READS, [["Menu"]], first.number))
        shown = self.last(READER)
        self.assertEqual(shown.number, first.number)
        self.assertTrue(shown.text.startswith("The week from 28 December\n\nMon 28, today\n09:00"))
        self.assertEqual(self.reader.asked, ["acme"])

    def test_the_week_that_was_read_is_shown_and_not_this_one(self):
        self.reader.comes = lambda: Read(self.keeps(shifted(WEEK, 7)))
        self.opens()
        self.press(READER, CAPTURE)
        self.assertTrue(self.last(READER).text.startswith("The week from 4 January 2027\n"))

    def test_a_picture_that_gives_no_week_says_why(self):
        self.reader.comes = lambda: Read(None, "The picture of 08:30 gave no week: It is dark.")
        self.opens()
        self.press(READER, CAPTURE)
        self.assertEqual((self.last(READER).text, self.last(READER).rows), (
            "The picture of 08:30 gave no week: It is dark.", [[CAPTURE], ["Today", "Menu"]]))

    def test_where_nobody_can_be_asked_that_is_said_at_once(self):
        self.reader.why = "No agent has this job yet."
        self.opens()
        self.press(READER, CAPTURE)
        self.assertEqual((self.last(READER).text, self.last(READER).rows),
                         ("No agent has this job yet.", [["Today", "Menu"]]))
        self.assertEqual(self.reader.asked, [])

    def test_whoever_is_off_the_bot_by_then_has_nothing_read(self):
        self.held = True
        self.opens()
        self.press(READER, CAPTURE)
        self.store.people.give("acme", "owner", READER, None)
        self.held = False
        self.work()
        self.assertEqual(self.reader.asked, [])

    def captures(self, who):
        self.opens(who)
        self.press(who, CAPTURE)
        return self.last(who)

    def test_the_first_time_it_offers_to_do_that_by_itself(self):
        shown = self.captures(ADMIN)
        self.assertTrue(shown.text.endswith(f"\n\n{calendar.BY_ITSELF}"))
        self.assertEqual(shown.rows[1], ["Read it by itself"])
        self.assertEqual(self.press(ADMIN, "Read it by itself"), calendar.IS_ON)
        self.assertIs(self.store.job_settings.all("acme")["read_calendar"], True)
        self.assertEqual([line["way"] for line in self.store.changes.listed("acme")
                          if "calendar" in line["name"]], ["bot"])

    def test_only_to_whoever_may_turn_it_on(self):
        self.assertNotIn(calendar.BY_ITSELF, self.captures(READER).text)
        for data in ("itself", "itself:", "itself:x"):      # as a changed client can send it
            self.assertEqual(self.press_data(READER, f"cal:{data}"), bots.NOT_YOURS)
        self.assertIs(self.store.job_settings.all("acme")["read_calendar"], False)

    def test_not_again_and_not_where_it_is_on(self):
        self.captures(OWNER)
        self.assertNotIn(calendar.BY_ITSELF, self.captures(OWNER).text)
        self.store.job_settings.change("acme", {"read_calendar": True}, "page")
        with self.store.transaction() as db:
            db.execute("DELETE FROM calendar_weeks")
        self.assertNotIn(calendar.BY_ITSELF, self.captures(OWNER).text)


class AboutToBegin(Case):
    def looks(self, moment: str | float) -> None:
        self.now = at(moment) if isinstance(moment, str) else moment
        self.bots.have_looked()
        self.deliver()

    def told(self, who=READER) -> list[str]:
        return self.texts(who)

    def test_ten_minutes_before_one_minute_before_and_when_it_begins_each_once(self):
        self.keeps()
        begins = at("2026-12-28T09:00")
        came = []
        for second in range(-900, 300, 15):
            before = len(self.told())
            self.looks(begins + second)
            came += [second] * (len(self.told()) - before)
        self.assertEqual(came, [-600, -60, 0])
        self.assertEqual(self.told(), [f"{words}:\n09:00 to 09:15  Stand-up" for words in (
            "In ten minutes", "In one minute", "Now")])
        shown = self.last(READER)
        self.assertEqual((shown.marks, shown.rows, shown.quiet),
                         ([("bold", "Now:")], [["Today", "Menu"]], False))
        self.assertEqual(self.told(OWNER), self.told())
        self.assertEqual(self.told(KEEPER), [])

    def test_none_comes_late(self):
        """Neither where the server was away at that moment, nor where the network was."""
        self.keeps()
        begins = at("2026-12-28T09:00")
        for before, lasts, _ in calendar.STAGES:
            self.looks(begins - before + lasts)
        self.assertEqual(self.told(), [])
        self.assertEqual(self.store._all("SELECT * FROM bot_messages"), [])
        for before, lasts, _ in calendar.STAGES:
            self.there.stop()
            self.looks(begins - before)
            self.there.start()
            self.now = begins - before + lasts
            self.deliver()
        self.assertEqual(self.told(), [])

    def test_each_can_be_told_for_longer_than_from_one_look_to_the_next(self):
        self.assertGreaterEqual(min(lasts for _, lasts, _ in calendar.STAGES), 2 * bots.LOOKS)

    def test_none_is_told_once_its_words_are_not_true_any_more(self):
        """A server that comes back says how it is then, and not what it had missed."""
        self.keeps()
        begins = at("2026-12-28T09:00")
        for second, says in ((-601, []), (-541, ["In ten minutes"]), (-540, []), (-61, []),
                             (-31, ["In one minute"]), (-30, []), (-1, []), (59, ["Now"]),
                             (60, [])):
            with self.store.transaction() as db:
                db.execute("DELETE FROM bot_messages")
            before = len(self.told())
            self.looks(begins + second)
            with self.subTest(second=second):
                self.assertEqual([one.partition(":")[0] for one in self.told()[before:]], says)

    def test_what_begins_together_is_one_message(self):
        self.keeps(said(STAND_UP, {**COUNT, "day": "2026-12-28", "begin": "09:00"},
                        {**REVIEW, "day": "2026-12-28", "begin": "09:05"}))
        self.looks("2026-12-28T08:50")
        self.assertEqual(self.told(), ["In ten minutes:\n09:00 to 09:15  Stand-up\n09:00 to 12:00  "
                                       "Stock count, north"])
        self.looks("2026-12-28T08:55")
        self.assertEqual(self.told()[1:], ["In ten minutes:\n09:05  Review of the count"])

    def test_a_meeting_that_was_moved_is_told_at_its_new_time_alone(self):
        self.keeps()
        self.looks("2026-12-28T08:50")
        self.keeps(said({**STAND_UP, "begin": "09:10", "end": "09:25"}), "2026-12-28T08:52")
        for moment in ("08:59", "09:00", "09:09"):
            self.looks(f"2026-12-28T{moment}")
        self.assertEqual(self.told(), ["In ten minutes:\n09:00 to 09:15  Stand-up",
                                       "In ten minutes:\n09:10 to 09:25  Stand-up",
                                       "In one minute:\n09:10 to 09:25  Stand-up"])

    def test_one_that_begins_tomorrow_at_midnight(self):
        self.keeps(said({**STAND_UP, "day": "2026-12-29", "begin": "00:05", "end": "00:20"},
                        **{"from": "00:00"}))
        self.looks("2026-12-28T23:55")
        self.assertEqual(self.told(), ["In ten minutes:\n00:05 to 00:20  Stand-up"])

    def test_what_is_not_sure_is_not_told(self):
        """From a picture that is older than a week, by another time zone, of a whole day, and what
        could not be read."""
        self.keeps(said({**CLOSED, "day": "2026-12-28"}, left_out=[{**BLURRED,
                                                                   "day": "2026-12-28"}]))
        self.looks("2026-12-28T08:50")
        self.looks("2026-12-28T00:00")
        self.keeps(picture="2026-12-28T08:40")
        self.store.job_settings.change("acme", {"zone": None}, "command")
        self.looks("2026-12-28T08:50")
        self.assertEqual(self.told(), [])
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.keeps(shifted(WEEK, 7), "2026-12-28T08:49")
        self.looks("2027-01-04T08:50")
        self.assertEqual(self.told(), [])
        self.keeps(shifted(WEEK, 7), "2026-12-28T08:51")
        self.looks("2027-01-04T08:50")
        self.assertEqual(self.told(), ["In ten minutes:\n09:00 to 09:15  Stand-up"])

    def test_what_was_deleted_since_is_not_told(self):
        self.keeps()
        with self.store.transaction() as db:
            self.store.calendar.take_out(db, self.client.id, at("2026-12-28T08:00"), self.now)
        self.looks("2026-12-28T08:50")
        self.assertEqual(self.told(), [])

    def test_the_switch(self):
        self.write(OWNER, "/menu")
        self.press(OWNER, "Settings")
        self.assertIn("A meeting is about to begin", " ".join(self.last(OWNER).buttons))
        self.store.outbox.turn("acme", "soon", False)
        self.keeps()
        self.looks("2026-12-28T08:50")
        self.store.outbox.turn("acme", "soon", True)
        self.looks("2026-12-28T08:50")
        self.assertEqual(self.told(), [])


class TheServer(Case):
    def test_its_bots_have_the_calendar(self):
        files.write_json(self.dirs.config / "server.json",
                         {"listen": "127.0.0.1:0", "min_free_gb": 0})
        self.keeps()
        stop, ready = threading.Event(), threading.Event()
        with mock.patch.object(telegram, "ADDRESS", self.there.address):
            server = threading.Thread(target=run.serve, args=(self.dirs, None, stop, ready))
            server.start()
            self.addCleanup(server.join, 60)
            self.addCleanup(stop.set)
            self.assertTrue(ready.wait(60))
            self.there.writes(READER, "/menu", *NAMES[READER])
            self.there.waits_for(1, "sendMessage")
            stop.set()
            server.join(60)
        self.assertIn("Calendar", self.last(READER).buttons)


if __name__ == "__main__":
    unittest.main()
