"""A click on the bar of a day on the server's page, as a headless Chrome takes it.

The bar of a whole day shows about a minute in each pixel, and it draws a pixel as recorded
when any second of that minute was. A click used to choose the moment at the pixel's left
edge and nothing else, so a click on a place that is drawn as recorded could be answered
with "Nothing was recorded at this moment." These tests hold that such a click chooses a
recorded moment of its pixel, and that every other click chooses what it chose before. The
keys of a bar are in `tests/test_page2_keys.py`.

The Chrome is the one of `tests/test_page_browser.py`, started the same way, and the page
is driven as in `tests/test_page_tasks_browser.py`: the server of the test sends the
page's script with lines of the test's own after it (`DRIVER`). They give the bar a width
at which one pixel is one minute, so that every place they click on is known, click, and
write into the page which moment each click chose.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.server import page, timeline
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store
from tests.test_page_browser import chrome, loaded

DAY = 1773446400  # 2026-03-14 00:00:00 UTC, the first second of the day that the page shows

NOT_RECORDED = "Nothing was recorded at this moment."
NO_FFMPEG = ("The server found no ffmpeg, which it needs to show a picture and to play a "
             "recording.")
"""What the page says of a moment that was recorded: the server of the test has no ffmpeg
to cut its picture with, and it looks for the recording before it looks for ffmpeg."""

RECORDED = (
    ("08:00:00", "08:58:57"),
    ("08:59:53", "09:30:00"),   # 56 seconds after the stretch before, as after a restart
    ("09:44:30", "09:44:31"),   # one second
    ("09:44:52", "09:44:53"),
    ("09:50:52", "09:50:53"),
    ("10:00:00", "10:10:20"),
    ("10:10:41", "10:30:00"),   # 21 seconds after the stretch before, within one minute
    ("23:50:00", "24:00:05"),   # its last file was written into the next day
)
"""The stretches that were recorded: the first second of each, and the first one after
it."""

CLICKS = {
    # A minute whose first second was recorded: that second, as before.
    "510": "08:30:00",
    "538": "08:58:00",
    "600": "10:00:00",
    "610": "10:10:00",
    # A minute whose first second was not recorded and that holds recorded seconds: the
    # first of them.
    "539": "08:59:53",
    "584": "09:44:30",
    # A minute without a recorded second: its first second, as before. The stretch before
    # it ended with the minute before, or the next one begins with the minute after.
    "570": "09:30:00",
    "575": "09:35:00",
    "599": "09:59:00",
    # The border of the bar, on the left and on the right of the drawing.
    "-1": "00:00:00",
    "1440": "23:59:59",
    # A pointer that is placed within its pixel: the moment under it where that one was
    # recorded, and else the nearest recorded moment of the pixel, on either side.
    "539.5": "08:59:53",
    "539.9375": "08:59:56",
    "538.96875": "08:58:56",
    "610.375": "10:10:19",
    "610.625": "10:10:41",
    "610.5": "10:10:19",        # as far from both: the earlier one
    "570.5": "09:30:30",
    "599.5": "09:59:30",
}
"""Where a click lands on the bar, in pixels from the left edge of its drawing, each of
which is a minute, and the moment that the click chooses."""

DRIVER = """
(function () {
  const seen = { chose: {} };
  function sleep(ms) {
    return new Promise(function (resolve) { setTimeout(resolve, ms); });
  }
  function one(selector) {
    return document.querySelector(selector);
  }
  async function until(found) {
    for (let tries = 0; tries < 200 && !found(); tries += 1) {
      await sleep(50);
    }
  }
  async function drive() {
    await until(function () { return one(".bar"); });
    const bar = one(".bar");
    const drawing = bar.querySelector("svg");
    /* A day of 1440 minutes on 1440 pixels, which begin at whole pixels of the page. The
       bar has a border of one pixel on each side of its drawing. */
    bar.style.width = "1442px";
    bar.style.marginLeft = (Math.ceil(drawing.getBoundingClientRect().left) -
      drawing.getBoundingClientRect().left) + "px";
    const box = drawing.getBoundingClientRect();
    seen.box = [box.left, box.width];
    function chosen() {
      return Number(bar.getAttribute("aria-valuenow"));
    }
    /* A click with the pointer `pixels` to the right of where the drawing began when the
       clicks began. A Chrome gives a click whole pixels of the page. A browser that gives
       parts of one is stood in for by an event that carries such a number. */
    function click(pixels) {
      let event = new MouseEvent("click",
        { clientX: box.left + pixels, clientY: box.top + 5, bubbles: true });
      if (!Number.isInteger(box.left + pixels)) {
        event = new Event("click", { bubbles: true });
        Object.defineProperty(event, "clientX", { value: box.left + pixels });
      }
      bar.dispatchEvent(event);
      return chosen();
    }
    async function answered(pixels) {
      const chose = click(pixels);
      await until(function () { return one("#trouble").textContent; });
      return [chose, one("#trouble").textContent];
    }
    /*CLICKS*/.forEach(function (pixels) {
      seen.chose[pixels] = click(Number(pixels));
    });
    seen.gap = await answered(539);
    seen.empty = await answered(575);
    seen.within = await answered(510);
    /* The bar an eighth of a pixel further to the right: every pixel of the page now
       begins and ends in the middle of a second. */
    bar.style.marginLeft = (parseFloat(bar.style.marginLeft) + 0.125) + "px";
    seen.moved = drawing.getBoundingClientRect().left - box.left;
    seen.parts = [click(590), click(585.5)];
    seen.keys = ["Home", "ArrowLeft", "PageUp", "End"].map(function (key) {
      bar.dispatchEvent(new KeyboardEvent("keydown", { key: key, bubbles: true }));
      return chosen();
    });
  }
  drive().catch(function (fault) {
    seen.fault = String(fault && fault.stack || fault);
  }).then(function () {
    const report = document.createElement("pre");
    report.id = "driven";
    report.textContent = JSON.stringify(seen);
    document.body.appendChild(report);
  });
}());
"""


def moment(clock):
    """Seconds since 1970 for a time of the day that the page shows, written HH:MM:SS."""
    hours, minutes, seconds = (int(part) for part in clock.split(":"))
    return DAY + hours * 3600 + minutes * 60 + seconds


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Clicked(unittest.TestCase):
    """A server with one computer that recorded the stretches of `RECORDED`, and a Chrome
    that loads its page and clicks on the computer's bar."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        store = Store(root / "server.db")
        cls.addClassCleanup(store.close)
        store.add_job("acme", "Acme Ltd")
        laptop, _ = store.pair(store.invite("acme"), "laptop", "linux")
        for first, after in RECORDED:
            # One file for each period of the stretch, each with the end that its client
            # reported, so that the stretch ends at the second that is meant. The last
            # file may go on for some seconds after its period, as a recorder's does.
            begin, last = moment(first), moment(after)
            while begin < last:
                ended = ring.period_end(begin)
                if last <= ended + timeline.LATE_SECONDS:
                    ended = last
                store.record_segment(laptop.id, "acme", ring.segment_name("v", begin), "v",
                                     begin, 1000, "0" * 64, ended=ended)
                begin = ended
        cls.stretches = [(stretch["start"], stretch["end"])
                         for stretch in timeline.stretches(store, "acme")]

        # No ffmpeg is named, so no picture is cut: a moment that was recorded is told
        # from one that was not by the sentence that the page shows for it.
        service = Service(store, Archive(root), "owner-token-for-tests",
                          ffmpeg=str(root / "no-ffmpeg"))
        service.settings = {}
        server = make_server(service)
        cls.addClassCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        cls.addClassCleanup(server.shutdown)
        # A short path of its own: a Chrome keeps a socket under its profile, and the path
        # of a socket has a limit.
        home = Path(tempfile.mkdtemp(prefix="c"))
        cls.addClassCleanup(shutil.rmtree, home, True)
        served = page.file
        lines = DRIVER.replace("/*CLICKS*/", json.dumps(list(CLICKS))).encode()
        sent = mock.patch.object(page, "file", lambda name: served(name) + (
            lines if name == "page.js" else b""))
        sent.start()
        cls.addClassCleanup(sent.stop)
        found = loaded(chrome(), home, f"http://127.0.0.1:{server.server_address[1]}/"
                                       f"#ticket={service.page.ticket()}&job=acme&day=2026-03-14")
        (driven,) = [element for element in found if element.attrs.get("id") == "driven"]
        cls.seen = json.loads("".join(driven.strings()))

    def test_the_stretches_are_those_that_the_clicks_are_made_for(self):
        self.assertNotIn("fault", self.seen)
        self.assertEqual(self.stretches,
                         [(moment(first), moment(after)) for first, after in RECORDED])
        left, width = self.seen["box"]
        self.assertEqual((left, width), (int(left), 1440), "a pixel of the bar is no minute")

    def test_a_click_chooses_the_moment_under_it_or_the_nearest_recorded_one_of_its_pixel(
            self):
        self.assertEqual(sorted(self.seen["chose"]), sorted(CLICKS))
        for pixels, clock in CLICKS.items():
            with self.subTest(pixels=pixels, clock=clock):
                self.assertEqual(self.seen["chose"][pixels] - DAY, moment(clock) - DAY)

    def test_a_click_into_a_minute_that_is_drawn_as_recorded_is_answered_as_recorded(self):
        """The minute in which the recording began again 56 seconds after it had ended:
        its first second was not recorded."""
        self.assertEqual(self.seen["gap"], [moment("08:59:53"), NO_FFMPEG])

    def test_a_click_into_a_minute_in_which_nothing_is_drawn_is_answered_as_before(self):
        self.assertEqual(self.seen["empty"], [moment("09:35:00"), NOT_RECORDED])

    def test_a_click_on_a_recorded_moment_is_answered_as_before(self):
        self.assertEqual(self.seen["within"], [moment("08:30:00"), NO_FFMPEG])

    def test_a_second_of_which_a_pixel_shows_a_part_is_one_of_the_pixel(self):
        """With the bar an eighth of a pixel further right, a pixel shows the minute from
        7.5 seconds before its own. The one recorded second at 09:50:52 is half in the
        pixel of 09:50 and is all that this pixel shows, and the one at 09:44:52 is half in
        the pixel of 09:45, where the pointer is placed in the pixel's middle."""
        self.assertEqual(self.seen["moved"], 0.125)
        self.assertEqual(self.seen["parts"], [moment("09:50:52"), moment("09:44:52")])

    def test_the_keys_lead_to_recorded_moments(self):
        """Home and End lead to where the recording of the day begins and ends. A step back
        from its first moment leads nowhere, and a page key is not the bar's: the moment
        stays with both."""
        self.assertEqual(self.seen["keys"], [moment(clock) for clock in (
            "08:00:00", "08:00:00", "08:00:00", "23:59:59")])


if __name__ == "__main__":
    unittest.main()
