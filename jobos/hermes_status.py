"""`jobos hermes status`: whether an agent has JobOS, and what comes from it by itself.

It is asked where something did not come: the record of a meeting, or the message of a daily pass.
Hermes tells nobody of most reasons for that. It takes a job whose chat is not there, and runs none
while its gateway is away. So everything that has to hold is looked at here, in the order in which
one thing needs the other, and what does not hold is said with the command that changes it. The
command ends with status 1 where something that is switched on cannot work.

Nothing is changed. The server is asked with the settings that Hermes holds for the plugin, as the
agent's tools ask it. Hermes's jobs are read from its own file, since `hermes cron list` has no form
for programs.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from jobos import hermes, hermes_plugin, hermes_records, paths
from jobos.hermes import HermesFailed, by_hand
from jobos.hermes_plugin import clock, evening, following, tools
from jobos.server import run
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
        self.clock, self.title, self.newest, self.untold = None, self.agent["job"], None, []
        self._server(settings)
        on = following.is_on(settings["records"])
        passes = str(settings["evening"] or "").strip()
        self.runs = following.has_scheduler(self.home)
        if (on or passes) and not self.runs:
            self.fails(hermes_records.no_gateway(on, bool(passes)))
        self._daily_pass(passes)
        self._meetings(on, settings["deliver"], bool(passes))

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
                error = ("the JobOS server does not run. `jobos server run` starts it, and `jobos "
                         "server autostart on` has it start at login.")
            return self.fails(f"{has}, and they do not work: {error}")
        newest = ("there is no recording yet" if self.newest is None else
                  f"the newest recording begins at {self._time(self.newest)}")
        return self.holds(f"{has}. Its server answers at {said['address']}, and {newest}.")

    def _kept(self) -> None:
        """What the records of this computer say of the job: its name, its newest recording, and
        the meetings whose record did not come."""
        path = run.store_path(self.dirs)
        if not path.is_file():
            return
        try:
            store = Store(path)
            try:
                self.title = store.job(self.agent["job"])["name"]
                self.newest = store.newest(self.agent["job"])
                self.untold = store.records.without_a_record(self.agent["job"])
            finally:
                store.close()
        except StoreError:
            return      # the server says the same, in words for this

    def _time(self, seconds: float, form: str = FORM) -> str:
        """A moment by the job's clock, or by this computer's where the server does not answer."""
        return self.clock.written(seconds, form) if isinstance(self.clock, clock.Clock) \
            else datetime.fromtimestamp(seconds).strftime(form)

    def _daily_pass(self, at: str) -> None:
        if not at:
            return self.holds(f"The daily pass is off. `{self.again} --evening 18:30` turns it "
                              "on.")
        job = next((job for job in following.jobs(self.home)
                    if job.get("name") == evening.NAME), None)
        if job is None:
            restart = by_hand("default", "gateway restart")
            return self.fails(f"The daily pass is set to {at}, and Hermes has no job for it. Its "
                              f"gateway makes one when it starts: `{restart}`.")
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
        missing, _ = hermes_records.held_against(to, hermes_records.chats(self.asked))
        if missing:
            self.fails(f"The record of each meeting is to go to `{missing[0]}`, and Hermes lists "
                       f"no such place for this agent. `{self.again} --deliver TARGET` names "
                       f"another, and `{by_hand(self.profile, 'send --list')}` shows them.")
        else:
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
        return None

    def _outcome(self, job: dict, what: str) -> None:
        """Say how the last run of a job ended, where that was not well."""
        error, undelivered = (" ".join(str(job.get(key) or "").split())[:REASON_CHARACTERS]
                              for key in ("last_error", "last_delivery_error"))
        other = f"`{self.again} --deliver TARGET` names another place."
        listed = by_hand(self.profile, f"cron runs {job.get('id')}")
        runs = f"`{listed}` says more."
        if job.get("last_status") == "blocked_config":
            self.fails(f"{what} was not begun by Hermes: {error} "
                       f"{other if 'deliver' in error else runs}")
        elif job.get("last_status") not in (None, "ok"):
            self.fails(f"{what} failed: {error} {runs}")
        elif undelivered:
            self.fails(f"{what} was done, and its message did not arrive: {undelivered} {other}")
