"""The `jobos` command."""

from __future__ import annotations

import argparse
import contextlib
import errno
import io
import json
import os
import sqlite3
import sys
from pathlib import Path

from jobos import about, paths, programs, rows, update_window


MEANT = {
    "open": "`jobos server page --open` opens the page in your browser.",
    "start": "To start the {1}, type `jobos {0} autostart on`.",
    "restart": "To start the {1} anew, type `jobos {0} stop` and then `jobos {0} autostart on`.",
    "jobs": "`jobos server job list` lists them.",
    "log": "`jobos paths` names the directory `state`, in which the logs are.",
    "version": "`jobos --version` prints it.",
}
"""What people type who do not know the commands yet, and what each of them means. These are at the
most six words that somebody has typed and that are no command. Where a word is one of the recorder
or of the server, the parsers know that (`_Parser._check_value`). `{0}` and `{1}` stand for each of
`_PARTS`. `autostart on` leaves one that runs as it is, so `stop` stands before it for a new
start."""

_PARTS = (("client", "recorder"), ("server", "server"))


class _Version(argparse.Action):
    """`--version`: print `jobos` with its version, and end as the action of argparse does.

    The version names the commit of the install where there is one (`about.version`), and
    looking for it reads the metadata of the installed package. That is done here, when the
    option is given, and not where the parser is built: a parser is built for every
    command, and no other command needs the metadata.
    """

    def __call__(self, parser, namespace, values, option_string=None):
        print(f"jobos {about.version()}")
        parser.exit()


class _Home(argparse.Action):
    """`--home DIR`: keep the files of this run, and of the programs that it starts, under DIR.

    That holds from the option on. What is wrong with the words behind it is said with the help of
    the records (`_Parser.error`), and these are to be the ones under DIR.
    """

    def __call__(self, parser, namespace, values, option_string=None):
        if not values:
            # A script gives this whose variable for the directory is not set. It means another
            # JobOS than the ordinary one, so the command does not go on with that one.
            parser.exit(2, "jobos: `--home` was given an empty name. Name the directory that holds "
                           "the files of the run, or leave the option out for the ordinary JobOS "
                           "of this account.\n")
        # Through the environment, so that the programs this run starts use the same files.
        # Absolute, because they need not start in this directory.
        os.environ["JOBOS_HOME"] = str(Path(values).expanduser().absolute())


class _Parser(argparse.ArgumentParser):
    """The parser of `jobos`, and of every command below it: an option is taken as it is written
    out, and in no shorter form.

    argparse would also take the first letters of an option where no other option of the command
    begins with them. `jobos uninstall --d` would be a yes to deleting every recording, and what
    a shorter form means could change with every option that is added.
    """

    at_work = None      # the words that are being taken and what they gave so far, for `error`
    commands = None     # those below this one, where it has some
    others = ()         # the parsers in which somebody can mean a command that this one lacks
    mistaken = None     # what the command itself says of words that it does not take, if anything

    def __init__(self, **more):
        super().__init__(**{**more, "allow_abbrev": False})

    def add_argument(self, *names, **more):
        """As argparse adds one. What is one word of a few goes by those few, so a line that lacks
        it is told `on|off` and not the name that it has in the program."""
        if more.get("choices"):
            more.setdefault("metavar", "|".join(map(str, more["choices"])))
        return super().add_argument(*names, **more)

    def parse_known_args(self, args=None, namespace=None):
        typed = sys.argv[1:] if args is None else args      # as argparse has it
        self.at_work = typed, argparse.Namespace() if namespace is None else namespace
        try:
            taken, left = super().parse_known_args(*self.at_work)
            if left:
                self._mistake()
            return taken, left
        finally:
            self.at_work = None

    def _mistake(self):
        """End with what the command itself says of the words that were typed, where it knows what
        is meant with them: in one line and with status 1, as it refuses a word that it takes."""
        if self.mistaken and (says := self.mistaken(self.at_work[0])):
            self.exit(1, f"jobos: {says}\n")

    def error(self, message):
        """As argparse ends with a line that it does not take. Where that lacks nothing but the
        job, the line that has it is named: argparse takes the first word for the job, and would
        say of one that was typed that it is missing. Where nothing was typed and the parser has
        commands below it, its help lists them."""
        if self.at_work:
            self._mistake()
            from jobos.server import which_job
            whole = which_job.missing(self, *self.at_work)
            if not whole and self.commands and not self.at_work[0]:
                self.print_help(sys.stderr)
                self.exit(2)
            message = whole or message
        super().error(message)

    def add_subparsers(self, **more):
        """As argparse adds them. The commands get parsers of this class. Where a part names a
        class of its own for its commands, they get one that is both."""
        own = more.get("parser_class")
        if own is not None and not issubclass(own, _Parser):
            more["parser_class"] = type(own.__name__, (own, _Parser), {})
        self.commands = super().add_subparsers(**more)
        return self.commands

    def _check_value(self, action, value):
        """As argparse refuses a word that is no command, and lists those that are. Somebody who
        left out `client` or `server` is told the whole command before that list, or both where
        both have it, and so is somebody who typed one of the words of `MEANT`."""
        try:
            super()._check_value(action, value)
        except argparse.ArgumentError as listed:
            there = [f"`{other.prog} {value}` ({one.help})" for other in self.others
                     for one in other.commands._choices_actions if one.dest == value]
            # Behind `client` or `server` it is meant for that one, and behind `jobos` for both.
            said = [MEANT.get(value, "").format(*part) for part in _PARTS
                    if self.prog in ("jobos", f"jobos {part[0]}")]
            meant = f"Type {' or '.join(there)}." if there else " ".join(dict.fromkeys(said))
            if not meant:
                raise
            raise argparse.ArgumentError(
                None, f"there is no command `{self.prog} {value}`. {meant} {listed}") from None


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="jobos",
        description="Records the work on a job and keeps it, per job, for an agent to use.",
    )
    parser.add_argument("-v", "--version", action=_Version, nargs=0, default=argparse.SUPPRESS,
                        help="show program's version number and exit")
    parser.add_argument("--home", metavar="DIR", action=_Home,
                        help="keep the files of this run under DIR, as the variable JOBOS_HOME "
                             "does: a second, separate copy of JobOS on one account")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")

    from jobos import connect, hermes, mcp, setup, uninstall, update, words
    from jobos.client import cli as client_cli
    from jobos.server import cli as server_cli
    setup.add_parser(commands)
    server_cli.add_parser(commands)
    client_cli.add_parser(commands)
    hermes.add_parser(commands)
    connect.add_parsers(commands)
    mcp.add_parser(commands)
    words.add_parser(commands)
    update.add_parser(commands)
    uninstall.add_parser(commands)

    show = commands.add_parser("paths", help="show where JobOS keeps its files")
    show.add_argument("--json", action="store_true", help="print the directories as JSON")
    show.set_defaults(run=_paths)

    # Everybody tries this word, and `help client pause` is what `client pause --help` is.
    asked = commands.add_parser("help", add_help=False)
    asked.add_argument("words", nargs="*")
    asked.set_defaults(run=lambda args: parser.parse_args([*args.words, "--help"]))

    client, server = commands.choices["client"], commands.choices["server"]
    parser.others, client.others, server.others = (client, server), (server,), (client,)
    return parser


def _paths(args: argparse.Namespace) -> int:
    found = paths.dirs()
    named = {"config": str(found.config), "data": str(found.data), "state": str(found.state)}
    if args.json:
        print(json.dumps(named, indent=2))
    else:
        for name, where in named.items():
            print(f"{name:7} {where}")
    return 0


def _write_utf8_where_windows_would_not(platform: str | None = None) -> None:
    """On Windows, have a standard output and a standard error that are no console write
    UTF-8.

    Python before 3.15 writes a file or a pipe there in the code page of Windows, which
    lacks most characters. A brief or a transcript with one of them came out with an
    escape in the place of the character, where a program that reads the output and a
    person who opens the file expect the text. Python writes UTF-8 there from 3.15 on, and
    this has every Python do so.

    A console is left as Python opened it. So is every stream where the person has named
    an encoding in `PYTHONIOENCODING`: Python opened the streams in that one, and it is
    what the person asked for. Nothing else about a stream changes, and a stream that
    cannot be told is left as it is, as `_escape_what_the_output_lacks` leaves it. On
    another system nothing is done, whatever `platform` names in the place of this one:
    there the encoding of an output is that of the person's locale.
    """
    platform = sys.platform if platform is None else platform
    if platform != "win32" or os.environ.get("PYTHONIOENCODING", "").partition(":")[0]:
        return
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and not stream.isatty():
            stream.reconfigure(encoding="utf-8", errors=stream.errors)


def _escape_what_the_output_lacks() -> None:
    """Have the standard output and the standard error write a character that their
    encoding lacks as an escape, such as `\\xe9`, where they would fail on it.

    The commands print what other people wrote: a note, a transcript, the name of a
    computer or of a file. Where the output is in an older encoding, as it is where the
    person's locale or `PYTHONIOENCODING` names one, one such character would end a
    command with an error after a part of its output, or after none.

    Nothing else about a stream changes: not its encoding, and not the ends of its lines.
    A stream that cannot be told is left as it is. That is one that a test or another
    program put in the place of Python's own, and also no stream at all, which is what a
    process has that Windows starts without a console.
    """
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")


class _Unread(BrokenPipeError):
    """The program that read the standard output or the standard error has ended."""


@contextlib.contextmanager
def _watched(stream):
    """Have a write to `stream`, the standard output or the standard error, raise `_Unread` where
    its reader has ended. At the end what is still held back is written out, and where nobody
    reads that, nothing is raised any more: the command has done its work. What is written to a
    terminal is broken between words (`rows.between_words`).

    The system has one error for every pipe without a reader, that of a connection and of another
    program's input among them, and it does not say which it was. The stream cannot be asked for
    it later either: a write that fails has taken its text with it, and the next one, of nothing,
    succeeds. So the error gets its name where it arises, in the file under the stream. A stream
    that a test or another program put in the place of Python's own is left as it is.

    Python writes out both streams once more when it ends, and has a complaint and a status of
    its own for a failure. So a stream without a reader leads to the null device afterward.
    """
    buffer = getattr(stream, "buffer", None)
    file = getattr(buffer, "raw", buffer)       # `python -u` has no buffer between the two
    if not isinstance(file, io.RawIOBase):
        yield
        return
    write, unread = file.write, False

    def named(data):
        nonlocal unread
        try:
            return write(data)
        except OSError as error:
            # Windows can say EINVAL of such a pipe.
            if error.errno not in (errno.EPIPE, errno.EINVAL):
                raise
            unread = True
            raise _Unread(error.errno, error.strerror) from None

    file.write = named
    try:
        with rows.between_words(stream):
            yield
    finally:
        with contextlib.suppress(OSError):      # any other error is raised again at Python's end
            stream.flush()
        vars(file).pop("write", None)
        if unread:
            nowhere = os.open(os.devnull, os.O_WRONLY)
            os.dup2(nowhere, file.fileno())
            os.close(nowhere)


def main(argv: list[str] | None = None) -> int:
    """Run the command that `argv` or the command line names. Returns its exit status."""
    if argv is None:        # this process is the command, and not one that calls it
        if sys.platform == "win32" and update_window.at_work(update_window.mark(paths.dirs())):
            # Before the commands are loaded, which takes longest: this one is in uv's way.
            print(f"jobos: {update_window.SAYS}", file=sys.stderr)
            return 1
        programs.close_files()
        programs.look_on_the_path_alone()
    _write_utf8_where_windows_would_not()
    _escape_what_the_output_lacks()
    with _watched(sys.stderr), _watched(sys.stdout):
        try:
            return _run(argv)
        except _Unread:
            # Said, because a command that changes something can have been in the middle of it.
            with contextlib.suppress(OSError):
                print("jobos: the program that read this output has ended, and this command with "
                      "it, before it was done.", file=sys.stderr)
            return 1


def _run(argv: list[str] | None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "json", False):
        rows.as_printed(sys.stdout)     # a line that is broken within a text is no JSON any more
    run = getattr(args, "run", None)
    if run is None:
        parser.print_help()
        return 2
    try:
        return run(args)
    except OSError as error:
        # Every command comes through here, so one that has nothing of its own to say of a
        # file or a directory that the system refuses need not catch it.
        refused = paths.refused(error)
        if refused is None:
            raise
        print(f"jobos: {refused}", file=sys.stderr)
        return 1
    except sqlite3.Error as error:
        # So it is with the server's records, the one thing that JobOS keeps in SQLite, where
        # they cannot be written or reached now. Any other error of SQLite keeps its
        # traceback.
        from jobos.server import run as server, store
        if not store.out_of_reach(error):
            raise
        print(f"jobos: {store.unusable(server.store_path(paths.dirs()), error)}",
              file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        # A command that knows what it was in the middle of says that itself.
        print("\njobos: ended by Ctrl-C, before it was done.", file=sys.stderr)
        return 130
