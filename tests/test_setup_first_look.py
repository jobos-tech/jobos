"""The end of the wait for the first recording: whether the person looks at their screen on JobOS's
page in their browser, or is told where the picture is.

The computer is that of `tests/test_setup.py`, whose server is a real one. No browser is started:
the address that one would be given is noted.
"""

import http.client
import json
import os
import unittest
import urllib.parse
from unittest import mock

from jobos import setup
from jobos.client import pairing
from jobos.server import page
from tests import test_setup

WINDOW = setup._browser_has_a_window    # whether a browser can open one, unreplaced
START = test_setup.NOW + 3              # when the first recording begins
TAKEN = f"This is your screen as it was recorded at {test_setup.clock_time(START, '%H:%M:%S')}"
QUESTION = f"{TAKEN}. Do you want to look at it in your browser?"
OPENS = ("The page opens in your browser. If none appears, `jobos server page` prints an address "
         "to open in one. The setup goes on here.\n")
PICTURE = b"\xff\xd8 a picture"


class Case(test_setup.Computer):
    """This computer at the end of the wait, with a display and a browser."""

    system = "linux"

    def setUp(self):
        super().setUp()
        self.opened, self.starts_one = [], True
        for patch in (
                mock.patch.object(setup, "_browser_has_a_window", WINDOW),
                mock.patch.object(setup.timeline, "frame", return_value=PICTURE),
                mock.patch("webbrowser.open", self.browser)):
            patch.start()
            self.addCleanup(patch.stop)
        self.login(DISPLAY=":0")

    def login(self, **variables):
        """What this login tells of a display, and of a session over SSH."""
        patch = mock.patch.dict(os.environ, variables)
        patch.start()
        self.addCleanup(patch.stop)
        for name in {"DISPLAY", "WAYLAND_DISPLAY", "SSH_CONNECTION"} - set(variables):
            os.environ.pop(name, None)

    def browser(self, address):
        self.opened.append(address)
        return self.starts_one

    deliver = test_setup.OnOneComputer.deliver

    def setup(self, *answers, **options):
        """What the setup says from the first recording on. The first two of its questions are
        whether to start the server and the recorder."""
        self.clock.after(200, lambda: self.deliver(START, picture=False))
        options = {"job": "Acme Ltd", **options}
        asked = options.get("terminal", True) and not options.get("yes")
        code, out, err = self.first_run([None, None, *answers] if asked else [], **options)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("What you may need afterward:", out, "the setup goes on to its end")
        return out[out.index(TAKEN):]

    def path_is_named(self, said):
        """The picture is written, and `said` has the line with its path."""
        path = self.dirs.state / (
            f"acme-ltd-{test_setup.clock_time(START, '%Y%m%dT%H%M%S')}.jpg")
        self.assertIn(f"{TAKEN}: {path}\n", said)
        self.assertEqual(path.read_bytes(), PICTURE)


class InTheBrowser(Case):
    def test_enter_opens_the_page_at_the_moment_of_the_first_recording(self):
        said = self.setup(None)
        self.assertTrue(said.startswith(f"{QUESTION}\n  1  Yes.\n  2  No.\n{OPENS}"), said)
        [address] = self.opened
        where, _, words = address.partition("#")
        words = dict(urllib.parse.parse_qsl(words))
        ticket = words.pop("ticket")
        self.assertEqual((where, words), (f"{self.url}/", {
            "job": "acme-ltd", "view": "timeline", "client": pairing.load(self.dirs).client,
            "at": str(START)}))
        self.assertTrue(self.signed_in(ticket)["changes"])

    def signed_in(self, ticket):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request("POST", "/v1/page/session", body=json.dumps({"ticket": ticket}))
        response = connection.getresponse()
        self.assertEqual(response.status, 201)
        return json.loads(response.read())

    def test_no_picture_is_left_that_the_person_is_not_told_of(self):
        said = self.setup("Yes.")
        self.assertNotIn(".jpg", said)
        self.assertEqual(list(self.dirs.state.glob("*.jpg")), [])

    def refuses(self, answer):
        said = self.setup(answer)
        self.assertTrue(said.startswith(QUESTION), said)
        self.path_is_named(said)
        self.assertNotIn(OPENS, said)
        self.assertEqual(self.opened, [])

    def test_a_no_names_the_path_as_before(self):
        self.refuses("No.")

    def test_a_ctrl_c_at_the_question_is_a_no(self):
        """It can have been meant for the wait, which ended a moment ago."""
        def leaves():
            raise KeyboardInterrupt

        self.refuses(leaves)

    def test_the_end_of_the_input_is_a_no(self):
        def ends():
            raise EOFError

        self.refuses(ends)

    def test_where_no_browser_starts_the_setup_says_so_with_the_path(self):
        self.starts_one = False
        said = self.setup("Yes.")
        self.assertInOrder(said, [QUESTION, "\nNo browser could be started.\n", f"{TAKEN}: "])
        self.path_is_named(said)
        self.assertNotIn(OPENS, said)

    def cannot(self, error, why):
        with mock.patch.object(page, "address", side_effect=error):
            said = self.setup("Yes.")
        self.assertInOrder(said, [QUESTION, f"\nThe page could not be opened: {why}.\n"])
        self.path_is_named(said)
        self.assertEqual(self.opened, [])

    def test_where_the_page_cannot_be_opened_it_says_why_with_the_path(self):
        self.cannot(ValueError("no ticket"), "no ticket")

    def test_where_the_system_refuses_it_says_so_with_the_path(self):
        self.cannot(PermissionError(13, "Permission denied", "/a/token"),
                    "/a/token cannot be used: Permission denied")

    def test_a_ctrl_c_while_the_browser_starts_does_not_end_the_setup(self):
        """One that JobOS does not know is waited for until it is closed."""
        with mock.patch("webbrowser.open", side_effect=KeyboardInterrupt):
            self.path_is_named(self.setup("Yes."))


class NobodyIsAsked(Case):
    """The path stands there without a question, as before."""

    def nobody(self, **options):
        said = self.setup(**options)
        self.assertNotIn(QUESTION, said)
        self.assertTrue(said.startswith(f"{TAKEN}: "), said)
        self.path_is_named(said)
        self.assertEqual(self.opened, [])

    def test_with_yes(self):
        self.nobody(yes=True)

    def test_without_a_terminal(self):
        self.nobody(terminal=False)

    def test_without_a_display(self):
        self.login()
        self.nobody()


class AWindow(unittest.TestCase):
    """Where a browser can open one in front of the person."""

    def test_on_linux_with_a_display_and_elsewhere_not_over_ssh(self):
        ssh = {"SSH_CONNECTION": "192.0.2.7 50122 192.0.2.10 22"}
        for system, login, there in (
                ("linux", {}, False), ("linux", {"DISPLAY": ""}, False), ("linux", ssh, False),
                ("linux", {"DISPLAY": ":0"}, True),
                ("linux", {"WAYLAND_DISPLAY": "wayland-0"}, True),
                ("linux", {**ssh, "DISPLAY": "localhost:10.0"}, True),
                ("darwin", {}, True), ("darwin", ssh, False),
                ("win32", {}, True), ("win32", ssh, False)):
            with self.subTest(system=system, login=login), \
                    mock.patch.dict(os.environ, login, clear=True):
                self.assertIs(WINDOW(system), there)


if __name__ == "__main__":
    unittest.main()
