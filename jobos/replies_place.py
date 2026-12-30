"""The one question of the setup about the replies that an agent drafts: where the person wants to
read them.

A drafted reply needs a reader of the person's chats, which `jobos client reader on` switches on,
and an agent with the recordings, which `jobos hermes install` sets up. Whichever of the two comes
second asks (`answer`), at a terminal, and once. Nothing is drafted before the person has chosen a
place: Enter and the end of the input are a no.
"""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING, Callable
from urllib.parse import urlsplit

from jobos.server import job_settings

if TYPE_CHECKING:
    from jobos import hermes, paths
    from jobos.client.pairing import Pairing
    from jobos.setup import Terminal

OFFERED = False
"""Whether the question is asked. Until then neither command prints a word about replies."""

LOOKS = job_settings.LOOKS
"""How often a day an agent looks at the messages of a job, unless its settings say otherwise."""

COSTS = "With a key, a full day costs 50 cents to 1.10 dollars with a usual model."
"""For a day of 18 looks: ten replies, two of them written again after a word of the person, one
message that needs something first, one that asks for something to be done, and four that need no
reply. In a trial with OpenAI's `gpt-6.2-sol` and short chats a reply took 2.9 cents and a look that
found none to be needed 2.2, which makes 49 cents. The other end is reckoned for long chats and the
prices of a dearer model. Such a day reads 2.56 million characters, 0.7 million of them for the
first time and the others from the provider's cache, and writes 46,000. With 3.6 characters to a
token that is 1.08 dollars, at 0.30 dollars for a million tokens from the cache, 3.75 for as many
written to it and 15 answered."""

PLATFORMS = {"whatsapp": "WhatsApp", "whatsapp_cloud": "WhatsApp"}
"""The platforms whose name is not the word that Hermes has for them, with a capital."""


def ask(job: str, model: str, places: list[str], first: str,
        say: Callable[[str], None] = print, read: Callable[[], str] = input) -> tuple[str, str]:
    """Ask where the person wants to read the replies for the job with the short name `job`. Returns
    `("here", "")` for the computer that reads their chats, `("on", PLACE)` for a place of the
    agent, or `("off", "")` for no replies.

    `model` names the provider and the model that answer for the agent, as `hermes_records.model`
    does. `places` are the person's chats with the agent, as Hermes's `send` takes them. `first` is
    the place to which the records of meetings go, or the empty text, and stands before the others.
    `say` is given a whole paragraph at a time, and breaks it where the terminal ends
    (`setup.Terminal.say`).
    """
    provider, _, name = model.partition(", ")
    whom = f"{provider} ({name})" if name else model or "the provider that Hermes is set up with"
    lines = [("here", "", "on the computer that reads your chats: a notice without the words, and "
                          "the page")]
    for place in dict.fromkeys(filter(None, [first, *places])):
        platform = place.partition(":")[0].lower()
        what = "your chat with the agent" if place in places else "where the records of meetings go"
        lines.append(("on", place, f"{place}, {what}. The question and the reply go through "
                                   f"{PLATFORMS.get(platform, platform.capitalize())}"))
    lines.append(("off", "", "nowhere. No replies are drafted"))
    for paragraph in (
            "Your agent can draft the replies that you owe in your work chats.",
            "A few minutes after somebody asks you something, a reply is ready, with what it rests "
            "on. You read it, change it, and send it yourself. JobOS sends nothing.",
            "For this your agent reads what is asked of you, what was said around it, and what it "
            f"finds in the recordings of {job}. All that goes to {whom}, as in your chats with "
            f"it. It looks {LOOKS} times a day at the most. {COSTS} On a plan it counts on the "
            "plan's limit."):
        say(paragraph)
        say("")
    say("Where do you want to read it? Take a place that nobody else reads.")
    for number, (_, _, line) in enumerate(lines, 1):
        say(f"  {number}  {line}")
    while True:
        say(f"Your choice [{len(lines)}]:")
        try:
            typed = read().strip() or str(len(lines))
        except EOFError:
            return "off", ""
        if typed.isascii() and typed.isdigit() and 1 <= int(typed) <= len(lines):
            return lines[int(typed) - 1][:2]
        say(f"Type a number from 1 to {len(lines)}, or press Enter for {len(lines)}.")


def answer(agent: hermes.Hermes, job: str, terminal: Terminal | None,
           deliver: object = None) -> tuple[str, str] | None:
    """What the person at `terminal` answers for this agent, as `ask` gives it. None where nobody is
    asked, which is no answer: the question is not offered (`OFFERED`), nobody is at a terminal, the
    person has answered before, or Hermes does not say whether they have. `deliver` is the place to
    which the records of meetings go once the command that asks is done, and where it is None the
    one that is set holds."""
    from jobos import hermes, hermes_records

    if not OFFERED or terminal is None:
        return None
    try:
        had = agent.setting(f"{hermes.ENTRY}.settings")
    except hermes.HermesFailed:
        return None
    had = had if isinstance(had, dict) else {}
    if had.get("replies") is not None:
        return None
    listed = hermes_records.chats(agent) or {}
    # The question has as many lines as the one about the records at the most, with the three that
    # are no chat of this list.
    places = [f"{platform}:{one['id']}" for platform, found in listed.items() for one in found
              if one["type"] in hermes_records.DIRECT][:hermes_records.LINES - 3]
    first = hermes_records.following.place(had.get("deliver") if deliver is None else deliver)
    # A message goes to one chat of a messenger. The other deliveries of Hermes are none.
    if ("," in first or first.partition(":")[0].lower() not in listed
            or hermes_records.held_against(first, listed)[0]):
        first = ""
    return ask(job, hermes_records.model(agent), places, first, terminal.say)


def offer(dirs: paths.Dirs, known: Pairing) -> None:
    """What `jobos client reader on` does about the replies, for the job that this computer is
    paired for. Where an agent of the job is on this computer, the person is asked, and `jobos
    hermes install` keeps the answer. An agent is always beside the server. So where that is another
    computer, one line names the command for it."""
    from jobos import hermes, hermes_records
    from jobos.server.run import reaches_only_this_computer

    if not OFFERED:
        return
    job, command = str(known.job.get("slug")), hermes.program()
    profiles = [one["profile"] for one in hermes.known_agents(dirs) if one["job"] == job]
    if not profiles and not reaches_only_this_computer(known.server):
        print(f"Your agent can draft the replies. On {urlsplit(known.server).hostname}: "
              f"`jobos hermes install {job}`.")
    if not profiles or command is None:
        return
    try:
        found = answer(hermes.Hermes(command, profiles[-1]), job, hermes_records.somebody_there())
    except KeyboardInterrupt:
        print()         # below the sign that the terminal wrote for the Ctrl-C
        return
    if found is not None:
        replies, place = found
        hermes._install(argparse.Namespace(job=job, profile=profiles[-1],
                                           replies=place or replies))
