"""What is left out of the recording: JobOS's own list, the person's, and the one of both by which
whoever has the pictures goes.

JobOS's own, `recorder/password_managers.json`, comes with each release and is never copied into the
person's files, so that a newer one counts at once. The person's, `leave-out.json` in the
configuration directory, has what they have put on the list and which of JobOS's own they have taken
off. `front/list.json` in the state directory is made of the two. It has what this system calls the
applications, and nothing else. The commands write it with the person's list, and the recorder sees
to it in each of its passes (`put_in_force`), so that a newer JobOS and a change by hand count too.

A website or a document is left out by words in the title of its window (`words`). No system tells a
program the address of a page without a further permission, and every one that tells the windows
tells their titles too.

The private windows of browsers are left out as well, until the person says otherwise. By what they
are known stands in `recorder/private_windows.json`, and `front/list.json` has the part of it that
is about this system.

What is on the list stays on this computer. The recorder reports none of it to the server.
"""

from __future__ import annotations

import configparser
import contextlib
import functools
import importlib.resources
import json
import os
import plistlib
import re
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable, Iterator
from xml.parsers.expat import ExpatError

from jobos import files, paths
from jobos.client import pairing
from jobos.client.recorder import front

SYSTEM = {"darwin": "mac", "win32": "windows"}.get(sys.platform, "linux")
"""The key under which JobOS's own list has what this system calls an application."""

SEEN_SECONDS = 30
"""For how long the last look at the windows counts (`seen_now`). Whoever looks writes it down at
least every ten seconds."""


@dataclass(frozen=True)
class Listed:
    """An application, by one of the names that the system has for it."""

    app: str
    """What the system calls it, as `front.Window` has it."""
    name: str
    """What a person calls it."""
    since: str = ""
    """The day on which the person has put it on the list, such as 2026-03-14, if that is known."""


@dataclass(frozen=True)
class Words:
    """Words by which every window is left out in whose title they stand, one run of characters."""

    text: str
    """As the person wrote them. They are compared as `front.comparable` has them."""
    since: str = ""
    """The day on which the person has put them on the list, as in `Listed`."""


@dataclass(frozen=True)
class List:
    """What is left out on this system, and what of JobOS's own list is not. An application that the
    system knows by two names is there twice."""

    added: tuple[Listed, ...]
    """What the person has put on the list."""
    brought: tuple[Listed, ...]
    """What JobOS leaves out by itself."""
    taken_off: tuple[Listed, ...]
    """What JobOS would leave out by itself if the person had not taken it off."""
    titles: bool = True
    """Whether the log of the windows (`front_log`) keeps their titles."""
    private: bool = True
    """Whether the private windows of the browsers that JobOS knows are left out (`browsers`)."""
    ask_browsers: bool = False
    """Whether the person has said yes to JobOS's question about the browsers of `BY_EVENT`. Until
    then nothing has macOS ask whether JobOS may ask them."""
    ask_safari: bool = False
    """The same of Safari. Until then JobOS does not even look whether macOS lets it hear Safari:
    macOS 27.2 puts a program that looks on the page of that permission in System Settings."""
    words: tuple[Words, ...] = ()
    """What the person has left out by the title of its window."""


BY_EVENT = ("Chrome", "Edge", "Brave")
"""The browsers on a Mac that tell a program which of their windows are private, where macOS lets it
ask them (`by_event`), in the order in which a person is told of them."""

SAFARI = "Safari"
"""The one that says it to a screen reader alone (`asked_windows`)."""

ALLOWED, REFUSED, OPEN, UNASKED = "allowed", "refused", "open", "unasked"
"""What holds for such a browser (`told`): macOS lets JobOS ask it, or does not, or has not asked
the person yet. The last is one about which the person has not said yes to JobOS's own question."""


class Unreadable(ValueError):
    """The person's list cannot be read. It is not taken for an empty one, because what they have
    put on it would be recorded then."""

    def __init__(self, path: Path, reason: str) -> None:
        self.path, self.reason = path, reason
        super().__init__(self._says(""))

    def _says(self, then: str) -> str:
        return (f"The list of what is left out cannot be read ({self.path}: {self.reason}){then}. "
                "Correct the file or delete it; without it JobOS's own list counts.")

    def without_a_list(self) -> str:
        """What is said where no list is in force either, and so no picture is recorded."""
        return self._says(", so no picture is recorded")


# -- the lists -------------------------------------------------------------------------------------

def settings_file(dirs: paths.Dirs) -> Path:
    return dirs.config / "leave-out.json"


@functools.cache
def _own() -> tuple[dict, ...]:
    """JobOS's own list: for each application its name and, under `mac`, `windows` and `linux`, what
    these systems call it. One that has `off` is recorded until the person says otherwise.

    What a system calls an application was read at its maker, in its package or off the installed
    program. A mistake there leaves nothing out, and nobody notices it."""
    held = importlib.resources.files("jobos.client.recorder").joinpath("password_managers.json")
    return tuple(json.loads(held.read_text("utf-8")))


@functools.cache
def _browsers() -> tuple[dict, ...]:
    """The browsers whose private windows can be told: for each its name and, under `mac`, `windows`
    and `linux`, what these systems call it. `ends` has the ends of the titles of such windows, or
    of what else they say of themselves, and `first` the titles that a window can have before its
    browser has said whether it is one (`front.is_private`, `front.undecided`). A title that begins
    in such a way has it under `starts`. Under `mac_asked` is what a Mac calls one that says it to a
    screen reader alone, and under `mac_events` one that says it to an Apple Event.

    The file says where the ends are from and which program makes it anew."""
    held = importlib.resources.files("jobos.client.recorder").joinpath("private_windows.json")
    return tuple(json.loads(held.read_text("utf-8"))["browsers"])


def browsers(how: str, told: Mapping[str, str] | None = None) -> list[str]:
    """The names of the browsers whose private windows are left out on this system, where the
    capture module answers `how`. A helper application that does not know them leaves none out. On a
    Mac `told` is what `told` below answers, for the browsers that JobOS has to ask. One about which
    macOS has not asked the person yet counts, because none of its windows is recorded until then.
    """
    return [] if how == "apps" else sorted(
        [one["name"] for one in _browsers() if SYSTEM in one]
        + [name for name, state in (told or {}).items() if state in (ALLOWED, OPEN)])


def whose(how: str, told: Mapping[str, str] | None = None) -> str:
    """The same in the words of the list and of the icon's menu. Without the names, whoever uses
    another browser would take it for a promise."""
    names = browsers(how, told)
    return f"of {front.named(names)}, and of no other browser" if names else ""


def _merged(person: dict) -> List:
    taken_off = {name.lower() for name in person["remove"]}
    own = [Listed(app, one["name"]) for one in _own() if not one.get("off")
           for app in one.get(SYSTEM, ())]
    return List(
        tuple(Listed(one["app"], one["name"], _day(one)) for one in person["add"]),
        tuple(one for one in own if one.name.lower() not in taken_off),
        tuple(one for one in own if one.name.lower() in taken_off), person.get("titles", True),
        person.get("private", True), person.get("ask_browsers", False),
        person.get("ask_safari", False),
        tuple(Words(one["text"], _day(one)) for one in person.get("words", ())))


def _day(entry: dict) -> str:
    return entry["since"] if isinstance(entry.get("since"), str) else ""


def current(dirs: paths.Dirs) -> List:
    """What the two lists say at this moment. Raises `Unreadable`."""
    return _merged(_read(settings_file(dirs)))


def add(dirs: paths.Dirs, app: str, name: str) -> None:
    """Leave an application out from now on. `app` is what the system calls it, and `name` what a
    person does. One of JobOS's own that was taken off comes back. One that is on the list stays
    there as it is.

    Raises `Unreadable`, and `OSError` where the list cannot be written."""
    person = _read(settings_file(dirs))
    everyone = _merged({**person, "remove": []}).brought
    own = next((one.name.lower() for one in everyone if one.app == app.lower()), None)
    if own is not None:
        person["remove"] = [one for one in person["remove"] if one.lower() != own]
    elif app.lower() not in {one["app"].lower() for one in person["add"]}:
        person["add"].append({"app": app, "name": name, "since": date.today().isoformat()})
    _write(dirs, person)


def remove(dirs: paths.Dirs, name: str, windows: Iterable[front.Window] = ()) -> list[Listed]:
    """Record every application of this name again from now on, and return what the list had of
    them. Of JobOS's own the person's list keeps the name.

    An application has more names than the one on the list, and `add` is given any of them. So what
    stands there under this name goes first, then what the system calls so, and then what `find`
    has for it, with `windows`. The last is what the person has added themselves and what alone
    begins with this name, because its window can have been the only one to have it.

    Raises `ValueError` with a sentence where none is on the list, `Unreadable`, and `OSError` where
    the list cannot be written."""
    person = _read(settings_file(dirs))
    found = _merged(person)
    listed = (*found.brought, *found.added)
    gone = [one for one in listed if one.name.lower() == name.lower()] \
        or [one for one in listed if _is_called(one.app, name)]
    if not gone:
        apps = {one.app.lower() for one in find(name, windows) or _only(name, found.added)}
        gone = [one for one in listed if one.app.lower() in apps]
    if not gone:
        raise ValueError(f"{name} is not on the list of what is left out.")
    own = dict.fromkeys(one.name for one in gone if one in found.brought)
    kept = [entry for entry, one in zip(person["add"], found.added) if one not in gone]
    _write(dirs, {**person, "add": kept, "remove": [*person["remove"], *own]})
    return gone


def add_words(dirs: paths.Dirs, text: str) -> str:
    """Leave every window out from now on in whose title these words stand. Words that are on the
    list stay there as they are. Returns them as the list has them.

    They have a key of their own in the person's list. An older JobOS keeps that and goes by the
    rest, and would refuse the whole list for an entry in `add` that is no application.

    Raises `ValueError` with a sentence for words that would leave out more than one site or one
    document, `Unreadable`, and `OSError` where the list cannot be written."""
    person, text = _read(settings_file(dirs)), text.strip()
    if why := _too_wide(dirs, text):
        raise ValueError(why)
    kept = person.get("words", [])
    there = [one["text"] for one in kept if front.comparable(one["text"]) == front.comparable(text)]
    if not there:
        _write(dirs, {**person, "words": [
            *kept, {"text": text, "since": date.today().isoformat()}]})
    return (there or [text])[0]


def remove_words(dirs: paths.Dirs, text: str) -> str:
    """Record the windows with these words in their title again from now on. Returns the words as
    the list had them.

    Raises what `remove` does."""
    person, wanted = _read(settings_file(dirs)), front.comparable(text.strip())
    was = person.get("words", [])
    kept = [one for one in was if front.comparable(one["text"].strip()) != wanted]
    if len(kept) == len(was):
        raise ValueError(f'"{text}" is not on the list of what is left out.')
    _write(dirs, {**person, "words": kept})
    return next(one["text"] for one in was if one not in kept)


SHORTEST = 3
"""How many characters the words of a title have at the least."""

PAGE = "JobOS: a day of recording"
"""The title of JobOS's own page before it knows the job."""

VIEWS = ("Timeline", "Work", "Search", "Ask", "Tasks", "Autopilot", "Memory",
         "Environment variables", "AI usage", "Read by agents", "Computers", "Telegram", "Settings")
"""What the views of that page are called. Its title has this behind the name of the job."""

NAMES_IN_TITLES = (("Firefox", "Mozilla Firefox"), ("Google Chrome", "Google Chrome"),
                   ("Microsoft Edge", "Microsoft Edge"), ("Brave", "Brave"), ("Opera", "Opera"),
                   ("Vivaldi", "Vivaldi"), ("Chromium", "Chromium"), ("Safari", "Safari"))
"""The browsers that the guide names, each as the application is called, with the name that it can
put behind the title of every page."""


def _too_wide(dirs: paths.Dirs, text: str) -> str:
    """Why these words are not taken, as a sentence, or "" where they are."""
    words = front.comparable(text)
    if len(words) < SHORTEST:
        return (f'"{text}" is too short. Take three characters or more: fewer stand in the title '
                "of many windows.")
    for title in _own_titles(dirs):
        if words in front.comparable(title):
            return (f'"{text}" stands in the title of JobOS\'s own page, such as "{title}", so '
                    "that page would be left out too. Take words that are in no title of it.")
    for browser, name in NAMES_IN_TITLES:
        if words in front.comparable(name):
            return (f'"{text}" is in the name {name}, which can stand in the title of every window '
                    f"of that browser. To leave out all of it{_whole(dirs, browser)}")
    return ""


def _whole(dirs: paths.Dirs, browser: str) -> str:
    """How the person leaves out this browser with all of its windows, as the end of a sentence:
    the command for it where that has an effect now, and else how they come by the name that has."""
    try:
        there = look(dirs)
    except OSError:
        there = None
    found = find(browser, there[0] if there else [])
    if len(found) == 1 and found[0].app:
        return f": `jobos client leave-out add {browser}`."
    return (", open it and take the name that `jobos client leave-out windows` shows: `jobos "
            "client leave-out add NAME`.")


def _own_titles(dirs: paths.Dirs) -> list[str]:
    """Titles that JobOS's own page can have here today: behind the name of the job that this
    computer is paired with stands the day or the view. A piece of work has its own title there,
    and nobody knows that beforehand."""
    known = pairing.load(dirs)
    job = known and (known.job.get("name") or known.job.get("slug"))
    return [PAGE, *(f"JobOS: {job}, {one}" for one in (date.today().isoformat(), *VIEWS) if job)]


def keep_titles(dirs: paths.Dirs, keep: bool) -> None:
    """Have the log of the windows keep their titles, or the applications alone, from the next line
    on.

    Raises `Unreadable`, and `OSError` where the list cannot be written."""
    _write(dirs, {**_read(settings_file(dirs)), "titles": keep})


def leave_private_out(dirs: paths.Dirs, out: bool) -> None:
    """Leave the private windows of browsers out from now on, or have them recorded.

    Raises `Unreadable`, and `OSError` where the list cannot be written."""
    _write(dirs, {**_read(settings_file(dirs)), "private": out})


def ask_browsers(dirs: paths.Dirs) -> None:
    """Have the recorder ask the browsers of `BY_EVENT` from now on which of their windows are
    private, and macOS ask the person whether it may: they have said yes to that.

    Raises `Unreadable`, and `OSError` where the list cannot be written."""
    _write(dirs, {**_read(settings_file(dirs)), "ask_browsers": True})


def ask_safari(dirs: paths.Dirs) -> None:
    """The same of Safari, which the recorder hears where macOS lets it."""
    _write(dirs, {**_read(settings_file(dirs)), "ask_safari": True})


def _write(dirs: paths.Dirs, person: dict) -> None:
    files.write_json(settings_file(dirs), person, private=True)
    put_in_force(settings_file(dirs), kept_in(dirs))


def put_in_force(person: Path, state: Path) -> None:
    """Have `front/list.json` in the directory `state` say what the person's list `person` and
    JobOS's own do, for whoever judges the pictures. `apps` is what this system calls the
    applications, in small letters. `titles` has the words by which a window is left out, as they
    are compared, and `keep_titles` says whether the log of the windows keeps their titles.
    `private` has by what the private windows of each browser are known, and nothing where they are
    recorded. So has `asked` on a Mac, for Safari, whose windows say it to a screen reader alone.
    `events` has the browsers that say it to an Apple Event. Both are empty until the person has
    said yes to that.

    A file that says so already is left alone, because whoever goes by it reads another one anew.
    Raises `Unreadable`, and `OSError` where the file cannot be written. Where the person's list
    cannot be read, the file stays as it is, but for one thing: if an older JobOS has written it, it
    has no `private`, and gets it. That it has none does not say that private windows are to be
    recorded."""
    path = list_file(state)
    try:
        said = in_force(_merged(_read(person)))
    except Unreadable:
        with contextlib.suppress(OSError):      # the next pass tries it again
            held = files.read_json(path)
            if isinstance(held, dict) and "private" not in held:
                files.write_json(path, {**held, "private": private_windows()}, private=True)
        raise
    if files.read_json(path) != said:
        files.write_json(path, said, private=True)


def kept_in(dirs: paths.Dirs) -> Path:
    """The directory that has `front` with its two files: the state directory, or another one that
    the recorder's settings name as `state_dir`. The recorder and whoever judges the pictures go by
    the settings, so everybody else has to ask here. Where they name none, or their file is
    damaged, it is the state directory."""
    settings = files.read_json(dirs.config / "recorder.json")
    named = settings.get("state_dir") if isinstance(settings, dict) else None
    return Path(named) if isinstance(named, str) and named else dirs.state


def list_file(state: Path) -> Path:
    return state / "front" / "list.json"


def _as_a_whole(found: List) -> set[str]:
    """What the system calls the applications of these lists."""
    return {one.app.lower() for one in (*found.added, *found.brought)}


def in_force(found: List) -> dict:
    """What `put_in_force` writes for these lists, by which `front.left_out` goes. A browser that is
    left out as a whole is not asked which of its windows are private."""
    apps = _as_a_whole(found)
    asked = {"asked": {app: one for app, one in asked_windows().items() if app not in apps}
             if found.private and found.ask_safari else {},
             "events": sorted({*by_event()} - apps) if found.private and found.ask_browsers else []
             } if SYSTEM == "mac" else {}
    return {"apps": sorted(apps),
            "titles": sorted({front.comparable(one.text) for one in found.words}),
            "keep_titles": found.titles,
            "private": private_windows() if found.private else {}, **asked}


def private_windows() -> dict:
    """By what the private windows of each browser are known on this system, as `private` in
    `front/list.json` has it."""
    return {app: {"ends": one["ends"], "first": one.get("first", [])}
            for one in _browsers() for app in one.get(SYSTEM, ())}


def asked_windows() -> dict:
    """The same of Safari, whose windows say it to a screen reader alone, as `asked` has it. Every
    value is a list, which is all that the helper application reads there."""
    return {app: {key: one[key] for key in ("starts", "ends") if key in one}
            for one in _browsers() for app in one.get("mac_asked", ())}


def by_event() -> dict[str, str]:
    """The browsers of `BY_EVENT` by what macOS calls each, as `events` has them, with their
    names."""
    return {app: one["name"] for one in _browsers() for app in one.get("mac_events", ())}


def with_asked(listed: dict) -> dict:
    """What `in_force` answers, for windows that `look` has found: `private` has the browsers of
    `asked` and `events` too. A window of theirs is known by its `mark` alone: what it says to a
    screen reader, or the helper application's word for what its browser has answered. It has none
    where macOS does not let JobOS ask."""
    asked = {app: {**one, "first": [], "asked": True}
             for app, one in (*listed.get("asked", {}).items(),
                              *((app, PRIVATE) for app in listed.get("events", ())))}
    return {**listed, "private": {**listed["private"], **asked}}


PRIVATE = {"ends": ["private"]}
"""By which the mark of a private window of these browsers is known. That of an ordinary one is
"ordinary", and that of one that is left out because nobody knows it yet "perhaps private"."""


def seen_now(state: Path, now: float) -> dict:
    """What was seen at the last look at the windows, as whoever judges the pictures has written it
    into `front/now.json` in the directory `state`: `left_out`, the names of the applications on the
    list that can be seen, `how` they are left out and, as `error`, why nobody can tell the windows.
    Empty where nobody has looked for `SEEN_SECONDS`.

    `how` is "cut" where all but these windows is recorded and "plain" where no picture is. It is
    "part" where one or more of several screens show such a window and are not recorded, and the
    others are. On a Mac `browsers` has what macOS says of each browser that the recorder asks."""
    try:
        found = files.read_json(state / "front" / "now.json")
    except OSError:
        return {}
    at = found.get("at") if isinstance(found, dict) else None
    return found if isinstance(at, (int, float)) and abs(now - at) <= SEEN_SECONDS else {}


def _read(path: Path) -> dict:
    """The person's list, with whatever else its file holds. It is empty where there is none."""
    try:
        found = json.loads(files.read_text(path, "utf-8-sig"))
    except FileNotFoundError:
        found = {}
    except OSError as error:
        raise Unreadable(path, error.strerror or str(error)) from error
    except ValueError as error:         # text that is no JSON, or bytes that are no text
        raise Unreadable(path, str(error)) from error
    if not isinstance(found, dict):
        raise Unreadable(path, "it holds no JSON object")
    person = {"add": [], "remove": [], **found}
    if not isinstance(person["add"], list):
        raise Unreadable(path, "`add` is no list")
    for one in person["add"]:
        if not (isinstance(one, dict) and _said(one.get("app")) and _said(one.get("name"))):
            raise Unreadable(path, "an entry of `add` has no `app` or no `name`")
    if not (isinstance(person["remove"], list) and all(map(_said, person["remove"]))):
        raise Unreadable(path, "`remove` is no list of names")
    if not isinstance(person.get("words", []), list):
        raise Unreadable(path, "`words` is no list")
    for one in person.get("words", []):
        if not (isinstance(one, dict) and _said(one.get("text"))):
            raise Unreadable(path, "an entry of `words` has no `text`")
    for key in ("titles", "private", "ask_browsers", "ask_safari"):
        if not isinstance(person.get(key, True), bool):
            raise Unreadable(path, f"`{key}` is neither true nor false")
    return person


def _said(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


# -- how a name leads to an application ------------------------------------------------------------

def find(name: str, windows: Iterable[front.Window]) -> list[Listed]:
    """The applications of this name, which is compared without regard to case, from the first place
    that has it: JobOS's own list, also where the person has taken it off, then `windows`, those of
    a look, and then what is installed. What the system calls an application is its name too. The
    person has to choose where there is more than one.

    A window without any size counts where no other one has the name. On Windows 11 a helper of the
    Terminal, OpenConsole.exe, can have such a window, and it has the Terminal's name.

    Where none has the name itself, it is the one of these windows and of what is installed that
    alone begins with it (`_only`).

    One without `app` is installed, and nothing says what its windows are called. It cannot be put
    on the list so."""
    own = [Listed(one[SYSTEM][0], one["name"]) for one in _own() if SYSTEM in one]
    open_now = [one for one in windows if one.app]
    here = [Listed(one.app, one.name) for one in open_now]
    with_size = [Listed(one.app, one.name) for one in open_now if any(one.box[2:])]
    if found := _called(name, own) or _called(name, with_size) or _called(name, here):
        return found
    here += _installed()
    return _called(name, here) or _only(name, here)


def _called(name: str, ones: Iterable[Listed]) -> list[Listed]:
    """Those of these applications that have this name."""
    return _each(one for one in ones
                 if one.name.lower() == name.lower() or _is_called(one.app, name))


def _only(name: str, ones: Iterable[Listed]) -> list[Listed]:
    """The one of these applications whose name begins with this one as a whole word, as Firefox ESR
    does with Firefox, and nothing where there is no such one or another as well."""
    begins = re.compile(re.escape(name) + r"(?!\w)", re.IGNORECASE)
    found = _each(one for one in ones if name and begins.match(one.name))
    return found if len(found) == 1 else []


def _each(ones: Iterable[Listed]) -> list[Listed]:
    """These applications, each of them once. One without `app` counts where no other has its name
    or is called so by the system."""
    ones = list(ones)
    known = {name.lower() for one in ones if one.app for name in (one.app, one.name)}
    return list({(one.app or one.name).lower(): one for one in ones
                 if one.app or one.name.lower() not in known}.values())


def _is_called(app: str, name: str) -> bool:
    """Whether the system calls an application so. On Windows that is the file of its program, which
    a person can name without the ending."""
    return bool(app) and name.lower() in (app.lower(), app.lower().removesuffix(".exe"))


CONSOLES = {"cmd.exe": ("Command Prompt", "cmd.exe"),
            "powershell.exe": ("Windows PowerShell", r"WindowsPowerShell\v1.0\powershell.exe")}
"""The console programs that every Windows has: the name of each in the English Start menu, and its
file in the directory of the system, by which that menu has it. Windows 11 opens them in the
Terminal, and then the window is the Terminal's (`terminals`)."""


def terminals(app: str) -> list[Listed]:
    """The programs that show this one in their windows, where it is a console program on Windows
    without a window of its own (`front_windows.terminals`). The list goes by the program of a
    window, so `app` would have no effect there. It is empty as well where Windows does not say
    it."""
    if SYSTEM != "windows":
        return []
    from jobos.client.recorder import front_windows

    try:
        return [Listed(*one) for one in front_windows.terminals(app)]
    except OSError:
        return []


def _installed() -> Iterator[Listed]:
    """What is installed on this computer, once for each name that it has there. Windows has no list
    that leads from the name of an application to its program, so there it is what every Windows
    has: the Explorer and `CONSOLES`."""
    if SYSTEM == "mac":
        yield from _bundles()
    elif SYSTEM == "linux":
        yield from _desktop_files()
    else:
        yield from _explorer()
        yield from _consoles()


def _applications() -> list[Path]:
    """The directories in which a Mac has its applications."""
    return [Path("/Applications"), Path("/System/Applications"), Path.home() / "Applications"]


def _bundles() -> Iterator[Listed]:
    """The applications of a Mac, by the file in which each says what it is called. Some are in a
    directory of their own there, as the system's tools are."""
    for place in _applications():
        for bundle in (*place.glob("*.app"), *place.glob("*/*.app")):
            try:
                with open(bundle / "Contents" / "Info.plist", "rb") as file:
                    said = plistlib.load(file)
            except (OSError, ValueError, ExpatError):
                continue
            app = said.get("CFBundleIdentifier")
            for name in (bundle.stem, said.get("CFBundleDisplayName"), said.get("CFBundleName")):
                if _said(app) and _said(name):
                    yield Listed(app, name)


def _explorer() -> Iterator[Listed]:
    """The Explorer of Windows by its three names: the English one, what its file says, and what the
    Start menu calls it in the language of Windows. The last is the one that its windows have
    (`front_windows.Program`), so it is also the one for `explorer`."""
    from jobos.client.recorder import front_windows

    file = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "explorer.exe")
    for name in ("File Explorer", front_windows.description(file),
                 front_windows.in_the_menu(front_windows.EXPLORER)):
        if name:
            yield Listed("explorer.exe", name)


def _consoles() -> Iterator[Listed]:
    """`CONSOLES` by what the Start menu calls them, in English and in the language of Windows. A
    window of theirs has the name that their file says, which is another one."""
    from jobos.client.recorder import front_windows

    for app, (name, file) in CONSOLES.items():
        for called in (name, front_windows.in_the_menu(front_windows.SYSTEM_FILES + file)):
            if called:
                yield Listed(app, called)


def _desktop_places() -> list[Path]:
    """The directories in which a Linux desktop looks for `applications`. Flatpak and Snap name
    theirs for the programs of a session alone, and this command can run outside of one."""
    own = Path.home() / ".local" / "share"
    shared = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    return [Path(os.environ.get("XDG_DATA_HOME") or own),
            *(Path(place) for place in shared.split(":") if place),
            own / "flatpak" / "exports" / "share", Path("/var/lib/flatpak/exports/share"),
            Path("/var/lib/snapd/desktop")]


def _desktop_files() -> Iterator[Listed]:
    """The applications of a Linux desktop, by the files from which its menu is made, in each
    language that they have. Few of these files say what the class of the windows is. An
    application of which none does is given without `app`, unless the menu does not show it, as the
    handler of another one's links: nobody knows it by its name."""
    for place in _desktop_places():
        for path in sorted((place / "applications").rglob("*.desktop")):
            said = configparser.ConfigParser(interpolation=None, strict=False)
            said.optionxform = str          # a capital letter counts
            try:
                said.read_string(path.read_text("utf-8", "replace"))
                entry = said["Desktop Entry"]
            except (OSError, KeyError, configparser.Error):
                continue
            app = entry.get("StartupWMClass", "")
            if not app and entry.get("NoDisplay") == "true":
                continue
            for key, name in entry.items():
                if key.partition("[")[0] == "Name" and name:
                    yield Listed(app, name)


# -- what the capture module and the desktop answer ------------------------------------------------

def how(dirs: paths.Dirs) -> str:
    """How the recorder of this computer leaves an application out: the answer of the capture module
    that its settings name (`shared.Capture.leaves_out`), "cut", "plain" or "". It is "" as well for
    a recorder without a module, for a module that cannot be used and for one that gives no such
    answer, because nothing can be promised of them.

    Raises `ValueError` where the recorder's settings cannot be read."""
    return asked(dirs)[0]


def sentences(dirs: paths.Dirs) -> list[str]:
    """What a person is told of leaving applications out on this computer (`front.sentences`).
    Raises what `how` does."""
    return asked(dirs)[1]


def asked(dirs: paths.Dirs) -> tuple[str, list[str]]:
    """`how` and `sentences`, for whoever needs both. The module and the desktop are asked once."""
    from jobos.client.recorder import front_gnome, gnome_extension

    cfg = _settings(dirs)
    answer = _how(cfg)
    if answer or not _on_wayland(cfg):
        said = front.sentences(answer, True)
    elif front_gnome.there():
        # It answers again, and the recorder has not asked it since.
        said = [gnome_extension.SENTENCES["fails"]]
    else:
        said = gnome_extension.sentences() or front.sentences(answer, False)
    return answer if answer in front.PROMISED else "", said


def lacks_extension(dirs: paths.Dirs) -> bool:
    """Whether applications could be left out here if GNOME had JobOS's extension, and it is not
    installed. Raises what `how` does."""
    from jobos.client.recorder import gnome_extension

    return SYSTEM == "linux" and _built_in(_settings(dirs)) \
        and gnome_extension.state() == "missing"


def extension_is_off(dirs: paths.Dirs) -> bool:
    """Whether GNOME would run JobOS's extension after a command that `sentences` names: it is not
    installed, or switched off. Raises what `how` does."""
    from jobos.client.recorder import gnome_extension

    if SYSTEM != "linux" or not _built_in(_settings(dirs)):
        return False
    try:
        return gnome_extension.state() in ("missing", "off", "all off")
    except OSError:         # GNOME's settings cannot be read
        return False


def told(dirs: paths.Dirs, now: float) -> dict[str, str] | None:
    """What holds on a Mac for each browser that JobOS has to ask which of its windows are private,
    by its name: `ALLOWED`, `REFUSED`, `OPEN` or `UNASKED`. It is as the recorder has found it at
    its last look, and where it does not look now, as the helper application is told. Before the
    person has said yes nobody looks. A browser that is left out as a whole is not among them. None
    where that is no question: on another system, where the person has private windows recorded, and
    with a recorder or an application that does not know it.

    Raises what `how` and `current` do."""
    if SYSTEM != "mac" or not (found := current(dirs)).private:
        return None
    said = seen_now(kept_in(dirs), now).get("browsers")
    if not isinstance(said, dict):
        from jobos.client.recorder import macos

        cfg = _settings(dirs)
        if not _built_in(cfg):
            return None
        app, said = macos.app_program(cfg), {}
        if os.path.exists(app):
            if not macos.state(app).get("asks_browsers"):
                return None
            if found.ask_browsers or found.ask_safari:
                said = macos.browsers(app, list_file(kept_in(dirs)).parent)
    return by_name(found, said)


def by_name(found: List, said: Mapping[str, str]) -> dict[str, str]:
    """The same for the person's list `found`, where macOS has said this of the browsers by what it
    calls them. Of one that it says nothing of it has not asked yet. Safari is refused until macOS
    says that it is allowed. One that is on the list itself is not among them: none of its windows
    is recorded."""
    [safari] = asked_windows()
    states = {(safari, SAFARI): UNASKED if not found.ask_safari
              else ALLOWED if said.get(safari) == ALLOWED else REFUSED,
              **{(app, name): UNASKED if not found.ask_browsers
                 else said[app] if said.get(app) in (ALLOWED, REFUSED) else OPEN
                 for app, name in by_event().items()}}
    return {name: state for (app, name), state in states.items() if app not in _as_a_whole(found)}


def recorded(told: Mapping[str, str] | None) -> list[str]:
    """The names of the browsers on a Mac whose private windows are recorded because JobOS may not
    ask which they are, by what `told` answers. One that is not installed is none of them."""
    names = [name for name in (SAFARI, *BY_EVENT) if (told or {}).get(name) in (REFUSED, UNASKED)]
    others = {by_event().get(one.app.lower()) for one in _installed()} if names else set()
    return [name for name in names if name == SAFARI or name in others]


def look(dirs: paths.Dirs,
         marks: bool = False) -> tuple[list[front.Window], list[front.Box]] | None:
    """The windows that are on the desktop at this moment, from front to back, and the places of the
    recorded screens there, for a command. None where JobOS cannot look at them, or the desktop does
    not tell them. With `marks` those of the browsers of `told` on a Mac come with what is known of
    them, for which macOS starts the helper application.

    Raises `OSError` with a sentence where there is no answer, and what `how` does."""
    from jobos.client.recorder import supervisor

    cfg = _settings(dirs)
    if not (_built_in(cfg) and _tells_windows(cfg)):
        return None
    module = supervisor.capture_module()
    if SYSTEM != "mac":
        return module.look(cfg) if hasattr(module, "look") else None
    if not hasattr(module, "windows"):
        return None
    app = module.app_program(cfg)
    found = (module.heard_windows(app, list_file(kept_in(dirs)).parent) if marks
             else module.windows(app))
    return ([front.Window(**{**one, "box": tuple(one["box"])}) for one in found],
            module.recorded_boxes(cfg))


def _settings(dirs: paths.Dirs) -> dict:
    from jobos.client.recorder import supervisor

    path = dirs.config / "recorder.json"
    try:
        return supervisor.load_config(path)
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot read {path}: {error}") from error


def _built_in(cfg: dict) -> bool:
    from jobos.client.recorder import modules

    return cfg.get("capture") == modules.AUTO


def _how(cfg: dict) -> str:
    from jobos.client.recorder import modules, supervisor

    try:
        # A recorder that uses no module (`modules.NONE`) has none that can be loaded.
        capture = supervisor.capture_module().Capture if _built_in(cfg) else modules.load(cfg)
        return capture.leaves_out(cfg)
    except Exception:       # the code of a package can raise anything
        return ""


def _tells_windows(cfg: dict) -> bool:
    """Whether the desktop tells which windows are open. One on Wayland does not, unless it is a
    GNOME with JobOS's extension."""
    from jobos.client.recorder import front_gnome

    return not _on_wayland(cfg) or front_gnome.there()


def _on_wayland(cfg: dict) -> bool:
    """Whether JobOS's own module for Linux records a desktop on Wayland here."""
    from jobos.client.recorder import linux

    return SYSTEM == "linux" and _built_in(cfg) and linux.local_session()[1] == "wayland"
