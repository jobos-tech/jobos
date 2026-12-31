"""The JobOS plugin for Hermes Agent: tools that look into one job's recordings and keep
its notes and its statements, the section of the system prompt that tells the agent which job
it works for, the daily pass in which the agent makes the records of the job's meetings and
days, the threads that have it write the record of a meeting soon after its end and the reply to a
colleague soon after the question, the tool that stores what came of a task which the person has
handed to the agent, what the agent may not send while it works one, and the count of what the agent
asks of a model.

Hermes loads this directory as a plugin once it has been copied into an agent's `plugins`
directory, which `jobos hermes install` does. It is written to stand alone there: it imports
nothing of JobOS and nothing outside the standard library, and reaches the JobOS server on
this computer over HTTP with the owner token.

One agent serves one job. The setting `job` names it, and no tool here takes a job as an
argument, so an agent that works for one job has no tool that reaches another.
"""

from __future__ import annotations

import json
import logging

from . import (evening, following, memory, outcomes, outward, readers, replies, saved, schemas,
               section, statements, tasks, tools, usage, weeks, words, work)

log = logging.getLogger(__name__)

SETTINGS = {"job": "", "server": "http://127.0.0.1:8760", "token_file": "", "state_file": "",
            "evening": "", "evening_screens": "", "records": False, "replies": "",
            "replies_to": "", "deliver": ""}
"""The settings and their defaults, as `plugin.yaml` declares them."""

TOOLS = ((schemas.COMPUTERS, tools.computers), (schemas.TIMELINE, tools.timeline),
         (schemas.ACTIVITY, words.activity), (schemas.SEARCH, words.search),
         (schemas.SCREEN, tools.screen), (schemas.MEETINGS, tools.meetings),
         (schemas.SAID, words.spoken), (schemas.TRANSCRIPT, tools.transcript),
         (schemas.RECALL, memory.recall), (schemas.REMEMBER, memory.remember),
         (schemas.ADD_STATEMENTS, statements.add),
         (schemas.WORK, work.tell), (schemas.NAME_WORK, work.name),
         (schemas.TASKS, tasks.tell), (schemas.SETTLE, tasks.settle),
         (schemas.CALENDAR, weeks.tell), (schemas.KEEP_WEEK, weeks.keep),
         (schemas.OUTCOME, outcomes.store))
"""The tools, each with what the model reads of it and the handler that answers. A handler is
given the settings, with `scheduled`, `writer`, `follows`, `look`, `chat` and `agent` beside them,
and the arguments, and returns JSON text. `register` gives them to Hermes, and in JobOS
`jobos mcp` offers them to any agent, but for those of `ALONE`, with `mcp` beside the settings."""

ALONE = (schemas.OUTCOME["name"],)
"""The names of the tools that Hermes alone is given. JobOS itself begins a chat to have a task
worked, and it begins such a chat with Hermes and with no other agent."""

AGENT = "Hermes"
"""The name of the agent that the server tells the person of where a tool gave it something."""


def register(ctx) -> None:
    """Register the tools, the section of the system prompt, the daily pass, the records of
    meetings and the replies that come by themselves, the hooks that keep an agent from sending
    something for a task without the person's yes, and those that count its requests to a model.
    Hermes calls this when it loads the plugin, and goes on without a plugin that is not back in
    time. So nothing here waits for Hermes: what has to ask it something does so later (see
    `evening` and `following`)."""
    def settings() -> dict:
        # Read at every call, so that a change of the settings needs no restart.
        return {key: ctx.get_config(key, default=default) for key, default in SETTINGS.items()}

    def scheduled() -> bool:
        # Whether a run of a cron job is executing, asked at every call. A Hermes that has
        # no way to say so, and one whose answer fails, count as outside a run.
        try:
            return ctx.current_cron_execution() is not None
        except Exception:
            return False

    def writer() -> str:
        # Who writes a statement with a tool, by the server's words for it: the daily pass in its
        # own run, and a chat outside of every run. Nobody watches another run, and a call of which
        # Hermes does not say whose it is can be one of those.
        try:
            run = ctx.current_cron_execution()
            if run is None:
                return "chat"
            return "pass" if run.job_name == evening.NAME else "unattended"
        except Exception:
            return "unattended"

    def follows() -> str:
        # The meeting for whose record the run was started in which a tool is called, if it was.
        try:
            return following.meeting_of(ctx.current_cron_execution(), following.HOME)
        except Exception:
            return ""

    def look() -> int:
        # The number of the look for which the run was started in which a tool is called, if it was.
        try:
            return tasks.look_of(ctx.current_cron_execution(), following.HOME)
        except Exception:
            return 0

    def tool(schema: dict, handler) -> None:
        def handle(args: dict, **kwargs) -> str:
            try:
                read = settings()
            except Exception as error:      # a tool must not raise into the agent
                return json.dumps({"error": "The JobOS plugin could not read its settings "
                                            f"from Hermes ({type(error).__name__}: {error}).",
                                   "failed": True})
            # Before the handler, which asks the server.
            refused = (tasks.refusal(ctx, schema["name"])
                       or readers.refusal(ctx, read, schema["name"]))
            if refused is None and schema["name"] in evening.SCREENS:
                refused = evening.refusal(ctx, read["evening_screens"])
            if refused is not None:
                return json.dumps({"error": refused})
            # A handler is given `scheduled` beside the settings: nobody watches a run of a
            # cron job, and a tool can refuse there what it does in a chat. `chat` is the session
            # that Hermes names, so that the chats of one gateway are told apart. `follows` is the
            # meeting of a run that writes the record of one, which it does also of the words so
            # far. `look` is the number of the look that is running. For every other tool than those
            # of the tasks it is a run that nobody watches, and `writer` says so.
            read |= {"scheduled": scheduled(), "writer": writer(), "agent": AGENT,
                     "follows": follows(), "look": look(),
                     "chat": str(kwargs.get("session_id") or "")}
            answer = handler(read, args or {})
            tasks.answered(read, schema["name"])
            return answer

        ctx.register_tool(name=schema["name"], toolset="jobos", schema=schema, handler=handle)

    for schema, handler in TOOLS:
        tool(schema, handler)

    add_section = getattr(ctx, "register_system_prompt_section", None)
    if add_section is not None:     # a Hermes that has no sections for plugins has the tools
        try:
            add_section("jobos-job", section.content(settings), position="after_memory")
        except Exception as error:  # the tools stay, and the daily pass is arranged below
            log.warning("The JobOS plugin could not register its section of the system "
                        "prompt (%s: %s). Its tools work all the same.",
                        type(error).__name__, error)

    # After the tools and the section, so that whatever comes of it both are registered.
    readers.arrange(ctx, settings)
    evening.arrange(ctx)
    following.arrange(ctx, settings)
    following.arrange(ctx, settings, replies.Replies)
    following.arrange(ctx, settings, saved.Saved)

    # Last, and each guarded by itself: a Hermes that takes no hook has all of the above.
    try:
        outward.register(ctx, settings)
    except Exception as error:
        log.warning("JobOS cannot refuse what this agent sends for a task without your yes: Hermes "
                    "did not take the hooks of the plugin (%s). The text of each task still says "
                    "it.", type(error).__name__)
    try:
        usage.register(ctx, settings)
    except Exception as error:
        log.warning("JobOS cannot count the requests of this agent: Hermes did not take the "
                    "hooks of the plugin (%s). Its tools work all the same.",
                    type(error).__name__)
