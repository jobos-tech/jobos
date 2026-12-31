"""A task that nobody wrote in a chat on the page's view of tasks, as a headless Chrome shows it: a
run of what the person has repeated (`jobos.server.series`), alone and as a part of another task,
and what an agent left over (`jobos.server.left_over`).

The server, the Chrome and the lines of the test's own are those of `tests/page_replies_case.py`.
Every message, name and title here is made up.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import tempfile
import unittest

from tests.page_replies_case import NORTH, Replied
from tests.test_page_browser import chrome
from tests.test_page_tasks_word import SAYING

TEXT = "Put the numbers of yesterday\ninto the <b>sheet</b>."


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Runs(Replied):
    BUDGET = 60_000
    STEPS = SAYING + """
    /* What the view of a task says, and what can be pressed there. */
    const view = function (number) {
      return { says: Array.from(item(number).querySelectorAll("h3, .none, .words")).filter(visible)
                 .map(function (one) { return one.textContent; }),
               buttons: texts(item(number).querySelectorAll("button")) };
    };
    seen.line = item(<repeated>).querySelector("button").textContent;
    await open(<repeated>);
    seen.repeated = view(<repeated>);
    seen.bold = item(<repeated>).querySelectorAll(".words b").length;
    await open(<leads>);
    seen.leads = view(<leads>);
    seen.part = item(<leads>).querySelector(".rests a.place").textContent;
    await open(<left>);
    seen.left = view(<left>);
    await press(button(<left>, "Not needed"));
    seen.asks = sent.length;
    await press(button(<left>, "Not needed"));
    seen.sent = sent.splice(0);
    """

    @classmethod
    def filed(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.store.autopilot.set("acme", on=True, instructions="Notes only.", folder=folder.name)
        cls.repeated, cls.part = (cls.store.series.add("acme", text, "weekday", "08:00", None,
                                                      "command")["task"]
                                 for text in (TEXT, "Count the boxes."))
        cls.leads = cls.ask(5, "Can you count the boxes?", chat=NORTH, title="Ben Sample")
        done = cls.ask(6, "Can you put the numbers in?", chat=NORTH, title="Ben Sample")
        pilot, turn = cls.store.autopilot, cls.store.autopilot.hand_over("acme", done, None, "page")
        with cls.store.transaction() as db:
            cls.store.left_over.file(pilot, db, pilot._turn("acme", turn),
                                     [("Ask Ben for those of December.", None)], cls.clock.now)
            cls.left = db.execute("SELECT MAX(id) FROM tasks").fetchone()[0]
        cls.tasks.same("acme", cls.leads, cls.part)

    def test_its_line_says_what_it_comes_from(self):
        """The clock of this job has no name."""
        self.assertIn("Every weekday at 08:00  Put", self.seen["line"])
        self.assertIn("Put the numbers of yesterday into the <b>sheet</b>.", self.seen["line"])
        self.assertNotIn("\u201cPut", self.seen["line"], "nobody said it, so it is no quotation")

    def test_its_view_has_the_words_and_nothing_of_a_chat(self):
        says, buttons = self.seen["repeated"]["says"], self.seen["repeated"]["buttons"]
        self.assertEqual(says[says.index("What is to be done") + 1], TEXT)
        self.assertEqual(self.seen["bold"], 0)
        for of_a_chat in ("The message", "Nothing was said after it.", "It has no draft yet."):
            self.assertNotIn(of_a_chat, says)
        self.assertNotIn("No reply needed", buttons)
        self.assertIn("Not needed", buttons)

    def test_what_was_left_over_can_be_called_not_needed(self):
        """Pressed twice, as every button that takes a task off the list."""
        left = self.seen["left"]
        self.assertIn("Ask Ben for those of December.", left["says"])
        self.assertLess(left["buttons"].index("Done"), left["buttons"].index("Not needed"))
        self.assertEqual((self.seen["asks"], self.seen["sent"]),
                         (0, [[f"tasks/{self.left}/close", {"why": "dismissed"}]]))

    def test_a_message_that_it_is_part_of_has_both(self):
        self.assertIn("The message", self.seen["leads"]["says"])
        self.assertIn("No reply needed", self.seen["leads"]["buttons"])
        self.assertEqual(self.seen["part"], "Every weekday at 08:00")


if __name__ == "__main__":
    unittest.main()
