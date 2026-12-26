"""The worker of the client that makes a pass of the reader once a minute.

Its steps are taken one at a time here, with a clock that the test moves. The last two classes
let it run in its thread, as `jobos client run` does, by the computer's own clock.
"""

import contextlib
import json
import logging
import threading
import time
import unittest
from unittest import mock

from jobos.client import pairing
from jobos.client import run as client_run
from jobos.client.api import Api, Refused, Unreachable
from jobos.client.reader import browser, run, teams
from jobos.client.reader.browser import BrowserError
from jobos.client.recorder import supervisor
from jobos.server import tasks
from tests.reader_run_support import Chrome, Served, Site
from tests.test_reader_teams import A, B, C, SINCE, Clock, chat

WORDS = ("Message", "Ada", "Example", "Chat A", "Chat B", "19:", "User Name")
"""What the page and the switch say, which no log line and no status may repeat."""

WORKS = "the reader works: it looks for new messages once a minute"


class Case(Served):
    """A computer that is paired and whose reader is switched on, and a worker for it."""

    def setUp(self):
        super().setUp()
        self.job, self.lines = "", []
        self.fresh()
        real = run.make_pass

        def made(*arguments):
            self.starts.append(self.clock.now)
            return real(*arguments)
        patch = mock.patch.object(run, "make_pass", made)
        patch.start()
        self.addCleanup(patch.stop)
        handler = logging.Handler()
        handler.emit = lambda record: self.lines.append(record.getMessage())
        logger = logging.getLogger("jobos.client")
        self.addCleanup(logger.setLevel, logger.level)
        self.addCleanup(logger.removeHandler, handler)
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)

    def fresh(self):
        """Such a computer with nothing behind it yet: the job `acme` at first, and a job of
        its own for each further one of a test."""
        if self.job:
            self.store.add_job(self.job + "x", "Another job")
        self.job = self.job + "x" if self.job else "acme"
        self.clock, self.ahead, self.stop = Clock(), 0.0, threading.Event()
        self.dirs = self.home(self.job)
        self.client = self.pairs(self.job)
        self.switches_on()
        self.jobs = []              # the jobs for which the worker made a browser
        self.starts = []            # when each pass began
        self.lines.clear()
        self.shows(chat(A), chat(B))
        self.worker = run.Worker(self.stop, self.dirs, self.browser, self.clock)
        self.addCleanup(self.worker.end)

    def filed(self):
        return self.tasks.tasks(self.job)

    def shows(self, *chats, **how):
        """From now on a browser of the worker's shows the application with `chats`."""
        self.site = Site(self.clock, *chats, **how)
        self.chrome = Chrome(self.site, self.clock, self.tmp / "lease")

    def browser(self, job):
        self.jobs.append(job)
        self.chrome.deadline = None     # a new one has none
        return self.chrome

    def pairs(self, job):
        client, token = self.computer(job=job)
        pairing.save(self.dirs, pairing.Pairing(self.url, client.id, token, {"slug": job}))
        return client

    def pauses(self):
        pairing.paused_flag(self.dirs).touch()

    def switches_on(self, *names):
        return run.switch_on(self.dirs, names or ["User Name"], clock=lambda: SINCE / 1000)

    def switches_off(self):
        run.switch_off(self.dirs)

    def status(self):
        return run.last_pass(self.dirs)

    def minute(self, seconds=run.EVERY):
        """Let the time go by in which the worker rests, and take its next step."""
        self.clock.now += seconds
        self.ahead += seconds
        return self.worker.step()

    def breaks(self, code="not_connected", message="It is closed."):
        """The browser fails at every pass from now on, with this code and sentence."""
        self.chrome.tabs = mock.Mock(side_effect=BrowserError(code, message))

    def mends(self):
        del self.chrome.tabs


class WhenAPassIsMade(Case):
    def test_a_pass_is_made_every_minute_from_start_to_start(self):
        self.site.costs = {"list": 12.0}
        self.assertEqual(self.worker.step(), run.LOOK)
        while self.clock.now < 500.0 + 150:
            self.clock.now += self.worker.step() or 0.001
        self.assertEqual([round(began, 1) for began in self.starts], [500.0, 560.0, 620.0])

    def test_one_that_took_longer_is_followed_after_a_pause(self):
        for took, rest in ((59.0, 1.0), (60.0, 5.0), (200.0, 5.0)):
            with self.subTest(took=took):
                self.fresh()
                self.site.costs = {"list": took}
                self.site.answers["open"] = [BrowserError("script", "No.")] * 9
                self.assertEqual(self.worker.step(), min(run.LOOK, rest))
                self.clock.now += rest - 0.5
                self.worker.step()
                self.assertEqual(self.starts, [500.0])
                self.clock.now += 0.5
                self.worker.step()
                self.assertEqual(self.starts, [500.0, 500.0 + took + rest])

    def test_the_next_pass_is_not_slept_through(self):
        self.worker.step()
        self.clock.now = 500.0 + run.EVERY - 1
        self.assertEqual(self.worker.step(), 1.0)

    def test_without_the_switch_or_the_pairing_or_in_a_pause_none_is(self):
        for kind, off in (("off", lambda: self.switches_off()),
                          ("never on", lambda: run.switch_file(self.dirs).unlink()),
                          ("not paired", lambda: pairing.clear(self.dirs)),
                          ("paused", lambda: self.pauses())):
            with self.subTest(kind=kind):
                self.fresh()
                off()
                self.assertEqual(self.worker.step(), run.LOOK)
                self.assertEqual(self.minute(), run.LOOK)
                self.assertEqual((self.starts, self.jobs, self.lines), ([], [], []))
                self.assertIsNone(self.status())

    def test_switching_on_takes_effect_at_the_next_look(self):
        self.assertLess(run.LOOK, 10)
        self.switches_off()
        self.worker.step()
        self.switches_on()
        self.minute(run.LOOK)
        self.assertEqual(len(self.starts), 1)

    def test_switching_on_again_does_as_well(self):
        """The person has given another name, and the tasks go by it from now on."""
        self.worker.step()
        self.switches_on("Ada Example")
        self.minute(run.LOOK)
        self.assertEqual(len(self.starts), 2)
        self.assertEqual(len(self.chrome.of("open")), 1, "the tab is still there")
        self.assertEqual(self.chrome.of("end"), [])

    def test_one_browser_is_kept_for_the_job(self):
        for _ in range(3):
            self.minute()
        self.assertEqual((self.jobs, len(self.starts)), (["acme"], 3))
        self.assertEqual(len(self.chrome.of("open")), 1)
        self.assertEqual(self.chrome.of("end"), [])

    def test_the_browser_is_the_persons_chrome_in_a_session_of_the_job(self):
        made = run.Worker(self.stop, self.dirs).browser_for("acme")
        self.assertIsInstance(made, browser.ChromeUse)
        self.assertEqual(made.session, "jobos-acme")
        self.assertEqual(made.directory, self.dirs.state / "reader" / "jobos-acme")


class WhenItEnds(Case):
    def test_no_tab_is_left_while_nothing_reads(self):
        for kind, off in (("off", lambda: self.switches_off()),
                          ("not paired", lambda: pairing.clear(self.dirs)),
                          ("paused", lambda: self.pauses())):
            with self.subTest(kind=kind):
                self.fresh()
                self.worker.step()
                self.assertEqual(len(self.chrome.shown()), 1)
                off()
                self.minute(run.LOOK)
                self.assertEqual(self.chrome.of("end"), [("end",)])
                self.assertEqual(self.chrome.shown(), [])
                self.minute()
                self.assertEqual(len(self.chrome.of("end")), 1, "it is ended once")

    def test_neither_is_one_after_the_client_has_ended(self):
        self.worker.step()
        self.worker.end()
        self.assertEqual(self.chrome.of("end"), [("end",)])
        self.worker.end()
        self.assertEqual(self.chrome.of("end"), [("end",)])

    def test_a_worker_that_made_no_pass_ends_no_session(self):
        self.worker.end()
        self.assertEqual(self.chrome.calls, [])

    def test_a_computer_that_is_paired_anew_begins_with_a_browser_of_its_own(self):
        self.worker.step()
        first = self.chrome
        self.store.add_job("globex", "Globex")
        self.pairs("globex")
        self.shows(chat(C))
        self.minute(run.LOOK)
        self.assertEqual(first.of("end"), [("end",)])
        self.assertEqual(self.jobs, ["acme", "globex"])
        self.assertEqual(len(self.tasks.tasks("globex")), 5)

    def test_a_session_that_cannot_be_ended_is_neither_waited_for_nor_told(self):
        self.worker.step()
        self.chrome.end = mock.Mock(side_effect=BrowserError("not_connected", "Closed."))
        self.lines.clear()
        self.clock.slept.clear()
        self.worker.end()
        self.chrome.end.assert_called_once()
        self.assertEqual(self.chrome.deadline, self.clock.now + run.END_SECONDS)
        self.assertEqual((self.clock.slept, self.lines), ([], []))

    def test_it_is_ended_under_the_lease(self):
        self.worker.step()
        held = []
        self.chrome.end = lambda: held.append(supervisor.claimed(self.chrome.directory))
        self.worker.end()
        self.assertEqual(held, [True])
        self.assertIs(supervisor.claimed(self.chrome.directory), False)

    def test_a_program_that_has_the_browser_now_has_ended_the_session_itself(self):
        """The session is that program's then, and that program's to end."""
        self.worker.step()
        self.clock.slept.clear()
        with supervisor.claim(str(self.chrome.directory)), \
                mock.patch.object(supervisor, "LOCK_PAUSE", 0):
            self.worker.end()
        self.assertEqual(self.chrome.of("end"), [])
        self.assertEqual(self.clock.slept, [], "it is not waited for")


class WhenItEndsInAPass(Case):
    """The person switches the reader off, or pauses the client, while a pass is under way."""

    def sent(self):
        return mock.patch.object(Api, "reader_pass", autospec=True, side_effect=Api.reader_pass)

    def test_nothing_is_delivered_any_more_and_the_tab_is_closed(self):
        """The third script of the pass is the first look at the chat that is opening."""
        for kind, off in (("off", lambda: self.switches_off()), ("paused", lambda: self.pauses()),
                          ("stopped", lambda: self.stop.set())):
            with self.subTest(kind=kind):
                self.fresh()
                self.chrome.when["evaluate", 3] = off
                with self.sent() as sent:
                    self.worker.step()
                    self.assertEqual(self.site.opened, [A], "no further chat is opened")
                    self.minute(run.LOOK)
                sent.assert_not_called()
                self.assertEqual(self.chrome.shown(), [])
                self.assertEqual(self.filed(), [])
                self.assertIsNone(self.status())
                self.assertEqual(self.lines, [])

    def test_the_chat_at_hand_is_waited_for_no_longer(self):
        self.shows(chat(A, frames=99), chat(B))
        self.chrome.when["evaluate", 3] = self.switches_off
        self.worker.step()
        self.assertLess(self.clock.now, 502)

    def test_a_mark_that_its_read_took_is_given_back(self):
        self.shows(chat(A, unread=True, mark="hand"), chat(B))
        self.chrome.when["evaluate", 3] = self.switches_off
        self.worker.step()
        self.assertEqual(self.site.opened, [A])
        self.assertIs(self.site.chats[A]["unread"], True)

    def test_a_page_without_a_list_is_waited_for_no_longer(self):
        self.shows()
        self.chrome.when["frame", 3] = self.switches_off
        self.worker.step()
        self.assertEqual(self.clock.now, 502.0)
        self.minute(run.LOOK)
        self.assertEqual(self.chrome.shown(), [])

    def test_neither_is_the_lease(self):
        real = self.clock.sleep

        def sleep(seconds):
            real(seconds)
            if len(self.clock.slept) == 3:
                self.switches_off()
        self.clock.sleep = sleep
        self.chrome.directory.mkdir()
        with supervisor.claim(str(self.chrome.directory)), \
                mock.patch.object(supervisor, "LOCK_PAUSE", 0), self.sent() as sent:
            self.worker.step()
        self.assertEqual(self.clock.slept, [0.5] * 3)
        sent.assert_not_called()

    def test_other_names_end_the_pass_too(self):
        """What it read would be filed by the name that the person has just replaced."""
        self.chrome.when["evaluate", 3] = lambda: self.switches_on("Ada Example")
        with self.sent() as sent:
            self.worker.step()
            sent.assert_not_called()
            self.minute(run.LOOK)
        self.assertEqual(sent.call_args.args[1]["self"], ["Ada Example"])


class WhatIsKept(Case):
    def test_the_status_says_what_the_pass_was(self):
        self.assertIsNone(self.status())
        self.shows(chat(A, unread=True, mark="hand"), chat(B, control=True), chat(C))
        with mock.patch.object(run.time, "time", return_value=1_798_100_000.9):
            self.worker.step()
        found = self.status()
        self.assertGreater(found.pop("seconds"), 0)
        self.assertEqual(found.pop("frames"), self.chrome.frames)
        self.assertEqual(found, {
            "at": 1_798_100_000, "ok": True, "error": "", "detail": "", "rows": 3, "read": 2,
            "failed": 1, "skipped": 0, "messages": 10, "restored": 1, "lost": 0, "filed": 10,
            "closed": 0})

    def test_a_pass_that_failed_says_why(self):
        self.shows(chat(A, unread=True))
        self.site.answers["open"] = [BrowserError("deadline", "No.")]
        self.site.answers["row"] = [BrowserError("deadline", "No.")]
        self.worker.step()
        found = self.status()
        self.assertEqual((found["ok"], found["error"], found["detail"]),
                         (False, "failed", "1 chat could not be read: 1 deadline."))
        self.assertEqual((found["rows"], found["read"], found["failed"], found["lost"]),
                         (1, 0, 1, 1))

    def test_chats_that_were_left_for_later_are_counted(self):
        with mock.patch.object(tasks, "LIMITS", {**tasks.LIMITS, "seconds": -1}):
            self.worker.step()
        found = self.status()
        self.assertEqual((found["read"], found["failed"], found["skipped"]), (0, 0, 2))

    def test_no_word_of_a_page_is_kept_or_logged(self):
        for control in (False, True):
            with self.subTest(control=control):
                self.fresh()
                self.shows(chat(A, unread=True, mark="hand", control=control),
                           chat(B, control=control))
                self.worker.step()
                self.minute()
                self.assertTrue(self.lines)
                for word in WORDS:
                    self.assertNotIn(word, json.dumps(self.status()))
                    self.assertNotIn(word, "\n".join(self.lines))

    def test_a_status_that_cannot_be_written_ends_nothing(self):
        with mock.patch.object(run.files, "write_json", side_effect=OSError(28, "No space")):
            self.worker.step()
        self.assertIsNone(self.status())
        self.assertEqual(self.lines, [WORKS, "tasks from the reader: 10 filed, 0 closed"])

    def test_a_status_of_another_form_reads_as_none(self):
        self.worker.step()
        whole = self.status()
        for text in ("[]", "{", "7", "{}"):
            run.status_file(self.dirs).write_text(text, encoding="utf-8")
            self.assertIsNone(self.status())
        for key in whole:
            run.files.write_json(run.status_file(self.dirs),
                                 {name: whole[name] for name in whole if name != key})
            self.assertIsNone(self.status(), key)
        run.files.write_json(run.status_file(self.dirs), whole)
        with mock.patch.object(run.files, "read_json", side_effect=PermissionError(13, "no")):
            self.assertIsNone(self.status())


class WhatIsLogged(Case):
    def test_one_line_says_that_the_reader_has_begun(self):
        self.shows(chat(A, numbers=()))
        for _ in range(3):
            self.minute()
        self.assertEqual(self.lines, [WORKS])

    def test_a_pass_that_changed_tasks_says_how_many(self):
        self.worker.step()
        self.assertEqual(self.lines[1:], ["tasks from the reader: 10 filed, 0 closed"])
        self.lines.clear()
        self.minute()
        self.assertEqual(self.lines, [])
        with mock.patch.object(Api, "reader_pass",
                               return_value={"ok": True, "filed": 0, "closed": 1}):
            self.minute()
        self.assertEqual(self.lines, ["tasks from the reader: 0 filed, 1 closed"])

    def test_one_line_says_that_it_stopped_working_and_one_that_it_works_again(self):
        self.minute()
        self.lines.clear()
        self.breaks()
        self.minute()
        self.minute()
        self.assertEqual(self.lines, ["the reader does not work: not_connected: It is closed."])
        self.mends()
        self.minute()
        self.minute()
        self.assertEqual(self.lines[1:], ["the reader works again"])

    def test_a_reader_that_fails_from_the_start_says_so(self):
        self.breaks("not_installed", "There is none.")
        self.minute()
        self.assertEqual(self.lines, ["the reader does not work: not_installed: There is none."])

    def test_what_is_nobodys_fault_is_no_news(self):
        """The person looks at the reader's tab, or another program has the browser."""
        self.assertEqual(run.NO_FAULT, tasks.NO_FAULT)
        self.minute()
        self.lines.clear()
        self.site.visibility = "visible"
        self.minute()
        self.assertEqual(self.status()["error"], "shown")
        self.site.visibility = "hidden"
        self.minute()
        self.assertEqual(self.lines, [])

    def test_a_reader_that_was_off_begins_anew(self):
        self.minute()
        self.switches_off()
        self.minute()
        self.switches_on()
        self.lines.clear()
        self.minute()
        self.assertEqual(self.lines, [WORKS])


class TheServer(Case):
    def test_one_that_cannot_be_reached_is_tried_again_at_the_next_pass(self):
        away = Unreachable("http://192.0.2.1 did not answer: timed out")
        for ask in ("reader_plan", "reader_pass"):
            with self.subTest(ask=ask):
                self.fresh()
                with mock.patch.object(Api, ask, side_effect=away):
                    self.assertEqual(self.worker.step(), run.LOOK)
                    self.assertEqual(self.minute(run.LOOK), run.LOOK)
                self.assertEqual(self.starts, [500.0])
                self.assertEqual(self.lines, [], "the loop for the recordings says it")
                self.assertIsNone(client_run.unanswered_since(self.dirs,
                                                              pairing.load(self.dirs)))
                found = self.status()
                self.assertEqual((found["ok"], found["error"], found["detail"]),
                                 (False, "unreachable", str(away)))
                self.assertEqual((found["read"], found["filed"], found["rows"]), (0, 0, 0))
                self.minute()
                self.assertEqual(len(self.filed()), 10)

    def test_one_that_refuses_is_a_reader_that_does_not_work(self):
        refused = Refused(400, {"error": "bad_request", "message": "self is wrong"})
        with mock.patch.object(Api, "reader_pass", side_effect=refused):
            self.minute()
            self.minute()
        self.assertEqual(self.lines, ["the reader does not work: bad_request: self is wrong"])
        self.assertEqual(self.status()["error"], "bad_request")

    def test_a_pairing_that_the_server_has_ended_is_forgotten_once(self):
        """Whichever of the client's two loops hears of it first forgets the pairing."""
        for first in (True, False):
            with self.subTest(reader_hears_first=first):
                self.fresh()
                self.worker.step()
                self.lines.clear()
                self.store.revoke(self.client.id)
                if not first:
                    real = Api.reader_plan

                    def plan(api, source):
                        run.forget(self.dirs)
                        pairing.clear(self.dirs)
                        return real(api, source)
                    patch = mock.patch.object(Api, "reader_plan", plan)
                    patch.start()
                    self.addCleanup(patch.stop)
                self.minute()
                self.assertIsNone(pairing.load(self.dirs))
                self.assertEqual(self.lines, ["the server ended this computer's pairing; "
                                              "recording stops"] if first else [])
                self.assertIsNone(self.status())
                self.minute(run.LOOK)
                self.assertEqual(self.chrome.shown(), [])

    def test_with_the_pairing_goes_what_the_reader_keeps(self):
        """Who pairs the computer anew, maybe for another job, has not switched a reader on
        for that one."""
        self.worker.step()
        self.assertTrue(run.switch(self.dirs).on)
        self.assertTrue(run.status_file(self.dirs).exists())
        self.store.revoke(self.client.id)
        self.minute()
        self.assertEqual(run.switch(self.dirs), run.Switch())
        self.assertFalse(run.switch_file(self.dirs).exists())
        self.assertFalse(run.status_file(self.dirs).exists())
        run.forget(self.dirs)       # nothing is there, and nothing is wrong


class WhatNobodyExpected(Case):
    def test_it_ends_the_pass_and_not_the_worker(self):
        real = self.site.evaluate
        self.site.evaluate = mock.Mock(side_effect=KeyError("Ada Example, Message 3"))
        self.assertEqual(self.worker.step(), run.LOOK)
        self.minute()
        self.assertEqual(len(self.starts), 2)
        [line] = self.lines
        self.assertRegex(line, r"^the reader met an error that nobody expected: "
                               r"KeyError in jobos/client/reader/teams\.py, line \d+$")
        found = self.status()
        self.assertEqual((found["ok"], found["error"]), (False, "failed"))
        self.assertIn("KeyError in jobos/client/reader/teams.py", found["detail"])
        for word in WORDS:
            self.assertNotIn(word, line + json.dumps(found))
        self.assertIs(supervisor.claimed(self.chrome.directory), False)
        self.site.evaluate = real
        self.minute()
        self.assertEqual(self.lines[1:], ["the reader works again",
                                          "tasks from the reader: 10 filed, 0 closed"])

    def test_another_one_is_told_as_well_and_the_same_after_the_reader_has_worked(self):
        real = self.site.evaluate
        for error in (KeyError("x"), IndexError("x"), None, IndexError("x")):
            self.site.evaluate = real if error is None else mock.Mock(side_effect=error)
            self.minute()
        told = [line.split(": ")[1].split()[0] for line in self.lines if "expected" in line]
        self.assertEqual(told, ["KeyError", "IndexError", "IndexError"])

    def test_a_look_that_fails_does_not_fill_the_log(self):
        with mock.patch.object(run.pairing, "load", side_effect=PermissionError(13, "denied")):
            for _ in range(5):
                self.assertEqual(self.minute(run.LOOK), run.LOOK)
        [line] = self.lines
        self.assertIn("nobody expected: PermissionError in jobos/", line)
        self.assertEqual(self.starts, [])
        self.minute(run.LOOK)
        self.assertEqual(len(self.starts), 1)


UP_FOR = (60.0, 30 * 86400.0)
"""How long ago the computer was started, in seconds: a minute, and a month."""


@contextlib.contextmanager
def up_for(seconds):
    """A computer that was started `seconds` ago: `time.monotonic` reads that at first, and goes
    on from there. Yields a function that lets as many seconds more go by at once as it is
    given."""
    real, gone = time.monotonic, [seconds]
    began = real()
    with mock.patch.object(time, "monotonic", lambda: real() - began + sum(gone)):
        yield gone.append


class ByTheRealClock(Case):
    """The worker is the one that the client makes, so its clock is the `time` module. The
    stand-in judges the worker's deadlines by that clock too, as the browser itself does.

    `time.monotonic` counts from the start of the computer, and the clock of a test from a number
    of its own. By that one, every deadline would have passed before it was set on a computer
    that was started a few minutes ago, and none would ever pass on one that has run for days.
    """

    def shows(self, *chats, **how):
        super().shows(*chats, **how)
        # Looked up at each step, because `up_for` puts another function in its place.
        self.chrome.clock = lambda: time.monotonic()

    def on_a_computer_of_any_age(self, happens):
        """Run the test `happens` on a computer that was started a minute ago and on one that
        has run for a month, each with a job of its own."""
        for seconds in UP_FOR:
            with self.subTest(seconds=seconds), up_for(seconds):
                self.fresh()
                happens()
                # The last deadline is that of the end. It says which clock the worker read.
                self.assertGreater(self.chrome.deadline, seconds)
                self.assertLess(self.chrome.deadline, seconds + 600)


class InItsThread(ByTheRealClock):
    """The worker as `jobos client run` starts it."""

    def setUp(self):
        super().setUp()
        real = Api.reader_pass

        def sent(api, delivery):
            answer = real(api, delivery)
            self.delivered.release()
            return answer
        for patch in (mock.patch.object(run, "LOOK", 0.02), mock.patch.object(run, "EVERY", 0.05),
                      mock.patch.object(run, "PAUSE", 0.02),
                      mock.patch.object(Api, "reader_pass", sent),
                      mock.patch.object(run, "ChromeUse", lambda job, dirs: self.browser(job))):
            patch.start()
            self.addCleanup(patch.stop)

    def fresh(self):
        super().fresh()
        self.delivered = threading.Semaphore(0)

    def running(self):
        thread = run.start(self.stop, self.dirs)
        self.addCleanup(thread.join, 20)
        self.addCleanup(self.stop.set)
        return thread

    def test_it_reads_until_the_client_ends(self):
        thread = self.running()
        self.assertTrue(thread.daemon, "a client that ends does not wait for it")
        for _ in range(3):
            self.assertTrue(self.delivered.acquire(timeout=20))
        self.stop.set()
        thread.join(20)
        self.assertFalse(thread.is_alive())
        self.assertEqual(self.chrome.shown(), [])
        self.assertEqual(self.chrome.calls[-1], ("end",))
        self.assertEqual(len(self.filed()), 10)

    def test_it_reads_and_ends_however_long_ago_the_computer_was_started(self):
        self.on_a_computer_of_any_age(self.test_it_reads_until_the_client_ends)

    def test_a_pass_whose_time_is_up_ends_and_a_later_one_reads(self):
        """The second frame of the first pass, which is the first one in a chat, takes longer
        than a pass has."""
        with up_for(60.0) as goes_by:
            self.chrome.when["frame", 2] = lambda: goes_by(100)
            thread = self.running()
            for _ in range(3):
                self.assertTrue(self.delivered.acquire(timeout=20))
            self.stop.set()
            thread.join(20)
        self.assertFalse(thread.is_alive())
        self.assertEqual([line for line in self.lines if line.startswith("the reader")], [
            "the reader does not work: failed: 1 chat could not be read: 1 deadline.",
            "the reader works again"])
        self.assertEqual(len(self.filed()), 10)
        self.assertEqual(self.chrome.shown(), [])

    def test_a_stop_ends_the_wait_for_the_next_pass(self):
        with mock.patch.object(run, "LOOK", 600), mock.patch.object(run, "EVERY", 600):
            thread = self.running()
            self.assertTrue(self.delivered.acquire(timeout=20))
            self.stop.set()
            thread.join(20)
        self.assertFalse(thread.is_alive())

    def test_nothing_but_the_stop_ends_it(self):
        looked = threading.Semaphore(0)

        def look(worker):
            looked.release()
            raise RuntimeError("Ada Example")
        with mock.patch.object(run.Worker, "_wanted", look):
            self.running()
            for _ in range(3):
                self.assertTrue(looked.acquire(timeout=20))
        self.assertTrue(self.delivered.acquire(timeout=20))
        self.assertNotIn("Ada", "\n".join(self.lines))


class InTheClient(ByTheRealClock):
    """`jobos client run`, with a recorder that records nothing and ends by itself."""

    def runs(self, ends):
        """Run the client with a recorder that ends once `ends()` is true."""
        class Recorder:
            stop_flag = False

            def __init__(self, cfg):
                pass

            def run(self):
                deadline = time.monotonic() + 20
                while not ends() and time.monotonic() < deadline:
                    time.sleep(0.02)
                return 0
        with mock.patch.object(supervisor, "Ring", Recorder), \
                mock.patch.object(supervisor, "cannot_start", lambda cfg: None), \
                mock.patch.object(run, "ChromeUse", lambda job, dirs: self.browser(job)):
            code, _, err = self.command("client", "run", home=self.job)
        self.assertEqual((code, err), (0, ""))

    def test_the_client_reads_while_it_records_and_closes_the_tab_at_its_end(self):
        self.runs(self.filed)
        self.assertEqual(len(self.filed()), 10)
        self.assertEqual(self.chrome.shown(), [])
        self.assertEqual(self.chrome.calls[-1], ("end",))
        self.assertEqual([thread.name for thread in threading.enumerate()
                          if thread.name == "reader"], [])

    def test_the_client_reads_and_ends_however_long_ago_the_computer_was_started(self):
        self.on_a_computer_of_any_age(
            self.test_the_client_reads_while_it_records_and_closes_the_tab_at_its_end)

    def test_the_end_of_the_client_waits_for_the_reader_some_seconds_and_no_longer(self):
        reader = mock.Mock()
        with mock.patch.object(run, "start", return_value=reader) as started:
            self.runs(lambda: True)
        started.assert_called_once()
        stop, dirs = started.call_args.args
        self.assertTrue(stop.is_set())
        self.assertEqual(dirs, self.dirs)
        self.assertEqual(reader.mock_calls, [mock.call.join(run.END_SECONDS)])


if __name__ == "__main__":
    unittest.main()
