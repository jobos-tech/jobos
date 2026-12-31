"""What the person sees of a job's autopilot in one place: the view Autopilot of the page, and the
screens of the bot (`jobos.server.bot.autopilot`).

`seen` puts together what the records have, in the order in which it is read: how it stands, what
needs the person, what is being worked, what waits and why, what came back today, and the log. Every
entry says of itself how it stands, in a sentence, and what the person `can` do about it now:

    answer      answer the question, or say yes or no to its step       `Autopilot.answer`
    reply       take the reply, or change it before                     the view of the tasks
    work        have the task worked once more                          `Autopilot.hand_over`
    done        close it                                                `Tasks.close`
    stop        take it from the agent that is at it                    `Autopilot.stop`
    first       put it before the others                                `Taking.first`
    keep        say that it is not for the agent                        `Taking.keep`
    rank        set how urgent and how large it is                      `Taking.rank`
    open        open it again                                           `Tasks.mine`

So neither the page nor the bot decides what is offered, or makes a sentence about a turn. What a
server does not have it leaves out: `later` and `workstreams` stand here only where the records of
those are there.
"""

from __future__ import annotations

from jobos.server import clock, taking

LINES = 30
"""How many lines of the log are shown. The command has all of them."""

TASKS = 5
"""How many tasks of a workstream are named, the newest."""

WORKS = {taking.HANDED_OVER: "Your agent works the tasks that you hand to it",
         taking.BY_ITSELF: "Your agent takes by itself what is work for it, and works the tasks "
                           "that you hand to it"}
"""What an autopilot that is on does each way."""

TOOK = "It took {} tokens of new input and output today."


def how(job: str, told: dict) -> list[tuple[str, float | None]]:
    """How the autopilot of a job stands, by what `Taking.told` gives: a sentence each, and the time
    for its `{at}`."""
    said: list[tuple[str, float | None]] = [
        (f"The autopilot of {job} is {'on' if told['on'] else 'off'}.", None)]
    if told["on"]:
        said.append((f"{WORKS[told['takes']]}.", None))
        if told["takes"] == taking.BY_ITSELF:
            said.append(("By itself it takes {of} a day at the most, and has taken {taken} "
                         "today.".format(**told["day"]), None))
            if not told["looks"]:
                said.append(("No agent looks at what colleagues ask just now, and without a look "
                             "nothing is taken.", None))
        if rests := told["rests"]:
            said.append((f"Nothing begins just now: {rests['says']}.", None))
            if rests["until"] is not None:
                said.append(("JobOS tries again at {at}.", rests["until"]))
    return said


def _change(job: str, told: dict) -> list[dict]:
    """The commands that change that, each with what it does. Nothing but a command does: behind the
    switch stands an agent with a terminal."""
    command = f"jobos server autopilot {job}"
    if not told["on"]:
        return [{"does": "Read what it needs to be switched on", "command": command}]
    by_itself = told["takes"] == taking.BY_ITSELF
    return [
        {"does": "Have it work only what you hand to it", "command":
         f"{command} takes {taking.HANDED_OVER}"} if by_itself else
        {"does": "Have it take by itself what is work for your agent, too", "command":
         f"{command} takes {taking.BY_ITSELF}"},
        *([{"does": "Set how many it takes by itself in a day", "command":
            f"{command} --a-day 5"}] if by_itself else []),
        {"does": "Switch it off", "command": f"{command} off"}]


def seen(store, job: str) -> dict:
    """What the person sees of the autopilot of a job. `how` it stands, each with what it `says` and
    the time `at`, and the commands that `change` that; and these lists:

    `needs`     the questions, then the replies that the agent wrote, then what came back undone,
                each as `Autopilot.told` has a turn
    `working`   what the agent is at
    `waits`     what waits for it, as `Taking.told` has it, in the order in which it begins
    `later`     what waits for a later time, in the same form
    `workstreams`   those that are open: the `title`, what each `covers`, the numbers of its newest
                `tasks`, and how many `more` it has
    `today`     what came of the turns that are over since midnight, the newest first
    `log`       the newest `LINES` lines, as `Autopilot.log` has them

    What a task took today stands as a sentence in `took`, once for each task, and in `took` beside
    the lists for all together."""
    now, told, by = store.clock(), store.taking.told(job), clock.of(store, job)
    midnight, ends = by.day(by.date(now))
    pilot, on = store.autopilot, told["on"]
    took, spent = _took(store, job, midnight, ends)
    replies = _replies(store, job)
    asks = [turn for turn in told["needs"] if turn["how"] == "needs"]
    undone = [turn for turn in told["needs"] if turn["how"] != "needs"]
    waits = [{**one, "can": [*(["first"] if on and (place or not one["first"]) else []), "keep",
                             *(["rank"] if on else [])]}
             for place, one in enumerate(told["waits"])]
    times = {one["turn"]: one for one in store.later.told(job)} if hasattr(store, "later") else {}
    found = {
        "on": on, "how": [{"says": says, "at": at} for says, at in how(job, told)],
        "change": _change(job, told),
        "needs": [{**turn, "took": spent.pop(turn["task"], ""), "can": can} for turn, can in (
            *((turn, ["answer"] if on else []) for turn in asks),
            *((turn, ["reply", "done"]) for turn in replies),
            *((turn, [*(["work"] if on else []), "done"]) for turn in undone))],
        "working": [{**turn, "can": ["stop"]} for turn in told["working"]
                    if turn["state"] != "waits"],
        "waits": [one for one in waits if one["turn"] not in times]}
    if hasattr(store, "later"):
        ahead = {one["turn"]: one for one in waits}
        found["later"] = [{**ahead[turn], "says": f"It begins {time['says']}, {time['far']}.",
                           "at": None, "can": ["keep"]}
                          for turn, time in times.items() if turn in ahead]
    if hasattr(store, "workstreams"):
        found["workstreams"] = [{"title": one["title"], "covers": one["covers"],
                                 "tasks": one["tasks"][:TASKS],
                                 "more": max(0, len(one["tasks"]) - TASKS)}
                                for one in store.workstreams.told(job)
                                if one["state"] == "open" and one["title"]]
    here = {turn["turn"] for turn in replies}
    found["today"] = [{**turn, "took": spent.pop(turn["task"], ""),
                       "can": ["open"] if _is_done(store, job, turn) else []}
                      for turn in pilot.came(job, midnight) if turn["turn"] not in here]
    return {**found, "took": took, "log": pilot.log(job, LINES)}


def _is_done(store, job: str, turn: dict) -> bool:
    """Whether a task is closed because the agent did it in this turn, which was the last one."""
    task = store.tasks.task(job, turn["task"])
    return turn["how"] == "done" and task["state"] == "closed" \
        and store.autopilot.at(job, task)["turn"]["turn"] == turn["turn"]


def _replies(store, job: str) -> list[dict]:
    """The replies of the agent that await the person, as turns: the last one at each such task,
    with the words of the reply behind what else there is to read."""
    replies: dict[int, list[str]] = {}
    for row in store._all(
            "SELECT task, text FROM drafts WHERE job = ? AND state = 'ready' "
            "AND writer = 'autopilot' ORDER BY id", (job,)):
        replies.setdefault(row["task"], []).append(row["text"])
    found = []
    for task, texts in replies.items():
        turn = store.autopilot.at(job, store.tasks.task(job, task))["turn"]
        about = "The reply" if len(texts) == 1 else "The replies, to choose from"
        found.append({**turn, "details": [*turn["details"], {"about": about, "words": texts}]})
    return found


def _took(store, job: str, first: int, last: int) -> tuple[str, dict[int, str]]:
    """What the agent's models took between two moments for the tasks that it worked, as a sentence:
    for all of them, and for each by its number."""
    worked = [one for entry in store.usage.asked(job, [first, last], None)["what"]
              for one in entry.get("worked", ())]
    if not worked:
        return "", {}
    return _sum(worked), {one["task"]: _sum([one]) for one in worked}


def _sum(worked: list[dict]) -> str:
    lacks = any(one["missing"]["new"] or one["missing"]["output"] for one in worked)
    return TOOK.format(f"{sum(one['new'] + one['output'] for one in worked):,}"
                       f"{'+' if lacks else ''}")
