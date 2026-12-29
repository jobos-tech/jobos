"""How a browser saves a file of a download: the pass that it is given for it, and the address that
takes the pass."""

import http.client
import json
import socket
import threading
import unittest
from unittest import mock

from jobos import files
from jobos.server import downloads, page
from jobos.server.downloads import Downloads
from tests.care_records_case import Doing
from tests.test_page_changes import PageCase
from tests.test_server_tasks_api import OWNER

T0 = 1773483297.3           # 2026-03-14 10:14:57.3 UTC
DOWNLOADS = "/v1/owner/jobs/acme/downloads"
REFUSED = (403, {"error": "bad_pass", "message": "this way to the file was used, or is older than "
                                                 "a minute: press Save again"})


class Case(PageCase):
    """A job whose times are by UTC, and a browser that is signed in."""

    def setUp(self):
        super().setUp()
        self.downloads = Downloads(self.store, self.service.archive)
        self.service.downloads = self.downloads
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.where = self.service.archive.root / "jobs" / "acme" / "downloads"
        self.where.mkdir(parents=True)
        self.by = {"token": self.key, "headers": self.own}

    def made(self, *contents, state="ready"):
        """A download in this state, with a file for each of the contents, the second of which
        begins twenty minutes after the first. Its number."""
        with self.store.transaction() as db:
            number = db.execute(
                "INSERT INTO downloads (job, clients, first, last, state, bytes, count, done, "
                "asked_at) VALUES ('acme', '[]', 1773483300, 1773484500, ?, 1, 1, 1, 1.0)",
                (state,)).lastrowid
            db.execute("UPDATE downloads SET files = ? WHERE number = ?", (json.dumps([
                {"name": f"{number}-{file}.mp4", "bytes": len(content), "begins": T0 + 1200 * file
                 - 1200, "ends": T0 + 1200 * file} for file, content in enumerate(contents, 1)]),
                number))
        for file, content in enumerate(contents, 1):
            (self.where / f"{number}-{file}.mp4").write_bytes(content)
        return number

    def asks(self, number, file=1, **by):
        return self.ask("POST", f"{DOWNLOADS}/{number}/pass", {"file": file}, **by or self.by)

    def given(self, number, file=1):
        """A pass for a file."""
        status, answer = self.asks(number, file)
        self.assertEqual(status, 201, answer)
        return answer["pass"]

    def fetch(self, given, **headers):
        """What a browser gets at the address with a pass: the status, the headers and the body."""
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request("GET", page.DOWNLOAD + given, headers=headers)
            response = connection.getresponse()
            return response.status, response.headers, response.read()
        finally:
            connection.close()

    def turned_down(self, given, **headers):
        status, _, body = self.fetch(given, **headers)
        return status, json.loads(body)

    @property
    def port(self):
        return self.server.server_address[1]


class Saving(Case):
    def test_a_browser_saves_a_file_under_its_name_and_the_file_stays(self):
        number = self.made(b"a video file")
        for by in (self.by, {"token": OWNER}):
            status, answer = self.asks(number, **by)
            self.assertEqual((status, set(answer), answer["expires_in"]),
                             (201, {"pass", "expires_in"}, 60))
            self.assertRegex(answer["pass"], r"\A[A-Za-z0-9_-]{43}\Z")
            status, headers, body = self.fetch(answer["pass"])
            self.assertEqual((status, body), (200, b"a video file"))
            self.assertEqual({name: headers[name] for name in (
                "Content-Type", "Content-Length", "Content-Disposition", *page.HEADERS)}, {
                "Content-Type": "video/mp4", "Content-Length": "12",
                "Content-Disposition": 'attachment; filename="acme-2026-03-14-101457.mp4"',
                **page.HEADERS})
        self.assertEqual((self.where / f"{number}-1.mp4").read_bytes(), b"a video file")

    def test_each_of_several_files_has_its_own_moment_and_its_number_in_its_name(self):
        number = self.made(b"first", b"second")
        for file, name, content in ((2, "acme-2026-03-14-103457-2.mp4", b"second"),
                                    (1, "acme-2026-03-14-101457-1.mp4", b"first")):
            _, headers, body = self.fetch(self.given(number, file))
            self.assertEqual((headers["Content-Disposition"], body),
                             (f'attachment; filename="{name}"', content))

    def test_a_browser_that_goes_away_ends_the_sending_and_nothing_else(self):
        size = 64 * 1024 * 1024
        number = self.made(b"")
        with open(self.where / f"{number}-1.mp4", "wb") as out:
            out.truncate(size)
        opened, real = [], self.downloads.opened

        def noted(*given):
            opened.append(real(*given))
            return opened[-1]

        with mock.patch.object(self.downloads, "opened", noted):
            with socket.create_connection(("127.0.0.1", self.port), timeout=10) as peer:
                peer.sendall(f"GET {page.DOWNLOAD}{self.given(number)} HTTP/1.1\r\n"
                             f"Host: 127.0.0.1:{self.port}\r\n\r\n".encode())
                self.assertTrue(peer.recv(1000).startswith(b"HTTP/1.1 200 "))
            [(file, _)] = opened
            wait = threading.Event()
            for _ in range(1000):
                if file.closed:
                    break
                wait.wait(0.01)
        self.assertTrue(file.closed, "Windows could not remove it")
        self.assertEqual((self.where / f"{number}-1.mp4").stat().st_size, size)
        self.assertEqual(self.ask("GET", DOWNLOADS, **self.by)[0], 200, "the server goes on")


class Passes(Case):
    def test_a_pass_is_good_once_for_one_file_and_for_a_minute(self):
        number = self.made(b"first", b"second")
        given = self.given(number, 2)
        self.assertEqual(self.fetch(given)[2], b"second")
        self.assertEqual(self.turned_down(given), REFUSED, "it was used")
        early, late = self.given(number), self.given(number)
        self.clock.now += 60
        self.assertEqual(self.fetch(early)[2], b"first")
        self.clock.now += 1
        self.assertEqual(self.turned_down(late), REFUSED, "it is older than a minute")
        self.clock.now -= 1
        self.assertEqual(self.turned_down(late), REFUSED, "and was forgotten")

    def test_of_two_requests_at_the_same_moment_one_gets_the_file(self):
        """Each has found the pass before the other one takes it out, if both can."""
        number = self.made(b"a file")
        given, together, real = self.given(number), threading.Barrier(2), page._held

        def held(digests, secret):
            found = real(digests, secret)
            if secret == given:
                try:
                    together.wait(0.3)
                except threading.BrokenBarrierError:
                    pass            # the other one waits for the lock
            return found

        with mock.patch.object(page, "_held", held):
            both = [Doing(self.fetch, given) for _ in range(2)]
            self.assertTrue(all(one.ended() for one in both))
        self.assertEqual(sorted(one.answer[0] for one in both), [200, 403])

    def test_whatever_fails_is_the_same_refusal(self):
        number = self.made(b"a file")
        ticket = self.service.page.ticket()
        other = page.Access(self.clock).pass_for(("acme", number, 1))
        good = self.given(number)
        for what, given in (("no pass", ""), ("another word", "A" * 43), ("a ticket", ticket),
                            ("a key", self.key), ("of another server", other),
                            ("one digit less", good[:-1]), ("more behind it", good + "/x")):
            with self.subTest(what=what):
                self.assertEqual(self.turned_down(given), REFUSED)
        self.assertIsNotNone(self.service.page.exchange(ticket), "it is still a ticket")
        self.assertEqual(self.fetch(good)[0], 200)

        def deleted(number):
            self.assertFalse(self.downloads.delete("acme", number, "page"))

        def state(word):
            def becomes(number):
                with self.store.transaction() as db:
                    db.execute("UPDATE downloads SET state = ? WHERE number = ?", (word, number))
            return becomes

        for what, happens in (("deleted", deleted), ("being removed", state("removing")),
                              ("no longer ready", state("waiting")),
                              ("the file is gone", lambda number: files.remove(
                                  self.where / f"{number}-1.mp4"))):
            with self.subTest(what=what):
                number = self.made(b"a file")
                given = self.given(number)
                happens(number)
                self.assertEqual(self.turned_down(given), REFUSED)
        given = self.given(self.made(b"a file"))
        with mock.patch.object(downloads.files, "patiently",
                               side_effect=PermissionError(13, "Permission denied", "/a/path")):
            self.assertEqual(self.turned_down(given), REFUSED, "it cannot be opened")

    def test_only_a_browser_on_this_computer_gets_the_file_and_no_other_uses_the_pass_up(self):
        given = self.given(self.made(b"a file"))
        for headers in ({"X-Forwarded-For": "192.0.2.7"}, {"Forwarded": "for=192.0.2.7"},
                        {"Host": f"example.com:{self.port}"}):
            with self.subTest(headers=headers):
                status, answer = self.turned_down(given, **headers)
                self.assertEqual((status, answer["error"]), (403, "page_is_local"))
        self.assertEqual(self.fetch(given)[0], 200)

    def test_only_a_file_that_is_there_gets_a_pass(self):
        for state, said in (("waiting", "waits"), ("running", "is being built"),
                            ("failed", "has failed"), ("canceled", "was canceled")):
            number = self.made(state=state)
            with self.subTest(state=state):
                self.assertEqual(self.asks(number), (409, {
                    "error": "not_so",
                    "message": f"download {number} {said}: only a finished one has a file"}))
        for number in (self.made(b"a file", state="removing"), 99):
            self.assertEqual(self.asks(number), (404, {
                "error": "no_download", "message": f"acme has no download {number}"}))
        number = self.made(b"first", b"second")
        for file in (0, -1, 3, 10 ** 30):
            with self.subTest(file=file):
                self.assertEqual(self.asks(number, file), (404, {
                    "error": "no_download", "message": f"download {number} has no file {file}"}))
        for file in (None, "1", 1.0, True, [1]):
            with self.subTest(file=file):
                self.assertEqual(self.asks(number, file), (400, {
                    "error": "bad_request",
                    "message": "file is the number of one of its files, 1 for the first"}))
        self.assertEqual(self.ask("POST", f"{DOWNLOADS}/{number}/pass", {"file": 1, "name": "x"},
                                  token=OWNER), (400, {
                                      "error": "bad_request",
                                      "message": "this request takes file and not: name"}))
        self.refused((404, "no_download"), "POST", f"/v1/owner/jobs/globex/downloads/{number}/pass",
                     {"file": 1}, token=OWNER)

    def test_a_pass_is_32_random_bytes_and_is_held_as_a_digest(self):
        access = page.Access(self.clock)
        with mock.patch.object(page.secrets, "token_urlsafe", return_value="the pass") as made:
            self.assertEqual(access.pass_for(("acme", 3, 1)), "the pass")
        made.assert_called_once_with(32)
        self.assertNotIn("the pass", repr(vars(access)))
        with mock.patch.object(page.hmac, "compare_digest",
                               wraps=page.hmac.compare_digest) as compared:
            self.assertEqual(access.passed("the pass"), ("acme", 3, 1))
        self.assertTrue(compared.called, "in constant time")


class TheLog(Case):
    def test_no_line_of_the_log_and_no_refusal_holds_a_pass_or_a_path(self):
        number = self.made(b"a file")
        given = [self.given(number) for _ in range(6)]
        said = []

        def raw(line):
            """A request whose first line no browser sends. The library refuses it."""
            with socket.create_connection(("127.0.0.1", self.port), timeout=10) as peer:
                peer.sendall(f"{line}\r\nHost: 127.0.0.1:{self.port}\r\n\r\n".encode())
                while block := peer.recv(65536):
                    if line.endswith("HTTP/1.1") and " x " not in line:
                        said.append(block.decode())

        with self.assertLogs("jobos.server", "INFO") as logs:
            self.assertEqual(self.fetch(given[0])[0], 200)
            said.append(repr(self.turned_down(given[0])))
            for one, error in ((1, RuntimeError("a fault")),
                               (2, PermissionError(13, "no", str(self.where)))):
                with mock.patch.object(downloads.clock, "of", side_effect=error):
                    said.append(repr(self.turned_down(given[one])))
            files.remove(self.where / f"{number}-1.mp4")
            said.append(repr(self.turned_down(given[3])))
            raw(f"GET {page.DOWNLOAD}{given[4]} x HTTP/1.1")
            raw(f"GET {page.DOWNLOAD} {given[4]}")
            raw(f"HEAD {page.DOWNLOAD}{given[5]} HTTP/1.1")
        lines = "\n".join(logs.output)
        self.assertIn(f"GET {page.DOWNLOAD}", lines)
        self.assertIn("could not be read", lines)
        for one in given:
            self.assertNotIn(one, lines)
            self.assertNotIn(one, "".join(said))
        self.assertNotIn(str(self.where), lines + "".join(said))
        self.assertNotIn(self.where.name + "/", lines.replace(page.DOWNLOAD, ""))


if __name__ == "__main__":
    unittest.main()
