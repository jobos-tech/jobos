"""The keys of a day's bar on the server's page, as a headless Chrome takes them.

An arrow key moves the moment by a minute, and with Shift by ten. A step that leads to where
nothing was recorded goes on to the nearest recorded moment in its direction, and where there
is none the moment stays. The page keys are not the bar's: they scroll the page, which a key
that a script presses does not do, so the tests hold that the bar leaves them to the browser.

The server, the Chrome and the lines that drive the page are those of
`tests/test_page2_bars.py`. Where no Chrome is found, or the one found does not start, the
tests are skipped.
"""

import json
import unittest

from jobos import ring
from tests.test_page2_bars import DAY, Driven, clock
from tests.test_page_browser import chrome

# From where, which key, whether with Shift, and the moment that is chosen then.
STEPS = (
    # Within a stretch: a minute, or ten with Shift.
    ("08:01", "ArrowRight", False, "08:02"),
    ("08:02", "ArrowLeft", False, "08:01"),
    ("08:02", "ArrowUp", False, "08:03"),
    ("08:02", "ArrowDown", False, "08:01"),
    ("08:10", "ArrowRight", True, "08:20"),
    ("08:20", "ArrowLeft", True, "08:10"),
    ("08:11", "ArrowUp", True, "08:21"),
    ("08:21", "ArrowDown", True, "08:11"),
    # Over a gap, to a moment that was recorded.
    ("08:02", "ArrowRight", True, "08:12"),
    ("08:12", "ArrowLeft", True, "08:02"),
    # Into a gap: on to where the next stretch begins, and back to the last second of the
    # stretch before.
    ("08:03", "ArrowRight", False, "08:10"),
    ("08:10:20", "ArrowLeft", False, "08:03:29"),
    ("08:19", "ArrowLeft", True, "08:03:29"),
    ("08:00:10", "ArrowUp", True, "08:10:10"),
    ("07:59", "ArrowRight", False, "08:00"),
    # Out of a gap, from a moment that a link named.
    ("08:06", "ArrowRight", False, "08:10"),
    ("08:06", "ArrowLeft", False, "08:03:29"),
    # A stretch holds its first second and its last, and not the one after that.
    ("08:11", "ArrowLeft", False, "08:10"),
    ("08:10:59", "ArrowLeft", False, "08:03:29"),
    ("08:02:29", "ArrowRight", False, "08:03:29"),
    ("08:02:30", "ArrowRight", False, "08:10"),
    # From one pairing of the computer to the next and back.
    ("08:25", "ArrowRight", True, "09:00"),
    ("09:00:30", "ArrowLeft", False, "08:29:59"),
    ("09:04:30", "ArrowRight", False, "23:50"),
    # Where the recording of the day begins and ends, and the moment that is chosen again.
    ("09:01", "Home", False, "08:00"),
    ("09:01", "End", False, "23:59:59"),
    ("09:02", "Enter", False, "09:02"),
    ("09:03", " ", False, "09:03"),
)

# From where and which key, where the moment stays and nothing is asked: there is no recorded
# moment in that direction on this day. The last file of the day was written into the next one.
STAYS = (("08:00:30", "ArrowLeft", False), ("08:00", "ArrowDown", True),
         ("23:59:02", "ArrowRight", False), ("23:59:59", "ArrowUp", True))

# The keys that a bar leaves to the browser.
LEFT = ("PageDown", "PageUp", "Tab", "a")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Keys(Driven):
    """A laptop that was paired twice and recorded before and after, and a desk of which the
    day has a meeting and no recording."""

    @classmethod
    def records(cls):
        cls.paired("left", "laptop", "e00000", end="leave")
        cls.paired("force", "laptop", "00a000")
        cls.paired("desk", "desk", "0000e0")
        cls.recorded("left", "08:00", "08:03:30")
        cls.recorded("left", "08:10", "08:30")
        cls.recorded("force", "09:00", "09:05")
        cls.recorded("force", "23:50", "23:55")
        # A recorder goes on with the last file of a day until the first one of the next day
        # is open.
        begin = DAY + clock("23:55")
        cls.store.record_segment(cls.who["force"], "acme", ring.segment_name("v", begin), "v",
                                 begin, 1000, "0" * 64, ended=DAY + 86405)
        cls.met("desk", "10:00", "10:30", "Good morning.")

    STEPS = """
    /* What a key does. The page waits for the moment to rest before it asks for a picture. */
    async function tried(number, key, shift) {
      asked.length = 0;
      const event = press(number, key, shift);
      await sleep(1000);
      return { address: location.hash.slice(1), asked: asked.slice(),
               taken: event.defaultPrevented, color: null };
    }
    seen["none back"] = await tried(1, "ArrowLeft");
    seen["none on"] = await tried(1, "ArrowRight");
    seen["no stretch"] = await tried(0, "ArrowRight");
    function chosen(address) {
      return new URLSearchParams(address).get("at");
    }
    for (const [name, from, key, shift] of TABLE) {
      const address = link("acme", 0, WHO.force, from);
      if (chosen(address) !== chosen(location.hash.slice(1))) {
        await after(function () { location.hash = address; });
      }
      seen[name] = await tried(1, key, shift);
    }
    const text = document.getElementById(one(".bar").getAttribute("aria-describedby"));
    seen.described = [all("#bars .bar").map(function (bar) {
      return bar.getAttribute("aria-describedby");
    }), text && text.textContent];
    """.replace("TABLE", json.dumps(
        [(f"{index} {kind}", *row[:3]) for kind, table in (("step", STEPS), ("stay", STAYS))
         for index, row in enumerate(table)]
        + [(f"{index} left", "08:15", key, False) for index, key in enumerate(LEFT)]))

    def test_a_step_lands_on_a_recorded_moment_and_its_pairing_is_asked(self):
        for index, (first, key, shift, then) in enumerate(STEPS):
            with self.subTest(first=first, key=key, shift=shift):
                step = self.step(f"{index} step")
                whose = self.who["left" if clock(then) < clock("08:30") else "force"]
                self.assertEqual((step["at"], step["client"]), (clock(then), whose))
                self.assertEqual(step["asked"], [("frame", [whose], [clock(then)])])
                self.assertTrue(step["taken"], "the browser would scroll the page as well")

    def test_where_no_recorded_moment_follows_it_stays_and_nothing_is_asked(self):
        for index, (first, key, shift) in enumerate(STAYS):
            with self.subTest(first=first, key=key, shift=shift):
                step = self.step(f"{index} stay")
                self.assertEqual((step["at"], step["asked"]), (clock(first), []))
                self.assertEqual(self.seen[f"{index} stay"]["asked"], [])
                self.assertTrue(step["taken"])

    def test_the_page_keys_and_every_other_key_are_the_browsers(self):
        for index, key in enumerate(LEFT):
            with self.subTest(key=key):
                step = self.step(f"{index} left")
                self.assertFalse(step["taken"])
                self.assertEqual((step["at"], step["asked"]), (clock("08:15"), []))

    def test_the_first_key_on_a_bar_goes_from_where_the_recording_of_the_day_begins(self):
        """Forward from there. Back from there is nothing, and no moment is chosen."""
        self.assertEqual((self.step("none back")["client"], self.step("none back")["asked"]),
                         (None, []))
        step = self.step("none on")
        self.assertEqual((step["at"], step["client"]), (clock("08:01"), self.who["left"]))

    def test_an_arrow_key_on_a_bar_without_a_recording_does_nothing(self):
        """The moment that was chosen on the other bar stays chosen."""
        step = self.step("no stretch")
        self.assertEqual((step["at"], step["client"], step["asked"]),
                         (clock("08:01"), self.who["left"], []))
        self.assertTrue(step["taken"])

    def test_a_bar_says_to_a_screen_reader_what_its_keys_do(self):
        self.assertNotIn("fault", self.seen)
        named, text = self.seen["described"]
        self.assertEqual(named, ["keys", "keys"])
        for word in ("arrow key", "a minute", "ten", "Shift", "Home", "End", "Enter"):
            self.assertIn(word, text)
        self.assertNotIn("Page", text)


if __name__ == "__main__":
    unittest.main()
