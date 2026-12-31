"""What stands beside "Watch" and "Play from here" while the page waits for a recording, in a
headless Chrome. On a slow computer that took 36 seconds, and a gray button was all that a person
saw of it.

The server, the player and the lines that drive the page are those of
`tests/test_page_stretch_browser.py`. Where no Chrome is found, or the one found does not start, the
tests are skipped.
"""

import unittest

from tests.test_page2_sight import Sized
from tests.test_page_browser import chrome
from tests.test_page_stretch_browser import PLAYER, Watched

NOTHING = ["", ""]
WATCHING, PLAYING = ["Getting the recording ...", ""], ["", "Getting the recording ..."]


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Waiting(Watched):
    """Each wait gives what stands beside the two buttons a tenth of a second before a second and a
    half is over, a tenth after it, and once the wait has ended."""

    FILES = {("laptop", "8:30"): "timeout"}

    STEPS = PLAYER + """
    await begun();
    await sleep(500);
    function words() {
      return [byId("watching").textContent, byId("playing").textContent];
    }
    function press(name) {
      return function () { byId(name).click(); };
    }
    function chosen(time) {
      return after(function () { click(bar(LAPTOP), place(bar(LAPTOP), at(time))); });
    }
    /* A server that does not answer such a request until `comes` is called. As in a browser, one
       that the page gives up ends at once. */
    const quick = window.fetch;
    let held = null;
    let comes = null;
    window.fetch = function (address, more) {
      if (held === null || !String(address).includes("/" + held)) {
        return quick.call(window, address, more);
      }
      held = null;
      return new Promise(function (resolve, reject) {
        comes = function () { resolve(quick.call(window, address, more)); };
        more.signal.addEventListener("abort", function () { reject(more.signal.reason); });
      });
    };
    /* Where the two buttons are on the page. */
    function places() {
      return ["watch", "play"].map(function (name) {
        const box = byId(name).getBoundingClientRect();
        return [box.left, box.top + window.scrollY];
      });
    }
    /* Have this request of `act` wait, and end that with its answer or with `then`. */
    async function waits(request, act, then) {
      held = request;
      act();
      await until("a request that waits", function () { return held === null; });
      await sleep(1400);
      const found = [words()];
      const before = places();
      await sleep(200);
      found.push(words());
      const meanwhile = places();
      (then || comes)();
      await sleep(300);
      found.push(words());
      await sleep(1700);
      return { words: found.concat([words()]), before: before, meanwhile: meanwhile,
               says: byId("trouble").textContent,
               player: !player.hidden, button: byId("watch").textContent,
               off: byId("play").disabled };
    }

    await open(null, "laptop", "8:10", "8:34");
    await chosen("8:20");
    seen.played = await waits("play", press("play"));
    await chosen("8:32");
    seen.fails = await waits("play", press("play"));
    await chosen("8:20");
    seen.another = await waits("play", press("play"), function () {
      click(bar(LAPTOP), place(bar(LAPTOP), at("8:12")));
    });

    /* A stretch, whose files are listed first. */
    await open(null, "laptop", "8:10", "8:34");
    seen.watched = await waits("play", press("watch"));
    seen.stopped = await waits("play", function () {
      byId("watch").click();
      byId("watch").click();
    }, press("watch"));
    seen.listed = await waits("pieces", press("watch"));
    /* The player comes to the end of a file, and the next one is late. It can be sent there only
       once it has read the file. How long that takes by the clock of the page is chance, so the
       file has to play before. */
    await plays(function () { }, 1);
    seen.next = await waits("play", function () { player.currentTime = 299.9; });

    /* What comes at once needs no word. */
    await chosen("8:20");
    const read = [];
    const watcher = new MutationObserver(function () { read.push(words()); });
    ["watching", "playing"].forEach(function (name) {
      watcher.observe(byId(name), { childList: true, characterData: true, subtree: true });
    });
    byId("play").click();
    await sleep(3000);
    byId("watch").click();
    await sleep(3000);
    seen.quick = { read: read, player: !player.hidden, button: byId("watch").textContent };
    """

    def waited(self, name, beside):
        seen = self.seen[name]
        self.assertEqual(seen["words"], [NOTHING, beside, NOTHING, NOTHING], name)
        self.assertEqual(seen["meanwhile"], seen["before"], "a button has moved")
        return seen

    def test_beside_play_it_is_said_until_the_recording_is_there(self):
        seen = self.waited("played", PLAYING)
        self.assertEqual((seen["says"], seen["player"], seen["off"]), ("", True, False))

    def test_a_recording_that_does_not_come_leaves_the_reason_alone(self):
        seen = self.waited("fails", PLAYING)
        self.assertEqual(seen["says"], "The server took too long over this. Try it once more.")
        self.assertEqual((seen["player"], seen["off"]), (False, False))

    def test_whoever_chooses_another_moment_is_told_nothing_of_the_first(self):
        self.assertFalse(self.waited("another", PLAYING)["player"])

    def test_beside_watch_it_is_said_until_the_first_file_is_there(self):
        for name in ("watched", "listed"):
            seen = self.waited(name, WATCHING)
            self.assertEqual((seen["player"], seen["button"]), (True, "Stop"), name)

    def test_the_next_file_is_waited_for_like_the_first(self):
        self.assertEqual(self.waited("next", WATCHING)["button"], "Stop")

    def test_it_goes_with_the_watching(self):
        self.assertEqual(self.waited("stopped", WATCHING)["button"], "Watch")

    def test_what_comes_at_once_needs_no_word(self):
        self.assertEqual(self.seen["quick"], {"read": [], "player": True, "button": "Stop"})


class WaitingInAWideWindow(Waiting, Sized):
    """Where the button under the picture stands at the edge."""

    WINDOW = (1920, 1080)


if __name__ == "__main__":
    unittest.main()
