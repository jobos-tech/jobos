"""When the week of a calendar is read without anybody asking for it (`calendar_read.Reader.look`):
where the person has switched it on, how often in a day, and what keeps the server from asking the
agent about the same screen again and again."""

import threading
import unittest
from unittest import mock

from jobos.server import calendar_read
from tests.front_case import MAIL
from tests.test_calendar_read import CALENDAR, DONE, Case
from tests.test_server_running import Case as Serving

HOUR = 3600


class ByItself(Case):
    def setUp(self):
        super().setUp()
        self.films = set()              # which have arrived, by their first second after eight
        self.turned(True)
        self.says()

    def turned(self, on: bool) -> None:
        self.store.job_settings.change("acme", {"read_calendar": on}, "command")

    def stood(self, start: float, seconds: float = 60) -> None:
        """A calendar in front from this second after eight on, and now is five minutes later, when
        the films of it have arrived."""
        self.noted((start, CALENDAR), (start + seconds, MAIL), end=int(start + seconds) + 60)
        for first in range(start // 300 * 300, int(start + seconds) + 1, 300):
            if first not in self.films:
                self.films.add(first)
                self.film(first)
        self.now = self.began + start + seconds + 300

    def looks(self) -> list[str]:
        """The moments of the pictures that the agent is given for it."""
        before = len(self.agent.asked)
        self.reader.look("acme")
        return [moment for moment, _ in self.given()[before:]]

    def test_only_where_the_person_has_switched_it_on(self):
        self.turned(False)
        self.stood(0)
        self.assertEqual(self.looks(), [])
        self.turned(True)
        self.assertEqual(self.looks(), ["08:00:58"])
        self.assertEqual(self.week()["picture"], self.began + 58)

    def test_it_is_off_at_first(self):
        self.store.add_job("globex")
        self.assertIs(self.store.job_settings.all("globex")["read_calendar"], False)

    def test_a_calendar_that_was_passed_through_is_none(self):
        self.stood(0, 9.9)
        self.assertEqual(self.looks(), [])
        self.stood(300, 10)
        self.assertEqual(self.looks(), ["08:05:08"])

    def test_the_next_one_is_half_an_hour_later_at_the_least(self):
        self.stood(0)
        self.assertEqual(self.looks(), ["08:00:58"])
        self.stood(1500)
        self.assertEqual(self.looks(), [])
        # Of a time that has begun before then only the rest counts.
        self.stood(1500, 58 + 300 + 9)
        self.assertEqual(self.looks(), [])
        self.stood(1500, 58 + 300 + 30)
        self.assertEqual(self.looks(), ["08:31:26"])

    def test_two_a_day_and_two_the_next(self):
        for day in range(2):
            read = []
            for hour in range(4):
                self.stood((24 * day + hour) * HOUR)
                read.append(len(self.looks()))
            self.assertEqual(read, [1, 1, 0, 0])

    def test_one_that_somebody_asked_for_counts_as_the_last_and_not_as_one_of_the_two(self):
        self.stood(0)
        self.reader.capture("acme")
        self.stood(600)
        self.assertEqual(self.looks(), [])
        self.stood(HOUR)
        self.stood(2 * HOUR)
        self.assertEqual(self.looks(), ["10:00:58"])
        self.stood(3 * HOUR)
        self.assertEqual(self.looks(), ["11:00:58"])

    def test_a_picture_of_which_the_agent_says_nothing_is_not_given_to_it_again(self):
        """The records have no week and no failure of it, also after the server was started anew."""
        self.agent.does = lambda moment: DONE
        self.stood(0)
        self.assertEqual(self.looks(), ["08:00:58"])
        self.reader = calendar_read.Reader(self.service, self.here, self.dirs)
        self.assertEqual(self.looks(), [])

    def test_a_server_that_is_ended_meanwhile_has_given_it(self):
        self.agent.does = mock.Mock(side_effect=KeyboardInterrupt)
        self.stood(0)
        with self.assertRaises(KeyboardInterrupt):
            self.looks()
        self.says()
        self.assertEqual(self.looks(), [])

    def test_a_picture_that_gave_no_week_is_not_given_again_either(self):
        self.says({"unreadable": "It shows a month."})
        self.stood(0)
        self.assertEqual(self.looks(), ["08:00:58"])
        self.assertEqual(self.looks(), [])
        self.assertEqual(self.week()["state"], "failed")

    def test_one_that_somebody_asked_for_and_that_gave_none_is_the_last_as_well(self):
        self.says({"unreadable": "It shows a month."})
        self.stood(0)
        self.reader.capture("acme")
        self.stood(600)
        self.assertEqual(self.looks(), [])
        self.stood(1500, 58 + 300 + 30)
        self.assertEqual(self.looks(), ["08:31:26"])

    def test_where_nobody_can_be_asked_it_does_not_count(self):
        self.stood(0)
        self.agent.why = {"says": "No agent has this job yet.", "does": "jobos hermes install acme"}
        for _ in range(3):
            self.assertEqual(self.looks(), [])
        self.agent.why = None
        self.assertEqual(self.looks(), ["08:00:58"])

    def test_the_screen_as_it_is_now_is_no_picture_for_it(self):
        """Nobody has said that a calendar stands there."""
        self.here.client = self.client.id
        self.now = self.began + 610
        self.writes(600, 609, (600, ("firefox", "Firefox", "Who is where - Intranet")))
        self.records(600, upto=9)
        self.assertEqual(self.looks(), [])
        self.writes(600, 612, (600, CALENDAR))
        self.now = self.began + 612
        self.assertEqual(self.looks(), ["08:10:08"])


class TheLoop(Case):
    def test_a_fault_with_one_job_holds_up_no_other_and_is_said_once(self):
        self.store.add_job("globex")
        looked, stop = [], threading.Event()

        def look(job):
            looked.append(job)
            if len(looked) == 8:
                stop.set()
            if job == "acme" and len(looked) != 5:
                raise OSError("no room")
        with mock.patch.object(self.reader, "look", look), \
                self.assertLogs("jobos.server", "WARNING") as logged:
            self.reader.run(stop, every=0.0)
        self.assertEqual(looked, ["acme", "globex"] * 4)
        self.assertEqual([line.getMessage() for line in logged.records],
                         ["the calendar of acme could not be read by itself: no room"] * 2)

    def test_it_ends_after_the_job_that_it_is_at(self):
        self.store.add_job("globex")
        stop, looked = threading.Event(), []
        with mock.patch.object(self.reader, "look",
                               lambda job: looked.append(job) or stop.set()):
            self.reader.run(stop, every=0.0)
        self.assertEqual(looked, ["acme"])


class TheServer(Serving):
    def test_it_looks_while_it_runs(self):
        def threads():
            return [one.name for one in threading.enumerate() if one.name == "jobos-calendar"]
        self.assertEqual(threads(), [])
        thread = self.serve()
        self.assertEqual(threads(), ["jobos-calendar"])
        self.run_command("server", "stop")
        thread.join(60)
        self.assertEqual(threads(), [])


if __name__ == "__main__":
    unittest.main()
