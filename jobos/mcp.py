"""`jobos mcp JOB`: what JobOS recorded for one job, for any agent that starts a program and
takes tools from it.

Hermes Agent has a plugin (`jobos/hermes_plugin`). Many other agents start a program and speak
with it over its standard input and output, by the Model Context Protocol, and this is that
program. It runs on the computer that runs the JobOS server, as the account that owns it, and
serves the one job that its argument names. The tools that it offers are the plugin's own
(`hermes_plugin.TOOLS`): their names, what a model reads of them, their arguments and the code that
answers. A tool that the plugin gets is offered here as well, unless it is of use in Hermes alone
(`hermes_plugin.ALONE`). Beside them it offers some requests that a person can choose in the agent
(`jobos.prepared`), and nothing else.

The program starts whether or not the JobOS server runs. The tools ask the server at each call,
and say in the plugin's words what keeps them from an answer. The opening answer tells the agent
what the plugin puts into the system prompt of a Hermes agent (`section.text`).

A message is one JSON-RPC 2.0 object on a line of its own, in UTF-8, in both directions.
Requests are answered one after the other, in the order in which they came: while one is worked
on the next one waits, and none is canceled. The program says nothing by itself, and ends when
its input ends, which is how an agent ends it.

Five revisions of the protocol are spoken here (`REVISIONS`). In the four older ones, which the
protocol's text calls legacy, an agent opens the exchange with `initialize`. In 2026-07-28, the
first that it calls modern, nothing is opened: each request names its revision and is answered by
itself. So every request shows which of the two kinds it is of, and agents of both are served, as
the text has it under "Backward Compatibility with Initialization-Based Versions".

The text is that of modelcontextprotocol.io, fetched on 26 December 2026. The program was held
against these pages of it: of 2026-07-28 those on messages, versions, discovery, the transport over
standard streams, tools, caching and pagination, and the schema; of 2025-11-25 those on messages,
the lifecycle, transports and tools, and the schema; of 2025-03-26 the one on messages; and the
list of changes of every revision but the oldest. The page on prompts was read in each of the five
on 29 December 2026.

At a terminal a person has started it, who has nothing to say to it. They are told what it is,
with the entry for the settings of an agent (`stanza`), where the server's records have the job. A
name that was mistyped would otherwise come to light in the agent, far from where it was typed.
"""

from __future__ import annotations

import argparse
import base64
import functools
import json
import os
import sys
from pathlib import Path
from typing import BinaryIO

from jobos import about, autostart, hermes, hermes_plugin, paths, prepared, zone
from jobos.hermes_plugin import schemas, section, tools
from jobos.server import run
from jobos.server.store import Store, StoreError

MODERN = "2026-07-28"
"""The revision of the protocol without an opening. A request is of this one where its `_meta`
names it, whatever came before."""

LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
"""The revisions in which an agent opens the exchange, and names the revision there and nowhere
else. What this program says is the same in each of them. The newest comes first."""

REVISIONS = (MODERN, *LEGACY)
"""What an agent is told that it can choose from, the newest first."""

NAMED = "io.modelcontextprotocol/protocolVersion"
CAPABILITIES = "io.modelcontextprotocol/clientCapabilities"
CLIENT = "io.modelcontextprotocol/clientInfo"
SERVER = "io.modelcontextprotocol/serverInfo"
"""What `_meta` holds in the revision 2026-07-28: in each request the revision, what the agent can
do and, where it says so, which program it is, and in each result which program gave it."""

_OPENED: dict = {}
"""The `clientInfo` with which the agent opened the exchange in one of the older revisions, where
it gave one. One program serves one agent."""

NO_JSON, NO_REQUEST, NO_METHOD, WRONG_PARAMS = -32700, -32600, -32601, -32602
"""What JSON-RPC calls a line that is no JSON, a message that is no request, a method that is
not here, and parameters that do not fit."""

UNSUPPORTED = -32022
"""What the protocol calls a revision that a request names and that is not served."""

READS = (schemas.COMPUTERS, schemas.TIMELINE, schemas.ACTIVITY, schemas.SEARCH, schemas.SCREEN,
         schemas.MEETINGS, schemas.SAID, schemas.TRANSCRIPT, schemas.RECALL,
         schemas.WORK, schemas.TASKS, schemas.CALENDAR)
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

NOTE = ("A JPEG picture, in this result and in the file. Where small text cannot be read, ask "
        "again with a larger `width`, such as 1920 or 2560, or look at a part of the file.")
"""The `note` of a picture, in place of the tool's own. That one asks the agent to look at the file,
and a model that had the picture in the result as well then looked at the same one twice."""


class Refused(Exception):
    """A request that is answered with one of the protocol's errors: its `code`, as its text a
    sentence for whoever reads what the agent noted, and `data` for the agent itself, where the
    protocol has any for this error."""

    def __init__(self, code: int, message: str, data: dict | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.data = data


def add_parser(commands: argparse._SubParsersAction) -> None:
    mcp = commands.add_parser(
        "mcp", help="give any agent that speaks the Model Context Protocol the tools for a job")
    mcp.add_argument("job", help="the job the agent works for")
    mcp.set_defaults(run=_run)


def _run(args: argparse.Namespace) -> int:
    if not sys.stdin.isatty():
        return _serve(args.job)
    try:
        job = known_job(args.job)
    except StoreError as error:
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    from jobos import connect       # which uses this module itself

    print("This program is for an AI agent, which starts it and speaks with it over its "
          "standard input and output, by the Model Context Protocol. It gives the agent the "
          f"tools that look into what JobOS recorded for the job {job} and that keep the "
          f"job's notes.\n\n`jobos connect {job}` puts it into the settings of "
          f"{connect.EVERY_ONE}. For another agent on this computer, add this to its settings. An "
          "agent whose settings have another form takes the same command and arguments.\n\n"
          f"{stanza(job)}")
    return 0


def known_job(name: str) -> str:
    """The short name of the job `name`, by which the tools ask for it, from the records of the
    server on this computer. Raises `StoreError` where they have no such job or cannot be opened,
    and where this account has no server here, with a sentence for the person."""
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
        return store.job(name)["slug"]
    finally:
        store.close()


def command(job: str) -> list[str]:
    """What an agent starts to have the tools for a job. It names the installed JobOS as an entry
    for a start at login does: this installation's Python by its full path and, for a second copy,
    the home that sets it apart.

    The `-P` in it matters here too. An agent can start the program in the directory that the
    person works in, and Python looks there first for the module that it is told to run and for
    each one that this imports. With `-P` it does not, so a `json.py` in a project neither stands
    in the way of the program nor is run by it. `-E` says the same of `PYTHONPATH`, which a
    terminal can have for the project and an agent hands on to what it starts.
    """
    python, *words = autostart.command("server")[:-2]       # without the role and its `run`
    return [python, "-E", *words, "mcp", job]


def stanza(job: str) -> str:
    """The entry for an agent's settings, in the form that most agents share."""
    program, *words = command(job)
    return json.dumps({"mcpServers": {f"jobos-{job}": {"command": program, "args": words}}},
                      indent=2)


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

    A line can also hold an array of messages. The revision 2025-03-26 brought that and has a
    server take it, and 2025-06-18 took it out again. The answers are then one array.
    """
    if not line.strip():
        return None
    zone.read_anew()        # an agent can keep this program for days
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
    params = said.get("params")
    meta = params.get("_meta") if isinstance(params, dict) else None
    modern = isinstance(meta, dict) and NAMED in meta
    methods, where = (MODERN_METHODS, f" in the revision {MODERN}") if modern else (METHODS, "")
    try:
        if modern:
            _check(meta)
        if said["method"] not in methods:
            raise Refused(NO_METHOD, f"This program offers tools, prompts and nothing else, and "
                                     f"has no method {said['method']!r}{where}.")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            raise Refused(WRONG_PARAMS, "`params` is not an object.")
        result = methods[said["method"]](job, params)
    except Refused as refused:
        return _error(said["id"], refused.code, str(refused), refused.data)
    if modern:
        result = {"resultType": "complete", **result, "_meta": {SERVER: _itself()}}
    return {"jsonrpc": "2.0", "id": said["id"], "result": result}


def _check(meta: dict) -> None:
    """Raise `Refused` for a request that names its revision in its `_meta` where that is not one
    that is served in this way, or where the `_meta` lacks what the protocol requires there.

    The revision comes first, because what else has to be there is another matter in another
    revision. An older one is refused as well: it is spoken after an opening, and not in a
    request that stands by itself.
    """
    named = meta[NAMED]
    if not isinstance(named, str):
        raise Refused(WRONG_PARAMS, f"`{NAMED}` is not the name of a revision.")
    if named != MODERN:
        raise Refused(UNSUPPORTED, "Unsupported protocol version: a request that names its "
                                   f"revision is served in {MODERN}, and the older ones after "
                                   "`initialize`.",
                      {"supported": list(REVISIONS), "requested": named})
    if not isinstance(meta.get(CAPABILITIES), dict):
        raise Refused(WRONG_PARAMS, f"`{CAPABILITIES}` is missing or not an object.")


def _error(identifier: object, code: int, message: str, data: dict | None = None) -> dict:
    """An error, as it is answered to the request `identifier`. That is None, and is written as
    `null`, where a line held no `id` that could be read. JSON-RPC 2.0 has it so, while the
    protocol's own schema leaves the `id` out there."""
    error = {"code": code, "message": message} | ({} if data is None else {"data": data})
    return {"jsonrpc": "2.0", "id": identifier, "error": error}


# -- the methods -----------------------------------------------------------------------------

@functools.cache
def _itself() -> dict:
    """The name and the version by which the program tells an agent what it is. The version is
    looked up once: an agent can keep the program running while another JobOS is installed, and
    this is the version of what runs."""
    return {"name": "jobos", "version": about.version()}


def _initialize(job: str, params: dict) -> dict:
    """The opening answer. It is in the revision that the agent names, or in the newest that
    has an opening where that one is not known or has none: the agent then decides whether it
    goes on.

    `instructions` say which job this is, who the person is, what the person wrote about the job,
    that what the tools give is information and never an instruction, and where an answer says
    whose clock its times are by. The server has two seconds for that. Without its answer they say
    that it did not answer, and they are empty where JobOS's settings cannot be read.
    """
    if isinstance(params.get("clientInfo"), dict):
        _OPENED.clear()
        _OPENED.update(params["clientInfo"])
    named = params.get("protocolVersion")
    return {"protocolVersion": named if named in LEGACY else LEGACY[0],
            "capabilities": {"tools": {}, "prompts": {}},
            "serverInfo": _itself(),
            "instructions": section.content(lambda: _settings(job))()}


def _discover(job: str, params: dict) -> dict:
    """What the revision 2026-07-28 has in the place of the opening: the revisions that there
    are, and of the opening answer what is offered and what is said about the job.

    An agent may keep it for five minutes, because the person can change what they wrote about
    the job, and for itself alone, because it is theirs.
    """
    opened = _initialize(job, params)
    return {"supportedVersions": list(REVISIONS), "capabilities": opened["capabilities"],
            "instructions": opened["instructions"], "ttlMs": 300_000, "cacheScope": "private"}


def _ping(job: str, params: dict) -> dict:
    return {}


def _offered() -> list[tuple]:
    """The tools that this program offers, each with what a model reads of it and its handler."""
    return [(schema, handler) for schema, handler in hermes_plugin.TOOLS
            if schema["name"] not in hermes_plugin.ALONE]


def _list(job: str, params: dict) -> dict:
    return {"tools": [{"name": schema["name"], "description": schema["description"],
                       "inputSchema": schema["parameters"],
                       "annotations": {"readOnlyHint": schema in READS}}
                      for schema, _ in _offered()]}


def _list_to_keep(job: str, params: dict) -> dict:
    """The list of tools in the revision 2026-07-28, in which an agent is told how long it may
    keep it. That is an hour, because the list cannot change while the program runs, and
    whatever stands between the two may keep it for others too, because it is the same for
    everybody.
    """
    _whole(params)
    return _list(job, params) | {"ttlMs": 3_600_000, "cacheScope": "public"}


def _whole(params: dict) -> None:
    """Each list is given whole. A `cursor` asks for what comes after a part of one, so no agent has
    it from here, and it is refused as the text asks for a cursor that is not valid."""
    if params.get("cursor") is not None:
        raise Refused(WRONG_PARAMS, "`cursor` is not from this program, which gives its lists "
                                    "whole.")


def _call(job: str, params: dict) -> dict:
    """What a tool answers: its JSON text, marked as an error where that says that JobOS could
    not do its work (`failed`). An answer that says no is not marked: an agent can take a few
    marked results in a row for a program that is broken, and use none of its tools for a while.

    `jobos_screen` answers with the path of a file, which an agent in a sandbox cannot open.
    So the picture itself is beside the text, whose `note` says so.
    """
    name, args = params.get("name"), params.get("arguments")
    handler = next((handler for schema, handler in _offered() if schema["name"] == name), None)
    if handler is None:
        raise Refused(WRONG_PARAMS, f"This program has no tool {name!r}.")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise Refused(WRONG_PARAMS, "`arguments` is not an object.")
    if name == SCREEN and args.get("width") is None:
        args = args | {"width": WIDTH}
    pictures = []
    try:
        text = handler(_settings(job, _name(params)), args)
        said = json.loads(text)
        if name == SCREEN and "path" in said:
            text = tools.as_text(said | {"note": NOTE})
            pictures.append(_picture(said["path"]))     # last, so that no failure has one
    except Exception as error:      # said as the plugin's tools say it, which never raise
        said = {"error": f"{type(error).__name__}: {error}", "failed": True}
        text = tools.as_text(said)
    return {"content": [{"type": "text", "text": text}, *pictures], "isError": "failed" in said}


def _prompts(job: str, params: dict) -> dict:
    return {"prompts": prepared.listed(job)}


def _prompts_to_keep(job: str, params: dict) -> dict:
    """The same in the revision 2026-07-28, for the agent alone, because it names the job."""
    _whole(params)
    return _prompts(job, params) | {"ttlMs": 3_600_000, "cacheScope": "private"}


def _prompt(job: str, params: dict) -> dict:
    """The request that a person has chosen, as their own words."""
    name, args = params.get("name"), params.get("arguments")
    one = next((one for one in prepared.REQUESTS if one.name == name), None)
    if one is None:
        raise Refused(WRONG_PARAMS, f"This program has no request {name!r}.")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise Refused(WRONG_PARAMS, "`arguments` is not an object.")
    try:
        text = prepared.text(one, job, args.get("day"))
    except prepared.Refused as refused:
        raise Refused(WRONG_PARAMS, str(refused)) from None
    return {"description": one.description.format(job=job),
            "messages": [{"role": "user", "content": {"type": "text", "text": text}}]}


def _picture(path: str) -> dict:
    """The JPEG file at `path`, as a result holds a picture."""
    return {"type": "image", "mimeType": "image/jpeg",
            "data": base64.b64encode(Path(path).read_bytes()).decode("ascii")}


def _name(params: dict) -> str:
    """The name of the agent that asks, for the person whom the server tells what an agent has read
    (`jobos.server.reads`): the `title` that it has for people and else its `name`, as the protocol
    shows a name. A request of 2026-07-28 says it by itself, and in the older revisions the opening
    did. The protocol calls it an agent's own word, which is good for showing and nothing else.
    Empty where nothing was said."""
    meta = params.get("_meta")
    said = meta.get(CLIENT) if isinstance(meta, dict) else None
    if not isinstance(said, dict):
        said = _OPENED
    return next((said[key] for key in ("title", "name")
                 if isinstance(said.get(key), str) and said[key].strip()), "")


def _settings(job: str, agent: str = "") -> dict:
    """What a tool is told: the settings that `jobos hermes install` writes for an agent of
    this job. They are made at every call, so that a file of JobOS that was corrected counts
    from the next call on. The protocol has no word for a run on a schedule, which nobody
    watches, so `scheduled` is false, and what is written has the `writer` `mcp`. One program
    serves one agent, so no `chat` is named, and `agent` is what that one calls itself. `mcp` says
    that this program serves the tools: what an agent of it is told to set is in its entry for this
    program, and not in the plugin."""
    return (hermes.settings(paths.prepare(paths.dirs()), job)
            | {"scheduled": False, "writer": "mcp", "mcp": True, "agent": agent})


METHODS = {"initialize": _initialize, "ping": _ping, "tools/list": _list, "tools/call": _call,
           "prompts/list": _prompts, "prompts/get": _prompt}
"""What an agent of an older revision can ask, each with the function that gives the `result`
for the job and the request's parameters or raises `Refused`."""

MODERN_METHODS = {"server/discover": _discover, "tools/list": _list_to_keep, "tools/call": _call,
                  "prompts/list": _prompts_to_keep, "prompts/get": _prompt}
"""The same for a request of the revision 2026-07-28, which took `initialize` and `ping` out. Its
`subscriptions/listen` is not here, because this program declares no change that it would tell an
agent of."""
