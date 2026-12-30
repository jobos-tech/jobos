"""`jobos server drafts`: what a person is shown of how good the replies of a job's agent were
(`jobos.server.drafts_cli`).

The command opens the records of a home of its own, beside no server. What it is asked of is the
invented fortnight of `tests.numbers_case`, on the last evening of that.
"""

import contextlib
import io
import json
import os
import re
import tempfile
import unittest
from datetime import date
from unittest import mock

from jobos import cli, files, paths
from jobos.server import drafts_cli, drafts_numbers, forgetting, looks, matching, run
from tests.documents import read
from tests.numbers_case import DAY, FIRST, HOUR, LAST, MINUTE, NUMBERS, Fortnight

SHOWN = """\
acme, 2026-03-02 to 2026-03-15, 13 days with messages

Messages                        187   meant for you 157
Looks                           114   a reply 79, something missing or to do 16, not needed 9,
                                      no result 3, overtaken 6, at work 1
  asked for by you               23
Replies                         106   sent as written 22, changed 14, sent back 20,
                                      not used 18, overtaken 15, not used so far 17
  written in a chat              26
  changed                             half of them in 18% of their words or less
  sent back                           sent in a later version 2
No reply needed                  19   you answered 8 within an hour and brought back 4
Only a word or two               25   you answered 10 within an hour
In a group, without your name    30   you answered 12 within an hour
A word in none of its sources    27   of 103, and you changed 11 of them
Said to be wrong                 21   you sent 5 of them
Sent before they could be read    7   of 34
From the message to the reply         half within 3:34, nine of ten within 3:46
Taken by the agent's model            14,200 tokens a look
"""
"""What the command prints of the fortnight."""

FEW = "\nFewer than 20 replies are too few to judge by.\n"

TEXTS = {"jobs": ("name",), "clients": ("name",), "conversations": ("id", "title"),
         "messages": ("author", "text", "quote", "files"),
         "tasks": ("author", "text", "quote", "files", "what", "missing", "to_do", "note", "whom"),
         "drafts": ("text", "label", "loose", "back")}
"""Where the records of the fortnight hold a text that somebody wrote, or a name."""


class Command(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(files.patiently, tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": tmp.name})
        patch.start()
        self.addCleanup(patch.stop)
        dirs = paths.prepare(paths.dirs())
        self.lived = Fortnight(run.store_path(dirs), dirs.state)
        self.store = self.lived.store
        self.addCleanup(self.store.close)
        self.now = LAST - 1

    def command(self, *words):
        """Run `jobos server drafts`. Its status, what it printed and what it printed as an
        error."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(drafts_cli, "time", mock.Mock(time=lambda: self.now)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                status = cli.main(["server", "drafts", *words])
            except SystemExit as ended:
                status = ended.code
        return status, out.getvalue(), err.getvalue()

    def shown(self, *words):
        """What the command prints where nothing goes wrong."""
        status, out, err = self.command("acme", *words)
        self.assertEqual((status, err), (0, ""))
        return out

    def morning(self):
        """The first morning of the fortnight, in the chat of somebody."""
        self.lived.clock.now = FIRST + 8 * HOUR
        self.lived.there()
        return self.lived.chat()


class TheFortnight(Command):
    def setUp(self):
        super().setUp()
        with self.assertLogs("jobos.server", "WARNING"):    # of the messages that were not sent
            self.lived.live()

    def test_the_print_has_no_word_of_a_chat_and_no_name(self):
        for table, columns in TEXTS.items():
            for column in columns:
                rows = self.store._all(f"SELECT {column} FROM {table}")
                self.assertTrue(any(text in str(row[0]).lower() for row in rows
                                    for text in self.lived.texts), (table, column))
        for words in ((), ("--json",)):
            out = self.shown(*words).lower()
            self.assertEqual([text for text in self.lived.texts if text in out], [])

    def test_it_shows_the_numbers_and_changes_nothing(self):
        before = "\n".join(self.store._connection.iterdump()), self.lived.lines()
        self.assertEqual(self.shown(), SHOWN)
        self.assertEqual(("\n".join(self.store._connection.iterdump()), self.lived.lines()), before)

    def test_a_program_is_given_the_same_numbers(self):
        self.assertEqual(json.loads(self.shown("--json")),
                         {"from": "2026-03-02", "to": "2026-03-15", **NUMBERS})

    def test_the_days_are_those_up_to_today(self):
        self.assertEqual(self.shown("--days", "14"), SHOWN)
        self.now = FIRST + DAY + 9 * HOUR
        for days, period in ((1, "2026-03-03, "), (2, "2026-03-02 to 2026-03-03, ")):
            self.assertTrue(self.shown("--days", str(days)).startswith(f"acme, {period}"))
        self.assertIn("\n", self.shown("--days", "90"))


class LittleHappened(Command):
    def test_of_nothing_it_says_that_there_is_nothing(self):
        self.assertEqual(self.shown(), (
            "acme, 2026-03-02 to 2026-03-15\n\n"
            "Nobody wrote to you in the chats that JobOS reads, so there is nothing to count.\n"))
        numbers = json.loads(self.shown("--json"))
        self.assertEqual((numbers["messages"]["all"], numbers["seconds"]), (0, None))

    def test_an_agent_that_never_looked(self):
        self.lived.comes(self.morning())
        self.assertEqual(self.shown(), (
            "acme, 2026-03-02 to 2026-03-15, 1 day with messages\n\n"
            "Messages                       1   meant for you 1\n"
            "Looks                          0\n"
            "Replies                        0\n"
            "No reply needed                0\n"
            "Only a word or two             0\n"
            "In a group, without your name  0\n"
            "Said to be wrong               0\n" + FEW))

    def test_an_agent_that_looks_where_the_person_asks_for_it(self):
        chat = self.morning()
        task, *_ = self.lived.comes(chat)
        self.lived.asks(task)
        self.lived.look = self.lived.next()
        text = self.lived.stores(task)
        self.lived.passes(MINUTE)
        self.lived.tells()
        self.lived.passes(MINUTE)
        self.lived.writes(chat, " ".join([*text.split()[:-1], self.lived.words()]))
        self.assertEqual(self.shown(), (
            "acme, 2026-03-02 to 2026-03-15, 1 day with messages\n\n"
            "Messages                        1   meant for you 1\n"
            "Looks                           1   a reply 1\n"
            "  asked for by you              1\n"
            "Replies                         1   changed 1\n"
            "  written in a chat             0\n"
            "  changed                           in 10% of its words\n"
            "No reply needed                 0\n"
            "Only a word or two              0\n"
            "In a group, without your name   0\n"
            "A word in none of its sources   0   of 1\n"
            "Said to be wrong                0\n"
            "Sent before they could be read  0   of 1\n" + FEW))

    def test_a_day_without_a_message_can_have_a_look_or_a_reply(self):
        """What somebody wrote before midnight is looked at after it."""
        for day, looks, replies in ((0, 1, 0), (1, 0, 1)):
            self.now = self.lived.clock.now = FIRST + day * DAY
            self.lived.there()
            task, *_ = self.lived.comes(self.lived.chat())
            if looks:
                self.lived.next()
            else:
                self.lived.stores(task, writer="chat")
            head, _, *lines = self.shown("--days", "1").splitlines()
            self.assertEqual(head, f"acme, 2026-03-0{2 + day}, 0 days with messages")
            self.assertEqual(lines[0].split(), ["Messages", "0"])
            self.assertEqual([line.split()[:2] for line in lines
                              if line.startswith(("Looks", "Replies"))],
                             [["Looks", str(looks)], ["Replies", str(replies)]])

    def test_a_reply_takes_as_long_as_it_takes(self):
        """Hours are said as hours, and a sum that lacks a part as one that is too low."""
        chat = self.morning()
        task, *_ = self.lived.comes(chat, ago=0)
        self.lived.passes(HOUR + 2 * MINUTE)
        self.lived.there()
        self.lived.look = self.lived.next()
        self.lived.stores(task)
        self.lived.passes(3)
        self.lived.tells()
        self.lived.takes(FIRST, new=1500, output=None)
        lines = self.shown().splitlines()
        self.assertIn("From the message to the reply      half within 1:02:03, nine of ten within "
                      "1:02:03", lines)
        self.assertIn("Taken by the agent's model         at least 1,500 tokens a look", lines)

    def test_twenty_replies_are_enough(self):
        chat = self.morning()
        for number in range(1, 21):
            self.assertEqual(self.shown().endswith(FEW), number > 1)
            task, *_ = self.lived.comes(chat, ago=0)
            self.lived.stores(task, writer="chat")
            self.lived.passes(MINUTE)
        self.assertNotIn("too few", self.shown())


class WhatItRefuses(Command):
    def test_days_that_have_no_words_any_more(self):
        for days in ("0", "91", "-1"):
            self.assertEqual(self.command("acme", f"--days={days}"),
                             (1, "", "jobos: --days is a whole number from 1 to 90\n"))

    def test_a_job_that_is_not_there(self):
        status, out, err = self.command("initech")
        self.assertEqual((status, out), (1, ""))
        self.assertIn("initech", err)

    def test_forgetting_has_no_numbers(self):
        self.assertEqual(self.command("acme", "--forget", "all", "--days", "3")[0], 2)
        self.assertEqual(self.command("acme", "--forget", "all", "--json"),
                         (1, "", "jobos: --json is for the numbers, and --forget shows none\n"))


class TheGuide(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.section = read("docs/agents.md").split("### How good are the replies?\n", 1)[1] \
            .split("\n### ", 1)[0]

    def test_its_example_is_what_the_command_prints(self):
        shown = drafts_cli.printed("acme", date(2026, 3, 2), date(2026, 3, 15), {
            "days": 10, "messages": {"all": 1012, "meant": 341},
            "short": {"all": 52, "answered": 6}, "not_named": {"all": 671, "answered": 9},
            "looks": {"all": 148, "asked": 9, "reply": 91, "open": 24, "no_reply": 27,
                      "given_up": 2, "overtaken": 4, "at_work": 0},
            "replies": {"all": 104, "in_a_chat": 8, "as_written": 42, "changed": 25,
                        "sent_back": 12, "not_used": 17, "overtaken": 4, "waiting": 4},
            "changed_by": 0.22, "sent_later": 9,
            "no_reply": {"all": 33, "answered": 1, "brought_back": 1},
            "loose": {"all": 12, "changed": 8, "of": 104}, "wrong": {"all": 1, "sent": 0},
            "unread": {"all": 7, "of": 67}, "seconds": {"half": 190, "most": 340, "of": 88},
            "tokens": {"a_look": 14200, "new": 1, "output": 1, "at_least": False}})
        self.assertIn("```\n" + "\n".join(shown) + "\n```\n", self.section)

    def test_it_says_what_each_line_of_the_example_counts(self):
        example = self.section.split("```\nacme, ", 1)[1].split("```", 1)[0].splitlines()[2:]
        self.assertEqual(re.findall(r"\*\*([^*]+)\*\*", " ".join(self.section.split())),
                         [name for line in example if (name := line[:30].strip())])

    def test_its_numbers_are_those_of_the_code(self):
        self.assertEqual((matching.MATCH, looks.NUMBERS.tries, drafts_numbers.ANSWER),
                         (0.7, 2, HOUR))
        for said in (f"in the last {drafts_cli.DAYS} days",
                     f"takes another number of days, up to {forgetting.KEEP_DAYS}",
                     "at least seven of ten words", "did not finish at its second try either",
                     "the next message of the chat was yours and came within an hour",
                     f"within {drafts_numbers.GLANCE} seconds and one more for each "
                     f"{drafts_numbers.LETTERS} characters",
                     f"With fewer than {drafts_cli.FEW} replies"):
            self.assertIn(said, " ".join(self.section.split()))


if __name__ == "__main__":
    unittest.main()
