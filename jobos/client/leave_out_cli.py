"""`jobos client leave-out ...`: the person sees and changes what is left out of the recording, by
the application or by words in the title of a window, and looks at the windows of the moment as
JobOS tells them apart.

Whether anything is left out on this system is for the capture module to say (`leave_out.asked`).
Where it leaves nothing out the list is kept all the same, and every command says so: whoever put
their password manager on a list would trust in it.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import re
import shutil
import sys
import textwrap
import time
from dataclasses import asdict
from datetime import date
from typing import Callable, Iterator

from jobos import paths
from jobos.client import describe, leave_out, private_mac
from jobos.client.recorder import front

WIDTH = 95
"""How long a row of text is at the most. In a narrower terminal it is as long as that has room."""

NOTE = 26
"""The column in which the list says how an application came on it."""

IDENTIFIERS = {"mac": "its bundle identifier, such as org.mozilla.firefox",
               "windows": "the file of its program, such as firefox.exe",
               "linux": "the class of its window, such as firefox"}
"""What each system calls an application."""

NOTED = {
    True: "JobOS also notes which window is in front, with its title, and from when to when nobody "
          "touches the keys or the mouse. `jobos client leave-out titles off` has it note the "
          "application without the title.",
    False: "JobOS also notes which application is in front, and from when to when nobody touches "
           "the keys or the mouse. It does not note the title of the window, because you switched "
           "the titles off. `jobos client leave-out titles on` has it note the titles again.",
}
"""What a person is told of the log of the windows, by whether it keeps their titles. They read the
same sentences before the first recording, after an update and beside the list."""

NOTED_OF_THE_LISTED = "Of an application on this list it notes only that something was left out."
"""What stands behind it beside the list."""

BY_TITLE = ("A window with words of this list in its title is left out for as long as they stand "
            "there, in whichever application. A site whose title does not have them is recorded, "
            "and a page is recorded until its title is there. The sound goes on, and JobOS notes "
            "only that something was left out.")
"""What stands beside the list where words are on it."""

TERMINAL = "windowsterminal.exe"
"""What Windows calls the Terminal, in small letters."""

ALWAYS_THERE = {"com.apple.dock", "com.apple.windowmanager", "window server"}
"""Parts of macOS that have a window at every moment, in small letters: the Dock, the picture of the
desktop and the menu bar. Nobody means them with a name that JobOS does not find."""


def add_parser(actions: argparse._SubParsersAction) -> None:
    """Register `jobos client leave-out` among the actions of the client."""
    listing = actions.add_parser(
        "leave-out", help="see and change what is left out of the recording, such as your "
                          "password manager")
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(run=_answers(_list))
    verbs = listing.add_subparsers(dest="verb", metavar="VERB")

    add = verbs.add_parser("add", help="put an application on the list, or a website or a document "
                                       "by words in its title")
    which = add.add_mutually_exclusive_group(required=True)
    which.add_argument("name", nargs="*", default=[], metavar="NAME",
                       help="what you call the application, such as Signal")
    which.add_argument("--title", nargs="+", metavar="WORDS",
                       help="leave out every window that has these words in its title, such as the "
                            "name of your bank: a site whose title does not have these words is "
                            "recorded, and a page is recorded until its title is there")
    add.add_argument("--id", dest="identifier", metavar="IDENTIFIER",
                     help="what the system calls it, where JobOS does not find it by its name: "
                          "here " + IDENTIFIERS[leave_out.SYSTEM])
    add.set_defaults(run=_answers(_add))

    remove = verbs.add_parser("remove", help="take an application or words of a title off the list")
    which = remove.add_mutually_exclusive_group(required=True)
    which.add_argument("name", nargs="*", default=[], metavar="NAME")
    which.add_argument("--title", nargs="+", metavar="WORDS", help="the words of a title")
    remove.set_defaults(run=_answers(_remove))

    titles = verbs.add_parser("titles", help="note the titles of the windows that are in front, or "
                                             "only the applications")
    titles.add_argument("keep", choices=("on", "off"))
    titles.set_defaults(run=_answers(_titles))

    private = verbs.add_parser("private", help="leave the private windows of browsers out, or "
                                               "have them recorded; on a Mac `on` also asks you "
                                               "about the browsers that need a permission of macOS")
    private.add_argument("out", choices=("on", "off"))
    private.set_defaults(run=_answers(_private))

    if leave_out.SYSTEM == "linux":
        extension = verbs.add_parser("extension", help="install the extension of GNOME that tells "
                                                       "JobOS the open windows, or take it away")
        extension.add_argument("wanted", choices=("on", "off"))
        extension.set_defaults(run=_answers(_extension))

    windows = verbs.add_parser("windows", help="show the windows that are open now, without their "
                                               "titles, and which of them are left out")
    windows.set_defaults(run=_answers(_windows))


def _answers(command: Callable[[argparse.Namespace, paths.Dirs], int]):
    """The command, with one sentence for a list or settings that cannot be read, and for a system
    that does not answer. What the system says of a file is said by the program itself."""
    def run(args: argparse.Namespace) -> int:
        try:
            return command(args, paths.dirs())
        except ValueError as error:
            return _refused(str(error))
        except OSError as error:
            if error.filename is not None:
                raise
            return _refused(f"{error}.")

    return run


def _refused(*sentences: str) -> int:
    print(_rows(f"jobos: {sentences[0]}"), *map(_rows, sentences[1:]), sep="\n", file=sys.stderr)
    return 1


# -- the list --------------------------------------------------------------------------------------

def _list(args: argparse.Namespace, dirs: paths.Dirs) -> int:
    found, (how, said) = leave_out.current(dirs), leave_out.asked(dirs)
    now = leave_out.seen_now(leave_out.kept_in(dirs), time.time())
    told = leave_out.told(dirs, time.time()) if how == "cut" else None
    if args.json:
        print(json.dumps({
            "how": how, "sentences": said, "seen_now": now.get("left_out") or [],
            "error": now.get("error") or "", "titles": found.titles, "private": found.private,
            "browsers": leave_out.browsers(how, told),
            **{part: [asdict(one) for one in getattr(found, part)]
               for part in ("added", "words", "brought", "taken_off")}}, indent=2))
        return 0
    if how:
        print("Left out of what this computer records:")
        _print_the_list(found, how, told)
        _print(*_at_this_moment(now))
        print()
        _print(*said, *([BY_TITLE] if found.words else []),
               f"{NOTED[found.titles]} {NOTED_OF_THE_LISTED}")
    else:
        _print(*said)
        print("\nOn the list for when it does:")
        _print_the_list(found, how)
    print()
    _print("`jobos client leave-out add NAME` puts an application on the list, `remove NAME` takes "
           "one off.",
           "`add --title WORDS` leaves out a website or a document by words in its title, `remove "
           "--title WORDS` takes them off.")
    return 0


def _print_the_list(found: leave_out.List, how: str, told: dict[str, str] | None = None) -> None:
    for one in dict.fromkeys((one.name, one.since) for one in found.added):
        _print_entry(one[0], f"you put it on the list{_on(one[1])}")
    for one in found.words:
        _print_entry(f'"{one.text}"',
                     f"words in a title, which you put on the list{_on(one.since)}")
    if found.brought:
        _print_entry(", ".join(_names(found.brought)), "password managers, which JobOS brings")
    if found.private and leave_out.browsers(how):
        _print_entry("private windows", leave_out.whose(how, told))
    _print(*private_mac.how_it_is(told))
    if found.taken_off:
        names = _names(found.taken_off)
        _print(f"{front.named(names)} {'is' if len(names) == 1 else 'are'} recorded, because you "
               f"took {'it' if len(names) == 1 else 'them'} off the list.")
    if not found.private:
        _print("Private windows are recorded, because you said so. `jobos client leave-out private "
               "on` undoes this.")


def _print_entry(name: str, note: str) -> None:
    """An entry of the list, with the note beside it, or below it where the name is too long."""
    if len(name) < NOTE - 3:
        print(f"  {name:{NOTE - 2}}{note}")
    else:
        print(_rows(name, "  "), " " * NOTE + note, sep="\n")


def _names(of: tuple[leave_out.Listed, ...]) -> list[str]:
    return list(dict.fromkeys(one.name for one in of))


def _on(since: str) -> str:
    """The day on which an entry was made, for the end of a sentence."""
    try:
        day = date.fromisoformat(since)
    except ValueError:
        return ""
    year = "" if day.year == date.today().year else f" {day.year}"
    return f" on {day.day} {day:%B}{year}"


def _at_this_moment(now: dict) -> list[str]:
    """What the last look at the windows has to do with the list."""
    if now.get("error"):
        return [front.cannot_tell(now["error"])]
    names = now.get("left_out")
    if not names:
        return []
    one = len(names) == 1
    if now.get("how") == "cut":
        return [f"{front.named(names)} {'is' if one else 'are'} left out of the picture now, and "
                "the rest is recorded."]
    what, _ = describe.not_recorded(names, now.get("how"))
    return [f"{front.named(names)} can be seen now, so {what} recorded until "
            f"{'its window has' if one else 'their windows have'} gone."]


# -- adding and removing ---------------------------------------------------------------------------

def _add(args: argparse.Namespace, dirs: paths.Dirs) -> int:
    if args.title:
        return _add_words(args, dirs)
    name, (how, said), windows = " ".join(args.name), leave_out.asked(dirs), []
    if args.identifier:
        one = leave_out.Listed(args.identifier, name)
    else:
        there, why = None, ""
        try:
            there = leave_out.look(dirs)
        except OSError as error:
            why = f" JobOS cannot look at the windows: {error}."
        windows = there[0] if there else []
        found = leave_out.find(name, windows)
        if not found or not found[0].app:
            return _refused(*_not_found(name, found, windows, looked=there is not None, why=why))
        if len(found) > 1:
            return _refused(
                f"{len(found)} applications have the name {name}: "
                f"{front.named([other.app for other in found])}. Say which one you mean: `jobos "
                f"client leave-out add {name} --id IDENTIFIER`.")
        [one] = found
        if one.app.lower() in leave_out.CONSOLES and not any(
                other.app.lower() == one.app.lower() for other in windows):
            return _refused(*_not_open(one, windows))
    who = f"{one.name} ({one.app})"
    if shown_by := leave_out.terminals(one.app):
        those = front.named([f"{other.name} ({other.app})" for other in shown_by])
        return _refused(
            f"{who} is not put on the list, because it would have no effect there. It has no "
            f"window of its own: {those} shows it.",
            *(f"`jobos client leave-out add {other.name}` leaves out {other.name}, with everything "
              "that runs in it." for other in shown_by))
    was = leave_out.in_force(leave_out.current(dirs))["apps"]
    there_already = one.app.lower() in was
    leave_out.add(dirs, one.app, one.name)
    if not how:
        _print(f"{who} is on the list{' already' if there_already else ''}.", *said)
    elif there_already:
        _print(f"{who} is left out already.")
    else:
        _print(f"{who} is left out from now on.",
               *(["The Control Panel is the same program and is left out with it."]
                 if one.app.lower() == "explorer.exe" else []),
               *(["This counts for a window of its own. What it shows in the Terminal is recorded: "
                  f"`jobos client leave-out add {_terminal(windows)}` leaves out the Terminal, "
                  "with everything that runs in it."]
                 if one.app.lower() in leave_out.CONSOLES and TERMINAL not in was else []),
               "What was recorded of it before stays. `jobos client delete` deletes a stretch of "
               "time.")
    return 0


def _not_open(one: leave_out.Listed, windows: list[front.Window]) -> list[str]:
    """Why a console program of which no window is known now is not put on the list
    (`leave_out.CONSOLES`), and what helps. Nothing tells in which window it opens."""
    return [f"{one.name} ({one.app}) is not put on the list, because Windows 11 opens it in the "
            "Terminal, and there it would have no effect.",
            f"`jobos client leave-out add {_terminal(windows)}` leaves out the Terminal, with "
            "everything that runs in it.",
            "If it has a window of its own on this computer, `jobos client leave-out add "
            f"{one.name} --id {one.app}` puts it on the list."]


def _terminal(windows: list[front.Window]) -> str:
    """What `add` knows the Terminal of Windows by: the name of its window, where it has one now."""
    return next((one.name for one in windows if one.app.lower() == TERMINAL), "Terminal")


def _add_words(args: argparse.Namespace, dirs: paths.Dirs) -> int:
    if args.identifier:
        return _refused("`--id` is for the name of an application. Words of a title count in every "
                        "one.")
    (how, said), was = leave_out.asked(dirs), leave_out.current(dirs)
    text = leave_out.add_words(dirs, " ".join(args.title))
    there_already = leave_out.current(dirs) == was
    if not how:
        _print(f'"{text}" is on the list{" already" if there_already else ""}.',
               f"{' '.join(said)} So these words have no effect here.")
    elif there_already:
        _print(f'Every window with "{text}" in its title is left out already.')
    else:
        _print(f'Every window with "{text}" in its title is left out from now on, in whichever '
               "application. A page is recorded until its title is there, and a site whose title "
               "does not have these words is recorded. `jobos client leave-out windows` shows "
               "whether an open window is caught.",
               "What was recorded before stays. `jobos client delete` deletes a stretch of time.")
    return 0


def _not_found(name: str, found: list[leave_out.Listed], windows: list[front.Window],
               looked: bool, why: str) -> list[str]:
    """Why no application of this name is put on the list, and what helps. `found` is empty, or has
    the one that is installed and of whose windows nothing is known. A name with a dot and no blank
    can be the address of a website, or what the system calls an application."""
    in_menu = [f"{one.name} is installed, but the menu does not say what its windows are called"
               for one in found]
    site = ["A website is left out by words in its title, such as the name of your bank: `jobos "
            "client leave-out add --title \"Example Bank\"`."
            ] if not found and "." in name and len(name.split()) == 1 else []
    if looked:
        names = sorted({one.name for one in windows
                        if one.name and one.app.lower() not in ALWAYS_THERE}, key=str.lower)
        have = f" These have a window now: {', '.join(names)}." if names else ""
        open_it = "If it is an application, open it" if site else "Open it"
        return [f"{in_menu[0]}, and no window has that name now." if in_menu else
                f"no application with the name {name} has a window now or is installed where JobOS "
                "looks.", *site, f"{open_it} and run this again.{have}"]
    what, _, _ = IDENTIFIERS[leave_out.SYSTEM].partition(",")
    return [f"{in_menu[0]}.{why}" if in_menu else
            f"no application with the name {name} is installed where JobOS looks.{why}", *site,
            f"If {'it is an application and ' if site else ''}you know what the system calls it, "
            f"here {what}: `jobos client leave-out add {found[0].name if found else name} --id "
            "IDENTIFIER`."]


def _remove(args: argparse.Namespace, dirs: paths.Dirs) -> int:
    how, said = leave_out.asked(dirs)
    if args.title:
        text = leave_out.remove_words(dirs, " ".join(args.title))
        _print(*([f'Windows with "{text}" in their title are recorded again from now on.'] if how
                 else [f'"{text}" is off the list.', *said]))
        return 0
    own = {one.name for one in leave_out.current(dirs).brought}
    gone = leave_out.remove(dirs, " ".join(args.name), _open_now(dirs))
    for name in dict.fromkeys(one.name for one in gone):
        if not how:
            _print(f"{name} is off the list.", *said)
        elif name in own:
            _print(f"{name} is recorded again from now on. It is a password manager: what its "
                   "window shows will be in the pictures and in the words. `jobos client leave-out "
                   f"add {name}` undoes this.")
        else:
            _print(f"{name} is recorded again from now on.")
    return 0


def _open_now(dirs: paths.Dirs) -> Iterator[front.Window]:
    """The windows that are open, and none where JobOS cannot look at them. It looks at them when
    somebody asks for the first one, so not for a name that is on the list."""
    try:
        there = leave_out.look(dirs)
    except OSError:
        return
    yield from there[0] if there else ()


def _titles(args: argparse.Namespace, dirs: paths.Dirs) -> int:
    how = leave_out.how(dirs)
    leave_out.keep_titles(dirs, args.keep == "on")
    if args.keep == "on":
        said = ("From the next window on JobOS notes the titles of the windows that are in front "
                "again. `jobos client leave-out titles off` undoes this.")
    else:
        said = ("From the next window on JobOS notes only which application is in front, and not "
                "the title of its window. What it has noted so far stays. `jobos client leave-out "
                "titles on` undoes this.")
    _print(said, *([] if how else ["So far JobOS notes no windows on this system. It goes by this "
                                   "when it does."]))
    return 0


def _private(args: argparse.Namespace, dirs: paths.Dirs) -> int:
    how, said = leave_out.asked(dirs)
    out = args.out == "on"
    leave_out.leave_private_out(dirs, out)
    told = leave_out.told(dirs, time.time()) if how == "cut" else None
    names = leave_out.browsers(how, told)
    if not how or not names:
        # The last sentence says why none is left out.
        _print(f"Private windows are {'on' if out else 'off'} the list.", said[-1])
    elif out:
        lacks = leave_out.recorded(told)
        below = f" For {front.named(lacks)} see below." if lacks else ""
        _print(f"Private windows of {front.named(names)} are left out from now on.{below} Those of "
               "every other browser are recorded, because JobOS cannot tell them from ordinary "
               "ones here. `jobos client leave-out private off` undoes this.")
        _print(*private_mac.at_the_command(dirs, told))
    else:
        _print("Private windows are recorded from now on, like every other window. `jobos client "
               "leave-out private on` undoes this.")
    return 0


def _extension(args: argparse.Namespace, dirs: paths.Dirs) -> int:
    from jobos.client import told        # which uses this module itself
    from jobos.client.recorder import counted, gnome_extension

    was = gnome_extension.state()
    if not was:
        return _refused("JobOS has an extension for GNOME from version "
                        f"{gnome_extension.OLDEST} on, on Wayland. This desktop is another one.")
    if args.wanted == "off":
        if was == "missing":
            _print("The extension is not installed.")
            return 0
        gnome_extension.remove()
        counted.forget(leave_out.kept_in(dirs) / "front")
        _print("The extension is gone, and so is its entry in GNOME's settings.",
               gnome_extension.SENTENCES["missing"])
        return 0
    is_now = was if was == "runs" else gnome_extension.install()
    if is_now not in ("runs", "waits"):
        _print(gnome_extension.SENTENCES[is_now])
        return 1
    if is_now == "waits":
        counted.forget(leave_out.kept_in(dirs) / "front")
    # The log of the windows begins with the extension, and nothing else says so at that time.
    log = told.of_the_log(dirs)
    _print(gnome_extension.SENTENCES["waits"] if is_now == "waits" else
           "GNOME tells JobOS the open windows. `jobos client leave-out` says what is left out.",
           *(f"With it {thing.text}" for thing in log))
    told.remember(dirs, log)
    return 0


# -- the windows -----------------------------------------------------------------------------------

def _windows(args: argparse.Namespace, dirs: paths.Dirs) -> int:
    how, said = leave_out.asked(dirs)
    told = leave_out.told(dirs, time.time()) if how == "cut" else None
    asks = set((told or {}).values()) - {leave_out.UNASKED}
    there = leave_out.look(dirs, marks=True) if asks else leave_out.look(dirs)
    if there is None:
        return _refused("JobOS cannot look at the windows here.", *([] if how else said))
    windows, screens = there
    found = leave_out.current(dirs)
    listed = leave_out.in_force(found)
    if not leave_out.browsers(how):
        listed["private"] = {}      # nobody goes by it there
    else:
        listed = leave_out.with_asked(listed)
    seen, left_out = front.seen(windows, screens), front.left_out(windows, screens, listed)
    named = [one for one in windows if one.app]         # without the desktop and the task bar
    print("The windows from front to back:" if named else "No window is open.")
    for one in named:
        # By the object and not by its fields: two windows can be alike.
        state = "can be seen" if any(one is other for other in seen) else "cannot be seen"
        if any(one is other for other in left_out):
            state += " and is left out" if how else " and is on the list"
        kind = ""
        if front.is_private(one, listed):
            kind = ", perhaps private" if one.mark == "perhaps private" else ", private"
        caught_by = front.caught_by(one, listed)
        kind += "".join(f', "{words.text}"' for words in found.words
                        if front.comparable(words.text) in caught_by)
        print(f"  {one.name} ({one.app}{kind}): {state}")
    return 0


# -- what the status says --------------------------------------------------------------------------

def in_the_status(dirs: paths.Dirs, status: object, now: float) -> list[str]:
    """What `jobos client status` says of what is left out while the recorder records, by the
    recorder's `status` and by the last look at the windows. The names of the applications are in
    the second alone, because the server is sent the first."""
    capture = status.get("capture") if isinstance(status, dict) else None
    if not isinstance(capture, dict) or capture.get("gate") != "recording":
        return []
    part = capture.get("front")
    if isinstance(part, dict) and part.get("error"):
        return [str(part["error"])]
    try:
        seen = leave_out.seen_now(leave_out.kept_in(dirs), now)
        if seen:
            names = seen.get("left_out")
            return [*([describe.can_be_seen(names, seen.get("how"))] if names else []),
                    *private_mac.in_the_status(_told_now(dirs, seen, now))]
        how, said = leave_out.asked(dirs)
    except ValueError:          # `jobos client check` says what is wrong with the settings
        return []
    return [] if how else said


def _told_now(dirs: paths.Dirs, seen: dict, now: float) -> dict[str, str] | None:
    """What `leave_out.told` answers, by the word of the recorder that looks now alone: a status
    starts no application. None also where the list cannot be read, which is said elsewhere."""
    if isinstance(seen.get("browsers"), dict):
        with contextlib.suppress(ValueError):
            return leave_out.told(dirs, now)
    return None


# -- rows ------------------------------------------------------------------------------------------

def _print(*sentences: str) -> None:
    for sentence in sentences:
        print(_rows(sentence))


def _rows(text: str, indent: str = "") -> str:
    """`text` in rows that end between two words. A command between backticks stays in one row, so
    that it can be copied."""
    room = WIDTH
    if sys.stdout.isatty():
        room = max(20, min(WIDTH, shutil.get_terminal_size().columns - 1))
    whole = re.sub("`[^`]*`", lambda found: found[0].replace(" ", "\0"), text)
    return textwrap.fill(whole, room, initial_indent=indent, subsequent_indent=indent,
                         break_long_words=False, break_on_hyphens=False).replace("\0", " ")
