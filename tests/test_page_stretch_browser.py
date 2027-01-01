"""A stretch that is chosen on the server's page, in a headless Chrome: how a person chooses one, by
dragging over a bar, by a meeting, by two times or by an address, how it is trimmed, which pictures
the page has of it, how it is watched from its first to its last moment, and what takes it back.

The page is driven as in `tests/test_page_hours_browser.py`, whose clocks these tests have as well:
the browser is on UTC, and midnight of the job is noon of the browser. A pointer is what a browser
says of one: a script sends the page the events of a press, of its moves and of its end, with the
click that a browser makes of a press. What a mouse or a finger itself does no test here can show.
Nor does a recording play here, because the time of these pages runs on while nothing happens: the
steps have a player that goes by that time and says of itself what a browser's says (`PLAYER`).

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import json
import unittest
from unittest import mock

from jobos import ring
from jobos.server import page, timeline
from tests.clock_case import NOBODYS_ZONE, signed
from tests.test_page2_bars import DAY, NONE_CHOSEN, Driven, clock
from tests.test_page2_sight import Sized
from tests.test_page_browser import chrome
from tests.test_page_clock_browser import BACK, CASE, MADE_UP
from tests.test_page_hours_browser import LIES, Lately
from tests.test_page_settings_browser import HOUR

MINUTE = 60
PIXEL = 65      # how many seconds a pixel of the bar shows at the most, in a window of 800 pixels


def at(text):
    """A moment of the 14th by UTC, from a time such as 8:10 or 8:10:30."""
    return DAY + clock(text)


class Stretched(Lately):
    """The last hours of three computers. The laptop recorded an hour and had a meeting in it. The
    studio was paired anew around midnight of the job, which is 12:00 here: it recorded before that
    and after, with a meeting each time. Of the twins two pairings recorded at the same time, so
    each has a bar of its own."""

    BEGIN = Lately.BEGIN + """
    const [LAPTOP, STUDIO, TWIN, OTHER] = [0, 1, 2, 3];
    /* A moment of the 14th by UTC. */
    function at(text) {
      const parts = text.split(":").map(Number);
      return /*DAY*/ + parts[0] * 3600 + parts[1] * 60 + (parts[2] || 0);
    }
    function bar(number) {
      return document.querySelectorAll("#bars .bar")[number];
    }
    /* Where a bar shows a moment, as a place in the window. */
    function place(one, moment) {
      const first = Number(one.getAttribute("aria-valuemin"));
      const length = Number(one.getAttribute("aria-valuemax")) + 1 - first;
      const box = one.querySelector("svg").getBoundingClientRect();
      return box.left + (moment - first) * box.width / length;
    }
    /* What a browser says of a pointer at a place in the window. */
    function pointer(one, kind, x, more) {
      one.dispatchEvent(new PointerEvent(kind, Object.assign({ bubbles: true, cancelable: true,
        pointerId: 1, pointerType: "mouse", isPrimary: true, clientX: x,
        button: kind === "pointermove" ? -1 : 0, buttons: kind === "pointerup" ? 0 : 1 }, more)));
    }
    function click(one, x) {
      one.dispatchEvent(new MouseEvent("click", { bubbles: true, clientX: x }));
    }
    /* Press a bar at the first of these places, move on to the others, and let go at the last one.
       Gives what stood there before that and what stands there then. */
    async function pulled(one, places, more) {
      const last = places[places.length - 1];
      pointer(one, "pointerdown", places[0], more);
      places.slice(1).forEach(function (x) { pointer(one, "pointermove", x, more); });
      const during = stretch();
      pointer(one, "pointerup", last, more);
      click(one, last);
      await sleep(400);
      return { during: during, then: stretch() };
    }
    async function drag(number, from, to) {
      const one = bar(number);
      return (await pulled(one, [place(one, at(from)), place(one, at(to))])).then;
    }
    /* Press a key where the keyboard's place is, and say whether the page took it. */
    function key(sign, held) {
      const event = new KeyboardEvent("keydown",
        Object.assign({ key: sign, bubbles: true, cancelable: true }, held));
      document.activeElement.dispatchEvent(event);
      return event.defaultPrevented;
    }
    function listed() {
      return Array.from(document.querySelectorAll("#meetings button"));
    }
    /* The stretch that is chosen, as the page shows it: in the panel, on the bars, in the line
       under them and in the address. `times` is what the browser writes for its two ends. */
    function stretch() {
      const address = words();
      const place = document.activeElement;
      return {
        panel: shows(byId("stretch")), line: byId("stretched").textContent,
        times: address.from ? [address.from, address.to].map(function (moment) {
          return writes(Number(moment), ZONE).minute;
        }).join(" to ") : null,
        marks: Array.from(document.querySelectorAll("#bars .bar")).flatMap(function (one, number) {
          return Array.from(one.querySelectorAll(".band")).map(function (band) {
            return [number, Number(band.getAttribute("x")), Number(band.getAttribute("width")),
                    Array.from(one.querySelectorAll(".edge")).map(function (edge) {
                      return Number(edge.getAttribute("x1"));
                    })];
          });
        }),
        meetings: Array.from(document.querySelectorAll("#within button")).map(function (one) {
          return one.textContent;
        }),
        stops: ["begin-back", "begin-on", "end-back", "end-on"].filter(function (name) {
          return byId(name).getAttribute("aria-disabled") === "true";
        }),
        now: Array.from(document.querySelectorAll("#bars .now")).map(function (line) {
          return line.getAttribute("visibility") === "visible"
            ? Number(line.getAttribute("x1")) : null;
        }),
        under: byId("under").textContent, moment: byId("moment").textContent,
        said: all("#turns .words"), words: address, title: byId("title").textContent,
        place: place === document.body ? null : place.id || place.className
      };
    }
    """

    @classmethod
    def records(cls):
        super().records()
        cls.paired("before", "studio", "00a000", end="leave")
        cls.recorded("before", "11:00", "11:55")
        cls.met("before", "11:30", "11:50", "Good evening.")
        cls.paired("studio", "studio", "0000e0")
        cls.recorded("studio", "12:00", "12:20")
        cls.met("studio", "12:05", "12:20", "Good morning.")
        for key, digits in (("twin", "a000a0"), ("other", "a0a000")):
            cls.paired(key, "twin", digits)
            cls.recorded(key, "06:00", "07:00")

    FIRST = DAY     # the first moment that the last hours show, by the bars

    def shows(self, seen, bar, name, first, last, lasts, *clients):
        """That the page shows this stretch everywhere, whose ends are moments. A line stands at
        each end that lies in the range."""
        self.assertEqual({word: seen["words"].get(word) for word in ("from", "to", "clients")},
                         {"from": str(first), "to": str(last),
                          "clients": ",".join(self.who[key] for key in clients)})
        self.assertEqual((seen["panel"], seen["line"]), (True, f"{name}, {seen['times']}, {lasts}"))
        self.assertEqual(seen["marks"], [[bar, first - self.FIRST, last - first,
                                          [first - self.FIRST, last - self.FIRST]]])

    def none(self, seen):
        """That no stretch is chosen."""
        self.assertEqual((seen["panel"], seen["marks"]), (False, []))
        self.assertEqual(set(seen["words"]) & {"from", "to", "clients"}, set())


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Dragged(Stretched):
    """A pointer on a bar. An hour of the bar is wider here than fifty pixels."""

    STEPS = """
    await begun();
    await sleep(500);
    const laptop = bar(LAPTOP);
    const here = place(laptop, at("8:10:20"));
    seen.first = stretch();
    seen.touch = getComputedStyle(laptop).touchAction;

    /* A press that does not move, and one that moves a little. */
    seen.clicked = (await pulled(laptop, [here])).then;
    const near = place(laptop, at("8:40"));
    seen.little = await pulled(laptop, [near, near + 3.9]);
    /* One that moves four pixels, and one that comes back to where it began. */
    seen.four = await pulled(laptop, [here, here + 4]);
    seen.back = await pulled(laptop, [here, here + 60, here + 1]);
    /* From one moment to another, and the other way round. */
    const ends = [place(laptop, at("8:10:20")), place(laptop, at("8:34:40"))];
    key("Escape");
    seen.forth = await pulled(laptop, [ends[0], ends[0] + 9, ends[1]]);
    key("Escape");
    seen.back_again = await pulled(laptop, [ends[1], ends[1] - 9, ends[0]]);
    /* From one full minute to another. */
    seen.full = await drag(LAPTOP, "8:20", "8:25");
    /* Past the two ends of the bar. */
    const box = laptop.querySelector("svg").getBoundingClientRect();
    seen.over = (await pulled(laptop, [here, box.right + 40])).then;
    seen.under = (await pulled(laptop, [here, box.left - 40])).then;

    /* What is no drag: another button, another finger, one that the browser takes away because the
       person scrolls, a press that has left the bar, and one that ended where the page did not see
       it. */
    seen.before = await drag(LAPTOP, "8:20", "8:25");
    seen.no = {};
    seen.no.button = (await pulled(laptop, ends, { button: 2, buttons: 2 })).then;
    seen.no.finger = (await pulled(laptop, ends, { pointerId: 2, isPrimary: false })).then;
    pointer(laptop, "pointerdown", ends[0]);
    pointer(laptop, "pointermove", ends[1]);
    seen.taken = stretch();
    pointer(laptop, "pointercancel", ends[1]);
    seen.no.scrolled = stretch();
    pointer(laptop, "pointermove", ends[0], { buttons: 0 });
    seen.no.hovers = stretch();
    pointer(laptop, "pointerdown", ends[0]);
    pointer(laptop, "pointermove", ends[0] + 1);
    pointer(laptop, "pointerleave", ends[0] + 1);
    pointer(laptop, "pointermove", ends[1]);
    pointer(laptop, "pointerup", ends[1]);
    seen.no.left = stretch();
    pointer(laptop, "pointerdown", ends[0]);
    pointer(laptop, "pointermove", ends[1], { buttons: 0 });
    seen.no["ended elsewhere"] = stretch();
    pointer(laptop, "pointerup", ends[0]);
    /* The click of a drag is no click, and the next one is one. */
    const other = place(laptop, at("8:50"));
    seen.next = (await pulled(laptop, [other])).then;
    """

    def test_a_press_that_does_not_move_is_a_click_and_one_that_does_is_a_stretch(self):
        """Four pixels are a move, also of a pointer that comes back."""
        self.none(self.seen["first"])
        for name in ("clicked", "little"):
            seen = self.seen[name] if name == "clicked" else self.seen[name]["then"]
            with self.subTest(press=name):
                self.none(seen)
                self.assertEqual(seen["words"]["client"], self.who["laptop"])
        self.assertAlmostEqual(int(self.seen["clicked"]["words"]["at"]), at("8:10:20"),
                               delta=PIXEL)
        moment = self.seen["little"]["then"]["words"]["at"]
        self.assertAlmostEqual(int(moment), at("8:43"), delta=2 * PIXEL)
        for name, pixels in (("four", 4), ("back", 1)):
            seen = self.seen[name]["then"]
            with self.subTest(press=name):
                self.assertEqual(seen["words"]["from"], str(at("8:10")))
                ends = at("8:10:20") + pixels * PIXEL + MINUTE
                self.assertTrue(at("8:10") < int(seen["words"]["to"]) <= ends)
                self.assertEqual(seen["words"]["at"], moment, "the moment stays")

    def test_a_drag_runs_from_the_full_minute_before_it_to_the_full_minute_after_it(self):
        """Whichever way it goes. Where it began or ended with a full minute it is that one, and
        past the end of the bar it is the end of the range."""
        for name in ("forth", "back_again"):
            with self.subTest(drag=name):
                self.shows(self.seen[name]["then"], 0, "laptop", at("8:10"), at("8:35"),
                           "25 minutes", "laptop")
        self.shows(self.seen["full"], 0, "laptop", at("8:20"), at("8:25"), "5 minutes", "laptop")
        self.shows(self.seen["over"], 0, "laptop", at("8:10"), at("13:00"), "4 hours 50 minutes",
                   "laptop")
        self.shows(self.seen["under"], 0, "laptop", at("0:00"), at("8:11"), "8 hours 11 minutes",
                   "laptop")

    def test_a_drag_marks_the_time_under_it_while_it_lasts(self):
        """On the bar and with its two times in the line under the bars. The panel waits for its
        end."""
        for name in ("forth", "back_again"):
            during, then = self.seen[name]["during"], self.seen[name]["then"]
            with self.subTest(drag=name):
                self.assertEqual(during["marks"], then["marks"])
                self.assertEqual(during["under"], then["times"])
                self.assertEqual((during["panel"], then["panel"]), (False, True))
        self.assertEqual(self.seen["little"]["during"]["marks"], [])

    def test_what_is_no_drag_leaves_the_stretch_as_it_was(self):
        self.assertNotEqual(self.seen["taken"]["marks"], self.seen["before"]["marks"])
        for name, seen in self.seen["no"].items():
            with self.subTest(press=name):
                for part in ("marks", "line"):
                    self.assertEqual(seen[part], self.seen["before"][part], part)
                self.assertNotIn(" to ", seen["under"].split(",")[0])

    def test_the_click_that_ends_a_drag_chooses_no_moment_and_the_next_one_does(self):
        """And that one keeps the stretch."""
        seen = self.seen["next"]
        self.assertAlmostEqual(int(seen["words"]["at"]), at("8:50"), delta=PIXEL)
        self.assertNotEqual(seen["moment"], self.seen["before"]["moment"])
        self.assertEqual((seen["marks"], seen["line"]),
                         (self.seen["before"]["marks"], self.seen["before"]["line"]))

    def test_a_finger_drags_sideways_and_scrolls_the_page_up_and_down(self):
        self.assertEqual(self.seen["touch"], "pan-y")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class DraggedByWhoReadsOnly(Dragged):
    READ_ONLY = True


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Meetings(Stretched):
    STEPS = """
    await begun();
    await sleep(500);
    seen.clicked = [];
    for (const number of [0, 1, 2]) {
      await after(function () { listed()[number].click(); });
      seen.clicked.push(stretch());
    }
    seen.keys = [];
    for (const sign of ["k", "k", "j", "j", "j"]) {
      key(sign);
      await sleep(400);
      seen.keys.push(stretch());
    }
    /* The list of the panel. */
    seen.beside = [];
    for (const ends of [["11:20", "11:30"], ["11:20", "11:31"], ["11:49", "12:06"],
                        ["11:50", "12:05"], ["8:15", "8:25"]]) {
      seen.beside.push(await drag(STUDIO, ends[0], ends[1]));
    }
    await drag(STUDIO, "11:40", "12:10");
    seen.chosen = [];
    for (const number of [1, 0, 0]) {
      await after(function () { document.querySelectorAll("#within button")[number].click(); });
      seen.chosen.push(stretch());
      bar(STUDIO).focus();
      key("ArrowRight");
      await sleep(400);
    }
    seen.list = listed().map(function (one) { return one.textContent; });
    """

    def test_a_meeting_chooses_its_stretch_and_j_and_k_go_to_the_next_and_the_one_before(self):
        """From its start to its end, whatever of it was recorded."""
        meetings = ((0, "laptop", at("8:10"), at("8:30"), "20 minutes", "laptop"),
                    (1, "studio", at("11:30"), at("11:50"), "20 minutes", "before"),
                    (1, "studio", at("12:05"), at("12:20"), "15 minutes", "studio"))
        for meeting, seen in zip(meetings, self.seen["clicked"], strict=True):
            self.shows(seen, *meeting)
            self.assertEqual(seen["words"]["at"], str(meeting[2]), "its first moment")
            self.assertEqual(len(seen["said"]), 1)
        for number, seen in zip((1, 0, 1, 2, 2), self.seen["keys"], strict=True):
            same = ("line", "marks", "words", "moment", "said")
            self.assertEqual({name: seen[name] for name in same},
                             {name: self.seen["clicked"][number][name] for name in same})

    def test_the_panel_lists_the_meetings_of_the_computer_that_overlap_the_stretch(self):
        """As the list below does, with where the transcript stands. One that ends as the stretch
        begins, or begins as it ends, is not in it, nor is one of another computer."""
        _, evening, morning = self.seen["list"]
        self.assertIn("transcript ready", evening)
        self.assertEqual([seen["meetings"] for seen in self.seen["beside"]],
                         [[], [evening], [evening, morning], [], []])

    def test_a_click_on_one_in_the_panel_shows_its_transcript_and_keeps_the_stretch(self):
        """The moment that is chosen then is the first one of the meeting that lies in the stretch.
        Where the moment lies in the meeting already it stays."""
        first, second, third = self.seen["chosen"]
        self.assertEqual([one["said"] for one in (first, second, third)],
                         [["Good morning."], ["Good evening."], ["Good evening."]])
        self.assertEqual([one["words"]["at"] for one in (first, second, third)],
                         [str(at(time)) for time in ("12:05", "11:40", "11:41")])
        for seen in (first, second, third):
            self.assertEqual((seen["words"]["from"], seen["words"]["to"]),
                             (str(at("11:40")), str(at("12:10"))))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class MeetingOverMidnight(Stretched):
    STEPS = """
    await begun();
    await sleep(500);
    await pressed("earlier");
    seen.days = [];
    for (const number of [2, 0]) {
      await after(function () { listed()[number].click(); });
      seen.days.push(stretch());
      await pressed("later");
    }
    """

    @classmethod
    def records(cls):
        super().records()
        cls.met("studio", "11:52", "12:03", "Good night.")

    def test_a_stretch_that_is_chosen_lies_in_the_day_that_is_shown(self):
        """So a meeting over midnight has a stretch on each of the two days."""
        midnight = at("12:00")
        evening, morning = self.seen["days"]
        for seen, first, last, client, place in (
                (evening, at("11:52"), midnight, "before", 24 * HOUR - 8 * MINUTE),
                (morning, midnight, at("12:03"), "studio", 0)):
            self.assertEqual({word: seen["words"][word] for word in ("from", "to", "clients")},
                             {"from": str(first), "to": str(last), "clients": self.who[client]})
            self.assertEqual(seen["marks"], [[1 if place else 0, place, last - first,
                                              [place, place + last - first]]])
            self.assertEqual(seen["said"], ["Good night."])


FIELDS = """
    /* Type a time into one of the two fields, as a browser gives it to the page. */
    async function typed(end, time) {
      byId(end).focus();
      byId(end).value = time;
      byId(end).dispatchEvent(new Event("change", { bubbles: true }));
      await sleep(50);
      return fields();
    }
    /* What stands in the fields and beside each, with the buttons among that. */
    function fields() {
      return Object.assign(stretch(), {
        fields: ["from", "to"].map(function (end) { return byId(end).value; }),
        says: ["from-says", "to-says"].map(function (name) { return byId(name).textContent; }),
        asks: ["from-says", "to-says"].map(function (name) {
          return Array.from(byId(name).querySelectorAll("button")).map(function (one) {
            return one.textContent;
          });
        })
      });
    }
"""


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Typed(Stretched):
    """The two fields above the bars, in the last hours and on a day. The clock of the job is twelve
    hours behind that of the browser. No moment is chosen at first."""

    START = "job=acme&view=timeline" + NONE_CHOSEN

    # What is typed into which field, one after another in the last hours, which are 12:00 of the
    # 13th to 1:00 of the 14th by the clock of the job. Then what stands in the fields, and the
    # stretch that is chosen then, by UTC.
    LATELY = (("from", "20:10", ["20:10", ""], None), ("to", "20:35", ["20:10", "20:35"],
                                                       ("8:10", "8:35")),
              ("to", "20:36", ["20:10", "20:36"], ("8:10", "8:36")),
              ("to", "20:10", ["20:10", "20:10"], ("8:10", "8:36")),
              ("to", "20:36", ["20:10", "20:36"], ("8:10", "8:36")),
              ("from", "23:30", ["23:30", "20:36"], ("8:10", "8:36")),
              ("from", "10:15", ["10:15", "20:36"], ("8:10", "8:36")),
              ("from", "23:30", ["23:30", "20:36"], ("8:10", "8:36")),
              ("to", "00:20", ["23:30", "00:20"], ("11:30", "12:20")),
              ("to", "01:00", ["23:30", "01:00"], ("11:30", "13:00")),
              ("from", "", ["", "01:00"], ("11:30", "13:00")),
              ("from", "12:00", ["12:00", "01:00"], ("0:00", "13:00")),
              ("from", "10:15", ["10:15", "01:00"], ("0:00", "13:00")),
              ("to", "00:40", ["10:15", "00:40"], ("0:00", "13:00")),
              ("to", "12:00", ["10:15", "12:00"], ("0:00", "13:00")))
    LATE = "The end has to come after the beginning."
    NOT_THERE = "There is no {} in the last 12 hours."
    SAYS = {3: ["", LATE], 5: ["", LATE], 6: [NOT_THERE.format("10:15"), ""], 7: ["", LATE],
            12: [NOT_THERE.format("10:15"), ""], 13: [NOT_THERE.format("10:15"), ""],
            14: [NOT_THERE.format("10:15"), NOT_THERE.format("12:00")]}

    STEPS = FIELDS + """
    await begun();
    await sleep(500);
    seen.first = fields();
    seen.above = byId("from").getBoundingClientRect().bottom <=
      document.querySelector("#bars").getBoundingClientRect().top;
    seen.lately = [];
    for (const [end, time] of /*LATELY*/) {
      seen.lately.push(await typed(end, time));
    }
    /* The fields go with the stretch, however it is chosen. */
    seen.follow = [];
    for (const act of [
      function () { return drag(LAPTOP, "8:20", "8:40"); }, function () { key("]"); },
      function () { byId("end-back").click(); }, function () { listed()[0].click(); },
      function () { byId("close").click(); }
    ]) {
      document.activeElement.blur();
      await act();
      await sleep(400);
      seen.follow.push(fields());
    }
    /* Whose bar it is: that of the chosen stretch, else that of the moment, else the first. */
    await after(function () { click(bar(STUDIO), place(bar(STUDIO), at("11:40"))); });
    await typed("from", "23:10");
    seen.whose = [await typed("to", "23:20")];
    await after(function () { click(bar(LAPTOP), place(bar(LAPTOP), at("8:40"))); });
    seen.whose.push(await typed("to", "23:25"));

    /* A time that is typed halfway when the bars are drawn anew. */
    byId("close").click();
    await typed("from", "20:20");
    await record("12:50", "12:55");
    await minute();
    seen.half = fields();
    seen.then = await typed("to", "20:30");

    /* On a day. Its last moment is the 0:00 of the next one. */
    await pressed("later");
    seen.day = [fields(), await typed("from", "00:05"), await typed("to", "00:15"),
                await typed("to", "00:00"), await typed("from", "00:00")];
    await opened("job=acme&view=timeline&day=2026-03-13");
    await typed("from", "20:10");
    seen.whose.push(await typed("to", "20:20"));
    await opened("job=acme&view=timeline&day=2026-03-20");
    seen.empty = shows(byId("from"));

    /* A stretch whose first moment is within a minute, and one that goes on over midnight. */
    seen.kept = [];
    for (const [ends, end, time] of [[["8:10:20", "8:30"], "to", "20:11"],
                                     [["11:20", "12:15"], "from", "23:00"]]) {
      await opened("job=acme&view=timeline&day=2026-03-13&from=" + at(ends[0]) + "&to=" +
        at(ends[1]) + "&clients=" + (end === "to" ? WHO.laptop : WHO.studio));
      seen.kept.push([fields(), await typed(end, time)]);
    }

    /* Last hours that are all of one date. */
    now(/*NOW*/ + 14 * 3600);
    await record("20:00", "21:00");
    await opened("job=acme&view=tasks");
    await opened("job=acme&view=timeline");
    await typed("from", "08:10");
    seen.one = await typed("to", "08:20");
    """

    @classmethod
    def given(cls):
        return {"LATELY": [[end, time] for end, time, *_ in cls.LATELY]}

    def test_a_typed_time_is_the_jobs_and_is_found_on_the_right_date_in_the_last_hours(self):
        self.assertTrue(self.seen["above"], "they stand above the bars")
        self.assertEqual((self.seen["first"]["fields"], self.seen["first"]["says"]),
                         (["", ""], ["", ""]))
        for number, (typed, seen) in enumerate(zip(self.LATELY, self.seen["lately"], strict=True)):
            end, time, stand, chosen = typed
            with self.subTest(typed=(end, time)):
                self.assertEqual(seen["fields"], stand)
                self.assertEqual((seen["words"].get("from"), seen["words"].get("to")),
                                 tuple(str(at(one)) for one in chosen) if chosen else (None, None))
                self.assertEqual(seen["says"], self.SAYS.get(number, ["", ""]))

    def test_a_typed_time_is_found_once_where_the_last_hours_have_one_date(self):
        self.assertEqual((self.seen["one"]["asks"], self.seen["one"]["words"]["from"],
                          self.seen["one"]["words"]["to"]),
                         ([[], []], str(at("20:10")), str(at("20:20"))))

    def test_an_end_that_is_not_after_its_beginning_is_said_and_changes_nothing(self):
        """Nor does a time that the last hours have not."""
        for number in self.SAYS:
            before, seen = self.seen["lately"][number - 1], self.seen["lately"][number]
            for part in ("line", "marks", "words"):
                self.assertEqual(seen[part], before[part])

    def test_the_fields_show_the_stretch_however_it_is_chosen(self):
        self.assertEqual([seen["fields"] for seen in self.seen["follow"]],
                         [["20:20", "20:40"], ["20:21", "20:40"], ["20:21", "20:39"],
                          ["20:10", "20:30"], ["", ""]])
        self.assertEqual(self.seen["follow"][0]["says"], ["", ""], "what was said before is gone")

    def test_a_typed_stretch_is_of_the_computer_that_was_chosen_before(self):
        """Also where the page chose it by itself, and of the first one where none was."""
        self.assertEqual([seen["marks"][0][0] for seen in self.seen["whose"]], [1, 1, 1])
        self.assertEqual(self.seen["lately"][1]["marks"][0][0], 0)

    def test_a_time_that_is_typed_halfway_stays_when_the_bars_are_drawn_anew(self):
        self.assertEqual(self.seen["half"]["fields"], ["20:20", ""])
        self.assertEqual((self.seen["then"]["words"]["from"], self.seen["then"]["words"]["to"]),
                         (str(at("8:20")), str(at("8:30"))))

    def test_midnight_ends_a_day_and_begins_it(self):
        first, begins, ends, midnight, whole = self.seen["day"]
        self.assertEqual((first["fields"], begins["panel"]), (["", ""], False))
        noon = at("12:00")      # midnight of the job, with which its 14th begins
        self.assertEqual([(int(seen["words"]["from"]) - noon, int(seen["words"]["to"]) - noon)
                          for seen in (ends, midnight, whole)],
                         [(300, 900), (300, 24 * HOUR), (0, 24 * HOUR)])
        self.assertFalse(self.seen["empty"], "where nothing was recorded there is no stretch")

    def test_a_field_says_the_minute_and_the_stretch_keeps_its_moment(self):
        """It is a minute long at the least. An end behind midnight stays where it was."""
        for (before, after), fields, ends in zip(self.seen["kept"], (
                (["20:10", "20:30"], ["20:10", "20:11"]), (["23:20", "00:15"], ["23:00", "00:15"])),
                (("8:10:20", "8:11:20"), ("11:00", "12:15")), strict=True):
            self.assertEqual((before["fields"], after["fields"]), fields)
            self.assertEqual((after["words"]["from"], after["words"]["to"]),
                             tuple(str(at(end)) for end in ends))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class TypedOnAChangedClock(Stretched):
    """A time that a made-up clock shows twice, and one that it passes over: on their day, and in
    the last hours. The laptop recorded in the hours beside each change."""

    STEPS = MADE_UP + FIELDS + """
    await begun();
    await sleep(500);
    seen.cases = [];
    for (const one of /*CASES*/) {
      made = function (moment) { return moment < one.change ? one.before : one.after; };
      now(one.change + 4 * 3600);
      const found = [];
      for (const address of ["job=acme&view=timeline&day=" + one.day, "job=acme&view=timeline"]) {
        await opened("job=acme&view=tasks");
        await opened(address);
        const first = await typed("from", one.typed);
        const second = await typed("to", one.after_it);
        const chosen = [];
        for (let number = 0; number < second.asks[0].length; number += 1) {
          byId("from-says").querySelectorAll("button")[number].click();
          await sleep(50);
          chosen.push(fields());
          await typed("from", one.typed);
        }
        /* The later one is chosen before the other end is known. */
        const early = [];
        if (chosen.length) {
          byId("close").click();
          await typed("from", one.typed);
          byId("from-says").querySelectorAll("button")[1].click();
          await sleep(50);
          early.push(fields(), await typed("to", one.after_it));
        }
        found.push({ first: first, second: second, chosen: chosen, early: early,
                     day: byId("day").value });
      }
      found.push(one.moments.map(function (moment) { return writes(moment, ZONE).minute; }));
      seen.cases.push(found);
    }
    """

    @classmethod
    def cases(cls):
        """The clock that is put back and the one that is put forward, each with a time of its
        change and one an hour and a half after it."""
        found = []
        for case, time in ((BACK, "02:30"), (CASE["forward at 2:00"], "02:30")):
            (typed,) = [one for one in case.typed if one.time.endswith(f"T{time}")]
            found.append((case, time, typed.moments))
        return found

    @classmethod
    def records(cls):
        super().records()
        for case, _, _ in cls.cases():
            for begins in (case.change - HOUR, case.change + HOUR):
                day, second = divmod(begins - DAY, 24 * HOUR)
                first, after = (f"{one // HOUR}:{one // 60 % 60}:{one % 60}"
                                for one in (second, second + HOUR))
                cls.recorded("laptop", first, after, day=day)

    @classmethod
    def given(cls):
        return {"CASES": [{"day": case.day, "before": case.before, "change": case.change,
                           "after": case.after, "typed": time, "after_it": "04:30",
                           "moments": list(moments)} for case, time, moments in cls.cases()]}

    def test_a_typed_time_that_comes_twice_is_asked_for(self):
        """Beside the field stand both with their offsets, and the person chooses one. Nothing is
        guessed, also where the other end is known. The keyboard's place is in the field then."""
        case, _, moments = self.cases()[0]
        *views, times = self.seen["cases"][0]
        self.assertEqual((len(moments), [found["day"] for found in views]), (2, [case.day, ""]))
        wanted = [f"{time} {signed(case.offset(moment))}"
                  for time, moment in zip(times, moments, strict=True)]
        for found in views:
            self.assertEqual(found["first"]["asks"], [wanted, []])
            self.assertEqual(found["second"]["asks"], [wanted, []])
            self.assertEqual(found["second"]["marks"], [])
            for moment, seen in zip(moments, found["chosen"], strict=True):
                self.assertEqual(seen["words"]["from"], str(moment))
                self.assertEqual((seen["asks"], seen["fields"], seen["place"]),
                                 ([[], []], ["02:30", "04:30"], "from"))
            early, then = found["early"]
            self.assertEqual((early["asks"], early["fields"], early["marks"]),
                             ([[], []], ["02:30", ""], []))
            self.assertEqual((then["asks"], then["words"]["from"]), ([[], []], str(moments[1])))

    def test_a_typed_time_that_the_day_has_not_is_said(self):
        case, _, moments = self.cases()[1]
        *views, _ = self.seen["cases"][1]
        self.assertEqual(moments, ())
        for found in views:
            for name in ("first", "second"):
                self.assertEqual(found[name]["says"][0],
                                 "There is no 02:30 on this day: the clocks were put forward.")
                self.assertEqual(found[name]["marks"], [])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Trimmed(Stretched):
    # A button by its name or a key, the stretch that it makes, and the buttons that can do nothing
    # then. The first is of three minutes, and the second of nearly all of the range.
    SHORT = (("]", "8:11", "8:13", []),
             ("begin-on", "8:12", "8:13", ["begin-on", "end-back"]),
             ("]", "8:12", "8:13", ["begin-on", "end-back"]),
             ("begin-on", "8:12", "8:13", ["begin-on", "end-back"]),
             ("begin-back", "8:11", "8:13", []), ("[", "8:10", "8:13", []),
             ("{", "8:10", "8:12", []), ("end-back", "8:10", "8:11", ["begin-on", "end-back"]),
             ("{", "8:10", "8:11", ["begin-on", "end-back"]), ("}", "8:10", "8:12", []),
             ("end-on", "8:10", "8:13", []), ("end-on", "8:10", "8:14", []))
    LONG = (("[", "0:00", "12:59", ["begin-back"]), ("[", "0:00", "12:59", ["begin-back"]),
            ("}", "0:00", "13:00", ["begin-back", "end-on"]),
            ("end-on", "0:00", "13:00", ["begin-back", "end-on"]),
            ("]", "0:01", "13:00", ["end-on"]))
    # How far the end and then the beginning of a stretch of the evening is moved on, and whose
    # recordings it holds then.
    PAIRINGS = ((5, 0, ["before"]), (6, 0, ["before", "studio"]), (6, 4, ["before", "studio"]),
                (6, 5, ["studio"]))

    STEPS = """
    await begun();
    await sleep(500);
    async function trimmed(names) {
      const found = [];
      for (const name of names) {
        const taken = byId(name) ? byId(name).click() : key(name);
        await sleep(20);
        found.push(Object.assign(stretch(), { taken: taken }));
      }
      return found;
    }
    /* On a bar as narrow as this a drag of three minutes is a click. */
    await opened("job=acme&view=timeline&from=" + at("8:10") + "&to=" + at("8:13") +
      "&clients=" + WHO.laptop);
    seen.short = await trimmed(/*SHORT*/);
    await drag(LAPTOP, "0:01", "12:59");
    seen.long = await trimmed(/*LONG*/);
    seen.pairings = [];
    for (const [end, begin] of /*PAIRINGS*/) {
      await drag(STUDIO, "11:50", "11:55");
      await trimmed(Array(end).fill("}").concat(Array(begin).fill("]")));
      seen.pairings.push(stretch().words.clients);
    }
    seen.unrecorded = (await drag(STUDIO, "9:00", "9:30")).words.clients;

    /* The keys of a stretch in a field, together with Ctrl, and where none is chosen. */
    seen.keys = [];
    for (const [place, held] of [["day", {}], ["close", { ctrlKey: true }], ["close", {}]]) {
      byId(place).focus();
      seen.keys.push(["[", "]", "{", "}", "Escape"].map(function (sign) {
        return key(sign, held);
      }));
    }
    seen.keys.push(["[", "]", "{", "}", "Escape"].map(function (sign) { return key(sign); }));
    """

    @classmethod
    def given(cls):
        return {"SHORT": [name for name, *_ in cls.SHORT], "LONG": [name for name, *_ in cls.LONG],
                "PAIRINGS": [[end, begin] for end, begin, _ in cls.PAIRINGS]}

    def test_a_stretch_is_trimmed_by_a_minute_and_never_below_one(self):
        """By the four buttons and by the four keys. It grows up to the range that is shown, and a
        button that can do nothing says so."""
        for steps, found in ((self.SHORT, self.seen["short"]), (self.LONG, self.seen["long"])):
            for (name, first, last, stops), seen in zip(steps, found, strict=True):
                with self.subTest(trimmed=name, to=(first, last)):
                    self.assertEqual((seen["words"]["from"], seen["words"]["to"]),
                                     (str(at(first)), str(at(last))))
                    self.assertEqual(seen["marks"], [[0, at(first) - DAY, at(last) - at(first), [
                        at(first) - DAY, at(last) - DAY]]])
                    self.assertTrue(seen["line"].startswith(f"laptop, {seen['times']}, "))
                    self.assertEqual(seen["stops"], stops)
                    if len(name) == 1:
                        self.assertTrue(seen["taken"])
        self.assertTrue(self.seen["short"][2]["line"].endswith(", 1 minute"))
        self.assertTrue(self.seen["long"][2]["line"].endswith(", 13 hours"))

    def test_a_stretch_names_the_pairings_that_recorded_in_it_wherever_it_ends(self):
        """And the one by which the bar goes where none did."""
        for (end, begin, keys), clients in zip(self.PAIRINGS, self.seen["pairings"], strict=True):
            with self.subTest(end=end, begin=begin):
                self.assertEqual(clients, ",".join(self.who[key] for key in keys))
        self.assertEqual(self.seen["unrecorded"], self.who["studio"])

    def test_no_key_of_a_stretch_works_in_a_field_with_ctrl_or_without_a_stretch(self):
        field, held, *works = self.seen["keys"]
        self.assertEqual((field, held), ([False] * 5, [False] * 5))
        self.assertEqual(works, [[True] * 5, [False] * 5])


SIX = """
    /* The requests for the six pictures: the moment and the pairings of each, how many others were
       on their way when it was made, and whether it was given up. Each takes as long as `takes`
       says, and to read its content as long as `reads` does. The one whose number `breaks` has
       breaks off while it is read. */
    let six = [];
    let takes = 300;
    let reads = 0;
    let breaks = 0;
    let running = 0;
    const others = window.fetch;
    window.fetch = async function (address, more) {
      const url = new URL(address, location.href);
      if (url.pathname.split("/").pop() !== "frame" || url.searchParams.get("width") !== "320") {
        return others.call(window, address, more);
      }
      const one = { at: Number(url.searchParams.get("at")),
                    clients: url.searchParams.getAll("client"), beside: running, over: false };
      const number = six.push(one);
      running += 1;
      more.signal.addEventListener("abort", function () { one.over = true; });
      try {
        await sleep(takes);
        const answer = await others.call(window, address, more);
        const read = answer.blob;
        answer.blob = async function () {
          await sleep(reads);
          if (number === breaks) {
            throw new TypeError("the answer broke off");
          }
          return read.call(answer);
        };
        return answer;
      } finally {
        running -= 1;
      }
    };
    /* How many files the page has made of answers and has not given back. */
    let files = 0;
    const [made, back] = [URL.createObjectURL, URL.revokeObjectURL];
    URL.createObjectURL = function (blob) {
      files += 1;
      return made.call(URL, blob);
    };
    URL.revokeObjectURL = function (address) {
      files -= 1;
      back.call(URL, address);
    };
    /* What stands in the place of each picture: its time, and the picture's own width or the words
       in its place. */
    function pictures() {
      return Array.from(document.querySelectorAll("#pictures button")).map(function (one) {
        const place = one.querySelector(".place");
        const image = place.querySelector("img");
        return [one.querySelector(".when").textContent,
                place.children.length > 1 ? "more than one" : image ? image.naturalWidth
                : place.textContent];
      });
    }
    /* Wait until each place has its picture, or why there is none. That takes the browser a while,
       and the time of the page can run on meanwhile. */
    async function filled() {
      for (let waits = 0; pictures().some(function (one) { return !one[1]; }); waits += 1) {
        if (waits > 2000) {
          throw new Error("the six pictures do not come: " + JSON.stringify(pictures()));
        }
        await sleep(50);
      }
    }
"""


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Pictures(Stretched):
    """The six pictures. An answer takes 0.3 seconds. The stretch that is dragged is of half an
    hour, so each part has five minutes."""

    BUDGET = 400_000

    STEPS = SIX + """
    function high() {
      return byId("stretch").getBoundingClientRect().height;
    }
    await begun();
    await sleep(500);
    /* 0.4 seconds are over when `drag` is. */
    await drag(LAPTOP, "8:20", "8:50");
    seen.early = [six.length, pictures()];
    seen.high = [high()];
    await sleep(200);
    seen.two = six.length;
    await filled();
    seen.first = [six.splice(0), pictures()];
    seen.high.push(high());
    seen.places = Array.from(document.querySelectorAll("#pictures .place")).map(function (one) {
      const box = one.getBoundingClientRect();
      return [box.width, box.height];
    });
    seen.times = seen.first[0].map(function (one) { return writes(one.at, ZONE).time; });

    /* Trimmed by five keys within the half second, with the keyboard's place on a picture. */
    document.querySelectorAll("#pictures button")[1].focus();
    for (let number = 0; number < 5; number += 1) {
      key("]");
      await sleep(100);
    }
    seen.trimmed = [six.length, pictures()];
    await filled();
    seen.rested = [six.splice(0), pictures()];
    seen.focus = document.activeElement === document.querySelectorAll("#pictures button")[1];

    /* Another stretch while two are on their way, and none. */
    key("[");
    await sleep(600);
    key("[");
    seen.over = six.splice(0);
    await filled();
    seen.other = six.splice(0);
    seen.clean = pictures().map(function (one) { return one[1]; });
    key("[");
    await sleep(600);
    key("Escape");
    await sleep(2500);
    seen.none = six.splice(0);

    /* Another stretch while the content of two is read. */
    reads = 300;
    await drag(LAPTOP, "8:20", "8:50");
    await sleep(500);
    key("[");
    seen.reads = [six.splice(0)];
    await filled();
    seen.reads.push(pictures().map(function (one) { return one[1]; }));
    reads = 0;

    /* The bars are drawn anew, and a picture is clicked. */
    await drag(LAPTOP, "8:20", "8:50");
    await filled();
    six = [];
    const one = bar(LAPTOP);
    await record("12:50", "12:55");
    await minute();
    seen.anew = [bar(LAPTOP) !== one, six.length, pictures()];
    asked.length = 0;
    await after(function () { document.querySelectorAll("#pictures button")[3].click(); });
    seen.clicked = [stretch(), questions(), !byId("picture").hidden];

    /* Two pairings of a computer. */
    six = [];
    await drag(STUDIO, "11:40", "12:10");
    await filled();
    seen.pairings = six.splice(0);
    /* The browser says that the last one has loaded a moment after it is there. */
    await sleep(100);
    seen.files = files;
    /* One whose sixths do not begin with a second. */
    await opened("job=acme&view=timeline&from=" + at("8:10:20") + "&to=" + at("8:30:21") +
      "&clients=" + WHO.laptop);
    await filled();
    seen.odd = six;
    """

    def middles(self, first, last):
        return [at(first) + (at(last) - at(first)) * (2 * number + 1) // 12 for number in range(6)]

    def test_the_six_pictures_are_of_the_middles_and_two_are_asked_for_at_a_time(self):
        """Once the stretch has rested for half a second. The times stand there at once."""
        many, early = self.seen["early"]
        asked, shown = self.seen["first"]
        self.assertEqual((many, self.seen["two"]), (0, 2))
        self.assertEqual([one["at"] for one in asked], self.middles("8:20", "8:50"))
        self.assertEqual([one["beside"] for one in asked[:2]], [0, 1])
        self.assertEqual(max(one["beside"] for one in asked), 1)
        self.assertEqual([one["at"] for one in self.seen["odd"]],
                         self.middles("8:10:20", "8:30:21"))
        self.assertEqual(early, [[time, ""] for time in self.seen["times"]])
        self.assertEqual(shown, [[time, 16] for time in self.seen["times"]])

    def test_nothing_moves_when_a_picture_comes(self):
        """Its place has the shape of a screen before."""
        self.assertEqual(*self.seen["high"])
        for wide, high in self.seen["places"]:
            self.assertGreater(wide, 100)
            self.assertAlmostEqual(high, wide * 9 / 16, delta=1)

    def test_a_stretch_that_is_trimmed_asks_once_it_rests(self):
        """The keyboard's place stays on a picture."""
        many, trimmed = self.seen["trimmed"]
        asked, shown = self.seen["rested"]
        self.assertEqual((many, [words for _, words in trimmed]), (0, [""] * 6))
        self.assertEqual([one["at"] for one in asked], self.middles("8:25", "8:50"))
        self.assertEqual([time for time, _ in shown], [time for time, _ in trimmed])
        self.assertTrue(self.seen["focus"])

    def test_a_newer_stretch_gives_up_the_pictures_that_are_on_their_way(self):
        self.assertEqual([one["over"] for one in self.seen["over"]], [True, True])
        self.assertEqual([one["at"] for one in self.seen["other"]], self.middles("8:23", "8:50"))
        self.assertEqual(self.seen["clean"], [16] * 6)
        self.assertEqual([one["over"] for one in self.seen["none"]], [True, True])
        given_up, shown = self.seen["reads"]
        self.assertEqual(([one["over"] for one in given_up], shown), ([True, True], [16] * 6))

    def test_the_pictures_stay_when_the_bars_are_drawn_anew(self):
        """And are not asked for again."""
        drawn, many, shown = self.seen["anew"]
        self.assertEqual((drawn, many, shown), (True, 0, self.seen["first"][1]))

    def test_a_click_on_a_picture_chooses_its_moment_and_keeps_the_stretch(self):
        """The screen below shows it large."""
        moment = self.middles("8:20", "8:50")[3]
        seen, asked, shown = self.seen["clicked"]
        self.shows(seen, 0, "laptop", at("8:20"), at("8:50"), "30 minutes", "laptop")
        self.assertEqual((seen["words"]["at"], shown), (str(moment), True))
        ((kind, query),) = asked
        self.assertEqual((kind, query["at"]), ("frame", str(moment)))
        self.assertGreater(int(query["width"]), 320)

    def test_the_page_gives_back_what_it_has_shown(self):
        """But for the picture in the large frame, which can be needed again."""
        self.assertEqual(self.seen["files"], 1)

    def test_each_picture_is_asked_of_every_pairing_of_the_stretch(self):
        self.assertEqual([one["clients"] for one in self.seen["pairings"]],
                         [[self.who["before"], self.who["studio"]]] * 6)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NoPictures(Stretched):
    """What stands in the place of a picture. It is 0:30 of the job."""

    # The bar, from when to when the stretch goes, and the six words.
    WORDS = {"it recorded lately": (1, "12:00", "12:30", [16] * 4 + ["not here yet"] * 2),
             "it did not": (0, "12:00", "12:30", ["no recording"] * 4 + ["not here yet"] * 2),
             "before": (1, "10:42", "11:18", ["no recording"] * 3 + ["no longer kept"] * 2 + [
                 "The server found no ffmpeg, which it needs to show a picture and to play a "
                 "recording."])}

    STEPS = SIX + """
    takes = 0;
    await begun();
    await sleep(500);
    await after(function () { click(bar(LAPTOP), place(bar(LAPTOP), at("8:40"))); });
    seen.words = {};
    seen.whole = {};
    seen.fits = {};
    for (const [name, [number, from, to]] of Object.entries(/*WORDS*/)) {
      await drag(number, from, to);
      await filled();
      seen.words[name] = pictures().map(function (one) { return one[1]; });
      seen.whole[name] = Array.from(document.querySelectorAll("#pictures .place")).map(
        function (one) { return one.scrollHeight <= one.clientHeight; });
      const high = byId("picture").height;
      window.dispatchEvent(new Event("resize"));
      seen.fits[name] = [high, byId("picture").height];
    }
    six = [];
    breaks = 3;
    await drag(LAPTOP, "8:20", "8:50");
    await filled();
    seen.broken = pictures().map(function (one) { return one[1]; });
    """

    @classmethod
    def given(cls):
        return {"WORDS": {name: given[:3] for name, given in cls.WORDS.items()}}

    @classmethod
    def records(cls):
        super().records()
        for begins in range(at("11:00"), at("11:15"), ring.PERIOD):
            name = ring.segment_name("v", begins)
            cls.store.mark_pruned(cls.store.segment(cls.who["before"], name))

    @classmethod
    def cut(cls, path, offset, width, ffmpeg):
        """The server finds no ffmpeg for what begins at 11:15."""
        if ring.segment_name("v", at("11:15")) in str(path):
            raise timeline.TimelineError("no_ffmpeg", "ffmpeg was not found")
        return Driven.cut(path, offset, width, ffmpeg)

    def test_a_picture_that_is_not_there_says_why(self):
        """In a few words where the server has one of two, and else with the sentence that the page
        has for it. What was recorded in the last ten minutes can still be on its way."""
        for name, (*_, words) in self.WORDS.items():
            with self.subTest(stretch=name):
                self.assertEqual(self.seen["words"][name], words)

    def test_a_picture_whose_answer_breaks_off_keeps_none_from_coming(self):
        said = self.seen["broken"].pop(2)
        self.assertTrue(said.startswith("The JobOS server does not answer."), said)
        self.assertEqual(self.seen["broken"], [16] * 5)

    def test_a_sentence_stands_whole_in_the_place_of_a_picture(self):
        """The large picture gives way to it at once."""
        for name, whole in self.seen["whole"].items():
            with self.subTest(stretch=name):
                self.assertEqual(whole, [True] * 6)
                self.assertEqual(*self.seen["fits"][name])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NoPicturesOnANarrowScreen(NoPictures, Sized):
    WINDOW = (500, 900)


PLAYER = """
    /* A player that goes by the clock of the page as a browser's does by its own, and shows
       nothing. It says where it stands four times a second, and at once when its file is over. A
       place that it is sent to it reaches some moments later, and it has read the beginning of a
       file once `film.reads` is over, if there is such a promise. The text of a file says when that
       begins and how many seconds it has, and none where the file is no recording. `reels` has
       each file that it was given: its start, from where to where it was played, how fast, and
       the line under the player when it began and the one that stood there to the end of it. */
    const player = byId("player");
    const film = { file: "", long: NaN, at: 0, since: null, plays: false, seeking: false, seeks: 0,
                   rate: 1, first: 1, timers: [], ran: 0, reads: null };
    const reels = [];
    const blobs = new Map();
    const given = URL.createObjectURL;
    URL.createObjectURL = function (blob) {
      const address = given.call(URL, blob);
      blobs.set(address, blob);
      return address;
    };
    function where() {
      return film.since === null ? film.at
        : Math.min(film.long, film.at + (performance.now() - film.since) / 1000 * film.rate);
    }
    /* How many seconds of its files the player has shown so far. The time of these pages runs on
       while the browser reads a file, and by how much is chance. So the steps wait by this. */
    function ran() {
      return film.ran + where() - film.at;
    }
    function tell(kind) {
      if (film.long && !film.seeking) {
        const reel = reels[reels.length - 1];
        reel[2] = Math.max(reel[2], where());
        reel[5] = film.plays ? byId("trouble").textContent : reel[5];
      }
      player.dispatchEvent(new Event(kind));
    }
    function ends() {
      film.ran += film.long - film.at;
      film.at = film.long;
      film.since = null;
      film.plays = false;
      runs();
      tell("timeupdate");
      tell("ended");
    }
    /* Run on from here, or stand here. */
    function runs() {
      film.timers.forEach(clearTimeout);
      film.timers = [];
      film.ran = ran();
      film.at = where();
      film.since = null;
      if (film.plays && !film.seeking && film.at < film.long) {
        film.since = performance.now();
        film.timers = [setInterval(function () { tell("timeupdate"); }, 250),
                       setTimeout(ends, 1000 * (film.long - film.at) / film.rate)];
      }
    }
    player.play = function () {
      const reel = reels[reels.length - 1];
      reel[1] = reel[1] === null ? where() : reel[1];
      film.plays = true;
      runs();
      return Promise.resolve();
    };
    player.pause = function () {
      if (film.plays) {
        film.plays = false;
        runs();
        setTimeout(function () { tell("timeupdate"); });
      }
    };
    player.load = function () {
      Object.assign(film, { file: "", plays: false, seeking: false, rate: film.first });
      film.seeks += 1;
      runs();
      film.at = 0;
      film.long = NaN;
    };
    function property(name, get, set) {
      Object.defineProperty(player, name, { get: get, set: set });
    }
    property("src", function () { return film.file; }, function (address) {
      player.load();
      film.file = address;
      blobs.get(address).text().then(async function (text) {
        await film.reads;
        if (film.file === address) {
          const [start, seconds] = JSON.parse(text);
          film.long = seconds;
          if (seconds) {
            const line = byId("trouble").textContent;
            reels.push([start, null, 0, film.rate, line, line]);
          }
          tell(seconds ? "loadedmetadata" : "error");
        }
      });
    });
    property("currentTime", where, function (seconds) {
      if (!film.long) {
        return;     /* The page sends it to a place again once the file has been read. */
      }
      const number = film.seeks += 1;
      runs();
      film.seeking = true;
      runs();
      film.at = Math.max(0, Math.min(film.long, seconds));
      setTimeout(function () { tell("seeking"); });
      setTimeout(function () {
        if (number === film.seeks) {
          film.seeking = false;
          runs();
          tell("timeupdate");
          tell("seeked");
        }
      }, 20);
    });
    property("duration", function () { return film.long; });
    property("paused", function () { return !film.plays; });
    property("seeking", function () { return film.seeking; });
    property("videoWidth", function () { return 1920; });
    property("videoHeight", function () { return 1080; });
    [["playbackRate", "rate"], ["defaultPlaybackRate", "first"]].forEach(function (one) {
      property(one[0], function () { return film[one[1]]; }, function (rate) {
        if (film[one[1]] !== rate) {
          runs();
          film[one[1]] = rate;
          runs();
          setTimeout(function () { tell("ratechange"); });
        }
      });
    });

    /* What stands there while a stretch is watched, and after it. `stands` is the moment at which
       the player has stopped. */
    function watching() {
      const reel = reels[reels.length - 1];
      return Object.assign(stretch(), {
        button: byId("watch").textContent, says: byId("trouble").textContent,
        player: !player.hidden, picture: !byId("picture").hidden,
        stands: player.hidden || !player.paused ? null : reel[0] + player.currentTime
      });
    }
    /* Open the stretch of one computer from one time of the 14th to another, by an address. */
    async function open(day, keys, from, to) {
      await opened("job=acme&view=timeline" + (day ? "&day=" + day : "") + "&from=" + at(from) +
        "&to=" + at(to) + "&clients=" + [].concat(keys).map(function (one) {
          return WHO[one];
        }).join());
      asked.length = 0;
      reels.length = 0;
    }
    function watch() {
      byId("watch").click();
    }
    /* Wait until the watching has ended. */
    async function over() {
      for (let waits = 0; byId("watch").textContent !== "Watch"; waits += 1) {
        if (waits > 9000) {
          throw new Error("the watching has no end: " + JSON.stringify(watching()));
        }
        await sleep(1000);
      }
      await sleep(100);
    }
    /* What the page asked for since the last call: the files by their pairing and moment, how often
       it asked what there is to play, and for how many large pictures. */
    function asks() {
      const all = asked.splice(0);
      function of(name) {
        return all.filter(function (one) { return one[0] === name && one[1].width !== "320"; });
      }
      return {
        asked: of("play").map(function (one) { return [one[1].client, Number(one[1].at)]; }),
        lists: of("pieces").length, frames: of("frame").length
      };
    }
    /* Watch a stretch from its beginning, and say what was played and what was asked for. */
    async function watched(...where) {
      await open(...where);
      watch();
      await over();
      return Object.assign(watching(), asks(), { played: reels.slice() });
    }
    /* Do something, and say what stands there then and what was asked for: after some seconds, once
       the player has shown so many seconds more, or once a picture has come. */
    async function goes(act, seconds) {
      asked.length = 0;
      act();
      await sleep(seconds * 1000);
      return Object.assign(watching(), asks());
    }
    async function plays(act, seconds) {
      const until = ran() + seconds;
      asked.length = 0;
      act();
      for (let waits = 0; ran() < until; waits += 1) {
        if (waits > 20 * (seconds + 600)) {
          throw new Error("the player does not go on: " + JSON.stringify(watching()));
        }
        await sleep(50);
      }
      return Object.assign(watching(), asks());
    }
    async function pictured(act) {
      await after(act);
      return Object.assign(watching(), asks());
    }
"""


class Watched(Stretched):
    """A server that gives the file which it finds for a moment, as a text that the player of the
    steps reads. A file is as long as its records say, but for those of `FILES`, by the pairing and
    the moment at which each begins: a number of seconds, None for one that is no recording, or the
    word with which the server refuses it."""

    BUDGET = 1_500_000
    FILES = {}

    @classmethod
    def filed(cls, key, first, after, track="v"):
        """One file of a pairing, which ended at `after`, or nobody knows when (None). A file of
        sound is noted as measured, and silent."""
        begin, ended = at(first), after and at(after)
        name = ring.segment_name(track, begin)
        cls.store.record_segment(cls.who[key], "acme", name, track, begin, 1000, "0" * 64,
                                 ended=ended)
        if track == ring.AUDIO:
            cls.store.note_sound(cls.who[key], "acme", name, begin, "0" * 64,
                                 {"far": 0, "near": 0, "seconds": ended - begin})

    @classmethod
    def played(cls, handler, job, query):
        """In place of `page.played`, by the rule of `play.recording`."""
        moment = int(query["at"][0])
        own = {(cls.who[key], at(begins)): said for (key, begins), said in cls.FILES.items()}
        for segment in timeline.holding(cls.store, job, moment, query["client"]):
            start = segment["start"]
            file = (segment["client"], start)
            seconds = own[file] if file in own else segment["ended"] - start
            if isinstance(seconds, str):
                raise timeline.TimelineError(seconds, "it was refused")
            if seconds is None or moment - start < seconds:
                return page.Answer("video/mp4", json.dumps([start, seconds]).encode(), headers={
                    "X-JobOS-Start": str(start), "X-JobOS-End": f"{start + (seconds or 0):.3f}",
                    "X-JobOS-At": f"{max(0, moment - start):.3f}"})
        raise timeline.TimelineError("no_picture", "the recording had stopped by that moment")

    @classmethod
    def load(cls):
        with mock.patch.object(page, "played", cls.played):
            super().load()

    def came(self, seen, moment):
        """That the player has come to a moment, and the page with it."""
        self.assertAlmostEqual(int(seen["words"]["at"]), moment, delta=1)

    def watches(self, seen, *files, step=0.25):
        """That these files of these pairings were asked for, each once, and played from one moment
        to another. A browser says where its player stands four times a second, so the last of them
        can go on for a quarter of a second behind the end of the stretch."""
        self.assertEqual(seen["asked"], [[self.who[key], at(first)] for key, first, _ in files])
        self.assertEqual([start + first for start, first, *_ in seen["played"]],
                         [at(first) for _, first, _ in files])
        for (start, _, last, *_), (_, _, ends) in zip(seen["played"], files, strict=True):
            self.assertTrue(at(ends) - 0.01 <= start + last <= at(ends) + step + 0.01,
                            (ends, start + last - at(ends)))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Watching(Watched):
    """Stretches that are watched from their first to their last moment. No moment is chosen at
    first."""

    START = "job=acme&view=timeline" + NONE_CHOSEN
    BUDGET = 4_000_000
    ENDS = "The stretch ends here."
    FILES = {("laptop", "2:00:30"): 0.2, ("laptop", "4:00"): 10, ("laptop", "4:10"): 10,
             ("laptop", "5:00"): "timeout", ("laptop", "5:05"): None, ("laptop", "5:10"): 10,
             ("laptop", "5:15"): "not_kept", ("laptop", "5:20"): "no_picture",
             ("laptop", "5:25"): 10, ("laptop", "6:30"): "timeout", ("laptop", "6:35"): 10,
             **{("before", begins): 10 for begins in ("10:00", "10:05", "10:20", "10:25", "10:40")}}
    TIMES = ("2:00:00", "2:00:20", "2:00", "2:02", "3:00:08", "3:00:30", "3:00", "3:01", "4:05",
             "4:10", "5:00", "5:05", "5:10", "5:15", "5:20", "5:25", "1:00", "1:10", "10:10",
             "10:20", "10:30", "10:40", "6:30", "6:35")

    STEPS = PLAYER + """
    await begun();
    await sleep(500);
    seen.writes = {};
    /*TIMES*/.forEach(function (time) { seen.writes[time] = writes(at(time), ZONE); });
    seen.play = [byId("play").disabled];
    for (const [name, ends] of Object.entries({
      whole: ["laptop", "8:25", "8:31"], edges: ["laptop", "2:00", "2:02"],
      together: [["before", "studio"], "3:00", "3:01"], sound: ["laptop", "4:00", "4:15"],
      refused: ["laptop", "5:00", "5:30"], nothing: ["laptop", "1:00", "1:10"],
      gone: ["before", "10:00", "10:45"], unknown: ["laptop", "6:30", "6:40"],
      overlap: ["laptop", "7:00", "7:00:20"],
      pairings: [["before", "studio"], "7:30", "7:30:10"],
      over: [["before", "studio"], "2:59:55", "3:00:04"]
    })) {
      seen[name] = await watched(null, ...ends);
    }
    seen.play.push(byId("play").disabled);

    /* Over midnight of the job, on the day before it. */
    await open("2026-03-13", ["before", "studio"], "11:50", "12:05");
    seen.before = await plays(watch, 4 * 60);
    seen.behind = await plays(function () { }, 3 * 60);
    seen.date = new Intl.DateTimeFormat(undefined, { weekday: "short", month: "short",
      day: "numeric", timeZone: "UTC" }).format(Date.parse("2026-03-14"));
    await over();
    seen.midnight = Object.assign(watching(), { played: reels.slice(),
      asked: seen.before.asked.concat(seen.behind.asked, asks().asked) });

    /* The person sets the speed in the browser's player. */
    await open(null, "laptop", "8:24", "8:31");
    seen.fast = await plays(watch, 1);
    player.playbackRate = 2;
    await over();
    Object.assign(seen.fast, watching(), { played: reels.slice(),
      asked: seen.fast.asked.concat(asks().asked) });
    player.playbackRate = 1;
    await sleep(100);

    /* The person goes behind the end by the browser's player, plays on from there, and goes back.
       */
    await open(null, "laptop", "8:26", "8:29");
    await plays(watch, 10);
    player.currentTime = 299;
    await sleep(1000);
    seen.sought = watching();
    player.play();
    await sleep(1000);
    seen.pressed = watching();
    const seeks = film.seeks;
    player.currentTime = 280;
    await sleep(1000);
    seen.paused = Object.assign(watching(), { seeks: film.seeks - seeks });
    seen.back = await plays(function () {
      player.currentTime = 200;
      player.play();
    }, 5);
    """

    @classmethod
    def given(cls):
        return {"TIMES": cls.TIMES}

    @classmethod
    def records(cls):
        super().records()
        for first, after in (("2:00:20", "2:00:30"), ("2:00:30", "2:00:30"),
                             ("2:00:31", "2:00:50"), ("4:00", "4:05"), ("4:10", "4:15")):
            cls.filed("laptop", first, after)
        cls.filed("laptop", "4:05", "4:10", ring.AUDIO)
        cls.recorded("laptop", "5:00", "5:30")
        cls.filed("laptop", "6:30", None)
        cls.filed("laptop", "6:35", "6:40")
        for key, first, after in (("laptop", "6:55", "7:00"), ("laptop", "6:59:50", "7:00:05"),
                                  ("laptop", "7:00", "7:00:20"), ("studio", "7:25", "7:30"),
                                  ("before", "7:30", "7:30:05"), ("studio", "7:30", "7:30:10")):
            cls.filed(key, first, after)
        cls.filed("before", "3:00:00", "3:00:05")
        cls.filed("studio", "3:00:00", "3:00:08")
        cls.filed("studio", "3:00:30", "3:00:40")
        cls.recorded("before", "10:00", "10:30")
        cls.recorded("before", "10:40", "10:45")
        for begins in (at("10:10"), at("10:15")):
            cls.store.mark_pruned(cls.store.segment(cls.who["before"],
                                                    ring.segment_name("v", begins)))
        lost = {cls.who["before"]: [at("10:30"), at("10:40")]}
        cls.instead(cls.store, "deletions",
                    lambda job=None: [{"removed": lost, "asked_at": at("12:00")}])

    def of(self, first, last):
        """What the page says of a time, as the browser writes it: to the second where the first of
        the two is written so here."""
        form = "time" if first.count(":") > 1 else "minute"
        return " to ".join(self.seen["writes"][time][form] for time in (first, last))

    def says(self, name, *lines, last=""):
        """That the watching has ended, and what stood under the player: for each file that was
        played a line, from its beginning to its end, and the last one before the sentence that
        says that the stretch has ended."""
        seen = self.seen[name]
        self.assertEqual([one[4:] for one in seen["played"]], [[line, line] for line in lines])
        self.assertEqual(seen["says"], (last + " " + self.ENDS).strip())
        self.assertEqual((seen["button"], seen["panel"], len(seen["marks"])), ("Watch", True, 1))

    def test_watching_stops_at_the_end_to_within_the_step_and_stands_on_its_picture(self):
        """The file before the stretch had ended by its first moment, and what the server gives for
        it is the first one. No file is asked for twice, and no list."""
        seen = self.seen["whole"]
        self.watches(seen, ("laptop", "8:25", "8:30"), ("laptop", "8:30", "8:31"))
        self.assertEqual((seen["stands"], seen["picture"]), (at("8:31"), False))
        self.assertEqual((seen["lists"], seen["frames"]), (1, 0))
        self.says("whole", "", "")
        self.shows(seen, 0, "laptop", at("8:25"), at("8:31"), "6 minutes", "laptop")

    def test_a_gap_at_each_end_of_the_stretch_is_said_and_passed_over(self):
        """The first of them while the page goes on, and the last one with the end."""
        self.says("edges", f"There is no recording from {self.of('2:00:00', '2:00:20')}.", "", "",
                  last=f"There is no recording from {self.of('2:00', '2:02')}.")
        self.says("nothing", last=f"There is no recording from {self.of('1:00', '1:10')}.")
        self.assertEqual((self.seen["nothing"]["asked"], self.seen["nothing"]["player"]),
                         ([], False))

    def test_a_file_that_is_shorter_than_the_step_leads_on_to_the_next(self):
        self.watches(self.seen["edges"], ("laptop", "2:00:20", "2:00:30"),
                     ("laptop", "2:00:30", "2:00:30"), ("laptop", "2:00:31", "2:00:50"))

    def test_two_files_that_begin_in_the_same_second_are_each_played_once(self):
        self.watches(self.seen["together"], ("before", "3:00:00", "3:00:05"),
                     ("studio", "3:00:00", "3:00:08"), ("studio", "3:00:30", "3:00:40"))
        self.says("together", "", "",
                  f"There is no recording from {self.of('3:00:08', '3:00:30')}.",
                  last=f"There is no recording from {self.of('3:00', '3:01')}.")

    def test_what_the_server_gives_in_the_place_of_a_file_is_played_in_its_own_turn(self):
        """A file had ended by the first moment, and the server gives another one for it. The page
        takes that where it is the next one of the list. The others have their own turn, also one
        of another pairing that begins in the same second."""
        for name, asked, *files in (
                ("overlap", ("laptop",) * 2, ("laptop", "7:00", "7:00:20")),
                ("pairings", ("studio", "before", "studio"), ("before", "7:30", "7:30:05"),
                 ("studio", "7:30", "7:30:10"))):
            seen = self.seen[name]
            with self.subTest(stretch=name):
                self.assertEqual([client for client, _ in seen["asked"]],
                                 [self.who[key] for key in asked])
                self.assertEqual({moment for _, moment in seen["asked"]}, {at(files[0][1])})
                self.assertEqual([start for start, *_ in seen["played"]],
                                 [at(first) for _, first, _ in files])
                self.assertEqual(seen["stands"], at(files[-1][2]))

    def test_no_file_is_asked_for_once_the_end_is_reached(self):
        """Not even one that began before it."""
        self.watches(self.seen["over"], ("before", "3:00", "3:00:04"))
        self.assertEqual(self.seen["over"]["stands"], at("3:00:04"))

    def test_a_stretch_over_midnight_is_watched_to_its_end(self):
        """On the day before it. The mark moves to the edge of the bar and stays there, and the time
        in words goes on with its date."""
        seen, before, behind = (self.seen[name] for name in ("midnight", "before", "behind"))
        self.watches(seen, ("before", "11:50", "11:55"), ("studio", "12:00", "12:05"))
        self.assertEqual(seen["stands"], at("12:05"))
        self.came(before, at("11:54"))
        self.came(behind, at("12:02"))
        self.assertEqual([max(place or 0 for place in one["now"]) for one in (before, behind)],
                         [int(before["words"]["at"]) - (at("12:00") - 24 * HOUR), 24 * HOUR])
        date = self.seen["date"]
        self.assertNotIn(date, before["moment"])
        self.assertTrue(behind["moment"].startswith(f"studio, {date}, "), behind["moment"])

    def test_time_with_sound_and_no_picture_is_said_and_passed_over(self):
        self.watches(self.seen["sound"], ("laptop", "4:00", "4:00:10"),
                     ("laptop", "4:10", "4:10:10"))
        self.says("sound", "", f"From {self.of('4:05', '4:10')} there is sound and no picture, "
                               "which is not played here.")

    def test_what_was_deleted_is_said_with_who_had_it_deleted(self):
        """The server for its age, or a person."""
        self.watches(self.seen["gone"], *(("before", begins, begins + ":10") for begins in (
            "10:00", "10:05", "10:20", "10:25", "10:40")))
        self.says(
            "gone", "", "", f"The picture from {self.of('10:10', '10:20')} is no longer kept.", "",
            f"The recording from {self.of('10:30', '10:40')} was deleted by a person.")

    def test_a_file_that_cannot_be_played_is_passed_over_with_one_line(self):
        """Refused by the server, or not taken by the browser. The line says why."""
        seen = self.seen["refused"]
        self.assertEqual(seen["asked"], [[self.who["laptop"], begins]
                                         for begins in range(at("5:00"), at("5:30"), 300)])
        self.assertEqual([start for start, *_ in seen["played"]], [at("5:10"), at("5:25")])
        refused = [f"{self.of(first, last)} could not be played: {why}" for first, last, why in (
            ("5:00", "5:05", "The server took too long over this. Try it once more."),
            ("5:05", "5:10", "The browser cannot play this recording."),
            ("5:15", "5:20", "The server answered: it was refused."),
            ("5:20", "5:25", "Nothing was recorded at this moment."))]
        self.says("refused", " ".join(refused[:2]), " ".join(refused[2:]))

    def test_a_file_of_which_nobody_knows_when_it_ended_lasts_to_the_end_of_its_period(self):
        self.says("unknown", f"{self.of('6:30', '6:35')} could not be played: The server took too "
                             "long over this. Try it once more.")

    def test_a_seek_behind_the_end_stands_at_the_end(self):
        """While it plays and while it stands, and also where the person plays on from there. A
        person can go back from it."""
        back = self.seen["back"]
        for name in ("sought", "pressed", "paused"):
            with self.subTest(what=name):
                self.assertEqual((self.seen[name]["stands"], self.seen[name]["says"]),
                                 (at("8:29"), self.ENDS))
        self.assertEqual((back["stands"], back["player"]), (None, True))
        self.came(back, at("8:28:25"))

    def test_a_player_that_was_sent_back_to_the_end_rests_there(self):
        """The person moved it once, and the page once."""
        self.assertEqual(self.seen["paused"]["seeks"], 2)

    def test_a_person_can_play_on_from_the_moment_that_was_watched(self):
        """The button for that has a moment then, also where none was chosen before."""
        self.assertEqual(self.seen["play"], [True, False])

    def test_the_speed_is_kept_for_the_next_file(self):
        """The step is twice as long then. The first file is played from the middle on."""
        seen = self.seen["fast"]
        self.watches(seen, ("laptop", "8:24", "8:25"), ("laptop", "8:25", "8:30"),
                     ("laptop", "8:30", "8:31"), step=0.5)
        self.assertEqual([one[3] for one in seen["played"]], [1, 2, 2])
        self.assertEqual(seen["stands"], at("8:31"))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WatchingByWhoReadsOnly(Watched):
    """With the sign-in that changes nothing."""

    READ_ONLY = True

    STEPS = PLAYER + """
    await begun();
    await sleep(500);
    seen.whole = await watched(null, "laptop", "8:24:50", "8:25:10");
    """

    def test_a_stretch_is_watched_with_a_key_that_only_reads(self):
        seen = self.seen["whole"]
        self.watches(seen, ("laptop", "8:24:50", "8:25"), ("laptop", "8:25", "8:25:10"))
        self.assertEqual((seen["stands"], seen["says"]),
                         (at("8:25:10"), "The stretch ends here."))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Moves(Watched):
    """A person who moves about while a stretch is watched. It is 8:10 to 8:34, and there was a
    meeting from 8:10 to 8:30."""

    FILES = {("laptop", "6:10"): "timeout"}

    STEPS = PLAYER + """
    await begun();
    await sleep(500);
    function press(time, number) {
      return function () {
        const one = bar(number || LAPTOP);
        click(one, place(one, at(time)));
      };
    }
    async function begin() {
      await opened("job=acme&view=tasks");
      await open(null, "laptop", "8:10", "8:34");
      return plays(watch, 20);
    }
    seen.first = await begin();
    seen.bar = [await plays(press("8:13"), 10), await plays(press("8:22"), 10)];
    seen.picture = await plays(function () {
      document.querySelectorAll("#pictures button")[5].click();
    }, 10);
    seen.keys = [];
    bar(LAPTOP).focus();
    for (const [sign, held] of [["ArrowRight", {}], ["ArrowLeft", { shiftKey: true }]]) {
      seen.keys.push(await plays(function () { key(sign, held); }, 10));
    }
    /* An arrow that is held down asks for one file. */
    seen.keys.push(await plays(function () {
      key("ArrowLeft", { shiftKey: true });
      setTimeout(function () { key("ArrowRight", { shiftKey: true }); }, 100);
    }, 10));
    seen.turn = await plays(function () { document.querySelector("#turns .turn").click(); }, 10);

    /* A second click while the browser reads the file for the first one. */
    let read = null;
    film.reads = new Promise(function (resolve) { read = resolve; });
    press("8:24:50")();
    await until("the file of the first click", function () { return film.file; });
    seen.quick = await plays(function () {
      press("8:21")();
      read();
    }, 10);
    film.reads = null;

    /* At a border: the next file is on its way, or its content is, and the person goes back in the
       one before. */
    let slow = null;
    const quick = window.fetch;
    window.fetch = async function (address, more) {
      const answer = await quick.call(window, address, more);
      const read = answer.blob;
      answer.blob = async function () {
        const content = await read.call(answer);
        await slow;
        return content;
      };
      return answer;
    };
    seen.border = [];
    for (const content of [false, true]) {
      let arrives = null;
      const waits = new Promise(function (resolve) { arrives = resolve; });
      await plays(press("8:19"), 10);
      if (content) {
        slow = waits;
      } else {
        late.play = waits;
      }
      const found = [await goes(function () { player.currentTime = 298; }, 4)];
      late = {};
      slow = null;
      found.push(await plays(press("8:19"), 90));
      seen.border.push(found.concat(await plays(arrives, 10)));
    }

    /* Before the server has said what there is to play. */
    await opened("job=acme&view=tasks");
    await open(null, "laptop", "8:10", "8:34");
    let says = null;
    late.pieces = new Promise(function (resolve) { says = resolve; });
    await goes(watch, 1);
    late = {};
    seen.early = [await plays(press("8:22"), 10), await plays(press("8:13"), 10)];
    says();
    seen.early.push(await plays(function () { }, 10));

    /* From a time that is passed over to another one. */
    await open(null, "laptop", "6:00", "6:20");
    seen.gaps = [await plays(watch, 5), await plays(press("6:07"), 5)];
    /* And back over that time with a key on the bar, to the end of what was recorded before. */
    await plays(press("6:05:30"), 1);
    seen.arrow = await plays(function () { bar(LAPTOP).focus(); key("ArrowLeft"); }, 5);

    /* Back, once a file was passed over and the next one is on its way. */
    slow = new Promise(function (resolve) { says = resolve; });
    seen.passed = [await goes(function () { player.currentTime = 298; }, 4)];
    slow = null;
    await plays(press("6:07"), 1);
    says();
    seen.passed.push(await plays(function () { player.currentTime = 298; }, 7));

    /* Outside of the stretch: behind it, before it, and on another bar. */
    seen.outside = [];
    for (const act of [press("8:50"), press("8:08"), press("12:10", STUDIO),
                       press("8:20", STUDIO)]) {
      seen.outside.push([await begin(), await pictured(act)]);
    }

    /* A turn of the transcript behind the end of the stretch, in the file that is played. The
       recording had been played before from a moment of its own. */
    await opened("job=acme&view=tasks");
    await opened("job=acme&view=timeline&client=" + WHO.laptop + "&at=" + at("8:15:10") +
      "&from=" + at("8:15") + "&to=" + at("8:16") + "&clients=" + WHO.laptop);
    await plays(function () { byId("play").click(); }, 1);
    await plays(watch, 5);
    seen.behind = await plays(function () { document.querySelector("#turns .turn").click(); }, 5);
    """

    @classmethod
    def records(cls):
        super().records()
        cls.filed("laptop", "6:00:30", "6:00:50")
        cls.recorded("laptop", "6:05", "6:20")

    def goes_on(self, seen, moment, *asked, after=10):
        """That the player went on from a moment for some seconds, and what was asked for it."""
        self.assertAlmostEqual(int(seen["words"]["at"]), moment + after, delta=PIXEL)
        self.assertEqual((seen["button"], seen["player"], seen["stands"], seen["frames"],
                          seen["lists"], seen["says"]), ("Stop", True, None, 0, 0, ""))
        self.assertEqual([client for client, _ in seen["asked"]], [self.who["laptop"]] * len(asked))
        for (_, found), wanted in zip(seen["asked"], asked, strict=True):
            self.assertAlmostEqual(found, wanted, delta=PIXEL)

    def test_a_click_on_a_moment_of_the_stretch_goes_on_watching_from_there(self):
        """On the bar, on one of the six pictures and on a turn of the transcript. Where the player
        has the file already nothing is asked for."""
        self.assertEqual(self.seen["first"]["lists"], 1)
        self.goes_on(self.seen["bar"][0], at("8:13"))
        self.goes_on(self.seen["bar"][1], at("8:22"), at("8:22"))
        self.goes_on(self.seen["picture"], at("8:32"), at("8:32"))
        self.goes_on(self.seen["turn"], at("8:17"), at("8:17"))

    def test_the_arrow_keys_of_the_bar_do_the_same(self):
        """A minute forth, in the file that is played, and ten minutes back. Where they are held
        down the page asks once they rest."""
        forth, back, held = self.seen["keys"]
        self.goes_on(forth, at("8:33:10"))
        self.goes_on(back, at("8:23:20"), at("8:23:20"))
        self.goes_on(held, at("8:23:30"), at("8:23:30"))

    def test_a_click_while_the_browser_reads_the_file_counts(self):
        self.goes_on(self.seen["quick"], at("8:21"))

    def test_a_file_that_was_on_its_way_has_its_turn_again(self):
        """The person went back in the file before it while the page waited at the border."""
        for waits, again, still in self.seen["border"]:
            self.assertEqual(waits["stands"], at("8:20"))
            self.goes_on(again, at("8:19"), at("8:20"), after=90)
            self.assertAlmostEqual(int(still["words"]["at"]), int(again["words"]["at"]) + 10,
                                   delta=1)

    def test_a_file_that_was_passed_over_is_named_again_to_who_goes_back(self):
        """The file before it is in the player still, and what follows has its turn anew."""
        for seen in self.seen["passed"]:
            self.assertIn(" could not be played: The server took too long over this.", seen["says"])
        waits, again = self.seen["passed"]
        self.assertEqual(waits["stands"], at("6:10"))
        self.came(again, at("6:15:05"))
        self.assertEqual([moment for _, moment in again["asked"]], [at("6:10"), at("6:15")])

    def test_a_click_before_the_server_has_said_what_there_is_to_play_counts(self):
        """The page asks for the whole stretch again, so the person can go back in it."""
        first, second, later = self.seen["early"]
        self.assertEqual((first["button"], first["lists"], len(first["asked"])), ("Stop", 1, 1))
        self.assertAlmostEqual(first["asked"][0][1], at("8:22"), delta=PIXEL)
        self.goes_on(second, at("8:13"), at("8:13"))
        self.assertEqual((later["button"], later["asked"]), ("Stop", []))

    def test_what_was_passed_over_is_not_said_any_more_where_a_person_has_moved(self):
        """Nor what lies before the moment that the person chose."""
        gap, moved = self.seen["gaps"]
        self.assertIn("There is no recording from ", gap["says"])
        self.goes_on(moved, at("6:07"), at("6:07"), after=5)

    def test_an_arrow_key_that_steps_back_over_a_break_goes_on_from_there(self):
        """The file has one second left, and then the break is passed over once more."""
        seen = self.seen["arrow"]
        self.assertEqual((seen["button"], [moment for _, moment in seen["asked"]]),
                         ("Stop", [at("6:00:49"), at("6:05")]))
        self.assertIn("There is no recording from ", seen["says"])
        self.came(seen, at("6:05:04"))

    def test_a_turn_behind_the_stretch_is_played_from_there(self):
        """As it is where nothing is watched, and not in the file that has an end."""
        seen = self.seen["behind"]
        self.assertEqual((seen["button"], seen["player"], seen["stands"]), ("Watch", True, None))
        self.came(seen, at("8:17:05"))

    def test_a_click_outside_the_stretch_chooses_its_moment_and_ends_the_watching(self):
        """The stretch stays. On another bar every moment is outside."""
        for (before, seen), moment, client in zip(
                self.seen["outside"], (at("8:50"), at("8:08"), at("12:10"), at("8:20")),
                ("laptop", "laptop", "studio", "studio"), strict=True):
            with self.subTest(moment=moment):
                self.assertEqual((before["button"], before["player"]), ("Stop", True))
                self.assertAlmostEqual(int(seen["words"]["at"]), moment, delta=PIXEL)
                there = moment != at("8:20")
                self.assertEqual(
                    (seen["button"], seen["player"], seen["picture"], seen["asked"],
                     seen["frames"], seen["says"]),
                    ("Watch", False, there, [], 1,
                     "" if there else "Nothing was recorded at this moment."))
                self.assertEqual(seen["words"]["client"], self.who[client])
                self.assertEqual((seen["words"]["from"], seen["panel"]), (str(at("8:10")), True))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Stops(Watched):
    """What ends the watching before the stretch does."""

    STEPS = PLAYER + """
    await begun();
    await sleep(500);
    async function begin() {
      await opened("job=acme&view=timeline");
      await open(null, "laptop", "8:10", "8:34");
      bar(LAPTOP).focus();
      await plays(watch, 20);
    }
    /* The button and the keys. `w` watches from the beginning again, and a second `Esc` takes the
       stretch back. */
    seen.stopped = [];
    for (const act of [watch, function () { key("w"); }, function () { key("Escape"); }]) {
      await begin();
      seen.stopped.push(await pictured(act));
    }
    seen.again = await plays(function () { key("w"); key("w", { repeat: true }); }, 1);
    seen.held = await pictured(function () { key("Escape"); key("Escape", { repeat: true }); });
    seen.back = await goes(function () { key("Escape"); }, 0.4);
    seen.none = await goes(function () { key("w"); }, 0.4);

    /* Before the first file has come: where no moment was chosen before, where the page chose one
       by itself, and where the person did. */
    seen.early = [];
    let arrives = null;
    for (const [time, more] of [[null, "&client=c_0&at=/*NOW*/"], [null, ""], ["8:20", ""]]) {
      await opened("job=acme&view=tasks");
      await opened("job=acme&view=timeline" + more);
      await open(null, "laptop", "8:10", "8:34");
      if (time) {
        await after(function () { click(bar(LAPTOP), place(bar(LAPTOP), at(time))); });
      }
      late.play = new Promise(function (resolve) { arrives = resolve; });
      const found = [await goes(watch, 1), await goes(watch, 0.4)];
      late = {};
      seen.early.push(found.concat(await goes(arrives, 1)));
    }

    /* Another stretch, none, playing from the moment, another day, another view and another job. */
    seen.other = {};
    for (const [name, act] of Object.entries({
      trimmed: function () { byId("end-back").click(); },
      dragged: function () { drag(LAPTOP, "8:40", "8:50"); },
      closed: function () { byId("close").click(); }
    })) {
      await begin();
      seen.other[name] = await pictured(act);
    }
    await begin();
    seen.other.played = await plays(function () { byId("play").click(); }, 1);
    seen.left = {};
    for (const [name, act] of Object.entries({
      day: function () { byId("earlier").click(); },
      view: function () { location.hash = "job=acme&view=tasks"; },
      job: function () { job("globex"); }
    })) {
      await begin();
      seen.left[name] = await goes(act, 0.4);
    }
    """

    def test_the_button_and_the_keys_stop_it_and_the_picture_of_its_moment_stays(self):
        """`Esc` takes the stretch back only where nothing is watched. A key that is held down does
        one of these things once."""
        for seen in self.seen["stopped"]:
            self.assertEqual((seen["button"], seen["player"], seen["picture"], seen["asked"],
                              seen["frames"], seen["panel"]),
                             ("Watch", False, True, [], 1, True))
            self.came(seen, at("8:10:20"))
        again = self.seen["again"]
        self.assertEqual((again["button"], again["asked"]),
                         ("Stop", [[self.who["laptop"], at("8:10")]]))
        self.assertEqual((self.seen["held"]["button"], self.seen["held"]["panel"]), ("Watch", True))
        self.none(self.seen["back"])
        self.assertEqual((self.seen["none"]["lists"], self.seen["none"]["button"]), (0, "Watch"))

    def test_it_can_be_stopped_before_the_first_file_has_come(self):
        """The moment that was chosen before stays, with its picture. One that the page chose by
        itself is not in the address then either."""
        for (waits, stopped, later), (picture, moment) in zip(
                self.seen["early"], ((False, None), (True, None), (True, at("8:20"))), strict=True):
            self.assertEqual((waits["button"], stopped["button"], later["button"]),
                             ("Stop", "Watch", "Watch"))
            for seen in (waits, stopped, later):
                self.assertEqual((seen["player"], seen["picture"]), (False, picture))
                if moment is None:
                    self.assertNotIn("at", seen["words"])
                else:
                    self.assertAlmostEqual(int(seen["words"]["at"]), moment, delta=PIXEL)

    def test_another_stretch_or_none_ends_it(self):
        """The moment at which the player stood stays chosen. Where the person plays on without an
        end the player begins with the second to which it had come."""
        for name, seen in self.seen["other"].items():
            with self.subTest(act=name):
                plays = name == "played"
                self.assertEqual((seen["button"], seen["player"], seen["picture"], seen["frames"]),
                                 ("Watch", plays, not plays, 0 if plays else 1))
                self.came(seen, at("8:10:20"))
        self.none(self.seen["other"]["closed"])

    def test_another_day_another_view_and_another_job_end_it(self):
        for name, seen in self.seen["left"].items():
            with self.subTest(act=name):
                self.assertEqual((seen["button"], seen["player"], seen["panel"]),
                                 ("Watch", False, False))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Unanswered(Watched):
    """A server without an ffmpeg, and one that no longer answers."""

    FILES = {("laptop", "8:10"): "no_ffmpeg", ("laptop", "8:15"): "no_ffmpeg",
             ("laptop", "8:20"): 10}
    GONE = ("The JobOS server does not answer. Start it with jobos server run, then choose "
            "\"Open the page of today\" in the menu of JobOS's icon, if there is one, or run "
            "jobos server page and use the address that it prints.")

    STEPS = PLAYER + """
    await begun();
    await sleep(500);
    seen.refused = await watched(null, "laptop", "8:10", "8:18");
    seen.writes = [writes(at("8:10"), ZONE).minute, writes(at("8:18"), ZONE).minute];

    /* The server goes away: before the list, before the second file, and within that. And it
       refuses the first file once, which has nothing of the stretch any more. */
    seen.gone = {};
    const answers = window.fetch;
    function refuses() {
      return Promise.reject(new TypeError("no answer"));
    }
    for (const [name, asks_for, which, stand_in] of [
      ["list", "/pieces?", 1, refuses], ["file", "/play?", 2, refuses],
      ["rest", "/play?", 2, async function (address, more) {
        const answer = await answers.call(window, address, more);
        answer.blob = refuses;
        return answer;
      }],
      ["once", "/play?", 1, async function () {
        return new Response(JSON.stringify({ error: "timeout" }), { status: 504 });
      }]
    ]) {
      await opened("job=acme&view=tasks");
      await open(null, "laptop", "8:20", "8:34");
      asked.length = 0;
      let many = 0;
      window.fetch = function (address, more) {
        many += address.indexOf(asks_for) > 0 ? 1 : 0;
        return address.indexOf(asks_for) > 0 && many === which
          ? stand_in(address, more) : answers.call(window, address, more);
      };
      if (name === "once") {
        seen.gone[name] = [await plays(watch, 5), await plays(function () { }, 15)];
      } else {
        watch();
        await over();
        seen.gone[name] = watching();
      }
      window.fetch = answers;
    }
    """

    def test_files_that_cannot_be_played_for_one_reason_have_one_line(self):
        """With the time of the stretch that they had, and with none for a file that had ended."""
        seen = self.seen["refused"]
        self.assertEqual(
            seen["says"], " to ".join(self.seen["writes"]) + " could not be played: The server "
            "found no ffmpeg, which it needs to show a picture and to play a recording. The "
            "stretch ends here.")
        self.assertEqual([begins for _, begins in seen["asked"]],
                         [at("8:10"), at("8:10"), at("8:15")])
        for seen, begins, moment in zip(self.seen["gone"]["once"], ("8:20", "8:25"),
                                        ("8:20:05", "8:25:10"), strict=True):
            self.assertEqual((seen["says"], seen["button"], [one for _, one in seen["asked"]]),
                             ("", "Stop", [at(begins)]))
            self.came(seen, at(moment))

    def test_a_server_that_does_not_answer_ends_the_watching(self):
        """It is no refusal, after which the next file would have its turn. The file that was played
        stands at its end."""
        for name in ("list", "file", "rest"):
            seen = self.seen["gone"][name]
            with self.subTest(answer=name):
                self.assertEqual((seen["says"], seen["button"]), (self.GONE, "Watch"))
                self.assertEqual(seen["stands"], None if name == "list" else at("8:20:10"))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WatchedOn(Watched):
    """The bars of the last hours are drawn anew while a stretch is watched."""

    STEPS = PLAYER + """
    await begun();
    await sleep(500);
    await open(null, "laptop", "8:10", "8:34");
    await sleep(1000);
    seen.before = stretch();
    const from = ran();
    await plays(watch, 30);
    const one = bar(LAPTOP);
    const pictures = Array.from(document.querySelectorAll("#pictures img"));
    await record("12:50", "12:55");
    await minute();
    seen.small = asked.filter(function (question) { return question[1].width === "320"; }).length;
    seen.drawn = [bar(LAPTOP) !== one, pictures.length,
      pictures.every(function (image) { return document.contains(image); })];
    seen.after = await plays(function () { }, 1);
    seen.ran = ran() - from;

    /* A file that comes to the server once it has said what there is to play. */
    await open(null, "laptop", "12:55", "12:56");
    let says = null;
    late.pieces = new Promise(function (resolve) { says = resolve; });
    asked.length = 0;
    watch();
    await sleep(1000);
    await record("12:55", "13:00");
    says();
    late = {};
    await over();
    seen.new = Object.assign(watching(), asks());

    /* The last hours have left the stretch behind. */
    await open(null, "laptop", "8:10", "8:34");
    now(/*NOW*/ + 9 * 3600);
    await minute();
    seen.left = [await plays(watch, 30), await pictured(watch)];
    """

    def test_what_is_drawn_comes_back_while_a_stretch_is_watched(self):
        """The player goes on, and the pictures are not asked for again."""
        seen, before = self.seen["after"], self.seen["before"]
        self.assertEqual((self.seen["drawn"], self.seen["small"]), ([True, 6, True], 0))
        self.assertEqual((seen["button"], seen["player"], seen["stands"], seen["asked"],
                          seen["lists"]), ("Stop", True, None, [], 0))
        self.assertEqual({name: seen[name] for name in ("panel", "line", "marks", "meetings")},
                         {name: before[name] for name in ("panel", "line", "marks", "meetings")})
        self.came(seen, at("8:10") + round(self.seen["ran"]))
        self.assertEqual(seen["now"][0], int(seen["words"]["at"]) - self.FIRST)

    def test_a_file_that_is_not_in_the_list_is_not_played(self):
        """The server gives it for the file before it, which had ended."""
        seen = self.seen["new"]
        self.assertEqual((seen["asked"], seen["player"]), ([[self.who["laptop"], at("12:55")]],
                                                          False))
        self.assertTrue(seen["says"].startswith("There is no recording from "), seen["says"])
        self.assertTrue(seen["says"].endswith(". The stretch ends here."), seen["says"])

    def test_a_stretch_that_the_range_has_left_is_watched_as_well(self):
        """The time in words goes on, and no bar has a mark."""
        watched, stopped = self.seen["left"]
        self.came(watched, at("8:10:30"))
        self.assertEqual((watched["button"], watched["player"], watched["marks"]),
                         ("Stop", True, []))
        self.assertEqual({one for one in watched["now"]}, {None})
        self.came(stopped, at("8:10:30"))
        self.assertEqual((stopped["button"], stopped["picture"]), ("Watch", True))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WatchedInSight(Watched, Sized):
    """Where the page stands while a stretch is watched, in a window that has no room for all of
    its bars, the panel and the player."""

    WINDOW = (1366, 768)

    STEPS = LIES + PLAYER + """
    /* What a person sees when the page was at its top and the player has shown so many seconds
       since `act`, or has come to the end of the stretch. */
    async function sees(act, seconds) {
      scrollTo(0, 0);
      let found = null;
      if (seconds) {
        found = await plays(act, seconds);
      } else {
        act();
        await over();
        found = watching();
      }
      return Object.assign(found, {
        scroll: scrollY, high: document.documentElement.clientHeight,
        parts: Object.fromEntries(["player", "play", "trouble"].map(function (name) {
          return [name, lies(byId(name))];
        }))
      });
    }
    await begun();
    await sleep(500);
    await open(null, "laptop", "8:24:50", "8:32");
    seen.begins = await sees(watch, 2);
    seen.border = await sees(function () { }, 18);
    seen.moves = await sees(function () {
      click(bar(LAPTOP), place(bar(LAPTOP), at("8:31")));
    }, 2);
    seen.ends = await sees(function () { });
    await open(null, "laptop", "2:00", "2:02");
    seen.gap = await sees(watch, 2);
    await open(null, "laptop", "1:00", "1:10");
    seen.nothing = await sees(watch);
    """

    @classmethod
    def records(cls):
        super().records()
        for number, name in enumerate(("unit", "vault", "west")):
            cls.paired(name, name, f"{number * 40:02x}8080")
            cls.recorded(name, "8:00", "9:00")
        cls.filed("laptop", "2:00:20", "2:00:50")

    def in_sight(self, seen, *names):
        for name in names:
            _, _, top, bottom = seen["parts"][name]
            with self.subTest(element=name):
                self.assertTrue(-0.5 <= top < bottom <= seen["high"] + 0.5,
                                (top, bottom, seen["high"]))

    def test_the_page_moves_to_the_player_where_a_person_asks_for_it(self):
        """By the button, and by a click within the stretch."""
        for name in ("begins", "moves"):
            seen = self.seen[name]
            self.assertEqual((seen["button"], seen["says"]), ("Stop", ""))
            self.assertGreater(seen["scroll"], 0)
            self.in_sight(seen, "player", "play")

    def test_the_page_stays_where_it_is_at_a_border_and_at_the_end(self):
        border, ends = self.seen["border"], self.seen["ends"]
        self.assertEqual([one["scroll"] for one in (border, ends)], [0, 0])
        self.came(border, at("8:25:10"))
        self.assertEqual(ends["says"], "The stretch ends here.")

    def test_what_is_passed_over_at_the_beginning_is_in_sight(self):
        """With the player where there is one."""
        self.in_sight(self.seen["gap"], "player", "play", "trouble")
        self.in_sight(self.seen["nothing"], "trouble")
        for name in ("gap", "nothing"):
            self.assertIn("There is no recording from ", self.seen[name]["says"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WatchedInSightOnANarrowScreen(WatchedInSight):
    WINDOW = (500, 900)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class TakenBack(Stretched):
    STEPS = """
    await begun();
    await sleep(500);
    await after(function () { listed()[0].click(); });
    seen.meeting = stretch();
    byId("close").focus();
    byId("close").click();
    seen.closed = stretch();
    seen.bar = document.activeElement === bar(LAPTOP);

    await drag(LAPTOP, "8:10", "8:30");
    byId("last").focus();
    seen.escape = [key("Escape"), stretch(), key("Escape")];
    /* Another stretch, on another bar. */
    await drag(LAPTOP, "8:10", "8:30");
    seen.other = await drag(STUDIO, "12:00", "12:10");
    /* Another view, and back. */
    await chosen("Tasks");
    seen.elsewhere = words();
    await chosen("Timeline");
    seen.again = stretch();
    /* Another day and back, and another job and back. */
    await pressed("earlier");
    seen.day = [stretch()];
    await pressed("last");
    seen.day.push(stretch());
    await drag(LAPTOP, "8:10", "8:30");
    await job("globex");
    seen.job = [stretch()];
    await job("acme");
    seen.job.push(stretch());
    """

    def test_close_and_escape_take_the_stretch_back_and_the_moment_stays(self):
        """The keyboard's place goes from the panel to the bar of the stretch."""
        meeting, closed = self.seen["meeting"], self.seen["closed"]
        self.none(closed)
        self.assertEqual((closed["moment"], closed["words"]["at"], closed["said"]),
                         (meeting["moment"], meeting["words"]["at"], meeting["said"]))
        self.assertTrue(self.seen["bar"])
        taken, seen, again = self.seen["escape"]
        self.assertEqual((taken, again), (True, False), "the browser's where none is chosen")
        self.none(seen)
        self.assertEqual(seen["place"], "last")

    def test_another_stretch_another_day_and_another_job_take_it_back(self):
        self.shows(self.seen["other"], 1, "studio", at("12:00"), at("12:10"), "10 minutes",
                   "studio")
        for seen in (*self.seen["day"], *self.seen["job"]):
            self.none(seen)

    def test_a_stretch_is_chosen_again_when_the_view_comes_into_sight_again(self):
        self.assertEqual({word: self.seen["elsewhere"][word] for word in ("from", "to", "clients")},
                         {"from": str(at("12:00")), "to": str(at("12:10")),
                          "clients": self.who["studio"]})
        self.assertEqual({**self.seen["again"], "under": None},
                         {**self.seen["other"], "under": None, "place": "title"})


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class DrawnAnew(Stretched):
    """The last hours go on while a stretch of them is chosen."""

    BUDGET = 900_000

    STEPS = """
    await begun();
    await sleep(500);
    await drag(LAPTOP, "8:20", "9:30");
    byId("begin-on").focus();
    seen.before = stretch();
    const one = bar(LAPTOP);
    await record("12:50", "12:55");
    await minute();
    seen.after = stretch();
    seen.anew = bar(LAPTOP) !== one;
    /* The transcript of a meeting in the stretch fails, and the keyboard's place is on it. */
    document.querySelector("#within button").focus();
    await real.call(window, "/v1/owner/failed", {
      method: "POST", headers: { Authorization: "Bearer owner-token-for-tests" }, body: "{}" });
    await minute();
    seen.failed = [stretch().meetings, listed()[0].textContent,
                   document.activeElement === document.querySelector("#within button")];

    /* While a bar is dragged over, nothing is drawn anew. */
    byId("begin-on").focus();
    const held = bar(LAPTOP);
    pointer(held, "pointerdown", place(held, at("12:00")));
    pointer(held, "pointermove", place(held, at("12:10")));
    const during = stretch();
    await record("12:55", "12:58");
    await minute();
    seen.held = [bar(LAPTOP) === held, JSON.stringify(stretch()) === JSON.stringify(during)];
    pointer(held, "pointercancel", place(held, at("12:10")));
    await minute();
    seen.then = [bar(LAPTOP) !== held, stretch()];

    /* The range goes on over the beginning of the stretch, and then over its end. */
    now(/*NOW*/ + 9 * 3600);
    seen.over = [await minute(), stretch()][1];
    now(/*NOW*/ + 10 * 3600);
    seen.behind = [await minute(), stretch()][1];
    now(/*NOW*/ + 21 * 3600);
    seen.long = [await minute(), stretch()][1];
    """

    @classmethod
    def commanded(cls, handler, method, path, query):
        if path == "/v1/owner/failed":
            handler._json()
            (meeting,) = [one for one in cls.store.meetings("acme")
                          if one["client"] == cls.who["laptop"]]
            cls.store.mark_meeting("acme", meeting["id"], "failed", "the recognizer stopped.")
            return 200, {}
        return super().commanded(handler, method, path, query)

    def test_the_stretch_and_its_panel_come_back_when_the_bars_are_drawn_anew(self):
        self.assertTrue(self.seen["anew"])
        self.assertEqual({**self.seen["after"], "under": None},
                         {**self.seen["before"], "under": None})
        self.assertEqual(self.seen["before"]["place"], "begin-on")

    def test_the_panel_says_what_is_new_of_its_meetings(self):
        """In the words of the list below. The keyboard's place stays on the meeting."""
        (own,), listed, place = self.seen["failed"]
        self.assertIn("the recognizer stopped.", own)
        self.assertEqual((own, place), (listed, True))

    def test_nothing_is_drawn_anew_while_a_bar_is_dragged_over(self):
        """The next minute draws it."""
        self.assertEqual(self.seen["held"], [True, True])
        drawn, seen = self.seen["then"]
        self.assertTrue(drawn)
        self.assertEqual((seen["marks"], seen["line"]),
                         (self.seen["before"]["marks"], self.seen["before"]["line"]))

    def test_a_stretch_that_the_range_has_left_keeps_its_panel(self):
        """The bar shows the part that lies in the range, with a line where the stretch ends. Hours
        later the panel has the meetings of the stretch still."""
        over, behind, long = (self.seen[name] for name in ("over", "behind", "long"))
        half = 30 * MINUTE
        self.assertEqual((over["marks"], behind["marks"]), ([[0, 0, half, [half]]], []))
        for seen in (over, behind, long):
            for part in ("panel", "line", "words"):
                self.assertEqual(seen[part], self.seen["before"][part])
        self.assertEqual(long["meetings"], self.seen["then"][1]["meetings"])
        self.assertEqual(len(long["meetings"]), 1)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Addresses(Stretched):
    BUDGET = 400_000

    # What of an address names no stretch, beside the pairing of the laptop.
    NONE = {"longer than 25 hours": (at("8:00"), at("8:00") + 25 * HOUR + 1, "laptop"),
            "it ends before it begins": (at("8:30"), at("8:10"), "laptop"),
            "it ends as it begins": (at("8:10"), at("8:10"), "laptop"),
            "no number": ("noon", at("8:10"), "laptop"),
            "a fraction": (f"{at('8:10')}.5", at("8:30"), "laptop"),
            "no end": (at("8:10"), "", "laptop"), "no pairing": (at("8:10"), at("8:30"), None),
            "a pairing of another job": (at("8:10"), at("8:30"), "elsewhere"),
            "a computer without a bar": (at("8:10"), at("8:30"), "idle")}

    STEPS = """
    function address(from, to, clients, more) {
      return "job=acme&view=timeline&from=" + from + "&to=" + to + "&clients=" + clients +
        (more || "");
    }
    await begun();
    await sleep(500);
    await drag(STUDIO, "11:20", "12:15");
    seen.lately = stretch();
    const kept = location.hash.slice(1);

    /* In the same range nothing is asked for again, and past its end the page asks. */
    asked.length = 0;
    await opened(address(at("8:10"), at("8:30"), WHO.laptop));
    seen.same = [stretch(), questions()];
    await opened(address(at("12:30"), at("13:30"), WHO.studio));
    seen.past = [stretch(), questions()];
    /* A click keeps the stretch, and so does an address that names none. */
    await opened("job=acme&view=timeline&client=" + WHO.laptop + "&at=" + at("8:40"));
    seen.kept = stretch();

    seen.none = {};
    for (const [name, [from, to, client]] of Object.entries(/*NONE*/)) {
      await opened("job=acme&view=tasks");
      await opened(address(from, to, client ? WHO[client] : ""));
      seen.none[name] = stretch();
    }
    /* Pairings that are not of the computer are passed over beside one that is. */
    await opened("job=acme&view=tasks");
    await opened(address(at("8:10"), at("12:10"),
                         ["c_unknown", WHO.before, WHO.laptop, WHO.studio].join(",")));
    seen.mixed = stretch();
    await opened("job=acme&view=tasks");
    await opened(address(at("8:00"), at("8:00") + 25 * 3600, WHO.laptop));
    seen.longest = stretch();

    /* Two days later. */
    now(/*NOW*/ + 48 * 3600);
    await opened("job=acme&view=tasks");
    asked.length = 0;
    await opened(kept);
    seen.later = [stretch(), questions(), byId("day").value];
    const moment = "&client=" + WHO.studio + "&at=";
    const own = kept.replace(/&(client|at)=[^&]*/g, "");
    await opened("job=acme&view=tasks");
    await opened(own + moment + at("12:10"));
    seen.within = [stretch(), byId("day").value, writes(at("12:10"), ZONE).time];
    /* The end grows back to where the address had it, and no further. */
    seen.grows = [];
    for (const sign of ["{", "}", "}"]) {
      key(sign);
      seen.grows.push(stretch().words.to);
    }
    await opened("job=acme&view=tasks");
    await opened(own + moment + (at("12:15") + 86400));
    seen.beside = [stretch(), byId("day").value];
    """

    @classmethod
    def records(cls):
        super().records()
        cls.paired("elsewhere", "elsewhere", "0e0000", "globex")
        cls.recorded("elsewhere", "08:00", "09:00", "globex")
        cls.paired("idle", "idle", "0e000e")

    @classmethod
    def given(cls):
        return {"NONE": cls.NONE}

    def test_the_address_of_a_stretch_over_midnight_opens_the_whole_stretch_two_days_later(self):
        """On the day on which it begins. The bar shows the part of it that lies in that day, and
        all else is of the whole: the page asks for what was recorded up to its end."""
        lately = self.seen["lately"]
        self.shows(lately, 1, "studio", at("11:20"), at("12:15"), "55 minutes", "before", "studio")
        seen, asked, day = self.seen["later"]
        begins, ends = DAY - 12 * HOUR, DAY + 12 * HOUR
        self.assertEqual(day, "2026-03-13")
        for part in ("line", "meetings"):
            self.assertEqual(seen[part], lately[part])
        self.assertEqual(len(seen["meetings"]), 2)
        self.assertEqual({**seen["words"], "day": None}, {**lately["words"], "day": None})
        self.assertEqual(seen["marks"], [[1, at("11:20") - begins, ends - at("11:20"),
                                          [at("11:20") - begins]]])
        self.assertEqual(sorted(asked), [
            ["meetings", {"start": str(begins - 12 * HOUR), "end": str(at("12:15")),
                          "open": "1"}],
            ["timeline", {"start": str(begins), "end": str(at("12:15")), "sound": "1"}]])

    def test_a_moment_of_the_stretch_behind_the_range_stands_at_the_edge_with_its_date(self):
        """The stretch says which day is shown then. A moment beside it says that itself, as
        before."""
        seen, day, time = self.seen["within"]
        self.assertEqual((day, seen["now"][1], seen["words"]["at"]),
                         ("2026-03-13", 24 * HOUR, str(at("12:10"))))
        self.assertTrue(seen["moment"].startswith("studio, ") and seen["moment"].endswith(time))
        self.assertIn("14", seen["moment"].removesuffix(time))
        seen, day = self.seen["beside"]
        self.assertEqual((day, seen["panel"]), ("2026-03-15", False))

    def test_a_stretch_past_the_range_grows_back_to_where_the_address_had_it(self):
        self.assertEqual(self.seen["grows"], [str(at("12:14")), str(at("12:15")),
                                              str(at("12:15"))])

    def test_an_address_leads_to_another_stretch_and_asks_only_for_what_is_not_here(self):
        seen, asked = self.seen["same"]
        self.shows(seen, 0, "laptop", at("8:10"), at("8:30"), "20 minutes", "laptop")
        self.assertEqual(asked, [])
        seen, asked = self.seen["past"]
        self.assertEqual((seen["marks"], seen["line"]),
                         ([[1, at("12:30") - DAY, 30 * MINUTE, [at("12:30") - DAY]]],
                          f"studio, {seen['times']}, 1 hour"))
        self.assertEqual(sorted(asked), [
            ["meetings", {"start": str(DAY - 12 * HOUR), "end": str(at("13:30")), "open": "1"}],
            ["timeline", {"start": str(DAY), "end": str(at("13:30")), "sound": "1"}]])
        kept = self.seen["kept"]
        self.assertEqual((kept["line"], kept["words"]["at"]), (seen["line"], str(at("8:40"))))

    def test_an_address_whose_stretch_cannot_be_is_read_as_if_it_had_none(self):
        """The longest that can be is a day of 25 hours."""
        for name, seen in self.seen["none"].items():
            with self.subTest(address=name):
                self.none(seen)
        self.assertTrue(self.seen["longest"]["line"].endswith(", 25 hours"))

    def test_a_stretch_is_of_one_computer_whatever_pairings_the_address_names(self):
        self.shows(self.seen["mixed"], 1, "studio", at("8:10"), at("12:10"), "4 hours", "before",
                   "studio")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WithoutAClick(Stretched):
    """The page has chosen a moment by itself, which lies on the next day by the clock of the job,
    and the person chooses a stretch alone."""

    STEPS = """
    await begun();
    await sleep(500);
    seen.steps = [stretch(), await drag(LAPTOP, "8:20", "8:40")];
    key("}");
    seen.steps.push(stretch());
    const kept = location.hash.slice(1);
    now(/*NOW*/ + 48 * 3600);
    await opened("job=acme&view=tasks");
    await opened(kept);
    seen.later = [stretch(), byId("day").value];
    """

    def test_the_address_of_a_stretch_does_not_name_the_moment_of_the_page(self):
        """So it opens the day of the stretch two days later, and no moment is chosen then."""
        opens, dragged, trimmed = self.seen["steps"]
        for step in (opens, dragged, trimmed):
            self.assertTrue(step["moment"].startswith("studio, "))
            self.assertEqual({"client", "at"} & set(step["words"]), set())
        self.assertEqual(trimmed["words"]["to"], str(at("8:41")))
        later, day = self.seen["later"]
        self.assertEqual((day, later["line"], later["moment"]),
                         ("2026-03-13", trimmed["line"], "No moment is chosen."))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WhileADayLoads(Stretched):
    """An address that is opened while the page still waits for what was recorded in the last hours,
    as on a slow computer that has just opened the page."""

    STEPS = """
    await begun();
    await sleep(500);
    /* The last hours are asked for, then what each address names, and then the answers come. */
    async function meanwhile(...addresses) {
      let answer = null;
      await opened("job=acme&view=timeline&day=2026-03-12");
      asked.length = 0;
      late.timeline = new Promise(function (resolve) { answer = resolve; });
      for (const address of ["", ...addresses]) {
        await opened("job=acme&view=timeline" + address);
      }
      /* The page follows an address that it has opened itself, and once more with the browser. */
      window.dispatchEvent(new HashChangeEvent("hashchange"));
      await sleep(500);
      const asks = questions().filter(function (one) { return one[0] === "timeline"; }).length;
      late = {};
      answer();
      await sleep(1000);
      return [asks, stretch()];
    }
    const named = "&from=" + at("8:10") + "&to=" + at("8:30") + "&clients=" + WHO.laptop;
    const moment = "&client=" + WHO.laptop + "&at=" + at("8:40");
    seen.none = await meanwhile();
    seen.stretch = await meanwhile(named);
    seen.moment = await meanwhile(moment);
    seen.last = await meanwhile(named, moment);
    """

    def test_what_it_names_is_shown_once_the_recordings_are_there(self):
        asks, seen = self.seen["stretch"]
        self.shows(seen, 0, "laptop", at("8:10"), at("8:30"), "20 minutes", "laptop")
        self.assertEqual(asks, 2)
        asks, seen = self.seen["moment"]
        self.none(seen)
        self.assertEqual((asks, seen["words"]["at"]), (2, str(at("8:40"))))
        self.assertTrue(seen["moment"].startswith("laptop, "), seen["moment"])

    def test_of_several_the_last_one_counts(self):
        asks, seen = self.seen["last"]
        self.assertEqual((asks, seen["words"]["at"], "from" in seen["words"]),
                         (3, str(at("8:40")), False))

    def test_the_same_address_is_asked_for_once(self):
        asks, seen = self.seen["none"]
        self.assertEqual((asks, "at" in seen["words"]), (1, False))
        self.assertTrue(seen["moment"].startswith("studio, "), seen["moment"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class AnotherZone(Stretched):
    """The job had another clock when the addresses were kept."""

    SET = {"zone": "UTC"}

    STEPS = """
    await begun();
    await sleep(500);
    await pressed("later");
    seen.before = [byId("day").value];
    await drag(STUDIO, "11:20", "11:40");
    const kept = location.hash.slice(1);
    key("Escape");
    await opened("job=acme&view=timeline&day=2026-03-14&client=" + WHO.studio + "&at=" +
      at("11:20"));
    const moment = location.hash.slice(1);
    await command({ zone: ZONE });
    await handed.timeline().renew();
    seen.days = [];
    for (const address of [kept, moment]) {
      await opened("job=acme&view=tasks");
      await opened(address);
      seen.days.push([address.indexOf("day=2026-03-14") > 0, byId("day").value,
                      byId("stretched").textContent, byId("moment").textContent]);
    }
    seen.wrote = writes(at("11:20"), ZONE);
    """

    def test_an_address_opens_the_day_of_its_moment_after_the_zone_was_changed(self):
        """And that of the beginning of its stretch, whatever day the address names."""
        self.assertEqual(self.seen["before"], ["2026-03-14"])
        stretch, moment = self.seen["days"]
        wrote = self.seen["wrote"]
        self.assertEqual((stretch[:2], moment[:2]), ([True, "2026-03-13"], [True, "2026-03-13"]))
        self.assertTrue(stretch[2].startswith(f"studio, {wrote['minute']} to "))
        self.assertEqual(moment[3], f"studio, {wrote['time']}")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class LongDays(Stretched):
    """The day of a made-up clock that is put back by an hour, and the same day where it is put back
    by three."""

    STEPS = MADE_UP + """
    await begun();
    await sleep(500);
    seen.days = [];
    for (const after of [/*AFTER*/, /*BEFORE*/ - 3 * 3600]) {
      made = function (moment) { return moment < /*CHANGE*/ ? /*BEFORE*/ : after; };
      await opened("job=acme&view=tasks");
      await opened("job=acme&view=timeline&day=/*WHICH*/");
      const box = bar(0).querySelector("svg").getBoundingClientRect();
      const whole = (await pulled(bar(0), [box.left, box.right])).then;
      const address = location.hash.slice(1);
      await opened("job=acme&view=tasks");
      await opened(address);
      seen.days.push([whole, stretch()]);
    }
    """

    @classmethod
    def records(cls):
        super().records()
        day, second = divmod(BACK.begins + 5 * HOUR - DAY, 24 * HOUR)
        cls.recorded("laptop", f"{second // HOUR}:{second // 60 % 60}",
                     f"{second // HOUR + 1}:{second // 60 % 60}", day=day)

    @classmethod
    def steps(cls):
        steps = super().steps()
        for name, value in (("AFTER", BACK.after), ("BEFORE", BACK.before), ("CHANGE", BACK.change),
                            ("WHICH", BACK.day)):
            steps = steps.replace(f"/*{name}*/", str(value))
        return steps

    def test_a_whole_day_of_25_hours_is_a_stretch_and_its_address_opens_it_again(self):
        """A longer day is no stretch. Of that one the first 25 hours are, whose address can be
        opened again as well."""
        self.assertEqual(BACK.ends - BACK.begins, 25 * HOUR)
        for whole, again in self.seen["days"]:
            self.assertEqual((whole["words"]["from"], whole["words"]["to"]),
                             (str(BACK.begins), str(BACK.ends)))
            self.assertTrue(whole["line"].endswith(", 25 hours"), whole["line"])
            for part in ("line", "marks", "words"):
                self.assertEqual(again[part], whole[part])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Searched(Stretched):
    """The way from a stretch to the view Search, which then looks for words in this stretch alone.
    In each of the three meetings somebody said "good", and two of them lie in the stretch."""

    STEPS = """
    await begun();
    await sleep(500);
    const search = document.querySelector("#stretch a");
    /* Whether the link is in sight, and what its address names. */
    function link() {
      return [shows(search), Object.fromEntries(new URLSearchParams(search.hash.slice(1)))];
    }
    seen.none = link();
    await drag(STUDIO, "11:20", "12:16");
    seen.dragged = link();
    search.focus();
    key("{");
    seen.trimmed = link();
    seen.kept = document.activeElement === search;
    seen.stretch = stretch();

    search.click();
    await until("the field of the search", function () { return byId("looked-for"); });
    await sleep(500);
    seen.address = words();
    byId("looked-for").value = "good";
    key("Enter");
    await sleep(1000);
    seen.said = all(".found:nth-of-type(2) .lines li");
    history.back();
    await until("the panel of the stretch", function () { return shows(byId("stretch")); });
    seen.back = stretch();

    /* What the link still has once there is no stretch, or another job. */
    function left() {
      return [search.getAttribute("href"), search.textContent];
    }
    seen.left = [left()];
    byId("close").click();
    seen.left.push(left());
    await drag(STUDIO, "11:20", "12:16");
    seen.left.push(left());
    byId("job").value = "globex";
    byId("job").dispatchEvent(new Event("change"));
    await sleep(500);
    seen.left.push(left());
    """

    def test_a_link_leads_from_a_stretch_to_the_search_of_that_stretch(self):
        """Of all its pairings, and of what is left of it once it has been trimmed."""
        self.assertEqual(self.seen["none"], [False, {}])
        both = f"{self.who['before']},{self.who['studio']}"
        for name, ends in (("dragged", "12:16"), ("trimmed", "12:15")):
            with self.subTest(stretch=name):
                self.assertEqual(self.seen[name], [True, {
                    "job": "acme", "view": "search", "since": str(at("11:20")),
                    "until": str(at(ends)), "of": both}])
        self.assertTrue(self.seen["kept"], "the keyboard's place stays on it")
        self.assertEqual(self.seen["address"], self.seen["trimmed"][1])

    def test_the_search_finds_what_was_said_in_the_stretch_and_nothing_else(self):
        self.assertEqual(self.seen["said"], ["them Good morning.", "them Good evening."])

    def test_the_way_back_leads_to_the_stretch(self):
        for part in ("panel", "line", "marks", "words"):
            self.assertEqual(self.seen["back"][part], self.seen["stretch"][part], part)

    def test_nothing_of_a_stretch_stays_in_the_link_without_one(self):
        """An address names the job and its pairings."""
        chosen, closed, again, other = self.seen["left"]
        for address, text in (chosen, again):
            self.assertIn("job=acme", address)
            self.assertEqual(text, "Search this stretch")
        self.assertEqual((closed, other), ([None, ""], [None, ""]))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Twins(Stretched):
    STEPS = SIX + """
    takes = 0;
    await begun();
    await sleep(500);
    seen.names = all("#bars .which");
    seen.twins = [];
    seen.asked = [];
    for (const number of [TWIN, OTHER]) {
      seen.twins.push(await drag(number, "6:10", "6:30"));
      await sleep(1500);
      seen.asked.push(six.splice(0).map(function (one) { return one.clients.join(); }));
    }
    """

    def test_a_stretch_on_one_of_two_bars_of_a_name_asks_for_that_pairing_everywhere(self):
        self.assertEqual(self.seen["names"], [self.who["twin"], self.who["other"]])
        for number, key in enumerate(("twin", "other")):
            self.shows(self.seen["twins"][number], 2 + number, "twin", at("6:10"), at("6:30"),
                       "20 minutes", key)
            self.assertEqual(self.seen["asked"][number], [self.who[key]] * 6)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Fields(Stretched, Sized):
    """Where the two fields stand, in windows of several sizes, with nothing beside them and with
    the longest that the page says there in the last hours."""

    WINDOW = (1366, 768)

    STEPS = LIES + FIELDS + """
    /* The section that the fields are in, all that it holds above the bars, and whether something
       of it lies beside the window. */
    function placed() {
      const section = document.querySelector(".recorded");
      return { section: lies(section), bars: lies(byId("bars")),
               parts: Array.from(section.querySelectorAll("h2, .times > *, .times button"))
                 .concat(document.querySelector("#recorded-head + .hint")).filter(shows)
                 .map(function (one) { return [one.id || one.textContent, lies(one)]; }),
               fits: document.documentElement.scrollWidth <= innerWidth,
               picture: [byId("picture").width, byId("picture").height] };
    }
    await begun();
    await sleep(500);
    await after(function () { click(bar(LAPTOP), place(bar(LAPTOP), at("8:40"))); });
    seen.placed = [placed()];
    await typed("from", "10:15");
    await typed("to", "10:20");
    seen.placed.push(placed());
    seen.lines = [document.querySelector("#recorded-head + .hint"), byId("from")].map(
      function (one) { return one.getBoundingClientRect().height; });
    window.dispatchEvent(new Event("resize"));
    seen.resized = placed();
    """

    def test_the_fields_and_what_is_said_beside_them_stand_whole_above_the_bars(self):
        for placed in self.seen["placed"]:
            left, right, top, bottom = placed["section"]
            self.assertTrue(placed["fits"])
            for number, (name, (begins, ends, over, under)) in enumerate(placed["parts"]):
                with self.subTest(element=name):
                    self.assertTrue(left <= begins < ends <= right + 0.5, (begins, ends, right))
                    self.assertTrue(top <= over < under <= placed["bars"][2] + 0.5)
                for other, (one, last, first, end) in placed["parts"][:number]:
                    self.assertTrue(last <= begins + 0.5 or ends <= one + 0.5
                                    or end <= over + 0.5 or under <= first + 0.5, (name, other))
        self.assertGreater(len(self.seen["placed"][1]["parts"]),
                           len(self.seen["placed"][0]["parts"]))

    def test_the_picture_gives_way_to_what_is_said_beside_a_field(self):
        """At once, and not with the next change of the window."""
        self.assertEqual(self.seen["placed"][1]["picture"], self.seen["resized"]["picture"])

    def test_the_hint_does_not_become_a_column_beside_what_is_said(self):
        """In a wide window it takes the line no more room than a field does."""
        hint, field = self.seen["lines"]
        if self.WINDOW[0] > 1000:
            self.assertLessEqual(hint, field)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class FieldsInAHighWindow(Fields):
    """The bars and the picture are in sight together here, whatever is said."""

    WINDOW = (1280, 900)

    def test_the_picture_gives_way_to_what_is_said_beside_a_field(self):
        super().test_the_picture_gives_way_to_what_is_said_beside_a_field()
        before, after = (placed["picture"] for placed in self.seen["placed"])
        self.assertLess(after, before)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class FieldsInALowWindow(Fields):
    WINDOW = (1024, 600)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class FieldsOnANarrowScreen(Fields):
    WINDOW = (500, 900)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class InSight(Stretched, Sized):
    """Where the panel stands, in a window that is wide and not high."""

    WINDOW = (1366, 768)
    # What is in sight after a click on a meeting, under many bars.
    TOGETHER = ("stretch-head", "close", "watch", "picture", "play")

    STEPS = LIES + """
    /* The size of the picture, and the one that it gets when the window changes. */
    function sizes() {
      const now = [byId("picture").width, byId("picture").height];
      window.dispatchEvent(new Event("resize"));
      return [now, [byId("picture").width, byId("picture").height]];
    }
    await begun();
    /* A day with one bar, which leaves the panel and the picture room in the window. */
    await opened("job=acme&view=timeline&day=2026-03-14");
    await after(function () { click(bar(0), place(bar(0), at("12:10"))); });
    await drag(0, "12:00", "12:20");
    seen.opened = sizes();
    seen.wide = document.documentElement.scrollWidth <= innerWidth;
    seen.order = [lies(document.querySelector("#bars .hours")), lies(byId("stretch")),
                  lies(byId("screen-head"))];
    seen.controls = Array.from(byId("stretch").querySelectorAll("button, p, h2")).map(
      function (one) { return [one.id || one.textContent, lies(one)]; });
    byId("close").click();
    seen.closed = sizes();

    /* More bars than leave the panel and the picture room in the window. A stretch is dragged, and
       a meeting is chosen in the list, which is below all of that. */
    for (const name of ["desk", "kiosk", "tower"]) {
      await record("08:00", "09:00", name);
    }
    await opened("job=acme&view=tasks");
    await opened("job=acme&view=timeline");
    await drag(0, "8:00", "9:00");
    seen.dragged = [scrollY, lies(byId("stretch")), document.documentElement.clientHeight];
    listed()[0].scrollIntoView();
    await after(function () { listed()[0].click(); });
    seen.meeting = ["stretch-head", "close", "watch", "picture", "play"].map(function (name) {
      return [name, lies(byId(name))];
    }).concat([["window", [0, 0, 0, document.documentElement.clientHeight]]]);
    seen.high = byId("picture").height;
    """

    @classmethod
    def records(cls):
        super().records()
        for number, name in enumerate(("desk", "kiosk", "tower")):
            cls.paired(name, name, f"{number * 40:02x}8080")

    def test_the_panel_stands_between_the_bars_and_the_screen(self):
        (*_, bars), (left, right, top, bottom), (*_, head, _) = self.seen["order"]
        self.assertTrue(bars <= top < bottom <= head, self.seen["order"])
        self.assertTrue(self.seen["wide"])
        for name, (begins, ends, over, under) in self.seen["controls"]:
            with self.subTest(element=name):
                self.assertTrue(left <= begins < ends <= right + 0.5)
                self.assertTrue(top <= over < under <= bottom + 0.5)

    def test_the_picture_takes_the_room_that_the_panel_leaves_it(self):
        """At once, and not with the next change of the window."""
        for name in ("opened", "closed"):
            self.assertEqual(*self.seen[name])
        if self.WINDOW[0] > 500:
            self.assertNotEqual(self.seen["opened"], self.seen["closed"])

    def test_the_panel_and_the_picture_are_in_sight_together_under_many_bars(self):
        """Where the bars leave no room for both, the page moves so far that the two are in sight
        after a click on a meeting, and the panel after a drag."""
        moved, (_, _, top, bottom), high = self.seen["dragged"]
        self.assertTrue(-0.5 <= top < bottom <= high + 0.5, (moved, top, bottom, high))
        *seen, (_, (*_, high)) = self.seen["meeting"]
        for name, (_, _, top, bottom) in seen:
            with self.subTest(element=name):
                if name in self.TOGETHER:
                    self.assertTrue(-0.5 <= top < bottom <= high + 0.5, (top, bottom, high))
        self.assertGreater(self.seen["high"], 140)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class InSightInAWideWindow(InSight):
    """The picture could take all of the window here."""

    WINDOW = (1920, 768)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class InSightOnANarrowScreen(InSight):
    """The panel is too high here to be in sight as a whole beside the picture."""

    WINDOW = (500, 900)
    TOGETHER = ("watch", "picture", "play")


if __name__ == "__main__":
    unittest.main()
