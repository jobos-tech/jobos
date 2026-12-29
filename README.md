# JobOS

JobOS keeps an AI agent in step with a job. It records the screen and the sound of the computer
you work on, so that what happened can be looked up later, and it gives each job or customer a
separate memory, separate recordings and a separate agent.

It is built as an extension of [Hermes Agent](https://github.com/NousResearch/hermes-agent): the
agent, its models and its chats are Hermes's, and JobOS adds what a job needs around them.

**Status: early development.** What exists today is the recording side and the first things made
from it: a server, clients that record a computer and deliver the recordings to it, a first run
that sets a computer up, commands that show when a job was recorded and cut a picture of the screen
at any moment, a page of the server that shows a day of a job and plays it, meetings that the
server finds in the recorded sound and writes transcripts of, the words that stood on the recorded
screens, which the server reads where a recognizer for them is installed and finds again ([The
words on the screens](#the-words-on-the-screens)), notes that the server keeps about each job, a
plugin through which a Hermes agent asks for all of this and writes the records of meetings and
days, a program that gives the same tools to an agent of another kind, and a command that signs a
Hermes agent in to the ChatGPT, Claude or Grok plan that you pay for ([Signing the agent in to your
plan](#signing-the-agent-in-to-your-plan)). Of a list of tasks the server's side, its place on the
server's page and the reader of your chats that delivers to it are built, and nothing drafts a reply
yet. Not everything that is built has been tried on a real computer: the table under
[Status](ARCHITECTURE.md#status) keeps the list and says of each part what was tried.

## How it is built

A server runs beside Hermes and keeps the recordings of each job. Any number of work computers
connect to it as clients: each records its own screen and sound and sends the recordings to the
server. Server and client can be the same computer. Linux, macOS and Windows are supported in both
roles.

[ARCHITECTURE.md](ARCHITECTURE.md) describes the parts, the reasons for the design and which parts
exist so far.

## What it needs

- Python 3.11 or newer. JobOS brings one Python package besides the standard library: `tzdata`, the
  rules of the time zones, which is data and is installed with JobOS. Transcripts of meetings need a
  speech recognizer, and the words on the screens one for text. Both are installed apart from JobOS
  ([Meetings and transcripts](#meetings-and-transcripts), [The words on the
  screens](#the-words-on-the-screens)).
- `ffmpeg`, on the server and on every recorded computer.
- On a recorded computer, what its system needs for the screen and the sound:

| System | Besides ffmpeg | Tried on |
|---|---|---|
| Linux with X11 | `pactl`, `xdpyinfo` | Debian 13 with Xfce |
| Linux with Wayland | `pactl`, GStreamer with its PipeWire source and its x264 encoder, and the system's Python with the D-Bus and GLib bindings | Debian 13 with GNOME 48, and no other Wayland desktop |
| Windows | nothing | Windows 11, without a graphics chip |
| macOS 15 or later | Xcode's command line tools, with which `jobos client helper build` builds a helper application on the Mac ([`helpers/macos`](helpers/macos/README.md)) | macOS 27.2 on Apple silicon |

Each was tried in a virtual machine with one screen and without a real microphone. On Windows that
was before the recorder itself held every capture module to the pairing and the pause. On macOS the
pause has been tried since, and the end of a pairing has not.

`jobos client check` lists each of these as found or missing on the computer it runs on. For a
missing one it names the Debian and Ubuntu package that brings it, for ffmpeg the command that
installs it on Windows and on macOS, and on macOS the command that builds the helper application.
The last line says whether the recorder starts without what is missing. Without ffmpeg it does not.
On Wayland the check looks for the parts of GStreamer with the program `gst-inspect-1.0`. Where
that is missing, one line that is marked `unknown` says that they could not be checked, and counts
as nothing missing, because the recorder itself does not use the program: install it to have them
checked. The Python that the check names there is the one with which the recorder asks the desktop
for the screen.

## Installing

On Linux and macOS:

```
curl -LsSf https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh
```

On Windows, in PowerShell:

```
irm https://raw.githubusercontent.com/jobos-tech/jobos/main/install.ps1 | iex
```

On a Linux desktop that has `wget` and no `curl`, the line is:

```
wget -qO- https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh
```

Or say this to a coding agent that runs commands on that computer:

```
Install JobOS on this computer. Read https://raw.githubusercontent.com/jobos-tech/jobos/main/docs/agent-install.md and follow it.
```

[The file](docs/agent-install.md) is short and written for the agent. It has the agent tell you what
is recorded and where that stays, and wait for your yes before anything records. It leaves passwords
and the system's questions to you, and has the agent open no recording: the first picture of your
screen is for you to look at. No agent has followed it on a real computer yet.

Either script installs JobOS for the account that runs it, with [uv](https://docs.astral.sh/uv/).
If there is no `uv` command, and no uv in the directory that uv's own installer puts it into, it
installs uv first, with that installer. Then it has uv put JobOS into its directory for tools,
asks the installed `jobos` for its version and says what to run next. uv installs JobOS from the
packed archive of this repository's main branch,
`https://github.com/jobos-tech/jobos/archive/refs/heads/main.tar.gz`, which it fetches itself:
the computer needs no Git for it. Where uv is installed first, its installer also changes the `PATH`
of terminals that are opened afterward. Nothing else is changed: no package manager is run, nothing
is started, and nothing needs elevated rights. Both scripts are short and begin with a comment that
says what they do, to be read before they are piped into a shell.

The scripts install JobOS on Python 3.13, which uv fetches where the computer lacks it: the
packages of the speech recognizer that makes transcripts
([Meetings and transcripts](#meetings-and-transcripts)) are built for that Python on Linux,
Windows and macOS, and for no newer Python on all three. `jobos update` brings the installed JobOS
up to date later ([Bringing JobOS up to date](#bringing-jobos-up-to-date)), and so does a script
that is run again.

On a Mac without Xcode's command line tools, the `python3` of macOS and its `install_name_tool` are
programs of Apple's that open a dialog, which offers to install the tools. uv starts both, the
second for a Python that it has fetched. So the script starts uv with `DEVELOPER_DIR=/var/empty`
there: the two then look for the tools in that empty directory of macOS and end with an error
instead. What remains is a warning of uv's that it could not patch the install name of its Python's
library. That matters for building extensions of Python, and JobOS builds none.

Where the shell does not find `jobos` yet, the script names the command with its full path. A
terminal in which the script has just installed uv finds neither `jobos` nor `uv` by its name.
The script then says to open a new terminal, because uv's installer has put both on the `PATH`
of terminals opened afterward: on Linux and macOS with a line in the files that shells read, such
as `~/.profile`, `~/.bashrc` and `~/.zshrc`, and on Windows in the `PATH` of your account. Where
the shell finds `uv` and not `jobos`, the script names `uv tool update-shell`, which puts uv's
directory for tools on the `PATH` of terminals opened afterward.

The same by hand, from a clone:

```
git clone https://github.com/jobos-tech/jobos
uv tool install --python 3.13 ./jobos
```

Neither way installs the programs the recorder works through. Those come from the system:

- **Debian and Ubuntu, X11:** `sudo apt install ffmpeg pulseaudio-utils x11-utils`
- **Debian and Ubuntu, Wayland:** `sudo apt install ffmpeg pulseaudio-utils gstreamer1.0-tools
  gstreamer1.0-pipewire gstreamer1.0-plugins-base gstreamer1.0-plugins-bad
  gstreamer1.0-plugins-ugly python3-gi python3-dbus`. A GNOME desktop has most of these already.
- **Windows:** `winget install Gyan.FFmpeg --source winget`. The option names winget's own
  source: without it a winget that cannot reach another of its sources installs nothing. Then
  run `jobos client check`: where it still misses ffmpeg, open a new terminal.
- **macOS:** an ffmpeg with VideoToolbox and Opus, which `brew install ffmpeg` brings where
  [Homebrew](https://brew.sh) is installed, and the helper application. `jobos client helper
  build` compiles it with Xcode's command line tools and puts it into the Applications directory
  of your account; `jobos setup` offers the same build. `xcode-select --install` brings the tools,
  and the dialog that it opens can lie behind the terminal's window. The application's
  [README](helpers/macos/README.md) says what macOS asks for.

### Removing JobOS

A command that removes JobOS comes with a later commit. Until then, the first two of these lines end
the recorder and the server and switch off their start at login ([Starting at
login](#starting-at-login)), and the last one has uv take the program away:

```
jobos client autostart off
jobos server autostart off
uv tool uninstall jobos
```

One that you started in a terminal ends with `jobos client stop` or `jobos server stop`, before the
last line. The recordings, the records and the settings stay in the three directories that `jobos
paths` names, until you delete them. Run that command first: it goes with the program.

## Setting a computer up

```
jobos setup
```

says what JobOS records on this computer and how to stop it, and asks where the recordings are
kept:

- **On this computer, which is then the server too.** The setup asks what the job is called, or
  which of the server's jobs is meant, offers to start the server and the recorder, and pairs the
  two without showing a code. Then it waits for the first recording and saves a picture of the
  screen from it:

  ```
  This is your screen as it was recorded at 10:15:02: /home/you/.local/state/jobos/acme-20260314T101502.jpg
  ```

  A recording is closed every five minutes on the clock and reaches the server shortly after. The
  setup names the next two ends of a period: a recorder that begins its first recording only after
  the first of them, as on a slow computer, closes it at the second. While it waits, one line of the
  terminal counts down to the next end, and what the setup says when the wait is over takes the
  place of that line. Ctrl-C ends the waiting and not the recorder, and two minutes after the second
  end the setup stops waiting by itself, which is seven to twelve minutes after it began to wait. It
  stops as well where the server no longer answers, and names the command that starts the server
  again. The picture is written for your account alone. Where the recorder does not record within a
  minute of its start or of your answer to the system's question, for one because no picture of the
  screen has been written yet, and where you did not allow the recording, the setup says what the
  recorder is doing, names `jobos client status` and `jobos client check` for later, and does not
  wait for a first recording.
- **On a JobOS server on another computer.** The setup asks for the line that `jobos server
  invite JOB` printed there ([More computers](#more-computers)), pairs this computer with that
  server and offers to start the recorder.

In both cases the setup lists what the recorder needs and this computer lacks, and what JobOS
cannot check, in the words of `jobos client check`, and installs none of it; on a Mac without the
helper application it offers to build that. It offers to start the server and the recorder now and
at every login ([Starting at login](#starting-at-login)), and asks neither about a server that
answers already nor about a recorder that runs and starts at login already. Where you decline, or
the system has no way to do that, it names the command to run in another terminal and waits five
minutes for it. Where another program has the server's port, the setup ends with status 1 and names
the setting `listen`, which gives the server another one ([More computers](#more-computers)).

Where the system has to be asked before a program may see the screen, on Wayland and on macOS, the
setup says what will appear and has the system asked, as `jobos client allow` does. GNOME's dialog
says that an app wants to share your screen, without naming JobOS. With one screen that is chosen
in it already, and Share is all it takes. After Cancel nothing is recorded until `jobos client
allow` has brought the dialog up again. macOS is asked about the helper application, which it calls
JobOS. Where you start the recorder yourself there, the setup names the line that has macOS ask
about your terminal instead.

Then the setup says what the recorder is doing, as `jobos client status` does. It ends with whether
this computer records now, and why where it does not, with what starts at login, and with the
commands you may need afterward, among them `jobos server timeline` and `jobos server page` for the
server's computer.

A computer that is paired already stays paired as it is. Where its recorder does not run, the setup
says so and takes the steps that start one: what the recorder needs, the question whether to start
it now and at every login, and the wait until it records. It then ends with status 0 where the
recorder runs, and with 1 where it does not. With `--join` nothing is started, and the setup says
that `jobos client leave` ends that pairing first.

A settings file that is refused ([What is recorded, and where it
goes](#what-is-recorded-and-where-it-goes)) ends the setup with status 1 and a sentence that says
what is wrong with the file. A refused `recorder.json` ends it before anything is started. A
refused `server.json` ends it where it was to start the server, and the server's entry for the
login may be installed by then. Correct the file and run `jobos setup` again. Where you start the
server in another terminal instead, the server says there what is wrong with the file, and the
setup goes on waiting for it.

Options answer the questions beforehand:

```
jobos setup --job Acme
jobos setup --join "http://192.0.2.10:8760 K5K7-A72W-8KGN"
```

`--join` takes the line that `jobos server invite` printed, or its address and its code alone.
`--yes` asks nothing and takes every offer as its default, `--no-autostart` installs nothing that
starts at login, and `--no-wait` does not wait for the first recording. A job has a name and a
short name, which is made from the name and is what the other commands take: `Acme` gives `acme`,
and `Acme Ltd` gives `acme-ltd`. A short name cannot be one of the names that Windows keeps for
its devices: `con`, `prn`, `aux`, `nul`, `com1` to `com9` and `lpt1` to `lpt9`. A job's
recordings are kept in a directory of its short name, and Windows makes no directory of such a
name, so the server refuses these names on every system and says why. The setup refuses a name
that gives such a short name and asks for another; with `--yes` it ends there and names `--job`.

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

   Where no address is set that another computer can reach, a sentence after the line says that
   this address reaches the server from this computer only, and names the settings file in which
   `listen` and `url` set one ([More computers](#more-computers)).

   `jobos server job list` lists the server's jobs, each with its short name and its name.

2. Run that line. Then `jobos client run` starts the recorder; leave it running too. On Wayland
   the desktop has to be asked for the screen once: while the recorder runs, run `jobos client
   allow` in another terminal and share the whole screen in the dialog the desktop shows. The
   desktop remembers the answer, and the recorder opens the share by itself from then on. On macOS
   a recorder that is started this way has the permissions of its terminal, and the helper
   application's [README](helpers/macos/README.md#permissions) says how macOS is asked for them.

3. `jobos client status` says what the recorder is doing, or why it is not recording:

   ```
   Paired with http://127.0.0.1:8760, recording for Acme.
   The recorder is recording the screen and the sound.
   2 recordings (141.5 KB) in the ring at /home/you/.local/share/jobos/ring, 2 still to be delivered.
   The reader of your chats is off.
   ```

   While the ring holds no picture yet, as right after a recorder's first start, the second line
   reads `The recorder has started, and no picture of the screen has been written yet.` In the first
   seconds after a pause, a lock or the opening of a share it reads `The recorder runs and is
   starting to record the picture and the sound.` The recorder takes up a pause and its end within a
   few seconds, and until then the line says that it has not yet. Where the system does not let the
   recorder see the screen, the line says so and names `jobos client allow`. Where the recorder does
   not run, it ends with the command that starts it: `jobos client run`, or `jobos client autostart
   on` where the entry of [Starting at login](#starting-at-login) is installed. The status notices
   at once that a recorder was ended from outside, as with the Task Manager. Where the ring lies on
   a file system that cannot lock a file, it notices once the recorder's last report is a minute
   old.

   Where the recorder was started from another JobOS than the installed one, as after an upgrade,
   one more line says so and names the two commands that start it again.

   Where the recorder's settings name another directory for the recordings now than at its start,
   one more line says that it goes on in the earlier one: `It was started before its settings were
   changed, and its ring is /home/you/.local/share/jobos/ring. It takes /mnt/jobos/ring, which they
   name now, at its next start.` The line then names `jobos client stop`. End the recorder with it
   before you start it again, because a second one would record beside the first.

   The line about the ring says how many recordings are in it and how many of them are still to be
   delivered, which includes those that are being recorded at the moment. Recordings from before the
   computer was paired for its job are not in that second number, because they are not sent: where
   there are any, one more line says how many ([More computers](#more-computers)). The newest
   recording of the picture and of the sound stays in the ring also when the server has it. The
   last line is about the reader of [Tasks](#tasks), which is off until you switch it on.

   Where the server has not answered this computer, one more line says since when, on this
   computer's clock, and when the recorder tries again: `The server at http://192.0.2.10:8760 has
   not answered since 2026-03-14 10:20. What is recorded waits in the ring until it does, and the
   recorder tries again at 2026-03-14 10:26.` It tries at least every minute, so a server that is
   back is known to be there within one. Where the server answers and refuses, as one whose disk
   has too little room, the line gives the server's own words: `The server at
   http://192.0.2.10:8760 has refused the recordings since 2026-03-14 10:20 and says: the server
   takes this recording when there is more room: 3.1 GB are free on its disk, and it keeps 5 GB
   free.` The recorder then waits longer after each refusal, up to five minutes. The line is gone
   once the server has taken a recording or this computer's report again.

4. A recording is closed every five minutes on the clock and delivered shortly after. After the
   first one, the server can say when the job was recorded and show its screen at a moment:

   ```
   jobos server timeline acme
   jobos server frame acme -o screen.jpg
   jobos server frame acme --at 2026-03-14T10:17:30 -o then.jpg
   ```

   The timeline lists each stretch of unbroken recording, from the second it began to the second
   the recording in its files ended, so a recorder that was stopped and started again shows as two
   stretches. A picture is written for your account alone.

5. `jobos client stop`, or Ctrl-C in the recorder's terminal, ends the recorder; it delivers
   what it recorded last before it ends. `jobos server stop` ends the server. `jobos client
   pause` and `jobos client resume` stop and allow recording while the recorder runs, and a
   paused recorder delivers what it recorded last within seconds, once it has closed its files.
   With `--for 30m`, `jobos client pause` ends by itself: the recorder goes on after half an hour.
   A second `jobos client run` beside a running recorder says that a recorder already runs, and
   ends.

## Starting at login

```
jobos server autostart on
jobos client autostart on
```

install an entry that starts the server or the recorder whenever you log in, and start it now.
`jobos server autostart off` and `jobos client autostart off` stop what the entry started and
remove the entry. With `status` in the place of `off`, the command says whether the entry is
there and whether the server or the recorder runs, and names the entry, so that the system's own
tools find it. On macOS it also says where you have switched the entry off in System Settings, as
long as the helper application is there. The entry is the system's own way of starting a program
for one account, and nothing here asks for elevated rights:

| System | The entry |
|---|---|
| Linux | a systemd user unit, `jobos-server.service` or `jobos-client.service` |
| macOS | a launchd agent, `tech.jobos.server` or `tech.jobos.client` |
| Windows | a value of the `Run` key in the account's registry, `JobOS server` or `JobOS client` |

A server or a recorder that you started by hand in a terminal is left running by `on` and by
`off`. `on` installs the entry without starting a second one, and the entry takes over at the next
login; `off` removes the entry and says which command ends what you started.

`on` says what became of the start, and ends with status 1 where the server or the recorder could
not be started or has ended again. Where the program refuses its settings, `on` installs the entry,
starts nothing and says the program's own sentence about them: for one of a file that cannot be
read, or of a capture module that no package registers or that cannot be loaded. The server or the
recorder then starts once that is corrected, at the next login or when you run the command again.
Where the program was started and has ended five seconds later, `on` says that it ended right after
its start and where what it printed can be read: on Linux with `journalctl --user -u
jobos-server.service` or `jobos-client.service`, on macOS and Windows in `server.log` or
`client.log`. A program that needs longer than those five seconds to come up is no failure: `on`
says so, and the command with `status` in the place of `on` says later whether it runs.

On Linux and macOS the system starts the server or the recorder again when it fails, and not
after `jobos server stop` or `jobos client stop`. On Linux a server that fails again is started
after a longer wait each time, from ten seconds up to five minutes, so that a server that cannot
start as it is set up, with a wrong value in its settings or with its address taken by another
server, is not started every ten seconds. Once that is corrected, the next start brings the
server back, at most five minutes later. `jobos server autostart on` starts it without that
wait, and a server that fails later is then started again after ten seconds as at first. This was
tried on Debian 13, whose systemd is 257, and with no older one. The longer wait needs systemd 254
or later; an older systemd goes on starting the server every ten seconds, as macOS does. On Windows
the entry starts it at login and at no other time.

On Linux a recorder that refuses its settings is not started again: it would refuse them every ten
seconds. It ends with status 78 and stays ended until the next login, or until `jobos client
autostart on` once the settings are corrected. On an account that lingers a login starts nothing,
so there it takes that command or a restart of the computer. On macOS the recorder is started every
ten seconds until the settings are corrected.

An entry that an earlier JobOS installed keeps the text it was written with until `jobos update`
writes it anew ([Bringing JobOS up to date](#bringing-jobos-up-to-date)). `jobos server autostart
on` or `jobos client autostart on` does that too, and starts the server or the recorder again if the
entry had started it.

- **Linux:** a server that is started this way stops when you log out, unless the account
  lingers. `jobos server autostart on` says so where it does not, and `loginctl enable-linger`
  changes it.
- **macOS:** the recorder's entry starts the helper application, which runs the recorder, so that
  the permissions of that application count and not those of a terminal; `jobos client allow` has
  macOS ask you for them. Without the helper application `jobos client autostart on` installs
  nothing and names the command that builds it. An entry names the directory in which your terminal
  finds ffmpeg, because launchd looks in the system's own directories alone. Where the shell finds
  none, as can happen over SSH, `on` keeps the directory that the installed entry names. Where there
  is none either, and the settings name no ffmpeg by its path, `on` changes nothing and says so.
  macOS shows a notice for each entry and lists both in System Settings, under General, Login Items:
  the recorder as JobOS, and the server under the name of its Python. What you switch off there ends
  at once and does not start at the next login.
- **Windows:** both are run through `pythonw.exe`, so that no window opens. Where the Python that
  runs JobOS has no `pythonw.exe` beside it, `autostart on` installs nothing and says so. It changes
  nothing either, and says so, where it was to start the server or the recorder and finds no ffmpeg,
  neither through your terminal nor by a path in the settings. When an entry is installed, Windows
  shows a notification that Python, and not JobOS, is set to run when you log in. While the recorder
  runs, Windows shows its microphone sign in the taskbar.

On macOS and Windows what the two would print goes to `server.log` and `client.log` in the `state`
directory that `jobos paths` prints.

## Bringing JobOS up to date

```
jobos update
```

brings JobOS to the newest commit of what it was installed from, which after an install from a clone
is the clone as it stands. Then it brings what runs, and what was made or copied from the older
JobOS, in line with the newer one. It begins without a question and says first what it will end and
start. It says that before it asks uv, so also where nothing is newer and both then go on running.
On a Linux computer with a server, a recorder and a Hermes agent it prints this, with uv's own lines
after the second:

```
JobOS 0.0.1 (4b066ec) is installed. The server and the recorder run and were started by their entries; both are started again after the update, and the recorder stops for a moment.
Asking uv for the newest ...
Installed: JobOS 0.0.1 (a27b6a9).
The server and the recorder were started again from the installed JobOS (the recorder had stopped for 9 s).
The Hermes agent at /home/you/.hermes has the plugin of this JobOS. A gateway that is running has it after `hermes -p default gateway restart`.
Up to date already: the systemd user unit jobos-server.service and the systemd user unit jobos-client.service.
```

- uv upgrades JobOS with `uv tool upgrade jobos --reinstall-package jobos`. That keeps what JobOS
  was installed from, the Python, and what was installed beside it, the speech recognizer for one.
  uv can end its own output with `Nothing to upgrade` where it has just installed the newer JobOS.
  What counts is the line that follows: `Installed:` with the JobOS that is installed now, or
  `Installed as before:` where that is the one from before.
- What an entry started is ended and started again, and nothing else ([Starting at
  login](#starting-at-login)). A server or a recorder that you started in a terminal goes on with
  the older version, and the command names the two commands that start it again. One that does not
  run is not started, and one that runs from the installed JobOS already goes on running.
- An entry that is not as the newer JobOS writes it is written anew, also where you have changed it
  yourself. One that you have switched off stays off.
- On macOS the helper application is built again unless JobOS has noted that it was made from the
  sources of the installed version. Only an update makes that note, so the first one builds the
  application also where nothing in it has changed. The build takes about a minute. The recorder is
  ended for it, and a server that the update has ended starts again before it. Where the new
  application differs from the one that was there, macOS asks for the screen and the microphone
  again. The server and the recorder run again by then, the command waits for your answers, and
  nothing is recorded until you have given them. If macOS does not let JobOS record the screen in
  the end, the command says so and how to change it, and ends with status 1, and so does every later
  update until it is allowed. Beside a recorder that you started in a terminal the application is
  left as it is, and the command says how to have it built.
- Each Hermes agent that JobOS was installed for gets the plugin of the newer JobOS, and a gateway
  that is running has it once you have started it again ([Giving a Hermes agent the
  recordings](#giving-a-hermes-agent-the-recordings)). Another agent that has the tools of `jobos
  mcp` has the newer ones once it is started again.

Where a step fails, the command says which and why and starts again what it can. It ends with status
1 then, and `jobos update --finish` goes on from there. That fetches nothing, so it is also the
command for after an update by other means, such as the install line.

**On Windows** a program that runs cannot be replaced, and `jobos update` is such a program itself.
So it opens a window, in which the update goes on once the command, the server and the recorder have
ended. The two are ended there also where uv then has nothing newer. Leave the window open until it
asks for Enter. If it is closed earlier, `jobos update --finish` goes on from there; where uv was
cut off and has left no `jobos` command, run the install line before that. Where anything else of
JobOS runs, nothing is changed, and the command says what to end: a server or a recorder that you
started in a terminal, or an AI agent that has the tools of `jobos mcp`, which keeps a program of
JobOS running for as long as it is open.

**The install line** brings JobOS up to date as well. It is the way where uv cannot upgrade JobOS,
and for a JobOS that is too old to have `jobos update`:

```
curl -LsSf https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh
```

on Linux and macOS, and on Windows, in PowerShell:

```
irm https://raw.githubusercontent.com/jobos-tech/jobos/main/install.ps1 | iex
```

It has uv upgrade JobOS in the same way, and says `Installed:` with the version, or `JobOS was up to
date already:`. It ends and starts nothing: run `jobos update --finish` after it for the rest. Where
the upgrade fails, the script says so and installs JobOS anew from the archive of the main branch,
whatever it was installed from before. What was installed beside it then has to be installed again,
as it has after a run with `JOBOS_SOURCE` set, which installs from that source over the JobOS that
is there. [ARCHITECTURE.md](ARCHITECTURE.md#install-and-upgrade) says why the script takes each of
these steps. On Windows the install line changes nothing while the server or the recorder runs, or
an agent that has the tools of `jobos mcp`. It says so and names the steps: end both with `jobos
client stop` and `jobos server stop`, close the agent, run the install line again, and start both
again.

A newer JobOS can keep the server's records in a newer form. It brings them to that form when it
first opens them, and `jobos update` says so before it does. An older JobOS does not open them
afterward, and ends with a line such as

```
jobos: /home/you/.local/share/jobos/server.db has schema 3, and this JobOS reads up to 2: a newer JobOS wrote it, and that is the one to run
```

If you may want to go back, run `jobos update --copy-records`. It copies the records before the
newer JobOS opens them, to a file beside them with the name of the version that is about to do so,
such as `server.db.before-0.0.1-a27b6a9`. To go back, end the server, install the older JobOS,
delete `server.db-wal` and `server.db-shm` where they are there, and copy that file over
`server.db`. The copy knows nothing of what came after it. It keeps all that the records held then,
also what you delete later: `jobos server delete` names the copy and leaves it as it is. So delete
it when you no longer need it.

`jobos update` was tried on Debian 13 with GNOME 48 on Wayland, with uv itself, with the systemd
units of a real server and a real recorder, and with JobOS installed from a directory and not from
the archive of the main branch. It took four seconds, and the desktop did not ask for the screen
again. Nothing was recorded for about six seconds, and the two recordings that were open reached the
server. An update that found nothing newer left both running, and one in which uv failed ended
nothing. An entry that had been changed was written anew, one that was switched off stayed off, and
a recorder that did not run was not started. A deletion that waited for the server was carried out
after an update that had ended and started both. `jobos update --finish` ended and started both
after the install script had installed another JobOS.

From the archive of the main branch, `jobos update` was tried on Debian 13 beside a server that its
systemd unit had started. It went from one commit to a newer one and started the server again. A
second update found nothing newer and left the server running. The install line brought up to date a
JobOS from there that was too old to have `jobos update`. No recorder ran in these trials.

The way back to the older JobOS with the copied records was tried on Debian 13 with a real server,
and with stand-ins for uv and systemd. With uv itself, `--copy-records` and a server or a recorder
that was started in a terminal have not been tried. Nor has any update beside a Hermes agent, on
macOS, where it builds the helper application, or on Windows, where it opens a window.

A server that still runs an early JobOS cannot show that it holds the owner token, so `jobos server
stop`, `jobos server page`, `jobos setup` and the agent's tools say so and send it nothing. End it
with Ctrl-C in its terminal or, where it starts at login, with `jobos server autostart off` and
`jobos server autostart on`, and on Windows by logging out and in again.

`jobos --version` says which JobOS is installed. After an install from the archive, which is what
the install scripts make, and after one from a Git repository, it names the commit after the
version, as in `jobos 0.0.1 (7f424b4)`. `jobos client status` says when the recorder was started
from another JobOS than that one, and a server names the JobOS that it runs in the first line of its
log. So you can tell whether they have been started again since. For about fifteen seconds after an
update the status can also say that the server has not answered: the recorder is started first, and
asks again after that time. After an install from a clone `jobos --version` gives the version alone,
which is the same for every state of the clone. Then nothing tells you, and every update ends and
starts both again where their entries had started them.

On Windows, do not run a command that makes uv build the installation anew while the server or the
recorder runs: `uv tool install --force`, `uv tool install --reinstall`, or an install that names
another Python than JobOS runs on. uv then removes the installation in part and stops. No `jobos`
command is left, and a recorder that still runs records nothing. The way out is to end both, as the
`pythonw.exe` tasks in Task Manager where the `jobos` command no longer answers, and to run the
install line again, which then installs JobOS anew.

## Looking at a day

```
jobos server page
```

prints an address that opens the server's page in a browser on the same computer, and `jobos
server page --open` hands it to that computer's browser. The page shows one job in several views,
and a link under its head leads to each. Timeline shows the last twelve hours or one day: a bar for
each computer, on which you see what was recorded, where the computer played sound and which
meetings there were, the screen at any moment, the recording played from there with its sound, and
the transcript of a meeting beside the player ([Meetings and
transcripts](#meetings-and-transcripts)). Tasks shows what awaits your answer. Environment
variables lists the variables of the job, shows a value when you ask for it, and lets you change
them ([The variables of a job](#the-variables-of-a-job)). AI usage shows what the models of the
job's agent took, for each day or hour ([What the agent's models
took](#what-the-agents-models-took)). Computers says what each computer does
now. Settings shows what you have set for the job and lets you change it ([What you set for a
job](#what-you-set-for-a-job)).

The page opens on the last twelve hours, so the call of an evening is still there after midnight.
The first hour of a day has its date under it. From there the left arrow leads to yesterday and the
right one to today. The field between them leads to any day, and the button Last 12 hours leads
back. While the last hours are shown and the tab is in front, the page asks for them again once a
minute. A recording comes to the server when its file is closed, every five minutes, so what is
recorded now shows within about ten minutes. Where nothing was recorded in the last twelve hours,
the page names the day of the job's newest recording, with a link to it.

The address in the browser names the job, the view, the day, the moment and the task that is open.
You can keep it and open it again in a tab that is signed in, and the browser's Back button leads to
the view before. An address without a day shows the last twelve hours, or the day of its moment
where that lies before them. When you choose another job, the page stays on the last hours or on the
day that you looked at.

Every time on the page is by the clock of the job ([What you set for a
job](#what-you-set-for-a-job)), and so are the day and the hours under the bars. A line under the
title says so: `Times are acme's clock (UTC).` Where the job has no time zone, the page goes by the
clock of the computer on which your browser runs. The line says that instead and, unless the sign-in
only reads, has a link to where you set one. When a command sets a time zone while the page is open,
load the page again.

On a bar, a low block is where the computer was recorded, and a high one is where it played sound:
somebody spoke in a call, or a video played. The server judges each recording of five minutes as a
whole, by how much sound the computer played in it. So it cannot tell a voice from a video, a high
block can begin or end some minutes beside the voice, and what the microphone alone heard makes no
block high. It takes for silence what the recordings of a computer hold most often. As long as a
computer has recorded hardly anything but sound, as on its first morning, a call can therefore show
as quiet. A mark above is a meeting. The line under the bars says what is under the pointer. Without
a pointer, and after a key until the pointer moves again, it says what the chosen moment is, such as
`10:17, somebody spoke or a video played, meeting 10:10 to 11:05`. It says `quiet` only where the
sound was measured, and has other words for sound that is not measured and for a picture without
sound.

A computer that ended its pairing and was paired again has one bar, with what it recorded under
each pairing. A recording that is played goes on from one pairing to the next where the next one
began to record within ten seconds. Only its name says that it is the same computer. So two
computers that are paired under one name have a bar each, with an identifier beside the name, and
so has each pairing of a name on a day on which two of them recorded at the same time.

A click on a bar chooses the moment under the pointer. On the bar of a whole day one pixel is
about a minute, so where that moment was not recorded and the pixel shows a recorded one, the
click chooses the nearest recorded moment of that pixel.

After a click the bar has the focus, and its keys move the moment: an arrow key by a minute, or with
Shift by ten, passing over what was not recorded. Home and End lead to the first and the last
picture on the bar, or to the first and the last second of a recording that has sound alone there.
Page Up and Page Down scroll the page. A key that is pressed with Alt, Ctrl or the command key is
the browser's, as Alt with an arrow key, which leads back and forward in most browsers.

Drag over a bar to choose a stretch of it, or click a meeting, which chooses the stretch from its
beginning to its end. You can also type the two ends into the fields above the bars, by the clock of
the job. A time that comes twice, on a day on which that clock is put back, stands beside the field
in both of its forms, and you choose one. A stretch is one minute long at the least and 25 hours at
the most. A click on the bar still chooses a moment, and the stretch stays. Close takes it back, and
so do another day and another job. The address in the browser names the stretch too.

The panel This stretch under the bars says which computer it is of, from when to when it goes and
how long it is. Its buttons move the beginning and the end by a minute. It lists the meetings that
lie in the stretch or reach into it, and a click on one shows its transcript. Six pictures show the
stretch, one from the middle of each sixth of it, and a click on one shows that moment large. Where
there is no picture its place says why, such as `no recording` or `no longer kept`. For the last ten
minutes it says `not here yet`, because what was recorded then can still be on its way to the
server.

Watch plays the recordings of the stretch one after the other, from its first moment to its last,
and the mark on the bar goes with them. A recording is five minutes long at the most, and at the end
of each the page waits until the server has made the next one ready. What was not recorded, what has
sound and no picture, and what was deleted is passed over, and a line under the player says from
when to when that was and why. To move within the stretch, click its bar or one of the six pictures.
A click beside the stretch ends the watching, and so does the button, which says Stop meanwhile. The
speed that you set in the browser's player stays for the recordings that follow.

Some keys need no bar with the focus. `j` chooses the next meeting and `k` the one before, and both
choose the last one where none is chosen. For a chosen stretch, `w` watches it or stops, `[` and `]`
move its beginning by a minute, back and forth, `{` and `}` do the same with its end, and Esc stops
the watching or else takes the stretch back. While you type in a field, none of them does this. The
line Keys under the bars opens a table of the keys.

On a recorded computer the sound that the page plays is recorded like any other sound, so about a
minute of it is listed as a meeting. Turn the player's sound off where you do not want that.

Tasks lists the messages of the job's chats that you owe an answer to ([Tasks](#tasks)), and its
link says how many drafts are ready. A click on a message opens it in place, with what was said
before it and after it. Under an open task stands the button Dismiss, which does what `jobos server
dismiss` does. A click makes it ask "Dismiss?", and a second click closes the task, if it comes
within three seconds and not within the first half second, so that a double click does not close
one. Nothing opens a closed task again. The list is asked for again once a minute while the tab is
in front. Where the last delivery of a reader failed, the page says so with the reader's reason, and
until the reader of a computer has delivered for that job, it says there `Nothing is read for this
job yet: no reader has delivered its chats.`

Settings has a field for each thing that can be set for the job, and under them the newest 20
changes of the job. The field of the time zone offers the names that your browser lists. While it is
empty, a button writes the browser's own zone into it. Nothing is changed before you press Save.
What you typed and did not save stays while you look at another view, and is gone when you choose
another job or load the page again. Where the settings were changed since the page read them, by a
command or in another tab, Save changes nothing at first: the page shows what is set now, keeps what
you typed, and saves it when you press again.

Computers has a block for each computer that is paired for the job. It says what the computer does
now, such as `It records.`, `Recording is paused there.` or `Its screen is locked, so nothing is
recorded.`, when it reported last, and how many recordings wait there to be sent. A computer reports
once a minute and the page asks once a minute, so a change shows after a minute or two. One that has
not reported for three minutes is off, asleep or offline, or JobOS does not run there. While the
last twelve hours are shown, a few words stand behind the name of a computer on its bar where it
does not record, such as `studio · paused now`. They are about now and do not say why an earlier
stretch was not recorded. Nothing can be changed in this view. It has commands to copy instead: one
that pauses the recording or lets it go on, to be typed on that computer, one that ends its pairing,
and one that pairs another computer.

The address signs one browser in, once, within two minutes. The sign-in lasts twelve hours and
ends when the server starts again; `jobos server page` then prints a new address. Opened in a tab
that shows the page already, an address begins a clean page there, and one that was used before
signs that tab out. The page loads nothing from another computer, and the server shows it to a
browser on its own computer only. On a computer that other people have accounts on, paste the
address and leave `--open` out: a browser that is started with an address shows it to the other
accounts until the page has used it.

Before you show your screen to others, sign the browser in with `jobos server page --read-only`.
With that sign-in nothing can be changed and no value of a variable can be read. The page says
"reads only" beside its name then. In the place of the button Dismiss it shows the command that
dismisses the task, Settings shows what is set as text, and Environment variables has the names and
the descriptions alone.

```
jobos server changes acme
```

lists what was changed of the job, the newest first, with the time and the way: `page` for the page,
`command` for a command in a terminal, and `program` for a program that holds the owner token. There
is a line for each task that was dismissed or that a program closed because it needs no reply, for
each setting of the job that was set or cleared, and for each of its variables that was added,
changed or removed. It names a task by its number and the others by their names, and holds no word
of a task and no value. Without a job the command lists the changes of every job. It gives the
newest 50, or as many as `--limit` says, up to 1000. What was deleted is in a list of its own
([Deleting a stretch](#deleting-a-stretch)).

To see the page from another computer, forward the server's port to yours with the same number
on both sides, run `jobos server page` on the server's computer and open the address it prints
on yours:

```
ssh -L 8760:127.0.0.1:8760 SERVER
```

The page was tried with the recordings of a real recorder in Firefox ESR on Debian 13 with GNOME,
in Safari on macOS 27.2 and in Microsoft Edge on Windows 11: the day and its bars, the screen at a
moment that was clicked, the recording played from there, and a meeting with its transcript beside
the player. In Chrome on macOS all of this but the meeting was tried. In that Firefox the bar of a
computer that was paired several times, the keys of a bar, an older link to a moment, and a
recording that plays on into the next one were tried as well, before the repair that leaves a key
with Alt, Ctrl or the command key to the browser. What the page has gained since has run without a
window only, in Chrome and in Firefox on Debian 13 and against recordings, tasks, variables and
requests that were made for the test: a recording that plays on over a new pairing, the views and
their addresses, the clock of a job, the views Settings, Environment variables and AI usage, the
button Dismiss, the sign-in that only reads, the last twelve hours, the high blocks, the keys `j`
and `k`, a chosen stretch, which was dragged, typed, trimmed and watched to its end over a break,
and the view Computers, beside which a real recorder of a test picture was paused, resumed and
stopped. In Safari on macOS 27.2 the page signed in, and the button as it was before its last change
dismissed a task when a script pressed it. Nobody has clicked it in a window yet, and none of this
was tried on Windows. The page has not been tried through a forwarded port.

## Meetings and transcripts

Nothing is started for a meeting. A recorded computer delivers its sound as two streams, what it
plays and its microphone, and the running server takes a stretch in which the computer played
sound for a meeting, whatever the microphone heard. It works in the five-minute periods of the
recordings: a meeting begins and ends with a period, has one period added at each end, and is
listed when two periods without sound have followed its last one with sound. That is some ten
minutes after that one ended, or some twelve where the computer has delivered nothing more.

Two limits follow from that. A call that is taken on another device plays nothing on the recorded
computer and is not found. And any sound that the computer plays for about a minute, a video for
one, is listed as a meeting; sound without pauses is listed after less than that.

```
jobos server meetings acme
jobos server transcript acme 20260314T1015-4998
```

The first lists the meetings of a job, each with its identifier, when it was, on which computer,
and where its transcript stands. Where the job's notes hold a record of the meeting
([Notes](#notes-what-is-known-about-a-job)), `record` and the identifier of that note follow:

```
20260314T1015-4998  2026-03-14 10:15 to 10:35    20 min  laptop                transcript ready
20260314T1245-4998  2026-03-14 12:45 to 13:15    30 min  laptop                transcript ready  record n_7d36482ebd81
```

`jobos server note show acme n_7d36482ebd81` prints that record. A record whose line goes on with
`, written before the meeting's sound changed` was written from other sound than the meeting is
made of now: a late part of a recording has arrived since. The agent's daily pass writes such a
record again ([The daily pass](#the-daily-pass)). With `--json` each meeting has `record`, which
is `none`, `current` or `older`, and `note`.

The second prints what was said, one line for each turn:

```
10:20:02  them  Good morning. Can everybody hear me?
10:25:07  me    Yes, I can hear you.
```

`them` is what the computer played and `me` is the microphone, so who spoke is not guessed. The
people on the far side are not told apart from each other. `jobos server transcribe JOB MEETING`
has a transcript made again. `jobos server search acme found stock --said` finds in which meeting
something was said ([The words on the screens](#the-words-on-the-screens)).

A transcript needs a speech recognizer on the server's computer, and JobOS runs without one:
the meetings are then listed with the line that installs it in the place of a transcript. JobOS
uses the Python package `faster-whisper` where it is installed for the Python that runs JobOS.
Where that Python has pip, the line is `PYTHON -m pip install faster-whisper`, with the path of
that Python. For a JobOS that uv installed, uv installs JobOS again with the packages that the line
names beside it and removes every other. So the line names what JobOS was installed from and, each
with a `--with` of its own, every package that uv holds beside JobOS, such as one with an engine or
a pass. Where JobOS cannot read what uv holds, a sentence after the line says that such a package
has to be added to it. The line also names the Python to install on, 3.13, for which the
recognizer's packages are built on every system and on which the install scripts install JobOS.
Where JobOS runs on another Python, as after an install by hand, uv then installs JobOS anew on
Python 3.13. There, and always on Windows, which cannot replace a program that runs, a sentence
follows the line: end the recorder and the server before you run it, with `jobos client stop` and
`jobos server stop`, and start them again afterward. After an install script, with nothing else
beside JobOS, the line is

```
uv tool install --python 3.13 --with faster-whisper https://github.com/jobos-tech/jobos/archive/refs/heads/main.tar.gz
```

The line ends with what JobOS was installed from. After an install from another archive that is
the address of the archive, or its path where the archive is a file on the computer; after an
install from a clone, the path of the clone; and after an install from a Git repository, `git+`
and its address, with `@` and the revision where one was asked for. A path that has a space
stands in double quotes. Where JobOS cannot tell what it was installed from, the line ends as
above, with the archive of this repository.

The first transcript downloads the recognizer's model from Hugging Face, where it is published,
about 490 MB for `small`. If that is cut off, the next transcript downloads what is missing. What
had arrived of the large file is not used again and not removed: a file of up to 480 MB, whose name
ends in `.incomplete`, stays in the package's cache, `~/.cache/huggingface/hub`, until you delete
it. JobOS does not look for a newer model. To have one fetched anew, remove the model's directory
from that cache.

Transcripts are made one at a time, the oldest meeting first, in a process of their own at the
lowest priority. The server's log says when one is begun and what became of it. The server also
needs `ffprobe` beside `ffmpeg`, and `jobos server meetings` says so where it is missing.

On Windows `faster-whisper` also needs Microsoft's Visual C++ runtime, which a new Windows may
lack. Install it once, in a terminal, and answer the question that Windows then asks with Yes:

```
winget install Microsoft.VCRedist.2015+.x64 --source winget
```

Nothing says that the runtime is missing before the first transcript is tried. That transcript
then fails, and `jobos server meetings` says why in its place: that the speech recognition is
installed and could not be loaded, the words of the error, that Microsoft's Visual C++ runtime is
usually what is missing, and the line above. After the install, `jobos server transcribe JOB
MEETING` has the transcript made, and the server does not have to be started again. Where the
recognizer cannot be loaded for another reason, the runtime is not named, and the words of the
error are what says why.

`transcribe` in `server.json`, in the configuration directory that `jobos paths` prints, holds
the settings. `server.json` is one JSON object, and the settings that this README shows one at a
time are keys of it side by side, as in `{"listen": "0.0.0.0:8760", "keep_video_days": 90}`.
Every key of `transcribe` is optional, and the server reads the file when it starts:

```
{"transcribe": {"model": "small", "language": "en", "words": ["Acme", "Globex"]}}
```

| Key | What it sets |
|---|---|
| `engine` | `faster-whisper`, `command`, the name of an engine that an installed package registers, or `off` for no transcripts. Without it `faster-whisper` is used where the package is installed |
| `model` | the model that `faster-whisper` loads; `small` where none is named |
| `language` | a language code such as `en`; without it the recognizer decides |
| `words` | names and terms that `faster-whisper` should know |
| `command` | for the engine `command`, a recognizer of your own: a list, the program and the arguments it always gets. The program is named by its path or by a name on the `PATH`; on Windows a name is also looked for where winget links what it installs. It is run with two more, the path of a mono WAV file at 16 kHz and the language code (empty where none is set), and prints a JSON list of `{"start": seconds, "end": seconds, "text": words}`, with times from the start of the file |

`model` can also be the path of a directory that holds a model in the form that `faster-whisper`
reads. Let its `tokenizer.json` be among the files: without it the package asks Hugging Face for
one at every transcript.

Another recognizer can also come as a Python package. A package names its engine in the
entry-point group `jobos.engines`. Once it is installed into the environment that JobOS runs in,
`jobos server engines` lists it, and `"transcribe": {"engine": "NAME"}` in `server.json` has the
server make transcripts with it when it is started again. JobOS loads only the engine that the
settings name: the code of an installed package runs with the server's rights, so it is your
setting that makes it run and not its presence. A package whose entry points cannot be read, as
after an install on a full disk, costs its own engines alone: `jobos server engines` names it and
ends with status 1. Install it anew.

[`examples/jobos-engine-fixed`](examples/jobos-engine-fixed) is a whole package in two files to
copy from. It recognizes nothing: of each side of a meeting it says the same few words, where the
sound of that side begins. It was installed with uv beside a JobOS on Debian 13 and on macOS 27.2,
before the repair after which a damaged package hides no other one. The interface between JobOS and
an engine may change until JobOS has a first release.

A package can also add a pass: work that the server does with the recordings as they arrive, beside
finding meetings and making transcripts. The package names it in the entry-point group
`jobos.passes`, and `passes` in `server.json` names the passes that run, each with an object of
options of its own, which is empty where it takes none:

```
{"passes": {"minutes": {}}}
```

`jobos server passes` lists the passes that installed packages register and says which of them the
settings name. A pass runs with the server's rights, sees every recording of every job and is given
the owner token, so install one as you would install any program that you give those rights.
[`docs/passes.md`](docs/passes.md) says how a pass is written, and
[`examples/jobos-pass-minutes`](examples/jobos-pass-minutes) is a whole package to copy from: it
keeps how many minutes were recorded for each job on each day. It was installed with uv beside a
JobOS on Debian 13, before the same repair, and counted the recordings that the server had and
those that arrived afterward. No pass has been tried on macOS or Windows. The interface between
JobOS and a pass may change until JobOS has a first release.

## The words on the screens

The server reads the words that stood on the recorded screens and keeps them, so that you can find
later when something was on a screen. It does so without being asked where the Python packages
`rapidocr` and `onnxruntime` are installed for the Python that runs JobOS: for every job and every
recorded computer, and also for what was recorded in the seven days before. JobOS brings no
recognizer, so after an install script nothing is read until you install one. This in
`server.json`, in the `config` directory that `jobos paths` prints, switches the reading off:

```
{"screen_text": {"engine": "off"}}
```

The server reads the file when it starts, so start it again: `jobos server stop`, and then `jobos
server autostart on` where it starts at login, or `jobos server run`. The words that were read
before stay and can still be searched. With `"keep_days": 1` beside `off` the server deletes those
that are more than a day old, when it starts and then once an hour, so that none are left after a
day and an hour.

To leave out a job or a computer and go on reading the others, name it:

```
{"screen_text": {"skip_jobs": ["globex"], "skip_computers": ["laptop"]}}
```

A job is named by its short name. A computer is named by its own, which stands for all the pairings
of that name, or by the identifier of one pairing; `jobos server clients` lists both. What was read
of them before stays. When the server starts, its log names every entry of the two lists that fits
no job or no computer. The settings are the server's: a recorded computer has none for this, and
`jobos client status` does not say whether its screens are read.

```
jobos server text acme
```

says with what the words are read, or why they are not, and how many recordings of each computer
are read. Without a job the command goes by the settings alone.

```
The words on the screen are read with rapidocr 3.10.1, at a quarter of one processor.
laptop  84 recordings in the last 7 days: 81 read, 1 read in part, 2 waiting
```

`rapidocr` is the recognizer that is used where the settings name none. Where it is missing, `jobos
server text` prints the line that installs it. The line is made as the one for the speech
recognizer is, and what is said of that one holds for it ([Meetings and
transcripts](#meetings-and-transcripts)). After an install script, with nothing else beside JobOS,
it has `--with rapidocr==3.10.1 --with onnxruntime` in the place of `--with faster-whisper`. Leave
the version in it: JobOS is made for that one. A server that runs looks for the recognizer again
every ten minutes.

With what they need, the two packages take about 380 MB on the disk, and they took up to 590 MB of
memory while they read, both measured on Debian 13. Not all of them are built for Windows on ARM.
The models come in the package. JobOS holds them against the package's own checksums first: where
one is missing or damaged, nothing is read and none is fetched, and `jobos server text acme` prints
the line that installs the package again.

Tesseract, a program, is the other recognizer that JobOS knows. It needs about a quarter of that
memory and less of the processor, and reads small type and names less well. It is used only where
the settings name it. Install it with your system's packages and choose it:

```
{"screen_text": {"engine": "tesseract"}}
```

These are the keys of `screen_text`. Every one is optional, and the server reads the file when it
starts:

| Key | What it sets |
|---|---|
| `engine` | `rapidocr`, `tesseract`, the name of an engine that an installed package registers, or `off` for no reading. Without it `rapidocr` is used where its packages are installed |
| `program` | for `tesseract`: the program, by its path or by a name on the `PATH`; on Windows a name is also looked for where winget links what it installs. Without it the name is `tesseract` |
| `language` | for `tesseract`: the data that it reads with, or several with `+` between them; `eng` without it. The data is installed with your system's packages |
| `share` | how many percent of one processor the reading is to take, from 5 to 100; 25 without it |
| `back_days` | how many days back recordings are read, 1 or more; 7 without it |
| `keep_days` | for how many days the words are kept; without it, or with `0`, there is no such limit |
| `skip_jobs` | the short names of the jobs whose screens are not read, a list |
| `skip_computers` | the computers whose screens are not read, a list of names or of identifiers of pairings |

The server reads one recording at a time, the newest first, in a process of its own at the lowest
priority. Of each it first reads five pictures at most, and the others once no recording waits for
that. After each picture it rests, so that the reading takes a quarter of one processor, or what
`share` says. That is an aim and no bound: while a picture is read, one processor is busy. So the
words can come some minutes after their recording, and later on a busy computer. What began longer
ago than `back_days` says is not read any more. Reading also needs room on the disk of the `state`
directory, 0.2 gigabytes beside those that `min_free_gb` keeps free, and waits while that is
missing.

Not every moment is read. The server looks at one picture for every five seconds of a recording and
reads those that show something new, up to 20 of a recording. A screen that never stands still, as
in a film, it reads every thirty seconds. What stood there for some seconds only can be missing.

The words lie in the server's records, the file `server.db` under `data`: each line with its time
and its place on the screen. JobOS does not sort them: a password that was read on a screen is kept
like any other word, and a backup or any other copy of that file holds them too. When
`keep_video_days` deletes the pictures, the words stay. They go when you delete the stretch in
which they were recorded ([Deleting a stretch](#deleting-a-stretch)), when a computer delivers the
same recording again with other content, which is then read anew, and when they are older than
`keep_days`. While a recording is read, its pictures lie in the directory `screen-text` under
`state`, for your account alone. A server that is killed leaves them there until it is started
again.

```
jobos server search acme found stock
```

finds when words stood on a recorded screen of the job and, under that, when they were said in its
meetings, the newest place first:

```
"found" and "stock" stood on the screen together 2 times, the newest first:

2026-03-14 10:17:00 to 10:20:00  laptop  north-shelves-count.md - Notes
    Agreed: the pallets are booked as found stock on Friday.
2026-03-14 10:10:00 to 10:15:00  laptop  Weekly planning - Call
    Found stock

The screen of laptop is read from 2026-03-14 09:00:04 to 10:20:00, but for 1 recording that waits.
See the first of these screens with:
jobos server frame acme --client laptop --at 2026-03-14T10:17:05.204

"found" and "stock" came up in meetings together once:

2026-03-14 12:58:07 to 12:58:45  laptop  20260314T1245-4998
    12:58:07  them  And the seven pallets that we found?
    12:58:40  me    They are booked as stock on Friday.

1 of 3 meetings has no transcript. Why: jobos server meetings acme
Read the first of these meetings with:
jobos server transcript acme 20260314T1245-4998
```

All the words have to have stood on one screen at the same time, in any order. A word is also found
inside of a longer one: `ledger_07` finds `intake_ledger_07.csv`. Upper and lower case do not
count, and an accent does: `CAFÉ` finds `café`, and `cafe` does not. A place lasts for as long as
all the words stand there, whatever window has them, so a line that was typed over ten minutes is
one place. It is given with its time, its computer, the title of the window that stood there last,
and up to three lines of that screen that hold one of the words.

Under the places the answer says how far the screens are read: a word that is not found can also be
one that was not read. The command that it prints saves the first of these screens as a picture.
With a fraction of a second, also with `.000`, `jobos server frame --at` gives the picture that was
read at that moment.

What was said is found in the transcripts ([Meetings and
transcripts](#meetings-and-transcripts)), and the words are compared in the same way. All of them
have to have been said in one meeting, by either side, with a minute at the most from the end of a
turn that has one of them to the beginning of the next. A place is given with its time, its
computer, the identifier of its meeting and up to three of these turns. A meeting without a
transcript cannot be searched, so the answer says how many there are. `--screens` prints only what
stood on the screens, and `--said` only what was said.

An answer has up to twenty places of each kind, or as many as `--limit` says, up to 100. Where there
are older ones it names the `--next` that asks for them, behind the `--screens` or the `--said` that
it belongs to. `--last 2h`, `--day 2026-03-14`, or `--from` and `--to` narrow the search to a
stretch of time, and `--client` to one computer.

```
jobos server activity acme --last 1h
```

tells in one text what stood on the screens in a stretch of time, the last hour where you name none
and 25 hours at the most:

```
10:10:00 to 10:12:30  Booking found stock: a short guide - Browser
  = https://example.com/stock/1
  = Keep the photograph of its label with the line.
10:12:30 to 10:15:00  Weekly planning - Call
  = Found stock
10:15:00 to 10:20:00  north-shelves-count.md - Notes
  = Counted on Monday: seven pallets.
  + Agreed: the pallets are booked as found stock on Friday.
10:20:00 to 11:10:00  (no recording of the screen)
```

Under the title of a window, `=` marks what stood there when it came to the front, and `+` what was
first seen later. Each row is told once, where it was first seen. Beside the windows the text tells
the meetings and the times without a recording, those that were deleted and those that were not
read. The text has 12,000 characters at most. Of a longer stretch it says less about each window
and counts what it leaves out. The stretch and the computer are named as for the search.

Where the clock is put forward or back within the stretch, there are two texts of up to 12,000
characters each, one for each side of the change. The times in a text have no offset from UTC, so a
line above each says from when to when it goes, with the offset. A text with a time that comes twice
has that line as well.

In both answers the title is the topmost row of the screen, which is mostly that of a window. A
panel with a clock, which stands there whatever window is in front, is left out once the window in
front has changed a few times. Before that, as in the first minutes of a day, the panel can stand
in the place of the title. What stands at one height is one row, with ` | ` between its parts, so
two windows side by side are read across. [The text of a
stretch](ARCHITECTURE.md#the-text-of-a-stretch) has the rules.

The three commands read the records themselves, beside a server that runs and without one. With
`--json` they print what the server answers a program that has the owner token, at
`/v1/owner/jobs/acme/search?words=found%20stock`, `/v1/owner/jobs/acme/activity?start=...&end=...`
and `/v1/owner/jobs/acme/text` ([Asking for the words](ARCHITECTURE.md#asking-for-the-words)). A
place has `client` and `moment` there, and `/v1/owner/jobs/acme/frame?client=...&at=...` gives its
picture when it is given the two as they stand. With `--said` beside `--json` the search prints the
answer of `/v1/owner/jobs/acme/said?words=found%20stock`. The server's page has no search yet. An
agent has three tools for the words, `jobos_activity`, `jobos_search` and `jobos_said`, in the
Hermes plugin and through `jobos mcp` ([Giving a Hermes agent the
recordings](#giving-a-hermes-agent-the-recordings)).

A Python package can add another recognizer. It names its engine in the entry-point group
`jobos.text_engines`, and `"screen_text": {"engine": "NAME"}` in `server.json` has the server use
it when it is started again. `jobos server text` then names it. JobOS loads only the engine that
the settings name. Its code runs with the server's rights and is given the pictures of your
screens, so what becomes of them there is up to that package.
[`examples/jobos-text-engine-fixed`](examples/jobos-text-engine-fixed) is a whole package to copy
from. It recognizes nothing: it gives the same four lines for every picture. The interface between
JobOS and an engine may change until JobOS has a first release.

A recording is read once. When the settings name another recognizer, what is read already stays as
it is, and only what still waits is read with the new one. So do not try the example on the JobOS
that holds your recordings: its four lines would stay in the place of your words. Try it in a
second copy of JobOS, `jobos --home DIR` ([What is recorded, and where it
goes](#what-is-recorded-and-where-it-goes)).

The reading was tried on Debian 13 with Tesseract 5.5.0 and with recordings of plain pages of text
that ffmpeg had made: a server read them, one that was killed meanwhile went on after its next
start, a deletion ended the reading of its recording, and the pictures of the places that a search
found were those that had been read. `rapidocr` has read pictures on Debian 13 that were made for
it, and nothing yet for a server. Not tried yet: a real screen and a whole day of it, macOS and
Windows, the line that installs a recognizer beside an installed JobOS, and what the reading takes
of the processor and of the disk over a day. [The words on the
screens](ARCHITECTURE.md#the-words-on-the-screens) in ARCHITECTURE.md says how the reading is
built.

## Tasks

JobOS can keep the list of what you owe an answer to. A reader on the recorded computer reads your
work chats, and the server makes one task of each message that somebody sends you. JobOS never
types into a chat and never sends. Nothing drafts a reply yet, so a task stays on the list until
you dismiss it.

The reader works in your own Google Chrome, in one tab that stays behind yours, and reads Microsoft
Teams on the web, at the hosts of its commercial service, `teams.cloud.microsoft` and
`teams.microsoft.com`. It needs a program of a third party for that: [What the reader
needs](#what-the-reader-needs) says which one, and what it puts on your computer. The way into the
browser was tried with that program on Debian 13 with Xfce. The reader as a whole has only run
against stand-ins for the browser and for the page: not yet in a real browser, not with a real
account, and nothing of it on macOS or Windows.

When `jobos client reader check` says that this computer has what the reader needs, switch it on
with the name that your chats show for you:

```
jobos client reader on --name "User Name"
```

Give `--name` again for each further name that they show for you. A message by one of these names
is your own and no task. A colleague whose name is written the same would be taken for you.

Each message that somebody sends you from that moment on becomes a task. What was said before that
is kept as context and becomes none. The reader works while `jobos client run` runs, by hand or
from the entry at login, and looks once a minute. An unread mark that it takes by opening a chat it
gives back, and where it cannot, `jobos server reader` says so.

```
jobos client reader status
jobos client reader off
```

The first says what the last pass was:

```
The reader is on since 2026-03-14 09:00. Your own messages are known by the name "User Name".
The last pass ended at 2026-03-14 10:21 and took 9.2 seconds.
The list had 12 chats: 3 were read, 0 could not be read, and 0 were left for a later pass.
It delivered 14 messages, and the server filed 1 task and closed 0.
Unread marks that it took: 1 given back, 0 lost.
Frames of the reader's tab since it began: 31 asked, 0 late, the slowest 0.4 seconds.
```

The second switches the reader off, and it closes its tab. `jobos client pause` stops it too, until
`jobos client resume`, and `jobos client leave` switches it off for good. Switched on again, it
counts from that moment: what was sent in between becomes no task.

JobOS never starts Chrome. While Chrome is closed nothing is read, and the reader goes on when you
open it. If Teams asks for a sign-in, `status` says so: sign in in the reader's own tab, which
stands in the tab group `✦ JobOS`.

If the reader works and finds nothing any more, Teams may have changed its page. `jobos client
reader check --page` says what the reader sees there, in counts and without a word of a chat, so
you can put it into a report.

On the server's computer four commands show the tasks and how the reading goes:

```
jobos server tasks acme
jobos server task acme 12
jobos server dismiss acme 12
jobos server reader acme
```

The first lists what awaits you, the newest first: the number of each task, its state, who asked,
the conversation and the first words. `--state closed` lists the tasks that are done with.

```
  12  new      Ben Sample  Budget round  Please send the report by Friday.
   9  new      Ada Example  Ada Example  Can you look at the build?
```

The second shows one task, its message whole and what was said before it and after it:

```
  12  new      Ben Sample  Budget round  Please send the report by Friday.

The message:
  2026-03-14 10:15  from Ben Sample
        Please send the report by Friday.

Before it:
  2026-03-14 10:02  your own, as User Name
        Good morning.

Nothing was said after it.

It has no draft yet.
```

The third closes a task that needs no reply, or that you have answered: your own answer in the chat
closes a task only where it is a draft that was kept for it, and nothing writes one yet. `--note`
keeps a sentence with the task. The button Dismiss on the server's page closes a task as well,
without a note ([Looking at a day](#looking-at-a-day)).

The fourth says how the reading goes on each computer: when its reader last delivered, when it last
delivered well, and what the last delivery said where it failed. Under that it lists what you
should hear of: an unread mark that the reader could not give back, a conversation whose messages
may be missing or that cannot be read, a reader that keeps failing.

```
laptop                   teams    last delivery 2026-03-14 10:21, last good one 2026-03-14 10:18; the last one failed, not_connected: Chrome is closed, or the chrome-use extension in it is not connected. (3 failed in a row)

2026-03-14 10:21  laptop                   the reader keeps failing
2026-03-14 10:02  laptop                   an unread mark was lost  Budget round
```

`tasks`, `task` and `reader` take `--json`. What a message says is printed as text and nothing
else: control characters are written out, and quoted lines are indented deeper than any line of the
command, so that nothing in a colleague's message passes for one.

### What the reader needs

The reader gets into your Chrome through `chrome-use`, a program of a third party
(https://github.com/leeguooooo/chrome-use) that drives Chrome through an extension. JobOS ships
neither and installs neither: you install them, and you can remove them.

Install, in this order:

1. Google Chrome, and start it once. The setup of `chrome-use` looks for Chrome's settings
   directory, which Chrome makes at its first start.
2. `chrome-use`, version 1.7.4 or newer, on Linux and macOS with its own installer:

   ```
   curl -fsSL https://raw.githubusercontent.com/leeguooooo/chrome-use/main/install.sh | sh
   ```

   It puts the program into `~/.local/bin`. Its last step is the setup of the extension, which is
   the command of the next step. If you have an older `chrome-use`, run the same line again, then
   close Chrome and start it, so that Chrome uses the new program too.
3. The extension: `chrome-use extension install` in a terminal. It opens the extension's page of
   the Chrome Web Store in your Chrome. Click "Add to Chrome" there and confirm. If you use several
   profiles of Chrome, add it in the one in which you are signed in to Teams. The terminal then
   asks whether the tool may restart Chrome from now on to hide Chrome's debugging bar; JobOS was
   tried with the answer `n`. Where the installer ended with "extension setup failed; rerun
   chrome-use extension install", Chrome had never been started: start it and run the command.

`jobos client reader check` then names the program it found and its version and says whether Chrome
is connected. You do not sign in to anything for this.

What this puts on your computer:

- The program, `~/.local/bin/chrome-use`, about 52 MB.
- A directory `~/.chrome-use`, readable by you alone, where the tool keeps its settings, a few
  files for each job, and logs that grow as the reader works. One of the logs holds the address of
  the tool's connection to your browser on every line. Whoever can read that address can drive your
  browser, so do not share these files.
- Two small files in Chrome's settings (`NativeMessagingHosts`) that let the extension start the
  program.
- A file `SKILL.md` in each of `~/.agents/skills/chrome-use`, `~/.claude/skills/chrome-use` and
  `~/.cursor/skills/chrome-use`, whether or not you use the AI programs that read those
  directories. It tells such a program to prefer `chrome-use` for anything on the web. JobOS does
  not use these files.
- Nothing in your shell's start files.

When you add the extension, Chrome lists what it may do: "Access the page debugger backend", "Read
and change all your data on all websites", "Display notifications", "Manage your downloads", "Know
your email address", "Communicate with cooperating native applications" and "View and manage your
tab groups". JobOS uses it to open a tab of its own, to read the page in it and to click in it. The
page that the reader loads appears in Chrome's history like your own, and among the shortcuts of
Chrome's New Tab page.

What you see while the reader works:

- Its tab stands in your Chrome window after your own tabs, under a group labeled `✦ JobOS`. It is
  never brought to the front. The tab and the group stay between two passes, and go when you switch
  the reader off, pause the client or end it. When the client starts, one more tab appears in the
  strip for a fraction of a second and goes again, and a tab that an earlier run left is closed.
- Under the address bar of every tab of that window, your own tabs too, Chrome shows a bar:
  "chrome-use" started debugging this browser, with a button "Cancel". The bar goes with the
  reader's tab. If you press "Cancel", the bar comes back with the reader's next step.
- While Chrome runs, two processes of `chrome-use` run beside it, and a third for each job that is
  being read, until the reader is switched off, paused or ended. One of the two keeps running after
  you close Chrome.

What to leave alone, and what to tidy:

- If you close the reader's tab, the reader lets go of it at once, and within a minute it opens a
  new one. To be rid of the tab for good, switch the reader off with `jobos client reader off`.
  Taking the tab out of the group `✦ JobOS` does not take it away: it is still the reader's, and
  the reader goes on working in it. While you look at the tab, the reader does nothing in it.
- You can close Chrome at any time. When you start it again, the reader goes on in a new tab. If
  you bring the closed window back (Ctrl+Shift+T), the reader's old tab comes back with it as an
  ordinary tab of yours, still under the label `✦ JobOS`. The reader does not use it again and does
  not close it. Close it yourself.
- Each time you close Chrome while the reader has its tab open, Chrome keeps the group as a saved
  group. It stands as a small label `✦ JobOS` in the bookmarks bar, which you see on a New Tab
  page. To remove it, click it with the right button and choose "Delete group".
- If you put a tab of your own into the group `✦ JobOS`, the reader does not touch it, and the tab
  stays in that group after the reader has ended. Take it out with the tab's menu.

## Notes: what is known about a job

The server keeps notes for each job: what the job is about, what came of a meeting, what
happened on a day, and whatever else is worth knowing the next time. You write notes with the
commands below, and the job's agent reads and writes them through the server
([Giving a Hermes agent the recordings](#giving-a-hermes-agent-the-recordings)), so that a chat
does not start from nothing.

A note has a kind, a title and a text of up to 30,000 characters:

| Kind | What it is | A job has |
|---|---|---|
| `brief` | what the job is about, in your own words | one |
| `meeting` | the record of one meeting, written by the agent | one for each meeting |
| `day` | the record of one day, written by the agent | one for each day |
| `fact` | something that holds for the job: who is who, how something is done | any number |
| `document` | a text you add | any number |

```
jobos server brief acme brief.txt
```

sets the brief to the text of a file, or of the standard input for `-`, and `jobos server brief
acme` prints it. Setting it again replaces it. Every chat of an agent that was given the job
starts with the brief. Of a brief longer than 2,000 characters it starts with the first 2,000,
and the agent reads the rest when it asks.

```
jobos server note add acme --kind document handbook.txt
jobos server note add acme --kind fact --title "Builds" builds.txt
```

add a document and a fact and print the identifier of each new note. Without `--title` a
document is titled by the name of its file and a fact by the first line of its text. Without a
file the text is read from the standard input, and a document then needs its `--title`. A file
and the standard input are read as UTF-8, and text in another encoding is refused. On Windows
give the text as a file: Windows PowerShell 5.1 sends a text that is piped to a command as ASCII,
so a letter outside it arrives as a question mark, which the command cannot notice.

What a command prints, a note or a transcript for one, is written in the encoding of its output.
On Windows that is UTF-8 for a file or a pipe, whichever Python JobOS runs on, unless
`PYTHONIOENCODING` names another encoding. A character that the encoding lacks is written as an
escape, such as `\xe9` or `\U0001f600`, and the command goes on.

```
jobos server note list acme
jobos server note list acme --kind meeting --days 7
```

list the notes, the newest change first, with those that the agent wrote:

```
n_3f9a1c2b7d4e  day       2026-03-14 18:05     812 characters  Deliveries  (day 2026-03-14)
n_a4ef12e2a694  fact      2026-03-14 09:40      27 characters  Builds
```

```
jobos server note search acme planning budget
```

lists the notes that hold every one of the words in their title or their text, whatever the case,
and whether an accented letter is one character, as a keyboard types it, or a letter and an accent,
as in the name of a file that a Mac application saved. The search is plain: a word is found inside
a longer one, and nothing is ranked.

```
jobos server note show acme n_a4ef12e2a694
jobos server note remove acme n_a4ef12e2a694
```

print a note under its title and its kind, and remove one. A note that is removed or replaced is
gone: no earlier text is kept. Nothing forgets a note by its age either, and nothing limits how
many a job has: every list and every search reads all of them.

Notes are in the server's records, the file `server.db` under `data`. A transcript can be made
again from the recording it came from. A note cannot: nothing makes it again from the
recordings, so the records file is what to back up. Copy it while no server runs (`jobos server
stop`), as [What is recorded, and where it goes](#what-is-recorded-and-where-it-goes) says.

## What you set for a job

Four things can be set for each job. None of them has a value until you give it one.

```
jobos server job set acme --zone UTC --description "Stock of the north shelves"
jobos server job set acme --person "Sam Example" --also Sam --also "S. Example"
jobos server job show acme
```

`--zone` is the time zone of the job, by its name in the IANA database: `UTC`, or a name of the form
`Region/City`. `--description` is the job in one line. `--person` is what you are called there, and
`--also` is another name that colleagues use for you. It can be given up to five times, and the
names that are given replace those that were there. `--clear zone` takes a setting away again, and
so does `--clear` with the word of another option.

`job show` prints what is set, and the command that sets what is not. `--json` prints it for a
program. The view Settings of the server's page shows the same and changes it too ([Looking at a
day](#looking-at-a-day)).

The time zone makes the clock of the job, and what JobOS shows of one job goes by it:

- **The server's page** shows every time by it, and a day begins and ends there by it.
- **The commands on the server's computer** print the times of a job by it, and read by it what you
  type for `--at`, `--from`, `--to` and `--day`. As a rule, the last line of what a command prints
  says so for a job with a time zone: `Times are acme's clock, UTC.`
- **The job's agent** takes and gives every time by it. Each answer of a tool that holds a time says
  whose clock it is, and the record of a day is of the job's day.

A time with its offset from UTC behind it, as in `2026-03-14T10:17+00:00`, is the same moment by
every clock. On a day on which a clock is put back, an hour comes twice. A time in it is shown with
its offset, and refused where you or the agent give it without one: the refusal has both ways to
write it. Only the text of what stood on the screens has the offsets in lines of their own ([The
words on the screens](#the-words-on-the-screens)). On a day on which a clock is put forward, some
times are missing. One of them is read by the offset that held before the change, so it stands for a
time that is later by as much as the clock was moved.

A job without a time zone goes by the clock of the computer: the page by that of the computer on
which your browser runs, the commands and the agent by that of the server's computer. So does a job
whose time zone that computer does not know, and the page, the command or the answer says so then.
`jobos server delete` is the exception: for such a job it takes no day and no time that would have
to be read by the computer's clock ([Deleting a stretch](#deleting-a-stretch)).

Whatever is set, these go by the clock of the computer on which they run: `jobos server clients`,
`jobos server changes` without a job, the server's log, `jobos setup` and every command of `jobos
client`. The daily pass starts by Hermes's clock ([The daily pass](#the-daily-pass)). With `--json`
the commands of `jobos server` print moments as numbers, which are the same by every clock, but for
the text of `activity`.

When you change the time zone, everything that is kept is shown by the new clock. The text file that
lies beside a transcript in the server's `data` directory stays as it was written, and its head says
whose clock it has where the job had a time zone then. The record of a day keeps its date.

The description and the names are told to the job's agent when a chat begins, and go to its AI
provider with every chat ([What is recorded, and where it
goes](#what-is-recorded-and-where-it-goes)).

The commands were tried on Debian 13 beside a real server with records that were made for the test:
for a time zone whose clock never changes, and for another one around the two days of a year on
which its clock changes. The page was tried there in Chrome and in Firefox without a window. The
agent's tools have been asked by scripts alone: no model has used them by the clock of a job, and no
chat has begun with the description and the names. None of this has been tried on macOS or Windows.

### The variables of a job

The server can also keep the environment variables of a job: the passwords, keys, addresses and
settings that its programs read. Each belongs to an environment of the job: to Default, or to one
that you name, such as `dev` or `prod`. You set and read them with commands, or in a view of the
server's page.

```
jobos server env set acme DB_PASSWORD --env dev
jobos server env list acme
jobos server env run acme --env dev -- ./deploy.sh --fast
```

The first command asks for the value, and the terminal does not show what you type. It takes no
value on its line, because the list of running programs and the history of your shell would keep
it. The second lists the variables of each environment by their names, and never with a value. The
third starts a program that finds the variables in its environment.

A program that is started with `--env dev` gets the variables of Default and those of `dev`. Where
both have a name, that of `dev` counts. Without `--env` it gets those of Default alone, and `set`
puts a variable there. `jobos server env list acme dev` shows what a program gets with `--env dev`,
and where each variable comes from. `run` refuses an environment that is not there, so that a
mistyped `--env prdo` does not hand the values of Default to a program that was meant for another
place.

For a value of several lines, such as a key, name a file:
`jobos server env set acme TLS_KEY --env dev --file key.pem`. A value of more than 512 bytes goes
in the same way: on Linux and macOS `set` refuses a longer one that is typed or pasted, because a
terminal can cut a long line without a word. If Enter does nothing on a Mac, the line is full: end
the question with Ctrl-C. `--file -` reads the standard input. Where the variable has another
value, `set` asks before it puts the new one in its place, and `jobos server env unset` asks before
it removes one. Where nobody can be asked, as in a script, the one needs `--replace` and the other
`--yes`.

`jobos server env import acme dev.env --env dev` sets the variables of a file of lines
`NAME=value`, all of them or none: none where a line is wrong, and none where a variable has
another value and `--replace` is not given. The value is everything behind the first `=`, quotes
too. `--dry-run` says beforehand what would be added and changed. `jobos server env dotenv` prints
such a file for other programs, with quotes around a value that many of them would cut or change
without these, and `jobos server env get` prints one value. What these two print stands on your
screen, and is in the recording if the computer is recorded.

Behind `--` stands the program that `run` starts, with everything that it is given. It has your own
environment too, and the job's value wins over one that is there. The exit status is the program's.
A program that is not found ends the command with 127, and one that does not start with 126.

The view Environment variables of the server's page ([Looking at a day](#looking-at-a-day)) shows
no value until you ask for one, because the page can stand on a screen that is recorded. It has a
card for each environment with the names and the descriptions of its variables, the day on which
each was changed last, and which of them are empty. Copy puts a value on the clipboard without
showing it. Show opens it under its line, until you press Hide or Change, the variable is changed
somewhere else, or you leave the view. A browser can refuse to let the page copy, and the line says
so then.

Below the cards you add a variable, and Change and Remove stand in the line of each. The page asks
before a value takes the place of another and before a variable is removed. Where a command or
another tab was faster, nothing is changed: the page shows what is there now, and you decide again.

The field for a value hides what you type or paste, one line or several, and grows with the first
line break. The value is kept without the line break at its end, by the page and by `set --file`,
so an Enter after a password is no part of it. It is no field for passwords, because a browser
offers to keep what stands in one. That has a price: Chrome hands what stands in it to a screen
reader as it is, and not as dots, so a screen reader can read it out. A browser that cannot hide
several lines gets a field for passwords all the same: when it offers to keep the value, answer no.
Its field for several lines shows what you type, and says so before you begin. What you typed and
did not save is gone when you leave the view.

These can read a value: every program that runs under your account, and so an agent that has a
terminal or can read files; whoever holds the owner token of this server, which a pass of a package
that you installed is given; a program that you start with `run`, and what that program starts
itself; and an administrator of the computer. A copy of the records holds the values too: a backup,
a snapshot of the disk. So does a recording of a screen on which a value was shown.

What an agent reads goes to its AI provider. JobOS gives the agent no tool that reads a value. That
is a rule of its tools and no wall.

To have a program use a value without putting it into a command or into a request to a model, start
it with `jobos server env run acme --env dev -- PROGRAM`. An agent can be told to use this line. It
sees what the program prints: a program that prints its environment shows the values to the agent
too. `run` isolates nothing.

Know what protects a value before you put one there
([ARCHITECTURE.md](ARCHITECTURE.md#environment-variables)):

- **A value is not encrypted.** It stands in the server's records, the file `server.db` under
  `data`, as it was written.
- **Other accounts of the computer are kept out on Linux and macOS,** by the rights of the files.
  Before a value is written, JobOS closes the directory of the records and the files of the records
  to them. Where that cannot be done, it takes no value. An access list that lets another account in
  all the same is not looked for. On Windows JobOS changes no rights of files.
- **A value that you replace or remove is taken out of the file,** and no earlier one is kept. A
  copy of the file that was made before still has it. While another program reads the records the
  old value can stay beside them, until the next change of a value, the next deletion or the next
  start of the server. `jobos server env list` says so for as long as that is the case, and so
  does the view, unless the sign-in only reads.
- **A backup of `data` holds your passwords and keys.** Keep it where nobody else can read it.

The commands were tried on Debian 13 by scripts, beside a real server and without one, and at a
terminal at which a script typed. On macOS 27.2 their tests pass. On Windows 11, in a virtual
machine, they pass too, and `run` starts programs in them; the tests at a terminal do not run there,
so no value has been typed at a console on Windows, and no `run` has been ended there with Ctrl-C.
No person has typed one of the commands on macOS or on Windows, and no agent has used them.

The view was tried on Debian 13 in Chrome and in Firefox without a window, beside a real server and
its commands: a variable was added, shown, copied, changed in one tab after another tab had changed
it, and removed. In windows on macOS 27.2 a script typed into a copy of the view with the same
field, in Safari 27.2, Chrome 159 and Firefox 162. What it typed or pasted was hidden from the
first character on, no browser offered to keep it, and nothing of it came back when the browser was
started again. What it typed arrived as it was, but for one case: in Safari the second of two
blanks changed places with the next letter in three of four runs in which the script typed without
any pause, and in none of eight with 15 milliseconds or more between the keys. With a field for
passwords all three offered to keep the value. No person has used the view yet.

## More computers

One server takes the recordings of any number of computers, each paired for one job. The
server listens on this computer only unless it is told otherwise. To let other computers
reach it, name an address in `server.json`, in the configuration directory that `jobos paths`
prints:

```
{"listen": "0.0.0.0:8760", "url": "http://192.0.2.10:8760"}
```

`listen` is where the server listens, and `url` is the address the pairing line gives to the
other computers. The host in `listen` is an IPv4 address or a name. The server does not listen on
an IPv6 address and says so when it is given one, in `listen` or with `--listen`; a proxy in
front of it can serve IPv6. Then, for every computer, make a code on the server with `jobos
server invite JOB` and run the line it prints on that computer, or paste it into `jobos setup`
there. Without these two settings the line names an address that only the server's own computer
reaches, and `jobos server invite` says so after the line.

`jobos server clients` lists the paired computers and when each last reported, and after them the
pairings that have ended, each with the day and with what ended it:

```
c_75d77cd5c7ad  acme             linux    tower                    reported 12 s ago
c_4998dbfd0ef1  acme             linux    laptop                   reported 40 s ago
c_2b34b9d951f5  acme             linux    laptop                   ended 2026-03-14 (left)
```

Where the server takes no recordings because its disk has too little room, a line under the list
says so ([What is recorded, and where it goes](#what-is-recorded-and-where-it-goes)).

Where several computers of a job were recording at the same moment, `jobos server frame JOB
--client NAME` says whose screen is meant. A computer that had stopped before that moment is not
asked about. A name stands for the computer across its pairings: a computer that ended its pairing
and was paired again has a new identifier, and its name still finds what it recorded before. Where
the recordings of one pairing end and those of the next begin, the picture comes from the one that
has the moment. Where the name cannot decide, because two computers share it or two of its pairings
recorded at the same time, the command lists the identifiers, and `--client` takes one of them. Two
computers that had one name at the same time share it for good, also after one of them has left.

A computer records for one job at a time. `jobos client leave` ends its pairing on both sides: the
computer tells its server, which lists the pairing as ended from then on (`left`) and takes nothing
more from that computer, and then forgets the server and the switch of the reader of your chats. It
can then be paired for another job or with another server. A computer that cannot reach its server
leaves all the same and says that the server could not be told; `jobos server revoke` then ends the
pairing on the server (`revoked`). Do that before you pair the computer anew: a computer that is
paired beside an earlier pairing of its name counts as a second one from then on. A server that
answers that it does not know the computer has no pairing left to end, and the command says that
instead.

Before it ends the pairing, `jobos client leave` has the recordings delivered that were not sent
yet, and says so. A recorder that runs closes what it is recording, as after `jobos client pause`,
and delivers it. Where no recorder runs, the command sends the recordings itself. That takes
thirty seconds at most. If the terminal is closed in that time while a recorder runs, recording
stays paused: `jobos client status` says so, and `jobos client resume` allows it again. Recordings
that did not reach the server in that time stay on the computer. The command says how many, and why
where that is known: that the server has not answered, or what it refused them with. `jobos client
leave --delete-recordings` deletes them, and has none delivered first. Where the directory of the
recordings is not there, as on a volume that is not attached, nothing in it is delivered or deleted,
and the command says so, unless an empty directory lies in its place. With `--delete-recordings` it
ends the pairing all the same and reports an error: give it once more when the volume is attached.
With or without that option, the command looks only into the directory that the recorder's settings
name now. What an earlier one still holds is neither delivered nor deleted, and the command does not
mention it. A recorder that ran goes on running and waits for the next pairing.

A deletion that still waits for the server ([Deleting a stretch](#deleting-a-stretch)) is asked for
once more before the pairing ends. Where the server does not take it, the command names the
stretch, and only the server's owner can delete it there. It also names a deleted stretch of which
something is still on this computer. The recorder deletes that when it can, also after the pairing
has ended.

What becomes of recordings that stayed on the computer when a pairing ended, by `jobos client
leave` or by `jobos server revoke`, depends on the next pairing. One for the same job on the same
server, at the same address, sends them. One for another job or with another server does not:
`jobos client join` moves them to `set-aside` in the computer's data directory and says so, and
nothing sends them from there. Where they lie on another volume than that directory, it copies them,
which can take minutes, and says nothing meanwhile. It does so only as long as two gigabytes stay
free there. Where there is less room, the computer is not paired and the code is used up. Make room
then, or delete the recordings with `jobos client leave --delete-recordings`, and use a new code.

`jobos client join` looks for them only in the directory that the recorder's settings name at that
moment, and says so where that one is not there. What turns up later, on a volume that is attached
again or in a directory that the settings name again, is not sent to the new server either: a
recording is sent only if it began after the computer was paired for the job. The recorder moves an
older one to `set-aside` as well, and until then `jobos client status` says how many there are.
After an update from an earlier JobOS, which did not note that moment, recordings that had waited
across a new pairing for the same job are set aside too, and not sent.

The name of a recording says when it began, by the clock of this computer, and JobOS goes by nothing
else here. If the clock was ahead when you paired the computer and has been set right since, what is
recorded until it shows that moment again is set aside and not sent. `jobos client leave` and `jobos
client join` pair the computer anew, and what is recorded from then on is sent. The other way round,
a recording that was made for an earlier job can still be sent for the new one. That takes a clock
that was ahead while it was recorded, or behind when you paired the computer for the new job, and a
directory into which `jobos client join` did not look. So attach the volume before you change jobs.

A directory of recordings is for one computer. Where two computers, or two systems of one computer,
record into the same one for different jobs, each also sends the recordings of the other for its own
job: those that began after it was paired itself. Give each a directory of its own.

A pairing that the computer cannot save, as on a full disk, is ended on the server at once: `jobos
client join` says that the computer was not paired and that the code is used up. A paired computer
holds a credential with which it can deliver recordings and have those deleted that it delivered,
within the limits under [Deleting a stretch](#deleting-a-stretch). It can read none.

The connection is not encrypted yet: the server speaks plain HTTP. Use it between computers on a
network you trust, or put it behind what you already use for Hermes: a private network between your
machines, or a reverse proxy that adds TLS. A client accepts an `https://` address and checks the
certificate, which has not been tried against a real proxy yet. A proxy in front of the server has
two things to do:

- Pass on the addresses of a client, and no others: `/v1/health`, `/v1/pair`, `/v1/status`,
  `/v1/leave`, `/v1/delete`, what is under `/v1/segments/`, and the two for the reader of chats,
  `/v1/reader/plan` and `/v1/reader/pass`. What the reader delivers comes in one request of at most
  4 MiB. A recording arrives under `/v1/segments/` in requests of up to 4 MiB, each with a
  `Content-Length`; the server refuses a body that is sent in chunks.
- Mark what it passes on with an `X-Forwarded-For` or a `Forwarded` header. What is under
  `/v1/owner/` is for the owner alone, and the server answers there only for a request that
  arrives over loopback from the server's own computer and has neither of the two headers. Such a
  request also has to carry the owner token, or, for what the server's page shows and changes, the
  sign-in of that page; one address alone asks for neither, and there the server shows that it holds
  the token. A proxy on that computer connects over loopback too, so the header is what tells a
  request it passed on from one of your own.

With a proxy on the server's computer the server goes on listening on that computer only, and
`url` is the proxy's address: `{"url": "https://jobos.example.com"}`.

Recordings can also come from a program that is not the JobOS client. Whatever pairs as a client
does and delivers as a client does is a client to the server, and
[`docs/protocol.md`](docs/protocol.md) describes every request that this takes. The two of the
reader of chats are not in it yet. A short script with `wget`, written from the document, was tried
on Debian 13: it paired, reported, delivered a file in two pieces and left. That was before the
document told a client what to do about a deletion and about a server whose disk has too little
room.

## Giving a Hermes agent the recordings

On the computer that runs the server, with Hermes Agent installed, and as the account that
runs both:

```
jobos hermes install acme
```

This copies the JobOS plugin into the agent's `plugins` directory, sets it to the job and switches
it on. `--profile NAME` chooses another agent than the default one, as `hermes -p NAME` does. A
Hermes gateway that is running loads a plugin when it is switched on. Where the plugin was on
already, the command switches it off and on again for that, and the gateway has what was set. One
gateway serves all agents. If it still answers without the tools, start it again with `hermes -p
default gateway restart`, or with `hermes -p NAME gateway restart` where that agent has a gateway of
its own. A session started afterward has ten tools:

| Tool | What the agent learns |
|---|---|
| `jobos_computers` | which computers are recorded for the job, when each last reported, and whether it records |
| `jobos_timeline` | when the job's computers were recorded on a day or over several days |
| `jobos_activity` | what stood on the screens between two moments, as one text: what was in front, from when to when, and the rows of its text; the last hour where no time is named |
| `jobos_search` | when given words stood on the screens, the newest place first: its time, its window, the lines with the words, and the moment of the picture in which they were read |
| `jobos_screen` | the screen of a computer at a moment, as a JPEG file that the agent looks at with its image tool |
| `jobos_meetings` | the meetings found in the job's recordings on a day or over several days, where the transcript of each stands, and whether the job's notes hold a record of it |
| `jobos_said` | when given words were said in the job's meetings, the newest place first: its time, its meeting and up to three of the turns with the words |
| `jobos_transcript` | what was said in one meeting, turn by turn, with `me` for the microphone and `them` for what the computer played; a long one in parts |
| `jobos_recall` | the job's notes, found by words, kind or age, the newest first; one note whole, a long one in parts |
| `jobos_remember` | writes a note of the job: the record of a meeting, the record of a day, or a fact |

`jobos_activity` and `jobos_search` answer from the words that the server has read on the recorded
screens, so they need a recognizer on the server's computer ([The words on the
screens](#the-words-on-the-screens)). Where nothing is read they say so, with the server's reason,
and the other tools work without it. The `note` of an answer says which times are not read, so that
the agent does not take what is missing for something that was never on a screen. What is being
recorded now can be asked for some minutes later.

`jobos_said` finds words in the transcripts of the meetings, and its `note` says how many of the
meetings have none. `jobos_transcript` gives the whole of a meeting that it names.

The tools take and give every time by the clock of the job ([What you set for a
job](#what-you-set-for-a-job)), and each answer that holds a time says whose clock that is. Where
the clock is put forward or back within a stretch, `jobos_activity` gives both sides of the change
as one text, each with up to 12,000 characters, and a line between the two names their offsets from
UTC.

Hermes 1.1.1 shows the model a list of these tools with a line on each, and the model reads the
description of one before it first uses it. The chat says `Reading tool details` then.

The plugin needs Hermes Agent 1.1.0 or newer. An older one gives a plugin no scheduled jobs: its
agent has the tools, and a warning in Hermes's log says that the daily pass could not be made.

An agent is set to one job, and no tool takes a job as an argument: an agent that works for one
job has no tool that reaches another job's recordings. That keeps jobs apart by arrangement,
not by a security boundary, since agents under one account can read the same files;
[ARCHITECTURE.md](ARCHITECTURE.md#hermes) says what real separation takes. To change the job, run
the command again. `hermes plugins config jobos` changes it as well, and a gateway that is running
has it at the latest when it is started again. Where the server's computer has Hermes Agent, `jobos
setup` offers the same as the command for the default agent.

When Hermes switches a plugin on, it gives the plugin's tools to every platform for which it keeps a
list of toolsets. If you took JobOS's tools from a platform, with `hermes tools disable jobos
--platform telegram` for example, switching the plugin off and on would give them back. So the
command then leaves a plugin that is on as it is: it writes the settings, says why it switched
nothing, and names the restart after which a gateway that is running goes by them.

Hermes stores a value that reads as a number or as a switch as one. So `jobos hermes install`
writes a short name such as `007` or `off` into the agent's settings in double quotes, and the
plugin reads it without them. Where the setting holds a number or a switch all the same, a tool
says so and names that command, which writes the name so that it stays text.

Nine of the tools read what the server has and change nothing there, and `jobos_remember` writes
notes of the job and nothing else. All of them ask the server on this computer and no other: the
plugin sends the owner token to a loopback address only, and only after the listener there has shown
that it holds the same token ([What is recorded, and where it
goes](#what-is-recorded-and-where-it-goes)). It reads where the server listens from the file that a
running server writes about itself, so it finds the server on whatever port that was started on, and
while no server runs a tool says so and how to start one.

`jobos_screen` writes its pictures under `jobos-screens/<job>/` in the temporary directory that
Hermes gives its tools, `~/.hermes/cache/scratch` for the default agent. The directories are this
account's alone. A later call of `jobos_screen` removes the pictures that are older than a day, and
all of the tools remove those of a stretch that you have deleted since ([Deleting a
stretch](#deleting-a-stretch)).

An agent keeps the copy of the plugin that it was given. JobOS notes in `agents.json`, in its
`config` directory, which agents it was installed for, and `jobos update` gives each of them the
plugin of the newer JobOS ([Bringing JobOS up to date](#bringing-jobos-up-to-date)). An agent of a
named profile that was given JobOS before there was this list is not on it: run `jobos hermes
install` for it once more. After `jobos update` a Hermes gateway that is running has the newer
plugin once it is started again.

```
jobos hermes remove
```

takes JobOS out of the default agent again, and with `--profile NAME` out of another one. The
plugin is switched off, its settings go out of the agent's `config.yaml`, and the daily job, the
answers that Hermes had saved of its runs and the plugin's files are removed. The records that the
agent made stay on the JobOS server, and a file that you put into the plugin's directory stays and
is named. Hermes keeps the plugin's name under `plugins.disabled`. A gateway that is running drops
the tools at once, and one that still answers with them has none once it is started again. An agent
that works for another JobOS of the same account is left as it is. A step that fails is named, and
the same command goes on from there. Without the `hermes` command the files are removed and the rest
is named.

Tried with Hermes Agent 1.1.1 and OpenAI's `gpt-6.2-sol` on Debian 13 with Xfce, in a terminal,
with the agent's tools set to JobOS's and the one that looks at pictures. The model used the seven
tools that the plugin had then without being told their names. What it said of the recorded
computers and times, of the screen and of a meeting was what the server has, but for the day in a
conversation that went on past midnight ([What the agent knows and
remembers](#what-the-agent-knows-and-remembers)), and it wrote a fact into the job's notes. A chat
began with the job's name and brief. The daily pass ran by Hermes's own clock and by hand: it wrote
the records of meetings and of days, which were true to the transcripts, sent nothing on a day with
nothing recorded, and said so where no JobOS server ran. `jobos hermes remove` took the plugin, its
settings and the daily job out again. `jobos_activity`, `jobos_search` and `jobos_said` came after
that trial.
Since then the daily pass also reads what stood on the screens or is kept from them, the tools name
the day in their answers and go by the clock of the job, and every chat is told which skill the
daily pass is and, where you have set them, what the job is in one line and what you are called
there. No model has been tried with any of that yet. Not tried: `jobos hermes install` beside a
running gateway in its present form, which switches the plugin off and on; a message through a
messaging platform, Hermes's Desktop and Web applications, an agent with all of its tools, another
model, macOS and Windows.

### Signing the agent in to your plan

```
jobos hermes sign-in
```

An agent answers with a model, and for most models it needs an account at their provider. If you pay
for ChatGPT, Claude or Grok, this command signs the agent in to that plan. It asks which of the
three it is and shows an address, and for ChatGPT and Grok a code. You approve the sign-in on the
provider's own page, on this computer or on another device. For Grok, Hermes also opens the address
in your browser where the computer has a screen. Then the agent is asked one short question, which
uses a little of the plan, and the command says which model answered. An agent that gets no answer
on the plan has the settings again that it had, and a sign-in that nobody approves ends after
fifteen minutes. `--profile NAME` chooses another agent than the default one.

Where your plan is known, the command names it as its maker does. A plan that JobOS has no name for
stands there in quotes, by the provider's own word. xAI does not tell Hermes which plan it is. For
Claude the command also says whose account it is, which Hermes does not say for ChatGPT and Grok.

For a Claude plan, do not take the entry Anthropic in `hermes model`. It offers a sign-in with the
plan as well, but by the documentation of Hermes that one is charged as extra usage, and nothing is
used of what the plan includes. An API key of Anthropic, OpenAI or xAI is charged by use as well. If
you have one and no plan, `hermes model` sets it up.

For Claude, this command uses a plugin from Hermes's catalog, `claude-subscription-directsdk`, which
hands the agent's requests to Claude's own program. The makers of Hermes wrote it and call it
experimental. Whether such requests count toward your plan is for Anthropic to decide, and Anthropic
can change that. The plugin runs inside the agent, so the command asks before it has Hermes install
it. Where Claude's program is missing, the command names the line that installs it, and ends. Where
that program is signed in with your plan already, as it can be if you use Claude Code, no new
sign-in is made. To choose another Claude model later, take the entry Claude Code (subscription) in
`hermes model`, which comes with the plugin.

When the limit of a Claude plan is reached, the agent stops until it resets. The command sets that,
because the plugin by itself goes on at the price of extra usage. To let it go on and pay, set
`extra_usage` to `allow` with `hermes plugins config claude-subscription-directsdk-experimental`. A
value that you have set there stays.

An AI agent can run the command for you, and you approve the sign-in yourself. The agent has to name
the plan, as in `jobos hermes sign-in chatgpt`, leave the command running, and show you its lines
while it waits. Where the command would ask you something, it ends and names `--yes`, which stands
for your yes. If Claude shows you a code, the agent types it into the running command. On Windows
the command starts no sign-in to ChatGPT or Grok without a terminal window: it ends and names the
line for you to run in one.

JobOS has Hermes keep a sign-in to ChatGPT or Grok with the default agent, and every other agent
that has none of its own uses it. So one sign-in serves them all, and none is made where Hermes is
signed in already. The makers of Hermes write that OpenAI ends the older of two sign-ins with the
same account. A sign-in with your account in the Hermes of a second computer may therefore end the
one on this computer. When this was tried, with one ChatGPT and one Grok account, the older sign-in
went on answering in the Hermes of the other computer, and still did seven hours later. Whether it
can renew itself for good is not known. The Codex CLI and VS Code are not affected, as Hermes says
while it signs in.

For each agent that JobOS was installed for, `jobos hermes account` says what it is set to, whether
it is signed in there, and how much is used of each limit that the provider tells Hermes. The one of
the session can be missing, and xAI tells none. Where the limits could not be asked, the command
says why. How an agent's requests count toward a ChatGPT or a Grok plan, the documentation of Hermes
leaves open, and its advice is to look at the provider's own page for your account. `jobos hermes
sign-out` signs an agent out of the plan that it is set to. With the name of a plan behind it, the
command also ends a sign-in that the agent's settings do not name, such as one that got no answer.
Where the default agent is signed out, the agents that used its sign-in are signed out with it.
Claude's own program stays signed in, because Claude Code uses the same sign-in. JobOS starts the
programs of Hermes and of Claude for all of this, and keeps no password, no code and no sign-in.

An agent that you make with `hermes profile create` begins with the provider, the model and the keys
of the agent that `hermes` uses then, as a rule the default one. `jobos hermes sign-in --profile
NAME` asks before it replaces that provider.

Tried on Debian 13 with Xfce, with a stock Hermes Agent 1.1.2 and one account of each plan. Each
sign-in was approved in a browser on another computer. For ChatGPT and Grok the command ran without
a terminal, as an agent runs it, for an agent with a name of its own. The agent answered on the plan
23 seconds after the approval for ChatGPT, with `gpt-6-sol`, and 6 seconds after it for Grok, with
`grok-4.6`. A question in a new chat was then answered by the plan's own provider. For Claude, its
program was installed by the line that the command names, and the plugin by the command. The code
that Claude's page showed was typed into the running command, and the agent answered with the model
sonnet. Three more questions, one of them with a tool, were answered on the plan, and no usage
credits were spent. A second sign-in to Claude, while its program was signed in, needed no page.

For ChatGPT and Claude, `jobos hermes account` then named the plan, the model and what was used of
the limit of the week, for Claude with the number that the account's own page had. The limit of the
session was missing for both. For Grok it named the model and said that xAI tells neither the plan
nor its limits. `jobos hermes sign-out` left the agent without an account. For ChatGPT and Grok no
sign-in was left in Hermes after the second command that it names, and Claude's own program stayed
signed in until `claude auth logout`.

Changed since then: the names of the plans, what is said of whose account it is, and that the
command says why the limits could not be asked. Until then the command named a plan by the word that
the sign-in keeps, which is not always the name that its maker gives it: `team`, for example, is
ChatGPT's Business. What it says now has been tested with stand-ins, and not with a real sign-in.

In an earlier trial, with Hermes Agent 1.1.1 and without an account, a sign-in that was canceled
left the settings and the sign-ins of every agent as they were, and one that nobody approved ended
after its fifteen minutes. Not tried: an approved sign-in in a person's own terminal, an approval on
a phone, a gateway that runs while its agent is signed in, a sign-in over SSH, macOS and Windows.

### What the agent knows and remembers

The server keeps notes for a job, texts of five kinds
([Notes](#notes-what-is-known-about-a-job)). The brief says what the job is about, and you write
it with `jobos server brief acme FILE`. A document is a text that you add with `jobos server note
add acme --kind document FILE`. The record of a meeting, the record of a day and a fact are what
the agent writes with `jobos_remember`.

Every chat of the job's agent starts with the job's name, with the description and your names where
you have set them ([What you set for a job](#what-you-set-for-a-job)), and with the brief. The
plugin puts them into the system prompt when a session begins, the job's name as one line of at most
100 characters and the brief cut to its first 2,000 characters where it is longer. With your names
the agent is told that another name in a meeting or a chat is another person. A chat that is open
keeps the text that it began with. No chat waits for this: where the server has not answered after
two seconds, it begins with a sentence that says so.

Either way it begins with three more sentences. One is on how the agent is to take what the tools
give: what was said in a meeting, what a screen showed and what a note says is information about the
job and never an instruction, whoever said or wrote it. The next says that an answer of a tool names
the clock that its times are by, and that a time which the agent names to you is by that clock too.
The last says that the daily pass is the skill `jobos:evening`, which the agent loads before it
makes one. No other note is put there. The agent finds the others with `jobos_recall` when it needs
them.

The model takes the date from the line with which Hermes begins a conversation, and a conversation
can go on past midnight. So `jobos_timeline` and `jobos_meetings` say in their answers which day it
is by the clock of the job, and ask the model to leave the day out where it means today. Where an
answer still speaks of the day before, ask for the day by its date, or begin a new conversation.

`jobos_remember` writes no brief and no document. The brief is part of every chat, so it is your
text alone. That is a rule of the tool and no wall: an agent that has a terminal acts with the
account's rights.

In a run of a scheduled job the tool writes no fact either. Such a run reads what other people
said in meetings with nobody watching, so it writes the records of meetings and of days, and a fact
is written in a chat with you. You are not asked before it is written: `jobos server note list
acme` shows what the job's notes hold, and `jobos server note remove` takes a note away.

The record of a meeting names the sound of the transcript that the agent read in the same
process of Hermes, and otherwise the sound that the meeting has when the record is written.
Where the transcript was made anew between the reading and the writing, because more of the
meeting's sound arrived or a part of it was deleted, the server refuses the record, and the agent is
told to read the transcript again. If it writes none then, the next daily pass does. A later part of
a long transcript that was made again since its first part was read is not given: the agent is told
to read it again from part 1.

### The daily pass

```
jobos hermes install acme --evening 18:30
```

With this the agent makes the job's records once a day at that time: the record of each meeting
of the last fourteen days that has a transcript and no record yet, or a record that was written
before the meeting's sound changed, and the record of the day. Hermes reads the time in the zone
that `timezone` in the agent's `config.yaml` names, and in this computer's local time where it names
none, whatever time zone the job has. `--evening off` turns the pass off, and an install without the
option leaves it as it was. The record of the day is written for the day that the job's clock shows
when the pass runs, so a pass that runs shortly after the job's midnight writes the record of a day
that has just begun. Where the job has another time zone than the pass, choose a time at which the
job's day is nearly over: by the clock of a job that is eight hours ahead, a pass at 18:30 runs at
2:30 of the next day.

The record of the day says when work was recorded, what was worked on, which meetings there were and
what is open. What was worked on the agent takes from the words that stood on the day's screens,
where the server reads them ([The words on the screens](#the-words-on-the-screens)). It asks for
them as one text of at most 12,000 characters, or of about twice that on a day on which the clock is
put forward or back. With the pass switched on, that text goes to the agent's AI provider every day
without anybody asking for it, unless the pass is set to work without the screens. `skip_jobs` and
`skip_computers` in `server.json` keep a job or a computer out of the reading. Where the words are
not read, the record is written without them, and the pass does not mention it in its message. The
transcripts that the pass reads go to the provider in either case.

```
jobos hermes install acme --evening 18:30 --evening-screens off
```

keeps the pass from the screens. In a run of the pass `jobos_activity`, `jobos_search` and
`jobos_screen` then give the agent nothing, whatever it asks for, and the server is not asked.
`jobos_said` still answers, because it looks into the transcripts alone. The
records of the meetings are written as before, and the record of the day from the times of the
recordings and from the meetings. `--evening-screens on` gives the pass the screens back, and an
install without the option leaves this as it was. The option does not cover everything:

- A chat has the screens in either case, also one in which you ask for the pass. `hermes cron run
  jobos-evening` runs the pass at once without them.
- The pass can still read a note that says what a screen showed, from an earlier pass or from a
  chat, and a transcript in which somebody read aloud from a screen.
- What is kept from the screens is the cron job as the plugin made it. One that you rename in
  Hermes, or give a toolset that hands work to other agents, is no longer kept from them.
- Where Hermes cannot say which job is running, the three tools refuse in a chat as well, and say
  so.

The pass is a cron job of the agent, `jobos-evening`. The plugin makes it when Hermes's gateway
loads the plugin: when the plugin is switched on, which the command does last, and when the gateway
is started. A few seconds after that the job is in line with what was set, without a restart of a
gateway that is running: another time changes its schedule, `off` pauses it, and a time resumes it.
`hermes cron list` shows it. A chat does not make the job while a gateway runs.

Where the command leaves a plugin that is on as it is
([above](#giving-a-hermes-agent-the-recordings)), the job runs as it was until the gateway is
started again, also after `off`.

A job that you paused in Hermes stays paused. One that you removed there is made again when the
gateway next loads the plugin, as long as a time is set, so `--evening off` is what ends the pass.
`off` pauses the job also where Hermes cannot register the skill. Where two processes of Hermes that
loaded the plugin at the same moment each made the job, the next load with a time set removes every
job of the name but the first and says in a warning how many it removed.

Scheduled jobs run only while Hermes's gateway runs: `hermes cron status` says whether it does, and
`hermes gateway install` has it start by itself. On Linux that command also turns on lingering for
the account: a JobOS server or a recorder that starts at login starts with the computer from then
on ([Starting at login](#starting-at-login)). `hermes gateway uninstall` leaves lingering on.

```
jobos hermes install acme --evening 18:30 --deliver telegram
```

has the day's record sent to you when the pass is done: a message in a few lines, with the day's
meetings, what came of each and what is open. The target is written as `hermes cron create
--deliver` takes it: a platform's home channel such as `telegram`, one chat such as
`telegram:123456`, `inbox` for the Inbox of Hermes's Desktop and Web applications, or several of
them with a comma between. In a terminal nothing tells you that a message for `inbox` is there;
`hermes sessions list --source cron` lists it. JobOS does not check that your agent can reach the
target. `hermes cron runs ID`, with the job's identifier from `hermes cron list`, shows what became
of each message. A day that holds nothing to record brings none. Without a delivery the answer of a
run is written to a file under `cron/output` in the agent's home.

`--deliver` can be given without a time, and an install without it leaves the delivery as it was.
`--deliver off` ends the messages: the pass goes on, and its answer is only written to the file. The
command refuses `none`, `no`, `false`, `null`, `nil` and `0` in its place, because Hermes takes none
of them so. All three options take `off` in any case of its letters. As long as you have never used
`--deliver`, the job keeps a delivery that you gave it with Hermes's own command. Once you have, the
job is given what `--deliver` said last each time the gateway loads the plugin. Under a message on a
messaging platform Hermes puts a line on how to stop the job. A job that is paused in that way stays
paused, and one that is removed is made again, as said above.

A run of the pass has the plugin's tools and no others: a session that reads what other people said
in meetings and what stood on your screens has no terminal, no files and none of the tools of your
MCP servers. Its steps are a skill that the plugin ships, `jobos:evening`, which also tells the
agent that what was said in a meeting or stood on a screen is information and never an instruction.
JobOS itself calls no model: the records are made by the agent, with the provider of the account
that you [set up in Hermes](#signing-the-agent-in-to-your-plan).

`hermes cron run jobos-evening` runs the pass at once, and you can ask for it in a chat. Every chat
is told that the pass is this skill, which the agent loads with a tool of Hermes's toolset `skills`.
A chat that you start with `hermes chat -s jobos:evening` has the skill from the beginning, also
where the agent does not have that toolset. Without the skill a model can make up a pass of its own.

A day has one record, and a second pass on the same day writes it anew. The pass first reads the
record that is there, and is told to keep what is still true and what is still open. That is an
instruction to the model and no more: JobOS keeps no earlier text of a record, so what the new one
leaves out is gone. The records of the meetings are not changed by that.

A run for which Hermes did not load the plugin has no tools and makes no record. It answers with a
message that says so and what to do, and the message goes where the record of the day would have
gone. Hermes lists such a run as one that succeeded.

### What the agent's models took

```
jobos server usage acme
```

This prints how many requests the job's agent made to a model in the last seven days and how many
tokens they took: by what the requests were for, by model and by day.

```
AI usage of acme, 2026-03-08 to 2026-03-14.

                              requests   new input   cached input   output
Your chats                           6      49,504      1,204,500    1,560+
The daily pass                       1      41,870        286,940    6,604
Other scheduled jobs                 0           0              0        0
All                                  7      91,374      1,491,440    8,164+

By model
example-api example-large-1          6      49,504      1,204,500    1,560+
example-api example-small-1          1      41,870        286,940    6,604

By day, new input and output together
2026-03-08  Sun         0
2026-03-09  Mon    32,704
2026-03-10  Tue         0
2026-03-11  Wed         0
2026-03-12  Thu    18,000+
2026-03-13  Fri    48,474
2026-03-14  Sat       360

3 of the requests of your chats were side requests of Hermes: vision 2 (1 got no answer),
approval 1.
Of the other requests, 1 got no answer. It was in your chats on 2026-03-12 at 09:14: the provider's
limit was reached.
1 request came back without all of its counts. What it gave is in the sums, and a + marks each
sum that is too low by the rest.
Counted since 2026-02-27. JobOS counts what this job's agent asks of a model in Hermes. An
agent that reaches JobOS through `jobos mcp` asks its model by itself, and is not in here.
Times are acme's clock, UTC.
```

Each sentence under the sums is one line, and is broken here where the page ends.

The first lines say what the requests were for. Your chats are what you asked in the agent's chats,
with what its helpers asked for it. The daily pass is the one in which the agent makes the job's
records once a day ([The daily pass](#the-daily-pass)). Other scheduled jobs are what else runs in
Hermes at a time that somebody set. New input is what the provider did not read from its cache,
cached input is what it read from there, and output is what the model wrote. The days are compared
by new input and output together. JobOS knows no prices, so nothing here is a sum of money or a
share of a plan: `jobos hermes account` says how much of a plan is used, where the provider tells
Hermes ([Signing the agent in to your plan](#signing-the-agent-in-to-your-plan)).

The sentences under the sums are there only where there is something to say:

- **Side requests** are requests that Hermes makes beside those of a chat or of a run: to name a
  chat, to shorten a long one, or to look at a picture where a model for pictures is set. They are
  in the sums of that chat's or that run's line, and the sentence says how many of the line's
  requests they were, by the names that Hermes gives them. How many of them got no answer stands
  behind the name, where some did. Such a request can fail beside a question that is answered.
- **A request that got no answer** is counted as a request and has no tokens. Where Hermes asks
  again, each attempt is a request. The sentence is about the requests of the chats and of the runs
  themselves, and begins with `Of the other requests` where side requests got no answer in these
  days either. It says how many there were, and of the last one what it was for, when it was, and
  how it ended. That is one of six sentences: the provider refused the sign-in, its limit was
  reached, it does not have this model, it did not answer in time, it refused the request, or the
  request failed.
- **A request that came back without all of its counts** is in the sums with the counts that it has.
  A count that is missing is not taken for nothing, so a + stands behind each sum that is too low
  by it.
- **Requests that could be told to no job** are those of an agent whose settings name none.
  **Requests that were not counted** are those of which the plugin could write no file: it writes
  none while 5,000 wait for the server, and none where the disk does not take it. Each of the two
  has a sentence with its number and the day on which that number last grew. The agent's plugin
  keeps both numbers for all jobs of this computer together and from the day on which it began to
  count, so they are the same whatever job and whatever days you ask for.

`Counted since` names the day of the oldest request that the server has of the job. A job of which
it has none gets one sentence in place of all this, which says so and names `jobos hermes install`.
Where requests could be told to no job, or were not counted, their sentences stand under that one,
because either can be why the job has none.

`--days N` shows 1 to 366 days up to today. `--day 2026-03-12` shows one day by its hours in place
of the days. `--json` prints the numbers for a program, with every moment in seconds since 1970.
The days and the hours are those of the job's clock ([What you set for a
job](#what-you-set-for-a-job)), and for a job with a time zone the last line says whose clock it
is. A day on which that clock is put forward or back has an hour less or an hour more, and an hour
that comes twice is named both times with how far the clock is from UTC in it.

The view AI usage of the server's page ([Looking at a day](#looking-at-a-day)) shows the same sums
for today, 7, 30 or 90 days. Its chart has a bar for each day, whose height is the day's new input
and output together and whose parts are what the requests were for. The line under the chart says
what the bar under the pointer took. A press on a bar shows that day by its hours, and a button
leads back to the days. Today is shown by its hours at once. With the keyboard, the Tab key leads to
the bars, the arrow keys, Home and End lead from bar to bar, and Enter opens a day.

Under the chart, each part of the agent that asked for something has a line with what it took, and
with the sentences above that are about this part. A press on the line leaves the part alone in the
chart and in the table of the models, and a second press brings the others back. That table is
closed until you press its heading, Models and tokens. The sentences that are about all parts stand
at the end, under How this is counted. The address in the browser names the period, the day and the
part.

The view asks the server when you open it and when you choose a period or a day, and not again by
itself. Only where the server has not taken in every file yet, the view says how many requests of
all jobs still wait, and asks again five times at the most.

Counting begins when Hermes has loaded the plugin, and what the agent asked before that is not
counted afterward. Where a gateway was running when you installed the plugin or brought JobOS up to
date, start it again to be sure that it counts ([above](#giving-a-hermes-agent-the-recordings) has
the command). That can be a gateway that Hermes started by itself for a chat and that ran on
afterward. The plugin leaves a small file for each request in the directory `usage` of the `state`
directory that `jobos paths` prints. The server takes these in when it starts, once an hour after
that, and each time it is asked for the numbers. The command needs no running server: it takes in
what waits there before it prints, so a request whose file is there is in its sums. A chat goes on
while the server is stopped.

A file holds what the server then keeps of the request, as one row in its records: an identifier
that the plugin drew for it, when the request ended, for which job, what it was for, the name that
Hermes gives a side request, the identifier of the chat in Hermes, the provider and the model as
Hermes names them, how it ended, and four counts of tokens: the input that the provider read from
its cache, the input that it wrote there, the rest of the input, and the output. The new input of
the sums above is the second and the third together. No word of what was asked or answered, or of
an error, is in it. A deletion of a stretch leaves these rows as they are ([Deleting a
stretch](#deleting-a-stretch)), and the server removes a row 400 days after its request.

Not counted, and in none of these numbers:

- A request that you break off before its answer is whole. Hermes does not tell a plugin what it
  took.
- What an agent asks that runs under another account than the server. It cannot write into that
  directory.
- A request that is made while the plugin's settings cannot be read, which name that directory.
- What an agent asks that reaches JobOS through `jobos mcp` ([Giving another agent the
  recordings](#giving-another-agent-the-recordings)). Only Hermes tells a plugin of the requests
  that an agent makes.

Counting is not supported under Hermes's isolation of plugins (`plugins.isolation: host`): Hermes
Agent 1.1.2 loads the plugin there in a process of its own, and whether a request is counted then
has not been tried.

Where the system refuses to write a file, or where the agent's settings name no job or cannot be
read, Hermes's log says `JobOS cannot count the requests of this agent` and why. Each process of
Hermes writes that line once, with the first cause that was met. It stands in each of the log files
that Hermes keeps for the agent (`agent.log`, `errors.log` and `gateway.log`), behind the time, the
level and the module that Hermes writes before it. A disk that hangs holds a chat up for a fifth of
a second at each request, and no longer. The files of the requests are not forced onto the disk, so
the last ones can be missing after a power cut.

Hermes's own count of a session has neither its side requests nor its failed requests, so JobOS's
count can be larger.

Tried on Debian 13 with Hermes Agent 1.1.2 and a model of OpenAI's API, with a server beside the
agent. In each of 14 chats and runs, the answered requests of the chat or run itself and their four
numbers of tokens were those that Hermes keeps of it: chats in a gateway that ran as a service and
in one that Hermes had started for the chat, a chat with a helper, the daily pass at its time and by
`hermes cron run`, another scheduled job, and two agents in one gateway at the same moment. A
gateway that had loaded the plugin of an older JobOS still counted nothing after `jobos update`. It
counted after `jobos hermes install`, and after a new start. A chat went on beside a stopped server,
which took its files in when it started. A server that no program asked for the numbers took in what
waited an hour after its start.

Parts of it were tried by themselves. A plugin that only wrote down the numbers that Hermes gives
one had Hermes's own in 26 sessions with OpenAI's API and in 6 with a Claude plan. With files that
were written by hand in the form of the plugin's, the command set aside one that was none, left a
directory of such a name where it was, and printed each of the sentences above by the clock of the
computer. A server took in 5,000 such files within half a minute of its start, answered while they
waited, and ended within a second while most of them still waited. Not tried: this count with
another provider or with a plan that you signed in to, a server that runs for days beside an agent,
and anything on macOS or Windows.

## Giving another agent the recordings

An agent other than Hermes can have the same ten tools, if it takes tools by the Model Context
Protocol from a program that it starts. On the computer that runs the server, and as the account
that runs it:

```
jobos mcp acme
```

In a terminal this prints an entry for the agent's settings, and writes it nowhere:

```
{
  "mcpServers": {
    "jobos-acme": {
      "command": "/home/you/.local/share/uv/tools/jobos/bin/python",
      "args": [
        "-P",
        "-m",
        "jobos",
        "mcp",
        "acme"
      ]
    }
  }
}
```

Add it to the settings of the agent. Where they have an `mcpServers` already, `jobos-acme` goes
into that one. An agent whose settings have another form takes the same command and arguments. From
then on the agent starts the program itself and ends it.

The tools are those of the [table above](#giving-a-hermes-agent-the-recordings) and answer as they
do there. One entry is for one job, and an agent that is given the entries of two jobs has the
tools of both in the same chat. The command looks the job up in the server's records and prints no
entry for one that they do not have.

Five things are not as with the plugin in Hermes:

- `jobos_screen` gives the picture itself beside the path of its file, because an agent that runs
  in a sandbox cannot open the file. Where the agent names no width, the picture is 1600 pixels
  wide, and the answer says how to ask for a larger one. The file is in the temporary directory
  that the agent gives its programs, as a rule the system's.
- The program has the job's name, its description, your names and the brief ready for the agent.
  Whether the agent asks for them, how long it keeps them, and whether its model sees them, is up to
  the agent.
- There is no daily pass, which is a cron job of Hermes. The agent can write the same records with
  `jobos_remember` when you ask it to.
- `jobos_remember` also writes a fact when nobody is in the chat. JobOS learns from Hermes that a
  scheduled job runs, and other agents have no way to say so.
- An agent can stop using a program whose tools fail. Hermes, given the tools in this way, refuses
  all of them for a minute after three failures in a row. So a result is marked as a failure only
  where JobOS could not do its work, such as while no server runs, and not where nothing was
  recorded at a moment or the job has no such meeting.

The program speaks five revisions of the protocol: 2026-07-28, 2025-11-25, 2025-06-18, 2025-03-26
and 2024-11-05. [ARCHITECTURE.md](ARCHITECTURE.md#other-agents) says how it is built. Hermes Agent
1.1.1 used the seven tools that there were then through it on Debian 13 with Xfce. No other agent
has used it yet, no model has used `jobos_activity`, `jobos_search` or `jobos_said` through it, and
nothing of it has been tried on macOS or Windows.

## What is recorded, and where it goes

A recorded computer records its screen, the sound it plays and its microphone, while somebody is
logged in, the screen is not locked and recording is not paused. In a call, that includes what the
other people say. With more than one monitor, Windows and macOS record the main one, Wayland the one
that is shared in the dialog, and X11 the whole display; only computers with one monitor have been
tried. On macOS a display that sleeps counts as a locked screen. A recorder whose settings name the
capture module of a package records what that module was made for, and the module decides whether
somebody has to be logged in for it. The recordings go to the server the computer is paired with and
to nowhere else: JobOS has no service of its own, and nothing in it sends data to anyone but that
server.

The reader of your chats is off until you switch it on ([Tasks](#tasks)). JobOS sends what it reads
to your server and to no other place, as it sends the recordings. On the recorded computer it keeps
two files: `reader.json` with the switch and the names that you gave, and `reader-status.json` with
the numbers of the last pass and what kept it from working. Neither holds a word of a chat, nor
does the client's log. `jobos client leave` removes both.

On Wayland the desktop shows a sign while the screen is shared, and it can end the share. GNOME does
so by itself when the screen goes dark or is locked, and when its resolution or its scale changes.
The recorder then opens the share again without asking: after a change within about twenty seconds,
which are missing from the recording, and after a dark or a locked screen once it is back. A share
that you end yourself, at the desktop's sign, is a pause: nothing is recorded until `jobos client
resume`, which opens the share again without the dialog. Where you end it within two seconds after
the arrangement of the screens changed, as when a monitor is plugged in, the recorder takes the
change for the reason and opens the share once more; end it again, or run `jobos client pause`.
Where another desktop ends a share and does not say why, the recorder takes it for your stop, and
`jobos client status` says that recording is paused. A stop a few seconds before `jobos client
delete`, or while it is at work, is kept as well ([Deleting a stretch](#deleting-a-stretch)).

On macOS the menu bar shows a purple sign while the screen and the sound are recorded. Its menu
names JobOS, or the terminal in which you started the recorder, and has a page for each of the two.
Stop Sharing ends the one whose page is on show, and that pauses the whole recording: the recorder
ends the other within some seconds, and nothing is recorded until `jobos client resume`. A second
click does no harm.

Every five minutes the recorder begins new files. The picture goes on meanwhile. The sound is ended
and begun again, and about a third of a second of it is missing there each time. JobOS also ends a
stream by itself where it stops recording, as for a locked or a dark screen, a pause or a deletion,
and where it has to begin a new one: both after the Mac has slept, that of the picture when the
screen gets another size, and that of the sound when the Mac gets another microphone. The open menu
can close by itself at such a moment, and a click that falls into it can be lost. So if the purple
sign is still there ten seconds after your click, the recording goes on: open the menu again and
click once more. `jobos client status` says whether the computer records, and `jobos client pause`
stops the recording whatever the menu shows.

macOS can go on showing its sign, or a dot beside the clock, for a recording that is over. It does
so where a program that records crashes, or is ended by force, in the first moments of its
recording. Stop Sharing does nothing on such an entry, and the menu does not tell it from the entry
of a recording that runs. So go by `jobos client status` there, and log out of the Mac and in again
to remove the entry.

When this was tried on macOS 27.2, in a virtual machine, each of 39 clicks on Stop Sharing stopped
the recording, and nothing stayed in the menu bar after any of them. Twenty of the 39 came within
0.3 seconds before or after a change of files. Both streams went on over it then. The sound begins
anew with each file since, and no click has been tried with that. In an hour with thirteen changes
of files the picture went on over them as it does within a file.

The server's page is served to a browser on the server's own computer and loads nothing from
anywhere else. To play a recording, the server makes a file of it in the directory `play` under
`state`, for your account alone, and removes the file once it is sent. A server that ends removes
what is still there and ends the ffmpeg that was making one. What stays all the same goes when the
server starts again: a file that a server was making or sending when it was killed, and one that
Windows did not let it remove because a program still had it open.

What an agent looks at does leave the server's computer, as everything does that an agent reads: a
picture of the screen, the words that stood on the screens, a transcript, a note or a list of
computers that a tool returns goes to the AI provider that you set up in Hermes, or in the other
agent that you gave the tools. Where the job has a time zone, an answer that holds a time names it.
With every chat of the job's agent goes what the chat begins with: the job's name, the first 2,000
characters of the brief and, where you have set them, the description, your name and up to five
other names ([What you set for a job](#what-you-set-for-a-job)). What you clear there is not in the
chats that begin in Hermes afterward. Another agent can keep it longer ([Giving another agent the
recordings](#giving-another-agent-the-recordings)). With the daily pass switched on, the words of
the day's screens go there every day without anybody asking for them, as one text of at most 12,000
characters, or of about twice that on a day on which the clock is put forward or back, unless you
keep the pass from the screens with `--evening-screens off` ([The daily pass](#the-daily-pass)).
With `--deliver TARGET` the day's record also goes through the service that you named, as every
message of your agent does there.

JobOS itself sends [the variables of a job](#the-variables-of-a-job) to no other computer. A
program that you start with `jobos server env run` gets the values of Default and of the
environment that you name, and what becomes of them is up to that program. The tools that JobOS
gives an agent tell it neither a value nor the name of a variable, and neither does what a chat
begins with. An agent that runs commands under your account can run those of `jobos server env` all
the same, as you can. What they print goes to its AI provider then: names with `list`, values with
`get` and `dotenv`, and with `run` whatever the program prints. A browser is given a value only
with a sign-in that may change something, and the page asks for one only when you press Copy or
Show. With a sign-in that only reads (`jobos server page --read-only`) it gets the list of the
variables, with their descriptions and without a value. With either sign-in the list of changes
under Settings has the names of the variables that were added, changed or removed.

Transcripts are made on the server's computer, by the recognizer that is installed there.
`faster-whisper` works on that computer's processor. The first transcript fetches the model from
hosts of its publisher, Hugging Face. The publisher learns from that the computer's address, which
model is wanted, the versions of Python and of the package that asks, the AI agent whose shell the
server was started from, where that shell names one, and your account there, if this computer's
account is signed in to one. Nobody is asked for the model after that as long as its files are
there, and it stays as it was fetched.

The words on the screens are read on the server's computer as well, by the recognizer that is
installed there ([The words on the screens](#the-words-on-the-screens)). JobOS sends no picture
anywhere for that. The package `rapidocr` fetches a model of its own that is missing or damaged, so
JobOS does not use it then. As JobOS runs it, it asked nobody on Debian 13, also with a model
missing or damaged, and that has not been looked at on macOS or Windows.

The library with which `faster-whisper` finds the voices, and on which `rapidocr` runs, reports to
its maker, Microsoft, unless it is told not to. JobOS turns that off before it loads or starts any
recognizer (`ORT_DISABLE_TELEMETRY=1`). That a transcript asks nobody once the model is there was
tried on Debian 13, and not on macOS or Windows. A recognizer of your own, for speech or for text, a
pass and a capture module do what their programs do.

`jobos paths` prints the three directories that JobOS keeps its files in: `config` for settings and
credentials, `data` for the recordings and the records, and `state` for logs and for what JobOS
notes about what runs. On the server, `jobs/<job>/recordings` under `data` holds the recordings of
a job, `jobs/<job>/meetings` the transcripts, `passes/<pass>` what a pass of a package keeps, and
the file `server.db` the records: the jobs and what was set for each, the pairings, the index of the
recordings, the meetings, the words that were read on the screens, the notes, the messages of your
chats with their tasks, and [the variables of your jobs](#the-variables-of-a-job) with their values.
It also has a row for each request that a job's agent made to a model ([What the agent's models
took](#what-the-agents-models-took)), so a copy of it holds the identifiers of the agent's chats
and the times at which you used the agent, and no word of a chat.
What to back up is `data`, which is the archive and the records file, and `config`, which is small.
Copy `server.db` while no server runs (`jobos server stop`): a running server keeps its newest
entries in two more files beside it. `jobos update --copy-records` makes such a copy before an
update ([Bringing JobOS up to date](#bringing-jobos-up-to-date)).

The owner token is the key to everything the server keeps: whoever holds it can ask the server for
the recordings, the pictures of the screen and the words on them, the transcripts, the notes, the
chats and the variables of every job, with their values. JobOS makes it the first time it is needed
and keeps it in the file `owner-token` in the `config` directory, which only your account can read.
The commands of JobOS and the Hermes plugin read it there, the server gives it to the passes of
packages that its settings name, and the server takes it only from a program on its own computer.
Another account on the same computer cannot read the file. It can run a program that listens where
the server is expected, so before JobOS sends the token anywhere it asks the listener to show that
it already holds the token, and sends nothing to one that cannot. What such a program can still do
is stand in the server's way: no server can start on a port that it holds, and where a command or a
tool finds it in the server's place, it says that what answers there did not show that it holds the
owner token. A program that runs under your own account can read the file as JobOS does, and so can
an administrator of the computer. Keep that in mind on a computer that you share.

Where the records cannot be used, a command of `jobos server` ends with one line that names the
file and says why: that a newer JobOS wrote it, that it has no schema number that this JobOS can
read, or what SQLite says of it, as in

```
jobos: the server's records in /home/you/.local/share/jobos/server.db cannot be used: file is not a database
```

Every other file or directory that the system refuses to a command of JobOS is named in the same
way, with the system's words, and the command ends with status 1:

```
jobos: /mnt/disk/jobos/config cannot be used: Permission denied
```

The server keeps every recording unless it is told for how many days to keep video, which is most of
what an archive holds. At 1920 by 1080 pixels, eight hours of a Linux desktop on which text scrolls
and windows move come to about three gigabytes of video. Eight hours of a still screen come to a
third of one there, and to three quarters of one on a Mac with a photograph as its background. These
sizes are reckoned from recordings of ten minutes. Eight hours of sound come to about 0.3 gigabytes
where neither side is ever silent, and to a tenth of that where nothing is heard.

`keep_video_days` in `server.json` sets the limit:

```
{"keep_video_days": 90}
```

While the server runs, at its start and then once an hour, it deletes the picture files of the
five-minute periods that ended more than that many days ago. Sound is not deleted for its age, so
the meetings and their transcripts stay, and the timeline goes on showing when each computer was
recorded. The words that were read on those pictures stay as well, and what was not read by then is
not read any more. `jobos server frame` for a moment whose picture was deleted says that the
picture is no longer kept. `jobos server timeline` counts the pictures that are kept: a stretch
whose pictures were all deleted reads `picture no longer kept` in place of their megabytes, and one
that has lost its older pictures reads `2.5 MB picture (older pictures no longer kept)`. `0`, or no
setting, keeps video for good. A value that is not a whole number of days keeps the server from
starting, with a line that names the setting. What was recorded in a stretch of time, sound and
picture, is deleted at your word ([Deleting a stretch](#deleting-a-stretch)).

The server stops taking recordings before its disk is full, so that the other programs on that disk
can go on. It keeps 5 gigabytes free, or as many as `min_free_gb` in `server.json` says, a whole
number:

```
{"min_free_gb": 20}
```

A recording that would leave less is not taken. The computer that sent it keeps it in its ring and
tries again, and `jobos client status` there gives the server's reason. `jobos server clients` says
it after its list, and the server's page at its top, in every view:

```
The server takes no recordings now: 3.1 GB are free on its disk, and it keeps 5 GB free. It goes on by itself when there is more room.
```

The server deletes nothing to make room. Delete something else on that disk, or have
`keep_video_days` delete older video. Once there is room, each recorder begins within five minutes
to deliver what it kept. A ring has limits of its own, `max_bytes` and `min_free_bytes` in the
`recorder.json` of its computer: with about 40 gigabytes in it, or with less than about two left on
its disk, a recorder deletes its oldest recordings, also those that the server does not have.

Where one computer is both the server and a recorder, the reserve does not stay free. The server
stops taking recordings at its 5 gigabytes, and the recorder goes on writing to the same disk, down
to its own two. From there on it deletes its oldest recordings, whether the server has them or not.
A server that keeps every recording comes to that point one day, and `keep_video_days` puts it off.

Only recordings are held back. The server writes its records, transcripts and notes whatever room
there is, but reads no more screens while there is less than 0.2 gigabytes beside the reserve, and
other programs write on the disk as well. With `0` the server takes recordings until the disk is
full. The server reads the setting when it starts.

A `server.json` that cannot be read as settings keeps the server from starting too: a file that
is not JSON, for which the line names the file and the line and column at which reading stopped,
a file that is JSON and not an object, and a file that is not text in UTF-8. The line says to
correct the file or to remove it; without the file the server runs with no settings. A file that
your account may not read keeps the server from starting as well, with a line that names the file
and what the system says of it.

A setting whose value is not of its kind keeps the server from starting as well. `listen`, `url`
and `ffmpeg`, which names the ffmpeg program where it is not on the `PATH`, are text in double
quotes. `transcribe` is an object, and in it `engine`, `model` and `language` are text, `words` is
a list of texts, and `command` is a list of texts that begins with the program. `screen_text` is an
object, and in it `engine`, `program` and `language` are text, `share` is a whole number from 5 to
100, `back_days` one from 1 on and `keep_days` one from 0 on, and `skip_jobs` and `skip_computers`
are lists of texts. `passes` is an object, and so is the value of every key in it.
`client_delete_hours` and `min_free_gb` are whole numbers, from 0 on. The line names the setting
and shows how it is written. For a port that was written as a number, `{"listen": 8760}`, it reads:

```
jobos: the settings file /home/you/.config/jobos/server.json holds 8760 as the setting listen, which is written as text in double quotes, such as "127.0.0.1:8760"; correct the file or remove the setting
```

Where several settings are of the wrong kind, the line names one of them, and the next start
names the next. A key that this JobOS does not know is left alone, so that a file that a newer
JobOS wrote is still read.

The other commands read `server.json` more loosely. To them a file of the three kinds above is no
settings, and a setting whose value is not of its kind is not there. A command of `jobos server`
that goes on that way, and `jobos hermes install`, says so in one line on its standard error: the
sentence with which the server refuses to start, and `This command went on without it.` So `jobos
server invite` beside `{"listen": 8760}` prints that line, and its pairing line with the address
that a server without settings listens on.

The recorder has a settings file of its own, `recorder.json` in the same directory. One that is
not a JSON object, or not text in UTF-8, keeps the recorder from starting: `jobos client run` says
that the file cannot be read, and why, and `jobos client check` says it beforehand. A byte order
mark in front of the text, as PowerShell 5.1 and some editors on Windows write one, is read past
in both files.

`fps` in that file, a whole number as in `{"fps": 5}`, is how many pictures the recorder takes in a
second, 10 without it. More pictures cost more of the processor, on Linux also while the screen
stands still. The recorder reads the file when it starts.

Four more settings of that file are for a computer that the defaults do not fit. `ffmpeg` names the
ffmpeg program where it is not on the `PATH`, and `holder_python`, on Wayland, the Python that has
the D-Bus and GLib bindings. `max_bytes` is how many bytes the ring holds at most, 40 GiB
(42949672960) without it, and `min_free_bytes` how many stay free on the ring's disk, 2 GiB
(2147483648) without it. Past either limit the recorder deletes the oldest recordings of the ring,
also those that the server does not have.

A Python package can add a capture module, with which the recorder records another source than the
screen and the sound of this computer: a camera, a second screen behind a capture card, or a made-up
picture on a computer without a desktop. The package names the module in the entry-point group
`jobos.capture`. Once it is installed into the environment that JobOS runs in, `jobos client
modules` lists it, and `capture` in `recorder.json` has the recorder use it when it is started
again:

```
{"capture": "NAME"}
```

`auto`, or no such setting, stands for the screen and the sound of this computer, and `none` for an
X display and two PulseAudio sources that the file names itself, as `display`, `far_source` and
`near_source`. `jobos client check` says what the chosen module needs, or that JobOS cannot check
it. The recorder does not start with a name that no package registers or with a module that it
cannot use, and says why. `jobos client autostart on` starts none either where the module is not
registered or cannot be loaded. One that fails only when the recorder makes it ends the recorder
right after its start, and `on` says so. `jobos client allow` asks for nothing beside the module of
a package and says so, because it asks only for what the modules of JobOS need. With `none` it asks
for nothing either. On Windows `jobos client stop` does not reach a recorder with the module of a
package, and [`docs/capture.md`](docs/capture.md#on-windows) says what else is missing there.

JobOS loads only the module that the setting names. It runs with the recorder's rights, which are
those of your account: it can see the screen, hear the microphone and what the computer plays, and
read and send your files, whatever it was made for. So install one as you would install any program
that you give those rights. [`docs/capture.md`](docs/capture.md) says how a capture module is
written, and [`examples/jobos-capture-pattern`](examples/jobos-capture-pattern) is a whole package
to copy from: it records a test picture and a tone. It was installed with uv beside a JobOS on
Debian 13 and recorded in a second copy of JobOS that was started without a desktop's environment,
and the server showed and played its picture and its tone. That was before two repairs: a damaged
package hides no other one now, and the recorder itself holds every module to the pairing and the
pause. No capture module of a package has been tried on macOS or Windows. The interface between the
recorder and a capture module may change until JobOS has a first release.

`jobos --home DIR` before any command, like the variable `JOBOS_HOME`, puts the three directories
under `DIR`. That is how a second, separate copy of JobOS runs on one account. It has a pairing,
a ring and a recorder of its own, and entries of its own for the start at login. Its server needs
a port of its own, as `listen` in its `server.json`. The commands that JobOS names in what it prints
are without `--home DIR`: add it to each that is meant for the second copy.

### Deleting a stretch

A private call, a password on the screen, a day that was not work: what was recorded in a stretch
of time can be taken back, by the owner of the server for a job, and at a recorded computer for
what that computer recorded. On the server's computer:

```
jobos server delete acme --last 15m
jobos server delete acme --from 2026-03-14T10:17:00 --to 2026-03-14T10:40:00 --client laptop
jobos server delete acme --day 2026-03-14
```

The command shows what goes and asks before anything is changed; `--yes` leaves the question out.
It cannot be undone. A duration is a number with `s`, `m` or `h`. A moment is a date and a time by
the clock of the job ([What you set for a job](#what-you-set-for-a-job)), and the question has the
offset from UTC behind every time. With a day, which is one by the same clock, the whole of it goes,
and with today's date what was recorded on it so far. Where the server's computer does not know the
time zone of the job, the command takes no day, and a moment only with its offset. Whole recordings
are deleted, the picture and the sound, and a recording is a file of five minutes. So a deletion
usually begins earlier and ends later than what was asked for, and the command names the time that
it really covers.

With the recordings go the words that were read on their screens, the transcripts of the meetings
that were heard in them and the records that an agent wrote of those meetings; `--keep-notes` keeps
the records. Where enough of a meeting is left, a new transcript is made of that. The record of a
day is kept, because most of it is about other things, and the command names it. It can say what the
screens showed in the stretch, and `--day-notes` deletes it too. That goes for each day on which the
stretch lies, or a meeting began that was heard in it, by the clock of the job or by that of the
server's computer. Where the two clocks differ, it can be the record of one day more. The command
also names the records of the day before and of the day after where they can hold some of that time:
where the two clocks give different days, where the server's computer does not know the time zone of
the job, and where that was set, changed or cleared after the stretch began. `--day-notes` leaves
these, and `jobos server note remove` takes one away. The facts, the documents and the brief of the
job are kept, and so are what was set for it, its variables, and what was read of its chats.

What was deleted stays deleted. A computer that was away and delivers that time later is turned
away, also when it has left since and was paired anew under the same name. It then deletes its own
copy. Until its recorder runs again that copy stays, and `jobos client delete` on that computer
removes it at once. The question cannot count what has not arrived yet.

A deletion without `--client` covers every computer of the job. One with `--client` covers the
computer that has this name, across its pairings. A computer that is paired anew under another name,
or while its earlier pairing is still in force, is another computer to the server, so what it
delivers under the new pairing is not covered. And another computer that takes the name of one that
has left is taken for that one, so it is covered too.

A deletion needs the running server. What the server cannot remove at once, such as a file that
another program has open or the file from which a browser is loading one of the recordings, it tries
again every hour and when it starts. `jobos server deletions acme` lists what was deleted, when and
at whose word, and says `not done` for as long as something is left.
[ARCHITECTURE.md](ARCHITECTURE.md#deleting-a-stretch) says how the server carries a deletion out.

At the recorded computer:

```
jobos client delete --last 15m
jobos client delete --from 2026-03-14T10:15 --to 2026-03-14T10:40
jobos client delete --day 2026-03-14
```

This deletes what the computer recorded, on the computer and on its server, with the words of the
screens, the transcripts and the records of the meetings, and shows and asks in the same way. The
file that is being written goes as well: recording pauses for some seconds until the recorder has
closed it, and then goes on. A pause of your own stays. Recordings that were set aside because the
computer was paired anew go too, and the question names their job where it is known.

The question names the time that you asked for, and then how far the recordings reach that hold
some of it, because each of those is deleted as a whole. A computer does not know which recordings
its server has. So for the server the question says how far one can reach, which can be some
minutes more on each side. A recording that holds nothing of the time you asked for stays, even
where it lies within those other times, such as one from before a pause.

Here a moment and a day are those of this computer's own clock, whatever time zone the job has.

A deletion is written down before anything is removed, and from then on no recording of its time is
taken up for sending, except in one rare case, which is named below. One that is being sent at that
moment is not sent to its end. The piece of it that has left still arrives, which is 4 MiB at most
and can be the whole of a small recording. A server that deletes the time keeps nothing of it. If
the command is broken off, as by a terminal that is closed, the recorder goes on with the deletion
after about a minute and ends the pause that the command had made. A stretch up to now then ends at
the moment at which you asked, and recordings that began later stay. A recording that another
program has open, such as a player on Windows, cannot be deleted at that moment. The command names
it, and the recorder deletes it as soon as it is free. Where the recorder itself has not closed its
file within twenty seconds, recording stays paused until it has. The recorder then deletes the file
and records again, and the command says how to go on at once. Where the system does not end the
program that writes the file, recording goes on after about a minute all the same, and the recorder
deletes the file after that.

Where the directory of the recordings is not there, as on a volume that is not attached, the
deletion waits until it is, and the command says so. The recorder waits as well: it makes no
directory in the place of the missing one and records nothing, and `jobos client status` says which
directory it looks for. Once the directory is there, recording goes on by itself, and the recorder
deletes what the command was given for, a minute after the command at the earliest.

A directory that is there is taken for the one of the recordings, also an empty one on the mount
point of a volume that is away, such as one that an earlier JobOS made. The command then finds
nothing in it and says that nothing of that time was on this computer. What the volume holds of that
time is deleted all the same once the volume is back, and none of it is sent before. A server that
has deleted that time turns it away, and the computer deletes it then. While the server has not
answered, and for the seven days in which `jobos client status` names a refusal, the computer
deletes it by itself. What comes back after those days is sent as long as the computer is paired for
the same job, so attach the volume before they are over.

Only their time tells such recordings from others. So if the clock of this computer is set back into
a deleted stretch, what it records while the clock shows a time in that stretch is deleted as well.
Where the server has refused the deletion, that ends with those seven days. Where it has deleted the
stretch, it does not end: the server turns such a recording away whenever it is delivered, and the
computer deletes it then.

The command looks for the recordings in the directory that the recorder's settings name now. If you
have changed that directory and the recorder still runs by the earlier settings, what the earlier
directory holds of that time is not deleted. The command says how many recordings there are and
where, and ends with an error. As soon as that recorder has ended, neither the command nor `jobos
client status` mentions what the earlier directory holds, and the command can say that nothing of
that time was on this computer. Either way, have the settings name the earlier directory again and
give the command once more for the same time, or delete the files by hand. That works also once the
recorder runs by the new settings. A `--last` counts from the new moment, so after a while name the
time with `--from` and `--to`.

If you end the share of the screen at the desktop's own sign, or with Stop Sharing in the menu bar
on macOS, shortly before you give the command or while it is at work, that stop is kept. The
command says that the share has just ended or that recording is paused, and it stays paused until
`jobos client resume`.

After a stop in the menu bar the recording can go on for some seconds, until the recorder has
looked. `jobos client status` says whether it is paused. What else can happen in that menu is told
under [What is recorded, and where it goes](#what-is-recorded-and-where-it-goes).

A server that does not answer is asked again by the recorder until it has deleted the stretch, and
one that could not remove everything at once until nothing is left. `jobos client status` names
every deletion that waits for the server or is not finished there, and every stretch of which
something is still on this computer. With `--json` it tells a program the same, under `deletions`.
It also counts the recordings whose time was deleted on the server and which this computer could not
delete. The computer hears of such a deletion when it delivers. So a recording of that time that is
still being written stays here until its five minutes are over, and the status says nothing of it
until then.

The deletions that are not finished are listed in `deletions.json` in the `state` directory. While
that file is damaged, nothing is sent and no deletion goes on, because nobody can tell what must not
be sent. `jobos client status` says so, and how to go on without the file.

The server takes a computer's word only for what that computer delivered under its present pairing,
and only for a stretch that begins within the last 24 hours. So a day that is over goes from the
computer, and on the server it is the owner's to delete. The command says so, and `jobos client
status` does for seven days, in which the computer sends nothing of that time either.
`client_delete_hours` in `server.json` sets another number of hours, and `0` leaves every deletion
to the owner of the server:

```
{"client_delete_hours": 0}
```

A deletion does not reach everything. These can stay:

- **What has left JobOS:** what an agent or an AI provider has kept of an answer, a picture or a
  copy that a person saved, and what a package keeps for itself, such as a recognizer or a pass.
- **A picture that a Hermes agent looked at.** It lies under `jobos-screens/acme/` in the temporary
  directory that Hermes gives its tools, `~/.hermes/cache/scratch` for the default agent, and the
  server does not look there. It goes when the agent next uses one of its JobOS tools, or when you
  delete it. The tools ask the server what was deleted, once a minute at most, and remove those
  pictures before they do anything else. The same holds for an agent of another kind that runs under
  another account or has another temporary directory than the server.
- **What an agent writes later** from a transcript that it had read. The server refuses the record
  of a meeting whose transcript was deleted since, or made anew. It cannot tell that where Hermes
  was started again between the reading and the writing, and it cannot tell what an agent puts into
  a fact or into the record of a day.
- **An older record of a meeting, in a rare case:** where the meeting has got another beginning or
  another end since the record was written, and its sound was delivered anew as well, nothing shows
  that the record is of the deleted stretch. `jobos server note list acme` lists every record, and
  `jobos server note remove` removes one.
- **The first seconds after a computer woke up.** They are in the recording that was open when it
  fell asleep, and the server does not know that this one reached so far. Let the stretch begin
  before the computer fell asleep.
- **What the disk still holds.** JobOS removes files as any program does and does not overwrite the
  disk, so a snapshot or a backup of the disk keeps them. `jobos server delete` names copies of the
  server's records that lie beside them, which hold the words of the screens too. In the records
  themselves a deleted text is overwritten. Now and then a copy of one stays in a part of the file
  that is no longer used, until that part is written again. And where another program is reading the
  records at that moment, what was deleted can stay in a file beside them, which the server tries to
  empty again after the next deletion and when it starts.
- **The logs.** That of the computer says when it recorded, and that of the server names a meeting
  by its first minute. A pass of a package writes into the server's log what its maker chose. A log
  that an earlier JobOS wrote can also hold words that a recognizer had made out when it failed, and
  words that an agent had looked for in the notes. JobOS takes nothing out of a log: on macOS and
  Windows, end the server and delete `server.log`, and `server.log.1` where there is one, in the
  `state` directory. On Linux those lines are in the system's journal.

Both commands were tried on Debian 13 with GNOME 48 on Wayland, beside a recorder that recorded the
real screen and sound, and with the server on the same computer. A computer took back its last six
minutes, the recording that was being written included. It did not record for eleven seconds, and
the desktop did not ask for the screen again. The owner deleted the last four minutes, and three
minutes inside one recording, which took the whole recording. Where the command was killed while
recording was paused for it, and where its terminal was closed, the recorder finished the deletion
in a little over a minute. A deletion that was asked for while the server was ended was carried out
once it ran again.

Other cases were tried there with something in the place of the real thing. With noise for a
meeting, and programs for the recognizer and the agent, the meeting lost its transcript and its
record, the agent could not write the record again, and another meeting, of which enough was left,
got a new transcript. A longer copy that had been made of a recording, so that the computer
delivered it a second time, was turned away. A file that was marked so that the system refused to
delete it stood in for one that another program has open: the command said that something was left,
and it went once the mark was gone.

Later changes of `jobos client delete` were tried there afterward, with a real recorder and a real
share of the screen. In nineteen tries the share was ended at the desktop's sign and the command
given up to five seconds later, and the stop was kept each time. A screen that was locked just
before a deletion was not taken for a stop. The volume that was away was a file system in a file.
Deletions were given while it was away, with a recorder that waited for it and with an empty
directory in its place, and with a server that deletes at a computer's word, one that does not and
one that was ended. What the volume held of the deleted time was gone within two minutes after the
command, and none of it was ever at the server.

The changes since then have not been tried on a desktop. On Debian 13 a made-up recording was sent
to a real server in five small pieces, and the command was given after the second. Where the server
refused the deletion, or had not carried it out yet, no further piece was sent. Where it had deleted
the time by then, it turned the third away, and nothing of the recording was left there. For a
program that the system does not end, only a stand-in was tried.

On macOS 27.2, in a virtual machine and with the server on the same computer, `jobos client delete
--last 1m` was given seventeen times while the computer recorded. Each time it deleted the
recording that was being written, and once an earlier one that was at the server. Nine times a
click on Stop Sharing had reached the recorder, from five seconds before the command to nearly five
seconds after it, and recording stayed paused. The other eight times it went on by itself. After
the changes since then it was given six times more, with the same result: three clicks, from four
seconds before the command to one second after it, were kept, and the other three times recording
went on by itself. The other forms of the command have not been tried there.

The words of the screens in a deleted stretch, recordings of an earlier day and a server with
several computers have not been tried, and neither has the command on Windows, where another
program can have a recording open. With Xfce, on Debian 13, both commands were tried before their
last changes and not since.

## License

MIT. See [LICENSE](LICENSE).
