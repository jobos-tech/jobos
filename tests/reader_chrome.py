"""A headless Chrome for the tests of the reader's page scripts.

The reader's scripts go by the marks of an application's page: roles, attributes, element
ids, what is drawn bold. A stand-in written in Python cannot show whether a script finds
them, so these tests run the scripts in a real Chrome, against a page that is written by
hand and served from this computer.

    chrome = Chrome(find())
    chrome.show(html)                       # a fresh copy of a page
    chrome.evaluate(TAB, script, argument)  # the steps of the reader's browser
    chrome.frame(TAB)
    chrome.close()

One Chrome serves a whole test class or module: `show` loads a new copy of a page, so tests
do not see each other's changes. Chrome is started without a window, with a profile of its
own in a temporary directory, and it is kept from asking any host but this computer.

How it works. Chrome is asked to print the page once it has loaded (`--dump-dom`) and ends
by itself when it has. The page it is given holds the page under test in a frame, and a
driver that asks the server here for one step after another and answers each with its
result. A picture that the server does not deliver holds the page's load back until the
last step is done. Then the driver writes how many steps it ran, the picture arrives, and
Chrome prints the page and ends; `close` fails unless that count is in what Chrome printed.
Chrome's virtual time (`--virtual-time-budget`) is not used: it runs ahead of the frames a
page draws, so that a page that draws in animation frames stands still under it.

A hidden tab. The reader works in a tab the person does not see, and such a tab draws no
frame until it is asked for one. A headless page is always visible and draws all the time.
`show` therefore makes the page under test behave as a hidden one unless it is told not to:
the page reports itself hidden, and its animation frames wait until `frame` is called, one
call for one frame. A step is then the only thing that moves the page, and a test says
exactly when something is drawn. A page can say later that the person has brought it to the
front, by defining `document.visibilityState` and `document.hidden` anew; its frames stay
the test's to ask for.

What a headless page cannot show: `click` and `key` send the events a pointer and a key
would cause, made by a script and not by the browser's own input.
"""

from __future__ import annotations

import contextlib
import http.server
import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

from tests import test_page_browser

VARIABLE = "JOBOS_TEST_CHROME"
MISSING = ("no Chrome was found to run the page scripts in. Install Chrome or Chromium, or "
           f"set {VARIABLE} to the path of its program (looked on the PATH for: google-chrome, "
           "chromium, chromium-browser, chrome; and on a Mac in /Applications)")

TAB = "tab"
"""What a test passes where the reader's browser takes a tab. There is one page."""

FLAGS = (
    "--headless=new", "--no-first-run", "--no-default-browser-check", "--disable-gpu",
    "--use-mock-keychain",      # its home has no keychain, and macOS would ask for one
    # Nothing of this may leave the computer: no update, no sync, no report, and no name
    # is looked up but this computer's own address.
    "--disable-background-networking", "--disable-component-update", "--disable-sync",
    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
)

STEP_SECONDS = 30.0
"""How long the page may take for one step before the test fails."""

HOLD_SECONDS = 600.0
"""How long the page's load is held back at most, should nobody end it."""

END_SECONDS = 20.0
"""How long Chrome's output is waited for at the end."""

RESULT = '<pre id="jobos-result">'

RUNNER = r"""<!doctype html>
<html><head><meta charset="utf-8"><title>JobOS reader tests</title></head>
<body style="margin:0">
<iframe id="page" style="width:780px;height:560px;border:0"></iframe>
<pre id="jobos-result"></pre>
<script>
(async () => {
  const view = document.getElementById('page');
  const drawn = (page) => new Promise((done) => page.requestAnimationFrame(() => done()));

  function press(page, selector, right) {
    const target = page.document.querySelector(selector);
    if (!target) throw new Error('no element matches ' + selector);
    target.scrollIntoView({block: 'nearest', inline: 'nearest'});
    const box = target.getBoundingClientRect();
    if (!box.width || !box.height) throw new Error('the element has no box to click');
    const x = box.left + box.width / 2, y = box.top + box.height / 2;
    const hit = page.document.elementFromPoint(x, y) || target;
    const button = right ? 2 : 0;
    for (const kind of right ? ['mousedown', 'mouseup', 'contextmenu']
                             : ['mousedown', 'mouseup', 'click']) {
      hit.dispatchEvent(new page.MouseEvent(kind, {bubbles: true, cancelable: true,
                                                   view: page, clientX: x, clientY: y, button}));
    }
  }

  async function run(step) {
    const page = view.contentWindow;
    if (step.op === 'show') {
      await new Promise((done) => { view.onload = done; view.src = step.path; });
    } else if (step.op === 'evaluate') {
      const argument = page.JSON.parse(JSON.stringify(step.argument));
      return await page.eval('(' + step.script + ')')(argument);
    } else if (step.op === 'frame') {
      if (page.__jobosDraw) { await drawn(window); page.__jobosDraw(); } else await drawn(page);
    } else if (step.op === 'click') {
      press(page, step.selector, step.right);
    } else if (step.op === 'key') {
      const target = page.document.activeElement || page.document.body;
      for (const kind of ['keydown', 'keyup']) {
        target.dispatchEvent(new page.KeyboardEvent(kind, {key: step.key, code: step.key,
                                                           bubbles: true, cancelable: true}));
      }
    } else {
      throw new Error('no such step: ' + step.op);
    }
    return null;
  }

  let answer = JSON.stringify({ready: true});
  let steps = 0;
  for (;;) {
    const step = await (await fetch('/step', {method: 'POST', body: answer})).json();
    if (step.op === 'end') break;
    try {
      const value = await run(step);
      answer = JSON.stringify({value: value === undefined ? null : value});
    } catch (error) {
      answer = JSON.stringify({error: String((error && error.name) || 'Error'),
                               message: String((error && error.message) || error)});
    }
    steps += 1;
  }
  document.getElementById('jobos-result').textContent = JSON.stringify({steps});
  await fetch('/release');
})();
</script>
<img src="/hold" alt="">
</body></html>
"""

HIDDEN = r"""
(() => {
  // A tab the person does not see: it says that it is hidden, and it draws a frame only
  // when it is asked for one.
  const waiting = [];
  let last = 0;
  window.requestAnimationFrame = (callback) => {
    waiting.push([last += 1, callback]);
    return last;
  };
  window.cancelAnimationFrame = (handle) => {
    const at = waiting.findIndex((entry) => entry[0] === handle);
    if (at >= 0) waiting.splice(at, 1);
  };
  window.__jobosDraw = () => {
    const now = performance.now();
    for (const [, callback] of waiting.splice(0)) callback(now);
  };
  Object.defineProperty(document, 'visibilityState',
                        {get: () => 'hidden', configurable: true});
  Object.defineProperty(document, 'hidden', {get: () => true, configurable: true});
})();
"""


def find() -> str | None:
    """The Chrome these tests run in, which is the one that the tests of the server's page find
    (`tests/test_page_browser.py`). None where there is none, or where `JOBOS_TEST_CHROME` names
    a program that is not there; the tests are then skipped."""
    program = test_page_browser.chrome()
    return shutil.which(program) if program else None


class PageError(Exception):
    """A step failed. It has the form of the reader's browser error: `code` is `script`
    for a script that threw, `deadline` for a step the page did not answer in time and
    `failed` for anything else."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class Chrome:
    """One headless Chrome and the page it shows. `evaluate`, `frame`, `click` and `key` are
    those of the reader's browser, so that the reader's own functions can be given this."""

    def __init__(self, program: str, seconds: float = 60.0):
        self.log: list[tuple] = []
        """Every step asked of the page since the last `show`, in order."""
        self.faults: list[str] = []
        self.pid = 0
        self.profile = ""
        self._pages: dict[str, bytes] = {}
        self._steps: queue.Queue = queue.Queue()
        self._answers: queue.Queue = queue.Queue()
        self._released = threading.Event()
        self._asked = 0
        self._broken = ""
        self._closed = False
        self._server = _Server(("127.0.0.1", 0), _Handler)
        self._server.chrome = self
        self._thread = threading.Thread(target=self._server.serve_forever, args=(0.05,),
                                        daemon=True)
        self._thread.start()
        self.address = "http://127.0.0.1:%d" % self._server.server_address[1]
        self.profile = tempfile.mkdtemp(prefix="jobos-test-chrome-")
        self._process = subprocess.Popen(
            [program, *FLAGS, "--user-data-dir=" + self.profile, "--dump-dom",
             self.address + "/"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            # A group of its own, so that every process Chrome starts can be ended by the
            # group's number.
            start_new_session=True)
        self.pid = self._process.pid
        try:
            self._answer(seconds)       # the driver's first request: the page is up
        except BaseException:
            self._closed = True
            self._end()
            raise

    def show(self, html: str, hidden: bool = True) -> None:
        """Load a fresh copy of `html` as the page the steps run in. With `hidden` it behaves
        as a tab the person does not see; without, as the headless page it is: visible, and
        drawing by itself."""
        if hidden:
            if "<head>" not in html:
                raise ValueError("the page needs a <head>, where the hidden tab is set up")
            html = html.replace("<head>", "<head><script>" + HIDDEN + "</script>", 1)
        path = "/page/%d" % (len(self._pages) + 1)
        self._pages[path] = html.encode("utf-8")
        self._ask({"op": "show", "path": path})
        self.log = []

    def evaluate(self, tab, script: str, argument=None, seconds: float = 10.0):
        self.log.append(("evaluate", script, argument))
        return self._ask({"op": "evaluate", "script": script, "argument": argument})

    def frame(self, tab, seconds: float = 3.0) -> float:
        self.log.append(("frame",))
        started = time.monotonic()
        self._ask({"op": "frame"})
        return time.monotonic() - started

    def click(self, tab, selector: str, right: bool = False) -> None:
        self.log.append(("click", selector, right))
        self._ask({"op": "click", "selector": selector, "right": right})

    def key(self, tab, key: str) -> None:
        self.log.append(("key", key))
        self._ask({"op": "key", "key": key})

    def close(self) -> None:
        """End Chrome and the server and remove the profile. Raises `PageError` when Chrome
        did not print that the page ran every step it was asked for: a run that cannot show
        its result is a failed one."""
        if self._closed:
            return
        self._closed = True
        printed = self._end()
        if self._broken:
            raise PageError("failed", self._broken)
        start = printed.find(RESULT)
        result = printed[start + len(RESULT):].split("</pre>")[0] if start >= 0 else ""
        if result != json.dumps({"steps": self._asked}, separators=(",", ":")):
            raise PageError("failed", "Chrome was asked for %d steps and printed %r as the "
                            "page's result" % (self._asked, result))

    def _ask(self, step: dict):
        if self._closed or self._broken:
            raise PageError("failed", self._broken or "this Chrome is closed")
        self._asked += 1
        self._steps.put(step)
        answer = self._answer(STEP_SECONDS)
        if "error" in answer:
            raise PageError("script" if step["op"] == "evaluate" else "failed",
                            "%s: %s" % (answer["error"], answer.get("message")))
        return answer.get("value")

    def _answer(self, seconds: float) -> dict:
        ends = time.monotonic() + seconds
        while True:
            try:
                return self._answers.get(timeout=0.2)
            except queue.Empty:
                pass
            status = self._process.poll()
            if status is not None:
                self._broken = "Chrome ended with status %s before the page answered" % status
            elif time.monotonic() >= ends:
                self._broken = "the page did not answer within %g seconds" % seconds
            if self._broken:
                if self.faults:
                    self._broken += "; the server here failed with: " + self.faults[-1]
                raise PageError("failed" if status is not None else "deadline", self._broken)

    def _end(self) -> str:
        """End everything that was started, and return what Chrome printed."""
        self._steps.put({"op": "end"})
        if self._process.poll() is None and not self._broken:
            self._released.wait(10.0)       # the driver's last request lets the page load
        self._released.set()
        try:
            printed = self._process.communicate(timeout=END_SECONDS)[0]
        except subprocess.TimeoutExpired as late:
            # What Chrome printed is there although its output has no end yet: a program that
            # Chrome started can hold it open for longer than Chrome itself lives. (Windows
            # hands nothing over then.)
            printed = late.output or b""
        self._end_processes()
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()
        for _ in range(20):
            shutil.rmtree(self.profile, ignore_errors=True)
            if not os.path.exists(self.profile):
                break
            time.sleep(0.1)     # a file still held by a process that is ending
        return printed.decode("utf-8", "replace")

    def _end_processes(self) -> None:
        """Leave no process of this Chrome behind. They are named by number: the group that
        Chrome was started as the leader of."""
        process = self._process
        if hasattr(os, "killpg"):
            for _ in range(40):
                if not _group_lives(process.pid):
                    break
                time.sleep(0.05)
            else:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(process.pid, signal.SIGKILL)
        if process.poll() is None:
            process.kill()
        if hasattr(os, "killpg"):
            process.stdout.close()      # read already, and another program may hold its other end
            process.wait()
        else:
            process.communicate()


def _group_lives(group: int) -> bool:
    """Whether a process of the group still runs. Where all that is left of it has ended and nobody
    has waited for it yet, macOS answers that this is not permitted."""
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return sys.platform != "darwin"
    return True


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    chrome: Chrome

    def handle_error(self, request, client_address):
        # A request that failed here shows as a step without an answer; the test's
        # message then says why.
        self.chrome.faults.append(repr(sys.exc_info()[1]))


class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        chrome = self.server.chrome
        if self.path == "/":
            self._send(RUNNER.encode("utf-8"))
        elif self.path == "/hold":
            chrome._released.wait(HOLD_SECONDS)
            self._send(b"")
        elif self.path == "/release":
            chrome._released.set()
            self._send(b"")
        elif self.path in chrome._pages:
            self._send(chrome._pages[self.path])
        else:
            self.send_error(404)

    def do_POST(self):
        chrome = self.server.chrome
        answer = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        chrome._answers.put(answer)
        # The request stays open until the test asks for its next step.
        self._send(json.dumps(chrome._steps.get()).encode("utf-8"), "application/json")

    def _send(self, body: bytes, kind: str = "text/html; charset=utf-8") -> None:
        try:
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass    # Chrome has ended and no longer listens
