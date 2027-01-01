"""That nothing is recorded: when it is told, to whom and how often, and what is no outage."""

import time
import unittest
from unittest import mock

from jobos import ring
from jobos.client import pairing
from jobos.client.recorder import supervisor
from jobos.server.bot import desk, outages
from jobos.server.bot.bots import LOOKS, Bots
from tests import test_bot_computers
from tests.bot_case import ADMIN, KEEPER, OWNER, READER, STRANGER
from tests.test_bot_computers import at
from tests.test_timeline_state import GATES


class Case(test_bot_computers.Case):
    def features(self):
        return (*super().features(), outages.Outages(self.present))

    def goes_on(self, seconds, gate="disk_full", client=None, **more):
        """Let so much time pass, with a report each minute and a look each quarter of one."""
        for passed in range(0, int(seconds), int(LOOKS)):
            if passed % 60 == 0 and gate:
                self.reports(client or self.laptop, gate, ago=0, **more)
            self.now += LOOKS
            self.bots.have_looked()
        self.deliver()

    def anew(self):
        """End the server and start another one over the same records."""
        self.bots.end()
        self.bots = Bots(self.store, self.dirs, self.there.address)
        self.addCleanup(self.bots.end)
        self.bots.add(*self.features())

    def heard(self):
        """What each of the four has, the same for all."""
        [said] = {tuple(self.texts(who)) for who in (OWNER, ADMIN, READER, KEEPER)}
        self.assertEqual(self.texts(STRANGER), [])
        return list(said)


BEGAN = ("Nothing is recorded on laptop since 14:50.\nIts disk has too little room. It goes on by "
         "itself once there is more room.")
OVER = ("laptop records again.\nNothing was recorded from 14:50 to 15:10: 20 minutes.")


class Told(Case):
    def test_once_after_five_minutes_and_once_when_it_is_over(self):
        self.goes_on(285)
        self.assertEqual(self.heard(), [])
        self.goes_on(15)
        self.assertEqual(self.heard(), [BEGAN])
        self.assertEqual(self.last(OWNER).marks,
                         [("bold", "Nothing is recorded on laptop since 14:50.")])
        self.assertEqual((self.last(READER).rows, self.last(KEEPER).rows),
                         ([["Status", "Ping"], ["Menu"]], [["Ping"], ["Menu"]]))
        self.goes_on(3600)
        self.assertEqual(self.heard(), [BEGAN])
        self.records(self.laptop, at(15, 10), at(16))
        self.goes_on(30, "recording", opened=at(16))
        self.assertEqual(self.heard(), [BEGAN, OVER])
        self.goes_on(600, "recording", opened=at(16))
        self.assertEqual(self.heard(), [BEGAN, OVER])

    def test_a_second_one_is_told_as_well(self):
        for minute in (10, 30):
            self.goes_on(300)
            self.now = at(15, minute)
            self.records(self.laptop, at(15, minute), at(15, minute + 5))
            self.goes_on(30, "recording", opened=at(15, minute + 5))
        self.assertEqual([text.partition("\n")[0] for text in self.heard()], [
            "Nothing is recorded on laptop since 14:50.", "laptop records again.",
            "Nothing is recorded on laptop since 15:15.", "laptop records again."])

    def test_a_restart_neither_repeats_nor_loses_it(self):
        self.goes_on(300)
        self.anew()
        self.goes_on(600)
        self.assertEqual(self.heard(), [BEGAN])
        self.anew()
        self.records(self.laptop, at(15, 10), at(15, 15))
        self.now = at(15, 15)
        self.goes_on(15, "recording", opened=at(15, 15))
        self.assertEqual(self.heard(), [BEGAN, OVER])

    def test_also_where_the_server_ended_before_it_was_noted(self):
        self.goes_on(300)
        with self.store.transaction() as db:
            db.execute("DELETE FROM bot_outages")
        self.anew()
        self.goes_on(600)
        self.assertEqual(self.heard(), [BEGAN])

    def test_whoever_was_not_reached_before_it_was_over_gets_one_message(self):
        with mock.patch.object(desk.Line, "deliver"):
            self.goes_on(300)
            self.records(self.laptop, at(15, 10), at(15, 15))
            self.now = at(15, 15)
            self.goes_on(15, "recording", opened=at(15, 15))
        self.deliver()
        self.assertEqual(self.heard(), [OVER])

    def test_a_network_that_is_away_for_hours_delays_it(self):
        with mock.patch.object(desk.Line, "deliver"):
            self.goes_on(5 * 3600)
        self.deliver()
        self.assertEqual(self.heard(), [BEGAN])

    def test_a_pause_does_not_end_it(self):
        self.goes_on(300)
        self.goes_on(600, paused=True)
        self.goes_on(600, gate=None)
        self.goes_on(600)
        self.assertEqual(self.heard(), [BEGAN])

    def test_the_switch(self):
        self.store.outbox.turn("acme", "recording", False)
        self.goes_on(600)
        self.assertEqual(self.heard(), [])

    def test_nobody_can_say_since_when(self):
        self.goes_on(300, waiting=3)
        self.assertEqual(self.heard()[0].partition("\n")[0],
                         "Nothing is recorded on laptop since 14:53.")

    def test_one_that_was_paired_anew_meanwhile(self):
        self.goes_on(300)
        self.store.leave(self.laptop.id)
        self.laptop = self.paired()
        self.goes_on(600)
        self.records(self.laptop, at(15, 10), at(15, 15))
        self.now = at(15, 15)
        self.goes_on(15, "recording", opened=at(15, 15))
        self.assertEqual(self.heard(), [BEGAN, OVER])

    def test_each_computer_by_itself(self):
        other = self.paired("desktop")
        for _ in range(5):
            self.reports(other, "consent_needed", ago=0)
            self.goes_on(60, "recording", opened=at(14, 50))
        self.assertEqual(self.heard(), [
            "Nothing is recorded on desktop since 14:53.\nIts system does not let JobOS record the "
            "screen. The command jobos client allow there has the system ask for it."])


class NoOutage(Case):
    def test_what_is_as_it_should_be(self):
        for word in {*GATES} - {*outages.DO}:
            with self.subTest(word=word):
                self.goes_on(600, word, opened=at(14, 50))
        self.goes_on(600, paused=True)
        self.goes_on(600, video="stopped", audio="stopped")
        self.goes_on(3600, gate=None)
        self.assertEqual(self.heard(), [])
        self.assertEqual({*GATES} & {*outages.DO}, {*outages.DO})

    def test_the_minutes_before_a_pause_do_not_count(self):
        for _ in range(3):
            self.goes_on(240)
            self.goes_on(60, "locked")
        self.assertEqual(self.heard(), [])


class Writes(Case):
    """A recorder that runs and writes nothing."""

    def writes(self, **since):
        """The recorder's own account, on a computer whose clock is an hour ahead."""
        clock = self.now + 3600
        return {"recorder": {
            "video": {"state": "running", "silent_since": None},
            "audio": {"state": "running", "silent_since": None},
            "capture": {"gate": "recording"},
            "writing": {"v": ring.segment_name("v", at(14, 50)), "a": None},
            "written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(clock)),
            **{track: {"state": "running", "silent_since": clock - ago}
               for track, ago in since.items()}}}

    def test_what_is_missing_is_named(self):
        for since, what in (({"audio": 80}, "No sound"), ({"video": 80}, "No picture"),
                            ({"audio": 80, "video": 90}, "Nothing")):
            with self.subTest(what=what):
                for _ in range(5):
                    self.reports(self.laptop, ago=0, **self.writes(**since))
                    before = self.now
                    self.goes_on(60, gate=None)
                    since = {track: ago + 60 for track, ago in since.items()}
                self.assertTrue(self.heard()[-1].startswith(f"{what} is recorded on laptop since "),
                                self.heard()[-1])
                self.assertIn("jobos client stop", self.heard()[-1])
                self.reports(self.laptop, ago=0, **self.writes())
                self.goes_on(15, gate=None)
                self.assertIn(f"laptop records again.\n{what} was recorded from ",
                              self.heard()[-1])
                self.assertIn(": 6 minutes.", self.heard()[-1])
                self.assertGreater(self.now, before)

    def test_a_program_that_the_system_does_not_start_is_the_reason(self):
        """Nobody has to do anything then. The path has the name of the account in it, and is not
        sent to Telegram."""
        for _ in range(6):
            status = self.writes(video=80)
            status["recorder"]["video"]["refused"] = {
                "file": "C:\\Users\\jane\\ffmpeg.exe", "judged": True, "why": "It is blocked"}
            self.reports(self.laptop, ago=0, **status)
            self.goes_on(60, gate=None)
        self.assertIn("\nWindows does not run ffmpeg.exe: It is blocked. JobOS tries it again by "
                      "itself.", self.heard()[-1])
        self.assertNotIn("jane", self.heard()[-1])
        self.assertNotIn("jobos client stop", self.heard()[-1])

    def test_a_minute_without_growth_is_nothing(self):
        for _ in range(12):
            self.reports(self.laptop, ago=0, **self.writes(audio=60))
            self.goes_on(60, gate=None)
        self.assertEqual(self.heard(), [])


class OwnComputer(Case):
    """The server's own computer, whose recorder says nothing any more."""

    def setUp(self):
        super().setUp()
        client, token = self.store.pair(self.store.invite("acme"), "studio", "linux")
        pairing.save(self.dirs, pairing.Pairing("http://127.0.0.1:8760", client.id, token,
                                                {"slug": "acme"}))
        self.reports(client, ago=0)
        self.holds = False
        self.patched(supervisor, "claimed", lambda _: self.holds)

    def test_a_recorder_that_ended_by_itself_is_an_outage_there_alone(self):
        self.goes_on(900, gate=None)
        self.assertEqual(self.heard(), [
            "Nothing is recorded on studio since 14:56.\nIts recorder has ended by itself. The "
            "command jobos client autostart on there starts it again."])

    def test_one_that_runs_or_of_which_nobody_knows_is_none(self):
        for self.holds in (True, None):
            self.goes_on(900, gate=None)
        with mock.patch.object(pairing, "recorder_dir", side_effect=OSError):
            self.goes_on(900, gate=None)
        self.assertEqual(self.heard(), [])


if __name__ == "__main__":
    unittest.main()
