"""How the agent of a job stands, as the page and the bot say it: whether one has the job, whether
it writes a record of each meeting, and when its daily pass comes.

Hermes is not asked for this, since a page that is opened is to start no program. It is read in the
files that Hermes keeps for the agent: its settings, its scheduled jobs and the sign that a
scheduler looks at them. So it is known as well while no gateway runs, and then nothing comes that
was switched on. `jobos hermes status` asks Hermes itself and says more.

Each of the two things that an agent does by itself stands in one of these ways, and `does` is the
command that changes it, empty where there is nothing to change or nothing is known:

    comes       it is on, and a gateway of Hermes runs it. Of the daily pass `at` says when it comes
                next, None where Hermes does not say
    none        it is not on
    paused      the person has paused it in Hermes, which only the daily pass can be
    no_gateway  it is on, and no gateway runs the agent's scheduled jobs
    no_account  it is on, and Hermes began no run the last time, because no account is signed in for
                the agent. Only the outcome of a run tells that, and only until something is changed
                in the agent's settings or accounts
    restart     it is on, and the gateway that runs has not taken it over
    unknown     the agent's settings do not say, which only the records of meetings can be
"""

from __future__ import annotations

import contextlib
import re
from datetime import datetime
from pathlib import Path

from jobos import paths
from jobos.hermes_plugin import evening, following

HERMES, OTHER = "hermes", "other"
"""Which agent has the job: a Hermes agent, or another one, to which JobOS gave its tools and which
does nothing by itself."""

COMES, NONE, PAUSED, NO_GATEWAY, NO_ACCOUNT, RESTART, UNKNOWN = (
    "comes", "none", "paused", "no_gateway", "no_account", "restart", "unknown")

_BUT = {
    NONE: "none is set. This sets one: ",
    PAUSED: "it is paused in Hermes. This has it go on: ",
    NO_GATEWAY: "no gateway of Hermes runs. This has one start by itself: ",
    NO_ACCOUNT: "no account is signed in for your agent. This signs one in: ",
    RESTART: "Hermes's gateway has not taken it over. This starts it anew: ",
}
"""Why no daily pass comes from a Hermes agent, with the command behind it. The page has the same
words (`pagefiles/agent.js`)."""

_PLACE = ["plugins", "entries", "jobos", "settings"]
_KEY = re.compile(r"( *)([\w.-]+):(?: +(.*))?")
_WORDS = {"true": True, "yes": True, "on": True, "false": False, "no": False, "off": False,
          "null": "", "~": ""}


def told(dirs: paths.Dirs, job: str) -> dict:
    """How the agent of a job stands: `has`, which one has it (`HERMES`, `OTHER` or None), and
    `meetings` and `daily`, each with `stands` and `does`, the second with `at` as well.

    Where no Hermes agent has the job, `does` gives it to one. With `makes` that is an agent of its
    own, which this command makes first: the one that `hermes` uses when none is named works for
    another job then, and is left there."""
    from jobos import accounts, connect, hermes     # which import the server's modules

    agent = next((one for one in reversed(hermes.known_agents(dirs)) if one["job"] == job), None)
    profile = agent["profile"] if agent else None
    *makes, install = hermes.gives(dirs, job)
    if agent is None or not Path(agent["home"]).is_dir():
        another = any(one.job == job for one in connect.entries(dirs))
        return {"has": OTHER if another else None, **({"makes": makes[0]} if makes else {}),
                "meetings": {"stands": NONE, "does": install},
                "daily": {"stands": NONE, "does": install, "at": None}}
    home = Path(agent["home"])
    settings, listed = _settings(home), following.jobs(home)
    pass_ = next((one for one in listed if one.get("name") == evening.NAME), None)
    if not hermes.looks_at_jobs(home):
        comes = NO_GATEWAY, hermes.by_hand("default", hermes.brings_gateway())
    elif following.has_account(home) is False:
        comes = NO_ACCOUNT, accounts._command("sign-in", profile)
    else:
        comes = COMES, ""

    def meetings() -> tuple[str, str]:
        if settings is None:
            return UNKNOWN, ""
        if not following.is_on(settings.get("records")) \
                or not following.place(settings.get("deliver")):
            return NONE, f"{install} --records on"
        return comes

    def daily() -> tuple[str, str]:
        off = pass_ is None or pass_.get("paused_reason") == evening.PAUSED
        if off if settings is None else evening.schedule(settings.get("evening")) is None:
            return NONE, f"{install} --evening {hermes.EVENING}"
        if not off and not pass_.get("enabled", True):
            return PAUSED, hermes.by_hand(profile, f"cron resume {pass_.get('id')}")
        return (RESTART, hermes.by_hand("default", "gateway restart")) \
            if off and comes[0] == COMES else comes

    of_meetings, of_day = meetings(), daily()
    return {"has": HERMES, "meetings": dict(zip(("stands", "does"), of_meetings)),
            "daily": {**dict(zip(("stands", "does"), of_day)),
                      "at": _next(pass_) if of_day[0] == COMES else None}}


def hinders(agent: dict) -> str:
    """What hinders the daily pass of an agent, as `told` gives it, with the command that changes
    that. It is a sentence that follows one on what the pass is to do, and empty where it comes."""
    from jobos import hermes        # which imports the server's modules

    its = agent["daily"]
    if its["stands"] == COMES:
        return ""
    does = its["does"]
    if agent["has"] == HERMES:
        but = _BUT[its["stands"]]
    else:
        but = "only a Hermes agent has one. " if agent["has"] else "no agent has this job. "
        if makes := agent.get("makes"):
            but += ("Your Hermes agent works for another job. This gives this job an agent of its "
                    "own: ")
            does = hermes.in_a_row([makes, does])
        else:
            but += "This gives the job to yours: " if agent["has"] else \
                "This gives it to your Hermes agent: "
    return f"The daily pass is to do that, but {but}{does}"


def beside(handler, job: str) -> dict:
    """What an answer has beside the rest where the page has asked: `agent`, as `told` gives it. A
    program is not told: the tools of an agent hand on what they are given."""
    look = handler.service.agent
    return {"agent": look(job)} if handler.of_page and look else {}


def _next(pass_: dict) -> float | None:
    with contextlib.suppress(LookupError, TypeError, ValueError):
        return datetime.fromisoformat(pass_["next_run_at"]).timestamp()
    return None


def _settings(home: Path) -> dict[str, object] | None:
    """The settings of the plugin in the agent's `config.yaml`, None where they are not found there.

    Python has no reader for YAML, and Hermes's command, which has one, takes a second to start.
    What is read here is the form in which that command writes the file: each key in a line of its
    own, deeper by its blanks than the one to which it belongs."""
    try:
        lines = (home / "config.yaml").read_text(encoding="utf-8-sig").splitlines()
    except (OSError, ValueError):
        return None
    found, above = {}, []
    for line in lines:
        if key := _KEY.fullmatch(line):
            above = [one for one in above if one[0] < len(key[1])]
            if [name for _, name in above] == _PLACE:
                found[key[2]] = _value((key[3] or "").rstrip())
            above.append((len(key[1]), key[2]))
    return found or None


def _value(text: str) -> object:
    """A value as it stands behind its key: a text in quotes, or a word, before a comment."""
    if quoted := re.match(r"""(['"])(.*?)\1""", text):
        return quoted[2]
    word = re.split(r"(?:^|\s+)#", text)[0]
    return _WORDS.get(word.lower(), word)
