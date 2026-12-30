"""What the page's view of tasks says where an agent looks at the chats by itself, as a headless
Chrome shows it: which tasks are the person's to look at, why there is no reply yet, how many looks
of the day are used, and the buttons with which the person asks for a reply or sends one back. To
somebody whose agent has never asked for such work the view says nothing of all this.

An agent asks for work as its plugin does, through the records (`jobos.server.looks`), and stores a
reply as `tests/page_replies_case.py` does. Every message, name and reply here is made up.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest

from jobos.server import drafts
from jobos.server.looks import SENTENCES, Looks
from tests.page_replies_case import ASKED, NORTH, Replied
from tests.test_page_browser import chrome
from tests.test_page_tasks_browser import UNBROKEN
from tests.test_page_tasks_reply import Placed
from tests.test_page_tasks_shown import HEADS
from tests.test_page_tasks_word import SAYING
from tests.test_server_tasks import SINCE

# What stands above the list for so many looks of so many a day, and under it in the command.
MANY = (((0, 20), "0 of the 20 looks of today are used."),
        ((1, 20), "1 of the 20 looks of today is used."),
        ((20, 20), "20 of the 20 looks of today are used."),
        ((22, 20), "22 looks of today are used, more than the 20 that are set for a day."),
        ((0, 1), "The one look of today is not used yet."),
        ((1, 1), "The one look of today is used."),
        ((2, 0), "Your agent looks at nothing by itself, as you have set it."))

OLD = "Older than three days, or from before your agent drafted replies."
TRIED = {"word": "tried", "sentence": SENTENCES["tried"], "asked": False}
STANDINGS = Looks.standings


def standings(looks, job, now):
    """What `Looks.standings` gives, and with each whether the person `asked` for a look that nobody
    has begun, also where that does not say so itself."""
    wanted = {task for look in looks._that_wait(looks._today(job, now)) if look["why"] == "asked"
              for task in looks.left(look)}
    return {task: {"asked": task in wanted, **one}
            for task, one in STANDINGS(looks, job, now).items()}


STOPPED = (r"No agent asks for work since \d\d:\d\d\. "
           r"Replies are drafted while they are on and Hermes's gateway runs\.")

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
        cls.store.looks.standings = lambda *asked: standings(cls.store.looks, *asked)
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
      found.open = says(number, ".asks .none");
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
        self.assertEqual(stopped["open"], [stopped["above"]], "the time in the same form as well")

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
        cls.many, day = len(MANY), {"used": 0, "most": 20}
        cls.ask(5, "Can you count them?", chat=NORTH, title="Ben Sample")
        cls.asks()
        today = type(cls.store.looks).today
        cls.store.looks.today = lambda *asked: {**today(cls.store.looks, *asked), **day}
        cls.store.looks.not_sent = lambda job: list(range(12, 12 + day["used"] % 20))

        def of(used, most):
            return lambda: day.update(used=used, most=most)

        cls.changes = iter([of(*numbers) for numbers, _ in MANY])

    def test_the_looks_of_the_day_are_counted_above_the_list(self):
        self.assertEqual([above for above, _ in self.seen["many"]],
                         [sentence for _, sentence in MANY])

    def test_messages_about_several_tasks_are_one_sentence(self):
        said = [failing for _, failing in self.seen["many"]]
        end = " could not be sent. The command hermes send --list shows the places."
        self.assertEqual((said[0], said[1], said[3]), (
            [], ["The message about task 12" + end],
            ["The messages about the tasks 12 and 13" + end]))


ASKS = SAYING + HEADS + PASSING + """
    function form(number) {
      return item(number).querySelector(".back");
    }
    /* What the view of a task has for asking: why there is no reply, the button for one, what the
       person said of the reply that is there, and whether there is a field for another word. Above
       that is what its line in the list says. */
    async function asking(number) {
      await openClosed(number);
      return { why: says(number, ".asks .none"), button: says(number, ".asks button"),
               was: says(number, ".was p"),
               form: form(number) !== null && visible(form(number)) };
    }
    function word(number) {
      return form(number).querySelector("input");
    }
"""


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class AskedFor(Looked):
    """The person asks for a reply and sends one back, while an agent asks for work and after that.
    What they say of a reply has markup in it."""

    STEPS = ASKS + """
    async function each() {
      const found = {};
      for (const number of [<new>, <missing>, <held>, <part>, <leads>, <ready>]) {
        found[number] = await asking(number);
      }
      return found;
    }
    seen.never = await each();
    await change();
    await again();
    seen.asks = await each();

    await open(<new>);
    await press(button(<new>, "Draft a reply"));
    seen.drafted = [await asking(<new>), heads("#open")[1], one("#copied").textContent,
                    document.activeElement === item(<new>).querySelector(".line")];

    await open(<ready>);
    seen.says = says(<ready>, ".back .hint")[0];
    seen.rules = [word(<ready>).labels[0].textContent, word(<ready>).maxLength,
                  word(<ready>).getAttribute("spellcheck"), word(<ready>).autocomplete];
    type(word(<ready>), "  ");
    await press(button(<ready>, "Send back"));
    seen.empty = [says(<ready>, ".back .trouble").filter(Boolean), sent.length,
                  document.activeElement === word(<ready>)];
    type(word(<ready>), " shorter, and <b>we</b>  said Thursday ");
    const top = word(<ready>).getBoundingClientRect().top;
    await change();
    await again();
    seen.typing = [item(<ready>).querySelector(".news") !== null, word(<ready>).value,
                   word(<ready>).getBoundingClientRect().top - top,
                   document.activeElement === word(<ready>)];
    answers = { error: "closed", message: "Task 3 is off the list" };
    await press(button(<ready>, "Send back"));
    seen.refused = [says(<ready>, ".back .trouble"), word(<ready>).value];
    answers = null;
    word(<ready>).focus();
    form(<ready>).requestSubmit();
    await sleep(900);
    seen.back = [await asking(<ready>), one("#copied").textContent, word(<ready>).value,
                 document.activeElement === item(<ready>).querySelector(".line"),
                 says(<ready>, ".drafts .by"), says(<ready>, ".drafts b").length];
    seen.sent = sent.splice(0);
    await change();
    await again();
    seen.begun = (await asking(<new>)).why;

    await change();
    pass(130);
    await again();
    await open(<missing>);
    await press(button(<missing>, "Draft a reply"));
    seen.later = [await asking(<missing>), one("#copied").textContent, told("stands")[<missing>]];
    await open(<leads>);
    type(word(<leads>), "in one sentence");
    await press(button(<leads>, "Send back"));
    seen.kept = [await asking(<leads>), one("#copied").textContent, field(<leads>).value];
    seen.quoted = item(<leads>).querySelector(".was bdi").textContent;
    """

    @classmethod
    def filed(cls):
        def ask(number, name):
            return cls.ask(number, "Can you count them?", name, f"19:{name[:3]}@thread.v2", name)

        cls.new, cls.missing, cls.held, cls.leads, cls.part, cls.ready = (
            ask(number, name) for number, name in enumerate((
                "Ben Sample", "Dee Sample", "Eli Example", "Ada Example", "Ada Example",
                "Fay Sample"), 5))
        cls.settle(cls.missing, outcome="missing", text="Who has the key.")
        cls.settle(cls.leads, cls.part, text="Yes, both.")
        cls.settle(cls.ready, text="No, the returns are counted apart.")
        drafts.wait(cls.store, "acme", cls.held, "Ben Sample", cls.clock.now, "command")
        cls.changes = iter((
            cls.asks,
            lambda: drafts.wrong(cls.store, "acme", cls.ready, cls.clock.now, "command"),
            lambda: cls.store.looks.next("acme", False, cls.clock.now),
            lambda: cls.waits(130)))

    def test_somebody_whose_agent_never_asked_is_offered_none_of_it(self):
        nothing = {"why": [], "button": [], "was": [], "form": False}
        self.assertEqual(self.seen["never"], {
            str(task): nothing for task in (self.new, self.missing, self.held, self.part,
                                            self.leads, self.ready)})

    def test_a_reply_can_be_asked_for_where_there_is_none_and_sent_back_where_there_is(self):
        """Neither where the person waits for somebody, nor at a message that goes with another
        one: that one has the reply."""
        asks = self.seen["asks"]
        self.assertEqual({task: (found["button"], found["form"]) for task, found in asks.items()}, {
            str(self.new): (["Draft a reply"], False),
            str(self.missing): (["Draft a reply"], False),
            str(self.held): ([], False), str(self.part): ([], False),
            str(self.leads): ([], True), str(self.ready): ([], True)})

    def test_what_was_asked_for_is_with_the_agent_at_once(self):
        """Until an agent has begun, the page says that it is looked at next."""
        view, heading, aloud, on_the_line = self.seen["drafted"]
        self.assertEqual(view, {"why": ["It is looked at next, as you asked."], "button": [],
                                "was": [], "form": False})
        self.assertEqual(self.seen["begun"], ["It is with your agent."])
        self.assertEqual((heading, aloud, on_the_line), (
            ["With your agent · 1", str(self.new)], f"Task {self.new} is with your agent.", True))

    def test_the_field_says_what_it_is_for_and_wants_a_word(self):
        self.assertEqual(self.seen["says"], "Your agent reads this and writes another reply. It "
                                            "does not go into the chat.")
        self.assertEqual(self.seen["rules"], ["What should be different?", 1500, "false", "off"])
        self.assertEqual(self.seen["empty"], [
            ["There is nothing in the field."], 1, True])

    def test_nothing_moves_while_the_person_types_a_word(self):
        self.assertEqual(self.seen["typing"],
                         [True, " shorter, and <b>we</b>  said Thursday ", 0, True])

    def test_what_the_server_refuses_leaves_the_word_in_the_field(self):
        self.assertEqual(self.seen["refused"], [
            ["The server answered: Task 3 is off the list."],
            " shorter, and <b>we</b>  said Thursday "])

    def test_a_reply_goes_back_with_the_word_which_is_no_markup(self):
        """The field is empty then, and the keyboard's place is at the task."""
        view, aloud, typed, on_the_line, [line], bold = self.seen["back"]
        self.assertEqual((view["why"], view["button"], view["form"]),
                         (["It is looked at next, as you asked."], [], False))
        self.assertEqual((aloud, typed, on_the_line, bold),
                         (f"Task {self.ready} is with your agent again.", "", True, 0))
        self.assertRegex(line, r', \d\d:\d\d, you sent it back .*, \d\d:\d\d: '
                               '"shorter, and <b>we</b> said Thursday"$')
        word = {"word": "shorter, and <b>we</b> said Thursday"}
        self.assertEqual(self.seen["sent"], [
            [f"tasks/{self.new}/ask", {}], *[[f"tasks/{self.ready}/ask", word]] * 2])

    def test_where_no_agent_asks_the_page_says_that_it_is_kept(self):
        """The reply stays where it is, with what the person said of it."""
        view, aloud, line = self.seen["later"]
        [why] = view["why"]
        self.assertRegex(why, r"^You asked for a reply\. " + STOPPED + "$")
        self.assertEqual((view["button"], line, aloud), (
            [], "You asked for a reply.",
            f"Task {self.missing} is looked at first once an agent asks for work again."))
        view, aloud, reply = self.seen["kept"]
        [was] = view["was"]
        self.assertRegex(was, r'^You sent it back: "in one sentence"\. ' + STOPPED + "$")
        self.assertEqual((view["why"], view["form"], reply, aloud), (
            [], True, "Yes, both.",
            f"Task {self.leads} is looked at first once an agent asks for work again."))
        self.assertEqual(self.seen["quoted"], "in one sentence")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class SentBackAfterAChange(Looked):
    """A reply that the person changed and then sent back, and the newer one of the agent."""

    STEPS = ASKS + """
    function now() {
      return [field(<ready>).value, says(<ready>, ".over p"), visible(form(<ready>))];
    }
    await open(<ready>);
    type(field(<ready>), "No, they are counted apart.");
    type(word(<ready>), "shorter");
    await press(button(<ready>, "Send back"));
    seen.back = now();
    await change();
    await again();
    seen.newer = now();
    await press(button(<ready>, "Put it away"));
    seen.away = now();
    """

    @classmethod
    def filed(cls):
        cls.ready = cls.ask(5, "Can you count them?")
        cls.settle(cls.ready, text="No, the returns are counted apart since Monday.")
        cls.asks()
        cls.changes = iter([lambda: cls.settle(cls.ready, text="No. They are counted apart.")])

    def test_a_word_is_for_the_reply_that_awaits_the_person_while_that_one_is_shown(self):
        """What the person typed stays until they put it away, and is none of the agent's."""
        typed = "No, they are counted apart."
        stays = " What you typed stays here until you put it away."
        self.assertEqual(self.seen["back"],
                         [typed, ["This reply awaits you no longer." + stays], False])
        self.assertEqual(self.seen["newer"],
                         [typed, ["Your agent has written a newer reply." + stays], False])
        self.assertEqual(self.seen["away"], ["No. They are counted apart.", [], True])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NothingCameOfIt(Looked):
    """Two replies to which the person wanted another one, with a word and without, and the agent
    stored none. So they await the person again."""

    STEPS = ASKS + """
    seen.back = await asking(<back>);
    seen.asked = await asking(<asked>);
    seen.plain = await asking(<plain>);
    """

    @classmethod
    def filed(cls):
        cls.back, cls.asked, cls.plain = (
            cls.ask(number, "Can you count them?", chat=f"19:{number}@thread.v2")
            for number in (5, 6, 7))
        for task in (cls.back, cls.asked, cls.plain):
            cls.settle(task, text="Yes.")
        cls.asks()
        with cls.store.transaction() as db:
            db.execute("UPDATE drafts SET back = 'shorter', back_at = 1 WHERE task = ?",
                       (cls.back,))
        cls.store.looks.standings = lambda *_: dict.fromkeys((cls.back, cls.asked), TRIED)

    def test_the_reply_from_before_says_that_the_agent_stored_no_other_one(self):
        nothing = "Your agent looked twice and stored nothing."
        for name, was in (("back", [f'You sent it back: "shorter". {nothing}']),
                          ("asked", [f"You asked for another reply. {nothing}"]), ("plain", [])):
            with self.subTest(reply=name):
                self.assertEqual(self.seen[name], {
                    "why": [], "button": [], "was": was, "form": True})


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class AskedOnAPageThatOnlyReads(Looked):
    """A page whose sign-in changes nothing says why there is no reply, and offers nothing."""

    READ_ONLY = True
    STEPS = ASKS + """
    await open(<new>);
    seen.why = says(<new>, ".asks .none");
    await open(<ready>);
    seen.there = [form(<ready>) !== null, document.body.textContent.includes("Send back"),
                  document.body.textContent.includes("Draft a reply"), field(<ready>).value];
    """

    @classmethod
    def filed(cls):
        cls.new, cls.ready = (cls.ask(number, "Can you count them?", chat=f"19:{number}@thread.v2")
                              for number in (5, 6))
        cls.settle(cls.ready, text="Yes.")
        cls.asks()

    def test_it_says_why_and_has_neither_the_button_nor_the_field(self):
        self.assertEqual(self.seen["why"], [OLD])
        self.assertEqual(self.seen["there"], [False, False, False, "Yes."])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class LooksPlaced(Looked, Placed):
    """The longest that the view says of the looks: a message that could not be sent, a reply that
    was sent back while no agent asked for work, and a task that waits for one."""

    STEPS = SAYING + Placed.STEPS.replace("    await open(<count>);\n", """
    await open(<new>);
    button(<new>, "Draft a reply").click();
    await sleep(600);
    seen.new = [says(<new>, ".asks .none").length, one("#looks").textContent !== "",
                texts(all("#failing p")).length, outside(), low()];
    await open(<count>);
    function low() {
      return all(".asks button, .back button, .back input").filter(visible).filter(
        function (one) { return one.getBoundingClientRect().height < 43.5; }).length;
    }
    seen.back = [says(<count>, ".was p").length, says(<count>, ".back button"), low()];
    /* The field for the word and its button stand in one row, or one below the other. */
    const [word, sends] = all(".back input, .back button").map(function (one) {
      return one.getBoundingClientRect();
    });
    seen.row = word.right < sends.left ? [word.top - sends.top, word.bottom - sends.bottom]
      : sends.top - word.bottom;
""")

    @classmethod
    def filed(cls):
        super().filed()
        cls.new = cls.ask(6, ASKED, UNBROKEN, "19:6@thread.v2", UNBROKEN)
        cls.asks()
        cls.waits(130)
        drafts.ask(cls.store, "acme", cls.count, "W" * 1500, cls.clock.now, "command")
        cls.store.looks.not_sent = lambda job: list(range(1000, 1040))

    def test_all_of_it_is_there_and_can_be_met_with_a_finger(self):
        self.assertEqual(self.seen["new"], [1, True, 1, [], 0])
        self.assertEqual(self.seen["back"], [1, ["Send back"], 0])
        self.assertEqual(self.seen["row"], [0, 0] if self.PAGE > 360 else 8)


class LooksInAVeryNarrowWindow(LooksPlaced):
    WINDOW, PAGE = (500, 900), 360


class LooksAt175Percent(LooksPlaced):
    WINDOW, PAGE, SCALE = (823, 514), 823, 1.75


class LooksAt200Percent(LooksPlaced):
    WINDOW, PAGE, SCALE = (720, 450), 720, 2


del Placed


if __name__ == "__main__":
    unittest.main()
