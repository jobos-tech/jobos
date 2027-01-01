"""What the server answers of what the models of a job's agent took (`jobos.server.usage`): the
sums that `Usage.asked` gives, and `GET /v1/owner/jobs/<job>/usage`, asked of a real listener.

The lines are those of `tests.test_usage_server`, which holds them to what the plugin writes. No
line holds a word of a request or of an answer: the numbers and the names are made up.
"""

import http.client
import json
import os
import threading
import unittest

from jobos import files
from jobos.server import app, usage
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from tests.test_usage_server import COUNTS, DAY, NOW, Records, Running, counted, leave, line


D1 = 1_773_446_400
"""2026-03-14 00:00:00 UTC, the beginning of the day of `NOW`."""

D0, D2 = D1 - DAY, D1 + DAY

NOTHING = dict.fromkeys(COUNTS)
"""The counts of a request that came back without any."""

LIMIT = {"ended": "limit", "said": "the provider's limit was reached"}

OWNER = "the owner's token"


def part(requests=0, new=0, cached=0, output=0, lack=(0, 0, 0)):
    """The sums of one part of a bar. `lack` is how many requests lack a count of new input, of
    cached input and of output."""
    return {"requests": requests, "new": new, "cached": cached, "output": output,
            "missing": dict(zip(("new", "cached", "output"), lack))}


def sums(requests=0, failed=0, new=0, cached=0, output=0, lack=(0, 0, 0)):
    """The sums of requests, as the answer has them for all, for a word and for a model."""
    return {**part(requests, new, cached, output, lack), "failed": failed}


def side(requests, failed=0):
    """How many side requests of one name there were, and how many of them got no answer."""
    return {"requests": requests, "failed": failed}


class Backward:
    """A connection that gives the rows of every question in the reverse order. The records
    promise no order where a question asks for none."""

    def __init__(self, connection):
        self._connection = connection

    def execute(self, *asked):
        return Backward(list(self._connection.execute(*asked))[::-1])

    def fetchall(self):
        return self._connection

    def fetchone(self):
        return self._connection[0]

    def __iter__(self):
        return iter(self._connection)


class Answering(Records):
    """`Usage.asked`: what a question is answered with."""

    def took(self, *lines):
        """Have these lines taken in."""
        self.left(*lines)
        self.assertEqual(self.take(), 0)

    def asked(self, *edges, job="acme"):
        return self.store.usage.asked(job, list(edges or (D0, D1, D2)), self.state)

    def of(self, word, *edges):
        """The entry of one word in the answer."""
        [entry] = [entry for entry in self.asked(*edges)["what"] if entry["what"] == word]
        return entry

    def test_it_has_the_sums_of_the_period_by_what_it_was_for_by_model_and_by_bar(self):
        large = {"provider": "example-api", "model": "example-large-1"}
        small = {"provider": "example-api", "model": "example-small-1"}
        self.took(
            line(at=D1 - 3600, new=100, cached=1000, written=20, output=10),
            line(at=D1 + 60, task="vision", new=200, cached=0, written=0, output=30),
            line(at=D1 + 120.5, what="daily_pass", **small, new=50, cached=500, written=5,
                 output=7),
            line(at=D1 + 180, ended="limit", **NOTHING),
            line(at=D1 + 200, job="globex", new=9999, cached=9999, written=9999, output=9999),
            line(at=D0 - 1, what="scheduled"),      # before the period
            line(at=D2))                            # at its end, which is no part of it
        failure = {"at": D1 + 180, **LIMIT, "number": 1}
        self.assertEqual(self.asked(), {
            "since": D0 - 1, "waiting": 0,
            "unattributed": {"number": 0, "last": None}, "dropped": {"number": 0, "last": None},
            "all": {**sums(4, 1, 375, 1500, 47), "incomplete": 0,
                    "failure": {"what": "chats", **failure},
                    "models": [{**large, **sums(3, 1, 320, 1000, 40)},
                               {**small, **sums(1, 0, 55, 500, 7)}]},
            "what": [
                {"what": "chats", "name": "Your chats",
                 "does": "What you asked in the agent's chats, with what its helpers asked for "
                         "it.",
                 **sums(3, 1, 320, 1000, 40), "tasks": {"vision": side(1)}, "last": D2,
                 "failure": failure, "models": [{**large, **sums(3, 1, 320, 1000, 40)}]},
                {"what": "daily_pass", "name": "The daily pass",
                 "does": "Once a day the agent makes the records of the job's meetings and of "
                         "the day.",
                 **sums(1, 0, 55, 500, 7), "tasks": {}, "last": D1 + 120.5, "failure": None,
                 "models": [{**small, **sums(1, 0, 55, 500, 7)}]},
                {"what": "scheduled", "name": "Other scheduled jobs",
                 "does": "What runs in Hermes at a time that somebody set, beside the daily "
                         "pass.",
                 **sums(), "tasks": {}, "last": D0 - 1, "failure": None, "models": []}],
            "bars": [
                {"from": D0, "to": D1, "what": {"chats": part(1, 120, 1000, 10)}},
                {"from": D1, "to": D2, "what": {"chats": part(2, 200, 0, 30),
                                                "daily_pass": part(1, 55, 500, 7)}}]})
        self.assertEqual(self.asked(job="globex")["all"]["new"], 2 * 9999,
                         "a job has its own rows and no other's")

    def test_before_anything_was_counted_it_has_every_word_and_no_number(self):
        answer = self.asked()
        self.assertEqual((answer["since"], answer["waiting"]), (None, 0))
        self.assertEqual(answer["all"], {**sums(), "incomplete": 0, "failure": None,
                                         "models": []})
        self.assertEqual([(entry["what"], entry["name"], entry["last"], entry["requests"])
                          for entry in answer["what"]],
                         [("chats", "Your chats", None, 0),
                          ("daily_pass", "The daily pass", None, 0),
                          ("scheduled", "Other scheduled jobs", None, 0)])
        self.assertEqual(answer["bars"], [{"from": D0, "to": D1, "what": {}},
                                          {"from": D1, "to": D2, "what": {}}])
        self.assertEqual(list(usage.WHAT),
                         ["chats", "daily_pass", "meetings", "replies", "scheduled", "sorting",
                          "autopilot"])

    def test_the_records_of_meetings_have_a_line_once_there_was_a_request_for_one(self):
        """Beside the daily pass. What was counted before among the scheduled jobs stays there."""
        self.took(line(at=D0 + 1, what="scheduled", new=7, written=0))
        self.assertNotIn("meetings", [entry["what"] for entry in self.asked()["what"]])
        self.took(line(at=D0 + 2, what="meetings", new=9, written=0))
        found = {entry["what"]: entry for entry in self.asked()["what"]}
        self.assertEqual({word: (entry["name"], entry["requests"], entry["new"])
                          for word, entry in found.items() if word != "chats"},
                         {"daily_pass": ("The daily pass", 0, 0),
                          "meetings": ("The records of meetings", 1, 9),
                          "scheduled": ("Other scheduled jobs", 1, 7)})
        self.assertEqual(found["meetings"]["does"], "A few minutes after a meeting in which you "
                                                    "spoke the agent writes its record.")

    def test_the_replies_are_told_once_there_was_a_request_for_them(self):
        """Whoever has not switched them on is not shown what they could take. A request from before
        the days that are asked for is one too."""
        self.took(line(at=D0 - 5, what="chats"))
        self.assertNotIn("replies", [entry["what"] for entry in self.asked()["what"]])
        self.took(line(at=D0 - 3, what="replies"))
        [entry] = [entry for entry in self.asked()["what"] if entry["what"] == "replies"]
        self.assertEqual((entry["name"], entry["does"], entry["last"], entry["requests"]),
                         ("The replies", "What colleagues asked you, looked at one chat at a time, "
                                         "and the replies to it.", D0 - 3, 0))

    def test_a_request_without_all_counts_is_in_the_sums_with_what_it_has_and_marks_them(self):
        """Each count by itself. New input is what was not in the cache and what was written
        there, and lacks a count where either does."""
        self.took(line(at=D1 + 1, new=100, cached=1000, written=20, output=10),
                  line(at=D1 + 2, new=7, cached=None, written=None, output=5),
                  line(at=D1 + 3, new=None, cached=70, written=3, output=None),
                  line(at=D1 + 4, new=None, cached=None, written=None, output=None),
                  line(at=D1 + 5, what="scheduled", new=1, cached=2, written=None, output=4),
                  line(at=D1 + 6, ended="error", **NOTHING),
                  line(at=D1 + 7, ended="time", new=None, cached=None, written=None, output=9),
                  line(at=D1 + 8, new=4, cached=None, written=1, output=2))
        answer = self.asked()
        chats = sums(7, 2, 135, 1070, 26, lack=(3, 3, 2))
        self.assertEqual({key: answer["all"][key] for key in (*chats, "incomplete")},
                         {**sums(8, 2, 136, 1072, 30, lack=(4, 3, 2)), "incomplete": 5},
                         "a request that got no answer has no counts, and lacks none")
        self.assertEqual({key: self.of("chats")[key] for key in chats}, chats)
        self.assertEqual(answer["bars"][1]["what"], {
            "chats": part(7, 135, 1070, 26, lack=(3, 3, 2)),
            "scheduled": part(1, 1, 2, 4, lack=(1, 0, 0))})
        self.assertEqual(answer["all"]["models"], [
            {"provider": "example-api", "model": "example-large-1",
             **sums(8, 2, 136, 1072, 30, lack=(4, 3, 2))}])

    def test_the_last_failure_is_named_also_after_a_later_request_went_well(self):
        self.took(line(at=D1 + 10, ended="sign_in", **NOTHING),
                  line(at=D1 + 30, ended="limit", **NOTHING),
                  line(at=D1 + 20, ended="model", **NOTHING),
                  line(at=D1 + 40),
                  line(at=D1 + 50, what="daily_pass", ended="time", **NOTHING),
                  line(at=D1 + 60, what="daily_pass"),
                  line(at=D2 + 5, ended="error", **NOTHING),        # after the period
                  line(at=D1 + 70, job="globex", ended="rejected", **NOTHING))
        answer = self.asked()
        late = {"at": D1 + 50, "ended": "time", "said": "the provider did not answer in time"}
        self.assertEqual(answer["all"]["failure"], {"what": "daily_pass", **late, "number": 4})
        self.assertEqual((self.of("chats")["failure"], self.of("daily_pass")["failure"],
                          self.of("scheduled")["failure"]),
                         ({"at": D1 + 30, **LIMIT, "number": 3}, {**late, "number": 1}, None))
        self.assertEqual((answer["all"]["failed"], self.of("chats")["failed"]), (4, 3))
        self.assertEqual(self.asked(D0, D1)["all"]["failure"], None)

    def test_a_model_that_is_not_there_is_told_with_what_changes_it(self):
        """Where the agent is still set to it. Of a name that is set no more nobody knows here who
        had set it."""
        def lost(at, model, what="meetings", ended="model"):
            return line(at=at, what=what, model=model, ended=ended, **NOTHING)

        def told(*first):
            """The last failure of all and that of each word, by what is said to change it."""
            answer = self.store.usage.asked("acme", [*first, D1, D2], self.state,
                                            {"moon-1": "`change` it.", "luna-1": "`choose` one."})
            return [answer["all"]["failure"].get("then"), {
                entry["what"]: entry["failure"].get("then")
                for entry in answer["what"] if entry["failure"]}]

        self.took(lost(D0 + 5, "moon-1", ended="limit"), lost(D0 + 6, "luna-1", "chats"),
                  lost(D1 + 10, "gone-1", "daily_pass"), lost(D1 + 20, "moon-1"))
        self.assertEqual(told(), ["`change` it.", {"daily_pass": None, "meetings": "`change` it."}])
        self.assertEqual(told(D0)[1]["chats"], "`choose` one.")
        self.took(lost(D1 + 30, "moon-1", ended="limit"))
        self.assertEqual(told(), [None, {"daily_pass": None, "meetings": None}])
        self.assertNotIn("then", str(self.asked()))

    def test_a_side_request_that_got_no_answer_is_told_by_its_name_and_is_no_failure(self):
        """`failure` is about the requests of the chats and of the runs themselves, and `failed`
        counts both kinds."""
        def lost(at, task="", what="chats"):
            return line(at=at, task=task, what=what, ended="rejected", **NOTHING)

        self.took(line(at=D0 + 5), lost(D0 + 6, "prompt_suggestion"),
                  line(at=D1 + 10), lost(D1 + 20), lost(D1 + 30), line(at=D1 + 40),
                  *(lost(D1 + 50 + number, "prompt_suggestion") for number in range(4)),
                  *(line(at=D1 + 60 + number, task="vision") for number in range(3)),
                  line(at=D1 + 65, task="title_generation"), lost(D1 + 66, "title_generation"),
                  line(at=D1 + 70, what="daily_pass"), lost(D1 + 71, "vision", "daily_pass"))
        answer = self.asked(D1, D2)
        chats, daily = self.of("chats", D1, D2), self.of("daily_pass", D1, D2)
        self.assertEqual(list(chats["tasks"].items()),
                         [("prompt_suggestion", side(4, 4)), ("vision", side(3)),
                          ("title_generation", side(2, 1))])
        self.assertEqual(daily["tasks"], {"vision": side(1, 1)})
        last = {"at": D1 + 30, "ended": "rejected", "said": "the provider refused the request",
                "number": 2}
        self.assertEqual((answer["all"]["failure"], chats["failure"], daily["failure"]),
                         ({"what": "chats", **last}, last, None))
        self.assertEqual((answer["all"]["failed"], chats["failed"], daily["failed"]), (8, 7, 1))
        before = self.asked(D0, D1)["all"]
        self.assertEqual((before["failure"], before["failed"]), (None, 1),
                         "each request that is no side request was answered on that day")
        self.assertEqual(self.of("chats", D0, D1)["failure"], None)

    def test_the_answer_is_the_same_in_whatever_order_the_records_give_the_rows(self):
        """Two requests of one moment that got no answer are told apart by their identifiers."""
        self.took(line(at=D1 + 30, id="b" * 32, ended="limit", **NOTHING),
                  line(at=D1 + 30, id="c" * 32, ended="time", **NOTHING),
                  line(at=D1 + 30, id="a" * 32, ended="model", **NOTHING),
                  line(at=D1 + 10, ended="error", **NOTHING), line(at=D1 + 40, task="vision"),
                  line(at=D1 + 20, what="daily_pass", ended="rejected", **NOTHING),
                  line(at=D1 + 35, what="daily_pass", model="example-small-1", task="title"),
                  line(at=D1 + 50, task="vision", ended="error", **NOTHING),
                  line(at=D0 + 5, what="upkeep", provider="another-api"))
        answer = self.asked()
        self.assertEqual(answer["all"]["failure"],
                         {"what": "chats", "at": D1 + 30, "ended": "time",
                          "said": "the provider did not answer in time", "number": 5})
        backward = usage.Usage(Backward(self.store._connection), self.store._lock, self.clock)
        self.assertEqual(backward.asked("acme", [D0, D1, D2], self.state), answer)

    def test_an_ending_that_a_later_jobos_wrote_is_a_request_that_failed(self):
        with self.store.transaction() as db:
            db.execute("INSERT INTO usage VALUES (?, 'acme', ?, 'chats', '', '', '', '', "
                       "'filtered', NULL, NULL, NULL, NULL)", ("e" * 32, D1 + 5))
        self.assertEqual(self.asked()["all"]["failure"],
                         {"what": "chats", "at": D1 + 5, "ended": "filtered",
                          "said": "the request failed", "number": 1})
        self.assertEqual(self.asked()["all"]["failed"], 1)

    def test_every_word_for_an_ending_has_its_sentence(self):
        said = {"sign_in": "the provider refused the sign-in",
                "limit": "the provider's limit was reached",
                "model": "the provider does not have this model",
                "time": "the provider did not answer in time",
                "rejected": "the provider refused the request", "error": "the request failed"}
        self.assertEqual(usage.ENDED, {"answered": "", **said})
        for number, word in enumerate(said):
            self.took(line(at=D1 + number, ended=word, **NOTHING))
            self.assertEqual(self.asked()["all"]["failure"],
                             {"what": "chats", "at": D1 + number, "ended": word,
                              "said": said[word], "number": number + 1})

    def test_a_word_without_a_request_in_the_period_is_in_the_answer_with_its_last_one(self):
        self.took(line(at=D0 - 50, what="daily_pass"), line(at=D0 - 40, what="daily_pass"),
                  line(at=D2 + 9, what="scheduled"), line(at=D0 - 30, what="upkeep"),
                  line(at=D1 + 5, what="upkeep"), line(at=D0 - 20, what="later_word"),
                  line(at=D0 - 10, job="globex", what="of_globex"))
        answer = self.asked(D0, D1)
        self.assertEqual([(entry["what"], entry["name"], entry["does"], entry["last"],
                           entry["requests"]) for entry in answer["what"]],
                         [("chats", "Your chats", usage.WHAT["chats"][1], None, 0),
                          ("daily_pass", "The daily pass", usage.WHAT["daily_pass"][1],
                           D0 - 40, 0),
                          ("later_word", "later_word", "", D0 - 20, 0),
                          ("scheduled", "Other scheduled jobs", usage.WHAT["scheduled"][1],
                           D2 + 9, 0),
                          ("upkeep", "upkeep", "", D1 + 5, 0)],
                         "a word that this JobOS does not know is kept and shown as it is")
        self.assertEqual(answer["all"]["requests"], 0)
        self.assertEqual(self.of("upkeep", D1, D2)["requests"], 1)

    def test_the_words_and_the_models_stand_by_what_they_took_the_largest_first(self):
        """By new input and output together, whatever was read from a cache, and then by their
        names."""
        def took(new, written, output, cached=0, **more):
            return line(at=D1 + 5, new=new, written=written, output=output, cached=cached, **more)

        self.took(took(10, 0, 5, cached=10 ** 9, model="b-model"),
                  took(10, 10, 10, what="scheduled", model="a-model"),
                  took(20, 5, 5, what="upkeep", model="c-model"),
                  took(0, 15, 0, what="daily_pass", provider="another-api", model="a-model"),
                  took(0, 0, 15, what="another", provider="", model="b-model"))
        answer = self.asked()
        self.assertEqual([(entry["what"], entry["new"] + entry["output"])
                          for entry in answer["what"]],
                         [("scheduled", 30), ("upkeep", 30), ("another", 15), ("chats", 15),
                          ("daily_pass", 15)])
        self.assertEqual([(model["provider"], model["model"], model["new"] + model["output"])
                          for model in answer["all"]["models"]],
                         [("example-api", "a-model", 30), ("example-api", "c-model", 30),
                          ("", "b-model", 15), ("another-api", "a-model", 15),
                          ("example-api", "b-model", 15)])

    def test_the_side_requests_of_a_word_are_counted_by_the_names_that_hermes_gives_them(self):
        self.took(*(line(at=D1 + number, task=task) for number, task in enumerate(
            ("vision", "", "approval", "vision", "", "title", "vision", "approval", "web"))),
            line(at=D1 + 50, what="daily_pass", task="vision"),
            line(at=D0 + 5, task="compression"))
        self.assertEqual(list(self.of("chats", D1, D2)["tasks"].items()),
                         [("vision", side(3)), ("approval", side(2)), ("title", side(1)),
                          ("web", side(1))],
                         "the most first, and then by their names")
        self.assertEqual(self.of("daily_pass", D1, D2)["tasks"], {"vision": side(1)})
        self.assertEqual(self.of("chats", D0, D1)["tasks"], {"compression": side(1)})

    def test_a_request_on_an_edge_belongs_to_the_bar_that_begins_there(self):
        edges = (D1, D1 + 3600, D1 + 7200, D1 + 7201)
        self.took(*(line(at=at) for at in (D1 - 0.25, D1, D1 + 3599.75, D1 + 3600, D1 + 7199,
                                           D1 + 7200, D1 + 7200.75, D1 + 7201)))
        answer = self.asked(*edges)
        self.assertEqual([(bar["from"], bar["to"], bar["what"]["chats"]["requests"])
                          for bar in answer["bars"]],
                         [(D1, D1 + 3600, 2), (D1 + 3600, D1 + 7200, 2),
                          (D1 + 7200, D1 + 7201, 2)])
        self.assertEqual(answer["all"]["requests"], 6,
                         "the period begins with its first edge and ends before its last")

    def test_as_many_bars_as_a_question_may_have_are_answered(self):
        edges = range(D1, D1 + usage.EDGES)
        self.took(line(at=D1), line(at=D1 + usage.EDGES - 2), line(at=D1 + usage.EDGES - 1))
        answer = self.asked(*edges)
        self.assertEqual(len(answer["bars"]), 399)
        self.assertEqual([number for number, bar in enumerate(answer["bars"]) if bar["what"]],
                         [0, 398])

    def test_since_is_the_oldest_request_of_the_job(self):
        self.took(line(at=D0 + 7.5), line(at=D0 - 900), line(at=D2), line(at=5, job="globex"))
        self.assertEqual((self.asked()["since"], self.asked(job="globex")["since"]), (D0 - 900, 5))

    def test_it_says_how_many_lines_wait_and_takes_none_in(self):
        self.left(*(line() for _ in range(3)))
        (self.directory / f"{'d' * 32}.json").mkdir()
        self.assertEqual(self.asked()["waiting"], 4, "nothing was opened yet")
        names = self.lying()
        self.assertEqual((self.rows(), self.asked()["since"]), ([], None))
        self.assertEqual(self.lying(), names)
        with self.assertLogs("jobos.server", "WARNING"):
            self.assertEqual(self.take(), 0)
        self.assertEqual(self.asked()["waiting"], 0, "what is left alone does not wait")

    def test_without_a_state_directory_nothing_waits(self):
        """Also where the program was started in a directory in which a line lies."""
        self.left(line())
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.directory)
        answer = self.store.usage.asked("acme", [D0, D1], None)
        self.assertEqual((answer["waiting"], answer["unattributed"], answer["dropped"]),
                         (0, {"number": 0, "last": None}, {"number": 0, "last": None}))


class NotCounted(Records):
    """The two files in which the plugin keeps how many requests left no line."""

    def kept(self):
        answer = self.store.usage.asked("acme", [D0, D1], self.state)
        return answer["unattributed"], answer["dropped"]

    def test_their_sizes_are_the_numbers_and_their_times_when_each_last_grew(self):
        self.directory.mkdir()
        for name, number, at in (("unattributed", 3, D0 + 0.5), ("dropped", 12, D1 + 7)):
            for _ in range(number):
                counted(self.directory / name)
            os.utime(self.directory / name, (NOW, at))
        before = [(self.directory / name).stat() for name in ("unattributed", "dropped")]
        self.assertEqual(self.kept(), ({"number": 3, "last": D0 + 0.5},
                                       {"number": 12, "last": D1 + 7}))
        self.assertEqual(self.take(), 0)
        after = [(self.directory / name).stat() for name in ("unattributed", "dropped")]
        self.assertEqual([(found.st_size, found.st_mtime_ns) for found in after],
                         [(found.st_size, found.st_mtime_ns) for found in before],
                         "the server reads both and changes neither")
        self.assertEqual(self.store.usage.asked("globex", [D0, D1], self.state)["dropped"],
                         {"number": 12, "last": D1 + 7}, "they are of all jobs together")

    def test_a_file_that_is_missing_or_empty_is_no_case(self):
        nothing = {"number": 0, "last": None}
        self.assertEqual(self.kept(), (nothing, nothing), "there is no directory")
        self.directory.mkdir()
        self.assertEqual(self.kept(), (nothing, nothing))
        (self.directory / "dropped").write_bytes(b"")
        counted(self.directory / "unattributed")
        self.assertEqual(self.kept()[1], nothing)
        self.assertEqual(self.kept()[0]["number"], 1)

    def test_what_is_no_file_there_is_no_number(self):
        nothing = {"number": 0, "last": None}
        self.directory.mkdir()
        (self.directory / "dropped").mkdir()
        (self.directory / "dropped" / "inside").write_bytes(b"....")
        self.assertEqual(self.kept()[1], nothing)

    @unittest.skipUnless(hasattr(os, "symlink") and not files.WINDOWS,
                         "a link cannot be made by every account of this system")
    def test_a_link_in_the_place_of_one_is_not_followed(self):
        self.directory.mkdir()
        elsewhere = self.root / "elsewhere"
        elsewhere.write_bytes(b"what another file holds")
        os.symlink(elsewhere, self.directory / "unattributed")
        self.assertEqual(self.kept()[0], {"number": 0, "last": None})


class Listening(Records):
    """A real listener on a free loopback port over the records, which knows its state
    directory. The job `acme` has a paired computer."""

    ADDRESS = "/v1/owner/jobs/acme/usage"
    EDGES = f"?edges={D0},{D1},{D2}"

    def setUp(self):
        super().setUp()
        self.service = Service(self.store, Archive(self.root / "data"), OWNER, clock=self.clock)
        self.service.state = self.state
        self.server = make_server(self.service)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def ask(self, path, token=OWNER, method="GET", headers=None):
        """One request. Its status and its answer."""
        headers = dict(headers or {})
        if token:
            headers["Authorization"] = f"Bearer {token}"
        connection = http.client.HTTPConnection(*self.server.server_address[:2], timeout=30)
        try:
            connection.request(method, path, body=b"{}" if method != "GET" else None,
                               headers=headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def refused(self, expected, path, **more):
        """That a request is refused with this status and word. The sentence."""
        status, answer = self.ask(path, **more)
        self.assertEqual((status, answer.get("error")), expected, (path, answer))
        self.assertEqual(set(answer), {"error", "message"})
        return answer["message"]


class TheRequest(Listening):
    """`GET /v1/owner/jobs/<job>/usage`."""

    def test_it_answers_as_the_records_do_after_one_look(self):
        self.left(line(at=D1 + 5), line(at=D1 + 6, what="daily_pass", ended="limit", **NOTHING),
                  line(at=D1 + 7, job="globex"))
        self.directory.joinpath("dropped").write_bytes(b"..")
        status, answer = self.ask(self.ADDRESS + self.EDGES)
        self.assertEqual(status, 200)
        self.assertEqual(len(self.rows()), 3, "the lines were taken in before it answered")
        self.assertEqual(answer, json.loads(json.dumps(
            self.store.usage.asked("acme", [D0, D1, D2], self.state))))
        self.assertEqual((answer["all"]["requests"], answer["waiting"], answer["since"],
                          answer["dropped"]["number"]), (2, 0, D1 + 5, 2))
        status, other = self.ask("/v1/owner/jobs/globex/usage" + self.EDGES)
        self.assertEqual((status, other["all"]["requests"], other["since"]), (200, 1, D1 + 7))

    def test_a_backlog_is_taken_in_over_several_looks_and_the_answer_says_what_waits(self):
        self.left(*(line(at=D1 + number) for number in range(450)))
        for waits in (250, 50, 0, 0):
            status, answer = self.ask(self.ADDRESS + self.EDGES)
            self.assertEqual((status, answer["waiting"], answer["all"]["requests"]),
                             (200, waits, 450 - waits))
            self.assertEqual(self.waiting(), waits)

    def test_a_server_that_does_not_know_its_state_directory_answers_from_its_rows(self):
        self.left(line(at=D1 + 5))
        self.take()
        self.left(line(at=D1 + 6))
        self.assertIsNone(Service.state, "a service knows none until it is given one")
        self.service.state = None
        status, answer = self.ask(self.ADDRESS + self.EDGES)
        self.assertEqual((status, answer["all"]["requests"], answer["waiting"]), (200, 1, 0))
        self.assertEqual(len(self.lying()), 2)

    def test_edges_that_do_not_rise_that_are_too_many_or_that_are_no_numbers_are_refused(self):
        sentence = ("edges are 2 to 400 whole seconds with commas between them, each later than "
                    "the one before")
        many = ",".join(map(str, range(D1, D1 + 401)))
        self.left(line())
        for query in ("", "?edges=", "?edge=1,2", f"?edges={D1}", f"?edges={D1},{D1}",
                      f"?edges={D1},{D0}", f"?edges={D0},{D1},{D1}", f"?edges={D0},{D2},{D1}",
                      "?edges=1,2,x", "?edges=1,,2", "?edges=1,2,", "?edges=,1,2", "?edges=1.5,2",
                      "?edges=1.0,2.0", "?edges=-1,2", "?edges=%2B1,2", "?edges=%201,2",
                      "?edges=1,%202", "?edges=1,2%0A", "?edges=%D9%A1,%D9%A2", "?edges=1e3,2e3",
                      "?edges=1;2", "?edges=1&edges=2", f"?edges=x&edges={D0},{D1}",
                      f"?edges=&edges={D0},{D1}",
                      f"?edges=1,{10 ** 11}", "?edges=" + many, "?edges=" + "9" * 5000):
            with self.subTest(query=query[:40]):
                self.assertEqual(self.refused((400, "bad_query"), self.ADDRESS + query), sentence)
        self.assertEqual(self.rows(), [], "a question that is refused makes no look")
        for query in (f"?edges={D0},{D1}", f"?edges=0,{10 ** 11 - 1}", f"?edges=0{D0},{D1}",
                      f"?edges={D0},{D1}&edges=x", f"?edges={D0},{D1}&more=1",
                      "?edges=" + many[:-11]):
            with self.subTest(query=query[:40]):
                self.assertEqual(self.ask(self.ADDRESS + query)[0], 200)
        self.assertEqual(len(self.ask(self.ADDRESS + "?edges=" + many[:-11])[1]["bars"]), 399)

    def test_a_job_that_is_not_there_is_said(self):
        self.assertEqual(self.refused((404, "no_job"), "/v1/owner/jobs/nowhere/usage"
                                      + self.EDGES), "there is no job called nowhere")
        self.assertEqual(self.refused((404, "no_job"), "/v1/owner/jobs/nowhere/usage"),
                         "there is no job called nowhere")

    def test_the_token_of_a_client_may_not_ask(self):
        _, laptop = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        self.left(line())
        for token in (laptop, None, "wrong"):
            self.refused((401, "unauthorized"), self.ADDRESS + self.EDGES, token=token)
        self.refused((403, "owner_is_local"), self.ADDRESS + self.EDGES,
                     headers={"X-Forwarded-For": "192.0.2.7"})
        self.assertEqual(self.rows(), [], "nobody who may not ask sets off a look")
        self.assertEqual(self.ask(self.ADDRESS + self.EDGES)[0], 200)

    def test_it_is_read_and_nothing_else(self):
        for method in ("POST", "PUT"):
            self.refused((404, "not_found"), self.ADDRESS + self.EDGES, method=method)
        self.refused((404, "not_found"), self.ADDRESS + "/1" + self.EDGES)
        self.refused((404, "not_found"), "/v1/owner/jobs/acme/usages" + self.EDGES)

    def test_it_is_one_of_the_owners_functions(self):
        self.assertIn(usage.owner, app.OWNERS)


class BesideAServerThatRuns(Running):
    def test_the_server_looks_into_its_own_state_directory_before_it_answers(self):
        self.serve()
        leave(self.dirs.state, at=D1 + 5)
        status, answer = self.ask(f"/v1/owner/jobs/acme/usage?edges={D1},{D2}")
        self.assertEqual((status, answer["all"]["requests"], answer["waiting"]), (200, 1, 0))
        self.assertEqual(os.listdir(self.dirs.state / "usage"), ["waiting"])


if __name__ == "__main__":
    unittest.main()
