"""Stand-ins for programs that start at once.

A test writes a stand-in for a program down as a Python source, and has the code under test start it
as it starts the program. Most of what such a call takes is the start of a Python, and tests that
make hundreds of calls wait for little else. There are two ways around that start, and every other
program is started as before in both.

`popen` gives what takes the place of `subprocess.Popen`: the call of a stand-in is a fork of the
test process, which runs the same source. It is a process like the started one, with its own number,
pipes, directory, environment and session. It can be waited for, it can hang, and a signal ends it.
Windows has no fork, so there everything is started as before.

`run` gives what takes the place of `subprocess.run`, for a stand-in that reads and writes files,
says something and ends: the test process itself runs its source, on every system.
"""

import builtins
import functools
import io
import json
import os
import pathlib
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
import warnings
from pathlib import Path

FLAGS = {"-B", "-E", "-I", "-P", "-S"}
"""The options of Python with which stand-ins are started, none of which matters to one."""

MOST = 4096
"""The first number that no open file of a test process has."""

AS_THEY_ARE = [(owner, {name: part for name, part in vars(owner).items()
                        if not re.match("_[^_]", name)}) for owner in (
    builtins, io, json, os, pathlib, re, shlex, shutil, signal, subprocess, threading, time,
    *pathlib.PosixPath.__mro__[:-1])]
"""What a stand-in uses, from before a test has put something in the place of a part of it. What a
module keeps for itself is left alone: `threading` gives a fork new locks."""


@functools.lru_cache(maxsize=32)
def _compiled(source: str):
    return compile(source, "<stand-in>", "exec")


def _ended(ending: SystemExit) -> int:
    """The status that a Python ends with after this."""
    if ending.code is None or isinstance(ending.code, int):
        return (ending.code or 0) & 0xFF
    print(ending.code, file=sys.stderr)
    return 1


def _as_they_were() -> list:
    """Put back what a test has replaced. Returns what was in its place, to be put there again."""
    changed = []
    for owner, before in AS_THEY_ARE:
        for name, part in before.items():
            now = vars(owner).get(name, part)
            if now is not part:
                changed.append((owner, name, now))
                setattr(owner, name, part)
    return changed


def _play(code, words: list[str], env, popen, first) -> None:
    """Be the stand-in, in the process that was forked for it, and end with its status. `first` is
    what the caller has done in the new process before the program begins, or None."""
    status = 1
    try:
        if first is not None:
            first()
        # One of these pipes tells the test process that the program was started.
        os.closerange(3, MOST)
        _as_they_were()
        subprocess.Popen = popen
        if signal.getsignal(signal.SIGINT) != signal.SIG_IGN:   # which a program inherits
            signal.signal(signal.SIGINT, signal.default_int_handler)
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        signal.signal(signal.SIGPIPE, signal.SIG_IGN)
        if env is not None:
            os.environ.clear()
            os.environ.update(env)
        sys.argv = words
        sys.stdin = open(0, closefd=False)
        sys.stdout = open(1, "w", closefd=False)
        sys.stderr = open(2, "w", buffering=1, errors="backslashreplace", closefd=False)
        try:
            exec(code, {"__name__": "__main__", "__file__": words[0], "__builtins__": builtins})
            status = 0
        except SystemExit as ending:
            status = _ended(ending)
        for thread in threading.enumerate():
            if thread is not threading.current_thread() and not thread.daemon:
                thread.join()
        sys.stdout.flush()
        sys.stderr.flush()
    except KeyboardInterrupt:
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        os.kill(os.getpid(), signal.SIGINT)
    except BaseException:
        traceback.print_exc()
    finally:
        os._exit(status)


def _of(words: list[str], env, sources: tuple[str, ...]) -> list[str] | None:
    """The words with which a stand-in is called, its source first, where these words start one of
    `sources`: by the Python of the tests, or by a shell script that does nothing but that."""
    if words[0] == sys.executable:
        rest = words[1:]
        while rest and rest[0] in FLAGS:
            rest.pop(0)
        return rest if rest and os.path.basename(rest[0]) in sources else None
    program = shutil.which(words[0], path=(os.environ if env is None else env).get("PATH"))
    try:
        first, *lines = Path(program or "").read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return None
    if first != "#!/bin/sh" or not lines or any(not line.startswith("#") for line in lines[:-1]) \
            or not re.fullmatch(r"exec '[^$]*(\"\$0\" )?\"\$@\"", lines[-1]):
        return None
    _exec, *called, _all = shlex.split(lines[-1])
    called = [program if word == "$0" else word for word in called]
    return _of([*called, *words[1:]], env, sources) if called[0] == sys.executable else None


def popen(*sources: str) -> type:
    """What takes the place of `subprocess.Popen` where stand-ins are started. `sources` are the
    names of the files with their sources."""
    class Popen(subprocess.Popen):
        def __init__(self, args, *more, **options):
            called = None
            if hasattr(os, "fork") and not more and not isinstance(args, (str, bytes)) \
                    and not {"shell", "executable", "pass_fds"} & options.keys():
                called = _of([os.fspath(word) for word in args], options.get("env"), sources)
            if called is None:
                super().__init__(args, *more, **options)
                return
            code = _compiled(Path(called[0]).read_text(encoding="utf-8"))
            # It warns of threads. A stand-in uses nothing that another thread of the tests holds.
            warnings.filterwarnings("ignore", "This process", DeprecationWarning)
            first = options.pop("preexec_fn", None)
            super().__init__(args, preexec_fn=functools.partial(
                _play, code, called, options.get("env"), Popen, first), **options)

    return Popen


def run(*sources: str):
    """What takes the place of `subprocess.run` where stand-ins are called that end by themselves
    and start nothing. `sources` are the names of the files with their sources."""
    start = subprocess.run
    plain = {"capture_output", "encoding", "errors", "stdin", "timeout"}

    def run(args, **options):
        called = (_of([os.fspath(word) for word in args], None, sources)
                  if options.keys() == plain and options["stdin"] == subprocess.DEVNULL else None)
        if called is None:
            return start(args, **options)
        code = _compiled(Path(called[0]).read_text(encoding="utf-8"))
        status, before, changed = 0, (sys.argv, sys.stdin, sys.stdout, sys.stderr), _as_they_were()
        said, complained = io.StringIO(), io.StringIO()
        sys.argv, sys.stdin, sys.stdout, sys.stderr = called, io.StringIO(), said, complained
        try:
            exec(code, {"__name__": "__main__", "__file__": called[0], "__builtins__": builtins})
        except SystemExit as ending:
            status = _ended(ending)
        except Exception:
            traceback.print_exc()
            status = 1
        finally:
            sys.argv, sys.stdin, sys.stdout, sys.stderr = before
            for owner, name, part in changed:
                setattr(owner, name, part)
        return subprocess.CompletedProcess(args, status, said.getvalue(), complained.getvalue())

    return run
