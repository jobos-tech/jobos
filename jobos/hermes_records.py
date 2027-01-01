"""The records that come by themselves, where an agent is set up: whether the agent writes that of
each meeting and that of each day, and where Hermes sends them.

Each record is a run of the agent's model, and its message says what was talked about. So the person
turns them on, and nothing else does. That is a yes to the one question that `jobos hermes install`
asks at a terminal, also within `jobos setup`, while nobody has said anything about it. Whoever
answers no is not asked again. Or it is `--records on`, or `--deliver` with a place, and for the day
`--evening`.

A place that is written wrong is refused by nobody later. Hermes makes a job with any text for its
delivery, and the run then ends without its message and without a word to the person. So a place is
held against what Hermes lists before it becomes a setting (`held_against`), and where Hermes does
not say, the person is told that nobody could check it.
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

from jobos import hermes, hermes_plugin
from jobos.hermes import HermesFailed, by_hand

if TYPE_CHECKING:
    from jobos.setup import Terminal

following = hermes_plugin.following

SECONDS = 20
"""How long Hermes has to list its chats. The install goes on without them."""

OWN_WORDS = frozenset({"inbox", "all", "bot-chat"})
OWN_KINDS = ("bot-chat:", "room:")
"""The deliveries of Hermes that name no chat of a platform, so that no list has them. Beside them
is `local`, which Hermes takes in small letters alone."""

INBOX = "the Inbox of Hermes's desktop and web application"

TO_ME = "Yes, and send each to me."
"""The answer behind which the places stand that Hermes lists."""

DIRECT = ("dm", "private")
"""How Hermes calls a chat with one person. These stand first in the question."""

LINES, NAME_CHARACTERS = 12, 60
"""How many lines the question and a list of places have at the most, and how long a name is there.
Whoever opens a chat gives it its name."""


def chats(asked: hermes.Hermes) -> dict[str, list[dict[str, str]]] | None:
    """The platforms that are set up in the agent, each with the chats that its gateway has seen, by
    `id`, `name` and `type`. None where Hermes did not say so in the form that is known here.

    A chat whose identifier cannot stand in a delivery, because it has a blank or a comma, is left
    out. Nothing is sent."""
    try:
        said = asked.ask("send", "--list", "--json", seconds=SECONDS)
        # A notice can stand before the answer, which has many lines.
        begins = re.search(r"^\{", said, re.MULTILINE)
        found = json.JSONDecoder().raw_decode(said, begins.start())[0]["platforms"]
        return {platform.lower(): [
            {"id": str(one["id"]), "name": plain(one.get("name") or one["id"]),
             "type": plain(one.get("type") or ""), "in": str(one.get("guild") or "")}
            for one in listed if one.get("id") not in (None, "")
            and not re.search(r"[\s,]", str(one["id"]))] for platform, listed in found.items()}
    except (HermesFailed, LookupError, TypeError, ValueError, AttributeError):
        return None


def plain(name: object) -> str:
    """A name as it can be printed: in one line, without what moves a cursor, and not too long."""
    shown = "".join(letter for letter in " ".join(str(name).split()) if letter.isprintable())
    return shown if len(shown) <= NAME_CHARACTERS else shown[:NAME_CHARACTERS - 3] + "..."


def _label(chat: dict[str, str]) -> str:
    return chat["name"] + (f" ({chat['type']})" if chat["type"] else "")


def _find(chat: str, listed: list[dict[str, str]]) -> dict[str, str] | None:
    """The chat that a delivery names behind its platform: by its identifier, also with a thread
    behind that, or by its name, as Hermes finds it."""
    name = chat.lstrip("#").casefold()
    return next((one for one in listed if chat == one["id"] or chat.startswith(one["id"] + ":")),
                next((one for one in listed if name in (
                    one["name"].lstrip("#").casefold(),
                    f"{one['in']}/{one['name']}".casefold())), None))


def held_against(target: str, listed: dict[str, list[dict]] | None) -> tuple[list[str], list[str]]:
    """Which places of a delivery Hermes does not list, and of which it does not tell. A platform
    without a known chat tells nothing: neither whether its home channel is set, nor whether there
    is a chat of a name."""
    missing, unsure = [], []
    for name in target.split(","):
        platform, _, chat = name.partition(":")
        platform = platform.lower()
        if name == hermes.SENDS_NONE or name.lower() in OWN_WORDS \
                or name.lower().startswith(OWN_KINDS):
            continue
        if listed is None or listed.get(platform) == []:
            unsure.append(name)
        elif platform not in listed or chat and _find(chat, listed[platform]) is None:
            missing.append(name)
    return missing, unsure


def described(target: str, listed: dict[str, list[dict]] | None) -> str:
    """A delivery as a sentence names it: a chat that Hermes lists by its name, and anything else as
    it is written, also a thread within a chat."""
    platform, _, chat = target.partition(":")
    found = _find(chat, (listed or {}).get(platform.lower(), [])) if chat else None
    if found is not None and not chat.startswith(found["id"] + ":"):
        return f"{_label(found)} on {platform.lower()}"
    return INBOX if target.lower() == "inbox" else f"`{target}`"


def _places(listed: dict[str, list[dict]]) -> list[tuple[str, str, str]]:
    """Every place that Hermes lists, as its delivery, its platform and what it is called. The chats
    with one person come first, and platforms without a known chat last."""
    named = [(f"{platform}:{one['id']}", platform, _label(one), one["type"] not in DIRECT)
             for platform, found in listed.items() for one in found]
    return [place[:3] for place in sorted(named, key=lambda place: place[3])] + [
        (platform, platform, "its home channel") for platform, found in listed.items() if not found]


def asks(asked: hermes.Hermes) -> tuple[str, str]:
    """Which provider and which model a scheduled run of the agent asks, as far as its settings say.
    Those for scheduled runs count for more than the agent's own."""
    def read(key: str) -> dict:
        try:
            said = asked.setting(key)
        except HermesFailed:
            return {}
        return said if isinstance(said, dict) else {"default": said} if key == "model" else {}

    own, runs = read("model"), read("cron")
    provider, name = (plain(said) if isinstance(said, str) else "" for said in (
        runs.get("model_provider") or own.get("provider"),
        runs.get("model") or own.get("default")))
    return provider, name


def model(asked: hermes.Hermes) -> str:
    """The same as a person is told of it."""
    return _named(*asks(asked))


def _named(provider: str, model: str) -> str:
    """Empty where no provider is set, as Hermes comes from its makers. It takes what it finds then,
    and the model in its settings is one that nobody has chosen."""
    return "" if provider.lower() in ("", "auto") else ", ".join(filter(None, (provider, model)))


STARTS_WITHIN = 90.0
"""How many seconds the gateway has, once Hermes's command has ended, until it looks at the
scheduled jobs of its agents. The first start after an install of Hermes took 33 on Ubuntu with
GNOME and 38 on Windows 11, in virtual machines."""

SAID_AFTER = 5.0
"""After how many of these seconds the person is told what is waited for."""

NONE = "No record of a meeting is written soon after its end"


def no_place(deliver: object, again: str) -> str:
    """That the records are on and the setting `deliver` names no place."""
    holds = f"`{plain(deliver)}`, which names no place" if deliver else "empty"
    return f"{NONE}: the setting `deliver` is {holds}. `{again} --deliver TARGET` names one."


def no_gateway(meetings: bool, daily: bool, replies: bool = False) -> str:
    """That what is switched on cannot run: the records of `meetings`, the `daily` pass, the
    `replies`, or several of them."""
    what = hermes._in_words([said for said, on in (
        ("meetings are not told", meetings), ("the daily pass does not run", daily),
        ("no reply is drafted", replies)) if on])
    words = hermes.brings_gateway()
    does = ("has one start by itself" if words.endswith("install") else
            "starts the one that is installed")
    return (f"{what[0].upper()}{what[1:]}: no gateway of this agent runs its scheduled jobs. "
            f"`{by_hand('default', words)}` {does}.")


def message_goes(target: str) -> str:
    """Where a message goes, behind the word "goes"."""
    if target.lower() == hermes.SENDS_NONE:
        return "to nobody"
    return f"to {described(target, None)}"


def unchecked(to: str, listed: dict[str, list[dict]] | None) -> list[str]:
    """The line on the places of a delivery of which Hermes does not tell whether they are there.
    None where it tells of each."""
    _, unsure = held_against(to, listed)
    names = " and ".join(f"`{name}`" for name in unsure)
    if not names:
        return []
    return ["Hermes did not say which chats it knows, so nobody could check whether a message "
            f"arrives at {names}." if listed is None else
            f"Hermes lists no chat of {names}, so nobody could check whether a message arrives "
            "there."]


class Meetings:
    """What `jobos hermes install` does about the records of one agent. `again` is the command as a
    person types it for this agent, `profile` the agent's name in Hermes, and `records`, `deliver`
    and `evening` are what the three options were given, None where one was not. A place
    turns the records on where nobody has said anything about them, but not one that was named
    beside the option for the replies of the agent: then `is_for_them` is false. `runs` is whether
    Hermes runs in the background for this agent already (`hermes.runs_in_background`).

    Raises `HermesFailed` where Hermes does not say what is set."""

    def __init__(self, asked: hermes.Hermes, again: str, profile: str | None,
                 records: str | None, deliver: str | None, is_for_them: bool = True,
                 evening: str | None = None, runs: bool = False):
        self.asked, self.again, self.profile = asked, again, profile
        self.records, self.deliver, self.is_for_them = records, deliver, is_for_them
        self.evening, self.runs = evening, runs
        self.day: str | None = None     # when the daily pass comes that a yes sets
        self.started = ""               # what came of Hermes's start in the background
        self.unsigned = False           # whether the question has said that no account is there
        self.listed: dict[str, list[dict]] | None = None    # the chats, once they were asked for
        self.was_asked = False      # whether the person has answered the question
        had = asked.setting(f"{hermes.ENTRY}.settings")
        self.had = had if isinstance(had, dict) else {}

    def _never(self) -> bool:
        """Whether nobody has said yet whether records are to be written."""
        return self.had.get("records") is None

    def settle(self, terminal: Terminal | None) -> str:
        """Decide what is written, and ask the person at `terminal` where nobody has said anything.
        Returns why the place that the records are to go to is refused, and the empty text where it
        is not."""
        to = self.deliver
        if to is None and self.records == "on":
            if not self.had.get("deliver"):
                self.deliver = hermes.SENDS_NONE
            # The place from before, for which nobody may have looked.
            to = following.place(self.had.get("deliver"))
        if to and to != hermes.SENDS_NONE:
            before = "" if self.deliver is not None else (
                "The setting `deliver` names that place from before, and "
                f"`{self.again} --records on --deliver TARGET` names another.")
            lost = ("nobody would be told of a record that did not arrive there"
                    if self.is_for_them or self.records == "on" else
                    "a message would not arrive there")
            if why := self.refusal(to, lost, before, "`inbox` and `off`"):
                return why
            if self.records is None and self._never() and self.is_for_them:
                self.records = "on"
        elif to is None and self.records is None and self._never() and terminal:
            self._ask(terminal)
        return ""

    def known(self) -> dict[str, list[dict]] | None:
        """The chats that Hermes lists, for which it is asked once. None where it does not say."""
        if self.listed is None:
            self.listed = chats(self.asked)
        return self.listed

    def refusal(self, to: str, lost: str, before: str, words: str) -> str:
        """Why a delivery is refused, of which Hermes does not list every place, and the empty text
        where it does or does not say. `lost` is what would come of it, `before` a sentence on the
        setting that has the place, where the command was given none, and `words` are those that
        its option takes beside a place."""
        missing, _ = held_against(to, self.known())
        if not missing:
            return ""
        said = f"Hermes lists no `{missing[0]}` for this agent, and {lost}. So nothing was changed."
        if before:
            said += f" {before}"
        places = _places(self.listed or {})
        others = f"{words} are taken as well."
        if not places:
            return (f"{said}\nIt lists none: `{by_hand(self.profile, 'gateway setup')}` sets one "
                    f"up. {others}")
        shown = places if len(places) <= LINES else places[:LINES - 1]
        wide = max(len(target) for target, *_ in shown)
        rows = [f"  {target:{wide}}  {called}" for target, _, called in shown]
        if len(shown) < len(places):
            rows.append(f"  and {len(places) - len(shown)} more, which "
                        f"`{by_hand(self.profile, 'send --list')}` shows")
        return "\n".join([f"{said} It lists:", *rows,
                          f"A chat is listed once the gateway has seen it. {others}"])

    def _ask(self, terminal: Terminal) -> None:
        """Ask whether the agent writes the records by itself, with "No" as what Enter takes. Where
        the person does not answer, nothing is decided, and they are asked the next time."""
        listed = _places(self.known() or {})
        stands = following.place(self.had.get("deliver"))
        stands = "" if stands == hermes.SENDS_NONE else stands
        goes = f" Each is sent to {described(stands, self.listed)}, as was set before." \
            if stands else ""
        choices = [f"Yes.{goes}", *([TO_ME] if listed else []), "No."]
        try:
            taken = terminal.choose(self._offer(), choices, len(choices) - 1)
            to = self._chosen(terminal, listed, stands) if choices[taken] == TO_ME else ""
        except EOFError:
            terminal.say()      # the line in which nothing was typed
            return
        self.was_asked, self.records = True, "on" if taken < len(choices) - 1 else "off"
        if self.records == "on":
            self.day = hermes.EVENING if self._no_day() else None
            self.deliver = to or (None if stands else hermes.SENDS_NONE)

    def _no_day(self) -> bool:
        """Whether nobody has said yet whether there is to be a daily pass."""
        return self.evening is None and self.had.get("evening") is None

    def _offer(self) -> str:
        """What is written and when, where it is read, what it costs and what is missing for it,
        and the question."""
        from jobos import accounts      # which imports `setup`, and that one `hermes`

        provider, name = asks(self.asked)
        whose, day = _named(provider, name), self._no_day()
        self.unsigned = accounts.has_none(self.asked, provider)
        return (
            "This agent can write records by itself: of each meeting a few minutes after its end, "
            "with what was decided and who does what"
            + (f", and of each day at {hermes.EVENING}" if day else "")
            + ". You read them on JobOS's page. For each its model"
            + (f" ({whose})" if whose else "") + " reads the whole transcript"
            + (", and for a day what stood on the screens" if day else "")
            + ". Each counts toward the plan or key with which the agent is signed in."
            + (" None is set yet, and no record comes before "
               f"`{accounts._command('sign-in', self.profile)}`." if self.unsigned else "")
            + (" They come only while Hermes runs in the background, as it does now.\n"
               if self.runs else
               " After a yes Hermes runs in the background, now and after each login.\n")
            + "Shall it write them?")

    def _chosen(self, terminal: Terminal, places: list[tuple[str, str, str]], stands: str) -> str:
        """The delivery that the person chooses from what Hermes lists. Empty for nobody."""
        inbox = ("inbox", f"inbox: {INBOX}")
        places = [(target, f"{platform}: {called}") for target, platform, called in places]
        if stands:
            platform, _, chat = stands.partition(":")
            found = _find(chat, (self.listed or {}).get(platform.lower(), [])) if chat else None
            listed = f"{platform.lower()}:{found['id']}" if found else stands
            called = dict([*places, inbox]).get(listed, stands)
            places = [(stands, f"{called}, where the day's record goes"),
                      *(place for place in places if place[0] != listed)]
        shown = places[:LINES - 2]
        text = ""
        if len(shown) < len(places):
            text = (f"Hermes lists {len(places) - len(shown)} more chats: "
                    f"`{by_hand(self.profile, 'send --list')}` shows them, and `{self.again} "
                    "--deliver TARGET` names one.\n")
        if inbox[0] not in dict(shown):
            shown.append(inbox)
        shown.append(("", "nobody: they are written, and you read them on the page"))
        taken = terminal.choose(f"{text}Where shall each record be sent?",
                                [name for _, name in shown], len(shown) - 1)
        return shown[taken][0]

    def values(self) -> dict[str, str]:
        """The settings that are written, in this order: the plugin reads them while they are, and
        no record is to go to an earlier place."""
        return {key: value for key, value in (("evening", self.day), ("deliver", self.deliver),
                                              ("records", self.records)) if value is not None}

    def now(self, key: str) -> object:
        """What the setting `deliver` or `records` holds once everything is written."""
        return self.values().get(key, self.had.get(key))

    def start(self, command: list[str], home: Path, system: str = sys.platform) -> None:
        """After a yes, have Hermes run in the background where it does not yet. Its own command
        does it, in this terminal, and the two options answer what an install would ask. `command`
        is how the program is called, and `home` the agent's.

        The command can end well without anything having started, as in a container, where it only
        says what to do. So it is looked for what a gateway does as soon as it has started. A
        gateway that was started for a chat goes on, and the one that is installed waits for its
        end, but not on Windows (`_ends_with_the_chat`)."""
        if not self.was_asked or self.records != "on" or self.runs:
            return
        words = hermes.brings_gateway(system)
        typed = by_hand("default", words)
        print(f"Hermes starts in the background now, by its own command `{typed}`:")
        if system == "win32":
            print("If it asks whether to open the UAC prompt, press Enter: that is a no, and "
                  "Hermes needs no administrator for this.")
        print(flush=True)
        status = hermes.in_terminal([*command, "-p", "default", *words.split(), *(
            ["--start-now", "--start-on-login"] if words.endswith("install") else [])])
        print()
        begun, told = time.monotonic(), False
        while (status == 0 and not hermes.looks_at_jobs(home)
               and time.monotonic() < begun + STARTS_WITHIN):
            if not told and time.monotonic() >= begun + SAID_AFTER:
                told = True
                print("Hermes is starting. The first time that can take a minute.", flush=True)
            time.sleep(0.5)
        if status != 0:
            self.started = ("Hermes does not run in the background: its command did not end well, "
                            "and what it said last stands above. What you chose stays, and the "
                            f"records come once it runs. This tries it again: {typed}")
        elif hermes.looks_at_jobs(home):
            self.started = ("Hermes runs in the background now, and starts by itself after each "
                            "login.")
            if system == "win32" and self._ends_with_the_chat(home):
                self.started = ("Hermes runs in the background now for as long as a chat is open "
                                "in it, and for good from your next login on.")
            if system == "darwin" and words.endswith("install"):
                # Hermes's own entry starts through this program of Apple's.
                self.started += (" macOS shows one notice about it, which names \"osascript\": "
                                 "that is Hermes.")
        else:
            self.started = ("Hermes does not run in the background yet, and the records come once "
                            f"it does. This starts it: {by_hand('default', 'gateway start')}")

    def _ends_with_the_chat(self, home: Path) -> bool:
        """Whether the gateway that runs was started for a chat and ends with it. On Windows Hermes
        starts no other one beside it. It stays while a job is scheduled, as the daily pass is
        one."""
        day = self.day or (self.had.get("evening") if self.evening is None else self.evening)
        agent = {"home": str(home), "profile": self.profile}
        return (hermes_plugin.evening.schedule(day) is None and bool(hermes._gateways(agent))
                and not hermes.runs_in_background(agent))

    def said(self, since: str, home: Path, replies: bool = False) -> list[str]:
        """What there is to say of the records once everything is written, as lines. `since` says
        from when on a gateway goes by it, and `replies` whether the agent drafts replies too. Of
        what the command left alone nothing is said, but for records that nobody can write."""
        deliver = self.now("deliver")
        to, ends = following.place(deliver), NONE
        if self.was_asked:
            return self._answered(to)
        if not following.is_on(self.now("records")):
            if self.records is not None:
                return [f"{ends}, {since}. `{self.again} --records on --deliver TARGET` has each "
                        "sent to you."]
            if self.deliver is not None:
                return [] if self.deliver == hermes.SENDS_NONE else [
                    f"{ends}: that is turned off, and `{self.again} --records on` turns it on."]
            that = " and that of each day" if self._no_day() else ""
            return [f"Nobody has said yet whether this agent writes records by itself, so it "
                    f"writes none. `{self._turns_on()}` has it write that of each meeting a few "
                    f"minutes after its end{that}. Each counts toward the plan or key with "
                    "which it is signed in, and you read them on JobOS's page."] \
                if self._never() else []
        if not to:
            return [no_place(deliver, self.again)]
        lines = []
        changed = bool(self.values())
        if changed:
            unsure = unchecked(to, self.listed)
            lines += [self._where(to, since, not unsure), *unsure]
        if not hermes.looks_at_jobs(home):
            lines.append(no_gateway(True, False, replies))
        elif changed:
            lines.append("Records are written only while Hermes's gateway runs: "
                         f"`{by_hand(self.profile, 'cron status')}` says whether it does.")
        return lines

    def goes_on(self, before: str, now: str, replies: bool) -> list[str]:
        """What the agent did by itself for the job `before` and does for the job `now` from here
        on, as a line with what ends it. It is in the settings that the agent keeps, and the person
        has not said it again. `replies` is whether it drafts replies too. Empty where nothing is
        on. The place of the records is kept as well, and can be a chat with others in it."""
        to, day = following.place(self.had.get("deliver")), self.had.get("evening")
        kept = [(words, ends) for is_on, words, ends in (
            (self.records is None and self.deliver is None and to
             and following.is_on(self.had.get("records")),
             "writes the record of each meeting a few minutes after its end", "--records off"),
            (self.evening is None and hermes_plugin.evening.schedule(day),
             f"makes the records of each day at {day}", "--evening off"),
            (replies, "drafts replies to your colleagues", "--replies off")) if is_on]
        if not kept:
            return []
        does, ends = zip(*kept)
        sent = "" if self.deliver is not None or to in ("", hermes.SENDS_NONE) or \
            ends == ("--replies off",) else (
                f" Each record that it sends goes to {described(to, self.known())}.")
        return [f"For {now} this agent goes on with what it did for {before}: it "
                f"{hermes._in_words(list(does))}.{sent} `{self.again} {' '.join(ends)}` ends that."]

    def _answered(self, to: str) -> list[str]:
        """What the agent does after the answer to the question, and the one command that changes
        it."""
        if self.records != "on":
            by_day = self.had.get("evening") if self.evening is None else self.evening
            return ["This agent writes no record by itself." if by_day in (None, "", "off") else
                    f"{NONE}: the daily pass writes it.", f"This changes it: {self._turns_on()}"]
        day = f", and that of each day at {self.day}" if self.day else ""
        sent = "" if to.lower() == hermes.SENDS_NONE else (
            f" Each is sent to {described(to, self.listed)} as well.")
        return [f"This agent writes the record of each meeting a few minutes after its end{day}. "
                f"You read them on JobOS's page (`jobos server page --open`).{sent}",
                *unchecked(to, self.listed),
                f"This changes it: {self.again} --records on|off --evening HH:MM|off --deliver "
                "TARGET|off", *([self.started] if self.started else [])]

    def _turns_on(self) -> str:
        """The command that has the agent write what the question speaks of."""
        return f"{self.again} --records on" + (
            f" --evening {hermes.EVENING}" if self._no_day() else "")

    def _where(self, to: str, since: str, sure: bool) -> str:
        """Where the records go. `sure` is whether Hermes lists that place: it can send elsewhere
        what is for a place that it does not list."""
        off = f"`{self.again} --records off` ends it."
        costs = " Each record is one run of this agent's model, which reads the whole transcript."
        if to.lower() == hermes.SENDS_NONE:
            return (f"The record of each meeting is written a few minutes after its end, {since}, "
                    f"and sent to nobody. `{self.again} --deliver TARGET` names a place, and {off}"
                    f"{costs}")
        alone = ", and to no other place" if sure else ""
        return (f"The record of each meeting is sent to {described(to, self.listed)} a few minutes "
                f"after its end{alone}, {since}. {off}{costs}")


NO_ORIGIN = ("A job of JobOS is made in no chat, and for `origin` Hermes then chooses a place by "
             "itself. Name the place, such as")
ORIGIN = f"{NO_ORIGIN} telegram, telegram:123456 or inbox."
"""Why `origin` is refused, also within a list."""


def somebody_there() -> Terminal | None:
    """The person who can be asked, None where nobody can: a question goes where the output goes,
    and that has to be a terminal too."""
    from jobos import setup         # which imports `hermes`

    terminal = setup.Terminal()
    return terminal if terminal.interactive() and sys.stdout.isatty() else None
