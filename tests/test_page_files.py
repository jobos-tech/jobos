"""The page under `jobos/server/pagefiles`, read as the files a browser is given.

What the page promises can be held by reading it: that it parses, that it has no script and
no style in its markup (the server's content security policy would refuse them), that it
loads nothing from another host, and that its script asks the server only for what a page
key may read. No browser runs here. How the script is divided into files is held by
`tests/test_page_modules.py`, what it does in a browser by `tests/test_page_browser.py` and the
tests that drive the page as that one does, and the server's side of the page is in
`tests/test_server_page.py`.
"""

import hashlib
import importlib.resources
import json
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
import zipfile
from html.parser import HTMLParser
from pathlib import Path

from jobos.server import page, tasks, tasks_cli, usage

ROOT = Path(__file__).resolve().parent.parent
FILES = ROOT / "jobos" / "server" / "pagefiles"

# How many bytes each file of the page has, rounded up to the next thousand. Whoever changes a file
# beyond its line writes the new number there, so that somebody notices when the page grows. No
# line has room in advance.
SIZES = {
    "clock.js": 17_000,
    "common.js": 17_000,
    "downloads.css": 2_000,
    "downloads.js": 19_000,
    "index.html": 12_000,
    "page.css": 35_000,
    "page.js": 47_000,
    "settings.js": 18_000,
    "tasks.js": 91_000,
    "timeline.js": 62_000,
    "memory.css": 5_000,
    "memory.js": 36_000,
    "reads.css": 2_000,
    "reads.js": 13_000,
    "records.css": 1_000,
    "computers.js": 10_000,
    "computers.css": 1_000,
    "search.css": 6_000,
    "search.js": 43_000,
    "usage.css": 6_000,
    "usage.js": 30_000,
    "variables.css": 3_000,
    "variables.js": 33_000,
    "stretch.js": 31_000,
    "work.css": 7_000,
    "work.js": 56_000,
    "front.css": 6_000,
    "front.js": 29_000,
    "telegram.css": 2_000,
    "telegram.js": 19_000,
    "agent.js": 2_000,
    "answer.js": 5_000,
    "ask.css": 3_000,
    "ask.js": 12_000,
    "autopilot.css": 3_000,
    "autopilot.js": 20_000,
    "turns.js": 2_000,
}
NAMES = sorted(SIZES)
SCRIPTS = [name for name in NAMES if name.endswith(".js")]

# What stands for the parts of an address that the script fills in.
PARTS = {"{job}": "acme", "{meeting}": "20260314T1015-ab12", "{task}": "12",
         "{statement}": "s_4b1c09d2e7a3", "{what}": "withdraw", "{download}": "3"}

# Elements that have no end tag.
VOID = frozenset("area base br col embed hr img input link meta source track wbr".split())


class Element:
    """One element of the page: its attributes, and its elements and text in order."""

    def __init__(self, tag, attrs=(), parent=None):
        self.tag, self.attrs, self.parent = tag, dict(attrs), parent
        self.children = []

    def walk(self):
        for child in self.children:
            if isinstance(child, Element):
                yield child
                yield from child.walk()

    def strings(self):
        for child in self.children:
            if isinstance(child, Element):
                yield from child.strings()
            else:
                yield child

    def text(self):
        return " ".join("".join(self.strings()).split())

    def inside(self, tag):
        at = self.parent
        while at is not None and at.tag != tag:
            at = at.parent
        return at is not None


class Reader(HTMLParser):
    """Builds the tree, and notes every place where a browser would have to guess."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = self.open = Element("#root")
        self.faults, self.doctype = [], None

    def handle_decl(self, decl):
        self.doctype = decl

    def handle_starttag(self, tag, attrs):
        element = Element(tag, attrs, self.open)
        self.open.children.append(element)
        if tag not in VOID:
            self.open = element

    def handle_startendtag(self, tag, attrs):
        element = Element(tag, attrs, self.open)
        self.open.children.append(element)
        # `<x/>` closes an element in SVG. In HTML the slash is ignored and the element
        # stays open, which is never what the page's author meant.
        if tag not in VOID and not element.inside("svg"):
            self.faults.append(f"line {self.getpos()[0]}: <{tag}/> does not close in HTML")

    def handle_endtag(self, tag):
        if self.open.tag == tag:
            self.open = self.open.parent
        else:
            self.faults.append(
                f"line {self.getpos()[0]}: </{tag}> while <{self.open.tag}> is open")

    def handle_data(self, data):
        self.open.children.append(data)


def read(name):
    return (FILES / name).read_text(encoding="utf-8")


def scripts():
    """The text of all scripts of the page, one after another."""
    return "\n".join(read(name) for name in SCRIPTS)


def parse():
    reader = Reader()
    reader.feed(read("index.html"))
    reader.close()
    if reader.open is not reader.root:
        reader.faults.append(f"<{reader.open.tag}> is never closed")
    return reader


def luminance(color):
    """The relative luminance of `#rrggbb`, as the accessibility guidelines define it."""
    def channel(value):
        value /= 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
    red, green, blue = (channel(int(color[at:at + 2], 16)) for at in (1, 3, 5))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(one, other):
    light, dark = sorted((luminance(one), luminance(other)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


class Markup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = parse()
        cls.elements = list(cls.reader.root.walk())
        cls.ids = [element.attrs["id"] for element in cls.elements if "id" in element.attrs]

    def named(self, *tags):
        return [element for element in self.elements if element.tag in tags]

    def test_it_parses_with_nothing_left_to_guess(self):
        self.assertEqual(self.reader.faults, [])
        self.assertEqual((self.reader.doctype or "").lower(), "doctype html")
        self.assertEqual([html.attrs.get("lang") for html in self.named("html")], ["en"])
        (head,) = self.named("head")
        titles = [element for element in head.walk() if element.tag == "title"]
        self.assertEqual(len(titles), 1)
        self.assertIn("JobOS", titles[0].text())
        metas = {meta.attrs.get("name"): meta.attrs.get("content", "")
                 for meta in self.named("meta")}
        self.assertIn("width=device-width", metas.get("viewport", ""))
        self.assertEqual([meta.attrs["charset"].lower() for meta in self.named("meta")
                          if "charset" in meta.attrs], ["utf-8"])

    def test_no_id_is_used_twice_and_every_id_it_points_to_exists(self):
        self.assertEqual(sorted(self.ids), sorted(set(self.ids)))
        pointed = []
        for element in self.elements:
            for name, value in element.attrs.items():
                if name in ("for", "aria-labelledby", "aria-describedby", "aria-controls"):
                    pointed += (value or "").split()
        self.assertIn("job", pointed, "the label of the list of jobs")
        for name in pointed:
            with self.subTest(points_to=name):
                self.assertIn(name, self.ids)

    def test_the_headings_go_down_one_level_at_a_time(self):
        levels = [int(heading.tag[1]) for heading in self.named("h1", "h2", "h3", "h4")]
        self.assertEqual((levels[0], levels.count(1)), (1, 1))
        for above, below in zip(levels, levels[1:]):
            self.assertLessEqual(below, above + 1)

    def test_its_markup_holds_no_script_and_no_style(self):
        """The server allows the page its own files and nothing written into the markup,
        so a script or a style there would not run in a browser."""
        self.assertEqual([(script.attrs.get("src"), "".join(script.strings()).strip())
                          for script in self.named("script")], [("/page/page.js", "")])
        self.assertEqual(self.named("style"), [])
        for element in self.elements:
            for name in element.attrs:
                with self.subTest(element=element.tag, attribute=name):
                    self.assertNotEqual(name, "style")
                    self.assertFalse(name.startswith("on"), "a handler in the markup")

    def test_it_loads_its_own_files_and_nothing_else(self):
        """The one script, which imports the others, and every style sheet."""
        sheets = sorted(name for name in NAMES if name.endswith(".css"))
        loaded = [(element.tag, name, value) for element in self.elements
                  for name, value in element.attrs.items()
                  if name in ("href", "src", "srcset", "poster", "data", "action", "formaction",
                              "background", "ping", "manifest")]
        self.assertEqual(sorted(loaded), [
            *(("link", "href", f"/page/{name}") for name in sheets),
            ("script", "src", "/page/page.js")])
        for _, _, address in loaded:
            self.assertIn(address, page.FILES, "the server serves it")
        # The script makes the links of the page: each leads to an address of the page itself.
        self.assertEqual(self.named("iframe", "object", "embed", "base", "form", "a"), [])

    def test_every_element_the_script_looks_up_is_on_the_page(self):
        looked_up = set(re.findall(r'byId\("([^"]+)"\)', scripts()))
        self.assertGreater(len(looked_up), 15)
        self.assertEqual(looked_up - set(self.ids), set())
        self.assertEqual(scripts().count("return document.getElementById(name);"), 1)
        for other in ("getElementById", "querySelector", "getElementsBy"):
            with self.subTest(other=other):
                self.assertNotIn(other, scripts().replace(
                    "return document.getElementById(name);", ""),
                    "an element looked up another way")

    def test_what_the_script_fills_is_empty_or_says_so_until_it_runs(self):
        # Without its script the page shows one sentence, and nothing that looks like a day.
        hidden = {element.attrs.get("id") for element in self.elements
                  if "hidden" in element.attrs}
        self.assertLessEqual({"choose", "reads", "views", "shown", "picture", "player",
                              "reported"}, hidden)
        self.assertLessEqual({element.attrs["id"] for element in self.named("section")
                              if element.attrs.get("id", "").startswith("view-")}, hidden)
        (said,) = [element for element in self.elements if element.attrs.get("id") == "said"]
        self.assertIn("script", said.text())


class Files(unittest.TestCase):
    """The scripts are read as one text here, `self.script`, wherever a rule holds for each of
    them, and by their names where a rule belongs to one."""

    def setUp(self):
        self.script = scripts()
        self.css = "\n".join(read(name) for name in NAMES if name.endswith(".css"))

    def test_they_are_files_of_text(self):
        self.assertEqual(sorted(path.name for path in FILES.iterdir()), NAMES)
        for name in NAMES:
            with self.subTest(file=name):
                self.assertNotIn("\x00", read(name))

    def test_each_is_as_large_as_its_line_says(self):
        """Measured with line ends of one byte, as the repository keeps them. A checkout on Windows
        can have longer ones."""
        for name, size in SIZES.items():
            with self.subTest(file=name):
                measured = len(read(name).encode("utf-8"))
                self.assertEqual(size, (measured + 999) // 1000 * 1000, f"{measured} bytes")

    def test_a_title_on_which_the_page_puts_the_keyboard_gets_no_box(self):
        """Safari draws one there after a click too, over the whole width of the page."""
        titles = re.findall(r'<(\w+) id="[\w-]+" tabindex="-1">', read("index.html"))
        self.assertEqual(titles, ["h1", "h2"])
        self.assertIn(":is(h1, h2):focus-visible {\n  outline: none;\n}\n", read("page.css"))

    def test_no_file_names_another_host(self):
        for name in NAMES:
            with self.subTest(file=name):
                # No address of another host can be written without two slashes, so the
                # comments of the script and of the style sheet stand between `/*` and `*/`.
                self.assertNotIn("//", read(name))
        self.assertNotIn("@import", self.css)
        self.assertNotIn("url(", self.css)

    def test_every_address_is_on_one_of_the_two_lists_and_every_pattern_is_asked_for(self):
        """What the page may read is `page.READS`, and what it may change `page.CHANGES`. The script
        reads an address of the one list and sends a change to one of the other."""
        (block,) = re.findall(r"const ADDRESSES = \{(.*?)\n\};", read("page.js"), re.DOTALL)
        named = dict(re.findall(r'(\w+): "([^"]*)"', block))
        self.assertEqual(named.pop("session"), "/v1/page/session")
        # The browser itself asks for a file, by a link and without the key.
        self.assertEqual(named.pop("file"), "/v1/page/download/{pass}")
        # The server answers these for the page, and nothing on the page asks for them yet.
        later = (
            "/v1/owner/jobs/acme/record",
        )
        # The page may send these changes, and nothing on it does yet.
        sent_later = (
        )
        self.assertTrue(all(page.reads("GET", address) for address in later))
        lists = {"ask": list(page.READS), "change": [change.path for change in page.CHANGES]}
        met = [pattern for pattern in lists["ask"] for address in later
               if pattern.fullmatch(address)]
        met += [pattern for pattern in lists["change"] for address in sent_later
                if pattern.fullmatch(address)]
        for how, patterns in lists.items():
            for name in sorted(set(re.findall(rf'\b{how}\("(\w+)"', self.script))):
                address = named.pop(name)
                for part, value in PARTS.items():
                    address = address.replace(part, value)
                with self.subTest(how=how, address=name):
                    self.assertNotIn("{", address)
                    (pattern,) = [one for one in patterns if one.fullmatch(address)]
                    met.append(pattern)
        self.assertEqual(named, {}, "an address that nothing asks for")
        self.assertEqual(sorted(pattern.pattern for pattern in met),
                         sorted(pattern.pattern for pattern in sum(lists.values(), [])),
                         "one address for each pattern of the two lists")
        # No address is written anywhere else, and nothing is asked for in another way. A slash
        # alone is the key that leads to the search.
        named = dict(re.findall(r'(\w+): "([^"]*)"', block))
        self.assertEqual(sorted(re.findall(r'"(/[^"]+)"', self.script)), sorted(named.values()))
        asked = re.findall(r"fetch\((.+?), \{", self.script)
        self.assertEqual(asked, ["address(name, parts, query)", "address(name, parts)",
                                 "ADDRESSES.session"])
        self.assertEqual(self.script.count("fetch("), 3)
        for other in ("XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon",
                      "importScripts", "serviceWorker", "window.open", "location.assign",
                      "location.replace", "location.href", "postMessage", "document.cookie",
                      "localStorage"):
            with self.subTest(other=other):
                self.assertNotIn(other, self.script)

    def test_the_script_keeps_its_key_in_the_tab_and_sends_it_as_a_bearer(self):
        self.assertIn('Authorization: "Bearer " + state.key', self.script)
        self.assertEqual(sorted(set(re.findall(r"sessionStorage\.(\w+)", self.script))),
                         ["getItem", "removeItem", "setItem"])
        self.assertIn('credentials: "omit"', self.script)

    def test_the_ticket_and_the_key_of_before_are_gone_before_the_exchange(self):
        """The ticket is in no history and in no link copied from the page, also when the
        exchange takes its time or fails, and the tab keeps no key then that it had before."""
        begin = self.script[self.script.index("async function begin()"):]
        begin = begin[:begin.index("\n}\n")]
        steps = [begin.index(step) for step in (
            'rest.delete("ticket");', "history.replaceState(", "forget();",
            "await exchanged(asked.ticket)", "keep(signed);")]
        self.assertEqual(steps, sorted(steps))
        self.assertNotIn("ticket", self.script[self.script.index("function written(job, view, "):
                                               self.script.index("/* Asking the server */")])

    def test_the_script_puts_nothing_into_the_page_as_markup(self):
        # One setting of a job is called so. Nowhere else may the script name that attribute.
        setting = '{ name: "style", label: "How you write",'
        self.assertEqual(self.script.count(setting), 1)
        script = self.script.replace(setting, "")
        for markup in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write",
                       "DOMParser", "createContextualFragment", "eval(", "Function(",
                       "srcdoc", "cssText", '"style"', ".style.", "setTimeout(\"",
                       "javascript:"):
            with self.subTest(markup=markup):
                self.assertNotIn(markup, script)
        self.assertIn("element.textContent = text;", self.script)

    def test_the_script_writes_what_a_button_names_to_the_clipboard_and_reads_nothing_from_it(
            self):
        """A page that could read the clipboard would see whatever the person copied last."""
        self.assertEqual(re.findall(r"clipboard\s*\.\s*(\w+)", self.script), ["writeText"])
        self.assertEqual(self.script.count("navigator.clipboard.writeText(text)"), 1)
        (copy,) = re.findall(r"function copy\(text\) \{(.*?)\n\}", self.script, re.DOTALL)
        self.assertIn("return navigator.clipboard.writeText(text);", copy)
        # One function writes, and a button's click is all that calls it: with the text of
        # the element that the button stands beside, with what stands in the field of a reply, or
        # with the value of a variable that the server has just answered, which is in no element.
        self.assertEqual(re.findall(r"\bcopy\((.*?)\)", self.script),
                         ["text", "source.textContent", "text", "found.value"])
        self.assertIn("    const text = one.field.value;\n", read("tasks.js"))
        self.assertIn("    await copy(found.value);\n", read("variables.js"))
        self.assertEqual(re.findall(r"\bcopier\((.*?)\)", self.script),
                         ["button, code, denied, page.aloud",
                          "button, source, denied, aloud", "button, command, denied, aloud",
                          "button, code, denied, page.aloud",
                          "button, parts.text, parts.denied, page.aloud",
                          "button, digest.text, denied, page.aloud",
                          "button, command, denied, page.aloud",
                          "button, command, denied, page.aloud",
                          "button, command, denied, page.aloud",
                          "button, command, denied, page.aloud",
                          "button, source, denied, page.aloud"])
        # The texts: the statements for a chat as the server put them into one text, what stood on
        # the screens in a stretch of time as the server tells it, the reply to a message, which the
        # person can have changed, the commands that dismiss a task and open it again, made of the
        # job and the task's
        # number, the one that starts a program with the variables of the job, the one after which
        # Hermes has what the job's agent asks counted, and those of the view of the computers. Of a
        # computer they have the identifier of its pairing, which the server made, and nothing that
        # it said of itself. The first five of that view stand in sentences and have no button. The
        # last ones are the hours of several days, as a table and as lines for a report. The first
        # one is a command that changes the autopilot of the job, which the server made, or the one
        # that lists its log. The third one is a command of the server's under a question to the
        # agent, or under a search for one: it has the job, the name of the agent, and the
        # identifier that Hermes gave the chat, and no word of an answer. The one before the last
        # connects a bot to the job, on a page that only reads.
        self.assertEqual(re.findall(r"jobos (?:client|server) .*", read("computers.js"))[5:], [
            'jobos client " + (one.state === "paused" ? "resume" : "pause"));',
            'jobos server invite " + page.job().slug), denied)',
            'jobos server revoke " + one.id),'])
        self.assertIn("  parts.text.textContent = found.text;\n", read("memory.js"))
        self.assertIn("  one.field.value = draft.text;\n", read("tasks.js"))
        self.assertIn('const command = make("code", "", "jobos server " + does);', self.script)
        self.assertIn('const named = page.job().slug + " " + number;', self.script)
        self.assertEqual(re.findall(r'commandOf\(\S+, (".*?), view\.denied\)', self.script),
                         ['"dismiss " + named', '"task " + named + " --mine"'])
        self.assertIn('put(parts.command, "jobos server env run " + page.job().slug + ',
                      self.script)
        self.assertIn('const command = make("code", "", "jobos hermes install " + job);',
                      read("usage.js"))
        for other in ("readText", "clipboard.read", "clipboardData", "ClipboardItem",
                      "execCommand", '"paste"', '"copy"', '"cut"', "onpaste", "oncopy"):
            with self.subTest(other=other):
                self.assertNotIn(other, self.script)

    def test_the_question_of_the_minute_is_asked_only_while_the_page_is_in_front(self):
        """`page.js` asks it, whatever is shown, and no view has a clock of its own, but for the
        list of the downloads while one of them waits or is built (`downloads.js`)."""
        self.assertIn("const AGAIN = 60000;", self.script)
        self.assertEqual(self.script.count("setInterval("), 1)
        (by_itself,) = re.findall(r"setInterval\(function \(\) \{(.*?)\}, AGAIN\);",
                                  self.script, re.DOTALL)
        self.assertEqual(by_itself.split(), 'if (state.key && state.job && '
                         'document.visibilityState === "visible") { look(); }'.split())

    def test_each_state_of_a_task_stands_under_one_heading_and_none_is_a_word_of_the_server(self):
        headings = re.findall(r'\{ says: "([^"]+)", by: "state", of: \[([^]]+)\]',
                              read("tasks.js"))
        states = [state for _, named in headings for state in re.findall(r'"(\w+)"', named)]
        self.assertEqual(sorted(states), sorted(tasks.STATES))
        for says, _ in headings:
            with self.subTest(heading=says):
                self.assertNotIn(says, tasks.STATES)

    def test_the_page_and_the_command_say_the_same_of_whose_a_task_is(self):
        """`jobos server tasks` has the headings of the page and gives the same reasons."""
        script = read("tasks.js")
        headings = {says: tuple(re.findall(r'"(\w+)"', states)) for says, states in re.findall(
            r'\{ says: "([^"]+)", by: "state", of: \[([^]]+)\]', script)}
        self.assertEqual(headings, {**dict(tasks_cli.HEADINGS), "Set aside": ("aside",)})
        reasons = re.findall(r'\{ says: "([^"]+)", by: "why", of: \["(\w+)"\],\s+one: "([^"]+)", '
                             r'more: "([^"]+)" \}', script)
        self.assertEqual([(why, (says, one, more)) for says, why, one, more in reasons],
                         list(tasks_cli.REASONS.items()), "in the same order too")
        (why,) = re.findall(r"const WHY = \{(.*?)\};", script, re.DOTALL)
        self.assertEqual(dict(re.findall(r'(\w+): "([^"]+)"', why)), tasks_cli.WHY)

    def test_what_a_request_was_for_has_a_fill_of_its_own_in_the_chart(self):
        """A word without one has the outline of those that a later plugin writes."""
        (listed,) = re.findall(r"const FILLED = \[(.*?)\];", read("usage.js"))
        self.assertEqual(re.findall(r'"(\w+)"', listed), [*usage.WHAT])
        fills = dict(re.findall(r"^\.fill\.(\w+) \{\n(.*?)\n\}", read("usage.css"),
                                re.MULTILINE | re.DOTALL))
        self.assertEqual([*fills], [*usage.WHAT])
        self.assertEqual(len(set(fills.values())), len(fills), "no two of them look the same")

    def test_a_day_is_found_by_its_date_and_never_by_adding_24_hours(self):
        self.assertIn("date.getUTCDate() + by", read("clock.js"))
        self.assertIn("state.end = startOf(moved(day, 1));", read("timeline.js"))
        self.assertNotIn("86400", self.script)
        self.assertEqual(re.findall(r"\b24\s*\*|\*\s*24\b", self.script), [])

    def test_a_request_for_the_screen_that_is_no_longer_wanted_is_given_up(self):
        """The server ends the making of a recording whose asker has gone. The page is such
        an asker only if it closes the request it no longer waits for."""
        (turned,) = re.findall(r"function turned\(watched\) \{(.*?)\n\}", self.script, re.DOTALL)
        self.assertEqual(turned.split(), "underWay.abort(); underWay = new AbortController(); "
                         "turnOf.screen += 1; if (!watched) { stretch.unwatched(); } "
                         "return turnOf.screen;".split())
        # Every choice of a moment, every recording and every day begins with it, and the
        # picture and the recording are asked for with its signal. So is what a stretch has to
        # play, also for a key that leads to an end of it, and each file of it.
        self.assertEqual(len(re.findall(r"const turn = turned\((?:watched)?\);\n  const signal = "
                                        r"underWay\.signal;", self.script)), 2)
        self.assertEqual(self.script.count("turned();"), 3)
        self.assertNotIn("++turnOf.screen", self.script)
        self.assertEqual(len(re.findall(r"signal\)", read("timeline.js"))), 4,
                         "the pieces, frame in a width and in the picture's own size, and play")
        self.assertIn("turned(true);\n      state.played = null;\n      return underWay.signal;",
                      read("timeline.js"))
        self.assertEqual(read("stretch.js").count("const signal = view.turn();"), 2)
        self.assertEqual(len(re.findall(r"\}, signal\)", read("stretch.js"))), 3,
                         "the small pictures, what there is to play, and each file")
        self.assertIn("      signal: signal\n", read("page.js"))

    def test_a_day_is_written_as_the_readers_language_does_and_a_time_by_24_hours(self):
        """The hours under the bars too. In a language of twelve hours the page would say 9:20 PM
        beside an answer of the agent with 21:20, and a time without the rule would stand beside
        one with it. One format is the same for everybody: the offset is read from its numbers, and
        nothing is written with it."""
        made = re.findall(r"new Intl\.DateTimeFormat\(([^,]+),\s*Object\.assign\((\{.*?\}), "
                          r"(\w+)", self.script)
        self.assertEqual(made, [
            ('"en"', "{ timeZone: zone }", "NUMBERS"),
            ("undefined", '{ timeZone: zone, hourCycle: "h23" }', "FORMS")])
        lists = dict(re.findall(r"^const (\w+) = \{\n(.*?)\n\};", read("clock.js"),
                                re.DOTALL | re.MULTILINE))
        self.assertEqual(re.findall(r"^  (\w+): \{", lists["FORMS"], re.MULTILINE),
                         ["time", "minute", "when", "hour", "day", "date", "span", "near",
                          "weekday", "number"],
                         "a time, a time without seconds, a day with its time, an hour, a day, a "
                         "day as it stands under the hours, the days from one to another, a day "
                         "without its year, and the two halves of a day as it stands under a bar")
        self.assertIn('calendar: "gregory", numberingSystem: "latn", hourCycle: "h23"',
                      lists["NUMBERS"])
        self.assertEqual(re.findall(r"\bshows(\S+?)\(", self.script),
                         [".numbers.formatToParts", "[form].format", ".when.formatRangeToParts",
                          ".hour.format", ".day.format", ".date.format", ".near.format",
                          ".weekday.format", ".number.format", ".span.formatRangeToParts"])
        for other in ("getHours", "getMinutes", "getSeconds", "toLocale", "toISOString",
                      "toTimeString", "hour12"):
            with self.subTest(other=other):
                self.assertNotIn(other, self.script)
        self.assertEqual(self.script.count("hourCycle"), 2, "no form has an hour of its own way")

    def test_no_day_and_no_time_is_that_of_the_browsers_own_calendar(self):
        """The page goes by the clock of a job, and a `Date` without the word UTC goes by that of
        the browser. In a test the browser is on UTC, where the two say the same, so this is held by
        reading the script."""
        self.assertNotRegex(self.script, r"\b[gs]et(FullYear|Month|Date|Day|Hours|Minutes|Seconds"
                                         r"|TimezoneOffset)\b")
        for made in re.findall(r"\bnew Date\((.*)", self.script):
            with self.subTest(made=made):
                self.assertRegex(made, r"^Date\.UTC\(|^[^,]* \* 1000\)", "a moment, or by UTC")

    def test_every_error_is_a_sentence_that_says_what_to_do(self):
        """A command at the end of one stands after a colon and has no period behind it, so that
        a person can copy it. A quotation mark within a sentence is behind a backslash."""
        (block,) = re.findall(r"const SAYS = \{(.*?)\n\};", self.script, re.DOTALL)
        text = r'"((?:[^"\\]|\\.)*)"'
        says = {}
        for found in re.finditer(rf"(\w+): (?:{text}(?:\s*\+\s*)?)+", block):
            says[found[1]] = "".join(re.findall(text, found[0]))
        for name in ("signin", "used", "unauthorized"):
            self.assertIn("jobos server page", says[name], name)
        self.assertIn("jobos server run", says["unreachable"])
        self.assertIn("Nothing was recorded", says["nothing"])
        for name, sentence in says.items():
            with self.subTest(sentence=name):
                self.assertRegex(sentence, r"^[A-Z].*(\.|: jobos [a-z ]+)$")

    def test_the_page_has_no_sentence_of_its_own_for_a_recording_that_is_not_kept(self):
        """It was deleted for its age or at a person's word. The error is the same for both, and
        only the server's message says which it was. The words that stand in the place of a small
        picture hold for both."""
        self.assertNotIn("not_kept", read("common.js"))

    def test_text_stands_out_from_its_ground_in_light_and_in_dark(self):
        def colors(sheet):
            return dict(re.findall(r"--([a-z]+):\s*(#[0-9a-f]{6})\b", sheet))
        light, dark = (colors(part) for part in self.css.split("prefers-color-scheme: dark"))
        for scheme in (light, dark):
            for text in ("ink", "muted", "accent"):
                for ground in ("paper", "surface"):
                    with self.subTest(text=scheme[text], ground=scheme[ground]):
                        self.assertGreaterEqual(contrast(scheme[text], scheme[ground]), 4.5)

    def test_the_sentence_on_the_clock_and_its_link_are_laid_out_by_the_style_sheet_alone(self):
        """Where the sentence is cut, the link behind it is in sight, which
        `tests/test_page2_sight.py` holds in a browser. The rules for that name the line, the
        sentence and the link by what they are. None is reached through a class, which the script
        would have to set: it writes the line in one function, and that one sets no class and
        measures nothing."""
        sheet = re.sub(r"/\*.*?\*/", "", self.css, flags=re.DOTALL)
        rules = {selector.strip() for selectors in re.findall(r"([^{}]+)\{", sheet)
                 for selector in selectors.split(",") if "#clock" in selector}
        self.assertEqual(rules, {"#clock", "#clock span", "#clock a"})
        (writes,) = re.findall(r"function clocked\(\) \{(.*?)\n\}", read("page.js"), re.DOTALL)
        self.assertIn('make("span", "", whose())', writes)
        self.assertIn('const setting = make("a", "", "Set it");', read("page.js"))
        self.assertNotRegex(writes, "class|Height|Width|Rect|Observer")
        # Everywhere else the script looks the line up to empty it, and for nothing more.
        self.assertEqual(re.findall(r'byId\("clock"\)(.*)', self.script.replace(writes, "")),
                         [', "");', '.removeAttribute("title");'])

    def test_nothing_moves(self):
        for moving in ("transition", "animation", "scroll-behavior", "smooth"):
            with self.subTest(moving=moving):
                self.assertNotIn(moving, self.css)
                self.assertNotIn(moving, self.script)


class Shipped(unittest.TestCase):
    """The files travel with the package and are found where it is installed."""

    def test_the_package_is_told_to_take_them_along(self):
        with open(ROOT / "pyproject.toml", "rb") as file:
            data = tomllib.load(file)["tool"]["setuptools"]["package-data"]
        self.assertEqual(data["jobos.server"], ["pagefiles/*", "probe.jpg"])
        self.assertFalse((FILES / "__init__.py").exists(), "they are data of jobos.server")

    def test_they_are_read_as_what_the_package_holds(self):
        held = importlib.resources.files("jobos.server").joinpath("pagefiles")
        for address, (name, kind) in page.FILES.items():
            with self.subTest(file=name):
                self.assertEqual(page.file(name), (FILES / name).read_bytes())
                self.assertEqual(page.file(name), held.joinpath(name).read_bytes())
                self.assertIn("charset=utf-8", kind)
        self.assertEqual(sorted(name for name, _ in page.FILES.values()), NAMES)
        self.assertEqual(sorted(page.FILES), sorted(
            "/" if name == "index.html" else f"/page/{name}" for name in NAMES))

    def test_a_copy_that_does_not_lie_in_a_directory_finds_them_too(self):
        """A package can be imported from an archive, where no path leads to a file beside
        the code. Whatever reads the page's files by a path of its own fails there."""
        with tempfile.TemporaryDirectory() as tmp:
            packed = Path(tmp) / "packed.zip"
            with zipfile.ZipFile(packed, "w") as archive:
                for path in sorted((ROOT / "jobos").rglob("*")):
                    if path.is_file() and "__pycache__" not in path.parts:
                        archive.write(path, path.relative_to(ROOT).as_posix())
            asked = ("import hashlib, json, sys; sys.path.insert(0, sys.argv[1]); "
                     "from jobos.server import page; "
                     "print(json.dumps([page.__file__] + [hashlib.sha256(page.file(name))"
                     ".hexdigest() for name in sys.argv[2:]]))")
            done = subprocess.run([sys.executable, "-I", "-B", "-c", asked, str(packed), *NAMES],
                                  capture_output=True, text=True, cwd=tmp, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        where, *digests = json.loads(done.stdout)
        self.assertIn("packed.zip", where, "the copy in the archive is the one that ran")
        self.assertEqual(digests, [hashlib.sha256((FILES / name).read_bytes()).hexdigest()
                                   for name in NAMES])


if __name__ == "__main__":
    unittest.main()
