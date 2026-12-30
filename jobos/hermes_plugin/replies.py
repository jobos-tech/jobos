"""The replies that an agent writes by itself: a thread that asks the JobOS server for the
conversation that is due for a look, and has Hermes run one job for it at once.

Somebody has asked the person something in a work chat. When that is due for a look, how often one
is tried and how many there are in a day is the server's to say (`jobos/server/looks.py`). Nothing
of that rule is here. The run reads the conversation, looks up what a reply rests on, and stores
what comes of it, as the skill `jobos:reply` says. It sends nothing to anybody: the person reads
the reply, changes it, and sends it.

The thread is one as `following` has it, beside the one for the records of meetings, so that neither
waits for the other. It asks for nothing until the setting `replies` holds a value that means on
(`is_on`), and while no scheduler of Hermes looks at the jobs of this agent.
"""

from __future__ import annotations

import contextlib
import json
import logging

from . import following, tasks, tools

log = logging.getLogger(__name__)

HERE = "here"
"""The value of the setting `replies` with which the agent writes them, and no message about one
goes to a messenger."""

NAMED = "jobos-reply-{}"
"""The name of the job of a look. The tools read the number of the look from it (`tasks.LOOK`), and
what a run may store hangs on that."""

ASKED = ("Look {look} of the job {job} is yours. Do it as the skill above says. If no skill stands "
         "above these words, or you have no tool whose name begins with `jobos_`, do nothing and "
         "answer with the one word Done.")
"""What a run is asked. It has no word of a colleague: Hermes keeps the prompt of a job in a file
and prints it, and makes no job of one that reads like an attack, so with such a word somebody could
stop the look at his own message."""

NOWHERE = "local"
"""Where the answer of a run goes: into a file in the agent's home. What the person is to read is
what the run has stored, and no text of a model about it."""

KEPT = 5
"""How many of its finished jobs the plugin leaves in the list of the person's jobs. Hermes keeps
one for seven days, and there can be twenty in a day."""


def is_on(setting: object) -> bool:
    """Whether a value of the setting `replies` has the agent write them: one that turns the records
    on, or `here`."""
    return following.is_on(setting) or setting == HERE


def finished(home) -> list[str]:
    """The identifiers of the jobs of looks that are over, in the agent with this home, the oldest
    first. One that the person has paused is not over, and neither is one that a run has claimed."""
    over = [job for job in following.made(home, tasks.SKILLS)
            if job.get("id") and job.get("state") in ("completed", "error")
            and not job.get("run_claim") and not job.get("fire_claim")]
    return [job["id"] for job in sorted(over, key=lambda job: str(job.get("created_at")))]


class Replies(following.Looks):
    """What the thread asks for replies, one time after the other."""

    THREAD, SKILL, SKILLS = "jobos-replies", tasks.SKILL, tasks.SKILLS
    DUE = "the replies that are due"

    def once(self) -> float:
        """Ask for the look that is due, and have Hermes make a job for it, where the person wants
        replies and somebody runs the job. Gives the seconds until the next time, and never
        raises."""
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
            server = tools.Server(read)
            look = json.loads(server.to_job("looks/next", {}))["look"]
            self.warned.clear()
            if look is None:
                return following.EVERY_SECONDS
            if not self._made(server, look):
                return following.AGAIN_SECONDS
            doing = "remove its finished jobs for replies"
            self._tidy()
            return following.EVERY_SECONDS
        except Exception as error:
            return self._after(doing, error)

    def _made(self, server: tools.Server, look: int) -> bool:
        """Have Hermes make the job for a look that was handed out. Where it is not made, the look
        is given back, which counts as no try."""
        try:
            self._create(NAMED.format(look), ASKED.format(look=look, job=server.job), NOWHERE)
            return True
        except Exception as error:
            log.warning("%s", following._failed("make the job for a reply", error))
            with contextlib.suppress(tools.Failed):     # the try then ends by its time
                server.to_job("looks/next", {"not_made": look})
            return False

    def _tidy(self) -> None:
        """Remove its own finished jobs but for the newest."""
        for job in finished(following.HOME)[:-KEPT]:
            with contextlib.suppress(LookupError):      # somebody has removed it meanwhile
                self.cron.remove(job)
