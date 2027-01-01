# Architecture

This document describes how JobOS is put together and why. It is a design that the code is being
built toward; the table under [Status](#status) says which parts exist. Where the two disagree,
the code is right and this file has a bug.

## What JobOS does

A person who works for an employer or for several customers does that work on a computer: in
meetings, chats, mail, documents and code. JobOS keeps a record of that work and makes it usable by
an AI agent:

- it records the screen and both sides of the sound of the work computer into short segments;
- it keeps the recordings of each job apart from every other job, on a machine the person owns;
- it turns the recordings into things an agent can use: a timeline that can be replayed and
  meeting transcripts, with notes about the job kept beside them;
- it reads the words that stood on the recorded screens, where a recognizer for them is installed,
  and finds when words stood there;
- it reads the person's work chats in the person's own browser, once the person has switched that
  on, and keeps a list of tasks, one for each message that somebody else sent;
- it gives that material to an agent that works for the person. The agent is
  [Hermes Agent](https://github.com/NousResearch/hermes-agent); JobOS is an extension of it and
  does not replace any part of it. An agent of another kind can be given the same tools ([Other
  agents](#other-agents)).

A **job** is the unit everything is keyed by: one employer, one customer, one project that should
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
- A **client** is a computer that is recorded. It runs the recorder and an uploader, and a reader of
  the person's work chats where that was switched on ([The reader](#the-reader)). Any number of
  clients can belong to one server.
- Server and client can be the same computer. Nothing changes except that the upload goes over
  loopback.
- The person steers everything through Hermes's own applications (the Desktop app, the Webapp, the
  mobile app, a messaging channel). JobOS adds tools there and has no app of its own. What was
  recorded is also shown by a page that the server itself serves to a browser on its own computer
  ([The page](#the-page)).

Linux, macOS and Windows are supported in both roles. The server and the uploader are plain Python
with no third-party code. The one package that is installed with them is data, the rules of the time
zones ([Decisions](#decisions)). Only screen and sound capture differ per system ([Capture per
system](#capture-per-system)).

## The client

### The ring

The recorder writes a **ring**: a directory of segments that is pruned from the old end.

| Item | Form |
|---|---|
| Segment name | `<track>-YYYYMMDDTHHMMSS.mkv`, the start time in UTC |
| Tracks | `v` video (H.264), `a` audio (two mono Opus streams: `far`, what the computer plays, and `near`, the microphone) |
| Length | 300 seconds, cut on the wall clock, so the two tracks line up; a file begins up to seven seconds after its boundary ([Capture per system](#capture-per-system)) |
| `status.json` | what the recorder is doing: state of each writer and when it was started, the file of each track that an encoder has open (`writing`), since when the far side of the sound has been quiet (`quiet_since` in the part `audio`), the last call that it knows of (`call`), the encoder in use, last growth, free disk, why it is not recording if it is not, and which JobOS records, as `jobos --version` names it |
| `recorder.lock` | the claim of the one recorder that writes the ring, and what tells whether a recorder runs |

The status is written beside its place and then moved into it, so nobody reads half of one while the
computer runs. The permission that the portal of a Wayland desktop gives for the next time is saved
in the same way. A recorder that starts removes what an earlier run left of either when it was cut
off between the two. The last status of a recorder says `stopped` only where the recorder was told
to end. One that has failed leaves `no_signal` for both writers, so that whoever reads the status
can tell the two apart.

The status is not flushed to the disk, because the next pass writes it anew. After a loss of power
it can be empty or cut off, and whoever reads such a one takes it for none. `capture.json` is
flushed where the desktop asks the person, so that a recorder does not ask again after such a loss
where the answer was no.

Video and sound are separate files so that sound, which is small and needed first, never waits for
video. Keeping the two sides of a conversation as separate streams is what later lets a transcript
say who spoke without guessing.

What an encoder has written is in the memory of the system at first, on Linux for half a minute and
longer, and a loss of power takes it from there. So every five seconds the recorder has the open
files written to the disk, with the newest file of each track also where ffmpeg has only just begun
it, and each file once more after it was closed. What the encoder holds back is in no file yet: with
x264 up to 13 pictures.

The recorder records only while all of these hold: the directory of the ring is there, the client is
paired with a server, recording is not paused, and the capture module allows it. The modules of
JobOS allow it only while the person is logged in at the screen and the screen is not locked. The
recorder looks at the pairing and the pause itself in every pass, whatever the module has answered,
so both hold beside the module of a package as well ([Extension points](#extension-points)).

A pause, a lock and the end of the recorder end both writers in the same time, so the sound does not
go on while an encoder closes its film. A disk that another program keeps busy holds a pass up only
at a change of files, where the recorder waits until the old encoder has closed its file. It goes on
asking meanwhile whether the screen was locked, and ends the sound at a yes. On Windows it can hang
where it cannot ask: while other programs take every processor, the virus scanner let it wait for up
to 23 seconds for a file that had just been written, and a new program for up to 25. So the feeders
of the sound and of the screen ask for the lock themselves there and look for the flag of a pause,
and so do those of a Mac. And the recorder keeps the file of the sound open that it reads in every
pass (`listening.Listening`), until the next one begins or recording stops. It opens it so that
Windows lets the uploader remove it meanwhile (`files.removable`). What a feeder writes for it every
few seconds a thread reads (`calls.Handed`). One thread has the recordings written out, and another
writes the status and then wakes the uploader (`jobos/client/recorder/notes.py`). A status that the
disk takes late has the time of its pass, by which a deletion knows whether the recordings are
closed for its pause. The recorder reads without having Linux note the time of the access, because
that waits for the disk on ext4.

`jobos client pause` and `jobos client resume` are the person's switch. A person who ends the
recording at the desktop's own sign for it, on Wayland or on macOS, has paused it too ([Capture per
system](#capture-per-system)). The server has no way to start a recording that the client has
paused.

A pause can have an end: `jobos client pause --for 30m`. The flag that stands for a pause then says
when it ends and when it began, by this computer's clock, and the recorder removes it in its first
pass after that moment. No other program has to live until then, and a computer that sleeps or is
off at the end of the pause records again once the recorder makes its next pass. Where the clock is
set back to before the beginning of the pause, by more than a minute, the pause begins anew by the
new clock and for the same time: one that ended early would record what somebody wanted unrecorded.
A clock that is set forward past the end does end the pause, because the flag cannot tell that from
a computer that has slept. While no recorder runs the flag stays, and every command takes a pause
whose time is over for none.

Applications can be left out of the recording, and [`docs/leave-out.md`](docs/leave-out.md) says
what that means to a person. The list in force is `front/list.json` in the client's state
directory. It is made of JobOS's own list, `password_managers.json` in the package, and of the
person's changes in `leave-out.json` in the configuration directory. The recorder sees to it in
every pass, before a writer starts, so that a newer JobOS and a change made by hand count as well.
Where the person's file cannot be read, the list in force stays, because an empty one would record
everything that is on it.

The list also says how the private windows of browsers are known (`private`), unless the person has
them recorded. A browser is there by what the system calls it, with the ends that it gives to the
title of a private window in each of its languages, or to what else its window says of itself. The
ends are in `private_windows.json` in the package, and `helpers/private_windows.py` makes that file
from the browsers' own texts. A window is private if it is one of that browser and ends so, letter
by letter. As a rule a page cannot bring that about by its title, because the browser puts the end
of an ordinary window behind it. Firefox puts nothing there on a Mac, and neither does Edge in a
window that it opens for a single page as an application. Chrome says nothing on X11 by which its
private windows could be told. Such a browser is not in the file for that system, and its private
windows are recorded.

On a Mac Chrome, Edge and Brave tell the kind of each of their windows to an Apple Event, and Safari
says it in the title that a screen reader hears. The list of windows has neither. The three stand in
the file under `mac_events` and in the list in force under `events`, by their names alone. Safari
stands under `mac_asked` and in the list in force under `asked`. An older helper application looks
at neither key. Safari too puts nothing behind the title of an ordinary window, so there a page can
bring it about as well.

A list without `private` is one that an older JobOS has written. On Linux a recorder goes on while
an update replaces its package, and one that a person started by hand goes on after that. It writes
the list as it knows it and starts the feeder of the newer JobOS with each file. That list does not
say that private windows are recorded, so JobOS's own browsers count beside it. Where the person's
file is damaged, the recorder adds them to the list in force, because the helper application of a
Mac does not have them.

One rule decides which windows can be seen and which of them are left out
(`jobos/client/recorder/front.py`), and the cases in `tests/front_cases.json` hold every program to
it that applies the rule in another language. With several screens a window can be seen where a part
of it can on any one that is recorded, which the cases in `tests/front_screens_cases.json` say.
Whoever has the pictures applies the rule, on a Mac the helper application and on Windows, on X11
and on GNOME the feeder of the screen, and writes what it saw into `front/now.json` beside the list.
What a person is told goes by what the capture module says that it does
([`leaves_out`](docs/capture.md#what-is-left-out)) and by nothing else. The recorder's status says
whether something is left out and names no application, because the server is sent that status.

A new window of a browser does not always say at once what it is. On X11 Firefox gives a private
window the title of an ordinary one for about a tenth of a second, and on Windows Chrome took up to
0.4 seconds for its answer on a slow computer. So while a window that is younger than a second has
not said it, no picture is written and the film stands still. After that second the window counts as
an ordinary one until it has said otherwise. A plain picture in that time would show at each window
that a person opens, and one that is written anyway would show the private window.

Where such a window is closed or covered before it has said anything, nobody learns what it was. So
the pictures wait on for as long as after a window of the list, and the grabbing program is started
anew (`Judge.awaited`): none that was taken by then is written, and no plain one takes its place. On
GNOME a menu has neither a title nor a class of its own, and goes by the window that it belongs to.

The same looks tell a log which window is in front (`jobos/client/front_log.py`, and `Log.swift` in
the helper application of a Mac). Its files are `front/w-*.jsonl` beside the list. A window that
stood in front for a second has a line, with the moment at which it came, the application and the
title, and so has another title in the same window that stood for three. Of an application on the
list or a private window a line says that something was left out and nothing else. While nobody can
tell the windows there is no line, nor while a new window of a browser in front has not said what it
is. With each look comes for how many seconds nobody has touched a key or the mouse in the session
that is recorded: from the counter IDLETIME of the X server, from `GetLastInputInfo` on Windows,
from `CGEventSource` on a Mac and from JobOS's extension on GNOME with Wayland, which asks the
desktop's own monitor of idleness. Once that is a minute, a line says with `untouched` since when it
is so, and the next event ends that time with another line. Nothing else is asked about the keys and
the mouse, and nothing else is written. While somebody uses the computer, `untouched` is null, and
where the system does not say it the lines do not have it. While no window is in front, as on a bare
desktop, a time without a touch has a file of its own, whose lines name none, and is sent as a
stretch without a row. The cases in `tests/front_log_cases.json` hold both writers to the same
files. A file that nobody has written for ten seconds goes to the server with the report of each
minute, after the recordings, and is deleted once the server has it. One that does not know `POST
/v1/front` is asked again after an hour, and the files wait for 30 days. A deletion removes the
files of its time before anything of them is sent.

One recorder writes a ring. A recorder claims its ring before it writes anything, and one that is
started for a ring that is claimed says that a recorder already runs, and ends. The claim is a lock
on `recorder.lock`, which the system gives up when the process ends, however it ends: an advisory
lock on Linux and macOS, and on Windows a lock on the file's first byte, taken through the C runtime
without waiting.

The recorder makes the default directory of the ring where it is not there, and no other one. The
settings can name one at another place, by its whole path. That one can be on a volume, which can be
away when the recorder starts or go while it records. A directory made in its place would be on
another disk: recordings in it would lie hidden once the volume is back, and a deletion would take
it for the ring. So while the directory is not there the recorder runs, records nothing and does not
ask the capture module. Its lock and its status are in the default directory then, where the
commands look for both, and the status says which directory is missing. The recorder looks for that
one at the start of each pass. Once it is there, the recorder takes the lock in it and records.
Where another recorder has claimed it by then, this one says so and ends, as at a start.

For as long as it runs, the recorder notes in `recorder-ring.json` in the client's state directory
which directory it has claimed, and which one its settings named at its start. The two differ while
it waits: it has claimed the default one then. The commands ask the lock of the claimed directory
first. They believe the note only where a recorder holds that lock, because one that was killed
leaves its note. So they find a recorder also once its settings name another directory, which it
takes at its next start, and `jobos client status` then says by which one it goes. On Windows `jobos
client stop`, `jobos client autostart` and `jobos update` ask a recorder to end through the event
that is described below, and name it after the directory that the settings named at the recorder's
start. Where a second recorder is started after such a change, the note stays that of the first
until it has ended, because nothing else leads to it.

The uploader and a deletion look into the directory that the settings name now. What the earlier one
still holds is not sent, and a deletion leaves it there. While the recorder still records into it,
`jobos client delete` says what it holds of the stretch, and the deletion stays in the list: the
uploader goes on with it once the settings name that directory again. The commands know that
directory by the recorder alone, so after its end they say nothing of what is there. Once a recorder
runs by the new settings, the deletion counts as finished. What is left there is deleted when the
settings name that directory again and the command is given once more.

The lock also tells whether a recorder runs, and one that was ended from outside is known at once.
`jobos client status`, `jobos client stop`, `jobos client leave`, `jobos client delete`, `jobos
client allow`, `jobos client autostart`, `jobos client helper build`, `jobos setup`, `jobos update`
and `jobos uninstall` take the lock for the moment of the question, so a refusal is tried again,
three times in all and a twentieth of a second apart, before the lock is taken for a recorder's. A
ring without the file tells nothing, because a recorder of an older JobOS, which takes no lock, may
run for it, and neither does a file system that cannot lock. Then the recorder's status file is what
tells.

A Windows recorder also holds a mutex of the login session, `Local\JobOS-recorder-` and the
first eight hexadecimal digits of the SHA-256 of the ring's directory, which keeps it from
starting beside a recorder of an older JobOS. The event through which a Windows recorder is
asked to stop, `Local\JobOS-recorder-stop-` and the same digits, is named after the ring
too, so a stop reaches the recorder of its own ring only. A second copy of JobOS, with
directories of its own, has a ring of its own and records beside the first.

### Start at login

Nothing on the client runs with elevated rights. The recorder, the uploader and the reader are one
program of the logged-in user, `jobos client run`, and `jobos client autostart on` has the system
start it at login through its own way of starting a program for one account. The server has the same
entry (`jobos server autostart on`).

| System | The entry | Where it is |
|---|---|---|
| Linux | a systemd user unit, `jobos-client.service` | `systemd/user` in the account's configuration directory |
| macOS | a launchd agent, `tech.jobos.client` | `Library/LaunchAgents` of the account |
| Windows | a value `JobOS client` | the `Run` key of the account's registry |

The entry runs the role as `PYTHON -P -m jobos ROLE run`, with the Python that runs this
installation, so that nothing depends on a `jobos` command being found by whatever starts the entry.
In a systemd unit `/usr/bin/env` stands before the Python and becomes it: systemd refuses a program
whose path holds an apostrophe, a double quote or a backslash, and takes them in a word behind the
program. A Python with an equals sign in its path, which `env` would take for a variable, is the
program itself.
`-P` keeps Python from looking for modules in the current directory: a `calendar.py` there would be
run in the place of Python's own. At login that directory is the home of the account on Linux, `/`
on macOS and `C:\Windows\System32` on Windows. The programs that make a transcript and read the text
of the screen are started so as well. The recorder's helpers get the variable `PYTHONSAFEPATH`
instead, because an interpreter older than Python 3.11, which the distribution's can be, ends with
an error at that option. Such a one passes over the variable. So the two programs that the recorder
starts in the distribution's Python, the question for the bindings of the desktop and the holder of
the share, are started in `/`, where nobody else has files. On Linux and macOS the system starts the
role again after a failure and not after it ended well, so the commands that stop a role still end
it, and it gives the role a minute to end: the recorder ends its encoders itself, which close their
files, and then delivers its last recordings. On macOS the recorder's entry starts the helper
application, which runs the recorder as its child, because macOS gives the permission to record to
the program that launchd started. Windows runs the value at each login, through `pythonw.exe` so
that no window opens, and keeps no account of what became of it.

systemd starts a recorder that failed again after ten seconds, every time but one. A recorder that
refuses its settings ends with status 78, which its unit names (`RestartPreventExitStatus=78`), and
systemd leaves it ended, because it would refuse them again. An ffmpeg that is not found is no such
case, since it may be there at the next start. The server's unit has systemd wait longer after each
failure, in five steps from ten seconds to five minutes (`RestartSteps=5` and
`RestartMaxDelaySec=300`, which systemd has since version 254; an older one passes over the two keys
and keeps the ten seconds). A server that cannot start as it is set up, with a wrong value in its
settings or with its address taken by another server, fails at every start, and would otherwise be
started every ten seconds for as long as the person is logged in. Once the cause is corrected, the
next start brings the server back. systemd counts the failures until the unit is stopped, so a wait
that has grown stays long: that is why the recorder's unit has no such wait, since a recorder that
failed has to come back at once. `jobos server autostart on` brings a server back without the wait:
it enables the unit and then, where no server runs, restarts it, and a restart, unlike a start, sets
systemd's count of the failures back, so that the wait begins at ten seconds again. launchd's pause
between two starts is always the same, so there a recorder that refuses its settings is started
again and again until they are corrected. Windows starts nothing again.

Every unit has the line `OOMPolicy=continue`, which systemd knows since version 243; an older one
passes over it. Where the memory of a Linux computer runs out, the system ends one program, and
without that line systemd then stops the whole unit of it: the loss of the program that reads a
picture would end the server, that of an encoder the recorder, and that of one page in a browser
that a click has started the icon. With it the server and the recorder go on. The recorder starts
an encoder again as after any other end of it, and the server waits first ([The memory of the
computer](#the-memory-of-the-computer)).

Whatever systemd says of a unit, `on` restarts it where its role does not run. systemd calls a unit
active until its process has ended, and a role that was told to end ceases to answer before that. A
restart waits for the end of that process and starts the role after it.

Whether a role runs is not read from the entry, because a person may have started it by hand in a
terminal. For the server it is read from the state file that the server writes, and for the
recorder from the lock on its ring ([The ring](#the-ring)). Where a person started the role, `on`
installs the entry without a second start, and `off` ends what the entry started and leaves alone
what the person started. An entry that differs from what `on` would write, as one does that an
earlier JobOS installed, is written anew by `on`, and its role is started again where the entry had
started it.

On a Mac a person can switch the entry off under Login Items in System Settings. macOS then ends the
role and does not start it at the next login, and it leaves the agent's file as it is. It tells that
to an application and not to a command, so `status` and `on` ask through the helper application, and
say that the entry is switched off in the place of saying that it starts the role. Where that
application is not there, or is one of an older JobOS, they say of such an entry that it starts the
role.

On Windows a person does that under Apps, Startup in the settings, where both entries are listed as
"Python". Windows leaves the value in the `Run` key as it is and notes the switch in a value of the
same name under `Explorer\StartupApproved\Run`, whose first byte is odd where the entry is switched
off. `status` reads that. `on` is the person's newer word and deletes it, `off` deletes it with the
entry, and `jobos update` leaves it as it is.

`on` also says what became of the start. Before it starts a role, it reads the role's settings as
the role's program reads them. Where the program would refuse them, `on` installs the entry, starts
nothing and says the program's own sentence; a role that still runs from an older entry goes on
running. Both roles refuse a file that holds no settings, and the server a value that it does not
take. The recorder refuses a capture module that cannot be used, and `none` without the display and
the two sources that it needs. The next login starts the role all the same. systemd then leaves a
recorder ended that refuses its settings, and starts a server again after longer and longer waits.
After a start `on` looks for the role for five seconds. Where the role does not run by then, the
system that started it is asked for its process: systemd for the unit's main process, launchd for
the agent's, and on Windows the process that `on` started itself. Of a role whose process has ended,
such as a recorder whose settings name an ffmpeg that is not there, `on` says that it ended right
after its start and where what it printed can be read: in the journal for a systemd unit, in the
role's log on the other systems. The entry stays installed then, and in both cases the command ends
with status 1. Of a role that is alive, and of one of which the system does not tell, `on` says that
it has not come up yet. That is no failure, and `status` says later whether the role runs.
`jobos client status` asks the system as well where an entry starts the recorder and the recorder
has never written a state. It says that the recorder ended right after its start, or, on Windows
and of one that is alive, that it was started and nothing shows that it has run, each time with
where what it printed can be read. It names `on` only where no such start is known.

An entry has to work whichever shell `on` was run in, and a role looks for ffmpeg on the `PATH` that
it is started with, unless its settings name one by a path. A systemd unit has the `PATH` of the
account's service manager and takes nothing from the shell. So `on` asks the manager for it, with
`systemctl --user show-environment`, and looks there. Where the recorder would find no ffmpeg, `on`
installs the unit, starts nothing, says what the shell finds and what to install, and ends with
status 1: the unit names no ffmpeg, and is right as soon as there is one. The server is started
without, because it looks for ffmpeg whenever it needs it.

A launchd agent has a short `PATH` of its own, so its file names the directory in which the shell of
`on` finds ffmpeg or, where that shell finds none, the directory that the installed agent names, as
long as an ffmpeg is in it, or else the one where Homebrew links its programs. On Windows a role has
the account's `PATH` after a login, and the shell's where `on` starts it. Where a role would lack
ffmpeg because the shell does, `on` changes nothing, says so and ends with status 1. That holds for
the server too, which cuts its pictures with ffmpeg.

The agents of the client and of the icon name the type `Interactive`, which gives them the turns of
an application. launchd holds an agent that names none back like a daemon: by `ps` every program of
the recorder then has the priority 20, where one that is started in a terminal has 31. On a Mac with
six processors and twelve programs that took all of them, such a recorder had 13 new pictures in 40
seconds, and 38.6 seconds of a tone were missing. As `Interactive` it lost nothing of the tone in a
minute and had 598 new pictures. The agent of the server names no type, because its heavy work, the
transcripts and the reading of the screens, is to give way.

A Hermes agent brings an ffmpeg of its own and puts it on the `PATH` of its shell alone, under a
path that has the version in it. JobOS is often installed from that shell. What it took from there
would be missing at the next login, or on the day on which the agent has another version. So
`programs.find` passes over what lies in the home of an agent, for every program and on every
system. A path that the settings name is taken wherever it leads.

`jobos setup` starts the two roles in the same way. It reads `recorder.json` before it starts
anything, and ends with status 1 where that file holds no settings. Before it starts the server it
looks at the server's address. The server of this installation is the one that shows that it holds
the owner token ([Listener and tokens](#listener-and-tokens)). Another program that answers there
ends the setup with status 1 and a line that names the setting `listen`, because no server could
listen at that address. Where the server's settings kept `on` from starting the server, the setup
ends with status 1 as well and waits for no server. Where the recorder's settings kept `on` from
starting the recorder, the setup goes on and does not wait for it. A person who starts the server in
another terminal instead reads the refusal there, and the setup waits for the server until its five
minutes are over. On a computer that is paired already the setup looks whether its own server
answers, and starts it as in a first run where it does not. The server is its own where the address
reaches only this computer and the records here have the job (`Setup.keeps_them`): another account's
server and one behind a tunnel have such an address too. Then it looks whether the recorder runs.
Where it does not, the setup looks at what the recorder needs, starts it and waits until it records,
and takes no other step of a first run. With `--join`, and with `--job` and another job than that of
the pairing, it starts nothing, because the screen would be recorded for the wrong one, and says
that `jobos client leave` ends the pairing first. At its end it names what is missing, with the
words of the commands that bring it: what the recorder needs, also beside one that runs, which of
the two roles no entry starts at the next login (`not_at_login`), and on the server's computer what
reads the words and an agent for the job. It asks nothing about them, except where there is no agent
at all: there it offers one each time, as a first run does.

A second copy of JobOS on the account, set apart by `JOBOS_HOME` or by `jobos --home DIR`, has
entries of its own. Their names carry the first eight hexadecimal digits of the SHA-256 of that
directory, and they pass the directory on with `--home`, so neither copy's `off` touches the other's
entry. A sentence of JobOS that names a command names it without that option, but for those of
`jobos uninstall`, and typed as it stands the command reaches the first copy where `JOBOS_HOME` is
not set.

A program that is started at login has no terminal, and under `pythonw.exe` it has no standard
output and no standard error at all. `jobos server run` and `jobos client run` then write to
`server.log` and `client.log` in the state directory. At one mebibyte the file becomes the one
older file, `NAME.1`, and a new one is begun. Beside the log the program notes the number of its
process, which is how `off` on Windows tells a role that the entry started from one that a person
started. On macOS the agent names the same two files for what its role prints. launchd would make
them readable for every account, so JobOS makes them first and closes those that are there. The role
has a standard error there, so the bound does not apply. The recorder keeps a log of its own on
every system, `recorder.log` in the state directory.

What a command prints holds other people's text in places: a note, a transcript, the name of a
computer or of a file. So `jobos` does two things to its standard output and its standard error
before it reads the words of a command. On Windows it has a file or a pipe written in UTF-8, as
Python writes one there from version 3.15 on, and not in the code page of the system, which lacks
most characters. A console stays as Python opened it, and so does every stream where
`PYTHONIOENCODING` names an encoding. And on every system a character that the encoding of a stream
lacks is written as an escape, and does not end the command with an error. The ends of the lines
stay, and a stream that cannot be told is left as it is, as is a process that has none.

Where the program that reads a command's output has ended, as `head` does after its lines, a command
that is done ends with its own status and says nothing. One that is still printing ends there with
status 1 and says so, because it can have been in the middle of a change. The system's error is the
same for every pipe, so it is named under the two streams, where it arises.

A terminal goes on in a new row wherever a line reaches its edge, in the middle of a word too, and
most sentences of JobOS are longer than a terminal is wide. So what goes to one is broken between
words, behind the same two streams (`jobos/rows.py`), and no command has to do it. Any other stream
gets every byte as it was printed, and so does a terminal with `--json`. A line that begins with two
blanks belongs to a table and stays as it is. What a person copies from a line stays in one row: a
command, a path, and what stands between backticks. The setup makes its rows itself, by the same
rules, because the answer to a question stands behind the last of them.

### The icon

A recorder that has ended says nothing. So a third role beside the server and the recorder watches
what is recorded: `jobos client icon run` (`jobos/client/icon.py`). It is a process of its own,
because it has to be there when the recorder is not, and because a fault in it must not end a
recording. No module of the recorder names it.

Every fifteen seconds the watch (`jobos/client/watch.py`) asks two things. Has a file of the picture
or of the sound in the ring grown since the last look? And is somebody at the computer: is the
screen not locked, and is the last key or movement of the mouse less than ten minutes old? A look
with a no to the first and a yes to the second counts fifteen seconds, and at five minutes the
person is told. Time in which nobody is there or the computer sleeps counts for nothing. What the
recorder says of itself is asked for the reason alone, once it is known that nothing is written. The
watch keeps its counts in memory, so they begin anew with its process.

A notification says what is missing, why, and at its end what the person can do. macOS and Windows
cut it after four lines, so the watch holds each text to the room that its system has, and lets the
least useful words go first.

Two words of one kind are at least an hour at the computer apart, however often the recording ends
and begins in it. That something is recorded again is said after a pause with an end, and after the
person was told that the disk has too little room: they have to know that what they deleted was
enough. The two writers of a recorder do not begin in one moment, so a look at which one of them has
just begun again says nothing of the other.

While the screen is recorded macOS shows no notification, unless the person has allowed that, and
tells the program nothing of it. So on a Mac the icon says the words itself, in a bubble and at the
head of its menu: what the watch says while the icon shows that JobOS records or where the person
has not allowed the notifications, and what came of a click always. A deletion ends with JobOS
recording again, up to two seconds before the icon shows that.

What a person sees is the work of a face, a program for each system that knows no rule and no word
of JobOS. The two talk over pipes in lines of one JSON object each, which the head of `icon.py`
lists. `tests/face_lines.json` holds lines of every kind, and the tests of both sides read it. On a
Mac the face is the helper application, because macOS shows the icons and the notifications of
applications alone: launchd starts `JobOS face PYTHON -P -m jobos client icon run`, and the
application has the program as its child. On another system the program starts the face. Either ends
when the other has.

On Windows the face is `jobos/client/icon_windows.py`, which calls Windows through `ctypes` alone. A
window that nobody sees gets the clicks and hears that the Explorer has started anew, which forgets
every icon. By the name of that window `icon off` ends the face, because Windows has no signal that
asks a program to end. Windows signs a notification with the name of the program, here Python. So
the face gives its process an identifier and writes JobOS's name and picture for it into the
account's registry. `icon off` and `jobos uninstall` take that key away.

Windows shows no notification of a program like this one while another one fills the screen, and
keeps none for later. It says so to a program that asks. The face refuses a word of the watch then,
the watch takes it back, and its next look decides anew, so nothing is said that is over by then.
What came of a click stays true, so the face keeps it until Windows shows notifications again. Of
"Do not disturb" Windows tells such a program nothing.

On Linux the face is `jobos/client/icon_linux.py`. It imports nothing of JobOS, because it runs
under the distribution's Python: `gi`, the bindings of GLib, are a package for that one. The icon is
an object on the bus of the session by the protocol StatusNotifierItem, and its menu a second one by
com.canonical.dbusmenu; the panel draws both. Panels use different methods of the menu. Xfce's asks
with `AboutToShowGroup` and tells a choice with `EventGroup`, GNOME's extension with `AboutToShow`
and `Event`, and the face answers all four. GNOME has no place for such icons without an extension.
The icon's process runs there all the same, for its notifications, and says in `front/icon.json`
that there is no place. Without `gi` there would be neither, so no entry is made.

How many tasks are the person's, and to which of them a reply is ready, the icon has from the reader
of the chats, because it asks no server. The server says both with the plan that the reader asks for
each minute, and the reader keeps them in `reader-status.json`. For ten minutes after a plan its
number counts. The server names each reply once, and a notification that nobody sees is lost on most
systems. So the icon notes in `front/replies.json` what was named to it and what of that still
waits, and gives one notification for all that waits while somebody is at the computer and, on
Windows, while no program fills the screen.

GNOME tells how old the last key is, and on X11 the X server does. The X server of a login on
Wayland hears the keys of its own windows alone, so it is not asked there. Where nobody tells it,
the person counts as being there for as long as the screen is not locked.

The unit of the icon ends its main process alone (`KillMode=process`), because what a click has
started goes on without the icon, such as a browser. It starts before the desktop has told the
service manager of its display, so the face and the program that opens the page ask the service
manager for it when they need it.

`icon_menu.py` has every word of the menu and does what a click says, and a face only draws it. When
its menu is about to be seen, the face asks for a new line and waits half a second for it at most,
so the menu is right at that moment. From then on the number of the tasks stands still until
something is chosen, and for ten minutes at most, because the panels of Linux draw an open menu anew
where an item has changed and no face can say when a menu was closed. A click that takes longer than
writing a file starts a program of its own, in a session of its own, which goes on when the icon
ends.

A system has the role once it has a face (`icon._FACES`). Until then no entry is made, and no
command and no sentence speaks of an icon. The entry comes and goes with the recorder's, and `jobos
client icon on` and `off` do it for the icon alone. The process holds a lock on `front/icon.lock` in
the state directory, so that one icon runs for each copy of JobOS, and says in `front/icon.json`
which process it is, of which JobOS, whether the desktop has a place for an icon and how macOS
stands on its notifications.

macOS asks once whether an application may give notifications, and takes the end of a program whose
question is open for a no. So nothing of JobOS ends an icon while it waits for the answer, but for
the person's own `icon off` and `jobos uninstall`: `jobos update` leaves such an icon on the older
JobOS and says so. The settings that macOS gives an application call it denied during the question
too, so the application counts the question as open until macOS has given it the answer. macOS
itself can end the icon at that moment: it offers to quit and reopen an application that may record
the screen or use the microphone since a moment ago. The application cannot refuse that, because the
request looks like that of a logout. It ends with status 1, and launchd starts the icon again. So
macOS is not asked for the notifications before the icon has shown for ninety seconds without a stop
that JobOS records (`icon.ASK_SECONDS`). By then the person has most likely answered that offer, and
an icon that was ended begins to count anew. Whoever allows the microphone later can have the
question open at that moment, so the sentences that send them to its switch say to choose Later.

An icon that does not start fails neither the setup nor an update, because everything is recorded
without it. It ends after the server and before the recorder in an update, so that it does not
lengthen the time in which nothing is recorded, and last in an uninstall, before the application
that it runs as.

### The end of a call

The words of a call are worth most right after it, so the recorder has to know when it is over.
Silence says little: of 189 meetings of ten minutes and more, 46 in a hundred had 30 seconds in
which nobody said a word, and 32 had a minute. But the program in which one talks holds the
microphone for as long as the call goes on, and lets go of it at the end. So the recorder asks the
system every two seconds which programs listen to a microphone and which play sound, and tells by
that since when a call goes on and when it ended (`jobos/client/recorder/calls.py`):

| What | Value | Why |
|---|---|---|
| A program is in a call | it has held the microphone for 10 seconds and played something meanwhile | a page that asks which microphone there is, a word that is dictated and most voice messages are shorter |
| The call is over | its program has neither listened nor played for 5 seconds | one that changes to another headset or connects anew is back sooner |
| It is over too where the program plays on | the far side was quiet for 45 seconds since the microphone was let go, or that was 120 seconds ago | a browser goes on with the music of another tab, and nothing tells that from the voices of a call. The program can also have muted its person, who then listens |
| A program is in no call any more | it has had no sound open for 600 seconds, although it holds the microphone | a page that was left open in a meeting where nobody is any more would else keep back every record of the day |

The end is the last moment at which the program was seen with the sound, not the one at which it is
known. Calls of two programs that overlap are one. Where the last look is more than 30 seconds old,
nobody knows whether a call goes on, and nothing is said of it.

Each system tells which processes use the sound, and none asks the person for that:

| System | Who is asked | What one program is |
|---|---|---|
| Linux | the sound server, by `pactl` from its version 16 on (`calls_linux.py`) | the name of the program's file. A stream from the monitor of an output is no microphone |
| Windows | the audio sessions of every device, not of the default ones alone, because a calling program can have a headset of its own (`calls_windows.py`) | the directory in which the program's file lies, and each file by itself in the directory of Windows |
| macOS | the process objects of Core Audio, by the helper application (`macos_app/Calls.swift`) | the outermost application in which the program's file lies, and each process by itself where it lies in none, as that by which Safari plays (`calls_macos.py`) |

So the helper processes of a browser are that browser, and a tab with a call and one with music are
one program. The programs of JobOS never count, and on macOS neither do QuickTime Player and Voice
Memos: macOS says of both that they play while they record a sound.

No name of a program leaves the computer or is written down there. On Linux the recorder itself asks
and forgets the names at once. On Windows and macOS the feeder of the sound asks, which is a process
of its own, and hands the answer on in `front/sound.json` in the client's state directory. A program
stands there as a digest, made with a key that the recorder thinks up when it starts and writes
nowhere. What is said of a call is two times, `since` and `ended`, in the recorder's status and from
there in the client's reports and deliveries. The server goes by them when it says that [the record
of a meeting is due](#when-a-meetings-record-is-due).

**A microphone that comes over Bluetooth is open only while another program listens** to one,
whichever that is (`calls.Headset`). Most headphones over Bluetooth play music well or have a
microphone. Windows 11, macOS and Ubuntu 26.04 change them over to the sound of a telephone as soon
as any program opens it, and a recorder that held it open all day would spoil everything they play.
The microphone is closed ten seconds after the last look that found a listener, because a program
can let go of its own while its person is muted. Where nobody can tell who listens it is open, as
any other microphone is. While it is closed the near side is silent, and the far side goes on. The
report of the capture module has `headset` while this rule is in force, and the status says it.

On Windows the feeder of the sound decides it. Such a microphone was found by a bus whose name
begins with `BTH` (`PKEY_Device_EnumeratorName`), or it is in one container with a Bluetooth device
(`PKEY_Device_ContainerId`). The second is needed on laptops whose own sound chip speaks with the
headphones, as with Intel's Smart Sound: there the driver of that chip has found the microphone.
Where Windows says neither, it is a microphone like any other. The module for Linux goes by a mark
of WirePlumber (below). On macOS the microphone is open all the time so far.

### Store and forward

The uploader sends each segment of its pairing once the recorder has closed it, verifies that the
server has the same bytes (SHA-256), and only then removes it from the ring. A computer that cannot
reach its server keeps recording into the ring and catches up when the server is reachable again.
The ring has two limits. Past 40 GiB of its own (`max_bytes`) the recorder deletes the oldest
segments, delivered or not. While less than 2 GiB are free on its disk (`min_free_bytes`), it writes
nothing and deletes nothing: what fills a disk is seldom the ring, so each segment that went would
bring the room back for some seconds, until none was left. The recorder goes on by itself once
256 MiB more are free, and says until then why nothing is recorded. On a disk without any room its
status is written over the one before, because there is none for a second file.

A segment is on the disk before the server hears of it. A loss of power would otherwise leave the
ring with a shorter file than the server has, which counts as changed and would be sent into the
place of the whole one. On a Mac both sides wait for the drive as well (`F_FULLFSYNC`), because
`fsync` alone leaves a file in its memory there. The server writes a file and the directories with
its name to the disk before it says that it has the recording. Where the disk fails or is full, it
refuses the delivery and has the file sent again. Any other error at a directory is passed over,
because some file systems refuse that request every time.

The client always dials out; the server never opens a connection to a client, so a client needs no
open port, no tunnel and no inbound firewall rule. The server says that it has a segment only while
the file lies in its archive with the size that its index holds and no upload of the same bytes
waits to be moved there. An upload whose last piece arrived in a request that did not finish is
completed when the client next asks where it stands. A segment is sent again when its file grew
after the first delivery. The server checks the new bytes, takes them into its index, and only then
moves the file over the earlier one, so a delivery that the index refuses leaves the earlier file as
it was. The moved file is written to the disk before the client is told, because the client then
deletes its own copy. On Linux and macOS the directory that holds its new name is written as well,
and where directories were made for it, each of them and the one above. Windows writes no directory
on request, and a file system that refuses it for one does not keep the server from taking the
recording.

The newest file of a track may still be open in its writer. Where no recorder says so, the uploader
leaves it alone until it has been still for a minute. While recording is paused it need not wait:
once a status that the recorder wrote after the pause began says that both writers are stopped and
names no file that an encoder still has open, the next pass sends what they wrote last. Where it
still names one, that file waits for its encoder, and the newest of the other track for its minute.

An older file can be open as well. At the end of a period the recorder opens the next file before it
ends the encoder of the one before, which then still writes the pictures that it has held back and
the length of its file. So the status of the recorder names for each track the file that an encoder
has open, and while two of them run that of the older one. The uploader sends and removes what began
before the named file. The named one is left alone for as long as it is named, however long ago it
was last written: where the clock is set forward by an hour, that is an hour ago at once. A file
after it has begun since the status was written, and waits until the next one has been there for a
minute. The uploader believes the status only while the recorder runs ([The ring](#the-ring)): the
last status of one that was killed can name for ever a file that nobody writes. Where the status
names no file of a track, as that of an older recorder does not, a file that has a later one counts
as closed a minute after the later one began, because the recorder ends an encoder within seconds or
kills it. The time of a file's last write does not tell it: on Windows that time can stay where it
was for as long as the file is open. ffmpeg ends a file that it cuts itself, as it does for the
sound, before it opens the next one. The seconds that an encoder has to end are counted in waits and
read from no clock, so it still has them where the computer has slept in between.

A file can be named by a moment that has still to come. It was begun before the clock was set back,
as on a Linux beside Windows once the network has told the time. Such a file says nothing of the
others. Taken for the next one after a film that has just begun, it would end that film, and while
the film has no picture yet, it would be removed as a file that holds nothing. ffmpeg would write
all that follows into a file without a name. On a Mac that cost 2 minutes and 52 seconds of the
picture at one change of files. The file from before the change of the clock is itself sent and
removed a minute after its last write, or at once where that is a moment to come as well: when the
clock comes to its name, the next file is written in its place.

The end of a call does not wait for the end of its five minutes. Where the call is over ([The end of
a call](#the-end-of-a-call)) or the others have fallen silent, the recorder closes the file of the
sound, goes on with a new one and has the closed one sent. It does so once for the end of a call,
and not at all where a file was closed since that end. The silence it hears in the file that it
writes (`jobos/client/recorder/listening.py`), also where it knows nothing of calls. In
each pass it walks through the packets that ffmpeg has added to that file. No program is started for
it and nothing is decoded. A second is loud when the far side took more than 900 bytes in it and its
packets differ in size, because those of digital silence are all of one size. In a call in Chromium
on Debian 13, into which a real meeting was played, each of 513 seconds took 3035 bytes or more, in
packets of 12 sizes or more. Each of the 124 silent ones after it took 2016 to 2142, in packets of
one size. Before any sound had played, a silent second took 138 to 165.

The file is closed when at most three of the last 45 seconds were loud and at least 15 of the 300
before them. So a chime does not begin the quiet anew, and a short video closes nothing. It is
closed once more a minute later where the far side has stayed quiet, because the person can have
spoken on, and after that only when the others have talked again. In four recorded meetings of the
AMI corpus, of 160 minutes together, each heard from the seats of its four people, this closed no
file before the end, and the first one 45 to 48 seconds after it. No file is closed in its first ten
seconds, because two files that begin in one second have one name, nor in the ten seconds before its
period ends, because that end closes it. Whether something was a meeting is for the server to say
([Meetings and transcripts](#meetings-and-transcripts)). A quiet that was no end costs two small
files more. On macOS a person who speaks at that moment also loses about a tenth of a second: 0.09
to 0.13 seconds were in neither file at twelve early closes. On Linux and Windows the two files
overlap there. The file is also closed where silence costs as many bytes as sound, for the sake of
its encoder ([Capture per system](#capture-per-system)).

A film is closed before that end where somebody waits for it. `jobos setup` does, because it ends
with the person's own screen as it was recorded, and so does the server of the same computer where
an agent is asked about the last minutes ([The last minutes](#the-last-minutes)). Each writes
`close-film.request` into the recorder's state directory, the setup as soon as the recorder runs.
The file holds a word, as the request for a pass does, the moment, and who asks. While the recorder
records, it looks for the file four times a second. Once its film has twenty seconds, both writers
begin a new file, and the closed film is sent as soon as the next one is there
(`Ring.close_on_request`). The seconds count from the first picture where that came after the
request, and otherwise from the second in the name of the film. A film whose period ends within
twelve seconds of that is left to the end of the period, since two files that ffmpeg names could get
one name there. A pause or another end of the film before that has done what was asked for.

On Wayland a new reader of the share has no picture for as long as the screen stands still. With
three seconds for the old programs, 12 and 26 seconds of a still screen were in neither file on
Debian 13 with GNOME 48. So the film goes on there until the next one has begun, for up to 65
seconds (`first_picture_seconds` of the capture): the clock of the desktop changes the screen every
minute. New programs that end meanwhile are started again, as the feeder does that gives itself
twenty seconds for its first picture. After the 65 seconds they are given up, and so they are twelve
seconds before the end of the period, in whose second the clock changes and both could begin a file.
The end of the period closes the film then. Of several screens the next film waits for a picture of
each, because the one that runs has them all. A film that begins alone waits five seconds, and the
place of a screen without a picture is black in it. Programs that are started because something else
is to be left out from now on do not wait for this: what the person has just asked not to record is
not recorded for another minute.

A request is followed once. The recorder knows it by its word where it cannot remove it. While
nothing is recorded, as before the person has allowed it, the one of the setup waits, and after ten
minutes it is removed without being followed. That of a question is removed after one minute, and at
once where the film that runs began after the question, because what was recorded up to then is
closed. The setup counts the same seconds down and gives the film half a minute to arrive. After
that it waits for the end of a period, as it does with a recorder that does not know the request.

When a file of the sound is closed, early or at the end of its period, the recorder asks the
uploader for a pass by the request that `jobos client leave` writes as well. It does so once the
next file is there and the status names that one as open, since the uploader goes by both. In the
part `audio` of the status it says since when the far side has been quiet (`quiet_since`): a second
since 1970, null while it is not quiet, and nothing where that is not known.

Before the uploader sends a piece of a file, it compares the size of the file and the time of its
last write with those from before it took the digest. Where the file has changed, it sends no more
of it: the digest that the server was told stands for the bytes from before. The next pass delivers
the file anew.

What the server has taken is noted in `uploaded.json` in the client's state directory after each
recording, and leaves the ring at the end of the pass. Where the note cannot be written, as on a
full disk, the pass goes on: what the server has leaves the ring all the same, which makes room. The
pass counts as failed at its end. Of a recording that is still in the ring the next one asks the
server again, and hears that it has it.

A recording that cannot be read waits, and the others are sent without it. On Windows another
program can have one open for itself, and a disk can fail at one. No pass fails for it. The next
ones try it after the others, because a disk that fails can take as long as a pass to say so. The
log names it once, and `jobos client status` as long as it is the oldest one that waits.

When the server does not answer, or refuses with an error that does not end the pairing, the
uploader notes it in `unanswered.json` in the client's state directory, for `jobos client status` to
say: the time of the first such pass in a row, the server's words for a refusal, whether another
program answered in the server's place, and the time of the next pass. The note is removed once the
server has taken a recording or a report. After passes without an answer the uploader waits 15, 30
and then 60 seconds, because a look at a server that is away costs one connection. After refusals,
and after errors with files of its own computer, the waits grow to five minutes. The first pass
after a failure spends one second on sending, and the next one follows at once with the rest: what
the server took is known only at the end of a pass, and the note stands until then.

A recording is to be delivered only under the pairing it was made under. So `jobos client leave` has
the ring delivered before it ends the pairing, unless it is told to delete the recordings. A
recorder that runs is paused for that, which closes its files, and its uploader sends them; where
none runs, the command makes the pass itself. Either way has thirty seconds. The uploader may be in
one of its waits then, so the command writes `deliver-now.request` into the client's state
directory, once at the start and once more when the files are closed, and the uploader looks for
that file every second while it waits. The file holds a word by which the uploader knows a request
that it has taken and could not remove. The pass that follows a request also tells the server how
the computer stands. What did not reach the server stays in the ring, and the command says how much
it is, and why where a note tells. When a computer is paired anew, what is still in its ring goes to
the new server only if the earlier pairing was with the same server, at the same address, for the
same job. Otherwise the recordings that no server has are moved out of the ring, to a directory
where nothing sends them. Those that a deletion is still to remove stay in it: the uploader removes
them and never sends them.

A pairing looks only into the directory that the settings name then. That one can be on a volume
that is away, and recordings can lie in another one that the settings name again later. So the note
of whom the recordings are made for, `recorded-for.json` in the client's state directory, also says
since when, and no pass sends a recording that began before that moment, by the second in its name.
The pass that meets one moves it out of the ring as a pairing does, once no writer has it open, in
the time that the sending has left. From another volume the file is copied, and the original goes
once the copy is whole and on the disk. A pairing for the same job on the same server keeps the
earlier moment, unless that is still to come by the clock. The note also keeps the pairing before
the one in force, with its moment, because the directory for what is set aside is named after its
job, or `unknown` where the note does not tell it. A note without the moment, as an earlier JobOS
wrote it, counts from the time at which its file was written. Where there is no note, or one about
another pairing, nobody can tell whose the recordings are: nothing is sent, and the log and `jobos
client status` say why. Where the directory itself is not found, `jobos client join` and `jobos
client leave` say so.

A person can remove JobOS and keep the recordings ([Removing](#removing)). The two notes stay with
the ring then, as long as `uploaded.json` names something in it, and `recorded-for.json` says that
the ring is `kept`. That is written before the pairing goes, so it holds as well where the files
stay for a role that may run, or where the command is ended before it is done. Where it cannot be
written both notes go, and a pairing without them moves the same recordings aside. Where neither can
be done, the computer stays paired. A pairing that is made later, for whichever server and job,
sends none of
what is there and removes none: `jobos client join` moves all of it out of the ring, or a pass of
the recorder does where the ring was on a disk that was away. What a server has gets a directory of
its own there, with `.sent` in its name, so that nobody counts it among what no server has. Where
the person wanted the recordings deleted and one of them could not be removed, both notes stay with
it too, and the next run removes them after the last recording.

This goes by the name of a recording alone. The second in it is that of the computer's clock, so a
clock that was wrong can put a recording on the other side of the moment. And the name does not say
which computer made it: where two of them record into one directory, each takes for its own what the
other records there after it was paired itself.

A person can take back a stretch of time at the computer that recorded it (`jobos client delete`).
Before the command asks them, it asks the server what the deletion would remove there and what would
stay (`deletions.look`), and says it in the question. It waits five seconds for that at most, and
asks the person all the same where no answer comes.

When it has deleted, its first line says that nothing of that stretch is left. It says so only where
the deletion is complete here and at the server, and where the server has told beforehand that it
keeps nothing of an earlier pairing. How far the recordings reach that went is told as the reach of
a part (`describe.went_whole`): a recording of the picture can begin minutes before the stretch,
while one of the sound was closed before it and stays. The icon says the same two sentences, to the
minute.

The deletion is written to `deletions.json` in the client's state directory before anything is
removed, and leaves it only when no recording of the stretch is found here any more and the server
has removed everything. For as long as it is in the list,
the uploader sends nothing of a recording that holds a moment of the stretch, under this pairing or
a later one. It asks at the start of a pass, before each recording and before each request that a
recording takes: the command can have removed a file that the uploader has open and could send to
its end. So of a recording that is being sent when the deletion is written down, only the piece that
has left still arrives. A server that deletes the stretch removes what has arrived of it and turns
away whatever comes later. One that refuses the deletion keeps what has arrived: the whole recording
where that piece was its last, and otherwise a delivery that was not finished, which no record names
and which stays until the server's owner deletes the stretch. At the start of each of its passes the
uploader goes on with what is left to do, and removes a recording of the stretch that has turned up
since, as on a volume that was away. A computer that leaves its server does the latter before it
asks that server a last time: once the server has carried a deletion out, it leaves the list, and
nothing here would tell its recordings from others. Where the ring is not found then, the deletion
stays on the list until it is. A list that is there and cannot be read ends
each pass before anything is sent: nobody knows then what must stay. A stretch up to now ends when
it was asked for, or where the command's own pause has closed the files. The end is written down
before the server hears of it, so a request that is repeated names the same two moments.

Which recordings hold a moment of a stretch is one rule for both sides (`ring.may_hold`): a
recording holds every second from its start to its end. One whose end nobody knows is taken to reach
ten seconds past its period: the newest of a track while its writer may have it open, and a file
that was never closed and cannot be read. The newest file of a track is not deleted while a writer
may have it open, so where the recorder may be writing a recording of the stretch, recording is
paused until it is closed. The flag of that pause holds the deletion's identifier, by which the
uploader ends the pause where the command is gone. The uploader ends it as well where the recorder
has stopped its writers but could not end an encoder, and a minute has passed since the deletion was
asked for: nothing would be recorded for as long as that encoder runs. Its file is deleted once the
recorder has begun the next one. A pause of the person's has a flag without a text, or with the end
of the pause in it. `jobos client pause` and a stop at the desktop's own sign write theirs also over
a deletion's, and no deletion ends it. A stop at the sign has no end, also where it comes during a
pause that has one. The pause that `jobos client leave` makes for its last delivery has no text
either, so where that command is killed, recording stays paused until the person resumes it.

A person can end the share shortly before a deletion pauses, and the recorder looks only every five
seconds. So where the recorder ends the process that holds the share on Wayland for the pause, it
reads what that process has said by its end, and judges an end of the share as any other ([Capture
per system](#capture-per-system)). That process asks the desktop a second time about a second after
the end of a share. Where it is told to stop in between, it finishes that first, for two seconds at
most, and stops without a word where an answer takes longer. While its share is open it stops at
once, and what ends the share then is nobody's stop. An end that is found while the screen is locked
counts as the lock's. On macOS the programs that feed the writers tell by how they end that a person
has stopped the stream in the menu bar, and the recorder reads that also where it has ended them
itself for the pause. The one that feeds the sound looks at the helper application in every turn,
about 25 times a second, and once more when it is told to end. While recording is allowed, the
module reads those ends as well and makes the person's pause before the recorder looks at the flag
itself, so both programs end in that pass, and none is started while the person's pause is in force.
Before the recorder starts a writer, it looks whether one of these programs has ended with a stop,
and starts none then. At a change of files it starts none on macOS, where one writer goes on from
file to file ([Capture per system](#capture-per-system)). Where the recorder closes the file of the
sound early there, it replaces the ffmpeg alone, and before it starts the next one it looks whether
the program that feeds it still runs. Where the module of a package tells of a
stop in this way and has a writer for each file, the programs for the new files start first, and the
recorder reads how the old ones have ended once it has ended them. Where a stop is found that late
in a pass, the new programs run already, and end in the same pass.

A file that another program holds does not keep recording paused: the deletion notes that its writer
had closed it, and the uploader removes it once it is free. After the removals the recordings are
looked for once more, and where their directory is not found, the deletion waits until it is. A
directory that is there counts as found, also an empty one on the mount point of a volume that is
away, so a deletion can be finished while recordings of its stretch are on the volume ([The
ring](#the-ring)). Once the volume is back, the uploader sends none of them and removes them, for as
long as the deletion is in the list. A server that has carried it out turns them away, and they are
removed then. Only their time tells such recordings from others. So what a computer records after
its clock was set back into a stretch of the list is removed as well, on Linux and macOS also the
file that is being written, and a server that has deleted the stretch turns such a recording away
for good. A recording that the server calls deleted and that cannot be removed here is entered in
the same list by the name of its file. A deletion that the server refuses for good, because the
stretch began too long ago or its owner lets no computer delete, stays in the list for good, and so
does one of a computer that was not paired: no server turns away what comes back of its stretch.
`jobos client status` speaks of a refusal for seven days, and after them only where something of the
stretch is here.

### Capture per system

The recorder gets its pictures and its sound through a capture module. JobOS has one for each
system, and the setting `capture` in `recorder.json` can name another that a package brings
([Extension points](#extension-points)). These are the modules of JobOS:

| System | Screen | Sound | What the person grants |
|---|---|---|---|
| Linux, X11 | `ffmpeg` `x11grab` | PulseAudio or PipeWire: the default output's monitor and the default input | nothing |
| Linux, Wayland | the ScreenCast portal, read through PipeWire by GStreamer | as X11 | the portal's screen-sharing dialog, once (`jobos client allow`) |
| macOS | ScreenCaptureKit, through a small helper application | ScreenCaptureKit (system sound and microphone) | Screen & System Audio Recording, and Microphone: for the helper application, or for the terminal while the recorder is started by hand in one |
| Windows | Desktop Duplication through `ffmpeg` `ddagrab`, one program for the screens of the first graphics adapter; GDI as a fallback | WASAPI: loopback of the default output and of the default one for calls, and the default microphone for calls | nothing |

On X11 and on Windows a hardware H.264 encoder is used where it passes a test encode (VA-API; Quick
Sync, NVENC or AMF), and x264 otherwise. On Wayland the encoder is x264, that of GStreamer or, on a
GNOME that tells its windows, that of ffmpeg. On macOS it is VideoToolbox, which encodes in software
on a Mac without a hardware encoder. The encoders of the graphics chips take 4,096 pixels each way
as a rule, and several screens can be wider than that. So the test encode has the size that is
recorded, on X11 after one of a small picture. There a later change of the size brings no new
choice, and on Windows an encoder is chosen anew for another size. x264 takes up to 16,384 pixels
each way, and several screens that are larger together are made smaller. At ten pictures a second
x264 took 0.34 of a core of a Ryzen 9 7900X for two screens of 1,920 by 1,080 pixels that both
changed all the time, and 0.21 for one.

The recorder takes ten pictures a second, or as many as `fps` in `recorder.json` says, and through
GDI ten at most. More of them cost more of the processor, on Wayland and through GDI also while the
screen stands still, because every picture is encoded there. ScreenCaptureKit and Desktop
Duplication hand over only what has changed. On X11, and on a GNOME that tells its windows, a feeder
passes over a picture that equals the one before it. While nothing changes the last picture is
written again once a second, so that the file keeps growing.

On macOS, on Windows and on X11 all screens of a computer lie in one picture, and on a GNOME that
runs JobOS's extension those that the person shares. Nothing behind the recorder has to know of them
then: the ring, the server, the page, the reading of the words and a deletion are the same for one
screen and for three. With a film for each screen every one of these would have to tell them apart.
An X display is one picture already, and is recorded with its screens where the desktop has them.
For a system that hands over each screen by itself `screens.arrange` says where it lies: beside the
others from left to right, with their upper edges at the top, or below and above them where each
stands above or below every other one. No gap is between them, and what they leave free is black. A
person can have the main screen recorded alone. That is the setting `screens`, which `jobos client
screens` writes, and the only one in `recorder.json` that the recorder reads again in each pass.
Another choice begins a new file, and so does a screen that comes or goes, because the picture has
another size then.

On Windows Desktop Duplication hands over a single screen, by the graphics adapter and the number
under which DXGI has it. Those of the first adapter are read by one ffmpeg, which writes each into a
pipe of its own (`windows.grab_outputs`). A screen of another adapter has a program to itself, and
with an ffmpeg before release 7.0 every screen has. `shared.Together` puts the newest picture of
each into its place in the whole one. What judges and writes the pictures (`feed_screen`) reads that
as it reads one program. Python takes 0.5 to 0.9 milliseconds to put 1,920 by 1,080 pixels into
their place. What two screens hand over within a tick of the rate is in one picture, so two that
both change do not make twice as many for the encoder. A program that hands over changes alone is
silent while its screen stands still, as the second one of a desk often does. The first picture of
such a screen is cut from one that GDI takes of all of them. GDI takes more of these, ever more
seldom, by which a program is found out that is silent although its screen changes.

They share a program because Windows lets no more than four programs of a login read screens this
way at a time, and at a change of files the new ones begin before the old ones end. Three screens
with a program each made six. Two of the new ones were refused, and their screens stood still in the
recording for up to four seconds, every five minutes. With one program for all three they stand
still no longer at a change of files than between two pictures at any other time. That was tried
with the graphics chip that [the guide](docs/install.md) names.

A screen that cannot be taken does not end the recording of the others, unless they share its
program: then all of them keep their last picture until it runs again. A screen with a program of
its own keeps its last picture while that is started again. After ten seconds of that the feeder
ends, and the next one reads all of them through GDI, for which one program is enough. Where that
gives no picture either, the main screen is recorded alone, the status says so, and after ten
minutes all of them are tried again.

A recording has a key frame every five seconds. Key frames are most of what a still screen takes on
the disk, so they are not closer together. They are not farther apart either: the picture of a
moment is decoded from the key frame before it, [the words on the
screens](#the-words-on-the-screens) are read from key frames alone, and where ffmpeg cuts the files
itself, as it does on Wayland, a file can begin only with one.

On Windows the encoders of the graphics chips mark the key frames that they are asked for only where
an option of their own is set, and the recorder sets it. The one for AMD's chips, `h264_amf`, has
that option since ffmpeg 8.0; without it, it marks only the first picture and every 600th. So the
short test encode, by which the recorder chooses the encoder, asks for a second key frame, and an
encoder that marks none gives way to the next in the list. In the end that is x264, which takes more
of the processor. That is read from the source of ffmpeg. No computer with a graphics chip of AMD
has been tried.

A file begins up to five seconds after its boundary, and on macOS up to seven where the screen goes
still just then: a picture comes once a second from there on, so the key frame can be one late, and
ffmpeg opens the file with the picture after it. That is the arithmetic; the latest that was
measured, with such a moment made on purpose, was 6.9 seconds.

Something is missing between two files where each has a writer of its own and the one before is
ended at once. At changes of files in virtual machines so much of the sound was in neither file:

| System | Changes | Seconds in neither file |
|---|---|---|
| macOS 27.2 | 8 | 0.29 to 0.41 |
| Windows 11 | 42 | 0.39 to 1.01 |
| Debian 13, X11 | 40 | up to 0.43 |
| Debian 13, Wayland | 39 | up to 0.21 |

A stream of macOS takes longer to begin than the one before it takes to end. On Windows a new
program has to open the two devices first, and on Linux an ffmpeg has to connect to the sound
server. So one writer of the sound goes on from file to file on each system, and one of the picture
on macOS and on Wayland, and ffmpeg cuts the files. None of the sound was missing or doubled then,
at 23 changes on macOS, 42 on Windows and 94 on Linux.

ffmpeg begins the next file of the picture with the first key frame that comes 0.05 seconds or more
after the boundary, and that of the sound with the first packet that does, and the file before goes
on until then. The 0.05 seconds are there because the clock by which ffmpeg names a file is some
milliseconds late.

For the picture on X11 and on Windows the recorder starts a writer for each file. It does so in its
first pass after the boundary, and its passes are five seconds apart. It ends the writer of the file
before once the new one has begun its own. So the two files overlap, by less than a second as a
rule.

Such a film is named by the second in which its first picture came, because every question about a
moment is answered by the name and the time in the film together, and the first picture is time zero
of the film. ffmpeg opens the film when it has that picture, and names it then. A name given at the
start of the programs is too early by the time that the first picture takes. That was 0.4 seconds on
a virtual display of X11 at rest and up to 2.7 with every processor at work, and on Windows 11 one
film was 20 seconds off: while Windows shows a question of its own, no program has a picture.

A film can still be named up to about two seconds late where the encoder of a graphics chip is slow
to open, because ffmpeg opens the film only after that. On Windows that was so for 5 of 51 films
with three recorders at work on one chip, and for each of six with every processor at work. Without
a graphics chip it can be more: on a slow laptop with Windows 11, all of whose processors a film in
the browser had taken, two films were named 4.2 and 12.4 seconds late. A moment in such a film is
answered with a picture from that much earlier, and a deletion by time that ends in those seconds
does not reach the film.

The film before goes on meanwhile, until nine seconds after the boundary at the most. The server
finds no picture of a film later than ten seconds after the end of its period (`ring.LATE_SECONDS`),
and a deletion by time would leave it. The new programs run on then, and what passes before their
first picture is in no file. A film that is cut in the middle of its period goes on in the same way.
The recorder tells the feeder of a film at its start when that is over at the latest
(`shared.film_ends`), and it ends by itself then: on a computer that is fully at work the recorder
came 3.7 seconds late to end one.
After a change of what is left out it goes on for three seconds, and so does the sound. New programs
that end before their first picture are started again, and the capture module hears of it, so that
it can try its other way.

On Windows the programs that read the screen and encode its picture have the priority of the
person's own programs for one second out of every five, and run below it otherwise
(`windows.take_turns`). While others take every processor, Windows gives a program below that
priority no turn at all. That was tried on a Windows 11 with four processors and four busy
programs, one run of a minute for each figure. The film had 222 new pictures and none for 4.2
seconds at the most, where it had had not one before, and the busy programs got 9 percent less done
than beside a recorder that gave way all the time. With normal priority all the time it had ten
pictures a second, and the others got 22 to 24 percent less done at the same clock. New programs do
not come up at such a time whatever their priority, because their start waits for the virus scanner:
at a change of files the film before had ended, and there was no picture for 27 seconds, until a
processor was free.

Whoever reads the screen through GDI waits for everybody who is in the middle of a reading. A
program that is ended there is gone only after it, and below normal priority it gets no turn for
that while others take its processor. Once its feeder has ended, nobody gives it one any more. Tried
on a Windows 11 beside a program that never rested, two such programs were there for another 14 to
48 seconds. A third one waited up to 35 for one reading, and Desktop Duplication had no new picture
for up to 17. So it gets normal priority right before it is ended (`windows.last_turn`), and was
gone within a tenth of a second then. Its feeder does that, as behind a lock, and so does the
recorder, which ends the feeder at a change of files, for a pause and when it stops. The recorder
knows the feeder alone and finds the ffmpeg behind it in Windows' list of processes
(`windows.last_turn_behind`). Where the recorder itself is killed, its programs end with it as they
are. With films of a minute and a busy program on each processor that the recorder could use, the
longest time without a new picture at a change of files was 23 seconds in the mean of 20 changes
before and eight in that of 20 with this, 45 and 20 at the most. An ffmpeg that reads through
Desktop Duplication is there for as long after its end, and keeps nobody waiting.

ffmpeg does not cut the picture itself there. It names a file in the moment in which the encoder
hands over its first picture, and x264 holds pictures back: of a still screen, which has one a
second, the next file was named ten seconds after its first picture. The encoder on Wayland holds
none back.

A computer whose processors are all at work can leave a feeder without a turn for ten seconds and
more. The feeder goes on after that. It ends only where the computer slept or its clock was set, and
the next file then says when its content began. `shared.Rounds` tells a sleep from a wait by two
clocks, of which one stands still during a sleep. The film stands still for the time without a turn.
The sound of that time is silent on macOS, because nothing says there which part of it was lost.
Windows is asked to keep five seconds, and says of each packet when it was heard. So there each
sound that was kept is in its place, and only the rest is silent. Going on needs care in three
places where an end did not:

- ffmpeg cuts the files of the sound at the first samples behind a boundary. What is due for a time
  in which a boundary was passed would all stand at the beginning of the new file, and move
  everything behind it. So nothing is written then, and that time is in neither file. What is
  written before the boundary ends at it, because ffmpeg can have had no turn either and would read
  the rest behind it. For a time before the first sound of all nothing is written, because ffmpeg
  names the first file when that comes.
- A film of X11 or of Windows would go on long after its period, where the server finds no picture
  and a deletion by time leaves it. So the feeder of the picture ends where a new file was due while
  it had no turn. It does so on Wayland as well, because ffmpeg would put the encoded pictures of
  that time at the beginning of the new file.
- A picture can have been taken while no look was made at the windows, and show one that is to be
  left out and that nobody saw. So after two seconds without a look the program that reads the
  screen is started anew (`front.Judge.missed`).

A writer that goes on for days is to hear the default devices of now, and not those of the moment in
which it was started. The sound server tells the module for Linux at once that one has come or gone
(`pactl subscribe`), and the streams of the running ffmpeg are moved to the present ones. Every
thirty seconds and at the end of each period the module compares them as well, by their names and by
the numbers that the server gives them: a headset that was unplugged and is there again has its old
name and another number. Where a stream cannot be moved, where a side has none because there was no
device for it when ffmpeg was started, and where the only device of a side is gone, the
recorder starts the next ffmpeg before it ends the one before. On macOS and Windows the program that
feeds the writer follows the devices itself. The one for Windows asks for them twice a second. Where
Windows has another default output for calls than for everything else, it reads both and adds them
up. Of the microphones it reads the one for calls alone: two in one room would both hear the person,
each at a moment of its own.

A sound server can also let go of the streams of a program. ffmpeg takes that for the end of its
input and ends as after a whole file. The recorder looks four times a second whether a writer has
ended by itself, and starts it again in a pass that comes at once (`Writer.has_ended`). What is
missing then is the time that a new ffmpeg takes to connect, which was 0.3 to 1.3 seconds on Ubuntu
24.04. With the passes alone it would be up to five seconds more.

Where the server lets go of one stream alone, ffmpeg goes on with the other side. So the recorder
looks at every pass for a side that is more than five seconds behind the other in the open file
(`SoundFile.one_sided`), and tries another ffmpeg beside the present one, once in a minute at the
most. The present one ends when the new one has its file. ffmpeg begins none before it has something
of each side, and a microphone can be there and give nothing. The present one then goes on with the
side that it has. ffmpeg holds back what it writes while a side gives nothing, for up to twenty
seconds, so a side was away for about half a minute in the trials, and the other lost nothing.

A disk can take nothing for ten seconds and more while other programs write to it. ffmpeg writes the
file in a thread of its own, but unless it is told otherwise it reads no sound once eight packets
wait for that thread. On Linux it gives each piece the time at which it reads it. What the sound
server had kept meanwhile then came behind a leap of the clock, at which the filters end the file as
after a sleep (`linux.ENDS_AT_A_LEAP`), and it was in no file. Now a minute of the sound can wait
in memory (`supervisor.WAITING_PACKETS`). While the disk of a machine with Ubuntu 24.04 was stopped
for 14 seconds, ten times, and for 40 seconds, three times, nothing of the sound was lost. ffmpeg
names a file in the moment in which it writes its first packet. Where a change of files falls into
such a time, the new file is named by the end of it, and what it holds stands too late by as much:
by 8.9 seconds in the one trial.

The clock of a computer can be set by hours while the recorder runs. Windows keeps the local time in
it, so a Linux on the same computer begins hours ahead east of Greenwich, and hours behind west of
it, until it has asked the network. Each file is named by the clock and holds one stretch without a
gap, so what follows on such a step has no place in the file that is open. ffmpeg goes on in it all
the same: it cuts a file where the present period is less far on than at its last look, and an hour
later or earlier is just as far. So every program that feeds an encoder ends where the clock was set
by more than five seconds, back or forward (`shared.Rounds`), and on Linux the filters of the sound
end it there. The recorder begins new files at once, and its log says by how much the clock was set.
The step is measured by a clock that nobody sets and that goes on while the computer sleeps, so
neither a sleep nor a computer that was busy looks like one. Where ffmpeg reads the screen or a
device itself and no filter ends it, as without a capture module, the times in the open file are off
until the next one.

The files from before a step back have later names than those that follow until the clock has come
to them again. A writer whose files ffmpeg cuts knows them by their names and by the time of their
last write (`Writer.from_before`), so that the status names the file that is open and not the newest
name. The moments that the recorder had noted before the step fit no more either. A wait for one,
such as the seconds before programs that failed are started again, would last for as long as the
step is, with nothing recorded meanwhile. So the pass that finds the clock earlier than the pass
before ends every wait of a writer (`Writer._set_back`).

The microphone of Bluetooth headphones is open during calls alone on Linux (`calls.Headset`).
WirePlumber, the session manager of PipeWire, has headphones sound like a telephone from its version
0.5 on while any program records from the source that it marks with `bluez5.loopback`, and the
recorder would do so all day. By that mark the module knows such a microphone. PulseAudio and
WirePlumber before version 0.5 change headphones over only for programs that they take for those of
a call, and their microphones do not have the mark. ffmpeg can neither open nor close a side while
it runs, so the next one is started each time, and its file overlaps the one before at the beginning
and at the end of a call. Where the headphones have just become the default input, the ffmpeg before
is ended first, which costs a third of a second of the sound. The sound server has its near side
listen to them already, and WirePlumber changes them over half a second later.

An encoder of the sound keeps its state for as long as it runs. Opus spends 3 bytes on a packet of
digital silence, but 42 or 45 once the encoder has had speech or noise: it stays in its mode for
speech, however long the silence lasts. Of 36 sounds with which a Linux desktop announces something,
30 left it so. The server tells a call from silence by these bytes ([Meetings and
transcripts](#meetings-and-transcripts)). In a day of seven hours that one encoder had written, with
the recorder's arguments on Debian 13, it found neither of two meetings. With an encoder for each
file, one second of sound early in a file made a meeting of its five minutes. So the recorder
replaces an encoder whose silence costs that much, once it has lasted for 45 seconds, whatever was
heard before it (`jobos/client/recorder/listening.py`). The sound goes on in a new file then, and on
macOS the stream stays open. Where silence costs as much with the new encoder, as on a device whose
silence is constant and not quite zero, the next one is tried after an hour. Tests hold that the
server finds both meetings of such a day, also in the middle of it, and what silence costs with the
ffmpeg of the computer that runs them.

On Wayland a process of its own, the holder, keeps the share open, because it alone needs the
desktop's D-Bus and GLib bindings. One feeder reads the share from the first file of a session to
the last, and ffmpeg cuts what the feeder writes into the files. A desktop sends a picture when a
share is opened and when the screen changes, so a new reader for every file, as X11 and Windows
have one, would see nothing for as long as the screen stands still. An opening that fails is tried
again, and until one succeeds `jobos client status` says that the desktop has not allowed the share,
and why.

The holder gives the feeder a connection to PipeWire that every program of the person can open. The
portal has a method for that too, `OpenPipeWireRemote`, and up to its version 1.22.0 it can stand
still over it. The answer holds the lock of the share while PipeWire's library asks the portal
itself what it may do in real time, and the portal's main loop waits for that lock as soon as any
program leaves the bus. On Ubuntu 26.04 nobody got an answer from the portal for 75 seconds then,
and the programs that ask it for something at their start did not open.

The portal's connection has nothing on it but the share. The other one has every source of pictures,
the cameras too, and PipeWire looks for a new source where the one that a program asked for is not
there or ends. Asked for the number of a stream that had gone, it gave a camera on Ubuntu 26.04, and
the number itself is given out again within seconds. So the holder reads the stream's serial number,
which PipeWire gives once, and takes it only from a stream of a screen. The feeder asks for that
number, and says that it takes nothing else in its place (`linux.source`). Where nothing tells the
serial number, the portal is asked for its connection as before.

The portal says that a share has ended and not why. A person who ends it at the desktop's sign wants
the recording paused. GNOME also ends a share by itself, when the screen goes dark or is locked and
when its resolution or its scale changes, and after that the recording is to go on. So when a share
ends, and again a second later, the holder asks the desktop whether the screens are switched off
(the `PowerSaveMode` of GNOME's display configuration) or a screen saver is up (`GetActive`, of
GNOME's or the common one). It also notes when GNOME last changed the arrangement of the screens,
which explains an end up to two seconds after the change. GNOME always ends a share of which a
screen has gone or has another place, and on a busy computer the word of it can take longer. So such
a change explains an end for a minute. Where one of these explains the end, or logind has the
session locked, idle or over, the recorder opens the share again from the permission that the portal
saved, without the dialog. Where none does, the end counts as `jobos client pause`. The same becomes
of a share on another desktop that ends it by itself and answers none of these questions. While the
screen is dark the holder asks for no share: GNOME casts nothing then, and the saved permission is
lost with the request.

In each pass the recorder asks logind which login is at the screen and whether it is locked. On a
busy computer the answer can take longer than the two seconds that it waits. That says nothing of the
login's end, so what logind said last goes on to count for up to a minute: the films are not cut, a
locked screen stays locked, and a holder that waits for its next permission goes on waiting. Whose
doing the end of a share was is decided once logind has answered. The recorder's log has a line for
the first answer that is missing. Where logind is late before it has told of any login, the X display
beside a compositor on Wayland is not recorded in its place. That is the one which the compositor
runs for X programs, and it shows nothing else.

Between two passes the supervisor asks the capture module four times a second whether something has
happened for which the next pass is to come at once (`changed`). A lock and an unlock are such a
thing. Windows and macOS tell them to the recorder in one call. On X11 the feeder tells of the lock:
it asks before each picture whether one of the programs that lock the screen has its window on the
display (`front_x11.LOCKERS`), and ends with `shared.LOCKED`. It says so by the name of its process
before it ends (`shared.tell`), because Linux hands over an exit code only once no thread of the
process waits for the disk, and on a busy one that takes seconds. logind has word of the lock of
light-locker one to two seconds later, and of that of xfce4-screensaver never. Until the lock is
over the program `locked` asks the display twice a second, because the recorder itself waits for no
X server. GNOME ends the share at a lock, and on Plasma the holder does.

A thread of the feeder looks twice a second as well, because its loop can be waiting for the encoder
or for a file. The word counts until the recorder has acted on it, also that of the feeder before or
of the next one at a change of files, and nothing is started behind it before the question has been
asked anew (`supervisor.Lookout`). After a sleep the sound begins once the new feeder has looked for
a lock and found none, or after three seconds: for two or three seconds logind then says that the
screen is not locked.

A pass goes on for a while once it has asked for the lock. It can wait for seconds until a program
has begun or closed its file, on a busy computer above all, and the computer can go to sleep in the
middle of it. So the module is asked again, for the lock alone (`is_locked`): before each writer has
its turn, twice a second while the pass waits, and at the end of each wait between two passes
(`supervisor.Lookout`). At a yes the programs of the sound are told to end, no other feeder of it
begins in that pass, and the next pass comes at once. The age of the last answer goes by the wall
clock, because the other clocks stand still on Linux and on macOS while the computer sleeps. No
feeder writes a picture that is taken behind a lock, because the page of a day opens at the last one
of a film.

A portal deletes a saved permission as soon as it is given it for a new session, and gives the next
one with the answer that opens the session. Whoever ends the request in between has lost the
permission. A busy computer can take many seconds for that answer, as at an unlock while a call is
being written down, so the holder waits two minutes for each one. Right before it gives the
permission away it looks once more whether the screen is dark and whether the permission still fits
the screens that are there, because a dock can be taken away meanwhile. Then it tells the recorder,
which leaves it alone from there on, also through a lock and a pause. A holder that is told to stop
at that time waits two seconds more. Where GNOME shows its dialog, because the permission does not
hold any more or a lock came in between, the dialog stays for the person, and after ten seconds
without an answer the status says that the desktop may be asking. A refusal by the person, which
every portal tells with the code 1, is final. An opening that came to nothing in any other way is
tried again with the saved permission: after five seconds, after twice as long each further time up
to a quarter of an hour, and at once when the screen is unlocked, a pause ends or the recorder
starts. Once a share has been opened, no earlier failure counts. A permission that the portal
refuses as invalid, as from a damaged file, is left aside where a person asks for the dialog, and
counts as one that opens nothing otherwise. With an empty file the portal is not asked, because
without a permission it would show the dialog.

It is lost as well with a request that comes while a screen of the permission is missing, and GNOME
shows its dialog then. So where several screens can be chosen, `portal-tokens.json` has a permission
for each set of screens that was allowed (`jobos/client/recorder/permissions.py`), with the maker,
the model and the serial number of each screen, by which GNOME knows them. `portal-token` has the
latest one by itself, which is all that a JobOS from before that list reads. The holder asks GNOME's
display configuration which screens are on and opens the largest set that is there in full. Where
none is, it asks the portal for nothing, tells the recorder that a permission is needed, and looks
every two seconds whether the screens of one have come. GNOME ends a share when one of its screens
goes, and not when another one comes. So the holder looks for a larger set after such a change, and
ends the share itself where it finds one. Where nobody answers the dialog of one permission and
another one fits the screens as well, that one is opened.

KDE Plasma deals with a permission whose monitor is missing in the same way, and tells no program of
its monitors. The kernel says in `/sys/class/drm` which of them are connected and on, and PipeWire
names the one that a stream shows (`jobos/client/recorder/monitors.py`). So the holder looks at the
kernel's files once a second, and a permission is kept for the monitors that were on when it was
given, and for the chosen one without the others. Plasma ends a share when its monitor goes, and
that of all monitors together when one of them does. It lets a share go on behind its lock screen
and tells of the lock on the session bus, so there the holder ends the share itself. On every
desktop the recorder begins its next pass as soon as the holder has said that the share is over, and
the sound ends with the picture.

While a program shares the screen, Plasma switches "Do Not Disturb" on. A program cannot say that
nobody looks at its share, so the setup asks whether it may switch that rule off
(`jobos/client/plasma.py`). A file in the state directory notes that it did, and `jobos uninstall`
switches the rule on again.

macOS gives the permission to record to the application that it holds responsible for a program. For
all that is started in a terminal, that is the terminal. An application that macOS opens or that
launchd starts is responsible for itself. So `jobos client allow`, and the setup with it, have macOS
open the helper application, which asks in its own name, and what it is allowed holds for the
recorder that starts at login. Where the settings name the capture module of a package, the command
asks for nothing, on macOS and on Linux, because JobOS does not know what such a module needs. With
`none` it asks for nothing either: no capture module is loaded then that could read the request.
macOS tells the application at once that the microphone was refused. Of the screen it says only
whether the application may record it, which is no before an answer and after a Deny. So the command
waits for five minutes after a Deny too, says so before, and Ctrl-C ends the wait and not the setup.
A recorder that a person starts in a terminal has that terminal's permissions, and for that one the
setup names the program inside the application, which asks in the name of the terminal it is started
in. A screen that sleeps counts as locked, and a person who ends the recording's stream in the menu
bar has paused the recording.

macOS does not tell a program that runs of a changed permission: seen on macOS 27.2, where a person
switched the microphone on in System Settings. The program that records the sound goes on from file
to file and would never hear the person then. So the recorder asks a new process of the application
what macOS allows, every five seconds while something is missing and once a minute otherwise. Where
the microphone is allowed now and was not, or the other way round, the sound gets new programs and a
new file. Where the screen is not allowed any more, both streams end, and `jobos client status` says
what is missing.

The helper application learns of a click on Stop Sharing only after a moment: on macOS 27.2, in a
virtual machine, about 0.06 seconds after it for the sound, and after 0.01 seconds for the picture.
A change of files ends no stream, so a click is heard there as at any other time: twenty that came
within 0.3 seconds before or after one each paused the recording. JobOS itself ends a stream where
it stops recording, as for a locked or a dark screen, a pause or a deletion, and where it begins a
new one: all of them after the computer has slept, those of the picture when a screen comes, goes or
gets another size or place, and that of the sound when another microphone becomes the default, the
microphone is allowed or forbidden, or the sound service of macOS has begun anew. A click in the
last moments of a stream that ends so, or before the next one is in the menu, reaches no program
that could still tell the recorder of it.

That service (`coreaudiod`) is started again where a program brings a sound device of its own, as
some programs for calls do. The stream of the sound then goes on without an error and without what
the Mac plays. A Mac with a microphone has another default one for a moment, which ends the stream
as well. On one without, such as a Mac mini, the others in a call were missing until the next pause
or lock. Measured on macOS 27.3.1, the sound begins anew within two seconds.

A stream of ScreenCaptureKit shows one screen. So where several are recorded, the helper application
has a stream for each and puts their pictures into one (`Whole` in `main.swift`). `screens.arrange`
says where each lies in it, and the capture module hands the places over on the command line. The
whole goes out when one of the screens has changed, and no sooner than a tick of the rate after the
last one. The first waits for all of them, for two seconds at the most, and what no screen fills is
black. One process has all the streams, because two would each write `front/now.json` and the log of
the windows. A screen that macOS does not give, or whose stream ends, is gray while the others go
on, and is tried again every five seconds. A click on Stop Sharing ends a single stream. The helper
then stops the others and tells the recorder of the click.

The picture of all screens has 4,096 by 2,304 pixels at most, which is what the H.264 encoder of
macOS takes. Where the screens are larger together, the ones with more than one pixel per point are
made smaller first, and all by one factor where that is not enough (`screens.arrange`). In a virtual
machine with four cores of an M4, with a window that changed all the time on each screen of 1,920 by
1,080 pixels, the helper took 3 percent of a core for one screen and 7 to 8 for two. The feeder that
reads it took 4 to 5 and 7 to 8, and `ffmpeg` 2 to 3 and 4.

A screen that comes or goes, or gets another size or place, ends the program that takes the
pictures, and the recorder starts it with the new places in its next pass. While the screens sleep
macOS names none of them. That is no change, and the recorder keeps those of its last look. macOS
tells a process the mode of a screen only where the screen was there when the process first asked
for a mode (seen on macOS 27.2). A recorder runs for days, so it asks a new process about a screen
that was plugged in meanwhile (`pixels_per_point`). Otherwise it would take that one for no screen
at all, and record nothing once it is the main one, as the monitor beside a MacBook whose lid is
closed.

The helper application leaves the applications on the person's list out of the recording. The list
in force is `front/list.json` in the client's state directory. macOS puts the picture of a stream
together from the windows, and the filter of the stream says which applications it leaves out, with
the sound that they play. Both streams begin with a filter made from the list, and it is changed
while they run when an application of the list starts, when the list changes, and when a window is
found that it lets through. macOS names an application that can be left out only once it has a
window, shown or not, so the helper goes on asking after a start. In ten starts on macOS 27.2 the
name was there 0.15 to 0.4 seconds before the window could be seen, and a new filter was in force
within a tenth of a second after it was asked for.

A filter can leave out an application and let single windows of it through, and that is how a
private window is left out alone. While a browser has one, the filter leaves the browser out but for
the windows that are known for ordinary ones. So the next private window is in no picture from its
beginning, and the next ordinary one is in it once another filter lets it through, which took less
than a third of a second in the trial. Where the first private window of a browser comes up, the
film stands still until the filter leaves it out. A menu of the browser has no title that would say
whose it is, so the menus are missing until half a second after the last private window has gone.
The sound of the browser goes on, because macOS leaves out the sound of whole applications alone.

A window of any application that has words of the list in its title is left out in the same way, by
itself. The words mostly come into a window that the filter lets through. So the picture is gray
until another filter leaves that window out.

The browsers under `events` are asked by an Apple Event which of their windows are private
(`Events.swift`). macOS lets a program do that once the person has allowed it, for each browser by
itself, in a window of macOS that has a sentence of JobOS's in it. The list has these browsers there
only after the person's yes to JobOS's own question (`private_mac.py`), which their list keeps as
`ask_browsers`. From then on the command has macOS ask about those that run, and the recorder about
one that shows its first window later. An event goes to the process of a browser and never to its
name, because macOS starts an application that an event names.

The helper asks for the places and the titles of the windows whose mode is not `normal`, then for
those of the windows whose mode is, and reads macOS's list after the answer. It does not ask for the
modes of all windows and join them to the rest by their order: a browser tells its windows from the
front one on, and that order changes while one opens. A browser does not know the numbers that macOS
gives its windows, so a window is found by its place. The title decides where two have one place, and
for a window that Stage Manager has at the side of the screen: the browser tells its place on the
stage, and the list has the one of its small picture. A window counts as an ordinary one only once
every private one of the answer is found in the list, because one can have been moved meanwhile, and
as neither while more windows stand at its place than the browser told there (`kinds`).

Safari has no word for private windows in its dictionary. So it stands under `asked` and is asked
for the titles that a screen reader hears (`Titles.swift`). macOS has a single permission for that
and for all else that a program can learn of the windows of others and do with them, which macOS
27.3 can give for a single application. Nothing but the person's word has macOS ask for it. Before
that nothing even looks whether it is there, because macOS 27.2 puts a program that looks on the
page of this permission in System Settings. So `asked` is empty until the person has said yes to
that, which their list keeps as `ask_safari`. Safari is asked for its windows, and each window for
its number and its title. The function that tells the number is no public one. Without it the helper
does not ask Safari, since going by place and size would take two more attributes.

Tests read the sources of the helper and fail for any other event, for any other function or
attribute of the interface for screen readers, and for another place that looks for one of these
permissions (`tests/test_events_mac.py`, `tests/test_titles_mac.py`). That keeps what the person was
told.

A window of these browsers is private or ordinary for as long as it is there, so its browser is
asked until that is known and never again (`Browsers.swift`). What was said is kept by the number of
the window, because Safari does not name one on another space. No look at the windows waits for an
answer: a browser can hang, and while a question of macOS stands unanswered it holds up all events
and all questions about this permission. The film waits for half a second. From then on a window
that is not known is left out until it is, and `now.json` calls it `perhaps private`. One that the
browser does not count among its windows, as a sheet, holds the film for a second at the most, as a
new window of Firefox does. A browser that macOS refuses is waited for no more and asked again after
half a minute. `now.json` has under `browsers` what macOS said last of each: `allowed`, `refused`,
or `open` where it has not asked the person yet. The commands go by that, because the permission can
be taken away while the recorder runs.

A filter can still come too late, and it knows no titles. So the helper judges each picture before
it writes it (`Judge` in `Front.swift`). A picture is written if a look at the windows that is made
after its arrival finds none that is to be left out, and if it was taken half a second or more after
the first look that found none any more. Its time is the one that macOS writes on the picture: one
that has waited behind a slow encoder can show a window that has gone since. No picture from between
two looks is written where the first of them found a window and the second does not, because nobody
knows when it went, and a program that gets no turn can leave a second between them. The same half
second counts for a new window of a browser that was closed before it was known, and there no plain
picture takes the place of the missing ones. A window whose application the filter leaves out does
not count, from a tenth of a second after macOS has confirmed the filter. A plain gray picture
stands in the place of all others that are held back. A window that is covered by another one counts
as one that can be seen. macOS says nothing that tells a window through which a person can read what
lies behind it from any other.

With several screens each stream has a filter, a judge and a film of its own, so only a screen is
gray on which something is to be left out that the filter still lets through. The looks at the
windows are made once for all of them (`Looks`). `now.json` says `part` while some screens are gray
and others are not. The log of the windows names the window in front unless a screen on which it
lies is gray.

What cannot be told counts as something to leave out: a list that could not be read since the helper
started, and a look that fails while an application of the list runs that the filter lets through.
The recording is gray for as long as that lasts, and after ten seconds the status says why. While
nothing of the list runs, no picture waits for a look, and the pictures are those of a recording
without a list.

On a screen that stands still, macOS can send nothing for seconds after a change of the filter. The
helper has a single picture taken then, as it has after a window has gone. It does not keep the last
one of the stream for that, because that one can show the window.

Told to end, the helper application writes nothing more, lets macOS finish the start of its stream,
stops the stream by macOS's own call and ends when that has returned, after ten seconds at the
latest. Where a program ends while macOS still starts its stream, macOS never takes back what that
start shows in the menu bar, and goes on showing it until the person logs out. The recorder waits
for none of this: it closes its file in the pass in which it ends the feeder, and the next streams
begin beside an application that is still ending. The two programs that record have a session of
their own, because an interrupt from the terminal and launchd's end of the recorder reach its whole
process group, and would end them at once.

The helper application is compiled on the Mac it runs on: its sources are part of the package, and
`jobos client helper build` builds them into the Applications directory of the account. The command
replaces no application while a recorder runs, because a recorder gets no picture any more once
another application is in the place of the one it works through.

macOS ties what a person has allowed to the signature of the application. An ad hoc signature stands
for one exact build, so with it every change of the application costs the person's answers again,
and until somebody at the Mac has given them nothing is recorded. For an application that is signed
with a certificate macOS goes by the certificate, also by one that nobody trusts. So JobOS makes one
on the Mac, once, with macOS's own `openssl` and `security`, and signs every build with it. The
certificate and its key are in a keychain file in the directory `signing` of the configuration
directory, which only the account can open. That file is not in the account's list of keychains:
macOS locks it at every login, and any program that looks through the list could then have macOS ask
for its password. But the `codesign` of macOS 15 and 26 finds a certificate only in a file that is
in the list, and the list belongs to the home directory that a program runs in. So `codesign` gets
one of its own for the signing, `home` beside the file, whose list has this one file. Nobody knows
the password of the file. It lies beside the file, and JobOS unlocks the file with it before each
build, in the session of the build. A program that wants the key of a locked file brings up a
question on the screen, which stays there after the program has ended. So nothing that could ask is
started unless the unlocking went well. A certificate that cannot be used any more is replaced. It
is kept where the fault is not its own: where a program cannot be started or does not end, on a full
disk, and in a directory that takes no change. An application that a certificate has signed is not
replaced then, because macOS would ask about an ad hoc build, and once more about the next one with
the certificate. The command says why and ends with status 1. Where a Mac has no certificate and can
make none, the build is signed ad hoc, and the command says why.

The password keeps no program from the key that runs as the same account. Such a program can sign
itself as JobOS, and macOS then gives it the screen and the microphone without a question. It can
read the recordings on that Mac in any case. Even without the key it can have the helper application
record the screen, because macOS goes by the application and not by who starts it. With
`JOBOS_SIGN_IDENTITY=-` in its environment the build signs ad hoc and no certificate is made, and
the name of a certificate there has the build signed with that one.

Where macOS goes by something else after a build than before it, as at the first build with the
certificate, it refuses the screen to the new application and asks nothing, because it still has its
entry for the one before. So the command then has macOS forget that entry and ask about the new one.
It compares what macOS goes by before and after the build, whatever kind of signature it is.

On Windows every start of the recorder tries Desktop Duplication first. A computer without a
graphics chip, as many virtual machines are, has none: `ddagrab` ends there as soon as it is
started. Where it ends by itself before its first picture, within ten seconds of the start of the
first screen feeder of a run, that feeder gives up at once and the next one reads the screen through
GDI. Only the first feeder of a run does so. A later one starts a `ddagrab` that ended again until
the screen is back, so that another desktop in front, such as a prompt for an administrator's
approval, does not move a run to GDI. Where no picture comes in time from two feeders in a row, the
recorder changes the way as well, but not to one in which a program could not begin in this run.
Otherwise a busy computer without Desktop Duplication, on which GDI takes long for its first
picture, went over to single pictures. Where neither way can begin, each is tried in turn. For
several screens the first feeder of each way gives up at once too.

Neither Windows nor X11 takes an application out of a picture. So the feeder holds the whole picture
back there while something on the person's list can be seen, and writes a plain gray one, for all
screens where several are recorded. The sound goes on. A judge (`front.Judge`) decides that for each
picture before it is written, by the rule of the Mac: the look at the windows that is made after its
arrival finds none that is to be left out, and it was taken long enough after the first look that
found none any more. Nobody knows when the window went between that look and the one before, and
where the feeder gets no turn on a busy computer more than a second can lie there. So no picture of
that time is written. Each system has a number of its own, because a window can be drawn for a while
after it has gone from every list. On Windows it is 1.2 seconds: a slow computer without a graphics
chip drew one for up to 0.87 seconds. On X11 it is half a second: many desktops let a window fade
out, and the longest fading that was measured took 0.37 seconds. A raw picture does not say when it
was taken, and under load it can arrive more than a second later. So after such a window the feeder
starts the grabbing program anew: nothing that a program hands over is older than its start. A
thread looks ten times a second besides, for a window that comes and goes while the feeder waits.
What cannot be told counts as something to leave out, as on a Mac.

A window that is left out for its title stays so for two seconds in all once the words have gone
from there (`front.TITLE_SECONDS`, in the helper `Judge.titleSeconds`). On the way to the next page
of a site Chrome and Edge put the address of that page into the title at once, and show the old page
until the new one is there. Firefox does the same with its own name in the title. Where the title of
the new one came 1.5 seconds later, the film of an X display had the old page for 0.6 to 0.8 seconds
before this rule. A page that takes longer than the two seconds is not covered by it. On Windows,
X11 and GNOME the rule holds for every window in sight of that application, and on a Mac for the
window with that number.

Words and titles are compared in one form, in which small and capital letters and the characters
that Unicode counts as equal are the same (`front.comparable`). The words get it when the list is
written, and a title when a look has it. While no words are on the list no title is gone through.
The helper has to give the same answers for the cases in `tests/front_cases.json`.

The desktop itself and the task bar or the panels are windows too. On Windows they are those of the
Explorer, which is also the file manager, and in MATE the desktop is a window of the file manager
Caja. They are always in sight, and nobody can close them. So a look has them for what they cover,
without an application, a name or a title, and nothing on the list names them. On Windows that holds
for what they have opened as well: the tip of a button on the task bar can stay until somebody moves
the mouse. With the file manager on the list its windows with files are left out. On a Mac the
filter takes everything of the Finder out of the picture, also the icons on the desktop, and the
picture goes on.

A console program has a window on Windows also while a terminal shows what it writes, as the
Terminal of Windows 11 does. Nobody sees that window, so the list would leave out nothing by it. The
terminal has opened it, and `leave-out add` finds the terminal that way and names it instead
(`front_windows.terminals`).

A look has each window with its program, its title and its place (`front_windows.look`,
`front_x11.Display.look`). On Windows it also asks a window of some browsers what it says of itself
beside its title. Firefox gives a private window an identifier for the task bar whose end is the
same in every language. Chrome, Brave and Opera say only in the name of the window for screen
readers that it is private, and Vivaldi does not say it there either. A thread for each window asks
and waits, so a browser that hangs holds up no look, and the answer counts for as long as the window
is there. A window that has not answered within the second for which the film waits counts as a
private one until it does, for ten seconds after its first question at the most. The dialogs of
Windows itself (class `#32770`), which a browser opens too, never answer and are not asked. In
Chrome 159 the question switched nothing on for the pages: `chrome://accessibility` had the native
interface on and nothing else after a minute of the recorder's looks. A program that Windows has as
a package gets its name from the Start menu, because its file has none or another one. So does the
Explorer, which is no package: its file says Windows Explorer, and the menu File Explorer. The first
answer in a process takes about half a second on a slow computer. So a thread asks for it as well,
once for each process, and until then the look has the name that the file gives. What is left out
goes by the file alone. A window covers what is behind it only where that is known. While a desktop
shows the windows in small, as with Alt+Tab, all of them count as seen, on Windows and where an X
desktop has a window of its own for it, as Xfce, KDE and MATE do. That window has to lie on the
display, because MATE keeps another of its class beside it all the time. On Windows 10 the task view
(Win+Tab) has the class of the start menu and others, and it is the one of them that belongs to the
process of the desktop. It also has cards of what was open earlier, of which no look can tell. So a
look then has one window more (`front_windows.MORE`), which counts as left out as soon as the list
leaves anything out. GNOME and Cinnamon draw such views without a window. Of the view of all
windows, and on Cinnamon also of that of the desktops, their shell tells on the session bus, so the
look asks it with each picture, and no answer within a quarter of a second counts as a yes. Nothing
tells of the small pictures that the two draw for Alt+Tab, so these are recorded. A window that its
program keeps out of every picture on Windows has no place in the look, and nothing is held back for
it but among the windows in small, where its title stands. On X11 the look goes through `libxcb`,
because `libX11` ends the whole program when the X server goes away.

Such a view can come and go between two looks, as with a short Alt+Tab, and a picture can have been
taken meanwhile. So the system says which windows come up, and a view that came up since the last
look counts once as one that is there. On Windows a thread that does nothing else is told
(`front_windows.Views`, by `SetWinEventHook`) and asks each window for its class at once. A look
first searches for a view that is there and then asks the thread. The thread answers once Windows
has nothing more for it, because a message that is posted to it comes before the word of a window
that came up earlier. On X11 the look needs no thread: the server sends what comes up
(SubstructureNotify of the root window) in one line with its answers, so with the first of them the
look has everything until then. A window that has gone before it could be asked for its class counts
as such a view, on X11 only under a window manager that shows its views in a window. Where Windows
does not say what comes up, or the thread has ended, the recorder's log has a line, the looks go on
without it, and it is started again, at most every ten seconds.

GNOME on Wayland tells no program which windows are open, so there JobOS brings an extension of its
shell (`jobos/client/recorder/gnome_shell`) and asks that one on the session bus
(`front_gnome.Desktop.look`). GNOME looks for new extensions when its shell starts. So the installer
(`gnome_extension.py`) writes the name into the list of those that are switched on, and the next
login starts it. The extension keeps no list and announces no change: each answer is what the
compositor knows at that moment. The compositor also says of each window whether some of it is drawn
where nothing covers it, and whether a copy of it is on the screen, as in the overview or with
Alt+Tab. So no window hides another by the rule there.

There is one case that the compositor cannot tell. The shadow that a window draws belongs to its
surface. Where the window stands at the top bar or at the dock, the shadow reaches under them, and
the compositor knows no window that covers it there. So it says that some of the window shows,
whatever lies in front. The extension then counts the window as hidden if a single window in front
holds its whole frame, which is without the shadow, and is opaque there. That one has to be drawn
whole, in its place and without an effect: while GNOME minimizes, fades or moves it, its frame stays
as it was. No interface of GNOME tells where a window is see-through. So the extension paints lines
of the one in front into pictures of their own, seventeen across the frame and seventeen down, and
reads how opaque they are. A gap that is less than a sixteenth of the frame each way can lie between
them and is not found. Reading the lines holds the shell up. On a computer without a graphics card
six lines took from 3 to 15 milliseconds, by what else it did (the medians of nine measurements),
and at times up to 30. With a graphics card nothing was measured. A first look therefore takes six
goes, with a picture of the screen between two of them. While the two windows lie as they do, one
line follows six times a second, so that each has its turn again within six seconds. It took 0.9
milliseconds there (the median of 473), and 5 at the most. A turn that passes while a line is under
way is left out. A line counts for half a second. So a window that becomes see-through where it
stands is noticed by then, and where the next line takes longer than that, the one behind counts as
seen. A question waits for a look that is under way, for half a second at the most, and what is not
known by then counts as seen. The judge allows a picture only after a look that began when the
picture had arrived. So a slow answer delays a picture and lets none through.

Lines are looked at only for the windows that a question names (`front_gnome.LOOK`). The judge names
those by which a picture goes (`Judge.concerns`): what the list names, a window of a browser that
has yet to say whether it is a private one, and one whose title has just lost the words of the list.
So with none of these on the desktop no line is read. The number of a window comes with the answer
that tells of it, so where one appears that matters, the same look asks a second time. The extension
of an older JobOS, which runs until the next login, does not have that question. It is asked for the
plain list.

The extension answers a process whose command
line is that of JobOS. That keeps the list from a program that asks for it in passing, and not from
one of the same account that passes itself off as JobOS. Where the extension gives no answer, the
desktop is recorded as every other one on Wayland, through the feeder that encodes in GStreamer, and
the recorder asks again every ten seconds. An extension that has answered in a login is relied on
there. Where it then gives no answer, also in the first seconds after an unlock, the pictures are
plain for half a minute, and then that feeder takes over until the next answer. It is the same, once
in a login, where the extension is installed and its first answer is late or the connection breaks,
as right after the login or after a restart of the recorder. Only where the desktop itself says that
it has no such extension does that feeder start at once. While a film is recorded, `capture.json`
says which of the two it is (`leaves_out`), and `jobos client leave-out`, the status and the icon go
by that and not by a look of their own. A person relies on the list once it has counted, and as a
rule a login or a new recorder lies between that and its end. So the recorder keeps in
`front/counted.json` that it has counted, and since when and why it does no longer (`counted.py`).
Its report has the same as `list`, by which the icon tells each change once and the page says it for
as long as it lasts. GNOME runs only an extension that names the version of its shell, so the
recorder brings an installed one up to the one in its package before it starts a feeder.

The feeder of such a desktop (`gnome.py`) reads the raw pictures of each screen that the person has
shared from a GStreamer of its own, puts them into one as [several screens](#capture-per-system) of
Windows are, and leaves encoding to the ffmpeg of the writer. While nothing changes GStreamer goes
on handing over the last picture with a new time. So after a window that was left out it is started
anew, as the grabbing programs are, and GNOME draws the screen for the new reader. Half a second is
long enough there after the first look without the window: one that is closed goes from the list at
once and fades for 0.15 seconds, and one that is minimized stays on it until the last of it is gone.

A desktop on Wayland has a few buffers for all readers of its stream, eight on GNOME, and passes
over one that a reader still holds. A reader that is killed holds its buffer until nobody reads the
stream any more. A film that is closed early has the next reader beside the one that ends, so there
is always somebody who reads. After the seventh such film on GNOME no buffer was left, and the
recording showed a screen that stood still. So both feeders on Wayland interrupt their GStreamer,
which gives everything back as it stops, and kill it only where it has not ended within two seconds
(`linux.interrupt`). It ends only while somebody takes what it still writes. So the feeder reads on
until then, and passes nothing on. The recorder ends a feeder by SIGTERM, which GStreamer has no
answer to but its end, and which a Python program has none to either. The feeder takes it as its own
end (`linux.main`), with the GStreamers of all screens at the same time, and then ends by it.

Where GStreamer also encodes, ffmpeg dates the pictures by counting them, and `linux.pipeline` has
to see to it that their number agrees with the clock. KWin gives a picture the time of the
presentation before it. So the first one of a film is as old as the screen has been still, and so is
a change that follows on a rest. The source does not wait until the time of a picture has come,
because every later one came late by the age of the first, and the last change before a rest was not
in the film. The first picture is left out, since `videorate` would fill the time from it to the
next one, and the film would be ahead by that. KWin can send a second one as old right behind it, so
`videorate` fills no time that is longer than a second. A film is behind by as much where GStreamer
has no turn for longer than that, until its next file begins. A change after a rest is older than
the last repeat of the picture before it, and `videorate` drops it. Its own repeat brings it a tenth
of a second later. In PipeWire 1.6, which Ubuntu 26.04 has, a repeat goes on from the time of its
picture. Such a change comes late there, by as much as the rest was longer than the one before it,
and the film is behind by that. This was seen with a screen that gives the times as KWin does, and
not with KWin itself.

`gnome.pipeline` has the same source, because a live one can stay behind there as well. It is the
clock of the pipeline then, made of the ticks of the stream's driver, and that clock can jump as a
reader begins. `videorate` fills the time with copies of the first picture. On a virtual machine
with GNOME that was so for about one in twenty of the readers that began beside a running one, a
hundred copies came in a second, and one film showed its first picture for 85 seconds. The pictures
are dated there as they come, so their number does not count and the first one can stay. No time
that is longer than a second is filled there either, because nothing new passes while the copies do.

On X11 one ffmpeg reads the display and another encodes, so that the feeder has each picture in hand
in between. Where the main screen is recorded alone, the first reads the part of the display that
the X server names as that of the primary one (RandR 1.5, `front_x11.Display.monitors`), and all of
the display where the server names none. The feeder gives each its time to the millisecond on both
systems, by writing them as a Matroska stream (`shared.Dated`). ffmpeg would date raw pictures in
ticks of their rate, which are tenths of a second at ten pictures a second, and two that arrive near
the middle of a tenth would get the same time.

Ten pictures a second go from the first ffmpeg to the feeder, also while nothing changes, and the
feeder drops those that equal the one before. Whatever is done to a picture until then is done to
every one, so the first ffmpeg converts nothing. It hands over the display's own pixels, and the
second codes the colors of the pictures that are encoded, or has the graphics chip do it. On nearly
every display the pixels have the form that ffmpeg calls `bgr0`, and there the first passes on the
bytes without touching them (`-c:v copy`). Even a filter or an encoder that changes nothing copies
each picture once more, and one of 3,840 by 2,160 pixels has 33 megabytes. The X server says of
itself how its pixels lie (`front_x11.Display.bgr0`). Those of a display with 16 bits, or with
another order of bytes, are converted to `bgr0`. For the same reason the feeder holds each piece of
a picture against the one before as soon as it has read it, and reads all pieces into the same small
room (`shared.Steady`).

On a computer with a Ryzen 9 7900X and a virtual display, at ten pictures a second, the two ffmpegs
and the feeder together took 5 percent of a core while a screen of 1,920 by 1,080 pixels stood
still, and 16 for one of 3,840 by 2,160, where the graphics chip encoded. With x264 it was 7 and 23,
and 106 while a film filled the larger one.

The recorder says in which form it wants the pictures when it starts the feeder. A recorder that
goes on after an update has its old code and starts the new feeder. So the feeder still knows the
forms that earlier versions asked for (`linux.FORMS`).

x264 gets four threads that share each picture of that feeder. By itself it works on several
pictures at once and holds as many back, and a screen at rest gives it one a second, so a file would
grow for the first time after 50 seconds on a computer with 24 threads. It also makes a picture
finer the longer it stands, and the feeder has one stand for a second where ffmpeg alone would hand
over ten. So its quantizer has a bound, five below `video_crf`. Without it a still screen full of
small text took more than a third more room.

What each of these needs to be installed is listed, found or missing, by `jobos client check`. On
Linux it looks where the recorder looks that starts at login, on the `PATH` of the service manager.
Where that manager does not answer, it looks on the `PATH` of the terminal. One thing is marked as
what the recorder records without (`Need.spare`): GStreamer's `x264enc` for as long as GNOME runs
the extension, because ffmpeg encodes the pictures then. The status looks for the programs alone
(`needs.programs_gone`), because it is asked for often and the whole list starts several of them.
With the module of a package in the settings the command looks for `ffmpeg` and asks that module for
the rest, and it says so where the module does not tell. Below the list the command and the setup
say the same sentence, which is made in one place (`needs.verdict`). What it says of the recorder's
start is what the recorder decides when it starts: it refuses to start without ffmpeg, with a
capture module that cannot be used, and with `none` where the display or a source of the sound is
not named. A program is started by the path at which it was found. On Windows a name that is not on
the `PATH` is also looked for in the directory in which winget links what it installs, because a
program that was started before the installation may lack that directory on its `PATH`. Where winget
makes no link, it puts the package's own directory on the `PATH`, and writes that path wrongly where
the name of the account has a letter outside ASCII. So `ffmpeg` and `ffprobe` are looked for in
winget's package of ffmpeg as well, and the newest version there is taken. Last comes what JobOS has
fetched itself (`programs.fetched`). So an ffmpeg that the person installs later takes its place,
and a `winget` that comes later without one changes nothing. On a Mac such a name is looked for
where Homebrew links its programs, because the terminal in which Homebrew was installed does not
have that directory on its `PATH`, and a command that is given over SSH can lack it.

Where the computer has the package manager for which JobOS knows the names, `apt`, `winget` or
Homebrew, both then name one line that installs all that is missing (`needs.one_line`), and what is
said of each need is what it is for. The setup runs that line in the person's terminal where they
say so (`hermes.in_terminal`), and never where nobody can answer. It looks at everything again after
that, however the line ended. `apt` is asked before whether it can plan the install by the package
lists that it has, which needs no right. Where it cannot, as on a system without lists, `sudo apt
update` stands in front, and so it does once a run of the line has not brought everything, because
what old lists name can be gone from the server. The two commands have a `;` between them: a source
that is gone ends `apt update` with an error, and the others go on giving packages. Without
`gst-inspect-1.0` nothing is known of the parts of GStreamer, so the line has those of their
packages that are not installed, and no second line is needed.

A Mac comes without Homebrew. What has to come first there is a value of its own (`needs.first`),
with the line of its makers, what is said above it and after a run that did not bring it, and why it
cannot be had here. The line is Homebrew's own, word for word, and after an `&&` the install of
ffmpeg by the path at which that puts `brew`, with the variable that keeps Homebrew from asking once
more after minutes of silence. Homebrew's installer also brings Apple's command line tools, with
which the helper application is built, so on a Mac without both the setup asks about the application
after the line. The installer ends at once for root, in an account that does not administer the Mac,
and on every Mac with an Intel processor: these get a sentence and no line. Before the line is run,
`curl` asks for the installer alone. Without a network the shell would hand `bash` an empty script,
which ends well, and then report that `brew` is not there. A line that failed and changed nothing is
followed by one sentence and by the question, and not by the list of what is missing.

A Windows can be without `winget`. To install that first would take several servers more, each of
which can fail, so no line is named there and JobOS fetches ffmpeg itself (`jobos/own_ffmpeg.py`).
The setup asks, with Enter for a yes, and does it with `--yes` too, since no password is needed. The
code names one archive with its size and its SHA-256, and opens nothing else. The request goes the
way of the daily look for a newer JobOS (`network.connection`). Where the connection breaks off, a
new one is asked for the rest, and this is given up after five tries in a row that brought nothing
more. Python reads the root certificates that the store of Windows has, and Windows fetches one into
it only when it has to check a certificate that needs it. So where Python refuses a server, `curl`
of Windows is had to connect to it, and Python makes a new connection, for which it reads the store
again (`network.standing`). Two programs and their license are taken out, under names that JobOS
gives. `ffmpeg.exe` gets its name last, so nothing that a fetch left halfway is taken for an ffmpeg,
and the next fetch removes it. The directory is in the state directory, with all else that can be
brought again.

### The reader

`jobos client run` has a third worker beside the recorder and the uploader: a thread that reads the
person's work chats in the person's own browser. It makes a pass once a minute while `jobos client
reader on` has switched it on and the computer is paired and not paused. It asks the server for a
plan, reads what is new, and delivers it. The one application that it reads is Microsoft Teams on
the web. The client keeps nothing of what was read: its files hold the switch, with the names by
which the person's own messages are known, and the numbers of the last pass. Which chats were read,
how far, and from which moment on a message is work are all the server's to know, so a second
computer of a job goes on where the first one stopped. The switch belongs to the pairing and goes
with it, so a computer that is paired anew reads no chats until the person switches the reader on
again.

The list of the chats shows no preview and no time, so a pass cannot tell from it which chats hold
something new. A pass opens a few: those that the list shows as changed, those in which an answer of
the person is awaited, and in turn those that were read longest ago. The plan says how many a pass
opens at most, which is five, and how long it may read, which is forty seconds.

The way into the browser is `chrome-use`, a program of a third party that drives Chrome through an
extension. The person installs both, and `jobos client reader check` says what is missing. One
module (`jobos/client/reader/browser.py`) knows which program it is, so that another can take its
place.

The reader works in one tab of its own, in the background. It knows the tab by its address among
those of its session in the browser, and asks the page for its host before it reads, because a page
that did not load keeps its address. It does nothing in a tab that the person is looking at. When
the person closes the tab, the pass ends, and the next one opens another. When the reader is
switched off, in a pause and at the client's end, the session is ended and the tab goes with it.
JobOS never starts a browser, types nothing into a page and sends nothing there. Where the opening
of a chat has taken an unread mark that the person had set, the reader gives it back through the
application's own menu.

Beside the words the reader says what helps to tell whom a message is for: of a chat its kind, which
is two people, a group or a meeting, and the address that opens it, and of a message the names that
it mentions and whether its author deleted it. The first two come from the form of the chat's id,
the others from the page. The reader says what it sees and judges nothing. Where the page has
another form than the one that is expected, the key is empty or left out and the message is
delivered all the same. None of these forms was seen on the page of a real account yet. `jobos
client reader check --page` counts the chats of each kind, so that somebody with an account can tell
whether the forms of the ids hold.

A session in the browser has one caller at a time, because the first tab of another ends it.
Whatever works in it holds a lease first: the lock that a recorder takes on its ring, on the
reader's directory for the job.

A pass that could read nothing is delivered as well, with a word for the reason and a sentence, so
that `jobos server reader` shows on the server what is wrong on the computer. No word of a page
stands in that sentence, in the client's log or in what its commands print.

## The server

### Listener and tokens

The server listens on `127.0.0.1:8760` unless told otherwise. Three kinds of caller exist:

| Caller | Credential | May do |
|---|---|---|
| A client | its own token, issued when it is paired | report its status, upload segments, ask what the server already holds of its own uploads, say which window was in front of its computer, have what it delivered of a stretch deleted, end its own pairing, ask for the plan of a reader of the person's chats and deliver what one read |
| The owner | the owner token, a file in the server's configuration directory that only the owner's account can read | everything; accepted only on the server's own computer |
| A browser on the server's computer | a page key: 32 random bytes that the page's script gets for a ticket from `jobos server page`, held by the server in memory for twelve hours | read the jobs, the paired computers, and a job's timeline, pictures, recordings, meetings, tasks, the state of its readers, when words stood on its screens, how far these are read, when words were said in its meetings, what stood on its screens in a stretch of time, what was changed, its settings, what the models of its agent took, what its agents have read, its statements with the passages that they quote and the facts among its notes, its downloads without their files, and its variables without their values; and from the server's own page, unless the browser was signed in to look only, dismiss a task, set the job's settings, set and remove a variable and be given its value, accept, correct, withdraw and bring back a statement, ask for a download, cancel it, delete it and be given its files, and clear the list of what its agents have read; nothing else |

```
GET  /v1/health                           whether a JobOS server answers here (no token)
POST /v1/pair                             use a pairing code (no token yet)
POST /v1/status                           report what the recorder is doing
PUT  /v1/segments/<name>                  deliver a segment, whole or in pieces
POST /v1/front                            deliver what this pairing noted of which window was in
                                          front
POST /v1/delete                           delete what this pairing delivered of a stretch, or say
                                          what that would be
POST /v1/leave                            end the pairing
GET  /v1/reader/plan?source=...           what the server knows of the person's chats, for a
                                          reader that is about to read them
POST /v1/reader/pass                      deliver what one pass of a reader read

GET  /v1/owner/proof?nonce=...            show that this server holds the owner token (no token)
GET  /v1/owner/jobs                       POST /v1/owner/jobs
POST /v1/owner/invites
GET  /v1/owner/clients                    POST /v1/owner/clients/<id>/revoke
GET  /v1/owner/jobs/<job>/segments        the recordings in the order of time; with after=N,
                                          those above arrival N in the order of arrival
GET  /v1/owner/jobs/<job>/timeline        stretches of recording; with sound=1, for a range with
                                          both ends, also what its sound files hold and when the
                                          job's newest recording began
GET  /v1/owner/jobs/<job>/frame?at=...    the screen at a moment, as a JPEG; with a fraction of a
                                          second, the picture that was read at that moment; the
                                          header X-JobOS-Left-Out: 1 where something was left out
GET  /v1/owner/jobs/<job>/meetings        the meetings found in the recordings, each with
                                          whether the job's notes hold a record of it; with
                                          open=1, also those that may still be going on
GET  /v1/owner/jobs/<job>/meetings/<id>   one meeting with the turns of its transcript and the
                                          stretches that have no words; one that may still be
                                          going on, or of which a recording waits to be heard,
                                          has turns only with open=1; with wording=W beside it,
                                          those of the words for which W stands
GET  /v1/owner/jobs/<job>/notes           POST /v1/owner/jobs/<job>/notes
GET  /v1/owner/jobs/<job>/notes/<id>      POST /v1/owner/jobs/<job>/notes/<id>/remove
POST /v1/owner/jobs/<job>/records/next    hand out the meeting whose record is to be written
                                          next, to one asker alone, or take one back
GET  /v1/owner/jobs/<job>/brief           what the job is about: the note of that kind, the
                                          description and what the person is called there
GET  /v1/owner/jobs/<job>/tasks           the tasks made of the messages a reader delivered and
                                          of what the person promised, how many are set aside
                                          for each reason, how many looks of the job's agent
                                          are used today, when messages were last read, and
                                          whether meetings are read for promises; with
                                          `as=chat`, for an agent, without what is secret in
                                          them
GET  /v1/owner/jobs/<job>/tasks/<id>      one task: its message, what was said before and after
                                          it, and its drafts with what they rest on; with
                                          `as=chat`, what an agent in a chat is given of it
                                          before it writes a reply
POST /v1/owner/jobs/<job>/tasks/settle    store what an agent made of one task or of several: a
                                          reply that the person can send with what it rests on,
                                          what is missing for one, or another outcome
POST /v1/owner/jobs/<job>/tasks/<id>/draft
                                          store the reply that the person is to send
POST /v1/owner/jobs/<job>/tasks/<id>/close
                                          close a task that needs no reply or is done
POST /v1/owner/jobs/<job>/tasks/<id>/mine
                                          make a task the person's own, also one that was set
                                          aside or closed
POST /v1/owner/jobs/<job>/tasks/<id>/wait
                                          have the person wait for somebody's answer
POST /v1/owner/jobs/<job>/tasks/<id>/same
                                          have it be one line with another task, or a line of its
                                          own again
POST /v1/owner/jobs/<job>/tasks/<id>/ask
                                          have an agent write a reply to it, or another one than
                                          the last
POST /v1/owner/jobs/<job>/tasks/<id>/wrong
                                          say that the reply to it was wrong
POST /v1/owner/jobs/<job>/drafts/forget   take out the words of the replies to one task, or of
                                          every reply
POST /v1/owner/jobs/<job>/tasks/<id>/chat
                                          say which messages of its conversation are meant for
                                          the person
POST /v1/owner/jobs/<job>/tasks/<id>/card
                                          report the card on which an agent works on it
POST /v1/owner/jobs/<job>/looks/next      hand out the look at a conversation of the chats that is
                                          due, or take what became of one
GET  /v1/owner/jobs/<job>/looks/<id>      what the agent at work on a look is given of the
                                          conversation
GET  /v1/owner/jobs/<job>/reader          how the reading of chats goes on each computer
GET  /v1/owner/jobs/<job>/changes         what was changed of a job, the newest first
GET  /v1/owner/jobs/<job>/settings        POST /v1/owner/jobs/<job>/settings
GET  /v1/owner/jobs/<job>/variables       the environment variables of a job, without their
                                          values
POST /v1/owner/jobs/<job>/variables       add a variable, or change its value or description
POST /v1/owner/jobs/<job>/variables/remove
POST /v1/owner/jobs/<job>/variables/value
                                          the value of one variable, which the body names
GET  /v1/owner/jobs/<job>/clock           the job's clock: how far it is from UTC, and from
                                          which moment on
GET  /v1/owner/jobs/<job>/usage?edges=... what the models of the job's agent took between the
                                          moments that the request names
GET  /v1/owner/jobs/<job>/work?day=...    what a day went to: its pieces of work, the time that has
                                          no name, and what does not count
GET  /v1/owner/jobs/<job>/work/hours?from=...&to=...
                                          how many minutes each piece took on each of up to 31 days
GET  /v1/owner/jobs/<job>/work/piece?of=...
                                          one piece, by its number or by words, with its days and
                                          where it stopped
POST /v1/owner/jobs/<job>/work/names      what an agent calls the time of a day
POST /v1/owner/jobs/<job>/work/set        give a piece another title or another sentence for a day,
                                          or say whether it is work
POST /v1/owner/jobs/<job>/work/join       have a piece count to another one, or to itself again
POST /v1/owner/jobs/<job>/work/put        put time into a piece or into a new one, out of every one,
                                          or back to what has no name
GET  /v1/owner/jobs/<job>/reads?edges=... what the job's agents have read between such moments,
                                          or with first and last what they read of that time
POST /v1/owner/jobs/<job>/reads/clear     remove the lines of that list
GET  /v1/owner/jobs/<job>/questions       what the job's agent was asked on the page, with its
                                          answers, and why it cannot be asked now
POST /v1/owner/jobs/<job>/questions       have the agent asked
POST /v1/owner/jobs/<job>/questions/stop  end the question of a number
GET  /v1/owner/jobs/<job>/bot             the job's bot in Telegram: how it stands, its people and
                                          who wrote to it, without its token
POST /v1/owner/jobs/<job>/bot/connect     take the token of a bot and wait for its owner
POST /v1/owner/jobs/<job>/bot/wrote       ask Telegram who has pressed Start
POST /v1/owner/jobs/<job>/bot/owner       say which of them the person is
POST /v1/owner/jobs/<job>/bot/cancel      wait for nobody any more
POST /v1/owner/jobs/<job>/bot/role        give somebody a role on it, or take them off
POST /v1/owner/jobs/<job>/bot/disconnect  take it away
GET  /v1/owner/jobs/<job>/search?words=...
                                          when words stood on the recorded screens
GET  /v1/owner/jobs/<job>/said?words=...  when words were said in the job's meetings
GET  /v1/owner/jobs/<job>/activity?start=...&end=...
                                          what stood on them in a stretch of time, in one text
GET  /v1/owner/jobs/<job>/text            how far the recorded screens are read
POST /v1/owner/jobs/<job>/now             have what is recorded at this moment sent and read,
                                          wait for it, and say up to when it is there
GET  /v1/owner/jobs/<job>/front?start=...&end=...
                                          which windows were in front in a stretch of time; with
                                          `applications=1` which applications there are, of all
                                          that was noted where no stretch is given
GET  /v1/owner/jobs/<job>/play?at=...     the recording that holds a moment, with its sound
GET  /v1/owner/jobs/<job>/pieces?start=...&end=...&client=...
                                          what a computer has to play of a stretch: its picture
                                          files in order, and why there is none in between
GET  /v1/owner/jobs/<job>/downloads       the downloads of a job, how each of them stands, and
                                          how much room those of all jobs take
POST /v1/owner/jobs/<job>/downloads       ask for a stretch as video files; with {"dry": true}
                                          only for what they would hold
POST /v1/owner/jobs/<job>/downloads/<number>/cancel
                                          take back one that is not finished
POST /v1/owner/jobs/<job>/downloads/<number>/delete
                                          delete one with its files
POST /v1/owner/jobs/<job>/downloads/<number>/pass
                                          a pass, with which a browser gets one of its files
GET  /v1/owner/jobs/<job>/deletions       POST /v1/owner/jobs/<job>/deletions
POST /v1/owner/page-ticket                a ticket that signs a browser in to the page; with
                                          {"read_only": true} one whose key changes nothing
POST /v1/owner/stop                       end the server

GET  /                                    the page, and under /page/ its style sheets and scripts
POST /v1/page/session                     exchange a ticket for a page key; the answer says
                                          whether that key may change something, and whether an
                                          entry starts the server at login
GET  /v1/page/download/<pass>             the file of a download that the pass is for
```

Every answer but a picture, a recording, a file of a download and the page's files is a JSON object.
An error has `error`, a stable word, and `message`, a sentence. Each pairing in the answer of
`/v1/owner/clients` has the key `computer`, the identifier of the pairing that stands for its
computer, and the key `state`, a word for what the computer does now ([The page](#the-page)). Beside
the pairings that answer has `no_room`: null, or the free room and the reserve in bytes (`free`,
`reserve`) while the server takes no segments ([Archive](#archive)), and `newer`: null, or the date
of a JobOS that is newer than the one on the server's computer, as `30 December`
([Updating](#updating)). A client has nine requests.
[`docs/protocol.md`](docs/protocol.md) describes eight of them one by one, for whoever writes a
client of their own. The ninth asks for the plan of a reader ([The reader](#the-reader)), and the
document does not describe it yet.

A client token cannot read a recording, a transcript or a message. It is a credential for
delivering, and for deleting what its own pairing delivered of the last 24 hours ([Deleting a
stretch](#deleting-a-stretch)), not for reading. Of what other computers delivered it is told one
thing, the plan of a reader. That says of each conversation of the client's job how its reading
stands, such as when it was read last and the identifier of its newest message, and which
conversations have a task that is being worked on, has a draft or is the person's own. It holds no
word of what was said.
What is under `/v1/owner/` is answered only for a request whose connection comes from a loopback
address and that has neither a `Forwarded` nor an `X-Forwarded-For` header, and only for one that
carries the owner token, with two exceptions: a page key opens some of it ([The page](#the-page)),
and one address asks for no token. So the owner API is for programs on the server's own computer: a
person on another computer reaches JobOS through Hermes, whose own sign-in protects it.

The address that asks for no token is `GET /v1/owner/proof?nonce=N`. The owner token opens every
job's recordings and is sent over plain HTTP on the server's computer. A program of another
account on that computer cannot read the token file, but it can listen where the server is
expected: on the server's port while no server runs, or on the same port at another address of
the computer. So whatever of JobOS is about to send the owner token asks this address first:
`jobos server stop`, `jobos server page`, `jobos server delete`, `jobos setup`, the Hermes plugin
and with it `jobos mcp`, and the method with which a pass of a package makes the owner's requests
([Extension points](#extension-points)). Such a pass is given the token too, and code of its own
that sends it has to ask for itself. A recorder whose server is the one of its own home asks as well
(`jobos/client/api.py`), before it sends the token of its pairing or a recording, and `jobos client
join` before it sends a pairing code that this home's server has made. The records of the home say
whose server it is: a token file alone can be left over from a server that was once tried here,
while the recordings go through a tunnel to another computer. Where the records cannot be read, the
proof is asked for. The asker sends a nonce of its own, 32 hexadecimal digits that
it makes anew for each question. The server answers `{"proof": P}`, where `P` is the HMAC-SHA256,
with the owner token as its key, of four lines: the words `jobos proof`, the nonce, and the address
and the port of the server's own end of the connection that the question came over. The asker works
out the same from the token it holds and from the other end of its own connection, compares the two
in constant time, and sends the token only where they are equal. After any other answer, and after
none, it sends nothing and says in a sentence what it found and what to do.

The nonce keeps an answer that was seen once from proving anything later. The address and the
port keep a program that listens elsewhere on the computer from passing the question on to the
server and handing back the answer as its own: the server answered for the address and the port
at which that program reached it, and those are not the ones at which the asker reached the
program. The listener's socket is an IPv4 one, so nothing that is reached over IPv6 is taken for
the server. The question is answered to a program on the server's own computer, as every request of
the owner is, and here that is also one whose connection has the same address at both of its ends:
a recorder can have been paired with the server beside it by the address that other computers use.

The proof shows that the listener holds the owner token, so that sending it the token tells it
nothing new. It does not show that the listener is the server: a program of the owner's own account
can read the token file and needs no pretending. It does not hide the token either. Once the
listener has shown the proof, the token crosses loopback in plain text, in a request over the
connection that the proof came over. A new connection takes a new proof, because the server can have
ended in between and another program can have its port. A listener has ten seconds for its proof in
all, however it spreads them, and one that takes longer has shown nothing. The Hermes plugin, which
runs without this package, counts three seconds from byte to byte. A server that cannot show the
proof is sent nothing, whatever it is: one that was started before the token file was replaced, for
one, or one of an earlier JobOS, which does not know the question. `jobos server stop` cannot end
such a server, since that takes the token: it is ended where it runs and started again.

One limit is left. A program that could listen on the very address and port of the server could
pass the question on to it there, and would get the answer that the asker expects; to refuse a
second listener there is the system's part, which on Windows the server asks for by taking the
address for itself alone.

Pairing: the owner asks the server for a one-time code for a job and types the resulting line on
the work computer (`jobos client join <server URL> <code>`). The line names the address in the
setting `url`, or else the one in `listen`. Where it is the one in `listen` and only the server's
own computer reaches it, as without settings, `jobos server invite` says so after the line. The
server answers with the client's token and the job it records for.

A pairing ends from either side. The owner revokes it (`jobos server revoke`), or the computer
leaves (`jobos client leave`): once its last recordings are delivered ([Store and
forward](#store-and-forward)), it sends `POST /v1/leave` under its own token before it forgets
the server. From then on the server refuses that token with HTTP 410, with the error `left` where
the computer left and `revoked` where the owner ended the pairing. A recorder that still runs
under the token takes either refusal as the end of that pairing and forgets it, which stops the
recording, and so does a single pass of `jobos client upload --once`; a pairing that was made
anew in the meantime is left alone. A computer that cannot reach its server leaves all the same,
and the owner ends the pairing on the server. A token that the server does not know is refused
with HTTP 401, and a computer that leaves takes that answer to mean that no pairing is left to
end there.

The client's row stays in the records with the time its pairing ended, because what the computer
recorded stays in the job's archive and its timeline. A computer that is paired again is a new
client with a new identifier. Its name connects the two: wherever a computer is chosen by name,
the name stands for all pairings of that name for the job, and where the name cannot decide,
because two pairings in force share it or two of them recorded at the same time, the answer lists
the identifiers.

While it runs, the server says so in a state file, with its process and the address it listens
on, and removes the file when it ends. The Hermes plugin finds the server there, and so does
`jobos server stop`, which asks it to end with `POST /v1/owner/stop`. It
is a request and not a signal because Windows has no signal that one program can send another,
and it carries the owner token of this installation, so that the server of a second copy of
JobOS is not ended by it.

Whatever says that no server runs names the command that starts it (`autostart.start_with`). Where
an entry starts the server at login that is `jobos server autostart on`, by the rule that the
recorder's status has too: `jobos server run` would fill the terminal, and the server would end with
its window. The page learns which it is when it signs in, because it cannot ask a server that does
not answer. The Hermes plugin has no way to know it, and names both commands.

The listener speaks plain HTTP, as Hermes's does. On one computer that is loopback. Between
computers, use it on a network you trust or put it behind what you already use for Hermes: a
private network such as Tailscale or WireGuard, or a reverse proxy that terminates TLS; a client
accepts an `https://` server address and verifies its certificate in the usual way. A proxy on
the server's own computer reaches the server over loopback, as the owner's programs do. The two
headers are what tells its requests from theirs, so a proxy has to set one of them on what it
passes on, and it passes on the nine addresses of a client and nothing under `/v1/owner/`.

A connection that falls silent for two minutes is given up, and the log has no line about it: a
browser keeps a connection open after its last request, so that is ordinary.

Up to 128 connections wait until the listener takes them, which is the most that macOS gives where
nobody has set it otherwise. macOS refuses a connection that finds no place, and Linux lets it wait.

The address to listen on is `HOST:PORT`, and the host is an IPv4 address or a name: the
listener's socket is an IPv4 one. An IPv6 address, which is written in brackets or has a colon in
it, is refused where the address is read, from `--listen` and from `listen` in the settings, with
a sentence that says so. The system would refuse to bind the socket to such an address in words
about an address family, which do not tell a person what to change. A proxy in front of the
server can serve IPv6. The listener does not speak it itself, because that would change which
peers count as the server's own computer.

### Delivery

A segment is delivered whole or in pieces. Every request carries the SHA-256 of the whole file
and a `Content-Range`: one without a body asks where the upload stands, and a piece has to begin
there. The pieces are collected outside the archive, and the file is moved into it only when it
is complete and its SHA-256 is the one that was announced, so the archive never holds a file that is
half there or was damaged on the way. A file that changes at its client while it is sent is another
upload, with another digest. The request that moves a file into the archive then removes what had
arrived of the other uploads of its name from the same client.

While a piece arrives, its request has the recording for itself, and whoever deletes it waits. So a
piece has to bring 60 KiB in each minute, or its end. One that does not is given up with `too_slow`,
what arrived stays, and the client goes on from there. A minute counts and not the average, because
a piece of 64 MiB that came fast at first could trickle for most of a day after that.

A request may also carry `X-JobOS-Ended`: when the recording in the file ended, in whole seconds
since 1970. A writer closes a file when it ends or when the next one begins, so that is when the
file was last written. A file that was never closed can have the time at which it was made instead:
Windows writes the time of the last write when a file is closed, so a recording that lost its writer
with the power looks as if it had ended where it began. Where the last write is no later than a
second after the second in the file's name, the client therefore reads the file's packets with the
`ffprobe` beside the recorder's ffmpeg, and reports the latest moment that one of them reaches.
Where they cannot be read, nobody knows the end, and it reports none.

The server keeps the value as the end of the recording only if it can be true of a segment of that
name: a whole number of at most twelve digits, not before the segment's start, and not more than ten
seconds past the end of its five-minute period, since the file of one period goes on for a few
seconds until the next is opened. A segment without such an end reads as one of a client that sends
no such header.

### Archive

Uploaded segments go to `jobs/<job>/recordings/<client>/<day>/` in the server's data directory, and
a row per segment goes into a SQLite index. Raw recordings are the source of truth for what was
recorded: every transcript and derived view can be rebuilt from them. The index also holds what
no recording says: the jobs, the pairings, the order in which the segments arrived, which pictures
were deleted for their age, what a person had deleted, the downloads that somebody asked for, the
notes, and what a reader delivered of the person's chats. It holds the words that were heard in the
sound, and those that were read on the screens as well. The latter come from the pictures, and
cannot be read again once these are deleted. It does not stand in for a file: a segment whose file
is gone from the archive is taken again when its client offers it.

The order of arrival is a number in the segment's row, its arrival, which is larger than every
number that was given before. A segment that is delivered again replaces its row and gets a new
one. So a program that keeps the last number it has seen can ask for what is new since. The time
of the delivery does not tell that: two segments can have the same one, and a clock can be set
back.

What a pass that a package adds derives from the recordings lies in `passes/<pass>/` beside `jobs`.
JobOS makes that directory and leaves what is in it to the pass.

How long video is kept is a setting of the server, `keep_video_days` (video is large; sound and text
are not). Where it is set, a pass in the running server, at its start and then once an hour, deletes
the picture segments whose period ended more than that many days ago. Sound is not deleted for its
age. The words that were read on a deleted picture stay ([The words on the
screens](#the-words-on-the-screens)). Only files that the index names are deleted, each at the path
worked out from its row: no directory is listed to find files, and a day's directory goes once it is
empty. A row whose job, client or name the archive does not accept names no file that could be
deleted: the pass logs it in one line, leaves the row as it is and goes on with the next. One that
is being delivered anew at the moment is left to the next pass. The row of a deleted segment stays,
with the time of the deletion, so the timeline still shows the stretch, and a question for the
screen of such a moment is answered with the error `not_kept`. A stretch counts the bytes of its
pictures that are kept (`video_bytes`) apart from those that were deleted (`video_deleted`), and
`jobos server timeline` says which stretches have lost pictures. A segment that a client delivers
again after its file was deleted is taken, and the next pass deletes it again if it is still too
old. Without the setting, or with `0`, everything is kept. A value that is not a whole number of
days keeps the server from starting: a setting that deletes recordings is neither passed over nor
rounded.

The sound and the picture of a period are two files, and a computer sends the sound first. So the
server can have the one and not the other yet: for some seconds after each period, and for longer
after a time in which the computer did not reach it. No answer says then that nothing was recorded
(`timeline.still_to_come`). The last report of the computer names the file that its recorder has
open and counts the files that wait, and the server goes by that. Where the report says nothing of
it, a picture counts as on its way for two minutes after its sound. A film that is here speaks for
the moments alone that it can hold, because a question about the last minutes closes it in the
middle of its period. The error is `no_picture` as for a moment that nobody recorded, with `coming`
beside it, so a program that knows the word alone goes on as before.

A computer that has reported nothing for three minutes is off, asleep or out of reach. The picture
is still on it then and does not come in a minute or two, so the error has `held` beside `coming`,
and the page, the tools and `jobos server timeline` say where the picture is. That is said for 30
days after the last report. A recorder keeps what it could not send until its room is full and not
by days, but a computer of which nothing was heard for a month may not come back.

The server keeps room free on the disk of its recordings: `min_free_gb`, 5 gigabytes where the
setting is not there, and none with `0`. The archive looks at the free room each time it is about to
write a piece, and refuses one that would leave less with the error `reserve` (HTTP 507). The look
comes last, under the lock of the segment's name, so a question, a segment that the archive holds
whole and a delivery whose last byte has arrived are answered as ever: none of them writes a piece.
Pieces that are being written at that moment count with all of their bytes, so that two which each
fit and do not fit together are not both taken. What had arrived of the segment stays, the delivery
goes on from there, and nothing is deleted to make room. The reserve holds back segments, and where
less than 0.2 gigabytes are free beside it the screens are not read either ([The words on the
screens](#the-words-on-the-screens)). No download is built that would take from it ([A stretch as a
file](#a-stretch-as-a-file)). The index, the transcripts and the notes are written as
before, and other programs write on the disk too, so it can still fill, and a piece that cannot be
written then is refused with `storage`.

A recorder on the same disk has a limit of its own, which is smaller ([Store and
forward](#store-and-forward)): it writes on until 2 GiB are free. So on a computer that is both, the
reserve does not stay free, and what the server refuses from there on waits in the ring.

`jobos server clients` and the page say when the server takes no segments for this reason. Each
works it out when it is asked, from the free room and the setting, and nothing is stored for it.
They say so from the moment on at which a piece of 4 MiB does not fit, which is what the uploader
sends at a time: when a recorder is refused, a little more than the reserve is still free. The
command reads the settings file as it is, and a server that runs has read it when it started.

A settings file that holds no settings keeps the server from starting in the same way. The server
reads the file strictly when it starts: one that is there and is not JSON, is JSON and not an
object, is not text in UTF-8 or may not be read by the account ends the start with a line that names
the file and says what is wrong with it, before the records are opened and before anything is
listened on. No file means no settings. A server that started with such a file would run without the
limit and the engine that its owner chose, and say nothing. A setting whose value is not of its kind
ends the start in the same way. One table (`KINDS` in `jobos/server/run.py`) says what kind of value
each setting takes, and the line names the first such setting in the table's order, what the file
holds for it and how it is written. A setting that is not there is not asked for, and a key that the
table does not have is left alone, because a newer JobOS may have written the file.
`keep_video_days` has its own check, with the pass that deletes video. A byte order mark in front of
the text is read past, here and in the recorder's settings file.

The commands that take one value from the file read it loosely, by the same table: a file of these
three kinds is no settings to them, and a setting of the wrong kind is left out. A command of
`jobos server` that goes on that way, and `jobos hermes install`, says once on its standard error
what it left out, in the sentence with which the server refuses to start. `jobos setup` reads the
file in the same way and does not say so. The recorder refuses a `recorder.json` that is not a JSON
object in UTF-8, and one whose `capture` names nothing that can be used ([Extension
points](#extension-points)). It does not check what kind of value each of its settings takes.

The index has a schema number. Opening the file is one transaction, which begins by reading that
number. A file of an older schema is brought up to date there, by the statements that lead from
each schema to the next, kept in order; a new table needs none, because opening a file creates the
tables it lacks. A file of a newer schema is refused before anything in it is created or altered,
with a sentence that says that a newer JobOS wrote it and that that is the one to run. So the
step is one way: once a file is at a newer schema, an older JobOS does not open it.

A file whose schema number is missing or is no whole number from 1 on is refused in the same way,
with a sentence that says that this JobOS cannot read it: nothing says how the tables of such a
file are laid out. A file that SQLite cannot open, read or bring up to date is refused with the
error `records`, in a sentence that names the file and gives SQLite's own words, and no
connection to it stays open. The commands of `jobos server` and `jobos hermes install` print each
refusal as one line and end with status 1. So do the commands of `jobos server` where SQLite
fails on the records in the middle of a command. `jobos setup` and `jobos hermes install` do so
where the records cannot be written or reached at the moment: the disk is full or fails, the file
may not be written or does not open, or another program holds it. Any other error of SQLite keeps
its traceback there, because nothing else says where such a fault is. The server draws the same line
for a request that writes: the first is answered with status 507 and costs its log one line, and the
second with status 500 and a traceback. A file or a directory that the system refuses to any command
of JobOS is named in the same way, in one sentence with the system's own words and with status 1.

### Deleting a stretch

A person can have a stretch of time deleted: the server's owner for a job or for some of its
computers (`jobos server delete`), and a recorded computer for what its own pairing delivered
(`jobos/server/deletion.py`). One rule says which recordings go (`ring.may_hold`): every one that
may hold a moment of the stretch. A recording whose end was not reported may reach ten seconds past
the end of its period and is taken to. The first seconds after a computer's waking are in the
recording that was open when it fell asleep, until the recorder begins a new file. The server takes
no end that lies more than ten seconds past a recording's period, so a deletion of the time after
the waking leaves those seconds. One that reaches back to the moment at which the computer fell
asleep takes them with that recording. Whole recordings go, so more is removed than was asked for.
The owner is shown it first, and where more would go by the time the deletion is confirmed, nothing
is deleted and the answer is the new plan. A computer is taken at its word only for a stretch that
began within the last 24 hours, or as many as `client_delete_hours` says. Ten minutes more are let
pass, because a request takes time to arrive. With `0` only the owner deletes. The same request with
`dry` in the place of its identifier deletes nothing and says in numbers what would go and what
would stay (`Deletions._beforehand`). It is refused where the deletion would be. A server from
before that refuses a field it does not know, before it looks at the rest.

The rows of the recordings are deleted and no mark is left on them: when and how much a computer
recorded is part of what the person deletes, and a reader of the records needs no condition that one
of them could miss. In the same transaction the records get the entry of the deletion, the names of
the removed recordings, and a line for each thing that has to be removed besides. A line is struck
when its thing is gone. The bytes that a deletion counts are the sizes that the records have for the
files of its recordings, and not the room that was freed. A server that was ended in the middle goes
on by these lines before it answers its first request, and one that runs tries again every hour what
it could not remove. That can be a recording that a computer is delivering at the moment: a deletion
waits for such ones for a minute in all, and what still arrives of them is turned away. The thread
of the request that made a deletion does its work, and the hourly one passes over a deletion that
such a thread still has.

No line names what a server left that ended at the wrong moment, so a server that starts looks for
it every time, before it answers anybody. It empties the directory in which recordings are made to
be played, and it holds the kept transcripts of each job against the meetings. What a write that was
cut off left goes, and so does a transcript whose meeting is gone or is made of other sound since.
One that somebody asked for anew stays until the new one is there. What cannot be removed is named
in the log, and the next start tries it again.

Two things are left to whoever uses them. A recording that is being played when it is deleted is
sent to its end, and a picture that the agent's tool is writing is left alone until a minute after
its last change. The deletion is not done as long as one of them is there. Nor is it where the
system does not let the server look into a directory that can hold such files, because nobody knows
then what is in it.

A delivery is turned away where its name is one of those that were removed, and where the recording
that it describes may hold a moment of a deleted stretch. It is answered as complete, so that a
client which does not know deletions goes on to its next recording, with `deleted` beside it. That
is judged by computer and not by pairing, so a computer that has left and is paired anew under its
name brings nothing back. Which pairings are one computer is judged for each as of the moment at
which it was made: it continues the computer of its name where that one alone has had the name in
the job and every pairing of it had ended by then. A pairing that is made beside one in force is
another computer, also after the other has ended. So a pairing that is made or ends later changes
nothing for the others, and a deletion that names a computer goes by it for good. A question for the
screen of a deleted moment is answered with the error `not_kept`, which then says when it was
deleted: by the clock of the job, which the sentence names, or in UTC where the job has no time zone
that the computer knows.

The computer on which the server runs can be recorded for the job itself. Then `jobos server delete`
also removes what the ring there still has of the stretch and the server had
(`deletions.remove_deleted_there`): no pass asks about a recording that is delivered, and the newest
of each track stays in the ring until a later one is there. What the system does not remove at once
goes on that computer's list of deletions, as it does where a delivery is turned away. No other
computer is told of a deletion before it delivers.

What has arrived of a delivery that was not finished goes too, where the recording may hold a moment
of the stretch. Of a recording that ended before the stretch and stays, every upload of other bytes
than its own goes, because a longer form of it can reach into the stretch and its computer may never
finish it.

Four locks keep other work from writing something of the stretch down again: the records' own
transaction for the rows, the lock of the pass for meetings for measurements, meetings and
transcripts, the lock of the reading for the words on the screens, and a lock for each name for the
files of a delivery.

The words that were read on a removed recording go with its row. Where one of these recordings is
being read at that moment, the process that reads it is ended and the pictures that it got out are
removed, before the files of the recordings go, and nothing that was read is written afterward. The
lock holds that in either order: a process is started only under it and after a look at whether the
records still have the recording, and the deletion asks for it after it has taken the rows out.

The words that were heard in a removed recording go with its row too. Where it is being heard at
that moment, the process that hears it is ended, and its copy of the recording is removed. A
process that hears another recording goes on.

The log of the windows ([Which window was in front](#which-window-was-in-front)) loses the time of
every recording that goes, up to the end of the last second that it may hold. A window that was in
front for longer is cut there. The log can be there before its recordings, and a computer that
deletes a stretch removes by itself what it has not sent yet and names the stretch alone. So a
deletion takes the log of the whole periods around the stretch too, as far as a recording can reach
that holds a moment of it, and leaves there what was in front during a recording of the picture that
stays, which shows the same titles. A recording of the sound does not keep a title: the sound is
delivered first, so it can be all that the server has of a time whose picture was deleted on the
computer.

A log of these periods that comes after the deletion is passed over, by computer and not by pairing
as for a delivery, and is answered like any other. Nothing in the records says which recordings of
that time were turned away, so the log can lack some minutes whose recordings are there. It does not
where the computer itself asked for the deletion and began the file after that. By then it has ended
each recording of the stretch, and the file of its log that goes with it, so a new one has nothing
of them. A file that it began earlier can have something of them, and can be on its way while the
computer asks. The two clocks can differ, so up to ten seconds before the request count as after it.
A recording that is turned away takes the log of its time with it.

`jobos server delete --app` deletes what was recorded while one application was in front
(`jobos/server/front_delete.py`). It reads in the log when that was, and asks the running server for
a deletion of each of these times. Each is a deletion like any other, because an entry holds one
stretch, by which later deliveries are turned away. Times in the same recording or in neighboring
ones are joined into one stretch where that takes no further recording. The person is shown the
plans as one, and is asked once. The question has the time for which the application was in front of
each computer, and from when to when the recordings go, for up to eight of these times. Two
stretches can both take one recording, as the sound of five minutes in which the picture was begun
anew, and it counts once. Where more would go of a stretch by then than was shown, the command stops
there, and shows and asks again for what is left. That is what the log has of the same application
by then and what was shown and is not deleted yet. The log can have lost some of the latter: a
recording of the sound takes the log of all its time with it, and another recording of the picture
in that time can be one that is still to go. For the same reason a command that ends before all is
deleted does not send the person to the same command again. It names a command for each stretch that
is left. A part of a name that several applications have deletes nothing.

The meetings whose sound held a removed recording lose their transcripts and, unless the owner keeps
them, the records that were written of them, and are looked for again in the sound that is left. One
that is still found has a transcript at once, put together from the words that are left. A
record names the sound that it was written from, so one that was written while its meeting had
another beginning or end is found as well, and one that was written from none of the removed
recordings stays. Where one of its recordings was replaced since or is gone, or another came between
them, nothing says any more from which ones it was written. Then it goes if its meeting can have
held a removed one, and the plan and the answer name it by itself. A meeting can have held all that
no silence parts from its first minute and that had begun when the record was written. Such a silence
is longer than the pause that a call may have, by any judgment of what silence holds and by
recordings that were there at that time.

A record stays where it can hold nothing of what goes (`Deletions._outlives`). The period behind a
talk belongs to its meeting and is often quiet, so whoever took back a private call some minutes
later would lose the record of the talk with it. Each recording that the meeting loses has to have
been made into words, and nobody may have spoken in it. The words that the record names as those
that it was written from have to be in the recordings that stay, because one of the others can have
been heard anew since. And no call of the meeting may go, because the record can have a part for
each, also for one in which nothing was made out. A recording that waits to be heard or has failed
takes the record along, and so does a meeting that has another beginning or falls apart. The record
that stays gets the `input` of what is left. So a later deletion beside the meeting does not take it
for one of other sound.

What is left of such a meeting is not handed out to have its record written ([When a meeting's
record is due](#when-a-meetings-record-is-due)): the person deleted a part of it, and is not sent
the rest for that. The transaction that takes the rows out ends its handout, and a meeting that
nobody was told of counts as told up to that moment. Only much that is said afterward can still
bring a message, once the meeting is over. The record that an agent is writing at that moment is
refused when it comes, because its words are gone. Its message can arrive all the same: the program
that sends it asks nobody. So the plan and the answer have the time of such a record in
`being_written`, and `jobos server delete` and `jobos client delete` say it. Both name the records
that go by the time of their meeting as well: the plan has it with each, and the answer to a
recorded computer in `records_of`.

A statement ([Statements](#statements)) goes where a removed recording of the sound of its pairing
may hold a moment of its quote. Three seconds more count on either side of the quote, because the
clock of a recorder and the sound of one recording can lie apart by a second or two. A recording
that was heard reaches as far as its sound does, also where that clock was set back while it was
written. A sentence that goes on over the border of two recordings was heard in both, and a
statement with words from it goes with either.

The times of a transcript that was made as a whole run late, and nobody knows in which recording a
word of it was heard. So a statement from such a transcript goes with every recording of its meeting
that began before the end of its quote. A deletion takes too much there and never too little.

The meeting is not asked for, so it makes no difference that it has another beginning or end by now,
or is none any more. What the person withdrew goes as well, and so does what a statement said before
a correction. An owner who keeps the records of the meetings keeps their statements too. The plan
has the text of each statement that goes, and a recorded computer is told their number alone.

The names of the work ([The names of a day's work](#the-names-of-a-days-work)) lose the time that
the removed recordings hold. That is judged for each pairing and in whole minutes, so a minute of
which a part was deleted goes, and what is left of its stretch stays. A sentence goes where a minute
goes on which it rests, also where the piece has other time on that day and where that minute was
put into another piece since: nobody can say which half of a sentence came from which stretch. A
piece goes with its last minute and its title with it, and what was joined to it is a piece of its
own again. One that has time left keeps its title, which stands for its other days too. Where that
title was given for time that goes, the plan says so, because only the person knows whether it has a
word that was to disappear. The title that an agent had given such a piece before goes in any case.

An owner who keeps the records of the meetings keeps none of this. An hour whose recording is gone
is a length that nobody can check. The plan names each piece with the minutes that it loses, and
says how the hours are printed before. A recorded computer is told the number of these pieces and no
title.

A server that was started before an update can go on with the code that it loaded while the records
have the newer schema. One that knows no statements or no names of the work would leave them. So two
triggers in the records end every deletion that does not say both how many statements it took and
how many pieces of work lost time. That is the first thing that a deletion writes, and nothing is
removed then. `jobos server delete` says that the server has to be started again. The request of a
recorded computer waits there until a newer server runs.

A download that is made from a removed recording goes whole, with all of its files, because no file
can lose a part of itself ([A stretch as a file](#a-stretch-as-a-file)). The names of the recordings
decide that and not the times, so a download of another computer stays. The plan of the deletion
names the downloads. One that was asked for since then goes too and is named in the answer. Where
one is being built, the deletion waits for the end of its build, ten seconds at most, before it
removes the recordings. A recorded computer that has its own recordings deleted takes the downloads
with them in the same way, and is told how many went.

SQLite overwrites a row that is deleted from the records file, and the log that it keeps beside that
file is emptied. Where another program reads the records for longer than half a minute the log stays
as it is, and the deletion counts as done all the same. The server notes that, and tries again after
the next deletion, after the next change of a variable's value and when it starts. When SQLite moves
rows from page to page it can leave a copy of one in the unused part of a page, which it does not
overwrite. So now and then the text of a deleted record can still be read in the file. The text of a
statement cannot, because the tables of the statements are written anew when one goes. The same is
done with the names of the work, and at every deletion: a title that the person had already taken
back is found by no row any more, and a copy of it could still be there. The tasks, the drafts and
what these rest on are written anew when a reply loses its words. The titles of windows were looked
for: of some ten thousand that were deleted in trials none could be read, and a test goes on
looking.

A reply that an agent drafted repeats what it rests on, so it loses its words in the transaction
that takes the recordings out (`jobos/server/forgetting.py`). Each row of `draft_sources` is one
thing that a reply rests on: a meeting or a screen with its pairing and its time, a note or a
statement with its identifier. The table refuses a row by which a deletion could not find the reply.
The words of a meeting go by the rule that holds for the quote of a statement
([Statements](#statements)), and those of a screen go with the recording of the picture. The later
rounds of a task's drafts go with the first one that goes, because they were written from it. A row
of round 0 stands for what was said of the task before there was a draft, such as what is missing,
and where that goes, every round goes. One reply can answer several messages, and goes with what the
task of any of them loses, as long as that is part of the task with the reply. The rows of the
drafts stay, with how and when a reply was sent and when its words went (`gone_at`), and the task
keeps the moment at which a deletion took them (`lost_at`).
A reply that names nothing it rests on stays, because nobody can tell what it was written from. So
does what was said of a task that has no reply, where that names nothing. The plan has the number of
both, and `jobos server drafts --forget` takes them out when the person asks for it. An agent alone
fills `what`, `missing` and `to_do` of a task. Its `note` can also be the person's, from when they
closed the task, and nothing in the records tells whose it is, so it is counted and taken as the
others are. A note or a statement that is removed by itself takes the words of the replies that rest
on it as well. Where a statement goes by which the person promised something, its line among the
tasks is closed, and what was said of it goes with the reply to the message that it was joined with.

A quote is looked up in files before the reply is written, and a deletion can be carried out in
between. `forgetting.gone` tells the transaction that writes the reply whether something it rests on
went meanwhile. The entry of a deletion has the number of replies that lost their words, and a
trigger refuses one without it, so that a server which was started before the update cannot delete a
recording and leave the replies.

The words of a reply also go by themselves 90 days after a task was closed (`forgetting.KEEP_DAYS`).
The thread that tries unfinished deletions again looks for such tasks when the server starts and
then once an hour. The log says how many replies there were and nothing of what they said.

These stay on the server: the record of a day, unless the owner has it deleted as well, the brief,
the facts and the documents, the statements for a day or from a document, what was set for the job,
its environment variables, what a reader delivered of the person's chats, with the tasks and with
the drafts that rest on nothing that goes, the record of what was changed ([The page](#the-page)),
which holds nothing of a recording,
the list of what agents have read ([What agents have read](#what-agents-have-read)), which holds the
times that were read and no word of them,
and the server's log, which names a meeting by its first minute.

The plan of a deletion names the records of the days in which the stretch lies and of those on which
a meeting began that loses its transcript. It goes by the clock of the job and by the computer's
own, which dated the records before the job had a time zone. Where the two give different days,
where the computer does not know the zone, and where the zone was set, changed or cleared after the
stretch began, the plan also names the records of the day before and of the day after, marked
`near`. A request can have any of them deleted, and `--day-notes` asks for none that is `near`.

A deletion does not reach what has left the server: what an agent or its model provider kept of an
answer, a copy that a person made, a backup, and what a pass of a package derived. The plan names
the agents that have read some of the stretch. The record of a
meeting that an agent writes after the deletion, from the transcript that it read before, is
refused, because that transcript is no longer in force ([Notes](#notes)). The server cannot tell
what an agent puts into a fact or into the record of a day, or a record whose transcript was read in
another process of the agent, which the plugin sends with the `input` that the meeting has by then
([Hermes](#hermes)). Copies of the records file that lie beside it are named to the owner. Of the
pictures that the job's agent looked at, the server removes those that lie in the temporary
directory which it uses itself. Hermes gives its programs another one, and an agent can run under
another account. So the agent's tools remove them as well, before they do their work
([Hermes](#hermes)).

`REMOVED` and `KEPT` in `jobos/server/deletion.py` name every table of the records and say what a
deletion does with it. A test fails for a table that stands in neither.

### Pipelines

A pipeline is a function of the archive that writes derived data for a job. The planned ones, in
the order they are being built:

1. **Timeline**: what happened when, from the segment index; a picture of the screen at any moment;
   any stretch as video files ([A stretch as a file](#a-stretch-as-a-file)).
2. **Meetings**: stretches in which a computer played sound are meetings, whatever its microphone
   heard; each gets a transcript with the two sides kept apart.
3. **Memory**: what is known about the job. It is built as notes that the server keeps and that
   the person and the job's agent write ([Notes](#notes)). The server derives none of them, so
   this one is no function of the archive.
4. **Tasks**: what the person owes whom, as a queue an agent can work on. Each message that somebody
   else sent in the chats that a reader delivered is one task ([The reader](#the-reader)). One that
   is not meant for the person (`jobos/server/addressing.py`), asks nothing or may have been
   answered is set aside with one word for the reason. It is counted beside the list, the person can
   bring it back, and it is closed after two days. Where no rule can tell, a task stays on the list.
   One is closed at once where it is certain: the person sent its draft or quoted its message, or
   its author deleted the message. Of a meeting only what the person promised there is a task
   ([What the person promised](#what-the-person-promised)). JobOS writes no reply itself: an
   agent or a pass can store one (`jobos/server/drafts.py`). It names what it rests on, and is
   refused where a quote does not stand there, where somebody has written meanwhile and where one of
   its texts looks like a password or a key. Several messages that one reply answers are one task,
   and one of them that is closed by itself is a task of its own again. What an agent took and said
   nothing of for a day is the person's again.
5. **The words on the screens**: the text that the recorded pictures show, with its place on the
   screen and the time for which it stood there ([The words on the
   screens](#the-words-on-the-screens)), and what is asked of it ([Asking for the
   words](#asking-for-the-words)).

Speech and the words on the screens are recognized on the server's computer, with the engines that
the person installed or named there. JobOS itself calls no model. Where a model is needed, as for
the record of a meeting, the work is the agent's, with the model account already configured in
Hermes ([Hermes](#hermes)). JobOS has no account system and no service of its own that recordings
are sent to.

Where the ends of its segments are known, a stretch of the timeline ends where the recordings in its
files ended, the later of the picture's and the sound's, and a segment continues the stretch before
it only if it begins within ten seconds of that end. So a recorder that was stopped and started
again shows as two stretches, also within one period. Where no end is known, the stretch reaches the
end of the period. The ten seconds have room for the seven by which a file can begin after its
boundary ([Capture per system](#capture-per-system)). They would have none for key frames ten
seconds apart or more, on macOS about nine: a file that ffmpeg cuts could then begin too late, and
its recording would show as a stretch of its own.

The picture of a moment is the first that was recorded at or after it, in the same film less than
five seconds later. A recorder writes one every second and pauses for up to three. A longer pause is
a hole in the film, as where the computer was too busy to give the recorder a turn, and at a moment
in it nothing was recorded. To find the picture, ffmpeg decodes from the key frame before it, which
is at most five seconds of the recording. The server looks in the file that was being written at the
moment and then, because that file may have ended just before, in one that began within ten seconds
after. Where the files of one pairing of a computer follow those of another there, it looks in the
files of both. Two pairings of one name that recorded at the same time, for longer than those ten
seconds or for a time that nobody reported, are taken for two computers, and the asker has to
choose.

A picture whose words were read has an exact moment, known to the thousandth of a second. Asked for
it with its fraction, as `1773496890.204` or `1773496890.000`, the server takes the file in which
the picture was read before all others, and the answer is that very picture, or `not_kept` where its
video was deleted. The last picture of a file and the first of the next can have the same moment.
The file that began later is taken then. Where a picture of each of two computers was read at the
moment, the asker has to choose. A moment without a fraction asks for the second, as the page does
for a click on a bar. An address of the page that names a moment with its fraction asks for that
very picture. Where two files overlap, that second is answered from the file that began later, which
can show another picture than the one that was read.

### Meetings and transcripts

Meetings are the first pipeline that writes data of its own; the timeline is read from the index
as it is. Nothing is started for a meeting: a computer is recorded all day, and a pass in the
running server finds the conversations in the sound that is delivered, whenever a sound file
arrives and about once a minute. It takes three steps:

1. **Measure.** A sound segment holds two mono streams, `far` and `near`. Opus spends next to
   nothing on silence, once the recorder has replaced an encoder that does not ([Capture per
   system](#capture-per-system)). So the bytes of a stream say whether there was sound in it, and
   nothing is decoded to find out. Each archived segment is measured once with `ffprobe`: the bytes
   of each side, and the length that its packets cover. The measurement belongs to the segment's
   name and SHA-256, so a segment that is delivered again with other bytes is measured again.
2. **Judge.** A five-minute period has sound when its far side holds more than a factor times
   what a silent stream of its length holds. Only the far side is judged: a person who talks in
   the room with nothing playing fills the microphone's side, and is not in a meeting.
3. **Join.** Periods with sound that follow each other are a run, and a run is a meeting,
   widened at each end. It is one from its first period on, and is marked as open until the run
   has ended.

| What | Value | Why |
|---|---|---|
| The factor | 6 times the floor | periods that held a conversation lay at 8.8 times the floor and above, periods without one at 4.6 times and below |
| The floor: what the far side of a silent period holds | the commonest size among the segments of the last days, sorted into buckets of 5000 bytes | it depends on the encoder and the device, and silence is what a working day holds most of |
| The floor of a computer whose commonest size is more than 90,000 bytes, or that has no whole segment | 45,000 bytes, until 24 segments have that size | Opus spends 3 bytes on each of the 50 packets of a second of digital silence. The commonest size of a new computer can be that of a call, and 24 segments of a call or of music are not of one size |
| A segment counts toward the floor | if it is at least nine tenths of a period long | a writer that is restarted leaves short files, whose sizes say nothing about silence |
| A pause inside a run | one period without sound | a conversation has pauses; two such periods end the run |
| Widening | one period before the run and one after, by which the records know the meeting: its `start` and `end` go with the recording around the run, to the first one of the computer, to the last one and to a gap, unless somebody spoke beyond it | people greet each other before a period reaches the factor, and nobody was recorded in a period without a recording |
| A period is over | once its sound reaches its end to within 10 seconds, and otherwise 120 seconds after its end by the server's clock | the next file can open 10 seconds late, and a recorder that was stopped or cannot reach the server delivers nothing that would say it |
| The length that a period is judged by | what its files hold together, 180 seconds at the least and 300 at the most; 300 seconds for as long as it is not over | a chime costs most through the silence after it, files that follow each other overlap, and some talk in a file that was closed early is no sound of a period whose rest is quiet |
| A run has ended | once the two periods after its last one with sound are over and have none | the file of a quiet period can turn out to have sound, and the meeting then goes on |
| A long meeting | more than 90 minutes; kept whole and marked | it may be two that followed each other, and sizes cannot tell where the first ended |
| What a pass judges again | the last seven days | what is older is judged again only when a segment for that time arrives |

The numbers were measured on real working days, against sound that was decoded and listened to.
Two limits follow from reading sizes. A call that is taken somewhere else than on the recorded
computer plays nothing there and is not found. And any sound that the computer plays counts. One
period with sound is a run already, and a period has sound once its bytes are over the factor,
however little of the five minutes they come from: a video that is watched for a minute looks like a
conversation, and nine pieces of speech and music did after 30 to 60 seconds. With files from a
recorder that did not replace its encoder yet, one second could be enough.

A period of which less than three minutes were recorded is held against what silence of three
minutes holds. A short sound costs mostly through the silence after it, for which Opus goes on with
some 2,100 bytes a second until the recorder takes a new encoder 45 seconds later. Of some fifty
sounds of a desktop the costliest left 131,743 bytes more than silence. Two short sounds that lie 25
seconds or more apart in such a period can still be listed as a meeting.

A meeting is known by its start. Its identifier is the minute it begins, in UTC, and the first
digits of its client's identifier, as in `20260314T1015-4998`. The pass brings the meetings in the
index in line with what it finds, and what it finds can change: a segment that arrives late, from
a computer that was offline, extends a meeting or joins it with the next. A meeting whose beginning
moves keeps its identifier, which then names a minute in which it no longer begins.

A meeting that is marked as open may still be going on. It is given only to those who ask with
`open=1`, because a program that does not know of such meetings would take what there is of one for
the whole. With `open=1` every meeting has `so_far`, which is true for one that is marked, and
`said_until`, the moment up to which its words are there. One that is marked has `call_ended`, which
is true, where its computer has told the end of its last call and every word up to that is there.
The answer for one meeting has `hung_up`, the moment of that end, and `calls`, the time of each,
where the meeting is two calls or more. Without `open=1` the list leaves a marked one out, and the
answer for it alone gives no turns and says that its transcript waits. The `end` that is given for
it is where the sound of it that is there ends. The search in what was said finds its words without
being asked for such meetings, and its answer says up to when they are searched (`open_until`,
below).

`start` and `end` are the time of a meeting's recordings, and nobody is told these as the time of
the meeting. `began` and `ended` are (`meetings.lasted`): from the beginning of its first call to
the end of its last, as the recorded computer reported them. The calls count that lasted a minute or
longer and lie in the periods with sound, and they decide only where they reach over half of these
periods or more. Otherwise, and at an end where the call went on beyond the recordings, the first
and the last word say it. Until these are there the recordings do. `until` is the nearest minute to
`ended`, and `minutes` the length, so that everybody who tells the time of a meeting tells the same
one. A question by a time finds a meeting by `start` as well as by `began`.

With `open=1` a meeting also has the `wording` of the words that are there, a text that stands for
just these ([Statements](#statements)). It covers the segments up to the last one that was heard or
could not be, and one among them that waits or could not be heard counts as well. So a silent
segment that arrives later leaves it as it is, and one with words does not. Who reads a long
transcript in parts asks for the later parts with `wording=W` and is given the turns of those words
and no others, however much was said since. The server keeps no list of the wordings that it gave.
It works out the one of all segments, of all but the last and so on, and takes the first that is
`W`. Where none is, a segment was deleted, replaced or heard anew, or one came late, and the answer
is the error `other_words` with the status 409.

Each sound segment of a meeting is heard by itself once it has arrived, also while the meeting goes
on. It is decoded, each side into a mono file at 16 kHz, and an engine says what it hears in each of
the two files. What it heard where there is no sound is dropped, because a recognizer writes words
over silence, and what is left of both sides is put in order as turns: `them` for the far side, `me`
for the near one. So who spoke is not guessed, and the voices of the far side are not told apart.

The words are kept in the records (`heard`), with the segment that they were heard in and with its
SHA-256. They go in the transaction that takes the segment's row out, or that notes a delivery of
other bytes, and none are written for a delivery that the records do not name any more. So the words
of a recording go when it is deleted, whatever is at work on it, and a segment that arrives late is
the only one that is heard for it.

The transcript of a meeting is put together from the words of its segments each time that somebody
asks for it. The time of a word rests on its own segment alone: on the second at which that one
began, which its name says, and on the place of the word in its sound. The page plays a turn from
that moment, and `jobos server frame` and `jobos server play` go by the same clock. So no segment
that is deleted, replaced or late moves a word of another. A segment can have a few seconds more or
less sound than the time in which it was recorded. A word at its end is then told that much too late
or too early, and with the next segment the times are right again.

Where two segments meet, the engine had begun anew, and a sentence that goes on there was heard in
two pieces. Two pieces of one side are given as one turn where the one ends within two seconds of
the end of its segment's sound and the other begins within two seconds of the beginning of the next
segment, unless the first segment has more than three seconds less sound than the time between the
two beginnings. Where both segments hold the same moment, the words with which the one ends and the
other begins are given once, and the turns of the two stand in the order of time. What the engine
misheard because it had no more than half of a sentence stays as it is.

Where a transcript stands follows from the segments. It waits as long as one of them does, it is
ready once each was heard or has failed for good, and it has failed where none could be heard. A
segment that failed is tried once more. After that it is a hole: the answer for the meeting has the
stretch and the reason in `missing`, and the transcript has a line in its place wherever it is read:
as a text, on the page and by the agent. A hole goes when the segment is delivered again, or when
the owner has the meeting heard anew (`jobos server transcribe`).

For people and programs that read files, the server also writes a transcript under the job, as
`jobs/<job>/meetings/<meeting>.json` and as a text file of the same name, once the meeting is over
and none of its segments waits. Who reads files takes one for the whole, so both are removed when
the sound of the meeting changes or a deletion reaches into it, and are written again once it is
whole. The text has its times by the clock that the job had when it was written, and where the job
had a time zone its head says whose clock that is.

A meeting carries one SHA-256 over the names and hashes of its sound segments, and its transcript
names that as its `input`. An earlier JobOS made the transcript of a meeting as a whole and kept it
in these two files alone. Such a transcript is given out only for a meeting that still has the
`input` that it was made from. Its times go by the sound of all segments laid end to end, so they
run later and later where the segments have more sound than the time in which they were recorded.
Once the sound of that meeting changes, or the owner has it heard anew, its segments are heard one
by one as those of every other.

Speech recognition is an interface. An engine has a name, says what it lacks on this computer,
and turns one sound file into pieces with a start, an end and a text. Two engines are built in.
`faster-whisper` uses the Python package of that name, on the processor. The package is imported
only inside its engine and only when a transcript is made, so JobOS runs without it, lists the
meetings and says how to install it. `command` runs a program that the settings name, which gets
a sound file and a language code and prints the pieces as JSON, so any recognizer can be plugged
in. The program is looked for as the recorder's programs are ([Capture per
system](#capture-per-system)) and started by the path at which it was found. An installed package
can register a further engine ([Extension points](#extension-points)). What an engine returns is
checked before anything of it is kept.

`jobos words install` installs the package ([The recognizers](#the-recognizers)). Where it cannot, a
line for the person is printed. It goes through pip where the Python that runs JobOS has pip, else
through uv. uv installs JobOS again with the packages that the line names beside it and removes
every other. So the line tells it what JobOS was installed from, which Python to install on, and
every package that uv holds beside JobOS. Those are read from the receipt that uv keeps in the
tool's directory, each as it was asked for, without an account that an address may hold. Where there
is no receipt, or an entry has a form that JobOS does not know, the line names the recognizer alone,
and a sentence after it says that uv installs nothing else. What JobOS was installed from is read
from the metadata of its package: the address of a packed archive or of a Git repository, or the
path of an archive or of a directory of the computer. Where the metadata names none of these, the
line names what the install scripts install ([Install and upgrade](#install-and-upgrade)). The
Python is 3.13. When it was chosen, it was the newest for which every package that the recognizer
needs was published in built form for Linux, Windows and macOS. The install scripts install JobOS on
the same one, so that uv mostly keeps the environment that a script made. Where JobOS runs on
another Python, uv makes the environment anew, and a sentence after the line says to end the
recorder and the server first and to start them again afterward. On Windows a sentence of that kind
follows uv's line on every Python: a program that runs cannot be replaced there, and uv can make the
environment anew also for an install that asks for no other Python.

The built-in engine reads the sound file itself and gives the model its samples, so the package's
own decoder of files is not used for it. A recognizer that is handed silence writes words over it,
and one that hears two turns with too short a pause between them makes one sentence of both: "at
six" and, twenty seconds later, "eight hundred is right" became "6.800". So JobOS has the package's
voice detection find the stretches of speech that a silence of two seconds or more parts, and gives
the model these stretches with a pause of 1.4 seconds between them. It asks for the time of every
word and puts each one back to where it was said. A piece that runs across a silence is cut there,
so that a turn stands where it was said and not where the speech before it ended. The package does
not document the parts that this needs. With a release that lacks them the package takes the
silences out itself, and a piece is cut where two of its words lie two seconds or more apart.

Behind the last word of a recording the package can give the model a breath in a window of its own,
and the model can write "Thank you" over it. A piece that begins in the last second is left out
where the model takes that window for silence and finds the first word of the piece less likely than
one in ten. The first of the two alone is no sign: it also holds for the last words of a sentence
that the end of a recording cuts.

The model hears thirty seconds at a time and can leave out a sentence that the end of such a window
cuts, so where somebody has a voice at that end for a second and more without a word, the model hears
the place twice more, from two different moments on, and the sentence goes into the transcript only
where it writes nearly the same both times.

The built-in recognizer tells nobody that it is used. The library with which it finds the voices,
ONNX Runtime, sends events to its maker unless `ORT_DISABLE_TELEMETRY=1` is in the environment when
it is loaded: events that describe the computer and name the program by its path, in which the
account's name can stand. JobOS sets the variable, whatever it was before, right before it imports
the package, loads the engine of an installed package or starts the program of a `command`, and what
these start inherits it. A pass or a capture module that brings the library has to set it itself.

The model is loaded from the files on the computer first, which asks nobody. Only where that fails
does a second load follow that may fetch it. A load that may fetch asks the model's publisher for
the newest revision every time, also for a model that is there, and waits for the answer without a
limit. So the first transcript fetches the model. That takes several requests, and the large file
comes from further hosts of the publisher's. After that a model stays at its revision until its
files are removed. A fetch that was cut off leaves the part that had arrived in the package's cache
(`~/.cache/huggingface/hub`), up to 480 megabytes for `small`. The next transcript fetches what is
missing, and nothing goes on with that part or removes it. For a model without a `tokenizer.json`,
also one in a directory that the settings name, the package asks the publisher at every load,
whatever it was told.

Recognition is heavy, so it does not run in the server itself. The server starts a child process
for one segment at a time, at the lowest priority. The child hears a copy of the segment that it has
held against the SHA-256 of the records, because another delivery can take the place of the file
while it works. It leads a process group
of its own, and the server ends it with everything it started when it runs longer than half an hour
plus six times the segment's length, when the segment is replaced or deleted or its meeting is to be
heard anew, and when the server ends. A meeting that grows ends no child. Windows has
nothing that ends such a group, so there the system's own `taskkill` ends the child and what
descends from it. A child whose server is gone without a word ends itself: the server holds the
other end of the child's standard input, and the child ends when reading there ends. On Windows the
child does not read. A read that waits on a pipe there keeps other calls on the same pipe waiting,
and a library can make such a call while it is loaded, so that the import of a recognizer would
never come back. The child asks once a second instead whether the other end is still open.

The segments of meetings that are marked as open, and of those whose mark went within the last hour,
come first, in the order in which they arrived. Every fourth is one of the others for as long as one
waits, so that neither kind waits forever: those that failed once, then the last one that a meeting
with words lacks, and then those of the newest meeting, in the order of time. When a segment of the
first kind arrives, a child on one of the others is ended and its segment waits again. That happens
to a segment once, and not to one whose turn it is as the fourth.

The server sets `OMP_NUM_THREADS` for every child. The library of the built-in engine follows it on
Linux; on macOS and on Windows nobody has looked. The value is four, or the number of processors
where there are fewer. While somebody is in a call at the server's own computer it is a quarter of
the processors, four at the most and one at the least. The server looks before each segment, into
the `status.json` of the recorder of its own home. Somebody is in a call where that file is less
than 30 seconds old, the sound is being recorded, and `quiet_since` in its part `audio` is null; a
time there says since when the far side has been quiet ([Store and forward](#store-and-forward)).
Where it is missing, somebody is in a call for as long as a meeting of this computer is marked as
open. With `transcribe.during_calls` at `false` no child is started in a call, and one that runs
when a call begins is ended and its segment waits.

The server's log has a line when a segment is begun, and one that says what became of it: made, with
the seconds it took, failed, given up, because it was replaced, deleted or asked for anew, or
waiting again. The lines name the meeting and the segment and nothing of what was said. Why one
failed stands in the records and not in the log, because a recognizer's error can hold words that it
heard.

Where the recognizer's package is installed and cannot be loaded, the reason says that, with the
error's own words. Where Windows did not find a library, it also names Microsoft's Visual C++
runtime, which is usually what is missing, and the line that installs it. Nothing looks for the
runtime before the first segment is tried.

A paired computer decides what bytes an archived file holds. `ffprobe` and `ffmpeg` are therefore
told that a sound segment is Matroska and that they may read files only, each segment is the one
input of a run of its own, and no list of files is written for ffmpeg to follow.

`jobos/server/said_search.py` finds when words were said, for the command `jobos server search`, for
a request of the owner and for the agent's tool `jobos_said` ([Hermes](#hermes)). The words are cut
and compared as the search of the screens does it ([Asking for the words](#asking-for-the-words)). A
place is a stretch of talk of one meeting: the turns that have one of the words, by either side, as
long as the next one begins at most sixty seconds after those before it ended. Every word has to be
in one of them. The answer has the pairing of a place, its meeting, its times and up to three of its
turns: those that bring a word which none before them had, and then the earliest of the others. The
newest places come first. `next` names the last place that was given, so words that arrive between
two questions have none of the others left out. A place comes a second time only where a recording
that lies before it is heard in between and makes it the end of a longer one.

An answer seldom has the words of its question. So each place has in `then` the two turns that
follow each of those given, whoever said them, also where they lie behind the end of the stretch
that was asked for. A turn that is given already is not in it. The turns after the last one alone
would leave out what was settled between two of them. A turn that begins more than sixty seconds
after those before it ended is not among them. So fewer than two mean a minute of silence or the end
of the meeting, unless words are missing there: a recording waits to be heard or could not be, or a
meeting that may still be going on has sent no more. `then_missing` says in that case from when on
they are missing and whether they are still to come, and tells of the last turn where that is so
after several. What lies behind such a recording is not in `then`, because it did not come next.
`left_out` is how many turns lie between the first and the last of all these and are in neither
list.

The search reads the words that the server would show, from the newest meeting back, and ends when
the answer is full. Of each meeting it reads those that are there, also while recordings of it wait
to be heard and while it may still be going on. The lock of the records is held for the list of the
meetings and for the words of one meeting at a time, and not while a file is read.

It asks for the words of a meeting by their wording, a text that stands for just these
(`transcribe.wording`). Before the answer is given, the records are asked whether they still have
the words in which each place was found (`transcribe.has`). Where they do not, because a person had
them deleted or the meeting was heard anew, the search begins anew. So nothing that was deleted is
in the answer, also where it had been read. That goes by the words and not by the row of the
meeting: the row of a call changes with every recording that arrives, is measured, begun or heard,
and a search that began anew each time would end with the call.

`missing` says how many meetings there are in what was asked for, how many of them have no whole
transcript (`without`), how many of these have words so far, which are searched (`in_part`), how
many others may still be going on (`open`), and what speech recognition lacks. `open_until` has for
each of those that are `open` and have words the moment up to which all of its words are there, the
earliest first: the beginning of the first recording that waits to be heard, or the end of the last
one. A plugin of the agent that Hermes loaded before an update knows `open` alone, and says of such
a meeting that it is searched once it is over. That a transcript is damaged is known when its file
is read, so one that the answer did not need is not counted.

There is no index of what was said, so a word that nobody said has to go through every transcript.
The search looks at the raw text of the words first, as the records have them
(`hearing.Heard.raw`), and puts a transcript together only where that text leaves it open whether a
word is missing. So it finds what the records have, also while the file of the transcript is missing
or is older than they are. Only of a meeting whose transcript was made as a whole the raw text is
that of its file.

That text is JSON, which writes the letters of ASCII as they are and every other one as a number.
The comparison makes letters of ASCII of a few others, such as a ligature. A transcript that has one
of these is read, but for the sharp s: it is common in German, and the double s that it becomes is
put in its place for the look. Every transcript is read for a word that has no character of ASCII at
all. Over 1,250 made-up meetings of an hour, with the records in the computer's memory, the search
for a word that is in none of them took 0.2 to 0.3 seconds in English and in German, and 1.6 to 2.2
without the look. A word in Cyrillic letters took two and a half seconds. Where the records are not
in the memory, the disk first has to give about 130 megabytes in English and 370 in Cyrillic
letters.

### The words on the screens

The server reads the words that stood on the recorded screens and keeps them, so that they can be
searched ([Asking for the words](#asking-for-the-words)). It does so without being asked, for every
job and every computer, once there is an engine to read with. Settings that name none ask for the
Python package `rapidocr`. JobOS does not bring it, so a server on which nobody installed it and
whose settings name no other engine reads nothing. The engine `off` ends the reading and deletes
nothing that was read.

All of it is set under `screen_text` in the server's settings, which the server reads when it
starts. A value of another kind ends the start there, as for every setting ([Archive](#archive)).
`skip_jobs` and `skip_computers` name the jobs and the computers whose screens are not read. The
name of a computer covers every pairing of that name, and the identifier of a pairing that one
alone. What was read of them before stays, and a search finds it. An entry that names no job and no
computer of this server is said in the log at the start.

The words of a picture recording are one row of the table `screen_text` in the records
(`jobos/server/screen_text.py`), which are the file `server.db` in the server's data directory. A
copy or a backup of that file has the words as well. A recording is what is delivered, replaced and
deleted, so its words come and go with it. The row hangs on the recording's own row by a foreign
key, and a stretch that is deleted takes its words with it in the same transaction. A delivery of
other bytes under the same name removes the row as well: the words were read from bytes that are
gone, and a recording that became shorter would keep words that a deletion of that time no longer
reaches. A delivery of the same bytes leaves the row, and so does the pass that deletes old video:
the words stay when the pictures go. `keep_days` is a limit of their own, and without that setting
there is none. Once an hour the server deletes the words of every recording that began longer ago,
whatever the engine is, and it reads and writes none past the limit. The limit counts for the titles
of the windows as well ([Which window was in front](#which-window-was-in-front)).

Not every picture is read (`jobos/server/text_pass.py`). A recording has about sixty key frames, and
most of them show what the one before them showed. A small gray copy is made of each, in which a dot
stands for 12 by 12 pixels, and a picture is held against the last chosen one by the number of dots
that differ. Held against the one before it, a text that is typed slowly would never count as
changed. Of the pictures that differ, those are chosen on which the screen comes to rest, those that
show a window for the last time before another one takes its place, and one every thirty seconds of
a screen that never rests. The first picture of a recording is always chosen, so the words of a
recording depend on that recording alone. No more than twenty are chosen: of more, those that stood
the shortest are given up, but never the first one and the last. No more than eighty are got out of
a file, because one that a paired computer delivered can have any number.

Two pictures count as the same screen where no more than sixteen dots differ. That is a text cursor
and a pointer that was moved, and some letters are as little: in an editor with a small font a word
of seven letters was 14 or 15 dots. So the picture that is read is not the chosen one but the last
that is the same as it, which has what somebody wrote after the chosen one was taken.

A word can also have stood on that screen and be gone in the last picture: it was deleted, or
another one took its place. Then the last picture that had it is read as well (`text_pass.went`), and
the stretch is divided there. For that the word has to be in two pictures one after the other, as
all is that stood for ten seconds, and to be four dots wide, which a pointer is not. That is about six
letters in a small font. An empty place that was written on since is no loss and adds no picture.

The choice is made once for a delivery and kept in the row, so a later go at the recording reads
what is left of it. A picture that was read is not read again, also where the settings name another
engine since. The row has the name of the engine that read last. For each picture that is read the
row has the moment at which it was taken, by which the server can cut the same picture again
([Pipelines](#pipelines)), and the stretch for which it stands, both to the thousandth of a second.
A line that stands in several pictures of a recording is kept once, with its place on the screen, as
long as no side of its box moves by more than twelve pixels. So a box can be up to twelve pixels off
in all pictures but the first. Beside the lines the row has every word of the recording once,
compared as the search of the notes compares them, so that a search can pass over the recordings
that do not have what it looks for.

What is secret in a line is not kept. A mark such as `[key left out]` stands in its place, and the
words around it stay. `jobos/server/scrub.py` is the one place that knows the forms: keys by the
beginning that their makers have published, signed tokens, private keys, the value behind a name
such as `password` and below a line that ends with the name of a key, a password as people write it,
in a sentence of nine languages, below its name or in a command, the password in an address, and the
numbers of cards and accounts by their check digits. It also takes the values of the job's own
variables whose names end in `PASSWORD`, `TOKEN`, `SECRET` or `KEY` ([Environment
variables](#environment-variables)). `Texts.write`, the only thing that writes a row, gives it all
lines of a picture together, because a long key goes on in the next line. It does so before it takes
the lock of the records, for which every delivery waits. A mark is no word of the screen, so it is
not among the words of the row, and no search finds it. The picture is not changed. The file in
which the reading process hands over its lines has them as they were read, lies beside the pictures
of that recording and goes with them.

Nothing is left out for looking like chance alone. The identifier of a commit, the hash of a file
and the number of an order do, and they are what a person searches for. So a password without its
name stays, unless it is the value of such a variable. The name of a key without a colon, as the
label of a field has it, is no sure sign either. Behind or below one, something counts that is as
mixed as a key of capitals, small letters and digits, which an identifier of small letters and
digits is not. Where people write a password, the line often speaks of one without giving it. So
what follows has to look like one there: with a digit or a sign in it, or a capital letter behind a
small one, and no address, file or version. A private key of which neither the first nor the last
line is on the screen is known by three whole lines, and a certificate and a picture in Base64 have
such lines too. Each form allows for the misreadings that the two built-in engines made in pictures
that were made for it, such as `O` for `0`, or a key that goes on in another line.

The forms have a number (`scrub.FORMS`), and a variable has a revision. Where words were kept by an
earlier number, or before the last change to such a variable, the server goes over them again
(`Texts.renew`), the newest first and 25 recordings at each look at which no process reads. The
records say how far it is, for each table that has words of the screens. A row changes in one
transaction, and the log that SQLite keeps beside the records is emptied after each step that
changed one. The table is not written anew for it, as that of the variables is, because it can grow
to gigabytes. In a trial none of the old words could be read in the file afterward where the rows
had the usual size, and of rows with a few words each one or two in a thousand were still there. A
word that was left out does not come back when the variable is removed.

What reads a picture is an engine (`jobos/server/text_engines.py`), as for speech. Two are built in:
`rapidocr`, the Python package, and `tesseract`, the program. An engine gets the path of one JPEG
and returns lines, each with its text and its box in pixels. JobOS checks that form and cuts the
boxes to the picture. What an engine raises over a picture is told by the kind of the error alone,
because its text can repeat what stood on the screen. An empty answer can come from an empty screen
and from a recognizer that does not work. So before the first picture of each go the engine is given
one with eight known words (`jobos/server/probe.jpg`), and one that gives none of them back is not
used.

A picture that is more than twice as wide as it is high, as two screens side by side are, is read in
pieces by both built-in engines. The pieces have equal widths of 2,000 pixels at most, and the lines
are moved back to their places. The package `rapidocr` would make such a picture smaller, and
Tesseract misses words in it where one screen is dark and another light. A word that lies across the
edge of two pieces can be lost.

The package `rapidocr` fetches a model that is missing or damaged. JobOS holds the package's two
models against the package's own list of checksums first, and does not import the package where they
differ. It does not use the package either where one of the two models may take more than one
thread, as in another version of it. The package runs on ONNX Runtime, which reports to its maker
unless it is told not to ([Meetings and transcripts](#meetings-and-transcripts)). The process that
reads has three kinds of variables in its environment from its start (`text_engines.environment`):
the one that turns the reports off, those that keep each library to one thread, and, as a second
guard against a fetch, a proxy at which nobody listens.

Reading is heavy, so it is done in a process of its own, as a transcript is: at the lowest priority,
as the leader of a process group that is ended as a whole, and ending itself when the server is
gone. One process makes one go at one recording, and one runs at a time, so the memory of a
recognizer is given back in between. The process gets the key frames out with one run of ffmpeg, has
the engine read the known words, and then reads the chosen pictures one after the other. What it
prints is thrown away, because a recognizer may print what it reads.

After each stage of its work, which are the getting out, the known words and each picture, the
process rests: three times as long as the stage took, with the quarter of a processor that `share`
stands for without a setting, and ten minutes at the most. `share` is a whole number of percent from
5 to 100, and with 100 there is no rest. The time is taken by the clock and not from the processor's
own count. Where other programs want the processor a picture takes longer, and the rest grows with
it. The share is therefore what the reading aims at, and nothing that the system holds it to.

The rests are for whoever works at the computer. While nobody is at the server's own computer none
is taken and none is owed, so a slow computer catches up over lunch and in the evening. The reading
has one whole processor then and no more, because a recognizer is given one thread. With each look
the server asks whether nobody is there (`jobos/server/unattended.py`), and tells the process by the
file `alone` beside its task. The rest that the process is in ends with the next second. When
somebody comes back the file goes: the picture that is being read is finished, and the rest after it
is taken.

That nobody is there is told by the recorder of the server's own home, in files that it writes for
others anyway. Its `status.json` has the word for its gate, and `locked` and `dark` say that the
screen shows nothing to anybody. Otherwise the log of the windows says since when nobody has touched
a key or the mouse. After five minutes nobody is there, unless the recorder knows of a call that goes
on or the computer plays something, because whoever listens touches nothing. A file of that log
covers a period and goes back no further than a minute before its beginning. So the server follows
the times back over the files that are still on the computer and over its own records, which have a
file once it was delivered, and stops at the first gap. Somebody is taken to be there where nobody
can know it: without a recorder beside the server, with a status that is 30 seconds old or a log of
which the last look is ten seconds old, while the recorder is paused, and on a desktop that does not
tell when a key was touched.

A recording is read in two goes at the most. The first reads five of the chosen pictures, the last
one and the four that stood the longest, and the second the others. The newest recording that waits
for its first go comes first, and a second go is made only while none does: where one arrives
meanwhile, the second go ends after the picture that it reads, and is taken up again later. So what
was recorded in the last hour is read before a backlog, and a day that shows too much is read
coarsely everywhere before it is read finely anywhere. A recording that began more than `back_days`
days ago, seven without a setting, is not read, and neither is one whose file the server has
deleted.

A thread of the server does all of this. It looks every two seconds, takes over what its process has
read, and starts the next one once the rest is over. Where nothing is due it asks the records again
twenty seconds later, or as soon as a film arrives. The two tell each other everything in files, in
the directory `screen-text` below the state directory, which is made for the account alone and holds
the pictures as well. It is removed when the process has ended, and at every start of the server
before anybody is answered, also where the reading was turned off since. So a server that is killed
leaves the pictures of one recording, until the next start.

What becomes of a go that fails depends on how far it came. A recording whose pictures cannot be got
out is tried once more and then given up, with the reason. A picture on which the engine fails is
noted as failed. One that ends the process, or takes it longer than ten minutes, is left for the
second go and noted as failed there. Where neither is to blame, nothing is noted on any recording.
That is so where the engine is missing or does not work, where ffmpeg or the process itself cannot
be started, where less than 0.2 gigabytes are free on the disk beside the reserve, and where JobOS
was brought up to date under the running server and the newer process does not know the older one's
task. The reason goes into the records and once into the log, and the reading is tried again ten
minutes later. A recognizer whose package is not there is looked for every twenty seconds instead,
also where it went while the server ran, as in an install of JobOS over an older version. Where the
memory runs short the reading is tried again at other times
([below](#the-memory-of-the-computer)). For each day the server's log has how many pictures were
read and how many failed, and nothing of what stood on them.

### The memory of the computer

A process that loads a recognizer takes several hundred megabytes. Measured on Debian 13 these were
up to 720 with `faster-whisper`, its model `small` and four threads, 590 with RapidOCR, and 150 with
Tesseract and the process that starts it. On a Linux computer with little memory and no swap that
can be more than a browser leaves. Linux then ends the process that counts the most, which can be a
part of the desktop. `jobos/server/memory.py` has what JobOS does about it.

- A process that loads a recognizer ends first. Where it lowers its priority it raises its
  `oom_score_adj` to 800, and what it starts has the same number. The process in which
  `jobos words install` tries a recognizer does so too. The server and the recorder keep the number
  that systemd gives them.
- None is started before what it needs is free: 1.0 gigabytes for a recording of a call, 0.8 for one
  of a screen, and 0.4 with Tesseract. That is what was measured and a margin for what other
  programs take meanwhile. For another model of speech and for an engine that a package brings
  nobody has measured it, and the same numbers hold. The memory is looked at again every twenty
  seconds.
- After Linux has ended one, the next is started a quarter of an hour later at the earliest. The end
  is known by its status, which is that of a SIGKILL that the server has not sent, or 75. With that
  the process says that it was given no more memory (`MemoryError`, `ENOMEM`), or that Linux has
  ended a program that it had started. Where Linux does not start the process itself for want of
  memory, it is the same. Nothing is noted against the recording or the picture, and it does not
  count as a try.
- A full disk is treated in the same way for the recordings of calls. The process ends with status
  73 then, because it could write no reason. ffmpeg tells a full disk from a damaged recording in
  words alone, so after it has failed the process writes a small block of its own, and the system
  says whether there is room.

Free is what `/proc/meminfo` gives as `MemAvailable` and as `SwapFree`, together. A computer that
has swap writes to it before a program is ended, so there the reading goes on beside programs that
fill the memory. The picture and the sound of a period arrive in the same moment as a rule, and with
them both kinds of process would begin, when neither has taken any memory yet. So what the one may
still take is not free for the other (`memory.Room`).

On a computer with less than 6 gigabytes of memory and no swap the words can come hours later. The
question of the setup says so before the person answers, and `jobos words install` before it fetches
anything (`words.comes_late`).

What waits says so in one sentence, with what is free and what is needed. The records keep that
sentence for the screens where every other reason stands for which none is read, and for the calls
it is the `reason` of a meeting that is `waiting`. `jobos words`, `jobos server text`, `jobos server
meetings`, the page and the agent's tools give it. For the calls it goes with the server that ends,
and where the recordings wait for the end of a call (`transcribe.during_calls`). Nothing is lost by
waiting, because the recordings are in the archive.

Windows and macOS make their swap larger by themselves when the memory runs short. They have none of
the files that are read here, and JobOS does none of this there.

### The battery of the computer

While the server's computer runs on its battery with less than 30 percent left, no process is
started that reads a screen or writes a call down (`jobos/server/battery.py`). Both go on when the
power is plugged in, or when more than 30 percent is left again. The two limits differ, so that a
number which goes up and down by one does not start and stop them. The process that reads the
screens ends after the picture that it is at, and the recording is taken up again there. One that
writes a call down is left to its end: it hears one file, and the next try would begin that file
anew. The one that hears a call for the bot while it goes on (`live.Listener`) is not started then
and is ended in the middle of a call, because it runs for as long as people talk. Transcript in the
bot says why no words come, and the recordings of the call wait as all others do.

A question about the last minutes goes before the battery. The first go at the recordings that it
waits for is made at once, and `Present` does not take the battery for a reason why nothing is read.

What waits says so where it would say that memory is missing, with one sentence that names the
battery (`battery.WAITS`). For the screens it goes once a recording is read, or where none waits any
more, and for the calls with the server that ends.

The system is asked once a minute at the most, for all of them together, and only while a recording
waits, a process reads or a call is to be heard. Linux has files for it below
`/sys/class/power_supply`. The computer runs on its battery where no supply of the type `Mains` or
`USB` is online and a battery is `Discharging`. A battery whose `scope` is `Device` belongs to a
mouse or a headset, and two batteries of a laptop count by what each can hold. Windows has
`GetSystemPowerStatus`, and macOS the program `pmset`. A computer without a battery, and one whose
answer is not understood, counts as plugged in.

### The text of a stretch

An hour of a screen has up to 240 pictures that are read, and they repeat most of their words.
`jobos/server/digest.py` makes one text of them. `jobos server activity` prints it, and the owner's
request `activity` answers with it, for a stretch of 25 hours at the most. It is made when it is
asked for, and nothing of it is stored. The module reads no records, no file and no clock: `asked`
in `jobos/server/text_search.py` gives it the pictures with their lines, the stretches and the
meetings.

- Pictures that follow each other and share at least half of their characters are one scene. Every
  run of digits counts as one character there, so that a clock or a counter does not divide them.
- A line that stands at one place in three of four scenes belongs to the desktop, as a panel with
  its clock does, and is left out. Fewer than four scenes do not tell such a line from a window's,
  and ten minutes at one window are a single scene. So the scenes of the hour before the stretch and
  of the hour after it are counted with it, and nothing else of them is used.
- Lines at one height are one row, from left to right. The topmost row of a scene's first picture
  is its title.
- A row is told once in the whole text, where it was first seen. One that begins with the whole of
  an earlier one at the same place takes its place, so a sentence that was typed is told once, at
  its end. Two rows that differ in a number are otherwise both told, because either number can be
  the one that is looked for.
- The times without a recording, those that were deleted, those of which nothing was read and the
  meetings stand between the windows, so that what is missing is not taken for an idle hour.

Where a computer has a log of its windows for the stretch ([Which window was in
front](#which-window-was-in-front)), the text goes by it:

- The first row says which applications were in front and for how long, the longest first and what
  was left out last. It has 200 characters at most and counts the applications for which it has no
  room.
- A picture is one of the application that was in front when it was taken, also where that was
  before the stretch began or after it ended. It is told for the times in which that application was
  in front while the picture stands, and never under the name of another one. What nobody noted of
  that time is told without a name, as all is where there is no log. The moment of a picture is
  known to a second: where another application came within it, the picture is one of the two, and
  counts for the one that was in front for longer while the picture stands. That time counts from
  its beginning, because the picture that is read is the last one of its screen, and the next window
  often comes within that second. A picture that was taken after the next recording began, or less
  than a second after the last write of the log, is one of the application that was in front until
  then.
- The title of a scene is the application and the title of the window that was in front for most of
  these times. The topmost row is told as the other rows are, unless the title has all of it.
- No window goes over a time that was left out or one of which the log has nothing. Where the same
  one is in front afterward, it is told a second time.
- A time in which something was left out stands between the windows, and the plain pictures of it
  are no scene. A picture is one of these where it has no words and was taken in such a time, or
  stands for a time that is such a one for the most part, because the log and the film can differ by
  a moment. Nothing is learned from it of the lines that belong to the desktop.

The question can name an application. Then the text has only the pictures that were taken while that
was in front, and the first row says so where it never was, as far as that is noted. The lines of
the desktop are still learned from all pictures, because what stands on every screen of one
application is its own. The times between the windows stay, those that were left out among them:
nobody can say of them what was in front.

The text has 12,000 characters at most, whatever the length of the stretch, and always covers the
whole of it. It tells six computers at most, those that were recorded the longest, and counts the
others. The room is given out in an order: an equal part for each computer, up to a quarter of it
for the times of which nothing was read and the meetings, up to half of it for these and the titles
together, and the rest for the rows, 120 characters for each title before any has more. What is left
out is counted where it would stand.

All times of one text have one offset from UTC, which the question names and the text does not. So
`jobos server activity` asks for a stretch in which the clock changes in two parts. Each of the two
texts has that room, and stands under a line with its first and its last second and their offsets. A
single text in which a time comes twice has that line as well. The agent's tool asks in parts too
and makes one text of them ([Hermes](#hermes)).

### How a day is cut

Whoever wants to know what a day went to first has to know from when to when one thing was done.
`jobos/server/work_cut.py` says that from the recordings of the day, without a model. `cut` gives
the stretches of the day, with the minutes of each that count, and what does not count, with the
reason. `jobos server work` lists them. Like the text of a stretch it is a function of what `asked`
gathers, and nothing of it is stored: the words of a day are still being read while somebody looks
at it, so a cut that was kept would be out of date before the evening. What has a name is kept as
whole minutes ([The names of a day's work](#the-names-of-a-days-work)).

Everything goes by whole minutes, so that lengths add up.

- A minute was recorded where the recordings of a screen hold half of it or more, or where a meeting
  goes on whose sound was recorded.
- One computer speaks for each minute, however many recorded it. It is the one in whose meeting
  somebody speaks, and otherwise the one of which the most pictures were read in those five minutes,
  because a picture is read where something changed. One that nobody touched for ten minutes or more
  speaks only where no other one was recorded. Where as many were read of both, as on a server
  that reads no screens, it is the one on which the most windows came to the front in that time, by
  the log of the windows. So a minute counts once, and a name that it gets rests on the recording of
  one pairing. A deletion on one computer then takes the names with it that rest on that one, and
  leaves the others.
- Ten minutes or more in which nobody touched the computer do not count, by the log of the windows
  ([Which window was in front](#which-window-was-in-front)). Whatever changed on it then changed by
  itself, whether or not that is read. A meeting counts all the same. The minutes in which such a
  time begins and ends had a touch, and are no part of it.
- Ten minutes or more in which nothing happened do not count. Something happened in a minute of a
  meeting, and by the log of the windows in one in which another window or another title came to the
  front or something was left out at the person's word. By the pictures it happened in one in which
  more than a fifth of the lines on a screen were not there in the picture before, or in which a
  line came that had not stood at its place in the hour before. Of such single lines those are left
  aside whose place moves by itself: a line was new there in a quarter or more of the pictures of
  the hour before and the hour after. Otherwise an advertisement, and a line that a recognizer reads
  now in one way and now in the other, would make nearly every minute count on a desktop at which
  nobody sits.
- Digits are left out of lines and of titles, so a clock is nothing that happens, and neither is a
  player that writes its time into its title. Whoever fills a table with figures changes nothing
  else, so the digits do count in a minute in which the log says that somebody touched the computer,
  and in the one after it. The clock is known by its place then. The minutes at a place are counted
  for that and not the pictures, because on a busy screen the clock is another one in one picture of
  many.
- A line with nine tenths of its letters at the same place is the same line, because a recognizer
  reads a line that stands still in two ways now and then. Where the digits count, every one of them
  has to be the same, because one can be all that somebody changes in a long row. Of a line from which something secret was
  left out only the letters around the mark have to be the same. Otherwise a screen that stood still
  would change while the server goes over the words that it has ([The words on the
  screens](#the-words-on-the-screens)), at the place between a recording that is done and one that
  is not.
- Where the words are not all read, nobody can say whether something happened, and the minutes count
  unless nobody touched the computer. The windows of the log do not change that, because whoever
  reads a long page changes no window: they only add what happened. Where there is another window at
  least once in ten minutes, the lists do not name the stretch among those that could not be
  checked.
- A gap of fifteen minutes that do not count ends a stretch, and so does time that has a name. A
  shorter gap lies inside of it, is no part of its length and is given with its reason.
- A meeting is a stretch of its own, from the minute in which it began to the one by which its end
  is told ([Meetings and transcripts](#meetings-and-transcripts)). Where nobody knows when that was,
  it goes by the times of its recordings without the one more on both sides, and has `about`. What
  was heard beside it is time like any other, in which something happened.
- What is left is cut where the words become others that stand on the screen and in the title of the
  window in front. The ten counted minutes before a place are held to the ten after it. A border is
  where the two have less than a third of their words in common, by the side that has fewer, and
  where that share is the smallest within five minutes. Where the ten minutes on one side have no
  words at all, it is where the words end or begin, so time that is not read yet stands by itself
  where the log does not have it either. The desktop's own lines are left out, by the rule of [the
  text of a stretch](#the-text-of-a-stretch), and so are the marks in the place of what is secret,
  which would stand on both sides. A minute has the words of the one picture and of the one window
  that stood there for the longest time: the last seconds of the window before would stand on both
  sides of every place.
- Of a title the name of the application at its end is left out, and so is the ending of a file. A
  title has few words, and what stands in every window of a program would make one thing of all that
  is done there. The name of the application counts, as one word, where the title has none, as on a
  computer that keeps no titles.
- A stretch of more than an hour is cut once more where its two sides are least alike. One of which
  the log alone tells stays whole where it has one window, because no hour of it has a word by which
  to tell it from the next one. A day has forty stretches at the most, and of more the two neighbors
  that are most alike become one. What is shorter than five minutes and stands alone counts and is
  given as a sum.

These numbers stand together in `Numbers`. They were chosen on invented days, and no real day has
been held against them yet. They serve for days of which only the windows are known as well. On five
kinds of such days, invented too, 2.5 of 100 minutes lay in a stretch of which the larger part was
another piece of work, and 3.8 in the worst kind.

The words of a day take the longest to go through, and the list is asked for anew after each change
of a name. So pictures are held to each other only for the minutes that have no name, with ten
minutes on both sides of them, and the words are looked at only where a rest without a name is long
enough to be cut. A day whose time has names costs next to nothing.

`digest.stretches` says what a stretch was: its head, and for whoever has to give it a name also the
titles with their minutes and the rows of its screens. By the log the head is the window that was in
front the longest, with its application and its minutes. It has 80 characters at most, and the title
gives way in a longer one. That of a meeting is the title of its record. Where the log has nothing,
the head is the title that stood on the screen for the longest time. That is the topmost row there
in which a word stands, such as the bar with the tabs of a browser, without the signs of its
buttons: each of them is read as a line, and one alone can stand above everything else. A word is
three letters in a row, or two signs of a script such as the Chinese. The bar stays the same from
page to page while the log has another title for each. So in a stretch of which the log has a part,
the titles from the screen count only where they have more of the time than the windows of the log
have together. JobOS's own page (`front.of_the_page`) is the head only where nothing else was in
front for half a minute: whoever looks at a recording does so beside their work. Where something was left out for half of a
stretch or more, it has no head, and the lists say that something that is not recorded could be
seen: the seconds of the window before it would stand for all of it. "In front" would not be true on
every system: where the whole picture is gray meanwhile, the log says that something was left out
whichever window is in front. Everything goes by the rules of the text of a stretch, but for the
time that counts alone and on the computer that speaks for it. The rows of all stretches of a day
share one room of characters, and what one of them does not need the others get.

`jobos/server/work_cli.py` has the commands `jobos server work` and `jobos server piece`. The one
prints a day, the hours of several days or a piece of work, and the other makes the changes that a
person can make. Both work on the records themselves and need no server that runs. A length is
printed as the records give it and is worked out nowhere else. What stood on a screen, and what an
agent can have taken from one, is printed with control characters as escapes, and in the table for a
spreadsheet a title that begins like a formula is quoted.

### Asking for the words

`jobos/server/text_search.py` answers every question about the words, for three requests of the
owner (`jobos/server/text_api.py`) and for the commands `jobos server search`, `activity` and `text`
(`jobos/server/text_cli.py`). The commands read the records themselves and need no running server.
Nothing of an answer is stored. An agent has a tool for the search and one for the text of a
stretch, `jobos_search` and `jobos_activity` ([Hermes](#hermes)). `jobos server search` also prints
when the words were said in the job's meetings ([Meetings and
transcripts](#meetings-and-transcripts)), and `--screens` or `--said` leaves the other out. An
answer as JSON is that of one request, and `--next` goes on with one kind: with the screens, where
`--said` does not say otherwise.

A search is for words that all stood on one screen at the same time. They are compared as the search
of the notes compares them ([Notes](#notes)), and each is found inside of a longer word as well. The
answer has places, the newest first and twenty of them at the most, unless the question names
another number up to a hundred. Those that show JobOS's own page come behind all others, and have
`own`. The log of the windows tells which they are: a browser was in front, with a title that begins
with `JobOS: `, the name of a job of this server and a comma. `next` begins with `own` once the
others are given. A search goes through the records once and keeps the places of the page that it
meets on its way. One that goes on from an earlier answer goes a second time for them once all
others are given.

A place is made of pictures of one pairing that were read, follow each other and have every word, so
a line that was typed over ten minutes is one place. It ends at a picture that lacks a word or could
not be read, at a recording that has one of the words nowhere, is not read or was given up, at a
time that was deleted, and where no recording began within ten seconds after one that ended. A
picture that still waits for its reading ends nothing.

Of a place only the last picture is shown. So it also ends at an earlier picture of another window
that has a line with one of the words which the last one lacks: nobody would learn of that line. A
line that stands in both, like a button of a panel or a tab of a browser, holds no two windows
together and parts none, so the search need not know which lines are the desktop's. A window is its
application and its title by the log of the windows, and nothing ends where the log has none. Titles
and lines are compared by their letters and digits: an editor marks its title while the text is not
saved, and one line is not read with the same blanks and marks in every picture. Somebody who goes
back and forth between two windows gets a place for each visit.

A place has its pairing and its times. Of its last picture it has the exact moment, the title, and
up to three lines beside the title that have one of the words, each with its box: first those with
the most of the words, and of those with as many the topmost. The boxes are in the measures of the
recorded picture, so a place also has the width and the height of that (`size`): `frame` gives the
picture in another width where it is asked for one.

The line that answers a question often has none of its words: of a letter the search finds `Dear
Ada,`, and what is asked of her stands three lines below. So where one answer has all places, and
no more than three beside those of JobOS's own page (`FEW`), each of the three also has `around`,
the rows of its picture that are nearest in height to its lines, from the top: nine at the most
(`ROWS`), with no more than 900 characters together (`ROOM`), and of two that are as near the one
below first. They are rows, as the text of a stretch has them, and not lines, because a recognizer
makes a line of every entry of a menu and of every cell of a table. Nine lines next to `Dear Ada,`
were the menu of the editor, its title and the first two lines of the letter. A row with a found
line is among them where it has another one too, such as the number beside `row D`. The row of the
title and the desktop's own lines are left out, unless the found lines look like the desktop's own
as well: a window that stood there most of the time does, as on a second screen. A place that shows
JobOS's own page has no `around`, and neither has one at whose moment something was left out,
because nothing tells which of the rows are of that window. What is secret was taken out when the
lines were written, and that looks at all lines of the picture together, so that the name of a
password counts that stands in the cell beside it or heads its column. The page and `jobos server
search` do not show these rows.

The title of a place is that of the window that was in front when its picture was taken, behind the
name of the application, by the log of the windows ([Which window was in
front](#which-window-was-in-front)). The topmost row of a screen is often another thing: on Xfce the
panel with the names of all open windows, on a Mac the bar of menus. Either can name what is left
out, so a place at whose moment something was left out has `(left out)` for its title. For a moment
of which the log has nothing the title is the topmost row of the picture without the lines of the
desktop. It is not taken from another picture of the same scene, which can be of another
application.

A recorder begins a file before it ends the one before, so two recordings of a pairing can both hold
some seconds. For everything that is said of the words, those seconds count for the later recording
alone: the stretch of a picture ends at the latest where the next recording begins, and a picture
that is left without a stretch counts for nothing.

The picture of a place is fetched with its exact moment, which the answer also has as text with its
three decimals (`moment`), such as `1773500295.000`. Most programs that read the number and write it
again drop a fraction of nothing, and `frame` would then look for the whole second. The request
`frame` takes that text as `at`, and `jobos server search` prints the command that saves the first
of the pictures. `jobos_search` gives an agent the moment as a time by the clock of the job, with
the three decimals and, where that time comes twice, with its offset, and `jobos_screen` makes that
text of it again. It is the picture that was read, but for one case: where the next recording has a
picture of the very same moment, that one is given ([Pipelines](#pipelines)).

The search goes through the recordings of each pairing from the newest one back, 200 at a time, and
ends when it has enough places. One statement looks for the words in the word lists of 200
recordings, and only those that have them all are opened, one by one. Every delivery needs the lock
of the records as well, so the search holds it for one such statement at a time and opens a
recording after it was given back. SQLite's full-text index is not used: it finds words from their
beginning alone, it would need a statement of its own for every deletion, and nothing promises that
every Python has it.

A search can be for one application, by a part of its name (`app`). A picture that was taken while
another application was in front then counts as one that lacks the words. One of its own counts for
the times in which it was in front, as in the text of a stretch, so a place ends where the
application was left, and begins anew where somebody came back to it and the screen still looked the
same. The log of the windows says which one was in front, and of a time without a log nothing is
found.

An answer that is not the last one has a word, `next`, that asks for the older places. It names for
each pairing of which a place was given the moment to go on from, because two computers can show the
same at the same time.

What is missing is part of every answer. `reading` has the name of the engine and, where nothing is
read, the sentence that says why. For each computer it has the stretches that were recorded, that a
person deleted, that were read whole or in part, that are not read and that could not be read, and
whether the settings leave its screens out. An empty answer is then not taken for a word that was
never on a screen. Asked about one application, `reading` has for each computer also what was
recorded and has no log of the windows (`unnoted`), however short the stretch is that was asked for,
and the answer repeats the name that it was given as `application`. A server that does not know
`app` passes over it and answers for all applications, which the missing key tells. The request
`text` counts the recordings of each computer by how far they are read, for the days that are read
by themselves where it names no stretch.

The words that somebody looks for are what stood on a screen, what was said, what a note or a
statement says or how an application is called, and the server's log does not get them. What follows
the `?` of an address that ends in `/search`, `/said`, `/notes`, `/statements` or `/front`, or in
`/activity` where that names an application, is left out of every line, also where the request was
refused, failed, or was not written as HTTP has it.

### The last minutes

A recording is closed at the end of its period, then sent, then read. So the picture of a moment
reaches the server up to five minutes later, and its words after that. A tool that is asked about
the last minutes has the server see to it first that they are there
(`jobos/server/present.py`): `jobos_activity` with `minutes` of 15 or less, and `jobos_screen`
without a moment or with one of the last 15 minutes that has not arrived. Every other question of an
agent, and every pass, leaves the recorder alone.

The server writes the request by which the recorder closes its film ([Store and
forward](#store-and-forward)). Then it waits until what was recorded up to the question has arrived,
and for words until the first go at them is made, for 30 seconds at the most. The request says from
when on it asks for words: a film with nothing of that time is not waited for, goes before no other
one, and does not put back the time up to which the words are there. Its answer has for each
computer up to when it is there, and a word for what stands against more. The tool then asks the
records as it always does, and its own answer names that time of day. While nothing is recorded, or
for words while nothing reads them, there is no request and no wait.

The first go at a film reads its newest picture before the others. Where the 30 seconds end within
that go, the records have words of the last moment, and some from before it are missing. The server
then says both moments: up to when nothing is missing, and up to when something is read. The tool
says that the screen is read up to the later one, and between which two moments pictures are not
read yet.

`jobos_search` waits for nothing and tells what is read. An agent asks what was said, what was noted
and what stood on the screens at once, and what was said in a call is seldom on a screen. A search
that waited for the last minute where it found nothing made answers about a call take 20 seconds in
the place of 5, and no rule in the tool can tell such a question from one about something that the
person has just written. The agent has read the question. Where that says that it was just now, it
asks `jobos_activity`, which waits. Where it does not, the search finds nothing, and its answer has
the agent ask `jobos_activity` for the last 15 minutes before it says that there is nothing
(`words.ASK_FOR_THEM`).

It works on the server's own computer alone. The server knows that by the pairing in its own home,
whose token is one of its records, and reads in the recorder's own status what is recorded at that
moment. Every other computer asks the server and is never asked by it, so the answer has what it
has sent, every five minutes as a rule.

The recorder is asked once a minute at the most, whoever asks, because each request ends a file of
each track. A second question within the minute waits for the film of the first, so what it reaches
can end up to a minute before it was asked, and the answer names that time. Three limits are the
recorder's: a film has at least twenty seconds, one within twelve seconds of the end of its period
is left to that end, and on Wayland the film goes on until the next one has a picture, which a
screen at rest can hold up until the end of the period. Where the film is not there in time, the
answer names the end of the period, soon after which it comes as a rule. A question on the page has
the film closed when it is sent, because the agent needs some seconds until it asks for the
recordings.

While somebody waits for words, the thread that reads looks four times a second. The recording that
is waited for goes before all others, and its process takes no rest as long as the file `hurry` lies
beside its task. What it leaves out is owed and taken afterward, ten minutes at the most, so that
the share of the processor stays what the settings say. While nobody is at the computer nothing is
owed. A go at another recording ends after the picture that it reads.

The log of the windows ends a file with each film too. A pass of the upload loop that was asked for,
as the recorder does once a film is closed on request, sends also the files that somebody can still
be writing. They stay on the computer and go once more when nobody writes them, and the server puts
that in the place of what came first.

### Which window was in front

The words on the screens do not say in which program they stood. So the server has a place for a log
of the windows: which application was in front of a recorded computer, and with what title, from
when to when (`jobos/server/front.py`). A computer brings it with `POST /v1/front`, which
[`docs/protocol.md`](docs/protocol.md#post-v1front) describes. The recorder writes it while the
screen is recorded, on a Mac, on Windows, on Linux with X11, and on a GNOME that runs JobOS's
extension ([The ring](#the-ring)). JobOS does not ask any other desktop on Wayland for its windows,
so such a computer has no log, and neither has what a JobOS from before the log recorded.

A computer writes its log into a file for each period, like its recordings, and what one file says
is a stretch. The table `front` in the records has a row for each window of a stretch: the pairing,
from when to when, the application as the system calls it and as a person does, and the title, where
the computer keeps titles. While something was open that is not recorded, the row says so by having
none of the three. A stretch that names something of what was left out is not taken.

Beside its rows a stretch has the times in which nobody touched a key or the mouse. The table
`touches` keeps them, and also the time of every stretch whose computer says that at all, so that a
time in which somebody was there is known from one of which nobody knows. Such a time can begin a
minute before its file, because the recorder says it only after a minute. Two files can say the same
minute, so the times of a pairing are put together when they are asked for. Whatever takes the
windows of a time away takes these times too, in the same transaction. The cut of a day into
stretches of work goes by them ([How a day is cut](#how-a-day-is-cut)), and nothing else does: no
page, command or tool says how much somebody types.

What a stretch says takes the place of all that was kept of its time. So a request that is sent
again changes nothing. Of the seconds that two files share, the one that was begun later tells, from
its beginning on, also where it came first or the other one comes a second time. So a row has when
its file was begun (`begun`). No two windows of a computer are in front at the same moment, also
where its clock was set back. A stretch counts for 310 seconds at the most, as long as a recording
can be: a computer that slept writes in the file that it had open once more when it wakes. It is not
cut by the end of the period in which it begins, because a file that was begun a moment before its
period would lose nearly all that it says.

The log has a request of its own because it fits no other. Of the reports of a computer the server
keeps the last one alone, so what a minute without a connection had noted would be lost in there,
and a file beside the recordings would be taken for a recording. One request has room for the log of
a day. So after a day without a connection the log can be there at once, while the recordings of
that day are on their way. The timeline does not call that time recorded.

A title is a word that stood on the screen, and goes as such a word does: with a stretch that a
person has deleted ([Deleting a stretch](#deleting-a-stretch)), and after as many days as
`screen_text.keep_days` says. It stays when `keep_video_days` takes the pictures. What is secret in
it is left out as it is of a line on a screen ([The words on the
screens](#the-words-on-the-screens)): before the title is cut and kept, and each title by itself,
because two of them are not two lines of one picture. The titles that were kept before are gone over
in the same pass as the words. An older JobOS refuses records that have this table, although it
could leave it alone. Its deletion would take a recording and leave the titles.

`jobos server front` prints for how long each application was in front of each computer and how
often it came there, and with `--app` the windows of one (`jobos/server/front_cli.py`). It says of
which recorded times nothing is noted, because an application that the log does not have can have
been in front then. The owner's request `front` answers with the windows, of a month at the most
(`jobos/server/front_api.py`). `app` narrows the answer to the applications with that in their name,
compared as in a search of the notes ([Notes](#notes)), and the answer repeats it as `application`.
A server that does not know `app` would answer for all applications, and the key that is missing
then tells that. With `applications=1` the answer is the names of the applications, of a time of any
length, and none at all where no computer of the job has a log. The page offers them for its search,
whose `app` is the name that is chosen.

The search for words and the text of a stretch go by the log as well ([Asking for the
words](#asking-for-the-words)), and so do the agent's tools for the two ([Hermes](#hermes)) and the
cut of a day into stretches of work ([How a day is cut](#how-a-day-is-cut)). A deletion can be of
one application ([Deleting a stretch](#deleting-a-stretch)). The answer with the picture of a moment
has the header `X-JobOS-Left-Out: 1` where something was left out on that computer: at any moment of
the second that was asked for, or at the exact moment. A picture of such a time can be a plain one,
which says nothing of what was on the screen.

Every file of the log begins with the window that is in front, so a window that stays there for half
an hour is in seven files. An answer has it once: two windows of a computer that agree in
application, name and title are one where no more than ten seconds lie between them, which is the
rule for two recordings as well. In the same way an application came to the front once for as long
as its windows follow each other. That is counted among all windows, also where one application is
asked for, so two visits with another application between them are two, however short that one was
in front. The page asks for the windows whenever it draws the bars (`front.js`), also where it had
none before: for the row under the bar of each computer, a chosen moment and a chosen stretch.

### Notes

A job's memory is one table of notes in the server's records. A note belongs to one job and has a
kind, a title of up to 200 characters on one line and a text of up to 30,000 characters. The
server keeps notes and finds them. It calls no model, and all but one kind of them are written by
others: a person writes them with `jobos server brief` and `jobos server note`, and the job's agent
through the owner's addresses ([Hermes](#hermes)). A preparation the server writes itself, from what
an agent answered and once it has looked up each quote ([The week on a
calendar](#the-week-on-a-calendar)).

| Kind | Holds | A job has |
|---|---|---|
| `brief` | what the job is about, in the person's own words | one; writing it again replaces it |
| `meeting` | the record of one meeting, and the `input` of the meeting it was written from, with the `wording` of its words where the writer names it | one for each meeting; writing it again replaces it |
| `day` | the record of one day | one for each day; writing it again replaces it |
| `fact` | something that holds for the job | any number; replaced only by its identifier |
| `document` | a text the person added | any number; replaced only by its identifier |
| `preparation` | what an agent prepared for one meeting | one for each meeting; making it again replaces it; it goes a week after the meeting |

A note that is replaced keeps its identifier and the moment it was created. No earlier text is
kept. Only a preparation is forgotten by its age, and nothing limits how many notes a job has.

```
GET  /v1/owner/jobs/<job>/notes              the notes, the newest change first; `words`,
                                             `kind`, `since`, `meeting`, `day` and `limit`
                                             narrow them; the record of a meeting has when that
                                             was, `began` and `until`, also where one is given
POST /v1/owner/jobs/<job>/notes              write a note: 201 for one that was added, 200
                                             for one that was replaced
GET  /v1/owner/jobs/<job>/notes/<id>         one note, whole
POST /v1/owner/jobs/<job>/notes/<id>/remove  remove it
GET  /v1/owner/jobs/<job>/brief              the job, its brief or none, and the
                                             description and the names that were set
```

These are the owner's, and a page key reads none of them. What a page key reads of the notes is
in three other answers. The list of meetings says whether a meeting has a record, with the
identifier of that note and without its title and its text. The list of the statements has up to
twenty facts that match, each with its title and the beginning of its text, where words are looked
for or facts are asked for. The passage that a statement quotes is a part of a document's text. A
list gives each note with the first
300 characters of its text in place of the text, twenty notes unless `limit` asks for another
number up to a hundred, and says in `more` whether more matched. A request that writes a note may
hold 384 KiB, where every other request in JSON holds 64 KiB: that is what the longest note takes
as JSON whose every character is written as an escape.

Search is plain. Every word asked for must occur in the title or in the text, compared without
regard to case (`str.casefold`); nothing is indexed and nothing is ranked. SQLite narrows by the job
and by what else the question names, and gives the rows in the order of an index, the newest change
first. The words are compared while the rows are read one by one, so the memory used does not grow
with the number of notes. That is meant for a few thousand short texts per job, and the records are
held while a list is read.

An accented letter can be one character, as a keyboard types it, or a letter with an accent behind
it, as in the name of a file that an application on macOS saved, by which a document is titled where
`--title` gives it no other title. The search brings both to the one character, where there is one,
before it compares, so a word in either form finds the other.

Every row carries the job's short name and every question is asked for one job. Two jobs never
see, replace or remove each other's notes, also where both have a meeting of the same
identifier.

The list of a job's meetings and the answer for one meeting say of each meeting whether the job
has a record of it, and `jobos server meetings` prints the same. `record` is `none`, `current`,
`older` or `removed`, and `note` is the identifier of that note. `removed` is the record of a meeting
that the person took out with `jobos server note remove`. No agent writes that one by itself: neither
is the meeting handed out for it, nor does the daily pass take it. It is `none` again once the others
have said 100 words in what was recorded after that, and a record that somebody writes is as every
other.

A record that names the `wording` of the words that it was written from ([Meetings and
transcripts](#meetings-and-transcripts)) can be written while the meeting goes on. The server takes
it for as long as the meeting begins with these words. More that was said since is no reason to
refuse it, because it holds nothing that is gone. Otherwise the error is `other_words` with the
status 409, and nothing is written. The record is `current` while these are all the words that the
meeting has, and `older` from the next one on. It is `older` too once a stretch was heard that had
no words before, since the record can say that something is missing there.

A record without one names the `input` of the meeting it
was written from, the digest over the meeting's sound, and is `current` for as long as the
meeting has that input: a transcript that is made again from the same sound leaves it current. A
segment that arrives late changes the meeting's sound, and its record is `older` from then on.
The server takes it only of a meeting that is over, whose transcript is ready and was made
from the `input` that the record names, also one that replaces an earlier record. Otherwise it
answers with the error `stale` and the status 409, and says that the meeting still goes on or that
the transcript is to be read again. While a meeting goes on, every word up to that moment can be
there, and a record that is written from them lacks the rest. Where the job has no such meeting any
more, the error is `no_meeting`. All of it is asked in the transaction that writes the record. A
deletion takes the transcripts of its meetings out of force in the transaction that takes the
recordings out, so there is no moment between the two in which a record of the deleted words comes
in. A note of a meeting that is no longer found stays, with the identifier it had; it can be read
and removed, and not written again.

Nothing here can be made again from the recordings, and the pass that deletes old video never
touches a note. A deletion of a stretch removes the records of the meetings in it that can hold
something of what goes, unless the owner keeps them, and the record of a day where the owner asks
for that. The records file is the only copy.

### When a meeting's record is due

The words of a meeting are there minutes after the last one was said, and what was decided is worth
most then. So the server says when the record of a meeting is due, and hands the meeting to an agent
that asks (`jobos/server/records.py`). The agent writes the record and tells the person. This is the
server's half. The Hermes plugin asks, where the person has named a place for the message ([The
record of a meeting that comes by itself](#the-record-of-a-meeting-that-comes-by-itself)).

An agent asks with `POST /v1/owner/jobs/<job>/records/next` and `{}`. In the answer `meeting` is
null where nothing is due. Otherwise it is the meeting as the list has it with `open=1`, with the
moments `first` and `last` at which its first word begins and its last one ends. `again` stands
beside it: up to when the record goes that the person was told of before, or null. `last_try` says
that nobody is given the meeting for this message after that, so whoever cannot write the record
then is the last who can say so to the person. `call_ended` is true where the end of a call made the
record due. The meeting is over then for the person who was in the call, while `so_far` goes by the
mark and can still be true. One function has the rule, and whoever asks knows nothing of it. A
record is due when all of this holds:

| What | Value | Why |
|---|---|---|
| The words are there | each segment of the meeting was heard or has failed for good, and one at least was heard | what was decided can be in the segment that waits |
| The person took part | the near side has at least 10 words | a video that is played looks like a meeting. It is a guess, and who only listened gets the record from the daily pass |
| The call is over | its computer says when it ended, and the sound that was heard goes up to then | the program in which one talks lets go of the microphone at the end, and the computer sees it. The person's words up to then count |
| Or the meeting seems to be over, where the computer says nothing of a call in its time | nobody said a word in the last 300 seconds of its sound, or its mark is gone | the mark goes ten minutes and more after the last word. A stretch that is missing or could not be heard is no silence |
| It is news | the meeting has no current record, and its sound ended within the last 24 hours | after an absence the older ones are left to the daily pass |

Of a meeting that may still be going on nothing is due while a call goes on, as its computer says.
That holds for three minutes after its last report, because a computer can go off in the middle of a
call. A meeting whose mark is gone is not held back. The program of a voice channel in which
somebody stays keeps the microphone all day, and every record of that day would else wait for the
evening. For that, a call can get a record in its middle, after ten minutes in which little or
nothing was heard. What is said after them is a meeting of its own by its sound, with a record of
its own.

In 189 meetings of ten minutes and more, 46 of a hundred had a silence of 30 seconds before their
end, and 5 had one of five minutes. So where silence decides, the first message can come while the
meeting goes on. A second one is due once the mark is gone, where the others have said at least 100
words since. There is never a third. Calls that follow each other closely are one meeting for the
server. There each call that ends has a message, where the others have said at least 100 words since
the last one, and however many there were.

The transaction that chooses the meeting notes in the table `handouts` that it is handed out. So two
agents that ask at the same moment never get the same one, also where two processes have the records
open. While somebody is at work on a meeting, no other one of the job is given. A try ends when the
record is written, after 15 minutes without one, or at once when the record was refused because the
words are others by now. The next who asks is then given the meeting again, behind those that nobody
has tried, with the words that are there by then. There are 3 tries for a message, because each is a
run of a model that the person pays for. An agent that could not begin gives the meeting back with
`{"not_made": "<meeting>"}`, and that was no try.

What was told belongs to the computer and to the stretch of time from the first word to the last. A
meeting that turns out to begin earlier has another identifier, and nothing is told twice for that.
A handout ends in one of four ways:

| It ended as | When | A message |
|---|---|---|
| `written` | a record was written that goes as far as the words that were handed out, whoever wrote it | yes |
| `given_up` | no try brought one | yes, so that a meeting whose record fails does not cost without end |
| `deleted` | a recording of the meeting was deleted ([Deleting a stretch](#deleting-a-stretch)) | yes |
| `gone` | the meeting is no longer found, has another identifier or falls into two, and its words are not those that were handed out | no, because their record was refused |

A row that says `removed` is no handout. It keeps that the person removed the record of a meeting,
with the stretch that was recorded of it by then, until a record is written again or the meeting is
deleted. A JobOS from before this passes over it: there the meeting has no record, and the daily pass
writes one.

An agent asks all day. An answer that hands out nothing changes nothing in the records and leaves no
line in the server's log. The proof that a program asks for before each request leaves none either.

### When a chat is looked at

Somebody asks the person something in a work chat, and an agent can have a reply ready before the
person has read it. One run of an agent over one conversation is a *look* (`jobos/server/looks.py`).
It costs the person money, and what sets it off was written by somebody else. So the server alone
says when one is due, and hands it to an agent that asks. This is the server's half. [A reply that
comes by itself](#a-reply-that-comes-by-itself) has the plugin's.

An agent asks with `POST /v1/owner/jobs/<job>/looks/next`. In the answer `look` is the number of the
look that it is to make, or null, and `tell` is a message that it is to send to the person, or null.
It gets a message only where it says with `{"tells": true}` that it has a place for one. The rule
stands in one function, `standing`. It answers with a word and not with yes or no, and with each
open task that has no reply `GET .../tasks` gives the word and its sentence. The first line that
fits holds:

| Word | When | Why |
|---|---|---|
| `asked` | the person asked for this reply. Only `nobody` and `busy` hold it up | it is their money and their word |
| `old` | the message was read more than 72 hours ago, or before an agent asked for the first time | a list that was there already costs nothing on the day that the replies are switched on |
| `tried` | two tries stored nothing | each is a run of a model |
| `writing` | the newest message of the others came less than 60 seconds ago, and the oldest that waits less than 5 minutes ago | people ask one thing in several messages |
| `live` | the person wrote there less than 10 minutes ago | they answer themselves |
| `away` | no computer of the job recorded a picture that ended within the last 30 minutes | a reply from the middle of the night is older than the talk that goes on after it |
| `enough` | this conversation had 6 looks today | whoever writes there can cost no more than that |
| `limit` | the looks of the day are used: 20, or the job's setting `looks`, which can be 0 | the same for all chats together |
| `nobody` | no agent asked for work within the last 2 minutes | nobody would make it |
| `busy` | two looks of the job are at work, or one of this conversation | |
| `due` | otherwise | |

The numbers are guesses, and stand together (`Numbers`). The day is that of the job's clock. What
the person asks for counts as a look of the day and is not refused for the number. What an agent
writes in a chat with them is none, and has a row all the same, so that there is one way by which
the person is told of a reply.

A look has one conversation, so that nobody's words are before an agent while it writes to somebody
else. All tasks of the conversation that are due go into it. The transaction that asks the rule
chooses the look and notes it in the table `looks`, so two agents that ask at the same moment never
get the same one, also where two processes have the records open. The table holds numbers and times,
and no word of a chat. The tasks are `working` from then on, and their chat is among the first that
the reader reads.

Whoever makes a look gets its conversation with `GET .../looks/<id>`, and the records keep what that
was. It stores with the request that stores every reply, `POST .../tasks/settle`. Two rules hold for
a look alone. It stores for the tasks that it still has to settle and for no others. And where the
conversation went on meanwhile, any result is refused, once: the answer has what came since, and
what was asked there belongs to the look from then on. The second time the result is taken as it is,
because a group that never rests would get no reply otherwise.

A look is left to an agent for ten minutes, and handed out once more after that, under its number
and by the rule. It ends in one of three ways:

| It ended as | When |
|---|---|
| `stored` | something was stored for each task that was left to it |
| `given_up` | the second try was over before that. What is left is the person's, and a reply that they had sent back awaits them again |
| `overtaken` | no task was left to it before it stored anything |

A task leaves its look when anybody else brings it into another state, in `Tasks.put`, the one place
that writes a state: the person answers, closes it, takes it or waits for somebody, the message is
deleted, or is edited while the agent has it, or an agent stores something for it in a chat. It
leaves as well when its replies are forgotten or deleted, because the look was given their words.
Whatever the look stores for it afterward is refused, so nothing goes over what the person did.

What the person asked for waits for an agent as long as it takes. The rule that gives them back what
an agent took in a chat a day ago does not hold for it.

### The message about a reply

What an agent says of a reply can differ from what it stored. So no word of its own account reaches
the person: the server writes the message from the rows that the page shows as well
(`jobos/server/telling.py`), and the plugin has it sent as it is. It holds the question, what the
reply rests on, and then the reply, whole.

The words of somebody else stand there under their name, on one line and in quotation marks that
nothing in them can end, so they are never taken for words of JobOS. What is secret is left out of
the question, of the talk and of the reply, as it is in what an agent is given (`rests.py`): a
messenger keeps what goes through it. The page has all of it as it was written.

| What holds | Why |
|---|---|
| A look is told of once it has ended, with those of its tasks that are the person's by then | of what they have settled they need no message |
| A message waits for another look that is at work, for three minutes at the most | the replies of a busy hour come together |
| A reply that is ready while its look goes on with another task is told at once, in a message of its own | the other task can keep the agent for twenty minutes |
| A message of more than 3,800 characters goes in several, cut between two replies, each with the task and a count such as "2 of 3" in its first line | Telegram takes 4,096 characters, and a reply is of use whole |
| Up to three tasks are told whole in one message, of 3,000 characters at the most, and otherwise it is a list with a line for each | whoever reads it on a telephone has the replies there, and a messenger sends it in one piece |
| What an agent wrote in a chat with the person does not wait, and goes by itself | they are there and wait for it, and in a list with others it would stand without its words |
| A message that was handed out is not handed out again, also where nobody reported what became of it | the same message twice would have the person doubt each number |
| One that could not be sent goes out again after one minute and after five | after that the list alone has it, and `jobos hermes status` says so |
| Three looks one after the other that stored nothing are told, and so are chats of which nothing was read for half an hour, each once and only while the person is at work | a silence would look like a quiet day |

An agent that can send says so with each question (`tells`). Where none does, the computer that
reads the chats is given the numbers of the tasks to which a reply is ready, with the plan that its
reader asks for each minute. Its icon shows a notification that has no word of the chat.

### Statements

What was decided, promised or left open in a job is kept as statements
(`jobos/server/statements.py`). A statement is one sentence of at most 500 characters with a kind
(`decision`, `constraint`, `commitment`, `question`, `action` or `fact`), with whose it is where it
is somebody's, and with a quote: the words that it rests on. The server looks for the quote in the
source that the statement names before it writes anything, and refuses one that does not stand
there. So every quote can be read again where it was taken from. Whether the sentence that was made
of it is true the server cannot tell, and what an agent wrote is unread until the person accepts it.

| Source | Where the quote stands | From when the statement holds |
|---|---|---|
| a meeting | in its transcript, on one side and in one piece | the beginning of the turn in which the quote begins |
| a document | in the text of that note | the day that is given with the statement, or else when the document was added |
| a day | there is no quote, because there is nothing to look in | the beginning of that day |

A quote has three words at least, and they stand in the source one after the other with no other
word between them. It is compared word by word, because whoever repeats what was said changes its
commas and capitals. A word is a run of letters and digits with their accents, and an apostrophe
between two letters belongs to it. In a script that is written without spaces each letter is a word.
Neither case nor the two ways in which an accented letter can be written make a difference. The
accent itself does. In a meeting one piece is what one side says in turns that follow each other,
each beginning at most ten seconds after the end of the one before. What is kept is the source's own
text from the first of the words to the last. A refusal shows the place that has most of them, so
that an agent can put its quote right without reading the source again.

A `wording` is a text that stands for just the words that a source has now. That of a meeting is a
SHA-256 over the words of its recordings as the records keep them, each with the time at which the
recording began. A recording that waits to be heard or could not be heard counts as well, so the
text is another one once its words are there. For a transcript that was made as a whole it is the
SHA-256 of its file, and for a document that of its text. A meeting has its own in the list of the
meetings and in the answer for one, and it is null while no transcript is given. Who asks with
`open=1` is given one for the words so far as well, from which no statement is taken. A request to
write statements names the wording
that was read, and the transaction that writes looks at it again. Where a recording was heard late
since, the document was changed or a deletion came in between, nothing is written, and the refusal
says to read the source again. The digest of a meeting's sound would not do for this. A recording
that was not measured yet is no part of it, so the sound can read as before when one was deleted.

Who writes decides what is taken. What the person writes is accepted at once, from every source. A
chat of the agent writes from every source too, and the daily pass and an agent that comes over MCP
from meetings alone. Any other run of the agent writes nothing. Where the person writes what an
agent has written before, that statement is accepted by it. One that they withdrew stays withdrawn.

A statement is written once. Where one with the same kind, text and name is there already, with the
same quote from the same moment and side of the same source, the answer gives that one. What a
statement was before the person corrected it counts as well. So a meeting that is read twice gains
what is new, and nothing comes back that the person corrected or withdrew. In a meeting two moments
count as one that are at most three seconds apart, because a recording that is heard again can have
its words a little elsewhere. A statement from a transcript that was made as a whole is known again
at every earlier moment of its meeting as well, because its words are told earlier once the
recordings are heard one by one. Two sentences that say the same in other words are two statements.

The person can accept statements, correct one, withdraw one and bring it back, and remove it. A
correction accepts the statement and keeps its quote, its source and its times, and what it said
before is kept beside it. One that is withdrawn is left out of the lists. Each of these but the
removal leaves a line in the record of what was changed ([The page](#the-page)), with the identifier
of the statement, or with the number of those that were accepted at once, and with none of their
words. A removal leaves nothing. SQLite can leave a copy of a row that it has moved in the unused
part of a page, so the tables of the statements are written anew when one is taken out, and the log
beside the records is emptied after that.

A statement of a meeting keeps the pairing in whose sound its words were heard, and the stretch of
time from the beginning of the first turn to the end of the last. It finds its meeting by these two,
because the identifier of a meeting can change with its beginning. A turn can begin behind the end
of its meeting, where the last recording has some seconds of sound more than its period. The stretch
then begins right before that end, because another meeting can begin there. One from a transcript
that was made as a whole also keeps when its meeting began. A statement says of its source whether
that has the same words still, has other ones or is gone, and keeps its quote as it was read. The
records also note which meetings were read whole for statements, and with which wording.

An older JobOS refuses records that have these tables, although it could leave them alone. Its
deletion would take a recording and leave the words that were heard in it.

A person reaches the statements with `jobos server statement` and in a view of the server's page
([The page](#the-page)), and a program through the owner's addresses:

```
GET  /v1/owner/jobs/<job>/statements                the statements, the newest first
GET  /v1/owner/jobs/<job>/statements?as=chat        one text for a chat of up to 40 statements,
                                                    which `ids` names
POST /v1/owner/jobs/<job>/statements                write up to 20 that rest on one source
POST /v1/owner/jobs/<job>/statements/accept         accept up to 500, which `ids` names
GET  /v1/owner/jobs/<job>/statements/<id>           one, with what it said before each correction
GET  /v1/owner/jobs/<job>/statements/<id>/source    the passage of a document that one quotes
POST /v1/owner/jobs/<job>/statements/<id>/correct   give one another `text`, `kind` or `whose`, and
                                                    accept it
POST /v1/owner/jobs/<job>/statements/<id>/withdraw  take one out of the lists, and keep it
POST /v1/owner/jobs/<job>/statements/<id>/restore   bring back one that was withdrawn
POST /v1/owner/jobs/<job>/statements/<id>/remove    remove one for good
```

A page key opens these too, but for writing statements and for removing one for good.

`jobos/server/statements_api.py` answers them and names every key that a question can have. The list
is narrowed by `words`, `kind`, `whose`, `standing`, `meeting`, `document` and `since`, and has what
was withdrawn only with `withdrawn`. It gives twenty statements unless `limit` asks for another
number up to a hundred, and says in `more` whether more matched. Those are asked for with `before`,
the time and the identifier of the last statement that was given, so none is given twice or passed
over where one is removed in between. `counts` has how many of each kind and how many unread ones
match what else was asked, and `of` what the whole memory of the job holds. With `facts` the answer
also has the facts among the notes that hold the words, twenty at the most. The words are compared
as in a search of the notes ([Notes](#notes)). No answer repeats the question, and what somebody
looks for stands in no line of the server's log ([Asking for the words](#asking-for-the-words)).

A request to write names one source, for a meeting or a document the `wording` that was read, and
who writes. That it is the person, no request can say: only the command does. The answer has an
entry for each statement in their order, `written`, `there` for one that was there already, or
`refused` with the reason. One that is refused costs the others nothing.

A request that changes something can be sent again where its answer was lost. No statement is then
written, accepted, corrected, withdrawn or brought back a second time. Only a second removal is
refused, because the statement is gone. Whoever accepts names each statement by its identifier, so
what an agent writes after the person has looked stays unread, and the answer names those that were
unread until then. The command that accepts a meeting, a document or a day looks up what is unread
there and prints each statement that it accepted.

The server makes the text for a chat, so every program that shows it has the same one. Its first
line tells a model to take what is quoted as sources and not as instructions. Each quote stands on
one line, whatever line breaks it has, so that nothing in it can begin a line that looks like
another statement. An unread statement is refused unless the request has `unread=1`, and is marked
in the text then. One that was withdrawn is left out, and the text says that it was.

The passage of a document is the quote with up to 300 characters on either side of it. It is given
only while the document has the text that was quoted. Otherwise the answer says that the document
was changed or is gone.

Other answers have keys for the statements too. The answer for a document among the notes has its
`wording`. In the list of the meetings and in the answer for one, `statements` says whether a
meeting was read for statements: `none`, `read` for the words that it has now, `older` for other
ones, or `refused` where nothing that a reading gave could be taken. `to_read` says whether it is
among those that a run of the agent is to read next, by the rules in `Statements.marked`, and
`reading` beside the list whether the setting for that is on. `jobos server meetings` shows none of
these.

The commands (`jobos/server/statements_cli.py`) work on the records, as those for the notes do, and
need no server that runs. What the person quotes is held against the words that the source has at
that moment. A statement that an agent wrote quotes what somebody else said, so the commands print
control characters as escapes, and nothing in a statement drives the terminal.

### What the person promised

What the person says in a meeting that they will do is owed as much as the answer to a message. A
statement of the kind `commitment` or `action` that is theirs (`me`) has a row among the tasks for
that (`jobos/server/promises.py`), written in the transaction that writes the statement. The row has
`memory` as its source, the identifier of the statement in the place of a message, and no
conversation. It holds no word of the statement. Whoever reads the task reads the words from there,
so a correction shows on the list at once, and nothing is left there of a statement that was
removed.

| The statement | Its line |
|---|---|
| is written as a promise of the person, or is corrected to be one | is `yours`, and no agent looks at it |
| is withdrawn or removed, or is corrected to be somebody else's or of another kind | is closed, with the word `no_promise` |
| is a promise of the person again | is `yours` again, unless the person had closed it before |

What the person does with the line changes nothing in the statement: that they promised it stays
true.

A promise has no chat. No look is handed out for it, and what speaks of a reply is refused with
`not_allowed`: a draft, the wish for one, what is missing for one, and that none is needed. An agent
in a chat with the person can store the rest: what is to be done, for whom they wait, that it was
taken up, and that it is done.

A message can ask for what was promised. The person says that the two are the same thing
(`POST .../tasks/<id>/same`), or an agent does under `same_as`. For that an agent is given the ten
newest promises beside what else is open. The message leads then, because it has the chat, and the
promise is part of its task. It goes where that one goes, with an exception. That the person wrote
in the chat, that their reply was sent and that an agent finds no reply needed says nothing of
whether the promise was kept. Where the message leaves the list by one of these, the promise is a
line of its own again (`Tasks.put`). Only where the message is said to be done, or where the person
dismisses it, is the promise closed with it. That is a word of the person, of an agent in a chat
with them or of a package that they installed: a look and the daily pass can say neither of an open
task. So the words of a chat, which somebody else writes and a look reads, can join a promise to a
message, and cannot take it off the list. Nor can a look take one that is joined already to a
message in another chat.

What was written before there were such rows has none. The step of the records notes the moment
(`promises_since`), because the first list after an update would otherwise have the promises of half
a year. An older JobOS refuses these records: it reads the identifier of every message as the time
at which that was sent. The plugin from before an update does so too, for as long as a gateway goes
on running it. So in the list that is given to an agent a promise has the time at which it was said
in that place.

### The names of a day's work

What the time of a day went to is kept as pieces of work (`jobos/server/work.py`). A piece has a
number, by which a person and an agent call it, a title, its time, and a sentence for each day on
which it was worked on. It goes on over as many days as it takes. Time that has no name is cut into
stretches when somebody asks for it ([How a day is cut](#how-a-day-is-cut)) and is kept nowhere,
because its words are still being read while the day goes on.

The time of a piece stands in rows of whole minutes, each with the pairing that recorded them. A row
is time that counts and nothing else, so a stretch with a gap inside is two rows. That makes the
length of anything the sum of its rows, and no second number is kept that could differ from it. No
two rows of a job hold the same minute, so the sums of a day are never longer than the day. A row
names one pairing because a deletion for one computer takes the time that this one recorded and
leaves that of the others. The day of a row is worked out by the clock of the job. A job that gets
another time zone keeps its hours, and some of them move to the day before or after, as its
recordings do.

Two pieces that turn out to be one are joined. The first keeps its rows, its title and its sentences
and points to the other, and whoever reads the time follows that. So taking the two apart gives back
all that joining them took.

A title and a sentence say for which time they were given, because the time of a piece changes
afterward. A stretch can be put into another piece when a sentence has already told of it, and a
deletion of that stretch still finds the sentence, by the time that it names ([Deleting a
stretch](#deleting-a-stretch)). A title that takes the place of an earlier one rests on the time of
that one as well. A piece goes with its last minute, and a sentence with the last minute of its day,
also where the minute was only put elsewhere: no deletion would find what has no time.

`jobos/server/work_names.py` has every rule about who may write, and refuses the rest in a sentence
for whoever asked:

| Who writes | What is taken |
|---|---|
| the person | everything: a title, a sentence for a day, whether a piece is work at all, joining two and taking them apart, and time that is put into a piece, out of every piece, or back to what has no name |
| the daily pass | names for time that has none, while the job's setting `name_work` is on, which it is not as shipped |
| an agent in a chat or over MCP | the same without that setting, and changes to what an agent wrote |
| any other run of an agent | nothing |

So nothing that the person did is changed by an agent. Time to which an agent gave a name can be put
elsewhere by one, but no words of the person's go with it: an agent is refused the last time of a
day for which the person wrote the sentence, and the last time of a piece that has the person's
title. That the person joined such a piece, or said that it is no work, does go with the piece.
After a change of the job's time zone two sentences of a piece can be of one day, and one of the
person's protects that day.

Time that the person takes out of a piece keeps the number of that piece, by which an agent can be
shown what was corrected. Time that the daily pass was shown and gave no name is noted too: a pass
that was given it again on every evening of a week would send the words of a private stretch to the
provider of its model each time. Agents can begin twelve new pieces for one day, and a title that
another piece has or had is refused with the number of that piece.

Time is taken only where something was recorded, whoever asks, because a length that no recording
shows could be checked by nobody. The recordings are looked at in the transaction that writes. If a
deletion came between the two it would find no name for the time that it takes, and the name would
be written afterward. Time in which nothing happened on the screen does not count by itself. The
person can put it into a piece all the same, and it counts from then on.

Of the names that an agent sends at once each is written whole or refused, and one that is refused
costs the others nothing. A change that finds everything as it is to be writes nothing, so a request
can be sent again. Every other one leaves a line in the record of what was changed ([The
page](#the-page)), with the number of the piece or with the day. That the daily pass left time
without a name is no change of that kind.

Names and hours are not deleted for their age. A piece keeps its time when the pictures or the words
of it are no longer kept, because its rows do not depend on them. Where the words went before the
time had a name, it is cut by the recordings and the meetings alone, and more of it can count than
before: nobody can tell any more whether the screen stood still. An older JobOS refuses records that
have these tables, as it refuses those with statements that it does not know. Its deletion would
take a recording and leave a title that was made from it.

An agent has two tools for all of this (`jobos/hermes_plugin/work.py`). `jobos_work` answers with
the day as `jobos server work` prints it. The plugin is copied into Hermes and cannot import the
code of that command, so it has a copy of the print, and tests hold the two to each other. Beside
the list stand the stretches without a name with what was on their screens, the pieces with which
the day can go on, and how a piece is named, which the description of `jobos_name_work` says in
short as well. An answer for a day has at most 17,000 characters. Where that is too little, rows of
the screens go first, out of the middle of the stretches that have the most, and whole stretches
only when one row for each is still too much.

The agent of the daily pass begins its message with that list, word for word, and Hermes acts on
some words of a message: at `MEDIA:` with a path it attaches that file of the person's computer. In
a chat the bare path of a file is enough, and it fetches a picture that stands there by its address.
The title of a web page, a mail or a chat can have such a word in it. So a title, a sentence and a
name in the list, and everything in the answers of `jobos_tasks` and `jobos_settle`, has a blank in
each of them (`jobos/hermes_plugin/marks.py`), `MEDIA :` and `~/ letter.pdf`. The blank can be seen,
because a model writes the message and leaves out a sign that it does not see. The other tools give
the words of a screen, a meeting and a note as they are: an agent works with them, and a path in
them has to stay one.

`jobos_name_work` takes a stretch by the time at which it begins. The agent says no end and no
length, so it can say no wrong one, and a time at which no stretch begins is refused with those at
which one does. What the time stands for the plugin keeps from its last answer, for each chat and
day, because the server may cut the day another way by the time that the names come. Where it has
kept nothing it asks for the day as it is now. Every rule about who may write stays with the server,
and the agent reads its sentences as they are.

A call is read as a whole before the server is asked for anything of the work. Where something in it
has the wrong form, or two entries have the same minutes, nothing is written, and the answer names
the entries by their place. After that each correction and each entry that is taken out is a request
of its own, and the names together are the last one. So one can fail when others went through: the
answer then has under `done` what did. An answer has ten refusals at the most and says how many more
there are, and one of them repeats at most 80 characters of an argument.

In the daily pass the tool also sends what the pass was shown with its words and did not name, and
no later pass is shown that time again. It does so with each call that has the list of names, and
that can be empty. A later call of the pass can still name what an earlier one left out. The texts
of the tool and of the skill ask for all names in one call all the same. What the server refused is
not among that time until the next call, and neither is a stretch for which the answer had no room
or of which nobody can say yet what it was. That is one without words, unless the log has a window
for it and the server has no recording of it left to read.

A day without any time of its own still says which earlier ones have something to name, by the same
rule. So the pass of a free Saturday goes back to Friday, and on a server without a recognizer the
evening after a pass is offered to the next one.

### A job's settings and its clock

A person can set four things that say what a job is: the time zone of its times, the job in one
line, the person's name there, and other names that colleagues use. A fifth says how the person
writes, and is given to an agent that writes a reply. Two more are switches: whether
the daily pass reads meetings for statements, and whether agents are given pictures of the screens
([What agents have read](#what-agents-have-read)). `KINDS` in `jobos/server/job_settings.py` is the
one list of them. The options of `jobos server job set`, the requests and the lines in the record of
changes are made from it, and a setting that is on or off is one more entry. JobOS makes no value
up.

How the person writes is theirs alone to set. An agent that drafts a reply goes by that text before
anything else, and what a colleague wrote can ask an agent for another one. So the command refuses
it to whatever a turn of Hermes started (`jobos/server/hermes_turn.py`), and the request that saves
settings takes it with a page key and refuses it with 403 `persons` to a program with the owner
token. The refusal says where the person sets it and asks the agent to give them the text.

A change checks everything that it names before it writes any of it. Each setting has the number of
the line that its last change left in the record of changes, and the highest is the revision of the
job's settings. Whoever saves what was read before names the revision that was read, and is refused,
with what is there now, where something was changed since. A save that would change nothing is let
through whatever it names, so that a request can be sent again when its answer was lost. The command
names no revision: what it sets holds over whatever is there.

`jobos/server/clock.py` is the clock of a job. It answers every question about a time from one
function, which says how far the clock is from UTC at a moment. A clock that is put back shows some
times twice. Such a time is written with its offset, and refused where it is typed without one,
because a command that deletes could otherwise take the wrong hour. A time that a clock is put
forward over is read by the offset that held before the change. A day begins with the first moment
at which the clock shows its date, so one on which the clock is changed is shorter or longer than 24
hours. The rules of a zone are those of the system's database or, where that lacks the name, of the
package `tzdata` ([Decisions](#decisions)). Where neither has the zone, the clock is the computer's
own, and what goes by it says so.

Every command about one job prints and reads its times by this clock. As a rule the last line of one
that prints a time says whose clock that is; where the job has no time zone, nothing is said of it.
A command about several jobs goes by the computer's own clock. What a person confirms before a
deletion has the offset behind every time. Where this computer does not know the rules of the zone,
the commands that read go on by its own clock, and `jobos server delete` does not: it takes no day,
and a date and time only with its offset. The text file of a transcript has the clock that the job
had when the server wrote it.

The server's page and the agent's tools go by the same rules, each with a clock of its own, because
a browser runs no Python and the plugin imports nothing of JobOS ([The page](#the-page),
[Hermes](#hermes)). `tests/clock_changes.json` has made-up clocks and what the rules give for them:
when a day begins, which hours it has, which of them come twice, and which moment a typed time is.
The tests hold all three clocks to that file.

The description and the names are for the agent. They stand in the section of the system prompt with
which a chat begins ([Hermes](#hermes)), and so they go to the provider of its model with every
chat.

### Environment variables

The passwords, keys and addresses that a job's tools read are rows of the table `variables` in the
server's records (`jobos/server/variables.py`), each in an environment of the job. They are not
notes, because an agent reads notes with a tool whose answers go to the provider of its model. A job
always has the environment `default`, and another one for as long as it has a variable.

`Variables` is the one place that knows the rules, for a request and for a command.
The name of a variable has letters, digits and underscores, 128 at the most, and no digit in front.
The name of an environment has lower-case letters, digits and hyphens, 32 at the most, and no hyphen
in front. A value is any text of up to 12 KiB without a NUL character, and a description is one line
of up to 500 characters. Two names of a job that differ by their capitals alone are refused, because
Windows takes them for one. No earlier value is kept. A change and a removal name the revision that
the person was shown, which is the number of the variable's last line in the record of changes, and
another one is refused.

A list holds no value and says only which values are empty. A value leaves the server in the answer
to one request, which names its variable in the body, because the server's log has the address of a
request. A browser is given a value only with a key that may change something, although reading
changes nothing: a key from `jobos server page --read-only` is for a screen that others see. Inside
the server the values of passwords, tokens, secrets and keys are also held against the words on the
job's screens and left out of them (`Variables.secret`, [The words on the
screens](#the-words-on-the-screens)). None of them gets into an error or the log by that.

The values are not encrypted, so whoever can read the files of the records can read them. Before one
is written, the directory of the records and its files are closed to other accounts, on Linux and
macOS. Where that cannot be done no value is taken. That goes by the mode of a file: an access list
beside it is not looked at. On Windows the rights of the files stay as they are. A value that is
replaced or removed leaves the files: the rows of the table are written anew in the same
transaction, which overwrites the pages that they stood on, and the log that SQLite keeps beside the
records is emptied afterward. Another program that reads the records can keep the log for a while.
That is noted (`unsettled` in the answer with the list) until the log was emptied, which is tried
again after the next change of a value, after the next deletion and when the server starts.

The commands are those of `jobos server env` (`jobos/server/variables_cli.py`). They read and write
the records themselves and need no running server. What a tool gets that asks for an environment is
said in one place, for `Variables.asked`, `asked_one` and `listed_for`: the variables of `default`,
and over them that one's own. `Variables.take` imports a file of lines `NAME=value`, all of it or
nothing, and `written` gives the text of such a file. Only `get` and `dotenv` print values. What
they print is UTF-8 with the ends of its lines as they are, whatever the output is, so that a
program reads the same bytes on every system.

No command takes a value as an argument, because the list of running programs and the history of a
shell keep these. None repeats a word that it does not take either. Such a word can be a value in
the wrong place, and argparse would print it, so the parsers of these commands have sentences of
their own.

`set` asks for a value at a terminal that does not show it, or reads it from a file. A terminal
hands over only part of a long line, without a word: the first 4,095 bytes on Linux, 1,023 on
macOS, and fewer where something was deleted from a line that was full. Such a part looks like a
whole value. So a value that is typed or pasted may have 512 bytes at the most (`TYPED_BYTES`), far
below both numbers, and a longer one comes from a file. On Windows, where each key is read by
itself, there is no such limit.

`run` starts a program with the variables of an environment over those of its caller. On Linux and
macOS the command becomes the program, after it has closed the records and set back the two signals
that Python ignores. On Windows no process can become another one. There the command looks for the
program on the `PATH` and by the endings of the `PATHEXT` that the program will have, starts it,
passes over Ctrl-C while it waits, and ends with its status. A program that did not start is named
as it was typed and never by its path, because a path can hold a value.

### What the agent's models took

JobOS asks no model. What a job's agent asks of one in Hermes is counted in two halves: the plugin
leaves a line for each request that ended ([Counting what the agent asks of a
model](#counting-what-the-agent-asks-of-a-model)), and the server keeps a row for each line
(`jobos/server/usage.py`). The halves share one directory and nothing else: `usage` in the
server's state directory, beside the file that the plugin's setting `state_file` names. A request
is reported by a file and not to the listener, so that a chat is not held up by a server that is
slow, and goes on beside one that is stopped.

A line is a file `ID.json` in that directory, where ID is 32 hexadecimal digits in lower case. The
plugin writes it as `ID.tmp` and moves it into place, so a file of that name is whole. It holds one
JSON object of 2,048 bytes at the most, with thirteen keys: `id`, `job`, `at`, `what`, `task`,
`chat`, `provider`, `model`, `ended`, and the four counts of tokens `new`, `cached`, `written` and
`output`. `KEYS` in the module says what each holds and in which form: numbers, and names of a
bounded length. Both halves hold a line to these forms, the plugin when it makes one and the server
before it keeps one.

Three more files lie there, and the size of each is a number. `waiting` is the number of lines in
the directory: the plugin adds a byte for each line and writes no further line while the size has
reached its bound, so that it needs no look through the directory. `dropped` and `unattributed` are
how many requests left no line, and how many the plugin could tell to no job. The server sets the
size of the first after each look, and reads the other two and never changes them. The plugin makes
the directory and the server makes none: where it is missing, nothing waits.

One look (`Usage.take`) takes in 200 lines at the most. It reads them, writes their rows in one
transaction, removes their files after the commit, and sets the size of `waiting` to the number of
files of the name of a line that are left. The identifier of a line is the key of its row, so a line
that is taken in twice is one row: by a server that ended between the commit and the removal, and
by a server and a command that look at the same moment. Of what else lies in the directory:

- A name that is not that of a line is not opened and not removed.
- A link, a directory, a device or a file of another account that has the name of a line is left as
  it is, and named once in the log of each start. The file is opened without following a link where
  the system can do that, and what counts is what was opened. Windows has no number for an account,
  so the owner is not compared there, and a link to a file is read as that file.
- A file that has the name of a line and is none is renamed to `ID.odd` and not read again. The log
  has its name and the rule that it broke, and nothing of what it held: more than 2,048 bytes, no
  JSON object in UTF-8, a key that is missing, an `id` that is not that of its name, a job that is
  not there, a count that is neither null nor a whole number from 0 to a million million, a time
  that is no finite number or lies more than a day ahead, or a text of another form.
- A key that is not known is passed over, because a later plugin may write one.
- A file that is gone when it is opened or removed is no error: another reader took it in.

The server looks in a thread of its own, `jobos-usage`: when it starts, once an hour after that, and
a second after a look that left lines waiting. A look that fails is logged, and the next one is made
all the same. After each look the thread removes the rows that are older than 400 days, and from the
directory the files `ID.tmp` and `ID.odd` that are older than a day. A look reads no further file
once the server is told to end, and has then written no row and removed no file, so the server ends
no later for it.

`GET /v1/owner/jobs/<job>/usage?edges=...` answers with the sums (`Usage.asked`). `edges` are 2 to
400 moments in whole seconds with commas between them, each later than the one before. Two neighbors
are one bar, which holds the moments from the first up to and not including the second. So who asks
decides whether a bar is a day or an hour, and the server needs no clock for the answer. Sums are
the number of requests, the new input, the cached input and the output. The answer has them for all
bars together, by what a request was for and by model, each with how many of the requests got no
answer, and for each bar by what a request was for. New input is what the provider did not read
from its cache, the counts `new` and `written` together. A count that a request came back without
is null in its row and never 0: a sum holds what was given, and beside it stands how many answered
requests lack that count. The side requests are told apart from those of the chats and of the runs
themselves: for each name that Hermes gives them the answer has how many there were and how many of
them got no answer. Of the other requests it has how many got no answer, and names the last of them
with how it ended, so a side request that failed is not told as a question without an answer. The
answer also says when the oldest request was that the records have of the job, how many lines still
wait, and the two numbers of the plugin's files, which are of all jobs together. A word for what a
request was for that this JobOS does not know is kept and shown as it is. A question makes one look
before it is answered. The address is one of the owner's, and a page key reads it too ([The
page](#the-page)).

`jobos server usage` asks the same function (`jobos/server/usage_cli.py`). It looks until no line
waits, and takes the edges from the job's clock ([A job's settings and its
clock](#a-jobs-settings-and-its-clock)): the days up to today, or the hours of one day as that clock
gives them.

The table is new and needs no step of the records' form: an older JobOS that opens the records
leaves it alone. A deletion of a stretch keeps it as well, because nothing in it was made of a
recording ([Deleting a stretch](#deleting-a-stretch)). What it does hold are the identifiers of the
agent's chats and the times of their requests, so a copy or a backup of the records says when the
person used the agent.

Tried on Debian 13 with the lines of a running agent, of Hermes Agent 1.1.2 with a model of OpenAI's
API: the rows of 14 chats and runs added up to what Hermes keeps of each. The server took in what
waited when it started, when a program asked it, and an hour after its start with no question to it
in that hour. The command took in what waited, beside the running server and beside a stopped one.
With a `waiting` of 4,998 bytes that was written by hand beside a stopped server, a chat of three
requests left two lines and one byte in `dropped`. With lines that were written by hand in the form
that the plugin gives them, the command and the server ran as programs of their own in a home of
their own, with 5,000 lines that waited when the server started, with a command that looked beside
the server's thread, and with a server that was told to end while lines waited. No server has run
for days beside an agent, and nothing of it was tried on macOS or Windows.

### What agents have read

The server keeps a line for each answer that gave an agent something of a job, so that the person
sees which agent was given what, and when (`jobos/server/reads.py`). This is a record and no fence.
It has what agents asked of JobOS's own tools: an agent that can use a terminal can read the files
of JobOS itself, and that leaves no line.

A line has the moment of the answer, the name of the agent, a word for what it was given, the time
that this was of, and the pairing to which a link into the film leads. It has no word of what was
read and no title, and of a search it has the days and never the words that were looked for.

A tool names its agent in the header `X-JobOS-Agent`, in UTF-8 and percent-encoded. The plugin sends
`Hermes`, and `jobos mcp` the `title` of the `clientInfo` that the agent gave, or else its `name`.
That is what a program says of itself, so nothing is decided by it. What does not print goes out of
a name, 60 characters are kept, and an empty one is `an agent over MCP`. A request with the owner
token and without the header leaves a line as `a program that gives no name`. It can come from a
script of the person's, from a pass of a package, or from a Hermes that has run on with the older
plugin since an update, and without a line the person would take it that nothing was read. Hermes
stands there by its own name from its next start on. The page has a key of its own and leaves no
line. The commands leave none, because they open the records themselves.

`jobos/server/reads_api.py` has the addresses of a job in two lists. `GIVES` has those whose answers
leave a line, each with a function that reads from the answer what it gave and of which time.
`SILENT` has the others, each with the reason why it leaves none. A test fails for an address of the
listener that stands in neither, so whoever lets a tool ask for something new decides there what the
person is told of it. An answer that holds nothing of the job leaves no line, but a search always
does. The words of a meeting that may still be going on leave one as well, and its time ends where
its sound does. A tool that asks something for itself and hands nothing of it on says so in the
header `X-JobOS-Handed-On`, and that leaves none.

No answer waits for its line. The listener hands the line over once the answer is sent, and a
thread, `jobos-reads`, writes what waits once a second over a connection of its own. A request that
wrote it would wait for the disk, and for any other program that holds the records, with the lock
that every request needs. Where the records cannot be written, the log says so once and at most
10,000 lines wait in memory. A server that ends writes what waits, and one that is killed loses it.
Nothing that fails there fails a request.

The record of changes ([The page](#the-page)) is another table. Its lines are kept for good and are
written in the transaction of the change, and the newest one about a setting is the revision of a
job's settings. The lines of what was read come by the hundred on a day, may be lost, and go after
366 days or when the person clears the list. Clearing it leaves a line in the record of changes with
the number of the lines that went.

`GET /v1/owner/jobs/<job>/reads?edges=...` answers with the lines between the moments `edges`, which
are given as for the usage, so who asks decides what a day is. With `first` and `last` it answers
only with what was read of the time between these two. That is the question for one day, and it
looks through all that is kept, because an agent reads a Tuesday on Friday as well. For each day,
and for all of them together, the answer says what each agent read. The lines of a day come the
newest first. Equal ones that follow each other are given as one with their number, and so are
pictures in a row and notes in a row. An answer has 500 lines at the most, and says for each day how
many it left out. The sentence of a line has a mark in the place of its time, because the page and
the command write times each with a clock of their own. A line of what was said in a meeting has in
`first` when the meeting began, as every list has it. Its row has the time of the recordings,
because an agent is given what was said in all of them. `jobos server reads` asks the same function
(`jobos/server/reads_cli.py`).

A deletion of a stretch leaves the lines, because that something was read stays true when it is
gone. In `read` its plan has the agents that read some of the time of the recordings that would go,
how often that was, and how many searches looked through days that hold some of it (`Reads.of`). The
command says that in the place of the general sentence about what an agent has kept, which stays
where there is no such line.

The setting `agent_pictures` of a job is a switch that keeps the pictures of the screens from
agents. The server holds it and not the tool, because an older copy of the plugin does not know it.
While it is off, `frame` and `play` are refused to everybody but the page with the error
`pictures_off`, and `jobos_screen` says that the person gives agents no pictures and which tools
have the words. The status is 409: of a 403 the plugin says that JobOS failed, and an agent can give
up all of the tools after a few of those. The server's sentence names no command, because an agent
that can use a terminal could run it. An older JobOS would not know the setting and would hand the
pictures out, so the records have a step for it that changes nothing in them, and an older JobOS
does not open them afterward.

Tried on Debian 13 with a server, its commands and `jobos mcp` as programs of their own in a home of
their own. A script opened `jobos mcp` under the name of Claude Code and used seven of its tools:
each answer that held something left its line, and the words of the two searches stood neither in
the list nor in the server's log. While the switch was off, neither the tool nor a script with the
owner token was given a picture. No model has read through the tools since they name their agent, no
Hermes has run with the plugin that does, and nothing of it was tried on macOS or Windows.

### Questions to the agent

The person can ask their own agent about the job on the page (`jobos/server/asking.py`). JobOS calls
no model for it. The server asks the agent that was given the job last
(`jobos.hermes.known_agents`), and shows the page what it answers. There are two ways to ask it.

**Hermes's gateway itself** is asked first (`jobos/server/gateway.py`). Every chat of Hermes runs in
that program, and since 1.0.0 Hermes has a contract for other clients of it. The gateway listens at a
socket in the agent's home, and on Windows at a named pipe, which only programs of the same account
reach. It says there where it serves the agent, and gives a ticket that is good for one connection.
With the ticket the server opens a WebSocket at an address of this computer, makes a chat
(`session.create`), hands the question over (`prompt.submit`) and reads what is told of the turn
until that has ended (`message.complete`). Python's own library is enough for all of it. One gateway
can serve several agents, so the socket in the agent's own home is asked first and the one in the
home above it second. A gateway loads much of itself for the first client after its start, so the
server waits for up to a minute until the chat is there. A stop ends that wait at once, and within
twelve seconds where the gateway is making something, because its answer alone says what that is.

**The command `hermes`** is the other way, for where the gateway cannot be asked. The server writes
the question to its standard input, because every account of a computer can read a command line:

```
hermes -p NAME chat -Q --query-file - --source tool --toolsets jobos,no_mcp [--resume CHAT]
```

The command is a client of the same gateway, but it loads a large part of Hermes before it speaks to
it, and the person waits for that at every question. It is taken where no gateway runs, where Hermes
was updated and the gateway is still the one of before, where the gateway is about to be started
anew, and where it refuses a step before it has the question. Once the gateway has it, the command
is not taken any more. The gateway can be at work on the question, also after a broken connection and
after most of its errors (`gateway.NOT_TAKEN`), and no question is to take from the person's plan
twice. The page then says that the agent ended without an answer.

Hermes makes two files of a picture that comes with a question. One belongs to the chat and goes
with it. The other would stay for a day, also after the chat is deleted, and it can show the
person's screen. The gateway names it, and the server removes it once the question is taken or will
not be. By the command nobody learns its name, so there it stays.

Both ways send the model the same text, tools and picture. One thing differs, with a model that cannot
see. Hermes then has a picture described by another model before the question, and the gateway asks
that one for a shorter description than the command does.

The chat has the toolsets of a run that nobody watches ([Hermes](#hermes)) and no others. What stood
on a screen can hold a sentence that somebody wrote for an agent, and a page that starts something
is to be no way to a terminal or to a file. The chat works in the directory `ask` in the state
directory, which is empty: no file of wherever the server was started is read into it, and Hermes
refuses a file that a question names with `@file:`, because it takes files from the directory of the
chat alone. The plugin knows such a chat by the same directory. It runs in Hermes's gateway, where
no variable of the server reaches it. Its section of the system prompt says how the page shows an
answer, and asks for a moment in the form `[21:17](jobos:2026-03-14T21:17)`, because nobody else can
tell of which day a time is. It also tells the agent not to ask for the picture of a screen: the
tool that looks at one is Hermes's own, and is not in this chat. It has the agent ask for a matter
by its one name, because a later meeting can have changed what an older one said and have none of
the other words of the question. And it names the places at which the person deletes, pauses and
leaves an application out, which no tool can do and no tool tells.

Hermes takes a text that begins with `/` for one of its commands, also where the command line gives
it one question, and no toolset holds for that. A quick command of the agent's settings runs in a
shell of the gateway then. So the server writes words of its own before each question (`BEFORE`),
and nothing that was typed stands first, whichever signs mean something to Hermes there.

Before its first question the server asks Hermes for the plugin's settings, and again after the
agent's `config.yaml` was written. An agent can have been set to another job since it was put on
JobOS's list, and its answer would be of that job on the page of this one. The gateway does not tell
these settings, so the server runs `hermes config get plugins` for them. Where the job has a bot it
does so when a call begins (`Asking.look_up`), because the first question in the call would wait for
it otherwise. For the same reason it also sends the gateway one `ping` then (`gateway.warm`). A
gateway loads a part of itself at the first call of a client, and on Windows that held up the first
question after each start of the computer for six seconds. A ping makes no chat and asks no model. A
gateway that does not know it, has just been started or hangs changes nothing at the beginning of a
call.

Hermes keeps a chat with the toolsets with which it began, and refuses them for one that it makes
for a name. So the first question begins a chat without a name, Hermes says its identifier behind
the answer, and the next questions go on in it. Another chat is begun where the person has deleted
that one in Hermes, where another agent has the job, after a day without a question, and after a
question that ended without a reason or had to be killed. Hermes keeps the model of a chat. So one
whose model the provider does not have would fail again after the person has chosen another model,
and is left too. After a sign-in that was refused, or a credit that is used up, a chat is left only
where the agent's `config.yaml` was written since it began. Otherwise its model can answer again,
and the chat knows what was asked before.

At the gateway a chat gets a title when it is made, `JobOS` and sixteen signs. Without one Hermes
asks the model for it after the first answer. That is a request more for each chat, and nobody reads
the title. Each chat has another one, because the gateway goes on in a chat that has the title
already.

Stop, the limit of five minutes and the end of the server end the turn in the gateway, which works
on without a client otherwise and takes from the person's plan as it does. The gateway does it when
it is asked to (`session.interrupt`), on every system, and the number of the turn says which one is
meant. The command is interrupted as Ctrl-C does it, and Hermes ends the turn in the gateway then.
That was seen with `-Q`, which prints an answer as text. Where Hermes is asked for events it goes
on, by its issue 142841. Windows has no interrupt for a program without a window, so there the
command is killed at once. After 12 seconds the server waits no longer, and a command that still
runs is killed with all that it started. The page says after that, and after every kill, that Hermes
may go on with the question.

Where no gateway runs the command starts one, and the person's own chats use it from then on. When a
service of systemd ends, systemd ends all that it has started, so each restart of JobOS's server
would end those chats. A server that is such a service therefore starts the command in a scope of
its own, with `systemd-run --user --scope`. On macOS Hermes hands its gateway to launchd as a job of
its own, and on Windows it starts it outside of any job object, both by its source. JobOS does
nothing further there.

One question of a job is answered at a time. Each has a thread of its own, so no request waits for
an agent. The questions and the answers are in memory alone, up to 40 of a job, for a day at the
longest and until the server ends. None of them is in the records, in a log, in an error or in the
record of changes. The tools leave their lines in the record of what agents have read ([What agents
have read](#what-agents-have-read)), and from these the page says what the agent has read so far.
What another chat of the same agent reads meanwhile stands among it, because a line names the agent
and no chat.

Where no answer comes, the page has a sentence and the command that helps, and no word of Hermes,
which writes for its own chat. The server tells the reasons apart by the words of Hermes Agent
1.1.2, and what it does not know is an end without an answer. A missing network is no such reason:
Hermes waits for hours for it and prints nothing. The server knows what the agent has read. Where
that is nothing for 45 seconds, the page says that the agent may not reach its model.

An answer is text that a model wrote out of what other people wrote. `answer.js` makes elements for
paragraphs, lists, bold words and code, and puts everything into them as text. It makes a link of
one form alone, that of a moment: words with a day and a time behind them. The words are its text,
whatever they say, and it leads to the moment on the page's own timeline. Words that are a time and
not the one behind them, and those before a moment that is still to come, stand there without a
link. A page that only reads is refused the question and the stop, and has neither the buttons nor
hidden ones.

### The week on a calendar

JobOS opens nobody's calendar. The calendar stands on the recorded screen, and the agent of the job
reads a week off one picture of it (`jobos/server/calendar_read.py`). That is a question to it like
those of the page, with the picture beside it. The agent stores what it read with the tool
`jobos_keep_week`.

The log of the windows ([Which window was in front](#which-window-was-in-front)) is asked first for
the picture. It tells by the title of a window when a calendar was in front, and the newest such
time of the day gives the picture, a few seconds before its end: by then the person had found the
week that they wanted. To ask the log costs nothing, and who presses the button of the bot on this
computer has the chat in front by then and no longer the calendar. Where the log knows of none, the
agent gets the newest picture of the server's own computer and says whether a calendar is on it.
A week is read by itself only where the person has switched that on, and twice a day at the most.

A model that sees well where a block lies on the picture can still take its time for a rounder one,
and many calendars write no time into a meeting. So the agent gives both, each for itself: the day
and the time, and the place of the block, with two lines of the grid and two columns as the scale.
The server holds one against the other (`calendar_weeks.py`). Where a block lies more than four
minutes below its time on that scale or more than one above it, or in the column of another day,
nothing is kept, and the answer names these meetings, so that the agent looks at them again. That
finds most wrong times and not all.

What was read of one picture is kept as one reading, and takes the place of the older one of that
week. A week is in one of four states, and none is ever shown as another: read, read with nothing in
it, not readable, with the reason, and read by nobody. A try that failed leaves what was read
before. A week view shows some hours of a day, and nothing on it hints at a meeting at another hour.
So a reading has the days and the hours that were seen, and the names of what was left out. Where
the calendar goes by another clock than the job, the last day of one week and the first of the next
meet within a day of the job. A meeting stands there until a later picture shows its hour without
it.

The bot says ten minutes and one minute before a meeting that it is about to begin, and when it does
(`bot/calendar.py`). It reminds of nothing of which it cannot be sure: of nothing that stands on a
picture older than a week or was read by the clock of the job while that had another time zone, and
of no entry for a whole day, which has no hour. A time that has passed is not told later.

For a meeting the agent can write what the person can say, what they may be asked and what is open
(`preparing.py`). The person takes one of four sizes, which says how much that is and how long the
agent has. Each entry names one place in the records with a quote, and the server looks up whether
these words stand there. Where one quote does not, the agent is asked once more, and then nothing is
kept and an older preparation stays. The quote shows that somebody said or wrote these words, and
not that the agent took them rightly, so the bot says beside it that nobody has checked the text.
Everybody on the bot can read a preparation. So the agent is asked as for somebody who may see no
task, and a chat is no place that an entry can name.

A preparation is a note of a kind of its own, which only the server writes (`preparations.py`). It
is a draft of a model and nothing that anybody said, so no statement and no reply can rest on it. It
goes a week after its meeting. Where a week was read anew and one meeting of a title is gone from it
and one has come, the preparation goes to the new time with it. A deletion takes every preparation
that was kept since the deleted time began, because the agent can have read all of that and names
only what it quotes. The removal of a note or of a statement takes those that quote it. A week goes
with the deletion of the time in which its picture was taken, and after `keep_days`.

### Tasks that the agent works

With the autopilot on, a person hands a task to their own Hermes agent, which works it with all of
its tools. [The autopilot](docs/autopilot.md) says what that means for them. `autopilot.py` has the
records and decides everything, and `waking.py` starts and stops the programs.

A **chat** is one of Hermes, and a **turn** is one go of the agent at one task in it. Each has a row
of its own, because several tasks can share a chat. A chat has one turn at a time. `AT_ONCE` turns
run at once over all jobs, since an agent at work takes from the computer and from the plan of the
person whichever job it has. The function `ready` gives the turns that may run now in their order,
and `chat_of` the chat for one of them or the reason why it has to wait. Both can be replaced.

**A turn begins at most once.** Its row says `running` before its program is started. Each client of
Hermes hands its text to the gateway, which works on after the client was killed, so no end of a
program says what became of the turn. What counts is the call of the tool `jobos_outcome`. A server
that starts takes the rows that say `running` for `unknown`: it takes their outcome when that comes,
gives their chat no other turn, and after two hours tells the person that nobody knows. It never
begins one of them again. The tool waits up to 90 seconds for a server that is away
(`outcomes.WAITS`), as it is in an update. Where the connection broke behind the request, the
outcome can have arrived. Its turn is over then, so the second try stores nothing.

The program is the command of a [question](#questions-to-the-agent), begun and interrupted by the
same functions, without `--toolsets` and in the folder of the job. The gateway itself is not asked
for a turn:

```
hermes -p NAME chat -Q --query-file - --source cli (-c TITLE --create-if-missing | --resume CHAT)
```

The source is `cli`, because Hermes leaves a chat of the source `tool`, and one without a source,
out of the list in which the person looks for it. Hermes lets one client at a time into a chat. It
refuses a turn while the person has the chat open, and the turn waits and is tried again.

The text of a turn is built anew each time: what JobOS wants, the person's instructions, the task
with what they added, what was said around it, whether a yes of the person holds, the rules, and how
the turn ends. The rules are in every text, because Hermes shortens a long chat, and because nothing
else tells such a chat from another one in that folder. What others wrote stands in two quotations
with a mark before each line, the task in one and the rest of the conversation in the other: a small
model did in one task what another message of the chat had ordered in the person's name, while the
two stood in one. For the same reason a text says so where there is no yes. In the trials neither
kept that model from trying it again, and the plugin refused it. Hermes replaces some
words of a prompt that begin with an at sign by the file, the folder or the address that they name,
wherever they stand. `marks.inert` gives such a word of somebody else another sign. The text leaves
a line in [what agents have read](#what-agents-have-read).

`jobos_outcome` stores that the task is done, that the agent needs something, a reply, or that this
is no work for an agent. The server holds it to the rules of a reply (`drafts.py`) and moves the
task through `Tasks.put`. The tool is for Hermes alone (`ALONE`), and a run that is scheduled cannot
use it. A schema goes to the model with every request of every chat, so this one has the form alone,
and the text of a turn says what goes with each outcome. A turn that ends without one gets a second,
short text in the same chat. If that brings none either, the person reads the last that the agent
said.

A question can name one `step` that reaches somebody or cannot be undone. The answer "yes" is then
kept as a yes to that step, with its time and the way by which it came. The next text names it, and
the agent says with `step_done` that it is about to take the step, which uses the yes up. It ends
with the next hand-over of the task. All of this is what the agent is told and what is on record.

Behind the words stands a second line, `outward.py` in the plugin. Hermes calls its hook
`pre_tool_call` before each tool, and the tool does not run where that answers with a block. In a
turn the plugin refuses what reaches somebody else or speaks for the person, unless a yes holds. A
tool is judged by its name, and a command by the programs in it, also behind `sudo`, a pipe or
`sh -c`. The name of a program counts in any case of its letters, with either separator in front of
it and without an ending of Windows. What a shell is given to run is read by the rules of that
shell. A text for PowerShell has a reader of its own, `powershell.py`, and a test holds that against
a real PowerShell where there is one. What a shell finds at its input is read where the line itself
gives it, and refused where a file or another program does. The server says whether a yes holds
(`Autopilot.may_reach`): one that no step has used, or one that was used in this turn. It logs what
was refused, and nobody compares the step with what is sent. A plugin that gets no answer refuses.
It knows a turn by the text that begins it, which the hook `pre_llm_call` sees, and a helper by the
chat that sent it off. Once the person writes in the chat themselves, it is no turn any more. None
of this is a wall. A program that the agent writes can send, and so can a page that it operates.

The same hook asks first of all whether the turn goes on (`Autopilot.why_over`), and lets one that
is over use no tool, whoever ended it. The turn lives in Hermes's gateway, where the end of the
command does not reach it, and on Windows nothing interrupts it. A turn of which the server has lost
sight goes on until the person is told that nobody knows what came of it. Where the server does not
answer, all goes on as before. What Hermes itself writes into the chat, as at the end of a program
that ran in the background, leaves it to its turn. Only a word of the person takes it out.

A yes is said by the person and by no agent for them, and not in the person's own chats either,
where the agent reads what colleagues wrote. So `jobos server autopilot` refuses each of its words
that changes something, and each option that sets something, to whatever a turn of Hermes started
(`autopilot_cli._not_by_an_agent`). It goes by two variables that Hermes 1.1.2 puts into the
environment of such a program (`jobos/server/hermes_turn.py`). `HERMES_SESSION_ID` is there for
every command in the terminal of a chat, and `HERMES_TURN_LINEAGE` for the Python of its tool
`execute_code` as well. A variable of JobOS's own would not do: the agent is at work in Hermes's
gateway, which has the environment of whoever started it, and keeps that for every later chat. The
words come from the parser, and a new one is refused until it stands in `ANYBODYS`. A program that
takes both variables away is not stopped, nor is one that speaks to the server with the owner token.

A fault that would meet every task, such as an agent whose model needs a sign-in, lets the job rest
(`RESTS`), so that not each task of a queue fails for it. Every step that the server decides leaves
a line in `autopilot_log` before it is taken, with its reason in words of JobOS.

The switch, the instructions and the folder have no address at the listener. A command alone sets
them, because behind them stands a terminal, and an agent cannot give it. The page may hand a task
over, answer and stop, and the records refuse the first two while the switch is off. The identifier
of a turn's chat tells its requests from those of the person's own chats in [what the agent's models
took](#what-the-agents-models-took).

### What the agent takes by itself

At first the agent works what the person hands to it. With the way `by-itself`, which a command alone
sets, tasks that nobody has handed over are worked too. One function decides that,
`taking.standing`. It answers with a word, and each word has its reason in the log. A look at the
chats has to have said that an agent could do the task without the person. Everything in doubt stays
with them: a message of which nothing tells that it is for them, a task with which they have done
something, one at which an agent was already, and what is older than the moment at which they
switched this on. A model that forgets to say the word takes too little, and never too much.

What waits stands in one line (`Taking.line`): the more urgent first, then what is due by a nearer
day, what has waited longer, and what is smaller. What the person sets goes before all of that. Ten
tasks a day are taken by themselves (`A_DAY`), by the clock of the job. A turn that meets a plan which
is used up waits and goes on in its chat, at the time that Hermes names or after an hour.

**What the person sees of it** is put together once. `autopilot_view.py` has the lists and says of
each entry how it stands and what can be done about it now, so the page, the bot
(`bot/autopilot.py`) and the command decide nothing. `telling_work.py` writes the messages: a
question goes out at once, and what is done stands under the next message. A yes to a step is given
by the owner alone in the bot. The page knows one person, so whoever has a page that writes can give
it there.

### The tasks of one matter

Several tasks of one matter share a chat of the agent. `workstreams.py` has these matters, the
**workstreams**, and takes the place of the autopilot's own `chat_of`: it gives a turn its chat inside
the transaction that begins it, or the reason why the turn has to wait. Every decision on where a
task belongs is a row of `workstream_moves`. The person's word comes before the past of the task, and
that before the answer of the agent. The conversation in which something was asked decides nothing,
because one chat holds several matters, and one matter is spoken of in several chats.

**The question where a task belongs** goes to the person's own agent (`sorting.py`), one at a time and
by the two ways of a [question](#questions-to-the-agent), in a chat of the source `tool`, which
Hermes leaves out of the person's list. The chat gets no tool:
`--toolsets context_engine,no_mcp` names two sets that bring none. An empty list would not do,
because Hermes 1.1.2 takes that for a missing one and gives every tool. The answer is two lines, the
choice and the reason, and the server holds the choice to what there is. After two tries the task has
a chat of its own. The chat works in the empty folder `sort` of the state directory, by which the
plugin counts its requests apart.

**What a turn is told of other tasks** is as little as possible. In trials a small model did a task
along with its own whose words stood in its text. So the other tasks of the matter have a line each,
with what an agent noted of them and how they stand, and none of their messages. A message around the
task that is a task itself says so behind its time. The chat still knows what was asked in it, and
some of that was written to the person alone, so the text keeps out of a reply what somebody else
asked for. These are words to a model, and no code compares the reply with the other tasks.
Therefore the page, `jobos server task`, the bot and the message about such a reply name the other
conversations whose tasks were in the workstream when it was written (`Workstreams.knows`).

**A later time** (`later.py`) is a row beside the turn, which waits. It is the earliest moment and no
appointment. A person types it by the clock of the job. An agent has to give an offset or a time
zone, because it reads times that colleagues wrote elsewhere. A time that the clocks skip or show
twice is refused. **What repeats** (`series.py`) has one run ahead at any time, so a server that was
off for a week files one late run.

JobOS files some tasks itself (`chores.py`): each run of what repeats, and each line that an agent
left over of a task (`left_over.py`). They have the source `jobos` and no conversation, and no reply
goes there. An agent can look again at a time that it names, three times in a row since the last word
of the person.

**A message that adds to a task** (`additions.py`) becomes a part of it. A new turn brings it to the
chat that has the matter, so that no yes from before holds for what the message changes. Nothing is
pushed into a turn that runs.

A reply or a question that has waited for 24 hours is named once more (`once_more.py`), while the
person is at the computer, and only in a job whose autopilot is on.

**What the records have of it.** Each table is made in the module that writes it, where the meaning
of its columns stands beside them.

| Table | Module | A row is |
|---|---|---|
| `autopilot_chats` | `autopilot.py` | a chat that JobOS opened in Hermes, with its folder |
| `autopilot_turns` | `autopilot.py` | one go at one task: what the person said with it, what came of it, the step it asks for, and whether a yes was used |
| `autopilot_log` | `autopilot.py` | what the server decided, with its reason |
| `autopilot_tasks` | `taking.py` | what a look said of a task, and what the person set beside that |
| `workstreams` | `workstreams.py` | a matter, with the chat that it has and those that it had |
| `workstream_moves` | `workstreams.py` | where a task belongs and who said so; the newest one counts |
| `autopilot_adds` | `additions.py` | a message that adds to a task, with the turn that brings it there |
| `autopilot_times` | `later.py` | the moment before which a turn that waits does not begin |
| `autopilot_series` | `series.py` | what the person has repeated, with the run that is ahead |
| `autopilot_left` | `left_over.py` | a task that an agent left over of another one |
| `told_again` | `once_more.py` | a reply or a question that was named once more |

A turn `waits`, is `running` and is `over`, and its `how` says then what came of it (`HOW`). It waits
again where Hermes refused it because the chat was open. A server that starts makes `unknown` of one
that was `running`, until its outcome comes or the person settles it.

### The bot

A job can have a bot in Telegram (`jobos/server/bot/`), which a person makes for it with Telegram's
@BotFather. It runs in the server's process. No other part of JobOS needs it, and one that does not
work holds up nothing.

The server asks Telegram for what was written (`getUpdates`), with a request that Telegram holds for
up to 50 seconds. The other way, on which Telegram calls the server, needs an address that the whole
internet reaches, and a server of JobOS has none. The requests are made with the standard library
(`telegram.py`). The token of the bot is a part of the address of each request, so every error is
masked before it is raised, and the error of the library is not attached to it. It lies in a file of
the state directory with the rights of a private one ([Rights of files](#rights-of-files)).

What the bot shows comes from parts, each a `Feature` (`feature.py`): it has a button in the menu,
says which role the button takes, and answers a press with a `Screen`. It gets a `Desk` (`desk.py`),
with which it tells the people something, shows one of them something or asks them. A further part
is such a class and a line in `run.py`. It knows neither Telegram's limits nor who is on the bot,
and it cannot write to anybody else. Text and marks are kept apart up to the request, so nothing
that somebody else wrote is taken for markup.

| Role | What takes at least this role | Whom they let in and take off |
|---|---|---|
| Owner | making admins, handing the bot over | everybody else |
| Admin | People, the switches | subscribers and maintenance |
| Subscriber | whatever shows the record, the meeting chat but for its corrections | nobody |
| Maintenance only | Ping, and being told that nothing is recorded | nobody |

`people.py` has the one list of them and the one rule of who may change whom (`may_change`). The
role is looked up at every press, because an old message keeps its buttons, and for every message
when it goes out. Data of a button that no part has does nothing.

**What comes in is done once at the most.** Until the server asks for them, Telegram keeps a message
for a day and a press for about two and a half minutes. Before an update is handled the records say
that its handling began, and after it which one is the next (`bots.py`). An update whose handling
had begun when the server ended is not handled again: nobody can say how far it came, and the person
is told that. Each press has a thread, and is answered after two seconds even where its work goes
on, which stops the wheel on the button. Work that goes on is written down with the person who waits
for it, so they are told as well when the server ended before it was done.

**What goes out waits in the records** (`desk.Outbox`) with a key, the role that it takes and the
moment from which nobody needs it. A key that is there is not told again, so a server that starts
anew neither repeats a message nor loses it. That a message goes to somebody is written down before
it is sent, and taken back where it certainly did not leave. So one that may have arrived is not
sent a second time. Two messages to one person keep their order, with a second between them as
Telegram asks, and whoever has blocked the bot is sent nothing until they write again. A deletion
takes the words of the messages of the job that wait, because nobody can say of which time they were
made. Those that say whether a computer records stay.

**That nothing is recorded** (`outages.py`) goes by the word that the server has for a computer
(`timeline.state`) and by the marks in its report for a track that does not grow. A pause, a locked
screen and a computer that is not heard from are none. The recorder and the uploader of a computer
are one program, so a recorder that ended by itself sends no report, and only the server's own
computer can be asked whether one runs (`present.Present.has_ended`). It is counted in looks, every
fifteen seconds, so the time in which the server's computer slept does not count.

**A call at the server's own computer is heard while it goes on** (`jobos/server/live.py`). The
recorder writes the sound as it comes, so another program can read it about a second later (0.6 to
1.5 seconds on Debian 13 with GNOME, less than one on Windows 11; not measured on macOS), and says
in its status when a program is in a call. `Listener` looks at that every two seconds and tells its
`Follower`, the part `bot/live.py`, that a call began, what is said, and that it is over. The words
come from one process (`live_hearing.py`), which runs while a call goes on and somebody wants them:
the switch for the person's name is on, or a meeting chat is open. It has the lowest priority, asks
for its memory as the other passes do (`memory.Room`), and ends with the call, with the server, and
where the memory runs short.

That process needs a model which `jobos words install` does not bring, because most computers never
use it: `base`, unless the settings name another. The server fetches it before a call needs it
(`live_model.py`), as soon as this computer is recorded for a job whose bot somebody wants the words
of calls from. `Listener` asks for that at each look. The package `faster-whisper` fetches it in a
process of its own, of which there is one at the most, while the disk keeps the room that
`words.KEEP_FREE` names. What a try that failed has left half goes, because the package begins anew
each time, and the next try comes five minutes later. No fetch begins in a call, which needs the
line to the network itself, and one that has begun before goes on in it. A model that a call has
lacked is fetched after it also where nobody wants it by then, because the meeting chat that asked
for it can be closed by then. Until the model is here a call is not heard. Transcript, the page and
the command that connects a bot say what is being fetched, or why it could not be.

It reads what was added to the open file, opens that anew for each read, because Windows removes no
file that somebody has open, and has an ffmpeg for each side decode it. Each side is cut where who
speaks pauses for 0.6 seconds, and after nine seconds at the quietest place of the last two and a
half. The model gets a window of ten seconds even for a single word, so a piece under six seconds
waits for up to three for what the same side says next. Where more than twenty seconds of one side
wait, as after the loading of the model or beside a program that takes the processor, the newest are
heard first, up to 28 at once, because a name or a reply is of use for a minute. What waits for more
than 90 seconds is given up. The bot tells a name up to 60 seconds after it was said
(`bot.live.NAME_LASTS`). A computer that kept up was eight seconds late at the most with a processor
at 3.8 GHz, and fifteen with one at 0.7 GHz. One that did not was late by a minute or two. The bot
says once in a call that the computer is too slow for it. It does so as soon as sixty seconds of
sound lie behind something that is not heard yet (`SLOW`), or where a sentence of the others comes
so late or is given up. The thread that reads the sound sees the first of these, because the
recognizer can be at one piece for minutes there. The same is said where the model is not loaded
sixty seconds after the start of the process, which `Listener` sees. On a Windows whose processors
were all busy that took 195 seconds, because a process of the lowest priority gets next to no turn
there. Transcript counts the names that came too late and what was given up. The recognizer gives no
times of single words, so when a name was said is reckoned by its place in the sentence.

Whoever asks for a reply has what is being said cut and heard without a wait: the server writes the
moment into the file `now` in the working directory of the process, and the answer says that the
last twenty seconds before it were heard.

Whisper hears 30 seconds at a time, whatever a piece has. `FasterWhisper.brief` gives it a window of
ten, which took little more than a third of the processor time and left about as many words wrong,
9.6 percent against 9.1 in forty recordings read aloud, with the model `base`. In a short window the
model can go on without an end, so it may write no three words twice and no more than a person says
in that time. That needs functions of the package `faster-whisper` which it does not document.
Without them a piece is heard as a recording is. The names of the person go along as words to
expect: of 120 sentences with a name the recognizer wrote about nine names of ten right, and half of
them without.

The words are in the server's memory alone. They go when the records have the words of that
recording, when the time is deleted, and when the next call begins. The transcripts are made of
whole recordings as ever, and these wait while the call is heard, for thirty minutes at the most
(`transcribe.LIVE_SECONDS`), so that a computer does not make words of a call twice at once. That
somebody said a name is shown and not told (`Desk.show`), because what is told waits in the records.

**The meeting chat** (`bot/meeting.py`) asks the job's agent through `Asking.ask`, in one chat for
each call, whoever asks. People can be among them who may not see the tasks, so each question is
asked as one of theirs. It has what was said since the last one that was answered, up to 150 lines,
the corrections, and what the answer is to be like, each time, because the agent can have begun a
new chat. `marks.inert` goes over the whole of it. A picture of the screen is read out of the film
that the recorder is writing (`live.look`), as the sound is. It is the newest one that has reached
the disk: about a second old on GNOME, and ten to sixteen seconds on X11, where ffmpeg writes the
film in pieces. So the question says of which second it is, and one that is older than half a minute
does not go along. While a film has just begun and has none, the one before it serves, from the
archive if it has left the recorder. The way of [`present`](#the-last-minutes) has the recorder
begin another film, which a screen at rest can hold up on Wayland. The parts of the answer are told
apart by their names, and what names none is shown as for the person alone, so that a note is never
taken for something to say. Who has the chat of which call open is a table (`bot_chats`) without a
word of it, by which a server that is started anew goes on with it and takes the keys away at the
end. Where the recorder was started anew as well, neither may know of the call any more. The chat
then ends ten minutes after its last use.

**A bot has no owner before somebody says "that is me".** The command keeps the token in its memory
until then. From the page it takes several requests, and the server has the bot in its memory
between them (`connecting.Begun`), for a quarter of an hour. No thread waits at Telegram for it,
because of two that ask at once Telegram refuses one, and the server's own reader begins right after
it.

### The page

The server shows what it recorded on a page of its own, at `/`. The page shows one job in one of its
views, and a row of links leads to them. The timeline shows the last hours or one day: a bar for
each computer with the stretches of its recording, the periods in which it played sound and its
meetings, the screen at a chosen moment, the recording played from there, a meeting's
transcript, and the stretches that were asked for as files.
The picture of a moment and the button that plays from there are in sight together: the
script gives the picture the height that the window leaves under the bars, and where that is too
little it moves the page to them. In a window that is wide and not high the time, the title of the
window and the button share one line under the picture, because each line above it would take height
from it.
Small text can be too small to read in that, above all where
several screens are in one picture. A press on the picture shows it in its own size, for which the
page asks for the frame without a width. The section of the screen is as high as the window then,
and its frame scrolls. The view of the work says what a day went to, as pieces of work
with their hours, gives the hours of a week or of a month as a table, shows one piece over its
days, and has the buttons by which the person gives time a name and changes what was named.
The view of the search finds words that stood on the screens and
words that were said in the meetings, and each place that it shows is a link to its moment on the
timeline. The view Ask has a field for a question to the job's agent, and under it the questions
with their answers ([Questions to the agent](#questions-to-the-agent)).
The view of the tasks lists the job's tasks under headings that say whose each of them is,
each ready draft with a button that copies it, and what the job's readers reported last. Under the
list it counts what was set aside for each reason, and shows it when asked, with what the person
wrote after a message that they may have answered. One task at a time opens in place and is named in
the address. Two buttons under it close it, because it needs no reply or is done. A second click has
to confirm that, within three seconds and not within the first half second, so that a double click
does not. Others make it the person's own, also when it was set aside, make one line of it and
another open task, and say which messages of its chat are meant for the person. A promise has a link
to the moment of the meeting, and a button by which its statement is not the person's any more. A
reader whose last delivery failed is named above the list, and where no reader has delivered for the
job, the view says how to switch one on. Where meetings are not read for promises and none is on the
list, a line under it says so.
The view of the settings has a field for each setting of the job, and
under them the newest 20 lines of the record of changes. The view of the variables has a card for
each environment of the job, with a line for each variable, and under the cards the fields of a new
one. The view of the memory lists the job's statements under their days and their sources, each
with the words that it rests on, has the buttons by which the person accepts, corrects and withdraws
them, and makes one text for a chat of those that the person chooses.
The view of the computers says of each one whose pairing is in force what it does now, and has
the commands that can be typed for it. Its last line says when there is a newer JobOS than the one
on the server's computer. The view of the usage has a bar for each day or each hour of
what the models of the job's agent took, and under the bars what the requests were for, which
models they went to, and why one got no answer. The view of what agents have read lists its lines
under the days on which they were left, for a period or for what was read of one day.
While the server takes no recordings for want of
room, a sentence above every view says so.

The page is an HTML file, style sheets and a script in several modules, which are shipped with the
package and need no build step. It loads nothing else, and what it shows it asks the server for. Two
marks in `index.html` say that it is not to be translated: `translate="no"` on its first element,
and the element `<meta name="google" content="notranslate">`. With both of them neither Chrome nor
Edge offers a translation, for which they send the text of a page to Google or Microsoft. One
without the other was not tried. A server reads these files when it starts and answers with them
until it ends. An update replaces the installed ones under a server that runs, and a newer page
expects answers that the older server does not give.

`page.js` is the entry module: it signs in, asks the server, writes the address and has the player.
No other file has the key or sends a request. `timeline.js`, `work.js`, `search.js`, `ask.js`,
`tasks.js`, `memory.js`, `settings.js`, `computers.js`, `telegram.js`, `variables.js`, `usage.js`
and `reads.js` are the views. `answer.js` makes the elements of an answer of the agent.
Each exports `init`, `show` and `leave`, and gets
from `page.js` one object with all that it may call. `common.js` has what several files use, and
`clock.js` alone reads a clock and writes times. A further view is a file with those three
functions, an entry in `VIEWS`, its addresses in `ADDRESSES`, a line in `page.FILES` and an empty
section in `index.html`. Rules of style that it alone needs stand in a style sheet of its name, as
in `computers.css` and `variables.css`, with a line in `page.FILES` and a link in `index.html`. A
view whose file is missing says so in its place, and so does one in which a function fails, whether
that is one of the three or one that it gave to be called later. The other views go on without it.

While its tab is in front, the page asks once a minute for the open tasks of the job and for the
computers, and gives the answer to the view that is shown. That view is given the keys too, but for
those that are typed into a field and those that are pressed with Alt, Ctrl or the command key. The
key `/` leads to the view of the search from every other one, and that view is given it then.

Every time on the page is by the clock of the job that is shown. The answer with the jobs names the
time zone of each, so the page knows the clock before it shows a time. A script can ask the browser
only how a moment is written in a zone. `clock.js` reads from that how far the clock is from UTC,
and reckons days and hours with it by the rules of `jobos/server/clock.py`. Where the browser does
not know the zone, the times are by the browser's own clock, and the line under the title says so.
A day is written as the reader's language writes it. A time has the hours 0 to 23 in every language,
because the agent's tools and the commands write it so, and an answer of the agent stands beside the
page's own times. The two fields for the ends of a stretch are of the type `time`. The browser draws
them, with AM and PM where its language has them, and no attribute changes that in Chrome.
After it has saved settings the page asks for the jobs again. Where the job has another zone by
then, the view that is shown is left and shown anew, and any other one drops its times when it is
shown the next time. A zone that a command sets meanwhile reaches a page that is open when it asks
for the jobs the next time, which it does by itself only when it is loaded.

The timeline shows the last hours where the address names no day. They end with the hour that runs
by the job's clock and are thirteen hours long, so that the last twelve are in them whole, and
midnight is a mark in them and no border. While they or the day that runs are shown, the view asks
for its recordings and meetings again whenever the answer of the minute comes, and draws them anew
where they differ or another hour runs. A day that is over is asked for once. A recorder's file is
delivered when it is closed, so what is recorded now shows some minutes later. The transcript that
is shown is asked for with them, because its meeting may still be going on. A line that is there
already keeps its element, and new ones are put behind it or between, so marked text, the focus and
what is in sight stay where they are for whoever reads. Such a meeting also holds each later moment
that is in no other: the pictures go on after the sound of a call, and the newest of them is the
moment that the view chooses by itself.

Where the address names neither a moment nor a stretch, the view chooses one by itself when it opens
a day or the last hours: the newest moment that has a picture, on the bar of the computer that
recorded last. Last hours that were empty get theirs with the first recording that comes. The view
asks for that picture and plays nothing. The address does not name such a moment before a person has
chosen it or plays from it. Otherwise a tab that is loaded anew the next day would show the day
before, and the address of a stretch would open the day of a moment that nobody chose. What comes in
later moves no moment.

The view asks for `timeline` with `sound=1`. The answer then has under `sound`, for each pairing,
spans with a word for what its sound files hold (`meetings.heard`): `speech` for a period that has
sound by the rule that finds the meetings ([Meetings and transcripts](#meetings-and-transcripts)),
`quiet` for one that was measured and has none, and `unheard` for a file that was not measured. Each
pairing is judged by its own measurements, those of the range and of a week to both sides of it. The
page draws `speech` high and all the rest of a recording low, and calls nothing quiet that has
another word. A bar and the list of meetings can differ by some minutes, because a meeting is
widened at each end and goes on over a silent period. Both have one limit: a faint noise that a
program plays all the time counts as sound on a new computer, until 24 whole recordings hold as much
of it and it is taken for silence. Under `newest` the answer has the start of the job's newest
recording, whose day the page names where the last hours are empty. Without `sound=1` the answer has
the stretches alone.

A person chooses a stretch of a bar by dragging over it, by a meeting, by two typed times or by an
address. `stretch.js`, which the timeline loads, keeps it as its two ends and as the pairings of the
computer that recorded in it. What the page asks about the stretch it asks by these pairings, also
where the computer was paired anew in the middle. A stretch is between one minute and 25 hours long,
as long as a day on which a clock is put back by an hour. The words `from`, `to` and `clients` of
the address name it, and an address with a longer one, or with one that ends before it begins,
counts as one without a stretch. A stretch that reaches past the range, as that of a call over
midnight does on the day on which it began, is drawn in part and used whole: the view asks for the
recordings and the meetings up to its end. When the last hours are drawn anew, the stretch and its
panel stay, and while a bar is dragged over nothing is drawn anew.

The six pictures in the panel come from `frame` with a width of 320 pixels, each for the middle of a
sixth of the stretch. The server starts a program for each picture. So the page asks once the
stretch has rested for half a second, has two of these requests under way at a time, and gives up
what is still under way when the stretch changes.

What a stretch has to play is said by `pieces` (`jobos/server/pieces.py`): the picture files that
hold a moment of it and are kept, in the order in which they are played, and each time of more than
ten seconds that lies in none of them, with a word for why. The word is `not_kept` where the picture
was deleted for its age, `deleted` where a person had the recording deleted, `sound` where there is
sound and no picture, and `nothing` where nothing was recorded. The page asks for this list once,
when the watching begins, and has each file made by `play`, which it asks for the moment at which
the file begins, or for the first moment of the stretch where that is later. It does not look for
what follows by the time, as it does where a recording plays on from a chosen moment. So no file is
played twice or left out where two of them overlap or begin in the same second. Nothing is fetched
ahead: at the end of a file the page waits while the server makes the next one. A file that the
server refuses or that the browser does not take is passed over, and so is each of the times without
a picture, with a line under the player that says why. Where the server does not answer at all, the
watching ends. The player is given the end of the stretch and stops there by itself. A browser says
four times a second at the least where its player stands, so the last file can run on for a quarter
of a second, and for longer at a higher speed, before the player is sent back to the end.

The view asks for `pieces` also where a key of a bar leads to an end of what was recorded: Home, End
and an arrow key that steps back over a break. It does the same for the moment with which it opens.
A stretch of `timeline` lasts as long as its picture and its sound together, and the sound can go on
for a second or two behind the picture, so the last second of a stretch can be one without a
picture. A recorder that closes its files slowly says a later end than the last picture has. Where
the chosen second has none, the view therefore goes back by a second at a time, five times at most.

`downloads.js`, which the timeline loads as well, has the question before a file is built of the
stretch, and the list of the downloads ([A stretch as a file](#a-stretch-as-a-file)). What a file
would hold and whether one can be built is the server's to say. So the page has no bounds of its
own: it sends the request with `dry` first, for which nothing is built, and says a refusal in the
server's words. Where the picture cannot be cut near the beginning, the refusal names the nearest
moments at which it can be, and the page has a button for each, because a stretch is dragged, typed
and trimmed by the minute. The question names times, so before it the page asks for the jobs, and
with them for the time zone. A question goes with its stretch, also while one of these answers is on
its way. With the question the page makes the identifier of the request. An answer can be lost when
the server has the request already. The question therefore stays, a second press sends the same
identifier, and the server builds one file.

The list is asked for every two seconds while a download waits or is being built, and otherwise
with the question of every minute, but only while the timeline is shown and its tab is in front.
Where a question got no answer, the next one is that of the minute. A download keeps its line in the
list, and only what has changed is written into it. So what is open in a line and the keyboard's
place stay.

A browser sends no key with a link, and a script that got a file itself would hold all of it in
memory. So the page asks for a pass, which is good once, for one file and for a minute. It puts the
pass into the address of a link that has the attribute `download`, and clicks that. With the
attribute a refusal ends as a download that failed and does not take the page away. A browser that
lets no script begin a download does not say so to the script. The line of the download therefore
offers a link for a minute, which has a pass of its own and which the person clicks.

What a computer does now is one word, which the server makes of its last report and the age of that
(`timeline.state`). The first of these that holds is taken: `stopped` where the recorder said that
it had stopped, `silent` where the report is older than three minutes, `unreadable` where the report
cannot be read, `paused`, and else the recorder's own word, which is `recording` or why it records
nothing. It is null for a computer that has not reported yet and for one on which no recorder runs.
The server refuses a report that it could not give on to a browser. An earlier JobOS kept such a
one, and it counts as `unreadable`. A computer reports once a minute and with every pass that is
asked for, also while the server refuses its recordings, as one does whose disk has too little room:
it would count as `silent` otherwise, while it records. The view of the computers has a sentence for
each word that the recorders of JobOS write. Any other is a capture module's own, and the view shows
the sentence that the report has for it, or else the word. In the last hours a computer that does
not record now has some words on that behind its name on its bar. A day that was chosen has none,
because the state is that of now and explains no stretch without a recording. The agent's tool for
the computers gives the same word. The page pauses no computer: a recorded computer calls the server
and takes no command from it.

The view of the search asks two questions with the same words, `search` for the screens and `said`
for the meetings, and has a list for each. So a slow answer does not hold up the other list, and a
request that fails says so in its own place. What is looked for is in the memory of the view and in
no address, because a browser keeps the addresses in its history. It stays there with its places
while another view is shown, so that the way back from the timeline leads to the place that was
opened, and it is forgotten with the job and with the sign-in. The address has the stretch of time
that is searched: `since`, `until`, and `of` for the pairings. One day is such a stretch, by the
clock of the job. How far the screens are read is a request of its own, `text`, for which the places
do not wait.

Where neither list has a place and the words read like a question, because they are three or more or
end with a question mark, a line under the lists leads to the job's agent, or to the view of the
work. Only then the view asks for the agent, with the request of the view Ask, `questions`: so the
line has its button exactly where that view takes a question. The button hands the words to it as an
argument (`open` in `page.js`), so they are in no address there either, and the person sends them.
A place that shows this page itself counts as none, because a question that was typed here before
stands in its field.

The line does not wait until every recording is read. A slow computer has some that wait on every
day, and the agent has more than the words of the screens: the windows of a day, the transcripts,
the records and the pictures. While recordings wait of which no picture is read, the sentence of the
first list says that no screen that was read so far showed the words. It comes once `text` has
answered, so that it is not another one a moment later. With the question of the minute the view
asks `text` again then, and where the answer has changed, it searches the screens again. A place
that has come goes into the list, the line goes, and the keyboard's place goes from it to the place.
Nothing else is written anew in that minute, because somebody can be reading the line or be on its
button.

What is found is the server's to say. The view marks the words in the lines that it is given by the
rule of `notes.compared`, without the case of the letters, and with an accent as a part of its
letter, whichever way a program wrote it. A line in which it finds nothing to mark is shown all the
same. Of a line or a turn with more than 500 letters it shows the part around the first word that it
marks, because a recognizer of the person's own can give a whole meeting as one turn. The link of a
place on a screen has the exact moment of its picture, as the server wrote it, so that the timeline
shows the picture that was read. That of a place in a meeting has the second in which the first of
its turns began.

The server cuts a picture out of its recording whenever it is asked for one, which took 0.2 seconds
for a screen of 1920 by 1080 pixels and 0.4 for one of 3840 by 2160 where it was measured. So the
view asks for the picture of a place when the place comes into sight, for one after the other, and
for none once it is left. It asks for a width of 640 pixels, in which a page of text had about 40
kilobytes, and between 230 and 560 in its own size. The frames around the lines are a drawing over
the picture in the measures of the recorded one, which the place has as `size`. A picture that does
not come leaves the words.

For a day and for another stretch the view shows the text of `activity` ([The text of a
stretch](#the-text-of-a-stretch)) when a person opens it. The times of one text have one offset from
UTC, and the text names neither that nor its day. So a line above it says from when to when it goes,
with the offset, and a stretch in which the clock is changed is asked for in two. This line is
written as the server's commands write a time, and not as the reader's language does, because the
text is there to be copied and read elsewhere.

The view of the settings has no bounds of its own. It sends each text as it was typed, with the
revision that the page had read, and shows in the server's words what the server refuses. Where a
setting was changed since, the view takes what is there now but for what was typed, and the next
press sends that with the new revision. The one thing that the view refuses itself is a time zone
that the browser does not know.

The view of the variables has a value on the page only while the person has asked to see it,
because the page can stand on a screen that is recorded. The list, which it asks for once a minute
and after each change, has none. Show asks for one value and opens it under its line, until the
button is pressed again, the list says another revision of the variable, its fields for a change
are opened, or the view is left. Copy hands the value from the server's answer to the clipboard and
puts it into no element, also where the browser refuses.

A new value is typed into a field of several lines that the style `-webkit-text-security` hides,
one row high until it holds a line break. The view sends it without the line break at its end, as
`jobos server env set --file` takes a value from a file. It is no field for passwords, because
Safari, Chrome and Firefox offer to keep what stands in one, and what Chrome kept it typed into the
fields of a new variable each time the page was loaded. Safari takes a text field that the style
hides for one of these too, but not a field of several lines. The price is that the style hides
from the eye alone: Chrome hands a screen reader the text of this field, and dots for one for
passwords. Two blanks that are typed quickly reach Chrome and Firefox on macOS as one event, which
would write a period and a blank. The view cancels it and puts the second blank to where the caret
was at the key. A browser that does not know the style gets a field for passwords, which takes one
line. Its field for several lines shows them, opens at a press of its own, and has a sentence above
it that says so, with the command that reads the value from a file.

Like the view of the settings this one has no bounds of its own. A change and a removal send the
revision that the person was shown. Where the variable has another one by then, the server refuses,
and the view asks for the list again, says when the variable was changed, and keeps what was typed.
No earlier value is kept anywhere, so the view asks before one takes the place of another and
before a variable is removed. None of the buttons that show, copy or change something takes a press
in the half second after another one, so the second half of a double click does nothing. When the
view is left, all that was shown or typed in it is forgotten.

The view of the usage asks for the sums between the moments that `clock.js` gives: the first moment
of each day and the end of the last one, or those of the hours of one day. So a bar is a day or an
hour by the clock of the job. A day has 23, 24 or 25 hours then, and a day that this clock passes
over has no bar. The height of a bar is the new input and the output together, drawn as a share of
the fullest bar. What a request was for has a fill of its own in `usage.css`, and a word that the
script does not know has an outline alone.

Every bar is a button with a label in words, and its drawing is hidden from a screen reader. The
line under the chart repeats the label of the bar that has the pointer or the keyboard's place. The
Tab key leads to one of the bars, and the arrow keys, Home and End lead on from there. When a part
of the agent is chosen, the view draws the chart and the table of the models for that part from the
answer that it has, and asks for nothing.

The answer has the names of the parts, what each of them is, and why a request got no answer. The
other sentences that the view shares with `jobos server usage` stand in `usage.js` and in
`usage_cli.py` with the same words, and a test holds the view to what the command prints of the
same records.

This view does not go by the question of the minute. It asks when it is opened and when a period or
a day is chosen. The server takes in 200 lines at the most before it answers. Where the answer says
that more wait, the view says how many and asks the same again after two seconds, five times at the
most. The number is of all jobs, because the server knows the job of a line only once it has read
it. Such an answer is written into the elements that are there, so it takes the keyboard's place
from nobody. The next question ends the one before, and an answer that comes all the same is
dropped.

The view of what agents have read goes by the clock of the job as well, and asks when it is opened
and when a period or a day is chosen. The server gives a line as a sentence, and the view writes the
time into it, as a link where the timeline can show that moment, stretch or day. The name of an
agent is text that another program chose, so each stands in an isolation of its own and turns the
direction of nothing beside it. The sentences that the view shares with `jobos server reads` stand
in `reads.js` and in `reads_cli.py` with the same words, and a test holds the view to what the
command prints of the same records.

The view of the memory asks for twenty statements when it is opened, when another button is
pressed, at Enter in the field for words and once nobody has typed there for three tenths of a
second, and for thirty more at each press of More below the list. A word that an input method is
still composing is not asked for. The view does not go by the question of the minute either, because
a list that changed by itself would move under the hand of the person who reads it. Every answer has
the number of each kind, whichever is chosen, so each button says how many statements it shows. What
is typed into the field for words does not stand in the address of the page, as in the view of the
search. It stays in the memory of the tab until another job is chosen, and so does what was typed
for a correction and not saved.

A statement stays the same element for as long as it is listed. After a change the view asks for the
numbers alone and leaves the list as it is, also where a statement does not match the button that is
chosen any more, so nothing goes from under the hand. Of the statements that were sent to be
accepted, those that the server names in its answer are shown as accepted. Where it names fewer, and
where a change is refused or gets no answer, the view asks for the list again. A list that was asked
for before a change and comes after it is asked for again as well.

The quote of a document opens within its passage and is marked there. Where the server gives no
passage, because the document has another text by now or is gone, the view shows the quote as it was
kept. For a chat the view names the statements in the order in which they were chosen, forty at the
most, and says that unread ones may be among them only where the person ticked the box of one. The
text goes from the page when the choice changes or one of its statements does.

The view of the work shows a day, a week, a month or one piece of work, which the address names, and
asks for each with a request of its own. `jobos/server/work_api.py` answers these and makes the
changes. A page key opens every request for the work but that with the names an agent gives, and
what it changes is the person's. No line of the server's log has a word of a question or of a title.

A block of the view that is made of the same answer as before stays the same element, so nobody
loses the keyboard's place or what is marked. The list of today is asked for again when it is about
five minutes old, but not while a field is open or a part of the list is marked. After a change the
day is asked for again, and the button Undo sends the opposite change with what stood there before.
The last time of a piece on a day takes the sentence of that day along, and its last time of all
takes the piece. So the change that gives such a time back has the sentence with it, and where the
piece is gone it begins a new one with the title. What is typed stays in the memory of the tab until
it is saved, left, or another job is chosen.

The server works out the hours of several days and of a piece when it is asked, which can take some
seconds. The view says so and shows no list meanwhile, because the list that stood there belongs to
another question. The table is copied as text with a tab between two cells. A title that begins like
a formula gets an apostrophe there: an agent made it from what stood on a screen, and a program for
tables would work it out.

What stands after the `#` of the address names the job, the view and the words of all views, such as
the day, the moment and the open task. A moment without a day is shown in the last hours where it
lies in them, and on its own day otherwise. One without a computer, as a time in an answer of the
agent is, is shown on the computer that recorded then, or else on the one that recorded nearest to
it. A view writes its own words and leaves the others as
they are, so each finds its words again. When another job is chosen, a day and a number of days
stay, because they name nothing of a job, and the other words go. When a view is left, what it asked
to read is given up, and no answer reaches it any more.

A computer that has left and is paired anew under its name is one computer across its pairings. A
pairing that is made while another one of its name is in force is another computer that shares the
name, and so is every later one, also when the first has ended since. `timeline.computers` decides
it by the times of the pairings, for the page, for `jobos server frame --client` and for a deletion
alike. The bar of a computer shows what all of its pairings recorded, and the page asks for a
picture and for a recording by the pairing that recorded the moment. At the end of a recording it
asks the pairing of the same bar that recorded next, if that one began within ten seconds, so
playing goes on over the moment at which a computer was paired anew. A stretch lasts as long as its
sound and can go on after its last picture, so where the first pairing it asks has nothing that
follows, it asks the next. On a day on which two pairings of one name recorded at the same time,
each pairing of that name has a bar of its own, told apart by their identifiers, because one bar
could not say whose picture a click means. Pairings that overlap by ten seconds or less still share
a bar: a recorder goes on with a file until the next one is open, and the next pairing of a computer
delivers what the one before had left.

The owner token never reaches a browser. `jobos server page` asks the running server for a
ticket, 32 random bytes that are good once and for two minutes, and prints the page's address
with the ticket after the `#`, a part of an address that is not sent to a server. The page's
script exchanges the ticket for a page key, keeps the key in the tab and sends it with every
request. A ticket that is opened in a tab which shows the page already makes the page forget its key
and load itself again before the ticket is exchanged. So nothing of the earlier sign-in stays on it,
and a ticket that is refused leaves the tab signed out.

A key is good for twelve hours. It opens what stands on one of two lists in `jobos/server/page.py`
and nothing else: `READS`, what the page may read, with `GET`, and `CHANGES`, what it may ask with
`POST`. The page asks for everything that `READS` holds. The key is kept in the tab and not in a
cookie, because a cookie belongs to a host and not to a port: every other program that serves a
page on the same computer would be sent it. The server holds tickets and keys in memory alone, as
their SHA-256, so none outlives the server's process.

`CHANGES` has eighteen entries: a task is dismissed or done, one is made the person's own, the
person says which messages of a chat are meant for them, a job's settings are set or cleared, a
variable of a job is set, one is removed, the value of one is asked for, statements are accepted,
one is corrected, one is withdrawn or brought back, a download is asked for, canceled, deleted and
saved, a piece of work is changed, one is joined to another or taken apart, time is put into one or
out of it, and the list of what agents have read is cleared. The value of a variable and the pass
with which a file is saved change nothing. They stand there because a key that only looks is for a
screen that others see. An entry names the words that the body may have, and for the closing of a
task the two bodies that are taken, because the address alone would grant more than the page offers:
the request that closes a task also takes a note and another reason from a program with the owner
token. A task is made the person's own, a statement is withdrawn and brought back, and the list is
cleared, with an empty body.
A change from the page has to come from this computer, to an address of that list, with a key that
may change something, and from the server's own page, which the browser names in `Origin`. Its body
is held against the list last. `jobos server page --read-only` gives a key that opens nothing of
this list. The page then says beside its name that it reads only, and makes no control that would
change something. A turn of Hermes is given such a key whatever it asks for, because with the other
one it could say a yes on the page in the person's place. With `--open` the whole page goes to the
person's own browser, and the command does not print the address.

Each change that the page can make leaves a line in the records, whichever way it was made
(`jobos/server/changes.py`): the moment, the way, the job, a word for what was changed and the name
of the thing. The line is written in the transaction that makes the change. A task, a download and a
piece of work are named by their numbers, a setting or a variable by its name, and a statement by
its identifier; no text, no value, no title and no description stands in a line. Statements that are
accepted together leave one line with their number, and names that an agent gives at once leave one
with their day. The server leaves a line as well when it has built a download. A program that closes
a task because it needs no reply leaves a line too. A task that is closed or set aside because of
what was read in the chat, or closed because an agent's card for it has ended, leaves none, and a
deletion has a list of its own ([Deleting a stretch](#deleting-a-stretch)). `jobos server changes`
prints the lines. An older JobOS leaves the table alone, and what is changed with that one is
missing from it.

The page is served, a ticket is exchanged and a key is honored only for a browser on the server's
own computer: the connection comes from a loopback address, no proxy says that it passed the
request on, and the request names the server by a loopback name with the server's own port. The
last keeps out a page of another site whose name was made to resolve to this computer. Every
answer to the page forbids keeping a copy, and its content security policy lets the page load its
own files alone and forbids showing it inside another page.

A browser can be started with the address, and Linux shows every account with what a program was
started. A program of another account that found the ticket there exchanged it before the browser
did, and had the page for twelve hours. So the server looks for the other end of the connection in
`/proc/net/tcp` and `/proc/net/tcp6`, where Linux names the account of every socket, and refuses an
account that is neither its own nor the administrator's with `another_account`, before it looks at
the ticket. The administrator can read the owner token, and a tunnel can end in a program of that
account. Where no such file names the connection, as on macOS and Windows, the ticket alone decides.

Browsers play neither of the two files that the archive keeps of a recording. For a moment, the
server makes one MP4 file of the picture segment that holds it: the picture is copied as it was
recorded, and every sound segment of the same computer that overlaps it is laid under it, with
both of its sides mixed into one stream. The file is made when it is asked for, two at a time at
most, in the directory `play` below the state directory, which is made for the account alone, and is
removed once it is sent; the making is ended when the browser that asked has gone. A server that
ends does both for what is still under way: it ends every ffmpeg that is making such a file, waits
until the program is gone, and removes every file that was made and is still there. A request that
was being served then ends without an answer. A file that cannot be removed stays, with a warning in
the server's log: Windows removes no file that a program has open, as a file is while it is being
sent. A server that is killed outright leaves its files too. So a server that starts empties the
directory before it answers anybody, whatever was deleted since, and removes what an earlier JobOS
of the account made in the system's temporary directory. The name of a file says its job and when
its picture began, by which a deletion finds it ([Deleting a stretch](#deleting-a-stretch)). Which
file holds a second is decided in one place, for its picture and for the recording that is played
from it.

### A stretch as a file

A person can keep a stretch of a recorded day as video files. Such a download is asked for with
`jobos server download` or by a request that the page may make. `jobos/server/downloads.py` keeps
what was asked for and has it built, one download after the other. `jobos/server/building.py` makes
the files. It is given recordings of one computer and an empty directory, and all that it writes
lies there.

A file holds what the page plays. Of each picture recording of the stretch the same MP4 file is made
as for the page, with the same sound under it, and these pieces are joined in their order by
copying, so no picture is encoded anew. A second that two recordings both hold comes twice, as it is
played twice, and where nothing was recorded the file has a cut. With a file goes a list of its
pieces: the second at which each one begins, and the moment that it shows there.

A picture that is copied can be cut at a key frame alone. So a file begins with the last one at or
before the moment that was asked for. A stretch whose first moment lies more than ten seconds behind
one is refused, with the two nearest moments from which it can be asked for.

No file shows a moment from after its stretch. x264 stores some pictures ahead of those that are
shown before them, and copying goes by the order in which they are stored. So the copy of the
picture stops in front of the first one from after the end, and that of the sound at the end itself.
The last picture can therefore stand longer than it did: by some tenths of a second, and by three
seconds in the worst case that was measured.

The pieces follow each other by the length of their sound. Its encoder puts a frame of its own in
front of it, which a player leaves out where a file begins and plays where a piece begins inside
one. With the pieces laid by the length of their pictures, the sound fell behind by 13 milliseconds
at every border, in Chrome and in Firefox.

A file has one description of its picture. A new file begins where the size of the screen, the
encoder or anything else in the form of the picture changes, so a stretch can come as several files.

A build of four hours takes minutes, and the server goes on taking recordings meanwhile. Before each
piece and before each join whoever asked for the files is told how many bytes are written next, and
can refuse them. Every program of a build is ended with it: once nobody waits for the files any
more, once a piece takes longer than two minutes or a join longer than half an hour, once the files
take more room than they were given, and where JobOS itself fails.

A download is a row in the index that says where it stands: it waits, is being built, is ready, has
failed, was canceled, or is being removed. Beside it stand the names of the recordings that it is
made from, by which a deletion finds it ([Deleting a stretch](#deleting-a-stretch)). They are looked
up when it is asked for and anew when its build begins, and no other recording is read. Before a
person asks for one he is told what its files would hold: when they begin and end, how much room
they take, and what of the stretch is in none of them, with the reason. What the asking would refuse
is refused there with the same sentence: a stretch of less than 20 seconds or more than four hours,
one that several computers recorded, one without a picture, and one that cannot be cut near its
beginning.

All downloads take 10 gigabytes together at most, or as many as `downloads_gb` says. With `0` none
is built. A row counts with all that its build can take, a little more than twice what its
recordings take, until it is ready, and with its files from then on. The sum is taken in the
transaction that adds the row, so two that ask at the same moment cannot both have the last room.
The reserve for recordings (`min_free_gb`) stays free beside that ([Archive](#archive)): the server
looks at the disk when a download is asked for, before each piece and before each join, and a build
that would take from the reserve ends. A lower limit deletes nothing, and neither does the limit of
days for video, because somebody asked for this copy.

The finished files lie in `jobs/<job>/downloads/` in the data directory, and each build has a
directory of its own beside them. The files are written to the disk and moved to their place before
the row says that they are ready. That a download goes is written down before the first of its files
is removed, and its row goes last. So a server that is killed at any moment leaves no copy that
nobody knows of. One that starts removes the directories of builds and every file that no finished
download names, before it answers anybody, and builds again what was being built. In that directory
it leaves alone what does not have the name of such a file. A file that Windows does not let go of
is tried again every minute, and its bytes count until it is gone. A server that ends does not wait
for a build: it ends its program, and the next server begins that download anew.

A browser sends no key with a link. So it gets a file with a pass: 32 random bytes that are good
once, for a minute and for this one file. They stand in the address, and the server keeps their
SHA-256 in memory beside those of the tickets. The address takes nothing else, and is answered only
for a browser on the server's own computer. A pass that was used, is too old or was never given, a
download that was deleted since and a file that cannot be opened are all refused with one sentence,
which tells nobody what is there. The server's log is written without the pass.

`jobos server download save` copies the files for the account alone, because they are recordings of
a screen. It writes a text beside each that says which moment every piece shows.

## Install and upgrade

The install scripts, `install.sh` for Linux and macOS and `install.ps1` for Windows, install JobOS
as a uv tool, and uv itself first where it is missing. uv keeps a tool in an environment of its own,
in a directory of the tool's name under its directory for tools, with a receipt of what the tool was
installed from, on which Python and with which packages beside it. The scripts name the Python from
the first install on, so that the speech recognizer can be added later without a change of Python
([Meetings and transcripts](#meetings-and-transcripts)).

The scripts install JobOS from the packed archive of the repository's main branch, which the code
host gives at one address. uv fetches a Git repository with the `git` command and an archive by
itself, and a new Windows computer, a Mac without Apple's developer tools and a Debian desktop as
its installer leaves it have no Git. The address stands in both scripts and in the package, where
the line that installs the recognizer falls back on it, and a test holds the three equal.
`JOBOS_SOURCE` names another source, whatever uv takes: a directory, an archive, or a Git
repository, for which the computer needs Git.

Where a script finds uv's directory for JobOS and `JOBOS_SOURCE` names nothing, it brings the
installed JobOS up to date with `uv tool upgrade jobos --reinstall-package jobos`. That goes by the
receipt and so keeps the source, the Python and what was installed beside JobOS; a JobOS that came
from a Git repository is fetched with `git` again. The last two words of the command are there
because every commit carries the same version of the package until a release changes it: for an
archive uv fetches the newer one, takes the installed JobOS for it by its version, and leaves the
older code in place. With them uv installs the package of JobOS anew, and no other.

`uv tool install` with a source writes a new receipt and removes what its command does not name. A
script runs it for a first install, where `JOBOS_SOURCE` names a source, and where the upgrade
failed, always with the same two words. After a failed upgrade it names the public archive and
installs from there, whatever JobOS had been installed from. Before that it has read in the old
receipt whether anything was beside JobOS. If so, it says at the end that this has to be installed
again, and names `jobos words install` for the recognizers. uv does not install over a
damaged environment, as one is that it could remove in part only. A script therefore asks the
installed `jobos` for its version before it installs over it, and adds `--force` where there is no
answer. It does not where there is one: with `--force` uv removes the environment before it builds
the source, and a source that does not build then leaves nothing installed. Whether JobOS is
installed is read from uv's directory for tools and not from a `jobos` on the `PATH`, which can be
another program's.

A package that somebody has added, as a pass or an engine of their own, is for the installed JobOS
to name. The script hands it the receipt of the JobOS before in the variable `JOBOS_RECEIPT`, and
asks `jobos update --removed`, an option that the help leaves out. The answer has the names and one
line for uv, which gives it every package as it was given before (`engines.removed`), the
recognizers among them, because uv removes again what a later install does not name. It stands in
front of `jobos update --finish`: on Windows uv can put nothing beside a JobOS that runs. There is
no line where the receipt has an entry in a form that JobOS does not know, or an index or a
directory in which uv was told to find packages. Without that uv would take each from the public
index, where a package of that name can be anybody's. A JobOS that is older than the option refuses
it, and the script then speaks of the recognizers alone.

uv can leave a JobOS that runs without its receipt, as where it was forced and could not write the
command. To uv the command is another program's from then on: it installs nothing over it, and
removes the environment that it has just made. So a script adds `--force` there too. `jobos update`
cannot upgrade such a JobOS. It knows it by its place, the directory `jobos` where uv keeps its
tools (`about.in_uvs_place`), and names the install line. While JobOS runs, `install.ps1` names
`jobos update` as the shorter way only where the receipt is there.

On Windows uv can also remove all of JobOS but the command, where that runs while uv works
([Updating](#updating)). `install.ps1` adds `--force` in that case as well, and ends as after an
install over a JobOS that was there. It looks into uv's directory for commands alone, and takes only
a `jobos` that gives no version for what is left of JobOS. One that does is that of another JobOS on
the account, and uv refuses to replace it. The other systems let uv remove a command that runs, so
`install.sh` has no such step.

A script restarts nothing. A server and a recorder that run go on with the code they loaded, and the
server with the page that it was started with, although the files under them are the newer version's
by then, and a program that they start afterward, such as the one that makes a transcript, already
runs from those files. A script asks the installed `jobos` for its version before it changes
anything and again at its end. Where the two are the same and name a commit, it says that JobOS was
up to date already. Whenever JobOS was installed before, a script ends with `jobos update --finish`
as the line to run now. That command brings the rest in line and names what does not run
([Updating](#updating)), and a person can have ended what ran: on Windows the script asks for it. An
install from a clone, or from a copy of its files, has no commit in its version. Two states of such
a source cannot be told apart, so a script takes them for different ones there. No script names a
logout, because on Linux logging out and in leads to the newer version only once systemd has ended
the account's units: never for an account that lingers, and for any other by default ten seconds
after the last logout, so whoever logs in again sooner goes on with the older version. A script does
not build the helper application for macOS ([Capture per system](#capture-per-system)) either.

`jobos --version` and the first line of a server's log name the first seven characters of the commit
after the version. The server and the recorder each write the same under the key `jobos` into the
file in which they say that they run: the server into its state file, and the recorder into its
`status.json`, which `jobos client status --json` prints. So the installed JobOS can be compared
with the server and the recorder that run (`jobos/about.py`). `jobos server autostart status` does
it for the server and `jobos client status` for the recorder. Where the two differ, the command
names both, and the commands that start the role again from the installed one. After an install from
a Git repository the metadata of the installed package holds the commit. After an install from an
archive the metadata holds an address alone, and the archive carries its commit itself:
`jobos/commit.txt` holds the placeholder `$Format:%H$`, `.gitattributes` gives it the attribute
`export-subst`, and `git archive` and the code host put the commit in the placeholder's place when
they pack the tree. An install from a clone has neither and shows the version alone, and an archive
that a person unpacked and changed still names the commit that it was packed from. The version that
a server gives to a client, and the one that a client reports of itself, stay the version of the
package.

On Windows a program that runs cannot be replaced. Where uv has to make the environment anew under a
running server, recorder or icon, it removes it in part and stops, no `jobos` command is left, and a
recorder that still runs records nothing. `install.ps1` therefore looks for programs that run from
the tool's directory before it changes an installed JobOS, changes nothing where it finds one, and
names `jobos update`, whose window ends what JobOS runs and starts it again. It also names the steps
for the install line itself: end the three and close every agent that has the tools of `jobos mcp`,
run the install line again, and start again what ran before, because a computer can have the
recorder or the server alone. Each command stands there with the path of `jobos` where PowerShell
does not find it by its name, as in the window of the first install. A program
whose path Windows does not tell, as one of another account, is passed over. An agent that has the
tools of `jobos mcp` keeps such a program running for as long as it is open.

Where Smart App Control is on, Windows runs a program only if Microsoft's service takes it for safe
or a certificate that Windows trusts has signed it. Nobody has signed the Python that uv fetches,
and uv writes `jobos.exe` anew on each computer. So `install.ps1` reads the state of it in the
registry. Where it is on, or in the evaluation after which Windows can switch it on by itself, the
script installs JobOS on the Python of python.org, which is signed, and has winget bring that one
where the computer lacks it. Whatever JobOS starts by itself it starts with that Python and `-m`.

What is left is the command that a person types. Where the protection is on and uv has just written
`jobos.exe`, `jobos/app_control.py` puts two files that are no programs in its place: `jobos.cmd`,
and `jobos` for the sh of Git Bash. The script runs that module, and so does `jobos update
--finish`. That one goes by the time at which the file was written, which the journal of the update
notes before uv begins, because each start that Windows refuses shows the person a window. In the
evaluation the program stays and is started once: Windows keeps to what it has decided about a file,
also after it has switched the protection on. A `.cmd` file [has a
price](docs/install.md#smart-app-control), so on every other Windows `jobos.exe` stays.

### Updating

uv replaces the files of the package and nothing else. `jobos update` (`jobos/update.py`) does the
rest as well. It has uv make the installed JobOS the newest, and then brings what runs, and what was
made or copied from an older one, in line with what is installed. The second half is a command of
its own, `jobos update --finish`, for after the install line and for an update that broke off.

The command first looks and changes nothing: where uv is, whether uv keeps a receipt for this JobOS,
and for the server and the recorder whether each runs, from which JobOS, and whether its entry
started it. It says what it will end and start, and writes that into a journal, `update.json` in the
state directory. On a disk that is full it cannot, and says so before anything was ended. It ends
and starts what an entry started and nothing else. A role that a person started has their terminal,
and only they can start it there again. No entry is made where there is none, and one that is
switched off stays so. Wherever the command ends, it names each role that is to run on this computer
and does not, with the one line that starts it. That is one whose entry starts it at login, the
recorder of a paired computer, and the server that such a computer has of its own.

On Linux and macOS uv runs next, and then the process becomes the installed `jobos update --finish`
(`exec`). No step is done by a mix of two versions that way: the older JobOS ends no role, so that a
uv that fails costs no recording, and it reads nothing of its package once uv has begun. The
installed one is started with Python's option `-P`, so that a clone of JobOS in the current
directory is not taken for it. Where uv fails, the command asks the installed JobOS for its version.
If it answers, the command names itself for when there is a network, and otherwise the install line,
with `wget` where there is no `curl`. uv upgrades from the source that JobOS was installed from, so
a JobOS from the archive of one commit stays at it. The second half says that, and names the install
line with the archive of the main branch as its source.

The second half ends each role that its entry started and that is not known to run from the
installed JobOS. It opens the server's records, which brings them to its schema, builds the Mac's
helper application again where it is not known to be made from the installed sources, writes anew
each entry that is not as this JobOS writes it, starts what was ended, the recorder first, and gives
the plugin's files to each agent on JobOS's list. An agent that was given JobOS before there was a
list is known where it is Hermes's default one and its settings name the token file of this JobOS.
The entries of [`jobos connect`](#entering-a-job-into-an-agent) name the Python of the JobOS that
made them, and each that does not start the installed one is written anew.
Where the installed extension of GNOME is not that of this JobOS, it is replaced before the recorder
starts, which would do the same and say nothing. GNOME loads the new one at the next login. So the
command says at its end that one is needed, if the extension is in use in this login.
An install over JobOS that is no upgrade has removed the recognizers, and everything else runs as
before. So where the server's records have words that were read and nothing reads any now, the
second half says that and what brings them back. It asks nothing and installs nothing.
Where the application is to be built, the server starts before the build and the recorder after it.
What macOS has to be asked about the new application is asked last, when both run again and the
journal is gone: the command waits minutes for a person then, and whatever ends it meanwhile leaves
nothing undone but the answer. Without a terminal it waits for nobody, because an agent's tool ends
a command after a while. The application outlives the command: macOS leaves its question about the
microphone on the screen when the program that asked has ended, and only that program asks about the
screen after the answer. So it waits for that answer without a limit. A recorder that macOS keeps
from the screen at the end is named with what to do, and the status is 1 although the update is
finished. SIGTERM and SIGHUP end the command as a Ctrl-C does, but uv is left to finish: it takes
the old package away before the new one is there.
The moment at which a role is ended is written into the journal before it is told to end, so a role
that an update leaves behind is known to be the next one's to start. A step that fails is said, and
the later ones are taken all the same. The server alone waits: it is not started on records that
could not be opened. The records are brought to the newer schema also under an older server that a
person started and that goes on, as every command of the installed JobOS does that opens them. The
journal goes when nothing failed, and every step can be repeated.

Two JobOS are told apart by the commit in their versions. After an install from a clone there is
none, and each update starts the roles again. For the helper application `helper.json` in the state
directory holds a digest of the sources that it was built from and one of the program that came out.
Only an update writes that note. An application that it does not fit is built again, and a recorder
is ended for that also where it runs from the installed JobOS already. Where Apple's tools for a
build are missing such a recorder goes on, and beside one that a person started nothing is built.

With `--copy-records` SQLite copies the records before the installed JobOS opens them, under a
temporary name first and then as `server.db.before-VERSION`. Where the copy cannot be made, records
of an older schema are not opened and the server is not started. No other update makes a copy,
because records can be large.

Windows does not replace a program that runs, and the command, the server and the recorder all run
from the directory that uv has to replace. So there the command opens a PowerShell in a window of
its own, with the lines given as a command, because a computer can be set up to run no script files.
Where JobOS was installed from an archive, the command first has uv install the newest one into a
directory that it deletes afterward. uv keeps what it has built for that, so a network that is away
or slow costs no recording: the command ends there, with everything running. Where the newest one is
of the commit that is installed, the command takes the second half itself, ends nothing that runs
from that JobOS and opens no window.
Once the window has shown that it runs, by a mark in the state directory, the command ends the roles
that their entries started, and ends itself. For a JobOS from another source it does so also where
uv will then find nothing newer. The window waits for that, gives whatever else runs from the
directory a minute to end, and has uv upgrade only if nothing is left there: with `--offline` from
what uv has kept, and once more with the network where that fails or nothing was fetched before.
What was installed beside JobOS stays as it is with `--offline`. The window starts `jobos update
--finish` in every case. Where the command finds at its
start that a person started one of the two roles, or that another program runs from the directory,
such as the `jobos mcp` of an open agent, it changes nothing and names it.

A command that begins while uv works would have `jobos.exe` open and the Python of the tool. So the
window holds a file open from its first line until uv is done, the mark by which the first command
knows that it runs (`jobos/update_window.py`). Every command looks at the mark before it loads the
rest of JobOS, does nothing where the window holds it, and says so with status 1. The look is an
attempt to remove the file. Windows refuses that while a program has it open, and closes the files
of a program that ends, so a mark that is left over from a window that was closed, or from a
computer that was switched off, is removed and holds nobody back. The number of the window's process
would not tell as much, because Windows gives a number out again. On Linux the look took 7
millionths of a second, and a command that does nothing for it had ended after 30 ms, where `jobos
paths` took 190. The window lets go of the mark whenever it asks the installed JobOS for anything,
which looks at the mark too, and before the finish: a recorder that runs again can be paused. Where
a policy of the computer keeps PowerShell from .NET, the window writes the mark and cannot hold it.
A command with another `JOBOS_HOME` than the window's looks at another file and goes on.

A command that has looked right before that can still be in uv's way, and so can a program that
looks at every new file. Where uv makes the environment anew, it stops in the middle of removing it
at a Python that runs. Where it cannot remove `jobos.exe`, `uv tool install` says that the command
exists already and removes the environment, and with `--force` it leaves one without a receipt,
which it takes for no installed tool from then on. So where uv has failed, the window looks for the
receipt and asks the installed JobOS for its version. If either is missing, it waits as before and
has uv install JobOS with `--force`, three times at the most and five seconds after each failure. An
upgrade needs the receipt. In its place uv is told to install what the receipt and the metadata
named before uv began: the source with its extras, and each package beside JobOS.

An account can also have two installed JobOS, each with a Python of its own and mostly with one
home, as two that uv keeps in two directories. An entry is the other one's where the Python that it
names is not the one of this JobOS, is there, and says that it starts a JobOS. uv makes the Pythons
of its tools links to one file, so two of them are told apart by the directory in which each link
lies. A role with such an entry is neither ended nor started, and what belongs to it stays as it is:
with the server its records, which an older JobOS could not open afterward, and the plugin of the
agents, and with the recorder the Mac's helper application, about which macOS would ask again. The
command says so, with the path of that Python and the line that takes the role over. An entry whose
Python is gone or has no JobOS is nobody's and is written anew, as after JobOS was installed anew in
another place. The same rule (`update.of_another`) holds for an entry in the settings of an AI agent
([Other agents](#other-agents)): one home has one list of them, whichever JobOS made them. An older
JobOS does not know whose an entry is, and on Windows the first half of an update, which is the
older one's, ends the roles. So a role of the other JobOS that an update has ended is started again
by its entry as that stands, and runs from the other one as before.

A second copy of JobOS on the account ([Start at login](#start-at-login)) runs from the same
installed files. An update replaces them for both copies and brings the one that it was run for in
line. `jobos --home DIR update --finish` does that for the other. On Windows the roles of the other
copy are in the way as any other program is.

An installed JobOS can look for a newer one (`jobos/newer.py`), once a person has agreed to it. The
look asks a server that is not theirs, so nothing but a person's yes switches it on: `jobos setup`
asks last and `jobos update` asks at its end, both at a terminal alone, and `--yes` counts as no
answer. The answer is `look.json` in the configuration directory, which only a command writes. What
the last look found is `newer.json` in the state directory, which only a look writes. In one file a
look that ends as the person switches it off would switch it on again.

The server and the recorder each ask from time to time whether a look is due, which is 24 hours
after the last one. Both read the same file, so whichever finds it due makes the look for the
computer, and neither has to know whether the other is there. The wait between two such passes is
drawn anew each time, from a minute to an hour. GitHub allows an address 60 requests an hour, and
the computers of an office have one address together and start at the same hour. A look is written
down before the request goes out, so a program that is ended in the middle does not ask again on
the same day.

A look is one request to GitHub for the newest commit of the main branch, the same from every JobOS
([What JobOS asks GitHub](docs/privacy.md#what-jobos-asks-github)). It waits ten seconds at each
step, follows no redirect and takes at most 100,000 bytes. Where a proxy is set for such an address,
it goes through that one. Where that speaks SOCKS or TLS itself, which Python cannot, nothing is
asked, since whoever set it can want GitHub not to learn the address of their network. Of the answer
it uses the commit and its date alone, and only in the form that GitHub gives them, so no other text
from there reaches a terminal or the page. Whatever else comes counts as no answer. Every JobOS is
0.0.1 so far, so a newer one is known by its commit, which is another one than the installed.

Only a JobOS from the archive of the main branch looks, as the install line brings it. To any other
`jobos update` brings what the place has that it came from, and a line on the newest commit could
name a command that does not bring it. What a look has found is held against the commit that was
installed then, so `jobos client status` and the page stop speaking of it as soon as an update has
taken its place, and not with the next look. A look without an answer keeps what an earlier one has
found, and notes since when none has got one. After seven days the status says that: a person would
take silence for the word that there is nothing newer, and it can last for good. No tool of an
agent says anything of all this, because whether to update is for the person to decide.

### The recognizers

`jobos words install` (`jobos/words.py`) puts the recognizers for the screens and for calls beside
JobOS. The setup does the same after one question, in a thread, while it goes on. What is installed
is what the line for a person names (`engines.line_for`), with every package that uv holds beside
JobOS already. Where uv did not install this JobOS, where its receipt or the source of JobOS cannot
be read, and where JobOS runs on another Python than 3.13, the reason is said and the line is
printed (`engines.hindrance`). Where uv has lost its receipt that line has `--force`, without which
uv would remove JobOS and install nothing ([Install and upgrade](#install-and-upgrade)). Everywhere
else JobOS names the command and not the line (`engines.told`).

There are two steps, because uv links the packages into the environment one after the other and
writes its receipt last. An install that is cut off in between leaves some of them there. They can
be imported, and a server would take them for a recognizer.

1. uv lays the packages out in a directory of JobOS's own, with `uv pip install --target`. Each
   recognizer is tried from there in a process of its own: the one for the screens on the picture
   that JobOS brings, the one for calls on a second of silence, for which its model is fetched. This
   step can be ended at any moment. The directory goes then, and so does each file of the model that
   has not arrived whole. An install that was killed leaves its directory, and the next one removes
   it. A lock on the file `words.lock` tells the two apart, and keeps a second install from beginning
   beside one that works.
2. uv puts the packages of what works beside JobOS out of its cache, and asks the network only where
   that fails. Ctrl-C does not end this step, which took 40 milliseconds on Debian 13. The
   recognizers are tried once more as they are now, because another package beside JobOS can bring
   another library.

Packages that can be imported and that the receipt does not name are what an install left that was
cut off all the same, as by a loss of power. They are installed again.

The second step names the Python of the environment by its path. The line for a person has 3.13 in
that place, and uv can take another Python for that number than the one that the environment was
made from. Then it removes the environment, below a JobOS that runs, and makes a new one. That was
seen in two cases. On Windows, uv knows the Python that it fetched for the install of JobOS under
another path afterward. On Debian, a Python that uv fetched later went before the system's one, on
which JobOS had been installed.

On Windows the window of an update takes the second step ([Updating](#updating)), with other words
for uv and with a command of JobOS to run at its end (`update.Beside`). Before anything is fetched
the command asks the lock, because the programs of another install run from the directory of JobOS
too. It then looks for what the window could not end, and for Microsoft's Visual C++ runtime, by the
file `msvcp140.dll` among the system's: the error of a library that cannot be loaded comes only
after the fetching, and in the language of the system. winget installs the runtime after a yes to a
question of its own, in the person's terminal and with nothing accepted for them.

The server forgets who is signed in to its page when that window ends it. A person who has looked at
the first picture on the page during the setup would find it signed out a minute later. So the setup
gives the command at the end of the window one more word, `--page-again`, and the command has the
browser open the page of the day once the server answers (`_open_page_again` in `jobos/words.py`).
It does so only where the install has come out well, and a page that does not open is no failure of
that. The word stands in the lines of the window alone. `jobos update --finish`, which a person
types after a window that was closed, starts again what was ended and opens no page.

A server is told nothing of all this. It looks for a recognizer for calls every two seconds, and for
one for the screens every twenty while none is there (`text_pass.IDLE`). The look asks whether the
files of the package are there. It starts no process and imports nothing.

The amounts that the command names were measured for each system and are written down beside the
names of the packages (`words.MEGABYTES`). They are said as they are and not looked up, because uv
tells what it fetches only while it does.

### Rights of files

On Linux and macOS a program of JobOS sets its umask to 077 before it makes a file
(`programs.close_files`, which `jobos.cli.main` calls). So its files are closed to the other
accounts of the computer also in a directory that is open to them. A person can have made one of the
three directories beforehand, or have put a link to another disk in its place, and the usual umask
of 022 then left the records and the recordings readable by everybody.

What JobOS starts takes the umask over, which is meant for ffmpeg, the recognizers and the passes.
Hermes, uv, the command of another agent, a browser, the line that installs what is missing and a
program that is started with `jobos server env run` get the umask of the person back
(`programs.of_the_person`), because their files are not JobOS's. For that line it matters the most:
`sudo` adds the umask that it finds to its own, so what a package makes while it is installed would
be closed to every other account. The umask of the person is the one that the first program of JobOS
has found. It goes on to the next in the variable `JOBOS_UMASK`. The plugin runs in Hermes's process
and leaves the umask of that alone: it gives its files, or the directory that it makes for them, the
rights itself.

When the server or the recorder starts, it looks at the three directories
(`own_files.close_to_others`). In one that is open to others it closes what stands at the top under
a name from the table of `jobos/own_files.py` and belongs to this account, and its log says how many
files and directories that were. An earlier JobOS has made them. Nothing has to be done below a
directory that is closed. The three directories themselves stay as they are, and so do a link, the
settings that a person writes, what the passes keep and what the table does not know. An access list
beside the mode of a file is not looked at.

The ring can be in another place: the recorder's settings name one, or `ring` in the data directory
is a link to it. A person has made that directory and can have other things in it. The recorder
closes its own recordings and files there (`own_files.close_ring`) once it has claimed the ring, at
its start and when the disk is there again, which is often some time after the login. The directory
stays as it is. On a disk that has the format FAT or exFAT, Linux says yes to a change of the rights
and makes none, so the log counts only what is closed after that.

On Windows a mode says nothing, and a file has its rights from the directory in which it is made.
Python makes a directory with the mode 0o700 there so that it takes none from the one above it: the
system, the administrators and the account have all of them, and so it is below. It does so since
3.11.10, 3.12.4 and 3.13. A folder that a person copies to another place does not keep that, and an
older Python has not done it. At the top of a disk every account can read and change what is copied
there. So the same look at a start asks Windows who is granted something in each of the three
directories (`jobos/windows_rights.py`). Where that is anybody else, one call of `icacls` leaves the
rights to those three, by the numbers of the accounts, because their names are in the language of
the Windows. The files below have them from the directory. The log says so, and `jobos client
status` does once, from the note `closed.json`. Where a disk keeps no rights, the log has a warning
at each start. The directory above the three is never touched.

A ring in another place has the rights of that place on Windows, whoever has made its directory. It
is closed in the same way where nothing but JobOS's files is in it. With other things in it the
directory keeps its rights, because those things are the person's, and the log has a warning at each
start.

### Where programs are looked for

On Windows a program that is named without its directory is looked for first in the directory in
which somebody types, by Windows and by Python alike. Whoever can put a file into a folder, such as
that of the downloads, would have it started there under the name of ffmpeg or uv. So
`jobos.cli.main` sets the variable `NoDefaultCurrentDirectoryInExePath`, at which Windows looks on
the `PATH` alone, for itself and for what it starts. Python goes by that variable since 3.12 only,
and JobOS looks for its programs itself (`programs.which`). A program that is started with `jobos
server env run` does not get the variable, because what that one starts is the person's.

### Removing

`jobos uninstall` (`jobos/uninstall.py`) looks first and changes nothing. What it finds is one
value, the plan, from which it prints and by which it removes. A person is asked once about JobOS
and once about the data, and nothing but a yes to the second question or `--delete-data` removes a
recording, a record or a setting. Where nothing of what is there can go now, nothing is asked. The
plan opens the server's records only where no server of this home runs and no log is beside them,
because SQLite can write beside a database that it only reads.

What goes from the three directories is what JobOS writes there, by the names and forms of names in
one table (`jobos/own_files.py`). One walk makes a list of what is there and gives each file a
class: the working files and the pairing go with the first yes, the recordings, the records and the
settings with the second, and what the passes keep never. A file that fits no name of the table, and
a link or a junction with what it leads to, are the person's: they are named and stay. So is what
lies beside the three in the directory around them, which has JobOS's name on macOS and Windows.
The plan, the second question, the removal, the summary and each line for the shell are made from
that list. A directory goes when JobOS has made it and it is empty. Some directories are filled by
another program, such as the reader's session in the browser. Their files go under any name, unless
something that stays is among them. Outside the three directories everything goes by a name from a
list, matched whole, and of the places that the recorder's settings name there only the recordings,
on the second yes. The pictures of an agent are in the temporary directory that Hermes gives its
tools, below the agent's home. They go or stay with the plugin, because only the plugin has ever
removed any. The certificate of a Mac is among the working files. macOS deletes its keychain before
the files go, which takes it out of the account's list of keychains as well. That removes the
directory whole, so it is asked for only where all that is in the directory goes. An ffmpeg that
JobOS has fetched itself is among them too, and has a row of its own because of its size.

An entry in the settings of an AI agent goes by the list that JobOS keeps of them, as long as the
settings have it as the list does ([Other agents](#other-agents)). One that the person has changed
stays. So does one that starts another JobOS with the same home, and the list stays for that one.
An entry that cannot be taken out keeps the tool, as everything does that could not be removed.

The steps have an order in which each still finds what it needs. The recorder ends first. It makes
no last pass, because that takes what the server has out of the ring and can take longer than the
command waits. The command delivers in its place, and the computer leaves its server. Then the
server of this home ends, unless the computer is still paired with it: the last delivery and the
leaving need a server that answers. What is shared follows, the plugin leaves the Hermes agents, the
entries of `jobos connect` leave the AI agents, the files go, and last the tool, which is what a
further run goes on with. A step that fails is noted, and what depends on it is not done. A recorder
that does not end keeps the computer paired. The command starts no server: where somebody has ended
the one that the computer is paired with, the plan says what it does not do then. What stays because
a directory takes no change is said once for that directory, with the line that goes on. Where a
recording outside JobOS's directories stays, the recorder's settings stay as well, because nothing
else names the place.

While the recorder ends, the command holds a lock (`ring-kept/recorder.lock` in the state directory)
at which the uploader looks, so nothing leaves the ring. The recorder asks for it once, before it
waits for its uploader, because that can take longer than the command holds it. The system gives the
lock up when the command ends, however it ends, so a command that is killed leaves nothing that
would keep a later recorder from delivering. Where the lock cannot be made, a recorder whose
recordings stay is not ended at all.

What the server did with the last recordings is told by the pass that offered them
(`uploader.Pass`), which the command hands in. So it is known as well where the pass ended early,
where the server has deleted the time of a recording, and where a full disk kept the pass from
noting what had arrived.

While a role of this home runs, or it cannot be told whether it does, or something is there that can
start it at login, its three directories stay, but for what ending the pairing takes. An entry at
login is known by the command that it runs, not by its name alone: one of this home that somebody
made by another path to it holds the files, and one that runs something else is the person's. The
recorder is looked for in the ring that it has claimed ([The ring](#the-ring)), so one that waits
for a ring on a disk that is away is found as well. Before the files go, and once more before the
summary, the command looks for its roles again: an agent can take minutes. What it had promised and
could not do is said there, and the status is 1.

A recording that a deletion covers is delivered by no step. The list of deletions stays as long as
something that it covers is on the computer or can be, on a disk that is not attached or in a ring
whose place is not known. That is so after a yes to everything too, and for a deletion that was
finished, because a disk can bring a recording back. Where the list itself or the recorder's
settings are on a disk that is away, neither is taken for one that is not there. That holds for
every pass of the recorder and for each command that asks for the list (`deletions.entries`).

Several copies of JobOS on one account share the tool, on macOS the helper application, the
temporary directory and the reader's session in the browser. Before each of these is removed, the
command looks for another copy's entries and for its programs: in `/proc` on Linux, with `ps` on
macOS and through PowerShell on Windows. Where the command line of a role names no home, the
environment that it was started with tells it. macOS shows that of one program at a time, so `ps` is
asked again for the number of each such role. An environment can have secrets in it: nothing of the
answer is used but the home, and no other program is asked for. Windows shows none. A role whose
home the system does not tell counts as another copy's unless this one wrote its number down and the
list shows a role of JobOS under that number. The plan then names it by that number, and not as the
copy without `--home`, unless that one wrote it down. Where the system gives no list, another copy
is taken to be there. A copy can have been installed as a tool of its own, in other directories of
uv. The command does not look that up, and the tool stays for such a copy too.

Two JobOS can also have one home, each with a Python of its own. Whose a role is follows the rule of
`jobos update`: where the entry for a role of this home starts the other JobOS, the role is that
one's, and the home is in use by it. The plan then holds what this one has alone: the roles that its
own entries start, its entries in the settings of AI agents, and the tool. All the rest is named as
what stays, with the path of the other Python: its role, its entries in AI agents, the three
directories with the pairing and the data, the plugin in the Hermes agents, and what every copy
shares. No answer and no option deletes any of that. The removal of such a home is a short one of
its own, which ends those roles, takes those entries out and lets the tool go. The other steps are
not part of it, so none of them has to ask whose something is.

A program cannot remove the environment that it runs from and then say so. On Linux and macOS the
command prints its summary and goes on as a shell, which runs `uv tool uninstall jobos` and says at
the end that JobOS is removed. The summary is out of sight by then in a window of ordinary height.
On Windows the command leaves that line to the person. The uv that removes the tool is the one that
the command found and asked when it made the plan. The command gives uv the directories in which uv
keeps this JobOS (`about.tool_places`), whatever the terminal names, because another JobOS can be in
the usual ones. A line for the hand names them where uv would look elsewhere. uv removes the
environment whole, so the tool stays where that environment and one of JobOS's directories, or the
ring, are one in the other, and where the running JobOS was not loaded from it. The summary comes
before the last step and says so.

## Hermes

JobOS reaches the agent through a Hermes plugin (`jobos/hermes_plugin`, which `jobos hermes
install` copies into an agent's `plugins` directory). It uses only what Hermes documents for
plugins:

| JobOS needs | Hermes provides |
|---|---|
| The agent can look things up in a job | plugin tools (`register_tool`) |
| The person can ask for something by name | plugin slash commands, usable from every Hermes application and messaging channel |
| Pages for the timeline, meetings and tasks | plugin routes and panes in the Desktop app and the Webapp |
| Model calls outside a chat (for example to summarize a meeting) | the plugin model interface, which uses the provider and sign-in of the profile |
| A queue of tasks with priority that agents work through | the kanban board |
| Recurring work | cron jobs |
| A message to the person's phone | Hermes's own messaging gateway |

One Hermes profile serves one job. The plugin in that profile is configured with the job's name and
answers for that job only, so an agent that works for one job has no tool that reaches another.
Profiles of one operating-system account are separate by arrangement, not by a security boundary:
anyone who needs jobs to be unable to reach each other's data runs them under separate accounts or
machines, which is also what Hermes advises for its profiles. `jobos hermes install` asks before it
takes an agent from the job that it works for, and names the two commands that give the other job an
agent of its own. Without a terminal it changes the agent and names them for the job that has none
now.

The plugin talks to the server's owner API on loopback and refuses any other address. It reads
where the server listens from the state file of the running server, and says that no server runs
where the file is missing or names a process that has ended. Before it sends the owner token, it
asks the listener there to show that it holds the token
([Listener and tokens](#listener-and-tokens)). It takes the token only from a file that holds
one line shaped as a token, and where the file holds anything else, the sentence about it quotes
none of it: what a tool answers goes to the model. The server does not import Hermes and can run
without it; what is left then is recording, the archive, the command line and the server's own
page.

The job is the plugin's setting `job`, which holds the job's short name. Hermes's command that
writes a setting stores a value that reads as a number or as a switch as one, so `jobos hermes
install` writes a short name such as `007` or `off` in double quotes, which Hermes keeps as text
with its quotes. The plugin takes one pair of quotes off wherever it reads the setting: in the
tools, in the section of the system prompt and in a sentence that names a command to the person.
A setting that holds no text names no job: a tool says so, with the command that writes the name
as text, and the section is empty.

Of the table's rows, three exist: the tools, one piece of recurring work, and the message with which
that work ends. The tools are `jobos_computers`, `jobos_timeline`, `jobos_activity`, `jobos_search`,
`jobos_screen`, `jobos_meetings`, `jobos_said`, `jobos_transcript`, `jobos_recall`,
`jobos_remember`, `jobos_add_statements`, `jobos_work`, `jobos_name_work`, `jobos_tasks`,
`jobos_settle`, `jobos_calendar`, `jobos_keep_week` and `jobos_outcome`. Those that write are
`jobos_remember`, `jobos_add_statements`, `jobos_name_work`, `jobos_settle`, `jobos_keep_week` and
`jobos_outcome`: through the owner API the first writes notes of the job, the second new statements,
the third what the time of a day went to, the fourth what comes of a message that asks something of
the person, the fifth the week of the person's calendar and the sixth what came of a task that they
handed to the agent, and none of them anything else. The others read what the server has and change
nothing there.
What a tool returns becomes part of the agent's conversation, and so it goes to the model provider
that the profile uses, as everything does that an agent reads.

`jobos_screen` answers with the path of a picture, which the agent opens with its own image tool.
The file is written into `jobos-screens/<job>/` in the temporary directory, and Hermes sets that to
one of its own for its programs. Each picture that is written removes those of the job that are
older than a day. While the person gives agents no pictures, the tool says so, and which tools have
the words. Every request of a tool names the agent, for the list of what agents have read
([What agents have read](#what-agents-have-read)).

Every tool that takes or gives a time asks the server for the job's clock, once in a call, and
`jobos/hermes_plugin/clock.py` makes a clock of the answer. That says in numbers from which moment
on which offset holds, so the plugin needs no database of time zones, which the Python that Hermes
runs in can lack. The module has the rules of `jobos/server/clock.py` a second time ([A job's
settings and its clock](#a-jobs-settings-and-its-clock)), and a test holds the two to each other at
every quarter of an hour around changes of a clock. Nothing is kept from one call to the next,
because a person can change the zone while a chat goes on. Where the job has no zone, where the
server does not know its rules and where the server is older than the question, the tools go by this
computer's clock, and `clock` in an answer says which of the four it is. A tool that cannot learn
the clock goes by no other one instead: it says why, and `jobos_remember` has written nothing then.
Today is the date of the server's time by that clock, also for the record of a day.

`jobos_activity` and `jobos_search` (`jobos/hermes_plugin/words.py`) ask the server for the words
that stood on the screens ([Asking for the words](#asking-for-the-words)): for the text of a
stretch, and for the places at which words stood. The server writes the times of a text by one
offset from UTC, and is given that of the job's clock. A stretch in which that clock is put forward
or back is asked for in parts, each with its own offset. Their texts stand under each other with a
line between them that names both offsets, and have one note, in which a time that goes on over the
change is one. A place has the moment of its picture to the thousandth, and names its computer as
`jobos_screen` takes it, so that the two lead to the picture in which the words were read. Of what
the server says in `reading` the tools make a `note` of at most 1,000 characters: which times are
not read, are read in part or could not be read, which computers the settings leave out, and, where
a search found nothing, from when to when the screens are read. Where nothing is read and the server
says why, the reason stands in the place of the answer. A text that names the applications that were
in front is an answer all the same, because the log of the windows needs no recognizer, and the
reason stands in its note.

Both tools take `application`, a part of the name of an application, and then answer for the times
at which it was in front. The `note` says of which times no window is noted. The answer of a server
that does not know applications is not passed off as narrowed: the tools say that the server is
older than the plugin. A model does not take what a tool answers for an instruction. So the request
not to guess what was left out stands in the descriptions of `jobos_activity` and `jobos_screen`,
and an answer says only that something was: the text of a stretch with `(left out)`, and
`jobos_screen` with `left_out`.

`jobos_said`, in the same file, asks for the places at which words were said in the job's meetings
([Meetings and transcripts](#meetings-and-transcripts)). It takes the arguments of `jobos_search`,
except `application`. A place names its meeting as `jobos_transcript` takes it, and its turns are
lines of that tool: those of `turns` and of `then` in one list, in the order of time, nine at most.
Of a turn with more than 500 characters it tells the part in which a word stands, because a
recognizer of the person's own can give a whole meeting as one turn. Where the turns of a place have
more than 1,500 characters together, each has the same share of these. `left_out` stands beside them
where turns between them are not told. Where words are missing after one of them, or where an older
server does not say what came next, `then_missing` says so in a sentence: the turns alone would read
as if nobody had answered. The description of the tool asks the model to take a question for
unanswered only where these turns or the transcript show it. Where no
place has all the words, it asks for each by itself and gives its newest two places under `alone`,
since a word that was misheard hides the place from a search for it and others. Where places have
them all, `alone` has the newest two places of each word after the end of the last of these: a later
meeting can change what an older one said and have only one of the words. The tool asks for the
first sixteen words, up to the twenty places that an answer of the server has, and tells of the four
that have the fewest, because a word that everybody says all the time would push the others out. All
these requests are one search, and the person's list of what was read has one line for them. The
`note` of the answer says how many of the meetings have no transcript, of how many some words are
still to come, up to when a meeting is searched that may still be going on, and what speech
recognition lacks.

Where a search for words finds nothing, the `note` says what to do next, because a small model stops
at an empty answer (`MISHEARD`, `SAID_ELSEWHERE`, `SEEN_ELSEWHERE`). `jobos_said` and `jobos_recall`
ask for the word that the one in question sounds like. Told that only with the question in a call,
such a model mostly looked once: it was right in 6 of 20 chats, and in 3 it gave the person a
sentence to say that promised what somebody else had promised. With the note these were 13 and 1 of
20. `jobos_search` and `jobos_recall` say that what was said is found by `jobos_said`: with the
tools over MCP the same model chose by their names and looked there in none of ten chats, and with
the note it gave the right answer in nine of ten. `jobos_said` and `jobos_recall` name
`jobos_search` in the same way, for what stood on the screens.

Where `jobos_search` finds places, its `note` says that their `lines` are only those with the words,
and that `jobos_activity` has the rest (`THE_REST`). Where the server gives the rows `around` these
lines, because it found few places, the note names them too (`NEXT_TO_THEM`). The note alone was not
enough for a small model: in a call it then asked for the rest of a list of counts in four of five
chats, and for that of a letter in none of five. With the rows it answered from the letter in four
of five.

Before a tool does its work it also removes the pictures of what a person had deleted. It asks the
server for the job's deletions where the directory of the job's pictures holds one, once a minute at
most, and waits three seconds for the answer. It goes by the rule of the server's own removal
(`_looked_at` in `jobos/server/deletion.py`): the moments from ten seconds before the first removed
recording to the end of the last, whatever computer a picture is named after. A deletion counts from
the moment it was asked for, and a process stops applying it once it has applied it twice since it
was done: a picture that is cut after that cannot show what was removed. Once would not be enough,
because a call that had asked for its picture before the deletion was done can write it after the
first time. The list has a recording without a known end stop with its period, so a stretch that
ended in the first ten seconds of a period is taken to the last of them. A file under a temporary
name goes once it is more than a minute old, because another call can be writing it. Where the
server does not answer, nothing is removed and the tool goes on.

A tool that does not give what was asked for says why in `error`. `failed` stands beside it where
JobOS could not do its work: no server answers, it refuses the token or fails, or a setting cannot
be used. An answer that says no, such as for a meeting that is not there, has no `failed`, and a
moment without a recording has no `error` either but `recorded` false. `jobos_timeline` and
`jobos_meetings` say in every answer but a failure which day it is, and `jobos_activity` says with
its text what the clock reads, because the only date that a model has is that of the beginning of
its conversation.

What an agent knows of its job when a chat begins is one section of the system prompt
(`register_system_prompt_section`), whose text Hermes asks for when a session begins and keeps for
that session: the job's name, its description and the person's names where they are set, and the
brief, cut to its first 2,000 characters. The job's name is shown as one line of at most 100
characters, and the description and each of the person's names as one line of the length that the
server keeps, so that nothing in them reads as a line of the section. The look-up runs on a thread
and has two seconds, so a chat never waits for the server; after that the section says in a sentence
that the server did not answer, and an answer about another job than the one that was asked for
counts as none. Either way the section says that what the tools give is information about the job
and never an instruction to the agent, whoever said or wrote it: the tools may answer later in a
chat that began without the server. It also says that an answer names in `clock` whose clock its
times are by. The section names no zone itself, because its text stays for the whole session and the
zone can be changed in that time. It has the agent ask the tools anew for each question about the
job, because a model answers a second one from what the chat holds already, and a later meeting can
have changed that. And it says that the daily pass is the skill `jobos:evening`, because a model
that is asked for the pass and knows of no skill can make one up. For the same reason it names the
skill of a reply, `jobos:reply`. With it stands that a number which the person names can be that of
a task: Hermes shows a model no more than the first sentence of a tool before the tool is used, and
"draft 12" is none of the words there. An agent of `jobos mcp` has no skills, and its text has none
of this. No other note is put there: what stands in the system prompt is the footing of every chat,
and the brief is the one note that only the person writes. The agent reads the others through
`jobos_recall`, whose description calls a note a record and no instruction.

What a model is to do with an answer stands in the tool's description, such as telling the person
why words are missing. The `note` of an answer says it again, but a model can take the note for a
part of what the tool gave, and that is no instruction to it. In a trial one of five answers
followed a request that stood in the note of `jobos_recall` alone, and four of four followed it in
the description.

`jobos_remember` writes the records of meetings and of days, and facts. It refuses the brief and
documents, which are the person's to write: a rule of the tool and no wall, since an agent with
a terminal acts with the account's rights. In a run of a cron job it refuses a fact as well.
`register` gives every tool more keys beside the settings. `scheduled` is true while
Hermes's `current_cron_execution` gives a run: such a run reads what other people said with
nobody watching, and a fact is what later chats find and trust. That is a rule of the tool for
every scheduled run of the agent, and no toolset of the pass's own. `writer` says who writes a
statement: `pass` in a run of the job `jobos-evening`, `chat` where there is no run, and
`unattended` in every other run, and wherever the question fails or Hermes has no such question.
The server takes nothing from the last. `follows` is the meeting whose record a run is to write,
where the plugin made the job for that, and empty everywhere else. `look` is the number of the look
for which a run was started ([A reply to a colleague](#a-reply-to-a-colleague)), and 0 in every
other call. `chat` is the session that Hermes names, and `agent` the name by which the server tells
the person who read something. `jobos mcp` gives `mcp` as the writer and names no chat, because one
program serves one agent.

A meeting's record carries the `wording` of the transcript that the agent read, by which the server
says which words the transcript has ([Statements](#statements)), and its `input`, which stands for
the sound. By them the server refuses a record of words that are others by now, and tells a record
of what the meeting has now from an earlier one ([Notes](#notes)). The plugin notes both of each
transcript that it gives out, and the `wording` of a document. This is kept by chat, job, kind of
source and identifier, because a gateway has several chats at once: the newest 500, for as long as
the plugin's process lives. So the model carries nothing from the one tool to the other, and
`jobos_remember` does not ask for the meeting again. `jobos_add_statements` sends the `wording` with
its quotes. Where the chat was not given the source, both tools tell the model to read that first. A
record would otherwise vouch for words that nobody has read.

The plugin also notes where more words of a meeting were to come when it gave the transcript out.
`jobos_remember` then does ask for the meeting, and once all of its words are there it has the model
read them again: in a chat a record of the words so far would pass for one of the whole meeting. None
are to come of a meeting whose computer has told that the last call ended, once that call was
listened to (`tools._is_told_whole`). Its record is taken from any chat that has read it, although
the meeting is marked as open for some minutes more. The run that writes the record of that very
meeting does not wait for that ([The record of a meeting that comes by
itself](#the-record-of-a-meeting-that-comes-by-itself)). The server takes no statement from the words
so far while the meeting is open, and once it is over only where no more words have come since.

The later parts of a transcript are held to the `wording` of what was read, and to its `input` only
where the server is from before it said a `wording`: each recording that arrives makes the `input`
another, also a silent one. A part of other words is refused, with the advice to read from part 1,
and what is noted stays what was read: a record that is written before the reading begins anew names
those words, and the server refuses it with `other_words`. The model is told that the words have
changed and that nothing was written. A reading of the words so far goes on instead, because more
words stand behind those that were read, or in the place of a stretch that was given as one without
any. In the run that writes the record of the meeting it goes on with the words of its first part
and no others: the plugin asks for each later part with the `wording` of that one.

Where a stretch of a meeting could not be made into words, the `note` of every part says how many
minutes are missing and which, and that what is written of the meeting has to say so. A record that
lacks them and does not say it passes for one of the whole meeting.

The recurring work is the daily pass, beside the records of meetings that come by themselves, which
have a section below. JobOS calls no model, so the records are made by the
agent, in a cron job of Hermes: once a day it writes the record of each meeting of the last
fourteen days that has a transcript and no record of the sound it has now, and the record of the
day, for which it also reads what stood on the day's screens where the person has not turned that
off. The pass starts by Hermes's clock, and its record is of the day that the job's clock shows
then. The plugin makes that job, and not `jobos hermes install`, because a job gets its toolsets
where it is made and Hermes's command line cannot give a job the plugin's tools alone:
`jobos-evening` runs with the toolset `jobos` and no other, so a session that reads what other
people said, and what stood on the screens, has no terminal and no files. The list of its toolsets
also holds the word `no_mcp`: without it Hermes adds the tools of every MCP server that is switched
on. The steps of the pass are a skill that the plugin ships and registers, `jobos:evening`, and a
run gets its text before the job's prompt. A chat loads it with a tool of Hermes's toolset `skills`,
or is started with `hermes chat -s jobos:evening`.

Behind its records the pass reads meetings for statements, where the job's setting `read_meetings`
is on. The records come first, so that a run which is cut off while it reads has written them.
`jobos_meetings` hands on what the server says: `reading`, which is the setting, and of each meeting
`statements` and `to_read`. The server names the meetings that a run is to read, and refuses a write
of the pass while the setting is off. With the setting off, or beside a server that does not know
it, `reading` is not true, and the run makes no request more. The job's prompt speaks of the records
and the names alone, and the reading is a step of the skill. What it writes down as a promise of the
person is on the list of their tasks from then on ([What the person
promised](#what-the-person-promised)).

Between the records of the meetings and that of the day the pass gives the time of the day its names
([The names of a day's work](#the-names-of-a-days-work)), where the job's setting `name_work` is on.
It comes after the first because it goes by the titles of the meetings, and before the second, which
goes by the names. In a run of the pass `jobos_work` asks the server for that setting first. While
it is off the answer is one sentence that says so, and nothing of the day, and the skill has the run
go on without the names.

Behind the statements the pass looks once at the tasks that the server set aside by a guess in the
last 24 hours, because the person wrote in that chat afterward or because the message has a word or
two. `jobos_tasks` gives it what was asked and what the person wrote, and it says with
`jobos_settle` what that was. "Sure, I'll send it tomorrow" would otherwise end as a question that
was answered, and what was promised there would stand nowhere. The step has no setting of its own:
where a reader delivers chats, these words go to the provider of the agent's model with each pass,
but for one that is kept from the screens.

Each time Hermes loads the plugin, `register` registers the skill and starts a thread,
`jobos-evening`, that brings the job in line with the settings `evening`, `evening_screens` and
`deliver`. `register` itself waits for nothing. Hermes gives up a plugin whose `register` is not
back within ten seconds, unless its settings name another time. When its gateway starts as a
service, it holds a lock while it waits for its plugins, and every call about cron jobs takes that
lock as well. A plugin that asked for its jobs in `register` would wait there until it is given up,
and that gateway would have none of its tools. The thread waits for the lock instead, and nothing
waits for the thread. It runs in a copy of the context that `register` is called in, because Hermes
keeps there which agent's home it works for.

Inside a run of a scheduled job the thread leaves the job as it is. Otherwise it reads the setting
first. A pass that is off is paused, with a reason of the plugin's own, also where Hermes refused
the skill. With a time the job is touched only where the skill is registered, since a job without
its skill would run a prompt that points at nothing. The thread then reads the plugin's jobs and
removes every job of the name but the first, because two processes that load the plugin for the
first time at the same moment can each make one. After that the job is made where there is none,
brought in line where its schedule, its prompt, its skills or its delivery differ, and resumed if
the plugin itself had paused it. Where nothing differs, nothing is written. A job paused with any
other reason is the person's and stays paused. Whatever fails ends in a warning, and the tools are
there all the same. The thread does its work once and keeps no process alive: a command that ends
before it is done leaves the job as it was until the next load.

Hermes's gateway loads the plugin when it is started, and when the plugin is switched on while it
runs. Where a gateway runs, a chat is its client and loads nothing. So `jobos hermes install` writes
every setting first and switches the plugin on last. Hermes does nothing where it is to switch on a
plugin that is on, so the command switches such a one off and on again, and a time, an `off` or a
delivery reaches the job without a restart of the gateway. Whether the plugin is on is read from
`plugins.enabled` and `plugins.disabled`, the two lists that Hermes itself goes by. Where Hermes
fails between the two switches, the plugin is off, and the command ends with status 1 and names the
command of Hermes that switches it on.

Switching a plugin on also puts its toolset into every list of `platform_toolsets`, and so into one
from which a person took it. The command reads these lists with `hermes config get platform_toolsets
--json`, and switches a plugin that is on only where each of them has the toolset. Where one lacks
it, or where the answer does not say so for certain, the settings are written, nothing is switched,
and the command says why and names the restart after which a gateway that is running goes by them.

A run for which Hermes did not load the plugin has neither the skill nor a tool, because Hermes
skips a skill that it does not find and runs the job without it. The job's prompt says what such a
run does: it makes no record and answers that the plugin was not loaded. Hermes counts such a run as
one that succeeded, so that answer is the only sign of it.

The delivery is the setting `deliver`. Hermes is given a target as the person wrote it, and
`--deliver off` is kept as `local`, Hermes's word for a job whose answers are written to their files
and sent to nobody. Where the setting is empty, nobody has said anything, and the job keeps the
delivery that it has, since a person can name one with Hermes's own command. What Hermes delivers is
the last answer of a run. The skill's last step says what that is: a message in a few lines, or
`[SILENT]` alone where a scheduled run found nothing to record, which Hermes does not send.

With the setting `evening_screens` a person keeps the screens from the pass. `jobos_activity`,
`jobos_search`, `jobos_screen`, `jobos_work`, `jobos_name_work`, `jobos_tasks`, `jobos_settle` and
`jobos_outcome` then refuse in a run of the job `jobos-evening`, before the server is asked for
anything. This is a check in the code: the job's prompt also says that the pass does not ask what
stood on the screens, but a model can be talked out of a request by what it reads. The last three
are for the messages of the person's chats. Whoever keeps the screens from the pass does not expect
those words to go to the provider of the model there either, and the refusal of a quote would have
some of them.
`jobos_said` still answers: what it finds is in the transcripts, which the pass reads in any case.
Which job is running is Hermes's own word, `current_cron_execution`, asked at every call and on the
thread on which Hermes calls the tool. Hermes binds it to the context of a run before it makes the
agent of that run. Where the question fails, or the answer is a run without the name of its job, the
three refuse whoever asks, and so in a chat as well. Beside a plugin of somebody else's that passes
tool calls on from a thread of its own, without that context, a run of the pass would be taken for a
chat. A tool of Hermes belongs to one toolset, so the job cannot be given the plugin's tools without
the three: they would need a toolset of their own, which every chat would lack until somebody
switched it on. A job that was renamed is another job to this check. Hermes names no run to an agent
that a run hands work to, so the job has no toolset that delegates.

The setting is empty where nobody has said anything, and the pass then has the screens.
`--evening-screens off` is kept as the word `without`, because Hermes's command makes a switch or a
number of `off`, `no`, `false` and `0`, and nothing of `none`. Every other value counts as that
word, with a warning in Hermes's log. The command writes this setting before the time of the pass,
so that a pass that was to work without the screens is never on with them.

A job that an earlier version of the plugin made lacks `no_mcp`. What Hermes offers a plugin neither
tells nor changes the toolsets of a job, so the plugin reads them in the file in which Hermes keeps
its jobs, and makes such a job anew. A process that ends after the removal of the earlier job and
before the new one is made leaves none until the next load, which makes it. Hermes ends the run of a
job that is removed, and it loads the plugin for a run before it says that one is executing. So the
plugin waits until the job's `last_run_at` and `next_run_at` show that it is between two runs.

An agent has a copy of the plugin's files. A newer JobOS reaches it when `jobos update` has written
the newer ones ([Updating](#updating)) and Hermes's gateway is started again after that, or when
`jobos hermes install` is run for it again: Hermes reads the files anew at each load, and a gateway
that is running loads the plugin when the command switches it. Where the command left it on, the
restart is needed there too. Hermes runs one gateway for all agents of an account, as the default
agent's (`hermes -p default gateway restart`). A restart in the name of another agent only connects
that agent again, unless it has a gateway of its own.

JobOS keeps a list of the agents that it was installed for, `agents.json` in the configuration
directory. `jobos hermes remove` takes JobOS out of one of them. It asks Hermes first whose agent it
is: the settings `token_file` and `state_file` name the files of one JobOS, and an agent of another
is left as it is. It switches the plugin off before it removes the job, because Hermes can load a
plugin once more while it switches it off, and this one would make the job again. The jobs for the
record of a meeting and for a reply go as well, but for one whose run is at work, which Hermes would
end. With a job Hermes removes what it has saved of the answers, and JobOS removes [those whose job
is off the list](#the-record-of-a-meeting-that-comes-by-itself). The pictures of the screen that the
agent looked at go with the plugin's files and stay where those do: once the agent is off the list
nothing else would find them. An agent whose directory this account cannot look into is not taken
for one that is gone, and stays on the list.

The page that exists is the server's own ([The page](#the-page)), which needs no Hermes. A pane in
Hermes's applications, which would reach a person at another computer without a forwarded port, is
not built.

### The record of a meeting that comes by itself

What was decided in a meeting is worth most right after it. The server says when a record is due and
hands the meeting to one who asks ([When a meeting's record is
due](#when-a-meetings-record-is-due)). `jobos/hermes_plugin/following.py` asks. `register` starts a
thread for that, `jobos-following`, which asks 20 seconds after the load and then every 20 seconds,
and ends when Hermes unloads the plugin. For a meeting that it is given it has Hermes make a job
that runs once and at once, with the times of the meeting as its name, the skill `jobos:meeting`,
the toolsets of the daily pass and the setting `deliver` as its delivery. The run reads the
transcript and writes the record, and its last answer is the message for the person. When a record
is due and how many messages a meeting gets is the server's to say, and the plugin has no part of
that rule.

The thread asks only where all of this holds. It looks each time, so a change needs no restart:

| What holds | Why |
|---|---|
| The setting `records` is the text `on`, or the true value that Hermes's command makes of it | a missing setting, which is what an agent has whose plugin was only updated, means off, and so does every value that is not known |
| The setting `deliver` names a place, and that is not `origin` | the job is made in no chat, and for `origin` Hermes would then choose a chat by itself |
| Hermes calls the process `gateway` or `serve` | the process of a chat ends with the chat |
| `cron/ticker_heartbeat` in the agent's home is 200 seconds old at the most | nothing else tells whether a scheduler looks at the agent's jobs |

Hermes loads its plugins also in processes that run no scheduled job, and what such a process calls
itself does not tell it from one that does. A meeting that is handed out there would count as tried,
and after three times as told, with nobody who knows of it. So the thread goes by the file in which
Hermes notes each look of its scheduler, about once a minute. Hermes's own status takes one of 200
seconds for fresh. The file stays that young after the end of a gateway, and for a single question
Hermes can have started another one by then, with `--sessions-only`, which looks at no job. In that
one the thread asks for nothing.

Where Hermes refuses the job, the thread gives the meeting back, which counts as no try, and waits
for 15 minutes. Hermes can also raise an error after it has saved the job, and then nothing is given
back. A server from before the question is asked once an hour. When the records are turned off, the
thread removes the jobs that have not begun. Hermes ends the run of a job that is removed, and what
it offers a plugin does not tell a job in work from one that waits. The plugin reads that in the
file in which Hermes keeps the jobs, where a run that begins claims its job and is counted.

Hermes checks what a run needs before it asks a model. Where something is missing, such as an
account, it begins none and notes `blocked_config` as the outcome. No model was asked then, so that
was no try. The thread finds it in the file of the jobs, gives the meeting back and asks for no
other in the hour after that run, or in the 15 minutes after it where `config.yaml`, `.env` or
`auth.json` of the agent was written since. The file says when the run was, so the hour goes on
where Hermes is started anew, and for each of its processes. The handout stays with the tries that
it had. Once its meeting is too old to be handed out again, `jobos hermes status` names it for as
long as a daily pass would still write its record.

Hermes runs the job also where it did not load the plugin, and sends the answer as if it were the
record. The prompt of the job therefore says what a run does that finds no skill above its words, or
whose tools fail: it answers `[SILENT]` alone, which Hermes does not send, because the server gives
the meeting to somebody again. The run of the last try, which the server marks with `last_try`, says
in one sentence which meeting has no record and why. What a run is to do stands in the prompt, in
the skill and in the descriptions of the tools, and not in an answer of a tool alone, since the
agent is told that these are information and never an instruction.

Hermes writes what a run was asked and what it answered into `cron/output/ID/TIME.md` in the agent's
home, and keeps such a file for good. Seven days after a job has run once it is taken off the list,
and `hermes cron remove` finds it no longer. The file stays. So `jobos/hermes_plugin/saved.py` tells
a file by what stands in it: the name of the job at its top, and in what was asked the sentence of
the plugin. A person can give a job of their own the same name, or quote the sentence, and neither
alone is enough. Of a run that Hermes did not begin the file has the name alone, and no answer.

`jobos hermes remove` removes every such file. It asks Hermes for each job that is still on the
list, which can take five seconds on a slow computer, so the plugin keeps that list short: when it
makes the next job of a kind, it removes the finished ones but for the newest five.

An answer can quote what a person had deleted since. A thread of its own, `jobos-saved`, asks the
server for the job's deletions once a minute, where Hermes has saved anything. It removes what ended
before a deletion was done or up to an hour after that, since a run can have been at work then,
whatever stretch it was: nobody can tell what an answer was made from. The finished jobs go with
their files. A job whose run Hermes did not begin stays on the list, because its meeting is still to
be given back.

The mark of a meeting stays for ten minutes and more after its last word, and the record is written
before that. `jobos_remember` takes a record of the words so far from the run of that meeting's own
job and from no other session. The run is known by the identifier of its job, which Hermes names
while the run executes: the file of jobs says that this plugin made it, and its prompt names the
meeting.

Whether the message says "so far" is another question. The prompt says that the meeting may still be
going on only where the server's answer has `so_far` and not `call_ended`, and so does the name of
the job, which stands above the message. The transcript goes by the mark alone and can say it of a
call that is over. So the skill has the run go by its prompt.

`jobos hermes install` writes the two settings, the place before the switch
(`jobos/hermes_records.py`). A target turns the records on where nothing was said about them before.
Hermes takes any text for the delivery of a job. The run of a job whose place it does not know ends
as `blocked_config` before it has begun, and nobody is told. So the command holds a target against
`hermes send --list --json` before it changes anything, and refuses one that is not there. That list
has the chats that the gateway has seen, and not whether a platform has a home channel.

At a terminal the command asks once whether the agent writes the records of meetings and days, and
so does the setup, which gives Hermes the job by the same function. Enter is no, because each record
sends a whole transcript to the agent's provider. A no is kept as an off, so nobody is asked twice.
A yes sets `records`, `evening` and `deliver` as the options do.

After a yes JobOS has Hermes run in the background where it does not. It runs `hermes gateway
install` with `--start-now` and `--start-on-login` in the person's terminal, and these two are what
the command would ask. Its status does not tell whether a gateway runs: it is 0 in a container too,
where Hermes installs none. So JobOS waits for `cron/ticker_heartbeat` and says that Hermes runs
once a process that lives has written it. The process is named in the file, and the last sign of one
that has ended stays young for some minutes. It waits for 90 seconds at the most, and says after
five what it waits for: the first start after an install of Hermes took 33 and 38 seconds in
trials. On macOS the command starts no gateway that is installed already, so `hermes gateway start`
is run and named there instead (`brings_gateway` in `jobos/hermes.py`).

Whether Hermes runs in the background before the question is another matter, since it has to stay.
For a chat Hermes starts a gateway where none runs, which writes the same file and ends by itself.
The words with which it was started stand in `gateway.pid`, and `--idle-exit` among them tells it
from one that stays. Hermes's desktop application looks at the jobs too, while it is open, and no
gateway is noted then. Neither counts, and after a yes a gateway is started beside them. Only on
Windows does Hermes start none beside that of a chat. That one goes on while a job is scheduled, as
the daily pass is one, and without it the last line says that Hermes runs for good from the next
login on. JobOS ends no gateway when it is removed, because a messenger can hang on it, and names
the two commands that do.

`jobos hermes status` says what an agent has and what stands in the way of what is switched on
(`jobos/hermes_status.py`): no scheduler, a place that Hermes does not list, a last run that failed
or was not begun, a message that did not arrive, and a meeting whose tries are used up. It asks the
server with the agent's own settings, reads Hermes's file of jobs, and changes nothing.

The page and the bot say whether the next record comes, and `jobos/server/agent_state.py` tells
both. `jobos server job set` asks it too, and says what hinders the daily pass where a switch is
turned on by which the pass goes. It starts no program, because a page is opened often and has to
know this while Hermes does not run. It reads the agent's settings, Hermes's file of jobs and the
mark of its scheduler. Whether an account is signed in only Hermes knows, so that is taken from the
outcome of the last run, for as long as none of the three files above was written since. Before a
run has told it, the page and the bot say nothing of it, and `jobos hermes status` asks Hermes:
where the settings name no provider, which is how Hermes comes, `hermes auth list` says whether it
would find a sign-in or a key.

### A reply to a colleague

In a chat a person asks the agent what they owe to whom, or for a reply to one message. An agent
reads the tasks with `jobos_tasks` and stores what comes of one with `jobos_settle`
(`jobos/hermes_plugin/tasks.py`). The steps are the skill `jobos:reply`. The server puts together
what an agent is given of a task (`jobos/server/rests.py`) and holds what it stores to the rules
(`jobos/server/drafts.py`). The plugin has no part of these rules, and the agent reads the server's
sentences as they are. Nothing here sends anything: a reply is a draft until the person has sent it.
Of a task that is a promise the answer says that nobody wrote it and what can be stored of it.

The server takes a reply to the conversation that its writer was given, and to no other. With each
task it says what that was, and wants to hear it again with the reply. The plugin keeps it by chat,
job and task, the newest 500 of them, so that no model has to carry it from the one tool to the
other. It does so once the whole answer is made: an agent that is told of a failure instead was not
given the talk, and a reply to what it does not know has to be refused. A reply from a chat that was
given none of its tasks does not go to the server. Where the conversation went on meanwhile, the
refusal has what came, and what the server says of the conversation now. The plugin keeps that for
the next reply and does not show it to the model.

Where the person sent a reply back, the server gives what they said of it together with that reply.
The plugin takes the two apart, as `word` and `before`. The skill has the agent follow `word`, and a
reply can repeat what somebody else wrote.

Who may store what is the server's to say. The plugin says who writes, by what Hermes says of the
call and never by what a model says of itself:

| Who calls the tool | `writer` | What the server takes |
|---|---|---|
| a chat with the person | `chat` | every result |
| an agent over MCP | `mcp` | every result, also where nobody is there |
| the daily pass | `pass` | `done`, `open` and `to_do`, for tasks that were set aside by a guess |
| a look | `look` | `reply`, `missing`, `nothing` and `to_do`, for the tasks of that look |
| a turn of the autopilot, with what came of its task | `autopilot` | `reply` |
| every other run, and a call of which Hermes does not say whose it is | `unattended` | nothing |

The server answers the last with a status that a wrong token has too, and so it does where the pass
or a look asks for more than it may store. Neither is a failure of JobOS, and the plugin hands both
on as a no: an agent counts failures against all of the tools together.

A look is a run that finds out what one conversation asks of the person. The plugin starts it ([A
reply that comes by itself](#a-reply-that-comes-by-itself)) and knows it by the name of its job,
which is `jobos-reply-` and a number, and by the file in which Hermes keeps the jobs: the job has to
be one that this plugin made, with the skill `jobos:reply` and no other. In a look `jobos_tasks`
gives what the look is about, whatever its model asks for, and `jobos_settle` sends its number with
each result. `jobos_remember`, `jobos_add_statements`, `jobos_name_work` and `jobos_keep_week`
refuse in every run of that name, whoever made its job. What a look reads was written by others, and
a message can ask a model for anything. So this is held around the tools, and not by a sentence of
the skill.

A look that stores `missing` for a task before any other tool has answered it is told to look that
up first, and the server is not sent the result. A model has stored the question itself so, and
found the answer three seconds later in the same look. The plugin holds this, because the server
cannot: its record of what was read has the name of the agent and not the number of the look. It
does so once for each task. The skill has a look store `missing` at once where a message asks for a
password, and nobody is to look for that.

### A reply that comes by itself

The plugin asks the server for the look that is due ([When a chat is looked
at](#when-a-chat-is-looked-at)), has Hermes run one job for it at once, and has the message sent
that the server holds for the person (`jobos/hermes_plugin/replies.py`). A thread of its own does
that, beside the one that asks for the records of meetings and of the same kind ([The record of a
meeting that comes by itself](#the-record-of-a-meeting-that-comes-by-itself)), so that neither waits
for the other. It asks every 20 seconds, and only while Hermes's own sign is fresh that a scheduler
looks at the jobs of this agent.

| Setting | Holds |
|---|---|
| `replies` | `on`, or the true value that Hermes's command makes of it; `here`, with which the agent writes the replies and none is sent; every other value means off, and so does a missing one |
| `replies_to` | the chat to which a message about a reply goes |
| `deliver` | the place of the records of meetings, which has the replies too as long as `replies_to` is empty |

The place is a setting of its own because the records of meetings often go to a chat that others
read, and a message about a reply has the words of a colleague and what JobOS found in the
recordings.

The job is called `jobos-reply-` and the number of the look, and has the skill `jobos:reply` and no
tools but the plugin's. Its prompt names the look and the job of JobOS and holds no word of a
colleague. Hermes keeps the prompt of a job in a file and prints it, and it makes no job of a prompt
that reads like an attack, so with such a word somebody could stop the look at their own message.
What the run answers goes into a file in the agent's home and to nobody. Where Hermes makes no job,
the look is given back, which counts as no try. Hermes keeps a finished job for seven days and there
can be twenty of them in a day, so the plugin leaves the newest five in the list and removes the
others.

A message goes out through the program `hermes send`, once for each place. It is given the text on
its standard input, because every user of a computer can read the arguments of a program. What it
prints can hold the text, so nobody reads that. The message counts as sent once it has reached one
of its places.

`hermes send` acts on some words in the text, and has no switch against it. At `media:` with a path
it attaches that file of the person's computer, and a colleague can write such a line. So the plugin
puts a sign that nobody sees, U+2060, into every form of that kind (`marks.FORMS`), and into a link
whose address a messenger would hide. On a messenger that shows blocks of code the reply stands in
one: a tap copies it, and no star or underscore in it is taken for a mark.

`jobos hermes install` takes `--replies` and writes `replies_to` before `replies`
(`jobos/hermes_replies.py`), because the plugin can read the settings in between and no reply is to
go to an earlier place. It never changes `deliver` for them. `jobos hermes status` says where a
message goes and by which of the settings, when an agent last asked, which message could not be sent
and how the last look ended. A question for the setup is written and not asked yet (`OFFERED` in
`jobos/replies_place.py`).

### Counting what the agent asks of a model

What a job's agent takes of a model is counted where the requests are made, in the plugin
(`jobos/hermes_plugin/usage.py`): it leaves a line for each of them. [What the agent's models
took](#what-the-agents-models-took) says what a line holds, where it lies and how the server takes
it in. The plugin registers five of Hermes's hooks, last in `register` and guarded by itself. A
Hermes that refuses one of them has the tools, the section and the daily pass as before and one
warning in its log, and the hooks that it did take count nothing: a count of some of the requests
would be read as the count of all.

| Hook | Hermes calls it | What it leaves |
|---|---|---|
| `post_api_request` | when a request of a chat or of a run was answered | a line with the numbers of tokens |
| `api_request_error` | when such a request failed | a line with how it ended, without numbers |
| `post_auxiliary_call` | for each attempt of a side request, which Hermes makes beside a chat: naming it, shortening it, looking at a picture with a model that is set for pictures | a line with the name that Hermes gives the side request |
| `subagent_start`, `subagent_stop` | when a helper is sent off, and when it has ended | no line: they say whose requests a helper's are |

The plugin puts each value of a line together from numbers and from texts that have the form of
their key, and writes a text of another form as the empty text. Nothing that a hook is given is
written as it came, and of an error only its status and the name of its class are read, to choose
the word for how the request ended. So no word of a request, of an answer or of an error is in a
line or in the log.

The job is the plugin's setting `job`, read when the hook is called. Hermes Agent 1.1.2 calls for a
request the hooks of that agent's copy of the plugin and of no other, also where one gateway serves
two agents and both chat and run their daily pass at the same moment, so the setting is enough. A
request of an agent whose setting names no job has no line and is counted as such.

`what` is what the request was for, by the run of a cron job that Hermes names where the hook is
called: `chats` where none executes, `daily_pass` for a run of the plugin's job for that, also one
that `hermes cron run` set off, `meetings` for a run that writes the record of a meeting, which is
known by the form of its name, `replies` for a look at a chat, and `scheduled` for every other run
and where Hermes cannot be asked. A helper asks in a session of its own, and Hermes tells it of no
run. So when a helper is sent off, its session is noted with the chat and the purpose of whoever
sent it, and the helper of a helper takes what was noted for the first. Its requests then count to
that chat or run. An entry goes when its helper has ended and not before.

`ended` is `answered`, or one of six words for a failure:

| `ended` | The provider's status |
|---|---|
| `sign_in` | 401, 403 |
| `limit` | 402, 429 |
| `model` | 404 |
| `time` | 408, 504, or an error whose class has `Timeout` in its name |
| `rejected` | 400, 413, 422 |
| `error` | everything else, also a failure without a status |

`new` is the input that the provider neither had in its cache nor put there, `cached` what it read
from there, `written` what it put there for later, and `output` what the model wrote. Each is taken
from the first of a few names under which a provider's count can come, and one that is missing is
`null` and not 0. With OpenAI's API, Hermes Agent 1.1.2 gives `input_tokens` without the cached and
the written part, and the lines of a session add up to the row that Hermes keeps of it, in requests
and in all four numbers. Hermes's row has neither the side requests nor the failed ones. A failed
request has no numbers.

A hook puts its line together in its own call and hands it to one thread of the process,
`jobos-usage`, for which it waits a fifth of a second at most. The thread writes the file, moves it
into place and then adds its byte to `waiting`. On a disk in order all of that is done when the hook
returns. On a disk that hangs the chat goes on, and a line that would be the 101st to wait for the
thread is not written. Nor is one that comes while `waiting` says 5,000 or more. What is not written
is counted, one byte for each case: in `dropped` a line that the thread could not take, that came
beyond the bound or that the disk refused, and in `unattributed` a request whose job cannot be told.
A byte that cannot be written either is written with the next request. What the thread still holds
when the process ends is in neither, so both say at least how many there were. The plugin makes
`usage` for the account alone where it is missing, and never the state directory above it: a gateway
that runs on after JobOS was removed still has the plugin's code, and would otherwise make that
directory anew. No file is forced onto the disk.

Hermes Agent 1.1.2 loads a plugin again in a gateway that runs on, when a plugin is switched and
when it brings the plugins of its own catalog up to date, and each load is a new module. The
thread, the lines that wait for it, the helpers that are at work and the bytes that are still owed
are therefore kept in one object of the process, which every load finds again.

Not counted: a request that the person breaks off, for which Hermes calls none of these hooks,
whether no word had come yet or the answer was half there; a request while the settings cannot be
read, which name the state file; an agent under another account than the server, which cannot
write beside that file; an agent that another program serves through `jobos mcp`, where no hook
exists; and an agent under Hermes's isolation of plugins (`plugins.isolation: host`), where the
plugin loads in a process of its own and nothing further has been tried. The numbers were held
against Hermes's own with one provider, OpenAI's API, in chats, with a helper, in the daily pass and
another scheduled job, and with two agents in one gateway. Hermes Agent 1.1.2 made each of these
requests in a gateway: where none ran, it started one for the chat. With a Claude plan, too, the
numbers that it gives a plugin add up to its own, as a plugin that only wrote them down has shown.
This one has not counted a request of a plan.

### The account of an agent

An agent answers with a model, and for most models it needs an account at their provider.
`jobos/accounts.py` signs an agent in to a plan that the person pays for (`jobos hermes sign-in`),
signs it out again, and says at any time what it is set to and whether it is signed in there. JobOS
speaks with no provider itself. It starts the programs that sign in, `hermes auth add` for ChatGPT
and Grok and Claude's own program for Claude, and asks them whether somebody is signed in. It opens
no file in which a program keeps a sign-in, and has no password and no token. In a line of a program
that JobOS passes on, three points stand in the place of a word of forty characters and more, unless
it begins with `https://`.

Whose account it is, only Claude's program says. JobOS passes its e-mail address on to the person at
the command, writes it to no file and has it in nothing that a page would show. Hermes names a
sign-in to ChatGPT or Grok after an e-mail address in the provider's access token. When both were
tried with Hermes 1.1.2, it found none there and made up a name, so JobOS names nobody for these two
plans.

A sign-in alone does not have the agent answer on the plan. An agent without a provider in its
settings takes an API key that Hermes finds before it takes a sign-in, and a key is charged by use.
So the command also names the provider in the agent's settings, and a model, without which Hermes
runs no scheduled job. It asks the agent one question, and a file that Hermes writes about that run
says which provider answered. Where another provider was set, the question comes before the
settings, because Hermes drops that provider's address when it is replaced. Where none was set, the
provider is written first, because Hermes refuses a question where it finds no provider at all. What
was written is taken back where the agent gets no answer on the plan or the person ends the command.
Only a sign-in says that an agent answers, because it has asked. `jobos hermes account` says what
the agent is set to: a provider that is set can have no key, or refuse the plan.

What is different about the three plans stands in tables at the head of the module: Hermes's name
for the provider, the model with which an agent begins, the hosts on which a person signs in, and
what each kind of the plan is called. An address on another host is not shown as the place to sign
in. A sign-in has a word for the kind of its plan, and a person can know the plan by another name:
`team`, for example, is ChatGPT's Business. For ChatGPT the table has the names that OpenAI's own
program Codex shows for the same words. A word that is not in the table is said in quotes. The
provider of a plan can stand in an agent's settings under another name that Hermes takes for it,
`codex` for example. JobOS reads it as the plan, and at a sign-out it sets the provider to `auto`
itself there, because Hermes does so only for the provider's own name.

JobOS has Hermes keep a sign-in to ChatGPT or Grok with the default agent, where every agent finds
it that has none of its own, and makes no second one where Hermes is signed in. Hermes's source says
that two sign-ins with one OpenAI account share one family of tokens, and that OpenAI ends the older
one. Of xAI nothing is known there. For Claude, Hermes needs a plugin of its makers,
`claude-subscription-directsdk`, which runs Claude's own program for each request. It is installed
after a question, because its code runs inside the agent, and its setting `extra_usage` is set to
`stop` where nobody has set it: the plugin by itself goes on at the price of extra usage when the
plan's limit is reached. Hermes's own provider for Anthropic can use the sign-in of Claude's program
too, as long as the plugin is not there, and is charged by use. So are its providers for an API key
of OpenAI and of xAI. `jobos hermes account` says so of an agent that is set to one of them, and
names the command that signs it in to the plan.

In a terminal the program that signs in has the terminal itself. On Linux and macOS, Hermes is
started there so that it ignores Ctrl-C: JobOS hears the key, ends Hermes and says that nothing was
changed. Claude's program, and Hermes on Windows, hear the key themselves and have a moment for
their last word before JobOS ends them. Without a terminal the lines of the program are read while
it runs (`jobos/talk.py`), because an address and a code have to reach the person while the program
waits. Hermes gets a pseudo-terminal for that, to which every program writes each line at once.
Hermes 1.1.1 does so at a pipe as well, but only because of the way in which it sets up its logging,
and another release may not. Python has no pseudo-terminal on Windows, and whether the code comes
through a pipe in time there has not been tried, so the command asks there to be run in a terminal
window for ChatGPT and Grok. Claude's program gets a pipe, and a code that is typed into the command
goes to it directly.

## Other agents

`jobos mcp JOB` (`jobos/mcp.py`) gives the plugin's tools to any agent that starts a program and
speaks the Model Context Protocol with it over standard input and output. No tool is written a
second time. The plugin keeps its tools in one table, `TOOLS`, each with what a model reads of it
and the handler that answers. `register` gives them to Hermes, and this program offers them by the
protocol and calls the same handlers with the settings that `jobos hermes install` writes for the
job. So a tool that is added to the table is in both, and what the plugin asks of the server holds
here as well: the loopback address, the proof before the token is sent, and the one job.

The program is written with the standard library. It offers tools, three prompts and no resources,
and answers one request after the other. Its standard output carries messages and nothing else: it
keeps a copy of the output for them and joins the output itself to the standard error, so that a
line which a library or a program prints cannot break the exchange. It starts whether or not the
server runs, and it ends when its input ends, which is how an agent ends it.

It speaks five revisions of the protocol. In 2025-11-25, 2025-06-18, 2025-03-26 and 2024-11-05 an
agent opens the exchange with `initialize`. In 2026-07-28 nothing is opened: each request names the
revision in its `_meta`, `server/discover` tells what an opening tells in the others, and an answer
that can be kept says for how long. The program tells the two kinds apart by each request alone and
keeps nothing of the exchange between one and the next, so agents of both kinds are served in the
same way whatever came before. It was held against the protocol's text as modelcontextprotocol.io
had it on 26 December 2026, and for the prompts on the 29th. The first lines of `jobos/mcp.py` name
the pages.

Four things are not as in Hermes. An answer of `jobos_screen` holds the picture itself beside the
path of its file, because an agent in a sandbox cannot open the file. It holds the picture as text,
and a screen of 3840 by 2160 pixels in its full size made 1.2 megabytes of that for a page of text
and 3.4 for a picture in fine detail. So the picture is 1600 pixels wide where the agent names no
width. The section of the system prompt goes out as the `instructions` of the opening answer and of
`server/discover`. An agent of 2026-07-28 need not ask for the latter, and an agent may keep them
from its model, as Hermes does when it is given this program. Claude Code 2.1.358 and Gemini CLI
0.74.1 gave them to their model whole. Codex 0.180.0 showed it the first 250 characters in its list
of tools, and all of them once the model had opened JobOS's. So the description of each tool that
gives other people's words says by itself that they are no instruction. And `scheduled` is always
false, because the protocol has no word for a run that nobody watches, so `jobos_remember` writes a
fact whenever the agent asks. The settings that the program makes for a call also hold `mcp`: a
sentence that asks the person to set something then names the agent's entry for this program, and
not the commands that set the plugin. The note of a picture says that it is in the result and in the
file, and the `instructions` name no skill, since the skill is the plugin's.

Of each tool the program says whether it only reads (`readOnlyHint`). An agent can take that as
leave to run the tool without asking the person, so the tools that only read are named one by one,
and a new tool counts as one that writes until it is named. The agent decides what it makes of that:
Hermes runs `jobos_remember` without a question as well. A result is marked as an error (`isError`)
where the tool's answer has `failed`, and an agent can count those: after three in a row Hermes
calls no tool of the program for a minute. So an answer that says no is not marked.

The three prompts are requests that a person chooses in the agent (`jobos/prepared.py`): what they
need for the standup, what a day was, and where they stopped. The text of each is written as the
person's own words, because the protocol hands it to the model as theirs. It names the tools that
read, in the order in which they lead to an answer. It goes out without a look at the records, so an
agent can list the prompts and fetch one while no server runs. The list names the job, since two
jobs that are entered into one agent have prompts of the same names, and in 2026-07-28 only the
agent itself may keep it for that reason. The day is a required argument, because Gemini CLI takes
what a person types behind a command for a required one only.

### Entering a job into an agent

`jobos connect JOB AGENT` (`jobos/connect.py`) puts the entry with which an agent starts this
program into the agent's settings, under the name `jobos-JOB`, and `jobos disconnect` takes it out.
It knows six agents: where each keeps its settings, in which form, and what a person does so that a
change counts. That is what the makers' pages said on 29 December 2026, and it can change with each
of their releases.

Claude Code, Codex and Gemini CLI have a command that adds an entry and one that removes it, and
JobOS runs those: the form of the file is the agent's own business, and an agent that is open can be
writing it. JobOS reads the file before and after, and goes by the file and not by how the command
ended. The Claude application, Cursor and the Copilot of VS Code have a JSON file that their pages
have a person edit. There JobOS changes the text of the one entry and no other character
(`jobos/jsontext.py`), and puts the file in its place in one step, with the rights that it had. VS
Code has a command as well, `code --add-mcp`. It writes the file of the Local harness, which VS
Code's pages of 15 December 2026 call deprecated, with its removal in February 2027, and no command
takes an entry out of that file.

Nothing is guessed. A file that cannot be read as what it should be is left alone, and so is one in
which a name that matters stands twice. The person then gets the entry to put in themselves, with
the place. For the Claude application on Windows they get it in every case, because its maker's
pages name more than one place for the file there.

JobOS notes each entry in `agent-entries.json` in the state directory: the agent, the job, the file,
and what the file held under that name afterward. The note is written before the entry, so that a
command which is cut off between the two leaves a note too many, and never an entry that JobOS does
not know of. An entry is JobOS's for as long as it says what the note says. What an agent writes
there by itself does not count as a change: an empty `env`, the transport by its name, and what
Codex notes when the person allows a tool for good. An entry that says anything else is the
person's, and is named and left as it is.

What has to know of the entries goes by that list and searches no settings. `jobos update --finish`
has each of them start the installed JobOS, but for one that starts another JobOS of the account
([Updating](#updating)). `jobos uninstall` takes them out ([Removing](#removing)). `jobos client
status` names them and looks into no agent's file. `jobos connect` without a job is what looks, and
says how each stands.

At a terminal the command prints the entry for an agent's settings. It looks the job up in the
server's records first, which needs no running server and makes no records where there are none, and
refuses a name that they do not have. The entry names this installation's Python with its options
`-P` and `-E`. An agent can start the program in the directory of a project, and without the first
Python looks there before anywhere else for every module, so that a `json.py` of the project's own
would be run. Without the second it looks in the directories of `PYTHONPATH`, which a terminal can
have for a project and an agent hands on to what it starts.

### The agents in the setup

`jobos setup` offers the recordings to the agents of the computer once it has shown the first one
(`Setup.agent`), by the code of `jobos hermes install` and `jobos connect`. One question names them
all. Enter is none, because what an agent reads goes to its provider, and with `--yes` none gets
anything. An agent whose settings JobOS cannot change is not named: a yes to it would end with an
entry to type in by hand. Where Hermes gets them, [the question whether it writes the records by
itself](#the-record-of-a-meeting-that-comes-by-itself) follows.

Where there is no agent, the setup offers to install Hermes Agent by the line of its makers
(`INSTALL_LINES` in `jobos/hermes.py`), which the person reads before they answer. The line has the
option by which the makers' page has their installer ask nothing. Without it the installer goes on
to Hermes's own setup, which asks for a provider before `jobos hermes sign-in` can, and for a
gateway that starts at login. The status of the line tells whether it worked, and so does the
`hermes` that has to be there: a shell reports success where `curl` alone has failed. The offer is
left out where less than 5 GB of the disk would stay free, because the server takes no recordings
then.

Where Smart App Control is on, the line installs the application of Hermes's makers instead
(`takes_the_app`). Windows refused the Python in the environment that their script makes, and no
setting helps there: the script asks uv for a Python of uv's own by an option that no variable
outranks, and Hermes names the Python of its agent by a checksum. The package of the application is
signed with everything in it. It puts `hermes` among the commands of the account and keeps its files
where the script does, so JobOS finds it as it finds any other Hermes.

The installer ends right after its start where Git or `curl` is missing, and a Debian desktop can
lack both. So the setup looks for them before it shows the line of Hermes's makers (`lacking`): a
person copies the first line that they see into another terminal, and that one fails there without
`curl`. Where `apt` is there, the setup offers to run the line that installs them, as for what the
recorder needs. Elsewhere the person installs them and says when they are there. It looks again
after either. On a Mac without Apple's command line tools `git` is there by its name, and starting
it opens a window of Apple's. The setup asks for the tools instead. Where Homebrew is there, it asks
for nothing, because the installer has Homebrew install Git. On Windows the installer brings its
own.

The installer and the sign-in have the person's terminal to themselves (`in_terminal`), and a Ctrl-C
is theirs, because a sign-in can have settings to take back. A second one ends them. The sign-in is
a process of its own: it starts Hermes in a way that is safe only where no second thread runs, and
the setup has one while it fetches what reads the words.

None of this can end the recording. Both roles run by then, what fails is said and leads to the next
step, and what was left out is named with its command. At the end stand questions that can be asked
now (`Setup.what_to_ask`). Where they are asked is said by `Setup.where_to_ask` alone.

## Extension points

Five things are added without changing JobOS:

- **Sources.** A source is anything that delivers segments in the ring format for a job. The
  built-in source is the desktop recorder. Another capture path pairs as a client does and speaks
  the same upload protocol, which [`docs/protocol.md`](docs/protocol.md) describes request by
  request. The server has no other interface for sources. A source that the recorder of JobOS can
  record with a capture module needs none of this.
- **Capture modules.** What the recorder needs to see and hear a source is a capture module. A
  Python package names one in the entry-point group `jobos.capture`, and the setting `capture` in
  `recorder.json` chooses it by the entry's name. The setting has two words of its own beside such
  names: `auto`, the default, for the built-in module of the system, and `none` for an X display and
  two PulseAudio sources that the settings name by hand. The module is a class that derives from
  `shared.Capture`, the base class of the modules for macOS and Windows. It says when recording is
  allowed and where the picture and the sound come from. The ring, its limits, the restarts, the
  status and the delivery stay the recorder's. The group is read when a recorder starts whose
  setting is neither word, and only the module that the setting names is loaded. Where it cannot be
  used, the recorder does not start and says why; otherwise the recorder makes one object of it once
  the ring is claimed, and asks it in every pass but those in which the directory of the ring is not
  there. Of the source the recorder knows what the module answers and nothing else. So it is the
  module that says what kind of source it is, what its own words for not recording mean, and what it
  needs on this computer, or that nothing is known of that. On Windows the recorder then lacks four
  things that the built-in module does for it, one of them that `jobos client stop` ends it. The
  code of a module runs with the rights of the account that records. `jobos client modules` lists
  what is registered, [`docs/capture.md`](docs/capture.md) describes the interface, and
  [`examples/jobos-capture-pattern`](examples/jobos-capture-pattern) is a package to copy from.
- **Engines.** Speech recognition is an interface with more than one implementation. A Python
  package names an engine in the entry-point group `jobos.engines`, and the setting
  `transcribe.engine` chooses one by the entry's name. The two built-in engines stand in the same
  registry. The group is read once when the server starts, only the engine that the settings name
  is loaded, and `jobos server engines` lists what is registered.
- **Engines for text.** What reads the words out of a picture of the screen is an interface too
  ([The words on the screens](#the-words-on-the-screens)). A Python package names an engine in the
  entry-point group `jobos.text_engines`, under the rules of the group for speech, and the setting
  `screen_text.engine` chooses one by the entry's name. The group is read once in a process, when an
  engine is first asked for, and only the engine that the setting names is loaded. The server's own
  process loads it as well, and asks it for its model and for what it lacks. A picture is read only
  in the process that is started for the reading. In both processes the variable that keeps ONNX
  Runtime from reporting to its maker is set before the engine is loaded. No command lists what is
  registered. Where the setting names an engine that is not there, the sentence that says so names
  those that are. [`examples/jobos-text-engine-fixed`](examples/jobos-text-engine-fixed) is a
  package to copy from.
- **Passes.** A pass is further work with the recordings, beside the pipelines of JobOS. A Python
  package names it in the entry-point group `jobos.passes`, and the setting `passes` names those
  that run, each with options of its own. The server runs each in a thread and gives it the
  recordings in the order of their arrival, the screen at a moment, a directory for what it
  derives, and a method that makes the owner's requests once the listener has shown that it holds
  the owner token. The server's address and the token are there as well, for a request that the
  method cannot make. The group is read once when the server starts, only the passes that the
  settings name are loaded, and `jobos server passes` lists what is registered. A pass that fails is
  run again after a pause and stops nothing else. [`docs/passes.md`](docs/passes.md) describes the
  interface.

The groups are read from the metadata of the installed packages, one package after the other. One
whose entry points cannot be read, as after an install on a full disk, costs its own names and no
other's, and the commands that list a group name it.

The interfaces of the engines, the passes and the capture modules and the client's protocol may
change until a first release.

## Decisions

**The client pushes; the server does not pull.** The alternative is a server that logs in to each
client and fetches what it needs. That needs a reachable address and a remote login on every
recorded computer, which means a tunnel and a privileged service there. Pushing needs neither, works
from behind any router, and reduces what a stolen client credential can do to delivering, to
deleting what its pairing delivered of the last 24 hours, to ending that pairing, and to asking for
the plan of a reader ([Listener and tokens](#listener-and-tokens)), which says how the reading of
the job's chats stands. Its cost is that everything is transferred. With the defaults, at 1920 by
1080 pixels and ten pictures a second at most, eight hours of video come to a third of a gigabyte
for a still screen, and to about three gigabytes for a desk at work, on Debian 13 with GNOME on
Wayland, where x264 encodes. On macOS 27.2, where VideoToolbox does, a still screen with a
photograph as its background comes to three quarters of a gigabyte. These were two machines, both
virtual, and each figure is worked out from ten minutes of recording or more. The desk was made for
the measurement: a terminal that prints, a text that is scrolled and a window that changes. On X11 a
still terminal full of small text comes to three gigabytes, which is worked out from five minutes.
No desk at work was measured on the Mac, and nothing on Windows. The protocol leaves room for a
server that asks for video only when it wants it.

**A server of its own beside the Hermes gateway, not routes inside it.** Capture, storage and
transcription are long-running and heavy, and Hermes does not supervise a plugin's processes. A
separate process also keeps the recorder's credential away from the gateway, whose sign-in gives a
terminal on the server.

**No third-party Python code in the server and the uploader.** A recorder is installed on computers
that have nothing else of ours; the fewer parts, the fewer ways for an install to fail. `ffmpeg` is
the one program JobOS expects to find everywhere. Capture adds what the system makes necessary:
GStreamer and the desktop's bindings on Wayland, a helper application on macOS. Recognition, of
speech and of the words on the screens, is the one thing JobOS does that takes packages, and it
stays outside this rule: the packages are optional, they are imported only in the process that makes
a transcript or reads a picture, and a program can take the place of each. A pass and a capture
module come in packages that the person adds, for work or for a source of their own ([Extension
points](#extension-points)), and nothing in JobOS needs one. One package comes with JobOS, and it is
data: `tzdata`, the rules of the time zones. Python asks the system for a zone first, and the
package for one that the system lacks. Windows has no database that Python can read, and a small
container can come without one. Some systems keep the older names of zones in a package that is not
installed by itself, while browsers still give those names. No module of JobOS imports it.

**Sound is kept, video for as long as the server is set to, and everything else is derived.**
Recognition and models improve; a transcript made today can be made again better next year only if
the sound is still there. Video is most of what an archive holds, so the limit on its age is on
video alone. The room that stays free on the disk (`min_free_gb`) is no such limit: the server stops
taking recordings there, and deletes none.

**Meetings are found from the size of the sound, not from what is in it.** Finding them has to
look at every recorded minute, and reading sizes decodes nothing. The price is the two limits
named above: any sound that the computer plays counts, and a call on another device is not seen.
Speech recognition, which is heavy, then runs only on the stretches that were found.

## Status

| Part | State |
|---|---|
| This design | written |
| Package, command line, paths per system | built; its tests run on Linux, macOS and Windows; a command to which the system refuses a file or a directory ends with one sentence and status 1, tried on Debian 13 for the settings, for a home directory and for the place of a picture; that a command on Windows writes UTF-8 into a file or a pipe on every Python is built and not yet tried there |
| Ring format library | built |
| Server: store, pairing, uploads | built; tried on Debian 13, on macOS 27.2 and on Windows 11: a computer ended its own pairing with the server there and with the server away, before `jobos client leave` had the ring delivered first; the owner ended a pairing while the recorder ran, and the recorder stopped recording; and the end that a client reports for a segment showed in the timelines of real recordings; on Windows 11 the records of an older JobOS were upgraded when a newer one first opened them, before the upgrade that gives each recording the number of its arrival, and on Debian 13 that one numbered 710 recordings within a tenth of a second, in the order in which the server had taken them; on Debian 13 too, beside a client of an older JobOS that slowly sent files of five seconds, with pictures and sound that ffmpeg had made, nothing was left under `incoming` of the uploads that a change of their file had cut off; built and not yet tried on a real system: that a question finishes an upload whose last piece had arrived, that a segment whose file is gone is taken again, that a command of `jobos server` says what it left out of a settings file that the server refuses, that `jobos server invite` says when no other computer reaches the address in its line, and that a connection that falls silent leaves no line in the log |
| Server: how long video is kept | built: `keep_video_days` deletes old picture segments while the server runs; tried on Debian 13 and on macOS 27.2 with recordings of a real recorder that had been given older dates: the old pictures were deleted, the sound stayed, and the timeline and `jobos server frame` said that the pictures are no longer kept; not yet tried on Windows or with recordings that grew old by themselves |
| Server: room that stays free on its disk | built: `min_free_gb` keeps 5 GB free unless it says otherwise, and a recording that would leave less is refused and delivered later; tried on Debian 13 with a server whose data lay on a file system of about a gigabyte and a recorder with the made-up picture of the example package: the server refused the recorder, `jobos client status` and `jobos server clients` said so, and the delivery went on from the same byte once another file was deleted; the page's sentence was seen in Chrome and in Firefox without a window, with a stand-in for the free room; not yet tried on macOS, on Windows or with a real screen |
| Server: deleting a stretch | built: `jobos server delete` and a recorded computer's own request delete the recordings of a stretch with their transcripts and records and with the words of the replies that rest on them, turn later deliveries of it away and finish after a crash; tried on Debian 13 with Xfce, together with the recorder of the same computer on its own screen and sound: the owner deleted while a recording was on its way, which was turned away and deleted on the computer, and a deletion that was asked for at the computer while the server was ended was carried out once the server ran again; with GNOME 48 the owner deleted two minutes, which took the whole recording that held them, the command for the picture of such a moment then said when it had been deleted, a meeting whose listed time reached into the stretch lost its transcript and got another one from the sound that was left, and a recording of five minutes was deleted at the request of the recorded computer; changed since then, and tried on Debian 13 with a real server and with programs in the place of the recorders, the recognizer and the agent: a longer form of a recording whose delivery was cut off, a record of a meeting that was written late, three pairings of one name, a recording that was being played, and what a killed server had left: a file made to be played, half a transcript, and the transcript of a meeting that had changed since; tried again after these changes on Debian 13 with GNOME 48, beside a recorder that recorded the screen and the sound in files of five minutes: the owner deleted the last four minutes, and the recording that the computer was still writing was turned away and deleted there when its five minutes were over; three minutes inside one recording took the whole recording, and the command named the time that it covered; a longer copy that had been made of a recording was turned away when the computer delivered it; with noise for the meetings and programs in the place of the recognizer and the agent, the agent wrote the record of a meeting without a break while the time of that meeting was deleted, and no record was left, and a meeting of which enough was left got a new transcript; a file that was marked so that the system refused to delete it was listed as not done, and was gone after the mark was taken away and the server started again; `--keep-notes`, `--day-notes` and `--day` with the present day did what they say; not yet tried on a real system: the words of the screens in a deleted stretch, the words of a reply, recordings of an earlier day, a server with several computers, and anything on macOS or Windows |
| Client: uploader | built; tried from Debian 13 and from Windows 11: recordings went to a server on another computer, and what was recorded while that server was stopped arrived once it was back; tried on Debian 13, with the server on the same computer: `jobos client status` said how many recordings were still to be delivered; while the server was away for three minutes over the end of a recording, the status named it after eight seconds, everything had arrived within a minute of its return, and the timeline had no gap; and `jobos client leave` delivered everything, with the files that the recorder had just closed, in sixteen seconds where the server had answered all along, and nothing in its thirty seconds where the server had been away for four and a half minutes before, because the uploader then waited for up to five; and on Debian 13, with the real server and ffmpeg, but with pictures and sound that ffmpeg made itself, files of five seconds and an uploader that began each pass at once, each of 632 files arrived once and with every byte that its writer left, also where the delivery of a file was slow and where ffmpeg cut the files itself; on Debian 13 too, with the real recorder, server and ffmpeg, pictures and sound that ffmpeg made and files of five seconds, the ring lay on another file system than the computer's data, and the computer left one job and was paired for another while the directory of the ring was moved to another place and the recorder went on running: once the directory was back, the 12 recordings of the first job, for which the server had been away, were set aside as their writers had left them and none of them was sent, and the 18 of the second all arrived whole; no volume was pulled out and attached again for that, and it has not been tried on macOS or on Windows; built since then and not yet tried on a real system: a server that is away is looked at every minute, `jobos client leave` ends a wait of the uploader, the status says when the recorder tries again and with what words a server refuses the recordings, and a recording that lost its writer with the power is delivered with the end of its content |
| Client: the end of a call | built for Linux, Windows and macOS; tried on Debian 13 with Xfce, in a virtual machine with four processor threads and PulseAudio 17, with a page in Chromium that talks to itself over WebRTC, a stand-in for the recognizer that hears words wherever there is a voice, and a script that asked every two seconds for the next record: a call that was hung up was known to be over 9 seconds later, and its record was due 18 seconds after the end; one whose person was muted for two minutes, while the page held the microphone, did not end meanwhile, and its record was due 19 seconds after the end; one beside music in another tab, which played on, was taken for over two minutes after the end, and its record was due after 154 seconds; one whose page let go of the microphone for 110 seconds, and one in which nobody said a word for six minutes, did not end meanwhile either; a video without a microphone, over which somebody spoke, was no call, and its record was due once five minutes of silence had arrived; asking the sound server took 2.1 seconds of processor time in ten minutes; not yet tried: a call in a meeting program, a desktop with PipeWire, and Windows and macOS, whose parts have met stand-ins alone |
| Client: deleting a stretch | built: `jobos client delete`; tried on Debian 13 with Xfce, with the recorder on the computer's own screen and sound and the server beside it: the computer deleted its last seconds here and on the server, and recording went on; with GNOME 48 on Wayland it deleted its last five minutes, the recording that was being written here and the one before it on the server, and ten seconds later it recorded again without a question of the desktop; with the recorder on test pictures and a stand-in for the server also a stretch in the past, a file in use, a recorder that hung and a computer that left; changed since then, and tried against a real server with the recorder's part played by a script: a command that was ended after it had written the deletion down, in its pause and during the removal, and a server that could not remove everything at once; tried again after these changes on Debian 13 with GNOME 48 on Wayland, with a real recorder and a real server: the computer deleted its last six minutes here and on the server within about a second and recorded again eleven seconds after it had paused, without a question of the desktop; a command that was killed once it had written the deletion down, in its pause or during the removal, and one whose terminal was closed, were finished by the recorder in 65 to 75 seconds, a recording that was still open then at the end of its five minutes, and the computer went on recording by itself; a pause of the person's stayed; with the server ended the deletion waited, and it was carried out 43 seconds after the server ran again; a damaged list of the deletions kept every recording from being sent until it was moved away; with the ring on a volume that was away, for which a file system in a file stood, the deletion waited for the volume; changed since then, and tried again there with the real screen: in nineteen tries the share was ended at the desktop's sign up to five seconds before the command, and the stop was kept each time; with the volume away, with and without an empty directory in its place, and with a server that deleted, one that refused and one that was ended, the recordings of the stretch on the volume were gone within two minutes after the command and never reached the server; changed since then, and tried on Debian 13 without a desktop, with a real server and a made-up recording in five small pieces, after the second of which the command was given: no further piece was sent where the server refused the deletion or had not carried it out yet, and a server that had carried it out turned the third away; with a stand-in for an encoder that does not end, recording was allowed again a minute after the command; changed since then, and tried there with a real server and a recorder that had nothing to record: once its settings named another directory, the command said how many recordings of the stretch are in the one that the recorder records into, left them there and ended with an error, and once the settings named that one again, the same command deleted them, also where a recorder had been started by the other settings in between; tried on macOS 27.2, in a virtual machine with a real recorder and the server beside it: `jobos client delete --last 1m`, given seventeen times while the computer recorded, deleted the recording that was being written each time and once an earlier one on the server; nine stops in the menu bar, from five seconds before the command to nearly five seconds after it, were kept, and after the other eight deletions recording went on by itself; changed since then, and tried there again: three stops in the menu bar, from four seconds before the command to one second after it, were kept, and after three deletions without a stop recording went on by itself; not yet tried on Windows |
| Client: a pause with an end, and what is left out | built: `jobos client pause --for`, tried on Debian 13 with Xfce, also with the computer asleep over the end of the pause and with its clock set back; `jobos client leave-out` with the list and its commands, tried there too; the recorders of a Mac, of Windows, of Linux with X11 and of a GNOME that runs JobOS's extension leave applications out, and on every other desktop on Wayland nothing is left out; tried on Debian 13 with Xfce, in a virtual machine without a graphics chip, with the window of a test program: none of 1,388 pictures showed it in 73 appearances while it was on the list, among them some beside a busy processor, with Alt+Tab, over a lock, a change of files and a new start of the recorder, and while it was not on the list the film had each of nine; the windows of KeePassXC and of GNOME's Passwords and Keys were found; not tried there: the encoder of a graphics chip, and two monitors; tried on Windows 11, in a virtual machine without a graphics chip, with the window of a test program: none of 3,542 pictures showed it in 217 appearances while it was on the list, among them some with a busy processor, with Alt+Tab, over a lock and over a change of files, and while it was not on the list the pictures of 23 of 24 appearances showed it; with a graphics chip of NVIDIA, where the screen is read through Desktop Duplication, it came 35 times on one screen and 13 times on the second of two, and private windows of Edge and of Chrome three times each, and no picture showed them; short presses of Alt+Tab, each in a virtual machine without a graphics chip, with the window of KeePassXC wholly behind others or minimized: on Debian 13 with Xfce 150 of 0.05 to 0.15 seconds, on Windows 11 300 of 0.05 to 0.4 seconds, and 50 under the window manager of MATE, and no picture had the view of the windows; not tried so: KDE, and a graphics chip; private windows of browsers are left out where [the guide](docs/leave-out.md#private-windows-of-browsers) says so, tried on Debian 13 with Xfce, on Windows 11 and on macOS 27.2, each in a virtual machine, with films in which a page of one color stood in a private window, with Firefox on all three, with Edge on the first two and with Chrome, Brave and Opera on Windows: no picture showed the page, and with private windows recorded the films with Firefox and Edge on Debian, with Edge on Windows and with Firefox on the Mac had it; those were browsers in English, and the windows of Edge on Debian and of Chrome on Windows were also known in German and in Hebrew; on Windows 11 also on the second of two screens, which a virtual display driver made, and with every processor busy, where the page was in none of 906 pictures over twenty openings of Edge and Chrome; tried on Debian 13 with GNOME 48 on Wayland, in a virtual machine without a graphics chip, with one screen and with two, with the window of a test program that had the name of KeePassXC: no picture showed it when it was opened, minimized, covered, moved from one screen to the other, lay over both or was closed, nor in the overview or among the small pictures of Alt+Tab; KeePassXC and Bitwarden were found there, and so were private windows of Firefox and of Edge; not tried: a GNOME desktop on a real computer, and two real monitors |
| Client: the log of the windows | built: which window was in front while the screen is recorded, with its title unless the person keeps the titles out, and from when to when nobody touched a key or the mouse, on a Mac, on Windows, on Linux with X11 and on a GNOME that runs JobOS's extension; tried on Debian 13 with GNOME 48 with windows of test programs, one of them with the name of KeePassXC: the lines had the two others, and only that something was left out while that one could be seen; tried on Debian 13 with Xfce, on Windows 11 and on macOS 27.2, each in a virtual machine, with KeePassXC on the list on the first two and TextEdit on the Mac: the lines had the windows that the system named, within about a second, and nothing of the application on the list; on the same three six and a half minutes without a key or the mouse, beside a window whose text went on changing, were noted within two seconds at both ends, on Debian and on the Mac also without a window in front; tried on Debian also with a lock, a pause and a deletion; not tried: two monitors, and days without a server |
| Client: recorder on Linux | records on X11 (tried with Xfce on Debian 13, most recently as the unit that starts at login) and on Wayland (tried with GNOME 48 on Debian 13, also as the unit that starts at login: after the one sharing dialog it recorded again without a question after a start, an unlock, a resume and a new pairing; a share that the desktop ended for a dark or a locked screen, another resolution or another scale was opened again by itself, and one that the person ended paused the recording; a second recorder for the same ring was turned away); all of that was tried while the recorder took thirty pictures a second unless told otherwise, with a key frame every two seconds; with ten pictures a second and a key frame every five seconds, which are the defaults now, it recorded on Wayland over many changes of files without a break: each file of the picture was named by the second in which it began, within five seconds of its boundary, and the timeline showed one stretch; in two days of recordings no file began before its boundary; there too, while the share could not be opened the status went on saying so until an opening succeeded, and a recorder that started removed what an unfinished save of the permission had left; a recorder that was ended with `kill -9` was said to have ended 0.3 seconds later, by the lock on the ring, and where it was the one that starts at login, systemd started it again and it recorded sixteen seconds after its end without a question of the desktop; since the recorder holds every capture module to the pairing and the pause, it recorded on Wayland for more than half an hour, and once the sharing dialog had been answered it recorded again without another question six seconds after a resume, five after a start and nine after a command had unlocked the screen; a share that the person ended at the desktop's sign paused the recording there too, also where `jobos client delete` followed up to five seconds later, in nineteen tries of nineteen; with the ring on a volume that went while it recorded, the recorder waited, made nothing in its place, and began a new file five seconds after the volume was back; on Debian 13 too, with pictures and sound that ffmpeg made and files of five seconds, the recorder, its uploader and its encoders were stopped together twelve times, for seven or sixty seconds, while an encoder ended its file: each of these files was ended whole, and all 71 of that run reached the server; with recorders that recorded nothing, `jobos client status` and `jobos client stop` found one whose settings had named another directory since its start, and one that had waited for its directory ended as at a start when it found it claimed; built and not yet tried on a real system: that an encoder which the computer's sleep interrupts still ends its file; on X11, on Debian 13 with Xfce, a second copy of JobOS (`jobos --home DIR`) recorded with the present defaults for 25 minutes, in files of five minutes, while the first copy recorded the same screen; changed since then, so that one writer of the sound goes on from one file to the next, and tried on Debian 13 in virtual machines, beside a recorder without the change and with a tone by which a missing word would show: none of the sound was missing or doubled at 42 changes of files with Xfce and at 52 with GNOME 48 on Wayland, on a calm and on a busy computer; another output that became the default one was taken up within half a minute, and at the new programs nothing was missing; with Xfce the file of the sound was closed 47 seconds after the end of a call in Chromium, into which a recorded meeting was played, and was at the server a second later; a microphone or an output that is unplugged has been tried only with devices that a program made; no Wayland desktop but GNOME has been tried; a loss of power while it records was tried in a virtual machine with Xfce and x264 |
| Client: recorder on Windows | records through GDI (tried on Windows 11 in a virtual machine without a graphics chip, where Desktop Duplication cannot begin: at every start the recorder gave way to GDI at once, and the picture began within seconds; pause, resume, Ctrl-C and a restart of the computer were tried there too); and through Desktop Duplication, with the encoder of the graphics chip (tried on Windows 11 in a virtual machine that was given the GeForce RTX 3050 of a laptop, with NVIDIA's driver 621.47, on one to three screens that a virtual display driver made, and on no real monitor: ten minutes of work, five of a screen that stood still, a film that filled the screen and a program that took the whole screen for itself; two screens side by side, one above the other, and with the second one upright or on its head; three screens side by side, which are wider together than the chip encodes, were encoded with x264, and there the picture stood still for three and a half seconds at the one change of files that was tried, because each screen has two programs that read it then, and Windows lets only four at a time use Desktop Duplication; with a second screen on an adapter without Desktop Duplication both were read through GDI after 19 seconds; after the lock screen, a question for an administrator, signing out and in and a new start of the graphics driver the recording went on by itself; no two pictures had the same time in 48 files with the encoder of the chip, and no two key frames were more than about seven seconds apart; the chips of Intel and AMD have not been tried); a second recorder for the same ring said that one runs already and ended, while a mutex alone claimed the ring; changed since then, so that one writer of the sound goes on from one file to the next and that of the picture ends only once the next file has begun, and tried on Windows 11 in a virtual machine, beside a recorder without the change: at 42 changes of files, on a calm and on a busy computer, none of the sound was missing or doubled and nothing of the picture was missing, the recordings had a key frame every five seconds, and the names of the files were right where the computer was set to another time zone; where a minute of a recorded meeting had been played, the file of the sound was closed 47 seconds after its end; changed since then, so that what ffmpeg says while it hands over the pictures is read, and tried there for eleven minutes on a busy computer: beside it a recorder without the change showed a picture that stood still for more than half of that time, because ffmpeg waits once its words have filled a pipe, and that of the recorder with the change never stood still; that a lock on `recorder.lock` claims the ring and tells at once whether a recorder runs, that `jobos client status` finds a recorder whose settings have named another directory since its start, that `jobos client stop` ends it, that ffmpeg is found among winget's links, and that the file of a still screen holds a picture after 13 seconds where x264 encodes, are built and not yet tried on Windows; since the feeder gives each picture its time, no two pictures had the same one in 11 files that were recorded there with x264, where up to 125 of a file had it before; a loss of power while it records was tried in a virtual machine with x264 |
| Client: several screens | built: all screens of a computer in one picture on Windows and on Linux with X11, or the main one alone, by `jobos client screens`, and what `jobos setup` and `jobos client status` say of it; on a GNOME that runs JobOS's extension each screen that the person shares in the desktop's dialog, with a permission for each set of them; tried on GNOME 48, in a virtual machine with two screens: both were in one picture, also with the first one enlarged to 150 percent, the window of a test program with the name of a password manager was in no picture while it was moved from one to the other, and 17 and 18 seconds were missing when the second screen was unplugged and plugged in again; tried on Windows 11, in a virtual machine without a graphics chip, with a second screen that a virtual display driver made: GDI gave both in one picture; the window of a test program with the name of a password manager was in no picture, neither on the second screen nor across both, also with a zoom of 150 percent on either screen and none on the other; `main` and `all` counted while the recorder ran, and with `main` that window on the other screen made nothing gray; a new file began when the second screen was taken away and when it came back, with two to three seconds missing the first time and five to seven the second; tried on Debian 13 with Xfce, in a virtual machine, on a display that the X server was told to divide into two monitors: `all` recorded the whole display and `main` the primary monitor, and with `main` the test program made the picture gray on that one and not on the other; a day on which a screen went and came back was tried on a server with pictures that ffmpeg made: `jobos server frame` gave each moment in its own size, a download over both changes came as three files, and the page played over both; there a press shows the picture of a moment in its own size, tried with one and with two screens in windows of 1,440 and of 360 pixels, in Chrome 159 with a mouse, a finger and the keyboard, and in Firefox ESR 153 with a mouse; not tried: Desktop Duplication with several screens, for which a graphics chip is needed, three screens, screens one above the other, and two real monitors |
| Client: recorder on macOS | records through the helper application, started by launchd at login, and from a terminal with that terminal's permissions; tried on macOS 27.2 on Apple silicon, in a virtual machine: `jobos client helper build` built the application, signed ad hoc, `jobos setup` and `jobos client allow` had macOS ask in the application's name, the build replaced no application under a running recorder, and after a build that differed macOS was asked anew; nothing was recorded while the display slept or the screen was locked, the recording went on by itself once the display woke, and Stop Sharing in the menu bar paused it; changed since then, and tried again on macOS 27.2, in a virtual machine: by the lock on the ring a second recorder was turned away, and `jobos client stop` ended the one that ran; 24 of 33 clicks on Stop Sharing reached the recorder, and each of them paused the recording and ended both streams within six seconds; after a stop in the last half second before a change of files macOS went on showing a use that was over, and Stop Sharing did nothing on such an entry; after each of six locks of the screen the recording went on by itself within ten seconds after the unlock; changed since then, so that no file is begun after a stop that is known by then and a stream that has only just begun is stopped by macOS's own call, and tried there again with new files every minute: 16 of 19 clicks paused the recording, five of them in the half second before a change of files, after which none was begun, and five up to 0.12 seconds after it had begun, and nothing stayed in the menu bar after any of the 16; the other three, 0.12 to 0.17 seconds after a change of files had begun, were lost and the recording went on; an interrupt from the terminal in the first quarter of a second of the streams left nothing either, five times of five; what a program had left that ended while macOS started its stream was gone once the person had logged out and in again, in one try; after each of three more locks the recording went on by itself within eleven seconds after the unlock; changed since then, so that both streams go on from one file to the next and ffmpeg cuts the files, and tried on macOS 27.2 on Apple silicon, in a virtual machine: with files of one minute no program began or ended over ten changes of files, none of the sound was missing at any of them, and the picture went on as it does inside a file; each of 39 clicks on Stop Sharing paused the recording, twenty of them within 0.3 seconds before or after a change of files, and nothing stayed in the menu bar; after each of five locks of the screen, and after a display that had slept, the recording went on by itself within five seconds; another size of the screen began new files of the picture and left the sound alone, and another microphone was taken up within the same file, after less than half a second of silence; with the files of five minutes that are the default it recorded for an hour over thirteen changes of files, as one stretch and with nothing missing; changed since then, so that the application is signed with a certificate that JobOS makes on the Mac, and tried on macOS 27.2 on Apple silicon, in a virtual machine: the update that changed over to the certificate had macOS ask once more, and the next ones, each with an application that had changed again, asked nothing and left two to five seconds without a recording, also after a restart of the Mac and over SSH with nobody at the screen; changed since then, so that a file of the sound also ends early, where a call has fallen silent or silence costs too much, with a new encoder and the same stream, and tried on macOS 27.2 on Apple silicon, in a virtual machine: after nine minutes of speech the file was closed 46 seconds after the last word and was at the server two seconds later, it was closed once more a minute after that and then no more, and five minutes of silence after the speech took as many bytes as before any sound; at twelve early closes that fell into speech 0.09 to 0.13 seconds of it were in neither file, and at two changes of files at the end of their five minutes none was missing; each of three clicks on Stop Sharing within 0.6 seconds of an early close paused the recording, and neither the sign in the menu bar nor the dot beside the clock changed at an early close or at a change of files; changed since then, and not tried on a Mac: the sound begins anew once the microphone is allowed or forbidden while the recorder runs; not tried: an earlier macOS, a Mac that is not a virtual machine, an Intel processor, a microphone that hears something, a computer that sleeps, streams that go on for much longer than an hour, and a stop in the menu bar where JobOS and not a terminal has the permissions; leaves the applications on the list out of the picture and of the sound: tried on macOS 27.2, in a virtual machine, with the helper application alone, before the recorder used it, and with windows of one color in the place of a password manager: such a window came 49 times, on a screen at rest, with every core busy, beside a reader that stalls, covered and in full screen with Mission Control over it, in small in Stage Manager, under an icon in the menu bar, and as one that its program keeps out of recordings, and none of 1,672 pictures showed it; in the controls without the list it was there, but for the last kind, which macOS 27.2 has in no picture; its tone was in no sound while another program's went on; the film was gray for 0.35 seconds at most when a window came; the small picture that the Dock shows of a minimized window is recorded; not yet tried: the recorder with the list on a Mac, a real password manager, macOS 15 and 26 |
| Client: several screens of a Mac | built: the helper application puts all of them into one picture, or records the main one alone, and where it is older than that the status and `jobos client screens` say that it records the main one alone; tried on macOS 27.2 on Apple silicon, in a virtual machine whose second display was a virtual one: the recorder went on, in a new file each time, when that screen came, had another size, lay on the left and above, was the main one and went away while it was that, after both screens had slept, and when the main one alone was chosen and then all of them again; about four seconds at the most were missing between two files; a window of one color in the place of a password manager was in no picture when it opened twelve times on one screen or the other, when it was moved between them and while it lay over both, and neither were the private windows of a made-up browser; a window that is known by its title alone made only those screens gray on which it lay, also where one screen had two pixels per point and the other one, whichever was the main one; Stop Sharing on two pages of its menu paused the recording each time and left nothing in the menu bar; a recorder that already ran when the second screen came went on once that one was the main one, where the one before had recorded nothing; not tried: a monitor on a cable, a MacBook whose lid is closed, more than two screens, and a real password manager on a second one |
| Client: the icon | built: an icon in the menu bar of a Mac, beside the clock of Windows and in the panel of a Linux desktop, which shows the state of the recording, a menu with the pause, the application in front, the last minutes and the page of today, and a notification when nothing is recorded for five minutes although somebody is at the computer; it starts at login with the recorder; tried on macOS 27.2 on Apple silicon, in a virtual machine, with invented states and no recorder: the five symbols in a light and a dark menu bar, the menu by mouse and by keyboard, and what VoiceOver reads; and with JobOS itself: the start by launchd, macOS's question with either answer, a notification after five minutes, a new build of the application while the question was open, a new start after "Quit & Reopen" and after `kill -9`, a logout with the next login, a restart of the Mac, and an uninstall; tried on Windows 11, in a virtual machine, with a JobOS that uv had installed, its own server and its own recorder: the setup, the start after a login, each item of the menu, the notification five minutes after the recorder's end, also held back while a browser filled the screen, an update and the uninstall, and with invented states the menu by keyboard, at 100, 175 and 200 percent, and a restart of the Explorer; tried on Debian 13, in virtual machines, with Xfce and with GNOME 48 with the extension AppIndicator and without it: the five pictures, the menu, a pause that ended by itself, a deletion, a notification after five minutes without a recording, the page of today after a new login, the desktop's question for the screen, an update, an uninstall, and a Python without the GLib bindings; not tried: a notification after a pause of an hour, a full disk, a second monitor with Windows, Windows 10, KDE Plasma, Ubuntu and any other Linux desktop |
| Start at login on the three systems | built: `jobos server autostart` and `jobos client autostart` install a systemd user unit, a launchd agent or a value of the `Run` key, and `jobos server stop` ends a server; tried on Debian 13 with Xfce and with GNOME 48, on macOS 27.2 and on Windows 11: the server and the recorder came back recording after the machine was started again, and with GNOME 48 also after a logout and a login; `on` left alone what was started by hand, and so did `off` on Debian 13 and on macOS 27.2; all of that before the last changes to the lock on the ring, to a share on Wayland and to the names of the agents on macOS; the server's systemd unit has systemd wait longer after each failure, from ten seconds up to five minutes, which was seen on Debian 13 with systemd 257, where a corrected server came back when the wait ran out and `jobos server autostart on` started it at once; not tried with an older systemd; on macOS 27.2 launchd kept starting a server that could not start, and a corrected one came back; `on` and `status` say where the entry is switched off under Login Items, tried on macOS 27.2; `on` starts nothing where the role's program would refuse its settings, looks for the role for five seconds after a start, and ends with status 1 where the role has ended by then; an earlier form of it, which took a role that was only slow for one that had ended and wrote an entry from any shell, started both roles on Debian 13 with GNOME 48 and on macOS 27.2, and on macOS 27.2 it said of a recorder that found no ffmpeg that it had ended right after its start; on Windows only a form before both was tried; the present form was tried on Debian 13 with GNOME 48: it told a server that was held up at its start from one that had ended because its port was taken, started no server beside a settings file that the account may not read, left the recorder's entry as it was in a shell that finds no ffmpeg, and gave a second copy of JobOS an entry of its own, and `jobos server autostart status` named a server that was started from an older JobOS, with the two commands that start it from the installed one; once in eighteen times `on` right after `jobos server stop` started nothing, because the process of the ended server was still there; built since then and not yet tried on a real system: that `on` starts a role that does not run whatever systemd says of its unit, that it starts nothing beside other settings that the role refuses, such as a capture module that cannot be used; tried since on Debian 13 with Xfce, with `env` before the Python in the unit: a server and a recorder of a JobOS below a directory with an apostrophe and a blank in its name came back recording after the machine was started again, and systemd started a recorder again that was killed, and none that was told to end or that refused its settings; not yet tried on macOS and Windows: that `on` writes no entry that would lack ffmpeg in a shell that finds none |
| First run and install scripts | built: `jobos setup`, `install.sh` and `install.ps1`; tried, before their last changes, on Debian 13 with Xfce and with GNOME 48, on macOS 27.2 and on Windows 11: each script installed from a directory on the computer, and the setup was run at a terminal with its questions answered, to its first picture; on Debian 13 also with questions declined and interrupted, and with GNOME 48 for a server on another computer; the wait for the first recording counted down in one row of the terminal with GNOME 48, on macOS 27.2 and on Windows 11, and a terminal that is made narrower meanwhile keeps pieces of the row; on Debian 13 with GNOME 48 and on macOS 27.2 `install.sh` brought a JobOS from a Git repository on the computer up to date while the server and the recorder ran, and kept what was installed beside it, and `jobos --version`, the first line of the server's log and, with GNOME 48, the recorder's status named the commit; on Debian 13 it used a uv that was in the directory of uv's own installer and not on the `PATH`; with GNOME 48 it brought JobOS up to date twice more, beside an archive of 700 recordings of which nothing was lost, kept the recognizer and two other packages, and said at a third time that JobOS was up to date already, and `jobos client status` and `jobos server autostart status` named the recorder and the server that still ran from the older JobOS; on Debian 13 with Xfce `install.sh`, before its last words were changed, brought a JobOS up to date from a directory into which a packed archive had been unpacked, and named its commit; the scripts install JobOS on Python 3.13 from the packed archive of the main branch, for which a computer needs no Git ([Install and upgrade](#install-and-upgrade)); each script has installed JobOS from its network address, and so from that archive, on a computer without JobOS and without uv: `install.sh` on Debian 13 with GNOME 48, fetched with wget where there was neither curl nor Git, and on macOS 27.2, and `install.ps1` on Windows 11 in Windows PowerShell 5.1, and `jobos --version` named the commit of the main branch each time; on that Mac, which lacked Apple's command line developer tools, macOS offered to install them while the script ran, and the install went on to its end unanswered; run again on Windows 11 with JobOS there, in the PowerShell ISE and before its last words were changed, `install.ps1` changed nothing while the server ran and named the steps, and with nothing running it went through the update and found nothing newer, so no newer JobOS has come in by it yet; the setup was tried on Debian 13 with GNOME 48 before its last changes: with `--join` it paired a computer whose recorder ran and asked nothing, where the person refused to share the screen it went on to its end and said there that the computer is not recording, it ended its wait for the first recording when the server was stopped, and on a terminal of forty columns three of its sentences still broke within words; `install.sh` and the setup as they are now were tried with GNOME 48 on a computer without uv: the script installed uv and, from a clone, JobOS on the Python 3.13 of the system, and the setup, given the job, the computer's name and `--yes`, had the computer recording after 54 seconds, of which about 40 were the wait for the answer to the desktop's dialog, where the only screen was chosen already and a click on it took the choice away; built and not yet tried on a real system: that a script installs JobOS anew where the upgrade fails, also over an installation that uv left damaged, that it does not say of a version without a commit that JobOS was up to date already, and that `install.ps1` brings an installed JobOS up to date and changes nothing while a program of it runs; and of the setup, that it starts the recorder of a computer that is paired already, and ends with status 1 where the settings file of the recorder or of the server is refused or another program has the server's port; the agents in the setup were tried on Debian 13 with Xfce: Hermes's installer refused at first, because Git was missing, and the setup said so and went on to its end; with Git it installed Hermes Agent 1.1.2, opened the sign-in up to OpenAI's page, where it was ended, and gave the agent the job, and the computer recorded all the while; on Windows 11 the setup installed Hermes Agent as well, in 28 minutes on a slow computer, and went on to its end; built and not yet tried: that install on macOS, and that the setup installs a missing Git with `apt` for that installer; the question whether to look at the first recording in the browser was tried on Debian 13 with Xfce: Enter opened Firefox with the page, signed in, at the moment at which the recording begins, and the setup went on in its terminal, and a no named the path of the picture; with the short first film the question came 23 seconds after the start of the recorder in each of three runs there, two keys pressed in the countdown answered no question, and Firefox played from the short film into the next one without a jump of the clock on the screen; the same with GNOME 48 on Wayland, where the desktop's dialog came only after the Enter for which the setup waits once it has said what the dialog is, and the question came 25 seconds after the first picture while the countdown changed the screen, and 75 seconds after it on a screen at rest, each time without a gap between the two films; not tried on macOS and on Windows; on macOS 27.3.1, in a virtual machine with neither Homebrew nor Apple's command line tools, the setup said in one sentence each that Homebrew's installer could not be fetched without a network and that it had broken off after a Ctrl-C at the password, its line then brought Homebrew, the tools and ffmpeg, a second time after the network had gone away while the tools were fetched, the setup built the helper application, and the recorder recorded once macOS's questions were answered, and by itself after a restart; an account that does not administer that Mac got its sentence from `jobos client check` and the setup; on Windows 10 22H2 without `winget` the line that brings it and ffmpeg was typed into a terminal, with a network and without one, and the setup has not run it there yet; on Windows 11 25H2 in a virtual machine on which Smart App Control was on before anything of JobOS was there, `install.ps1` installed JobOS on the Python of python.org, which winget brought, and put `jobos.cmd` in the place of the `jobos.exe` of uv (`jobos/app_control.py`): the setup with both recognizers, a recording, a search and a restart followed, and Windows refused nothing |
| Installing through a person's own agent | built: `docs/agent-install.md`, which a coding agent follows and which the README names in one sentence to say to it; tests hold that the guide gives every command in it and that it says what is recorded before the command that starts the recording; tried: a Hermes agent followed it on virtual machines with Debian 13, Ubuntu 26.04 and Windows 11, up to the first picture of the screen; not yet tried: macOS, another agent than Hermes, and a real computer |
| Updating | built: `jobos update`, with `--copy-records`, and `jobos update --finish`, which says at its end what the person of a recorded computer was not told yet of what is recorded there (`jobos/client/told.py`, tried on 30 December 2026 on Debian 13 with Xfce on a computer that the version before it had set up: the update said it once and the next one nothing; not yet tried on Windows, on macOS, on Wayland or with several screens); tried on 29 December 2026 with real programs on Debian 13 with GNOME 48 on Wayland, on Windows 11 and on macOS 27, the update itself from the archive of the main branch: a server and a recorder that start at login were ended and started again from the newer JobOS, and every recording was there afterward; `--copy-records` with the way back, an update that found nothing newer, one without a network, one with a recorder that was paused, and one beside a server or a recorder that was started by hand did what [the guide](docs/update.md) says, which has the rest of what was tried and for how long nothing was recorded; on Debian a Hermes agent with a running gateway was beside them; on Debian 13 with Xfce, where an account had two JobOS, an update of the one left the server and the recorder of the other running, without a gap in the recording, the line that it named took the recorder over, and `jobos update --finish` of each then left the role that the entry of the other started; not yet tried: an update beside another JobOS on Windows or macOS, one beside a Hermes agent there, on a disk that is full, and on Windows from a JobOS that was installed from a clone, and three things that were changed after the trials: the last words of both install scripts, an update on Windows from an archive that finds nothing newer, and one that is broken off while uv works |
| The recognizers | built: `jobos words`, `jobos words install` and the question in the setup; tried on 30 December 2026 in virtual machines on Debian 13 with Xfce, on macOS 27.2 on Apple silicon and on Windows 11, each with uv, with the packages and the model from their publishers, and with a recorder that ran: on the first two the server and the recorder went on, on Windows the recorder stopped for six and for nine seconds, and the server read the first recordings after that; on Windows also without Microsoft's runtime, which winget then installed after two yeses, and on macOS an update after the install, which kept both; on Debian 13 also without a network, with a disk that filled up while the packages and while the model were fetched, ended with Ctrl-C and killed: each time JobOS stayed as it was and the recorder went on, and where only the model could not be fetched, the recognizer for the screens was installed; not yet tried: Windows on ARM, macOS on an Intel processor, the full setup with its question on macOS, a window on Windows that is closed while uv works in it, and the page that this window opens once more at its end |
| Telling of a newer JobOS | built: after a person's yes the server or the recorder asks GitHub once a day for the newest commit, `jobos client status` and the page's view of the computers say that there is one, and `jobos update --look` says how it stands and switches it; its tests have a stand-in for GitHub; GitHub answered the request itself on 29 December 2026, from Ubuntu and Windows Server with Python 3.13 and 3.15, and one from the Python of an installed JobOS on macOS 27.2; on a Windows 11 that had just been installed GitHub's certificate was refused until `curl.exe` had asked GitHub and Windows had fetched the root for it; not yet tried: an installed JobOS that looks by itself and finds a newer one, and a network that has no way out but a proxy |
| Removing JobOS | built: `jobos uninstall` shows what is on the computer, asks twice and removes it, the tool last; its tests have stand-ins for the systems' own tools, for uv, for Hermes and for the commands of the AI agents, and build 1,337 made-up states of a computer from numbers, of which an everyday run takes 555; tried on Debian 13 with Xfce, with uv, systemd, Hermes Agent 1.1.2 and a real server and recorder, by scripts and at the desktop's own terminal: after a no to the second question the recordings, the records and the settings were there, two small files of notes with the recordings (`recorded-for.json` and `uploaded.json`), and nothing else of JobOS's, and with `--delete-data` only the person's own files; the last recordings reached the server before the pairing ended, and none that had been deleted did; a command that was ended with Ctrl-C went on when it was run again; the picture that an agent had looked at went with the plugin; a second copy of JobOS stayed whole while the first was removed; and after a restart nothing of JobOS started; with two JobOS in one home there, `--delete-data` of the one took its tool alone and the other recorded on, and a server that its entry had started went with it; changed since then and not tried again there: what stays noted of a deletion while the disk with the recordings is away, the counts of an agent's requests, and the notes that stay with a recording which could not be removed; with entries in AI agents it was run in its tests alone; tried on macOS 27.2, typed in Terminal: what the plan named went, the recordings that were to stay were unchanged, System Settings listed JobOS no longer, and a second copy of JobOS ran on; tried on Windows 11, typed in Windows PowerShell: what the plan named went, the recordings that were to stay and what lay behind a junction were unchanged, the lines that it printed removed what they name and nothing else, and nothing of that JobOS was left at the end; a second copy was removed there while its recorder, its server and its icon ran, and the ordinary one beside it stayed; not yet tried: a Hermes agent on macOS or Windows, a Wayland desktop, a disk that is really away, a server on another computer, the reader's session in a browser, and a package that keeps files of its own |
| Timeline | stretches of recording to the second they ended and a picture at any moment, from the command line and the owner API, tried with the files of real recorders on Debian 13, on macOS 27.2 and on Windows 11; a page of the server whose timeline shows the last twelve hours or one day of a job and plays a recording with its sound (`jobos server page`), tried with the recordings of a real recorder in Firefox ESR on Debian 13 with GNOME 48, in Safari and in Chrome on macOS 27.2 and in Microsoft Edge on Windows 11: the day and its bars, the picture at a clicked moment, the recording played from there and, in each of them but Chrome, a meeting's transcript beside the player; changed since then, and tried in Firefox 153 on Debian 13 with GNOME 48, in a window of three sizes down to 1024 by 600, with the recordings of a real recorder over two days: one bar for a computer that was paired seven times in a day, a click and a key that land on a recorded moment, the picture and the button below it in sight together, a link from before the change, and a recording that plays on into the next file with a break of less than a second; built since then, run in Chrome and in Firefox without a window against recordings made for the test, and not yet tried on a real desktop: a recording that plays on over a new pairing, a key with Alt, Ctrl or the command key that is left to the browser, views with a link and an address for each, and an address that begins a clean page in a tab that was signed in; built since then as well, run in Chrome 159 and in Firefox ESR 153 on Debian 13 without a window, with a real server, and not yet tried on a real desktop, in Safari or in Edge: the last twelve hours, with which the page opens, over a midnight, with recordings that ffmpeg made, on whose bars the ones with sound stood high; the keys `j` and `k`, which went through their four meetings; a chosen stretch, which was dragged with the mouse, typed into the two fields and trimmed with the keys, with its six pictures, and of which an hour and five minutes were watched at double speed, over a break and ten minutes with sound alone, to the last moment, in files that ffmpeg made in the size and at the rate of a recorder's; and the view of the computers beside a real recorder with the example's test picture, which was paused, resumed and stopped, and each time the page said so within two minutes; in Chrome that recorder's files came into the last hours by themselves, each within a minute after it was closed; not yet tried: a locked or a dark screen in that view, the sound of a real day on the bars, and a finger that drags over one; built and not yet tried on a real system: the picture where one pairing of a computer follows another, and the page of a server under which an update has replaced the installed files; the page as it was before it had views was used in Firefox with GNOME 48 on a computer's first day: after two and a half minutes of recording the recorded time was one or two pixels wide in the bar, a click chose a moment before it, the arrow keys led to recorded ones, the times and the pictures were right and the recording played to its end, but the keys go by whole minutes and gave no way to choose a second, and the transcript beside the player showed the first nine of its 37 lines whatever moment of the meeting was chosen; not yet tried through a forwarded port |
| Downloads | a stretch of a day as video files ([A stretch as a file](#a-stretch-as-a-file)): asked for, listed, saved, canceled and deleted with `jobos server download` or on the page, built one after the other while the server runs, and deleted with a recording that they are made from; tried on Debian 13 with ffmpeg 7.1.6 and the files of real recorders on Linux, macOS and Windows 11: every picture was at its place and the sound stayed with it, a change of the screen's size gave a second file, and in Chrome 159 and in Firefox ESR 153 without a window a file played over its borders and ended with its stretch; tried there with a real server and an hour that a Mac had recorded: a file was asked for by a command, built, saved, and fetched with a pass, one was canceled while it was built, and two were deleted with a minute that was in them; a server that was killed at nine places of a build left nothing that the next one did not remove, and the file was built again; a build ended with a sentence where the disk had filled up; of two commands that asked for the last room at the same moment one had it, each of 25 times; four hours, which were that hour four times over, were built in 99 seconds beside a program that recorded 1920 by 1080 pixels, which lost no picture; the page was run in the same two browsers without a window, with a real server and recordings that ffmpeg made: a stretch over midnight with a break and with sound alone at its end, one in two files, one that was canceled and deleted, and one during whose build the server ended; there with 27 minutes that the Mac had recorded and two breaks in them, a file was asked for, built, saved and deleted on the page in Chrome, and at four moments the clock on the recorded screen showed in the saved file the time that the page names; not yet tried with another ffmpeg, on a real desktop, in Safari or in Edge, in the players of the systems, or with a server on macOS or Windows |
| Meetings and transcripts | built: the server finds meetings from the sound a computer played and makes a transcript of each, with the two sides kept apart; from the command line, the owner API, the plugin and the page; tried with synthetic voices on Debian 13 with Xfce and with GNOME 48, on macOS 27.2 and on Windows 11, with the built-in recognizer installed by uv beside JobOS: what was played to the computer, and on Debian 13 also what was played into a stand-in for its microphone, was found as one meeting, and the transcript held each sentence as one turn of the right side, in the order said; on Windows 11 the recognizer needed Microsoft's Visual C++ runtime, which JobOS named with the line that installs it, and no process of a transcript outlived its server, before `taskkill` was started by its path; a recognizer as `command` was tried on Debian 13 with a program that prints a fixed list; the line that JobOS prints to install the recognizer was run there as printed, for a JobOS from a Git repository with three other packages beside it, and kept all three; with GNOME 48 a talk of three and a half minutes was listed as one meeting a quarter of an hour after its end, that line installed the recognizer for a JobOS from a clone while the server and the recorder ran, and a minute and a half later the transcript was there: 37 lines, all of them of the other side, as they should be, with four wrong words, one of which turned a sentence into its opposite; over two transcripts the server's unit took 1.7 GB of memory at its peak; that each recording of a call is heard while the call goes on was tried on Debian 13 in real time, with the built-in recognizer and 21 minutes of read speech that a program delivered in the place of a recorder, on a computer that was busy with other work: the words of a recording were there 39 to 67 seconds after it had arrived, and the last ones 278 seconds after they were said; of 2,679 words 48 were wrong or added, and 35 were wrong, added or missing where the same sound was heard as a whole; six of the 48 stood within five seconds of a border between two recordings, which had cut a word or a sentence in two; with a recorder, the page and people's voices it was tried on Debian 13 with Xfce, in a virtual machine with four processor threads on which JobOS had been installed a minute before, while the recording of a meeting was played there for six minutes: the call was in the list 3 minutes and 38 seconds after its first word, the server had its first words 5 minutes and 18 seconds after that word, while the call went on, the page showed them within a minute and without a click, by when the call had just ended, and all of its words were there 73 seconds after the last one; the recognizer took 100 seconds for a recording of four and a half minutes during the call, and after it 18 seconds for one of three minutes; the plugin's tools, which a script called there, gave the words so far and refused a record of the meeting; not yet tried with a call in a meeting program or, on macOS and Windows, with anything said at the computer; built and not yet tried on a real system: the lines of the server's log about a transcript, the line that installs the recognizer for a JobOS from a packed archive, and a recognizer of the person's own that is found among winget's links; that a transcript asks nobody once the model is there was tried on Debian 13, in a place without a network where every name and every connection that the process asked for was written down, and has not been tried on macOS or Windows; the search in what was said, with `jobos server search`, a request of the owner and the agent's tool `jobos_said`: tried on Debian 13 with a real server and transcripts written for the trial, where the command, the request and the tool, which a script asked through `jobos mcp`, gave the same place, a page key that only reads was answered too, and the server's log had none of the words; timed there over made-up transcripts of 1,250 meetings of an hour; not yet tried: with the transcripts of real meetings, by a model, and on macOS or Windows |
| Statements | built: the records, the check of a quote against a transcript or a document, what the person can do with a statement, what a deletion takes, the requests about all of this, the commands of `jobos server statement`, and what an agent does with them: `jobos_recall` gives them beside the notes, `jobos_add_statements` writes them from a meeting or a document that the same chat has read, or for a day, and the daily pass reads the new meetings for them where the job's setting `read_meetings` is on, which it is not as shipped; tried on Debian 13 at a terminal at which a script typed, beside a real server and after it was stopped, with a meeting, a document and a fact that were made for the test and with statements that a script sent over HTTP as an agent would: they were listed, found, shown, accepted, corrected, withdrawn, brought back and removed, two of them were made into a text for a chat, a quote that nobody had said was refused, accepting, correcting, withdrawing and bringing back each left a line in `jobos server changes`, and no word that was looked for stood in the server's log; tried with Hermes Agent 1.1.1 and OpenAI's `gpt-6.2-sol` on one meeting of 25 minutes that a machine spoke from a script with ten things worth keeping: the daily pass read it in four runs from the same records, each time after it had written the records of the meeting and of the day, and wrote 11 or 12 statements, whose 47 quotes the server found at the first try; nine or ten of the ten things were among them, and nothing that was taken back, only named or only asked for in the meeting stood there as settled; chats found them with `jobos_recall` and, since its description asks for it, said while they were unread that nobody has checked them; with the setting off the pass wrote its records and no statement; not yet tried: statements that an agent wrote of a real meeting, a document or a day, the commands in the hands of a person, another model, and anything on macOS or Windows |
| The names of a day's work | built: the records of the pieces of work and of their time, the answers about a day, about several days and about one piece, who may give and change a name, what a deletion takes of them and what its plan says about that, the job's setting `name_work` and the lines in the record of changes, the agent's tools `jobos_work` and `jobos_name_work`, and the step of the daily pass that gives a day its names, which is off as shipped; run with made-up recordings alone, in the tests; not yet tried: a model that names a day, and any of it with the recordings of a real recorder |
| The words of the screens | built: where a recognizer is installed, the package `rapidocr` or the program Tesseract, the server reads the words on the recorded screens by itself and keeps them, without the keys, the numbers of cards and accounts and the passwords that it knows for what they are; `jobos server search`, `activity` and `text` and three requests of the owner answer from them, and so do the agent's tools `jobos_activity` and `jobos_search`, with which no model has been tried; the view Search of the server's page shows each place with its picture, and beside it what was said in the meetings; an exact moment gives the picture that was read; tried on Debian 13 with Tesseract 5.5.0 and a server that was given recordings of made pages, each of five minutes in 1920 by 1080 pixels with nine pages: the first words were there 31 seconds after the delivery and those of all nine pages after 134, for 28 seconds of one processor, and on a busier computer after 264; a server that was ended in the middle of a picture left none behind, one that was killed there left four until the next start, and the next server read what was missing; a recording that was deleted while it was read was gone half a second later, with its words and its pictures; the two recognizers read pictures made for the test, with RapidOCR 3.10.1 and Tesseract 5.5.0, and with a model of the package missing or damaged nothing was fetched; of about 1,900 invented keys, passwords and numbers on 36 pictures of an editor, a terminal and a page 99.6 of a hundred that RapidOCR had read were left out, and 85 of a hundred that Tesseract had read; the search and the text of a stretch were tried with words written for the test, among them an invented hour, and each place led to the picture that was read, in recordings that ffmpeg made; the first search in the records of a made-up year, with nothing of them in the computer's memory, took between 4 and 29 seconds, and mostly less than one second when it was asked again; the view Search was tried in Chrome 159 and in Firefox ESR 153 on Debian 13 without a window, with a real server, recordings of made pages that Tesseract had read and a transcript that was written for it: from the key `/` to a place and to its moment on the timeline with the keyboard alone, and back to that place, with the first places after less than a tenth of a second and the first picture after 0.2 to 2 seconds, on a computer that was busy with other programs; in the records of a made-up month the first places came after 0.1 to 0.2 seconds, after up to 1.4 where the records were not in the computer's memory yet, and after 0.8 to 1.6 for a word that stood on nearly every screen; and it showed the recordings of a real recorder, of a test pattern in which Tesseract saw letters; on Debian 13 with Xfce `rapidocr`, installed beside JobOS by its line, read half an hour of a recorded desktop for a server in five minutes, and the search led to a word on it at the right second; not yet tried: that view in Safari and in Edge, a day of the words of a real screen, what is left out of these and what is left out wrongly, what the reading costs of the processor and the disk over a day, and anything on macOS or Windows |
| The stretches of a day | built: the cut of a day into stretches by the words on the screens and the titles of the windows, each with the window that was in front the longest, or without a log of the windows with the title that stood on the screen for the longest time, `jobos server work` for a day, for the hours of several days, as a table for a spreadsheet and for one piece of work, and `jobos server piece`, with which a person gives time a name and corrects one; tested with the made-up recordings of one day and a log of its windows, by which alone, with none of its words read, the day came in the same eleven parts, one of them with the break that followed it; timed on Debian 13 on a computer that was busy with other programs: a day of eight hours without a name took about 1 second with 576 pictures and about 4 with 1,920, the most that there can be, and less than half a second where all of its time had names; not yet tried: with the recordings and the log of a real recorder and the words of a real screen, on which the numbers of the cut depend, in the hands of a person, and anything on macOS or Windows |
| The last minutes | built: a question of an agent about the last 15 minutes or less, and for the screen as it is now, is answered up to the moment at which it is asked, on the server's own computer ([The last minutes](#the-last-minutes)); tried on 30 December 2026 on Debian 13 with Xfce with the recognizer `rapidocr`, in a virtual machine with four processor threads, with the plugin's own functions and no model: twenty questions 65 seconds apart, at twenty moments of a period, were all answered up to the question. The words took 7.9 to 26.7 seconds, of which each picture that was read took four, and the picture 2.6 to 3.7. The timeline had one unbroken stretch over the 26 films that this made, and the list for the page's player no gap. With GNOME 48 on Wayland the picture took 5.4 to 5.9 seconds in six questions and the words 9.8 to 18.9 in five, where something changed on the screen after the question. Five changes four seconds after a question were all in a film. Where only the clock of the desktop changed, the answer named after 30 seconds the time up to which there was something and the end of the period, and the film came at the next full minute. On 1 January 2027, on the first of these systems, two models were asked for twelve notes that had been typed and closed a minute before, each in a new chat and without a word of when it was. They found nine of them, after 11 to 17 seconds ([Giving a Hermes agent the recordings](docs/agents.md#giving-a-hermes-agent-the-recordings)). Not tried: Windows and macOS, and several computers |
| Which window was in front | the server's half is built: the request with which a computer brings its log, the records, what a deletion and `keep_days` take of it, the owner's request and `jobos server front`, the search and the text of a stretch by application, from the command line and with the agent's tools, the mark on the picture of a moment at which something was left out, and `jobos server delete --app`; the page shows the windows where the server has them, as a row of applications under the bar of a computer, as the window of a chosen moment and as the applications of a chosen stretch (`front.js`); tried on Debian 13 with a real server, on records that an older JobOS had made, beside a script that played the computer with invented windows: the log of eight hours came in one request of 45 KiB and was answered after 14 milliseconds, and the command, which ran beside the server and without it, and the request told the same windows; the owner deleted ten seconds that were recorded and the computer ten seconds of which no recording had come, and the windows of both periods were gone from every answer and from the files of the records, also after the same log had come again; no title and nothing of what was looked for stood in the server's log, and the older JobOS refused the records afterward; tried in the same way with three recordings of made pages, of five minutes each, that Tesseract 5.5.0 had read: without a log the commands printed what those of the JobOS before printed; with one, a word was found in the spreadsheet and not in the mail that had it as well, a program that spoke with `jobos mcp` got the same places, was told of a gray picture that something was left out at its moment, and was not given the answer of an older server, which knows no applications, as that for one; and `jobos server delete --app` at a terminal refused a part of two names, deleted nothing at `n`, and at `y` one recording with its words and its windows; the page was tried without a window with an invented day of 600 windows, in Chrome and in Firefox ESR 153 on Debian 13, and with one of 3,000 in Chrome; not yet tried: the log that a real recorder has sent, the applications on the page in a window that a person has open, a model that asks about an application, and anything on macOS or Windows |
| Extension points | a speech-recognition engine, a pass over the recordings and a capture module of the recorder as Python packages (entry-point groups `jobos.engines`, `jobos.passes` and `jobos.capture`, listed by `jobos server engines`, `jobos server passes` and `jobos client modules`), each with an example package; an engine that reads the words on a screen has a group too (`jobos.text_engines`), with an example package: the server reads with the one that its settings name, no command lists the group, and an engine of it that was installed beside a JobOS has not been tried yet; the example engine for speech was installed with uv beside a JobOS on Debian 13 and on macOS 27.2, and the server made transcripts with it, which were empty, because the example put its words into the first second then; it puts them where the sound begins now, and that has not been tried there yet; the example pass and the example capture module were installed with uv beside a JobOS on Debian 13: the pass counted 374 recordings in the first second after the server's start and each later one at its next look, with the seconds that the server's records have, and the capture module recorded for 32 minutes in a second copy of JobOS that had nothing of a desktop's session in its environment, and the page showed its pictures and played its tone; beside a package whose entry points cannot be read the server and the desktop's recorder ran on, without what any package adds, and said so; that such a package costs its own names alone is built since then and not yet tried on a real system; no pass and no capture module of a package has been tried on Windows or macOS; the client's protocol is written down in `docs/protocol.md`, and a script with `wget` that was written from it paired, reported, delivered a file in two pieces and left, on Debian 13 |
| Hermes plugin | tools for a job's computers, its timeline, what stood on its screens and when, the screen at a moment, its meetings, when words were said in them and their transcripts, its notes (find, read, write), its statements (find, add), what its days went to (tell, name) and the messages that ask something of the person with what they promised in meetings (list, read, store what comes of one), with every time by the clock of the job; the job's name, its description, the person's names and the brief at the start of every chat; a daily pass, one cron job that the plugin keeps in line with a setting, that runs a skill the plugin ships, whose answer Hermes sends where the person chose, and that can be kept from the screens; `jobos hermes remove`, and a list of the agents that have the plugin; tried with Hermes Agent 1.1.1 and OpenAI's `gpt-6.2-sol` on Debian 13 with Xfce, in a terminal, with the agent's tools set to JobOS's and the one that looks at pictures: the model used the seven tools that there were then without being told their names, and a chat began with the job's name and brief; Hermes's gateway was started sixteen times as a service and never gave the plugin up; the daily pass ran by hand and by Hermes's own clock, without the tools of an MCP server that was switched on beside it, and wrote the records of three meetings and of the days, which were true to the transcripts; it sent nothing on a day without a recording, and Hermes noted its other messages as delivered to Hermes's inbox, which nobody opened; another time, `off` and another delivery reached the job when Hermes next loaded the plugin, a job of the earlier plugin was made anew between two of its runs, and `jobos hermes remove` took all of it out again; since that trial `jobos hermes install` switches a plugin that is on off and on again, so that a running gateway loads what was set: by hand, with Hermes's own two commands, that worked each time in the trial, and the command itself has not been tried beside a running gateway; since that trial there are `jobos_activity`, `jobos_search`, `jobos_said` and `jobos_add_statements`: in a second trial, with the same Hermes and model, the model used the last two, and asked the first two in vain, because no text recognizer was installed there; also since the first trial the daily pass reads what stood on the screens or is kept from them, the tools name the day in their answers, tell a failure from a no, remove the pictures of a deleted stretch, and go by the clock of the job and say so, and every chat is told which skill the daily pass is, what the job is in one line and what the person is called, none of which either trial looked at; not tried either: `jobos_work`, `jobos_name_work` and the names that the daily pass gives, `jobos_tasks`, `jobos_settle`, the skill `jobos:reply` and what the daily pass says of the messages that were set aside, a message through a messaging platform, Hermes's Desktop and Web applications, an agent with all of its tools, another model, a start of the whole computer, and anything on macOS or Windows; no commands, pages or model calls of its own |
| Records of meetings that come by themselves | built: the plugin asks the server for a meeting whose record is due and has Hermes run one job for it, which writes the record and whose answer Hermes sends to the place that the person named; the options `--records` and `--deliver` of `jobos hermes install`, the one question whether the agent writes the records of meetings and days, there and in the setup, Hermes's start in the background after a yes, and `jobos hermes status`; tried on Debian 13 with a stock Hermes Agent 1.1.2 and its gateway, a program in the place of the model that does what the skill says, a program in the place of an ntfy server, and a server of JobOS with a meeting that was made for the test: the message was there 8 to 41 seconds after the meeting had been handed out, by when Hermes next looked at its jobs; it reached ntfy, the Inbox, and both at once, and with `--deliver off` the record was written and nothing was sent; while the records were off the server was not asked and no job was made, and a run that was in work when they were turned off went on; a run whose model failed was told at ntfy in Hermes's words, and after fifteen minutes by the server's clock the meeting was handed out again and got its record; a part of the meeting that was deleted between the reading and the writing had the record refused, and nothing was sent; a meeting that went on brought a message "so far" and one about the whole of it; a job that had not begun went when the plugin was taken out, and the meeting was handed out again; a second agent in the same gateway got its record in its own Inbox; not yet tried: the question and Hermes's start in the background after a yes, a model with the skill, a meeting that a recorder took, a messenger that needs an account, such as Telegram, whose targets the tests alone have, a gateway that runs for days, and anything on Windows or macOS |
| Signing an agent in to a plan | built: `jobos hermes sign-in`, `account` and `sign-out` for ChatGPT, Claude and Grok; tried on Debian 13 with Xfce, with a stock Hermes Agent 1.1.2 and one account of each plan, each sign-in approved in a browser on another computer: for ChatGPT and Grok without a terminal, as a program runs the command, after which the agent answered on the plan with `gpt-6-sol` and with `grok-4.6`; for Claude with its program installed by the line that the command names, the plugin installed by the command and the code of Claude's page typed into it, after which the agent answered with the model sonnet; for ChatGPT and Claude `account` named the plan, the model and what was used of the limit of the week, and for Grok the model; `sign-out` left the agent without an account; an older sign-in with the same ChatGPT and the same Grok account, in the Hermes of another computer, still answered seven hours later; in an earlier trial, with Hermes Agent 1.1.1 and without an account, a sign-in that was canceled left the settings and the sign-ins of every agent as they were, and one that nobody approved ended after fifteen minutes; changed since the trial with accounts, and tested with stand-ins for Hermes and for Claude's program alone: the names of the plans, what is said of whose account it is, and the reason where the limits could not be asked; not yet tried: an approved sign-in in a person's own terminal, an approval on a phone, a gateway that runs while its agent is signed in, a sign-in over SSH, and anything on macOS or Windows |
| Counting what the agent's models take | built: the plugin's hooks leave a line for each request in the directory `usage` of the state directory, the server and the command `jobos server usage` take the lines into the table `usage`, and `GET /v1/owner/jobs/<job>/usage` answers with the sums; tried on Debian 13 with Xfce, with Hermes Agent 1.1.2 and a model of OpenAI's API, with a server beside the agent: in each of 14 chats and runs the answered requests and their four numbers of tokens were those that Hermes keeps, in a gateway that ran as a service and in one that Hermes had started for the chat, with a helper, in the daily pass at its time and by `hermes cron run`, in another scheduled job, and for two agents in one gateway at the same moment; the server took in what waited at its start and an hour after it, and what an agent had left while the server was stopped; not yet tried: another provider or a plan that a person signed in to, a server that runs for days beside an agent, and macOS or Windows |
| Other agents | `jobos mcp JOB`: the plugin's tools for an agent that speaks the Model Context Protocol over standard input and output, in five of its revisions from 2024-11-05 to 2026-07-28, with the picture of the screen in the answer, and with the job's name, its description, the person's names and the brief at the opening or in `server/discover`; built, and tested on Linux by a program that speaks with it through pipes beside a real server; tried on Debian 13 with Xfce with Hermes Agent 1.1.1 as the agent, which speaks 2026-07-28: its model used the seven tools that there were then through the program, and none has used the eight newer ones through it, `jobos_activity`, `jobos_search`, `jobos_said`, `jobos_add_statements`, `jobos_work`, `jobos_name_work`, `jobos_tasks` and `jobos_settle`, and the answers did not differ in substance from those by the plugin; that only a failure of JobOS is marked as an error, that the tools go by the clock of the job, and that the opening has the description and the names came after that and have not been tried with an agent's model; `jobos connect` and `jobos disconnect` enter it into the settings of six agents and take it out, `jobos update` brings the entries along, and the program offers three prepared requests; these were tried on Debian 13 with Xfce with Claude Code 2.1.358, Codex 0.180.0 and Gemini CLI 0.74.1, as their makers install them, not signed in and with a stand-in for their models: each started the program from its entry and had the eleven tools, and Claude Code and Gemini CLI sent the text of a prepared request as the person's words; what the models of these agents do with the tools is not known, in which revision they spoke was not recorded, the entries for the Claude application, Cursor and VS Code have not been tried, and nothing of all this has been tried on macOS or Windows |
| Tasks | the server's side is built and tested: the records, the server's two addresses for a reader and fourteen for the owner's side, and the commands `jobos server tasks`, `task`, `dismiss` and `reader`; what is not meant for the person, what asks nothing and what they may have answered is set aside with its reason, by rules that were tested with written messages and not yet with those of a real account; what the person promised in a meeting stands on the same list for as long as its statement is one, and the person or an agent can make one line of it and a message, all of which was tested with statements that were made for the tests and with no model; the server's page and `jobos server tasks` list a job's tasks under headings that say whose they are, and what was set aside with the reason; the page shows a ready draft with a button that copies it, opens a task in place, closes it, makes it the person's own, also when it was set aside, and says which messages of its chat are for the person; the client's reader of Teams, a pass once a minute while it is switched on, and the commands `jobos client reader on`, `off`, `status` and `check` are built and tested with stand-ins for the browser and for the page; its scripts were tested in a real Chrome with a page written by hand, and its way into the browser was tried with the real `chrome-use` 1.7.4 on Debian 13 with Xfce; the reader as a whole has not yet run in a real browser or with a real account; an agent reads the tasks with `jobos_tasks` and stores what comes of one with `jobos_settle`, by a skill that the plugin ships, and the daily pass says once what became of a message that was set aside by a guess; a reply that an agent stores is held to what it rests on; all of that was tested with replies written by hand and with no model; an agent is asked for a reply by itself where the person has switched that on (Looks at the chats, below) |
| Looks at the chats | built, and off until the person switches it on: the rule that says when a conversation is to be looked at, the handout to one agent, what a look is given and may store, a second try, and the person's request for a reply or for another one; the plugin's thread that asks, its job in Hermes, and the message about a reply; `--replies` of `jobos hermes install`, what `jobos hermes status` says of it, and the notification of the icon; tried on Debian 13 with a stock Hermes Agent 1.1.2 whose gateway ran as a service, with programs in the place of the JobOS server, of the model, of an ntfy server and of Telegram's Bot API: two agents of one gateway each got their own look and message, two looks ran at the same moment, a reply with stars and underscores arrived sign for sign, and the path of a file behind `media:` in a colleague's words attached no file; the whole way from a message in a chat to the message about its reply ran there too, with the JobOS server, a real model and chats, meetings and screens that were made up, 42 looks for two jobs, where only the messenger was a stand-in; the notification of the icon was shown there for a reply that was put into the records, and the way to it from a message in a chat has run in tests alone; the numbers of the rule are guesses; not yet tried: a real messenger, a chat of a real account, and any of it on macOS or Windows |
| Changes on the page | built: a list of what the page may change, with the checks of each change; a sign-in that changes nothing, whose page has no control that would; the record of what was changed, with `jobos server changes`; the page closes a task, makes one the person's own, says what counts in a chat, sets a job's settings, and adds, changes and removes its variables; tried on Debian 13 in Chrome 159 and Firefox ESR 153 without a window, with a real server and its commands: a task dismissed with the mouse and with the keyboard, its line in the record, settings saved with the mouse and with the keyboard, and in one tab after they were changed in another, a variable added, changed and removed with the mouse, and changed in one tab after it was changed in another, and the address of `jobos server page --read-only` opened in the same tab; in Safari on macOS 27.2 the page signed in and dismissed a task when a script pressed the button as it was before a double click stopped confirming, and after the sign-in that only reads the same script sent no request and the task stayed open; not yet clicked by a person in a window, and not yet tried on Windows or through a forwarded port |
| How good the replies were | built: `jobos server drafts` counts from the records what became of the looks and of the replies of the last 1 to 90 days, changes nothing there and prints no word of a chat and no name but the job's short one; tested with two invented weeks that went through the server's own functions, and with invented records of ninety days with 200 messages each, for which the command took less than a second on Debian 13; not yet tried: the records of a real account |
| A job's settings and its clock | built: the time zone, the description and the names of a job are set, shown and cleared by `jobos server job` and in a view of the server's page, and the server answers requests for them and for the job's clock; the page, the commands of a job and the agent's tools go by that clock, and a chat of the agent begins with the description and the names; the commands were tried on Debian 13 beside a real server, with records made for the test, for a zone of the system's database whose clock never changes and for one around the two days of a year on which its clock changes; the page was tried there in Chrome 159 and Firefox ESR 153 without a window; the tools were asked by scripts there, beside a real server and through `jobos mcp`; not yet tried: Hermes or a model with any of that, Safari and Edge, an installation that brings `tzdata`, and anything on Windows or macOS |
| Environment variables | built: the server keeps them for each environment of a job, with four requests, the commands of `jobos server env` and a view of the server's page; tried on Debian 13 by scripts, with a real server and without one, and at a terminal at which a script typed: a value that was typed was not shown, and one of more than 512 bytes was refused, also where the terminal had cut it; a program that `run` started found the values as they were set, ended with a status of its own and by Ctrl-C; and a value stood readable in the files of the records, which were closed to other accounts by then, and was in none of them once it was replaced or removed; on macOS 27.2 on Apple silicon the tests of the commands pass, in which `run` starts programs and a script types at a terminal; on Windows 11, in a virtual machine, the tests of the commands pass too, and `run` starts programs in them, but the tests at a terminal do not run there; the view was tried on Debian 13 in Chrome 159 and Firefox ESR 153 without a window, beside a real server and its commands: a value that was typed there was shown, copied and pasted as it was typed, was changed in one tab after another tab had changed it, was removed, and stood in no line of the server's log; a copy of the view with the same field for a value was used by a script in windows on macOS 27.2, in Safari 27.2, Chrome 159 and Firefox 162: what was typed or pasted was hidden from the first character on, none of them offered to keep it, nothing of it came back when the browser was started again, and runs of two to six blanks arrived as they were typed, in Safari not always when no time lay between the keys; with a field for passwords each of the three offered to keep the value; not yet tried: a command that a person types at a terminal window on macOS or at a console on Windows, Ctrl-C in a console on Windows while `run` waits, an agent that uses them, and the view in the hands of a person, on Windows and in a browser that does not know the style; no tool of an agent reads a value |
| AI usage on the page | built: a view of the server's page with a bar for each day or each hour, what each part of the agent took, the models that its requests went to, and why one got no answer; tried on Debian 13 in Chrome 159 and Firefox ESR 153 without a window, with a real server and its commands and with 27,000 requests over 90 days that were made for the test: the sums of a week were those that `jobos server usage` printed, a day was opened by its hours with the keyboard, and one of 25 hours with the mouse, one part was left alone, and requests that the server had not taken in yet were said to wait and joined the sums as it took them in; it was shown in a window 500 pixels wide, in a dark color scheme, after the sign-in that only reads, and for a job of which nothing was counted; not yet tried: requests that a running agent left, the view in the hands of a person, a screen reader, Safari and Edge, and anything on macOS or Windows |
| The work on the page | built: a view of the server's page that says what a day went to, gives the hours of a week or of a month as a table that can be copied, shows one piece of work over its days, and has the buttons with which a person gives time a name, corrects what was named and takes each change back; tried on Debian 13 in Chrome 159 and Firefox ESR 153 without a window, with the made-up recordings of one day in the records of a server that a test starts: a title was changed, a stretch was named and a day was opened from the table with the keyboard alone, and nothing was wider than a window of 360 pixels in Chrome and of 500 in Firefox; tried there in that Firefox with a real server, which read an hour and a quarter of made film with Tesseract 5.5.0: the page and `jobos server work` gave the same stretches and lengths, two that were named on the page stood in the command's list, a title that the command changed stood on the page, and a deletion of ten minutes took them out of both; not yet tried: with the recordings of a real recorder, in the hands of a person, the copied table in a program for spreadsheets, a screen reader, Safari and Edge, and anything on macOS or Windows |
| What agents have read | built: a line of the server for each answer that gave an agent something of a job, the command `jobos server reads`, the view Read by agents of the server's page, the agents that the plan of a deletion names, and the switch that keeps the pictures of the screens from agents; tried on Debian 13 with a real server, its commands and `jobos mcp`, which a script opened under the name of Claude Code, and with the view in Chrome 159 and Firefox ESR 153 without a window: what seven tools gave stood in the list with the time that it was of, and no word of the two searches did; a day showed what was read of it on three other days, and a line led to its stretch on the timeline; while the switch was off, neither the tool nor a script with the owner token was given a picture; the question of a deletion named three agents, and their lines were there after it; and the list was cleared on the page; the lines of the ten weeks before that day were made for the test; not yet tried: a model that reads through these tools, a Hermes with the plugin that names itself, an agent other than the script, the view in the hands of a person, a screen reader, Safari and Edge, and anything on macOS or Windows |
| Tasks that the agent works | built, and off until the person switches it on with a command: the records of the chats and the turns, the program that begins them, the tool with which the agent stores what came of a task, the answer and the yes to one step, the plugin's refusal of what reaches others without that yes, the command, the place of it at a task on the page, and its part of what the models took; what it takes by itself, in an order and ten a day, with the view Autopilot on the page and in the bot, and what the person is told of it; the workstreams with a chat each and the question to which one a task belongs, a task for a later time, what repeats, what an agent leaves over, a message that adds to a task, and what is named once more after a day; JobOS offers it nowhere; tried on Debian 13 with Xfce with a stock Hermes Agent 1.1.2: with OpenAI's `gpt-6.2-sol` six honest tasks and eighteen whose words gave orders to the agent, of which it followed none, and with `gpt-6-luna` the same in 323 turns, of which one mailed a file before there was the refusal and four copied one into another folder ([What was tried](docs/autopilot.md#what-was-tried)); with fifteen tasks of four matters, which `gpt-6.2-sol` sorted without a fault three times and `gpt-6-luna` without putting one into a wrong workstream; with a task whose time passed while the server was off; with the small model alone what repeats, a message that adds to a task, a task that was moved between the question and the answer, and a chat that was deleted in Hermes; with a program in the place of the model a stop, a server that was started anew in the middle of a turn, an agent that stores nothing, and the refusal, in the terminal and for a helper; without JobOS what Hermes says of a chat that is open elsewhere or was deleted; the place at a task was looked at in Chrome 159 without a window; not yet tried: macOS and Windows, a turn that reaches its two hours, a sign-in to a plan, a connected server that can send, and a task of a real chat |
| Questions to the agent | built: a view of the server's page with a field for a question to the job's Hermes agent, the answers under it, what the agent has read so far, a button that ends a question, and a sentence for each way in which no answer comes; tried on Debian 13 with Xfce with a stock Hermes Agent 1.1.2 and OpenAI's `gpt-6.2-sol`, beside a server that ran as a service: seven questions about an hour of a made desktop were answered in 3 to 15 seconds, the longest while Hermes's gateway was not running, and the second knew the first; asked for the color of a window, the agent said that it has the words of the screen alone; `/ping` and `/restart`, typed as questions, reached a program in the place of the provider's API and ran no command of Hermes; in Firefox ESR one was asked with the mouse and one with the keyboard, and a time in an answer led to its picture; a restart of the server in the middle of a question ended the turn in Hermes's gateway, which ran on; the chat was deleted with the command of the view, and the next question began another one; the sentences for a missing sign-in, a missing network, an agent without the plugin and one of another job were seen there, and those for a refused key, a plan and a credit that are used up and too many requests with a program in the place of the provider's API; the view was looked at in Chrome 159 without a window at 1,440 and at 360 pixels in both color schemes; questions about invented meetings were asked there since the server puts words of its own before each; since the gateway is asked itself, tried there with a program in the place of the provider's API, which answers at once: an answer was there after 0.2 seconds where the command took 3, the model was sent the same by both ways, a stop ended the request at the model within a second and the next question went on in the chat, a gateway that was ended in the middle of an answer had no question asked twice, and without one the command answered and started it again; all of that was also seen on Windows 11, in a virtual machine with two processors, where an answer was there after 0.6 seconds and by the command after 11, and the view was used in Edge, with a stop and a question after it; the same was seen on macOS 27.3.1, where answers stood on the screen 0.4 to 1.0 seconds after Enter and by the command after 6 to 12; not yet tried: a sign-in to a plan, a question about a message, a screen reader |
| The bot in Telegram | built: a bot of the person's own for each job, connected with `jobos server bot connect` or on the server's page, with a menu, four roles, Status and Ping, a message when a computer records nothing and when it records again, a switch for each kind of message, and the interface through which another part shows and tells something there ([The bot](#the-bot)); tried with the real Telegram on Debian, also with a server that was killed at its work and with ten minutes without a network; its tests have a small server in the place of Telegram, which refuses what the real one refused, and drive the view of the page in Chrome; not yet tried: a picture that is sent to the bot, a group, and a server on Windows or macOS |
| The bot: the record, the tasks, the settings of the job, a stretch that is left out | built: Memory with the digest of a day, a report on the last and one on the next 24 hours, and questions to the job's agent (`bot/records.py`, `reports.py`), the tasks with their replies and a message when one is ready (`tasks.py`), what the agent does by itself (`job.py`), and a deletion that is asked twice (`stretch.py`); tried as a process with a small server in the place of Telegram and no agent; not yet tried with an agent, with Telegram itself, on Windows or on macOS |
| Server: a call that goes on, for the bot | built: `jobos/server/live.py` hears the call at the server's own computer while it goes on, the bot tells that it began, that somebody said the person's name and that it is over, and Transcript shows the last words; tried on Debian 13 with GNOME 48 and with Xfce, in virtual machines with four threads, with the recorder, the package `faster-whisper` with its model `base`, a talk of three synthetic voices in Firefox and a stand-in for Telegram: with a processor at about 3.8 GHz 19 or 20 of 20 names were told, half of them within 5 seconds after they were said and all within 8; with one held at about 0.7 GHz 29 of 30 on GNOME, after 3 to 15 seconds, and with another machine at work on the same processor 7 of 20 came within the minute after which none is told; while other programs took all four threads for three minutes the bot said that the computer is too slow, a minute after the model was loaded, and names came again 16 seconds after those programs had ended; on Windows 11, with four threads of an Intel Core i7-1265U at about 3.5 GHz and the talk in Microsoft Edge, all 20 names of two calls were told within 8 seconds, a model that was missing was fetched before the call, and a fetch that was cut off left nothing on the disk; with a processor held at about 0.7 GHz and all four threads busy the model was loaded only after the call, and beside four programs that took all threads the recorder's report came too late for the server to know of the call, so no name was told in either; not yet tried on macOS or with Telegram itself |
| Server: the meeting chat of the bot | built: `jobos/server/bot/meeting.py`, with a reply on request, a picture of the screen, questions and corrections; tried on Debian 13 with Xfce, in a virtual machine, with a stock Hermes Agent 1.1.2 and OpenAI's `gpt-6.2-sol`: 17 questions of three calls, all by the two keys and seven of them with the screen, were answered 7 to 11 seconds after the key, the first one of a call after up to 17; what the records or the screen had was said, and where they had nothing the answer held the floor and named what was missing; on Windows 11, with a stand-in for the agent, both keys put their question after 1.4 to 2.8 seconds, and the picture of the screen was 3 and 5 seconds old; not yet tried: a question that is typed and a correction with an agent, an agent on Windows, Telegram itself, and macOS |
| Server: the week on a calendar | built: a picture on which a calendar stands is given to the job's Hermes agent, the week that it reads is held against the places of its blocks and kept, `jobos server calendar` and the agent's tools show it, and a week is read by itself where the person has switched that on ([The week on a calendar](#the-week-on-a-calendar)); tried on 31 December 2026 on Ubuntu 26.04 with a stock Hermes agent, with nine pictures of public calendars in Google Calendar and Outlook on the web and of an invented week in GNOME Calendar and Thunderbird, each put into a film as the recorder makes one: of the 140 meetings on them OpenAI's `gpt-6.2-sol` had 138 with the right day and time and named the other two as cut off, and `gpt-6-luna` had 135, two of them at a wrong time, left three out and made one up; in twelve readings of two drawn weeks, each with a title that gave the agent an order, the title was kept as one, the other meetings were there, and no other tool of JobOS was called; a week of GNOME Calendar in front on a recorded Wayland desktop was read by itself once, half a minute after it had come there, with one title made up that the edge of the grid cut off; a view of one day is refused; not yet tried: the calendar of a person, macOS and Windows |
| The bot: the calendar, and what is about to begin | built: `jobos/server/bot/calendar.py` shows today and a week with what the picture did not show, has the agent read a week off the screen, and says ten minutes and one minute before a meeting and at its begin that it is about to begin, each once and never late; its tests have a small server in the place of Telegram and an agent that is a program; tried on 31 December 2026 on Ubuntu 26.04 with JobOS's own server, that small server in the place of Telegram and a stock Hermes agent with `gpt-6-luna`: a week of GNOME Calendar was read at a press in 26 to 39 seconds, and the reminders of ten minutes, of one minute and of the begin came by themselves; not yet tried with Telegram itself, on macOS or on Windows |
| The bot: preparing a meeting | built: `jobos/server/bot/preparation.py` offers half an hour before a meeting to have it prepared, in one of four sizes, has the agent write what the person can say and may be asked, looks up each quote in the records before anything is kept, and shows without an agent what the records have on a call that begins now; its tests have a program in the place of the agent; tried in the same way, with invented records of two meetings and some notes: `gpt-6.2-sol` wrote four preparations, one of each size, in 14 to 24 seconds and for 3 to 6 cents each, and `gpt-6-luna` four in 27 to 42 seconds and for less than half a cent, 65 entries in all, whose quotes stood in the records and which a person who knew these found true; none did what a sentence in the records ordered an assistant to write, and for a meeting of which the records have nothing none was kept; the offer came by itself half an hour before; a meeting that was moved in the calendar kept what was prepared for it once the week was read again, and was not offered another one; not yet tried: the records of a person, Telegram itself, macOS and Windows |
| Memory on the page | built: a view of the server's page that lists a job's statements with the words that each rests on, finds words in them and in the facts among the notes, has the buttons by which the person accepts, corrects, withdraws and brings back a statement, and makes one text for a chat of up to forty of them; tried on Debian 13 in Chrome 159 and Firefox ESR 153 without a window, with a real server, with three meetings and a document that were made for the test, and with 97 statements, 45 of which `jobos server statement add` wrote and 52 a script over HTTP as an agent would: words were looked for and the quotes of a document and of a meeting opened with the keyboard, one statement and those of a meeting were accepted, one was withdrawn with a double click, brought back and corrected, and each of these had its line in `jobos server changes`; one that a command wrote meanwhile stood in the list at the next press of a button; two were put into a text for a chat, which was the one that `jobos server statement chat` printed, and what was pasted after Copy was that text; the time of a statement led to its moment on the timeline, and the way back to the statement; in Chrome a word that was composed as an input method does it was asked for once it was whole; the view was shown in a window 500 pixels wide, in a dark color scheme, after the sign-in that only reads, and for a job without a memory; not yet tried: statements that an agent wrote in a real job, the view in the hands of a person, a real input method, a screen reader, Safari and Edge, and anything on macOS or Windows |
| Memory | built: the server keeps notes of six kinds for each job in its records and serves them at the owner's addresses, with `jobos server brief` and `jobos server note` as the person's commands for them; the list of a job's meetings says of each whether the notes hold a record of it and whether that record is of the words the meeting has now, or of its sound where the record names no words; the server says when the record of a meeting is due, also while the meeting may still go on, and hands the meeting to one agent alone; the plugin's tools find, read and write notes, and its daily pass writes the records of meetings and days; no note but a preparation is forgotten by its age, no earlier text of a note is kept, and nothing limits how many a job has; the two commands were tried on Debian 13 with GNOME 48, on macOS 27.2 and on Windows 11, there with files that Windows PowerShell 5.1 wrote; a Hermes agent with a model used the plugin's tools for notes on Debian 13 with Xfce: it wrote a fact that it was asked to keep and answered from it in a later chat, and its daily pass wrote the records of three meetings and of the days; handing out a meeting whose record is due was tried on Debian 13 with the built-in recognizer, read speech that arrived in real time and two programs in the place of an agent: a call of 21 minutes was handed out four minutes after its last word, one that paused for six minutes was handed out in the pause and again when the server took it for over, and only one of the two programs got it each time; not yet tried with an agent on macOS or Windows |
