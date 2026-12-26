"""The reader's one tab: which tab a pass takes, and when the page in it is ready."""

import unittest

from jobos.client.reader import browser, run, teams
from jobos.client.reader.browser import BrowserError
from tests.reader_run_support import ELSEWHERE, SIGN_IN, Chrome, Page, Site
from tests.test_reader_teams import A, B, Clock, chat

THERE = teams.ADDRESS
HOST = teams.HOSTS[0]
EMPTY = {"visibility": "hidden", "title": "A title of the page", "host": HOST, "rows": []}
"""What a look at the application's page gives before its list has come."""
ERROR_PAGE = "chromewebdata"
"""The host that the browser's own page for an error says it has."""


class WhereAnAddressLeads(unittest.TestCase):
    def test_the_applications_hosts_are_known_by_the_whole_name(self):
        self.assertEqual(teams.place(teams.ADDRESS), teams.APPLICATION)
        for host in teams.HOSTS:
            for address in (f"https://{host}/", f"https://{host}", f"https://{host}:443/v2/#a",
                            f"https://{host.upper()}/x?to=https://login.example.com/"):
                with self.subTest(address=address):
                    self.assertEqual(teams.place(address), teams.APPLICATION)

    def test_a_sign_in_is_known_by_how_the_name_of_its_host_begins(self):
        for address in (SIGN_IN, "https://login.example.com",
                        f"https://login.example.com/?to={teams.ADDRESS}"):
            with self.subTest(address=address):
                self.assertEqual(teams.place(address), teams.SIGN_IN_PAGE)

    def test_everything_else_is_elsewhere(self):
        for address in (ELSEWHERE, "", "about:blank", f"https://{HOST}.example.com/",
                        f"https://x{HOST}/", f"https://example.com/{HOST}/",
                        "https://example.com/login.example.com/", "https://xlogin.example.com/",
                        "chrome-error://chromewebdata/", "http://[::1", f"https://{HOST}@[/"):
            with self.subTest(address=address):
                self.assertEqual(teams.place(address), teams.ELSEWHERE)


class Care(unittest.TestCase):
    """A browser with a page of the application at its address, and a pass that is about to
    begin."""

    def setUp(self):
        self.clock = Clock()
        self.site = Site(self.clock, chat(A), chat(B))
        self.chrome = Chrome(self.site, self.clock)

    def ready(self):
        self.page = run.Page(self.chrome, clock=self.clock)
        return self.page.ready()

    def fails(self):
        """The code and the sentence with which the pass has no page."""
        with self.assertRaises(BrowserError) as caught:
            self.ready()
        self.assertNotIn("title of the page", caught.exception.message)
        return caught.exception.code, caught.exception.message

    def waited(self):
        """The seconds that went by while the page was waited for."""
        return self.clock.now - 500.0


class TheTab(Care):
    def test_a_tab_at_the_application_is_the_readers(self):
        for host in teams.HOSTS:
            with self.subTest(host=host):
                self.chrome = Chrome(clock=self.clock)
                self.chrome.put(ELSEWHERE, Page("portal.example.com"))
                own = self.chrome.put(f"https://{host}/v2/", self.site)
                self.assertEqual(self.ready(), self.site.rows())
                self.assertEqual(self.page.tab, own)
                self.assertEqual(self.chrome.asked(), [("tabs",), ("list", "t2")])

    def test_without_a_tab_one_is_opened_with_the_application(self):
        self.assertEqual(self.ready(), self.site.rows())
        self.assertEqual(self.chrome.asked(), [("tabs",), ("open", THERE), ("list", "t1")])
        self.assertEqual(self.page.tab.id, "t1")

    def test_a_tab_that_shows_nothing_gets_the_application(self):
        for address in ("about:blank", ""):
            with self.subTest(address=address):
                self.chrome = Chrome(self.site, self.clock)
                self.chrome.put(address, Page(""))
                self.assertEqual(self.ready(), self.site.rows())
                self.assertEqual(self.chrome.asked(), [
                    ("tabs",), ("hidden", "t1"), ("load", "t1", THERE), ("list", "t1")])
                self.assertEqual(self.page.tab.id, "t1")

    def test_an_empty_tab_that_the_person_looks_at_gets_nothing(self):
        self.chrome.put("about:blank", Page("", visibility="visible"))
        self.assertEqual(self.fails()[0], "shown")
        self.assertEqual(self.chrome.asked(), [("tabs",), ("hidden", "t1")])

    def test_a_tab_with_another_page_is_left_as_it_is(self):
        self.chrome.put(ELSEWHERE, Page("portal.example.com"))
        self.ready()
        self.assertEqual(self.chrome.asked(), [("tabs",), ("open", THERE), ("list", "t2")])
        self.assertEqual(self.chrome.shown(), [("t1", ELSEWHERE), ("t2", THERE)])

    def test_an_unloaded_tab_gives_way_to_a_new_one(self):
        """Loaded again it would run scripts, draw no frame and take no click. A script would
        load it, so it is closed without a question."""
        for beside in ((), ("about:blank",)):
            with self.subTest(beside=beside):
                self.chrome = Chrome(self.site, self.clock)
                self.chrome.put(THERE, Page(HOST), loaded=False)
                for address in beside:
                    self.chrome.put(address, Page(""))
                self.ready()
                self.assertEqual(self.chrome.of("open"), [("open", THERE)])
                self.assertEqual(self.chrome.of("load"), [])
                self.assertNotIn(("hidden", "t1"), self.chrome.asked())
                self.assertEqual(self.chrome.shown(), [(self.page.tab.id, THERE)])

    def test_it_does_beside_a_sign_in_as_well(self):
        """The person has signed in since, in the tab at the application."""
        self.chrome.put(SIGN_IN, Page("login.example.com"))
        self.chrome.put(THERE, Page(HOST), loaded=False)
        self.ready()
        self.assertEqual(self.chrome.shown(), [("t1", SIGN_IN), ("t3", THERE)])

    def test_a_loaded_tab_is_taken_before_an_unloaded_one(self):
        self.chrome.put(THERE, Page(HOST), loaded=False)
        self.chrome.put(THERE, self.site)
        self.ready()
        self.assertEqual(self.page.tab.id, "t2")
        self.assertEqual(self.chrome.of("open"), [])
        self.assertEqual(self.chrome.shown(), [("t2", THERE)])

    def test_an_unloaded_empty_tab_gets_nothing_loaded(self):
        self.chrome.put("about:blank", Page(""), loaded=False)
        self.ready()
        self.assertEqual(self.chrome.of("load"), [])
        self.assertEqual(self.chrome.shown(), [("t2", THERE)])


class TheOtherTabs(Care):
    def test_every_other_tab_with_the_application_or_nothing_is_closed(self):
        """A fault that makes a tab each pass would otherwise fill the person's browser."""
        for address in (THERE, "about:blank", ELSEWHERE, "", f"https://{teams.HOSTS[1]}/"):
            self.chrome.put(address, self.site if address == THERE else Page(""))
        self.ready()
        self.assertEqual(self.page.tab.id, "t1")
        self.assertEqual(sorted(self.chrome.of("close")),
                         [("close", "t2"), ("close", "t4"), ("close", "t5")])
        self.assertEqual(self.chrome.shown(), [("t1", THERE), ("t3", ELSEWHERE)])

    def test_a_tab_at_a_sign_in_stays_beside_the_application(self):
        self.chrome.put(SIGN_IN, Page("login.example.com"))
        self.chrome.put(THERE, self.site)
        self.ready()
        self.assertEqual(self.chrome.asked(), [("tabs",), ("list", "t2")])

    def test_one_that_the_person_looks_at_is_not_closed(self):
        self.chrome.put(THERE, self.site)
        self.chrome.put(THERE, Page(HOST, visibility="visible"))
        self.chrome.put(THERE, Page(HOST))
        self.ready()
        self.assertEqual(self.chrome.of("close"), [("close", "t3")])

    def test_one_that_cannot_say_whether_it_is_shown_is_not_closed(self):
        self.chrome.put(THERE, self.site)
        self.chrome.put(THERE, Page(HOST, fault=browser.script_error(), dead=True))
        self.assertEqual(self.ready(), self.site.rows())
        self.assertEqual(self.chrome.of("close"), [])

    def test_one_that_cannot_be_closed_does_not_end_the_pass(self):
        self.chrome.put(THERE, self.site)
        self.chrome.put(THERE, Page(HOST))
        self.chrome.when["close", 1] = lambda: self.chrome.closes("t2")
        self.assertEqual(self.ready(), self.site.rows())
        self.assertEqual(self.page.tab.id, "t1")


class TheSignIn(Care):
    def test_a_tab_at_a_sign_in_is_left_for_the_person(self):
        """A new tab would end at the same page."""
        self.chrome.put("about:blank", Page(""))
        self.chrome.put(SIGN_IN, Page("login.example.com"))
        code, sentence = self.fails()
        self.assertEqual(code, "signed_out")
        self.assertIn("sign-in", sentence)
        self.assertIn(f"group {browser.GROUP}", sentence)
        self.assertEqual(self.chrome.asked(), [("tabs",)])

    def test_a_page_that_has_gone_on_to_a_sign_in_is_left_for_the_person(self):
        """The list of tabs still had the application's address."""
        self.chrome.put(THERE, Page("login.example.com"))
        code, sentence = self.fails()
        self.assertEqual(code, "signed_out")
        self.assertIn(f"group {browser.GROUP}", sentence)
        self.assertEqual(self.chrome.asked(), [("tabs",), ("list", "t1")])
        self.assertEqual(self.chrome.shown(), [("t1", THERE)])


class ThePage(Care):
    def test_a_page_that_is_shown_is_left_alone(self):
        fault = browser.script_error("TypeError")
        for kind, page in (("the application", Site(self.clock, chat(A))),
                           ("no list", Page(HOST)), ("a broken list", Page(HOST, fault=fault)),
                           ("an error", Page(ERROR_PAGE)), ("a sign-in", Page("login.example.com")),
                           ("another state", Site(self.clock, chat(A)))):
            page.visibility = "prerender" if kind == "another state" else "visible"
            with self.subTest(kind=kind):
                self.chrome = Chrome(self.site, self.clock)
                self.chrome.put(THERE, page)
                code, sentence = self.fails()
                self.assertEqual(code, "shown")
                self.assertIn("reader's tab", sentence)
                self.assertLessEqual({call[0] for call in self.chrome.asked()},
                                     {"tabs", "list", "hidden"})

    def test_a_page_whose_script_fails_is_loaded_again(self):
        for code in ("script", "failed", "deadline"):
            for dead in (False, True):
                with self.subTest(code=code, dead=dead):
                    self.chrome = Chrome(self.site, self.clock)
                    self.chrome.put(THERE, Page(HOST, fault=BrowserError(code, "No."),
                                                dead=dead))
                    self.assertEqual(self.ready(), self.site.rows())
                    self.assertEqual(self.chrome.asked(), [
                        ("tabs",), ("list", "t1"), ("hidden", "t1"), ("load", "t1", THERE),
                        ("list", "t1")])

    def test_it_is_loaded_again_once_a_pass(self):
        broken = Page(HOST, fault=browser.script_error("TypeError"))
        self.chrome = Chrome(broken, self.clock)
        self.chrome.put(THERE, broken)
        code, sentence = self.fails()
        self.assertEqual((code, sentence), ("script", broken.fault.message))
        self.assertEqual(self.chrome.of("load"), [("load", "t1", THERE)])
        self.assertEqual(self.chrome.shown(), [("t1", THERE)],
                         "a script that fails by itself would fail in a new tab as well")

    def stuck(self, code="failed"):
        """A page in which the browser's tool can do nothing, whatever is loaded."""
        return Page(HOST, fault=BrowserError(code, "No."), dead=True)

    def test_a_tab_that_the_tool_cannot_get_into_makes_room_for_a_new_one(self):
        """The browser can keep its tool out of one tab for hours, through every load, as it
        does where another extension has a frame in the page."""
        for code in ("failed", "deadline"):
            with self.subTest(code=code):
                self.chrome = Chrome(self.stuck(code), self.clock)
                self.chrome.put(THERE, self.stuck(code))
                self.assertEqual(self.fails(), (code, "No."))
                self.assertEqual(self.chrome.of("load"), [("load", "t1", THERE)])
                self.assertEqual(self.chrome.shown(), [])
                self.chrome.leads = lambda url: self.site
                self.assertEqual(self.ready(), self.site.rows())
                self.assertEqual(self.chrome.shown(), [("t2", THERE)])

    def test_a_tab_that_this_pass_has_opened_is_given_its_time(self):
        """On a slow computer the application answers no script while it starts. It goes on
        starting until the next pass, and would begin anew in another tab."""
        self.chrome = Chrome(self.stuck("deadline"), self.clock)
        self.assertEqual(self.fails()[0], "deadline")
        self.assertEqual(self.chrome.shown(), [("t1", THERE)])
        self.chrome.pages["t1"] = self.site
        self.assertEqual(self.ready(), self.site.rows())
        self.assertEqual(len(self.chrome.of("open")), 1)

    def test_a_tab_that_the_person_has_come_to_is_not_given_up(self):
        page = Page(HOST, fault=BrowserError("failed", "No."))
        self.chrome = Chrome(page, self.clock)
        self.chrome.put(THERE, page)
        self.chrome.when["evaluate", 4] = lambda: setattr(page, "visibility", "visible")
        self.assertEqual(self.fails()[0], "shown")
        self.assertEqual(self.chrome.of("close"), [])

    def test_a_tab_that_cannot_be_given_up_does_not_hide_why(self):
        self.chrome = Chrome(self.stuck(), self.clock)
        self.chrome.put(THERE, self.stuck())
        self.chrome.when["close", 1] = lambda: self.chrome.closes("t1")
        self.assertEqual(self.fails(), ("failed", "No."))

    def test_a_browser_that_does_not_answer_is_no_fault_of_the_page(self):
        for code in ("not_connected", "not_installed", "too_old", "refused"):
            with self.subTest(code=code):
                self.chrome = Chrome(self.site, self.clock)
                self.chrome.put(THERE, Page(HOST, fault=BrowserError(code, "No.")))
                self.assertEqual(self.fails(), (code, "No."))
                self.assertEqual(self.chrome.of("load"), [])

    def test_a_browser_that_goes_before_the_page_is_loaded_again_is_told(self):
        self.chrome.put(THERE, Page(HOST, fault=browser.script_error()))
        gone = BrowserError("not_connected", browser.CLOSED)
        self.chrome.when["evaluate", 2] = lambda: self.chrome.pages.update(
            t1=Page(HOST, fault=gone, dead=True))
        self.assertEqual(self.fails(), ("not_connected", browser.CLOSED))
        self.assertEqual(self.chrome.of("load"), [])

    def test_a_page_that_did_not_load_is_loaded_again(self):
        """Its tab has the application's address, and shows the browser's page for an error."""
        self.chrome.put(THERE, Page(ERROR_PAGE))
        self.assertEqual(self.ready(), self.site.rows())
        self.assertEqual(self.chrome.of("load"), [("load", "t1", THERE)])
        self.assertEqual(self.waited(), 0)

    def test_an_address_that_leads_elsewhere_leaves_no_tab_behind(self):
        """The tab would stand at another page then, which the next pass leaves as it is, to
        open one more: a tab every minute in the person's browser."""
        self.chrome = Chrome(Page("portal.example.com"), self.clock)
        code, sentence = self.fails()
        self.assertEqual(code, "not_ready")
        self.assertIn("another page", sentence)
        self.assertNotIn("portal", sentence)
        self.assertEqual(self.chrome.asked(), [
            ("tabs",), ("open", THERE), ("list", "t1"), ("hidden", "t1"),
            ("load", "t1", THERE), ("list", "t1"), ("hidden", "t1"), ("close", "t1")])
        self.assertEqual(self.chrome.shown(), [])

    def test_a_tab_that_cannot_be_closed_then_does_not_hide_why(self):
        self.chrome = Chrome(Page("portal.example.com"), self.clock)
        self.chrome.when["close", 1] = lambda: self.chrome.closes("t1")
        self.assertEqual(self.fails()[0], "not_ready")


class TheList(Care):
    def test_a_list_without_rows_is_looked_at_every_second(self):
        self.chrome.put(THERE, self.site)
        self.site.answers["list"] = [EMPTY] * 5
        self.assertEqual(self.ready(), self.site.rows())
        self.assertEqual(self.clock.slept, [1.0] * 5)
        self.assertEqual(self.chrome.of("load"), [])

    def test_a_list_that_stays_empty_is_loaded_again_once(self):
        self.chrome = Chrome(Page(HOST), self.clock)
        self.chrome.put(THERE, Page(HOST))
        code, sentence = self.fails()
        self.assertEqual(code, "not_ready")
        self.assertIn("40 seconds", sentence)
        self.assertEqual(self.chrome.of("load"), [("load", "t1", THERE)])
        self.assertEqual([call[0] for call in self.chrome.asked()].index("load"),
                         len(["tabs"] + ["list"] * 9 + ["hidden"]))
        self.assertEqual(self.waited(), 40.0)
        self.assertEqual(self.chrome.shown(), [("t1", THERE)], "it may still be starting")

    def test_what_was_waited_is_said_as_it_was(self):
        """A frame that does not come is given up after 25 seconds. Two of them and the two
        pauses before them lie between the first look and the last."""
        self.chrome.put(THERE, self.site)
        self.site.answers["list"] = [EMPTY] * 3
        self.site.costs["frame"] = 25.0
        self.assertIn("52 seconds", self.fails()[1])

    def test_an_application_that_this_pass_has_loaded_is_given_its_time(self):
        """It is still starting, and would begin anew."""
        for tabs in ((), ("about:blank",)):
            with self.subTest(tabs=tabs):
                self.clock = Clock()
                self.site = Site(self.clock, chat(A))
                self.site.answers["list"] = [EMPTY] * 39
                self.chrome = Chrome(self.site, self.clock)
                for address in tabs:
                    self.chrome.put(address, Page(""))
                self.assertEqual(self.ready(), self.site.rows())
                self.assertEqual(self.waited(), 39.0)
                self.assertEqual(len(self.chrome.of("load")) + len(self.chrome.of("open")), 1)

    def test_a_page_that_was_loaded_again_already_is_not_for_an_empty_list(self):
        self.chrome = Chrome(Page(HOST), self.clock)
        self.chrome.put(THERE, Page(ERROR_PAGE))
        self.assertEqual(self.fails()[0], "not_ready")
        self.assertEqual(len(self.chrome.of("load")), 1)

    def test_what_the_last_look_gave_is_kept_for_a_check_of_the_page(self):
        self.chrome.put(THERE, Page(HOST))
        self.site.answers["list"] = [EMPTY] * 99
        self.fails()
        self.assertEqual(self.page.seen, EMPTY)
        self.chrome = Chrome(self.site, self.clock)
        self.chrome.put(SIGN_IN, Page("login.example.com"))
        self.fails()
        self.assertIsNone(self.page.seen)


class ATabThatIsGone(Care):
    def test_a_browser_that_was_started_again_costs_a_new_tab(self):
        """The tab held is `replaced` then."""
        self.chrome.put(THERE, self.site)
        self.chrome.when["frame", 1] = self.chrome.restarts
        self.assertEqual(self.ready(), self.site.rows())
        self.assertEqual(self.chrome.asked(), [
            ("tabs",), ("tabs",), ("hidden", "t2"), ("load", "t2", THERE), ("list", "t2")])

    def test_a_tab_that_was_unloaded_meanwhile_costs_a_new_one(self):
        self.chrome.put(THERE, self.site)
        self.chrome.when["frame", 1] = lambda: self.chrome.unloads("t1")
        self.ready()
        self.assertEqual(self.chrome.shown(), [("t3", THERE)])

    def test_a_tab_that_was_unloaded_once_is_not_taken_again(self):
        """The list calls it loaded since the person has looked at it, and it draws no frame.
        Taken again, it would fail this pass and every later one."""
        self.chrome.put(THERE, self.site, loaded=False)
        self.chrome.wakes("t1")
        self.assertEqual(self.ready(), self.site.rows())
        self.assertEqual(self.chrome.asked(), [
            ("tabs",), ("tabs",), ("open", THERE), ("hidden", "t1"), ("close", "t1"),
            ("list", "t2")])

    def test_neither_does_an_empty_tab_that_was_unloaded_once_get_the_application_again(self):
        self.chrome.put("about:blank", Page(""), loaded=False)
        self.chrome.wakes("t1")
        self.assertEqual(self.ready(), self.site.rows())
        self.assertEqual(self.chrome.shown(), [("t2", THERE)])

    def test_the_tabs_are_gone_through_again_once_a_pass(self):
        self.chrome.put(THERE, self.site)
        self.chrome.when["frame", 1] = self.chrome.restarts
        self.chrome.when["frame", 2] = self.chrome.restarts
        self.assertEqual(self.fails()[0], "replaced")
        self.assertEqual(len(self.chrome.of("tabs")), 2)

    def test_an_empty_tab_that_goes_before_it_is_loaded_costs_a_new_one(self):
        self.chrome.put("about:blank", Page(""))
        self.chrome.when["evaluate", 1] = lambda: self.chrome.unloads("t1")
        self.ready()
        self.assertEqual(self.chrome.shown(), [("t3", THERE)])

    def test_the_application_is_loaded_again_once_whatever_becomes_of_its_tab(self):
        """The second tab is one that the browser had, so it may be loaded again as well."""
        broken = Page(HOST, fault=browser.script_error())
        self.chrome = Chrome(broken, self.clock)
        self.chrome.put(THERE, broken)

        def swapped():
            self.chrome.restarts()
            self.chrome.put(THERE, broken)
        self.chrome.when["frame", 2] = swapped
        self.assertEqual(self.fails()[0], "script")
        self.assertEqual(len(self.chrome.of("load")), 1)

    def test_a_tab_that_the_person_has_closed_does_not_come_back_in_the_same_pass(self):
        self.chrome.put(THERE, self.site)
        self.chrome.when["frame", 1] = lambda: self.chrome.closes("t1")
        self.assertEqual(self.fails()[0], "closed")
        self.assertEqual(self.chrome.of("open"), [])
        self.assertEqual(len(self.chrome.of("tabs")), 1)


if __name__ == "__main__":
    unittest.main()
