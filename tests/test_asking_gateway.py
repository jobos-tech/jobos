"""The questions to a job's agent where Hermes's gateway answers them, without its command."""

import os
import threading
import time
import unittest
from unittest import mock

from jobos import files
from jobos.hermes_plugin import evening, readers
from jobos.server import asking, sorting
from tests import gateway_case
from tests.asking_case import Case
from tests.sorting_case import SortingCase

JPEG = b"\xff\xd8\xff\xe0 a picture"


class Way(Case):
    """An agent whose gateway runs and takes questions, and whose command is there as well."""

    SETTLES = 1.0

    def setUp(self):
        super().setUp()
        self.its = gateway_case.begin(self, self.home)

    def asked(self, method="session.create"):
        return [params for name, params in self.its.asked if name == method]

    def texts(self):
        return [chat["texts"] for chat in self.its.chats.values()]

    def at_it(self):
        self.assertTrue(self.its.waits.wait(30), "the gateway is not at the question")


class AtTheGateway(Way):
    def test_a_question_of_the_page(self):
        self.assertEqual(self.answered("tell @file:notes.txt\nIt was Tuesday."),
                         "\uff20file:notes.txt\nIt was Tuesday.")
        self.assertEqual(self.calls(), [])
        made, = self.asked()
        self.assertEqual((made["source"], made["cwd"], tuple(made["toolsets"])),
                         ("tool", str(asking.place(self.dirs)), evening.TOOLSETS))
        sent, = self.asked("prompt.submit")
        self.assertEqual(sent["text"],
                         "Asked on JobOS's page: tell \uff20file:notes.txt\nIt was Tuesday.")

    def test_the_next_question_goes_on_in_its_chat(self):
        self.answered("tell a")
        self.assertEqual(self.answered("recall"), "tell a | recall")
        self.assertEqual((len(self.its.chats), self.calls()), (1, []))

    def test_each_of_the_two_ways_goes_on_in_the_chats_of_the_other(self):
        self.its.refuses = {"session.create": "runtime_draining"}
        self.answered("tell a")
        name = self.chat()
        self.its.chats[name] = {"made": None, "turns": 1, "texts": ["tell a"]}
        self.its.refuses = {}
        self.assertEqual(self.answered("recall"), "tell a | recall")
        self.its.refuses = {"session.resume": "runtime_draining"}
        self.assertEqual(self.answered("recall"), "tell a | recall")    # of those of the command
        self.assertEqual([name in call["words"] for call in self.calls()], [False, True])

    def test_one_who_may_not_see_the_tasks(self):
        mark = self.dirs.state / readers.PLACE / readers.mark("default", os.getpid())
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.touch()
        self.assertEqual(self.asking.ask("acme", "bot:7", "tell a", reads=True).answer, "a")
        self.assertEqual(self.asked()[0]["cwd"], str(self.dirs.state / "ask-read"))
        self.assertEqual(self.asked("prompt.submit")[0]["text"], "Asked in JobOS's bot: tell a")
        mark.unlink()
        self.assertEqual(self.asking.ask("acme", "bot:7", "tell b", reads=True).state, "failed")
        self.assertEqual(self.texts(), [["tell a"]])

    def test_a_picture_is_no_file_then(self):
        with mock.patch.object(self.asking, "_as_a_file", side_effect=AssertionError("a file")):
            self.assertEqual(self.asking.ask("acme", "bot:7", "tell a", JPEG).answer, "a")
        self.assertEqual(len(self.asked("image.attach_bytes")), 1)

    def test_stop_ends_it_in_the_gateway(self):
        number = self.ask("wait")["number"]
        self.at_it()
        began = time.monotonic()
        self.asking.stop("acme", number)
        over = self.over()
        self.assertLess(time.monotonic() - began, 10)
        self.assertEqual((over["state"], over["says"]), ("stopped", "You stopped this question."))
        self.assertEqual(len(self.asked("session.interrupt")), 1)
        self.assertEqual(self.answered("recall"), "wait | recall")      # in the same chat
        self.assertEqual(self.calls(), [])

    def test_a_turn_that_does_not_end_may_cost_more(self):
        number = self.ask("deaf")["number"]
        self.at_it()
        self.asking.stop("acme", number)
        self.assertEqual(self.over()["says"], "You stopped this question." + asking.GOES_ON)
        self.assertEqual(self.answered("recall"), "recall")     # in a new chat

    def test_a_question_has_its_time(self):
        self.asking.ask("acme", "bot:7", "tell a")      # its settings are known from here on
        came = self.asking.ask("acme", "bot:7", "wait", seconds=2)
        self.assertEqual(came.state, "failed")
        self.assertIn("read nothing in", came.sentence)
        self.assertEqual(len(self.asked("session.interrupt")), 1)

    def test_why_there_is_no_answer(self):
        for said, word in (("custom rejected your API key, so", "no_sign_in"),
                           ("Billing or credits exhausted: HTTP 402", "no_credit"),
                           ("custom rate-limited every one of 3 attempts", "busy"),
                           ("Model 'm-1' isn't available on custom.", "no_model"),
                           ("Hermes is at the active session limit (1/1).", "nothing")):
            with self.subTest(word=word):
                self.ask(f"fails {said}")
                says = asking.SAYS[word][0].replace("agent's model is", "agent's model m-1 is") \
                    if word == "no_model" else asking.SAYS[word][0]
                self.assertEqual(self.over()["says"], says)
        self.assertEqual(self.calls(), [])

    def test_no_question_is_asked_twice(self):
        """Whatever becomes of one that the gateway has."""
        for does in ("dies", "empty", "fails badly"):
            with self.subTest(does=does):
                self.ask(does)
                self.assertEqual(self.over()["says"], asking.SAYS["nothing"][0])
        self.its.refuses = {"prompt.submit": "storage_unavailable"}
        self.ask("tell a")
        self.assertEqual(self.over()["says"], asking.SAYS["nothing"][0])
        self.its.refuses, self.its.silent = {}, {"prompt.submit"}
        with mock.patch("jobos.server.gateway.TAKES", 0.3):
            self.ask("tell a")
            self.assertEqual(self.over()["says"], asking.SAYS["nothing"][0])
        self.assertEqual(self.calls(), [])
        self.its.silent = set()
        self.assertEqual(self.answered("recall"), "recall")     # Hermes blocks a chat that broke

    def test_the_command_takes_over_where_the_gateway_takes_nothing(self):
        for method in ("session.create", "prompt.submit"):
            with self.subTest(method=method):
                self.its.refuses = {method: "runtime_draining"}
                self.asking.leave("acme", asking.PAGE)
                self.assertEqual(self.answered("tell a"), "a")
        self.assertEqual(len(self.calls()), 2)
        self.assertEqual([text for text in self.texts() if text], [])
        self.its.end()
        self.assertEqual(self.answered("tell b"), "b")
        self.assertEqual(len(self.calls()), 3)

    def test_the_end_of_the_server_ends_it(self):
        self.ask("wait")
        self.at_it()
        self.asking.end()
        self.assertEqual(self.last()["says"], asking.SAYS["ended"][0])
        self.assertEqual(len(self.asked("session.interrupt")), 1)


class Ahead(Way):
    """What the settings say is looked up before a question comes."""

    def settings(self):
        return len(self.calls("config"))

    def looked_up(self, job="acme"):
        self.asking.look_up(job)
        if self.asking._ahead is not None:
            self.asking._ahead.join(30)

    def test_the_question_does_not_wait_for_it(self):
        self.looked_up()
        self.assertEqual(self.settings(), 1)
        self.answered("tell a")
        self.looked_up()
        self.assertEqual(self.settings(), 1)
        self.on(more=1)     # the person has changed something
        self.looked_up()
        self.assertEqual(self.settings(), 2)

    def pings(self):
        return [name for name, _ in self.its.asked if name == "ping"]

    def test_the_gateway_is_warmed_each_time(self):
        """It can have been started anew since the last call."""
        for times in (1, 2):
            self.looked_up()
            self.until(lambda times=times: len(self.pings()) == times, "the ping")
        self.assertEqual((self.settings(), self.its.chats), (1, {}))

    def test_a_gateway_that_cannot_be_warmed_changes_nothing(self):
        """One that does not know the ping, one that has just been started, and one that hangs."""
        for what in ({"refuses": {"ping": "unknown method: ping"}},
                     {"verdict": {"state": "starting"}},
                     *({"silent": {step}} for step in ("resolve-profile", "GET", "ping"))):
            with self.subTest(**what), mock.patch.multiple(self.its, **what):
                for change in (1, 2):       # the settings are looked up for the next call as well
                    self.on(what=str(what), change=change)
                    was, began = self.settings(), time.monotonic()
                    self.looked_up()
                    self.assertLess(time.monotonic() - began, 5)
                    self.assertEqual(self.settings(), was + 1)
        self.assertEqual(self.answered("tell a"), "a")
        self.assertEqual(len(self.its.chats), 1)

    def test_one_that_hangs_ends_with_the_server(self):
        def waits():
            return [one for one in threading.enumerate() if one.name == "jobos-question-gateway"]
        self.its.silent = {"ping"}
        self.looked_up()
        self.until(self.pings, "the ping")
        self.assertEqual(len(waits()), 1)
        self.asking.end()
        self.until(lambda: not waits(), "its end", 5)

    def begun(self):
        """Have the settings looked up, which takes until `slow` is gone."""
        (self.place / "slow").touch()
        self.asking.look_up("acme")
        self.until(lambda: self.pids(), "the command")

    def test_a_question_takes_what_is_being_looked_up(self):
        self.begun()
        self.ask("tell a")
        time.sleep(0.5)
        (self.place / "slow").unlink()
        self.assertEqual(self.over()["answer"], "a")
        self.assertEqual(self.settings(), 1)

    def test_a_question_that_waits_for_it_has_its_end(self):
        self.begun()
        number = self.ask("tell a")["number"]
        self.asking.stop("acme", number)
        self.assertEqual(self.over()["says"], "You stopped this question.")
        with mock.patch.object(asking, "LONGEST", 0.5):
            self.ask("tell a")
            self.assertEqual(self.over()["says"], asking.SAYS["no_network"][0])
        self.assertEqual((self.settings(), self.its.chats), (1, {}))

    def test_what_is_known_waits_for_no_other_agent(self):
        self.answered("tell a")
        with self.asking._looking, mock.patch.object(asking, "LONGEST", 5):
            self.assertEqual(self.answered("tell b"), "b")

    def test_a_question_that_ends_before_it_was_asked_leaves_nothing_at_work(self):
        """Also where the command that looks the settings up had to be killed."""
        (self.place / "slow").touch()
        with mock.patch.object(asking, "_interrupted", return_value=False):
            number = self.ask("tell a")["number"]
            self.until(lambda: self.pids(), "the command")
            self.asking.stop("acme", number)
            self.assertEqual(self.over()["says"], "You stopped this question.")
        self.assertEqual(self.its.chats, {})

    def test_what_it_finds_wrong_is_found_again_by_the_question(self):
        self.on("globex")
        self.looked_up()
        self.ask("tell a")
        self.assertEqual(self.over()["says"], asking.SAYS["other_job"][0])
        self.assertEqual((self.settings(), self.its.controls), (2, []))

    def test_where_there_is_nobody_to_ask(self):
        self.looked_up("globex")
        with mock.patch("jobos.accounts.hermes_command", return_value=None):
            self.looked_up()
        self.asking.end()
        self.looked_up()
        self.assertEqual((self.settings(), self.asking._ahead), (0, None))

    def test_a_hermes_that_cannot_be_started_is_no_error_yet(self):
        with mock.patch.object(asking, "_run", side_effect=FileNotFoundError), \
                mock.patch.object(threading, "excepthook") as fails:
            self.looked_up()
        fails.assert_not_called()

    def test_one_at_a_time_and_it_ends_with_the_server(self):
        (self.place / "slow").touch()
        began = time.monotonic()
        self.asking.look_up("acme")
        self.assertLess(time.monotonic() - began, 5)
        self.until(lambda: self.pids(), "the command")
        first = self.asking._ahead
        self.asking.look_up("acme")
        self.assertIs(self.asking._ahead, first)
        self.asking.end()
        self.assertFalse(first.is_alive())
        self.all_gone(self.that_end())


class Sorted(SortingCase):
    def test_a_task_is_sorted_at_the_gateway(self):
        its = gateway_case.begin(self, self.home)
        came = self.sorting._said("acme", "Asked: tell alone", "", threading.Event())
        self.assertEqual((came.answer, came.fault), ("alone", ""))
        (method, made), (_, sent), *_ = its.asked
        self.assertEqual((method, made["source"], made["cwd"], tuple(made["toolsets"])),
                         ("session.create", "tool", str(sorting.place(self.dirs)),
                          sorting.TOOLSETS))
        self.assertEqual(sent["session_id"], came.session)
        again = self.sorting._said("acme", "Asked: recall", came.session, threading.Event())
        self.assertEqual((again.answer, again.session), ("tell alone | recall", came.session))


if __name__ == "__main__":
    unittest.main()
