"""The server's listener: what a client and the owner can ask over HTTP.

For a client, with the token it got when it was paired:

    POST /v1/pair                  use a pairing code (no token yet)
    POST /v1/status                report what the recorder is doing
    POST /v1/leave                 end the pairing; the token is refused from then on
    PUT  /v1/segments/<name>       deliver a segment, whole or in pieces
    POST /v1/delete                delete what this pairing delivered of a stretch
    POST /v1/front                 deliver what this client noted of which window was in front
    GET  /v1/reader/plan           what the server knows of the person's chats, for a
                                   reader that is about to read those of `source`
    POST /v1/reader/pass           deliver what one pass of a reader read

For the owner, with the owner token and from this computer only:

    GET  /v1/owner/proof?nonce=...            show that this server holds the owner token;
                                              asked before the token is sent, so without it
    GET  /v1/owner/jobs            POST /v1/owner/jobs
    POST /v1/owner/invites
    GET  /v1/owner/clients         POST /v1/owner/clients/<id>/revoke
    GET  /v1/owner/jobs/<job>/segments        the recordings, in the order of time; with
                                              `after`, those above that arrival in the order
                                              of their arrival, `limit` of them at most
    GET  /v1/owner/jobs/<job>/timeline        stretches of recording; with `sound=1`, for a
                                              range, also where its sound has speech, and when
                                              the job's newest recording begins
    GET  /v1/owner/jobs/<job>/frame?at=...    the screen at a moment, as a JPEG: at a whole
                                              second, or with a fraction such as `.204` or
                                              `.000` at exactly that moment, which gives the
                                              picture that was read then for its words;
                                              `client`, once or more, names the pairings to
                                              look in; the header `X-JobOS-Left-Out: 1` says
                                              that something was left out then
    GET  /v1/owner/jobs/<job>/meetings        the meetings found in the recordings, each
                                              with whether the job's notes hold a record
                                              of it, and the title of that; with `open=1`,
                                              also those that may still be going on, and
                                              `so_far` says of each whether it may, and
                                              `said_until` up to when its words are there: its
                                              `end` is then where the sound that is there ends,
                                              and `call_ended` is true where its call is over
                                              and every word of that is there
    GET  /v1/owner/jobs/<job>/meetings/<id>   one meeting with the turns of its transcript, and
                                              in `missing` the stretches between them that
                                              have no words; with `open=1` as in the list
                                              and with the turns that are there, and without
                                              it no turns as long as the meeting may be going
                                              on or a recording of it waits to be heard; with
                                              the `wording` of an earlier answer the words that
                                              it stands for, whatever was said since
    GET  /v1/owner/jobs/<job>/notes           the notes of a job, newest change first, and
                                              those that hold the `words` asked for
    POST /v1/owner/jobs/<job>/notes           write a note, or replace the one it stands for
    GET  /v1/owner/jobs/<job>/notes/<id>      one note, whole
    POST /v1/owner/jobs/<job>/notes/<id>/remove
    GET  /v1/owner/jobs/<job>/record?...      the record that an agent wrote of one `meeting` or
                                              of one `day`, null where there is none: the page's
                                              key opens this and no other note
    GET  /v1/owner/jobs/<job>/brief           what the job is about: the note of that kind, the
                                              description and what the person is called there
    GET  /v1/owner/jobs/<job>/tasks           the tasks made of the messages that a reader
                                              delivered, newest first; `state` narrows them
    GET  /v1/owner/jobs/<job>/tasks/<id>      one task: its message, what was said before
                                              and after it, and its drafts with what they rest
                                              on; with `as=chat`, what an agent in a chat is
                                              given of it before it writes a reply
    POST /v1/owner/jobs/<job>/tasks/settle    store what an agent made of one task or of several:
                                              a reply that the person can send with what it rests
                                              on, what is missing for one, or another outcome
    POST /v1/owner/jobs/<job>/tasks/<id>/draft
                                              store the reply that the person is to send
    POST /v1/owner/jobs/<job>/tasks/<id>/close
                                              close a task that needs no reply or is done
    POST /v1/owner/jobs/<job>/tasks/<id>/mine
                                              make a task the person's own, also one that was
                                              set aside or closed
    POST /v1/owner/jobs/<job>/tasks/<id>/wait
                                              have the person wait for somebody's answer
    POST /v1/owner/jobs/<job>/tasks/<id>/same
                                              have it be one line with another task, or a line of
                                              its own again
    POST /v1/owner/jobs/<job>/tasks/<id>/ask
                                              have an agent write a reply to it, or another one than
                                              the last
    POST /v1/owner/jobs/<job>/tasks/<id>/wrong
                                              say that the reply to it was wrong
    POST /v1/owner/jobs/<job>/drafts/forget   take out the words of the replies to one task, or of
                                              every reply
    POST /v1/owner/jobs/<job>/tasks/<id>/chat
                                              say which messages of its conversation are meant
                                              for the person
    POST /v1/owner/jobs/<job>/tasks/<id>/card
                                              report the card on which an agent works on it
    GET  /v1/owner/jobs/<job>/reader          how the reading of chats goes on each computer,
                                              and the newest events of the job's readers
    GET  /v1/owner/jobs/<job>/search?words=...
                                              when words stood on the recorded screens, the newest
                                              place first
    GET  /v1/owner/jobs/<job>/said?words=...  when words were said in the job's meetings, the
                                              newest place first
    GET  /v1/owner/jobs/<job>/activity?start=...&end=...
                                              what stood on the screens in a stretch of time, in
                                              one text
    GET  /v1/owner/jobs/<job>/text            how far the recorded screens are read
    POST /v1/owner/jobs/<job>/now             have what is recorded at this moment sent and read,
                                              and wait for it; the answer says up to when it is
                                              there (`jobos.server.present`)
    GET  /v1/owner/jobs/<job>/front?start=...&end=...
                                              which windows were in front of the recorded computers
                                              in a stretch of time; `app` narrows them to the
                                              applications with that in their name, and
                                              `applications=1` asks which ones there are
    GET  /v1/owner/jobs/<job>/calendar        the week of the person's calendar as it was read off a
                                              picture of the screen, of today or of the day `week`,
                                              and which meetings are to come
                                              (`jobos.server.calendar_api`)
    POST /v1/owner/jobs/<job>/calendar        keep what an agent has read in a picture of it
    POST /v1/owner/stop                       end the server
    GET  /v1/owner/jobs/<job>/play?at=...     the recording that holds a moment, with its
                                              sound, as an MP4 file
    GET  /v1/owner/jobs/<job>/deletions       what was deleted of a job, when and at whose word
    POST /v1/owner/jobs/<job>/deletions       delete a stretch of a job, or with `dry` say what
                                              that would remove
    GET  /v1/owner/jobs/<job>/changes         what was changed of a job on the page, by a command
                                              or by a program, the newest first; `limit` of them
                                              at most
    GET  /v1/owner/jobs/<job>/settings        what a person set for a job: its time zone, its
                                              description and what the person is called there,
                                              with the `revision` that a save names
    POST /v1/owner/jobs/<job>/settings        set or clear some of them
    GET  /v1/owner/jobs/<job>/clock           the job's clock for the agent's tools: how far it is
                                              from UTC, and from which moment on
    POST /v1/owner/page-ticket                a ticket that signs a browser in to the page; with
                                              `{"read_only": true}` one whose key changes
                                              nothing
    GET  /v1/owner/jobs/<job>/variables       the environment variables of a job, by environment
                                              and without their values
    POST /v1/owner/jobs/<job>/variables       add a variable, or change its value or description
    POST /v1/owner/jobs/<job>/variables/remove
                                              remove a variable
    POST /v1/owner/jobs/<job>/variables/value
                                              the value of one variable, which the body names
    GET  /v1/owner/jobs/<job>/usage?edges=... what the models of the job's agent took between the
                                              moments that `edges` names, by what it was for, by
                                              model and by bar
    GET  /v1/owner/jobs/<job>/reads?edges=... what the job's agents have read, by the days that lie
                                              between the moments `edges`; with `first` and `last`,
                                              only what was read of that time
    POST /v1/owner/jobs/<job>/reads/clear     remove the lines about that
    GET  /v1/owner/jobs/<job>/questions       the questions that the person asked the job's agent on
                                              the page, with their answers, as long as the server
                                              has them (`jobos.server.asking`)
    POST /v1/owner/jobs/<job>/questions       ask it one
    POST /v1/owner/jobs/<job>/questions/stop  end the one that it is at
    GET  /v1/owner/jobs/<job>/bot             the bot of a job in Telegram: how it stands, who is on
                                              it and as what, who wrote to it, and the one that is
                                              being connected (`jobos.server.bot_api`)
    POST /v1/owner/jobs/<job>/bot/connect     take the token of a bot, and wait for its owner
    POST /v1/owner/jobs/<job>/bot/wrote       ask Telegram who has pressed Start in it by now
    POST /v1/owner/jobs/<job>/bot/owner       say which of them the person is, who is its owner then
    POST /v1/owner/jobs/<job>/bot/cancel      wait for nobody any more
    POST /v1/owner/jobs/<job>/bot/role        give somebody a role on it, or take them off
    POST /v1/owner/jobs/<job>/bot/disconnect  take it away, with its people and its token
    GET  /v1/owner/jobs/<job>/autopilot       the tasks that were handed to the job's agent: what
                                              needs the person, what is worked and what came of it
    GET  /v1/owner/jobs/<job>/autopilot/view  the same as the page shows it, with what waits, what
                                              came back today and the log
    GET  /v1/owner/jobs/<job>/autopilot/turn/<number>
                                              whether the agent goes on in a turn
    POST /v1/owner/jobs/<job>/autopilot/work  hand a task to the agent
    POST /v1/owner/jobs/<job>/autopilot/answer
                                              answer what it asked in a turn
    POST /v1/owner/jobs/<job>/autopilot/stop  take the task of a turn from it
    POST /v1/owner/jobs/<job>/autopilot/first put a task that waits for it before the others
    POST /v1/owner/jobs/<job>/autopilot/rank  say how urgent and how large a task is
    POST /v1/owner/jobs/<job>/autopilot/keep  say that a task is not for it
    POST /v1/owner/jobs/<job>/autopilot/reach whether a yes holds for what reaches somebody
    POST /v1/owner/jobs/<job>/autopilot/outcome
                                              store what came of a task that was handed to the
                                              job's agent (`jobos.server.autopilot`)
    GET  /v1/owner/jobs/<job>/autopilot/later
                                              what the job's agent works at a later time
                                              (`jobos.server.later_api`)
    POST /v1/owner/jobs/<job>/autopilot/later hand a task over for a later time
    POST /v1/owner/jobs/<job>/autopilot/later/now
                                              have a task not wait for its time
    GET  /v1/owner/jobs/<job>/autopilot/workstreams
                                              the matters to which the job's tasks belong, each with
                                              its tasks (`jobos.server.workstreams_api`)
    POST /v1/owner/jobs/<job>/autopilot/workstreams/move
                                              put a task into one of them, or into a new one
    POST /v1/owner/jobs/<job>/autopilot/workstreams/title
                                              give one another title
    POST /v1/owner/jobs/<job>/autopilot/workstreams/finish
                                              finish one
    POST /v1/owner/jobs/<job>/autopilot/workstreams/reopen
                                              open one again
    GET  /v1/owner/jobs/<job>/pieces?start=...&end=...&client=...
                                              what a computer has to play of a stretch: its picture
                                              files in order, and why there is none in between
    GET  /v1/owner/jobs/<job>/statements      what was decided, promised and left open in the job,
                                              the newest first, and what of that holds the `words`
                                              asked for
    GET  /v1/owner/jobs/<job>/statements?as=chat&ids=...
                                              a text that takes the statements that `ids` names
                                              into a chat with the job's agent
    GET  /v1/owner/jobs/<job>/statements/<id> one statement, with what it was before
    GET  /v1/owner/jobs/<job>/statements/<id>/source
                                              the passage of a document that a statement quotes
    POST /v1/owner/jobs/<job>/statements      write up to twenty statements from one source, a
                                              meeting, a document or a day; each has an answer
    POST /v1/owner/jobs/<job>/statements/accept
                                              accept the statements that the body names
    POST /v1/owner/jobs/<job>/statements/<id>/correct
                                              give a statement another text, kind or name, and
                                              accept it
    POST /v1/owner/jobs/<job>/statements/<id>/withdraw
                                              take a statement out of every list, and keep it
    POST /v1/owner/jobs/<job>/statements/<id>/restore
                                              bring back a statement that was withdrawn
    POST /v1/owner/jobs/<job>/statements/<id>/remove
                                              remove a statement for good
    POST /v1/owner/jobs/<job>/records/next    hand out the meeting whose record is to be written
                                              next, to one asker alone; with `not_made` give back
                                              one that was handed out
    POST /v1/owner/jobs/<job>/looks/next      hand out the look at a conversation of the chats that
                                              is due, to one agent alone, with the message that it
                                              is to send to the person; or report what became of
                                              one (`jobos.server.looks_api`)
    GET  /v1/owner/jobs/<job>/looks/<id>      what the agent at work on a look is given of the
                                              conversation
    GET  /v1/owner/jobs/<job>/downloads       the stretches that are kept as files or are to be,
                                              newest first, and how much room all of them take
    POST /v1/owner/jobs/<job>/downloads       ask for a stretch as a file, or with `dry` say what
                                              it would hold
    POST /v1/owner/jobs/<job>/downloads/<number>/cancel
                                              take back one that is not ready
    POST /v1/owner/jobs/<job>/downloads/<number>/delete
                                              delete one that has ended, with its files
    POST /v1/owner/jobs/<job>/downloads/<number>/pass
                                              a way to one of its files, for a browser
    GET  /v1/owner/jobs/<job>/work?day=...    what a day went to: its pieces of work with their
                                              stretches, and the time that has no name or is not
                                              counted; `windows` is a sentence for the person where
                                              the windows have names from the next login on
    GET  /v1/owner/jobs/<job>/work/hours?from=...&to=...
                                              how many minutes each piece of work took on each of
                                              several days
    GET  /v1/owner/jobs/<job>/work/piece?of=...
                                              one piece of work, by its number or by words, with
                                              its days and where it stopped
    POST /v1/owner/jobs/<job>/work/names      what an agent calls the time of a day; each entry has
                                              an answer
    POST /v1/owner/jobs/<job>/work/set        give a piece of work another title or another
                                              sentence for a day, or say whether it counts as work
    POST /v1/owner/jobs/<job>/work/join       join a piece of work to another, or take it apart
    POST /v1/owner/jobs/<job>/work/put        put time into a piece of work or a new one, out of
                                              every one, or back to what has no name

For the page, to a browser on this computer (`jobos.server.page` has the rules):

    GET  /                         the page, and under /page/ its style sheets and its scripts
    POST /v1/page/session          exchange a ticket for a page key; `changes` says whether
                                   that key may change something, and `at_login` whether an entry
                                   starts the server at login

A page key is a bearer token as the others are. It reads the jobs, the clients, and a job's pieces,
timeline, frame, play, meetings, transcripts, tasks, the state of its readers, the two searches,
what stood on its screens in a stretch of time, how far they are read, what was changed of it, its
settings, what the models of its agent took, the statements of its memory, its downloads, what its
days went to, what agents have read, the questions to its agent, and the list of its variables,
which has no value. One that may change something closes a task as well, with `{"why": "dismissed"}`
or `{"why": "done"}` as the whole body, makes one the person's own, says which messages of a chat
are meant for them, saves settings of a job, changes and removes a variable and is given its value,
accepts, corrects, withdraws and brings back a statement, asks for a download, cancels it and
deletes it, changes the pieces of work and their time, clears the list of what agents have read, and
asks the agent a question and stops it. All of these are taken from the server's own page alone,
which `Origin` has to name. A page key opens nothing else.

Every answer but a picture, a recording and the page's files is a JSON object. An error has
`error`, a stable word, and `message`, a sentence.

The answers about the meetings, the statements and a day's work have `agent` as well where the page
asks: how the job's agent stands, and which command changes that (`jobos.server.agent_state`). One
meeting has `handed` then, what becomes of its record (`jobos.server.records.Records.handed`).

A tool of an agent names that agent in the header `X-JobOS-Agent`. Where an answer gives something
of a job to an agent, or to a program that does not say who it is, a line of that is kept for the
person (`jobos.server.reads_api`).

Delivering a segment: each request carries `Content-Range` and `X-JobOS-SHA256`, the digest of
the whole file. `Content-Range: bytes */<total>` with an empty body asks where the upload
stands; `bytes <first>-<last>/<total>` adds a piece, which must start where the upload stands.
The answer says how much is `received` and whether the segment is `complete`. A request may
also carry `X-JobOS-Ended`, the moment the recording in the file ended, in whole seconds since
1970: it is kept as the end of the recording when it can be true of a segment of that name,
and left out of the records otherwise. The delivery succeeds either way. So it does with
`X-JobOS-Call`, what the computer knows of its last call: the object that its report has as `call`,
as JSON. By that the server knows of the end of a call with the words that were said last
(`jobos.server.records`).

A segment that a person had deleted here is not taken again (`jobos.server.deletion`). Every
request that delivers it is answered as if the segment were complete, with `deleted` beside it:
its client has nothing more to send for that name.
"""

from __future__ import annotations

import calendar
import hmac
import ipaddress
import json
import logging
import os
import re
import socket
import socketserver
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

import jobos
from jobos import paths, ring
from jobos.server import deletion
from jobos.server import timeline
from jobos.server import meetings, transcribe
from jobos.server import notes
from jobos.server import page
from jobos.server import tasks, tasks_api
from jobos.server import text_api
from jobos.server import changes
from jobos.server import job_settings
from jobos.server import variables
from jobos.server import usage
from jobos.server import pieces
from jobos.server import said_search
from jobos.server import statements, statements_api
from jobos.server import records
from jobos.server import looks_api
from jobos.server import downloads
from jobos.server import work_api
from jobos.server import reads_api
from jobos.server import front_api
from jobos.server import calendar_api
from jobos.server import calendar_read
from jobos.server import agent_state, asking
from jobos.server import present
from jobos.server import bot_api
from jobos.server import waking
from jobos.server import autopilot_api
from jobos.server import workstreams_api
from jobos.server import later_api
from jobos.server.archive import Archive, ArchiveError
from jobos.server.refused import Refused
from jobos.server.store import (PAIRING_SECONDS, Client, Store, StoreError, out_of_reach,
                                strict_json)

log = logging.getLogger("jobos.server")

MAX_JSON_BYTES = 64 * 1024
MAX_PIECE_BYTES = 64 * 1024 ** 2

ARRIVALS_GIVEN = 100
"""How many recordings one question with `after` is answered with, unless it asks for another
number."""

ARRIVALS_MOST = 1000
"""The most recordings one question with `after` can ask for."""

DROPPED_BYTES = 256 * 1024
"""How much is read at a time of a piece that is read to be dropped."""

SLOW_SECONDS = 60.0
PACE_BYTES = 60 * 1024
"""In each `SLOW_SECONDS` that a piece of a recording takes to arrive, so many bytes of it have to
come, or its end. A telephone line brings several times as many."""

LINGER_SECONDS = 10.0
"""How long the rest of a request that was answered early is still taken."""

_DAYS = 0, calendar.timegm((3000, 1, 1, 0, 0, 0))
"""Recordings are taken that began between these moments. Windows tells the day of no moment before
1970 and of none after the year 3000, and no calendar has one after the year 9999."""

_RANGE = re.compile(r"^bytes (?:(\d+)-(\d+)|\*)/(\d+)$")
_KEPT_OUT = re.compile(r"(/(?:search|notes|said|statements|piece|front)\?"
                       r"|/activity\?(?=.*(?:app|%))|" + page.DOWNLOAD + ").*")

# How refusals of the records and of the archive are answered.
_STATUS = {
    "bad_code": 403, "no_job": 404, "no_client": 404, "job_exists": 409,
    "out_of_step": 409, "checksum": 422, "incomplete": 409, "reserve": 507,
    "no_picture": 404, "several_clients": 409, "no_ffmpeg": 503, "timeout": 504,
    "not_kept": 410, "no_meeting": 404, "no_ffprobe": 503,
    "bad_note": 400, "bad_query": 400, "no_note": 404, "other_kind": 409, "stale": 409,
    "other_words": 409,
    "bad_request": 400, "not_found": 404, "not_allowed": 409,
}


OWNERS = (tasks_api.owner, text_api.owner, changes.owner, job_settings.owner, variables.owner,
          usage.owner, pieces.owner, said_search.owner, statements_api.owner, records.owner,
          downloads.owner, work_api.owner, reads_api.owner, looks_api.owner, front_api.owner,
          asking.owner, present.owner, bot_api.owner, calendar_api.owner, autopilot_api.owner,
          workstreams_api.owner, later_api.owner)
"""The functions of other modules that answer the owner's addresses, in the order in which they are
asked: for a job's tasks and its readers, for the words of its recorded screens, for what was
changed of it, for its settings and its clock, for its variables, for what the models of its agent
took, for what a stretch of it has to play, for what was said in its meetings, for the statements of
its memory, for the meetings whose record is due, for its downloads, for what its days went to, for
what its agents have read, for the looks of its agents at its chats, for the windows that were in
front, for the questions to its agent on the page, for what was recorded in the last minutes, for
its bot in Telegram, for its calendar, and for the tasks that its agent works, their workstreams and
what waits for a later time. Each takes the handler, the method, the path and the query of a request
that was let through. It gives the status and the body of the answer, or None for a request that is
not its own, and the first answer holds. A refusal is raised, as `Refused` where the module has no
error of its own."""


class Refusal(Exception):
    def __init__(self, status: int, error: str, message: str, **more: Any):
        super().__init__(message)
        self.status = status
        self.body = {"error": error, "message": message, **more}


class Service:
    """The listener's work apart from HTTP itself: who may ask, and what is done."""

    def __init__(self, store: Store, archive: Archive, owner_token: str,
                 clock: Callable[[], float] = time.time, ffmpeg: str = "ffmpeg"):
        self.store = store
        self.archive = archive
        self.owner_token = owner_token
        self.clock = clock
        self.ffmpeg = ffmpeg
        # Set when the owner asks the server to end. Whoever runs the listener watches it.
        self.stopping = threading.Event()
        # Who may read through the page: its tickets and keys, which live as long as this.
        self.page = page.Access(clock)
        # The page's own files as they were when the server started, which `run.serve` gives
        # the service (`page.load`). One that is not here is read when it is asked for.
        self.page_files: dict[str, bytes] = {}

    # Who is asking

    def client(self, authorization: str | None) -> Client:
        client = self.store.client_by_token(_bearer(authorization))
        if client is None:
            raise Refusal(401, "unauthorized", "this request needs a client's token")
        if client.revoked_at is not None:
            raise Refusal(410, "revoked", "this client is no longer paired with the server")
        if client.left_at is not None:
            raise Refusal(410, "left", "this client has ended its pairing with the server")
        return client

    def owner(self, authorization: str | None, peer: str, forwarded: bool) -> None:
        if not hmac.compare_digest(_bearer(authorization).encode(), self.owner_token.encode()):
            raise Refusal(401, "unauthorized", "this request needs the owner token")
        # The owner token is for programs on the server itself. A request that a proxy passed
        # on comes from loopback too, so one that says it was forwarded is not taken as local.
        try:
            local = ipaddress.ip_address(peer).is_loopback and not forwarded
        except ValueError:
            local = False
        if not local:
            raise Refusal(403, "owner_is_local", "the owner is served on this computer only")

    def proof(self, query: dict[str, list[str]], peer: str, forwarded: bool, address: str,
              port: int) -> dict:
        """`GET /v1/owner/proof?nonce=N`: show that this server holds the owner token, to a
        program that is about to send the token and first wants to know that it goes to the
        server it belongs to. No token is asked for.

        The proof is the HMAC-SHA256, with the owner token as its key, of the nonce and of
        `address` and `port`: this server's own end of the connection that the question
        came over. Only a holder of the token can make it, and it tells nothing of the token
        to one who does not hold it. The nonce is the asker's own and new for each question,
        so an answer that was seen once proves nothing later.

        Address and port are in it so that a program that listens elsewhere on this computer
        cannot pass the question on to this server and hand back the answer as its own. Each
        side signs what it sees of the one connection: the asker the end that it reached,
        this server the end that it was reached at. An answer that this server made for the
        connection from a program in between therefore names the address and the port that
        this program reached, and not the ones that the asker reached. The port alone would
        not tell the two apart, since such a program can listen on this server's port at
        another address of the computer. The listener's socket is an IPv4 one, so `address`
        is a dotted address.
        """
        # The owner's rule about where a request comes from, asked with the token that this
        # server holds itself: the rule and its sentence stay in the one place they stand. A
        # connection that has one address at both of its ends does not leave this computer
        # either. The recorder beside the server has such a one where it was paired by the
        # address that other computers use.
        self.owner(f"Bearer {self.owner_token}", "127.0.0.1" if peer == address else peer,
                   forwarded)
        nonce = query.get("nonce", [""])[0]
        if not re.fullmatch(r"[0-9a-f]{32,64}", nonce):
            raise Refusal(400, "bad_nonce",
                          "the nonce is 32 to 64 hexadecimal digits in lower case")
        message = f"jobos proof\n{nonce}\n{address}\n{port}"
        return {"proof": hmac.new(self.owner_token.encode("utf-8"), message.encode("utf-8"),
                                  "sha256").hexdigest()}

    # What a client asks

    def pair(self, body: dict) -> dict:
        client, token = self.store.pair(str(body.get("code", "")), str(body.get("name", "")),
                                        str(body.get("system", "")))
        log.info("paired %s (%s, %s) with job %s", client.id, client.name, client.system,
                 client.job)
        return {"client": client.id, "token": token, "job": self._job(client.job),
                "server": {"version": jobos.__version__}}

    def status(self, client: Client, body: dict) -> dict:
        self.store.report(client.id, body)
        self.store.calls.note(client.id, timeline.call(body.get("call")))
        return {"ok": True, "job": self._job(client.job), "time": self.clock()}

    def leave(self, client: Client) -> dict:
        self.store.leave(client.id)
        log.info("%s (%s) ended its pairing with job %s", client.id, client.name, client.job)
        return {"ok": True}

    def upload(self, client: Client, name: str, content_range: str | None, sha256: str | None,
               length: int, source, ended: str | None = None,
               call: str | None = None) -> tuple[int, dict]:
        """One request of a segment's delivery. Returns the HTTP status and the answer.

        The segment is finished, which is checked against its digest, noted in the records and
        moved into the archive, by the request after which every byte of it has arrived. That
        is the last piece or, where the request that brought the last piece ended before it had
        finished the segment, the question that follows it.
        """
        parsed = ring.parse_name(name)
        match = _RANGE.match(content_range or "")
        if parsed is None or not _DAYS[0] <= parsed[1] < _DAYS[1]:
            raise Refusal(400, "bad_name", "not a segment name")
        if match is None:
            raise Refusal(400, "bad_range", "Content-Range is `bytes <first>-<last>/<total>` "
                                            "or `bytes */<total>`")
        sha256 = (sha256 or "").lower()
        total = int(match.group(3))
        first = int(match.group(1)) if match.group(1) else None
        if first is None and length:
            raise Refusal(400, "bad_range", "a question about an upload has no body")
        if first is not None and int(match.group(2)) - first + 1 != length:
            raise Refusal(400, "bad_range", "Content-Range and Content-Length disagree")
        if length > MAX_PIECE_BYTES:
            raise Refusal(413, "too_large", "one piece is at most 64 MiB")

        # From the first look to the move, the name is this request's alone. Another request for
        # it, or a removal of its file, comes before all of this or after all of it.
        with self.archive.locked(client.id, name):
            known = self.store.segment(client.id, name)
            # A segment whose file was deleted here is not held, and is taken again if sent. So
            # is one whose file the archive does not hold whole, whatever the records say: on
            # this answer the client deletes its copy, which would then be the only one. Where
            # an upload of these bytes is still there, its move was cut off, and the file that
            # the archive has is an earlier one, which can be of the same size.
            if (known and known["pruned_at"] is None and known["sha256"] == sha256
                    and known["bytes"] == total
                    and self.archive.size(client.job, client.id, name) == total
                    and not self.archive.received(client.id, name, sha256)):
                return 200, {"complete": True, "received": total}
            # A recording that the records do not hold as it is sent can be one that a person
            # had deleted. One that they do hold is none: a deletion takes out every row of a
            # recording that it covers.
            end = timeline.reported_end(parsed[1], ended)
            if deletion.turned_away(self.store, client.job, client.id, name, parsed[1], end):
                while length > 0 and (block := source.read(min(DROPPED_BYTES, length))):
                    length -= len(block)
                return self._turn_away(client, name, total, end)
            if first is None:
                held = self.archive.received(client.id, name, sha256)
                # An upload that holds every byte and is asked about was left unfinished, and
                # its client has nothing more to send: this request is the one that finishes it.
                if not held or held != total:
                    return 200, {"complete": False, "received": held}
            else:
                held = self.archive.append(client.id, name, sha256, first, total, source, length)
                if held < total:
                    return 202, {"complete": False, "received": held}
            self.archive.verify(client.id, name, sha256, total)
            # First of all, so that the end of a call is known when its last words are heard.
            if last_call := timeline.reported_call(call):
                self.store.note_call(client.id, last_call)
                self.store.calls.note(client.id, last_call)
            # The row comes before the move, which replaces the file of an earlier upload of the
            # name: a deletion may have kept that one, and turns this one away until its row is
            # written. A move that is cut off is made by the question that follows, which finds
            # the row and every byte.
            if not self.store.record_segment(
                    client.id, client.job, name, parsed[0], parsed[1], total, sha256, end,
                    lambda: self.archive.place(client.job, client.id, name, sha256),
                    resumed=first is None):
                # The deletion was made while the last piece arrived.
                return self._turn_away(client, name, total, end)
            if parsed[0] == ring.AUDIO and self.sound_arrived is not None:
                self.sound_arrived()
            if parsed[0] == ring.VIDEO and self.film_arrived is not None:
                self.film_arrived()
            # An upload of other bytes is one of the file as it was before it changed. Its client
            # does not go on with it, because it asks by the digest that the file has now. Whoever
            # still sends one is told `out_of_step` and begins it again. The recording is held,
            # whatever becomes of the removal.
            try:
                self.archive.drop(client.id, name)
            except OSError as error:
                log.warning("an unfinished upload of %s of %s stays: %s", name, client.id,
                            paths.refused(error) or error)
            return 201, {"complete": True, "received": total}

    def _turn_away(self, client: Client, name: str, total: int,
                   ended: int | None) -> tuple[int, dict]:
        """The answer to a delivery that a deletion turns away. What the archive holds of the
        recording goes first: the uploads that were not finished, and a file that no row names.
        A row that is there is of an earlier upload that ended before the deleted stretch
        began. It keeps its file, and the upload of its own bytes where the move of that into
        the archive was cut off. Which windows were in front in the time of the recording that is
        turned away goes last, because the files that went first may have made the room for it."""
        known = self.store.segment(client.id, name)
        self.archive.drop(client.id, name, known and known["sha256"])
        if known is None:
            self.archive.remove(client.job, client.id, name)
        deletion.let_go(self.store, client.id, ring.parse_name(name)[1], ended)
        return 200, {"complete": True, "received": total, "deleted": True}

    # What the owner asks

    def jobs(self) -> dict:
        """Every job, with the time zone that is set for it, or None."""
        return {"jobs": [{**job, "zone": self.store.job_settings.all(job["slug"])["zone"]}
                         for job in self.store.jobs()]}

    def add_job(self, body: dict) -> dict:
        return {"job": self.store.add_job(str(body.get("slug", "")), body.get("name") or None)}

    def invite(self, body: dict) -> dict:
        job = str(body.get("job", ""))
        return {"code": self.store.invite(job), "job": self._job(job),
                "expires_in": PAIRING_SECONDS}

    def clients(self) -> dict:
        """Every pairing, with the identifier of the one that stands for its computer and with the
        `state` of the computer, which is null for one that never reported and for one that runs no
        recorder (`timeline.state`). `no_room` says beside them whether the server takes no
        recordings now (`Archive.no_room`), and `newer` of which date a newer JobOS is than the one
        that is installed on this computer, or null where none is known (`jobos.newer.day`)."""
        paired = self.store.clients()
        stands = timeline.computers(paired)
        now = self.clock()
        return {"clients": [{**_shown(client), "computer": stands[client.id],
                             "state": timeline.state(client.status, None if client.seen_at is None
                                                     else now - client.seen_at)}
                            for client in paired], "no_room": self.archive.no_room(),
                "newer": self.newer() if self.newer is not None else None}

    def revoke(self, identifier: str) -> dict:
        return {"client": _shown(self.store.revoke(identifier))}

    def segments(self, job: str, query: dict[str, list[str]]) -> dict:
        self.store.job(job)
        track = query.get("track", [None])[0]
        start, end, after = (_number(query, key) for key in ("start", "end", "after"))
        if after is None:
            return {"segments": self.store.segments(job, start, end, track)}
        if start is not None or end is not None:
            raise Refusal(400, "bad_query", "after goes with neither start nor end: it gives the "
                                            "recordings in the order of their arrival, and those "
                                            "two give them in the order of time")
        limit = _number(query, "limit")
        limit = ARRIVALS_GIVEN if limit is None else limit
        if not 1 <= limit <= ARRIVALS_MOST:
            raise Refusal(400, "bad_query", f"limit is between 1 and {ARRIVALS_MOST}")
        return {"segments": self.store.arrived(after, limit, job, track)}

    def timeline(self, job: str, query: dict[str, list[str]]) -> dict:
        """The stretches of a job. With `sound=1` also what the sound files of the range hold
        (`meetings.heard`), and under `newest` when the newest recording of the job begins."""
        self.store.job(job)
        start, end = _number(query, "start"), _number(query, "end")
        answer = {"stretches": timeline.stretches(self.store, job, start, end)}
        if query.get("sound") != ["1"]:
            return answer
        if start is None or end is None:
            raise Refusal(400, "bad_query", "sound=1 is asked for a range: give start and end too, "
                                            "in seconds since 1970")
        return {**answer, "sound": meetings.heard(self.store, job, start, end),
                "newest": self.store.newest(job)}

    def frame(self, job: str, query: dict[str, list[str]]) -> bytes:
        self.store.job(job)
        if "at" not in query:
            raise Refusal(400, "bad_query", "at, the moment in seconds since 1970, is required")
        try:
            at = timeline.moment(query["at"][0])
        except ValueError:
            raise Refusal(400, "bad_query", "at is a number of seconds since 1970, such as "
                                            "1773496890 or 1773496890.204") from None
        width = _number(query, "width")
        if width is not None and not 16 <= width <= 7680:
            raise Refusal(400, "bad_query", "width is between 16 and 7680 pixels")
        # `client` may be given more than once: the pairings that one computer has had.
        clients = query.get("client")
        return timeline.frame(self.store, self.archive, job, at, clients, width, self.ffmpeg)

    def left_out(self, job: str, query: dict[str, list[str]]) -> bool:
        """Whether something was left out at the moment of the picture that `frame` gave for the
        same query."""
        return timeline.left_out(self.store, job, timeline.moment(query["at"][0]),
                                 query.get("client"))

    def stop(self) -> dict:
        """Have the server end. The listener is ended by the thread that runs it and not by
        the one that answers here, so this request still gets its answer."""
        self.stopping.set()
        return {"ok": True}

    state: Path | None = None
    """The server's state directory, which `run.serve` gives the service. The lines of the
    requests that a job's agent made to a model wait in it (`jobos.server.usage`)."""

    settings: dict = {}
    """The server's settings, which `run.serve` gives the service: whether a transcript can
    be made here is read from them."""

    deletions: deletion.Deletions
    """What deletes a stretch at a person's word, which `run.serve` gives the service."""

    newer: Callable[[], str | None] | None = None
    """What gives the date of a newer JobOS where one is known, which `run.serve` gives the
    service."""

    downloads: downloads.Downloads
    """What keeps stretches as files, which `run.serve` gives the service."""

    asking: asking.Asking
    """What hands the questions of the page to the job's agent, which `run.serve` gives the
    service."""

    agent: Callable[[str], dict] | None = None
    """What tells the page how the agent of a job stands (`agent_state.told`), which `run.serve`
    gives the service."""

    waking: waking.Waking | None = None
    """What has the job's agent work the tasks that were handed to it, which `run.serve` gives the
    service."""

    sound_arrived: Callable[[], None] | None = None
    """What is called when a sound file has arrived and the records have its row, which `run.serve`
    gives the service: it wakes the pass for meetings, and returns at once."""

    film_arrived: Callable[[], None] | None = None
    """The same for a film: it wakes the pass that reads the words on the screens."""

    present: present.Present | None = None
    """What answers for the last minutes, which `run.serve` gives the service."""

    calendar: calendar_read.Reader | None = None
    """What has the job's agent read the week of the calendar, which `run.serve` gives the
    service."""

    def meetings(self, job: str, query: dict[str, list[str]],
                 identifier: str | None = None) -> dict:
        """The meetings of a job, or one of them with its transcript. Each comes with what the
        job's notes say of it, `record` and `note`, and with whether it was read for statements
        and is to be, `statements` and `to_read`. Beside the list, `reading` says whether the daily
        pass reads the meetings of the job for these.

        With `open=1` the asker says that it knows of meetings that may still be going on. A
        program that does not would drop the key that marks one, and take it for a meeting that
        is over: an older copy of the plugin in an agent's home, or a script of the person's.

        With `wording` the transcript is that of the words which it stands for, so that a reading
        in parts stays the same while the meeting goes on. The answer says of these words what
        their `wording` is and up to when they go. The marks are of all words of the meeting."""
        open = query.get("open") == ["1"]
        if identifier is not None:
            answer = transcribe.shown(self.store, self.archive.root, job, identifier,
                                      self.settings, open, query.get("wording", [None])[0])
            [meeting] = self._marked(job, [answer["meeting"]])
            answer["meeting"] = {**meeting, **answer.pop("read", {})}
            return answer
        found = meetings.listed(self.store, job, _number(query, "start"),
                                _number(query, "end"), self.settings, open)
        rates = {"rates": True} if self.store.autopilot.is_on(job) else {}
        return {"meetings": self._marked(job, found),
                "reading": self.store.job_settings.all(job)["read_meetings"], **rates}

    def _marked(self, job: str, found: list[dict]) -> list[dict]:
        return self.store.statements.marked(job, self.store.notes.marked(job, found))

    # A job's notes: `jobos.server.notes` has every rule, and these hand over to it.

    def notes(self, job: str, query: dict[str, list[str]],
              identifier: str | None = None) -> dict:
        """The notes of a job, or one of them. A document comes with its `wording`, by which a
        request to write statements says which text its quotes were taken from, and the record of a
        meeting with when that was."""
        self.store.job(job)
        if identifier is None:
            found = self.store.notes.asked(job, query)
            return {**found, "notes": self._with_their_times(job, found["notes"])}
        note = self.store.notes.note(job, identifier)
        if note["kind"] == "document":
            note["wording"] = statements.wording_of(note["text"])
        return {"note": self._with_their_times(job, [note])[0]}

    def _with_their_times(self, job: str, found: list[dict]) -> list[dict]:
        """These notes, where a record of a meeting that the job has gets the `began` and the
        `until` of that, as the list of meetings tells them. The identifier of a meeting looks like
        a time and is the one of its recordings, which can begin a quarter of an hour earlier."""
        of = {note["meeting"] for note in found if note["kind"] == "meeting"}
        met = {one["id"]: meetings.shown(meetings.told(self.store, one))
               for one in (self.store.meetings(job, open=True) if of else ()) if one["id"] in of}
        return [{**note, "began": one["began"], "until": one["until"]}
                if (one := met.get(note["meeting"])) is not None and note["kind"] == "meeting"
                else note for note in found]

    def record(self, job: str, query: dict[str, list[str]]) -> dict:
        """The record of a meeting or of a day (`Notes.record`), for the page. Its key opens no
        address of the notes, because the brief, the facts and the documents are there too."""
        self.store.job(job)
        meeting, day = (query.get(key, [None])[0] for key in ("meeting", "day"))
        return {"record": self.store.notes.record(job, meeting, day)}

    def write_note(self, job: str, body: dict) -> tuple[int, dict]:
        self.store.job(job)
        try:
            note, replaced = self.store.notes.write(job, body)
        except notes.NotesError as refusal:
            if refusal.code == "other_words":
                self.store.records.refused(job, body["meeting"])
            raise
        return (200 if replaced else 201), {"note": note, "replaced": replaced}

    def remove_note(self, job: str, identifier: str) -> dict:
        self.store.job(job)
        return {"note": self.store.notes.remove(job, identifier)}

    def brief(self, job: str) -> dict:
        """What an agent is told of a job when a chat begins. The time zone is not among it, because
        a chat keeps what it began with, and the zone can be changed while it goes on."""
        named, settings = self._job(job), self.store.job_settings.all(job)
        return {"job": named, "brief": self.store.notes.brief(job),
                "settings": {name: settings[name] for name in ("description", "person", "others")}}

    def _job(self, slug: str) -> dict:
        job = self.store.job(slug)
        return {"slug": job["slug"], "name": job["name"]}


def _number(query: dict[str, list[str]], key: str) -> int | None:
    try:
        return int(query[key][0]) if key in query else None
    except ValueError:
        raise Refusal(400, "bad_query", f"{key} is a whole number") from None


def _logged(text: str) -> str:
    """An address, or a line that has one, as the log gets it. What follows the `?` of an address
    that ends in `/search`, `/said`, `/notes`, `/statements`, `/piece` or `/front` is left out:
    these are words that somebody looks for on recorded screens, in what was said, in the notes of a
    job, in its statements, among its pieces of work or among the applications that were in front.
    So it is of `/activity` where that names an application, or has something encoded that could be
    the key for one. So is the pass in the address of a file that a browser saves. It is left out up
    to the end, because an address that was not written right can hold blanks."""
    return _KEPT_OUT.sub(r"\1", text)


def _bearer(authorization: str | None) -> str:
    scheme, _, token = (authorization or "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def _shown(client: Client) -> dict:
    return {"id": client.id, "name": client.name, "system": client.system, "job": client.job,
            "created_at": client.created_at, "seen_at": client.seen_at,
            "status": client.status, "revoked_at": client.revoked_at,
            "left_at": client.left_at}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "jobos"
    sys_version = ""
    timeout = 120          # a peer that goes silent does not hold a thread for ever
    disable_nagle_algorithm = True      # the body of an answer does not wait for the head's receipt
    service: Service       # set by `make_server`
    quiet = False          # set for an answer that leaves no line in the log

    def do_GET(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_PUT(self) -> None:
        self._handle("PUT")

    def _handle(self, method: str) -> None:
        self._unread = self._length()
        self.of_page = False        # set by `page` for a request that it answers
        self.way = "program"        # which way a change was made; `page.admits` sets "page"
        self.left_out = False       # whether the answer is the picture of such a moment
        self.sent: dict | None = None       # the body, where `page.admits` has read it
        try:
            if self.headers.get("Transfer-Encoding"):
                # Without a length there is no telling where this request ends.
                self._unread = 1
                raise Refusal(411, "length_required", "send Content-Length, not a chunked body")
            status, body = self._route(method, urlsplit(self.path))
        except (ConnectionError, TimeoutError):
            # The peer went away in the middle of its request. What arrived of an upload is
            # kept; there is nobody to answer.
            self.close_connection = True
            return
        except Refusal as refusal:
            status, body = refusal.status, refusal.body
        except (Refused, deletion.DeletionError) as refused:
            status = refused.status
            body = {"error": refused.code, "message": str(refused), **refused.more}
        except (StoreError, ArchiveError, timeline.TimelineError,
                meetings.MeetingsError, notes.NotesError, tasks.TasksError,
                text_api.TextError) as error:
            status = _STATUS.get(error.code, 400)
            body = {"error": error.code, "message": str(error), **getattr(error, "more", {})}
            if getattr(error, "received", None) is not None:
                body["received"] = error.received
        except Exception as error:
            if isinstance(error, OSError) or (method != "GET" and out_of_reach(error)):
                # The disk is full, or the archive or the records cannot be written. A client
                # keeps what it sent and tries again later. Of the records this is said to a
                # request that writes: one that reads had nothing to store.
                log.error("%s %s failed: %s", method, _logged(self.path), error)
                status, body = 507, {"error": "storage",
                                     "message": "the server could not store this"}
            else:
                log.exception("%s %s failed", method, _logged(self.path))
                status, body = 500, {"error": "server",
                                     "message": "the server failed on this request"}
        if self._unread:
            # Part of the request was never read, so this connection cannot carry another.
            self.close_connection = True
        if self.of_page:
            return page.send(self, status, body)
        if isinstance(body, bytes):
            data, kind = body, "image/jpeg"
        else:
            data, kind = json.dumps(body).encode("utf-8"), "application/json"
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        if self.left_out:
            self.send_header("X-JobOS-Left-Out", "1")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)
        reads_api.leave(self, method, status, body)
        if self._unread:
            self._take_the_rest()

    def _take_the_rest(self) -> None:
        """Take and drop what the sender still sends of a request that was answered early.

        Closing a connection that has unread input makes the system reset it, and a sender in
        the middle of its request then fails there without reading the answer. So this side
        says that it is done sending, takes what comes until the sender closes or falls silent
        for a second, for a bounded time in all, and only then closes.
        """
        try:
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(1.0)
            deadline = time.monotonic() + LINGER_SECONDS
            while time.monotonic() < deadline and self.connection.recv(65536):
                pass
        except OSError:
            pass

    def _route(self, method: str, url) -> tuple[int, dict | bytes]:
        service, path, headers = self.service, url.path, self.headers
        authorization = headers.get("Authorization")

        if (method, path) == ("GET", "/v1/health"):
            return 200, {"ok": True, "version": jobos.__version__}
        if (method, path) == ("POST", "/v1/pair"):
            return 201, service.pair(self._json())
        if (method, path) == ("POST", "/v1/status"):
            return 200, service.status(service.client(authorization), self._json())
        if (method, path) == ("POST", "/v1/leave"):
            client = service.client(authorization)
            self._json()
            return 200, service.leave(client)
        if (method, path) == ("POST", "/v1/delete"):
            client = service.client(authorization)
            return 200, service.deletions.by_client(client, self._json())
        if (method, path) == ("POST", "/v1/front"):
            return front_api.delivery(self, service.client(authorization))
        if method == "PUT" and path.startswith("/v1/segments/"):
            client = service.client(authorization)
            status, body = service.upload(
                client, path.removeprefix("/v1/segments/"), headers.get("Content-Range"),
                headers.get("X-JobOS-SHA256"), self._unread, _Counted(self),
                headers.get("X-JobOS-Ended"), headers.get("X-JobOS-Call"))
            return status, body
        if (method, path) == ("GET", "/v1/reader/plan"):
            return tasks_api.plan(self, service.client(authorization), url.query)
        if (method, path) == ("POST", "/v1/reader/pass"):
            return tasks_api.delivery(self, service.client(authorization))

        if path.startswith("/v1/owner/"):
            forwarded = any(headers.get(name) for name in ("Forwarded", "X-Forwarded-For"))
            # The one address of the owner that asks for no token: a program asks it to
            # learn whether this is the server its token belongs to, before it sends it.
            if (method, path) == ("GET", "/v1/owner/proof"):
                # For this end of the connection that the question came over, which is not
                # what the listener is bound to where it listens on every address. One comes
                # before every request of a program, and that one has a line in the log.
                proof = service.proof(parse_qs(url.query), self.client_address[0],
                                      forwarded, *self.connection.getsockname()[:2])
                self.quiet = True
                return 200, proof
            # A page key is let through to what it may read or change, and refused for all else.
            if not page.admits(self, method, path, forwarded):
                service.owner(authorization, self.client_address[0], forwarded)
                page.hold(self, path, url.query)
            if (method, path) == ("GET", "/v1/owner/jobs"):
                return 200, service.jobs()
            if (method, path) == ("POST", "/v1/owner/jobs"):
                return 201, service.add_job(self._json())
            if (method, path) == ("POST", "/v1/owner/invites"):
                return 201, service.invite(self._json())
            if (method, path) == ("GET", "/v1/owner/clients"):
                return 200, service.clients()
            if (method, path) == ("POST", "/v1/owner/stop"):
                return 200, service.stop()
            match = re.fullmatch(r"/v1/owner/clients/([^/]+)/revoke", path)
            if method == "POST" and match:
                return 200, service.revoke(match.group(1))
            match = re.fullmatch(r"/v1/owner/jobs/([^/]+)/(segments|timeline|frame)", path)
            if method == "GET" and match:
                query = parse_qs(url.query)
                if match.group(2) == "frame" and not self.of_page:
                    job_settings.give_a_picture(service.store, match.group(1))
                answer = getattr(service, match.group(2))(match.group(1), query)
                self.left_out = (match.group(2) == "frame"
                                 and service.left_out(match.group(1), query))
                return 200, answer
            match = re.fullmatch(r"/v1/owner/jobs/([^/]+)/meetings(?:/([^/]+))?", path)
            if method == "GET" and match:
                answer = service.meetings(match.group(1), parse_qs(url.query), match.group(2))
                if match.group(2) and self.of_page:
                    answer["meeting"]["handed"] = service.store.records.handed(*match.groups())
                return 200, {**answer, **agent_state.beside(self, match.group(1))}
            match = re.fullmatch(r"/v1/owner/jobs/([^/]+)/notes(?:/([^/]+))?", path)
            if method == "GET" and match:
                return 200, service.notes(match.group(1), parse_qs(url.query), match.group(2))
            if method == "POST" and match and match.group(2) is None:
                return service.write_note(match.group(1), self._json(notes.BODY_BYTES))
            match = re.fullmatch(r"/v1/owner/jobs/([^/]+)/notes/([^/]+)/remove", path)
            if method == "POST" and match:
                self._json()
                return 200, service.remove_note(match.group(1), match.group(2))
            match = re.fullmatch(r"/v1/owner/jobs/([^/]+)/record", path)
            if method == "GET" and match:
                return 200, service.record(match.group(1),
                                           parse_qs(url.query, keep_blank_values=True))
            match = re.fullmatch(r"/v1/owner/jobs/([^/]+)/brief", path)
            if method == "GET" and match:
                return 200, service.brief(match.group(1))
            match = re.fullmatch(r"/v1/owner/jobs/([^/]+)/deletions", path)
            if method == "GET" and match:
                return 200, {"deletions": deletion.listed(service.store, match.group(1))}
            if method == "POST" and match:
                return 200, service.deletions.by_owner(match.group(1), self._json())
            for owner in OWNERS:
                answer = owner(self, method, path, url.query)
                if answer is not None:
                    return answer
            # The page, from here to the end: `jobos.server.page` answers all of it. These
            # two are the owner's as those above are, and a page key reads the second.
            if (method, path) == ("POST", "/v1/owner/page-ticket"):
                return 201, page.ticket(self)
            match = re.fullmatch(r"/v1/owner/jobs/([^/]+)/play", path)
            if method == "GET" and match:
                if not self.of_page:
                    job_settings.give_a_picture(service.store, match.group(1))
                return 200, page.played(self, match.group(1), parse_qs(url.query))
        answer = page.route(self, method, path)
        if answer is not None:
            return answer
        raise Refusal(404, "not_found", "there is nothing at this address")

    def _length(self) -> int:
        try:
            return max(0, int(self.headers.get("Content-Length", "0")))
        except ValueError:
            return 0

    def _json(self, most: int = MAX_JSON_BYTES,
              read: Callable[[bytes], Any] = strict_json) -> dict:
        """The body of the request, which has to be a JSON object of `most` bytes at the most, as
        `read` gives it. Where `page.admits` has read the body, it is the one that was held against
        the page's list, and nothing is read here."""
        if self.sent is not None:
            return self.sent
        if self._unread > most:
            raise Refusal(413, "too_large", f"this request is at most {most // 1024} KiB")
        data = self.rfile.read(self._unread)
        self._unread -= len(data)
        try:
            body = read(data or b"{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise Refusal(400, "bad_json", "the request is not JSON") from None
        except (ValueError, RecursionError) as error:
            raise Refusal(400, "bad_json", f"the request cannot be read: {error}") from None
        if not isinstance(body, dict):
            raise Refusal(400, "bad_json", "the request is not a JSON object")
        return body

    def log_error(self, format: str, *args: Any) -> None:
        """Pass on what the standard library reports of a request, except that a
        connection timed out: of that nothing is written.

        The standard library's handler reports here, in words of its own, that nothing
        arrived on a connection for `timeout` seconds. A browser keeps a connection open
        after its last request, so that is ordinary, and the line read like a failure of
        the server. The report is known by the `TimeoutError` that comes with it, not by
        its words.

        The same report is made of a peer that falls silent in the head of a request, or
        that does not take its answer. Nothing is written of these either, as `_handle`
        writes nothing of a peer that falls silent in the body of a request.

        Of a request for a search, for notes, for statements, for a piece of work, for windows or
        for a file that the library refused it is written that this was so and not why: its sentence
        can repeat a word of the address without the address. The line of the request comes next in
        the log and has the status.
        """
        if any(isinstance(arg, TimeoutError) for arg in args):
            return
        if _KEPT_OUT.search(self.requestline):
            format = ("a request for a search, for notes, for statements, for a piece of work, "
                      "for windows or for a file could not be read")
            args = ()
        super().log_error(format, *args)

    def log_request(self, code: Any = "-", size: Any = "-") -> None:
        """Write the line of an answer, except for one that is `quiet`. The next over the same
        connection has a line again, also where the library refuses that request by itself."""
        quiet, self.quiet = self.quiet, False
        if not quiet:
            super().log_request(code, size)

    def log_message(self, format: str, *args: Any) -> None:
        log.info("%s %s", self.address_string(),
                 format % tuple(_logged(arg) if isinstance(arg, str) else arg for arg in args))


class _Counted:
    """The body of a piece of a recording as a stream that keeps count of what is left unread. It
    gives a piece up that comes too slowly (`PACE_BYTES`): the piece has the name of its recording
    for itself for as long as it takes. Only the time counts in which the sender is waited for, and
    not that in which this side waits for the name or for its disk."""

    def __init__(self, handler: Handler):
        self.handler = handler
        self.left, self.came = SLOW_SECONDS, 0      # what is left of the minute, and what has come

    def read(self, size: int) -> bytes:
        """What has come, `size` bytes at the most, and nothing at the end. Waits for the first
        byte of it alone."""
        size = min(size, self.handler._unread)
        if not size:
            return b""
        if self.came >= PACE_BYTES:
            self.left, self.came = SLOW_SECONDS, 0
        connection, began = self.handler.connection, time.monotonic()
        try:
            if self.left <= 0:
                raise TimeoutError
            connection.settimeout(min(self.left, self.handler.timeout))
            data = self.handler.rfile.read1(size)
        except TimeoutError:
            if self.left > self.handler.timeout:
                raise       # it fell silent, as a peer can in any request
            raise Refusal(408, "too_slow", "this recording comes too slowly, at less than a "
                                           "kilobyte a second. What has arrived is kept") from None
        finally:
            connection.settimeout(self.handler.timeout)
        self.left -= time.monotonic() - began
        self.handler._unread -= len(data)
        self.came += len(data)
        return data


EXCLUSIVE = getattr(socket, "SO_EXCLUSIVEADDRUSE", ~socket.SO_REUSEADDR)
"""The socket option by which a listener on Windows takes its address for itself alone.
Python names it on Windows only. Elsewhere this value is never given to a socket."""


def socket_options(system: str) -> list[tuple[int, int, int]]:
    """The options a listener sets on its socket before it binds, on the system `system`
    (`os.name`), each as level, name and value.

    Everywhere but on Windows it asks for reuse of the address, so that a server that is
    started again need not wait until the system has forgotten the connections of the one
    before. A second listener on an address that is listened on is refused there all the
    same. Windows reads the same option as leave to bind an address that is in use: a second
    server would start beside the first, and each would get some of the requests. So there
    the listener takes the address for itself alone, which also keeps any other program from
    binding it.
    """
    if system == "nt":
        return [(socket.SOL_SOCKET, EXCLUSIVE, 1)]
    return [(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)]


class Listener(ThreadingHTTPServer):
    """The server's listener, which binds without a question to the resolver.

    `HTTPServer` has the resolver name the address it binds, for a `server_name` that nothing
    of JobOS reads, and does not listen until the answer is there. A resolver that is slow
    about a loopback address would hold every start of the server for as long.
    """

    allow_reuse_address = False     # `server_bind` sets what the system needs itself

    # How many connections may wait until they are taken: 128 is the most that macOS allows
    # where nobody has set it otherwise. Before Python 3.15 `socketserver` asks for five, and
    # macOS refuses a connection that finds no place, where Linux lets it wait. A person who
    # moved quickly along the bar of a day on a Mac was told that the server does not answer.
    request_queue_size = 128

    def server_bind(self) -> None:
        for level, name, value in socket_options(os.name):
            self.socket.setsockopt(level, name, value)
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address) -> None:
        """Note in the log that the handler of a request ended by an error.
        `socketserver` would print the traceback of every such error to standard error,
        around the log.

        A peer that resets its connection, closes it before it has read its answer or
        falls silent ends its handler that way, and that is no fault of the server: it
        leaves one line. Any other error is one, and leaves its traceback.
        """
        error = sys.exception()
        if isinstance(error, (ConnectionError, TimeoutError)):
            log.info("the connection from %s:%s broke off (%s)", *client_address[:2],
                     type(error).__name__)
        else:
            log.exception("a request from %s:%s failed", *client_address[:2])


def make_server(service: Service, host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    """A listener for `service`. Port 0 takes any free port; `server_address` says which."""
    handler = type("Handler", (Handler,), {"service": service})
    server = Listener((host, port), handler)
    server.daemon_threads = True
    return server
