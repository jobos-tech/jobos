"""The person asks for a reply to a task, or for another one than the last, and what an agent writes
in a chat with them has the row of a look (`drafts.ask`, `jobos.server.looks`)."""

import json
import unittest

from jobos.server import drafts, looks
from tests.looks_case import DAY, HOUR, MINUTE, LooksCase, Served
from tests.replies_case import ASKED, REPLY
from tests.test_server_tasks import CHAT, OTHER_CHAT, SINCE, said

TRY = looks.NUMBERS.try_seconds
TASKS = "/v1/owner/jobs/acme/tasks"


class AskedCase(LooksCase):
    """An agent asked for work just now."""

    def setUp(self):
        super().setUp()
        self.next()

    def ask_for(self, task, word=None, job="acme", way="page"):
        return drafts.ask(self.store, job, task, word, self.clock.now, way)

    def one(self, state="yours", text=ASKED, ago=20 * MINUTE, **more):
        """A task in this state, which no rule has looked at."""
        task = self.asks(text, ago, **more)
        with self.store.transaction() as db:
            self.tasks.put(db, task, state, self.clock.now)
        return task

    def ready(self, **more):
        """A task with a reply that awaits the person."""
        task = self.one("new", **more)
        self.settle(task, writer="package")
        return task

    def drafts(self, *keys):
        return [tuple(row[key] for key in keys) for row in self.store._all(
            "SELECT * FROM drafts ORDER BY id")]


class Asks(AskedCase):
    def test_a_task_is_with_the_agent_at_once_and_handed_out_next(self):
        waits = self.asks(ago=30 * MINUTE, chat=OTHER_CHAT)
        for state in ("new", "yours", "waiting", "ready", "working"):
            with self.subTest(state=state):
                task = self.one(state)
                shown = self.ask_for(task)
                self.assertEqual((shown["id"], shown["state"], shown["who"]),
                                 (task, "working", "agent"))
                look = self.next()
                self.assertEqual(self.about(look), [task])
                self.assertEqual(self.lines()[-1], ("page", "task_asked", str(task)))
                self.given(look)
                self.stores(look, task)
        self.assertEqual(self.rows("why", "tries", "how"), [("asked", 1, "stored")] * 5)
        self.assertEqual(self.about(self.next()), [waits], "what waited longer comes after it")

    def test_nothing_but_an_agent_and_its_turn_holds_it_up(self):
        """Somebody writes, the person is in that chat, was away, and the looks of the day are
        used. The task is from before the first question of an agent."""
        self.looks.numbers = looks.Numbers(each=0, at_once=1)
        task = self.one(ago=10)
        self.store._connection.execute("UPDATE tasks SET filed_at = 0")
        self.store._connection.execute("DELETE FROM segments")
        self.writes(ago=5)
        self.tasks.mine("acme", task)
        other = self.one(chat=OTHER_CHAT)
        self.ask_for(task)
        self.clock.now += 1
        self.ask_for(other)
        self.assertEqual(self.about(self.next()), [task], "the one that they asked for first")
        self.assertIsNone(self.next(), "one at once")
        self.clock.now += TRY
        self.assertEqual(self.about(self.next()), [task])

    def test_where_no_agent_asks_for_work_it_waits_for_one_as_it_is(self):
        task = self.ready()
        self.later(looks.NUMBERS.asked + 1)
        self.assertEqual(self.ask_for(task)["state"], "ready")
        self.assertEqual(self.drafts("state"), [("ready",)])
        self.assertEqual(self.rows("why", "tries", "began", "how"), [("asked", 0, None, None)])
        look = self.next()
        self.assertEqual((self.about(look), self.states(task)), ([task], ["working"]))
        self.assertEqual(self.drafts("state"), [("superseded",)])

    def test_a_look_that_he_asked_for_is_not_held_up_by_the_number_of_the_day(self):
        self.looks.numbers = looks.Numbers(each=2)
        for number in range(3):
            task = self.one(text=f"{ASKED} {number}")
            self.ask_for(task)
            look = self.next()
            self.given(look)
            self.stores(look, task)
        self.asks("And the south ones?")
        self.assertIsNone(self.next(), "and it counts for what the rule finds")

    def test_what_is_new_in_that_chat_goes_along(self):
        task = self.one()
        new, other = self.asks("And the south ones?"), self.asks(chat=OTHER_CHAT)
        self.ask_for(task)
        self.assertEqual(self.about(self.next()), [task, new])
        self.assertEqual(self.states(task, new, other), ["working", "working", "new"])

    def test_two_of_one_chat_are_one_look(self):
        first, second = self.one(), self.one(text="And the south ones?")
        self.ask_for(first)
        self.ask_for(second)
        self.assertEqual(self.about(self.next()), [first, second])
        self.assertEqual(len(self.rows()), 1)

    def test_asking_twice_changes_nothing(self):
        task = self.one()
        self.ask_for(task)
        look = self.next()
        before, lines = self.rows(), self.lines()
        self.assertEqual(self.ask_for(task)["state"], "working")
        self.assertEqual((self.rows(), self.lines()), (before, lines))
        self.assertEqual(self.states(task), ["working"])
        self.given(look)
        self.stores(look, task)
        self.ask_for(task)
        self.assertEqual(self.next(), look + 1, "it has a reply, and they want another one")

    def test_a_part_is_looked_at_with_the_task_that_leads_it(self):
        first, second = self.one("new"), self.one("new", text="And the south ones?")
        self.settle(first, second, writer="package")
        self.assertEqual(self.ask_for(second)["id"], first)
        look = self.next()
        self.assertEqual((self.about(look), self.states(first, second)),
                         ([first, second], ["working"] * 2))
        self.given(look)
        self.assertEqual(self.stores(look, first)["left"], [], "the reply is for both")

    def test_a_part_from_another_chat_does_not_take_the_look_there(self):
        """Its message is the older one, and the reply that is sent back is one to both."""
        older = self.one(ago=HOUR, chat=OTHER_CHAT)
        look, task = self.at_work("The count again: are the returns in it?")
        self.stores(look, task, same_as=older)
        self.assertEqual(self.states(older, task), ["ready"] * 2)
        self.ask_for(task, "shorter")
        look = self.next()
        given = self.given(look)
        self.assertEqual(self.about(look), [older, task])
        self.assertEqual([(one["number"], one["text"]) for one in given["tasks"]],
                         [(task, "The count again: are the returns in it?")])
        self.assertEqual((given["word"]["word"], given["open"]), ("shorter", []))
        self.assertEqual(self.stores(look, task)["left"], [])
        self.assertEqual(self.states(older, task), ["ready"] * 2)

    def test_what_is_off_the_list_is_opened_first(self):
        for state in ("aside", "closed"):
            task = self.one(state)
            refused = self.refused(409, "closed", self.ask_for, task)
            self.assertEqual(str(refused), f"Task {task} is off the list. Open it again, and then "
                                           "ask for a reply.")
        self.refused(404, "no_task", self.ask_for, 999)
        self.refused(404, "no_task", self.ask_for, task, job="globex")
        self.assertEqual(self.rows(), [])

    def test_an_edit_does_not_take_back_what_was_asked(self):
        self.clock.now += looks.NUMBERS.asked + 1
        task = self.asks(ago=20 * MINUTE)
        self.ask_for(task)
        number = int(self.tasks.task("acme", task)["message"]) - SINCE
        self.deliver(said(number, "Did it include the returns of May?"))
        look = self.next()
        self.assertEqual((self.about(look), self.given(look)["tasks"][0]["text"]),
                         ([task], "Did it include the returns of May?"))
        self.assertEqual(self.rows("why"), [("asked",)])

    def test_what_the_person_does_next_takes_it_back(self):
        task = self.one()
        self.ask_for(task)
        self.tasks.mine("acme", task)
        self.assertEqual(self.rows("how", "tasks"), [("overtaken", "[]")])
        self.assertIsNone(self.next())
        self.ask_for(task)
        self.assertEqual(self.about(self.next()), [task])

    def test_so_does_what_they_do_where_the_task_stays_what_it_is(self):
        """No agent asks for work, so the task has not become `working`."""
        self.later(HOUR)
        waits = self.one(chat=OTHER_CHAT)
        with self.store.transaction() as db:
            self.tasks.put(db, waits, "waiting", self.clock.now, whom="Ada Example")
        for task, back, line in (
                (self.one(), lambda task: self.tasks.mine("acme", task, "page"), "task_taken"),
                (waits, lambda task: drafts.wait(self.store, "acme", task, "Ada Example",
                                                 self.clock.now, "page"), "task_waiting")):
            with self.subTest(line=line):
                stands = self.states(task)
                self.ask_for(task)
                self.assertEqual(self.states(task), stands)
                back(task)
                self.assertEqual((self.states(task), self.rows("how")[-1]),
                                 (stands, ("overtaken",)))
                self.assertEqual(self.lines()[-1], ("page", line, str(task)))
                before = self.lines()
                back(task)
                self.assertEqual(self.lines(), before, "there was nothing more to take back")
        self.assertIsNone(self.next())

    def test_while_another_task_of_that_chat_is_looked_at_it_waits(self):
        look, first = self.at_work()
        second = self.one()
        self.ask_for(second)
        self.assertEqual((self.about(look), self.states(second)), ([first], ["working"]))
        self.assertIsNone(self.next())
        self.assertEqual([one["number"] for one in self.given(look)["tasks"]], [first])
        self.stores(look, first)
        self.assertEqual(self.about(self.next()), [second])

    def test_one_that_waits_for_its_second_try_is_handed_out_as_asked_for(self):
        look, task = self.at_work()
        self.clock.now += HOUR
        self.assertIsNone(self.next(), "the person has left")
        self.ask_for(task)
        self.assertEqual(self.next(), look)
        self.assertEqual(self.rows("why", "tries", "asked_at"), [("asked", 2, self.clock.now)])

    def test_beside_one_that_waits_for_its_second_try_another_task_has_its_own(self):
        """The first look is by the rule, and its task is new again. The other one is the person's,
        and stays it until an agent asks for work."""
        look, first = self.at_work()
        second = self.one(text="And the south ones?")
        self.later(HOUR)
        self.looks.over("acme")
        self.ask_for(second)
        self.assertEqual(self.states(first, second), ["new", "yours"])
        self.assertEqual(self.rows("id", "why", "tries", "tasks"),
                         [(look, "rule", 1, f"[{first}]"), (look + 1, "asked", 0, f"[{second}]")])
        self.assertEqual(self.next(), look + 1)
        self.assertEqual([one["number"] for one in self.given(look + 1)["tasks"]], [second, first])
        self.assertEqual(self.rows("how"), [("overtaken",), (None,)])

    def test_one_whose_try_is_over_is_asked_for_anew(self):
        """Nobody has taken it back yet: no agent asks and no reader delivers."""
        for tries, rows in ((1, [("asked", 2, None)]),
                            (2, [("rule", 2, "given_up"), ("asked", 1, None)])):
            with self.subTest(tries=tries):
                self.store._connection.execute("DELETE FROM looks")
                self.there()
                _, task = self.at_work(f"{ASKED} {tries}")
                for _ in range(tries - 1):
                    self.later(TRY)
                    self.next()
                self.clock.now += HOUR
                self.ask_for(task)
                self.assertEqual(self.about(self.next()), [task], "the person has left")
                self.assertEqual(self.rows("why", "tries", "how"), rows)

    def test_it_waits_for_an_agent_for_days(self):
        """What an agent took in a chat is the person's again after one (`tasks.WORKING_DAYS`)."""
        asked, begun, taken = (self.one(text=f"{ASKED} {number}", chat=chat) for number, chat in
                               enumerate((OTHER_CHAT, CHAT, "19:third@thread.v2")))
        self.ask_for(begun)
        self.next()
        self.ask_for(asked)
        self.settle(taken, outcome="taken")
        self.assertEqual(self.states(asked, begun, taken), ["working"] * 3)
        for _ in range(2):
            self.clock.now += 2 * DAY
            self.looks.over("acme")
            self.asks(chat="19:fourth@thread.v2")
            self.assertEqual(self.states(asked, begun, taken), ["working", "working", "yours"])
        self.assertEqual(self.about(self.next()), [begun])
        self.assertEqual(self.about(self.next()), [asked])

    def test_one_that_could_not_be_begun_is_still_asked_for(self):
        task = self.one()
        self.ask_for(task)
        look = self.next()
        self.looks.not_made("acme", look)
        self.assertEqual((self.states(task), self.rows("tries", "began", "how")),
                         (["working"], [(0, None, None)]))
        self.assertEqual(self.next(), look)

    def test_two_jobs_have_their_own(self):
        """The two chats have the same name in both."""
        self.next("globex")
        ours, theirs = self.one(), self.asks(ago=20 * MINUTE, job="globex")
        self.ask_for(ours)
        self.ask_for(theirs, job="globex")
        self.assertEqual(self.about(self.next("globex")), [theirs])
        self.assertEqual(self.about(self.next()), [ours])


class SentBack(AskedCase):
    WORD = "shorter, and we said Thursday"

    def test_the_word_is_kept_with_the_reply_and_given_to_the_look(self):
        task = self.ready()
        self.assertEqual(self.ask_for(task, f" {self.WORD} ")["state"], "working")
        self.assertEqual(self.drafts("back", "back_at", "state"),
                         [(self.WORD, self.clock.now, "superseded")])
        look = self.next()
        self.assertEqual(self.given(look)["word"], {"word": self.WORD, "text": REPLY})
        self.stores(look, task, text="No.")
        self.assertEqual(self.drafts("text", "state", "round"),
                         [(REPLY, "superseded", 1), ("No.", "ready", 2)])

    def test_after_the_last_try_the_reply_is_ready_again_as_it_was(self):
        for word in (self.WORD, None):
            with self.subTest(word=word):
                task = self.ready(text=f"{ASKED} {word}")
                self.ask_for(task, word)
                look = self.next()
                self.later(TRY)
                self.assertEqual((self.next(), self.states(task)), (look, ["working"]))
                self.later(TRY)
                self.assertIsNone(self.next())
                self.assertEqual((self.states(task), self.rows("how")[-1]),
                                 (["ready"], ("given_up",)))
                self.assertEqual(self.drafts("text", "state", "replaced_at")[-1],
                                 (REPLY, "ready", None))

    def test_also_where_they_asked_once_more_in_between(self):
        task = self.ready()
        for _ in range(2):
            self.ask_for(task)
            self.next()
            self.later(TRY)
            self.looks.over("acme")
        self.assertIsNone(self.next())
        self.assertEqual((self.states(task), self.drafts("text", "state")),
                         (["ready"], [(REPLY, "ready")]))

    def test_one_that_they_had_put_away_before_is_not(self):
        task = self.ready()
        self.tasks.mine("acme", task)
        self.clock.now += 1
        self.ask_for(task)
        for _ in range(2):
            self.next()
            self.later(TRY)
        self.assertIsNone(self.next())
        self.assertEqual((self.states(task), self.drafts("state")), (["yours"], [("superseded",)]))

    def test_with_its_parts(self):
        first, second = self.one("new"), self.one("new", text="And the south ones?")
        self.settle(first, second, writer="package")
        self.ask_for(first, self.WORD)
        for _ in range(2):
            self.next()
            self.later(TRY)
        self.next()
        self.assertEqual(self.states(first, second), ["ready"] * 2)

    def test_each_of_two_has_a_look_of_its_own(self):
        """A look is given one such word."""
        first, second = self.ready(), self.ready(text="And the south ones?")
        self.ask_for(first, "shorter")
        self.clock.now += 1
        self.ask_for(second, "longer")
        for task, word in ((first, "shorter"), (second, "longer")):
            look = self.next()
            self.assertEqual((self.about(look), self.given(look)["word"]["word"]), ([task], word))
            self.assertIsNone(self.next(), "one at once in one chat")
            self.stores(look, task)

    def test_another_word_takes_it_from_the_look_that_has_the_first(self):
        for passed in (0, looks.NUMBERS.asked + 1):
            with self.subTest(seconds_since_an_agent_asked=passed):
                task = self.ready(text=f"{ASKED} {passed}")
                self.ask_for(task, "shorter")
                look = self.next()
                self.given(look)
                self.clock.now += passed
                self.ask_for(task, self.WORD)
                self.assertEqual(self.rows("how")[-2:], [("overtaken",), (None,)])
                self.refused(409, "not_yours", self.stores, look, task)
                look = self.next()
                self.assertEqual(self.given(look)["word"]["word"], self.WORD)
                self.stores(look, task)

    def test_the_work_on_the_reply_that_is_there_takes_back_a_look_that_nobody_began(self):
        """Its reply would come behind that work, and no message would tell of it: the last look at
        the task is then the one that says that the person has the reply."""
        task = self.ready()
        self.clock.now += looks.NUMBERS.asked + 1
        self.assertEqual(self.ask_for(task, self.WORD)["state"], "ready", "nobody asks for work")
        self.assertEqual(self.settle(task, outcome="taken")["to_send"][0]["text"], REPLY)
        self.assertEqual(self.rows("why", "how"), [("asked", "overtaken"), ("chat", "overtaken")])
        self.assertIsNone(self.next())

    def test_a_word_without_a_reply_is_refused(self):
        never, sent = self.one(), self.ready(chat=OTHER_CHAT)
        self.sends(REPLY, chat=OTHER_CHAT)
        self.tasks.mine("acme", sent)
        for task in (never, sent):
            refused = self.refused(409, "not_allowed", self.ask_for, task, self.WORD)
            self.assertEqual(str(refused), f"Task {task} has no reply that could be sent back.")
        self.refused(400, "too_long", self.ask_for, sent, "x" * 1501)
        self.refused(400, "bad_request", self.ask_for, sent, 7)
        self.assertEqual(self.ask_for(never, " ")["state"], "working", "no word is none")


    def test_what_is_secret_in_it_stays_with_them(self):
        """A model is given what they say, and the page has it as they wrote it."""
        value = "north-shelves-7"
        self.store.variables.set("acme", "default", "SHOP_PASSWORD", "page", 0, value)
        task = self.ready()
        self.tasks.draft("acme", task, "It is in.  Best, User")
        self.assertEqual(self.for_chat(task)["drafts"][0]["text"], "It is in.  Best, User")
        self.tasks.draft("acme", task, f"It is {value}.")
        self.assertNotIn(value, json.dumps(self.for_chat(task)))
        self.later(MINUTE)
        self.ask_for(task, f"say that it was {value}  until May")
        for given in (self.for_chat(task), self.given(self.next())):
            self.assertNotIn(value, json.dumps(given))
            self.assertIn("until May", given["word"]["word"])
            self.assertIn("It is ", given["word"]["text"])
        kept = self.tasks.task("acme", task)["drafts"][-1]
        self.assertEqual((kept["back"]["word"], kept["text"]),
                         (f"say that it was {value}  until May", f"It is {value}."))


class InAChat(AskedCase):
    """A reply that an agent wrote in a chat with the person."""

    def test_it_has_the_row_of_a_look_that_is_over(self):
        for writer in ("chat", "mcp"):
            with self.subTest(writer=writer):
                first, second = self.one("new"), self.one("new", text="And the south ones?")
                self.settle(first, second, writer=writer)
                [*_, row] = self.rows()
                self.assertEqual((row["why"], json.loads(row["tasks"]), row["asked_at"],
                                  row["began"], row["ended"], row["how"], row["told"]),
                                 ("chat", [first, second], *[self.clock.now] * 3, "stored", None))
                self.assertEqual(self.drafts("look")[-1], (row["id"],))
        self.looks.numbers = looks.Numbers(each=1)
        self.assertIsNotNone(self.asks("Is the door shut?"))
        self.assertIsNotNone(self.next(), "and it is no look of the day")

    def test_an_earlier_reply_keeps_its_own(self):
        task = self.one("new")
        for text in ("No.", "Not yet."):
            self.settle(task, text=text)
        self.assertEqual(self.drafts("text", "look"), [("No.", 1), ("Not yet.", 2)])

    def test_nothing_else_has_one(self):
        task = self.one("new")
        self.settle(task, outcome="missing", text="the date")
        self.settle(task, writer="package")
        self.assertEqual((self.rows(), self.drafts("look")), ([], [(None,)]))

    def test_it_comes_as_a_message_where_an_agent_can_send_one(self):
        task = self.one("new")
        self.assertEqual(self.settle(task)["comes"], "page")
        self.next(tells=True)
        self.clock.now += looks.NUMBERS.asked
        self.next()
        self.assertEqual(self.settle(task)["comes"], "message")
        self.assertEqual(self.settle(task, outcome="missing", text="the date")["comes"], None)
        self.clock.now += 1
        self.assertEqual(self.settle(task)["comes"], "page")


class Requests(Served):
    def test_the_answer_says_whether_an_agent_is_there(self):
        self.asked()
        task = self.asks(ago=DAY)
        path = f"{TASKS}/{task}/ask"
        status, answer = self.ask("POST", path, {})
        self.assertEqual((status, answer["task"]["id"], answer["task"]["state"]),
                         (200, task, "working"))
        self.clock.now += looks.NUMBERS.asked + 1
        other = self.asks(chat=OTHER_CHAT)
        status, answer = self.ask("POST", f"{TASKS}/{other}/ask", {})
        self.assertEqual((status, answer["task"]["state"]), (202, "new"))
        status, answer = self.ask("POST", path, {"word": "shorter"})
        self.assertEqual((status, answer["error"]), (409, "not_allowed"))
        status, answer = self.ask("POST", path, {"words": "shorter"})
        self.assertEqual((status, answer["error"]), (400, "bad_request"))

    def test_a_key_that_may_change_something_asks_and_one_that_looks_does_not(self):
        self.asked()
        task = self.asks()
        access, path = self.service.page, f"{TASKS}/{task}/ask"
        origin = {"Origin": f"http://127.0.0.1:{self.address[1]}"}
        keys = [access.exchange(access.ticket(read_only)) for read_only in (True, False)]
        self.assertEqual([self.ask("POST", path, {}, token=key, **origin)[0] for key in keys],
                         [403, 200])
        status, answer = self.ask("POST", path, {"word": "shorter"}, token=keys[1], **origin)
        self.assertEqual((status, answer["error"]), (409, "not_allowed"), "it has no reply yet")
        self.assertEqual(self.lines(), [("page", "task_asked", str(task))])


if __name__ == "__main__":
    unittest.main()
