"""What the page says of something that the person promised (`jobos.server.promises`), as a headless
Chrome shows it: its line on the list of tasks, its view, and what the person can do there. Every
message, name and statement here is made up.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest

from tests.page_replies_case import NORTH, Replied, minute
from tests.promises_case import CREW, noted
from tests.test_page_browser import chrome
from tests.test_page_tasks_reply import Placed
from tests.test_page_tasks_word import SAME, SAYING, WAITS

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
            "labels": ["in the words:", UNREAD], "buttons": ["Done", "Not mine", WAITS, SAME],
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
class Corrected(Promised):
    STEPS = SHOWN + """
    await open(<one>);
    await change();
    one("#again").click();
    await sleep(600);
    seen.one = promise(<one>);
    seen.line = lineOf(<one>);
    """

    @classmethod
    def filed(cls):
        super().filed()
        cls.changes = iter([lambda: cls.store.statements.correct(
            "acme", cls.of["one"], {"text": "Send Ada the roster."}, "command")])

    def test_a_correction_shows_in_the_open_task_and_adds_no_button(self):
        one = self.seen["one"]
        self.assertEqual((one["words"], one["labels"], one["buttons"], self.seen["line"][2:]), (
            ["Send Ada the roster."], ["in the words:"], ["Done", "Not mine", WAITS],
            ["Send Ada the roster.", ""]))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class TheSame(Promised):
    """The person says that a message is about what they promised, and takes that back."""

    BUDGET = 200_000
    STEPS = SHOWN + """
    /* The form of the open task in which one of the others is chosen. */
    function form() { return one(".whole .same"); }
    await open(<one>);
    const same = button(<one>, "The same as ...");
    seen.before = [visible(form()), same.getAttribute("aria-expanded")];
    await press(same);
    const which = form().querySelector("select");
    seen.form = { shows: visible(form()), label: which.labels[0].textContent,
                  options: Array.from(which.options).map(function (each) { return each.text; }),
                  place: document.activeElement === which,
                  buttons: buttons(<one>).slice(-2), says: says(<one>, ".same .hint"),
                  open: same.getAttribute("aria-expanded"), bold: which.querySelector("b") };
    /* What comes by itself moves nothing while they choose. */
    which.value = "<asked>";
    await change();
    await sleep(61000);
    seen.chooses = [which.value, which.options.length, heads("#open")];
    await press(button(<one>, "Cancel"));
    await sleep(600);
    seen.cancel = [visible(form()), document.activeElement === same, sent.length,
                   heads("#open")];
    await press(same);
    seen.anew = which.options.length;
    which.value = "<asked>";
    answers = { error: "server" };
    form().requestSubmit();
    await sleep(600);
    seen.fails = [sent.splice(0).length, visible(form()), which.value,
                  says(<one>, ".dismiss .trouble").join("") !== ""];
    answers = null;
    await press(button(<one>, "They are the same"));
    seen.joined = { sent: sent.splice(0), heads: heads("#open"),
                    open: item(<asked>).querySelector(".line").getAttribute("aria-expanded"),
                    parts: says(<asked>, ".parts .words"), aloud: one("#copied").textContent,
                    address: location.hash };
    await openClosed(<one>);
    seen.part = buttons(<one>);
    await open(<asked>);
    await press(button(<asked>, "Make it a task of its own"));
    seen.parted = [sent.splice(0), heads("#open"), says(<asked>, ".parts h3")];
    await press(button(<asked>, "Done"));
    await press(button(<asked>, "Done?"));
    await open(<late>);
    await press(button(<late>, "Done"));
    await press(button(<late>, "Done?"));
    await open(<one>);
    seen.alone = buttons(<one>);
    """

    @classmethod
    def filed(cls):
        super().filed()
        cls.asked = cls.ask(5, "<b>Can</b> you send me the crew list?", chat=NORTH,
                            title="Ben Sample")
        cls.tasks.close("acme", cls.ask(6, "I have found it.", chat="19:other@thread.v2"), "done")
        cls.late = cls.asked + 2

        def comes():
            assert cls.ask(7, "And the plan?", chat="19:late@thread.v2") == cls.late
        cls.changes = iter([comes])

    def test_the_form_offers_the_other_open_tasks(self):
        """Not the task itself, and none that is closed. A message makes no element."""
        self.assertEqual(self.seen["before"], [False, "false"])
        self.assertEqual(self.seen["form"], {
            "shows": True, "label": "Which one is the same?", "place": True, "open": "true",
            "options": [f'{self.asked} · Ben Sample: "<b>Can</b> you send me the crew list?"'],
            "buttons": ["They are the same", "Cancel"], "bold": None,
            "says": ["Both are one line then. Each can be made a task of its own again."]})

    def test_nothing_moves_while_one_is_chosen(self):
        lines = [["New · 1", str(self.asked)], ["Yours · 1", str(self.one)]]
        self.assertEqual(self.seen["chooses"], [str(self.asked), 1, lines])
        shows, place, sent, heads = self.seen["cancel"]
        self.assertEqual((shows, place, sent, heads[0]), (
            False, True, 0, ["New · 2", str(self.late), str(self.asked)]))
        self.assertEqual(self.seen["anew"], 2)

    def test_what_the_server_does_not_do_is_said_and_the_choice_stays(self):
        self.assertEqual(self.seen["fails"], [1, True, str(self.asked), True])

    def test_both_are_one_line_and_the_message_is_open_then(self):
        joined = self.seen["joined"]
        self.assertEqual(joined["sent"], [[f"tasks/{self.one}/same", {"as": self.asked}]])
        self.assertEqual((joined["heads"], joined["open"], joined["parts"]), (
            [["New · 2", str(self.late), str(self.asked)]], "true", [CREW["text"]]))
        self.assertEqual(joined["aloud"], f"Tasks {self.one} and {self.asked} are one line now, "
                                          f"that of task {self.asked}.")
        self.assertIn(f"task={self.asked}", joined["address"])

    def test_a_part_is_the_same_as_nothing_else_until_it_is_a_task_of_its_own(self):
        self.assertNotIn(SAME, self.seen["part"])
        self.assertIn("Make it a task of its own", self.seen["part"])
        sent, heads, parts = self.seen["parted"]
        self.assertEqual((sent, heads, parts), ([[f"tasks/{self.one}/mine", {}]], [
            ["New · 2", str(self.late), str(self.asked)], ["Yours · 1", str(self.one)]], []))

    def test_there_is_no_such_button_where_no_other_task_is_open(self):
        self.assertEqual(self.seen["alone"], ["Done", "Not mine", WAITS])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NoneOnTheList(Promised):
    STEPS = SHOWN + """
    function none() {
      return visible(one("#promises")) && one("#promises").textContent;
    }
    async function again() {
      await change();
      one("#again").click();
      await sleep(600);
      return none();
    }
    seen.off = none();
    seen.noted = await again();
    seen.closed = await again();
    seen.reads = await again();
    """

    @classmethod
    def filed(cls):
        cls.of = {}
        cls.ask(5, "Can you send me the crew list?", chat=NORTH, title="Ben Sample")
        cls.changes = iter([
            lambda: cls.promise("one"), lambda: cls.tasks.close("acme", cls.one, "done"),
            lambda: cls.store.job_settings.change("acme", {"read_meetings": True}, "command")])

    def test_the_list_says_so_where_no_agent_looks_for_them_and_there_is_none(self):
        says = ("Promises in meetings are not on this list. jobos server job set acme "
                "--read-meetings on has the daily pass find them.")
        self.assertEqual([self.seen[key] for key in ("off", "noted", "closed", "reads")],
                         [says, False, says, False])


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


class PromisePlaced(Placed):
    """A promise with the longest that can stand in it, open with both of its forms, beside a message
    with the longest that one can have."""

    STEPS = Placed.STEPS.partition("    /* By how many pixels")[0].replace(
        "    const own = field(<count>);\n", "") + """
    for (const says of ["I wait for somebody", "The same as ..."]) {
      button(<count>, says).click();
      await sleep(600);
    }
    seen.forms = all(".whole form").filter(visible).length;
    seen.outside = outside();
    seen.low = all(".whole form button, .whole form input, .whole form select, .dismiss button")
      .filter(visible).filter(function (one) {
        return one.getBoundingClientRect().height < 43.5;
      }).length;
    """

    @classmethod
    def filed(cls):
        note, _ = cls.store.notes.write("acme", {"kind": "document", "title": "W" * 200,
                                                 "text": "I send it."})
        cls.count = noted(cls.store, cls.laptop, 1.0, text="W" * 300, quote="M" * 300,
                          source="document", client=None, side=None, note=note["id"])
        cls.asked = cls.ask(5, " ".join(["W" * 90] * 4), "M" * 120, NORTH, "W" * 120)
        cls.settle(cls.count, outcome="to_do", to_do="W" * 200, by="2026-12-24")

    def test_nothing_is_cut_and_nothing_lies_outside_the_window(self):
        self.assertEqual((self.seen["forms"], self.seen["outside"]), (2, []))
        if self.WINDOW[0] < 992:
            self.assertEqual(self.seen["low"], 0, "a finger meets each of them")

    test_the_whole_reply_is_in_sight_whatever_stands_in_it = None


class PromiseInAVeryNarrowWindow(PromisePlaced):
    WINDOW, PAGE = (500, 900), 360


del Placed


if __name__ == "__main__":
    unittest.main()
