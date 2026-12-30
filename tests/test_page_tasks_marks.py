"""What the page marks in a reply before it is copied, as a headless Chrome shows it: a word that
stands in none of its sources, a gap that the person has to fill, and what was written in the chat
since an agent had read it.

The replies are stored as an agent in a chat stores them (`tests/page_replies_case.py`). Every
message, name and reply here is made up.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest

from tests.page_replies_case import ASKED, NORTH, Replied, minute
from tests.test_page_browser import chrome
from tests.test_page_tasks_browser import MARKUP, UNBROKEN
from tests.test_page_tasks_reply import Placed
from tests.test_server_tasks import SINCE, own, said

WRONG = "The south comes first."

MARKS = """
    /* The words that are marked in the field of a task, and what its button says. */
    function marks(number) {
      return { marks: texts(reply(number).querySelectorAll(".paper mark")),
               says: reply(number).querySelector(".controls button").textContent };
    }
    function copies(number) {
      return reply(number).querySelector(".controls button");
    }
    function since(number) {
      return texts(reply(number).querySelectorAll(".since p"));
    }
    function written(number) {
      return texts(reply(number).querySelectorAll("h3 + .hint"))[0];
    }
"""


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Unchecked(Replied):
    """Replies with words that stand in nothing that the agent had, and with gaps."""

    STEPS = MARKS + """
    await open(<loose>);
    const own = field(<loose>);
    seen.first = Object.assign(marks(<loose>), { written: written(<loose>),
      described: byWord(own.getAttribute("aria-describedby")) });
    function byWord(id) {
      return id && document.getElementById(id).textContent;
    }
    /* Each mark lies on a line of the field, and none is seen but as a mark. */
    seen.lies = Array.from(reply(<loose>).querySelectorAll("mark")).every(function (one) {
      const box = one.getBoundingClientRect();
      const paper = own.getBoundingClientRect();
      return box.top > paper.top && box.bottom < paper.bottom && box.width > 10;
    });
    seen.through = getComputedStyle(own).backgroundColor;
    copies(<loose>).click();
    await sleep(20);
    seen.copied = [wrote.length, copies(<loose>).textContent];
    await sleep(2500);
    seen.later = copies(<loose>).textContent;
    type(own, own.value.replace("Friday", "Thursday"));
    seen.one = marks(<loose>);
    copies(<loose>).click();
    await sleep(20);
    type(own, "Fridays have 170 boxes, not 117, and 17th is a Friday-like day of 17, a Friday.");
    seen.whole = marks(<loose>);
    type(own, "On Fridays 170 boxes come.");
    seen.none = marks(<loose>);
    await sleep(2500);
    seen.rested = marks(<loose>);

    await open(<many>);
    seen.many = marks(<many>);
    await open(<signs>);
    seen.signs = marks(<signs>);
    seen.made = all("#view-tasks img").length;

    const earlier = wrote.length;
    await open(<gap>);
    const gap = field(<gap>);
    function chosen() {
      return [document.activeElement === gap, gap.value.slice(gap.selectionStart, gap.selectionEnd),
              gap.selectionStart];
    }
    seen.gaps = marks(<gap>);
    copies(<gap>).click();
    await sleep(20);
    seen.pressed = { wrote: wrote.length - earlier, chosen: chosen(),
                     says: copies(<gap>).textContent };
    type(gap, gap.value.replace("[...]", "the north hall"));
    seen.half = marks(<gap>);
    copies(<gap>).click();
    await sleep(20);
    seen.second = { wrote: wrote.length - earlier, chosen: chosen() };
    type(gap, gap.value.replace("[\\u2026]", "ten"));
    seen.filled = marks(<gap>);
    copies(<gap>).click();
    await sleep(20);
    seen.last = wrote.slice(earlier);
    """

    @classmethod
    def filed(cls):
        def asked(number, name, text):
            task = cls.ask(number, ASKED, chat=f"19:{name}@thread.v2", title="Ben Sample")
            cls.settle(task, text=text)
            setattr(cls, name, task)
            return cls.clock.now

        cls.written = asked(5, "loose", "They came on Friday, and there were 17 of them.")
        asked(6, "many", "On Friday, with 17 boxes, 19 bags and 23 crates.")
        asked(7, "signs", f"It is C++17(b) and {MARKUP.replace('title=1', 'title=7')}.")
        asked(8, "gap", "They stand in [...], from [\u2026] on.")

    def test_a_loose_word_is_marked_and_stands_on_the_button(self):
        first = self.seen["first"]
        self.assertEqual((first["marks"], first["says"]),
                         (["Friday", "17"], 'Copy with "Friday" and "17" unchecked'))
        self.assertTrue(self.seen["lies"])
        self.assertEqual(self.seen["through"], "rgba(0, 0, 0, 0)", "a mark is seen through it")

    def test_the_view_says_what_a_mark_means(self):
        """Also to who does not see it: the sentence describes the field."""
        first = self.seen["first"]
        self.assertEqual(first["written"], f"Written at {minute(self.written)} by your agent. "
                                           'In none of its sources: "Friday", "17".')
        self.assertEqual(first["described"], first["written"])

    def test_a_word_that_the_person_changed_is_marked_no_longer(self):
        """The button names what still stands there, each once, and a word counts where it stands
        whole."""
        self.assertEqual(self.seen["one"], {"marks": ["17"], "says": 'Copy with "17" unchecked'})
        self.assertEqual(self.seen["whole"], {
            "marks": ["Friday", "17", "Friday"], "says": 'Copy with "Friday" and "17" unchecked'})
        self.assertEqual(self.seen["none"], {"marks": [], "says": "Copy"})

    def test_the_button_says_that_it_copied_and_then_again_what_it_names(self):
        self.assertEqual(self.seen["copied"], [1, "Copied"])
        self.assertEqual(self.seen["later"], 'Copy with "Friday" and "17" unchecked')
        self.assertEqual(self.seen["rested"]["says"], "Copy",
                         "what it said when it was pressed does not come back")

    def test_of_many_words_the_button_names_two(self):
        self.assertEqual(self.seen["many"], {
            "marks": ["Friday", "17", "19", "23"],
            "says": 'Copy with "Friday", "17" and 2 more unchecked'})

    def test_a_word_of_signs_is_marked_as_it_stands(self):
        """The signs of a word mean nothing to the page, and make no element."""
        self.assertEqual(self.seen["signs"]["marks"][0], "C++17(b")
        self.assertEqual(self.seen["made"], 0)

    def test_a_gap_is_filled_before_the_reply_can_be_copied(self):
        """The button leads to the gap until none is left, and only then copies."""
        self.assertEqual(self.seen["gaps"], {"marks": ["[...]", "[\u2026]"],
                                             "says": "Fill in the 2 gaps first"})
        self.assertEqual(self.seen["pressed"], {
            "wrote": 0, "chosen": [True, "[...]", 14], "says": "Fill in the 2 gaps first"})
        self.assertEqual(self.seen["half"], {"marks": ["[\u2026]"],
                                             "says": "Fill in the gap first"})
        self.assertEqual((self.seen["second"]["wrote"], self.seen["second"]["chosen"][:2]),
                         (0, [True, "[\u2026]"]))
        self.assertEqual(self.seen["filled"], {"marks": [], "says": "Copy"})
        self.assertEqual(self.seen["last"], ["They stand in the north hall, from ten on."])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Since(Replied):
    """Messages that came after a reply: after the one that its writer had read last, and where
    nobody knows that, after the reply was made."""

    STEPS = MARKS + """
    for (const number of [<known>, <unknown>, <single>, <busy>, <taken>, <quiet>]) {
      await open(number);
      const parts = Array.from(reply(number).querySelectorAll(".rests, .none, .since, textarea"));
      seen[number] = { says: since(number), written: written(number),
                       order: parts.filter(visible).map(function (one) {
                         return one.className || one.tagName; }),
                       messages: Array.from(item(number).querySelectorAll(".said .message")).map(
                         function (one) { return texts(one.children); }),
                       rests: rests(number), whole: item(number).textContent };
    }
    /* The next day. */
    const today = Date.now;
    Date.now = function () { return today() + 86400000; };
    one("#again").click();
    await sleep(500);
    seen.next = written(<quiet>);
    """

    @classmethod
    def filed(cls):
        def at(second):
            """The number of a message that is sent so many seconds after the test's clock."""
            return int((cls.clock.now + second) * 1000) - SINCE

        def dee(second, text, author="Dee Sample", **more):
            """What somebody else writes, so many seconds after the reply was made."""
            return second, lambda number: said(number, text, author, **more)

        def mine(second):
            return second, lambda number: own(number, "One moment.")

        def asked(name, *messages, things=(), newest=None):
            """A reply to somebody in a group is made, and then a reader finds these messages. What
            the person writes after a third one sets aside no task of the first. The newest message
            that the writer of the reply had read is the one sent so many seconds after the reply
            was made, or nobody knows it."""
            chat = f"19:{name}@thread.v2"
            task = cls.ask(at(0), ASKED, chat=chat, title="Shelves")
            cls.settle(task, text="No, those are apart.", things=things)
            made = cls.clock.now
            with cls.store.transaction() as db:
                db.execute("UPDATE drafts SET read = ? WHERE task = ?",
                           ("" if newest is None else str(int((made + newest) * 1000)), task))
            cls.deliver(*(make(int((made + second) * 1000) - SINCE) for second, make in messages),
                        chat=chat, title="Shelves", kind="group")
            setattr(cls, name, task)
            return made

        asked("known", dee(-20, "Wait."), dee(-10, "And the south?"), mine(5),
              dee(9, f"Or both? {MARKUP}\n" + "long " * 60, MARKUP), newest=-20)
        asked("unknown", dee(-20, "Wait."), mine(5), dee(9, "And the south?"),
              dee(10, "", images=1))
        asked("single", dee(9, "Never mind."))
        asked("busy", *(dee(9 + number, f"Part {number}.") for number in range(12)))
        taken = {"chat": "19:taken@thread.v2", "title": "Shelves", "kind": "group"}
        source = at(0)
        cls.deliver(said(source, WRONG, "Dee Sample", context=True), **taken)
        made = asked("taken", dee(9, WRONG, quote=WRONG, files=[WRONG], images=2),
                     dee(10, "Never mind."), things=[{
                         "kind": "chat", "message": str(SINCE + source), "quote": WRONG,
                         "at": (SINCE + source) / 1000}])
        cls.deliver(*({**said(number, "", author=""), "gone": True}
                      for number in (source, int((made + 9) * 1000) - SINCE)), **taken)
        cls.made = asked("quiet", dee(-20, "Wait."), mine(5))

    def says(self, name):
        return self.seen[str(getattr(self, name))]["says"]

    def test_what_came_since_stands_above_the_reply(self):
        """Counted by the message that the writer had read last. One that was sent before the
        reply was made, and that nobody had read by then, came since as well."""
        head, first, last = self.says("known")
        self.assertEqual((head, first), ("2 messages came after this reply was written:",
                                         'Dee Sample: "And the south?"'))
        self.assertTrue(last.startswith(f'{MARKUP}: "Or both? {MARKUP} long long '), last)
        self.assertTrue(last.endswith('..."'))
        self.assertEqual(len(last), len(f'{MARKUP}: ') + 200 + 5)
        self.assertEqual(self.seen[str(self.known)]["order"], ["none", "since", "TEXTAREA"])

    def test_where_nobody_knows_what_was_read_the_time_counts(self):
        self.assertEqual(self.says("unknown"), [
            "2 messages came after this reply was written:",
            'Dee Sample: "And the south?"', "Dee Sample: (no words)"])

    def test_of_many_the_last_ones_are_shown(self):
        self.assertEqual(self.says("single"), ["1 message came after this reply was written:",
                                               'Dee Sample: "Never mind."'])
        self.assertEqual(self.says("busy"), [
            "12 messages came after this reply was written. The last 3:",
            *(f'Dee Sample: "Part {number}."' for number in (9, 10, 11))])

    def test_a_message_that_its_author_deleted_is_not_counted_and_shows_nothing_it_held(self):
        """The view says that there was one, when and by whom."""
        self.assertEqual(self.says("taken"), ["1 message came after this reply was written:",
                                              'Dee Sample: "Never mind."'])
        seen = self.seen[str(self.taken)]
        [_, before, after, last] = seen["messages"]
        for deleted in (before, after):
            self.assertTrue(deleted[0].endswith(", from Dee Sample"), deleted)
            self.assertEqual(deleted[1:], ["deleted by its author"])
        self.assertEqual(last[1:], ["Never mind."])
        self.assertNotIn(WRONG, seen["whole"])

    def test_a_reply_that_rests_on_a_deleted_message_says_that_it_was_deleted(self):
        """In the place of its words. The link leads to where the view says it as well."""
        [[number, place, address, words]] = self.seen[str(self.taken)]["rests"]
        self.assertEqual((number, words), ("1", "deleted by its author"))
        self.assertTrue(place.startswith("In this chat at "), place)
        self.assertIn(f"task={self.taken}", address)

    def test_what_the_person_wrote_themselves_makes_no_reply_old(self):
        self.assertEqual(self.says("quiet"), [])

    def test_from_the_next_day_on_the_days_in_it_are_to_be_read_again(self):
        """"Tomorrow" was another day when the reply was written."""
        self.assertEqual(self.seen[str(self.quiet)]["written"],
                         f"Written at {minute(self.made)} by your agent.")
        self.assertEqual(self.seen["next"], f"Written on Thursday, December 24 at "
                         f"{minute(self.made)} by your agent. Read the days in it once more.")


class MarksPlaced(Placed):
    """The longest that can be marked, on the button as well, and what came since."""

    @classmethod
    def filed(cls):
        cls.count = cls.ask(5, ASKED, UNBROKEN, NORTH, UNBROKEN[::-1])
        long = "W" * 60 + "17"
        cls.settle(cls.count, text=f"{cls.LONG} It is {long}, or on Friday {long[::-1]}.\n"
                                   + cls.LONG * 5)
        cls.clock.now += 60
        number = int(cls.clock.now * 1000) - SINCE
        cls.deliver(said(number, UNBROKEN * 2, UNBROKEN), said(number + 1, cls.LONG * 3),
                    title=UNBROKEN[::-1])


class MarksInAVeryNarrowWindow(MarksPlaced):
    WINDOW, PAGE = (500, 900), 360


class MarksAt175Percent(MarksPlaced):
    WINDOW, PAGE, SCALE = (823, 514), 823, 1.75


class MarksAt200Percent(MarksPlaced):
    WINDOW, PAGE, SCALE = (720, 450), 720, 2


del Placed


if __name__ == "__main__":
    unittest.main()
