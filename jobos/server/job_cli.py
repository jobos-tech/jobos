"""`jobos server job show` and `jobos server job set`: what a person set for a job
(`jobos.server.job_settings`), read from the server's records and written into them.

Like the other managing commands these work on the records directly and do not need the server to be
running. The options of `job set` are made from `KINDS`. A setting that is on or off needs nothing
here: its option takes `on` or `off`, and it has a line of its own in `job show`.
"""

from __future__ import annotations

import argparse
import json
import time

from jobos import paths
from jobos.server import agent_state, clock, hermes_turn, job_settings, run, which_job
from jobos.server.job_settings import KINDS
from jobos.server.store import Store

_TAKES = {
    "zone": ("ZONE", "the time zone by which the times of the job are read and written, such as "
                     "UTC or Region/City"),
    "description": ("TEXT", "the job in one line"),
    "person": ("NAME", "the name of the person whose job it is"),
    "others": ("NAME", "another name that colleagues use for that person. It can be given more "
                       "than once, and the names that are given replace those that were there"),
    "style": ("TEXT", "how you write, in your words on one line, such as: short, no greeting. The "
                      "agent goes by it when it drafts a reply"),
    "looks": ("NUMBER", "how often in a day the agent looks at a conversation of your work chats "
                        "by itself, to draft a reply, from 0 to 100. What you ask for is looked at "
                        "all the same"),
}
"""What the option of a setting takes, unless the setting is on or off, and what it is for."""


def add_parsers(jobs: argparse._SubParsersAction, guarded) -> None:
    """Add the commands to `jobos server job`. `guarded` turns what the records refuse into one line
    on the terminal, as it does for the other commands."""
    show = jobs.add_parser("show", help="what is set for a job: its time zone, its description, "
                                        "and what you are called there")
    which_job.may_be_left_out(show)
    show.add_argument("--json", action="store_true")
    show.set_defaults(run=guarded(_show))

    setting = jobs.add_parser(
        "set", help="set the name of a job, its time zone, its description, and what you are "
                    "called there")
    setting.add_argument("job")
    setting.add_argument("--name", metavar="NAME", help="the name that you see of the job. Its "
                                                        "short name stays as it is")
    for name, kind in KINDS.items():
        if kind.switch:
            setting.add_argument(kind.option, dest=f"set_{name}", choices=("on", "off"),
                                 help=kind.about)
        else:
            value, use = _TAKES[name]
            action = "append" if isinstance(kind.empty, list) else "store"
            also = ["--timezone"] if name == "zone" else []
            setting.add_argument(kind.option, *also, dest=f"set_{name}", action=action,
                                 metavar=value, help=use)
    setting.add_argument("--clear", action="append", default=[], choices=list(_words()),
                         metavar="SETTING", help="take a setting away again: "
                                                 f"{', '.join(_words())}. It can be given more "
                                                 "than once")
    setting.set_defaults(run=guarded(_set), refuse=setting.error)


def _words() -> dict[str, str]:
    """The word by which `--clear` names each setting, which is that of its option."""
    return {kind.option.removeprefix("--"): name for name, kind in KINDS.items()}


def _records() -> Store:
    return Store(run.store_path(paths.prepare(paths.dirs())))


def _show(args: argparse.Namespace) -> int:
    store = _records()
    try:
        job = store.job(args.job)
        found = job_settings.answer(store, args.job)
        by = clock.of(store, args.job)
        looks = store.looks.today(args.job, time.time())["asked_at"] is not None
        bot = store.people.bot(args.job)
    finally:
        store.close()
    if args.json:
        print(json.dumps({"slug": job["slug"], "name": job["name"], **found}, indent=2))
        return 0
    print(f"{job['slug']} ({job['name']})")
    labels = {name: KINDS[name].words.removeprefix("the ") for name in found["settings"]}
    wide = max(map(len, labels.values()))
    for name, value in found["settings"].items():
        # It says nothing to somebody whose agent looks at no chat by itself, unless they set it.
        if name == "looks" and value == KINDS[name].empty and not looks:
            continue
        if value in (None, "", []):
            option = f"{KINDS[name].option} {_TAKES[name][0]}"
            value = f"not set: jobos server job set {args.job} {option}"
        elif name == "zone":
            value += (f", where it is {by.written(time.time(), '%H:%M')} now" if by.known else
                      ", whose rules this computer does not know")
        elif isinstance(value, list):
            value = ", ".join(value)
        print(f"{labels[name]:{wide}}  {value}")
    for switch in found["switches"]:
        print(KINDS[switch["name"]].told(switch["on"]))
    if bot:
        print(f"the bot in Telegram: @{bot.name} (jobos server bot status {args.job})")
    if by.name and not by.known:
        print(found["lacking"] or by.said())
    return 0


def _set(args: argparse.Namespace) -> int:
    asked = {}
    for name, kind in KINDS.items():
        given = getattr(args, f"set_{name}")
        if given is not None:
            asked[name] = given == "on" if kind.switch else given
    for word in args.clear:
        name = _words()[word]
        if asked.get(name) is not None:
            args.refuse(f"{KINDS[name].option} and --clear {word} are about one setting")
        asked[name] = None
    if not asked and args.name is None:
        args.refuse("nothing to set: name a setting, such as --zone")
    if "style" in asked and hermes_turn.started_this():
        raise ValueError(job_settings.STYLE_IS_THEIRS)
    # Looked at first, so that all of the line is set, or nothing.
    called = None if args.name is None else job_settings.checked_name(args.job, args.name)
    store = _records()
    try:
        store.job(args.job)         # refuses a job that is not there
        differ = store.job_settings.change(args.job, asked, "command")
        renamed = called is not None and store.job_settings.rename(args.job, called, "command")
        now = store.job_settings.all(args.job)
        lacking = clock.of(store, args.job).lacking() if asked.get("zone") else None
    finally:
        store.close()
    cleared = [name for name in differ
               if asked[name] is None or not KINDS[name].switch and now[name] == KINDS[name].empty]

    def said(name: str) -> str:
        """A setting that differs now. Whoever turns a switch on for what was recorded before waits
        in vain where it holds for what comes later alone."""
        told, since = KINDS[name].told(now[name]), KINDS[name].since
        return f"{told} {since}" if since and now[name] else told

    set_now = [job_settings.ITS_NAME] if renamed else []
    set_now += [said(name) for name in differ if name not in cleared]
    for what, those in (("Set", set_now), ("Cleared", [said(name) for name in cleared])):
        if those:
            print(f"{what} for {args.job}: {', '.join(those)}.")
    if not differ and not renamed:
        print(f"Nothing to change for {args.job}: it is all set so.")
    if lacking:
        print(lacking)
    if any(KINDS[name].daily and now[name] for name in asked):
        if hinders := agent_state.hinders(agent_state.told(paths.dirs(), args.job)):
            print(hinders)
    return 0
