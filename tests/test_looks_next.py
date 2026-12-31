"""A look is handed out to one agent that asks for work, and to nobody else (`jobos.server.looks`):
the request, what is known of a chat and of the job when the rule is asked, and what is noted."""

import json
import secrets
import threading
import unittest
from unittest import mock

from jobos import ring
from jobos.server import looks
from jobos.server.store import Store
from tests.care_records_case import WAIT, Doing
from tests.looks_case import DAY, HOUR, MINUTE, NEXT, NOTHING, LooksCase, Served
from tests.test_server_tasks import CHAT, OTHER_CHAT, SINCE, delivery, own, read, said


class HandedOut(LooksCase):
    def test_a_conversation_that_is_due_is_handed_out_once(self):
        task = self.asks()
        look = self.next()
        self.assertEqual(self.about(look), [task])
        self.assertEqual(self.states(task), ["working"])
        self.assertEqual(self.rows("job", "source", "conversation", "why", "asked_at", "tries",
                                   "began", "ended", "how", "seen", "told", "tells"),
                         [("acme", "teams", CHAT, "rule", self.clock.now, 1, self.clock.now, None,
                           None, "", None, 0)])
        self.assertIsNone(self.next())

    def test_three_messages_in_a_row_are_one_look(self):
        tasks = [self.asks("Can you look at the report?", 80), self.asks("The one of Monday.", 75),
                 self.asks("It is about the shelves.", 70)]
        self.assertEqual(self.about(self.next()), tasks)
        self.assertEqual(self.states(*tasks), ["working"] * 3)
        self.assertIsNone(self.next())

    def test_two_who_ask_at_once_never_get_the_same_look(self):
        """Some of them ask one server, and the others another process with the same records."""
        other = Store(self.store.path, clock=self.clock)
        self.addCleanup(other.close)
        self.asks()
        for _ in range(5):
            together = threading.Barrier(8, timeout=WAIT)

            def ask(store):
                together.wait()
                return store.looks.next("acme", False, self.clock.now)

            asking = [Doing(ask, store) for store in (self.store, other) * 4]
            self.assertTrue(all(one.ended() for one in asking))
            self.assertEqual([one.error for one in asking], [None] * 8)
            [given] = [one.answer["look"] for one in asking if one.answer != NOTHING]
            self.looks.not_made("acme", given)

    def test_what_was_there_before_an_agent_asked_for_the_first_time_costs_nothing(self):
        """`globex` has a list from before the replies were switched on, and somebody writes in one
        of its chats afterward."""
        self.there(client=self.paired("desktop", "globex"))
        before = self.asks(ago=10 * MINUTE, job="globex")
        elsewhere = self.asks(ago=9 * MINUTE, job="globex", chat=OTHER_CHAT)
        self.assertIsNone(self.next("globex"), "read at the same moment, and before the question")
        self.clock.now += 1
        self.assertIsNone(self.next("globex"))
        after = self.asks(job="globex")
        look = self.next("globex")
        self.assertEqual(self.about(look), [after], "the older message of the chat stays out")
        self.assertIsNone(self.next("globex"))
        self.assertEqual([self.tasks.task("globex", task)["state"]
                          for task in (before, elsewhere, after)], ["new", "new", "working"])

    def test_the_first_question_is_kept_and_not_moved(self):
        task = self.asks()
        self.clock.now += 100
        self.assertEqual(self.about(self.next()), [task])
        [since] = self.store._one("SELECT value FROM meta WHERE key = 'looks_since:acme'")
        self.assertEqual(float(since), self.clock.now - 100 - DAY)

    def test_who_has_waited_longest_comes_first(self):
        """By when it was asked, and not by when it was read."""
        late = self.asks(ago=2 * MINUTE, chat=OTHER_CHAT)
        early = self.asks(ago=9 * MINUTE)
        self.assertEqual([self.about(self.next()), self.about(self.next())], [[early], [late]])

    def test_a_chat_that_waits_holds_up_no_other(self):
        self.asks(ago=20 * MINUTE)
        self.writes()
        [kept] = [self.asks("And the second one?", 10)]
        other = self.asks(ago=2 * MINUTE, chat=OTHER_CHAT)
        self.assertEqual(self.about(self.next()), [other])
        self.assertEqual(self.states(kept), ["new"])

    def test_two_jobs_have_their_own(self):
        self.there(client=self.paired("desktop", "globex"))
        self.next("globex")
        self.clock.now += 1
        ours, theirs = self.asks(), self.asks(job="globex")
        self.assertEqual(self.about(self.next("globex")), [theirs])
        self.assertEqual(self.about(self.next()), [ours])
        self.assertEqual(self.rows("job"), [("globex",), ("acme",)])


class Known(LooksCase):
    """What the rule is told of the chat and of the job. Each test has it on both sides of its
    border, so that a wrong moment is seen."""

    def due(self, wanted=True):
        self.assertEqual(self.next() is not None, wanted)

    def test_the_newest_message_of_the_others_says_whether_somebody_writes(self):
        self.asks(ago=90)
        self.asks("Thanks!", ago=59)
        self.due(False)
        self.clock.now += 1
        self.due()

    def test_a_message_of_his_own_is_none_of_the_others(self):
        self.asks(ago=20 * MINUTE)
        self.writes(ago=11 * MINUTE)
        self.asks("And the second one?", 61)
        self.due()

    def test_what_nobody_was_done_with_for_five_minutes_waits_no_longer(self):
        self.asks(ago=299)
        self.asks("One thing more, please.", 1)
        self.due(False)
        self.clock.now += 1
        self.due()

    def test_what_is_too_old_to_be_looked_at_hurries_nothing(self):
        """It has waited longer than anybody writes, and nobody waits for it."""
        old = self.asks(ago=2 * MINUTE)
        self.store._connection.execute("UPDATE tasks SET filed_at = filed_at - ?", (4 * DAY,))
        task = self.asks("Is the door shut?", 10)
        self.due(False)
        self.clock.now += 50
        self.assertEqual(self.about(self.next()), [task])
        self.assertEqual(self.states(old), ["new"])

    def test_a_clock_that_is_behind_counts_from_when_a_message_was_read(self):
        """The application says that it was sent an hour from now."""
        self.asks(ago=-HOUR)
        self.clock.now += 59
        self.due(False)
        self.clock.now += 1
        self.due()

    def test_he_is_in_a_chat_where_he_wrote_last(self):
        self.writes(ago=9 * MINUTE + 59)
        self.asks()
        self.due(False)
        self.clock.now += 1
        self.due()

    def test_what_he_wrote_in_another_chat_holds_up_nothing(self):
        self.writes(chat=OTHER_CHAT)
        self.asks()
        self.due()

    def test_what_he_wrote_by_a_clock_that_is_hours_ahead_holds_up_nothing(self):
        self.writes(ago=-HOUR)
        self.asks(ago=-HOUR - 1)
        self.clock.now += MINUTE
        self.due()

    def test_the_last_picture_of_any_computer_says_that_he_is_there(self):
        self.store._connection.execute("DELETE FROM segments")
        self.asks()
        self.due(False)
        self.there(ago=1801)
        self.due(False)
        self.there(ago=1800, client=self.paired("studio"))
        self.due()

    def test_a_recording_of_sound_does_not_say_that_he_is_there(self):
        self.store._connection.execute("DELETE FROM segments")
        self.asks()
        self.there(track=ring.AUDIO)
        self.due(False)

    def test_the_computers_of_another_job_do_not_say_that_he_is_there(self):
        self.store._connection.execute("DELETE FROM segments")
        self.asks()
        self.there(client=self.paired("desktop", "globex"))
        self.due(False)

    def test_a_recording_without_a_known_end_reaches_to_that_of_its_period(self):
        self.store._connection.execute("DELETE FROM segments")
        self.asks()
        start = int(self.clock.now) // ring.PERIOD * ring.PERIOD - 1800
        self.store.record_segment(self.laptop.id, "acme", ring.segment_name("v", start), "v",
                                  start, 10, "0" * 64)
        self.clock.now = start + ring.PERIOD + 1801.0
        self.due(False)
        self.clock.now -= 1
        self.due()

    def test_a_recording_from_a_clock_that_is_ahead_ends_when_it_arrived(self):
        self.store._connection.execute("DELETE FROM segments")
        self.there(ago=-2 * HOUR)
        self.clock.now += 1801
        self.asks()
        self.due(False)
        self.clock.now -= 1
        self.due()

    def test_a_chat_has_its_six_looks_and_another_one_its_own(self):
        for number in range(6):
            self.asks(f"What about shelf number {number}?")
            self.looked()
        self.asks()
        self.due(False)
        self.asks(chat=OTHER_CHAT)
        self.due()

    def looked(self):
        """A look at the chat that is due, which has ended."""
        look = self.next()
        self.assertIsNotNone(look)
        with self.store.transaction() as db:
            for task in self.about(look):
                self.tasks.put(db, task, "yours", self.clock.now)
            db.execute("UPDATE looks SET how = 'stored', ended = ? WHERE id = ?",
                       (self.clock.now, look))

    def test_the_day_is_that_of_the_job(self):
        """Six looks at a chat before midnight by the job's clock leave none until then, whatever
        day it is anywhere else."""
        self.store.job_settings.change("acme", {"zone": "Asia/Tokyo"}, "command")
        midnight = 1_798_124_400.0      # 15:00 by UTC
        self.assertEqual((midnight + 9 * HOUR) % DAY, 0)
        self.clock.now = midnight - 10
        self.there()
        for number in range(6):
            self.asks(f"What about shelf number {number}?")
            self.looked()
        self.asks()
        self.clock.now = midnight - 1
        self.due(False)
        self.clock.now = midnight
        self.due()

    def test_a_job_has_its_twenty_looks(self):
        for number in range(20):
            self.asks(chat=f"19:{number}@thread.v2")
            self.looked()
        self.asks()
        self.due(False)
        self.assertEqual(self.store.job_settings.all("acme")["looks"], 20)

    def test_what_was_written_in_a_chat_with_the_agent_is_no_look_of_the_day(self):
        with self.store.transaction() as db:
            for _ in range(20):
                db.execute("INSERT INTO looks (job, source, conversation, tasks, why, asked_at, "
                           "tries, ended, how) VALUES ('acme', 'teams', ?, '[]', 'chat', ?, 1, ?, "
                           "'stored')", (CHAT, self.clock.now, self.clock.now))
        self.asks()
        self.due()

    def test_two_looks_are_at_work_at_once_and_a_third_waits(self):
        chats = [f"19:{number}@thread.v2" for number in range(3)]
        for chat in chats:
            self.asks(chat=chat)
        first = self.next()
        self.due()
        self.due(False)
        self.looks.not_made("acme", first)
        self.due()

    def test_a_chat_has_one_look_at_a_time(self):
        self.asks()
        self.due()
        more = self.asks("And the second one?")
        self.due(False)
        self.assertEqual(self.states(more), ["new"])

    def test_a_look_from_before_midnight_is_still_at_work_after_it(self):
        self.clock.now = 1_798_156_800.0 - MINUTE
        self.assertEqual((self.clock.now + MINUTE) % DAY, 0)
        self.there()
        self.asks()
        self.due()
        self.clock.now += 2 * MINUTE
        self.asks("And the second one?")
        self.due(False)

    def test_a_task_that_somebody_has_or_that_was_set_aside_is_looked_at_by_nobody(self):
        """And no message that is part of another one brings a look of its own."""
        thanks, his, taken = (self.asks(text, chat=f"19:{text[:3]}@thread.v2") for text in (
            "Thanks!", "Who has the key?", "Is the door shut?"))
        part = self.asks(ago=2 * MINUTE, chat=OTHER_CHAT)
        self.tasks.mine("acme", his)
        self.tasks.card("acme", taken, "card-1", "working")
        self.store._connection.execute("UPDATE tasks SET part_of = ? WHERE id = ?", (his, part))
        self.assertEqual(self.states(thanks, his, taken, part),
                         ["aside", "yours", "working", "new"])
        self.due(False)


class GivenBack(LooksCase):
    def test_a_look_that_was_not_made_into_a_run_is_as_if_it_had_not_been(self):
        task = self.asks()
        look = self.next()
        self.looks.not_made("acme", look)
        self.assertEqual((self.rows(), self.states(task)), ([], ["new"]))
        again = self.next()
        self.assertEqual(self.about(again), [task])
        self.assertGreater(again, look, "a run that began after all can store nothing")

    def test_what_he_did_meanwhile_stays_done(self):
        task, other = self.asks(ago=80), self.asks("Is the door shut?", 70)
        look = self.next()
        self.tasks.mine("acme", task)
        self.looks.not_made("acme", look)
        self.assertEqual(self.states(task, other), ["yours", "new"])

    def test_only_a_look_of_this_job_that_is_at_work_is_given_back(self):
        self.asks()
        look = self.next()
        before = self.rows()
        for job, number in (("globex", look), ("acme", look + 1), ("acme", 0), ("acme", -1),
                            ("acme", 2 ** 70)):
            self.looks.not_made(job, number)
            self.assertEqual(self.rows(), before)
        with self.store.transaction() as db:
            db.execute("UPDATE looks SET how = 'stored', ended = 1")
        self.looks.not_made("acme", look)
        self.assertEqual(len(self.rows()), 1)


class Told(LooksCase):
    """`tell` is what somebody else fills. What it gives is handed on as it is and noted."""

    def setUp(self):
        super().setUp()
        self.asks()
        self.look = self.next()
        self.asks(chat=OTHER_CHAT)
        self.other = self.next()

    def telling(self, *given):
        found = mock.patch.object(looks, "_to_tell", side_effect=list(given))
        self.addCleanup(found.stop)
        return found.start()

    def told(self):
        return self.rows("told", "told_at", "tells")

    def test_nothing_is_told_by_this_version(self):
        self.assertEqual(self.looks.next("acme", True, self.clock.now), NOTHING)

    def test_what_is_to_be_told_is_handed_on_as_it_is_and_noted(self):
        given = {"looks": [self.look], "text": "acme, task 1.", "exact": ["No."], "more": 1}
        asked = self.telling(given)
        self.assertEqual(self.looks.next("acme", True, self.clock.now),
                         {"look": None, "tell": {"looks": [self.look], "text": "acme, task 1.",
                                                 "exact": ["No."], "more": 1}})
        asked.assert_called_once_with(self.store, "acme", self.clock.now)
        self.assertEqual(self.told(), [("given", self.clock.now, 1), (None, None, 0)])

    def test_who_has_no_place_to_send_to_is_told_nothing(self):
        asked = self.telling()
        self.next(tells=False)
        asked.assert_not_called()

    def test_a_message_can_be_about_no_look(self):
        self.telling({"looks": [], "text": "acme: Teams asks you to sign in."})
        self.assertEqual(self.looks.next("acme", True, self.clock.now)["tell"]["looks"], [])
        self.assertEqual(self.told(), [(None, None, 0)] * 2)

    def test_a_look_that_is_handed_out_now_is_at_work_when_the_message_is_chosen(self):
        """A message waits for the looks that are at work, so that one message has them all."""
        self.looks.not_made("acme", self.other)
        seen = []
        with mock.patch.object(looks, "_to_tell", side_effect=lambda *_: seen.extend(
                row for row in self.rows("began"))):
            self.assertIsNotNone(self.next(tells=True))
        self.assertEqual(len(seen), 2)

    def test_it_is_reported_as_sent_or_not(self):
        given = {"looks": [self.look, self.other], "text": "acme: 2 tasks are yours."}
        self.telling(given, given)
        at = self.clock.now
        self.next(tells=True)
        self.clock.now += 5
        with self.assertLogs("jobos.server", "WARNING") as logged:
            self.looks.told("acme", [self.look, self.other], self.clock.now, "2")
        self.assertEqual(self.told(), [("failed", at + 5, 1)] * 2)
        self.assertEqual(len(logged.output), 1)
        self.assertIn(f"looks {self.look}, {self.other} of acme was not sent: 2", logged.output[0])
        self.next(tells=True)
        self.clock.now += 5
        with self.assertNoLogs("jobos.server", "WARNING"):
            self.looks.told("acme", [self.look, self.other], self.clock.now)
        self.assertEqual(self.told(), [("sent", at + 10, 2)] * 2)

    def test_a_report_of_what_was_not_handed_out_changes_nothing(self):
        self.telling({"looks": [self.look], "text": "acme, task 1."})
        self.next(tells=True)
        before = self.rows()
        with self.assertNoLogs("jobos.server", "WARNING"):
            for job, numbers in (("globex", [self.look]), ("acme", [self.other]), ("acme", []),
                                 ("acme", [99, 0, -1, 2 ** 70])):
                self.looks.told(job, numbers, self.clock.now)
                self.looks.told(job, numbers, self.clock.now, "1")
        self.assertEqual(self.rows(), before)

    def test_what_a_program_ended_with_reaches_the_log_only_as_a_word(self):
        """A text there could hold what somebody wrote."""
        self.telling(*[{"looks": [self.look], "text": "acme, task 1."}] * 3)
        for why, said in (("no end within 60 seconds", "no end within 60 seconds"),
                          ("Ben: call me\n", "something else"), ("x" * 41, "something else")):
            self.next(tells=True)
            with self.subTest(why=why), self.assertLogs("jobos.server", "WARNING") as logged:
                self.looks.told("acme", [self.look], self.clock.now, why)
                self.assertTrue(logged.output[0].endswith(f"was not sent: {said}"))


class LastQuestion(LooksCase):
    """When an agent asked last is known to a command as well, which opens the records itself."""

    def kept(self):
        found = self.store._one("SELECT value FROM meta WHERE key = 'looks_asked:acme'")
        return json.loads(found[0])

    def test_it_is_written_once_a_minute_at_the_most(self):
        began = self.clock.now = self.clock.now + 100
        self.next()
        for seconds, kept in ((20, 0), (59, 0), (60, 60), (119, 60), (120, 120)):
            self.clock.now = began + seconds
            self.next()
            self.assertEqual(self.kept(), {"at": began + kept, "tells": None}, seconds)

    def test_an_agent_that_can_send_a_message_is_known_beside_one_that_cannot(self):
        began = self.clock.now = self.clock.now + 100
        self.next()
        self.clock.now += 10
        self.next(tells=True)
        self.assertEqual(self.kept(), {"at": began + 10, "tells": began + 10})
        self.clock.now = began + 75
        self.next()
        self.assertEqual(self.kept(), {"at": began + 75, "tells": began + 10})
        self.next(tells=True)
        self.assertEqual(self.kept(), {"at": began + 75, "tells": began + 75})

    def test_who_tells_the_person_by_what_the_agent_says_of_itself(self):
        """`here` holds from the first question on, and a message only once nobody says `here` any
        more, so that no word of a chat goes out against the choice of the person."""
        self.assertEqual(self.looks.told_by("globex"), "here", "nobody has asked there")
        for seconds, tells, by in ((0, False, "bot"), (20, None, "here"), (20, False, "here"),
                                   (60, False, "here"), (90, False, "bot"), (20, True, "agent"),
                                   (20, False, "agent"), (150, False, "bot"), (20, None, "here")):
            self.clock.now += seconds
            self.looks.next("acme", tells, self.clock.now)
            self.assertEqual(self.looks.told_by("acme"), by, (seconds, tells))
        self.clock.now += 12 * HOUR
        self.assertEqual(self.looks.told_by("acme"), "here", "nobody asks over night")

    def test_what_it_says_of_itself_is_written_once_a_minute_too(self):
        for tells, word in ((False, "bot"), (None, "here")):
            began = self.clock.now = self.clock.now + 100
            for seconds, kept in ((0, 0), (59, 0), (60, 60)):
                self.clock.now = began + seconds
                self.looks.next("acme", tells, self.clock.now)
                [found] = self.store._one("SELECT value FROM meta WHERE key = 'looks_unsent:acme'")
                self.assertEqual(json.loads(found)[word], began + kept)

    def test_a_clock_that_was_put_back_is_written_down_at_once(self):
        self.next()
        self.clock.now -= HOUR
        self.next()
        self.assertEqual(self.kept()["at"], self.clock.now)


class TheRequest(Served):
    def test_the_answers(self):
        self.assertEqual(self.asked(tells=True), NOTHING)
        task = self.asks()
        found = self.asked(tells=True)
        self.assertEqual((self.about(found["look"]), found["tell"]), ([task], None))
        self.assertEqual(self.asked(not_made=found["look"]), NOTHING)
        self.assertEqual((self.rows(), self.states(task)), ([], ["new"]))
        look = self.asked()["look"]
        for word, told, more in (("told", "sent", {}), ("not_told", "failed", {"why": "2"})):
            body = {word: [look], **more}
            self.store._connection.execute("UPDATE looks SET told = 'given'")
            with self.assertLogs("jobos.server", "INFO"):
                self.assertEqual(self.asked(**body), NOTHING)
            self.assertEqual(self.rows("told", "told_at"), [(told, self.clock.now)])

    def test_an_agent_without_a_place_says_whether_a_message_is_wanted(self):
        for body, by in (({"tells": False}, "bot"), ({}, "here"), ({"tells": True}, "agent")):
            self.asked(**body)
            self.assertEqual(self.looks.told_by("acme"), by, body)

    def test_who_may_ask_and_what(self):
        key = self.service.page.exchange(self.service.page.ticket())
        for token, status, word in ((None, 401, "unauthorized"), (key, 403, "page_reads"),
                                    ("wrong", 401, "unauthorized")):
            found, answer = self.ask("POST", NEXT, {}, token)
            self.assertEqual((found, answer["error"]), (status, word))
        before = [tuple(row) for row in self.store._all("SELECT * FROM meta")]
        for body in ({"wrong": 1}, {"tells": 1}, {"tells": None}, {"tells": True, "told": [1]},
                     {"not_made": "1"}, {"not_made": True}, {"told": 1}, {"told": ["1"]},
                     {"told": [True]}, {"not_told": [1]}, {"why": "2"}, {"told": [1], "why": "2"},
                     {"not_told": [1], "why": 2}, {"not_told": 1, "why": "2"}):
            with self.subTest(body=body):
                status, answer = self.ask("POST", NEXT, body)
                self.assertEqual((status, answer["error"]), (400, "bad_request"))
        self.assertEqual([tuple(row) for row in self.store._all("SELECT * FROM meta")], before)
        self.assertEqual(self.ask("POST", NEXT.replace("acme", "none"), {})[1]["error"], "no_job")
        self.assertEqual(self.ask("GET", NEXT)[0], 404)

    def test_a_question_that_hands_out_nothing_leaves_the_log_and_the_records_alone(self):
        """An agent asks many times a minute."""
        def proven():
            path = f"/v1/owner/proof?nonce={secrets.token_hex(16)}"
            self.assertEqual(self.ask("GET", path, token=None)[0], 200)

        def kept():
            self.store.settle()
            return self.store.path.read_bytes()

        self.asked(tells=True)
        before = kept()
        with self.assertNoLogs("jobos.server", "DEBUG"):
            proven()
            self.assertEqual(self.asked(tells=True), NOTHING)
        log = self.store.path.with_name(self.store.path.name + "-wal")
        self.assertEqual(log.stat().st_size, 0)
        self.assertEqual(kept(), before)
        self.asks()
        given = {"looks": [], "text": "acme: Teams asks you to sign in."}
        for tell, look in ((None, True), (given, False)):
            with mock.patch.object(looks, "_to_tell", return_value=tell), \
                    self.assertLogs("jobos.server", "INFO") as written:
                self.assertEqual(self.asked(tells=True)["look"] is not None, look)
                self.asked(not_made=99)
                proven()
            self.assertEqual([line.count(f"POST {NEXT}") for line in written.output], [1, 1])

    def test_a_question_of_the_page_and_of_a_reader_finds_what_is_handed_out(self):
        """The reader is told to read a chat first at which an agent looks."""
        self.tasks.file("acme", "c_1", delivery(read(said(self.stamp(80)))))
        self.assertEqual(self.tasks.plan("acme", "teams")["force"], [])
        self.asked()
        self.assertEqual(self.tasks.plan("acme", "teams")["force"], [CHAT])
        self.deliver(own(int(self.clock.now * 1000) - SINCE, "Yes, they do."))
        self.assertEqual(self.tasks.plan("acme", "teams")["force"], [])


if __name__ == "__main__":
    unittest.main()
