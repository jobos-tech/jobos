"""What the page's view of tasks says where an agent looks at the chats by itself, as a headless
Chrome shows it: which tasks are the person's to look at, why there is no reply yet, how many looks
of the day are used, and the buttons with which the person asks for a reply or sends one back. To
somebody whose agent has never asked for such work the view says nothing of all this.

An agent asks for work as its plugin does, through the records (`jobos.server.looks`), and stores a
reply as `tests/page_replies_case.py` does. Every message, name and reply here is made up.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest

from tests.page_replies_case import Replied
from tests.test_page_browser import chrome
from tests.test_page_tasks_shown import HEADS
from tests.test_page_tasks_word import SAYING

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
        cls.store.clock = cls.clock
        super().records()

    @classmethod
    def asks(cls):
        """An agent asks for work."""
        cls.store.looks.next("acme", False, cls.clock.now)

    @classmethod
    def waits(cls, seconds):
        cls.clock.now += seconds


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


if __name__ == "__main__":
    unittest.main()
