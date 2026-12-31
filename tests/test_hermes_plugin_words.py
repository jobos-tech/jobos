"""A moment to the thousandth: what the tools read of a time that has a fraction of a second, what
`jobos_screen` asks the server with, and that the moment of a picture that was read for its words
comes back to the server unchanged. What the tests of the two tools for the words share is here as
well."""

import contextlib
import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from jobos.hermes_plugin import clock as plugin_clock
from jobos.hermes_plugin import tools
from jobos.server import text_engines
from tests.test_hermes_plugin import Wire, Wired, local
from tests.test_hermes_plugin_answers import CLIENTS, JOB, LAPTOP, Beside, BothWays
from tests.test_mcp_tools import registered
from tests.test_text_cli import clocks_that_change
from tests.text_search_case import OWNER, Served

T = 1773500295
"""2026-03-14 14:58:15 UTC."""

JUNE = 1781449095
"""2026-06-14 14:58:15 UTC, when the clock of `clocks_that_change` is an hour ahead."""

WRITTEN = (("", ""), (".2", ".200"), (".20", ".200"), (".204", ".204"), (".204999", ".204"),
           (".999999", ".999"), (".000", ".000"), (".0", ".000"), (".000999", ".000"),
           (",204", ".204"))
"""Ways to write the fraction of a second, each with what is read of it: three digits or none."""


@contextlib.contextmanager
def clock_on_utc():
    """This computer with a clock that is on UTC."""
    try:
        with mock.patch.dict(os.environ, {"TZ": "UTC0"}):
            time.tzset()
            yield
    finally:
        time.tzset()


CLOCKS = ((clock_on_utc, T, "2026-03-14T14:58:15"), (clocks_that_change, JUNE,
                                                     "2026-06-14T15:58:15"))
"""A clock on UTC and one away from it, each with a moment and what the clock reads then."""

needs_a_clock_of_its_own = unittest.skipUnless(
    hasattr(time, "tzset"), "this system has no zone for one program alone")


def queried(target):
    """An address as a request has it: its path, and its query with a list for each key."""
    url = urlsplit(target)
    return url.path, parse_qs(url.query, keep_blank_values=True)


class Noting:
    """What a stand-in for the server was asked with, beside what it answers."""

    def setUp(self):
        super().setUp()
        self.queries, reply = [], self.listener.reply

        def noting(handler, method):
            self.queries.append(queried(handler.path))
            reply(handler, method)

        self.listener.reply = noting

    def asked(self, what):
        """The query of each request for `what` of the job, the oldest first."""
        return [query for path, query in self.queries if path == f"{JOB}/{what}"]


OWN = plugin_clock.Clock("acme", False, plugin_clock.OWN, time.time(),
                         lambda seconds: time.localtime(seconds).tm_gmtoff)
"""This computer's own clock, by which the tools go where the job has none. It goes along with a
test that puts the computer into another zone, as one that `given` has made does not."""


class BesideTheServer(Served):
    """The plugin's tools beside the real listener, whose records hold what a test chose. For both
    it is the moment `now`, and words are read there, whatever recognizer this computer has.

    No recording has a file, so a picture is a text here. `frames` has the query of each request
    for one."""

    def setUp(self):
        super().setUp()
        state, token = self.root / "server.json", self.root / "owner-token"
        state.write_text(json.dumps({"pid": os.getpid(), "host": self.address[0],
                                     "port": self.address[1]}), encoding="utf-8")
        token.write_text(OWNER, encoding="utf-8")
        self.settings = {"job": "acme", "server": "", "token_file": str(token),
                         "state_file": str(state)}
        self.frames = []
        self.service.frame = lambda job, query: self.frames.append(query) or b"a picture"
        for patch in (mock.patch.object(tempfile, "tempdir", str(self.root)),
                      mock.patch.object(text_engines, "choose", return_value=(None, None))):
            patch.start()
            self.addCleanup(patch.stop)

    def tool(self, name, **args):
        """What a tool of the plugin answers to these arguments."""
        return json.loads(registered(self.settings)[name][2](args, task_id="t1", session_id="s1"))


class Moment(unittest.TestCase):
    def test_a_fraction_that_is_written_is_kept_to_the_thousandth(self):
        """Also a fraction of nothing: the pictures that are read mostly lie on a whole second of
        their recording, and the picture of the second can be another one."""
        utc = datetime.fromtimestamp(T, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        for fraction, read in WRITTEN:
            for text in (f"{local(T)}{fraction}", f" {local(T)}{fraction}\n",
                         f"{utc}{fraction}Z", f"{utc}{fraction}+00:00"):
                with self.subTest(text=text):
                    at = tools._moment(text, "at", OWN)
                    self.assertIs(type(at), float if read else int)
                    self.assertEqual(f"{at:.3f}" if read else str(at), f"{T}{read}")

    def test_a_refusal_names_the_argument_that_was_read(self):
        for name in ("at", "from", "to"):
            for text in ("teatime", "", "2026-02-30T10:00:00", "2026-03-14T14:58:15.",
                         "2026-03-14T14:58:15.2x", "15.204"):
                with self.subTest(name=name, text=text), \
                        self.assertRaises(tools.No) as refused:
                    tools._moment(text, name, OWN)
                self.assertEqual(
                    str(refused.exception),
                    f"`{name}` is {text!r}, which is not a moment like 2026-03-14T10:17:30.")

    def test_the_moment_of_a_picture_is_told_by_the_clock_with_the_servers_three_digits(self):
        for moment, told in ((f"{T}.204", ".204"), (f"{T}.000", ".000"), (f"{T}.999", ".999"),
                             (f"{T}", "")):
            with self.subTest(moment=moment):
                self.assertEqual(tools._exactly(moment, OWN), local(T) + told)


class Screen(Noting, Beside):
    """`jobos_screen` for a moment that is written in one of these ways."""

    def setUp(self):
        super().setUp()
        self.answers[JOB + "/frame"] = 200, b"a picture"

    def test_the_server_is_asked_for_the_moment_and_the_answer_has_it_as_it_was_read(self):
        for fraction, read in WRITTEN:
            with self.subTest(fraction=fraction):
                del self.queries[:]
                answer = self.by_the_plugin("jobos_screen", {"at": local(T) + fraction})
                self.assertEqual(self.asked("frame"), [{"at": [f"{T}{read}"]}])
                self.assertEqual(answer.get("at"), local(T) + read)

    def test_the_file_is_named_after_the_whole_second(self):
        self.answers[CLIENTS] = 200, {"clients": [LAPTOP]}
        for fraction, _ in WRITTEN:
            for args, name in (({}, "screen"), ({"computer": "laptop"}, "c_1")):
                with self.subTest(fraction=fraction, args=args):
                    answer = self.by_the_plugin("jobos_screen",
                                                {"at": local(T) + fraction, **args})
                    self.assertEqual(Path(answer["path"]).name, f"{name}-{T}.jpg")

    def test_without_a_moment_it_is_the_second_in_which_the_newest_recording_began(self):
        self.answers[JOB + "/segments"] = 200, {"segments": [{"client": "c_1", "start": T}]}
        answer = self.by_the_plugin("jobos_screen", {})
        self.assertEqual((self.asked("frame"), answer["at"]), ([{"at": [str(T)]}], local(T)))


class Asked(Wire):
    """The stand-in for a connection, which notes the query of each request as well."""

    def __init__(self, answers):
        super().__init__(answers)
        self.queries = []

    def request(self, method, target, body=None, headers=None):
        self.queries.append(queried(target))
        super().request(method, target, body, headers)


@needs_a_clock_of_its_own
class ThereAndBack(Wired):
    def test_every_thousandth_of_three_seconds_is_asked_for_as_the_server_gave_it(self):
        """From the server's `moment` to the `at` of a place, and from there through
        `jobos_screen` to what `frame` is asked with."""
        frame = f"{JOB}/frame"
        wire = Asked(self.wire.answers | {frame: (200, b"a picture")})
        for clock, second, _ in CLOCKS:
            with self.subTest(clock=clock.__name__), clock(), \
                    mock.patch.object(tools.http.client, "HTTPConnection", wire), \
                    mock.patch.object(tempfile, "tempdir", str(self.tmp)):
                del wire.queries[:]
                screen = registered(self.settings)["jobos_screen"][2]
                given = [f"{second + count // 1000}.{count % 1000:03}" for count in range(3000)]
                told = [tools._exactly(moment, OWN) for moment in given]
                answered = [json.loads(screen({"at": at})).get("at") for at in told]
                asked = [query["at"][0] for path, query in wire.queries if path == frame]
                # A few of those that differ: a comparison of the two lists would write out all.
                for one, other in ((given, asked), (told, answered)):
                    self.assertEqual([pair for pair in zip(one, other, strict=True)
                                      if pair[0] != pair[1]][:3], [])

    def test_the_two_clocks_differ(self):
        for clock, second, reads in CLOCKS:
            with clock():
                self.assertEqual(tools._exactly(f"{second}.204", OWN), f"{reads}.204")


class ThroughMcp(Noting, BothWays):
    def test_a_moment_with_thousandths_is_asked_for_as_it_is(self):
        self.answers[JOB + "/frame"] = 200, b"a picture"
        at = f"{local(T)}.204"
        by_the_plugin, by_mcp, marked = self.ask("jobos_screen", {"at": at})
        self.assertEqual([query["at"] for query in self.asked("frame")], [[f"{T}.204"]] * 2)
        self.assertEqual((by_the_plugin["at"], by_mcp["at"], marked), (at, at, False))
        self.assertEqual(by_mcp["path"], by_the_plugin["path"])


if __name__ == "__main__":
    unittest.main()
