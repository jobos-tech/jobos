"""The toolsets of the daily job: the plugin's own and none of an MCP server, also for a job that an
earlier version of the plugin made."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jobos import hermes_plugin
from jobos.hermes_plugin import evening
from tests.test_hermes_plugin_evening import Context, Cron, load


class Kept(Cron):
    """The stand-in for `ctx.cron` with the file in which Hermes keeps its jobs, `cron/jobs.json`
    of the agent's home. A job's answers are beside it, in the job's `output_dir`. The file is
    what tells a job's toolsets: `ctx.cron` has no call that does."""

    def __init__(self, home):
        super().__init__()
        self.file = home / "cron" / "jobs.json"
        self.file.parent.mkdir()
        self.written_as = None      # what the file holds in the place of the jobs

    def list_jobs(self):
        for job_id, job in self.jobs.items():
            job["output_dir"] = str(self.file.parent / "output" / job_id)
        jobs = [{"id": job["id"], "name": job["name"], "deliver": job["deliver"],
                 "enabled_toolsets": self.toolsets[job["id"]]} for job in self.jobs.values()]
        self.file.write_text(self.written_as or json.dumps(
            {"jobs": jobs, "updated_at": "2026-03-14T10:15:00+00:00"}), encoding="utf-8")
        return super().list_jobs()


class Loads(unittest.TestCase):
    """What the loads of the plugin make of the job, with a time set for the daily pass."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cron = Kept(Path(tmp.name))
        self.now = datetime.now(timezone.utc)

    def load(self, setting="18:30"):
        """Have Hermes load the plugin. Returns the calls that changed a job or made one, and
        the warnings."""
        before = set(self.cron.jobs)
        del self.cron.calls[:]
        with self.assertLogs("jobos.hermes_plugin", "WARNING") as logged:
            evening.log.warning("the first, so that there is one")
            loaded = Context({"evening": setting}, self.cron)
            load(loaded)
        self.assertEqual(len(loaded.tools), len(hermes_plugin.TOOLS),
                         "the tools are not registered")
        made = [("made", given) for method, given in self.cron.calls
                if method == "ensure_named" and set(self.cron.jobs) - before]
        return self.cron.written() + made, [each.getMessage() for each in logged.records[1:]]

    def job(self):
        [job] = self.cron.jobs.values()
        return job

    def tools(self):
        return self.cron.toolsets[self.job()["id"]]

    def ran(self, job, ended, following):
        """Write into the job's record when its last run ended and when the next is due, each
        given as the time from now."""
        job["last_run_at"] = None if ended is None else (self.now + ended).isoformat()
        job["next_run_at"] = None if following is None else (self.now + following).isoformat()

    BETWEEN = (timedelta(hours=-19, minutes=4), timedelta(hours=5))
    """A run that was due nineteen hours ago took four minutes. The next is due in five hours."""

    def earlier(self, toolsets=("jobos",), **record):
        """The job of an earlier version of the plugin, between two of its runs."""
        self.load()
        job = self.job()
        self.cron.toolsets[job["id"]] = toolsets and list(toolsets)
        self.ran(job, *self.BETWEEN)
        job |= record
        return job

    def test_a_new_job_has_the_plugins_tools_and_those_of_no_mcp_server(self):
        [(_, given)], warnings = self.load()
        self.assertEqual((given["enabled_toolsets"], warnings), (("jobos", "no_mcp"), []))
        self.assertEqual((self.tools(), evening.TOOLSETS), (("jobos", "no_mcp"),) * 2)
        self.assertEqual(self.load(), ([], []))

    ANEW = ("The JobOS plugin made the cron job jobos-evening anew, because Hermes gave the "
            "earlier one the tools of every MCP server as well. The answers that Hermes had "
            "saved of its runs are gone.")

    def test_a_job_of_an_earlier_version_is_made_anew_once(self):
        old = self.earlier(deliver="telegram:123456")
        calls, warnings = self.load()
        self.assertEqual([method for method, _ in calls], ["remove", "made"])
        self.assertEqual(calls[0][1], {"job_id": old["id"]})
        new = self.job()
        self.assertNotEqual(new["id"], old["id"])
        self.assertEqual(self.tools(), ("jobos", "no_mcp"))
        # It is the same job otherwise, and is sent where the person had the earlier one sent.
        for key in ("name", "schedule", "prompt", "skills", "state", "deliver"):
            self.assertEqual(new[key], old[key], key)
        self.assertEqual(warnings, [self.ANEW])
        # Neither the next load nor one after the new job's first run changes anything.
        self.assertEqual(self.load(), ([], []))
        self.ran(new, *self.BETWEEN)
        self.assertEqual(self.load(), ([], []))
        self.assertEqual(self.job()["id"], new["id"])

    def test_another_time_goes_into_the_job_that_is_made_anew(self):
        self.earlier()
        calls, _ = self.load("07:05")
        self.assertEqual([method for method, _ in calls], ["remove", "made"])
        self.assertEqual((self.job()["schedule"], self.job()["deliver"]), ("5 7 * * *", "local"))

    def test_a_job_that_a_run_is_due_or_under_way_for_is_left_until_the_run_is_over(self):
        """Removing a job ends its run. Hermes loads the plugin for a run before it says that
        one is executing, and after an update of JobOS that load is often the first."""
        day, minute = timedelta(days=1), timedelta(minutes=1)
        for state, ended, following in (
                ("a run is under way", -day + 4 * minute, day - minute),
                ("its first run is under way", None, day - minute),
                ("it has not run yet", None, 5 * minute),
                ("a run that was missed is under way, hours late", -day - 4 * 60 * minute,
                 day - 5 * 60 * minute),
                ("a run was missed and is still to be made up", -day - 30 * minute, -60 * minute),
                ("the last run ended the moment the next was due", -day + 5 * minute, 5 * minute),
                ("Hermes gives no next run", -5 * minute, None)):
            with self.subTest(state):
                self.cron.jobs.clear()
                old = self.earlier()
                self.ran(old, ended, following)
                self.assertEqual(self.load(), ([], []))
                self.assertEqual((self.job()["id"], self.tools()), (old["id"], ["jobos"]))
                self.ran(old, *self.BETWEEN)
                self.assertEqual([method for method, _ in self.load()[0]], ["remove", "made"])

    def test_a_job_whose_times_cannot_be_read_is_left(self):
        for times in ({"last_run_at": "yesterday"}, {"next_run_at": "soon"},
                      {"last_run_at": 7}, {"last_run_at": "2026-03-14T18:35:00"}):
            with self.subTest(times=times):
                self.cron.jobs.clear()
                old = self.earlier(**times)
                self.assertEqual(self.load(), ([], []))
                self.assertEqual(self.job()["id"], old["id"])
        for key in ("last_run_at", "next_run_at"):
            with self.subTest(missing=key):
                self.cron.jobs.clear()
                old = self.earlier()
                del old[key]
                self.assertEqual(self.load(), ([], []))
                self.assertEqual(self.job()["id"], old["id"])

    def test_it_is_brought_in_line_with_the_rest_while_it_waits(self):
        old = self.earlier(prompt="What an earlier version asked.")
        self.ran(old, None, timedelta(hours=23))
        calls, warnings = self.load("07:05")
        self.assertEqual((calls, warnings), ([("update", {
            "job_id": old["id"], "schedule": "5 7 * * *", "prompt": evening.PROMPT})], []))
        self.ran(old, *self.BETWEEN)
        self.assertEqual([method for method, _ in self.load("07:05")[0]], ["remove", "made"])

    def test_a_job_that_is_paused_is_not_made_anew(self):
        """The new one would run, and a job that the person paused stays paused."""
        old = self.earlier(state="paused", paused_reason="Away until the first.")
        self.assertEqual(self.load(), ([], []))
        self.assertEqual((self.job()["id"], self.job()["state"]), (old["id"], "paused"))
        # Of a pass that was off and gets a time again, the job is resumed first.
        self.cron.jobs.clear()
        old = self.earlier()
        self.assertEqual([method for method, _ in self.load("")[0]], ["pause"])
        self.assertEqual([method for method, _ in self.load()[0]], ["resume"])
        self.assertEqual([method for method, _ in self.load()[0]], ["remove", "made"])

    def test_more_than_one_job_of_an_earlier_version_become_one_that_is_made_anew(self):
        old = self.earlier()
        twin = self.cron.twin(old["id"])
        calls, warnings = self.load()
        self.assertEqual([(method, given.get("job_id")) for method, given in calls],
                         [("remove", twin), ("remove", old["id"]), ("made", None)])
        self.assertEqual((self.tools(), len(warnings), warnings[-1]),
                         (("jobos", "no_mcp"), 2, self.ANEW))

    def test_a_job_without_a_list_of_its_own_and_one_with_an_empty_one_are_made_anew(self):
        """The first has every toolset that scheduled jobs are given, and the second no tool."""
        for toolsets in (None, [], ["jobos", "terminal"], ["jobos", "mcp-files"]):
            with self.subTest(toolsets=toolsets):
                self.cron.jobs.clear()
                self.earlier(toolsets)
                self.assertEqual([method for method, _ in self.load()[0]], ["remove", "made"])
                self.assertEqual(self.tools(), ("jobos", "no_mcp"))

    def test_a_file_that_does_not_tell_the_toolsets_leaves_the_job(self):
        old = self.earlier()
        entry = {"id": old["id"], "enabled_toolsets": ["jobos"]}
        for holds in ("", "{", "[]", "7", "{}", '{"jobs": {}}', '{"jobs": [7]}',
                      json.dumps([entry]), json.dumps({"jobs": [entry | {"id": "another"}]}),
                      json.dumps({"jobs": [{"id": old["id"]}]}),
                      json.dumps({"jobs": [entry | {"enabled_toolsets": 7}]})):
            with self.subTest(holds=holds):
                self.cron.written_as = holds or " "
                self.assertEqual(self.load(), ([], []))
                self.assertEqual(self.job()["id"], old["id"])
        # The control: the same entry in the form that Hermes writes.
        self.cron.written_as = json.dumps({"jobs": [entry]})
        self.assertEqual([method for method, _ in self.load()[0]], ["remove", "made"])

    def test_a_record_that_names_no_directory_of_answers_leaves_the_job(self):
        for output_dir in ("", "output", None):
            with self.subTest(output_dir=output_dir):
                self.assertFalse(evening.has_more_tools({"id": "a", "output_dir": output_dir}))
        self.assertFalse(evening.has_more_tools({"id": "a"}))

    def test_a_file_that_is_not_there_or_cannot_be_opened_leaves_the_job(self):
        record = {"id": "a", "output_dir": str(self.cron.file.parent / "output" / "a")}
        for state in ("not there", "a directory"):
            with self.subTest(state):
                try:
                    self.assertFalse(evening.has_more_tools(record))
                except OSError as error:
                    self.fail(f"the load of the plugin is told: {error!r}")
                self.cron.file.mkdir(exist_ok=True)

    def test_what_fails_on_the_way_is_one_warning_and_the_next_load_goes_on(self):
        old = self.earlier()
        self.cron.raises = {"remove": RuntimeError("no scheduler")}
        calls, warnings = self.load()
        self.assertEqual(([method for method, _ in calls], self.job()["id"]),
                         (["remove"], old["id"]))
        self.assertEqual(warnings, [
            "The JobOS plugin could not make the cron job jobos-evening anew (RuntimeError: no "
            "scheduler). Its tools work all the same."])
        # Removed, and none made in its place: the next load makes one.
        self.cron.raises = {"ensure_named": RuntimeError("no scheduler")}
        self.assertEqual(self.load()[1], [
            "The JobOS plugin could not make the cron job jobos-evening (RuntimeError: no "
            "scheduler). Its tools work all the same."])
        self.assertEqual(self.cron.jobs, {})
        self.cron.raises = {}
        self.assertEqual([method for method, _ in self.load()[0]], ["made"])
        self.assertEqual(self.tools(), ("jobos", "no_mcp"))


if __name__ == "__main__":
    unittest.main()
