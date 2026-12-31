"""What the page says of a meeting that is over while some of its words are still missing: in the
list of the meetings, in the panel of its stretch and over its words, as `jobos server meetings`
says it. In a headless Chrome.

The call and the requests by which a test changes it are those of `tests/test_so_far_page.py`. The
line for it in the list is measured in a window of three widths.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import subprocess
import types
import unittest
from unittest import mock

from tests import test_page_browser
from tests.test_page_browser import chrome
from tests.test_so_far_page import LISTENED, MORE, Call, turn

MEMORY = "The server goes on when there is more memory."
GONE = "No recognizer is installed."

STATES = """
    /* What the page says once the server has another state of the call. */
    async function states(sees) {
      for (const [name, ...change] of [
        ["waits", "found", 5, false], ["held", "holds", /*MEMORY*/], ["gone", "loses", /*GONE*/],
        ["runs", "hears"]]) {
        await call(...change);
        await later();
        seen[name] = sees();
      }
    }
"""


class Partial(Call):
    """A call of twenty minutes that is over. Three of its four recordings were heard."""

    BEGIN = Call.BEGIN + STATES

    @classmethod
    def began(cls):
        for number in range(4):
            cls.file(number)
        cls.found(5, True)
        for number in range(3):
            cls.say(number, [turn(20, f"The words of recording {number}.")])

    @classmethod
    def given(cls):
        return {**super().given(), "MEMORY": MEMORY, "GONE": GONE}

    @classmethod
    def holds(cls, reason):
        """The computer of the server has too little free memory for the recognizer."""
        cls.store.heard.hold(reason)

    @classmethod
    def loses(cls, reason):
        cls.store.heard.hold(None)
        cls.lacks = reason

    @classmethod
    def hears(cls):
        cls.lacks = None
        cls.begin()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Partly(Partial):
    STEPS = """
    await begun();
    await enter();
    seen.open = told();
    await states(told);
    await call("say", 3, []);
    seen.whole = await later();
    """

    WORDS = "words up to {} for now"

    def says(self, name, reason=""):
        """That the list, the panel and the place over the words say this of the call."""
        seen, words = self.seen[name], self.WORDS.format(self.minute("12:15"))
        self.assertEqual(self.call(name)[1], f"20 min, laptop, {words}{reason}")
        self.assertEqual(seen["panel"], [self.call(name)])
        self.assertEqual(seen["heard"], f"This meeting has {words}{reason or '.'}")
        self.assertEqual(seen["lines"][-1], MORE.format(self.minute("12:15")))
        self.assertEqual(len(seen["lines"]), 4)

    def test_one_that_waits_for_its_turn_or_is_being_heard(self):
        for name in ("waits", "runs"):
            with self.subTest(name):
                self.says(name)

    def test_one_that_waits_for_more_than_its_turn_says_for_what(self):
        self.says("held", f": {MEMORY}")

    def test_one_whose_recognizer_is_gone_has_words_all_the_same(self):
        self.says("gone", f": {GONE}")

    def test_one_that_may_still_be_going_on_keeps_its_own_words(self):
        seen = self.seen["open"]
        self.assertEqual(self.call("open"), [
            self.spans("12:00", "12:20", " so far"),
            f"20 min, laptop, words up to {self.minute('12:15')}"])
        self.assertEqual(seen["heard"], "")

    def test_nothing_is_said_of_it_once_all_its_words_are_there(self):
        seen = self.seen["whole"]
        self.assertEqual((self.call("whole")[1], seen["heard"], len(seen["lines"])),
                         ("10 min, laptop, transcript ready", "", 3))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Silent(Partial):
    """Nobody has said a word in the recordings that were heard."""

    STEPS = """
    await begun();
    await enter();
    await states(told);
    await call("say", 3, []);
    seen.whole = await later();
    """

    @classmethod
    def began(cls):
        super().began()
        for number in range(3):
            cls.say(number, [])

    def test_nobody_is_told_that_nothing_was_said_while_some_of_the_sound_waits(self):
        listened = LISTENED.format(self.minute("12:15"))
        for name, reason in (("waits", "."), ("held", f": {MEMORY}"), ("gone", f": {GONE}"),
                             ("runs", ".")):
            with self.subTest(name):
                self.assertEqual((self.seen[name]["heard"], self.seen[name]["lines"]),
                                 (f"No words of this meeting are there yet{reason}", [listened]))
        self.assertEqual((self.seen["whole"]["heard"], self.seen["whole"]["lines"]), (
            "Nothing was said in this meeting that the recognizer made out.", []))


class Sized(Partial):
    """The call has a record with a title that is wider than the page, and its last recording came
    after that was written. No Chrome has a window narrower than 500 pixels, so the page is made as
    wide as `PAGE` in one."""

    WINDOW, PAGE = (1280, 800), None

    STEPS = """
    await begun();
    if (/*PAGE*/) {
      document.body.style.width = /*PAGE*/ + "px";
    }
    await enter();
    /* How many lines each part of a row takes, in the list and in the panel, and what of the two
       stands beyond the page. */
    function rows() {
      const wide = /*PAGE*/ || document.documentElement.clientWidth;
      return ["#meetings button:last-child", "#within button"].map(function (selector) {
        const row = Array.from(document.querySelectorAll(selector)).pop();
        return [".titled", ".more"].map(function (part) {
          const one = row.querySelector(part);
          return new Set(Array.from(one.getClientRects()).map(function (box) {
            return Math.round(box.top);
          })).size;
        }).concat(row.getBoundingClientRect().right > wide + 0.5);
      });
    }
    await states(rows);
    """

    @classmethod
    def began(cls):
        for number in range(3):
            cls.file(number)
        cls.found(4, False)
        for number in range(3):
            cls.say(number, [turn(20, f"The words of recording {number}.")])
        cls.store.notes.write("acme", {"kind": "meeting", "title": "W" * 200, "text": "Returns.",
                                       "meeting": cls.meeting, "input": f"{4:064}"})
        cls.file(3)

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
        """That the title takes one line, and so does what stands behind it but for a reason."""
        for name in ("waits", "runs", "held", "gone"):
            for place, (title, more, beyond) in zip(("list", "panel"), self.seen[name]):
                with self.subTest(name, place=place):
                    self.assertEqual((title, beyond), (1, False))
                    if name in ("waits", "runs"):
                        self.assertEqual(more, 1)


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Narrow(Sized):
    WINDOW, PAGE = (500, 844), 390

    def test_it_has_one_line_at_390_pixels(self):
        self.lies()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Middle(Sized):
    WINDOW = (768, 1024)

    def test_it_has_one_line_at_768_pixels(self):
        self.lies()


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Wide(Sized):
    def test_it_has_one_line_at_1280_pixels(self):
        self.lies()


if __name__ == "__main__":
    unittest.main()
