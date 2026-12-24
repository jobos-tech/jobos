# Architecture

This document describes how JobOS is put together and why. It is a design that the code is being
built toward; the table under [Status](#status) says which parts exist. Where the two disagree,
the code is right and this file has a bug.

## What JobOS does

A person who works for an employer or for several clients does that work on a computer: in
meetings, chats, mail, documents and code. JobOS keeps a record of that work and makes it usable by
an AI agent:

- it records the screen and both sides of the sound of the work computer into short segments;
- it keeps the recordings of each job apart from every other job, on a machine the person owns;
- it turns the recordings into things an agent can use: a timeline that can be replayed, meeting
  transcripts, and later a memory of the job and a list of tasks;
- it gives that material to an agent that works for the person. The agent is
  [Hermes Agent](https://github.com/NousResearch/hermes-agent); JobOS is an extension of it and
  does not replace any part of it.

A **job** is the unit everything is keyed by: one employer, one client, one project that should
not mix with the others. Each job has its own recordings, transcripts and memory, and its own
agent profile in Hermes.

## The shape: one server, any number of clients

JobOS has the same shape as Hermes itself: a server that holds the state, and clients that connect
to it.

```
 work computer (client)                    server (the machine that runs Hermes)
┌──────────────────────────┐              ┌──────────────────────────────────────────┐
│ recorder                 │              │ jobos server                             │
│   screen + sound         │   HTTP       │   listener ── pairing, status, uploads   │
│   → ring of segments     │ ───────────► │   archive ─── recordings, per job        │
│ uploader                 │  (client     │   pipelines ─ index, meetings, …         │
│   store and forward      │   dials out) │   owner API ─ loopback only              │
└──────────────────────────┘              │        ▲                                 │
 work computer (client)  ───────────────► │        │                                 │
 work computer (client)  ───────────────► │ Hermes gateway + JobOS plugin            │
                                          │   tools, commands and pages per job      │
                                          └──────────────────────────────────────────┘
                                                   ▲
                                 Hermes Desktop, Webapp or mobile (the person)
```

- The **server** runs on the machine that runs Hermes. It receives recordings, stores them per job,
  runs the pipelines, and answers the Hermes plugin.
- A **client** is a computer that is recorded. It runs the recorder and an uploader. Any number of
  clients can belong to one server.
- Server and client can be the same computer. Nothing changes except that the upload goes over
  loopback.
- The person steers everything through Hermes's own clients (the Desktop app, the Webapp, the
  mobile app, a messaging channel). JobOS adds tools there and has no app of its own. What was
  recorded is also shown by a page that the server itself serves to a browser on its own computer
  ([The page](#the-page)).

Linux, macOS and Windows are supported in both roles. The server and the uploader are plain Python
with no third-party packages; only screen and sound capture differ per system
([Capture per system](#capture-per-system)).

## The client

### The ring

The recorder writes a **ring**: a directory of segments that is pruned from the old end.

| Item | Form |
|---|---|
| Segment name | `<track>-YYYYMMDDTHHMMSS.mkv`, the start time in UTC |
| Tracks | `v` video (H.264), `a` audio (two mono Opus streams: `far`, what the computer plays, and `near`, the microphone) |
| Length | 300 seconds, cut on the wall clock, so the two tracks line up |
| `status.json` | what the recorder is doing: state of each writer, the encoder in use, last growth, free disk, why it is not recording if it is not |
| `recorder.lock` | the claim of the one recorder that writes the ring |

Video and sound are separate files so that sound, which is small and needed first, never waits for
video. Keeping the two sides of a conversation as separate streams is what later lets a transcript
say who spoke without guessing.

The recorder records only while all of these hold: the client is paired with a server, the person
is logged in at the screen, the screen is not locked, and recording is not paused. `jobos client
pause` and `jobos client resume` are the person's switch; the server has no way to start a
recording that the client has paused.

One recorder writes a ring. A recorder claims its ring before it writes anything, and one that is
started for a ring that is claimed says that a recorder already runs, and ends. On Linux and macOS
the claim is a lock on `recorder.lock`, which the system gives up when the process ends, however
it ends. On Windows it is a mutex of the login session, `Local\JobOS-recorder-` and the first
eight hexadecimal digits of the SHA-256 of the ring's directory. The event through which a Windows
recorder is asked to stop, `Local\JobOS-recorder-stop-` and the same digits, is named after the
ring too, so a stop reaches the recorder of its own ring only. A second copy of JobOS, with
directories of its own, has a ring of its own and records beside the first.

### Start at login

Nothing on the client runs with elevated rights. The recorder and the uploader are one program of
the logged-in user, `jobos client run`, and `jobos client autostart on` has the system start it at
login through its own way of starting a program for one account. The server has the same entry
(`jobos server autostart on`).

| System | The entry | Where it is |
|---|---|---|
| Linux | a systemd user unit, `jobos-client.service` | `systemd/user` in the account's configuration directory |
| macOS | a launchd agent, `io.github.jobos-tech.jobos.client` | `Library/LaunchAgents` of the account |
| Windows | a value `JobOS client` | the `Run` key of the account's registry |

The entry runs the role as `PYTHON -m jobos ROLE run`, with the Python that runs this
installation, so that nothing depends on a `jobos` command being found by whatever starts the
entry. On Linux and macOS the system starts the role again after a failure and not after it ended
well, so the commands that stop a role still end it, and it gives the role a minute to end: the
recorder ends its encoders itself, which close their files, and then delivers its last
recordings. On macOS the recorder's entry starts the helper application, which runs the recorder
as its child, because macOS gives the permission to record to the program that launchd started.
Windows runs the value at each login, through `pythonw.exe` so that no window opens, and keeps no
account of what became of it.

Whether a role runs is read from what the role writes about itself, the server's state file or
the recorder's status, and not from the entry, because a person may have started it by hand in a
terminal. `on` then installs the entry without a second start, and `off` ends what the entry
started and leaves alone what a person started.

A second copy of JobOS on the account, set apart by `JOBOS_HOME` or by `jobos --home DIR`, has
entries of its own. Their names carry the first eight hexadecimal digits of the SHA-256 of that
directory, and they pass the directory on with `--home`, so neither copy's `off` touches the
other's entry.

A program that is started at login has no terminal, and under `pythonw.exe` it has no standard
output and no standard error at all. `jobos server run` and `jobos client run` then write to
`server.log` and `client.log` in the state directory. At one mebibyte the file becomes the one
older file, `NAME.1`, and a new one is begun. Beside the log the program notes the number of its
process, which is how `off` on Windows tells a role that the entry started from one that a person
started. On macOS the agent names the same two files for what its role prints; the role has a
standard error there, so the bound does not apply. The recorder keeps a log of its own on every
system, `recorder.log` in the state directory.

### Store and forward

The uploader sends each segment to the server once the recorder has closed it, verifies that the
server has the same bytes (SHA-256), and only then lets the ring prune it. A computer that cannot
reach its server keeps recording into the ring up to its size limit and catches up when the server
is reachable again. The client always dials out; the server never opens a connection to a client,
so a client needs no open port, no tunnel and no inbound firewall rule. The server says that it
has a segment only while the file lies in its archive with the size that its index holds, and an
upload whose last piece arrived in a request that did not finish is completed when the client
next asks where it stands.

A recording is delivered only under the pairing it was made under. When a computer is paired
anew, what is still in its ring goes to the new server only if the earlier pairing was with the
same server for the same job. Otherwise the recordings that no server has are moved out of the
ring, to a directory where nothing sends them.

### Capture per system

| System | Screen | Sound | What the person grants |
|---|---|---|---|
| Linux, X11 | `ffmpeg` `x11grab` | PulseAudio or PipeWire: the default output's monitor and the default input | nothing |
| Linux, Wayland | the ScreenCast portal, read through PipeWire by GStreamer | as X11 | the portal's screen-sharing dialog, once (`jobos client allow`) |
| macOS | ScreenCaptureKit, through a small helper application | ScreenCaptureKit (system sound and microphone) | Screen & System Audio Recording, and Microphone: for the helper application, or for the terminal while the recorder is started by hand in one |
| Windows | Desktop Duplication through `ffmpeg` `ddagrab`, GDI as a fallback | WASAPI: loopback of the default output, and the default microphone | nothing |

On X11 and on Windows a hardware H.264 encoder is used where it passes a test encode (VA-API;
Quick Sync, NVENC or AMF), and x264 otherwise. On Wayland the encoder is GStreamer's x264. On
macOS it is VideoToolbox, which encodes in software on a Mac without a hardware encoder.

What each of these needs to be installed is listed, found or missing, by `jobos client check`. A
program is started by the path at which it was found. On Windows a name that is not on the `PATH`
is also looked for where winget links what it installs, because the terminal that winget ran in
does not have that directory yet. The helper application for macOS is compiled on the Mac it runs
on: its sources are part of the package, and `jobos client helper build` builds them into the
Applications directory of the account.

## The server

### Listener and tokens

The server listens on `127.0.0.1:8760` unless told otherwise. Three kinds of caller exist:

| Caller | Credential | May do |
|---|---|---|
| A client | its own token, issued when it is paired | report its status, upload segments, ask what the server already holds of its own uploads, end its own pairing |
| The owner | the owner token, a file in the server's configuration directory that only the owner's account can read | everything; accepted only on the server's own computer |
| A browser on the server's computer | a page key: 32 random bytes that the page's script gets for a ticket from `jobos server page`, held by the server in memory for twelve hours | read the jobs, the paired computers, and a job's timeline, pictures, recordings and meetings; nothing else, and nothing that changes anything |

```
GET  /v1/health                           whether a JobOS server answers here (no token)
POST /v1/pair                             use a pairing code (no token yet)
POST /v1/status                           report what the recorder is doing
PUT  /v1/segments/<name>                  deliver a segment, whole or in pieces
POST /v1/leave                            end the pairing

GET  /v1/owner/jobs                       POST /v1/owner/jobs
POST /v1/owner/invites
GET  /v1/owner/clients                    POST /v1/owner/clients/<id>/revoke
GET  /v1/owner/jobs/<job>/segments
GET  /v1/owner/jobs/<job>/timeline        stretches of recording
GET  /v1/owner/jobs/<job>/frame?at=...    the screen at a moment, as a JPEG
GET  /v1/owner/jobs/<job>/meetings        the meetings found in the recordings
GET  /v1/owner/jobs/<job>/meetings/<id>   one meeting with the turns of its transcript
GET  /v1/owner/jobs/<job>/play?at=...     the recording that holds a moment, with its sound
POST /v1/owner/page-ticket                a ticket that signs a browser in to the page
POST /v1/owner/stop                       end the server

GET  /                                    the page, and under /page/ its style sheet and script
POST /v1/page/session                     exchange a ticket for a page key
```

Every answer but a picture, a recording and the page's files is a JSON object. An error has
`error`, a stable word, and `message`, a sentence. [`docs/protocol.md`](docs/protocol.md)
describes the five requests of a client one by one, for whoever writes a client of their own.

A client token cannot read a recording, a transcript or anything about another client. It is a
credential for delivering, not for reading. What is under `/v1/owner/` is answered only for a
request that carries the owner token, whose connection comes from a loopback address, and that
has neither a `Forwarded` nor an `X-Forwarded-For` header. So the owner API is for programs on
the server's own computer: a person on another computer reaches JobOS through Hermes, whose own
sign-in protects it.

Pairing: the owner asks the server for a one-time code for a job and types the resulting line on
the work computer (`jobos client join <server URL> <code>`). The server answers with the client's
token and the job it records for.

A pairing ends from either side. The owner revokes it (`jobos server revoke`), or the computer
leaves (`jobos client leave`): it sends `POST /v1/leave` under its own token before it forgets the
server. From then on the server refuses that token with HTTP 410, with the error `left` where the
computer left and `revoked` where the owner ended the pairing. A recorder that still runs under
the token takes either refusal as the end of that pairing and forgets it, which stops the
recording; a pairing that was made anew in the meantime is left alone. A computer that cannot
reach its server leaves all the same, and the owner ends the pairing on the server.

The client's row stays in the records with the time its pairing ended, because what the computer
recorded stays in the job's archive and its timeline. A computer that is paired again is a new
client with a new identifier. Its name connects the two: wherever a computer is chosen by name,
the name stands for all pairings of that name for the job, and where the name cannot decide,
because two pairings in force share it or two of them recorded around the same moment, the answer
lists the identifiers.

While it runs, the server says so in a state file, with its process and the address it listens
on, and removes the file when it ends. The Hermes plugin finds the server there, and so does
`jobos server stop`, which asks it to end with `POST /v1/owner/stop`. It
is a request and not a signal because Windows has no signal that one program can send another,
and it carries the owner token of this installation, so that the server of a second copy of
JobOS is not ended by it.

The listener speaks plain HTTP, as Hermes's does. On one computer that is loopback. Between
computers, use it on a network you trust or put it behind what you already use for Hermes: a
private network such as Tailscale or WireGuard, or a reverse proxy that terminates TLS; a client
accepts an `https://` server address and verifies its certificate in the usual way. A proxy on
the server's own computer reaches the server over loopback, as the owner's programs do. The two
headers are what tells its requests from theirs, so a proxy has to set one of them on what it
passes on, and it passes on the five addresses of a client and nothing under `/v1/owner/`.

### Delivery

A segment is delivered whole or in pieces. Every request carries the SHA-256 of the whole file
and a `Content-Range`: one without a body asks where the upload stands, and a piece has to begin
there. The pieces are collected outside the archive, and the file is moved into it only when it
is complete and its SHA-256 is the one that was announced, so the archive never holds a file that
is half there or was damaged on the way.

A request may also carry `X-JobOS-Ended`: when the file was last written, in whole seconds since
1970. A writer closes a file when it ends or when the next one begins, so the last write is where
the recording in the file ends. The server keeps the value as the end of the recording only if it
can be true of a segment of that name: a whole number, not before the segment's start, and not
more than ten seconds past the end of its five-minute period, since the file of one period goes on
for a few seconds until the next is opened. A segment without such an end reads as one of a client
that sends no such header.

### Archive

Uploaded segments go to `jobs/<job>/recordings/<client>/<day>/` in the server's data directory, and
a row per segment goes into a SQLite index. Raw recordings are the source of truth for what was
recorded: every transcript and derived view can be rebuilt from them. The index also holds what
no recording says: the jobs, the pairings, and which pictures were deleted. It does not stand in
for a file: a segment whose file is gone from the archive is taken again when its client offers
it.

How long video is kept is a setting of the server, `keep_video_days` (video is large; sound and
text are not). Where it is set, a pass in the running server, at its start and then once an hour,
deletes the picture segments whose period ended more than that many days ago. Sound is never
deleted. Only files that the index names are deleted, each at the path worked out from its row: no
directory is listed to find files, and a day's directory goes once it is empty. The row of a
deleted segment stays, with the time of the deletion, so the timeline still shows the stretch,
and a question for the screen of such a moment is answered with the error `not_kept`. A segment
that a client delivers again after its file was deleted is taken, and the next pass deletes it
again if it is still too old. Without the setting, or with `0`, everything is kept. A value that
is not a whole number of days keeps the server from starting: a setting that deletes recordings
is neither passed over nor rounded. That holds for a value that can be read. A settings file that
is not JSON is taken for no settings, and the server then keeps everything.

The index has a schema number. Opening the file is one transaction, which begins by reading that
number. A file of an older schema is brought up to date there, by the statements that lead from
each schema to the next, kept in order; a new table needs none, because opening a file creates the
tables it lacks. A file of a newer schema is refused before anything in it is created or altered,
with a sentence that says that a newer JobOS wrote it and that that is the one to run. So the
step is one way: once a file is at a newer schema, an older JobOS does not open it.

### Pipelines

A pipeline is a function of the archive that writes derived data for a job. The planned ones, in
the order they are being built:

1. **Timeline**: what happened when, from the segment index; a picture of the screen at any moment;
   a clip of any stretch.
2. **Meetings**: stretches in which a computer played sound are meetings, whatever its microphone
   heard; each gets a transcript with the two sides kept apart.
3. **Memory**: what the job is about, drawn from meetings and from documents the person adds.
4. **Tasks**: what the person owes whom, from messages and meetings, as a queue an agent can work
   on.

Speech recognition runs on the server's computer, with the engine that the person installed or
named there. Model calls, of which there are none yet, are to use the model account already
configured in Hermes. JobOS has no account system and no service of its own that recordings are
sent to.

Where the ends of its segments are known, a stretch of the timeline ends where its files were
last written, the later of the picture's and the sound's, and a segment continues the stretch
before it only if it begins within ten seconds of that end. So a recorder that was stopped and
started again shows as two stretches, also within one period. Where no end is known, the stretch
reaches the end of the period.

### Meetings and transcripts

Meetings are the first pipeline that writes data of its own; the timeline is read from the index
as it is. Nothing is started for a meeting: a computer is recorded all day, and a pass in the
running server, about once a minute, finds the conversations afterward in the sound that was
delivered. It takes three steps:

1. **Measure.** A sound segment holds two mono streams, `far` and `near`. Opus spends next to
   nothing on silence, so the bytes of a stream say whether there was sound in it, and nothing is
   decoded to find out. Each archived segment is measured once with `ffprobe`: the bytes of each
   side, and the length that its packets cover. The measurement belongs to the segment's name and
   SHA-256, so a segment that is delivered again with other bytes is measured again.
2. **Judge.** A five-minute period has sound when its far side holds more than a factor times
   what a silent stream of its length holds. Only the far side is judged: a person who talks in
   the room with nothing playing fills the microphone's side, and is not in a meeting.
3. **Join.** Periods with sound that follow each other are a run, and a run that has ended
   becomes a meeting, widened at each end.

| What | Value | Why |
|---|---|---|
| The factor | 6 times the floor | periods that held a conversation lay at 8.8 times the floor and above, periods without one at 4.6 times and below |
| The floor: what the far side of a silent period holds | the commonest size among the segments of the last days, sorted into buckets of 5000 bytes | it depends on the encoder, and silence is what a working day holds most of |
| A segment counts toward the floor | if it is at least nine tenths of a period long | a writer that is restarted leaves short files, whose sizes say nothing about silence |
| A pause inside a run | one period without sound | a conversation has pauses; two such periods end the run |
| Widening | one period before the run and one after | people greet each other before a period reaches the factor |
| A run has ended | once its last period with sound ended more than ten minutes ago | a run that may still be going is left, with all that follows it, so that half a meeting is never taken for a whole one |
| A long meeting | more than 90 minutes; kept whole and marked | it may be two that followed each other, and sizes cannot tell where the first ended |
| What a pass judges again | the last seven days | what is older is judged again only when a segment for that time arrives |

The numbers were measured on real working days, against sound that was decoded and listened to.
Two limits follow from reading sizes. A call that is taken somewhere else than on the recorded
computer plays nothing there and is not found. And any sound that the computer plays counts: a
video that is watched for a few minutes looks like a conversation.

A meeting is known by its start. Its identifier is the minute it begins, in UTC, and the first
digits of its client's identifier, as in `20260314T1015-4998`. The pass brings the meetings in the
index in line with what it finds, and what it finds can change: a segment that arrives late, from
a computer that was offline, extends a meeting or joins it with the next.

Each meeting gets a transcript. Its sound segments are decoded one by one and laid on one clock,
each side into a mono file at 16 kHz; a segment follows the one before without a seam unless it
is due more than three seconds later, and one that cannot be read leaves silence. An engine says
what it hears in each of the two files. What it heard where there is no sound is dropped, because
a recognizer writes words over silence, and what is left of both sides is put in order as turns:
`them` for the far side, `me` for the near one. So who spoke is not guessed, and the voices of
the far side are not told apart. The transcript is kept under the job, as
`jobs/<job>/meetings/<meeting>.json` and as a text file of the same name for a person to read.

A transcript belongs to the sound it was made from. A meeting carries one SHA-256 over the names
and hashes of its sound segments. A transcript records it as its `input`, is kept only if the
meeting still has that input when the transcript is done, and is given out only for a meeting
that has it. So a segment that arrives late or is delivered again never leaves the transcript of
other sound under a meeting: the meeting waits again and is made from the sound it has now.

Speech recognition is an interface. An engine has a name, says what it lacks on this computer,
and turns one sound file into pieces with a start, an end and a text. Two engines are built in.
`faster-whisper` uses the Python package of that name, on the processor. The package is imported
only inside its engine and only when a transcript is made, so JobOS runs without it, lists the
meetings and says how to install it. `command` runs a program that the settings name, which gets
a sound file and a language code and prints the pieces as JSON, so any recognizer can be plugged
in. An installed package can register a further engine ([Extension points](#extension-points)).
What an engine returns is checked before anything of it is kept.

Recognition is heavy, so it does not run in the server itself. The server starts a child process
for one meeting at a time, the oldest first, at the lowest priority. The child leads a process
group of its own, and the server ends it with everything it started when it runs longer than half
an hour plus six times the meeting's length, when its meeting changes, and when the server ends. A
child whose server is gone without a word ends itself: the server holds the other end of the
child's standard input, and the child ends when reading there ends. A meeting whose child fails
is marked as failed, with one sentence, and is tried again only when the owner asks for it
(`jobos server transcribe`).

A paired computer decides what bytes an archived file holds. `ffprobe` and `ffmpeg` are therefore
told that a sound segment is Matroska and that they may read files only, each segment is the one
input of a run of its own, and no list of files is written for ffmpeg to follow.

### The page

The server shows what it recorded on a page of its own, at `/`: one job and one day, with the
stretches of recording and the meetings of each computer, the screen at a chosen moment, the
recording played from there, and a meeting's transcript. The page is three files that are shipped
with the package, an HTML file, a style sheet and a script. It loads nothing else, and what it
shows it asks the server for.

The owner token never reaches a browser. `jobos server page` asks the running server for a
ticket, 32 random bytes that are good once and for two minutes, and prints the page's address
with the ticket after the `#`, a part of an address that is not sent to a server. The page's
script exchanges the ticket for a page key, keeps the key in the tab and sends it with every
request. A key is good for twelve hours and reads the seven kinds of address that the page
shows, with `GET`, and nothing else. It is kept in the tab and not in a cookie, because a cookie
belongs to a host and not to a port: every other program that serves a page on the same computer
would be sent it. The server holds tickets and keys in memory alone, as their SHA-256, so none
outlives the server's process.

The page is served, a ticket is exchanged and a key is honored only for a browser on the server's
own computer: the connection comes from a loopback address, no proxy says that it passed the
request on, and the request names the server by a loopback name with the server's own port. The
last keeps out a page of another site whose name was made to resolve to this computer. Every
answer to the page forbids keeping a copy, and its content security policy lets the page load its
own files alone and forbids showing it inside another page.

Browsers play neither of the two files that the archive keeps of a recording. For a moment, the
server makes one MP4 file of the picture segment that holds it: the picture is copied as it was
recorded, and every sound segment of the same computer that overlaps it is laid under it, with
both of its sides mixed into one stream. The file is made when it is asked for, two at a time at
most, in the system's temporary directory, and is removed once it is sent; the making is ended
when the browser that asked has gone. Which file holds a moment is decided in one place, for the
picture of the moment and for the recording that is played from it.

## Hermes

JobOS reaches the agent through a Hermes plugin (`jobos/hermes_plugin`, which `jobos hermes
install` copies into an agent's `plugins` directory). It uses only what Hermes documents for
plugins:

| JobOS needs | Hermes provides |
|---|---|
| The agent can look things up in a job | plugin tools (`register_tool`) |
| The person can ask for something by name | plugin slash commands, usable from every Hermes client and messaging channel |
| Pages for the timeline, meetings and tasks | plugin routes and panes in the Desktop app and the Webapp |
| Model calls outside a chat (for example to summarize a meeting) | the plugin model interface, which uses the provider and sign-in of the profile |
| A queue of tasks with priority that agents work through | the kanban board |
| Recurring work | cron jobs |
| A message to the person's phone | Hermes's own messaging gateway |

One Hermes profile serves one job. The plugin in that profile is configured with the job's name and
answers for that job only, so an agent that works for one job has no tool that reaches another.
Profiles of one operating-system account are separate by arrangement, not by a security boundary:
anyone who needs jobs to be unable to reach each other's data runs them under separate accounts or
machines, which is also what Hermes advises for its profiles.

The plugin talks to the server's owner API on loopback and refuses any other address. It reads
where the server listens from the state file of the running server, asks the listener there what
it is before it sends the owner token, and says that no server runs where the file is missing or
names a process that has ended. The server does not import Hermes and can run without it; what is
left then is recording, the archive, the command line and the server's own page.

Of the table's rows, the tools are what exists: `jobos_computers`, `jobos_timeline`,
`jobos_screen`, `jobos_meetings` and `jobos_transcript`. They read what the server has and change
nothing there. What a tool returns becomes part of the agent's conversation, and so it goes to the
model provider that the profile uses, as everything does that an agent reads. The page that
exists is the server's own ([The page](#the-page)), which needs no Hermes. A pane in Hermes's
clients, which would reach a person at another computer without a forwarded port, is not built.

## Extension points

Two things are added without changing JobOS:

- **Sources.** A source is anything that delivers segments in the ring format for a job. The
  built-in source is the desktop recorder. Another capture path pairs as a client does and speaks
  the same upload protocol, which [`docs/protocol.md`](docs/protocol.md) describes request by
  request. The server has no other interface for sources.
- **Engines.** Speech recognition is an interface with more than one implementation. A Python
  package names an engine in the entry-point group `jobos.engines`, and the setting
  `transcribe.engine` chooses one by the entry's name. The two built-in engines stand in the same
  registry. The group is read once when the server starts, only the engine that the settings name
  is loaded, and `jobos server engines` lists what is registered.

There is no interface for pipelines yet: one is cut when a second pipeline is built, from the
two. The engine interface and the client's protocol may change until a first release.

## Decisions

**The client pushes; the server does not pull.** The alternative is a server that logs in to each
client and fetches what it needs. That needs a reachable address and a remote login on every
recorded computer, which means a tunnel and a privileged service there. Pushing needs neither, works
from behind any router, and reduces what a stolen client credential can do to delivering
recordings. Its cost is that everything is transferred: roughly a gigabyte of video per client for
a working day at a mostly still screen, more when the screen moves a lot. The protocol leaves room
for a server that asks for video only when it wants it.

**A server of its own beside the Hermes gateway, not routes inside it.** Capture, storage and
transcription are long-running and heavy, and Hermes does not supervise a plugin's processes. A
separate process also keeps the recorder's credential away from the gateway, whose sign-in gives a
terminal on the server.

**No third-party Python packages in the server and the uploader.** A recorder is installed on
computers that have nothing else of ours; the fewer parts, the fewer ways for an install to fail.
`ffmpeg` is the one program JobOS expects to find everywhere. Capture adds what the system
makes necessary: GStreamer and the desktop's bindings on Wayland, a helper application on macOS.
Speech recognition is the one thing that takes a package, and it stays outside this rule: the
package is optional, it is imported only when a transcript is made, and a program can take its
place.

**Sound is kept, video for as long as the server is set to, and everything else is derived.**
Recognition and models improve; a transcript made today can be made again better next year only
if the sound is still there. Video is nearly all that an archive holds, so the limit that keeps a
disk from filling is on video alone.

**Meetings are found from the size of the sound, not from what is in it.** Finding them has to
look at every recorded minute, and reading sizes decodes nothing. The price is the two limits
named above: any sound that the computer plays counts, and a call on another device is not seen.
Recognition, which is heavy, then runs only on the stretches that were found.

## Status

| Part | State |
|---|---|
| This design | written |
| Package, command line, paths per system | built; its tests run on Linux, macOS and Windows |
| Ring format library | built |
| Server: store, pairing, uploads | built; a computer that ends its own pairing was tried on Debian 13, and the end that a client reports for a segment showed in the timelines of real recordings on Debian 13 and on Windows 11; that the records of an older JobOS are upgraded when they are opened, that a question finishes an upload whose last piece had arrived, and that a segment whose file is gone is taken again are built and not yet tried on a real system |
| Server: how long video is kept | built: `keep_video_days` deletes old picture segments while the server runs; not yet tried on a real system |
| Client: uploader | built |
| Client: recorder on Linux | records on X11 (tried with Xfce, most recently as the unit that starts at login) and on Wayland (tried with GNOME, before a recorder claimed its ring); that a second recorder for the same ring is turned away has not been tried on a real desktop |
| Client: recorder on Windows | records through GDI (tried on Windows 11 in a virtual machine, where the picture begins about a minute after the recorder starts, because Desktop Duplication is tried first and fails there); Desktop Duplication has not run on a real graphics chip yet; that a second recorder for the same ring is turned away and that ffmpeg is found among winget's links are built and not yet tried on Windows |
| Client: recorder on macOS | records, started from a terminal (tried on macOS 27.2 in a virtual machine); one recorder per ring, the start through launchd, and `jobos client helper build`, which builds the helper application, are built and not yet tried on a Mac |
| Start at login on the three systems | built: `jobos server autostart` and `jobos client autostart` install a systemd user unit, a launchd agent or a value of the `Run` key, and `jobos server stop` ends a server; tried on Debian 13 with Xfce and on Windows 11, where the server and the recorder came back recording after the machine was started again, and where `on` and `off` left alone what was started by hand; not yet tried on macOS, and on Linux not with a logout and a login |
| First run and install scripts | built: `jobos setup`, `install.sh` and `install.ps1`; tried on Debian 13 with Xfce and on Windows 11, each script installing from a directory on the computer and the setup run to its first picture, on Debian also at a terminal with its questions answered, declined and interrupted; neither script has installed from its network address yet, and the setup has not been tried on macOS, on Wayland or for a server on another computer |
| Timeline | stretches of recording to the second they ended and a picture at any moment, from the command line and the owner API, the ends tried with the files of real recorders on Debian 13 and on Windows 11; a page of the server that shows one job and one day and plays a recording with its sound (`jobos server page`), which has run in Chrome without a window against recordings made for the test and not yet in another browser, with real recordings or through a forwarded port; no clips, no search |
| Meetings and transcripts | built: the server finds meetings from the sound a computer played and makes a transcript of each, with the two sides kept apart; from the command line, the owner API, the plugin and the page; tested on made-up sound and with stand-ins for the recognizer, not yet tried on real recordings or with a real recognizer |
| Extension points | a speech-recognition engine as a Python package (entry-point group `jobos.engines`, listed by `jobos server engines`), with an example package that has not been installed beside a real JobOS yet; the client's protocol is written down in `docs/protocol.md`; no interface for pipelines |
| Hermes plugin | tools for a job's computers, its timeline, the screen at a moment, its meetings and their transcripts; Hermes 1.1.0 accepted the plugin and called the first three when it had no others; the two for meetings, and that the plugin finds the server through the server's state file, have not been tried with Hermes; none used in a chat with a model yet; no commands, pages or model calls |
| Landing page | built: a static page under `site/` that loads nothing from another host; nothing publishes it yet |
| Tasks | first parts are built and tested, and joined to nothing yet: nothing of it runs in a server or a client |
| Memory | not started |
