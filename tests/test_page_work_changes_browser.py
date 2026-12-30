"""What a person changes in the view Work, in a headless Chrome: names of his own, corrections of
those that an agent gave, and taking each change back.

The day and the way of driving the page are those of `tests/test_page_work_browser.py`. A change is
held by what the page sends, by what the day says behind it, by the line that says what was done,
and by where the keyboard's place is then.
"""

import unittest
from datetime import timedelta

from jobos.server import clock, work_names
from tests import work_case
from tests.test_page_browser import chrome
from tests.test_page_tasks_browser import UNREACHABLE
from tests.test_page_work_browser import (
    WHOLE_DAY, Answered, Sized, Working, answer, loose, span, titled)
from tests.work_case import DESK, at

HANDS = """
    /* What says of an element what it is for, beside its own words. */
    function described(one) {
      return (one.getAttribute("aria-describedby") || "").split(" ").filter(Boolean)
        .map(function (id) { return plain(byId(id).textContent); }).join();
    }
    function buttons() {
      return Array.from(document.querySelectorAll("#view-work .worked button"));
    }
    function button(says, about) {
      const found = buttons().find(function (one) {
        return one.textContent === says && (!about || described(one) === about);
      });
      if (!found) {
        throw new Error("there is no button " + says + " " + (about || ""));
      }
      return found;
    }
    /* Press a button, so long after the last press that the page takes it. The browser puts the
       keyboard's place there. */
    async function presses(says, about) {
      await sleep(600);
      return then(function () {
        const one = typeof says === "string" ? button(says, about) : says;
        one.focus();
        one.click();
      });
    }
    /* The field with this label. */
    function field(says) {
      const label = Array.from(document.querySelectorAll("#view-work label")).find(function (one) {
        return one.textContent === says;
      });
      return label && byId(label.htmlFor);
    }
    function types(says, text) {
      const one = field(says);
      one.focus();
      one.value = text;
      one.dispatchEvent(new Event("input", { bubbles: true }));
    }
    /* Whether the browser would do what it does with this key. */
    function key(name, more) {
      return document.activeElement.dispatchEvent(new KeyboardEvent("keydown",
        Object.assign({ key: name, bubbles: true, cancelable: true }, more)));
    }
    /* Where the keyboard's place is: a field by its label, everything else by its words, and what
       says of it what it is for. */
    function place() {
      const one = document.activeElement;
      return [one.labels && one.labels.length ? one.labels[0].textContent : plain(one.innerText),
              described(one)];
    }
    /* What the line says that was done, and its button. */
    function done() {
      return stands("#work-done");
    }
    function troubles() {
      return stands("#view-work .change .trouble");
    }
    function takesBack() {
      return presses(document.querySelector("#work-done button"));
    }
    /* Whether what has the keyboard's place is in sight, and below it the line of what was done. */
    function inSight(one = document.activeElement) {
      const its = one.getBoundingClientRect();
      const line = byId("work-done").getBoundingClientRect();
      return its.top >= 0 && its.bottom <= (line.height ? line.top : innerHeight) &&
        line.bottom <= innerHeight;
    }
    /* What a change comes to: what was sent for it and what stands there then. */
    async function comes(act) {
      works();
      const now = await act();
      return { sent: works(), done: done(), aloud: plain(byId("copied").textContent),
               place: place(), sight: inSight(), all: now.all, said: now.said };
    }
"""

DAY = ["", {"day": "2026-03-10"}]
BACK = ["That is taken back."]
SENTENCE = "What was done on this day, in one sentence"
JOINED = "What a piece that was joined says of it"
RULES, PLANNING, COUNT, PHOTOS, UPDATE, MAIL = (title for title, _, _ in work_case.PIECES)
WROTE, AGREED, ANSWERED = (work_case.PIECES[number][1] for number in (0, 1, 5))


def put(*times, **where):
    """The change that gives times of the Tuesday to something."""
    return ["/put", {"times": [[*map(at, one.split("-"))] for one in times], **where}]


class Changed(Working):
    """The Tuesday on a page whose key may change something."""

    READ_ONLY = False

    @classmethod
    def steps(cls):
        return super().steps().replace("await begun();", HANDS + "await begun();", 1)

    @classmethod
    def given(cls):
        times = {time: at(time) for time in ("09:02", "11:00", "16:12")}
        return {**super().given(), "TIMES": times}

    def says(self, *lines):
        """The line of what was done, which has a button that takes it back."""
        return [self.written(" ".join(lines)), "Undo"]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NamedByHand(Changed):
    """A person without an agent gives the stretches of the day their titles, with the keyboard
    alone."""

    NAMED = False
    START = "job=acme&view=work"
    HINT = "Choose one, or give a new one a title of two to eight words."

    STEPS = """
    const NAME = "Piece of work";
    const WHEN = /*TIMES*/;
    function proposed() {
      return Array.from(field(NAME).list.options).map(function (one) { return one.value; });
    }
    function named(text) {
      return comes(function () {
        types(NAME, text);
        return then(function () { key("Enter"); });
      });
    }
    seen.buttons = buttons().map(function (one) { return [one.textContent, described(one)]; });
    works();
    /* Enter opens the field, and goes on for as long as it is held down. */
    button("Name it").focus();
    await presses(document.activeElement);
    seen.opened = { place: place(), proposed: proposed(), form: stands(".change"),
                    held: key("Enter", { repeat: true }), sent: works() };
    seen.refused = await named("Booking rules for returns.");
    seen.refused.trouble = troubles();
    seen.refused.typed = field(NAME).value;
    seen.first = await named("  Booking   rules for returns ");

    /* An input method takes an Enter for itself. Then the person leaves the field. */
    await presses(document.activeElement);
    types(NAME, "Weekly planning");
    key("Enter", { isComposing: true });
    seen.left = await comes(function () { return presses("Leave it"); });
    seen.fields = document.querySelectorAll(".change").length;

    /* One that belongs to the first piece. */
    await presses("Name it", plain(byId("work-" + WHEN["11:00"]).innerText));
    seen.proposed = proposed();
    seen.second = await named("booking rules FOR returns");
    await presses("Name it", plain(byId("work-" + WHEN["16:12"]).innerText));
    seen.third = await named("Mail");

    /* What was not counted. */
    await presses("Count it");
    seen.counted = await named("Reading");
    seen.back = await comes(takesBack);

    /* However the list stands in the window: each button, as it lies behind the line of what was
       done when the keyboard comes to it. */
    document.body.style.paddingBlock = "2000px";
    seen.behind = buttons().filter(function (one) {
      document.activeElement.blur();
      scrollBy(0, one.getBoundingClientRect().bottom - innerHeight + 4);
      const hidden = !inSight(one);
      one.focus();
      return !hidden || !inSight();
    }).map(described);
    """

    def test_every_time_that_can_be_named_has_a_button_that_says_which_it_is(self):
        times = ("09:02-10:09", "10:09-10:25", "10:25-11:00", "11:00-11:40", "12:25-13:20",
                 "13:20-13:45", "13:45-13:54", "14:10-15:05", "15:05-15:48", "15:48-16:12",
                 "16:12-16:30")
        self.assertEqual(self.seen["buttons"], [
            *(["Name it", self.written(time)] for time in times),
            ["Count it", self.written("13:54-14:10")]])

    def test_a_press_opens_one_field_and_an_enter_that_is_held_down_does_not_save_it(self):
        opened = self.seen["opened"]
        self.assertEqual((opened["place"], opened["proposed"], opened["held"], opened["sent"]),
                         (["Piece of work", self.HINT], [], False, []))
        self.assertEqual(opened["form"], ["Piece of work", self.HINT, "Save", "Leave it"])

    def test_a_text_that_no_piece_has_begins_a_new_one(self):
        """With the counted parts of the stretch, and with single blanks."""
        first = self.seen["first"]
        self.assertEqual(first["sent"], [
            put("09:02-09:48", "09:56-10:09", title=RULES), DAY])
        self.assertEqual(first["done"], self.says("09:02-10:09 is in Booking rules for returns "
                                                  "now."))
        self.assertEqual(first["all"][:9], self.lines("""
            59 min of work in 1 piece, between 09:02 and 10:09
            Each time opens its place in the Timeline.
            Booking rules for returns
            new
            59 min
            09:02-10:09 (59 min)
            Change
            Without a name
            5 h 20 min"""))

    def test_the_keyboards_place_goes_on_to_the_next_one(self):
        self.assertEqual([self.seen[step]["place"] for step in ("first", "left", "second")], [
            ["Name it", self.written(time)]
            for time in ("10:09-10:25", "10:09-10:25", "12:25-13:20")])
        self.assertEqual(self.seen["third"]["place"], ["Count it", self.written("13:54-14:10")])

    def test_what_has_the_keyboards_place_is_in_sight_above_the_line_of_what_was_done(self):
        for step in ("first", "left", "second", "third", "counted", "back"):
            with self.subTest(step=step):
                self.assertTrue(self.seen[step]["sight"])
        self.assertEqual(self.seen["behind"], [])

    def test_what_is_refused_stands_below_the_field_and_what_was_typed_stays(self):
        refused = self.seen["refused"]
        self.assertEqual((refused["place"], refused["typed"], refused["done"]),
                         (["Piece of work", self.HINT], "Booking rules for returns.", []))
        self.assertEqual(refused["trouble"], [
            "`Booking rules for returns.` is not a title. A title is two to eight words for what "
            "was worked on, such as `Booking rules for returns`, without a period at its end."])
        self.assertEqual([one for one, _ in refused["sent"]], ["/put", ""])

    def test_a_field_that_is_left_changes_nothing(self):
        self.assertEqual((self.seen["left"]["sent"], self.seen["fields"]), ([], 0))
        self.assertEqual(self.seen["left"]["done"], self.seen["first"]["done"],
                         "the last change can still be taken back")

    def test_the_title_of_a_piece_puts_the_time_there(self):
        """The field proposes the pieces that there are, and takes a title however it is written."""
        self.assertEqual(self.seen["proposed"], [RULES])
        self.assertEqual(self.seen["second"]["sent"], [put("11:00-11:40", piece=1), DAY])
        self.assertEqual(self.seen["second"]["done"],
                         self.says("11:00-11:40 is in Booking rules for returns now."))

    def test_time_in_which_nothing_happened_is_counted_until_that_is_taken_back(self):
        counted, back = self.seen["counted"], self.seen["back"]
        self.assertEqual((counted["sent"], back["sent"]), (
            [put("13:54-14:10", title="Reading"), DAY], [put("13:54-14:10", again=True), DAY]))
        self.assertIn("2 h 13 min of work in 3 pieces", counted["all"][0])
        self.assertNotIn("nothing changed on the screen", counted["all"])
        self.assertEqual(counted["place"], [self.written("13:54-14:10"), ""],
                         "there is no other one behind it")
        self.assertIn("1 h 57 min of work in 2 pieces", back["all"][0])
        self.assertEqual((back["done"], back["place"]),
                         (BACK, ["Count it", self.written("13:54-14:10")]))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Corrected(Changed):
    """What an agent said of a piece is corrected, and each correction taken back."""

    STEPS = """
    const SENTENCE = "What was done on this day, in one sentence";
    const JOINED = "What a piece that was joined says of it";
    const RULES = "Booking rules for returns";
    async function both(name, act) {
      seen[name] = await comes(act);
      seen[name].back = await comes(takesBack);
    }
    function saved() {
      return presses("Save");
    }
    seen.day = shown();
    seen.inks = [byId("title"), button("Count it")].map(function (one) {
      return getComputedStyle(one).color;
    });
    await presses("Change", RULES);
    seen.form = stands(".change");
    seen.fields = [field("Title").value, field(SENTENCE).value, place()];
    types("Title", "Rules for  returns ");
    types(SENTENCE, "Wrote the exception.\\nSent it to be reviewed.");
    await both("saved", saved);
    await presses("Change", RULES);
    types(SENTENCE, " ");
    await both("wordless", saved);
    await presses("Change", RULES);
    seen.same = await comes(saved);

    /* The title is taken and the sentence is not. */
    await presses("Change", RULES);
    types("Title", "Rules for returns");
    types(SENTENCE, "x".repeat(301));
    seen.half = await comes(saved);
    Object.assign(seen.half, { trouble: troubles(), typed: field(SENTENCE).value.length });
    types(SENTENCE, "Wrote the exception.");
    seen.rest = await comes(saved);

    await presses("Change", "Rules for returns");
    await both("idle", function () { return presses("This was no work"); });
    await presses("Change", "Rules for returns");
    await presses("This was no work");
    await presses("Change", "Rules for returns");
    types("Title", "Rules");
    seen.busy = await comes(function () { return presses("This was work"); });
    seen.busy.typed = field("Title").value;
    await presses("Leave it");

    await presses("Change", "Photographs of the shelves");
    seen.offered = Array.from(field("Join to another piece").options).map(function (one) {
      return [one.value, one.textContent];
    });
    seen.unchosen = await comes(function () { return presses("Join"); });
    seen.unchosen.trouble = troubles();
    types("Join to another piece", "3");
    await both("joined", function () { return presses("Join"); });
    await presses("Change", "Photographs of the shelves");
    types("Join to another piece", "3");
    await presses("Join");
    await presses("Change", "Count of the north shelves");
    seen.two = [field(SENTENCE).value, field(JOINED).value];
    types(JOINED, "Sorted them.");
    seen.second = await comes(saved);
    """

    def test_whatever_can_be_changed_has_a_button(self):
        lines = self.seen["day"]["all"]
        self.assertEqual([lines.count(word) for word in ("Change", "Name it", "Count it")],
                         [6, 1, 1])
        self.assertEqual(*self.seen["inks"], "a button looks as if it can be pressed")

    def test_a_piece_opens_with_what_can_be_changed_of_it(self):
        self.assertEqual(self.seen["fields"], [RULES, WROTE, ["Title", ""]])
        self.assertEqual([one for one in self.seen["form"] if one not in (
            "Choose a piece", PLANNING, COUNT, PHOTOS, UPDATE, MAIL)], self.lines("""
                Title
                What was done on this day, in one sentence
                Save
                Leave it
                09:02-10:25 (1 h 15 min)
                Take out
                11:00-11:40
                Take out
                14:10-15:05
                Take out
                Join to another piece
                Join
                This was no work""") + [
                    "The sentence and the times are those of this day. The rest holds for every "
                    "day of the piece."])

    def test_a_title_and_a_sentence_are_saved_together_and_taken_back_together(self):
        saved, back = self.seen["saved"], self.seen["saved"]["back"]
        said = "Wrote the exception. Sent it to be reviewed."
        self.assertEqual(saved["sent"], [
            ["/set", {"piece": 1, "title": "Rules for returns"}],
            ["/set", {"piece": 1, "day": "2026-03-10", "sentence": said}], DAY])
        self.assertEqual(saved["done"], self.says(
            "Booking rules for returns is called Rules for returns now. The sentence is saved."))
        self.assertEqual(saved["all"][2:7], self.lines(f"""
            Rules for returns
            new
            2 h 50 min
            {said}
            09:02-10:25 (1 h 15 min) · 11:00-11:40 · 14:10-15:05"""))
        self.assertEqual(saved["place"], ["Change", "Rules for returns"])
        self.assertEqual(saved["aloud"], saved["done"][0])
        self.assertEqual(back["sent"], [
            ["/set", {"piece": 1, "day": "2026-03-10", "sentence": WROTE}],
            ["/set", {"piece": 1, "title": RULES}], DAY])
        self.assertEqual((back["done"], back["place"], back["all"][2], back["all"][5]),
                         (BACK, ["Change", RULES], RULES, WROTE))

    def test_an_empty_sentence_is_taken_out(self):
        wordless = self.seen["wordless"]
        self.assertEqual(wordless["sent"], [
            ["/set", {"piece": 1, "day": "2026-03-10", "sentence": ""}], DAY])
        self.assertEqual(wordless["done"], self.says("The sentence is taken out."))
        self.assertNotIn(WROTE, wordless["all"])
        self.assertIn(WROTE, wordless["back"]["all"])

    def test_what_is_saved_as_it_was_sends_nothing(self):
        same = self.seen["same"]
        self.assertEqual((same["sent"], same["place"]), ([], ["Change", RULES]))
        self.assertNotIn("Save", same["all"])

    def test_what_was_taken_of_two_changes_is_said_and_the_other_one_stays_typed(self):
        half, rest = self.seen["half"], self.seen["rest"]
        self.assertEqual([one for one, _ in half["sent"]], ["/set", "/set", ""])
        self.assertEqual(half["done"], self.says(
            "Booking rules for returns is called Rules for returns now."))
        self.assertEqual((half["trouble"], half["typed"], half["all"][2]), (
            ["The sentence has 301 characters, and 300 are the most. Say in one what was done and "
             "where it stood."], 301, "Rules for returns"))
        self.assertEqual([body for name, body in rest["sent"] if name], [
            {"piece": 1, "day": "2026-03-10", "sentence": "Wrote the exception."}])

    def test_a_piece_is_no_work_on_every_day_until_that_is_taken_back(self):
        idle, busy = self.seen["idle"], self.seen["busy"]
        self.assertEqual((idle["sent"], idle["back"]["sent"], busy["sent"]), tuple(
            [["/set", {"piece": 1, "counts": counts}], DAY] for counts in (False, True, True)))
        self.assertEqual((idle["done"], busy["done"]), (
            self.says("Rules for returns is no work now, on every day."),
            self.says("Rules for returns is work now, on every day.")))
        self.assertIn("3 h 20 min of work in 5 pieces", idle["all"][0])
        self.assertIn("No work", idle["all"])
        self.assertEqual(idle["place"], ["Change", "Rules for returns"])
        self.assertEqual((busy["typed"], busy["place"]), ("Rules", ["Title", ""]),
                         "what is not saved yet stays")

    def test_a_piece_is_joined_to_another_one_until_that_is_taken_back(self):
        """The list has every piece but this one, the one that was worked on last first."""
        self.assertEqual(self.seen["offered"], [
            ["", "Choose a piece"], ["6", MAIL], ["5", UPDATE], ["1", "Rules for returns"],
            ["3", COUNT], ["2", PLANNING]])
        self.assertEqual((self.seen["unchosen"]["sent"], self.seen["unchosen"]["trouble"]),
                         ([], ["No piece is chosen."]))
        joined, back = self.seen["joined"], self.seen["joined"]["back"]
        self.assertEqual((joined["sent"], back["sent"]), tuple(
            [["/join", {"piece": 4, "into": into}], DAY] for into in (3, None)))
        self.assertEqual(joined["done"], self.says(
            f"{PHOTOS} belongs to {COUNT} now, on every day."))
        self.assertEqual((joined["place"], back["place"]), (["Change", COUNT], ["Change", PHOTOS]))
        self.assertIn(self.written("12:25-13:45"), joined["all"])
        self.assertNotIn(PHOTOS, joined["all"])
        self.assertIn(PHOTOS, back["all"])

    def test_each_of_two_joined_pieces_keeps_its_sentence(self):
        self.assertEqual(self.seen["two"], [work_case.PIECES[2][1], work_case.PIECES[3][1]])
        self.assertEqual(self.seen["second"]["sent"], [
            ["/set", {"piece": 4, "day": "2026-03-10", "sentence": "Sorted them."}], DAY])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class TakenOut(Changed):
    """Times that a person takes out of a piece, and what he does with them then."""

    STEPS = """
    const RULES = "Booking rules for returns";
    const WHEN = /*TIMES*/;
    function time(text) {
      return plain(byId("work-" + WHEN[text]).innerText);
    }
    function out(text) {
      return comes(function () { return presses("Take out", time(text)); });
    }
    await presses("Change", RULES);
    types("Title", "Rules");
    seen.out = await out("11:00");
    seen.out.typed = field("Title").value;
    seen.back = await comes(takesBack);
    seen.back.typed = field("Title").value;
    seen.parts = await out("09:02");
    await presses("Leave it");
    await presses("Name it", time("09:02"));
    types("Piece of work", "Rules for deliveries");
    seen.named = await comes(function () { return presses("Save"); });
    seen.unnamed = await comes(takesBack);
    await presses("Change", "Mail and small requests");
    seen.last = await out("16:12");
    seen.anew = await comes(takesBack);
    """

    def test_a_stretch_is_in_no_piece_then_and_the_fields_stay_open(self):
        out = self.seen["out"]
        self.assertEqual(out["sent"], [put("11:00-11:40", out=True), DAY])
        self.assertEqual((out["done"], out["place"], out["typed"]), (
            self.says("11:00-11:40 is in no piece now."),
            ["Take out", self.written("14:10-15:05")], "Rules"))
        self.assertIn("5 h 30 min of work in 6 pieces", out["all"][0])
        rest = out["all"][out["all"].index("In no piece"):]
        self.assertEqual(rest[:6], self.lines("""
            In no piece
            40 min
            11:00-11:40
            booking-rules.md - Editor
            Name it
            This was taken out by hand and is in no sum."""))

    def test_taking_it_back_puts_the_stretch_into_its_piece(self):
        back = self.seen["back"]
        self.assertEqual((back["sent"], back["done"], back["typed"]),
                         ([put("11:00-11:40", piece=1), DAY], BACK, "Rules"))
        self.assertEqual(back["place"], ["Title", ""])
        self.assertNotIn("In no piece", back["all"])

    def test_what_lies_in_a_gap_of_a_stretch_is_not_sent(self):
        self.assertEqual(self.seen["parts"]["sent"][0],
                         put("09:02-09:48", "09:56-10:25", out=True))

    def test_what_was_taken_out_can_be_named_and_is_out_again_when_that_is_taken_back(self):
        self.assertEqual((self.seen["named"]["sent"][0], self.seen["unnamed"]["sent"][0]), (
            put("09:02-09:48", "09:56-10:25", title="Rules for deliveries"),
            put("09:02-09:48", "09:56-10:25", out=True)))
        self.assertIn("Rules for deliveries", self.seen["named"]["all"])
        self.assertIn("In no piece", self.seen["unnamed"]["all"])

    def test_a_piece_that_went_with_its_last_time_is_given_back_under_its_title(self):
        """It has another number then, and says of the day what it had said."""
        last, anew = self.seen["last"], self.seen["anew"]
        self.assertNotIn(MAIL, last["all"])
        self.assertEqual(last["place"], [self.written("16:12-16:30"), ""])
        self.assertEqual(anew["sent"], [
            put("16:12-16:30", piece=6, sentence=ANSWERED),
            put("16:12-16:30", title=MAIL, sentence=ANSWERED), DAY])
        self.assertEqual((anew["done"], anew["said"]), (BACK, ""))
        for text in (MAIL, ANSWERED):
            self.assertEqual((last["all"].count(text), anew["all"].count(text)), (0, 1))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Anew(Changed):
    """The mail is no work, and the photographs count to it. Its own time is taken out, and it goes
    with that. The photographs are a piece of their own then, until that is taken back. The title is
    the person's, as every title is that he gives back."""

    STEPS = """
    const WHEN = /*TIMES*/;
    seen.before = (await then(function () {})).all;
    await presses("Change", "Mail and small requests");
    seen.out = await comes(function () {
      return presses("Take out", plain(byId("work-" + WHEN["16:12"]).innerText));
    });
    seen.back = await comes(takesBack);
    """

    @classmethod
    def names(cls):
        pieces = super().names()
        work_names.join(cls.store, "acme", "person", pieces[3], pieces[5], cls.now, "command")
        work_names.set_piece(cls.store, "acme", "person", pieces[5], clock.of(cls.store, "acme"),
                             cls.now, "command", title=MAIL, counts=False)
        return pieces

    def test_a_piece_that_went_is_given_back_as_it_was(self):
        """It says what it had said, is no work, and what was joined to it counts to it."""
        before, out, back = (self.seen[step] for step in ("before", "out", "back"))
        self.assertEqual([PHOTOS in shown for shown in (before, out["all"])], [False, True])
        self.assertEqual(back["sent"], [
            put("16:12-16:30", piece=6, sentence=ANSWERED),
            put("16:12-16:30", title=MAIL, sentence=ANSWERED),
            ["/set", {"piece": 7, "counts": False}], ["/join", {"piece": 4, "into": 7}], DAY])
        self.assertEqual((back["done"], back["all"]), (BACK, [*before, *BACK]))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Known(Changed):
    """A title that another piece has or had. One of them is too old to be proposed, and since the
    planning was joined to it, it has time on the Tuesday and that one's sentence."""

    STEPS = """
    const SENTENCE = "What was done on this day, in one sentence";
    function saved() {
      return presses("Save");
    }
    await presses("Change", "Photographs of the shelves");
    types("Title", "count of the North shelves");
    types(SENTENCE, "Sorted them.");
    seen.two = await comes(saved);
    seen.two.trouble = stands(".change .trouble");
    seen.joined = await comes(function () { return presses("Join the two"); });
    seen.apart = await comes(takesBack);
    await presses("Change", "Photographs of the shelves");
    types("Title", "Stock numbers");
    await saved();
    seen.old = await comes(function () { return presses("Join the two"); });
    await takesBack();

    await presses("Name it");
    types("Piece of work", "Delivery notes");
    seen.time = await comes(saved);
    seen.time.trouble = stands(".change .trouble");
    seen.put = await comes(function () { return presses("Put it there"); });
    seen.again = await comes(takesBack);

    await presses("Change", "Stock report");
    seen.out = await comes(function () { return presses("Take out"); });
    seen.back = await comes(takesBack);
    seen.back.typed = field(SENTENCE).value;
    """

    @classmethod
    def names(cls):
        pieces = super().names()
        for days, title, name in ((-60, "Stock numbers", "Stock report"),
                                  (-50, "Delivery notes", None)):
            cls.beside("09:00", "09:30", days)
            [old] = cls.named(work_case.DAY + timedelta(days), {"title": title, "times": [
                [DESK, *(at(one) + days * WHOLE_DAY for one in ("09:00", "09:30"))]]})
            if name:
                work_names.set_piece(cls.store, "acme", "person", old,
                                     clock.of(cls.store, "acme"), cls.now, "command", title=name)
                work_names.join(cls.store, "acme", "person", pieces[1], old, cls.now, "command")
        return pieces

    def test_two_pieces_with_one_title_can_be_joined_where_it_is_refused(self):
        """The sentence that was typed with it is saved before that."""
        two, joined = self.seen["two"], self.seen["joined"]
        self.assertEqual((two["sent"], two["trouble"]), (
            [["/set", {"piece": 4, "title": "count of the North shelves"}], DAY],
            ["A piece with this title is there already. The two can be made one. Join the two"]))
        said = {"piece": 4, "day": "2026-03-10", "sentence": "Sorted them."}
        self.assertEqual(joined["sent"], [["/set", said], ["/join", {"piece": 4, "into": 3}], DAY])
        self.assertEqual((joined["done"], joined["place"]), (self.says(
            f"The sentence is saved. {PHOTOS} belongs to {COUNT} now, on every day."),
            ["Change", COUNT]))
        self.assertIn("Sorted them.", joined["all"])

    def test_both_are_taken_back_together(self):
        apart = self.seen["apart"]
        said = {"piece": 4, "day": "2026-03-10", "sentence": work_case.PIECES[3][1]}
        self.assertEqual(apart["sent"], [["/join", {"piece": 4, "into": None}], ["/set", said],
                                         DAY])
        self.assertEqual((apart["done"], apart["place"]), (BACK, ["Change", PHOTOS]))

    def test_a_piece_is_named_as_it_is_called_now(self):
        self.assertEqual(self.seen["old"]["done"], self.says(
            f"{PHOTOS} belongs to Stock report now, on every day."))

    def test_time_can_be_put_into_the_piece_that_has_the_typed_title(self):
        time, there, again = (self.seen[step] for step in ("time", "put", "again"))
        self.assertEqual((time["sent"], time["trouble"]), (
            [put("13:45-13:54", title="Delivery notes"), DAY],
            ["A piece with this title is there already. The time can be put into it. "
             "Put it there"]))
        self.assertEqual((there["sent"], again["sent"]), (
            [put("13:45-13:54", piece=8), DAY], [put("13:45-13:54", again=True), DAY]))
        self.assertEqual((there["done"], again["done"]),
                         (self.says("13:45-13:54 is in Delivery notes now."), BACK))
        self.assertIn("Delivery notes", there["all"])

    def test_the_sentence_comes_back_with_the_only_time_of_its_day(self):
        """The piece itself was there all the time, for it has another day. Its fields are open."""
        out, back = self.seen["out"], self.seen["back"]
        self.assertEqual((out["sent"], back["sent"]), (
            [put("10:25-11:00", out=True), DAY],
            [put("10:25-11:00", piece=7, sentence=AGREED), DAY]))
        self.assertEqual((out["all"].count("Stock report"), back["all"].count("Stock report")),
                         (0, 1))
        self.assertEqual(out["done"], self.says("10:25-11:00 is in no piece now."),
                         "the piece that is gone was joined to the one that he took it out of")
        self.assertEqual(back["typed"], AGREED)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Others(Changed, Answered):
    """A day whose pieces are older than those of the last weeks: one without a sentence, and one
    that has only that of a piece which was joined to it."""

    NAMED = False
    DAYS = {"2026-03-10": answer(
        [titled(RULES, span("08:00-10:00", gaps=["08:30-08:40 still", "08:40-08:50 deleted"])),
         {**titled("Count", span("10:00-11:00"), number=20), "sentences": [
             {"text": "Entered it.", "writer": "chat", "at": at("10:00"), "piece": 21}]}],
        unnamed=[loose("11:00-11:30", "Mail")],
        known=[{"id": 3, "title": "Stock report for February", "joined": ["February numbers"]}])}

    STEPS = """
    function fields() {
      return Array.from(document.querySelectorAll(".change label")).map(function (one) {
        return [one.textContent, byId(one.htmlFor).value];
      });
    }
    await presses("Name it");
    seen.proposed = Array.from(field("Piece of work").list.options).map(function (one) {
      return one.value;
    });
    types("Piece of work", "february numbers");
    seen.known = (await comes(function () { return presses("Save"); })).sent[0];
    await presses("Leave it");
    await presses("Change", "Booking rules for returns");
    seen.fields = [fields()];
    seen.parts = (await comes(function () { return presses("Take out"); })).sent[0];
    await presses("Leave it");
    await presses("Change", "Count");
    seen.fields.push(fields());
    """

    def test_the_pieces_of_the_day_are_proposed_behind_those_of_the_last_weeks(self):
        self.assertEqual(self.seen["proposed"], ["Stock report for February", RULES, "Count"])

    def test_the_title_of_a_joined_piece_puts_the_time_into_the_one_that_has_it_now(self):
        self.assertEqual(self.seen["known"], put("11:00-11:30", piece=3))

    def test_a_piece_has_a_field_for_its_own_sentence_also_where_it_has_none(self):
        self.assertEqual(self.seen["fields"], [
            [["Title", RULES], [SENTENCE, ""], ["Join to another piece", ""]],
            [["Title", "Count"], [SENTENCE, ""], [JOINED, "Entered it."],
             ["Join to another piece", ""]]])

    def test_nothing_is_sent_of_two_gaps_beside_each_other(self):
        self.assertEqual(self.seen["parts"], put("08:00-08:30", "08:50-10:00", out=True))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Meanwhile(Changed):
    """What happens while a field is open: time goes on, the view is left, the server does not
    answer, and somebody else changes the same."""

    BUDGET = 4_000_000

    STEPS = """
    const RULES = "Booking rules for returns";
    const WHEN = /*TIMES*/;
    function saved() {
      return presses("Save");
    }
    function typed() {
      return field("Title") ? field("Title").value : null;
    }
    /* A field is open on Monday, and none on the day that is shown. */
    await then(function () { arrows()[0].click(); });
    await presses("Name it");
    await then(function () { arrows()[1].click(); });
    works();
    await sleep(700000);
    seen.closed = works();
    await presses("Change", RULES);
    types("Title", "Rules for returns");
    works();
    await does("goes_on");
    await sleep(700000);
    seen.open = [works(), typed()];
    await chosen("Tasks");
    await chosen("Work");
    seen.kept = [typed()];
    await then(function () { arrows()[0].click(); });
    seen.kept.push(typed());
    await then(function () { arrows()[1].click(); });
    seen.kept.push(typed());

    answers = false;
    seen.vain = await comes(saved);
    Object.assign(seen.vain, { trouble: troubles(), typed: typed() });
    answers = true;

    /* A double click, and a press while the first one has no answer yet. */
    let release;
    held = new Promise(function (resolve) { release = resolve; });
    await sleep(600);
    works();
    button("Save").click();
    button("Save").click();
    await sleep(700);
    button("Save").click();
    held = null;
    release();
    await sleep(500);
    seen.once = [works(), done(), troubles()];

    /* The view is left while a change has no answer yet. Behind that another one can be made. */
    await presses("Change", "Rules for returns");
    types("Title", "Rules");
    held = new Promise(function (resolve) { release = resolve; });
    await sleep(600);
    button("Save").click();
    await chosen("Tasks");
    held = null;
    release();
    await sleep(500);
    await chosen("Work");
    types("Title", "Rules for returns");
    seen.after = await comes(saved);

    /* Another day is chosen in the same moment. */
    await presses("Change", "Rules for returns");
    types("Title", RULES);
    held = new Promise(function (resolve) { release = resolve; });
    await sleep(600);
    button("Save").click();
    arrows()[0].click();
    held = null;
    release();
    await sleep(500);
    seen.moved = [byId("work-day").value, done()];
    await then(function () { arrows()[1].click(); });
    if (typed() !== null) {
      await presses("Leave it");
    }

    /* The piece goes, and then the one to which another one is to be joined. */
    await presses("Change", "Weekly planning");
    types("Title", "Planning");
    await does("planning_goes");
    seen.gone = await comes(saved);
    seen.gone.open = document.querySelectorAll(".change").length;
    await presses("Change", "Photographs of the shelves");
    types("Join to another piece", "3");
    await does("count_goes");
    seen.nowhere = await comes(function () { return presses("Join"); });
    seen.nowhere.trouble = troubles();

    /* What can be taken back goes with another day, and what was typed with another job. */
    await presses("This was no work");
    seen.line = [done()];
    await then(function () { arrows()[0].click(); });
    seen.line.push(done());
    await then(function () { arrows()[1].click(); });
    seen.line.push(done());
    await presses("Change", "Photographs of the shelves");
    types("Title", "Pictures");
    await then(function () {
      byId("job").value = "globex";
      byId("job").dispatchEvent(new Event("change"));
    });
    await opened("job=acme&view=work&date=2026-03-10");
    seen.again = document.querySelectorAll(".change").length;
    """

    @classmethod
    def names(cls):
        cls.beside("13:20", "15:00", -1)
        return super().names()

    @classmethod
    def goes_on(cls):
        cls.now += 600
        cls.beside("16:30", "16:40")

    @classmethod
    def goes(cls, *times):
        """Somebody else gives these times back to what has no name."""
        work_names.put(cls.store, "acme", "person", [tuple(map(at, one)) for one in times],
                       clock.of(cls.store, "acme"), {}, cls.now, "command", again=True)

    @classmethod
    def planning_goes(cls):
        cls.goes(("10:25", "11:00"))

    @classmethod
    def count_goes(cls):
        cls.goes(("12:25", "13:20"))

    def test_nothing_moves_while_a_field_is_open(self):
        """One that is open on another day holds nothing back."""
        self.assertEqual(self.seen["open"], [[], "Rules for returns"])
        self.assertEqual(self.seen["closed"], [DAY, DAY])

    def test_what_was_typed_stays_when_the_view_or_the_day_is_left(self):
        self.assertEqual(self.seen["kept"], ["Rules for returns", None, "Rules for returns"])

    def test_without_an_answer_the_view_says_so_below_the_fields(self):
        vain = self.seen["vain"]
        self.assertEqual((vain["trouble"], vain["typed"], vain["done"], vain["said"]),
                         ([UNREACHABLE], "Rules for returns", [], ""))

    def test_a_double_click_and_a_press_too_many_send_one_change(self):
        sent, done, troubles = self.seen["once"]
        self.assertEqual(sent, [["/set", {"piece": 1, "title": "Rules for returns"}], DAY])
        self.assertEqual((done, troubles), (self.says(
            "Booking rules for returns is called Rules for returns now."), []))

    def test_a_change_whose_answer_came_too_late_holds_back_no_other_one(self):
        self.assertEqual(self.seen["after"]["sent"], [
            ["/set", {"piece": 1, "title": "Rules for returns"}], DAY])
        self.assertEqual(self.seen["moved"], ["2026-03-09", []], "the other day stays")

    def test_a_piece_that_is_gone_is_said_to_be_and_the_day_is_asked_for_again(self):
        gone, nowhere = self.seen["gone"], self.seen["nowhere"]
        self.assertEqual((gone["said"], gone["open"], gone["sent"][-1]),
                         ("There is no piece of work 2 any more.", 0, DAY))
        self.assertIn("5 h 35 min of work in 5 pieces", gone["all"][0])
        self.assertEqual((nowhere["trouble"], nowhere["said"], nowhere["sent"][-1]),
                         (["There is no piece of work 3 any more."], "", DAY))

    def test_what_was_done_can_be_taken_back_until_another_day_is_shown(self):
        self.assertEqual(self.seen["line"], [
            self.says(f"{PHOTOS} is no work now, on every day."), [], []])

    def test_what_was_typed_goes_with_the_job(self):
        self.assertEqual(self.seen["again"], 0)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Unanswered(Changed):
    """A change is made, and no answer comes to the question for the day behind it. Then none comes
    to a change either."""

    STEPS = """
    lists = false;
    await presses("Name it");
    types("Piece of work", "Mail");
    seen.unread = await comes(function () { return presses("Save"); });
    seen.unread.open = document.querySelectorAll(".change").length;
    await presses("Change", "Mail and small requests");
    await presses("Take out");
    lists = true;
    seen.old = await comes(takesBack);
    await presses("Change", "Booking rules for returns");
    await presses("Take out");
    await presses("Leave it");
    answers = false;
    seen.vain = await comes(takesBack);
    """

    def test_a_list_that_is_an_old_one_is_said_to_be(self):
        unread = self.seen["unread"]
        self.assertEqual((unread["said"], unread["open"]), (UNREACHABLE, 0))
        self.assertEqual(unread["done"], self.says("13:45-13:54 is in Mail now."))

    def test_what_went_is_given_back_although_the_list_still_has_it(self):
        self.assertEqual(self.seen["old"]["sent"], [
            put("16:12-16:30", piece=6, sentence=ANSWERED),
            put("16:12-16:30", title=MAIL, sentence=ANSWERED), DAY])

    def test_what_could_not_be_taken_back_can_be_taken_back_once_more(self):
        vain = self.seen["vain"]
        self.assertEqual((vain["said"], vain["done"], vain["place"]), (
            UNREACHABLE, self.says("09:02-10:25 is in no piece now."), ["Undo", ""]))
        self.assertEqual([one for one, _ in vain["sent"]], ["/put", ""],
                         "a new piece takes the time only where the old one is gone")


class Elsewhere(Changed):
    """Somebody else names times of the day since the page has asked for its list."""

    NAMED = False
    CALL = "Call with the doctor"

    @classmethod
    def given(cls):
        return {**super().given(), "TIMES": {time: at(time) for time in ("09:02", "14:10")}}

    @classmethod
    def elsewhere(cls, title, *spans):
        """A piece of work is begun with these times and a sentence."""
        work_names.put(cls.store, "acme", "person",
                       [tuple(map(at, span.split("-"))) for span in spans],
                       clock.of(cls.store, "acme"), {}, cls.now, "command", title=title,
                       sentence="Agreed on the date.")

    @classmethod
    def calls(cls):
        cls.elsewhere(cls.CALL, "14:20-14:40")

    @classmethod
    def many(cls):
        """Five pieces, one of which has time in another place too."""
        cls.elsewhere("Call one", "09:02-09:05")
        cls.elsewhere("Call two", "09:05-09:12")
        cls.elsewhere("Call three", "09:12-09:25", "16:12-16:20")
        cls.elsewhere("Call four", "09:25-09:27")
        cls.elsewhere("Call five", "09:27-09:28")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OverAnother(Elsewhere):
    """The person changes times of which another piece has got a part by then."""

    GONE = f'It took 20 min out of "{Elsewhere.CALL}", of which nothing is left.'

    STEPS = """
    const RULES = "Booking rules for returns";
    const WHEN = /*TIMES*/;
    function time(text) {
      return plain(byId("work-" + WHEN[text]).innerText);
    }
    async function names(text, title) {
      await presses("Name it", time(text));
      types("Piece of work", title);
      return comes(function () { return presses("Save"); });
    }
    await does("calls");
    seen.over = await names("14:10", RULES);
    seen.back = await comes(takesBack);

    /* The part is named behind the change, and that is taken back over it. */
    await names("14:10", RULES);
    await does("calls");
    seen.undone = await comes(takesBack);

    /* It is named behind the list from which the person takes the whole stretch out. */
    await names("14:10", RULES);
    await does("calls");
    await presses("Change", RULES);
    seen.out = await comes(function () { return presses("Take out", time("14:10")); });
    seen.put = await comes(takesBack);

    await does("many");
    seen.several = await names("09:02", "Reading");
    seen.fewer = [];
    for (const some of ["three", "four"]) {
      await takesBack();
      await does(some);
      seen.fewer.push((await names("09:02", "Reading")).done[0]);
    }
    """

    @classmethod
    def three(cls, title="Mail number"):
        """The third one has time in another place too."""
        cls.elsewhere(f"{title} one", "09:02-09:05")
        cls.elsewhere(f"{title} two", "09:05-09:12")
        cls.elsewhere(f"{title} three", "09:12-09:14", "16:20-16:22")

    @classmethod
    def four(cls):
        cls.three("Letter number")
        cls.elsewhere("Letter number four", "09:14-09:15", "16:22-16:24")

    def test_a_piece_that_goes_is_named_behind_what_was_done(self):
        """And read aloud with it."""
        over = self.seen["over"]
        self.assertEqual(over["done"], self.says(
            f"14:10-15:05 is in Booking rules for returns now. {self.GONE}"))
        self.assertEqual(over["aloud"], over["done"][0])
        self.assertNotIn(self.CALL, over["all"])

    def test_taking_it_back_gives_the_other_piece_nothing(self):
        """The whole time has no name again, as in the list from which the person named it."""
        back = self.seen["back"]
        self.assertEqual(back["sent"], [put("14:10-15:05", again=True), DAY])
        self.assertEqual(back["done"], BACK)
        self.assertNotIn(self.CALL, back["all"])

    def test_what_taking_it_back_takes_is_named_too(self):
        """But not the piece into which he had put the time himself."""
        self.assertEqual(self.seen["undone"]["done"], [f"That is taken back. {self.GONE}"])

    def test_the_piece_out_of_which_he_takes_a_stretch_is_not_named(self):
        """That it loses the time is what he asks for. What another one loses is not."""
        self.assertEqual(self.seen["out"]["done"],
                         self.says(f"14:10-15:05 is in no piece now. {self.GONE}"))
        self.assertEqual(self.seen["put"]["done"], BACK)

    def test_three_are_named_and_the_others_are_counted(self):
        """Those that are gone first."""
        self.assertEqual(self.seen["several"]["done"], self.says(
            "09:02-10:09 is in Reading now.",
            'It took 7 min out of "Call two", of which nothing is left.',
            'It took 3 min out of "Call one", of which nothing is left.',
            'It took 2 min out of "Call four", of which nothing is left, and 2 more pieces lost '
            "time."))
        self.assertEqual([one.partition("left. It took 2 min ")[2] for one in self.seen["fewer"]],
                         ['out of "Mail number three".',
                          'out of "Letter number three", and 1 more piece lost time.'])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class LongLine(Elsewhere):
    """What was done takes ten lines, on a narrow page."""

    STEPS = """
    const WHEN = /*TIMES*/;
    const line = byId("work-done");
    /* Where a part of the line lies in what is shown of it: how far its upper edge is below that of
       the line, and its lower edge above that of the line. */
    function lies(one) {
      const its = one.getBoundingClientRect();
      const all = line.getBoundingClientRect();
      return [its.top - all.top, all.bottom - its.bottom];
    }
    async function names(text) {
      await presses("Name it", plain(byId("work-" + WHEN[text]).innerText));
      types("Piece of work", "Reading");
      return comes(function () { return presses("Save"); });
    }
    document.body.style.width = "360px";
    await does("many");
    seen.several = await names("09:02");
    seen.first = Array.from(line.children).map(lies);
    seen.button = [line.lastChild.textContent, line.lastChild.offsetHeight];
    line.scrollTop = 1000;
    seen.last = lies(line.firstChild);
    await does("calls");
    seen.next = await names("14:10");
    seen.again = lies(line.firstChild);
    document.body.style.paddingBlock = "2000px";
    seen.behind = buttons().filter(function (one) {
      document.activeElement.blur();
      scrollBy(0, one.getBoundingClientRect().bottom - innerHeight + 4);
      one.focus();
      return !inSight();
    }).map(described);
    """

    def test_what_has_the_keyboards_place_is_in_sight_above_it(self):
        self.assertTrue(self.seen["several"]["sight"])
        self.assertEqual(self.seen["behind"], [])

    def test_its_text_moves_within_it_from_the_first_word_to_the_last(self):
        above, below = self.seen["first"][0]
        self.assertGreaterEqual(above, 0)
        self.assertLess(below, -100, "the text is much longer than the line")
        self.assertGreaterEqual(self.seen["last"][1], 0)

    def test_its_button_is_in_sight_beside_the_first_words(self):
        """And as high as any other: its word is not broken."""
        self.assertEqual(self.seen["button"], ["Undo", 44])
        self.assertGreaterEqual(min(self.seen["first"][1]), 5, "with the mark of the focus")

    def test_the_next_one_begins_with_its_first_word(self):
        """Whoever has read the one before to its end has moved its text."""
        self.assertIn(self.CALL, self.seen["next"]["done"][0])
        above, below = self.seen["again"]
        self.assertGreaterEqual(above, 0)
        self.assertLess(below, 0)


class Opened(Changed, Sized):
    """The fields of a piece and of a time with the longest texts, in a window of the size
    `WINDOW`."""

    STEPS = """
    await presses("Change", "W".repeat(60));
    await presses("Name it");
    """ + Sized.STEPS + """
    seen.open = document.querySelectorAll(".change").length;
    """

    def lies(self):
        super().lies()
        self.assertEqual(self.seen["open"], 2)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NarrowFields(Opened):
    PAGE = 360

    def test_the_fields_are_in_the_window_at_360_pixels(self):
        self.lies()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class EnlargedFields(Opened):
    WINDOW = (683, 384)

    def test_the_fields_are_in_the_window_at_200_percent(self):
        self.lies()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WideFields(Opened):
    WINDOW = (1366, 768)

    def test_the_fields_are_in_the_window_at_1366_pixels(self):
        self.lies()


if __name__ == "__main__":
    unittest.main()
