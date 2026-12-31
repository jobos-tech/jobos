"""Which picture of a calendar the job's agent is given, and what the person is told of what came of
it (`jobos.server.calendar_read`)."""

import contextlib
import json
import os
import re
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import mock

from jobos import paths, ring
from jobos.client import front_log
from jobos.server import asking, calendar_read, live, timeline
from jobos.server.calendar_read import Picture, Read, is_calendar
from tests import calendar_case
from tests.calendar_case import COUNT, STAND_UP, WEEK, at, said
from tests.clock_case import CASES, NOBODYS_ZONE, signed
from tests.front_case import MAIL, NOTES, OUT, Log
from tests.test_clock import zone_file, zones

ADDRESS = "/v1/owner/jobs/acme/calendar"
CALENDAR = ("firefox", "Firefox", "Calendar - Ada Example - Outlook")
DONE = asking.Answer(asking.ANSWERED, "done", "")
MOMENT = re.compile(r"Its `moment` is (\S+)\. ")


class Agent:
    """Stands in for `asking.Asking`: `does` is what the agent makes of the question."""

    def __init__(self):
        self.asked, self.left, self.why = [], [], None
        self.does = lambda moment: DONE

    def hindered(self, job):
        return self.why

    def leave(self, job, chat):
        self.left.append((job, chat))

    def ask(self, job, chat, text, picture=None):
        self.asked.append((job, chat, text, picture))
        return self.does(MOMENT.search(text)[1])


class Computers:
    """Stands in for `live.Listener`: which pairing is the server's own computer, and where its
    recorder writes."""

    def __init__(self, where):
        self.where, self.client = where, None

    def own(self, job):
        return self.client if job == "acme" else None

    def ring(self):
        return self.where


class Case(Log, calendar_case.Case):
    began = at("2026-12-28T08:00")

    def setUp(self):
        super().setUp()
        self.dirs = paths._under(self.tmp / "jobos")
        paths.prepare(self.dirs)
        self.agent, self.here = Agent(), Computers(self.tmp / "ring")
        self.here.where.mkdir()
        self.service.asking = self.agent
        self.reader = self.service.calendar = calendar_read.Reader(self.service, self.here,
                                                                   self.dirs)
        self.listening()
        # A picture is a text here: of which file it is, and of which second in it.
        for name, stand_in in (("cut_frame", self.cut), ("newest_picture", self.newest)):
            patch = mock.patch.object(timeline, name, stand_in)
            patch.start()
            self.addCleanup(patch.stop)
        self.upto = {}                  # to which second a film has pictures, by its name
        self.slept, self.grows = [], None       # the waits, and the film that gets longer in them
        patch = mock.patch.object(calendar_read, "time", SimpleNamespace(sleep=self.sleeps))
        patch.start()
        self.addCleanup(patch.stop)

    def sleeps(self, seconds):
        """Stands in for the wait for a picture. The clock stands still in it, as if it were put
        back."""
        self.slept.append(seconds)
        if self.grows:
            self.upto[self.grows] += seconds

    def cut(self, path, offset, width, ffmpeg):
        self.assertIsNone(width)
        is_there = path.exists() and offset <= self.upto.get(path.name, 300)
        return f"{path.name} {offset}".encode() if is_there else b""

    def newest(self, path, ffmpeg):
        return self.upto.get(path.name, 300) if path.exists() else None

    def says(self, given: dict = WEEK, moment=None):
        """Have the agent call its tool with this, for the moment in the question."""
        def does(asked):
            by = datetime.fromisoformat(moment or asked).replace(tzinfo=timezone.utc)
            self.answers = self.ask("POST", ADDRESS, "the owner's token",
                                    {**given, "moment": int(by.timestamp())})
            return DONE
        self.agent.does = does

    def given(self) -> list[tuple]:
        """The pictures that the agent was given: the moment that the question names, and the
        picture."""
        return [(MOMENT.search(text)[1].removeprefix("2026-12-28T"), picture.decode())
                for _, _, text, picture in self.agent.asked]

    def film(self, start: float, ended: float | None = 299, client=None) -> str:
        """A film that has arrived, by seconds after `began`."""
        return self.deliver(client or self.client, self.began + start,
                            ended and self.began + start + ended)

    def records(self, start: float, upto: float) -> str:
        """The film that this computer records just now, up to a second of it."""
        name = ring.segment_name(ring.VIDEO, self.began + start)
        (self.here.where / name).write_bytes(b"film")
        self.upto[name] = upto
        return name

    def writes(self, start: float, last: float, *rows):
        """The file of the log that this computer writes just now, last written at `last`."""
        where = self.dirs.state / "front"
        where.mkdir(exist_ok=True)
        path = where / front_log.file_name(self.began + start)
        path.write_text("".join(json.dumps(
            {"at": self.began + moment, "left_out": True} if window == OUT else
            {"at": self.began + moment, **dict(zip(("app", "name", "title"), window))}) + "\n"
            for moment, window in rows))
        os.utime(path, (self.began + last, self.began + last))


class WhichPicture(Case):
    def test_the_end_of_the_newest_time_in_which_a_calendar_was_in_front(self):
        self.noted((0, CALENDAR), (100, MAIL), (3700, CALENDAR), (3800, NOTES), end=4000)
        self.film(0)
        name = self.film(3600)
        self.says()
        self.assertEqual(self.reader.capture("acme"), Read(self.week()))
        self.assertEqual(self.given(), [("09:03:18", f"{name} 198")])
        self.assertEqual(self.week()["picture"], self.began + 3798)

    def test_a_short_time_gives_its_first_second(self):
        self.noted((10, CALENDAR), (11.5, MAIL), end=300)
        name = self.film(0)
        self.reader.capture("acme")
        self.assertEqual(self.given(), [("08:00:10", f"{name} 10")])

    def test_one_of_another_day_is_none(self):
        self.began -= 86400
        self.noted((0, CALENDAR), end=300)
        self.film(0)
        self.assertEqual(self.reader.capture("acme"), Read(None, calendar_read.NOT_HERE))
        self.assertEqual(self.agent.asked, [])

    def test_the_day_is_that_of_the_job(self):
        """It ends at noon by UTC there, and what was in front in the morning is of the day
        before then."""
        self.store.job_settings.change("acme", {"zone": NOBODYS_ZONE}, "command")
        self.noted((0, CALENDAR), (60, MAIL), end=300)
        self.film(0)
        self.now = at("2026-12-28T11:59")
        self.reader.capture("acme")
        self.now = at("2026-12-28T12:00")
        self.assertEqual(self.reader.capture("acme"), Read(None, calendar_read.NOT_HERE))
        self.assertEqual([moment for moment, _ in self.given()], ["2026-12-27T20:00:58"])

    def test_where_its_video_is_gone_the_one_before(self):
        self.noted((0, CALENDAR), (100, MAIL), (3700, CALENDAR), (3800, NOTES), end=4000)
        first, last = self.film(0), self.film(3600)
        self.store.mark_pruned(self.store.segment(self.client.id, last))
        self.reader.capture("acme")
        self.assertEqual(self.given(), [("08:01:38", f"{first} 98")])

    def test_not_every_time_of_a_long_day_is_tried(self):
        self.film(0)
        self.noted(*((number * 20, (CALENDAR, MAIL)[number % 2]) for number in range(15)), end=300)
        with mock.patch.object(self.reader, "_cut", return_value=b"") as cut:
            self.assertEqual(self.reader.capture("acme").sentence, calendar_read.NOT_HERE)
        self.assertEqual(len({call.args[2] // 40 for call in cut.call_args_list}),
                         calendar_read.TRIES)

    def test_another_job_s_is_none(self):
        self.store.add_job("globex")
        other = self.paired("tower", job="globex")
        self.noted((0, CALENDAR), end=300, client=other)
        self.film(0, client=other)
        self.assertEqual(self.reader.capture("acme"), Read(None, calendar_read.NOT_HERE))


class AtThisComputer(Case):
    """The server's own, whose recorder writes beside it."""

    def setUp(self):
        super().setUp()
        self.here.client = self.client.id
        self.now = self.began + 610

    def test_the_calendar_that_is_in_front_now(self):
        """The records have neither the film nor the log of the last minutes. The newest seconds of
        the film are still on their way into it."""
        self.writes(600, 609.5, (600, MAIL), (602, CALENDAR))
        name = self.records(600, upto=6)
        self.says()
        self.assertEqual(self.reader.capture("acme"), Read(self.week()))
        self.assertEqual(self.given(), [("08:10:05", f"{name} 5")])
        self.assertEqual((self.week()["picture"], self.week()["client"]),
                         (self.began + 605, self.client.id))

    def on_its_way(self, since: float, comes: bool = True) -> None:
        """Have a calendar be in front since a second, on a computer whose newest picture on the
        disk is sixteen seconds old, and have it read. One was in front this morning too."""
        self.noted((0, CALENDAR), (60, MAIL), end=300)
        self.film(0)
        self.now = self.began + 700
        self.writes(600, 700, (600, MAIL), (since, CALENDAR))
        name = self.records(600, upto=84)
        self.grows = name if comes else None
        self.reader.capture("acme")

    def test_a_picture_that_is_on_its_way_to_the_disk_is_waited_for(self):
        """An older picture is not of the week that the person has in front now."""
        self.on_its_way(640)
        self.assertEqual(self.slept, [calendar_read.AGAIN] * 2)
        self.assertEqual([moment for moment, _ in self.given()], ["08:11:27"])

    def test_so_is_the_first_one_of_a_calendar_that_was_just_opened(self):
        self.on_its_way(696)
        self.assertEqual(self.slept, [calendar_read.AGAIN] * 6)
        self.assertEqual([moment for moment, _ in self.given()], ["08:11:36"])

    def test_one_that_does_not_come_is_not_waited_for_without_an_end(self):
        self.on_its_way(640, comes=False)
        self.assertEqual(sum(self.slept), calendar_read.ON_ITS_WAY)
        self.assertEqual([moment for moment, _ in self.given()], ["08:00:58"])

    def test_none_is_waited_for_that_is_not_on_its_way(self):
        """The time of the calendar is over for long, or the picture is of another computer."""
        self.now = self.began + 700
        self.writes(600, 700, (600, CALENDAR), (679, MAIL))
        self.records(600, upto=0)
        self.assertIsNone(self.reader.capture("acme").week)
        self.here.client = None
        self.now = self.began + 305
        self.noted((0, MAIL), (200, CALENDAR), end=300)
        self.assertEqual(self.reader.capture("acme"), Read(None, calendar_read.NOT_HERE))
        self.assertEqual(self.slept, [])

    def test_by_itself_it_waits_for_none(self):
        """The next look has it."""
        self.store.job_settings.change("acme", {"read_calendar": True}, "command")
        self.now = self.began + 700
        self.writes(600, 700, (600, MAIL), (640, CALENDAR), (699, NOTES))
        name = self.records(600, upto=84)
        self.assertIsNone(self.reader.look("acme"))
        self.now, self.upto[name] = self.began + 720, 104
        self.reader.look("acme")
        self.assertEqual(self.slept, [])
        self.assertEqual([moment for moment, _ in self.given()], ["08:11:37"])

    def test_the_one_that_was_in_front_before_the_chat_with_the_bot(self):
        self.now = self.began + 700
        self.writes(600, 699.9, (600, CALENDAR), (640, OUT), (650, NOTES))
        name = self.records(600, upto=97)
        self.reader.capture("acme")
        self.assertEqual(self.given(), [("08:10:38", f"{name} 38")])

    def test_what_has_arrived_by_now_is_taken_from_there(self):
        self.writes(300, 599, (300, CALENDAR), (400, MAIL))
        name = self.film(300)
        self.reader.capture("acme")
        self.assertEqual(self.given(), [("08:06:38", f"{name} 98")])

    def test_what_is_newer_counts_wherever_it_stands(self):
        self.noted((310, CALENDAR), (320, MAIL), end=600)
        self.film(300)
        self.writes(600, 609, (600, CALENDAR), (605, MAIL))
        name = self.records(600, upto=9)
        self.reader.capture("acme")
        self.assertEqual(self.given(), [("08:10:03", f"{name} 3")])

    def test_of_a_time_over_midnight_only_the_part_of_today_counts(self):
        self.began = at("2026-12-27T23:55")
        self.now = self.began + 302
        self.writes(0, 301, (0, CALENDAR))
        name = self.records(300, upto=2)
        self.reader.capture("acme")
        self.assertEqual(self.given(), [("00:00:00", f"{name} 0")])

    def test_a_file_that_was_written_after_now_ends_now(self):
        """The clock can have been put back since."""
        self.writes(600, 620, (600, CALENDAR))
        name = self.records(600, upto=30)
        self.reader.capture("acme")
        self.assertEqual(self.given(), [("08:10:08", f"{name} 8")])

    def test_what_waits_here_since_yesterday_is_none(self):
        self.began = at("2026-12-27T23:50")
        self.now = self.began + 700
        self.writes(0, 120, (0, CALENDAR))
        name = self.records(600, upto=100)
        self.reader.capture("acme")
        self.assertEqual(self.given(), [("00:01:40", f"{name} 99.99")], "the screen as it is now")

    def test_one_that_was_in_front_for_no_time_is_none(self):
        """Another window came to the front in the same moment, and the picture shows that one."""
        self.now = self.began + 620
        self.writes(600, 610, (600, MAIL), (604, CALENDAR), (604, NOTES))
        name = self.records(600, upto=12)
        self.reader.capture("acme")
        self.assertEqual(self.given(), [("08:10:12", f"{name} 11.99")], "the newest picture")

    def test_the_film_is_the_one_of_that_time(self):
        self.now = self.began + 950
        self.writes(600, 900, (600, CALENDAR), (640, NOTES))
        name = self.records(600, upto=299)
        self.records(900, upto=49)
        self.reader.capture("acme")
        self.assertEqual(self.given(), [("08:10:38", f"{name} 38")])

    def test_what_another_job_records_here_is_not_asked(self):
        self.store.add_job("globex")
        self.agent.why = None
        self.writes(600, 609, (600, CALENDAR))
        self.records(600, upto=9)
        self.assertEqual(self.reader.capture("globex"), Read(None, calendar_read.NOT_HERE))

    def test_a_file_that_is_no_log_is_passed_over(self):
        self.writes(600, 609, (600, CALENDAR))
        self.records(600, upto=9)
        (self.dirs.state / "front" / front_log.file_name(self.began + 300)).write_text("[1]\n")
        self.reader.capture("acme")
        self.assertEqual(len(self.given()), 1)

    def test_a_calendar_that_no_title_tells(self):
        """The person says that the week is on the screen, so the agent is asked."""
        self.writes(600, 609, (600, ("firefox", "Firefox", "Who is where - Intranet")))
        name = self.records(600, upto=8.5)
        self.says()
        self.assertEqual(self.reader.capture("acme"), Read(self.week()))
        self.assertEqual(self.given(), [("08:10:08", f"{name} 8.49")])
        self.assertEqual(self.week()["picture"], self.began + 608, "the second that it was told")
        self.assertEqual(self.week()["client"], self.client.id)

    def test_why_there_is_no_picture(self):
        self.assertEqual(self.reader.capture("acme"), Read(
            None, "There is no picture of the last half minute. Status says whether the screen is "
                  "recorded."))
        with mock.patch.object(timeline, "cut_frame", side_effect=timeline.TimelineError(
                "no_ffmpeg", "ffmpeg was not found on the server; pictures need it")):
            self.writes(600, 609, (600, CALENDAR))
            self.records(600, upto=9)
            self.assertIn("ffmpeg was not found", self.reader.capture("acme").sentence)
        self.assertEqual(self.agent.asked, [])


class WhatComesOfIt(Case):
    def setUp(self):
        super().setUp()
        self.picture = Picture(self.client.id, self.began + 72, b"a picture")

    def read(self) -> Read:
        return self.reader.read("acme", self.picture)

    def test_the_question(self):
        self.read()
        [(job, chat, text, picture)] = self.agent.asked
        self.assertEqual((job, chat, picture), ("acme", "calendar", b"a picture"))
        self.assertTrue(text.startswith(
            "The picture is one of the person's screen, taken on Monday, 2026-12-28, at 08:01 by "
            "the job's clock. "))
        self.assertIn("`moment` is 2026-12-28T08:01:12. ", text)
        self.assertEqual(self.agent.left, [("acme", "calendar")])

    def test_the_picture_stands_in_the_list_of_what_agents_have_read(self):
        """It goes to the provider of the agent's model, whatever comes of it."""
        self.agent.does = lambda moment: asking.Answer("failed", "", "It said nothing.")
        self.read()
        self.store.reads.write()
        at = self.picture.at
        self.assertEqual(self.store.reads.of("acme", at, at + 1),
                         {"reads": 1, "searches": 0, "agents": ["Hermes"]})
        [day] = self.store.reads.asked("acme", [self.began - 86400, self.began + 86400])["days"]
        self.assertEqual([(one["what"], one["first"], one["last"], one["client"])
                          for one in day["lines"]], [("picture", at, at, self.client.id)])

    def test_a_moment_that_comes_twice_has_its_offset(self):
        case = next(case for case in CASES if case.name == "back at 3:00")
        self.store.job_settings.change("acme", {"zone": NOBODYS_ZONE}, "command")
        with zones({NOBODYS_ZONE: zone_file(case)}):
            first, second = (one.start + 1800 for one in case.hours if one.hour == 2)
            for picture in (first, second):
                self.reader.read("acme", self.picture._replace(at=picture))
                self.assertEqual(MOMENT.search(self.agent.asked[-1][2])[1],
                                 f"{case.day}T02:30:00{signed(case.offset(picture))}")
        self.assertNotEqual(case.offset(first), case.offset(second))

    def test_the_week_as_it_is_kept(self):
        self.says(said(STAND_UP))
        self.assertEqual(self.read(), Read(self.week()))
        self.says(said())
        self.assertEqual(self.read().week["state"], "empty")

    def test_what_the_agent_says_last(self):
        """It holds the week against the picture, and says it again where something was wrong."""
        def twice(moment):
            for given in (said(STAND_UP), said(STAND_UP, COUNT)):
                self.says(given)
                self.agent.does(moment)
            return DONE
        self.agent.does = twice
        self.assertEqual(self.read(), Read(self.week()))
        self.assertEqual(list(self.titles()), ["2026-12-28", "2026-12-29"])

    def test_a_picture_that_gives_no_week(self):
        self.says({"unreadable": "It shows a month."})
        self.assertEqual(self.read(), Read(None, "The picture of 08:01 gave no week: It shows a "
                                                 "month."))
        self.assertEqual(self.week()["state"], "failed")

    def test_one_that_gives_none_beside_a_week_that_was_read_before(self):
        self.keeps(picture=self.began)
        self.says({"unreadable": "It shows a month."})
        self.assertIsNone(self.read().week)
        self.assertEqual(self.week()["state"], "read")
        self.says(said(STAND_UP))
        self.picture = self.picture._replace(at=self.picture.at + 5)
        self.assertEqual(self.read(), Read(self.week()))

    def test_a_later_picture_that_gave_none_meanwhile_is_not_this_one(self):
        self.keeps({"unreadable": "It shows a month."}, picture=self.picture.at + 60)
        self.says(said(STAND_UP))
        self.assertEqual(self.read(), Read(self.week()))
        self.assertEqual(self.week()["failed"]["reason"], "It shows a month.")

    def test_an_agent_that_keeps_nothing_is_quoted(self):
        for answer, says in (("I see no\n\npicture.", "I see no picture."),
                             ("word " * 100, "word " * 59 + "word ...")):
            self.agent.does = lambda moment: asking.Answer(asking.ANSWERED, answer, "")
            self.assertEqual(self.read(), Read(
                None, f"Your agent has looked at the picture and kept no week. It says: {says}"))

    def test_why_there_is_no_answer(self):
        for why, says in (("busy", asking.SAYS["busy"][0]), ("late", calendar_read.TOO_LONG)):
            self.agent.does = lambda moment: asking.Answer(asking.FAILED, "",
                                                           asking.SAYS[why][0])
            self.assertEqual(self.read(), Read(None, says))

    def test_a_week_that_was_kept_counts_whatever_came_after_it(self):
        self.says()
        keeps = self.agent.does

        def then_fails(moment):
            keeps(moment)
            return asking.Answer(asking.FAILED, "", "It took too long.")
        self.agent.does = then_fails
        self.assertEqual(self.read(), Read(self.week()))

    def test_nobody_is_asked_where_nobody_can_be(self):
        self.noted((0, CALENDAR), end=300)
        self.film(0)
        self.agent.why = {"says": "No agent has this job yet. This gives it to your Hermes agent:",
                          "does": "jobos hermes install acme"}
        self.assertEqual(self.reader.capture("acme").sentence, asking.sentence(**self.agent.why))
        self.agent.why = None
        self.store.job_settings.change("acme", {"agent_pictures": False}, "command")
        self.assertEqual(self.reader.capture("acme"), Read(None, calendar_read.NO_PICTURES))
        self.assertEqual(self.agent.asked, [])
        self.store.job_settings.change("acme", {"agent_pictures": True}, "command")
        self.assertEqual(self.reader.hindered("acme"), "")

    def test_one_picture_at_a_time(self):
        def meanwhile(moment):
            came.append(self.read())
            return DONE
        came, self.agent.does = [], meanwhile
        self.read()
        self.assertEqual(came, [Read(None, calendar_read.AT_ONE)])
        self.agent.does = lambda moment: DONE
        self.assertNotEqual(self.read().sentence, calendar_read.AT_ONE)

    def test_a_question_that_fails_holds_up_no_later_one(self):
        self.agent.does = mock.Mock(side_effect=RuntimeError("a fault"))
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "a fault"):
                self.read()


class TheMoment(Case):
    """A picture whose film is not in the records yet is known by the question about it."""

    def setUp(self):
        super().setUp()
        self.picture = Picture(self.client.id, self.began + 72, b"a picture")

    def test_one_that_was_copied_wrongly_is_that_of_the_picture(self):
        """A recording of that moment is there too, and the week is not one of its pictures."""
        self.film(0)
        why = {"unreadable": "It shows a month."}
        for moment in ("2026-12-28T08:00:12", "2026-12-28T08:01:11", "2026-12-28T08:02:12"):
            with self.subTest(moment):
                self.says(why, moment)
                self.assertIn(why["unreadable"], self.reader.read("acme", self.picture).sentence)
                self.assertEqual(self.week()["failed"]["picture"], self.picture.at)
                self.says(moment=moment)
                self.assertEqual(self.reader.read("acme", self.picture), Read(self.week()))
                self.assertEqual(self.week()["picture"], self.picture.at)

    def test_only_the_one_that_the_agent_is_asked_about(self):
        for moment in ("2026-12-28T08:00:11", "2026-12-28T08:02:13", "2026-12-28T09:00:00"):
            self.says(moment=moment)
            self.reader.read("acme", self.picture)
            self.assertEqual((self.answers[0], self.answers[1]["error"]), (404, "no_picture"))
        self.assertEqual(self.week()["state"], "unread")
        self.says()
        self.reader.read("acme", self.picture)
        self.assertEqual(self.answers[0], 200)

    def test_only_while_it_is_asked(self):
        self.agent.does = lambda moment: DONE
        self.reader.read("acme", self.picture)
        self.says()
        self.agent.does("2026-12-28T08:01:12")
        self.assertEqual(self.answers[1]["error"], "no_picture")

    def test_another_picture_of_a_chat_meanwhile_is_kept_and_answers_nothing(self):
        self.film(0)
        self.says(moment="2026-12-28T08:00:05")
        came = self.reader.read("acme", self.picture)
        self.assertEqual((self.answers[0], came.week), (200, None))
        self.assertEqual(self.week()["picture"], self.began + 5)

    def test_of_two_computers_it_is_the_one_of_the_picture(self):
        other = self.paired("tower")
        for client in (self.client, other):
            self.film(0, client=client)
        self.says()
        self.reader.read("acme", self.picture._replace(client=other.id))
        self.assertEqual(self.week()["client"], other.id)


class Titles(unittest.TestCase):
    """The titles of Outlook, Teams and Google are written from what their pages show."""

    def test_a_calendar(self):
        for title in ("Calendar - Ada Example - Outlook",
                      "Kalender \u2013 Ada Example \u2013 Outlook",
                      "Calendar - user@example.com - Outlook", "Calendar | Microsoft Teams",
                      "(3) Calendar | Microsoft Teams - Google Chrome",
                      "Calendrier | Microsoft Teams", "\u4e88\u5b9a\u8868 - Ada - Outlook",
                      "Google Calendar - Week of December 28, 2026",
                      "Google Kalender \u2013 Woche vom 28. Dezember 2026 \u2014 Mozilla Firefox",
                      "Calendario de Google: semana del 28 de diciembre",
                      "Google Agenda - Semaine du 28 d\u00e9cembre 2026 - Google Chrome",
                      "Calendar - Mozilla Thunderbird"):
            with self.subTest(title=title):
                self.assertTrue(is_calendar({"app": "chrome", "name": "A browser", "title": title}))

    def test_the_system_s_own(self):
        for app, name in (("org.gnome.Calendar", "Calendar"), ("com.apple.iCal", "Kalender"),
                          ("gnome-calendar", ""), ("something", "Kalender")):
            with self.subTest(app=app):
                self.assertTrue(is_calendar({"app": app, "name": name, "title": None}))

    def test_what_is_none(self):
        for title in ("Mail - Ada Example - Outlook", "Editorial calendar - Google Sheets",
                      "School calendar 2027 - Google Chrome", "Re: Calendar - Ada - Outlook",
                      "Agenda for Monday.odt - LibreOffice Writer", "Chat | Microsoft Teams",
                      "The calendar | A museum - Google Chrome", "Calendars - Outlook", "", None):
            with self.subTest(title=title):
                self.assertFalse(is_calendar({"app": "chrome", "name": "Chrome", "title": title}))
        self.assertFalse(is_calendar(dict.fromkeys(("app", "name", "title"))))


if __name__ == "__main__":
    unittest.main()
