"""`jobos server usage`: what a person is shown of what the models of a job's agent took
(`jobos.server.usage_cli`).

The command opens the records of a home of its own, beside no server. The lines are those of
`tests.test_usage_server`, with made-up numbers and names, and the clocks that change are the
made-up ones of `tests.clock_case`.
"""

import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

from jobos import cli, files, hermes, paths
from jobos.server import agent_state, run, usage, usage_cli
from jobos.server.store import Store
from tests.clock_case import CASES, NOBODYS_ZONE
from tests.documents import read
from tests.test_clock import own_clock, package, zone_file, zones
from tests.test_usage_server import COUNTS, DAY, NOW, Running, counted, leave, lie, line

HOUR = 3600

TODAY = 1_773_446_400
"""2026-03-14 00:00:00 UTC, a Saturday: the beginning of the day of `NOW`."""

NOTHING = dict.fromkeys(COUNTS)
"""The counts of a request that came back without any."""

CASE = {case.name: case for case in CASES}

COUNTED = ("JobOS counts what this job's agent asks of a model in Hermes. An agent that reaches "
           "JobOS through `jobos mcp` asks its model by itself, and is not in here.\n")
"""What stands behind the day since which a job is counted."""

UTC = "Times are acme's clock, UTC.\n"

SHOWN = (
    "AI usage of acme, 2026-03-08 to 2026-03-14.\n"
    "\n"
    "                              requests   new input   cached input   output\n"
    "Your chats                           6      49,504      1,204,500    1,560+\n"
    "The daily pass                       1      41,870        286,940    6,604\n"
    "Other scheduled jobs                 0           0              0        0\n"
    "All                                  7      91,374      1,491,440    8,164+\n"
    "\n"
    "By model\n"
    "example-api example-large-1          6      49,504      1,204,500    1,560+\n"
    "example-api example-small-1          1      41,870        286,940    6,604\n"
    "\n"
    "By day, new input and output together\n"
    "2026-03-08  Sun         0\n"
    "2026-03-09  Mon    32,704\n"
    "2026-03-10  Tue         0\n"
    "2026-03-11  Wed         0\n"
    "2026-03-12  Thu    18,000+\n"
    "2026-03-13  Fri    48,474\n"
    "2026-03-14  Sat       360\n"
    "\n"
    "3 of the requests of your chats were side requests of Hermes: vision 2 (1 got no answer), "
    "approval 1.\n"
    "Of the other requests, 1 got no answer. It was in your chats on 2026-03-12 at 09:14: the "
    "provider's limit was reached.\n"
    "1 request came back without all of its counts. What it gave is in the sums, and a + marks "
    "each sum that is too low by the rest.\n"
    f"Counted since 2026-02-27. {COUNTED}{UTC}")
"""What the command prints of the requests of `WhatItPrints`, which the guide shows as well."""


def small(**values):
    """A request that took little: 100 tokens of new input, none from a cache and 20 of output."""
    return line(**{"new": 100, "cached": 0, "written": 0, "output": 20, **values})


class Command(unittest.TestCase):
    """A home of its own with the records of the jobs `acme` and `globex`, and no server. The job
    `acme` goes by UTC. The command is asked at the moment `self.now`."""

    maxDiff = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(files.patiently, tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": tmp.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())
        self.directory = self.dirs.state / "usage"
        self.now = NOW
        with self.records() as store:
            store.add_job("acme", "Acme Ltd")
            store.add_job("globex")
        self.zone("UTC")

    @contextlib.contextmanager
    def records(self):
        """The records, as one more program opens them whose clock is the test's."""
        store = Store(run.store_path(self.dirs), clock=lambda: self.now)
        try:
            yield store
        finally:
            store.close()

    def zone(self, name):
        """Give the job `acme` this time zone, or none. It is written into the records past the
        command that sets it, so that no change is noted."""
        with self.records() as store, store.transaction() as db:
            db.execute("DELETE FROM job_settings WHERE job = 'acme' AND name = 'zone'")
            if name:
                db.execute("INSERT INTO job_settings VALUES ('acme', 'zone', ?, 5.0, 1)", (name,))

    @contextlib.contextmanager
    def clock_of(self, case):
        """The job has a time zone whose clock, in the database of this computer, is that of a
        case."""
        self.zone(NOBODYS_ZONE)
        with zones({NOBODYS_ZONE: zone_file(case)}):
            yield

    def left(self, *lines):
        """Leave these lines in the directory, as the plugin does."""
        for wrote in lines:
            lie(self.dirs.state, json.dumps(wrote).encode("utf-8"), wrote["id"])

    def took(self, *lines):
        """Have these lines taken in by a program whose clock is the test's."""
        self.left(*lines)
        with self.records() as store:
            while store.usage.take(self.dirs.state):
                pass

    def asked(self, *edges, job="acme"):
        """What the records answer for these edges."""
        with self.records() as store:
            return store.usage.asked(job, list(edges), self.dirs.state)

    def command(self, *words):
        """Run `jobos server usage` with these words at the moment `self.now`. Its status, what it
        printed and what it printed as an error."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(usage_cli.time, "time", lambda: self.now), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                status = cli.main(["server", "usage", *words])
            except SystemExit as ended:
                status = ended.code
        return status, out.getvalue(), err.getvalue()

    def printed(self, *words):
        """What the command prints where it does not fail."""
        status, out, err = self.command(*words)
        self.assertEqual((status, err), (0, ""), out)
        return out

    def under(self, head, *words):
        """The lines that the command prints under the line `head`, up to the next empty one."""
        lines = self.printed(*words).split("\n")
        first = lines.index(head) + 1
        return lines[first:lines.index("", first)]

    def sentences(self, *words):
        """The lines under the last empty line: the sentences, and whose clock it is."""
        return self.printed(*words).rstrip("\n").split("\n\n")[-1].split("\n")


class WhatItPrints(Command):
    def test_it_prints_the_requests_and_the_tokens_of_the_last_seven_days(self):
        """By what they were for, by model and by day, the command itself having taken the lines
        in. The job `globex` and the days before the seven are not in the sums."""
        beside = {"new": 150, "written": 0, "cached": 2250, "output": 30}
        self.left(
            line(at=TODAY - 5 * DAY + 9 * HOUR, new=31_000, written=204, cached=1_000_000,
                 output=1500),
            line(at=TODAY - 2 * DAY + 9 * HOUR + 14 * 60 + 30.5, ended="limit", **NOTHING),
            line(at=TODAY - 2 * DAY + 10 * HOUR, new=18_000, written=0, cached=200_000,
                 output=None),
            line(at=TODAY + 8 * HOUR, task="vision", ended="time", **NOTHING),
            line(at=TODAY + 8 * HOUR + 60, task="approval", **beside),
            line(at=TODAY + 8 * HOUR + 120, task="vision", **beside),
            line(at=TODAY - DAY + 18.5 * HOUR, what="daily_pass", model="example-small-1",
                 new=41_870, written=0, cached=286_940, output=6604),
            line(at=TODAY - 15 * DAY + 12 * HOUR),
            line(at=TODAY - 7 * DAY + 23 * HOUR, new=7, written=7, cached=7, output=7),
            line(at=TODAY + 9 * HOUR, job="globex", new=5, written=5, cached=5, output=5))
        self.assertEqual(self.printed("acme"), SHOWN)
        self.assertEqual(os.listdir(self.directory), ["waiting"], "every line was taken in")

    def test_the_guide_shows_these_lines_as_the_command_prints_them(self):
        """Its example is the output above. A sentence that is longer than the page is broken
        there, and a line that goes on begins with a small letter and has no columns."""
        block = read("docs/agents.md").split("```\nAI usage of acme,", 1)[1]
        lines = []
        for shown in f"AI usage of acme,{block.split('```', 1)[0]}".split("\n"):
            if shown[:1].islower() and "  " not in shown:
                lines[-1] += f" {shown}"
            else:
                lines.append(shown)
        self.assertEqual("\n".join(lines), SHOWN)

    def test_the_command_says_so_where_nothing_was_counted_and_where_there_is_no_such_job(self):
        self.took(small())
        self.assertEqual(self.command("globex"), (0, (
            "Nothing has been counted for globex yet. JobOS counts what the job's agent asks of a "
            "model in Hermes, from the next start of Hermes after: jobos hermes install globex\n"),
            ""))
        self.assertEqual(self.command("nowhere"),
                         (1, "", 'jobos: there is no job called nowhere. Your jobs are acme '
                                 '("Acme Ltd") and globex.\n'))
        for words in (("globex", "--days", "30"), ("globex", "--day", "2026-03-12")):
            self.assertTrue(self.printed(*words).startswith("Nothing has been counted for globex"))

    def test_a_job_that_has_its_agent_is_not_to_be_given_to_one_again(self):
        """Whoever has done both would do them again, and read the same."""
        home = self.dirs.state / "hermes"
        home.mkdir()
        files.write_json(hermes.agents_file(self.dirs),
                         [{"home": str(home), "profile": None, "job": "globex"}])
        self.assertEqual(self.command("globex"), (0, (
            "Nothing was asked of a model through the agent of globex yet. JobOS counts what it "
            "asks, from the next start of Hermes after it was given the job.\n"), ""))
        self.assertEqual(self.printed("acme"), (
            "Nothing has been counted for acme yet. JobOS counts what the job's agent asks of a "
            "model in Hermes, from the next start of Hermes after: `hermes profile create acme`, "
            "and then `jobos hermes install acme --profile acme`\n"), "that agent works for globex")
        with mock.patch.object(agent_state, "told", return_value={"has": agent_state.OTHER}):
            self.assertIn("jobos hermes install globex", self.printed("globex"),
                          "no other agent leaves a line for its requests")

    def test_a_model_that_is_not_there_is_told_with_what_changes_it(self):
        self.took(line(what="meetings", model="moon-1", ended="model", **NOTHING))
        says = "the provider does not have this model."
        self.assertIn(f": {says}\n", self.printed("acme"))
        with mock.patch.object(agent_state, "told", return_value={
                "has": agent_state.HERMES, "models": {"moon-1": "`do this` changes it."}}):
            self.assertIn(f": {says} `do this` changes it.\n", self.printed("acme"))
            self.assertNotIn("do this", self.printed("acme", "--json"))

    def test_what_is_told_of_all_jobs_stands_under_the_sentence_that_nothing_was_counted(self):
        """Either can be why the job has no request. They name a day, so the line that says whose
        clock it is follows them, and the sentence stands alone where neither is there."""
        nothing = {job: self.printed(job) for job in ("acme", "globex")}
        self.assertEqual([said.count("\n") for said in nothing.values()], [1, 1])
        untold = ("2 requests of this computer's Hermes could not be told to a job, and are in no "
                  "job's sums. The last was on 2026-03-11.\n")
        lost = ("At least 1 request was not counted, on 2026-03-12: the server was stopped and too "
                "many waited, or the disk took no more.\n")
        self.directory.mkdir()
        for name, size, at, said in (("unattributed", 2, TODAY - 2.5 * DAY, untold),
                                     ("dropped", 1, TODAY - 1.5 * DAY, untold + lost)):
            (self.directory / name).write_bytes(b"." * size)
            os.utime(self.directory / name, (NOW, at))
            with self.subTest(name):
                self.assertEqual(self.printed("acme"), nothing["acme"] + said + UTC)
                self.assertEqual(self.printed("globex"), nothing["globex"] + said,
                                 "a job without a time zone has no such line")
        (self.directory / "unattributed").unlink()
        self.assertEqual(self.printed("acme", "--day", "2026-03-13"), nothing["acme"] + lost + UTC)

    def test_a_job_that_was_counted_and_has_no_request_in_the_period_has_its_sums_of_nothing(self):
        self.took(small(at=TODAY - 40 * DAY))
        self.assertEqual(self.printed("acme", "--days", "2"), (
            "AI usage of acme, 2026-03-13 to 2026-03-14.\n"
            "\n"
            "                       requests   new input   cached input   output\n"
            "Your chats                    0           0              0        0\n"
            "The daily pass                0           0              0        0\n"
            "Other scheduled jobs          0           0              0        0\n"
            "All                           0           0              0        0\n"
            "\n"
            "By day, new input and output together\n"
            "2026-03-13  Fri    0\n"
            "2026-03-14  Sat    0\n"
            "\n"
            f"Counted since 2026-02-02. {COUNTED}{UTC}"))

    def test_the_columns_are_as_wide_as_their_largest_number_and_their_longest_name(self):
        """The name of a model is the longest here, with 48 characters, and the largest numbers
        have 17: the new input of all requests has two more than that of the first line. Three
        blanks stand between two columns."""
        self.took(line(new=10 ** 12 - 1, written=0, cached=10 ** 12, output=10 ** 12,
                       provider="a-provider-with-a-long-name", model="and-a-model-with-one"),
                  *(small(what="scheduled") for _ in range(1234)))
        large = "1,000,000,000,000"
        rows = [("", "requests", "new input", "cached input", "output"),
                ("Your chats", "1", "999,999,999,999", large, large),
                ("Other scheduled jobs", "1,234", "123,400", "0", "24,680"),
                ("The daily pass", "0", "0", "0", "0"),
                ("All", "1,235", "1,000,000,123,399", large, "1,000,000,024,680"),
                (),
                ("By model",),
                ("a-provider-with-a-long-name and-a-model-with-one", "1", "999,999,999,999",
                 large, large),
                ("example-api example-large-1", "1,234", "123,400", "0", "24,680"),
                ()]
        lines = self.printed("acme", "--days", "1").split("\n")
        self.assertEqual(lines[2:12], [
            f"{row[0]:48}   {row[1]:>8}   {row[2]:>17}   {row[3]:>17}   {row[4]:>17}".rstrip()
            if len(row) > 1 else "".join(row) for row in rows])
        self.assertEqual(lines[12:14], ["By day, new input and output together",
                                        "2026-03-14  Sat    2,000,000,148,079"])

    def test_a_plus_marks_each_sum_that_a_request_left_too_low_and_no_other(self):
        """A count that is missing of new input, of what was written to the cache, of cached input
        and of output, each in a request of its own word, model and day."""
        self.took(
            small(at=TODAY - 3 * DAY, new=None, model="m1"),
            small(at=TODAY - 2 * DAY, what="daily_pass", written=None, model="m2"),
            small(at=TODAY - DAY, what="scheduled", cached=None, model="m3"),
            small(at=TODAY, what="upkeep", output=None, model="m4"),
            small(at=TODAY, what="whole", model="m5"),
            small(at=TODAY - 4 * DAY, what="whole", ended="error", **NOTHING))
        printed = self.printed("acme", "--days", "5")
        self.assertEqual([line.split("  ")[0] + " " + " ".join(line.split()[-4:])
                          for line in printed.split("\n")[3:9]], [
            "The daily pass 1 100+ 0 20",
            "Other scheduled jobs 1 100 0+ 20",
            "whole 2 100 0 20",
            "upkeep 1 100 0 0+",
            "Your chats 1 0+ 0 20",
            "All 6 400+ 0+ 80+"])
        self.assertEqual([" ".join(line.split()) for line in self.under("By model", "acme",
                                                                         "--days", "5")], [
            "example-api m2 1 100+ 0 20", "example-api m3 1 100 0+ 20",
            "example-api m5 1 100 0 20", "example-api m4 1 100 0 0+",
            "example-api m1 1 0+ 0 20", "example-api example-large-1 1 0 0 0"])
        self.assertEqual(self.under("By day, new input and output together", "acme", "--days",
                                    "5"), [
            "2026-03-10  Tue      0", "2026-03-11  Wed     20+", "2026-03-12  Thu    120+",
            "2026-03-13  Fri    120", "2026-03-14  Sat    220+"])
        self.assertIn("4 requests came back without all of their counts. What they gave is in "
                      "the sums, and a + marks each sum that is too low by the rest.\n", printed)

    def test_a_sentence_is_there_only_where_there_was_such_a_request(self):
        self.took(small(at=TODAY - 20 * DAY), small())
        self.assertEqual(self.sentences("acme"), [f"Counted since 2026-02-22. {COUNTED}{UTC}"
                                                  .rstrip("\n").split("\n")[0], UTC.strip()])
        self.assertNotIn("+", self.printed("acme"))

    def test_the_side_requests_of_each_word_have_a_sentence(self):
        self.took(small(task="vision"), small(what="daily_pass", task="title"),
                  small(what="daily_pass", task="title"), small(what="daily_pass", task="web"),
                  small(what="scheduled"), small(what="scheduled", task="x"),
                  small(what="scheduled", task="y"),
                  small(at=TODAY - 9 * DAY, what="scheduled", task="z"))
        self.assertEqual(self.sentences("acme")[:-2], [
            "3 of the requests of the daily pass were side requests of Hermes: title 2, web 1.",
            "2 of the requests of other scheduled jobs were side requests of Hermes: x 1, y 1.",
            "1 of the requests of your chats was a side request of Hermes: vision 1."])

    def test_a_side_request_without_an_answer_is_told_behind_its_name_and_nowhere_else(self):
        """Every question of the chat was answered, and the command says of none that it was
        not."""
        self.took(small(at=TODAY + 60), small(at=TODAY + 3 * HOUR),
                  *(small(at=TODAY + number * HOUR, task="prompt_suggestion", ended="rejected",
                          **NOTHING) for number in range(6)),
                  small(at=TODAY + 90, task="title_generation"),
                  small(what="scheduled", task="vision", ended="limit", **NOTHING))
        self.assertEqual(self.sentences("acme"), [
            "7 of the requests of your chats were side requests of Hermes: prompt_suggestion 6 "
            "(6 got no answer), title_generation 1.",
            "1 of the requests of other scheduled jobs was a side request of Hermes: vision 1 "
            "(1 got no answer).",
            f"Counted since 2026-03-14. {COUNTED}".strip(), UTC.strip()])

    def test_beside_such_a_side_request_the_others_without_an_answer_are_told_apart(self):
        """The sentence begins with the words that say so, for one of them and for more."""
        self.took(small(at=TODAY + 30, task="vision", ended="model", **NOTHING),
                  small(at=TODAY + 60, ended="sign_in", **NOTHING))
        self.assertEqual(self.sentences("acme")[:2], [
            "1 of the requests of your chats was a side request of Hermes: vision 1 (1 got no "
            "answer).",
            "Of the other requests, 1 got no answer. It was in your chats on 2026-03-14 at 00:01: "
            "the provider refused the sign-in."])
        with self.records() as store, store.transaction() as db:
            db.executemany("INSERT INTO usage VALUES (?, 'acme', ?, 'daily_pass', ?, '', '', '', "
                           "'limit', NULL, NULL, NULL, NULL)",
                           [(f"{number:x}".zfill(32), TODAY - 2 * DAY + number,
                             "title" if number % 2 else "") for number in range(4096, 6096)])
        self.assertEqual(self.sentences("acme")[1:3], [
            "1,000 of the requests of the daily pass were side requests of Hermes: title 1,000 "
            "(1,000 got no answer).",
            "Of the other requests, 1,001 got no answer. The last was in your chats on 2026-03-14 "
            "at 00:01: the provider refused the sign-in."])

    def test_of_several_requests_without_an_answer_the_last_is_told(self):
        self.took(small(at=TODAY + 60, ended="sign_in", **NOTHING),
                  small(at=TODAY + 2 * HOUR, what="daily_pass", ended="time", **NOTHING),
                  small(at=TODAY + HOUR, what="scheduled", ended="model", **NOTHING),
                  small(at=TODAY + 3 * HOUR))
        self.assertEqual(self.sentences("acme")[0], (
            "3 requests got no answer. The last was in the daily pass on 2026-03-14 at 02:00: the "
            "provider did not answer in time."))
        self.assertEqual(self.sentences("acme", "--day", "2026-03-13")[0][:13], "Counted since")

    def test_what_was_told_to_no_job_and_what_was_not_counted_stand_before_counted_since(self):
        """Of all jobs together and since counting began, whatever the period is."""
        self.took(small())
        for name, number, at in (("unattributed", 3, TODAY - 12 * DAY + 60),
                                 ("dropped", 12, TODAY - 9 * DAY + 23 * HOUR)):
            for _ in range(number):
                counted(self.directory / name)
            os.utime(self.directory / name, (NOW, at))
        told = [
            "3 requests of this computer's Hermes could not be told to a job, and are in no job's "
            "sums. The last was on 2026-03-02.",
            "At least 12 requests were not counted, the last on 2026-03-05: the server was stopped "
            "and too many waited, or the disk took no more."]
        self.assertEqual(self.sentences("acme"), [
            *told, f"Counted since 2026-03-14. {COUNTED}".strip(), UTC.strip()])
        self.assertEqual(self.sentences("acme", "--days", "1")[:2], told)
        for name in ("unattributed", "dropped"):
            (self.directory / name).write_bytes(b".")
            os.utime(self.directory / name, (NOW, TODAY - 86400.5))
        told = [
            "1 request of this computer's Hermes could not be told to a job, and is in no job's "
            "sums. It was on 2026-03-12.",
            "At least 1 request was not counted, on 2026-03-12: the server was stopped and too "
            "many waited, or the disk took no more."]
        self.assertEqual(self.sentences("acme")[:2], told)
        self.took(small(task="vision"))
        self.assertEqual(self.sentences("acme")[:3], [
            "1 of the requests of your chats was a side request of Hermes: vision 1.", *told],
            "what is of the job itself stands first")
        self.assertTrue(self.printed("globex").startswith("Nothing has been counted for globex"))

    def test_a_name_that_a_later_jobos_wrote_is_printed_as_it_is_and_drives_no_terminal(self):
        with self.records() as store, store.transaction() as db:
            db.execute("INSERT INTO usage VALUES (?, 'acme', ?, 'Later\x1bWord', 'a\x1b[2Jtask', "
                       "'', 'pro\x07vider', 'mo\ndel', 'answered', 1, 1, 1, 1)", ("e" * 32, TODAY))
            db.execute("INSERT INTO usage VALUES (?, 'acme', ?, 'chats', '', '', '', '', "
                       "'filtered', NULL, NULL, NULL, NULL)", ("f" * 32, TODAY + 60))
        printed = self.printed("acme", "--days", "1")
        self.assertNotIn("\x1b", printed)
        self.assertNotIn("\x07", printed)
        self.assertEqual([" ".join(line.split()) for line in printed.split("\n")[3:4]],
                         ["Later\\x1bWord 1 2 1 1"])
        self.assertEqual([" ".join(line.split()) for line in self.under("By model", "acme")],
                         ["pro\\x07vider mo del 1 2 1 1", "not named 1 0 0 0"])
        self.assertEqual(self.sentences("acme")[:2], [
            "1 of the requests of later\\x1bWord was a side request of Hermes: a\\x1b[2Jtask 1.",
            "1 request got no answer. It was in your chats on 2026-03-14 at 00:01: the request "
            "failed."])

    def test_a_model_is_called_by_what_hermes_gave_of_its_provider_and_its_name(self):
        self.took(small(provider="", model="only-a-model", output=4),
                  small(provider="only-a-provider", model="", output=3),
                  small(provider="", model="", output=2))
        self.assertEqual([" ".join(line.split()[:-4]) for line in self.under("By model", "acme")],
                         ["only-a-model", "only-a-provider", "not named"])


class ThePeriod(Command):
    def test_days_takes_1_to_366_and_7_where_it_is_left_out(self):
        self.took(small(at=TODAY - 365 * DAY), small(at=TODAY - 366 * DAY, output=1),
                  small(at=TODAY - 6 * DAY, output=2), small(at=TODAY - 7 * DAY, output=4),
                  small(at=TODAY + 5, output=8))
        by_day = "By day, new input and output together"
        self.assertEqual(usage_cli.DAYS, 7)
        for words, first, days, output in (((), "2026-03-08", 7, "10"),
                                           (("--days", "7"), "2026-03-08", 7, "10"),
                                           (("--days", "8"), "2026-03-07", 8, "14"),
                                           (("--days", "366"), "2025-03-14", 366, "34")):
            printed = self.printed("acme", *words)
            listed = self.under(by_day, "acme", *words)
            with self.subTest(words=words):
                self.assertEqual(printed.split("\n")[0],
                                 f"AI usage of acme, {first} to 2026-03-14.")
                self.assertEqual((len(listed), listed[0][:10], listed[-1][:15]),
                                 (days, first, "2026-03-14  Sat"))
                self.assertEqual(printed.split("\n")[6].split()[-1], output)
        self.assertEqual(self.printed("acme", "--days", "1").split("\n")[0],
                         "AI usage of acme, 2026-03-14.")
        self.assertEqual(self.under(by_day, "acme", "--days", "1"), ["2026-03-14  Sat    108"])
        for wrong in ("0", "367", "-1"):
            self.assertEqual(self.command("acme", "--days", wrong),
                             (1, "", "jobos: --days is a whole number from 1 to 366\n"))
        status, out, err = self.command("acme", "--days", "seven")
        self.assertEqual((status, out), (2, ""))
        self.assertIn("argument --days: invalid int value: 'seven'", err)

    def test_day_gives_one_day_by_its_hours_in_place_of_the_days(self):
        day = TODAY - 2 * DAY
        self.took(small(at=day, output=1), small(at=day + HOUR - 0.25, output=2),
                  small(at=day + 9 * HOUR + 840, what="daily_pass", output=4),
                  small(at=day + 23 * HOUR + 3599.75, output=None),
                  small(at=day - 0.25, output=16), small(at=day + DAY, output=32))
        self.assertEqual(self.printed("acme", "--day", "2026-03-12"), (
            "AI usage of acme, 2026-03-12.\n"
            "\n"
            "                              requests   new input   cached input   output\n"
            "Your chats                           3         300              0        3+\n"
            "The daily pass                       1         100              0        4\n"
            "Other scheduled jobs                 0           0              0        0\n"
            "All                                  4         400              0        7+\n"
            "\n"
            "By model\n"
            "example-api example-large-1          4         400              0        7+\n"
            "\n"
            "By hour, new input and output together\n"
            "0     203\n"
            + "".join(f"{hour:<2}      0\n" for hour in range(1, 9))
            + "9     104\n"
            + "".join(f"{hour}      0\n" for hour in range(10, 23))
            + "23    100+\n"
            "\n"
            "1 request came back without all of its counts. What it gave is in the sums, and a + "
            "marks each sum that is too low by the rest.\n"
            f"Counted since 2026-03-11. {COUNTED}{UTC}"))

    def test_a_day_of_23_and_one_of_25_hours_have_as_many_bars(self):
        """In a zone that the test builds itself. An hour that comes twice is named with its
        offset both times, and a request in each of the two stands in its own line."""
        by_hour = "By hour, new input and output together"
        for name, hours in (("forward at 2:00", 23), ("back at 3:00", 25),
                            ("back by half an hour at 2:00", 25),
                            ("back from 0:01 to 23:01", 26), ("forward at 2:45", 24)):
            case = CASE[name]
            self.setUp()
            self.now = case.ends + 5 * DAY
            self.took(*(small(at=hour.start, output=number)
                        for number, hour in enumerate(case.hours, 1)),
                      small(at=case.begins - 1, output=5000), small(at=case.ends, output=7000))
            with self.subTest(case=name), self.clock_of(case):
                self.assertEqual(len(case.hours), hours)
                listed = self.under(by_hour, "acme", "--day", case.day)
                wide = max(map(len, case.names()))
                self.assertEqual(listed, [f"{called:{wide}}    {100 + number}"
                                          for number, called in enumerate(case.names(), 1)])
                bars = json.loads(self.printed("acme", "--day", case.day, "--json"))["bars"]
                self.assertEqual([(bar["from"], bar["to"]) for bar in bars], list(zip(
                    (hour.start for hour in case.hours),
                    (*(hour.start for hour in case.hours[1:]), case.ends))))
                # Among the days it is one bar, from its first second to that of the next day.
                days = json.loads(self.printed("acme", "--days", "8", "--json"))["bars"]
                self.assertEqual(len(days), 8)
                self.assertEqual((days[1]["from"], days[1]["to"],
                                  days[1]["what"]["chats"]["requests"]),
                                 (case.begins, case.ends, hours))
            self.doCleanups()

    def test_the_last_hour_of_a_day_ends_with_the_day(self):
        """The clock is put forward at half past eleven at night, so the last hour of that day has
        thirty minutes, and what comes after them belongs to the next day."""
        case = CASE["forward from 23:30 to 0:30"]
        before = str(date.fromisoformat(case.day) - timedelta(days=1))
        self.now = case.ends
        self.took(small(at=case.begins - 1, output=1), small(at=case.begins + 600, output=2))
        with self.clock_of(case):
            bars = json.loads(self.printed("acme", "--day", before, "--json"))["bars"]
            self.assertEqual((len(bars), bars[0]["from"], bars[-1]["from"], bars[-1]["to"]),
                             (24, case.begins - 84_600, case.begins - 1800, case.begins))
            self.assertEqual(self.under("By hour, new input and output together", "acme", "--day",
                                        before)[-1], "23    101")

    def test_a_day_that_the_clock_passes_over_has_no_line_and_no_hour(self):
        case = CASE["forward by a day at midnight"]
        self.now = case.ends + DAY + 600
        self.took(small(at=case.begins - 5, output=1), small(at=case.ends, output=2),
                  small(at=case.ends + DAY, output=4))
        with self.clock_of(case):
            self.assertEqual(case.begins, case.ends, "the day has no moment")
            self.assertEqual(self.command("acme", "--day", case.day), (
                1, "", f"jobos: {case.day} has no hour: the clock is put forward over that day\n"))
            printed = self.printed("acme", "--days", "4")
            self.assertEqual(printed.split("\n")[0], "AI usage of acme, 2026-07-09 to 2026-07-12.")
            self.assertEqual(self.under("By day, new input and output together", "acme", "--days",
                                        "4"),
                             ["2026-07-09  Thu    101", "2026-07-11  Sat    102",
                              "2026-07-12  Sun    104"])

    def test_a_text_that_is_no_day_and_a_day_that_is_still_to_come_are_refused(self):
        self.took(small())
        for wrong in ("14.03.2026", "2026-03", "2026-02-30", "noon", ""):
            self.assertEqual(self.command("acme", "--day", wrong),
                             (1, "", f"jobos: not a day: {wrong} (try 2026-03-13)\n"))
        self.assertEqual(self.command("acme", "--day", "2026-03-15"),
                         (1, "", "jobos: 2026-03-15 is still to come\n"))
        self.assertEqual(self.command("acme", "--day", "2026-03-14")[0], 0)
        self.assertEqual(self.command("acme", "--day", "0001-01-01")[0], 0)
        status, out, err = self.command("acme", "--day", "2026-03-12", "--days", "3")
        self.assertEqual((status, out), (2, ""))
        self.assertIn("not allowed with argument", err)

    def test_the_days_are_those_of_the_jobs_clock_and_the_last_line_says_whose_it_is(self):
        """Its clock is three hours and eleven minutes ahead of UTC, so its day begins at 20:49
        by UTC, and so does today."""
        case = CASE["forward at 2:00"]
        begins = TODAY - case.before
        self.took(small(at=begins - 1, output=1), small(at=begins, output=2),
                  small(at=begins + DAY - 1, output=4), small(at=begins + DAY, output=8))
        by_day = "By day, new input and output together"
        with self.clock_of(case):
            self.assertEqual(self.under(by_day, "acme", "--days", "2"),
                             ["2026-03-13  Fri    101", "2026-03-14  Sat    206"])
            self.assertEqual(self.sentences("acme")[-2:], [
                f"Counted since 2026-03-13. {COUNTED}".strip(),
                f"Times are acme's clock, {NOBODYS_ZONE}."])
            self.assertEqual(self.under("By hour, new input and output together", "acme", "--day",
                                        "2026-03-14")[::23], ["0     102", "23    104"])
            self.now = begins + DAY
            self.assertEqual(self.under(by_day, "acme", "--days", "2"),
                             ["2026-03-14  Sat    206", "2026-03-15  Sun    108"])
            self.now -= 1
            self.assertEqual(self.command("acme", "--day", "2026-03-15"),
                             (1, "", "jobos: 2026-03-15 is still to come\n"))

    def test_a_time_that_comes_twice_is_printed_with_its_offset(self):
        case = CASE["back at 3:00"]
        self.now = case.ends - 60
        self.took(small(at=case.change - 600, ended="limit", **NOTHING))
        with self.clock_of(case):
            self.assertEqual(self.sentences("acme")[0], (
                "1 request got no answer. It was in your chats on "
                f"{case.written(case.change - 600, '%Y-%m-%d at %H:%M ')}: the provider's limit "
                "was reached."))
            self.took(small(at=case.change + 3 * HOUR, ended="limit", **NOTHING))
            self.assertIn(f"The last was in your chats on {case.day} at 05:00: the provider's",
                          self.sentences("acme")[0])

    def test_a_job_without_a_zone_goes_by_this_computers_clock_and_names_no_clock(self):
        case = CASE["forward at 2:00"]
        begins = TODAY - case.before
        self.took(small(at=begins - 1, output=1), small(at=begins, output=2))
        self.zone(None)
        with own_clock(case):
            self.assertEqual(self.under("By day, new input and output together", "acme",
                                        "--days", "2"),
                             ["2026-03-13  Fri    101", "2026-03-14  Sat    102"])
            self.assertEqual(self.sentences("acme"),
                             [f"Counted since 2026-03-13. {COUNTED}".strip()])

    def test_where_the_zone_is_not_known_it_goes_by_this_computers_clock_and_says_so(self):
        case = CASE["forward at 2:00"]
        self.took(small(at=TODAY - case.before - 1, output=1))
        self.zone(NOBODYS_ZONE)
        others = {"Nowhere/Town": zone_file(CASE["back at 3:00"])}
        with zones(others), package(others), own_clock(case):
            self.assertEqual(self.under("By day, new input and output together", "acme",
                                        "--days", "2"),
                             ["2026-03-13  Fri    101", "2026-03-14  Sat      0"])
            self.assertEqual(self.sentences("acme")[-1], (
                "Times are this computer's clock: its database of time zones does not have "
                f"{NOBODYS_ZONE}."))


class ForAProgram(Command):
    def test_with_json_it_prints_the_answer_that_the_request_gives_for_the_same_edges(self):
        self.took(small(at=TODAY - 3 * DAY, task="vision"),
                  small(at=TODAY - 2 * DAY + 5 * HOUR, ended="limit", **NOTHING),
                  small(at=TODAY + 60, what="daily_pass", output=None))
        (self.directory / "dropped").write_bytes(b"..")
        days = [TODAY + back * DAY for back in range(-6, 2)]
        self.assertEqual(json.loads(self.printed("acme", "--json")),
                         json.loads(json.dumps(self.asked(*days))))
        self.assertEqual(json.loads(self.printed("acme", "--days", "2", "--json")),
                         json.loads(json.dumps(self.asked(*days[-3:]))))
        hours = [TODAY - 2 * DAY + hour * HOUR for hour in range(25)]
        answer = json.loads(self.printed("acme", "--day", "2026-03-12", "--json"))
        self.assertEqual(answer, json.loads(json.dumps(self.asked(*hours))))
        self.assertEqual((len(answer["bars"]), answer["all"]["requests"], answer["waiting"],
                          answer["dropped"]["number"]), (24, 1, 0, 2))
        self.assertTrue(self.printed("acme", "--json").startswith('{\n  "since": '))

    def test_it_is_the_same_whatever_zone_the_job_has_but_for_its_edges(self):
        self.took(small(at=TODAY + 60))
        answer = json.loads(self.printed("acme", "--days", "1", "--json"))
        case = CASE["forward at 2:00"]
        with self.clock_of(case):
            other = json.loads(self.printed("acme", "--days", "1", "--json"))
        self.assertEqual([(bar["from"], bar["to"]) for bar in other["bars"]],
                         [(TODAY - case.before, TODAY + DAY - case.before)])
        self.assertEqual({**other, "bars": None}, {**answer, "bars": None})

    def test_before_anything_was_counted_it_prints_the_answer_of_nothing(self):
        answer = json.loads(self.printed("globex", "--json"))
        self.assertEqual((answer["since"], answer["all"]["requests"], len(answer["bars"])),
                         (None, 0, 7))
        self.assertEqual(self.command("nowhere", "--json"),
                         (1, "", 'jobos: there is no job called nowhere. Your jobs are acme '
                                 '("Acme Ltd") and globex.\n'))


class TakingIn(Command):
    def test_it_takes_in_until_nothing_waits_and_needs_no_server(self):
        self.left(*(small() for _ in range(450)), small(job="globex"))
        self.assertEqual(self.printed("acme").split("\n")[6].split()[:2], ["All", "450"])
        self.assertEqual(os.listdir(self.directory), ["waiting"])
        self.assertEqual((self.directory / "waiting").stat().st_size, 0)
        self.assertEqual(self.asked(TODAY, TODAY + DAY, job="globex")["all"]["requests"], 1)
        self.assertFalse((self.dirs.state / "server.json").exists(), "no server ran")

    def test_it_takes_in_for_a_program_too(self):
        self.left(*(small() for _ in range(201)))
        answer = json.loads(self.printed("acme", "--json"))
        self.assertEqual((answer["all"]["requests"], answer["waiting"]), (201, 0))

    def test_a_command_that_is_refused_takes_nothing_in(self):
        self.left(small())
        names = sorted(os.listdir(self.directory))
        for words in (("nowhere",), ("acme", "--days", "0"), ("acme", "--day", "2026-03-15"),
                      ("acme", "--day", "never")):
            self.assertEqual(self.command(*words)[0], 1, words)
            self.assertEqual(sorted(os.listdir(self.directory)), names, words)

    def test_where_the_directory_is_missing_it_makes_none(self):
        self.assertTrue(self.printed("acme").startswith("Nothing has been counted for acme yet."))
        self.assertFalse(self.directory.exists())

    def test_what_is_left_alone_does_not_hold_it_up(self):
        """A directory of the name of a line, which no look takes in."""
        self.left(small())
        (self.directory / f"{'d' * 32}.json").mkdir()
        with self.assertLogs("jobos.server", "WARNING"):
            self.assertEqual(self.printed("acme", "--days", "1").split("\n")[6].split()[:2],
                             ["All", "1"])
        self.assertEqual(sorted(os.listdir(self.directory)), [f"{'d' * 32}.json", "waiting"])

    def test_records_that_cannot_be_written_are_said_in_one_line(self):
        self.left(small())
        with mock.patch.object(usage, "_INSERT", "INSERT INTO nowhere VALUES (?)"):
            status, out, err = self.command("acme")
        self.assertEqual((status, out, err.count("\n")), (1, "", 1))
        self.assertTrue(err.startswith("jobos: "), err)
        self.assertEqual(len(os.listdir(self.directory)), 2, "the line is still there")


class BesideAServerThatRuns(Running):
    def test_the_command_counts_what_the_server_has_not_taken_in_yet(self):
        """Both have the records open, and the server has made its first look."""
        self.serve()
        for _ in range(3):
            leave(self.dirs.state, at=TODAY + 60)
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.dirs.state.parent)}), \
                mock.patch.object(usage_cli.time, "time", lambda: NOW), \
                contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["server", "usage", "acme", "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue())["all"]["requests"], 3)
        status, answer = self.ask(f"/v1/owner/jobs/acme/usage?edges={TODAY},{TODAY + DAY}")
        self.assertEqual((status, answer["all"]["requests"], answer["waiting"]), (200, 3, 0))
        self.assertEqual(self.rows(), 3)


if __name__ == "__main__":
    unittest.main()
