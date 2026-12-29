"""From the switch to a task, once: the commands of a person on both computers, the client's
worker, the server's records, and between them the stand-in for the browser. The same path ends
at a browser that is closed, and there with the real way into it."""

import subprocess
import threading
import time
import unittest
from unittest import mock

from jobos.client.reader import browser as browsers
from jobos.client.reader import cli as reader_cli
from jobos.client.reader import run
from jobos.client.reader.browser import ChromeUse
from jobos.client.reader.redraw import Redraw
from tests.reader_run_support import Caller, Chrome, Served, Site
from tests.test_reader_run_cli import READY
from tests.test_reader_teams import A, BASE, Clock, at, chat

ASKED = "User Name, could you send me the report today?"
DRAFT = "Of course. It is attached, with the numbers of last week."


class FromTheSwitchToATask(Served):
    def setUp(self):
        super().setUp()
        hour_ago = self.minute(time.time() * 1000) - 60
        self.site = Site(Clock(), chat(A, numbers=[hour_ago]))
        self.chrome = Chrome(self.site, self.site.clock, self.tmp / "lease")
        patch = mock.patch.object(reader_cli, "ChromeUse", self.browser)
        patch.start()
        self.addCleanup(patch.stop)

    def browser(self, job, dirs=None):
        self.assertEqual(job, "acme")
        return Caller(self.chrome, READY)

    def minute(self, moment):
        """The minute of the page's clock in which `moment` lies, in milliseconds since 1970."""
        return (int(moment) - BASE) // 60_000

    def says(self, number, author, text):
        """A message that arrives in the chat at the minute `number`."""
        self.site.chats[A]["views"][0].append(number)
        self.site.words[at(number)] = {"author": author, "text": text}

    def ran(self, *words, home):
        code, out, err = self.command(*words, home=home)
        self.assertEqual((code, err), (0, ""), out)
        return out

    def passes(self):
        """The next pass of the worker, a minute after the last one: what it was."""
        self.site.clock.now += run.EVERY
        self.ahead += run.EVERY
        self.worker.step()
        return run.last_pass(self.dirs)

    def begins(self, browser):
        """The person pairs the laptop and switches its reader on, and the client starts with
        this way into the browser."""
        self.ran("client", "join", self.url, self.store.invite("acme"), "--name", "laptop",
                 home="laptop")
        self.ran("client", "reader", "on", "--name", "User Name", home="laptop")
        self.dirs = self.home("laptop")
        self.worker = run.Worker(threading.Event(), self.dirs, browser, self.site.clock)
        self.addCleanup(self.worker.end)

    def test_a_message_becomes_a_task_and_its_answer_closes_it(self):
        self.begins(self.browser)
        after = self.minute(run.switch(self.dirs).since) + 1
        self.says(after, "Ben Sample", ASKED)
        kept = self.passes()
        self.assertEqual((kept["ok"], kept["messages"], kept["filed"]), (True, 2, 1))
        listed = self.ran("server", "tasks", "acme", home="server")
        self.assertIn(ASKED, listed)
        self.assertIn("Ben Sample", listed)
        self.assertNotIn("Message", listed, "what was said before the switch is no task")

        kept = self.passes()
        self.assertEqual((kept["ok"], kept["filed"], kept["closed"]), (True, 0, 0))
        [task] = self.tasks.tasks("acme")
        self.assertEqual(self.ran("server", "tasks", "acme", home="server"), listed)

        self.tasks.draft("acme", task["id"], DRAFT)
        self.assertIn(DRAFT[:20], self.ran("server", "task", "acme", str(task["id"]),
                                           home="server"))
        self.says(after + 10, "User Name", DRAFT)
        kept = self.passes()
        self.assertEqual((kept["ok"], kept["filed"], kept["closed"]), (True, 0, 1))
        self.assertNotIn(ASKED, self.ran("server", "tasks", "acme", home="server"))
        self.assertIn(ASKED, self.ran("server", "tasks", "acme", "--state", "closed",
                                      home="server"))
        self.assertIn("filed 0 tasks and closed 1",
                      self.ran("client", "reader", "status", home="laptop"))

        self.ran("client", "reader", "off", home="laptop")
        self.worker.step()
        self.assertEqual(self.chrome.shown(), [])

    def test_a_browser_that_is_closed_is_never_started(self):
        """The browser tool is installed and Chrome is closed. Asked for a page then, the tool
        can start a browser by itself, so a pass starts no program at all."""
        tool = self.tmp / "chrome-use"
        tool.write_text("", encoding="utf-8")
        tool.chmod(0o755)

        def browser(job, dirs=None):
            return ChromeUse(job, tool, dirs=self.home("laptop"), home=self.tmp / "person",
                             env={}, redraw=Redraw(env={}, platform="none"))
        self.begins(browser)
        # The worker sets the deadline of the end by the test's clock, so the browser has to judge
        # it by that one. By the computer's own, the time would be up on any that has run for a
        # while, and the end would be given up before it could start anything.
        with mock.patch.object(browsers, "time", self.site.clock), \
                mock.patch.object(subprocess, "Popen") as started, \
                self.assertLogs("jobos.client", "WARNING") as told:
            for _ in range(3):
                self.assertEqual(self.passes()["error"], "not_connected")
            self.ran("client", "reader", "off", home="laptop")
            self.worker.step()
        started.assert_not_called()
        self.assertEqual(len(told.output), 1, "one line for the three passes")
        self.assertIn("It read nothing (not_connected): Chrome is closed",
                      self.ran("client", "reader", "status", home="laptop"))
        self.assertIn("Chrome is closed", self.ran("server", "reader", "acme", home="server"))


if __name__ == "__main__":
    unittest.main()
