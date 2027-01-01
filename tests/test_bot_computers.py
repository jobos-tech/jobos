"""Status and Ping: what the bot says of the computers of a job, and by which clock."""

import json
import os
import re
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import jobos
from jobos import files, hermes, ring
from jobos.hermes_plugin import evening
from jobos.server import clock, present, text_engines
from jobos.server.bot import computers, times
from tests.bot_case import KEEPER, NOW, OWNER, READER, BotCase
from tests.test_timeline_state import GATES, report

P = ring.PERIOD
HOUR = 3600


def at(hour, minute=0, second=0, day=14):
    """A moment of March 2026 by UTC. The tests begin on the 14th at 14:53:20."""
    return int(datetime(2026, 3, day, hour, minute, second, tzinfo=timezone.utc).timestamp())


class Case(BotCase):
    """A job in UTC with one computer, `laptop`, which has recorded since 13:05."""

    def features(self):
        self.no_room = None
        self.settings = {}
        self.present = present.Present(self.store, self.settings, self.dirs, None, None)
        return (computers.Status(self.present,
                                 SimpleNamespace(no_room=lambda: self.no_room)),)

    def setUp(self):
        super().setUp()
        self.patched(text_engines, "choose", lambda settings: ("an engine", None))
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.laptop = self.paired()
        self.records(self.laptop, at(13, 5), at(14, 50))
        self.reports(self.laptop, opened=at(14, 50))

    def paired(self, name="laptop"):
        return self.store.pair(self.store.invite("acme"), name, "linux")[0]

    def reports(self, client, gate="recording", ago=20, opened=None, waiting=0, **more):
        """A report that came `ago` seconds before now, of a recorder that writes a file which
        began at `opened`."""
        said = report(gate, waiting=waiting, **more)
        if opened:
            said["recorder"]["writing"] = {
                track: ring.segment_name(track, opened) for track in (ring.VIDEO, ring.AUDIO)}
        self.now, now = self.now - ago, self.now
        self.store.report(client.id, said)
        self.now = now

    def records(self, client, start, end, track=ring.VIDEO, read=True):
        """The recordings of a stretch, a file for each period, with their words where they are
        `read`."""
        while start < end:
            until, name = min(ring.period_end(start), end), ring.segment_name(track, start)
            self.store.record_segment(client.id, "acme", name, track, start, 100,
                                      f"{start:064x}", until)
            if read and track == ring.VIDEO:
                self.store.screen_text.write(
                    {"client": client.id, "name": name, "sha256": f"{start:064x}"}, "an engine",
                    size=[100, 100], chosen=[[0, 0, 1000, 1]], read=[[0, []]])
            start = until

    def says(self, who=READER, command="/status"):
        self.write(who, command)
        return self.last(who).text

    def stands(self):
        """The second line of the home menu."""
        self.write(KEEPER, "/menu")
        title, line = self.last(KEEPER).text.split("\n")
        self.assertEqual(title, "JobOS, Acme Ltd")
        return line


class Records(Case):
    def test_since_when(self):
        self.assertEqual(self.stands(), "Recording since 13:05")
        self.assertEqual(self.says(), (
            "laptop\nRecording since 13:05.\nLast heard from at 14:53.\n"
            "Its pictures are here up to 14:50, and the words on them up to 14:50.\n\n"
            "Times are the job's, UTC."))
        self.assertEqual(self.last(READER).marks, [("bold", "laptop")])
        self.assertEqual(self.last(READER).rows, [["Look again", "Menu"]])

    def test_a_gap_begins_it_anew(self):
        """Also where nothing of it has arrived yet, as in the first minutes after lunch."""
        self.now = at(16, 2)
        self.reports(self.laptop, opened=at(16, 0, 30))
        self.assertEqual(self.stands(), "Recording since 16:00")
        self.records(self.laptop, at(16, 0, 30), at(16, 5))
        self.now = at(16, 7)
        self.reports(self.laptop, opened=at(16, 5, 2))
        self.assertEqual(self.stands(), "Recording since 16:00")

    def test_what_waits_there_can_lie_in_the_gap(self):
        self.now = at(16, 2)
        self.reports(self.laptop, opened=at(16), waiting=14)
        self.assertEqual(self.stands(), "Recording")
        self.assertIn("14 recordings wait there to be sent.", self.says())
        self.reports(self.laptop, opened=at(16), waiting=1)
        self.assertIn("\n1 recording waits there to be sent.", self.says())

    def test_a_recorder_that_names_no_file_goes_by_what_has_arrived(self):
        self.reports(self.laptop)
        self.assertEqual(self.stands(), "Recording since 13:05")
        self.now = at(16)
        self.reports(self.laptop)
        self.assertEqual(self.stands(), "Recording")

    def test_for_longer_than_a_day(self):
        self.records(self.laptop, at(14, 0, day=13), at(13, 5))
        self.assertEqual(self.stands(), "Recording for more than a day")
        self.now = at(10, 2, day=15)
        self.records(self.laptop, at(14, 50), at(10, 0, day=15))
        self.reports(self.laptop, opened=at(10, 0, day=15))
        self.assertEqual(self.stands(), "Recording for more than a day")

    def test_the_day_stands_behind_another_day(self):
        self.now = at(9, 58, day=15)
        self.records(self.laptop, at(14, 50), at(9, 55, day=15))
        self.reports(self.laptop, opened=at(9, 55, day=15))
        self.assertEqual(self.stands(), "Recording since 13:05 yesterday")


class DoesNot(Case):
    def test_each_reason_has_words(self):
        for word in GATES:
            self.reports(self.laptop, word)
            with self.subTest(word=word):
                self.assertEqual(self.stands(), {
                    "recording": "Recording since 13:05", "paused": "Paused since 14:50"}.get(
                        word, f"Not recording since 14:50: {computers.WHY.get(word)}"))
                self.assertNotIn("None", self.stands())

    def test_the_words_are_those_of_the_page(self):
        script = (Path(jobos.__file__).parent / "server" / "pagefiles" /
                  "computers.js").read_text(encoding="utf-8")
        (table,) = re.findall(r"^const DOES = \{\n(.*?)^\};", script, re.DOTALL | re.MULTILINE)
        self.assertEqual({*computers.WHY, "recording", "paused"},
                         {*re.findall(r"^  (\w+): ", table, re.MULTILINE)})

    def test_a_word_of_another_capture_module_is_shown_as_it_is(self):
        self.reports(self.laptop, "held_by_the_system" + "x" * 90)
        self.assertEqual(self.stands(), "Not recording since 14:50: its recorder says "
                                      "held_by_the_system" + "x" * 22)

    def test_a_pause(self):
        self.reports(self.laptop, paused=True)
        self.assertEqual(self.stands(), "Paused since 14:50")

    def test_nobody_can_say_since_when_while_recordings_wait_there(self):
        self.reports(self.laptop, "locked", waiting=2)
        self.assertEqual(self.stands(), "Not recording: its screen is locked")

    def test_one_that_is_not_heard_from(self):
        self.reports(self.laptop, ago=600)
        self.assertEqual(self.stands(), "Not heard from since 14:43: it is off, asleep or offline, "
                                      "or JobOS does not run there")
        self.assertNotIn("Last heard", self.says())

    def test_one_that_stopped_days_ago(self):
        self.now = at(10, day=20)
        self.reports(self.laptop, video="stopped", audio="stopped")
        self.assertEqual(self.stands(), "Not recording since 14:50 on 14 March: its recorder was "
                                      "stopped")

    def test_one_that_never_reported_and_one_without_a_recorder(self):
        self.store.leave(self.laptop.id)
        other = self.paired("desktop")
        self.assertEqual(self.stands(), "Paired, and not heard from yet")
        self.assertIn("No picture of it is here yet.", self.says())
        self.reports(other, recorder=None)
        self.assertEqual(self.stands(), "Not recording: no recorder runs there")


class Several(Case):
    def test_the_menu_has_how_many_record_and_status_each(self):
        desktop = self.paired("Desktop")
        self.reports(desktop, "locked")
        self.assertEqual(self.stands(), "1 of 2 computers are recording")
        said = self.says()
        self.assertLess(said.index("Desktop\nNot recording: its screen is locked."),
                        said.index("laptop\nRecording since 13:05."))

    def test_one_that_was_paired_anew_is_one_computer(self):
        self.store.leave(self.laptop.id)
        self.now += 60
        anew = self.paired()
        self.reports(anew, "locked")
        self.assertEqual(self.stands(), "Not recording since 14:50: its screen is locked")
        self.assertIn("Its pictures are here up to 14:50", self.says())

    def test_those_of_another_job_and_those_that_left_are_none(self):
        self.store.add_job("globex", "Globex")
        self.store.pair(self.store.invite("globex"), "other", "linux")
        self.store.leave(self.laptop.id)
        self.assertEqual(self.stands(), "No computer records for this job yet")
        self.assertEqual(self.says(), "No computer records for this job yet.\n\n"
                                      "Times are the job's, UTC.")
        self.assertEqual(self.says(command="/ping"), "The server answers.\nNo computer is paired "
                                                     "with this job yet.")


class Here(Case):
    def test_words_that_are_still_to_be_read(self):
        self.records(self.laptop, at(14, 50), at(14, 52), read=False)
        self.assertIn("up to 14:52, and the words on them up to 14:50.", self.says())
        self.store.leave(self.laptop.id)
        other = self.paired("desktop")
        self.records(other, at(14, 45), at(14, 50), read=False)
        self.reports(other)
        self.assertIn("up to 14:50. The words on them are still to be read.", self.says())

    def test_words_that_nobody_reads(self):
        with mock.patch.object(text_engines, "choose", lambda settings: (None, "none is there")):
            self.assertIn("up to 14:50. The words on them are not read.", self.says())
        self.settings["screen_text"] = {"skip_computers": ["laptop"]}
        self.assertIn("The words on them are not read.", self.says())

    def test_no_recorder_is_asked_for_anything(self):
        with mock.patch.object(present.Present, "_request", side_effect=AssertionError):
            self.says()

    def test_a_server_without_room(self):
        self.assertNotIn("takes no recordings", self.says())
        self.no_room = {"free": 1, "reserve": 2}
        self.assertIn("The server takes no recordings now, because its disk has too little room.",
                      self.says())


class DailyPass(Case):
    def agent(self, *jobs, beats=True):
        home = self.home / "hermes"
        (home / "cron").mkdir(parents=True, exist_ok=True)
        files.write_json(hermes.agents_file(self.dirs), [
            {"home": str(self.home / "another"), "profile": None, "job": "acme"},
            {"home": str(home), "profile": None, "job": "acme"},
            {"home": str(self.home / "third"), "profile": "third", "job": "globex"}])
        (home / "cron" / "jobs.json").write_text(json.dumps({"jobs": jobs}), encoding="utf-8")
        (home / "cron" / "ticker_heartbeat").write_text(
            f"{time.time() if beats else 0} {os.getpid()}")
        return self.says()

    def test_when_it_comes(self):
        self.assertNotIn("pass", self.says())
        one = {"name": evening.NAME, "enabled": True, "next_run_at": "2026-03-14T18:30:00+00:00"}
        other = {"name": "something else", "next_run_at": "2026-03-14T15:00:00+00:00"}
        for change, said in (
                ({}, "The agent's daily pass comes at 18:30."),
                ({"next_run_at": "2026-03-15T17:30:00-01:00"},
                 "The agent's daily pass comes at 18:30 tomorrow."),
                ({"next_run_at": None}, "Hermes does not say when the agent's daily pass comes."),
                ({"next_run_at": "soon"}, "Hermes does not say when"),
                ({"enabled": False}, "The agent's daily pass is paused in Hermes."),
                ({"last_run_at": "2026-03-13T18:30:00+00:00", "last_status": "blocked_config",
                  "last_error": "[blocked_config] provider credential missing: none is set up."},
                 "The agent's daily pass does not come, because no account is signed in for the "
                 "agent."),
                ({"last_run_at": "2026-03-13T18:31:00+00:00", "last_status": "error",
                  "last_error": "RuntimeError: HTTP 429: The limit of user@example.com."},
                 "The agent's last daily pass failed at 18:31 yesterday, because the provider's "
                 "limit was reached. The next one comes at 18:30.\n"),
                ({"last_run_at": "2026-03-14T08:00:00+00:00", "last_status": "error",
                  "last_error": "RuntimeError: no", "next_run_at": None},
                 "The agent's last daily pass failed at 08:00.\n"),
                ({"enabled": False, "paused_reason": evening.PAUSED},
                 "The agent has no daily pass.")):
            with self.subTest(change=change):
                self.assertIn(said, self.agent(other, {**one, **change}))
        self.assertIn("because no gateway of Hermes runs.", self.agent(one, beats=False))
        self.assertIn("The agent has no daily pass.", self.agent(other))
        (self.home / "hermes" / "config.yaml").write_text(
            "plugins:\n  entries:\n    jobos:\n      settings:\n        evening: '18:30'\n")
        self.assertIn("because no gateway of Hermes runs.", self.agent(other, beats=False))
        self.assertIn("The agent's daily pass comes once Hermes's gateway was started anew.",
                      self.agent(other))


class Pings(Case):
    def test_whether_each_answers_and_nothing_of_what_it_holds(self):
        other = self.paired("desktop")
        self.paired("studio")
        self.reports(self.laptop, "locked", ago=180)
        self.reports(other, ago=181)
        self.assertEqual(self.says(KEEPER, "/ping"), (
            "The server answers.\n"
            "desktop does not answer. It was last heard from at 14:50.\n"
            "laptop answers.\n"
            "studio is paired and has not been heard from yet."))

    def test_look_again_changes_the_message(self):
        self.write(KEEPER, "/ping")
        before = self.last(KEEPER)
        self.assertEqual(self.press(KEEPER, "Look again"), "")
        self.assertEqual(self.last(KEEPER), before)
        self.now += 600
        self.press(KEEPER, "Look again")
        self.assertEqual((self.last(KEEPER).number, len(self.chat(KEEPER))), (before.number, 1))
        self.assertIn("laptop does not answer.", self.last(KEEPER).text)


class Menu(Case):
    def test_maintenance_has_ping_and_no_status(self):
        self.write(KEEPER, "/menu")
        self.assertIn("Ping", self.last(KEEPER).buttons)
        self.assertNotIn("Status", self.last(KEEPER).buttons)
        self.write(OWNER, "/menu")
        self.assertEqual(self.last(OWNER).rows[0][0], "Status")
        self.assertEqual(self.last(OWNER).rows[-1][-1], "Help")
        self.assertEqual(self.press_data(KEEPER, "status:"), "This is no longer for you.")
        self.write(KEEPER, "/status")
        self.assertNotIn("pictures", self.last(KEEPER).text)


class Times(unittest.TestCase):
    def test_a_moment_has_its_day_where_that_is_another(self):
        by = clock.by_zone("acme", "UTC")
        for moment, said in (
                (at(8, 2), "08:02"), (at(0), "00:00"), (at(23, 59, 59), "23:59"),
                (at(23, 59, 59, day=13), "23:59 yesterday"), (at(0, day=15), "00:00 tomorrow"),
                (at(8, 2, day=12), "08:02 on 12 March"), (at(8, 2, day=16), "08:02 on 16 March"),
                (at(8, 2) - 86400 * 365, "08:02 on 14 March 2025")):
            with self.subTest(said=said):
                self.assertEqual(times.written(by, moment, NOW), said)

    def test_the_months_are_those_of_the_calendar(self):
        self.assertEqual(times.MONTHS, tuple(
            date(2026, month, 1).strftime("%B") for month in range(1, 13)))

    def test_the_distance_from_utc(self):
        for minutes, said in ((0, "UTC"), (60, "UTC+1"), (-210, "UTC-3:30"), (330, "UTC+5:30"),
                              (-600, "UTC-10")):
            by = clock.Clock("acme", None, False, lambda _: minutes * 60)
            self.assertEqual(times.zone(by, NOW), said)

    def test_a_length(self):
        for length, said in (({"seconds": 59}, "less than a minute"), ({"minutes": 1}, "1 minute"),
                             ({"minutes": 47, "seconds": 50}, "47 minutes"),
                             ({"hours": 1}, "1 hour"), ({"hours": 3, "minutes": 5},
                                                        "3 hours 5 minutes"),
                             ({"days": 2, "hours": 1, "minutes": 9}, "2 days 1 hour"),
                             ({"days": 1, "minutes": 9}, "1 day")):
            self.assertEqual(times.length(timedelta(**length).total_seconds()), said)


if __name__ == "__main__":
    unittest.main()
