"""What Hermes saves of the runs of this plugin's jobs, and how that goes.

Hermes writes what a run of a scheduled job was asked and what it answered into a file under
`cron/output` in the agent's home. The answer is what the agent wrote of a meeting, of a day or of a
work chat. A job that runs once is taken off Hermes's list seven days after its run, and its file
stays. Nothing says then whose it was but the file itself: at its top stands the name of the job,
and in what was asked the sentence of this plugin (`answers`). A person can give a job of his own
the same name.

The files go when JobOS is taken out of the agent (`jobos hermes remove`). They also go when
something was deleted on the JobOS server, because an answer can quote it. A thread of the kind that
`following` has asks the server for that. The records themselves are the server's, and Hermes keeps
the chat of each run until the person deletes it there.
"""

from __future__ import annotations

import contextlib
import json
import re
import time
from pathlib import Path
from typing import Iterable

from . import evening, following, replies, tasks, tools

WHERE = Path("cron", "output")
"""The directory below the agent's home. It has one for each job, named by the job's identifier,
with a file for each run."""

TOP = 1000
"""In how many characters at the beginning of a file the name of the job stands."""

AT_WORK_SECONDS = 3600
"""How long after a deletion a run can end that had read what was deleted."""


def _like(said: str) -> str:
    """The pattern of what a text can be once its names in braces are filled in."""
    return re.sub(r"\\{\w*\\}", r"\\S+", re.escape(said))


RUNS = tuple((re.compile(_like(name) + more), re.compile(_like(asked))) for name, more, asked in (
    (following.NAMED, f"(?:{following.SO_FAR})?", following.ASKED),
    (replies.NAMED, "", replies.ASKED), (evening.NAME, "", evening.ASKED)))
"""How the jobs of this plugin are named, each with what a run of it is asked."""

NAMES = re.compile(r"# Cron Job: (.+?)(?: \(FAILED\))?\n|"
                   r"# Cron job removed .*\n(?:.*\n)*?- name: (.+)\n")
"""Where a file has the name of its job: one of a run, and one that Hermes writes where it takes a
job away whose run never came to its end."""


def answers(home: Path) -> list[Path]:
    """The files of the runs of this plugin's jobs, in the agent with this home."""
    return [path for path in sorted((home / WHERE).glob("*/*.md")) if _is_ours(path)]


def _is_ours(path: Path) -> bool:
    """Whether a file is of a run of this plugin. Of a run that Hermes did not begin it does not
    say what was asked, and so the name alone decides. There is no answer in it."""
    try:
        with open(path, encoding="utf-8", errors="replace") as source:
            top = source.read(TOP)
            named = NAMES.match(top)
            asks = [asked for name, asked in RUNS
                    if named and name.fullmatch(named[1] or named[2])]
            _, begun, said = (top + source.read() if asks else "").partition("\n## Prompt\n")
    except OSError:
        return False
    return any(not begun or asked.search(said) for asked in asks)


def drop(files: Iterable[Path]) -> None:
    """Remove files, and each directory of a job in which nothing is left."""
    for path in files:
        path.unlink(missing_ok=True)
        with contextlib.suppress(OSError):      # which the system raises where something is in it
            path.parent.rmdir()


class Saved(following.Looks):
    """The looks at what was deleted. After a deletion everything goes that ended before it or up to
    `AT_WORK_SECONDS` after it, whatever stretch it was: nobody can tell what an answer was made
    from. The finished jobs go with it. A run that Hermes did not begin has read nothing, and its
    job stays, because `following` still gives its meeting back."""

    THREAD, SKILL = "jobos-saved", None
    DUE = "what was deleted"

    def __init__(self, ctx, settings):
        super().__init__(ctx, settings)
        self.looked = 0.0       # when the files were last gone through

    def once(self) -> float:
        """Ask the server what was deleted, where Hermes has saved anything, and remove what is from
        before that. Gives the seconds until the next look, and never raises."""
        doing = f"ask for {self.DUE}"
        try:
            if not (following.HOME / WHERE).is_dir():
                return tools.ASK_AGAIN_SECONDS
            listed = json.loads(tools.Server(self.settings()).about_job("deletions"))["deletions"]
            done = [one["done_at"] or time.time() for one in listed if one["removed"]]
            if done and self.looked <= (last := max(done) + AT_WORK_SECONDS):
                doing, looks = "remove what Hermes had saved of its runs", time.time()
                self._forget(last)
                self.looked = looks
            self.warned.clear()
            return tools.ASK_AGAIN_SECONDS
        except Exception as error:
            return self._after(doing, error)

    def _forget(self, last: float) -> None:
        """Remove what ended up to this moment."""
        for skills in (following.SKILLS, tasks.SKILLS):
            for job in following.finished(following.HOME, skills):
                if following.ran_at(job) <= last and job.get("last_status") != following.BLOCKED:
                    self._remove(job)
        drop(path for path in answers(following.HOME) if path.stat().st_mtime <= last)
