"""`jobos client reader ...`, run as a person runs it, and the two places of the client's other
commands that know of the reader."""

import contextlib
import functools
import io
import json
import threading
import time
import unittest
from unittest import mock

from jobos import cli
from jobos.client import pairing
from jobos.client.reader import browser, run, teams
from jobos.client.reader import cli as reader_cli
from jobos.client.reader.browser import BrowserError
from jobos.client.recorder import supervisor
from tests.reader_run_support import SIGN_IN, Caller, Chrome, Page, Served, Site
from tests.test_reader_teams import A, B, C, ODD, SINCE, Clock, chat

READY = {"program": "/opt/example/chrome-use", "version": "1.7.4", "minimum": "1.7.4",
         "connected": True, "session": "jobos-acme", "redraw": "off:system", "error": "",
         "message": ""}
"""What `ChromeUse.describe` finds where nothing is missing."""

CLOSED = {**READY, "connected": False, "error": "not_connected", "message": browser.CLOSED}
MISSING = {**READY, "program": None, "version": None, "connected": False,
           "error": "not_installed", "message": "The program chrome-use was not found."}

WORDS = ("Message", "Ada", "Chat A", "Chat B", "@thread", "title of the page")
"""What the page says, which no command repeats. Each conversation's id has the fifth. Its
beginning, `19:`, can also be the time that a command prints."""


class Case(Served):
    """A computer that is paired, with a browser that shows the application."""

    def setUp(self):
        super().setUp()
        self.dirs = self.home("laptop")
        client, token = self.computer()
        self.pairing = pairing.Pairing(self.url, client.id, token,
                                       {"slug": "acme", "name": "Acme Ltd"})
        pairing.save(self.dirs, self.pairing)
        self.found = READY
        self.jobs = []
        self.shows(Site(Clock(), chat(A), chat(B)))
        patch = mock.patch.object(reader_cli, "ChromeUse", self.browser)
        patch.start()
        self.addCleanup(patch.stop)

    def shows(self, page):
        """The browser has no tab yet, and the application's address leads to `page`."""
        self.chrome = Chrome(page, Clock(), self.tmp / "lease")

    def browser(self, job, dirs):
        self.assertEqual(dirs, self.dirs)
        self.jobs.append(job)
        return Caller(self.chrome, self.found)

    def client(self, *words):
        return self.command("client", *words, home="laptop")

    def reader(self, *words, code=0):
        """What `jobos client reader` with `words` prints, and it says nothing of the page."""
        status, out, err = self.client("reader", *words)
        self.assertEqual((status, err), (code, ""), out)
        for word in WORDS:
            self.assertNotIn(word, out)
        return out

    def switches_on(self):
        return run.switch_on(self.dirs, ["User Name"], clock=lambda: SINCE / 1000)


class On(Case):
    def test_it_switches_the_reader_on_from_now(self):
        before = int(time.time() * 1000)
        out = self.reader("on", "--name", "User Name", "--name", "Name, User")
        made = run.switch(self.dirs)
        self.assertEqual((made.on, made.names), (True, ("User Name", "Name, User")))
        self.assertGreaterEqual(made.since, before)
        self.assertIn("The reader is on", out)
        self.assertIn("from now on becomes a task", out)
        self.assertIn("context", out)
        self.assertIn("`jobos client run`", out)
        self.assertIn('"User Name" or "Name, User"', out)
        self.assertIn("colleague whose name is written the same", out)
        self.assertIn("in another language the chat stays marked as read", out)
        self.assertIn("The daily pass of an agent, where one is on, is given the beginning of each "
                      "message that JobOS set aside", out)
        self.assertNotIn("before", out)
        self.assertNotIn("cannot work", out)

    def test_switching_on_again_says_that_the_moment_has_moved(self):
        self.switches_on()
        for off in (False, True):
            with self.subTest(off=off):
                if off:
                    run.switch_off(self.dirs)
                self.assertIn("It was on before, and counts from now",
                              self.reader("on", "--name", "User Name"))
        self.assertGreater(run.switch(self.dirs).since, SINCE)

    def test_what_keeps_the_reader_from_working_is_said_and_it_is_on_all_the_same(self):
        for found in (CLOSED, MISSING):
            with self.subTest(error=found["error"]):
                self.found = found
                out = self.reader("on", "--name", "User Name")
                self.assertIn("cannot work yet: " + found["message"], out)
                self.assertIn("`jobos client reader check`", out)
                self.assertTrue(run.switch(self.dirs).on)

    def test_a_computer_that_is_not_paired_has_no_reader(self):
        pairing.clear(self.dirs)
        code, out, err = self.client("reader", "on", "--name", "User Name")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("jobos: this computer is not paired"), err)
        self.assertIn("jobos client join", err)
        self.assertFalse(run.switch_file(self.dirs).exists())

    def test_without_a_name_nothing_is_switched_on(self):
        code, _, err = self.client("reader", "on", "--name", "  ")
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith("jobos: the reader needs the name"), err)
        with self.assertRaises(SystemExit) as caught:
            self.client("reader", "on")
        self.assertEqual(caught.exception.code, 2)
        self.assertFalse(run.switch_file(self.dirs).exists())


class Off(Case):
    def test_it_switches_the_reader_off(self):
        self.switches_on()
        out = self.reader("off")
        self.assertFalse(run.switch(self.dirs).on)
        self.assertEqual(run.switch(self.dirs).names, ("User Name",))
        self.assertIn("within ten seconds", out)
        self.assertIn("closes its tab", out)

    def test_a_reader_that_is_not_on_is_left_as_it_is(self):
        self.assertIn("not switched on", self.reader("off"))
        self.assertFalse(run.switch_file(self.dirs).exists())


class Status(Case):
    def keeps(self, **changes):
        """The file as the worker keeps it after a pass."""
        note = {"at": 1_798_100_000, "ok": True, "error": "", "detail": "", "seconds": 9.2,
                "rows": 12, "read": 3, "failed": 1, "skipped": 2, "messages": 14,
                "restored": 1, "lost": 4, "filed": 5, "closed": 6,
                "frames": {"asked": 31, "late": 7, "worst": 1.3, "redraws": 0,
                           "redraw": "off:system"}, **changes}
        run.files.write_json(run.status_file(self.dirs), note)
        return note

    def at(self, moment):
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(moment))

    def test_a_reader_that_was_never_on(self):
        out = self.reader("status")
        self.assertIn("The reader is off", out)
        self.assertIn("jobos client reader on --name", out)
        self.assertNotIn("pass", out)

    def test_a_reader_that_is_on_and_made_no_pass_yet(self):
        self.switches_on()
        out = self.reader("status")
        self.assertIn(f"The reader is on since {self.at(SINCE / 1000)}", out)
        self.assertIn('"User Name"', out)
        self.assertIn("No pass has been made yet", out)
        self.assertNotIn("paused", out)
        pairing.paused_flag(self.dirs).touch()
        self.assertIn("paused", self.reader("status"))

    def test_the_last_pass(self):
        self.switches_on()
        self.keeps()
        out = self.reader("status")
        for said in (self.at(1_798_100_000), "9.2 seconds", "12 chats", "3 were read",
                     "1 could not be read", "2 were left for a later pass", "14 messages",
                     "filed 5 tasks", "closed 6", "1 given back", "4 lost", "31 asked", "7 late",
                     "1.3 seconds"):
            self.assertIn(said, out)

    def test_one_is_one(self):
        self.switches_on()
        self.keeps(rows=1, messages=1, filed=1, read=1, failed=0, skipped=0)
        out = self.reader("status")
        for said in ("1 chat:", "1 was read", "1 message,", "filed 1 task "):
            self.assertIn(said, out)

    def test_a_pass_that_failed(self):
        self.switches_on()
        self.keeps(ok=False, error="not_connected", detail=browser.CLOSED, read=0, failed=0,
                   rows=0, messages=0, filed=0, closed=0, frames={}, restored=0, lost=0)
        out = self.reader("status")
        self.assertIn(f"It read nothing (not_connected): {browser.CLOSED}", out)
        for absent in ("The list", "delivered", "Frames", "given back"):
            self.assertNotIn(absent, out)

    def test_a_mark_that_a_failed_pass_lost_is_said(self):
        self.switches_on()
        self.keeps(ok=False, error="failed", detail="1 chat could not be read: 1 deadline.",
                   restored=0)
        self.assertIn("0 given back, 4 lost", self.reader("status"))

    def test_as_json(self):
        self.assertEqual(json.loads(self.reader("status", "--json")),
                         {"on": False, "since": 0, "names": [], "source": "teams",
                          "last_pass": None})
        self.switches_on()
        note = self.keeps()
        self.assertEqual(json.loads(self.reader("status", "--json")),
                         {"on": True, "since": SINCE, "names": ["User Name"], "source": "teams",
                          "last_pass": note})

    def test_a_file_of_another_form_is_no_pass(self):
        self.switches_on()
        run.files.write_json(run.status_file(self.dirs), {"at": 1_798_100_000, "ok": True})
        self.assertIn("No pass has been made yet", self.reader("status"))


class TheShortName(Case):
    """In a group a message is for the person where one of their names stands in it."""

    def status(self, *names):
        run.switch_on(self.dirs, names, clock=lambda: SINCE / 1000)
        return self.reader("status")

    def test_the_status_says_what_a_full_name_alone_costs_and_the_command_that_mends_it(self):
        out = self.status("User Name")
        self.assertIn("\nA question in a group that calls you by a shorter name is set aside. If "
                      "colleagues do that, give that name as well: jobos client reader on "
                      '--name "User Name" --name SHORTER\n', out)
        self.assertIn("\nIt counts anew then: what was sent until then and is not read yet "
                      "becomes no task.\n", out)

    def test_switching_on_says_the_same_right_after_the_names(self):
        """That is the moment at which the person can put it right."""
        out = self.reader("on", "--name", "User Name")
        self.assertIn("would be taken for you.\nA question in a group that calls you by a shorter "
                      "name is set aside. If colleagues do that, give that name as well: jobos "
                      'client reader on --name "User Name" --name SHORTER\nIt counts anew then: ',
                      out)
        self.assertNotIn("by a shorter name",
                         self.reader("on", "--name", "User Name", "--name", "User"))

    def test_it_is_said_where_a_name_of_several_words_has_no_part_among_the_others(self):
        for names, says in ((("User Name",), True), (("Name, User", "User Name"), True),
                            (("User Name", "Benny"), True),
                            (("User Name", "Name, User", "user"), False),
                            (("Name, User", "name"), False), (("User", "User Name"), False),
                            (("User",), False), (("Mary-Ann",), False)):
            with self.subTest(names=names):
                self.assertEqual("by a shorter name" in self.status(*names), says)

    def test_the_command_has_every_name_that_was_given(self):
        """Switched on again the reader knows the names of that command alone."""
        self.assertIn('on --name "User Name" --name "Name, User" --name SHORTER\n',
                      self.status("User Name", "Name, User"))

    def test_a_reader_that_is_off_says_nothing_of_it(self):
        run.switch_on(self.dirs, ["User Name"], clock=lambda: SINCE / 1000)
        run.switch_off(self.dirs)
        self.assertNotIn("by a shorter name", self.reader("status"))

    def test_the_help_asks_for_it(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(["client", "reader", "on", "--help"])
        self.assertIn("and the one by which colleagues call you",
                      " ".join(out.getvalue().split()))


class Check(Case):
    def test_a_computer_that_has_what_the_reader_needs(self):
        out = self.reader("check")
        for said in ("/opt/example/chrome-use", "version 1.7.4", "1.7.4 or newer",
                     "Chrome is connected", "has what the reader needs"):
            self.assertIn(said, out)
        self.assertEqual(self.jobs, ["acme"])

    def test_what_is_missing_is_said_in_the_browsers_words(self):
        """A tool can be there and its version not known: it was not asked for it, as on
        Windows while Chrome is closed, or it did not say it."""
        for found, said in ((CLOSED, "Chrome is not connected"),
                            (MISSING, "The reader takes chrome-use 1.7.4 or newer"),
                            ({**CLOSED, "version": None}, "chrome-use, and its version is not "
                                                          "known.")):
            with self.subTest(error=found["error"], version=found["version"]):
                self.found = found
                out = self.reader("check", code=1)
                self.assertIn(said, out)
                self.assertIn("The reader cannot work yet: " + found["message"], out)
                self.assertNotIn("has what the reader needs", out)
                self.assertEqual("The browser tool is" in out, found["program"] is not None)

    def test_it_asks_nothing_of_the_browser_and_needs_no_lease(self):
        self.chrome.directory.mkdir()
        with supervisor.claim(str(self.chrome.directory)):
            self.reader("check")
        self.assertEqual(self.chrome.calls, [])

    def test_as_json(self):
        for found, code in ((READY, 0), (CLOSED, 1)):
            self.found = found
            self.assertEqual(json.loads(self.reader("check", "--json", code=code)), found)

    def test_a_computer_that_is_not_paired_can_be_checked(self):
        pairing.clear(self.dirs)
        self.reader("check")
        self.assertEqual(self.jobs, [""])


class CheckThePage(Case):
    def setUp(self):
        super().setUp()
        self.shows(Site(Clock(), {**chat(A), "unread": True, "section": ""},
                        {**chat(B), "section": "chats"}, {**chat(C), "section": "custom-folder"},
                        {**chat(ODD), "section": "Ada's folder"}))

    def test_it_says_the_shapes_of_the_page_and_no_word_of_it(self):
        out = self.reader("check", "--page")
        self.assertEqual(out.splitlines(), [
            "The page is the application's: yes",
            "The page is hidden: yes",
            "Rows in the list of chats: 4",
            "Rows with an id of the form that the reader takes: 3",
            "Rows that are drawn unread: 1",
            "Sections of the list: another 1, chats 1, custom-folder 1, without one 1",
            "Kinds of chats: two people 0, group 0, meeting 0, not known 4"])

    def test_as_json(self):
        self.assertEqual(json.loads(self.reader("check", "--page", "--json")), {
            "error": "", "message": "", "application": True, "hidden": True, "rows": 4,
            "ids": 3, "unread": 1,
            "sections": {"another": 1, "chats": 1, "custom-folder": 1, "without one": 1},
            "kinds": {"two": 0, "group": 0, "meeting": 0, "": 4}})

    def test_it_opens_no_chat(self):
        self.reader("check", "--page")
        self.assertEqual(self.chrome.pages["t1"].opened, [])
        self.assertEqual({call[0] for call in self.chrome.calls},
                         {"end", "open", "frame", "evaluate"})

    def test_what_a_page_that_is_not_ready_shows_is_said_as_well(self):
        """That is what the command is for: the reader finds nothing, and somebody without an
        account is to say what changed."""
        self.shows(Page(teams.HOSTS[0]))
        with mock.patch.object(run, "READY_SECONDS", 0):
            out = self.reader("check", "--page", code=1)
        self.assertIn("The page is the application's: yes", out)
        self.assertIn("Rows in the list of chats: 0", out)
        self.assertIn("Sections of the list: none", out)
        self.assertIn("The reader cannot read this page: Teams showed no list of chats", out)
        self.shows(Page("login.example.com", visibility="visible"))
        found = json.loads(self.reader("check", "--page", "--json", code=1))
        self.assertEqual((found["error"], found["application"], found["hidden"]),
                         ("shown", False, False))

    def test_without_a_page_there_are_no_shapes(self):
        self.chrome.open = mock.Mock(side_effect=BrowserError("not_connected", browser.CLOSED))
        out = self.reader("check", "--page", code=1)
        self.assertEqual(out, f"The reader cannot read this page: {browser.CLOSED}\n")
        self.assertEqual(json.loads(self.reader("check", "--page", "--json", code=1)),
                         {"error": "not_connected", "message": browser.CLOSED})

    def test_it_waits_for_a_pass_that_is_under_way(self):
        self.chrome.directory.mkdir()
        with supervisor.claim(str(self.chrome.directory)), \
                mock.patch.object(run, "lease", functools.partial(run.lease, seconds=0.2)), \
                mock.patch.object(run, "LEASE_EVERY", 0.05):
            out = self.reader("check", "--page", code=1)
        self.assertIn("Another program of JobOS", out)
        self.assertEqual(self.chrome.calls, [], "nothing is asked without the lease")

    def test_with_the_switch_off_no_tab_is_left(self):
        self.reader("check", "--page")
        self.assertEqual(self.chrome.shown(), [])
        self.shows(Page("portal.example.com"))
        self.reader("check", "--page", code=1)
        self.assertEqual(self.chrome.shown(), [])
        self.assertIs(supervisor.claimed(self.chrome.directory), False)

    def test_a_ctrl_c_ends_it_with_a_sentence_and_leaves_no_tab(self):
        self.chrome.when["frame", 1] = mock.Mock(side_effect=KeyboardInterrupt)
        code, out, err = self.client("reader", "check", "--page")
        self.assertEqual((code, out.strip()), (1, ""))
        self.assertTrue(err.startswith("jobos: the check was ended"), err)
        self.assertEqual(self.chrome.shown(), [])

    def test_a_session_that_cannot_be_ended_does_not_hide_what_was_found(self):
        self.chrome.end = mock.Mock(side_effect=[None, BrowserError("failed", "No.")])
        self.assertIn("Rows in the list of chats: 4", self.reader("check", "--page"))

    def test_a_running_reader_goes_on_in_the_tab_that_the_check_leaves(self):
        """The check is another caller of the browser tool, so its first tab ends the session
        and the reader's own tab with it."""
        self.switches_on()
        worker = run.Worker(threading.Event(), self.dirs, lambda job: self.browser(
            job, self.dirs), self.chrome.passing)
        self.addCleanup(worker.end)
        worker.step()
        self.assertEqual([tab for tab, _ in self.chrome.shown()], ["t1"])
        self.reader("check", "--page")
        self.assertEqual([tab for tab, _ in self.chrome.shown()], ["t2"])
        self.chrome.passing.now += run.EVERY
        worker.step()
        self.assertIs(run.last_pass(self.dirs)["ok"], True)
        self.assertEqual(self.chrome.shown(), [("t2", teams.ADDRESS)])
        self.assertEqual(len(self.chrome.of("open")), 2)

    def test_a_reader_at_a_sign_in_is_told_as_that(self):
        self.shows(Page("login.example.com"))
        self.switches_on()
        out = self.reader("check", "--page", code=1)
        self.assertIn("asks for a sign-in", out)
        self.assertIn("The page is the application's: no", out)
        self.assertEqual(len(self.chrome.shown()), 1, "the person signs in there")
        self.assertNotIn(SIGN_IN, out)
        self.assertNotIn("a tab of your own", out)

    def test_with_the_reader_off_the_person_is_not_sent_to_a_tab_that_is_closed(self):
        self.shows(Page("login.example.com"))
        out = self.reader("check", "--page", code=1)
        self.assertEqual(self.chrome.shown(), [])
        self.assertIn("its tab is closed again. Sign in to Teams in a tab of your own.", out)
        self.shows(Page("portal.example.com"))
        self.assertNotIn("closed again", self.reader("check", "--page", code=1))


class TheClientsOtherCommands(Case):
    def test_the_status_of_the_client_says_whether_the_reader_is_on(self):
        self.assertIn("The reader of your chats is off.", self.client("status")[1])
        self.switches_on()
        self.assertIn("The reader of your chats is on; `jobos client reader status` says how it "
                      "goes.", self.client("status")[1])

    def test_leaving_removes_the_switch_and_what_the_last_pass_was(self):
        self.switches_on()
        run.files.write_json(run.status_file(self.dirs), {"at": 1})
        code, _, _ = self.client("leave")
        self.assertEqual(code, 0)
        self.assertIsNone(pairing.load(self.dirs))
        self.assertFalse(run.switch_file(self.dirs).exists())
        self.assertFalse(run.status_file(self.dirs).exists())


if __name__ == "__main__":
    unittest.main()
