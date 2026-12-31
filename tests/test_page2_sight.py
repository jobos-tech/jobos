"""Whether the picture of a moment and the button that plays from there are in sight together
on the server's page, as a headless Chrome lays it out in windows of three sizes.

The server, the Chrome and the lines that drive the page are those of
`tests/test_page2_bars.py`. The Chrome's window has the size that a class names. What the page
can show of itself in it is lower by the height of the browser's own bars, as it is in a
window that a person has open.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import subprocess
import types
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import page, timeline
from tests import test_page_browser
from tests.test_page2_bars import (DAY, NONE_CHOSEN, NO_FFMPEG, NOT_RECORDED, Driven, clock, color,
                                   painted)
from tests.test_page_browser import chrome
from tests.test_server_tasks import delivery, read, said

RECT = """
    /* Where an element lies in the window. */
    function lies(element) {
      const box = element.getBoundingClientRect();
      return { left: box.left, top: box.top, right: box.right, bottom: box.bottom,
               width: box.width, height: box.height };
    }
    function rect(name) {
      return lies(document.getElementById(name));
    }
    function sight() {
      const root = document.documentElement;
      const picture = one("#picture");
      return { window: innerWidth, view: [root.clientWidth, root.clientHeight], moved: scrollY,
               play: rect("play"), picture: rect("picture"), player: rect("player"),
               screen: rect("screen"), trouble: rect("trouble"), head: rect("screen-head"),
               row: rect("views"), title: rect("title"), clock: rect("clock"), day: rect("day"),
               names: all("#bars .computer").map(lies), bars: all("#bars .bar").map(lies),
               hours: all("#bars .hours").map(lies)[0],
               natural: [picture.naturalWidth, picture.naturalHeight] };
    }
    async function looked(act) {
      const step = await after(act);
      await sleep(100);
      return Object.assign(step, sight());
    }
"""

HEAD = RECT + """
    const line = one("#clock");
    /* How the head of the page shows whose clock it is: the line, the sentence in it and the link
       that can follow the sentence, and where the bars begin under the head. Whether something of
       the sentence is under its second line is asked at the place of a third one. */
    function head() {
      const root = document.documentElement;
      const sentence = one("#clock span");
      const style = getComputedStyle(sentence);
      const high = parseFloat(style.lineHeight);
      const box = lies(sentence);
      const words = document.createRange();
      words.selectNodeContents(sentence);
      const step = { said: line.textContent, title: line.getAttribute("title"), box: box,
                     line: high, words: sentence.scrollHeight, room: sentence.clientHeight,
                     clamp: style.webkitLineClamp, cuts: style.overflowY,
                     under: sentence.contains(document.elementFromPoint(box.left + 4,
                                                                        box.top + 2 * high + 1)),
                     end: Array.from(words.getClientRects()).pop(),
                     view: [root.clientWidth, root.clientHeight],
                     name: rect("title"), day: rect("day"), bars: rect("bars").top };
      const link = one("#clock a");
      if (link) {
        step.link = lies(link);
        step.found = document.elementFromPoint((step.link.left + step.link.right) / 2,
                                               (step.link.top + step.link.bottom) / 2) === link;
      }
      return step;
    }
"""


class Sized(Driven):
    """A job with one computer and one with the `COMPUTERS`, in a window of the size `WINDOW`."""

    COMPUTERS = ("atlas", "desk", "kiosk", "tower")
    WINDOW = (1920, 1080)
    # How wide and how high the recordings are, by the pairing. The others are 1920 by 1080.
    SHAPES = {}

    @classmethod
    def records(cls):
        cls.paired("laptop", "laptop", "e00000")
        cls.recorded("laptop", "08:00", "12:00")
        for number, name in enumerate(cls.COMPUTERS):
            cls.paired(name, name, f"{number * 40:02x}8080", "globex")
            cls.recorded(name, "08:00", "12:00", "globex")

    @classmethod
    def asked(cls, job, key):
        """The number of a task: a message that a reader on that computer delivered."""
        cls.store.tasks.file(job, cls.who[key], delivery(read(said(1, "Is it done?"))))
        (task,) = cls.store.tasks.tasks(job)
        return task["id"]

    @classmethod
    def cut(cls, path, offset, width, ffmpeg):
        """A picture as wide as the page asked for and as high as the recording's
        proportions make it, in even numbers, as ffmpeg gives it."""
        client = Path(path).parts[-3]
        (key,) = [key for key, identifier in cls.who.items() if identifier == client]
        wide, high = cls.SHAPES.get(key, (1920, 1080))
        return painted(width, max(2, round(width * high / wide / 2) * 2), color(client))

    @classmethod
    def opened(cls):
        """The page in a Chrome whose window has the size of the class. `loaded` starts the
        Chrome by the `subprocess` of its module, which is replaced there alone."""
        width, height = cls.WINDOW

        def started(words, **more):
            return subprocess.Popen([words[0], f"--window-size={width},{height}", *words[1:]],
                                    **more)
        names = types.SimpleNamespace(**{**vars(subprocess), "Popen": started})
        with mock.patch.object(test_page_browser, "subprocess", names):
            return super().opened()

    def in_sight(self, step, *names):
        """Whether each of these elements lies in the window whole. What the browser rounds
        is less than a pixel."""
        width, height = step["view"]
        for name in names:
            box = step[name]
            self.assertGreater(box["height"], 0, name)
            self.assertGreaterEqual(box["left"], -0.5, name)
            self.assertGreaterEqual(box["top"], -0.5, name)
            self.assertLessEqual(box["right"], width + 0.5, name)
            self.assertLessEqual(box["bottom"], height + 0.5, name)

    def whole(self, step, name="picture", shape=None):
        """Whether the picture lies in its frame whole, in the proportions of the
        recording."""
        box, frame = step[name], step["screen"]
        wide, high = shape or step["natural"]
        self.assertAlmostEqual(box["height"], box["width"] * high / wide, delta=1)
        for side, sign in (("left", 1), ("top", 1), ("right", -1), ("bottom", -1)):
            self.assertGreaterEqual((box[side] - frame[side]) * sign, 0, side)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Clicked(Sized):
    """One click into the bar of a computer that is alone, and one into each of four."""

    STEPS = RECT + """
    seen.alone = await looked(function () { click(0, "10:00"); });
    await go(link("globex", 0));
    for (let number = 0; number < 4; number += 1) {
      seen["of four " + number] = await looked(function () { click(number, "10:00"); });
    }
    scrollTo(0, document.body.scrollHeight);
    seen.below = scrollY;
    seen["from below"] = await looked(function () { press(3, "Home"); });
    """
    NAMES = ["alone"] + [f"of four {number}" for number in range(4)]

    def test_a_key_on_a_bar_brings_them_into_sight_from_further_down(self):
        """In the size that they have with the page at its top."""
        self.assertGreater(self.seen["below"], 0)
        step = self.step("from below")
        self.assertEqual(step["at"], clock("08:00"))
        self.in_sight(step, "head", "picture", "play")
        self.assertAlmostEqual(step["picture"]["height"],
                               self.step("of four 3")["picture"]["height"], delta=1)


class WithoutMoving:
    """What holds in the two larger windows, for the classes of both."""

    def test_the_picture_and_the_button_are_in_sight_and_the_page_did_not_move(self):
        for name in self.NAMES:
            with self.subTest(step=name):
                step = self.step(name)
                self.assertAlmostEqual(step["window"], self.WINDOW[0], delta=20)
                self.assertEqual(step["moved"], 0)
                self.in_sight(step, "picture", "play")
                self.whole(step)

    def test_the_picture_takes_what_the_window_leaves(self):
        """It is as wide as its frame, or it and the button reach down to the bottom of the
        window, but for the eight pixels that are always under the button."""
        for name in self.NAMES:
            with self.subTest(step=name):
                step = self.step(name)
                self.assertGreater(step["picture"]["height"], 140)
                beside = step["screen"]["width"] - 2 - step["picture"]["width"]
                under = step["view"][1] - step["play"]["bottom"] - 8
                self.assertLess(min(beside, under), 2, (beside, under))
                self.assertGreater(under, -0.5)

    def test_the_choice_of_the_day_is_beside_the_title_under_the_links_and_above_the_bars(self):
        for name in self.NAMES:
            step = self.step(name)
            with self.subTest(step=name):
                self.assertLessEqual(step["row"]["bottom"], step["title"]["top"])
                self.assertLess(step["title"]["right"], step["day"]["left"])
                self.assertLess(step["day"]["top"], step["title"]["bottom"])
                self.assertGreater(step["day"]["bottom"], step["title"]["top"])
                self.assertLess(max(step["title"]["bottom"], step["day"]["bottom"]),
                                step["bars"][0]["top"])

    def test_whose_clock_it_is_stands_between_the_title_and_the_day_and_takes_no_height(self):
        """In a window that is not as wide it stands under the title."""
        for name in self.NAMES:
            step = self.step(name)
            line, title, day = step["clock"], step["title"], step["day"]
            with self.subTest(step=name):
                self.assertGreater(line["height"], 0)
                self.assertLess(title["right"], line["left"])
                self.assertLess(line["right"], day["left"])
                self.assertGreaterEqual(line["top"], min(title["top"], day["top"]) - 0.5)
                self.assertLessEqual(line["bottom"], max(title["bottom"], day["bottom"]) + 0.5)

    def test_a_name_is_beside_its_bar_and_the_bars_and_the_hours_are_in_one_line(self):
        for name in self.NAMES:
            step = self.step(name)
            with self.subTest(step=name):
                self.assertEqual(len(step["bars"]), 1 if name == "alone" else 4)
                for beside, bar in zip(step["names"], step["bars"], strict=True):
                    self.assertLess(beside["right"], bar["left"])
                    self.assertLess(bar["top"], (beside["top"] + beside["bottom"]) / 2)
                    self.assertGreater(bar["bottom"], (beside["top"] + beside["bottom"]) / 2)
                    self.assertGreater(bar["width"], 800)
                    for side in ("left", "right"):
                        self.assertAlmostEqual(bar[side], step["hours"][side], delta=1)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Large(WithoutMoving, Clicked):
    WINDOW = (1920, 1080)

    def test_here_the_picture_is_as_wide_as_its_frame_also_under_four_bars(self):
        for name in self.NAMES:
            step = self.step(name)
            self.assertAlmostEqual(step["picture"]["width"], step["screen"]["width"] - 2,
                                   delta=1)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Middle(WithoutMoving, Clicked):
    WINDOW = (1366, 768)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Low(Clicked):
    """A window that leaves too little under the bars. The page moves, and the picture gets
    the height that the window has for it then."""

    WINDOW = (1024, 520)

    STEPS = Clicked.STEPS + """
    scrollTo(0, 0);
    seen.nothing = await looked(function () { click(2, "18:00"); });
    /* A link that names a task and a moment is followed while the page has moved to a
       picture. The moment is shown when the person goes to the timeline. */
    await looked(function () { click(0, "09:00"); });
    seen.linked = scrollY;
    location.hash = "job=acme&day=2026-03-14&task=TASK&client=" + WHO.laptop + "&at=AT";
    await until("the keyboard's place on the task", function () {
      return one("#open .line") && document.activeElement === one("#open .line");
    });
    await sleep(1000);
    seen.task = Object.assign(sight(), { address: "", asked: [], line: lies(one("#open .line")) });
    seen["after a task"] = await looked(function () { one("#views a").click(); });
    """

    @classmethod
    def records(cls):
        super().records()
        cls.task = cls.asked("acme", "laptop")

    @classmethod
    def steps(cls):
        return cls.STEPS.replace("TASK", str(cls.task)).replace(
            "&at=AT", f"&at={DAY + clock('08:30')}")

    def test_the_page_moves_until_the_picture_and_the_button_are_in_sight(self):
        for name in self.NAMES:
            with self.subTest(step=name):
                step = self.step(name)
                self.assertGreater(step["moved"], 0, "try a lower window")
                self.in_sight(step, "head", "picture", "play")
                self.whole(step)
                self.assertGreater(step["picture"]["height"], 200)

    def test_where_nothing_was_recorded_the_sentence_that_says_so_is_in_sight(self):
        step = self.seen["nothing"]
        self.assertEqual(self.step("nothing")["asked"][0][0], "frame")
        self.assertGreater(step["trouble"]["height"], 0)
        self.in_sight(step, "play", "trouble")

    def test_a_link_to_a_task_and_a_moment_leads_to_the_task(self):
        """The task is in sight, and no picture is made for a view that is not. The moment is
        there, and its picture in sight, once the timeline is chosen."""
        self.assertGreater(self.seen["linked"], 0, "the page has not moved to a picture")
        step = self.step("task")
        self.in_sight(step, "line")
        self.assertEqual(step["picture"]["height"], 0)
        after = self.step("after a task")
        self.assertEqual(after["asked"], [("frame", [self.who["laptop"]], [clock("08:30")])])
        self.in_sight(after, "head", "picture", "play")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Refitted(Sized):
    """Recordings of other proportions, and what changes on the page while a picture
    stands."""

    COMPUTERS = ("atlas", "desk", "tower")
    WINDOW = (1366, 768)
    SHAPES = {"laptop": (3840, 1080), "atlas": (1080, 1920), "desk": (1024, 768)}

    STEPS = RECT + """
    window.dispatchEvent(new Event("resize"));
    seen.unknown = one("#player").getAttribute("width");
    seen.wide = await looked(function () { click(0, "10:00"); });
    /* From here on the server says that it has no room. The answer about the tasks, which the
       page waits for as well, is held back, so that the sentence about the room comes while the
       picture stands. */
    let release = null;
    const held = new Promise(function (resolve) { release = resolve; });
    const asks = window.fetch;
    window.fetch = async function (address, more) {
      const name = String(address).split("?")[0];
      if (name.endsWith("/globex/tasks")) {
        await held;
      }
      const answer = await asks(address, more);
      return name.endsWith("/clients") ? new Response(JSON.stringify(Object.assign(
        await answer.json(), { no_room: { free: 3140000000, reserve: 5000000000 } }))) : answer;
    };
    await go(link("globex", 0));
    seen.high = await looked(function () { click(0, "10:00"); });
    seen.square = await looked(function () { click(1, "10:00"); });
    seen.before = await looked(function () { click(2, "10:00"); });
    seen.unsaid = one("#full").textContent;
    release();
    await until("the sentence about the room", function () { return one("#full").textContent; });
    await sleep(100);
    seen.said = Object.assign({ address: "", asked: [] }, sight());

    /* Something that takes height above the picture, as a window that is lower by it. */
    async function lower(place, pixels) {
      const more = document.createElement("div");
      more.style.flex = "0 0 100%";
      more.style.order = getComputedStyle(one(place)).order;
      more.style.height = pixels + "px";
      one(place).parentNode.insertBefore(more, one(place));
      window.dispatchEvent(new Event("resize"));
      await sleep(100);
      const found = Object.assign({ address: "", asked: [] }, sight());
      more.remove();
      window.dispatchEvent(new Event("resize"));
      return found;
    }
    seen.lower = await lower(".recorded", 8);
    seen["too low"] = await lower(".recorded", 240);
    seen["far too low"] = await lower("#screen", 700);

    /* The player stands where the picture stood, in its size, until the recording says what
       it is itself. What the server sends here is no recording. A browser that reads it
       says so at a moment of its own: the page's time stands still only while the page
       waits for the server, and runs on while the browser reads. So the player is kept
       from reading it, and these lines say what the recording is and when it ends. */
    const player = one("#player");
    Object.defineProperty(player, "src", {
      get: function () { return ""; },
      set: function () {}
    });
    asked.length = 0;
    one("#play").click();
    await until("the player", function () { return !player.hidden; });
    await sleep(100);
    seen.pressed = Object.assign({ address: location.hash.slice(1), asked: asked.slice() },
                                 sight());
    Object.defineProperty(player, "videoWidth", { value: 1024 });
    Object.defineProperty(player, "videoHeight", { value: 768 });
    player.dispatchEvent(new Event("loadedmetadata"));
    await sleep(100);
    seen.playing = Object.assign({ address: "", asked: [] }, sight());

    /* It is played to its end while the person reads further down on the page. */
    one("#trouble").textContent = "";
    scrollTo(0, document.body.scrollHeight);
    await sleep(100);
    const read = rect("meetings-head").top;
    player.dispatchEvent(new Event("ended"));
    await until("the sentence at the end of the recording", function () {
      return one("#trouble").textContent;
    });
    await sleep(100);
    seen.ended = { moved: scrollY, said: one("#trouble").textContent,
                   read: [read, rect("meetings-head").top] };
    """

    @classmethod
    def load(cls):
        # What is played here is no recording: only its size on the page is looked at. It
        # ends with its period, and after it nothing was recorded.
        def played(handler, job, query):
            if int(query["at"][0]) >= DAY + clock("10:05"):
                raise timeline.TimelineError("no_picture", "nothing was recorded then")
            return page.Answer("video/mp4", b"no recording", headers={
                "X-JobOS-Start": str(DAY + clock("10:00")), "X-JobOS-At": "0",
                "X-JobOS-End": str(DAY + clock("10:05"))})
        with mock.patch.object(page, "played", played):
            super().load()

    def test_a_picture_of_any_proportions_is_shown_whole(self):
        for name in ("wide", "high", "square"):
            with self.subTest(recording=name):
                step = self.step(name)
                self.assertEqual(step["moved"], 0)
                self.in_sight(step, "picture", "play")
                self.whole(step)
        wide, high = self.step("wide"), self.step("high")
        self.assertAlmostEqual(wide["picture"]["width"], wide["screen"]["width"] - 2, delta=1)
        self.assertGreater(high["picture"]["height"], 3 / 2 * high["picture"]["width"])

    def test_the_picture_gives_way_to_a_line_that_comes_above_it_later(self):
        before, after = self.step("before"), self.step("said")
        self.assertEqual(self.seen["unsaid"], "")
        self.assertGreater(after["screen"]["top"], before["screen"]["top"] + 10)
        self.assertLess(after["picture"]["height"], before["picture"]["height"] - 10)
        self.in_sight(after, "picture", "play")
        self.whole(after)

    def test_the_picture_follows_the_size_of_the_window(self):
        """It is lower by what the window is lower. Where it would become lower than its
        frame can be, it gets what the window has for the section of the screen alone, and
        no window makes it lower than that least height."""
        whole = self.step("said")
        for name, smaller in (("lower", True), ("too low", False), ("far too low", True)):
            with self.subTest(window=name):
                step = self.step(name)
                self.assertGreater(step["screen"]["top"], whole["screen"]["top"])
                self.assertEqual(step["picture"]["height"] < whole["picture"]["height"], smaller)
                self.assertGreater(step["picture"]["height"], 140)
                self.whole(step)
        self.in_sight(self.step("lower"), "picture", "play")
        low = self.step("too low")
        self.assertAlmostEqual(low["picture"]["width"], low["screen"]["width"] - 2, delta=1)
        self.assertLess(low["play"]["bottom"] - low["head"]["top"], low["view"][1])

    def test_a_page_without_a_picture_gives_its_player_no_size(self):
        self.assertIsNone(self.seen["unknown"])

    def test_the_player_has_the_size_of_the_picture_and_then_that_of_its_recording(self):
        """The recording is as high as the picture was, and narrower. The page gives each a width
        of whole pixels, so the picture is lower than the room by what the cut part of a pixel is
        worth in height, and it rounds the player's height from the player's width, up or down.
        In these two proportions the heights lie up to a pixel and a quarter apart."""
        shown, pressed, playing = (self.step(name) for name in ("said", "pressed", "playing"))
        self.assertEqual(pressed["asked"][0][0], "play")
        self.assertAlmostEqual(pressed["player"]["width"], shown["picture"]["width"], delta=1)
        self.assertAlmostEqual(pressed["player"]["height"], shown["picture"]["height"], delta=1)
        self.assertAlmostEqual(playing["player"]["height"], shown["picture"]["height"],
                               delta=1.25)
        self.assertLess(playing["player"]["width"], shown["picture"]["width"] - 10)
        self.in_sight(playing, "player", "play")

    def test_a_recording_that_ends_leaves_the_page_where_the_person_reads(self):
        ended = self.seen["ended"]
        self.assertEqual(ended["said"], "The recording ends here.")
        self.assertGreater(ended["moved"], 100, "nothing to read further down")
        self.assertAlmostEqual(*ended["read"], delta=1)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Narrow(Sized):
    """A window in which the transcript is under the screen, and a sentence that says why
    there is no picture is under the button."""

    WINDOW = (800, 600)

    STEPS = RECT + """
    seen.alone = await looked(function () { click(0, "10:00"); });
    seen.refused = await looked(function () { one("#play").click(); });
    seen["said refused"] = one("#trouble").textContent;
    scrollTo(0, 0);
    seen.nothing = await looked(function () { click(0, "18:00"); });
    seen["said nothing"] = one("#trouble").textContent;
    """

    def test_the_picture_and_the_button_are_in_sight(self):
        """Here a name stands over its bar."""
        step = self.step("alone")
        self.in_sight(step, "head", "picture", "play")
        self.whole(step)
        self.assertLessEqual(step["title"]["bottom"], step["clock"]["top"])
        self.assertLess(step["picture"]["width"], step["screen"]["width"] - 20,
                        "try a lower window")
        self.assertLessEqual(step["names"][0]["bottom"], step["bars"][0]["top"])

    def test_the_sentence_that_says_why_there_is_nothing_to_see_is_in_sight(self):
        for name, sentence in (("refused", NO_FFMPEG), ("nothing", NOT_RECORDED)):
            with self.subTest(step=name):
                step = self.step(name)
                self.assertEqual(self.seen["said " + name], sentence)
                self.assertGreater(step["trouble"]["top"], step["play"]["bottom"])
                self.in_sight(step, "play", "trouble")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class LongNames(Sized):
    """A job whose two names are long, in a window in which whose clock it is stands between the
    title and the choice of the day. The title leaves the sentence the least room that it has
    there, and no type sets a sentence with such a short name in two lines of that room."""

    WINDOW = (1366, 768)
    JOB = "a-job-whose-short-name-is-as-long-as-such-a-name-is-allowed-to"
    NAME = "A job that somebody gave a rather long name"
    START = f"job={JOB}&day=2026-03-14" + NONE_CHOSEN
    SAID = f"Times are {JOB}'s clock (UTC)."
    UNSET = "Times are this browser's clock: globex has no time zone yet."

    STEPS = HEAD + """
    seen.long = head();
    /* The same head with a sentence of one line. */
    one("#clock span").textContent = "Times.";
    seen.short = head();
    /* A job without a time zone, whose sentence is followed by a link. Then the server takes
       the sign-in for ended, and the page has no sentence. */
    await go(link("globex", 0));
    seen.unset = head();
    window.fetch = async function () {
      return new Response(JSON.stringify({ error: "unauthorized" }), { status: 401 });
    };
    one("#earlier").click();
    await until("a page that is signed out", function () {
      return one("#view-timeline").hidden;
    });
    seen.out = [line.textContent, line.hasAttribute("title")];
    """

    @classmethod
    def records(cls):
        super().records()
        cls.store.add_job(cls.JOB, cls.NAME)
        cls.store.job_settings.change(cls.JOB, {"zone": "UTC"}, "command")
        cls.paired("far", "far", "00e000", cls.JOB)
        cls.recorded("far", "08:00", "12:00", cls.JOB)

    def test_whose_clock_it_is_shows_two_lines_and_an_ellipsis_for_what_they_do_not_hold(self):
        """Whatever the type is. Its words need a line more than that at the least, and nothing of
        them stands under the second line. The element cuts what is outside it, for a browser
        that sets the lines behind the ellipsis as well."""
        long = self.seen["long"]
        self.assertGreater(long["words"], long["room"] + long["line"])
        self.assertAlmostEqual(long["box"]["height"], 2 * long["line"], delta=0.5)
        self.assertEqual((long["clamp"], long["cuts"]), ("2", "hidden"))
        self.assertFalse(long["under"])

    def test_the_head_is_no_higher_than_with_a_sentence_of_one_line(self):
        """And the sentence stands between the title and the choice of the day."""
        long, short = self.seen["long"], self.seen["short"]
        self.assertLess(short["box"]["height"], 1.5 * short["line"])
        self.assertEqual(long["bars"], short["bars"])
        self.assertLess(long["name"]["right"], long["box"]["left"])
        self.assertLess(long["box"]["right"], long["day"]["left"])

    def test_the_document_has_the_sentence_whole_and_so_has_its_title(self):
        """A screen reader reads the one, and a pointer that rests on the sentence shows the other.
        The link that follows a sentence is no part of the title."""
        long, unset = self.seen["long"], self.seen["unset"]
        self.assertEqual((long["said"], long["title"]), (self.SAID, self.SAID))
        self.assertEqual((unset["said"], unset["title"]), (self.UNSET + " Set it", self.UNSET))

    def test_a_page_without_the_sentence_has_no_title_for_it(self):
        self.assertEqual(self.seen["out"], ["", False])


class Linked(Sized):
    """A job without a time zone. A link follows its sentence and leads to where one is set."""

    SAID = "Times are this browser's clock: acme has no time zone yet."

    def behind(self, step):
        """Whether the link stands right behind the block of the sentence, level with its last
        line, and is in sight there: what lies at its middle is the link itself."""
        box, link = step["box"], step["link"]
        self.assertGreater(link["left"], box["right"])
        self.assertLess(link["left"] - box["right"], step["line"] / 2)
        self.assertAlmostEqual(link["bottom"], box["bottom"], delta=0.5)
        self.assertLess(link["height"], 1.5 * step["line"])
        self.in_sight(step, "link")
        self.assertTrue(step["found"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class LinkOfACutSentence(Linked):
    """The job has the long names of `LongNames` and its window, so its sentence is longer than the
    two lines that it gets, whatever the type is. The sentence gives way, and the link does not."""

    WINDOW = LongNames.WINDOW
    JOB = LongNames.JOB
    START = LongNames.START
    SAID = f"Times are this browser's clock: {JOB} has no time zone yet."

    STEPS = HEAD + """
    seen.cut = head();
    /* What the keyboard reaches before the link and after it, and what its place there changes. */
    const link = one("#clock a");
    const reached = all("a, button, input, select, summary").filter(function (element) {
      return element.tabIndex === 0 && element.getClientRects().length;
    });
    const place = reached.indexOf(link);
    link.focus();
    seen.reached = [reached[place - 1].parentNode.id, document.activeElement === link,
                    reached[place + 1].id];
    seen.focused = Object.assign(head(), { ring: getComputedStyle(line).overflowY });
    /* The same head with a sentence of one line. */
    one("#clock span").textContent = "Times.";
    seen.short = head();
    """

    @classmethod
    def records(cls):
        cls.store.add_job(cls.JOB, LongNames.NAME)
        cls.paired("far", "far", "00e000", cls.JOB)
        cls.recorded("far", "08:00", "12:00", cls.JOB)

    def test_the_sentence_alone_is_cut_and_the_link_is_in_sight_behind_it(self):
        cut = self.seen["cut"]
        self.assertGreater(cut["words"], cut["room"] + cut["line"])
        self.assertAlmostEqual(cut["box"]["height"], 2 * cut["line"], delta=0.5)
        self.assertEqual((cut["clamp"], cut["cuts"], cut["under"]), ("2", "hidden", False))
        self.behind(cut)
        self.assertLess(cut["link"]["right"], cut["day"]["left"])

    def test_the_keyboard_reaches_the_link_between_the_views_and_the_choice_of_the_day(self):
        """The link stays where it is then, and nothing cuts the ring around it."""
        self.assertEqual(self.seen["reached"], ["views", True, "last"])
        self.assertEqual(self.seen["focused"]["link"], self.seen["cut"]["link"])
        self.assertEqual(self.seen["focused"]["ring"], "visible")

    def test_the_head_is_no_higher_than_with_a_sentence_of_one_line(self):
        cut, short = self.seen["cut"], self.seen["short"]
        self.assertLess(short["box"]["height"], 1.5 * short["line"])
        self.assertEqual(cut["bars"], short["bars"])

    def test_the_title_is_the_sentence_whole_without_the_words_of_the_link(self):
        cut = self.seen["cut"]
        self.assertEqual((cut["said"], cut["title"]), (self.SAID + " Set it", self.SAID))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class LinkBehindTheLastWord(Linked):
    """A job with a short name, in a window in which the title of a day leaves its sentence fewer
    lines than it needs with the type of many a computer."""

    WINDOW = (1215, 768)

    STEPS = HEAD + """
    seen.day = head();
    /* A title that leaves the sentence more room than it needs. */
    one("#title").textContent = "Acme";
    seen.one = head();
    /* The sentence in two lines, which the room holds as well. */
    const words = one("#clock span").firstChild;
    words.splitText(words.data.indexOf("yet")).before(document.createElement("br"));
    seen.two = head();
    """

    def test_the_link_is_in_sight_beside_the_title_of_a_day(self):
        day = self.seen["day"]
        self.assertEqual(day["said"], self.SAID + " Set it")
        self.assertLess(day["box"]["height"], 2.5 * day["line"])
        self.behind(day)

    def test_a_sentence_of_one_line_has_the_link_behind_its_last_word(self):
        one = self.seen["one"]
        self.assertLess(one["box"]["height"], 1.5 * one["line"])
        self.assertAlmostEqual(one["box"]["right"], one["end"]["right"], delta=0.5)
        self.behind(one)

    def test_a_sentence_of_two_lines_that_is_not_cut_has_the_link_behind_its_block(self):
        """Its second line is one short word, so the block ends far behind the last word."""
        two = self.seen["two"]
        self.assertAlmostEqual(two["box"]["height"], 2 * two["line"], delta=0.5)
        self.assertLess(two["words"], two["room"] + two["line"])
        self.assertLess(two["end"]["right"], two["box"]["right"] - two["line"])
        self.behind(two)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class LinkInTheText(Linked):
    """The same job in a window that is less wide. The sentence has a row of its own there and all
    its lines, and the link follows its last word as a word of the text would."""

    WINDOW = (1024, 600)

    STEPS = HEAD + """
    seen.one = head();
    const sentence = one("#clock span");
    sentence.textContent = Array(6).fill(sentence.textContent).join(" ");
    seen.long = head();
    """

    def test_the_link_follows_the_last_word_of_a_sentence_that_is_not_cut(self):
        one, long = self.seen["one"], self.seen["long"]
        self.assertEqual(one["said"], self.SAID + " Set it")
        self.assertGreater(one["link"]["bottom"], one["name"]["bottom"] + one["line"] / 2)
        self.behind(one)
        self.assertGreater(long["box"]["height"], 2.5 * long["line"])
        self.assertEqual((long["clamp"], long["cuts"]), ("none", "visible"))
        self.in_sight(long, "link")
        self.assertTrue(long["found"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class LinkInTheTextOfAHighWindow(LinkInTheText):
    """The same in a window that is wide and high."""

    WINDOW = (1500, 1500)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Opened(Sized):
    """A window in which the sentence under the screen does not fit. The computer recorded, and the
    server has no picture of it."""

    WINDOW = (1024, 520)
    START = "job=acme&day=2026-03-14"

    STEPS = """
    function stands() {
      return [Math.round(window.scrollY), one("#trouble").textContent,
              one("#trouble").getBoundingClientRect().bottom <= window.innerHeight + 0.5];
    }
    await until("why there is no picture", function () { return one("#trouble").textContent; });
    seen.opens = stands();
    await after(function () { click(0, "08:10"); });
    seen.clicked = stands();
    """

    @staticmethod
    def cut(path, offset, width, ffmpeg):
        return b""

    def test_the_page_does_not_move_by_itself_and_after_a_click_the_sentence_is_in_sight(self):
        self.assertEqual(self.seen["opens"], [0, NOT_RECORDED, False])
        moved, says, whole = self.seen["clicked"]
        self.assertGreater(moved, 0)
        self.assertEqual((says, whole), (NOT_RECORDED, True))


if __name__ == "__main__":
    unittest.main()
