"""Which job a command means: the one whose short name was typed, or the one that the person gave
that name, and what is said where there is none. The server's own answers name no other job.
"""

import argparse
import contextlib
import http.client
import io
import json
import os
import re
import shlex
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from jobos import autostart, cli, paths
from jobos.server import app, asking, deletion, downloads, run
from jobos.server.archive import Archive
from jobos.server.bot.bots import Bots
from jobos.server.store import Store
from tests.test_cli_options import parsers

OWNER = "owner-token-for-tests"
BAKERY = ("acme-bakery", "Acme Bakery")
IS_BAKERY = 'Your job is acme-bakery ("Acme Bakery").'


def takes_a_job(parser):
    return any(action.dest == "job" and not action.option_strings for action in parser._actions)


class JobsCase(unittest.TestCase):
    """The server of this account, and what a person types on its computer."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / "jobos")})
        patch.start()
        self.addCleanup(patch.stop)

    def has(self, *jobs):
        """The server has these jobs more, each a short name and the name that it was given."""
        store = Store(run.store_path(paths.prepare(paths.dirs())))
        try:
            for slug, name in jobs:
                store.add_job(slug, name)
        finally:
            store.close()

    def jobos(self, *words):
        """What `jobos WORDS` does: its status, what it prints and what it says of an error."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.tmp), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            try:
                status = cli.main(list(words))
            except SystemExit as ended:     # as argparse ends with a line that it does not take
                status = ended.code
        return status, out.getvalue(), err.getvalue()

    def refused(self, *words, status=1):
        """What it says of an error, where it does nothing else."""
        got, out, err = self.jobos(*words)
        self.assertEqual((got, out), (status, ""), err)
        return err.removeprefix("jobos: ").removesuffix("\n")

    def wrong(self, *words):
        """What it says below its usage of a line that it does not take."""
        said = self.refused(*words, status=2)
        self.assertTrue(said.startswith("usage: "), said)
        return said.partition(": error: ")[2]


class ByItsName(JobsCase):
    def shows(self, typed, job):
        """That a command takes what was typed for the job, and goes on with its short name."""
        with self.subTest(typed=typed):
            self.assertEqual(self.jobos("server", "timeline", typed),
                             (0, f"Nothing is recorded for {job} yet.\n", ""))

    def test_the_name_that_the_person_gave_it(self):
        self.has(BAKERY, ("globex", None), ("fussball", "Fußball"))
        for typed in ("acme-bakery", "Acme Bakery", "acme bakery", "ACME BAKERY",
                      "  Acme   Bakery ", "Acme\tBakery"):
            self.shows(typed, "acme-bakery")
        self.shows("Globex", "globex")          # its name is its short name
        self.shows("FUSSBALL", "fussball")      # the capitals of a letter that has two

    def test_a_name_that_is_only_nearly_the_same_is_no_name_of_the_job(self):
        self.has(BAKERY)
        for typed in ("Acme", "Acme-Bakery", "AcmeBakery", "Acme Bakery.", "acme-bakery ", "acm",
                      ""):
            with self.subTest(typed=typed):
                self.assertEqual(self.refused("server", "timeline", typed),
                                 f"there is no job called {typed}. {IS_BAKERY}")

    def test_a_short_name_goes_before_the_name_of_another_job(self):
        self.has(("acme", "globex"), ("globex", "acme"))
        self.shows("acme", "acme")
        self.shows("globex", "globex")
        self.shows("Globex", "acme")

    def test_of_two_jobs_with_one_name_neither_is_taken(self):
        self.has(BAKERY, ("acme-2", "ACME  bakery"), ("globex", "Globex"))
        self.assertEqual(
            self.refused("server", "timeline", "Acme Bakery"),
            'more than one job is called Acme Bakery: acme-2 ("ACME  bakery") and acme-bakery '
            '("Acme Bakery"). Type the short name of the one that you mean.')
        self.shows("acme-2", "acme-2")
        self.shows("acme-bakery", "acme-bakery")

    def test_every_command_of_the_server_asks_first_which_job_is_meant(self):
        """Before it does anything: with a job that there is not, none comes so far that it misses
        the rest of what it is given."""
        self.has(BAKERY)
        tried, within = set(), ()
        for command, parser in parsers(cli.build_parser()):
            if takes_a_job(parser):
                within = (*within, command + " ")       # the words below it are for its job too
            if not command.startswith("jobos server ") or not (command + " ").startswith(within):
                continue
            tried.add(command)
            with self.subTest(command=command), \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                status = parser.get_default("run")(argparse.Namespace(job="acme"))
                self.assertEqual((status, err.getvalue()),
                                 (1, f"jobos: there is no job called acme. {IS_BAKERY}\n"))
        self.assertLessEqual({"jobos server delete", "jobos server env set",
                              "jobos server bot connect", "jobos server autopilot",
                              "jobos server autopilot work", "jobos server changes"}, tried)


class WhereThereIsNone(JobsCase):
    def test_the_jobs_that_there_are_stand_behind_it(self):
        def said():
            return self.refused("server", "timeline", "acme")

        self.has(BAKERY)
        self.assertEqual(said(), f"there is no job called acme. {IS_BAKERY}")
        self.has(("globex", None))
        self.assertEqual(said(), 'there is no job called acme. Your jobs are acme-bakery '
                                 '("Acme Bakery") and globex.')
        self.has(("initech", "Initech"))
        self.assertEqual(said(), 'there is no job called acme. Your jobs are acme-bakery '
                                 '("Acme Bakery"), globex and initech ("Initech").')

    def test_ten_of_them_at_the_most(self):
        ten = [f"job-{number:02}" for number in range(1, 11)]
        self.has(*((slug, None) for slug in ten))
        self.assertEqual(self.refused("server", "timeline", "acme"),
                         f"there is no job called acme. Your jobs are {', '.join(ten[:9])} and "
                         "job-10.")
        self.has(("job-11", None))
        self.assertEqual(self.refused("server", "timeline", "acme"),
                         f"there is no job called acme. Your jobs are {', '.join(ten)} and more: "
                         "`jobos server job list` shows them all.")

    def test_a_server_without_a_job(self):
        self.has()
        self.assertEqual(self.refused("server", "timeline", "acme"),
                         "there is no job called acme. There is none yet: `jobos server job add "
                         "NAME` adds one.")

    def test_a_computer_without_a_server_gets_no_records_by_the_question(self):
        records = run.store_path(paths.dirs())
        self.assertEqual(self.refused("server", "timeline", "acme"),
                         f"this account has no JobOS server on this computer, since {records} does "
                         "not exist; run this on the computer that runs the server, as the account "
                         "that owns it.")
        self.assertFalse(records.exists())


class LeftOut(JobsCase):
    """A command that has no other word but the job, typed without it."""

    SHOW = {f"jobos server {command}" for command in (
        "activity", "bot status", "calendar", "deletions", "download list", "frame", "front",
        "job show", "meetings", "note list", "reader", "statement list", "tasks", "timeline",
        "usage", "work")}
    """They show something and do nothing else. They take the only job that there is."""

    ASK = {f"jobos server {command}" for command in (
        "bot connect", "bot disconnect", "delete", "download add", "drafts", "env dotenv",
        "env run", "invite", "job set", "reads")} | {"jobos hermes install", "jobos mcp"}
    """They delete, send, pair, change a setting, start a program or hand out passwords, or an
    option of theirs does. The person has to say for which job."""

    EVERY = {"jobos server changes", "jobos server text"}
    """Without a job they are about all that there are."""

    def commands(self):
        """The commands whose only word is the job, each with its parser."""
        return {command: parser for command, parser in parsers(cli.build_parser())
                if [action.dest for action in parser._actions if not action.option_strings]
                == ["job"]}

    def test_each_such_command_has_decided(self):
        """A new one stands in none of the three lists until whoever adds it has said in which."""
        found = self.commands()
        self.assertEqual(set(found), self.SHOW | self.ASK | self.EVERY)
        for command, parser in found.items():
            with self.subTest(command=command):
                shown = " ".join(parser.format_help().split())
                self.assertEqual("[job]" in shown, command not in self.ASK)
                self.assertEqual("(default: the only one there is)" in shown, command in self.SHOW)

    def test_what_only_shows_takes_the_only_job(self):
        self.has(BAKERY)
        for command in sorted(self.SHOW):
            words = command.split()[1:]
            with self.subTest(command=command):
                status, out, err = said = self.jobos(*words)
                self.assertEqual(said, self.jobos(*words, "acme-bakery"))
                self.assertNotIn("jobos server job add", out + err)
        self.assertEqual(self.jobos("server", "timeline"),
                         (0, "Nothing is recorded for acme-bakery yet.\n", ""))

    def test_of_several_jobs_it_takes_none_and_names_them(self):
        self.has(BAKERY, ("globex", None))
        for command in sorted(self.SHOW):
            with self.subTest(command=command):
                self.assertEqual(self.wrong(*command.split()[1:]),
                                 f'the job is missing: `{command} JOB`. Your jobs are acme-bakery '
                                 '("Acme Bakery") and globex.')

    def test_where_there_is_no_job_it_says_how_one_is_added(self):
        self.has()
        self.assertEqual(self.refused("server", "meetings"),
                         "there is no job yet: `jobos server job add NAME` adds one.")
        self.has(("acme", None))
        self.assertEqual(json.loads(self.jobos("server", "job", "show", "--json")[1])["slug"],
                         "acme")

    def test_whatever_does_more_goes_on_asking_for_the_job(self):
        self.has(BAKERY)
        for command in sorted(self.ASK):
            with self.subTest(command=command):
                status, out, _ = self.jobos(*command.split()[1:])
                self.assertEqual((status, out), (2, ""))

    def test_what_is_about_every_job_stays_so(self):
        self.has(BAKERY, ("globex", None))
        self.assertEqual(self.jobos("server", "changes"), (0, "Nothing was changed yet.\n", ""))
        self.assertEqual(self.jobos("server", "text")[::2], (0, ""))


class OnlyTheJobIsMissing(JobsCase):
    """argparse takes the first word for the job, and says of a later one that it is missing."""

    def test_the_answer_is_the_whole_line(self):
        self.has(BAKERY)
        for typed, first, line in (
                ("search lamp", "lamp", "search acme-bakery lamp"),
                ("search --said lamp --limit 5", "lamp",
                 "search acme-bakery --said lamp --limit 5"),
                ("transcript 20260314T1015-4998", "20260314T1015-4998",
                 "transcript acme-bakery 20260314T1015-4998"),
                ("task 12 --done", "12", "task acme-bakery 12 --done"),
                ("piece join 3 4", "3", "piece join acme-bakery 3 4"),
                ("autopilot answer 5 yes", "answer", "autopilot acme-bakery answer 5 yes")):
            with self.subTest(typed=typed):
                self.assertEqual(self.wrong("server", *shlex.split(typed)),
                                 f"there is no job called {first}. The job comes first: `jobos "
                                 f"server {line}`.")
        for typed, line in (("server invite", "server invite acme-bakery"),
                            ("server delete --last 1h", "server delete acme-bakery --last 1h"),
                            ("server job set --zone UTC", "server job set acme-bakery --zone UTC"),
                            ("hermes install", "hermes install acme-bakery"),
                            ("mcp", "mcp acme-bakery")):
            with self.subTest(typed=typed):
                self.assertEqual(self.wrong(*typed.split()), f"the job is missing: `jobos {line}`.")

    def test_words_that_belong_together_stand_in_marks_that_the_shell_of_the_person_knows(self):
        """`cmd` knows no single ones. It would look for a word that begins with such a mark."""
        self.has(BAKERY)
        for system, words in (("linux", "'red lamp'"), ("darwin", "'red lamp'"),
                              ("win32", '"red lamp"')):
            with self.subTest(system), mock.patch.object(autostart, "_system", lambda: system):
                self.assertEqual(self.wrong("server", "search", "red lamp"),
                                 "there is no job called red lamp. The job comes first: `jobos "
                                 f"server search acme-bakery {words}`.")

    def test_every_command_takes_the_line_that_it_names(self):
        """Held for each command that asks for a job, with a word for all else that it needs."""
        self.has(BAKERY)
        tried, whole = set(), cli.build_parser()
        for command, parser in parsers(whole):
            needs = [action for action in parser._actions if action.required]
            if not takes_a_job(parser) or "job" not in [action.dest for action in needs] or \
                    command.startswith("jobos server env "):
                continue
            needs += [group._group_actions[0] for group in parser._mutually_exclusive_groups
                      if group.required]
            words = [word for action in needs if action.dest != "job" and action.nargs != "*"
                     for word in (*action.option_strings[:1],
                                  *([] if action.nargs == 0 else [*(action.choices or "7")][:1]))]
            with self.subTest(command=command):
                [line] = re.findall("`(jobos [^`]+)`", self.wrong(*command.split()[1:], *words))
                self.assertEqual(shlex.split(line), [*command.split(), "acme-bakery", *words])
                self.assertEqual(whole.parse_args(shlex.split(line)[1:]).job, "acme-bakery")
            tried.add(command)
        self.assertGreater(len(tried), 30)

    def test_with_several_jobs_it_names_them_and_where_one_goes(self):
        self.has(BAKERY, ("globex", None))
        jobs = 'Your jobs are acme-bakery ("Acme Bakery") and globex.'
        self.assertEqual(self.wrong("server", "search", "lamp"),
                         "there is no job called lamp. The job comes first: `jobos server search "
                         f"JOB lamp`. {jobs}")
        self.assertEqual(self.wrong("server", "invite"),
                         f"the job is missing: `jobos server invite JOB`. {jobs}")

    def test_a_line_that_lacks_something_else_is_answered_as_before(self):
        self.has(BAKERY, ("globex", "Globex"), ("globex-2", "Globex"))
        for typed, wants in (("search acme-bakery", "WORD"), ("search 'acme bakery'", "WORD"),
                             ("search Globex", "WORD"), ("search", "job, WORD"),
                             ("search lamp --nonsense", "WORD"), ("piece join 3", "PIECE, OTHER"),
                             ("revoke", "client")):
            with self.subTest(typed=typed):
                self.assertEqual(self.wrong("server", *shlex.split(typed)),
                                 f"the following arguments are required: {wants}")

    def test_what_a_command_refuses_itself_stays_what_it_says(self):
        """It goes through the same method of its parser, once the line has been taken."""
        self.has(BAKERY)
        for job in ((), ("acme-bakery",), ("Acme Bakery",)):
            with self.subTest(job=job):
                self.assertNotIn("the job", self.wrong(
                    "server", "activity", *job, "--to", "2026-03-14T10:00"))

    def test_where_the_records_cannot_say_it_is_answered_as_before(self):
        records = run.store_path(paths.dirs())
        wants = "the following arguments are required: WORD"
        self.assertEqual(self.wrong("server", "search", "lamp"), wants)
        self.assertFalse(records.exists())
        self.has()
        self.assertEqual(self.wrong("server", "search", "lamp"), wants)
        records.write_bytes(b"The words of a person. " * 200)
        self.assertEqual(self.wrong("server", "search", "lamp"), wants)

    def test_the_jobs_are_those_of_the_home_that_is_named(self):
        self.has(("globex", None))
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / "second")}):
            self.has(BAKERY)
        for home in (["--home", str(self.tmp / "second")], [f"--home={self.tmp / 'second'}"]):
            with self.subTest(home=home), mock.patch.dict(os.environ):
                self.assertIn("`jobos server search acme-bakery lamp`",
                              self.wrong(*home, "server", "search", "lamp"))
        with self.subTest("an empty one"), mock.patch.dict(os.environ):
            self.assertIn("`--home` was given an empty name",
                          self.refused("--home", "", "server", "search", "lamp", status=2))

    def test_a_command_for_variables_repeats_nothing_that_was_typed(self):
        """Somebody can have typed a value there."""
        self.has(BAKERY)
        for words in (("get", "hidden"), ("set", "hidden"), ("set", "KEY", "hidden", "hidden")):
            with self.subTest(words=words):
                said = self.wrong("server", "env", *words)
                self.assertTrue(said)
                self.assertNotIn("hidden", said)


class OverTheNetwork(JobsCase):
    """What the server says to whoever asks for a job that it does not have."""

    def setUp(self):
        super().setUp()
        self.store = Store(self.tmp / "server.sqlite")
        self.addCleanup(self.store.close)
        self.store.add_job("acme", "Acme Bakery")
        self.store.add_job("globex", "Globex Works")
        dirs = paths.prepare(paths.dirs())
        service = app.Service(self.store, Archive(dirs.data), OWNER)
        service.deletions = deletion.Deletions(self.store, service.archive, None, dirs.state)
        service.downloads = downloads.Downloads(self.store, service.archive)
        service.asking = asking.Asking(self.store, dirs)
        service.bots = Bots(self.store, dirs)
        server = app.make_server(service)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.shutdown)
        self.address = server.server_address[:2]

    def ask(self, method, path, token, body):
        """One request. -> the status and the answer as it came."""
        with contextlib.closing(http.client.HTTPConnection(*self.address, timeout=60)) as asks:
            asks.request(method, path, None if method == "GET" else json.dumps(body),
                         {"Authorization": f"Bearer {token}"})
            response = asks.getresponse()
            return response.status, response.read().decode("utf-8", "replace")

    def requests(self, beginning):
        """Every request whose address begins so, as the listener names them: the method, and the
        address with each part that changes as it is written there."""
        found = re.findall(r"\b(GET|POST|PUT) +(/v1/[^\s?]+)", app.__doc__)
        return sorted({one for one in found if one[1].startswith(beginning)})

    def test_a_program_that_asks_for_a_job_that_is_not_there_is_told_of_no_other(self):
        """It holds the owner token, as the tools of an agent do, and each of them is for one job.
        A name is no address of a job either."""
        requests, told = self.requests("/v1/owner/jobs/<job>/"), 0
        self.assertGreater(len(requests), 40)
        for method, path in requests:
            for typed in ("nowhere", "Acme Bakery", "ACME"):
                with self.subTest(method=method, path=path, typed=typed):
                    asked = re.sub("<[^>]+>", "1", path.replace("<job>", quote(typed)))
                    status, answer = self.ask(method, asked, OWNER, {})
                    self.assertGreaterEqual(status, 400, answer)
                    self.assertNotRegex(answer.replace(quote(typed), ""),
                                        "(?i)acme|bakery|globex|works")
                    told += f"there is no job called {quote(typed)}" in answer
        self.assertGreater(told, len(requests))

    def test_a_paired_computer_is_told_of_its_own_job_alone(self):
        for method, path in self.requests("/v1/"):
            if path.startswith("/v1/owner"):
                continue
            with self.subTest(method=method, path=path):
                client, token = self.store.pair(self.store.invite("acme"), "laptop", "linux")
                self.assertEqual(client.job, "acme")
                for job in ("nowhere", "globex works"):
                    _, answer = self.ask(method, re.sub("<[^>]+>", "1", path), token,
                                         {"job": job, "code": job})
                    self.assertNotRegex(answer.replace(job, ""), "(?i)globex|works")


if __name__ == "__main__":
    unittest.main()
