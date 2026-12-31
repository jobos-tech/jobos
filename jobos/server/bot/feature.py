"""What a part of JobOS gives the bot in Telegram, and how its words become messages there.

A part is a `Feature`: a button in the bot's menu, the screens behind it, and what it does with what
a person writes. It knows nothing of Telegram. It gives a `Screen`, which has the words, their marks
and the buttons apart from each other, and `written` makes of it what Telegram takes. No text is
read for marks, so a star or a bracket in the words of a colleague stays what it is.

A button has the name of its part in its data. So a press finds the part again, also one on a
message from before the server was started anew. The data is no proof of anything: an old message
keeps its buttons, and a program that speaks for a person can send whatever it likes. So the bot
looks up at each press what the person is and asks the part by `Feature.needs` which role the press
takes. What a number in the data stands for is looked up by the part.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Callable, Iterable, NamedTuple
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from jobos.server.bot.desk import Desk

ROLES = ("maintenance", "subscriber", "admin", "owner")
"""What somebody can be in a bot, the least first. Each may do what the ones before it may."""

TITLES = {"maintenance": "Maintenance only", "subscriber": "Subscriber", "admin": "Admin",
          "owner": "Owner"}
"""How a role is written for a person."""

MOST = 4096
"""How many characters a message has at the most. Telegram counts an emoji as one of them, and as
two in the place of a mark (`size`). A message is cut by the second count, so none is too long."""

MARKS = 100
"""How many marks a message has at the most. Telegram leaves out what is beyond them, so a message
with more is cut."""

BUTTONS = 100
"""How many buttons a message has at the most. Telegram leaves out what is beyond them, the last row
first, so a part shows a longer list in pages."""

DATA_BYTES = 64
"""How many bytes the data of a button has at the most, with the name of its part."""

COPIED = 256
"""How many characters a button can copy at the most. A longer text is shown as `Exact`, which a tap
copies whole."""

_NAME = re.compile(r"[a-z]{1,8}")


def reaches(role: str | None, least: str) -> bool:
    """Whether somebody who is `role` may have what is for `least` and for those above it. Whoever
    has no role, or one that this JobOS does not know, may have nothing."""
    return role in ROLES and ROLES.index(role) >= ROLES.index(least)


class Person(NamedTuple):
    """Somebody who was let into a bot."""

    number: int
    """Telegram's number of the account, which stays when the person takes another name."""

    name: str
    role: str

    at: str = ""
    """The name behind the @, empty where the account has none."""

    blocked: bool = False
    """Whether they have blocked the bot. It writes them nothing until they press Start again."""

    def may(self, least: str) -> bool:
        return reaches(self.role, least)


class Bold(str):
    """A text of a `Screen` that is shown in bold."""


class Exact(str):
    """A text of a `Screen` that a tap copies as it is, such as a reply that the person sends."""


class Button(NamedTuple):
    """A button under a message. It gives `data` back to its part, or copies `copy`, or opens
    `url`."""

    text: str

    data: str = ""
    """What the part gets back in `Press.data`. With the name of the part in front it has
    `DATA_BYTES` at the most."""

    copy: str = ""
    """What a press copies, `COPIED` characters at the most."""

    url: str = ""
    """The page that a press opens. Where it is none that Telegram takes, the button is left out: a
    link out of an invitation can be anything, and Telegram refuses the whole message for it. A part
    that has such a link gives it in the words too."""

    of: str = ""
    """The name of the part whose button it is, where that is not the one that shows it. A button of
    a part that this server does not have is left out."""


MENU = Button("Menu", of="home")
"""The way back, for the last row of a screen."""


def in_rows(buttons: Iterable[Button], width: int = 2) -> tuple[tuple[Button, ...], ...]:
    """Buttons in rows of at most `width`, for `Screen.rows`. On a phone two fit beside each
    other."""
    buttons = list(buttons)
    return tuple(tuple(buttons[at:at + width]) for at in range(0, len(buttons), width))


class Screen(NamedTuple):
    """A message. One that is longer than a message can be is sent as several, cut between lines,
    and has its buttons under the last of them."""

    parts: tuple[str, ...]
    """The words in their order, each a text, `Bold` or `Exact`. Nothing is put between two of
    them, so a line that is to end has its line break."""

    rows: tuple[tuple[Button, ...], ...] = ()

    keys: tuple[tuple[str, ...], ...] | None = None
    """The keys beside the message field, which send their text as if it was typed. None leaves
    there what is there, and an empty tuple takes the keys away. Telegram puts rows or keys to a
    message and not both, and it can give keys to a new message alone. So a screen with keys has no
    rows, and never takes the place of another one."""


class Press(NamedTuple):
    """A button that somebody pressed, or something that they wrote."""

    desk: Desk
    """What the bot gives this part. `desk.job` is the job."""

    who: Person
    """As the list of people had them at this moment."""

    data: str = ""
    """The data of the button. Empty for the part's own button in the menu, and for a text."""

    on: int | None = None
    """The message under which the button stands, for `desk.show`."""

    what: str = ""
    """Of an answer to `desk.ask`: what the part said there that it is about."""

    @property
    def job(self) -> str:
        return self.desk.job


class Feature:
    """A part of the bot, one object for all jobs. `Bots.add` takes it in.

    `pressed`, `said` and `turned` run in a thread of the bot and are to be quick: a press whose
    answer takes longer than a moment is answered without one, so that the wheel on the button
    stops. What takes longer goes to `desk.later`, and shows with `desk.show` what came of it."""

    name = ""
    """A short word of the letters a to z, the first of its buttons' data: `mem`, `live`, `cal`."""

    label = ""
    """Its button in the home menu; empty where it has none."""

    least = "subscriber"
    """The least role that sees it and that its buttons take."""

    tells: tuple[str, ...] = ()
    """The kinds of message that it sends with `desk.tell` (`desk.KINDS`). Settings has a switch for
    each kind that a part of this server tells."""

    bots = None
    """Set by `Bots.add`."""

    def desk(self, job: str) -> Desk | None:
        """What the bot of a job gives this part, for what does not begin with a press, such as a
        message that a pass of the server has. None where the job has no bot."""
        return self.bots.desk(job, self.name) if self.bots is not None else None

    def look(self, desk: Desk) -> None:
        """Called for each job that has a bot, about every `bots.LOOKS` seconds and also where
        nobody presses anything: for what the part tells by itself. It is to be quick, because the
        parts look one after the other, and what takes longer goes to `desk.later`."""

    def needs(self, data: str) -> str:
        """The least role that a button with this data takes. The bot asks it for each person to
        whom such a button would be shown, and again at the press. Data that the part does not know
        takes no less than `least`."""
        return self.least

    def shows(self, job: str) -> bool:
        """Whether this job has anything of it: its button in the menu, and in Settings the switches
        for what it tells. One that a job has switched off is not named there."""
        return True

    def there(self, job: str) -> str:
        """Empty where the part can be used for this job. Otherwise the sentence that a press gets
        instead: what is missing, and which command brings it."""
        return ""

    def pressed(self, press: Press) -> Screen | str | None:
        """A button of this part was pressed. A `Screen` takes the place of the message, a text is
        a short notice over it, and None leaves everything as it is."""
        raise NotImplementedError

    def said(self, press: Press, text: str, picture: bytes | None) -> Screen | None:
        """Somebody wrote what `desk.ask` had asked for (`Press.what`), or wrote something while
        `holds` was true. A picture has its caption as the text. What is given back is sent as a
        message."""
        return None

    def holds(self, press: Press) -> bool:
        """Whether whatever this person writes now is for this part, as in a chat of a meeting."""
        return False

    def is_key(self, text: str) -> bool:
        """Whether a text is what one of this part's keys under the input field writes. While
        `holds` is true it is for this part, and a question of another one that waits for words is
        dropped: they would go to that one as the answer."""
        return False

    def settings(self, job: str) -> tuple[tuple[str, str, bool], ...]:
        """Its switches in Settings, which admins see: for each a key, the words on its button and
        whether it is on."""
        return ()

    def beside(self, job: str) -> tuple[str, tuple[Button, ...]]:
        """What Settings says of this part above the switches, such as that something is told in
        another place, and the part's own buttons there, for what is no switch."""
        return "", ()

    def turned(self, press: Press, key: str, on: bool) -> str | None:
        """An admin turned one of `settings` on or off. A text is a short notice, such as why it
        cannot be turned. The settings are shown again afterward as they are then."""
        raise NotImplementedError


def size(text: str) -> int:
    """How many characters a text has as Telegram counts them: in UTF-16, where one beyond the
    first 65,536, such as an emoji, counts twice."""
    return len(text) + sum(sign > "\uffff" for sign in text)


def written(screen: Screen, name: str, may: Callable[[str, str], bool]) -> list[dict]:
    """The messages that show a screen of the part `name`, each with the fields that Telegram's
    `sendMessage` takes for its text and its buttons.

    `may` says whether whom it is shown to may press a button, by the name of its part and its data.
    One that they may not is left out. Raises `ValueError` for what no message can be."""
    if screen.rows and screen.keys is not None:
        raise ValueError("a message has rows of buttons or keys beside the message field, not both")
    messages = [{"text": text, "entities": marks} for text, marks in _pieces(screen.parts)]
    if not messages:
        raise ValueError("a message has words")
    if screen.keys is not None:
        messages[-1]["reply_markup"] = {
            "keyboard": [[{"text": key} for key in row] for row in screen.keys],
            "resize_keyboard": True, "is_persistent": True,
        } if screen.keys else {"remove_keyboard": True}
    rows = [[_button(button, name) for button in row
             if button.copy or _address(button.url) or
             not button.url and may(button.of or name, button.data)]
            for row in screen.rows]
    if sum(map(len, rows)) > BUTTONS:
        raise ValueError(f"a message has {BUTTONS} buttons at the most, not {sum(map(len, rows))}")
    if any(rows):
        messages[-1]["reply_markup"] = {"inline_keyboard": [row for row in rows if row]}
    return messages


def _button(button: Button, name: str) -> dict:
    """A button as Telegram takes it. Raises `ValueError` for one that it would refuse."""
    if sum(map(bool, (button.data or button.of, button.copy, button.url))) > 1:
        raise ValueError(f"the button {button.text!r} does more than one thing")
    if not button.text:
        raise ValueError("a button has words")
    if button.url:
        return {"text": button.text, "url": _address(button.url)}
    if button.copy:
        if len(button.copy) > COPIED:       # counted as a person does, and not by `size`
            raise ValueError(f"the button {button.text!r} copies {len(button.copy)} characters, "
                             f"and {COPIED} are the most")
        return {"text": button.text, "copy_text": {"text": button.copy}}
    data = f"{button.of or name}:{button.data}"
    if len(data.encode()) > DATA_BYTES:
        raise ValueError(f"the data of the button {button.text!r} has {len(data.encode())} bytes "
                         f"with the name of its part, and {DATA_BYTES} are the most")
    return {"text": button.text, "callback_data": data}


def _address(url: str) -> str:
    """The address of a page as Telegram takes it, empty for one that it refuses: another kind than
    http and https, a host without a dot or as a number of IPv6, and one with a name to sign in."""
    try:
        there = urlsplit(url)
        host, port = there.hostname or "", there.port
    except ValueError:
        return ""
    if there.scheme not in ("http", "https") or "." not in host or ":" in host or port == 0 \
            or "@" in there.netloc:
        return ""
    return url.translate({ord(sign): f"%{ord(sign):02X}" for sign in '<>"'})


def _pieces(parts: tuple[str, ...]) -> list[tuple[str, list[dict]]]:
    """The words as the texts of messages, each with its marks. A text that is copied as it is
    stays in one message where it fits into one."""
    text, marks, done, first = "".join(parts), [], [], 0
    for part in parts:
        if isinstance(part, Bold | Exact) and part:
            marks.append((first, first + len(part), part))
        first += len(part)
    first = 0
    while first < len(text):
        last = _end(text, marks, first)
        here = [(size(text[first:max(first, start)]), size(text[max(first, start):min(last, end)]),
                 _mark(part)) for start, end, part in marks if start < last and end > first]
        if text[first:last].strip():
            done.append(_trimmed(text[first:last], here))
        first = last
    return done


def _mark(part: str) -> str:
    """Telegram's word for the mark of a text. One of several lines is a block of its own."""
    return "bold" if isinstance(part, Bold) else "pre" if "\n" in part else "code"


def _end(text: str, marks: list[tuple[int, int, str]], first: int) -> int:
    """Where the message ends that begins at `first`: before a line break or, where none is in the
    second half of what fits, before a space, and with neither as late as it fits."""
    end = min(first + MOST, len(text))
    while size(text[first:end]) > MOST:
        end -= max(1, (size(text[first:end]) - MOST) // 2)
    here = [start for start, last, _ in marks if last > first]
    if len(here) > MARKS:
        end = min(end, here[MARKS])
    if end == len(text):
        return end
    for start, last, part in marks:
        if first < start < end < last and isinstance(part, Exact) and size(part) <= MOST:
            return start
    line = text.rfind("\n", first, end + 1)
    at = line if line > (first + end) // 2 else max(line, text.rfind(" ", first, end + 1))
    return at if at > first else end


def _trimmed(text: str, marks: list[tuple[int, int, str]]) -> tuple[str, list[dict]]:
    """A text without the spaces and empty lines at its ends, which Telegram takes away as well, and
    its marks where they are then."""
    before = size(text) - size(text.lstrip())
    text = text.strip()
    whole = size(text)
    kept = []
    for start, length, kind in marks:
        first, last = max(0, start - before), min(whole, start - before + length)
        if last > first:
            kept.append({"type": kind, "offset": first, "length": last - first})
    return text, kept


def named(name: str) -> str:
    """`name` where it can be that of a part. Raises `ValueError` else."""
    if not _NAME.fullmatch(name):
        raise ValueError(f"the name of a part has one to eight letters from a to z, not {name!r}")
    return name
