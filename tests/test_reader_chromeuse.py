"""The caller of the browser tool, with a stand-in for the tool's program.

The stand-in is a program that a test writes into a temporary directory. It notes how it was
started, and answers from a table and from a browser of its own that it keeps in a file. No
test starts the real tool, and the home directory in which the tool's files are looked for is
a temporary one. The one class that needs a page, `InAPage`, starts a Chrome without a window
where it finds one.
"""

import base64
import contextlib
import errno
import hashlib
import inspect
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import unittest
from pathlib import Path
from unittest import mock

from jobos import paths
from jobos.client.reader import browser, redraw
from jobos.client.reader.browser import Browser, BrowserError, ChromeUse, Tab
from tests import forked, reader_chrome

FAKE = r'''"""A stand-in for the browser tool.

Every start is appended to `calls.jsonl` beside this file: the arguments, the environment,
the working directory, what stood on standard input, and for a step in a tab the identifier
of the tab that the step was made in.

`table.json` holds answers that a test puts into the tool's mouth. The first entry whose
`when` opens the command answers, if the tab it names, where it names one, is the tab of the
command. An entry with `first` answers only that many times. An entry that says nothing of
the answer (no `data`, `say`, `error` or `raw`) leaves the answer to the browser below and
adds what it names: a wait, or words on standard error.

`browser.json` is a browser with one session of the tool in it. What the table does not
answer is answered from it, as the tool answers in its release 1.7.4, also where that is
odd:

- The session's background process names the session's tabs `t2`, `t3` and so on. A process
  that begins while the session has tabs names them anew from `t1`, in the order that
  `order` says, so a name can come to mean another tab.
- The list of every tab fails while the session has tabs and no process, and begins none.
  Every other command begins one first, but for `close` and the group's name. A process
  that begins for the session's own list and finds no tab of the session makes a blank
  one. For a session that was ended, that list is empty and begins nothing.
- A process outlives its connection to the browser, which ends when the browser is closed
  or the extension is renewed. The list of every tab then fails until the process is asked
  for something else, which connects it anew. It finds the session's tabs that the browser
  still has under the names they had, and its names for further tabs go on.
- A tab that the person closed is gone from the list of every tab and stays in the
  session's own list. Once the tool has closed a tab it goes on to another of the session's,
  and where that is one the person closed, it says that the command failed.
- A tab that the browser unloaded is in both lists, under another identifier. Any step but
  a frame loads its page again. The tab has no size then before somebody looks at it. It
  draws no frame, whatever changes in its page, and a click hits the page and not the
  element that it names, though it is told as made.
- `close` answers in three ways: for a session with a process, for one of which the tool
  has only its record, and for one that has nothing. It tells the tabs that it closed from
  those that were gone before.
- A page that the browser cannot load, here every one at `http://nowhere.invalid/`, is told
  as a failure. The tab that it was to be loaded in is the session's all the same, and it
  shows the browser's own page for the error.
- In a browser that is `still`, a hidden tab draws a frame only for a change in its page:
  a script that animates something there. A picture of such a tab is otherwise given up
  in the words that the tool has for it after its 25 seconds, which the stand-in does not
  wait for.
"""
import hashlib
import json
import os
import sys
import time

here = os.path.dirname(os.path.abspath(__file__))

NO_PROCESS = ("this session has a browser record but no running daemon; use --cdp to name "
              "its existing browser; refusing to list another profile")
LOST = ("action_outcome_unknown: Failed to send CDP command (Target.getTargets): Trying to work "
        "with closed connection. The operation may have run in part; inspect the page before "
        "repeating it.")
ENDED = ("This session has ended (`done` or `close`), so it has no tabs; nothing was opened to "
         "list them. `chrome-use open <url>` starts a new task; `chrome-use tab list --all` "
         "lists every tab in Chrome without connecting.")
GONE = ("the tab this command was driving is gone \u2014 it navigated across processes (e.g. an "
        "OAuth/SSO redirect) or was closed. Run `tab list` first.")
NOT_LOADED = ("navigation_incomplete: Navigation to %s failed. Chrome shows its error page: "
              "ERR_INTERNET_DISCONNECTED. The requested page did not load; the tab is kept on "
              "the error page. Check the URL and that the site is reachable before trying "
              "again.")
PROFILE = {"dir": "Default", "email": None, "id": "7c2f9a54-0b1d-4e63-8a7f-3d5e6b1c2a90",
           "name": "Your Chrome", "reason": "the only connected profile"}


def read(name, default):
    try:
        with open(os.path.join(here, name), encoding="utf-8") as file:
            return json.load(file)
    except FileNotFoundError:
        return default


def write(name, value):
    with open(os.path.join(here, name), "w", encoding="utf-8") as file:
        json.dump(value, file)


class Refused(Exception):
    """The tool's own refusal of a command: its words, and its code where it gives one."""


def own(state):
    return [tab for tab in state["tabs"] if tab["owner"] == "self"]


def fresh(state, url, name, **more):
    """A new tab of the session's, at the end of the window's strip."""
    state["made"] += 1
    state["tabs"].append(dict({
        "chrome": 800 + state["made"], "url": url, "title": state["titles"].get(url, url),
        "target": hashlib.md5(b"tab %d" % state["made"]).hexdigest().upper(),
        "owner": "self", "name": name, "group": state["group"]}, **more))
    return state["tabs"][-1]


def begin(state):
    """A background process begins. It finds the tabs of the session that the browser still
    has, names them anew from `t1`, and puts those that stand in no group into one."""
    state["tabs"] = [tab for tab in state["tabs"] if not tab.get("gone")]
    found = own(state)
    if state["order"] == "turned":
        found.reverse()
    for number, tab in enumerate(found, start=1):
        tab["name"] = "t%d" % number
        if tab.get("group") is None:
            tab["group"] = state["group"]
    # Where the session has no tab, the first name goes to a blank tab of the tool's own.
    state["next"] = len(found) + 1 if found else 2
    state["on"] = found[0]["name"] if found else None
    state["running"] = state["record"] = state["used"] = True


def connect(state):
    """The process of the session connects to the browser anew."""
    state["tabs"] = [tab for tab in state["tabs"] if not tab.get("gone")]
    state["lost"] = False


def arrives(url, more=""):
    """Whether the browser can load `url`. Where it cannot, the tool says so."""
    if url.startswith("http://nowhere.invalid/"):
        raise Refused(NOT_LOADED % url + more, "navigation_incomplete")


def entry_of(state, name):
    for tab in own(state):
        if tab["name"] == name:
            return tab
    raise Refused("Could not resolve target tab `%s`: Tab %s not found; run `chrome-use tab` "
                  "to list open tabs" % (name, name), "command_failed")


def every(state):
    """The list of every tab of the browser, as the session is shown it."""
    if state["record"] and not state["running"]:
        raise Refused(NO_PROCESS, None)
    if state["lost"]:
        raise Refused(LOST, "action_outcome_unknown")
    shown = [tab for tab in state["tabs"] if not tab.get("gone")]
    rows = []
    for tab in sorted(shown, key=lambda tab: tab["owner"] != "self"):
        row = {"active": bool(tab.get("front")), "audible": False, "chromeTabId": tab["chrome"],
               "discarded": bool(tab.get("discarded")),
               "handle": "chrome-tab:%d" % tab["chrome"], "incognito": False,
               "index": shown.index(tab), "pinned": False, "title": tab["title"],
               "url": tab["url"], "windowId": 700}
        if tab.get("group") is not None:
            row["groupId"] = tab["group"]
        if tab["owner"] == "self":
            row.update(owner={"kind": "self"}, ownerLabel="this session", ownership="created",
                       tabId=tab["name"], targetId=tab["target"])
        else:
            row.update(actOn="--tab chrome-tab:%d --force" % tab["chrome"], needsForce=True,
                       ownership="foreign")
            if tab["owner"] == "user":
                row.update(owner={"kind": "user"}, ownerLabel="the user")
            else:
                # Another session's tab is shown with its identifier cut short.
                row.update(owner={"kind": "session", "live": True, "session": tab["owner"]},
                           ownerLabel="session %s (live)" % tab["owner"],
                           targetId=tab["target"][:8])
        rows.append(row)
    return {"all": True, "browserTabs": rows, "omitted": 0, "readOnly": True,
            "shown": len(rows), "total": len(rows), "windows": 1}


def listed(state):
    """The session's own list, which keeps a tab that the person has closed."""
    rows = []
    for tab in own(state):
        row = {"active": tab["name"] == state["on"], "label": None, "ownership": "created",
               "tabId": tab["name"], "targetId": tab["target"], "title": tab["title"],
               "type": "page", "url": tab["url"]}
        if tab.get("discarded"):
            row["discarded"] = True
        rows.append(row)
    return {"full": True, "tabs": rows}


def closed(tabs):
    """What the tool says of `tabs` of the session that it was asked to close: which it has
    closed, and in a list of their own those that the person had closed before."""
    rows = {False: [], True: []}
    for tab in tabs:
        rows[bool(tab.get("gone"))].append({
            "label": None, "ownership": "created", "tabId": tab["name"],
            "targetId": tab["target"], "title": tab["title"], "url": tab["url"]})
    return dict({"tabsClosed": rows[False]},
                **({"tabsAlreadyGone": rows[True]} if rows[True] else {}))


def recorded(tabs):
    """The same from the tool's record of a session, which has less of a tab."""
    said = closed(tabs)
    for kind, kept in (("tabsClosed", ("ownership", "targetId", "title", "url")),
                       ("tabsAlreadyGone", ("ownership", "targetId"))):
        if kind in said:
            said[kind] = [{key: row[key] for key in kept} for row in said[kind]]
    return said


def session(state, command, name):
    """What the tool answers to a command that names no tab."""
    if command[:3] == ["tab", "list", "--all"]:
        return every(state)
    if command[:2] == ["session", "name"]:
        return {"plain": {"name": command[2], "ok": True, "renamedExistingGroup": True,
                          "session": name}}
    if command == ["close"]:
        if state["running"]:
            data = dict(closed(own(state)), closed=True, verifiedAbsent=True,
                        verifiedBy="extension-tabs")
        elif state["record"]:
            data = dict(recorded(own(state)), closed=True, verifiedAbsent=True,
                        verifiedBy="saved-record")
        else:
            data = {"closed": True, "nothingToClose": True, "tabsClosed": [],
                    "verifiedAbsent": True}
        state["tabs"] = [tab for tab in state["tabs"] if tab["owner"] != "self"]
        state["running"] = state["record"] = state["lost"] = False
        return data
    if command[:2] == ["tab", "list"] and state["used"] and not state["record"]:
        # Of a session that was ended the tool lists nothing, and it begins nothing for it.
        return {"ended": True, "note": ENDED, "tabs": []}
    began = not state["running"]
    # The tool makes a blank tab for a session of which it has a record, and for a name
    # that it has never seen, where the process that begins finds no tab of the session.
    # So it does where a process connects to a browser that was started again.
    blank = state["lost"] or began and (state["record"] or not state["used"])
    name = "t1" if began else "t%d" % state["next"]
    if began:
        begin(state)
    if state["lost"]:
        connect(state)
    if command[:2] == ["tab", "list"]:
        if blank and not own(state):
            state["on"] = fresh(state, "about:blank", name, blank=True)["name"]
            state["next"] += not began
        return listed(state)
    if command[:2] == ["tab", "new"]:
        # The tool closes its blank tab once the session has a tab of its own.
        state["tabs"] = [tab for tab in state["tabs"] if not tab.get("blank")]
        tab = fresh(state, command[2], "t%d" % state["next"])
        state["next"] += 1
        state["on"] = tab["name"]
        arrives(command[2], " The new tab is %s (%s)." % (tab["name"], tab["target"]))
        data = {"label": None, "tabId": tab["name"], "targetId": tab["target"],
                "title": tab["title"], "total": len(own(state)), "url": tab["url"]}
        return dict(data, profile=PROFILE) if began else data
    if command[:2] == ["tab", "close"]:
        tab = entry_of(state, command[2])
        state["tabs"].remove(tab)
        data = {"closed": True, "label": None, "tabId": tab["name"], "verifiedAbsent": True,
                "verifiedBy": "extension-tabs"}
        if not own(state):
            # The tool ends a session with its last tab.
            data.update(closed([tab]), sessionClosed=True)
            state["running"] = state["record"] = False
            return data
        if state["on"] == tab["name"]:
            state["on"] = own(state)[-1]["name"]
        if entry_of(state, state["on"]).get("gone"):
            raise Refused(GONE, "command_failed")
        return data
    return {}


def step(state, tab, command):
    """What the tool answers to a step in `tab`."""
    if command[:1] == ["screenshot"]:
        changed = tab.pop("changed", False)
        if tab.get("sizeless") or state["still"] and not changed:
            raise Refused("CDP error (Page.captureScreenshot): timeout after 25000ms: "
                          "chrome.debugger.sendCommand(Page.captureScreenshot).", "timeout")
        return {"origin": tab["url"], "path": command[1],
                "windowPreparation": {"applicable": False, "platform": "linux",
                                      "restored": False}}
    tab["discarded"] = False        # every other step loads an unloaded tab again
    if command[:1] == ["open"]:
        tab["url"], tab["title"] = command[1], state["titles"].get(command[1], command[1])
        arrives(command[1])
        return {"navigation": "in-page", "profile": PROFILE, "title": tab["title"],
                "url": tab["url"]}
    if command[:1] == ["eval"]:
        if ".animate(" in call["stdin"]:
            tab["changed"] = True       # the page has something to draw
        # A script that returns nothing, as the caller's wrapper in the page answers for it.
        return {"origin": tab["url"], "result": json.dumps({"ok": True})}
    if command[:1] == ["click"]:
        return {"clicked": command[1], "dispatch": "pointer"}
    if command[:2] == ["get", "box"]:
        return {"centerX": 97, "centerY": 43, "height": 46, "inViewport": True,
                "width": 154.3125, "x": 20, "y": 20}
    if command[:1] == ["mouse"]:
        return {{"move": "moved", "down": "pressed", "up": "released"}[command[1]]: True}
    if command[:1] == ["press"]:
        return {"pressed": command[1], "target": "body"}
    return {}


words = sys.argv[1:]
call = {"argv": words, "env": dict(os.environ), "cwd": os.getcwd(), "stdin": sys.stdin.read(),
        "pid": os.getpid()}


def note():
    with open(os.path.join(here, "calls.jsonl"), "a", encoding="utf-8") as log:
        log.write(json.dumps(call) + "\n")


table = read("table.json", {})
if words == ["--version"]:
    note()
    print(table.get("version", "chrome-use 1.7.4"))
    print("Faults are reported at https://example.com/faults")
    sys.exit(table.get("version_exit", 0))
if words[:1] != ["--json"]:
    note()
    print("the stand-in is asked with --json first", file=sys.stderr)
    sys.exit(64)
command, tab = words[1:], None
if command[:1] == ["--tab"]:
    tab, command = command[1], command[2:]
used = read("used.json", {})
answer = {}
for place, entry in enumerate(table.get("answers", [])):
    when = entry.get("when", [])
    if command[:len(when)] != when or entry.get("tab", tab) != tab:
        continue
    if used.get(str(place), 0) >= entry.get("first", 1 << 30):
        continue
    used[str(place)] = used.get(str(place), 0) + 1
    write("used.json", used)
    answer = entry
    break
told = any(key in answer for key in ("data", "say", "error", "raw"))
state, said, refused = read("browser.json", None), None, None
try:
    if tab is None:
        if not told:
            said = session(state, command, call["env"].get("AGENT_BROWSER_SESSION"))
    else:
        if not state["running"]:
            begin(state)
        if state["lost"]:
            connect(state)
        found = entry_of(state, tab)
        if found.get("gone"):
            raise Refused("Failed to switch to target tab `%s`: CDP error (Target."
                          "attachToTarget): No such target %s" % (tab, found["target"]),
                          "command_failed")
        call["ran"], state["on"] = found["target"], tab
        if not told:
            said = step(state, found, command)
except Refused as error:
    refused = error
write("browser.json", state)
note()
sys.stderr.write(answer.get("early", ""))
sys.stderr.flush()
time.sleep(answer.get("sleep", 0))
if refused is not None:
    words, code = refused.args
    print(json.dumps(dict({"success": False, "data": None, "error": words},
                          **({"code": code, "retryable": code == "timeout"} if code else {}))))
    sys.exit(1)
if command[:1] == ["screenshot"] and answer.get("shot", True):
    with open(command[1], "wb") as image:
        image.write(b"not a picture")
if "raw" in answer:
    sys.stdout.buffer.write(bytes.fromhex(answer["raw"]))
elif "error" in answer:
    said = {"success": False, "error": answer["error"]}
    if "code" in answer:
        said["code"] = answer["code"]
    print(json.dumps(said))
elif told or said is None:
    print(json.dumps(answer.get("say", {"success": True, "data": answer.get("data", {})})))
elif "plain" in said:
    print(json.dumps(said["plain"]))
else:
    print(json.dumps({"success": True, "data": said, "error": None}))
sys.stderr.write(answer.get("stderr", ""))
sys.exit(answer.get("exit", 1 if "error" in answer else 0))
'''

GUID = "5f0c9d3e-7a41-4b6e-9d52-0c1e8a7b9f10"
"""The part of the address of the tool's connection that cannot be guessed. Whoever reads the
address can drive the browser, so nothing the caller says may hold it."""

NOTED = "connection-cdp-url"
"""A name for the file in which the tool notes that address. The caller reads the file of the
tool's directory whose name ends in `-cdp-url`."""

FORBIDDEN = ("--force", "--activate", "--front", "--open-profile-window", "bringToFront")
"""What the caller never asks for: a tab that is not its own, or anything shown to the person."""

EVERY = ["tab", "list", "--all", "--limit", "500"]
OWN = ["tab", "list", "--full"]
"""The tool's commands for its list of every tab of the browser, and for a session's own."""


def own_tabs(state):
    """The tabs of the session in the stand-in's browser `state`."""
    return [tab for tab in state["tabs"] if tab["owner"] == "self"]


def page(value=None, kind=None, **more):
    """The tool's answer to a script: what it returned, or the kind of its exception."""
    said = {"ok": True, "value": value} if kind is None else {"ok": False, "kind": kind}
    return dict({"when": ["eval", "--stdin"], "data": {"result": json.dumps(said)}}, **more)


def plain(value):
    """The tool's answer to a script as a serializer writes it that escapes only what it
    must: one line of UTF-8 in which every character of `value` stands as it is."""
    result = json.dumps({"ok": True, "value": value}, ensure_ascii=False)
    line = json.dumps({"success": True, "data": {"result": result}}, ensure_ascii=False)
    return {"when": ["eval", "--stdin"], "raw": (line + "\n").encode("utf-8").hex()}


def failure(action, *arguments, **named):
    """The `BrowserError` that `action` raises."""
    try:
        action(*arguments, **named)
    except BrowserError as error:
        return error
    raise AssertionError("no BrowserError was raised")


class Listening:
    """A port of this computer that accepts connections, as the tool's connection to the
    browser does while the browser runs with the tool's extension."""

    def __init__(self):
        self.socket = socket.socket()
        self.socket.bind(("127.0.0.1", 0))
        self.socket.listen(64)
        self.socket.settimeout(0.05)
        self.port = self.socket.getsockname()[1]
        self._over = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        while not self._over.is_set():
            try:
                connection, _ = self.socket.accept()
            except OSError:
                continue
            connection.close()

    def close(self):
        if not self._over.is_set():
            self._over.set()
            with contextlib.suppress(OSError):      # which ends its wait for a connection
                socket.create_connection(("127.0.0.1", self.port), 1).close()
            self._thread.join()
            self.socket.close()


class Drawn:
    """Stands where the redraw of a still window stands, and notes the waits it is put
    around: how many starts of the tool there had been when each began and ended."""

    def __init__(self, starts):
        self.word, self.count, self.spans, self._starts = "x11", 0, [], starts

    @contextlib.contextmanager
    def during(self):
        began = self._starts()
        try:
            yield
        finally:
            self.count += 2
            self.spans.append((began, self._starts()))

    def look(self):
        return self.word


class Tool(unittest.TestCase):
    """A computer with the stand-in for the tool, and a browser that is connected."""

    CHAT, MAIL = "https://chat.example.com/", "https://mail.example.com/"
    NOWHERE = "http://nowhere.invalid/"
    """An address whose page the stand-in's browser cannot load."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.fake = self.tmp / "fake_tool.py"
        self.fake.write_text(FAKE, encoding="utf-8")
        self.home = self.tmp / "home"
        (self.home / ".chrome-use").mkdir(parents=True)
        self.dirs = paths.Dirs(*(self.tmp / "jobos" / name
                                 for name in ("config", "data", "state")))
        self.listening = Listening()
        self.addCleanup(self.listening.close)
        self.secret = f"ws://127.0.0.1:{self.listening.port}/{GUID}"
        self.address_file = self.home / ".chrome-use" / NOTED
        self.address_file.write_text(self.secret + "\n", encoding="utf-8")
        # What a system needs of its own variables, and three that must not arrive.
        self.env = dict({name: os.environ[name] for name in browser.SYSTEM
                         if name in os.environ},
                        JOBOS_TEST_MARK="of the test's own environment",
                        AGENT_BROWSER_SESSION="another", CHROME_USE_AUTO_UPGRADE="1")
        self.installed = True
        for patch in (mock.patch.object(browser, "program", self.program),
                      mock.patch.object(subprocess, "Popen", forked.popen("fake_tool.py"))):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.nothing_forbidden)
        self.table()
        self.browser()

    def program(self, given=None, env=None, platform=None, home=None):
        if not self.installed:
            return None
        return [sys.executable, "-S", "-E", str(self.fake)]

    def made(self, **more):
        """A caller for the job `acme`. Nothing is drawn again unless a test says so."""
        options = {"dirs": self.dirs, "home": self.home, "env": self.env,
                   "redraw": redraw.Redraw(env={}, platform="none")}
        return ChromeUse("acme", **dict(options, **more))

    def started(self, *urls, answers=(), **more):
        """A caller that has opened a tab for each of `urls`, or one blank tab, and the
        first of its tabs; `self.held` is all of them. The table holds `answers` from then
        on, and the starts so far are forgotten."""
        made = self.made(**more)
        self.held = [made.open(url) for url in urls or ("about:blank",)]
        self.table(*answers)
        self.forget()
        return made, self.held[0]

    def name(self, tab):
        """The tool's name for `tab` at this moment."""
        (found,) = [entry["name"] for entry in own_tabs(self.state())
                    if entry["target"] == tab.id]
        return found

    def where(self):
        """The identifiers of the tabs in which the steps since the last `forget` ran."""
        return {call["ran"] for call in self.calls() if "ran" in call}

    def table(self, *answers, **more):
        (self.tmp / "table.json").write_text(json.dumps(dict({"answers": answers}, **more)),
                                             encoding="utf-8")
        (self.tmp / "used.json").unlink(missing_ok=True)

    def browser(self, **more):
        """A browser with the person's own tab in it and nothing of the reader's, in which
        the tool has never seen the session's name. The stand-in answers from it where the
        table says nothing."""
        self.put(dict({"tabs": [{"chrome": 500, "url": "https://example.com/own",
                                 "title": "The person's own tab", "owner": "user",
                                 "front": True}],
                       "running": False, "record": False, "used": False, "lost": False, "next": 2,
                       "made": 0, "group": 7, "order": "kept", "on": None, "still": False,
                       "titles": {self.CHAT: "Chat", self.MAIL: "Mail"}}, **more))

    def state(self):
        return json.loads((self.tmp / "browser.json").read_text(encoding="utf-8"))

    def put(self, state):
        (self.tmp / "browser.json").write_text(json.dumps(state), encoding="utf-8")

    def change(self, alter):
        """Let `alter` change the browser between two starts of the tool, and return what
        it returns."""
        state = self.state()
        found = alter(state)
        self.put(state)
        return found

    def tool(self, *words):
        """One start of the stand-in by the test itself, as another caller of the session
        would make it: how it ended, and its answer."""
        done = subprocess.run([*self.program(), "--json", *words], capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=60, cwd=str(self.tmp),
                              env=browser.environment("jobos-acme", self.home, self.env,
                                                      sys.platform))
        return done.returncode, json.loads(done.stdout.decode("utf-8"))

    def ends(self, hard=False, order="kept"):
        """The session's background process ends: by itself after its idle time, which
        takes the session's tabs out of their group, or `hard`, which leaves them in it. The
        next process names the tabs in the order `order`, as they stood or turned around."""
        def alter(state):
            state["running"], state["order"] = False, order
            if not hard:
                state["group"] += 1
                for tab in own_tabs(state):
                    tab["group"] = None
        self.change(alter)

    def loses(self, tabs=False):
        """The connection of the session's background process to the browser ends, and the
        process goes on: the extension was renewed, or, with `tabs`, the person closed the
        browser and started it again, and the session's tabs are gone with it."""
        def alter(state):
            state["lost"] = state["running"]
            for tab in own_tabs(state):
                tab["gone"] = tabs
        self.change(alter)

    def closes(self, target):
        """The person closes the reader's tab with the identifier `target`."""
        def alter(state):
            (tab,) = [tab for tab in own_tabs(state) if tab["target"] == target]
            tab["gone"] = True
        self.change(alter)

    def unloads(self, target):
        """The browser unloads the reader's tab with the identifier `target` to save memory.
        The tab then has another identifier and another number, and this returns the
        identifier."""
        def alter(state):
            (tab,) = [tab for tab in own_tabs(state) if tab["target"] == target]
            state["made"] += 1
            tab.update(discarded=True, sizeless=True, chrome=800 + state["made"],
                       target=hashlib.md5(b"tab %d" % state["made"]).hexdigest().upper())
            return tab["target"]
        return self.change(alter)

    def addresses(self):
        """The addresses that the session's tabs show in the stand-in's browser."""
        return [tab["url"] for tab in own_tabs(self.state())]

    def calls(self):
        try:
            lines = (self.tmp / "calls.jsonl").read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []
        return [json.loads(line) for line in lines]

    def asked(self, *opening):
        """What the tool was asked to do, in its order: each command line without the
        `--json` it must begin with, the question for the version left out. With `opening`,
        only the commands that begin so, whichever tab they name."""
        asked = []
        for call in self.calls():
            if call["argv"] == ["--version"]:
                continue
            self.assertEqual(call["argv"][0], "--json", call["argv"])
            words = call["argv"][1:]
            command = words[2:] if words[:1] == ["--tab"] else words
            if command[:len(opening)] == list(opening):
                asked.append(words)
        return asked

    def forget(self):
        self.nothing_forbidden()
        (self.tmp / "calls.jsonl").unlink(missing_ok=True)

    def nothing_forbidden(self):
        for call in self.calls():
            for word in FORBIDDEN:
                self.assertNotIn(word, call["argv"])

    def failed(self, action, *arguments, **named):
        """The `BrowserError` that `action` raises. An exception of the system's own kind is
        not what the interface promises, and fails the test."""
        try:
            return failure(action, *arguments, **named)
        except OSError as error:
            self.fail(f"the caller got {error!r}")

    def refused_by_the_system(self, directory):
        """What the system says when it is asked to make `directory` and cannot."""
        try:
            os.mkdir(directory)
        except OSError as error:
            return error.strerror
        self.fail(f"{directory} could be made")

    def shown(self, error):
        """Everything of an error that a log or a message could come to hold, but for the paths
        of the files in its traceback: those say where this copy of the tests stands."""
        self.assertIsNone(error.__context__, "an error the caller met is not carried along")
        self.assertIsNone(error.__cause__)
        trace = re.sub(r'^  File ".*", line', "  File, line",
                       "".join(traceback.format_exception(error)), flags=re.MULTILINE)
        self.assertNotIn(os.path.dirname(os.path.abspath(__file__)), trace)
        return "\n".join((error.message, str(error), repr(error), repr(error.args), trace))

    def assert_no_address(self, text):
        for part in (GUID, GUID[:8], GUID[-12:], str(self.listening.port)):
            self.assertNotIn(part, text)


class Interface(Tool):
    def test_it_has_the_interfaces_methods_with_the_interfaces_arguments(self):
        for name in ("tabs", "open", "close", "load", "evaluate", "frame", "click", "key",
                     "end"):
            with self.subTest(method=name):
                self.assertEqual(inspect.signature(getattr(ChromeUse, name)),
                                 inspect.signature(getattr(Browser, name)))

    def test_it_starts_without_a_deadline_with_nothing_counted_and_without_a_start(self):
        made = self.made()
        self.assertIsNone(made.deadline)
        self.assertEqual(made.frames, browser.new_frames("off:system"))
        self.assertEqual(made.session, "jobos-acme")
        self.assertEqual(self.calls(), [])
        self.assertFalse(made.directory.exists(), "nothing is written before the first step")


class TheTool(Tool):
    """What the stand-in's browser answers, which is what release 1.7.4 of the tool answers
    in the same place. These tests so say what the caller has to cope with."""

    def new(self, url):
        status, said = self.tool("tab", "new", url)
        self.assertEqual((status, said["success"]), (0, True))
        return said["data"]

    def rows(self):
        status, said = self.tool(*EVERY)
        self.assertEqual(status, 0, said)
        return said["data"]["browserTabs"]

    def listed(self):
        return self.tool(*OWN)[1]["data"]["tabs"]

    def test_a_new_tab_is_answered_with_its_name_and_its_identifier(self):
        first, second = self.new(self.CHAT), self.new(self.MAIL)
        self.assertEqual((first["tabId"], first["title"], first["url"], first["total"]),
                         ("t2", "Chat", self.CHAT, 1))
        self.assertRegex(first["targetId"], r"\A[0-9A-F]{32}\Z")
        self.assertEqual((second["tabId"], second["total"]), ("t3", 2))
        self.assertNotEqual(first["targetId"], second["targetId"])
        # Only the answer of a start that began the background process names the profile.
        self.assertIn("profile", first)
        self.assertNotIn("profile", second)
        # The answer about the group's name has another form than every other answer.
        self.assertEqual(self.tool("session", "name", "JobOS"), (0, {
            "name": "JobOS", "ok": True, "renamedExistingGroup": True, "session": "jobos-acme"}))

    def test_a_page_that_cannot_be_loaded_is_told_as_failed_and_its_tab_is_there(self):
        for tabs in (1, 2):
            status, said = self.tool("tab", "new", self.NOWHERE)
            self.assertEqual((status, said["success"], said["code"]),
                             (1, False, "navigation_incomplete"))
            shown = self.listed()[-1]
            self.assertEqual((len(self.listed()), shown["url"]), (tabs, self.NOWHERE))
            self.assertIn(f"The new tab is {shown['tabId']} ({shown['targetId']})", said["error"])
        # So it is where the page was to be loaded in a tab that was there before.
        chat = self.new(self.CHAT)
        status, said = self.tool("--tab", chat["tabId"], "open", self.NOWHERE)
        self.assertEqual((status, said["code"]), (1, "navigation_incomplete"))
        self.assertNotIn("The new tab", said["error"])
        self.assertEqual([row["url"] for row in self.listed()], [self.NOWHERE] * 3)

    def test_the_list_of_every_tab_says_whose_each_tab_is(self):
        chat = self.new(self.CHAT)
        self.change(lambda state: state["tabs"].append({
            "chrome": 610, "url": "https://example.com/other", "title": "Another program's",
            "owner": "another", "target": "A" * 32, "group": 3}))
        mine, person, other = self.rows()
        self.assertEqual((mine["owner"], mine["tabId"], mine["targetId"], mine["ownership"],
                          mine["groupId"], mine["discarded"]),
                         ({"kind": "self"}, "t2", chat["targetId"], "created", 7, False))
        self.assertEqual((person["owner"], person["ownership"], person["needsForce"]),
                         ({"kind": "user"}, "foreign", True))
        for missing in ("targetId", "tabId", "groupId"):
            self.assertNotIn(missing, person)
        self.assertEqual((other["owner"], other["targetId"], other["groupId"]),
                         ({"kind": "session", "live": True, "session": "another"}, "A" * 8, 3))
        self.assertNotIn("tabId", other)
        # The session's own list shows the session's tabs and no other.
        self.assertEqual(self.listed(), [{
            "active": True, "label": None, "ownership": "created", "tabId": "t2",
            "targetId": chat["targetId"], "title": "Chat", "type": "page", "url": self.CHAT}])

    def test_the_list_of_every_tab_fails_while_no_process_runs_and_begins_none(self):
        self.new(self.CHAT)
        for hard in (True, False):
            with self.subTest(hard=hard):
                self.ends(hard=hard)
                self.assertEqual(self.tool(*EVERY), (1, {
                    "success": False, "data": None,
                    "error": "this session has a browser record but no running daemon; "
                             "use --cdp to name its existing browser; refusing to list "
                             "another profile"}))
                self.assertFalse(self.state()["running"])
                # The session's own list begins a process, and makes no tab.
                self.assertEqual(len(self.listed()), 1)
                self.assertTrue(self.state()["running"])
                self.assertEqual(len(self.rows()), 2)
        # A session that has nothing is shown every tab without a process.
        self.tool("close")
        self.assertEqual(len(self.rows()), 1)
        self.assertFalse(self.state()["running"])

    def test_a_new_process_names_the_tabs_anew_so_that_a_name_can_mean_another_tab(self):
        chat, mail = self.new(self.CHAT), self.new(self.MAIL)
        self.assertEqual((chat["tabId"], mail["tabId"]), ("t2", "t3"))
        self.ends(hard=True)
        self.assertEqual([(row["tabId"], row["targetId"]) for row in self.listed()],
                         [("t1", chat["targetId"]), ("t2", mail["targetId"])])
        # A step under the name that the first tab had is now made in the second.
        self.assertEqual(self.tool("--tab", "t2", "press", "Escape")[0], 0)
        self.assertEqual(self.calls()[-1]["ran"], mail["targetId"])
        self.assertEqual(self.new("about:blank")["tabId"], "t3", "a name the second tab had")
        self.assertEqual({row.get("groupId") for row in self.rows()[:3]}, {7})
        # A process can name the tabs in another order than they stand in.
        self.ends(order="turned")
        self.assertEqual(self.new(self.CHAT)["tabId"], "t4")
        names = {row["targetId"]: row["tabId"] for row in self.rows()[:4]}
        self.assertEqual((names[chat["targetId"]], names[mail["targetId"]]), ("t3", "t2"))
        # The process that ended by itself left the tabs in no group, and the new one put
        # them into a group of another number.
        self.assertEqual({row.get("groupId") for row in self.rows()[:4]}, {8})

    def test_a_tab_the_person_closed_stays_in_the_sessions_own_list(self):
        chat, mail = self.new(self.CHAT), self.new(self.MAIL)
        self.closes(mail["targetId"])
        self.assertEqual([row.get("targetId") for row in self.rows()], [chat["targetId"], None])
        self.assertEqual([(row["tabId"], row["targetId"]) for row in self.listed()],
                         [("t2", chat["targetId"]), ("t3", mail["targetId"])])
        status, said = self.tool("--tab", "t3", "press", "Escape")
        self.assertEqual((status, said["code"]), (1, "command_failed"))
        self.assertIn("No such target " + mail["targetId"], said["error"])
        self.assertNotIn("ran", self.calls()[-1])
        # Asked to close it, the tool takes it off the list.
        self.assertEqual(self.tool("tab", "close", "t3"), (0, {
            "success": True, "error": None,
            "data": {"closed": True, "label": None, "tabId": "t3", "verifiedAbsent": True,
                     "verifiedBy": "extension-tabs"}}))
        self.assertEqual([row["tabId"] for row in self.listed()], ["t2"])
        status, said = self.tool("--tab", "t3", "press", "Escape")
        self.assertEqual((status, said["code"]), (1, "command_failed"))
        self.assertIn("Tab t3 not found", said["error"])
        # A process that begins later does not find a tab that was closed.
        self.closes(chat["targetId"])
        self.ends(hard=True)
        self.assertEqual([row["url"] for row in self.listed()], ["about:blank"])

    def test_a_process_that_outlived_the_browser_lists_nothing_before_it_connects_anew(self):
        chat = self.new(self.CHAT)
        self.new(self.MAIL)
        self.loses()
        self.assertEqual(self.tool(*EVERY)[0], 1)
        self.assertEqual([row["tabId"] for row in self.listed()], ["t2", "t3"],
                         "tabs that the browser still has keep their names")
        self.assertEqual(len(self.rows()), 3)
        self.loses(tabs=True)
        for _ in range(2):
            status, said = self.tool(*EVERY)
            self.assertEqual((status, said["success"], said["code"]),
                             (1, False, "action_outcome_unknown"))
            self.assertIn("closed connection", said["error"])
        # The session's own list connects it. As none of the session's tabs is left, the
        # tool makes a blank one, whose name goes on from the names before.
        (blank,) = self.listed()
        self.assertEqual((blank["tabId"], blank["url"]), ("t4", "about:blank"))
        self.assertEqual([row.get("tabId") for row in self.rows()], ["t4", None])
        self.assertEqual(self.new(self.CHAT)["tabId"], "t5")
        self.assertEqual([row["url"] for row in self.listed()], [self.CHAT])
        # So does every other command.
        self.loses(tabs=True)
        self.assertEqual(self.new(self.CHAT)["tabId"], "t6")
        self.assertEqual(len(self.rows()), 2)
        self.loses(tabs=True)
        status, said = self.tool("--tab", "t6", "press", "Escape")
        self.assertEqual((status, said["code"]), (1, "command_failed"))
        self.assertEqual(len(self.rows()), 1)
        # A session that is ended in that state had its tabs before.
        chat = self.new(self.CHAT)
        self.loses(tabs=True)
        said = self.tool("close")[1]["data"]
        self.assertEqual((said["tabsClosed"], [row["targetId"] for row in said["tabsAlreadyGone"]]),
                         ([], [chat["targetId"]]))
        self.assertEqual(len(self.rows()), 1)

    def test_a_tab_the_browser_unloaded_has_another_identifier_under_the_same_name(self):
        chat, mail = self.new(self.CHAT), self.new(self.MAIL)
        number = self.rows()[1]["chromeTabId"]
        now = self.unloads(mail["targetId"])
        self.assertNotEqual(now, mail["targetId"])
        row = self.rows()[1]
        self.assertEqual((row["tabId"], row["targetId"], row["discarded"]), ("t3", now, True))
        self.assertNotEqual(row["chromeTabId"], number)
        first, second = self.listed()
        self.assertEqual((second["tabId"], second["targetId"], second["discarded"]),
                         ("t3", now, True))
        self.assertNotIn("discarded", first, "the key stands in a row only where it is true")
        # A frame that is asked of it does not come, and the tool gives it up after its
        # own time. The stand-in does not wait that long.
        status, said = self.tool("--tab", "t3", "screenshot", str(self.tmp / "frame.jpg"))
        self.assertEqual((status, said["code"], said["retryable"]), (1, "timeout", True))
        self.assertIn("timeout after 25000ms", said["error"])
        self.assertFalse((self.tmp / "frame.jpg").exists())
        # A load wakes the tab, and it keeps the identifier that the unloading gave it.
        self.assertEqual(self.tool("--tab", "t3", "open", self.MAIL)[0], 0)
        row = self.rows()[1]
        self.assertEqual((row["targetId"], row["discarded"]), (now, False))
        self.assertNotIn("discarded", self.listed()[1])
        # Scripts run in it, and it still draws nothing.
        self.script("t3", "() => { document.body.animate([], 300); }")
        status, said = self.tool("--tab", "t3", "screenshot", str(self.tmp / "frame.jpg"))
        self.assertEqual((status, said["code"]), (1, "timeout"))
        self.assertEqual(self.tool("--tab", "t2", "screenshot", str(self.tmp / "frame.jpg"))[0],
                         0, "the session's other tab draws as before")
        # Nothing in the answer to a click tells that it hit nothing.
        self.assertEqual(self.tool("--tab", "t3", "click", "#send"),
                         self.tool("--tab", "t2", "click", "#send"))

    def test_close_answers_in_three_ways(self):
        nothing = {"closed": True, "nothingToClose": True, "tabsClosed": [],
                   "verifiedAbsent": True}
        self.assertEqual(self.tool("close"), (0, {"success": True, "error": None,
                                                  "data": nothing}))
        self.assertFalse(self.state()["running"], "it begins nothing")
        chat = self.new(self.CHAT)
        self.assertEqual(self.tool("close")[1]["data"], {
            "closed": True, "verifiedAbsent": True, "verifiedBy": "extension-tabs",
            "tabsClosed": [self.row(chat)]})
        self.assertEqual(len(self.rows()), 1)
        # Of a session without a process the tool has only its record of the tabs.
        chat = self.new(self.CHAT)
        self.ends(hard=True)
        self.assertEqual(self.tool("close")[1]["data"], {
            "closed": True, "verifiedAbsent": True, "verifiedBy": "saved-record",
            "tabsClosed": [self.row(chat, "ownership", "targetId", "title", "url")]})
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.tool("close")[1]["data"], nothing)

    def row(self, tab, *keys):
        """What the tool says of a tab of the session's that it was asked to close, with the
        names `keys` alone where they are given. `tab` is what it answered to `tab new`."""
        whole = dict({"label": None, "ownership": "created"},
                     **{key: tab[key] for key in ("tabId", "targetId", "title", "url")})
        return {key: whole[key] for key in keys or whole}

    def test_a_tab_that_was_gone_before_the_close_is_told_apart(self):
        for hard, keys in ((False, ()), (True, ("ownership", "targetId"))):
            with self.subTest(process=not hard):
                chat, mail = self.new(self.CHAT), self.new(self.MAIL)
                if hard:
                    self.ends(hard=True)
                self.closes(mail["targetId"])
                said = self.tool("close")[1]["data"]
                self.assertEqual([row["targetId"] for row in said["tabsClosed"]],
                                 [chat["targetId"]])
                self.assertEqual(said["tabsAlreadyGone"], [self.row(mail, *keys)])
        mail = self.new(self.MAIL)
        self.closes(mail["targetId"])
        self.assertEqual(self.tool("tab", "close", "t2")[1]["data"], {
            "closed": True, "label": None, "sessionClosed": True, "tabId": "t2",
            "verifiedAbsent": True, "verifiedBy": "extension-tabs", "tabsClosed": [],
            "tabsAlreadyGone": [self.row(mail)]})

    def test_closing_a_tab_is_told_as_failed_where_the_tool_goes_on_to_one_that_is_gone(self):
        for on_it in (True, False):
            with self.subTest(the_session_is_on_the_tab_that_is_gone=on_it):
                tabs = [self.new(self.CHAT), self.new(self.MAIL), self.new("about:blank")]
                gone = tabs[2 if on_it else 0]
                self.closes(gone["targetId"])
                status, said = self.tool("tab", "close", tabs[1]["tabId"])
                self.assertEqual(status, 1 if on_it else 0)
                if on_it:
                    self.assertEqual((said["success"], said["code"]), (False, "command_failed"))
                    self.assertIn("this command was driving is gone", said["error"])
                self.assertNotIn(tabs[1]["targetId"],
                                 [row["targetId"] for row in self.listed()], "it is closed")
                # So it is where the tool stood on the tab that it closed.
                status, _ = self.tool("tab", "close", tabs[0 if on_it else 2]["tabId"])
                self.assertEqual(status, 1)
                self.assertEqual([row["targetId"] for row in self.listed()], [gone["targetId"]])
                self.tool("close")

    def test_closing_its_last_tab_ends_the_session(self):
        self.new(self.CHAT)
        mail = self.new(self.MAIL)
        self.assertNotIn("sessionClosed", self.tool("tab", "close", "t2")[1]["data"])
        self.assertEqual(self.tool("tab", "close", "t3")[1]["data"], {
            "closed": True, "label": None, "sessionClosed": True, "tabId": "t3",
            "verifiedAbsent": True, "verifiedBy": "extension-tabs",
            "tabsClosed": [self.row(mail)]})
        state = self.state()
        self.assertFalse(state["running"] or state["record"])
        # The own list of a session that was ended makes no tab, and its next tab is named
        # as a session's first tab is.
        self.assertEqual(self.listed(), [])
        self.assertEqual(self.new(self.CHAT)["tabId"], "t2")

    def test_a_process_that_begins_for_a_session_without_tabs_makes_a_blank_one(self):
        # Under a name that the tool has never seen, the session's own list makes a tab.
        (blank,) = self.listed()
        self.assertEqual((blank["tabId"], blank["url"]), ("t1", "about:blank"))
        self.assertEqual(self.new(self.CHAT)["tabId"], "t2")
        self.assertEqual([row["url"] for row in self.listed()], [self.CHAT],
                         "the tool closes its blank tab once the session has a tab")
        # So it does for a session of which the tool has a record and no process.
        self.ends(hard=True)
        self.change(lambda state: state["tabs"].pop())      # the tab went meanwhile
        (blank,) = self.listed()
        self.assertEqual((blank["tabId"], blank["url"]), ("t1", "about:blank"))
        # For a session that was ended it makes none, and begins no process.
        self.tool("close")
        self.assertEqual(self.tool(*OWN)[1]["data"],
                         {"ended": True, "note": mock.ANY, "tabs": []})
        self.assertEqual(len(self.state()["tabs"]), 1)
        self.assertFalse(self.state()["running"])

    def test_a_still_tab_draws_a_frame_only_for_a_change_in_its_page(self):
        self.browser(still=True)
        tab = self.new(self.CHAT)
        picture = str(self.tmp / "frame.jpg")
        for _ in range(2):
            status, said = self.tool("--tab", tab["tabId"], "screenshot", picture)
            self.assertEqual((status, said["success"], said["code"]), (1, False, "timeout"))
            self.assertIn("timeout after 25000ms", said["error"])
            self.assertFalse(os.path.exists(picture))
            self.script(tab["tabId"], "() => document.title")
            self.assertEqual(self.tool("--tab", tab["tabId"], "screenshot", picture)[0], 1,
                             "a script that changes nothing gives the page nothing to draw")
            self.script(tab["tabId"], "() => { document.body.animate([], 300); }")
            status, said = self.tool("--tab", tab["tabId"], "screenshot", picture)
            self.assertEqual((status, said["data"]["path"]), (0, picture))
            os.remove(picture)
        # Where the browser draws by itself, every picture comes.
        self.browser()
        tab = self.new(self.CHAT)
        self.assertEqual(self.tool("--tab", tab["tabId"], "screenshot", picture)[0], 0)

    def script(self, name, text):
        """One start of the stand-in for the script `text` in the tab `name`."""
        done = subprocess.run([*self.program(), "--json", "--tab", name, "eval", "--stdin"],
                              capture_output=True, input=text.encode("utf-8"), timeout=60,
                              cwd=str(self.tmp),
                              env=browser.environment("jobos-acme", self.home, self.env,
                                                      sys.platform))
        self.assertEqual(done.returncode, 0)

    def test_the_table_answers_before_the_browser_and_can_add_to_its_answer(self):
        self.table({"when": ["tab", "new"], "error": "It broke.", "first": 1},
                   {"when": ["tab", "list", "--full"], "stderr": "a notice\n"})
        self.assertEqual(self.tool("tab", "new", self.CHAT),
                         (1, {"success": False, "error": "It broke."}))
        self.assertEqual(len(self.state()["tabs"]), 1, "the browser was not asked")
        self.assertEqual(self.new(self.CHAT)["tabId"], "t2")
        # An entry that says nothing of the answer leaves the answer to the browser.
        self.assertEqual(len(self.listed()), 1)


class Program(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home = self.tmp / "home"
        self.none = mock.patch.object(browser, "places", lambda *given: [self.tmp / "none"])

    def put(self, *parts):
        path = self.tmp.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n", encoding="utf-8")
        path.chmod(0o755)
        return path

    def test_a_path_that_is_given_is_the_program(self):
        given = self.put("given", "a-chrome-use")
        self.put("home", ".local", "bin", "chrome-use")
        self.assertEqual(browser.program(given, {"PATH": ""}, "linux", self.home), [str(given)])
        self.assertEqual(browser.program(str(given), {}, "linux", self.home), [str(given)])
        # A path that was given and holds nothing is not replaced by another program.
        self.assertIsNone(browser.program(self.tmp / "gone", {"PATH": ""}, "linux", self.home))
        self.assertIsNone(browser.program(self.tmp, {"PATH": ""}, "linux", self.home))

    @unittest.skipUnless(os.name == "posix", "a program without a suffix is a POSIX program")
    def test_without_one_the_path_of_the_environment_is_searched_first(self):
        on_path = self.put("bin", "chrome-use")
        self.put("home", ".local", "bin", "chrome-use")
        self.assertEqual(browser.program(None, {"PATH": str(self.tmp / "bin")}, "linux",
                                         self.home), [str(on_path)])
        # The path of JobOS's own environment is not the one that is searched.
        with mock.patch.dict(os.environ, {"PATH": str(self.tmp / "bin")}), self.none:
            self.assertIsNone(browser.program(None, {}, "linux", self.home))
            self.assertIsNone(browser.program(None, {"PATH": ""}, "linux", self.home))

    def test_then_the_places_the_tools_installer_uses(self):
        installed = self.put("home", ".local", "bin", "chrome-use")
        for platform in ("linux", "darwin"):
            self.assertEqual(browser.program(None, {"PATH": ""}, platform, self.home),
                             [str(installed)])
        self.assertEqual(browser.places("linux", self.home, {}),
                         [self.home / ".local" / "bin" / "chrome-use",
                          Path("/usr/local/bin/chrome-use")])
        self.assertEqual(browser.places("darwin", self.home, {}),
                         browser.places("linux", self.home, {}))
        local = self.tmp / "local"
        self.assertEqual(browser.places("win32", self.home, {"LOCALAPPDATA": str(local)}),
                         [local / "Programs" / "chrome-use" / "chrome-use.exe"])
        self.assertEqual(browser.places("win32", self.home, {}),
                         [self.home / "AppData" / "Local" / "Programs" / "chrome-use"
                          / "chrome-use.exe"])
        there = self.put("local", "Programs", "chrome-use", "chrome-use.exe")
        self.assertEqual(browser.program(None, {"PATH": "", "LOCALAPPDATA": str(local)},
                                         "win32", self.home), [str(there)])

    def test_nowhere_is_no_program(self):
        with self.none:
            self.assertIsNone(browser.program(None, {"PATH": ""}, "linux", self.home))
            self.assertIsNone(browser.program(None, {}, "win32", self.home))


class Environment(unittest.TestCase):
    SWITCHES = {
        "AGENT_BROWSER_KEEP_HIDDEN": "1", "AGENT_BROWSER_NO_AUTO_OPEN": "1",
        "CHROME_USE_NO_BROWSER_SCAN": "1", "CHROME_USE_NO_UPDATE_CHECK": "1",
        "CHROME_USE_NO_UPDATE_NOTICE": "1", "CHROME_USE_AUTO_UPGRADE": "0",
        "AGENT_BROWSER_NO_UPDATE_CHECK": "1", "AGENT_BROWSER_NO_SKILL": "1",
        "AGENT_BROWSER_SITES_NO_AUTO_UPDATE": "1", "AGENT_BROWSER_NO_REPORT_HINTS": "1",
        "AGENT_BROWSER_TIMING": "0", "AGENT_BROWSER_GROUP_CLEANUP_MS": "0",
        "AGENT_BROWSER_IDLE_TIMEOUT_MS": "0"}
    OWN = {"PATH": "/opt/own/bin", "HOME": "/home/you", "JOBOS_HOME": "/srv/jobos",
           "DISPLAY": ":7", "LANG": "another", "AGENT_BROWSER_KEEP_HIDDEN": "0",
           "AGENT_BROWSER_SESSION": "another", "CHROME_USE_AUTO_UPGRADE": "1",
           "AGENT_BROWSER_EXECUTABLE_PATH": "/x", "AGENT_BROWSER_DEDICATED_WINDOW": "1",
           "SYSTEMROOT": "C:\\Windows", "LOCALAPPDATA": "C:\\Users\\you\\AppData\\Local"}

    def test_it_is_the_persons_home_the_switches_and_the_session_and_nothing_else(self):
        home = Path("/home/you")
        for platform in ("linux", "darwin"):
            with self.subTest(platform=platform):
                self.assertEqual(
                    browser.environment("jobos-acme", home, self.OWN, platform),
                    dict(self.SWITCHES, PATH="/usr/bin:/bin", HOME=str(home), LANG="C.UTF-8",
                         AGENT_BROWSER_SESSION="jobos-acme"))
        self.assertNotIn("AGENT_BROWSER_SESSION",
                         browser.environment(None, home, self.OWN, "linux"))

    def test_on_windows_the_systems_own_variables_come_along(self):
        home = Path("C:/Users/you")
        system = {"SYSTEMROOT": "C:\\Windows", "SYSTEMDRIVE": "C:", "PATH": "C:\\Windows",
                  "PATHEXT": ".EXE", "TEMP": "C:\\Temp", "TMP": "C:\\Temp",
                  "USERPROFILE": "C:\\Users\\you", "USERNAME": "you",
                  "APPDATA": "C:\\Users\\you\\AppData\\Roaming",
                  "LOCALAPPDATA": "C:\\Users\\you\\AppData\\Local",
                  "PROGRAMFILES": "C:\\Program Files", "PROGRAMDATA": "C:\\ProgramData",
                  "COMPUTERNAME": "DESK"}
        self.assertEqual(set(browser.SYSTEM), set(system))
        own = dict(self.OWN, **system)
        self.assertEqual(browser.environment("jobos-acme", home, own, "win32"),
                         dict(self.SWITCHES, **system, HOME=str(home), LANG="C.UTF-8",
                              AGENT_BROWSER_SESSION="jobos-acme"))
        # A variable the system does not have is not made up.
        self.assertEqual(browser.environment(None, home, {"SYSTEMROOT": "C:\\Windows"},
                                             "win32"),
                         dict(self.SWITCHES, SYSTEMROOT="C:\\Windows", HOME=str(home),
                              LANG="C.UTF-8"))


class Names(unittest.TestCase):
    def test_a_session_is_named_from_its_job(self):
        self.assertEqual(browser.session_name("acme"), "jobos-acme")
        self.assertEqual(browser.session_name("globex-2"), "jobos-globex-2")
        self.assertNotEqual(browser.session_name("acme"), browser.session_name("globex"))

    def test_a_name_that_could_not_stand_on_a_command_line_or_in_a_path_is_not_used(self):
        for job in ("", "Acme Ltd", "../acme", "acme/b", "--force", "a" * 64, "acme\n", "-a"):
            with self.subTest(job=job):
                name = browser.session_name(job)
                self.assertRegex(name, r"\Ajobos-[0-9a-f]{12}\Z")
                self.assertEqual(name, browser.session_name(job))
        self.assertNotEqual(browser.session_name("Acme Ltd"), browser.session_name("../acme"))


class Versions(unittest.TestCase):
    def test_the_version_is_the_second_word_of_the_first_line(self):
        self.assertEqual(browser.version_of("chrome-use 1.5.318\nFaults: https://example.com"),
                         (1, 5, 318))
        self.assertEqual(browser.version_of("chrome-use 1.7.3\n"), (1, 7, 3))
        self.assertEqual(browser.version_of("chrome-use 2.0"), (2, 0))
        for said in ("", "chrome-use", "another 1.5.318", "chrome-use latest", "1.5.318",
                     "chrome-use 1.5.318-beta", "a notice\nchrome-use 1.5.318", "chrome-use 1"):
            with self.subTest(said=said):
                self.assertIsNone(browser.version_of(said))

    def test_versions_are_compared_as_numbers(self):
        self.assertEqual(browser.MINIMUM, (1, 7, 4))
        for older in ("1.7.3", "1.5.318", "1.7", "0.10.2"):
            with self.subTest(older=older):
                self.assertLess(browser.version_of(f"chrome-use {older}"), browser.MINIMUM)
        for newer in ("1.7.10", "1.10.2", "2.0"):
            with self.subTest(newer=newer):
                self.assertGreater(browser.version_of(f"chrome-use {newer}"), browser.MINIMUM)


class Faults(unittest.TestCase):
    def of(self, said, code=""):
        return browser.fault("press a key", said, code)

    def test_a_tab_that_is_not_the_sessions_is_refused(self):
        for said in ("Refusing to act on `chrome-tab:812`: this session does not own it.",
                     "Refusing to select `t4`: this session does not own it; ask its owner.",
                     "The tab of t3 is gone. Refusing to act on it rather than guess."):
            with self.subTest(said=said):
                self.assertEqual(self.of(said), ("refused", browser.refusal().message))

    def test_a_browser_that_is_not_connected_is_told_apart(self):
        for said in ("The extension isn't connected yet.", "The browser is not connected.",
                     "The browser at that address is not accepting connections.",
                     "The extension is not running.",
                     "The extension isn't installed.", "Disconnected from the browser.",
                     "DISCONNECTED"):
            with self.subTest(said=said):
                code, message = self.of(said)
                self.assertEqual(code, "not_connected")
                self.assertIn("Chrome is closed", message)
        code, message = self.of("profile not open: Chrome runs and shows no window.",
                                "profile_not_open")
        self.assertEqual(code, "not_connected")
        self.assertIn("no open window", message)
        self.assertEqual(self.of("Auto-launch failed: profile not open: no window")[0],
                         "not_connected")

    def test_a_computer_without_a_network_is_not_a_browser_that_is_closed(self):
        # The browser's own name for that error is among the tool's words for a page that
        # did not load.
        for name in ("ERR_INTERNET_DISCONNECTED", "DNS_PROBE_FINISHED_NO_INTERNET",
                     "ERR_CONNECTION_TIMED_OUT"):
            with self.subTest(name=name):
                code, message = self.of("navigation_incomplete: Navigation to "
                                        "https://example.com/ failed. Chrome shows its error "
                                        f"page: {name}.", "navigation_incomplete")
                self.assertEqual(code, "failed")
                self.assertIn(name, message)

    def test_a_step_the_tool_gave_up_for_time_is_a_matter_of_time(self):
        for said, code in (("The capture timed out after 25000 ms.", ""),
                           ("CDP error: Timeout after 8 s", ""), ("It took too long.", "timeout")):
            with self.subTest(said=said):
                found, message = self.of(said, code)
                self.assertEqual(found, "deadline")
                self.assertIn("press a key", message)

    def test_a_scripts_exception_is_named_by_its_kind_whatever_the_page_says(self):
        self.assertEqual(self.of("Evaluation error: TypeError: the page's own words"),
                         ("script", browser.script_error("TypeError").message))
        self.assertEqual(self.of("Evaluation error: SyntaxError: Unexpected token"),
                         ("script", browser.script_error("SyntaxError").message))
        for said in ("Evaluation error: Quarterly figures: are down", "Evaluation error",
                     "Evaluation error: the page says it timed out and is not connected",
                     "Evaluation error: Error in a tab this session does not own it"):
            with self.subTest(said=said):
                self.assertIn(self.of(said), (("script", browser.script_error().message),
                                              ("script", browser.script_error("Error").message)))
        self.assertEqual(self.of("Evaluation error: the page says it timed out")[0], "script")

    def test_a_session_without_a_process_is_told_without_the_tools_advice(self):
        said = ("this session has a browser record but no running daemon; use --cdp to name "
                "its existing browser; refusing to list another profile")
        self.assertEqual(self.of(said), (
            "failed", "The browser tool could not press a key: it has no background process "
                      "for the reader's session."))
        self.assertEqual(self.of("There is no running daemon.")[1], self.of(said)[1])
        self.assertEqual(self.of(said, "command_failed"), self.of(said))
        # A script's exception and a matter of time come first, as with every failure.
        self.assertEqual(self.of("Evaluation error: Error: no running daemon")[0], "script")
        self.assertEqual(self.of(said, "timeout")[0], "deadline")

    def test_a_refusal_that_repeats_the_page_is_told_without_its_words(self):
        for code in ("selector_ambiguous", "element_not_found", "element_occluded", "stale_ref",
                     "kept_ref_unverified"):
            with self.subTest(code=code):
                found, message = self.of("3 elements match: the page's own words, which are "
                                         "not connected and timed out", code)
                self.assertEqual(found, "failed")
                self.assertNotIn("own words", message)
                self.assertIn(code, message)

    def test_a_script_step_that_fails_otherwise_is_told_without_the_tools_words(self):
        # For this one step the tool's words can be the page's.
        code, message = browser.fault("run a script", "Unexpected token: the page's own words",
                                      "command_failed")
        self.assertEqual(code, "failed")
        self.assertIn("run a script", message)
        for word in ("own words", "Unexpected", "command_failed"):
            self.assertNotIn(word, message)
        self.assertEqual(browser.fault("run a script", "It broke.")[1], message)
        # What is known before that is known for this step as for every other.
        self.assertEqual(browser.fault("run a script", "Evaluation error: TypeError: words"),
                         ("script", browser.script_error("TypeError").message))
        self.assertEqual(browser.fault("run a script", "It timed out.")[0], "deadline")
        self.assertEqual(browser.fault("run a script", "The browser is not connected.")[0],
                         "not_connected")
        self.assertEqual(browser.fault("run a script", "this session does not own it")[0],
                         "refused")
        self.assertIn("stale_ref", browser.fault("run a script", "words", "stale_ref")[1])

    def test_anything_else_is_a_failure_in_the_tools_words_shortened_and_masked(self):
        code, message = self.of("No element matches\n   the selector  #send.", "command_failed")
        self.assertEqual(code, "failed")
        self.assertIn("press a key", message)
        self.assertIn("No element matches the selector #send.", message)
        secret = f"ws://127.0.0.1:43123/{GUID}"
        for said in ("x" * 190 + " " + secret + " and more", secret + " " + "x" * 400,
                     "y" * 600):
            with self.subTest(said=said[:20]):
                code, message = self.of(said)
                self.assertEqual(code, "failed")
                self.assertLess(len(message), 300)
                for part in (GUID, GUID[:8], GUID[-12:], "43123"):
                    self.assertNotIn(part, message)
        self.assertEqual(self.of(json.dumps(None))[0], "failed")


class Source(unittest.TestCase):
    LITERAL = re.compile(r'atob\("([A-Za-z0-9+/=]*)"\)')

    def argument_in(self, text):
        (found,) = self.LITERAL.findall(text)
        return json.loads(base64.b64decode(found, validate=True))

    def test_the_argument_reaches_the_page_as_data_that_the_page_parses(self):
        hostile = {"id": '19:abc"); document.title = "x"; ("', "n": [7, None, True, 1.5],
                   "more": ["</script>", "`${a}`", "a\\b\nc", "\u2028", "\ud83d", "\u00e9"]}
        text = browser.source("(a) => a.id", hostile)
        self.assertEqual(self.argument_in(text), hostile)
        for words in ("document.title", "</script>", "${a}", "19:abc", "\u2028", "\u00e9"):
            self.assertNotIn(words, text)
        text.encode("ascii")        # nothing of the argument stands in it as it is
        # Whatever the argument, the source is the same but for one literal of letters,
        # digits and three signs, which cannot end a string or begin a statement.
        other = browser.source("(a) => a.id", [1, 2])
        self.assertEqual(self.LITERAL.sub("X", text), self.LITERAL.sub("X", other))
        self.assertNotEqual(text, other)
        self.assertIn("JSON.parse(atob(", text)

    def test_without_an_argument_the_script_is_given_none(self):
        self.assertIsNone(self.argument_in(browser.source("() => 1", None)))

    def test_the_script_stands_as_it_is_on_lines_of_its_own(self):
        script = "async (a) => {\n  return a; // the script's last word"
        self.assertIn("\n" + script + "\n", browser.source(script, 1))

    def test_what_is_no_json_value_is_no_argument(self):
        with self.assertRaises(TypeError):
            browser.source("(a) => a", {1, 2})
        with self.assertRaises(ValueError):
            browser.source("(a) => a", float("nan"))


class Connection(Tool):
    def test_a_port_that_accepts_is_a_browser_that_is_connected(self):
        self.assertTrue(browser.accepts(self.home))
        # A tool that was installed under its earlier name keeps its files under that name.
        earlier = self.tmp / "earlier"
        (earlier / ".agent-browser").mkdir(parents=True)
        (earlier / ".agent-browser" / NOTED).write_text(
            f"ws://localhost:{self.listening.port}/{GUID}", encoding="utf-8")
        self.assertTrue(browser.accepts(earlier))

    def test_without_an_address_or_with_nobody_at_it_the_browser_is_not_connected(self):
        self.assertFalse(browser.accepts(self.tmp / "nobody"))
        self.listening.close()
        self.assertFalse(browser.accepts(self.home), "the file outlived what wrote it")

    def test_a_file_the_tool_keeps_for_one_profile_of_the_browser_is_not_the_one(self):
        # Its name goes on after the same words, and its address is another one.
        self.address_file.rename(self.address_file.with_name(NOTED + "-profile-b"))
        self.assertFalse(browser.accepts(self.home))
        self.assertEqual(failure(self.made().open, "about:blank").code, "not_connected")

    def test_only_this_computer_is_ever_asked(self):
        for said in (f"ws://192.0.2.7:{self.listening.port}/{GUID}", f"ws://example.com:80/{GUID}",
                     f"http://127.0.0.1:{self.listening.port}/{GUID}", "", "not an address",
                     f"ws://127.0.0.1/{GUID}",
                     f"ws://127.0.0.1.example.com:{self.listening.port}/{GUID}"):
            with self.subTest(said=said[:30]):
                self.address_file.write_text(said, encoding="utf-8")
                with mock.patch.object(browser.socket, "create_connection") as asked:
                    self.assertFalse(browser.accepts(self.home))
                asked.assert_not_called()
        # A port that is none is no reason to fail.
        self.address_file.write_text(f"ws://127.0.0.1:99999999/{GUID}", encoding="utf-8")
        with mock.patch.object(browser.socket, "create_connection",
                               side_effect=OverflowError) as asked:
            self.assertFalse(browser.accepts(self.home))
        self.assertEqual(asked.call_args.args[0], ("127.0.0.1", 99999999))
        self.address_file.write_bytes(b"\xff\xfe\x00")
        self.assertFalse(browser.accepts(self.home))

    def test_a_step_without_a_connection_starts_nothing(self):
        made, tab = self.started()
        self.address_file.unlink()
        for action, arguments in ((made.tabs, ()), (made.open, ("about:blank",)),
                                  (made.close, (tab,)), (made.load, (tab, "about:blank")),
                                  (made.evaluate, (tab, "() => 1")), (made.frame, (tab,)),
                                  (made.click, (tab, "#send")), (made.key, (tab, "Escape")),
                                  (made.end, ())):
            with self.subTest(action=action.__name__):
                error = failure(action, *arguments)
                self.assertEqual(error.code, "not_connected")
                self.assertIn("Chrome is closed", error.message)
        self.assertEqual(self.calls(), [], "the tool would look for a browser by itself")

    def test_the_tools_own_word_for_it_is_the_same_reason(self):
        made, tab = self.started(answers=[
            {"when": ["press"], "error": "The extension isn't connected yet."},
            {"when": ["click"], "raw": "", "stderr": "error: the browser is not accepting "
                                                     "connections\n", "exit": 1}])
        self.assertEqual(failure(made.key, tab, "Escape").code, "not_connected")
        self.assertEqual(failure(made.click, tab, "#send").code, "not_connected")


class Finding(Tool):
    def test_a_computer_without_the_tool_is_told_where_it_comes_from(self):
        self.installed = False
        made = self.made()
        error = failure(made.open, "about:blank")
        self.assertEqual(error.code, "not_installed")
        self.assertIn("https://github.com/leeguooooo/chrome-use", error.message)
        self.assertEqual(browser.PAGE, "https://github.com/leeguooooo/chrome-use")
        self.assertEqual(self.calls(), [])
        # It is looked for again at the next step: it may have been installed meanwhile.
        self.installed = True
        self.assertEqual(self.name(made.open("about:blank")), "t2")

    def test_the_program_that_is_given_is_the_one_that_is_looked_for(self):
        with mock.patch.object(browser, "program", return_value=None) as looked:
            failure(self.made(program="/opt/tool/chrome-use", platform="darwin").open,
                    "about:blank")
        looked.assert_called_once_with("/opt/tool/chrome-use", self.env, "darwin", self.home)

    def test_an_older_tool_is_not_used_and_the_person_is_told_where_a_newer_one_is(self):
        for version in ("1.7.3", "1.5.318", "0.9"):
            with self.subTest(version=version):
                self.table(version=f"chrome-use {version}")
                made = self.made()
                error = failure(made.open, "about:blank")
                self.assertEqual((error.code, error.message), (
                    "too_old", f"The chrome-use on this computer is version {version}, and the "
                               "reader needs 1.7.4 or newer. A newer one is installed from "
                               "https://github.com/leeguooooo/chrome-use."))
                self.assertEqual([call["argv"] for call in self.calls()], [["--version"]])
                self.forget()

    def test_the_oldest_tool_that_is_accepted_is_used(self):
        self.table(version="chrome-use 1.7.4")
        self.assertEqual(self.name(self.made().open("about:blank")), "t2")

    def test_the_version_is_asked_once_in_a_closed_environment_without_a_session(self):
        self.table(version="chrome-use 1.8.0")
        made = self.made()
        tab = made.open("about:blank")
        made.key(tab, "Escape")
        made.tabs()
        versions = [call for call in self.calls() if call["argv"] == ["--version"]]
        self.assertEqual(len(versions), 1)
        self.assertEqual(self.calls()[0], versions[0], "before anything is asked of it")
        self.assertNotIn("AGENT_BROWSER_SESSION", versions[0]["env"])
        self.assertNotIn("JOBOS_TEST_MARK", versions[0]["env"])
        self.assertEqual(versions[0]["env"]["CHROME_USE_NO_UPDATE_CHECK"], "1")

    def test_a_tool_that_does_not_say_its_version_or_cannot_start_is_a_failure(self):
        for more in ({"version": "a program of another kind"}, {"version_exit": 3}):
            with self.subTest(more=more):
                self.table(**more)
                error = failure(self.made().open, "about:blank")
                self.assertEqual(error.code, "failed")
                self.assertIn("version", error.message)
        missing = [str(self.tmp / "no-such-program")]
        with mock.patch.object(browser, "program", return_value=missing):
            error = failure(self.made().open, "about:blank")
        self.assertEqual(error.code, "failed")
        self.assertIn("could not be started", error.message)


class Starts(Tool):
    def test_every_start_has_json_first_the_closed_environment_and_a_directory_of_its_own(self):
        self.table(page(1))
        made = self.made()
        with mock.patch.object(browser.subprocess, "run", wraps=subprocess.run) as ran, \
                mock.patch.object(browser, "quiet", return_value={"close_fds": True}):
            tab = made.open("https://chat.example.com/")
            made.key(tab, "Escape")
            made.evaluate(tab, "() => 1")
            made.tabs()
        closed = browser.environment("jobos-acme", self.home, self.env, sys.platform)
        self.assertGreater(len(ran.call_args_list), 6)
        for call in ran.call_args_list[1:]:
            command, options = call.args[0], call.kwargs
            self.assertEqual(command[:4], self.program())
            self.assertEqual(command[4], "--json", "after `--` it would be typed as text")
            self.assertEqual(options["env"], closed)
            self.assertEqual(Path(options["cwd"]), made.directory)
            self.assertIs(options["close_fds"], True, "what keeps a window from opening")
            self.assertGreater(options["timeout"], 0)
            self.assertLessEqual(options["timeout"], 60)
            if "eval" in command:
                self.assertIsInstance(options["input"], bytes)
            else:
                self.assertEqual(options["stdin"], subprocess.DEVNULL)
        self.assertEqual(ran.call_args_list[0].kwargs["env"],
                         browser.environment(None, self.home, self.env, sys.platform))
        self.assertEqual(made.directory, self.dirs.state / "reader" / "jobos-acme")
        for call in self.calls():
            self.assertNotIn("JOBOS_TEST_MARK", call["env"])
            self.assertEqual(call["env"]["CHROME_USE_AUTO_UPGRADE"], "0")
            self.assertEqual(call["env"]["AGENT_BROWSER_KEEP_HIDDEN"], "1")
            self.assertEqual(call["env"]["AGENT_BROWSER_IDLE_TIMEOUT_MS"], "0",
                             "left to itself the tool's background process ends when idle")
            self.assertTrue(os.path.samefile(call["cwd"], made.directory))
            self.assertFalse(os.path.samefile(call["cwd"], os.getcwd()))
            if call["argv"] != ["--version"]:
                self.assertEqual(call["env"]["AGENT_BROWSER_SESSION"], "jobos-acme")
                self.assertEqual(call["stdin"] != "", "eval" in call["argv"])

    def test_the_directory_is_the_persons_alone_and_one_for_each_job(self):
        made = self.made()
        made.open("about:blank")
        self.assertTrue(made.directory.is_dir())
        if os.name == "posix":
            self.assertEqual(made.directory.stat().st_mode & 0o777, 0o700)
        other = ChromeUse("globex", dirs=self.dirs, home=self.home, env=self.env,
                          redraw=redraw.Redraw(env={}, platform="none"))
        self.assertEqual(other.directory, self.dirs.state / "reader" / "jobos-globex")
        self.assertEqual(other.session, "jobos-globex")

    def test_a_directory_that_cannot_be_made_is_a_failure_that_says_why(self):
        # A file stands where the directories of the reader's sessions belong.
        self.dirs.state.mkdir(parents=True)
        (self.dirs.state / "reader").write_text("", encoding="utf-8")
        made = self.made()
        reason = self.refused_by_the_system(made.directory)
        for action, arguments in ((made.open, ("about:blank",)), (made.end, ())):
            with self.subTest(action=action.__name__):
                error = self.failed(action, *arguments)
                self.assertEqual((error.code, error.message), (
                    "failed", f"The reader's directory {made.directory} could not be made: "
                              f"{reason}."))
                self.shown(error)
        self.assertEqual(self.calls(), [])
        # A check of the computer says so too, and does not fail.
        try:
            found = made.describe()
        except OSError as error:
            self.fail(f"the check got {error!r}")
        self.assertEqual(found["error"], "failed")
        self.assertIn(str(made.directory), found["message"])
        # A file in its place is told of in the system's words, and a refusal that comes without a
        # reason of the system's is named by its kind.
        (self.dirs.state / "reader").unlink()
        made.directory.parent.mkdir()
        made.directory.write_text("", encoding="utf-8")
        for refuses, reason in (
                (contextlib.nullcontext(), os.strerror(errno.ENOTDIR)),
                (mock.patch.object(browser.files, "private_dir",
                                   side_effect=NotADirectoryError("x")), "NotADirectoryError")):
            with self.subTest(reason), refuses:
                error = self.failed(made.open, "about:blank")
                self.assertEqual((error.code, error.message), (
                    "failed", f"The reader's directory {made.directory} could not be made: "
                              f"{reason}."))

    def test_no_window_is_opened_for_a_start_on_windows(self):
        self.assertEqual(browser.quiet("posix"), {})
        self.assertEqual(browser.quiet("nt"), {"creationflags": 0x08000000})
        self.assertEqual(browser.quiet(), browser.quiet(os.name))
        if os.name == "nt":
            self.assertEqual(browser.quiet()["creationflags"], subprocess.CREATE_NO_WINDOW)

    def test_what_the_tool_prints_beside_its_answer_does_no_harm(self):
        made, tab = self.started(answers=[
            {"when": ["press"], "raw": ("a notice \u00e9\n".encode() + b"\xff\xfe not text\n"
                                        + b'{"success": true, "data": {}}\n').hex(),
             "stderr": "a new version is there\n"},
            {"when": ["click"], "raw": b'["not", "an", "answer"]\n'.hex()},
            {"when": ["eval"], "say": {"success": True, "data": ["not", "an", "object"]}}])
        made.key(tab, "Escape")
        error = failure(made.click, tab, "#send")
        self.assertEqual(error.code, "failed")
        self.assertIn("click", error.message)
        self.assertEqual(failure(made.evaluate, tab, "() => 1").code, "failed")
        # The answer is the last line that is one, whatever stands before it.
        lines = [json.dumps({"success": True, "data": {"result": json.dumps(said)}})
                 for said in ({"ok": False, "kind": "TypeError"}, {"ok": True, "value": 5})]
        self.table({"when": ["eval"], "raw": ("\n".join(lines) + "\n").encode().hex()})
        self.assertEqual(made.evaluate(tab, "() => 5"), 5)

    def test_what_the_tool_printed_instead_of_an_answer_is_counted_and_not_repeated(self):
        # What the tool prints when something went wrong can be a page's text.
        printed, complained = "Quarterly figures: are down \u00e9\n", "it panicked over them"
        made, tab = self.started(answers=[
            {"when": ["press"], "raw": printed.encode("utf-8").hex(), "stderr": complained,
             "exit": 1},
            {"when": ["click"], "raw": "", "exit": 3}])
        error = failure(made.key, tab, "Escape")
        count = len(printed) + len(complained)
        self.assertNotIn(count, (len(printed), len(complained), len(printed.encode("utf-8"))))
        self.assertEqual((error.code, error.message), (
            "failed", "The browser tool gave no answer when it was asked to press a key "
                      f"(characters it printed instead: {count})."))
        for word in ("Quarterly", "figures", "panicked", "\u00e9"):
            self.assertNotIn(word, self.shown(error))
        error = failure(made.click, tab, "#send")
        self.assertEqual((error.code, error.message), (
            "failed", "The browser tool gave no answer when it was asked to click "
                      "(characters it printed instead: 0)."))

    def test_a_line_of_what_the_tool_prints_ends_at_a_line_feed_and_nowhere_else(self):
        answer = json.dumps({"success": True, "data": {}})
        refusal = json.dumps({"success": False, "error": "It broke."})
        made, tab = self.started(answers=[
            # A carriage return before the line feed is not part of the line.
            {"when": ["press"], "raw": f"a notice\r\n{answer}\r\n".encode().hex()},
            # One that stands alone ends no line: this is one line, and it is no answer.
            {"when": ["click"], "raw": f"{refusal}\r{answer}\n".encode().hex()}])
        made.key(tab, "Escape")
        error = failure(made.click, tab, "#send")
        self.assertEqual(error.code, "failed")
        self.assertIn("no answer", error.message)

    def test_the_tools_own_code_for_a_refusal_is_read(self):
        made, tab = self.started(answers=[
            {"when": ["click"], "code": "selector_ambiguous",
             "error": "3 elements match: the page's own words, which are not connected"},
            {"when": ["press"], "say": {"success": False, "error": {
                "code": "element_occluded", "message": "the page's own words timed out"}}}])
        for error in (failure(made.click, tab, ".row"), failure(made.key, tab, "Escape")):
            self.assertEqual(error.code, "failed")
            self.assertNotIn("own words", self.shown(error))

    def test_a_refusal_on_windows_is_told_and_nothing_is_repeated_started_or_ended(self):
        # The words are those of the tool's older releases for a session whose browser was
        # started anew. They are a refusal like any other.
        made, tab = self.started(platform="win32", answers=[{
            "when": ["press"], "error": "The tabs of this session could not be recorded before "
                                        "reconnecting: access is denied."}])
        # The tool notes its background process in this file. No process has this number.
        (self.home / ".chrome-use" / f"{made.session}.pid").write_text("987654321\n",
                                                                       encoding="utf-8")
        with mock.patch.object(browser.subprocess, "run", wraps=subprocess.run) as ran, \
                mock.patch.object(os, "kill") as kill:
            error = failure(made.key, tab, "Escape")
        self.assertEqual(error.code, "failed")
        self.assertIn("could not be recorded before reconnecting", error.message)
        self.assertEqual(self.asked(), [EVERY, ["--tab", "t2", "press", "Escape"]])
        self.assertEqual([call.args[0][:4] for call in ran.call_args_list],
                         [self.program()] * 2, "no other program is started")
        kill.assert_not_called()

    def test_an_answer_that_says_it_failed_or_a_start_that_ends_badly_is_a_failure(self):
        made, tab = self.started(answers=[
            {"when": ["press"], "say": {"ok": False, "error": {"code": "x", "message": "no"}}},
            {"when": ["click"], "say": {"success": True, "data": {}}, "exit": 2},
            {"when": ["tab", "close"], "say": {"success": False, "error": "It did not close."}}])
        self.assertEqual(failure(made.key, tab, "Escape").code, "failed")
        self.assertEqual(failure(made.click, tab, "#send").code, "failed")
        error = failure(made.close, tab)
        self.assertEqual(error.code, "failed")
        self.assertIn("It did not close.", error.message)
        self.assertIn("close a tab", error.message)


class Tabs(Tool):
    def test_before_the_first_tab_there_are_none_and_nothing_is_asked(self):
        made = self.made()
        self.assertEqual(made.tabs(), [])
        self.assertEqual(self.calls(), [], "a list would begin a session, which opens a tab")

    def test_the_first_tab_is_a_new_tab_and_the_group_is_named(self):
        made = self.made()
        tab = made.open(self.CHAT)
        self.assertEqual((tab.url, tab.title, tab.loaded), (self.CHAT, "Chat", True))
        self.assertEqual(tab.id, own_tabs(self.state())[0]["target"],
                         "a tab is held by the browser's identifier of it")
        self.assertEqual(self.name(tab), "t2")
        self.assertEqual(self.asked(), [["close"], ["tab", "new", self.CHAT],
                                        ["session", "name", "JobOS"]])
        self.assertEqual(browser.GROUP, "JobOS")
        self.assertEqual(self.addresses(), [self.CHAT])
        self.assertEqual(made.tabs(), [tab])

    def test_a_first_tab_takes_over_no_tab_that_an_earlier_caller_left(self):
        # Asked to open an address, the tool answers with a tab of the session that shows
        # it, or loads it into the tab the session is on. So the tool is asked for a new
        # tab, and what an earlier caller for the job left is closed before.
        for address in (self.CHAT, "https://example.com/another"):
            with self.subTest(address=address):
                earlier = self.made()
                earlier.open(self.CHAT)
                earlier.open(self.MAIL)
                self.forget()
                made = self.made()
                tab = made.open(address)
                self.assertEqual(self.asked()[:2], [["close"], ["tab", "new", address]])
                self.assertEqual(self.asked("open"), [])
                self.assertEqual(self.addresses(), [address],
                                 "one tab for the address, and none of the earlier caller's")
                self.assertEqual(made.tabs(), [tab])
                self.assertEqual(len(self.state()["tabs"]), 2, "the person's tab stays")

    def test_what_an_earlier_caller_left_is_closed_also_where_its_process_has_ended(self):
        for hard in (True, False):
            with self.subTest(hard=hard):
                self.made().open(self.CHAT)
                self.ends(hard=hard)
                made = self.made()
                made.open(self.MAIL)
                self.assertEqual(self.addresses(), [self.MAIL])
                made.end()

    def test_where_what_was_left_cannot_be_closed_no_tab_is_opened(self):
        self.table({"when": ["close"], "error": "A tab is still open."})
        made = self.made()
        error = failure(made.open, self.CHAT)
        self.assertEqual((error.code, error.message), (
            "failed", "The browser tool could not close the tabs that an earlier run left: "
                      "A tab is still open."))
        self.assertEqual(self.asked("tab", "new"), [])
        self.assertEqual(made.tabs(), [])
        self.assertEqual(self.asked("tab", "list"), [], "the caller has begun nothing")

    def test_a_group_that_cannot_be_named_does_not_stop_the_reader(self):
        self.table({"when": ["session", "name"], "error": "The group has no name."})
        self.assertEqual(self.name(self.made().open("about:blank")), "t2")

    def test_a_further_tab_is_a_new_tab_too_and_nothing_is_closed_or_named_for_it(self):
        made, first = self.started(self.CHAT)
        second = made.open(self.CHAT)
        self.assertEqual(self.asked(), [["tab", "new", self.CHAT]])
        self.assertEqual((second.url, second.title, second.loaded), (self.CHAT, "Chat", True))
        self.assertEqual(self.name(second), "t3")
        self.assertNotEqual(second.id, first.id)
        self.assertEqual(self.addresses(), [self.CHAT, self.CHAT],
                         "a tab that shows the address already is not answered with")
        self.assertEqual(made.tabs(), [first, second])

    def test_an_answer_that_does_not_say_which_tab_was_made_is_a_failure(self):
        made, first = self.started()
        for data in ({}, {"tabId": "t9"}, {"targetId": "A" * 32},
                     {"tabId": "t9", "targetId": "A" * 31}, {"tabId": "t9", "targetId": 7},
                     {"tabId": "chrome-tab:9", "targetId": "A" * 32},
                     {"tabId": 9, "targetId": "A" * 32}, {"tabId": "t9", "targetId": "G" * 32}):
            with self.subTest(data=data):
                self.table({"when": ["tab", "new"], "data": data})
                error = failure(made.open, "about:blank")
                self.assertEqual((error.code, error.message), (
                    "failed", "The browser tool opened a tab and did not say which of the "
                              "session's tabs it is."))
        self.assertEqual(made.tabs(), [first])
        # A caller whose first tab came so has begun nothing.
        self.forget()
        made = self.made()
        self.assertEqual(failure(made.open, "about:blank").code, "failed")
        self.assertEqual(made.tabs(), [])
        self.assertEqual(self.asked("tab", "list"), [])
        self.assertEqual(self.asked("session", "name"), [])

    def test_a_page_that_does_not_load_is_told_and_its_tab_is_not_left_behind(self):
        made = self.made()
        error = failure(made.open, self.NOWHERE)
        self.assertEqual(error.code, "failed")
        self.assertIn("ERR_INTERNET_DISCONNECTED", error.message)
        self.assertEqual(self.addresses(), [self.NOWHERE], "the tool keeps the tab")
        # The caller has no first tab yet. The next one ends what the tool began for this.
        self.assertEqual(made.tabs(), [])
        chat = made.open(self.CHAT)
        self.assertEqual(self.addresses(), [self.CHAT])
        # Beside a tab that the caller holds, the tab is there to be loaded again.
        self.assertEqual(failure(made.open, self.NOWHERE).code, "failed")
        self.assertEqual([tab.url for tab in made.tabs()], [self.CHAT, self.NOWHERE])
        again = made.tabs()[1]
        self.assertEqual(failure(made.load, again, self.NOWHERE).code, "failed")
        made.load(again, self.MAIL)
        self.assertEqual([(tab.id, tab.url) for tab in made.tabs()],
                         [(chat.id, self.CHAT), (again.id, self.MAIL)])
        made.end()
        # A caller that gives up after its first tab ends its session as every other does.
        self.assertEqual(failure(made.open, self.NOWHERE).code, "failed")
        made.end()
        self.assertEqual(self.addresses(), [])

    def test_only_an_address_a_browser_loads_is_opened_or_loaded(self):
        made, tab = self.started()
        for url in ("file:///etc/passwd", "javascript:alert(1)", "--force", "chrome://settings"):
            with self.subTest(url=url):
                self.assertEqual(failure(made.open, url).code, "failed")
                self.assertEqual(failure(made.load, tab, url).code, "failed")
        self.assertEqual(self.asked("open"), [])
        self.assertEqual(self.asked("tab", "new"), [])
        self.forget()
        self.assertEqual(failure(self.made().open, "data:text/html,x").code, "failed")
        self.assertEqual(self.calls(), [], "nothing is closed for a tab that cannot be opened")

    def test_the_tabs_are_the_sessions_own_as_the_browser_has_them_now(self):
        made, chat = self.started(self.CHAT, self.MAIL)
        self.change(lambda state: state["tabs"].append({
            "chrome": 610, "url": self.CHAT, "title": "Chat", "owner": "another",
            "target": "A" * 32, "group": 7}))
        self.assertEqual(made.tabs(), self.held)
        self.assertEqual(self.asked(), [EVERY], "one list, which touches no tab")
        made.load(chat, "https://chat.example.com/now")
        self.assertEqual(made.tabs()[0], Tab(chat.id, "https://chat.example.com/now",
                                             "https://chat.example.com/now", True),
                         "with the address and the title that it has now")
        # A tab that the person closed is not among them.
        self.closes(self.held[1].id)
        self.assertEqual([tab.id for tab in made.tabs()], [chat.id])

    def test_a_tab_the_browser_has_unloaded_is_listed_as_not_loaded(self):
        made, chat = self.started(self.CHAT, self.MAIL)
        now = self.unloads(self.held[1].id)
        self.assertEqual(made.tabs(), [chat, Tab(now, self.MAIL, "Mail", False)])

    def test_a_row_that_is_not_one_of_the_sessions_own_is_no_tab(self):
        made, tab = self.started()
        mine = {"owner": {"kind": "self"}, "tabId": "t5", "targetId": "B" * 32,
                "url": self.MAIL, "title": 7}
        rows = [7, "t2", None, mine, dict(mine, owner={"kind": "user"}), dict(mine, owner="self"),
                dict(mine, owner={"kind": "session", "session": "jobos-acme"}),
                dict(mine, owner=None), dict(mine, tabId="chrome-tab:5"), dict(mine, tabId=5),
                dict(mine, targetId="B" * 8), dict(mine, targetId=None),
                {"tabId": "t5", "targetId": "B" * 32}]
        self.table({"when": ["tab", "list", "--all"], "data": {"browserTabs": rows}})
        self.assertEqual(made.tabs(), [Tab("B" * 32, self.MAIL, "", True)])
        for said in ("none", None, {"t5": mine}):
            with self.subTest(said=said):
                made, tab = self.started()
                self.table({"when": ["tab", "list", "--all"], "data": {"browserTabs": said}})
                self.assertEqual(made.tabs(), [])

    def test_a_tab_is_loaded_and_closed_by_the_name_it_has(self):
        made, tab = self.started(self.CHAT, self.MAIL)
        made.load(tab, "https://mail.example.com/inbox")
        self.assertEqual(self.asked("open"),
                         [["--tab", "t2", "open", "https://mail.example.com/inbox"]])
        self.assertEqual(self.addresses(), ["https://mail.example.com/inbox", self.MAIL])
        made.close(tab)
        self.assertEqual(self.asked("tab", "close"), [["tab", "close", "t2"]])
        self.assertEqual(self.addresses(), [self.MAIL])
        self.assertEqual(made.tabs(), self.held[1:])

    def test_after_its_last_tab_is_closed_the_session_begins_anew(self):
        for said in ({}, {"when": ["tab", "close"], "data": {"closed": True}}):
            with self.subTest(said=said):
                # Whether or not the tool says that closing the tab ended the session.
                made, tab = self.started(answers=[said])
                made.close(tab)
                self.forget()
                self.assertEqual(made.tabs(), [])
                self.assertEqual(self.calls(), [])
                self.assertEqual(failure(made.key, tab, "Escape").code, "replaced")
                self.assertEqual(self.calls(), [])
                made.open("about:blank")
                self.assertEqual(self.asked()[:3], [["close"], ["tab", "new", "about:blank"],
                                                    ["session", "name", "JobOS"]])

    def test_the_tools_word_that_closing_a_tab_ended_the_session_is_taken(self):
        made, tab = self.started(self.CHAT, self.MAIL, answers=[
            {"when": ["tab", "close"], "data": {"closed": True, "sessionClosed": True}}])
        made.close(tab)
        self.forget()
        self.assertEqual(made.tabs(), [])
        self.assertEqual(self.calls(), [])

    def test_a_tab_is_closed_also_where_the_tool_closed_it_and_says_that_it_failed(self):
        made, chat = self.started(self.CHAT, self.MAIL, "about:blank")
        self.closes(self.held[2].id)        # the tab that the tool's session is on
        made.close(chat)
        self.assertEqual(self.asked(), [EVERY, ["tab", "close", "t2"], EVERY],
                         "the tab is looked for, and asked to be closed once")
        self.assertEqual(made.tabs(), [self.held[1]])
        # The last tab is the last that the browser has, though the tool still lists the
        # one that the person closed.
        made.close(self.held[1])
        self.forget()
        self.assertEqual(made.tabs(), [])
        self.assertEqual(self.calls(), [], "the session is begun anew by the next tab")

    def test_a_tab_that_the_tool_did_not_close_is_told_so(self):
        broke = {"when": ["tab", "close"], "error": "It broke."}
        made, chat = self.started(self.CHAT, self.MAIL, answers=[broke])
        error = failure(made.close, chat)
        self.assertEqual((error.code, error.message), browser.fault("close a tab", "It broke."))
        self.shown(error)
        self.assertEqual(self.asked(), [EVERY, ["tab", "close", "t2"], EVERY])
        self.assertEqual(made.tabs(), self.held)
        # A look that fails as well decides nothing.
        self.table({"when": ["tab", "list"], "first": 1}, broke,
                   {"when": ["tab", "list"], "error": "The list broke."})
        error = failure(made.close, chat)
        self.assertEqual((error.code, error.message), browser.fault("close a tab", "It broke."))
        self.shown(error)

    def test_a_session_whose_tabs_are_gone_begins_anew(self):
        made, tab = self.started()
        self.tool("close")              # as another caller for the job ends the session
        self.forget()
        self.assertEqual(made.tabs(), [])
        self.assertEqual(self.asked(), [EVERY])
        self.forget()
        self.assertEqual(made.tabs(), [])
        self.assertEqual(self.calls(), [], "a session without a tab is asked for no list")
        made.open("about:blank")
        self.assertEqual(self.asked("session", "name"), [["session", "name", "JobOS"]])

    def test_ending_closes_the_session_and_forgets_its_tabs(self):
        made, tab = self.started(self.CHAT, self.MAIL)
        made.end()
        self.assertEqual(self.asked(), [["close"]])
        self.assertEqual(self.addresses(), [])
        self.assertEqual(len(self.state()["tabs"]), 1, "the person's tab stays")
        self.assertEqual(made.tabs(), [])
        self.assertEqual(failure(made.frame, tab).code, "replaced")
        self.assertEqual(self.asked(), [["close"]])
        # A session an earlier run left is ended too, though this run has not begun one.
        self.made().open(self.CHAT)
        self.forget()
        self.made().end()
        self.assertEqual(self.asked(), [["close"]])
        self.assertEqual(self.addresses(), [])

    def test_a_session_that_could_not_be_ended_is_said_and_begun_anew(self):
        made, tab = self.started()
        self.table({"when": ["close"], "error": "A tab is still open."})
        error = failure(made.end)
        self.assertEqual(error.code, "failed")
        self.assertIn("A tab is still open.", error.message)
        self.assertIn("end its session", error.message)
        self.assertEqual(made.tabs(), [])


STEPS = (("load", ("https://example.com/",)), ("evaluate", ("() => 1",)), ("frame", ()),
         ("click", ("#send",)), ("click", ("#send", True)), ("key", ("Escape",)),
         ("close", ()))
"""Every step that is made in a tab, with arguments for it."""


class Refusals(Tool):
    def refused(self, made, tab, error=browser.refusal()):
        for name, arguments in STEPS:
            with self.subTest(step=name, tab=tab.id):
                said = failure(getattr(made, name), tab, *arguments)
                self.assertEqual((said.code, said.message), (error.code, error.message))

    def test_what_is_no_identifier_of_the_browsers_is_refused_and_nothing_is_asked(self):
        made, tab = self.started()
        for held in ("t2", "--force", "chrome-tab:500", tab.id[:31], tab.id + "0",
                     tab.id + "\n", " " + tab.id, "G" * 32, "", 1, None):
            self.refused(made, Tab(held, "https://example.com/", "", True))
        self.assertEqual(self.calls(), [])
        made.key(Tab(tab.id, "", "", False), "Escape")
        self.assertEqual(self.where(), {tab.id}, "the identifier is all of a tab that is read")

    def test_a_caller_without_a_session_has_none_of_the_tabs_and_asks_nothing(self):
        made, tab = self.started()
        self.forget()
        self.refused(self.made(), tab, browser.replaced())
        self.refused(self.made(), Tab("t2", tab.url, "", True))
        self.assertEqual(self.calls(), [])

    def test_the_tab_group_decides_nothing(self):
        # The group shows the reader's tabs together in the person's window. Whose a tab
        # is, the tool decides by the session that made it.
        made, tab = self.started(self.CHAT, self.MAIL)
        for group in (9, None):
            self.change(lambda state: own_tabs(state)[0].update(group=group))
            made.key(tab, "Escape")
            self.assertEqual(made.tabs(), self.held)
            made.key(tab, "Enter")
        self.assertEqual(self.asked("press"), [["--tab", "t2", "press", key]
                                               for key in ("Escape", "Enter") * 2])
        self.assertNotIn("group", browser.refusal().message)

    def test_the_tools_own_refusal_is_the_same_reason(self):
        made, tab = self.started(answers=[
            {"when": ["press"], "error": "Refusing to act on `t2`: this session does not own "
                                         "it."}])
        error = failure(made.key, tab, "Escape")
        self.assertEqual((error.code, error.message), ("refused", browser.refusal().message))


class Held(Tool):
    """A caller holds a tab by the browser's identifier of it. The tool's name for the tab is
    its background process's own, and is asked before each step."""

    def test_the_name_of_a_tab_is_asked_before_each_step_in_it(self):
        made, tab = self.started()
        made.key(tab, "Escape")
        made.evaluate(tab, "() => 1")
        self.assertEqual(self.asked(), [EVERY, ["--tab", "t2", "press", "Escape"],
                                        EVERY, ["--tab", "t2", "eval", "--stdin"]])
        self.forget()
        # The several starts of one step are made under one name.
        made.click(tab, "#row", right=True)
        self.assertEqual([words[3:5] for words in self.asked()[1:]], [
            ["--stdin"], ["box", "#row"], ["move", "97"], ["down", "right"], ["up", "right"]])
        self.assertEqual(self.asked()[0], EVERY)
        self.assertEqual(self.where(), {tab.id})

    def test_a_step_runs_in_the_callers_tab_whatever_the_tool_calls_it_now(self):
        # A process that begins while the session has tabs names them anew, so the name
        # that a tab had can be another tab's afterward.
        for hard, order in ((True, "kept"), (False, "kept"), (True, "turned"),
                            (False, "turned")):
            with self.subTest(hard=hard, order=order):
                made, chat = self.started(self.CHAT, self.MAIL, "about:blank")
                before = {tab.id: self.name(tab) for tab in self.held}
                self.ends(hard=hard, order=order)
                self.assertEqual(made.tabs(), self.held, "the tabs are the caller's as before")
                after = {tab.id: self.name(tab) for tab in self.held}
                self.assertEqual(sorted(before.values()), ["t2", "t3", "t4"])
                self.assertEqual(sorted(after.values()), ["t1", "t2", "t3"])
                self.assertNotEqual(after[self.held[1].id], before[self.held[1].id])
                for tab in reversed(self.held):
                    for name, arguments in STEPS[:-1]:
                        self.forget()
                        getattr(made, name)(tab, *arguments)
                        self.assertEqual(self.where(), {tab.id}, name)
                        for words in self.asked()[1:]:
                            self.assertEqual(words[:2], ["--tab", after[tab.id]])
                made.close(self.held[1])
                self.assertEqual([tab["target"] for tab in own_tabs(self.state())],
                                 [chat.id, self.held[2].id])

    def test_where_the_tool_has_no_process_for_the_session_its_own_list_begins_one(self):
        # The list of every tab fails then, and begins none.
        for hard in (False, True):
            with self.subTest(hard=hard):
                made, chat = self.started(self.CHAT, self.MAIL)
                self.ends(hard=hard)
                made.key(chat, "Escape")
                self.assertEqual(self.asked(), [EVERY, OWN, EVERY,
                                                ["--tab", "t1", "press", "Escape"]])
                self.assertEqual(self.where(), {chat.id})
                self.assertEqual(self.addresses(), [self.CHAT, self.MAIL],
                                 "no tab is made where the session has tabs")
                self.ends(hard=hard)
                self.forget()
                self.assertEqual(made.tabs(), self.held)
                self.assertEqual(self.asked(), [EVERY, OWN, EVERY])

    def test_a_session_goes_on_after_the_browser_was_started_again(self):
        made, chat = self.started(self.CHAT, self.MAIL)
        for step in (lambda: failure(made.key, chat, "Escape"), made.tabs):
            self.loses(tabs=True)
            self.forget()
            said = step()
            self.assertEqual(self.asked()[:3], [EVERY, OWN, EVERY], "the own list is asked once")
            self.assertEqual(self.where(), set())
            if isinstance(said, BrowserError):
                self.assertEqual(said.code, "replaced")
                said = made.tabs()
            # The tool keeps a blank tab for the session, and closes it with the next one.
            self.assertEqual([tab.url for tab in said], ["about:blank"])
            chat = made.open(self.CHAT)
            made.key(chat, "Escape")
            self.assertEqual(self.where(), {chat.id})
            self.assertEqual(made.tabs(), [chat])
            self.assertEqual(self.addresses(), [self.CHAT])
        # A tab that is opened first needs no list.
        self.loses(tabs=True)
        self.forget()
        chat = made.open(self.CHAT)
        self.assertEqual(self.asked(), [["tab", "new", self.CHAT]])
        self.assertEqual(made.tabs(), [chat])

    def test_a_step_runs_in_the_callers_tab_after_the_tools_connection_was_replaced(self):
        made, chat = self.started(self.CHAT, self.MAIL)
        for tab in reversed(self.held):
            self.loses()
            self.forget()
            made.key(tab, "Escape")
            self.assertEqual(self.asked()[:3], [EVERY, OWN, EVERY])
            self.assertEqual(self.where(), {tab.id})
        self.loses()
        self.assertEqual(made.tabs(), self.held)

    def test_a_list_that_fails_is_told_once_and_without_the_tools_advice(self):
        made, tab = self.started()
        self.ends()
        words = self.tool(*EVERY)[1]["error"]
        self.assertIn("--cdp", words)
        self.forget()
        self.table({"when": ["tab", "list", "--all"], "error": words})
        error = failure(made.key, tab, "Escape")
        self.assertEqual((error.code, error.message), (
            "failed", "The browser tool could not list the tabs: it has no background "
                      "process for the reader's session."))
        self.assertEqual((error.code, error.message), browser.fault("list the tabs", words))
        for word in ("--cdp", "daemon", "profile", "record"):
            self.assertNotIn(word, self.shown(error))
        self.assertEqual(self.asked(), [EVERY, OWN, EVERY], "the own list is asked once")
        # A failure of the session's own list is the step's.
        self.forget()
        self.table({"when": ["tab", "list", "--all"], "error": words},
                   {"when": ["tab", "list", "--full"], "error": "It broke."})
        self.assertIn("It broke.", failure(made.key, tab, "Escape").message)
        self.assertEqual(self.asked(), [EVERY, OWN])
        # No other failure of the list is answered with the session's own list.
        self.forget()
        self.table({"when": ["tab", "list", "--all"], "error": "It broke."})
        self.assertIn("It broke.", failure(made.tabs).message)
        self.assertEqual(self.asked(), [EVERY])

    def test_a_tab_the_person_closed_is_told_as_closed_and_let_go(self):
        for name, arguments in STEPS:
            with self.subTest(step=name):
                made, chat = self.started(self.CHAT, self.MAIL)
                mail = self.held[1]
                self.closes(mail.id)
                error = failure(getattr(made, name), mail, *arguments)
                self.assertEqual((error.code, error.message),
                                 ("closed", browser.closed().message))
                self.assertEqual(self.asked(), [EVERY, OWN, ["tab", "close", "t3"]])
                self.assertEqual(self.where(), set())
                self.assertEqual(made.frames["asked"], 0)
                # The tool has let go of it too, so the session's end does not wait for it.
                self.assertEqual([row["targetId"] for row in self.tool(*OWN)[1]["data"]["tabs"]],
                                 [chat.id])
                self.assertEqual(made.tabs(), [chat])
                self.forget()
                made.key(chat, "Escape")
                self.assertEqual(self.where(), {chat.id})

    def test_a_tab_is_told_as_closed_whatever_the_tool_makes_of_letting_go_of_it(self):
        for said in ({"error": "It broke."}, {"sleep": 30}, {"raw": ""}):
            with self.subTest(said=said):
                made, chat = self.started(self.CHAT, self.MAIL)
                self.closes(self.held[1].id)
                self.table(dict(said, when=["tab", "close"]))
                made.deadline = time.monotonic() + (1.5 if "sleep" in said else 60)
                error = failure(made.key, self.held[1], "Escape")
                self.assertEqual((error.code, error.message),
                                 ("closed", browser.closed().message))
                self.assertEqual(self.asked("tab", "close"), [["tab", "close", "t3"]],
                                 "it is asked once")

    def test_what_the_sessions_own_list_says_of_a_missing_tab_is_read_with_care(self):
        made, chat = self.started(self.CHAT, self.MAIL)
        mail = self.held[1]
        self.closes(mail.id)
        for tabs, code in (("none", "replaced"), (None, "replaced"), ({"t3": mail.id}, "replaced"),
                           ([{"tabId": "--force", "targetId": mail.id}], "replaced"),
                           ([{"tabId": 3, "targetId": mail.id}], "replaced"),
                           ([{"tabId": "t3", "targetId": chat.id}, {"tabId": "t3"}], "replaced"),
                           ([7, "t3", None, {"tabId": "t3", "targetId": mail.id}], "closed")):
            with self.subTest(tabs=tabs):
                self.forget()
                self.table({"when": ["tab", "list", "--full"], "data": {"tabs": tabs}})
                self.assertEqual(failure(made.key, mail, "Escape").code, code)
                self.assertEqual(self.asked("tab", "close"),
                                 [["tab", "close", "t3"]] if code == "closed" else [])

    def test_with_the_last_tab_that_the_person_closed_the_session_is_let_go(self):
        made, tab = self.started()
        self.closes(tab.id)
        self.assertEqual(failure(made.key, tab, "Escape").code, "closed")
        self.assertEqual(self.asked(), [EVERY, OWN, ["tab", "close", "t2"]])
        self.forget()
        self.assertEqual(made.tabs(), [])
        self.assertEqual(failure(made.key, tab, "Escape").code, "replaced")
        self.assertEqual(self.calls(), [], "a session without a tab is asked nothing")
        made.open(self.CHAT)
        self.assertEqual(self.asked()[:2], [["close"], ["tab", "new", self.CHAT]])

    def test_a_tab_that_no_list_has_by_its_identifier_is_no_longer_the_callers(self):
        made, chat = self.started(self.CHAT, self.MAIL)
        mail = self.held[1]
        now = self.unloads(mail.id)         # the browser gives an unloaded tab another
        for name, arguments in STEPS:
            with self.subTest(step=name):
                self.forget()
                error = failure(getattr(made, name), mail, *arguments)
                self.assertEqual((error.code, error.message),
                                 ("replaced", browser.replaced().message))
                self.assertEqual(self.asked(), [EVERY, OWN], "no step is made, and no tab closed")
        self.assertEqual(made.frames["asked"], 0)
        # The caller lists anew and finds its page by the address.
        (found,) = [tab for tab in made.tabs() if tab.url == self.MAIL]
        self.assertEqual((found.id, found.loaded), (now, False))
        # So it is with a tab that was closed through the tool, and with one that is not
        # the session's.
        self.tool("tab", "close", self.name(found))
        for tab in (found, Tab("A" * 32, self.CHAT, "Chat", True)):
            self.forget()
            self.assertEqual(failure(made.key, tab, "Escape").code, "replaced")
            self.assertEqual(self.asked(), [EVERY, OWN])
        made.key(chat, "Escape")

    def test_a_session_that_was_ended_meanwhile_has_none_of_the_callers_tabs(self):
        made, chat = self.started(self.CHAT, self.MAIL)
        self.tool("close")              # as another caller for the job ends the session
        self.forget()
        for tab in (chat, self.held[1], chat):
            error = failure(made.key, tab, "Escape")
            self.assertEqual((error.code, error.message),
                             ("replaced", browser.replaced().message))
        self.assertIn("has ended", browser.replaced().message)
        self.assertEqual(self.asked(), [EVERY, OWN], "one of them is looked for")
        self.assertFalse(self.state()["running"], "nothing is begun for it")
        self.forget()
        self.assertEqual(made.tabs(), [])
        self.assertEqual(self.calls(), [])

    SIZED = STEPS[2:5]
    """A frame and the two clicks, which need a tab whose view has a size."""

    def without_a_size(self, made, tab):
        """`tab` is refused for each step that needs a size, and the tool is asked for none."""
        for name, arguments in self.SIZED:
            with self.subTest(refused=name, arguments=arguments):
                self.forget()
                error = failure(getattr(made, name), tab, *arguments)
                self.assertEqual((error.code, error.message),
                                 ("unloaded", browser.unloaded().message))
                self.assertEqual(self.asked(), [EVERY])

    def test_no_frame_and_no_click_is_asked_of_a_tab_that_the_browser_has_unloaded(self):
        made, chat = self.started(self.CHAT, self.MAIL)
        self.unloads(self.held[1].id)
        (asleep,) = [tab for tab in made.tabs() if not tab.loaded]
        self.without_a_size(made, asleep)
        self.assertEqual(made.frames["asked"], 0)
        self.assertEqual(os.listdir(made.directory), [])
        self.assertGreater(made.frame(chat), 0)
        made.click(chat, "#send")

    def test_a_tab_that_was_unloaded_is_woken_by_a_step_and_has_no_size_all_the_same(self):
        made, chat = self.started(self.CHAT, self.MAIL)
        now = self.held[1].id
        for name, arguments in STEPS[:2] + STEPS[5:6]:
            with self.subTest(step=name):
                # Nothing but this step shows the caller that the tab was unloaded.
                now = self.unloads(now)
                tab = Tab(now, self.MAIL, "Mail", True)
                self.forget()
                getattr(made, name)(tab, *arguments)
                self.assertEqual(self.where(), {now})
                self.assertTrue(made.tabs()[1].loaded)
                self.without_a_size(made, tab)
        # The caller closes it and opens the address in a new tab, which is like any other.
        made.close(tab)
        anew = made.open(self.MAIL)
        self.assertGreater(made.frame(anew), 0)
        self.assertEqual(made.frames["asked"], 1)
        made.click(anew, "#send")
        made.click(anew, "#send", True)

    def test_a_script_travels_on_standard_input_and_its_value_comes_back(self):
        value = {"rows": [{"id": "1798119990123", "text": "caf\u00e9"}], "n": 2, "none": None}
        made, tab = self.started(answers=[page(value)])
        self.assertEqual(made.evaluate(tab, "(a) => rows(a)", {"chat": "19:abc"}), value)
        (call,) = self.calls()[-1:]
        self.assertEqual(call["argv"], ["--json", "--tab", "t2", "eval", "--stdin"])
        self.assertEqual(call["stdin"], browser.source("(a) => rows(a)", {"chat": "19:abc"}))
        self.assertNotIn("19:abc", " ".join(call["argv"]))
        self.assertNotIn("19:abc", call["stdin"])

    def test_a_value_of_any_size_and_a_value_that_is_none(self):
        made, tab = self.started(answers=[page("m" * 2_000_000, first=1), page(None)])
        self.assertEqual(made.evaluate(tab, "() => big()"), "m" * 2_000_000)
        self.assertIsNone(made.evaluate(tab, "() => {}"))
        self.table({"when": ["eval"], "data": {"result": json.dumps({"ok": True})}})
        self.assertIsNone(made.evaluate(tab, "() => undefined"))

    def test_a_lone_surrogate_in_what_the_page_returns_is_replaced(self):
        made, tab = self.started(answers=[page({"text": "cut \ud83d", "\udc00key": ["\ud83d"]})])
        value = made.evaluate(tab, "() => rows()")
        self.assertEqual(value, {"text": "cut \ufffd", "\ufffdkey": ["\ufffd"]})
        json.dumps(value, ensure_ascii=False).encode("utf-8")

    def test_a_value_comes_back_whole_with_a_character_that_ends_a_line_elsewhere(self):
        # JSON lets these three characters stand in a text as they are, and a message that
        # was pasted from an office program often holds the first.
        made, tab = self.started()
        for character in ("\u2028", "\u2029", "\u0085"):
            with self.subTest(character=f"U+{ord(character):04X}"):
                value = {"text": f"a line{character}and what follows it", "rows": [character]}
                answer = plain(value)
                self.assertIn(character.encode("utf-8"), bytes.fromhex(answer["raw"]),
                              "the stand-in prints the character itself")
                self.table(answer)
                try:
                    found = made.evaluate(tab, "() => rows()")
                except BrowserError as error:
                    self.fail(f"the tool's answer was not read ({error.code})")
                self.assertEqual(found, value)

    def test_an_exception_in_the_script_is_named_by_its_kind_and_never_by_the_pages_words(self):
        made, tab = self.started(answers=[
            page(kind="TypeError", first=1), page(kind="Quarterly figures", first=1),
            {"when": ["eval"], "first": 1,
             "error": "Evaluation error: SyntaxError: the page's own words"},
            {"when": ["eval"], "error": "Evaluation error: the page's own words"}])
        wanted = (browser.script_error("TypeError"), browser.script_error(),
                  browser.script_error("SyntaxError"), browser.script_error())
        for want in wanted:
            error = failure(made.evaluate, tab, "() => rows()")
            self.assertEqual((error.code, error.message), ("script", want.message))
            self.assertNotIn("own words", self.shown(error))
            self.assertNotIn("Quarterly", self.shown(error))

    def test_a_script_the_tool_could_not_run_is_told_without_a_word_of_the_tool(self):
        made, tab = self.started(answers=[
            {"when": ["eval"], "error": "Unexpected end of input: the page's own words"}])
        error = failure(made.evaluate, tab, "() => rows()")
        self.assertEqual((error.code, error.message),
                         browser.fault("run a script", "It broke."))
        self.assertEqual(error.code, "failed")
        self.assertIn("run a script", error.message)
        for word in ("own words", "Unexpected"):
            self.assertNotIn(word, self.shown(error))

    def test_an_answer_that_is_not_the_scripts_is_a_failure(self):
        for result in ("not json", json.dumps(["ok"]), json.dumps({"ok": "yes"}), 7, None,
                       json.dumps({"value": 1})):
            with self.subTest(result=result):
                made, tab = self.started(answers=[{"when": ["eval"], "data": {"result": result}}])
                error = failure(made.evaluate, tab, "() => 1")
                self.assertEqual(error.code, "failed")
                self.assertIn("run a script", error.message)

    def test_a_script_has_its_own_time(self):
        made, tab = self.started(answers=[page(1)])
        with mock.patch.object(browser.subprocess, "run", wraps=subprocess.run) as ran:
            made.evaluate(tab, "() => 1")
            made.evaluate(tab, "() => 1", seconds=2.5)
        limits = [call.kwargs["timeout"] for call in ran.call_args_list
                  if "eval" in call.args[0]]
        self.assertEqual(limits, [10.0, 2.5])


class Frames(Tool):
    def test_a_frame_is_a_picture_that_is_thrown_away(self):
        made, tab = self.started()
        took = made.frame(tab)
        (asked,) = self.asked("screenshot")
        self.assertEqual(asked[:3], ["--tab", "t2", "screenshot"])
        picture = Path(asked[3])
        self.assertEqual(len(asked), 4)
        self.assertEqual(picture.suffix, ".jpg")
        self.assertEqual(picture.parent.parent, made.directory,
                         "what a page shows is not written where others may read")
        self.assertFalse(picture.exists())
        self.assertFalse(picture.parent.exists())
        self.assertIsInstance(took, float)
        self.assertGreater(took, 0)

    def test_a_page_is_given_something_to_draw_before_its_frame_is_asked_for(self):
        self.browser(still=True)
        made, tab = self.started(self.CHAT)
        for _ in range(2):
            made.frame(tab)
        self.assertEqual(self.asked(), [
            EVERY, ["--tab", "t2", "eval", "--stdin"], ["--tab", "t2", "screenshot", mock.ANY]] * 2)
        given = {call["stdin"] for call in self.calls() if "eval" in call["argv"]}
        self.assertEqual(given, {browser.source(browser.CHANGE)})
        self.assertEqual(self.where(), {tab.id})
        self.assertEqual(made.frames["asked"], 2)

    def test_what_comes_of_that_script_decides_nothing(self):
        # A page that draws by itself needs no help, and what keeps the tool from the page
        # is told by the picture.
        for answer in ({"when": ["eval"], "error": "It broke."}, page(kind="TypeError"),
                       {"when": ["eval"], "data": {"result": "no answer of the script's"}},
                       {"when": ["eval"], "raw": b"no JSON\n".hex(), "exit": 3}):
            with self.subTest(answer=answer):
                made, tab = self.started(answers=[answer])
                self.assertLess(made.frame(tab), 20)
                self.assertEqual(len(self.asked("eval")), 1)
                self.assertEqual(len(self.asked("screenshot")), 1)
                self.assertEqual(made.frames["asked"], 1)

    def test_the_time_of_a_frame_is_the_time_of_the_picture_alone(self):
        made, tab = self.started(answers=[{"when": ["tab", "list"], "sleep": 0.7},
                                          {"when": ["eval"], "sleep": 0.7}])
        began = time.monotonic()
        took = made.frame(tab)
        self.assertLess(took, time.monotonic() - began - 1.4)
        self.assertEqual(made.frames["worst"], round(took, 3))

    def test_a_frame_is_waited_for_until_the_tool_itself_gives_it_up(self):
        # The tool gives a frame up after 25 seconds and some hundredths, whatever it is
        # told, and its session answers nothing else until then.
        self.assertEqual(browser.FRAME, 25.0)
        for name in (Browser, ChromeUse):
            self.assertEqual(inspect.signature(name.frame).parameters["seconds"].default, 25.0)
        made, tab = self.started()
        for given, limit in (({}, 30.0), ({"seconds": 1.0}, 30.0), ({"seconds": 40.0}, 45.0)):
            with self.subTest(given=given), \
                    mock.patch.object(browser.subprocess, "run", wraps=subprocess.run) as ran:
                made.frame(tab, **given)
                (start,) = [call for call in ran.call_args_list if "screenshot" in call.args[0]]
                self.assertEqual(start.kwargs["timeout"], limit)

    def test_the_deadline_of_the_pass_ends_the_wait_for_a_frame_all_the_same(self):
        made, tab = self.started(answers=[{"when": ["screenshot"], "sleep": 30}])
        made.deadline = time.monotonic() + 1.5
        began = time.monotonic()
        error = failure(made.frame, tab)
        self.assertLess(time.monotonic() - began, 20)
        self.assertEqual((error.code, error.message),
                         ("deadline", browser.out_of_time("draw a frame").message))
        self.assertEqual(made.frames["asked"], 1)

    def test_a_frame_that_the_tool_gives_up_is_a_matter_of_time_and_counted(self):
        self.browser(still=True)
        made, tab = self.started(self.CHAT, answers=[{"when": ["eval"], "error": "It broke."}])
        error = failure(made.frame, tab)
        self.assertEqual((error.code, error.message), (
            "deadline", "The browser did not draw a frame in the time its tool gives it."))
        self.assertEqual(made.frames["asked"], 1)
        self.assertGreater(made.frames["worst"], 0)
        self.assertEqual(list(made.directory.iterdir()), [], "its file is thrown away too")

    def test_every_frame_is_counted_with_the_time_it_took(self):
        made, tab = self.started(answers=[{"when": ["screenshot"], "first": 1},
                                          {"when": ["screenshot"], "sleep": 0.4}])
        times = [made.frame(tab), made.frame(tab), made.frame(tab)]
        self.assertGreaterEqual(times[1], 0.4)
        self.assertEqual(made.frames, {
            "asked": 3, "late": sum(took > browser.LATE for took in times),
            "worst": round(max(times), 3), "redraws": 0, "redraw": "off:system"})
        self.assertGreaterEqual(made.frames["late"], 2)

    def test_a_frame_that_the_tool_never_gives_up_is_given_up_here_and_counted(self):
        made, tab = self.started(answers=[{"when": ["screenshot"], "sleep": 30}])
        with mock.patch.object(browser, "FRAME", 0.5), \
                mock.patch.object(browser, "BEYOND", 0.5):
            began = time.monotonic()
            error = failure(made.frame, tab, seconds=0.0)
            self.assertLess(time.monotonic() - began, 20)
        self.assertEqual((error.code, error.message),
                         ("deadline", "The tab drew no frame within 1 seconds."))
        self.assertEqual((made.frames["asked"], made.frames["late"]), (1, 1))
        self.assertGreaterEqual(made.frames["worst"], 1.0)
        self.assertEqual(list(made.directory.iterdir()), [], "its file is thrown away too")

    def test_a_frame_that_is_refused_or_fails_is_no_frame(self):
        made, tab = self.started(answers=[{"when": ["screenshot"], "error": "It broke."}])
        self.assertEqual(failure(made.frame, tab).code, "failed")
        self.assertEqual(failure(made.frame, Tab("t9", "", "", True)).code, "refused")
        self.assertEqual(self.asked("screenshot"), [["--tab", "t2", "screenshot", mock.ANY]])
        made.deadline = time.monotonic() - 1
        self.assertEqual(failure(made.frame, tab).code, "deadline")
        self.assertEqual(made.frames["asked"], 0)
        self.assertEqual(list(made.directory.iterdir()), [])

    def test_a_frame_whose_directory_cannot_be_made_is_a_failure_that_says_why(self):
        # The directory is made before the tool is started for the tab's name.
        made, tab = self.started()
        shutil.rmtree(made.directory.parent)
        made.directory.parent.write_text("", encoding="utf-8")
        reason = self.refused_by_the_system(made.directory)
        error = self.failed(made.frame, tab)
        self.assertEqual((error.code, error.message), (
            "failed", f"The reader's directory {made.directory} could not be made: {reason}."))
        self.shown(error)
        self.assertEqual(self.calls(), [])
        self.assertEqual(made.frames["asked"], 0)

    def test_a_frame_whose_picture_has_no_place_is_a_failure_that_says_why(self):
        made, tab = self.started()
        full = OSError(28, "No space left on device")
        with mock.patch.object(browser.tempfile, "mkdtemp", side_effect=full) as asked:
            error = self.failed(made.frame, tab)
        self.assertEqual(asked.call_args.kwargs.get("dir"), made.directory)
        self.assertEqual((error.code, error.message), (
            "failed", f"A directory for a frame's picture in {made.directory} could not be "
                      "made: No space left on device."))
        self.shown(error)
        self.assertEqual(self.asked("screenshot"), [])
        self.assertEqual(made.frames["asked"], 0)

    def test_a_picture_that_an_earlier_frame_left_is_removed_before_the_next_frame(self):
        made, tab = self.started()
        left = [made.directory / "frame-k3x0q7wd", made.directory / "frame-"]
        kept = [made.directory / "frames", made.directory / "another-frame-k3x0q7wd"]
        for folder in left + kept:
            folder.mkdir()
            (folder / "frame.jpg").write_bytes(b"what the page showed")
        (made.directory / "frame.jpg").write_bytes(b"not a directory of a frame")
        made.frame(tab)
        self.assertEqual(sorted(path.name for path in made.directory.iterdir()),
                         ["another-frame-k3x0q7wd", "frame.jpg", "frames"])
        for folder in kept:
            self.assertEqual((folder / "frame.jpg").read_bytes(), b"what the page showed")

    def test_what_cannot_be_removed_then_either_is_left_and_is_no_error(self):
        made, tab = self.started()
        # A file is not removed as a directory is: the system refuses.
        (made.directory / "frame-in-the-way").write_bytes(b"not a directory")
        try:
            made.frame(tab)
        except OSError as error:
            self.fail(f"the caller got {error!r}")
        self.assertEqual([path.name for path in made.directory.iterdir()], ["frame-in-the-way"])
        self.assertEqual(made.frames["asked"], 1)

    def test_a_directory_that_cannot_be_listed_keeps_no_frame_from_being_drawn(self):
        made, tab = self.started()
        real = os.listdir

        def listdir(path="."):
            if Path(path) == made.directory:
                raise PermissionError(13, "Permission denied")
            return real(path)

        with mock.patch.object(browser.os, "listdir", side_effect=listdir) as listed:
            try:
                made.frame(tab)
            except OSError as error:
                self.fail(f"the caller got {error!r}")
        self.assertIn(made.directory, [Path(*call.args) for call in listed.call_args_list])
        self.assertEqual(made.frames["asked"], 1)
        self.assertEqual(len(self.asked("screenshot")), 1)

    def test_a_still_window_is_drawn_again_while_a_frame_a_click_or_a_key_is_waited_for(self):
        drawn = Drawn(lambda: len(self.calls()))
        made, tab = self.started(answers=[{"when": ["get", "box"],
                                           "data": {"centerX": 40, "centerY": 60}}],
                                 redraw=drawn)
        self.assertEqual(made.frames["redraw"], "x11")
        self.assertEqual(drawn.spans, [], "a list or a load waits for no frame")
        steps = ((made.frame, (tab,), ["screenshot"]), (made.click, (tab, "#send"), ["click"]),
                 (made.key, (tab, "Escape"), ["press"]),
                 (made.click, (tab, "[data-row]", True), ["mouse", "move"]))
        for place, (step, arguments, opening) in enumerate(steps):
            with self.subTest(step=opening):
                step(*arguments)
                self.assertEqual(len(drawn.spans), place + 1)
                began, ended = drawn.spans[-1]
                commands = [call["argv"] for call in self.calls()]
                inside = [words[3:3 + len(opening)] for words in commands[began:ended]]
                self.assertIn(opening, inside)
                for words in commands[:began]:
                    self.assertNotEqual(words[3:3 + len(opening)], opening)
                self.assertEqual(made.frames["redraws"], 2 * (place + 1))
        drawn.word = "off:window"
        made.frame(tab)
        self.assertEqual(made.frames["redraw"], "off:window")


class Input(Tool):
    def setUp(self):
        super().setUp()
        real = subprocess.run

        def run(argv, **options):
            """The release has five seconds to come, and a busy Windows needed six to begin the
            Python that stands in for the tool. What time it is given is a matter of its own."""
            if argv[-3:] == self.UP[-3:]:
                options["timeout"] = 30
            return real(argv, **options)

        self.enterContext(mock.patch.object(browser.subprocess, "run", side_effect=run))

    def test_a_click_is_the_tools_click_on_the_selector(self):
        made, tab = self.started()
        selector = '[role=treeitem][data-value$="|19:abc@thread.v2"] > span'
        made.click(tab, selector)
        self.assertEqual(self.asked("click"), [["--tab", "t2", "click", selector]])
        self.assertEqual(self.asked("mouse"), [])

    def test_a_right_click_is_a_press_and_a_release_at_the_elements_center(self):
        made, tab = self.started(answers=[
            {"when": ["get", "box"], "first": 1,
             "data": {"x": 100, "y": 200, "width": 81, "height": 30, "centerX": 141,
                      "centerY": 215}},
            {"when": ["get", "box"], "data": {"x": 10.5, "y": 20, "width": 100, "height": 31}}])
        made.click(tab, "[data-row]", right=True)
        self.assertEqual(self.asked()[-4:], [
            ["--tab", "t2", "get", "box", "[data-row]"],
            ["--tab", "t2", "mouse", "move", "141", "215"],
            ["--tab", "t2", "mouse", "down", "right"], ["--tab", "t2", "mouse", "up", "right"]])
        self.assertEqual(self.asked("click"), [])
        self.forget()
        # A tool that names no center gives the box, whose center it is.
        made.click(tab, "[data-row]", right=True)
        self.assertEqual(self.asked("mouse", "move"), [["--tab", "t2", "mouse", "move", "61",
                                                        "36"]])

    NOTHING = ("Element not found: #nothing\nHint: the selector matched nothing in the page DOM. "
               "Check the exact label/text first, and for text matching prefer `find "
               "\"<label>\"` over CSS/XPath.")

    def test_a_selector_that_matches_nothing_is_told_without_the_selector_or_advice(self):
        # The tool's words for it repeat the selector and go on with advice for a program
        # that looks for an element by its label.
        made, tab = self.started(answers=[
            {"when": ["click"], "code": "element_not_found", "error": self.NOTHING},
            {"when": ["get", "box"], "code": "element_not_found", "error": self.NOTHING}])
        for right in (False, True):
            with self.subTest(right=right):
                error = failure(made.click, tab, "#nothing", right)
                self.assertEqual((error.code, error.message), (
                    "failed", "The browser tool refused to click (element_not_found)."))
                for word in ("#nothing", "Hint", "label"):
                    self.assertNotIn(word, self.shown(error))
        self.assertEqual(self.asked("mouse"), [])

    def test_a_right_click_on_a_selector_that_several_elements_match_clicks_nothing(self):
        # The tool's own click refuses such a selector. Its question for an element's box
        # answers with the first of the elements, so they are counted before it is asked.
        made, tab = self.started(answers=[page(2, first=1), page(7), self.BOX])
        for count in (2, 7):
            with self.subTest(count=count):
                error = failure(made.click, tab, ".twin", right=True)
                self.assertEqual((error.code, error.message),
                                 browser.fault("click", "", "selector_ambiguous"))
                self.assertEqual(error.code, "failed")
                self.assertIn("selector_ambiguous", error.message)
        self.assertEqual(self.asked("get"), [])
        self.assertEqual(self.asked("mouse"), [])
        # The selector travels as the script's argument and never as a part of a script.
        counted = [call for call in self.calls() if "eval" in call["argv"]]
        self.assertEqual(len(counted), 2)
        for call in counted:
            self.assertEqual(call["argv"], ["--json", "--tab", "t2", "eval", "--stdin"])
            self.assertEqual(call["stdin"], browser.source(browser.MATCHES, ".twin"))

    def test_a_right_click_goes_on_where_one_element_matches_or_the_count_says_nothing(self):
        # No element, and a selector that the page cannot read (-1): the tool says so when
        # it is asked for the box.
        for count in (1, 0, -1, None, "2", [2, 2], 2.5):
            with self.subTest(count=count):
                made, tab = self.started(answers=[page(count), self.BOX])
                made.click(tab, ".twin", right=True)
                self.assertEqual(self.asked()[-4:], [
                    ["--tab", "t2", "get", "box", ".twin"],
                    ["--tab", "t2", "mouse", "move", "40", "60"], self.DOWN, self.UP])

    def test_a_right_click_whose_elements_cannot_be_counted_clicks_nothing(self):
        for answer, code in (({"when": ["eval"], "error": "It broke."}, "failed"),
                             (page(kind="TypeError"), "script")):
            with self.subTest(code=code):
                made, tab = self.started(answers=[answer, self.BOX])
                self.assertEqual(failure(made.click, tab, ".twin", right=True).code, code)
                self.assertEqual(self.asked("get"), [])
                self.assertEqual(self.asked("mouse"), [])

    def test_a_right_click_without_a_place_on_the_page_presses_nothing(self):
        for box in ({}, {"centerX": -4, "centerY": 20}, {"centerX": 40, "centerY": "60"},
                    {"centerX": True, "centerY": 60}, {"x": 5, "y": 5, "width": None},
                    {"centerX": float("inf"), "centerY": 1}, {"centerX": 40, "centerY": -0.5}):
            with self.subTest(box=box):
                made, tab = self.started(answers=[{"when": ["get", "box"], "data": box}])
                error = failure(made.click, tab, "[data-row]", right=True)
                self.assertEqual(error.code, "failed")
                self.assertEqual(self.asked("mouse"), [])

    BOX = {"when": ["get", "box"], "data": {"centerX": 40, "centerY": 60}}
    DOWN = ["--tab", "t2", "mouse", "down", "right"]
    UP = ["--tab", "t2", "mouse", "up", "right"]

    def right_click(self, made, tab, then=lambda command: None):
        """A right click, with `then(command)` called whenever a start of the tool has
        returned, `command` being its words after the tab's name. Returns the error of the
        click, or None, and the time limit that each start of a pointer command was given."""
        real, limits = subprocess.run, {}

        def run(argv, **options):
            command = tuple(argv[argv.index("--tab") + 2:]) if "--tab" in argv else ()
            if command[:1] == ("mouse",):
                limits[command[1]] = options["timeout"]
            done = real(argv, **options)
            then(command)
            return done

        with mock.patch.object(browser.subprocess, "run", side_effect=run):
            try:
                made.click(tab, "[data-row]", right=True)
            except BrowserError as error:
                return error, limits
        return None, limits

    def test_a_right_click_that_fails_before_the_press_goes_no_further(self):
        made, tab = self.started(answers=[self.BOX,
                                          {"when": ["mouse", "move"], "error": "It broke."}])
        self.assertEqual(failure(made.click, tab, "[data-row]", right=True).code, "failed")
        self.assertEqual(self.asked("mouse", "down"), [])
        self.assertEqual(self.asked("mouse", "up"), [])

    def test_the_right_button_is_released_when_the_press_failed_or_was_refused(self):
        for said, code in (("It broke.", "failed"),
                           ("Refusing to act on `t2`: this session does not own it.", "refused")):
            with self.subTest(code=code):
                made, tab = self.started(answers=[
                    self.BOX, {"when": ["mouse", "down"], "error": said}])
                error = failure(made.click, tab, "[data-row]", right=True)
                self.assertEqual(error.code, code)
                self.assertEqual(self.asked()[-2:], [self.DOWN, self.UP])
                self.forget()

    def test_an_error_of_the_release_does_not_replace_the_error_that_came_first(self):
        made, tab = self.started(answers=[
            self.BOX, {"when": ["mouse", "down"], "error": "The press broke."},
            {"when": ["mouse", "up"], "error": "The release broke."}])
        error = failure(made.click, tab, "[data-row]", right=True)
        self.assertEqual(error.code, "failed")
        self.assertIn("The press broke.", error.message)
        self.assertNotIn("release broke", self.shown(error))
        self.assertEqual(self.asked()[-2:], [self.DOWN, self.UP])

    def test_when_the_release_alone_fails_its_error_is_the_clicks(self):
        made, tab = self.started(answers=[
            self.BOX, {"when": ["mouse", "up"], "error": "The release broke."}])
        error = failure(made.click, tab, "[data-row]", right=True)
        self.assertEqual(error.code, "failed")
        self.assertIn("The release broke.", self.shown(error))

    def test_the_right_button_is_released_whatever_ended_the_press(self):
        made, tab = self.started(answers=[self.BOX])
        real = subprocess.run

        def run(argv, **options):
            if argv[-2:] == ["down", "right"]:
                raise KeyboardInterrupt
            return real(argv, **options)

        with mock.patch.object(browser.subprocess, "run", side_effect=run):
            with self.assertRaises(KeyboardInterrupt):
                made.click(tab, "[data-row]", right=True)
        self.assertEqual(self.asked("mouse", "down"), [])
        self.assertEqual(self.asked("mouse", "up"), [self.UP])

    def test_the_release_has_five_seconds_of_its_own(self):
        made, tab = self.started(answers=[self.BOX])
        error, limits = self.right_click(made, tab)
        self.assertIsNone(error)
        self.assertEqual(limits, {"move": 30, "down": 30, "up": 5})

        def then(command):
            if command[:2] == ("mouse", "down"):
                made.deadline = time.monotonic() + 3.0      # less is left than the release has

        error, limits = self.right_click(made, tab, then)
        self.assertIsNone(error)
        self.assertEqual(limits["up"], 5, "the deadline of the pass does not shorten it")

    def test_the_release_is_asked_when_the_deadline_cut_the_press(self):
        made, tab = self.started(answers=[self.BOX, {"when": ["mouse", "down"], "sleep": 30}])
        ends = []

        def then(command):
            if command[:2] == ("mouse", "move"):
                made.deadline = time.monotonic() + 1.0      # the press runs into it
                ends.append(made.deadline)

        began = time.monotonic()
        error, limits = self.right_click(made, tab, then)
        self.assertLess(time.monotonic() - began, 20)
        self.assertEqual((error.code, error.message),
                         ("deadline", browser.out_of_time("click").message))
        self.assertLessEqual(limits.get("down", 0), 1.0)
        self.assertEqual(limits.get("up"), 5)
        self.assertEqual(self.asked("mouse", "up"), [self.UP])
        # It is the one step that the deadline does not end, and the deadline stands after it.
        self.assertEqual([made.deadline], ends)
        self.forget()
        self.assertEqual(failure(made.key, tab, "Escape").code, "deadline")
        self.assertEqual(self.calls(), [])

    def test_the_release_is_asked_when_the_deadline_had_passed_before_the_press(self):
        made, tab = self.started(answers=[self.BOX])

        def then(command):
            if command[:2] == ("mouse", "move"):
                made.deadline = time.monotonic() - 1

        error, limits = self.right_click(made, tab, then)
        self.assertEqual((error.code, error.message),
                         ("deadline", browser.out_of_time("click").message))
        self.assertEqual(limits, {"move": 30, "up": 5})
        self.assertEqual(self.asked("mouse", "down"), [])
        self.assertEqual(self.asked("mouse", "up"), [self.UP])

    def test_a_selector_that_the_tool_would_read_as_an_option_is_not_passed(self):
        made, tab = self.started()
        for selector in ("--force", "-x", "", " --force", "   ", 7, None):
            for right in (False, True):
                with self.subTest(selector=selector, right=right):
                    self.assertEqual(failure(made.click, tab, selector, right).code, "failed")
        self.assertEqual(self.calls(), [])

    def test_a_key_is_pressed_by_its_name(self):
        made, tab = self.started()
        for key in ("Escape", "Enter", "Control+a", "ArrowDown", "F5"):
            made.key(tab, key)
        self.assertEqual(self.asked("press"), [["--tab", "t2", "press", key] for key in
                                               ("Escape", "Enter", "Control+a", "ArrowDown",
                                                "F5")])
        self.forget()
        for key in ("--force", "-", "", "Escape --force", "a b", "+", "Control+", 7, None):
            with self.subTest(key=key):
                self.assertEqual(failure(made.key, tab, key).code, "failed")
        self.assertEqual(self.calls(), [])


class Time(Tool):
    def test_at_the_deadline_every_step_ends_before_it_starts_anything(self):
        made, tab = self.started()
        made.deadline = time.monotonic()
        for action, arguments, doing in (
                (made.tabs, (), "list the tabs"), (made.open, ("about:blank",), "open a tab"),
                (made.close, (tab,), "close a tab"),
                (made.load, (tab, "about:blank"), "load a page"),
                (made.evaluate, (tab, "() => 1"), "run a script"),
                (made.frame, (tab,), "draw a frame"), (made.click, (tab, "#send"), "click"),
                (made.click, (tab, "#send", True), "click"),
                (made.key, (tab, "Escape"), "press a key"), (made.end, (), "end its session")):
            with self.subTest(action=action.__name__):
                error = failure(action, *arguments)
                self.assertEqual((error.code, error.message),
                                 ("deadline", browser.out_of_time(doing).message))
        self.assertEqual(self.calls(), [])
        made.deadline = None
        made.key(tab, "Escape")
        self.assertEqual(len(self.asked("press")), 1)

    def test_a_caller_that_has_begun_nothing_ends_at_the_deadline_too(self):
        made = self.made()
        made.deadline = time.monotonic() - 5
        self.assertEqual(failure(made.tabs).code, "deadline")
        self.assertEqual(failure(made.open, "about:blank").code, "deadline")
        self.assertEqual(self.calls(), [])

    def test_a_step_is_cut_at_its_own_time_and_leaves_no_process_behind(self):
        made, tab = self.started(answers=[page(1, sleep=30)])
        began = time.monotonic()
        error = failure(made.evaluate, tab, "() => 1", seconds=1.0)
        self.assertLess(time.monotonic() - began, 20)
        self.assertEqual(error.code, "deadline")
        self.assertIn("1 seconds", error.message)
        self.assertIn("run a script", error.message)
        self.assertNotEqual(error.message, browser.out_of_time("run a script").message)
        self.gone("eval")

    def test_a_step_is_cut_at_the_deadline_where_that_comes_first(self):
        made, tab = self.started(answers=[{"when": ["press"], "sleep": 30}])
        with mock.patch.object(browser.subprocess, "run", wraps=subprocess.run) as ran:
            made.deadline = time.monotonic() + 1.0
            began = time.monotonic()
            error = failure(made.key, tab, "Escape")
        self.assertLess(time.monotonic() - began, 20)
        self.assertEqual((error.code, error.message),
                         ("deadline", browser.out_of_time("press a key").message))
        for call in ran.call_args_list:
            self.assertLessEqual(call.kwargs["timeout"], 1.0)
        self.gone("press")

    def gone(self, word):
        """No start of the tool that held `word` is still a process."""
        for call in self.calls():
            if word in call["argv"] and os.name == "posix":
                with self.assertRaises(ProcessLookupError):
                    os.kill(call["pid"], 0)


class Secret(Tool):
    def test_the_address_of_the_tools_connection_is_in_nothing_the_caller_says(self):
        tail = " " + "x" * 280
        answers = (
            {"error": f"cannot reach {self.secret} now"},
            {"error": {"message": f"connect('{self.secret}') failed"}},
            {"raw": "", "stderr": f"it stopped: {self.secret} refused\n", "exit": 101},
            {"raw": f"connecting to {self.secret}\n".encode().hex(), "exit": 1},
            # Cut to its last 300 characters, what the tool said would begin inside the
            # address, where nothing shows that an address stands there.
            {"raw": "", "stderr": self.secret + tail, "exit": 1},
            {"error": "x" * 180 + " " + self.secret},
            {"error": f"Evaluation error: Error: {self.secret}"},
            {"error": f"Refusing to act on {self.secret}: this session does not own it."},
            {"early": f"waiting for {self.secret}\n", "sleep": 30})
        for answer in answers:
            with self.subTest(answer=sorted(answer)):
                made, tab = self.started(answers=[dict(answer, when=["press"])])
                made.deadline = time.monotonic() + (1.0 if "sleep" in answer else 60)
                error = failure(made.key, tab, "Escape")
                self.assert_no_address(self.shown(error))
                self.assert_no_address(json.dumps(made.describe()))
                self.assert_no_address(json.dumps(made.frames))

    def test_nothing_that_stands_in_the_address_is_taken_for_a_word_of_the_tool(self):
        # The address is taken out of what the tool printed before the words for a browser
        # that is not connected are looked for.
        made, tab = self.started(answers=[
            {"when": ["press"], "raw": "", "exit": 1,
             "stderr": f"it gave up on {self.secret}/disconnected"}])
        error = failure(made.key, tab, "Escape")
        self.assertEqual(error.code, "failed")
        self.assert_no_address(self.shown(error))

    def test_it_is_read_only_to_see_whether_it_accepts(self):
        self.address_file.write_text(f"ws://127.0.0.1:1/{GUID}", encoding="utf-8")
        made = self.made()
        error = failure(made.open, "about:blank")
        self.assertEqual(error.code, "not_connected")
        self.assert_no_address(self.shown(error).replace("127.0.0.1:1/", ""))
        self.assertNotIn(GUID, json.dumps(made.describe()))
        self.assertNotIn(GUID, repr(vars(made)))


@unittest.skipUnless(hasattr(os, "killpg"), "Windows hands nothing over before the output ends")
class TheChromeOfTheTests(unittest.TestCase):
    """What `tests/reader_chrome.py` makes of a Chrome that ends, with a stand-in for Chrome."""

    STAND_IN = """
import json, os, subprocess, sys, urllib.request
address, note = sys.argv[-1], sys.argv[1]
def ask(path, body=None):
    with urllib.request.urlopen(address + path, data=body, timeout=10) as answer:
        return answer.read()
assert json.loads(ask("step", b'{"ready": true}')) == {"op": "end"}
ask("release")
print('<pre id="jobos-result">{"steps":0}</pre>', flush=True)
other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                         start_new_session=True)
with open(note, "w") as file:
    file.write(str(other.pid))
"""

    def test_what_it_printed_counts_though_another_program_holds_its_output_open(self):
        # On a new computer with macOS 15 the first Chrome left such a program behind.
        with tempfile.TemporaryDirectory() as tmp:
            script, note, program = (Path(tmp, name) for name in ("chrome.py", "note", "chrome"))
            script.write_text(self.STAND_IN, encoding="utf-8")
            program.write_text('#!/bin/sh\nexec "%s" "%s" "%s" "$@"\n' % (sys.executable, script,
                                                                      note), encoding="utf-8")
            program.chmod(0o700)
            with mock.patch.object(reader_chrome, "END_SECONDS", 0.5):
                chrome = reader_chrome.Chrome(str(program))
                began = time.monotonic()
                try:
                    chrome.close()
                finally:
                    with contextlib.suppress(ProcessLookupError):
                        os.kill(int(note.read_text()), signal.SIGKILL)
            self.assertLess(time.monotonic() - began, 30)


class InAPage(unittest.TestCase):
    """The scripts that the caller itself runs in a page, in a real Chrome without a window
    (`tests/reader_chrome.py` says how). Skipped where no Chrome is found."""

    @classmethod
    def setUpClass(cls):
        program = reader_chrome.find()
        if program is None:
            raise unittest.SkipTest(reader_chrome.MISSING)
        cls.chrome = reader_chrome.Chrome(program)

    @classmethod
    def tearDownClass(cls):
        cls.chrome.close()

    def test_the_elements_that_a_selector_matches_are_counted(self):
        self.chrome.show('<!doctype html><html><head><title>buttons</title></head><body>'
                         '<button class="twin">first</button><button class="twin">second'
                         '</button><button id="one">the one</button></body></html>')
        for selector, count in ((".twin", 2), ("#one", 1), ("button", 3), ("#nothing", 0),
                                # A selector that the page cannot read is no exception.
                                ("[[", -1), ("", -1)):
            with self.subTest(selector=selector):
                self.assertEqual(self.chrome.evaluate(reader_chrome.TAB, browser.MATCHES,
                                                      selector), count)

    STILL = ('<!doctype html><html style="opacity: %s"><head><title>still</title></head>'
             '<body><p>A page that stands still.</p></body></html>')
    LOOK = ("() => ({opacity: Number(getComputedStyle(document.documentElement).opacity), "
            "changes: document.getAnimations().map((one) => "
            "[one.effect.getKeyframes().length, one.currentTime]), "
            "page: document.documentElement.outerHTML})")
    """What the page shows and holds. Of each animation: how many keyframes it has, which are
    what it changes, and where it stands."""
    SOON = ("(share) => { const real = window.setTimeout; "
            "window.setTimeout = (step, wait) => real(step, wait / share); }")
    """A script after which the page's single waits are over so many times sooner."""

    def look(self, script=None, argument=None):
        """What the page shows now, after `script` where one is given."""
        if script is not None:
            self.chrome.evaluate(reader_chrome.TAB, script, argument)
        return self.chrome.evaluate(reader_chrome.TAB, self.LOOK)

    def unchanged(self, before, seconds=20.0):
        """Wait until the page is again as it was `before`, and return how long it took."""
        began = time.monotonic()
        while self.look() != before:
            self.assertLess(time.monotonic() - began, seconds, "the change was not taken back")
            time.sleep(0.05)
        return time.monotonic() - began

    def drawn(self, count):
        """Let the page draw so many frames, and return the opacity it had in each."""
        shown = []
        for _ in range(count):
            self.chrome.frame(reader_chrome.TAB)
            shown.append(round(self.look()["opacity"], 3))
        return shown

    def test_a_page_that_goes_on_standing_still_has_something_to_draw_in_every_frame(self):
        for own, other in ((1, 0.999), (0.3, 0.301), (0, 0.001)):
            with self.subTest(opacity=own):
                self.chrome.show(self.STILL % own)
                before = self.look()
                self.assertEqual((before["opacity"], before["changes"]), (own, []))
                changed = self.look(browser.CHANGE)
                self.assertEqual(changed["page"], before["page"], "nothing is written in it")
                for _ in range(5):      # a page that draws by itself has its picture by then
                    self.assertEqual(changed["changes"], [[0, 0]], "nothing is changed yet")
                    self.assertEqual(self.drawn(1), [own])
                    changed = self.look()
                self.assertEqual(changed["changes"], [[0, 0]])
                shown = self.drawn(7)
                for frame, following in zip(shown, shown[1:]):
                    self.assertNotEqual(frame, following, "every frame differs from the last")
                self.assertEqual(set(shown), {own, other})
                self.assertEqual(self.look()["page"], before["page"])
                self.unchanged(before)

    def test_the_change_is_taken_back_once_the_tab_has_stopped_drawing(self):
        self.chrome.show(self.STILL % 1)
        before = self.look()
        self.look(browser.CHANGE)
        time.sleep(2.5)
        self.assertEqual(self.look()["changes"], [[0, 0]], "it waits for the first frame")
        for _ in range(12):
            self.chrome.frame(reader_chrome.TAB)
            time.sleep(0.25)
        self.assertEqual(self.look()["changes"], [[2, 0]], "and stays while frames are drawn")
        self.assertLess(self.unchanged(before), 5)

    def test_what_an_earlier_frame_left_is_taken_back_by_the_next(self):
        self.chrome.show(self.STILL % 1)
        before = self.look()
        for _ in range(4):
            self.assertEqual(self.look(browser.CHANGE)["changes"], [[0, 0]])
            self.assertEqual(set(self.drawn(8)), {1, 0.999})
        self.unchanged(before)

    WAITS = """() => {
      const waits = window.waits = new Set();
      for (const [start, stop, once] of [["setTimeout", "clearTimeout", true],
                                         ["setInterval", "clearInterval", false],
                                         ["requestAnimationFrame", "", true]]) {
        const begin = window[start], end = window[stop];
        window[start] = (step, ...rest) => {
          const which = begin((...given) => {
            if (once) waits.delete(start + which);
            step(...given);
          }, ...rest);
          waits.add(start + which);
          return which;
        };
        if (end) window[stop] = (which) => { waits.delete(start + which); end(which); };
      }
    }"""
    """A script after which `window.waits` holds what the page still waits for: its timers and
    its requests to be told of the next frame."""

    def test_nothing_of_the_change_goes_on_in_the_page(self):
        self.chrome.show(self.STILL % 1)
        before = self.look(self.WAITS)
        self.look(browser.CHANGE)
        self.drawn(8)
        self.assertEqual(self.chrome.evaluate(reader_chrome.TAB, "() => window.waits.size"), 3)
        self.unchanged(before)
        self.drawn(1)       # the last turn that was asked for ends without another
        self.assertEqual(self.chrome.evaluate(reader_chrome.TAB, "() => [...window.waits]"), [])

    def test_the_change_ends_also_where_no_frame_is_drawn_or_drawing_goes_on(self):
        for hidden in (True, False):
            with self.subTest(hidden=hidden):
                self.chrome.show(self.STILL % 1, hidden=hidden)
                before = self.look(self.SOON, 20)
                began = time.monotonic()
                self.assertEqual(self.look(browser.CHANGE)["changes"], [[0, 0]])
                self.unchanged(before)
                self.assertGreater(time.monotonic() - began, 1.4, "thirty seconds, shortened")


class Describe(Tool):
    def test_it_says_what_a_check_prints(self):
        self.table(version="chrome-use 1.8.0")
        made = self.made()
        self.assertEqual(made.describe(), {
            "program": " ".join(self.program()), "version": "1.8.0", "minimum": "1.7.4",
            "connected": True, "session": "jobos-acme", "redraw": "off:system", "error": "",
            "message": ""})
        self.assertEqual([call["argv"] for call in self.calls()], [["--version"]],
                         "nothing is asked of the browser, and no session is begun")
        json.dumps(made.describe())

    def test_it_says_what_is_missing_instead_of_failing(self):
        made = self.made()
        self.installed = False
        found = made.describe()
        self.assertEqual((found["program"], found["version"], found["error"]),
                         (None, None, "not_installed"))
        self.assertIn(browser.PAGE, found["message"])
        self.installed = True
        self.table(version="chrome-use 1.7.3")
        found = self.made().describe()
        self.assertEqual((found["version"], found["error"]), ("1.7.3", "too_old"))
        self.assertIn("1.7.4 or newer", found["message"])
        self.assertIn(browser.PAGE, found["message"])
        self.table(version="something else")
        found = self.made().describe()
        self.assertEqual((found["version"], found["error"]), (None, "failed"))
        self.table()
        self.listening.close()
        found = self.made().describe()
        self.assertEqual((found["version"], found["connected"], found["error"]),
                         (None if sys.platform == "win32" else "1.7.4", False,
                          "not_connected"))
        self.assertIn("Chrome is closed", found["message"])

    def test_it_says_what_the_redraw_finds_when_it_looks(self):
        drawn = Drawn(lambda: 0)
        drawn.look = lambda: "off:window"
        made = self.made(redraw=drawn)
        self.assertEqual(made.describe()["redraw"], "off:window")
        self.assertEqual(made.frames["redraw"], "off:window")

    def test_on_windows_the_tool_is_not_started_while_the_browser_is_not_connected(self):
        self.listening.close()
        found = self.made(platform="win32").describe()
        self.assertEqual((found["version"], found["connected"], found["error"]),
                         (None, False, "not_connected"))
        self.assertEqual(self.calls(), [], "where the system blocks the program, each start "
                                           "shows the person a message")


if __name__ == "__main__":
    unittest.main()
