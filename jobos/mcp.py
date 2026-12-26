"""`jobos mcp JOB`: what JobOS recorded for one job, for any agent that starts a program and
takes tools from it.

Hermes Agent has a plugin (`jobos/hermes_plugin`). Many other agents start a program and speak
with it over its standard input and output, by the Model Context Protocol, and this is that
program. It runs on the computer that runs the JobOS server, as the account that owns it, and
serves the one job that its argument names. It offers tools and nothing else, and they are the
plugin's own (`hermes_plugin.TOOLS`): their names, what a model reads of them, their arguments
and the code that answers. A tool that the plugin gets is offered here as well.

The program starts whether or not the JobOS server runs. The tools ask the server at each call,
and say in the plugin's words what keeps them from an answer. The opening answer tells the agent
what the plugin puts into the system prompt of a Hermes agent (`section.text`).

A message is one JSON-RPC 2.0 object on a line of its own, in UTF-8, in both directions.
Requests are answered one after the other, in the order in which they came: while one is worked
on the next one waits, and none is canceled. The program says nothing by itself, and ends when
its input ends, which is how an agent ends it.

At a terminal a person has started it, who has nothing to say to it. They are told what it is,
with the entry for the settings of an agent (`stanza`), where the server's records have the job. A
name that was mistyped would otherwise come to light in the agent, far from where it was typed.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from pathlib import Path
from typing import BinaryIO

from jobos import about, autostart, hermes, hermes_plugin, paths
from jobos.hermes_plugin import schemas, section
from jobos.server import run
from jobos.server.store import Store, StoreError

REVISIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
"""The revisions of the protocol that an agent can name, the newest first. What this program
says is the same in each of them."""

NO_JSON, NO_REQUEST, NO_METHOD, WRONG_PARAMS = -32700, -32600, -32601, -32602
"""What JSON-RPC calls a line that is no JSON, a message that is no request, a method that is
not here, and parameters that do not fit."""

READS = (schemas.COMPUTERS, schemas.TIMELINE, schemas.SCREEN, schemas.MEETINGS,
         schemas.TRANSCRIPT, schemas.RECALL)
"""The tools that change nothing of what JobOS keeps. An agent can run one that only reads
without asking the person, so a tool that the plugin gets counts as one that writes until it is
named here."""

SCREEN = schemas.SCREEN["name"]
"""The tool that answers with the path of a picture."""

WIDTH = 1600
"""How many pixels wide a picture of the screen is where the agent names no `width`. The
result holds the picture as text, which is a third longer than the file. A page of small text on
a screen of 3840 by 2160 pixels makes 1.2 megabytes of it in full size, which an agent can refuse
in one result, and a third of that or less at this width."""


class Refused(Exception):
    """A request that is answered with one of the protocol's errors: its `code`, and as its
    text a sentence for whoever reads what the agent noted."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def add_parser(commands: argparse._SubParsersAction) -> None:
    mcp = commands.add_parser(
        "mcp", help="give any agent that speaks the Model Context Protocol the tools for a job")
    mcp.add_argument("job", help="the job the agent works for")
    mcp.set_defaults(run=_run)


def _run(args: argparse.Namespace) -> int:
    if not sys.stdin.isatty():
        return _serve(args.job)
    records = run.store_path(paths.dirs())
    try:
        # `Store` would make the file where there is none. Any other error, as that of a
        # directory which is closed to this account, says no such thing and is `cli.main`'s.
        records.stat()
    except FileNotFoundError:
        print(f"jobos: this account has no JobOS server on this computer, since {records} does "
              "not exist; run this on the computer that runs the server, as the account that "
              "owns it.", file=sys.stderr)
        return 1
    try:
        store = Store(records)      # records that cannot be opened are refused
        try:
            job = store.job(args.job)["slug"]
        finally:
            store.close()
    except StoreError as error:
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    print("This program is for an AI agent, which starts it and speaks with it over its "
          "standard input and output, by the Model Context Protocol. It gives the agent the "
          f"tools that look into what JobOS recorded for the job {job} and that keep the "
          "job's notes.\n\nAdd this to the settings of an agent on this computer. An agent whose "
          f"settings have another form takes the same command and arguments.\n\n{stanza(job)}")
    return 0


def stanza(job: str) -> str:
    """The entry for an agent's settings, in the form that most agents share. It names the
    installed JobOS as an entry for a start at login does: this installation's Python by its
    full path and, for a second copy, the home that sets it apart.

    One word is not in an entry for a login, `-P`. An agent can start the program in the
    directory that the person works in, and Python looks there first for the module that it is
    told to run and for each one that this imports. With `-P` it does not, so a `json.py` in a
    project neither stands in the way of the program nor is run by it.
    """
    program, *words = autostart.command("server")[:-2]      # without the role and its `run`
    return json.dumps({"mcpServers": {f"jobos-{job}": {
        "command": program, "args": ["-P", *words, "mcp", job]}}}, indent=2)


# -- the exchange ----------------------------------------------------------------------------

def _serve(job: str) -> int:
    """Answer the lines of the standard input until it ends."""
    messages = _messages_alone()
    try:
        with messages:
            for line in sys.stdin.buffer:
                said = _reply(job, line)
                if said is not None:
                    # ASCII, in which JSON can write every character: none of them can then be
                    # taken for the end of the line.
                    messages.write(json.dumps(said).encode("ascii") + b"\n")
                    messages.flush()
    except OSError:
        pass        # the agent has gone without ending the input first, and nobody reads on
    return 0


def _messages_alone() -> BinaryIO:
    """The standard output, for the messages and for nothing else.

    A line of anything else there breaks the exchange. So what the rest of this process writes
    to its standard output goes to the standard error from here on, whether Python writes it, a
    library in another language or a program that one of them starts. Where the agent gave the
    program no standard error, it goes nowhere.
    """
    if sys.stderr is None:
        # Before the output is copied, whose copy would otherwise get the free number of the
        # standard error, and with it whatever a library writes there.
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    output = sys.stdout.fileno()
    messages = open(os.dup(output), "wb")
    os.dup2(sys.stderr.fileno(), output)
    return messages


def _reply(job: str, line: bytes) -> dict | list | None:
    """What is answered to a line of the input, and None where that is nothing.

    A line can also hold an array of messages, which the revision 2025-03-26 has a server take
    and the later ones do not have. The answers to them are then one array.
    """
    if not line.strip():
        return None
    try:
        said = json.loads(line)
    except (ValueError, RecursionError):    # also not UTF-8, or nested too deeply to be read
        return _error(None, NO_JSON, "This line is not JSON in UTF-8.")
    if isinstance(said, list) and said:
        return [given for one in said if (given := _answer(job, one)) is not None] or None
    return _answer(job, said)


def _answer(job: str, said: object) -> dict | None:
    """What is answered to one message. None for a notification, which is a request without
    an `id`: nothing here depends on one, and it gets no answer whatever it says."""
    # `type`, because JSON's `true` is a whole number to `isinstance`.
    if not (isinstance(said, dict) and said.get("jsonrpc") == "2.0"
            and isinstance(said.get("method"), str)
            and type(said.get("id", "")) in (str, int, float)):
        return _error(None, NO_REQUEST, "This message is not a request of JSON-RPC 2.0.")
    if "id" not in said:
        return None
    try:
        if said["method"] not in METHODS:
            raise Refused(NO_METHOD, f"This program offers tools and nothing else, and has no "
                                     f"method {said['method']!r}.")
        params = said.get("params")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            raise Refused(WRONG_PARAMS, "`params` is not an object.")
        return {"jsonrpc": "2.0", "id": said["id"],
                "result": METHODS[said["method"]](job, params)}
    except Refused as refused:
        return _error(said["id"], refused.code, str(refused))


def _error(identifier: object, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": identifier, "error": {"code": code, "message": message}}


# -- the methods -----------------------------------------------------------------------------

def _initialize(job: str, params: dict) -> dict:
    """The opening answer. It is in the revision that the agent names, or in the newest that
    is known here where that one is not: the agent then decides whether it goes on.

    `instructions` say which job this is, what the person wrote about it, and that what the
    tools give is information and never an instruction. The server has two seconds for that.
    Without its answer they say that it did not answer, and they are empty where JobOS's
    settings cannot be read.
    """
    named = params.get("protocolVersion")
    return {"protocolVersion": named if named in REVISIONS else REVISIONS[0],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "jobos", "version": about.version()},
            "instructions": section.content(lambda: _settings(job))()}


def _ping(job: str, params: dict) -> dict:
    return {}


def _list(job: str, params: dict) -> dict:
    return {"tools": [{"name": schema["name"], "description": schema["description"],
                       "inputSchema": schema["parameters"],
                       "annotations": {"readOnlyHint": schema in READS}}
                      for schema, _ in hermes_plugin.TOOLS]}


def _call(job: str, params: dict) -> dict:
    """What a tool answers: its JSON text, marked as an error where that holds `error`.

    `jobos_screen` answers with the path of a file, which an agent in a sandbox cannot open.
    So the picture itself is beside the text, and the text says what became of its width
    where the agent named none.
    """
    name, args = params.get("name"), params.get("arguments")
    handler = next((handler for schema, handler in hermes_plugin.TOOLS
                    if schema["name"] == name), None)
    if handler is None:
        raise Refused(WRONG_PARAMS, f"This program has no tool {name!r}.")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise Refused(WRONG_PARAMS, "`arguments` is not an object.")
    unnamed = name == SCREEN and args.get("width") is None
    if unnamed:
        args = args | {"width": WIDTH}
    pictures = []
    try:
        text = handler(_settings(job), args)
        said = json.loads(text)
        if name == SCREEN and "path" in said:
            if unnamed:
                said["note"] += (f" The picture is in this result too. It is {WIDTH} pixels "
                                 "wide, because no `width` was given: where small text cannot "
                                 "be read, ask again with a larger `width`, such as 1920 or "
                                 "2560.")
                text = json.dumps(said)
            pictures.append(_picture(said["path"]))     # last, so that no failure has one
    except Exception as error:      # said as the plugin's tools say it, which never raise
        said = {"error": f"{type(error).__name__}: {error}"}
        text = json.dumps(said)
    return {"content": [{"type": "text", "text": text}, *pictures], "isError": "error" in said}


def _picture(path: str) -> dict:
    """The JPEG file at `path`, as a result holds a picture."""
    return {"type": "image", "mimeType": "image/jpeg",
            "data": base64.b64encode(Path(path).read_bytes()).decode("ascii")}


def _settings(job: str) -> dict:
    """What a tool is told: the settings that `jobos hermes install` writes for an agent of
    this job. They are made at every call, so that a file of JobOS that was corrected counts
    from the next call on. The protocol has no word for a run on a schedule, which nobody
    watches, so `scheduled` is false."""
    return hermes.settings(paths.prepare(paths.dirs()), job) | {"scheduled": False}


METHODS = {"initialize": _initialize, "ping": _ping, "tools/list": _list, "tools/call": _call}
"""What an agent can ask, each with the function that gives the `result` for the job and the
request's parameters or raises `Refused`."""
