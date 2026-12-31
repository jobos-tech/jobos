"""What the tests of the server's page say of a page whose script fails, in a headless Chrome.

An error that the page's script does not catch, and a promise that is rejected and that nothing
handles, stand in the browser's console and need not change anything on the page. The lines that
a test adds to the page's script listen for both (`UNTIL` in `tests/test_page_browser.py`), and
`driven` fails the test with what went wrong first. A wait that runs out is a fault of the steps,
and is said with the sentence that the page shows then. These tests hold that with faults of their
own, which they put into the page's script or into the steps.

The server, the Chrome and the lines that drive the page are those of
`tests/test_page2_bars.py`. Where no Chrome is found, or the one found does not start, the tests
are skipped.
"""

import unittest
from unittest import mock

from jobos.server import page
from tests.test_page2_bars import Driven
from tests.test_page_browser import chrome, loaded

THROWS = 'setTimeout(function () { throw new TypeError("no such moment"); }, 0);'
WAITS = 'await until("a bar too many", function () { return all(".bar").length > 1; });'

NOT_RECORDED = "Nothing was recorded at this moment."
USED = ("This address was used already, or is older than two minutes. Choose \"Open the page of "
        "today\" in the menu of JobOS's icon, if there is one, or run jobos server page again and "
        "use the address that it prints.")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Faults(Driven):
    """The page of a computer, loaded once for each fault."""

    # The line that the page's script begins with, and the steps, which follow the first bar.
    FAULTS = {
        "thrown": (THROWS, ""),
        "rejected": ('Promise.reject(new RangeError("no such day"));', ""),
        "fields": ('Promise.reject({ error: "server", message: "no such file" });', ""),
        "nothing": ("Promise.reject();", ""),
        "message": ('setTimeout(function () { window.dispatchEvent(new ErrorEvent("error", '
                    '{ message: "a loop of resizes" })); }, 0);', ""),
        "stand-in": ('const asks = window.fetch; Object.defineProperty(window, "fetch", { '
                     'get: function () { return asks; }, '
                     'set: function () { throw new TypeError("no stand-in"); } });', ""),
        "step": ("", 'throw new RangeError("no such step");'),
        "thrown, then a step": (THROWS, 'throw new RangeError("no such step");'),
        "thrown, then a wait": (THROWS, WAITS),
        "after the steps": ("", 'setTimeout(function () { throw new TypeError("too late"); }, '
                                '60000);'),
        "at once": ('throw new TypeError("no script");', ""),
        "wait": ("", 'seen.first = "a bar"; ' + WAITS),
        "wait for a picture": ("", 'location.hash = link("acme", 0, WHO.laptop, "12:00"); '
                                   'await until("a picture of noon", function () { '
                                   'return !one("#picture").hidden; });'),
        "wait with a bad ticket": ('history.replaceState(null, "", "#ticket=none");', ""),
    }

    STEPS = "/*FAULT*/"

    @classmethod
    def records(cls):
        cls.paired("laptop", "laptop", "e00000")
        cls.recorded("laptop", "08:00", "09:00")

    @classmethod
    def load(cls):
        cls.raised = {}
        whole = page.file
        for name, (line, steps) in cls.FAULTS.items():
            script = (line + "\n").encode() + whole("page.js").replace(
                cls.STEPS.encode(), steps.encode())
            printed = []

            def kept(*given, printed=printed):
                printed.append(loaded(*given))
                return printed[0]
            with mock.patch.object(page, "file", lambda asked, script=script: (
                    script if asked == "page.js" else whole(asked))):
                try:
                    cls.opened(kept)
                except AssertionError as error:
                    if not printed:
                        raise       # a page that does not come to rest would not with the next
                    cls.raised[name] = str(error)

    def fails(self, name, words):
        """Whether the test of that fault failed with these words in its first line. Returns
        the lines after it, which say where the error comes from."""
        first, *after = self.raised.get(name, "nothing was raised").splitlines()
        self.assertEqual(first, words)
        return after

    def test_an_error_that_the_page_does_not_catch_fails_the_test_with_its_words(self):
        after = self.fails("thrown", "a step on the page failed: Uncaught TypeError: "
                                     "no such moment")
        self.assertIn("/page/page.js:1:", after[0])

    def test_a_promise_that_is_rejected_and_not_handled_fails_the_test_with_its_words(self):
        after = self.fails("rejected", "a step on the page failed: Uncaught (in promise) "
                                       "RangeError: no such day")
        self.assertIn("/page/page.js:1:", after[0])

    def test_what_is_no_error_is_said_by_what_it_has(self):
        """What the page itself throws has fields alone, a promise can be rejected with
        nothing, and some of a browser's own errors have a message and nothing else."""
        self.assertEqual(self.fails(
            "fields", 'a step on the page failed: Uncaught (in promise) '
                      '{"error":"server","message":"no such file"}'), [])
        self.assertEqual(self.fails(
            "nothing", "a step on the page failed: Uncaught (in promise) undefined"), [])
        self.assertEqual(self.fails(
            "message", "a step on the page failed: Uncaught a loop of resizes"), [])

    def test_a_stand_in_that_the_browser_refuses_fails_the_test_with_its_words(self):
        """The listeners are the first of the test's own lines, and what these put in the place
        of something in the browser follows them."""
        self.fails("stand-in", "a step on the page failed: Uncaught TypeError: no stand-in")

    def test_a_step_that_fails_is_said_with_its_words(self):
        after = self.fails("step", "a step on the page failed: RangeError: no such step")
        self.assertIn("/page/page.js:", after[0])

    def test_what_went_wrong_first_stands(self):
        """A step or a wait that fails after it can fail because of it."""
        for name in ("thrown, then a step", "thrown, then a wait"):
            with self.subTest(fault=name):
                self.fails(name, "a step on the page failed: Uncaught TypeError: no such moment")

    def test_an_error_after_the_last_step_fails_the_test(self):
        """The page is read some time after its steps have ended."""
        self.fails("after the steps", "a step on the page failed: Uncaught TypeError: too late")

    def test_a_wait_that_runs_out_says_what_the_page_says(self):
        """The page has a place for a sentence under the screen, and one above the day, where it
        says why it is not signed in: then the wait for the first bar runs out."""
        self.fails("wait for a picture", "a step on the page failed: Error: waited in vain for a "
                                         "picture of noon (last step: ); the page says: "
                                         + NOT_RECORDED)
        self.fails("wait with a bad ticket", "a step on the page failed: Error: waited in vain "
                                             "for the first bar (last step: ); the page says: "
                                             + USED)

    def test_a_wait_that_runs_out_on_a_page_that_says_nothing_has_its_name_alone(self):
        self.fails("wait", "a step on the page failed: Error: waited in vain for a bar too many "
                           "(last step: first)")

    def test_a_page_whose_script_ends_before_the_steps_fails_the_test_by_a_name(self):
        """Nothing listens yet when it fails, so its words are not known."""
        self.assertEqual(self.fails(
            "at once", "the steps left nothing in the page: its script failed before them, or "
                       "they had not ended when the page was read"), [])


if __name__ == "__main__":
    unittest.main()
