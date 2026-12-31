"""What the tools say where they do not give what was asked for: JobOS could not do its work, or
the answer is no. Each is asked for in both ways in which an agent has the tools, through the
plugin's handler as Hermes calls it and through `jobos mcp`, beside a stand-in for the server. What
the three tools for the words of a job say by themselves is held by the tests of each,
`test_hermes_plugin_words_activity`, `test_hermes_plugin_words_search` and
`test_hermes_plugin_words_said`."""

import json
import os
import socket
import tempfile
import time
import types
import unittest
from datetime import datetime
from typing import NamedTuple
from unittest import mock

from jobos.hermes_plugin import clock, tools
from tests.clock_case import NOBODYS_ZONE
from tests.proof_stand_in import STRANGERS, StandIn, holder
from tests.test_hermes_plugin import BY_MCP, NO_ZONE, local
from tests.test_hermes_plugin_evening import load
from tests.test_hermes_plugin_memory import Telling
from tests.test_mcp_frame import Case
from tests.test_mcp_tools import registered

TOKEN = "the-owner-token-of-tests"
JOB = "/v1/owner/jobs/acme"
CLIENTS = "/v1/owner/clients"

TODAY = "2026-03-14"
"""The day that it is for both ways, unless a test says another."""


def noon(day):
    """The moment of noon on a day, by this computer's clock."""
    return datetime.fromisoformat(f"{day}T12:00:00").timestamp()


TOLD = '''
import json, os, sys
from pathlib import Path
from jobos import cli, hermes

def told(dirs, job):
    return json.loads((Path(os.environ["JOBOS_HOME"]) / "told.json").read_text(encoding="utf-8"))

hermes.settings = told
sys.exit(cli.main())
'''
"""The program, with the settings that a test wrote into a file in the place of JobOS's own."""

LAPTOP = {"id": "c_1", "name": "laptop", "job": "acme", "revoked_at": None, "left_at": None}
TOWER = LAPTOP | {"id": "c_2", "name": "tower"}
MEETING = {"id": "m", "client": "c_1", "start": 1773483300, "end": 1773485100, "long": False,
           "transcript": "ready", "reason": None, "input": "a" * 64}
NOTE = {"id": "n", "kind": "fact", "title": "A fact", "text": "It holds.", "characters": 9,
        "meeting": None, "day": None, "created": 1773483300.0, "changed": 1773483300.0}


def refusal(status, code, message, **more):
    """An error as the server answers it."""
    return status, {"error": code, "message": message, **more}


NO_JOB = refusal(404, "no_job", "there is no job called acme")
NOTHING = refusal(404, "no_picture", "nothing was recorded for this job at that moment")
STOPPED = refusal(404, "no_picture", "the recording had stopped by that moment")
COMES = refusal(404, "no_picture", "the picture of that moment is on its way", coming=True)
DELETED = "what was recorded at that time was deleted at a person's word on "
DAYS = "`days` is a whole number from 1 to 31."
DAYS_OF_NOTES = "`days` is a whole number from 1 to 366."
PART = "`part` is a whole number, 1 or more."
NO_DAY = "`day` is {!r}, which is not a day like 2026-03-14."
NO_MOMENT = "`at` is {!r}, which is not a moment like 2026-03-14T10:17:30."
AT = {"at": "2026-03-14T10:17:30"}

STOPPED_SERVER = ("The JobOS server on this computer does not run, and `jobos server autostart on` "
                  "starts it: tell the person both. `jobos server run` starts it for as long as "
                  "that terminal is open. ")
"""How the sentence about a stopped server begins: with what the agent is to tell the person. A
model that read the command at its end told the person that the server does not run, and no more."""

ENTRY = "in its entry for the MCP server, which `jobos mcp JOB` prints in a terminal."
TAKEN = "`jobos mcp JOB` takes it from the JobOS that this agent's entry for the MCP server names."
"""Where an agent that has the tools by `jobos mcp` is told of its job, and where the other
settings are from. No command that sets the plugin does anything for it."""


NOT_THERE = ("The JobOS server has no job 'acme'. Set this agent's job with: hermes plugins config "
             "jobos")
NOT_THERE_BY_MCP = "The JobOS server has no job 'acme'. Set this agent's job " + ENTRY
"""What every tool says of a job that the server does not have. The server's own words for it name
no place at which the job is set."""


class Row(NamedTuple):
    """One thing that a tool says in the place of what it was asked for. In its texts a name in
    braces stands for what `BothWays.names` has under it."""

    when: str
    said: str
    """The text. One that ends in `...` goes on in words of the system's or of Python's."""
    tool: str = "every"
    args: dict = {}
    settings: dict = {}
    """What the settings hold that differs."""
    answers: dict = {}
    """What the server answers, by the path or by the method and the path."""
    more: dict = {}
    """What the tool's answer has beside its text."""
    by_mcp: str = ""
    """The text by `jobos mcp`, where it is another."""


FAILURES = (
    Row("no file of a running server is there",
        STOPPED_SERVER + "This is according to {gone}.",
        settings={"state_file": "{gone}"}),
    Row("nothing answers where that file says that the server listens",
        STOPPED_SERVER + "This is according to {ended}.",
        "jobos_timeline", settings={"state_file": "{ended}"}),
    Row("that file names an address of another computer",
        "According to {far} the JobOS server listens on 192.0.2.10, which is not a loopback "
        "address, so the JobOS tools sent nothing: they ask the server on this computer only. A "
        "server that listens on 127.0.0.1 or on 0.0.0.0 can be asked; its setting is `listen`.",
        settings={"state_file": "{far}"}),
    Row("what listens there does not show that it holds the owner token", "{unshown}",
        settings={"state_file": "{stranger}"}),
    Row("`server`, which is read without a state file, is no address",
        "The setting `server` is 'tower', which is not an address like http://127.0.0.1:8760.",
        settings={"state_file": "", "server": "tower"}),
    Row("`server` names another computer",
        "The setting `server` is 'http://192.0.2.7:8760', whose host is not a loopback address. "
        "The JobOS tools ask the server on this computer only, at an address like "
        "http://127.0.0.1:8760, and sent nothing. `jobos hermes install` sets it.",
        settings={"state_file": "", "server": "http://192.0.2.7:8760"},
        by_mcp="The setting `server` is 'http://192.0.2.7:8760', whose host is not a loopback "
               "address. The JobOS tools ask the server on this computer only, at an address like "
               "http://127.0.0.1:8760, and sent nothing. " + TAKEN),
    Row("nothing answers at the address in `server`",
        STOPPED_SERVER + "Nothing answers at http://127.0.0.1:{closed} (...",
        "jobos_timeline", settings={"state_file": "", "server": "http://127.0.0.1:{closed}"}),
    Row("`token_file` is empty",
        "The setting `token_file` is empty. `jobos hermes install` sets it.",
        settings={"token_file": ""}, by_mcp="The setting `token_file` is empty. " + TAKEN),
    Row("the token file cannot be read", "The owner token cannot be read from {gone}: ...",
        settings={"token_file": "{gone}"}),
    Row("the token file holds something else",
        "The file {far} does not hold an owner token. The setting `token_file` names the file "
        "that holds the owner token of the JobOS server on this computer, and `jobos hermes "
        "install` sets it.", settings={"token_file": "{far}"},
        by_mcp="The file {far} does not hold an owner token. The setting `token_file` names the "
               "file that holds the owner token of the JobOS server on this computer, and "
               + TAKEN),
    Row("`job` is no text",
        "The setting `job` is not text: Hermes kept the job's short name as a number or as a "
        "switch. `jobos hermes install JOB` writes the name so that it stays text.",
        settings={"job": 7},
        by_mcp="The setting `job` is not text. Set this agent's job " + ENTRY),
    Row("no job is set", "This agent has no job set. Set one with: hermes plugins config jobos",
        settings={"job": ""}, by_mcp="This agent has no job set. Set one " + ENTRY),
    Row("the server does not have the job, and the tool lists its computers", NOT_THERE,
        "jobos_computers", answers={"/v1/owner/jobs": (200, {"jobs": []})},
        by_mcp=NOT_THERE_BY_MCP),
    *(Row("the server does not have the job", NOT_THERE, tool, args, by_mcp=NOT_THERE_BY_MCP,
          answers={(method, JOB + path): NO_JOB}, more={"code": "no_job"})
      for tool, args, method, path in (
          ("jobos_timeline", {}, "GET", "/timeline"),
          ("jobos_activity", {}, "GET", "/activity"),
          ("jobos_search", {"words": "found"}, "GET", "/search"),
          ("jobos_screen", {}, "GET", "/segments"),
          ("jobos_screen", AT, "GET", "/frame"), ("jobos_meetings", {}, "GET", "/meetings"),
          ("jobos_said", {"words": "found"}, "GET", "/said"),
          ("jobos_transcript", {"meeting": "m"}, "GET", "/meetings/m"),
          ("jobos_recall", {}, "GET", "/notes"), ("jobos_recall", {"id": "n"}, "GET", "/notes/n"),
          ("jobos_remember", {"kind": "fact", "title": "A fact", "text": "It holds."}, "POST",
           "/notes"))),
    Row("the server refuses the token", "this request needs the owner token", "jobos_timeline",
        answers={CLIENTS: refusal(401, "unauthorized", "this request needs the owner token")},
        more={"code": "unauthorized"}),
    Row("the server takes the request for one of another computer",
        "the owner is served on this computer only", "jobos_timeline",
        answers={CLIENTS: refusal(403, "owner_is_local",
                                  "the owner is served on this computer only")},
        more={"code": "owner_is_local"}),
    Row("the server fails on the request", "the server failed on this request", "jobos_timeline",
        answers={JOB + "/timeline": refusal(500, "server", "the server failed on this request")},
        more={"code": "server"}),
    Row("the server finds no ffmpeg", "ffmpeg was not found on the server; pictures need it",
        "jobos_screen", AT,
        answers={JOB + "/frame": refusal(
            503, "no_ffmpeg", "ffmpeg was not found on the server; pictures need it")},
        more={"code": "no_ffmpeg"}),
    Row("the server gives a picture up", "cutting the picture took too long", "jobos_screen", AT,
        answers={JOB + "/frame": refusal(504, "timeout", "cutting the picture took too long")},
        more={"code": "timeout"}),
    Row("the server cannot write a note", "the server could not store this", "jobos_remember",
        {"kind": "fact", "title": "A fact", "text": "It holds."},
        answers={JOB + "/notes": refusal(507, "storage", "the server could not store this")},
        more={"code": "storage"}),
    Row("the answer has a status from 500 on and no sentence", "the JobOS server answered 502",
        "jobos_timeline", answers={CLIENTS: (502, b"<html></html>")}, more={"code": "502"}),
    Row("the server ends the connection without an answer",
        "The JobOS server does not answer at http://127.0.0.1:{port} (...", "jobos_timeline",
        answers={CLIENTS: None}),
    Row("the answer is no JSON", "JSONDecodeError: ...", "jobos_timeline",
        answers={CLIENTS: (200, b"<html></html>")}),
    Row("the answer lacks what a server gives", "KeyError: 'stretches'", "jobos_timeline",
        answers={JOB + "/timeline": (200, {})}),
    Row("the job that is set is none that a directory can be named after",
        "The setting `job` is 'Acme', which is not the short name of a job (lower-case letters, "
        "digits and hyphens), so no picture is written under it. Set this agent's job with: "
        "hermes plugins config jobos", "jobos_screen", AT, settings={"job": "Acme"},
        answers={"/v1/owner/jobs/Acme/frame": (200, b"a picture")},
        by_mcp="The setting `job` is 'Acme', which is not the short name of a job (lower-case "
               "letters, digits and hyphens), so no picture is written under it. Set this agent's "
               "job " + ENTRY),
    Row("the server names a pairing that no file can be named after",
        "The server names a computer 'c/1', which is not an identifier that a file can be named "
        "after, so no picture is written.", "jobos_screen", AT | {"computer": "laptop"},
        answers={CLIENTS: (200, {"clients": [LAPTOP | {"id": "c/1"}]}),
                 JOB + "/frame": (200, b"a picture")}),
)
"""Where JobOS could not do its work."""

ANSWERS = (
    Row("the pictures of that time are older than video is kept",
        "the picture of that time is no longer kept; the server's setting keep_video_days says "
        "for how many days video stays", "jobos_screen", AT,
        answers={JOB + "/frame": refusal(
            410, "not_kept", "the picture of that time is no longer kept; the server's setting "
                             "keep_video_days says for how many days video stays")},
        more=AT | {"code": "not_kept", "clock": NO_ZONE}),
    *(Row(f"a person had deleted what was recorded then, and {has}", DELETED + when,
          "jobos_screen", AT,
          answers={JOB + "/clock": (200, {"zone": zone, "known": bool(offsets), "now": noon(TODAY),
                                          "offsets": offsets}),
                   JOB + "/frame": refusal(410, "not_kept", DELETED + when)},
          more=AT | {"code": "not_kept", "clock": said})
      for has, zone, offsets, when, said in (
          ("the job has no time zone", None, [], "2026-03-15 at 09:00 UTC", NO_ZONE),
          ("the server knows the rules of the job's zone", NOBODYS_ZONE, [[0, -12 * 3600]],
           f"2026-03-14 at 21:00 (acme's clock, {NOBODYS_ZONE})",
           f"the job's clock, {NOBODYS_ZONE}"),
          ("the server does not know them", NOBODYS_ZONE, [], "2026-03-15 at 09:00 UTC",
           f"this computer's clock: the JobOS server does not know the rules of {NOBODYS_ZONE}"))),
    Row("several computers were recorded then",
        "More than one computer was recorded at that moment. Name one in `computer`.",
        "jobos_screen", AT,
        answers={CLIENTS: (200, {"clients": [LAPTOP, TOWER]}),
                 JOB + "/frame": refusal(409, "several_clients", "more than one computer "
                                         "recorded then; name one", clients=["c_1", "c_2"])},
        more={"computers": ["laptop", "tower"]}),
    Row("several pairings of one name were recorded then",
        "More than one pairing was recorded at that moment, and their names do not tell them "
        "apart. Give the identifier of one in `computer`.", "jobos_screen", AT,
        answers={CLIENTS: (200, {"clients": [LAPTOP, TOWER | {"name": "laptop"}]}),
                 JOB + "/frame": refusal(409, "several_clients", "more than one computer "
                                         "recorded then; name one", clients=["c_1", "c_2"])},
        more={"computers": ["c_1", "c_2"]}),
    Row("the job has no computer of that name",
        "No computer named 'desk' is recorded for acme.", "jobos_screen", {"computer": "desk"},
        answers={CLIENTS: (200, {"clients": [LAPTOP, TOWER]})},
        more={"computers": ["laptop", "tower"]}),
    Row("two computers have that name",
        "More than one computer is named 'laptop'. Give its identifier instead.", "jobos_screen",
        {"computer": "laptop"},
        answers={CLIENTS: (200, {"clients": [LAPTOP, TOWER | {"name": "laptop"}]})},
        more={"computers": ["c_1", "c_2"]}),
    *(Row("`at` is no moment", NO_MOMENT.format(at), "jobos_screen", {"at": at})
      for at in ("teatime", "2026-02-30T10:00:00")),
    *(Row("`width` is no number", "`width` is a whole number of pixels.", "jobos_screen",
          AT | {"width": width}) for width in ("wide", [], float("inf"))),
    Row("`width` is out of the server's bounds", "width is between 16 and 7680 pixels",
        "jobos_screen", AT | {"width": 8},
        answers={JOB + "/frame": refusal(400, "bad_query",
                                         "width is between 16 and 7680 pixels")},
        more={"code": "bad_query"}),
    *(Row("`day` is no day, or one with which nothing can be reckoned", NO_DAY.format(day), tool,
          more_args | {"day": day})
      for tool, more_args in (("jobos_timeline", {}), ("jobos_meetings", {}),
                              ("jobos_remember", {"kind": "day", "title": "A day",
                                                  "text": "It was recorded."}))
      for day in ("tuesday", "2026-02-30", "0001-01-01", "9999-12-31")),
    *(Row("`days` is no number, or none that is taken", DAYS, tool, {"days": days})
      for tool in ("jobos_timeline", "jobos_meetings")
      for days in ("many", 32, -1, float("inf"))),
    Row("no meeting is named",
        "`meeting` is the identifier of a meeting, as jobos_meetings lists it.",
        "jobos_transcript"),
    Row("the record of a meeting names none",
        "`meeting` is the identifier of a meeting, as jobos_meetings lists it.", "jobos_remember",
        {"kind": "meeting", "title": "A meeting", "text": "It was held."}),
    *(Row("the job has no such meeting",
          f"This job has no meeting {meeting!r}. jobos_meetings lists the meetings and their "
          "identifiers.", tool, more_args | {"meeting": meeting},
          answers={"meetings": refusal(404, "no_meeting", "the job acme has no such meeting")})
      for tool, more_args in (("jobos_transcript", {}), ("jobos_remember", {
          "kind": "meeting", "title": "A meeting", "text": "It was held."}))
      for meeting in ("none", "\ud83d")),
    *(Row("the transcript of the meeting is not there", said, "jobos_transcript",
          {"meeting": "m"}, answers={JOB + "/meetings/m": (200, {
              "meeting": MEETING | {"transcript": stands, "reason": reason}, "turns": []})},
          more={"transcript": stands})
      for stands, reason, said in (
          ("waiting", None, "The transcript of this meeting is not made yet. The JobOS server "
                            "makes it; ask again in a few minutes."),
          ("running", None, "The transcript of this meeting is being made. Ask again in a few "
                            "minutes."),
          ("failed", "The recognizer said no.",
           "The transcript of this meeting could not be made: The recognizer said no. The person "
           "can have it made again with: jobos server transcribe acme m"),
          ("unavailable", "Speech recognition is turned off.",
           "This meeting has no transcript: Speech recognition is turned off."))),
    *(Row("`part` is no number, or none of a part", PART, tool, more_args | {"part": part})
      for tool, more_args in (("jobos_transcript", {"meeting": "m"}), ("jobos_recall", {"id": "n"}))
      for part in ("two", -1, float("inf"))),
    Row("the transcript has no such part",
        "This transcript has 1 part; `part` is a number from 1 to 1.", "jobos_transcript",
        {"meeting": "m", "part": 2},
        answers={JOB + "/meetings/m": (200, {"meeting": MEETING, "turns": []})},
        more={"parts": 1}),
    Row("the note has no such part", "This note has 1 part; `part` is a number from 1 to 1.",
        "jobos_recall", {"id": "n", "part": 2},
        answers={JOB + "/notes/n": (200, {"note": NOTE})}, more={"parts": 1}),
    Row("no such kind of note is kept",
        "`kind` is `brief`, `meeting`, `day`, `fact`, `document`, `preparation`, `decision`, "
        "`constraint`, `commitment`, `question` or `action`.", "jobos_recall", {"kind": "notes"}),
    *(Row("`days` is no number, or none that is taken", DAYS_OF_NOTES, "jobos_recall",
          {"days": days}) for days in ("many", 0, 367, float("inf"))),
    *(Row("the job has no such note",
          f"This job has no note {note!r}. jobos_recall lists the notes and their identifiers.",
          tool, more_args | {"id": note},
          answers={"notes": refusal(404, "no_note", "the job acme has no such note")})
      for tool, more_args in (("jobos_recall", {}), ("jobos_remember", {
          "kind": "fact", "title": "A fact", "text": "It holds."}))
      for note in ("none", "\ud83d")),
    Row("the brief is asked to be written",
        "This tool writes no brief. The brief is put into every chat of this agent, so it is the "
        "person's text alone, and the person writes it with `jobos server brief acme FILE`.",
        "jobos_remember", {"kind": "brief", "title": "A title", "text": "A text."}),
    Row("a document is asked to be written",
        "This tool writes no document. A document is a text that the person adds, with `jobos "
        "server note add acme --kind document FILE`.", "jobos_remember",
        {"kind": "document", "title": "A title", "text": "A text."}),
    Row("no such kind of note is written", "`kind` is `meeting`, `day` or `fact`.",
        "jobos_remember", {"kind": "note", "title": "A title", "text": "A text."}),
    Row("a note lacks its title or its words",
        "`title` and `text` are both needed: a title of one line and the words of the note.",
        "jobos_remember", {"kind": "fact", "title": "A title"}),
    Row("the server does not take a note as it is", "the title is on one line", "jobos_remember",
        {"kind": "fact", "title": "Two\nlines", "text": "A text."},
        answers={JOB + "/notes": refusal(400, "bad_note", "the title is on one line")},
        more={"code": "bad_note"}),
    Row("a fact is to replace a note of another kind", "the note n is of the kind day",
        "jobos_remember", {"kind": "fact", "title": "A title", "text": "A text.", "id": "n"},
        answers={JOB + "/notes": refusal(409, "other_kind", "the note n is of the kind day")},
        more={"code": "other_kind"}),
    Row("a note is longer than a request may be", "this request is at most 384 KiB",
        "jobos_remember", {"kind": "fact", "title": "A title", "text": "A text."},
        answers={JOB + "/notes": refusal(413, "too_large", "this request is at most 384 KiB")},
        more={"code": "too_large"}),
    Row("the server is of a JobOS that does not know the question",
        "there is nothing at this address", "jobos_meetings", more={"code": "not_found"}),
)
"""Where the answer is no: what was asked for is not there, or an argument cannot be read."""


class Beside(Case):
    """The plugin's tools beside a listener that answers as a test tells it to. By its answers the
    job has no time zone, and it is the moment `now`."""

    def setUp(self):
        super().setUp()
        self.where = self.tmp / "temp"      # the temporary directory of whoever has the tools
        self.where.mkdir()
        self.answers, self.now = {}, noon(TODAY)
        self.listener = listener = StandIn(self, holder(TOKEN), other=self.answer)
        stranger = StandIn(self, STRANGERS["a wrong proof"])
        bound = socket.socket()     # it never listens, and no other test gets its port
        self.addCleanup(bound.close)
        bound.bind(("127.0.0.1", 0))
        closed = bound.getsockname()[1]
        token = self.tmp / "owner-token"
        token.write_text(TOKEN + "\n", encoding="utf-8")
        self.names = {"gone": str(self.tmp / "gone"), "closed": closed, "port": listener.port,
                      "unshown": tools.Server._unshown(f"http://127.0.0.1:{stranger.port}",
                                                       str(token), os.name == "nt")}
        for name, host, port in (("running", "127.0.0.1", listener.port),
                                 ("stranger", "127.0.0.1", stranger.port),
                                 ("ended", "127.0.0.1", closed), ("far", "192.0.2.10", 8760)):
            file = self.tmp / f"{name}.json"
            file.write_text(json.dumps({"pid": os.getpid(), "host": host, "port": port}),
                            encoding="utf-8")
            self.names[name] = str(file)
        self.settings = {"job": "acme", "server": "http://127.0.0.1:9", "token_file": str(token),
                         "state_file": self.names["running"]}
        # The plugin keeps what it read of a meeting for as long as its process lives, and a
        # test is a process of its own to the plugin.
        tools.READ.clear()
        self.addCleanup(tools.READ.clear)

    def answer(self, method, path):
        """What the listener answers: by the method and the path, by the path, or for whatever
        lies below `meetings` or `notes` by that word. Otherwise a server without computers, whose
        jobs have no time zone."""
        below = path.removeprefix(JOB + "/").partition("/")[0]
        for key in ((method, path), path, below):
            if key in self.answers:
                return self.answers[key]
        if path == CLIENTS:
            return 200, {"clients": []}
        if path == JOB + "/clock":
            return 200, {"zone": None, "known": False, "now": self.now, "offsets": []}
        return refusal(404, "not_found", "there is nothing at this address")

    def by_the_plugin(self, name, args, **change):
        """What a tool answers with these arguments, with settings that are changed so."""
        with mock.patch.object(tempfile, "tempdir", str(self.where)):
            return json.loads(registered(self.settings | change)[name][2](
                args, task_id="t1", session_id="s1"))


class BothWays(Beside):
    """The tools in the two ways in which an agent has them, with the same settings and one
    temporary directory."""

    def setUp(self):
        super().setUp()
        self.home.mkdir()
        self.agent = self.program(start=("-c", TOLD))
        self.where = self.agent.where
        self.screens = self.where / "jobos-screens"

    def ask(self, name, args, **change):
        """What a tool answers by the plugin and by `jobos mcp`, and whether the result of the
        latter is marked as an error."""
        by_the_plugin = self.by_the_plugin(name, args, **change)
        (self.home / "told.json").write_text(json.dumps(self.settings | change), encoding="utf-8")
        result = self.agent.ask("tools/call", {"name": name, "arguments": args})["result"]
        return by_the_plugin, json.loads(result["content"][0]["text"]), result["isError"]

    def hold(self, row, failed):
        """Hold both answers of a row's tool to the row, and to whether JobOS `failed`."""
        self.answers = row.answers
        settings = {key: value.format(**self.names) if isinstance(value, str) else value
                    for key, value in row.settings.items()}
        for name, args in BY_MCP if row.tool == "every" else ((row.tool, row.args),):
            with self.subTest(row.when, tool=name, args=args):
                by_the_plugin, by_mcp, marked = self.ask(name, args, **settings)
                beside = {"failed": True} if failed else {}
                if name in ("jobos_timeline", "jobos_meetings") and not failed:
                    beside = {"today": TODAY, "clock": NO_ZONE}
                for answer, said in ((by_the_plugin, row.said), (by_mcp, row.by_mcp or row.said)):
                    self.said(answer.pop("error", None), said)
                    self.assertEqual(answer, beside | row.more)
                self.assertIs(marked, failed)

    def said(self, text, expected):
        self.assertIsNotNone(text, "the answer has no `error`")
        if "{" in expected:
            expected = expected.format(**self.names)
        if expected.endswith("..."):
            self.assertEqual(text[:len(expected) - 3], expected[:-3])
        else:
            self.assertEqual(text, expected)


class WhichOfTheTwo(BothWays):
    def test_where_jobos_could_not_do_its_work_the_answer_says_that_it_failed(self):
        for row in FAILURES:
            self.hold(row, True)

    def test_an_answer_that_says_no_is_no_failure(self):
        for row in ANSWERS:
            self.hold(row, False)

    def test_a_moment_before_1970_is_asked_for_also_where_the_system_has_no_time_for_it(self):
        """As on Windows. The server says what it has of that time."""
        def on_windows(seconds):
            if seconds < 0:
                raise OSError(22, "Invalid argument")
            return time.localtime(seconds)

        self.answers = {JOB + "/frame": NOTHING, JOB + "/timeline": (200, {"stretches": []}),
                        JOB + "/meetings": (200, {"meetings": []})}
        for name, args, told in (
                ("jobos_screen", {"at": "1960-01-01T10:00:00"}, {"recorded": False}),
                ("jobos_timeline", {"day": "1960-01-01"}, {"to_day": "1960-01-01"}),
                ("jobos_meetings", {"day": "1960-01-01"}, {"to_day": "1960-01-01"})):
            with self.subTest(tool=name), mock.patch.multiple(
                    clock, LOCALTIME=os.devnull,
                    time=types.SimpleNamespace(time=time.time, localtime=on_windows)):
                answer = self.by_the_plugin(name, args)
                self.assertEqual(answer | told, answer)

    def test_a_transcript_that_was_made_again_while_it_was_read(self):
        turns = [{"start": MEETING["start"], "end": MEETING["end"], "side": "me",
                  "text": "x" * tools.PART_CHARACTERS}] * 2
        path = JOB + "/meetings/m"
        self.answers = {path: (200, {"meeting": MEETING, "turns": turns})}
        by_the_plugin, by_mcp, marked = self.ask("jobos_transcript", {"meeting": "m"})
        self.assertEqual((by_the_plugin["parts"], by_mcp["parts"], marked), (2, 2, False))
        self.answers = {path: (200, {"meeting": MEETING | {"input": "b" * 64}, "turns": turns})}
        said = {"error": "The transcript of this meeting was made again while it was read, "
                         "because more of the meeting's sound arrived. Read it again from part 1."}
        self.assertEqual(self.ask("jobos_transcript", {"meeting": "m", "part": 2}),
                         (said, said, False))

    def test_a_fact_in_a_scheduled_run_is_refused_and_nothing_has_failed(self):
        """Only the plugin knows of such a run."""
        context = Telling(self.settings)
        load(context)
        context.run = {"job_id": "0123456789ab"}
        self.assertEqual(json.loads(context.tools["jobos_remember"][2](
            {"kind": "fact", "title": "A fact", "text": "It holds."})), {
                "error": "The daily pass writes the records of meetings and of days only. A fact "
                         "is written in a chat with the person, and not in a scheduled run."})

    def test_a_picture_that_cannot_be_written_is_a_failure(self):
        self.answers = {JOB + "/frame": (200, b"a picture")}
        self.screens.write_text("no directory", encoding="utf-8")
        for answer in self.ask("jobos_screen", AT)[:2]:
            self.assertTrue(answer.pop("error").startswith("FileExistsError: "))
            self.assertEqual(answer, {"failed": True})
        self.assertIs(self.ask("jobos_screen", AT)[2], True)

    @unittest.skipUnless(os.name == "posix", "a link of this kind needs rights on Windows")
    def test_a_directory_for_pictures_that_is_not_this_accounts_is_a_failure(self):
        self.answers = {JOB + "/frame": (200, b"a picture")}
        self.screens.symlink_to(self.tmp, target_is_directory=True)
        said = {"error": f"{self.screens} is not a directory of this account, so no picture is "
                         "written there. Remove it, or have its owner remove it.",
                "failed": True}
        self.assertEqual(self.ask("jobos_screen", AT), (said, said, True))


class Letters(unittest.TestCase):
    """The text of an answer, before anything reads the JSON in it."""

    def test_those_of_another_script_stand_as_they_are(self):
        words = "\u0417\u0430\u043a\u0430\u0437 14, \u4e2d\u56fd, caf\u00e9 \U0001f600"

        def raising(error):
            raise error(words)

        self.assertEqual(tools.answering(lambda settings, args: {"text": words})({}, {}),
                         f'{{"text": "{words}"}}')
        for error in (tools.No, tools.Failed, ValueError):
            with self.subTest(error=error):
                handler = tools.answering(lambda settings, args, error=error: raising(error))
                self.assertIn(words, handler({}, {}))

    def test_half_of_a_pair_becomes_a_question_mark(self):
        """A file name on Linux can have one, and an answer with it could not be sent on."""
        answer = tools.answering(lambda settings, args: {"text": "a \ud83d b"})({}, {})
        self.assertEqual(answer.encode("utf-8"), b'{"text": "a ? b"}')


class WithoutARecording(BothWays):
    """A moment at which nothing was recorded is an answer, and holds no error."""

    def test_three_moments_in_a_row_leave_no_result_marked(self):
        """An agent can stop asking a program for a while after three failures in a row, and all
        of its tools with it."""
        for said in (NOTHING, STOPPED):
            self.answers = {JOB + "/frame": said}
            for at, read in (("2026-03-14T10:17:30", "2026-03-14T10:17:30"),
                             ("2026-03-14T10:18", "2026-03-14T10:18:00"),
                             (" 2026-03-14 10:19:00Z ", local(1773483540))):
                with self.subTest(at=at):
                    told = {"recorded": False, "at": read, "clock": NO_ZONE,
                            "note": said[1]["message"]}
                    self.assertEqual(self.ask("jobos_screen", {"at": at}), (told, told, False))

    def test_a_picture_that_is_on_its_way_is_not_called_unrecorded(self):
        self.answers = {JOB + "/frame": COMES}
        told = {"recorded": True, "at": "2026-03-14T10:17:30", "clock": NO_ZONE,
                "note": COMES[1]["message"]}
        self.assertEqual(self.ask("jobos_screen", {"at": told["at"]}), (told, told, False))

    def test_nothing_in_the_last_days_where_no_moment_is_given(self):
        told = {"recorded": False, "note": (
            "Nothing was recorded in the last 2 days. Give `at` for an older moment; "
            "jobos_timeline says when there are recordings.")}
        segment = {"client": "c_1", "start": 1773483300}
        for args, found in (({}, []), ({"at": ""}, []), ({"computer": "tower"}, [segment])):
            with self.subTest(args=args):
                self.answers = {CLIENTS: (200, {"clients": [LAPTOP, TOWER]}),
                                JOB + "/segments": (200, {"segments": found})}
                self.assertEqual(self.ask("jobos_screen", args), (told, told, False))

    def test_the_newest_recording_without_a_picture_is_told_with_the_moment_it_began(self):
        """The person gave no moment, and the sentence speaks of one."""
        start = MEETING["start"]
        self.answers = {JOB + "/segments": (200, {"segments": [{"client": "c_1", "start": start}]}),
                        JOB + "/frame": STOPPED}
        told = {"recorded": False, "at": local(start), "clock": NO_ZONE,
                "note": STOPPED[1]["message"]}
        self.assertEqual(self.ask("jobos_screen", {}), (told, told, False))

    def test_the_model_is_told_so_before_it_asks(self):
        said = registered({})["jobos_screen"][1]["description"]
        self.assertIn(" Where nothing was recorded at that moment, the answer has `recorded` false "
                      "and says so in `note`, and is no error; jobos_timeline says when there are "
                      "recordings.", said)
        self.assertNotIn("gives an error", said)


class Today(BothWays):
    """A model knows the date on which its conversation began, which can be another one by now.
    So the two tools that take a day say which day it is."""

    LISTS = (("jobos_timeline", "stretches"), ("jobos_meetings", "meetings"))

    def setUp(self):
        super().setUp()
        self.answers = {JOB + "/timeline": (200, {"stretches": []}),
                        JOB + "/meetings": (200, {"meetings": []})}

    def test_every_answer_says_it_by_the_clock_that_decides_a_day_that_is_left_out(self):
        for today, before in (("2026-03-14", "2026-03-13"), ("2026-03-15", "2026-03-14")):
            for args, first, last in (({}, today, today), ({"day": ""}, today, today),
                                      ({"days": 2}, before, today),
                                      ({"day": "2026-03-14"}, "2026-03-14", "2026-03-14"),
                                      ({"day": "2026-03-01", "days": 3}, "2026-02-27",
                                       "2026-03-01")):
                for name, listed in self.LISTS:
                    with self.subTest(today=today, tool=name, args=args):
                        self.now = noon(today)
                        told = {"today": today, "clock": NO_ZONE, "job": "acme",
                                "from_day": first, "to_day": last, listed: []}
                        self.assertEqual(self.ask(name, args), (told, told, False))

    def test_it_is_told_to_whoever_gives_a_word_for_a_day(self):
        for today in ("2026-03-14", "2026-03-15"):
            for name, _ in self.LISTS:
                with self.subTest(today=today, tool=name):
                    self.now = noon(today)
                    told = {"today": today, "clock": NO_ZONE, "error": NO_DAY.format("yesterday")}
                    self.assertEqual(self.ask(name, {"day": "yesterday"}), (told, told, False))

    def test_the_clock_is_read_once_for_an_answer(self):
        """Midnight can pass while the server is asked, and the day that is left out would then
        be another one than the answer calls today."""
        midnight, answer = noon("2026-03-15") - 12 * 3600, self.answer

        def later(method, path):
            said = answer(method, path)
            self.now += 1
            return said

        self.now, self.listener.other = midnight - 1, later
        told = self.by_the_plugin("jobos_timeline", {})
        self.assertEqual((told["today"], told["to_day"]), ("2026-03-14", "2026-03-14"))
        self.assertGreater(self.now, midnight)

    def test_the_model_is_told_to_leave_today_out(self):
        """Also of the record of a day: a model that fills today in writes the record of the day on
        which its conversation began anew."""
        for name, begins in (("jobos_timeline", "The day"), ("jobos_meetings", "The day"),
                             ("jobos_remember", "For kind `day`: the day")):
            with self.subTest(tool=name):
                day = registered({})[name][1]["parameters"]["properties"]["day"]
                self.assertEqual(day["description"],
                                 f"{begins}, as YYYY-MM-DD. Leave it out for today: the clock "
                                 "that the answer names decides, and a conversation can be older "
                                 "than the day.")


if __name__ == "__main__":
    unittest.main()
