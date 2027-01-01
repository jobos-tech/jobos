"""How the agent of a job stands, by the files that Hermes keeps for it, and which answers of the
server tell the page so."""

import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from jobos import connect, files, hermes, paths
from jobos.hermes_plugin import evening, following
from jobos.server import agent_state
from tests.looks_case import Served

NEXT = datetime(2026, 3, 14, 18, 30, tzinfo=timezone.utc)

GATEWAY = "hermes -p default gateway install"
HALF = ", in a terminal that has to stay open"

CONFIG = """\
model:
  default: a-model
plugins:
  enabled:
  - another
  - jobos
  entries:
    another:
      settings:
        records: false
        evening: '07:00'
        note: |
          plugins:
            entries:
              jobos:
                settings:
                  records: false
    jobos:
      allow: true
      settings:
        job: acme
        server: http://127.0.0.1:8760
{settings}
      more: 1
    last:
      settings:
        records: false
cron:
  records: false
"""
"""The settings of an agent in the form in which Hermes's command writes them, with the same names
under other plugins, in a text of several lines and behind those of JobOS."""


class Case(unittest.TestCase):
    """A Hermes agent, `hermes`, that has the job `acme`."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        self.dirs = paths.prepare(paths.dirs({"JOBOS_HOME": str(self.top / "jobos")}))
        self.home = self.top / "hermes"
        (self.home / "cron").mkdir(parents=True)
        self.enterContext(mock.patch.object(hermes, "LAUNCHED", self.top / "launched.plist"))
        self.enterContext(mock.patch.object(hermes, "in_its_terminal", lambda: ""))
        self.agents(self.agent())

    def agent(self, home="hermes", profile=None, job="acme"):
        return {"home": str(self.top / home), "profile": profile, "job": job}

    def agents(self, *listed):
        files.write_json(hermes.agents_file(self.dirs), list(listed))

    def sets(self, **settings):
        """Write settings of the plugin, each as the text that stands behind its name."""
        (self.home / "config.yaml").write_text(CONFIG.replace("{settings}", "\n".join(
            f"        {name}: {value}" for name, value in settings.items())), encoding="utf-8")

    def has(self, *jobs, runs=True):
        """Give Hermes these scheduled jobs, and a scheduler where it `runs`."""
        files.write_json(self.home / "cron" / "jobs.json", {"jobs": list(jobs)})
        (self.home / "cron" / "ticker_heartbeat").write_text(
            f"{time.time() if runs else 0} {os.getpid()}")

    def passes(self, **more):
        return {"id": "j_1", "name": evening.NAME, "enabled": True, "state": "scheduled",
                "next_run_at": NEXT.isoformat(), **more}

    def stands(self, job="acme"):
        return agent_state.told(self.dirs, job)

    def daily(self):
        return self.stands()["daily"]

    def meetings(self):
        return self.stands()["meetings"]


class Agents(Case):
    def test_a_job_without_an_agent_and_the_command_that_gives_it_to_one(self):
        nobody = {"has": None, "meetings": {"stands": "none", "does": "jobos hermes install acme"},
                  "daily": {"stands": "none", "does": "jobos hermes install acme", "at": None}}
        self.agents()
        self.assertEqual(self.stands(), nobody)
        self.agents(self.agent(home="gone"))
        self.assertEqual(self.stands(), nobody, "its home is not there any more")

    def test_an_agent_of_another_job_is_left_there_and_this_job_gets_one_of_its_own(self):
        gives = "jobos hermes install globex --profile globex"
        its_own = {"has": None, "makes": "hermes profile create globex",
                   "meetings": {"stands": "none", "does": gives},
                   "daily": {"stands": "none", "does": gives, "at": None}}
        self.assertEqual(self.stands("globex"), its_own)
        files.write_json(connect.entries_file(self.dirs), [
            {"agent": "codex", "job": "globex", "file": str(self.top / "f"), "made": {}}])
        self.assertEqual(self.stands("globex"), its_own | {"has": "other"})
        self.assertNotIn("makes", self.stands("acme"))

    def test_another_agent_than_hermes_has_the_job_and_comes_by_itself_with_nothing(self):
        self.agents()
        files.write_json(connect.entries_file(self.dirs), [
            {"agent": "codex", "job": "globex", "file": str(self.top / "f"), "made": {}}])
        self.assertIsNone(self.stands()["has"])
        self.assertEqual(self.stands("globex"), {
            "has": "other",
            "meetings": {"stands": "none", "does": "jobos hermes install globex"},
            "daily": {"stands": "none", "does": "jobos hermes install globex", "at": None}})
        self.agents(self.agent(job="globex"))
        self.assertEqual(self.stands("globex")["has"], "hermes")

    def test_of_several_the_one_that_was_installed_last_counts(self):
        self.sets(records="true", deliver="local", evening="'18:30'")
        self.has(self.passes())
        (self.top / "other").mkdir()
        self.agents(self.agent("other"), self.agent(profile="work"))
        self.assertEqual(self.daily()["stands"], "comes")
        self.agents(self.agent(), self.agent("other", "work"))
        self.assertEqual(self.stands()["daily"], {
            "stands": "none", "at": None,
            "does": "jobos hermes install acme --profile work --evening 18:30"})


class DailyPass(Case):
    def test_it_comes_at_the_time_that_hermes_has_noted(self):
        self.sets(evening="'18:30'")
        self.has({"id": "j_0", "name": "of the person"}, self.passes())
        self.assertEqual(self.daily(), {"stands": "comes", "does": "", "at": NEXT.timestamp()})
        for noted in (None, "soon", 7):
            with self.subTest(noted=noted):
                self.has(self.passes(next_run_at=noted))
                self.assertEqual(self.daily(), {"stands": "comes", "does": "", "at": None})

    def test_none_is_set_and_the_command_that_sets_one(self):
        none = {"stands": "none", "does": "jobos hermes install acme --evening 18:30", "at": None}
        for settings in ({}, {"evening": "''"}, {"evening": "false"}, {"evening": "1830"}):
            with self.subTest(settings=settings):
                self.sets(**settings)
                self.has({"id": "j_0", "name": "of the person"})
                self.assertEqual(self.daily(), none)
                self.has(runs=False)
                self.assertEqual(self.daily(), none, "a gateway would change nothing")

    def test_one_that_jobos_turned_off_is_none_and_not_one_that_the_person_paused(self):
        off = self.passes(enabled=False, state="paused", paused_reason=evening.PAUSED)
        self.sets(evening="''")
        self.has(off)
        self.assertEqual(self.daily()["stands"], "none")
        (self.home / "config.yaml").unlink()
        self.assertEqual(self.daily()["stands"], "none", "the job alone tells it as well")
        self.sets(evening="''")
        self.has(self.passes(), runs=False)
        self.assertEqual(self.daily()["stands"], "none", "the next gateway pauses it")

    def test_one_that_the_person_paused_and_the_command_that_has_it_go_on(self):
        self.sets(evening="'18:30'")
        paused = self.passes(enabled=False, state="paused", paused_reason="on holiday")
        for runs in (True, False):
            self.has(paused, runs=runs)
            self.assertEqual(self.daily(), {
                "stands": "paused", "does": "hermes cron resume j_1", "at": None})
        self.agents(self.agent(profile="work"))
        self.assertEqual(self.daily()["does"], "hermes -p work cron resume j_1")

    def test_no_gateway_runs(self):
        """Right after it was set there is no job yet either: a gateway makes it at its start."""
        waits = {"stands": "no_gateway", "does": GATEWAY, "at": None}
        self.sets(evening="'18:30'")
        self.has(self.passes(), runs=False)
        self.assertEqual(self.daily(), waits)
        self.has(runs=False)
        self.assertEqual(self.daily(), waits)
        (self.home / "cron" / "jobs.json").unlink()
        (self.home / "cron" / "ticker_heartbeat").unlink()
        self.assertEqual(self.daily(), waits)

    def test_a_gateway_runs_that_has_not_taken_it_over(self):
        again = {"stands": "restart", "does": "hermes -p default gateway restart", "at": None}
        self.sets(evening="'18:30'")
        self.has()
        self.assertEqual(self.daily(), again)
        self.has(self.passes(enabled=False, state="paused", paused_reason=evening.PAUSED))
        self.assertEqual(self.daily(), again)
        with mock.patch.object(hermes, "in_its_terminal", lambda: HALF):
            self.assertEqual(self.daily(), again | {"stands": "stays_open"})

    def test_what_is_said_of_a_terminal_that_has_to_stay_open_is_said_everywhere_alike(self):
        says = agent_state._BUT
        self.assertEqual(says[agent_state.STAYS_OPEN],
                         says[agent_state.RESTART].replace("anew", f"anew{HALF}"))


class Meetings(Case):
    def test_they_are_written_while_they_are_on_and_name_a_place(self):
        self.has()
        for settings in ({"records": "true", "deliver": "local"},
                         {"records": "'on'", "deliver": "telegram:123456"},
                         {"records": "on", "deliver": '"telegram:-100 #1"'},
                         {"deliver": "inbox   # for me", "records": "true  # since May"}):
            with self.subTest(settings=settings):
                self.sets(**settings)
                self.assertEqual(self.meetings(), {"stands": "comes", "does": ""})

    def test_they_are_not_on(self):
        self.has()
        for settings in ({}, {"records": "false", "deliver": "local"}, {"deliver": "local"},
                         {"records": "true"}, {"records": "true", "deliver": "''"},
                         {"records": "true", "deliver": "null"},
                         {"records": "true", "deliver": "origin"}, {"records": "1"},
                         {"records": "# true", "deliver": "local"}):
            with self.subTest(settings=settings):
                self.sets(**settings)
                self.assertEqual(self.meetings(), {
                    "stands": "none", "does": "jobos hermes install acme --records on"})

    def test_they_are_on_and_no_gateway_runs(self):
        self.sets(records="true", deliver="local")
        self.has()
        with mock.patch.object(hermes.running, "alive", lambda pid: False):
            self.assertEqual(self.meetings()["stands"], "no_gateway", "it ended a moment ago")
        self.has(runs=False)
        self.assertEqual(self.meetings(), {"stands": "no_gateway", "does": GATEWAY})
        with mock.patch.object(hermes, "brings_gateway", return_value="gateway start"):
            self.assertEqual(self.meetings()["does"], "hermes -p default gateway start")

    def test_settings_that_are_not_there_or_have_another_form_say_nothing(self):
        """The scheduled jobs still tell of the daily pass."""
        self.has(self.passes())
        path = self.home / "config.yaml"
        for text in (None, "", "plugins: {entries: {jobos: {settings: {records: true}}}}\n",
                     "\0\xff", "jobos:\n  settings:\n    records: true\n"):
            with self.subTest(text=text):
                if text is not None:
                    path.write_text(text, encoding="latin-1")
                self.assertEqual(self.meetings(), {"stands": "unknown", "does": ""})
                self.assertEqual(self.daily()["stands"], "comes")


class Ran(Case):
    """An agent whose records and daily pass are on, by what Hermes notes of its last run."""

    LACKS = {"last_status": "blocked_config",
             "last_error": "[blocked_config] provider credential missing: No provider is set up."}
    COMES = {"stands": "comes", "does": ""}

    def setUp(self):
        super().setUp()
        self.sets(evening="'18:30'", records="true", deliver="local")
        self.written(ago=3600)

    def written(self, ago, name="config.yaml"):
        """Have a file of the agent's settings be this old. It is made where it is not there."""
        file = self.home / name
        file.touch()
        os.utime(file, (time.time() - ago,) * 2)

    def ran(self, ago=60, owner="jobos", **outcome):
        """A job for the record of a meeting that ran so many seconds ago, with this outcome."""
        at = datetime.fromtimestamp(time.time() - ago, timezone.utc).isoformat()
        return {"id": f"j_{ago}", "name": "Meeting of 11:30 to 11:59", "owner_plugin": owner,
                "skills": ["jobos:meeting"], "last_run_at": at, **outcome}


class NoAccount(Ran):
    """Hermes begins no run where no account is signed in, and notes that as the outcome of the last
    one. So nothing comes, whatever is switched on."""

    def lacks(self):
        """Whether both say that no account is signed in, and with which command."""
        meetings, daily = self.meetings(), self.daily()
        if "no_account" not in (meetings["stands"], daily["stands"]):
            return None
        self.assertEqual((meetings["stands"], daily), ("no_account", {**meetings, "at": None}))
        return meetings["does"]

    def test_the_last_run_did_not_begin_for_want_of_one(self):
        self.has(self.passes(), self.ran(**self.LACKS))
        self.assertEqual(self.lacks(), "jobos hermes sign-in")
        self.agents(self.agent(profile="work"))
        self.assertEqual(self.lacks(), "jobos hermes sign-in --profile work")

    def test_the_daily_pass_tells_it_as_well(self):
        self.has({**self.ran(owner=None, **self.LACKS), **self.passes()})
        self.assertEqual(self.lacks(), "jobos hermes sign-in")

    def test_the_last_run_of_the_plugin_is_the_one_that_tells(self):
        for name, jobs in (
                ("a later one began", [self.ran(120, **self.LACKS), self.ran(last_status="ok")]),
                ("it was a job of the person", [self.ran(owner=None, **self.LACKS)]),
                ("it lacked something else", [self.ran(
                    last_status="blocked_config", last_error="[blocked_config] no platform")]),
                ("it began and failed", [self.ran(last_status="error",
                                                  last_error=self.LACKS["last_error"])]),
                ("none has run", [{**self.ran(), "last_run_at": None}])):
            with self.subTest(name):
                self.has(self.passes(), *jobs)
                self.assertIsNone(self.lacks())

    def test_what_the_outcome_of_the_last_run_tells(self):
        """Hermes is asked for the rest by whoever may start a program."""
        for jobs, tells in (
                ([], None), ([self.ran(**self.LACKS)], False), ([self.ran(last_status="ok")], True),
                ([self.ran(last_status="error", last_error="HTTP 401")], True),
                ([self.ran(last_status="blocked_config", last_error="no platform")], None),
                ([self.ran(owner=None, last_status="ok")], None)):
            with self.subTest(jobs=jobs):
                self.has(*jobs)
                self.assertIs(following.has_account(self.home), tells)
        self.has(self.ran(last_status="ok"))
        self.written(ago=10)
        self.assertIsNone(following.has_account(self.home))

    def test_after_a_change_of_the_settings_or_the_accounts_nobody_knows_it(self):
        self.has(self.passes(), self.ran(**self.LACKS))
        for name in ("config.yaml", ".env", "auth.json"):
            with self.subTest(name=name):
                self.written(ago=10, name=name)
                self.assertIsNone(self.lacks())
                self.written(ago=3600, name=name)
                self.assertIsNotNone(self.lacks())

    def test_what_is_off_or_waits_for_a_gateway_is_said_first(self):
        self.has(self.passes(), self.ran(**self.LACKS), runs=False)
        self.assertEqual((self.meetings()["stands"], self.daily()["stands"]), ("no_gateway",) * 2)
        self.sets()
        self.written(ago=3600)
        self.has(self.ran(**self.LACKS))
        self.assertEqual((self.meetings()["stands"], self.daily()["stands"]), ("none",) * 2)


class Failed(Ran):
    """The last run for a record failed, or the last daily pass. Each is told of by itself, for as
    long as nothing has changed since."""

    MOON = ("RuntimeError: HTTP 404: The model `gpt-6-moon` does not exist or you do not have "
            "access to it.")
    STATUS = "`jobos hermes status` says "
    OWN = "It is the agent's own model, and `hermes model` chooses another one."
    SET = ("Hermes's scheduled jobs have a model of their own: `hermes config get cron.model` "
           "shows which, and `hermes config unset cron.model` has them use the agent's own.")

    def setUp(self):
        super().setUp()
        self.models(cron="  model: gpt-6-moon\n")

    def models(self, own="model:\n  default: gpt-6-luna\n", cron=""):
        """Have these lines in the agent's settings, in the place of those on its models."""
        file = self.home / "config.yaml"
        self.sets(evening="'18:30'", records="true", deliver="local")
        file.write_text(file.read_text(encoding="utf-8").replace(
            "model:\n  default: a-model\n", own).replace("cron:\n", f"cron:\n{cron}"),
            encoding="utf-8")
        self.written(ago=3600)

    def failed(self, error=MOON, **more):
        """A run for a record that failed with this error."""
        return self.ran(**{"last_status": "error", "last_error": error, **more})

    def of_day(self, run):
        """The daily pass with what such a run has."""
        return {**run, **self.passes(), "skills": ["jobos:evening"]}

    def told(self, *jobs, of="meetings"):
        """What is told of the last run, or None where that did not fail."""
        self.has(*jobs)
        found = self.stands()[of]
        self.assertEqual("failed" in found, found["stands"] == "failed")
        return found.get("failed")

    def test_it_says_when_and_why_and_what_changes_it(self):
        job = self.failed("RuntimeError: HTTP 429: The usage limit has been reached")
        self.has(self.passes(), job)
        self.assertEqual(self.meetings(), {"stands": "failed", "does": "", "failed": {
            "at": datetime.fromisoformat(job["last_run_at"]).timestamp(),
            "because": "the provider's limit was reached", "then": self.STATUS + "more."}})
        self.agents(self.agent(profile="work"))
        self.assertEqual(self.meetings()["failed"]["then"],
                         "`jobos hermes status --profile work` says more.")

    def test_the_daily_pass_goes_by_its_own_last_run_and_comes_again(self):
        works = self.ran(last_status="ok")
        self.has(self.of_day(self.failed("HTTP 401: Incorrect API key provided.")), works)
        daily = self.daily()
        self.assertEqual((daily["stands"], daily["does"], daily["at"], daily["failed"]["because"]),
                         ("failed", "", NEXT.timestamp(), "the provider refused the sign-in"))
        self.assertEqual(self.meetings(), self.COMES)
        self.has(self.of_day(works), self.failed())
        self.assertEqual(self.daily(), {**self.COMES, "at": NEXT.timestamp()})
        self.assertEqual(self.meetings()["stands"], "failed")

    def test_the_reason_is_that_of_the_usage_and_nothing_that_the_provider_wrote(self):
        """Its words can hold the name of an account, an address or the end of a key."""
        for error, because in (
                ("RuntimeError: HTTP 401: Key sk-stand of user@example.com at 192.0.2.7",
                 "the provider refused the sign-in"),
                ("RuntimeError: HTTP 402: This needs more credits: 192.0.2.7",
                 "the provider's limit was reached"),
                ("RuntimeError: HTTP 504: 192.0.2.7", "the provider did not answer in time"),
                ("RuntimeError: HTTP 400: 192.0.2.7", "the provider refused the request"),
                ("RuntimeError: HTTP 500: 192.0.2.7", ""), ("TimeoutError: 192.0.2.7", ""),
                ("RuntimeError: the proxy at 192.0.2.7 said HTTP 429 to sk-stand", ""),
                (None, ""), (7, "")):
            with self.subTest(error=error):
                told = self.told(self.failed(error))
                self.assertEqual((told["because"], told["then"]),
                                 (because, self.STATUS + ("more." if because else "why.")))
                self.assertNotRegex(json.dumps(self.stands()), "sk-stand|192[.]0|example|credits")

    def test_a_model_that_is_not_there_is_named_with_the_setting_that_names_it(self):
        both = ("Hermes's scheduled jobs have a model of their own: `hermes config get cron.model` "
                "shows which, and `hermes config unset cron.model`, with `hermes config unset "
                "cron.model_provider`, has them use the agent's own.")
        provider = ("Hermes's scheduled jobs have a model provider of their own: `hermes config "
                    "get cron.model_provider` shows which, and `hermes config unset "
                    "cron.model_provider` has them use the agent's own.")
        for models, name, then in (
                ({"cron": "  model: gpt-6-moon\n"}, "gpt-6-moon", self.SET),
                ({"cron": "  model: 'far/gpt-6:free'  # for now\n"}, "far/gpt-6:free", self.SET),
                ({"cron": "  model: a-b\n  model_provider: far\n"}, "a-b", both),
                ({"cron": "  model_provider: far\n"}, "gpt-6-luna", provider),
                ({"cron": "  model: null\n"}, "gpt-6-luna", self.OWN), ({}, "gpt-6-luna", self.OWN),
                ({"own": "model: gpt-6-sun\n"}, "gpt-6-sun", self.OWN),
                ({"own": "model:\n  name: gpt-6-sun\n"}, "gpt-6-sun", self.OWN)):
            with self.subTest(models=models):
                self.models(**models)
                told = self.told(self.failed())
                self.assertEqual((told["because"], told["then"]), (
                    f"the provider does not have the model {name}", then))

    def test_the_models_that_are_set_each_with_what_changes_it(self):
        """A request that got no answer is told by the name of its model."""
        self.has()
        for models, found in (
                ({"cron": "  model: gpt-6-moon\n"},
                 {"gpt-6-moon": self.SET, "gpt-6-luna": self.OWN}),
                ({}, {"gpt-6-luna": self.OWN}), ({"own": ""}, {}),
                ({"cron": "  model: gpt-6-luna\n"}, {"gpt-6-luna": self.SET}),
                ({"cron": "  model: 'a `model`'\n"}, {"gpt-6-luna": self.OWN})):
            with self.subTest(models=models):
                self.models(**models)
                self.assertEqual(self.stands()["models"], found)

    def test_a_name_of_another_form_or_none_is_left_out(self):
        for models in ({"cron": "  model: 'a `model`'\n"}, {"cron": f"  model: {'m' * 121}\n"},
                       {"cron": "  model: true\n"},
                       {"own": ""}, {"own": "model: [a, b]\n"}):
            with self.subTest(models=models):
                self.models(**models)
                self.assertEqual(self.told(self.failed())["because"],
                                 "the provider does not have this model")

    def test_hermes_says_it_in_words_of_its_own_too(self):
        said = self.told(self.failed("RuntimeError: 'gpt-6-moon' isn't available on OpenAI API."))
        self.assertEqual((said["because"], said["then"]),
                         ("the provider does not have the model gpt-6-moon", self.SET))

    def test_a_daily_pass_that_has_a_model_of_its_own(self):
        """Hermes takes that one before the setting for all scheduled jobs."""
        self.agents(self.agent(profile="work"))
        told = self.told(self.of_day(self.failed(model="gpt-6-star")), of="daily")
        self.assertEqual((told["because"], told["then"]), (
            "the provider does not have the model gpt-6-star",
            "This job has a model of its own, and `hermes -p work cron edit j_1 --model NAME` "
            "gives it another one."))

    def test_the_commands_are_for_the_agent_of_the_profile(self):
        self.agents(self.agent(profile="work"))
        self.assertEqual(self.told(self.failed())["then"],
                         self.SET.replace("`hermes ", "`hermes -p work "))
        self.models()
        self.assertEqual(self.told(self.failed())["then"],
                         self.OWN.replace("`hermes ", "`hermes -p work "))

    def test_it_holds_as_long_as_the_last_run_is_the_one_that_failed(self):
        for name, jobs in (
                ("a later one worked", [self.failed(ago=120), self.ran(last_status="ok")]),
                ("none has run", [{**self.failed(), "last_run_at": None}]),
                ("the job of a person", [self.failed(owner=None)]),
                ("a look at a chat", [self.failed(skills=["jobos:reply"])]),
                ("it was done and its message did not arrive",
                 [self.ran(last_status="delivery_failed", last_delivery_error="Chat not found.")]),
                ("an outcome that JobOS does not know", [self.ran(last_status="stopped")]),
                ("an account was missing then", [
                    self.ran(120, **self.LACKS), self.ran(skills=["x"], last_status="ok")])):
            with self.subTest(name):
                self.assertIsNone(self.told(*jobs))
        waits = {**self.ran(), "last_run_at": None, "last_status": None}
        self.assertIsNotNone(self.told(self.ran(120, last_status="ok"), self.failed(), waits))

    def test_after_a_change_of_the_settings_or_the_accounts_nobody_knows_the_next_one(self):
        for name in ("config.yaml", ".env", "auth.json"):
            with self.subTest(name=name):
                self.written(ago=10, name=name)
                self.assertIsNone(self.told(self.failed()))
                self.written(ago=3600, name=name)
                self.assertIsNotNone(self.told(self.failed()))

    def test_one_that_hermes_did_not_begin_for_another_reason_failed_as_well(self):
        told = self.told(self.ran(
            last_status="blocked_config",
            last_error="[blocked_config] delivery platform 'x' is not known."))
        self.assertEqual((told["because"], told["then"]), ("", self.STATUS + "why."))

    def test_what_is_off_or_waits_for_a_gateway_or_an_account_is_said_first(self):
        failed = self.of_day(self.failed())
        self.has(failed, self.failed(), runs=False)
        self.assertEqual((self.meetings()["stands"], self.daily()["stands"]), ("no_gateway",) * 2)
        self.has(failed, self.failed(ago=120), self.ran(**self.LACKS))
        self.assertEqual((self.meetings()["stands"], self.daily()["stands"]), ("no_account",) * 2)
        self.has({**failed, "enabled": False}, self.failed())
        self.assertEqual(self.daily()["stands"], "paused")
        self.sets()
        self.written(ago=3600)
        self.has(failed, self.failed())
        self.assertEqual((self.meetings()["stands"], self.daily()["stands"]), ("none",) * 2)


class Hindered(unittest.TestCase):
    """What a command says of a daily pass that does not come. The page says the same."""

    STANDS = ("none", "paused", "no_gateway", "no_account", "restart")

    def said(self, stands, has="hermes", **more):
        return agent_state.hinders(
            {"has": has, "daily": {"stands": stands, "does": "do this"}, **more})

    def test_the_words_are_those_of_the_page(self):
        page = (Path(agent_state.__file__).parent / "pagefiles" / "agent.js").read_text("utf-8")
        for stands, has in (*((one, "hermes") for one in self.STANDS), ("none", "other"),
                            ("none", None)):
            with self.subTest(stands=stands, has=has):
                said = self.said(stands, has)
                self.assertTrue(said.startswith("The daily pass is to do that, but "), said)
                self.assertTrue(said.endswith(": do this"), said)
                # The page has the two sentences of a job without a Hermes agent apart.
                for words in (said[34:-7],) if has == "hermes" else said[34:-7].split(". "):
                    self.assertIn(words, page)
        self.assertEqual(len({self.said(one) for one in self.STANDS}), 5)
        self.assertIn("but only a Hermes agent has one. ", self.said("none", "other"))
        self.assertIn("but no agent has this job. ", self.said("none", None))

    def test_one_whose_last_run_failed(self):
        for because, why in (("the provider refused the sign-in",
                              ", because the provider refused the sign-in"), ("", "")):
            with self.subTest(because=because):
                daily = {"stands": "failed", "does": "", "at": 7.0,
                         "failed": {"at": 5.0, "because": because, "then": "`do this` says more."}}
                self.assertEqual(agent_state.hinders({"has": "hermes", "daily": daily}), (
                    f"The daily pass is to do that, but its last run failed{why}. `do this` says "
                    "more."))

    def test_one_that_comes_is_nothing_to_say(self):
        self.assertEqual(self.said("comes"), "")

    def test_where_the_agent_works_for_another_job_both_commands_are_named(self):
        """The first one makes the agent that the second one gives the job to."""
        for has, but in ((None, "no agent has this job"), ("other", "only a Hermes agent has one")):
            with self.subTest(has=has):
                self.assertEqual(self.said("none", has, makes="make one"), (
                    f"The daily pass is to do that, but {but}. Your Hermes agent works for another "
                    "job. This gives this job an agent of its own: `make one`, and then `do this`"))


class Answers(Served):
    """Which answers of the server say it, and to whom."""

    ASKED = ("/v1/owner/jobs/acme/meetings", "/v1/owner/jobs/acme/statements",
             "/v1/owner/jobs/acme/work", "/v1/owner/jobs/acme/settings")

    def test_the_page_is_told_beside_what_it_asks_for_and_a_program_is_not(self):
        key = self.service.page.exchange(self.service.page.ticket())
        for address in self.ASKED:
            with self.subTest(address=address):
                status, answer = self.ask("GET", address, token=key)
                self.assertEqual((status, "agent" in answer), (200, False))
        self.service.agent = lambda job: {"has": None, "job": job}
        for address in self.ASKED:
            with self.subTest(address=address):
                status, answer = self.ask("GET", address, token=key)
                self.assertEqual((status, answer.pop("agent")), (200, {"has": None,
                                                                      "job": "acme"}))
                self.assertEqual(self.ask("GET", address), (200, answer))

    def test_a_server_that_was_started_looks_by_its_own_directories(self):
        source = (Path(agent_state.__file__).parent / "run.py").read_text(encoding="utf-8")
        self.assertIn("service.agent = functools.partial(agent_state.told, dirs)", source)
        self.assertEqual(json.loads(json.dumps(agent_state.told(self.store_dirs(), "acme"))),
                         {"has": None, "meetings": {"stands": "none",
                                                    "does": "jobos hermes install acme"},
                          "daily": {"stands": "none", "does": "jobos hermes install acme",
                                    "at": None}})

    def store_dirs(self):
        return paths.dirs({"JOBOS_HOME": str(self.root / "jobos")})


if __name__ == "__main__":
    unittest.main()
