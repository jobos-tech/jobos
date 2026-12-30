"""The feeder of a GNOME desktop on Wayland that tells its windows (`front_gnome`).

Everywhere else on Wayland the feeder `feed` of `linux.py` has GStreamer encode the pictures, and
nothing can be left out of them. This module has them raw. It judges each one as the feeder of an X
display does (`jobos.client.recorder.front`) and leaves the encoding to the writer's ffmpeg. While a
window of an application can be seen that the person has left out, a plain picture stands in the
place of each. The module is run with a verb, as `linux.py` is:

    desktop     reads a ScreenCast session, whose holder gives it a connection, and writes its
                pictures, with all of its screens in one

A picture does not say of itself that it is new. GNOME sends one when something changes on the
screen, and while nothing does GStreamer repeats the last one with a new time. On a busy computer
that can be a picture that still shows a window which has gone. So GStreamer is ended and started
anew once such a window has gone, as ffmpeg is on X11: GNOME draws the screen for the new reader of
the session, and that picture is of a later moment.
"""

from __future__ import annotations

import contextlib
import functools
import os
import re
import socket
import struct
import sys
from pathlib import Path

from jobos import files
from jobos.client.recorder import front, front_gnome, linux, screens, shared

FAILING_SECONDS = 30
"""How long the extension may give no answer before the feeder that goes by it ends. Every picture
is plain until then. The next feeder does without the windows unless the extension answers by then:
the recording is not to end with it."""

MOST = 16384, 16384
"""How large a picture x264 takes at the most, and so how large the one of all screens can be."""

TWICE = ("Your desktop takes two of your screens for one, because both have the same maker, model "
         "and serial number. It shows JobOS one of them twice, and the other is not recorded. "
         "`jobos client allow` has it ask again, which helps until the screen is locked or you log "
         "in anew.")
"""What a person is told where that is so. GNOME knows the screens of a saved permission by these
three alone, and gives out the first one that fits for each."""

PACKET = struct.Struct(">2x2xHI52x")
"""The head of a packet: of which kind it is and how much follows, among other things."""

PICTURE, FORM = 1, 2
"""The kinds of packets that count here: a picture, and as a text the form of those that come after
it."""


def pipeline(fd, node, fps, size=None) -> list[str]:
    """The GStreamer command that reads a stream and writes its pictures as they are, `fps` a second
    and also while the screen is still, to its standard output. With `size` they are brought to that
    width and height. The colors are coded as everywhere (`shared.COLORS`).

    Each picture goes into a packet of the GStreamer Data Protocol, and another packet says how
    large they are. The element for that comes in one package with `h264parse`, which
    `linux.pipeline` needs.

    A live source waits until the time of each picture has come, and one that begins with an old
    picture waits as long with every later one. It also is the clock of the pipeline, which can jump
    as a reader begins, and `videorate` fills that time with copies. Either way the film shows its
    first picture for minutes, or stays behind by them. So the source is none (`stream.is-live`).
    The times are those of the computer's own clock then, and `videorate` begins at that of the
    first picture (`skip-to-first`). It fills no time that is longer than a second
    (`max-duplication-time`): the copies of ten minutes would hold up all that is new."""
    return ["gst-launch-1.0", "-q", "pipewiresrc", f"fd={fd}", f"path={node}",
            "do-timestamp=true", "keepalive-time=100",
            "stream-properties=props,stream.is-live=false",
            "!", "videorate", "skip-to-first=true", "max-duplication-time=1000000000",
            "!", f"video/x-raw,framerate={fps}/1",
            *(["!", "videoscale", "!", "video/x-raw,width={},height={}".format(*size)]
              if size else []),
            "!", "videoconvert", "!", "video/x-raw,format=NV12,colorimetry=bt709",
            "!", "gdppay", "!", "fdsink", "fd=1", "sync=false"]


class Share(shared.Steady):
    """The pictures of one screen in a ScreenCast session. `shared.feed_screen` reads this object as
    it reads the program that grabs an X display.

    How large the pictures are is in the stream, and `shape` has it once the first packets have
    come. `over` is the exit code of a feeder whose stream cannot go on in the file that is being
    written: its pictures have another size now, GStreamer has ended, or nothing comes any more."""

    def __init__(self, fd: int, node: int, fps, shape: tuple[int, int] | None = None,
                 scaled=False, changed=None) -> None:
        """Start GStreamer on the PipeWire connection `fd`, and let go of that. `shape` is the width
        and the height that the pictures have to have, where they are known, and with `scaled` they
        are brought to that. `changed` is as `shared.Grabber` has it."""
        self.shape, self.over, self.fault = shape, None, ""
        self.closing, self.until = False, 0.0
        self.started = self.heard = self.looked = linux.awake()
        try:
            super().__init__(pipeline(fd, node, fps, shape if scaled else None), 0, changed,
                             pass_fds=[fd], preexec_fn=linux.dies_with(os.getpid()))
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
        linux.exhaust(self.process.stdout)

    def filled(self, room: bytearray) -> bytearray:
        """`room`, once it is full of what the stream has next. Raises EOFError where that ends, and
        where GStreamer was told to end: what it writes from then on is no picture any more."""
        window, filled = memoryview(room), 0
        while filled < len(room):
            got = self.process.stdout.readinto(window[filled:])
            if not got or self.closing:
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
        self.looked = linux.awake()
        return self.shape and (self.shape[0] & ~1, self.shape[1] & ~1)

    def newest(self, seen, wait):
        """As `shared.Grabber.newest`, and see whether the stream goes on."""
        found = super().newest(seen, wait)
        self.see_to_it()
        return found

    def see_to_it(self) -> None:
        """Note in `over` where the stream does not go on. It repeats its picture while the screen
        is still, so silence is a fault. The time from one look to the next does not count where
        that is long: this process had no turn then, nor had the thread that reads the stream."""
        now = linux.awake()
        if now - self.looked > shared.HELD_UP_SECONDS:
            # What has come in the meantime was heard after the look before, and before this one.
            self.heard = min(now, self.heard + now - self.looked)
        self.looked = now
        silent = now - self.heard > (linux.SLEPT_SECONDS if self.count else
                                     linux.FIRST_PICTURE_SECONDS)
        if silent or self.ended:
            self.fault = self.fault or ("" if self.ended else "nothing comes any more")
            self.over = linux.NEW_FILE if self.count else linux.NO_PICTURE

    def why(self) -> str:
        return self.fault or super().why()

    def interrupt(self) -> None:
        """Tell GStreamer to end (`linux.interrupt`), for whoever closes several at a time."""
        if not self.closing:
            self.closing = True
            self.until = linux.interrupt(self.process)

    def close(self) -> None:
        self.interrupt()
        linux.see_it_end(self.process, self.until)
        super().close()


class Shares(shared.Together):
    """The pictures of several screens in a ScreenCast session, each through a `Share` of its own,
    in one picture. They are all of one session. So where one of them cannot go on the whole does
    not, and the next session begins a file of its own."""

    def __init__(self, starts, whole: screens.Arranged, fps, patience) -> None:
        """`starts` has a function for each screen that starts its `Share`, and `whole` is how the
        screens lie in the picture."""
        self.started = linux.awake()
        super().__init__([shared.Part(*one) for one in zip(starts, whole.places)], whole.size,
                         pause=1 / float(fps), clock=linux.awake, patience=patience)

    def mend(self) -> None:
        for one in self.parts:
            one.grabber.see_to_it()
        if any(one.grabber.over is not None for one in self.parts):
            self.over = linux.NEW_FILE if self.count else linux.NO_PICTURE

    def why(self) -> str:
        return next(one.grabber.why() for one in self.parts if one.grabber.over is not None)

    def close(self) -> None:
        for one in self.parts:
            one.grabber.interrupt()     # so that they end at the same time
        super().close()

    @property
    def complete(self) -> bool:
        """Whether a picture with every screen in it has been handed over."""
        return self.count > 0 and all(one.shown for one in self.parts)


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


class Session:
    """The screens of the ScreenCast session whose holder listens at the socket `address`, in one
    picture. Every `Share` has a connection of its own, because only one program can use one.
    `patience` is how long the first picture of several waits for each (`shared.Together`), also
    where the programs are started anew before there was one with all of them."""

    def __init__(self, address, fps, patience: float | None = None) -> None:
        self.address, self.fps, self.patience = address, fps, patience
        self.fd, streams = connected(address)
        self.streams = [one for number, one in enumerate(streams)
                        if one.box is None or one.box not in [
                            other.box for other in streams[:number]]]
        self.twice = len(self.streams) < len(streams)
        self.boxes = [one.box or front_gnome.EVERYWHERE for one in self.streams]
        self.first: list[Share] = []            # those by which the screens are measured
        self.shapes: list[tuple[int, int]] = []
        self.whole = screens.Arranged((0, 0), ())
        self.begun: Shares | None = None        # what `begin` returned last for several

    def measure(self) -> str:
        """Start with each screen and find out how large it is. Returns why one of them does not
        tell it, and nothing where all have told it."""
        for number, one in enumerate(self.streams):
            fd = connected(self.address)[0] if number else self.fd
            self.first.append(Share(fd, one.node, self.fps))
        for one in self.first:
            if not one.measured(linux.FIRST_PICTURE_SECONDS):
                return one.why() if one.ended else "it said nothing"
        self.shapes = [one.shape for one in self.first]
        self.whole = screens.arrange(self.screens(), MOST)
        return ""

    def screens(self) -> list[screens.Screen]:
        """The screens beside each other. One of which the portal did not tell the place is to the
        right of those before it."""
        return [screens.Screen(one.box or (number, 0, 1, 1), shape)
                for number, (one, shape) in enumerate(zip(self.streams, self.shapes))]

    def told(self) -> dict:
        """What there is to say of several screens (`screens.told`)."""
        if self.twice:
            return {"screens": {"recorded": len(self.streams), "says": TWICE}}
        return screens.told(self.screens(), screens.ALL)

    def begin(self) -> Share | Shares:
        """What `shared.feed_screen` reads from now on. One screen goes on with the program by which
        it was measured. Several begin anew, because each can have to be made smaller."""
        if len(self.streams) == 1:
            return self.first.pop() if self.first else self.start(0, self.shapes[0], False)
        self.close()
        starts = []
        for number, (_, _, *size) in enumerate(self.whole.places):
            shape = self.shapes[number]
            as_it_is = [side & ~1 for side in shape] == size
            starts.append(functools.partial(self.start, number, shape if as_it_is else tuple(size),
                                            not as_it_is))
        if self.begun and self.begun.complete:
            self.patience = None
        self.begun = Shares(starts, self.whole, self.fps, self.patience)
        return self.begun

    def start(self, number: int, shape: tuple[int, int], scaled: bool, changed=None) -> Share:
        return Share(connected(self.address)[0], self.streams[number].node, self.fps, shape,
                     scaled, changed)

    def close(self) -> None:
        for one in self.first:
            one.interrupt()
        while self.first:
            self.first.pop().close()


def desktop(address, directory, fps, patience=None) -> int:
    """The program `desktop`: write the pictures of the session whose holder listens at the socket
    `address` to standard output, each new one, and the last one again once a second. In the place
    of those in which a window can be seen that is left out, a plain one is written; `directory` has
    the list, and gets what there is to say of several screens. The first picture of those waits for
    each of them for `patience` seconds, where that is said. Returns the exit code."""
    session = look = judge = None
    try:
        session = Session(address, fps, patience and float(patience))
        look = front_gnome.Desktop()
        judge = front.Judge(look.look, session.boxes, Path(directory), linux.awake,
                            gone_seconds=front_gnome.GONE_SECONDS, idle=lambda: look.idle)
        judge.see()     # a window that closes from now on is not missed in the first picture
        if missing := session.measure():
            print(f"GNOME feeder: no picture came ({missing})", file=sys.stderr)
            return linux.NO_PICTURE
        with contextlib.suppress(OSError):
            files.write_json(Path(directory, linux.SCREENS), session.told())
        size = session.whole.size

        def tells():
            return judge.failing is None or linux.awake() - judge.failing < FAILING_SECONDS
        out = Written(sys.stdout.buffer, *size, b"NV12", float(fps), linux.awake)
        code = shared.feed_screen(
            session.begin, size[0] * size[1] * 3 // 2, out, same_screen=tells, clock=linux.awake,
            judge=judge, plain=front.plain(*size), steady=True)
        # The loop ends with 0 where the reader has gone, which needs no new session, and where the
        # computer has slept or the extension is given up. The next file is not to begin then with
        # a reader for whom nothing changes on the screen.
        if code or out.gone:
            return code or 1
        if tells():
            return linux.NEW_FILE
        print(f"GNOME feeder: {judge.error}. So nothing is left out until the extension answers "
              "again", file=sys.stderr)
        return linux.NOT_TOLD
    except OSError as exc:
        print(f"GNOME feeder: {exc}", file=sys.stderr)
        return linux.NO_PICTURE
    finally:
        for one in (judge, look, session):
            if one:
                one.close()


if __name__ == "__main__":
    sys.exit(linux.main("jobos.client.recorder.gnome", {"desktop": desktop},
                        in_order=("desktop",)))
