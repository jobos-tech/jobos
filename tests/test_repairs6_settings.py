"""What a command of the server says when it went on without a part of the settings file
(`jobos.server.run.command_settings`).

The server does not start beside a `server.json` that holds no settings, or beside a
setting whose value is not of its kind. A command that takes one value from the file goes
on without what the server refuses. These tests hold that it says so in one line on its
standard error, in the sentence with which the server refuses, and that what it prints and
its exit status are those of the same command beside a file that lacks that part.
"""

import contextlib
import io
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, paths, ring
from jobos.server import run, timeline
from jobos.server.store import Store

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period

MARK = b"\xef\xbb\xbf"
"""The byte order mark, as it stands in front of text in UTF-8."""

WENT_ON = ". This command went on without it.\n"
"""What follows the server's sentence in the line of a command that went on."""

CODE = re.compile(r"[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}")

REFUSED = {
    "text in another encoding": '{"listen": "192.0.2.10:9000"}'.encode("utf-16"),
    "a comma that is missing": b'{\n  "keep_video_days": 30\n  "listen": "127.0.0.1:0"\n}\n',
    "a list": b"[1]",
    "an engine that is a number": {"transcribe": {"engine": 5}},
    "an address that is a number, beside one to listen on":
        {"url": 5, "listen": "192.0.2.10:9000"},
    "several values of another kind, beside settings of their kind":
        {"listen": 8760, "url": 5, "ffmpeg": "/opt/ffmpeg/bin/ffmpeg",
         "transcribe": {"engine": "off", "model": 3}},
}
"""Settings files that the server does not start beside, by what is wrong with them: the
bytes of a file, or the settings that it holds."""

READ = {
    "no settings": {},
    "every setting of its kind":
        {"listen": "192.0.2.10:9000", "url": "http://server.example.com:9000",
         "ffmpeg": "/opt/ffmpeg/bin/ffmpeg", "transcribe": {"engine": "off"}},
    "a byte order mark in front": MARK + b'{"listen": "192.0.2.10:9000"}',
    "a key that is not known": {"later": 5, "transcribe": {"later": [1, True]}},
    # The server refuses this value when it starts, by a check of its own. No command
    # reads the setting, and the loose read leaves it where it is.
    "days of video that are no number": {"keep_video_days": "thirty"},
}
"""Settings files of which the loose read leaves nothing out."""


class Home(unittest.TestCase):
    """A server's directories in a temporary place, with a job, a computer, a recording
    and a meeting, so that every command that reads the settings comes to read them."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.out = Path(tmp.name) / "out"
        self.out.mkdir()
        patch = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.dirs = paths.prepare(paths.dirs())
        self.settings = self.dirs.config / "server.json"
        store = Store(run.store_path(self.dirs))
        try:
            store.add_job("acme", "Acme Ltd")
            client, _ = store.pair(store.invite("acme"), "laptop", "linux")
            store.record_segment(client.id, "acme", ring.segment_name("v", T0), "v", T0,
                                 1000, "0" * 64)
            self.meeting = store.set_meetings("acme", client.id, T0, [
                {"start": T0, "end": T0 + 900, "sound": "0" * 16}])["added"][0]
        finally:
            store.close()
        # No picture is cut here: what stands in for the cutting notes the ffmpeg that the
        # command took from the settings.
        self.cut_with = []
        patch = mock.patch.object(timeline, "frame", self.cut)
        patch.start()
        self.addCleanup(patch.stop)

    def cut(self, store, archive, job, at, clients, width, ffmpeg):
        self.cut_with.append(ffmpeg)
        return b"\xff\xd8 a picture"

    def commands(self):
        """Every command of the server that reads the settings and goes on without what
        it cannot use, by its name."""
        return {
            "invite": ("server", "invite", "acme"),
            "clients": ("server", "clients"),
            "frame": ("server", "frame", "acme", "-o", str(self.out / "picture.jpg")),
            "meetings": ("server", "meetings", "acme"),
            "transcript": ("server", "transcript", "acme", self.meeting),
            "transcribe": ("server", "transcribe", "acme", self.meeting),
            "engines": ("server", "engines"),
        }

    def write(self, wrote):
        """Write the settings file: these bytes, or these settings."""
        if not isinstance(wrote, bytes):
            wrote = json.dumps(wrote).encode("utf-8")
        self.settings.write_bytes(wrote)

    def sentence(self):
        """The sentence with which the server refuses to start beside the settings file
        as it is, or None where it does not refuse it."""
        try:
            run.checked_settings(self.dirs)
        except ValueError as refused:
            return str(refused)
        return None

    def run_command(self, *words):
        """`jobos` with these words: what it did, and what it wrote to its standard error.
        What it did is its exit status, what it printed, with a pairing code read as the
        word CODE, and the ffmpeg that it had a picture cut with, if it had one cut."""
        out, err = io.StringIO(), io.StringIO()
        del self.cut_with[:]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(words))
        return (code, CODE.sub("CODE", out.getvalue()), list(self.cut_with)), err.getvalue()


class Commands(Home):
    def test_a_command_that_went_on_without_what_the_server_refuses_says_so_once(self):
        """And does and prints what it does beside a file that lacks what was left out."""
        for wrong, wrote in REFUSED.items():
            for name, words in self.commands().items():
                with self.subTest(wrong=wrong, command=name):
                    self.write(wrote)
                    sentence, left = self.sentence(), run.settings(self.dirs)
                    self.assertIsNotNone(sentence, "the server starts beside this file")
                    did, said = self.run_command(*words)
                    self.write(left)
                    without, said_without = self.run_command(*words)
                    self.assertEqual(said, f"jobos: {sentence}{WENT_ON}{said_without}")
                    self.assertNotIn(WENT_ON, said_without)
                    self.assertEqual(did, without)

    def test_a_command_says_nothing_where_nothing_was_left_out(self):
        for right, wrote in READ.items():
            for name, words in self.commands().items():
                with self.subTest(right=right, command=name):
                    self.write(wrote)
                    self.assertNotIn("went on", self.run_command(*words)[1])
        self.settings.unlink()
        for name, words in self.commands().items():
            with self.subTest(right="no file", command=name):
                self.assertNotIn("went on", self.run_command(*words)[1])

    def test_the_engines_are_listed_beside_an_engine_that_is_a_number_with_the_sentence(self):
        self.write({"transcribe": {"engine": 5}})
        (code, out, _), said = self.run_command("server", "engines")
        self.assertIn("faster-whisper", out)
        self.assertEqual(said.splitlines()[0], (
            f"jobos: the settings file {self.settings} holds 5 as the setting "
            'transcribe.engine, which is written as text in double quotes, such as "off"; '
            "correct the file or remove the setting. This command went on without it."))

    def test_a_pairing_line_is_printed_beside_a_file_in_another_encoding_with_the_sentence(
            self):
        self.write('{"listen": "192.0.2.10:9000"}'.encode("utf-16"))
        (code, out, _), said = self.run_command("server", "invite", "acme")
        self.assertEqual(code, 0)
        self.assertIn("\n    jobos client join http://127.0.0.1:8760 CODE\n", out)
        self.assertEqual(said, f"jobos: the settings file {self.settings} is not text in "
                               "UTF-8; correct the file or remove it. This command went on "
                               "without it.\n")

    def test_a_setting_of_its_kind_is_used_beside_one_that_was_left_out(self):
        self.write({"listen": 8760, "url": 5, "ffmpeg": "/opt/ffmpeg/bin/ffmpeg",
                    "transcribe": {"engine": "off", "model": 3}})
        (code, _, cut_with), _ = self.run_command(*self.commands()["frame"])
        self.assertEqual((code, cut_with), (0, ["/opt/ffmpeg/bin/ffmpeg"]))
        (_, out, _), _ = self.run_command("server", "engines")
        self.assertIn("Speech recognition is turned off", out)
        self.write({"url": 5, "listen": "192.0.2.10:9000"})
        (_, out, _), _ = self.run_command("server", "invite", "acme")
        self.assertIn("\n    jobos client join http://192.0.2.10:9000 CODE\n", out)

    def test_a_pairing_line_for_an_address_of_the_persons_own_does_not_read_the_file(self):
        """With `--url` nothing is taken from the settings, so nothing was left out."""
        self.write(REFUSED["text in another encoding"])
        (code, out, _), said = self.run_command("server", "invite", "acme", "--url",
                                                "http://tower:8760")
        self.assertEqual((code, said), (0, ""))
        self.assertIn("\n    jobos client join http://tower:8760 CODE\n", out)

    def test_a_command_that_reads_no_setting_says_nothing_of_the_file(self):
        self.write(REFUSED["a list"])
        for words in (("server", "job", "list"), ("server", "clients", "--json"),
                      ("server", "timeline", "acme"), ("server", "note", "list", "acme")):
            with self.subTest(words=words):
                self.assertEqual(self.run_command(*words)[1], "")


class Read(Home):
    """The read itself, apart from any command."""

    def read(self, how):
        """What `how` gives for this home, what it printed and what it complained of."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            found = how(self.dirs)
        return found, out.getvalue(), err.getvalue()

    def test_it_gives_what_the_loose_read_gives_and_says_what_the_server_refuses(self):
        for wrong, wrote in REFUSED.items():
            with self.subTest(wrong=wrong):
                self.write(wrote)
                found, printed, said = self.read(run.command_settings)
                self.assertEqual(found, run.settings(self.dirs))
                self.assertEqual((printed, said),
                                 ("", f"jobos: {self.sentence()}{WENT_ON}"))
                self.assertEqual(len(said.splitlines()), 1, said)

    def test_it_gives_the_settings_and_says_nothing_where_the_server_refuses_nothing(self):
        for right, wrote in READ.items():
            with self.subTest(right=right):
                self.write(wrote)
                found, printed, said = self.read(run.command_settings)
                self.assertEqual(found, run.checked_settings(self.dirs))
                self.assertEqual(found, run.settings(self.dirs))
                self.assertEqual((printed, said), ("", ""))
        self.settings.unlink()
        self.assertEqual(self.read(run.command_settings), ({}, "", ""))

    def test_of_several_settings_that_were_left_out_the_one_the_server_names_is_named(self):
        self.write({"transcribe": {"model": 3, "engine": 1}, "url": 5, "listen": 8760})
        found, _, said = self.read(run.command_settings)
        self.assertEqual(found, {"transcribe": {}})
        self.assertIn(" holds 8760 as the setting listen, ", said)
        self.assertEqual(said.count(" as the setting "), 1, said)

    def test_the_loose_read_itself_says_nothing(self):
        """The setup reads with it, and prints what it printed before."""
        for wrong, wrote in REFUSED.items():
            with self.subTest(wrong=wrong):
                self.write(wrote)
                self.assertEqual(self.read(run.settings)[1:], ("", ""))
                self.assertEqual(self.read(run.client_url)[1:], ("", ""))

    def test_the_address_for_a_client_is_made_of_settings_that_were_read_already(self):
        """A command that has read the settings hands them over, and the file is not read
        a second time."""
        self.write({"url": "http://server.example.com:9000", "listen": "192.0.2.10:9000"})
        self.assertEqual(run.client_url(self.dirs), "http://server.example.com:9000")
        self.assertEqual(run.client_url(self.dirs, configured={"url": "http://tower:8760/"}),
                         "http://tower:8760")
        self.assertEqual(run.client_url(self.dirs, configured={"listen": "192.0.2.20:1"}),
                         "http://192.0.2.20:1")
        self.assertEqual(run.client_url(self.dirs, configured={}), "http://127.0.0.1:8760")
        self.assertEqual(run.client_url(self.dirs, "192.0.2.30:2",
                                        configured={"listen": "192.0.2.20:1"}),
                         "http://192.0.2.30:2")


if __name__ == "__main__":
    unittest.main()
