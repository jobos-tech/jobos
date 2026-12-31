"""What the server's page shows of the records that an agent wrote, in a headless Chrome: the title of
a meeting in the list and over its words.

The page, its clock and the requests by which a test changes what the server has are those of
`tests/test_so_far_page.py`. The page is open at 12:21 of the 14th by UTC, the clock of the job is
twelve hours behind, and the meetings of these tests were on another computer in the hours before.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import json
import subprocess
import types
import unittest
from unittest import mock

from jobos.server import transcribe
from tests import test_page_browser
from tests.test_page2_bars import DAY
from tests.test_page_browser import MARKUP, chrome
from tests.test_page_settings_browser import HOUR
from tests.test_so_far_page import Call, turn

SPANS = {"markup": ("04:00", "04:20"), "long": ("05:00", "05:20"), "hebrew": ("06:00", "06:20"),
         "none": ("07:00", "07:20"), "older": ("09:00", "09:20")}
"""The meetings of the other computer, by what is special about the record of each."""

TITLES = {"markup": f"Weekly <b>planning</b> {MARKUP}", "long": "W" * 200,
          "hebrew": "תכנון שבועי", "older": "Returns"}


def at(time: str) -> int:
    """A time of the 14th by UTC."""
    hours, minutes = map(int, time.split(":"))
    return DAY + hours * HOUR + minutes * 60


class Kept(Call):
    """The meetings of `SPANS` with their words, and a record of each but one. After that of the
    last one was written, its sound became another one."""

    TEXTS = {name: f"What was said of {name}." for name in TITLES}
    WROTE = at("10:12")         # when the agent wrote them

    STEPS = """
    await begun();
    await until("the meetings", function () { return tower().length > 5; });
    """

    BEGIN = Call.BEGIN + """
    function shows(element) {
      return element.getClientRects().length > 0;
    }
    /* What the page says of the meetings and over the words of the chosen one. */
    function over() {
      return {
        titles: Object.fromEntries(Array.from(tower()).map(function (one, index) {
          const title = one.querySelector(".titled");
          return [NAMES[index], title && title.textContent];
        })),
        over: shows(byId("told")) ? byId("told").textContent : null,
        words: Array.from(document.querySelectorAll("#turns .words")).map(function (one) {
          return one.textContent;
        }),
        markup: document.querySelectorAll("#view-timeline :is(b, script, img[onerror])").length,
        tab: document.title
      };
    }
    async function pick(name) {
      await after(function () { tower()[NAMES.indexOf(name)].click(); });
      await until("the answers of the server", function () { return !waits; });
      return over();
    }
    async function next() {
      await later();
      return over();
    }
    const tower = document.querySelectorAll.bind(document, "#meetings button");
    /* The laptop had a meeting between the last two. */
    const NAMES = ["markup", "long", "hebrew", "none", "laptop", "older"];
    """

    @classmethod
    def began(cls):
        cls.paired("tower", "tower", "f00000")
        cls.recorded("tower", "04:00", "09:30")
        cls.store.notes.clock = lambda: cls.WROTE
        sounds = {name: "1" * 64 for name in SPANS}
        cls.meets(sounds)
        for name, title in TITLES.items():
            cls.writes(name, title, cls.TEXTS[name], sounds[name])
        cls.meets({**sounds, "older": "2" * 64})

    @classmethod
    def meets(cls, sounds):
        """Have the server know the meetings as made of these sounds, with a turn in each."""
        tower = cls.who["tower"]
        cls.store.set_meetings("acme", tower, 0, [
            {"start": at(first), "end": at(after), "sound": sounds[name]}
            for name, (first, after) in SPANS.items()])
        cls.ids = dict(zip(SPANS, [one["id"] for one in cls.store.meetings("acme")
                                   if one["client"] == tower], strict=True))
        for name, identifier in cls.ids.items():
            kept = transcribe.kept(cls.root, "acme", identifier)[0]
            kept.parent.mkdir(parents=True, exist_ok=True)
            kept.write_text(json.dumps({"input": sounds[name], "turns": [
                turn(at(SPANS[name][0]) + 420, f"The words of {name}.")]}), encoding="utf-8")
            cls.store.mark_meeting("acme", identifier, "ready")

    @classmethod
    def writes(cls, name, title, text, sound="1" * 64):
        cls.store.notes.write("acme", {"kind": "meeting", "title": title, "text": text,
                                       "meeting": cls.ids[name], "input": sound})

    @classmethod
    def removes(cls, name):
        [note] = cls.store.notes.listed("acme", meeting=cls.ids[name])[0]
        cls.store.notes.remove("acme", note["id"])


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Titles(Kept):
    STEPS = Kept.STEPS + """
    seen.first = over();
    for (const name of NAMES) {
      seen[name] = await pick(name);
    }
    await opened("job=acme&view=timeline&client=" + WHO.tower + "&at=" + /*OUTSIDE*/);
    seen.outside = over();
    await pick("older");
    await opened("job=acme&view=timeline&day=2026-03-10");
    seen.unchosen = over();
    await opened("job=acme&view=timeline");
    await until("the meetings", function () { return tower().length > 5; });
    await pick("markup");
    await call("removes", "markup");
    await call("removes", "hebrew");
    seen.gone = await next();
    await pick("none");
    await call("writes", "none", "Late <i>title</i>", "It came late.");
    seen.came = await next();
    """

    @classmethod
    def given(cls):
        return {**super().given(), "OUTSIDE": at("04:30")}

    def test_the_list_has_the_title_of_each_record_and_nothing_for_a_meeting_without_one(self):
        self.assertEqual(self.seen["first"]["titles"],
                         {**TITLES, "none": None, "laptop": None})

    def test_over_the_words_of_a_meeting_stands_its_title(self):
        self.assertIsNone(self.seen["first"]["over"])
        for name in SPANS:
            with self.subTest(meeting=name):
                seen = self.seen[name]
                self.assertEqual((seen["over"], seen["words"]),
                                 (TITLES.get(name), [f"The words of {name}."]))
        self.assertIsNone(self.seen["laptop"]["over"])

    def test_no_title_stands_there_where_no_meeting_is_chosen(self):
        for name in ("outside", "unchosen"):
            self.assertEqual((self.seen[name]["over"], self.seen[name]["words"]), (None, []), name)

    def test_a_title_is_text_and_not_markup(self):
        for name in ("first", "markup", "came"):
            self.assertEqual(self.seen[name]["markup"], 0, name)
            self.assertTrue(self.seen[name]["tab"].startswith("JobOS: Acme Ltd"), "it ran")

    def test_a_record_that_is_removed_takes_its_title_along_with_the_next_answer(self):
        gone = self.seen["gone"]
        self.assertEqual(gone["titles"], {**TITLES, "markup": None, "hebrew": None, "none": None,
                                          "laptop": None})
        self.assertEqual((gone["over"], gone["words"]), (None, ["The words of markup."]))

    def test_a_record_that_is_written_meanwhile_brings_its_title(self):
        came = self.seen["came"]
        self.assertEqual((came["titles"]["none"], came["over"]), ("Late <i>title</i>",) * 2)


class Sized(Kept):
    """The titles in a window of the size `WINDOW`. No Chrome has a window narrower than 500 pixels,
    so the page is made as wide as `PAGE` in one."""

    WINDOW, PAGE = (1280, 800), None
    BUDGET = 300_000

    MEASURED = """
    if (/*PAGE*/) {
      document.body.style.width = /*PAGE*/ + "px";
    }
    const wide = /*PAGE*/ || document.documentElement.clientWidth;
    /* What stands beyond the page, or is wider than what holds it. A title that is cut is. */
    function beyond() {
      return Array.from(document.querySelectorAll("#meetings *, .transcript *"))
        .filter(function (one) {
          const box = one.getBoundingClientRect();
          return shows(one) && (box.left < -0.5 || box.right > wide + 0.5 ||
            one.scrollWidth > one.clientWidth + 1 && !one.matches(".titled") &&
              getComputedStyle(one).display !== "inline");
        }).map(function (one) { return one.localName + "." + one.className; });
    }
    function lines(element) {
      return element.getBoundingClientRect().height /
        parseFloat(getComputedStyle(element).lineHeight);
    }
    """

    STEPS = Kept.STEPS + MEASURED + """
    seen.list = Array.from(document.querySelectorAll("#meetings .titled")).map(lines);
    seen.cut = Array.from(document.querySelectorAll("#meetings .titled")).map(function (one) {
      return one.scrollWidth > one.clientWidth;
    });
    seen.beyond = {};
    for (const name of ["markup", "long", "hebrew"]) {
      await pick(name);
      seen.beyond[name] = beyond();
      seen[name] = lines(document.querySelector("#told .titled"));
    }
    seen.page = document.documentElement.scrollWidth - document.documentElement.clientWidth;
    """

    @classmethod
    def given(cls):
        return {**super().given(), "PAGE": cls.PAGE}

    @classmethod
    def opened(cls):
        def started(words, **more):
            return subprocess.Popen(
                [words[0], "--window-size={},{}".format(*cls.WINDOW), *words[1:]], **more)
        names = types.SimpleNamespace(**{**vars(subprocess), "Popen": started})
        with mock.patch.object(test_page_browser, "subprocess", names):
            return super().opened()

    def lies(self):
        self.assertEqual(self.seen["beyond"], {"markup": [], "long": [], "hebrew": []})
        self.assertEqual(self.seen["page"], 0, "it can be moved to the side")
        for each in (*self.seen["list"], *(self.seen[name] for name in ("markup", "long"))):
            self.assertLess(each, 1.5, "a title takes one line")
        self.assertEqual(self.seen["cut"][1:3], [True, False], "and is cut where it is wider")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Narrow(Sized):
    WINDOW, PAGE = (500, 844), 390

    def test_each_title_has_one_line_within_the_page_at_390_pixels(self):
        self.lies()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Wide(Sized):
    def test_each_title_has_one_line_within_the_page_at_1280_pixels(self):
        self.lies()


if __name__ == "__main__":
    unittest.main()
