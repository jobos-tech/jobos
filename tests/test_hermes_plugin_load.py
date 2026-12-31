"""The load of the Hermes plugin: `register` is back at once, also where Hermes holds a lock that
every call about cron jobs needs, and the cron job is brought in line once the load is over."""

import contextlib
import contextvars
import functools
import re
import threading
import unittest
from unittest import mock

from jobos import hermes_plugin
from jobos.hermes_plugin import evening
from tests.test_hermes_plugin_evening import (SKILL, SKILLS, Context, Cron, InARun, load,
                                              settled)

HOME = contextvars.ContextVar("home", default="of no agent")
"""A stand-in for the context variable in which Hermes keeps the home of the agent it works for."""


class Guarded(Cron):
    """The stand-in for `ctx.cron` with a lock that every call takes, as in Hermes Agent 1.1.1 each
    of them takes the one that guards the settings of the gateway. It notes who called."""

    def __init__(self, lock):
        super().__init__()
        self.lock = lock
        self.callers = []       # the thread's name and the agent's home, for each call

    def called(self, method, **given):
        self.callers.append((threading.current_thread().name, HOME.get()))
        super().called(method, **given)


def _guarded(method):
    @functools.wraps(method)
    def call(self, *args, **kwargs):
        with self.lock:
            return method(self, *args, **kwargs)
    return call


for _name in ("list_jobs", "ensure_named", "update", "pause", "resume", "remove"):
    setattr(Guarded, _name, _guarded(getattr(Cron, _name)))


class Whole(Context):
    """The context with the section of the system prompt, which notes who asked for a setting."""

    def __init__(self, settings, cron):
        super().__init__(settings, cron)
        self.sections, self.asked = {}, []

    def get_config(self, key, default=None):
        self.asked.append((key, threading.current_thread().name, HOME.get()))
        return super().get_config(key, default)

    def register_system_prompt_section(self, id, content, *, position, max_chars=None):
        self.sections[id] = content


class Load(unittest.TestCase):
    BOUND = 5
    """The seconds after which a load is given up here. Hermes waits ten by default. `register`
    waits for nothing, so this only has to be long enough for a machine under load."""

    def setUp(self):
        self.lock = threading.RLock()
        self.cron = Guarded(self.lock)
        self.addCleanup(settled)

    @contextlib.contextmanager
    def loading(self, settings, context=Whole):
        """Load the plugin as Hermes Agent 1.1.1 does while it reads the settings of its gateway:
        the lock is held until the load is over, `register` runs on a worker in a copy of the
        context of the thread that loads, and a worker that is not back in time is given up.

        The thread that loads holds the lock here, as in `hermes gateway install`. In the
        gateway itself the main thread holds it and waits for another one that loads. For
        `register` the two are the same.

        The block is the time in which Hermes goes on reading with the lock still held. When it
        ends, the lock is given back and the thread of the plugin has done its work."""
        loaded, raised = context(settings, self.cron), []

        def register():
            try:
                hermes_plugin.register(loaded)
            except BaseException as error:
                raised.append(error)

        with self.lock:
            worker = threading.Thread(target=contextvars.copy_context().run, args=(register,),
                                      name="plugin-load:jobos", daemon=True)
            worker.start()
            self.addCleanup(worker.join, 10)
            worker.join(self.BOUND)
            self.assertFalse(worker.is_alive(), "Hermes gave the plugin up: `register` was not "
                                                "back in time, and nothing of it is registered")
            self.assertEqual(raised, [], "Hermes gave the plugin up: `register` raised")
            yield loaded
        settled()

    def job(self):
        [job] = self.cron.jobs.values()
        return job

    def test_register_is_back_while_hermes_holds_the_lock_and_the_job_is_made_after_it(self):
        with self.assertNoLogs("jobos.hermes_plugin", "WARNING"):
            with self.loading({"evening": "18:30", "deliver": "telegram"}) as loaded:
                # What Hermes takes from a load is there, and the job waits for the lock.
                self.assertEqual((len(loaded.tools), list(loaded.sections), loaded.skills),
                                 (len(hermes_plugin.TOOLS), ["jobos-job"], SKILLS))
                self.assertEqual((self.cron.calls, self.cron.jobs), ([], {}))
        job = self.job()
        self.assertEqual({key: job[key] for key in ("name", "schedule", "prompt", "skills",
                                                    "deliver", "state")},
                         {"name": "jobos-evening", "schedule": "30 18 * * *",
                          "prompt": evening.PROMPT, "skills": ["jobos:evening"],
                          "deliver": "telegram", "state": "scheduled"})

    def test_a_later_load_brings_the_job_in_line_after_the_lock_is_given_back(self):
        load(Whole({"evening": "18:30"}, self.cron))
        job = self.job()
        for setting, stands in (("07:05", ("5 7 * * *", "scheduled", None)),
                                ("", ("5 7 * * *", "paused", evening.PAUSED)),
                                ("19:45", ("45 19 * * *", "scheduled", None))):
            with self.subTest(setting=setting):
                before = dict(job)
                with self.loading({"evening": setting}):
                    self.assertEqual(self.job(), before, "the load changed the job")
                self.assertEqual(tuple(job[key] for key in ("schedule", "state",
                                                            "paused_reason")), stands)
        self.assertEqual(list(self.cron.jobs), [job["id"]])

    def test_only_the_plugins_thread_asks_about_the_job_and_its_settings(self):
        """Neither the thread that `register` is called on nor any other than the plugin's own
        waits for what Hermes holds."""
        with self.loading({"evening": "18:30"}) as loaded:
            pass
        self.assertEqual({thread for thread, _ in self.cron.callers}, {"jobos-evening"})
        self.assertEqual({(key, thread) for key, thread, _ in loaded.asked},
                         {(key, "jobos-evening") for key in ("evening", "deliver",
                                                             "evening_screens")})

    def test_the_thread_works_for_the_agent_that_the_plugin_was_loaded_for(self):
        """Hermes says in a context variable which agent it works for, and takes that back when
        the load is over. A process of Hermes can serve several agents."""
        home = HOME.set("of the agent of acme")
        with self.loading({"evening": "18:30"}) as loaded:
            HOME.reset(home)
        self.assertEqual({home for _, home in self.cron.callers}, {"of the agent of acme"})
        self.assertEqual({home for _, _, home in loaded.asked}, {"of the agent of acme"})
        self.assertEqual(HOME.get(), "of no agent")

    def test_the_thread_has_a_name_and_keeps_no_process_alive(self):
        """Where its limit for a load is 0, Hermes calls `register` on the thread that loads. That
        can be its main thread, and a thread that is started there is no daemon by itself."""
        self.assertFalse(threading.current_thread().daemon)
        others = set(threading.enumerate())
        with self.lock:
            hermes_plugin.register(Whole({"evening": "18:30"}, self.cron))
            begun = {thread.name: thread.daemon for thread in set(threading.enumerate()) - others}
            self.assertIs(begun["jobos-evening"], True)

    def test_what_fails_in_the_thread_is_one_warning(self):
        self.cron.raises = {"list_jobs": RuntimeError("no scheduler")}
        with self.assertLogs("jobos.hermes_plugin", "WARNING") as logged, \
                mock.patch.object(threading, "excepthook") as escaped:
            with self.loading({"evening": "18:30"}) as loaded:
                self.assertEqual(len(loaded.tools), len(hermes_plugin.TOOLS))
        self.assertEqual([(record.name, record.getMessage()) for record in logged.records], [
            (evening.__name__, "The JobOS plugin could not make the cron job jobos-evening "
                               "(RuntimeError: no scheduler). Its tools work all the same.")])
        escaped.assert_not_called()

    def test_a_context_that_is_thrown_away_before_the_thread_comes_to_it_is_one_warning(self):
        thrown_away = threading.Event()

        class Gone(Whole):
            """A context of which nothing is left when the thread asks the first thing of it."""

            def current_cron_execution(self):
                thrown_away.wait(10)
                del self.settings, self.cron

        with self.assertLogs("jobos.hermes_plugin", "WARNING") as logged, \
                mock.patch.object(threading, "excepthook") as escaped:
            with self.loading({"evening": "18:30"}, Gone):
                thrown_away.set()
        [warning] = [record.getMessage() for record in logged.records]
        self.assertIn("The JobOS plugin could not read the setting `evening` (AttributeError: ",
                      warning)
        escaped.assert_not_called()
        self.assertEqual((self.cron.calls, self.cron.jobs), ([], {}))

    def test_threads_that_cannot_be_started_leave_the_tools_and_a_warning_for_each(self):
        loaded = Whole({"evening": "18:30"}, self.cron)
        with self.assertLogs("jobos.hermes_plugin", "WARNING") as logged, \
                mock.patch.object(threading.Thread, "start",
                                  side_effect=RuntimeError("can't start new thread")):
            try:
                hermes_plugin.register(loaded)
            except RuntimeError as error:
                self.fail(f"`register` raised {error!r}")
        self.assertEqual([record.getMessage() for record in logged.records], [
            "The JobOS plugin could not start the thread that brings the cron job jobos-evening "
            "in line (RuntimeError: can't start new thread). Its tools work all the same.",
            "The JobOS plugin could not start the thread that asks for the meetings whose record "
            "is due (RuntimeError: can't start new thread). Its tools work all the same.",
            "The JobOS plugin could not start the thread that asks for the replies that are due "
            "(RuntimeError: can't start new thread). Its tools work all the same.",
            "The JobOS plugin could not start the thread that asks for what was deleted "
            "(RuntimeError: can't start new thread). Its tools work all the same."])
        self.assertEqual((len(loaded.tools), loaded.skills),
                         (len(hermes_plugin.TOOLS), SKILLS))

    def test_two_loads_close_after_each_other_leave_one_job(self):
        with self.assertNoLogs("jobos.hermes_plugin", "WARNING"):
            with self.loading({"evening": "18:30"}):
                hermes_plugin.register(Whole({"evening": "18:30"}, self.cron))
                waiting = [thread for thread in threading.enumerate()
                           if thread.name == "jobos-evening"]
                self.assertEqual((len(waiting), self.cron.jobs), (2, {}))
        self.assertEqual((self.job()["schedule"], self.job()["state"]),
                         ("30 18 * * *", "scheduled"))

    def test_inside_a_run_of_a_job_the_thread_leaves_the_job_alone(self):
        with self.loading({"evening": "18:30"}, InARun) as loaded:
            self.assertEqual(loaded.skills, SKILLS)
        self.assertEqual((self.cron.calls, self.cron.jobs), ([], {}))


class Refusing(Cron):
    """The stand-in for `ctx.cron` that makes no job whose prompt holds a command that restarts,
    stops or removes Hermes's gateway, as Hermes Agent 1.1.1 makes none: an agent that ran such a
    command would end the process that it runs in. A job that is there is given any prompt."""

    def ensure_named(self, name, schedule, prompt, **more):
        if not self.jobs and re.search(r"\bhermes\s+gateway\s+(restart|stop|uninstall)\b", prompt):
            raise ValueError("Blocked: cron job contains a gateway lifecycle command")
        return super().ensure_named(name, schedule, prompt, **more)


class Prompt(unittest.TestCase):
    """The job's prompt is all that a run has for which Hermes did not load the plugin. Hermes
    skips a skill that it does not find, and the toolset of the job then has no tool."""

    ASKED = ("Make the records of this job as the skill above says: the records of the meetings "
             "first, then the names of the day's work, and then the record of the day.")
    """What every run is asked."""

    EARLIER = ("Make the records of this job as the skill above says: the records of the meetings "
               "first, and then the record of the day.")
    """The whole prompt of a job that an earlier version made."""

    def test_a_run_without_the_plugin_is_told_to_say_so_and_to_make_no_record(self):
        self.assertEqual(evening.PROMPT, self.ASKED + (
            " If no skill stands above these words, the JobOS plugin was not loaded for this run: "
            "make no record, invent nothing, and answer with this alone: JobOS made no records in "
            "this run, because its plugin was not loaded in Hermes. Start Hermes's gateway again. "
            "If this message comes again, run `hermes plugins enable jobos`, or take the daily "
            "pass away with `jobos hermes remove`."))

    def test_hermes_makes_a_job_with_it(self):
        cron = Refusing()
        with self.assertNoLogs("jobos.hermes_plugin", "WARNING"):
            load(Context({"evening": "18:30"}, cron))
        self.assertEqual([job["prompt"] for job in cron.jobs.values()], [evening.PROMPT])
        with self.assertRaises(ValueError):
            Refusing().ensure_named("another", "0 6 * * *", "Run `hermes gateway stop`.")

    def test_a_job_with_the_earlier_prompt_is_given_it_and_keeps_everything_else(self):
        for paused in (False, True):
            with self.subTest(paused=paused):
                cron = Cron()
                load(Context({"evening": "18:30"}, cron))
                [job] = cron.jobs.values()
                job |= {"prompt": self.EARLIER, "deliver": "telegram"}
                if paused:
                    cron.pause(job["id"], reason="Away until the first.")
                before = dict(job)
                load(Context({"evening": "18:30"}, cron))
                self.assertEqual(job, before | {"prompt": evening.PROMPT})
                self.assertEqual(list(cron.jobs), [job["id"]])

    def test_the_skill_says_nothing_of_a_run_that_does_not_have_it(self):
        """A run that has the skill reads the skill and the prompt, and has to find one rule."""
        said = " ".join(SKILL.read_text(encoding="utf-8").lower().split())
        for words in ("no skill", "without the skill", "without this skill", "plugin", "loaded"):
            with self.subTest(words=words):
                self.assertNotIn(words, said)


if __name__ == "__main__":
    unittest.main()
