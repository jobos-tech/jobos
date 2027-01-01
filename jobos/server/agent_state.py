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
    stays_open  the same where the command that starts the gateway anew does not come back
                (`hermes.in_its_terminal`)
    failed      it is on and a gateway runs it, and its last run failed. The next one comes all the
                same. `failed` has when that was (`at`), why, in words that follow a "because" and
                that are empty where nobody knows (`because`), and a sentence with the command that
                says more or changes it (`then`), in which each command stands between backticks.
                `does` is empty. This holds until a run works, or until something is changed in the
                agent's settings or accounts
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

COMES, NONE, PAUSED, NO_GATEWAY, NO_ACCOUNT, RESTART, STAYS_OPEN, FAILED, UNKNOWN = (
    "comes", "none", "paused", "no_gateway", "no_account", "restart", "stays_open", "failed",
    "unknown")

_BUT = {
    NONE: "none is set. This sets one: ",
    PAUSED: "it is paused in Hermes. This has it go on: ",
    NO_GATEWAY: "no gateway of Hermes runs. This has one start by itself: ",
    NO_ACCOUNT: "no account is signed in for your agent. This signs one in: ",
    RESTART: "Hermes's gateway has not taken it over. This starts it anew: ",
    STAYS_OPEN: "Hermes's gateway has not taken it over. This starts it anew, in a terminal that "
                "has to stay open: ",
}
"""Why no daily pass comes from a Hermes agent, with the command behind it. The page has the same
words (`pagefiles/agent.js`)."""

_PLACE = ("plugins", "entries", "jobos", "settings")
_KEY = re.compile(r"( *)([\w.-]+):(?: +(.*))?")
_MODEL = re.compile(r"[\w.:/@+-]{1,120}", re.ASCII)
_WORDS = {"true": True, "yes": True, "on": True, "false": False, "no": False, "off": False,
          "null": "", "~": ""}


def told(dirs: paths.Dirs, job: str) -> dict:
    """How the agent of a job stands: `has`, which one has it (`HERMES`, `OTHER` or None), and
    `meetings` and `daily`, each with `stands` and `does`, the second with `at` as well.

    Where no Hermes agent has the job, `does` gives it to one. With `makes` that is an agent of its
    own, which this command makes first: the one that `hermes` uses when none is named works for
    another job then, and is left there.

    Of a Hermes agent `models` has the names of the models that are set for it, each with a sentence
    on where that is and with the command that changes it (`_models`)."""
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

    def on(last: dict) -> dict:
        """How what is on stands, by the job that has run last for it."""
        failed = _failed(home, profile, last) if comes[0] == COMES else None
        return {"stands": FAILED, "does": "", "failed": failed} if failed else _so(*comes)

    def meetings() -> dict:
        if settings is None:
            return _so(UNKNOWN)
        if not following.is_on(settings.get("records")) \
                or not following.place(settings.get("deliver")):
            return _so(NONE, f"{install} --records on")
        return on(following._last(following.made(home)))

    def daily() -> dict:
        off = pass_ is None or pass_.get("paused_reason") == evening.PAUSED
        if off if settings is None else evening.schedule(settings.get("evening")) is None:
            return _so(NONE, f"{install} --evening {hermes.EVENING}")
        if not off and not pass_.get("enabled", True):
            return _so(PAUSED, hermes.by_hand(profile, f"cron resume {pass_.get('id')}"))
        if off and comes[0] == COMES:
            return _so(STAYS_OPEN if hermes.in_its_terminal() else RESTART,
                       hermes.by_hand("default", "gateway restart"))
        return on(pass_ or {})

    of_day = daily()
    comes_again = of_day["stands"] in (COMES, FAILED)
    return {"has": HERMES, "meetings": meetings(),
            "daily": {**of_day, "at": _next(pass_) if comes_again else None},
            "models": {name: says for name, says in reversed(_models(home, profile)) if name}}


def _so(stands: str, does: str = "") -> dict:
    return {"stands": stands, "does": does}


def _failed(home: Path, profile: str | None, job: dict) -> dict | None:
    """What is told of the last run of a job where that failed, as `failed` above. None where it did
    not, and where something was changed since, so that nobody knows how the next one ends.

    Hermes keeps what the provider wrote, and the name of an account or an address can stand in it.
    Nothing of that is in here but how the request ended. `jobos hermes status` shows the rest to
    the one who sits at this computer."""
    from jobos import accounts                  # which imports the server's modules
    from jobos.server import asking, usage      # the second of which imports this one

    error, status = str(job.get("last_error")), job.get("last_status")
    unsigned = status == following.BLOCKED and following.NO_ACCOUNT in error
    if status not in ("error", following.BLOCKED) or unsigned or following.changed(home, job):
        return None
    how = asking.ended(error)
    because = usage.ENDED[how] if how != "error" else ""
    then = f"`{accounts._command('status', profile)}` says {'more' if because else 'why'}."
    if how == "model":
        name, then = model(home, profile, job)
        because = f"the provider does not have the model {name}" if name else because
    return {"at": following.ran_at(job), "because": because, "then": then}


def model(home: Path, profile: str | None, job: dict) -> tuple[str, str]:
    """The model that the runs of a scheduled job ask for, and a sentence on where Hermes has its
    name from, with the command that changes it (`_models`). One that the job itself has goes before
    those that are set for the agent."""
    from jobos.hermes import by_hand        # as above

    if own := job.get("model"):
        edit = by_hand(profile, f"cron edit {job.get('id')} --model NAME")
        return _named(own), f"This job has a model of its own, and `{edit}` gives it another one."
    return _models(home, profile)[0]


def _models(home: Path, profile: str | None) -> list[tuple[str, str]]:
    """The models that are set for an agent, each with a sentence on where that is and with the
    command that changes it: the one for its scheduled jobs, where they have one of their own, and
    behind it the agent's. The name is empty where none of that form is set."""
    from jobos.hermes import by_hand        # as above

    def does(words: str) -> str:
        return f"`{by_hand(profile, words)}`"

    own, for_jobs = _under(home, "model"), _under(home, "cron")
    name = _named(own.get("default") or own.get("model") or own.get("name")
                  or _under(home).get("model"))
    found = [(name, f"It is the agent's own model, and {does('model')} chooses another one.")]
    if held := [key for key in ("model", "model_provider") if for_jobs.get(key)]:
        unset = ", with ".join(does(f"config unset cron.{key}") for key in held)
        found.insert(0, (
            _named(for_jobs["model"]) if "model" in held else name,
            f"Hermes's scheduled jobs have a {held[0].replace('_', ' ')} of their own: "
            f"{does(f'config get cron.{held[0]}')} shows which, and {unset}"
            f"{',' if held[1:] else ''} has them use the agent's own."))
    return found


def _named(value: object) -> str:
    return value if isinstance(value, str) and _MODEL.fullmatch(value) else ""


def hinders(agent: dict) -> str:
    """What hinders the daily pass of an agent, as `told` gives it, with the command that changes
    that. It is a sentence that follows one on what the pass is to do, and empty where it comes."""
    from jobos import hermes        # which imports the server's modules

    its = agent["daily"]
    if its["stands"] == COMES:
        return ""
    does = its["does"]
    if failed := its.get("failed"):
        why = f", because {failed['because']}" if failed["because"] else ""
        but, does = f"its last run failed{why}. ", failed["then"]
    elif agent["has"] == HERMES:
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
    """The settings of the plugin in the agent's `config.yaml`, None where they are not found."""
    return _under(home, *_PLACE) or None


def _under(home: Path, *place: str) -> dict[str, object]:
    """What stands under a place of the agent's `config.yaml`, each value by its key.

    Python has no reader for YAML, and Hermes's command, which has one, takes a second to start.
    What is read here is the form in which that command writes the file: each key in a line of its
    own, deeper by its blanks than the one to which it belongs."""
    try:
        lines = (home / "config.yaml").read_text(encoding="utf-8-sig").splitlines()
    except (OSError, ValueError):
        return {}
    found, above = {}, []
    for line in lines:
        if key := _KEY.fullmatch(line):
            above = [one for one in above if one[0] < len(key[1])]
            if tuple(name for _, name in above) == place:
                found[key[2]] = _value((key[3] or "").rstrip())
            above.append((len(key[1]), key[2]))
    return found


def _value(text: str) -> object:
    """A value as it stands behind its key: a text in quotes, or a word, before a comment."""
    if quoted := re.match(r"""(['"])(.*?)\1""", text):
        return quoted[2]
    word = re.split(r"(?:^|\s+)#", text)[0]
    return _WORDS.get(word.lower(), word)
