"""The applications that were in front, on the server's page in a headless Chrome: the row under the
bar of each computer that has a log of its windows, what it says of a place and of a key, and when
the page asks the server for it.

The page is driven as in `tests/test_page_stretch_browser.py`, whose computers and clocks these
tests have as well. A row is drawn in pixels and its names are measured, and the browser of another
machine has other type. So a test holds where a block lies to the pixel, and of a name that it is
one of those that the block can have and lies in it.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import math
import re
import unittest
from collections import Counter

from jobos.server import front_cli
from tests import front_day
from tests.front_day import BROWSER, CALL, CODE, EDITOR, FILES, HOUR, MAIL, OUT, SHEET
from tests.test_page2_bars import DAY, Driven
from tests.test_page2_sight import Sized
from tests.test_page_browser import chrome
from tests.test_page_clock_browser import BACK, CASE, MADE_UP
from tests.test_page_files import contrast, read
from tests.test_page_stretch_browser import Stretched, at

UNKNOWN = "no application is known"
UNREAD = ("Which applications were in front could not be read. Load the page again to try it once "
          "more.")
LEFT_OUT = "Something was open here that is not recorded."
INBOX = MAIL[2][0]


def window(first, after, app, title=0):
    """A window as `front_day.windows` gives one, by two times of the 14th, with one of the titles
    of the application or with a title of its own."""
    return at(first), at(after), *app[:2], app[2][title] if isinstance(title, int) else title


def turns(first, *stays):
    """Windows that follow one another from a time of the 14th on, each for so many minutes."""
    found, start = [], at(first)
    for app, minutes in stays:
        found.append((start, start + minutes * 60, *app[:2], app[2][0]))
        start += minutes * 60
    return found


FRONTS = """
    /* What stands under each bar: null where it has no row, and else where the row lies, its blocks
       with their marks and the name in each, and the moment that it shows. A block and a mark are
       given by their class and by the moments at which they begin and end. */
    function fronts() {
      return Array.from(document.querySelectorAll("#bars .row")).map(function (row) {
        const one = row.querySelector(".front");
        if (!one) {
          return null;
        }
        const bar = row.querySelector(".bar");
        const [svg, above] = [one, bar].map(function (part) {
          return part.querySelector("svg").getBoundingClientRect();
        });
        const first = Number(bar.getAttribute("aria-valuemin"));
        const pixel = (Number(bar.getAttribute("aria-valuemax")) + 1 - first) / svg.width;
        const parts = Array.from(one.querySelectorAll("svg > rect")).map(function (rect) {
          const [x, wide, high] = ["x", "width", "height"].map(function (name) {
            return Number(rect.getAttribute(name));
          });
          return { is: rect.getAttribute("class"), from: first + x * pixel, high: high,
                   to: first + (x + wide) * pixel, x: x, wide: wide,
                   fill: rect.getAttribute("fill") };
        });
        const blocks = parts.filter(function (part) { return part.high > 10; });
        Array.from(one.querySelectorAll("text")).forEach(function (text) {
          const x = Number(text.getAttribute("x"));
          const block = blocks.filter(function (part) {
            return part.x <= x && x < part.x + part.wide;
          })[0];
          block.name = text.textContent;
          block.within = x + text.getComputedTextLength() <= block.x + block.wide;
        });
        const now = one.querySelector(".front-now");
        return {
          pixel: pixel, blocks: blocks, box: [svg.left, svg.right, svg.top], below: above.bottom,
          above: [above.left, above.right],
          marks: parts.filter(function (part) { return part.high <= 10; }),
          now: now.getAttribute("visibility") === "visible"
            ? first + parseFloat(now.getAttribute("x1")) / 100 * svg.width * pixel : null,
          aria: ["role", "aria-label", "aria-valuemin", "aria-valuemax", "aria-valuenow",
                 "aria-valuetext"].map(function (name) { return one.getAttribute(name); })
        };
      });
    }
    /* The applications of the chosen stretch, each as what its line says, whether it is open, and
       what is in it. Null where the panel has none. */
    function listing() {
      return !shows(byId("applications")) ? null
        : Array.from(byId("applications").children).map(function (item) {
          return [item.querySelector("summary").textContent,
                  item.querySelector("details").open,
                  Array.from(item.querySelectorAll("li")).map(function (one) {
                    return one.textContent.trim();
                  })];
        });
    }
    /* Open or close the application at a place in the list. */
    async function turned(number) {
      byId("applications").children[number].querySelector("summary").click();
      await sleep(100);
    }
    /* Have a stretch of a computer chosen as an address names it. */
    function named(first, last, client, more = "") {
      return opened("job=acme&view=timeline&from=" + at(first) + "&to=" + at(last) + "&clients=" +
        client + more);
    }
    function front(number) {
      return document.querySelectorAll("#bars .row")[number].querySelector(".front");
    }
    /* A pointer over the row at a moment, and what the line under the bars says then. */
    function rests(number, moment) {
      const one = front(number);
      pointer(one, "pointermove", place(one, moment), { buttons: 0 });
      return byId("under").textContent;
    }
    function under() {
      return [byId("under").textContent, byId("under").title];
    }
    /* What the browser writes for these times of the 14th by UTC. */
    function times() {
      return Object.fromEntries(Array.from(arguments).map(function (text) {
        return [text, writes(at(text), ZONE)];
      }));
    }
    const DAWN = at("0:00");
    function questioned() {
      return asked.splice(0).filter(function (one) { return one[0] === "front"; });
    }
    /* Have the next answer about the windows wait until the function that this gives is called. */
    function waits() {
      let answer = null;
      late.front = new Promise(function (resolve) { answer = resolve; });
      return function () {
        answer();
        return sleep(300);
      };
    }
    /* Have the server get windows of a computer: of each its two moments, its application with the
       name of that, and its title. */
    async function noted(key, windows) {
      const answer = await real.call(window, "/v1/owner/noted", {
        method: "POST", headers: { Authorization: "Bearer owner-token-for-tests" },
        body: JSON.stringify({ key: key, windows: windows })
      });
      if (!answer.ok) {
        throw new Error("the log was refused: " + await answer.text());
      }
    }
    let refuse = false;
    const answers = window.fetch;
    window.fetch = async function (address, more) {
      const answer = await answers.call(window, address, more);
      return refuse && String(address).indexOf("/front?") > 0
        ? new Response("{}", { status: 500 }) : answer;
    };
    """


class Noted(Stretched):
    """The computers of `Stretched`, and the logs that `LOGS` has for some of them."""

    BEGIN = Stretched.BEGIN + FRONTS
    LOGS = {}

    @classmethod
    def records(cls):
        super().records()
        for key, windows in cls.LOGS.items():
            cls.noted(key, windows)

    @classmethod
    def noted(cls, key, windows):
        cls.store.front.take(cls.who[key], front_day.files(windows))

    @classmethod
    def commanded(cls, handler, method, path, query):
        """The request of `noted` in the steps."""
        if path == "/v1/owner/noted":
            cls.noted(**handler._json())
            return 200, {}
        return super().commanded(handler, method, path, query)

    def near(self, row, found, *wanted):
        """That these parts of a row begin and end at these moments, to the pixel."""
        self.assertEqual(len(found), len(wanted), found)
        for one, (first, after) in zip(found, wanted):
            self.assertAlmostEqual(one["from"], first, delta=row["pixel"])
            # A pixel of the ground stands between two blocks.
            self.assertAlmostEqual(one["to"], after, delta=2 * row["pixel"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Rows(Noted):
    """The last hours. An hour of a row is wider than fifty pixels here, and a pixel is a minute."""

    LOGS = {
        "laptop": [
            window("1:00", "2:30", SHEET), window("2:30", "4:00", SHEET, 1),
            window("4:00", "5:00", CODE), window("5:00", "5:15", MAIL), window("5:15", "6:15", OUT),
            # Nothing is noted until 7:00.
            window("7:00", "7:10", OUT),
            window("7:10", "7:20", MAIL), window("7:20", "7:20:50", BROWSER),
            window("7:20:50", "7:30", MAIL, 1), window("7:30", "7:38", FILES),
            window("7:38", "7:43:45", MAIL),
            # Two windows of one application, of which neither can be seen alone. The one is in the
            # last file of a period and the other in the next one.
            window("7:43:45", "7:44:55", FILES), window("7:45:05", "7:46:15", FILES, 1),
            window("7:46:15", "8:00", MAIL), window("8:00", "8:00:40", OUT),
            window("8:00:40", "8:20", MAIL), window("8:20", "8:40", SHEET),
            # As between two files of the log.
            window("8:40:10", "9:00", SHEET, 1),
            window("9:30", "9:50", SHEET),
            window("9:50", "9:52:30", OUT),
            # Three alternate. Mail has the most of the first half and not the half of it, and so
            # has another one of the second.
            *turns("10:00", *((MAIL, 5), (CODE, 3), (SHEET, 4)) * 4,
                   *((CODE, 5), (MAIL, 3), (SHEET, 4)) * 4),
            # Less than a pixel with nothing beside it.
            window("12:30", "12:30:40", MAIL),
        ],
        # The two pairings overlap by eight seconds, in which the one that ends has another window.
        "before": [window("11:00", "12:00:02", BROWSER), window("12:00:02", "12:00:08", FILES)],
        "studio": [window("12:00", "12:30", MAIL), window("12:40", "12:50", MAIL)],
        "other": [window("6:00", "7:00", MAIL)],
    }

    STEPS = """
    await begun();
    await sleep(500);
    seen.rows = fronts();
    seen.names = all("#bars .computer");
    seen.order = Array.from(bar(LAPTOP).parentNode.children).map(function (one) {
      return one.className;
    });
    seen.keys = shows(byId("front-keys")) || !byId("front-keys").hidden;
    seen.times = times("2:30", "4:00", "5:15", "6:15", "6:40", "12:30", "12:30:40");

    seen.first = under();
    seen.pointer = { sheet: rests(LAPTOP, at("3:00")), full: under(),
                     out: rests(LAPTOP, at("5:40")), nothing: rests(LAPTOP, at("6:40")) };
    pointer(front(LAPTOP), "pointerleave", 0);
    seen.left = under();
    /* From the row to a bar without leaving the page, and back. */
    pointer(bar(LAPTOP), "pointermove", place(bar(LAPTOP), at("8:15")), { buttons: 0 });
    seen.bar = under();
    pointer(bar(LAPTOP), "pointerleave", 0);
    seen.back = rests(LAPTOP, at("3:00"));
    pointer(front(LAPTOP), "pointerleave", 0);

    async function clicks(number, moment) {
      const one = front(number);
      await after(function () { click(one, place(one, moment)); });
      return Object.assign(stretch(), { row: fronts()[number] });
    }
    seen.click = await clicks(LAPTOP, at("8:30"));
    seen.empty = await clicks(LAPTOP, at("6:40"));
    /* A pixel shows two windows where one begins. What is chosen is a moment of the one that the
       line names, wherever in the pixel the pointer is. */
    seen.edges = [];
    for (const text of ["2:30", "4:00", "5:00", "7:10", "7:30", "7:38", "8:20", "9:50"]) {
      const one = front(LAPTOP);
      const left = one.querySelector("svg").getBoundingClientRect().left;
      const pixel = left + Math.floor(place(one, at(text)) - left);
      for (const x of [pixel + 0.02, pixel + 0.98]) {
        pointer(one, "pointermove", x, { buttons: 0 });
        const says = byId("under").textContent;
        click(one, x);
        const long = fronts()[LAPTOP].pixel;
        const from = DAWN + Math.floor(x - left) * long;
        seen.edges.push([says, Number(words().at), from, from + long]);
      }
    }
    pointer(front(LAPTOP), "pointerleave", 0);
    await opened("job=acme&view=timeline&client=" + WHO.laptop + "&at=" + at("6:40"));

    async function press(sign, held) {
      const taken = key(sign, held);
      await sleep(400);
      return { taken: taken, at: Number(words().at), under: byId("under").textContent,
               client: words().client, place: document.activeElement === front(LAPTOP),
               now: fronts()[LAPTOP].now, value: front(LAPTOP).getAttribute("aria-valuetext") };
    }
    front(LAPTOP).focus();
    seen.pressed = {};
    seen.pressed.gap = await press("ArrowLeft");
    for (const [name, sign, held] of [["home", "Home"], ["still", "ArrowLeft"],
                                      ["next", "ArrowRight"], ["up", "ArrowUp"],
                                      ["down", "ArrowDown"],
                                      ["ten", "ArrowRight", { shiftKey: true }],
                                      ["end", "End"], ["over", "ArrowRight"],
                                      ["anew", "Enter"], ["space", " "],
                                      ["alt", "ArrowLeft", { altKey: true }],
                                      ["ctrl", "Home", { ctrlKey: true }],
                                      ["meta", "ArrowLeft", { metaKey: true }],
                                      ["other", "PageUp"]]) {
      asked.length = 0;
      seen.pressed[name] = await press(sign, held);
      seen.pressed[name].asked = asked.filter(function (one) { return one[0] === "frame"; }).length;
    }
    /* While the keyboard is there the pointer on a bar has the line. */
    pointer(bar(LAPTOP), "pointermove", place(bar(LAPTOP), at("8:15")), { buttons: 0 });
    seen["bar meanwhile"] = under();
    pointer(bar(LAPTOP), "pointerleave", 0);
    seen["keyboard again"] = under();
    document.activeElement.blur();
    await sleep(50);
    seen.blurred = under();
    front(STUDIO).focus();
    seen.elsewhere = await press("ArrowRight");
    /* The pairings of this computer overlap by eight seconds. */
    seen.overlap = [];
    for (const text of ["11:59:58", "12:00:04"]) {
      await opened("job=acme&view=timeline&client=" + WHO.studio + "&at=" + at(text));
      seen.overlap.push(front(STUDIO).getAttribute("aria-valuetext").split(", ").pop());
    }

    byId("bars").style.width = "300px";
    window.dispatchEvent(new Event("resize"));
    seen.narrow = fronts()[LAPTOP];
    byId("bars").style.width = "";

    /* The day before, about which no answer comes. It ends with the noon of the 14th. */
    late.front = new Promise(function () { });
    await opened("job=acme&view=timeline&day=2026-03-13");
    seen.before = fronts()[STUDIO];
    """

    def test_a_computer_that_has_a_log_has_a_row_under_its_bar_and_no_other_has_one(self):
        """The bar of a computer that was paired anew has the windows of both pairings, and of two
        computers of one name each has its own."""
        rows = self.seen["rows"]
        for name, wanted in zip(self.seen["names"], ("laptop", "studio", "twin", "twin")):
            self.assertTrue(name.startswith(wanted), name)
        self.assertEqual([row is not None for row in rows], [True, True, False, True])
        self.assertEqual(self.seen["order"], ["computer", "bar", "front-label", "front"])
        for row in filter(None, rows):
            self.assertEqual(row["box"][:2], row["above"], "as wide as the bar, and where it is")
            self.assertGreaterEqual(row["box"][2], row["below"])
        self.near(rows[1], rows[1]["blocks"], (at("11:00"), at("12:00")),
                  (at("12:00"), at("12:30")), (at("12:40"), at("12:50")))
        self.near(rows[3], rows[3]["blocks"], (at("6:00"), at("7:00")))
        self.assertTrue(self.seen["keys"], "the table of the keys has theirs")

    def test_each_run_of_one_application_is_a_block_whichever_of_its_windows_it_was(self):
        """A time that was left out is hatched where it can be seen, and one without a log is empty.
        The windows of two files of the log follow each other, although some seconds lie between
        them."""
        row = self.seen["rows"][0]
        self.near(row, row["blocks"], (at("1:00"), at("4:00")), (at("4:00"), at("5:00")),
                  (at("5:00"), at("5:15")), (at("5:15"), at("6:15")), (at("7:00"), at("7:10")),
                  (at("7:10"), at("8:20")), (at("8:20"), at("9:00")), (at("9:30"), at("9:50")),
                  (at("9:50"), at("9:52:30")), (at("10:00"), at("11:36")),
                  (at("12:30"), at("12:30:40")))
        self.assertEqual(row["blocks"][-1]["wide"], 2, "it is drawn as wide as it takes to see it")
        for one, other in ((0, 1), (1, 2), (2, 3), (4, 5), (5, 6)):
            one, other = row["blocks"][one], row["blocks"][other]
            self.assertEqual(other["x"] - one["x"] - one["wide"], 1, "the ground is between")
        kinds = [one["is"] for one in row["blocks"]]
        self.assertEqual([number for number, kind in enumerate(kinds) if kind == "out"], [3, 4, 8])
        for one in row["blocks"][:9]:
            self.assertRegex(one["is"], "^(out|shade[0-5])$")
            self.assertEqual(one["fill"], "url(#left-out-0)" if one["is"] == "out" else None)

    def test_a_time_in_which_several_alternate_has_no_name_of_one_of_them(self):
        """It is one block, whichever of them has the most of a part of it. There is no room for two
        names here."""
        several = self.seen["rows"][0]["blocks"][9]
        self.assertEqual(several["is"], "several")
        self.assertNotIn("name", several)

    def test_an_application_has_one_shade_on_every_computer(self):
        laptop, studio, _, twin = self.seen["rows"]
        sheet, code, mail, _, _, again, last = [one["is"] for one in laptop["blocks"][:7]]
        self.assertEqual((mail, sheet), (again, last))
        self.assertEqual({mail}, {studio["blocks"][1]["is"], twin["blocks"][0]["is"]})
        self.assertEqual(len({mail, sheet, code, studio["blocks"][0]["is"]}), 4,
                         "these four have not the same")

    def test_the_name_stands_in_its_block_where_it_has_room_or_else_its_last_words(self):
        sheet, code, mail, out, small, again = self.seen["rows"][0]["blocks"][:6]
        self.assertEqual(sheet["name"], "LibreOffice Calc")
        self.assertEqual(code["name"], "… Code")
        self.assertEqual(out["name"], "left out")
        self.assertEqual(again["name"], "Mail")
        for one in (mail, small):
            self.assertNotIn("name", one)
        for one in (sheet, code, out, again):
            self.assertTrue(one["within"], one)

    def test_a_look_into_another_application_is_a_mark_where_it_can_be_seen(self):
        """Eight minutes are, and fifty seconds are not two pixels wide. Two windows of one
        application that follow each other are one mark. Where several alternate each has its
        own."""
        row = self.seen["rows"][0]
        self.near(row, row["marks"][:2], (at("7:30"), at("7:38")), (at("7:43:45"), at("7:46:15")))
        self.assertEqual(len(row["marks"]), 2 + 24)

    def test_the_line_under_the_bars_says_name_title_and_times_of_what_is_under_the_pointer(self):
        seen, times = self.seen["pointer"], self.seen["times"]
        self.assertEqual(seen["sheet"], f"{times['2:30']['time']} to {times['4:00']['time']}, "
                                        "LibreOffice Calc: orders-march.ods")
        self.assertEqual(seen["full"], [seen["sheet"]] * 2, "and whole in the title of the line")
        self.assertEqual(seen["out"], f"{times['5:15']['time']} to {times['6:15']['time']}, "
                                      "left out")
        self.assertRegex(seen["nothing"], f"^{times['6:40']['minute'][:4]}.*, {UNKNOWN}$")

    def test_without_the_pointer_the_line_is_the_timelines_again(self):
        self.assertEqual(self.seen["left"], self.seen["first"])
        self.assertIn("meeting", self.seen["bar"][0])
        self.assertEqual(self.seen["back"], self.seen["pointer"]["sheet"])

    def test_a_click_chooses_the_moment_under_the_pointer(self):
        """Whose picture is shown then. In a time of which nothing is noted it is the moment too."""
        seen = self.seen["click"]
        self.assertAlmostEqual(int(seen["words"]["at"]), at("8:30"), delta=seen["row"]["pixel"])
        self.assertEqual(seen["words"]["client"], self.who["laptop"])
        self.assertAlmostEqual(seen["row"]["now"], int(seen["words"]["at"]), delta=1)
        empty = self.seen["empty"]
        self.assertAlmostEqual(int(empty["words"]["at"]), at("6:40"), delta=empty["row"]["pixel"])

    def test_the_line_names_the_window_that_has_most_of_the_pixel_and_a_click_chooses_it(self):
        """The moment that is chosen lies in that window, wherever in the pixel the pointer is."""
        windows = [(start, until, "left out" if name is None else f"{name}: {title}")
                   for start, until, _, name, title in self.LOGS["laptop"]]
        self.assertEqual(len(self.seen["edges"]), 16)
        for says, chosen, first, after in self.seen["edges"]:
            with self.subTest(line=says):
                start, until, most = max(windows, key=lambda one: min(one[1], after)
                                         - max(one[0], first))
                self.assertEqual(says.partition(", ")[2], most)
                self.assertTrue(start <= chosen < until, (start, chosen, until))

    def test_the_arrow_keys_go_from_window_to_window(self):
        """Also over a time of which nothing is noted, from which the one before is the one that
        lies before it. With Shift it is the tenth, or the last one there is."""
        pressed = self.seen["pressed"]
        for name, wanted in (("gap", "5:15"), ("home", "1:00"), ("still", "1:00"), ("next", "2:30"),
                             ("up", "4:00"), ("down", "2:30"), ("ten", "7:43:45"), ("end", "12:30"),
                             ("over", "12:30"), ("anew", "12:30"), ("space", "12:30")):
            with self.subTest(key=name):
                seen = pressed[name]
                self.assertEqual((seen["at"], seen["taken"], seen["place"]),
                                 (at(wanted), True, True))
                self.assertAlmostEqual(seen["now"], at(wanted), delta=1)
        self.assertEqual([pressed[name]["asked"] for name in ("still", "over", "anew", "space")],
                         [0, 0, 1, 1], "a picture is asked for where the moment is another one or "
                                       "is to be shown anew")

    def test_a_key_with_alt_ctrl_or_the_command_key_and_every_other_one_is_the_browsers(self):
        for name in ("alt", "ctrl", "meta", "other"):
            with self.subTest(key=name):
                seen = self.seen["pressed"][name]
                self.assertEqual((seen["at"], seen["taken"]), (at("12:30"), False))

    def test_the_line_and_a_reader_of_the_screen_tell_of_the_window_that_a_key_chose(self):
        times = self.seen["times"]
        says = (f"{times['2:30']['time']} to {times['4:00']['time']}, LibreOffice Calc: "
                "orders-march.ods")
        for name in ("next", "down"):
            self.assertEqual((self.seen["pressed"][name]["under"],
                              self.seen["pressed"][name]["value"]), (says, says))
        last = self.seen["pressed"]["space"]["under"]
        self.assertEqual(last, f"{times['12:30']['time']} to {times['12:30:40']['time']}, "
                               f"Mail: {INBOX}")
        self.assertEqual(self.seen["keyboard again"][0], last)
        self.assertIn("meeting", self.seen["bar meanwhile"][0])
        self.assertNotIn("Mail", self.seen["blurred"][0])
        role, label, first, end, now, says = self.seen["rows"][0]["aria"]
        self.assertEqual((role, label), ("slider", "The applications in front of laptop"))
        self.assertEqual((first, end), (str(DAY), str(DAY + 13 * HOUR - 1)))
        self.assertEqual((now, says), (first, "No moment is chosen."))

    def test_a_key_on_the_row_of_another_computer_begins_there(self):
        """With the first window, of the pairing that recorded it."""
        seen = self.seen["elsewhere"]
        self.assertEqual((seen["at"], seen["client"]), (at("11:00"), self.who["before"]))

    def test_where_two_pairings_of_a_computer_overlap_the_later_one_counts(self):
        """And stays whole, although the log of the other one ends within its first window."""
        self.assertEqual(self.seen["overlap"], [f"Firefox: {BROWSER[2][0]}", f"Mail: {INBOX}"])

    def test_a_row_is_drawn_anew_where_its_width_changes(self):
        """What had a name in the wide row may have none, and what is narrower than two pixels now
        is drawn no more."""
        row, before = self.seen["narrow"], self.seen["rows"][0]
        self.assertGreater(row["pixel"], 2 * before["pixel"])
        self.assertLess(len(row["marks"]), len(before["marks"]))
        self.assertEqual(row["blocks"][0].get("name"), "… Calc")
        self.near(row, row["blocks"][:1], (at("1:00"), at("4:00")))


    def test_until_the_answer_for_a_day_comes_it_has_no_window_of_another_day(self):
        """Of the last hours, which go on behind it, the row has those windows that lie in the
        day."""
        self.near(self.seen["before"], self.seen["before"]["blocks"], (at("11:00"), at("12:00")))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class RowsForWhoReadsOnly(Rows):
    READ_ONLY = True


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ADayAtWork(Noted, Sized):
    """Six hundred windows in nine hours, a third of them shorter than ten seconds, on the bar of
    the whole day."""

    WINDOW = (1440, 900)
    COUNT = 600
    SET = {}
    START = "job=acme&day=2026-03-14"

    STEPS = """
    await begun();
    await sleep(500);
    seen.row = fronts()[LAPTOP];
    seen.wide = [document.documentElement.scrollWidth, document.documentElement.clientWidth];
    seen.said = byId("unread").textContent;
    front(LAPTOP).focus();
    key("Home");
    seen.steps = [Number(words().at)];
    for (let number = 0; number < 40; number += 1) {
      key("ArrowRight");
      seen.steps.push(Number(words().at));
    }
    for (let number = 0; number < 40; number += 1) {
      key("ArrowLeft");
    }
    seen.steps.push(Number(words().at));
    await opened("job=acme&view=timeline&day=2026-03-14&from=" + /*DAY*/ + "&to=" +
      (/*DAY*/ + 24 * 3600) + "&clients=" + WHO.laptop);
    /* The picture of the last key is here by then. */
    await sleep(1000);
    seen.closed = byId("picture").getAttribute("width");
    for (const one of byId("applications").children) {
      one.querySelector("summary").click();
    }
    await sleep(300);
    seen.list = listing().map(function (one) { return [one[0], one[2].length]; });
    seen.fits = [byId("picture").getAttribute("width")];
    window.dispatchEvent(new Event("resize"));
    seen.fits.push(byId("picture").getAttribute("width"));
    byId("applications").querySelectorAll("button")[2].click();
    seen.led = Number(words().at);
    seen.frames = Array.from(byId("applications").querySelectorAll("details ul")).map(
      function (one) { return one.getBoundingClientRect().height; });
    seen.wide.push(document.documentElement.scrollWidth);
    """

    @classmethod
    def records(cls):
        super().records()
        cls.windows = front_day.windows(DAY, cls.COUNT)
        cls.noted("laptop", cls.windows)
        cls.answered = cls.store.front.between([cls.who["laptop"]], DAY, DAY + 24 * HOUR)

    def shares(self, block):
        """How much of the time of a block each application had, the most first."""
        found = {}
        for start, until, _, name, _ in self.windows:
            seconds = min(until, block["to"]) - max(start, block["from"])
            if seconds > 0:
                found[name] = found.get(name, 0) + seconds / (block["to"] - block["from"])
        return dict(sorted(found.items(), key=lambda one: -one[1]))

    def test_nothing_is_drawn_that_is_narrower_than_two_pixels(self):
        for one in self.seen["row"]["blocks"] + self.seen["row"]["marks"]:
            self.assertGreaterEqual(one["wide"], 2, one)

    def test_the_day_is_drawn_in_its_parts_and_not_in_its_windows(self):
        """It has nine of them, and a few more blocks where somebody stayed longer with something
        else."""
        blocks = self.seen["row"]["blocks"]
        self.assertTrue(9 <= len(blocks) <= 16, len(blocks))
        for one, other in zip(blocks, blocks[1:]):
            self.assertLessEqual(one["x"] + one["wide"], other["x"], "they lie beside each other")
        for first, after, names, _ in front_day.PARTS[1:]:
            middle = DAY + (first + after) / 2 * HOUR
            (one,) = [block for block in blocks if block["from"] <= middle < block["to"]]
            self.assertGreater(min(one["to"], DAY + after * HOUR) - max(one["from"], DAY + first
                                                                        * HOUR),
                               (after - first) * HOUR / 2, "it has most of the part")
            with self.subTest(part=names[0][1], block=one):
                if names == (OUT,):
                    self.assertEqual(one["is"], "out")
                elif len(set(names)) == len(names):
                    self.assertEqual(one["is"], "several")
                else:
                    self.assertEqual(next(iter(self.shares(one))), names[0][1])
                    self.assertRegex(one["is"], "^shade")

    def test_a_name_stands_only_over_a_time_of_which_its_application_had_the_half(self):
        """The names over a time in which several alternate are of those with the most time in it,
        and never one alone."""
        named = 0
        for one in self.seen["row"]["blocks"]:
            shares = self.shares(one)
            with self.subTest(block=one):
                if one["is"].startswith("shade"):
                    name, share = next(iter(shares.items()))
                    self.assertGreater(share, 0.48)     # the ends are known to the pixel alone
                    if "name" in one:
                        self.assertTrue(name.endswith(one["name"].removeprefix("… ")))
                        named += 1
                elif "name" in one and one["is"] == "several":
                    names = one["name"].split(", ")
                    self.assertGreater(len(names), 1)
                    self.assertLess(max(share for name, share in shares.items()), 0.52)
                    self.assertLessEqual(set(names), set(shares))
                self.assertTrue(one.get("within", True))
        self.assertGreaterEqual(named, self.NAMED)

    NAMED = 3

    def test_the_keys_go_through_the_windows_one_by_one_and_back(self):
        """A moment is a full second, and a window comes to the front between two of them."""
        came = [start for start, _, *app in self.windows[:41]]
        wanted = [math.ceil(start) for start, one, before in
                  zip(came, self.windows, [None, *self.windows]) if
                  before is None or one[2:] != before[2:]]
        self.assertGreater(len(wanted), 20)
        self.assertEqual(self.seen["steps"][:len(wanted)], wanted)
        self.assertEqual(self.seen["steps"][-1], wanted[0])

    def test_the_applications_of_the_whole_day_are_those_that_the_command_names(self):
        """Each with all of its windows, which move in a frame of their own where they are many."""
        named = [re.split(r"  +", line.strip()) for line in front_cli._applications(self.answered)]
        self.assertEqual([says for says, *_ in self.seen["list"]],
                         [f"{name} {lasting.replace(' h 0 min', ' h')}, "
                          f"{often.removeprefix('in front ')}" for name, lasting, often in named])
        titles = Counter(one["name"] or "left out" for one in self.answered)
        self.assertEqual([many for _, many in self.seen["list"]],
                         [titles[name] for name, *_ in named])
        self.assertLessEqual(max(self.seen["frames"]), 14 * 16 + 1)
        first = [one for one in self.answered if (one["name"] or "left out") == named[0][0]]
        self.assertEqual(self.seen["led"], math.ceil(first[2]["start"]))
        self.assertEqual(*self.seen["fits"], "the picture is as large as what is above leaves it")
        if self.WINDOW[0] > 992:
            self.assertNotEqual(self.seen["closed"], self.seen["fits"][0], "it was another one")

    def test_the_page_is_no_wider_than_its_window(self):
        self.assertEqual(len(set(self.seen["wide"])), 1)
        self.assertEqual(self.seen["said"], "")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ARestlessDay(ADayAtWork):
    COUNT = 3000


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ADayOnANarrowScreen(ADayAtWork):
    """A pixel is four minutes here, and no part of the day has room for its name."""

    WINDOW = (500, 900)
    NAMED = 0


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Asks(Noted):
    """When the page asks for the windows. The 13th by the clock of the job, which goes on until
    noon of the 14th by UTC, has a log. On the 14th a computer recorded and has none, and on the
    12th none recorded."""

    BUDGET = 300_000
    LOGS = {"laptop": [window("0:10", "0:40", SHEET), window("0:50", "1:20", SHEET),
                       window("8:00", "8:30", MAIL),
                       window("8:30", "9:00", SHEET)]}

    STEPS = """
    function on(day) {
      return opened("job=acme&view=timeline&day=" + day);
    }
    await begun();
    await sleep(500);
    seen.opened = questioned();
    seen.shown = fronts()[LAPTOP].blocks.length;
    /* The bars of the last hours are drawn anew when a recording came in. */
    front(LAPTOP).focus();
    rests(LAPTOP, at("8:15"));
    await record("9:00", "9:20");
    await sleep(60000);
    seen.again = questioned();
    seen.kept = [fronts()[LAPTOP].blocks.length, document.activeElement === front(LAPTOP),
                 document.querySelectorAll(".front").length];
    seen.under = byId("under").textContent;
    /* The keyboard has left the row. */
    document.activeElement.blur();
    await record("9:20", "9:30");
    await sleep(60000);
    seen["let go"] = [questioned().length, document.activeElement === document.body];
    /* An hour later the last hours begin an hour later. Until the answer comes the row has what is
       known of them. The moment that was chosen in the hour before is on it no more. */
    await opened("job=acme&view=timeline&client=" + WHO.laptop + "&at=" + at("0:20"));
    seen.early = fronts()[LAPTOP].now;
    /* A stretch in the first of these hours, five minutes shorter than it was chosen. */
    await named("0:20", "0:40", WHO.laptop, "&client=" + WHO.laptop + "&at=" + at("0:20"));
    for (let number = 0; number < 5; number += 1) {
      key("]");
    }
    questioned();
    seen.grown = [listing()];
    now(at("13:05"));
    let answer = waits();
    await sleep(60000);
    seen.moved = [fronts()[LAPTOP], questioned()];
    late = {};
    await answer();
    seen.moved.push(fronts()[LAPTOP].blocks.length);
    seen.grown.push(listing(), questioned().length);
    for (let number = 0; number < 5; number += 1) {
      key("[");
    }
    await sleep(500);
    seen.grown.push(listing(), questioned());
    byId("close").click();
    /* A day without a log, one with a log, the first again, and one without a recording. */
    seen.days = [];
    for (const day of ["2026-03-14", "2026-03-13", "2026-03-14", "2026-03-12"]) {
      await on(day);
      seen.days.push([questioned(), fronts().filter(Boolean).length, byId("unread").textContent]);
    }
    /* The answer for a day that is no longer shown comes last. Before it does, the day has none of
       another day's windows. */
    await on("2026-03-13");
    answer = waits();
    await on("2026-03-14");
    seen.meanwhile = fronts().filter(Boolean).length;
    late = {};
    await on("2026-03-13");
    await answer();
    seen.late = fronts().filter(Boolean).length;
    /* One that comes once the view was left, and the way back. */
    await on("2026-03-14");
    answer = waits();
    await on("2026-03-13");
    await chosen("Tasks");
    late = {};
    await answer();
    questioned();
    await chosen("Timeline");
    seen.back = [questioned().length, fronts()[0].blocks.length, byId("unread").textContent];

    /* A request that fails. */
    await on("2026-03-14");
    refuse = true;
    seen.refused = await on("2026-03-13");
    seen.refused.unread = [byId("unread").textContent, shows(byId("unread"))];
    seen.refused.rows = fronts().map(Boolean);
    seen.refused.stretches = day().stretches.length;
    seen.refused.moment = byId("moment").textContent;
    questioned();
    await named("8:00", "9:00", WHO.laptop, "&day=2026-03-13");
    seen.refused.list = [listing(), shows(byId("stretch")), questioned().length];
    refuse = false;
    await on("2026-03-12");
    await on("2026-03-13");
    seen.after = [byId("unread").textContent, fronts().filter(Boolean).length];

    /* Another job, which has no log. */
    questioned();
    await job("globex");
    seen.other = [questioned(), document.querySelectorAll(".front").length];
    """

    def range(self, first, last):
        return ["front", {"start": str(first), "end": str(last)}]

    def test_the_windows_are_asked_for_once_with_the_range_that_is_shown(self):
        self.assertEqual(self.seen["opened"], [self.range(DAY, DAY + 13 * HOUR)])
        self.assertEqual(self.seen["shown"], 4)

    def test_the_last_hours_ask_again_when_their_bars_are_drawn_anew(self):
        """The row stays meanwhile, and the keyboard's place on it. What was under the pointer goes
        with the drawing, and the line says what it says without the pointer."""
        self.assertEqual(self.seen["again"], self.seen["opened"])
        self.assertEqual(self.seen["kept"], [4, True, 1])
        self.assertTrue(self.seen["under"].startswith("To see the screen, "), self.seen["under"])
        self.assertEqual(self.seen["let go"], [1, True], "it does not take the place back")

    def test_the_last_hours_go_on_with_what_is_known_of_them_until_the_answer_comes(self):
        row, asked, then = self.seen["moved"]
        self.assertAlmostEqual(self.seen["early"], at("0:20"), delta=1)
        self.assertEqual(asked, [self.range(at("0:25"), DAY + 14 * HOUR)])
        self.near(row, row["blocks"], (at("1:00"), at("1:20")), (at("8:00"), at("8:30")),
                  (at("8:30"), at("9:00")))
        self.assertIsNone(row["now"], "the chosen moment lies before the first one")
        self.assertEqual(then, 3)

    def test_a_stretch_that_grows_past_what_is_known_is_asked_about(self):
        """One that lies before the last hours by now has its windows with theirs."""
        before, then, more, grown, asked = self.seen["grown"]
        short, long = ([[f"LibreOffice Calc {many} min, once", False, []]] for many in (15, 20))
        self.assertEqual((before, then, more), (short, short, 0))
        self.assertEqual(grown, long)
        self.assertEqual(asked[-1], self.range(at("0:20"), DAY + 14 * HOUR))

    def test_each_day_that_is_opened_asks_once_also_where_it_has_no_log(self):
        """A day without a bar has no place for a row, and is not asked about."""
        noon = DAY + 12 * HOUR      # midnight of the job
        with_none = [[self.range(noon, noon + 24 * HOUR)], 0, ""]
        self.assertEqual(self.seen["days"], [
            with_none, [[self.range(noon - 24 * HOUR, noon)], 1, ""], with_none, [[], 0, ""]])

    def test_an_answer_for_a_day_that_is_no_longer_shown_is_dropped(self):
        self.assertEqual((self.seen["meanwhile"], self.seen["late"]), (0, 1))

    def test_a_view_that_was_left_before_the_answer_came_asks_again(self):
        self.assertEqual(self.seen["back"], [1, 4, ""])

    def test_where_the_request_fails_one_sentence_says_so_and_the_timeline_is_whole(self):
        seen = self.seen["refused"]
        self.assertEqual(seen["unread"], [UNREAD, True])
        self.assertEqual((seen["said"], set(seen["rows"])), ("", {False}))
        self.assertEqual(seen["list"], [None, True, 0], "a stretch does not ask once more")
        self.assertGreater(seen["stretches"], 0)
        self.assertTrue(seen["moment"].startswith("laptop, ") or
                        seen["moment"].startswith("studio, "), seen["moment"])
        self.assertEqual(self.seen["after"], ["", 1])

    def test_another_job_has_no_row_of_this_one(self):
        self.assertEqual(self.seen["other"][1], 0)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ALogThatChanges(Noted):
    """A row on which the pointer rests while another answer comes, and one that has nothing but a
    window that holds no full second: it was left when the first one began."""

    BUDGET = 200_000
    LOGS = {"laptop": [window("8:00", "8:10", MAIL), window("8:10", "8:20", SHEET)],
            "studio": [(at("12:10") + 0.2, at("12:10") + 1, None, None, None)]}
    STEPS = """
    await begun();
    await sleep(500);
    /* A recording comes in. Its bars have what was known until the answer comes, by which a part of
       that was left out. */
    const sheet = ["calc", "LibreOffice Calc", "orders-march.ods"];
    await noted("laptop", [[at("8:10"), at("8:13"), ...sheet],
                           [at("8:13"), at("8:17"), null, null, null],
                           [at("8:17"), at("8:20"), ...sheet]]);
    await record("9:00", "9:20");
    const answer = waits();
    await sleep(60000);
    seen.rests = [rests(LAPTOP, at("8:15"))];
    late = {};
    await answer();
    seen.rests.push(byId("under").textContent, byId("under").title);
    seen.times = times("8:10", "8:13", "8:17", "8:20", "12:10", "12:10:01");
    pointer(front(LAPTOP), "pointerleave", 0);

    async function chooses(act) {
      await after(act);
      return Number(words().at);
    }
    async function keys() {
      const found = {};
      for (const sign of ["Home", "End", "ArrowLeft", "ArrowRight", "Enter", " "]) {
        front(STUDIO).focus();
        found[sign] = [key(sign), await chooses(function () { })];
      }
      return found;
    }
    /* With the chosen moment on another row and on this one. */
    await opened("job=acme&view=timeline&client=" + WHO.laptop + "&at=" + at("8:05"));
    seen.elsewhere = await keys();
    await opened("job=acme&view=timeline&client=" + WHO.studio + "&at=" + at("12:05"));
    seen.here = await keys();
    /* The pixel that shows the window, at both of its ends. */
    seen.clicks = [];
    const mark = front(STUDIO);
    const left = mark.querySelector("svg").getBoundingClientRect().left;
    const pixel = left + Math.floor(place(mark, at("12:10") + 0.5) - left);
    for (const x of [pixel + 0.02, pixel + 0.98]) {
      pointer(mark, "pointermove", x, { buttons: 0 });
      const says = byId("under").textContent;
      seen.clicks.push([says, await chooses(function () { click(mark, x); }),
                        DAWN + (x - left) * fronts()[STUDIO].pixel]);
    }
    pointer(mark, "pointerleave", 0);
    /* Its time in the list of a stretch. */
    await named("12:05", "12:20", WHO.studio, "&client=" + WHO.studio + "&at=" + at("12:05"));
    await turned(0);
    const time = byId("applications").querySelector(".when");
    seen.list = [listing(), time.disabled, await chooses(function () { time.click(); })];
    """

    def test_the_line_says_what_is_under_the_pointer_by_the_newest_answer(self):
        """A title that was taken out of the log does not stay on the page."""
        times = {text: said["time"] for text, said in self.seen["times"].items()}
        before, then, title = self.seen["rests"]
        self.assertEqual(before, f"{times['8:10']} to {times['8:20']}, LibreOffice Calc: "
                                 "north-shelves-count.ods")
        self.assertEqual((then, title), (f"{times['8:13']} to {times['8:17']}, left out",) * 2)

    def test_a_key_passes_over_a_window_that_holds_no_full_second(self):
        """Where there is no other one it leads nowhere. The two that show the chosen moment anew
        have none on this row where another one has it."""
        signs = ("Home", "End", "ArrowLeft", "ArrowRight", "Enter", " ")
        for seen, stays in (("elsewhere", at("8:05")), ("here", at("12:05"))):
            self.assertEqual(self.seen[seen], {sign: [True, stays] for sign in signs}, seen)

    def test_a_click_on_it_chooses_the_moment_under_the_pointer(self):
        """As where nothing is noted. The line names the window all the same."""
        for says, chosen, moment in self.seen["clicks"]:
            self.assertEqual(says, f"{self.its_times()}, left out")
            self.assertAlmostEqual(chosen, math.floor(moment), delta=1)

    def test_its_time_in_the_list_leads_nowhere(self):
        self.assertEqual(self.seen["list"], [
            [["left out 1 s, once", True, [self.its_times()]]], True, at("12:05")])

    def its_times(self):
        return " to ".join(self.seen["times"][text]["time"] for text in ("12:10", "12:10:01"))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class WithoutALog(Noted):
    """A server that has no log of any computer, as every one is until a computer sends one."""

    BUDGET = 500_000
    STEPS = """
    await begun();
    await sleep(500);
    seen.opened = questioned();
    for (const [from, to] of [["9:00", "9:20"], ["9:20", "9:40"]]) {
      await record(from, to);
      await sleep(60000);
    }
    seen.stretches = day().stretches[0];
    seen.meanwhile = questioned();
    await after(function () { byId("earlier").click(); });
    seen.before = questioned().length;
    await pressed("last");
    seen.last = questioned().length;
    await chosen("Tasks");
    await chosen("Timeline");
    seen.back = questioned().length;
    now(at("13:05"));
    await sleep(60000);
    seen.later = questioned().length;
    /* A stretch of the range, and one that an address names and that goes on over midnight. */
    await named("8:10", "8:40", WHO.laptop);
    seen.stretch = [questioned().length, listing(), shows(byId("stretch"))];
    await named("11:50", "12:10", WHO.before + "," + WHO.studio, "&day=2026-03-13");
    seen.midnight = [questioned().length, listing(), shows(byId("stretch"))];
    await opened("job=acme&view=timeline");
    seen.page = [document.querySelectorAll(".front, .front-label").length,
                 byId("front-keys").hidden, shows(byId("unread")), shows(byId("in-front"))];
    pointer(bar(LAPTOP), "pointermove", place(bar(LAPTOP), at("8:15")), { buttons: 0 });
    seen.under = byId("under").textContent;
    pointer(bar(LAPTOP), "pointerleave", 0);
    /* The first log comes, with a recording. */
    questioned();
    await noted("laptop", [[at("8:10"), at("8:20"), "mail", "Mail", "Inbox"]]);
    await sleep(60000);
    seen.come = [[questioned().length, fronts().filter(Boolean).length]];
    await record("9:40", "9:50");
    await sleep(60000);
    seen.come.push([questioned().length, fronts().filter(Boolean).length]);
    """

    def test_it_is_asked_whenever_the_bars_are_drawn_and_nothing_is_shown_of_it(self):
        self.assertEqual(len(self.seen["opened"]), 1)
        self.assertEqual(self.seen["stretches"][1], 100 * 60, "the bars were drawn anew meanwhile")
        self.assertEqual(self.seen["meanwhile"], self.seen["opened"] * 2)
        self.assertEqual([self.seen[name] for name in ("before", "last", "back", "later")], [1] * 4,
                         "another day, the last hours again, the view again, and an hour later")
        self.assertEqual(self.seen["page"], [0, True, False, False])

    def test_the_first_log_is_shown_when_the_bars_are_drawn_anew(self):
        """They are when the server has something new of the time that is shown."""
        self.assertEqual(self.seen["come"], [[0, 0], [1, 1]])

    def test_a_chosen_stretch_has_no_list_and_is_not_asked_about_on_its_own(self):
        """One that goes on behind its day is asked about together with that day."""
        self.assertEqual(self.seen["stretch"], [0, None, True])
        self.assertEqual(self.seen["midnight"], [1, None, True])
        self.assertIn("meeting", self.seen["under"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class ADayThatTheClockCuts(Noted):
    """A day on which the clock is put back at 3:00, by which a window was in front that whole time.
    The day has 25 hours, and the hour from 2:00 to 3:00 comes twice."""

    NOW = BACK.begins + 30 * HOUR
    BEGIN = Noted.BEGIN.replace("    let refuse", MADE_UP + "    let refuse", 1)
    STEPS = """
    made = function (moment) {
      return moment < /*CHANGE*/ ? /*BEFORE*/ : /*AFTER*/;
    };
    await begun();
    await opened("job=acme&view=timeline&day=" + /*ON*/);
    seen.row = fronts()[0];
    seen.asked = questioned().slice(-1);
    seen.under = rests(0, /*CHANGE*/);
    await opened("job=acme&view=timeline&day=" + /*ON*/ + "&from=" + (/*CHANGE*/ - 1800) + "&to=" +
      (/*CHANGE*/ + 5400) + "&clients=" + WHO.night);
    await turned(0);
    await turned(1);
    seen.list = listing();
    """

    @classmethod
    def given(cls):
        return {**super().given(), "CHANGE": BACK.change, "BEFORE": BACK.before,
                "AFTER": BACK.after, "ON": BACK.day}

    @classmethod
    def records(cls):
        super().records()
        cls.paired("night", "a night", "0d0d0d")
        begins = cls.first = BACK.change - 1800
        cls.last = BACK.change + 1800
        cls.recorded("night", *(f"{(moment - DAY) // HOUR}:{(moment - DAY) % HOUR // 60:02}"
                                for moment in (begins, cls.last)))
        cls.noted("night", [(cls.first, cls.last, *SHEET[:2], SHEET[2][0]),
                            (cls.last, BACK.ends + 600, *MAIL[:2], INBOX)])

    def test_the_row_goes_by_the_seconds_of_the_day_as_the_bar_does(self):
        row = self.seen["row"]
        self.assertEqual(BACK.ends - BACK.begins, 25 * HOUR)
        self.assertEqual(self.seen["asked"], [["front", {"start": str(BACK.begins),
                                                         "end": str(BACK.ends)}]])
        self.near(row, row["blocks"], (self.first, self.last), (self.last, BACK.ends))

    def test_a_time_that_comes_twice_has_its_offset_behind_it(self):
        moment = r"\S+( [AP]M)? \+\d\d:\d\d"
        self.assertRegex(self.seen["under"], f"^{moment} to {moment}, LibreOffice Calc")
        self.assertRegex(self.seen["list"][0][2][0], f"^{moment} to {moment} {SHEET[2][0]}$")

    def test_how_long_something_was_in_front_goes_by_the_seconds_that_passed(self):
        self.assertEqual([says for says, *_ in self.seen["list"]],
                         ["LibreOffice Calc 1 h, once", "Mail 1 h, once"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Applications(Noted):
    """The applications of a chosen stretch, in its panel."""

    LOGS = {
        "laptop": [
            # From the day before.
            (at("0:00") - 900, at("0:20"), *EDITOR[:2], EDITOR[2][0]),
            window("1:00", "3:30", CODE), window("3:30", "4:30", BROWSER),
            (at("4:30"), at("4:30") + 0.3, *FILES[:2], FILES[2][0]),
            window("8:00", "8:20", SHEET), window("8:20", "8:21", MAIL),
            window("8:21", "8:30", SHEET, 1), window("8:30", "8:31", OUT),
            window("8:31", "8:35", MAIL, None),
            # Nothing is noted until 8:40.
            window("8:40", "8:40:20", BROWSER), window("8:40:20", "8:45", MAIL),
            # As between two files of the log.
            window("8:45:05", "8:50", MAIL, 1), window("8:50", "9:10", SHEET),
        ],
        "before": [window("11:00", "11:58", BROWSER), window("11:58", "12:00:02", FILES)],
        "studio": [window("12:00", "12:30", MAIL)],
    }

    STEPS = """
    await begun();
    await sleep(500);
    seen.none = listing();
    questioned();
    await named("8:10", "9:00", WHO.laptop);
    seen.list = listing();
    await turned(1);
    seen.open = listing();
    seen.times = times("8:20", "8:21", "8:31", "8:35", "8:40:20", "8:45", "8:45:05", "8:50", "8:52",
                       "9:00", "11:50", "11:58", "12:00", "12:10");
    /* A time in it. */
    const time = byId("applications").children[1].querySelectorAll("button")[2];
    await after(function () { time.click(); });
    seen.led = Object.assign(stretch(), { window: byId("in-front").textContent });

    /* The stretch is trimmed meanwhile, with the keyboard's place on a time and on a line. */
    const mail = byId("applications").children[1];
    mail.querySelector("ul").scrollTop = 1;
    time.focus();
    for (let number = 0; number < 8; number += 1) {
      key("{");
    }
    seen.trimmed = [listing(), document.activeElement === time, mail.isConnected];
    byId("applications").children[0].querySelector("summary").focus();
    key("{");
    seen.trimmed.push(listing().map(function (one) { return one.slice(0, 2); }),
                      document.activeElement.textContent);
    await turned(1);
    seen.closed = listing()[1].slice(0, 2);

    seen.hours = (await named("0:30", "5:00", WHO.laptop), listing());
    /* A stretch that begins before the range, whose windows are half known when it is chosen. */
    let answer = null;
    late.front = new Promise(function (resolve) { answer = resolve; });
    questioned();
    await opened("job=acme&view=timeline&from=" + (at("0:00") - 600) + "&to=" + at("0:10") +
      "&clients=" + WHO.laptop);
    seen.half = [listing(), shows(byId("stretch"))];
    late = {};
    answer();
    await sleep(300);
    seen.whole = [listing(), questioned()];
    await opened("job=acme&view=timeline");
    questioned();
    seen.gap = (await named("8:35", "8:40", WHO.laptop), listing());
    seen.unknown = (await named("6:10", "6:20", WHO.twin), listing());
    seen.overlap = (await named("12:00", "12:10", WHO.studio), listing());
    seen.within = (await named("11:50", "12:00:01", WHO.before + "," + WHO.studio), listing());
    byId("close").click();
    seen.taken = [listing(), shows(byId("stretch"))];
    seen.asked = questioned().length;

    /* The day by the clock of the job ends at noon, and the stretch behind it. */
    await named("11:50", "12:10", WHO.before + "," + WHO.studio, "&day=2026-03-13");
    await turned(0);
    await turned(1);
    seen.midnight = [listing(), questioned(), byId("stretched").textContent];
    seen.behind = new Intl.DateTimeFormat(undefined, { weekday: "short", month: "short",
      day: "numeric", timeZone: ZONE }).format(at("12:00") * 1000);
    await after(function () {
      byId("applications").children[0].querySelector("button").click();
    });
    seen["led behind"] = stretch().words;
    """

    LIST = [["LibreOffice Calc 29 min, 3 times", False, []], ["Mail 15 min, 3 times", False, []],
            ["Firefox 20 s, once", False, []], ["left out 1 min, once", False, []]]

    def span(self, first, after):
        return " to ".join(self.seen["times"][text]["time"] for text in (first, after))

    def test_the_panel_lists_the_applications_with_how_long_and_how_often_the_longest_first(self):
        """And what was left out at the end. One came to the front once for as long as its windows
        follow each other, whichever of them it was. Only what lies in the stretch counts."""
        self.assertIsNone(self.seen["none"], "without a stretch there is no list")
        self.assertEqual(self.seen["list"], self.LIST)
        self.assertEqual([says for says, *_ in self.seen["hours"]],
                         ["Visual Studio Code 2 h 30 min, once", "Firefox 1 h, once",
                          "Files 1 s, once"])

    def test_each_opens_to_its_windows_with_their_times_and_titles(self):
        mail = ["Mail 15 min, 3 times", True, [
            f"{self.span('8:20', '8:21')} {INBOX}", self.span("8:31", "8:35"),
            f"{self.span('8:40:20', '8:45')} {INBOX}",
            f"{self.span('8:45:05', '8:50')} {MAIL[2][1]}"]]
        self.assertEqual(self.seen["open"], [self.LIST[0], mail, *self.LIST[2:]])

    def test_a_time_leads_to_its_moment_and_the_stretch_stays(self):
        seen = self.seen["led"]
        self.assertEqual((seen["words"]["at"], seen["words"]["client"]),
                         (str(at("8:40:20")), self.who["laptop"]))
        self.assertEqual((seen["words"]["from"], seen["words"]["to"]),
                         (str(at("8:10")), str(at("9:00"))))
        self.assertEqual(seen["window"], f"Mail: {INBOX}")

    def test_what_is_open_and_the_keyboards_place_stay_while_the_stretch_is_trimmed(self):
        """Eight minutes shorter it has no more of the last window than two minutes."""
        found, place, same, then, line = self.seen["trimmed"]
        self.assertEqual([one[:2] for one in found],
                         [["LibreOffice Calc 21 min, 3 times", False],
                          ["Mail 15 min, 3 times", True], *(one[:2] for one in self.LIST[2:])])
        self.assertEqual((place, same), (True, True))
        self.assertEqual(then[0], ["LibreOffice Calc 20 min, 3 times", False])
        self.assertEqual(line, "LibreOffice Calc 20 min, 3 times")
        self.assertEqual(self.seen["closed"], ["Mail 15 min, 3 times", False])

    def test_a_stretch_of_which_nothing_is_noted_has_no_list(self):
        self.assertEqual([self.seen[name] for name in ("gap", "unknown")], [None, None])
        self.assertEqual(self.seen["taken"], [None, False])

    def test_until_all_the_windows_of_a_stretch_are_here_it_has_no_list(self):
        """A part of them would make a list that is wrong. They are asked for with the day in which
        the stretch begins, and once."""
        self.assertEqual(self.seen["half"], [None, True])
        found, asked = self.seen["whole"]
        self.assertEqual(found, [["Text Editor 20 min, once", False, []]])
        self.assertEqual(asked, [["front", {"start": str(at("12:00") - 24 * HOUR),
                                            "end": str(at("12:00"))}]])

    def test_a_window_that_another_pairing_has_taken_the_place_of_is_not_in_the_list(self):
        """The log of the pairing that ended goes on for two seconds of this stretch. So it is also
        where a stretch ends within these."""
        self.assertEqual(self.seen["overlap"], [["Mail 10 min, once", False, []]])
        self.assertEqual(self.seen["within"], [
            ["Firefox 8 min, once", False, []], ["Files 2 min, once", False, []],
            ["Mail 1 s, once", False, []]])

    def test_the_windows_of_a_stretch_in_the_range_are_known_and_not_asked_for(self):
        self.assertEqual(self.seen["asked"], 0)

    def test_a_stretch_over_midnight_has_its_windows_of_both_days(self):
        """They are asked for with those of the day that is shown, in one request. A time behind
        that day has its date."""
        found, asked, line = self.seen["midnight"]
        times, day = self.seen["times"], self.seen["behind"]
        self.assertTrue(line.startswith("studio, "), line)
        self.assertEqual(asked, [["front", {"start": str(at("12:00") - 24 * HOUR),
                                            "end": str(at("12:10"))}]])
        self.assertEqual(found, [
            ["Mail 10 min, once", True, [f"{day}, {self.span('12:00', '12:10')} {INBOX}"]],
            ["Firefox 8 min, once", True, [f"{self.span('11:50', '11:58')} {BROWSER[2][0]}"]],
            ["Files 2 min, once", False, []]])
        self.assertEqual((self.seen["led behind"]["at"], self.seen["led behind"]["client"]),
                         (str(at("12:00")), self.who["studio"]))
        self.assertEqual(times["12:00"]["time"] in found[0][2][0], True)


LONG = ("<b>\"bold\"</b> & 'quoted' <img src=x onerror=\"document.title=1\"> "
        + "abcdefghij" * 40)[:300]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Moments(Noted, Sized):
    """The window of the chosen moment, under the moment itself. In a low, wide window the two share
    the line of the heading."""

    WINDOW = (1440, 900)
    BESIDE = True
    LOGS = {"laptop": [window("8:00", "8:10", MAIL), window("8:10", "8:20", OUT),
                       window("8:20", "8:30", BROWSER, LONG),
                       # Nothing is noted until 8:40.
                       window("8:40", "8:50", CALL, None)]}
    STEPS = """
    function moment() {
      const [one, said, screen] = ["in-front", "moment", "screen"].map(function (name) {
        return byId(name).getBoundingClientRect();
      });
      const text = document.createRange();
      text.selectNodeContents(byId("moment"));
      const ends = text.getBoundingClientRect();
      return { says: byId("in-front").textContent, title: byId("in-front").title,
               shown: shows(byId("in-front")), high: one.height, picture: screen.top + scrollY,
               beside: one.left >= said.right && Math.abs(one.top - said.top) < 2,
               behind: one.left - ends.right, cut: byId("in-front").scrollWidth - one.width > 1,
               below: one.top >= said.bottom && one.bottom <= screen.top,
               wide: document.documentElement.scrollWidth - document.documentElement.clientWidth };
    }
    await begun();
    await sleep(500);
    seen.moments = {};
    for (const text of ["8:05", "8:15", "8:25", "8:35", "8:45"]) {
      await opened("job=acme&view=timeline&client=" + WHO.laptop + "&at=" + at(text));
      seen.moments[text] = moment();
    }
    seen.tags = byId("in-front").querySelectorAll("b, img").length;
    /* What is selected in the words stays while the pointer is on its way over the page. */
    const stands = byId("in-front").firstChild;
    pointer(bar(LAPTOP), "pointermove", place(bar(LAPTOP), at("8:15")), { buttons: 0 });
    rests(LAPTOP, at("8:05"));
    seen.kept = stands !== null && stands === byId("in-front").firstChild;
    pointer(front(LAPTOP), "pointerleave", 0);
    /* A computer without a log, at a moment at which the other one has a window. */
    await opened("job=acme&view=timeline&client=" + WHO.studio + "&at=" + at("8:05"));
    seen.studio = moment();
    byId("in-front").hidden = true;
    seen.without = byId("screen").getBoundingClientRect().top + scrollY;
    """

    def test_the_window_of_the_chosen_moment_stands_with_it(self):
        """The application and its title, and the application alone where it has none."""
        says = {text: seen["says"] for text, seen in self.seen["moments"].items()}
        self.assertEqual((says["8:05"], says["8:25"], says["8:45"]),
                         (f"Mail: {INBOX}", f"Firefox: {LONG}", "Zoom"))
        self.assertEqual(self.seen["tags"], 0)
        for seen in self.seen["moments"].values():
            self.assertEqual(seen["title"], seen["says"], "whole, also where the line is cut")

    def test_a_moment_that_was_left_out_says_so_and_one_without_a_log_says_nothing(self):
        self.assertEqual(self.seen["moments"]["8:15"]["says"], LEFT_OUT)
        self.assertEqual(self.seen["moments"]["8:35"]["says"], "")
        self.assertEqual(self.seen["studio"]["says"], "")

    def test_the_picture_stays_where_it_is_whatever_the_line_says(self):
        """So the player does not move while a recording goes on from window to window."""
        found = [*self.seen["moments"].values(), self.seen["studio"]]
        self.assertEqual({seen["shown"] for seen in found}, {True})
        for name in ("high", "picture"):
            self.assertEqual(len({round(seen[name]) for seen in found}), 1, name)
        self.assertEqual({seen["wide"] for seen in found}, {0})

    def test_the_line_stands_beside_the_moment_where_a_line_of_its_own_would_cost_the_picture(self):
        """There it has all of the line that the words of the moment leave."""
        for seen in self.seen["moments"].values():
            self.assertEqual((seen["beside"], seen["below"]), (self.BESIDE, not self.BESIDE))
            if self.BESIDE:
                self.assertLess(seen["behind"], 20)
        self.assertEqual(round(self.seen["without"]) == round(self.seen["studio"]["picture"]),
                         self.BESIDE)

    def test_a_long_title_has_an_ellipsis_at_the_end_of_the_line_in_a_wide_window(self):
        self.assertEqual({text: seen["cut"] for text, seen in self.seen["moments"].items()},
                         {text: text == "8:25" and self.WINDOW[0] > 992
                          for text in self.seen["moments"]})

    def test_what_is_selected_in_it_stays_while_the_pointer_moves(self):
        self.assertTrue(self.seen["kept"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class MomentsOnANarrowScreen(Moments):
    WINDOW = (500, 900)
    BESIDE = False


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class MomentsInAHighWindow(Moments):
    WINDOW = (1440, 1700)
    BESIDE = False


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class LongTitles(Noted, Sized):
    """A title of 300 characters with signs that markup has, in which a line can end nowhere."""

    WINDOW = (500, 900)
    CUT = False
    LOGS = {"laptop": [window("8:00", "9:00", ("app", LONG, (LONG,)), LONG),
                       window("9:00", "12:00", ("app", "<i>Mail</i>", (LONG,)), LONG),
                       window("12:00", "12:10", ("nameless", " ", (LONG,)), None),
                       window("12:10", "12:20", ("calls", "Zoom", (LONG,)), "Zoom")]}
    STEPS = """
    function wide() {
      return document.documentElement.scrollWidth - document.documentElement.clientWidth;
    }
    await begun();
    await sleep(500);
    seen.before = byId("under").getBoundingClientRect().height;
    seen.under = rests(LAPTOP, at("8:30"));
    seen.high = byId("under").getBoundingClientRect().height;
    seen.cut = byId("under").scrollWidth - byId("under").clientWidth;
    seen.wide = [wide()];
    front(LAPTOP).focus();
    key("Home");
    await sleep(400);
    seen.wide.push(wide());
    seen.names = fronts()[LAPTOP].blocks.map(function (one) { return one.name || null; });
    seen.others = [rests(LAPTOP, at("12:05")), rests(LAPTOP, at("12:15"))];
    await named("8:30", "12:30", WHO.laptop);
    for (const number of [0, 1, 2, 3]) {
      await turned(number);
    }
    seen.list = listing();
    seen.wide.push(wide());
    seen.inside = Array.from(byId("applications").querySelectorAll("ul")).map(function (one) {
      return one.scrollWidth - one.clientWidth;
    });
    seen.tags = byId("shown").querySelectorAll(
      "b, i, img:not(#picture, #large, #pictures img)").length;
    seen.title = document.title;
    """

    def test_it_is_text_and_makes_the_page_no_wider_and_the_line_no_higher(self):
        self.assertTrue(self.seen["under"].endswith(f"{LONG}"), self.seen["under"])
        self.assertEqual((self.seen["tags"], self.seen["title"]),
                         (0, "JobOS: Acme Ltd, Last 12 hours"))
        self.assertEqual(self.seen["names"][:2], [None, "<i>Mail</i>"])
        self.assertEqual(self.seen["wide"], [0, 0, 0])
        self.assertLessEqual(self.seen["high"], self.seen["before"] + 0.5)
        self.assertEqual(self.seen["cut"] > 0, self.CUT, "a wide window has it in one line")

    def test_an_application_without_a_name_and_a_title_that_says_nothing_more_than_the_name(self):
        self.assertEqual([says.partition(", ")[2] for says in self.seen["others"]],
                         ["not named", "Zoom"])
        self.assertEqual([says for says, *_ in self.seen["list"]],
                         ["<i>Mail</i> 3 h, once", f"{LONG} 30 min, once",
                          "not named 10 min, once", "Zoom 10 min, once"])
        for _, _, (one,) in self.seen["list"][:2]:
            self.assertTrue(one.endswith(LONG), one)
        self.assertEqual(set(self.seen["inside"]), {0}, "a line ends where it has to")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class LongTitlesInAWideWindow(LongTitles):
    WINDOW = (1440, 900)
    CUT = True


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class LongTitlesInAHighWindow(LongTitlesInAWideWindow):
    WINDOW = (1440, 1700)


class Shades(unittest.TestCase):
    """The colors of the row, as its style sheet has them."""

    def test_a_name_stands_out_from_every_shade_in_the_light_and_in_the_dark(self):
        light, dark = (dict(re.findall(r"--([a-z]+):\s*(#[0-9a-f]{6})\b", part))
                       for part in read("page.css").split("prefers-color-scheme: dark"))
        steps = {name: int(share) for name, share in re.findall(
            r"\.front \.(\w+) \{\n  fill: var\(--line\);\n  fill: color-mix\(in srgb, "
            r"var\(--ink\) (\d+)%, var\(--surface\)\);", read("front.css"))}
        self.assertEqual(list(steps), ["several", *(f"shade{number}" for number in range(6))])
        self.assertEqual(sorted(set(steps.values())), list(steps.values()), "from light to dark")
        for colors in (light, dark):
            ink, surface = ([int(colors[name][at:at + 2], 16) for at in (1, 3, 5)]
                            for name in ("ink", "surface"))
            for name, share in steps.items():
                ground = "#" + "".join(f"{round((a * share + b * (100 - share)) / 100):02x}"
                                       for a, b in zip(ink, surface))
                with self.subTest(shade=name, ground=ground):
                    self.assertGreaterEqual(contrast(colors["ink"], ground), 4.5)


if __name__ == "__main__":
    unittest.main()
