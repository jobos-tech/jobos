"""The reply to a message on the page's view of tasks, as a headless Chrome shows it: an open task
has it in a field, with what it rests on, and there alone it can be copied.

The replies are stored as an agent in a chat stores them (`tests/page_replies_case.py`). Every
message, name and reply here is made up.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest

from jobos import ring
from jobos.server import forgetting
from tests.page_replies_case import ASKED, KEPT, NEWS, NORTH, Replied, minute
from tests.test_page_browser import chrome
from tests.test_page_tasks_browser import REFUSED, UNBROKEN, UNREACHABLE
from tests.test_page_tasks_shown import CHAT, linked
from tests.test_server_tasks import SINCE, delivery, said

MET = 1_798_106_400                     # 24 December 2026, 10:00: today, as the page has it
YESTERDAY = MET - 34 * 3600             # when the day before began
SHOWN = MET - 18 * 3600                 # and 16:00 on it
MARKUP = "<img src=x onerror=\"document.title='ran'\">"
REPLY = f"No, the returns are counted apart since Monday. {MARKUP}\n\nWithout them it is 1,204."
NOTHING = "It rests on nothing that is recorded."
RESTS = "What your reply rests on"
NEWER = "Your agent has written a newer reply. What you typed stays here until you put it away."

SEES = """
    /* Where the field of a task lies in the window, and how far the page is moved. */
    function lies(number) {
      const box = field(number).getBoundingClientRect();
      return [box.left, box.top, box.width, box.height, window.scrollY].map(Math.round);
    }
    /* What the view says of the reply beside its words. */
    function around(number) {
      return { heads: texts(item(number).querySelectorAll(".whole h3")),
               says: texts(reply(number).querySelectorAll(".notes > *, .over p")) };
    }
"""


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Opened(Replied):
    """A task whose reply rests on one thing of every kind, and one whose reply rests on
    nothing."""

    STEPS = SEES + """
    const asked = [];
    const fetched = window.fetch;
    window.fetch = function (address, more) {
      asked.push(String(address));
      return fetched.call(window, address, more);
    };
    seen.list = { buttons: all("#open button").length, tasks: numbers().length,
                  fields: all("#open textarea").length, stands: told("stands") };

    await open(<count>);
    const own = field(<count>);
    const place = reply(<count>).querySelectorAll(".rests .place");
    seen.opened = around(<count>);
    seen.rests = rests(<count>);
    seen.field = { value: own.value, label: own.labels[0].textContent, type: own.dir,
                   behind: visible(own.previousElementSibling),
                   checked: own.getAttribute("spellcheck"), kept: own.autocomplete,
                   written: texts(reply(<count>).querySelectorAll("h3 + .hint")) };
    seen.controls = texts(reply(<count>).querySelectorAll(".paper + .controls > *"));
    seen.chats = [visible(item(<count>).querySelector(".chat"))];
    seen.made = all("#view-tasks img, #view-tasks script, #view-tasks b").length;
    seen.asked = asked.filter(function (address) {
      return !/tasks|clients|reader/.test(address); });

    const copies = button(<count>, "Copy");
    copies.click();
    await sleep(20);
    seen.copied = { wrote: wrote.slice(), says: copies.textContent,
                    said: one("#copied").textContent };
    await sleep(3000);
    seen.later = copies.textContent;
    type(own, "Mine: <b>no</b>.\\n\\nMore follows.\\n");
    copies.click();
    await sleep(20);
    seen.changed = wrote[wrote.length - 1];
    refuse = true;
    copies.click();
    await sleep(20);
    seen.refused = { said: reply(<count>).querySelector(".trouble").textContent,
                     place: document.activeElement === own, says: copies.textContent,
                     selected: own.value.slice(own.selectionStart, own.selectionEnd) };
    refuse = false;
    copies.click();
    await sleep(20);
    seen.again = reply(<count>).querySelector(".trouble").textContent;

    /* To each place and back. */
    type(own, "Typed before the film.");
    seen.places = [];
    for (const index of [0, 1, 3, 5]) {
      asked.length = 0;
      place[index].click();
      await sleep(600);
      seen.places.push({ address: location.hash, hidden: one("#view-timeline").hidden,
                         frames: asked.filter(function (address) {
                           return address.includes("/frame?"); }) });
      one("#views a[href*='view=tasks']").click();
      await sleep(600);
    }
    seen.back = { value: field(<count>).value, same: field(<count>) === own,
                  open: view(<count>).open };
    const address = location.hash;
    place[2].click();
    await sleep(300);
    const here = document.activeElement;
    seen.chat = { place: here.className, words: here.querySelector(".words").textContent,
                  same: location.hash === address, day: address.includes("day=2026-12-23") };

    await open(<plain>);
    seen.plain = { rests: texts(reply(<plain>).querySelectorAll(".none")),
                   heads: around(<plain>).heads, value: field(<plain>).value };
    await open(<far>);
    seen.far = rests(<far>);
    await open(<none>);
    seen.chats.push(item(<none>).querySelector(".chat").textContent.trim());
    seen.none = { fields: all("#open textarea").length, copies: Boolean(button(<none>, "Copy")),
                  says: texts(item(<none>).querySelectorAll(".drafts p")) };
    """

    @classmethod
    def filed(cls):
        cls.deliver(said(1, "The returns came on Friday.", context=True))
        cls.count = cls.ask(5, ASKED, chat=NORTH, title="Ben Sample", quote="")
        for hour in (MET, SHOWN):
            for start in range(hour, hour + 3600, ring.PERIOD):
                cls.store.record_segment(cls.laptop.id, "acme", ring.segment_name("v", start), "v",
                                         start, 1000, "0" * 64, ended=start + ring.PERIOD)
        heard = {"kind": "meeting", "client": cls.laptop.id, "at": MET + 24 * 60 + 31.25,
                 "until": MET + 24 * 60 + 35, "side": "them",
                 "quote": "returns are counted apart from Monday on"}
        shown = {"kind": "screen", "client": cls.laptop.id, "at": SHOWN + 312.204,
                 "title": MARKUP, "quote": "1,204 without returns"}
        wrote = {"kind": "chat", "message": str(SINCE + 1), "at": SINCE / 1000,
                 "quote": "The returns came on Friday."}
        fact = cls.noted("fact", "Counting", "Returns have a shelf of their own.")
        gone = cls.noted("fact", "Counting before", "Returns were counted with the rest.",
                         at=YESTERDAY - 2 * 86400)
        cls.settle(cls.count, text=REPLY, things=[
            heard, shown, wrote, cls.stated("s_1", MET + 1000, "me", cls.laptop.id),
            cls.stated("s_2", MET - 86400, quote=MARKUP),
            cls.noted("day", "The day in short", "The north shelves were counted.", YESTERDAY,
                      day="2026-12-23"), fact, gone])
        with cls.store.transaction() as db:
            db.execute("DELETE FROM notes WHERE id = ?", (gone["note"],))
        cls.written = cls.clock.now
        cls.plain = cls.ask(6, "Are you there after lunch?", "Ada Example", "19:ada@thread.v2",
                            "Ada Example")
        cls.settle(cls.plain, text="Yes, from two on.")
        cls.far = cls.ask(7, "And the south?", "Dee Sample", "19:dee@thread.v2", "Dee Sample")
        cls.settle(cls.far, text="Those are done.", things=[
            {**wrote, "message": "1700000000000", "quote": "The south comes first."}])
        cls.none = cls.ask(8, "Who takes the notes?", "Eli Example", "19:eli@thread.v2",
                           "Eli Example")
        for chat in (NORTH, "19:eli@thread.v2"):
            linked(cls.tasks, chat, link=CHAT)

    def words(self, address):
        return dict(part.split("=") for part in address.lstrip("#").split("&"))

    def test_the_list_has_no_button_that_copies(self):
        """A line says that a reply is ready, and who wants it opens the task."""
        listed = self.seen["list"]
        self.assertEqual((listed["buttons"], listed["fields"]), (listed["tasks"], 0))
        self.assertEqual(listed["stands"][str(self.count)], "a reply is ready")

    def test_the_reply_stands_in_a_field_under_what_it_rests_on(self):
        self.assertEqual(self.seen["opened"], {
            "heads": ["The message", "Before it", RESTS, "Your reply", "In this chat"],
            "says": [KEPT]})
        self.assertEqual(self.seen["field"], {
            "value": REPLY, "label": "Your reply", "type": "auto", "checked": "false",
            "behind": False,
            "kept": "off", "written": [f"Written at {minute(self.written)} by your agent."]})
        self.assertEqual(self.seen["controls"], ["Copy", "Open the chat"])

    def test_the_way_to_the_chat_stands_beside_the_button_that_copies(self):
        """Where there is nothing to copy it stands by itself, and is never there twice."""
        self.assertEqual(self.seen["chats"], [False, "Open the chat"])

    def test_what_a_model_and_a_colleague_wrote_is_text_and_made_no_element(self):
        self.assertEqual(self.seen["made"], 0)
        (title,) = self.found(self.page, tag="title")
        self.assertTrue(title.text().startswith("JobOS: Acme Ltd"), "markup that ran")

    def test_each_thing_that_a_reply_rests_on_opens_its_place(self):
        """Its place in words, with its own words under it. A message of the chat is in the view
        itself. What has no place on the page has no link."""
        [heard, shown, wrote, stated, document, day, fact, gone] = self.seen["rests"]
        self.assertEqual([one[0] for one in self.seen["rests"]], list("12345678"))
        self.assertEqual(heard[1::2], ["In a meeting at 10:24 AM, the others",
                                       '"returns are counted apart from Monday on"'])
        self.assertEqual(shown[1::2], [
            f"On your screen on Wednesday, December 23 at 04:05 PM, {MARKUP}",
            '"1,204 without returns"'])
        self.assertEqual(wrote[1], "In this chat on Wednesday, December 23 at 04:26 AM")
        self.assertEqual(stated[1], "In a statement from the meeting at 10:16 AM, you")
        self.assertEqual(document[1:], ["In a statement of the memory", None, f'"{MARKUP}"'])
        self.assertEqual(day[1], "In the record of Wednesday, December 23, The day in short")
        self.assertEqual(fact[1:3], ["In a note, Counting", None])
        self.assertEqual(gone[1:], [
            "In the record of Monday, December 21, which is gone", None,
            '"Returns were counted with the rest."'])
        film = {"job": "acme", "view": "timeline", "task": str(self.count)}
        moments = [{"client": self.laptop.id, "at": at} for at in (
            str(MET + 1471), f"{SHOWN + 312}.204", str(MET + 1000))]
        self.assertEqual([self.words(one[2]) for one in (heard, shown, stated, day)],
                         [{**film, **words} for words in (*moments, {"day": "2026-12-23"})])

    def test_one_click_leads_to_that_second_of_the_film(self):
        """The timeline is in sight, and asks the server for the picture of that moment of that
        computer. The record of a day leads to the day."""
        *moments, day = self.seen["places"]
        for place, at in zip(moments, (str(MET + 1471), f"{SHOWN + 312}.204", str(MET + 1000))):
            with self.subTest(at=at):
                self.assertFalse(place["hidden"])
                [frame] = place["frames"]
                self.assertEqual({"client": self.laptop.id, "at": at}.items()
                                 & self.words(frame.partition("?")[2]).items(),
                                 {"client": self.laptop.id, "at": at}.items())
                self.assertEqual(self.words(place["address"])["at"], at)
        self.assertEqual((day["hidden"], self.words(day["address"])["day"]),
                         (False, "2026-12-23"))

    def test_a_message_of_the_chat_is_found_in_the_view_itself(self):
        self.assertEqual(self.seen["chat"], {"place": "message", "same": True, "day": True,
                                             "words": "The returns came on Friday."},
                         "and the address keeps the day that was chosen in the film")
        self.assertEqual(self.seen["far"], [
            ["1", "In this chat on Wednesday, December 23 at 04:26 AM", None,
             '"The south comes first."']], "one that the view does not show has no link")

    def test_what_is_typed_stays_while_the_person_looks_at_the_film(self):
        self.assertEqual(self.seen["back"], {"value": "Typed before the film.", "same": True,
                                             "open": "true"})

    def test_a_reply_that_rests_on_nothing_says_so(self):
        self.assertEqual(self.seen["plain"], {
            "rests": [NOTHING], "heads": ["The message", RESTS, "Your reply", "In this chat"],
            "value": "Yes, from two on."})

    def test_what_stands_in_the_field_is_what_is_copied(self):
        copied = self.seen["copied"]
        self.assertEqual(copied, {"wrote": [REPLY], "says": "Copied",
                                  "said": "The text is on the clipboard."})
        self.assertEqual(self.seen["later"], "Copy")
        self.assertEqual(self.seen["changed"], "Mine: <b>no</b>.\n\nMore follows.\n")

    def test_where_the_browser_refuses_the_words_in_the_field_are_selected(self):
        self.assertEqual(self.seen["refused"], {
            "said": REFUSED, "place": True, "says": "Copy",
            "selected": "Mine: <b>no</b>.\n\nMore follows.\n"})
        self.assertEqual(self.seen["again"], "", "the sentence goes with the next copy")

    def test_a_task_without_a_reply_has_nothing_to_copy(self):
        self.assertEqual(self.seen["none"], {"fields": 0, "copies": False,
                                             "says": ["It has no draft yet."]})

    def test_the_page_asks_for_nothing_but_the_task(self):
        """Neither what is typed nor what a reply rests on is sent or asked for anywhere."""
        self.assertEqual(self.seen["asked"], [])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class TakenOut(Replied):
    """Replies whose words were taken out: by a deletion, and at the person's word."""

    STEPS = SEES + """
    for (const number of [<lost>, <forgotten>, <newer>, <empty>]) {
      await open(number);
      seen[number] = { fields: all("#open textarea").length, link: link(),
                       copies: Boolean(button(number, "Copy")),
                       says: texts(item(number).querySelectorAll(".drafts h3, .drafts p")),
                       stands: view(number).stands };
    }
    """

    @classmethod
    def filed(cls):
        for number, name in enumerate(("lost", "forgotten", "newer", "empty"), 5):
            task = cls.ask(number, ASKED, chat=f"19:{name}@thread.v2", title=name)
            cls.settle(task, text="No, those are apart.", things=[cls.stated(name, MET)])
            setattr(cls, name, task)
        cls.gone = cls.clock.now
        with cls.store.transaction() as db:
            forgetting.removed(cls.store, db, "acme", stated=["lost", "newer"])
        forgetting.forget_words(cls.store, "acme", cls.forgotten, cls.clock.now, "page")
        with cls.store.transaction() as db:
            db.execute("UPDATE drafts SET text = '', gone_at = ? WHERE task = ?",
                       (cls.gone, cls.empty))
        cls.settle(cls.newer, text="They are apart now.")

    def test_an_empty_reply_is_none_whatever_its_state_says(self):
        seen = self.seen[str(self.empty)]
        self.assertEqual((seen["fields"], seen["copies"]), (0, False))
        self.assertIn(f"Its words were taken out at {minute(self.gone)}.", seen["says"])

    def test_a_reply_whose_words_were_taken_out_is_none_that_can_be_copied(self):
        """It says when its words went, and never stands there as an empty reply."""
        at = minute(self.gone)
        words = f"Its words were taken out at {at}."
        for name, first in (("lost", f"A deletion took its reply at {at}, with what it rested on."),
                            ("forgotten", None)):
            with self.subTest(task=name):
                seen = self.seen[str(getattr(self, name))]
                self.assertEqual((seen["fields"], seen["copies"], seen["stands"]), (0, False, ""))
                [*before, heading, _, last] = seen["says"]
                self.assertEqual((before, heading, last), ([first] if first else [], "Drafts",
                                                           words))

    def test_a_reply_that_came_after_the_deletion_is_shown_as_any_other(self):
        seen = self.seen[str(self.newer)]
        self.assertEqual((seen["fields"], seen["copies"]), (1, True))
        self.assertNotIn("A deletion", " ".join(seen["says"]))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WhileTyping(Replied):
    """Some minutes in which the person changes the reply, while the records of the server change:

    1. a message comes in the chat, a reply is ready to another one, a reader fails and the disk
       of the server is full, all of which stands above the field;
    2. the agent writes a newer reply;
    3. it writes two more, one after the other;
    4. the task is dismissed.
    """

    BUDGET = 600_000
    STEPS = SEES + """
    await open(<count>);
    const first = field(<count>);
    const line = item(<count>).querySelector(".line");
    function stands() {
      return { lies: lies(<count>), numbers: numbers(), link: link(),
               says: around(<count>).says, value: field(<count>).value,
               full: one("#full").textContent !== "", failing: all("#failing p").length };
    }
    async function leaves() {
      document.activeElement.blur();
      await sleep(1500);
    }
    type(first, "Typed by hand.");
    seen.before = stands();
    await sleep(61000);
    seen.quiet = stands();
    const real = window.fetch;
    window.fetch = function (address, more) {
      return String(address).endsWith("/tasks/<count>")
        ? Promise.resolve(new Response(JSON.stringify({ error: "server" }), { status: 500 }))
        : real.call(window, address, more);
    };
    await sleep(61000);
    seen.failed = stands();
    window.fetch = real;
    await change();
    await sleep(61000);
    seen.typing = stands();
    seen.aloud = one("#copied").textContent;
    first.blur();
    await sleep(300);
    seen.leaving = stands();
    await sleep(1500);
    seen.left = stands();
    seen.after = texts(item(<count>).querySelectorAll(".said .words"));

    first.focus();
    window.fetch = function () { return Promise.reject(new TypeError("no server")); };
    await sleep(61000);
    seen.unreachable = one("#awaited").textContent;
    await leaves();
    seen.told = one("#awaited").textContent;
    window.fetch = real;

    first.focus();
    await change();
    await sleep(61000);
    seen.newer = stands();
    await leaves();
    seen.kept = Object.assign(stands(), { rests: rests(<count>).length });
    button(<count>, "Put it away").focus();
    button(<count>, "Put it away").click();
    await sleep(300);
    seen.put = Object.assign(stands(), { place: document.activeElement === field(<count>),
                                         rests: rests(<count>).length });

    /* A reply that they have not changed gives way to the next one, and one that they have changed
       does not, whether they copied it or not. */
    await leaves();
    reply(<count>).querySelector(".rests a").focus();
    await change();
    await sleep(61000);
    seen.third = Object.assign(stands(), { place: document.activeElement === line });
    type(field(<count>), "Copied by hand.");
    button(<count>, "Copy").click();
    await sleep(20);
    await leaves();
    await change();
    await sleep(61000);
    seen.copied = stands();
    button(<count>, "Put it away").click();
    await sleep(300);

    /* The person has another window in front, and their hands are not in the field. */
    type(field(<count>), "Left in the field.");
    document.hasFocus = function () { return false; };
    await change();
    await sleep(61000);
    seen.away = Object.assign(stands(), { stands: view(<count>).stands });
    delete document.hasFocus;
    await leaves();
    button(<count>, "Put it away").focus();
    button(<count>, "Put it away").click();
    await sleep(300);
    seen.over = { fields: all("#open textarea").length, place: document.activeElement === line,
                  heads: around(<count>).heads, says: around(<count>).says };
    """

    @classmethod
    def filed(cls):
        cls.other = cls.ask(4, "Are you there after lunch?", "Ada Example", "19:ada@thread.v2",
                            "Ada Example")
        cls.count = cls.ask(5, ASKED, chat=NORTH, title="Ben Sample")
        cls.settle(cls.count, text="No, those are apart.", things=[cls.stated("s_1", MET)])

        def first():
            cls.deliver(said(9, "And where are they?"))
            cls.settle(cls.other, text="Yes, from two on.")
            cls.tasks.file("acme", cls.other_client, delivery(
                ok=False, error="not_connected", detail="Chrome is closed."))
            cls.service.archive.no_room = lambda: {"free": 1, "reserve": 2}

        def second():
            cls.settle(cls.count, text="No, and they stand in the south.",
                       things=[cls.stated("s_2", MET, "me", cls.laptop.id),
                               cls.stated("s_3", MET)])

        cls.other_client = cls.desk.id
        cls.changes = iter((
            first, second,
            lambda: cls.settle(cls.count, text="No. They stand in the south."),
            lambda: cls.settle(cls.count, text="They went to the south."),
            lambda: cls.tasks.close("acme", cls.count, "dismissed")))

    def test_nothing_moves_while_the_person_types(self):
        """Not even what stands far above the field: a line of the list, the link of the row and
        the sentence on the server's disk. The one place that says that something came is kept
        for that, and a screen reader is told."""
        before, typing = self.seen["before"], self.seen["typing"]
        self.assertEqual(typing, {**before, "says": [NEWS]})
        self.assertEqual((before["value"], before["says"]), ("Typed by hand.", [KEPT]))
        self.assertEqual(self.seen["aloud"], NEWS)

    def test_a_minute_that_brought_nothing_new_of_the_task_says_nothing(self):
        """Neither does one in which the server failed to say anything of the task."""
        self.assertEqual((self.seen["quiet"], self.seen["failed"]), (self.seen["before"],) * 2)

    def test_what_came_is_shown_once_the_field_is_left_and_not_at_once(self):
        """The person can have left it for a button, which stays where it is for the press."""
        leaving, left = self.seen["leaving"], self.seen["left"]
        self.assertEqual(leaving, self.seen["typing"])
        self.assertEqual((left["says"], left["value"], left["failing"], left["link"],
                          left["full"]), ([KEPT], "Typed by hand.", 1, "Tasks · 2 ready", True))
        self.assertIn("And where are they?", self.seen["after"])
        self.assertEqual(left["numbers"], [str(self.other), str(self.count)] +
                         left["numbers"][2:], "a reply to one that waited longer")

    def test_that_no_answer_came_is_said_once_the_field_is_left(self):
        self.assertEqual((self.seen["unreachable"], self.seen["told"]), ("", UNREACHABLE))

    def test_a_newer_reply_does_not_take_what_was_typed(self):
        """The one that was there stays with its own sources until the person puts it away."""
        self.assertEqual(self.seen["newer"]["says"], [NEWS])
        kept, put = self.seen["kept"], self.seen["put"]
        self.assertEqual((kept["value"], kept["says"], kept["rests"]),
                         ("Typed by hand.", [NEWER, KEPT], 1))
        self.assertEqual((put["value"], put["says"], put["rests"], put["place"]),
                         ("No, and they stand in the south.", [KEPT], 2, True))

    def test_what_was_not_changed_gives_way_to_a_newer_reply(self):
        third = self.seen["third"]
        self.assertEqual((third["value"], third["says"]),
                         ("No. They stand in the south.", [KEPT]))
        self.assertTrue(third["place"], "it was on a link that went with the reply before")

    def test_what_was_changed_and_copied_stays_as_well(self):
        """The clipboard holds the next thing soon, and then the text stands nowhere else."""
        copied = self.seen["copied"]
        self.assertEqual((copied["value"], copied["says"]), ("Copied by hand.", [NEWER, KEPT]))

    def test_with_another_window_in_front_the_page_goes_on_and_keeps_what_was_typed(self):
        over = "This reply awaits you no longer. What you typed stays here until you put it away."
        away = self.seen["away"]
        self.assertEqual((away["stands"], away["value"], away["says"]),
                         ("closed: it was dismissed", "Left in the field.", [over, KEPT]))
        self.assertEqual(self.seen["over"], {
            "fields": 0, "place": True, "says": [],
            "heads": ["The message", "After it", "Drafts", "In this chat"]})


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Placed(Replied):
    """The open task with the longest that can stand in it, in a window of the size `WINDOW`. No
    Chrome has a narrower window than 500 pixels, so the page is made as wide as `PAGE`."""

    WINDOW, PAGE = (1366, 768), 1366
    STEPS = SEES + """
    if (<PAGE> < 500) {
      document.documentElement.style.width = "<PAGE>px";
    }
    await open(<count>);
    const own = field(<count>);
    /* What of the view is wider than it may be, or than its own place. The line of a task that is
       not open may cut what it says. */
    function outside() {
      const wide = Math.min(<PAGE>, document.documentElement.clientWidth);
      return all("#view-tasks *").filter(visible).filter(function (one) {
        const box = one.getBoundingClientRect();
        if (one.closest(".line[aria-expanded='false']")) {
          return box.right > wide + 0.5;
        }
        return box.width > 1 && (box.left < 0 || box.right > wide + 0.5 ||
          one.scrollWidth > one.clientWidth + 1 && getComputedStyle(one).display !== "inline");
      }).map(function (one) { return one.tagName + "." + one.className; });
    }
    /* By how many pixels the field is too low for its words, and the text behind it is not where
       the field is. */
    function fits() {
      const box = own.getBoundingClientRect();
      const behind = own.previousElementSibling.getBoundingClientRect();
      return [own.scrollHeight - own.clientHeight, Math.round(behind.width - box.width),
              Math.round(behind.height - box.height)];
    }
    seen.fits = {};
    seen.fits.first = fits();
    seen.outside = outside();
    seen.low = all(".reply button, .reply .button").filter(visible).filter(function (one) {
      return one.getBoundingClientRect().height < 43.5;
    }).length;
    const high = [own.clientHeight];
    for (const [name, text] of [["lines", "one\\n\\ntwo\\n\\n\\nthree\\n"], ["blank", "\\n\\n"],
                                ["long", "<LONG> ".repeat(9)], ["word", "W".repeat(400)],
                                ["none", ""]]) {
      type(own, text);
      seen.fits[name] = fits();
      high.push(own.clientHeight);
    }
    seen.high = high;
    """
    LONG = "The returns are counted apart from Monday on, and nobody has told the warehouse."

    @classmethod
    def filed(cls):
        cls.count = cls.ask(5, UNBROKEN, UNBROKEN, NORTH, UNBROKEN[::-1])
        cls.settle(cls.count, text=f"{UNBROKEN}\n\n{cls.LONG * 6}\n", things=[
            {"kind": "screen", "client": cls.laptop.id, "at": MET, "title": UNBROKEN * 2,
             "quote": UNBROKEN},
            {"kind": "meeting", "client": cls.laptop.id, "at": MET, "until": MET + 5,
             "side": "them", "quote": cls.LONG}])

    @classmethod
    def steps(cls):
        return super().steps().replace("<PAGE>", str(cls.PAGE)).replace("<LONG>", cls.LONG)

    def test_the_whole_reply_is_in_sight_whatever_stands_in_it(self):
        """The field is as high as its words, and has nothing to be moved within it."""
        for name, (over, wide, high) in self.seen["fits"].items():
            with self.subTest(text=name):
                self.assertLessEqual(over, 0)
                self.assertEqual((wide, high), (0, 0))
        first, *later, none = self.seen["high"]
        self.assertGreater(min(first, *later), none, "it grows and shrinks with them")

    def test_nothing_is_cut_and_nothing_lies_outside_the_window(self):
        self.assertEqual(self.seen["outside"], [])
        if self.WINDOW[0] < 992:
            self.assertEqual(self.seen["low"], 0, "a finger meets each button")


class InAVeryNarrowWindow(Placed):
    WINDOW, PAGE = (500, 900), 360


class At175Percent(Placed):
    """A window of 1,440 by 900 pixels in which everything is shown at 175 percent."""

    WINDOW, PAGE, SCALE = (823, 514), 823, 1.75


class At200Percent(Placed):
    WINDOW, PAGE, SCALE = (720, 450), 720, 2


if __name__ == "__main__":
    unittest.main()
