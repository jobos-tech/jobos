"""The replies that an agent drafts by itself, where an agent is set up: whether it does, and where
the person reads that one is ready.

A reply begins with a look of the agent's model at a work chat, and the message about it has the
words of a colleague. So the person switches the replies on, and nothing else does. That is
`--replies` of `jobos hermes install`, or the answer to the question of `jobos.replies_place`, which
is not asked yet. A chat that is named there is written to the setting `replies_to`, and JobOS sends
each reply to it. The setting `deliver` stays as it is: the records of meetings go by that one, and
often to a chat that others read too. With `on` and no chat the replies go by it as well. With
`here` the computer that reads the chats says that one is ready, and with `bot` JobOS's own bot in
Telegram, whatever these two name.

`on` sends nothing where the setting that has the place names no messenger, and the plugin does what
it does with `here` then, without a word. So both commands say it, the one that sets it and `jobos
hermes status`. Whoever has never set the replies is told nothing of them.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from jobos import hermes, hermes_plugin, hermes_records, replies_place
from jobos.hermes import by_hand

if TYPE_CHECKING:
    from jobos.setup import Terminal

following, plugin = hermes_plugin.following, hermes_plugin.replies

WORDS = ("on", "here", "bot", "off")
"""What `--replies` takes beside a place."""

NO_WORDS = hermes.NOT_OFF | {"yes", "true", "1"}
"""What a person can write in the place of a word. Hermes keeps most of them as a switch or as
nothing, and none is a messenger."""

DRAFTS = "Your agent drafts a reply a few minutes after somebody asks you something in a work chat"

NOT_READ = ("JobOS has read none of your work chats yet, and only what it reads there gets a "
            "reply. `jobos client reader on` begins that, on the computer where you use them.")

NO_BOT = ("No message about it is sent, because this job has no bot in Telegram, its switch for "
          "replies is off, or it reaches nobody who may see one. ")

YOURSELF = "and send it yourself: JobOS sends nothing to a colleague."
"""What stands behind every place at which the person reads a reply."""


def off(again: str, since: str = "") -> str:
    """That no reply is drafted, and what has them come. `since` says from when on."""
    when = f", {since}" if since else ""
    return (f"No reply to a colleague is drafted{when}. `{again} --replies TARGET` has each sent "
            "to you.")


def given(option: str) -> tuple[str, str | None, str]:
    """What `--replies` was given: the word that is kept, the place where it names one, and why it
    is not taken, which is empty where it is. A place turns the replies on."""
    word, names = option.lower(), option.lower().split(",")
    if word in WORDS:
        return word, None, ""
    takes = "--replies takes the word on, here, bot or off, or the chat of a messenger"
    if option.split() != [option]:
        return "", None, (f"{takes} in one word without spaces, such as telegram or "
                          f"telegram:123456. It was given {option!r}.")
    if NO_WORDS.union(WORDS).intersection(names):
        return "", None, f"{takes}, such as telegram:123456, and not {option!r}."
    if "origin" in names:
        return "", None, (f"--replies does not take `origin`. {hermes_records.NO_ORIGIN} telegram "
                          "or telegram:123456.")
    for name in names:
        if name.partition(":")[0] in plugin.NO_PLACES:
            return "", None, (f"{takes}, and `{name}` is none. With `here` the computer that reads "
                              "your chats says that a reply is ready.")
    return "on", option, ""


def where(settings: dict, listed: dict[str, list[dict]] | None, again: str,
          bot: bool = False) -> str:
    """Where the person reads that a reply is ready, by the settings of an agent that drafts them,
    and which of these has the place. `listed` are the chats that Hermes lists, where it was
    asked, and `bot` says that JobOS's own bot can tell of a reply. It does where the person wants
    a message and these name no place for it, and not with `here`."""
    held = plugin.held(settings)
    if places := plugin.places(settings):
        to = " and ".join(hermes_records.described(place, listed) for place in places)
        return f"You get it at {to}, by the setting `{held}`, with what it rests on, {YOURSELF}"
    if bot and settings["replies"] != plugin.HERE:
        return f"You get it from the bot of this job in Telegram, with what it rests on, {YOURSELF}"
    why, place = "", settings[held]
    if settings["replies"] == plugin.BOT:
        why = NO_BOT
    elif settings["replies"] != plugin.HERE:
        holds = f"`{hermes_records.plain(place)}`, which is no messenger" if place else "empty"
        why = (f"No message about it is sent, because the setting `{held}` is {holds}: "
               f"`{again} --replies TARGET` names one. ")
    return (f"{why}The computer that reads your chats says that it is ready, without its words. "
            f"You read it on the page of JobOS under Tasks, {YOURSELF}")


class Replies:
    """What `jobos hermes install` does about the replies of one agent, beside the records of its
    `meetings`. `replies` and `to` are the word and the place that the option was given, None where
    it was not, `looks` how many looks the job has a day, `is_read` whether a reader has delivered
    anything of its chats, and `bot` whether JobOS's bot would tell of a reply."""

    def __init__(self, meetings: hermes_records.Meetings, job: str, replies: str | None,
                 to: str | None, looks: int, is_read: bool, bot: bool = False):
        self.meetings, self.job, self.replies, self.to = meetings, job, replies, to
        self.looks, self.is_read, self.bot = looks, is_read, bot
        self.was_asked = False      # whether the person has read what the replies cost

    def settle(self, terminal: Terminal | None) -> str:
        """Decide what is written, once the records are settled. The person at `terminal` is asked
        where the question is offered and they have not answered it. Returns why the place is
        refused, and the empty text where it is not."""
        if self.replies is None:
            answer = replies_place.answer(self.meetings.asked, self.job, terminal,
                                          self.meetings.now("deliver"))
            if answer is not None:
                self.was_asked = True
                self.replies, place = answer
                self.to = place or None
            return ""
        settings, before = self._set(), ""
        held, places = plugin.held(settings), plugin.places(settings)
        # One that `--deliver` was given has been held against what Hermes lists already.
        if not places or held == "deliver" and self.meetings.deliver is not None:
            return ""
        if self.to is None:
            before = (f"The setting `{held}` names that place from before, and "
                      f"`{self.meetings.again} --replies TARGET` names another.")
        return self.meetings.refusal(",".join(places), "a reply would not arrive there", before,
                                     "`here` and `off`")

    def values(self) -> dict[str, str]:
        """The settings that are written, in this order: the plugin reads them while they are, and
        no reply is to go to an earlier place."""
        return {key: value for key, value in (("replies_to", self.to), ("replies", self.replies))
                if value is not None}

    def are_on(self) -> bool:
        """Whether replies are drafted once everything is written."""
        return plugin.is_on(self._set()["replies"])

    def _set(self) -> dict:
        """The three settings as they are once everything is written."""
        had = self.meetings.had
        return {"replies": had.get("replies"), "replies_to": had.get("replies_to"),
                "deliver": self.meetings.now("deliver"), **self.values()}

    def said(self, since: str, home: Path) -> list[str]:
        """What there is to say of the replies once everything is written, as lines. `since` says
        from when on a gateway goes by it. Of what the command left alone nothing is said, but for
        replies that nobody can draft."""
        made, settings = self.meetings, self._set()
        if not self.are_on():
            return [] if self.replies is None else [off(made.again, since)]
        lines, places = [], plugin.places(settings)
        beside = following.is_on(made.now("records"))
        changed = self.replies is not None or (
            made.deliver is not None and following.is_on(settings["replies"])
            and plugin.held(settings) == "deliver")
        if changed:
            listed = made.known() if places else None
            lines.append(f"{DRAFTS}, {since}. {where(settings, listed, made.again, self.bot)} "
                         f"`{made.again} --replies off` ends it.{self._costs()}")
            if places:
                lines += hermes_records.unchecked(",".join(places), listed)
            if not self.is_read:
                lines.append(NOT_READ)
        # Of the gateway the records say the same where they are on.
        if not following.has_scheduler(home):
            if not beside:
                lines.append(hermes_records.no_gateway(False, False, True))
        elif changed and not (beside and made.values()):
            lines.append("Replies are drafted only while Hermes's gateway runs: "
                         f"`{by_hand(made.profile, 'cron status')}` says whether it does.")
        return lines

    def _costs(self) -> str:
        """What the replies cost, for a person who was not asked. The sum is that of a day with the
        looks that a job has at first."""
        if self.was_asked:
            return ""
        price = f" {replies_place.COSTS}" if self.looks == replies_place.LOOKS else ""
        return (" A look at a chat is one run of this agent's model, and one that fails is tried a "
                f"second time. There are {self.looks} looks a day at the most.{price}")
