# The words on the screens

[All pages of the guide](README.md)

This page is for whoever wants to find again what stood on a screen. After it you can have the
server read the words on the recorded screens, search them, and keep a job or a computer out of the
reading. It also says where these words are kept, for how long, and what is left out of them. Its
last part is about the applications that were in front, which needs no recognizer.

- [How the words are read](#how-the-words-are-read)
- [The recognizer and its settings](#the-recognizer-and-its-settings)
- [When it reads, and what it can miss](#when-it-reads-and-what-it-can-miss)
- [Where the words are kept](#where-the-words-are-kept)
- [What is left out of the words](#what-is-left-out-of-the-words)
- [Searching the words](#searching-the-words)
- [A recognizer of your own](#a-recognizer-of-your-own)
- [What was tried](#what-was-tried)
- [Which application was in front](#which-application-was-in-front)

## How the words are read

The server reads the words that stood on the recorded screens and keeps them, so that you can find
later when something was on a screen. It does so without being asked where the Python packages
`rapidocr` and `onnxruntime` are installed for the Python that runs JobOS: for every job and every
recorded computer, and also for what was recorded in the seven days before. JobOS does not bring
them: the setup asks for them, and `jobos words install screens` installs them later ([What reads
the words](setup.md#what-reads-the-words)). This in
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

While nobody is at the server's computer the first line says that the reading has one whole
processor, and what it has while somebody is.

## The recognizer and its settings

`rapidocr` is the recognizer that is used where the settings name none. Where it is missing, `jobos
server text` names the command that installs it. A server that runs looks every twenty seconds
whether it is there by now, and every ten minutes for one that is there and cannot be used.

With what they need, the two packages take about 400 MB on the disk, and they took up to 590 MB of
memory while they read, both measured on Debian 13. On a Mac it was up to 1.6 GB of memory. Not all
of them are built for Windows on ARM. On Linux a recording waits while there is too little free
memory for them, and `jobos server text` says how much is free ([How much memory it
takes](setup.md#how-much-memory-it-takes)). The models come in the package. JobOS holds them against
the package's own checksums first: where one is missing or damaged, nothing is read and none is
fetched, and `jobos server text acme` names the command that installs the package again.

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
| `share` | how many percent of one processor the reading is to take while somebody is at the computer, from 5 to 100; 25 without it. While nobody is there it has one whole processor |
| `back_days` | how many days back recordings are read, 1 or more; 7 without it |
| `keep_days` | for how many days the words are kept; without it, or with `0`, there is no such limit |
| `skip_jobs` | the short names of the jobs whose screens are not read, a list |
| `skip_computers` | the computers whose screens are not read, a list of names or of identifiers of pairings |

## When it reads, and what it can miss

The server reads one recording at a time, the newest first, in a process of its own at the lowest
priority. Of each it first reads five pictures at most, and the others once no recording waits for
that. After each picture it rests, so that the reading takes a quarter of one processor, or what
`share` says. That is an aim and no bound: while a picture is read, one processor is busy. So the
words can come some minutes after their recording, and later on a busy computer. A recording for
which an agent waits, because it is asked about the last minutes, goes before all others and is read
without the rests, which are taken afterward. What began longer ago than `back_days` says is not
read any more. Reading also needs room on the disk of the `state` directory, 0.2 gigabytes beside
those that `min_free_gb` keeps free, and waits while that is missing.

While nobody is at the server's computer it reads without the rests, with one whole processor, so
that a slow computer catches up over lunch and after work, for as long as it is on. Nobody is there
while the screen is locked or dark, and once no key and no mouse was touched for five minutes while
the computer plays nothing, neither a call nor a film. When somebody comes back, the picture that is
being read is finished, and the rests are taken again. The server knows this from a recorder that
runs beside it under the same account. Without one, and while the recorder is paused, it takes the
rests all the time. Where JobOS notes no windows, as on GNOME with Wayland without [JobOS's
extension](leave-out.md#gnome-with-wayland), it does not know of the keys either, and a locked or
dark screen alone counts.

On a laptop that runs on its battery the server reads until less than 30 percent is left. Then it
finishes the picture that it is at and begins no other recording, until the power is plugged in or
more than 30 percent is left again. `jobos server text acme` says so meanwhile. What an agent waits
for, because it is asked about the last minutes, is read all the same.

Not every moment is read. The server looks at one picture for every five seconds of a recording and
reads those that show something new, up to 20 of a recording. A screen that never stands still, as
in a film, it reads every thirty seconds. What stood there for some seconds only can be missing.
A few letters are too little to count as something new, and in a small font a short word is as well.
So of a screen on which nothing else changes the server reads the last picture, and finds a word as
you left it. Where a word stood there for ten seconds or longer and was then deleted, or changed into
another, it reads the last picture that had it too. One of fewer than six letters can still be
missing then. So can one that was taken out letter by letter: a picture from the middle of that has a
part of it, and no other picture is read.

## Where the words are kept

The words lie in the server's records, the file `server.db` under `data`: each line with its time
and its place on the screen. A backup or any other copy of that file holds them too. When
`keep_video_days` deletes the pictures, the words stay. They go when you delete the stretch in
which they were recorded ([Deleting a stretch](privacy.md#deleting-a-stretch)), when a computer delivers the
same recording again with other content, which is then read anew, and when they are older than
`keep_days`. While a recording is read, its pictures lie in the directory `screen-text` under
`state`, for your account alone. A server that is killed leaves them there until it is started
again.

## What is left out of the words

A key, a password or the number of a card can stand on a screen that is recorded. Where JobOS knows
one for what it is, it does not keep it among the words. A mark stands in its place, and the words
around it stay:

```
Copy it now, it is not shown again: [key left out]
DB_PASSWORD=[password left out]
```

You see the mark in Search, in Work beside time that has no name, and in the terminal, and your
agent reads it. A search for the words of a mark does not find it. The mark says what stood there:

| Mark | What stood there |
|---|---|
| `[key left out]` | a key of AWS, GitHub, GitLab, Slack, Stripe, OpenAI, Anthropic, Google, npm, PyPI or Hugging Face, which JobOS knows by its beginning; a line of a private key, where the first or the last line of that key is on the screen too, or three whole lines of it are; or what stood behind or below a name such as `api_key` or `secret` |
| `[token left out]` | a signed token, as web services use it for a sign-in; or what stood behind `token` or `Authorization: Bearer` |
| `[password left out]` | what stood behind `password`, `PW` or `Pass`, or behind the word for it in German, French, Spanish, Portuguese, Italian, Dutch, Polish or Turkish; what stood below such a name; the password in a command; or the one within the address of a page or a database |
| `[card number left out]` | the number of a card, where its check digit is right |
| `[account number left out]` | the number of a bank account (IBAN), where its check digits are right |
| `[variable left out]` | the value of a variable that you keep for the job, where its name ends in `PASSWORD`, `TOKEN`, `SECRET` or `KEY` ([The variables of a job](job.md#the-variables-of-a-job)) |

What stands behind a name counts where it has eight characters or more and is no placeholder. The
value of a variable has to have eight as well. It goes wherever it was read exactly as it is, so a
password that is an ordinary word takes this word out of every screen of the job. There is no
setting for any of this.

A key and a token also go where no colon says that one follows: behind the name with a blank between
the two, and below a line that ends with the name, such as `Client secret` or
`Personal access token`, with up to three other lines between the two. What stands there has to look
as if a program had made it: 16 characters or more, with capitals, small letters and digits that
take turns. The name of a file is none. Where the page shows dots or stars for the value, JobOS
looks for no other one below them.

People write a password in other ways than programs do. JobOS also finds one in a sentence, such as
`the password for the shop is ...`, `das Kennwort vom WLAN ist jetzt ...` or
`la clave del wifi es ...`, behind the name of its user, as in `login admin / ...`, below its name,
with up to five other lines between the two, and in a command, such as `mysql -p...`,
`sshpass -p ...` or `curl -u name:...`. What stands there has to look like a password: it has a
digit or a sign in it, or a capital letter behind a small one, and is no address, no name of a file
and no version. `clave`, `parola`, `hasło` and `şifre` mean other things as well, as in
`la clave del éxito es LinkedIn`. Behind one of them in a sentence a password needs a digit or a
sign. As the label of a field, as in `Clave: ...`, the word counts like the others. A password of
ordinary words is found only behind the name and a colon, as in `password: sunshine`, where nothing
else stands in that line, or in the line below.

The title of a window is treated in the same way, where a computer keeps a log of its windows.

Do not rely on it. These stay among the words:

- A password without its name, as in a table, one that stands in front of its name, and one behind a
  name in another language than these. JobOS takes it for a word like any other, unless you keep it
  for the job.
- A password of ordinary words in a sentence, in a command or behind the word for it in another
  language than English, also with hyphens between them: `the password is sunshine` looks like
  `the password is required`.
- A password in a command of a program that JobOS does not know. To most programs `-p` is a port or
  a directory.
- A key of another maker without its name, and one of small letters and digits alone where no colon
  or `=` stands between the two. That one looks like the identifier of a commit.
- What the recognizer misread too badly. For a trial 36 pictures of an editor, a terminal and a web
  page were made, with about 1,900 keys, passwords and numbers that could be read. With `rapidocr` 7
  of them stayed, in part or whole, and with Tesseract one in seven. In 45 more, of forms, chats,
  terminals and editors with about 750 passwords as people write them, 9 stayed with `rapidocr` and
  one in eighteen with Tesseract.

**The picture still shows it,** in the recording and to an agent that looks at that moment. The
agent's tools tell it not to look for it there, which is a request and no lock. Pause the recording
before you open such a thing, with `jobos client pause`, or have JobOS leave the application out
([What is left out of the recording](leave-out.md)). Where it was recorded all the same, delete that
stretch ([Deleting a stretch](privacy.md#deleting-a-stretch)). No agent is given a picture while you
[keep the pictures from your agents](agents.md#keeping-the-pictures-from-your-agents).

Now and then JobOS takes something for a key or a password that is none. The mark shows where that
was, and the picture shows what it was. A certificate and a picture that stand there as text lose
their lines, because those of a private key look the same.

The words that the server has already are gone over again when there is more to leave out: after an
update that brings it, and each time that you add such a variable or change its value. The newest
come first, in small steps between two recordings. The words that one computer gathers in a year of
working days take a little more than half an hour, and longer while recordings wait to be read.
When you remove a variable, or give it a value that is too short, the words that were left out for
it do not come back, because JobOS does not have them any more. A copy of the records that was made
before still has them.

## Searching the words

The [view Search](page.md#search) of the server's page finds the words and shows a picture of each
place. In a terminal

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
all the words stand there, so a line that was typed over ten minutes is one place. Where another
window comes to the front and does not show every line with your words that the one before it
showed, each of the two is a place. A place is given with its time, its computer, the title of the
window that stood there last, and up to three lines of that screen that hold one of the words, those
with the most of them first.

The server's page is recorded like every window, and the words that you look for on it stand in its
field. So the places at which a browser showed this page come behind all others, with the word
`(itself)` at the end of the line. The server knows them by the log of the windows and by the title
of the page, which has the name of one of its jobs. Without such a log they stand among the others.

Under the places the answer says how far the screens are read: a word that is not found can also be
one that was not read. The command that it prints saves the first of these screens as a picture.
With a fraction of a second, also with `.000`, `jobos server frame --at` gives the picture that was
read at that moment.

What was said is found in the transcripts ([Meetings and
transcripts](meetings.md#meetings-and-transcripts)), and the words are compared in the same way. All of them
have to have been said in one meeting, by either side, with a minute at the most from the end of a
turn that has one of them to the beginning of the next. A place is given with its time, its
computer, the identifier of its meeting and up to three of these turns. A meeting without a
transcript cannot be searched, so the answer says how many there are. One whose recordings are not
all made into words yet is searched as far as they are, and the answer says so: `Some words of 1
meeting are not there yet, and are searched once they are.` During a call, and for some minutes
after it, the answer says up to when the call is searched: `A meeting of acme may still be going on,
and is searched up to 14:50. Later words are searched once they are there.` `--screens` prints only
what stood on the screens, and `--said` only what was said.

An answer has up to twenty places of each kind, or as many as `--limit` says, up to 100. Where there
are older ones it names the `--next` that asks for them, behind the `--screens` or the `--said` that
it belongs to. `--last 2h`, `--day 2026-03-14`, or `--from` and `--to` narrow the search to a
stretch of time, and `--client` to one computer. `--app calc` narrows it to what stood on the
screens while an application with that in its name was in front.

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
first seen later. Each row is told once, where it was first seen. Where the computer records at that
moment, the last line says `(being recorded now: it shows here within about ten minutes)`. Beside
the windows the text tells the meetings and the times without a recording, those that were deleted
and those that were not read. The text has 12,000 characters at most. Of a longer stretch it says
less about each window and counts what it leaves out. The stretch, the computer and an application
are named as for the search.

Where the clock is put forward or back within the stretch, there are two texts of up to 12,000
characters each, one for each side of the change. The times in a text have no offset from UTC, so a
line above each says from when to when it goes, with the offset. A text with a time that comes twice
has that line as well.

Where a computer keeps a log of its windows ([Which application was in
front](#which-application-was-in-front)), the title in both answers is that of the window in front,
behind the name of its application, as in `LibreOffice Calc: north-shelves-count.ods`. The text then
begins with the applications that were in front and for how long. A place that the search finds has
`(left out)` in the place of the title where something was left out at that moment: what is not
recorded has no name in the log.

For a time without such a log the title is the topmost row of the screen, which is mostly that of a
window. A panel with a clock, which stands there whatever window is in front, is left out once the
window in front has changed a few times. Before that, as in the first minutes of a day, the panel
can stand in the place of the title. What stands at one height is one row, with ` | ` between its
parts, so two windows side by side are read across. `--app` finds nothing in such a time, and both
commands say then that nothing is noted of the windows. [The text of a
stretch](../ARCHITECTURE.md#the-text-of-a-stretch) has the rules.

The three commands read the records themselves, beside a server that runs and without one. With
`--json` they print what the server answers a program that has the owner token, at
`/v1/owner/jobs/acme/search?words=found%20stock`, `/v1/owner/jobs/acme/activity?start=...&end=...`
and `/v1/owner/jobs/acme/text` ([Asking for the words](../ARCHITECTURE.md#asking-for-the-words)). A
place has `client` and `moment` there, and `/v1/owner/jobs/acme/frame?client=...&at=...` gives its
picture when it is given the two as they stand. Each of its lines has a `box`: its left, its top,
its width and its height in a picture of the place's `size`. With `--said` beside `--json` the
search prints the answer of `/v1/owner/jobs/acme/said?words=found%20stock`. An agent has three tools
for the words, `jobos_activity`, `jobos_search` and `jobos_said`, in the Hermes plugin and through
`jobos mcp` ([Giving a Hermes agent the
recordings](agents.md#giving-a-hermes-agent-the-recordings)).

## A recognizer of your own

A Python package can add another recognizer. It names its engine in the entry-point group
`jobos.text_engines`, and `"screen_text": {"engine": "NAME"}` in `server.json` has the server use
it when it is started again. `jobos server text` then names it. JobOS loads only the engine that
the settings name. Its code runs with the server's rights and is given the pictures of your
screens, so what becomes of them there is up to that package.
[`examples/jobos-text-engine-fixed`](../examples/jobos-text-engine-fixed) is a whole package to copy
from. It recognizes nothing: it gives the same four lines for every picture. The interface between
JobOS and an engine may change until JobOS has a first release.

A recording is read once. When the settings name another recognizer, what is read already stays as
it is, and only what still waits is read with the new one. So do not try the example on the JobOS
that holds your recordings: its four lines would stay in the place of your words. Try it in a
second copy of JobOS, `jobos --home DIR` ([A second copy on one
account](privacy.md#a-second-copy-on-one-account)).

## What was tried

With `rapidocr` the reading was tried on Windows 11, macOS 27, Ubuntu 26.04 and Debian 13 with Xfce,
each in a virtual machine: a search led to a word at the second at which it had stood on the screen,
and found nothing of a time that had been deleted. On macOS and on Debian all words of an
eleven-hour night, with one page over the whole screen, were read by its end. Tesseract 5.5.0 was
tried on Debian 13 alone, with pages of text that ffmpeg had made. Not tried yet: a whole day of
somebody's real work, and a laptop on its battery. [The words on the
screens](../ARCHITECTURE.md#the-words-on-the-screens) in ARCHITECTURE.md says how the reading is
built.

## Which application was in front

While the screen is recorded, JobOS also notes which window is in front ([What is noted of the
windows](leave-out.md#what-is-noted-of-the-windows)). That needs no recognizer.

```
jobos server front acme --day 2026-03-14
```

says for how long each application was in front on that day, and how often it came there:

```
laptop, 2026-03-14:
  LibreOffice Calc  1 h 25 min  in front 2 times
  Mail                  15 min  once
  Text Editor             20 s  once
  left out                30 s  once
```

`left out` is time in which something was open that is not recorded. `--app calc` lists the windows
of the applications with that in their name, each with its time and its title. Without a day the
command is about today, and `--last`, `--from`, `--to` and `--client` narrow it as they do the
search. On the server's page the same applications stand in a row under the bar of the computer, and
the [view Search](page.md#search) offers them in the field Application.

On GNOME with Wayland the windows are noted once [JobOS's
extension](leave-out.md#gnome-with-wayland) runs. JobOS does not ask the other desktops with Wayland
for their windows, so nothing is noted there. Of what was recorded before JobOS kept this log
nothing is noted either, and the command says for which times that is so.
