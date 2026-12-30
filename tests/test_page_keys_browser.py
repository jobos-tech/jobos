"""The keys of the server's view Timeline, in a headless Chrome: `j` and `k`, which go from meeting
to meeting, and the table of the keys, which a line under the bars opens.

A key is pressed where the keyboard's place is, with what is held down together with it. What the
keys of a bar do is held by `tests/test_page2_keys.py` and `tests/test_page3_keys.py`, and how the
page hands a key to the view that is shown by `tests/test_page_views_browser.py` as well. The page
is driven as in `tests/test_page_hours_browser.py`.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest

from tests.test_page2_bars import DAY, clock
from tests.test_page2_sight import Sized
from tests.test_page_browser import chrome
from tests.test_page_hours_browser import Lately
from tests.test_page_settings_browser import HOUR

# What stands on a key in the table, and what a browser calls it.
SIGNS = {"→": "ArrowRight", "↑": "ArrowUp", "←": "ArrowLeft", "↓": "ArrowDown", "Space": " ",
         "Esc": "Escape"}


class Pressed(Lately):
    """Three computers with a meeting each. The second meeting goes on when the third begins."""

    BEGIN = Lately.BEGIN + """
    /* Press a key, and say whether the page took it. */
    function key(sign, held) {
      const event = new KeyboardEvent("keydown",
        Object.assign({ key: sign, bubbles: true, cancelable: true }, held));
      document.activeElement.dispatchEvent(event);
      return event.defaultPrevented;
    }
    function listed() {
      return Array.from(document.querySelectorAll("#meetings button"));
    }
    /* What is chosen, and what was asked for, but for the six pictures of a stretch. They come once
       it has rested, and each of them is 320 pixels wide. */
    function found() {
      return {
        marked: listed().map(function (one) {
          return one.getAttribute("aria-current") === "true";
        }).indexOf(true),
        moment: byId("moment").textContent, words: words(), said: all("#turns .words"),
        under: byId("under").textContent,
        asked: asked.splice(0).filter(function (one) {
          return ["timeline", "meetings", "tasks", "clients"].indexOf(one[0]) < 0 &&
            one[1].width !== "320";
        })
      };
    }
    /* The page asks for a picture once the moment has rested. */
    async function keyed(sign, held) {
      asked.length = 0;
      const taken = key(sign, held);
      await sleep(700);
      return Object.assign({ taken: taken }, found());
    }
    async function clicked(number) {
      asked.length = 0;
      await after(function () { listed()[number].click(); });
      return found();
    }
    """

    @classmethod
    def records(cls):
        super().records()
        cls.paired("desk", "desk", "00a000")
        cls.recorded("desk", "05:00", "06:00")
        cls.met("desk", "05:10", "05:40", "Good evening.")
        cls.paired("studio", "studio", "0000e0")
        cls.recorded("studio", "08:00", "09:00")
        cls.met("studio", "08:15", "08:45", "Can you hear me?")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Meetings(Pressed):
    # Which key, and the number of the meeting in the list that is chosen then. None is at first.
    KEYS = (("k", 2), ("j", 2), ("k", 1), ("k", 0), ("k", 0), ("j", 1), ("j", 2))

    STEPS = """
    await begun();
    await sleep(500);
    seen.keys = [];
    for (const sign of /*KEYS*/) {
      seen.keys.push(await keyed(sign));
    }
    seen.clicked = [];
    for (const number of [0, 1, 2]) {
      seen.clicked.push(await clicked(number));
    }
    /* A moment that lies in no meeting is chosen. */
    seen.beside = [];
    for (const sign of ["j", "k"]) {
      await opened("job=acme&view=timeline&client=" + WHO.laptop + "&at=/*BESIDE*/");
      const beside = found().marked;
      seen.beside.push([beside, (await keyed(sign)).marked]);
    }
    asked.length = 0;
    key("k");
    key("k", { repeat: true });
    await sleep(700);
    seen.quick = found();
    /* The person has moved down to the list. */
    function head() {
      return byId("screen-head").getBoundingClientRect().top;
    }
    scrollTo(0, document.body.scrollHeight);
    seen.head = [head()];
    key("j");
    seen.head.push(head());
    """

    @classmethod
    def given(cls):
        return {"KEYS": [sign for sign, _ in cls.KEYS], "BESIDE": DAY + 8 * HOUR + 50 * 60}

    def test_a_meeting_chooses_its_stretch_and_j_and_k_go_to_the_next_and_the_one_before(self):
        """A key does what a click on that meeting does: its first moment is chosen, its transcript
        stands beside the screen and the address names it."""
        clicked = self.seen["clicked"]
        self.assertEqual([one["marked"] for one in clicked], [0, 1, 2])
        for number, key, begins in ((0, "desk", 5 * HOUR + 600), (1, "laptop", 8 * HOUR + 600),
                                    (2, "studio", 8 * HOUR + 900)):
            words = clicked[number]["words"]
            self.assertEqual((words["client"], words["at"]), (self.who[key], str(DAY + begins)))
            self.assertEqual(len(clicked[number]["said"]), 1)
        before = None
        for (sign, number), seen in zip(self.KEYS, self.seen["keys"], strict=True):
            with self.subTest(key=sign, meeting=number):
                self.assertTrue(seen["taken"])
                same = {name: seen[name] for name in ("marked", "moment", "words", "said")}
                self.assertEqual(same, {name: clicked[number][name] for name in same})
                self.assertEqual(seen["asked"],
                                 [] if number == before else clicked[number]["asked"])
            before = number

    def test_where_no_meeting_is_chosen_both_keys_choose_the_last_one(self):
        """At first, when nothing is, and also where the chosen moment lies in no meeting."""
        self.assertEqual(self.seen["keys"][0]["marked"], 2)
        self.assertEqual(self.seen["beside"], [[-1, 2], [-1, 2]])

    def test_a_key_that_is_held_down_asks_for_the_picture_where_it_rests(self):
        self.assertEqual(self.seen["quick"]["marked"], 0)
        self.assertEqual([one for one in self.seen["quick"]["asked"] if one[0] == "frame"],
                         [one for one in self.seen["clicked"][0]["asked"] if one[0] == "frame"])

    def test_the_screen_comes_into_sight_at_once(self):
        """As it does with a click on the list, which stands below it."""
        before, after = self.seen["head"]
        self.assertLess(before, 0)
        self.assertGreaterEqual(after, 0)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Begins(Pressed):
    """Meetings of which the first minutes were not recorded, beside others. A meeting is wider than
    the sound by which it was found, so one whose recording began with the call is among them.

    The last three go on over a midnight of the job's clock, which is 12:00 here."""

    # What is chosen for each meeting of the list, in its order: the pairing that is asked for the
    # picture and the moment, and whether the moment was recorded.
    LATELY = (("late", "2:15:07", True), ("before", "3:10", True), ("desk", "5:10", True),
              ("laptop", "8:10", True), ("studio", "8:15", True), ("whole", "11:40", True),
              ("after", "11:45", False), ("over", "12:05", True))
    # The same of those three on the day before that midnight and on the day after it.
    DAYS = {"2026-03-13": (("whole", "11:40", True), ("after", "11:45", False),
                           ("over", "11:50", False)),
            "2026-03-14": (("whole", "12:00", True), ("after", "12:00", False),
                           ("over", "12:05", True))}

    STEPS = """
    await begun();
    await sleep(500);
    const many = listed().length;
    seen.clicked = [];
    for (let number = 0; number < many; number += 1) {
      seen.clicked.push(await clicked(number));
    }
    /* From the last one, which is chosen now, to the first and back. */
    seen.k = [];
    while (seen.k.length < many - 1) {
      seen.k.unshift(await keyed("k"));
    }
    seen.j = [];
    while (seen.j.length < many - 1) {
      seen.j.push(await keyed("j"));
    }
    seen.days = {};
    for (const day of /*DAYS*/) {
      await opened("job=acme&view=timeline&day=" + day);
      seen.days[day] = [];
      for (const back of [3, 2, 1]) {
        seen.days[day].push(await clicked(listed().length - back));
      }
    }
    """

    @classmethod
    def records(cls):
        super().records()
        # Between two stretches, of which the second begins within the meeting.
        cls.paired("late", "late", "a0a000")
        cls.recorded("late", "01:00", "02:05")
        cls.recorded("late", "02:15:07", "03:00")
        cls.met("late", "02:10", "02:40", "late")
        # A computer that was paired anew. What it recorded before is on its bar as well.
        cls.paired("before", "anew", "00a0a0", end="leave")
        cls.recorded("before", "03:00", "03:12")
        cls.paired("anew", "anew", "a000a0")
        cls.recorded("anew", "03:20", "03:50")
        cls.met("anew", "03:10", "03:40", "anew")
        cls.paired("whole", "whole", "0000a0")
        cls.recorded("whole", "11:30", "12:10")
        cls.met("whole", "11:40", "12:10", "whole")
        # Its recording begins with the first second after the meeting.
        cls.paired("after", "after", "a00000")
        cls.recorded("after", "12:15", "12:25")
        cls.met("after", "11:45", "12:15", "after")
        cls.paired("over", "over", "a0a0a0")
        cls.recorded("over", "12:05", "12:20")
        cls.met("over", "11:50", "12:20", "over")

    @classmethod
    def given(cls):
        return {"DAYS": list(cls.DAYS)}

    def chosen(self, seen, client, time, recorded):
        """That the pairing was asked for its picture at this moment, that the address names both,
        and that the line under the bars says whether there is a recording."""
        at = str(DAY + clock(time))
        self.assertEqual((seen["words"]["client"], seen["words"]["at"]), (self.who[client], at))
        self.assertEqual([(asked["client"], asked["at"]) for kind, asked in seen["asked"]
                          if kind == "frame"], [(self.who[client], at)])
        self.assertEqual("no recording" in seen["under"], not recorded, seen["under"])
        self.assertEqual(len(seen["said"]), 1, "its transcript stands beside the screen")

    def test_a_meeting_begins_with_its_first_recorded_second(self):
        """By a click, by `j` and by `k`. One that was recorded before it began, or was not recorded
        at all, begins with its own first second."""
        for how, seen in (("click", self.seen["clicked"]), ("k", self.seen["k"]),
                          ("j", [None, *self.seen["j"]])):
            for number, (found, expected) in enumerate(zip(seen, self.LATELY)):
                if found:
                    with self.subTest(how=how, meeting=expected[0]):
                        self.chosen(found, *expected)
                        self.assertEqual(found["marked"], number)
        self.assertEqual([len(self.seen[how]) for how in ("clicked", "k", "j")],
                         [len(self.LATELY), *[len(self.LATELY) - 1] * 2])

    def test_a_moment_that_is_not_shown_is_not_chosen(self):
        """Neither one of the day before, where the meeting began, nor one of the day after, where
        its recording does."""
        for day, meetings in self.DAYS.items():
            for found, expected in zip(self.seen["days"][day], meetings, strict=True):
                with self.subTest(day=day, meeting=expected[0]):
                    self.chosen(found, *expected)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Places(Pressed):
    # Where the keyboard's place is and what is held down, and whether the key works there.
    FIELDS = {"day": False, "job": False, "text": False}
    PLACES = {"title": True, "last": True, "play": True}
    HELD = {"nothing": ({}, True), "Shift": ({"shiftKey": True}, True),
            "Alt": ({"altKey": True}, False), "Ctrl": ({"ctrlKey": True}, False),
            "the command key": ({"metaKey": True}, False),
            "Alt and Ctrl": ({"altKey": True, "ctrlKey": True}, False),
            "AltGr": ({"modifierAltGraph": True}, True),
            "AltGr as Alt and Ctrl": ({"modifierAltGraph": True, "altKey": True, "ctrlKey": True},
                                      True),
            "AltGr and the command key": ({"modifierAltGraph": True, "metaKey": True}, False)}

    STEPS = """
    await begun();
    await sleep(500);
    /* Press `k` with the last meeting chosen: where it works it leads to the one before. */
    async function tried(place, held) {
      await clicked(2);
      if (place) {
        place.focus();
      } else {
        document.activeElement.blur();
      }
      const there = document.activeElement === (place || document.body);
      const pressed = await keyed("k", held);
      return [there, pressed.taken, pressed.marked, pressed.asked.length > 0];
    }
    const text = document.body.appendChild(document.createElement("textarea"));
    text.id = "text";
    seen.places = {};
    for (const name of /*PLACES*/) {
      seen.places[name] = await tried(byId(name));
    }
    seen.places.bar = await tried(document.querySelector(".bar"));
    seen.places.meeting = await tried(listed()[0]);
    seen.held = {};
    for (const [name, held] of Object.entries(/*HELD*/)) {
      seen.held[name] = await tried(null, held);
    }
    await clicked(2);
    document.activeElement.blur();
    /* It takes the stretch back that the meeting chose, and has nothing to do after that. */
    key("Escape");
    seen.others = [];
    for (const sign of ["x", "K", "Escape"]) {
      seen.others.push(await keyed(sign));
    }

    /* The view is not shown, and shown again. */
    await chosen("Tasks");
    seen.elsewhere = await keyed("k");
    await chosen("Timeline");
    seen.again = await keyed("k");

    /* What is to be shown is on its way. */
    let come = null;
    late.timeline = new Promise(function (resolve) { come = resolve; });
    byId("earlier").click();
    await sleep(300);
    document.activeElement.blur();
    seen.waits = await keyed("k");
    late = {};
    come();
    await sleep(500);
    seen.day = await keyed("k");
    await pressed("earlier");
    seen.empty = await keyed("k");
    """

    @classmethod
    def given(cls):
        return {"PLACES": [*cls.FIELDS, *cls.PLACES],
                "HELD": {name: held for name, (held, _) in cls.HELD.items()}}

    def test_no_key_of_the_view_works_in_a_field_or_with_ctrl(self):
        """Nor with Alt or the command key: these are the browser's. A keyboard that gives a sign
        with AltGr can say that Alt and Ctrl are held down with it, and the sign counts."""
        expected = {**self.FIELDS, **self.PLACES, "bar": True, "meeting": True}
        for name, works in expected.items():
            with self.subTest(place=name):
                self.assertEqual(self.seen["places"][name],
                                 [True, works, 1 if works else 2, works])
        for name, (_, works) in self.HELD.items():
            with self.subTest(held=name):
                self.assertEqual(self.seen["held"][name],
                                 [True, works, 1 if works else 2, works])

    def test_every_other_key_is_the_browsers(self):
        for seen in self.seen["others"]:
            self.assertEqual((seen["taken"], seen["marked"], seen["asked"]), (False, 2, []))

    def test_the_keys_hold_in_the_timeline_alone_and_where_it_shows_a_meeting(self):
        """While the page waits for another day nothing is chosen on the one before."""
        for name in ("elsewhere", "waits", "empty"):
            with self.subTest(step=name):
                self.assertEqual((self.seen[name]["taken"], self.seen[name]["asked"]),
                                 (False, []))
        self.assertEqual((self.seen["again"]["taken"], self.seen["again"]["marked"]), (True, 1))
        self.assertEqual((self.seen["day"]["taken"], self.seen["day"]["marked"]), (True, 2))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Table(Pressed):
    STEPS = """
    await begun();
    await sleep(500);
    const keys = document.querySelector("#view-timeline details");
    const line = keys.querySelector("summary");
    const table = keys.querySelector("table");
    seen.below = line.getBoundingClientRect().top >=
      document.querySelector("#bars .hours").getBoundingClientRect().bottom;
    seen.closed = [line.textContent, line.checkVisibility(), table.checkVisibility()];
    line.click();
    await sleep(100);
    seen.open = [table.checkVisibility(), document.documentElement.scrollWidth <= innerWidth];
    /* The keys of the applications have a row where a computer has a log of its windows. */
    seen.rows = Array.from(table.querySelectorAll("tbody tr:not([hidden])")).map(function (row) {
      return [Array.from(row.querySelectorAll("th kbd")).map(function (one) {
        return one.textContent;
      }), row.querySelector("td").textContent];
    });
    seen.taken = {};
    seen.rows.flatMap(function (row) { return row[0]; }).forEach(function (sign) {
      document.querySelector(".bar").focus();
      seen.taken[sign] = key(/*SIGNS*/[sign] || sign);
    });
    /* The last one led to another view. */
    await chosen("Timeline");
    """

    @classmethod
    def given(cls):
        return {"SIGNS": SIGNS}

    def test_a_line_under_the_bars_opens_the_table_of_the_keys(self):
        self.assertTrue(self.seen["below"])
        self.assertEqual((self.seen["closed"], self.seen["open"]),
                         (["Keys", True, False], [True, True]))
        self.assertEqual(self.seen["rows"], [
            [["j", "k"], "The next and the previous meeting. Where none is chosen, both choose the "
                         "last one."],
            [["w"], "Watch the chosen stretch, or stop."],
            [["d"], "What a file of the chosen stretch would hold, before it is built. Esc takes "
                    "the question back."],
            [["[", "]"], "The beginning of the chosen stretch a minute earlier, and a minute "
                         "later."],
            [["{", "}"], "The end of the chosen stretch a minute earlier, and a minute later."],
            [["Esc"], "Show the picture as a whole again, or else stop watching, or else take the "
                      "stretch back."],
            [["→", "↑"], "On a bar: a minute forward, and ten with Shift."],
            [["←", "↓"], "On a bar: a minute back, and ten with Shift."],
            [["Home", "End"], "On a bar: its first and its last picture."],
            [["Enter", "Space"], "On a bar: the screen of the moment anew."],
            [["/"], "The search, from every view."]])

    def test_each_key_of_the_table_works(self):
        self.assertEqual(self.seen["taken"], dict.fromkeys(self.seen["taken"], True))
        self.assertEqual(len(self.seen["taken"]), 18)


# Steps that put a text under the pointer which no type sets in one line of a window, the page's own
# many times over, and say how the line under the bars stands with it: where the sentences and the
# line of the keys end, where the next section begins, how wide the words are and how wide their
# room, and what stands for words that are cut. The page's own text is there again afterward.
LONG = """
    const under = byId("under");
    const own = under.textContent;
    under.textContent = Array(12).fill(own).join(" ");
    seen.long = {
      lines: ["under", "soon"].map(byId)
        .concat(document.querySelector("#view-timeline summary")).map(function (line) {
          return line.getBoundingClientRect().bottom;
        }),
      head: byId("screen-head").getBoundingClientRect().top,
      words: under.scrollWidth, room: under.clientWidth,
      high: under.getBoundingClientRect().height,
      line: parseFloat(getComputedStyle(under).lineHeight),
      ends: [under.getBoundingClientRect().right, byId("soon").getBoundingClientRect().left],
      cut: getComputedStyle(under).textOverflow
    };
    under.textContent = own;
"""


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class TableOnANarrowScreen(Table, Sized):
    WINDOW = (500, 900)

    STEPS = Table.STEPS + LONG

    def test_a_long_text_under_the_pointer_stands_whole_on_as_many_lines_as_it_needs(self):
        long = self.seen["long"]
        self.assertLessEqual(long["words"], long["room"])
        self.assertGreater(long["high"], 2 * long["line"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class TableInAWideWindow(Table, Sized):
    """One that is not high: the line takes no height of its own there."""

    WINDOW = (1366, 768)

    STEPS = """
    await begun();
    await sleep(500);
    seen.lines = ["under", "soon"].map(byId)
      .concat(document.querySelector("#view-timeline summary")).map(function (line) {
        return line.getBoundingClientRect().bottom;
      });
    seen.heads = [false, true, false].map(function (without) {
      document.querySelector("#view-timeline details").hidden = without;
      return byId("screen-head").getBoundingClientRect().top;
    });
    """ + LONG + Table.STEPS

    def test_the_line_stands_beside_the_sentences_under_the_bars(self):
        """What is below stands where it stood without the line."""
        self.assertLess(max(self.seen["lines"]) - min(self.seen["lines"]), 4)
        self.assertEqual(self.seen["heads"], self.seen["heads"][:1] * 3)

    def test_a_text_under_the_pointer_that_is_wider_than_its_room_gives_way(self):
        """Whatever the type is. The three keep their one line and what is below stands where it
        stood: the sentence under the pointer ends where its room does, before the next sentence
        begins, with an ellipsis for the words that the line does not hold."""
        long = self.seen["long"]
        self.assertLess(max(long["lines"]) - min(long["lines"]), 4)
        self.assertEqual(long["head"], self.seen["heads"][0])
        self.assertGreater(long["words"], long["room"])
        self.assertAlmostEqual(long["high"], long["line"], delta=1)
        right, next_left = long["ends"]
        self.assertLess(right, next_left)
        self.assertEqual(long["cut"], "ellipsis")


if __name__ == "__main__":
    unittest.main()
