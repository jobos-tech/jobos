"""The requests for the variables of a job, asked of a real listener as the page and a program of
the owner ask. The rules are those of `jobos.server.variables`, which `tests.test_variables`
holds."""

import contextlib
import http.client
import json
import os
import sqlite3
import unittest
from unittest import mock

from jobos import files
from jobos.server import changes, page, variables
from tests import test_server_tasks_api as served
from tests.test_page_changes import PageCase
from tests.test_repairs9_server_records import numbered
from tests.test_server_tasks import Failing
from tests.test_variables import DESCRIPTION, ENVIRONMENT, NAME, VALUE

VARIABLES = "/v1/owner/jobs/acme/variables"


class RequestCase(PageCase):
    """The two who may ask: a browser that is signed in to the page, and a program that has the
    owner token."""

    def setUp(self):
        super().setUp()
        self.page = {"token": self.key, "headers": self.own}
        self.program = {"token": served.OWNER}
        self.ways = {"page": self.page, "program": self.program}
        self.variables = self.store.variables

    def set(self, name="DB_HOST", value=None, environment="dev", revision=0, by=None, **more):
        """One request that changes a variable. Returns `(status, answer)`."""
        body = {"environment": environment, "name": name, "revision": revision, **more}
        if value is not None:
            body["value"] = value
        return self.ask("POST", VARIABLES, body, **(by or self.page))

    def value(self, name="DB_HOST", environment="dev", **by):
        return self.ask("POST", f"{VARIABLES}/value", {"environment": environment, "name": name},
                        **(by or self.page))

    def remove(self, name="DB_HOST", environment="dev", revision=0, by=None):
        return self.ask("POST", f"{VARIABLES}/remove", {
            "environment": environment, "name": name, "revision": revision}, **(by or self.page))

    def rows(self):
        """What the two tables hold."""
        with contextlib.closing(sqlite3.connect(self.store.path)) as raw:
            return [raw.execute(f"SELECT * FROM {table}").fetchall()
                    for table in ("variables", "changes")]


class TheFourRequests(RequestCase):
    def test_a_variable_is_added_read_changed_and_removed_by_the_page_and_by_a_program(self):
        for number, (way, by) in enumerate(self.ways.items()):
            first = 4 * number + 1
            shown = {"name": "QUERY", "description": "what it asks", "empty": False,
                     "changed_at": self.clock.now, "revision": first}
            default = {"name": "default", "variables": []}
            with self.subTest(way=way):
                self.assertEqual(self.set("QUERY", VALUE, by=by, description="what it asks"), (
                    201, {"outcome": "added", "narrowed": False,
                          "environments": [default, {"name": "dev", "variables": [shown]}]}))
                self.assertEqual(self.ask("GET", VARIABLES, **by), (200, {
                    "environments": [default, {"name": "dev", "variables": [shown]}],
                    "unsettled": False}))
                self.assertEqual(self.value("QUERY", **by),
                                 (200, {"value": VALUE, "revision": first}))
                shown.update(empty=True, revision=first + 1)
                self.assertEqual(self.set("QUERY", "", revision=first, by=by), (200, {
                    "outcome": "changed", "narrowed": False,
                    "environments": [default, {"name": "dev", "variables": [shown]}]}))
                shown.update(description="", revision=first + 2)
                changed = {"narrowed": False,
                           "environments": [default, {"name": "dev", "variables": [shown]}]}
                for outcome in ("changed", "same"):     # sent twice, as after a lost answer
                    self.assertEqual(self.set("QUERY", revision=first + 1, by=by, description=""),
                                     (200, {"outcome": outcome, **changed}))
                self.assertEqual(self.value("QUERY", **by),
                                 (200, {"value": "", "revision": first + 2}))
                self.assertEqual(self.remove("QUERY", revision=first + 2, by=by),
                                 (200, {"environments": [default]}))
                self.assertEqual([(line["way"], line["what"], line["name"])
                                  for line in self.store.changes.listed("acme", 4)], [
                    (way, "variable_removed", "dev/QUERY"), (way, "variable_changed", "dev/QUERY"),
                    (way, "variable_changed", "dev/QUERY"), (way, "variable_added", "dev/QUERY")])

    def test_a_read_only_key_gets_the_names_and_no_value(self):
        self.set("QUERY", "the-value", description="what it asks")
        key = self.looking()
        status, answer = self.ask("GET", VARIABLES, token=key)
        self.assertEqual((status, answer), self.ask("GET", VARIABLES))
        self.assertEqual([one["name"] for one in answer["environments"][1]["variables"]],
                         ["QUERY"])
        self.assertNotIn("the-value", json.dumps(answer))
        before = self.rows()
        for ask in (self.value, lambda **by: self.set("QUERY", "x", revision=1, by=by),
                    lambda **by: self.remove("QUERY", revision=1, by=by)):
            status, answer = ask(token=key, headers=self.own)
            self.assertEqual((status, answer["error"]), (403, "read_only"))
            self.assertNotIn("the-value", json.dumps(answer))
        self.assertEqual(self.rows(), before)

    def test_a_value_is_given_to_the_servers_own_page_alone(self):
        self.set("QUERY", "the-value")
        for headers in ({}, {"Origin": "http://example.com"}, {"Origin": "null"}):
            status, answer = self.value("QUERY", token=self.key, headers=headers)
            self.assertEqual((status, answer["error"]), (403, "other_origin"))

    def test_a_value_of_12_KiB_of_control_characters_fits_into_the_request(self):
        """Each takes six characters of JSON, and each sign of this description twelve."""
        value, description = "\x01" * 12_288, "\U0001f511" * 500
        for environment, by in (("dev", self.page), ("prod", self.program)):
            status, answer = self.set("QUERY", value, environment, by=by, description=description)
            self.assertEqual((status, answer.get("outcome")), (201, "added"), answer.get("error"))
            self.assertEqual(self.value("QUERY", environment, **by)[1]["value"], value)

    def test_a_change_has_a_body_of_96_KiB_at_the_most_and_the_two_others_have_64(self):
        body = {"environment": "dev", "name": "QUERY", "revision": 0}
        for way, by in self.ways.items():
            for what, keys, most in (("", {"value": "x"}, 96), ("/remove", {}, 64),
                                     ("/value", {}, 64)):
                asked = {key: body[key] for key in body if (key, what) != ("revision", "/value")}
                exact = served.padded({**asked, **keys}, most * 1024)
                with self.subTest(way=way, what=what):
                    status, answer = self.ask("POST", VARIABLES + what, exact, **by)
                    self.assertNotEqual(status, 413)
                    self.assertEqual(self.ask("POST", VARIABLES + what, exact + b" ", **by), (413, {
                        "error": "too_large", "message": f"this request is at most {most} KiB"}))

    def test_the_answer_with_a_value_is_to_be_kept_by_nobody_whoever_asks(self):
        self.set("QUERY", "the-value")
        for name, by in (("QUERY", self.page), ("QUERY", self.program), ("OTHER", self.program)):
            connection = http.client.HTTPConnection(*self.server.server_address[:2], timeout=30)
            self.addCleanup(connection.close)
            connection.request("POST", f"{VARIABLES}/value", json.dumps(
                {"environment": "dev", "name": name}),
                {"Authorization": "Bearer " + by["token"], **by.get("headers", {})})
            response = connection.getresponse()
            response.read()
            self.assertEqual(response.status, 200 if name == "QUERY" else 404)
            self.assertEqual({header: response.getheader(header) for header in page.HEADERS},
                             page.HEADERS)

    def test_nobody_else_is_answered_and_no_other_address_or_method_is_one_of_these(self):
        self.set("QUERY", "the-value")
        for what in ("", "/remove", "/value"):
            for token in (None, "wrong", self.laptop_token):
                self.refused((401, "unauthorized"), "POST", VARIABLES + what, {}, token=token)
            self.refused((403, "owner_is_local"), "POST", VARIABLES + what, {},
                         headers={"X-Forwarded-For": "192.0.2.7"})
        for method, path in (("GET", "/remove"), ("GET", "/value"), ("PUT", ""), ("PUT", "/value"),
                             ("POST", "/"), ("POST", "/values"), ("POST", "/value/QUERY"),
                             ("GET", "/QUERY")):
            self.refused((404, "not_found"), method, VARIABLES + path, None)
            self.refused((403, "page_reads"), method, VARIABLES + path, None, **self.page)

    def test_a_job_has_its_own_and_one_that_is_not_there_has_none(self):
        self.set("QUERY", "the-value")
        for job in ("globex", "nowhere"):
            address = f"/v1/owner/jobs/{job}/variables"
            asked = {"environment": "dev", "name": "QUERY"}
            for by in self.ways.values():
                status, answer = self.ask("GET", address, **by)
                self.assertEqual((status, answer.get("environments", answer.get("error"))),
                                 (200, [{"name": "default", "variables": []}])
                                 if job == "globex" else (404, "no_job"))
                for what, more, word in (("/value", {}, "no_environment"),
                                         ("/remove", {"revision": 1}, "no_variable")):
                    status, answer = self.ask("POST", address + what, {**asked, **more}, **by)
                    self.assertEqual((status, answer["error"]),
                                     (404, word if job == "globex" else "no_job"))
        self.refused((404, "no_job"), "POST", "/v1/owner/jobs/nowhere/variables",
                     {**asked, "value": "x", "revision": 0})

    @unittest.skipIf(files.WINDOWS, "Windows has no modes of files")
    def test_a_directory_that_was_open_is_told_with_the_first_value(self):
        os.chmod(self.root, 0o755)
        self.assertIs(self.set("DB_HOST", "one")[1]["narrowed"], True)
        self.assertIs(self.set("DB_NAME", "two")[1]["narrowed"], False)

    @unittest.skipIf(files.WINDOWS, "Windows has no modes of files")
    def test_a_disk_that_cannot_be_closed_gets_no_value_and_the_log_says_why(self):
        os.chmod(self.root, 0o755)
        with mock.patch.object(os, "chmod"), self.assertLogs("jobos.server", "ERROR") as logged:
            for by in self.ways.values():
                self.assertEqual(self.set("DB_HOST", "the-value", by=by), (507, {
                    "error": "storage", "message": "the server could not store this"}))
        self.assertEqual(self.rows()[0], [])
        for line in logged.output:
            self.assertIn("other accounts of this computer can use it too", line)
            self.assertNotIn("the-value", line)

    def test_a_log_that_could_not_be_emptied_is_told_with_the_list(self):
        self.set("DB_HOST", "one")
        with contextlib.closing(sqlite3.connect(self.store.path, isolation_level=None)) as reader, \
                mock.patch.object(variables, "SETTLE_SECONDS", 0.01):
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM jobs").fetchall()
            self.assertEqual(self.set("DB_HOST", "two", revision=1)[1]["outcome"], "changed")
            self.assertIs(self.ask("GET", VARIABLES)[1]["unsettled"], True)
        self.set("DB_HOST", "three", revision=2)
        self.assertIs(self.ask("GET", VARIABLES)[1]["unsettled"], False)


class WhatIsRefused(RequestCase):
    def said(self, ask, *given, **more):
        """What this is refused with, which is the same for the page and for a program, and changes
        nothing."""
        before, answers = self.rows(), []
        for by in self.ways.values():
            answers.append(ask(*given, by=by, **more))
        self.assertEqual(self.rows(), before)
        self.assertEqual(answers[0], answers[1])
        return answers[0]

    def test_each_refusal_has_its_status_its_word_and_its_sentence(self):
        self.set("DB_HOST", "one")
        self.set("DB_HOST", "two", revision=1)
        tls = "TLS_" + "KEY"
        for given, says in (
                ({"name": "3DB"}, NAME.format("3DB")),
                ({"name": "db_host"}, "db_host differs from DB_HOST in dev by its capitals alone, "
                                      "and Windows takes the two for one"),
                ({"environment": "Dev"}, ENVIRONMENT.format("Dev")),
                ({"name": tls, "value": "x" * 13_204},
                 f"the value of {tls} has 13,204 bytes, and 12,288 are the most"),
                ({"name": tls, "value": "a\0b"},
                 f"the value of {tls} holds a NUL character, which no environment can hold"),
                ({"description": "one\ntwo"}, DESCRIPTION),
                ({"description": "x" * 501}, DESCRIPTION),
                ({"revision": "2"}, "revision is the whole number that the list gives for the "
                                    "variable, or 0 for one that is not there")):
            with self.subTest(given=str(given)[:60]):
                self.assertEqual(self.said(self.set, **{"value": "three", **given}),
                                 (400, {"error": "bad_variable", "message": says}))
        for ask in (self.set, self.remove):
            more = {"value": "three"} if ask == self.set else {}
            for revision in (0, 1, 3):
                self.assertEqual(self.said(ask, revision=revision, **more), (409, {
                    "error": "changed_since", "revision": 2, "message": (
                        "dev/DB_HOST has another value by now than the one that you were shown")}))
        one = lambda name, environment, by: self.value(name, environment, **by)     # noqa: E731
        for ask, name, environment, word, says in (
                (one, "DB_NAME", "dev", "no_variable", "acme has no variable DB_NAME in dev"),
                (one, "DB_HOST", "default", "no_variable",
                 "acme has no variable DB_HOST in default"),
                (one, "DB_HOST", "prdo", "no_environment",
                 "acme has no environment prdo; it has default and dev"),
                (self.remove, "DB_NAME", "dev", "no_variable",
                 "acme has no variable DB_NAME in dev"),
                (self.remove, "DB_HOST", "prdo", "no_variable",
                 "acme has no variable DB_HOST in prdo")):
            self.assertEqual(self.said(ask, name=name, environment=environment),
                             (404, {"error": word, "message": says}))
        self.assertEqual(self.said(self.set, "DB_NAME", description="of what"), (
            404, {"error": "no_variable", "message": "acme has no variable DB_NAME in dev"}))

    def test_what_is_left_out_is_missed(self):
        for what, body, says in (
                ("", {}, NAME.format("null")),
                ("", {"name": "DB_HOST"}, ENVIRONMENT.format("null")),
                ("", {"name": "DB_HOST", "environment": "dev", "value": "x"},
                 "revision is the whole number that the list gives for the variable, or 0 for one "
                 "that is not there"),
                ("/remove", {"name": "DB_HOST", "environment": "dev"},
                 "revision is the whole number that the list gives for the variable, or 0 for one "
                 "that is not there"),
                ("/value", {}, "acme has no environment null; it has default")):
            for by in self.ways.values():
                self.assertEqual(self.ask("POST", VARIABLES + what, body, **by)[1]["message"], says)

    def test_a_key_that_the_request_does_not_have_is_named_and_what_it_holds_is_not(self):
        for what, keys in (("", "environment, name, value, description, revision"),
                           ("/remove", "environment, name, revision"),
                           ("/value", "environment, name")):
            body = {key: "x" for key in keys.split(", ")} | {"values": "the-value", "note": 1}
            before = self.rows()
            self.assertEqual(self.ask("POST", VARIABLES + what, body, **self.program), (400, {
                "error": "bad_request",
                "message": f"this request takes {keys} and not: note, values"}))
            self.assertEqual(self.ask("POST", VARIABLES + what, body, **self.page), (403, {
                "error": "page_sends",
                "message": f"from the page this request takes {keys} and not: note, values"}))
            self.assertEqual(self.rows(), before)


class NoValueAnywhereElse(RequestCase):
    """A value is sent through every request, also with each fault that a request can meet, and
    looked for in everything that was answered, logged and written down of a change."""

    HELD = "the-value-that-is-looked-for"

    BODIES = (
        # What is taken, and then what breaks each rule.
        {}, {"description": "a host"}, {"revision": 0}, {"revision": 10 ** 30},
        {"revision": HELD}, {"name": "3DB"}, {"name": "db_host"}, {"environment": "Dev"},
        {"value": HELD * 1000}, {"value": HELD + "\0"}, {"value": HELD + "\ud83d"},
        {"value": [HELD]}, {"value": {"a": HELD}}, {"description": "one\ntwo"},
        {"descripton": HELD}, {HELD[:3]: HELD})

    def setUp(self):
        self.answers = []
        super().setUp()
        self.variables.set("acme", "dev", "DB_HOST", "command", 0, value=f"{self.HELD}, the first")

    def ask(self, method, path, body=None, **more):
        status, answer = super().ask(method, path, body, **more)
        if path.startswith("/v1/owner/jobs/"):
            self.answers.append((status, path, json.dumps(answer, ensure_ascii=False)))
        return status, answer

    def present(self):
        """The revision of the variable, asked of the file so that this meets no fault."""
        with contextlib.closing(sqlite3.connect(self.store.path)) as raw:
            row = raw.execute("SELECT revision FROM variables WHERE name = 'DB_HOST'").fetchone()
        return row[0] if row else 0

    def everything(self):
        """Every request, with each of the bodies."""
        for by in self.ways.values():
            for given in self.BODIES:
                body = {"environment": "dev", "name": "DB_HOST", "value": f"{self.HELD}, another",
                        "revision": self.present(), **given}
                for what in ("", "/remove"):
                    self.ask("POST", VARIABLES + what, body, **by)
                    self.ask("POST", VARIABLES + what, {
                        key: value for key, value in body.items()
                        if key in ("environment", "name", "revision")}, **by)
                self.ask("POST", f"{VARIABLES}/value", body, **by)
            self.ask("POST", VARIABLES, json.dumps(body).encode()[:-1], **by)
            self.ask("GET", VARIABLES, **by)
            self.ask("GET", "/v1/owner/jobs/acme/changes", **by)

    def faults(self):
        """What fails in the middle of a request: the disk at each kind of statement, a disk that is
        full, as SQLite says it, the closing of the files, and the code itself."""
        for text in ("BEGIN", "FROM variables", "INTO variables", "INTO changes", "COMMIT",
                     "wal_checkpoint", "meta"):
            yield mock.patch.object(self.store, "_connection",
                                    Failing(self.store._connection, text))
        yield mock.patch.object(changes, "made", side_effect=numbered(
            "SQLITE_FULL", "database or disk is full"))
        yield mock.patch.object(changes, "made", side_effect=KeyError("a fault"))
        yield mock.patch.object(variables.Variables, "_close_to_others",
                                side_effect=PermissionError(1, "Not permitted", "/x"))
        yield mock.patch.object(variables.Variables, "_renew", side_effect=ValueError("a fault"))

    def test_the_list_the_record_of_changes_the_log_and_every_refusal_hold_no_value(self):
        with self.assertLogs("jobos", "DEBUG") as logged:
            self.everything()
            for fault in self.faults():
                with fault:
                    self.everything()
        statuses = {status for status, _, _ in self.answers}
        self.assertLessEqual({200, 201, 400, 403, 404, 409, 500, 507}, statuses)
        for status, path, answer in self.answers:
            self.assertNotIn(self.HELD, answer, (status, path))
        self.assertGreater(len(logged.output), 50)
        self.assertNotIn(self.HELD, "\n".join(logged.output))
        self.assertNotIn(self.HELD, str(self.rows()[1]))
        self.assertGreater(len(self.rows()[1]), 5)

    def test_a_value_that_is_asked_for_is_in_its_answer_alone(self):
        """So the search above finds one where there is one."""
        for by in self.ways.values():
            self.assertEqual(self.value(**by)[1]["value"], f"{self.HELD}, the first")
        self.assertEqual([self.HELD in answer for *_, answer in self.answers], [True, True])


if __name__ == "__main__":
    unittest.main()
