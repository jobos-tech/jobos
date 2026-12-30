"""What the person can read of the looks: why a task has no reply yet, how many looks of the day are
used and how many there are, and of which reply no message could be sent (`jobos.server.looks`)."""

import json
import unittest
from unittest import mock

from jobos.server import drafts, looks
from jobos.server.refused import Refused
from tests.looks_case import DAY, HOUR, MINUTE, NOTHING, LooksCase, Served
from tests.replies_case import ASKED
from tests.test_server_tasks import OTHER_CHAT

TRY = looks.NUMBERS.try_seconds
TASKS = "/v1/owner/jobs/acme/tasks"
ALONE = ("No agent asks for work{}. Replies are drafted while they are on and Hermes's gateway "
         "runs.")


class Standing(LooksCase):
    def setUp(self):
        super().setUp()
        self.next()

    def stands(self, task, job="acme"):
        found = self.looks.standing(job, task, self.clock.now)
        return found and found["word"]

    def says(self, task, word, sentence, job="acme", asked=False):
        """All that is said of a task."""
        self.assertEqual(self.looks.standing(job, task, self.clock.now),
                         {"word": word, "sentence": sentence, "asked": asked})

    def test_the_word_is_that_by_which_it_is_handed_out(self):
        task = self.asks(ago=59)
        self.says(task, "writing", "Somebody may still be writing.")
        self.clock.now += 1
        self.assertEqual(self.stands(task), "due")
        self.assertEqual(self.about(self.next()), [task])
        self.assertIsNone(self.stands(task), "with the agent")
        second = self.asks("And the south ones?")
        self.assertEqual(self.stands(second), "busy")
        old = self.asks(chat=OTHER_CHAT)
        self.store._connection.execute("UPDATE tasks SET filed_at = filed_at - ? WHERE id = ?",
                                       (4 * DAY, old))
        self.assertEqual(self.stands(old), "old")
        new = self.asks("Is the door shut?", chat=OTHER_CHAT)
        self.assertEqual((self.stands(old), self.stands(new)), ("old", "due"))
        self.clock.now += HOUR
        self.next()
        self.assertEqual([self.stands(one) for one in (task, second, new)], ["away"] * 3)

    def test_the_number_of_the_day_is_the_persons(self):
        task = self.asks()
        for number, sentence in ((0, looks.NEVER), (1, looks.ONE),
                                 (2, "The 2 looks of today are used."),
                                 (3, "It is looked at next.")):
            with self.subTest(number=number):
                self.store.job_settings.change("acme", {"looks": number}, "command")
                with mock.patch.object(self.looks, "_counted", side_effect=lambda looks: min(
                        number, 2)):
                    self.assertEqual(self.looks.standing("acme", task, self.clock.now)["sentence"],
                                     sentence)
        self.store.job_settings.change("acme", {"looks": 0}, "command")
        self.assertIsNone(self.next(), "nothing by itself")
        drafts.ask(self.store, "acme", task, None, self.clock.now, "page")
        self.assertEqual(self.about(self.next()), [task], "what they ask for all the same")

    def test_since_when_no_agent_asks_is_said_by_the_clock_of_the_job(self):
        self.store.job_settings.change("acme", {"zone": "Asia/Kolkata"}, "command")
        self.clock.now = 1_798_194_600.0        # Friday 2026-12-25, 16:00 there
        self.next()
        self.there()
        task = self.asks()
        for passed, since in ((2 * MINUTE, None), (3 * MINUTE, " since 16:00"),
                              (9 * HOUR, " since 2026-12-25 16:00")):
            with self.subTest(passed=passed):
                self.clock.now = 1_798_194_600.0 + passed
                self.there()
                self.says(task, *(("due", looks.SENTENCES["due"]) if since is None else
                                  ("nobody", ALONE.format(since))))
        other = self.asks(job="globex")
        self.says(other, "old", looks.SENTENCES["old"], "globex")
        drafts.ask(self.store, "globex", other, None, self.clock.now, "page")
        self.says(other, "nobody", ALONE.format(""), "globex", asked=True)

    def test_what_the_person_asked_for_says_so_until_somebody_begins(self):
        first, second = self.asks(ago=20 * MINUTE), self.asks(chat=OTHER_CHAT)
        self.tasks.mine("acme", first)
        self.assertIsNone(self.stands(first), "it is theirs")
        drafts.ask(self.store, "acme", first, None, self.clock.now, "page")
        self.assertEqual((self.stands(first), self.stands(second)), ("asked", "due"))
        self.clock.now += looks.NUMBERS.asked + 1
        self.assertEqual(self.stands(first), "nobody")
        self.next()
        self.assertIsNone(self.stands(first))

    def test_one_for_which_nothing_was_stored_says_so(self):
        look, first, second, third = self.at_work(ASKED, "And the south ones?", "Who counts them?")
        self.stores(look, second, outcome="missing", text="the date")
        self.stores(look, third, outcome="to_do", to_do="count them")
        for _ in range(2):
            self.later(TRY)
            self.next()
        self.assertEqual(self.rows("how"), [("given_up",)])
        self.assertEqual([self.stands(task) for task in (first, second, third)],
                         ["tried", None, None])
        self.assertEqual(self.looks.standing("acme", first, self.clock.now)["sentence"],
                         "Your agent looked twice and stored nothing.")
        drafts.wait(self.store, "acme", first, "Ada Example", self.clock.now, "page")
        self.assertIsNone(self.stands(first))
        self.tasks.mine("acme", first)
        self.assertEqual(self.stands(first), "tried")
        self.settle(first)
        self.assertIsNone(self.stands(first))
        self.tasks.mine("acme", first)
        self.assertIsNone(self.stands(first), "they have had a reply since")

    def test_a_reply_that_they_put_away_was_no_try_for_nothing(self):
        for outcome in ("reply", "nothing"):
            look, task = self.at_work(f"{ASKED} {outcome}")
            self.stores(look, task, outcome=outcome)
            self.tasks.mine("acme", task)
            self.assertIsNone(self.stands(task))

    def test_of_a_look_that_was_given_up_what_it_did_store_is_no_try_for_nothing(self):
        look, first, second = self.at_work(ASKED, "And the south ones?")
        self.stores(look, first)
        for _ in range(2):
            self.later(TRY)
            self.next()
        self.assertEqual((self.rows("how"), self.states(first, second)),
                         ([("given_up",)], ["ready", "yours"]))
        self.assertEqual((self.stands(first), self.stands(second)), (None, "tried"))
        self.tasks.mine("acme", first)
        self.assertEqual((self.stands(first), self.stands(second)), (None, "tried"),
                         "they have put the reply away")

    def test_where_no_other_reply_came_it_stands_at_the_one_that_was_there(self):
        look, task = self.at_work()
        self.stores(look, task)
        self.later(MINUTE)
        drafts.ask(self.store, "acme", task, "shorter", self.clock.now, "page")
        self.next()
        for _ in range(2):
            self.assertIsNone(self.stands(task), "somebody is at it")
            self.later(TRY)
            self.next()
        self.assertEqual((self.rows("how"), self.states(task)),
                         ([("stored",), ("given_up",)], ["ready"]))
        self.assertEqual(self.stands(task), "tried")
        self.settle(task)
        self.assertIsNone(self.stands(task))

    def test_it_says_which_of_them_the_person_asked_for(self):
        rule, asked = self.asks("And the south ones?", chat=OTHER_CHAT), self.asks()
        self.tasks.mine("acme", asked)
        self.clock.now += looks.NUMBERS.asked + 1
        drafts.ask(self.store, "acme", asked, None, self.clock.now, "page")
        found = self.looks.standings("acme", self.clock.now)
        self.assertEqual({task: (one["word"], one["asked"]) for task, one in found.items()},
                         {rule: ("nobody", False), asked: ("nobody", True)})

    def test_one_that_waits_for_its_second_try_is_no_look_more(self):
        self.looks.numbers = looks.Numbers(each=1)
        _, task = self.at_work()
        self.clock.now += HOUR
        self.assertIsNone(self.next(), "the person has left")
        self.assertEqual(self.stands(task), "away")
        self.there()
        self.assertEqual(self.stands(task), "due")

    def test_of_a_part_nothing_is_said(self):
        first, second = self.asks(ago=5 * MINUTE), self.asks("And the south ones?")
        self.settle(first, second, writer="package")
        with self.store.transaction() as db:
            self.tasks.put(db, first, "new", self.clock.now)
        self.assertEqual((self.stands(first), self.stands(second)), ("due", None))
        for state in ("aside", "closed", "waiting", "ready"):
            with self.store.transaction() as db:
                self.tasks.put(db, first, state, self.clock.now, why="short")
            self.assertIsNone(self.stands(first))

    def test_two_jobs_have_their_own(self):
        task = self.asks(job="globex")
        self.assertEqual((self.stands(task), self.stands(task, "globex")), (None, "old"))


class Today(LooksCase):
    def test_it_says_how_many_are_used_and_whether_an_agent_is_there(self):
        self.assertEqual(self.looks.today("globex", self.clock.now),
                         {"used": 0, "most": 20, "asked_at": None, "tells": False})
        self.store.job_settings.change("acme", {"looks": 7}, "command")
        self.asks()
        self.next(tells=True)
        at = self.clock.now
        self.assertEqual(self.looks.today("acme", at),
                         {"used": 1, "most": 7, "asked_at": at, "tells": True})
        self.clock.now += looks.NUMBERS.asked
        self.assertEqual(self.looks.today("acme", self.clock.now)["tells"], True)
        self.clock.now += 1
        self.next()
        self.assertEqual(self.looks.today("acme", self.clock.now),
                         {"used": 1, "most": 7, "asked_at": self.clock.now, "tells": False})

    def test_whoever_is_in_a_transaction_can_ask(self):
        """The message for the person is chosen in the one that hands out a look."""
        def to_tell(store, job, now):
            return {"looks": [], "text": str(store.looks.today(job, now)["used"])}

        with mock.patch.object(looks, "_to_tell", to_tell):
            self.assertEqual(self.looks.next("acme", True, self.clock.now)["tell"],
                             {"looks": [], "text": "0"})

    def test_what_a_message_about_no_look_is_about_is_kept_and_not_given_out(self):
        def fault():
            row = self.store._one("SELECT value FROM meta WHERE key = 'looks_fault:acme'")
            return row and row["value"]

        for number in (31, 32):
            told = {"looks": [], "text": "No message was read.", "fault": number}
            with mock.patch.object(looks, "_to_tell", return_value=told):
                self.assertEqual(self.looks.next("acme", False, self.clock.now), NOTHING)
                self.assertEqual(fault(), str(number - 1) if number > 31 else None)
                self.assertEqual(self.looks.next("acme", True, self.clock.now)["tell"],
                                 {"looks": [], "text": "No message was read."})
            self.assertEqual(fault(), str(number))


class NotSent(LooksCase):
    def test_a_task_of_which_no_message_reached_the_person(self):
        look, first, second = self.at_work(ASKED, "And the south ones?")
        self.stores(look, first, second)
        other = self.asks(chat=OTHER_CHAT)
        self.looked = self.next()
        self.given(self.looked)
        self.stores(self.looked, other)
        for told, tells, expected in ((None, 0, []), ("failed", 2, []), ("sent", 3, []),
                                      ("failed", 3, [first])):
            self.store._connection.execute("UPDATE looks SET told = ?, tells = ? WHERE id = ?",
                                           (told, tells, look))
            self.assertEqual(self.looks.not_sent("acme"), expected, (told, tells))
        self.assertEqual(self.looks.not_sent("globex"), [])
        self.store._connection.execute("UPDATE looks SET told = 'failed', tells = 3")
        self.assertEqual(self.looks.not_sent("acme"), [first, other])
        self.tasks.close("acme", first, "done")
        self.assertEqual(self.looks.not_sent("acme"), [other], "nobody waits for it any more")


class ToldLast(LooksCase):
    def told(self, *looks, how="sent", ago=0):
        """That the person was told of these looks in one message."""
        for look in looks:
            self.store._connection.execute("UPDATE looks SET told = ?, told_at = ? WHERE id = ?",
                                           (how, self.clock.now - ago, look))

    def two(self):
        """Two looks that have ended, each with its tasks."""
        first, *its = self.at_work(ASKED, "And the south ones?")
        for task in its:
            self.stores(first, task, outcome="missing", text="the date")
        other = self.asks(chat=OTHER_CHAT)
        second = self.next()
        self.given(second)
        self.stores(second, other)
        return first, its, second, other

    def test_the_tasks_of_the_last_message_and_of_no_other(self):
        """What the person answers without a number is about one of these."""
        first, its, second, other = self.two()
        self.assertEqual(self.looks.told_last("acme"), [])
        self.told(first, ago=60)
        self.assertEqual(self.looks.told_last("acme"), its)
        for how, expected in (("given", [other]), ("here", [other]), ("sent", [other]),
                              ("failed", its)):
            with self.subTest(how=how):
                self.told(second, how=how)
                self.assertEqual(self.looks.told_last("acme"), expected)
        self.told(first, second)
        self.assertEqual(self.looks.told_last("acme"), [*its, other])
        self.told(first, how="failed")
        self.assertEqual(self.looks.told_last("acme"), [other])

    def test_a_message_about_another_job_is_none(self):
        first, its, second, _ = self.two()
        self.store._connection.execute("UPDATE looks SET job = 'globex' WHERE id = ?", (second,))
        for ago in (0, 60):
            with self.subTest(ago=ago):
                self.told(first, ago=ago)
                self.told(second)
                self.assertEqual(self.looks.told_last("acme"), its)

    def test_one_that_is_settled_or_a_part_of_another_is_none(self):
        look, first, second = self.at_work(ASKED, "And the south ones?")
        self.stores(look, first, second)
        self.told(look)
        self.assertEqual(self.looks.told_last("acme"), [first])
        self.tasks.close("acme", first, "done")
        self.assertEqual(self.looks.told_last("acme"), [])


class Requests(Served):
    def test_the_list_says_which_tasks_the_person_was_told_of_last(self):
        look, task = self.at_work()
        self.stores(look, task)
        for told in ([], [task]):
            _, answer = self.ask("GET", "/v1/owner/jobs/acme/tasks")
            self.assertEqual(answer["told"], told)
            self.store._connection.execute("UPDATE looks SET told = 'sent', told_at = 1")

    def test_the_list_and_a_task_say_it(self):
        self.asked()
        task = self.asks(ago=59)
        stands = {"word": "writing", "sentence": "Somebody may still be writing.", "asked": False}
        for query in ("", "?state=open", "?state=new"):
            status, answer = self.ask("GET", f"/v1/owner/jobs/acme/tasks{query}")
            self.assertEqual((status, [one["standing"] for one in answer["tasks"]],
                              answer["looks"], answer["not_sent"]),
                             (200, [stands], {"used": 0, "most": 20, "asked_at": self.clock.now,
                                              "tells": False}, []))
        _, answer = self.ask("GET", f"/v1/owner/jobs/acme/tasks/{task}")
        self.assertEqual(answer["task"]["standing"], stands)
        self.clock.now += 1
        self.asked()
        _, answer = self.ask("GET", f"/v1/owner/jobs/acme/tasks/{task}")
        self.assertIsNone(answer["task"]["standing"])


    def test_a_look_whose_time_is_up_is_said_to_be_with_nobody(self):
        """The agent and the reader have both stopped, so nobody but the person comes by."""
        for path in (TASKS, f"{TASKS}/1", f"{TASKS}/1?as=chat"):
            with self.subTest(path=path):
                self.store._connection.executescript(
                    "DELETE FROM looks; DELETE FROM tasks; DELETE FROM sqlite_sequence")
                self.at_work()
                self.clock.now += looks.NUMBERS.try_seconds - 1
                self.ask("GET", path)
                self.assertEqual(self.states(1), ["working"])
                self.clock.now += 1
                _, answer = self.ask("GET", path)
                [state] = [task["state"] for task in answer["tasks"]] if path == TASKS else \
                    [answer.get("task", answer.get("stands"))["state"]]
                self.assertEqual(state, "new")

    def test_where_there_is_nothing_to_take_back_nothing_is_written(self):
        self.at_work()
        for _ in range(2):
            with mock.patch.object(self.store, "transaction", side_effect=AssertionError):
                self.looks.over("acme")
            self.clock.now += looks.NUMBERS.try_seconds
            self.looks.over("acme")     # it waits for its next try from now on


class Setting(LooksCase):
    """How many looks a job has a day, as the person sets it."""

    def test_it_is_a_whole_number_to_a_hundred(self):
        change = self.store.job_settings.change
        for given, kept in ((0, 0), ("5", 5), (" 100 ", 100), ("", 20), ("0", 0), (None, 20),
                            (20, 20), (1, 1)):
            with self.subTest(given=given):
                change("acme", {"looks": given}, "command")
                self.assertEqual(self.store.job_settings.all("acme")["looks"], kept)
                self.assertIs(type(self.store.job_settings.all("acme")["looks"]), int)
        for given in (101, -1, "many", 5.0, True, [], "1e1", "\u0665", 10 ** 9):
            with self.subTest(given=given), self.assertRaises(Refused) as caught:
                change("acme", {"looks": given}, "command")
            self.assertEqual(str(caught.exception),
                             "the looks a day are a whole number from 0 to 100")
        self.assertEqual(self.store.job_settings.all("acme")["looks"], 1)

    def test_the_record_of_changes_says_that_it_was_set(self):
        self.store.job_settings.change("acme", {"looks": 0}, "page")
        self.store.job_settings.change("acme", {"looks": None}, "page")
        self.assertEqual([(line["what"], line["name"]) for line in reversed(
            self.store.changes.listed("acme"))][-2:],
            [("setting_set", "the looks a day"), ("setting_cleared", "the looks a day")])

    def test_it_is_kept_as_every_setting_is(self):
        self.store.job_settings.change("acme", {"looks": 3}, "page")
        [row] = self.store._all("SELECT value FROM job_settings WHERE name = 'looks'")
        self.assertEqual(json.loads(row["value"]), 3)


if __name__ == "__main__":
    unittest.main()
