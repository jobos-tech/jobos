"""The bars of a day on the server's page, as a headless Chrome draws them and takes a click.

A computer that was paired anew has several pairings, and the page draws one bar for it with
what all of them recorded. Which pairings are one computer is the server's rule, which
`tests/test_page2_computers.py` holds. Here the page has to show it, and to ask for the
picture and the recording of a moment by the pairing that recorded it.

The Chrome is the one of `tests/test_page_browser.py`, started the same way, and the page is
driven as in `tests/test_page_tasks_browser.py`: the server of the test sends the page's
script with lines of the test's own after it (`DRIVER`), which click where a person would
and write what the page showed into the page, where the test reads it.

No ffmpeg is needed. The server cuts no picture here: a stand-in answers with a picture of
one color, and the color is the first six digits of the pairing's identifier, which the test
gave it. So the color on the page says whose picture it is.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import itertools
import json
import re
import shutil
import struct
import tempfile
import threading
import unittest
import zlib
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

from jobos import ring
from jobos.server import deletion, downloads, meetings, page, play, timeline, transcribe
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store
from tests.test_page_browser import UNTIL, chrome, driven, loaded

DAY = 1773446400  # 2026-03-14 00:00:00 UTC, the first second of the first day of the records

# The end of an address that names a moment of a computer which has no bar. The page opens with no
# moment chosen then, and otherwise with the newest one.
NONE_CHOSEN = f"&client=c_0&at={DAY}"

NOT_RECORDED = "Nothing was recorded at this moment."
NO_FFMPEG = ("The server found no ffmpeg, which it needs to show a picture and to play a "
             "recording.")

DRIVER = """
(function () {
  const WHO = /*WHO*/;
  const seen = {};
  /*UNTIL*/
  const asked = [];
  const real = window.fetch;
  window.fetch = function (address, more) {
    asked.push(String(address));
    return real.call(window, address, more);
  };
  function one(selector) {
    return document.querySelector(selector);
  }
  function all(selector) {
    return Array.from(document.querySelectorAll(selector));
  }
  /* The seconds since midnight for a time of the day, written HH:MM or HH:MM:SS. */
  function clock(text) {
    const parts = text.split(":").map(Number);
    return parts[0] * 3600 + parts[1] * 60 + (parts[2] || 0);
  }
  /* The address of a moment, or of a day on which none is chosen. The days are counted from the
     first one of the records. */
  function link(job, day, client, text) {
    return "job=" + job + "&day=2026-03-" + (14 + day) + "&client=" + (client || "c_0") +
      "&at=" + (/*DAY*/ + day * 86400 + clock(text || "00:00"));
  }
  /* Open an address in this tab, and wait until the day that it names is drawn. */
  async function go(address) {
    const before = one("#bars").firstChild;
    location.hash = address;
    await until("the bars of another day", function () {
      return one("#bars").firstChild !== before;
    });
  }
  function spans(row, kind) {
    return Array.from(row.querySelectorAll(kind)).map(function (drawn) {
      const from = Number(drawn.getAttribute("x"));
      return [from, from + Number(drawn.getAttribute("width"))];
    });
  }
  function bars() {
    return all("#bars .row").map(function (row) {
      const which = row.querySelector(".which");
      const now = row.querySelector(".now");
      return {
        name: row.querySelector(".computer").firstChild.textContent,
        which: which && which.textContent,
        stretches: spans(row, ".stretch"),
        meetings: spans(row, ".meeting"),
        now: now.getAttribute("visibility") === "visible" ? Number(now.getAttribute("x1")) : null
      };
    });
  }
  /* A click on the bar of that number, on the place of a time of the day. */
  function click(number, text) {
    const bar = all("#bars .bar")[number];
    const box = bar.querySelector("svg").getBoundingClientRect();
    bar.dispatchEvent(new MouseEvent("click", { bubbles: true, clientY: box.top + 5,
      clientX: box.left + clock(text) * box.width / 86400 }));
  }
  function press(number, key, shift) {
    const event = new KeyboardEvent("keydown",
      { key: key, shiftKey: Boolean(shift), bubbles: true, cancelable: true });
    all("#bars .bar")[number].dispatchEvent(event);
    return event;
  }
  function color() {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 1;
    const context = canvas.getContext("2d");
    context.drawImage(one("#picture"), 0, 0, 1, 1);
    return Array.from(context.getImageData(0, 0, 1, 1).data.slice(0, 3));
  }
  /* What the page shows once the server has answered for the moment that `act` chose, and
     what the page asked the server for until then. An address that is opened is followed a
     little later, and until the page asks, it still shows the moment before. */
  async function after(act) {
    const picture = one("#picture");
    const trouble = one("#trouble");
    const before = picture.getAttribute("src");
    asked.length = 0;
    act();
    await until("the picture of a moment, or why there is none", function () {
      return asked.length && (trouble.textContent || (!picture.hidden && picture.complete &&
        picture.getAttribute("src") !== before));
    });
    return {
      address: location.hash.slice(1),
      asked: asked.slice(),
      trouble: trouble.textContent,
      color: picture.hidden ? null : color(),
      moment: one("#moment").textContent,
      now: bars().map(function (bar) { return bar.now; })
    };
  }
  async function drive() {
    await until("the first bar", function () { return one(".bar"); });
    /*STEPS*/
  }
  run(drive);
}());
"""


def clock(text):
    """The seconds since midnight for a time of the day, written HH:MM or HH:MM:SS."""
    hours, minutes, seconds = (int(part) for part in (text + ":00:00").split(":")[:3])
    return hours * 3600 + minutes * 60 + seconds


def painted(width, height, color):
    """A picture of one color, as a PNG."""
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))
    rows = (b"\0" + bytes(color) * width) * height
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def color(client):
    """The color of a pairing's pictures: what the first six digits of its identifier say."""
    return list(bytes.fromhex(client.removeprefix("c_")[:6]))


class Driven(unittest.TestCase):
    """A server with the records that a class writes, and a Chrome that loads its page and
    does there what `STEPS` says."""

    LINES = DRIVER      # what the page's script is followed by, with `STEPS` in it
    STEPS = ""
    START = "job=acme&day=2026-03-14" + NONE_CHOSEN     # what the address says after the ticket
    BUDGET = 120_000    # the milliseconds of the page's own time after which it is read
    READ_ONLY = False   # whether the page is signed in with a key that changes nothing

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        # Every look at the clock is a second later, so each pairing is newer than the last.
        cls.store = Store(cls.root / "server.db", clock=itertools.count(1_000_000).__next__)
        cls.addClassCleanup(cls.store.close)
        cls.store.add_job("acme", "Acme Ltd")
        cls.store.add_job("globex")
        cls.who = {}
        cls.records()
        # A server that has sound which is not measured lists the meetings only with an ffprobe,
        # and says so in the place of the list where it finds none (`meetings.listed`). The page
        # then shows no day. So the sound of a class is measured when it is recorded, and the
        # class passes on a computer without ffprobe as well.
        if cls.store.unmeasured(1):
            raise AssertionError("the records of this class hold sound that is not measured")

        cls.service = Service(cls.store, Archive(cls.root), "owner-token-for-tests",
                              ffmpeg=str(cls.root / "no-ffmpeg"))
        cls.service.settings = {}
        cls.service.downloads = downloads.Downloads(cls.store, cls.service.archive)
        server = make_server(cls.service)
        cls.addClassCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        cls.addClassCleanup(server.shutdown)
        cls.port = server.server_address[1]
        # A short path of its own: a Chrome keeps a socket under its profile, and the path
        # of a socket has a limit.
        cls.home = Path(tempfile.mkdtemp(prefix="c"))
        cls.addClassCleanup(shutil.rmtree, cls.home, True)
        served = page.file
        lines = (cls.LINES.replace("/*UNTIL*/", UNTIL).replace("/*STEPS*/", cls.steps())
                 .replace("/*DAY*/", str(DAY)).replace("/*WHO*/", json.dumps(cls.who))).encode()
        for stand_in in (
                mock.patch.object(page, "file", lambda name: served(name) + (
                    lines if name == "page.js" else b"")),
                mock.patch.object(timeline, "cut_frame", cls.cut),
                # As `play.begin` tells a server that starts where it makes a recording to play.
                mock.patch.object(play, "_where", cls.root / "play")):
            stand_in.start()
            cls.addClassCleanup(stand_in.stop)
        cls.load()

    @classmethod
    def records(cls):
        """Write what the class needs before the server listens."""

    @classmethod
    def steps(cls):
        """`STEPS`, for a class that fills in what it learns when it writes the records."""
        return cls.STEPS

    @classmethod
    def load(cls):
        cls.seen = cls.opened()

    @classmethod
    def opened(cls, load=loaded):
        """What the lines of the test's own found in the page of `START`."""
        return driven(load(chrome(), cls.home,
                           f"http://127.0.0.1:{cls.port}/"
                           f"#ticket={cls.service.page.ticket(cls.READ_ONLY)}&{cls.START}",
                           cls.BUDGET))

    @staticmethod
    def cut(path, offset, width, ffmpeg):
        """In place of `timeline.cut_frame`: a picture in the color of the pairing whose
        recording lies at `path`."""
        return painted(16, 9, color(Path(path).parts[-3]))

    @classmethod
    def paired(cls, key, name, digits, job="acme", end=None):
        """Pair a computer, and call the pairing `key` in the steps and in the tests. Its
        identifier is made of the six `digits`, so the test says how the identifiers are
        ordered. `end` ends the pairing: with `leave` or with `revoke`."""
        with mock.patch("jobos.server.store.secrets.token_hex", return_value=digits * 2):
            client, _ = cls.store.pair(cls.store.invite(job), name, "linux")
        if end:
            getattr(cls.store, end)(client.id)
        cls.who[key] = client.id

    @classmethod
    def recorded(cls, key, first, after, job="acme", day=0):
        """Record a stretch of a pairing: a file for each period, each with the end that its
        client reports. `after` is the first second after the stretch."""
        begin, last = (DAY + day * 86400 + clock(text) for text in (first, after))
        while begin < last:
            ended = min(last, ring.period_end(begin))
            cls.store.record_segment(cls.who[key], job, ring.segment_name("v", begin), "v",
                                     begin, 1000, "0" * 64, ended=ended)
            begin = ended

    @classmethod
    def met(cls, key, first, after, words, job="acme"):
        """A meeting of a pairing, with a transcript of one turn seven minutes after the
        meeting's first second. Its computer told of a call for all of that time."""
        start, end = DAY + clock(first), DAY + clock(after)
        client = cls.who[key]
        cls.store.set_meetings(job, client, start,
                               [{"start": start, "end": end, "sound": "0" * 64}])
        cls.store.calls.note(client, {"since": start, "ended": end})
        (meeting,) = [meeting for meeting in cls.store.meetings(job)
                      if meeting["client"] == client]
        kept = transcribe.kept(cls.root, job, meeting["id"])[0]
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(json.dumps({"input": "0" * 64, "turns": [
            {"start": start + 420, "end": start + 425, "side": "them", "text": words}]}),
            encoding="utf-8")
        cls.store.mark_meeting(job, meeting["id"], "ready")

    def step(self, name):
        return self.shown(self.seen[name])

    def shown(self, step):
        """What a step showed, with the pairing and the moment that the address names then.
        The moment is in seconds since midnight, and `asked` lists the pictures and the
        recordings that the page asked for: the kind, the pairings and the moment."""
        found = dict(step)
        address = dict(parse_qsl(found["address"]))
        found["client"], found["at"] = address.get("client"), int(address.get("at", DAY)) - DAY
        found["asked"] = []
        for url in map(urlsplit, step["asked"]):
            kind = url.path.rpartition("/")[2]
            if kind in ("frame", "play"):
                query = parse_qsl(url.query)
                found["asked"].append((
                    kind, [value for name, value in query if name == "client"],
                    [int(value) - DAY for name, value in query if name == "at"]))
        return found


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class InVain(Driven):
    """Two waits for what does not come: one in a function that the page calls, and the page
    catches what is thrown there, and one in the steps themselves."""

    @classmethod
    def records(cls):
        cls.paired("laptop", "laptop", "e00000")
        cls.recorded("laptop", "08:00", "09:00")

    STEPS = """
    seen.first = "a bar";
    const asks = window.fetch;
    window.fetch = async function () {
      await until("an answer that nobody gives", function () { return false; });
    };
    one("#later").click();
    await sleep(11000);
    window.fetch = asks;
    seen.second = "the page goes on";
    await until("a second bar", function () { return all("#bars .bar").length > 1; });
    seen.third = "the steps go on";
    """

    @classmethod
    def load(cls):
        def kept(*given):
            cls.elements = loaded(*given)
            return cls.elements
        cls.raised = None
        try:
            cls.opened(kept)
        except AssertionError as error:
            cls.raised = str(error)

    def test_a_wait_that_runs_out_ends_the_steps_and_fails_the_test_by_its_name(self):
        """The first name stands: what goes wrong after it can follow from it."""
        self.assertEqual((self.raised or "").splitlines()[:1],
                         ["a step on the page failed: Error: waited in vain for an answer that "
                          "nobody gives (last step: first)"])
        (left,) = [element for element in self.elements if element.attrs.get("id") == "driven"]
        seen = json.loads("".join(left.strings()))
        self.assertEqual(seen.get("second"), "the page goes on")
        self.assertNotIn("third", seen)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OneComputer(Driven):
    """A laptop that was paired three times and recorded under each pairing in turn, and a
    desk that was paired twice."""

    # What the meetings of the laptop heard, by the pairing.
    HEARD = {"left": "The first call.", "revoked": "The second call.",
             "force": "The third call.", "desk-left": "Good night."}

    @classmethod
    def records(cls):
        # The order of the identifiers is neither that of the pairings nor that of time.
        cls.paired("left", "laptop", "e00000", end="leave")
        cls.paired("revoked", "laptop", "0000e0", end="revoke")
        cls.paired("force", "laptop", "00a000")
        cls.paired("desk-left", "desk", "808000", end="leave")
        cls.paired("desk-force", "desk", "008080")
        cls.recorded("left", "08:00", "09:57")
        cls.recorded("revoked", "10:01", "11:00")
        cls.recorded("force", "13:00", "14:00")
        cls.recorded("desk-left", "15:00", "23:59")
        cls.recorded("desk-force", "09:00", "10:00", day=1)
        # A meeting is widened by a period at each end. So one can begin before its pairing
        # recorded anything, and reach into a meeting of the pairing before.
        for key, first, after in (("left", "09:20", "10:00"), ("revoked", "09:55", "10:45"),
                                  ("force", "12:55", "13:40"), ("desk-left", "23:30", "24:05")):
            cls.met(key, first, after, cls.HEARD[key])

    STEPS = """
    function meetings() {
      return all("#meetings button");
    }
    /* The meetings that are marked as the one shown, by their place in the list, and what
       is shown of one, once its transcript has come and the page has marked it again. */
    async function heard(step) {
      await until("the words of a transcript", function () { return one("#turns .words"); });
      step.current = meetings().map(function (button, number) {
        return button.getAttribute("aria-current") === "true" ? number : null;
      }).filter(function (number) { return number !== null; });
      step.words = all("#turns .words").map(function (words) { return words.textContent; });
      return step;
    }
    seen.bars = bars();
    seen.before = await after(function () { click(1, "07:00"); });
    for (const at of ["08:30", "10:30", "13:30"]) {
      seen["click " + at] = await after(function () { click(1, at); });
      seen["play " + at] = await after(function () { one("#play").click(); });
    }
    seen.gap = await after(function () { click(1, "11:30"); });
    seen["play gap"] = one("#play").disabled;
    seen.later = await after(function () { click(1, "18:00"); });

    seen.second = await heard(await after(function () { meetings()[1].click(); }));
    seen.stays = await heard(await after(function () {
      location.hash = link("acme", 0, WHO.left, "09:58");
    }));
    seen.first = await heard(await after(function () { meetings()[0].click(); }));
    seen["first stays"] = await heard(await after(function () {
      location.hash = link("acme", 0, WHO.left, "09:59");
    }));
    asked.length = 0;
    meetings()[0].click();
    await sleep(100);
    seen["asked again"] = asked.filter(function (address) {
      return address.indexOf("/meetings/") >= 0;
    });
    seen.third = await heard(await after(function () { meetings()[2].click(); }));
    seen.turn = await after(function () { one("#turns .turn").click(); });
    seen.both = await heard(await after(function () {
      location.hash = link("acme", 0, WHO.left, "09:58");
    }));
    seen.over = await heard(await after(function () {
      location.hash = link("acme", 0, WHO.left, "10:00");
    }));
    seen.third = await heard(await after(function () { meetings()[2].click(); }));
    seen.within = await heard(await after(function () { click(1, "10:30"); }));

    /* Links that were made before the computer was paired anew, and one that names the
       pairing in force for what an earlier one recorded. */
    await go(link("acme", 1));
    seen["another day"] = bars();
    seen.old = await after(function () {
      location.hash = link("acme", 0, WHO.left, "08:45");
    });
    seen.key = await after(function () { press(1, "ArrowRight"); });
    seen.moved = await after(function () {
      location.hash = link("acme", 0, WHO.left, "13:15");
    });
    seen.edge = await after(function () {
      location.hash = link("acme", 0, WHO.left, "13:00:00");
    });
    await go(link("acme", 1));
    seen.unrecorded = await after(function () {
      location.hash = link("acme", 0, WHO["desk-force"], "15:30");
    });
    seen.elsewhere = await after(function () {
      location.hash = "job=acme&day=2026-03-14&client=" + WHO["desk-force"] + "&at=" +
        (DAYS + 86400 + clock("09:30"));
    });
    seen["shown elsewhere"] = bars();
    seen.night = await after(function () { meetings()[0].click(); });
    """.replace("DAYS", str(DAY))

    def showed(self, name, key, trouble=""):
        """Whether a step asked for one picture, of that pairing and of the moment in the
        address, and the address and the page show that pairing's."""
        step = self.step(name)
        client = self.who[key]
        self.assertEqual(step["asked"], [("frame", [client], [step["at"]])])
        self.assertEqual((step["client"], step["trouble"], step["color"]),
                         (client, trouble, None if trouble else color(client)))
        return step["at"]

    def test_a_computer_has_one_bar_with_what_all_its_pairings_recorded(self):
        """The bars are in the order of the names, whatever was recorded first."""
        desk, laptop = self.seen["bars"]
        self.assertEqual([(bar["name"], bar["which"]) for bar in (desk, laptop)],
                         [("desk", None), ("laptop", None)])
        self.assertEqual(laptop["stretches"], [[clock("08:00"), clock("09:57")],
                                               [clock("10:01"), clock("11:00")],
                                               [clock("13:00"), clock("14:00")]])
        self.assertEqual(desk["stretches"], [[clock("15:00"), clock("23:59")]])

    def test_the_bar_has_the_meetings_of_all_the_pairings(self):
        desk, laptop = self.seen["bars"]
        self.assertEqual(laptop["meetings"], [[clock("09:20"), clock("10:00")],
                                              [clock("09:55"), clock("10:45")],
                                              [clock("12:55"), clock("13:40")]])
        self.assertEqual(desk["meetings"], [[clock("23:30"), clock("24:00")]])

    def test_a_day_with_a_meeting_of_one_pairing_and_a_recording_of_another_has_one_bar(self):
        """The meeting of the evening before reaches into the day."""
        (desk,) = self.seen["another day"]
        self.assertEqual((desk["name"], desk["which"]), ("desk", None))
        self.assertEqual(desk["stretches"], [[clock("09:00"), clock("10:00")]])
        self.assertEqual(desk["meetings"], [[0, clock("00:05")]])

    def test_a_click_into_a_stretch_shows_the_picture_of_the_pairing_that_recorded_it(self):
        for text, key in (("08:30", "left"), ("10:30", "revoked"), ("13:30", "force")):
            with self.subTest(clock=text):
                at = self.showed("click " + text, key)
                # A pixel of the bar is about two minutes.
                self.assertAlmostEqual(at, clock(text), delta=180)
                self.assertEqual(self.step("click " + text)["now"], [None, at])
                self.assertTrue(self.step("click " + text)["moment"].startswith("laptop, "))

    def test_the_recording_is_played_from_the_same_pairing(self):
        for text, key in (("08:30", "left"), ("10:30", "revoked"), ("13:30", "force")):
            with self.subTest(clock=text):
                step = self.step("play " + text)
                self.assertEqual(step["asked"], [("play", [self.who[key]], [step["at"]])])
                self.assertEqual(step["client"], self.who[key])

    def test_where_nothing_was_recorded_the_pairing_that_recorded_last_before_is_asked(self):
        self.assertAlmostEqual(self.showed("gap", "revoked", NOT_RECORDED), clock("11:30"),
                               delta=180)
        self.assertTrue(self.seen["play gap"], "there is nothing to play, and the button is gray")
        self.showed("later", "force", NOT_RECORDED)

    def test_before_the_first_stretch_the_pairing_that_stands_for_the_computer_is_asked(self):
        self.showed("before", "force", NOT_RECORDED)

    def test_the_meeting_whose_button_was_pressed_is_the_one_that_is_shown(self):
        """The laptop's second meeting begins while its earlier pairing still recorded, and
        within the earlier pairing's meeting. The picture is the one that was recorded
        then, and the transcript is that of the second meeting, also after the moment has
        moved within both."""
        self.assertEqual(self.showed("second", "left"), clock("09:55"))
        self.assertEqual(self.showed("stays", "left", NOT_RECORDED), clock("09:58"))
        for name in ("second", "stays"):
            with self.subTest(step=name):
                self.assertEqual(self.step(name)["current"], [1])
                self.assertEqual(self.step(name)["words"], [self.HEARD["revoked"]])
        self.assertEqual(self.showed("first", "left"), clock("09:20"))
        self.assertEqual(self.showed("first stays", "left", NOT_RECORDED), clock("09:59"))
        for name in ("first", "first stays"):
            with self.subTest(step=name):
                self.assertEqual(self.step(name)["current"], [0])
                self.assertEqual(self.step(name)["words"], [self.HEARD["left"]])
        self.assertEqual(self.seen["asked again"], [], "a transcript that is shown already")

    def test_a_moment_within_a_meeting_shows_it_without_its_button(self):
        """Where two hold the moment and neither is shown yet, it is the one that began
        first, and a meeting ends before its last second."""
        for name, number, key in (("within", 1, "revoked"), ("both", 0, "left"),
                                  ("over", 1, "revoked")):
            with self.subTest(step=name):
                self.assertEqual(self.step(name)["current"], [number])
                self.assertEqual(self.step(name)["words"], [self.HEARD[key]])

    def test_a_meeting_that_begins_before_its_pairing_recorded_is_shown_as_well(self):
        """From where the recording begins."""
        self.assertEqual(self.showed("third", "force"), clock("13:00"))
        self.assertEqual(self.step("third")["current"], [2])
        self.assertEqual(self.step("third")["words"], [self.HEARD["force"]])

    def test_a_turn_is_played_from_the_pairing_that_heard_it(self):
        step = self.step("turn")
        self.assertEqual(step["asked"], [("play", [self.who["force"]], [clock("13:02")])])

    def test_a_link_that_names_an_ended_pairing_opens_the_bar_of_its_computer(self):
        self.assertEqual(self.showed("old", "left"), clock("08:45"))
        self.assertEqual(self.step("old")["now"], [None, clock("08:45")])

    def test_a_key_moves_on_from_a_moment_of_an_ended_pairing(self):
        self.assertEqual(self.showed("key", "left"), clock("08:46"))

    def test_a_link_to_a_moment_that_another_pairing_recorded_shows_that_ones_picture(self):
        """From the first second of its stretch on."""
        self.assertEqual(self.showed("moved", "force"), clock("13:15"))
        self.assertEqual(self.step("moved")["now"], [None, clock("13:15")])
        self.assertEqual(self.showed("edge", "force"), clock("13:00"))

    def test_a_link_that_names_a_pairing_without_a_recording_of_the_day_opens_the_bar(self):
        self.assertEqual(self.showed("unrecorded", "desk-left"), clock("15:30"))
        self.assertEqual(self.step("unrecorded")["now"], [clock("15:30"), None])

    def test_a_link_to_a_moment_of_another_day_than_it_names_leads_to_that_day(self):
        """The bars are those of the day on which the moment lies."""
        self.assertEqual(self.showed("elsewhere", "desk-force"), 86400 + clock("09:30"))
        self.assertEqual([dict(bar, now=None) for bar in self.seen["shown elsewhere"]],
                         self.seen["another day"])
        self.assertEqual([bar["now"] for bar in self.seen["shown elsewhere"]
                          if bar["name"] == "desk"], [clock("09:30")])

    def test_a_meeting_of_the_evening_before_asks_the_pairing_that_held_it(self):
        self.assertEqual(self.showed("night", "desk-left", NOT_RECORDED), 86400)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class SeveralBars(Driven):
    """Two towers that are paired at the same time, a third pairing of that name that was made
    beside them and has ended, and a kiosk whose pairings recorded at the same time on some
    days."""

    START = "job=globex&day=2026-03-14" + NONE_CHOSEN

    # On each day the first second after what the kiosk's ended pairing recorded from 08:00,
    # and the first second that the pairing in force recorded, until 11:00: an overlap of an
    # hour, a pause, an overlap of ten seconds, one of eleven, and a pause of ten.
    DAYS = (("10:00:00", "09:00:00"),
            ("09:00:00", "09:30:00"),
            ("09:00:10", "09:00:00"),
            ("09:00:11", "09:00:00"),
            ("09:00:00", "09:00:10"))

    @classmethod
    def records(cls):
        for key, digits, end in (("tower-one", "f0f000", None), ("tower-two", "100000", None),
                                 ("tower-old", "808080", "leave")):
            cls.paired(key, "tower", digits, "globex", end)
        # The bar whose recording began first has the last stretch of the three, and the one
        # that comes second has a meeting that begins before any of them recorded.
        cls.recorded("tower-one", "07:00", "07:30", "globex")
        cls.recorded("tower-two", "08:00", "08:30", "globex")
        cls.recorded("tower-old", "09:00", "09:30", "globex")
        cls.recorded("tower-one", "10:00", "10:30", "globex")
        cls.met("tower-two", "06:50", "08:35", "Good morning.", "globex")
        cls.recorded("tower-one", "08:00", "09:00", "globex", 1)
        cls.paired("kiosk-first", "kiosk", "606060", "globex", "leave")
        cls.paired("kiosk-left", "kiosk", "a0a000", "globex", "leave")
        cls.paired("kiosk-force", "kiosk", "00a0a0", "globex")
        cls.recorded("kiosk-first", "07:00", "07:30", "globex", 1)
        for day, (after, first) in enumerate(cls.DAYS):
            cls.recorded("kiosk-left", "08:00", after, "globex", day)
            cls.recorded("kiosk-force", first, "11:00", "globex", day)

    STEPS = """
    seen.bars = [bars()];
    for (const key of ["tower-one", "tower-two", "tower-old"]) {
      const number = 2 + ["tower-one", "tower-two", "tower-old"].indexOf(key);
      seen[key] = await after(function () { click(number, "0" + (5 + number) + ":15"); });
    }
    seen["kiosk-left"] = await after(function () { click(0, "09:30"); });
    seen["kiosk-force"] = await after(function () { click(1, "09:30"); });
    seen.gap = await after(function () { click(1, "08:30"); });
    seen["link kiosk-left"] = await after(function () {
      location.hash = link("globex", 0, WHO["kiosk-left"], "09:45");
    });
    for (let day = 1; day < 5; day += 1) {
      await go(link("globex", day));
      seen.bars.push(bars());
    }
    await go(link("globex", 0, WHO["kiosk-first"], "09:45"));
    await sleep(500);
    seen.nobar = [one("#moment").textContent, one("#trouble").textContent,
                  bars().map(function (bar) { return bar.now; })];
    seen["link nobar"] = await after(function () {
      location.hash = link("globex", 0, WHO["kiosk-first"], "09:50");
    });
    await go(link("globex", 1));
    seen["link kiosk-first"] = await after(function () {
      location.hash = link("globex", 1, WHO["kiosk-first"], "07:15");
    });
    await go(link("globex", 2));
    for (const at of ["08:59:59", "09:00:00", "09:00:05"]) {
      seen["edge " + at] = await after(function () {
        location.hash = link("globex", 2, WHO["kiosk-left"], at);
      });
    }
    """

    def drawn(self, day, name):
        """The bars of that name on a day: the identifier beside the name, and the
        stretches."""
        return [(bar["which"], bar["stretches"]) for bar in self.seen["bars"][day]
                if bar["name"] == name]

    def test_two_computers_of_one_name_have_a_bar_each_in_the_order_of_their_recordings(self):
        """With their identifiers. The ended pairing of the name has a bar of its own as
        well, because nothing says which of the two it was."""
        self.assertEqual(self.drawn(0, "tower"), [
            (self.who["tower-one"], [[clock("07:00"), clock("07:30")],
                                     [clock("10:00"), clock("10:30")]]),
            (self.who["tower-two"], [[clock("08:00"), clock("08:30")]]),
            (self.who["tower-old"], [[clock("09:00"), clock("09:30")]])])
        self.assertEqual([bar["name"] for bar in self.seen["bars"][0]],
                         ["kiosk"] * 2 + ["tower"] * 3)

    def test_a_click_on_one_of_them_shows_its_own_picture(self):
        for number, key in enumerate(("tower-one", "tower-two", "tower-old")):
            with self.subTest(pairing=key):
                step = self.step(key)
                self.assertEqual((step["client"], step["color"]),
                                 (self.who[key], color(self.who[key])))
                self.assertEqual([now is not None for now in step["now"]],
                                 [place == 2 + number for place in range(5)])

    def test_a_computer_whose_pairings_recorded_at_the_same_time_has_a_bar_for_each(self):
        """On that day, and one bar on a day on which they did not, whatever another
        computer recorded then."""
        self.assertEqual(self.drawn(0, "kiosk"), [
            (self.who["kiosk-left"], [[clock("08:00"), clock("10:00")]]),
            (self.who["kiosk-force"], [[clock("09:00"), clock("11:00")]])])
        self.assertEqual(self.drawn(1, "kiosk"), [
            (None, [[clock("07:00"), clock("07:30")], [clock("08:00"), clock("09:00")],
                    [clock("09:30"), clock("11:00")]])])

    def test_a_click_on_such_a_bar_shows_the_picture_of_its_pairing(self):
        for key in ("kiosk-left", "kiosk-force"):
            for name in (key, "link " + key)[:2 if key == "kiosk-left" else 1]:
                with self.subTest(step=name):
                    step = self.step(name)
                    self.assertEqual((step["client"], step["color"]),
                                     (self.who[key], color(self.who[key])))
        step = self.step("gap")
        self.assertEqual((step["client"], step["trouble"]),
                         (self.who["kiosk-force"], NOT_RECORDED),
                         "the other pairing recorded then, and this bar is not its")

    def test_a_link_to_a_pairing_that_has_no_bar_on_such_a_day_chooses_nothing(self):
        """Neither of the computer's two bars is its. Where the day is shown already, the
        server is asked, and says that nothing was recorded."""
        self.assertEqual(self.seen["nobar"], ["No moment is chosen.", "", [None] * 5])
        first = self.who["kiosk-first"]
        step = self.step("link nobar")
        self.assertEqual((step["asked"], step["trouble"], step["now"]), (
            [("frame", [first], [clock("09:50")])], NOT_RECORDED, [None] * 5))
        step = self.step("link kiosk-first")
        self.assertEqual((step["client"], step["color"]), (first, color(first)))

    def test_pairings_that_overlap_as_the_files_of_one_recorder_do_have_one_bar(self):
        """A recorder goes on with a file until the next one is open, and the server believes
        an end of up to ten seconds after the file's period. So the recordings of two
        pairings of one computer can overlap by as much, where the later one sent the file
        that the earlier one had left. One second more is taken for two computers."""
        self.assertEqual([len(self.drawn(day, "kiosk")) for day in range(5)], [2, 1, 1, 2, 1])

    def test_a_day_has_two_bars_exactly_where_the_server_refuses_to_choose(self):
        """`timeline.holding` answers `several_clients` where two of the pairings that it is
        asked for recorded at the same time. It goes by the files around one moment and the
        page by the stretches of the day, and the two have one measure of it: where one
        pairing closely follows the other, no moment is refused and the day has one bar."""
        pairings = [self.who["kiosk-left"], self.who["kiosk-force"]]
        farthest = []
        for day, times in enumerate(self.DAYS):
            ended, began = (DAY + day * 86400 + clock(text) for text in times)
            refused = [0]
            for at in range(min(ended, began) - 20, max(ended, began) + 20):
                try:
                    timeline.holding(self.store, "globex", at, pairings)
                except timeline.TimelineError as error:
                    if error.code == "several_clients":
                        refused.append(abs(at - began))
            farthest.append(max(refused))
        self.assertEqual(farthest, [3600, 0, 0, 11, 0])
        for day, seconds in enumerate(farthest):
            with self.subTest(day=day):
                self.assertEqual(len(self.drawn(day, "kiosk")), 2 if seconds else 1)

    def test_where_two_overlap_the_later_one_is_asked(self):
        for at, key in (("08:59:59", "kiosk-left"), ("09:00:00", "kiosk-force"),
                        ("09:00:05", "kiosk-force")):
            with self.subTest(clock=at):
                step = self.step("edge " + at)
                self.assertEqual((step["at"] - 2 * 86400, step["client"], step["color"]),
                                 (clock(at), self.who[key], color(self.who[key])))
                self.assertEqual((step["asked"][0][1], step["trouble"]), ([self.who[key]], ""))

    def test_the_page_and_the_server_have_one_measure_of_it(self):
        self.assertEqual(re.findall(r"const LATE = (\d+);", page.file("timeline.js").decode()),
                         [str(timeline.LATE_SECONDS)])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NotKept(Driven):
    """A laptop that recorded from 08:00 to 12:00. The server deleted the pictures of the first
    hour for their age, and its owner had half an hour from 10:00 on deleted. It answers a moment
    of either with the same error, and only the message says which it was."""

    @classmethod
    def records(cls):
        cls.paired("laptop", "laptop", "e00000")
        cls.recorded("laptop", "08:00", "12:00")
        for segment in cls.store.kept(ring.VIDEO, DAY + clock("09:00")):
            cls.store.mark_pruned(segment)
        archive = Archive(cls.root)
        deletions = deletion.Deletions(cls.store, archive, meetings.Pass(cls.store, archive),
                                       cls.root, clock=lambda: DAY + clock("16:15"))
        # A deletion looks for pictures in the temporary directory, which here is the test's.
        with mock.patch.object(tempfile, "tempdir", str(cls.root)):
            deletions.by_owner("acme", {
                "from": DAY + clock("10:00"), "to": DAY + clock("10:30"),
                "within": {"from": DAY, "to": DAY + 86400}})

    STEPS = """
    for (const at of ["08:30", "10:15"]) {
      seen["click " + at] = await after(function () { click(0, at); });
      seen["play " + at] = one("#play").disabled;
    }
    """

    def told(self, at, reason):
        """Whether the page shows the server's sentence `reason`, and nothing else, for the
        picture of that moment, and offers no recording that would be played from it: the server
        answers a question for that with the same sentence."""
        found = self.step("click " + at)
        self.assertEqual([asked[0] for asked in found["asked"]], ["frame"])
        self.assertEqual((found["trouble"], found["color"]),
                         (f"The server answered: {reason}.", None))
        self.assertTrue(self.seen["play " + at], "the button is gray")

    def test_a_moment_that_was_deleted_is_shown_with_the_servers_sentence(self):
        self.told("10:15", "what was recorded at that time was deleted at a person's word on "
                           "2026-03-14 at 16:15 UTC")

    def test_a_moment_whose_picture_was_too_old_is_shown_with_the_servers_sentence(self):
        self.told("08:30", "the picture of that time is no longer kept; the server's setting "
                           "keep_video_days says for how many days video stays")


if __name__ == "__main__":
    unittest.main()
