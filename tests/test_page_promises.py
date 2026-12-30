"""What the page says of something that the person promised (`jobos.server.promises`), as a headless
Chrome shows it: its line on the list of tasks, its view, and what the person can do there. Every
message, name and statement here is made up.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest

from tests.page_replies_case import NORTH, Replied, minute
from tests.promises_case import CREW, noted
from tests.test_page_browser import chrome
from tests.test_page_tasks_word import SAYING, WAITS

BEGAN = 1773482580
"""2026-03-14 10:03 UTC, a Saturday."""

UNREAD = "Noted by your agent, not checked by you. Memory has it to accept or correct."

SHOWN = SAYING + """
    /* The line of a task, part by part. */
    function lineOf(number) {
      return [".who", ".where", ".words", ".stands"].map(function (part) {
        return item(number).querySelector(".line " + part).textContent; });
    }
    /* The statement in the view of a promise. */
    function promise(number) {
      const place = item(number).querySelector(".said .place");
      return { heads: says(number, ".said h3"), place: place && place.textContent,
               href: place && place.getAttribute("href"), words: says(number, ".said .words"),
               quote: says(number, ".said .quote"), labels: says(number, ".said .label"),
               buttons: buttons(number), order: order(number), under: under(number) };
    }
"""


class Promised(Replied):
    @classmethod
    def promise(cls, name: str, *, began=BEGAN, **more) -> None:
        """An agent notes what the person promised, a day later where that was in no meeting. The
        number of the line and the identifier of the statement are kept by that name."""
        number = noted(cls.store, cls.laptop, (began or BEGAN + 86400) + 2305, began=began, **more)
        setattr(cls, name, number)
        cls.of[name] = cls.tasks.task("acme", number)["message"]

    @classmethod
    def filed(cls):
        cls.of = {}
        cls.promise("one")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Shown(Promised):
    STEPS = SHOWN + """
    seen.lines = [<one>, <paper>, <lost>, <day>, <away>, <asked>].map(lineOf);
    seen.headed = heads("#open");
    await open(<one>);
    seen.one = promise(<one>);
    await open(<paper>);
    seen.paper = promise(<paper>);
    await open(<away>);
    seen.away = promise(<away>);
    await open(<lost>);
    seen.lost = promise(<lost>);
    await open(<day>);
    seen.day = promise(<day>);
    await open(<asked>);
    seen.parts = [says(<asked>, ".parts h3"), says(<asked>, ".parts .place, .parts .words"),
      item(<asked>).querySelector(".parts .place").getAttribute("href"),
      says(<asked>, ".said h3"), order(<asked>)];
    seen.reply = says(<asked>, ".asks button");
    """

    @classmethod
    def filed(cls):
        super().filed()
        note, _ = cls.store.notes.write("acme", {"kind": "document", "title": "<b>Call</b>",
                                                 "text": "I send it."})
        document = {"source": "document", "client": None, "side": None, "accepted": 1.0}
        cls.promise("paper", began=None, note=note["id"], text="Send Ada the names.", **document)
        cls.promise("lost", began=None, note="n_gone", text="Send Ada the plan.", **document)
        cls.promise("day", began=None, source="day", client=None, side=None, quote=None,
                    day="2026-03-13", text="Send Ada the key.", accepted=1.0)
        cls.promise("away", began=None, text="Send Ada the count.")
        cls.promise("part", began=BEGAN + 7200, text="Send Ben the crew list.")
        cls.asked = cls.ask(5, "Can you send me the crew list?", chat=NORTH, title="Ben Sample")
        cls.settle(cls.asked, outcome="to_do", to_do="Send it.", same_as=cls.part)
        cls.store.looks.next("acme", False, cls.clock.now)

    def test_the_line_says_that_it_was_promised_and_where(self):
        """The words of a statement stand in no quotation marks, because nobody said them like that.
        A title is what others wrote, and makes no element."""
        self.assertEqual(self.seen["lines"], [
            ["You promised it", f"Sat, Mar 14, {minute(BEGAN)}", CREW["text"],
             "not checked by you"],
            ["You promised it", "<b>Call</b>", "Send Ada the names.", ""],
            ["You promised it", "a document", "Send Ada the plan.", ""],
            ["You promised it", "Fri, Mar 13", "Send Ada the key.", ""],
            ["You promised it", f"Sun, Mar 15, {minute(BEGAN + 2305)}", "Send Ada the count.",
             "not checked by you"],
            ["Ben Sample", "", '"Can you send me the crew list?"', "to do, you promised it too"]])
        self.assertEqual([head[0] for head in self.seen["headed"]], ["Yours · 6"])

    def test_the_view_has_the_words_and_the_way_to_where_they_were_said(self):
        """It has no word of a reply and none of a chat."""
        one = self.seen["one"]
        self.assertEqual({key: one[key] for key in ("heads", "place", "words", "quote", "labels",
                                                    "buttons", "order", "under")}, {
            "heads": ["What you promised"], "words": [CREW["text"]], "quote": [CREW["quote"]],
            "place": f"You promised it, meeting of Saturday, March 14, {minute(BEGAN)}",
            "labels": ["in the words:", UNREAD], "buttons": ["Done", "Not mine", WAITS],
            "order": ["beside", "said", "parts", "drafts", "word", "dismiss"], "under": []})
        self.assertEqual(one["href"], f"#job=acme&view=timeline&client={self.laptop.id}"
                                      f"&at={BEGAN + 2305}&task={self.one}")

    def test_there_is_no_way_to_what_is_no_meeting_or_is_gone(self):
        self.assertEqual([(one["place"], one["href"], one["labels"]) for one in
                          (self.seen[name] for name in ("paper", "lost", "day", "away"))], [
            ("You promised it, document <b>Call</b>", None, ["in the words:"]),
            ("You promised it, document that is gone", None, ["in the words:"]),
            ("You promised it, noted for Friday, March 13", None, []),
            (f"You promised it, meeting of Sunday, March 15, {minute(BEGAN + 2305)}", None,
             ["in the words:", UNREAD])])

    def test_at_the_message_about_the_same_thing_it_is_a_part_with_its_words(self):
        """The message leads, and keeps its chat and its reply."""
        heads, says, href, said, order = self.seen["parts"]
        self.assertEqual((heads, says), (["Also part of this task"], [
            f"You promised it, meeting of Saturday, March 14, {minute(BEGAN + 7200)}",
            "Send Ben the crew list."]))
        self.assertEqual(href, f"#job=acme&view=tasks&task={self.part}")
        self.assertEqual(said[0], "The message")
        self.assertIn("follows", order)
        self.assertEqual(self.seen["reply"], ["Draft a reply"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Changed(Promised):
    STEPS = SHOWN + """
    async function meant(button) {
      button.click();
      await sleep(600);
      await press(button);
    }
    await open(<one>);
    await meant(button(<one>, "Done"));
    seen.left = all("#open .task").map(function (one) {
      return one.querySelector(".number").textContent; });
    await open(<his>);
    await meant(button(<his>, "Not mine"));
    seen.none = all("#open .task").length;
    seen.sent = sent.slice();
    await openClosed(<one>);
    seen.done = [promise(<one>), says(<one>, ".again button"), lineOf(<one>)[3]];
    await openClosed(<his>);
    seen.his = [promise(<his>), says(<his>, ".again button"), lineOf(<his>)[3]];
    """

    @classmethod
    def filed(cls):
        super().filed()
        cls.promise("his", began=None, text="Send Ada the names.")

    def test_done_closes_the_line_and_the_memory_keeps_the_promise(self):
        self.assertEqual(self.seen["sent"][0], [f"tasks/{self.one}/close", {"why": "done"}])
        self.assertEqual(self.seen["left"], [str(self.his)])
        view, again, stands = self.seen["done"]
        self.assertEqual((view["heads"], view["buttons"], again, stands), (
            ["What you promised"], [], ["Open again"], "closed: it is done"))
        kept = self.store.statements.one("acme", self.of["one"])
        self.assertEqual((kept["whose"], kept["withdrawn"], kept["changes"]), ("me", None, []))

    def test_not_mine_says_so_of_the_statement_as_a_correction_in_memory_does(self):
        """The line goes with it, and comes back with the statement alone."""
        self.assertEqual(self.seen["sent"][1:], [
            [f"statements/{self.of['his']}/correct", {"whose": ""}]])
        self.assertEqual(self.seen["none"], 0)
        view, again, stands = self.seen["his"]
        self.assertEqual((view["heads"], view["buttons"], view["labels"], again, stands), (
            ["The statement"], [], ["in the words:"], [],
            "closed: it is no promise of yours any more"))
        self.assertTrue(view["place"].startswith("It was noted as a promise of yours, meeting of"))
        kept = self.store.statements.one("acme", self.of["his"])
        self.assertEqual((kept["whose"], kept["standing"], kept["withdrawn"]),
                         ("", "accepted", None))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OnlyLooked(Promised):
    READ_ONLY = True
    STEPS = SHOWN + """
    await open(<one>);
    seen.buttons = buttons(<one>);
    seen.says = says(<one>, ".dismiss code, .dismiss p:not(.command)");
    seen.sent = sent.length;
    """

    def test_a_page_that_only_reads_gives_the_command_that_takes_it_off(self):
        self.assertEqual((self.seen["buttons"], self.seen["sent"]), (["Copy the command"], 0))
        self.assertEqual(self.seen["says"][-1], f"jobos server dismiss acme {self.one}")


if __name__ == "__main__":
    unittest.main()
