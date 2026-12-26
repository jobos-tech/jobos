"""`jobos setup` where the recorder's settings are what is wrong: it does not wait for a recorder
that was not started, and it asks about the settings and not about something to install.

The computer, the person and the clock are those of `tests/test_setup.py`.
"""

import json
import unittest

from jobos import setup
from jobos.client import pairing
from jobos.client.recorder import needs
from tests import test_setup as stand_ins

INSTALLED = "The stand-in's entry is installed: the recorder starts when you log in."
KEPT = ("the settings are refused\nThe recorder starts once that is corrected, at the next login "
        "or with the stand-in's command again.")
ON_THIS_COMPUTER = ("This computer is set up for Acme Ltd and is not recording now. What it "
                    "records is kept on this computer.")
SOURCES = {"far_source": "far.monitor", "near_source": "mic"}
INSTALL = "JobOS installs nothing itself. What now?"


class ARecorderThatWasNotStarted(stand_ins.Computer):
    """Its settings kept it from being started, and `jobos client autostart on` has said so."""

    def setUp(self):
        super().setUp()
        self.starts.refuses["client"] = setup.NotRunning(INSTALLED, KEPT, started=False)

    def is_not_waited_for(self, out, err):
        self.assertEqual(self.clock.now, stand_ins.NOW, "no second passes")
        self.assertEqual(err.splitlines(), [f"jobos: {KEPT.splitlines()[0]}", KEPT.splitlines()[1]])
        for waits in ("Waiting for the recorder", "says later how it stands", "Ctrl-C"):
            self.assertNotIn(waits, out)

    def test_a_first_run_goes_on_at_once_and_ends_with_how_things_stand(self):
        code, out, err = self.first_run(job="Acme Ltd", yes=True)
        self.assertEqual(code, 0, "the computer is paired")
        self.is_not_waited_for(out, err)
        self.assertInOrder(out, [
            INSTALLED, "\n\n", ON_THIS_COMPUTER,
            "The recorder has not run yet. Start it with: jobos client autostart on\n",
            "The recorder starts at every login."])
        self.assertEqual(out.count("The recorder has not run yet."), 1)

    def test_on_a_computer_that_was_paired_before_the_setup_ends_at_once(self):
        pairing.save(self.dirs, pairing.Pairing(
            server="http://192.0.2.10:8760", client="c_0123456789ab", token="a token",
            job={"slug": "acme", "name": "Acme Ltd"}))
        code, out, err = self.first_run([None])
        self.assertEqual(code, 1)
        self.is_not_waited_for(out, err)
        self.assertEqual(out.splitlines()[-1], INSTALLED)


class TheQuestionBelowTheNeeds(stand_ins.Computer):
    """The settings name no capture module and no display, and nothing that can be installed is
    missing."""

    LACKS = "The recorder does not start without `display` in its settings."

    def setUp(self):
        super().setUp()
        self.settings = self.dirs.config / "recorder.json"
        self.configure(capture="none", **SOURCES)

    def configure(self, **settings):
        self.settings.write_text(json.dumps(settings), encoding="utf-8")

    def step(self, *answers):
        """The setup's step that looks at the needs, on a computer that is not paired yet: what
        it said of them."""
        _, out, _ = self.first_run([*answers, None, None], job="Acme Ltd", wait=False)
        self.assertEqual(out.count("This computer now records for Acme Ltd."), 1)
        return out.partition("\n\n")[2].partition("The job's short name")[0].splitlines()

    def asks(self):
        return [f"The recorder's settings are in {self.settings}. What now?", "  1  Check again.",
                "  2  Go on without it."]

    def test_it_names_the_settings_and_enter_goes_on_without_what_they_lack(self):
        self.assertEqual(self.step(None), [self.LACKS, *self.asks()])
        self.assertEqual(len(self.checked), 1)

    def test_the_settings_are_read_again_once_the_person_has_corrected_them(self):
        def corrects_them():
            self.configure(capture="none", display=":7", **SOURCES)
            return "Check again."

        self.assertEqual(self.step(corrects_them), [
            self.LACKS, *self.asks(), "This computer has what the recorder needs."])
        self.assertEqual(len(self.checked), 2)

    def test_where_a_listed_need_is_missing_as_well_the_question_is_the_one_for_that(self):
        self.needs.append(needs.Need("pactl", False, "it tells which sound devices are in use"))
        self.assertEqual(self.step(None), [
            "missing  pactl: it tells which sound devices are in use",
            "1 of 2 missing. The recorder does not start without `display` in its settings, and "
            "records once all of them are there.",
            INSTALL, "  1  I have installed it: check again.", "  2  Go on without it."])

    def test_what_could_not_be_checked_is_nothing_to_install(self):
        unknown = needs.Need("GStreamer's elements", True, "they could not be checked",
                             checked=False)
        self.needs.append(unknown)
        self.assertEqual(self.step(None), [unknown.line(), self.LACKS, *self.asks()])

    def test_where_nobody_can_be_asked_the_setup_goes_on(self):
        code, out, _ = self.first_run(job="Acme Ltd", yes=True, wait=False)
        self.assertEqual((code, len(self.checked)), (0, 1))
        self.assertIn(self.LACKS, out)
        self.assertNotIn("What now?", out)


if __name__ == "__main__":
    unittest.main()
