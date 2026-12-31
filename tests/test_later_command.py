"""A later time in a terminal (`jobos.server.later_cli`) and at the listener
(`jobos.server.later_api`)."""

import json
import unittest

from tests.test_later import BERLIN, NOW, TOKYO, moment
from tests.test_workstreams_command import Case, Listening


class Command(Case):
    def setUp(self):
        super().setUp()
        self.clock.now = NOW

    def test_a_task_is_handed_over_for_a_time(self):
        """The answer says the time back with its zone and how far off it is."""
        task = self.task()
        said = self.says("acme", "work", task, "Week", "51.", "--at", "2027-01-07 09:00")
        [one] = self.store.later.told("acme")
        self.assertEqual(said.splitlines()[0], f"Handed to your agent, as turn {one['turn']}, for "
                                               "Thursday 2027-01-07 09:00 UTC, in 6 days and 21 "
                                               "hours:")
        self.assertIn(f"{task:>4}  working  Ben Sample", said)
        self.assertEqual((one["at"], self.turn(one["turn"])["words"]),
                         (moment(2027, 1, 7, 9), "Week 51."))
        other = self.task()
        self.assertIn(f"Thursday 2027-01-07 09:00 {BERLIN}, in 6 days and 20 hours",
                      self.says("acme", "work", "--at", "2027-01-07 09:00", "--zone", BERLIN,
                                other))

    def test_a_time_that_cannot_be_meant_changes_nothing(self):
        task = self.task()
        for words, says in ((("--at", "2026-12-01 09:00"), "is past"),
                            (("--at", "Thursday"), "A time is a date"),
                            (("--at", "2027-03-28 02:30", "--zone", BERLIN), "no time by"),
                            (("--at", "2027-01-07 09:00", "--zone", "Nowhere"), "no time zone"),
                            (("--zone", BERLIN), "--zone is the time zone of --at")):
            with self.subTest(words=words):
                self.assertIn(says, self.fails("acme", "work", task, *words))
        self.assertEqual(self.store.later.told("acme"), [])

    def test_without_a_time_it_is_worked_as_before(self):
        self.assertIn("Handed to your agent, as turn", self.says("acme", "work", self.task()))
        self.assertEqual(self.store.later.told("acme"), [])

    def test_the_list_goes_by_the_clock_of_the_job(self):
        self.assertEqual(self.says("acme", "later"), "Nothing in acme waits for a later time.\n")
        late = self.task("Can you look at it again?")
        soon = self.task("And at \x1b[2J this?")
        self.store.later.hand_over("acme", late, None, f"2027-01-07 09:00 {BERLIN}", "page")
        turn = self.store.later.hand_over("acme", soon, None, "2027-01-01 12:00", "page")["turn"]
        with self.store.transaction() as db:
            db.execute("UPDATE autopilot_times SET who = 'agent' WHERE turn = ?", (turn,))
        self.assertEqual(self.says("acme", "later"), f"""\
Later in acme:

{soon:>4}  Friday 2027-01-01 12:00, in 1 day, as your agent wants to look again: And at \
\\x1b[2J this?
{late:>4}  Thursday 2027-01-07 08:00, in 6 days and 20 hours: Can you look at it again?

`jobos server autopilot acme now TASK` has one worked without waiting, and `not-needed TASK` \
closes it.
Times are acme's clock, UTC.
""")
        self.assertEqual(json.loads(self.says("acme", "later", "--json")),
                         {"later": self.store.later.told("acme")})

    def test_one_is_worked_now_or_not_needed(self):
        first, second = self.task(), self.task()
        for task in (first, second):
            self.store.later.hand_over("acme", task, None, "2027-01-07 09:00", "page")
        turn = self.store.later.told("acme")[0]["turn"]
        self.assertEqual(self.says("acme", "now", first),
                         f"Task {first} does not wait for its time any more. Your agent works it, "
                         f"as turn {turn}, as soon as it can.\n")
        self.assertIn("waits for no later time", self.fails("acme", "now", first))
        self.assertEqual(self.says("acme", "not-needed", second),
                         f"Task {second} is closed: it is not needed.\n")
        self.assertEqual((self.state(second), self.store.later.told("acme")), ("closed", []))
        self.assertIn("no task of that number", self.fails("acme", "not-needed", 999))


class Repeated(Case):
    """What repeats, in a terminal."""

    def setUp(self):
        super().setUp()
        self.clock.now = NOW

    def test_something_is_repeated_and_listed(self):
        self.assertEqual(self.says("acme", "repeats"), "Nothing repeats in acme.\n")
        self.assertEqual(
            self.says("acme", "repeat", "--every", "weekday", "--at", "8:00", "Put 3 \x1b[2J in."),
            """\
Number 1 repeats every weekday at 08:00 UTC: Put 3 \\x1b[2J in.
Next is task 1, Friday 2027-01-01 08:00, in 20 hours.
Times are acme's clock, UTC.
""")
        said = self.says("acme", "repeat", "3", "reports", "--every", "fri", "--at", "12:00",
                         "--zone", BERLIN)
        self.assertIn(f"Number 2 repeats every Friday at 12:00 {BERLIN}: 3 reports\n"
                      "Next is task 2, Friday 2027-01-01 11:00, in 23 hours.", said)
        self.assertEqual(self.says("acme", "repeats"), f"""\
What repeats in acme:

   1  every weekday at 08:00 UTC: Put 3 \\x1b[2J in.
      Next is task 1, Friday 2027-01-01 08:00, in 20 hours.
   2  every Friday at 12:00 {BERLIN}: 3 reports
      Next is task 2, Friday 2027-01-01 11:00, in 23 hours.

`jobos server autopilot acme repeat NUMBER --end` ends one, and --every, --at, --zone and --text \
change it.
Times are acme's clock, UTC.
""")
        self.assertEqual(json.loads(self.says("acme", "repeats", "--json")),
                         {"repeats": self.store.series.told("acme")})

    def test_one_is_changed_and_ended_by_its_number(self):
        self.says("acme", "repeat", "Count.", "--every", "day", "--at", "08:00")
        self.assertIn("Number 1 repeats every Monday at 09:00 UTC: Count twice.\n"
                      "Next is task 1, Monday 2027-01-04 09:00, in 3 days and 21 hours.",
                      self.says("acme", "repeat", "1", "--every", "monday", "--at", "09:00",
                                "--text", "Count twice."))
        self.assertEqual(self.says("acme", "repeat", "1", "--end"),
                         "Number 1 was ended, and does not repeat any more.\n")
        self.assertEqual(self.says("acme", "repeats"), "Nothing repeats in acme.\n")
        self.assertEqual(self.state(1), "closed")
        self.assertIn("does not repeat any more", self.fails("acme", "repeat", "1", "--end"))

    def test_how_the_run_ahead_stands(self):
        self.says("acme", "repeat", "Count.", "--every", "day", "--at", "08:00")
        self.clock.now = moment(2027, 1, 1, 8)
        self.assertIn("Task 1 is due, and waits for its turn.", self.says("acme", "repeats"))
        self.tasks.close("acme", 1, "dismissed")
        self.assertIn("The next time is not set yet.", self.says("acme", "repeats"))

    def test_what_is_not_understood_changes_nothing(self):
        self.says("acme", "repeat", "Count.", "--every", "day", "--at", "08:00")
        before = self.store.series.told("acme")
        for words, says in (
                (("Count.",), "has its days with --every and its time with --at"),
                (("Count.", "--every", "day"), "its time with --at"),
                (("Count.", "--at", "08:00"), "its days with --every"),
                (("Count.", "--end"), "for the number of what repeats already"),
                (("Count.", "--text", "More.", "--every", "day", "--at", "08:00"),
                 "for the number of what repeats already"),
                (("1", "--end", "--at", "09:00"), "--end stands alone"),
                (("1",), "Say what is to be different"),
                (("7", "--end"), "Nothing of that number repeats"),
                (("Count.", "--every", "month", "--at", "08:00"), "by their names"),
                (("Count.", "--every", "day", "--at", "soon"), "one of the day")):
            with self.subTest(words=words):
                self.assertIn(says, self.fails("acme", "repeat", *words))
        self.assertEqual(self.store.series.told("acme"), before)


class Listener(Listening):
    def setUp(self):
        super().setUp()
        self.clock.now = NOW
        self.key = self.service.page.exchange(self.service.page.ticket())

    def later(self, method, address="", body=None, **more):
        return self.send(method, f"acme/autopilot/later{address}", body, **more)

    def test_the_list_is_what_the_records_tell(self):
        self.assertEqual(self.later("GET"), (200, {"later": []}))
        self.store.later.hand_over("acme", self.task(), None, "2027-01-07 09:00", "page")
        self.assertEqual(self.later("GET"), (200, {"later": self.store.later.told("acme")}))

    def test_a_task_is_handed_over_for_a_time_and_worked_now(self):
        task = self.task()
        status, answer = self.later("POST", "", {"task": task, "words": "Look again.",
                                                 "at": "2027-01-07 09:00", "zone": BERLIN})
        self.assertEqual((status, answer), (200, {"later": self.store.later.told("acme")[0]}))
        self.assertEqual((answer["later"]["at"], answer["later"]["zone"]),
                         (moment(2027, 1, 7, 8), BERLIN))
        status, answer = self.later("POST", "/now", {"task": task})
        self.assertEqual((status, set(answer), self.store.later.told("acme")), (200, {"turn"}, []))
        self.assertEqual(self.later("POST", "/now", {"task": task})[0], 409)

    def test_what_is_no_time_stores_nothing(self):
        task = self.task()
        for body in ({"task": task}, {"task": task, "at": 7}, {"task": task, "at": "soon"},
                     {"task": task, "at": "2027-01-07 09:00", "zone": 7},
                     {"task": task, "at": None, "zone": BERLIN},
                     {"task": task, "at": "2027-01-07 09:00", "who": "agent"}):
            with self.subTest(body=body):
                self.assertEqual(self.later("POST", "", body)[0], 400)
        self.assertEqual(self.state(task), "new")

    def test_a_page_key_cannot_ask_for_it_yet(self):
        """The page has no place for it."""
        for method, address, body in (("GET", "", None), ("POST", "", {}), ("POST", "/now", {})):
            self.assertEqual(self.later(method, address, body, token=self.key)[0], 403)


class TheClockOfTheJob(Case):
    def test_a_time_is_read_and_printed_by_it(self):
        """Not by that of this computer, as with every other time of a job."""
        self.clock.now = NOW
        self.store.job_settings.change("acme", {"zone": TOKYO}, "command")
        said = self.says("acme", "work", self.task(), "--at", "2027-01-07 09:00")
        [one] = self.store.later.told("acme")
        self.assertEqual(one["at"], moment(2027, 1, 7, 0))
        self.assertIn("for Thursday 2027-01-07 09:00 Asia/Tokyo, in 6 days and 12 hours", said)
        self.assertIn("Thursday 2027-01-07 09:00, in 6 days", self.says("acme", "later"))


if __name__ == "__main__":
    unittest.main()
