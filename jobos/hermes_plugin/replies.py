"""The replies that an agent writes by itself: a thread that asks the JobOS server for the
conversation that is due for a look, and has Hermes run one job for it at once. What came of a look
the server puts into a message, and the thread has Hermes send that to the person.

Somebody has asked the person something in a work chat. When that is due for a look, how often one
is tried and how many there are in a day is the server's to say (`jobos/server/looks.py`). Nothing
of that rule is here. The run reads the conversation, looks up what a reply rests on, and stores
what comes of it, as the skill `jobos:reply` says. It sends nothing to anybody: the person reads
the reply, changes it, and sends it.

The message is the server's, written from what is stored and never by a model. `hermes send` takes
it to the place that the setting `replies_to` names, or `deliver` where that is empty. It runs as a
program of its own that is given the text on its standard input: the system shows the arguments of a
program to every user. What that program prints can hold the text, so nobody reads it.

Where neither names a messenger, or the person chose `bot`, the plugin says so, and JobOS's own bot
can tell them. Of `here` it says nothing: who chose that wants no word of a chat to go through a
messenger.

The thread is one as `following` has it, beside the one for the records of meetings, so that neither
waits for the other. It asks for nothing until the setting `replies` holds a value that means on
(`is_on`), and while no scheduler of Hermes looks at the jobs of this agent.
"""

from __future__ import annotations

import contextlib
import json
import logging
import re
import subprocess
import sys
from typing import Iterable

from . import following, tasks, tools
from .marks import FORMS, HIDES

log = logging.getLogger(__name__)

HERE = "here"
"""The value of the setting `replies` with which the agent writes them, and no message about one
goes to a messenger."""

BOT = "bot"
"""The one with which JobOS's own bot in Telegram tells of them, whatever place is named."""

NAMED = "jobos-reply-{}"
"""The name of the job of a look. The tools read the number of the look from it (`tasks.LOOK`), and
what a run may store hangs on that."""

ASKED = ("Look {look} of the job {job} is yours. Do it as the skill above says. If no skill stands "
         "above these words, or you have no tool whose name begins with `jobos_`, do nothing and "
         "answer with the one word Done.")
"""What a run is asked. It has no word of a colleague: Hermes keeps the prompt of a job in a file
and prints it, and makes no job of one that reads like an attack, so with such a word somebody could
stop the look at his own message."""

RATES = ("The person lets an agent work what colleagues ask of them. So say with each call of "
         "`jobos_settle` four more things about the task, which the tool takes although its "
         "description does not name them. `agent`: `yes` if an agent with a terminal, the files of "
         "this job and a browser could do without the person what is to be done, or find out what "
         "is missing, and else `no`. Say `no` where it takes a decision of the person, a talk or "
         "something that only they can reach, and where you are not sure. `agent_why`: the reason, "
         "in one sentence of 200 characters at the most. `urgency`: `urgent` where something is "
         "down or somebody cannot work, `high` where somebody is held up or it is due today, `low` "
         "where nobody waits for it, and else `normal`. `size`: `small` for some minutes of an "
         "agent's work, `large` for hours, and else `medium`.")
"""What a run is asked beside `ASKED` while the autopilot of the job is on (`rates` in the server's
answer). It stands here and in no description of a tool: whoever has no autopilot pays nothing for
it, and their looks have the text that they had."""

NOWHERE = "local"
"""Where the answer of a run goes: into a file in the agent's home. What the person is to read is
what the run has stored, and no text of a model about it."""

KEPT = 5
"""How many of its finished jobs the plugin leaves in the list of the person's jobs. Hermes keeps
one for seven days, and there can be twenty in a day."""

NO_PLACES = ("inbox", "local", "all", "bot-chat", "room")
"""What Hermes delivers the answer of a job to and what is no messenger, by the word before the
colon: `hermes send` sends to one messenger. Who has named one of them finds the replies on the page
of JobOS."""

SEND_SECONDS = 60
"""How long the sending of a message may take."""

BLOCKS = ("telegram", "discord", "slack", "matrix", "whatsapp", "whatsapp_cloud")
"""The messengers that show what stands between two lines of ``` as a block, sign for sign. These
are the ones whose adapter has `supports_code_blocks` in Hermes Agent 1.1.2. A trial has seen what
it sends to Telegram, and to no other. There a text is read as Markdown, so that `3*4*5` would reach
the person as 345."""

SIGN = "\u2060"
"""A word joiner. It is not seen, and it keeps what stands around it from being read as a mark."""

FENCE = re.compile(r"([`~])(?=\1\1)")
"""What would open a block or close one."""


def is_on(setting: object) -> bool:
    """Whether a value of the setting `replies` has the agent write them: one that turns the records
    on, `here` or `bot`."""
    return following.is_on(setting) or setting in (HERE, BOT)


def finished(home) -> list[str]:
    """The identifiers of the jobs of looks that are over, in the agent with this home, the oldest
    first. One that the person has paused is not over, and neither is one that a run has claimed."""
    over = [job for job in following.made(home, tasks.SKILLS)
            if job.get("id") and job.get("state") in ("completed", "error")
            and not job.get("run_claim") and not job.get("fire_claim")]
    return [job["id"] for job in sorted(over, key=lambda job: str(job.get("created_at")))]


def held(read: dict) -> str:
    """The setting that has the place of the messages about replies: `replies_to`, and where that is
    empty `deliver`, by which the records of meetings go."""
    return "deliver" if read.get("replies_to") in (None, "") else "replies_to"


def places(read: dict) -> list[str]:
    """Where a message about a reply goes by these settings, each place as `hermes send --to` takes
    it. There is none where `replies` is `here` or `bot`, and none where the setting that has the
    place (`held`) names nothing that this program knows."""
    if not following.is_on(read["replies"]):
        return []
    named = [one.strip() for one in following.place(read[held(read)]).split(",")]
    return [one for one in named if one and _messenger(one) not in NO_PLACES]


def _messenger(place: str) -> str:
    return place.partition(":")[0].strip().lower()


def handed_over(text: str, exact: Iterable[str], blocks: bool) -> str:
    """A message of the server as `hermes send` is given it, so that every word of it arrives and
    nothing in it is acted on. `exact` are the replies that stand in it, each once and as whole
    lines. Where the messenger shows `blocks`, each of them stands in one, which one tap copies on a
    telephone. One that has a block itself stays as it is."""
    framed, spans = f"\n{text}\n", []
    for reply in exact if blocks else ():
        at = framed.find(f"\n{reply}\n")
        if reply and "```" not in reply and at >= 0:
            spans.append((at, at + len(reply)))
    parts, done = [], 0
    for begin, end in sorted(spans):
        if begin >= done:
            parts += [_quiet(text[done:begin], True),
                      f"```\n{_signed(FORMS, text[begin:end])}\n```"]
            done = end
    return "".join(parts) + _quiet(text[done:], bool(parts))


def _quiet(text: str, beside_a_block: bool) -> str:
    """What stands outside of the blocks. A lone line of ``` in a colleague's words would turn the
    block of a reply inside out."""
    text = _signed(HIDES, _signed(FORMS, text))
    return _signed(FENCE, text) if beside_a_block else text


def _signed(marks: re.Pattern, text: str) -> str:
    return marks.sub(lambda mark: mark[0] + SIGN, text)


def send(profile: str, place: str, text: str) -> str | None:
    """Have the program `hermes send` take a text to a place, for the agent of this profile. Gives
    None where it did, and else in a word or two what came of it.

    The program is that of the Hermes which runs here. With `-P` it takes no module out of the
    directory in which Hermes was started. It has a session of its own and the whole text at once,
    so it goes on where the process that started it ends. systemd ends it all the same with the
    gateway that it runs as a service."""
    more = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW} \
        if sys.platform == "win32" else {"start_new_session": True}
    try:
        program = subprocess.Popen(
            [sys.executable, "-P", "-m", "hermes_cli.main", "--profile", profile, "send",
             "--to", place],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **more)
    except OSError:
        return "no start"
    try:
        program.communicate(text.encode("utf-8", "replace"), timeout=SEND_SECONDS)
    except subprocess.TimeoutExpired:
        # It could send the text later, and the server gives the message out once more.
        program.kill()
        program.communicate()
        return "no end"
    return str(program.returncode) if program.returncode else None


class Replies(following.Looks):
    """What the thread asks for replies, one time after the other."""

    THREAD, SKILL, SKILLS = "jobos-replies", tasks.SKILL, tasks.SKILLS
    DUE = "the replies that are due"

    def __init__(self, ctx, settings):
        super().__init__(ctx, settings)
        self.ctx = ctx

    def once(self) -> float:
        """Ask for the look and for the message that are due, where the person wants replies and
        somebody runs the job. Have Hermes make the job for the one and send the other. Gives the
        seconds until the next time, and never raises."""
        doing = "read its settings for the replies"
        try:
            read = self.settings()
            if not is_on(read["replies"]):
                doing = "remove the jobs for replies that have not begun"
                self._clear()
                return following.EVERY_SECONDS
            self.is_clear = False
            if not following.has_scheduler(following.HOME):
                return following.EVERY_SECONDS
            doing = f"ask for {self.DUE}"
            server, to = tools.Server(read), places(read)
            asks = {} if read["replies"] == HERE else {"tells": bool(to)}
            answer = json.loads(server.to_job("looks/next", asks))
            look, tell = answer["look"], answer["tell"]
            self.warned.clear()
            # The job first: the sending can take a minute.
            made = look is None or self._made(server, look, answer.get("rates") is True)
            if tell is not None:
                doing = "send the message about a reply"
                self._tell(server, tell, to)
            if look is not None:
                doing = "remove its finished jobs for replies"
                self._tidy()
            return following.EVERY_SECONDS if made else following.AGAIN_SECONDS
        except Exception as error:
            return self._after(doing, error)

    def _made(self, server: tools.Server, look: int, rates: bool) -> bool:
        """Have Hermes make the job for a look that was handed out, which also `rates` each task for
        the autopilot. Where it is not made, the look is given back, which counts as no try."""
        asked = ASKED.format(look=look, job=server.job)
        try:
            self._create(NAMED.format(look), f"{asked}\n\n{RATES}" if rates else asked, NOWHERE)
            return True
        except Exception as error:
            log.warning("%s", following._failed("make the job for a reply", error))
            with contextlib.suppress(tools.Failed):     # the try then ends by its time
                server.to_job("looks/next", {"not_made": look})
            return False

    def _tell(self, server: tools.Server, tell: dict, to: list[str]) -> None:
        """Have a message sent to each place, and tell the server what came of it. One that has
        reached the person at one place counts as told, or he would get it there once more."""
        ended = [self._sent(place, tell.get("pieces") or [tell]) for place in to] or ["no place"]
        said = {"told": tell["looks"]} if None in ended else \
            {"not_told": tell["looks"], "why": ended[0]}
        if tell.get("turns"):
            said["turns"] = tell["turns"]
        with contextlib.suppress(tools.Failed):     # the server then never learns of it
            server.to_job("looks/next", said)

    def _sent(self, place: str, pieces: list[dict]) -> str | None:
        """Have a message sent to one place, in the pieces into which the server has cut one that is
        longer than a messenger takes. None where all of them went, and else what came of the first
        one that did not. None goes after that one: a reply is of use whole, and the server gives
        the message out again."""
        return next(filter(None, (
            send(self.ctx.profile_name, place, handed_over(
                piece["text"], piece.get("exact") or (), _messenger(place) in BLOCKS))
            for piece in pieces)), None)

    def _tidy(self) -> None:
        """Remove its own finished jobs but for the newest."""
        for job in finished(following.HOME)[:-KEPT]:
            with contextlib.suppress(LookupError):      # somebody has removed it meanwhile
                self.cron.remove(job)
