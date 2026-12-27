"""The variables of a job as a file of lines `NAME=value`: what an import takes of one
(`jobos.server.variables.read` and `Variables.take`), and how one is written (`written`)."""

import re
import sqlite3
import unittest
from unittest import mock

from jobos.server import changes, variables
from jobos.server.refused import Refused
from tests import test_variables
from tests.test_variables import BREAKS, SCRIPTS

MARK = "\ufeff"
"""The byte order mark, as it stands in front of a text."""

NAMES = "a name takes letters, digits and underscores, 128 at the most, and no digit in front"


def entries(text):
    """What is read of a file: the line, the name and the value of each variable."""
    return [(entry["line"], entry["name"], entry["value"]) for entry in variables.read(text)]


def without_quotes(text):
    """What a reader makes of a file that takes quotes away, as most readers do.

    Between single quotation marks every sign stands for itself. Between double ones a backslash
    stands in front of a sign that is meant as it is, and a `$` or a `` ` `` without one would have
    something else put in its place. A value without quotes ends at a blank or a `#`.
    """
    found = {}
    for line in text.removesuffix("\n").split("\n"):
        name, value = line.split("=", 1)
        if value.startswith("'"):
            value, rest = value[1:].split("'", 1)
        elif value.startswith('"'):
            inside, rest = re.fullmatch(r'"((?:[^"\\$`]|\\.)*)"(.*)', value, re.DOTALL).groups()
            value = re.sub(r"\\(.)", r"\1", inside, flags=re.DOTALL)
        else:
            value, rest = re.split(r"[\s#]", value, maxsplit=1)[0], ""
        if rest:
            raise AssertionError(f"{name} has something behind its quotes")
        found[name] = value
    return found


class Reading(unittest.TestCase):
    """What stands in the file, before anything is asked of the records."""

    def refused(self, text):
        with self.assertRaises(Refused) as caught:
            variables.read(text)
        self.assertEqual((caught.exception.status, caught.exception.code), (400, "bad_variable"))
        return str(caught.exception)

    def test_a_value_is_everything_behind_the_first_equals_sign(self):
        for value in ("", "one", " one ", "a=b==", "'one'", '"one"', "one # two", "$HOME", "\\n",
                      "a\tb", SCRIPTS, BREAKS.replace("\n", "").replace("\r", "")):
            self.assertEqual(entries(f"QUERY={value}\nDB_HOST=x"),
                             [(1, "QUERY", value), (2, "DB_HOST", "x")], ascii(value))

    def test_a_byte_order_mark_and_carriage_returns_belong_to_no_value(self):
        for text in ("A=1\nB=2", "A=1\nB=2\n", "A=1\r\nB=2\r\n", "A=1\r\nB=2", "A=1\nB=2\r\n\r\n"):
            for mark in ("", MARK):
                self.assertEqual(entries(mark + text), [(1, "A", "1"), (2, "B", "2")], ascii(text))
        self.assertEqual(entries(f"A={MARK}1\rB=2\r\r\n"), [(1, "A", f"{MARK}1\rB=2\r")],
                         "within a line both belong to the value")

    def test_empty_lines_and_comments_are_passed_over_and_counted(self):
        self.assertEqual(entries("# one\n\nA=1\n  \t \n#B=2\n\r\nC=3 # three\n"),
                         [(3, "A", "1"), (7, "C", "3 # three")])
        for text in ("", "\n", MARK, "# A=1"):
            self.assertEqual(entries(text), [], ascii(text))

    def test_of_a_name_that_comes_twice_the_later_line_counts(self):
        self.assertEqual(entries("A=1\nB=2\nA=3\nb=4"),
                         [(2, "B", "2"), (3, "A", "3"), (4, "b", "4")])

    def test_a_line_that_is_none_of_these_is_named_by_its_number_and_not_shown(self):
        """It can be a line of a key that goes over several lines, whose last one ends with `=`."""
        for line, why in (("hunter", ""), ("export", ""), ("=hunter", NAMES), ("3DB=hunter", NAMES),
                          ("export A=hunter", NAMES), (" A=hunter", NAMES), ("A =hunter", NAMES),
                          (" # hunter", ""), ("A-B=hunter", NAMES), ("hun/ter+x==", NAMES),
                          ("A" * 129 + "=hunter", NAMES), (MARK + "A=hunter", NAMES)):
            with self.subTest(line=line[:20]):
                said = self.refused(f"A=1\n\n{line}\nalso wrong")
                self.assertEqual(said, "line 3 is not NAME=value" + (f": {why}" if why else ""))


class Taking(test_variables.VariablesCase):
    """An import into the environment `dev` of `acme`."""

    def take(self, text, seen=(), environment="dev", way="command", **more):
        return self.variables.take("acme", environment, variables.read(text), way, dict(seen),
                                   **more)

    def told(self, **names):
        """The answer of an import: the names of each kind, none where nothing is said."""
        return {"added": [], "changed": [], "same": [], "quoted": [], **names}

    def test_an_import_adds_what_is_new_and_leaves_what_is_as_the_file_has_it(self):
        self.set("DB_HOST", "one", description="a host")
        held = self.rows()[0]
        self.assertEqual(self.take("QUERY=a b\nDB_HOST=one\nDB_NAME=\n"),
                         self.told(added=["QUERY", "DB_NAME"], same=["DB_HOST"]))
        self.assertEqual(self.variables.asked("acme", "dev"),
                         {"DB_HOST": "one", "DB_NAME": "", "QUERY": "a b"})
        self.assertEqual(self.lines()[1:], [("command", "variable_added", "dev/QUERY"),
                                            ("command", "variable_added", "dev/DB_NAME")])
        self.assertIn(held[0], self.rows()[0])
        self.assertEqual((self.revision("QUERY"), self.revision("DB_NAME")), (2, 3))

    def test_an_import_with_one_bad_line_writes_nothing_and_names_the_line_and_not_its_text(self):
        self.set("DB_HOST", "one")
        spelled = "{} differs from {} by its capitals alone, and Windows takes the two for one"
        for line, says in (
                ("hunter", " is not NAME=value"),
                (f"TLS=hunter{'x' * 13_198}", ": the value of TLS has 13,204 bytes, and 12,288 are "
                                              "the most"),
                ("TLS=hunter\0", ": the value of TLS holds a NUL character, which no environment "
                                 "can hold"),
                ("TLS=hunter\ud83d", ": the value of TLS holds half of a surrogate pair, which is "
                                     "no text"),
                ("db_host=hunter", ": " + spelled.format("db_host", "DB_HOST in dev")),
                ("query=hunter", ": " + spelled.format("query", "QUERY in line 1")),
                ("DB_HOST=hunter", ": dev/DB_HOST has another value already")):
            for dry in (False, True):
                if dry and line == "DB_HOST=hunter":
                    continue        # which a dry one says in its answer
                with self.subTest(line=line[:16], dry=dry):
                    said = self.refused((409, "changed_since") if "already" in says
                                        else (400, "bad_variable"), self.take,
                                        f"QUERY=1\n\n# {line[:9]}\n{line}\nDB_NAME=2", dry=dry)
                    self.assertEqual(str(said), f"line 4{says}")
                    self.assertEqual(said.more, {"revision": 1} if "already" in says else {})

    def test_a_name_that_another_environment_spells_with_other_capitals_is_refused(self):
        self.set("API_URL", "one", "default")
        said = self.refused((400, "bad_variable"), self.take, "Api_Url=one")
        self.assertEqual(str(said), "line 1: Api_Url differs from API_URL in default by its "
                                    "capitals alone, and Windows takes the two for one")
        self.assertEqual(self.take("API_URL=two")["added"], ["API_URL"])

    def test_an_import_that_would_replace_stops_without_replace_and_a_dry_run_writes_nothing(self):
        self.set("DB_HOST", "one", description="a host")
        self.set("DB_NAME", "two")
        text = "DB_NAME=two\nDB_HOST=three\nQUERY=x\n"
        before = self.rows()
        would = self.told(added=["QUERY"], changed=["DB_HOST"], same=["DB_NAME"])
        for seen in ({}, {"DB_HOST": 1}, {"DB_HOST": 7}):
            self.assertEqual(self.take(text, seen, dry=True), would)
            self.assertEqual(self.rows(), before)
        self.refused((409, "changed_since"), self.take, text)
        self.assertEqual(self.take(text, {"DB_HOST": 1}), would)
        self.assertEqual(self.variables.asked("acme", "dev"),
                         {"DB_HOST": "three", "DB_NAME": "two", "QUERY": "x"})
        self.assertEqual(self.lines()[2:], [("command", "variable_changed", "dev/DB_HOST"),
                                            ("command", "variable_added", "dev/QUERY")])
        [held] = [one for one in self.variables.listed("acme")[1]["variables"]
                  if one["name"] == "DB_HOST"]
        self.assertEqual((held["description"], held["revision"]), ("a host", 3))

    def test_what_was_changed_since_it_was_seen_stops_the_import(self):
        self.set("DB_HOST", "one")
        self.set("DB_HOST", "two", revision=1)
        said = self.refused((409, "changed_since"), self.take, "QUERY=x\nDB_HOST=three",
                            {"DB_HOST": 1})
        self.assertEqual((str(said), said.more), (
            "line 2: dev/DB_HOST has another value by now than the one that you were shown",
            {"revision": 2}))
        self.variables.remove("acme", "dev", "DB_HOST", "page", 2)
        said = self.refused((409, "changed_since"), self.take, "DB_HOST=three", {"DB_HOST": 2})
        self.assertEqual(said.more, {"revision": 0}, "and what was removed is not added")
        self.assertEqual(self.take("DB_HOST=three")["added"], ["DB_HOST"])

    def test_an_import_that_is_made_again_is_the_same_and_leaves_no_further_line(self):
        self.take("DB_HOST=one\nQUERY=x")
        before = self.rows()
        self.assertEqual(self.take("DB_HOST=one\nQUERY=x"), self.told(same=["DB_HOST", "QUERY"]))
        self.assertEqual(self.rows(), before)

    def test_an_import_that_fails_at_its_second_variable_leaves_nothing_of_the_first(self):
        self.set("DB_HOST", "one")
        before, made, names = self.rows(), changes.made, []

        def second_fails(*given):
            names.append(given[-1])
            if len(names) == 2:
                raise sqlite3.OperationalError("disk I/O error")
            return made(*given)

        with mock.patch.object(changes, "made", second_fails), \
                self.assertRaises(sqlite3.OperationalError):
            self.take("DB_HOST=two\nQUERY=x", {"DB_HOST": 1})
        self.assertEqual(names, ["dev/DB_HOST", "dev/QUERY"])
        self.assertEqual(self.rows(), before)

    def test_a_comment_of_a_file_is_in_no_description(self):
        self.take("# hunter one\nDB_HOST=one # hunter two\n#hunter three\nQUERY=x")
        self.assertEqual([one["description"] for one in
                          self.variables.listed("acme")[1]["variables"]], ["", ""])
        self.assertEqual(self.variables.value("acme", "dev", "DB_HOST")[0], "one # hunter two")

    def test_the_names_whose_values_stand_in_quotes_are_told(self):
        self.set("SAME", "'one'")
        text = ('SAME=\'one\'\nDB_HOST="one"\nQUERY=\'a b\'\nA="one\'\nB="\nC=""\nD=x"one"\n'
                'E="one" \nF=`one`\n')
        for dry in (True, False):
            self.assertEqual(self.take(text, dry=dry)["quoted"], ["SAME", "DB_HOST", "QUERY", "C"])
        self.assertEqual(self.variables.value("acme", "dev", "DB_HOST")[0], '"one"')

    def test_an_environment_that_is_not_there_yet_is_made_and_a_bad_name_for_one_refused(self):
        self.assertEqual(self.take("A=1", environment="prod")["added"], ["A"])
        self.assertEqual(self.names(), [("default", []), ("prod", ["A"])])
        for dry in (False, True):
            said = self.refused((400, "bad_variable"), self.take, "A=1", environment="Prod",
                                dry=dry)
            self.assertEqual(str(said), test_variables.ENVIRONMENT.format("Prod"))
        self.take("A=1", environment="dev", dry=True)
        self.assertEqual(self.names(), [("default", []), ("prod", ["A"])], "a dry one makes none")

    def test_entries_that_were_not_read_from_a_file_are_held_to_the_same_rules(self):
        said = self.refused((400, "bad_variable"), self.variables.take, "acme", "dev",
                            [{"line": 1, "name": "3DB", "value": "x"}], "command", {})
        self.assertEqual(str(said), "line 1: " + test_variables.NAME.format("3DB"))


class Writing(unittest.TestCase):
    """What `dotenv` is to write."""

    PLAIN = {"API_URL": "http://192.0.2.7:8760/v1", "EMPTY": "", "ADDRESS": "user@example.com",
             "SIGNS": "aZ09_./:@%+,=-"}

    def test_dotenv_writes_what_all_readers_agree_on_as_it_is(self):
        text, quoted = variables.written(self.PLAIN)
        self.assertEqual((text, quoted), (
            "API_URL=http://192.0.2.7:8760/v1\nEMPTY=\nADDRESS=user@example.com\n"
            "SIGNS=aZ09_./:@%+,=-\n", []))
        self.assertEqual(without_quotes(text), self.PLAIN)
        self.assertEqual(dict(entry[1:] for entry in entries(text)), self.PLAIN)
        self.assertEqual(variables.written({}), ("", []))

    def test_dotenv_quotes_what_readers_disagree_on_and_says_which(self):
        values = {
            "GREETING": "a b", "QUERY": "x#1", "PRICE": "$5", "BACK": "C:\\new\\",
            "QUOTE": 'say "a"',
            "BLANK": " ", "END": "one ", "TAB": "a\tb", "SHELL": "!*?~&|;<>()[]{}^", "TICK": "`a`",
            "SCRIPTS": SCRIPTS, "LETTER": "\u00e9",
            "BREAKS": BREAKS.replace("\n", "").replace("\r", ""),
            "ONE": "'", "BOTH": "it's \"a\" $HOME `b` C:\\new\\", "IN": "'one'", "SLASH": "'\\"}
        text, quoted = variables.written({**self.PLAIN, **values})
        self.assertEqual(quoted, list(values))
        self.assertEqual(without_quotes(text), {**self.PLAIN, **values})
        lines = dict(line.split("=", 1) for line in text.removesuffix("\n").split("\n"))
        self.assertEqual({name for name, value in lines.items() if value.startswith('"')},
                         {"ONE", "BOTH", "IN", "SLASH"}, "double ones where it holds a single one")
        self.assertEqual((lines["GREETING"], lines["BACK"], lines["BOTH"]), (
            "'a b'", "'C:\\new\\'", '"it\'s \\"a\\" \\$HOME \\`b\\` C:\\\\new\\\\"'))

    def test_dotenv_refuses_a_value_of_several_lines_by_its_name(self):
        for value in ("hunter\ntwo", "hunter\r", "\n", "'\r\n"):
            with self.assertRaises(Refused) as caught:
                variables.written({**self.PLAIN, "TLS": value, "MORE": "\n"})
            refusal = caught.exception
            self.assertEqual((refusal.status, refusal.code, str(refusal)), (
                400, "bad_variable", "TLS has several lines, which such a file cannot hold for "
                                     "every reader: use `get` or `run`"))


if __name__ == "__main__":
    unittest.main()
