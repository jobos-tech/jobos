"""JobOS's own page among the places that a search finds. The page is recorded like every window,
and the word that somebody looks for stands in its field. So the places that show it come behind all
others, in every answer to a question and in all of its answers together."""

import re
import unittest
from importlib import resources
from unittest import mock

from jobos.server import front, text_search
from tests import test_text_api, test_text_cli
from tests.front_case import MAIL, NOTES, OUT, SHEET
from tests.test_front_search import Case
from tests.test_text_search_next import Pages
from tests.text_search_case import P, T0

SEARCH = ("firefox", "Firefox", "JobOS: Acme Ltd, Search \u2014 Mozilla Firefox")
WEB = ("firefox", "Firefox", "JobOS: a record of your work \u2014 Mozilla Firefox")


def read(name):
    return resources.files("jobos.server").joinpath("pagefiles", name).read_text(encoding="utf-8")


class WhichWindowItIs(unittest.TestCase):
    def own(self, title, app="firefox", name="Firefox", jobs=("Acme Ltd", "globex")):
        return front.of_the_page(jobs)({"app": app, "name": name, "title": title})

    def test_every_title_of_the_page_is_known(self):
        """The one before the sign-in, and those that the page's scripts write."""
        [signed_out] = re.findall("<title>(.*?)</title>", read("index.html"))
        self.assertTrue(self.own(signed_out))
        written = [one for name in ("page.js", "timeline.js")
                   for one in re.findall(r"document\.title = (.*?);", read(name))]
        self.assertEqual(written, ['"JobOS: " + name',
                                   '"JobOS: " + page.job().name + ", " + day'])
        self.assertIn('const name = named(state.job).name + ", " + text;', read("page.js"))
        for title in ("JobOS: Acme Ltd, Search", "JobOS: globex, Last 12 hours",
                      "JobOS: Acme Ltd, 2026-03-14 - Google Chrome",
                      "JobOS: Acme Ltd, Timeline - Audio playing - Google Chrome"):
            self.assertTrue(self.own(title), title)

    def test_no_other_page_is_taken_for_it(self):
        for title in (None, "", "JobOS", "JobOS: a record of your work", "JobOS: Search",
                      "GitHub - jobos-tech/jobos: Acme Ltd, Search", "Acme Ltd, Search",
                      "Search - JobOS: Acme Ltd, Search", "JobOS: Acme Ltd | Forum",
                      "JobOS: another job, Search", "jobos: acme ltd, search"):
            self.assertFalse(self.own(title), title)
        self.assertFalse(self.own("JobOS: Acme Ltd, Search", jobs=()))

    def test_it_is_shown_by_a_browser(self):
        """By what the systems call it, or by its name."""
        for app, name in (("Google-chrome", "Google Chrome"), ("chrome.exe", "Google Chrome"),
                          ("com.google.Chrome", "Google Chrome"), ("chromium", "Chromium"),
                          ("firefox_firefox.desktop", "Firefox"), ("msedge.exe", "Microsoft Edge"),
                          ("com.microsoft.edgemac", "Microsoft Edge"), ("x", "Brave Browser"),
                          ("com.apple.Safari", "Safari"), ("vivaldi-stable", "Vivaldi"),
                          ("google-chrome.desktop", "Web"), ("firefox.exe", "")):
            self.assertTrue(self.own("JobOS: Acme Ltd, Search", app, name), app)
        for app, name in (("editor", "Text Editor"), ("org.gnome.Ptyxis", "Terminal"),
                          (None, None)):
            self.assertFalse(self.own("JobOS: Acme Ltd, Search", app, name), app)


class BehindAllOthers(Case, Pages):
    def kinds(self, answer):
        return [(round(place["from"] - T0), place["own"]) for place in answer["places"]]

    def test_the_page_that_was_searched_last_comes_behind_an_older_place(self):
        self.shown(T0, (0, "north shelves"), (60, "-"), (120, "shelves"), ended=T0 + 300)
        self.noted((0, SHEET), (119, SEARCH), end=300)
        self.assertEqual(self.kinds(self.search("shelves")), [(0, False), (120, True)])
        self.assertEqual(self.found("shelves"), [(0, 60), (120, 300)])
        self.assertEqual(self.search("shelves")["next"], None)

    def test_a_place_ends_where_the_page_comes_to_the_front(self):
        self.shown(T0, *((at, "shelves") for at in range(0, 300, 60)), ended=T0 + 300)
        self.noted((0, SHEET), (110, SEARCH), (170, NOTES), end=300)
        self.assertEqual(self.found("shelves"), [(180, 300), (0, 120), (120, 180)])

    def test_another_page_and_a_time_without_a_log_keep_their_places(self):
        self.shown(T0, (0, "shelves"), (60, "-"), (120, "shelves"), ended=T0 + 300)
        self.assertEqual(self.kinds(self.search("shelves")), [(120, False), (0, False)])
        for window in (WEB, OUT, ("firefox", "Firefox", None)):
            self.noted((0, SHEET), (119, window), end=300)
            self.assertEqual(self.kinds(self.search("shelves")), [(120, False), (0, False)])

    def test_it_comes_behind_the_places_of_another_computer(self):
        other = self.paired("laptop")
        self.shown(T0, (0, "shelves"), ended=T0 + 60, client=other)
        self.shown(T0 + P, (0, "shelves"), ended=T0 + P + 60)
        self.noted((P, SEARCH), end=P + 60)
        self.assertEqual([place["client"] for place in self.places("shelves")],
                         [other.id, self.studio.id])

    def test_all_answers_together_have_it_behind_every_other_place(self):
        """However many places an answer has, and none is given twice or left out."""
        windows = []
        for number in range(12):
            at = number * 20
            self.shown(T0 + number * P, (0, f"one {number}"), (100, "-"), (200, f"one {number}"),
                       ended=T0 + (number + 1) * P)
            windows += [(number * P, SEARCH if number % 3 == 2 else MAIL),
                        (number * P + 150, SEARCH if number % 4 else SHEET)]
        self.noted(*windows, end=12 * P)
        whole = self.search("one", limit=100)
        self.assertEqual(whole["next"], None)
        own = [place["own"] for place in whole["places"]]
        self.assertEqual(own, sorted(own))
        self.assertEqual((len(own), sum(own)), (19, 10))
        for limit in (1, 2, 5, 8, 9, 10, 18, 19):
            with self.subTest(limit=limit):
                pages = self.pages("one", limit)
                self.assertEqual([place for page in pages for place in page], whole["places"])
                self.assertEqual({len(page) for page in pages[:-1]} - {limit}, set())

    def test_a_word_that_stood_on_the_page_alone_is_found_there(self):
        """As one that nothing was found for: only the field of the search has it."""
        self.shown(T0, (0, "one"), (60, "-"), (120, "one"), (180, "-"), (240, "one"),
                   ended=T0 + 300)
        self.noted((0, SEARCH), end=300)
        whole = self.search("one")
        self.assertEqual(self.kinds(whole), [(240, True), (120, True), (0, True)])
        self.assertEqual(whole["next"], None)
        for limit in (1, 2, 3):
            with self.subTest(limit=limit):
                self.assertEqual([place for page in self.pages("one", limit) for place in page],
                                 whole["places"])

    def test_a_search_within_an_application_has_it_behind_the_others_too(self):
        self.shown(T0, (0, "one"), (60, "one"), (120, "one"), ended=T0 + 180)
        self.noted((0, WEB), (59, SEARCH), (119, MAIL), end=180)
        self.assertEqual(self.found("one", app="firefox"), [(0, 60), (60, 119)])

    def test_a_search_from_the_newest_on_goes_through_the_records_once(self):
        """What it meets of the page on its way it keeps for behind the others. One that goes on
        from an earlier answer began behind the newest of them, so it goes again where it has given
        all others."""
        self.shown(T0, (0, "one"), (60, "-"), (120, "one"), (180, "-"), (240, "one"),
                   ended=T0 + 300)
        for window in (MAIL, SEARCH):
            self.noted((0, SHEET), (239, window), end=300)
            goes_on = self.search("one", limit=1)["next"]
            for limit, after, times in ((20, None, 1), (1, None, 1), (20, goes_on, 2)):
                with self.subTest(window=window[1], limit=limit, after=after), mock.patch.object(
                        self.texts, "window", wraps=self.texts.window) as gone_through:
                    self.search("one", limit=limit, after=after)
                    self.assertEqual(gone_through.call_count, times)

    def test_the_word_that_goes_on_is_one_of_an_answer(self):
        for after in ("own,", "own:1", "c_0:1,own", "own,own", "OWN", ",c_0:1"):
            with self.subTest(after=after), self.assertRaises(text_search.TextError):
                self.search("one", after=after)
        self.assertEqual(self.search("one", after="own"), {"places": [], "next": None})


class TheCommand(test_text_cli.CommandCase):
    def test_it_says_of_each_such_place_that_it_is_the_page_itself(self):
        self.shown(T0, (0, "north shelves"), (60, "-"), (120, "shelves"), ended=T0 + 300)
        self.store.front.take(self.studio.id, [front.Stretch(
            T0, T0 + 300, [(T0, *SHEET), (T0 + 119, *SEARCH)])])
        whole = self.printed("search", "acme", "shelves")
        said = [one for one in whole if "  studio  " in one]
        self.assertEqual([one.endswith("  (itself)") for one in said], [False, True])
        self.assertIn("JobOS: Acme Ltd, Search", said[1])
        self.assertIn('"shelves" stood on the screen 2 times, the newest first, JobOS\'s own page '
                      'last:', whole)

    def test_the_order_is_told_only_where_both_kinds_are_there(self):
        self.shown(T0, (0, "shelves"), (60, "-"), (120, "shelves"), (180, "-"), (240, "shelves"),
                   ended=T0 + 300)
        for turns, told in (([(T0, *SEARCH)], ""),
                            ([(T0, *SHEET)], ""),
                            ([(T0, *SHEET), (T0 + 119, *SEARCH)], ", JobOS's own page last")):
            self.store.front.take(self.studio.id, [front.Stretch(T0, T0 + 300, turns)])
            with self.subTest(turns=len(turns), told=told):
                self.assertIn(f'"shelves" stood on the screen 3 times, the newest first{told}:',
                              self.printed("search", "acme", "shelves"))
        self.assertIn('"shelves" stood on the screen more than 2 times. The newest 2, '
                      "JobOS's own page last:",
                      self.printed("search", "acme", "shelves", "--limit", "2"))


if __name__ == "__main__":
    unittest.main()
