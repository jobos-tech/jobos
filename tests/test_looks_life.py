"""What a look is given, what it stores and how it ends (`jobos.server.looks`), and that nothing of
it goes over what the person did meanwhile."""

import json
import unittest
from unittest import mock

from jobos.server import drafts, forgetting, looks, rests
from tests.looks_case import HOUR, MINUTE, LooksCase, Served
from tests.replies_case import ASKED, REPLY
from tests.test_server_tasks import CHAT, OTHER_CHAT, SINCE, own, said

TRY = looks.NUMBERS.try_seconds
LOOKS = "/v1/owner/jobs/acme/looks"
SETTLE = "/v1/owner/jobs/acme/tasks/settle"
ENDS = ("how", "ended", "tries", "went_on", "refused")


class Given(LooksCase):
    """What whoever is at work on a look is given."""

    def test_it_is_what_was_asked_with_the_talk_around_it(self):
        self.asks("Thanks!", 5 * MINUTE)
        look, task = self.at_work()
        given = self.given(look)
        self.assertEqual(set(given), {"tasks", "said", "word", "open", "known", "style", "changed",
                                      "person", "job", "chat", "clock"})
        self.assertEqual([(one["number"], one["text"]) for one in given["tasks"]], [(task, ASKED)])
        self.assertEqual([one["text"] for one in given["said"]], ["Thanks!"])
        self.assertIsNone(given["word"])

    def test_the_records_keep_what_it_was_given(self):
        look, task = self.at_work()
        [(seen,)] = self.rows("seen")
        self.assertEqual(seen, self.for_chat(task)["seen"])
        self.deliver(said(self.stamp(1), "Thanks!"))
        self.assertEqual(self.rows("seen"), [(seen,)])
        self.given(look)
        self.assertEqual(self.rows("seen"), [(self.for_chat(task)["seen"],)])

    def test_what_was_asked_there_since_belongs_to_it_and_nothing_else_does(self):
        first = self.asks()
        look = self.next()
        self.store._connection.execute("UPDATE tasks SET filed_at = filed_at - ?", (100 * HOUR,))
        old = self.asks("And who counts them?", 30)
        self.store._connection.execute("UPDATE tasks SET filed_at = filed_at - ? WHERE id = ?",
                                       (100 * HOUR, old))
        since = self.asks("And the south ones?", 1)
        short = self.asks("Thanks!", 1)
        other = self.asks(ago=1, chat=OTHER_CHAT)
        self.assertEqual([one["number"] for one in self.given(look)["tasks"]], [first, since])
        self.assertEqual(self.about(look), [first, since])
        self.assertEqual(self.states(first, since, old, short, other),
                         ["working", "working", "new", "aside", "new"])

    def test_all_of_it_has_room_for_the_words_with_which_a_reply_was_sent_back(self):
        look, task = self.at_work("Is it " + "so " * 1800 + "?")
        for number in range(80):
            self.deliver(said(self.stamp(5), f"{number} " + "word " * 100, context=True))
        self.settle(task, writer="mcp", text="y" * 1500)
        self.store._connection.execute("UPDATE drafts SET back = ?", ("shorter " * 180,))
        self.store._connection.execute("UPDATE looks SET how = NULL, tasks = ?",
                                       (json.dumps([task]),))
        self.store._connection.execute("UPDATE tasks SET state = 'working'")
        with mock.patch.object(rests, "MOST", 8000):
            given = self.given(look)
        self.assertEqual(given["word"], {"word": "shorter " * 180, "text": "y" * 1500})
        size = len(json.dumps(given, ensure_ascii=False))
        self.assertTrue(7000 < size <= 8000, size)

    def test_a_look_that_is_none_or_is_over_is_given_nothing(self):
        look, task = self.at_work()
        for number, job in ((look + 1, "acme"), (0, "acme"), (-look, "acme"), (2 ** 70, "acme"),
                            (look, "globex")):
            self.refused(404, "no_look", self.given, number, job)
        self.clock.now += TRY - 1
        self.given(look)
        self.clock.now += 1
        for how in (None, "stored"):
            refused = self.refused(409, "closed", self.given, look)
            self.assertEqual(str(refused), "This look is over: something else came of its tasks, "
                                           "or its time was up.")
            self.store._connection.execute("UPDATE looks SET how = ?, began = ?",
                                           (how or "stored", self.clock.now))


class Stored(LooksCase):
    """What a look stores."""

    def test_a_reply_awaits_the_person_and_the_look_has_ended(self):
        look, task = self.at_work()
        self.clock.now += 40
        self.assertEqual(self.stores(look, task, what="whether the count has the returns"),
                         {"stored": [task], "left": [], "comes": None, "to_send": None})
        self.assertEqual(self.states(task), ["ready"])
        [draft] = self.store._all("SELECT * FROM drafts")
        self.assertEqual((draft["text"], draft["writer"], draft["look"], draft["read"]),
                         (REPLY, "look", look, self.for_chat(task)["seen"].partition(".")[0]))
        self.assertEqual(self.rows("tasks", *ENDS),
                         [(json.dumps([task]), "stored", self.clock.now, 1, 0, "")])

    def test_it_ends_when_something_is_stored_for_each_of_its_tasks(self):
        look, first, second, third = self.at_work(ASKED, "And the south ones?", "Who counts them?")
        self.assertEqual(self.stores(look, second)["left"], [first, third])
        self.assertEqual(self.stores(look, first, outcome="missing", text="the date")["left"],
                         [third])
        self.assertEqual(self.rows("how", "ended"), [(None, None)])
        self.assertEqual(self.stores(look, third, outcome="to_do", to_do="count them")["left"], [])
        self.assertEqual(self.states(first, second, third), ["yours", "ready", "yours"])
        self.assertEqual(self.rows("how", "tasks"),
                         [("stored", json.dumps([first, second, third]))])

    def test_a_reply_that_is_ready_before_its_end_has_a_row_of_its_own(self):
        """Nobody is at work on it, and it is no look of the day."""
        row = "why", "tasks", "how", "tries", "asked_at", "began", "ended", "told", "tells"
        look, first, second, third, last = self.at_work(ASKED, "And the south ones?",
                                                        "Who counts them?", "When?")
        used = self.looks.today("acme", self.clock.now)["used"]
        self.stores(look, second, outcome="missing", text="the date")
        self.assertEqual(self.rows(*row, ahead=True), [])
        self.clock.now += MINUTE
        self.stores(look, first, third)
        self.assertEqual(self.rows(*row, ahead=True), [
            ("rule", json.dumps([first, third]), "stored", 0, *[self.clock.now] * 3, None, 0)])
        self.assertEqual({row["look"] for row in self.store._all("SELECT look FROM drafts")},
                         {look})
        self.assertEqual(self.looks.today("acme", self.clock.now)["used"], used)
        self.stores(look, last)
        self.assertEqual((len(self.rows(ahead=True)), self.rows("how")), (1, [("stored",)]))

    def test_that_of_a_look_that_the_person_asked_for_says_so(self):
        first, second = self.asks(), self.asks("And the south ones?")
        self.tasks.mine("acme", first)
        drafts.ask(self.store, "acme", first, None, self.clock.now, "page")
        look = self.next()
        self.given(look)
        self.assertEqual(self.about(look), [first, second])
        self.stores(look, first)
        self.assertEqual(self.rows("why", ahead=True), [("asked",)])

    def test_one_reply_to_all_of_them_is_one_result(self):
        look, first, second = self.at_work(ASKED, "And the south ones?")
        self.assertEqual(self.stores(look, first, second),
                         {"stored": [first, second], "left": [], "comes": None, "to_send": None})
        self.assertEqual((self.rows("how"), self.rows(ahead=True)), ([("stored",)], []))

    def test_what_needs_no_reply_is_set_aside_and_not_closed(self):
        """Nobody watched the run that says so. One click brings the task back."""
        look, task = self.at_work()
        before = self.lines()
        self.stores(look, task, outcome="nothing", text="Cid Sample has answered.")
        kept = self.tasks.task("acme", task)
        self.assertEqual((kept["state"], kept["why"], kept["note"]),
                         ("aside", "no_reply", "Cid Sample has answered."))
        self.assertEqual((self.lines(), self.rows("how")), (before, [("stored",)]))

    def test_it_stores_nothing_else(self):
        look, task = self.at_work()
        for outcome in ("waiting", "taken", "done", "open"):
            self.refused(403, "not_here", self.stores, look, task, outcome=outcome)

    def test_a_task_that_is_none_of_its_own_is_refused(self):
        look, first, second = self.at_work(ASKED, "And the south ones?")
        other = self.asks(chat=OTHER_CHAT)
        self.stores(look, first)
        for task in (first, other):
            refused = self.refused(409, "not_yours", self.stores, look, task)
            self.assertEqual(str(refused), f"Task {task} is none of those that this look still has "
                                           "to settle.")
        self.refused(404, "no_look", self.stores, look + 9, second)
        self.refused(404, "no_look", self.stores, look, self.asks(job="globex"), job="globex")
        self.refused(404, "no_look", self.stores, 2 ** 70, second)

    def test_what_is_the_same_is_open_with_whoever_asks(self):
        promised = self.asks("Please count the south ones.", 9 * MINUTE, chat=OTHER_CHAT)
        theirs = self.asks("Where is the key?", 9 * MINUTE, chat="19:ghi@thread.v2",
                           author="Ada Example")
        for task in (promised, theirs):
            self.tasks.mine("acme", task)
        look, task = self.at_work()
        refused = self.refused(409, "not_yours", self.stores, look, task, same_as=theirs)
        self.assertEqual(str(refused), f"Task {theirs} is not open with anybody who asks something "
                                       "in this look.")
        with self.store.transaction() as db:
            self.tasks.put(db, theirs, "waiting", self.clock.now, whom="Ben Sample")
        self.stores(look, task, same_as=theirs)
        self.assertEqual([part["id"] for part in self.tasks.task("acme", task)["parts"]], [theirs])
        self.clock.now += MINUTE
        look, task = self.at_work("And how many are they?")
        self.tasks.close("acme", promised, "done")
        self.refused(409, "not_yours", self.stores, look, task, same_as=promised)

    def test_once_it_has_ended_it_stores_nothing_more(self):
        """Also where its task is with an agent again."""
        look, task = self.at_work()
        self.stores(look, task)
        self.settle(task, outcome="taken")
        self.refused(409, "not_yours", self.stores, look, task)

    def test_no_word_of_the_person_is_taken_from_it(self):
        """What it says of the reply before is not what they said."""
        look, first, second = self.at_work(ASKED, "And the south ones?")
        self.stores(look, first)
        self.stores(look, second, word="x" * 2000)
        self.assertEqual([row["back"] for row in self.store._all("SELECT back FROM drafts")],
                         ["", ""])

    def test_one_that_was_given_nothing_stores_nothing(self):
        task = self.asks()
        look = self.next()
        for outcome, more in (("reply", {"seen": str(SINCE)}), ("nothing", {})):
            refused = self.refused(400, "bad_request", self.stores, look, task, outcome=outcome,
                                   **more)
            self.assertEqual(str(refused), "This look was not given its conversation yet.")

    def test_the_word_of_the_last_refusal_is_kept(self):
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        look, task = self.at_work()
        self.refused(400, "too_long", self.stores, look, task, text="x" * 1501)
        self.assertEqual(self.rows(*ENDS), [(None, None, 1, 0, "too_long")])
        self.refused(400, "not_there", self.stores, look, task, rests_on=[
            {"from": "chat", "quote": "that nobody ever wrote"}])
        self.assertEqual(self.rows("refused"), [("not_there",)])
        self.refused(404, "no_look", self.stores, look, self.asks(job="globex"), job="globex")
        self.stores(look, task)
        self.refused(409, "not_yours", self.stores, look, task)
        self.assertEqual(self.rows("refused"), [("not_there",)], "it has ended")

    def test_only_a_run_of_the_look_says_so(self):
        look, task = self.at_work()
        body = {"tasks": [task], "outcome": "nothing", "writer": "look", "look": look}
        for more in ({"writer": "chat"}, {"writer": "pass"}, {"look": None}, {"look": str(look)}):
            with self.assertRaises(drafts.Refused):
                self.sent({**body, **more})
        self.assertEqual(self.states(task), ["working"])


class WentOn(LooksCase):
    """Somebody writes in the conversation while a look is at work."""

    def went_on(self, *args, **more):
        with self.assertRaises(drafts.Refused) as caught:
            self.stores(*args, **more)
        self.assertEqual((caught.exception.status, caught.exception.code), (409, "went_on"))
        return caught.exception

    def test_a_result_is_refused_once_and_then_taken_as_it_is(self):
        """A group that never rests would have no reply otherwise."""
        for outcome, more in (("reply", {}), ("nothing", {}), ("missing", {"text": "the date"})):
            with self.subTest(outcome=outcome):
                look, task = self.at_work(f"{ASKED} {outcome}")
                self.deliver(said(self.stamp(2), "Good."))
                refused = self.went_on(look, task, outcome=outcome, **more)
                self.assertEqual(str(refused), "The conversation went on meanwhile. What came "
                                               "since stands under `said`.")
                self.assertEqual(([one["text"] for one in refused.more["said"]],
                                  "tasks" in refused.more), (["Good."], False))
                [*_, (went_on, code, seen)] = self.rows("went_on", "refused", "seen")
                self.assertEqual((went_on, code, seen), (1, "went_on", refused.more["seen"]))
                self.deliver(said(self.stamp(1), "Fine."))
                self.assertEqual(self.stores(look, task, outcome=outcome, **more)["left"], [])
                self.clock.now += 11 * MINUTE
                self.there()
        [draft] = self.store._all("SELECT read FROM drafts")
        [(seen,), *_] = self.rows("seen")
        self.assertEqual(draft["read"], seen.partition(".")[0], "it had not read what came last")

    def test_what_was_asked_meanwhile_belongs_to_it_from_then_on(self):
        look, first = self.at_work()
        self.deliver(said(self.stamp(2), "Good."))
        second = self.asks("And the south ones?", 1)
        refused = self.went_on(look, first)
        self.assertEqual(str(refused), "The conversation went on meanwhile. What came since stands "
                                       "under `said` and, where it is for the person, under "
                                       "`tasks`: this look settles that as well.")
        self.assertEqual(([(one["number"], one["text"]) for one in refused.more["tasks"]],
                          [one["text"] for one in refused.more["said"]]),
                         ([(second, "And the south ones?")], ["Good."]))
        self.assertEqual((self.about(look), self.states(first, second)),
                         ([first, second], ["working"] * 2))
        self.assertEqual(self.stores(look, first)["left"], [second])
        self.assertIsNone(self.next(), "no other look at the same chat")

    def test_after_an_edit_it_is_given_all_of_it_anew(self):
        stamp = self.stamp(5 * MINUTE)
        self.deliver(said(stamp, "Thanks!"))
        look, task = self.at_work()
        self.deliver(said(stamp, "Thank you!"))
        refused = self.went_on(look, task)
        self.assertEqual(([one["number"] for one in refused.more["tasks"]],
                          [one["text"] for one in refused.more["said"]]),
                         ([task], ["Thank you!"]))
        self.assertEqual(self.stores(look, task)["left"], [])

    def test_one_that_is_over_by_then_is_told_so(self):
        look, task = self.at_work()
        self.clock.now += TRY
        self.deliver(said(self.stamp(1), "Good."))
        with self.assertRaises(drafts.Refused) as caught:
            self.stores(look, task)
        self.assertEqual(caught.exception.code, "closed")
        self.assertEqual(self.rows("went_on"), [(0,)])


class Overtaken(LooksCase):
    """The person was faster, or somebody at their word was."""

    def ways(self):
        """What can be done with a task meanwhile, each with the state in which the task is then."""
        def quotes(task):
            self.writes("Yes.", 1, quote=self.tasks.task("acme", task)["asked"]["text"])

        def forgets(task):
            forgetting.forget_words(self.store, "acme", task, self.clock.now, "command")

        def edits(task):
            self.deliver(said(int(self.tasks.task("acme", task)["message"]) - SINCE, "In May?"))

        def deletes(task):
            self.deliver(said(int(self.tasks.task("acme", task)["message"]) - SINCE, "",
                              gone=True))

        return {
            "answers": (quotes, "closed"), "writes there": (lambda task: self.writes(ago=1),
                                                            "aside"),
            "closes it": (lambda task: self.tasks.close("acme", task, "dismissed"), "closed"),
            "takes it": (lambda task: self.tasks.mine("acme", task), "yours"),
            "waits": (lambda task: drafts.wait(self.store, "acme", task, "Ada Example",
                                               self.clock.now, "command"), "waiting"),
            "forgets its replies": (forgets, "yours"),
            "has an agent write": (lambda task: self.settle(task), "ready"),
            "works on it with an agent": (lambda task: self.settle(task, outcome="taken"),
                                          "working"),
            "has a pass draft": (lambda task: self.tasks.draft("acme", task, "Yes."), "ready"),
            "puts it on a card": (lambda task: self.tasks.card("acme", task, "c1", "working"),
                                  "working"),
            "edits": (edits, "closed"), "deletes": (deletes, "closed")}

    def test_nothing_of_a_look_goes_over_what_was_done_meanwhile(self):
        self.looks.numbers = looks.Numbers(each=99)
        for name in self.ways():
            with self.subTest(name):
                look, task = self.at_work(f"{ASKED} He {name}.")
                self.store._connection.execute("UPDATE tasks SET what = 'the count' WHERE id = ?",
                                               (task,))
                do, state = self.ways()[name]
                do(task)
                self.assertEqual(self.states(task), [state])
                [ended] = [row for row in self.rows() if row["id"] == look]
                self.assertEqual((ended["tasks"], ended["how"], ended["ended"]),
                                 ("[]", "overtaken", self.clock.now))
                self.refused(409, "closed" if state in ("aside", "closed") else "not_yours",
                             self.stores, look, task, text="No.")
                self.clock.now += HOUR
                self.there()
                for left in self.tasks.tasks("acme", "open"):
                    self.tasks.close("acme", left["id"], "done")

    def test_the_rest_of_its_tasks_stays_with_it(self):
        look, first, second = self.at_work(ASKED, "And the south ones?")
        self.tasks.mine("acme", first)
        self.assertEqual((self.about(look), self.rows("how")), ([second], [(None,)]))
        self.assertEqual(self.stores(look, second)["left"], [])
        self.assertEqual(self.rows("how"), [("stored",)])

    def test_where_it_has_stored_something_the_last_one_that_goes_ends_it_as_stored(self):
        look, first, second = self.at_work(ASKED, "And the south ones?")
        self.stores(look, first)
        self.tasks.mine("acme", second)
        self.assertEqual(self.rows("how", "tasks"), [("stored", json.dumps([first]))])
        self.assertEqual(self.states(first), ["ready"])

    def test_a_reply_to_another_chat_ends_no_look(self):
        look, _ = self.at_work()
        other = self.asks(chat=OTHER_CHAT)
        self.tasks.mine("acme", other)
        self.assertEqual(self.rows("how"), [(None,)])

    def test_a_part_goes_with_the_task_that_leads_it(self):
        first, second = self.asks(ago=5 * MINUTE), self.asks("And the south ones?", 90)
        self.settle(first, second, writer="package")
        with self.store.transaction() as db:
            self.tasks.put(db, first, "new", self.clock.now)
        look = self.next()
        self.assertEqual((self.about(look), self.states(first, second)),
                         ([first, second], ["working"] * 2))
        self.tasks.mine("acme", first)
        self.assertEqual((self.states(second), self.rows("how")), (["yours"], [("overtaken",)]))

    def test_a_message_that_comes_back_waits_for_another_look(self):
        """A page that was slow showed nothing of it for a moment."""
        look, task = self.at_work()
        number = int(self.tasks.task("acme", task)["message"]) - SINCE
        self.deliver(said(number, "", gone=True))
        self.deliver(said(number, ASKED))
        self.assertEqual((self.states(task), self.rows("how")), (["new"], [("overtaken",)]))
        self.assertEqual(self.next(), look + 1)

    def test_one_that_an_agent_in_a_chat_has_comes_back_as_it_was(self):
        """No look had it, so nothing is over."""
        task = self.asks()
        self.settle(task, outcome="taken")
        number = int(self.tasks.task("acme", task)["message"]) - SINCE
        self.deliver(said(number, "", gone=True))
        self.deliver(said(number, ASKED))
        self.assertEqual(self.states(task), ["working"])


class Tries(LooksCase):
    """A look that comes back with nothing."""

    def test_after_ten_minutes_it_is_handed_out_once_more_and_then_given_up(self):
        look, first = self.at_work()
        self.later(TRY - 1)
        second = self.asks("And the south ones?")
        self.assertIsNone(self.next())
        self.later(1)
        self.assertEqual(self.next(), look, "under its number, with what was asked meanwhile")
        self.assertEqual((self.about(look), self.rows("tries", "began", "how")),
                         ([first, second], [(2, self.clock.now, None)]))
        self.assertEqual(self.states(first, second), ["working"] * 2)
        self.given(look)
        self.later(TRY)
        self.assertIsNone(self.next())
        self.assertEqual(self.rows("how", "ended", "tries"), [("given_up", self.clock.now, 2)])
        self.assertEqual(self.states(first, second), ["yours"] * 2)
        self.later(HOUR)
        self.assertIsNone(self.next(), "nobody looks at them by itself any more")
        self.assertEqual(len(self.rows()), 1)

    def test_the_rule_holds_back_the_second_try_as_well(self):
        look, task = self.at_work()
        self.clock.now += HOUR
        self.assertIsNone(self.next(), "the person has left")
        self.assertEqual((self.states(task), self.rows("began", "tries", "how")),
                         (["new"], [(None, 1, None)]))
        self.refused(409, "closed", self.given, look)
        self.there()
        self.assertEqual(self.next(), look)

    def test_it_is_one_look_of_the_day_all_the_same(self):
        self.looks.numbers = looks.Numbers(each=1)
        look, _ = self.at_work()
        self.later(TRY)
        self.store.job_settings.change("acme", {"looks": 1}, "command")
        self.assertEqual(self.next(), look)

    def test_while_it_waits_a_question_writes_nothing(self):
        self.at_work()
        self.clock.now += HOUR
        self.next()
        before = self.store._connection.total_changes
        self.next()
        self.assertEqual(self.store._connection.total_changes, before)

    def test_one_that_was_overtaken_while_it_waited_is_over(self):
        look, task = self.at_work()
        self.clock.now += HOUR
        self.next()
        self.tasks.close("acme", task, "dismissed")
        self.assertEqual(self.rows("how"), [("overtaken",)])
        self.there()
        self.asks()
        self.assertEqual(self.next(), look + 1)

    def test_the_second_try_has_what_the_first_one_left(self):
        look, first, second = self.at_work(ASKED, "And the south ones?")
        self.stores(look, first)
        self.later(TRY)
        self.assertEqual(self.next(), look)
        self.assertEqual([one["number"] for one in self.given(look)["tasks"]], [second])
        self.assertEqual(self.states(first), ["ready"])
        self.later(TRY)
        self.assertIsNone(self.next())
        self.assertEqual((self.states(first, second), self.rows("how")),
                         (["ready", "yours"], [("given_up",)]))

    def test_a_result_that_comes_late_is_taken_until_it_is_given_up(self):
        look, first, second = self.at_work(ASKED, "And the south ones?")
        self.clock.now += HOUR
        self.assertIsNone(self.next(), "the person has left")
        self.assertEqual(self.stores(look, first)["left"], [second])
        self.assertEqual(self.states(first, second), ["ready", "new"])
        self.there()
        self.assertEqual(self.next(), look)
        self.later(TRY)
        self.assertIsNone(self.next())
        self.refused(409, "not_yours", self.stores, look, second)

    def test_one_that_could_not_be_begun_the_second_time_has_that_try_left(self):
        look, task = self.at_work()
        self.later(TRY)
        self.assertEqual(self.next(), look)
        self.looks.not_made("acme", look)
        self.assertEqual((self.rows("tries", "began", "how"), self.states(task)),
                         ([(1, None, None)], ["new"]))
        self.assertEqual(self.next(), look)
        self.assertEqual(self.rows("tries"), [(2,)])

    def test_another_chat_is_looked_at_while_one_waits(self):
        self.looks.numbers = looks.Numbers(try_seconds=100)
        self.at_work()
        self.later(100)
        self.deliver(said(self.stamp(40), "Good."))
        other = self.asks(chat=OTHER_CHAT)
        self.assertEqual(self.about(self.next()), [other], "there somebody may still be writing")
        self.assertEqual(self.rows("tries"), [(1,), (1,)])

    def test_where_no_agent_asks_any_more_the_next_delivery_says_so(self):
        """The task would be said to be with an agent for a day."""
        _, task = self.at_work()
        self.clock.now += TRY - 1
        self.looks.over("acme")
        self.assertEqual(self.states(task), ["working"])
        self.clock.now += 1
        self.looks.over("globex")
        self.assertEqual(self.states(task), ["working"])
        self.looks.over("acme")
        self.assertEqual(self.states(task), ["new"])


class Asked(Served):
    """The requests of the agent."""

    def test_a_look_from_the_question_to_the_reply(self):
        task = self.asks()
        look = self.asked()["look"]
        status, given = self.ask("GET", f"{LOOKS}/{look}")
        self.assertEqual((status, [one["number"] for one in given["tasks"]]), (200, [task]))
        body = {"tasks": [task], "outcome": "reply", "text": REPLY, "writer": "look", "look": look}
        self.assertEqual(self.ask("POST", SETTLE, body),
                         (200, {"stored": [task], "left": [], "comes": None, "to_send": None}))
        status, answer = self.ask("GET", f"{LOOKS}/{look}")
        self.assertEqual((status, answer["error"]), (409, "closed"))

    def test_it_is_for_the_agent_alone(self):
        self.asks()
        look = self.asked()["look"]
        access = self.service.page
        key = access.exchange(access.ticket(False))
        for token, path in ((key, f"{LOOKS}/{look}"), (None, f"{LOOKS}/{look}")):
            self.assertIn(self.ask("GET", path, token=token)[0], (401, 403))
        for path in (f"{LOOKS}/{look + 1}", f"/v1/owner/jobs/globex/looks/{look}"):
            status, answer = self.ask("GET", path)
            self.assertEqual((status, answer["error"]), (404, "no_look"))
        for path in (f"{LOOKS}/x", f"{LOOKS}/{'9' * 19}", f"{LOOKS}/-1", LOOKS):
            status, answer = self.ask("GET", path)
            self.assertEqual((status, answer["error"]), (404, "not_found"))
        status, answer = self.ask("POST", f"{LOOKS}/{look}", {})
        self.assertEqual((status, answer["error"]), (404, "not_found"))
        self.assertEqual(self.rows("seen"), [("",)])

    def test_a_delivery_takes_back_a_look_whose_time_is_over(self):
        task = self.asks()
        self.asked()
        self.clock.now += TRY
        client, token = self.store.pair(self.store.invite("acme"), "studio", "linux")
        status, _ = self.ask("POST", "/v1/reader/pass", {
            "source": "teams", "since": SINCE, "self": ["User Name"], "ok": True, "error": "",
            "detail": "", "seconds": 1.0, "frames": {}, "list": [], "reads": []}, token=token)
        self.assertEqual((status, self.states(task)), (200, ["new"]))


if __name__ == "__main__":
    unittest.main()
