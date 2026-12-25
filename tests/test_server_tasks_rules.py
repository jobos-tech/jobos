"""Three rules of the records of tasks, each held where it could be broken: a moment from
the future is not taken, a conversation that cannot be read is said, and a note and the id
of a card have a length."""

import math
import unittest

from jobos.server import tasks as tasks_module
from tests import test_server_tasks as records
from tests.test_server_tasks import CHAT, OTHER_CHAT, SINCE, listed, read, said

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


class Stuck(records.TasksCase):
    """A read that failed is the turn of its conversation, so a chat whose every read fails
    is never read and never a task. The records count the reads of a conversation that
    failed in a row and keep one event when the row reaches `STUCK`."""

    def fails(self, *chats, error="not_open", **more):
        """A pass that was good and could not read these conversations of its list."""
        reads = [{"id": chat, "ok": False, "error": error} for chat in chats]
        rows = [listed(chat, index) for index, chat in enumerate(chats)]
        return self.deliver(*reads, **{"list": rows, **more})

    def stuck(self, job="acme"):
        """The conversations of the job's events of this kind, oldest first."""
        return [event["conversation"] for event in reversed(self.tasks.events(job))
                if event["kind"] == "stuck"]

    def test_three_failed_reads_in_a_row_give_one_event_and_the_fourth_none(self):
        self.assertEqual(tasks_module.STUCK, 3)
        self.fails(CHAT)
        self.fails(CHAT)
        self.assertEqual(self.tasks.events("acme"), [])
        self.clock.now += 60
        self.assertEqual(self.fails(CHAT, error="no_pane"), {"ok": True, "filed": 0, "closed": 0})
        said_once = [{"id": 1, "at": self.clock.now, "client": "c_1", "source": "teams",
                      "kind": "stuck", "conversation": CHAT, "title": "Ben Sample",
                      "error": "no_pane", "detail": ""}]
        self.assertEqual(self.tasks.events("acme"), said_once)
        for _ in range(4):
            self.clock.now += 60
            self.fails(CHAT)
        self.assertEqual(self.tasks.events("acme"), said_once, "no further event while it goes on")

    def test_a_good_read_in_between_starts_the_count_anew(self):
        self.fails(CHAT)
        self.fails(CHAT)
        self.deliver(read(said(5)))
        self.fails(CHAT)
        self.fails(CHAT)
        self.assertEqual(self.stuck(), [])
        self.fails(CHAT)
        self.assertEqual(self.stuck(), [CHAT])
        self.deliver(read(said(6), complete=False))
        for _ in range(2):
            self.fails(CHAT)
        self.assertEqual(self.stuck(), [CHAT])
        self.fails(CHAT)
        self.assertEqual(self.stuck(), [CHAT, CHAT], "a row that begins anew is said anew")

    def test_two_conversations_count_apart(self):
        self.fails(CHAT, OTHER_CHAT)
        self.fails(CHAT)
        self.fails(OTHER_CHAT)
        self.assertEqual(self.stuck(), [])
        self.deliver(read(said(5), chat=OTHER_CHAT), {"id": CHAT, "ok": False, "error": "absent"})
        self.assertEqual(self.stuck(), [CHAT], "a good read of the one ends no row of the other")
        self.fails(OTHER_CHAT)
        self.fails(OTHER_CHAT)
        self.assertEqual(self.stuck(), [CHAT])
        self.fails(OTHER_CHAT)
        self.assertEqual(self.stuck(), [CHAT, OTHER_CHAT])

    def test_two_jobs_count_apart(self):
        self.fails(CHAT, job="acme")
        self.fails(CHAT, job="acme")
        self.fails(CHAT, job="globex")
        self.fails(CHAT, job="globex")
        self.assertEqual((self.stuck("acme"), self.stuck("globex")), ([], []))
        self.fails(CHAT, job="acme")
        self.assertEqual((self.stuck("acme"), self.stuck("globex")), ([CHAT], []))
        self.deliver(read(said(5)), job="acme")
        self.fails(CHAT, job="globex")
        self.assertEqual((self.stuck("acme"), self.stuck("globex")), ([CHAT], [CHAT]))

    def test_a_read_that_was_skipped_counts_for_nothing_and_ends_no_row(self):
        for _ in range(4):
            self.deliver({"id": CHAT, "skipped": True, "ok": False, "error": "deadline"},
                         **{"list": [listed()]})
        self.assertEqual(self.stuck(), [])
        self.fails(CHAT)
        self.fails(CHAT)
        self.deliver({"id": CHAT, "skipped": True})
        self.assertEqual(self.stuck(), [])
        self.fails(CHAT)
        self.assertEqual(self.stuck(), [CHAT], "the third failure of the row, with a skip between")

    def test_the_reads_of_a_pass_that_failed_count_for_nothing_and_end_no_row(self):
        """Such a pass read nothing at all, which is the failure of the reader and is said
        as that."""
        failed = {"ok": False, "error": "failed", "detail": "3 reads failed."}
        for _ in range(4):
            self.fails(CHAT, **failed)
        self.assertEqual([event["kind"] for event in self.tasks.events("acme")], ["failing"])
        self.fails(CHAT)
        self.fails(CHAT)
        self.deliver(read(said(5)), **failed)
        self.assertEqual(self.stuck(), [])
        self.fails(CHAT)
        self.assertEqual(self.stuck(), [CHAT], "the read of a failed pass ended no row")

    def test_the_row_is_the_conversations_whichever_computer_read(self):
        self.fails(CHAT, client="c_1")
        self.fails(CHAT, client="c_1")
        self.fails(CHAT, client="c_2")
        [event] = self.tasks.events("acme")
        self.assertEqual((event["kind"], event["client"]), ("stuck", "c_2"),
                         "the event names the computer whose read was the third")

    def test_a_failed_read_of_a_conversation_that_is_not_stored_counts_for_nothing(self):
        unlisted = {"id": CHAT, "ok": False, "error": "absent"}
        for _ in range(4):
            self.deliver(unlisted)
        self.assertEqual((self.tasks.events("acme"), self.count("conversations")), ([], 0))
        self.fails(CHAT)
        self.fails(CHAT)
        self.assertEqual(self.stuck(), [], "nothing was counted before it was stored")
        self.fails(CHAT)
        self.assertEqual(self.stuck(), [CHAT])

    def test_the_event_goes_by_the_title_as_far_as_it_is_known(self):
        untitled = {"list": [listed(OTHER_CHAT, title="")]}
        for _ in range(3):
            self.deliver({"id": OTHER_CHAT, "ok": False}, **untitled)
        [event] = self.tasks.events("acme")
        self.assertEqual((event["conversation"], event["title"], event["error"]),
                         (OTHER_CHAT, "", ""), "a read that names no error has none")
        self.deliver(**{"list": [listed(OTHER_CHAT, title="Ada Example")]})
        self.assertEqual(self.tasks.events("acme")[0]["title"], "Ada Example")

    def test_the_error_of_a_read_is_text(self):
        for error in (5, None, ["not_open"], True):
            body = records.delivery({"id": CHAT, "ok": False, "error": error})
            why = self.refused("bad_request", self.tasks.file, "acme", "c_1", body)
            self.assertEqual(why, "reads[0].error must be text")
        self.assertEqual(set(self.kept().values()), {0})

    def test_the_plan_says_of_a_conversation_what_it_said_before(self):
        for _ in range(3):
            self.fails(CHAT)
        self.assertEqual(set(self.tasks.plan("acme", "teams")["known"][CHAT]),
                         {"index", "section", "unread", "age", "last"})


class Lengths(records.TasksCase):
    """A task's note and the id of its card are given with every task of the list, so each
    has a length, and a longer one is refused before anything is changed."""

    def note(self, task):
        return self.tasks.task("acme", task)["note"]

    def test_the_note_of_a_closing_has_1000_characters_at_most(self):
        self.assertEqual(tasks_module.NOTE_LIMIT, 1000)
        task = self.filed()
        why = self.refused("bad_request", self.tasks.close, "acme", task, "dismissed", "n" * 1001)
        self.assertEqual(why, "note has 1001 characters and may have 1000",
                         "how long it is, and how long it may be")
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["state"], whole["note"]), ("new", ""))
        got = self.tasks.close("acme", task, "dismissed", "n" * 1000)
        self.assertEqual((got["state"], got["note"]), ("closed", "n" * 1000))

    def test_the_note_of_a_report_about_a_card_has_1000_characters_at_most(self):
        task = self.filed()
        why = self.refused("bad_request", self.tasks.card, "acme", task, "card-1", "working",
                           "n" * 1001)
        self.assertEqual(why, "note has 1001 characters and may have 1000")
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["state"], whole["card"], whole["note"]), ("new", None, ""))
        got = self.tasks.card("acme", task, "card-1", "working", "n" * 1000)
        self.assertEqual((got["state"], got["card"], got["note"]),
                         ("working", "card-1", "n" * 1000))

    def test_the_id_of_a_card_has_100_characters_at_most(self):
        self.assertEqual(tasks_module.CARD_LIMIT, 100)
        task = self.filed()
        why = self.refused("bad_request", self.tasks.card, "acme", task, "c" * 101, "working")
        self.assertEqual(why, "card has 101 characters and may have 100")
        whole = self.tasks.task("acme", task)
        self.assertEqual((whole["state"], whole["card"]), ("new", None))
        got = self.tasks.card("acme", task, f"  {'c' * 100}\n", "working")
        self.assertEqual(got["card"], "c" * 100, "the spaces around an id are no part of it")

    def test_a_card_that_is_named_by_a_number_is_held_to_the_same_length(self):
        task = self.filed()
        why = self.refused("bad_request", self.tasks.card, "acme", task, 10 ** 100, "queued")
        self.assertEqual(why, "card has 101 characters and may have 100")
        self.assertEqual(self.tasks.card("acme", task, 10 ** 99, "queued")["card"],
                         str(10 ** 99))

    def test_a_closed_task_takes_no_longer_note_either(self):
        task = self.brought("closed")
        self.refused("bad_request", self.tasks.card, "acme", task, "card-1", "ended", "n" * 1001)
        self.refused("bad_request", self.tasks.close, "acme", task, "dismissed", "n" * 1001)
        self.assertEqual(self.note(task), "")
        self.tasks.card("acme", task, "card-1", "ended", "n" * 1000)
        self.assertEqual(self.note(task), "n" * 1000)

    def test_a_length_is_counted_in_characters_whatever_bytes_they_take(self):
        face = "\U0001f600"      # one character, four bytes as UTF-8
        task = self.filed()
        self.refused("bad_request", self.tasks.close, "acme", task, "dismissed", face * 1001)
        self.refused("bad_request", self.tasks.card, "acme", task, face * 101, "working")
        self.assertEqual(self.tasks.card("acme", task, face * 100, "working", face * 1000)["note"],
                         face * 1000)

    def test_a_request_that_is_refused_for_something_else_says_that(self):
        """What a length is checked of is text, and what is no text is said to be none."""
        task = self.filed()
        self.assertEqual(self.refused("bad_request", self.tasks.close, "acme", task,
                                      "dismissed", ["n"] * 1001), "note must be text")
        self.assertEqual(self.refused("bad_request", self.tasks.card, "acme", task,
                                      ["c"] * 101, "working"), "card must be text")
        self.assertEqual(self.refused("bad_request", self.tasks.card, "acme", task,
                                      " " * 101, "working"), "card must be the id of the card")


if __name__ == "__main__":
    unittest.main()
