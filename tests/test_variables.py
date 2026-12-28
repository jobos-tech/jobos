"""The environment variables of a job (`jobos.server.variables`): the rules for a name and for a
value, and how the records keep them."""

import contextlib
import errno
import os
import sqlite3
import stat
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, paths
from jobos.server import changes, variables
from jobos.server.refused import Refused
from tests import test_changes
from tests.test_server_tasks import Failing

ROOT = Path(__file__).resolve().parents[1]

NAME = ("{} is no name for a variable: it takes letters, digits and underscores, 128 at the most, "
        "and no digit in front")
ENVIRONMENT = ("{} is no name for an environment: it takes lower-case letters, digits and "
               "hyphens, 32 at the most, and no hyphen in front")
DESCRIPTION = "a description is one line of 500 characters at the most"

SCRIPTS = "\u0416\u05d0\u0e01\u4e2d\U0001f511"
"""Single characters of several scripts and a sign beyond the basic plane."""

BREAKS = "\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029"
"""Every character at which a line of text can end."""

NO_TEXT = ((None, "null"), (5, "5"), (True, "true"), (["A"], '["A"]'))
"""What a request can hold where a text is due, and how JSON writes it."""


VALUE = "a b\"c 'd' $e `f` \\ #g\r\n\tsecond line\n\n" + SCRIPTS + BREAKS
"""A value with quotes, blanks, line breaks and signs that readers of files take for something."""


class TheRules(unittest.TestCase):
    def test_a_name_has_letters_digits_and_underscores_and_128_characters_at_the_most(self):
        for name in ("A", "z", "_", "a1", "DB_HOST", "_0", "A" * 128):
            self.assertIsNone(variables.bad_name(name), name)
        for name in ("3DB", "A" * 129, "DB-HOST", "DB.HOST", "DB=HOST", "$A", "\u00e9", "\uff21",
                     "A\u0663"):
            with self.subTest(name=name[:9]):
                self.assertEqual(variables.bad_name(name), NAME.format(name))

    def test_an_environment_has_lower_case_letters_digits_and_hyphens_and_32_at_the_most(self):
        for name in ("default", "dev", "0", "a-", "stage-1", "a" * 32):
            self.assertIsNone(variables.bad_environment(name), name)
        for name in ("Dev", "deV", "-dev", "a" * 33, "de_v", "de.v", "\u00e9", "a\u0663"):
            with self.subTest(name=name):
                self.assertEqual(variables.bad_environment(name), ENVIRONMENT.format(name))

    def test_a_name_that_could_not_be_seen_in_the_sentence_is_written_as_json_writes_it(self):
        for given, shown in (("", '""'), ("a b", '"a b"'), ("a ", '"a "'), ("a\n", '"a\\n"'),
                             ("\na", '"\\na"'), ("a\x1b[2J", '"a\\u001b[2J"'),
                             ("a\0", '"a\\u0000"'), ("a\u2028", '"a\\u2028"'),
                             ("a\ud83d", '"a\\ud83d"'), *NO_TEXT):
            with self.subTest(given=given):
                self.assertEqual(variables.bad_name(given), NAME.format(shown))
                self.assertEqual(variables.bad_environment(given), ENVIRONMENT.format(shown))

    def test_a_value_is_any_text_of_12_KiB_in_utf_8_and_may_be_empty(self):
        for value in ("", " ", "a b\"c'd", BREAKS, SCRIPTS, "\x01\x1b\x7f", "x" * 12_288,
                      "\u00e9" * 6_144, "\u4e2d" * 4_096, "\U0001f511" * 3_072):
            self.assertIsNone(variables.bad_value("QUERY", value), ascii(value[:9]))
        for value, size in (("x" * 12_289, "12,289"), ("\u00e9" * 6_144 + "x", "12,289"),
                            ("\u4e2d" * 4_097, "12,291"), ("x" * 13_204, "13,204")):
            self.assertEqual(variables.bad_value("QUERY", value),
                             f"the value of QUERY has {size} bytes, and 12,288 are the most")

    def test_a_value_that_no_environment_can_hold_is_refused_and_not_shown(self):
        for value in ("\0", "one\0two", "\0" * 20_000):
            self.assertEqual(variables.bad_value("QUERY", value), "the value of QUERY holds a NUL "
                             "character, which no environment can hold")
        for value in ("one\ud83d", "\udd11", "\ud83d" * 20_000):
            self.assertEqual(variables.bad_value("QUERY", value), "the value of QUERY holds half "
                             "of a surrogate pair, which is no text")
        for value, _ in NO_TEXT:
            self.assertEqual(variables.bad_value("QUERY", value), "the value of QUERY is no text")

    def test_a_description_is_one_line_of_500_characters(self):
        for text in ("", "the test database", " ", "x" * 500, "\U0001f511" * 500, SCRIPTS):
            self.assertIsNone(variables.bad_description(text), text[:9])
        for text in ("x" * 501, "one\ud83d", *(value for value, _ in NO_TEXT),
                     *(form.format(end) for end in BREAKS for form in ("one{}two", "one{}", "{}"))):
            with self.subTest(text=text):
                self.assertEqual(variables.bad_description(text), DESCRIPTION)


class VariablesCase(test_changes.RecordsCase):
    """The server's records in a temporary place, with the jobs `acme` and `globex`."""

    def setUp(self):
        super().setUp()
        self.variables = self.store.variables

    def set(self, name, value=None, environment="dev", revision=0, job="acme", way="page", **more):
        return self.variables.set(job, environment, name, way, revision, value=value, **more)

    def revision(self, name, environment="dev", job="acme"):
        """The number that the list gives for a variable, 0 where it has none."""
        return next((one["revision"] for held in self.variables.listed(job)
                     if held["name"] == environment for one in held["variables"]
                     if one["name"] == name), 0)

    def refused(self, expected, action, *given, **named):
        """That this is refused with this status and word, and that the records stay as they were.
        Returns the refusal."""
        before = self.rows()
        with self.assertRaises(Refused) as caught:
            action(*given, **named)
        refusal = caught.exception
        self.assertEqual((refusal.status, refusal.code), expected, refusal)
        self.assertEqual(self.rows(), before, "what is refused changes nothing")
        return refusal

    def rows(self):
        """What the two tables hold, as another program finds it in the file."""
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            return [raw.execute(f"SELECT * FROM {table}").fetchall()
                    for table in ("variables ORDER BY job, environment, name",
                                  "changes ORDER BY number")]

    def lines(self):
        """The record of changes, the oldest first: the way, the word and the name of each."""
        return [(line["way"], line["what"], line["name"])
                for line in reversed(self.store.changes.listed())]

    def names(self, job="acme"):
        """The environments that the list gives, each with the names of its variables."""
        return [(held["name"], [one["name"] for one in held["variables"]])
                for held in self.variables.listed(job)]


class WhatIsKept(VariablesCase):
    def test_a_value_with_quotes_spaces_line_breaks_and_other_scripts_comes_back_byte_for_byte(
            self):
        for number, value in enumerate((VALUE, "", " ", "'one'", "x" * 12_288, "\x01\x7f"), 1):
            name = f"QUERY_{number}"
            self.assertEqual(self.set(name, value), "added")
            again = self.opened().variables
            self.assertEqual(again.value("acme", "dev", name), (value, number))
            self.assertEqual(again.asked("acme", "dev")[name], value)

    def test_the_list_says_everything_of_a_variable_but_its_value(self):
        self.assertEqual(self.variables.listed("acme"), [{"name": "default", "variables": []}])
        self.set("QUERY", VALUE, description="what the report asks")
        self.store.clock.now += 60.5
        self.set("LOG_LEVEL", "", "default")
        self.assertEqual(self.variables.listed("acme"), [
            {"name": "default", "variables": [
                {"name": "LOG_LEVEL", "description": "", "changed_at": self.store.clock.now,
                 "revision": 2, "empty": True}]},
            {"name": "dev", "variables": [
                {"name": "QUERY", "description": "what the report asks",
                 "changed_at": self.store.clock.now - 60.5, "revision": 1, "empty": False}]}])
        self.assertIs(self.variables.listed("acme")[0]["variables"][0]["empty"], True)

    def test_the_default_is_first_also_when_it_is_empty_and_another_one_as_long_as_it_has_one(self):
        self.assertEqual(self.names(), [("default", [])])
        for environment, name in (("prod", "B"), ("a1", "C"), ("dev", "Z"), ("dev", "A")):
            self.set(name, "1", environment)
        self.assertEqual(self.names(), [("default", []), ("a1", ["C"]), ("dev", ["A", "Z"]),
                                        ("prod", ["B"])])
        self.set("B", "2", "default")
        self.variables.remove("acme", "a1", "C", "page", self.revision("C", "a1"))
        self.assertEqual(self.names(), [("default", ["B"]), ("dev", ["A", "Z"]), ("prod", ["B"])])
        self.variables.remove("acme", "default", "B", "page", self.revision("B", "default"))
        self.assertEqual(self.names()[0], ("default", []))

    def test_the_own_value_wins_over_the_default_and_no_environment_gives_the_default_alone(self):
        for environment, name, value in (("default", "API_URL", "http://192.0.2.7"),
                                         ("default", "LOG_LEVEL", "info"),
                                         ("dev", "LOG_LEVEL", ""), ("dev", "DB_HOST", "one"),
                                         ("prod", "LOG_LEVEL", "other")):
            self.set(name, value, environment)
        self.assertEqual(self.variables.asked("acme", "dev"),
                         {"API_URL": "http://192.0.2.7", "DB_HOST": "one", "LOG_LEVEL": ""})
        self.assertEqual(list(self.variables.asked("acme", "dev")),
                         ["API_URL", "DB_HOST", "LOG_LEVEL"], "by their names")
        for asked in ((), ("default",)):
            self.assertEqual(self.variables.asked("acme", *asked),
                             {"API_URL": "http://192.0.2.7", "LOG_LEVEL": "info"})
        self.assertEqual(self.variables.asked("globex"), {}, "the default is always there")

    def test_the_list_for_an_environment_says_where_each_variable_comes_from_and_no_value(self):
        for environment, name, value, description in (
                ("default", "API_URL", "http://192.0.2.7", "of the test system"),
                ("default", "LOG_LEVEL", "info", "how much is told"),
                ("dev", "LOG_LEVEL", "", "nothing at all"), ("dev", "DB_HOST", "one", ""),
                ("prod", "LOG_LEVEL", "other", "")):
            self.store.clock.now += 1
            self.set(name, value, environment, description=description)
        now, given = self.store.clock.now, self.variables.listed_for("acme", "dev")
        self.assertEqual(given, [
            {"name": name, "environment": environment, "description": description,
             "changed_at": now - 5 + revision, "revision": revision, "empty": empty}
            for name, environment, description, revision, empty in (
                ("API_URL", "default", "of the test system", 1, False),
                ("DB_HOST", "dev", "", 4, False),
                ("LOG_LEVEL", "dev", "nothing at all", 3, True))])
        self.assertNotIn("192.0.2.7", str(given))
        for asked in ((), ("default",), ("dev",), ("prod",)):
            self.assertEqual([one["name"] for one in self.variables.listed_for("acme", *asked)],
                             list(self.variables.asked("acme", *asked)), "what a tool gets")
        self.assertEqual({one["environment"] for one in self.variables.listed_for("acme")},
                         {"default"})
        self.assertEqual(self.variables.listed_for("globex"), [], "the default is always there")

    def test_one_value_that_a_tool_gets_is_the_own_or_that_of_the_default(self):
        for environment, name, value in (("default", "API_URL", "http://192.0.2.7"),
                                         ("default", "LOG_LEVEL", "info"),
                                         ("dev", "LOG_LEVEL", ""), ("dev", "DB_HOST", VALUE),
                                         ("prod", "LOG_LEVEL", "other")):
            self.set(name, value, environment)
        for environment in ("default", "dev", "prod"):
            for name, value in self.variables.asked("acme", environment).items():
                self.assertEqual(self.variables.asked_one("acme", environment, name), value)
        for environment, name in (("dev", "DB_NAME"), ("dev", "db_host"), ("prod", "DB_HOST"),
                                  ("default", "DB_HOST"), ("dev", "3DB")):
            said = self.refused((404, "no_variable"), self.variables.asked_one, "acme",
                                environment, name)
            self.assertEqual(str(said), f"acme has no variable {name} in {environment}")
        said = self.refused((404, "no_variable"), self.variables.asked_one, "globex", "default",
                            "API_URL")
        self.assertEqual(str(said), "globex has no variable API_URL in default")

    def test_the_value_that_is_asked_for_is_that_of_the_environment_and_never_the_defaults(self):
        self.set("API_URL", "http://192.0.2.7", "default")
        self.set("DB_HOST", "one")
        said = self.refused((404, "no_variable"), self.variables.value, "acme", "dev", "API_URL")
        self.assertEqual(str(said), "acme has no variable API_URL in dev")

    def test_an_environment_that_is_not_there_is_refused_with_the_names_of_those_that_are(self):
        """Also where `default` has variables, which a tool would get that was meant for another
        place."""
        self.set("API_URL", "http://192.0.2.7", "default")
        for held in ("default", "default and dev", "default, dev and prod"):
            for asked, shown in (("prdo", "prdo"), ("Dev", "Dev"), ("", '""'), (None, "null"),
                                 ("a\ud83d", '"a\\ud83d"')):
                for read, *more in ((self.variables.asked,), (self.variables.value, "DB_HOST"),
                                    (self.variables.listed_for,),
                                    (self.variables.asked_one, "DB_HOST")):
                    said = self.refused((404, "no_environment"), read, "acme", asked, *more)
                    self.assertEqual(str(said), f"acme has no environment {shown}; it has {held}")
            said = self.refused((404, "no_environment"), self.set, "DB_HOST", environment="prdo",
                                description="a host")
            self.assertEqual(str(said), f"acme has no environment prdo; it has {held}")
            self.set("DB_HOST", "one", "prod" if "dev" in held else "dev")

    def test_two_jobs_never_see_each_others_variables(self):
        """Also where both have one of the same name, and where they spell it differently."""
        self.set("DB_HOST", "one")
        self.set("DB_HOST", "two", job="globex")
        self.set("API_URL", "http://192.0.2.7")
        self.set("api_url", "http://192.0.2.8", job="globex")
        self.assertEqual(self.variables.asked("acme", "dev"),
                         {"API_URL": "http://192.0.2.7", "DB_HOST": "one"})
        self.assertEqual(self.variables.asked("globex", "dev"),
                         {"DB_HOST": "two", "api_url": "http://192.0.2.8"})
        self.assertEqual((self.names(), self.names("globex")), (
            [("default", []), ("dev", ["API_URL", "DB_HOST"])],
            [("default", []), ("dev", ["DB_HOST", "api_url"])]))
        for job, held in (("acme", ("one", 1)), ("globex", ("two", 2))):
            self.assertEqual(self.variables.value(job, "dev", "DB_HOST"), held)
        self.variables.remove("globex", "dev", "DB_HOST", "page", 2)
        self.assertEqual(self.variables.value("acme", "dev", "DB_HOST"), ("one", 1))


class AChange(VariablesCase):
    def test_it_answers_added_changed_or_same_and_what_is_left_out_stays(self):
        changed_at = None
        for given, answer, value, description in (
                ({"value": "one"}, "added", "one", ""),
                ({"value": "two"}, "changed", "two", ""),
                ({"description": "a host"}, "changed", "two", "a host"),
                ({"value": "three"}, "changed", "three", "a host"),
                ({"value": "three", "description": "a host"}, "same", "three", "a host"),
                ({}, "same", "three", "a host"),
                ({"value": "", "description": ""}, "changed", "", "")):
            with self.subTest(given=given):
                self.store.clock.now += 60
                before = self.revision("DB_HOST")
                self.assertEqual(self.set("DB_HOST", revision=before, **given), answer)
                if answer != "same":
                    before, changed_at = before + 1, self.store.clock.now
                self.assertEqual(self.variables.value("acme", "dev", "DB_HOST"), (value, before))
                [held] = self.variables.listed("acme")[1]["variables"]
                self.assertEqual((held["description"], held["changed_at"]),
                                 (description, changed_at))

    def test_each_leaves_a_line_with_its_way_and_its_name_and_the_number_is_the_revision(self):
        self.set("DB_HOST", "one")
        self.set("DB_HOST", "two", revision=1, way="command")
        self.set("DB_HOST", "two", "default", way="program")
        self.variables.remove("acme", "dev", "DB_HOST", "command", 2)
        self.assertEqual(self.lines(), [
            ("page", "variable_added", "dev/DB_HOST"),
            ("command", "variable_changed", "dev/DB_HOST"),
            ("program", "variable_added", "default/DB_HOST"),
            ("command", "variable_removed", "dev/DB_HOST")])
        self.assertEqual([line["number"] for line in self.store.changes.listed("acme")],
                         [4, 3, 2, 1])
        self.assertEqual(self.revision("DB_HOST", "default"), 3)
        self.assertEqual([changes.WHAT[what].format(name) for _, what, name in self.lines()], [
            "added the variable dev/DB_HOST", "changed the variable dev/DB_HOST",
            "added the variable default/DB_HOST", "removed the variable dev/DB_HOST"])
        self.assertEqual({line["at"] for line in self.store.changes.listed()},
                         {self.store.clock.now})

    def test_no_line_of_the_record_holds_a_value_or_a_description(self):
        self.set("DB_HOST", "the first value", description="the first words")
        self.set("DB_HOST", "another value", revision=1, description="other words")
        self.variables.remove("acme", "dev", "DB_HOST", "page", 2)
        _, lines = self.rows()
        self.assertEqual({text for line in lines for text in line if isinstance(text, str)},
                         {"page", "acme", "variable_added", "variable_changed", "variable_removed",
                          "dev/DB_HOST"})

    def test_a_change_that_was_done_and_is_sent_again_is_the_same_and_leaves_one_line(self):
        """Whatever revision it names: the first answer can have been lost on its way."""
        self.assertEqual(self.set("DB_HOST", "one", description="a host"), "added")
        held = self.rows()
        self.store.clock.now += 60
        for revision in (0, 1, 7):
            self.assertEqual(self.set("DB_HOST", "one", revision=revision, description="a host"),
                             "same")
        self.assertEqual(self.rows(), held)
        self.assertEqual(self.set("DB_HOST", "two", revision=1), "changed")
        held = self.rows()
        self.assertEqual(self.set("DB_HOST", "two", revision=1), "same")
        self.assertEqual(self.rows(), held)

    def test_a_change_and_a_removal_of_another_revision_change_nothing_and_answer_no_value(self):
        """As those of two tabs that show the same line."""
        self.set("DB_HOST", "one")
        self.set("DB_HOST", "two", revision=1)
        for revision in (0, 1, 3):
            for action, *given in ((self.set, "DB_HOST", "three", "dev", revision),
                                   (self.variables.remove, "acme", "dev", "DB_HOST", "page",
                                    revision)):
                said = self.refused((409, "changed_since"), action, *given)
                self.assertEqual((str(said), said.more), (
                    "dev/DB_HOST has another value by now than the one that you were shown",
                    {"revision": 2}))
        said = self.refused((409, "changed_since"), self.set, "DB_HOST", revision=1,
                            description="a host")
        self.assertEqual(said.more, {"revision": 2})

    def test_a_variable_that_was_removed_and_added_again_is_not_the_one_that_was_shown(self):
        self.set("DB_HOST", "one")
        self.variables.remove("acme", "dev", "DB_HOST", "page", 1)
        gone = self.refused((409, "changed_since"), self.set, "DB_HOST", "two", revision=1)
        self.assertEqual(gone.more, {"revision": 0})
        self.set("DB_HOST", "one")
        for action, *given in ((self.set, "DB_HOST", "two", "dev", 1),
                               (self.variables.remove, "acme", "dev", "DB_HOST", "page", 1)):
            self.assertEqual(self.refused((409, "changed_since"), action, *given).more,
                             {"revision": 3})
        self.assertEqual(self.set("DB_HOST", "two", revision=3), "changed")

    def test_removing_what_is_not_there_says_so_also_with_the_last_one_of_its_environment(self):
        self.set("DB_HOST", "one")
        self.variables.remove("acme", "dev", "DB_HOST", "page", 1)
        for revision in (0, 1):
            said = self.refused((404, "no_variable"), self.variables.remove, "acme", "dev",
                                "DB_HOST", "page", revision)
            self.assertEqual(str(said), "acme has no variable DB_HOST in dev")
        for environment, name, says in (("prdo", "DB_HOST", "DB_HOST in prdo"),
                                        (None, 5, "5 in null"),
                                        ("dev", "a\ud83d", '"a\\ud83d" in dev')):
            said = self.refused((404, "no_variable"), self.variables.remove, "acme", environment,
                                name, "page", 0)
            self.assertEqual(str(said), f"acme has no variable {says}")

    def test_a_description_alone_adds_no_variable(self):
        self.set("API_URL", "http://192.0.2.7")
        for given in ({"description": "a host"}, {}):
            said = self.refused((404, "no_variable"), self.set, "DB_HOST", **given)
            self.assertEqual(str(said), "acme has no variable DB_HOST in dev")

    def test_what_breaks_a_rule_is_refused_with_its_sentence_and_nothing_is_written(self):
        self.set("DB_HOST", "one")
        for given, says in (
                ({"name": "3DB"}, NAME.format("3DB")),
                ({"name": None}, NAME.format("null")),
                ({"environment": "Dev"}, ENVIRONMENT.format("Dev")),
                ({"environment": None}, ENVIRONMENT.format("null")),
                ({"value": "x" * 13_204}, "the value of DB_HOST has 13,204 bytes, and 12,288 are "
                                          "the most"),
                ({"value": 5432}, "the value of DB_HOST is no text"),
                ({"description": "one\ntwo"}, DESCRIPTION),
                ({"name": "3DB", "environment": "Dev", "value": 5, "description": 5},
                 NAME.format("3DB"))):
            given = {"name": "DB_HOST", "value": "two", "revision": 1, **given}
            with self.subTest(given=str(given)[:80]):
                said = self.refused((400, "bad_variable"), self.set, **given)
                self.assertEqual((str(said), said.more), (says, {}))

    def test_a_revision_is_a_whole_number(self):
        """A `True` is the number 1 to Python, and 1.0 is equal to it."""
        self.set("DB_HOST", "one")
        for revision in (None, True, 1.0, "1", [1]):
            for action, *given in ((self.set, "DB_HOST", "two", "dev", revision),
                                   (self.set, "DB_HOST", "one", "dev", revision),
                                   (self.variables.remove, "acme", "dev", "DB_HOST", "page",
                                    revision)):
                said = self.refused((400, "bad_variable"), action, *given)
                self.assertEqual(str(said), "revision is the whole number that the list gives for "
                                            "the variable, or 0 for one that is not there")

    def test_a_change_that_fails_leaves_no_line_and_a_line_that_fails_undoes_the_change(self):
        self.set("DB_HOST", "one")
        before = self.rows()
        remove = self.variables.remove
        for writes, action, *given in (
                ("INTO variables", self.set, "DB_HOST", "two", "dev", 1),
                ("INTO variables", self.set, "API_URL", "x"),
                ("DELETE FROM variables", remove, "acme", "dev", "DB_HOST", "page", 1)):
            for failing in ("INTO changes", writes, "COMMIT"):
                broken = Failing(self.store._connection, failing)
                with self.subTest(given=given, failing=failing), \
                        mock.patch.object(self.store, "_connection", broken):
                    with self.assertRaisesRegex(sqlite3.OperationalError, failing):
                        action(*given)
                self.assertEqual(self.rows(), before)
        self.assertEqual(self.set("DB_HOST", "two", revision=1), "changed", "none the worse")

    def test_a_variable_is_of_a_job_that_the_records_have(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.set("DB_HOST", "one", job="nowhere")
        self.assertEqual(self.rows(), [[], []])


class OneSpelling(VariablesCase):
    """Two names of one job that differ in capitals alone are one name to Windows."""

    SAYS = "{} differs from {} in {} by its capitals alone, and Windows takes the two for one"

    def test_two_names_that_differ_in_capitals_alone_are_refused_across_environments(self):
        self.set("DB_HOST", "one")
        for name in ("db_host", "Db_Host", "DB_HOSt"):
            for environment in ("dev", "default", "prod"):
                said = self.refused((400, "bad_variable"), self.set, name, "two", environment)
                self.assertEqual(str(said), self.SAYS.format(name, "DB_HOST", "dev"))
        for environment in ("default", "prod"):
            self.assertEqual(self.set("DB_HOST", "two", environment), "added", "the same name")
        for name in ("DB_HOST_", "_DB_HOST", "DBXPORT", "DB_PORT", "DBXHOST"):
            self.assertEqual(self.set(name, "x"), "added", "`_` stands for itself")

    def test_the_other_spelling_is_free_once_no_environment_has_the_first(self):
        for environment in ("dev", "prod"):
            self.set("DB_HOST", "one", environment)
        self.variables.remove("acme", "dev", "DB_HOST", "page", 1)
        said = self.refused((400, "bad_variable"), self.set, "db_host", "two")
        self.assertEqual(str(said), self.SAYS.format("db_host", "DB_HOST", "prod"))
        self.variables.remove("acme", "prod", "DB_HOST", "page", 2)
        self.assertEqual(self.set("db_host", "two"), "added")

    WRITES = """if True:
        import sys
        from jobos.server import changes, store
        from jobos.server.refused import Refused

        def say(words):
            print(words, flush=True)

        def begins(statement):
            if statement.startswith("BEGIN"):
                say("begins")

        def waiting(*given):
            say("in the middle")
            sys.stdin.readline()
            return made(*given)

        kept, made = store.Store(sys.argv[1]), changes.made
        kept._connection.set_trace_callback(begins)
        if sys.argv[3:]:
            changes.made = waiting
        say("open")
        sys.stdin.readline()
        try:
            say(kept.variables.set("acme", "dev", sys.argv[2], "command", 0, value="x"))
        except Refused as refused:
            say(refused)
        kept.close()
        """
    """A process that opens the records and, once it is told to, sets a variable. It says when its
    transaction begins. With a third argument it stops in the middle of it until it is told to go
    on."""

    def writer(self, *given):
        process = subprocess.Popen(
            [sys.executable, "-B", "-c", self.WRITES, str(self.path), *given], cwd=ROOT,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        for close in (process.wait, process.stdout.close, process.stdin.close):
            self.addCleanup(close)
        self.hears(process, "open")
        return process

    def hears(self, process, words):
        self.assertEqual(process.stdout.readline(), words + "\n")

    @staticmethod
    def go_on(process):
        process.stdin.write("\n")
        process.stdin.flush()

    def test_two_processes_that_write_at_the_same_moment_keep_one_spelling(self):
        """The first is in the middle of its transaction when the second begins its own. By then the
        second has asked whatever it asks before that."""
        first, second = self.writer("DB_HOST", "waits"), self.writer("db_host")
        self.go_on(first)
        self.hears(first, "begins")
        self.hears(first, "in the middle")
        self.go_on(second)
        self.hears(second, "begins")
        self.go_on(first)
        self.hears(first, "added")
        self.hears(second, self.SAYS.format("db_host", "DB_HOST", "dev"))
        self.assertEqual((first.wait(60), second.wait(60)), (0, 0))
        self.assertEqual(self.names(), [("default", []), ("dev", ["DB_HOST"])])


@unittest.skipIf(files.WINDOWS, "Windows has no modes of files")
class ClosedToOtherAccounts(VariablesCase):
    """What the other accounts of the computer may do with the directory of the records, the main
    file, and the log and its index beside it."""

    CLOSED = [0o700, 0o600, 0o600, 0o600]

    def setUp(self):
        super().setUp()
        self.held = [self.path.parent, self.path, *(Path(f"{self.path}{end}")
                                                    for end in ("-wal", "-shm"))]

    def rights(self):
        return [stat.S_IMODE(os.stat(path).st_mode) for path in self.held]

    def open_up(self, directory=0o755, file=0o644):
        for path in self.held:
            os.chmod(path, directory if path.is_dir() else file)

    def import_one(self, name, value, **more):
        return self.variables.take("acme", "dev", [{"line": 1, "name": name, "value": value}],
                                   "command", {name: self.revision(name)}, **more)

    def test_the_files_are_closed_to_other_accounts_before_the_first_value(self):
        """And before every later one, since they can have been opened up again."""
        seen = []
        self.store._connection.set_trace_callback(
            lambda statement: "the-value" in statement and seen.append(self.rights()))
        for change in (lambda: self.set("DB_HOST", "the-value-1"),
                       lambda: self.set("DB_HOST", "the-value-2", revision=1),
                       lambda: self.import_one("QUERY", "the-value-3"),
                       lambda: self.import_one("QUERY", "the-value-4")):
            self.open_up()
            change()
            self.assertTrue(seen, "a value was written")
            self.assertEqual([rights for rights in seen if rights != self.CLOSED], [])
            seen.clear()
            self.assertEqual(self.rights(), self.CLOSED)

    def test_the_two_files_that_sqlite_makes_anew_have_the_rights_of_the_main_one(self):
        self.open_up()
        self.set("DB_HOST", "one")
        self.store.close()
        for path in self.held[2:]:
            path.unlink(missing_ok=True)
        self.addCleanup(os.umask, os.umask(0))
        store = self.opened()
        self.assertEqual(self.rights(), self.CLOSED)
        self.assertEqual(store.variables.value("acme", "dev", "DB_HOST"), ("one", 1))

    def test_a_directory_that_was_open_is_told_once(self):
        for number, (directory, told) in enumerate((
                (0o700, False), (0o755, True), (0o700, False), (0o710, True), (0o702, True))):
            self.open_up(directory)
            self.set("DB_HOST", str(number), revision=self.revision("DB_HOST"))
            self.assertEqual(self.rights(), self.CLOSED)
            self.assertIs(self.variables.narrowed(), told, oct(directory))
            self.assertIs(self.variables.narrowed(), False, "once")

    def test_what_writes_no_value_leaves_the_rights_as_they_are(self):
        self.set("DB_HOST", "one")
        self.open_up()
        self.assertEqual(self.set("DB_HOST", "one", revision=1), "same")
        self.assertEqual(self.import_one("DB_HOST", "two", dry=True)["changed"], ["DB_HOST"])
        self.refused((409, "changed_since"), self.set, "DB_HOST", "two")
        self.assertEqual(self.rights(), [0o755, 0o644, 0o644, 0o644])
        self.assertIs(self.variables.narrowed(), False)

    def test_no_value_is_written_where_the_files_cannot_be_closed_but_one_is_removed_there(self):
        """The records can be another account's, and there are disks that keep no rights of files:
        some refuse to change them, and some do as if they had."""
        self.set("DB_HOST", "one")
        for closes, says in (
                (mock.Mock(side_effect=PermissionError(errno.EPERM, "Not permitted", "/x")),
                 "/x cannot be used: Not permitted"),
                (mock.Mock(), f"{self.path.parent} cannot be used: other accounts of this computer "
                              "can use it too, and the disk keeps no rights of files")):
            self.open_up()
            before = self.rows()
            with mock.patch.object(os, "chmod", closes):
                for change in (lambda: self.set("DB_HOST", "two", revision=1),
                               lambda: self.set("QUERY", "x"),
                               lambda: self.import_one("DB_HOST", "two")):
                    with self.assertRaises(PermissionError) as caught:
                        change()
                    self.assertEqual(paths.refused(caught.exception), says)
                    self.assertEqual(self.rows(), before)
            self.assertIs(self.variables.narrowed(), False)
        with mock.patch.object(os, "chmod", closes):
            self.variables.remove("acme", "dev", "DB_HOST", "page", 1)
        self.assertEqual(self.names(), [("default", [])])

    def test_records_without_a_log_are_closed_too(self):
        self.store._connection.execute("PRAGMA journal_mode = DELETE")
        self.held = self.held[:2]
        self.open_up()
        self.set("DB_HOST", "one")
        self.assertEqual(self.rights(), self.CLOSED[:2])

    def test_on_windows_nothing_is_changed_and_nothing_is_told(self):
        self.open_up()
        with mock.patch.object(files, "WINDOWS", True):
            self.set("DB_HOST", "one")
        self.assertEqual(self.rights(), [0o755, 0o644, 0o644, 0o644])
        self.assertIs(self.variables.narrowed(), False)


class OlderRecords(VariablesCase):
    def test_records_that_an_older_jobos_wrote_get_the_table_when_they_are_opened(self):
        """Without a step of their form: an older JobOS opens them afterward as before."""
        self.store.close()
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            raw.execute("DROP TABLE variables")
            raw.commit()
            held = list(raw.iterdump())
        self.assertFalse([line for line in held if "TABLE variables" in line])
        self.variables = self.opened().variables
        self.assertEqual(self.names(), [("default", [])])
        self.assertEqual(self.set("DB_HOST", "one"), "added")
        with contextlib.closing(sqlite3.connect(self.path)) as raw:
            now = list(raw.iterdump())
        self.assertEqual([line for line in held if line not in now], [])

    def test_records_that_have_the_table_are_opened_again_with_what_it_holds(self):
        self.set("DB_HOST", VALUE, description="a host")
        before = self.rows()
        self.store.close()
        self.assertEqual(self.opened().variables.asked("acme", "dev"), {"DB_HOST": VALUE})
        self.assertEqual(self.rows(), before)


if __name__ == "__main__":
    unittest.main()
