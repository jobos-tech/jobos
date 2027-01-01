# What is recorded, and where it goes

[All pages of the guide](README.md)

This page is for whoever is recorded by JobOS, and for whoever runs its server. After it you know
what is recorded, which computer has it and who can read it. You can set for how long video is kept,
and have a stretch of time deleted.

A recorded computer records its screen, the sound it plays and its microphone, while somebody is
logged in, the screen is not locked and recording is not paused. In a call, that includes what the
other people say. JobOS also notes which window is in front, with its title, and from when to when
nobody touches the keys or the mouse. A recorder whose settings name the capture module of a package
records what that module was made for, and the module decides whether somebody has to be logged in
for it. The recordings go to the server the computer is paired with and to nowhere else: JobOS has
no service of its own, and nothing in it sends data to anyone but that server. Only where you
connect a bot in Telegram, what the bot shows goes through Telegram ([What Telegram
gets](#what-telegram-gets)). If you have agreed to it, JobOS also asks GitHub once a day whether
there is a newer one, and that request holds nothing about you ([What JobOS asks
GitHub](#what-jobos-asks-github)).

- [When you lock the screen](#when-you-lock-the-screen)
- [Several screens](#several-screens)
- [When a part is missing](#when-a-part-is-missing)
- [What is left out, and what is noted besides](#what-is-left-out-and-what-is-noted-besides)
- [Your work chats, and the replies to them](#your-work-chats-and-the-replies-to-them)
- [What the desktop shows while JobOS records](#what-the-desktop-shows-while-jobos-records)
- [What leaves the computer, and what does not](#what-leaves-the-computer-and-what-does-not)
- [Where the files are, and who can read them](#where-the-files-are-and-who-can-read-them)
- [How much room it takes](#how-much-room-it-takes)
- [The settings files](#the-settings-files)
- [A second copy on one account](#a-second-copy-on-one-account)
- [Deleting a stretch](#deleting-a-stretch)
- [What Telegram gets](#what-telegram-gets)
- [What JobOS asks GitHub](#what-jobos-asks-github)

## When you lock the screen

The picture ends at once and the sound within about a second, and nothing is recorded until you
unlock the screen. That holds on Windows, on macOS, and on Linux with GNOME and KDE Plasma on
Wayland and with Xfce. On Windows the sound goes on until Windows itself says that the screen is
locked. That took a slow laptop three seconds as a rule, and nine at the most. On Ubuntu it went on
for three seconds once, on a computer that was short of memory. On Debian with Xfce it ended within
1.1 seconds in each of ten locks, while other programs kept every processor busy. On macOS a display
that sleeps counts as a locked screen.

On another desktop, on GNOME or KDE Plasma with X11, or behind another program that locks the
screen, JobOS may learn of the lock some seconds late or not at all, and then it records on behind
it. To find out, lock the screen for a minute, and look at that minute on the [server's
page](page.md) afterward.

On Xfce, JobOS knows the lock of light-locker, which Debian brings, and that of xfce4-screensaver.
The second program has a screen saver as well, which looks the same to JobOS, so its settings
decide. Where the saver locks the screen, as it does until you change that, nothing is recorded
while the saver is up. Where you have switched off the lock, or have the saver come without it, the
recording goes on behind the saver, so that a call is still heard. In the second case it also goes
on behind a lock that you start by hand.

## Several screens

With several screens, macOS, Windows and Linux with X11 record all of them, in one picture, and
Wayland the one that you share in the dialog, or on GNOME, with [JobOS's
extension](leave-out.md#gnome-with-wayland), each one that you share there. `jobos client screens`
says what is recorded on your computer:

```
Both of your screens are recorded, side by side in one picture.
`jobos client screens main` records the main one alone.
```

After `jobos client screens main` the other screens are in no picture, and `jobos client screens
all` has them recorded again. The recorder takes up either within some seconds, without a new start,
and what was recorded before stays. The main screen is the one that your system's settings call the
main or the primary one. An earlier JobOS recorded that one alone on a Mac and on Windows. So
`jobos update` says once at its end that all of them are recorded, and names the command that goes
back to the main one ([What is recorded after an
update](update.md#what-is-recorded-after-an-update)). `jobos client status` names it for a week
after several screens were first recorded. Neither does once you have chosen.

With GNOME on Wayland you can choose several screens in the dialog once [JobOS's
extension](leave-out.md#gnome-with-wayland) is installed. Each of them is recorded from the next
login on, all in one picture, as they stand beside each other. Your permission is kept for each set
of screens that you have allowed, so a laptop is recorded by itself as well as at its dock once you
have allowed both. Of screens that you have not allowed together the largest set is recorded that
you have, and `jobos client status` says how many that is. Where you have allowed none of them,
nothing is recorded, and the status says so until `jobos client allow` has your desktop ask. On KDE
Plasma you choose one monitor or all of them together, and that permission too is kept for the
monitors that are there ([KDE Plasma](setup.md#kde-plasma)).

On GNOME with Wayland the mouse pointer is not in the picture. With the pointer in it, GNOME 50
crashes when a recorded screen is unplugged or switched off and another one stays on, and your login
ends with every open program.

## When a part is missing

**When a screen comes, goes or gets another resolution,** the recorder begins a new file, and some
seconds are missing before it. It goes on by itself, and nothing has to be pressed. In trials these
were about seven seconds at the most on Windows 11 and about four on macOS 27.2. On Ubuntu 26.04 one
to three seconds of the picture and up to one of the sound were missing, and on a computer that was
short of memory two to eight and up to one and a half. On 24.04 it was mostly two seconds of the
picture, six at the most, and about one of the sound. On GNOME with Wayland it goes on with the
screens that you have allowed ([Several screens](#several-screens)). Where Windows gives no picture
of all screens together, the recorder records the main one alone and tries all of them again after
ten minutes. `jobos client status` says so meanwhile.

**While other programs take every processor,** as a long build can for minutes, no sound is missing,
and on a Mac, on Debian with Xfce and on Ubuntu no picture either. On Windows 11 the picture stands
still for up to about four seconds at a time then. After a pause or a stop it can also take up to
half a minute there until JobOS records again, because Windows' virus scanner has to have its turn
first. To leave JobOS's folder out of the scan does not change that. This was tried in virtual
machines for a minute at a time, with four busy programs on four processors, and on the Mac with
twelve on six. Where a computer with Windows is that busy for longer, more can be missing at the
moment in which one film ends and the next begins, about every five minutes. How much that is
depends most on whether a graphics chip reads the screen and makes the film. With one by NVIDIA
nothing was missing at six of seven such moments, and 2.6 seconds at one. Without a chip the
processor has to do that as well. The picture then stood still for eight seconds in the mean of 20
such moments, and for 20 at the most. An old laptop needs much longer. One from 2020, whose
processor ran at a sixth of its speed, lost 18 to 75 seconds of the picture at four such moments
while a film ran in the browser, and 66 to 149 at three while another program kept all processors
busy as well. What it recorded during the film came up to 19 seconds late. All of this was tried
with Windows 11 in virtual machines with four processors.

**When the clock of the computer is set,** back or forward by more than five seconds, the recorder
begins new files. About six seconds of the picture were missing then on Ubuntu 24.04, mostly one and
once two on Windows 11, half a second on Debian with Xfce and none on a Mac, and of the sound two
seconds at the most.

Where the clock is set back, new sound can also take the place of sound that was recorded before. A
recording of sound is named by the full five minutes at which it begins, and the server keeps one of
each name. So when such a mark comes a second time, as after a step from 17:33 back to 17:29, up to
five minutes of sound are replaced, also where the server had them already, and their words are gone
from the transcript. A step of an hour can take the sound of that hour. Both were seen in trials.
The pictures of both times stayed there: a film is named by the second in which it begins, so the
first one is lost only where two begin in the same second. A computer that has Linux beside Windows
can set its clock back by itself: one of the two can begin with a clock that is hours off, until the
network has set it right. Summer time, winter time and another time zone change nothing.

**When the computer loses its power,** the last seconds are missing: [how
many](capture.md#a-computer-that-loses-its-power).

## What is left out, and what is noted besides

On a Mac, on Windows and on Linux with X11 the password managers that JobOS knows are left out from
the start, and so is every application that you name. On GNOME with Wayland that begins with the
first login after its extension was installed. The private windows of some browsers are left out as
well. On a Mac those of Firefox are. Those of Chrome, Edge and Brave are once you have let JobOS ask
these browsers which of their windows are private, for which macOS asks you once for each ([Chrome,
Edge and Brave on a Mac](leave-out.md#chrome-edge-and-brave-on-a-mac)). JobOS asks them for the
place and the title of each window too, and keeps neither from there. Safari's are recorded unless
you give JobOS a permission that reaches much further ([Safari on a
Mac](leave-out.md#safari-on-a-mac)). [What is left out of the recording](leave-out.md) says what all
this covers, and what is recorded all the same.

On these systems JobOS also notes which window is in front while the screen is recorded: since when,
the application, and what stands in the title of its window, such as "Letter to the landlord.odt".
That is how it can tell you what you did in the spreadsheet on Tuesday. A title can say more than
you expect: the subject of a message, the name of the person that you write to, the address of a
page, or in a terminal the command that runs, with a password that you typed as a part of it. All of
that stands in the title bar in the picture too, but in this log it is easier to find. So you can
have the log keep the applications alone:

```
jobos client leave-out titles off
```

That holds from the next window on, and `titles on` undoes it. With the titles on, the log has them
as they are, up to 4,000 characters of each. Your server takes keys, passwords and the numbers of
cards out of them and shortens them to 300 characters after that.

A window that is in front for less than a second is not noted. Of an application or a private window
that is left out, the log says that something was left out at that time, and neither its name nor
its title.

The log also says from when to when nobody touched a key or the mouse, for each time of a minute or
more. That is how JobOS leaves a lunch break out of what a day went to ([What is
counted](work.md#what-is-counted)), and how a server on the same computer knows that nobody is there
and that it can read the words on the screens faster ([The words on the
screens](screen-words.md#the-words-on-the-screens)). It notes no key, no place of the mouse and no
number of either, and it does not ask the system for them. JobOS says nowhere how much somebody
types or how busy somebody was.

The log goes to your server with the report that the recorder makes each minute, after the
recordings, or at once where an agent is asked about the last minutes. What is complete is deleted
on this computer then. Until the server has taken it, it lies in files with names like
`w-20260314T101500.jsonl` in the directory `front` of JobOS's state directory, which is closed to
the other accounts of the computer. A server that is older than the log does not take it, and `jobos
client status` says so. What no server has taken within 30 days is deleted, and so is what is left
when the computer leaves the job or is paired for another one.

So that it knows when a call is over, the recorder looks every two seconds which programs use the
microphone and the loudspeaker. It keeps no name of them, and tells the server two times: since when
a call goes on or went on, and when it ended. The server keeps these times, because with them it
finds a [short call](meetings.md#which-meetings-jobos-finds) in which the others said little.

## Your work chats, and the replies to them

The reader of your chats is off until you switch it on ([Tasks](tasks.md#tasks)). JobOS sends what it reads
to your server and to no other place, as it sends the recordings. On the recorded computer it keeps
two files: `reader.json` with the switch and the names that you gave, and `reader-status.json` with
the numbers of the last pass, how many tasks are yours and what kept it from working. Neither holds
a word of a chat, nor does the client's log. `jobos client leave` removes both.

An agent can draft the reply to what a colleague wrote to you: when you ask it to, and by itself
where you have [switched that on](agents.md#replies-that-come-by-themselves). For that it reads the
message, what was said around it and what it finds in the recordings and the records of the job, and
all of it goes to the provider of the agent's model. Your colleagues have not been asked, so look
whether your employer allows it. A reply lies in the records on your server with the words that it
rests on, and JobOS sends it to none of your colleagues.

JobOS can send the reply to you. With `jobos hermes install acme --replies TARGET` a message about
each reply goes to the messenger that you named: your colleague's question, the passages of your
meetings, your screens and your notes on which the reply rests, and the reply itself. The service
behind that messenger has all of this then, and so has everybody who reads that chat. What looks
like a password or a key is left out of the question, and so are the values of the job's secret
variables. With `--replies bot` the owner and the admins of the job's [bot in
Telegram](telegram.md) get the message, and Telegram has all of it. With `--replies here` no
messenger gets anything. The computer that reads your chats shows a notification with the number of
the task and without a word of the chat.

A deletion takes the words of every reply that rests on the time you delete, and leaves the task
([Deleting a stretch](#deleting-a-stretch)). 90 days after a task was closed, the words of its
replies go by themselves. What has gone to a messenger stays there: neither takes anything out of
its chats.

## What the desktop shows while JobOS records

On Wayland the desktop shows a sign while the screen is shared, and it can end the share. GNOME does
so by itself when the screen goes dark or is locked, and when its resolution or its scale changes.
The recorder then opens the share again without asking, after a dark or a locked screen once it is
back. KDE Plasma ends the share when the recorded monitor is unplugged or switched off, and the
recorder waits until it is there again. If the desktop asks you anew which screen to share, its
dialog stays for two minutes, and it comes again later and after an unlock until you have answered
it. After Cancel nothing is recorded until `jobos client allow`. A share that you end yourself, at
the desktop's sign, is a pause: nothing is recorded until `jobos client resume`, which opens the
share again without the dialog. Where you end it within two seconds after the arrangement of the
screens changed, as when a monitor is plugged in, the recorder takes the change for the reason and
opens the share once more; end it again, or run `jobos client pause`. Where another desktop ends a
share and does not say why, the recorder takes it for your stop, and `jobos client status` says that
recording is paused. A stop a few seconds before `jobos client delete`, or while it is at work, is
kept as well ([Deleting a stretch](#deleting-a-stretch)).

On macOS the menu bar shows a purple sign while the screen and the sound are recorded. Its menu
names JobOS, or the terminal in which you started the recorder, and has a page for the sound and one
for each screen that is recorded. Stop Sharing ends the one whose page is on show, and that pauses
the whole recording: the recorder ends the others within some seconds, and nothing is recorded until
`jobos client resume`. A second click does no harm.

JobOS has an icon of its own beside that sign. The sign of macOS says that something records, and
the icon says whether JobOS does. Its menu has the pause, and more that would otherwise take a
terminal ([JobOS's icon](icon.md)). The same icon stands beside the clock of Windows, and in the
panel of a Linux desktop that has a place for it.

Every five minutes the recorder begins new files. The streams go on meanwhile, so nothing is missing
between two files, and Stop Sharing works at that moment as at any other. When a call has fallen
silent, the recorder begins a new file of the sound before that. Stop Sharing works then too, but
about a tenth of a second of what you say at that moment is missing. JobOS still ends a stream by
itself where it stops recording, as for a locked or a dark screen, a pause or a deletion, and where
it has to begin a new one: all of them after the Mac has slept, those of the picture when a screen
comes, goes or gets another size or place, and that of the sound when the Mac gets another
microphone or when you allow or forbid JobOS the microphone. The open menu can close then, and a
click in that moment can be lost. `jobos client status` says whether the computer records, and
`jobos client pause` stops the recording whatever the menu shows.

macOS can go on showing its sign, or a dot beside the clock, for a recording that is over. It does
so where a program that records crashes, or is ended by force, in the first moments of its
recording. Stop Sharing does nothing on such an entry, and the menu does not tell it from the entry
of a recording that runs. So go by `jobos client status` there, and log out of the Mac and in again
to remove the entry.

When this was tried on macOS 27.2, in a virtual machine, each of 39 clicks on Stop Sharing stopped
the recording, and nothing stayed in the menu bar after any of them. Twenty of the 39 came within
0.3 seconds before or after a change of files. In an hour with thirteen changes of files nothing of
the sound was missing, and the picture went on over them as it does within a file.

## What leaves the computer, and what does not

The server's page is served to a browser on the server's own computer and loads nothing from
anywhere else. To translate a page, Chrome and Edge send its text to Google or Microsoft. So this
page is marked as one that is not to be translated, and they do not offer it. To play a recording,
the server makes a file of it in the directory `play` under `state`, for your account alone, and
removes the file once it is sent. A server that ends removes what is still there and ends the ffmpeg
that was making one. What stays all the same goes when the server starts again: a file that a server
was making or sending when it was killed, and one that Windows did not let it remove because a
program still had it open.

What an agent looks at does leave the server's computer, as everything does that an agent reads: a
picture of the screen, the words that stood on the screens, a transcript, a note, a statement, what
a day went to or a list of computers that a tool returns goes to the AI provider that you set up in
Hermes, or in the other agent that you gave the tools. So does a question that you ask your agent on
the server's page. So does a task that you hand to your agent or that [it takes by
itself](autopilot.md#having-it-take-tasks-by-itself), with what you said to it, your instructions,
the messages around it and whatever the agent looks at to do it, which is not only what JobOS keeps:
it has all of its tools there ([The autopilot](autopilot.md#what-your-agent-can-reach)). Where JobOS
knows a key, the number of a card or a password for what it is, it leaves it out of the words, and a
picture shows it all the same ([What is left out of the
words](screen-words.md#what-is-left-out-of-the-words)). Where the job has a time zone, an answer
that holds a time names it. With every chat of the job's agent goes what the chat begins with: the
job's name, the first 2,000 characters of the brief and, where you have set them, the description,
your name and up to five other names ([What you set for a job](job.md#what-you-set-for-a-job)). What
you clear there is not in the chats that begin in Hermes afterward. Another agent can keep it longer
([Giving another agent the recordings](agents.md#giving-another-agent-the-recordings)). With the
daily pass switched on, the words of the day's screens go there every day without anybody asking for
them, as one text of at most 12,000 characters, or of about twice that on a day on which the clock
is put forward or back, unless you keep the pass from the screens with `--evening-screens off` ([The
daily pass](agents.md#the-daily-pass)). Where you have the pass name the work with `--name-work on`,
they go there by the stretches of the day, with the titles of the windows that were in front, also
where no words are read, and with the titles of your pieces of work, in an answer of at most 17,000
characters, and those of one earlier day with something to name in another. Where the reader of your
work chats is on, the first 200 characters of each message that was set aside in the last day, and
of what you wrote after it, go there with the daily pass as well, unless you keep it from the
screens. With the records of meetings switched on, the transcript of a meeting goes there a few
minutes after its end, without anybody asking for it ([The record of each
meeting](agents.md#the-record-of-each-meeting)). With the replies switched on, what somebody asks
you in a work chat goes there a few minutes later, with what was said around it and what the agent
finds for a reply, without anybody asking for that either ([Replies that come by
themselves](agents.md#replies-that-come-by-themselves)). With `--read-calendar on` a picture of the
screen on which your calendar stands goes there by itself, twice a day at the most ([The week on
your calendar](calendar.md#having-a-week-read)). With `--deliver TARGET` the day's record and a
message about each meeting also go through the service that you named, as every message of your
agent does there, and with `--replies TARGET` so does a message about each reply and, where the
autopilot is on, about what your agent asks.

`jobos server reads acme` lists what the agents of a job were given and when, and so does the view
Read by agents of the server's page. That is a record and no fence: an agent that can use a terminal
can read the files of JobOS itself, and that leaves no line. `jobos server job set acme
--agent-pictures off` keeps the pictures of the screens from the tools of the agents and leaves them
the words ([What your agents have read](agents.md#what-your-agents-have-read)).

JobOS itself sends [the variables of a job](job.md#the-variables-of-a-job) to no other computer. A
program that you start with `jobos server env run` gets the values of Default and of the
environment that you name, and what becomes of them is up to that program. The tools that JobOS
gives an agent tell it neither a value nor the name of a variable, and neither does what a chat
begins with. An agent that runs commands under your account can run those of `jobos server env` all
the same, as you can. What they print goes to its AI provider then: names with `list`, values with
`get` and `dotenv`, and with `run` whatever the program prints. A browser is given a value only
with a sign-in that may change something, and the page asks for one only when you press Copy or
Show. With a sign-in that only reads (`jobos server page --read-only`) it gets the list of the
variables, with their descriptions and without a value. With either sign-in the list of changes
under Settings has the names of the variables that were added, changed or removed. The server itself
looks for the values of passwords, tokens and keys among the words on the screens of their job, and
leaves them out there.

A transcript is kept as it was said. JobOS leaves nothing out of it, neither a password that
somebody reads aloud nor the number of a card, although it does so with [the words that stood on the
screens](screen-words.md#what-is-left-out-of-the-words). Where such a thing was said in a call, you
can [delete that stretch](#deleting-a-stretch).

Transcripts are made on the server's computer, by the recognizer that is installed there.
`faster-whisper` works on that computer's processor. The setup or `jobos words install` fetches the
model from hosts of its publisher, Hugging Face, and where neither has done it the first transcript
does. For a job with a [bot in Telegram](telegram.md#in-a-call) that is to tell you when somebody
says your name, or whose meeting chat you have opened, the server fetches a second model from there
by itself, `base`, with which it hears a call while that goes on. The publisher learns from each the
computer's address, which model is wanted, the versions of Python and of the package that asks, the
AI agent whose shell the command or the server was started from, where that shell names one, and
your account there, if this computer's account is signed in to one. Nobody is asked for a model
after that as long as its files are there, and it stays as it was fetched.

The words on the screens are read on the server's computer as well, by the recognizer that is
installed there ([The words on the screens](screen-words.md#the-words-on-the-screens)). JobOS sends no picture
anywhere for that. The package `rapidocr` fetches a model of its own that is missing or damaged, so
JobOS does not use it then. As JobOS runs it, it asked nobody on Debian 13, also with a model
missing or damaged, and that has not been looked at on macOS or Windows.

The list of a day with its stretches, its pieces of work and their hours ([What a day went
to](work.md#what-a-day-went-to)) is made on the server's computer, from the recordings, from these
words and from the log of the windows. JobOS sends neither that list nor the titles and sentences
that you write there to anybody.

The library with which `faster-whisper` finds the voices, and on which `rapidocr` runs, reports to
its maker, Microsoft, unless it is told not to. JobOS turns that off before it loads or starts any
recognizer (`ORT_DISABLE_TELEMETRY=1`). That a transcript asks nobody once the model is there was
tried on Debian 13, and not on macOS or Windows. A recognizer of your own, for speech or for text, a
pass and a capture module do what their programs do.

## Where the files are, and who can read them

`jobos paths` prints the three directories that JobOS keeps its files in: `config` for settings and
credentials, `data` for the recordings and the records, and `state` for logs and for what JobOS
notes about what runs. On the server, `jobs/<job>/recordings` under `data` holds the recordings of
a job, `jobs/<job>/meetings` the transcripts as files, `jobs/<job>/downloads` the video files that
were built of a stretch, `passes/<pass>` what a pass of a package keeps, and
the file `server.db` the records: the jobs and what was set for each, the pairings, the index of the
recordings, the meetings, the words that were said in them, those that were read on the screens, the
notes and the statements, the pieces of work with their titles and hours, the messages of your
chats with their tasks and the replies that were drafted to them, and [the variables of your
jobs](job.md#the-variables-of-a-job) with their values.
It also has a row for each request that a job's agent made to a model ([What the agent's models
took](agents.md#what-the-agents-models-took)), so a copy of it holds the identifiers of the agent's chats
and the times at which you used the agent, and no word of a chat.
And it has a line for each answer that gave an agent something of a job: when that was, the name of
the agent, what kind of thing it was and of which time, and no word of it. Such a line goes after a
year, or when you clear the list.
What to back up is `data`, which is the archive and the records file, and `config`, which is small.
Copy `server.db` while no server runs (`jobos server stop`): a running server keeps its newest
entries in two more files beside it. `jobos update --copy-records` makes such a copy before an
update ([Bringing JobOS up to date](update.md#bringing-jobos-up-to-date)).

On Linux and macOS only your account can read what JobOS keeps there, also where the directory
around it is open to the other accounts of the computer, as one on another disk often is: JobOS
makes its files and directories closed to them. What an earlier JobOS has left open is closed when
the server or the recorder starts, and the log says of how many files that was so. The three
directories themselves, the settings files that you write and whatever is not JobOS's keep the
rights that they have. A program of others that JobOS starts for you, such as Hermes, `uv` or your
browser, makes its files as it does without JobOS.

On Windows a file has its rights from the directory in which it is made, and JobOS makes the three
directories for your account, the system and the administrators alone. A folder that you copy to
another place has the rights of that place, and at the top of a disk other accounts can read and
change what is there. Where one of the three directories is open to others, the server and the
recorder close it when they start, with all that is in it, and `jobos client status` says so once.
The directory around the three stays as it is.

The recordings that wait for the server can be in a directory of yours: `root` in `recorder.json`
names it, or `ring` in the `data` directory is a link to it. The recorder closes its recordings and
files there as well, when it starts and when the disk is there again, and the directory keeps its
rights. On Windows only the directory itself can be closed. The recorder does so where nothing but
its own files is in it. Beside other files of yours the recordings stay open to whoever can read
those, and the recorder's log says so. Give the recordings a directory of their own then.

The owner token is the key to everything the server keeps: whoever holds it can ask the server for
the recordings, the pictures of the screen and the words on them, the transcripts, the notes, the
statements, the chats and the variables of every job, with their values. JobOS makes it the first
time it is needed and keeps it in the file `owner-token` in the `config` directory, which only your
account can read. The commands of JobOS and the Hermes plugin read it there, the server gives it to
the passes of packages that its settings name, and the server takes it only from a program on its
own computer.
Another account on the same computer cannot read the file. It can run a program that listens where
the server is expected, so before JobOS sends the token anywhere it asks the listener to show that
it already holds the token, and sends nothing to one that cannot. The recorder asks the same before
it sends the server of its own computer anything: a recording, a report, the log of the windows or
what it read in a chat. What such a program can still do is stand in the server's way: no server can
start on a port that it holds, and where a command or a tool finds it in the server's place, it says
that what answers there did not show that it holds the owner token. What is recorded waits on this
computer meanwhile, and `jobos client status` says that another program answers in the server's
place. A program that runs under your own account can read the file as JobOS does, and so can
an administrator of the computer. Keep that in mind on a computer that you share.

A recorder whose server is on another computer has no owner token to ask with, and sends its
recordings to whatever answers at the address that it was paired with. An `https://` address
protects them there, because the recorder checks the certificate. A tunnel such as `ssh -L` ends at
a port of your own computer, which another account of that computer can take while the tunnel is
down.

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

## How much room it takes

The server keeps every recording unless it is told for how many days to keep video, which is most of
what an archive holds. At 1920 by 1080 pixels, eight hours of a Linux desktop on which text scrolls
and windows move come to about three gigabytes of video. Eight hours of a still screen come to a
third of one there, and to three quarters of one on a Mac with a photograph as its background. These
sizes are reckoned from recordings of ten minutes. A still screen takes more room the more text it
shows: on a Linux desktop with X11, a terminal full of small text, in which nothing moved, took 6.4
megabytes a minute, which makes 3.1 gigabytes in eight hours. That was measured for five minutes on
a virtual computer. Eight hours of sound come to about 0.3 gigabytes where neither side is ever
silent, and to a tenth of that where nothing is heard.

`keep_video_days` in `server.json` sets the limit:

```
{"keep_video_days": 90}
```

While the server runs, at its start and then once an hour, it deletes the picture files of the
five-minute periods that ended more than that many days ago. Sound is not deleted for its age, so
the meetings and their transcripts stay, and the timeline goes on showing when each computer was
recorded. The words that were read on those pictures stay as well, and what was not read by then is
not read any more. The names of your work and their hours stay too, also where the words of that
time are deleted because `keep_days` is set ([The words on the
screens](screen-words.md#the-words-on-the-screens)). They go when you delete the recordings. `jobos
server frame` for a moment whose picture was deleted says that the picture is no longer kept. `jobos
server timeline` counts the pictures that are kept: a stretch whose pictures were all deleted reads
`picture no longer kept` in place of their megabytes, and one that has lost its older pictures reads
`2.5 MB picture (older pictures no longer kept)`. `0`, or no setting, keeps video for good. A value
that is not a whole number of days keeps the server from starting, with a line that names the
setting. What was recorded in a stretch of time, sound and picture, is deleted at your word
([Deleting a stretch](#deleting-a-stretch)).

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
`recorder.json` of its computer. With about 40 gigabytes in it, a recorder deletes its oldest
recordings, also those that the server does not have. With less than about two gigabytes left on its
disk it deletes none and records nothing. The [icon](icon.md) and `jobos client status` say so, and
it goes on by itself once there is somewhat more room.

So a full disk costs no recording that is there, but it can cost those that would have been made.
That is so even where the ring itself holds the room, because its server was away for long: the
recording stops, and what waits in the ring stays. Then the server makes room by taking the
recordings, or you do by deleting some of them with `jobos client delete`
([Deleting a stretch](#deleting-a-stretch)). `jobos client status` says how much they take.

Where one computer is both the server and a recorder, the reserve does not stay free. The server
stops taking recordings at its 5 gigabytes, and the recorder goes on writing to the same disk, down
to its own two. There it stops as well, and what the server has not taken waits in the ring until
there is room. A server that keeps every recording comes to that point one day, and
`keep_video_days` puts it off.

Only recordings are held back. The server writes its records, transcripts and notes whatever room
there is, but reads no more screens while there is less than 0.2 gigabytes beside the reserve, and
other programs write on the disk as well. With `0` the server takes recordings until the disk is
full. The server reads the setting when it starts.

The video files that you have built of a stretch ([Saving a stretch with a
command](page.md#saving-a-stretch-with-a-command)) take 10 gigabytes together at the most, for all
jobs, or as many as `downloads_gb` in `server.json` says, a whole number:

```
{"downloads_gb": 30}
```

With `0` the server builds none. A file counts from the moment at which you ask for it. Until it is
ready it counts with all that its building needs, a little more than twice what its recordings
take. Where there is no room for another one, the server says so and you delete one first. It never
deletes one to make room, and neither a lower setting nor `keep_video_days` takes one away. What
`min_free_gb` keeps free for recordings stays free beside them.

## The settings files

A `server.json` that cannot be read as settings keeps the server from starting: a file that is not
JSON, for which the line names the file and the line and column at which reading stopped, a file
that is JSON and not an object, and a file that is not text in UTF-8. The line says to correct the
file or to remove it; without the file the server runs with no settings. A file that your account
may not read keeps the server from starting as well, with a line that names the file and what the
system says of it.

A setting whose value is not of its kind keeps the server from starting as well. `listen`, `url`
and `ffmpeg`, which names the ffmpeg program where it is not on the `PATH`, are text in double
quotes. `transcribe` is an object, and in it `engine`, `model`, `live_model` and `language` are
text, `during_calls` is `true` or `false`, `words` is a list of texts, and `command` is a list of
texts that begins with the program. `screen_text` is an object, and in it `engine`, `program` and
`language` are text, `share` is a whole number from 5 to 100, `back_days` one from 1 on and
`keep_days` one from 0 on, and `skip_jobs` and `skip_computers` are lists of texts. `passes` is an
object, and so is the value of every key in it. `client_delete_hours`, `min_free_gb` and
`downloads_gb` are whole numbers, from 0 on. The line names the setting and shows how it is written.
For a port that was written as a number, `{"listen": 8760}`, it reads:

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

`screens` in it is what `jobos client screens` writes, `"all"` or `"main"`. Without it all screens
are recorded, and any other word counts as `"main"`. This is the one setting that the recorder looks
at again while it runs, so a change by hand counts within some seconds too.

Four more settings of that file are for a computer that the defaults do not fit. `ffmpeg` names the
ffmpeg program where it is not on the `PATH`, and `holder_python`, on Wayland, the Python that has
the D-Bus and GLib bindings. `max_bytes` is how many bytes the ring holds at most, 40 GiB
(42949672960) without it. Past that the recorder deletes the oldest recordings of the ring, also
those that the server does not have. `min_free_bytes` is how many bytes stay free on the ring's
disk, 2 GiB (2147483648) without it. While fewer are free, the recorder records nothing and deletes
nothing. It goes on once 256 MiB more than that are free, so that it does not stop and begin with
every file that another program writes there and removes.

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
package, and [`docs/capture.md`](capture.md#on-windows) says what else is missing there.

JobOS loads only the module that the setting names. It runs with the recorder's rights, which are
those of your account: it can see the screen, hear the microphone and what the computer plays, and
read and send your files, whatever it was made for. So install one as you would install any program
that you give those rights. [`docs/capture.md`](capture.md) says how a capture module is
written, and [`examples/jobos-capture-pattern`](../examples/jobos-capture-pattern) is a whole package
to copy from: it records a test picture and a tone. It was installed with uv beside a JobOS on
Debian 13 and recorded in a second copy of JobOS that was started without a desktop's environment,
and the server showed and played its picture and its tone. That was before two repairs: a damaged
package hides no other one now, and the recorder itself holds every module to the pairing and the
pause. No capture module of a package has been tried on macOS or Windows. The interface between the
recorder and a capture module may change until JobOS has a first release.

## A second copy on one account

`jobos --home DIR` before any command, like the variable `JOBOS_HOME`, puts the three directories
under `DIR`. That is how a second, separate copy of JobOS runs on one account. It has a pairing,
a ring and a recorder of its own, and entries of its own for the start at login. Its server needs
a port of its own, as `listen` in its `server.json`. The commands that JobOS names in what it prints
are without `--home DIR`, but for those of `jobos uninstall`: add it to each that is meant for the
second copy.

## Deleting a stretch

A private call, a password on the screen, a day that was not work: what was recorded in a stretch
of time can be taken back, by the owner of the server for a job, and at a recorded computer for
what that computer recorded. On the server's computer:

```
jobos server delete acme --last 15m
jobos server delete acme --from 2026-03-14T10:17:00 --to 2026-03-14T10:40:00 --client laptop
jobos server delete acme --day 2026-03-14
jobos server delete acme --app Signal
```

The command shows what goes and asks before anything is changed; `--yes` leaves the question out. It
cannot be undone. A duration is a number with `s`, `m` or `h`. A moment is a date and a time by the
clock of the job ([What you set for a job](job.md#what-you-set-for-a-job)), and the question has the
offset from UTC behind every time. A time alone, such as `14:00`, is one of today, and at `--to` one
of the day on which the stretch begins. One that is still to come today is refused, with the line
for yesterday. With a day, which is one by the same clock, the whole of it goes, and with `today` or
today's date what was recorded on it so far; `yesterday` is a day too. Where the server's computer
does not know the time zone of the job, the command takes no day, and a moment only with its offset.
Whole recordings are deleted, the picture and the sound, and a recording is a file of up to five
minutes. So a deletion usually begins earlier and ends later than what was asked for. The question
names the time that you asked for, and then how far the recordings reach that go. A recording that
holds nothing of the time you asked for stays, even where it lies within that reach, such as one of
another computer. The answer says of the time beyond yours that a part of what was recorded in it
went too.

On a computer whose processors are all at work, a new recording can be named some seconds too late:
twelve in one trial, on a slow laptop with Windows 11 that played a film. Where the time that you
delete ends before that name, the recording stays, with what it shows in those seconds. So let a
deletion end half a minute later where the computer was that busy.

With the recordings go the words that were read on their screens, the transcripts of the meetings
that were heard in them, with the words so far of one that still goes on, the records that an agent
wrote of those meetings and the [statements](memory.md) with words from them. The record of a
meeting stays where nobody spoke in any of its recordings that go, as in the quiet minutes after a
talk, and no call of the meeting goes with them. Where an earlier JobOS made the transcript of a
meeting, nobody can tell in which recording a word was heard, and the statements with later words of
that meeting go too. A record also goes where JobOS cannot tell any more whether
it holds words of that time, because the recordings of its meeting have changed since it was
written. The command names such a record by itself. `--keep-notes` keeps the records and the
statements. Where enough of a meeting is left, it has a new transcript with the words of the
recordings that are left, and none of these is heard again. The log of the windows of that time goes
as well, with its titles and the times in which nobody touched the computer, for some minutes more
on each side. So does the week of your calendar that an agent read off a picture of that time, and
that you had a call in the time of these recordings.

What an agent prepared for a meeting ([Preparing a meeting](calendar.md#preparing-a-meeting)) goes
where it was made after the deleted time began or up to five minutes before, because it can hold
words of that time. The command names these meetings before it asks, and `--keep-notes` keeps what
was prepared for them.

Where the time of a day has names, as pieces of work with their hours, the pieces lose the minutes
that these recordings hold. A sentence about the work goes with any of the minutes that it tells of.
A piece of which no time is left goes with its title. One that has time left, on this day or on
another, keeps its title. The command says so where that title was given for time that goes, because
it can have a word that you want to be gone. The hours that go cannot be had back, and
`--keep-notes` does not keep them.

A reply that an agent drafted to a colleague loses its words where it rests on something that goes:
on what was said or shown in one of these recordings, on a record or on a statement. What was said
of its task goes with it, such as what is missing for an answer, and so does every later reply to
the same message, because it was written from the earlier one. One reply can answer several
messages. It goes with what any of them loses, but not where that message was edited, deleted or
settled by itself after the reply was written: it is a task of its own then. What was said of a task
that has no reply goes by the same rule. `--keep-notes` keeps no reply that rests on the recordings
themselves.
The message of your colleague and its task stay, and so do how and when a reply was sent. The
command names these tasks before it asks. Where you remove a single note or statement, the replies
that rest on it lose their words as well.

What you promised in a meeting stands on the list of your tasks in the words of its statement and
has none of its own. Its line is closed when the statement goes, and what your agent said of it goes
as well, with the reply to a message that is one line with it. The command says which promises leave
the list before it asks, and once more when it has deleted.

The words of a reply and what was said of a task also go by themselves, 90 days after the task was
closed. The server looks for such tasks when it starts and once an hour.

The record of a day is kept, because most of it is about other things, and the command names it. It
can say what the screens showed in the stretch, and `--day-notes` deletes it too. That goes for each
day on which the stretch lies, or a meeting began that was heard in it, by the clock of the job or
by that of the server's computer. Where the two clocks differ, it can be the record of one day more.
The command also names the records of the day before and of the day after where they can hold some
of that time: where the two clocks give different days, where the server's computer does not know
the time zone of the job, and where that was set, changed or cleared after the stretch began.
`--day-notes` leaves these, and `jobos server note remove` takes one away. The facts, the documents,
the statements for a day or from a document and the brief of the job are kept, and so are what was
set for it, its variables, what was read of its chats with the tasks made of it, and the list of
what its agents have read.

A video file that you had built of a stretch goes whole where one of the deleted recordings is in
it, because nothing can be cut out of it. The command names these downloads by their numbers before
it asks. A copy that you saved of such a file stays where you put it.

What was deleted stays deleted. A computer that was away and delivers that time later is turned
away, also when it has left since and was paired anew under the same name. It then deletes its own
copy. Until its recorder runs again that copy stays, and `jobos client delete` on that computer
removes it at once. The question cannot count what has not arrived yet.

Where the server's computer is recorded itself, what it still has of that time beside the server's
copy goes at once too. A recording that another program has open there, such as a player on Windows,
cannot go at that moment. The command says how many these are and ends with status 1. The recorder
deletes them as soon as nobody has them open, and `jobos client status` names them until then.
Another computer can keep the newest recording of its screen and of its sound while it does not
record, also where the server had both. They go once it records again, or with `jobos client delete`
there.

`--app` deletes what was recorded while one application was in front: on any day, or only in the
time that `--last`, `--day` or `--from` names. The command says for how long the application was in
front of which computer, how many recordings that takes, and what goes with them. These are whole
recordings too, so what else the screen showed in the same minutes goes as well. The command names
the times of these recordings, the first eight of each computer, and how many more there are. When
it is ended before all of them are deleted, it prints a line for each time that is left, which
deletes the rest. A part of the name is enough where no other application has it in its name. Where
several do, nothing is deleted: the command lists them, and you give the whole name of one. It goes
by the log that a recorded computer keeps of its windows. The log has the window in front and none
beside it: what the application showed beside another window stays, unless it lies in one of these
recordings. The command says of which times the log has nothing. What a computer has not delivered
yet is not found either, so give the command again once a computer that was away has delivered. On
Wayland there is such a log on GNOME alone, once [JobOS's
extension](leave-out.md#gnome-with-wayland) runs, and there is none of what was recorded before
JobOS kept one: delete that by its time.

A deletion without `--client` covers every computer of the job. One with `--client` covers the
computer that has this name, across its pairings. A computer that is paired anew under another name,
or while its earlier pairing is still in force, is another computer to the server, so what it
delivers under the new pairing is not covered. And another computer that takes the name of one that
has left is taken for that one, so it is covered too.

A deletion needs the running server. What the server cannot remove at once, such as a file that
another program has open or the file from which a browser is loading one of the recordings, it tries
again every hour and when it starts. `jobos server deletions acme` lists what was deleted, when and
at whose word, and says `not done` for as long as something is left.
[ARCHITECTURE.md](../ARCHITECTURE.md#deleting-a-stretch) says how the server carries a deletion out.

At the recorded computer:

```
jobos client delete --last 15m
jobos client delete --from 2026-03-14T10:15 --to 2026-03-14T10:40
jobos client delete --day 2026-03-14
```

This deletes what the computer recorded, on the computer and on its server, with the words of the
screens and the transcripts, the records and the statements of the meetings, and the hours of that
time in the pieces of work. It shows and asks in the same way. The log of the windows of that time
is deleted with them, for some minutes more on each side, as the recordings are. What was read of
your calendar at that time goes on the server, and so does what was prepared for a meeting since
then. The replies that rest on something of it lose their words on the server, and the answer has
their number. A video file that the server had built of one of these recordings goes too, and the
answer has the number of those as well. The file that is being written goes as well: recording
pauses for some seconds until the recorder has closed it, and then goes on. A pause of your own
stays. Recordings that were set aside because the computer was paired anew go too, and the question
names their job where it is known.

The question names the time that you asked for, and then how far the recordings reach that hold some
of it, because each of those is deleted as a whole. A recording that holds nothing of the time you
asked for stays, even where it lies within those other times, such as one from before a pause.

The command asks the server before it asks you, and deletes nothing with that. So the question says
how many recordings of that time the server has and how far they reach, also where this computer has
none any more. It names each kind of thing that goes there with them, such as statements about the
meetings, the log of the windows or a promise that leaves the list of your tasks, and none of which
there is nothing. What an older server does not count is named in any case. The question also names
what stays there: everything, where the server leaves the deletion to its owner, and what this
computer delivered under an earlier pairing, which only the owner deletes. The server is given five
seconds. Where it does not answer in that time, or has an older JobOS that does not say it
beforehand, the question tells you so. It then says how far a recording on the server can reach,
which can be some minutes more on each side.

When it has deleted, the command names the time that you asked for once more: nothing of it is left.
Then it says from when on, or up to when, a part of what was recorded before or after that time went
too, because recordings go whole. It counts what went here and what went on the server, each kind
that the question named with its number. Where something of the time that you asked for is left, the
command says what and why, and says nowhere that everything is gone. So it is also where the server
keeps recordings of an earlier pairing, and where it has not said beforehand whether it does.

Here a moment and a day, and so a time alone, `today` and `yesterday`, are those of this computer's
own clock, whatever time zone the job has.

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
has deleted that time turns it away, and the computer deletes it then. Where the server has not
answered yet or has refused, the computer deletes it by itself, whenever it comes back.

On a computer that is not paired there is no server to ask. So where the directory holds no
recording at all, the command says so and ends with an error, because the volume can be away. If it
has deleted recordings of that time that were set aside, the deletion is written down, and what the
volume holds is treated as above. If it has found nothing, it writes nothing down and names the line
to run once the volume is back. Without that line, what the volume holds of that time is sent once
the computer is paired again for the same job on the same server.

Only their time tells such recordings from others. So if the clock of this computer is set back into
a deleted stretch, what it records while the clock shows a time in that stretch is deleted as well.
That does not end, whether the server has deleted the stretch or has refused to.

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
under [What the desktop shows while JobOS records](#what-the-desktop-shows-while-jobos-records).

A server that does not answer is asked again by the recorder until it has deleted the stretch, and
one that could not remove everything at once until nothing is left. `jobos client status` names
every deletion that waits for the server or is not finished there, and every stretch of which
something is still on this computer. With `--json` it tells a program the same, under `deletions`.
It also counts the recordings whose time was deleted on the server and which this computer could not
delete. The computer hears of such a deletion when it delivers. So a recording of that time that is
still being written stays here until its file is closed, after five minutes at the latest, and the
status says nothing of it until then.

The deletions that are not finished are listed in `deletions.json` in the `state` directory. Of one
that no server has carried out, the two times of the stretch, the server and the job stay in that
file until you remove JobOS: without them the computer would not know a recording of that time that
comes back later, and would send it. While that file is damaged, or behind a
link to a disk that is away, nothing is sent and no deletion goes on, because nobody can tell what
must not be sent. `jobos client status` says so, and how to go on.

The server takes a computer's word only for what that computer delivered under its present pairing,
and only for a stretch that begins within the last 24 hours. So a day that is over goes from the
computer, and on the server it is the owner's to delete. The question says so, the command says it
again at its end, and `jobos client status` does for seven days. The computer sends nothing of that
time, also after them.
`client_delete_hours` in `server.json` sets another number of hours, and `0` leaves every deletion
to the owner of the server:

```
{"client_delete_hours": 0}
```

A deletion does not reach everything. These can stay:

- **What has left JobOS:** what an agent or an AI provider has kept of an answer, a message about a
  meeting or a reply that was sent to you, what a bot in Telegram has sent, a picture, a video file
  or a copy that a person saved, and what a package keeps for itself, such as a recognizer or a
  pass.
  Before `jobos server delete` asks, it names the agents that have read some of that time and says
  how often. A recorded computer is told numbers alone: `jobos client delete` says in its question
  and at its end how many agents have read some of that time, and how many titles of pieces of work
  were given for it and stay. On the server's computer `jobos server reads acme --of DAY` lists what
  was read of a day, and `jobos server work acme --week DAY` the pieces of a week.
- **A picture that a Hermes agent looked at.** It lies under `jobos-screens/acme/` in the temporary
  directory that Hermes gives its tools, `~/.hermes/cache/scratch` for the default agent, and the
  server does not look there. It goes when the agent next uses one of its JobOS tools, when JobOS is
  taken out of the agent with `jobos hermes remove` or removed with `jobos uninstall`, or when you
  delete it. The tools ask the server what was deleted, once a minute at most, and remove those
  pictures before they do anything else. The same holds for an agent of another kind that runs under
  another account or has another temporary directory than the server.
- **A question to your agent on the server's page, and its answer.** JobOS has both in the server's
  memory alone, until the server ends and for a day at the longest, and a deletion does not look
  there. They are in no file of JobOS and in no log. Hermes keeps the chat until you delete it
  there, with the command that the view Ask names ([Asking on the server's
  page](agents.md#asking-on-the-servers-page)). A question in a [meeting
  chat](telegram.md#the-meeting-chat) has words of the call in it, and stays in Hermes in the same
  way, with the picture of your screen where you sent that along. Hermes makes a second copy of such
  a picture, and JobOS removes that at once. It cannot where it had to start the command `hermes`
  for the question, because Hermes's gateway did not run. That copy lies in `cache/images` in
  Hermes's own folder, also after the chat is deleted, until Hermes removes it about a day later.
- **What your agent read for the bot in Telegram.** Each Past 24h and Next 24h has a chat of its own
  in Hermes, with the words on the day's screens that the agent read for it. So have your questions
  there, the preparation of a meeting and the reading of your calendar. Hermes keeps them until you
  delete them: `hermes sessions prune --source tool` lists them, with the questions that you asked
  on the server's page and whatever another program had Hermes do under that name, asks, and deletes
  them. An agent with a name is given as `hermes -p NAME sessions ...`.
- **What your agent did for a task of yours.** What you said with the task, and what the agent asked
  and answered, are words of the task and go as those of a reply do. A file that the agent wrote or
  changed stays, and so does whatever it sent. Hermes keeps the chat until you delete it there ([The
  autopilot](autopilot.md)).
- **The chats in which your agent wrote by itself.** Each [record that comes by
  itself](agents.md#the-record-of-each-meeting) has a chat of its own in Hermes, with the transcript
  that the agent read for it. So has each daily pass, and each look at a work chat for a reply.
  Hermes keeps them until you delete them there. `hermes sessions prune --source cron --title
  "Meeting of"` lists those of the meetings, asks, and deletes them. With `jobos-evening` in the
  place of `Meeting of` it is those of the daily pass, and with `jobos-reply` those of the looks. An
  agent with a name is given as `hermes -p NAME sessions ...`. The files in which Hermes had saved
  the answers of these runs do go: within two minutes after the deletion while Hermes runs in the
  background, and otherwise once it does.
- **The last message of each answer in Hermes.** Hermes notes in its own file, `state.db`, what your
  agent said last in each run and under each question, so that it does not do the same thing twice
  when a request reaches it twice. That note stays when you delete the chat. Hermes 1.1.2 takes it
  out a week later at the earliest, and only when a `hermes sessions prune` deletes some other chat.
  Of a question it is the whole answer. Of a record that came by itself it is a short message on the
  meeting, with what was decided.
- **What Hermes itself has deleted.** The other words of a chat that is deleted there stay in the
  free room of `state.db` until others take their place. `hermes sessions optimize` takes them out.
  It refuses while Hermes runs, so close its chats and its application first, and end what runs in
  the background with `hermes gateway stop`. Afterward `hermes gateway start` begins that again.
- **A reply that you sent.** It is a message of the chat, which your colleagues can read there, and
  it stays in what was read of the chat.
- **A reply that names nothing it rests on,** and what an agent said of a task that has no reply,
  such as what is to be done, where that names nothing. Nobody can tell what these were written
  from. The command says how many there are before it asks. `jobos server drafts acme --forget all`
  takes the words of all replies of the job and what was said of all its tasks, also a note that you
  gave one yourself. The number of a task in the place of `all` takes those of this task.
- **What an agent writes later** from a transcript that it had read. The server refuses the record
  of a meeting whose words were deleted since, or made anew, and an agent's chat writes none of a
  transcript that it has not read since Hermes was started. Nobody can tell what an agent puts into
  a fact or into the record of a day.
- **What the disk still holds.** JobOS removes files as any program does and does not overwrite the
  disk, so a snapshot or a backup of the disk keeps them. `jobos server delete` names copies of the
  server's records that lie beside them, which hold the words of the meetings and of the screens
  too. In the records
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

**What was tried.** On Windows 11, macOS 27, Ubuntu 26.04 and Debian 13 with Xfce, beside a recorder
that recorded the real screen and sound and with the server on the same computer: the last five
minutes were deleted from [the icon's menu](icon.md#the-menu), and then the time in which one
application had been in front. Every recording that held a moment of that time was gone from the
disk, the timeline and the search, and no other one was. The computer recorded again within about
half a minute. On Windows the owner also deleted a stretch of the day before, with the words of its
screens and of a meeting.

On Debian 13 with GNOME 48 the recorder finished a deletion whose command was killed, in a little
over a minute, and one that was asked for while the server was ended was carried out once it ran
again. Whoever ended the share of the screen at the desktop's sign some seconds before the command,
there or on a Mac, found recording still off after it.

**Not tried:** a server with several computers, a recording that another program on Windows has
open, and an encoder that the system does not end.

## What Telegram gets

Nothing, until you connect a bot of your own to a job ([A bot in Telegram](telegram.md)). From then
on everything that the bot shows and everything that is written to it goes through Telegram, and
Telegram can read it: the name of the job, the names of its computers and whether they record, who
is on the bot and as what, what your agent answers there about the record, what colleagues asked you
with the replies that were drafted, the meetings of your calendar with what was prepared for them,
and whatever else the bot shows in answer to a button. Where a job has the
[autopilot](autopilot.md) switched on, these are also the tasks that your agent works and what it
says of them. All of it goes to the people whom the owner and the admins of the bot let in, each by
their role, and to nobody else. The tasks, the replies and the autopilot go to the owner and the
admins alone. Telegram also learns the network address of your server.

JobOS sends what somebody asked for by a button, and the kinds of message that are switched on under
Settings in the bot. A deletion in JobOS takes the words out of the messages that wait to be sent,
and does not reach what is in a chat already. That stays until somebody deletes it there.

## What JobOS asks GitHub

JobOS does not look for a newer version of itself until you have agreed to it. `jobos setup` asks
you at its end, and `jobos update` does if you have not answered yet. After a yes, the server or
the recorder of the computer asks GitHub, where JobOS is published, for the newest commit of
JobOS. It does that once a day at most, over an encrypted connection, and this is the whole
request:

```
GET /repos/jobos-tech/jobos/commits?sha=main&per_page=1 HTTP/1.1
Host: api.github.com
Accept-Encoding: identity
User-Agent: jobos
Accept: application/vnd.github+json
```

Every JobOS sends the same five lines. They name neither you nor the computer, its system, the
installed version or a job. GitHub learns what every site learns that is asked for something, which
is the network address that the request comes from and the time, and that a program named `jobos`
asks. Your computer compares the answer with the JobOS that is installed there, and tells nobody
what came of it.

A new Windows does not know the authority behind GitHub's certificate yet. JobOS then first has
`curl`, a program of Windows, ask `api.github.com` for nothing but the head of its first page, and
Windows fetches that authority from Microsoft. GitHub learns no more from it than that `curl` asks.
JobOS does the same before it speaks to Telegram, if you connect a bot, and to a server of yours at
an `https://` address.

Where a proxy is set for such an address, the request goes through it, encrypted like without one.
The proxy is told that the connection is for `api.github.com`, and the name and the password for
the proxy itself where its address has them. GitHub is sent the same five lines. Where the proxy is
one that JobOS cannot use, nothing is sent ([Being told of a newer
JobOS](update.md#being-told-of-a-newer-jobos)).

`jobos update --look off` ends this, and `jobos update --look` says whether JobOS looks and when it
last did ([Being told of a newer JobOS](update.md#being-told-of-a-newer-jobos)). The install line
and `jobos update` fetch JobOS from GitHub as well, each time that you run one of them. On a Mac
without Homebrew, `jobos setup` fetches Homebrew's installer from GitHub with `curl`, once you have
told it to run the line that installs Homebrew. On a Windows without `winget` it fetches ffmpeg from
GitHub, once you have said yes or have started it with `--yes`.
