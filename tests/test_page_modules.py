"""The scripts of the server's page, read as the modules that a browser loads.

`page.js` is the entry module. It signs in, asks the server, writes the address and has the
player. What all files use is in `common.js` and `clock.js`. Each view of the page is a file of its
own with three functions, `init`, `show` and `leave`, and gets all else that it may call from the
object `page`. So a view that is added is a new file, and nobody who writes one has the key in his
hands or writes an address of the server.

What of that can be held by reading the files is held here, and no browser runs. What the scripts
do in one is held by the tests that drive the page, `tests/test_page_browser.py` first.
"""

import importlib.resources
import re
import unittest

from jobos.server import page
from tests.test_page_files import parse, read

SCRIPTS = sorted(name for name, _ in page.FILES.values() if name.endswith(".js"))
SHEETS = sorted(address for address, (name, _) in page.FILES.items() if name.endswith(".css"))

# One entry of the list `VIEWS`.
VIEW = re.compile(r'\{ name: "(\w+)", label: "([^"]+)", file: "\./([\w.]+)",\s*'
                  r'words: \[([^\]]*)\],\s*lasting: \[([^\]]*)\] \}')

# A line of a script that begins where no function holds it: an import, a function, a name with
# its value, and the end of what such a line began.
OUTSIDE = re.compile(r"^(import |export (async )?function |(async )?function |const |let |[})\]])")

# The names by which a script reads a clock or a calendar, or writes a day or a time.
CLOCK = re.compile(
    r"\b(?:Intl|Date|Temporal|performance|timeStamp|lastModified|valueAsDate|valueAsNumber"
    r"|getTime|getTimezoneOffset|get(?:UTC)?(?:FullYear|Month|Date|Day|Hours|Minutes|Seconds)"
    r"|to(?:Locale|(?:Date|Time|ISO|UTC|GMT)String)\w*)\b")


def code(name):
    """A script without its comments, which may name what the script itself must not hold."""
    return re.sub(r"/\*.*?\*/", "", read(name), flags=re.DOTALL)


def block(name, opening, closing):
    """What stands in a script between `opening`, which occurs once, and the next `closing`."""
    (_, rest) = code(name).split(opening)
    return rest.partition(closing)[0]


def views():
    """The entries of `VIEWS`: name, label and file of each, its words, and those of them that
    stay when another job is chosen."""
    found = [(name, label, file, *(re.findall(r'"([^"]*)"', words) for words in lists))
             for name, label, file, *lists
             in VIEW.findall(block("page.js", "const VIEWS = [", "\n];"))]
    if len(found) != block("page.js", "const VIEWS = [", "\n];").count("name:"):
        raise AssertionError("an entry of VIEWS that is written in another way")
    return found


def row(ready=0):
    """What the links of the row say, one for each view in the order of `VIEWS`: its label, and
    behind that of the tasks how many drafts are ready. The view of the autopilot is left out, as
    for a job that has it switched off."""
    return [f"{label} · {ready} ready" if ready and name == "tasks" else label
            for name, label, *_ in views() if name != "autopilot"]


class Modules(unittest.TestCase):
    def test_only_page_js_has_the_key_and_calls_fetch_in_three_places_and_never_with_a_mode(self):
        """For a read, for a change and for the ticket. A browser puts the page's own origin into a
        change that is sent without a `mode`, and the server asks for it."""
        for name in SCRIPTS:
            with self.subTest(script=name):
                text = code(name)
                self.assertEqual(len(re.findall(r"\bfetch\b", text)),
                                 3 if name == "page.js" else 0)
                self.assertNotRegex(text, r"\bmode\b")
                for kept in ("sessionStorage", "Authorization", "Bearer", "jobos-page-key"):
                    self.assertEqual(kept in text, name == "page.js", kept)
        self.assertEqual(re.findall(r"\bfetch\((.+?), \{", code("page.js")),
                         ["address(name, parts, query)", "address(name, parts)",
                          "ADDRESSES.session"])

    def test_every_address_stands_in_one_list_and_no_file_holds_two_slashes_in_a_row(self):
        listed = re.findall(r'"(/[^"]*)"', block("page.js", "const ADDRESSES = {", "\n};"))
        self.assertGreater(len(listed), 10)
        for name in SCRIPTS:
            with self.subTest(script=name):
                text = code(name)
                # Every text of a script stands between two double quotes, so that the search
                # for addresses sees them all. A slash alone is a key.
                self.assertNotRegex(re.sub(r'"(?:[^"\\\n]|\\.)*"', "", text), "[`']")
                self.assertEqual(re.findall(r'"(/[^"]+)"', text),
                                 listed if name == "page.js" else [])
        for name, _ in page.FILES.values():
            with self.subTest(file=name):
                self.assertNotIn("//", read(name))

    def test_no_file_of_the_page_but_the_clock_reads_or_formats_a_time(self):
        """So every time on the page goes by one clock, whichever that is."""
        for name in SCRIPTS:
            with self.subTest(script=name):
                found = sorted(set(CLOCK.findall(code(name))))
                if name == "clock.js":
                    self.assertLessEqual({"Date", "Intl"}, set(found))
                else:
                    self.assertEqual(found, [])

    def test_a_view_is_imported_in_one_place_and_is_a_file_that_the_server_gives_out(self):
        for name in SCRIPTS:
            with self.subTest(script=name):
                self.assertEqual(re.findall(r"\bimport\s*\(.*?\)", code(name)),
                                 ["import(one.file)"] if name == "page.js" else [])
        for name, label, file, *_ in views():
            with self.subTest(view=name):
                self.assertIn(f"/page/{file}", page.FILES)
                self.assertTrue(label[0].isupper(), "what the page calls it")
        self.assertEqual([name for name, *_ in views()][:3], ["timeline", "work", "search"])

    def test_no_word_of_the_address_belongs_to_two_views(self):
        """Nor to a view and the page, whose own are the job, the view and the ticket."""
        words = [word for _, _, _, own, _ in views() for word in own]
        self.assertEqual(sorted(words), sorted(set(words)))
        self.assertEqual(set(words) & {"job", "view", "ticket"}, set())
        self.assertLessEqual({"day", "client", "at", "task"}, set(words))

    def test_a_view_lets_only_words_of_its_own_stay_with_another_job(self):
        for name, _, _, own, lasting in views():
            with self.subTest(view=name):
                self.assertLessEqual(set(lasting), set(own))

    def test_each_view_has_a_section_of_its_own_that_is_hidden_until_it_is_shown(self):
        sections = {element.attrs["id"]: element.attrs for element in parse().root.walk()
                    if element.tag == "section" and element.attrs.get("id", "").startswith("view-")}
        self.assertEqual(sorted(sections), sorted(f"view-{name}" for name, *_ in views()))
        for name, attrs in sections.items():
            with self.subTest(section=name):
                self.assertIn("hidden", attrs)
                self.assertIn("view", attrs["class"].split())

    def test_each_view_exports_its_three_functions_and_no_view_imports_another(self):
        files = [file for _, _, file, *_ in views()]
        for name in SCRIPTS:
            imported = re.findall(r'^import [^;]*? from "\./([^"]+)";', code(name), re.MULTILINE)
            with self.subTest(script=name):
                # Whatever way a file is imported in, its name is one of these.
                self.assertEqual(re.findall(r'"\./([^"]*)"', code(name)),
                                 imported + (files if name == "page.js" else []))
                for one in imported:
                    self.assertIn(f"/page/{one}", page.FILES)
                    self.assertNotIn(one, [*files, "page.js"])
        for file in files:
            with self.subTest(view=file):
                exported = dict(re.findall(r"^export (?:async )?function (\w+)\(([^)]*)\)",
                                           code(file), re.MULTILINE))
                self.assertLessEqual({"init", "show", "leave"}, set(exported))
                self.assertEqual([exported[name].count(",") + bool(exported[name])
                                  for name in ("init", "show", "leave")], [1, 1, 1],
                                 "each takes one thing")

    def test_a_view_does_nothing_when_it_is_loaded(self):
        """Its file holds imports, functions and names. What it does begins with `init`."""
        for _, _, file, *_ in views():
            text = code(file)
            for line in text.splitlines():
                if line and not line.startswith(" "):
                    with self.subTest(view=file, line=line):
                        self.assertRegex(line, OUTSIDE)
            for value in re.findall(r"^(?:const|let) \w+ = (.*?);$", text,
                                    re.MULTILINE | re.DOTALL):
                with self.subTest(view=file, value=value):
                    self.assertNotRegex(value, r"(?<!AbortController)\(", "something is called")

    def test_the_markup_loads_the_one_module_and_the_style_sheets_and_nothing_else(self):
        elements = list(parse().root.walk())
        self.assertEqual([element.attrs for element in elements if element.tag == "script"],
                         [{"type": "module", "src": "/page/page.js"}])
        self.assertEqual([element.attrs for element in elements if element.tag == "link"],
                         [{"rel": "stylesheet", "href": address} for address in SHEETS])
        for element in elements:
            for name in ("href", "src", "srcset", "poster", "data", "action"):
                if name in element.attrs and element.tag not in ("script", "link"):
                    self.assertTrue(element.attrs[name].startswith("#"), element.attrs)

    def test_each_file_is_installed_with_the_package_and_sent_as_the_kind_that_it_is(self):
        """A browser runs a module only where the server says that it is a script."""
        held = importlib.resources.files("jobos.server").joinpath("pagefiles")
        kinds = {".js": "text/javascript", ".css": "text/css", ".html": "text/html"}
        for address, (name, kind) in page.FILES.items():
            with self.subTest(file=name):
                self.assertTrue(held.joinpath(name).is_file())
                self.assertEqual(kind, kinds[name[name.index("."):]] + "; charset=utf-8")
                self.assertEqual(address, "/" if name == "index.html" else f"/page/{name}")
        self.assertEqual(sorted(name for name, _ in page.FILES.values()),
                         sorted(path.name for path in held.iterdir()))


if __name__ == "__main__":
    unittest.main()
