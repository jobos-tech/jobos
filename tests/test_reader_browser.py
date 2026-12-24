"""The reader's way into the browser: the interface's own parts."""

import dataclasses
import json
import unittest

from jobos.client.reader import browser
from jobos.client.reader.browser import BrowserError, Tab

SECRET = "ws://127.0.0.1:43123/5f0c9d3e-7a41-4b6e-9d52-0c1e8a7b9f10"
"""An address as a browser's debugging connection has one. Whoever reads it can drive the
browser, so no message may carry it."""


class Errors(unittest.TestCase):
    def test_an_error_has_a_code_and_a_sentence(self):
        error = BrowserError("refused", "The tab is not the reader's.")
        self.assertEqual((error.code, error.message), ("refused", "The tab is not the reader's."))
        self.assertEqual(str(error), "The tab is not the reader's.")
        self.assertIsInstance(error, Exception)

    def test_no_error_carries_the_address_of_a_debugging_connection(self):
        for said in (f"cannot reach {SECRET}", f"connect('{SECRET}') failed",
                     f'{{"url": "{SECRET}"}}', "tried wss://localhost:9/abc and gave up",
                     SECRET.upper()):
            with self.subTest(said=said):
                error = BrowserError("failed", said)
                for shown in (error.message, str(error), repr(error), repr(error.args)):
                    self.assertNotIn("5f0c9d3e", shown.lower())
                    self.assertNotIn("43123", shown)
                    self.assertNotIn("/abc", shown)
        self.assertEqual(browser.mask("an ordinary sentence"), "an ordinary sentence")
        self.assertIn("gave up", browser.mask("tried wss://localhost:9/abc and gave up"))

    def test_a_scripts_exception_is_named_by_its_kind_and_by_nothing_of_the_page(self):
        error = browser.script_error("TypeError")
        self.assertEqual(error.code, "script")
        self.assertIn("TypeError", error.message)
        self.assertIn("NotFoundError", browser.script_error("NotFoundError").message)
        # A page can give its exception any name. Only the kinds the language and the
        # browser define are repeated.
        for kind in ("Quarterly figures", "PasswordError", "", "x" * 400, None, 7):
            with self.subTest(kind=kind):
                error = browser.script_error(kind)
                self.assertEqual(error.code, "script")
                self.assertEqual(error.message, browser.script_error().message)
        self.assertNotIn("kind", browser.script_error().message)


class Tabs(unittest.TestCase):
    def test_a_tab_is_a_value_that_cannot_be_changed(self):
        tab = Tab("t1", "https://example.com/", "Example", True)
        self.assertEqual(tab, Tab(id="t1", url="https://example.com/", title="Example",
                                  loaded=True))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            tab.url = "https://example.com/other"


class Frames(unittest.TestCase):
    def test_a_browser_starts_with_nothing_counted(self):
        self.assertEqual(browser.new_frames("x11"), {"asked": 0, "late": 0, "worst": 0.0,
                                                    "redraws": 0, "redraw": "x11"})
        self.assertEqual(browser.new_frames()["redraw"], "off:system")
        first, second = browser.new_frames(), browser.new_frames()
        first["asked"] = 5
        self.assertEqual(second["asked"], 0)

    def test_every_frame_counts_and_one_over_a_quarter_of_a_second_is_late(self):
        frames = browser.new_frames()
        for seconds in (0.02, 0.25, 0.2501, 1.5, 0.3):
            browser.count_frame(frames, seconds)
        self.assertEqual(frames, {"asked": 5, "late": 3, "worst": 1.5, "redraws": 0,
                                  "redraw": "off:system"})
        self.assertEqual(browser.LATE, 0.25)

    def test_the_count_can_be_written_as_json(self):
        frames = browser.new_frames()
        browser.count_frame(frames, 0.123456789)
        self.assertEqual(json.loads(json.dumps(frames))["worst"], 0.123)


class Values(unittest.TestCase):
    def test_a_lone_surrogate_is_replaced_wherever_it_stands(self):
        cut = "a text cut inside a symbol \ud83d"
        whole = browser.whole({"text": cut, "rows": [cut, {"\udc00key": 1}], "n": 3,
                               "ok": True, "none": None, "fine": "a smile \U0001f600"})
        self.assertEqual(whole, {"text": "a text cut inside a symbol \ufffd",
                                 "rows": ["a text cut inside a symbol \ufffd", {"\ufffdkey": 1}],
                                 "n": 3, "ok": True, "none": None,
                                 "fine": "a smile \U0001f600"})
        json.dumps(whole, ensure_ascii=False).encode("utf-8")       # does not raise
        with self.assertRaises(UnicodeEncodeError):
            cut.encode("utf-8")


class Addresses(unittest.TestCase):
    def test_http_https_and_the_blank_page_may_be_loaded(self):
        for url in ("https://example.com/", "http://127.0.0.1:8000/page.html?a=1#b",
                    "about:blank", "HTTPS://EXAMPLE.COM/"):
            with self.subTest(url=url):
                browser.check_address(url)

    def test_nothing_else_may(self):
        for url in ("file:///etc/passwd", "javascript:alert(1)", "data:text/html,<p>x",
                    "chrome://settings", "about:config", "example.com", "", " https://example.com/",
                    "https://example.com/ --force", "--force", "https://", None, 7,
                    "about:blank#x", SECRET):
            with self.subTest(url=url):
                with self.assertRaises(BrowserError) as raised:
                    browser.check_address(url)
                self.assertEqual(raised.exception.code, "failed")
                # The address itself can hold a credential; the sentence does not repeat it.
                self.assertNotIn(str(url) or "no address", raised.exception.message)


if __name__ == "__main__":
    unittest.main()
