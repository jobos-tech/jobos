"""The feeder of a GNOME desktop that tells its windows: how it reads the pictures of a share, and
what it writes while a window of the list is there and afterward.

A small program stands in for GStreamer and writes what `gdppay` does, a thread for the holder of
the share, and `x_stand_in.Bus` for the session bus with the extension.
"""

import contextlib
import io
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import files
from jobos.client import front_log, recorder
from jobos.client.recorder import (counted, front, front_gnome, gnome, gnome_extension, linux,
                                   shared)
from tests import test_recorder_linux as stand_ins
from tests import test_recorder_wayland as passes
from tests import x_stand_in
from tests.test_front_gnome import told, window
from tests.test_front_windows_feeder import until
from tests.test_front_x11_feeder import Encoder

SIZE = 64, 48
SCREEN = 0, 0, 640, 480
STREAM = linux.Stream(46)
HEAD = """
import os, signal, struct, sys, time
out = sys.stdout.buffer
def packet(kind, held=b""):
    out.write(struct.pack(">2x2xHI52x", kind, len(held)) + held)
    out.flush()
def form(width, height):
    packet(2, b"video/x-raw, format=(string)NV12, max-width=(int)9999, width=(int)%d, "
              b"height=(int)%d, framerate=(fraction)10/1\\0" % (width, height))
def picture(value, size=64 * 48 * 3 // 2):
    packet(1, bytes([value]) * size)
packet(10318, b"what begins a stream")
"""
"""What every stand-in for GStreamer begins with."""

STILL = "form(64, 48)\nwhile True:\n    picture(20)\n    time.sleep(0.02)\n"
"""A screen that stands still, of which GStreamer repeats the picture."""

SHOWS = """
    # Each picture is white while the window is there and black otherwise, and is handed over late.
    # One letter stands in the second file for each start of this program.
    with open(sys.argv[2], "a") as starts:
        starts.write("x")
    form(64, 48)
    pictures = []
    while True:
        pictures.append(200 if os.path.exists(sys.argv[1]) else 20)
        if len(pictures) > 10:
            picture(pictures.pop(0))
        time.sleep(0.02)
"""

WITHOUT, WITH = (bytes([value]) * (64 * 48 * 3 // 2) for value in (20, 200))
PLAIN = front.plain(*SIZE)


def streams(body, *words):
    """The command of a stand-in for GStreamer."""
    return [sys.executable, "-B", "-c", HEAD + textwrap.dedent(body), *map(str, words)]


@unittest.skipUnless(sys.platform == "linux", "GNOME is a desktop of Linux")
class Case(unittest.TestCase):
    def setUp(self):
        # A test that this computer held up for a while is not a computer that slept.
        self.enterContext(mock.patch.object(shared, "SLEPT_SECONDS", 3600.0))
        self.enterContext(mock.patch.object(shared, "REPEAT_SECONDS", 0.2))
        self.command, self.commands, self.sizes = streams(STILL), {}, []
        self.enterContext(mock.patch.object(gnome, "pipeline", self.pipeline))

    def pipeline(self, _fd, stream, _fps, size=None):
        """The program for a stream: its own one in `commands`, where it has one."""
        self.sizes.append(size)
        found = self.commands.get(stream.node, self.command)
        return found(size) if callable(found) else found


class Pictures(Case):
    """`Share`, which reads the stream."""

    def share(self, body, *words, shape=None):
        self.command = streams(body, *words)
        share = gnome.Share(os.open(os.devnull, os.O_RDONLY), linux.Stream(46), "10", shape)
        self.addCleanup(share.close)
        return share

    def test_the_pictures_come_with_their_size_and_equal_ones_are_one(self):
        share = self.share("form(64, 48)\nfor value in (7, 7, 7, 8): picture(value)\n"
                           "time.sleep(600)")
        self.assertEqual(share.measured(60), SIZE)
        self.assertTrue(until(lambda: share.count == 2))
        self.assertEqual(share.newest(2, 0), (bytes([8]) * len(PLAIN), 2))
        self.assertTrue(share.delivered)
        self.assertIsNone(share.over)

    def test_a_picture_of_any_size_reaches_the_encoder_with_even_sides_and_no_padding(self):
        """GStreamer makes the length of a row a multiple of four, and the number of rows even."""
        for (width, height), size in (((64, 48), (64, 48)), ((66, 50), (66, 50)),
                                      ((67, 51), (66, 50)), ((65, 48), (64, 48)),
                                      ((64, 49), (64, 48))):
            with self.subTest(width=width, height=height):
                row, rows = width + -width % 4, height + height % 2
                share = self.share(f"""
                    form({width}, {height})
                    # Each byte tells its row. What lies beside the picture is 255.
                    rows = [bytes([n % 200]) * {width} + b"\\xff" * {row - width} for n in
                            range({rows})]
                    colors = [bytes([n]) * {width} + b"\\xff" * {row - width}
                              for n in range({rows // 2})]
                    packet(1, b"".join(rows + colors))
                    time.sleep(600)""")
                self.assertEqual(share.measured(60), size)
                self.assertTrue(until(lambda: share.count))
                wide, high = size
                self.assertEqual(bytes(share.picture), b"".join(
                    bytes([n % 200]) * wide for n in range(high)) + b"".join(
                    bytes([n]) * wide for n in range(high // 2)))
                self.assertEqual(len(share.picture), len(front.plain(*size)))

    def over(self, share):
        self.assertTrue(until(lambda: share.newest(share.count, 0) and share.over, 20))
        # Without a fault of its own it waits for what GStreamer says at its end.
        self.assertTrue(share.fault or until(lambda: share.process.poll() is not None, 20))
        return share.over, share.why()

    def test_pictures_of_another_size_end_it_before_one_of_them_is_there(self):
        share = self.share("form(64, 48); picture(7); form(64, 48); picture(8)\n"
                           "form(66, 48); picture(9, 68 * 48 * 3 // 2); time.sleep(600)")
        self.assertEqual(self.over(share),
                         (linux.NEW_FILE, "the pictures have another size now"))
        self.assertEqual(share.picture, bytes([8]) * len(PLAIN))
        # So do those of a stream that begins with another size than the file has.
        share = self.share(STILL, shape=(66, 48))
        self.assertEqual(self.over(share),
                         (linux.NO_PICTURE, "the pictures have another size now"))

    def test_a_stream_that_is_not_what_it_says_ends_it(self):
        for body in ("form(64, 48); picture(7, 100)", "form(64, 48); picture(7, 0)",
                     "picture(7)", "picture(7, 0)"):
            share = self.share(body + "\ntime.sleep(600)")
            self.assertEqual(self.over(share), (
                linux.NO_PICTURE, "a picture has another length than its size asks for"), body)
        for form in (b"video/x-raw, format=(string)NV12", b"video/x-raw, width=(int)64",
                     b"video/x-raw, width=(int)0, height=(int)48", b""):
            share = self.share(f"packet(2, {form!r}); time.sleep(600)")
            self.assertEqual(self.over(share), (
                linux.NO_PICTURE, "the stream does not say how large its pictures are"), form)

    def test_a_fault_that_nobody_thought_of_ends_it_too(self):
        with mock.patch.object(gnome.Share, "measure", side_effect=MemoryError):
            share = self.share(STILL)
            self.assertEqual(self.over(share), (linux.NO_PICTURE, "MemoryError"))

    def test_the_end_of_gstreamer_ends_it_with_what_that_said(self):
        share = self.share("form(64, 48); picture(7); print('no such node', file=sys.stderr)")
        self.assertEqual(self.over(share), (linux.NEW_FILE, "no such node"))
        share = self.share("print('no element', file=sys.stderr); sys.exit(1)")
        self.assertIsNone(share.measured(60))
        self.assertEqual(self.over(share), (linux.NO_PICTURE, "no element"))

    def test_a_stream_that_falls_silent_after_a_picture_ends_it(self):
        with mock.patch.object(linux, "SLEPT_SECONDS", 0.5):
            share = self.share("form(64, 48); time.sleep(600)")
            self.assertEqual(share.measured(60), SIZE)
            time.sleep(0.7)
            share.newest(0, 0)
            self.assertIsNone(share.over)       # the first one has longer
            share = self.share("form(64, 48); picture(7); time.sleep(600)")
            self.assertEqual(self.over(share), (linux.NEW_FILE, "nothing comes any more"))
            share = self.share(STILL)
            self.assertTrue(until(lambda: share.count))
            time.sleep(0.7)
            share.newest(1, 0)
            self.assertIsNone(share.over)       # it repeats its picture

    def test_a_silence_counts_only_while_somebody_listened(self):
        awake, passed = linux.awake, [0.0]
        with mock.patch.object(linux, "awake", lambda: awake() + passed[0]):
            share = self.share("form(64, 48); picture(7); time.sleep(600)")
            self.assertTrue(until(lambda: share.count))
            share.newest(1, 0)
            for seconds, over in ((1, None), (30, None), (1, None), (1, None), (1, None),
                                  (1.4, linux.NEW_FILE)):
                passed[0] += seconds
                share.newest(1, 0)
                self.assertEqual(share.over, over)

    def test_what_was_heard_while_nobody_looked_is_no_later_than_the_look(self):
        """The time without a look would else be added to it, and a silence be found by as much
        later."""
        awake, passed = linux.awake, [0.0]
        with mock.patch.object(linux, "awake", lambda: awake() + passed[0]):
            share = self.share("form(64, 48); picture(7); time.sleep(600)")
            self.assertTrue(until(lambda: share.count))
            share.newest(1, 0)
            passed[0] += 30
            share.heard = linux.awake()     # as the thread that reads the stream has it
            for over in (None, None, None, linux.NEW_FILE):
                share.newest(1, 0)
                passed[0] += 1.3
                share.newest(1, 0)
                self.assertEqual(share.over, over)

    def test_the_size_is_waited_for_no_longer_than_is_said(self):
        share = self.share("time.sleep(600)")
        began = time.monotonic()
        self.assertIsNone(share.measured(0.3))
        self.assertTrue(0.25 < time.monotonic() - began < 30)

    def test_gstreamer_gets_the_connection_and_the_feeder_keeps_none_of_it(self):
        reading, writing = os.pipe()
        os.close(writing)
        self.command = streams(f"os.fstat({reading}); form(64, 48); time.sleep(600)")
        share = gnome.Share(reading, linux.Stream(46), "10")
        self.addCleanup(share.close)
        self.assertEqual(share.measured(60), SIZE)
        self.assertRaises(OSError, os.fstat, reading)


class Streams(unittest.TestCase):
    """What the holder of a share tells a feeder."""

    def test_a_stream_has_the_place_that_the_portal_tells(self):
        self.assertEqual(linux.Stream.told(46, {"position": (1920, -30), "size": (1280, 720)}),
                         linux.Stream(46, (1920, -30, 1280, 720)))
        for about in ({}, {"size": (1280, 720)}, {"position": (0, 0)}, {"position": 7, "size": 7},
                      {"position": (0, 0), "size": ("wide", "high")}):
            self.assertEqual(linux.Stream.told(46, about), linux.Stream(46), about)

    def handed(self, send):
        ours, theirs = socket.socketpair()
        with ours, theirs:
            send(ours)
            fd, found = linux.receive_streams(theirs)
        os.close(fd)
        return found

    @unittest.skipUnless(hasattr(socket, "send_fds"), "Windows hands no open file over")
    def test_a_feeder_gets_every_stream_with_its_place(self):
        for given in ([linux.Stream(46, SCREEN)], [linux.Stream(46)],
                      [linux.Stream(46, None, 1234)],
                      [linux.Stream(46, SCREEN), linux.Stream(47, (640, 0, 64, 48))]):
            self.assertEqual(self.handed(lambda to, given=given: linux.send_remote(
                to, os.open(os.devnull, os.O_RDONLY), given)), given)

    @unittest.skipUnless(hasattr(socket, "send_fds"), "Windows hands no open file over")
    def test_and_the_one_of_a_holder_from_before_an_update(self):
        for said, found in ((b"46", [linux.Stream(46)]),
                            (b"[[46, [0, 0, 64, 48]], [47, null]]",
                             [linux.Stream(46, (0, 0, 64, 48)), linux.Stream(47)])):
            def send(to, said=said):
                fd = os.open(os.devnull, os.O_RDONLY)
                socket.send_fds(to, [said], [fd])
                os.close(fd)
            self.assertEqual(self.handed(send), found)


class Pipeline(unittest.TestCase):
    def test_it_reads_as_the_other_one_does_and_leaves_the_pictures_as_they_are(self):
        words = gnome.pipeline(7, STREAM, "15")
        others = linux.pipeline(7, STREAM, "15", "3", "27", "fast")
        # But for the first picture, which the other one leaves out. Here it can stay, because a
        # picture has the time at which it comes, however many there are.
        others = " ".join(others).replace(" ! identity drop-buffer-flags=discont", "").split()
        same = others.index("videoconvert") + 1
        self.assertEqual(words[:same], others[:same])
        self.assertEqual(words[same:], [
            "!", "video/x-raw,format=NV12,colorimetry=bt709", "!", "gdppay",
            "!", "fdsink", "fd=1", "sync=false"])
        self.assertEqual(
            gnome.pipeline(7, STREAM, "15", (640, 480)),
            [*words[:same - 2], "!", "videoscale", "!", "video/x-raw,width=640,height=480",
             *words[same - 2:]])

    def test_the_words_without_which_a_reader_can_stay_behind(self):
        """As a live source it is late with every picture by the age of the first one, and begins
        with minutes of copies where its own clock jumps."""
        self.assertEqual(" ".join(gnome.pipeline(7, STREAM, "15")).split(" ! video/x-raw,")[0], (
            "gst-launch-1.0 -q pipewiresrc fd=7 path=46 do-timestamp=true keepalive-time=100 "
            "stream-properties=props,stream.is-live=false,node.dont-fallback=true,"
            "node.dont-reconnect=true "
            "! videorate skip-to-first=true max-duplication-time=1000000000"))

    def test_no_time_is_filled_with_copies_of_an_old_picture(self):
        """With the real GStreamer: a picture, fifteen seconds of nothing, and two seconds of
        pictures, on a clock that began a quarter of an hour before."""
        if not shutil.which("gst-launch-1.0") or not shutil.which("gst-inspect-1.0"):
            self.skipTest("needs GStreamer")
        for element in ("concat", "videotestsrc", "videorate", "videoconvert", "gdppay"):
            if subprocess.run(["gst-inspect-1.0", "--exists", element]).returncode:
                self.skipTest(f"needs GStreamer's {element}")
        after_the_source = gnome.pipeline(0, STREAM, 10)
        parts = []
        for count, seconds in ((1, 900), (20, 915)):
            parts += ["videotestsrc", f"num-buffers={count}",
                      f"timestamp-offset={seconds * 10 ** 9}",
                      "!", "video/x-raw,width=16,height=16,framerate=10/1", "!", "both."]
        stream = subprocess.check_output(
            ["gst-launch-1.0", "-q", "concat", "name=both", "adjust-base=false",
             *after_the_source[after_the_source.index("!"):], *parts],
            stdin=subprocess.DEVNULL, timeout=120)
        pictures = at = 0
        while at < len(stream):
            kind, length = gnome.PACKET.unpack_from(stream, at)
            pictures += kind == gnome.PICTURE
            at += gnome.PACKET.size + length
        self.assertIn(pictures, (20, 21, 22))


class Reader(Encoder):
    """What reads the feeder's pictures, of any size. What stands around them in the stream is
    shorter."""

    def write(self, data):
        if len(data) > 1000:
            self.pictures.append(bytes(data))
        if self.over:
            raise BrokenPipeError


class Program(Case):
    """The program `desktop`, with a holder and an extension."""

    def setUp(self):
        super().setUp()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.front = self.root / "front"
        self.shown, self.starts = self.root / "shown", self.root / "starts"
        self.enterContext(mock.patch.dict(os.environ))
        self.bus = x_stand_in.Bus()
        self.addCleanup(self.bus.close)
        os.environ["DBUS_SESSION_BUS_ADDRESS"] = self.bus.address
        self.command = streams(SHOWS, self.shown, self.starts)
        self.streams, self.given = [linux.Stream(46, SCREEN)], 0
        self.address = str(self.root / "holder.sock")
        self.holder = socket.socket(socket.AF_UNIX)
        self.holder.bind(self.address)
        self.holder.listen()
        threading.Thread(target=self.hold, daemon=True).start()
        self.addCleanup(self.holder.close)
        self.addCleanup(self.holder.shutdown, socket.SHUT_RDWR)
        files.write_json(self.front / "list.json", {"apps": ["vault"], "titles": []})
        self.hide()

    def hold(self):
        while True:
            try:
                client, _ = self.holder.accept()
            except OSError:
                return
            with client:
                linux.send_remote(client, os.open(os.devnull, os.O_RDONLY), self.streams)
                self.given += 1

    def show(self, box=(0, 0, 40, 30)):
        self.shown.touch()
        self.bus.windows = told(window("editor"), window("vault", number=2, box=box))

    def hide(self):
        self.shown.unlink(missing_ok=True)
        self.bus.windows = told(window("editor"))

    def said(self):
        return shared.read(self.front / "now.json")

    def run_it(self, pipe=None, *more):
        """Run the feeder until it ends. Returns its exit code. What it says is in `complaints`."""
        self.complaints = io.StringIO()
        with mock.patch.object(gnome.sys, "stdout", mock.Mock(buffer=pipe or io.BytesIO())), \
                contextlib.redirect_stderr(self.complaints):
            return gnome.desktop(self.address, str(self.front), "10", *more)

    def feed(self, *more):
        """Run it beside the test. The pictures that it writes, as they come; its exit code is in
        `code` at the end."""
        self.encoder, self.code = Reader(), []
        self.feeder = threading.Thread(
            target=lambda: self.code.append(self.run_it(self.encoder, *more)), daemon=True)

        def end():
            self.encoder.over = True
            self.feeder.join(10)
        self.addCleanup(end)
        self.feeder.start()
        return self.encoder.pictures

    def comes(self, true, seconds=30):
        """Whether something comes true while the feeder runs."""
        until(lambda: true() or not self.feeder.is_alive(), seconds)
        return bool(true())

    def ends(self):
        """The exit code of a feeder that ends by itself. The test fails where it goes on."""
        self.feed()
        self.assertTrue(self.comes(lambda: self.code), "the feeder goes on")
        return self.code[0]


class Film(Program):
    def test_a_window_of_the_list_is_in_no_picture_and_the_film_goes_on_after_it(self):
        pictures = self.feed()
        self.assertTrue(self.comes(lambda: len(pictures) > 2))
        for number in (2, 3):
            self.show()
            begun = len(pictures)
            self.assertTrue(self.comes(lambda: PLAIN in pictures[begun:]))
            self.assertTrue(self.comes(lambda: self.said().get("left_out") == ["vault"]))
            time.sleep(0.4)
            self.hide()
            gone = len(pictures)
            self.assertTrue(self.comes(lambda: WITHOUT in pictures[gone:]))
            # GStreamer was started anew, with a connection of its own.
            self.assertEqual((self.starts.read_text(), self.given), ("x" * number, number))
        self.assertEqual(set(pictures), {WITHOUT, PLAIN})

    def test_what_lies_on_another_screen_makes_nothing_plain(self):
        self.show(box=(700, 0, 40, 30))
        pictures = self.feed()
        self.assertTrue(self.comes(lambda: len(pictures) > 4))
        self.assertEqual(set(pictures), {WITH})

    def test_where_the_portal_does_not_say_which_screen_it_is_every_window_counts(self):
        self.streams = [linux.Stream(46)]
        self.show(box=(-5000, 9000, 40, 30))
        pictures = self.feed()
        self.assertTrue(self.comes(lambda: len(pictures) > 4))
        self.assertEqual(set(pictures), {PLAIN})

    def test_a_window_that_closes_while_the_share_begins_is_in_no_picture(self):
        """GStreamer takes its first picture while the window is there, and hands it over when that
        has gone for longer than a picture can show it."""
        self.command = streams("""
            there = os.path.exists(sys.argv[1])
            with open(sys.argv[2], "a") as starts:
                starts.write("x")
            while there and os.path.exists(sys.argv[1]):
                time.sleep(0.02)
            time.sleep(2 * there)
            form(64, 48)
            while True:
                picture(200 if there else 20)
                time.sleep(0.02)
        """, self.shown, self.starts)
        self.show()
        pictures = self.feed()
        self.assertTrue(self.comes(self.starts.exists))
        self.hide()
        self.assertTrue(self.comes(lambda: WITHOUT in pictures))
        self.assertEqual(set(pictures), {PLAIN, WITHOUT})
        self.assertEqual(self.starts.read_text(), "xx")

    def test_the_windows_are_told_before_the_first_picture_is_taken(self):
        """One that closes in between is known, also where the judge's own thread is late."""
        share = gnome.Share

        def begins(*words):
            self.hide()
            return share(*words)
        self.show()
        with mock.patch.object(front.Judge, "watch", lambda _judge: None), \
                mock.patch.object(gnome, "Share", begins):
            pictures = self.feed()
            self.assertTrue(self.comes(lambda: WITHOUT in pictures))
        self.assertEqual(self.starts.read_text(), "xx")

    def test_a_still_screen_is_written_again_after_a_while(self):
        self.command = streams(STILL)
        pictures = self.feed()
        self.assertTrue(self.comes(lambda: len(pictures) > 3))
        self.assertEqual(set(pictures), {WITHOUT})

    def test_an_extension_that_fails_makes_the_film_plain_and_is_given_up_in_the_end(self):
        pictures = self.feed()
        self.assertTrue(self.comes(lambda: WITHOUT in pictures))
        begun = len(pictures)
        with mock.patch.object(gnome, "FAILING_SECONDS", 2):
            self.shown.touch()
            self.bus.windows = OSError("it broke")
            self.assertTrue(self.comes(lambda: self.code))
        self.assertEqual(self.code, [linux.NOT_TOLD])
        self.assertIn(PLAIN, pictures[begun:])
        self.assertNotIn(WITH, pictures)

    def test_one_that_fails_from_the_start_has_the_same_time(self):
        self.bus.windows = OSError("it is busy")
        with mock.patch.object(gnome, "FAILING_SECONDS", 2):
            pictures = self.feed()
            self.assertTrue(self.comes(lambda: self.code))
        self.assertEqual((self.code, set(pictures)), ([linux.NOT_TOLD], {PLAIN}))

    def test_one_that_fails_for_a_moment_is_not_given_up(self):
        pictures = self.feed()
        self.assertTrue(self.comes(lambda: WITHOUT in pictures))
        self.bus.windows = OSError("it broke")
        self.assertTrue(self.comes(lambda: PLAIN in pictures))
        time.sleep(2.5)     # the feeder asks itself once a second whether it goes on
        self.hide()
        gone = len(pictures)
        self.assertTrue(self.comes(lambda: WITHOUT in pictures[gone:]))
        self.assertEqual(self.code, [])


def of(shape, value):
    """The stand-in for a screen of the size `shape`, whose light is `value` everywhere."""
    def command(size):
        width, height = size or shape
        row, rows = width + -width % 4, height + height % 2
        return streams(f"form({width}, {height})\nwhile True:\n"
                       f"    picture({value}, {row * rows * 3 // 2})\n    time.sleep(0.02)\n")
    return command


class Several(Program):
    """Several screens: a stream for each, and one picture."""

    RIGHT = 640, 0, 320, 240

    def setUp(self):
        super().setUp()
        self.streams = [linux.Stream(46, SCREEN), linux.Stream(47, self.RIGHT)]
        self.commands = {46: of(SIZE, 20), 47: of((32, 24), 90)}

    @staticmethod
    def light(picture, width, at, wide, high):
        """The values of the light in the place that begins at `at`, `wide` and `high`."""
        left, top = at
        return {value for row in range(top, top + high)
                for value in picture[row * width + left:row * width + left + wide]}

    def test_they_lie_in_one_picture_as_they_stand_on_the_desktop(self):
        pictures = self.feed()
        self.assertTrue(self.comes(lambda: pictures))
        whole = pictures[-1]
        self.assertEqual(len(whole), 96 * 48 * 3 // 2)
        self.assertEqual(self.light(whole, 96, (0, 0), 64, 48), {20})
        self.assertEqual(self.light(whole, 96, (64, 0), 32, 24), {90})
        self.assertEqual(self.light(whole, 96, (64, 24), 32, 24), {16})     # nothing is there
        self.assertEqual(set(self.sizes), {None})
        self.assertEqual(shared.read(self.front / linux.SCREENS), {"screens": {
            "recorded": 2,
            "says": "Both of your screens are recorded, side by side in one picture."}})

    def test_what_both_hand_over_within_a_moment_is_one_picture(self):
        """The rate is that of one screen, or two that change would cost twice as much."""
        changing = "form({0}, {1})\nvalue = 0\nwhile True:\n    picture(20 + value % 100, " \
                   "{0} * {1} * 3 // 2)\n    value += 1\n    time.sleep(0.01)\n"
        self.commands = {46: streams(changing.format(64, 48)), 47: streams(changing.format(32, 24))}
        pictures = self.feed()
        self.assertTrue(self.comes(lambda: pictures))
        begun, at = len(pictures), time.monotonic()
        time.sleep(2)
        self.assertLess(len(pictures) - begun, 11 * (time.monotonic() - at) + 2)

    def test_the_programs_by_which_they_were_measured_do_not_go_on(self):
        begun = []

        class Share(gnome.Share):
            def __init__(self, *args, **more):
                super().__init__(*args, **more)
                begun.append(self.process)
        with mock.patch.object(gnome, "Share", Share):
            pictures = self.feed()
            self.assertTrue(self.comes(lambda: pictures))
        self.assertEqual([one.poll() is None for one in begun], [False, False, True, True])

    def test_the_second_can_stand_on_the_left(self):
        self.streams[1] = linux.Stream(47, (-320, 0, 320, 240))
        pictures = self.feed()
        self.assertTrue(self.comes(lambda: pictures))
        self.assertEqual(self.light(pictures[-1], 96, (0, 0), 32, 24), {90})
        self.assertEqual(self.light(pictures[-1], 96, (32, 0), 64, 48), {20})

    def test_a_window_on_either_makes_the_whole_plain_until_both_are_seen_anew(self):
        pictures = self.feed()
        self.assertTrue(self.comes(lambda: pictures))
        plain = front.plain(96, 48)
        for box in ((650, 10, 40, 30), (10, 10, 40, 30)):
            self.show(box=box)
            begun = len(pictures)
            self.assertTrue(self.comes(lambda: plain in pictures[begun:]))
            given = self.given
            self.hide()
            gone = len(pictures)
            self.assertTrue(self.comes(lambda: set(pictures[gone:]) - {plain}))
            self.assertEqual(self.given, given + 2)

    def test_what_is_larger_than_the_encoder_takes_is_made_smaller(self):
        with mock.patch.object(gnome, "MOST", (48, 48)):
            pictures = self.feed()
            self.assertTrue(self.comes(lambda: pictures))
        whole = pictures[-1]
        self.assertEqual(self.sizes[2:], [(32, 24), (16, 12)])
        self.assertEqual(len(whole), 48 * 24 * 3 // 2)
        self.assertEqual(self.light(whole, 48, (0, 0), 32, 24), {20})
        self.assertEqual(self.light(whole, 48, (32, 0), 16, 12), {90})

    def test_one_with_an_odd_side_is_as_it_is(self):
        self.commands[47] = of((33, 25), 90)
        pictures = self.feed()
        self.assertTrue(self.comes(lambda: pictures))
        self.assertEqual(len(pictures[-1]), 96 * 48 * 3 // 2)
        self.assertEqual(set(self.sizes), {None})

    def test_where_one_cannot_go_on_the_next_file_has_a_session_of_its_own(self):
        self.commands[47] = streams("form(32, 24); picture(90, 32 * 24 * 3 // 2)\n"
                                    "time.sleep(1); form(24, 32); time.sleep(600)")
        self.assertEqual(self.ends(), linux.NEW_FILE)
        self.assertIn("the pictures have another size now", self.complaints.getvalue())

    def test_the_first_picture_waits_for_each_as_long_as_the_command_says(self):
        """Where another film runs that has them all."""
        self.commands[47] = streams("form(32, 24); time.sleep(7)\nwhile True:\n"
                                    "    picture(90, 32 * 24 * 3 // 2); time.sleep(0.02)")
        for more, seen in (("30",), 90), ((), 16):
            pictures = self.feed(*more)
            self.assertTrue(self.comes(lambda pictures=pictures: pictures))
            self.assertEqual(self.light(pictures[0], 96, (64, 0), 32, 24), {seen})
            self.encoder.over = True
            self.feeder.join(10)

    def test_after_a_window_that_was_left_out_it_waits_no_longer_than_ever(self):
        waits = []

        class Shares(gnome.Shares):
            def __init__(self, *args):
                super().__init__(*args)
                waits.append(self.patience)
        with mock.patch.object(gnome, "Shares", Shares):
            pictures = self.feed("30")
            self.assertTrue(self.comes(lambda: pictures))
            self.show()
            self.assertTrue(self.comes(lambda: front.plain(96, 48) in pictures))
            self.hide()
            self.assertTrue(self.comes(lambda: len(waits) > 1))
        self.assertEqual(waits, [30, shared.WHOLE_SECONDS])

    def test_a_picture_is_complete_once_it_has_every_screen(self):
        both = gnome.Shares.__new__(gnome.Shares)
        for count, shown, complete in ((0, (True, True), False), (3, (True, False), False),
                                       (3, (True, True), True)):
            both.count, both.parts = count, [mock.Mock(shown=one) for one in shown]
            self.assertIs(both.complete, complete)

    def test_one_that_was_left_out_before_the_first_whole_picture_does_not_shorten_the_wait(self):
        """The film that is taken over from still runs, and has all of them."""
        self.commands[47] = streams("form(32, 24); time.sleep(7)\nwhile True:\n"
                                    "    picture(90, 32 * 24 * 3 // 2); time.sleep(0.02)")
        begun = []

        class Shares(gnome.Shares):
            def __init__(self, *args):
                super().__init__(*args)
                begun.append(self)
        self.show()
        with mock.patch.object(gnome, "Shares", Shares):
            pictures = self.feed("30")
            self.assertTrue(self.comes(lambda: begun))
            self.assertEqual(pictures, [])
            self.hide()
            self.assertTrue(self.comes(lambda: pictures))
        self.assertGreater(len(begun), 1)
        self.assertEqual({one.patience for one in begun}, {30})
        self.assertEqual(self.light(pictures[0], 96, (64, 0), 32, 24), {90})

    def test_one_that_shows_nothing_is_not_left_black(self):
        self.commands[47] = streams("form(32, 24); time.sleep(600)")
        with mock.patch.object(linux, "FIRST_PICTURE_SECONDS", 2):
            self.assertIn(self.ends(), (linux.NO_PICTURE, linux.NEW_FILE))
        self.assertIn("nothing comes any more", self.complaints.getvalue())

    def test_where_none_shows_anything_it_is_said_that_no_picture_came(self):
        """The status has that for its error then, and none where a screen has another size now."""
        self.commands = dict.fromkeys(self.commands, streams("form(64, 48); time.sleep(600)"))
        with mock.patch.object(linux, "FIRST_PICTURE_SECONDS", 2):
            self.assertEqual(self.ends(), linux.NO_PICTURE)

    def test_one_that_does_not_even_tell_its_size_is_named(self):
        self.commands[47] = streams("print('no such node', file=sys.stderr)")
        self.assertEqual(self.ends(), linux.NO_PICTURE)
        self.assertIn("no picture came (no such node)", self.complaints.getvalue())

    def test_two_that_the_desktop_takes_for_one_are_recorded_as_one_and_that_is_said(self):
        self.streams[1] = linux.Stream(47, SCREEN)
        pictures = self.feed()
        self.assertTrue(self.comes(lambda: pictures))
        self.assertEqual(set(pictures), {WITHOUT})
        self.assertEqual(shared.read(self.front / linux.SCREENS),
                         {"screens": {"recorded": 1, "says": gnome.TWICE}})

    def test_of_one_screen_nothing_is_said(self):
        files.write_json(self.front / linux.SCREENS, {"screens": {"recorded": 2, "says": "old"}})
        del self.streams[1]
        self.assertTrue(self.comes(lambda pictures=self.feed(): pictures))
        self.assertEqual(shared.read(self.front / linux.SCREENS), {})


class Noted(Program):
    """The log of the windows (`front_log`), which goes by the same looks."""

    EDITOR = "org.example.Editor", "Editor", "a letter"
    MAIL = "org.example.Mail", "Mail", "7 new"
    LEFT_OUT = front_log.LEFT_OUT

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(front_log, "STANDS_SECONDS", 0.3))
        self.list(titles=True)
        self.in_front("org.example.Editor", name="Editor", title="a letter")

    def list(self, titles):
        files.write_json(self.front / "list.json",
                         {"apps": ["vault"], "titles": [], "keep_titles": titles})

    def in_front(self, *apps, **more):
        self.bus.windows = told(window(*apps, front=True, **more), window("behind", number=2))

    def rows(self):
        """What the files of the log say, without the moments, in the form of a request."""
        return [tuple(row[1:]) for file in front_log.written(self.front)
                for row in front_log.entry(file)["rows"]]

    def test_each_application_that_comes_to_the_front_has_a_line(self):
        self.feed()
        self.assertTrue(self.comes(lambda: self.rows() == [self.EDITOR]))
        # One that the desktop calls by several names has one line, under the first of them.
        self.in_front("org.example.Mail", "thunderbird", "Thunderbird", name="Mail", title="7 new")
        self.assertTrue(self.comes(lambda: self.rows() == [self.EDITOR, self.MAIL]))

    def test_of_one_that_is_left_out_it_says_that_and_no_more(self):
        self.feed()
        self.assertTrue(self.comes(lambda: self.rows() == [self.EDITOR]))
        self.in_front("some.package", "Vault", name="Vault", title="my bank")
        self.assertTrue(self.comes(lambda: self.rows() == [self.EDITOR, self.LEFT_OUT]))
        self.in_front("org.example.Mail", name="Mail", title="7 new")
        self.assertTrue(self.comes(lambda: self.rows() == [self.EDITOR, self.LEFT_OUT, self.MAIL]))

    def test_without_the_titles_it_has_the_applications(self):
        self.list(titles=False)
        self.feed()
        self.assertTrue(self.comes(lambda: self.rows() == [(*self.EDITOR[:2], None)]))

    def test_it_says_since_when_nobody_has_touched_the_computer(self):
        """The judge calls what it is given for that, and takes an error for a desktop that does not
        tell it. So a wrong one would fail nowhere but here."""
        def touched():
            """What each line says: None while somebody uses the computer, or since when not."""
            return [json.loads(line).get("untouched", "nothing")
                    for file in front_log.written(self.front)
                    for line in Path(file.path).read_text().splitlines()]

        def idle(seconds):
            self.bus.windows = told(window("org.example.Editor", name="Editor", title="a letter",
                                           front=True), idle=seconds)
        idle(0.5)
        self.feed()
        self.assertTrue(self.comes(lambda: touched() == [None]))
        idle(400)
        self.assertTrue(self.comes(lambda: len(touched()) == 2))
        self.assertLess(abs(touched()[1] - time.time() + 60), 30)     # no longer than the file is
        idle(0.5)
        self.assertTrue(self.comes(lambda: touched()[2:] == [None]))

    def test_while_the_extension_does_not_answer_nothing_is_noted(self):
        self.feed()
        self.assertTrue(self.comes(lambda: self.rows() == [self.EDITOR]))
        self.bus.windows = OSError("it broke")
        self.assertTrue(self.comes(lambda: self.said().get("error")))
        time.sleep(1)       # a file has the second of its first line for a name
        self.in_front("org.example.Editor", name="Editor", title="a letter")
        self.assertTrue(self.comes(lambda: self.rows() == [self.EDITOR] * 2))
        self.assertEqual(len(front_log.written(self.front)), 2)     # there is a gap between them


class Ends(Program):
    def test_a_reader_that_has_gone_needs_no_new_session(self):
        pictures = self.feed()
        self.assertTrue(self.comes(lambda: pictures))
        self.encoder.over = True
        self.assertTrue(self.comes(lambda: self.code))
        self.assertEqual(self.code, [1])

    def test_a_computer_that_slept_needs_one(self):
        """The next file begins with a session of its own, as after another size."""
        pictures = self.feed()
        self.assertTrue(self.comes(lambda: pictures))
        with mock.patch.object(shared, "SLEPT_SECONDS", -1.0):
            self.assertTrue(self.comes(lambda: self.code))
        self.assertEqual(self.code, [linux.NEW_FILE])

    def test_so_does_a_screen_of_another_size(self):
        self.command = streams("form(64, 48); picture(20); time.sleep(0.5); form(32, 48)\n"
                               "time.sleep(600)")
        self.assertEqual(self.ends(), linux.NEW_FILE)
        self.assertIn("another size", self.complaints.getvalue())

    def test_and_one_that_is_of_another_size_once_the_window_has_gone(self):
        self.command = streams("""
            with open(sys.argv[2], "a") as starts:
                starts.write("x")
            form(64 if len(open(sys.argv[2]).read()) == 1 else 32, 48)
            while True:
                picture(20)
                time.sleep(0.02)
        """, self.shown, self.starts)
        self.show()
        pictures = self.feed()
        self.assertTrue(self.comes(lambda: PLAIN in pictures))
        self.hide()
        self.assertTrue(self.comes(lambda: self.code))
        self.assertEqual(self.code, [linux.NO_PICTURE])
        self.assertIn("another size", self.complaints.getvalue())
        self.assertEqual(set(pictures), {PLAIN})

    def test_without_a_holder_or_a_picture_it_says_so(self):
        for command, says in ((streams("print('no node', file=sys.stderr)"), "(no node)"),
                              (streams("time.sleep(600)"), "no picture came")):
            self.command = command
            with mock.patch.object(linux, "FIRST_PICTURE_SECONDS", 1):
                self.assertEqual(self.ends(), linux.NO_PICTURE)
            self.assertIn(says, self.complaints.getvalue())
        os.unlink(self.address)
        self.assertEqual(self.ends(), linux.NO_PICTURE)
        self.assertIn("GNOME feeder:", self.complaints.getvalue())

    def test_it_leaves_no_thread_and_no_connection(self):
        before = threading.active_count()
        for ends in (None, KeyboardInterrupt):
            with mock.patch.object(shared, "feed_screen", return_value=0,
                                   side_effect=ends) as feeds, \
                    contextlib.suppress(KeyboardInterrupt):
                self.assertEqual(self.run_it(), linux.NEW_FILE)
            judge = feeds.call_args.kwargs["judge"]
            self.assertIsInstance(judge.look.__self__, front_gnome.Desktop)
            self.assertTrue(judge.closer)
            self.assertEqual((judge.screens, judge.directory, judge.clock, judge.gone_seconds),
                             ([SCREEN], self.front, linux.awake, front_gnome.GONE_SECONDS))
            self.assertEqual(feeds.call_args.kwargs["plain"], PLAIN)
            self.assertEqual(feeds.call_args.args[1], len(PLAIN))
            self.assertIsNone(judge.look.__self__.bus.socket)
            self.assertTrue(until(
                lambda: threading.active_count() <= before + len(self.bus.threads)))

    def test_as_a_program_it_takes_gstreamer_with_it(self):
        """It is started as a recorder starts it, and killed. That GStreamer has nothing more to
        write, so it would not notice by itself that nobody reads any more."""
        tools = self.root / "bin"
        tools.mkdir()
        (tools / "gst-launch-1.0").write_text(
            f"#!{sys.executable}\n{HEAD}\nopen({str(self.starts)!r}, 'w').write(str(os.getpid()))\n"
            "form(64, 48); picture(20); time.sleep(600)\n")
        (tools / "gst-launch-1.0").chmod(0o755)
        os.environ["PATH"] = f"{tools}{os.pathsep}{os.environ['PATH']}"
        feeder = subprocess.Popen(
            recorder.helper("gnome", "desktop", self.address, self.front, 10), cwd=self.root,
            env=recorder.helper_environment(dict(os.environ)), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.addCleanup(feeder.stdout.close)
        self.addCleanup(feeder.wait)
        self.addCleanup(feeder.kill)
        self.assertEqual(feeder.stdout.read(4), b"\x1a\x45\xdf\xa3")        # a Matroska stream
        gstreamer = int(self.starts.read_text())
        feeder.send_signal(signal.SIGKILL)

        def ended():
            try:
                return Path(f"/proc/{gstreamer}/stat").read_text().rsplit(")", 1)[1].split()[0] \
                    == "Z"
            except OSError:
                return True
        self.assertTrue(until(ended))


class Passes(passes.Passes):
    """Which feeder the recorder starts."""

    def setUp(self):
        super().setUp()
        self.there, self.asked = False, 0
        self.enterContext(mock.patch.object(front_gnome, "there", self.answers))
        self.video = self.writers[0]

    def answers(self):
        self.asked += 1
        return self.there

    def feeder(self):
        return self.video.feeder.args[3:5]

    def test_without_the_extension_the_recording_is_as_it_was(self):
        self.recording()
        self.assertEqual(self.feeder(), ["jobos.client.recorder.linux", "feed"])
        self.assertEqual(self.video.encoder, "x264enc")
        self.assertEqual(self.capture.video_arguments()[1][-2:], ["-c", "copy"])

    def test_with_it_the_pictures_are_judged_and_ffmpeg_encodes_them(self):
        self.there = True
        self.recording()
        self.assertEqual(self.video.feeder.args, recorder.helper(
            "gnome", "desktop", self.capture.socket, self.capture.front, self.cfg["fps"],
            python=self.cfg["python"]))
        encoder, words = self.capture.video_arguments()
        self.assertEqual((encoder, self.video.encoder), ("libx264", "libx264"))
        self.assertEqual(words[:4], list(shared.UNSTUDIED))
        for several in (["-f", "matroska", "-i", "-"], ["-fps_mode", "passthrough"],
                        ["-c:v", "libx264"], ["-crf", "28"], ["-tune", "zerolatency"],
                        ["-force_key_frames", "expr:gte(t,n_forced*2)"]):
            at = words.index(several[0], 4 if several[0] == "-f" else 0)
            self.assertEqual(words[at:at + len(several)], several)
        # One feeder serves the whole session here, too.
        self.assertEqual(self.capture.lasting, ("video", "audio"))
        feeder, before = self.video.feeder, self.asked
        self.capture.ask_at = 0
        self.tick()
        self.assertIs(self.video.feeder, feeder)
        self.assertEqual(self.asked, before)        # it is the feeder that notices the end

    def test_a_film_that_takes_over_from_another_waits_for_each_screen(self):
        """Where that one still runs, and for as long as it does."""
        self.there = True
        self.recording()
        command = self.video.feeder.args
        self.assertEqual(self.capture.feeder_command(), [*command, "65"])
        self.assertEqual(self.capture.first_picture_seconds, 65)
        self.video.feeder.returncode = 0
        self.assertEqual(self.capture.feeder_command(), command)

    def test_an_extension_that_comes_later_is_taken_up(self):
        self.recording()
        holder, before = self.capture.holder, self.asked
        self.there = True
        self.tick()
        self.assertEqual((self.asked, self.feeder()[1]), (before, "feed"))      # not yet
        self.assertGreater(self.capture.ask_at, time.monotonic() + linux.EXTENSION_SECONDS - 5)
        self.capture.ask_at = time.monotonic()
        self.tick()
        self.assertEqual(holder.signals, [signal.SIGHUP])
        self.assertIsNone(self.video.feeder)
        self.video.next_start_at = 0
        holder.say(consent="granted")
        self.assertEqual(self.tick()["gate"], "recording")
        self.assertEqual(self.feeder(), ["jobos.client.recorder.gnome", "desktop"])

    def test_the_installed_extension_is_brought_up_to_date_with_each_start_of_a_feeder(self):
        with mock.patch.object(gnome_extension, "refresh") as brought:
            self.recording()
            before = brought.call_count
            self.assertGreaterEqual(before, 1)
            self.capture.ask_at = 0
            self.tick()
            self.assertEqual(brought.call_count, before)

    def test_that_the_list_counts_no_longer_is_in_the_report_until_it_counts_again(self):
        """It ends while a film is recorded: the feeder has waited for the extension by then."""
        self.there = True
        self.recording()
        self.assertEqual(self.tick()["list"], {"counts": True})
        self.there = False
        with mock.patch.object(gnome_extension, "on_wayland", return_value="off"):
            report = self.ends(linux.NOT_TOLD)
        self.assertEqual((report["leaves_out"], report["list"]["counts"], report["list"]["why"]),
                         ("", False, "off"))
        self.assertAlmostEqual(report["list"]["since"], time.time(), delta=30)
        self.there, self.capture.ask_at = True, 0
        self.tick()
        self.video.next_start_at = 0
        self.capture.holder.say(consent="granted")
        self.assertEqual(self.tick()["list"], {"counts": True})

    def test_after_a_login_the_first_question_can_be_too_early(self):
        """GNOME runs its extensions some seconds after the recorder has started."""
        files.write_json(Path(self.capture.front, counted.FILE), {"counts": True})
        with mock.patch.object(gnome_extension, "on_wayland", return_value="all off"):
            self.recording()
            self.assertNotIn("list", self.tick())
            self.capture.ask_at = 0
            self.assertEqual(self.tick()["list"]["why"], "all off")

    def test_before_the_list_has_ever_counted_the_report_says_nothing_of_it(self):
        with mock.patch.object(gnome_extension, "on_wayland", return_value="waits"):
            self.recording()
            self.capture.ask_at = 0
            self.assertNotIn("list", self.tick())

    def test_one_that_is_still_missing_changes_nothing(self):
        self.recording()
        feeder, before = self.video.feeder, self.asked
        self.capture.ask_at = time.monotonic()
        self.tick()
        self.assertEqual(self.asked, before + 1)
        self.assertGreater(self.capture.ask_at, time.monotonic() + linux.EXTENSION_SECONDS - 5)
        self.assertIs(self.video.feeder, feeder)
        self.assertEqual(self.capture.holder.signals, [])

    def asks_while_it_records(self):
        """`jobos client allow`, with an open share. Returns the holder before it, and the state."""
        self.recording()
        before = self.capture.holder
        files.write_json(self.capture.request, {"id": "again", "at": time.time()})
        return before, self.tick()

    def test_with_it_the_person_can_choose_other_screens(self):
        with mock.patch.object(gnome_extension, "records_all", return_value=True):
            before, status = self.asks_while_it_records()
        self.assertEqual(before.signals, [signal.SIGTERM])
        self.assertIsNot(self.capture.holder, before)
        self.assertEqual(self.capture.holder.args[-1], "ask")
        self.assertEqual((status["gate"], status["consent_request"]), ("consent_needed", ""))
        self.capture.holder.say(consent="granted")
        status = self.tick()
        self.assertEqual((status["gate"], status["consent_request"]), ("recording", "again"))

    def test_without_it_or_for_the_main_screen_alone_there_is_nothing_to_choose(self):
        for wanted, there in (("all", False), ("main", True)):
            self.cfg["screens"] = wanted
            with self.subTest(wanted), \
                    mock.patch.object(gnome_extension, "records_all", return_value=there):
                before, status = self.asks_while_it_records()
                self.assertIs(self.capture.holder, before)
                self.assertEqual((before.signals, status["consent_request"]), ([], "again"))
            self.assertEqual(before.args[-1], "restore" if wanted == "all" else "main")
            self.capture.close()
            self.capture.answered = ""

    def waits_for_screens(self):
        """A recorder whose permission is for screens that are not there. Returns its state."""
        self.tick()
        self.capture.holder.say(consent="needed", waiting="screens")
        return self.tick()

    def test_nobody_is_asked_while_no_screen_is_on(self):
        self.assertEqual(self.waits_for_screens()["gate"], "consent_needed")
        self.capture.holder.say(waiting="dark")
        self.assertEqual(self.tick()["gate"], "dark")
        self.capture.holder.say(consent="needed", waiting="screens")
        self.assertEqual(self.tick()["gate"], "consent_needed")

    def test_a_person_is_asked_while_the_screens_of_no_permission_are_there(self):
        status = self.waits_for_screens()
        for _ in range(2):
            self.assertEqual((status["gate"], status["consent"], status["portal"]),
                             ("consent_needed", "needed", "closed"))
            status = self.tick()
        self.assertEqual(len(self.holders), 1)          # it waits on
        self.capture.holder.say(consent="granted", streams=2, screens=2)
        status = self.tick()
        self.assertEqual((status["gate"], status["consent"]), ("recording", "granted"))

    def test_the_dialog_that_a_person_asks_for_then_comes_at_once(self):
        self.waits_for_screens()
        files.write_json(self.capture.request, {"id": "again", "at": time.time()})
        self.tick()
        self.assertEqual([holder.args[-1] for holder in self.holders], ["restore", "ask"])
        self.assertEqual(self.holders[0].signals, [signal.SIGTERM])

    def test_a_pause_ends_the_wait_and_the_next_holder_waits_anew(self):
        self.waits_for_screens()
        self.capture.pause.touch()
        self.tick()
        self.capture.pause.unlink()
        self.assertEqual(self.tick()["gate"], "opening")
        self.assertEqual([holder.args[-1] for holder in self.holders], ["restore"] * 2)

    def feeder_says(self, says):
        files.write_json(Path(self.capture.front, linux.SCREENS),
                         {"screens": {"recorded": 2, "says": says}})

    def test_it_is_said_where_fewer_screens_are_allowed_than_there_are(self):
        self.there = True
        for streams, there, says in (
                (1, 2, "One of your 2 screens is recorded. `jobos client allow` has your desktop "
                       "ask again which ones JobOS may see."),
                (2, 3, "2 of your 3 screens are recorded. `jobos client allow` has your desktop "
                       "ask again which ones JobOS may see."), (1, 1, None), (2, 2, None)):
            self.feeder_says("Both.")       # of the share before
            self.tick()
            self.capture.holder.say(consent="granted", streams=streams, screens=there)
            found = self.tick()
            self.assertEqual(found.get("screens"), says and {"recorded": streams, "says": says})
            self.assertEqual(found["allowed"], {"screens": [streams, there]})
            self.capture.close()
            for name in ("screens", "allowed"):
                self.assertNotIn(name, self.capture.report([]))
        self.feeder_says("Both of these.")
        self.assertEqual(self.capture.report([])["screens"]["says"], "Both of these.")

    def test_it_is_said_from_the_moment_on_at_which_a_screen_came_that_is_not_allowed(self):
        self.there = True
        self.tick()
        self.capture.holder.say(consent="granted", streams=1, screens=1)
        self.assertNotIn("screens", self.tick())
        self.capture.holder.say(screens=2)
        found = self.tick()
        self.assertEqual((found["gate"], found["screens"]["recorded"]), ("recording", 1))
        self.assertIn("One of your 2 screens is recorded.", found["screens"]["says"])
        self.assertEqual(found["allowed"], {"screens": [1, 2]})
        self.capture.holder.say(screens=1)
        found = self.tick()
        self.assertEqual((found["gate"], found.get("screens")), ("recording", None))
        self.assertEqual(found["allowed"], {"screens": [1, 1]})
        self.assertEqual(self.capture.holder.signals, [])

    def test_the_recorder_tells_what_the_feeder_has_noted_of_several_screens(self):
        said = {"screens": {"recorded": 2, "says": "Both."}}
        files.write_json(Path(self.capture.front, linux.SCREENS), said)
        self.recording()
        self.assertNotIn("screens", self.tick())        # an older one of an earlier session
        self.there, self.capture.ask_at = True, 0
        self.tick()
        self.video.next_start_at = 0
        self.capture.holder.say(consent="granted")
        self.assertEqual(self.tick()["screens"], said["screens"])

    def ends(self, code):
        """The feeder ends with this exit code. Returns the report once the next one runs."""
        self.video.feeder.returncode = code
        self.tick()
        self.assertEqual(self.capture.holder.signals[-1:], [signal.SIGHUP])
        self.video.next_start_at = 0
        self.capture.holder.say(consent="granted")
        return self.tick()

    def unlocks(self):
        """The screen is locked and unlocked. Returns the report of the first film after that."""
        self.wayland(LockedHint="yes")
        self.assertNotIn("leaves_out", self.tick())
        self.wayland()
        self.tick()
        self.video.next_start_at = 0
        self.capture.holder.say(consent="granted")
        return self.tick()

    GOES_BY_IT = ["jobos.client.recorder.gnome", "desktop"]
    GOES_WITHOUT = ["jobos.client.recorder.linux", "feed"]

    def test_one_that_has_answered_in_this_login_is_relied_on(self):
        """In the first seconds after an unlock a busy desktop can be too slow for the question."""
        self.there = True
        self.recording()
        self.there = False
        for report in (self.unlocks(), self.ends(linux.NEW_FILE), self.ends(linux.NO_PICTURE)):
            self.assertEqual((self.feeder(), report["leaves_out"]), (self.GOES_BY_IT, "plain"))

    def test_where_it_is_given_up_the_next_feeder_records_as_without_it(self):
        self.there = True
        self.recording()
        seen = Path(self.capture.front, "now.json")
        files.write_json(seen, {"error": "nobody can tell"})
        self.there = False
        self.capture.ask_at = 0
        self.tick()
        self.assertTrue(seen.exists())
        report = self.ends(linux.NOT_TOLD)
        self.assertEqual((self.feeder(), report["leaves_out"]), (self.GOES_WITHOUT, ""))
        self.assertFalse(seen.exists())     # or the status would go on saying so
        self.unlocks()
        self.assertEqual(self.feeder(), self.GOES_WITHOUT)
        # Its next answer counts for the rest of the login again.
        self.there = True
        self.unlocks()
        self.there = False
        self.unlocks()
        self.assertEqual(self.feeder(), self.GOES_BY_IT)

    def comes_with(self, answer, installed=True):
        """The first film of a login whose desktop gives this answer about the extension. Returns
        what the report says of it."""
        self.there = answer
        place = self.root / "extension"
        self.enterContext(mock.patch.object(gnome_extension, "place", lambda: place))
        if installed:
            place.mkdir()
        self.recording()
        return self.tick()["leaves_out"]

    def test_an_installed_one_is_waited_for_where_the_desktop_is_late_with_its_first_answer(self):
        """As right after a login, when a password manager can come up with the desktop."""
        self.assertEqual(self.comes_with(None), "plain")
        self.assertEqual(self.feeder(), self.GOES_BY_IT)
        for report in (self.ends(linux.NEW_FILE), self.unlocks()):
            self.assertEqual((self.feeder(), report["leaves_out"]), (self.GOES_BY_IT, "plain"))

    def test_it_is_waited_for_once_in_a_login(self):
        self.comes_with(None)
        for report in (self.ends(linux.NOT_TOLD), self.unlocks()):
            self.assertEqual((self.feeder(), report["leaves_out"]), (self.GOES_WITHOUT, ""))
        holder, before, self.capture.ask_at = self.capture.holder, self.asked, 0
        self.tick()
        self.assertEqual((self.asked, holder.signals), (before + 1, []))    # no answer is no yes
        self.there, self.capture.ask_at = True, 0
        self.tick()
        self.video.next_start_at = 0
        holder.say(consent="granted")
        self.assertEqual((self.tick()["leaves_out"], self.feeder()), ("plain", self.GOES_BY_IT))

    def test_the_next_login_waits_for_it_anew(self):
        self.comes_with(None)
        self.ends(linux.NOT_TOLD)
        self.another_login()
        self.assertEqual((self.tick()["leaves_out"], self.feeder()), ("plain", self.GOES_BY_IT))

    def test_a_desktop_that_says_that_it_has_none_is_not_waited_for(self):
        self.assertEqual(self.comes_with(False), "")
        self.assertEqual(self.feeder(), self.GOES_WITHOUT)

    def test_one_that_is_not_installed_is_not_waited_for(self):
        self.assertEqual(self.comes_with(None, installed=False), "")
        self.assertEqual(self.feeder(), self.GOES_WITHOUT)

    def another_login(self):
        self.fact("sessions", f"8 {linux.os.getuid()} user seat0\n")
        self.fact("session-8", (self.facts / "session-5").read_text())
        for _ in range(2):
            self.tick()
            self.video.next_start_at = 0
            self.capture.holder.say(consent="granted")

    def test_what_it_has_answered_in_an_earlier_login_does_not_count(self):
        self.there = True
        self.recording()
        self.there = False
        self.another_login()
        self.assertEqual(self.tick()["leaves_out"], "")
        self.assertEqual(self.feeder(), self.GOES_WITHOUT)


if __name__ == "__main__":
    unittest.main()
