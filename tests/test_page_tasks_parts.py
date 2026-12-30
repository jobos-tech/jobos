"""One reply to several messages on the page's view of tasks, as a headless Chrome shows it. The
first message leads. The others are part of its task and stand on no list, so its view has their
words, and the view of each of them leads to it.

The replies are stored as an agent in a chat stores them (`tests/page_replies_case.py`). Every
message, name and reply here is made up.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest

from tests.page_replies_case import NORTH, Replied
from tests.test_page_browser import chrome
from tests.test_page_tasks_browser import UNBROKEN
from tests.test_page_tasks_reply import Placed
from tests.test_page_tasks_word import CLOSES, SAYING, WAITS

HALLS = "19:halls@thread.v2"
MAKES = "Make it a task of its own"
PARTS = """
    function parts(number) {
      return Array.from(item(number).querySelectorAll(".parts li")).map(function (one) {
        const place = one.querySelector(".place");
        return [one.querySelector(".number").textContent, place.textContent,
                new URLSearchParams(place.getAttribute("href").slice(1)).get("task"),
                one.querySelector(".words").textContent, texts(one.querySelectorAll("button"))];
      });
    }
    const line = function (number) { return item(number).querySelector(".line"); };
    function listed() {
      return texts(all("#open .line .number"));
    }
"""


class Joined(Replied):
    """A reply that answers two messages of one chat and one of another chat, and a second one that
    was sent, with which both of its messages were closed."""

    @classmethod
    def filed(cls):
        cls.first = cls.ask(5, "How many are there?", chat=NORTH, title="Ben Sample")
        cls.second = cls.ask(6, "<b>and</b> the second one?\nIt is new.", chat=NORTH,
                             title="Ben Sample")
        cls.third = cls.ask(7, "How many shelves are there?", "Dee Sample", HALLS, "Halls")
        cls.settle(cls.first, cls.second, same_as=cls.third, text="There are 40, and one is new.")
        cls.shut, cls.with_it = (
            cls.ask(number, "Is it open?", chat="19:shut@thread.v2", title="Eli Example",
                    author="Eli Example") for number in (8, 9))
        cls.settle(cls.shut, cls.with_it, text="Yes.")
        cls.tasks.close("acme", cls.shut, "done")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Parts(Joined):
    BUDGET = 60_000
    STEPS = SAYING + PARTS + """
    seen.listed = listed();
    await open(<first>);
    seen.first = { parts: parts(<first>), heads: says(<first>, ".parts h3"), order: order(<first>),
                   bold: all(".parts b").length };
    /* The number of a task has four digits soon. */
    const number = one(".parts .number");
    number.textContent = "8888";
    const range = document.createRange();
    range.selectNodeContents(number);
    seen.room = one(".parts .place").getBoundingClientRect().left -
      range.getBoundingClientRect().right;
    item(<first>).querySelector(".parts li:last-child .place").click();
    await sleep(600);
    seen.part = { says: says(<third>, ".parts p"), drafts: says(<third>, ".drafts p"),
                  buttons: buttons(<third>), place: document.activeElement === line(<third>),
                  ink: getComputedStyle(item(<third>).querySelector(".parts a")).color ===
                    getComputedStyle(item(<third>).querySelector(".parts p")).color };
    item(<third>).querySelector(".parts a").click();
    await sleep(600);
    seen.back = [location.hash.includes("task=<first>"), document.activeElement === line(<first>),
                 all(".whole").length];

    await press(button(<first>, "Make it"));
    seen.own = { sent: sent.splice(0), parts: parts(<first>).map(function (one) { return one[0]; }),
                 numbers: listed(), aloud: one("#copied").textContent,
                 place: document.activeElement === line(<first>) };
    await openClosed(<third>);
    await press(button(<third>, "Make it"));
    seen.last = { sent: sent.splice(0), says: says(<third>, ".parts p"),
                  drafts: says(<third>, ".drafts p") };
    await open(<first>);
    seen.alone = item(<first>).querySelector(".parts").childElementCount;

    await openClosed(<shut>);
    seen.shut = parts(<shut>);
    await openClosed(<with_it>);
    seen.with_it = says(<with_it>, ".parts p");
    """

    def test_the_words_of_each_part_stand_in_the_task_that_leads(self):
        """What a colleague wrote makes no element. The parts are on no list by themselves. No time
        stands there: when a message came onto the list is not when it was written."""
        self.assertEqual(self.seen["listed"], [str(self.first)])
        first = self.seen["first"]
        self.assertEqual((first["heads"], first["bold"]), (["Also part of this task"], 0))
        [(second, asker, opens, words, takes), (third, other, leads, asks, _)] = first["parts"]
        self.assertEqual((second, opens, words, takes), (
            str(self.second), str(self.second), '"<b>and</b> the second one? It is new."', [MAKES]))
        self.assertEqual(asker, "From Ben Sample")
        self.assertEqual((third, leads, asks), (str(self.third), str(self.third),
                                                '"How many shelves are there?"'))
        self.assertEqual(other, "From Dee Sample in Halls")
        self.assertEqual(first["order"], ["beside", "said", "parts", "reply", "word", "drafts",
                                          "dismiss", "follows"])

    def test_there_is_room_for_the_number_of_a_task(self):
        self.assertGreater(self.seen["room"], 4)

    def test_a_part_leads_to_the_task_that_has_its_reply(self):
        """And does not say that it has none."""
        self.assertEqual(self.seen["part"], {
            "says": [f"This is part of task {self.first} and goes where that one goes."],
            "drafts": [], "buttons": [MAKES, *CLOSES, WAITS], "place": True, "ink": True})
        self.assertEqual(self.seen["back"], [True, True, 1])

    def test_a_part_becomes_a_task_of_its_own_from_either_view(self):
        own = self.seen["own"]
        self.assertEqual(own["sent"], [[f"tasks/{self.second}/mine", {}]])
        self.assertEqual((own["parts"], own["aloud"], own["place"]),
                         ([str(self.third)], f"Task {self.second} is yours.", True))
        self.assertEqual(sorted(own["numbers"]), sorted([str(self.first), str(self.second)]))
        last = self.seen["last"]
        self.assertEqual((last["sent"], last["says"], last["drafts"]),
                         ([[f"tasks/{self.third}/mine", {}]], [], ["It has no draft yet."]))
        self.assertEqual(self.seen["alone"], 0, "nothing is said of parts where there are none")

    def test_the_same_is_said_of_tasks_that_were_closed_together(self):
        [[number, *_, takes]] = self.seen["shut"]
        self.assertEqual((number, takes), (str(self.with_it), [MAKES]))
        self.assertEqual(self.seen["with_it"],
                         [f"This is part of task {self.shut} and goes where that one goes."])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class PartsLooked(Joined):
    """The same with a sign-in that changes nothing."""

    READ_ONLY = True
    STEPS = SAYING + PARTS + """
    await open(<first>);
    seen.first = parts(<first>);
    await openClosed(<third>);
    seen.part = [says(<third>, ".parts p").length, says(<third>, ".parts button").length];
    """

    def test_a_key_that_only_looks_takes_nothing_apart(self):
        self.assertEqual([(number, takes) for number, _, _, _, takes in self.seen["first"]],
                         [(str(self.second), []), (str(self.third), [])])
        self.assertEqual(self.seen["part"], [1, 0])


class PartsPlaced(Placed):
    """The open task with a part whose name, chat and words are the longest that can be."""

    @classmethod
    def filed(cls):
        cls.count = cls.ask(5, UNBROKEN, UNBROKEN, NORTH, UNBROKEN[::-1])
        cls.other = cls.ask(6, UNBROKEN, UNBROKEN, NORTH, UNBROKEN[::-1])
        cls.settle(cls.count, cls.other, text=UNBROKEN)


class PartsInAVeryNarrowWindow(PartsPlaced):
    WINDOW, PAGE = (500, 900), 360


class PartsAt175Percent(PartsPlaced):
    WINDOW, PAGE, SCALE = (823, 514), 823, 1.75


class PartsAt200Percent(PartsPlaced):
    WINDOW, PAGE, SCALE = (720, 450), 720, 2


del Placed


if __name__ == "__main__":
    unittest.main()
