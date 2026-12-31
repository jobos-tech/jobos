"""What the setup says on a Mac of the banners that macOS holds back while JobOS records."""

import unittest
from unittest import mock

from jobos import setup
from jobos.client import banners_mac
from jobos.client.recorder import macos
from tests import test_setup as setups

RECORDS = "The recorder is recording the screen and the sound."
HELD_BACK = ("While JobOS records, macOS shows no banners of your other programs, mail and chats "
             "among them, until you allow it once.")
QUESTION = "Open the page where you allow it?"
WHERE = ('In System Settings, under Notifications, set "when mirroring or sharing the display" to '
         "Allow Notifications. It counts at once, and also in a call in which you show your "
         "screen.")
OPENS = "opens x-apple.systempreferences:com.apple.Notifications-Settings.extension"


class TheSetup(setups.Computer):
    system = "darwin"

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(banners_mac, "at_the_setup", THE_REAL_ONE))
        self.enterContext(mock.patch.object(macos, "show_settings",
                                            lambda page: print("opens", page)))

    def runs(self, *answers, **options):
        """What the setup says, in one row. A person answers first whether the server and the
        recorder start at every login."""
        code, out, err = self.first_run(answers, wait=False, **options)
        self.assertEqual((code, err), (0, ""))
        return " ".join(out.split())

    def test_enter_opens_the_page_and_the_next_line_says_what_to_choose(self):
        said = self.runs(None, None, None, job="Acme Ltd")
        self.assertInOrder(said, [RECORDS, HELD_BACK, QUESTION, OPENS, WHERE])
        self.assertEqual(said.count("banners"), 1)

    def test_after_a_no_nothing_opens_and_the_way_there_is_said(self):
        said = self.runs(None, None, "Not now.", job="Acme Ltd")
        self.assertInOrder(said, [QUESTION, WHERE])
        self.assertNotIn(OPENS, said)

    def test_where_nobody_is_asked_the_way_there_is_said(self):
        for options in ({"yes": True}, {"terminal": False}):
            with self.subTest(options):
                (self.dirs.state / "told.json").unlink(missing_ok=True)
                self.ends()
                said = self.runs(job="Acme Ltd", **options)
                self.assertInOrder(said, [RECORDS, f"{HELD_BACK} {WHERE}"])
                self.assertNotIn(QUESTION, said)
                self.assertNotIn(OPENS, said)

    def ends(self):
        """The recorder ends, and its last report grows old."""
        self.recorder_says = None
        self.clock.now += 3600

    def test_it_is_said_once(self):
        """JobOS cannot see whether the person has allowed them since."""
        self.runs(None, None, None, job="Acme Ltd")
        self.ends()
        said = self.runs(None)
        self.assertIn(RECORDS, said)
        self.assertNotIn("banners", said)

    def test_where_the_recorder_did_not_start_the_setup_that_starts_it_says_it(self):
        self.starts.refuses["client"] = setup.Failed("launchd does not take the entry.")
        self.assertNotIn("banners", self.runs(job="Acme Ltd", yes=True))
        del self.starts.refuses["client"]
        self.assertInOrder(self.runs(None, None), [RECORDS, HELD_BACK, QUESTION, OPENS, WHERE])

    def test_a_recorder_that_the_person_starts_in_a_terminal_holds_them_back_too(self):
        self.clock.after(5, self.recorder)
        said = self.runs(None, "No: I start it myself", None, job="Acme Ltd")
        self.assertInOrder(said, [RECORDS, HELD_BACK, QUESTION, OPENS, WHERE])

    def test_before_macos_lets_it_record_nobody_is_asked(self):
        """The page where the person allows that is in front of them."""
        self.gate, self.allows = "consent_needed", False
        code, out, err = self.first_run([None, None], job="Acme Ltd", wait=False)
        self.assertEqual(code, 0)
        self.assertIn("the dialog was closed", err)
        self.assertIn(f"{HELD_BACK} {WHERE}", " ".join(out.split()))

    def test_another_system_shows_them(self):
        self.assertNotIn("banners", self.runs(job="Acme Ltd", yes=True, system="linux"))


THE_REAL_ONE = banners_mac.at_the_setup

if __name__ == "__main__":
    unittest.main()
