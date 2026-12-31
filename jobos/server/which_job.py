"""Which job a command means.

A person knows a job by the name that they gave it, which is the title of its pages. The records
know it by its short name. The commands take both. What was typed becomes the short name once,
before a command does anything, so the short name alone is what it works with, prints and writes
into the settings of an agent.

This is for the commands on the server's own computer, which the owner of the records runs: where
there is no such job, they say which there are. A paired computer and a program that asks over the
network are never told of another job. They ask `Store.job`, which takes the short name alone.
"""

from __future__ import annotations

import argparse

from jobos import paths
from jobos.server import run
from jobos.server.store import Store, StoreError

MOST = 10
"""So many jobs are named at the most where the one that was typed is not among them."""

_ADDS_ONE = "`jobos server job add NAME` adds one."


def may_be_left_out(command: argparse.ArgumentParser) -> None:
    """Add the job to a command that shows something, does nothing else and has no other word. It
    takes the only job that there is where none is typed. A command that deletes, sends, pairs or
    changes something, or can with an option, has the person say for which job."""
    command.add_argument("job", nargs="?", help="the job, by its short name or its name (default: "
                                                "the only one there is)")
    command.set_defaults(without_a_job=command)


def settle(args: argparse.Namespace) -> None:
    """Put the short name of the job that a command is for in the place of what was typed, or of
    nothing where the job may be left out. Raises `StoreError` as `known` does."""
    if getattr(args, "job", None) is not None:
        args.job = known(args.job)
    elif command := getattr(args, "without_a_job", None):
        jobs = _jobs()
        if not jobs:
            raise StoreError("no_job", f"there is no job yet: {_ADDS_ONE}")
        if len(jobs) > 1:
            command.error(f"the job is missing: `{command.prog} JOB`. {_there_are(jobs)}")
        args.job = jobs[0]["slug"]


def known(typed: str) -> str:
    """The short name of the job that `typed` means, from the records of the server on this
    computer. Raises `StoreError`, with a sentence for the person, where they have no such job or
    cannot be opened, and where this account has no server here."""
    return meant(typed, _jobs())


def _jobs() -> list[dict]:
    records = run.store_path(paths.dirs())
    try:
        # `Store` would make the file where there is none. Any other error, as that of a
        # directory which is closed to this account, says no such thing and is `cli.main`'s.
        records.stat()
    except FileNotFoundError:
        raise StoreError("no_records", (
            f"this account has no JobOS server on this computer, since {records} does not exist; "
            "run this on the computer that runs the server, as the account that owns it.")) \
            from None
    store = Store(records)      # records that cannot be opened are refused
    try:
        return store.jobs()
    finally:
        store.close()


def meant(typed: str, jobs: list[dict]) -> str:
    """The short name of the one of `jobs` that has `typed` for its short name or else, whatever its
    capitals and the blanks around and between its words, for its name. Raises `StoreError` where
    that is none of them, or more than one."""
    if any(job["slug"] == typed for job in jobs):
        return typed
    of_that_name = [job for job in jobs if _plain(job["name"]) == _plain(typed)]
    if len(of_that_name) > 1:
        raise StoreError("no_job", f"more than one job is called {typed}: {_row(of_that_name)}. "
                                   "Type the short name of the one that you mean.")
    if not of_that_name:
        raise StoreError("no_job", f"there is no job called {typed}. {_there_are(jobs)}")
    return of_that_name[0]["slug"]


def _plain(name: str) -> str:
    return " ".join(name.split()).casefold()


def _there_are(jobs: list[dict]) -> str:
    """Which jobs there are, in a sentence."""
    if not jobs:
        return f"There is none yet: {_ADDS_ONE}"
    if len(jobs) == 1:
        return f"Your job is {_row(jobs)}."
    if len(jobs) > MOST:
        return (f"Your jobs are {', '.join(map(_called, jobs[:MOST]))} and more: `jobos server job "
                "list` shows them all.")
    return f"Your jobs are {_row(jobs)}."


def _row(jobs: list[dict]) -> str:
    *before, last = map(_called, jobs)
    return f"{', '.join(before)} and {last}" if before else last


def _called(job: dict) -> str:
    """A job as a command takes it, with the name that it was given where that is another."""
    return job["slug"] if job["name"] == job["slug"] else f"{job['slug']} (\"{job['name']}\")"
