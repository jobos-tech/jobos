"""A program whose lines are read while it runs.

A program that asks a person for something prints what to do and waits. Where its output is a
pipe, it can hold back what it prints until enough has come together or until it ends, as Python
does unless it is told otherwise, and what was printed is then read when the wait is over. Where
its output is a terminal, each line is written at once. So `Program` can give a program a
pseudo-terminal: the system's stand-in for a terminal, at whose other end is this process in the
place of a window. Python has none on Windows, and there a program gets a pipe.
"""

from __future__ import annotations

import contextlib
import os
import queue
import re
import select
import signal
import subprocess
import threading
import time

from jobos import files, programs

WINDOWS = files.WINDOWS

COLUMNS = 1000
"""How wide the pseudo-terminal says it is. A program breaks a line that is wider than its
terminal, and an address that is broken in two leads nowhere."""

LOOK = 0.1
"""How often, in seconds, it is looked whether a program from which nothing comes has ended."""

REST = 0.5
"""For how many seconds the output of a program that has ended is read on. As a rule the output
ends with the program. What the program started can hold it open, as a browser does that it
opened, and what comes after this time is not the program's."""

GRACE = 3
"""How many seconds a program has to end by itself that was asked to."""

END_SECONDS = 10
"""How long the system's own tool has to end a program on Windows, and the thread that reads to
end after its program."""

_NOT_TEXT = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"     # the address of a link, a title
                       r"|\x1b\[[0-?]*[ -/]*[@-~]"              # a color, a move of the cursor
                       r"|\x1b[ -/]*[0-~]"                      # any other sequence
                       r"|[\x00-\x08\x0a-\x1f\x7f]")            # a control character but the tab
"""What a program writes for its terminal and not for the person."""


class Program:
    """A program that was started, with its output and its errors as lines in the order in which
    it wrote them.

    `command` is started with the environment `env`. With `terminal` its output is a
    pseudo-terminal, else a pipe. `typed` is what it reads: `subprocess.DEVNULL` for nothing,
    `subprocess.PIPE` for what `type` writes, or the number of an open file of the caller's.
    Raises `OSError` where the command cannot be started.

    The program is the first of a group of its own, so that all it started can be ended with it.
    Used in a `with` block, it is ended at the end of the block.

    Whoever reads to the end asks for the status first and for a line then: where the status is
    a number and no line comes, every line has been given. The other way round the program can
    write its last line and end between the two questions.
    """

    def __init__(self, command: list[str], env: dict[str, str], terminal: bool, typed: int):
        self._lines: queue.SimpleQueue[bytes | None] = queue.SimpleQueue()
        self._rest = b""                        # what came of a line that has not ended
        self._typed = ""
        self._read_out = False                  # whether every line has been given
        self._ended: float | None = None        # when the program was first seen to have ended
        # The program's end of the terminal. It stays open here until the program has ended and was
        # read: a Mac throws away what nobody has read yet once nothing has that end open any more.
        ours, its = _pseudo_terminal() if terminal else (None, None)
        self._its = its
        if terminal:        # a program goes by these two before it asks its terminal
            env = {name: env[name] for name in env if name not in ("COLUMNS", "LINES")}
        try:
            self._child = subprocess.Popen(
                command, env=env, stdin=typed, stdout=subprocess.PIPE if its is None else its,
                stderr=subprocess.STDOUT, **own_group(), **programs.of_the_person())
        except BaseException:
            for end in (ours, its) if terminal else ():
                os.close(end)
            raise
        self._output = self._child.stdout or os.fdopen(ours, "rb", buffering=0)
        self._reader = threading.Thread(target=self._read, name="jobos-talk", daemon=True)
        self._reader.start()

    def __enter__(self) -> Program:
        return self

    def __exit__(self, *_) -> None:
        self.end()

    def line(self, seconds: float) -> str | None:
        """The next line, without its end and without what is written for a terminal alone. None
        where none has come within `seconds`, and at once where the program has ended and every
        line was given. A program that has ended is read to its end, which can take `REST` longer.

        Of a line that was written over, as a count of percents is, the text is given that stood
        there last. A text that has no end of a line yet can still go on, so it is given only
        when the program has ended. In the place of what was typed stands `...`.
        """
        until = time.monotonic() + seconds
        while not self._read_out:
            left = until - time.monotonic()
            try:
                raw = self._lines.get(timeout=max(0.0, min(left, LOOK)))
            except queue.Empty:
                if not self._is_over():
                    if left <= 0 and self._ended is None:
                        return None
                    continue
                raw = None
            if raw is None:
                self._read_out = True
                raw, self._rest = self._rest, b""
                if not raw:
                    break
            return self._text(raw)
        return None

    def type(self, text: str) -> None:
        """Write `text` to the program as one line and end its input. A program that does not
        read any more is left as it is: its status says what became of it."""
        self._typed = text
        with contextlib.suppress(OSError, ValueError):
            self._child.stdin.write(text.encode() + b"\n")
        with contextlib.suppress(OSError, ValueError):
            self._child.stdin.close()

    def status(self) -> int | None:
        """The number with which the program ended, or None while it runs."""
        return self._child.poll()

    def end(self) -> None:
        """End the program with all that it started. One that has ended by itself is not ended
        again, and what it left running stays: that can be the browser in which the person
        approves something."""
        if self._child.poll() is None:
            end_with_all(self._child)
        if self._child.stdin is not None:
            with contextlib.suppress(OSError):
                self._child.stdin.close()
        # On Windows the thread waits on for as long as something holds the output open.
        self._reader.join(END_SECONDS)

    def _is_over(self) -> bool:
        """Whether the program has ended, and the time after its end in which it is read on."""
        if self._child.poll() is None:
            return False
        if self._ended is None:
            self._ended = time.monotonic()
        return time.monotonic() - self._ended >= REST

    def _read(self) -> None:
        """The thread that reads. It closes the output, so that nothing closes it meanwhile."""
        with self._output:
            while True:
                # Windows cannot say of a pipe whether something has come.
                if not WINDOWS and not select.select([self._output], [], [], LOOK)[0]:
                    if self._is_over():
                        break
                    if self._child.poll() is not None:
                        self._let_go()
                    continue
                try:
                    came = os.read(self._output.fileno(), 65536)
                except OSError:         # so Linux says that nobody has the pseudo-terminal open
                    came = b""
                if not came:
                    break
                *whole, self._rest = (self._rest + came).split(b"\n")
                for raw in whole:
                    self._lines.put(raw)
                if self._is_over():
                    break
            self._let_go()
        self._lines.put(None)

    def _let_go(self) -> None:
        """Close the program's end of the terminal here."""
        if self._its is not None:
            os.close(self._its)
            self._its = None

    def _text(self, raw: bytes) -> str:
        shown = raw.decode("utf-8", "replace").rstrip("\r").rpartition("\r")[2]
        text = _NOT_TEXT.sub("", shown)
        return text.replace(self._typed, "...") if self._typed else text


def own_group() -> dict:
    """The keyword arguments with which `subprocess` starts a program so that `end_with_all` ends
    all that it started: as the first of a group of its own, and on Windows without a window."""
    return programs.quiet() if WINDOWS else {"start_new_session": True}


def _pseudo_terminal() -> tuple[int, int]:
    """The two ends of a new pseudo-terminal: the one that is read here, and the program's."""
    import pty
    import termios
    ours, its = pty.openpty()
    termios.tcsetwinsize(its, (24, COLUMNS))
    return ours, its


def end_gently(child: subprocess.Popen) -> None:
    """End a program that was given the terminal of this one. It is asked to end first, so that
    it can leave the terminal as it found it."""
    if child.poll() is not None:
        return
    if not WINDOWS:         # there a program cannot be asked
        child.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired):
            child.wait(GRACE)
            return
    end_with_all(child)


def end_with_all(child: subprocess.Popen) -> None:
    """End a process that leads a group of its own, with everything in that group. Windows ends
    no group, but the tree under a process."""
    try:
        if WINDOWS:
            subprocess.run([programs.of_windows("taskkill"), "/PID", str(child.pid), "/T", "/F"],
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=END_SECONDS,
                           **programs.quiet())
        else:
            os.killpg(child.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    if child.poll() is None:
        child.kill()
    child.wait()


def end_command(child: subprocess.Popen) -> None:
    """End a command of Hermes, and leave a gateway that it has started: the person's own chats can
    be at work in that one as well. A gateway leads a group of its own on Linux and macOS. Windows
    has it in the tree under the command, so the command is ended alone there. It is the launcher
    of a Python program, and that program ends with its launcher."""
    if WINDOWS:
        child.kill()
        child.wait()
    else:
        end_with_all(child)
