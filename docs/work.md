# What a day went to

[All pages of the guide](README.md)

This page is for whoever has to say what their recorded time went to, in a time sheet or to
themselves, and for whoever wants to go on where they stopped. After it you can list the hours of a
day and of a week, give time a name and put one right, and tell what is counted from what is not.

- [Giving time a name](#giving-time-a-name)
- [Having your agent name it](#having-your-agent-name-it)
- [A week, and a table for a spreadsheet](#a-week-and-a-table-for-a-spreadsheet)
- [Where you stopped](#where-you-stopped)
- [What is counted](#what-is-counted)
- [Where the names are kept](#where-the-names-are-kept)

```
jobos server work acme --day 2026-03-10
```

lists the recorded time of a job on a day, by the clock of the job, and without `--day` that of
today. While nothing of the day has a name, it is a list of stretches:

```
Tuesday 2026-03-10, acme: 6 h 19 min without a name.

  09:02 to 10:09 (59 min)  booking-rules.md, Editor, 29 min
  10:09 to 10:25           Pull request 118: Exception for damaged goods, Browser, 8 min
  10:25 to 11:00           a meeting: Weekly planning
  11:00 to 11:40           booking-rules.md, Editor, 20 min
  12:25 to 13:20           north-shelves.csv, Table, 37 min
  13:20 to 13:45           Photographs of the shelves, Files, 13 min
  13:45 to 13:54           Mail - user@example.com, Mail, 9 min
  14:10 to 15:05           booking-rules.md, Editor, 20 min
  15:05 to 15:48           user@testserver: ~, Terminal, 22 min
  15:48 to 16:12           nightly-import.log, Terminal, 12 min
  16:12 to 16:30           Re: Delivery note of Tuesday, Mail, 6 min

Nobody has named this day yet.
Not counted: 13:54 to 14:10, nothing changed on the screen
Not recorded: 09:48 to 09:56, 11:40 to 12:25
Times are acme's clock, Region/City.
```

JobOS cuts a day by itself, from the recordings: where a meeting begins or ends, where nothing is
counted for fifteen minutes or more, and where the words become others that stand on the screen and
in the titles of your windows. Behind a stretch stands the window that was in front the longest,
with its application and for how long it was there, or the title of the record of a meeting. JobOS's
own page stands there only where no other window was in front for half a minute. The length in
parentheses is what counts of a stretch, where that is less than lies between its two times. Two
things that you do in one program can have nearly the same words, and JobOS takes them for one
stretch then. The cut is only a proposal: you can name any time of the day.

JobOS notes which window is in front on a Mac, on Windows, on Linux with X11 and, with its
extension, on GNOME with Wayland ([What is noted of the
windows](leave-out.md#what-is-noted-of-the-windows)). Where it has not noted that, a stretch has the
title that stood on the screen for the longest time, and where it has noted less than half of a
stretch it can have that too. Where the words on the screens are not read either, it has none. On
GNOME the extension counts from the login after JobOS was set up. So the first hours are named by
what stood on the screen, and the day says so once.

The [view Work](page.md#work) of the server's page shows the same list and changes the same names,
and each time in it opens the recording.

## Giving time a name

A name belongs to a *piece of work*. That is something you work on, over as many days as it takes.
It has a number and a title, and for each day its time and a sentence on what was done.

```
jobos server piece put acme 09:02 10:09 --day 2026-03-10 --title "Booking rules for returns"
jobos server piece put acme 10:09 10:25 --day 2026-03-10 --piece 14
jobos server piece set acme 14 --day 2026-03-10 --sentence "Wrote the exception for damaged goods."
```

The first line begins a piece of work and prints its number, here 14. The second puts more time
into it, and the third says what was done on that day. Without `--day` each of them is about today.
Type the two times of a stretch as the list has them: what does not count within it stays out. Any
other two times mean all that was recorded between them, and are refused where something was not. A
day that has its names is listed like this:

```
Tuesday 2026-03-10, acme: 6 h 10 min of work in 5 pieces.

  14  Booking rules for returns         2 h 50 min   goes on from Monday 2026-03-09
      09:02 to 10:25 (1 h 15 min), 11:00 to 11:40, 14:10 to 15:05
      Wrote the exception for damaged goods into the rules and sent it to be reviewed.
  16  Count of the north shelves        1 h 20 min   new
      12:25 to 13:45
      Entered the count into the ledger and sorted the photographs; two shelves are still open.
  19  Update of the test server         1 h 07 min   new
      15:05 to 16:12
      Moved the test server to the new release; the nightly import still fails on one table.
  11  Weekly planning                       35 min   goes on from Tuesday 2026-03-03
      10:25 to 11:00
      Agreed on who counts which shelves this week.
   9  Mail and small requests               18 min   goes on from Monday 2026-03-09
      16:12 to 16:30
      Answered three requests about delivery notes.

Without a name: 9 min
      13:45 to 13:54  Mail - user@example.com, Mail, 9 min
Not counted: 13:54 to 14:10, nothing changed on the screen
Not recorded: 09:48 to 09:56, 11:40 to 12:25
Times are acme's clock, Region/City.
```

A piece of work is `new` on the day on which it has its first time. Otherwise the line names the
last day before this one on which you worked on it. What has no name stands below, and what is not
counted, with the reason.

These put something right:

- `jobos server piece set acme 14 --title "Rules for returns"` gives a piece another title.
- `jobos server piece set acme 7 --no-work` says that a piece is no work, such as your private mail.
  It is listed by itself then, and in no sum of work. `--work` takes that back.
- `jobos server piece join acme 17 16` has piece 17 count to piece 16, on every day. `jobos server
  piece part acme 17` takes the two apart again.
- `jobos server piece put acme 13:45 13:54 --piece 9` takes time out of the piece that has it and
  puts it into another one. With `--out` in the place of `--piece 9` it is in no piece and in no
  sum, and with `--again` it has no name again.

A piece whose last minute is put elsewhere is gone, with its title and its sentences. The list that
you go by can be older than a name that was given since. So `piece put` also says what other pieces
lost, as in `It took 20 min out of "Call with the doctor", of which nothing is left.` Of a piece
whose own stretch you typed it says that only where the piece is gone. `jobos server changes` lists
what was changed, with the number of the piece and never with a title.

## Having your agent name it

Where the job has an agent with the tools of JobOS ([Giving an agent the recordings](agents.md)),
you can ask it in a chat what you have done today. One tool gives it the stretches without a name,
with your windows and what stood on the screens, and the pieces that are there. With another it
gives the stretches to pieces of work, and gets the list above for its answer. The numbers in that
list are JobOS's: an agent says of a stretch when it begins and what it was, and JobOS counts how
long it took. The agent is told to hand the lengths and times on as they stand there. That is an
instruction to the model and no more, and the list of `jobos server work` is the one to go by.

You can also ask it to put something right: to give a stretch to another piece or to none, to give a
piece another title, to join two pieces, or to say that one is no work. It can change what an agent
has named and nothing that you have named without one: JobOS refuses that, and tells the agent that
you can do it yourself, with `jobos server piece` or on the page. It also refuses an agent the last
time of a day of which your own sentence tells, and the last time of a piece to which you gave the
title, because your words would go with that time.

```
jobos server job set acme --name-work on
```

has the daily pass give each day its names, where the agent has one ([The daily
pass](agents.md#the-daily-pass)). This is off until you turn it on. The pass names only time that
has no name yet, also what a chat did not name. It goes back to one earlier day of the last week
that still has something to name, because work goes on after a pass and a computer can deliver late.
What it cannot tell it leaves out, and it is not shown that time again. The list then says `the
daily pass did not say what this was`, and you can still name it, or have it named in a chat. The
message at the end of a pass is to begin with the list of the day. No other scheduled job of the
agent can name anything.

For all of this the words that stood on your screens and the titles of your windows go to the
agent's AI provider ([What leaves the computer, and what does
not](privacy.md#what-leaves-the-computer-and-what-does-not)). Of time whose words are not read the
agent has the titles alone, and can name it by them. Where there are none either it learns only when
it was, and it is told to say so. Of time in which something was left out of the recording it learns
that, and not what was open. No model has named a day through these tools yet: they have run with an
invented day in the tests alone.

## A week, and a table for a spreadsheet

```
jobos server work acme --week 2026-03-13
```

prints the hours of the week in which that day lies, from Monday on, and without a day those of this
week:

```
                                     Mon 9  Tue 10  Wed 11  Thu 12  Fri 13    Sum
  14  Booking rules for returns       1:40    2:50    0:35       -    2:05   7:10
  16  Count of the north shelves         -    1:20    2:25    1:00       -   4:45
  12  Stock report for February       3:05       -    1:05       -       -   4:10
  19  Update of the test server          -    1:07    0:48       -    1:30   3:25
  21  Training for the new handsets      -       -       -    2:35       -   2:35
   9  Mail and small requests         0:42    0:18    0:31    0:26    0:22   2:19
  22  Delivery notes, no number          -       -       -    1:35       -   1:35
  11  Weekly planning                    -    0:35       -       -       -   0:35
      Work                            5:27    6:10    5:24    5:36    3:57  26:34
      No work                         0:12       -    0:15       -       -   0:27
      Without a name                  0:14    0:09    0:22       -    0:06   0:51
Times are acme's clock, Region/City.
```

A Saturday or a Sunday has a column where it has time. `--from 2026-03-02 --to 2026-03-13` prints
other days, 31 at the most. More than seven days are added up by weeks.

With `--csv` a day, a week or other days are printed as a table, with a line for each piece of work
and day. `jobos server work acme --week --csv` with `> week.csv` behind it makes a file that a
spreadsheet opens:

```
day,piece,title,minutes,hours
2026-03-10,14,Booking rules for returns,170,2.83
```

The minutes are exact, and nothing is rounded to quarters of an hour. What is no work, what has no
name and what you took out of every piece is not in the table. The command says beside it how much
that is. A title that begins with `=`, `+`, `-` or `@` gets a `'` in front of it, so that no
spreadsheet takes it for a formula.

## Where you stopped

```
jobos server work acme --piece "booking rules"
```

finds a piece of work by words of its title, by words of its sentences where no title has them, or
by its number:

```
14  Booking rules for returns: 7 h 10 min on 4 days.

You stopped on Friday 2026-03-13 at 16:48, after 1 h 05 min:
      Took in the two remarks of the review; the paragraph on partial returns is still open.
      On the screen then: booking-rules.md, Editor, 48 min
      The picture of that moment: jobos server frame acme --at 2026-03-13T16:47

  Friday 2026-03-13      2 h 05 min   09:10 to 10:10, 15:43 to 16:48
      Took in the two remarks of the review; the paragraph on partial returns is still open.
  Wednesday 2026-03-11       35 min   16:20 to 16:55
      Answered the questions of the review.
  Tuesday 2026-03-10     2 h 50 min   09:02 to 10:25 (1 h 15 min), 11:00 to 11:40, 14:10 to 15:05
      Wrote the exception for damaged goods into the rules and sent it to be reviewed.
  Monday 2026-03-09      1 h 40 min   13:20 to 15:00
      Collected how returns are booked today and where the rules are silent.
Times are acme's clock, Region/City.
```

`jobos server frame` saves the picture of that moment. Where several pieces have the words, the
command lists them with their numbers.

## What is counted

- **What was recorded, in whole minutes.** A minute counts where half of it or more was recorded,
  and it counts once, however many computers recorded it. Hours without a recording cannot be added.
- **Not the time in which nobody touched the computer.** Where for ten minutes or more no key was
  pressed and the mouse was not used, outside of a meeting, the time is not counted, whatever went
  on on the screen. So a lunch break is left out, also where a chat went on meanwhile. If you used
  another computer then that is recorded, the time counts by that one. A film or a talk that you
  only watch for so long is left out as well, from its beginning. If that was work, put the time
  into its piece of work. It counts from then on, because you say so. The recorder notes such times
  on a Mac, on Windows, on Linux with X11 and, with the
  [extension](leave-out.md#gnome-with-wayland), on GNOME with Wayland. Where it does not, and for
  what was recorded before it did, the next rule stands alone.
- **Not what stood still.** Where for ten minutes or more nothing happened on the screen and no
  other window came to the front, outside of a meeting, the time is not counted. JobOS cannot tell
  whether you were reading. Something happened where more than a fifth of the lines on the screen
  became others, or where a line came that had not stood at its place for an hour. A place at which
  another line comes all the time, such as an advertisement, is left aside, because it changes
  without you. Digits that change count while the recorder notes that somebody uses the computer,
  and only then, because a clock would never stand still. JobOS sees nothing of a drawing without
  text. So time in which you drew, or wrote for long in one and the same field, can stand among what
  is not counted, and without those notes also time in which you filled numbers into a table. If you
  worked then, put that time into its piece of work in the same way.
- **What you leave out of the recording, as time.** While the recording leaves something out, such
  as your password manager ([What is left out of the recording](leave-out.md)), the time counts.
  Where that was so for half of a stretch or more, the list says of it that `something that is not
  recorded could be seen`. Of a stretch with less of it, the list names the window as ever. Nobody
  can say whether you sat there. On Windows and on Linux it is so for as long as the picture is
  gray, whatever you do beside that window. A password manager that stays open while you are away
  counts as time as well, unless the recorder noted that nobody touched the computer.
- **A meeting from its beginning to its end.** They are those of its call, or of its first and last
  word where the computer told of no call. Where neither is known, the list says `about`.
- **Time that is not read, as a whole.** Whoever reads a long page changes no window, and only the
  words on the screen can show that something moved. Where they are not read, all of the recorded
  time counts but that in which nobody touched the computer. The list names the stretches in which
  no other window came for ten minutes or more: nobody can say whether something happened there.
  Without a recognizer ([What reads the words](setup.md#what-reads-the-words)) that is so for every
  day, and the day is cut by the meetings and the titles of the windows. Where JobOS cannot see the
  windows, as on Linux with Wayland without [GNOME's extension](leave-out.md#gnome-with-wayland),
  there are the recordings and the meetings alone then, and no stretch has a title but the meetings.

A length says how long something stood on your screen. It says nothing about how well or how hard
you worked.

## Where the names are kept

The pieces of work lie in the server's records, the file `server.db` under `data`. They stay when
the pictures and the words are deleted for their age, and a deletion takes the hours of the
recordings that it removes ([Deleting a stretch](privacy.md#deleting-a-stretch)). The stretches
without a name are kept nowhere. They are cut anew each time that somebody asks for them, so the
list of today can have other stretches once more of its words are read.

The commands work on the records themselves, beside a server that runs and without one. `jobos
server work` takes `--json` and prints the same for a program. The rules by which a day is cut stand
in [How a day is cut](../ARCHITECTURE.md#how-a-day-is-cut).
