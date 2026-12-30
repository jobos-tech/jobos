"""The keys of a day's bar on the server's page, as a headless Chrome takes them.

An arrow key moves the moment by a minute, and with Shift by ten. A step that leads to where
nothing was recorded goes on to the nearest recorded moment in its direction, and where there
is none the moment stays. The page keys are not the bar's: they scroll the page, which a key
that a script presses does not do, so the tests hold that the bar leaves them to the browser.

The server, the Chrome and the lines that drive the page are those of
`tests/test_page2_bars.py`. Where no Chrome is found, or the one found does not start, the
tests are skipped.
"""

import itertools
import json
import re
import unittest
from pathlib import Path

from jobos import ring
from jobos.client.recorder import supervisor
from jobos.server import page, timeline
from tests.test_page2_bars import DAY, NOT_RECORDED, Driven, clock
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

NOT_KEPT = ("The server answered: the picture of that time is no longer kept; the server's setting "
            "keep_video_days says for how many days video stays.")

# The keys that a bar leaves to the browser.
LEFT = ("PageDown", "PageUp", "Tab", "a")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Keys(Driven):
    """A laptop that was paired twice and recorded before and after, and a desk of which the
    day has a meeting and no recording. No moment is chosen at first."""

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


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Edges(Driven):
    """Computers whose picture does not last as long as their sound. The server lists the two as
    one stretch, and a key that leads to an end of it leads to a moment that has a picture."""

    BUDGET = 400_000

    # The computer, from where, which key and whether with Shift, the moments of which a picture is
    # asked for, one after another, what the page says of the last of them, which is chosen, and the
    # pairing that is asked, where it is not the newest.
    KEYS = (
        ("laptop", "09:01", "Home", False, ["08:00:02"], ""),
        ("laptop", "09:01", "End", False, ["10:04:58"], ""),
        # Back over a break, by a minute and by ten, and over it to the beginning of the next one.
        ("laptop", "09:55:30", "ArrowLeft", False, ["09:04:56"], ""),
        ("laptop", "09:04", "ArrowDown", True, ["08:04:57"], ""),
        ("laptop", "08:04:30", "ArrowRight", False, ["09:00"], ""),
        # A file that was closed five seconds after its last picture, and one that was later.
        ("slow", "12:01", "End", False,
         ["12:04:59", "12:04:58", "12:04:57", "12:04:56", "12:04:55", "12:04:54"], ""),
        ("slower", "12:01", "End", False,
         ["12:04:59", "12:04:58", "12:04:57", "12:04:56", "12:04:55", "12:04:54"], NOT_RECORDED),
        # Sound alone, a picture that is no longer kept, one of which nobody knows the end, a file
        # without a picture, and a computer that recorded nothing.
        ("phone", "13:01", "Home", False, ["13:00"], NOT_RECORDED),
        ("phone", "13:01", "End", False, ["13:04:59"], NOT_RECORDED),
        ("old", "14:01", "End", False, ["14:04:59"], NOT_KEPT),
        ("cut", "15:01", "End", False, ["15:04:59"], ""),
        ("damaged", "16:06", "Home", False, ["16:00"], NOT_RECORDED),
        ("bare", "17:01", "End", False, ["23:59:59"], NOT_RECORDED),
        # The server fails, and not for want of a picture.
        ("stuck", "17:01", "End", False, ["17:04:59"],
         "The server took too long over this. Try it once more."),
        # The computer was paired anew after its first stretch.
        ("desk", "18:31", "Home", False, ["18:00:02"], "", "desk before"),
        # The picture of the day before ended with it, or some seconds later, and the sound went on.
        ("dusk", "00:01", "Home", False, ["00:00"], NOT_RECORDED),
        ("dusk", "00:01", "End", False, ["00:04:59"], NOT_RECORDED),
        ("night", "00:01", "Home", False, ["00:00"], ""),
        ("night", "00:01", "End", False, ["00:00:04"], ""),
        # Sound alone that was written into the next day.
        ("late", "23:56", "End", False, ["23:59:59"], NOT_RECORDED),
    )

    @classmethod
    def records(cls):
        cls.lasts = {}
        for number, key in enumerate(("laptop", "slow", "slower", "phone", "old", "cut", "night",
                                      "damaged", "bare", "stuck", "desk before", "desk", "dusk",
                                      "late")):
            cls.paired(key, key.split()[0], f"{number + 1:x}00000",
                       end="leave" if " " in key else None)
        for key, first, sound, picture, *lasts in (
                ("laptop", "08:00", "08:05", ("08:00:02", "08:04:58")),
                ("laptop", "09:00", "09:05", ("09:00", "09:04:57")),
                ("laptop", "09:55", "10:00", ("09:55", "10:00")),
                ("laptop", "10:00", "10:05", ("10:00", "10:04:59")),
                ("laptop", "10:05", "10:10", None),
                ("slow", "12:00", "12:05", ("12:00", "12:05"), 295),
                ("slower", "12:00", "12:05", ("12:00", "12:05"), 294),
                ("phone", "13:00", "13:05", None),
                ("old", "14:00", "14:05", ("14:00", "14:05")),
                ("cut", "15:00", "15:05", ("15:00", None), 300),
                ("cut", "15:05", "15:10", None),
                ("damaged", "16:00", "16:05", ("16:00", "16:05"), 0),
                ("damaged", "16:05", "16:10", ("16:05", "16:10")),
                ("stuck", "17:00", "17:05", ("17:00", "17:05"), "timeout"),
                ("desk before", "18:00", "18:05", ("18:00:02", "18:04:58")),
                ("desk", "18:30", "18:35", ("18:30", "18:35")),
                ("dusk", "00:00", "00:05", None),
                ("night", "00:00", "00:05", None),
                ("late", "23:55", "24:00:05", None)):
            cls.filed(key, "a", DAY + clock(first), DAY + clock(sound))
            if picture:
                begin, ended = (text and DAY + clock(text) for text in picture)
                cls.filed(key, "v", begin, ended, *lasts)
        cls.filed("dusk", "v", DAY - 300, DAY)
        cls.filed("night", "v", DAY - 300, DAY + 5)
        cls.store.mark_pruned(cls.store.segment(
            cls.who["old"], ring.segment_name("v", DAY + clock("14:00"))))
        cls.met("laptop", "09:02", "09:04", "Good morning.")
        cls.met("bare", "17:00", "17:30", "Good evening.")
        # A picture that has not come long after its sound does not come any more.
        cls.store.clock = itertools.count(2_000_000).__next__

    @classmethod
    def filed(cls, key, track, begin, ended, lasts=None):
        """One file, which holds pictures for so many seconds, or until its end, or for which the
        server fails with a word."""
        name = ring.segment_name(track, begin)
        cls.store.record_segment(cls.who[key], "acme", name, track, begin, 1000, "0" * 64,
                                 ended=ended)
        if track == ring.AUDIO:
            cls.store.note_sound(cls.who[key], "acme", name, begin, "0" * 64,
                                 {"far": 0, "near": 0, "seconds": ended - begin})
        else:
            cls.lasts[cls.who[key], name] = ended - begin if lasts is None else lasts

    @classmethod
    def cut(cls, path, offset, width, ffmpeg):
        """In place of `timeline.cut_frame`, which gives nothing behind the last picture."""
        own = cls.lasts[Path(path).parts[-3], Path(path).name]
        if isinstance(own, str):
            raise timeline.TimelineError(own, "it failed")
        return super().cut(path, offset, width, ffmpeg) if offset < own else b""

    STEPS = """
    function number(name) {
      return bars().findIndex(function (bar) { return bar.name === name; });
    }
    function chosen(address) {
      return new URLSearchParams(address).get("at");
    }
    async function opened(name, from) {
      const address = link("acme", 0, WHO[name], from);
      if (chosen(address) !== chosen(location.hash.slice(1))) {
        await after(function () { location.hash = address; });
      }
    }
    /* What stands there once `act` was a while ago, and what the page asked for since. */
    async function rests(act) {
      asked.length = 0;
      act();
      await sleep(1500);
      return { address: location.hash.slice(1), asked: asked.slice(),
               says: one("#trouble").textContent, picture: !one("#picture").hidden };
    }
    seen.table = [];
    for (const [name, from, key, shift] of TABLE) {
      await opened(name, from);
      seen.table.push(await rests(function () { press(number(name), key, shift); }));
    }

    /* Beside the moment a stretch is chosen that begins on the day before, so the page has the
       recordings from there on. */
    await go(link("acme", 0, WHO.night, "00:01") + "&from=" + (/*DAY*/ - 300) + "&to=" +
      (/*DAY*/ + 30) + "&clients=" + WHO.night);
    seen.before = await rests(function () { press(number("night"), "Home"); });

    /* The line under the bars, while the pointer rests where the person has clicked. */
    const laptop = all("#bars .bar")[number("laptop")];
    function pointer(kind) {
      const box = laptop.querySelector("svg").getBoundingClientRect();
      laptop.dispatchEvent(new PointerEvent(kind, { bubbles: true, clientY: box.top + 5,
        clientX: box.left + clock("09:01") * box.width / 86400 }));
      return one("#under").textContent;
    }
    async function line(act) {
      pointer("pointermove");
      click(number("laptop"), "09:01");
      const found = [one("#under").textContent];
      await rests(act);
      return found.concat(one("#under").textContent, pointer("pointermove"),
                          pointer("pointerleave"));
    }
    seen.line = [
      await line(function () { press(number("laptop"), "ArrowRight", true); }),
      await line(function () { press(number("laptop"), "Home"); }),
      await line(function () {
        document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "j", bubbles: true }));
      })
    ];

    /* One thing and then another, while the server has not answered the first one yet. It answers
       the requests of `kind` in their order, with a while between them. */
    const asks = window.fetch;
    async function both(kind, first, second) {
      const waits = [];
      window.fetch = async function (address, more) {
        if (String(address).includes(kind)) {
          await new Promise(function (resolve) { waits.push(resolve); });
        }
        return asks.call(window, address, more);
      };
      first();
      await sleep(400);
      second();
      await sleep(400);
      window.fetch = asks;
      asked.length = 0;
      for (const answers of waits) {
        answers();
        await sleep(400);
      }
      return Object.assign(await rests(function () { }), { asked: [], many: waits.length });
    }
    await opened("laptop", "09:01");
    seen.pixel = 86400 / laptop.querySelector("svg").getBoundingClientRect().width;
    function end() { press(number("laptop"), "End"); }
    seen.both = {
      home: await both("/pieces", end, function () { press(number("laptop"), "Home"); }),
      click: await both("/pieces", end, function () { click(number("laptop"), "09:03"); }),
      picture: await both("/frame", end, function () { click(number("laptop"), "08:03"); })
    };
    window.fetch = function (address, more) {
      return String(address).includes("/pieces") ? Promise.reject(new TypeError("no answer"))
        : asks.call(window, address, more);
    };
    seen.none = await rests(function () { press(number("laptop"), "End"); });
    """.replace("TABLE", json.dumps([row[:4] for row in KEYS]))

    def test_a_key_leads_to_the_first_or_the_last_moment_that_has_a_picture(self):
        for row, (name, first, key, _, moments, says, *whose) in enumerate(self.KEYS):
            with self.subTest(name=name, first=first, key=key):
                step = self.shown(self.seen["table"][row])
                asked = self.who[whose[0] if whose else name]
                self.assertEqual((step["at"], step["client"]), (clock(moments[-1]), asked))
                self.assertEqual(step["asked"], [
                    ("frame", [asked], [clock(moment)]) for moment in moments])
                self.assertEqual((step["says"], step["picture"]), (says, not says))

    def test_no_key_leads_out_of_the_day(self):
        """Also where the page has what was recorded before it."""
        step = self.shown(self.seen["before"])
        self.assertEqual((step["at"], step["says"], step["picture"]), (0, "", True))

    def test_the_line_under_the_bars_tells_of_the_moment_that_a_key_chose(self):
        """Until the pointer moves again. The last key chose the meeting."""
        for key, (clicked, then, moves, away) in zip(("ArrowRight", "Home", "j"),
                                                     self.seen["line"], strict=True):
            with self.subTest(key=key):
                self.assertEqual((then, moves), (away, clicked))
                self.assertNotEqual(then, clicked)

    def test_what_the_person_does_next_counts(self):
        """Also where the server has not yet said what there is to play, or not yet given the
        picture. A click falls on a whole pixel, which is some minutes of a narrow bar."""
        for name, many, moment in (("home", 2, "08:00:02"), ("click", 1, "09:03"),
                                   ("picture", 2, "08:03")):
            with self.subTest(then=name):
                step = self.shown(self.seen["both"][name])
                self.assertAlmostEqual(step["at"], clock(moment),
                                       delta=0 if name == "home" else self.seen["pixel"] + 1)
                self.assertEqual((step["many"], step["says"], step["picture"]), (many, "", True))

    def test_the_page_and_the_recorder_have_one_measure_of_how_long_a_file_takes_to_close(self):
        self.assertEqual(re.findall(r"const CLOSES = (\d+);", page.file("timeline.js").decode()),
                         [str(supervisor.STOP_SECONDS)])

    def test_where_the_server_does_not_say_it_the_last_second_is_chosen(self):
        step = self.shown(self.seen["none"])
        self.assertEqual((step["at"], step["says"]), (clock("10:09:59"), NOT_RECORDED))


if __name__ == "__main__":
    unittest.main()
