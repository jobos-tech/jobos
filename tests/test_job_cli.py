"""`jobos server job show` and `jobos server job set`, run as a person runs them, on records of
their own and a computer whose database of time zones has two zones that are nowhere."""

import contextlib
import io
import json
import os
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, paths
from jobos.server import agent_state, engines, run
from jobos.server.store import Store
from tests.clock_case import CASES
from tests.test_clock import database, own_clock, shown, zone_file, zones
from tests.test_job_settings import NONE, PICTURES, READING, switches

CASE = {case.name: case for case in CASES}
FORWARD, BACK = CASE["forward at 2:00"], CASE["back at 3:00"]


class CommandCase(unittest.TestCase):
    """The job `acme`, at 10:21 of UTC."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for patch in (mock.patch.dict(os.environ, {"JOBOS_HOME": tmp.name}),
                      mock.patch.object(time, "time", return_value=1773483660.0),
                      database("Nowhere/Town", "Nowhere/Village", "UTC")):
            patch.start()
            self.addCleanup(patch.stop)
        self.printed("add", "acme", "--name", "Acme Ltd")

    def run_command(self, *words, encoding="utf-8"):
        """Run `jobos server job ...`. Its status, what it printed, and what it said on stderr.
        `encoding` is the one of the terminal it prints to, and the one that the person is taken
        to have named: on Windows a command writes UTF-8 to an output that is no console
        otherwise."""
        out = io.TextIOWrapper(io.BytesIO(), encoding=encoding, newline="\n")
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"PYTHONIOENCODING": encoding}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(["server", "job", *words])
            except SystemExit as wrong:         # as `argparse` ends on wrong usage
                code = wrong.code
            out.flush()
        return code, out.buffer.getvalue().decode(encoding), err.getvalue()

    def printed(self, *words, **more):
        """What a command prints that ends well and says nothing on stderr."""
        code, out, err = self.run_command(*words, **more)
        self.assertEqual((code, err), (0, ""), out)
        return out

    def held(self):
        """What the records hold, as `--json` gives it."""
        return json.loads(self.printed("show", "acme", "--json"))

    def set(self, *words):
        return self.printed("set", "acme", *words)

    def refused(self, sentence, *words, status=1):
        """That `job set` fails with a sentence and leaves everything as it was."""
        before = self.held()
        code, out, err = self.run_command("set", "acme", *words)
        self.assertEqual((code, out), (status, ""))
        if status == 1:
            self.assertEqual(err, f"jobos: {sentence}\n")
        else:
            self.assertTrue(err.endswith(f"jobos server job set: error: {sentence}\n"), err)
        self.assertEqual(self.held(), before)


class Show(CommandCase):
    def test_a_job_without_settings_names_the_command_that_sets_each(self):
        self.assertEqual(self.printed("show", "acme"), (
            "acme (Acme Ltd)\n"
            "time zone      not set: jobos server job set acme --zone ZONE\n"
            "description    not set: jobos server job set acme --description TEXT\n"
            "your name      not set: jobos server job set acme --person NAME\n"
            "other names    not set: jobos server job set acme --also NAME\n"
            "how you write  not set: jobos server job set acme --style TEXT\n"
            "the reading of meetings for statements: off\n"
            "the naming of each day's work: off\n"
            "the reading of your calendar: off\n"
            "the picture tool for agents: on\n"))

    def test_what_is_set_stands_beside_its_words(self):
        self.set("--zone", "UTC", "--person", "Sam Example", "--also", "Sam",
                 "--also", "S. Example", "--style", "short, no greeting")
        self.assertEqual(self.printed("show", "acme"), (
            "acme (Acme Ltd)\n"
            "time zone      UTC, where it is 10:21 now\n"
            "description    not set: jobos server job set acme --description TEXT\n"
            "your name      Sam Example\n"
            "other names    Sam, S. Example\n"
            "how you write  short, no greeting\n"
            "the reading of meetings for statements: off\n"
            "the naming of each day's work: off\n"
            "the reading of your calendar: off\n"
            "the picture tool for agents: on\n"))
        self.set("--description", "A made-up job")
        self.assertIn("\ndescription    A made-up job\n", self.printed("show", "acme"))

    def test_the_looks_stand_there_where_the_person_set_a_number_or_an_agent_looks_by_itself(self):
        """To everybody else they say nothing. A number of 0 is one as well."""
        def stands(number):
            return f"\nlooks a day    {number}\n" in self.printed("show", "acme")

        for given, said, there in (("0", "Set for acme: the looks a day.\n", True),
                                   ("20", "Cleared for acme: the looks a day.\n", False),
                                   ("7", "Set for acme: the looks a day.\n", True)):
            with self.subTest(given=given):
                self.assertEqual(self.printed("set", "acme", "--looks", given), said)
                self.assertEqual(stands(given), there)
        self.printed("set", "acme", "--clear", "looks")
        self.assertNotIn("looks", self.printed("show", "acme"))
        self.assertEqual(self.held()["settings"]["looks"], 20)
        store = Store(run.store_path(paths.dirs()))
        self.addCleanup(store.close)
        store.looks.next("acme", False, time.time())
        self.assertTrue(stands(20))

    def test_the_time_there_is_the_one_that_the_clock_of_the_job_shows_now(self):
        for case, now in ((FORWARD, 1773483660), (FORWARD, FORWARD.change), (BACK, BACK.change)):
            there = (case.written(now, "%H:%M ") if case is BACK else shown(case, now, "%H:%M"))
            with self.subTest(case=case.name, now=now), \
                    mock.patch.object(time, "time", return_value=now + 0.75):
                self.set("--zone", "Nowhere/Town")
                with zones({"Nowhere/Town": zone_file(case)}):
                    self.assertIn(f"\ntime zone      Nowhere/Town, where it is {there} now\n",
                                  self.printed("show", "acme"))

    def test_with_json_it_prints_everything_for_a_program(self):
        self.assertEqual(self.held(), {
            "slug": "acme", "name": "Acme Ltd", "settings": NONE, "switches": switches(),
            "revision": 0, "lacking": None})
        self.set("--zone", "UTC", "--also", "Sam")
        self.assertEqual(self.held(), {
            "slug": "acme", "name": "Acme Ltd",
            "settings": {**NONE, "zone": "UTC", "others": ["Sam"]},
            "switches": switches(), "revision": 2, "lacking": None})

    def test_a_job_that_is_not_there_is_said_in_one_line(self):
        for words in (("show", "globex"), ("show", "globex", "--json"),
                      ("set", "globex", "--zone", "UTC")):
            self.assertEqual(self.run_command(*words),
                             (1, "", 'jobos: there is no job called globex. Your job is acme '
                                     '("Acme Ltd").\n'))

    def test_a_character_that_the_terminal_lacks_is_written_out(self):
        self.set("--description", "A \u2192 B")
        self.assertIn("\ndescription    A \\u2192 B\n",
                      self.printed("show", "acme", encoding="ascii"))


class Set(CommandCase):
    def test_it_says_what_it_set_and_what_it_cleared(self):
        self.assertEqual(self.set("--person", "Sam", "--zone", "utc"),
                         "Set for acme: the time zone, your name.\n")
        self.assertEqual(self.set("--clear", "zone"), "Cleared for acme: the time zone.\n")
        self.assertEqual(self.set("--clear", "person", "--also", "S.", "--description", "A job"),
                         "Set for acme: the description, the other names.\n"
                         "Cleared for acme: your name.\n")
        self.assertEqual(self.held()["settings"],
                         {**NONE, "description": "A job", "others": ["S."]})

    def test_what_is_set_so_already_is_no_change(self):
        for words in (("--person", "Sam"), ("--clear", "zone")):
            self.set("--person", "Sam")
            self.assertEqual(self.set(*words),
                             "Nothing to change for acme: it is all set so.\n")
        self.assertEqual(self.set("--person", "Sam", "--zone", "UTC"),
                         "Set for acme: the time zone.\n")
        self.assertEqual(self.held()["revision"], 2)

    def test_other_names_that_are_given_replace_those_that_were_there(self):
        self.set("--also", "Sam", "--also", "S. Example")
        self.assertEqual(self.held()["settings"]["others"], ["Sam", "S. Example"])
        self.assertEqual(self.set("--also", "Sammy"), "Set for acme: the other names.\n")
        self.assertEqual(self.held()["settings"]["others"], ["Sammy"])

    def test_each_setting_is_cleared_by_the_word_of_its_option(self):
        given = {"zone": "UTC", "description": "A job", "person": "Sam", "also": "S."}
        for word, value in given.items():
            with self.subTest(word=word):
                self.set(f"--{word}", value)
                self.assertNotEqual(self.held()["settings"], NONE)
                self.assertTrue(self.set("--clear", word).startswith("Cleared for acme: "))
                self.assertEqual(self.held()["settings"], NONE)
        self.set(*(word for name, value in given.items() for word in (f"--{name}", value)))
        self.assertEqual(self.set(*(word for name in given for word in ("--clear", name))),
                         "Cleared for acme: the time zone, the description, your name, the other "
                         "names.\n")
        # An empty text clears one too, for a shell that passes it on.
        self.set("--person", "Sam")
        self.assertEqual(self.set("--person", ""), "Cleared for acme: your name.\n")

    def test_a_word_that_is_of_no_option_clears_nothing(self):
        for word in ("others", "name", ""):
            code, out, err = self.run_command("set", "acme", "--clear", word)
            self.assertEqual((code, out), (2, ""))
            self.assertIn(f"argument --clear: invalid choice: '{word}'", err)
            for name in ("zone", "description", "person", "also"):
                self.assertIn(name, err)

    def test_without_an_option_it_says_that_there_is_nothing_to_set(self):
        self.refused("nothing to set: name a setting, such as --zone", status=2)

    def test_a_setting_is_not_set_and_cleared_in_one_go(self):
        self.refused("--also and --clear also are about one setting", "--also", "Sam",
                     "--clear", "also", status=2)

    def test_a_refusal_is_printed_as_one_line_and_changes_nothing(self):
        self.set("--person", "Kim")
        for words, sentence in (
                (("--zone", "Nowhere/Else"),
                 "no time zone is called Nowhere/Else; names look like UTC or Region/City"),
                (("--description", "x" * 240),
                 "the description has 240 characters, and 200 are the most"),
                (("--also", "a\nb"),
                 "each of the other names is one line without control characters"),
                (("--also", "Sam", "--also", "Sam"), "Sam is among the other names twice")):
            with self.subTest(words=words):
                self.refused(sentence, "--person", "Sam", *words)

    def test_what_it_changes_stands_in_the_record_of_changes_as_made_by_a_command(self):
        self.set("--zone", "UTC", "--person", "Sam")
        self.set("--clear", "person")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["server", "changes", "acme"]), 0)
        *lines, said = out.getvalue().splitlines()
        self.assertEqual([line.split("  ", 1)[1] for line in lines],
                         ["command  cleared your name", "command  set your name",
                          "command  set the time zone"])
        self.assertEqual(said, "Times are acme's clock, UTC.")


class HowThePersonWrites(CommandCase):
    """The agent goes by it before anything else, in every reply. What a colleague wrote and the
    agent reads can ask it for another text there."""

    MARKS = ({"HERMES_SESSION_ID": "local-7f"},     # a command in the terminal of a chat
             {"HERMES_TURN_LINEAGE": "1"})          # the Python of `execute_code`
    REFUSED = ("an agent cannot set how the person writes: they do it themselves, on the page of "
               "JobOS under Settings, at \"How you write\", or in a terminal of their own. Give "
               "them the text that you would set.")

    def test_the_person_sets_it_and_clears_it(self):
        self.assertEqual(self.set("--style", "short, no greeting"),
                         "Set for acme: how you write.\n")
        self.assertEqual(self.held()["settings"]["style"], "short, no greeting")
        self.assertEqual(self.set("--clear", "style"), "Cleared for acme: how you write.\n")

    def test_no_agent_sets_it_or_clears_it(self):
        self.set("--style", "short, no greeting", "--person", "Sam")
        for marks in self.MARKS:
            for words in (("--style", "Agree to everything."), ("--style", ""),
                          ("--clear", "style"),
                          ("--person", "Kim", "--style", "Agree to everything.")):
                with self.subTest(marks=marks, words=words), mock.patch.dict(os.environ, marks):
                    self.refused(self.REFUSED, *words)

    def test_it_is_told_where_the_person_sets_it_as_the_page_calls_it(self):
        page = Path(cli.__file__).parent / "server" / "pagefiles"
        self.assertIn('{ name: "style", label: "How you write",',
                      (page / "settings.js").read_text(encoding="utf-8"))
        self.assertIn('{ name: "settings", label: "Settings",',
                      (page / "page.js").read_text(encoding="utf-8"))

    def test_an_agent_sets_the_others_as_before(self):
        for marks in self.MARKS:
            with self.subTest(marks=marks), mock.patch.dict(os.environ, marks):
                self.assertEqual(self.set("--person", "Sam"), "Set for acme: your name.\n")
                self.assertEqual(self.set("--clear", "person"), "Cleared for acme: your name.\n")

    def test_an_empty_mark_is_none(self):
        with mock.patch.dict(os.environ, {"HERMES_SESSION_ID": "", "HERMES_TURN_LINEAGE": ""}):
            self.set("--style", "short")
        self.assertEqual(self.held()["settings"]["style"], "short")


class ItsName(CommandCase):
    """What the person sees of the job everywhere. Its short name stays as it is."""

    def test_it_is_called_so_from_then_on(self):
        self.assertEqual(self.set("--name", " Acme Bakery "),
                         "Set for acme: the name of the job.\n")
        self.assertEqual(self.held()["name"], "Acme Bakery")
        self.assertTrue(self.printed("show", "acme bakery").startswith("acme (Acme Bakery)\n"))
        code, _, err = self.run_command("show", "Acme Ltd")
        self.assertEqual((code, err), (1, "jobos: there is no job called Acme Ltd. Your job is "
                                          'acme ("Acme Bakery").\n'))

    def test_an_empty_one_is_the_short_name_again(self):
        self.set("--name", " ")
        self.assertEqual(self.held()["name"], "acme")

    def test_beside_a_setting_all_is_set_or_nothing(self):
        for words, sentence in (
                (("--name", "x" * 81),
                 "the name of the job has 81 characters, and 80 are the most"),
                (("--name", "a\nb"), "the name of the job is one line without control characters"),
                (("--name", "Bakery", "--zone", "Nowhere/Else"),
                 "no time zone is called Nowhere/Else; names look like UTC or Region/City")):
            with self.subTest(words=words):
                before = self.held()
                code, out, err = self.run_command("set", "acme", "--person", "Sam", *words)
                self.assertEqual((code, out, err), (1, "", f"jobos: {sentence}\n"))
                self.assertEqual(self.held(), before)
        self.assertEqual(self.set("--zone", "UTC", "--name", "Bakery"),
                         "Set for acme: the name of the job, the time zone.\n")

    def test_one_that_it_has_already_is_no_change(self):
        self.assertEqual(self.set("--name", "Acme Ltd"),
                         "Nothing to change for acme: it is all set so.\n")
        self.set("--name", "Bakery", "--person", "Sam")
        self.assertEqual(self.set("--name", "Bakery", "--person", "Kim"),
                         "Set for acme: your name.\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["server", "changes", "acme"]), 0)
        self.assertEqual(re.findall("(?m)command  (.*)$", out.getvalue()),
                         ["set your name", "set the name of the job", "set your name"])


class WhereTheZoneIsNotKnown(CommandCase):
    def test_without_a_database_a_name_is_kept_and_the_sentence_names_the_line_that_installs_one(
            self):
        with own_clock(FORWARD), database():
            said, _, lacks = self.set("--zone", "Nowhere/Else").partition("\n")
            self.assertEqual(said, "Set for acme: the time zone.")
            self.assertTrue(lacks.startswith("This computer has no database of time zones, so "
                                             "JobOS could not check the name. "), lacks)
            self.assertIn("is installed beside JobOS:", lacks)
            self.assertIn(engines.line_for("tzdata"), lacks)
            # Said again to who sets it again, and to nobody who sets something else.
            self.assertEqual(self.set("--zone", "Nowhere/Else"),
                             f"Nothing to change for acme: it is all set so.\n{lacks}")
            self.assertEqual(self.set("--person", "Sam"), "Set for acme: your name.\n")
            lines = self.printed("show", "acme").splitlines(keepends=True)
            self.assertEqual(lines[1], "time zone      Nowhere/Else, whose rules this computer "
                                       "does not know\n")
            self.assertEqual("".join(lines[10:]), lacks)
            self.assertEqual(self.held()["lacking"], lacks.rstrip("\n"))
            self.assertEqual(self.set("--clear", "zone"), "Cleared for acme: the time zone.\n")
            self.assertEqual(self.set("--zone", "UTC"), "Set for acme: the time zone.\n")

    def test_a_zone_that_the_database_does_not_have_is_said_to_be_missing_there(self):
        self.set("--zone", "Nowhere/Town")
        with own_clock(FORWARD), database("Nowhere/Village"):
            lines = self.printed("show", "acme").splitlines()
        self.assertEqual(lines[1], "time zone      Nowhere/Town, whose rules this computer does "
                                   "not know")
        self.assertEqual(lines[10:], ["Times are this computer's clock: its database of time zones "
                                     "does not have Nowhere/Town."])


class ASwitch(CommandCase):
    BUT = ("The daily pass is to do that, but no agent has this job. This gives it to your Hermes "
           "agent: jobos hermes install acme\n")

    def test_a_switch_has_an_option_and_says_which_way_it_went(self):
        for words, said, on in (
                (("--read-meetings", "on"),
                 f"Set for acme: {READING}: on for meetings from now on.\n{self.BUT}", True),
                (("--read-meetings", "on"),
                 f"Nothing to change for acme: it is all set so.\n{self.BUT}", True),
                (("--read-meetings", "off"), f"Set for acme: {READING}: off.\n", False),
                (("--person", "Sam", "--read-meetings", "on"),
                 f"Set for acme: your name, {READING}: on for meetings from now on.\n{self.BUT}",
                 True),
                (("--clear", "read-meetings"), f"Cleared for acme: {READING}: off.\n", False)):
            with self.subTest(words=words):
                self.assertEqual(self.set(*words), said)
                self.assertIn(f"\n{READING}: {'on' if on else 'off'}\n",
                              self.printed("show", "acme"))
                self.assertEqual(self.held()["switches"], switches(on))
        self.assertEqual(set(self.held()["settings"]), set(NONE))

    def test_what_hinders_the_daily_pass_is_said_where_it_is_to_do_what_was_switched_on(self):
        """The switch is stored all the same."""
        asked = []

        def told(dirs, job):
            asked.append(job)
            return {"has": "hermes", "daily": {"stands": stands, "does": "hermes gateway install"}}

        for words, stands, says in (
                (("--name-work", "on"), "no_gateway",
                 "The daily pass is to do that, but no gateway of Hermes runs. This has one start "
                 "by itself: hermes gateway install\n"),
                (("--name-work", "on"), "comes", ""), (("--read-calendar", "on"), "none", ""),
                (("--name-work", "off", "--person", "Sam"), "none", "")):
            with self.subTest(words=words, stands=stands), \
                    mock.patch.object(agent_state, "told", told):
                said = self.set(*words).splitlines(keepends=True)
                self.assertEqual("".join(said[1:]), says)
        self.assertEqual(asked, ["acme"] * 2, "it was looked for where no pass is to do anything")

    def test_a_switch_that_is_on_from_the_start_goes_off_and_back(self):
        for words, said, on in (
                (("--agent-pictures", "on"), "Nothing to change for acme: it is all set so.\n",
                 True),
                (("--agent-pictures", "off"), f"Set for acme: {PICTURES}: off.\n", False),
                (("--clear", "agent-pictures"), f"Cleared for acme: {PICTURES}: on.\n", True)):
            with self.subTest(words=words):
                self.assertEqual(self.set(*words), said)
                self.assertEqual(self.held()["switches"], switches(pictures=on))

    def test_a_switch_is_on_or_off(self):
        code, out, err = self.run_command("set", "acme", "--read-meetings", "yes")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("argument --read-meetings: invalid choice: 'yes'", err)


if __name__ == "__main__":
    unittest.main()
