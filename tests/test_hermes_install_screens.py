"""The option `--evening-screens` of `jobos hermes install`: whether the daily pass reads what stood
on the recorded screens. What the command takes, what it has Hermes keep, what it prints, and that
the plugin then does what was printed."""

import argparse
import contextlib
import io
import json
import os
import types
import unittest
from unittest import mock

from jobos import cli, hermes
from jobos.hermes_plugin import evening
from tests import test_care_agents_deliver as deliver
from tests import test_hermes_install as their
from tests.test_hermes_install_words import cases
from tests.test_hermes_plugin_evening import Context, Cron, load

KEY = "plugins.entries.jobos.settings.evening_screens"

LATER = "from the gateway's next start on"
SINCE = f"from now on where a gateway runs, and otherwise {LATER}"
DAY = "it writes the day from the times of the recordings and the meetings."
OFF = f"The daily pass works without the screens {SINCE}: {DAY}"
ON = f"The daily pass reads the screens again {SINCE}."
NO_TIME = " A pass runs only where a time is set for it with `--evening HH:MM`."


class Screens(their.Install):
    """The computer of `tests/test_hermes_install.py`, with its stand-in for `hermes`. The tests of
    that module are run there and not here a second time."""

    say = deliver.Command

    def install(self, *words):
        return self.run_command("hermes", "install", "acme", *words)

    def said(self, *words):
        """What an install with these options prints after its two lines about the tools, but for
        the records of meetings."""
        code, out, err = self.install(*words)
        self.assertEqual((code, err), (0, ""))
        return their.without_meetings(out).splitlines()[2:]

    def test_off_is_kept_as_a_word_and_on_as_the_empty_text_in_any_case_of_the_letters(self):
        for word in (*cases("off"), "oFf"):
            with self.subTest(word=word):
                self.assertEqual(self.said("--evening", "18:30", "--evening-screens", word),
                                 [self.say.DAILY, OFF, self.say.NONE])
                self.assertEqual(self.set_to()["evening_screens"], "without")
        for word in (*cases("on"), "oN"):
            with self.subTest(word=word):
                self.said("--evening-screens", "off")
                self.assertEqual(self.said("--evening", "18:30", "--evening-screens", word),
                                 [self.say.DAILY, ON, self.say.NONE])
                self.assertEqual(self.set_to()["evening_screens"], "")
                self.assertEqual(self.set_to()["evening"], "18:30")

    def test_what_is_kept_stays_text_with_hermes(self):
        """`hermes config set` makes a switch, nothing or a number of a text that reads as one."""
        self.assertNotIn(evening.WITHOUT.lower(), hermes.NOT_KEPT)
        self.assertTrue(evening.WITHOUT.isalpha(), "it can read as a number, a list or a mapping")

    def test_every_other_word_is_wrong_usage_and_nothing_is_copied_or_set(self):
        for given in (*cases("none"), *cases("yes"), *cases("without"), "no", "true", "false", "0",
                      "1", "", " ", "off ", " on", "on,off", "offf"):
            with self.subTest(given=given):
                self.assertEqual(
                    self.install("--evening", "18:30", "--evening-screens", given),
                    (2, "", f"jobos: --evening-screens takes the word on or off, and not {given!r}."
                            "\n"))
                self.assertFalse((self.root / "calls.json").exists(), "Hermes was asked")
                self.assertFalse((self.root / "plugins").exists(), "the plugin was copied")
        # Wrong usage is said before the job is looked for.
        code, _, err = self.run_command("hermes", "install", "nowhere", "--evening-screens", "no")
        self.assertEqual((code, "--evening-screens" in err), (2, True), err)

    def test_without_a_time_it_says_what_holds_once_a_pass_is_turned_on(self):
        for word, line, kept in (("off", OFF, "without"), ("on", ON, "")):
            for more, before in (((), []), (("--evening", "off"), [self.say.PASS_OFF])):
                with self.subTest(word=word, more=more):
                    self.assertEqual(self.said("--evening-screens", word, *more),
                                     [*before, line + NO_TIME])
                    self.assertEqual(self.set_to()["evening_screens"], kept)
        self.assertEqual(self.said("--evening-screens", "off", "--deliver", "off"),
                         [OFF + NO_TIME, self.say.OFF])

    def test_beside_a_delivery_the_need_of_a_time_is_said_once(self):
        sent = self.say.SENT.format(target="telegram")
        self.assertEqual(self.said("--evening-screens", "off", "--deliver", "telegram"),
                         [OFF, sent + NO_TIME])
        self.assertEqual(self.said("--evening", "18:30", "--evening-screens", "off", "--deliver",
                                   "telegram"), [self.say.DAILY, OFF, sent])

    def test_a_word_that_hermes_does_not_take_turns_no_pass_on(self):
        """A pass would otherwise read the screens that the person had asked to be kept from it. So
        the word is written before the time."""
        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": f"config set {KEY}"}):
            code, _, err = self.install("--evening", "18:30", "--evening-screens", "off")
        self.assertEqual(code, 1)
        self.assertIn(f"jobos: `hermes config set {KEY} without` failed", err)
        self.assertNotIn("evening", self.set_to())
        self.assertFalse((self.root / "enabled.json").exists(), "the plugin was switched on")

    def test_an_install_without_the_option_writes_and_says_nothing_of_it(self):
        """`jobos setup` installs with a job and an agent, and with nothing else."""
        def setup():
            with contextlib.redirect_stdout(io.StringIO()) as printed:
                hermes._install(argparse.Namespace(job="acme", profile=None))
            return their.without_meetings(printed.getvalue()).splitlines()[2:]

        others = ((lambda: self.said(), []), (setup, []),
                  (lambda: self.said("--evening", "18:30"), [self.say.DAILY, self.say.NONE]),
                  (lambda: self.said("--evening", "off"), [self.say.PASS_OFF]),
                  (lambda: self.said("--deliver", "off"), [self.say.OFF]))
        for again, lines in others:
            self.assertEqual(again(), lines)
        self.assertNotIn("evening_screens", self.set_to())
        for word, kept in (("off", "without"), ("on", "")):
            self.said("--evening-screens", word)
            for again, lines in others:
                asked = len(self.calls())
                self.assertEqual(again(), lines)
                self.assertNotIn(KEY, [each for call in self.calls()[asked:] for each in call])
                self.assertEqual(self.set_to()["evening_screens"], kept)

    def test_a_gateway_that_keeps_what_it_had_has_it_after_its_next_start(self):
        """The plugin is not switched off and on again where Hermes would then give its tools back
        to a platform from which a person took them."""
        self.said()
        (self.root / "platform_toolsets.json").write_text(json.dumps({"telegram": ["web"]}))
        for word, line in (("off", OFF), ("on", ON)):
            with self.subTest(word=word):
                self.assertEqual(self.said("--evening-screens", word),
                                 [line.replace(SINCE, LATER) + NO_TIME])

    def test_the_plugin_does_with_the_setting_what_the_command_said(self):
        cron = Cron()

        def refuses(*words):
            """Install with these options and start Hermes. Whether a tool for the screens refuses
            in a run of the pass, whose job is asked in the same sense."""
            self.said(*words)
            with self.assertNoLogs("jobos.hermes_plugin", "WARNING"):
                load(Context(self.set_to(), cron))
            [job] = cron.jobs.values()
            run = types.SimpleNamespace(current_cron_execution=lambda: types.SimpleNamespace(
                job_name=job["name"]))
            refused = evening.refusal(run, self.set_to().get("evening_screens", ""))
            self.assertEqual("does not ask what stood on the screens" in job["prompt"],
                             refused is not None)
            return refused is not None

        self.assertFalse(refuses("--evening", "18:30"))
        self.assertTrue(refuses("--evening-screens", "off"))
        self.assertTrue(refuses("--evening", "07:05"))
        self.assertTrue(refuses())
        self.assertFalse(refuses("--evening-screens", "on"))
        self.assertTrue(refuses("--evening", "19:45", "--evening-screens", "OFF"))

    def test_the_help_says_what_off_does_and_that_a_chat_keeps_the_screens(self):
        printed = io.StringIO()
        # With colors, which the environment can ask for, Python 3.15 leaves the backquotes out.
        with mock.patch.dict(os.environ, {"PYTHON_COLORS": "0", "COLUMNS": "100"}), \
                contextlib.redirect_stdout(printed), self.assertRaises(SystemExit):
            cli.main(["hermes", "install", "--help"])
        said = " ".join(printed.getvalue().split())
        self.assertIn("--evening-screens on|off", said)
        self.assertIn("with `off` the daily pass does not read what stood on the recorded screens, "
                      "and writes the day from the times of the recordings and the meetings; a "
                      "chat has the screens in either case (default: as it was set before, and on "
                      "at first)", said)


for _name in dir(their.Install):
    if _name.startswith("test_"):
        setattr(Screens, _name, None)


if __name__ == "__main__":
    unittest.main()
