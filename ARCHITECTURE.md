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
- The person reads and steers everything through Hermes's own clients (the Desktop app, the Webapp,
  the mobile app, a messaging channel). JobOS adds pages and tools there and has no app of its own.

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

Video and sound are separate files so that sound, which is small and needed first, never waits for
video. Keeping the two sides of a conversation as separate streams is what later lets a transcript
say who spoke without guessing.

The recorder records only while all of these hold: the client is paired with a server, the person
is logged in at the screen, the screen is not locked, and recording is not paused. `jobos client
pause` and `jobos client resume` are the person's switch; the server has no way to start a
recording that the client has paused.

Nothing on the client runs with elevated rights. The recorder and the uploader are processes of the
logged-in user and start at login through the system's own per-user mechanism: a systemd user unit
on Linux, a launchd agent on macOS, a `Run` entry of the user's registry on Windows.

### Store and forward

The uploader sends each segment to the server once the recorder has closed it, verifies that the
server has the same bytes (SHA-256), and only then lets the ring prune it. A computer that cannot
reach its server keeps recording into the ring up to its size limit and catches up when the server
is reachable again. The client always dials out; the server never opens a connection to a client,
so a client needs no open port, no tunnel and no inbound firewall rule.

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

What each of these needs to be installed is listed, found or missing, by `jobos client check`.

## The server

### Listener and tokens

The server listens on `127.0.0.1:8760` unless told otherwise. Two kinds of caller exist:

| Caller | Credential | May do |
|---|---|---|
| A client | its own token, issued when it is paired | report its status, upload segments, ask what the server already holds of its own uploads |
| The owner | the owner token, a file in the server's configuration directory that only the owner's account can read | everything; accepted from loopback only |

A client token cannot read a recording, a transcript or anything about another client. It is a
credential for delivering, not for reading. The owner API is not reachable from another machine at
all: a person on another computer reaches JobOS through Hermes, whose own sign-in protects it.

Pairing: the owner asks the server for a one-time code for a job and types the resulting line on
the work computer (`jobos client join <server URL> <code>`). The server answers with the client's
token and the job it records for.

The listener speaks plain HTTP, as Hermes's does. On one computer that is loopback. Between
computers, use it on a network you trust or put it behind what you already use for Hermes: a
private network such as Tailscale or WireGuard, or a reverse proxy that terminates TLS; a client
accepts an `https://` server address and verifies its certificate in the usual way.

### Archive

Uploaded segments go to `jobs/<job>/recordings/<client>/<day>/` in the server's data directory, and
a row per segment goes into a SQLite index. Raw recordings are the source of truth: every index,
transcript and derived view can be rebuilt from them. How long video is kept is a setting of the
server (video is large; sound and text are not).

### Pipelines

A pipeline is a function of the archive that writes derived data for a job. The planned ones, in
the order they are being built:

1. **Timeline**: what happened when, from the segment index; a picture of the screen at any moment;
   a clip of any stretch.
2. **Meetings**: stretches in which both sides of the sound are active are meetings; each gets a
   transcript with the two sides kept apart.
3. **Memory**: what the job is about, drawn from meetings and from documents the person adds.
4. **Tasks**: what the person owes whom, from messages and meetings, as a queue an agent can work
   on.

Speech recognition and every model call run where the person chooses: a local engine, or the model
account already configured in Hermes. JobOS has no account system and no service of its own that
recordings are sent to.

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

The plugin talks to the server's owner API on loopback. The server does not import Hermes and can
run without it; what is left then is recording, the archive and the command line.

## Extension points

Three things are meant to be added without changing JobOS:

- **Sources.** A source is anything that delivers segments in the ring format for a job. The
  built-in source is the desktop recorder; another capture path plugs in by speaking the same
  upload protocol or by registering a source on the server.
- **Pipelines.** A package can register a pipeline that reads the archive and writes derived data
  of its own.
- **Engines.** Speech recognition is an interface with more than one implementation.

Extensions are Python packages found through entry points. The built-in parts register through the
same interfaces, so the interfaces are exercised by JobOS itself.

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

**Raw recordings are kept and everything else is derived.** Recognition and models improve; a
transcript made today can be made again better next year only if the sound is still there.

## Status

| Part | State |
|---|---|
| This design | written |
| Package, command line, paths per system | built; its tests run on Linux, macOS and Windows |
| Ring format library | built |
| Server: store, pairing, uploads | built |
| Client: uploader | built |
| Client: recorder on Linux | records on X11 (tried with Xfce) and on Wayland (tried with GNOME) |
| Client: recorder on Windows | records through GDI; Desktop Duplication has not run on a real graphics chip yet |
| Client: recorder on macOS | records, started from a terminal (tried on macOS 27.2 in a virtual machine); a start through launchd has not been tried |
| Start at login on the three systems | not started |
| Timeline | stretches of recording and a picture at any moment, from the command line and the owner API; no clips, no page |
| Extension points | not started |
| Hermes plugin | tools for a job's computers, its timeline and the screen at a moment; Hermes 1.1.0 accepts and calls them; not used in a chat with a model yet; no commands, pages or model calls |
| Meetings and transcripts | not started |
| Memory, tasks | not started |
