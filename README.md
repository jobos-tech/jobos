# JobOS

JobOS keeps an AI agent in step with a job. It records the screen and the sound of the computer
you work on, so that what happened can be looked up later, and it gives each job or client a
separate memory, separate recordings and a separate agent.

It is built as an extension of [Hermes Agent](https://github.com/NousResearch/hermes-agent): the
agent, its models and its chats are Hermes's, and JobOS adds what a job needs around them.

**Status: early development.** What exists today is the recording side and the first things made
from it: a server, clients that record a computer and deliver the recordings to it, a first run
that sets a computer up, commands that show when a job was recorded and cut a picture of the
screen at any moment, a page of the server that shows a day of a job and plays it, meetings that
the server finds in the recorded sound and writes transcripts of, and tools that let a Hermes
agent ask the same. A memory of each job and a list of tasks are not built yet. Not everything
that is built has been tried on a real computer: the table under
[Status](ARCHITECTURE.md#status) keeps the list and says of each part what was tried.

## How it is built

A server runs beside Hermes and keeps the recordings of each job. Any number of work computers
connect to it as clients: each records its own screen and sound and sends the recordings to the
server. Server and client can be the same computer. Linux, macOS and Windows are supported in both
roles.

[ARCHITECTURE.md](ARCHITECTURE.md) describes the parts, the reasons for the design and which parts
exist so far.

## What it needs

- Python 3.11 or newer. JobOS uses no Python package besides the standard library. Transcripts of
  meetings need a speech recognizer, which is installed apart from JobOS
  ([Meetings and transcripts](#meetings-and-transcripts)).
- `ffmpeg`, on the server and on every recorded computer.
- On a recorded computer, what its system needs for the screen and the sound:

| System | Besides ffmpeg | Tried on |
|---|---|---|
| Linux with X11 | `pactl`, `xdpyinfo` | Debian 13 with Xfce |
| Linux with Wayland | `pactl`, GStreamer with its PipeWire source and its x264 encoder, and the system's Python with the D-Bus and GLib bindings | Debian 13 with GNOME 48 |
| Windows | nothing | Windows 11 |
| macOS 15 or later | Xcode's command line tools, with which `jobos client helper build` builds a helper application on the Mac ([`helpers/macos`](helpers/macos/README.md)) | macOS 27.2 on Apple silicon, in a virtual machine |

`jobos client check` lists each of these as found or missing on the computer it runs on. For a
missing one it names the Debian and Ubuntu package that brings it, for ffmpeg the command that
installs it on Windows and on macOS, and on macOS the command that builds the helper
application.

## Installing

On Linux and macOS:

```
curl -LsSf https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh
```

On Windows, in PowerShell:

```
irm https://raw.githubusercontent.com/jobos-tech/jobos/main/install.ps1 | iex
```

Either script installs JobOS for the account that runs it, with [uv](https://docs.astral.sh/uv/).
If there is no `uv` command, it installs uv first, with uv's own installer. Then it has uv put
JobOS into its directory for tools, asks the installed `jobos` for its version and says what to
run next. Nothing else is changed: no package manager is run, nothing is started, and nothing
needs elevated rights. Both scripts are short and begin with a comment that says what they do, to
be read before they are piped into a shell.

Where the shell does not find `jobos` yet, the script names the command with its full path, and
`uv tool update-shell` puts uv's directory for tools on the `PATH` of terminals opened afterward.

The same by hand, from a clone:

```
git clone https://github.com/jobos-tech/jobos
uv tool install ./jobos
```

Neither way installs the programs the recorder works through. Those come from the system:

- **Debian and Ubuntu, X11:** `sudo apt install ffmpeg pulseaudio-utils x11-utils`
- **Debian and Ubuntu, Wayland:** `sudo apt install ffmpeg pulseaudio-utils gstreamer1.0-tools
  gstreamer1.0-pipewire gstreamer1.0-plugins-base gstreamer1.0-plugins-bad
  gstreamer1.0-plugins-ugly python3-gi python3-dbus`. A GNOME desktop has most of these already.
- **Windows:** `winget install Gyan.FFmpeg`, then open a new terminal: winget puts ffmpeg on the
  `PATH` of terminals opened afterward, not of the one it ran in.
- **macOS:** an ffmpeg with VideoToolbox and Opus, which `brew install ffmpeg` brings, and the
  helper application. `jobos client helper build` compiles it with Xcode's command line tools
  (`xcode-select --install`) and puts it into the Applications directory of your account;
  `jobos setup` offers the same build. Its [README](helpers/macos/README.md) says what macOS
  asks for.

## Setting a computer up

```
jobos setup
```

says what JobOS records on this computer and how to stop it, and asks where the recordings are
kept:

- **On this computer, which is then the server too.** The setup asks what the job is called, or
  which of the server's jobs is meant, starts the server and the recorder, and pairs the two
  without showing a code. Then it waits for the first recording and saves a picture of the screen
  from it:

  ```
  This is your screen as it was recorded at 10:15:02: /home/you/.local/state/jobos/acme-20260314T101502.jpg
  ```

  A recording is closed every five minutes on the clock and reaches the server shortly after.
  Ctrl-C ends the waiting and not the recorder, and after ten minutes the setup stops waiting by
  itself.
- **On a JobOS server on another computer.** The setup asks for the line that `jobos server
  invite JOB` printed there ([More computers](#more-computers)), pairs this computer with that
  server and starts the recorder.

In both cases the setup lists what the recorder needs and this computer lacks, as `jobos client
check` does, and installs none of it; on a Mac without the helper application it offers to build
that. It offers to start the server and the recorder now and at every login ([Starting at
login](#starting-at-login)). Where you decline, or the system has no way to do that, it names the
command to run in another terminal and waits five minutes for it. Where the system has to be asked
before a program may see the screen, on Wayland and on macOS, it says what will appear and has the
system asked, as `jobos client allow` does. At the end it says what the recorder is doing, as
`jobos client status` does. A computer that is paired already is told so and left as it is.

Options answer the questions beforehand:

```
jobos setup --job Acme
jobos setup --join "http://192.0.2.10:8760 K5K7-A72W-8KGN"
```

`--yes` asks nothing and takes every offer as its default, `--no-autostart` installs nothing that
starts at login, and `--no-wait` does not wait for the first recording. A job has a name and a
short name, which is made from the name and is what the other commands take: `Acme` gives `acme`,
and `Acme Ltd` gives `acme-ltd`.

## The same by hand

Each step of the setup is a command of its own. With the server and the recorder on one computer:

1. `jobos server run` starts the server; leave it running. In a second terminal, add a job and
   make a pairing code for it:

   ```
   jobos server job add acme --name "Acme"
   jobos server invite acme
   ```

   The second command prints the line that pairs a computer with this server, with a code that
   is good for fifteen minutes and for one computer:

   ```
   jobos client join http://127.0.0.1:8760 K5K7-A72W-8KGN
   ```

2. Run that line. Then `jobos client run` starts the recorder; leave it running too. On Wayland
   the desktop has to be asked for the screen once: while the recorder runs, run `jobos client
   allow` in another terminal and share the whole screen in the dialog the desktop shows. It is
   not asked again unless the share is ended.

3. `jobos client status` says what the recorder is doing, or why it is not recording:

   ```
   Paired with http://127.0.0.1:8760, recording for Acme.
   The recorder is recording the screen and the sound.
   2 recordings (141.5 KB) in the ring at /home/you/.local/share/jobos/ring.
   ```

4. A recording is closed every five minutes on the clock and delivered shortly after. After the
   first one, the server can say when the job was recorded and show its screen at a moment:

   ```
   jobos server timeline acme
   jobos server frame acme -o screen.jpg
   jobos server frame acme --at 2026-03-14T10:17:30 -o then.jpg
   ```

   The timeline lists each stretch of unbroken recording, from the second it began to the second
   its files were last written, so a recorder that was stopped and started again shows as two
   stretches. A picture is written for your account alone.

5. `jobos client stop`, or Ctrl-C in the recorder's terminal, ends the recorder; it delivers
   what it recorded last before it ends. `jobos server stop` ends the server. `jobos client
   pause` and `jobos client resume` stop and allow recording while the recorder runs. A second
   `jobos client run` beside a running recorder says that a recorder already runs, and ends.

## Starting at login

```
jobos server autostart on
jobos client autostart on
```

install an entry that starts the server or the recorder whenever you log in, and start it now.
`off` stops what the entry started and removes the entry. `status` says whether the entry is
there and whether the server or the recorder runs, and names the entry, so that the system's own
tools find it. The entry is the system's own way of starting a program for one account, and
nothing here asks for elevated rights:

| System | The entry |
|---|---|
| Linux | a systemd user unit, `jobos-server.service` or `jobos-client.service` |
| macOS | a launchd agent, `io.github.jobos-tech.jobos.server` or `io.github.jobos-tech.jobos.client` |
| Windows | a value of the `Run` key in the account's registry, `JobOS server` or `JobOS client` |

A server or a recorder that you started by hand in a terminal is left running by `on` and by
`off`. `on` installs the entry without starting a second one, and the entry takes over at the next
login; `off` removes the entry and says which command ends what you started.

On Linux and macOS the system starts the server or the recorder again when it fails, and not
after `jobos server stop` or `jobos client stop`. On Windows the entry starts it at login and
at no other time.

- **Linux:** a server that is started this way stops when you log out, unless the account
  lingers. `jobos server autostart on` says so where it does not, and `loginctl enable-linger`
  changes it.
- **macOS:** the recorder's entry starts the helper application, which runs the recorder, so that
  macOS asks its questions about recording about that application and not about a terminal.
  Without the helper application `jobos client autostart on` installs nothing and names the
  command that builds it.
- **Windows:** both are run through `pythonw.exe`, so that no window opens. Where the Python that
  runs JobOS has no `pythonw.exe` beside it, `autostart on` installs nothing and says so.

On macOS and Windows what the two would print goes to `server.log` and `client.log` in the `state`
directory that `jobos paths` prints.

## Looking at a day

```
jobos server page
```

prints an address that opens the server's page in a browser on the same computer, and `jobos
server page --open` hands it to that computer's browser. The page shows one job and one day: a
bar for each computer with the stretches that were recorded and a mark for each meeting, the
screen at any moment, the recording played from there with its sound, and the transcript of a
meeting beside the player ([Meetings and transcripts](#meetings-and-transcripts)).

The address signs one browser in, once, within two minutes. The sign-in lasts twelve hours and
ends when the server starts again; `jobos server page` then prints a new address. The page only
reads, it loads nothing from another computer, and the server shows it to a browser on its own
computer only. On a computer that other people have accounts on, paste the address and leave
`--open` out: a browser that is started with an address shows it to the other accounts until the
page has used it.

To see the page from another computer, forward the server's port to yours with the same number
on both sides, run `jobos server page` on the server's computer and open the address it prints
on yours:

```
ssh -L 8760:127.0.0.1:8760 SERVER
```

The page has run in Chrome without a window, against recordings that were made for the test. It
has not been tried in another browser, with the recordings of a real recorder or through a
forwarded port.

## Meetings and transcripts

Nothing is started for a meeting. A recorded computer delivers its sound as two streams, what it
plays and its microphone, and the running server takes a stretch in which the computer played
sound for a meeting, whatever the microphone heard. It works in the five-minute periods of the
recordings: a meeting begins and ends with a period, has one period added at each end, and is
listed some ten minutes after its sound ended.

Two limits follow from that. A call that is taken on another device plays nothing on the recorded
computer and is not found. And any sound that the computer plays for a few minutes, a video for
one, is listed as a meeting.

```
jobos server meetings acme
jobos server transcript acme 20260314T1015-4998
```

The first lists the meetings of a job, each with its identifier, when it was, on which computer,
and where its transcript stands:

```
20260314T1015-4998  2026-03-14 10:15 to 10:35    20 min  laptop                transcript ready
```

The second prints what was said, one line for each turn:

```
10:20:02  them  Good morning. Can everybody hear me?
10:25:07  me    Yes, I can hear you.
```

`them` is what the computer played and `me` is the microphone, so who spoke is not guessed. The
people on the far side are not told apart from each other. `jobos server transcribe JOB MEETING`
has a transcript made again.

A transcript needs a speech recognizer on the server's computer, and JobOS runs without one:
the meetings are then listed with the line that installs it in the place of a transcript. JobOS
uses the Python package `faster-whisper` where it is installed for the Python that runs JobOS.
Where that Python has pip, the line is `PYTHON -m pip install faster-whisper`, with the path of
that Python. For a JobOS that uv installed, it is

```
uv tool install --with faster-whisper ./jobos
```

where `./jobos` is a clone of this repository. Name what JobOS was installed from in its place:
after an install script that is `git+https://github.com/jobos-tech/jobos`. The first transcript
downloads the recognizer's model. Transcripts are made one at a time, the oldest meeting first, in
a process of their own at the lowest priority. The server also needs `ffprobe` beside `ffmpeg`,
and `jobos server meetings` says so where it is missing.

`transcribe` in `server.json`, in the configuration directory that `jobos paths` prints, holds
the settings. Every key is optional, and the server reads the file when it starts:

```
{"transcribe": {"model": "small", "language": "en", "words": ["Acme", "Globex"]}}
```

| Key | What it sets |
|---|---|
| `engine` | `faster-whisper`, `command`, the name of an engine that an installed package registers, or `off` for no transcripts. Without it `faster-whisper` is used where the package is installed |
| `model` | the model that `faster-whisper` loads; `small` where none is named |
| `language` | a language code such as `en`; without it the recognizer decides |
| `words` | names and terms that `faster-whisper` should know |
| `command` | for the engine `command`, a recognizer of your own: a list, the program and the arguments it always gets. It is run with two more, the path of a mono WAV file at 16 kHz and the language code (empty where none is set), and prints a JSON list of `{"start": seconds, "end": seconds, "text": words}`, with times from the start of the file |

Another recognizer can also come as a Python package. A package names its engine in the
entry-point group `jobos.engines`. Once it is installed into the environment that JobOS runs in,
`jobos server engines` lists it, and `"transcribe": {"engine": "NAME"}` in `server.json` has the
server make transcripts with it when it is started again. JobOS loads only the engine that the
settings name: the code of an installed package runs with the server's rights, so it is your
setting that makes it run and not its presence.
[`examples/jobos-engine-fixed`](examples/jobos-engine-fixed) is a whole package in two files to
copy from. The interface between JobOS and an engine may change until JobOS has a first release,
and no engine of a package has been installed beside a real JobOS yet.

## More computers

One server takes the recordings of any number of computers, each paired for one job. The
server listens on this computer only unless it is told otherwise. To let other computers
reach it, name an address in `server.json`:

```
{"listen": "0.0.0.0:8760", "url": "http://192.0.2.10:8760"}
```

`listen` is where the server listens, and `url` is the address the pairing line gives to the
other computers. Then, for every computer, make a code on the server with `jobos server invite
JOB` and run the line it prints on that computer, or paste it into `jobos setup` there.

`jobos server clients` lists the paired computers and when each last reported, and after them the
pairings that have ended, each with the day and with what ended it:

```
c_75d77cd5c7ad  acme             linux    tower                    reported 12 s ago
c_4998dbfd0ef1  acme             linux    laptop                   reported 40 s ago
c_2b34b9d951f5  acme             linux    laptop                   ended 2026-03-14 (left)
```

Where several computers of a job were recording at the same moment, `jobos server frame JOB
--client NAME` says whose screen is meant. A computer that had stopped before that moment is not
asked about. A name stands for the computer across its pairings: a
computer that ended its pairing and was paired again has a new identifier, and its name still
finds what it recorded before. Where the name cannot decide, because two computers share it or two
of its pairings recorded around the same moment, the command lists the identifiers, and
`--client` takes one of them.

A computer records for one job at a time. `jobos client leave` ends its pairing on both sides:
the computer tells its server, which lists the pairing as ended from then on (`left`) and takes
nothing more from that computer, and then forgets the server. It can then be paired for another
job or with another server. A computer that cannot reach its server leaves all the same and says
that the server could not be told; `jobos server revoke` then ends the pairing on the server
(`revoked`). Recordings that were made for the earlier pairing and never delivered are not sent to
the new one: they are moved to `set-aside` in the computer's data directory, and `jobos client
join` says so. A paired computer holds a credential that can deliver recordings and cannot read
any.

The server speaks plain HTTP. Use it between computers on a network you trust, or put it behind
what you already use for Hermes: a private network between your machines, or a reverse proxy that
adds TLS. A client accepts an `https://` address and checks the certificate, which has not been
tried against a real proxy yet. A proxy in front of the server has two things to do:

- Pass on the addresses that clients use, and no others: `/v1/health`, `/v1/pair`, `/v1/status`,
  `/v1/leave` and what is under `/v1/segments/`. A recording arrives there in requests of up to
  4 MiB, each with a `Content-Length`; the server refuses a body that is sent in chunks.
- Mark what it passes on with an `X-Forwarded-For` or a `Forwarded` header. What is under
  `/v1/owner/` is for the owner alone, and the server answers there only for a request that
  carries the owner token, arrives over loopback from the server's own computer, and has neither
  of the two headers. A proxy on that computer connects over loopback too, so the header is what
  tells a request it passed on from one of your own.

With a proxy on the server's computer the server goes on listening on that computer only, and
`url` is the proxy's address: `{"url": "https://jobos.example.com"}`.

Recordings can also come from a program that is not the JobOS client. Whatever pairs as a client
does and delivers as a client does is a client to the server, and
[`docs/protocol.md`](docs/protocol.md) describes every request. No such program has been
written from the document yet.

## Giving a Hermes agent the recordings

On the computer that runs the server, with Hermes Agent installed, and as the account that
runs both:

```
jobos hermes install acme
```

This copies the JobOS plugin into the agent's `plugins` directory, enables it and sets it to
the job. `--profile NAME` chooses another agent than the default one, as `hermes -p NAME`
does. A session started afterward has five tools:

| Tool | What the agent learns |
|---|---|
| `jobos_computers` | which computers are recorded for the job, when each last reported, and whether it records |
| `jobos_timeline` | when the job's computers were recorded on a day or over several days |
| `jobos_screen` | the screen of a computer at a moment, as a JPEG file that the agent looks at with its image tool |
| `jobos_meetings` | the meetings found in the job's recordings on a day or over several days, and where the transcript of each stands |
| `jobos_transcript` | what was said in one meeting, turn by turn, with `me` for the microphone and `them` for what the computer played; a long one in parts |

An agent is set to one job, and no tool takes a job as an argument: an agent that works for one
job has no tool that reaches another job's recordings. That keeps jobs apart by arrangement,
not by a security boundary, since agents under one account can read the same files;
[ARCHITECTURE.md](ARCHITECTURE.md#hermes) says what real separation takes. To change the job,
run the command again or use `hermes plugins config jobos`. Where the server's computer has
Hermes Agent, `jobos setup` offers the same for the default agent.

The tools read what the server has and change nothing there. They ask the server on this
computer and no other: the plugin sends the owner token to a loopback address only, and only
after the listener there has answered as a JobOS server does. It reads where the server listens
from the file that a running server writes about itself, so it finds the server on whatever port
that was started on, and while no server runs a tool says so and how to start one.

`jobos_screen` writes its pictures under `jobos-screens/<job>/` in the system's temporary
directory, in directories of this account alone, and a later call removes those that are older
than a day.

An agent keeps the copy of the plugin that it was given. After JobOS is updated, run `jobos
hermes install` again for each agent, and restart a Hermes gateway that is running.

Tried with Hermes Agent 1.1.0 on Debian 13, when the plugin had the first three tools: `hermes
plugins doctor` and `hermes plugins validate` accepted it, and Hermes loaded it and called the
three. The two tools for meetings and the way the plugin now finds the server have not been
tried with Hermes, and no tool has been used in a chat with a model yet.

## What is recorded, and where it goes

A recorded computer records its screen, the sound it plays and its microphone, while somebody
is logged in, the screen is not locked and recording is not paused. With more than one monitor,
Windows and macOS record the main one, Wayland the one that is shared in the dialog, and X11
the whole display; only computers with one monitor have been tried. The recordings go to the
server the computer is paired with and to nowhere else: JobOS has no service of its own, and
nothing in it sends data to anyone but that server.

The server's page is served to a browser on the server's own computer and loads nothing from
anywhere else. What an agent looks at does leave the server's computer, as everything does that an
agent reads: a picture of the screen, a transcript or a list of computers that a tool returns goes
to the AI provider that you set up in Hermes. Transcripts are made on the server's computer, by
the recognizer that is installed there. `faster-whisper` works on that computer's processor and
fetches its model once, and a recognizer of your own does what its program does.

`jobos paths` prints the three directories that JobOS keeps its files in: `config` for settings
and credentials, `data` for the recordings and the records, and `state` for logs and for what
JobOS notes about what runs. On the server, `jobs/<job>/recordings` under `data` holds the
recordings of a job, `jobs/<job>/meetings` the transcripts, and the file `server.db` the records:
the jobs, the pairings, the index of the recordings and the meetings. What to back up is `data`,
which is the archive and the records file, and `config`, which is small. Copy `server.db` while
no server runs (`jobos server stop`): a running server keeps its newest entries in two more files
beside it. A newer JobOS brings the records up to date when it first opens them, and an older
JobOS does not open them afterward: keep a copy from before if you may want to go back.

The server keeps every recording unless it is told for how many days to keep video, which is
nearly all that an archive holds. `keep_video_days` in `server.json` sets the limit:

```
{"keep_video_days": 90}
```

While the server runs, at its start and then once an hour, it deletes the picture files of the
five-minute periods that ended more than that many days ago. Sound is never deleted, so the
meetings and their transcripts stay, and the timeline goes on showing when each computer was
recorded. `jobos server frame` for a moment whose picture was deleted says that the picture is no
longer kept. `0`, or no setting, keeps video for good. A value that is not a whole number of days
keeps the server from starting, with a line that names the setting. Not every mistake is caught
that way: a `server.json` that is not valid JSON is read as no settings at all, without a word,
and the server then listens, makes transcripts and keeps video as if the file were not there.

`jobos --home DIR` before any command, like the variable `JOBOS_HOME`, puts the three directories
under `DIR`. That is how a second, separate copy of JobOS runs on one account. It has a pairing,
a ring and a recorder of its own, and entries of its own for the start at login. Its server needs
a port of its own, as `listen` in its `server.json`.

## License

MIT. See [LICENSE](LICENSE).
