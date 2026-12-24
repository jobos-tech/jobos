# JobOS

JobOS keeps an AI agent in step with a job. It records the screen and the sound of the computer
you work on, so that what happened can be looked up later, and it gives each job or client a
separate memory, separate recordings and a separate agent.

It is built as an extension of [Hermes Agent](https://github.com/NousResearch/hermes-agent): the
agent, its models and its chats are Hermes's, and JobOS adds what a job needs around them.

**Status: early development.** What exists today is the recording side: a server, clients that
record a computer and deliver the recordings to it, commands that show when a job was recorded
and cut a picture of the screen at any moment, and tools that let a Hermes agent ask the same.
A page for the timeline, meetings and transcripts are not built yet. The table under
[Status](ARCHITECTURE.md#status) keeps the list.

## How it is built

A server runs beside Hermes and keeps the recordings of each job. Any number of work computers
connect to it as clients: each records its own screen and sound and sends the recordings to the
server. Server and client can be the same computer. Linux, macOS and Windows are supported in both
roles.

[ARCHITECTURE.md](ARCHITECTURE.md) describes the parts, the reasons for the design and which parts
exist so far.

## What it needs

- Python 3.11 or newer. JobOS uses no Python package besides the standard library.
- `ffmpeg`, on the server and on every recorded computer.
- On a recorded computer, what its system needs for the screen and the sound:

| System | Besides ffmpeg | Tried on |
|---|---|---|
| Linux with X11 | `pactl`, `xdpyinfo` | Debian 13 with Xfce |
| Linux with Wayland | `pactl`, GStreamer with its PipeWire source and its x264 encoder, and the system's Python with the D-Bus and GLib bindings | Debian 13 with GNOME 48 |
| Windows | nothing | Windows 11 |
| macOS 15 or later | a helper application that is built on the Mac ([`helpers/macos`](helpers/macos/README.md)) | macOS 27.2 on Apple silicon, in a virtual machine |

`jobos client check` lists each of these as found or missing on the computer it runs on, and
names the Debian and Ubuntu package that brings a missing one.

## Installing

With [uv](https://docs.astral.sh/uv/):

```
git clone https://github.com/jobos-tech/jobos
uv tool install ./jobos
```

This puts the `jobos` command into uv's directory for tools. If the shell does not find it,
`uv tool update-shell` adds that directory to the `PATH` of shells opened afterward.

What the recorder works through comes from the system:

- **Debian and Ubuntu, X11:** `sudo apt install ffmpeg pulseaudio-utils x11-utils`
- **Debian and Ubuntu, Wayland:** `sudo apt install ffmpeg pulseaudio-utils gstreamer1.0-tools
  gstreamer1.0-pipewire gstreamer1.0-plugins-base gstreamer1.0-plugins-bad
  gstreamer1.0-plugins-ugly python3-gi python3-dbus`. A GNOME desktop has most of these already.
- **Windows:** `winget install Gyan.FFmpeg`, then open a new terminal: winget puts ffmpeg on the
  `PATH` of terminals opened afterward, not of the one it ran in.
- **macOS:** an ffmpeg with VideoToolbox and Opus, which `brew install ffmpeg` brings, and the
  helper application. Its [README](helpers/macos/README.md) says how to build it and what
  macOS asks for.

Then, on the computer that is to be recorded:

```
jobos client check
```

## Trying it on one computer

The server and the recorded computer can be the same computer, which is the quickest way to see
JobOS work.

1. Start the server and leave it running:

   ```
   jobos server run
   ```

2. In a second terminal, add a job and make a pairing code for it:

   ```
   jobos server job add acme --name "Acme"
   jobos server invite acme
   ```

   The second command prints the line that pairs a computer with this server, with a code that
   is good for fifteen minutes and for one computer:

   ```
   jobos client join http://127.0.0.1:8760 K5K7-A72W-8KGN
   ```

3. Run that line. Then start the recorder and leave it running:

   ```
   jobos client run
   ```

   On Wayland the desktop has to be asked for the screen once. While the recorder runs, in
   another terminal:

   ```
   jobos client allow
   ```

   and share the whole screen in the dialog the desktop shows. It is not asked again unless
   the share is ended.

4. `jobos client status` says what the recorder is doing, or why it is not recording:

   ```
   Paired with http://127.0.0.1:8760, recording for Acme.
   The recorder is recording the screen and the sound.
   2 recordings (141.5 KB) in the ring at /home/you/.local/share/jobos/ring.
   ```

5. A recording is closed every five minutes on the clock and delivered then. After the first
   one, the server can say when the job was recorded and show its screen at a moment:

   ```
   jobos server timeline acme
   jobos server frame acme -o screen.jpg
   jobos server frame acme --at 2026-03-14T10:17:30 -o then.jpg
   ```

6. `jobos client stop`, or Ctrl-C in the recorder's terminal, ends the recorder; it delivers
   what it recorded last before it ends. `jobos client pause` and `jobos client resume` stop and
   allow recording while it runs.

Nothing starts the recorder at login yet: it records while `jobos client run` runs.

## More computers

One server takes the recordings of any number of computers, each paired for one job. The
server listens on this computer only unless it is told otherwise. To let other computers
reach it, name an address in `server.json` in the configuration directory that `jobos paths`
prints:

```
{"listen": "0.0.0.0:8760", "url": "http://192.0.2.10:8760"}
```

`listen` is where the server listens, and `url` is the address the pairing line gives to the
other computers. Then, for every computer, make a code on the server with `jobos server invite
JOB` and run the line it prints on that computer. `jobos server clients` lists the paired
computers and when each last reported. Where several computers of a job were recorded at the
same moment, `jobos server frame JOB --client NAME` says whose screen is meant.

A computer records for one job at a time. `jobos client leave` ends its pairing, and it can
then be paired for another job or with another server. Recordings that were made for the
earlier pairing and never delivered are not sent to the new one: they are moved to `set-aside`
in the computer's data directory, and `jobos client join` says so.

The server speaks plain HTTP. Use it between computers on a network you trust, or put it
behind what you already use for Hermes: a private network between your machines, or a reverse
proxy that terminates TLS. A client accepts an `https://` address and checks the certificate,
which has not been tried against a real proxy yet. A paired computer holds a
credential that can deliver recordings and cannot read any, and `jobos server revoke` ends a
pairing from the server's side.

## Giving a Hermes agent the recordings

On the computer that runs the server, with Hermes Agent installed, and as the account that
runs both:

```
jobos hermes install acme
```

This copies the JobOS plugin into the agent's `plugins` directory, enables it and sets it to
the job. `--profile NAME` chooses another agent than the default one, as `hermes -p NAME`
does. A session started afterward has three tools:

| Tool | What the agent learns |
|---|---|
| `jobos_computers` | which computers are recorded for the job, when each last reported, and whether it records |
| `jobos_timeline` | when the job's computers were recorded on a day or over several days |
| `jobos_screen` | the screen of a computer at a moment, as a JPEG file that the agent looks at with its image tool |

An agent is set to one job, and no tool takes a job as an argument: an agent that works for one
job has no tool that reaches another job's recordings. That keeps jobs apart by arrangement,
not by a security boundary, since agents under one account can read the same files;
[ARCHITECTURE.md](ARCHITECTURE.md#hermes) says what real separation takes. To change the job,
run the command again or use `hermes plugins config jobos`.

Tried with Hermes Agent 1.1.0 on Debian 13: `hermes plugins doctor` and `hermes plugins
validate` accept the plugin, and Hermes loads it and calls the three tools. The tools have not
been used in a chat with a model yet.

## What is recorded, and where it goes

A recorded computer records its screen, the sound it plays and its microphone, while somebody
is logged in, the screen is not locked and recording is not paused. With more than one monitor,
Windows and macOS record the main one, Wayland the one that is shared in the dialog, and X11
the whole display; only computers with one monitor have been tried. The recordings go to the
server the computer is paired with and to nowhere else: JobOS has no service of its own, and
nothing in it sends data to anyone but that server.

On the server the recordings of a job are files under `jobs/<job>/recordings` in the data
directory. `jobos paths` prints where the directories are; setting `JOBOS_HOME` puts all of
them under one directory, which is also how a second, separate copy runs on one account.

## License

MIT. See [LICENSE](LICENSE).
