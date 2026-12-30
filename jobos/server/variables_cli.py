"""`jobos server env`: the environment variables of a job (`jobos.server.variables`), read from the
server's records and written into them.

Like the other managing commands these work on the records directly and do not need the server to be
running. What an environment gives, and the sentence of what is refused, are those of `Variables`.

Only `get` and `dotenv` print values. No command takes one as an argument, because the list of
running programs and the history of a shell keep these. `set` asks for it at a terminal, which does
not show what is typed, or reads it from a file. What a command is given and does not take it does
not repeat.

`run` starts a program with the variables of an environment in its own. On Linux and macOS the
command becomes the program. On Windows, where no process can, it starts the program and waits for
it.
"""

from __future__ import annotations

import argparse
import contextlib
import getpass
import json
import os
import re
import signal
import subprocess
import sys
import warnings

from jobos import files, paths, programs
from jobos.server import run, variables
from jobos.server.refused import Refused
from jobos.server.store import Store
from jobos.server.variables import DEFAULT, VALUE_BYTES

FILE_BYTES = VALUE_BYTES + len("\ufeff\r\n".encode("utf-8"))
"""How much a file with one value may hold: the value, a byte order mark in front of it and a line
break behind it."""

IMPORT_BYTES = 4 * 1024 * 1024
"""How much a file to import may hold."""

TYPED_BYTES = 512
"""How many bytes a value may have that is typed or pasted at the question, except on Windows, where
each key is read by itself. A terminal hands over only part of a long line, without a word: 4,095
bytes on Linux and 1,023 on macOS, and fewer where something was deleted from a line that was full.
A part looks like a whole value, so the number is far below both."""

NARROWED = ("Other accounts of this computer could read the directory of the records. It is closed "
            "to them now, because values lie in it.")
UNSETTLED = ("A value that was replaced or removed can still be read in the files of the records, "
             "because another program had them open. JobOS tries again at the next change of a "
             "value, at the next deletion and when the server next starts.")

WHO = """\
These can read a value: every program that runs under your account, and so an
agent that has a terminal or can read files; whoever holds the owner token of
this server, which a pass of a package that you installed is given; a program
that you start with `run`, and what that program starts itself; and an
administrator of the computer. A copy of the records holds the values too: a
backup, a snapshot of the disk. So does a recording of a screen on which a
value was shown.

What an agent reads goes to the provider of its model. JobOS gives the agent no
tool that reads a value. That is a rule of its tools and no wall."""
"""Who can read a value, for the help of the commands."""

USE = """\
To have a tool use a value without putting it into a command or into a request
to a model, start it with `jobos server env run acme --env dev -- PROGRAM`. An
agent can be told to use this line. It sees what the program prints: a program
that prints its environment shows the values to the agent too. `run` isolates
nothing."""
"""What `run` is for and what it is not, for its help."""


class _Parser(argparse.ArgumentParser):
    """The parser of a command on whose line somebody can type a value. Below the usage it answers
    whatever it does not take with the sentence `says`, because those of argparse repeat what was
    typed.

    With `starts` everything behind `--` is a program and what it is given, options too. It is taken
    off here, because argparse would also take a program without the `--`, and read the options of
    that one as those of the command.
    """

    says = "this takes what stands above, no more and no less, and no value of a variable"
    starts = False

    def parse_known_args(self, args=None, namespace=None):
        program = []
        if self.starts:
            at = args.index("--") if "--" in args else len(args)
            args, program = args[:at], args[at + 1:]
        namespace, left = super().parse_known_args(args, namespace)
        if left or self.starts and not any(program[:1]):
            self.error("")
        if self.starts:
            namespace.program = program
        return namespace, left

    def error(self, message):
        super().error(self.says)


def _name(typed: str) -> str:
    """The name of a job, an environment or a variable as it is typed. Whether there is one is for
    the records to say, but not of `NAME=value`, which `env` and `docker run --env` take: their
    sentence shows the name. None of the three can hold the sign."""
    if "=" in typed:
        raise ValueError("a value stands behind the name")
    return typed


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the commands to `jobos server`. `guarded` turns what the records refuse into one line on
    the terminal, as it does for the other commands."""
    env = actions.add_parser("env", help="the environment variables of a job: the passwords, keys "
                                         "and addresses that its tools read",
                             description=f"{WHO}\n\n{USE}",
                             formatter_class=argparse.RawDescriptionHelpFormatter)
    # `actions` makes others, and `env` makes its commands like itself. It stays what `jobos` has
    # made it as well, so that an option is taken only as it is written out.
    env.__class__ = type(_Parser.__name__, (_Parser, type(env)), {})
    env_actions = env.add_subparsers(dest="env_action", metavar="ACTION", required=True)

    listing = env_actions.add_parser(
        "list", help="list the variables of each environment of a job, without their values")
    listing.add_argument("job", type=_name)
    listing.add_argument("environment", nargs="?", metavar="ENVIRONMENT", type=_name,
                         help="list what a tool gets that asks for this environment, and which "
                              "environment each variable comes from")
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(run=guarded(_list))

    get = env_actions.add_parser("get", help="print the value that a tool gets for a name")
    get.add_argument("job", type=_name)
    get.add_argument("name", metavar="NAME", type=_name)
    _environment(get)
    get.set_defaults(run=guarded(_get))

    setting = env_actions.add_parser(
        "set", help="set a variable, whose value is asked for or read from a file",
        description=f"On Linux and macOS a value of up to {TYPED_BYTES} bytes can be typed or "
                    "pasted, and a longer one goes in with --file. A terminal there hands over "
                    "only part of a long line without a word: 4,095 bytes on Linux and 1,023 on "
                    "macOS. On macOS it takes no key any more, not even Enter, once a line has "
                    "1,024 bytes, until a character is deleted or the question is ended with "
                    "Ctrl-C.")
    setting.says = ("this takes a job, the name of a variable and the options above, and no value: "
                    "the list of running programs and the history of a shell would keep it. Leave "
                    "the value out to be asked for it, or name a file that holds it with --file")
    setting.add_argument("job", type=_name)
    setting.add_argument("name", metavar="NAME", type=_name)
    _environment(setting)
    setting.add_argument("--description", metavar="TEXT",
                         help="what the variable is for, in one line that the list shows; given "
                              "alone it leaves the value as it is")
    setting.add_argument("--file", metavar="FILE",
                         help="read the value from this file, as UTF-8 and without the line break "
                              "at its end; - is the standard input")
    setting.add_argument("--replace", action="store_true",
                         help="put the new value in the place of another one without asking")
    setting.set_defaults(run=guarded(_set))

    unset = env_actions.add_parser("unset", help="remove a variable")
    unset.add_argument("job", type=_name)
    unset.add_argument("name", metavar="NAME", type=_name)
    _environment(unset)
    unset.add_argument("--yes", action="store_true", help="remove it without asking")
    unset.set_defaults(run=guarded(_unset))

    importing = env_actions.add_parser(
        "import", help="set the variables of a file of lines NAME=value, all of them or none",
        description="Set the variables of a file of lines NAME=value, all of them or none. The "
                    "value is everything behind the first = of a line, quotes and blanks too. "
                    "Empty lines and lines that begin with # are passed over, and of a name that "
                    "comes twice the later line counts.")
    importing.add_argument("job", type=_name)
    importing.add_argument("file", metavar="FILE",
                           help="the file, which is UTF-8; - is the standard input")
    _environment(importing)
    importing.add_argument("--replace", action="store_true",
                           help="put the values of the file in the place of those that are there")
    importing.add_argument("--dry-run", action="store_true",
                           help="say what would be added, changed and left as it is, and write "
                                "nothing")
    importing.set_defaults(run=guarded(_import))

    dotenv = env_actions.add_parser(
        "dotenv", help="write the variables that a tool gets as a file of lines NAME=value")
    dotenv.add_argument("job", type=_name)
    _environment(dotenv)
    dotenv.set_defaults(run=guarded(_dotenv))

    start = env_actions.add_parser(
        "run", help="start a program with the variables that a tool gets in its environment",
        usage="%(prog)s [-h] [--env ENVIRONMENT] job\n"
              "                            -- PROGRAM [ARGUMENT ...]",
        description=USE, formatter_class=argparse.RawDescriptionHelpFormatter)
    start.starts = True
    start.says = ("this takes a job and the options above, then `--`, and behind it the program to "
                  "start with everything that it is given. A variable is set with `jobos server "
                  "env set`")
    start.add_argument("job", type=_name)
    _environment(start)
    start.set_defaults(run=guarded(_run))

    env.says = (f"ACTION is one of {', '.join(env_actions.choices)}: `jobos server env --help` "
                "says what each does")


def _environment(command: argparse.ArgumentParser) -> None:
    command.add_argument("--env", metavar="ENVIRONMENT", default=DEFAULT, type=_name,
                         help=f"the environment, such as dev or prod (default: {DEFAULT})")


@contextlib.contextmanager
def _records(job: str):
    """The server's records, for one command about a job that exists."""
    store = Store(run.store_path(paths.prepare(paths.dirs())))
    try:
        store.job(job)
        yield store
    finally:
        store.close()


def _list(args: argparse.Namespace) -> int:
    with _records(args.job) as store:
        if args.environment is None:
            found = {"environments": store.variables.listed(args.job)}
        else:
            found = {"environment": args.environment,
                     "variables": store.variables.listed_for(args.job, args.environment)}
        found["unsettled"] = store.unsettled()
    if args.json:
        print(json.dumps(found, indent=2))
        return 0
    if args.environment is None:
        parts = [(f"{_title(one['name'])}, {_counted(one['variables'])}", one["variables"])
                 for one in found["environments"]]
    else:
        asks = "no environment" if args.environment == DEFAULT else args.environment
        parts = [(f"A tool that asks for {asks} gets {_counted(found['variables'])}",
                  found["variables"])]
    every = [one for _, held in parts for one in held]
    names = max((len(_label(one)) for one in every), default=0)
    places = max((len(_title(one["environment"])) for one in every if "environment" in one),
                 default=0)
    for head, held in parts:
        print(head)
        for one in held:
            comes = f"{_title(one['environment']):{places}}  " if "environment" in one else ""
            print(f"  {_label(one):{names}}  {comes}{one['description']}".rstrip())
    if args.environment is None and not every:
        print(f"Add one with: jobos server env set {args.job} NAME")
    if found["unsettled"]:
        print(UNSETTLED)
    return 0


def _title(environment: str) -> str:
    """The name of an environment as a list shows it."""
    return "Default" if environment == DEFAULT else environment


def _label(variable: dict) -> str:
    return variable["name"] + (" (empty)" if variable["empty"] else "")


def _counted(held: list) -> str:
    return f"{len(held) or 'no'} variable{'' if len(held) == 1 else 's'}"


def _get(args: argparse.Namespace) -> int:
    with _records(args.job) as store:
        value = store.variables.asked_one(args.job, args.env, args.name)
    _write(value + "\n")
    return 0


def _set(args: argparse.Namespace) -> int:
    what, terminal = f"{args.env}/{args.name}", _terminal()
    # A value from the standard input has taken the place where an answer would be typed.
    asks = terminal.interactive() and args.file != "-"
    with _records(args.job) as store:
        # Before a value is typed for nothing.
        wrong = (variables.bad_name(args.name) or variables.bad_environment(args.env)
                 or variables.bad_description(args.description or ""))
        if wrong:
            raise ValueError(wrong)
        kept = store.variables
        try:
            there, revision = kept.value(args.job, args.env, args.name)
        except Refused:
            there, revision = None, 0
        if args.file is not None:
            text = _read(args.file, FILE_BYTES, f"a value has {VALUE_BYTES:,} bytes at the most")
            value = re.sub(r"\r?\n\Z", "", text)
        elif revision and args.description is not None:
            value = None            # it stays
        elif asks:
            try:
                value = _typed(args.name)
            except (KeyboardInterrupt, EOFError):
                print("\nNothing was changed.")
                return 1
        else:
            raise ValueError("nobody is there to be asked for the value: `--file FILE` reads it "
                             "from a file, and `--file -` from the standard input")
        if revision and value not in (None, there) and not args.replace:
            if not asks:
                raise ValueError(f"{what} has a value already, and nobody is there to be asked. "
                                 "`--replace` puts the new one in its place, and the old one is "
                                 "gone then")
            if not _agreed(terminal, f"{what} has a value already. Put the new one in its place? "
                                     "The old one is gone then. [y/N]"):
                print("Nothing was changed.")
                return 1
        new = args.env not in [one["name"] for one in kept.listed(args.job)]
        outcome = kept.set(args.job, args.env, args.name, "command", revision, value,
                           args.description)
        if outcome == "same":
            print(f"{what} was like this already, so nothing was changed.")
            return 0
        print(f"{outcome.capitalize()} {what}{', which is empty' if value == '' else ''}.")
        _news(store, args.env if new else None)
    return 0


def _unset(args: argparse.Namespace) -> int:
    what, terminal = f"{args.env}/{args.name}", _terminal()
    with _records(args.job) as store:
        _, revision = store.variables.value(args.job, args.env, args.name)
        if not args.yes and not terminal.interactive():
            raise ValueError(f"this removes {what} for good, and nobody is there to be asked. "
                             "`--yes` removes it without the question")
        if not args.yes and not _agreed(
                terminal, f"Remove {what}? The tools that read it no longer get it, and it cannot "
                          "be brought back. [y/N]"):
            print("Nothing was removed.")
            return 1
        store.variables.remove(args.job, args.env, args.name, "command", revision)
        print(f"Removed {what}.")
        _news(store)
    return 0


def _import(args: argparse.Namespace) -> int:
    with _records(args.job) as store:
        text = _read(args.file, IMPORT_BYTES, "a file to import has 4 MiB at the most")
        entries = variables.read(text)
        there = {one["name"]: one["variables"] for one in store.variables.listed(args.job)}
        seen = {one["name"]: one["revision"] for one in there.get(args.env, [])}
        try:
            told = store.variables.take(args.job, args.env, entries, "command",
                                        seen if args.replace else {}, dry=args.dry_run)
        except Refused as refused:
            if refused.code != "changed_since" or args.replace:
                raise
            raise ValueError(f"{refused}, so nothing was imported. `--replace` puts the values of "
                             "the file in the place of those that are there") from None
        if not entries:
            print(f"No variable stands in {_named(args.file)}, so nothing was imported.")
            return 0
        takes = ", which takes `--replace`" if args.dry_run and not args.replace else ""
        same = "left as it is" if len(told["same"]) == 1 else "left as they are"
        for names, done in ((told["added"], f"added to {args.env}"),
                            (told["changed"], f"changed in {args.env}{takes}"),
                            (told["same"], f"{same} in {args.env}")):
            if names:
                line = f"would be {done}" if args.dry_run else done
                print(f"{line[0].upper()}{line[1:]}: {', '.join(names)}.")
        if told["quoted"]:
            print(f"{_in_quotes(told['quoted'])}, and the quotes are part of "
                  f"{'it' if len(told['quoted']) == 1 else 'them'}: {', '.join(told['quoted'])}")
        new = None if args.env in there else args.env
        if not args.dry_run and (told["added"] or told["changed"]):
            _news(store, new)
        elif new:
            print(f"The environment {new} would be new.")
    return 0


def _dotenv(args: argparse.Namespace) -> int:
    with _records(args.job) as store:
        values = store.variables.asked(args.job, args.env)
    text, quoted = variables.written(values)
    _write(text)
    if quoted:          # on the error output, so that a file holds nothing else
        print(f"{_in_quotes(quoted)}, because {'it holds' if len(quoted) == 1 else 'they hold'} a "
              "blank or a sign that many readers take for something else: "
              f"{', '.join(quoted)}. `docker run --env-file` and `jobos server env import` take "
              "such quotes for a part of the value.", file=sys.stderr)
    return 0


def _run(args: argparse.Namespace) -> int:
    with _records(args.job) as store:
        values = store.variables.asked(args.job, args.env)
    return (_start if files.WINDOWS else _become)(args.program, values)


def _become(program: list[str], values: dict[str, str]) -> int:
    """Have this process become the program, with these variables over those of its environment.
    Signals and the exit status are the program's own then. Returns only where it does not start."""
    environment = {**os.environb, **{name.encode("ascii"): value.encode("utf-8")
                                     for name, value in values.items()}}
    environment.pop(programs.UMASK.encode("ascii"), None)       # which is between JobOS's programs
    # Python ignores these two, and a program takes over what is ignored.
    for ignored in (signal.SIGPIPE, signal.SIGXFSZ):
        signal.signal(ignored, signal.SIG_DFL)
    try:
        with programs.as_the_person():
            os.execvpe(program[0], program, environment)
    except OSError as error:
        # The system also says so of a script whose interpreter is gone, or of a directory on the
        # PATH that nobody may look into.
        places = [""] if os.path.dirname(program[0]) else os.get_exec_path(environment)
        there = any(os.path.exists(os.path.join(place, program[0])) for place in places)
        return _not_started(program[0], error if there else None)


def _start(program: list[str], values: dict[str, str]) -> int:
    """Start the program on Windows, with these variables over those of this process, and return its
    status when it has ended. A variable there has one name, however its letters are written."""
    replaced = {name.upper() for name in values}
    environment = {name: value for name, value in os.environ.items()
                   if name.upper() not in replaced} | values
    found = _found(program[0], environment)
    if found is None:
        return _not_started(program[0], None)
    try:
        process = subprocess.Popen([found, *program[1:]], env=environment)
    except OSError as error:
        return _not_started(program[0], error)
    while True:
        # The console gives Ctrl-C to both, and the program decides what becomes of it.
        with contextlib.suppress(KeyboardInterrupt):
            status = process.wait()
            break
    # Windows has a status without a sign, and Python ends with one that has it.
    return status - 2 ** 32 if status >= 2 ** 31 else status


def _found(name: str, environment: dict[str, str]) -> str | None:
    """The file that Windows would start under this name in this environment: one on its `PATH`, by
    the endings of its `PATHEXT` where the name has none of these. `shutil.which` takes the endings
    of its own process.

    It is a whole path, also for a name like `./tool`: the shell that runs a `.cmd` file takes a
    slash for the beginning of an option.
    """
    own = {key.upper(): value for key, value in environment.items()}
    endings = list(filter(None, own.get("PATHEXT", os.pathsep.join(
        (".COM", ".EXE", ".BAT", ".CMD"))).split(os.pathsep)))
    names = [name]
    if not name.lower().endswith(tuple(ending.lower() for ending in endings)):
        # A name with another ending is a file that Windows says something of when it is started.
        names = [name + ending for ending in endings] + names * bool(os.path.splitext(name)[1])
    places = [""] if os.path.dirname(name) else filter(None, own.get("PATH", "").split(os.pathsep))
    return next((os.path.abspath(at) for place in places for one in names
                 if os.path.isfile(at := os.path.join(place, one))), None)


def _not_started(name: str, error: OSError | None) -> int:
    """Say that a program did not start, and why where the system said it, by the name that was
    typed and by no path: a path can hold a value. Returns the status that a shell has for it."""
    if error is None:
        print(f"jobos: no program is called {name}", file=sys.stderr)
        return 127
    print(f"jobos: {name} could not be started: {error.strerror}", file=sys.stderr)
    return 126


def _in_quotes(names: list[str]) -> str:
    return f"{len(names)} value{' stands' if len(names) == 1 else 's stand'} in quotes"


def _news(store: Store, new: str | None = None) -> None:
    """What else there is to tell of a change, behind the line of the command: that the environment
    `new` is one, that the directory of the records was open to others, and that a value which went
    can still be read."""
    if new:
        print(f"The environment {new} is new.")
    if store.variables.narrowed():
        print(NARROWED)
    if store.unsettled():
        print(UNSETTLED)


def _terminal():
    from jobos.setup import Terminal
    return Terminal()


def _agreed(terminal, question: str) -> bool:
    try:
        answer = terminal.line(question)
    except (KeyboardInterrupt, EOFError):
        print()
        return False
    return answer.lower() in ("y", "yes")


def _typed(name: str) -> str:
    """The value that a person types at the question for it, which the terminal does not show."""
    try:
        with warnings.catch_warnings():
            # `getpass` warns before it reads from a terminal that goes on showing what is typed.
            warnings.simplefilter("error", getpass.GetPassWarning)
            value = getpass.getpass(f"Value of {name} (it is not shown while you type): ")
    except getpass.GetPassWarning:
        raise ValueError("this terminal would show the value while you type it: put it into a file "
                         "and name that with --file") from None
    except UnicodeDecodeError:
        raise ValueError("what was typed did not arrive as text: put the value into a file and "
                         "name that with --file") from None
    if len(value.encode("utf-8", "surrogatepass")) > TYPED_BYTES and not files.WINDOWS:
        raise ValueError(f"a value of more than {TYPED_BYTES} bytes cannot be typed or pasted "
                         "here, because a terminal can cut a long line without a word: put it into "
                         "a file and name that with --file")
    # Windows hands over a character beyond the first 65,536 in two halves, which are joined here.
    return value.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "surrogatepass")


def _read(file: str, most: int, holds: str) -> str:
    """The text of `file`, or of the standard input for `-`: UTF-8, with or without a byte order
    mark. One with more than `most` bytes is not read to its end, and `holds` says what it may
    hold.

    Raises `ValueError` with a sentence that names the file and shows nothing of what it holds.
    """
    source = _named(file)
    try:
        if file != "-":
            with open(file, "rb") as opened:
                data = opened.read(most + 1)
        elif sys.stdin is None:
            raise OSError("there is none")
        else:
            if sys.stdin.isatty():
                ends = "Ctrl-Z and Enter" if files.WINDOWS else "Ctrl-D"
                print("What you type or paste here can be seen, and is in the recording if this "
                      f"computer is recorded. End it with {ends} on a line of its own.",
                      file=sys.stderr)
            data = sys.stdin.buffer.read(most + 1)
    except OSError as error:
        raise ValueError(f"{source} cannot be read: {error.strerror or error}") from None
    if len(data) > most:
        raise ValueError(f"{source} is too large: {holds}")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"{source} is not UTF-8 text") from None


def _named(file: str) -> str:
    return "the standard input" if file == "-" else file


def _write(text: str) -> None:
    """Print `text` in UTF-8 with the ends of its lines as they are, whatever the output is. A
    program that reads it gets the same bytes on every system, also where Python opened the output
    in an encoding that lacks a character, or would write two signs for a line feed."""
    sys.stdout.flush()
    sys.stdout.buffer.write(text.encode("utf-8"))
    sys.stdout.buffer.flush()
