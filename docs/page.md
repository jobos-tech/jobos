# Looking at a day

[All pages of the guide](README.md)

This page is for whoever wants to see what was recorded. After it you can open the server's page in
a browser, find a moment of a day, play the recording from there and save a part of it as a video.
You can also sign a browser in that changes nothing, before you show your screen to others.

```
jobos server page --open
```

opens the server's page in a browser on the same computer, and so does **Open the page of today** in
the [menu of JobOS's icon](icon.md#the-menu). Where no browser takes it, the command says
so. `jobos server page` alone prints an address, which you open yourself.

- [The views](#the-views)
- [Choosing a day](#choosing-a-day)
- [The bars](#the-bars)
- [The picture, the sound and the transcript](#the-picture-the-sound-and-the-transcript)
- [A stretch of a day](#a-stretch-of-a-day)
- [A video file of a stretch](#a-video-file-of-a-stretch)
- [The keys](#the-keys)
- [Work](#work)
- [Search](#search)
- [Ask](#ask)
- [Tasks](#tasks)
- [Memory](#memory)
- [Settings](#settings)
- [Computers](#computers)
- [Signing a browser in](#signing-a-browser-in)
- [Before you show your screen to others](#before-you-show-your-screen-to-others)
- [What was changed, and by which way](#what-was-changed-and-by-which-way)
- [From another computer](#from-another-computer)
- [What was tried](#what-was-tried)
- [Saving a stretch with a command](#saving-a-stretch-with-a-command)

## The views

The page shows one job in several views, and a link under its head leads to each:

- [**Timeline**](#choosing-a-day) shows the last twelve hours or one day: a bar for each computer,
  on which you see what was recorded, where the computer played sound and which meetings there were,
  the screen at any moment, the recording played from there with its sound, and the transcript of a
  meeting beside the player ([Meetings and transcripts](meetings.md#meetings-and-transcripts)), with
  the record that your agent wrote of it.
- [**Work**](#work) says what a day went to, and for how long, with your agent's record of the day.
- [**Search**](#search) finds when words stood on a screen or were said in a meeting.
- [**Ask**](#ask) has a field for a question to your agent, and the answer stands under it.
- [**Tasks**](#tasks) shows what awaits your answer, with the replies that your agent wrote.
- **Autopilot,** which is there where you have switched that on, shows what your agent works and
  what it asks ([The autopilot](autopilot.md#what-you-see-of-it)).
- [**Memory**](#memory) lists what was decided, promised and left open in the job.
- **Environment variables** lists the variables of the job, shows a value when you ask for it, and
  lets you change them ([The variables of a job](job.md#the-variables-of-a-job)).
- **AI usage** shows what the models of the job's agent took, for each day or hour ([What the
  agent's models took](agents.md#what-the-agents-models-took)).
- **Read by agents** lists what the agents of the job were given, and when ([What your agents have
  read](agents.md#what-your-agents-have-read)).
- [**Computers**](#computers) says what each computer does now.
- **Telegram** connects a bot of your own to the job, and has the people who may use it ([A bot in
  Telegram](telegram.md)).
- [**Settings**](#settings) shows what you have set for the job and lets you change it.

## Choosing a day

The page opens on the last twelve hours, so the call of an evening is still there after midnight. It
shows their newest picture at once, from the computer that recorded last, and a day that you choose
opens with the newest picture of that day. Nothing plays by itself. The first hour of a day has its
date under it. From there the left arrow leads to yesterday and the right one to today. The field
between them leads to any day, and the button Last 12 hours leads back. While the last hours or the
present day are shown and the tab is in front, the page asks for them again once a minute, and for
the transcript that it shows. A recording comes to the server when its file is closed, every five
minutes, so what is recorded now shows within about ten minutes. The end of a call comes sooner:
when the others have been silent for 45 seconds, the recorder closes the file of the sound and sends
it, so the server has the last words of a call within a minute of that silence's beginning. Where
nothing was recorded in the last twelve hours, the page names the day of the job's newest recording,
with a link to it.

What you [delete](privacy.md#deleting-a-stretch) is gone from an open page within a minute while its
tab is in front, also on a day that is over: the meetings with their words, the picture of the
chosen moment, those of a stretch, and a recording that plays. In the place of a picture stands why
there is none, with Play from here gray under it until you choose another moment, and a stretch of
which nothing is left is taken back. What is left stays as it is.

The address in the browser names the job, the view, the day, the moment and the task that is open.
You can keep it and open it again in a tab that is signed in, and the browser's Back button leads to
the view before. An address without a day shows the last twelve hours, or the day of its moment
where that lies before them. The moment with which the page opens is not in the address until you
choose it or play from it, so a tab that you load anew the next morning shows the last hours of that
morning. When you choose another job, the page stays on the last hours or on the day that you looked
at. The page is in English. It is marked as one that is not to be translated, and Chrome and Edge do
not offer it: they send the text of a page to Google or Microsoft for that ([What leaves the
computer, and what does not](privacy.md#what-leaves-the-computer-and-what-does-not)).

Every time on the page is by the clock of the job ([What you set for a
job](job.md#what-you-set-for-a-job)), and so are the day and the hours under the bars. A line under
the title says so: `Times are acme's clock (UTC).` Where the job has no time zone, the page goes by
the clock of the computer on which your browser runs. The line says that instead and, unless the
sign-in only reads, has a link to where you set one. When a command sets a time zone while the page
is open, the page goes by it within a minute, or once you have stopped typing. The page writes a day
in the language of your browser, and a time by 24 hours, as in `21:20`, which is how your agent and
the commands write it. The two fields for a stretch are the browser's own and can show the same time
as `09:20 PM`.

## The bars

On a bar, a low block is where the computer was recorded, and a high one is where it played sound:
somebody spoke in a call, or a video played. The server judges each recording of five minutes as a
whole, by how much sound the computer played in it. So it cannot tell a voice from a video, a high
block can begin or end some minutes beside the voice, and what the microphone alone heard makes no
block high. It takes for silence what the recordings of a computer hold most often. As long as a
computer has recorded hardly anything but sound, as on its first morning, a call can therefore show
as quiet. A mark above is a meeting. The line under the bars says what is under the pointer. Without
a pointer it says how to choose a moment, and once you have chosen one, what that moment is, such as
`10:17, somebody spoke or a video played, meeting 10:10 to 11:05`. After a key it tells of the
chosen moment until the pointer moves again. It says `quiet` only where the sound was measured, and
has other words for sound that is not measured and for a picture without sound.

On a Mac, on Windows, on Linux with X11 and, with [its extension](leave-out.md#gnome-with-wayland),
on GNOME with Wayland JobOS also notes which window is in front while the screen is recorded ([What
is noted of the windows](leave-out.md#what-is-noted-of-the-windows)), and the page shows to which
applications these windows belong. A row under the bar of such a computer shows the day in parts. A
part has the name of the application that was in front for most of it, as far as there is room for
the name, and a mark at its foot is a shorter look into another application. Where several alternate
and none of them was in front for half of the time, the part has the names of several or none. Its
shade of gray only tells it from the parts beside it. A hatched part is a time that was left out, in
which something was open that is not recorded. Where the row is empty, nobody noted anything.

While the pointer is on the row, the line under the bars says which window was in front there and
from when to when, with the title of the window. A click chooses the moment under the pointer. On
the row an arrow key leads to the next window or the one before, with Shift to the tenth from there,
and Home and End lead to the first and the last one. A moment is chosen by the second, so the keys
pass over a window that was in front for less than one and holds no full second. When the log could
not be read, a sentence under the bars says so, and all else on the page works without it.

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

## The picture, the sound and the transcript

Above the player stands which computer and which moment you see. In a window that is wide and not
high, as most are, it stands under the player beside the button, so that the picture is as large as
the window lets it be. Where the server knows which window was in front of the computer then, its
application and its title follow, as in `Firefox: Mail - user@example.com`. For a moment that was
left out it says `Something was open here that is not recorded.`

To read small text, click the picture: it is shown in its own size then, in a frame that scrolls,
with the point that you clicked where it was, and another click, Escape or another moment shows the
whole picture again.

Beside the player stands the transcript of the meeting that holds the chosen moment. Its list goes
to what was said at that moment, and on with the recording while it plays. Where you have scrolled
it away from the words that are spoken, it stays, until you choose another moment or have these
words in sight again. A click on a line of it plays the recording from there.

Where your agent has written [the record of a meeting](agents.md#the-record-of-each-meeting), its
title stands in the list of the meetings and over the transcript, and the record itself between that
title and the words. A line says that your agent wrote it and when, and goes on with `More of the
meeting's words have come since.` where the transcript has grown after that. Of a long record you
see the first lines, and all of it when you press "Show all". Near its top your agent lists what is
to be done, and you see that list whole as long as it has no more than fourteen lines. The text of a
record is shown as an answer under [Ask](#ask) is, and a heading in it as a line in bold. A moment
leads to its place on the timeline where your agent wrote it as it does in an answer there, and an
address leads nowhere. Of a meeting that is over and has no record, a line says how you come to one,
or that you removed it. Where the last run for a record failed, it says when and why, and when the
next try comes. The record takes the line's place within a minute once it is written. The page
changes no record. When you remove one with `jobos server note remove` ([Notes](notes.md)), or it
goes with a recording that you delete, it is gone from an open page within a minute.

Open the page during a call or right after it, and the transcript shows what was said last. A
meeting that may still be going on has `so far` behind its times, and the last line of its
transcript says up to when its words go. Of one that is over while some of its words are still
missing, the list and a line over the transcript say up to when they are there, as in `words up to
14:50 for now`, and what the others wait for where that is more than their turn. More of them come
by themselves while the page is open, and what you read or have marked meanwhile stays where it is.

In recordings that an earlier JobOS made, strong colors can differ from those on the screen, and
they stay so.

On a recorded computer the sound that the page plays is recorded like any other sound, so about a
minute of it is listed as a meeting. Turn the player's sound off where you do not want that.

## A stretch of a day

Drag over a bar to choose a stretch of it, or click a meeting, which chooses the stretch from its
beginning to its end. The stretch of a meeting begins with its call, and Watch plays from there. You
can also type the two ends into the fields above the bars, by the clock of the job. A time that
comes twice, on a day on which that clock is put back, stands beside the field in both of its forms,
and you choose one. A stretch is one minute long at the least and 25 hours at the most. A click on
the bar still chooses a moment, and the stretch stays. Close takes it back, and so do another day
and another job. The address in the browser names the stretch too.

The panel This stretch under the bars says which computer it is of, from when to when it goes and
how long it is. Its buttons move the beginning and the end by a minute. It lists the meetings that
lie in the stretch or reach into it, and a click on one shows its transcript. Six pictures show the
stretch, one from the middle of each sixth of it, and a click on one shows that moment large. Where
there is no picture its place says why, such as `no recording` or `no longer kept`. It says `not
here yet` for the last ten minutes, because what was recorded then can still be on its way to the
server, and for an earlier moment where the server knows that the picture is still to come. A click
says then whether it is on its way or still on the computer that recorded it, because that one is
off. The link Search this stretch leads to the view Search, which then looks for your words in that
time and on that computer alone.

Where the server has a log of the windows, the panel ends with the applications that were in front
in the stretch: for how long, and how often each came there, the longest first and what was left out
at the end. A click on one opens the list of its windows with their titles, and a click on the time
of a window shows its first moment large.

Watch plays the recordings of the stretch one after the other, from its first moment to its last,
and the mark on the bar goes with them. A recording is five minutes long at the most, and at the end
of each the page waits until the server has made the next one ready. Where that takes longer than a
moment, the page says so beside the button, and beside Play from here as well. What was not
recorded, what has sound and no picture, and what was deleted is passed over, and a line under the
player says from when to when that was and why. To move within the stretch, click its bar or one of
the six pictures. A click beside the stretch ends the watching, and so does the button, which says
Stop meanwhile. The speed that you set in the browser's player stays for the recordings that follow.

## A video file of a stretch

Download makes a video file of the stretch, for you to keep or to give to somebody. The panel first
says what the file would hold: when it begins and ends, about how much room it takes, and each time
of the stretch that is not in it, with the reason, as where nothing was recorded or where there is
sound and no picture. A recorded picture can be cut only every few seconds, so the file can begin
some seconds before the stretch. Nothing is built before you press Build it, and Cancel takes the
question back. A file holds 20 seconds at the least and four hours at the most. Where the server can
build none of the stretch, the panel says why. Where the picture cannot be cut near the beginning,
it has buttons for the nearest moments at which it can be, and the stretch then begins at the one
that you press.

Under Downloads, at the end of the view, stand all files that were asked for, the newest first,
whichever day is shown. Each line says how the file stands: that it waits, how many of its pieces
are built, how much room it takes, why it failed, or that it was canceled. The server goes on
building when you look at something else or close the page. What is in it opens a list of the
moments that the file shows, up to its end, each behind its place in the file, and says what of the
stretch is missing and why. Where the picture changed its form within the stretch, as with another
size of the screen, there are several files.

Save has your browser save a file as it saves any other. A browser can keep a page from beginning
that. The line therefore offers for a minute to get the file by a link, which you click yourself.
The link is good once, and for a minute. Cancel takes back a file that is not ready. Delete asks
"Delete?" and deletes at a second press within three seconds. A download is a copy: it is kept until
you delete it, also when the recording is deleted for its age. When you delete a recording that it
was made from, it goes too. The line under the list says how much room the downloads of all jobs
take, with what is held for those that are still to be built, and how much they may take together.

A command does the same: [Saving a stretch with a command](#saving-a-stretch-with-a-command).

## The keys

Some keys need no bar with the focus. `j` chooses the next meeting and `k` the one before, and both
choose the last one where none is chosen. For a chosen stretch, `w` watches it or stops, `d` does
what Download does, `[` and `]` move its beginning by a minute, back and forth, `{` and `}` do the
same with its end, and Esc takes back the question about a file, or stops the watching, or else
takes the stretch back. While you type in a field, none of them does this. The line Keys under the
bars opens a table of the keys.

## Work

Work says what a day went to. Its first line has the hours, as in `6 h 10 min of work in 6 pieces`.
Below it stands each piece of work: its title, how long it took on this day, a sentence for what was
done, and the times at which it was worked on. Every time is a link that opens the Timeline with it
as the chosen stretch, so you can hold each length against the recording. What is in no piece stands
under that: time without a name, with the window that was in front the longest then, its application
and for how long it was there, and what you took out of a piece. Without a log of the windows it is
the title that stood on the screen for the longest time ([What a day went to](work.md)). Of time in
which something was left out of the recording the view says that and no more. Not counted is what
was not recorded, and time in which nobody touched the computer or nothing changed on the screen
([What is counted](work.md#what-is-counted)). A length says for how long the recordings show this
work. It says nothing about how well or how hard somebody worked.

Where your agent has written [the record of the day](agents.md#the-daily-pass), that stands over all
this with its title, as the record of a meeting stands over the words. A week and a month have none.
Until there is one for today, a line in its place says when it comes, or what keeps the daily pass
from running and the command that changes that. It says nothing where no pass is set, and once the
time of the pass is over.

While a day has no names yet, a line under its time without a name says who gives them: your agent
when you ask it, and its daily pass where the naming of each day's work is on under
[Settings](#settings). What is off, or keeps the pass from running, stands there too.

"Name it" beside a time opens a field that proposes the pieces of the last weeks. Choose one, or
give a new one a title of two to eight words. "Count it" does the same for time in which nothing
changed on the screen, such as a quarter of an hour in which you read. "Change" opens the title and
the sentence of a piece. There you can also take a single time out of it, join it to another piece,
and say that it was no work, which leaves it out of the sums on every day. A change is saved at
once. A line at the lower edge of the window says what was done, and its button Undo takes that back
until you change something else or go to another day. If another piece had got some of that time
since the view made its list, from another tab or by a command, the line says what that piece lost.
Undo does not give it back to that piece.

Week and Month show the hours as a table with a row for each piece and a column for each day. A
number leads to its day. Where the table is wider than the window and has today in it, it opens with
today beside the sums. "Copy the table" copies it for a spreadsheet, and "Copy with sentences" a
line for each day and piece, for a report. The server works these hours out when you ask for them,
which can take some seconds. A title leads to the piece of work itself: where it stopped, with the
picture of its last minute, then its days, the newest first, and what was joined to it.

## Search

Search has one field and two lists: the places at which your words stood on the recorded screens,
and those at which they were said in the meetings, the newest first. The key `/` leads to the field
from every view, unless you are typing in another one. The words are found as the command `jobos
server search` finds them ([Searching the words](screen-words.md#searching-the-words)). A place on a
screen has its times, its computer where the job has more than one, a small picture of that screen
with a frame around each line that was found, its title, and the lines with your words marked. One
that shows this page itself comes behind all others, with the word `itself` behind its title, where
the computer keeps a log of its windows: your words stand in the field that you typed them into. A
place in a meeting has up to three of its turns, with `me` and `them` as in the transcript, and of a
turn with more than 500 letters the part around the first of your words. A click on a place shows
its moment on the timeline, and the browser's Back button leads back to the place that you opened.
Under each list stands what could not be searched: how far the screens are read, how many meetings
have no transcript, and of how many some words are still to come. For a meeting that may still be
going on, the page says up to when it is searched. Where nothing is found and your words read like a
question, because they are three or more or end with a question mark, a line under the lists leads
on: the button Ask your agent puts them into the field of [Ask](#ask) and sends nothing, and where
no agent can be asked, the line names [Work](#work), which shows what was done on a day, and the
command that gives the job to an agent. The line does not wait for recordings that are still to be
read. While there are any, the page says that no screen that was read so far showed your words, and
looks for them again once a minute where more has been read: a place that is found then comes into
the list by itself, and the line goes.

You can search all that was recorded, one day, or the stretch of time that a link to this view
names. For a day and for a stretch the line What stood on the screens then opens the text that
`jobos server activity` prints, of 25 hours at the most. A line above it says from when to when it
goes and how far the clock is from UTC, and a button copies all of this, so that you can paste it
where you ask an assistant what you did.

Where a computer of the job keeps a log of its windows ([Which application was in
front](screen-words.md#which-application-was-in-front)), the field Application narrows the search to
what stood on the screens while one application was in front, and the text of a day or a stretch
with it. It offers the applications that the log has for the time you search. As with `--app` of the
command, one whose name has the chosen name in it is searched as well. A sentence under the list
says for which times nothing is noted of the windows. The meetings are searched only with Any
application.

The words that you search for are not in the address, because a browser keeps the addresses in its
history. The time and the application are. The words stay while you look at another view, and are
gone when you choose another job or load the page again.

## Ask

Ask has one field, for a question about the job such as `What was said about the pilot today?`.
Press Enter, and your own agent answers from what was recorded, with JobOS's tools and no others
([Asking on the server's page](agents.md#asking-on-the-servers-page)). The question stands under the
field, the newest one first, with what the agent has read so far and the button Stop, and then the
answer. One question is answered at a time, for five minutes at the most. The agent knows the
questions before it, so you can ask on. Where its model or its account gave no answer, the next
question can begin a new chat, in which it does not know the earlier ones. Before the first one some
stand there to press. In a chat of its own Hermes puts a file or a page into a question that names
it, as `@file:notes.txt` does. From here it puts in neither, because what you paste can be the words
of somebody else.

Of an answer the page shows paragraphs, lists, bold words and code. Everything else stands there as
text, also an address, which leads nowhere. One thing becomes a link: words that the agent has given
together with a day and a time, by the clock of the job. It leads to that moment on the timeline,
whatever the words say, and shows the day and the time when you point at it. The browser's Back
button leads back to the answer. The words stand there without a link where the moment is still to
come, and where they are a time themselves and not the one that the agent gave with them. The
questions and the answers are there again when you load the page anew, for a day at the longest and
until the server ends.

## Tasks

Tasks lists the messages of the job's chats under headings that say whose each of them is
([The list](tasks.md#the-list)), and its link says to how many a reply is ready. A click on a
message opens it in place, with what was said before it and after it, and with the button Open the
chat where the reader found the address of the chat. What you promised in a meeting stands there as
well ([What you promised in a meeting](tasks.md#what-you-promised-in-a-meeting)). Opened, it has a
link to that moment of the meeting, and its button Not mine says that it is not yours to do.

A reply that awaits you stands in the open task ([The reply](tasks.md#the-reply)), under what it
rests on. A click on one of these places leads to that moment on the timeline, with the screen and
the transcript, or to the message in the chat above. What belongs to no moment and to no day, such
as a fact, has no link. Change the reply in its field and press Copy, then paste it into the chat:
the page sends nothing. A word of the reply that stands in none of its sources is marked, and the
button names it, as in `Copy with "Thursday" unchecked`. While there is a gap in the reply, the
button leads to it and copies nothing. What you type is kept in this tab and nowhere else. It is
there when you open the task again, also where a newer reply has come meanwhile, and it is gone when
you load the page again. While you type, nothing in the view moves: a line under the field says that
something new has come, and it is shown when you leave the field.

Five buttons stand under an open task. No reply needed and Done close it. A click makes such a
button ask, as in "Done?", and a second click closes the task, if it comes within three seconds and
not within the first half second, so that a double click does not close one. I do it myself puts the
task under Yours, and what you write in its chat sets it aside like any other. I wait for somebody
asks for a name, and puts the task under You wait for until that person writes. The same as ... has
you choose another open task that is about the same thing, and makes one line of the two. It is
there where another task is open. Below them the page says which messages of that chat are for you,
and a click on one of three buttons changes that for the messages that come from then on.

Where your agent looks at the chats by itself, each message without a reply says why it has none,
and above the list stands how many looks of the day are used, or since when no agent asks for work
([Why there is no reply yet](tasks.md#why-there-is-no-reply-yet)). Draft a reply, at such a message,
has the agent look at it next. Under a reply stands a field for what should be different: Send back
gives your agent that word, and it writes another reply. The word does not go into the chat. As long
as no agent has looked by itself, none of this is on the page.

This was wrong, under a reply, asks like Done and notes that the reply says something wrong. Nothing
else changes with it. Forget this stands under a task that is closed. It says first what goes, and
Forget them then takes the words of its replies out of JobOS, with what they rested on. Nothing
changes in Teams.

Under the list the page counts [what JobOS set aside](tasks.md#what-is-set-aside-and-the-way-back),
with the reasons. Show lists it, and beside a message that you may have answered stands what you
wrote. Open again puts a task under Yours with one click, and there it stays until you end it.

The list is asked for again once a minute while the tab is in front. Where the last delivery of a
reader failed, the page says so with the reader's reason. Where nothing waits for you, it says when
the last message was read, and until the reader of a computer has delivered for that job, how to
switch one on. Below that stands when the page has looked last. Look again has it look at once.

## Memory

Memory lists the statements of the job, the newest first, under the days and the meetings or
documents that they are from. Each says in one sentence what was decided or promised, or what is
left open. "The quote" under it opens the words that it rests on: for a meeting with the side on
which they were heard, and for a document with the text around them. A statement that was written
down for a day has no quote. The time beside a statement from a meeting leads to that moment on the
timeline, with the screen and the transcript. JobOS has checked that the words stand in the source,
and nothing else. Whether the sentence follows from them, only a person can say. So one that an
agent wrote has the word Unread before it until you press Accept. Where several are unread, the
button beside a day, a meeting or a document accepts all of those below it.

Correct changes the text of a statement and whose it is, and accepts it with that. What it said
before stays under "The earlier wordings". Withdraw does not ask, because nothing is lost by it: the
statement stands there with the button Bring back until the list is loaded again, and the box "Also
withdrawn ones" lists it after that. While you type into the field Find words, the list goes by what
stands there, and at once after Enter. The words are looked for in the statements, in their quotes
and in the names of whose they are, and in the facts among the job's notes
([Notes](notes.md#notes-what-is-known-about-a-job)). What you type there is not in the address
either, and the server writes it into no log.

To take some of the statements into a chat, tick "For the chat" beside each of them, forty at the
most, and press Prepare for chat. The page shows the text that `jobos server statement chat` prints,
and a button that copies it. An unread statement is marked in it. Nothing is sent: you paste the
text where you want it.

## Settings

Settings has a field for each thing that can be set for the job, and under them the newest 20
changes of the job. The field of the time zone offers the names that your browser lists. While it is
empty, a button writes the browser's own zone into it. What you put into How you write goes to your
agent with each message that it drafts a reply to. Looks a day has its field there once an agent has
looked by itself. Nothing is changed before you press Save, or Enter in a field of one line, and
beside Save the page says while something is not saved yet. What you typed and did not save stays
while you look at another view, and is gone when you choose another job or load the page again.
Where the settings were changed since the page read them, by a command or in another tab, Save
changes nothing at first: the page shows what is set now, keeps what you typed, and saves it when
you press again.

## Computers

Computers has a block for each computer that is paired for the job. It says what the computer does
now, such as `It records.`, `Recording is paused there.` or `Its screen is locked, so nothing is
recorded.`, when it reported last, and how many recordings wait there to be sent. A computer reports
once a minute and the page asks once a minute, so a change shows after a minute or two. One that has
not reported for three minutes is off, asleep or offline, or JobOS does not run there. While the
last twelve hours are shown, a few words stand behind the name of a computer on its bar where it
does not record, such as `studio · paused now`. They are about now and do not say why an earlier
stretch was not recorded. Nothing can be changed in this view. It has commands to copy instead: one
that pauses the recording or lets it go on, to be typed on that computer, one that ends its pairing,
and one that pairs another computer. The last line of the view says when there is a newer JobOS
than the one on the server's computer, and has the command that brings it ([Being told of a newer
JobOS](update.md#being-told-of-a-newer-jobos)).

## Signing a browser in

The address that `jobos server page` prints signs one browser in, once, within two minutes. The
sign-in lasts twelve hours and ends when the server starts again; `jobos server page` then prints a
new address. After a restart of the computer a browser that opens its tabs again can ask for the
page before the server runs, and says then that it cannot connect. Choose **Open the page of today**
in the menu of JobOS's icon, or type `jobos server page --open`. Opened in a tab that shows the page
already, an address begins a clean page there, and one that was used before signs that tab out. The
page loads nothing from another computer, and the server shows it to a browser on its own computer
only.

Where a Hermes agent runs `jobos server page`, the address that it gets changes nothing, as with
`--read-only`: with the other one it could say yes to a step in your place. `jobos server page
--open` opens the whole page in your browser also when that agent runs it, and tells it no address.
The address stands on the screen until it is used. Until then, for two minutes at the most, JobOS's
tools give your agents no picture and no words of what is on the screen from that moment on. That
does not hold for an agent with a terminal on the server's computer: once the recording has arrived,
`jobos server frame` can cut that picture out. So open an address as soon as you have it.

A browser that is started with an address can show it to the other accounts of the computer, as
every program does on Linux. There the server signs in a browser of its own account alone. One of
another account is told so, and the address stays good for yours. The administrator's account is not
kept out, because it can read the owner token as well. On a Mac and on Windows the server does not
know whose browser it is. If other people have accounts on such a computer, paste the address and
leave `--open` out, and answer no where `jobos setup` offers to open the page.

## Before you show your screen to others

Sign the browser in with `jobos server page --read-only`. With that sign-in nothing can be changed
and no value of a variable can be read. The page says "reads only" beside its name then. In the
place of the buttons of a task it shows the command that dismisses it, or that opens it again. A
reply can be copied all the same, and neither asked for nor sent back. In Ask the field is off, and
what was asked before can be read. A stretch has no button Download, the downloads are listed
without buttons, Work has none that changes a name, no statement in Memory has a button that changes
it, Settings shows what is set as text, Environment variables has the names and the descriptions
alone, Telegram shows the bot and its people without a control, and Read by agents has no button
that clears the list. Settings and Autopilot name the command that opens a page on which you can
change things.

## What was changed, and by which way

```
jobos server changes acme
```

lists what was changed of the job, the newest first, with the time and the way: `page` for the page,
`command` for a command in a terminal, `program` for a program that holds the owner token, `bot` for
somebody who did it in the job's bot in Telegram, and `server` for the server, when it has built a
download.

There is a line for each change of a task and its reply, of what the autopilot has to do or repeats,
of a workstream, a piece of work, a setting, a variable, a statement or a download, and of the bot
in Telegram with its people and its kinds of message. What was done to several at once has one line
with their number: statements that were accepted together, replies whose words were forgotten, tasks
of which it was forgotten what an agent had said, and the list of what agents have read when it is
cleared. The names that an agent gives to the time of a day have one line together.

A line names a statement by its identifier, somebody on the bot by the number that Telegram has for
them, a setting and a variable by their names, and the others by their numbers. It holds no word of
a task or of a statement, no title and no value.

Without a job the command lists the changes of every job. It gives the newest 50, or as many as
`--limit` says, up to 1000. What was deleted is in a list of its own, in which a deletion by the
name of an application has an entry for each stretch that it took ([Deleting a
stretch](privacy.md#deleting-a-stretch)).

## From another computer

To see the page from another computer, forward the server's port to yours with the same number
on both sides, run `jobos server page` on the server's computer and open the address it prints
on yours:

```
ssh -L 8760:127.0.0.1:8760 SERVER
```

Log in there with the account that the server runs under. On Linux your browser counts as one of the
account that you logged in with.

## What was tried

**In a window, with what the computer itself had recorded:** in Firefox on Debian 13 and on Ubuntu
26.04, in Safari on macOS 27 and in Microsoft Edge on Windows 11. A day with its bars, the screen at
a moment that was clicked, the recording played from there, the view Work, and Search for a word
that had stood on the screen were used on each of them. A meeting with its transcript beside the
player was used on Debian, on macOS 27.2 and on Windows. Ask was used on Debian, on macOS 27.3.1 and
on Windows, and on the last two a file of five minutes was made and saved. The record of a meeting
was read on Debian and on Windows, and that of a day on Debian.

**Without a window,** in Chrome and in Firefox on Debian 13 and with records that were made for the
test: a stretch that was dragged, typed, trimmed and watched to its end, a file of a stretch, the
keys, the clock of a job, the sign-in that only reads, and the views Environment variables, AI
usage, Memory, Read by agents, Computers and Settings. The buttons of Tasks and the view Autopilot
have run in this way in Chrome alone.

**Nobody has tried** the page with a screen reader or through a forwarded port.

## Saving a stretch with a command

A command keeps a part of a day as a video file with its sound, such as a meeting that you want to
give to somebody. On the server's computer:

```
jobos server download add acme --from 2026-03-14T10:15 --to 2026-03-14T10:35
jobos server download list acme
jobos server download save acme 3
```

`add` first says when the file begins and ends, about how much room it takes, and which times of the
stretch are not in it and why, as where nothing was recorded or where there is sound and no picture.
It has nothing built before you answer `y`; `--yes` leaves the question out. In place of two moments
you can give `--last 15m` for the last fifteen minutes, or `--meeting` with the identifier that
`jobos server meetings acme` shows. Where several computers recorded at that time, `--client` says
which of them you mean. A file holds 20 seconds at the least and four hours at the most. A recorded
picture can be cut only every few seconds, so the file can begin some seconds before the stretch. It
shows nothing from after its end, and its last picture can therefore stand longer than it did, by
three seconds at the most.

The running server builds the files, one after the other, and keeps them until you delete them.
`list` shows the downloads of the job with their numbers, the newest first, and how each stands.
`save` copies the files of one into the current directory, or into the one that you name with
`--into`, where only your account can read them. A file of the same name that is there already is
not replaced. Where the picture changed its form within the stretch, as with another size of the
screen, a download has several files. Beside each file lies a text that says which moment every part
of it shows:

```
0:00:00  2026-03-14 10:14:57
0:00:02  2026-03-14 10:15:00
0:05:02  2026-03-14 10:20:00
0:10:02  2026-03-14 10:27:00, not in it: 10:25:00 to 10:27:00, where there is sound and no picture
0:13:02  2026-03-14 10:30:00
0:18:02  2026-03-14 10:35:00, the end
Times are acme's clock, UTC.
```

`jobos server download cancel acme 3` takes back one that is not finished, and `jobos server
download delete acme 3` deletes one with its files. The recordings stay. When you delete a recording
that a file was made from, the file goes too ([Deleting a
stretch](privacy.md#deleting-a-stretch)). How much room all of them may take together is a setting
([How much room it takes](privacy.md#how-much-room-it-takes)).

These commands were tried on Debian 13, with a real server and with an hour that a Mac had recorded.
None of them has been tried with a server on macOS or Windows.
