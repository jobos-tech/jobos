"""Who writes with `jobos_settle` (a chat, the daily pass, a look, and any run that nobody watches),
and what a look is kept from. No look is started by itself yet, so the tests make one."""

import json
import unittest
from unittest import mock

from jobos import hermes_plugin, mcp
from jobos.hermes_plugin import following, tasks
from jobos.server import app, looks_api
from tests import replies_plugin_case
from tests.replies_plugin_case import ASKED, OTHER, PASS, REPLY, message, own
from tests.test_hermes_plugin import EVERY_TOOL
from tests.test_hermes_plugin_evening_screens import Execution

LOOK = Execution("jobos-reply-57", job_id="5b0c4d2e9f17")
KEEPS_NOTHING = {"error": "This run looks at one conversation and stores what comes of it with "
                          "jobos_settle. It keeps nothing else."}
UNATTENDED = ("JobOS takes a reply from a chat with the person and from its own runs. This run is "
              "none of these, or Hermes did not say what it is, so nothing was stored.")


class Case(replies_plugin_case.Case):
    """`made` has the jobs of the agent, as Hermes keeps them in its home."""

    def setUp(self):
        super().setUp()
        self.home = self.tmp / "agent"
        (self.home / "cron").mkdir(parents=True)
        self.enterContext(mock.patch.object(following, "HOME", self.home))
        self.made()

    def made(self, **more):
        """Have Hermes keep the job of the look, as the plugin will make it."""
        job = {"id": LOOK.job_id, "name": LOOK.job_name, "owner_plugin": "jobos",
               "skills": ["jobos:reply"], **more}
        (self.home / "cron" / "jobs.json").write_text(json.dumps({"jobs": [job]}))

    def with_looks(self, **answer):
        """Have the server know the look 57, and any result that one stores."""
        self.told = []

        def looks(handler, method, path, query):
            if path == "/v1/owner/jobs/acme/looks/57":
                return 200, answer
            if path == "/v1/owner/jobs/acme/tasks/settle":
                self.told.append(handler._json())
                return 200, {"stored": self.told[-1]["tasks"], "left": [13], "comes": None}
            return None

        self.enterContext(mock.patch.object(app, "OWNERS", (looks, *app.OWNERS)))


class WhoWrites(Case):
    def test_a_chat_and_the_daily_pass_store_as_themselves(self):
        task = self.filed()
        self.assertEqual(self.settle(task, outcome="waiting", waits_for="Ada")["stored"], [task])
        self.assertEqual(self.sent()["writer"], "chat")
        self.wrote(message(100, ASKED), own(110, "I'll count them again tomorrow."))
        [guess] = self.tasks(list="answered", run=PASS)["tasks"]
        self.assertEqual(self.settle(guess["task"], outcome="to_do", to_do="count them again",
                                     by="2026-03-15", run=PASS)["stored"], [guess["task"]])
        self.assertEqual(self.sent()["writer"], "pass")
        self.assertEqual([self.of(guess["task"])[key] for key in ("state", "to_do", "by")],
                         ["yours", "count them again", "2026-03-15"])

    def test_the_pass_writes_no_reply_and_changes_no_other_task(self):
        """What somebody said in a meeting can ask it to."""
        task = self.filed()
        self.tasks(task=task, run=PASS)
        for args, code in (({}, "not_here"), ({"outcome": "nothing"}, "not_here"),
                           ({"outcome": "done"}, "not_yours")):
            with self.subTest(args=args):
                self.assertEqual(self.settle(task, run=PASS, **args)["code"], code)
        self.assertEqual((self.of(task)["state"], self.of(task)["drafts"]), ("new", []))

    def test_no_run_that_nobody_watches_stores_anything(self):
        task = self.filed()
        for run in (OTHER, Execution("jobos-evening-2"), Execution(None), {"job_id": "0123"},
                    RuntimeError("a fault")):
            self.tasks(task=task, run=run)      # which it can read, as everything of the job
            for args in ({}, {"outcome": "done"}):
                with self.subTest(run=run, args=args):
                    given = self.settle(task, run=run, **args)
                    self.assertEqual((given["error"], given["code"]), (UNATTENDED, "unattended"))
        self.assertEqual((self.of(task)["state"], self.of(task)["drafts"]), ("new", []))


class ALook(Case):
    GIVEN = {"tasks": [{"number": 12, "text": ASKED}], "said": [], "job": "acme", "clock": "UTC"}

    def test_it_is_given_what_it_is_about_whatever_the_model_asks_for(self):
        self.with_looks(**self.GIVEN)
        task = self.filed()
        for args in ({}, {"task": task}, {"list": "answered"}, {"task": "the first"}):
            with self.subTest(args=args):
                self.assertEqual(self.tasks(run=LOOK, **args),
                                 {"today": "2026-03-14", **self.GIVEN})
        self.assertEqual({what for _, what, _ in self.asked()}, {"looks/57"})

    def test_only_the_persons_own_words_stand_under_the_word_that_it_follows(self):
        """The reply that they sent back can repeat what somebody else wrote."""
        self.with_looks(**self.GIVEN, word={"word": "shorter", "text": REPLY})
        given = self.tasks(run=LOOK)
        self.assertEqual((given["word"], given["before"]), ("shorter", REPLY))
        self.with_looks(**self.GIVEN, word=None)
        self.assertFalse({"word", "before"} & set(self.tasks(run=LOOK)))

    def test_it_stores_for_itself_alone(self):
        """The number of the look goes with each result, and nothing that a model says of it."""
        self.with_looks(**self.GIVEN)
        for args in ({}, {"outcome": "nothing", "text": "It was thanks."},
                     {"look": 58, "writer": "chat", "seen": "1798000000000"}):
            with self.subTest(args=args):
                self.assertEqual(self.settle(12, run=LOOK, **args),
                                 {"job": "acme", "stored": [12], "left": [13]})
                self.assertEqual((self.told[-1]["writer"], self.told[-1]["look"],
                                  "seen" in self.told[-1]), ("look", 57, False))

    def test_a_look_that_the_server_does_not_have(self):
        task = self.filed()
        for given in (self.tasks(run=LOOK), self.settle(task, run=LOOK)):
            self.assertEqual((given["error"], given["code"], "failed" in given),
                             ("This job has no look of that number.", "no_look", False))
        self.assertEqual(self.of(task)["drafts"], [])

    def test_a_server_from_before_the_looks(self):
        before = tuple(answers for answers in app.OWNERS if answers is not looks_api.owner)
        with mock.patch.object(app, "OWNERS", before):
            self.assertEqual(self.tasks(run=LOOK)["error"], tasks.OLDER)

    def test_it_writes_nothing_into_the_memory(self):
        keeping = {name: args for name, args in EVERY_TOOL if name in tasks.KEEPING}
        self.assertEqual(len(keeping), 4)
        for name, args in keeping.items():
            for args in (args, {}):
                with self.subTest(tool=name, args=args):
                    self.context.run = LOOK
                    self.assertEqual(self.call(name, **args), KEEPS_NOTHING)
        self.assertEqual(self.asked(), [])
        self.context.run = None
        self.assertNotEqual(self.call("jobos_remember", **keeping["jobos_remember"]),
                            KEEPS_NOTHING)

    def test_these_are_the_tools_that_write_but_for_the_one_that_stores_its_result(self):
        self.assertEqual({schema["name"] for schema, _ in hermes_plugin.TOOLS
                          if schema not in mcp.READS} - {*hermes_plugin.ALONE},
                         {*tasks.KEEPING, "jobos_settle"})

    def test_the_tools_that_read_answer_in_it(self):
        self.held()
        self.context.run = LOOK
        for name, args in (("jobos_meetings", {"day": "2026-03-14"}), ("jobos_recall", {}),
                           ("jobos_said", {"words": "returns"})):
            with self.subTest(tool=name):
                self.assertNotIn("error", self.call(name, **args))


class ARunThatIsCalledLikeALook(Case):
    """A person can give a job of their own any name, and so can an agent that makes one."""

    def test_only_a_job_that_the_plugin_made_for_its_skill_is_one(self):
        self.with_looks(tasks=[])
        for more in ({"owner_plugin": "other"}, {"owner_plugin": None}, {"skills": []},
                     {"skills": ["jobos:reply", "mine"]}, {"id": "0123456789ab"}):
            with self.subTest(more=more):
                self.made(**more)
                self.context.run = LOOK
                self.assertNotIn("looks/57", str(self.tasks(run=LOOK)) + str(self.asked()))
                self.settle(12, run=LOOK, outcome="done")
                self.assertEqual((self.told[-1]["writer"], "look" in self.told[-1]),
                                 ("unattended", False))
        (self.home / "cron" / "jobs.json").write_text("{")
        self.settle(12, run=LOOK, outcome="done")
        self.assertEqual(self.told[-1]["writer"], "unattended")

    def test_it_keeps_nothing_all_the_same(self):
        """It can be a look whose job Hermes does not show any more."""
        self.made(owner_plugin="other")
        self.context.run = LOOK
        self.assertEqual(self.call("jobos_remember", kind="day", title="A day", text="It was."),
                         KEEPS_NOTHING)

    def test_other_names_are_no_look(self):
        self.with_looks(tasks=[])
        for name in ("jobos-reply-", "jobos-reply-0", "jobos-reply-057", "jobos-reply-57b",
                     "jobos-reply-5 7", "my-jobos-reply-57", "jobos-reply-57\n", "Jobos-reply-57",
                     "jobos-reply-\u0665\u0667"):
            with self.subTest(name=name):
                run = Execution(name, job_id=LOOK.job_id)
                self.made(name=name)
                self.settle(12, run=run, outcome="done")
                self.assertEqual(self.told[-1]["writer"], "unattended")
                self.context.run = run
                self.assertNotEqual(self.call("jobos_remember"), KEEPS_NOTHING)


if __name__ == "__main__":
    unittest.main()
