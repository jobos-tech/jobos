"""A stretch that is chosen on the server's page, in a headless Chrome: how a person chooses one, by
dragging over a bar, by a meeting, by two times or by an address, how it is trimmed, which pictures
the page has of it, and what takes it back.

The page is driven as in `tests/test_page_hours_browser.py`, whose clocks these tests have as well:
the browser is on UTC, and midnight of the job is noon of the browser. A pointer is what a browser
says of one: a script sends the page the events of a press, of its moves and of its end, with the
click that a browser makes of a press. What a mouse or a finger itself does no test here can show.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest

from jobos import ring
from jobos.server import timeline
from tests.clock_case import NOBODYS_ZONE, signed
from tests.test_page2_bars import DAY, Driven, clock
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
    hours behind that of the browser."""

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
        """Of the first one where none was."""
        self.assertEqual([seen["marks"][0][0] for seen in self.seen["whose"]], [1, 1])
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
    await sleep(1500);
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
    await sleep(2500);
    seen.rested = [six.splice(0), pictures()];
    seen.focus = document.activeElement === document.querySelectorAll("#pictures button")[1];

    /* Another stretch while two are on their way, and none. */
    key("[");
    await sleep(600);
    key("[");
    seen.over = six.splice(0);
    await sleep(2500);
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
    await sleep(4000);
    seen.reads.push(pictures().map(function (one) { return one[1]; }));
    reads = 0;

    /* The bars are drawn anew, and a picture is clicked. */
    await drag(LAPTOP, "8:20", "8:50");
    await sleep(2500);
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
    await sleep(2500);
    seen.pairings = six.splice(0);
    seen.files = files;
    /* One whose sixths do not begin with a second. */
    await opened("job=acme&view=timeline&from=" + at("8:10:20") + "&to=" + at("8:30:21") +
      "&clients=" + WHO.laptop);
    await sleep(2500);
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
      await sleep(2000);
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
    await sleep(2000);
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
            ["meetings", {"start": str(begins - 12 * HOUR), "end": str(at("12:15"))}],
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
            ["meetings", {"start": str(DAY - 12 * HOUR), "end": str(at("13:30"))}],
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
    TOGETHER = ("stretch-head", "close", "picture", "play")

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
    seen.meeting = ["stretch-head", "close", "picture", "play"].map(function (name) {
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
    TOGETHER = ("picture", "play")


if __name__ == "__main__":
    unittest.main()
