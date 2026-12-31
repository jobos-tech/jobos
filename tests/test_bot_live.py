"""That a meeting began and that it is over, as the bot tells it."""

import unittest

from jobos.server import live
from jobos.server.bot import live as live_bot
from jobos.server.bot.bots import LOOKS
from tests.bot_case import ADMIN, KEEPER, NOW, OWNER, READER
from tests.live_case import SINCE, Case

BEGAN = "A meeting began at 14:43."
OVER = "The meeting is over.\nIt began at 14:43 and took 25 minutes."


class AtTheServersComputer(Case):
    def test_both_are_told_once_to_everybody_who_sees_the_record(self):
        self.begins()
        for who in (OWNER, ADMIN, READER):
            self.assertEqual(self.texts(who), [BEGAN])
        self.assertEqual(self.texts(KEEPER), [], "who looks after the computer hears nothing of it")
        self.assertEqual(self.last(OWNER).marks, [("bold", BEGAN)])
        self.now = SINCE + 25 * 60.0 + 7
        self.ends()
        self.assertEqual(self.texts(READER), [BEGAN, OVER])
        self.assertEqual(self.last(READER).marks, [("bold", "The meeting is over.")])
        self.calls.began(self.listener.call)
        self.calls.ended(self.listener.call)
        self.deliver()
        self.assertEqual(self.texts(OWNER), [BEGAN, OVER])

    def test_the_time_is_that_of_the_job(self):
        self.store.job_settings.change(self.job, {"zone": "Asia/Tokyo"}, "command")
        self.begins()
        self.assertEqual(self.texts(OWNER), ["A meeting began at 23:43."])

    def test_the_computer_is_named_where_there_are_several(self):
        laptop = self.pairs("laptop")
        self.begins()
        self.ends()
        self.assertEqual(self.texts(OWNER), [
            "A meeting began at 14:43 on studio.",
            "The meeting on studio is over.\nIt began at 14:43 and took 10 minutes."])
        # One that has left is no second one, and neither is one of another job.
        self.store.leave(laptop.id)
        self.store.add_job("globex", "Globex")
        self.pairs("phone", "globex")
        self.begins(SINCE + 700)
        self.assertEqual(self.texts(OWNER)[-1], "A meeting began at 14:55.")

    def test_the_switch(self):
        self.store.outbox.turn(self.job, "meetings", False)
        self.begins()
        self.ends()
        self.assertEqual(self.texts(OWNER), [])
        self.store.outbox.turn(self.job, "meetings", True)
        self.begins(SINCE + 700)
        self.assertEqual(len(self.texts(OWNER)), 1, "nothing old comes")

    def test_nothing_comes_late(self):
        """Nobody wants to hear in the evening that a meeting began."""
        self.there.stop()
        self.begins()
        self.now += live_bot.BEGAN_LASTS + 1
        self.there.start()
        self.deliver()
        self.assertEqual(self.texts(OWNER), [])
        self.there.stop()
        self.ends()
        self.now += live_bot.OVER_LASTS + 1
        self.there.start()
        self.deliver()
        self.assertEqual(self.texts(OWNER), [])

    def test_whoever_did_not_hear_of_the_beginning_gets_one_message(self):
        self.there.stop()
        self.begins()
        self.now += 60
        self.there.start()
        self.ends()
        self.assertEqual(self.texts(OWNER),
                         ["The meeting is over.\nIt began at 14:43 and took 11 minutes."])

    def test_a_server_that_is_started_anew_repeats_nothing_and_tells_the_end(self):
        call = self.begins()
        self.anew()
        self.listener.call = call
        self.calls.began(call)
        self.deliver()
        self.assertEqual(self.texts(OWNER), [BEGAN])
        self.now = SINCE + 25 * 60.0
        self.ends()
        self.assertEqual(self.texts(OWNER), [BEGAN, OVER])

    def test_the_end_of_one_that_was_not_told_is_not_told(self):
        """Its beginning was before the bot, or nobody else was heard in it."""
        self.listener.call = live.Call(self.job, self.studio.id, SINCE)
        self.ends()
        self.begins(int(NOW) - 7200)
        self.ends()
        self.assertEqual(self.texts(OWNER), [], "the bot was connected later")

    def test_a_job_without_a_bot_is_no_trouble(self):
        self.store.people.disconnect(self.job)
        self.calls.began(live.Call(self.job, self.studio.id, SINCE))
        self.calls.ended(live.Call(self.job, self.studio.id, SINCE, SINCE + 60))

    def test_nobody_wants_words_for_that(self):
        self.store.outbox.turn(self.job, "name", False)
        self.assertIsNone(self.calls.wants(self.job))


class AtAnotherComputer(Case):
    """The server knows it by the reports, which come once a minute."""

    def setUp(self):
        super().setUp()
        self.laptop = self.pairs("laptop")

    def reports(self, client, since=SINCE, ended=None, **audio):
        self.store.report(client.id, {
            "call": since and {"since": since, "ended": ended},
            "recorder": {"audio": {"state": "running", "quiet_since": None, **audio}}})

    def looks(self, seconds=LOOKS):
        self.now += seconds
        self.bots.have_looked()
        self.deliver()

    def test_both_are_told(self):
        self.reports(self.laptop)
        self.looks()
        self.looks()
        self.assertEqual(self.texts(READER), ["A meeting began at 14:43 on laptop."])
        self.assertEqual(self.texts(KEEPER), [])
        self.reports(self.laptop, ended=SINCE + 600)
        self.looks()
        self.looks()
        self.assertEqual(self.texts(READER)[1:], [
            "The meeting on laptop is over.\nIt began at 14:43 and took 10 minutes."])

    def test_not_while_nobody_else_is_heard(self):
        self.reports(self.laptop, quiet_since=SINCE - 60)
        self.looks()
        self.assertEqual(self.texts(OWNER), [])
        self.reports(self.laptop)
        self.looks()
        self.assertEqual(len(self.texts(OWNER)), 1)

    def test_not_where_the_recorder_cannot_tell(self):
        """One without a source for the sound of the computer says nothing of the others."""
        self.store.report(self.laptop.id, {"call": {"since": SINCE, "ended": None},
                                           "recorder": {"audio": {"state": "running"}}})
        self.looks()
        self.assertEqual(self.texts(OWNER), [])

    def test_who_has_left_is_told_of_all_the_same(self):
        """The others can have spoken before and be quiet at the moment of a report."""
        self.reports(self.laptop, quiet_since=SINCE + 300)
        self.looks()
        self.assertEqual(len(self.texts(OWNER)), 1)

    def test_not_in_its_first_seconds(self):
        self.reports(self.laptop, since=int(self.now) + 14)
        self.looks()
        self.assertEqual(self.texts(OWNER), [])
        self.looks()
        self.assertEqual(len(self.texts(OWNER)), 1)

    def test_what_nobody_knows_is_not_told(self):
        """A computer that has not reported for minutes can have gone off in the call."""
        self.reports(self.laptop, since=None)
        self.looks()
        self.reports(self.laptop)
        self.looks(600)
        self.assertEqual(self.texts(OWNER), [])

    def test_the_computer_of_the_server_is_judged_by_its_sound_and_not_by_its_report(self):
        self.reports(self.studio)
        self.looks()
        self.assertEqual(self.texts(OWNER), [])

    def test_its_end_is_told_by_the_report_where_the_server_was_away(self):
        self.begins()
        self.anew()
        self.reports(self.studio, ended=int(NOW))
        self.looks()
        self.looks()
        self.assertEqual(self.texts(OWNER)[1:], [
            "The meeting on studio is over.\nIt began at 14:43 and took 10 minutes."])

    def test_an_end_long_ago_is_not_told(self):
        self.reports(self.laptop)
        self.looks()
        self.reports(self.laptop, ended=SINCE + 600)
        self.looks(live_bot.OVER_LASTS)
        self.assertEqual(len(self.texts(OWNER)), 1)

    def test_a_computer_that_has_left_or_has_another_job_tells_nothing_here(self):
        self.store.add_job("globex", "Globex")
        other = self.pairs("phone", "globex")
        self.reports(other)
        self.reports(self.laptop)
        self.store.leave(self.laptop.id)
        self.looks()
        self.assertEqual(self.texts(OWNER), [])


if __name__ == "__main__":
    unittest.main()
