"""The daily pass beside the records of meetings that come by themselves: what it leaves alone, what
it still writes, and that no meeting is told a second time. The thread of the plugin asks a server
of JobOS, and the runs use the plugin's tools as their skills say."""

import json
import types
import unittest
from datetime import datetime, timedelta

from jobos.hermes_plugin import evening, following, tools
from jobos.server import records
from tests import test_hermes_plugin_following as their
from tests.care_records_case import P
from tests.test_fast_records_due import said
from tests.test_fast_words_transcript import BEGAN
from tests.test_hermes_plugin_evening import SKILL, load

THE_PASS = "0123456789ab"
"""The job of the daily pass."""

RULE = ("Take each meeting whose `transcript` is `ready` and whose `record` is `none` or `older`, "
        "the oldest first, whatever day it is of. Leave every other meeting as it is, and so each "
        "that has `so_far`")
"""What `skills/evening/SKILL.md` says of the meetings that a pass takes, which `Beside.takes` does
here in the place of a model."""


class Beside(their.WithTheServer):
    def setUp(self):
        super().setUp()
        tools.READ.clear()
        self.addCleanup(tools.READ.clear)
        self.now = BEGAN + 6 * P + 600

    def run_of(self, job, name=None):
        """The run of a job with this identifier. Returns what calls a tool in it."""
        run = types.SimpleNamespace(job_id=job, job_name=name or f"job {job}")
        session = type(self.hermes)(self.home, **self.hermes.settings)
        session.current_cron_execution = lambda: run
        load(session)
        session.unload()        # its threads would go on into the tests that come after

        def call(tool, **args):
            answer = json.loads(session.tools[tool][2](args, session_id=f"cron_{job}"))
            self.assertNotIn("error", answer)
            return answer
        return call

    def write(self, call, meeting):
        """Read a meeting whole and write its record, as both skills say."""
        parts = call("jobos_transcript", meeting=meeting)["parts"]
        for part in range(2, parts + 1):
            call("jobos_transcript", meeting=meeting, part=part)
        return call("jobos_remember", kind="meeting", meeting=meeting, title="The plan",
                    text="They agreed on it.")

    def made(self):
        """The jobs that the thread has made, the oldest first."""
        return self.hermes.cron.stored() if (self.home / "cron" / "jobs.json").exists() else []

    def told(self):
        """Have the thread ask, and the run of the job that it makes write the record. The name of
        the job, which stands above the message, None where nothing is due."""
        before = len(self.made())
        self.once()
        if len(self.made()) == before:
            return None
        job = self.made()[-1]
        self.write(self.run_of(job["id"]), following.meeting_of(
            types.SimpleNamespace(job_id=job["id"]), self.home))
        return job["name"]

    def takes(self):
        """The meetings that a pass takes, of those that its first tool lists."""
        day = (datetime.fromtimestamp(BEGAN) + timedelta(days=1)).date().isoformat()
        listed = self.run_of(THE_PASS)("jobos_meetings", day=day, days=14)["meetings"]
        return [one["id"] for one in listed if one["transcript"] == "ready"
                and one["record"] in ("none", "older") and not one.get("so_far")]

    def passes(self):
        """Have the daily pass write the records that it takes. The meetings whose record it
        wrote."""
        call, taken = self.run_of(THE_PASS, evening.NAME), self.takes()
        for meeting in taken:
            self.write(call, meeting)
        return taken


class TheDailyPass(Beside):
    def test_the_rule_that_these_tests_go_by_is_the_one_of_its_skill(self):
        self.assertIn(RULE, " ".join(SKILL.read_text(encoding="utf-8").split()))

    def test_it_leaves_a_meeting_whose_record_came_after_its_end(self):
        self.assertEqual(self.takes(), [self.meeting()["id"]])
        self.assertRegex(self.told(), r"^Meeting of \d\d:\d\d to \d\d:\d\d$")
        self.assertEqual(self.passes(), [])

    def test_a_meeting_that_it_wrote_first_is_told_by_nobody_else(self):
        self.assertEqual(self.passes(), [self.meeting()["id"]])
        self.assertIsNone(self.told())

    def test_it_leaves_a_meeting_that_may_go_on_also_after_its_record_so_far(self):
        self.goes_on()
        self.assertEqual(self.passes(), [])
        self.assertTrue(self.told().endswith(", so far"))
        self.assertEqual(self.passes(), [])

    def test_it_writes_what_was_said_after_the_message_and_was_too_little_for_a_second(self):
        self.goes_on()
        self.assertTrue(self.told().endswith(", so far"))
        self.say(5, said(records.MORE_WORDS - 1))
        self.goes_on(open=0)
        self.assertIsNone(self.told(), "a few words more are no second message")
        self.assertEqual(self.passes(), [self.meeting()["id"]])
        self.assertIsNone(self.told())

    def test_the_whole_meeting_is_told_once_and_left_by_the_pass(self):
        self.goes_on()
        self.assertTrue(self.told().endswith(", so far"))
        self.say(5, said(records.MORE_WORDS))
        self.goes_on(open=0)
        self.assertEqual(self.takes(), [self.meeting()["id"]])
        self.assertFalse(self.told().endswith(", so far"))
        self.assertEqual((self.passes(), self.told(), len(self.made())), ([], None, 2))

    def test_the_pass_that_comes_before_the_second_message_takes_its_place(self):
        self.goes_on()
        self.told()
        self.say(5, said(records.MORE_WORDS))
        self.goes_on(open=0)
        self.assertEqual(self.passes(), [self.meeting()["id"]])
        self.assertIsNone(self.told())

    def test_it_writes_what_comes_too_late_for_a_message(self):
        """After an absence of more than a day, for example."""
        self.now = BEGAN + 6 * P + records.RECENT + 1
        self.assertIsNone(self.told())
        self.assertEqual(self.passes(), [self.meeting()["id"]])

    def test_it_writes_the_record_that_three_runs_did_not_bring(self):
        for _ in range(records.TRIES):
            self.once()
            self.now += records.TRY_SECONDS
        self.once()
        self.assertEqual((len(self.made()), self.takes()), (3, [self.meeting()["id"]]))
        self.assertEqual(self.passes(), [self.meeting()["id"]])
        self.assertIsNone(self.told())

    def test_a_pass_at_the_same_moment_brings_no_second_job(self):
        """The meeting has been handed out and its run has not written yet. Both write its record,
        and the later one replaces the earlier."""
        self.once()
        [job] = self.made()
        self.assertEqual(self.passes(), [self.meeting()["id"]])
        self.assertEqual(self.rows("how"), [("written",)])
        written = self.write(self.run_of(job["id"]), self.meeting()["id"])
        self.assertTrue(written["replaced"])
        self.now += 2 * records.TRY_SECONDS
        self.assertIsNone(self.told())
        self.assertEqual((len(self.made()), self.takes()), (1, []))


for _name in dir(their.WithTheServer):    # which are run where they stand
    if _name.startswith("test_"):
        setattr(Beside, _name, None)


if __name__ == "__main__":
    unittest.main()
