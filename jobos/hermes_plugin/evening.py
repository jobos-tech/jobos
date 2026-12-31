"""The daily pass: one cron job of the agent, kept in line with the setting `evening`.

Once a day, at the time the person set, the agent makes the records of the job's meetings, gives
the work of the day its names where the person has turned that on, and then makes the record of
the day. Which meetings get a record, and how each record is written, is said in the skill that
the plugin ships, `skills/evening/SKILL.md`. This module registers
that skill and, each time Hermes loads the plugin, brings one cron job of Hermes in line
with the settings: the job is made, given another time or prompt, paused or resumed, and where
nothing differs nothing is written. More than one job of the name is brought back to one.

Hermes gives up a plugin whose `register` is not back within `plugins.load_timeout_seconds`,
which is ten by default. Its gateway waits for that load while it reads its own settings, and
holds a lock meanwhile that every call about cron jobs takes as well. A plugin that asks for its
jobs in `register` waits there until it is given up, and that gateway has none of its tools. So
`register` waits for nothing: it registers the skill, and starts a thread, `jobos-evening`, that
brings the job in line. The thread can wait until the load is over, and nothing waits for it.

A run ends with a message for the person, and Hermes sends it where the job has a delivery.
The setting `deliver` names one. Where it is empty the job keeps what it has: a person can
have named a delivery with Hermes's own command.

What a pass reads goes to the provider of the agent's model, also what stood on the recorded
screens. The setting `evening_screens` keeps the screens from the pass and leaves them to the
chats: the tools for them then refuse in a run of the job (`refusal`). To ask the model to leave
them alone would not be enough, since a sentence in a meeting can ask it for the opposite.

The plugin makes the job, and not `jobos hermes install`, because a plugin can say which
toolsets a job has. This job has the plugin's own and no other: a session that reads what
other people said in meetings has no terminal and no files, and none of the tools that the
person's MCP servers bring. A job that an earlier version of this module made has those too,
and Hermes gives a plugin no call that changes a job's toolsets, so such a job is made anew.

Nothing here keeps the plugin's tools from being registered. Whatever fails ends in one
warning that says what could not be done.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import threading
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
"""The toolsets of the job: the plugin's own. None of these tools hands work on to another agent.
Hermes tells such a one of no run, and `refusal` would take it for a chat."""

ASKED = ("Make the records of this job as the skill above says: the records of the meetings first, "
         "then the names of the day's work, and then the record of the day.")
NO_SKILL = ("If no skill stands above these words, the JobOS plugin was not loaded for this run: "
            "make no record, invent nothing, and answer with this alone: JobOS made no records in "
            "this run, because its plugin was not loaded in Hermes. Start Hermes's gateway again. "
            "If this message comes again, run `hermes plugins enable jobos`, or take the daily "
            "pass away with `jobos hermes remove`.")
PROMPT = f"{ASKED} {NO_SKILL}"
"""What a run of the job is asked. The steps are the skill's, which a run is given before
these words, so nothing here says how a skill is read, or which meetings get a record.

They are all that a run has for which Hermes did not load the plugin, since Hermes skips a
skill that it does not find and runs the job without it. So they say what such a run answers.
They go by the skill and name no tool: a run that has the tools need not see them listed. And
they name no command that restarts the gateway, because Hermes makes no job whose prompt
holds one."""

PROMPT_WITHOUT = (f"{ASKED} This pass does not ask what stood on the screens, and so it gives no "
                  f"names: the person has it work without them. {NO_SKILL}")
"""What a run is asked that works without the screens. This spares it a question that would be
refused. It is `refusal` that keeps the screens from the run, and no sentence here."""

WITHOUT = "without"
"""What the setting `evening_screens` holds where the pass works without the screens. It is this
word because `hermes config set` keeps `off`, `no` and `false` as a switch, `0` as a number, and
`none` and `null` as nothing. The empty text, which is there where nobody has said anything, gives
the pass the screens. Any other value counts as this word, with a warning: a setting that somebody
changed by hand to keep the screens out does not give them back by a slip of the pen."""

PAUSED = ("JobOS turned the daily pass off, because the setting `evening` of its plugin is "
          "empty. Turn it on with: jobos hermes install JOB --evening HH:MM")
"""The reason this plugin pauses the job with. A job that is paused with any other reason,
or with none, was paused by the person and stays paused."""

SCREENS = ("jobos_activity", "jobos_search", "jobos_screen", "jobos_work", "jobos_name_work",
           "jobos_tasks", "jobos_settle", "jobos_outcome")
"""The tools that give an agent something of a recorded screen, its words or its picture. Every
tool that does has to stand here, which a test holds to the source of the plugin. The last three
are for the messages of the person's chats. The reply to one can rest on a passage of a screen, and
whoever keeps the screens from the pass does not expect the words of the chats to go to the agent's
provider there either. The refusal of a quote has words of the place in which it was looked for."""

REFUSED = ("The daily pass of this agent is set to work without the screens, so this tool does not "
           "answer in it. Write the record of the day from the times of the recordings, which "
           "jobos_timeline gives, and from the meetings. Leave this out of your message for the "
           "person: it is their own setting and no fault. `jobos hermes install JOB "
           "--evening-screens on` gives the pass the screens back.")
"""What these tools answer in a run of the daily pass that works without the screens."""

NOT_TOLD = ("Hermes did not say whether this is a run of the daily pass ({why}), and that pass is "
            "set to work without the screens, so this tool does not answer. In the daily pass, "
            "write the record of the day from the times of the recordings, which jobos_timeline "
            "gives, and from the meetings. In a chat, tell the person this. `jobos hermes install "
            "JOB --evening-screens on` gives the pass the screens back, and this tool then answers "
            "everywhere.")
"""What they answer where it cannot be told whether the pass is asking. In a chat the person has to
learn why, so it does not ask the model to keep it to itself."""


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


def refusal(ctx, setting: object) -> str | None:
    """Why a tool of `SCREENS` does not answer this call, and None where it does. `setting` is what
    `evening_screens` holds. The empty text gives the pass the screens, and nothing is asked then.
    Every other value keeps them out.

    Which job is running is Hermes's own word, asked at each call. Hermes binds it to the context
    of a run before it makes the agent of the run, and calls a tool in a copy of that context, on
    whichever thread. So it is there for every call of a run, although it is not yet while Hermes
    loads the plugin for that run (`is_between_runs`), and nothing that a model writes or reads can
    change it. A call of which Hermes does not say whose it is can be the pass's, and is refused.
    """
    if setting == "":
        return None
    try:
        run = ctx.current_cron_execution()
        name = None if run is None else run.job_name
    except Exception as error:      # also a Hermes that has no such call
        return NOT_TOLD.format(why=f"{type(error).__name__}: {error}")
    if run is not None and not (isinstance(name, str) and name):
        return NOT_TOLD.format(why=f"it named the job {name!r}")
    return REFUSED if name == NAME else None


def arrange(ctx) -> None:
    """Register the skill, and start the thread that brings the cron job in line. This is what
    `register` does for the daily pass. It waits for nothing and never raises.

    The skill cannot wait for the thread: a run of the job is given it by its name right after
    the load. The thread runs in a copy of the context that `register` is called in, because
    Hermes keeps there which agent's home it works for, and a thread that a plugin starts does
    not have that by itself.

    The thread does its work once, and the next load is the next attempt. It keeps no process
    alive. One that ends before the thread is done leaves the job as it was until the next
    load, and one that ends between the removal of an earlier version's job and the making of
    the new one leaves none until the next load, which makes it.
    """
    skilled = False
    try:
        ctx.register_skill(SKILL, Path(__file__).parent / "skills" / SKILL / "SKILL.md")
        skilled = True
    except Exception as error:
        could_not("register the skill jobos:evening", error)
    try:
        threading.Thread(target=contextvars.copy_context().run, args=(bring_in_line, ctx, skilled),
                         name=NAME, daemon=True).start()
    except Exception as error:
        could_not(f"start the thread that brings the cron job {NAME} in line", error)


def could_not(do: str, error: Exception) -> None:
    """The warning in which everything ends that fails here."""
    log.warning("The JobOS plugin could not %s (%s: %s). Its tools work all the same.",
                do, type(error).__name__, error)


def bring_in_line(ctx, skilled: bool) -> None:
    """Bring the cron job in line with the setting. This is the work of the thread, and every
    call about cron jobs is made here. Never raises.

    `skilled` says whether the skill is registered. A pass that is off is paused whatever came
    of the skill. A job is made only with it: a job without its skill would run a prompt that
    points at nothing. Where Hermes holds more than one job of the pass's name, a time brings
    them back to one before that one is brought in line.
    """
    doing = "tell whether a scheduled run is executing"
    try:
        run = getattr(ctx, "current_cron_execution", None)
        wanted = None
        # Hermes loads the plugins again for every run of a job. Inside a run the job is
        # left as it is, since making one is refused there.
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
        if wanted is None or not skilled:   # a run of a job, a pass that is off, or no skill
            return
        doing = "read the setting `deliver`"
        # As text and without spaces around it, which is how Hermes keeps a delivery. Any
        # other value would differ from the job's at every load.
        deliver = str(ctx.get_config("deliver", default="") or "").strip()
        doing = "read the setting `evening_screens`"
        screens = ctx.get_config("evening_screens", default="")
        if screens not in ("", WITHOUT):
            log.warning("The setting `evening_screens` of the JobOS plugin is %r, which is neither "
                        "empty nor `%s`, so the daily pass works without the screens. Set it with: "
                        "jobos hermes install JOB --evening-screens off, or with on for a pass "
                        "that reads them.", screens, WITHOUT)
        prompt = PROMPT if screens == "" else PROMPT_WITHOUT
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
        job = ctx.cron.ensure_named(NAME, wanted, prompt, deliver=deliver or None,
                                    skills=SKILLS, enabled_toolsets=TOOLSETS)
        if anew:
            log.warning("The JobOS plugin made the cron job %s anew, because Hermes gave the "
                        "earlier one the tools of every MCP server as well. The answers that "
                        "Hermes had saved of its runs are gone.", NAME)
        differs: dict = {}
        if job["schedule"] != wanted:
            differs["schedule"] = wanted
        if job["prompt"] != prompt:
            differs["prompt"] = prompt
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
        could_not(doing, error)
