"""What a person types into a reply on the page's view of tasks is theirs until they put it away, as
a headless Chrome shows it: whatever comes from the server or fails, and wherever on the page they
go meanwhile. And what stands beside the field goes on being right.

The replies are stored as an agent in a chat stores them (`tests/page_replies_case.py`). Every
message, name and reply here is made up.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest

from tests.page_replies_case import ASKED, KEPT, NEWS, NORTH, Replied
from tests.test_page_browser import chrome
from tests.test_page_tasks_reply import MET
from tests.test_server_tasks import SINCE, own, said

STAYS = " What you typed stays here until you put it away."
AGAIN = "You changed what your agent wrote." + STAYS
NEWER = "Your agent has written a newer reply." + STAYS
OVER = "This reply awaits you no longer." + STAYS
AGENTS = "No, those are apart."
FAILED = "The server answered: status 500."
DELETED = "deleted by its author"

SEES = """
    const line = function (number) { return item(number).querySelector(".line"); };
    /* What stands in the fields of a task, and what the view says under them. */
    function stands(number) {
      return { values: Array.from(reply(number).querySelectorAll("textarea")).filter(visible).map(
                 function (one) { return one.value; }),
               says: texts(reply(number).querySelectorAll(".over p, .notes > *")) };
    }
    async function folds(number) {
      line(number).click();
      await sleep(600);
    }
    async function asks() {
      one("#again").focus();
      one("#again").click();
      await sleep(600);
    }
    async function leaves() {
      document.activeElement.blur();
      await sleep(1500);
    }
    async function away(number) {
      button(number, "Put it away").focus();
      button(number, "Put it away").click();
      await sleep(600);
    }
    async function named(number) {
      location.hash = "#job=acme&view=tasks&task=" + number;
      await sleep(600);
    }
    const real = window.fetch;
"""


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Kept(Replied):
    """The person types into a reply, and the page or the server takes the field from them."""

    BUDGET = 200_000
    STEPS = SEES + """
    /* They fold the task up, open another one, and look at another job. */
    await open(<count>);
    type(field(<count>), "Typed by hand.");
    seen.typing = stands(<count>);
    await folds(<count>);
    seen.folded = all("#open textarea").length;
    await open(<count>);
    seen.again = stands(<count>);
    await open(<other>);
    seen.other = stands(<other>);
    await open(<count>);
    seen.back = stands(<count>);
    for (const job of ["globex", "acme"]) {
      one("#job").value = job;
      one("#job").dispatchEvent(new Event("change"));
      await sleep(600);
    }
    await open(<count>);
    seen.job = stands(<count>);
    await away(<count>);
    seen.put = Object.assign(stands(<count>),
                             { place: document.activeElement === field(<count>) });
    await folds(<count>);
    await open(<count>);
    seen.agents = stands(<count>);
    type(field(<count>), "Typed and taken back.");
    type(field(<count>), "<AGENTS>");
    await folds(<count>);
    await open(<count>);
    seen.same = stands(<count>);

    /* The server fails to say anything of the open task. */
    const first = field(<count>);
    type(first, "Typed before it failed.");
    window.fetch = function (address, more) {
      return String(address).endsWith("/tasks/<count>")
        ? Promise.resolve(new Response(JSON.stringify({ error: "server" }), { status: 500 }))
        : real.call(window, address, more);
    };
    await asks();
    seen.failed = Object.assign(stands(<count>), { same: field(<count>) === first,
      said: one("#unopened").textContent, open: location.hash.includes("task=<count>") });
    const fails = window.fetch;
    window.fetch = real;
    await asks();
    seen.answered = one("#unopened").textContent;
    window.fetch = fails;
    await folds(<count>);
    await folds(<count>);
    seen.none = { fields: all("#open textarea").length, said: one("#unopened").textContent,
                  open: location.hash.includes("task=") };
    window.fetch = real;
    await open(<count>);
    seen.mended = Object.assign(stands(<count>), { said: one("#unopened").textContent });
    window.fetch = function () { return Promise.reject(new TypeError("no server")); };
    await asks();
    window.fetch = real;
    await asks();
    seen.reached = stands(<count>);

    /* The answer to Done takes its time, and they type on meanwhile. */
    const slow = [];
    window.fetch = async function (address, more) {
      const answer = await real.call(window, address, more);
      if (String(address).endsWith("/close")) {
        await new Promise(function (done) { slow.push(done); });
      }
      return answer;
    };
    async function done(number) {
      button(number, "Done").click();
      await sleep(600);
      button(number, "Done").click();
      await sleep(600);
    }
    await done(<count>);
    const field_ = field(<count>);
    type(field_, "Typed after Done.");
    const lies = field_.getBoundingClientRect().top;
    slow.pop()();
    await sleep(1500);
    seen.slow = Object.assign(stands(<count>), { same: field(<count>) === field_,
      moved: field_.getBoundingClientRect().top - lies, place: document.activeElement === field_ });
    await leaves();
    seen.done = Object.assign(stands(<count>), { stands: view(<count>).stands });
    await folds(<count>);
    seen.left = numbers();
    await named(<count>);
    seen.closed = stands(<count>);
    await away(<count>);
    seen.over = stands(<count>);

    /* Without their hands in the field the task goes when it is done. */
    await open(<other>);
    await done(<other>);
    slow.pop()();
    await sleep(600);
    seen.goes = numbers();
    """

    @classmethod
    def filed(cls):
        cls.other = cls.ask(4, "Are you there after lunch?", "Ada Example", "19:ada@thread.v2",
                            "Ada Example")
        cls.settle(cls.other, text="Yes, from two on.")
        cls.count = cls.ask(5, ASKED, chat=NORTH, title="Ben Sample")
        cls.settle(cls.count, text=AGENTS)

    @classmethod
    def steps(cls):
        return super().steps().replace("<AGENTS>", AGENTS)

    def test_what_was_typed_is_there_when_the_task_is_opened_again(self):
        """After the task was folded up, after another one was opened, and after another job. The
        view says whose words these are, and what was typed is in no other field."""
        self.assertEqual(self.seen["typing"], {"values": ["Typed by hand."], "says": [KEPT]})
        self.assertEqual(self.seen["folded"], 0)
        for name in ("again", "back", "job"):
            with self.subTest(after=name):
                self.assertEqual(self.seen[name], {"values": ["Typed by hand."],
                                                   "says": [AGAIN, KEPT]})
        self.assertEqual(self.seen["other"], {"values": ["Yes, from two on."], "says": [KEPT]})

    def test_once_it_is_put_away_the_words_of_the_agent_are_back(self):
        agents = {"values": [AGENTS], "says": [KEPT]}
        self.assertEqual(self.seen["put"], {**agents, "place": True})
        self.assertEqual((self.seen["agents"], self.seen["same"]), (agents, agents),
                         "and nothing is kept of what the person took back themselves")

    def test_a_request_that_fails_leaves_the_open_task_as_it_is(self):
        """The error stands above. A task that was not shown yet is closed again with it."""
        self.assertEqual(self.seen["failed"], {
            "values": ["Typed before it failed."], "says": [KEPT], "same": True, "said": FAILED,
            "open": True})
        self.assertEqual(self.seen["answered"], "", "it goes with the next answer")
        self.assertEqual(self.seen["none"], {"fields": 0, "said": FAILED, "open": False})
        self.assertEqual(self.seen["mended"], {"values": ["Typed before it failed."], "said": "",
                                               "says": [AGAIN, KEPT]})
        self.assertEqual(self.seen["reached"]["values"], ["Typed before it failed."])

    def test_a_task_that_is_done_stays_open_while_the_person_types_on(self):
        """Nothing moves under their hands, and what they typed waits for them afterward."""
        self.assertEqual(self.seen["slow"], {
            "values": ["Typed after Done."], "says": [AGAIN, NEWS], "same": True, "moved": 0,
            "place": True})
        over = {"values": ["Typed after Done."], "says": [OVER, KEPT]}
        self.assertEqual(self.seen["done"], {**over, "stands": "closed: it is done"})
        self.assertNotIn(str(self.count), self.seen["left"])
        self.assertEqual(self.seen["closed"], over, "also when the closed task is opened again")
        self.assertEqual(self.seen["over"], {"values": [], "says": []})
        self.assertEqual(self.seen["goes"], [], "without their hands in a field it goes at once")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Beside(Replied):
    """A reply that the person has changed, while the talk around it goes on: a message comes, and
    then another one, a newer reply, and the message on which the first one rests is deleted."""

    STEPS = SEES + """
    function beside(number) {
      return Object.assign(stands(number), {
        since: texts(reply(number).querySelectorAll(".since p")),
        rests: rests(number).map(function (one) { return one[3]; }) });
    }
    async function follow(link) {
      line(<count>).focus();
      link.click();
      await sleep(20);
      const here = document.activeElement;
      return [here.className, here.isConnected, texts(here.querySelectorAll(".words, .label"))];
    }
    await open(<count>);
    const link = reply(<count>).querySelector(".rests a");
    await change();
    await asks();
    seen.same = reply(<count>).querySelector(".rests a") === link;
    seen.found = await follow(link);

    const own = field(<count>);
    type(own, "Changed by hand.");
    button(<count>, "Copy").click();
    await sleep(20);
    await change();
    await asks();
    seen.changed = Object.assign(beside(<count>), { same: field(<count>) === own });
    seen.deleted = await follow(reply(<count>).querySelector(".rests a"));
    await away(<count>);
    seen.newer = beside(<count>);
    button(<count>, "Copy").focus();
    await change();
    one("#again").click();
    await sleep(600);
    seen.next = Object.assign(stands(<count>), { place: document.activeElement === line(<count>) });
    """

    @classmethod
    def filed(cls):
        first = said(1, "Returns have a shelf of their own.", context=True)
        cls.deliver(first)
        cls.count = cls.ask(5, ASKED, chat=NORTH, title="Ben Sample")
        cls.settle(cls.count, text=AGENTS, things=[
            {"kind": "chat", "message": first["id"], "at": first["sent"] / 1000,
             "quote": first["text"]}, cls.stated("s_1", MET)])

        def later(text):
            return said(int(cls.clock.now * 1000) + 5000 - SINCE, text)

        def second():
            cls.deliver(later("The south as well."),
                        {**first, "text": "", "author": "", "gone": True})
            cls.settle(cls.count, text="They are apart since Monday.")

        cls.changes = iter((lambda: cls.deliver(later("And where are they?")), second,
                            lambda: cls.settle(cls.count, text="They are apart now.")))

    def test_a_link_leads_to_its_message_also_after_the_talk_was_written_anew(self):
        self.assertTrue(self.seen["same"], "what the reply rests on is the same")
        self.assertEqual(self.seen["found"],
                         ["message", True, ["Returns have a shelf of their own."]])
        self.assertEqual(self.seen["deleted"], ["message", True, [DELETED]])

    def test_what_stands_beside_a_changed_reply_goes_on_being_right(self):
        """It is copied already, which changes nothing: the text stands nowhere else."""
        self.assertEqual(self.seen["changed"], {
            "values": ["Changed by hand."], "says": [NEWER, KEPT], "same": True,
            "since": ["2 messages came after this reply was written:",
                      'Ben Sample: "And where are they?"', 'Ben Sample: "The south as well."'],
            "rests": [DELETED, '"counted apart"']})
        self.assertEqual(self.seen["newer"], {
            "values": ["They are apart since Monday."], "says": [KEPT], "since": [], "rests": []})

    def test_the_keyboards_place_goes_to_the_line_with_a_reply_that_goes(self):
        self.assertEqual(self.seen["next"], {"values": ["They are apart now."], "says": [KEPT],
                                             "place": True})


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Several(Replied):
    """Replies to choose from of which the person changes one, and texts that they sent."""

    STEPS = SEES + """
    await open(<two>);
    const [yes, no] = reply(<two>).querySelectorAll("textarea");
    type(no, "No, I am away.");
    document.hasFocus = function () { return false; };
    await change();
    one("#again").click();
    await sleep(600);
    seen.two = Object.assign(stands(<two>), { place: document.activeElement === no,
      several: texts(reply(<two>).querySelectorAll(".several")),
      heads: texts(reply(<two>).querySelectorAll("h3 label")) });
    delete document.hasFocus;
    await leaves();
    await away(<two>);
    seen.newer = stands(<two>);

    for (const number of [<same>, <other>]) {
      await open(number);
      type(field(number), "They are apart, and nobody told the warehouse.");
      button(number, "Copy").click();
      await sleep(20);
    }
    type(field(<other>), "They are apart, and I told the warehouse.");
    await change();
    for (const number of [<same>, <other>]) {
      await asks();
      await named(number);
      seen[number] = stands(number);
    }

    /* The browser takes its time to copy, and they type on meanwhile. */
    await open(<slow>);
    const slow = [];
    navigator.clipboard.writeText = function (text) {
      return new Promise(function (done, fails) { slow.push([done, fails]); });
    };
    const copies = button(<slow>, "Copy");
    const own = field(<slow>);
    function says() {
      return [copies.textContent, one("#copied").textContent,
              reply(<slow>).querySelector(".trouble").textContent,
              own.value.slice(own.selectionStart, own.selectionEnd)];
    }
    seen.slow = [];
    for (const [answer, text] of [[0, "Typed on."], [1, "And on."], [0, null], [1, null]]) {
      copies.click();
      if (text !== null) {
        type(own, text);
      }
      slow.pop()[answer]();
      await sleep(20);
      seen.slow.push(says());
    }
    """

    @classmethod
    def filed(cls):
        cls.two = cls.ask(5, "Can you come on Friday?", chat="19:two@thread.v2", title="Ben Sample")
        cls.settle(cls.two, choices=[{"label": "yes", "text": "Yes, gladly."},
                                     {"label": "no", "text": "Not this week."}])
        text = "They are apart, and nobody has told the warehouse."
        for number, name in enumerate(("same", "other", "slow"), 6):
            setattr(cls, name, cls.ask(number, ASKED, chat=f"19:{name}@thread.v2",
                                       title="Ben Sample"))
            cls.settle(getattr(cls, name), text=text)

        def sent():
            for name in ("same", "other"):
                cls.deliver(own(int(cls.clock.now * 1000) + 5000 - SINCE,
                                "They are apart,  and nobody told the warehouse."),
                            chat=f"19:{name}@thread.v2")

        cls.changes = iter((
            lambda: cls.settle(cls.two, choices=[{"label": "yes", "text": "Yes, at nine."},
                                                 {"label": "no", "text": "On Monday."}]), sent))

    def test_of_several_the_one_that_was_changed_stays(self):
        """The others give way to the newer replies. The keyboard's place stays in the field."""
        self.assertEqual(self.seen["two"], {
            "values": ["No, I am away."], "says": [NEWER, KEPT], "place": True, "several": [],
            "heads": ["Your reply: no"]})
        self.assertEqual(self.seen["newer"], {"values": ["Yes, at nine.", "On Monday."],
                                              "says": [KEPT]})

    def test_what_the_person_sent_needs_no_field_any_more(self):
        """It stands in the chat. What they typed after they had copied it does not."""
        self.assertEqual(self.seen[str(self.same)], {"values": [], "says": []})
        self.assertEqual(self.seen[str(self.other)], {
            "values": ["They are apart, and I told the warehouse."], "says": [OVER, KEPT]})

    def test_what_is_said_of_a_copy_is_said_of_the_text_that_was_copied(self):
        """After the person has typed on, neither that it was copied, nor is their text selected
        where the browser refused: the next key would take its place."""
        typed, refused, copied, selected = self.seen["slow"]
        self.assertEqual((typed, refused), (["Copy", "", "", ""],) * 2)
        self.assertEqual(copied, ["Copied", "The text is on the clipboard.", "", ""])
        self.assertEqual((selected[0], selected[3]), ("Copy", "And on."))
        self.assertIn("did not let this page copy", selected[2])


if __name__ == "__main__":
    unittest.main()
