"""What the page's view of tasks says where an agent looks at the chats by itself, as a headless
Chrome shows it: which tasks are the person's to look at, why there is no reply yet, how many looks
of the day are used, and the buttons with which the person asks for a reply or sends one back. To
somebody whose agent has never asked for such work the view says nothing of all this.

An agent asks for work as its plugin does, through the records (`jobos.server.looks`), and stores a
reply as `tests/page_replies_case.py` does. Every message, name and reply here is made up.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest

from tests.page_replies_case import NORTH, Replied
from tests.test_page_browser import chrome
from tests.test_page_tasks_shown import HEADS
from tests.test_page_tasks_word import SAYING
from tests.test_server_tasks import SINCE

OLD = "Older than three days, or from before your agent drafted replies."
STOPPED = (r"No agent asks for work since \d\d:\d\d [AP]M\. "
           r"Replies are drafted while Hermes's gateway runs\.")

PASSING = """
    async function again() {
      one("#again").click();
      await sleep(400);
    }
    /* So many seconds go by on the page. `change` has the records do the same. */
    function pass(seconds) {
      const before = Date.now;
      Date.now = function () { return before.call(Date) + seconds * 1000; };
    }
"""


class Looked(Replied):
    """A job whose records and page go by one clock."""

    @classmethod
    def records(cls):
        """The person is at a computer that records."""
        cls.store.clock = cls.clock
        cls.store.looks._there = lambda job, now: now
        super().records()

    @classmethod
    def asks(cls):
        """An agent asks for work, and no look is handed out to it."""
        with cls.store.transaction() as db:
            cls.store.looks._note(db, "acme", False, cls.clock.now)

    @classmethod
    def waits(cls, seconds):
        cls.clock.now += seconds

    @classmethod
    def later(cls, *changes):
        """What the records are changed to, in one go."""
        def change():
            for one, *words in changes:
                one(*words)
        return change


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WhoseTheNewOnesAre(Looked):
    """The new tasks, which nobody looks at but the person as long as no agent asks for work."""

    STEPS = SAYING + HEADS + PASSING + """
    seen.never = heads("#open");
    await change();
    await again();
    seen.asks = heads("#open");
    await change();
    pass(130);
    await again();
    seen.stopped = heads("#open");
    await change();
    await again();
    seen.anew = heads("#open");
    """

    @classmethod
    def filed(cls):
        cls.mine = cls.ask(5, "Can you count them?", title="Ben Sample")
        cls.new = cls.ask(6, "And these?", "Dee Sample", "19:dee@thread.v2", "Dee Sample")
        cls.tasks.mine("acme", cls.mine)

        def stops():
            """No agent asks any more. A reply is written in a chat."""
            cls.waits(130)
            cls.settle(cls.mine, text="Yes, tomorrow.")

        cls.changes = iter((cls.asks, stops, cls.asks))

    def test_the_new_ones_stand_first_where_no_agent_asks_for_work(self):
        """Two minutes without a question are enough. A reply that is ready says nothing of it: the
        person can have asked for it in a chat."""
        yours, new = [["Yours · 1", str(self.mine)], ["New · 1", str(self.new)]]
        for moment, expected in (("never", [new, yours]), ("asks", [yours, new]),
                                 ("stopped", [new, yours]), ("anew", [yours, new])):
            with self.subTest(moment=moment):
                self.assertEqual(self.seen[moment], expected)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WhyThereIsNoReply(Looked):
    """An old task, and one that comes after the first question of an agent for work. A third one
    has a reply, of which no message could be sent, and for a fourth one something is missing."""

    STEPS = SAYING + HEADS + PASSING + """
    /* What the view says of the looks: above the list, in each line, and in an open task. */
    async function why(number) {
      const found = { above: one("#looks").textContent, lines: told("stands"),
                      failing: texts(all("#failing p")) };
      await open(number);
      found.open = says(number, ".asks p");
      return found;
    }
    seen.never = await why(<old>);
    await change();
    await again();
    seen.asks = await why(<old>);
    seen.new = await why(<new>);
    await change();
    pass(700);
    await again();
    seen.later = await why(<new>);
    await change();
    pass(130);
    await again();
    seen.stopped = await why(<new>);
    seen.ready = await why(<ready>);
    seen.missing = await why(<missing>);
    await open(<new>);
    button(<new>, "I wait").click();
    seen.news = [];
    for (let round = 0; round < 2; round += 1) {
      await change();
      await again();
      seen.news.push(item(<new>).querySelector(".news") !== null);
    }
    """

    @classmethod
    def filed(cls):
        def ask(number, name, **more):
            return cls.ask(number, "Can you <b>count</b> them?", name, f"19:{number}@thread.v2",
                           name, **more)

        cls.old, cls.ready, cls.missing = (
            ask(number, name) for number, name in ((5, "Ben Sample"), (6, "Dee Sample"),
                                                   (7, "Eli Example")))
        cls.settle(cls.ready, text="Yes, tomorrow.")
        cls.settle(cls.missing, outcome="missing", text="Who has the key.")
        cls.new = cls.missing + 1

        def comes():
            """A message whose sender can still be writing, a second after the first question."""
            cls.asks()
            cls.waits(1)
            ask(int((cls.clock.now + 60) * 1000) - SINCE, "Ada Example")

        def failed():
            with cls.store.transaction() as db:
                db.execute("UPDATE looks SET told = 'failed', tells = 3 WHERE tasks = ?",
                           (f"[{cls.ready}]",))

        cls.changes = iter((
            comes, cls.later((cls.waits, 700), (cls.asks,), (failed,)), lambda: cls.waits(130),
            cls.asks, lambda: cls.tasks.close("acme", cls.new, "done")))

    def line(self, moment, task):
        return self.seen[moment]["lines"][str(task)]

    def test_somebody_whose_agent_never_asked_reads_nothing_of_it(self):
        never = self.seen["never"]
        self.assertEqual((never["above"], self.line("never", self.old), never["open"]),
                         ("", "", []))

    def test_each_task_without_a_reply_says_why_in_its_line_and_opened(self):
        for moment, task, sentence in (
                ("asks", self.old, OLD), ("new", self.new, "Somebody may still be writing."),
                ("later", self.new, "It is looked at next.")):
            with self.subTest(moment=moment):
                self.assertEqual((self.line(moment, task), self.seen[moment]["open"]),
                                 (sentence, [sentence]))

    def test_that_no_agent_asks_any_more_stands_once_above_the_list(self):
        """And in a task that is open, whose line does not say it once more."""
        stopped = self.seen["stopped"]
        self.assertRegex(stopped["above"], f"^{STOPPED}$")
        self.assertEqual(self.line("stopped", self.new), "")
        [sentence] = stopped["open"]
        self.assertTrue(sentence.startswith("No agent asks for work since "), sentence)

    def test_a_task_that_was_looked_at_says_what_came_of_it(self):
        self.assertEqual((self.line("later", self.ready), self.seen["ready"]["open"]),
                         ("a reply is ready", []))
        self.assertEqual((self.line("later", self.missing), self.seen["missing"]["open"]),
                         ("something is missing", []))

    def test_the_message_that_could_not_be_sent_is_named_above_the_list(self):
        self.assertEqual((self.seen["asks"]["failing"], self.seen["later"]["failing"]),
                         ([], [f"The message about task {self.ready} could not be sent. The "
                               "command hermes send --list shows the places."]))

    def test_another_reason_is_no_news_for_somebody_who_types(self):
        """That the task was closed is."""
        self.assertEqual(self.seen["news"], [False, True])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class HowManyLooks(Looked):
    """The line above the list, for each number of looks, and for messages about several tasks."""

    MANY = (((0, 20), "0 of the 20 looks of today are used."),
            ((1, 20), "1 of the 20 looks of today is used."),
            ((20, 20), "20 of the 20 looks of today are used."),
            ((22, 20), "22 looks of today are used, more than the 20 that are set for a day."),
            ((0, 1), "The one look of today is not used yet."),
            ((1, 1), "The one look of today is used."),
            ((2, 0), "Your agent looks at nothing by itself, as you have set it."))

    STEPS = SAYING + PASSING + """
    seen.many = [];
    for (let round = 0; round < <many>; round += 1) {
      await change();
      await again();
      seen.many.push([one("#looks").textContent, texts(all("#failing p"))]);
    }
    seen.width = document.documentElement.scrollWidth - innerWidth;
    """

    @classmethod
    def filed(cls):
        cls.many, day = len(cls.MANY), {"used": 0, "most": 20}
        cls.ask(5, "Can you count them?", chat=NORTH, title="Ben Sample")
        cls.asks()
        today = type(cls.store.looks).today
        cls.store.looks.today = lambda *asked: {**today(cls.store.looks, *asked), **day}
        cls.store.looks.not_sent = lambda job: list(range(12, 12 + day["used"] % 20))

        def of(used, most):
            return lambda: day.update(used=used, most=most)

        cls.changes = iter([of(*numbers) for numbers, _ in cls.MANY])

    def test_the_looks_of_the_day_are_counted_above_the_list(self):
        self.assertEqual([above for above, _ in self.seen["many"]],
                         [sentence for _, sentence in self.MANY])

    def test_messages_about_several_tasks_are_one_sentence(self):
        said = [failing for _, failing in self.seen["many"]]
        end = " could not be sent. The command hermes send --list shows the places."
        self.assertEqual((said[0], said[1], said[3]), (
            [], ["The message about task 12" + end],
            ["The messages about the tasks 12 and 13" + end]))


if __name__ == "__main__":
    unittest.main()
