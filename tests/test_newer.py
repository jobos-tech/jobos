"""`jobos.newer`: the one look a day whether there is a newer JobOS, and what is kept of it.

GitHub is a stand-in on this computer's loopback (`GitHub`), which keeps every request as it came,
byte by byte. The JobOS that is installed is a stand-in too (`tests.test_about.installed`), and the
clock is one that a test moves.
"""

import contextlib
import http.client
import io
import json
import logging
import os
import socket
import ssl
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, files, newer, paths
from jobos.client.recorder import supervisor
from jobos.server import engines, run
from tests.test_about import installed, not_installed

OLD, NEW, NEWEST = "4b066ec" + "0" * 33, "a27b6a9" + "1" * 33, "c0ffee1" + "2" * 33
"""Three commits of the main branch, in the order in which they were made."""

NOON = 1798632000
"""2026-12-30T12:00:00Z, a moment that is of one day nearly everywhere."""

NOW = NOON + 6 * 3600
DAY = 86400

MAIN = {"url": engines.REPOSITORY, "archive_info": {}}
"""What the metadata holds after an install with the install line."""

REQUEST = (b"GET /repos/jobos-tech/jobos/commits?sha=main&per_page=1 HTTP/1.1\r\n"
           b"Host: api.github.com\r\n"
           b"Accept-Encoding: identity\r\n"
           b"User-Agent: jobos\r\n"
           b"Accept: application/vnd.github+json\r\n"
           b"\r\n")
"""Every byte that one look sends."""

CONNECTION = newer._connection
"""How a look reaches GitHub, unreplaced."""


def commit(sha=NEW, date="2026-12-30T12:00:00Z"):
    """One commit in the form in which GitHub gives it, with made-up names and addresses."""
    at = "https://api.example.com/repos/acme/jobos"
    person = {"name": "Somebody", "email": "somebody@example.com"}
    account = {"login": "somebody", "id": 1, "url": "https://api.example.com/users/somebody",
               "type": "User", "site_admin": False}
    return {"sha": sha, "node_id": "C_made_up",
            "commit": {"author": {**person, "date": "2026-12-01T01:02:03Z"},
                       "committer": {**person, "date": date},
                       "message": "Say it in another \x1b[31mcolor\x1b[0m\n\nAnd why.",
                       "tree": {"sha": NEWEST, "url": f"{at}/git/trees/{NEWEST}"},
                       "url": f"{at}/git/commits/{sha}", "comment_count": 0,
                       "verification": {"verified": False, "reason": "unsigned",
                                        "signature": None, "payload": None,
                                        "verified_at": None}},
            "url": f"{at}/commits/{sha}", "html_url": f"https://example.com/commit/{sha}",
            "comments_url": f"{at}/commits/{sha}/comments",
            "author": account, "committer": account,
            "parents": [{"sha": OLD, "url": f"{at}/commits/{OLD}",
                         "html_url": f"https://example.com/commit/{OLD}"}]}


def answer(body, status="200 OK", *more):
    """A whole answer of the stand-in. `body` is bytes, or what is written as JSON."""
    if not isinstance(body, bytes):
        body = json.dumps(body).encode()
    head = [f"HTTP/1.1 {status}", "Content-Type: application/json; charset=utf-8",
            f"Content-Length: {len(body)}", *more]
    return "\r\n".join(head).encode() + b"\r\n\r\n" + body


class GitHub:
    """A stand-in for GitHub. `requests` has the bytes of each request, `answer` is what it gives
    next, or None where it says nothing at all, and `asked` is called when a request has come."""

    def __init__(self, test):
        self.requests, self.answer, self.asked = [], answer([commit()]), lambda: None
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.held, self.over = [], threading.Event()
        thread = threading.Thread(target=self.serve, daemon=True)
        thread.start()
        test.addCleanup(self.end, thread)

    def connection(self):
        """What the look is given in the place of its own connection. It names GitHub as the host,
        as that one does, and leads here."""
        connection = http.client.HTTPConnection(newer.HOST, 443, timeout=newer.SECONDS)
        connection.default_port = 443
        connection._create_connection = lambda _, *more: socket.create_connection(
            ("127.0.0.1", self.port), *more)
        return connection

    def serve(self):
        while True:
            peer, _ = self.listener.accept()
            if self.over.is_set():
                peer.close()
                return
            self.held.append(peer)
            with contextlib.suppress(OSError):
                request = b""
                while not request.endswith(b"\r\n\r\n") and (more := peer.recv(65536)):
                    request += more
                self.requests.append(request)
                self.asked()
                if self.answer is not None:
                    peer.sendall(self.answer)
                    self.held.remove(peer)
                    peer.close()

    def end(self, thread):
        self.over.set()
        socket.create_connection(("127.0.0.1", self.port), timeout=10).close()
        thread.join(10)
        for one in (self.listener, *self.held):
            one.close()


class Looking(unittest.TestCase):
    """A computer whose JobOS was installed with the install line, at the commit `OLD`."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.dirs = paths.prepare(paths.Dirs(*(self.tmp / name
                                               for name in ("config", "data", "state"))))
        self.now = NOW
        self.github = GitHub(self)
        # On a Windows that runs the tests, `curl` would ask the real GitHub.
        self.windows = mock.Mock(return_value=False)
        for patch in (mock.patch.object(newer, "_now", lambda: self.now),
                      mock.patch.object(newer.network, "have_windows_ask", self.windows),
                      mock.patch.object(newer, "_connection", self.github.connection)):
            patch.start()
            self.addCleanup(patch.stop)
        self.has(OLD)

    def has(self, sha, said=MAIN):
        """This JobOS is the installed one from now on."""
        there = installed(said, f"{sha}\n" if sha else "$Format:%H$\n")
        there.__enter__()
        self.addCleanup(there.__exit__, None, None, None)

    def look(self):
        """Make a look, and return how many requests it made."""
        before = len(self.github.requests)
        newer.look(self.dirs)
        return len(self.github.requests) - before

    def kept(self):
        return files.read_json(self.dirs.state / "newer.json")


class TheSwitch(Looking):
    def test_nobody_has_said_until_somebody_has(self):
        self.assertIsNone(newer.wanted(self.dirs))
        for wants in (True, False, True):
            newer.want(self.dirs, wants)
            self.assertIs(newer.wanted(self.dirs), wants)

    def test_a_file_that_says_something_else_says_nothing(self):
        for said in ("", "[]", "{}", '{"look": 1}', '{"look": "on"}', "\x00"):
            with self.subTest(said):
                files.write_atomic(self.dirs.config / "look.json", said)
                self.assertIsNone(newer.wanted(self.dirs))

    def test_nothing_is_asked_where_nobody_has_said_yes(self):
        self.assertEqual(self.look(), 0)
        newer.want(self.dirs, False)
        self.assertEqual(self.look(), 0)
        self.assertIsNone(self.kept(), "there was no look to be written down")


class TheRequest(Looking):
    def setUp(self):
        super().setUp()
        newer.want(self.dirs, True)

    def test_one_look_sends_these_bytes_and_no_other(self):
        self.assertEqual(self.look(), 1)
        self.assertEqual(self.github.requests, [REQUEST])

    def test_every_jobos_sends_the_same(self):
        """Neither the version nor the commit nor the system is in it."""
        self.look()
        self.has(NEW)
        self.now += DAY
        with mock.patch("sys.platform", "win32"), mock.patch("jobos.__version__", "9.9"):
            self.look()
        self.assertEqual(self.github.requests, [REQUEST, REQUEST])

    def test_it_goes_to_github_alone_and_encrypted(self):
        """Without a connection being made, and where no proxy is set. The context is the one that
        Python makes for a program that names none, which takes no certificate that the system does
        not know."""
        with mock.patch("urllib.request.getproxies", dict):
            connection = CONNECTION()
        self.addCleanup(connection.close)
        self.assertIsInstance(connection, http.client.HTTPSConnection)
        self.assertEqual((connection.host, connection.port), ("api.github.com", 443))
        self.assertEqual(connection.timeout, newer.SECONDS)
        self.assertLessEqual(newer.SECONDS, 30)
        self.assertEqual(connection._context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(connection._context.check_hostname)


class WhatIsKept(Looking):
    def setUp(self):
        super().setUp()
        newer.want(self.dirs, True)

    def test_the_time_the_installed_the_newest_and_its_date(self):
        self.look()
        self.assertEqual(self.kept(), {"at": NOW, "installed": OLD, "newest": NEW, "date": NOON,
                                       "silent_since": None})
        self.assertEqual(newer.last(self.dirs), newer.Look(NOW, OLD, NEW, NOON, None))

    def test_nothing_is_known_before_the_first_look(self):
        self.assertIsNone(newer.last(self.dirs))
        for said in ("", "[]", "{}", "null", '{"at": 1}'):
            with self.subTest(said):
                files.write_atomic(self.dirs.state / "newer.json", said)
                self.assertIsNone(newer.last(self.dirs))

    def test_what_a_newer_jobos_adds_to_the_file_is_passed_over(self):
        self.look()
        files.write_json(self.dirs.state / "newer.json", {**self.kept(), "more": [1]})
        self.assertEqual(newer.last(self.dirs), newer.Look(NOW, OLD, NEW, NOON, None))

    def test_it_is_written_down_before_anybody_is_asked(self):
        """So a process that is ended in the middle of a look does not ask again at its start."""
        seen = []
        self.github.asked = lambda: seen.append(self.kept())
        self.look()
        self.assertEqual(seen, [{"at": NOW, "installed": OLD, "newest": None, "date": None,
                                 "silent_since": NOW}])

    def test_nobody_is_asked_where_it_cannot_be_written_down(self):
        """Or it would be asked again and again on that day."""
        with mock.patch.object(files, "write_json", side_effect=OSError(28, "No space left")), \
                self.assertRaises(OSError):
            newer.look(self.dirs)
        self.assertEqual(self.github.requests, [])
        self.assertEqual(self.look(), 1)


class OnceADay(Looking):
    def setUp(self):
        super().setUp()
        newer.want(self.dirs, True)

    def test_the_next_look_is_a_day_later(self):
        self.assertEqual(self.look(), 1)
        for later in (0, 1, 3600, DAY - 1):
            self.now = NOW + later
            self.assertEqual(self.look(), 0, later)
        self.now = NOW + DAY
        self.github.answer = answer([commit(NEWEST, "2026-12-31T12:00:00Z")])
        self.assertEqual(self.look(), 1)
        self.assertEqual(newer.last(self.dirs),
                         newer.Look(NOW + DAY, OLD, NEWEST, NOON + DAY, None))

    def test_a_look_that_got_no_answer_counts(self):
        self.github.answer = answer({"message": "Not Found"}, "404 Not Found")
        self.assertEqual(self.look(), 1)
        self.now += DAY - 1
        self.assertEqual(self.look(), 0)
        self.now += 1
        self.assertEqual(self.look(), 1)

    def test_a_clock_that_was_set_back_does_not_keep_it_from_looking(self):
        self.now = NOW + 400 * DAY
        self.look()
        self.now = NOW
        self.assertEqual(self.look(), 1)
        self.assertEqual(newer.last(self.dirs).at, NOW)

    def test_an_update_brings_no_look_before_its_time(self):
        self.look()
        self.has(NEW)
        self.assertEqual(self.look(), 0)


class WhereItMeansSomething(Looking):
    """`jobos update` brings the newest commit of the main branch to an install with the install
    line. To another one it brings something else, or nothing."""

    ELSEWHERE = {
        "a clone": {"url": "file:///home/you/jobos", "dir_info": {}},
        "an archive on this computer": {"url": "file:///home/you/main.tar.gz", "archive_info": {}},
        "another address": {"url": "https://example.com/jobos/archive/refs/heads/main.tar.gz",
                            "archive_info": {}},
        "one commit": {"url": f"https://github.com/jobos-tech/jobos/archive/{OLD}.tar.gz",
                       "archive_info": {}},
        "another branch": {
            "url": "https://github.com/jobos-tech/jobos/archive/refs/heads/next.tar.gz",
            "archive_info": {}},
        "a Git repository": {"url": "https://github.com/jobos-tech/jobos",
                             "vcs_info": {"vcs": "git", "commit_id": OLD}}}

    def setUp(self):
        super().setUp()
        newer.want(self.dirs, True)

    def test_an_install_with_the_install_line_has_its_commit(self):
        self.assertEqual(newer.installed(), OLD)

    def test_nobody_is_asked_for_any_other(self):
        for name, said in self.ELSEWHERE.items():
            with self.subTest(name):
                self.has(OLD, said)
                self.assertIsNone(newer.installed())
                self.assertEqual(self.look(), 0)
        with self.subTest("a directory of its source"), not_installed(f"{OLD}\n"):
            self.assertIsNone(newer.installed())
            self.assertEqual(self.look(), 0)
        with self.subTest("an archive that names no commit"):
            self.has(None)
            self.assertIsNone(newer.installed())
            self.assertEqual(self.look(), 0)
        self.assertIsNone(self.kept())


class WhateverComes(Looking):
    """What GitHub gives instead of the newest commit is no answer. Nothing fails, and what an
    earlier look has found stays, because it is as true as it was."""

    ANSWERS = {
        "moved": answer(b"", "301 Moved Permanently", "Location: https://example.com/"),
        "too many from one address": answer({"message": "API rate limit exceeded"},
                                            "403 Forbidden", "X-RateLimit-Limit: 60"),
        "too many at once": answer({"message": "Too many requests"}, "429 Too Many Requests"),
        "not there": answer({"message": "Not Found"}, "404 Not Found"),
        "a commit, and the word that it failed": answer([commit()], "500 Internal Server Error"),
        "an empty answer": answer(b""),
        "a page": answer(b"<html>Sign in to this network</html>"),
        "no text": answer(b"\xff\xfe\x00"),
        "no commit": answer([]),
        "two of them": answer([commit(), commit(NEWEST)]),
        "one that is no list": answer(commit()),
        "a number": answer(7),
        "a list in a list in a list": answer(b"[" * 100_000),
        "a commit of another form": answer([{"sha": NEW}]),
        "a short commit": answer([commit(NEW[:7])]),
        "a commit in capitals": answer([commit(NEW.upper())]),
        "a commit with a line behind it": answer([commit(NEW + "\n")]),
        "words in the place of the commit": answer([commit("\x1b[31mjobos\x1b[0m")]),
        "no commit in its place": answer([commit(None)]),
        "words in the place of the date": answer([commit(date="yesterday")]),
        "a date of another form": answer([commit(date="2026-12-30T12:00:00+01:00")]),
        "no date": answer([commit(date=None)]),
        "an answer that breaks off": answer([commit()])[:-9],
        "one that is too long": answer(json.dumps([commit()]).encode().ljust(
            newer.MOST_BYTES + 1)),
        "no HTTP": b"220 ready\r\n",
        "nothing": b""}

    def setUp(self):
        super().setUp()
        newer.want(self.dirs, True)

    def test_it_is_no_answer_and_nothing_fails(self):
        for name, given in self.ANSWERS.items():
            with self.subTest(name):
                files.remove(self.dirs.state / "newer.json")
                self.github.answer = given
                self.assertEqual(self.look(), 1)
                self.assertEqual(newer.last(self.dirs), newer.Look(NOW, OLD, None, None, NOW))

    def test_what_was_found_before_stays(self):
        self.look()
        for name, given in self.ANSWERS.items():
            with self.subTest(name):
                self.now += DAY
                self.github.answer = given
                self.look()
                self.assertEqual(newer.last(self.dirs),
                                 newer.Look(self.now, OLD, NEW, NOON, NOW + DAY))

    def test_unless_another_jobos_is_installed_by_now(self):
        self.look()
        self.has(NEWEST)
        self.now += DAY
        self.github.answer = b""
        self.look()
        self.assertEqual(newer.last(self.dirs),
                         newer.Look(self.now, NEWEST, None, None, self.now))

    def test_an_answer_can_be_as_long_as_the_limit(self):
        """As that for a commit with a long message."""
        self.github.answer = answer(json.dumps([commit()]).encode().ljust(newer.MOST_BYTES))
        self.look()
        self.assertIsNone(newer.last(self.dirs).silent_since)

    def test_a_server_that_says_nothing_is_not_waited_for(self):
        self.github.answer = None
        began = time.monotonic()
        with mock.patch.object(newer, "SECONDS", 0.2):
            self.look()
        self.assertLess(time.monotonic() - began, 5)
        self.assertEqual(newer.last(self.dirs).silent_since, NOW)

    def test_a_new_windows_that_lacks_the_authority_of_github(self):
        """Windows is had to fetch it, and only a connection that is made after that knows it."""
        made = []

        def connection():
            made.append(self.github.connection())
            if len(made) == 1:
                made[0].connect = mock.Mock(side_effect=ssl.SSLCertVerificationError("refused"))
            return made[-1]

        self.windows.return_value = True
        with mock.patch.object(newer, "_connection", connection):
            self.look()
        self.assertEqual((len(made), len(self.github.requests)), (2, 1))
        self.assertEqual(self.windows.call_args.args[:2], ("api.github.com", newer.SECONDS))
        self.assertIsNone(newer.last(self.dirs).silent_since)

    def test_a_computer_without_a_network(self):
        for error in (socket.gaierror(-2, "Name or service not known"),
                      ConnectionRefusedError(111, "Connection refused"), TimeoutError("timed out"),
                      ssl.SSLCertVerificationError("certificate verify failed")):
            with self.subTest(error):
                self.now += DAY
                with mock.patch.object(http.client.HTTPConnection, "connect", side_effect=error):
                    self.assertEqual(self.look(), 0)
                self.assertEqual(newer.last(self.dirs),
                                 newer.Look(self.now, OLD, None, None, NOW + DAY))


class TheWatch(Looking):
    """What a server and a recorder do beside their work."""

    def passes(self, count, look):
        """Let the watch make so many passes, with `look` for its look. Returns its waits."""
        waits = []

        class Stop:
            def wait(self, seconds):
                waits.append(seconds)
                return len(waits) > count

        with mock.patch.object(newer, "look", look):
            newer.watch(Stop(), self.dirs)
        return waits

    def test_every_wait_is_drawn_anew_and_a_look_follows_it(self):
        looked = mock.Mock()
        # So many that a wait which could be shorter or longer is among them.
        waits = self.passes(2000, looked)
        self.assertEqual(looked.mock_calls, [mock.call(self.dirs)] * 2000)
        self.assertGreaterEqual(min(waits), 60)
        self.assertLessEqual(max(waits), 3600)
        self.assertGreater(len({*waits}), 1900)
        self.assertGreater(max(waits) - min(waits), 1800)

    def test_none_is_as_long_as_the_time_between_two_looks(self):
        """Or a computer that sleeps every night would look once in several days."""
        self.assertLessEqual(newer.BETWEEN[1], DAY / 24)

    def test_a_disk_that_takes_nothing_does_not_end_it(self):
        looked = mock.Mock(side_effect=OSError(28, "No space left"))
        self.passes(3, looked)
        self.assertEqual(looked.call_count, 3)

    def runs(self, program):
        """Run `program`, which takes what ends it, until its watch has made some passes."""
        passed, real, before = threading.Semaphore(0), newer.look, {*threading.enumerate()}

        def look(dirs):
            real(dirs)
            passed.release()

        newer.want(self.dirs, True)
        stop = threading.Event()
        with mock.patch.object(newer, "BETWEEN", (0, 0.01)), \
                mock.patch.object(newer, "look", look):
            thread = threading.Thread(target=program, args=(stop,))
            thread.start()
            self.addCleanup(thread.join, 60)
            self.addCleanup(stop.set)
            for _ in range(5):
                self.assertTrue(passed.acquire(timeout=60), "nothing looks")
            stop.set()
            thread.join(60)
            for left in {*threading.enumerate()} - before:
                if left.name == "jobos-newer":
                    left.join(60)
                    self.assertFalse(left.is_alive(), "the watch goes on after its program")
        self.assertFalse(thread.is_alive())

    def test_a_server_makes_the_look_of_the_day_and_no_other(self):
        self.runs(lambda stop: run.serve(self.dirs, "127.0.0.1:0", stop))
        self.assertEqual(self.github.requests, [REQUEST])

    def recorder(self, stop):
        """`jobos client run` with a recorder that records nothing."""
        class Recorder:
            stop_flag = False

            def __init__(self, cfg):
                pass

            def run(self):
                stop.wait(60)
                return 0

        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp)}), \
                mock.patch.object(supervisor, "Ring", Recorder), \
                mock.patch.object(supervisor, "cannot_start", lambda cfg: None), \
                mock.patch.object(logging, "basicConfig"), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["client", "run"]), 0)

    def test_and_so_does_a_recorder(self):
        self.runs(self.recorder)
        self.assertEqual(self.github.requests, [REQUEST])

    def test_the_second_program_of_a_computer_finds_the_look_made(self):
        self.runs(lambda stop: run.serve(self.dirs, "127.0.0.1:0", stop))
        self.runs(self.recorder)
        self.assertEqual(self.github.requests, [REQUEST])


if __name__ == "__main__":
    unittest.main()
