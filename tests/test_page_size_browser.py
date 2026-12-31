"""How large the picture of a moment is on the server's page in the windows that browsers open, and
that all that tells of it is whole and in sight with it, in a headless Chrome.

It is the page that a person sees first: the last hours of one computer that keeps a log of its
windows. The page is driven as in `tests/test_page_hours_browser.py`. The Chrome's window has a
width and is high. How high the page's script takes it to be is said by the steps, because the
script asks that at one place alone, and the style sheets have one arrangement for all of these
heights. No Chrome has a window of 360 pixels, so the page is made as wide as that in a larger one.

What the type of the computer makes wider, narrower or higher is measured, so the tests hold with
any.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest

from tests import front_day
from tests.test_page2_bars import DAY
from tests.test_page2_sight import Sized
from tests.test_page_browser import chrome
from tests.test_page_front_browser import LEFT_OUT
from tests.test_page_hours_browser import Lately
from tests.test_page_settings_browser import HOUR

ENDS = "The recording ends here."
LONG = ("The picture of that moment is still on the computer that recorded it, and comes once that "
        "computer is on again and reaches the server.")

LAID = """
    /* Have the script take the window for that high, with the page at its top. */
    function high(height) {
      Object.defineProperty(document.documentElement, "clientHeight",
        { configurable: true, get: function () { return height; } });
      scrollTo(0, 0);
      dispatchEvent(new Event("resize"));
    }
    function lies(one) {
      const box = one.getBoundingClientRect();
      return [box.left, box.top, box.right, box.bottom];
    }
    function called(one) {
      return one.id || one.className || one.textContent.trim().slice(0, 40);
    }
    /* What a person sees or presses: each element that has words of its own, or is a field, a
       picture or a bar. What only a screen reader has is none of them. */
    function parts() {
      return Array.from(document.querySelectorAll(
        "header *, nav *, #title, #clock, #clock *, #view-timeline *")).filter(function (one) {
        return one.checkVisibility() && !one.closest("svg, .visually-hidden") &&
          getComputedStyle(one).clipPath === "none" &&
          (one.matches("button, input, select, img, video, .bar, .front") ||
           Array.from(one.childNodes).some(function (node) {
             return node.nodeType === Node.TEXT_NODE && node.data.trim();
           }));
      });
    }
    /* Boxes of the words of an element, each as high as its line. The box of a type can be higher
       than that, as the one of Noto Sans is where lines are close together, and nothing is drawn
       in the rest of it. */
    function lined(one, boxes) {
      const high = parseFloat(getComputedStyle(one).lineHeight) || Infinity;
      return Array.from(boxes).map(function (box) {
        const more = Math.max(0, (box.height - high) / 2);
        return [box.left, box.top + more, box.right, box.bottom - more];
      });
    }
    /* Whether all the words of an element are seen: none lies outside of what cuts them. */
    function whole(one) {
      const words = document.createRange();
      words.selectNodeContents(one);
      const boxes = lined(one, words.getClientRects());
      for (let holder = one; holder; holder = holder.parentElement) {
        if (getComputedStyle(holder).overflowX !== "visible" &&
            holder !== document.documentElement) {
          const [left, top, right, bottom] = lies(holder);
          if (holder.scrollWidth > holder.clientWidth + 1 || boxes.some(function (box) {
            return box[0] < left - 1 || box[1] < top - 1 || box[2] > right + 1 ||
              box[3] > bottom + 1;
          })) {
            return false;
          }
        }
      }
      return true;
    }
    /* Where an element is seen, line by line: without what lies outside of what cuts it. */
    function lines(one) {
      let boxes = getComputedStyle(one).display === "inline" ? lined(one, one.getClientRects())
        : [lies(one)];
      let holder = one;
      while ((holder = holder.parentElement) !== document.body) {
        if (getComputedStyle(holder).overflowX !== "visible") {
          const [left, top, right, bottom] = lies(holder);
          boxes = boxes.map(function (box) {
            return [Math.max(box[0], left), Math.max(box[1], top), Math.min(box[2], right),
                    Math.min(box[3], bottom)];
          });
        }
      }
      return boxes;
    }
    function laid() {
      const all = parts().map(function (one) { return [one, lines(one)]; });
      const wide = document.body.getBoundingClientRect().right;
      const over = [];
      all.forEach(function ([one, own], place) {
        if (own.some(function (a) { return a[0] < -0.5 || a[2] > wide + 0.5; })) {
          over.push([called(one), "beyond the page"]);
        }
        all.slice(place + 1).forEach(function ([other, its]) {
          if (!one.contains(other) && !other.contains(one) && own.some(function (a) {
            return its.some(function (b) {
              return Math.min(a[2], b[2]) - Math.max(a[0], b[0]) > 1 &&
                Math.min(a[3], b[3]) - Math.max(a[1], b[1]) > 1;
            });
          })) {
            over.push([called(one), called(other)]);
          }
        });
      });
      const links = Array.from(document.querySelectorAll("#views a:not([hidden])")).map(lies);
      const found = {
        page: document.querySelector("main").getBoundingClientRect().width, over: over,
        cut: parts().filter(function (one) {
          return !one.matches("input, select, img, video, .bar, .front") && !whole(one);
        }).map(function (one) { return called(one.closest("#in-front") || one); }),
        says: byId("in-front").textContent, moved: scrollY,
        section: lies(byId("screen").parentNode),
        links: { lines: new Set(links.map(function (one) { return one[1]; })).size,
                 words: links.reduce(function (sum, one) { return sum + one[2] - one[0]; }, 0),
                 room: byId("views").clientWidth }
      };
      for (const name of ["bars", "under", "soon", "screen", "picture", "moment", "in-front",
                          "trouble", "play"]) {
        found[name] = lies(byId(name));
      }
      return found;
    }
    /* What the keyboard reaches, in its order. */
    function reached() {
      return Array.from(document.querySelectorAll("a, button, input, select, summary, video, " +
        "[tabindex]")).filter(function (one) {
        return one.checkVisibility() && one.tabIndex >= 0 && !one.disabled;
      }).map(function (one) { return one.id || one.className || one.localName; });
    }
"""


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class In1024(Lately, Sized):
    """A window as wide as the first one of Safari."""

    WIDTH = 1024
    PAGE = 0
    CLOSER = "0"    # what is put between two letters
    HEIGHTS = (626, 700)
    LARGE = {626: 2 / 5, 700: 11 / 20}
    """How much of the page's width the picture takes at the least, by the height of the window,
    also with the widest type."""

    BEGIN = Lately.BEGIN + LAID
    STEPS = """
    await begun();
    await sleep(500);
    document.body.style.letterSpacing = "/*CLOSER*/";
    if (/*PAGE*/) {
      document.body.style.width = /*PAGE*/ + "px";
    }
    async function moment(at) {
      await opened("job=acme&view=timeline&client=" + WHO.laptop + "&at=" + at);
      await sleep(300);
    }
    seen.shown = {};
    for (const [name, at] of [["none", null], ["window", /*AT*/], ["out", /*OUT*/]]) {
      if (at !== null) {
        await moment(at);
      }
      seen[name] = byId("under").textContent;
      for (const height of /*HEIGHTS*/) {
        high(height);
        seen.shown[name + " " + height] = laid();
      }
    }
    /* A window that is too low for the bars and the picture together. */
    high(300);
    seen.low = laid();

    /* The computer has the longest name that anybody would give one. */
    byId("moment").textContent = "marketing-macbook-pro-of-the-north, 10:40:00 PM";
    high(/*HEIGHTS*/[0]);
    seen.named = laid();

    /* The page says something of the picture. */
    await moment(/*AT*/);
    high(/*HEIGHTS*/[0]);
    seen.before = laid();
    seen.keys = reached();
    seen.told = [/*ENDS*/, /*LONG*/].map(function (text) {
      byId("trouble").textContent = text;
      return laid();
    });
    /* A computer that keeps no log of its windows. */
    byId("in-front").hidden = true;
    seen.unlogged = ["", /*ENDS*/].map(function (text) {
      byId("trouble").textContent = text;
      return laid();
    });
    """

    @classmethod
    def records(cls):
        super().records()
        begins = DAY + 8 * HOUR
        cls.store.front.take(cls.who["laptop"], front_day.files([
            (begins, begins + HOUR / 2, "mail", "Mail", "Inbox"),
            (begins + HOUR / 2, begins + HOUR, None, None, None)]))

    @classmethod
    def steps(cls):
        text = super().steps()
        for name, value in (("AT", DAY + 8 * HOUR + 600), ("OUT", DAY + 8 * HOUR + 2400),
                            ("PAGE", cls.PAGE), ("HEIGHTS", list(cls.HEIGHTS)),
                            ("CLOSER", cls.CLOSER),
                            ("ENDS", f'"{ENDS}"'), ("LONG", f'"{LONG}"')):
            text = text.replace(f"/*{name}*/", str(value))
        return text

    @classmethod
    def opened(cls):
        cls.WINDOW = (cls.WIDTH, 1200)
        return super().opened()

    def each(self, holds):
        """`holds(step, height)` for each moment in each of the heights."""
        for name, step in self.seen["shown"].items():
            with self.subTest(moment=name):
                holds(step, int(name.split()[1]))

    def together(self, step, height):
        """That these lie in the window whole, one below the other: the bars, the picture, and the
        line with the time, the window and the button."""
        self.assertEqual(step["moved"], 0)
        for name in ("bars", "picture", "moment", "in-front", "play"):
            left, top, right, bottom = step[name]
            self.assertGreater(bottom - top, 0, name)
            self.assertTrue(-0.5 <= left and right <= self.WIDTH + 0.5, name)
            self.assertTrue(-0.5 <= top and bottom <= height + 0.5, (name, top, bottom, height))
        for name in ("moment", "in-front", "play"):
            self.assertGreaterEqual(step[name][1], step["screen"][3] - 0.5, name)
        self.assertGreaterEqual(step["screen"][1], step["bars"][3] - 0.5)

    def test_nothing_lies_over_anything_else_and_nothing_is_cut(self):
        """Not the sentence of a moment that was left out either, which says why it is gray."""
        self.each(lambda step, _: self.assertEqual((step["over"], step["cut"]), ([], [])))
        self.assertEqual({step["says"] for step in self.seen["shown"].values()},
                         {"Mail: Inbox", LEFT_OUT})

    def test_the_line_under_the_bars_has_the_sentence_of_the_last_hours_beside_it(self):
        """Also while it says how a moment is chosen, which is the longest that it says by itself.
        That stands there until the person has chosen one."""
        self.assertTrue(self.seen["none"].startswith("To see the screen, click a bar"))
        self.assertTrue(self.seen["window"].startswith("20:15, "))

        def holds(step, _):
            self.assertLess(step["under"][2], step["soon"][0])
            self.assertLess(step["soon"][1], step["under"][3])
        self.each(holds)

    def test_the_bars_the_picture_the_time_and_the_button_are_in_sight(self):
        self.each(self.together)

    def test_the_picture_is_as_large_as_the_window_lets_it_be(self):
        """It is as wide as its frame, or the line under it reaches down to the bottom of the window
        but for the eight pixels under the button. And that is a good part of the page."""
        def holds(step, height):
            left, _, right, _ = step["picture"]
            beside = step["screen"][2] - step["screen"][0] - 2 - (right - left)
            under = height - step["play"][3] - 8
            self.assertLess(min(beside, under), 2.5, (beside, under))
            self.assertGreaterEqual((right - left) / step["page"], self.LARGE[height])
        self.each(holds)

    def test_in_a_window_that_is_too_low_for_the_bars_the_section_of_the_screen_fills_it(self):
        """The page moves to it then (`tests/test_page2_sight.py`)."""
        step = self.seen["low"]
        _, top, _, bottom = step["section"]
        self.assertAlmostEqual(bottom - top, 300, delta=2)
        self.assertGreater(step["picture"][3] - step["picture"][1], 200)

    def test_why_it_is_gray_is_said_whole_beside_a_long_name_too(self):
        step = self.seen["named"]
        self.assertEqual((step["over"], step["cut"]), ([], []))
        self.together(step, self.HEIGHTS[0])

    def test_the_button_comes_after_the_picture_for_the_eye_and_for_the_keyboard(self):
        place = self.seen["keys"].index("enlarge")
        self.assertEqual(self.seen["keys"][place:place + 2], ["enlarge", "play"])
        self.each(lambda step, _: self.assertGreaterEqual(step["play"][1], step["picture"][3]))

    def test_what_the_page_says_of_the_picture_moves_neither_it_nor_the_button(self):
        """A short sentence is in sight beside them, and a long one goes on below. The title of the
        window gives way to it."""
        before, (short, long) = self.seen["before"], self.seen["told"]
        for step in (short, long):
            self.assertEqual((step["over"], set(step["cut"]) - {"in-front"}), ([], set()))
            for name in ("picture", "play", "moment"):
                self.assertEqual(step[name], before[name], name)
        self.assertLessEqual(short["trouble"][3], self.HEIGHTS[0] + 0.5)
        self.assertGreater(long["trouble"][3], long["play"][3])

    def test_the_button_is_at_the_end_of_the_line_also_without_a_log_of_the_windows(self):
        for step in self.seen["unlogged"]:
            self.assertEqual((step["over"], step["cut"]), ([], []))
            self.assertAlmostEqual(step["play"][2], step["screen"][2], delta=1)
            self.assertEqual(step["play"], self.seen["before"]["play"])

    def test_the_links_stand_in_one_line_where_their_words_leave_gaps_to_tell_them_apart(self):
        """Twelve pixels between two of them, which is three times what is between two words."""
        def holds(step, _):
            links = step["links"]
            self.assertEqual(links["lines"] == 1, links["words"] + 11 * 12.5 <= links["room"],
                             links)
        self.each(holds)


class In1024WithNarrowerType(In1024):
    """The type of most systems is narrower than DejaVu, which is all that some computers have. The
    twelve links have room in one line then, and the picture has the height of the second one."""

    CLOSER, LARGE = "-0.05em", {626: 1 / 2, 700: 3 / 5}

    def test_the_links_stand_in_one_line(self):
        self.each(lambda step, _: self.assertEqual(step["links"]["lines"], 1))


class In992(In1024):
    """The narrowest one in which the transcript stands beside the picture."""

    WIDTH, HEIGHTS, LARGE = 992, (640, 900), {640: 2 / 5, 900: 3 / 5}


class In1280(In1024):
    """The first one of Firefox on Debian."""

    WIDTH, HEIGHTS, LARGE = 1280, (720, 800), {720: 3 / 5, 800: 3 / 5}


class In1440(In1024):
    """With 640 of height three fifths are out of reach: the picture would have to be more than two
    thirds of the window high, under a bar that is to be in sight with it."""

    WIDTH, HEIGHTS, LARGE = 1440, (640, 900), {640: 2 / 5, 900: 3 / 5}


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class In360(In1024):
    """A telephone. The parts of the page stand one below the other there, and the page is longer
    than its window."""

    WIDTH, PAGE, HEIGHTS, LARGE = 500, 360, (1200,), {1200: 9 / 10}

    test_the_line_under_the_bars_has_the_sentence_of_the_last_hours_beside_it = None
    test_the_bars_the_picture_the_time_and_the_button_are_in_sight = None
    test_in_a_window_that_is_too_low_for_the_bars_the_section_of_the_screen_fills_it = None
    test_why_it_is_gray_is_said_whole_beside_a_long_name_too = None
    test_what_the_page_says_of_the_picture_moves_neither_it_nor_the_button = None
    test_the_button_is_at_the_end_of_the_line_also_without_a_log_of_the_windows = None
    test_the_links_stand_in_one_line_where_their_words_leave_gaps_to_tell_them_apart = None


class In360WithWiderType(In360):
    """The sentence of a moment that was left out needs more lines there than a title gets."""

    CLOSER = "0.5em"


if __name__ == "__main__":
    unittest.main()
