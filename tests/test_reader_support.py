"""The stand-in browser that the tests of the reader are written against."""

import inspect
import unittest

from jobos.client.reader import browser
from jobos.client.reader.browser import Browser, BrowserError, Tab
from tests.reader_support import StandIn

METHODS = ("tabs", "open", "close", "load", "evaluate", "frame", "click", "key", "end")


def code_of(action, *arguments, **named):
    """The code of the `BrowserError` that `action` raises."""
    try:
        action(*arguments, **named)
    except BrowserError as error:
        return error.code
    raise AssertionError("no BrowserError was raised")


class Interface(unittest.TestCase):
    def test_it_has_the_interfaces_methods_with_the_interfaces_arguments(self):
        for name in METHODS:
            with self.subTest(method=name):
                self.assertEqual(inspect.signature(getattr(StandIn, name)),
                                 inspect.signature(getattr(Browser, name)))

    def test_it_starts_without_a_deadline_and_with_nothing_counted(self):
        stand_in = StandIn()
        self.assertIsNone(stand_in.deadline)
        self.assertEqual(stand_in.frames, browser.new_frames())
        self.assertEqual(stand_in.tabs(), [])


class TabsOfATest(unittest.TestCase):
    def setUp(self):
        self.chat = Tab("t1", "https://chat.example.com/", "Chat", True)
        self.asleep = Tab("t2", "https://mail.example.com/", "Mail", False)
        self.browser = StandIn([self.chat, self.asleep])

    def test_the_tabs_a_test_gives_are_the_tabs_it_has(self):
        self.assertEqual(self.browser.tabs(), [self.chat, self.asleep])
        self.browser.tabs().clear()
        self.assertEqual(len(self.browser.tabs()), 2, "its list is its own")

    def test_a_tab_is_opened_loaded_and_closed(self):
        new = self.browser.open("https://example.com/a")
        self.assertEqual(new, Tab("t3", "https://example.com/a", "", True))
        self.assertEqual(self.browser.tabs(), [self.chat, self.asleep, new])

        self.browser.load(self.asleep, "https://example.com/b")
        self.assertEqual(self.browser.tabs()[1], Tab("t2", "https://example.com/b", "", True))

        self.browser.close(self.chat)
        self.assertEqual([tab.id for tab in self.browser.tabs()], ["t2", "t3"])
        self.assertEqual(self.browser.open("about:blank").id, "t4", "a name is not used twice")

    def test_only_addresses_a_browser_would_load_are_taken(self):
        self.assertEqual(code_of(self.browser.open, "file:///etc/passwd"), "failed")
        self.assertEqual(code_of(self.browser.load, self.chat, "javascript:alert(1)"), "failed")
        self.assertEqual(self.browser.tabs(), [self.chat, self.asleep])

    def test_a_tab_that_is_not_its_own_is_refused(self):
        stranger = Tab("t9", "https://example.com/", "", True)
        for action, arguments in ((self.browser.close, ()),
                                  (self.browser.load, ("https://example.com/",)),
                                  (self.browser.evaluate, ("() => 1",)),
                                  (self.browser.frame, ()),
                                  (self.browser.click, ("#send",)),
                                  (self.browser.key, ("Escape",))):
            with self.subTest(action=action.__name__):
                self.assertEqual(code_of(action, stranger, *arguments), "refused")
        self.browser.close(self.chat)
        self.assertEqual(code_of(self.browser.frame, self.chat), "refused")

    def test_a_test_can_have_a_tab_refused_as_one_the_person_took_away(self):
        self.browser.refused.add("t1")
        self.assertEqual(code_of(self.browser.evaluate, self.chat, "() => 1"), "refused")
        self.assertEqual(code_of(self.browser.click, self.chat, "#send"), "refused")
        self.assertEqual(self.browser.frame(self.asleep), 0.0)

    def test_ending_closes_every_tab(self):
        self.browser.end()
        self.assertEqual(self.browser.tabs(), [])
        self.assertEqual(code_of(self.browser.frame, self.chat), "refused")


class Scripts(unittest.TestCase):
    def setUp(self):
        self.tab = Tab("t1", "https://chat.example.com/", "Chat", True)

    def test_the_tests_function_answers_for_the_page(self):
        seen = []

        def answer(script, argument):
            seen.append((script, argument))
            return {"rows": (1, 2), "of": argument["chat"]}

        stand_in = StandIn([self.tab], answer)
        value = stand_in.evaluate(self.tab, "(a) => rows(a)", {"chat": "19:abc", "last": (7, 8)})
        # What goes in and what comes out are JSON values, as with a real page.
        self.assertEqual(seen, [("(a) => rows(a)", {"chat": "19:abc", "last": [7, 8]})])
        self.assertEqual(value, {"rows": [1, 2], "of": "19:abc"})
        self.assertIsNone(StandIn([self.tab], lambda script, argument: argument).evaluate(
            self.tab, "(a) => a"))

    def test_without_a_function_a_script_gives_nothing(self):
        self.assertIsNone(StandIn([self.tab]).evaluate(self.tab, "() => 1"))

    def test_a_lone_surrogate_in_the_answer_is_replaced(self):
        stand_in = StandIn([self.tab], lambda script, argument: ["cut \ud83d"])
        self.assertEqual(stand_in.evaluate(self.tab, "() => rows()"), ["cut \ufffd"])

    def test_an_exception_as_the_answer_is_an_exception_in_the_script(self):
        stand_in = StandIn([self.tab], lambda script, argument: TypeError("null has no rows"))
        with self.assertRaises(BrowserError) as raised:
            stand_in.evaluate(self.tab, "() => rows()")
        self.assertEqual(raised.exception.code, "script")
        self.assertEqual(raised.exception.message, browser.script_error("TypeError").message)
        self.assertNotIn("rows", raised.exception.message)

    def test_a_browser_error_as_the_answer_is_raised_as_it_is(self):
        gone = BrowserError("not_connected", "The browser is closed.")
        for answer in (lambda script, argument: gone, self.raises(gone)):
            with self.assertRaises(BrowserError) as raised:
                StandIn([self.tab], answer).evaluate(self.tab, "() => 1")
            self.assertIs(raised.exception, gone)

    def test_a_fault_of_the_tests_own_function_is_not_hidden(self):
        stand_in = StandIn([self.tab], self.raises(KeyError("no answer for this script")))
        with self.assertRaises(KeyError):
            stand_in.evaluate(self.tab, "() => 1")
        with self.assertRaises(TypeError):
            StandIn([self.tab]).evaluate(self.tab, "(a) => a", {1, 2})

    @staticmethod
    def raises(error):
        def answer(script, argument):
            raise error
        return answer


class Record(unittest.TestCase):
    def test_every_call_is_recorded_in_its_order(self):
        stand_in = StandIn([Tab("t1", "about:blank", "", True)], lambda script, argument: 1)
        (tab,) = stand_in.tabs()
        stand_in.load(tab, "https://chat.example.com/")
        stand_in.evaluate(tab, "(a) => a", {"n": 1}, seconds=2.0)
        stand_in.frame(tab)
        stand_in.click(tab, "[data-row]", right=True)
        stand_in.click(tab, "[data-item]")
        stand_in.key(tab, "Escape")
        other = stand_in.open("https://mail.example.com/")
        stand_in.close(other)
        stand_in.end()
        self.assertEqual(stand_in.calls, [
            ("tabs",), ("load", "t1", "https://chat.example.com/"),
            ("evaluate", "t1", "(a) => a", {"n": 1}), ("frame", "t1"),
            ("click", "t1", "[data-row]", True), ("click", "t1", "[data-item]", False),
            ("key", "t1", "Escape"), ("open", "https://mail.example.com/"), ("close", "t2"),
            ("end",)])
        # What a test of the reader says with it: nothing was clicked but these two.
        self.assertEqual(stand_in.of("click"), [("click", "t1", "[data-row]", True),
                                               ("click", "t1", "[data-item]", False)])
        self.assertEqual(stand_in.of("key"), [("key", "t1", "Escape")])

    def test_a_call_that_fails_is_recorded_too(self):
        stand_in = StandIn()
        code_of(stand_in.click, Tab("t5", "about:blank", "", True), "#send")
        code_of(stand_in.open, "file:///etc/passwd")
        self.assertEqual(stand_in.calls, [("click", "t5", "#send", False),
                                          ("open", "file:///etc/passwd")])


class Time(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.tab = Tab("t1", "https://chat.example.com/", "Chat", True)
        self.browser = StandIn([self.tab], clock=lambda: self.now)

    def test_every_step_ends_at_the_deadline(self):
        self.browser.deadline = 140.0
        self.now = 139.9
        self.browser.frame(self.tab)
        self.now = 140.0
        for action, arguments in ((self.browser.tabs, ()),
                                  (self.browser.open, ("about:blank",)),
                                  (self.browser.close, (self.tab,)),
                                  (self.browser.load, (self.tab, "about:blank")),
                                  (self.browser.evaluate, (self.tab, "() => 1")),
                                  (self.browser.frame, (self.tab,)),
                                  (self.browser.click, (self.tab, "#send")),
                                  (self.browser.key, (self.tab, "Escape")),
                                  (self.browser.end, ())):
            with self.subTest(action=action.__name__):
                self.assertEqual(code_of(action, *arguments), "deadline")
        self.browser.deadline = None
        self.assertEqual(self.browser.tabs(), [self.tab], "and nothing was done")

    def test_frames_are_counted_as_a_browser_counts_them(self):
        self.assertEqual(self.browser.frame(self.tab), 0.0)
        self.browser.frame_takes = 0.4
        self.assertEqual(self.browser.frame(self.tab), 0.4)
        took = iter((0.1, 2.0))
        self.browser.frame_takes = lambda: next(took)
        self.assertEqual(self.browser.frame(self.tab), 0.1)
        self.assertEqual(self.browser.frame(self.tab), 2.0)
        self.assertEqual(self.browser.frames, {"asked": 4, "late": 2, "worst": 2.0,
                                               "redraws": 0, "redraw": "off:system"})

    def test_a_frame_that_takes_longer_than_it_may_is_cut_and_counted(self):
        self.browser.frame_takes = 25.1
        self.assertEqual(code_of(self.browser.frame, self.tab), "deadline")
        self.browser.frame_takes = 5.0
        self.assertEqual(code_of(self.browser.frame, self.tab, seconds=4.9), "deadline")
        self.assertEqual(self.browser.frame(self.tab, seconds=5.0), 5.0)
        self.assertEqual(self.browser.frame(self.tab), 5.0)
        self.assertEqual((self.browser.frames["asked"], self.browser.frames["late"],
                          self.browser.frames["worst"]), (4, 4, 25.1))


if __name__ == "__main__":
    unittest.main()
