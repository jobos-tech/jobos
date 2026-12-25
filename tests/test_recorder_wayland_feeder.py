"""What the feeder of a Wayland share passes on to ffmpeg, whatever comes in one read, and how
it ends when ffmpeg has ended before it.

A shell script stands for GStreamer. In the tests of the reads it writes the stream in the pieces
that a test gives it, each when the feeder asks for more, so that a piece is one read of the
feeder's however fast or slow this computer is.
"""

import io
import itertools
import os
import signal
import time
import unittest
from unittest import mock

from jobos.client.recorder import linux
from tests import test_recorder_linux as stand_ins


@stand_ins.linux_only
class Reads(stand_ins.Desktop):
    """The feeder on a stream that comes in pieces."""

    encode = stand_ins.Feeder.encode
    key_frame = staticmethod(stand_ins.Feeder.key_frame)

    def feed(self, *pieces, out=None):
        """The feeder's exit code, and what it passed on of a stream of `pieces`."""
        for number, piece in enumerate(pieces, 1):
            (self.facts / f"piece-{number}").write_bytes(piece)
            (self.facts / f"asked-{number}").unlink(missing_ok=True)
        self.program("gst-launch-1.0", f"""
            for number in $(seq {len(pieces)}); do
                until [ -e "asked-$number" ]; do sleep 0.01; done
                cat "piece-$number"
            done""")
        numbers, select = itertools.count(1), linux.select.select
        self.asked = 0

        def asks(*arguments):
            self.asked = next(numbers)
            (self.facts / f"asked-{self.asked}").touch()
            return select(*arguments)

        with mock.patch.object(linux.select, "select", asks):
            return self.encode(30, out)


class PicturesOfAnotherSize(Reads):
    """ffmpeg describes a file by the first description that it saw, so the first picture of
    another size ends the feeder, and nothing of it is passed on."""

    def setUp(self):
        super().setUp()
        self.large, self.small = self.key_frame(b"large"), self.key_frame(b"small")
        # Up to the unit after it, which tells that the description has come to its end.
        self.description = len(b"\0\0\1\x67small\0\0\1")

    def test_one_that_comes_in_a_read_with_the_old_size(self):
        large, small = self.large, self.small
        self.assertEqual(self.feed(large + small), (linux.NEW_FILE, large))
        self.assertEqual(self.feed(large + large + small + large), (linux.NEW_FILE, large + large))
        self.assertEqual(self.feed(large + small + small), (linux.NEW_FILE, large))
        self.assertEqual(self.feed(large, large + small, small), (linux.NEW_FILE, large + large))

    def test_a_description_right_behind_another_one(self):
        first, second = b"\0\0\1\x67large", b"\0\0\1\x67small\0\0\1\x68parameters"
        self.assertEqual(self.feed(first + second), (linux.NEW_FILE, first))

    def test_a_description_that_two_reads_share(self):
        """Wherever it is broken off, its beginning is not passed on before its rest is known."""
        for at in range(1, self.description):
            with self.subTest(at):
                self.assertEqual(self.feed(self.large + self.small[:at], self.small[at:]),
                                 (linux.NEW_FILE, self.large))

    def test_a_description_that_comes_byte_by_byte(self):
        pieces = [bytes([byte]) for byte in self.small]
        self.assertEqual(self.feed(self.large, *pieces), (linux.NEW_FILE, self.large))


class PicturesOfTheSameSize(Reads):
    def test_a_stream_is_passed_on_whole_wherever_a_read_ends(self):
        frame = self.key_frame(b"large")
        for at in range(1, len(frame)):
            with self.subTest(at):
                self.assertEqual(self.feed(frame + frame[:at], frame[at:], frame), (0, frame * 3))

    def test_only_what_can_be_a_description_waits_for_the_next_read(self):
        """A picture is in its file at once, also while the screen stands still."""
        reads = self

        class Out(io.BytesIO):
            def write(self, data):
                passed.append((reads.asked, bytes(data)))
                return super().write(data)

        frame = self.key_frame(b"large")
        for end in (b"", b"\0\1", b"\1", b"\0\0\1\x68", b"\0\0\1\x65\x67", b"\0\0\2", b"\x67"):
            with self.subTest(end):
                passed = []
                self.feed(frame + end, frame, out=Out())
                self.assertEqual(passed, [(1, frame + end), (2, frame)])

    def test_a_description_whose_rest_never_comes_is_not_passed_on(self):
        """The stream ended in it, so there is no picture of it."""
        frame = self.key_frame(b"large")
        for at in (2, 6):
            with self.subTest(at):
                self.assertEqual(self.feed(frame + frame[:at]), (0, frame))


class Silence(Reads):
    def test_a_silence_is_counted_from_the_last_picture_and_not_from_the_first(self):
        """A feeder that counted from the first would end every stream after five seconds."""
        pictures = b"first", b"second", b"third"
        # The clock is four seconds further each time the feeder has waited for a picture.
        self.assertLess(4, linux.SLEPT_SECONDS)
        self.assertGreater(4 * (len(pictures) - 1), linux.SLEPT_SECONDS)
        with mock.patch.object(linux.time, "time", lambda: 100.0 + 4 * self.asked):
            self.assertEqual(self.feed(*pictures), (0, b"".join(pictures)))


@stand_ins.linux_only
class ReaderGone(stand_ins.Desktop):
    """The program `feed` when ffmpeg ends before it, as it does on a full disk. What ffmpeg did
    not take must not come up again as the program ends: Python would write two lines about it
    into the recorder's log, and end the program with a status of its own."""

    feeder = stand_ins.FeederProgram.feeder
    fed = stand_ins.FeederProgram.fed

    def setUp(self):
        super().setUp()
        self.address = self.root / "runtime" / "holder.sock"
        # Where this is set, Python has no buffer, and nothing could come up again from it.
        os.environ.pop("PYTHONUNBUFFERED", None)
        # A stream without an end, in pieces that Python keeps in its buffer until it writes them.
        self.program("gst-launch-1.0", "while :; do head -c 4000 /dev/zero; sleep 0.01; done")

    def ended(self, feeder):
        """The status and the complaints of `feeder`."""
        with feeder.stderr:
            return feeder.wait(timeout=60), feeder.stderr.read()

    def test_a_feeder_whose_reader_went_before_the_first_picture(self):
        self.assertEqual(self.ended(self.fed(b"", read=False)), (1, b""))

    def test_a_feeder_whose_reader_went_in_the_middle_of_the_stream(self):
        feeder = self.fed(b"")
        with feeder.stdout:
            self.assertEqual(feeder.stdout.read(1), b"\0")
        self.assertEqual(self.ended(feeder), (1, b""))

    def test_an_interrupt_from_the_terminal_that_ends_both(self):
        """It comes while the feeder waits for ffmpeg to take more, and ffmpeg ends first."""
        import fcntl
        import termios
        feeder = self.fed(b"")
        with feeder.stdout:
            # The pipe is full once it does not grow any more although the stream goes on.
            lying = None
            for _ in range(100):
                time.sleep(0.2)
                before, lying = lying, fcntl.ioctl(feeder.stdout, termios.FIONREAD, bytes(4))
                if lying == before and any(lying):
                    break
            feeder.send_signal(signal.SIGINT)
        self.assertEqual(self.ended(feeder), (0, b""))


if __name__ == "__main__":
    unittest.main()
