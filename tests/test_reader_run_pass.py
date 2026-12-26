"""One pass of the reader: from the server's plan to the delivery and what became of it.

The server is a real one in the test's process, and the browser is the stand-in with a page
of the application in its tab (`tests/reader_run_support.py`).
"""

import json
import subprocess
import sys
import unittest
import warnings
from unittest import mock

from jobos.client import api as client_api
from jobos.client.api import Refused, Unreachable
from jobos.client.reader import browser, run, teams
from jobos.client.reader.browser import BrowserError
from jobos.client.recorder import supervisor
from jobos.server import tasks
from tests.reader_run_support import SIGN_IN, Chrome, Page, Served, Site
from tests.test_reader_teams import A, B, C, SINCE, Clock, at, chat

THERE = teams.ADDRESS
HOST = teams.HOSTS[0]
CONTRACT = ("not_installed", "too_old", "not_connected", "signed_out", "not_ready", "busy",
            "shown", "deadline", "refused", "script", "failed")
"""The errors a pass may deliver."""


def fault(code):
    """An error of the browser."""
    return BrowserError(code, "A sentence of the browser's.")


HOLDER = """
import sys
from jobos.client.recorder import supervisor
held = supervisor.claim(sys.argv[1])
print("held", flush=True)
sys.stdin.read()
"""
"""A program that holds the lease on the browser until its input ends."""


class Case(Served):
    """A paired computer whose reader is switched on, and a browser that shows the
    application."""

    def setUp(self):
        super().setUp()
        self.clock = Clock()
        self.client, token = self.computer()
        self.server = self.api(token)
        self.switched = run.Switch(True, SINCE, ("User Name",))
        self.shows(chat(A), chat(B), chat(C))

    def shows(self, *chats, **how):
        self.site = Site(self.clock, *chats, **how)
        self.chrome = Chrome(self.site, self.clock, self.tmp / "reader")
        self.chrome.put(THERE, self.site)

    def make(self):
        return run.make_pass(self.chrome, self.server, self.switched, clock=self.clock)

    def fails(self):
        """A pass that is not `ok`: its error and its sentence. The server has kept both, and
        the sentence holds no word of the page."""
        delivery, answer = self.make()
        self.assertIs(delivery["ok"], False)
        self.assertEqual(answer, {"ok": True, "filed": 0, "closed": 0})
        self.assertIn(delivery["error"], CONTRACT)
        [reader] = self.tasks.reader("acme")
        self.assertEqual((reader["error"], reader["detail"]),
                         (delivery["error"], delivery["detail"]))
        for word in ("Message", "Ada", "Example", "Chat A", "Chat B", "title of the page"):
            self.assertNotIn(word, delivery["detail"])
        self.assertTrue(delivery["detail"].endswith("."), delivery["detail"])
        self.delivery = delivery
        return delivery["error"], delivery["detail"]

    def planned(self, **changes):
        """The server's plan is that for chats it knows nothing of, with `changes`."""
        plan = {"since": 0, "known": {}, "force": [], "limits": tasks.LIMITS, **changes}
        return mock.patch.object(self.server, "reader_plan", return_value=plan)

    def opening(self, number):
        """Which call of `evaluate` opens the chat with this number. The pass that shows it is
        made here, and the next one finds the chats as they were, some hours later."""
        self.make()
        scripts = [call[2] for call in self.chrome.of("evaluate")]
        places = [place for place, script in enumerate(scripts, 1)
                  if script == teams.scripts.OPEN]
        self.shows(*self.site.chats.values())
        self.ahead += 7200
        return places[number - 1]

    def words(self, delivery):
        """The outcome of each chat that a delivery tells of."""
        return [(read["id"], "skipped" if read.get("skipped") else read.get("error", "read"),
                 read.get("mark", "")) for read in delivery["reads"]]


class APass(Case):
    def test_a_pass_files_a_task_for_each_new_message(self):
        delivery, answer = self.make()
        self.assertEqual(answer, {"ok": True, "filed": 15, "closed": 0})
        self.assertEqual(len(self.tasks.tasks("acme")), 15)
        self.assertEqual({key: delivery[key] for key in ("source", "since", "self", "ok",
                                                         "error", "detail")},
                         {"source": "teams", "since": SINCE, "self": ["User Name"], "ok": True,
                          "error": "", "detail": ""})
        self.assertEqual([row["id"] for row in delivery["list"]], [A, B, C])
        self.assertEqual(self.words(delivery), [(A, "read", ""), (B, "read", ""),
                                                (C, "read", "")])

    def test_a_second_pass_reads_by_what_the_server_knows(self):
        self.make()
        self.ahead = 60
        delivery, answer = self.make()
        self.assertEqual(answer, {"ok": True, "filed": 0, "closed": 0})
        self.assertEqual(delivery["reads"][0]["id"], A, "the first chat is read at every pass")
        self.assertEqual(len(self.tasks.tasks("acme")), 15)

    def test_messages_are_work_from_the_newer_of_two_moments_on(self):
        """The server's moment is the newest that any computer of the job has delivered."""
        for servers, own in ((at(3), at(1)), (at(1), at(3)), ("0", at(3))):
            with self.subTest(servers=servers, own=own):
                self.switched = run.Switch(True, int(own), ("User Name",))
                with self.planned(since=int(servers)):
                    delivery, _ = self.make()
                [first, *_] = delivery["reads"]
                self.assertEqual([message["context"] for message in first["messages"]],
                                 [True, True, True, True, False])
                self.assertEqual(delivery["since"], int(own), "the switch's own is delivered")

    def test_the_seconds_are_those_from_before_the_plan_to_the_delivery(self):
        """The list has a row without a chat's id, so that no chat is opened."""
        def plan(source):
            self.clock.now += 3
            return {"since": 0, "known": {}, "force": [], "limits": tasks.LIMITS}
        self.site.costs = {"list": 5.0}
        self.site.answers["list"] = [{"visibility": "hidden", "host": HOST, "rows": [{}]}]
        with mock.patch.object(self.server, "reader_plan", plan):
            self.assertEqual(self.make()[0]["seconds"], 8.0)

    def test_the_wait_for_the_lease_is_no_time_of_the_pass(self):
        self.chrome.directory.mkdir()
        held = supervisor.claim(str(self.chrome.directory))
        self.site.answers["list"] = [{"visibility": "hidden", "host": HOST, "rows": [{}]}]
        self.site.costs = {"list": 5.0}
        self.clock.sleep = lambda seconds: (held.close(), Clock.sleep(self.clock, seconds))
        with mock.patch.object(supervisor, "LOCK_PAUSE", 0):
            self.assertEqual(self.make()[0]["seconds"], 5.0)
        self.assertEqual(self.clock.slept, [0.5])

    def test_the_frames_are_the_browsers_own_count(self):
        delivery, _ = self.make()
        self.assertEqual(delivery["frames"], self.chrome.frames)
        self.assertGreater(delivery["frames"]["asked"], 3)

    def test_every_step_of_the_reads_ends_at_the_plans_seconds_and_some_for_the_marks(self):
        deadlines = []
        self.chrome.when["evaluate", 2] = lambda: deadlines.append(self.chrome.deadline)
        self.chrome.when["frame", 1] = lambda: deadlines.append(self.chrome.deadline)
        self.make()
        self.assertEqual(deadlines, [None, 500.0 + tasks.LIMITS["seconds"] + 15])
        self.assertIsNone(self.chrome.deadline)

    def test_the_deadline_is_taken_away_whatever_ends_the_reads(self):
        with mock.patch.object(teams, "read", side_effect=ZeroDivisionError):
            with self.assertRaises(ZeroDivisionError):
                self.make()
        self.assertIsNone(self.chrome.deadline)

    def test_nothing_is_typed_and_nothing_sent(self):
        self.shows(chat(A, unread=True, mark="hand"), chat(B))
        self.make()
        self.assertEqual({call[0] for call in self.chrome.calls} - {"key"},
                         {"tabs", "frame", "evaluate", "click"})
        self.assertLessEqual({call[2] for call in self.chrome.of("key")}, {"Escape"})


class WhenItIsOk(Case):
    def test_one_chat_that_was_read_is_enough(self):
        self.site.answers["open"] = [fault("deadline"), None, fault("script")]
        delivery, _ = self.make()
        self.assertEqual((delivery["ok"], delivery["error"], delivery["detail"]), (True, "", ""))
        self.assertEqual([word for _, word, _ in self.words(delivery)],
                         ["deadline", "read", "script"])

    def test_a_list_that_asks_for_no_chat_is_enough(self):
        self.make()
        delivery, answer = self.make()
        self.assertEqual(delivery["reads"], [], "every chat was read a moment ago")
        self.assertIs(delivery["ok"], True)

    def test_chats_that_were_left_for_the_next_pass_did_not_fail(self):
        with self.planned(limits={**tasks.LIMITS, "seconds": -1}):
            delivery, _ = self.make()
        self.assertEqual([word for _, word, _ in self.words(delivery)], ["skipped"] * 3)
        self.assertIs(delivery["ok"], True)

    def test_where_every_read_failed_the_sentence_counts_them(self):
        self.shows(chat(A), chat(B, control=True), chat(C, control=True))
        self.site.answers["open"] = [fault("script")]
        self.assertEqual(self.fails(), ("failed", "3 chats could not be read: 2 unsure, "
                                                  "1 script."))
        self.assertEqual(len(self.delivery["list"]), 3)

    def test_one_chat_is_one_chat(self):
        self.shows(chat(A, control=True))
        self.assertEqual(self.fails(), ("failed", "1 chat could not be read: 1 unsure."))

    def test_a_pass_that_failed_tells_of_the_marks_it_lost(self):
        self.shows(chat(A, unread=True))
        self.site.answers["open"] = [fault("deadline")]
        self.site.answers["row"] = [fault("deadline")]
        self.assertEqual(self.fails()[0], "failed")
        self.assertEqual(self.words(self.delivery), [(A, "deadline", "lost")])
        [event] = self.tasks.events("acme")
        self.assertEqual((event["kind"], event["conversation"]), ("mark_lost", A))


class TheTabThatIsShown(Case):
    def test_the_reads_that_were_made_are_delivered(self):
        self.site.shows = ("open", 2)
        delivery, answer = self.make()
        self.assertIs(delivery["ok"], True)
        self.assertEqual(self.words(delivery), [(A, "read", "")])
        self.assertEqual(answer["filed"], 5)

    def test_where_none_was_made_the_pass_says_that_the_tab_was_shown(self):
        self.site.shows = ("open", 1)
        self.assertEqual(self.fails()[0], "shown")
        [reader] = self.tasks.reader("acme")
        self.assertEqual((reader["failed"], reader["busy"]), (0, 1), "nobody's fault")

    def test_that_a_read_had_failed_before_does_not_make_it_a_fault(self):
        self.site.answers["open"] = [fault("script")]
        self.site.shows = ("open", 2)
        self.assertEqual(self.fails()[0], "shown")

    def test_a_tab_that_was_shown_from_the_start_opens_no_chat(self):
        self.site.visibility = "visible"
        self.assertEqual(self.fails()[0], "shown")
        self.assertEqual(self.site.opened, [])


class TheTabThatThePersonCloses(Case):
    def closes(self, name, count):
        """The person closes the reader's tab just before a call of the browser."""
        self.chrome.when[name, count] = lambda: self.chrome.closes("t1")

    def test_the_reads_that_were_made_are_delivered(self):
        self.closes("evaluate", self.opening(2))
        delivery, _ = self.make()
        self.assertIs(delivery["ok"], True)
        self.assertEqual(self.words(delivery), [(A, "read", "")],
                         "the chats that were not reached did not fail")
        self.assertEqual(self.chrome.of("open"), [])

    def test_where_none_was_made_the_sentence_says_what_comes_next(self):
        self.closes("evaluate", 2)
        error, sentence = self.fails()
        self.assertEqual(error, "failed")
        self.assertIn("closed in Chrome", sentence)
        self.assertIn("next pass opens a new one", sentence)
        self.assertEqual(self.delivery["reads"], [])
        self.assertEqual(self.chrome.of("open"), [])

    def test_a_mark_that_was_lost_with_it_is_told(self):
        self.shows(chat(A, unread=True), chat(B))
        self.closes("evaluate", 3)
        self.assertEqual(self.fails()[0], "failed")
        self.assertEqual(self.words(self.delivery), [(A, "closed", "lost")])
        [event] = self.tasks.events("acme")
        self.assertEqual(event["kind"], "mark_lost")

    def test_it_is_the_same_before_a_chat_was_opened(self):
        self.closes("frame", 1)
        error, sentence = self.fails()
        self.assertEqual(error, "failed")
        self.assertIn("next pass opens a new one", sentence)

    def test_the_next_pass_opens_a_new_tab(self):
        self.closes("frame", 1)
        self.make()
        self.assertIs(self.make()[0]["ok"], True)
        self.assertEqual(self.chrome.of("open"), [("open", THERE)])


class TheBrowserThatGoes(Case):
    """The person closes the browser while chats are read, or closes it and starts it again. The
    reader's tab goes with it, so no chat after that is reached."""

    HOW = (("quits", "not_connected"), ("restarts", "replaced"))

    def goes(self, how, call):
        self.chrome.when["evaluate", call] = getattr(self.chrome, how)

    def test_the_reads_that_were_made_are_delivered(self):
        for how, _ in self.HOW:
            with self.subTest(how=how):
                self.shows(chat(A), chat(B), chat(C))
                self.goes(how, self.opening(2))
                delivery, _ = self.make()
                self.assertIs(delivery["ok"], True)
                self.assertEqual(self.words(delivery), [(A, "read", "")])
                self.ahead += 7200

    def test_no_mark_is_told_as_lost_of_a_chat_that_was_not_reached(self):
        """The chat at hand may have been opened just before, so its mark is told."""
        for how, code in self.HOW:
            with self.subTest(how=how):
                self.shows(*(chat(cid, unread=True) for cid in (A, B, C)))
                self.goes(how, self.opening(2))
                self.tasks.events("acme")
                delivery, _ = self.make()
                self.assertEqual(self.words(delivery), [(A, "read", ""), (B, code, "lost")])
                self.ahead += 7200
        self.assertEqual([(event["kind"], event["title"]) for event in self.tasks.events("acme")],
                         [("mark_lost", "Chat b")] * 2)

    def test_where_none_was_made_the_pass_says_what_became_of_the_browser(self):
        for how, told in (("quits", ("not_connected", browser.CLOSED)),
                          ("restarts", ("failed", browser.replaced().message))):
            with self.subTest(how=how):
                self.shows(chat(A), chat(B), chat(C))
                self.goes(how, 2)
                self.assertEqual(self.fails(), told)
                self.assertEqual(self.delivery["reads"], [])

    def test_a_connection_that_was_away_for_a_moment_ends_no_pass(self):
        self.site.answers["open"] = [fault("not_connected")]
        delivery, _ = self.make()
        self.assertEqual(self.words(delivery), [(A, "not_connected", ""), (B, "read", ""),
                                                (C, "read", "")])

    def test_neither_a_chat_that_the_time_left_out_was_reached(self):
        call = self.opening(2)

        def closes_late():
            self.chrome.closes("t1")
            self.clock.now += tasks.LIMITS["seconds"]
        self.chrome.when["evaluate", call] = closes_late
        delivery, _ = self.make()
        self.assertEqual(self.words(delivery), [(A, "read", "")])


class WhatEndsAPass(Case):
    def test_a_fault_of_the_browser_is_the_error_of_the_pass(self):
        for code in ("not_installed", "too_old", "not_connected", "deadline", "refused",
                     "failed"):
            with self.subTest(code=code):
                self.shows(chat(A))
                self.chrome.tabs = mock.Mock(side_effect=fault(code))
                self.assertEqual(self.fails(), (code, "A sentence of the browser's."))
                self.assertEqual((self.delivery["list"], self.delivery["reads"]), ([], []))

    def test_a_script_that_fails_twice_is_one(self):
        broken = Page(HOST, fault=browser.script_error("TypeError"))
        self.chrome = Chrome(broken, self.clock, self.tmp / "reader")
        self.chrome.put(THERE, broken)
        self.assertEqual(self.fails()[0], "script")

    def test_a_sign_in_and_a_page_that_does_not_come_are(self):
        self.chrome = Chrome(Page("portal.example.com"), self.clock, self.tmp / "reader")
        self.assertEqual(self.fails()[0], "not_ready")
        self.chrome.put(SIGN_IN, Page("login.example.com"))
        self.assertEqual(self.fails()[0], "signed_out")
        self.assertEqual(self.chrome.shown(), [("t2", SIGN_IN)])

    def test_a_code_that_the_server_has_no_word_for_is_told_as_failed(self):
        for error in (browser.replaced(), browser.unloaded(), fault("new")):
            with self.subTest(code=error.code):
                self.chrome.frame = mock.Mock(side_effect=error)
                self.assertEqual(self.fails(), ("failed", error.message))

    def test_without_a_plan_nothing_is_asked_of_the_browser_and_nothing_delivered(self):
        self.store.revoke(self.client.id)
        with mock.patch.object(self.server, "reader_pass") as sent:
            with self.assertRaises(Refused) as caught:
                self.make()
        self.assertEqual(caught.exception.error, "revoked")
        sent.assert_not_called()
        self.assertEqual(self.chrome.calls, [])

    def test_what_was_read_is_dropped_where_the_server_does_not_take_it(self):
        for error in (Unreachable("away"), Refused(500, {"error": "server_error"})):
            with self.subTest(error=error):
                self.shows(chat(A))
                with mock.patch.object(self.server, "reader_pass", side_effect=error):
                    with self.assertRaises(type(error)):
                        self.make()
        self.assertEqual(self.tasks.tasks("acme"), [])
        self.shows(chat(A))
        self.assertEqual(self.make()[1]["filed"], 5, "a later pass reads the same again")

    def test_an_error_that_nobody_expects_is_not_dressed_as_a_failed_pass(self):
        self.chrome.tabs = mock.Mock(side_effect=KeyError("x"))
        with self.assertRaises(KeyError):
            self.make()


class TheLease(Case):
    def held_by_another(self):
        """Another process that holds the lease until the test ends it."""
        self.chrome.directory.mkdir(exist_ok=True)
        other = subprocess.Popen([sys.executable, "-c", HOLDER, str(self.chrome.directory)],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(other.communicate)
        self.assertEqual(other.stdout.readline().strip(), b"held")
        return other

    def test_a_pass_waits_twenty_seconds_for_another_program_and_says_so(self):
        self.held_by_another()
        with mock.patch.object(supervisor, "LOCK_PAUSE", 0):
            error, sentence = self.fails()
        self.assertEqual(error, "busy")
        self.assertIn("20 seconds", sentence)
        self.assertEqual(self.clock.slept, [0.5] * 40)
        self.assertEqual(self.chrome.calls, [], "nothing is asked of the browser")
        [reader] = self.tasks.reader("acme")
        self.assertEqual((reader["failed"], reader["busy"]), (0, 1))

    def test_a_pass_goes_on_as_soon_as_the_other_program_is_done(self):
        other = self.held_by_another()

        def sleep(seconds):
            if len(self.clock.slept) == 3:
                other.communicate()
            Clock.sleep(self.clock, seconds)
        self.clock.sleep = sleep
        with mock.patch.object(supervisor, "LOCK_PAUSE", 0):
            self.assertIs(self.make()[0]["ok"], True)
        self.assertEqual(self.clock.slept[:5].count(0.5), 4)

    def test_it_is_held_until_the_server_has_answered_and_not_longer(self):
        real = self.server.reader_pass

        def sent(delivery):
            self.assertIs(supervisor.claimed(self.chrome.directory), True)
            return real(delivery)
        with mock.patch.object(self.server, "reader_pass", sent):
            self.make()
        self.assertIs(supervisor.claimed(self.chrome.directory), False)

    def test_it_is_given_up_whatever_ends_the_pass(self):
        """A file that is left to the interpreter to close is given up late, or never, and the
        interpreter warns of it."""
        self.chrome.tabs = mock.Mock(side_effect=KeyError("x"))
        with warnings.catch_warnings(record=True) as warned:
            warnings.simplefilter("always")
            with self.assertRaises(KeyError):
                self.make()
        self.assertEqual([str(one.message) for one in warned
                          if supervisor.LOCK in str(one.message)], [])
        self.assertIs(supervisor.claimed(self.chrome.directory), False)

    def test_a_directory_that_cannot_be_locked_fails_the_pass(self):
        with mock.patch.object(supervisor, "claim", side_effect=OSError(37, "No locks")):
            error, sentence = self.fails()
        self.assertEqual(error, "failed")
        self.assertIn("No locks", sentence)
        self.assertEqual(self.chrome.calls, [])


class TheSizeOfADelivery(Case):
    def test_reads_are_left_out_from_the_end_until_it_fits(self):
        whole, _ = self.make()
        size = len(client_api.encoded(whole))
        two = len(client_api.encoded({**whole, "reads": whole["reads"][:2]}))
        for limit, kept in ((size, 3), (size - 1, 2), (two, 2), (two - 1, 1), (10, 0)):
            self.shows(chat(A), chat(B), chat(C))
            sent = []
            with self.subTest(limit=limit), self.planned(), \
                    mock.patch.object(run, "PASS_BYTES", limit), \
                    mock.patch.object(self.server, "reader_pass", sent.append):
                delivery, _ = self.make()
                self.assertEqual(sent, [delivery])
                self.assertEqual(delivery, {**whole, "reads": whole["reads"][:kept]})

    def test_the_limit_is_that_of_the_request(self):
        self.assertEqual(run.PASS_BYTES, client_api.PASS_BYTES)
        self.assertLess(len(json.dumps(self.make()[0])), run.PASS_BYTES)


if __name__ == "__main__":
    unittest.main()
