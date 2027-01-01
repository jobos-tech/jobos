"""`jobos server brief` and `jobos server note`: what is written down about a job, read from
the server's records and written into them.

Like the other managing commands they work on the records directly and do not need the
server to be running. A person sets the brief of a job and adds facts and documents here.
The records of meetings and of days are written by the job's agent, through the owner's
addresses; these commands list, find, print and remove them like every other note.

A text is read from a file or from the standard input as UTF-8. A byte order mark at its
start is left out, and the ends of its lines are read as a line feed, whatever system wrote
the file. `jobos.server.notes` has the rules for what a note may be, and a text that breaks
one is refused with the sentence of that rule.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
import time
from pathlib import Path

from jobos import paths
from jobos.server import clock, drafts_cli, notes, run, which_job
from jobos.server.store import Store

ADDED = ("fact", "document")
"""The kinds of note that a person adds with `jobos server note add`."""


class _Parser(argparse.ArgumentParser):
    """A parser that takes the file of `note add` where a person names it: after the
    options.

    The argparse of Python 3.11 settles a word that may be left out as soon as it has read
    the words before the first option. The file then counts as left out, and a file named
    after `--kind` is left over as a word that nothing takes. Here the one word that is
    left over becomes the file. A later argparse leaves no such word over.
    """

    late = "file"       # the argument that is given so

    def parse_known_args(self, args=None, namespace=None):
        namespace, left = super().parse_known_args(args, namespace)
        if (len(left) == 1 and getattr(namespace, self.late, "") is None
                and (left[0] == "-" or not left[0].startswith("-"))):
            setattr(namespace, self.late, left.pop())
        return namespace, left


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the commands to `jobos server`. `guarded` turns what the records refuse into one
    line on the terminal, as it does for the other commands."""
    about = actions.add_parser("brief", help="print what a job is about, or set it from a file")
    about.add_argument("job")
    about.add_argument("file", nargs="?", metavar="FILE",
                       help="set the brief to the text of this file; - is the standard input")
    about.set_defaults(run=guarded(_refused(_brief)))

    note = actions.add_parser("note", help="add, list, find, print and remove a job's notes")
    note_actions = note.add_subparsers(dest="note_action", metavar="ACTION", required=True,
                                       parser_class=_Parser)

    add = note_actions.add_parser(
        "add", help="add a fact or a document",
        description="Add a fact or a document to the notes of a job, and print the "
                    "identifier of the new note. The other four kinds of note are not "
                    "added here: the brief is set with `jobos server brief`, the records of "
                    "meetings and of days are written by the job's agent, and what is prepared "
                    "for a meeting the bot has it write.")
    add.add_argument("job")
    add.add_argument("--kind", required=True, choices=ADDED,
                     help="fact: something that holds for the job; document: a text to keep")
    add.add_argument("--title", help="the note's title (default: for a document the name of "
                                     "its file, for a fact the first line of its text)")
    add.add_argument("file", nargs="?", metavar="FILE",
                     help="the file that holds the text (default, and for -: the standard "
                          "input)")
    add.set_defaults(run=guarded(_refused(_add)))

    listing = note_actions.add_parser("list", help="list the notes, the newest change first")
    which_job.may_be_left_out(listing)
    listing.add_argument("--kind", choices=notes.KINDS)
    listing.add_argument("--days", type=int, metavar="N",
                         help="only the notes that were changed in the last N days")
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(run=guarded(_refused(_list)))

    search = note_actions.add_parser("search", help="list the notes that hold every word")
    search.add_argument("job")
    search.add_argument("words", nargs="+", metavar="WORD",
                        help="found in a title or a text, whatever its case")
    search.add_argument("--kind", choices=notes.KINDS)
    search.add_argument("--json", action="store_true")
    search.set_defaults(run=guarded(_refused(_search)))

    show = note_actions.add_parser("show", help="print a note")
    show.add_argument("job")
    show.add_argument("note", metavar="ID",
                      help="its identifier, as `jobos server note list` shows it")
    show.add_argument("--json", action="store_true")
    show.set_defaults(run=guarded(_refused(_show)))

    remove = note_actions.add_parser("remove", help="remove a note, the words of the replies that "
                                                    "rest on it and what was prepared for a "
                                                    "meeting from it")
    remove.add_argument("job")
    remove.add_argument("note", metavar="ID",
                        help="its identifier, as `jobos server note list` shows it")
    remove.set_defaults(run=guarded(_refused(_remove)))


def _refused(function):
    """Have what the notes refuse printed as one line: it is raised anew as an error that
    `guarded` prints so."""
    def command(args: argparse.Namespace) -> int:
        try:
            return function(args)
        except notes.NotesError as error:
            raise ValueError(str(error)) from None
    return command


@contextlib.contextmanager
def _notes(job: str):
    """The notes in the server's records, for one command about a job that exists, and the clock
    of the job."""
    store = Store(run.store_path(paths.prepare(paths.dirs())))
    try:
        store.job(job)
        yield store.notes, clock.of(store, job)
    finally:
        store.close()


def _text(file: str | None) -> str:
    """The text of `file`, or of the standard input for `-` and for no file.

    Raises `ValueError` with a sentence for what cannot be read, is not UTF-8 or holds
    nothing but white space.
    """
    piped = file in (None, "-")
    source = "the standard input" if piped else file
    try:
        if piped and sys.stdin is None:
            raise OSError("there is none")
        data = sys.stdin.buffer.read() if piped else Path(file).read_bytes()
    except OSError as error:
        raise ValueError(f"{source} cannot be read: {error.strerror or error}") from None
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"{source} is not UTF-8 text") from None
    if not text.strip():
        raise ValueError(f"{source} holds no text")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _brief(args: argparse.Namespace) -> int:
    with _notes(args.job) as (kept, _):
        if args.file is None:
            brief = kept.brief(args.job)
        else:
            brief, _ = kept.write(args.job, {"kind": "brief", "title": notes.BRIEF_TITLE,
                                             "text": _text(args.file)})
    if brief is None:
        print(f"The job {args.job} has no brief yet. Set one with: jobos server brief "
              f"{args.job} FILE")
    elif args.file is None:
        print(brief["text"])
    else:
        print(f"The brief of {args.job} is set: {_length(brief['characters'])}.")
        if brief["characters"] > notes.BRIEF_SHOWN:
            print(f"A chat of the job's agent starts with its first {notes.BRIEF_SHOWN} "
                  "characters, and the agent reads the rest when it asks.")
    return 0


def _add(args: argparse.Namespace) -> int:
    piped = args.file in (None, "-")
    if args.kind == "document" and args.title is None and piped:
        raise ValueError("a document from the standard input needs a title: --title TITLE")
    with _notes(args.job) as (kept, _):
        text = _text(args.file)
        title = args.title
        if title is None and args.kind == "document":
            title = Path(args.file).name
        elif title is None:
            # The first line that holds anything, cut to what a title may hold.
            title = text.strip().splitlines()[0][:notes.TITLE_LIMIT]
        note, _ = kept.write(args.job, {"kind": args.kind, "title": title, "text": text})
    print(note["id"])
    return 0


def _list(args: argparse.Namespace) -> int:
    if args.days is not None and args.days < 1:
        raise ValueError("--days is a whole number of days, 1 or more")
    since = None if args.days is None else time.time() - args.days * 24 * 3600
    with _notes(args.job) as (kept, by):
        found, _ = kept.listed(args.job, kind=args.kind, since=since)
    of_kind = f" of the kind {args.kind}" if args.kind else ""
    if args.days is not None:
        last = "day" if args.days == 1 else f"{args.days} days"
        none = f"No note of {args.job}{of_kind} was changed in the last {last}."
    elif args.kind:
        none = f"No note of {args.job} is{of_kind}."
    else:
        none = f"No notes are kept for {args.job} yet."
    return _lines(found, args.json, by, none)


def _search(args: argparse.Namespace) -> int:
    words = " ".join(args.words).split()
    with _notes(args.job) as (kept, by):
        found, _ = kept.listed(args.job, words=words, kind=args.kind)
    return _lines(found, args.json, by, f"No note of {args.job} holds every one of the words: "
                                        f"{' '.join(words)}")


def _lines(found: list[dict], as_json: bool, by: clock.Clock, none: str) -> int:
    """Print notes as a list gives them, one line each: identifier, kind, when it was
    changed on the clock `by`, its length and its title, and for the note of a meeting or of
    a day which one. `none` is what to say where there are none."""
    if as_json:
        print(json.dumps(found, indent=2))
        return 0
    if not found:
        print(none)
        return 0
    for note in found:
        count, _, unit = _length(note["characters"]).partition(" ")
        of = "".join(f"  ({key} {note[key]})" for key in ("meeting", "day") if note[key])
        print(f"{note['id']}  {note['kind']:8}  {by.written(note['changed'], '%Y-%m-%d %H:%M')}  "
              f"{count:>6} {unit:10}  {note['title']}{of}")
    if said := by.said():
        print(said)
    return 0


def _show(args: argparse.Namespace) -> int:
    with _notes(args.job) as (kept, by):
        note = kept.note(args.job, args.note)
    if args.json:
        print(json.dumps(note, indent=2))
        return 0
    what = _what(note)
    print(note["title"])
    print(f"{what[0].upper()}{what[1:]} of {args.job}, changed "
          f"{by.written(note['changed'], '%Y-%m-%d %H:%M')}, {_length(note['characters'])}, "
          f"{note['id']}")
    if said := by.said():
        print(said)         # and not below the text, which it would seem to belong to
    print()
    print(note["text"])
    return 0


def _remove(args: argparse.Namespace) -> int:
    with _notes(args.job) as (kept, _):
        note = kept.remove(args.job, args.note)
    print(f"Removed {_what(note)} of {args.job}: {note['title']} ({note['id']})")
    if note["kind"] == "meeting":
        print("It stays away until you ask your agent for it or much more is said in that meeting.")
    print("".join(f"{line}\n" for line in drafts_cli.losing(note, "this")), end="")
    return 0


def _what(note: dict) -> str:
    """What kind of note this is, in words."""
    if note["kind"] in ("meeting", "day"):
        return f"the record of the {note['kind']} {note[note['kind']]}"
    return "the brief" if note["kind"] == "brief" else f"a {note['kind']}"


def _length(characters: int) -> str:
    return f"{characters} character{'' if characters == 1 else 's'}"
