"""What `jobos client check` and `jobos setup` say of the recorder's start, held against what the
recorder does: `supervisor.cannot_start` decides whether it starts.

The computer is that of `tests/test_repairs9_client_verdict.py`.
"""

import itertools
import unittest
from unittest import mock

from jobos.client.recorder import needs, supervisor
from tests import test_recorder_modules_check as checks
from tests import test_repairs9_client_verdict as computers
from tests.test_repairs9_client_verdict import LACKS, THERE

NAMED = {"display": ":7", "far_source": "far.monitor", "near_source": "mic"}
"""What the settings name where they use no capture module."""

NONE = {"capture": "none"}
NOT_NAMED = "without `display`, `far_source` and `near_source` in its settings"

NAMESAKE = '''"""A capture module whose own needs have the names of the recorder's."""
from stand_in_capture import Capture


class Namesake(Capture):
    @classmethod
    def needs(cls, cfg):
        return [("ffmpeg", False, "one that reads this camera"),
                ("the capture module", False, "the one of the camera")]
'''

CASES = {
    "ffmpeg alone": (
        {}, [THERE], False, "1 of 2 missing. The recorder does not start without ffmpeg."),
    "ffmpeg and a need of JobOS's own module": (
        {}, [THERE, LACKS], False, "2 of 3 missing. The recorder does not start without ffmpeg, "
                                   "and records once all of them are there."),
    "ffmpeg beside a module that does not say what it needs": (
        {"capture": "stand-in"}, [], False,
        "1 of 2 missing. The recorder does not start without ffmpeg."),
    "ffmpeg and a need of a package's module": (
        {"capture": "says"}, [], False, "2 of 3 missing. The recorder does not start without "
                                        "ffmpeg, and records once all of them are there."),
    "ffmpeg and a module that cannot be used": (
        {"capture": "camera"}, [], False, "2 of 2 missing. The recorder does not start without "
                                          "its capture module and without ffmpeg."),
    "a module whose own needs have the names of the recorder's": (
        {"capture": "namesake"}, [], True,
        "2 of 3 missing. The recorder records once they are there."),
    "no module, and nothing named": (
        NONE, [THERE], True, f"The recorder does not start {NOT_NAMED}."),
    "no module, one setting not named, and a need missing": (
        {**NONE, **NAMED, "near_source": ""}, [THERE, LACKS], True,
        "1 of 3 missing. The recorder does not start without `near_source` in its settings, and "
        "records once all of them are there."),
    "no module, two settings not named, and no ffmpeg": (
        {**NONE, "display": ":7"}, [THERE], False,
        "1 of 2 missing. The recorder does not start without ffmpeg and without `far_source` and "
        "`near_source` in its settings."),
    "no module, nothing named, and all missing": (
        NONE, [THERE, LACKS], False,
        f"2 of 3 missing. The recorder does not start without ffmpeg and {NOT_NAMED}, and "
        "records once all of them are there."),
    "no module, and all named and there": (
        {**NONE, **NAMED}, [THERE], True, "This computer has what the recorder needs."),
    "no module, all named, and a need missing": (
        {**NONE, **NAMED}, [LACKS], True, "1 of 2 missing. The recorder starts all the same, and "
                                          "records once they are there."),
}
"""For each case the settings, what JobOS's own module needs beside ffmpeg, whether ffmpeg is
there, and the sentence."""


class TheStart(computers.Case):
    def setUp(self):
        super().setUp()
        self.packages.add("jobos-capture-namesake", modules={"stand_in_namesake": NAMESAKE},
                          entries={"namesake": "stand_in_namesake:Namesake"})

    def ffmpeg(self, there):
        """Have the recorder and the check find ffmpeg, or have both find none."""
        return mock.patch.object(needs.programs, "find", lambda name, system=None, path=None: (
            checks.FFMPEG if there else None))

    def test_the_command_and_the_setup_say_what_the_start_lacks_and_what_the_recording(self):
        for name, (settings, needed, there, sentence) in CASES.items():
            with self.subTest(name), self.ffmpeg(there):
                self.configure(**settings)
                self.needed = needed
                code, lines = self.by_the_command()
                self.assertEqual(lines[-1], sentence)
                self.assertEqual(self.by_the_setup()[-1], sentence)
                self.assertEqual(code, 0 if "has what the recorder needs" in sentence else 1)

    def test_what_is_said_of_the_start_is_what_the_recorder_does(self):
        """Both are asked for every kind of settings, with ffmpeg and without it, and with a
        need of the system that is missing or none."""
        asked = [{}, {"capture": "auto"}, NONE, {**NONE, **NAMED},
                 *({**NONE, **NAMED, key: value} for key in NAMED for value in ("", None)),
                 *({**NONE, key: value} for key, value in NAMED.items()),
                 *({"capture": word, **NAMED} for word in ("camera", "Auto", "", None, 7)),
                 {"capture": "says", "light": "on"},
                 *({"capture": name} for name in (
                     "stand-in", "namesake", *map(str.lower, checks.NAMES)))]
        starts = set()
        for settings, there, needed in itertools.product(asked, (True, False), ([], [LACKS])):
            self.configure(**settings)
            self.needed = needed
            cfg = supervisor.load_config(self.settings)
            with self.subTest(settings=settings, ffmpeg=there, needed=needed), \
                    self.ffmpeg(there):
                reason = supervisor.cannot_start(cfg)
                said, missing = needs.verdict(cfg, needs.check(cfg, "linux"))
                self.assertEqual("does not start" in said, reason is not None, said)
                self.assertEqual("without ffmpeg" in said, not there, said)
                for name in NAMED:
                    self.assertEqual(f"`{name}`" in said, name in (reason or ""), said)
                self.assertTrue(missing or reason is None, "a start that fails lacks something")
                starts.add((reason is None, "starts all the same" in said))
        self.assertEqual(starts, {(True, True), (True, False), (False, False)})

    def test_a_module_that_cannot_be_loaded_is_what_the_start_lacks(self):
        self.packages.mode("import fails")
        self.configure(capture="stand-in")
        cfg = supervisor.load_config(self.settings)
        self.assertIn("could not be loaded", supervisor.cannot_start(cfg))
        self.assertEqual(self.by_the_command()[1][-1],
                         "1 of 2 missing. The recorder does not start without its capture module.")


if __name__ == "__main__":
    unittest.main()
