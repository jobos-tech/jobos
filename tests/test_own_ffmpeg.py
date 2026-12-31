"""How JobOS fetches ffmpeg itself, for a Windows without `winget` (`jobos.own_ffmpeg`).

A server on the loopback stands in for GitHub and for the place to which that sends on, and has a
small archive of the test's own. Its answers can break off, begin anew or be another file."""

import contextlib
import errno
import hashlib
import http.client
import io
import os
import random
import re
import shutil
import socket
import ssl
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from jobos import network, own_ffmpeg, own_files, paths, programs, setup
from jobos.client.recorder import needs, supervisor
from tests import company
from tests import test_setup as first_runs

FOLDER = f"ffmpeg-{own_ffmpeg.VERSION}-essentials_build"
PARTS = {"ffmpeg.exe": random.Random(1).randbytes(150_000),
         "ffprobe.exe": random.Random(2).randbytes(90_000), "LICENSE": b"the license of both"}
REST = {f"{FOLDER}/bin/ffplay.exe": b"a player", f"{FOLDER}/README.txt": b"what it is"}


def packed(more=REST):
    """An archive like that of the makers, with the entries `more` beside what is wanted."""
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in more.items():
            archive.writestr(zipfile.ZipInfo(name), content)
        for name, content in PARTS.items():
            archive.writestr(f"{FOLDER}/{'' if name == 'LICENSE' else 'bin/'}{name}", content)
    return made.getvalue()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        test = self.server.test
        begins = re.fullmatch(r"bytes=(\d+)-", self.headers.get("Range", ""))
        test.asked.append((self.path, int(begins[1]) if begins else 0))
        if self.path.startswith("/GyanD/"):
            self.send_response(302)
            self.send_header("Location", "https://files.example.com/archive?key=1")
            self.end_headers()
            return
        status, cut = test.answers.pop(0) if test.answers else (200, None)
        if status not in (200, 206):
            self.send_error(status)
            return
        first = int(begins[1]) if begins and test.ranges else 0
        self.send_response(206 if first else 200)
        self.send_header("Content-Length", str(len(test.archive) - first))
        self.end_headers()
        # Whoever finds something else than the file ends the connection.
        with contextlib.suppress(OSError):
            self.wfile.write(test.archive[first:][:cut])

    def log_message(self, *_):
        pass


class Case(unittest.TestCase):
    """`answers` are the status and the length of each answer with the archive, one after the other,
    and whole ones after the last. `asked` has each request with the byte from which on it wants
    the file, and `hosts` the server that each was for."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {
            "JOBOS_HOME": directory.name, "LOCALAPPDATA": str(Path(directory.name, "Local"))}))
        self.state = paths.prepare(paths.dirs()).state
        self.place = self.state / "ffmpeg"
        self.archive, self.answers, self.ranges = packed(), [], True
        self.asked, self.hosts, self.rows, self.waited = [], [], [], []
        self.knows(self.archive)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.test = self
        thread = threading.Thread(target=self.server.serve_forever, args=(0.05,))
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.enterContext(mock.patch.object(network, "connection", self.connection))
        # On a Windows that runs the tests, `curl` would ask the real GitHub.
        self.enterContext(mock.patch.object(network, "have_windows_ask", return_value=False))
        self.enterContext(mock.patch.object(own_ffmpeg.time, "sleep", self.waited.append))

    def knows(self, archive):
        """Have JobOS know this archive as the one that it wants."""
        self.enterContext(mock.patch.multiple(
            own_ffmpeg, BYTES=len(archive), SHA256=hashlib.sha256(archive).hexdigest()))

    def connection(self, host, seconds):
        self.hosts.append(host)
        self.assertLessEqual(seconds, 30)
        return http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=seconds)

    def bring(self):
        return own_ffmpeg.bring(self.rows.append, "win32")

    def fails(self):
        """The sentence with which it fails. Nothing is left of it then."""
        with self.assertRaises(own_ffmpeg.Failed) as raised:
            self.bring()
        self.assertEqual(os.listdir(self.state), [])
        return str(raised.exception)

    def assertThere(self):
        self.assertEqual({one.name: one.read_bytes() for one in self.place.iterdir()}, PARTS)


class Whole(Case):
    def test_the_two_programs_and_the_license_lie_where_jobos_looks(self):
        self.assertEqual(self.bring(), self.place)
        self.assertThere()
        self.assertEqual(os.listdir(self.state), ["ffmpeg"])
        with mock.patch.dict(os.environ, {"PATH": ""}):
            for name in ("ffmpeg", "ffprobe"):
                self.assertEqual(programs.find(name, "win32"), str(self.place / f"{name}.exe"))
            self.assertEqual(programs.ffprobe_for(str(self.place / "ffmpeg.exe")),
                             str(self.place / "ffprobe.exe"))

    def test_github_is_asked_for_this_one_file_and_followed_to_where_it_lies(self):
        self.bring()
        self.assertEqual(self.asked, [
            (f"/GyanD/codexffmpeg/releases/download/{own_ffmpeg.VERSION}/{FOLDER}.zip", 0),
            ("/archive?key=1", 0)])
        self.assertEqual(self.hosts, ["github.com", "files.example.com"])

    def test_it_says_how_far_it_is(self):
        self.archive = packed({"film": random.Random(3).randbytes(3_200_000)})
        self.knows(self.archive)
        self.bring()
        self.assertEqual(self.rows, [*(f"ffmpeg: fetched {have} of 3 MB." for have in range(4)),
                                     "ffmpeg: unpacking it."])

    def test_what_a_fetch_that_was_killed_has_left_goes_first(self):
        """It takes the room that this one needs."""
        self.place.mkdir()
        for name in ("ffmpeg.zip", "ffmpeg.part", "ffprobe.exe", "LICENSE"):
            (self.place / name).write_bytes(b"half")
        there, usage = [], shutil.disk_usage
        with mock.patch.object(own_ffmpeg.shutil, "disk_usage",
                               lambda at: there.append(os.listdir(at)) or usage(at)):
            self.bring()
        self.assertEqual(there, [[]])
        self.assertThere()

    def test_what_somebody_else_has_put_there_stays(self):
        self.place.mkdir()
        (self.place / "ffplay.exe").write_bytes(b"theirs")
        self.answers = [(404, None)]
        with self.assertRaises(own_ffmpeg.Failed):
            self.bring()
        self.assertEqual(os.listdir(self.place), ["ffplay.exe"])
        self.bring()
        self.assertEqual({one.name for one in self.place.iterdir()}, {"ffplay.exe", *PARTS})

    def test_what_it_writes_is_known_as_jobos_own(self):
        """Also in the middle of it, where a program that is killed leaves it."""
        seen = set()

        def look(row):
            seen.update((Path(one.path).name, one.what) for one in own_files.walk(paths.dirs())
                        if Path(one.path).is_relative_to(self.place))

        remove = own_ffmpeg.files.remove
        with mock.patch.object(own_ffmpeg.files, "remove",
                               lambda path: (look(""), remove(path))):
            own_ffmpeg.bring(look, "win32")
        look("")
        self.assertEqual({what for _name, what in seen}, {own_files.Class.WORKING})
        self.assertEqual({name for name, _what in seen},
                         {"ffmpeg", "ffmpeg.zip", "ffmpeg.part", *PARTS})


class FromTheQuestion(Case):
    """The step of the setup, with the fetch itself and no stand-in for it."""

    def test_after_one_enter_the_recorder_has_its_ffmpeg(self):
        person = first_runs.Person([None])
        self.enterContext(mock.patch.dict(os.environ, {"PATH": ""}))
        with contextlib.redirect_stdout(io.StringIO()) as said, mock.patch.object(
                needs, "listed", lambda ffmpeg, what: {"libx264", "libopus", "ddagrab", "gdigrab"}):
            self.assertTrue(setup.Setup(person, None, system="win32").check())
        self.assertEqual(person.questions, ["Fetch it now?"])
        self.assertTrue(said.getvalue().endswith(
            f"ffmpeg 9.1 is in {self.place}.\nThis computer has what the recorder needs.\n"))
        self.assertThere()
        with mock.patch.object(programs, "sys", mock.Mock(platform="win32")):
            self.assertIsNone(supervisor.cannot_start(supervisor.load_config()))


class Broken(Case):
    def test_a_connection_that_breaks_off_goes_on_where_it_was(self):
        self.answers = [(200, 70_000), (206, 50_000), (206, None)]
        self.bring()
        self.assertThere()
        self.assertEqual([first for path, first in self.asked if path == "/archive?key=1"],
                         [0, 70_000, 120_000])
        self.assertEqual(self.waited, [1, 1])
        self.assertIn("ffmpeg: waiting for the network.", self.rows)

    def test_a_server_that_gives_no_part_of_a_file_begins_anew(self):
        self.answers, self.ranges = [(200, 70_000)], False
        self.bring()
        self.assertThere()

    def test_it_is_given_up_once_nothing_more_comes(self):
        self.answers = [(200, 70_000), *[(206, 0)] * 9]
        self.assertEqual(self.fails(), "ffmpeg could not be fetched from files.example.com: the "
                                       "connection was cut")
        self.assertEqual(self.waited, [1, 2, 4, 8, 16])

    def test_a_server_that_begins_anew_and_gets_no_farther_is_given_up_too(self):
        self.answers, self.ranges = [(200, 70_000)] * 9, False
        self.fails()
        self.assertEqual(self.waited, [1, 2, 4, 8, 16])

    def test_an_error_between_two_pieces_ends_nothing(self):
        self.answers = [(200, 70_000), (503, None), (206, None)]
        self.bring()
        self.assertThere()
        self.assertEqual(self.waited, [1, 2])

    def test_where_nothing_has_come_yet_nobody_waits(self):
        self.answers = [(404, None)]
        self.assertEqual(self.fails(), "ffmpeg could not be fetched from files.example.com: it "
                                       "answered 404 Not Found")
        self.assertEqual(self.waited, [])

    def test_a_ctrl_c_leaves_nothing(self):
        def pressed(row):
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            own_ffmpeg.bring(pressed, "win32")
        self.assertEqual(os.listdir(self.state), [])


class Another(Case):
    """What comes is not the file."""

    OTHER = ("ffmpeg could not be fetched: what files.example.com gave is another file than the "
             "one that JobOS knows")

    def test_a_digest_that_does_not_fit(self):
        """Nothing of it is unpacked."""
        self.archive = self.archive[:-1] + b"!"
        with mock.patch.object(own_ffmpeg.zipfile, "ZipFile",
                               side_effect=AssertionError("it was opened")):
            self.assertEqual(self.fails(), self.OTHER)

    def test_a_page_in_the_place_of_the_file(self):
        """As a proxy sends one that lets nobody through. It says at once that it is shorter."""
        self.archive = b"<html>Ask your administrator.</html>"
        self.assertEqual(self.fails(), self.OTHER)
        self.assertEqual((len(self.asked), self.waited), (2, []))

    def says_no_length(self):
        """Have the server send the file as some proxies pass one on."""
        def without(handler, name, value):
            if name != "Content-Length":
                send(handler, name, value)

        send = Handler.send_header
        self.enterContext(mock.patch.object(Handler, "send_header", without))

    def test_the_file_itself_need_not_say_how_long_it_is(self):
        self.says_no_length()
        self.bring()
        self.assertThere()

    def test_a_file_that_is_longer_and_does_not_say_so(self):
        """It is not taken to its end, which need not come."""
        self.says_no_length()
        self.archive += bytes(5_000_000)
        with mock.patch.object(own_ffmpeg.hashlib, "file_digest",
                               side_effect=AssertionError("it was read to its end")):
            self.assertEqual(self.fails(), self.OTHER)

    def test_no_name_in_the_archive_leads_out_of_the_directory(self):
        """Not the names in the archive are written, but those that JobOS gives."""
        outside = [f"{up}{name}" for up in ("../", "../../", "/", "C:/", "..\\", "")
                   for name in ("ffmpeg.exe", "planted")]
        self.archive = packed({**dict.fromkeys(outside, b"planted"),
                               f"{FOLDER}/bin/../../../ffmpeg.exe": b"planted"})
        self.knows(self.archive)
        self.bring()
        self.assertThere()
        home = Path(os.environ["JOBOS_HOME"])
        self.assertEqual({one.name for one in home.rglob("*") if one.is_file()}, set(PARTS))


class NoWay(Case):
    """Why nothing comes, as a person reads it."""

    def why(self, error):
        made = mock.Mock(sock=None, **{"connect.side_effect": error})
        with mock.patch.object(network, "connection", return_value=made):
            said = self.fails()
        made.close.assert_called()
        return said.removeprefix("ffmpeg could not be fetched from github.com: ")

    def test_the_words(self):
        refused = ssl.SSLCertVerificationError(1, "[SSL: CERTIFICATE_VERIFY_FAILED] and more")
        refused.verify_message = "unable to get local issuer certificate"
        for error, words in (
                (TimeoutError("timed out"), f"no answer in {own_ffmpeg.SECONDS} seconds"),
                (socket.gaierror(11001, "getaddrinfo failed"),
                 "its address was not found, as without a network"),
                (refused, "its certificate was refused: unable to get local issuer certificate"),
                (OSError("Tunnel connection failed: 407 Proxy Authentication Required"),
                 "Tunnel connection failed: 407 Proxy Authentication Required"),
                (OSError(None, "Python cannot speak to the proxy that is set here"),
                 "Python cannot speak to the proxy that is set here"),
                (ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused"),
                 "Connection refused"),
                (http.client.BadStatusLine("220 ready"), "the connection was cut"),
                (ssl.SSLEOFError(8, "EOF occurred in violation of protocol"),
                 "the connection was cut"),
                (ConnectionResetError(), "the connection was cut")):
            with self.subTest(words):
                self.assertEqual(self.why(error), words)

    def test_an_address_that_sends_on_for_ever_is_left(self):
        def sends_on(handler):
            self.asked.append(handler.path)
            if len(self.asked) > 50:
                handler.send_error(404)         # else this would not end where it is followed
                return
            handler.send_response(302)
            handler.send_header("Location", "https://github.com/GyanD/again")
            handler.end_headers()

        with mock.patch.object(Handler, "do_GET", sends_on):
            self.assertIn("it sends on again and again", self.fails())
        self.assertEqual(len(self.asked), own_ffmpeg.HOPS)


class OnTheDisk(Case):
    def test_without_the_room_nothing_is_asked_for(self):
        free = shutil._ntuple_diskusage(10 ** 12, 10 ** 12, own_ffmpeg.ROOM - 1)
        with mock.patch.object(own_ffmpeg.shutil, "disk_usage", return_value=free):
            said = self.fails()
        self.assertEqual(said, (
            "ffmpeg could not be fetched: there is too little room for it. 340 MB are free on the "
            f"disk of {self.state}, and 341 MB are needed until it is unpacked"))
        self.assertEqual(self.asked, [])
        with mock.patch.object(own_ffmpeg.shutil, "disk_usage",
                               return_value=free._replace(free=own_ffmpeg.ROOM)):
            self.bring()
        self.assertThere()

    def test_a_disk_that_fills_while_it_comes(self):
        """The connection is not to blame, and is not made anew."""
        real = open

        def full(path, *how, **more):
            made = real(path, *how, **more)
            if Path(path).name == "ffmpeg.zip":
                self.addCleanup(made.close)
                made = mock.MagicMock(wraps=made, **{
                    "write.side_effect": OSError(errno.ENOSPC, "No space left on device"),
                    "tell.return_value": 0})
                made.__enter__.return_value = made
                made.__exit__.side_effect = lambda *_: made._mock_wraps.close()
            return made

        with mock.patch.object(own_ffmpeg, "open", full, create=True):
            self.assertEqual(self.fails(), "ffmpeg could not be fetched: the disk is full")
        self.assertEqual(len(self.asked), 2)

    def test_one_that_is_full_when_it_is_unpacked(self):
        with mock.patch.object(own_ffmpeg.shutil, "copyfileobj",
                               side_effect=OSError(errno.ENOSPC, "No space left on device")):
            self.assertEqual(self.fails(), "ffmpeg could not be fetched: the disk is full")

    def test_a_place_that_the_system_refuses(self):
        self.place.write_bytes(b"a file of somebody else")
        with self.assertRaisesRegex(own_ffmpeg.Failed, re.escape(str(self.place)) + ".* cannot"):
            self.bring()
        self.assertEqual(self.place.read_bytes(), b"a file of somebody else")


class ThroughAProxy(unittest.TestCase):
    """With the connections that JobOS makes, to a proxy that opens them and closes them again with
    a certificate of the company's own, whose authority the system knows."""

    def test_it_goes_the_way_of_every_other_request(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        archive, authority = packed(), company.Authority(older=True)
        proxy = company.Proxy(self, Path(directory.name), authority, answer=archive)
        store = Path(directory.name, "store.pem")
        store.write_text(authority.pem, encoding="ascii")
        with mock.patch.dict(os.environ, {
                "JOBOS_HOME": str(Path(directory.name, "home")), "SSL_CERT_FILE": str(store),
                "HTTPS_PROXY": proxy.address, "https_proxy": proxy.address, "NO_PROXY": "",
                "no_proxy": ""}), mock.patch.multiple(
                    own_ffmpeg, BYTES=len(archive), SHA256=hashlib.sha256(archive).hexdigest()):
            paths.prepare(paths.dirs())
            place = own_ffmpeg.bring(lambda row: None)
        self.assertEqual((place / "ffmpeg.exe").read_bytes(), PARTS["ffmpeg.exe"])
        self.assertEqual([line.rpartition(" ")[0] for line in proxy.told],
                         ["CONNECT github.com:443"])
        self.assertEqual(proxy.asked, [
            "github.com GET " + own_ffmpeg.ADDRESS.removeprefix("https://github.com")
            + " HTTP/1.1"])


class OnANewWindows(Case):
    """Python knows an authority there once Windows itself has needed it, and only in a connection
    that is made after that."""

    def bring_there(self, refusals, windows=True):
        """`refusals` has a host for each connection to it that refuses the certificate, and does so
        however often it is tried."""
        refused = ssl.SSLCertVerificationError(1, "and more")
        refused.verify_message = "unable to get local issuer certificate"
        self.had_asked, connection = [], self.connection
        left = list(refusals)

        def made(host, seconds):
            one = connection(host, seconds)
            if host in left:
                left.remove(host)
                one.connect = mock.Mock(side_effect=refused)
            return one

        def asks(address, seconds, over, straight):
            self.had_asked.append(address)
            return windows

        with mock.patch.object(network, "connection", made), \
                mock.patch.object(network, "have_windows_ask", asks):
            return self.bring()

    def test_windows_is_had_to_ask_and_then_it_goes_on(self):
        self.bring_there(["github.com", "files.example.com"])
        self.assertThere()
        self.assertEqual(self.had_asked, ["github.com", "files.example.com"])

    def test_a_certificate_that_is_refused_after_that_too_is_refused(self):
        with self.assertRaisesRegex(own_ffmpeg.Failed, "from github.com: its certificate was ref"):
            self.bring_there(["github.com"] * 2)
        self.assertEqual(self.had_asked, ["github.com"])

    def test_no_other_system_has_that_way(self):
        with self.assertRaises(own_ffmpeg.Failed):
            self.bring_there(["github.com"], windows=False)


class TheRelease(unittest.TestCase):
    def test_one_file_is_named_with_its_size_and_its_digest(self):
        self.assertEqual(own_ffmpeg.ADDRESS, (
            "https://github.com/GyanD/codexffmpeg/releases/download/9.1/"
            "ffmpeg-9.1-essentials_build.zip"))
        self.assertEqual(own_ffmpeg.BYTES, 119_467_219)
        self.assertEqual(own_ffmpeg.SHA256,
                         "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd")


if __name__ == "__main__":
    unittest.main()
