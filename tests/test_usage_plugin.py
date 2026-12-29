"""What the Hermes plugin leaves of each request that the agent makes to a model: the line, with
what the request was for, how it ended and the numbers of its tokens, and the file that the line
is written to beside the server's state file.

What a hook is given here is what Hermes Agent 1.1.2 gave it when a stock Hermes asked a model
through OpenAI's API: the keywords and their types are written down from that, and the values are
examples. The texts `ASKED`, `SAID` and `REFUSED` stand where a request, an answer and an error
have their words, and nothing of them may reach a line.
"""

import errno
import importlib.util
import json
import math
import os
import re
import shutil
import stat
import sys
import tempfile
import threading
import time
import types
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest import mock

from jobos.hermes_plugin import evening, usage

LOG = "jobos.hermes_plugin.usage"
CANNOT = "JobOS cannot count the requests of this agent"
WAIT = usage.WAIT
"""The module's logger, the beginning of its one warning, and the time for which a hook waits."""

ASKED = "Which supplier wrote about the harbor on Tuesday?"
SAID = "The supplier asked for the signed contract before the weekend."
REFUSED = "Incorrect key provided: example-0000. Look for the right one in the settings."
WORDS = ("supplier", "harbor", "Tuesday", "contract", "weekend", "Incorrect", "provided",
         "example-0000", "settings", "AuthenticationError", "NotFoundError", "RateLimitError",
         "APITimeoutError", "BadRequestError")
"""What may be in no line: words of the three texts, and the names of the errors' classes."""

CHAT = "20260312_101500_1f2e3d"
TURN = "turn-" + "0123456789abcdef" * 9 + "0"
"""An identifier of a chat as Hermes makes one, and one of a turn, which has 150 characters."""

FORMS = {"id": "[0-9a-f]{32}", "job": "[a-z0-9][a-z0-9-]{0,62}", "what": "[a-z_]{1,40}",
         "task": "[A-Za-z0-9_.:-]{0,60}", "chat": "[A-Za-z0-9_.:-]{0,100}",
         "provider": "[ -~]{0,100}", "model": "[ -~]{0,100}"}
ENDED = ("answered", "sign_in", "limit", "model", "time", "rejected", "error")
COUNTS = ("new", "cached", "written", "output")
"""The keys of a line whose value is a text, each with its form; the words for how a request
ended; and the four counts. With `at` these are the thirteen keys that the server takes in."""

USAGE = {"input_tokens": 3, "cache_read_tokens": 2130, "cache_write_tokens": 183,
         "output_tokens": 26, "reasoning_tokens": 0, "prompt_tokens": 2316, "total_tokens": 2342,
         "request_count": 1, "cache_reported": True, "cache_write_reported": True,
         "prompt_reported": True, "cache_write_by_ttl": (("5m", 183),)}
"""The `usage` of an answered request. `prompt_tokens` is the whole input: what is new, what was
read from the provider's cache and what was written there."""

NO_CACHE = USAGE | {"input_tokens": 412, "cache_read_tokens": 0, "cache_write_tokens": 0,
                    "prompt_tokens": 412, "total_tokens": 438, "cache_reported": False,
                    "cache_write_reported": False, "cache_write_by_ttl": ()}
"""The `usage` of a side request whose provider said nothing of its cache: Hermes gives 0."""


def answered(**other) -> dict:
    """What `post_api_request` is given for a request of a chat that was answered."""
    return {"session_id": CHAT, "task_id": CHAT, "turn_id": TURN, "api_request_id": "req-1a2b3c",
            "platform": "cli", "provider": "openai-api", "model": "gpt-6.2-sol",
            "response_model": "gpt-6.2-sol", "api_mode": "codex_responses",
            "base_url": "https://api.openai.com/v1", "api_call_count": 2, "api_duration": 1.84,
            "started_at": 1773310500.11, "ended_at": 1773310501.95,
            "first_chunk_at": 1773310501.2, "finish_reason": "stop", "message_count": 4,
            "context_length": 400000, "assistant_content_chars": len(SAID),
            "assistant_tool_call_count": 0, "moa_references": None,
            "telemetry_schema_version": "1",
            "assistant_message": types.SimpleNamespace(
                content=SAID, finish_reason="stop", provider_data=None, reasoning=None,
                reasoning_promotion_veto=False, tool_calls=None, usage=None),
            "response": {"assistant_message": {"content": SAID, "role": "assistant",
                                               "tool_calls": []},
                         "finish_reason": "stop", "model": "gpt-6.2-sol",
                         "upstream_provider": None, "usage": dict(USAGE)},
            "usage": dict(USAGE)} | other


def failed(status=401, kind="AuthenticationError", **other) -> dict:
    """What `api_request_error` is given for a request that the provider refused."""
    return {"session_id": CHAT, "task_id": CHAT, "turn_id": TURN, "api_request_id": "req-1a2b3c",
            "platform": "cli", "provider": "openai-api", "model": "gpt-6.2-sol",
            "api_mode": "codex_responses", "base_url": "https://api.openai.com/v1",
            "api_call_count": 1, "api_duration": 0.31, "started_at": 1773310500.11,
            "ended_at": 1773310500.42, "status_code": status, "retry_count": 0,
            "max_retries": 3, "retryable": False, "reason": "auth",
            "error": {"type": kind, "message": REFUSED},
            "request": {"method": "POST",
                        "body": {"model": "gpt-6.2-sol", "instructions": ASKED, "store": False,
                                 "input": [{"role": "user", "content": ASKED}], "tools": []}},
            "telemetry_schema_version": "1"} | other


def beside(task="vision", kind=None, **other) -> dict:
    """What `post_auxiliary_call` is given for one attempt of a side request: one that was
    answered, or with `kind`, the name of an error's class, one that failed."""
    given = {"aux_task": task, "session_id": CHAT, "task_id": CHAT, "turn_id": TURN,
             "api_request_id": "aux-4d5e6f", "platform": "cli", "provider": "openai-api",
             "model": "gpt-6.2-sol", "api_mode": "codex_responses",
             "base_url": "https://api.openai.com/v1", "api_call_count": 1, "retry_count": 0,
             "api_duration": 2.4, "started_at": 1773310502.0, "ended_at": 1773310504.4,
             "message_count": 2, "streaming": False, "telemetry_schema_version": "1"}
    if kind is None:
        return given | {
            "error": None, "error_type": None, "outcome": "success", "error_class": "none",
            "finish_reason": "stop", "response_model": "gpt-6.2-sol",
            "assistant_content_chars": len(SAID), "assistant_tool_call_count": 0,
            "response": {"assistant_message": {"content": SAID, "role": "assistant",
                                               "tool_calls": []},
                         "finish_reason": "stop", "model": "gpt-6.2-sol", "usage": None},
            "usage": dict(NO_CACHE)} | other
    return given | {"error": f"{kind}: {REFUSED}", "error_type": kind, "outcome": "failed",
                    "error_class": "bad_request", "finish_reason": None, "response_model": None,
                    "assistant_content_chars": 0, "assistant_tool_call_count": 0,
                    "response": None, "usage": None} | other


GIVEN = {"post_api_request": answered, "api_request_error": failed,
         "post_auxiliary_call": beside}
"""The three hooks that Hermes calls for a request, each with what it is given."""


@dataclass(frozen=True)
class Run:
    """A run of a cron job as Hermes Agent 1.1.2 describes it to a plugin that asks."""

    job_id: str = "0123456789ab"
    job_name: str = evening.NAME
    execution_id: str = "0123456789abcdef0123456789abcdef"
    source: str = "builtin"
    scheduled_instant: str | None = "2026-03-12T18:30:00+00:00"
    started_at: str | None = "2026-03-12T18:30:02+00:00"
    profile: str = "default"


class Raises:
    """An object whose every attribute raises, with words that may reach no line."""

    def __getattribute__(self, name):
        raise RuntimeError(REFUSED)


OTHER = (None, 7, -7, 7.5, True, b"bytes", "", ASKED, [ASKED], {"type": ASKED}, (SAID,),
         float("nan"), 10 ** 400, object(), Raises())
"""What a keyword can hold in the place of what Hermes gives it."""


def asked(run) -> types.SimpleNamespace:
    """What the plugin asks of Hermes's context about the run that executes: `run`, or what the
    callable `run` does."""
    return types.SimpleNamespace(
        current_cron_execution=run if callable(run) else lambda: run)


class Case(unittest.TestCase):
    def assertInForm(self, line: dict) -> None:
        """Hold a line against what the server takes in: these keys and no others, each in its
        form, in 2,048 bytes."""
        self.assertEqual(sorted(line), sorted([*FORMS, "at", "ended", *COUNTS]))
        for key, form in FORMS.items():
            self.assertIs(type(line[key]), str, key)
            self.assertIsNotNone(re.fullmatch(form, line[key]), (key, line[key]))
        self.assertIs(type(line["at"]), float)
        self.assertTrue(math.isfinite(line["at"]))
        self.assertIn(line["ended"], ENDED)
        for key in COUNTS:
            if line[key] is not None:
                self.assertIs(type(line[key]), int, key)
                self.assertTrue(0 <= line[key] <= 10 ** 12, (key, line[key]))
        self.assertLessEqual(len(json.dumps(line).encode()), 2048)

    def assertNoWord(self, written: str) -> None:
        for word in WORDS:
            self.assertNotIn(word, written)


class Forms(Case):
    def test_a_text_of_another_form_is_written_as_the_empty_text(self):
        for key, keyword, longest in (("chat", "session_id", 100), ("provider", "provider", 100),
                                      ("model", "model", 100), ("task", "aux_task", 60)):
            for good in ("a", "A-z_0.9:b", "x" * longest):
                with self.subTest(key=key, good=good):
                    line = usage.line("post_auxiliary_call", beside(**{keyword: good}), "acme",
                                      "chats", usage.text(good, usage.CHAT))
                    self.assertEqual(line[key], good)
            wrong = ["x" * (longest + 1), "caf\u00e9", "line\nbreak", "ends\n", "tab\there", "\x7f",
                     b"bytes", 7, None, ["a"], Raises()]
            if key in ("chat", "task"):
                wrong += ["two words", "who@example.com", "a/b", "a,b", "(a)"]
            for other in wrong:
                with self.subTest(key=key, other=other):
                    given = beside(**{keyword: other})
                    line = usage.line("post_auxiliary_call", given, "acme", "chats",
                                      usage.text(given["session_id"], usage.CHAT))
                    self.assertEqual(line[key], "")
                    self.assertInForm(line)

    def test_a_provider_and_a_model_keep_every_printable_character_of_ascii(self):
        printable = "".join(map(chr, range(32, 127)))
        line = usage.line("post_api_request", answered(provider=printable, model=printable[::-1]),
                          "acme", "chats", CHAT)
        self.assertEqual((line["provider"], line["model"]), (printable, printable[::-1]))
        self.assertInForm(line)

    def test_the_setting_names_the_job_with_quotes_or_without_and_nothing_else_does(self):
        for setting, name in (("acme", "acme"), ("  globex \n", "globex"), ('"007"', "007"),
                              ('"off"', "off"), ("a", "a"), ("a-1", "a-1"), ("x" * 63, "x" * 63),
                              (' "acme" ', "acme")):
            with self.subTest(setting=setting):
                self.assertEqual(usage.job(setting), name)
        for setting in ("", "   ", '"', '""', '""acme""', "Acme", "-acme", "ac me", "acme\nglobex",
                        "x" * 64, "caf\u00e9", '"acme', "acme/..", 7, 7.0, True, None, b"acme",
                        ["acme"], Raises()):
            with self.subTest(setting=setting):
                self.assertEqual(usage.job(setting), "")


class For(Case):
    def test_the_daily_pass_another_run_and_no_run_are_told_apart(self):
        self.assertEqual(evening.NAME, "jobos-evening")
        for run, word in ((None, "chats"), (Run(), "daily_pass"),
                          (Run(source="direct", scheduled_instant=None), "daily_pass"),
                          (Run(job_name="weekly-report"), "scheduled"),
                          (Run(job_name="jobos-evening-2"), "scheduled"),
                          (Run(job_name=""), "scheduled")):
            with self.subTest(run=run):
                self.assertEqual(usage.what(asked(run)), word)

    def test_a_run_that_cannot_be_asked_for_is_a_scheduled_one(self):
        def refuses():
            raise RuntimeError(REFUSED)

        for name, context in (("the question raises", asked(refuses)),
                              ("Hermes has no such question", types.SimpleNamespace()),
                              ("the context raises", Raises()),
                              ("the run has no name", asked({"job_id": "0123456789ab"})),
                              ("the run raises", asked(Raises())),
                              ("the name raises", asked(types.SimpleNamespace(job_name=Raises()))),
                              ("the name is no text", asked(types.SimpleNamespace(job_name=7)))):
            with self.subTest(name):
                self.assertEqual(usage.what(context), "scheduled")


class Ended(Case):
    ROWS = {"sign_in": (401, 403), "limit": (402, 429), "model": (404,), "time": (408, 504),
            "rejected": (400, 413, 422)}
    """The rows of the table by which a failure has its word, by the status of the refusal."""

    def test_each_status_and_each_error_has_its_word(self):
        for word, statuses in self.ROWS.items():
            for status in statuses:
                with self.subTest(status=status):
                    self.assertEqual(usage.ended(status, "APIStatusError"), word)
                    self.assertEqual(usage.ended(status, None), word)
        # The source's own table has no status beside these, and no other word.
        self.assertEqual(sorted(usage.STATUS), sorted(sum(self.ROWS.values(), ())))
        self.assertEqual({*usage.STATUS.values(), usage.ANSWERED, usage.FAILED}, set(ENDED))
        for kind in ("APITimeoutError", "ReadTimeout", "Timeout", "ConnectTimeoutError"):
            for status in (None, 500, 0, "408", True, Raises()):
                with self.subTest(kind=kind, status=status):
                    self.assertEqual(usage.ended(status, kind), "time")
        for status, kind in ((None, None), (None, "APIConnectionError"), (500, "ServerError"),
                             (503, None), (200, None), (None, "timeout"), (None, "TimeOut"),
                             ("401", "AuthenticationError"), (401.0, None), (True, None),
                             (None, 7), (None, Raises()), (Raises(), Raises()), (None, b"Timeout"),
                             (-1, None), (4010, None)):
            with self.subTest(status=status, kind=kind):
                self.assertEqual(usage.ended(status, kind), "error")
        # A status with a word of its own keeps it, whatever the class is called.
        self.assertEqual(usage.ended(401, "APITimeoutError"), "sign_in")

    def test_the_hook_says_whether_a_request_was_answered(self):
        for hook, given, word in (
                ("post_api_request", answered(), "answered"),
                ("post_api_request", {}, "answered"),
                ("api_request_error", failed(), "sign_in"),
                ("api_request_error", failed(404, "NotFoundError"), "model"),
                ("api_request_error", failed(429, "RateLimitError"), "limit"),
                ("api_request_error", failed(None, "APITimeoutError"), "time"),
                ("api_request_error", failed(None, "InvalidAPIResponse"), "error"),
                ("api_request_error", failed("rate_limit_exceeded", "InvalidAPIResponse"),
                 "error"),
                ("api_request_error", {}, "error"),
                ("api_request_error", failed(error=None), "sign_in"),
                ("api_request_error", failed(None, error=REFUSED), "error"),
                ("api_request_error", failed(None, error=Raises()), "error"),
                ("post_auxiliary_call", beside(), "answered"),
                ("post_auxiliary_call", {}, "answered"),
                ("post_auxiliary_call", beside(kind="BadRequestError"), "error"),
                ("post_auxiliary_call", beside(kind="APITimeoutError"), "time"),
                ("post_auxiliary_call", beside(kind="NotFoundError", status_code=404), "model"),
                ("post_auxiliary_call", beside(error=f"CancelledError: {REFUSED}"), "error"),
                ("post_auxiliary_call", beside(error_type="CancelledError"), "error"),
                ("post_auxiliary_call", beside(error_type="ReadTimeout"), "time")):
            with self.subTest(hook=hook, given=sorted(given)[:3], word=word):
                line = usage.line(hook, given, "acme", "chats", CHAT)
                self.assertEqual(line["ended"], word)
                self.assertInForm(line)
                self.assertNoWord(json.dumps(line))


class Counts(Case):
    def test_a_count_that_is_missing_is_null_and_the_others_are_kept(self):
        whole = {"new": 3, "cached": 2130, "written": 183, "output": 26}
        self.assertEqual(usage.counts(USAGE), whole)
        self.assertEqual(usage.counts(types.SimpleNamespace(**USAGE)), whole)
        self.assertEqual(usage.counts(types.MappingProxyType(USAGE)), whole)
        self.assertEqual(usage.counts(NO_CACHE),
                         {"new": 412, "cached": 0, "written": 0, "output": 26})
        for count, name in (("new", "input_tokens"), ("cached", "cache_read_tokens"),
                            ("written", "cache_write_tokens"), ("output", "output_tokens")):
            for other in ("absent", -1, True, False, 7.0, "7", None, [7], Raises()):
                for form in (dict, lambda given: types.SimpleNamespace(**given)):
                    with self.subTest(count=count, other=other, form=form):
                        given = dict(USAGE)
                        if other == "absent":
                            del given[name]
                        else:
                            given[name] = other
                        self.assertEqual(usage.counts(form(given)), whole | {count: None})
        nothing = dict.fromkeys(COUNTS)
        for given in (None, {}, [], "usage", 7, object(), Raises(), {"usage": USAGE}):
            with self.subTest(given=given):
                self.assertEqual(usage.counts(given), nothing)

    def test_the_first_of_a_counts_names_that_has_a_whole_number_counts(self):
        self.assertEqual(usage.NAMES, {
            "new": ("input_tokens",),
            "cached": ("cache_read_tokens", "cache_read_input_tokens", "cached_tokens"),
            "written": ("cache_write_tokens", "cache_creation_input_tokens"),
            "output": ("output_tokens", "completion_tokens")})
        for count, names in usage.NAMES.items():
            for place, name in enumerate(names):
                with self.subTest(count=count, name=name):
                    # Alone, each name gives its count and no other.
                    self.assertEqual(usage.counts({name: 41 + place}),
                                     dict.fromkeys(COUNTS) | {count: 41 + place})
                    # An earlier name wins, unless what it holds is no whole number from 0 on.
                    rest = {later: 900 + at for at, later in enumerate(names[place + 1:])}
                    self.assertEqual(usage.counts({name: 0} | rest)[count], 0)
                    for other in (-1, True, None, "5", 2.0):
                        expected = 900 if rest else None
                        self.assertEqual(usage.counts({name: other} | rest)[count], expected)
        # Hermes's `prompt_tokens` holds the cached and the written input as well: it is no
        # name of the new input, also where nothing else is given.
        self.assertEqual(usage.counts({"prompt_tokens": 2316, "total_tokens": 2342}),
                         dict.fromkeys(COUNTS))

    def test_a_count_beyond_what_the_server_takes_is_left_out(self):
        self.assertEqual(usage.MOST, 10 ** 12)
        for count, names in usage.NAMES.items():
            with self.subTest(count=count):
                self.assertEqual(usage.counts({names[0]: 10 ** 12})[count], 10 ** 12)
                self.assertIsNone(usage.counts({names[0]: 10 ** 12 + 1})[count])
                self.assertIsNone(usage.counts({names[0]: 10 ** 400})[count])


class Line(Case):
    def test_a_line_has_the_thirteen_keys_in_their_forms(self):
        before = round(time.time(), 2) - 0.01
        line = usage.line("post_api_request", answered(), "acme", "chats", CHAT)
        self.assertInForm(line)
        self.assertEqual(len(line), 13)
        self.assertEqual({key: line[key] for key in line if key not in ("id", "at")},
                         {"job": "acme", "what": "chats", "task": "", "chat": CHAT,
                          "provider": "openai-api", "model": "gpt-6.2-sol", "ended": "answered",
                          "new": 3, "cached": 2130, "written": 183, "output": 26})
        # The time is this computer's, in seconds since 1970 to the hundredth.
        self.assertTrue(before <= line["at"] <= time.time() + 0.01, line["at"])
        self.assertEqual(line["at"], round(line["at"], 2))
        # Every line has an identifier of its own.
        others = {usage.line("post_api_request", answered(), "acme", "chats", CHAT)["id"]
                  for _ in range(200)}
        self.assertEqual(len(others | {line["id"]}), 201)

    def test_a_line_holds_no_word_of_the_request_the_answer_or_the_error(self):
        for hook, given in (("post_api_request", answered()),
                            ("api_request_error", failed()),
                            ("api_request_error", failed(404, "NotFoundError")),
                            ("post_auxiliary_call", beside()),
                            ("post_auxiliary_call", beside(kind="BadRequestError"))):
            with self.subTest(hook=hook):
                # The stand-in does hold the words, where Hermes has them.
                self.assertTrue(any(word in repr(given) for word in WORDS))
                line = usage.line(hook, given, "acme", "daily_pass", CHAT)
                self.assertInForm(line)
                self.assertNoWord(json.dumps(line))
                self.assertNoWord(repr(line))

    def test_an_answered_request_has_its_counts_and_a_failed_one_has_none(self):
        counted = {"new": 3, "cached": 2130, "written": 183, "output": 26}
        for hook, given, counts in (
                ("post_api_request", answered(), counted),
                ("post_api_request", answered(usage=None), dict.fromkeys(COUNTS)),
                ("post_api_request", answered(usage={"output_tokens": 5}),
                 dict.fromkeys(COUNTS) | {"output": 5}),
                # A failed request took no tokens that anybody counts, whatever it is given.
                ("api_request_error", failed(usage=dict(USAGE)), dict.fromkeys(COUNTS)),
                ("post_auxiliary_call", beside(),
                 {"new": 412, "cached": 0, "written": 0, "output": 26}),
                # An answer that Hermes hands on as a stream has no counts yet.
                ("post_auxiliary_call", beside(streaming=True, usage=None, response=None),
                 dict.fromkeys(COUNTS)),
                ("post_auxiliary_call", beside(kind="BadRequestError", usage=dict(USAGE)),
                 dict.fromkeys(COUNTS))):
            with self.subTest(hook=hook, given=sorted(given)[:2]):
                line = usage.line(hook, given, "acme", "chats", CHAT)
                self.assertEqual({key: line[key] for key in COUNTS}, counts)

    def test_a_side_request_has_the_name_that_hermes_gives_it_and_no_other_request_has_one(self):
        for task in ("vision", "title_generation", "compression", "prompt_suggestion",
                     "approval", "moa_aggregator", "plugin_side_question", "a.b:c-d_e"):
            with self.subTest(task=task):
                line = usage.line("post_auxiliary_call", beside(task), "acme", "chats", CHAT)
                self.assertEqual((line["task"], line["ended"]), (task, "answered"))
        for hook in ("post_api_request", "api_request_error"):
            with self.subTest(hook=hook):
                line = usage.line(hook, GIVEN[hook](aux_task="vision"), "acme", "chats", CHAT)
                self.assertEqual(line["task"], "")

    def test_what_it_was_for_and_the_chat_are_what_the_caller_tells(self):
        for word in ("chats", "daily_pass", "scheduled"):
            for chat in (CHAT, "", "local-" + "0f" * 32):
                with self.subTest(word=word, chat=chat):
                    line = usage.line("post_api_request", answered(), "globex", word, chat)
                    self.assertEqual((line["job"], line["what"], line["chat"]),
                                     ("globex", word, chat))
                    self.assertInForm(line)

    def test_a_request_whose_job_cannot_be_told_has_no_line(self):
        for hook, given in GIVEN.items():
            with self.subTest(hook=hook):
                self.assertIsNone(usage.line(hook, given(), "", "chats", CHAT))
                self.assertIsNone(usage.line(hook, given(), usage.job('"Acme Ltd"'), "chats",
                                             CHAT))

    def test_a_hook_that_is_given_nothing_or_something_else_still_has_a_line_in_its_form(self):
        for hook, given in GIVEN.items():
            whole = given()
            with self.subTest(hook=hook, given="nothing"):
                line = usage.line(hook, {}, "acme", "chats", "")
                self.assertInForm(line)
                self.assertEqual([line[key] for key in ("task", "provider", "model", *COUNTS)],
                                 ["", "", "", None, None, None, None])
            for keyword in whole:
                for other in OTHER:
                    with self.subTest(hook=hook, keyword=keyword, other=other):
                        line = usage.line(hook, whole | {keyword: other}, "acme", "chats", CHAT)
                        self.assertInForm(line)
                        if keyword not in ("provider", "model"):
                            # Those two are names, and a name can be any printable text.
                            self.assertNoWord(json.dumps(line))
            with self.subTest(hook=hook, given="every keyword raises"):
                line = usage.line(hook, dict.fromkeys(whole, Raises()), "acme", "chats", CHAT)
                self.assertInForm(line)
                # An error that is anything at all says that the request failed.
                self.assertEqual(line["ended"], "answered" if hook == "post_api_request"
                                 else "error")

    def test_the_longest_line_that_the_forms_allow_is_well_within_the_servers_bound(self):
        printable = "~" * 100
        given = beside("t" * 60, provider=printable, model=printable,
                       usage=dict.fromkeys(sum(usage.NAMES.values(), ()), 10 ** 12))
        line = usage.line("post_auxiliary_call", given, "j" * 63, "daily_pass", "c" * 100)
        self.assertInForm(line)
        self.assertEqual([len(str(line[key])) for key in ("job", "task", "chat", "provider")],
                         [63, 60, 100, 100])
        self.assertLess(len(json.dumps(line).encode()), 1024)


class Os:
    """The module `os` with some of its functions replaced, for the module under test alone."""

    def __init__(self, **replaced):
        self.__dict__.update(replaced)

    def __getattr__(self, name):
        return getattr(os, name)


def forgotten() -> None:
    """End the plugin's thread and have the process keep nothing of the counting, as a process
    that has just begun."""
    held = vars(sys).pop(usage.KEPT, None)
    thread = getattr(held, "thread", None)
    if thread is not None and thread.is_alive():
        held.lines.put(None, timeout=10)
        thread.join(10)
        if thread.is_alive():
            raise AssertionError("the thread of the plugin did not end")


def again() -> types.ModuleType:
    """The module as a new one of its own. Hermes Agent 1.1.2 loads a plugin again in a process
    that runs on, and each load is a new module."""
    spec = importlib.util.spec_from_file_location("jobos.hermes_plugin.usage_again",
                                                  usage.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Disk(Case):
    """Beside a server's state file in a temporary directory.

    A hook waits here for as long as the thread takes, so that no test is ahead of the thread.
    The tests of the wait itself set the time that the module has.
    """

    def setUp(self):
        forgotten()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(forgotten)
        self.state = Path(tmp.name, "state")
        self.state.mkdir()
        self.usage = self.state / "usage"
        self.directory = usage.place(str(self.state / "server.json"))
        self.replaced(usage, "WAIT", 30)

    def replaced(self, where, name: str, by) -> None:
        patch = mock.patch.object(where, name, by)
        patch.start()
        self.addCleanup(patch.stop)

    def made(self, **other) -> dict:
        return usage.line("post_api_request", answered(**other), "acme", "chats", CHAT)

    def leave(self, number: int = 1) -> list:
        """Have this many lines written, and return them."""
        lines = [self.made() for _ in range(number)]
        for line in lines:
            self.assertIsNone(usage.hand(self.directory, line))
        return lines

    def names(self) -> list:
        return sorted(os.listdir(self.usage))

    def lines(self) -> list:
        return [json.loads(path.read_bytes()) for path in sorted(self.usage.glob("*.json"))]

    def sizes(self) -> dict:
        """The files of the directory whose size is a number, each with that number."""
        return {path.name: path.stat().st_size for path in self.usage.iterdir()
                if not path.suffix}

    def hanging(self) -> tuple:
        """Have the disk hang where the thread writes a line: the event that says that the
        thread is there, and the one that lets it go on."""
        there, on, write = threading.Event(), threading.Event(), usage._line

        def hangs(*given):
            there.set()
            on.wait(60)
            write(*given)

        self.replaced(usage, "_line", hangs)
        self.addCleanup(on.set)
        return there, on

    def drained(self) -> None:
        """Wait until the thread has taken everything that waited for it."""
        ends = time.monotonic() + 30
        while not usage.kept().lines.empty():
            self.assertLess(time.monotonic(), ends, "the thread did not take what waited")
            time.sleep(0.01)


class Writing(Disk):
    def test_a_line_is_one_whole_file_named_by_its_identifier_and_waiting_counts_it(self):
        [made] = self.leave()
        name = made["id"] + ".json"
        self.assertEqual(self.names(), [name, "waiting"])
        written = (self.usage / name).read_bytes()
        self.assertEqual(json.loads(written), made)
        self.assertEqual(written, written.decode("ascii").strip().encode())
        self.assertNotIn(b"\n", written)
        self.assertLessEqual(len(written), 2048)
        self.assertEqual(self.sizes(), {"waiting": 1})
        more = self.leave(4)
        self.assertEqual(self.sizes(), {"waiting": 5})
        self.assertEqual(sorted(line["id"] for line in self.lines()),
                         sorted(line["id"] for line in [made, *more]))
        self.assertEqual(self.names(), sorted([*(line["id"] + ".json" for line in [made, *more]),
                                               "waiting"]))

    def test_a_line_is_written_under_another_name_and_then_moved_into_place(self):
        seen = []

        def replace(source, target):
            seen.append((os.path.basename(source), os.path.basename(target),
                         Path(source).read_bytes(), sorted(os.listdir(self.usage))))
            os.replace(source, target)

        made = self.made()
        with mock.patch.object(usage, "os", Os(replace=replace)):
            usage.hand(self.directory, made)
        [(source, target, data, there)] = seen
        self.assertEqual((source, target, there),
                         (made["id"] + ".tmp", made["id"] + ".json", [made["id"] + ".tmp"]))
        self.assertEqual(json.loads(data), made)
        self.assertEqual(self.names(), [made["id"] + ".json", "waiting"])

    def test_a_line_that_cannot_be_moved_leaves_nothing_of_it_behind_and_is_counted(self):
        def refuses(source, target):
            raise PermissionError(errno.EACCES, REFUSED)

        with self.assertLogs(LOG, "WARNING"), mock.patch.object(usage, "os", Os(replace=refuses)):
            self.leave(2)
        self.assertEqual((self.names(), self.sizes()), (["dropped"], {"dropped": 2}))

    @unittest.skipUnless(os.name == "posix", "a file has no mode of this kind on this system")
    def test_the_directory_and_its_files_are_made_for_this_account_alone(self):
        self.addCleanup(os.umask, os.umask(0))      # so that the modes are the module's own
        modes = []

        def replace(source, target):
            modes.append(stat.S_IMODE(os.stat(source).st_mode))
            os.replace(source, target)

        with mock.patch.object(usage, "os", Os(replace=replace)):
            self.leave()
        usage.hand(self.directory, None)
        with mock.patch.object(usage, "BOUND", 1):
            self.leave()
        self.assertEqual(stat.S_IMODE(self.usage.stat().st_mode), 0o700)
        self.assertEqual(modes, [0o600])
        self.assertEqual(sorted(self.sizes()), ["dropped", "unattributed", "waiting"])
        for path in self.usage.iterdir():
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, path.name)

    @unittest.skipUnless(os.name == "posix", "a file has no mode of this kind on this system")
    def test_a_directory_that_is_there_is_left_as_it_is(self):
        self.usage.mkdir(mode=0o750)
        self.usage.chmod(0o750)
        self.leave(2)
        self.assertEqual(stat.S_IMODE(self.usage.stat().st_mode), 0o750)
        self.assertEqual(self.sizes(), {"waiting": 2})

    def test_a_state_directory_that_is_gone_is_not_made_again(self):
        self.leave()
        shutil.rmtree(self.state)
        with self.assertLogs(LOG, "DEBUG") as logged:
            self.leave(3)
            self.assertIsNone(usage.hand(self.directory, None))
        self.assertFalse(self.state.exists())
        [record] = logged.records
        self.assertEqual(record.levelname, "WARNING")
        self.assertIn(CANNOT, record.getMessage())
        self.assertIn("(FileNotFoundError)", record.getMessage())
        self.assertNotIn(str(self.state), record.getMessage())
        # Where the directory is there again, what was not written is counted with the next line.
        self.state.mkdir()
        self.leave()
        self.assertEqual(self.sizes(), {"waiting": 1, "dropped": 3, "unattributed": 1})
        self.assertEqual(len(self.lines()), 1)

    def test_the_place_of_the_lines_is_usage_beside_the_state_file_that_the_setting_names(self):
        self.assertEqual(Path(self.directory), self.usage)
        self.assertEqual(os.path.basename(self.directory), "usage")
        for setting in ("", "server.json", "state/server.json", "./server.json", None, 7, True,
                        os.fsencode(self.state / "server.json"), self.state / "server.json",
                        [str(self.state / "server.json")], Raises()):
            with self.subTest(setting=setting):
                self.assertEqual(usage.place(setting), "")

    def test_beside_a_stopped_server_the_lines_end_at_their_bound_and_the_rest_is_counted(self):
        self.assertEqual(usage.BOUND, 5000)
        self.usage.mkdir()
        (self.usage / "waiting").write_bytes(b"." * 4998)
        with self.assertNoLogs(LOG, "WARNING"):       # the bound is no fault
            self.leave(5)
            self.assertEqual(len(self.lines()), 2)
            self.assertEqual(self.sizes(), {"waiting": 5000, "dropped": 3})
            # The server has taken a line in and set the size: one more line has room.
            os.truncate(self.usage / "waiting", 4999)
            self.leave(2)
        self.assertEqual(len(self.lines()), 3)
        self.assertEqual(self.sizes(), {"waiting": 5000, "dropped": 4})
        self.assertEqual([name for name in self.names() if name.endswith(".tmp")], [])

    def test_a_line_longer_than_the_server_takes_is_not_written_and_is_counted(self):
        self.assertEqual(usage.LONGEST, 2048)
        first, second = self.made(), self.made()
        with mock.patch.object(usage, "LONGEST",
                               len(json.dumps(first, separators=(",", ":"))) - 1):
            usage.hand(self.directory, first)
        self.assertEqual((self.lines(), self.sizes()), ([], {"dropped": 1}))
        with mock.patch.object(usage, "LONGEST", len(json.dumps(second, separators=(",", ":")))):
            usage.hand(self.directory, second)
        self.assertEqual((self.lines(), self.sizes()), ([second], {"dropped": 1, "waiting": 1}))
        self.assertEqual(len((self.usage / (second["id"] + ".json")).read_bytes()),
                         len(json.dumps(second, separators=(",", ":"))))

    def test_a_request_of_no_job_leaves_no_line_and_is_counted(self):
        self.assertIsNone(usage.hand(self.directory, None))
        self.assertIsNone(usage.hand(
            self.directory, usage.line("post_api_request", answered(), "", "chats", CHAT)))
        self.assertEqual((self.names(), self.sizes()), (["unattributed"], {"unattributed": 2}))

    def test_a_hook_waits_until_the_thread_has_written_its_line(self):
        there, on = self.hanging()
        hook = threading.Thread(target=usage.hand, args=(self.directory, self.made()))
        hook.start()
        self.addCleanup(hook.join, 10)
        self.assertTrue(there.wait(10))
        hook.join(0.3)
        self.assertTrue(hook.is_alive(), "the hook was back before its line was written")
        self.assertEqual(self.lines(), [])
        on.set()
        hook.join(10)
        self.assertFalse(hook.is_alive())
        self.assertEqual(len(self.lines()), 1)

    def test_a_hook_is_back_as_soon_as_its_line_is_written(self):
        with mock.patch.object(usage, "WAIT", 5):
            began = time.monotonic()
            self.leave(3)
            took = time.monotonic() - began
        self.assertLess(took, 4)
        self.assertEqual(len(self.lines()), 3)

    def test_a_slow_disk_holds_a_chat_up_for_a_fifth_of_a_second_at_most(self):
        self.assertEqual(WAIT, 0.2)
        there, on = self.hanging()
        took = []

        def hook():
            began = time.monotonic()
            usage.hand(self.directory, self.made())
            took.append(time.monotonic() - began)

        with mock.patch.object(usage, "WAIT", WAIT):
            chat = threading.Thread(target=hook)
            chat.start()
            self.addCleanup(chat.join, 10)
            chat.join(5)
            self.assertFalse(chat.is_alive(), "the hook went on waiting for the disk")
        self.assertTrue(there.is_set())
        self.assertGreaterEqual(took[0], 0.19)
        self.assertEqual(self.lines(), [])
        # Once the disk goes on, the line is written after all.
        on.set()
        self.leave()
        self.assertEqual((len(self.lines()), self.sizes()), (2, {"waiting": 2}))

    def test_the_hundred_and_first_line_that_waits_is_not_written_and_is_counted(self):
        self.assertEqual(usage.WAITING, 100)
        there, on = self.hanging()
        with mock.patch.object(usage, "WAIT", 0.001):
            self.leave()                    # the thread has this one, and hangs
            self.assertTrue(there.wait(10))
            self.leave(100)                 # these wait for the thread
            hook = threading.Thread(target=usage.hand, args=(self.directory, self.made()))
            hook.start()
            hook.join(10)
            self.assertFalse(hook.is_alive(), "the hook waited for room")
            self.assertIsNone(usage.hand(self.directory, None))
            self.assertIsNone(usage.hand(self.directory, None))
        self.assertEqual(self.names(), [])
        on.set()
        self.drained()
        self.leave()
        self.assertEqual(len(self.lines()), 102)
        self.assertEqual(self.sizes(), {"waiting": 102, "dropped": 1, "unattributed": 2})

    def test_a_full_disk_leaves_the_chat_as_it_was_and_the_number_is_written_later(self):
        def full(path, flags, mode=0o777):
            raise OSError(errno.ENOSPC, REFUSED)

        with self.assertLogs(LOG, "DEBUG") as logged:
            with mock.patch.object(usage, "os", Os(open=full)):
                self.leave(3)
                self.assertIsNone(usage.hand(self.directory, None))
                self.assertIsNone(usage.hand(self.directory, None))
        self.assertEqual(self.names(), [])
        [record] = logged.records
        self.assertIn(CANNOT, record.getMessage())
        self.assertIn("(OSError)", record.getMessage())
        self.assertNoWord(record.getMessage())
        self.leave()
        self.assertEqual(len(self.lines()), 1)
        self.assertEqual(self.sizes(), {"waiting": 1, "dropped": 3, "unattributed": 2})

    def test_a_line_that_cannot_be_written_is_counted_at_once_where_the_count_can_be(self):
        def refuses(*given):
            raise OSError(errno.EIO, REFUSED)

        with self.assertLogs(LOG, "WARNING"), mock.patch.object(usage, "_line", refuses):
            self.leave(2)
            self.assertEqual((self.names(), self.sizes()), (["dropped"], {"dropped": 2}))

    def test_what_is_owed_is_written_as_far_as_the_disk_takes_it(self):
        add = usage._add

        def full(path, flags, mode=0o777):
            raise OSError(errno.ENOSPC, REFUSED)

        with self.assertLogs(LOG, "WARNING"), mock.patch.object(usage, "os", Os(open=full)):
            self.leave(3)
        with mock.patch.object(usage, "_add", lambda directory, name, number:
                               add(directory, name, 1)):
            self.leave()
            self.assertEqual(self.sizes(), {"waiting": 1, "dropped": 1})
            self.leave()
            self.assertEqual(self.sizes(), {"waiting": 2, "dropped": 2})
        self.leave(2)
        self.assertEqual(self.sizes(), {"waiting": 4, "dropped": 3})

    def test_a_line_whose_count_cannot_be_written_is_a_line_all_the_same(self):
        add = usage._add

        def refuses(directory, name, number):
            if name == "waiting":
                raise OSError(errno.EACCES, REFUSED)
            return add(directory, name, number)

        with self.assertNoLogs(LOG, "WARNING"), mock.patch.object(usage, "_add", refuses):
            self.leave(2)
        self.assertEqual((len(self.lines()), self.sizes()), (2, {}))
        # What `waiting` missed is not made up for: the server sets its size at each look.
        self.assertEqual(usage.kept().owed, {})
        self.leave()
        self.assertEqual((len(self.lines()), self.sizes()), (3, {"waiting": 1}))

    @unittest.skipUnless(hasattr(os, "O_NOFOLLOW") and hasattr(os, "symlink"),
                         "this system cannot refuse to follow a link")
    def test_no_link_in_the_directory_is_followed(self):
        self.usage.mkdir()
        elsewhere = self.state / "elsewhere"
        elsewhere.write_bytes(b"x" * 6000)
        for name in ("waiting", "dropped", "unattributed"):
            os.symlink(elsewhere, self.usage / name)
        made = self.made()
        os.symlink(elsewhere, self.usage / (made["id"] + ".tmp"))
        with self.assertLogs(LOG, "WARNING"):
            usage.hand(self.directory, made)        # its name is taken by a link
        # The link's own size is not the bound, whatever the file behind it holds.
        [written] = self.leave()
        usage.hand(self.directory, None)
        with mock.patch.object(usage, "BOUND", 0):
            self.leave()
        self.assertEqual(elsewhere.read_bytes(), b"x" * 6000)
        self.assertEqual(self.lines(), [written])
        self.assertEqual(self.names(), sorted([written["id"] + ".json", "dropped",
                                               "unattributed", "waiting"]))
        self.assertTrue(all((self.usage / name).is_symlink() for name in self.sizes()))

    def test_the_log_names_the_class_of_an_error_and_not_its_text(self):
        def refuses(path, mode=0o777):
            raise PermissionError(errno.EACCES, REFUSED, path)

        with self.assertLogs("jobos.hermes_plugin", "DEBUG") as logged:
            with mock.patch.object(usage, "os", Os(mkdir=refuses)):
                self.leave(3)
                self.assertIsNone(usage.hand(self.directory, None))
        [record] = logged.records       # one warning for a process, whatever comes after
        self.assertEqual((record.name, record.levelname), (LOG, "WARNING"))
        self.assertTrue(record.getMessage().startswith(CANNOT + ": "), record.getMessage())
        self.assertIn("(PermissionError)", record.getMessage())
        self.assertNoWord(record.getMessage())
        self.assertNotIn(str(self.state), record.getMessage())
        self.assertIsNone(record.exc_info)
        self.assertEqual(record.args, ())

    def test_an_error_that_nobody_foresaw_does_not_end_the_thread(self):
        def breaks(*given):
            raise RuntimeError(REFUSED)

        with self.assertLogs("jobos.hermes_plugin", "DEBUG") as logged:
            with mock.patch.object(usage, "_settle", breaks):
                self.leave(2)
        [record] = logged.records
        self.assertIn(CANNOT, record.getMessage())
        self.assertIn("(RuntimeError)", record.getMessage())
        self.assertNoWord(record.getMessage())
        self.assertIsNone(record.exc_info)
        self.leave()
        self.assertEqual((len(self.lines()), self.sizes()), (1, {"waiting": 1}))

    def test_every_load_of_the_module_in_a_process_has_the_same_thread_and_what_is_kept(self):
        held = usage.kept()
        self.assertIs(usage.kept(), held)
        self.assertIs(getattr(sys, usage.KEPT), held)
        later = again()
        self.assertIsNot(later, usage)
        self.assertIsNot(later.Kept, usage.Kept)
        self.assertIs(later.kept(), held)
        self.leave()
        later.hand(self.directory, later.line("post_api_request", answered(), "acme", "chats",
                                              CHAT))
        self.leave()
        threads = [thread for thread in threading.enumerate() if thread.name == "jobos-usage"]
        self.assertEqual(threads, [held.thread])
        self.assertTrue(held.thread.daemon)
        self.assertEqual((len(self.lines()), self.sizes()), (3, {"waiting": 3}))
        # A process that has kept nothing yet makes it at the first call, also from a later load.
        forgotten()
        self.assertFalse(hasattr(sys, usage.KEPT))
        fresh = later.kept()
        self.assertIsNot(fresh, held)
        self.assertIs(usage.kept(), fresh)

    def test_a_thread_that_has_ended_is_started_again_for_the_next_line(self):
        self.leave()
        held = usage.kept()
        first = held.thread
        held.lines.put(None)
        first.join(10)
        self.assertFalse(first.is_alive())
        with mock.patch.object(usage, "WAIT", 10):
            self.leave()
        self.assertIsNot(held.thread, first)
        self.assertTrue(held.thread.is_alive())
        self.assertEqual((len(self.lines()), self.sizes()), (2, {"waiting": 2}))

    def test_a_thread_that_cannot_be_started_leaves_the_chat_as_it_was_and_is_counted(self):
        class Refused(threading.Thread):
            def start(self):
                raise RuntimeError(REFUSED)

        with mock.patch.object(usage, "threading", Os(Thread=Refused, Event=threading.Event,
                                                      Lock=threading.Lock)):
            self.leave(2)
            self.assertIsNone(usage.hand(self.directory, None))
        self.assertFalse(self.usage.exists())
        self.leave()
        self.assertEqual((len(self.lines()), self.sizes()),
                         (1, {"waiting": 1, "dropped": 2, "unattributed": 1}))

    def test_lines_from_several_threads_at_once_are_all_written_and_counted(self):
        hooks = [threading.Thread(target=self.leave, args=(25,)) for _ in range(8)]
        for hook in hooks:
            hook.start()
        for hook in hooks:
            hook.join(60)
        self.assertEqual([hook.is_alive() for hook in hooks], [False] * 8)
        self.assertEqual(len({line["id"] for line in self.lines()}), 200)
        self.assertEqual(self.sizes(), {"waiting": 200})
        self.assertEqual(len([thread for thread in threading.enumerate()
                              if thread.name == "jobos-usage"]), 1)


if __name__ == "__main__":
    unittest.main()
