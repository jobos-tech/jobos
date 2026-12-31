# The client's protocol

A JobOS server takes recordings from clients: the computers that are recorded. This document
describes what a client and the server say to each other, request by request. It is written
for somebody who wants to deliver recordings from a program of their own, in any language, and
it is meant to be enough for that without reading JobOS. The server cannot tell such a program
from the client that JobOS ships, and treats it the same.

A client is paired with a server once, with a code that the server's owner gives it, and gets
a token. With the token it reports what it is doing, delivers its recordings as files, and in
the end says that it leaves. The client opens every connection. The server never calls a
client.

| Request | What it is for |
|---|---|
| [`GET /v1/health`](#get-v1health) | finding out that a JobOS server answers at an address |
| [`POST /v1/pair`](#post-v1pair) | using a pairing code, which gives the client its token |
| [`POST /v1/status`](#post-v1status) | reporting what the client is doing |
| [`PUT /v1/segments/<name>`](#put-v1segmentsname) | delivering a recording, whole or in pieces, and asking where its delivery stands |
| [`POST /v1/front`](#post-v1front) | delivering what the client noted of which window was in front |
| [`POST /v1/delete`](#post-v1delete) | having the server delete what this client delivered of a stretch of time |
| [`POST /v1/reader/pass`](#post-v1readerpass) | delivering what was read of the person's chats |
| [`POST /v1/leave`](#post-v1leave) | ending the pairing |

[What every request has in common](#what-every-request-has-in-common) comes first.
[A delivery in two pieces](#a-delivery-in-two-pieces) shows two requests and their answers in
full. [What a recording is](#what-a-recording-is) says how a file is named and what it has to
hold, [What a client does](#what-a-client-does) how a client is expected to behave, and
[What is not promised](#what-is-not-promised) where the limits of this document are.

## What every request has in common

The server speaks HTTP/1.1. A client is given the server's address as `http://HOST:PORT`, or
as `https://HOST` where the owner has put a proxy that speaks TLS in front of the server, and
adds the addresses below to it. A server that was not told otherwise listens on
`127.0.0.1:8760`.

- **Bodies.** A request that has a body says how long it is in `Content-Length`. A body that is sent
  in chunks is refused. The body of `pair`, `status`, `delete` and `leave` is one JSON object in
  UTF-8 of at most 64 KiB, that of `front` is one of at most 256 KiB, and that of `reader/pass` one
  of at most 4 MiB. `Content-Type` is not read. The body of a piece of a recording is the bytes
  themselves. Lists and objects are nested in at most 20 levels, and every number is one that JSON
  has and a double can hold: `NaN`, `Infinity` and `1e999` are refused with `bad_json`, although
  some libraries write or read them. In the body of `front` only the entry that has such a thing
  counts as damaged, and the others are taken.
- **The token.** Every request but `health` and `pair` carries `Authorization: Bearer <token>`
  with the token that `pair` gave.
- **Answers.** An answer is one JSON object, sent with `Content-Type: application/json` and a
  `Content-Length`. A status from 200 to 299 says that the request was done. Every other
  answer is a refusal and holds `error`, a word that a program can act on, and `message`, a
  sentence for a person.
- **Connections.** The server leaves a connection open for further requests, and closes one
  on which nothing arrives for 120 seconds. Where it answers before it has read the whole
  body of a request, the answer carries `Connection: close`, and the next request needs a new
  connection.

Beside what HTTP itself gives a meaning to, the server reads these headers of a client's
request and no others:

| Header | Sent with | Value |
|---|---|---|
| `Authorization` | every request but `health` and `pair` | `Bearer <token>` |
| `Content-Length` | every request that has a body | the length of the body in bytes |
| `Content-Range` | `PUT /v1/segments/<name>` | which bytes of the file the body holds, or a question; see there |
| `X-JobOS-SHA256` | `PUT /v1/segments/<name>` | the SHA-256 of the whole file, as 64 hexadecimal digits |
| `X-JobOS-Ended` | `PUT /v1/segments/<name>`, if the client knows it | when the recording in the file ended, in whole seconds since 1970 |
| `X-JobOS-Call` | `PUT /v1/segments/<name>`, if the client knows of a call | the `call` of [a report](#post-v1status), as JSON |
| `Transfer-Encoding` | no request | a request that carries it is refused |

Any request can be refused in these ways. The tables further down add what each request can
be refused for besides.

| Status | `error` | When |
|---|---|---|
| 404 | `not_found` | nothing is served at this address, or not with this method |
| 411 | `length_required` | the request carries `Transfer-Encoding` |
| 500 | `server` | the server failed on the request; this is a fault of the server, and the request can be sent again later |
| 507 | `storage` | the server could not write: its disk is full, or its records cannot be written; the request can be sent again later |

A request with another method than `GET`, `POST` and `PUT` is answered with status 501 by the
HTTP library, and that answer is not JSON.

## `GET /v1/health`

Says that a JobOS server is there. It needs no token and has no body.

| Status | Body | When |
|---|---|---|
| 200 | `{"ok": true, "version": "<version>"}` | always; `version` is the version of JobOS that the server runs |

```json
{"ok": true, "version": "0.0.1"}
```

## `POST /v1/pair`

Uses a pairing code. It needs no token: the code is what the client has. The owner makes a
code for one job with `jobos server invite JOB`. A code is good for fifteen minutes and for
one pairing.

```json
{"code": "K5K7-A72W-8KGN", "name": "laptop", "system": "linux"}
```

| Field | Value |
|---|---|
| `code` | the pairing code. Hyphens, spaces and the case of its letters do not count. |
| `name` | the name under which the owner sees this client. What cannot be printed becomes a space, white space in it is tidied, it is cut to 80 characters, and a client without one is called `computer`. |
| `system` | `linux`, `macos` or `windows` |

Other fields are not read. The client that JobOS ships also sends its `version`.

| Status | Body | When |
|---|---|---|
| 201 | the pairing, as below | the code was good, and it is used up now |

```json
{"client": "c_0123456789ab", "token": "the-token-from-pairing",
 "job": {"slug": "acme", "name": "Acme Ltd"}, "server": {"version": "0.0.1"}}
```

`client` is the identifier the server gave this client, and `job` is the job its recordings
are kept for. `token` is the client's credential from now on. The server keeps a digest of it
and cannot give it out a second time, so an answer that is lost on the way costs the pairing:
the code is used up, and the owner makes another.

| Status | `error` | When |
|---|---|---|
| 400 | `bad_json` | the body is not JSON, or is JSON and not an object |
| 413 | `too_large` | the body is longer than 64 KiB |
| 400 | `bad_system` | `system` is none of the three words; the code stays good |
| 403 | `bad_code` | the code is not known, was used before, or is older than fifteen minutes |

## `POST /v1/status`

Reports what the client is doing. The body is a JSON object of the client's own making. The
server keeps the newest report as it came, with the time at which it came, and shows both to
the owner. It requires nothing of the object, an empty one is a report too, and a request
without a body counts as an empty object. The client that JobOS ships reports every 60 seconds,
and says this of itself:

```json
{"client": {"version": "0.0.1", "system": "linux"}, "paused": false,
 "ring": {"segments": 3, "bytes": 5347812, "oldest": 1773483300, "newest": 1773483900},
 "waiting": 1, "call": null, "recorder": null}
```

`ring` describes the recordings of this pairing that are still on the client and `waiting` counts
the finished ones that the server does not have yet. `recorder` is what the recorder says of
itself, an object, or `null` where there is nothing to say.

`call` is the last call at this computer, such as `{"since": 1773482400, "ended": 1773484200}`, in
whole seconds since 1970 and in at most twelve digits. `ended` is `null` while the call goes on, and
`call` is `null` where the client knows of none. The server goes by it when it says that the record
of a meeting is due. That of a meeting that may still be going on is not while a call goes on,
which a report says for three minutes. When the call has ended, the record is due as soon as every
word up to then was heard. Where a client says nothing of calls, or something that cannot be true,
the server waits for a silence. It also keeps the times of each call that it is told of, because it
finds a meeting in less sound where there was a call.

The server makes one word of the newest report and its age, for what the computer does now. The
agent's tool `jobos_computers` gives it as `state`. The server's page has a sentence for it in the
view Computers and, while the computer does not record, a few words behind its name on the bars of
the last hours. The first of these that holds is the word:

| Word | When |
|---|---|
| `stopped` | `recorder.video.state` and `recorder.audio.state` are both `stopped` |
| `silent` | the report is more than three minutes old |
| `paused` | `paused` is true |
| the text of `recorder.capture.gate` | there is one: `recording` while the client records, and another word for why it records nothing |

Where none of them holds, the computer has no word, and the page says that no recorder runs there.
So a program that records by itself reports `{"capture": {"gate": "recording"}}` as its `recorder`
while it does. The words that JobOS knows stand in `docs/capture.md`, under "The gate", `ring_away`
and `disk_full` among them.

Beside that the view Computers shows when the report came, `client.version` as the version of JobOS
and `waiting` as the number of recordings that wait there to be sent. For a word that the page does
not know it shows the text that `recorder.sentences` has under that word, or else the word. The name
and the system are those of the pairing.

| Status | Body | When |
|---|---|---|
| 200 | `{"ok": true, "job": {...}, "time": <seconds>}` | the report is kept |

```json
{"ok": true, "job": {"slug": "acme", "name": "Acme Ltd"}, "time": 1773483605.25}
```

`job` is the job this client records for. The owner can give it another name, and the client that
JobOS ships keeps the one of the newest answer. `time` is the server's clock in seconds since 1970.
A report is also how a client that has nothing to deliver learns that its pairing was ended.

| Status | `error` | When |
|---|---|---|
| 401 | `unauthorized` | there is no token, or the server knows no client by it |
| 410 | `revoked` | the owner has ended this client's pairing |
| 410 | `left` | the client has ended its pairing itself |
| 400 | `bad_json` | the body is not JSON, or is JSON and not an object |
| 413 | `too_large` | the body is longer than 64 KiB |

## `POST /v1/leave`

Ends the pairing from the client's side. It needs no body; one that is sent has to be a JSON
object, and nothing in it is read.

| Status | Body | When |
|---|---|---|
| 200 | `{"ok": true}` | the pairing is ended |

```json
{"ok": true}
```

From then on every request with this token is refused with `left`, a second `leave` among
them. What the client delivered stays on the server.

| Status | `error` | When |
|---|---|---|
| 401 | `unauthorized` | there is no token, or the server knows no client by it |
| 410 | `revoked` | the owner has ended this client's pairing already |
| 410 | `left` | the client has left already |
| 400 | `bad_json` | the body is not JSON, or is JSON and not an object |
| 413 | `too_large` | the body is longer than 64 KiB |

## `PUT /v1/segments/<name>`

Delivers one recording. A recording is one file, and `<name>` is its name, which says what it
holds and from when ([What a recording is](#what-a-recording-is)). The address takes two
kinds of request, which `Content-Range` tells apart:

- **A question** has `Content-Range: bytes */<total>` and no body. It asks where the delivery
  of this file stands.
- **A piece** has `Content-Range: bytes <first>-<last>/<total>` and, as its body, the bytes
  of the file from `<first>` to `<last>`. Both are counted from 0, and `<last>` is the last
  byte that is sent.

`<total>` is the size of the whole file in bytes, from 1 byte to 4 GiB. One piece holds at
most 64 MiB, and a file may be sent as a single piece. Every request of a delivery, question
or piece, carries `X-JobOS-SHA256` with the SHA-256 of the whole file. The server knows a
delivery by the client, the name and that digest, and what it has of one it keeps until the
rest arrives, however long that takes, or until a deletion takes it ([What was deleted stays
deleted](#what-was-deleted-stays-deleted)). A file that has changed on the client has another
digest, so its delivery begins at its first byte, and when it is complete it replaces the file that
the server had under the name.

The pieces of a delivery are sent in order. Each has to begin at the byte where the delivery
stands, which is the `received` of the answer before it.

`X-JobOS-Ended` says when the recording in the file ended, in whole seconds since 1970, in
digits alone and in at most twelve of them. For a file that its writer closed, that is when it
was last written. For a file that was never closed, as after a loss of power, it is where its
content ends: Windows, for one, gives a file the time of its last write only when it is closed.
A client that cannot tell where the content ends sends no such header. A deletion then takes the
recording to reach 10 seconds past the end of its period. The server takes the value from the
request that completes the delivery, so a client that knows it sends it with every request. It is
kept as the end of the recording when it lies between the start that the name gives and 10 seconds
after the end of that period. Any other value is left out of the records, and the delivery is taken
all the same.

`X-JobOS-Call` holds the `call` of [a report](#post-v1status) as it is at that moment. A client that
closes its recording of the sound when a call ends says with it that the call has ended, and the
server need not wait for the next report. The value comes from the request that completes the
delivery and stands in the last report until the next one.

| Status | Body | When |
|---|---|---|
| 200 | `{"complete": true, "received": <total>}` | The server holds this file: one of this name, digest and size is in its archive. It says so to a question and to a piece alike, and reads nothing of a piece. |
| 200 | `{"complete": true, "received": <total>, "deleted": true}` | The server takes no copy of this recording, because [a person had it deleted](#what-was-deleted-stays-deleted). It says so to a question and to a piece alike, and drops what a piece brings. |
| 200 | `{"complete": false, "received": <n>}` | To a question: `<n>` bytes of this delivery have arrived, 0 where none has. |
| 202 | `{"complete": false, "received": <n>}` | To a piece: it is added, and the server now has the first `<n>` bytes. |
| 201 | `{"complete": true, "received": <total>}` | The last byte is there, the digest of what arrived is the one announced, and the file is in the archive. Said to the piece that brings the last byte, and to a question about a delivery whose last byte arrived earlier without the delivery being finished. |

`complete: true` says that the client has nothing more to send for this name. Until a client has
read it, the file is not delivered. Where no `deleted` stands beside it, it is also the server's
word that it has the file, byte for byte.

The server says of a file that it holds it only while the file lies in its archive with the
size that was noted for it. A file that is gone from there counts as one that was never
delivered: a question about it is answered with `complete: false`, and the client sends it
again. That is so as well for a picture file that the server deleted itself because it keeps
video for a limited number of days.

### What was deleted stays deleted

A person can have a stretch of time deleted on the server: its owner there, or the client itself
with [`POST /v1/delete`](#post-v1delete). From then on the server takes no recording that the
deletion covers. It answers every request that delivers one with `deleted: true`, which says that
it holds no copy, by a person's word. `complete` stands beside it, so a client that does not know
`deleted` goes on with its next recording. One that knows it deletes its own copy at once. What had
arrived of a delivery that was not finished goes with the deletion where the recording may hold a
moment of the stretch. Nobody knows when that recording ended, so this can be one that ended before
the stretch. A question about it is then answered with `received` 0, and the client sends it again.

A deletion covers two kinds of recording:

- One that it removed from the server. The server knows it by its name, whatever end is reported
  for it now.
- One that may hold a moment of the deleted stretch, as the request describes it: from the start
  that its name gives to the end that `X-JobOS-Ended` reports. Without that header, or with a value
  that is left out of the records, the recording is judged as if it went on until 10 seconds after
  the end of its period. So one that had ended before the stretch is taken where its client says
  when it ended, and may be turned away where it does not.

A deletion holds for the computer and not for one pairing. A client that was paired anew for the
same job under the same name is covered as its earlier pairing was, where that one had ended by then
and no other computer of the job had had the name. A client that is paired while another pairing of
its name is in force is another computer to the server, and stays one when that pairing ends. So is
a client with another name. A deletion of a whole job covers every client of the job, also one that
is paired later.

### When the server has no room

The server stops taking recordings before its disk is full. It keeps 5 GB of that disk free, or as
many gigabytes as its setting `min_free_gb` says, and none where that is 0. It looks at the free
room each time it is about to write a piece, and refuses with `reserve` one that would leave less.
Nothing of that piece is written. What arrived of the delivery before stays, so the delivery goes on
from there once there is room. The server deletes nothing to make room.

Nothing but a piece is refused for this. A question writes nothing, so it is answered as ever, and a
recording that the server holds is confirmed however little room there is. The pieces of other
deliveries that arrive at that moment count, so a piece can be refused that is taken a little later,
and a small piece may still be taken where a larger one is refused.

That room is kept free from recordings alone. The server goes on writing its records and what it
makes of the recordings, and other programs write on the same disk, so the disk can fill all the
same. A piece that the server then cannot write is refused with `storage`. So is a question about a
delivery that has arrived whole, while the records have no room for it. What arrived stays, and the
first question that finds room finishes the delivery.

| Status | `error` | When |
|---|---|---|
| 401 | `unauthorized` | there is no token, or the server knows no client by it |
| 410 | `revoked` | the owner has ended this client's pairing |
| 410 | `left` | the client has ended its pairing itself |
| 400 | `bad_name` | `<name>` is not [the name of a recording](#its-name) |
| 400 | `bad_range` | `Content-Range` is missing or has another form; a question has a body; the length of a piece is not what its range says; or the piece reaches past `<total>` |
| 413 | `too_large` | the piece is longer than 64 MiB |
| 400 | `bad_checksum` | `X-JobOS-SHA256` is missing or is not 64 hexadecimal digits |
| 400 | `bad_size` | a piece of a file whose `<total>` is 0 or more than 4 GiB |
| 408 | `too_slow` | the piece brought less than 60 KiB in a minute, and not its end. What arrived of it stays. The client keeps the file and tries again later. |
| 409 | `out_of_step` | the piece does not begin where the delivery stands. The answer holds `received`, the byte at which the next piece has to begin. |
| 422 | `checksum` | the last byte arrived, and the digest of what arrived is not the one announced. Said to the piece that brings the last byte, and to a question about a delivery whose last byte arrived earlier. The server has dropped all of it: the answer holds `received` with 0, and the delivery begins again at the first byte. |
| 409 | `incomplete` | two requests for the same delivery crossed, and this one found it changed under it. A question says where it stands now. |
| 507 | `storage` | the server could not write: its disk is full, or its archive cannot be written. The client keeps the file and tries again later. |
| 507 | `reserve` | the server [keeps some of its disk free](#when-the-server-has-no-room), and this piece would leave less than that. What arrived of the delivery before it stays. The client keeps the file and tries again later. |

## `POST /v1/front`

Delivers what the client noted of which window was in front of its computer. The client that JobOS
ships does this on a Mac, on Windows, on Linux with X11 and, with an extension of the desktop, on
GNOME with Wayland.

A client keeps such a log in files, one for each [period](#periods) as for its recordings, and sends
what a file says once it has finished the file. That is a stretch, and one request brings up to 200
stretches, the oldest first:

```json
{"stretches": [{"from": 1773483300, "to": 1773483600.2,
                "rows": [[1773483300.4, "firefox", "Firefox", "Mail - user@example.com"],
                         [1773483391.0, null, null, null],
                         [1773483412.6, "calc", "LibreOffice Calc", "north-shelves-count.ods"]],
                "untouched": [[1773483431.2, 1773483540.7]]}]}
```

| Field | Value |
|---|---|
| `from` | when the stretch begins, in seconds since 1970, with a fraction or without one as every moment here |
| `to` | when it ends: the moment at which the client last wrote in the file |
| `rows` | the windows in the order in which they came to the front, and none where no window was in front |
| `untouched` | the times in which nobody touched a key or the mouse of the computer, each as a list of two moments, `[<from>, <to>]`; missing where the computer does not say it |

A row is a list of four: the moment at which the window came, the application as the computer's
system calls it, the application's name for a person, and the title of the window. The title is
`null` where the client keeps no titles. A row with `null` in all three places says that something
was open which is not recorded, and a client sends nothing of what that was. A window was in front
until the moment of the next row, and the last one until `to`.

A time in `untouched` goes from the last key or mouse event to the next one, or to `to`. The client
that JobOS ships gives those of a minute or more. While no window is in front, as on a bare desktop,
it sends such a time in a stretch of its own, without a row. One can have begun up to a minute
before `from`, because a client knows of it only once it lasts for that long. The server takes no
more than that minute of what lies before the stretch. An empty list says that the computer was used
all the time, which is not the same as no list. A time that the server cannot read is passed over,
and the rest of the stretch is taken. A server from before this field passes over the whole of it.

The server puts what a stretch says in the place of all that it had of this client and that time, so
a request that is sent twice changes nothing. Of the seconds that two stretches share, the one that
began later tells, in whatever order they come. A stretch counts for 310 seconds at the most, as
long as a recording can be: a computer that slept writes in the file that it had open once more when
it wakes. Of each text the first 300 characters are kept.

Of two times the server keeps nothing, and a stretch of them counts as taken all the same:

- the time around a stretch that a person [had deleted](#what-was-deleted-stays-deleted). It is
  whole periods, from the beginning of the first to 10 seconds past the end of the last one of which
  a recording can hold a moment of the deleted stretch. What began after this client itself had
  [asked for the deletion](#post-v1delete) is taken all the same: before a client asks, it ends each
  recording that holds a moment of the deleted stretch, and the log that goes with it. The two
  clocks can differ, so up to 10 seconds before that count as after it;
- what is longer ago than the server keeps the words that it reads on the screens. It keeps them for
  good unless its owner has set a number of days.

| Status | Body | When |
|---|---|---|
| 200 | `{"taken": <n>}` | The server has taken the stretches, and the client has nothing more to send of them. |
| 200 | `{"taken": <n>, "damaged": [<place>, ...]}` | It could not read those at these places of the list, which are counted from 0, and has taken the others. It could not read them another time either, so the client lets go of them as well. |

```json
{"taken": 2, "damaged": [1]}
```

A stretch cannot be read where one of the three fields is missing or is of another kind, where it
ends before it begins, where a moment lies before 1970 or after the year 2999, and where a row is no
list of four or has a name or a title beside no application.

| Status | `error` | When |
|---|---|---|
| 401 | `unauthorized` | there is no token, or the server knows no client by it |
| 410 | `revoked` | the owner has ended this client's pairing |
| 410 | `left` | the client has ended its pairing itself |
| 400 | `bad_json` | the body is not JSON, or is JSON and not an object |
| 400 | `bad_request` | `stretches` is missing or is no list |
| 413 | `too_large` | the body is longer than 256 KiB, or brings more than 200 stretches |

The server of an older JobOS does not know this request and answers it with `not_found`.

## `POST /v1/delete`

Has the server delete what this client delivered of a stretch of time, or say beforehand [what that
would delete](#asking-before-a-deletion). The body of a deletion is a JSON object with these three
fields and no others:

| Field | Value |
|---|---|
| `id` | 32 hexadecimal digits in lower case that the client makes up, new ones for each deletion |
| `from` | the first moment of the stretch, in whole seconds since 1970 |
| `to` | the moment at which it ends, which is no part of it any more |

Whole recordings are deleted: every one of this pairing that may hold a moment of the stretch. A
recording holds every second from its start to its end, both included. Its end is the one that
its delivery reported, and a recording whose end the server does not know may reach 10 seconds
past the end of its period. What this client [noted of its windows](#post-v1front) goes with them:
for the stretch, for the time of these recordings, and for the rest of the periods around the
stretch where no recording of the picture stays. The words that were read on the screens in these
recordings go too, and so do the transcripts of the meetings that were heard in them and the records
that were written of those meetings. A record stays where nobody spoke in what goes of its meeting,
and no call of it goes. A statement goes as well where its quote was heard in one of
them or may have been: it is a sentence that was written down about the job, with words of a meeting
as its quote. Where it is something that the person promised, its line on the list of their tasks is
closed. A download, which is a stretch that the server's owner keeps as video files, goes
whole where one of these recordings is in it. The time of these recordings is taken out of the
pieces of work that it was given to, with the sentences that rest on it. What an earlier pairing of
the same computer delivered stays: the server's owner can delete it. What the client delivers of the
stretch later
[is turned away](#what-was-deleted-stays-deleted).

| Status | Body | When |
|---|---|---|
| 200 | the deletion, as below | the recordings are deleted, now or by an earlier request with this `id` |

```json
{"number": 7, "removed": {"from": 1773483300, "to": 1773484199}, "recordings": 6,
 "bytes": 5347812, "meetings": 1, "notes": 1, "statements": 3, "downloads": 0, "work": 1,
 "replies": 2, "unfinished": 0}
```

`removed` reaches from the start of the first recording that went to the end of the last, which is
usually more than was asked for. It is `null` where the server had no such recording. `recordings`,
`bytes`, `meetings`, `notes` and `downloads` count the recordings, their size by the server's
records, the meetings that lost their transcript, the records of meetings that went and the
downloads that went. `unfinished` counts the things that the server has not removed yet, such as a
file that another program has open or a deleted recording that is being played at that moment. It
goes on trying by itself. `number` is what the server's owner finds the deletion under. `statements`
counts the statements that went, `work` the pieces of work that lost time, and `replies` the drafted
replies that lost their words. Each of the three is `null` for a deletion that the server carried
out before it knew them. The server of an older JobOS leaves out `statements`, `downloads`, `work`
and `replies`.

The owner's agent can be writing the record of one of these meetings at that moment. The server
refuses that record when it comes, because its words are gone, but the message with which the agent
tells of the meeting may still arrive. The first answer has `being_written` then, a list with `from`
and `to` of each such record: when its first word was said and when its last one ended, in whole
seconds since 1970. Every other answer leaves the field out.

Where records of meetings went, the first answer has `records_of`, a list with `from` and `to` of
the meeting of each: when that began and when it ended, as everybody is told of it, in whole seconds
since 1970. The field is left out where the server does not have one of these meetings any more, and
`notes` alone counts the records then. The server of an older JobOS never sends it.

Seven more numbers are in the first answer where they are not 0, and count what went beside the
rest: `windows`, `promises`, `tasks`, `with_words`, `calendars`, `preparations` and `so_far`, as
[the answer beforehand](#asking-before-a-deletion) has them. Two others, left out as well where they
are 0, say what the deletion does not reach: `titles_left` counts the pieces of work that keep a
title which was given for time that is gone, and `read_by` the agents that have read some of that
time.

A client that got no answer sends the request again with the same `id`, `from` and `to`. So does one
that was told of something unfinished, until nothing is. Where the server has carried the deletion
out, it answers with it, says how much of it is unfinished now, and deletes nothing more.

| Status | `error` | When |
|---|---|---|
| 401 | `unauthorized` | there is no token, or the server knows no client by it |
| 410 | `revoked` | the owner has ended this client's pairing |
| 410 | `left` | the client has ended its pairing itself |
| 400 | `bad_json` | the body is not JSON, or is JSON and not an object |
| 413 | `too_large` | the body is longer than 64 KiB |
| 400 | `bad_request` | `id` is missing or has another form, or the body has a field that is none of the three |
| 400 | `bad_stretch` | `from` or `to` is missing or is no whole number from 0 on, `from` is not before `to`, or `to` is more than 300 seconds ahead of the server's clock |
| 403 | `not_allowed` | the server's owner lets no client delete anything |
| 403 | `too_old` | the stretch begins further back than the owner lets a client delete, which is 24 hours unless the owner has set another number. The server counts them by its own clock from the moment at which the request arrives, and takes a stretch that begins up to 600 seconds further back: the client reckoned it before the request was on its way, and by a clock that can be behind. |

### Asking before a deletion

With `dry`, which is `true`, in the place of `id` nothing is deleted. The body has these three
fields and no other: `{"from": 1773483300, "to": 1773484200, "dry": true}`.

The answer has the fields of the one to a deletion, with what would be deleted now. `number` is
`null` and `unfinished` is 0. `being_written`, `records_of`, `titles_left` and `read_by` are there
as in the first answer to a deletion. Seven numbers are always in this answer, also where they are
0: `windows` counts what the server would delete of [the log of the windows](#post-v1front), the windows and the
times in which nobody touched the computer, `promises` the promises that would leave the list of the
person's tasks, `tasks` the tasks that stay and lose what was said of them, without a reply that
`replies` counts, `with_words` the recordings of which words on the screen were read, `calendars`
the weeks that were read from a picture of a calendar in that time, `preparations` what the agent
had prepared for meetings and would go, and `so_far` the meetings that may still be going on and
would lose what was heard of them, which `meetings` does not count. The server of an older JobOS
leaves these out, all or some. Another field is `earlier`, where it is not 0: how many
recordings of the stretch the server has that this computer delivered under an earlier pairing. They
stay when this client deletes the stretch, and the server's owner can delete them.

The server refuses the question with the same errors as the deletion. Every JobOS that knows `POST
/v1/delete` refuses a field that it does not know, so an older one answers `bad_request` and deletes
nothing.

## `POST /v1/reader/pass`

Delivers what a program on the recorded computer has read of the person's chats. The server keeps
the messages and makes a task of each one that somebody sent the person. One request holds one
pass: the list of the chats as the application shows it, and the messages of the chats that were
opened. The body is a JSON object of at most 4 MiB:

```json
{"source": "teams", "since": 1773483000000, "self": ["User Name"], "ok": true, "seconds": 3.5,
 "list": [
  {"id": "19:meeting_example@thread.v2", "title": "Weekly sync", "index": 0, "unread": true,
   "kind": "meeting",
   "link": "https://teams.microsoft.com/l/chat/19%3Ameeting_example%40thread.v2/0"}],
 "reads": [
  {"id": "19:meeting_example@thread.v2", "ok": true, "title": "Weekly sync", "messages": [
   {"id": "1773483300000", "sent": 1773483300000, "author": "Ben Sample",
    "text": "User Name, who of you has the notes?", "mentions": ["User Name"]},
   {"id": "1773483360000", "sent": 1773483360000, "author": "", "text": "", "gone": true}]}]}
```

| Of the pass | Value |
|---|---|
| `source` | the application that was read. The server knows `teams`, which is Microsoft Teams |
| `since` | from when on a message is a task, in milliseconds since 1970: the moment at which the person switched the reading on. What was sent until then is kept and becomes none |
| `self` | the names that the chats show for the person, one at least. A message of one of these authors is the person's own |
| `ok` | whether the pass came to read the chats. Where it is false, neither `list` nor any message is taken |
| `error`, `detail` | why it did not: a word, and a sentence for a person |
| `seconds` | how long the pass took, which is below 3,600 |
| `frames` | how the page drew, for whoever looks for a fault: `asked`, `late` and `redraws` are counts, `worst` is a number of seconds and `redraw` a word |
| `list` | the chats that the application shows, 200 at most |
| `reads` | the chats that were opened, 50 at most |

| Of a chat in `list` | Value |
|---|---|
| `id` | the application's own id of the chat |
| `title`, `section` | its title, and in which section of the list it stands |
| `index` | its place in the list, from 0 on |
| `unread` | whether the list shows it as unread |
| `kind` | `two` for a chat of two people, `group` for that of a group, `meeting` for that of a meeting, and an empty text where the program cannot tell |
| `link` | the address that opens the chat, or an empty text. The server keeps one that begins with `https://` and no other |

| Of a read | Value |
|---|---|
| `id`, `title`, `kind`, `link` | those of the chat |
| `ok` | whether its messages could be read |
| `error` | a word for why they could not |
| `skipped` | true where the time of the pass was used up before the chat was opened. Nothing else of the read counts then |
| `complete` | false where messages may be missing between the ones that the server has and these |
| `mark` | what became of a mark by which the person had set the chat to unread: `restored` where the reading took it and gave it back, `lost` where it could not, and an empty text otherwise |
| `messages` | the messages, 500 at most |

| Of a message | Value |
|---|---|
| `id` | when the application received it, in milliseconds since 1970, as a text of 13 digits. An entry with an id of another form is passed over |
| `sent` | the same as a number |
| `author` | the name that the chat shows |
| `text` | its words, at most 6,000 characters |
| `quote` | the words of the message that it quotes, at most 600 characters |
| `files` | the names of its files, ten at most |
| `images` | how many pictures it has |
| `context` | true for a message that is to be kept and to become no task |
| `mentions` | the names that the chat marks as mentioned in it, as they are shown, twenty at most. The key is left out where there is none |
| `gone` | true where the author has deleted the message. `author` and `text` are empty then. The key is left out otherwise |

Of the pass, `source`, `since`, `self`, `ok` and `seconds` have to be there, of a chat its `id`, of
a read its `id` and `ok`, or `skipped` in the place of `ok`, and of a message `id`, `sent`, `author`
and `text`. The server passes over a key that it does not know, so a program can send every key
above to an older JobOS as well.

`kind`, `link`, `mentions` and `gone` help to tell which messages are meant for the person. They say
what the application shows and nothing that was guessed: an empty `kind` does less harm than a wrong
one, and a message that only might have been deleted has no `gone`.

In a chat of two people, and in one whose `kind` is empty, every message of somebody else is for the
person. In a group and in the chat of a meeting it is one that mentions or names them, or that
quotes one of their messages. The task of any other is set aside, and so is that of a message with
one or two words and no question mark, unless they are the person's name. A message that is `gone`
closes its task. Where a later read has its words again, the task is what it was.

A message that the server has already changes nothing when it comes again. Where its words, its
quote or its files are others than before, it was edited. So a program gives the newest messages of
a chat with every read of it, also those that it has delivered. A message that has no author, or
neither words nor a quote, a file or a picture, and is not said to be `gone` counts as one that the
page had not drawn yet, and the server waits for it to come whole.

| Status | Body | When |
|---|---|---|
| 200 | `{"ok": true, "filed": <count>, "closed": <count>}` | the pass is filed |

```json
{"ok": true, "filed": 1, "closed": 0}
```

`filed` counts the tasks that were made, also those that were set aside at once, and `closed` those
that the pass has closed: the person sent the reply or quoted the message, or its author changed or
deleted it. A pass is filed whole or refused whole.

| Status | `error` | When |
|---|---|---|
| 401 | `unauthorized` | there is no token, or the server knows no client by it |
| 410 | `revoked` | the owner has ended this client's pairing |
| 410 | `left` | the client has ended its pairing itself |
| 400 | `bad_json` | the body is not JSON, or is JSON and not an object |
| 413 | `too_large` | the body is longer than 4 MiB |
| 400 | `bad_request` | something that has to be there is missing, or a value that the server reads is of another kind or longer than described above |

## A delivery in two pieces

A client delivers the sound recording `a-20260314T101500.mkv`, which was last written at
10:20:00 UTC, in two pieces. So that it can be printed here, the file is the 24 characters
`0123456789abcdefghijklmn`. A real recording is a Matroska file of some megabytes, and the
server takes the one as it takes the other.

Each line of a request's head ends with a carriage return and a line feed, the head ends with
an empty line, and the body follows without a line end of its own. The answers are shown
without their `Date` header.

The first piece holds the bytes 0 to 15:

```http
PUT /v1/segments/a-20260314T101500.mkv HTTP/1.1
Host: 192.0.2.10:8760
Authorization: Bearer the-token-from-pairing
Content-Range: bytes 0-15/24
X-JobOS-SHA256: d5ea2aa9223ac1fa43ccec70b30962690fcfc6686857f99a0c4b2963cf8bee4b
X-JobOS-Ended: 1773483600
Content-Length: 16

0123456789abcdef
```

The server has added it and holds 16 bytes:

```http
HTTP/1.1 202 Accepted
Server: jobos
Content-Type: application/json
Content-Length: 35

{"complete": false, "received": 16}
```

The second piece begins where the delivery stands and brings the last byte:

```http
PUT /v1/segments/a-20260314T101500.mkv HTTP/1.1
Host: 192.0.2.10:8760
Authorization: Bearer the-token-from-pairing
Content-Range: bytes 16-23/24
X-JobOS-SHA256: d5ea2aa9223ac1fa43ccec70b30962690fcfc6686857f99a0c4b2963cf8bee4b
X-JobOS-Ended: 1773483600
Content-Length: 8

ghijklmn
```

The server has checked the digest of the 24 bytes and put the file into its archive:

```http
HTTP/1.1 201 Created
Server: jobos
Content-Type: application/json
Content-Length: 34

{"complete": true, "received": 24}
```

Had the connection broken in the middle of the second piece, the client would have asked with
`Content-Range: bytes */24` and no body, learned from `received` how many bytes had arrived,
and sent the rest from there.

## What a recording is

### Its name

A recording is named `<track>-<YYYYMMDD>T<HHMMSS>.mkv`: the track, which is one lower-case
letter, and the moment at which the recording in the file begins, in UTC.
`v-20260314T101500.mkv` holds pictures from 10:15:00 UTC on 14 March 2026 on, which is 1773483300
in seconds since 1970. A recording from before 1970 or from the year 3000 on is refused: not every
system can tell its day.

| Track | Holds |
|---|---|
| `v` | pictures: the screen |
| `a` | sound |

A file with another letter is taken and kept, and the server does nothing with it. A name of
another form, or one whose digits are not a date and a time, is refused with `bad_name`. Names
are a client's own: two clients may deliver files of the same name, and each keeps its own. A client
that delivers a name a second time, with other bytes, replaces its earlier file. When a delivery is
complete, the server drops what has arrived of the client's other deliveries of that name, which are
those with another digest. A client that goes on with one of them is told `out_of_step` with
`received` 0 and begins it again.

### Periods

Recordings are cut into periods of 300 seconds on the clock. A period begins where the
seconds since 1970 are a multiple of 300, which is at every full five minutes. One file holds
what was recorded from the moment in its name to the end of that period at most. A recorder
that starts at 10:17:42 writes a file named for 10:17:42 until 10:20:00, then one named for
10:20:00, and so on. The pictures and the sound of a period are files of their own, whose names
differ in the track and may differ by a few seconds. A period can have more than one of the sound:
JobOS's recorder closes that file early where the others in a call have fallen silent, and goes on
with another one.

The server relies on this in three places:

- The timeline joins files into stretches of unbroken recording. A file continues the stretch
  before it when it begins no more than 10 seconds after that stretch ends. A file ends where
  `X-JobOS-Ended` said, or with its period where the client said nothing.
- The picture of a moment is cut from the `v` file that was being written then, at as many
  seconds into the file as the moment lies after the start in the file's name. So the time
  stamps inside a file count from the moment in its name.
- Meetings are found from the sound of each period, against that of the others. The server awaits
  no more sound of a period once what it has, counted from the moment in the file's name, reaches
  the period's end to within 10 seconds, or once 120 seconds have passed since that end.

### What the file holds

Both tracks are Matroska files. The server reads them with `ffmpeg` and `ffprobe`.

- A `v` file holds one picture stream that `ffmpeg` can decode. The recorders of JobOS write
  H.264.
- An `a` file holds one sound stream, or two. A stream whose title is `near` is the side of
  the person at the computer: the microphone. Every other stream is the far side: what the
  computer played, which in a call is the other people. With both, a transcript says who
  spoke. The recorders of JobOS write two mono Opus streams, titled `far` and `near`.
  A side whose first packet has a later time stamp than that of the other side is silent until
  then. From there on the server counts its samples: a gap between two later time stamps is not
  filled.

Meetings are found from how many bytes the far side of a period holds, against what the same
client's silent periods hold. That presumes a codec that spends next to nothing on silence,
as Opus does with an encoder that has had nothing but silence. After speech, noise or a chime the
same encoder spends about fourteen times as much on silence, for as long as it runs. So a client
begins a new encoder in a silence that lasts, or at least with each file. JobOS's recorder does so
after 45 seconds of silence. In a day that one encoder had written, the server found neither of two
meetings.

The server does not look into a file when it takes it; it checks the size and the digest.
What a file holds shows when it is used. A file that cannot be read still stands in the
timeline, since its name says when it was recorded, and gives no picture, no meeting and no
transcript.

## What a client does

- **It keeps its token to itself.** The token is stored where only the account that records
  can read it, and is sent to the server that gave it and to no other.
- **It delivers a file when the file is finished**, and sound before pictures: sound is
  small, and the server works on it first.
- **It asks before it sends.** A delivery begins with a question. If the answer says
  `complete`, there is nothing to send. Otherwise the client sends pieces from `received` on
  until an answer says `complete`. The client that JobOS ships sends pieces of 4 MiB, so a
  connection that breaks costs it no more than that.
- **It sends again after a failure.** When the server does not answer, or answers with `server`,
  `storage`, `reserve` or `too_slow`, the file stays where it is and the client tries again later,
  beginning with a question: the server has kept every piece that arrived, and the part of a piece
  that arrived before a connection broke. The client that JobOS ships waits 15, 30, 60 and 120
  seconds after failures that follow each other, and 300 seconds from then on.
- **It follows the refusals of a delivery.** After `out_of_step` it goes on from the
  `received` of that answer. After `checksum`, to a piece or to a question, it begins again at
  the first byte; the client that JobOS ships does so once, asking first where the delivery
  stands when it was the question that was refused, and leaves a file that fails twice for a
  later try. After `incomplete` it asks. A refusal with status 400 or 413 says that the request
  itself is wrong, and the same request will be refused again.
- **It deletes its copy only after `complete`**, and only if the file is still the one whose
  digest it sent. A file that changed in the meantime is delivered again. A client sends no more of
  a file once that has changed, because the digest that it announced stands for the bytes from
  before.
- **It stops on `revoked` and `left`.** Either says that the pairing has ended, and status
  410 goes with both. The client stops recording and delivering and forgets its token; no
  later request with that token will be taken. To go on, the computer is paired anew with a
  new code. The client that JobOS ships then delivers what it still holds only if the new
  pairing is with the same server for the same job.
- **It says when it leaves.** A client that ends its pairing sends `leave` and forgets its
  token whatever becomes of the request; the client that JobOS ships waits 5 seconds for the
  answer.

## What is not promised

- **The protocol may change until JobOS has a first release.** The addresses begin with `/v1`,
  and nothing is promised about them yet.
- **The owner's addresses are no part of it.** Everything under `/v1/owner/` is for programs
  on the server's own computer, which hold the owner's token. A client's token opens none of
  it, and it changes as JobOS needs.
- **The wording of a `message` may change.** A program acts on the status and on `error`.
- **The server does not encrypt.** Between computers it is used on a network that its owner
  trusts, or behind a proxy that speaks TLS.
