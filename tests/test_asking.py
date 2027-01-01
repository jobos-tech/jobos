"""The questions that a person asks their own agent on the server's page (`jobos.server.asking`),
with a stand-in for `hermes`. What the listener makes of them is in `tests/test_asking_requests.py`.
"""

import contextlib
import io
import os
import stat
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import accounts, connect, files, hermes
from jobos.hermes_plugin import evening
from jobos.server import asking
from jobos.server.refused import Refused
from tests.asking_case import Case, gone

POSIX = os.name == "posix"

SEEN = {
    "no_sign_in": (
        "Hermes is not connected to any AI provider yet. Run `hermes model` to pick one, type "
        "`/login` in chat, or add a key with `hermes auth add <provider>`.",
        "Profile 'work' has no model provider set. Provider selection is per profile: run "
        "`hermes -p work model` or set model.provider in its config.yaml.",
        "It looks like Hermes isn't configured yet -- no API keys or providers found.\n\n"
        "  Run:  hermes setup",
        "No usable credentials found for provider 'openai-api'.",
        "OpenAI API rejected your API key, so the model can't be reached. Update it in Settings "
        "\u2192 Providers, or run `hermes setup` in a terminal.\n\nProvider said: HTTP 401: "
        "Incorrect API key provided: sk-stand.",
        "ChatGPT rejected your sign-in, so the model can't be reached. Sign in again: "
        "`hermes auth add openai-codex --type oauth`.",
        "No Codex credentials stored. Run `hermes auth add openai-codex --type oauth` to "
        "authenticate. Run `hermes model` to re-authenticate.",
        "No Codex credentials available. Run `hermes auth` to sign in with your ChatGPT account.",
        "No Anthropic credentials found. Run 'hermes auth add anthropic' to sign in, or set "
        "ANTHROPIC_TOKEN / ANTHROPIC_API_KEY.",
        "No xAI OAuth credentials stored. Select xAI Grok OAuth (SuperGrok / Premium+) in `hermes "
        "model`."),
    "no_credit": (
        "Billing or credits exhausted: HTTP 429: You exceeded your current quota, please check "
        "your plan and billing details.\n\nAdd credits or update billing with that provider, then "
        "retry.",
        "Billing or credits exhausted: HTTP 402: This request requires more credits, or fewer "
        "max_tokens. To increase, add credits.",
        "OpenAI API rate-limited every one of 3 attempts \u2014 its usage limit resets in ~2h. "
        "Send /retry after that, or switch models with /model.\n\nProvider said: HTTP 429: The "
        "usage limit has been reached\n\nLimit resets at 12:32 (in 2h 00m)."),
    "busy": (
        "OpenAI API rate-limited every one of 3 attempts \u2014 it looks temporarily unavailable. "
        "Wait a minute and send /retry, or switch models with /model.\n\nProvider said: HTTP 429: "
        "Rate limit reached for requests per min. Please try again in 20s.\n\nLimit resets at "
        "10:33 (in 1m).",
        "OpenAI API returned a server error on all 3 attempts \u2014 it looks temporarily "
        "unavailable."),
    "no_model": (
        "Model 'gpt-9' isn't available on OpenAI API. Pick a different model with /model (or "
        "`hermes model` in a terminal).\n\nProvider said: HTTP 404: The model does not exist.",
        "'gpt-9' isn't available on ChatGPT. Run /model to pick a valid model.",
        "RuntimeError: HTTP 404: The model `gpt-9` does not exist or you do not have access to "
        "it.",
        "HTTP 404: model: gpt-9",
        "Unknown provider 'at-home'. Check 'hermes model' for available providers, or run 'hermes "
        "doctor' to diagnose config issues."),
    "nothing": ("something that JobOS knows nothing of", "HTTP 500: The server had an error.",
                "I looked at the page, which answers with HTTP 404: it is gone.",
                "The form has no field for the credentials that are stored there."),
}
"""What Hermes Agent 1.1.2 prints where it ends without an answer, by the word that JobOS has for
it. Each was seen with a stock one, but for the sign-in to ChatGPT, the server error and the model,
which are the words of its source. The last two of the model are as it keeps them of a run that it
began by itself, where the words are the provider's. The last one is of no provider."""


class Answers(Case):
    """The way of a question to the agent and back."""

    def test_the_answer_of_the_agent_stands_under_the_question(self):
        self.clock.now = 1000.5
        asked = self.ask("tell The pilot begins on Monday.")
        self.assertEqual({key: asked[key] for key in ("number", "question", "at", "answer")},
                         {"number": 1, "question": "tell The pilot begins on Monday.",
                          "at": 1000.5, "answer": ""})
        self.assertIn(asked["state"], ("looking", "answered"))
        self.clock.now = 1012.5
        self.assertEqual(self.over(), {
            "number": 1, "question": "tell The pilot begins on Monday.", "at": 1000.5,
            "state": "answered", "answer": "The pilot begins on Monday.", "read": [],
            "says": "", "does": ""})

    def test_the_question_is_given_on_the_standard_input_and_stands_in_no_command_line(self):
        self.answered('tell "$(id)" `id` \u00e9\n--toolsets terminal')
        [call] = self.calls()
        self.assertEqual(call["said"],
                         asking.BEFORE + 'tell "$(id)" `id` \u00e9\n--toolsets terminal')
        self.assertEqual(call["words"], [
            "-p", "default", "chat", "-Q", "--query-file", "-", "--source", "tool", "--toolsets",
            ",".join(evening.TOOLSETS)])

    def test_it_has_the_tools_of_jobos_and_no_others(self):
        """The same as a run that nobody watches (`evening.TOOLSETS`)."""
        self.assertEqual(evening.TOOLSETS[0], "jobos")
        self.answered("tell a")
        words = self.calls()[0]["words"]
        self.assertEqual(words[words.index("--toolsets") + 1].split(","), list(evening.TOOLSETS))

    def test_the_agent_works_in_an_empty_directory_of_this_account_alone(self):
        """Hermes reads an AGENTS.md of the directory in which it is started into the chat."""
        self.answered("tell a")
        [call] = self.calls()
        self.assertTrue(os.path.samefile(call["cwd"], self.dirs.state / "ask"))
        self.assertEqual(call["holds"], [])
        if POSIX:
            self.assertEqual(stat.S_IMODE(os.stat(call["cwd"]).st_mode), 0o700)

    def test_it_is_the_agent_that_has_the_job_and_the_one_that_got_it_last(self):
        other = self.place / "hermes" / "profiles" / "work"
        other.mkdir(parents=True)
        (other / "config.yaml").write_text("")
        files.write_json(self.dirs.config / "agents.json", [
            {"home": str(self.home), "profile": None, "job": "acme"},
            {"home": str(other), "profile": "work", "job": "acme"},
            {"home": str(self.home), "profile": None, "job": "globex"}])
        self.answered("tell a")
        [call] = self.calls()
        self.assertEqual((call["words"][:2], call["home"]), (["-p", "work"], str(self.home)))

    def test_nothing_that_is_typed_is_a_command_of_hermes(self):
        """Hermes runs a text that begins with `/` as one of its commands and asks no model. Where
        the person's settings have a quick command of that name, it runs in a shell."""
        self.assertRegex(asking.BEFORE, r"^[A-Z][A-Za-z' ]+: $")
        for typed in ("/ping", "  /ping now", "\n/ping", "!ping", "/", "/ping\n/ping"):
            with self.subTest(typed=typed):
                self.ask(typed)
                self.assertEqual(self.over()["question"], typed.strip(), "the page shows no more")
                self.assertEqual(self.calls()[-1]["said"], asking.BEFORE + typed.strip())
        self.assertFalse((self.place / "ran").exists())

    def test_a_second_question_goes_on_in_the_same_chat(self):
        """Hermes keeps the toolsets of a chat, and takes the same ones again."""
        self.answered("tell a")
        self.assertEqual(self.answered("recall it"), "tell a | recall it")
        first, second = self.calls()
        self.assertEqual(second["words"], [*first["words"], "--resume", self.chat()])
        self.assertEqual([one["number"] for one in self.asking.told("acme")["questions"]], [1, 2])

    def test_a_chat_that_the_person_has_deleted_is_begun_anew(self):
        """The page itself tells them how."""
        self.answered("tell a")
        (self.place / "chats" / f"{self.chat()}.json").unlink()
        self.assertEqual(self.answered("recall it"), "recall it")
        self.assertEqual(self.answered("recall both"), "recall it | recall both")
        self.assertEqual(len(self.calls()), 4)

    def test_two_jobs_have_two_chats_and_see_nothing_of_each_other(self):
        other = self.place / "other"
        other.mkdir()
        (other / "config.yaml").write_text("")
        self.answered("tell a")
        files.write_json(self.dirs.config / "agents.json", [
            {"home": str(self.home), "profile": None, "job": "acme"},
            {"home": str(other), "profile": None, "job": "globex"}])
        self.on("globex")
        self.assertEqual(self.answered("recall it", "globex"), "recall it")
        self.assertEqual([one["question"] for one in self.asking.told("acme")["questions"]],
                         ["tell a"])
        self.assertEqual(self.last("globex")["number"], 1)

    def test_the_answer_is_text_without_what_is_written_for_a_terminal(self):
        self.assertEqual(self.answered("bytes"), "a \ufffd b red end\nnext")

    def test_an_answer_without_end_is_cut_and_says_so(self):
        found = self.answered("much")
        self.assertLessEqual(len(found.encode()), asking.ANSWER_BYTES + 100)
        self.assertGreater(len(found.encode()), asking.ANSWER_BYTES - 10)
        self.assertTrue(found.endswith("(The answer is longer. This is its beginning.)"))

    def test_no_more_of_an_answer_is_held_than_is_shown(self):
        ours, its = os.pipe()
        output = asking._Output(os.fdopen(ours, "rb", buffering=0))
        with os.fdopen(its, "wb") as writes:
            for _ in range(40):
                writes.write(b"x" * 65536)
        self.assertEqual(len(output.taken()), asking.ANSWER_BYTES + 1)

    def test_another_agent_that_is_given_the_job_gets_a_chat_of_its_own(self):
        """Its answers stand below those of the one before."""
        self.answered("tell a")
        other = self.place / "other"
        other.mkdir()
        (other / "config.yaml").write_text("")
        self.has("acme", home=other)
        self.assertEqual(self.answered("recall it"), "recall it")
        self.assertEqual([one["answer"] for one in self.asking.told("acme")["questions"]],
                         ["a", "recall it"])

    def test_a_program_that_the_agent_leaves_running_holds_up_no_answer(self):
        began = time.monotonic()
        self.assertEqual(self.answered("leaves The gateway."), "The gateway.")
        self.assertLess(time.monotonic() - began, 20)
        self.assertTrue(any(not gone(pid) for pid in self.pids()), "and it is not ended")

    def test_where_the_chat_can_be_deleted_is_told_once_hermes_has_named_it(self):
        self.assertEqual(self.asking.told("acme")["forget"], "")
        self.answered("tell a")
        self.assertEqual(self.asking.told("acme")["forget"],
                         f"hermes -p default sessions delete {self.chat()}")

    def test_what_hermes_says_of_its_chat_is_taken_in_its_own_form_alone(self):
        for said, taken in (("session_id: 20260314_101700_ab12cd\n", "20260314_101700_ab12cd"),
                            ("x\nsession_id: a; rm -rf b\n", ""), ("session_id: \n", ""),
                            ("session_id: --yes\n", ""), ("it said session_id: ab\n", ""),
                            (f"\nsession_id: local-{'0f' * 32}\n", f"local-{'0f' * 32}"),
                            ("session_id: old\nsession_id: new\n", "new")):
            with self.subTest(said=said):
                self.assertEqual(asking._session_in(said), taken)


class Apart(Case):
    """Hermes's gateway, which the command starts where none runs, is not JobOS's to end."""

    OWN = f"0::/user.slice/user-1000.slice/user@{1000}.service/app.slice/"
    SERVICE = f"{OWN}jobos-server.service\n"

    def before(self, group, found="/usr/bin/systemd-run"):
        """What stands before the command for a server in this group of processes."""
        own = self.root / "cgroup"
        own.write_text(group)
        with mock.patch.object(asking.shutil, "which", return_value=found):
            return asking._apart(own)

    def test_from_a_service_of_the_person_it_gets_a_scope_of_its_own(self):
        """systemd ends all that stands in a service with the service."""
        for group in (self.SERVICE, "12:pids:/user.slice\n1:name=systemd:" + self.SERVICE[3:]):
            with self.subTest(group=group):
                command = self.before(group)
                self.assertEqual(command[:3], ["/usr/bin/systemd-run", "--user", "--scope"])
                self.assertEqual(command[-1], "--")

    def test_anywhere_else_nothing_stands_before_it(self):
        for group in (f"{self.OWN}term-1.scope\n",
                      "0::/user.slice/user-1000.slice/session-2.scope\n",
                      "0::/system.slice/jobos.service\n", "0::/\n", ""):
            with self.subTest(group=group):
                self.assertEqual(self.before(group), [])
        self.assertEqual(self.before(self.SERVICE, None), [], "no such program")
        self.assertEqual(asking._apart(self.root / "nowhere"), [], "a system without groups")

    @unittest.skipUnless(POSIX, "needs env")
    def test_the_question_is_asked_there(self):
        with mock.patch.object(asking, "_apart", return_value=["/usr/bin/env", "APART=yes"]):
            self.answered("tell a")
        self.assertEqual(self.calls()[0]["apart"], "yes")


class Bounds(Case):
    def refused(self, code, text, job="acme"):
        with self.assertRaises(Refused) as raised:
            self.asking.begin(job, text)
        self.assertEqual(raised.exception.code, code)
        return raised.exception

    def test_what_is_no_question_is_refused(self):
        for text in (None, 7, ["a"], "", " \n\t ", "\u200b"):
            with self.subTest(text=text):
                self.assertEqual(self.refused("bad_question", text).status, 400)
        self.assertEqual(self.asking.told("acme")["questions"], [])

    def test_a_question_has_so_many_characters_at_the_most(self):
        self.assertEqual(asking.CHARACTERS, 4000)
        self.assertEqual(self.answered("tell " + "\u20ac" * 3995), "\u20ac" * 3995)
        found = self.refused("bad_question", "tell " + "\u20ac" * 3996)
        self.assertNotIn("\u20ac", str(found), "the refusal has no word of the question")

    def test_half_a_character_ends_nothing(self):
        self.assertEqual(self.answered("tell a\ud800b"), "a\ufffdb")

    def test_one_question_of_a_job_is_answered_at_a_time(self):
        self.ask("wait The first.")
        self.waits()
        self.assertEqual(self.refused("asking", "tell b").status, 409)
        (self.place / "go").touch()
        self.assertEqual(self.over()["answer"], "The first.")
        self.assertEqual(self.answered("tell b"), "b")

    def test_two_that_ask_at_the_same_moment_have_one_question(self):
        begin, outcomes = threading.Barrier(8), []

        def ask():
            begin.wait()
            try:
                self.asking.begin("acme", "wait a")
                outcomes.append("asked")
            except Refused as refused:
                outcomes.append(refused.code)
        threads = [threading.Thread(target=ask) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(outcomes), ["asked"] + ["asking"] * 7)
        self.waits()
        self.assertEqual(len(self.calls()), 1)

    def test_another_job_can_ask_meanwhile(self):
        self.ask("wait a")
        self.waits()
        with mock.patch.object(self.asking, "_agent", return_value={
                "home": str(self.home), "profile": None, "job": "globex"}):
            self.on("globex")
            self.assertEqual(self.answered("tell b", "globex"), "b")
        self.assertEqual(self.last()["state"], "looking")

    def test_so_many_questions_of_a_job_are_held_and_the_oldest_go(self):
        with mock.patch.object(asking, "MOST", 3):
            for number in range(5):
                self.answered(f"tell {number}")
        self.assertEqual([(one["number"], one["answer"]) for one in
                          self.asking.told("acme")["questions"]], [(3, "2"), (4, "3"), (5, "4")])

    def test_a_question_goes_a_day_after_it_was_asked(self):
        self.answered("tell a")
        self.clock.now += 3600
        self.answered("tell b")
        self.clock.now += 23 * 3600 - 1
        self.asking.forget()
        self.assertEqual([one["question"] for one in self.asking.told("acme")["questions"]],
                         ["tell a", "tell b"])
        self.clock.now += 1
        self.asking.forget()
        self.assertEqual(len(self.asking._asked["acme"]), 1, "it is not held any more")
        self.assertEqual([one["question"] for one in self.asking.told("acme")["questions"]],
                         ["tell b"])
        self.clock.now += 3600
        self.asking.forget()
        self.assertEqual((self.asking._asked, self.asking._chats), ({}, {}))
        self.assertEqual(self.answered("recall it"), "recall it", "in a new chat")

    def test_nobody_is_shown_a_question_that_is_a_day_old_and_not_gone_yet(self):
        self.answered("tell a")
        self.clock.now += 24 * 3600
        self.assertEqual(self.asking.told("acme")["questions"], [])

    def test_one_that_is_being_answered_does_not_go(self):
        self.ask("wait a")
        self.waits()
        self.clock.now += 25 * 3600
        self.asking.forget()
        self.assertEqual(self.last()["state"], "looking")

    def test_they_are_forgotten_by_themselves(self):
        self.answered("tell a")
        stop = threading.Event()
        thread = asking.start(self.asking, stop, every=0.02)
        self.addCleanup(thread.join)
        self.addCleanup(stop.set)
        self.clock.now += 24 * 3600
        self.until(lambda: not self.asking._asked, "the end of the day")


STOPPED = asking.SAYS["stopped"][0] + ("" if POSIX else asking.GOES_ON)
"""What is said of a question that was stopped while its agent would have taken an interrupt.
Windows has none for a program without a window."""


class Ends(Case):
    """Whatever ends a question ends the program with it, and what that has started, but for a
    gateway."""

    SETTLES = 1.0

    def deaf(self):
        """An agent that no interrupt reaches is at a question, with a program of its own."""
        self.ask("deaf")
        self.waits()
        self.assertGreaterEqual(len(self.pids()), 2)
        return self.that_end()

    def test_stop_interrupts_it(self):
        self.ask("wait a")
        self.waits()
        with mock.patch.object(asking, "SETTLES", 600):
            self.asking.stop("acme", 1)
            self.assertIn(self.last()["state"], ("stopping", "stopped"))
            found = self.over()
        self.assertEqual((found["state"], found["answer"], found["says"]),
                         ("stopped", "", STOPPED))
        self.all_gone(self.pids())

    @unittest.skipUnless(POSIX, "Windows has no interrupt for a program without a window")
    def test_the_chat_goes_on_after_a_question_that_was_interrupted(self):
        self.answered("tell a")
        self.ask("wait b")
        self.waits()
        self.asking.stop("acme", 2)
        self.over()
        self.assertEqual(self.answered("recall it"), "tell a | wait b | recall it")

    def test_one_that_takes_no_interrupt_is_ended_with_all_that_it_started(self):
        """The turn can go on in Hermes's gateway and take from the plan, which the page says."""
        pids = self.deaf()
        self.asking.stop("acme", 1)
        found = self.over()
        self.assertEqual((found["state"], found["says"]),
                         ("stopped", asking.SAYS["stopped"][0] + asking.GOES_ON))
        self.all_gone(pids)

    def test_a_gateway_that_the_command_has_started_goes_on(self):
        """The person's own chats can be at work in it by then."""
        for ends in ("stop", "time"):
            with self.subTest(ends=ends), \
                    mock.patch.object(asking, "LONGEST", 2.0 if ends == "time" else 60.0):
                before = set(self.pids())
                (self.place / "waits").unlink(missing_ok=True)
                self.ask("begins")
                self.waits()
                if ends == "stop":
                    self.asking.stop("acme", self.last()["number"])
                self.assertIn(self.over()["state"], ("stopped", "failed"))
                self.all_gone(self.pids("jobos"))
                [gateway] = set(self.pids("gateway")) - before
                self.assertFalse(gone(gateway))

    def test_an_answer_that_came_as_it_was_stopped_is_an_answer_and_no_more(self):
        run = asking._run

        def stopped_late(command, said, *more):
            ended = run(command, said, *more)
            return ended._replace(how=asking.STOPPED, killed=True) if said else ended

        with mock.patch.object(asking, "_run", stopped_late):
            self.ask("tell a")
            found = self.over()
        self.assertEqual((found["state"], bool(found["answer"]), found["says"]),
                         ("answered", True, ""))

    def test_after_that_the_next_question_begins_a_new_chat(self):
        """The turn that was ended can be at work in Hermes's gateway still, and the chat waits for
        it."""
        self.answered("tell a")
        self.ask("deaf")
        self.waits()
        self.asking.stop("acme", 2)
        self.over()
        self.assertIn(self.chat(), self.asking.told("acme")["forget"], "the way to delete it stays")
        self.assertEqual(self.answered("recall it"), "recall it")

    def test_stop_is_for_the_question_that_the_person_saw(self):
        self.answered("tell a")
        self.ask("wait b")
        self.waits()
        for number in (1, 3, None, "2", True):
            with self.subTest(number=number):
                self.asking.stop("acme", number)
                self.assertEqual(self.last()["state"], "looking")
        self.asking.stop("globex", 2)
        self.assertEqual(self.last()["state"], "looking")
        self.asking.stop("acme", 2)
        self.assertEqual(self.over()["state"], "stopped")

    def test_a_number_that_is_none_stops_nothing(self):
        """In JSON `true` is a value of its own, and to Python it is a 1."""
        self.ask("wait a")
        self.waits()
        self.asking.stop("acme", True)
        self.assertEqual(self.last()["state"], "looking")

    def test_after_the_longest_time_it_is_ended_and_the_page_says_so(self):
        self.assertEqual(asking.LONGEST, self.LONGEST)
        with mock.patch.object(asking, "LONGEST", 1.5):
            pids = self.deaf()
            found = self.over()
            self.assertEqual((found["state"], found["says"]),
                             ("failed", asking.SAYS["no_network"][0] + asking.GOES_ON),
                             "nothing was read")
            self.all_gone(pids)
            (self.place / "waits").unlink()
            self.ask("deaf")
            self.waits()
            self.store.reads.leave("acme", "Hermes", "notes", None, None, None)
            self.store.reads.write()
            self.assertEqual(self.over()["says"], asking.SAYS["late"][0] + asking.GOES_ON)

    def test_the_time_counts_what_is_asked_of_hermes_before_the_question(self):
        (self.place / "slow").touch()
        with mock.patch.object(asking, "LONGEST", 1.0):
            self.ask("tell a")
            found = self.over()
        self.assertIn("five minutes", found["says"])
        self.assertNotIn(asking.GOES_ON, found["says"], "no turn had begun")
        self.all_gone(self.pids())
        self.assertEqual(self.calls(), [])

    def test_the_server_takes_them_with_it(self):
        pids = self.deaf()
        stop = threading.Event()
        thread = asking.start(self.asking, stop)
        self.assertTrue(thread.is_alive())
        stop.set()
        thread.join(30)
        self.assertFalse(thread.is_alive())
        self.assertTrue(all(map(gone, self.pids("jobos"))), "they are gone when the thread is")
        self.all_gone(pids)
        with self.assertRaises(Refused) as raised:
            self.asking.begin("acme", "tell a")
        self.assertEqual((raised.exception.status, raised.exception.code), (503, "ending"))

    def test_a_question_that_begins_as_the_server_ends_is_ended_too(self):
        """The thread of the question had not started its program when the server ended."""
        ends = threading.Event()
        command = accounts.hermes_command

        def late():
            ends.wait(20)
            return command()
        with mock.patch.object(accounts, "hermes_command", side_effect=late), \
                mock.patch.object(asking.subprocess, "Popen") as program:
            self.asking.begin("acme", "deaf")
            ending = threading.Thread(target=self.asking.end)
            ending.start()
            time.sleep(0.2)
            ends.set()
            ending.join(30)
        self.assertFalse(ending.is_alive())
        program.assert_not_called()


class Failures(Case):
    """An agent that ends without an answer."""

    def test_one_that_says_nothing(self):
        self.ask("empty")
        found = self.over()
        self.assertEqual((found["state"], found["answer"]), ("failed", ""))
        self.assertEqual(found["does"], "hermes -p default chat")

    def test_each_reason_has_a_sentence_and_no_word_of_hermes_is_an_answer(self):
        for why, texts in SEEN.items():
            for text in texts:
                with self.subTest(why=why, text=text):
                    self.assertEqual(asking._reason(text), why)
        for why, early in (("no_sign_in", True), ("no_credit", False), ("nothing", False)):
            with self.subTest(why=why, early=early):
                (self.place / "fails.txt").write_text(SEEN[why][0], encoding="utf-8")
                self.ask("fails early" if early else "fails late")
                found = self.over()
                self.assertEqual((found["state"], found["answer"], found["says"]),
                                 ("failed", "", asking.SAYS[why][0]))

    def test_the_command_is_for_the_agent_that_was_asked(self):
        work = self.home / "profiles" / "work"
        work.mkdir(parents=True)
        (work / "config.yaml").write_text("")
        self.has("acme", profile="work", home=work)
        for why, command in (("no_sign_in", "jobos hermes sign-in --profile work"),
                             ("no_model", "hermes -p work model"),
                             ("nothing", "hermes -p work chat"), ("no_credit", ""), ("busy", "")):
            with self.subTest(why=why):
                (self.place / "fails.txt").write_text(SEEN[why][0], encoding="utf-8")
                self.ask("fails late")
                self.assertEqual(self.over()["does"], command)

    def test_whoever_has_another_provider_than_a_plan_is_not_sent_to_the_sign_in_of_one(self):
        """That sign-in would put the plan in the place of their provider. The settings name it, and
        where they name none the plans are offered."""
        said = {True: ("Your agent's model needs a sign-in: there is none, or it was refused. This "
                       "signs your agent in:", "jobos hermes sign-in"),
                False: ("Your agent's model needs a key or a sign-in at its provider: there is "
                        "none, or it was refused. This asks you for a new one:",
                        "hermes -p default model")}
        (self.place / "fails.txt").write_text(SEEN["no_sign_in"][4], encoding="utf-8")
        for settings, plan in (
                ("model:\n  default: gpt-6-sol\n  provider: openai-codex\n", True),
                ("model:\n  provider: ChatGPT\n", True), ("model:\n  provider: xai-oauth\n", True),
                ("model:\n  provider: claude-subscription-directsdk-experimental\n", True),
                ("model:\n  provider: auto\n", True), ("model:\n  provider: ''\n", True),
                ("model:\n  default: gpt-6-sol\n", True), ("model: gpt-6-sol\n", True), ("", True),
                ("other:\n  provider: openrouter\n", True),
                ("model:\n  provider: openrouter\n", False),
                ("model:\n  provider: 'openai-api'   # by use\n", False),
                ("model:\n  provider: anthropic\n", False), ("model:\n  provider: nous\n", False),
                ("model:\n  provider: custom\n  base_url: http://192.0.2.10:8000/v1\n", False)):
            with self.subTest(settings=settings):
                (self.home / "config.yaml").write_text(settings, encoding="utf-8")
                self.ask("fails late")
                found = self.over()
                self.assertEqual((found["says"], found["does"]), said[plan])
        self.assertEqual(self.asking.ask("acme", "bot", "fails late").sentence,
                         " ".join(said[False]))
        # With the same settings, what is no matter of a key has the sentence that it had.
        for why, does in (("nothing", "hermes -p default chat"), ("no_credit", "")):
            with self.subTest(why=why):
                (self.place / "fails.txt").write_text(SEEN[why][0], encoding="utf-8")
                self.ask("fails late")
                found = self.over()
                self.assertEqual((found["says"], found["does"]), (asking.SAYS[why][0], does))

    def test_a_model_that_its_provider_does_not_have_is_named(self):
        """On the page and to whoever waits for the answer, as the bot does. Hermes can have no name
        for it either."""
        nameless = SEEN["no_model"][1].replace("gpt-9", "the current model")
        for said, named in ((SEEN["no_model"][0], " gpt-9"), (SEEN["no_model"][1], " gpt-9"),
                            (nameless, "")):
            with self.subTest(said=said):
                (self.place / "fails.txt").write_text(said, encoding="utf-8")
                self.ask("fails late")
                found = self.over()
                says = (f"Your agent's model{named} is not available from its provider. This "
                        "chooses another one:")
                self.assertEqual((found["says"], found["does"]), (says, "hermes -p default model"))
                self.assertEqual(self.asking.ask("acme", "bot", "fails late"), asking.Answer(
                    "failed", "", f"{says} hermes -p default model"))

    def test_every_sentence_leads_to_its_command_or_ends(self):
        for why, (says, command) in asking.SAYS.items():
            with self.subTest(why=why):
                self.assertRegex(says, r"^[A-Z].*" + (":$" if command else r"\.$"))

    def test_how_long_a_gateway_runs_that_this_command_starts(self):
        """Without a service Hermes runs it in the terminal, and on Windows apart from it. The other
        command has it start by itself everywhere."""
        by_itself = f" With {hermes.by_hand('default', 'gateway install')} it starts by itself"
        for windows, ends in ((False, ", otherwise it ends with its window"), (True, "")):
            with self.subTest(windows=windows):
                self.assertTrue(asking._no_gateway(windows).endswith(
                    f"{by_itself}{ends}. On the computer with the server:"))
        self.assertEqual(asking.SAYS["no_gateway"][0], asking._no_gateway(files.WINDOWS))

    def test_the_commands_are_commands_of_jobos(self):
        from jobos.cli import main
        for words in (["hermes", "install"], ["hermes", "sign-in"]):
            with self.subTest(words=words), self.assertRaises(SystemExit) as ended, \
                    contextlib.redirect_stdout(io.StringIO()):
                main([*words, "--profile", "work", "--help"])
            self.assertEqual(ended.exception.code, 0)

    def test_an_agent_that_reads_nothing_may_not_reach_its_model(self):
        """Hermes waits for hours for a network that is missing, and prints nothing."""
        self.ask("wait a")
        self.waits()
        self.clock.now += asking.SILENT - 1
        self.assertEqual(self.last()["says"], "")
        self.clock.now += 1
        self.assertEqual(self.last()["says"], asking.SAYS["silent"][0])
        with mock.patch.object(self.asking._asked["acme"][-1], "state", asking.STOPPING):
            self.assertEqual(self.last()["says"], "")
        self.store.reads.leave("acme", "Hermes", "notes", None, None, None)
        self.store.reads.write()
        self.assertEqual(self.last()["says"], "")
        self.asking.stop("acme", 1)
        self.assertEqual(self.over()["says"], STOPPED)

    def test_the_next_question_begins_a_new_chat(self):
        """What is wrong can be the chat itself, and then no question in it is ever answered."""
        self.answered("tell a")
        self.ask("empty")
        self.over()
        self.assertEqual(self.answered("recall it"), "recall it")

    def test_a_chat_whose_model_is_gone_is_left(self):
        """Hermes keeps the model of a chat, so that one fails as well after the person has chosen
        another one."""
        (self.place / "fails.txt").write_text(SEEN["no_model"][0], encoding="utf-8")
        self.answered("tell a")
        self.ask("fails late")
        self.over()
        self.assertEqual(self.answered("recall it"), "recall it")
        for text in ("tell b", "fails late"):
            self.asking.ask("acme", "bot", text)
        self.assertEqual(self.asking.ask("acme", "bot", "recall it").answer, "recall it")

    def test_a_chat_is_left_where_another_model_can_have_been_chosen(self):
        """On the page and in the bot. Hermes keeps the model of a chat, so a sign-in to another
        plan helps only the next one. Where nothing was changed the credit can be renewed."""
        def said(text):
            if chat != asking.PAGE:
                return self.asking.ask("acme", chat, text).answer
            self.ask(text)
            return self.over()["answer"]

        for chat, why in ((asking.PAGE, "no_sign_in"), (asking.PAGE, "no_credit"),
                          ("bot", "no_sign_in"), ("bot", "no_credit")):
            with self.subTest(chat=chat, why=why):
                (self.place / "fails.txt").write_text(SEEN[why][0], encoding="utf-8")
                said("empty")       # the chat of the case before this one is over
                said("tell a")
                self.on()
                self.assertIn("tell a", said("recall it"), "it answers, whatever was written")
                said("fails late")
                self.assertEqual(said("recall b"), "recall b", "written before it failed")
                said("fails late")
                self.assertIn("recall b", said("recall c"), "nothing was written")
                said("fails late")
                self.on()
                self.assertEqual(said("recall d"), "recall d", "written after it failed")

    def test_a_chat_that_was_deleted_begins_anew_with_the_settings_of_then(self):
        self.answered("tell a")
        self.on()
        for path in (self.place / "chats").iterdir():
            path.unlink()
        self.answered("tell b")
        (self.place / "fails.txt").write_text(SEEN["no_credit"][0], encoding="utf-8")
        self.ask("fails late")
        self.over()
        self.assertIn("tell b", self.answered("recall it"))

    def test_a_chat_that_failed_for_another_reason_goes_on(self):
        self.answered("tell a")
        for why in ("no_sign_in", "no_credit", "busy"):
            (self.place / "fails.txt").write_text(SEEN[why][0], encoding="utf-8")
            self.ask("fails late")
            self.over()
            self.assertIn("tell a", self.answered("recall it"), why)


class Hindered(Case):
    """Where nothing can be asked, the page says so before anybody types."""

    def hindered(self, job="acme"):
        told = self.asking.told(job)["hindered"]
        with self.assertRaises(Refused) as raised:
            self.asking.begin(job, "tell a")
        self.assertEqual((raised.exception.status, str(raised.exception)), (409, told["says"]))
        self.assertEqual(raised.exception.more, {"does": told["does"]})
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.asking.told(job)["questions"], [])
        return told

    def test_nothing_stands_in_the_way_of_an_agent_that_has_the_job(self):
        self.assertIsNone(self.asking.told("acme")["hindered"])

    def test_no_agent_has_the_job(self):
        files.write_json(self.dirs.config / "agents.json", [])
        told = self.hindered("globex")
        self.assertEqual(told["does"], "jobos hermes install globex")
        self.assertIn("No agent has this job yet. This gives it to your", told["says"])

    def test_the_agent_without_a_name_is_left_at_the_job_that_it_has(self):
        """Whoever copies the line takes the agent from no other job. That one is not named: the
        bot says the same to people who may know of this job alone."""
        told = self.hindered("globex")
        self.assertEqual(told, {
            "says": "No agent has this job yet, and your Hermes agent works for another one. With "
                    "hermes profile create globex you make one for this job, and this gives it the "
                    "job:", "does": "jobos hermes install globex --profile globex"})

    def test_only_an_agent_that_is_no_hermes_has_it(self):
        entries = [connect.Entry(agent, job, "/x", {}) for agent, job in (
            ("claude-code", "globex"), ("codex", "globex"), ("cursor", "acme"))]
        with mock.patch.object(connect, "entries", return_value=entries):
            told = self.hindered("globex")
        self.assertEqual(told["does"], "")
        self.assertIn(connect.AGENTS["claude-code"].name, told["says"])
        self.assertIn(connect.AGENTS["codex"].name, told["says"])
        self.assertNotIn(connect.AGENTS["cursor"].name, told["says"])

    def test_the_agent_is_gone(self):
        self.has("acme", home=self.root / "nowhere")
        told = self.hindered()
        self.assertEqual(told["does"], "jobos hermes install acme")
        self.assertIn("Hermes", told["says"])

    def test_the_command_is_gone(self):
        with mock.patch.object(accounts, "hermes_command", side_effect=lambda: None):
            self.assertEqual(self.hindered()["does"], "jobos hermes install acme")

    def test_an_agent_with_a_name_is_named_in_the_command(self):
        self.has("acme", profile="work", home=self.root / "nowhere")
        self.assertEqual(self.hindered()["does"], "jobos hermes install acme --profile work")


class NotThisAgentAnyMore(Case):
    """An agent that looks into another job by now is not asked: what it answered would be of that
    job, on the page of this one."""

    def fails(self, does="jobos hermes install acme"):
        self.ask("tell a")
        found = self.over()
        self.assertEqual((found["state"], found["does"], found["answer"]), ("failed", does, ""))
        self.assertEqual(self.calls(), [], "it was asked nothing")
        return found["says"]

    def test_it_was_set_to_another_job(self):
        self.on("globex")
        self.assertIn("another job", self.fails())

    def test_it_was_set_to_another_jobos(self):
        self.on(state_file=str(self.root / "elsewhere" / "server.json"))
        self.assertIn("another job", self.fails())

    def test_the_plugin_is_off_or_gone(self):
        entry = {"jobos": {"settings": {"job": "acme",
                                        "state_file": str(self.dirs.state / "server.json")}}}
        for plugins in (None, {}, {"enabled": ["other"], "entries": entry},
                        {"enabled": ["jobos"], "disabled": ["jobos"], "entries": entry},
                        {"enabled": ["jobos"]}, {"enabled": "jobos", "entries": entry}):
            with self.subTest(plugins=plugins):
                self.plugins(plugins)
                self.assertIn("none of JobOS's tools", self.fails())

    def test_a_job_that_hermes_keeps_in_quotes_is_the_same_job(self):
        self.on('"acme"')
        self.assertEqual(self.answered("tell a"), "a")

    def test_it_is_looked_at_again_only_where_the_settings_were_written_since(self):
        for _ in range(2):
            self.answered("tell a")
        self.assertEqual(len(self.calls("config")), 1)
        self.on("globex")
        self.ask("tell a")
        self.assertEqual(self.over()["state"], "failed")
        self.assertEqual((len(self.calls("config")), len(self.calls())), (2, 2))


class Read(Case):
    """What the agent has read so far for the question, from the record of what agents have read."""

    def leave(self, what, first=None, last=None, agent="Hermes", job="acme"):
        self.store.reads.leave(job, agent, what, first, last, None)
        self.store.reads.write()

    def read(self):
        return [(one["what"], one["said"], one["form"], one["first"], one["last"], one["times"])
                for one in self.last()["read"]]

    def test_it_is_told_while_the_agent_looks(self):
        self.leave("statements")
        self.clock.now += 1
        self.ask("wait a")
        self.waits()
        self.assertEqual(self.read(), [])
        self.leave("said", 1000.0, 1900.0)
        for at in (2000.0, 2060.0, 2120.0):
            self.clock.now += 1
            self.leave("picture", at, at)
        self.assertEqual(self.read(), [
            ("said", "what was said in the meeting of {}", "start", 1000.0, 1900.0, 1),
            ("picture", "3 pictures, {}", "span", 2000.0, 2120.0, 3)], "in the order of reading")

    def test_it_is_that_of_the_agent_and_of_the_job(self):
        self.ask("wait a")
        self.waits()
        self.leave("notes", agent="Claude Code")
        self.leave("notes", job="globex")
        self.assertEqual(self.read(), [])

    def test_an_answer_has_none(self):
        self.ask("wait a")
        self.waits()
        self.leave("notes")
        self.assertEqual(len(self.read()), 1)
        (self.place / "go").touch()
        self.assertEqual(self.over()["read"], [])


class Quiet(Case):
    """Neither a question nor an answer stands in a log or in a file of JobOS."""

    def everything(self):
        found = []
        for top in (self.dirs.config, self.dirs.data, self.dirs.state, self.root / "server.db",
                    self.root / "server.db-wal"):
            for path in [top] if top.is_file() else top.rglob("*"):
                if path.is_file():
                    found.append(path.read_bytes())
        return b"\n".join(found)

    def test_nothing_of_it_is_kept(self):
        with self.assertLogs("jobos.server") as logged:
            asking.log.warning("so that there is a line")
            self.answered("tell Rutabaga")
            (self.place / "fails.txt").write_text("Rutabaga")
            self.ask("fails Rutabaga")
            self.over()
        self.assertNotIn("Rutabaga", "\n".join(logged.output))
        self.store.reads.write()
        self.assertNotIn(b"Rutabaga", self.everything())

    def test_an_error_of_our_own_is_a_line_without_a_word_of_it(self):
        with self.assertLogs("jobos.server") as logged, \
                mock.patch.object(asking, "_run", side_effect=ValueError("Rutabaga")):
            self.ask("tell Rutabaga")
            found = self.over()
        self.assertEqual(found["state"], "failed")
        self.assertTrue(found["says"])
        self.assertNotIn("Rutabaga", "\n".join(logged.output))
        self.assertIn("ValueError", "\n".join(logged.output))
        self.assertEqual(self.answered("tell a"), "a", "the next one is asked")


class Place(unittest.TestCase):
    def test_the_uninstaller_knows_the_directory(self):
        from jobos import own_files
        from jobos.hermes_plugin import section
        [row] = [row for row in own_files.TABLE["state"] if row.fits(section.PLACE)]
        self.assertTrue(row.directory)
        self.assertEqual(row.what, own_files.Class.WORKING)

    def test_the_plugin_finds_the_directory_beside_the_file_that_it_is_given(self):
        from jobos import paths
        from jobos.hermes_plugin import section
        dirs = paths._under(Path("root"))
        self.assertEqual(asking.place(dirs), section.asked_in(
            {"state_file": str(dirs.state / "server.json")}))


if __name__ == "__main__":
    unittest.main()
