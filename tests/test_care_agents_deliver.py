"""The day's record as a message: the option `--deliver` of `jobos hermes install` and the setting
that it writes, the delivery of the daily job, and the answer with which a run of it ends."""

import argparse
import contextlib
import io
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from jobos import cli, hermes, hermes_plugin
from jobos.hermes_plugin import evening
from tests import test_care_agents_job as jobs
from tests import test_hermes_install as their
from tests.test_hermes_plugin_evening import SKILL, Context, Cron, InARun, load

FORMS = ("telegram", "telegram:123456", "telegram:-100123:17585", "discord:#engineering", "inbox",
         "bot-chat", "bot-chat:acme-agent", "origin", "all", "telegram,discord")
"""The forms in which `hermes cron create --deliver` takes a delivery that sends something. It
also takes `local`, with which the answer of a run is written to its file and sent to nobody."""


class Option(their.Install):
    """The computer of `tests/test_hermes_install.py`, with its stand-in for `hermes`. The
    tests of that module are run there and not here a second time."""

    KEY = "plugins.entries.jobos.settings.deliver"

    def said(self, *words):
        """What an install with these options prints after its two lines about the tools, but for
        the records of meetings."""
        code, out, err = self.run_command("hermes", "install", "acme", *words)
        self.assertEqual((code, err), (0, ""))
        return their.without_meetings(out).splitlines()[2:]


for _name in dir(their.Install):
    if _name.startswith("test_"):
        setattr(Option, _name, None)


class Command(Option):
    SINCE = "from now on where a gateway runs, and otherwise from the gateway's next start on"
    DAILY = ("Every day at 18:30 the agent makes the records of the job's meetings and of the "
             f"day. Hermes has the cron job `jobos-evening` for that {SINCE}. Scheduled jobs run "
             "only while Hermes's gateway runs: `hermes cron status` says whether it does.")
    PASS_OFF = f"The daily pass is off {SINCE}."
    SENT = (f"The day's record is sent to `{{target}}` when a daily pass is done, {SINCE}. A day "
            "that holds nothing to record brings no message.")
    NO_TIME = " A pass runs only where a time is set for it with `--evening HH:MM`."
    KEPT = ("The records are kept as notes on the JobOS server, and the answer of a run is "
            "written to a file in the agent's home.")
    NONE = KEPT + (" `--deliver TARGET` has the day's record sent to you as a message, to "
                   "`telegram` for example. A delivery that was set before is kept.")
    OFF = f"No message is sent when a daily pass is done, {SINCE}. " + KEPT

    def test_a_target_is_set_as_it_is_written_and_named(self):
        """But for `origin`, which names no place for the record of a meeting."""
        for target in sorted(set(FORMS) - {"origin"}):
            with self.subTest(target=target):
                said = self.said("--evening", "18:30", "--deliver", target)
                self.assertEqual(said, [self.DAILY, self.SENT.format(target=target)])
                self.assertEqual((self.set_to()["evening"], self.set_to()["deliver"]),
                                 ("18:30", target))
                self.assertEqual(dict(self.sets())[self.KEY], target)
        self.assertEqual(sorted(self.set_to()),
                         sorted(set(hermes_plugin.SETTINGS)
                                - {"evening_screens", "replies", "replies_to"}))

    def test_a_target_without_a_time_says_what_a_message_needs(self):
        self.assertEqual(self.said("--deliver", "telegram"),
                         [self.SENT.format(target="telegram") + self.NO_TIME])
        self.assertEqual(self.set_to()["deliver"], "telegram")
        self.assertNotIn("evening", self.set_to(), "the daily pass was turned on or off")
        self.assertEqual(self.said("--evening", "off", "--deliver", "telegram"),
                         [self.PASS_OFF, self.SENT.format(target="telegram") + self.NO_TIME])

    def test_a_time_without_a_target_says_where_the_records_are_and_how_one_is_sent(self):
        self.assertEqual(self.said("--evening", "18:30"), [self.DAILY, self.NONE])
        self.assertNotIn("deliver", self.set_to())

    def test_off_is_written_as_the_word_with_which_hermes_sends_nothing(self):
        """An empty setting would leave the job the delivery that it has. A person who types
        Hermes's own word means the same and reads the same."""
        for word in ("off", "local"):
            with self.subTest(word=word):
                self.said("--evening", "18:30", "--deliver", "telegram")
                self.assertEqual(self.said("--deliver", word), [self.OFF])
                self.assertEqual(self.set_to()["deliver"], "local")
                self.assertEqual(self.sets()[-1], (self.KEY, "local"))
                self.assertEqual(self.said("--evening", "18:30", "--deliver", word),
                                 [self.DAILY, self.OFF])
                self.assertEqual(self.said("--evening", "off", "--deliver", word),
                                 [self.PASS_OFF, self.OFF])

    def test_the_help_and_the_manifest_say_that_off_sends_none(self):
        printed = io.StringIO()
        # With colors, which the environment can ask for, Python 3.15 leaves the backquotes out.
        with mock.patch.dict(os.environ, {"PYTHON_COLORS": "0"}), \
                contextlib.redirect_stdout(printed), self.assertRaises(SystemExit):
            cli.main(["hermes", "install", "--help"])
        self.assertIn("or `off` to send none", " ".join(printed.getvalue().split()))
        manifest = Path(hermes_plugin.__file__).parent / "plugin.yaml"
        self.assertIn("With local, which `--deliver off` sets, it sends none.",
                      manifest.read_text(encoding="utf-8"))

    def test_without_the_option_it_stays_as_it_was(self):
        """`jobos setup` installs with a job and an agent, and with nothing else."""
        def setup():
            with contextlib.redirect_stdout(io.StringIO()):
                hermes._install(argparse.Namespace(job="acme", profile=None))

        for again in (lambda: self.said(), lambda: self.said("--evening", "18:30"), setup):
            again()
            self.assertNotIn("deliver", self.set_to(), "a delivery was named or emptied")
        self.said("--deliver", "telegram")
        for again in (lambda: self.said(), lambda: self.said("--evening", "off"), setup):
            asked = len(self.calls())
            again()
            self.assertEqual(self.set_to()["deliver"], "telegram")
            self.assertNotIn(self.KEY, [word for call in self.calls()[asked:] for word in call])
        # Nothing is said of what an install leaves alone.
        self.assertEqual(self.said(), [])
        self.assertEqual(self.said("--evening", "off"), [self.PASS_OFF])

    def test_a_target_that_is_not_one_word_is_wrong_usage_and_nothing_is_copied_or_set(self):
        for given in ("telegram discord", "telegram, discord", " telegram", "telegram ", "",
                      " ", "telegram\t123", "telegram\n"):
            with self.subTest(given=given):
                code, out, err = self.run_command("hermes", "install", "acme", "--evening",
                                                  "18:30", "--deliver", given)
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(err, (
                    "jobos: --deliver takes one word without spaces, as `hermes cron create "
                    "--deliver` takes it, such as telegram, telegram:123456 or "
                    f"telegram,discord, or the word off. It was given {given!r}.\n"))
                self.assertFalse((self.root / "calls.json").exists(), "Hermes was asked")
                self.assertFalse((self.root / "plugins").exists(), "the plugin was copied")
        # Wrong usage is said before the job is looked for.
        code, _, err = self.run_command("hermes", "install", "nowhere", "--deliver", "")
        self.assertEqual((code, "--deliver" in err), (2, True), err)

    def test_the_plugin_does_with_the_setting_what_the_command_said(self):
        cron = Cron()

        def start(*words):
            """Install with these options and start Hermes. Returns the job's delivery."""
            self.said(*words)
            with self.assertNoLogs("jobos.hermes_plugin", "WARNING"):
                load(Context(self.set_to(), cron))
            return [job["deliver"] for job in cron.jobs.values()]

        self.assertEqual(start("--deliver", "telegram"), [], "there is no pass without a time")
        self.assertEqual(start("--evening", "18:30"), ["telegram"], "it was set before")
        self.assertEqual(start("--deliver", "telegram:123456"), ["telegram:123456"])
        self.assertEqual(start("--deliver", "off"), ["local"], "the messages go on")
        self.assertEqual(start("--evening", "18:30"), ["local"], "it was set before")
        self.assertEqual(start("--deliver", "telegram"), ["telegram"])
        self.assertEqual(start("--deliver", "local"), ["local"], "the messages go on")

    def test_off_ends_the_messages_that_the_person_had_set_up_with_hermes_itself(self):
        """Nobody has named a delivery to JobOS there, and a job keeps the one it has until
        somebody says `off`."""
        cron = Cron()
        self.said("--evening", "18:30")
        load(Context(self.set_to(), cron))
        [job] = cron.jobs.values()
        job["deliver"] = "telegram"             # `hermes cron edit ... --deliver telegram`
        load(Context(self.set_to(), cron))
        self.assertEqual(job["deliver"], "telegram")
        self.said("--deliver", "off")
        load(Context(self.set_to(), cron))
        self.assertEqual((job["deliver"], list(cron.jobs.values())), ("local", [job]))


class Delivery(unittest.TestCase):
    """The delivery of the job `jobos-evening`, across the loads of the plugin."""

    def setUp(self):
        self.cron = Cron()

    def load(self, deliver, setting="18:30", context=Context, warns=()):
        """Have Hermes load the plugin with this delivery set, or with none for `...`. Returns
        the calls that changed the job. The warnings have to be these and no others."""
        del self.cron.calls[:]
        settings = {"evening": setting} | ({} if deliver is ... else {"deliver": deliver})
        loaded = context(settings, self.cron)
        with self.assertLogs("jobos.hermes_plugin", "WARNING") as logged:
            evening.log.warning("the first, so that there is one")
            load(loaded)
        self.assertEqual([each.getMessage() for each in logged.records[1:]], list(warns))
        self.assertEqual(len(loaded.tools), len(hermes_plugin.TOOLS),
                         "the tools are not registered")
        self.asked = list(self.cron.calls)
        return self.cron.written()

    def job(self):
        [job] = self.cron.jobs.values()
        return job

    def made_with(self):
        """The delivery that Hermes was asked to make the job with, None for none."""
        [given] = [given for method, given in self.asked if method == "ensure_named"]
        return given["deliver"]

    def test_a_new_job_is_made_with_the_delivery(self):
        for target in (*FORMS, "local"):
            with self.subTest(target=target):
                self.cron = Cron()
                self.assertEqual(self.load(target), [], "it was made and then changed")
                self.assertEqual((self.made_with(), self.job()["deliver"]), (target, target))
                self.assertEqual(self.load(target), [], "a second load changed it")

    def test_a_job_that_has_another_delivery_is_given_this_one_once(self):
        for had, given in ((..., "telegram:123456"), ("telegram", "telegram:123456"),
                           ("discord:#engineering", "telegram:123456"), ("telegram", "local")):
            with self.subTest(had=had, given=given):
                self.cron = Cron()
                self.load(had)
                job = self.job()
                self.assertEqual(self.load(given), [
                    ("update", {"job_id": job["id"], "deliver": given})])
                self.assertEqual(job["deliver"], given)
                self.assertEqual(self.load(given), [], "a second load changed it")

    def test_with_an_empty_setting_a_job_has_none_or_keeps_the_one_it_has(self):
        """A person can have named a delivery with Hermes's own command. `hermes config set`
        keeps the words `none` and `no` as nothing and as false."""
        for empty in (..., "", None, False, " "):
            with self.subTest(empty=empty):
                self.cron = Cron()
                self.load(empty)
                self.assertEqual((self.made_with(), self.job()["deliver"]), (None, "local"))
                self.job()["deliver"] = "telegram"      # `hermes cron edit ... --deliver`
                self.assertEqual(self.load(empty), [])
                self.assertEqual(self.job()["deliver"], "telegram")

    def test_a_setting_that_is_no_text_is_given_once_as_text(self):
        """Hermes keeps a delivery as text without the spaces around it. A value that stayed
        another one would be written at every load."""
        for setting, given in ((123456, "123456"), (" telegram ", "telegram")):
            with self.subTest(setting=setting):
                self.cron = Cron()
                self.load(...)
                self.assertEqual([given for _, given in self.load(setting)],
                                 [{"job_id": self.job()["id"], "deliver": given}])
                self.assertEqual(self.load(setting), [])

    def test_another_time_and_another_delivery_are_one_change(self):
        self.load("telegram")
        self.assertEqual(self.load("inbox", "07:05"), [("update", {
            "job_id": self.job()["id"], "schedule": "5 7 * * *", "deliver": "inbox"})])

    def test_a_job_that_the_person_paused_is_given_it_and_stays_paused(self):
        self.load(...)
        self.cron.pause(self.job()["id"], reason="Away until the first.")
        self.assertEqual([method for method, _ in self.load("telegram")], ["update"])
        self.assertEqual((self.job()["deliver"], self.job()["state"]), ("telegram", "paused"))

    def test_a_pass_that_is_off_is_given_it_with_its_next_time(self):
        self.load(...)
        self.assertEqual([method for method, _ in self.load("telegram", "")], ["pause"])
        self.assertEqual(self.job()["deliver"], "local")
        self.assertEqual([method for method, _ in self.load("telegram")], ["update", "resume"])
        self.assertEqual(self.job()["deliver"], "telegram")

    def test_a_job_that_is_made_anew_has_the_delivery_that_is_set(self):
        """A job of an earlier version of the plugin has the tools of every MCP server as well,
        and is made anew. Where no delivery is set, the new one has the earlier one's."""
        for had, setting, has in (("telegram", "inbox", "inbox"), ("telegram", ..., "telegram"),
                                  ("telegram", "", "telegram"), ("local", "inbox", "inbox"),
                                  ("telegram", "local", "local")):
            with self.subTest(had=had, setting=setting), tempfile.TemporaryDirectory() as tmp:
                self.cron = jobs.Kept(Path(tmp))
                self.load(had)
                old, now = self.job(), datetime.now(timezone.utc)
                self.cron.toolsets[old["id"]] = ["jobos"]
                ended, following = jobs.Loads.BETWEEN
                old |= {"last_run_at": (now + ended).isoformat(),
                        "next_run_at": (now + following).isoformat()}
                with mock.patch.object(evening.log, "warning"):     # that it is made anew
                    load(Context(
                        {"evening": "18:30"} | ({} if setting is ... else {"deliver": setting}),
                        self.cron))
                self.assertNotEqual(self.job()["id"], old["id"])
                self.assertEqual(self.job()["deliver"], has)
                self.assertNotIn("update", [method for method, _ in self.cron.calls])
                self.assertEqual(self.load(setting), [], "a second load changed it")

    def test_inside_a_run_the_job_keeps_what_it_has(self):
        self.load("telegram")
        self.assertEqual((self.load("inbox", context=InARun), self.asked), ([], []))

    def test_a_delivery_that_hermes_refuses_is_one_warning(self):
        """Hermes looks for the agent of a `bot-chat` when a job is given it."""
        refused = ValueError("bot-chat delivery profile 'nobody' not found")
        why = f"(ValueError: {refused}). Its tools work all the same."
        self.load(...)
        self.cron.raises = {"update": refused}
        self.load("bot-chat:nobody", warns=[
            f"The JobOS plugin could not give the cron job jobos-evening its delivery {why}"])
        self.load("bot-chat:nobody", "07:05", warns=[
            "The JobOS plugin could not give the cron job jobos-evening its schedule and its "
            f"delivery {why}"])
        self.assertEqual(self.job()["deliver"], "local")
        self.cron = Cron()
        self.cron.raises = {"ensure_named": refused}
        self.load("bot-chat:nobody", warns=[
            f"The JobOS plugin could not make the cron job jobos-evening {why}"])

    def test_a_setting_that_cannot_be_read_is_named(self):
        class Unreadable(Context):
            def get_config(self, key, default=None):
                if key == "deliver":
                    raise RuntimeError("a fault")
                return super().get_config(key, default)

        self.load("telegram", context=Unreadable, warns=[
            "The JobOS plugin could not read the setting `deliver` (RuntimeError: a fault). Its "
            "tools work all the same."])
        self.assertEqual(self.cron.jobs, {})


class LastAnswer(unittest.TestCase):
    """The last step of the skill, which says what a run answers. Hermes sends that answer."""

    def setUp(self):
        before, step, self.last = " ".join(
            SKILL.read_text(encoding="utf-8").split()).partition(" 8. ")
        self.assertTrue(step, "the skill has no eighth step")
        self.assertNotIn("[SILENT]", before)

    def test_it_is_a_message_for_the_person(self):
        for words in ("Hermes sends them your last answer as it stands", "In a few lines",
                      "names each meeting of today", "a sentence on what came of it",
                      "what is open", "what could not be done and why",
                      "a tool's error in the tool's own words",
                      "the notes of this job on the JobOS server"):
            with self.subTest(words=words):
                self.assertIn(words, self.last)

    def test_a_day_without_anything_to_record_is_answered_with_the_word_that_is_not_sent(self):
        """Hermes sends nothing where a run answers with this word alone. In a chat it puts a
        notice of its own in the word's place, and a person who asked for the pass there would
        read nothing about the day. A run that could not look has not seen that there was
        nothing."""
        self.assertIn("the answer of a scheduled run is `[SILENT]` alone", self.last)
        self.assertEqual(self.last.count("[SILENT]"), 1)
        self.assertIn("Where nothing was recorded, there was nothing to do and no tool failed",
                      self.last)
        self.assertIn("In a chat, say that in one line instead.", self.last)


if __name__ == "__main__":
    unittest.main()
