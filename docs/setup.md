# Setting a computer up

[All pages of the guide](README.md)

This page is for whoever has [installed JobOS](install.md) and wants a computer to be recorded.
After it the computer records, and the server and the recorder start at every login where you want
that. It also says how one server takes the recordings of several computers.

- [The same by hand](#the-same-by-hand)
- [KDE Plasma](#kde-plasma)
- [Notifications on a Mac](#notifications-on-a-mac)
- [Headphones over Bluetooth](#headphones-over-bluetooth)
- [Starting at login](#starting-at-login)
- [What reads the words](#what-reads-the-words)
  - [A JobOS that uv did not install](#a-jobos-that-uv-did-not-install)
  - [How much memory it takes](#how-much-memory-it-takes)
- [More computers](#more-computers)

```
jobos setup
```

says what JobOS records on this computer, with several screens also which of them, that it notes
which window is in front and when nobody touches the computer, how to stop it and what is left out,
and asks where the recordings are kept:

- **On this computer, which is then the server too.** The setup asks what the job is called, or
  which of the server's jobs is meant, offers to start the server and the recorder, and pairs the
  two without showing a code. Then it waits for the first recording and asks whether you want to
  look at your screen as it was recorded. Enter is a yes: your browser opens [the server's
  page](page.md), signed in, at that moment, and the setup goes on in the terminal. After a no it
  saves the picture and says where:

  ```
  This is your screen as it was recorded at 10:15:02: /home/you/.local/state/jobos/acme-20260314T101502.jpg
  ```

  It says where without a question with `--yes`, where nobody can answer, and where no browser can
  open a window: on Linux without a display, and on a Mac and on Windows over SSH. The picture is
  written for your account alone.

  The first recording is a short one. At the request of the setup the recorder closes it twenty
  seconds after its first picture and goes on with the next one. These seconds pass while you read
  what the setup says and answer its question about the words. What is left of them one line of the
  terminal counts down, and what the setup says when the wait is over takes the place of that line.
  Until the first picture is there, for one while the system still asks you, the setup says that it
  waits for the recorder to record. What you type before a question is there answers none.

  Where the short recording has not reached the server within half a minute, as on a slow computer
  or on Wayland while nothing on the screen changes, the setup waits for the end of a period: a
  recording is closed every five minutes on the clock and reaches the server shortly after. The
  setup names the next two ends: a recorder that begins its first recording only after the first of
  them closes it at the second. The line of the terminal then counts down to the next end. Two
  minutes after the second end the setup stops waiting by itself, which is seven to twelve minutes
  after it began to wait.

  Ctrl-C ends the waiting and not the recorder. The setup stops waiting as well where the server no
  longer answers, and names the command that starts the server again. Where the recorder does not
  record within a minute of its start or of your answer to the system's question, for one because no
  picture of the screen has been written yet, and where you did not allow the recording, the setup
  says what the recorder is doing, names `jobos client status` and `jobos client check` for later,
  and does not wait for a first recording. The next `jobos setup` does, once JobOS records.
- **On a JobOS server on another computer.** The setup asks for the line that `jobos server
  invite JOB` printed there ([More computers](#more-computers)), pairs this computer with that
  server and offers to start the recorder.

In both cases the setup lists what the recorder needs and this computer lacks, and what JobOS cannot
check, in the words of `jobos client check`. On Debian and Ubuntu, on Windows and on a Mac it shows
one line that installs what is missing, such as `sudo apt install ffmpeg`, and offers to run it in
the same terminal. Enter runs it, `sudo` asks for your password, and then everything is looked at
again. A line that did not end well, or did not bring everything, is offered once more, with `sudo
apt update` in front of an `apt`, and Enter then goes on without it. With `--yes`, and where nobody
can answer, the line is named and not run. On another system you install what is named and have it
checked again. On a Mac without the helper application the setup offers to build that.

A Windows can be without `winget`: one in a virtual machine, that of a company without the Microsoft
Store, and a new one for some time after the first login. Instead of a line the setup offers there
to fetch ffmpeg itself. These are 119 MB from [one of the builds for
Windows](https://github.com/GyanD/codexffmpeg) that [ffmpeg.org](https://ffmpeg.org) points to,
which take a minute or two, and 221 MB on the disk. JobOS knows the SHA-256 of this one file and
takes no other. The programs lie in a directory of its own, `%LOCALAPPDATA%\JobOS\state\ffmpeg`:
nothing else is installed, no administrator is needed, and your `PATH` stays as it is. Enter fetches
it, and so does `--yes`, because no password is asked for. Where that fails, the setup says why, and
Enter tries it again. It also names the page from which you get ffmpeg by hand, and the file in
which you tell JobOS where it lies.

On a Mac without [Homebrew](https://brew.sh) the line begins with Homebrew's own, which brings
Apple's command line tools as well where the Mac lacks them. The helper application is built with
these, so the setup asks about it after that line. The line asks for your password and then for
Return. Homebrew's installer wants an account that administers the Mac, refuses `sudo jobos setup`,
and takes no Mac with an Intel processor: there the setup names no line and says what to do. Where
the installer cannot be fetched, the setup says why and starts nothing, and where it breaks off, one
sentence says so below its own last words. The setup then asks again. Where Apple's tools cannot be
fetched, Homebrew's installer opens Apple's own window for them, which can lie behind your
terminal's, and waits for a key.

Both lines were tried in virtual machines that had nothing yet. On Windows 10 22H2 the first one
took two and a half minutes. On macOS 27.3.1 the second one took five and fetched about 700 MB, and
it ran through at the second try after the network had gone away in the middle of the first.

The setup offers to start the server and the recorder now and at every login ([Starting at
login](#starting-at-login)), and asks neither about a server that answers already nor about a
recorder that runs and starts at login already. Where you decline, or the system has no way to do
that, it names the command to run in another terminal and waits five minutes for it. Where another
program has the server's port, the setup ends with status 1 and names the setting `listen`, which
gives the server another one ([More computers](#more-computers)).

On GNOME with Wayland a question comes before the first recording: whether JobOS may install [its
extension of the desktop](leave-out.md#gnome-with-wayland). Without it your password manager is
recorded like everything else, and with it JobOS also notes which window is in front. It counts from
your next login on, and until then the recording is as before. With `--yes`, or where nobody can
answer, the setup installs it and says so.

On KDE Plasma the setup asks whether JobOS may have the desktop show you notifications while it
records, which it does not do by itself ([KDE Plasma](#kde-plasma)). With `--yes` it changes nothing
there, and names the command.

Where the system has to be asked before a program may see the screen, on Wayland and on macOS, the
setup says what will appear and has the system asked, as `jobos client allow` does. The dialog of a
Wayland desktop covers the terminal, so the setup waits for Enter before it has the desktop open it.
GNOME's says "An app wants to share your screen" and does not name JobOS, which that app is. With
one screen that is chosen in it already, and Share is all it takes. With several, and with that
extension, choose each one that is to be recorded. After Cancel nothing is recorded until the next
`jobos setup`, or `jobos client allow`, has brought the dialog up again. [KDE Plasma](#kde-plasma)
has a dialog of its own, and the setup describes that one there. macOS is asked about the helper
application, which it calls JobOS. The setup waits for your answers there, for five minutes at most,
and goes on as soon as the screen is allowed. macOS does not tell JobOS when you choose Deny for the
screen: Ctrl-C ends the waiting then, and not the setup. After a Deny nothing is recorded, and macOS
does not show that question again. Run `jobos setup` once more: it says so, and opens the list in
System Settings in which you turn JobOS on. It asks for nothing that macOS has an answer to already,
and where you refused the microphone, it says where that is turned on. Where you start the recorder
yourself there, the setup names the line that has macOS ask about your terminal instead.

Then the setup says what the recorder is doing, as `jobos client status` does. On a Mac with Chrome,
Edge or Brave a question follows once it records: whether the private windows of these browsers stay
out of the recording. Enter is yes. macOS then asks you once for each whether JobOS may ask it which
windows are private, and about a browser that is not open the first time that you open it while
JobOS records ([Chrome, Edge and Brave on a Mac](leave-out.md#chrome-edge-and-brave-on-a-mac)).
Safari's private windows are recorded, and the setup says so and names the command that changes it.
With `--yes` neither you nor macOS is asked, and the command is named for all of them.

On a Mac the setup also says, once, that macOS shows no banners of your other programs while JobOS
records, and asks whether to open the page where you allow them ([Notifications on a
Mac](#notifications-on-a-mac)). Enter is yes. With `--yes`, or where nobody can answer, it says
where that page is.

Where the recorder starts at login, [JobOS's icon](icon.md) comes next. The setup says where the
icon is, or what a Linux desktop lacks for it, and on a Mac where macOS asks whether JobOS may give
notifications ([macOS asks first](icon.md#macos-asks-first)).

Where this computer is the server, a question follows: whether the words on your screens and what is
said in your calls shall be read, both, one of the two, or neither for now ([What reads the
words](#what-reads-the-words)). Enter is both. What that needs is fetched while the setup goes on,
and the line of the wait for the first recording says how far it is where the terminal has room for
it. At its end the setup waits until it is installed. Ctrl-C there ends the install and nothing
else. Where the server is another computer, the setup says that the words are read there.

Where this computer is the server, the setup then offers the recordings to an AI agent, which is
what answers your questions about them ([Giving an agent the recordings](agents.md)):

- **Where it finds one or more** of Hermes Agent, Claude Code, the Claude application, Codex,
  Cursor, VS Code and Gemini CLI, it names them and asks whether they may look into the recordings
  of the job: all of them, those that you choose, or none. Enter is none, because what an agent
  reads goes to its AI provider. An agent whose settings JobOS cannot change on this system is not
  named.
- **Where it finds none,** it offers to install [Hermes
  Agent](https://github.com/NousResearch/hermes-agent). Its installer needs `git` and `curl` on
  Linux and macOS. Where one of them is missing, the setup says so first. If the computer has `apt`,
  Enter installs it in the same terminal, with a line that you see before and that asks for your
  password. Elsewhere you install it yourself and say when it is there, and on a Mac the setup names
  the command. Then you see the line with which its makers install it, and after a yes the setup
  runs that line in your terminal. After that it asks whether to sign the agent in to your ChatGPT,
  Claude or Grok plan, and whether the agent may look into the recordings. Enter is no at each of
  these three. On Debian 13 the install took three minutes and 3.5 GB of the disk, and on a slow
  computer with Windows 11 it took 28 minutes. Where Windows has [Smart App
  Control](install.md#smart-app-control) on, you see the line that installs Hermes's signed
  application: there it fetched 1.8 GB in 13 minutes, and took 4.6 GB of the disk. The setup offers
  neither where less than 5 GB would stay free after that, because JobOS needs them for the
  recordings.

Where Hermes Agent gets the recordings, one question follows: whether it also writes [the record of
each meeting](agents.md#the-record-of-each-meeting) a few minutes after its end, and that of each
day at 18:30. You read them on [the server's page](page.md). For each the agent's model reads the
whole transcript, which counts toward the plan or key with which the agent is signed in, so no
record comes before an account is set. Enter is no. After a yes Hermes runs in the background, now
and after each login, because it writes nothing by itself otherwise. The setup has Hermes's own
command do that in your terminal, and says whether Hermes runs then. You are asked once, and the
setup names the command that changes your answer.

What you leave out, and what fails, is named with its command, and the setup goes on. This computer
records by then, and nothing of this ends that. Where the server is another computer, none of it is
asked, because the agent belongs beside the server. The install of Hermes was tried on Debian 13
with Xfce, on Windows 11 and on macOS 27.3.1, where it took seven minutes.

At its end the setup sums up whether this computer records now, and why where it does not, what
starts at login, and the commands you may need afterward, among them `jobos server timeline` and
`jobos server page --open` for the server's computer.

One question comes last: whether JobOS may ask GitHub once a day for a newer one ([Being told of a
newer JobOS](update.md#being-told-of-a-newer-jobos)). Enter is a yes. The computer is set up by
then, also where you leave the question with Ctrl-C. With `--yes`, or where nobody can answer,
JobOS does not ask GitHub, and the setup names the command that has it do so.

Where an agent has the recordings, the last lines are three questions that you can ask it, and where
you ask them: what you did in the last hour, what was said in your last call, and what stood on your
screen at a time that the first recording has.

A computer that is paired already stays paired as it is. Where its recorder does not run, the setup
says so and takes the steps that start one: what the recorder needs, the question whether to start
it now and at every login, and the wait until it records. Where the recordings are kept on this
computer and its server does not answer, the setup starts that one first, in the same way. It then
ends with status 0 where both run, and with 1 where one does not. Where the recorder runs and you
have switched its start at login off in the system's settings, the setup says that the next login
does not start it, and asks. With `--yes`, or where nobody can answer, it stays off, and the setup
names the command that switches it on. With `--join`, and with `--job` and the name of another job,
nothing is started, and the setup says that `jobos client leave` ends that pairing first.

Your first setup may have recorded nothing, because you said no to your system's question or the
recorder did not start. The next one has your system asked again, and once JobOS records it asks
what a first setup asks then: on a Mac whether the private windows of some browsers stay out of the
recording and whether to open the page for the banners of your other programs, and where the server
is this computer, whether you want to look at your screen as it was recorded. What you have answered
of this it does not ask again.

On such a computer the setup also names what is missing, each with the command that brings it. It
asks about two things: on a Windows without `winget`, whether to fetch an ffmpeg that is missing,
and where there is no AI agent, whether to install Hermes Agent, as in a first run. It asks each
time, so an answer of "No" or "Not now" is not for good. What the recorder needs is looked for while
it runs as well: one that runs goes on with a program that was removed, and fails at its next start.
Where the server is this computer, the setup looks for what reads the words on your screens and in
calls, and for an AI agent that has the recordings. On GNOME it names the command for [JobOS's
extension](leave-out.md#gnome-with-wayland). Where nothing starts the recorder or the server at the
next login, as after a start by hand, it says so. That there is nothing to set up it says only where
nothing of this is missing.

A settings file that is refused ([The settings files](privacy.md#the-settings-files)) ends the setup
with status 1 and a sentence that says what is wrong with the file. A refused `recorder.json` ends
it before anything is started. A refused `server.json` ends it where it was to start the server, and
the server's entry for the login may be installed by then. Correct the file and run `jobos setup`
again. Where you start the server in another terminal instead, the server says there what is wrong
with the file, and the setup goes on waiting for it.

Options answer the questions beforehand:

```
jobos setup --job Acme
jobos setup --join "http://192.0.2.10:8760 K5K7-A72W-8KGN"
```

`--join` takes the line that `jobos server invite` printed, or its address and its code alone.
`--words` has both kinds of words read, also on a computer that was set up before. `--yes` asks
nothing and takes every offer as its default. It fetches nothing for the words without `--words`,
gives no agent the recordings and installs none, and names the commands that do it later.
`--no-autostart` installs nothing that starts at login, and `--no-wait` does not wait for the first
recording.

A job has a name and a short name, which is made from the name: `Acme` gives `acme`, and `Acme Ltd`
gives `acme-ltd`. The other commands take either, and one that only shows something, such as `jobos
server meetings`, takes the only job there is where you name none. A short name cannot be one of
the names that Windows keeps for its devices: `con`, `prn`, `aux`, `nul`, `com1` to `com9` and
`lpt1` to `lpt9`. A job's recordings are kept in a directory of its short name, and Windows makes no
directory of such a name, so the server refuses these names on every system and says why. The setup
refuses a name that gives such a short name and asks for another; with `--yes` it ends there and
names `--job`.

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
   allow` in another terminal and share the whole screen in the dialog the desktop shows, which on
   [KDE Plasma](#kde-plasma) is a click on your monitor. The desktop remembers the answer, and the
   recorder opens the share by itself from then on. On macOS
   a recorder that is started this way has the permissions of its terminal, and the helper
   application's [README](../helpers/macos/README.md#permissions) says how macOS is asked for them.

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

   On a computer with several screens one more line says which of them are recorded ([Several
   screens](privacy.md#several-screens)).

   Where JobOS leaves no application out of the recording, as on GNOME with Wayland until its
   extension runs, one more line says so ([What is left out of the recording](leave-out.md)).

   Where the recorder was started from another JobOS than the installed one, as after an upgrade,
   one more line says so and names the two commands that start it again.

   One more line says when no icon runs. It also says when macOS does not show JobOS's
   notifications, and when a Linux desktop has no place for the icon ([JobOS's icon](icon.md)).

   Where the recorder's settings name another directory for the recordings now than at its start,
   one more line says that it goes on in the earlier one: `It was started before its settings were
   changed, and its ring is /home/you/.local/share/jobos/ring. It takes /mnt/jobos/ring, which they
   name now, at its next start.` The line then names `jobos client stop`. End the recorder with it
   before you start it again, because a second one would record beside the first.

   The line about the ring says how many recordings are in it and how many of them are still to be
   delivered, which includes those that are being recorded at the moment. Recordings from before the
   computer was paired for its job are not in that second number, because they are not sent: where
   there are any, one more line says how many ([More computers](#more-computers)). The newest
   recording of the picture and of the sound stays in the ring also when the server has it. The line
   after it is about the reader of [Tasks](tasks.md#tasks), which is off until you switch it on.
   Below that the status names the AI agents that `jobos connect` has given the recordings, and says
   when there is [a newer JobOS](update.md#being-told-of-a-newer-jobos).

   Where the server has not answered this computer, one more line says since when, on this
   computer's clock, and when the recorder tries again: `The server at http://192.0.2.10:8760 has
   not answered since 2026-03-14 10:20. What is recorded waits in the ring until it does, and the
   recorder tries again at 2026-03-14 10:26.` It tries at least every minute, so a server that is
   back is known to be there within one. Where another program has the port of a server on this
   computer, the line begins with `Another program answers in the place of the server at
   http://127.0.0.1:8760 and is sent nothing.` End that program, or give the server another port and
   pair the computer anew. Where the server answers and refuses, as one whose disk
   has too little room, the line gives the server's own words: `The server at
   http://192.0.2.10:8760 has refused the recordings since 2026-03-14 10:20 and says: the server
   takes this recording when there is more room: 3.1 GB are free on its disk, and it keeps 5 GB
   free.` The recorder then waits longer after each refusal, up to five minutes. The line is gone
   once the server answers and refuses nothing any more.

   Where a recording cannot be read, one more line names its file. On Windows another program can
   have it open for itself, and a disk can fail at one:
   `/home/you/.local/share/jobos/ring/v-20260314T101500.mkv cannot be used: Permission denied. This
   recording waits until it can be read, and the others are sent without it.` The recorder tries it
   again every 15 seconds. Of several that wait like this each has its line, for the four oldest at
   the most.

   Where the disk of this computer has less than about 2 gigabytes free, nothing is recorded. The
   line about the recorder says so, and with how much room it goes on by itself.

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
   what it recorded last before it ends. `jobos server stop` ends the server, and names the
   command that starts it again. `jobos client pause` and `jobos client resume` stop and allow
   recording while the recorder runs, and a paused recorder delivers what it recorded last within
   seconds, once it has closed its files. After `jobos client stop` nothing is recorded until a
   recorder runs again: `jobos client resume` says so then, and names the line that starts one.
   With `--for 30m`, `jobos client pause` ends by itself: the recorder goes on after half an hour.
   A second `jobos client run` beside a running recorder says that a recorder already runs, and
   ends.

## KDE Plasma

JobOS was tried on Debian 13 with Plasma 6.3.6 on Wayland, which is none of the desktops that it
[supports](install.md#what-it-needs). The dialog in which this desktop asks for the screen is called
"Screen Sharing". It speaks of the requesting application, and that is JobOS. A click on an entry is
the answer, and no button follows:

- **Your monitor** stands there under the name of its maker. Click on it.
- **Full Workspace** is there where you have several monitors. It is all of them in one picture, and
  a click on one monitor records that one alone.
- **New Virtual Output** is an empty screen that the desktop would make for JobOS. JobOS refuses it
  and says so, and `jobos client allow` asks again.
- **Rectangular Region** is a part of the screen, and nothing else would be recorded. JobOS is not
  told that it is one.

Leave "Allow restoring on future sessions" ticked. The recorder opens the share anew after each lock
of the screen and each pause. Without that tick the desktop lets it do so only after it has asked
you again, and until then nothing is recorded. JobOS then forgets what you had allowed before, too.

To choose another entry, run `jobos client allow`, also while JobOS records. The dialog comes up
again, and after you close it without an answer nothing is recorded until you have given one.

Your answer is for the monitors that are on at that moment. When you unplug the one that is
recorded, as with a laptop that leaves its dock, the recording ends, and it goes on by itself once
that monitor is back. Until then the status and [a notification](icon.md#when-nothing-is-recorded)
say that the desktop has to be asked. Run `jobos client allow` and click on the monitor that is
left. From then on JobOS changes between the two by itself whenever you come and go.

While a program shares the screen, Plasma switches "Do Not Disturb" on, and shows critical
notifications alone. JobOS shares the screen for as long as it records, so you would see none of
your mail, your chats and your calendar. No program can tell Plasma that nobody looks at its share.
So the setup asks whether JobOS may switch that one rule off, and Enter is a yes. Then notifications
are also seen in a call in which you show your screen. In the System Settings the rule stands under
Notifications, in the part "Do Not Disturb mode", as "During screen sharing", and this command
switches it off as well:

```
kwriteconfig6 --file plasmanotifyrc --group DoNotDisturb --key WhenScreenSharing false
```

Plasma reads the rule when a share opens. So a change counts after `jobos client pause` and `jobos
client resume`, or from your next login. While the rule is on and JobOS records, `jobos client
status` says so. `jobos uninstall` switches it on again where JobOS had switched it off.

## Notifications on a Mac

While JobOS records, your Mac shows you no banner of your mail, your chats or your calendar. One
switch gives them back: in System Settings, under Notifications, set "when mirroring or sharing the
display" to Allow Notifications.

macOS comes with that switch at Notifications Off, and it counts for every program that records the
screen. What was held back is in the Notification Center, which a click on the clock opens. While
JobOS is paused or stopped, the banners come. With Allow Notifications they are also seen in a call
in which you show your screen.

This was tried on macOS 27.3.1.

## Headphones over Bluetooth

Most such headphones play music well or have a microphone, and not both at once. Windows, macOS and
Ubuntu 26.04 change them over as soon as a program opens their microphone, and everything sounds as
on a telephone until the last program has closed it. Ubuntu 24.04 and Debian with Xfce do that only
for programs that they know as those for calls, and JobOS is none of them.

**On Windows and Ubuntu 26.04** JobOS opens the microphone of such headphones during calls alone, so
music and videos stay as they are. A call is here whenever another program listens to a microphone,
whichever that is. So a program that always listens, such as a voice assistant, keeps it open. Your
own voice is recorded from about two seconds after the first program has begun to listen until about
ten seconds after the last one has stopped. What you say between calls is not recorded. What the
computer plays is recorded all the time. If your voice is to be recorded all the time as well,
choose the computer's own microphone as the default input in the sound settings.

**On a Mac** JobOS listens to the default microphone for as long as it records. So if that is the
one of your headphones, music and videos sound poor all day. Choose the computer's own microphone as
the default input in the sound settings of the system, and the sound is good again. In the program
you call with, you can still choose the microphone of the headphones. JobOS then records your voice
with the computer's microphone.

When a system changes over is what Microsoft, Apple and the source code of Linux's sound services
say. It was not tried with real headphones.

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

JobOS's icon comes and goes with the recorder's entry ([JobOS's icon](icon.md)).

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

A server that starts at login and does not run is started with `jobos server autostart on`, and not
with `jobos server run`: that one fills the terminal, and the server ends with its window. The page
and the commands name the one that is right for your computer.

On Linux and macOS the system starts the server or the recorder again when it fails, and not
after `jobos server stop` or `jobos client stop`. On Linux a server that fails again is started
after a longer wait each time, from ten seconds up to five minutes, so that a server that cannot
start as it is set up, with a wrong value in its settings or with its address taken by another
server, is not started every ten seconds. Once that is corrected, the next start brings the
server back, at most five minutes later. `jobos server autostart on` starts it without that
wait, and a server that fails later is then started again after ten seconds as at first. This was
tried on Debian 13, whose systemd is 257, and with no older one. The longer wait needs systemd 254
or later; an older systemd goes on starting the server every ten seconds, as macOS does. On Windows
the entry starts it at login and at no other time. Windows holds such entries back while it starts:
on a slow laptop they ran a minute and a half after the login, and the recording began after two.

On Linux a recorder that refuses its settings is not started again: it would refuse them every ten
seconds. It ends with status 78 and stays ended until the next login, or until `jobos client
autostart on` once the settings are corrected. On an account that lingers a login starts nothing,
so there it takes that command or a restart of the computer. On macOS the recorder is started every
ten seconds until the settings are corrected.

An entry that an earlier JobOS installed keeps the text it was written with until `jobos update`
writes it anew ([Bringing JobOS up to date](update.md#bringing-jobos-up-to-date)). `jobos server autostart
on` or `jobos client autostart on` does that too, and starts the server or the recorder again if the
entry had started it.

- **Linux:** a server that is started this way stops when you log out, unless the account
  lingers. `jobos server autostart on` says so where it does not, and `loginctl enable-linger`
  changes it. The recorder finds ffmpeg on the `PATH` that `systemctl --user show-environment`
  prints, and not on that of your terminal. Where there is none and the settings name none by its
  path, `jobos client autostart on` installs the entry, starts nothing and says what to install.
- **macOS:** the recorder's entry starts the helper application, which runs the recorder, so that
  the permissions of that application count and not those of a terminal; `jobos client allow` has
  macOS ask you for them. Without the helper application `jobos client autostart on` installs
  nothing and names the command that builds it. An entry names the directory in which your terminal
  finds ffmpeg, because launchd looks in the system's own directories alone. Where the shell finds
  none, as can happen over SSH, `on` keeps the directory that the installed entry names, and else
  takes the one where Homebrew links its programs. Where there is none either, and the settings name
  no ffmpeg by its path, `on` changes nothing and says so.
  macOS shows a notice for each entry and lists both in System Settings, under General, Login Items:
  the recorder as JobOS, and the server under the name of its Python. So the notice that "python"
  can run in the background is about JobOS's server, which the setup says as well. What you switch
  off there ends at once and does not start at the next login.
- **Windows:** both are run through `pythonw.exe`, so that no window opens. Where the Python that
  runs JobOS has no `pythonw.exe` beside it, `autostart on` installs nothing and says so. It changes
  nothing either, and says so, where it was to start the server or the recorder and finds no ffmpeg,
  neither through your terminal nor by a path in the settings. For each new entry Windows shows a
  notification, "Python is now configured to run when you log in", and it lists each under Settings,
  Apps, Startup as "Python", that of the icon too. What you switch off there does not start at the
  next login: `jobos client autostart status` and `jobos server autostart status` say so, and
  `autostart on` switches it on again. `jobos client status` says it of a recorder that runs. While
  the recorder runs, Windows shows its microphone sign in the taskbar.

On macOS and Windows what the two would print goes to `server.log` and `client.log` in the `state`
directory that `jobos paths` prints.

## What reads the words

To find again [what stood on a screen](screen-words.md) and [what was said in a call](meetings.md),
the computer that has the server needs a recognizer for each. JobOS does not bring them. The setup
asks for them, and this installs them at any time later, on that computer:

```
jobos words install
```

With `screens` or `calls` behind it the command installs one of the two, and `jobos words` says how
both stand. The recognizers work on that computer alone, and nothing of your recordings leaves it.

The command says first how much it fetches and how much of the disk that takes: for both about 700
MB and 1 GB, of which 490 MB are the model for calls. It fetches nothing where less than 5 GB would
stay free beside that, because the recordings need the disk too.

Everything is laid out in a directory of its own first. There each recognizer is tried, the one for
the screens on a picture whose words JobOS knows, and the one for calls on a second of silence. One
that does not work is not installed, and the command says why and ends with status 1. What works is
then put beside JobOS, which takes a moment. So an install that fails, or that you end with Ctrl-C
while it fetches, changes nothing of JobOS, and the recorder goes on. Run it again then: what uv had
fetched whole is not fetched twice. What uv said is in the file `words.log` in the `state` directory
that `jobos paths` prints.

A server that runs finds a new recognizer within half a minute and begins with the newest
recordings. `jobos update` keeps the recognizers.

They need memory while they work ([below](#how-much-memory-it-takes)). On a computer with less than
6 GB of it and no swap the question of the setup says what that means for the words, and so does the
command before it fetches anything.

On Windows nothing can be put beside a JobOS that runs. So the command opens a window for its last
step, which ends the server and the recorder where an entry for the login had started them, and
starts them again some seconds later. Leave the window open until it asks for Enter, and type no
other `jobos` command before that: uv cannot replace a program that runs. What you started yourself,
and an AI agent that was given `jobos mcp`, you have to end before, and the command says so before
it fetches anything.

A server that starts again knows no browser that was signed in before. So if you looked at the first
picture in your browser during the setup, the window opens the page of the day there once more at
its end. A window that you close before that opens nothing. Then `jobos update --finish` starts
again what was ended, and `jobos server page --open` opens the page.

Both recognizers also need Microsoft's Visual C++ runtime on Windows, which a new Windows lacks. The
command and the setup ask whether winget shall install it. That is a question of its own, because
the runtime is installed for the whole computer. Enter is a yes, since you have just chosen the
words. winget then works in your terminal, and Windows asks for your consent before anything is
installed. After a no, and where nobody can answer, nothing is fetched: JobOS records, and no words
are read. The line is named, for you to run:

```
winget install Microsoft.VCRedist.2015+.x64 --source winget
```

A Windows without `winget` is not asked. The address of [Microsoft's own
installer](https://aka.ms/vs/17/release/vc_redist.x64.exe) is named there instead.

All of this was tried on Debian 13 with Xfce, on macOS 27.2 on Apple silicon and on Windows 11, each
in a virtual machine. On the first two the server and the recorder went on running, and on Windows
the recorder stopped for six and for nine seconds. Not tried: Windows on ARM, for which not all of
the packages for the screens are built, and a Mac with an Intel processor.

### A JobOS that uv did not install

The command needs a JobOS that uv installed, as the install scripts do. For another one `jobos
words` says why it cannot be done and prints the line that you run instead. Where the Python that
runs JobOS has pip, that is `PYTHON -m pip install` with the path of that Python and the names of
the packages. Otherwise it is a line for uv:

```
uv tool install --python 3.13 --with rapidocr==3.10.1 --with onnxruntime --with faster-whisper https://github.com/jobos-tech/jobos/archive/refs/heads/main.tar.gz
```

End the recorder, the server and the icon before you run it, with `jobos client stop`, `jobos server
stop` and `jobos client icon off`, and start them again afterward. uv can remove the environment of
JobOS for such a line and make a new one, and **an install that breaks off there can leave no
JobOS.** The [install line](install.md#installing) brings it back then. Your recordings, records and
settings are not touched.

Leave the version of `rapidocr` in the line: JobOS is made for that one. uv installs what the line
names beside JobOS and removes every other package, so the line that JobOS prints also names what uv
holds beside it already, such as a package with an engine or a pass. Where JobOS cannot read that, a
sentence after the line says that such a package has to be added. The line ends with what JobOS was
installed from: the address of an archive or its path, the path of a clone, or `git+` and the
address of a Git repository. Where JobOS cannot tell, it ends as above. Where uv keeps JobOS
elsewhere than usual, as after an install with `UV_TOOL_DIR` set, the line begins with that variable
and `UV_TOOL_BIN_DIR`: copy it whole.

### How much memory it takes

This was measured on Debian 13 with Xfce, with one screen of 1,920 by 1,080 pixels:

| What runs | Memory |
|---|---|
| the recorder with its encoders | 330 MB |
| the server | 40 MB |
| the icon | 60 MB |
| reading a recording of a screen, with `rapidocr` | up to 590 MB |
| the same with Tesseract | up to 150 MB |
| writing down a recording of a call, with the model `small` | up to 720 MB |

The first three run all the time. The others run for one recording at a time, and their memory is
given back in between. On a Mac with macOS 27 and such a screen, reading a recording of it with
`rapidocr` took up to 1.6 GB.

On Linux the server begins with a recording only where there is room for that: 0.8 GB for one of a
screen, 0.4 GB with Tesseract, and 1.0 GB for one of a call. What is free of the swap counts as
well. Until then the recording waits. `jobos words`, `jobos server text JOB`, `jobos server meetings
JOB` and the page say what it waits for and how much is free. Nothing is lost by it, because the
recordings are kept, and the server goes on by itself.

On a computer with 4 GB and no swap a browser with a dozen pages left 0.4 GB. The words come there
once the browser is closed. They come sooner with swap, with a server on another computer, or for
the screens with [Tesseract](screen-words.md#the-recognizer-and-its-settings).

Where the memory runs out all the same, Linux ends a program. What reads the words has told it to
be the first, before your browser and your desktop. The recorder and the server go on, and the
server tries that recording again a quarter of an hour later at the earliest.

Windows and macOS make their swap larger by themselves when the memory runs short, and the server
does none of this there.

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

On Windows 11 the firewall asks at the next start of such a server whether networks may reach it.
The question names Python and not JobOS, because Python is the program that JobOS runs on. Choose
"Allow": until then the other computers get no answer, and `jobos client join` says there that the
server did not answer. The permission is for the kind of network that you are in at that moment,
public or private, and for that one Python. After another choice of the kind the other computers
get no answer, until the server has been started again and you have pressed "Allow" once more.

After a "Cancel" the other computers stay blocked, and Windows does not ask again. To undo it, open
"Firewall & network protection" in Windows Security, there "Allow an app through firewall", and
press "Change settings", for which Windows wants an administrator. Tick the box in front of
`pythonw.exe` and the one for the kind of your network, and press "OK". It counts at once.

`jobos server clients` lists the paired computers and when each last reported, with a word where
that report cannot be read, and after them the pairings that have ended, each with the day and with
what ended it:

```
c_75d77cd5c7ad  acme             linux    tower                    reported 12 s ago
c_4998dbfd0ef1  acme             linux    laptop                   reported 40 s ago
c_2b34b9d951f5  acme             linux    laptop                   ended 2026-03-14 (left)
```

Where the server takes no recordings because its disk has too little room, a line under the list
says so ([How much room it takes](privacy.md#how-much-room-it-takes)).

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
leaves all the same and says that the server could not be told. It gives the line that ends the
pairing there (`revoked`), `jobos server revoke` with this computer's identifier, to be typed where
the server runs. Do that before you pair the computer anew: a computer that is paired beside an
earlier pairing of its name counts as a second one from then on. A server that answers that it does
not know the computer has no pairing left to end, and the command says that instead.

Before it ends the pairing, `jobos client leave` has the recordings delivered that were not sent
yet, and says so. A recorder that runs closes what it is recording, as after `jobos client pause`,
and delivers it. Where no recorder runs, the command sends the recordings itself. That takes thirty
seconds at most. If the terminal is closed in that time while a recorder runs, recording stays
paused: `jobos client status` says so, and `jobos client resume` allows it again. Recordings that
did not reach the server in that time stay on the computer. The command says how many, and why where
that is known: that the server has not answered, or what it refused them with. `jobos client leave
--delete-recordings` deletes them, and has none delivered first. Recordings that you have had
deleted and that are here again, as from a volume that was away, are deleted and not sent, and the
command says how many. Where the directory of the recordings is not there, as on a volume that is
not attached, nothing in it is delivered or deleted, and the command says so, unless an empty
directory lies in its place. With `--delete-recordings` it ends the pairing all the same and reports
an error: give it once more when the volume is attached. With or without that option, the command
looks only into the directory that the recorder's settings name now. What an earlier one still holds
is neither delivered nor deleted, and the command does not mention it. A recorder that ran goes on
running and waits for the next pairing.

A deletion that still waits for the server ([Deleting a stretch](privacy.md#deleting-a-stretch)) is asked for
once more before the pairing ends. Where the server does not take it, the command names the
stretch, and only the server's owner can delete it there. It also names a deleted stretch of which
something is still on this computer, or can be because the directory of the recordings is not there.
The recorder deletes that when it can, also after the pairing has ended, and until then the list of
what you had deleted keeps it from being sent.

What becomes of other recordings that stayed on the computer when a pairing ended, by `jobos client
leave` or by `jobos server revoke`, depends on the next pairing. One for the same job on the same
server, at the same address, sends them. One for another job or with another server does not:
`jobos client join` moves them to `set-aside` in the computer's data directory and says so, and
nothing sends them from there. Where they lie on another volume than that directory, it copies them,
which can take minutes, and says nothing meanwhile. It does so only as long as two gigabytes stay
free there. Where there is less room, the computer is not paired and the code is used up. Make room
then, or delete the recordings with `jobos client leave --delete-recordings`, and use a new code.

Where you kept the recordings while you removed JobOS with `jobos uninstall`, `jobos client join`
moves all of them there, also for the same job on the same server, and says how many of them a
server has. Those are in a directory of their own, whose name ends in `.sent-acme` for the job acme.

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
within the limits under [Deleting a stretch](privacy.md#deleting-a-stretch). It can read none.

The connection is not encrypted yet: the server speaks plain HTTP. Use it between computers on a
network you trust, or put it behind what you already use for Hermes: a private network between your
machines, or a reverse proxy that adds TLS. A client accepts an `https://` address and checks the
certificate, which has not been tried against a real proxy yet. A proxy in front of the server has
two things to do:

- Pass on the addresses of a client, and no others: `/v1/health`, `/v1/pair`, `/v1/status`,
  `/v1/leave`, `/v1/delete`, `/v1/front`, what is under `/v1/segments/`, and the two for the
  reader of chats, `/v1/reader/plan` and `/v1/reader/pass`. What the reader delivers comes in one
  request of at most 4 MiB. A recording arrives under `/v1/segments/` in requests of up to 4 MiB,
  each with a `Content-Length`; the server refuses a body that is sent in chunks.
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
[`docs/protocol.md`](protocol.md) describes every request that this takes. The one with which
JobOS's reader of chats asks what the server knows of them already, `/v1/reader/plan`, is not in it
yet. A short script with `wget`, written from the document, was tried on Debian 13: it paired,
reported, delivered a file in two pieces and left. That was before the document told a client what
to do about a deletion and about a server whose disk has too little room.
