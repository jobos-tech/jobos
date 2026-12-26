"""The daily pass: one cron job of the agent, kept in line with the setting `evening`.

Once a day, at the time the person set, the agent makes the records of the job's meetings
and then the record of the day. Which meetings get a record, and how each record is written,
is said in the skill that the plugin ships, `skills/evening/SKILL.md`. This module registers
that skill and, each time Hermes loads the plugin, brings one cron job of Hermes in line
with the setting: the job is made, given another time, paused or resumed, and where nothing
differs nothing is written. More than one job of the name is brought back to one.

A run ends with a message for the person, and Hermes sends it where the job has a delivery.
The setting `deliver` names one. Where it is empty the job keeps what it has: a person can
have named a delivery with Hermes's own command.

The plugin makes the job, and not `jobos hermes install`, because a plugin can say which
toolsets a job has. This job has the plugin's own and no other: a session that reads what
other people said in meetings has no terminal and no files, and none of the tools that the
person's MCP servers bring. A job that an earlier version of this module made has those too,
and Hermes gives a plugin no call that changes a job's toolsets, so such a job is made anew.

Nothing here keeps the plugin's tools from being registered. Whatever fails ends in one
warning that says what could not be done.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

log = logging.getLogger(__name__)

NAME = "jobos-evening"
"""The name of the cron job. Hermes keeps the jobs of a plugin apart by their names."""

SKILL = "evening"
"""The skill's name as the plugin registers it. Hermes puts the plugin's name before it."""

SKILLS = ("jobos:evening",)
"""The skills of the job. A run gets their whole text at the top of its prompt."""

NO_MCP = "no_mcp"
"""The word among a job's toolsets that keeps the tools of MCP servers out. Hermes gives a job
whose toolsets name no such server those of every one that the person has switched on."""

TOOLSETS = ("jobos", NO_MCP)
"""The toolsets of the job: the plugin's own."""

PROMPT = ("Make the records of this job as the skill above says: the records of the "
          "meetings first, and then the record of the day.")
"""What a run of the job is asked. The steps are the skill's, which a run is given before
these words, so nothing here says how a skill is read, or which meetings get a record."""

PAUSED = ("JobOS turned the daily pass off, because the setting `evening` of its plugin is "
          "empty. Turn it on with: jobos hermes install JOB --evening HH:MM")
"""The reason this plugin pauses the job with. A job that is paused with any other reason,
or with none, was paused by the person and stays paused."""


def schedule(setting: object) -> str | None:
    """The cron schedule for a time of day that is written `HH:MM`, and None for anything
    else. The command that writes a setting turns `off`, `no`, `none` and `1830` into values
    that are no text, so only a text of exactly this form is a time, and the empty text is
    how "off" is written.

    The minute and the hour are written as plain numbers, `5 7 * * *` for `07:05`: that is
    what a schedule looks like after a scheduler has read it, and the job's schedule is
    compared with this text at every start."""
    if not isinstance(setting, str):
        return None
    time = re.fullmatch(r"([01][0-9]|2[0-3]):([0-5][0-9])", setting)
    return f"{int(time[2])} {int(time[1])} * * *" if time else None


def has_more_tools(job: dict) -> bool:
    """Whether the job was made without `NO_MCP`, as an earlier version of this module made it.

    Hermes gives a plugin its jobs without their toolsets. It keeps them all in the file
    `cron/jobs.json` of the agent's home, and the answers of a job in `cron/output/ID`, which is
    the `output_dir` of the job. Where that file does not tell, the answer is no, and the job
    stays as it is."""
    try:
        kept = Path(job["output_dir"]).parents[1] / "jobs.json"
        [stored] = [each for each in json.loads(kept.read_text(encoding="utf-8-sig"))["jobs"]
                    if each["id"] == job["id"]]
        return NO_MCP not in (stored["enabled_toolsets"] or ())
    except (OSError, LookupError, TypeError, ValueError):
        return False


def is_between_runs(job: dict) -> bool:
    """Whether no run of the job is due or under way. Hermes ends the run of a job that is
    removed, and that day would have no record.

    Hermes moves `next_run_at` on before it starts a run, and writes `last_run_at` when the run
    has ended. So the run of the day before `next_run_at` is over where `last_run_at` is later
    than that. `current_cron_execution` does not tell it: Hermes loads the plugin for a run
    before it says that one is executing. A job that is paused is between no runs, and one that
    has not run yet cannot be told from one that runs for the first time."""
    try:
        last, following = (datetime.fromisoformat(job[key])
                           for key in ("last_run_at", "next_run_at"))
        return (job["state"] == "scheduled" and following - timedelta(days=1) < last
                and datetime.now(timezone.utc) < following)
    except (LookupError, TypeError, ValueError):
        return False


def arrange(ctx) -> None:
    """Bring the cron job in line with the setting, and register the skill. Never raises.

    A pass that is off is paused before the skill is registered, so that it is off whatever
    comes of the skill. A job is made only after the skill is registered: a job without its
    skill would run a prompt that points at nothing. Where Hermes holds more than one job
    of the pass's name, a time brings them back to one before that one is brought in line.
    """
    doing = "tell whether a scheduled run is executing"
    try:
        run = getattr(ctx, "current_cron_execution", None)
        wanted = None
        # Hermes loads the plugins again for every run of a job. Inside a run the job is
        # left as it is, since making one is refused there, and the skill alone is
        # registered: the run is given it by its name.
        if run is None or run() is None:
            doing = "read the setting `evening`"
            setting = ctx.get_config("evening", default="")
            wanted = schedule(setting)
            if wanted is None:
                if setting != "":
                    log.warning("The setting `evening` of the JobOS plugin is %r, which is "
                                "not a time of day such as 18:30, so the daily pass is off. "
                                "Set it with: jobos hermes install JOB --evening HH:MM",
                                setting)
                doing = f"pause the cron job {NAME}"
                for job in ctx.cron.list_jobs():
                    if job["name"] == NAME and job["state"] != "paused":
                        ctx.cron.pause(job["id"], reason=PAUSED)
        doing = "register the skill jobos:evening"
        ctx.register_skill(SKILL, Path(__file__).parent / "skills" / SKILL / "SKILL.md")
        if wanted is None:          # a run of a job, or a pass that is off
            return
        doing = "read the setting `deliver`"
        # As text and without spaces around it, which is how Hermes keeps a delivery. Any
        # other value would differ from the job's at every load.
        deliver = str(ctx.get_config("deliver", default="") or "").strip()
        doing = f"make the cron job {NAME}"
        # Two processes of Hermes that load the plugin for the first time at the same moment
        # can each find no job and each make one. Hermes then refuses to choose among jobs
        # of one name, and each of them runs the pass. Hermes gives a plugin only the jobs
        # that the plugin made, so every job of the name is the pass's own: all but the
        # first are removed.
        named = [job for job in ctx.cron.list_jobs() if job["name"] == NAME]
        if len(named) > 1:
            doing = f"remove {len(named) - 1} of the {len(named)} cron jobs {NAME}"
            for job in named[1:]:
                ctx.cron.remove(job["id"])
            log.warning("The JobOS plugin found %d cron jobs named %s and removed %d of "
                        "them, so that the daily pass runs once a day.",
                        len(named), NAME, len(named) - 1)
            doing = f"make the cron job {NAME}"
        anew = bool(named) and has_more_tools(named[0]) and is_between_runs(named[0])
        if anew:
            deliver = deliver or named[0]["deliver"]
            doing = f"make the cron job {NAME} anew"
            ctx.cron.remove(named[0]["id"])
            doing = f"make the cron job {NAME}"
        # This gives the job there is unchanged, also where its schedule is another.
        job = ctx.cron.ensure_named(NAME, wanted, PROMPT, deliver=deliver or None,
                                    skills=SKILLS, enabled_toolsets=TOOLSETS)
        if anew:
            log.warning("The JobOS plugin made the cron job %s anew, because Hermes gave the "
                        "earlier one the tools of every MCP server as well. The answers that "
                        "Hermes had saved of its runs are gone.", NAME)
        differs: dict = {}
        if job["schedule"] != wanted:
            differs["schedule"] = wanted
        if job["prompt"] != PROMPT:
            differs["prompt"] = PROMPT
        if list(job["skills"]) != list(SKILLS):
            differs["skills"] = SKILLS
        if deliver and job["deliver"] != deliver:
            differs["deliver"] = deliver
        if differs:
            told = ["delivery" if key == "deliver" else key for key in differs]
            doing = f"give the cron job {NAME} its {' and its '.join(told)}"
            ctx.cron.update(job["id"], **differs)
        if job["state"] == "paused" and job["paused_reason"] == PAUSED:
            doing = f"resume the cron job {NAME}"
            ctx.cron.resume(job["id"])
    except Exception as error:      # the tools are registered whatever happens here
        log.warning("The JobOS plugin could not %s (%s: %s). Its tools work all the same.",
                    doing, type(error).__name__, error)
