"""What becomes of a class of the page's tests whose Chrome does not print the page.

A Chrome that does not run on this computer is no fault of the page, and the class is skipped. A
page whose script does not come to rest, which waits for an answer that the server never gives,
or which brings the Chrome down keeps a Chrome that does run from printing it, and the class
fails. `loaded` in `tests/test_page_browser.py` tells the two apart with an empty page, and these
tests hold that with a program in the place of Chrome: a script that does for the empty page and
for any other what a test says.
"""

import json
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from tests import test_page_browser
from tests.test_page_browser import EMPTY, loaded

PAGE = "http://127.0.0.1:8760/"

LIMIT = 60
"""Seconds a test waits at most for what is due at once."""

PROGRAM = '''"""A stand-in for Chrome. It notes its arguments, the last of which is the address, and
does for that address what the test wrote down."""
import json
import sys
import time
from pathlib import Path

here = Path(__file__).parent
with open(here / "asked.txt", "a", encoding="utf-8") as asked:
    asked.write(json.dumps(sys.argv[1:]) + "\\n")
does = json.loads((here / "does.json").read_text(encoding="utf-8"))
does = does["empty" if sys.argv[-1] == "about:blank" else "page"]
print(does["prints"], flush=True)
print(does["says"], file=sys.stderr, flush=True)
(here / "said").touch()
if does["stays"]:
    time.sleep(600)
sys.exit(does["status"])
'''


def does(prints="", says="", status=0, stays=False):
    """What the stand-in does for an address: what it prints, what it says beside that, and
    whether it ends, and how."""
    return {"prints": prints, "says": says, "status": status, "stays": stays}


PRINTS = does("<html><head></head><body><p>A page.</p></body></html>")


class WithoutAChrome(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.script = self.root / "chrome.py"
        self.script.write_text(PROGRAM, encoding="utf-8")
        self.enterContext(mock.patch.object(test_page_browser, "SECONDS", LIMIT))
        # `loaded` starts its program by the `subprocess` of its module, replaced there alone.
        self.enterContext(mock.patch.object(test_page_browser, "subprocess", types.SimpleNamespace(
            **{**vars(subprocess), "Popen": self.started})))

    def started(self, words, **more):
        """Start the script. One that is not going to end is given up as soon as it has said what
        it has to say, and any other has the time that it takes."""
        said = self.root / "said"
        said.unlink(missing_ok=True)
        process = subprocess.Popen([sys.executable, "-B", str(self.script), *words], **more)
        stays = self.does["empty" if words[-1] == EMPTY else "page"]["stays"]
        if stays:
            until = time.monotonic() + LIMIT
            while not said.exists() and time.monotonic() < until:
                time.sleep(0.01)
        test_page_browser.SECONDS = 0.1 if stays else LIMIT
        return process

    def ran(self, page, empty):
        """The result of a class of tests that loads its page from a program which does `page`
        for the page and `empty` for an empty one."""
        self.does = {"page": page, "empty": empty}
        (self.root / "does.json").write_text(json.dumps(self.does), encoding="utf-8")

        class Loading(unittest.TestCase):
            @classmethod
            def setUpClass(cls):
                cls.elements = loaded("a-chrome", self.root, PAGE)

            def test_the_page_is_there(self):
                self.assertEqual([element.tag for element in self.elements],
                                 ["html", "head", "body", "p"])

        result = unittest.TestResult()
        unittest.defaultTestLoader.loadTestsFromTestCase(Loading).run(result)
        return result

    def asked(self):
        """The arguments of each start, the address last."""
        return [json.loads(line) for line in
                (self.root / "asked.txt").read_text(encoding="utf-8").splitlines()]

    def fails(self, result, *words):
        """Whether the class failed with these words, after an empty page was asked for as the
        page was."""
        self.assertFalse(result.wasSuccessful())
        self.assertEqual((len(result.errors), result.skipped, result.testsRun), (1, [], 0))
        said = result.errors[0][1].strip().splitlines()[-1]
        self.assertTrue(said.startswith("AssertionError: "), said)
        for word in words:
            self.assertIn(word, said)
        page, empty = self.asked()
        self.assertEqual((page[-1], empty), (PAGE, page[:-1] + [EMPTY]))
        return said

    def skipped(self, result, *words):
        """Whether the class was skipped with these words, and the run counts as a good one."""
        self.assertTrue(result.wasSuccessful())
        ((_, why),) = result.skipped
        for word in words:
            self.assertIn(word, why)
        self.assertEqual([words[-1] for words in self.asked()], [PAGE, EMPTY])

    def test_a_page_that_never_lets_the_chrome_end_fails_the_class(self):
        self.fails(self.ran(does(says="one line\nthe last line", stays=True), PRINTS),
                   "a-chrome did not end within 0.1 seconds", "the last line")

    def test_a_page_with_which_the_chrome_ends_in_an_error_fails_the_class(self):
        """Also where it has printed the page before."""
        said = self.fails(self.ran(does(PRINTS["prints"], "one line\nthe last line", 3), PRINTS),
                          "a-chrome ended with status 3", "the last line")
        self.assertNotIn("one line", said)
        self.assertNotIn("did not end", said)

    def test_a_page_of_which_the_chrome_prints_nothing_fails_the_class(self):
        """A Chrome that wrote nothing about it has no last line."""
        said = self.fails(self.ran(does(), PRINTS),
                          "a-chrome ended with status 0 and printed no page")
        self.assertNotIn("last line", said)

    def test_a_chrome_that_prints_nothing_at_all_skips_the_class(self):
        self.skipped(self.ran(does(says="no display"), does(says="no display")),
                     "a-chrome ended with status 0 and printed no page", "no display")

    def test_a_chrome_that_never_ends_skips_the_class(self):
        self.skipped(self.ran(does(stays=True), does(stays=True)),
                     "a-chrome did not end within 0.1 seconds")

    def test_a_page_that_is_printed_is_asked_for_once(self):
        result = self.ran(PRINTS, PRINTS)
        self.assertEqual((result.wasSuccessful(), result.testsRun, result.skipped), (True, 1, []))
        self.assertEqual([words[-1] for words in self.asked()], [PAGE])


if __name__ == "__main__":
    unittest.main()
