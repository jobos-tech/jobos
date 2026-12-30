"""The picture of a moment in its own size on the server's page: what a press on it does in a
headless Chrome, and what leads back to the whole picture.

The server, the Chrome and the lines that drive the page are those of `tests/test_page2_sight.py`.
One of the two computers has one screen, the other has two beside each other. A picture is asked
for in a width as ever, and in its own size without one.

No Chrome has a window of 360 pixels, so the page is made as wide as that in a larger one.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from jobos.server import page, timeline
from tests.test_page2_bars import DAY
from tests.test_page2_sight import RECT, Sized
from tests.test_page_browser import chrome

ENLARGE, WHOLE = "Show the picture in its own size", "Show the picture as a whole"

PRESS = RECT + """
    if (/*PAGE*/) {
      document.body.style.width = /*PAGE*/ + "px";
      dispatchEvent(new Event("resize"));
    }
    const enlarge = one("#enlarge");
    const large = one("#large");
    const frame = one("#screen");
    /* The page as it is now, with what a press on the picture would do, and what lies in the
       frame. */
    function now() {
      const image = large.hidden ? one("#picture") : large;
      return Object.assign(sight(), {
        large: !large.hidden, shown: lies(image), own: [image.naturalWidth, image.naturalHeight],
        name: enlarge.getAttribute("aria-label"), pointer: getComputedStyle(image).cursor,
        busy: enlarge.hasAttribute("aria-busy"), told: one("#trouble").textContent,
        gone: enlarge.hidden, beside: document.documentElement.scrollWidth - innerWidth,
        room: [frame.clientWidth, frame.clientHeight], at: [frame.scrollLeft, frame.scrollTop],
        reach: [frame.scrollWidth, frame.scrollHeight],
        scrolls: [getComputedStyle(frame).overflowX, getComputedStyle(frame).overflowY],
        holder: enlarge === document.activeElement, ring: getComputedStyle(frame).outlineStyle,
        tells: document.getElementById(enlarge.getAttribute("aria-describedby")).alt
      });
    }
    /* A press of the mouse on a point of the whole picture, which is given in parts of its width
       and of its height, or on the middle of the frame. A click has a place in whole pixels.
       Returns that, and the point of the picture that lies there. */
    function pointed(across, down, clicks) {
      const box = lies(large.hidden ? one("#picture") : frame);
      const place = [Math.round(box.left + (across || 0.5) * box.width),
                     Math.round(box.top + (down || 0.5) * box.height)];
      const under = document.elementFromPoint(...place);
      if (!enlarge.contains(under)) {
        throw new Error("no picture at " + place + ", but " + (under && under.id || under) +
          JSON.stringify(now()));
      }
      under.dispatchEvent(new MouseEvent("click", { bubbles: true, detail: clicks || 1,
                                                    clientX: place[0], clientY: place[1] }));
      return [place, [(place[0] - box.left) / box.width, (place[1] - box.top) / box.height]];
    }
    async function grown() {
      await until("the picture in its own size", function () { return !large.hidden; });
      await sleep(600);     /* a button rests for half a second after a press */
    }
    async function moment(number, time) {
      const step = await after(function () { click(number, time || "10:00"); });
      await sleep(600);
      return step.asked;
    }
    function escape() {
      const event = new KeyboardEvent("keydown", { key: "Escape", bubbles: true,
                                                   cancelable: true });
      document.activeElement.dispatchEvent(event);
      return event.defaultPrevented;
    }
"""


class Screens(Sized):
    """A computer with one screen, and one with two beside each other."""

    WINDOW, PAGE = (1440, 900), 0
    SHAPES = {"one": (1920, 1080), "two": (3840, 1080)}

    @classmethod
    def records(cls):
        for number, name in enumerate(cls.SHAPES):
            cls.paired(name, name, f"{number * 80:02x}8080")
            cls.recorded(name, "08:00", "12:00")

    @classmethod
    def steps(cls):
        return (PRESS + cls.STEPS).replace("/*PAGE*/", str(cls.PAGE))

    @classmethod
    def cut(cls, path, offset, width, ffmpeg):
        """A picture without a width has its own, as ffmpeg gives it."""
        client = Path(path).parts[-3]
        (key,) = [key for key, identifier in cls.who.items() if identifier == client]
        return super().cut(path, offset, width or cls.SHAPES[key][0], ffmpeg)

    def frames(self, addresses):
        """What the page asked for of pictures: the pairing, the moment and whether in a width."""
        found = [(urlsplit(one).path, parse_qs(urlsplit(one).query)) for one in addresses]
        return [(words["client"][0], int(words["at"][0]) - DAY, "width" in words)
                for path, words in found if path.endswith("/frame")]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Pressed(Screens):
    """A press on several points of the picture of each computer, and another one on that."""

    POINTS = {"left": (0.25, 0.5), "right": (0.8, 0.4), "low": (0.6, 0.9),
              "first": (0.01, 0.02), "last": (0.99, 0.98)}
    KEPT = 10       # so many of them at the least, across and down, lie where they did

    STEPS = """
    const POINTS = /*POINTS*/;
    for (const [number, name] of [[0, "one"], [1, "two"]]) {
      const whole = await moment(number);
      for (const point of Object.keys(POINTS)) {
        const step = { before: now(), whole: whole };
        asked.length = 0;
        [step.place, step.point] = pointed(...POINTS[point]);
        await grown();
        step.asked = asked.slice();
        step.after = now();
        dispatchEvent(new Event("resize"));
        pointed();
        await sleep(600);
        step.back = now();
        seen[name + " " + point] = step;
      }
    }
    """

    @classmethod
    def steps(cls):
        points = str({name: list(point) for name, point in cls.POINTS.items()})
        return super().steps().replace("/*POINTS*/", points)

    def each(self, holds):
        """`holds(step, key, shape, point)` for each press."""
        for key, shape in self.SHAPES.items():
            for name, point in self.POINTS.items():
                with self.subTest(computer=key, point=name):
                    holds(self.seen[f"{key} {name}"], key, shape, point)

    def test_the_picture_has_the_size_of_the_recording_and_the_frame_scrolls_over_it(self):
        def holds(step, key, shape, _):
            before, after = step["before"], step["after"]
            self.assertEqual((before["large"], after["large"]), (False, True))
            self.assertEqual(after["own"], list(shape))
            self.assertEqual([after["shown"]["width"], after["shown"]["height"]], list(shape))
            self.assertEqual(after["reach"], list(map(max, shape, after["room"])))
            self.assertEqual(after["scrolls"], ["auto", "auto"])
            ((client, at, _),) = self.frames(step["whole"])
            self.assertEqual(client, self.who[key])
            self.assertEqual(self.frames(step["asked"]), [(client, at, False)])
        self.each(holds)

    def test_the_point_that_was_pressed_is_where_it_was(self):
        """As far as the picture reaches: beyond its edges the frame does not scroll. Where the
        frame is not at that place, because the page has moved, the point is in its middle."""
        kept = 0
        for name, step in self.seen.items():
            after = step["after"]
            for axis, side in enumerate(("left", "top")):
                with self.subTest(press=name, side=side):
                    room, own = after["room"][axis], after["own"][axis]
                    place = step["place"][axis] - after["screen"][side] - 1     # its border
                    point = step["point"][axis] * own
                    scrolls = point - (place if 0 <= place <= room else room / 2)
                    self.assertAlmostEqual(after["at"][axis],
                                           max(0, min(scrolls, own - room)), delta=1)
                    kept += abs(step["place"][axis] - after["shown"][side] - point) < 1
        self.assertGreaterEqual(kept, self.KEPT, "of 20")

    def test_the_place_is_in_the_window_whole_with_the_moment_above_it_and_the_button_below(self):
        def holds(step, *_):
            after = step["after"]
            self.in_sight(after, "head", "screen", "play")
            self.assertLessEqual(after["head"]["bottom"], after["screen"]["top"])
            self.assertLessEqual(after["screen"]["bottom"], after["play"]["top"])
            self.assertLessEqual(after["beside"], 0, "the page can be moved to the side")
        self.each(holds)

    def test_the_place_takes_what_the_window_leaves(self):
        """That is more than half of its height, also for two screens, whose picture is low."""
        def holds(step, *_):
            after = step["after"]
            self.assertGreater(after["screen"]["height"], after["view"][1] / 2)
            self.assertLess(after["view"][1] - after["play"]["bottom"], 12)
        self.each(holds)

    def test_another_press_shows_the_page_as_it_was(self):
        def holds(step, *_):
            self.assertFalse(step["back"]["large"])
            for name in ("shown", "screen", "head", "play", "moved", "name", "pointer"):
                self.assertEqual(step["back"][name], step["before"][name], name)
        self.each(holds)

    def test_it_is_a_button_that_says_what_it_does_and_so_does_the_pointer(self):
        def holds(step, key, *_):
            self.assertEqual([step[name]["name"] for name in ("before", "after")],
                             [ENLARGE, WHOLE])
            self.assertEqual([step[name]["pointer"] for name in ("before", "after")],
                             ["zoom-in", "zoom-out"])
            for name in ("before", "after"):
                self.assertRegex(step[name]["tells"], f"^The screen of {key} at ")
        self.each(holds)


class PressedInANarrowWindow(Pressed):
    WINDOW, PAGE = (500, 900), 360


class PressedInAHighWindow(Pressed):
    """There the lines of the section stand one below the other, as in a narrow one. The frame is
    higher than one screen, whose picture lies in its middle then."""

    WINDOW, KEPT = (1440, 1500), 7

    def test_a_picture_that_is_lower_than_the_frame_lies_in_its_middle(self):
        after = self.seen["one left"]["after"]
        picture, frame = after["shown"], after["screen"]
        above = picture["top"] - frame["top"] - 1       # without its border
        below = after["room"][1] - above - picture["height"]
        self.assertGreater(above, 5, "try a higher window")
        self.assertAlmostEqual(above, below, delta=1)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Left(Screens):
    """What leads back besides a press, and what does not come to a picture in its own size. That of
    the computer `without` cannot be cut."""

    SHAPES = {**Screens.SHAPES, "without": (1920, 1080)}

    STEPS = """
    /* With the keyboard, while a stretch is chosen. */
    await moment(0, "09:00");
    await after(function () {
      location.hash = link("acme", 0, WHO.two, "10:00") + "&from=" + (/*DAY*/ + 36000) +
        "&to=" + (/*DAY*/ + 36600) + "&clients=" + WHO.two;
    });
    await sleep(600);
    enlarge.focus();
    /* Some browsers say of a key that it presses in the middle of the button. */
    const middle = lies(enlarge);
    enlarge.dispatchEvent(new MouseEvent("click", { bubbles: true, detail: 0,
      clientX: middle.left + middle.width / 2, clientY: middle.top + middle.height / 2 }));
    await grown();
    seen.key = now();
    const again = new KeyboardEvent("keydown", { key: "Enter", repeat: true, bubbles: true,
                                                 cancelable: true });
    enlarge.dispatchEvent(again);
    seen.held = again.defaultPrevented;
    seen.escaped = [escape(), now(), !one("#stretch").hidden];
    seen.twice = [escape(), one("#stretch").hidden];

    /* The page is moved while the picture is large, and stays there. */
    await moment(0);
    pointed();
    await grown();
    scrollTo(0, 0);
    seen.stays = [escape(), scrollY];

    /* Another moment, and another day. */
    pointed();
    await grown();
    await moment(1, "11:00");
    seen.moment = now();
    pointed();
    await grown();
    await go(link("acme", 1));
    await sleep(100);
    seen.day = now();

    /* The second half of a double click is no press of its own. */
    await go(link("acme", 0));
    await moment(0);
    asked.length = 0;
    pointed();
    await until("the picture in its own size", function () { return !large.hidden; });
    pointed(0, 0, 2);
    await sleep(600);
    seen.double = Object.assign(now(), { asked: asked.slice() });
    escape();

    /* No picture comes. The one that is shown stays, and the page says why. */
    await moment(2);
    pointed();
    await until("why there is no picture", function () { return one("#trouble").textContent; });
    await sleep(600);
    seen.none = now();
    pointed();
    seen.anew = one("#trouble").textContent;
    await until("the same again", function () { return one("#trouble").textContent; });

    /* It comes once another moment is chosen. While it is waited for, a press asks for nothing,
       and neither does one while the picture of another moment is. */
    await moment(0);
    const fetched = window.fetch;
    let release = null;
    let held = "without";
    function hold() {
      return new Promise(function (resolve) { release = resolve; });
    }
    let released = hold();
    window.fetch = async function (address, more) {
      const answer = await fetched(address, Object.assign({}, more, { signal: undefined }));
      if (String(address).includes("/frame") &&
          String(address).includes("width=") === (held === "with")) {
        await released;
      }
      return answer;
    };
    asked.length = 0;
    pointed();
    await sleep(600);
    pointed();
    await sleep(100);
    seen.waits = Object.assign(now(), { asked: asked.slice() });
    await moment(1, "11:00");
    release();
    await sleep(600);
    seen.late = now();
    held = "with";
    released = hold();
    const other = moment(0);
    await sleep(100);
    pointed();
    await sleep(600);
    seen.other = Object.assign(now(), { asked: asked.slice() });
    release();
    await other;
    window.fetch = fetched;
    await moment(1, "11:00");

    /* The recording is played from there. The player is kept from reading what the server sends. */
    pointed();
    await grown();
    Object.defineProperty(one("#player"), "src", { get: function () { return ""; },
                                                   set: function () {} });
    one("#play").click();
    await until("the player", function () { return !one("#player").hidden; });
    seen.playing = now();
    """

    @classmethod
    def cut(cls, path, offset, width, ffmpeg):
        if width is None and Path(path).parts[-3] == cls.who["without"]:
            raise timeline.TimelineError("no_picture", "nothing was recorded then")
        return super().cut(path, offset, width, ffmpeg)

    @classmethod
    def load(cls):
        def played(*_):
            return page.Answer("video/mp4", b"no recording", headers={
                "X-JobOS-Start": str(DAY + 39600), "X-JobOS-At": "0",
                "X-JobOS-End": str(DAY + 39900)})
        with mock.patch.object(page, "played", played):
            super().load()

    def test_a_key_shows_the_beginning_of_the_picture_and_leaves_the_place_of_the_keyboard(self):
        self.assertEqual((self.seen["key"]["large"], self.seen["key"]["at"]), (True, [0, 0]))
        self.assertTrue(self.seen["key"]["holder"])
        self.assertEqual(self.seen["key"]["ring"], "solid")
        self.assertTrue(self.seen["held"], "Enter that is held down presses again and again")

    def test_escape_leads_back_and_only_the_next_one_takes_the_stretch_back(self):
        taken, step, stretch = self.seen["escaped"]
        self.assertEqual((taken, step["large"], step["name"], step["holder"], stretch),
                         (True, False, ENLARGE, True, True))
        self.assertEqual(self.seen["twice"], [True, True])

    def test_a_page_that_was_moved_meanwhile_stays_where_it_is(self):
        self.assertEqual(self.seen["stays"], [True, 0])

    def test_another_moment_and_another_day_lead_back(self):
        step = self.seen["moment"]
        self.assertEqual((step["large"], step["own"][0] == 3840, step["gone"]),
                         (False, False, False))
        self.whole({**step, "picture": step["shown"]})
        self.assertEqual((self.seen["day"]["large"], self.seen["day"]["gone"]), (False, True))

    def test_a_double_click_is_one_press(self):
        self.assertTrue(self.seen["double"]["large"])
        self.assertEqual(len(self.frames(self.seen["double"]["asked"])), 1)

    def test_where_none_comes_the_whole_one_stays_and_the_page_says_why(self):
        step = self.seen["none"]
        self.assertEqual((step["large"], step["gone"], step["busy"]), (False, False, False))
        self.assertEqual(step["told"], "Nothing was recorded at this moment.")
        self.assertEqual(self.seen["anew"], "", "until the next press has an answer")

    def test_one_that_comes_too_late_is_not_shown(self):
        waits, late = self.seen["waits"], self.seen["late"]
        self.assertEqual((waits["busy"], waits["pointer"], len(self.frames(waits["asked"]))),
                         (True, "progress", 1))
        self.assertEqual((late["large"], late["busy"], late["told"]), (False, False, ""))

    def test_nothing_is_asked_for_while_another_picture_is_on_its_way(self):
        step = self.seen["other"]
        self.assertEqual((step["large"], step["busy"]), (False, False))
        self.assertEqual([wide for _, _, wide in self.frames(step["asked"])], [True])

    def test_the_player_takes_its_place(self):
        step = self.seen["playing"]
        self.assertEqual((step["large"], step["gone"]), (False, True))


if __name__ == "__main__":
    unittest.main()
