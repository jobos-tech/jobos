"""What the person can choose and say of an open task on the page's view of tasks, as a headless
Chrome shows it: one of several replies, for whom they wait, that a reply was wrong, and that its
words are to be forgotten. And what the view says of a task beside a reply: what is missing for one,
what is to be done and by when, for whom the person waits, and what they sent in its place.

The replies are stored as an agent in a chat stores them (`tests/page_replies_case.py`). Every
message, name and reply here is made up.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest

from jobos.server import drafts
from tests.page_replies_case import ASKED, NEWS, NORTH, Replied
from tests.test_page_browser import chrome
from tests.test_page_tasks_browser import UNBROKEN
from tests.test_page_tasks_reply import MET, Placed
from tests.test_page_tasks_shown import CHAT, linked
from tests.test_server_tasks import SINCE, own, said

LABEL = "<b>no</b>"
WAITS = "I wait for somebody"
SAME = "The same as ..."
WRONG = "This was wrong"
FORGET = "Forget this"
CLOSES = ["No reply needed", "Done", "I do it myself"]

SAYING = """
    /* Every change that the page sends: its address behind that of the job, and its body. The
       server does it, and `answers` can stand in the place of what it says. */
    const sent = [];
    const fetched = window.fetch;
    let answers = null;
    window.fetch = async function (address, more) {
      if (!more || more.method !== "POST") {
        return fetched.call(window, address, more);
      }
      sent.push([address.split("/acme/")[1], JSON.parse(more.body)]);
      if (answers && answers.error) {
        return new Response(JSON.stringify(answers), { status: 500 });
      }
      const answer = await fetched.call(window, address, more);
      return answers ? new Response(JSON.stringify(answers)) : answer;
    };
    async function press(button) {
      button.focus();
      button.click();
      await sleep(600);
    }
    /* A task that the list does not hold is opened by the address. */
    async function openClosed(number) {
      location.hash = "#job=acme&view=tasks&task=" + number;
      await sleep(600);
    }
    /* The buttons that are in sight, but those for the chat and the line of the task. */
    function buttons(number) {
      return texts(item(number).querySelectorAll(".whole button:not(.follows button)"));
    }
    /* What the view says beside the messages, in its order, each part by its element. */
    function says(number, selector) {
      return texts(item(number).querySelectorAll(selector));
    }
    /* The parts of the view, in the order in which they stand there. */
    function order(number) {
      return Array.from(item(number).querySelectorAll(".whole > *")).filter(visible).map(
        function (one) { return one.className; });
    }
    function under(number) {
      return Array.from(item(number).querySelectorAll(".drafts h3, .drafts p")).filter(visible)
        .map(function (one) { return one.textContent; });
    }
"""


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Choices(Replied):
    """Replies of which the person sends one."""

    STEPS = SAYING + """
    function choices(number) {
      return { labels: says(number, ".reply h3 label"), buttons: buttons(number),
               values: Array.from(reply(number).querySelectorAll("textarea")).map(
                 function (one) { return one.value; }),
               first: says(number, ".reply .several"), chat: says(number, ".chat a"),
               rests: rests(number).length, bold: reply(number).querySelectorAll("b").length,
               order: order(number) };
    }
    await open(<two>);
    seen.two = choices(<two>);
    const [yes, no] = reply(<two>).querySelectorAll("textarea");
    const [, second] = reply(<two>).querySelectorAll(".controls .button");
    type(yes, "Yes, in the morning.");
    second.click();
    await sleep(20);
    seen.copied = [wrote.slice(), yes.value];
    type(no, "No.");
    second.click();
    await sleep(20);
    seen.other = wrote.slice(-1)[0];
    await open(<three>);
    seen.three = choices(<three>);
    await openClosed(<taken>);
    seen.taken = { under: under(<taken>), whole: buttons(<taken>), order: order(<taken>) };
    await openClosed(<none>);
    seen.none = under(<none>);
    """

    @classmethod
    def filed(cls):
        def asked(number, *choices, **more):
            name = ("two", "three", "taken", "none")[number - 5]
            task = cls.ask(number, "Can you come on Friday?", chat=f"19:{name}@thread.v2",
                           title="Ben Sample")
            cls.settle(task, choices=[{"label": label, "text": text} for label, text in choices],
                       **more)
            setattr(cls, name, task)
            return cls.clock.now

        asked(5, ("yes", "Yes, gladly."), (LABEL, "Not this week."),
              things=[cls.stated("s_1", MET)])
        linked(cls.tasks, "19:two@thread.v2", link=CHAT)
        asked(6, ("yes", "Yes."), ("no", "No."), ("later", "Next week."))
        cls.written = asked(7, ("yes", "Yes, gladly, on Friday."),
                            ("no", "It does not suit me this week."))
        cls.clock.now += 60
        cls.replied = int(cls.clock.now * 1000)
        cls.deliver(own(cls.replied - SINCE, "It does not suit me this week."),
                    chat="19:taken@thread.v2")
        cls.closed = cls.clock.now
        asked(8, ("yes", "Yes, gladly."), ("no", "Not this week."))
        cls.tasks.close("acme", cls.none, "dismissed")

    def test_each_choice_has_a_field_and_a_button_of_its_own_under_its_label(self):
        """The label is what a model wrote, and makes no element."""
        self.assertEqual(self.seen["two"], {
            "first": ["2 replies to choose from. You send one of them."],
            "labels": ["Your reply: yes", f"Your reply: {LABEL}"],
            "values": ["Yes, gladly.", "Not this week."], "bold": 0, "rests": 1,
            "buttons": ["Copy", "Copy", WRONG, *CLOSES, WAITS, SAME], "chat": ["Open the chat"],
            "order": ["beside", "said", "parts", "reply", "chat", "word", "drafts", "dismiss",
                      "follows"]})
        three = self.seen["three"]
        self.assertEqual((three["first"], three["labels"]), (
            ["3 replies to choose from. You send one of them."],
            ["Your reply: yes", "Your reply: no", "Your reply: later"]))

    def test_each_button_copies_its_own_reply_as_it_stands_there(self):
        self.assertEqual(self.seen["copied"], [["Not this week."], "Yes, in the morning."])
        self.assertEqual(self.seen["other"], "No.")

    def test_of_a_choice_that_was_sent_the_closed_task_says_which_was_not_taken(self):
        [wrote, by, words, sent, his, sends, *others] = self.seen["taken"]["under"]
        self.assertEqual((wrote, words, sent, sends), (
            "What your agent wrote", "It does not suit me this week.", "What you sent",
            "It does not suit me this week."))
        self.assertTrue(by.endswith(", no: sent as it was written"), by)
        self.assertTrue(his.endswith(", your own, as User Name"), his)
        self.assertEqual([others[0], others[2]], ["Drafts", "Yes, gladly, on Friday."])
        self.assertTrue(others[1].endswith(", yes: not taken"), others[1])
        self.assertEqual(self.seen["taken"]["whole"], [WRONG, FORGET])
        self.assertEqual(self.seen["taken"]["order"], ["beside", "said", "parts", "drafts",
                                                       "word", "follows"])

    def test_where_none_was_sent_none_was_replaced_by_another_one(self):
        """They were written together, so the first is no older draft than the second."""
        self.assertEqual([line.rpartition(", yes: ")[2].rpartition(", no: ")[2].partition(",")[0]
                          for line in self.seen["none"][1::2]],
                         ["set aside when the task was closed"] * 2)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Stands(Replied):
    """Tasks of which an agent said something else than a reply, or something beside one."""

    STEPS = SAYING + """
    function needs(number) {
      return { says: says(number, ".needs"), heads: says(number, ".beside h3"),
               rests: Array.from(item(number).querySelectorAll(".beside .rests li")).map(
                 function (one) {
                   const place = one.querySelector(".place");
                   return [place.textContent, place.getAttribute("href"),
                           one.querySelector(".words").textContent];
                 }),
               first: item(number).querySelector(".whole > *").className };
    }
    for (const number of [<missing>, <todo>, <promises>, <waits>, <asks>]) {
      await open(number);
      seen[number] = needs(number);
    }
    await openClosed(<nothing>);
    seen[<nothing>] = needs(<nothing>);
    item(<nothing>).querySelector(".beside .place").click();
    await sleep(20);
    seen.here = document.activeElement.className;
    await openClosed(<plain>);
    seen[<plain>] = needs(<plain>);
    """

    @classmethod
    def filed(cls):
        def asked(number, name, chat=None, **more):
            task = cls.ask(number, ASKED, chat=chat or f"19:{name}@thread.v2", title="Ben Sample")
            setattr(cls, name, task)
            if more:
                cls.settle(task, **more)

        heard = {"kind": "meeting", "client": cls.laptop.id, "at": MET + 60, "until": MET + 65,
                 "side": "them", "quote": "the release that Ada tests"}
        asked(5, "missing", outcome="missing", things=[heard],
              text="Which release is meant. <b>Ben</b>\nknows it.")
        asked(6, "todo", outcome="to_do", to_do="send the list", by="2026-12-25",
              things=[cls.stated("s_1", MET, "me", cls.laptop.id)])
        asked(7, "promises", text="You have it tomorrow.", to_do="send the list", by="2026-12-24")
        asked(8, "waits", outcome="waiting", waits_for="Ada <i>Example</i>")
        asked(9, "asks", text="Which one do you mean?", waits_for="Ben Sample")
        asked(10, "nothing", outcome="nothing", text="Ben has answered it himself.", things=[
            {"kind": "chat", "message": str(SINCE + 10), "at": (SINCE + 10) / 1000,
             "quote": "Did the count of the north shelves"}])
        asked(11, "plain")
        cls.tasks.close("acme", cls.plain, "done")

    def of(self, name):
        return self.seen[str(getattr(self, name))]

    def test_what_is_missing_stands_above_the_message_with_what_it_rests_on(self):
        seen = self.of("missing")
        self.assertEqual((seen["says"], seen["heads"], seen["first"]), (
            ["Something is missing: Which release is meant. <b>Ben</b> knows it."],
            ["What this rests on"], "beside"))
        [[place, address, words]] = seen["rests"]
        self.assertEqual((place, words), ("In a meeting at 10:01 AM, the others",
                                          '"the release that Ada tests"'))
        self.assertIn(f"client={self.laptop.id}&at={MET + 60}", address)

    def test_what_is_to_be_done_has_its_day(self):
        seen = self.of("todo")
        self.assertEqual(seen["says"], ["To do by Friday, December 25: send the list"])
        self.assertEqual([place for place, _, _ in seen["rests"]],
                         ["In a statement from the meeting at 10:00 AM, you"])
        promises = self.of("promises")
        self.assertEqual((promises["says"], promises["heads"], promises["rests"]),
                         (["To do by Thursday, December 24: send the list"], [], []))

    def test_for_whom_the_person_waits_now_and_once_they_have_sent_the_reply(self):
        self.assertEqual(self.of("waits")["says"], ["You wait for Ada <i>Example</i>."])
        self.assertEqual(self.of("asks")["says"],
                         ["Once you have sent your reply, you wait for Ben Sample."])

    def test_why_nothing_was_needed_stays_with_the_closed_task(self):
        """With what that rests on, which can be a message of the view itself."""
        seen = self.of("nothing")
        self.assertEqual((seen["says"], seen["heads"]),
                         (["Note: Ben has answered it himself."], ["What this rests on"]))
        self.assertEqual(self.seen["here"], "message")
        self.assertEqual(self.of("plain")["says"], [])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Said(Replied):
    """Each of the buttons with which the person says something, pressed on tasks of its own."""

    BUDGET = 200_000
    STEPS = SAYING + """
    const line = function (number) { return item(number).querySelector(".line"); };
    function word(number) {
      return { buttons: buttons(number), says: says(number, ".word .hint"),
               asks: says(number, ".word .question p:first-child"),
               trouble: says(number, ".word .trouble").filter(Boolean) };
    }
    /* The server has not answered for the task yet. */
    const answering = window.fetch;
    window.fetch = function (address, more) {
      return address.endsWith("/tasks/<count>") ? new Promise(function () {})
        : answering(address, more);
    };
    line(<count>).click();
    await sleep(300);
    seen.unanswered = buttons(<count>);
    await press(button(<count>, "I wait for somebody"));
    seen.unanswered.push(item(<count>).querySelector(".waits input").value);
    await press(button(<count>, "Cancel"));
    window.fetch = answering;
    one("#again").click();
    await sleep(600);

    /* A reply that awaits the person was wrong. */
    await open(<count>);
    seen.count = word(<count>);
    await press(button(<count>, "This was wrong"));
    seen.asks = [word(<count>).buttons.slice(1, 2), sent.length];
    await press(button(<count>, "This was wrong?"));
    seen.wrong = { sent: sent.splice(0), word: word(<count>), place: document.activeElement ===
      line(<count>), aloud: one("#copied").textContent, link: link() };

    /* One that was sent was wrong, and its words are to be forgotten. */
    await openClosed(<sent>);
    seen.closed = Object.assign(word(<sent>), { under: under(<sent>) });
    await press(button(<sent>, "This was wrong"));
    await press(button(<sent>, "This was wrong?"));
    seen.late = [sent.splice(0), word(<sent>)];
    const forget = button(<sent>, "Forget this");
    await press(forget);
    seen.question = Object.assign(word(<sent>), { sent: sent.length,
      alert: item(<sent>).querySelector(".word .question").getAttribute("role") });
    button(<sent>, "Keep them").focus();
    await press(button(<sent>, "Keep them"));
    seen.keeps = [word(<sent>), sent.length, document.activeElement === forget];
    await press(forget);
    answers = { error: "server" };
    await press(button(<sent>, "Forget them"));
    seen.fails = [sent.splice(0).length, word(<sent>)];
    answers = null;
    await press(forget);
    await press(button(<sent>, "Forget them"));
    seen.forgotten = { sent: sent.splice(0), word: word(<sent>), under: under(<sent>),
                       place: document.activeElement === line(<sent>),
                       aloud: one("#copied").textContent };
    await openClosed(<other>);
    seen.other = word(<other>);
    await press(button(<other>, "Forget this"));
    seen.several = word(<other>).asks;
    answers = { forgotten: 2, tasks: 1 };
    await press(button(<other>, "Forget them"));
    seen.more = word(<other>).says;
    answers = null;
    await press(item(<other>).querySelector(".again button"));
    await change();
    one("#again").click();
    await sleep(600);
    seen.next = [field(<other>).value, word(<other>)];
    sent.length = 0;
    await openClosed(<empty>);
    seen.empty = word(<empty>);

    /* The person waits for somebody. */
    await open(<call>);
    const waits = button(<call>, "I wait for somebody");
    const form = item(<call>).querySelector(".waits");
    seen.before = [visible(form), waits.getAttribute("aria-expanded")];
    await press(waits);
    const name = form.querySelector("input");
    seen.form = { shows: visible(form), label: name.labels[0].textContent, value: name.value,
                  place: document.activeElement === name, most: name.maxLength,
                  chosen: name.value.slice(name.selectionStart, name.selectionEnd),
                  buttons: buttons(<call>).slice(-2), says: says(<call>, ".waits .hint"),
                  open: waits.getAttribute("aria-expanded"), kept: name.autocomplete };
    /* What comes while they type a name moves nothing. */
    type(name, "Eli Example");
    const lies = name.getBoundingClientRect().top + window.scrollY;
    await change();
    await sleep(61000);
    seen.typing = [name.getBoundingClientRect().top + window.scrollY - lies, name.value,
                   says(<call>, ".waits .hint")];
    await press(button(<call>, "Cancel"));
    await sleep(600);
    seen.cancel = [visible(form), document.activeElement === waits, sent.length,
                   says(<call>, ".said .words").slice(-1)[0]];
    await press(waits);
    seen.again = name.value;
    type(name, " ");
    await press(button(<call>, "Wait for them"));
    seen.refused = [sent.splice(0), visible(form), says(<call>, ".dismiss .trouble").join("")];
    type(name, "Eli <b>Example</b>");
    form.requestSubmit();
    await sleep(600);
    seen.waits = { sent: sent.splice(0), heads: heads("#open").filter(function (one) {
                     return one[0].startsWith("You wait"); }), aloud: one("#copied").textContent,
                   needs: says(<call>, ".needs"), form: visible(form), reply: field(<call>) };
    """

    @classmethod
    def filed(cls):
        for number, name in enumerate(("count", "sent", "other", "empty", "call"), 5):
            setattr(cls, name, cls.ask(number, ASKED, chat=f"19:{name}@thread.v2",
                                       title="Ben Sample"))
        cls.settle(cls.count, text="No, those are apart.")
        cls.settle(cls.sent, text="They are counted by themselves and not with the others.",
                   what="whether it does", things=[cls.stated("s_1", MET)])
        cls.clock.now += 60
        cls.deliver(own(int(cls.clock.now * 1000) - SINCE,
                        "They are counted by themselves now, and not with the others."),
                    chat="19:sent@thread.v2")
        cls.settle(cls.other, text="Yes.")
        drafts.wrong(cls.store, "acme", cls.other, cls.clock.now, "page")
        cls.settle(cls.other, text="No.")
        cls.tasks.close("acme", cls.other, "done")
        cls.tasks.close("acme", cls.empty, "done")
        cls.settle(cls.call, text="Which one do you mean?")
        cls.changes = iter([lambda: cls.settle(cls.other, text="They are apart now."),
                            lambda: cls.deliver(
                                said(int(cls.clock.now * 1000) + 5000 - SINCE, "The north one."),
                                chat="19:call@thread.v2")])

    def test_before_the_task_is_there_nothing_is_offered_that_hangs_on_its_reply(self):
        """And nobody is proposed for whom the person could wait."""
        self.assertEqual(self.seen["unanswered"], [*CLOSES, WAITS, ""])

    def test_that_a_reply_was_wrong_is_asked_once_more_and_then_said(self):
        """It changes nothing else: the reply still awaits the person."""
        self.assertEqual(self.seen["count"]["buttons"], ["Copy", WRONG, *CLOSES, WAITS, SAME])
        self.assertEqual(self.seen["asks"], [["This was wrong?"], 0])
        wrong = self.seen["wrong"]
        self.assertEqual(wrong["sent"], [[f"tasks/{self.count}/wrong", {}]])
        self.assertEqual((wrong["word"]["buttons"], wrong["word"]["says"]),
                         (["Copy", *CLOSES, WAITS, SAME],
                          ["You said that this reply was wrong."]))
        self.assertEqual((wrong["place"], wrong["aloud"], wrong["link"]),
                         (True, "You said that this reply was wrong.", "Tasks · 2 ready"))
        with self.store.transaction() as db:
            [[at]] = db.execute("SELECT wrong_at FROM drafts WHERE task = ?", (self.count,))
        self.assertIsNotNone(at)

    def test_the_reply_and_what_was_sent_stand_one_below_the_other(self):
        """Nothing is marked in either of them."""
        [wrote, by, words, sent, his, sends] = self.seen["closed"]["under"]
        self.assertEqual((wrote, words, sent, sends), (
            "What your agent wrote", "They are counted by themselves and not with the others.",
            "What you sent", "They are counted by themselves now, and not with the others."))
        self.assertRegex(by, r"sent with changes \(\d+% of its words are in the message\)$")
        self.assertTrue(his.endswith(", your own, as User Name"), his)
        self.assertEqual(self.seen["closed"]["buttons"], [WRONG, FORGET])
        sent, late = self.seen["late"]
        self.assertEqual(sent, [[f"tasks/{self.sent}/wrong", {}]])
        self.assertEqual((late["buttons"], late["says"]),
                         ([FORGET], ["You said that this reply was wrong."]))

    def test_the_question_says_what_goes_before_anything_does(self):
        question = self.seen["question"]
        self.assertEqual((question["asks"], question["buttons"], question["sent"],
                          question["alert"]), ([
                              "This takes the words of the reply out of JobOS, with what it "
                              "rested on and what was said of the task. Nothing changes in Teams. "
                              "It cannot be undone."], [FORGET, "Forget them", "Keep them"], 0,
                             "alert"))
        keeps, sent, place = self.seen["keeps"]
        self.assertEqual((keeps["asks"], keeps["buttons"], sent, place), ([], [FORGET], 0, True))
        self.assertIn("the words of all its replies", self.seen["several"][0])

    def test_the_words_go_and_the_view_says_so(self):
        forgotten = self.seen["forgotten"]
        self.assertEqual(forgotten["sent"], [["drafts/forget", {"task": self.sent}]])
        self.assertEqual((forgotten["word"]["buttons"], forgotten["word"]["asks"],
                          forgotten["place"]), ([], [], True))
        self.assertIn("The words of 1 reply are forgotten.", forgotten["word"]["says"])
        self.assertEqual(forgotten["aloud"], "The words of 1 reply are forgotten.")
        [_, by, gone, _, _, sends] = forgotten["under"]
        self.assertRegex(gone, r"^Its words were taken out at \d\d:\d\d [AP]M\.$")
        self.assertIn("counted by themselves now", sends, "what stands in the chat stays")
        with self.store.transaction() as db:
            self.assertEqual([tuple(row) for row in db.execute(
                "SELECT text FROM drafts WHERE task = ?", (self.sent,))], [("",)])

    def test_how_much_went_is_said_of_the_replies_and_of_other_tasks(self):
        self.assertEqual(self.seen["more"][-1:], [
            "The words of 2 replies are forgotten. What was said of 1 other task is forgotten as "
            "well."])

    def test_a_newer_reply_is_not_wrong_because_the_one_before_it_was(self):
        """Nor does it say that the words of the earlier ones went."""
        self.assertEqual((self.seen["other"]["buttons"], self.seen["other"]["says"]),
                         ([WRONG, FORGET], []))
        value, word = self.seen["next"]
        self.assertEqual((value, word["says"]), ("They are apart now.", []))
        self.assertEqual(word["buttons"], ["Copy", WRONG, "No reply needed", "Done",
                                           "I do it myself", WAITS, SAME])

    def test_a_task_that_never_had_a_reply_has_neither_button(self):
        self.assertEqual(self.seen["empty"], {"buttons": [], "says": [], "asks": [],
                                              "trouble": []})

    def test_what_the_server_does_not_do_is_said_and_can_be_asked_again(self):
        sent, word = self.seen["fails"]
        self.assertEqual((sent, word["buttons"], len(word["trouble"])), (1, [FORGET], 1))

    def test_whom_the_person_waits_for_is_named_in_a_form_of_its_own(self):
        """The one who asked is proposed, and what is typed takes the place of that."""
        self.assertEqual(self.seen["before"], [False, "false"])
        self.assertEqual(self.seen["form"], {
            "shows": True, "label": "Whom do you wait for?", "value": "Ben Sample", "place": True,
            "most": 80, "chosen": "Ben Sample", "buttons": ["Wait for them", "Cancel"],
            "open": "true", "kept": "off",
            "says": ["The task is yours again when they write, in any chat that JobOS reads."]})
        self.assertEqual(self.seen["cancel"][:3], [False, True, 0])
        self.assertEqual(self.seen["again"], "Ben Sample", "what was typed was canceled")

    def test_nothing_moves_while_a_name_is_typed(self):
        self.assertEqual(self.seen["typing"], [0, "Eli Example", [NEWS]])
        self.assertEqual(self.seen["cancel"][3], "The north one.", "it is shown after that")

    def test_the_person_waits_for_whom_they_named(self):
        self.assertEqual(self.seen["refused"], [[], True, "There is no name in the field."])
        waits = self.seen["waits"]
        self.assertEqual(waits, {
            "sent": [[f"tasks/{self.call}/wait", {"whom": "Eli <b>Example</b>"}]],
            "heads": [["You wait for · 1", str(self.call)]],
            "aloud": f"Task {self.call} waits for Eli <b>Example</b>.",
            "needs": ["You wait for Eli <b>Example</b>."], "form": False, "reply": None})


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OnlyLooked(Replied):
    """The same view with a sign-in that changes nothing."""

    READ_ONLY = True
    STEPS = SAYING + """
    await open(<count>);
    seen.ready = [buttons(<count>), says(<count>, ".word .hint")];
    button(<count>, "Copy").click();
    await sleep(20);
    await openClosed(<other>);
    seen.closed = [buttons(<other>), all(".waits, .word button").length];
    seen.sent = sent.length;
    seen.wrote = wrote;
    """

    @classmethod
    def filed(cls):
        cls.count = cls.ask(5, ASKED, chat=NORTH, title="Ben Sample")
        cls.settle(cls.count, text="No, those are apart.")
        cls.other = cls.ask(6, ASKED, chat="19:other@thread.v2", title="Ben Sample")
        cls.settle(cls.other, text="No, those are apart.")
        with cls.store.transaction() as db:
            db.execute("UPDATE drafts SET wrong_at = 1 WHERE task = ?", (cls.count,))
        cls.tasks.close("acme", cls.other, "done")

    def test_a_key_that_only_looks_changes_nothing(self):
        """The reply is copied all the same, and what was said of it is there to be read."""
        self.assertEqual(self.seen["ready"], [["Copy", "Copy the command"],
                                              ["You said that this reply was wrong."]])
        self.assertEqual(self.seen["closed"], [["Copy the command"], 0])
        self.assertEqual((self.seen["sent"], self.seen["wrote"]), (0, ["No, those are apart."]))


class WordPlaced(Placed):
    """The open task with the longest that can stand in it: three replies with their labels, what is
    to be done, and for whom the person waits, whose form is open."""

    STEPS = Placed.STEPS.replace("    seen.outside = outside();\n", """
    Array.from(item(<count>).querySelectorAll(".dismiss button")).slice(-1)[0].click();
    seen.outside = outside();
    seen.low = all(".word button, .waits button, .waits input").filter(visible).filter(
      function (one) { return one.getBoundingClientRect().height < 43.5; }).length;
    /* The room between a button and the one before it, where that stands in the row above. */
    seen.between = all(".whole .controls").filter(visible).flatMap(function (place) {
      const boxes = Array.from(place.children).filter(visible).map(function (one) {
        return one.getBoundingClientRect();
      });
      return boxes.slice(1).map(function (box, index) {
        return box.top > boxes[index].top + 1 ? box.top - boxes[index].bottom : null;
      }).filter(function (room) { return room !== null; });
    });
""").replace("seen.low = all(", "seen.lower = all(", 1)

    @classmethod
    def filed(cls):
        cls.count = cls.ask(5, ASKED, UNBROKEN, NORTH, UNBROKEN[::-1])
        cls.settle(cls.count, choices=[{"label": "W" * 40, "text": UNBROKEN},
                                       {"label": "M" * 40, "text": cls.LONG * 3},
                                       {"label": "not this week, but in the next", "text": "W"}],
                   to_do="W" * 200, by="2026-12-24", waits_for="M" * 80)

    def test_the_form_and_the_buttons_can_be_met_with_a_finger(self):
        """Rows of buttons do not touch each other. In the narrowest window there are some."""
        self.assertEqual(self.seen["lower"], 0)
        self.assertEqual([gap for gap in self.seen["between"] if gap < 7.5], [])
        if self.PAGE == 360:
            self.assertGreater(len(self.seen["between"]), 2)


class WordInAVeryNarrowWindow(WordPlaced):
    WINDOW, PAGE = (500, 900), 360


class WordAt175Percent(WordPlaced):
    WINDOW, PAGE, SCALE = (823, 514), 823, 1.75


class WordAt200Percent(WordPlaced):
    WINDOW, PAGE, SCALE = (720, 450), 720, 2


del Placed


if __name__ == "__main__":
    unittest.main()
