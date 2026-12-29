"""What the Hermes plugin leaves of each request that the agent makes to a model: the line, with
what the request was for, how it ended and the numbers of its tokens.

What a hook is given here is what Hermes Agent 1.1.2 gave it when a stock Hermes asked a model
through OpenAI's API: the keywords and their types are written down from that, and the values are
examples. The texts `ASKED`, `SAID` and `REFUSED` stand where a request, an answer and an error
have their words, and nothing of them may reach a line.
"""

import json
import math
import re
import time
import types
import unittest
from dataclasses import dataclass

from jobos.hermes_plugin import evening, usage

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


if __name__ == "__main__":
    unittest.main()
