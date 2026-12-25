"""Three rules of the records of tasks, each held where it could be broken: a moment from
the future is not taken, a conversation that cannot be read is said, and a note and the id
of a card have a length."""

import math
import unittest

from tests import test_server_tasks as records
from tests.test_server_tasks import CHAT, OTHER_CHAT, SINCE, read, said

HOUR = 3_600_000   # milliseconds


class FutureMoments(records.TasksCase):
    """A computer says when its reader was switched on, by its own clock, and the job goes
    by the newest such moment. A clock that runs ahead would move that moment into the
    future, where nothing takes it back, so a moment after the server's own clock is kept
    as the server's clock at the filing."""

    def since(self, job="acme"):
        return self.tasks.plan(job, "teams")["since"]

    def now(self):
        """The server's clock, in whole milliseconds."""
        return math.floor(self.clock.now * 1000)

    def test_a_moment_an_hour_ahead_is_kept_as_the_servers_now_and_the_plan_gives_that(self):
        answer = self.deliver(since=self.now() + HOUR)
        self.assertEqual(answer, {"ok": True, "filed": 0, "closed": 0}, "it is not refused")
        self.assertEqual(self.since(), self.now())
        self.assertIs(type(self.since()), int)

    def test_a_moment_a_millisecond_ahead_is_not_taken_either(self):
        self.deliver(since=self.now() + 1)
        self.assertEqual(self.since(), self.now())

    def test_a_later_honest_moment_that_is_newer_still_moves_the_kept_one(self):
        self.deliver(since=self.now() + HOUR)
        kept = self.now()
        self.clock.now += 7200
        honest = self.now() - 60_000
        self.assertGreater(honest, kept)
        self.deliver(client="c_2", since=honest)
        self.assertEqual(self.since(), honest)

    def test_a_moment_that_is_older_than_the_kept_one_does_not_move_it(self):
        self.deliver(since=self.now() + HOUR)
        kept = self.now()
        self.clock.now += 7200
        for older in (kept - 1, SINCE):
            self.deliver(client="c_2", since=older)
            self.assertEqual(self.since(), kept)

    def test_a_moment_in_the_past_is_kept_as_it_is(self):
        self.deliver(since=SINCE)
        self.assertEqual(self.since(), SINCE)
        at_this_instant = self.now()
        self.deliver(since=at_this_instant)
        self.assertEqual(self.since(), at_this_instant, "the server's own now is no future")

    def test_the_kept_moment_is_never_after_the_servers_clock(self):
        self.clock.now += 0.0007      # the clock stands between two milliseconds
        self.deliver(since=self.now() + HOUR)
        self.assertEqual(self.since(), self.now())
        self.assertLessEqual(self.since(), self.clock.now * 1000)

    def test_the_servers_now_is_the_one_moment_at_which_the_delivery_is_filed(self):
        self.clock.step = 1.0        # every question of the clock moves it by a second
        self.deliver(since=self.now() + HOUR)
        self.clock.step = 0.0
        [reader] = self.tasks.reader("acme")
        self.assertEqual(self.since(), math.floor(reader["last"] * 1000))

    def test_a_clock_that_runs_a_day_ahead_makes_no_later_message_context(self):
        """The delivery of such a computer is filed by the server's now, and so is every
        later delivery of the job, from whichever computer."""
        now = self.now()
        rows = [said(now - SINCE - 1, "before"), said(now - SINCE, "at the kept moment"),
                said(now - SINCE + 1, "after")]
        self.assertEqual(self.deliver(read(*rows), client="c_2", since=now + 24 * HOUR)["filed"],
                         1, "what is newer than the server's now is work")
        self.assertEqual(self.whole()["text"], "after")
        self.clock.now += 120
        a_minute_later = said(now - SINCE + 60_000, "Is the report done?")
        self.assertEqual(self.deliver(read(a_minute_later, chat=OTHER_CHAT))["filed"], 1,
                         "and so it is for a computer whose clock is right")
        self.assertEqual(self.whole(OTHER_CHAT)["text"], "Is the report done?")
        self.assertEqual(self.since(), now)

    def test_a_moment_from_the_future_is_cut_for_its_own_job_and_application_alone(self):
        self.deliver(job="globex", since=SINCE + 100)
        self.deliver(job="acme", since=self.now() + HOUR)
        self.assertEqual((self.since("acme"), self.since("globex")), (self.now(), SINCE + 100))


if __name__ == "__main__":
    unittest.main()
