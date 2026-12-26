"""The browser's own keys on a bar of the server's page, in a headless Chrome.

After a click a bar has the focus, and the arrow keys, Home, End, Enter and the space bar are
its keys. With Alt, Ctrl or the command key they are the browser's: Alt with the left arrow leads
back, and Ctrl with Home to the top of the page. A key that a script presses does neither, so the
tests hold that the bar leaves the key alone. What the keys of a bar do is held by
`tests/test_page2_keys.py`.

The server, the Chrome and the lines that drive the page are those of
`tests/test_page2_bars.py`. Where no Chrome is found, or the one found does not start, the tests
are skipped.
"""

import itertools
import json
import unittest

from tests.test_page2_bars import Driven, clock
from tests.test_page_browser import chrome

KEYS = ("ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "Enter", " ")
HELD = ("altKey", "ctrlKey", "metaKey")     # the last is the command key of a Mac

# Which key, and what is held down with it, by the name of the step.
BROWSERS = {f"{key} with {' and '.join(held)}": (key, held) for key, held in [
    *((key, (one,)) for key, one in itertools.product(KEYS, HELD)),
    *(("ArrowLeft", (one, "shiftKey")) for one in HELD)]}


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class BrowsersKeys(Driven):
    @classmethod
    def records(cls):
        cls.paired("laptop", "laptop", "e00000")
        cls.recorded("laptop", "08:00", "09:00")

    STEPS = """
    /* What a key does that is pressed where the keyboard's place is. The page waits for the moment
       to rest before it asks for a picture. */
    async function pressed(key, held) {
      const event = new KeyboardEvent("keydown", { key: key, bubbles: true, cancelable: true,
        altKey: held.includes("altKey"), ctrlKey: held.includes("ctrlKey"),
        metaKey: held.includes("metaKey"), shiftKey: held.includes("shiftKey") });
      asked.length = 0;
      document.activeElement.dispatchEvent(event);
      await sleep(1000);
      return { address: location.hash.slice(1), asked: asked.slice(),
               taken: event.defaultPrevented };
    }
    await after(function () { location.hash = link("acme", 0, WHO.laptop, "08:30"); });
    one(".bar").focus();
    seen.focus = document.activeElement === one(".bar");
    for (const [name, [key, held]] of Object.entries(BROWSERS)) {
      seen[name] = await pressed(key, held);
    }
    seen.alone = await pressed("ArrowLeft", []);
    seen["with Shift"] = await pressed("ArrowLeft", ["shiftKey"]);
    """.replace("BROWSERS", json.dumps(BROWSERS))

    def test_a_key_with_alt_ctrl_or_the_command_key_is_left_to_the_browser(self):
        """The moment stays, nothing is asked for, and what the key does in the browser is not
        prevented."""
        self.assertTrue(self.seen["focus"])
        for name in BROWSERS:
            with self.subTest(key=name):
                step = self.step(name)
                self.assertEqual((step["at"], step["asked"], step["taken"]),
                                 (clock("08:30"), [], False))

    def test_the_same_key_alone_or_with_shift_is_the_bars(self):
        self.assertEqual((self.step("alone")["at"], self.step("alone")["taken"]),
                         (clock("08:29"), True))
        self.assertEqual((self.step("with Shift")["at"], self.step("with Shift")["taken"]),
                         (clock("08:19"), True))


if __name__ == "__main__":
    unittest.main()
