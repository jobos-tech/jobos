"""By what the private window of a browser is known: the rule, the file with the ends of the titles,
and the program that makes this file out of the texts of the browsers.

The titles in `SEEN` were read off the browsers themselves. No browser is started here, and no
window of this computer is looked at."""

import contextlib
import importlib.util
import io
import json
import plistlib
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from jobos.client.recorder import front
from jobos.client.recorder.front import Window

ROOT = Path(__file__).parent.parent
FILE = ROOT / "jobos" / "client" / "recorder" / "private_windows.json"
SCREENS = [(0, 0, 1920, 1080)]
EDGE = "Microsoft\u200b Edge"

SEEN = (
    # The system, the application, the title of its window, and whether that was a private one.
    ("linux", "firefox", "Shelves and brackets \u2014 Mozilla Firefox", False),
    ("linux", "firefox", "Shelves and brackets \u2014 Mozilla Firefox Private Browsing", True),
    ("linux", "firefox", "Private Browsing explained \u2014 Mozilla Firefox", False),
    ("linux", "firefox", "Mozilla Firefox", False),
    ("linux", "firefox", "Mozilla Firefox Private Browsing", True),
    ("linux", "firefox-esr", "Private Browsing explained \u2014 Mozilla Firefox Private Browsing",
     True),
    # The Firefox that a new Ubuntu has, which is a snap.
    ("linux", "firefox_firefox", "Example Domain \u2014 Mozilla Firefox Private Browsing", True),
    ("linux", "firefox_firefox", "Example Domain \u2014 Mozilla Firefox", False),
    ("linux", "Microsoft-edge", f"Shelves and brackets - Profile 1 - {EDGE}", False),
    ("linux", "Microsoft-edge", f"Private Browsing explained - [InPrivate] - {EDGE}", True),
    ("linux", "Microsoft-edge", f"Private Browsing explained - [InPrivate] \u2013 {EDGE}", True),
    ("linux", "Microsoft-edge", "\u200f\u202b\u200fPrivate Browsing explained \u200f- [InPrivate] "
                                f"- {EDGE}\u202c\u200f", True),
    ("windows", "firefox.exe", "Tick 0 \u2014 Mozilla Firefox Private Browsing", True),
    ("windows", "firefox.exe", "Private Browsing explained \u2014 Mozilla Firefox", False),
    ("windows", "msedge.exe", f"Untitled - [InPrivate] - {EDGE}", True),
    ("windows", "msedge.exe", f"New InPrivate tab - [InPrivate] - {EDGE}", True),
    ("windows", "msedge.exe", f"Private Browsing explained - Profile 1 - {EDGE}", False),
    ("mac", "org.mozilla.firefox", "Private Browsing explained \u2014 Private Browsing", True),
    ("mac", "org.mozilla.firefox", "Private Browsing explained", False),
)

HEARD = (
    # The same of what a window on a Mac says to a screen reader.
    ("com.apple.Safari", "Start Page, Private Browsing", True),
    ("com.apple.Safari", "Shelves, Private Browsing", True),
    ("com.apple.Safari", "Shelves", False),
    ("com.apple.Safari", "Private Browsing explained", False),
    ("com.apple.Safari", "\u200fShelves, \u05d1\u05d2\u05dc\u05d9\u05e9\u05d4 "
                         "\u05e4\u05e8\u05d8\u05d9\u05ea", True),
    ("com.google.Chrome", "Untitled - Google Chrome (Incognito)", True),
    ("com.google.Chrome", "New Incognito Tab - Google Chrome (Incognito)", True),
    ("com.google.Chrome", "Shelves - Google Chrome", False),
    ("com.google.Chrome", "Shelves - Google Chrome (\u05d2\u05dc\u05d9\u05e9\u05d4 "
                          "\u05d1\u05e1\u05ea\u05e8)", True),
    ("com.microsoft.edgemac", "Shelves - Microsoft Edge (InPrivate)", True),
    ("com.microsoft.edgemac", "Shelves \u200f- Microsoft Edge\u200f (InPrivate)", True),
    ("com.microsoft.edgemac", "Shelves - Microsoft Edge", False),
    ("com.brave.Browser", "Shelves - Brave (Private)", True),
    ("com.brave.Browser", "Shelves - Brave (\u05d2\u05dc\u05d9\u05e9\u05d4 "
                          "\u05d1\u05e1\u05ea\u05e8)", True),
    ("com.brave.Browser", "Shelves - Brave", False),
)


def known(system):
    """What the file says of the browsers of a system, as `front/list.json` has it."""
    return {app: {"ends": one["ends"], "first": one.get("first", [])}
            for one in json.loads(FILE.read_text("utf-8"))["browsers"]
            for app in one.get(system, ())}


def heard():
    """What it says of the browsers on a Mac whose windows say it to a screen reader alone, as
    `front.is_private` takes it."""
    return {app: {"ends": one["ends"], "starts": one.get("starts", []), "first": [], "asked": True}
            for one in json.loads(FILE.read_text("utf-8"))["browsers"]
            for app in one.get("mac_asked", ())}


def window(app, title="", *, box=(0, 0, 900, 600), solid=True, mark="", new=False):
    return Window(app, app, title, box, solid, False, mark, new)


class TheFile(unittest.TestCase):
    def test_it_knows_the_windows_that_were_seen(self):
        for system, app, title, private in SEEN:
            with self.subTest(system=system, app=app, title=title):
                listed = {"apps": [], "titles": [], "private": known(system)}
                self.assertIs(front.is_private(window(app, title), listed), private)

    def test_the_task_bar_of_windows_tells_a_private_window_in_every_language(self):
        listed = {"apps": [], "titles": [], "private": known("windows")}
        for mark, private in (("308046B0AF4A39CB;PrivateBrowsingAUMID", True),
                              ("308046B0AF4A39CB", False), ("", False), (None, False)):
            with self.subTest(mark):
                one = window("firefox.exe", "Prateleiras \u2014 Mozilla Firefox", mark=mark)
                self.assertIs(front.is_private(one, listed), private)
                self.assertFalse(front.is_private(window("vault.exe", mark=mark), listed))

    def test_the_name_for_screen_readers_tells_a_private_window_on_windows(self):
        """As the browsers gave it that say nothing in the title. The marks for the direction of
        writing were seen in titles alone, and are taken out of a name as well."""
        listed = {"apps": [], "titles": [], "private": known("windows")}
        explained = "Private Browsing explained"
        for app, title, behind, private in (
                ("chrome.exe", "Tick 3 - Google Chrome", " (Incognito)", True),
                ("chrome.exe", "New Incognito Tab - Google Chrome", " (Incognito)", True),
                ("chrome.exe", f"{explained} - Google Chrome", " (anonym)", True),
                ("chrome.exe", f"{explained} - Google Chrome",
                 " (\u05d2\u05dc\u05d9\u05e9\u05d4 \u05d1\u05e1\u05ea\u05e8)", True),
                ("chrome.exe", "Tick 3 - Google Chrome", "\u200f (Incognito)\u202c", True),
                ("chrome.exe", f"{explained} - Google Chrome", "", False),
                ("chrome.exe", "Google Chrome (Incognito) - Google Chrome", "", False),
                ("Brave.exe", "Shelves and brackets - Brave", " (Private)", True),
                ("brave.exe", "Shelves and brackets - Brave", "", False),
                ("brave.exe", "Shelves and brackets - Google Chrome", " (Incognito)", False),
                ("opera.exe", f"{explained} - Opera", " (Private)", True),
                ("opera.exe", f"{explained} - Opera", "", False),
                ("vivaldi.exe", "Shelves and brackets - Vivaldi", " (Incognito)", False)):
            with self.subTest(app=app, title=title, behind=behind):
                one = window(app, title, mark=title + behind)
                self.assertIs(front.is_private(one, listed), private)
                self.assertFalse(front.is_private(window(app, title), listed), "the title alone")

    def test_the_title_for_a_screen_reader_tells_a_private_window_on_a_mac(self):
        """The one in the list of windows is that of the page alone, whatever that is called."""
        listed = {"apps": [], "titles": [], "private": heard()}
        for app, said, private in HEARD:
            with self.subTest(app=app, said=said):
                self.assertIs(front.is_private(window(app, "Shelves", mark=said), listed), private)
                self.assertFalse(front.is_private(window(app, said), listed), "its title alone")
                self.assertFalse(front.is_private(window(app, said, mark=None), listed))
                self.assertFalse(front.is_private(window("org.mozilla.firefox", mark=said),
                                                  {**listed, "private": known("mac")}))

    def test_the_mark_can_stand_before_the_title_of_the_page(self):
        [start] = heard()["com.apple.safari"]["starts"]
        listed = {"apps": [], "titles": [], "private": heard()}
        for said, private in ((f"{start}Shelves", True), (f"\u200f{start}\u200fShelves", True),
                              (f"Shelves {start}", False), (start[:-1], False)):
            with self.subTest(said):
                one = window("com.apple.Safari", "Shelves", mark=said)
                self.assertIs(front.is_private(one, listed), private)
        self.assertFalse(front.is_private(window("com.google.Chrome", mark=f"{start}Shelves"),
                                          listed), "no other browser has one there")

    def test_no_page_makes_an_ordinary_window_a_private_one(self):
        """Whatever it is called, also as a private window ends in some language: the browser puts
        the end of an ordinary window behind it. On a Mac Firefox puts nothing there."""
        for system, app, behind in (
                ("linux", "firefox", " \u2014 Mozilla Firefox"),
                ("windows", "firefox.exe", " \u2014 Work \u2014 Mozilla Firefox"),
                ("windows", "msedge.exe", f" - Profile 1 - {EDGE}"),
                ("windows", "chrome.exe", " - Google Chrome"),
                ("windows", "brave.exe", " - Brave"), ("windows", "opera.exe", " - Opera"),
                ("linux", "microsoft-edge", f" \u2013 Profil 1 \u2013 {EDGE}")):
            browsers = known(system)
            listed = {"apps": [], "titles": [], "private": browsers}
            self.assertGreater(len(browsers[app]["ends"]), 30)
            for end in browsers[app]["ends"]:
                for one in (window(app, end + behind), window(app, "x", mark=end + behind)):
                    self.assertFalse(front.is_private(one, listed), (app, end))
        listed = {"apps": [], "titles": [], "private": heard()}
        for app, behind in (("com.google.chrome", " - Google Chrome"),
                            ("com.microsoft.edgemac", " - Microsoft Edge"),
                            ("com.brave.browser", " - Brave")):
            self.assertGreater(len(heard()[app]["ends"]), 30)
            for end in heard()[app]["ends"]:
                self.assertFalse(front.is_private(window(app, end, mark=end + behind), listed),
                                 (app, end))

    def test_every_end_can_be_compared(self):
        """None is empty, which every title would end with, or has a mark for the direction of
        writing, which the rule takes out of the title alone."""
        for browsers in (*map(known, ("mac", "windows", "linux")), heard()):
            for app, one in browsers.items():
                self.assertEqual(app, app.lower())
                self.assertEqual(sorted(set(one["ends"])), sorted(one["ends"]))
                for end in (*one["ends"], *one.get("starts", ())):
                    # Those of Safari are the shortest, with four signs of Chinese and a comma.
                    self.assertGreater(len(end), 4 if app == "com.apple.safari" else 6, (app, end))
                    self.assertEqual(end, end.translate(front.DIRECTION))

    def test_each_system_has_the_browsers_whose_windows_tell_it(self):
        names = {system: [one["name"] for one in json.loads(FILE.read_text("utf-8"))["browsers"]
                          if system in one] for system in ("mac", "windows", "linux")}
        self.assertEqual(names, {
            "mac": ["Firefox"], "windows": ["Firefox", "Edge", "Chrome", "Brave", "Opera"],
            "linux": ["Firefox", "Edge"]})
        self.assertEqual(sorted(heard()), ["com.apple.safari", "com.brave.browser",
                                           "com.google.chrome", "com.microsoft.edgemac"])


class TheRule(unittest.TestCase):
    LISTED = {"apps": ["vault.exe"], "titles": [], "private": {
        "fox.exe": {"ends": [" - Fox (Private)"], "first": ["", "Fox"]}}}

    def undecided(self, *windows):
        return front.undecided(list(windows), SCREENS, self.LISTED)

    def test_a_list_without_browsers_leaves_no_private_window_out(self):
        """As the one of an older JobOS, or where the person wants them recorded."""
        one = window("fox.exe", "Shelves - Fox (Private)", new=True)
        for listed in ({"apps": [], "titles": []}, {"apps": [], "titles": [], "private": {}}):
            self.assertFalse(front.is_private(one, listed))
            self.assertFalse(front.undecided([one], SCREENS, listed))
            self.assertEqual(front.left_out([one], SCREENS, listed), [])

    def test_a_new_window_is_undecided_until_its_browser_has_said_something(self):
        for title, mark, waits in (("", "", True), ("Fox", "", True), ("Shelves - Fox", "", False),
                                   ("Shelves - Fox", None, True), ("Fox", None, True),
                                   ("Shelves - Fox (Private)", "", False)):
            with self.subTest(title=title, mark=mark):
                self.assertIs(self.undecided(window("Fox.exe", title, mark=mark, new=True)), waits)
                self.assertFalse(self.undecided(window("fox.exe", title, mark=mark)),
                                 "one that has been there for a while")
                self.assertFalse(self.undecided(window("vault.exe", title, mark=mark, new=True)),
                                 "one of another application")

    def test_nobody_waits_for_a_window_that_cannot_be_seen(self):
        one = window("fox.exe", new=True)
        for before, waits in ((window("editor"), False), (window("editor", solid=False), True),
                              (window("editor", box=(0, 0, 899, 600)), True)):
            self.assertIs(self.undecided(before, one), waits)
        self.assertFalse(self.undecided(window("fox.exe", box=(1920, 0, 9, 9), new=True)))

    def test_a_person_reads_why_a_window_is_left_out(self):
        private = window("fox.exe", "Shelves - Fox (Private)")
        for one, said in (
                (Window("fox.exe", "Fox", private.title, private.box, True, True), "Fox (private)"),
                (private, "fox.exe (private)"), (window("vault.exe"), "vault.exe"),
                (Window("vault.exe", "", "", private.box, True, True), "vault.exe")):
            self.assertEqual(front.called(one, self.LISTED), said)
        self.assertEqual(front.called(private, {**self.LISTED, "apps": ["fox.exe"]}), "fox.exe",
                         "every window of it is left out")


def pak(texts, *, wide=False, aliases=(), encoding=1):
    """A file of texts as a browser made from Chromium has them. `texts` has them by their numbers,
    and `aliases` further numbers with the number whose text they have too."""
    entry, head = ("<II", "<II") if wide else ("<HI", "<HH")
    words = [text.encode({1: "utf-8", 2: "utf-16-le"}[encoding]) for text in texts.values()]
    at = 8 + struct.calcsize(head) + struct.calcsize(entry) * (len(texts) + 1) \
        + struct.calcsize(head) * len(aliases)
    rows = []
    for number, word in zip((*texts, 0), (*words, b"")):
        rows.append(struct.pack(entry, number, at))
        at += len(word)
    rows += [struct.pack(head, number, list(texts).index(same)) for number, same in aliases]
    return struct.pack("<IBxxx", 5, encoding) + struct.pack(head, len(texts), len(aliases)) \
        + b"".join(rows + words)


BRAND = "-brand-full-name = Mozilla Firefox\n"
TITLES = """\
# a row that says something else
browser-main-private-window-title =
    {{ PLATFORM() ->
        [macos] {{ -brand-full-name }} \u2014 {0}
       *[other] {{ -brand-full-name }} {0}
    }}
browser-main-private-suffix-for-content = {0}
another-message = {{ -brand-full-name }}
"""
WITH_CASES = ("""\
-brand-full-name =
    { $case ->
        [gen] Mozilla Firefoxu
       *[nom] Mozilla Firefox
    }
    .case-status = with-cases
""", """\
browser-main-private-window-title =
    { PLATFORM() ->
        [macos]
            { -brand-full-name.case-status ->
                [with-cases] { -brand-full-name } \u2014 Soukrom\u011b
               *[no-cases] { -brand-full-name } \u2014 bez
            }
       *[other]
            { -brand-full-name.case-status ->
                [with-cases] Soukrom\u011b v { -brand-full-name(case: "gen") }
               *[no-cases] Soukrom\u011b \u2014 { -brand-full-name }
            }
    }
""")


class TheProgram(unittest.TestCase):
    """`helpers/private_windows.py`, with files that the tests write."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        there = importlib.util.spec_from_file_location("private_windows",
                                                       ROOT / "helpers" / "private_windows.py")
        self.program = importlib.util.module_from_spec(there)
        there.loader.exec_module(self.program)

    def packs(self, **languages):
        """The language packs of Firefox: for each the name of the browser and its messages."""
        place = self.root / "packs"
        place.mkdir(exist_ok=True)
        for language, (brand, titles) in languages.items():
            with zipfile.ZipFile(place / f"{language}.xpi", "w") as pack:
                pack.writestr(f"browser/localization/{language}/branding/brand.ftl", brand)
                pack.writestr(f"browser/localization/{language}/browser/browser.ftl", titles)
        return place

    def locales(self, name="locales", /, **languages):
        place = self.root / name
        place.mkdir(exist_ok=True)
        for language, data in languages.items():
            (place / f"{language.replace('_', '-')}.pak").write_bytes(data)
        return place

    def resources(self, name, /, **languages):
        """A directory of a Mac, with a directory in it for each language."""
        place = self.root / name
        for language, (file, data) in languages.items():
            (place / f"{language}.lproj").mkdir(parents=True)
            (place / f"{language}.lproj" / file).write_bytes(data)
        return place

    def safari(self, **languages):
        return self.resources("safari", **{
            language: ("Localizable.strings", plistlib.dumps(
                {"Open": "Open", **({"%@, Private Browsing": text} if text else {})}))
            for language, text in languages.items()})

    def test_safari_in_every_language_that_has_the_text(self):
        ends, starts = self.program.safari_marks(self.safari(
            en="%@, Private Browsing", he="\u200f%@, \u200f\u05e4\u05e8\u05d8\u05d9\u05ea",
            th="\u0e2a\u0e48\u0e27\u0e19\u0e15\u0e31\u0e27%[tt]@", es="%@ con", xx="", yy="Private",
            zz="%@"))
        self.assertEqual(ends, {", Private Browsing", ", \u05e4\u05e8\u05d8\u05d9\u05ea", " con"})
        self.assertEqual(starts, {"\u0e2a\u0e48\u0e27\u0e19\u0e15\u0e31\u0e27"})
        with self.assertRaisesRegex(ValueError, "no language there has the text"):
            self.program.safari_marks(self.root)

    def test_a_browser_that_is_made_from_chromium_on_a_mac(self):
        place = self.resources("mac", en=("locale.pak", pak({7: "$1 (P)", 9: "$1 - Brand"})),
                               de=("locale.pak", pak({7: "$1 (Privat)", 9: "$1 \u2013 Brand"})))
        self.assertEqual(self.program.chromium_ends(place, "$1 (P)", ["$1 - Brand"], False),
                         {" - Brand (P)", " \u2013 Brand (Privat)"})

    def test_firefox_in_every_language_that_has_the_messages(self):
        mac, other = self.program.firefox_ends([self.packs(
            en=(BRAND, TITLES.format("Private Browsing")), cs=WITH_CASES,
            he=(BRAND, TITLES.format("\u200fPrivate\u200e")),
            xx=(BRAND, "something-else = {0}\n"))])
        self.assertEqual(other, {"Mozilla Firefox Private Browsing", "Mozilla Firefox Private",
                                 "Soukrom\u011b v Mozilla Firefoxu"})
        self.assertEqual(mac, {
            "Mozilla Firefox \u2014 Private Browsing", " \u2014 Private Browsing",
            "Mozilla Firefox \u2014 Private", " \u2014 Private",
            "Mozilla Firefox \u2014 Soukrom\u011b"})

    def test_a_browser_that_is_made_from_chromium(self):
        """With numbers of 16 and of 32 bits, with a text that several numbers have, in both forms
        of letters, and with a language that lacks the texts."""
        english = {7: "$1 - [InPrivate]", 9: "$1 - Brand", 11: "$1 - Brand Beta", 12: "Open"}
        german = {8: "\u201e$1\u201c \u2013 [InPrivate]\n", 9: "$1 \u200f\u2013 Brand",
                  12: "\u00d6ffnen"}
        for wide in (False, True):
            with self.subTest(wide=wide):
                place = self.locales(
                    en_US=pak(english, wide=wide), xx=pak({12: "Open"}, wide=wide),
                    de=pak(german, wide=wide, aliases=((7, 8), (11, 9)), encoding=2))
                for name_last, ends in (
                        (True, {" - [InPrivate] - Brand", " - [InPrivate] - Brand Beta",
                                "\u201c \u2013 [InPrivate]\n \u2013 Brand"}),
                        (False, {" - Brand - [InPrivate]", " - Brand Beta - [InPrivate]",
                                 " \u2013 Brand\u201c \u2013 [InPrivate]"})):
                    self.assertEqual(self.program.chromium_ends(
                        place, "$1 - [InPrivate]", ["$1 - Brand", "$1 - Brand Beta"], name_last),
                        ends)

    def test_files_that_it_does_not_know_end_it(self):
        with self.assertRaisesRegex(ValueError, "no language pack there"):
            self.program.firefox_ends([self.packs()])
        for data, said in ((struct.pack("<IB", 4, 1) + bytes(20), "a form that this program"),
                           (pak({7: "$1"}, encoding=1).replace(b"\1\0\0\0", b"\7\0\0\0", 1),
                            "a form that this program"),
                           (pak({7: "$1"}) + b"", "is not there"),
                           (pak({7: "$1"})[:14] + b"\xff" * 12, "not where it should be")):
            with self.subTest(said), self.assertRaisesRegex(ValueError, said):
                self.program.chromium_ends(self.locales(en_US=data), "$1 (P)", ["$1 - B"], False)

    def test_the_file_is_as_the_program_writes_it(self):
        text = FILE.read_text("utf-8")
        held = json.loads(text)
        self.assertEqual(self.program.written(held["browsers"]), text)
        self.assertEqual((ROOT / held["anew"]).name, "private_windows.py")
        self.assertLessEqual(max(map(len, text.splitlines())), 100)
        self.assertNotIn("\u200b", text, "what nobody sees is written as its number")

    def test_the_whole_way(self):
        packs = self.packs(en=(BRAND, TITLES.format("Private Browsing")))
        words = ["private_windows.py", "--firefox", str(packs)]
        for name, texts in (
                ("edge", ("$1 - [InPrivate]", f"$1 - {EDGE}", f"$1 - {EDGE} Beta")),
                ("chrome", ("$1 (Incognito)", "$1 - Google Chrome", "$1 - Google Chrome Dev")),
                ("brave", ("$1 (Private)", "$1 - Brave", "$1 - Brave Nightly")),
                ("opera", ("$1 (Private)", "$1 - Opera"))):
            self.locales(name, en_US=pak(dict(enumerate(texts, 1)), wide=name == "edge"))
            words += [f"--{name}", str(self.root / name)]
        words += ["--edge-mac", str(self.resources("edge-mac", en=("locale.pak", pak(
            {1: "$1 (InPrivate)", 2: "$1 - Microsoft Edge"}, wide=True)))),
            "--safari", str(self.safari(en="%@, Private Browsing", th="Privat %@"))]
        out = io.TextIOWrapper(io.BytesIO(), encoding="ascii")
        with mock.patch.object(sys, "argv", words), contextlib.redirect_stdout(out):
            self.assertEqual(self.program.main(), 0)
        out.flush()
        browsers = json.loads(out.buffer.getvalue().decode("utf-8"))["browsers"]
        self.assertEqual([(one["name"], one["ends"]) for one in browsers], [
            ("Firefox", [";PrivateBrowsingAUMID", "Mozilla Firefox Private Browsing"]),
            ("Firefox", [" \u2014 Private Browsing", "Mozilla Firefox \u2014 Private Browsing"]),
            ("Edge", [f" - [InPrivate] - {EDGE}", f" - [InPrivate] - {EDGE} Beta"]),
            ("Chrome", [" - Google Chrome (Incognito)", " - Google Chrome Dev (Incognito)"]),
            ("Brave", [" - Brave (Private)", " - Brave Nightly (Private)"]),
            ("Opera", [" - Opera (Private)"]), ("Edge", [" - Microsoft Edge (InPrivate)"]),
            ("Safari", [", Private Browsing"])])
        self.assertEqual([one["starts"] for one in browsers if "starts" in one], [["Privat "]])
        self.assertEqual([(one.get("windows"), one.get("linux"), one.get("mac"))
                          for one in browsers],
                         [(["firefox.exe"], ["firefox", "firefox-esr", "firefox_firefox",
                                             "org.mozilla.firefox"], None),
                          (None, None, ["org.mozilla.firefox"]),
                          (["msedge.exe"], ["microsoft-edge", "com.microsoft.edge"], None),
                          *(([f"{name}.exe"], None, None) for name in ("chrome", "brave",
                                                                         "opera")),
                          (None, None, None), (None, None, None)])
        self.assertEqual([one.get("mac_asked") for one in browsers],
                         [None, None, None, ["com.google.chrome"], ["com.brave.browser"], None,
                          ["com.microsoft.edgemac"], ["com.apple.safari"]])


if __name__ == "__main__":
    unittest.main()
