"""`jobos hermes status`: whether an agent has JobOS, what comes from it by itself, and what stands
in the way. With the stand-in for the `hermes` command that `tests/test_hermes_install.py` has, and
with a server of JobOS where one has to answer."""

import json
import os
import time
import types
import unittest
from unittest import mock

from jobos import autostart, hermes, hermes_status
from jobos.hermes_plugin import tools
from jobos.server import meetings, run
from jobos.server.store import Store
from tests import test_fast_records_next as next_
from tests import test_hermes_install as their
from tests import test_hermes_install_records as records
from tests import test_hermes_plugin_following as following_

EVENING = {"id": "0123456789ab", "name": "jobos-evening", "enabled": True, "state": "scheduled",
           "deliver": "telegram", "next_run_at": "2026-03-15T18:30:00+00:00", "last_status": None,
           "last_error": None, "last_delivery_error": None, "last_run_at": None}
MEETING = {"id": "c40088cd5d49", "name": "Meeting of 10:30 to 10:58", "enabled": False,
           "state": "completed", "owner_plugin": "jobos", "skills": ["jobos:meeting"],
           "deliver": "telegram", "last_run_at": "2026-03-14T11:01:00+00:00", "last_status": "ok",
           "last_error": None, "last_delivery_error": None}

NO_SERVER = ("the JobOS server does not run. `jobos server run` starts it, and `jobos server "
             "autostart on` has it start at login.")
INSTALL = " `hermes -p default gateway install` has one start by itself."
OFF = "The daily pass is off. `jobos hermes install acme --evening 18:30` turns it on."
NO_RECORDS = ("No record of a meeting is written soon after its end. `jobos hermes install acme "
              "--records on --deliver TARGET` has each sent to you.")
SENT = ("The records of meetings are on: each is written a few minutes after the meeting's end and "
        "goes to {}.")
PASSES = ("The daily pass is set to 18:30 every day, next on 2026-03-15 18:30, and its message "
          "goes to {}.")


class Status(their.Install):
    """The computer of `tests/test_hermes_install.py`, whose tests are run there. A server is taken
    to answer, but where a test says otherwise."""

    def setUp(self):
        super().setUp()
        (self.root / "chats.json").write_text(json.dumps({"platforms": records.CHATS}))
        self.answers = {"address": "http://127.0.0.1:8760"}
        self.zone, self.ahead = "UTC", 0
        patch = mock.patch.object(tools, "Server", self.server)
        patch.start()
        self.addCleanup(patch.stop)

    def server(self, settings):
        """What `jobos_computers` and its like ask, with these settings."""
        self.asked = settings
        if "error" in self.answers:
            raise tools.Failed(self.answers["error"])
        return types.SimpleNamespace(
            address=self.answers["address"], job="acme",
            about_job=lambda what: json.dumps({"zone": self.zone, "known": True,
                                               "now": time.time(), "offsets": [[0, self.ahead]]}))

    def install(self, *words):
        code, _, err = self.run_command("hermes", "install", "acme", *words)
        self.assertEqual((code, err), (0, ""))

    def looks(self, home=None):
        """Have a scheduler of Hermes look at the jobs of the agent."""
        (((home or self.root) / "cron")).mkdir(exist_ok=True)
        ((home or self.root) / "cron" / "ticker_heartbeat").write_text(
            f"{time.time()} {os.getpid()}")

    def jobs(self, *jobs, home=None):
        ((home or self.root) / "cron").mkdir(exist_ok=True)
        ((home or self.root) / "cron" / "jobs.json").write_text(json.dumps({"jobs": jobs}))

    def status(self, *words, code=0):
        """The lines that it prints, which ends with this status and changes nothing."""
        before = {path: path.read_bytes() for path in self.root.rglob("*")
                  if path.is_file() and path.name != "calls.json"}
        found, out, err = self.run_command("hermes", "status", *words)
        self.assertEqual((found, err), (code, ""), out)
        self.assertEqual({path: path.read_bytes() for path in self.root.rglob("*")
                          if path.is_file() and path.name != "calls.json"}, before)
        return out.splitlines()

    def has(self, home=None, rest="there is no recording yet"):
        return (f"The Hermes agent at {home or self.root} has the JobOS tools for Acme Ltd. Its "
                f"server answers at http://127.0.0.1:8760, and {rest}.")


for _name in dir(their.Install):
    if _name.startswith("test_"):
        setattr(Status, _name, None)


NO_ACCOUNT = ("No account is signed in for this agent, so nothing comes from it by itself yet. "
              "`jobos hermes sign-in{}` signs one in{}.")
THEN = ", and the meetings of the last 24 hours get their record then"


class BeforeAnythingHasRun(Status):
    """Only Hermes can tell then whether an account is there. As its makers ship it, its settings
    name no provider, and it takes an API key or a sign-in that it finds."""

    def setUp(self):
        super().setUp()
        self.install("--evening", "18:30", "--deliver", "telegram")
        self.looks()
        self.jobs({**EVENING, "deliver": "telegram"})

    def finds(self, listed, **settings):
        """What Hermes lists of the keys and the sign-ins of the agent, and what `model` and `cron`
        of its settings hold. Without a list it does not answer that."""
        for name, holds in (("auth_list.txt", listed), *(
                (f"{key}.json", json.dumps(value)) for key, value in settings.items())):
            (self.root / name).unlink(missing_ok=True)
            if holds is not None:
                (self.root / name).write_text(holds, encoding="utf-8")

    def test_that_there_is_none_stands_before_what_is_switched_on(self):
        notice = "External CLI logins (Codex CLI, Claude Code) are not adopted: no: not one.\n"
        for listed, model in (("", {"provider": "auto", "default": "a-model"}), ("", None),
                              (notice, {"provider": " Auto"}), ("\n", "a-model")):
            with self.subTest(listed=listed, model=model):
                self.finds(listed, model=model)
                self.assertEqual(self.status(code=1), [
                    self.has(), NO_ACCOUNT.format("", THEN), PASSES.format("`telegram`"),
                    SENT.format("`telegram`")])
        self.install("--records", "off")
        self.assertEqual(self.status(code=1)[1], NO_ACCOUNT.format("", ""))

    def test_what_hermes_finds_or_does_not_tell_is_not_called_none(self):
        key = "openrouter (1 credentials):\n  #1  OPENROUTER_API_KEY api_key id=1 priority=0 env\n"
        for listed, settings in (
                (key, {"model": {"provider": "auto"}}),
                ("nous: Free tier · a-model\n  more of it\n", {"model": {"provider": "auto"}}),
                (None, {"model": {"provider": "auto"}}),
                ("", {"model": {"provider": "openrouter"}}),
                ("", {"model": {"provider": "auto"}, "cron": {"model_provider": "openrouter"}})):
            with self.subTest(listed=listed, settings=settings):
                self.finds(listed, **settings)
                self.assertEqual(len(self.status()), 3)
                (self.root / "cron.json").unlink(missing_ok=True)

    def test_a_run_that_has_begun_shows_one_and_nothing_is_asked(self):
        self.finds("", model={"provider": "auto"})
        for status in ("ok", "error"):
            with self.subTest(status=status):
                self.jobs({**EVENING, "last_status": status,
                           "last_run_at": "2026-03-14T18:30:00+00:00"})
                (self.root / "calls.json").unlink()
                self.assertNotIn("No account", "\n".join(self.status(code=int(status != "ok"))))
                self.assertFalse([call for call in self.calls() if "auth" in call])

    def test_a_run_that_was_not_begun_for_another_reason_does_not_tell(self):
        self.finds("", model={"provider": "auto"})
        self.jobs({**EVENING, "last_status": "blocked_config",
                   "last_run_at": "2026-03-14T18:30:00+00:00", "last_error": "[blocked_config] x"})
        self.assertEqual(self.status(code=1)[1], NO_ACCOUNT.format("", THEN))

    def test_nothing_is_said_of_it_where_nothing_is_to_come(self):
        self.install("--evening", "off", "--records", "off")
        self.finds("", model={"provider": "auto"})
        self.assertEqual(self.status(), [self.has(), OFF, NO_RECORDS])


class Works(Status):
    def test_an_agent_with_nothing_switched_on(self):
        """No gateway is needed for the tools."""
        self.install()
        self.assertEqual(self.status(), [self.has(), OFF, NO_RECORDS])

    def test_an_agent_with_everything(self):
        self.install("--evening", "18:30", "--deliver", "telegram:123456")
        self.looks()
        self.jobs({**EVENING, "deliver": "telegram:123456"}, MEETING)
        self.assertEqual(self.status(), [
            self.has(), PASSES.format("`telegram:123456`"), SENT.format("`telegram:123456`")])
        self.jobs({**EVENING, "deliver": "local", "last_status": "ok"}, MEETING)
        self.assertEqual(self.status()[1], PASSES.format("nobody"))

    def test_it_asks_the_server_with_the_settings_that_hermes_holds(self):
        self.install()
        self.status()
        self.assertEqual({key: self.asked[key] for key in ("job", "token_file", "state_file")},
                         {key: self.set_to()[key] for key in ("job", "token_file", "state_file")})

    def test_the_newest_recording_is_told_by_the_jobs_clock(self):
        self.install()
        for self.zone, self.ahead, at in (("UTC", 0, "10:30"), ("Asia/Tokyo", 32400, "19:30")):
            with self.subTest(zone=self.zone), \
                    mock.patch.object(Store, "newest", lambda store, job: 1773484200):
                self.assertEqual(self.status()[0], self.has(
                    rest=f"the newest recording begins at 2026-03-14 {at}"))

    def test_every_agent_is_told_of_or_the_one_that_is_named(self):
        named = self.root / "profiles" / "acme-agent"
        self.assertEqual(self.status(), ["No Hermes agent has the JobOS tools. `jobos hermes "
                                         "install JOB` gives them to one."])
        self.install()
        self.install("--profile", "acme-agent")
        of_the_named = [self.has(named), *(line.replace("acme ", "acme --profile acme-agent ", 1)
                                           for line in (OFF, NO_RECORDS))]
        self.assertEqual(self.status(), [self.has(), OFF, NO_RECORDS, "", *of_the_named])
        self.assertEqual(self.status("--profile", "acme-agent"), of_the_named)
        self.assertEqual(self.status("--profile", "default"), [self.has(), OFF, NO_RECORDS])
        code, out, err = self.run_command("hermes", "status", "--profile", "nobody")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, "jobos: The agent nobody is not on JobOS's list of agents. `jobos "
                              "hermes install JOB --profile nobody` gives it the JobOS tools.\n")

    def test_one_agent_that_does_not_work_is_enough_for_the_status(self):
        self.install("--deliver", "inbox")
        self.install("--profile", "acme-agent")
        self.assertEqual(self.status(code=1).index(""), 4, "a line stands between the two")
        self.status("--profile", "acme-agent")


class DoesNotWork(Status):
    def test_a_server_that_does_not_answer(self):
        self.install()
        for error, said in ((f"{tools.STOPPED} Nothing answers at http://127.0.0.1:8760.",
                             NO_SERVER),
                            ("The JobOS server has no job 'acme'.",
                             "The JobOS server has no job 'acme'.")):
            with self.subTest(error=error):
                self.answers = {"error": error}
                self.assertEqual(self.status(code=1)[0], (
                    f"The Hermes agent at {self.root} has the JobOS tools for Acme Ltd, and they "
                    f"do not work: {said}"))
        self.answers = {"error": tools.STOPPED}
        with mock.patch.object(autostart, "has_entry", {"server": True}.get):
            self.assertTrue(self.status(code=1)[0].endswith(
                ": the JobOS server does not run. `jobos server autostart on` starts it."))

    def test_a_plugin_that_is_off_or_gone(self):
        self.install()
        none = (f"The Hermes agent at {self.root} has none of the JobOS tools, and nothing comes "
                "from it by itself: the plugin is {}.")
        (self.root / "enabled.json").write_text("[]")
        self.assertEqual(self.status(code=1), [
            none.format("switched off") + " `jobos hermes install acme` switches it on."])
        (self.root / "enabled.json").write_text('["jobos"]')
        self.status()
        (self.root / "plugins" / "jobos" / "plugin.yaml").unlink()
        self.assertEqual(self.status(code=1), [
            none.format("not there") + " `jobos hermes install acme` puts it there."])

    def test_an_agent_that_cannot_be_asked(self):
        self.install()
        with mock.patch.object(hermes, "program", lambda: None):
            [line] = self.status(code=1)
        self.assertTrue(line.startswith("The `hermes` command was not found, so nobody can say"))
        for fails in ("config path", "config get plugins"):
            with self.subTest(fails=fails), \
                    mock.patch.dict("os.environ", {"FAKE_HERMES_FAILS": fails}):
                [line] = self.status(code=1)
                self.assertTrue(line.startswith(
                    f"The Hermes agent at {self.root} did not say what it is set to: "), line)
                self.assertIn("that did not work", line)
        with mock.patch.object(hermes, "shut", lambda agent: "Permission denied"):
            self.assertEqual(self.status(code=1), [
                f"The Hermes agent at {self.root} cannot be looked into: Permission denied."])
        another = hermes.Path("/another")
        with mock.patch.object(hermes.Hermes, "home", lambda self: another):
            self.assertEqual(self.status(code=1), [
                f"`hermes -p default` speaks for the agent at {another} and not for the one at "
                f"{self.root}."])

    def test_an_agent_whose_home_is_gone(self):
        self.install("--profile", "acme-agent")
        home = self.root / "profiles" / "acme-agent"
        home.rename(self.tmp / "elsewhere")
        self.assertEqual(self.status(code=1), [
            f"There is no Hermes agent at {home} any more. `jobos hermes remove --profile "
            "acme-agent` takes it off JobOS's list."])

    def test_no_scheduler_is_told_once_for_all_that_needs_one(self):
        no = ": no gateway of this agent runs its scheduled jobs." + INSTALL
        for words, what in ((("--evening", "18:30"), "The daily pass does not run"),
                            (("--records", "on"), "Meetings are not told and the daily pass "
                                                  "does not run"),
                            (("--evening", "off"), "Meetings are not told")):
            with self.subTest(what=what):
                self.install(*words)
                self.jobs(EVENING)
                self.assertEqual(self.status(code=1)[1], what + no)
        self.looks()
        self.assertEqual(self.status(), [self.has(), OFF, SENT.format("nobody")])

    def test_a_daily_pass_without_its_job_or_with_one_that_rests(self):
        self.install("--evening", "18:30")
        self.looks()
        for jobs in ((), ({**EVENING, "name": "another"},), ("scheduled",)):
            with self.subTest(jobs=jobs):
                self.jobs(*jobs)
                self.assertEqual(self.status(code=1)[1], (
                    "The daily pass is set to 18:30, and Hermes has no job for it. Its gateway "
                    "makes one when it starts: `hermes -p default gateway restart`."))
        self.jobs({**EVENING, "enabled": False, "state": "paused"})
        self.assertEqual(self.status(code=1)[1], (
            "The daily pass is set to 18:30 and does not run, because its job is paused in Hermes. "
            "`hermes cron resume 0123456789ab` has it go on."))
        self.jobs({**EVENING, "next_run_at": None})
        without = PASSES.format("`telegram`").replace(", next on 2026-03-15 18:30", "")
        self.assertEqual(self.status()[1], without)
        # Nor is a next time told where nobody runs the job, or the one who did has ended.
        self.jobs(EVENING)
        with mock.patch.object(hermes.running, "alive", lambda pid: False):
            self.assertEqual(self.status(code=1)[2], without)
        (self.root / "cron" / "ticker_heartbeat").unlink()
        self.assertEqual(self.status(code=1)[2], without)

    def test_a_place_that_is_none(self):
        self.install("--records", "on", "--deliver", "telegram")
        self.looks()
        kept = json.loads((self.root / "set.json").read_text())
        for deliver, said in (
                ("origin", "No record of a meeting is written soon after its end: the setting "
                           "`deliver` is `origin`, which names no place. `jobos hermes install "
                           "acme --deliver TARGET` names one."),
                ("telegram:9", "The record of each meeting is to go to `telegram:9`, and Hermes "
                               "lists no such place for this agent. `jobos hermes install acme "
                               "--deliver TARGET` names another, and `hermes send --list` shows "
                               "them.")):
            with self.subTest(deliver=deliver):
                kept["plugins.entries.jobos.settings.deliver"] = deliver
                (self.root / "set.json").write_text(json.dumps(kept))
                self.assertEqual(self.status(code=1)[2], said)

    def test_how_the_last_run_ended(self):
        self.install("--evening", "18:30", "--deliver", "telegram")
        self.looks()
        other = " `jobos hermes install acme --deliver TARGET` names another place."
        for ended, said in (
                ({"last_status": "blocked_config",
                  "last_error": "[blocked_config] delivery platform 'x' is\nnot known."},
                 " was not begun by Hermes: [blocked_config] delivery platform 'x' is not known."
                 + other),
                ({"last_status": "blocked_config", "last_error": "[blocked_config] no provider."},
                 " was not begun by Hermes: [blocked_config] no provider. `hermes cron runs {id}` "
                 "says more."),
                ({"last_status": "error", "last_error": "RuntimeError: HTTP 500: " + "ab " * 99},
                 " failed: RuntimeError: HTTP 500: " + "ab " * 58
                 + "… `hermes cron runs {id}` says more."),
                ({"last_status": "ok", "last_delivery_error": "Chat not found."},
                 " was done, and its message did not arrive: Chat not found." + other),
                ({"last_status": "delivery_failed", "last_delivery_error": "Chat not found."},
                 " was done, and its message did not arrive: Chat not found." + other)):
            with self.subTest(ended=ended):
                self.jobs(EVENING | ended, MEETING)
                self.assertEqual(self.status(code=1)[2],
                                 "The last daily pass" + said.format(id=EVENING["id"]))
                self.jobs(EVENING, MEETING | ended)
                self.assertEqual(
                    self.status(code=1)[3],
                    "The last run for a record (\"Meeting of 10:30 to 10:58\")"
                    + said.format(id=MEETING["id"]))
        # A later run that went well is the last one, whichever comes first in the file.
        later = {**MEETING, "last_run_at": "2026-03-14T12:01:00+00:00"}
        self.jobs(EVENING, later, MEETING | ended)
        self.status()
        self.jobs(EVENING, MEETING | ended, later)
        self.status()
        # One that has not run yet hides no failure.
        self.jobs(EVENING, MEETING | ended, {**MEETING, "last_run_at": None, "last_status": None})
        self.assertIn("did not arrive: Chat not found.", self.status(code=1)[3])

    def test_a_model_that_is_not_there_and_where_hermes_has_its_name_from(self):
        """In the place of Hermes's own command, which says the same words once more."""
        error = ("RuntimeError: HTTP 404: The model `gpt-6-moon` does not exist or you do not have "
                 "access to it.")
        lacks = {"last_status": "error", "last_error": error,
                 "last_run_at": "2026-03-14T18:30:00+00:00"}
        of_jobs = ("Hermes's scheduled jobs have a model of their own: `hermes config get "
                   "cron.model` shows which, and `hermes config unset cron.model` has them use the "
                   "agent's own.")
        own = "It is the agent's own model, and `hermes model` chooses another one."
        for profile in ("", "acme-agent"):
            named = ["--profile", profile] if profile else []
            self.install("--evening", "18:30", "--deliver", "telegram", *named)
            home = self.root / "profiles" / profile if profile else self.root
            self.looks(home)
            self.jobs(EVENING | lacks, MEETING | lacks, home=home)
            for settings, says in (("cron:\n  model: gpt-6-moon\n", of_jobs),
                                   ("model:\n  default: gpt-6-moon\n", own)):
                with self.subTest(profile=profile, settings=settings):
                    (home / "config.yaml").write_text(settings, encoding="utf-8")
                    os.utime(home / "config.yaml", (1773500000,) * 2)
                    says = says.replace("`hermes ", f"`hermes -p {profile} " if profile else
                                        "`hermes ")
                    found = self.status(*named, code=1)
                    self.assertIn(f"The last daily pass failed: {error} {says}", found)
                    self.assertIn("The last run for a record (\"Meeting of 10:30 to 10:58\") "
                                  f"failed: {error} {says}", found)
            # After a change nobody knows from where the name was, and nothing is wrong by itself.
            os.utime(home / "config.yaml")
            self.assertIn(f"The last daily pass failed: {error} The settings or the accounts of "
                          "this agent were changed since, and the next run goes by them.",
                          self.status(*named))
            # The agent with a name can have its account from the one without.
            os.utime(home / "config.yaml", (1773500000,) * 2)
            self.jobs(EVENING, home=home)

    def test_a_run_that_did_not_begin_for_want_of_an_account(self):
        """JobOS's own command comes first, and then what Hermes says, up to the end of a word."""
        self.install("--evening", "18:30", "--deliver", "telegram")
        lacks = {"last_status": "blocked_config", "last_run_at": "2026-03-14T11:01:00+00:00",
                 "last_error": "[blocked_config] provider credential missing: " + "abcd " * 60}
        said = ("{} was not begun by Hermes for that reason: [blocked_config] provider credential "
                "missing: " + "abcd " * 30 + "… `hermes cron runs {}` says more.")
        self.looks()
        self.jobs(EVENING | lacks, MEETING | lacks)
        self.assertEqual(self.status(code=1), [
            self.has(), NO_ACCOUNT.format("", THEN), PASSES.format("`telegram`"),
            said.format("The last daily pass", EVENING["id"]), SENT.format("`telegram`"),
            said.format('The last run for a record ("Meeting of 10:30 to 10:58")', MEETING["id"])])
        # Once something was changed, nobody knows it any more, and nothing is wrong by itself.
        (self.root / "auth.json").write_text("{}")
        self.assertEqual(self.status()[2], (
            "The last daily pass was not begun by Hermes, because no account was signed in for "
            "this agent then. The next one is tried again."))
        # An account that no file tells of can be there too, and a later run has begun with it.
        (self.root / "auth.json").unlink()
        self.jobs(EVENING | lacks, MEETING | {"last_run_at": "2026-03-14T11:02:00+00:00",
                                              "last_status": "ok"})
        self.assertIn("The next one is tried again.", self.status()[2])

    def test_the_sign_in_of_an_agent_with_a_name(self):
        self.install("--deliver", "telegram", "--profile", "acme-agent")
        home = self.root / "profiles" / "acme-agent"
        self.looks(home)
        self.jobs(MEETING | {"last_status": "blocked_config",
                             "last_error": "[blocked_config] provider credential missing: none."},
                  home=home)
        self.assertEqual(self.status(code=1)[1], NO_ACCOUNT.format(" --profile acme-agent", THEN))

    def test_the_meetings_that_are_too_old_to_come_by_themselves(self):
        def late(*days):
            return [{"first": 1773484210.0 - day * 86400, "last": 1773485900.0 - day * 86400}
                    for day in days]

        one = ("The meeting of 2026-03-12, 10:30 to 10:58, has no record, because none could be "
               "written within 24 hours. ")
        for found, said, them in (
                (late(2), one, "it"),
                (late(2, 2), one.replace("The meeting of 2026-03-12, 10:30 to 10:58, has",
                                         "2 meetings of 2026-03-12 have"), "them"),
                (late(4, 3, 2), one.replace("The meeting of 2026-03-12, 10:30 to 10:58, has",
                                            "3 meetings from 2026-03-10 to 2026-03-12 have"),
                 "them")):
            with self.subTest(said=said), \
                    mock.patch("jobos.server.records.Records.too_late", lambda records, job: found):
                self.install("--deliver", "telegram", "--evening", "off")
                self.looks()
                day = "2026-03-10" if len(found) == 3 else "2026-03-12"
                self.assertEqual(self.status()[-1], (
                    f"{said}None comes by itself any more. This has the agent write {them}: "
                    f"`hermes chat -q \"Write the record of each meeting since {day} that has "
                    "none.\"`"))
                self.install("--evening", "18:30")
                self.jobs(EVENING)
                self.assertEqual(self.status()[-1], f"{said}The next daily pass writes {them}.")

    def test_a_meeting_whose_three_runs_brought_no_record(self):
        lost = {"first": 1773484210.0, "last": 1773485900.0, "tries": 3}
        said = ("The meeting of 2026-03-14, 10:30 to 10:58, has no record: 3 runs brought none, "
                "and there is no other. ")
        with mock.patch("jobos.server.records.Records.without_a_record",
                        lambda records, job: [lost]):
            self.install("--deliver", "telegram")
            self.looks()
            self.assertEqual(self.status(code=1)[-1], said + "Ask the agent for it in a chat.")
            self.install("--evening", "18:30")
            self.jobs(EVENING)
            self.assertEqual(self.status(code=1)[-1], said + "The next daily pass writes it.")
            # Where the records are off nobody was to write one.
            self.install("--records", "off")
            self.assertEqual(self.status()[-1], NO_RECORDS)


class OfTheServer(next_.Handed):
    """What the records say of the meetings whose tries are used up."""

    def lost(self, job="acme"):
        return [(row["meeting"], row["tries"]) for row in
                self.store.records.without_a_record(job)]

    def test_a_meeting_is_named_once_its_last_try_is_over_and_until_it_has_a_record(self):
        for _ in range(3):
            self.assertEqual(self.lost(), [], "another run gets it")
            self.given()
            self.assertEqual(self.lost(), [], "somebody can be at work on it")
            self.now += 900
        named = [(self.meeting()["id"], 3)]
        self.assertEqual(self.lost(), named)
        self.assertEqual(self.lost("globex"), [])
        other = self.one_more(20)
        self.record(meeting=other, input=self.store.meeting("acme", other)["sound"])
        self.assertEqual(self.lost(), named, "the record is one of another meeting")
        self.record(self.wording())
        self.assertEqual(self.lost(), [])

    def test_it_has_the_times_of_the_list_of_meetings(self):
        for _ in range(3):
            self.given()
            self.now += 900
        [row] = self.store.records.without_a_record("acme")
        first, last = row["first"], row["last"]
        meeting = self.meeting()
        self.store.calls.note(self.client.id, {"since": meeting["start"] + 293,
                                               "ended": meeting["end"] - 271})
        [row] = self.store.records.without_a_record("acme")
        [one] = meetings.listed(self.store, "acme")
        self.assertEqual((row["first"], row["last"]), (one["began"], one["until"]))
        self.assertNotEqual((row["first"], row["last"]), (first, last))
        with self.store.transaction() as db:
            db.execute("UPDATE meetings SET id = 'another'")
        [row] = self.store.records.without_a_record("acme")
        self.assertEqual([(row["first"], row["last"])], self.rows("first", "last"),
                         "of a meeting that is not there any more its words say it")

    def test_one_of_the_day_before_is_not_named(self):
        for _ in range(3):
            self.given()
            self.now += 900
        self.now = next_.LAST + next_.records.RECENT - 1
        self.assertEqual(len(self.lost()), 1)
        self.now += 1
        self.assertEqual(self.lost(), [])

    def late(self, job="acme"):
        return [(row["meeting"], row["tries"]) for row in self.store.records.too_late(job)]

    def test_one_that_nobody_could_begin_with_is_named_once_it_is_too_old_to_be_handed_out(self):
        """For as long as a daily pass would still write its record."""
        for _ in range(5):
            self.next(not_made=self.given())
            self.now += 3600
        day = next_.records.RECENT
        self.now = self.meeting()["end"] + day
        self.assertIsNotNone(self.given())
        self.next(not_made=self.meeting()["id"])
        self.now += 899
        self.assertEqual((self.late(), self.lost()), ([], []))
        self.now += 1
        named = [(self.meeting()["id"], 0)]
        self.assertEqual((self.late(), self.lost(), self.late("globex")), (named, [], []))
        self.assertIsNone(self.given())
        self.now = next_.LAST + 14 * day - 1
        self.assertEqual(self.late(), named)
        self.now += 1
        self.assertEqual(self.late(), [])
        self.now -= 1
        self.record()
        self.assertEqual(self.late(), [])

    def test_one_that_somebody_is_at_work_on_is_not_too_old_yet(self):
        self.now = self.meeting()["end"] + 3600
        self.assertIsNotNone(self.given())
        self.now += 899
        with mock.patch.object(next_.records, "RECENT", 3600):
            self.assertEqual(self.late(), [])
            self.now += 1
            self.assertEqual(len(self.late()), 1)

    def test_a_record_that_somebody_else_wrote_is_one(self):
        self.given()
        self.record()
        self.assertEqual(self.lost(), [])


class Asked(next_.Handed):
    """The whole command beside a server that runs."""

    def test_the_agent_is_told_of_as_its_tools_reach_the_server(self):
        self.service.owner_token = following_.WithTheServer.TOKEN
        token = self.tmp / "owner.token"
        token.write_text(following_.WithTheServer.TOKEN + "\n", encoding="utf-8")
        settings = {"job": "acme", "server": f"http://127.0.0.1:{self.port}",
                    "token_file": str(token)}
        agent = hermes_status.Agent(None, {"home": str(self.tmp), "profile": None, "job": "acme"})
        agent.title, agent.newest, agent.untold, agent.clock = "Acme Ltd", 1773484200, [], None
        with mock.patch.object(run, "store_path", lambda dirs: self.tmp / "none"):
            agent._server(settings)
            self.assertTrue(agent.works, agent.lines)
            self.assertRegex(agent.lines[0], rf"answers at http://127\.0\.0\.1:{self.port}, and "
                                             r"the newest recording begins at 2026-03-1\d "
                                             r"\d\d:\d\d\.$")
            agent._server(settings | {"job": "initech"})
            self.assertFalse((self.tmp / "none").exists(), "records were made by asking")
        self.assertFalse(agent.works)
        self.assertIn("do not work: The JobOS server has no job 'initech'.", agent.lines[1])


for _name in dir(next_.Handed):
    if _name.startswith("test_"):
        setattr(OfTheServer, _name, None)
        setattr(Asked, _name, None)


if __name__ == "__main__":
    unittest.main()
