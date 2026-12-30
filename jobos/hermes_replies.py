"""The replies that an agent drafts by itself, where an agent is set up: whether it does, and where
the person reads that one is ready.

A reply begins with a look of the agent's model at a work chat, and the message about it has the
words of a colleague. So the person switches the replies on, and nothing else does. That is
`--replies` of `jobos hermes install`, or the answer to the question of `jobos.replies_place`, which
is not asked yet. With `on` JobOS sends each reply to the messenger that the setting `deliver`
names. With `here` the computer that reads the chats says that one is ready.

`on` sends nothing where `deliver` names no messenger, and the plugin does what it does with `here`
then, without a word. So both commands say it, the one that sets it and `jobos hermes status`.
Whoever has never set the replies is told nothing of them.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from jobos import hermes_plugin, hermes_records, replies_place
from jobos.hermes import by_hand

if TYPE_CHECKING:
    from jobos.setup import Terminal

following, plugin = hermes_plugin.following, hermes_plugin.replies

WORDS = ("on", "here", "off")
"""What `--replies` takes."""

DRAFTS = "Your agent drafts a reply a few minutes after somebody asks you something in a work chat"

NOT_READ = ("JobOS has read none of your work chats yet, and only what it reads there gets a "
            "reply. `jobos client reader on` begins that, on the computer where you use them.")


YOURSELF = "and send it yourself: JobOS sends nothing to a colleague."
"""What stands behind every place at which the person reads a reply."""


def off(again: str, since: str = "") -> str:
    """That no reply is drafted, and what has them come. `since` says from when on."""
    when = f", {since}" if since else ""
    return (f"No reply to a colleague is drafted{when}. `{again} --replies on --deliver TARGET` "
            "has each sent to you.")


def where(settings: dict, listed: dict[str, list[dict]] | None, again: str) -> str:
    """Where the person reads that a reply is ready, by the settings `replies` and `deliver` of an
    agent that drafts them. `listed` are the chats that Hermes lists, where it was asked."""
    if places := plugin.places(settings):
        to = " and ".join(hermes_records.described(place, listed) for place in places)
        return f"You get it at {to}, with what it rests on, {YOURSELF}"
    why, deliver = "", settings["deliver"]
    if settings["replies"] != plugin.HERE:
        holds = f"`{hermes_records.plain(deliver)}`, which is no messenger" if deliver else "empty"
        why = (f"No message about it is sent, because the setting `deliver` is {holds}: "
               f"`{again} --deliver TARGET` names one. ")
    return (f"{why}The computer that reads your chats says that it is ready, without its words. "
            f"You read it on the page of JobOS under Tasks, {YOURSELF}")


class Replies:
    """What `jobos hermes install` does about the replies of one agent, beside the records of its
    `meetings`, which go to the same place. `replies` is what the option was given, None where it
    was not, `looks` how many looks the job has a day, and `is_read` whether a reader has
    delivered anything of its chats."""

    def __init__(self, meetings: hermes_records.Meetings, job: str, replies: str | None,
                 looks: int, is_read: bool):
        self.meetings, self.job, self.replies = meetings, job, replies
        self.looks, self.is_read = looks, is_read
        self.was_asked = False      # whether the person has read what the replies cost

    def settle(self, terminal: Terminal | None) -> str:
        """Decide what is written, once the records are settled. The person at `terminal` is asked
        where the question is offered and they have not answered it. Returns why the place from
        before is refused, and the empty text where it is not."""
        if self.replies is None:
            answer = replies_place.answer(self.meetings.asked, self.job, terminal)
            if answer is not None:
                self.was_asked = True
                self.replies, place = answer
                self.meetings.deliver = place or self.meetings.deliver
            return ""
        before = plugin.places({"replies": self.replies,
                                "deliver": self.meetings.had.get("deliver")})
        # A place that the command was given is held against what Hermes lists already.
        if self.meetings.deliver is not None or not before:
            return ""
        return self.meetings.refusal(",".join(before), "--replies on")

    def values(self) -> dict[str, str]:
        """The setting that is written, behind the place: the plugin reads the settings while they
        are, and no reply is to go to an earlier one."""
        return {} if self.replies is None else {"replies": self.replies}

    def are_on(self) -> bool:
        """Whether replies are drafted once everything is written."""
        return plugin.is_on(self._set()["replies"])

    def _set(self) -> dict:
        return {"replies": self.meetings.had.get("replies") if self.replies is None
                else self.replies, "deliver": self.meetings.now("deliver")}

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
            made.deliver is not None and settings["replies"] != plugin.HERE)
        if changed:
            lines.append(f"{DRAFTS}, {since}. {where(settings, made.listed, made.again)} "
                         f"`{made.again} --replies off` ends it.{self._costs()}")
            if places and not beside:
                lines += hermes_records.unchecked(",".join(places), made.listed)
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
        return (f" Each look at a chat is one run of this agent's model, {self.looks} a day at the "
                f"most.{price}")
