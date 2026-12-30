"""A question that Windows asks on a desktop of its own, such as the one for an administrator, while
the screens are recorded. No screen is read, and nothing of Windows is needed."""

import unittest
from unittest import mock

from jobos.client.recorder import windows as W
from tests import test_recorder_windows as recorders

LEFT = W.Monitor(r"\\.\DISPLAY1", (0, 0, 1920, 1080), True, 0)
RIGHT = W.Monitor(r"\\.\DISPLAY2", (1920, 0, 1920, 1080), False, 0)
REFUSED, NO_DESKTOP = 5, 1
"""ERROR_ACCESS_DENIED, and ERROR_INVALID_FUNCTION, which a program without a screen gets."""


class Asked(recorders.WithCapture):
    """A recorder on a computer on which `asks` says whether such a question is open."""

    def setUp(self):
        super().setUp()
        self.there = [LEFT]
        self.enterContext(mock.patch.object(W, "monitors", lambda: list(self.there)))
        self.enterContext(mock.patch.object(W, "last_error", lambda: self.error))
        self.asks(False)

    def asks(self, whether, error=REFUSED):
        self.system.answers["OpenInputDesktop"], self.error = 0 if whether else 77, error

    def ends(self, code):
        """The feeder ends with this, and the pass after that starts the next one."""
        self.video.feeder.code = code
        return self.tick()

    def way(self):
        """How the feeder that runs now reads the screens, how many of them, and whether it gives
        up at once."""
        words = self.video.command[self.video.command.index("jobos.client.recorder.windows") + 1:]
        first = words[-1] == "first"
        words = words[:-1] if first else words
        return (words[4], len(words) - 5, first) if words[0] == "screens" else (words[7], 1, first)


class AnotherDesktop(Asked):
    def test_it_is_in_front_where_windows_refuses_it(self):
        self.asks(True)
        self.assertTrue(W.another_desktop())
        self.assertEqual(self.system.called("CloseDesktop"), [])

    def test_the_persons_own_is_given_back(self):
        self.assertFalse(W.another_desktop())
        self.assertEqual((len(self.system.called("OpenInputDesktop")),
                          self.system.called("CloseDesktop")), (1, [(77,)]))

    def test_another_error_says_nothing(self):
        """A recorder that took it for a question would never read the screen the other way."""
        self.asks(True, NO_DESKTOP)
        self.assertFalse(W.another_desktop())


class WhileItIsOpen(Asked):
    def test_a_feeder_without_a_picture_changes_nothing(self):
        for there in ([LEFT], [LEFT, RIGHT]):
            for way in ("ddagrab", "gdigrab"):
                with self.subTest(screens=len(there), way=way):
                    self.setUp()
                    self.there = there
                    self.tick()
                    if way == "gdigrab":
                        self.ends(W.CANNOT_GRAB)        # there is no Desktop Duplication
                    self.ends(0)
                    before = self.way()
                    self.assertEqual(before, (way, len(there), False))
                    self.asks(True)
                    self.ends(0)            # it has written its last picture for twenty seconds
                    for _ in range(5):
                        report = self.ends(W.NO_PICTURE)
                        self.assertEqual((self.way(), report["grabber"]), (before, way))
                    self.asks(False)
                    self.assertEqual(self.tick()["error"], "")
                    self.assertEqual(self.way(), before)

    def test_the_status_says_so(self):
        self.assertEqual(self.tick()["error"], "")
        self.asks(True)
        self.assertEqual(self.tick()["error"], W.ASKED)
        self.assertEqual(self.ends(W.NO_PICTURE)["error"], W.ASKED)
        self.asks(False)
        self.assertEqual(self.tick()["error"], "")

    def test_it_is_said_before_what_lasts(self):
        self.microphone = False
        lasting = self.tick()["error"]
        self.asks(True)
        self.assertEqual(self.tick()["error"], W.ASKED)
        self.asks(False)
        self.assertEqual(self.tick()["error"], lasting)

    def test_the_first_feeder_is_followed_by_another_first_one(self):
        """It was to find out whether Desktop Duplication is there, and could not."""
        for there in ([LEFT], [LEFT, RIGHT]):
            with self.subTest(screens=len(there)):
                self.setUp()
                self.there = there
                self.asks(True)
                self.tick()
                for _ in range(3):
                    self.assertEqual(self.way(), ("ddagrab", len(there), True))
                    self.ends(W.CANNOT_GRAB)
                self.asks(False)
                self.ends(W.CANNOT_GRAB)        # it was started while the question was open
                self.assertEqual(self.way(), ("ddagrab", len(there), True))
                self.ends(W.CANNOT_GRAB)
                self.assertEqual(self.way()[0], "gdigrab", "this one had the person's desktop")

    def test_several_screens_keep_the_way_that_they_were_read_in(self):
        self.there = [LEFT, RIGHT]
        self.tick()
        self.ends(W.CANNOT_GRAB)
        self.assertEqual(self.way(), ("gdigrab", 2, True))
        self.asks(True)
        self.ends(W.CANNOT_GRAB)
        self.assertEqual(self.way(), ("gdigrab", 2, True), "in the same pass")
        self.capture.feeder_exit(W.CANNOT_GRAB)
        self.video.stop()
        self.tick()
        self.assertEqual(self.way(), ("gdigrab", 2, True), "and where a pass lies in between")


class OnceItIsAnswered(Asked):
    def test_a_feeder_that_had_it_in_front_says_nothing_either(self):
        """The recorder sees the end of a feeder up to five seconds later. The question can be gone
        by then."""
        self.tick()
        for _ in range(3):
            self.asks(True)
            self.tick()                 # the feeder runs, and the question is open
            self.asks(False)
            self.ends(W.NO_PICTURE)
        self.assertEqual(self.way()[0], "ddagrab")

    def test_a_way_that_fails_on_the_persons_own_desktop_is_given_up(self):
        for there, left in (([LEFT], ("gdigrab", 1, False)), ([LEFT, RIGHT], ("gdigrab", 2, True))):
            with self.subTest(screens=len(there)):
                self.setUp()
                self.there = there
                self.tick()
                self.asks(True)
                self.ends(W.NO_PICTURE)
                self.asks(False)
                self.ends(W.NO_PICTURE)         # it was started while the question was open
                report = self.ends(W.NO_PICTURE)
                self.assertEqual((self.way()[0], report["error"]),
                                 ("ddagrab", "Windows gave no picture of the screen."))
                self.ends(W.NO_PICTURE)
                self.assertEqual(self.way(), left)


if __name__ == "__main__":
    unittest.main()
