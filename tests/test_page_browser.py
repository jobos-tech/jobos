"""The page's script, run once by a headless Chrome against a server of this test.

`tests/test_page_files.py` reads the page's files, which cannot say whether the script runs
at all. Here a Chrome loads the page with a ticket in its address, and the test reads the
page as the script left it: signed in, with a day of a job on it. The Chrome has no window,
a profile and a home in a temporary directory, and no name resolves for it; it is asked for
loopback only. Where no Chrome is found, or the one found does not start, the tests are
skipped. Where it does and the page keeps it from printing the page, they fail.
`JOBOS_TEST_CHROME` names the Chrome to use.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from jobos import ring
from jobos.server import downloads, transcribe
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store
from tests.test_page_files import Reader

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period
MARKUP = '<img src=x onerror="document.title=1">'
SAID = 'It says <b>so</b> <script>document.title = 2</script> here.'
SECONDS = 120
EMPTY = "about:blank"   # a page that needs nothing of JobOS and no network

UNTIL = """
  function sleep(ms) {
    return new Promise(function (resolve) { setTimeout(resolve, ms); });
  }
  /* Leave what was found in the page, where `driven` reads it. */
  function leave() {
    const left = document.getElementById("driven") || document.createElement("pre");
    left.id = "driven";
    left.textContent = JSON.stringify(seen);
    document.body.appendChild(left);
  }
  /* Keep what went wrong as the fault that `driven` fails the test with, in its own words and
     after what `how` says of it. The first one stands, because what goes wrong after it can
     follow from it. What the page itself throws is no `Error` and has fields alone. */
  function failed(thrown, how) {
    const words = String(thrown && thrown.stack || thrown);
    seen.fault = seen.fault || (how || "") +
      (words === "[object Object]" ? JSON.stringify(thrown) : words);
    leave();
  }
  /* Nothing on the page need show an error that its script does not catch, or a promise that
     is rejected and that nothing handles. They are said as the browser's console says them. */
  window.addEventListener("error", function (event) {
    failed(event.error || event.message, "Uncaught ");
  });
  window.addEventListener("unhandledrejection", function (event) {
    failed(event.reason, "Uncaught (in promise) ");
  });
  /* Wait until `found` says yes, for ten seconds of the page's own time at most, which can
     be over in one of real time. What has not come by then ends the steps, and `driven`
     fails the test with the name `what` and the last step that was noted. The sentence that
     the page shows then can be the reason: it says above the day that its ticket was too old,
     and under the screen why there is no picture. The fault is kept here, because the wait
     can be in a function that the page calls, and the page catches what is thrown there. */
  async function until(what, found) {
    for (let tries = 0; !found(); tries += 1) {
      if (tries === 200) {
        const says = document.getElementById("said").textContent ||
          document.getElementById("trouble").textContent;
        const vain = new Error("waited in vain for " + what + " (last step: " +
          Object.keys(seen).slice(-1) + ")" + (says && "; the page says: " + says));
        failed(vain);
        throw vain;
      }
      await sleep(50);
    }
  }
  /* Take the steps, and leave what they found. */
  function run(steps) {
    steps().catch(failed).then(leave);
  }
"""
"""What the lines that a test adds to the page's script have in common. They keep what they find
in the object `seen`, wait with `until` and take their steps with `run`, which leaves `seen` in
the page as `driven` reads it."""


def chrome():
    """The Chrome to run: the one the environment names, or one that is found."""
    named = os.environ.get("JOBOS_TEST_CHROME")
    if named:
        return named
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    mac = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    return mac if os.path.exists(mac) else None


class NotPrinted(Exception):
    """A Chrome did not print a page. The text says what it did instead, and the last line that
    it wrote about that, where there is one."""


def loaded(program, home, address, budget=20000):
    """The page at `address` as a Chrome leaves it once its script has run: its markup.

    Where the Chrome does not print it, the same Chrome is started in the same way for an
    empty page. Raises `AssertionError` where it prints that one: it runs on this computer, and
    the page kept it from ending or brought it down. Raises `unittest.SkipTest` where it prints
    neither.

    The Chrome reads the page when `budget` milliseconds of the page's own time have
    passed. That time stands still while the page waits for the server and runs on at once
    while it waits for nothing, so a minute of it takes no minute."""
    try:
        markup = printed(program, home, address, budget)
    except NotPrinted as fault:
        try:
            printed(program, home, EMPTY, budget)
        except NotPrinted:
            raise unittest.SkipTest(str(fault)) from None
        raise AssertionError("the page was not printed, although the same Chrome prints an "
                             f"empty one: {fault}") from None
    reader = Reader()
    reader.feed(markup)
    reader.close()
    return list(reader.root.walk())


def printed(program, home, address, budget):
    """What a Chrome prints of the page at `address`. Raises `NotPrinted` where it does not end
    within `SECONDS`, ends with an error or prints no page."""
    environment = {**os.environ, "HOME": str(home), "TMPDIR": str(home), "TZ": "UTC",
                   "XDG_CONFIG_HOME": str(home / "config"),
                   "XDG_CACHE_HOME": str(home / "cache")}
    words = [program, "--headless=new", "--no-first-run", "--no-default-browser-check",
             "--use-mock-keychain",     # its home has no keychain, and macOS would ask for one
             "--disable-gpu", "--disable-extensions", "--disable-background-networking",
             "--disable-component-update", "--disable-sync", "--mute-audio",
             "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
             f"--user-data-dir={home / 'profile'}", f"--virtual-time-budget={budget}",
             "--dump-dom", address]
    # A session of its own, so that everything the Chrome started ends with it.
    started = subprocess.Popen(words, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, env=environment,
                               start_new_session=sys.platform != "win32")
    late = False
    try:
        started.communicate(timeout=SECONDS)
    except subprocess.TimeoutExpired:
        late = True
    finally:
        if sys.platform != "win32":
            try:
                os.killpg(started.pid, signal.SIGKILL)
            except OSError:
                pass
        started.kill()
        out, err = started.communicate()    # all that it wrote, also until it was given up
    markup = out.decode("utf-8", "replace")
    if late:
        fault = f"{program} did not end within {SECONDS} seconds"
    elif started.returncode != 0:
        fault = f"{program} ended with status {started.returncode}"
    elif "<html" not in markup:
        fault = f"{program} ended with status 0 and printed no page"
    else:
        return markup
    for line in err.decode("utf-8", "replace").strip().splitlines()[-1:]:
        fault += f"; its last line: {line}"
    raise NotPrinted(fault)


def driven(elements):
    """What a test's own lines in the page's script found, as they left it in the page of
    `elements`. Raises `AssertionError` with what went wrong first where a step failed, a wait
    of `UNTIL` ran out, or the page's script left an error uncaught or a rejected promise
    unhandled, also after the last step. Raises it where the lines left nothing, too."""
    left = [element for element in elements if element.attrs.get("id") == "driven"]
    if not left:
        raise AssertionError("the steps left nothing in the page: its script failed before them, "
                             "or they had not ended when the page was read")
    seen = json.loads("".join(left[0].strings()))
    if "fault" in seen:
        raise AssertionError(f"a step on the page failed: {seen['fault']}")
    return seen


class Served(unittest.TestCase):
    """A server with a job on it, and one Chrome that loads the page from it."""

    ADDRESS = "#ticket={ticket}&job=acme&day=2026-03-14&client={client}&at={at}"

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cls.store = Store(root / "server.db")
        cls.addClassCleanup(cls.store.close)
        cls.store.add_job("acme", "Acme Ltd")
        laptop, _ = cls.store.pair(cls.store.invite("acme"), "laptop", "linux")
        other, _ = cls.store.pair(cls.store.invite("acme"), MARKUP, "windows")
        for client, start in ((laptop, T0), (laptop, T0 + 300), (other, T0 + 3600)):
            cls.store.record_segment(client.id, "acme", ring.segment_name("v", start), "v",
                                     start, 100, "0" * 64)
        cls.store.set_meetings("acme", laptop.id, 0, [
            {"start": T0, "end": T0 + 600, "sound": "0" * 64}])
        [meeting] = cls.store.meetings("acme")
        document = {"input": "0" * 64, "turns": [
            {"start": T0 + 4.5, "end": T0 + 9, "side": "them", "text": "Good morning."},
            {"start": T0 + 12, "end": T0 + 20, "side": "me", "text": SAID}]}
        kept = transcribe.kept(root, "acme", meeting["id"])[0]
        kept.parent.mkdir(parents=True)
        kept.write_text(json.dumps(document), encoding="utf-8")
        cls.store.mark_meeting("acme", meeting["id"], "ready")

        # No ffmpeg is named, so no picture is cut: the page says that in a sentence, and
        # everything else on it is the same with and without one.
        cls.service = Service(cls.store, Archive(root), "owner-token-for-tests",
                              ffmpeg=str(root / "no-ffmpeg"))
        cls.service.settings = {}
        cls.service.downloads = downloads.Downloads(cls.store, cls.service.archive)
        server = make_server(cls.service)
        cls.addClassCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        cls.addClassCleanup(server.shutdown)
        # A short path of its own: a Chrome keeps a socket under its profile, and the path
        # of a socket has a limit.
        home = Path(tempfile.mkdtemp(prefix="c"))
        cls.addClassCleanup(shutil.rmtree, home, True)

        cls.ticket = cls.service.page.ticket()
        cls.page = loaded(chrome(), home, f"http://127.0.0.1:{server.server_address[1]}/" +
                          cls.ADDRESS.format(ticket=cls.ticket, client=laptop.id, at=T0 + 15))

    def found(self, elements, **wanted):
        """The elements that have these attributes, `tag` and `klass` among them."""
        def has(element):
            return all(element.tag == value if name == "tag" else
                       value in (element.attrs.get("class") or "").split() if name == "klass"
                       else element.attrs.get(name) == value for name, value in wanted.items())
        return [element for element in elements if has(element)]

    def one(self, elements, **wanted):
        (element,) = self.found(elements, **wanted)
        return element


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class SignedIn(Served):
    def test_the_ticket_in_the_address_signed_the_page_in_and_was_used_up(self):
        self.assertIsNone(self.service.page.exchange(self.ticket))
        self.assertEqual(self.one(self.page, id="said").text(), "")
        self.assertNotIn("hidden", self.one(self.page, id="shown").attrs)
        self.assertTrue(self.one(self.page, id="title").text().startswith("Acme Ltd, "))

    def test_each_computer_has_a_bar_under_its_name_with_what_was_recorded(self):
        names = [element.text() for element in self.found(self.page, klass="computer")]
        self.assertEqual(sorted(names), sorted(["laptop", MARKUP]))
        bars = self.found(self.page, klass="bar")
        self.assertEqual([bar.attrs.get("role") for bar in bars], ["slider", "slider"])
        self.assertEqual(sorted(len(self.found(list(bar.walk()), klass="stretch"))
                                for bar in bars), [1, 1])
        self.assertEqual(len(self.found(self.page, klass="meeting")), 1)
        (hours,) = self.found(self.page, klass="hours")
        self.assertEqual(len([item for item in hours.walk() if item.tag == "li"]), 24)

    def test_the_moment_of_the_address_is_chosen_and_its_meeting_is_read(self):
        self.assertTrue(self.one(self.page, id="moment").text().startswith("laptop, "))
        (meeting,) = [element for element in self.one(self.page, id="meetings").walk()
                      if element.tag == "button"]
        self.assertIn("transcript ready", meeting.text())
        self.assertEqual(meeting.attrs.get("aria-current"), "true")
        turns = self.found(self.page, klass="turn")
        self.assertEqual([turn.text().split()[-1] for turn in turns], ["morning.", "here."])
        self.assertEqual([turn.attrs.get("aria-current") for turn in turns], [None, "true"])
        self.assertIn("ffmpeg", self.one(self.page, id="trouble").text())

    def test_what_came_from_a_computer_and_from_a_transcript_is_text_and_not_markup(self):
        words = self.found(self.page, klass="words")
        self.assertEqual(words[1].text(), SAID)
        for holder in ("bars", "turns", "meetings"):
            inside = {element.tag for element in self.one(self.page, id=holder).walk()}
            self.assertEqual(inside & {"img", "script", "b"}, set(), holder)
        (title,) = self.found(self.page, tag="title")
        self.assertTrue(title.text().startswith("JobOS: Acme Ltd"), "markup that ran")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class SignedOut(Served):
    ADDRESS = "#job=acme&day=2026-03-14&client={client}&at={at}"

    def test_a_page_without_a_ticket_says_how_to_get_one_and_shows_nothing(self):
        self.assertIn("jobos server page", self.one(self.page, id="said").text())
        self.assertIn("hidden", self.one(self.page, id="shown").attrs)
        self.assertIn("hidden", self.one(self.page, id="choose").attrs)
        self.assertEqual(self.found(self.page, klass="bar"), [])
        for name in ("views", "view-timeline", "view-tasks"):
            self.assertIn("hidden", self.one(self.page, id=name).attrs, name)
        self.assertEqual(self.found(self.page, klass="task"), [])
        self.assertIsNotNone(self.service.page.exchange(self.ticket), "the ticket was not used")


if __name__ == "__main__":
    unittest.main()
