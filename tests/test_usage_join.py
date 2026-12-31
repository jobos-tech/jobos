"""The two halves of counting what the models of a job's agent take, joined: the lines that the
Hermes plugin leaves (`jobos.hermes_plugin.usage`) are the lines that the server takes in
(`jobos.server.usage`).

The tests of each half hold it to the form of a line with a stand-in for the other half. There is
none here. The plugin's own hooks write into the state directory of a home of its own, by the
settings that `jobos hermes install` gives an agent, and the server's own look, its thread and the
command `jobos server usage` take in what lies there.

What a hook is given is what `tests.test_usage_plugin` has from Hermes Agent 1.1.2. No model is
asked, and nothing here says what another Hermes gives a plugin.
"""

import contextlib
import json
import os
import sqlite3
import threading
import time
import unittest
from unittest import mock

from jobos import files, hermes
from jobos.hermes_plugin import usage as plugin
from jobos.server import run, usage
from tests.test_usage_plugin import (CHAT, GIVEN, OTHER, USAGE, Hermes, Like, Run, answered, back,
                                     beside, failed, forgotten, sent)
from tests.test_usage_server import COUNTS, DAY, KEYS, Running, row
from tests.test_usage_server_command import Command


def sums(lines):
    """What is to be answered for these lines, reckoned from the lines alone. New input is what
    was new and what was written to the cache, and only an answered request can lack a count."""
    whole = [line for line in lines if line["ended"] == "answered"]
    return {
        "requests": len(lines), "failed": len(lines) - len(whole),
        "new": sum((line["new"] or 0) + (line["written"] or 0) for line in lines),
        "cached": sum(line["cached"] or 0 for line in lines),
        "output": sum(line["output"] or 0 for line in lines),
        "missing": {"new": sum(None in (line["new"], line["written"]) for line in whole),
                    "cached": sum(line["cached"] is None for line in whole),
                    "output": sum(line["output"] is None for line in whole)}}


class Halves:
    """What the tests have beside a home: agents whose plugin writes there, and a look at what
    lies there. A hook waits for as long as the plugin's thread takes, so no test is ahead of
    it."""

    def setUp(self):
        super().setUp()
        self.state, self.directory = self.dirs.state, self.dirs.state / "usage"
        forgotten()
        self.addCleanup(forgotten)
        patch = mock.patch.object(plugin, "WAIT", 30)
        patch.start()
        self.addCleanup(patch.stop)

    def agent(self, job="acme"):
        """An agent of this job with the plugin, by the settings that `jobos hermes install`
        writes. Its hooks are called as Hermes calls them."""
        return Hermes(self, job=hermes.as_text(job), **hermes.own_files(self.dirs))

    def lines(self):
        """The lines that wait, as they lie there."""
        return [json.loads(files.patiently(path.read_bytes))
                for path in sorted(self.directory.glob("*.json")) if path.is_file()]

    def sizes(self):
        """The files whose size is a number, each with that number."""
        return {path.name: path.stat().st_size for path in self.directory.iterdir()
                if not path.suffix}


class WithoutAServer(Halves, Command):
    """The jobs are `acme` and `globex`, and no server runs. The plugin and the server's half go by
    one clock, `self.now`, as they do on one computer."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(plugin, "time", Like(time, time=lambda: self.now))
        patch.start()
        self.addCleanup(patch.stop)

    def rows(self):
        """The rows of the table as another program finds them in the file."""
        with contextlib.closing(sqlite3.connect(run.store_path(self.dirs))) as raw:
            return raw.execute(f"SELECT {', '.join(KEYS)} FROM usage ORDER BY id").fetchall()

    def assertTakenIn(self, lines):
        """One look makes a row of each of these lines, which are all that wait, as the plugin
        wrote it. It sets none aside, leaves none and has nothing to say in the log."""
        self.assertEqual(self.sizes(), {"waiting": len(lines)}, "a byte for each line")
        with self.records() as store, self.assertNoLogs("jobos.server", "WARNING"):
            self.assertEqual(store.usage.take(self.state), 0)
        self.assertEqual(self.rows(), sorted(map(row, lines)))
        self.assertEqual((os.listdir(self.directory), self.sizes()),
                         (["waiting"], {"waiting": 0}))

    def test_every_line_that_a_hook_leaves_is_taken_in_as_it_is(self):
        """A request of each kind, for each purpose and with each ending. A line also keeps its
        form where a hook is given other values than those of Hermes Agent 1.1.2."""
        agent = self.agent()
        for agent.run in (Run(), Run(job_name="Meeting of 11:30 to 12:00"),
                          Run(job_name="jobos-reply-57"), Run(job_name="weekly-report"), None):
            for hook in plugin.REQUESTS:
                agent.call(hook, **GIVEN[hook]())
        for status in (*plugin.STATUS, 500, None):
            agent.call("api_request_error", **failed(status, "APIStatusError"))
        agent.call("post_auxiliary_call", **beside("vision", "APITimeoutError"))
        for task in ("vision", "title_generation", "compression", "prompt_suggestion"):
            agent.call("post_auxiliary_call", **beside(task))
            agent.call("post_auxiliary_call", **beside(task, "BadRequestError"))
        agent.call("subagent_start", **sent(CHAT, "helper-1"))
        agent.call("post_api_request", **answered(session_id="helper-1"))
        agent.call("subagent_stop", **back(CHAT, "helper-1"))
        plugin.asked_for("asked-1", plugin.SORTING)
        agent.call("post_api_request", **answered(session_id="asked-1"))
        for keyword in ("session_id", "aux_task", "provider", "model", "usage"):
            for other in OTHER:
                agent.call("post_auxiliary_call", **(beside() | {keyword: other}))
        wrote = self.lines()
        self.assertEqual({line["ended"] for line in wrote}, set(usage.ENDED),
                         "the plugin writes each word that the server knows, and no other")
        self.assertEqual({line["what"] for line in wrote}, set(usage.WHAT) - {"autopilot"},
                         "the server alone knows which chats have the tasks that were handed over")
        self.assertTakenIn(wrote)

    def test_a_line_with_the_longest_texts_and_the_largest_counts_is_taken_in(self):
        """The job's name is one that Hermes would keep as a number, so `jobos hermes install`
        writes it in quotes. The line has it without them."""
        job, text = "0" * 63, "~" * 100
        with self.records() as store:
            store.add_job(job)
        self.assertEqual(hermes.as_text(job), f'"{job}"')
        self.agent(job).call("post_auxiliary_call", **beside(
            "t" * 60, session_id="c" * 100, provider=text, model=text,
            usage=dict.fromkeys(sum(plugin.NAMES.values(), ()), plugin.MOST)))
        [line] = self.lines()
        self.assertEqual([line[key] for key in ("job", "task", "chat", "provider", "model")],
                         [job, "t" * 60, "c" * 100, text, text])
        self.assertEqual([line[key] for key in COUNTS], [usage.MOST] * 4)
        self.assertTakenIn([line])

    def test_the_command_answers_with_the_sums_of_the_lines(self):
        """The first chat has the numbers of one with Hermes Agent 1.1.2, which kept of it in a row
        of its own 3 requests with 9 tokens of new input, 4,443 read from the cache, 2,455 written
        there and 77 of output."""
        acme, globex = self.agent(), self.agent("globex")
        for new, cached, written, output in ((3, 0, 2130, 24), (3, 2130, 183, 30),
                                             (3, 2313, 142, 23)):
            acme.call("post_api_request", **answered(usage=USAGE | {
                "input_tokens": new, "cache_read_tokens": cached, "cache_write_tokens": written,
                "output_tokens": output}))
        wrote = self.lines()
        self.assertEqual([len(wrote), *(sum(line[key] for line in wrote) for key in COUNTS)],
                         [3, 9, 4443, 2455, 77])
        self.assertEqual([" ".join(line.split()) for line in self.printed("acme").split("\n")
                          if line.startswith(("Your chats ", "All "))],
                         ["Your chats 3 2,464 4,443 77", "All 3 2,464 4,443 77"])
        # The daily pass, a helper of the chat, side requests, failures and requests without all
        # of their counts, while the agent of another job asks as well.
        acme.call("subagent_start", **sent(CHAT, "helper-1"))
        for hook, given in ((hook, given) for hook in GIVEN for given in (
                {}, {"session_id": "helper-1"}, {"model": "example-small-1"})):
            acme.call(hook, **GIVEN[hook](**given))
            globex.call(hook, **GIVEN[hook](**given))
        acme.call("post_auxiliary_call", **beside("prompt_suggestion", "BadRequestError"))
        acme.call("post_api_request", **answered(usage={"output_tokens": 5}))
        acme.call("post_api_request", **answered(usage=None))
        acme.run = Run()
        acme.call("post_api_request", **answered())
        waits = self.lines()
        wrote += [line for line in waits if line["job"] == "acme"]
        self.assertEqual((len(waits), len(wrote)), (22, 16))
        for job, lines in (("acme", wrote),
                           ("globex", [line for line in waits if line["job"] == "globex"])):
            answer = json.loads(self.printed(job, "--json"))
            with self.subTest(job=job):
                self.assertEqual(answer["waiting"], 0)
                self.assertEqual({key: answer["all"][key] for key in sums([])}, sums(lines))
                self.assertEqual(answer["all"]["incomplete"], 2 if job == "acme" else 0)
                for entry in answer["what"]:
                    of_word = [line for line in lines if line["what"] == entry["what"]]
                    self.assertEqual({key: entry[key] for key in sums([])}, sums(of_word))
                    by_task = {task: sums([line for line in of_word if line["task"] == task])
                               for task in {"", *(line["task"] for line in of_word)}}
                    itself = by_task.pop("")
                    self.assertEqual(entry["tasks"], {
                        task: {key: found[key] for key in ("requests", "failed")}
                        for task, found in by_task.items()})
                    self.assertEqual((entry["failure"] or {"number": 0})["number"],
                                     itself["failed"])
                self.assertEqual(
                    {model["model"]: {key: model[key] for key in sums([])}
                     for model in answer["all"]["models"]},
                    {name: sums([line for line in lines if line["model"] == name])
                     for name in {line["model"] for line in lines}})

    def test_lines_that_land_while_the_server_looks_are_each_one_row(self):
        agent = self.agent()

        def asks(number):
            for request in range(50):
                agent.call("post_api_request", **answered(session_id=f"chat-{number}-{request}"))

        chats = [threading.Thread(target=asks, args=(number,)) for number in range(4)]
        with self.records() as store:
            for chat in chats:
                chat.start()
            while any(chat.is_alive() for chat in chats):
                store.usage.take(self.state)
            for chat in chats:
                chat.join()
        with self.records() as store:       # as the next start of the server finds what is left
            self.assertEqual(store.usage.take(self.state), 0)
        self.assertEqual(sorted(found[KEYS.index("chat")] for found in self.rows()),
                         sorted(f"chat-{number}-{request}" for number in range(4)
                                for request in range(50)))
        self.assertEqual((os.listdir(self.directory), self.sizes()),
                         (["waiting"], {"waiting": 0}), "no line was set aside")

    def test_an_entry_that_the_server_leaves_alone_counts_in_the_plugins_bound(self):
        agent = self.agent()
        agent.call("post_api_request", **answered())
        (self.directory / f"{'0' * 32}.json").mkdir()
        with self.records() as store:
            with self.assertLogs("jobos.server", "WARNING"):
                self.assertEqual(store.usage.take(self.state), 0, "nothing waits for a later look")
            self.assertEqual(self.sizes(), {"waiting": 1}, "the entry that is left, and no line")
            with mock.patch.object(plugin, "BOUND", 3):
                for _ in range(4):
                    agent.call("post_api_request", **answered())
            self.assertEqual((len(self.lines()), self.sizes()), (2, {"waiting": 3, "dropped": 2}))
            answer = store.usage.asked("acme", [0, int(self.now) + 1], self.state)
        self.assertEqual((answer["waiting"], answer["dropped"]["number"]), (2, 2))

    def test_a_line_of_a_job_that_is_not_there_is_set_aside_and_is_in_no_number(self):
        """The agent's setting names a job that the server does not have. The file goes a day after
        it was set aside."""
        self.agent("acme-old").call("post_api_request", **answered())
        [line] = self.lines()
        self.assertEqual(line["job"], "acme-old")
        with self.records() as store:
            with self.assertLogs("jobos.server", "WARNING") as logged:
                self.assertEqual(store.usage.take(self.state), 0)
            [said] = [record.getMessage() for record in logged.records]
            self.assertTrue(said.startswith(f"{line['id']}.json "), said)
            self.assertTrue(said.endswith(f"set aside as {line['id']}.odd: its job is not there"),
                            said)
            self.assertNotIn("acme-old", said)
            self.assertEqual((self.rows(), self.sizes()), ([], {"waiting": 0}))
            for job in ("acme", "globex"):
                answer = store.usage.asked(job, [0, int(self.now) + 1], self.state)
                self.assertEqual((answer["all"]["requests"], answer["waiting"]), (0, 0))
                self.assertEqual([answer[name]["number"] for name in ("dropped", "unattributed")],
                                 [0, 0])
            for later, lies in ((DAY, True), (1, False)):
                self.now += later
                store.usage.forget(self.state)
                self.assertEqual(f"{line['id']}.odd" in os.listdir(self.directory), lies)

    def test_requests_of_an_agent_without_a_job_are_the_number_that_the_command_says(self):
        self.agent().call("post_api_request", **answered())
        nobodys = self.agent("")
        with self.assertLogs(plugin.log, "WARNING"):
            for hook, given in GIVEN.items():
                nobodys.call(hook, **given())
        self.assertEqual((len(self.lines()), self.sizes()), (1, {"waiting": 1, "unattributed": 3}))
        told = [line for line in self.sentences("acme") if "could not be told to a job" in line]
        self.assertEqual([line.split(".")[0] for line in told], [
            "3 requests of this computer's Hermes could not be told to a job, and are in no job's "
            "sums"])


class BesideAServer(Halves, Running):
    """A server that `run.serve` started takes the lines in, by the clock of this computer."""

    def answer(self):
        """What the server that runs answers of the last day and the next. It looks first."""
        now = int(time.time())
        status, answer = self.ask(f"/v1/owner/jobs/acme/usage?edges={now - DAY},{now + DAY}")
        self.assertEqual(status, 200, answer)
        return answer

    def test_lines_end_at_the_bound_beside_a_stopped_server_and_its_next_start_takes_them_in(self):
        """The bound is a lower one here than the plugin's own, and more than one look takes in."""
        agent = self.agent()
        stop, server = self.serve()
        agent.call("post_api_request", **answered())
        self.assertEqual(self.answer()["all"]["requests"], 1)
        stop.set()
        server.join(60)
        self.assertFalse(server.is_alive(), "the server did not end")
        bound = usage.LOOK + 10
        with mock.patch.object(plugin, "BOUND", bound):
            for _ in range(bound + 5):
                agent.call("post_api_request", **answered())
        self.assertEqual((len(self.lines()), self.sizes()),
                         (bound, {"waiting": bound, "dropped": 5}))
        self.serve()
        deadline = time.monotonic() + 60
        while self.sizes()["waiting"]:
            self.assertLess(time.monotonic(), deadline, "the server did not take the lines in")
            time.sleep(0.02)
        self.assertEqual((self.rows(), self.lines()), (1 + bound, []))
        # There is room again, so the next request of the chat has a line, and what was not
        # written stays told.
        agent.call("post_api_request", **answered())
        answer = self.answer()
        self.assertEqual((answer["all"]["requests"], answer["waiting"]), (bound + 2, 0))
        self.assertEqual(answer["dropped"]["number"], 5)


if __name__ == "__main__":
    unittest.main()
