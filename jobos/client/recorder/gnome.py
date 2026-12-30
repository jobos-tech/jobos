"""The feeder of a GNOME desktop on Wayland that tells its windows (`front_gnome`).

Everywhere else on Wayland the feeder `feed` of `linux.py` has GStreamer encode the pictures, and
nothing can be left out of them. This module has them raw. It judges each one as the feeder of an X
display does (`jobos.client.recorder.front`) and leaves the encoding to the writer's ffmpeg. While a
window of an application can be seen that the person has left out, a plain picture stands in the
place of each. The module is run with a verb, as `linux.py` is:

    desktop     reads a ScreenCast session, whose holder gives it a connection, and writes its
                pictures

A picture does not say of itself that it is new. GNOME sends one when something changes on the
screen, and while nothing does GStreamer repeats the last one with a new time. On a busy computer
that can be a picture that still shows a window which has gone. So GStreamer is ended and started
anew once such a window has gone, as ffmpeg is on X11: GNOME draws the screen for the new reader of
the session, and that picture is of a later moment.
"""

from __future__ import annotations

import os
import re
import socket
import struct
import sys
from pathlib import Path

from jobos.client.recorder import front, front_gnome, linux, shared

FAILING_SECONDS = 30
"""How long the extension may give no answer before the feeder that goes by it ends. Every picture
is plain until then. The next feeder records without the windows where the extension still does not
answer: the recording is not to end with it."""

PACKET = struct.Struct(">2x2xHI52x")
"""The head of a packet: of which kind it is and how much follows, among other things."""

PICTURE, FORM = 1, 2
"""The kinds of packets that count here: a picture, and as a text the form of those that come after
it."""


def pipeline(fd, node, fps) -> list[str]:
    """The GStreamer command that reads a stream and writes its pictures as they are, `fps` a second
    and also while the screen is still, to its standard output. The colors are coded as everywhere
    (`shared.COLORS`).

    Each picture goes into a packet of the GStreamer Data Protocol, and another packet says how
    large they are. The element for that comes in one package with `h264parse`, which
    `linux.pipeline` needs."""
    return ["gst-launch-1.0", "-q", "pipewiresrc", f"fd={fd}", f"path={node}",
            "do-timestamp=true", "keepalive-time=100",
            "!", "videorate", "!", f"video/x-raw,framerate={fps}/1",
            "!", "videoconvert", "!", "video/x-raw,format=NV12,colorimetry=bt709",
            "!", "gdppay", "!", "fdsink", "fd=1", "sync=false"]


class Share(shared.Steady):
    """The pictures of a ScreenCast session. `shared.feed_screen` reads this object as it reads the
    program that grabs an X display.

    How large the pictures are is in the stream, and `shape` has it once the first packets have
    come. `over` is the exit code of a feeder whose stream cannot go on in the file that is being
    written: its pictures have another size now, GStreamer has ended, or nothing comes any more."""

    def __init__(self, fd: int, node: int, fps, shape: tuple[int, int] | None = None) -> None:
        """Start GStreamer on the PipeWire connection `fd`, and let go of that. `shape` is the width
        and the height that the pictures have to have, where they are known."""
        self.shape, self.over, self.fault = shape, None, ""
        self.started = self.heard = linux.awake()
        try:
            super().__init__(pipeline(fd, node, fps), 0, pass_fds=[fd],
                             preexec_fn=linux.dies_with(os.getpid()))
        finally:
            os.close(fd)

    @property
    def delivered(self) -> bool:
        return self.count > 0

    # The reader thread.

    def read(self) -> None:
        """One packet after the other, until the stream ends or cannot go on."""
        room = bytearray()
        try:
            while True:
                kind, length = PACKET.unpack(self.filled(bytearray(PACKET.size)))
                held = self.filled(room if len(room) == length else bytearray(length))
                self.heard = linux.awake()
                if kind == FORM:
                    self.measure(held)
                elif kind == PICTURE:
                    picture = self.even(held)
                    if picture == self.picture:
                        room = held         # it is free for the next one
                        continue
                    room = bytearray()
                    with self.changed:
                        self.picture, self.count = picture, self.count + 1
                        self.changed.notify()
        except EOFError:
            pass
        except Exception as fault:      # whatever it is, nothing more comes from this thread
            self.fault = str(fault) or type(fault).__name__
        with self.changed:
            self.ended = True
            self.changed.notify()

    def filled(self, room: bytearray) -> bytearray:
        """`room`, once it is full of what the stream has next. Raises EOFError where that ends."""
        window, filled = memoryview(room), 0
        while filled < len(room):
            got = self.process.stdout.readinto(window[filled:])
            if not got:
                raise EOFError
            filled += got
        return room

    def measure(self, form: bytearray) -> None:
        """Take the size of the pictures that come now. Raises ValueError where they had another."""
        sides = [re.search(rb"(?<![\w-])" + side + rb"=\(int\)([1-9]\d*)", form)
                 for side in (b"width", b"height")]
        if None in sides:
            raise ValueError("the stream does not say how large its pictures are")
        found = int(sides[0][1]), int(sides[1][1])
        if self.shape not in (None, found):
            raise ValueError("the pictures have another size now")
        with self.changed:
            self.shape = found
            self.changed.notify()

    def even(self, held: bytearray) -> bytes | bytearray:
        """A picture as the encoder takes it: with an even width and height, and without the bytes
        that GStreamer puts behind each row so that its length is a multiple of four."""
        width, height = self.shape or (0, 0)
        row, rows = width + -width % 4, height + height % 2
        if not held or len(held) != row * rows * 3 // 2:
            raise ValueError("a picture has another length than its size asks for")
        wide, high = width & ~1, height & ~1
        if (row, rows) == (wide, high):
            return held
        color = row * rows
        return b"".join(held[at:at + wide] for at in (
            *range(0, row * high, row), *range(color, color + row * high // 2, row)))

    # What the feeder asks.

    def measured(self, seconds: float) -> tuple[int, int] | None:
        """The width and the height of the pictures as the encoder gets them. None where the stream
        does not say them within `seconds`."""
        with self.changed:
            self.changed.wait_for(lambda: self.shape or self.ended, seconds)
        return self.shape and (self.shape[0] & ~1, self.shape[1] & ~1)

    def newest(self, seen, wait):
        """As `shared.Grabber.newest`, and see whether the stream goes on. It repeats its picture
        while the screen is still, so silence is a fault."""
        found = super().newest(seen, wait)
        silent = self.count and linux.awake() - self.heard > linux.SLEPT_SECONDS
        if silent or self.ended:
            self.fault = self.fault or ("" if self.ended else "nothing comes any more")
            self.over = linux.NEW_FILE if self.count else linux.NO_PICTURE
        return found

    def why(self) -> str:
        return self.fault or super().why()


class Written(shared.Dated):
    """The output of a feeder that remembers that its reader has gone."""

    gone = False

    def write(self, picture) -> None:
        try:
            super().write(picture)
        except OSError:
            self.gone = True
            raise


def connected(address) -> tuple[int, list[linux.Stream]]:
    """A PipeWire connection to the session whose holder listens at the socket `address`, and what
    the holder says of the streams there."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(linux.FIRST_PICTURE_SECONDS)
        client.connect(address)
        return linux.receive_streams(client)


def desktop(address, directory, fps) -> int:
    """The program `desktop`: write the pictures of the session whose holder listens at the socket
    `address` to standard output, each new one, and the last one again once a second. In the place
    of those in which a window can be seen that is left out, a plain one is written; `directory` has
    the list. Returns the exit code."""
    judge = look = None
    waiting = []
    try:
        fd, streams = connected(address)
        look = front_gnome.Desktop()
        judge = front.Judge(look.look, [streams[0].box or front_gnome.EVERYWHERE], Path(directory),
                            linux.awake, gone_seconds=front_gnome.GONE_SECONDS)
        judge.see()     # a window that closes from now on is not missed in the first picture
        first = Share(fd, streams[0].node, fps)
        waiting.append(first)
        size = first.measured(linux.FIRST_PICTURE_SECONDS)
        if not size:
            print("GNOME feeder: no picture came", f"({first.why()})" if first.ended else "",
                  file=sys.stderr)
            return linux.NO_PICTURE

        def anew():
            fd, streams = connected(address)
            return Share(fd, streams[0].node, fps, first.shape)

        def tells():
            return judge.failing is None or linux.awake() - judge.failing < FAILING_SECONDS
        out = Written(sys.stdout.buffer, *size, b"NV12", float(fps), linux.awake)
        code = shared.feed_screen(
            lambda: waiting.pop() if waiting else anew(), size[0] * size[1] * 3 // 2, out,
            same_screen=tells, clock=linux.awake, judge=judge, plain=front.plain(*size),
            steady=True)
        # The loop ends with 0 where the reader has gone, which needs no new session, and where the
        # computer has slept or the extension is given up. The next file is not to begin then with
        # a reader for whom nothing changes on the screen.
        return code or (1 if out.gone else linux.NEW_FILE)
    except OSError as exc:
        print(f"GNOME feeder: {exc}", file=sys.stderr)
        return linux.NO_PICTURE
    finally:
        for one in (judge, look, *waiting):
            if one:
                one.close()


if __name__ == "__main__":
    sys.exit(linux.main("jobos.client.recorder.gnome", {"desktop": desktop}))
