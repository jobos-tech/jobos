"""`jobos hermes status`: whether an agent has JobOS, and what comes from it by itself.

It is asked where something did not come: the record of a meeting, the message of a daily pass or a
reply. Hermes tells nobody of most reasons for that. It takes a job whose chat is not there, and
runs none while its gateway is away. So everything that has to hold is looked at here, in the order
in which one thing needs the other, and what does not hold is said with the command that changes it.
The command ends with status 1 where something that is switched on cannot work.

Nothing is changed. The server is asked with the settings that Hermes holds for the plugin, as the
agent's tools ask it. Hermes's jobs are read from its own file, since `hermes cron list` has no form
for programs.
"""

from __future__ import annotations

import argparse
import functools
import json
import sys
import textwrap
from datetime import datetime
from pathlib import Path

from jobos import (
    accounts, autostart, hermes, hermes_plugin, hermes_records, hermes_replies, paths)
from jobos.hermes import HermesFailed, by_hand
from jobos.hermes_plugin import clock, evening, following, replies, tasks, tools
from jobos.server import agent_state, asking, looks, run
from jobos.server.store import Store, StoreError

FORM = "%Y-%m-%d %H:%M"

REASON_CHARACTERS = 200
"""How much of an error that Hermes noted is shown. A provider can answer with a whole page."""


def main(args: argparse.Namespace) -> int:
    dirs, profile = paths.dirs(), args.profile or None
    asked = [agent for agent in hermes.known_agents(dirs)
             if profile is None or profile in (agent["profile"], hermes._name(agent))]
    if not asked and profile:
        print(f"jobos: The agent {profile} is not on JobOS's list of agents. `jobos hermes install "
              f"JOB --profile {profile}` gives it the JobOS tools.", file=sys.stderr)
        return 1
    if not asked:
        print("No Hermes agent has the JobOS tools. `jobos hermes install JOB` gives them to one.")
    works = True
    for number, agent in enumerate(asked):
        found = Agent(dirs, agent)
        found.look()
        print(("\n" if number else "") + "\n".join(found.lines))
        works = works and found.works
    return 0 if works else 1


class Agent:
    """What there is to say of one agent of JobOS's list: `lines`, each a sentence or two, and
    whether what is switched on `works`."""

    def __init__(self, dirs: paths.Dirs, agent: dict):
        self.dirs, self.agent, self.home = dirs, agent, Path(agent["home"])
        self.profile = agent["profile"]
        self.again = (f"jobos hermes install {agent['job']}"
                      + (f" --profile {self.profile}" if self.profile else ""))
        self.lines: list[str] = []
        self.works = True

    def holds(self, line: str) -> None:
        self.lines.append(line)

    def fails(self, line: str) -> None:
        self.lines.append(line)
        self.works = False

    def look(self) -> None:
        """Fill `lines`. Without its settings nothing else can be said of an agent."""
        settings = self._settings()
        if settings is None:
            return
        self.clock, self.title, self.newest = None, self.agent["job"], None
        self.untold: list = []      # the meetings that were given up, and those that got too old
        self.late: list = []
        self.looks: dict | None = None
        self.bot = False        # whether JobOS's bot would tell of a reply
        self._server(settings)
        on, drafts = following.is_on(settings["records"]), replies.is_on(settings["replies"])
        passes = str(settings["evening"] or "").strip()
        self.runs = hermes.looks_at_jobs(self.home)
        self.unsigned = bool(on or passes or drafts) and self._has_no_account(on)
        if (on or passes or drafts) and not self.runs:
            self.fails(hermes_records.no_gateway(on, bool(passes), drafts))
        self._daily_pass(passes)
        self._meetings(on, settings["deliver"], bool(passes))
        if drafts:
            self._replies(settings)
        elif settings["replies"] not in ("", None):     # who never set them is told nothing of them
            self.holds(hermes_replies.off(self.again))

    def _settings(self) -> dict | None:
        """The plugin's settings, None where the agent has no plugin that is on or cannot be
        looked into, which is said."""
        home, command = self.home, hermes.program()
        if why := hermes.shut(self.agent):
            return self.fails(f"The Hermes agent at {home} cannot be looked into: {why}.")
        if not home.is_dir():
            off = f"jobos hermes remove{f' --profile {self.profile}' if self.profile else ''}"
            return self.fails(f"There is no Hermes agent at {home} any more. `{off}` takes it off "
                              "JobOS's list.")
        if command is None:
            return self.fails("The `hermes` command was not found, so nobody can say what the "
                              f"Hermes agent at {home} is set to. Put `hermes` on the PATH, then "
                              "run this again.")
        asked = hermes.Hermes(command, hermes._name(self.agent))
        try:
            speaks_for = asked.home()
            if not hermes._same(speaks_for, home):
                return self.fails(f"`hermes -p {hermes._name(self.agent)}` speaks for the agent "
                                  f"at {speaks_for} and not for the one at {home}.")
            there = (home / "plugins" / hermes.PLUGIN / "plugin.yaml").is_file()
            if not there or not asked.has_on(hermes.PLUGIN):
                return self.fails(
                    f"The Hermes agent at {home} has none of the JobOS tools, and nothing comes "
                    f"from it by itself: the plugin is {'switched off' if there else 'not there'}. "
                    f"`{self.again}` {'switches it on' if there else 'puts it there'}.")
            had = asked.setting(f"{hermes.ENTRY}.settings")
        except HermesFailed as error:
            return self.fails(f"The Hermes agent at {home} did not say what it is set to: {error}")
        self.asked = asked
        return hermes_plugin.SETTINGS | (had if isinstance(had, dict) else {})

    def _server(self, settings: dict) -> None:
        """Whether the agent's tools reach their server, for which job, and what it has last."""
        def ask(settings: dict, _: dict) -> dict:
            server = tools.Server(settings)
            self.clock = tools.clock_of(server)     # which refuses a job that it does not have
            return {"address": server.address}

        said = json.loads(tools.answering(ask)(settings, {}))
        self._kept()
        has = f"The Hermes agent at {self.home} has the JobOS tools for {self.title}"
        if error := said.get("error"):
            if error.startswith(tools.STOPPED):
                then = ("" if autostart.has_entry("server") else
                        ", and `jobos server autostart on` has it start at login")
                error = ("the JobOS server does not run. "
                         f"`{autostart.start_with('server')}` starts it{then}.")
            return self.fails(f"{has}, and they do not work: {error}")
        newest = ("there is no recording yet" if self.newest is None else
                  f"the newest recording begins at {self._time(self.newest)}")
        return self.holds(f"{has}. Its server answers at {said['address']}, and {newest}.")

    def _kept(self) -> None:
        """What the records of this computer say of the job: its name, its newest recording, the
        meetings whose record did not come, and in `looks` how it stands with the replies."""
        path = run.store_path(self.dirs)
        if not path.is_file():
            return
        try:
            store = Store(path)
            try:
                self.title = store.job(self.agent["job"])["name"]
                self.newest = store.newest(self.agent["job"])
                self.untold = store.records.without_a_record(self.agent["job"])
                self.late = store.records.too_late(self.agent["job"])
                now = store.clock()
                self.bot = store.outbox.reaches(self.agent["job"], "replies", "admin")
                self.looks = {**store.looks.today(self.agent["job"], now), "now": now,
                              "not_sent": store.looks.not_sent(self.agent["job"]),
                              "is_read": bool(store.tasks.reader(self.agent["job"]))}
            finally:
                store.close()
        except StoreError:
            return      # the server says the same, in words for this

    def _time(self, seconds: float, form: str = FORM) -> str:
        """A moment by the job's clock, or by this computer's where the server does not answer."""
        return self.clock.written(seconds, form) if isinstance(self.clock, clock.Clock) \
            else datetime.fromtimestamp(seconds).strftime(form)

    def _has_no_account(self, records: bool) -> bool:
        """Whether nothing can come because the agent has no account, which is said before anything
        that is switched on. The last run tells it, and before one Hermes is asked."""
        there = following.has_account(self.home)
        if there is None:
            there = not accounts.has_none(self.asked, hermes_records.asks(self.asked)[0])
        if there:
            return False
        self.fails("No account is signed in for this agent, so nothing comes from it by itself "
                   f"yet. `{accounts._command('sign-in', self.profile)}` signs one in"
                   + (", and the meetings of the last 24 hours get their record then" if records
                      else "") + ".")
        return True

    def _daily_pass(self, at: str) -> None:
        if not at:
            return self.holds(f"The daily pass is off. `{self.again} --evening 18:30` turns it "
                              "on.")
        job = next((job for job in following.jobs(self.home)
                    if job.get("name") == evening.NAME), None)
        if job is None:
            restart = hermes.gateway_restart({"profile": None})
            return self.fails(f"The daily pass is set to {at}, and Hermes has no job for it. Its "
                              f"gateway makes one when it starts: {restart}.")
        if not job.get("enabled", True):
            resume = by_hand(self.profile, f"cron resume {job.get('id')}")
            return self.fails(f"The daily pass is set to {at} and does not run, because its job is "
                              f"paused in Hermes. `{resume}` has it go on.")
        sends = hermes_records.message_goes(str(job.get("deliver") or hermes.SENDS_NONE))
        self.holds(f"The daily pass is set to {at} every day{self._next(job)}, and its message "
                   f"goes {sends}.")
        return self._outcome(job, "The last daily pass")

    def _next(self, job: dict) -> str:
        """When a job runs next, as Hermes notes it, in the form of the other times here. Nothing
        where nobody runs it."""
        try:
            at = datetime.fromisoformat(job["next_run_at"]).strftime(FORM)
        except (LookupError, TypeError, ValueError):
            return ""
        return f", next on {at}" if self.runs else ""

    def _meetings(self, on: bool, deliver: object, passes: bool) -> None:
        if not on:
            return self.holds("No record of a meeting is written soon after its end. "
                              f"`{self.again} --records on --deliver TARGET` has each sent to you.")
        to = following.place(deliver)
        if not to:
            return self.fails(hermes_records.no_place(deliver, self.again))
        if not self._lacks("The record of each meeting", to):
            self.holds("The records of meetings are on: each is written a few minutes after the "
                       f"meeting's end and goes {hermes_records.message_goes(to)}.")
        over = [job for job in following.made(self.home) if job.get("last_run_at")]
        if over:
            last = max(over, key=lambda job: str(job["last_run_at"]))
            self._outcome(last, f"The last run for a record (\"{last.get('name')}\")")
        for row in self.untold:
            day, first = self._time(row["first"], "%Y-%m-%d"), self._time(row["first"], "%H:%M")
            writes = ("The next daily pass writes it." if passes else
                      "Ask the agent for it in a chat.")
            self.fails(f"The meeting of {day}, {first} to {self._time(row['last'], '%H:%M')}, has "
                       f"no record: {row['tries']} runs brought none, and there is no other. "
                       f"{writes}")
        if self.late:
            self.holds(self._too_late(passes))
        return None

    def _too_late(self, passes: bool) -> str:
        """What becomes of the meetings that nobody can write the record of by itself any more,
        because no run could begin or bring one in time."""
        first, last = self.late[0], self.late[-1]
        since, until = (self._time(row["first"], "%Y-%m-%d") for row in (first, last))
        if len(self.late) == 1:
            which, them = (f"The meeting of {since}, {self._time(first['first'], '%H:%M')} to "
                           f"{self._time(first['last'], '%H:%M')}, has"), "it"
        else:
            days = f"of {since}" if since == until else f"from {since} to {until}"
            which, them = f"{len(self.late)} meetings {days} have", "them"
        asks = by_hand(self.profile, f"chat -q \"Write the record of each meeting since {since} "
                                     "that has none.\"")
        return (f"{which} no record, because none could be written within 24 hours. "
                + (f"The next daily pass writes {them}." if passes else
                   f"None comes by itself any more. This has the agent write {them}: `{asks}`"))

    @functools.cached_property
    def _chats(self) -> dict[str, list[dict]] | None:
        return hermes_records.chats(self.asked)

    def _lacks(self, what: str, to: str, option: str = "--deliver") -> bool:
        """Whether Hermes does not list a place to which something is to go, which is said with the
        option that names another."""
        missing, _ = hermes_records.held_against(to, self._chats)
        if missing:
            self.fails(f"{what} is to go to `{missing[0]}`, and Hermes lists no such place for "
                       f"this agent. `{self.again} {option} TARGET` names another, and "
                       f"`{by_hand(self.profile, 'send --list')}` shows them.")
        return bool(missing)

    def _replies(self, settings: dict) -> None:
        """What there is to say of the replies, which are on."""
        places = ",".join(replies.places(settings))
        if not (places and self._lacks(f"By the setting `{replies.held(settings)}` the message "
                                       "about a reply", places, "--replies")):
            self.holds(f"The replies are on. {hermes_replies.DRAFTS}. "
                       + hermes_replies.where(settings, None, self.again, self.bot))
        if self.looks is not None:
            self._drafting(**self.looks)
        over = [job for job in following.made(self.home, tasks.SKILLS) if job.get("last_run_at")]
        if over:
            last = max(over, key=lambda job: str(job["last_run_at"]))
            self._outcome(last, f"The last look at a chat (\"{last.get('name')}\")")

    def _drafting(self, now: float, asked_at: float | None, used: int, most: int, tells: bool,
                  not_sent: list[int], is_read: bool) -> None:
        """Whether an agent looks at the chats, and whether its messages arrive, by what the records
        say (`Looks.today`)."""
        if not is_read:
            self.fails(hermes_replies.NOT_READ)
        if self.runs and (asked_at is None or now - asked_at > looks.NUMBERS.asked):
            since = "yet" if asked_at is None else f"since {self._time(asked_at)}"
            if now - self._set_at() < looks.NUMBERS.asked:
                self.holds(f"No agent has asked for a chat to look at {since}. The settings of "
                           "this one were changed a moment ago, and it can take a minute until "
                           "it does. Run this again then.")
            else:
                self.fails(f"No agent has asked for a chat to look at {since}, although a gateway "
                           "runs. One that was started before the replies were there asks after "
                           f"{hermes.gateway_restart(self.agent)}.")
        elif asked_at is not None:
            self.holds(f"An agent last asked for a chat to look at on {self._time(asked_at)}.")
        if used >= most:
            self.holds(looks.sentence("limit", most))
        if not_sent:
            which = f"task {not_sent[0]}" if len(not_sent) == 1 else \
                f"the tasks {hermes._in_words([str(task) for task in not_sent])}"
            self.fails(f"The message about {which} could not be sent. What it said is on the page "
                       f"of JobOS under Tasks, and `{by_hand(self.profile, 'send --list')}` shows "
                       "the places that Hermes knows.")

    def _set_at(self) -> float:
        """When something in the agent's settings was last changed, and 0 where nobody can tell."""
        try:
            return (self.home / "config.yaml").stat().st_mtime
        except OSError:
            return 0

    def _outcome(self, job: dict, what: str) -> None:
        """Say how the last run of a job ended, where that was not well."""
        error, undelivered = (textwrap.shorten(str(job.get(key) or ""), REASON_CHARACTERS,
                                               placeholder=" \u2026", break_on_hyphens=False)
                              for key in ("last_error", "last_delivery_error"))
        other = f"`{self.again} --deliver TARGET` names another place."
        listed = by_hand(self.profile, f"cron runs {job.get('id')}")
        runs = f"`{listed}` says more."
        blocked = job.get("last_status") == following.BLOCKED
        if blocked and following.NO_ACCOUNT in error:
            if self.unsigned:       # which is said by now, with what signs one in
                self.fails(f"{what} was not begun by Hermes for that reason: {error} {runs}")
            else:
                self.holds(f"{what} was not begun by Hermes, because no account was signed in for "
                           "this agent then. The next one is tried again.")
        elif blocked:
            self.fails(f"{what} was not begun by Hermes: {error} "
                       f"{other if 'deliver' in error else runs}")
        elif job.get("last_status") not in (None, "ok", "delivery_failed"):
            if asking.ended(str(job.get("last_error"))) != "model":
                self.fails(f"{what} failed: {error} {runs}")
            elif following.changed(self.home, job):
                self.holds(f"{what} failed: {error} The settings or the accounts of this agent "
                           "were changed since, and the next run goes by them.")
            else:
                self.fails(f"{what} failed: {error} "
                           + agent_state.model(self.home, self.profile, job)[1])
        elif undelivered:
            self.fails(f"{what} was done, and its message did not arrive: {undelivered} {other}")
