# Tasks

[All pages of the guide](README.md)

This page is for whoever owes answers in the chats of Microsoft Teams on the web. After it you can
have JobOS keep the list of the messages that await one, look at that list and at the replies that
your agent wrote, and switch the reading off again. The reader works through a program of a third
party, and the second half of the page says what that puts on your computer.

- [The list](#the-list)
  - [The reply](#the-reply)
  - [What you promised in a meeting](#what-you-promised-in-a-meeting)
  - [Why there is no reply yet](#why-there-is-no-reply-yet)
  - [What is set aside, and the way back](#what-is-set-aside-and-the-way-back)
  - [What counts in one chat](#what-counts-in-one-chat)
  - [How the reading goes](#how-the-reading-goes)
- [What the reader needs](#what-the-reader-needs)

JobOS can keep the list of what you owe an answer to. A reader on the recorded computer reads your
work chats, and the server makes a task of each message that somebody sends there. What is not meant
for you, what asks nothing and what you seem to have answered is set aside: it is counted beside the
list with the reason, and you can bring it back. JobOS never types into a chat and never sends. Your
agent drafts a reply when you ask it to, and by itself where you have [switched that
on](agents.md#replies-that-come-by-themselves). You send it. With the [autopilot](autopilot.md),
which is off until you switch it on, your agent can also do what a task asks for. JobOS reads your
chats. The channels of a team are not read. What you promised in a meeting stands on the same list
([What you promised in a meeting](#what-you-promised-in-a-meeting)).

The reader works in your own Google Chrome, in one tab that stays behind yours, and reads Microsoft
Teams on the web, at the hosts of its commercial service, `teams.cloud.microsoft` and
`teams.microsoft.com`. It needs a program of a third party for that: [What the reader
needs](#what-the-reader-needs) says which one, and what it puts on your computer. The way into the
browser was tried with that program on Debian 13 with Xfce. The reader as a whole has only run
against stand-ins for the browser and for the page: not yet in a real browser, not with a real
account, and nothing of it on macOS or Windows.

When `jobos client reader check` says that this computer has what the reader needs, switch it on
with the name that your chats show for you, and with the one by which colleagues call you:

```
jobos client reader on --name "User Name" --name User
```

Give `--name` again for each further name of either kind. A message by one of these names is your
own and no task. A colleague whose name is written the same would be taken for you. In a group, a
message with one of these names in it is for you. So a question that calls you by a name you did not
give is set aside, and a short name that is an everyday word too, such as Will, brings more to the
list than is for you.

Each message that somebody sends from that moment on becomes a task. What was said before that is
kept as context and becomes none. The reader works while `jobos client run` runs, by hand or from
the entry at login, and looks once a minute. An unread mark that it takes by opening a chat it gives
back, and where it cannot, `jobos server reader` says so. It can give one back only where Teams is
in English, because it looks for the entry `Mark as unread` in the menu of the chat. In another
language every unread chat that it opens stays marked as read.

```
jobos client reader status
jobos client reader off
```

The first says what the last pass was:

```
The reader is on since 2026-03-14 09:00. Your own messages are known by the name "User Name" or "User".
The last pass ended at 2026-03-14 10:21 and took 9.2 seconds.
The list had 12 chats: 3 were read, 0 could not be read, and 0 were left for a later pass.
It delivered 14 messages, and the server filed 1 task and closed 0.
Unread marks that it took: 1 given back, 0 lost.
Frames of the reader's tab since it began: 31 asked, 0 late, the slowest 0.4 seconds.
```

If you gave your full name alone, `status` and `on` also say that a question in a group which calls
you by a shorter name is set aside, with the command that adds that name.

The second switches the reader off, and it closes its tab. `jobos client pause` stops it too, until
`jobos client resume`, and `jobos client leave` switches it off for good. Switched on again, it
counts from that moment: what was sent in between becomes no task.

JobOS never starts Chrome. While Chrome is closed nothing is read, and the reader goes on when you
open it. If Teams asks for a sign-in, `status` says so: sign in in the reader's own tab, which
stands in the tab group `✦ JobOS`.

If the reader works and finds nothing any more, Teams may have changed its page. `jobos client
reader check --page` says what the reader sees there, in counts and without a word of a chat, so
you can put it into a report. The line `Kinds of chats` says how many are of two people, of a group
and of a meeting, and of how many the reader cannot tell.

## The list

The [view Tasks](page.md#tasks) of the server's page shows the list. On the server's computer four
commands show it, change it and say how the reading goes:

```
jobos server tasks acme
jobos server task acme 12
jobos server dismiss acme 12
jobos server reader acme
```

The first lists the messages under headings that say whose each of them is, with the number of the
task, its state, who asked, the conversation and the first words:

```
New
   9  new    Ada Example  Ada Example   Can you look at the build?
Yours
  12  yours  Ben Sample   Budget round  User, please send the report by Friday.

Set aside in the last two days: 1 you answered in your own words, 1 is only a word or two, 8 do not name you. `jobos server tasks acme --state aside` lists them.
```

Under New stands what came in, the newest first. Under Yours stands what waits for you: a message
that you took, one to which a reply is ready, and one of which your agent says what is missing for a
reply or what you have to do. What is overdue comes first there, and what has time until a later day
comes last. Of the others the one that has waited longest is the first. Under You wait for stand the
tasks in which you wait for somebody. Once your agent has said what a message asks, that stands in
the place of its first words. `--state closed` lists the tasks that are done with.

`jobos server task` shows one task, its message whole and what was said before it and after it:

```
  12  new      Ben Sample  Budget round  User, please send the report by Friday.

The message:
  2026-03-14 10:15  from Ben Sample
        User, please send the report by Friday.

Before it:
  2026-03-14 10:02  your own, as User Name
        Good morning.

Nothing was said after it.

It has no draft yet.
```

Of a task that is off the list it says why, and names the command that opens it again. A message
before it or after it that its author has deleted has the words `deleted by its author` in the place
of its own, and so has one on which a reply rests.

`jobos server dismiss` closes a task that needs no reply or that is done. `--note` keeps a sentence
with it.

### The reply

When you ask your agent for a reply to a message ([A reply to a
colleague](agents.md#a-reply-to-a-colleague)), what it writes waits under Yours. You read it, change
it, copy it and send it in the chat yourself: JobOS does none of this for you. The server's page has
the reply in the open task, in a field in which you can change it ([Tasks](page.md#tasks)). In a
terminal `jobos server task` ends with it:

```
Your reply, written 2026-03-14 10:31 by your agent, is yours to send:
        You have it on Thursday. The returns are counted apart in it.
    in none of its sources: "Thursday"
It rests on:
  1  in a meeting, 2026-03-13 14:02:31, the others:
        the returns are counted apart from Monday on
  2  on your screen, 2026-03-13 16:05:12, report.md:
        Returns, counted apart: 86
```

Under `It rests on` stands each place that your agent named, with the words from there. The server
has looked up that they stand there. Whether the reply says what they say, no program can tell, so
read both before you send it.

`in none of its sources` names numbers, days and names in the reply that stand neither in these
places nor in the chat, nor in what you told JobOS of yourself and of the job. It does not say that
they are wrong, and a reply without this line can be wrong all the same: a day that begins a
sentence is not looked at, for example. `[...]` in a reply is a gap that your agent left for
something that only you know.

Above the reply stands how many messages came after it was written, because they can make it old.
Where the answer is yours to choose, there are two or three replies, each with a label such as
`yes`, and you send one of them. Where your agent does not find what it needs, it writes no reply.
The task then says what is missing, or what you have to do and by which day, and on what that rests.

When the reader finds in the chat what you sent, the task leaves the list, and `jobos server task`
says whether you sent the reply as it was written or with changes. How often each was so, `jobos
server drafts acme` counts ([How good are the replies?](agents.md#how-good-are-the-replies)). The
words of a reply go by themselves 90 days after the task was closed ([Deleting a
stretch](privacy.md#deleting-a-stretch)).

With three options of the same command you say what became of a task, or of its reply:

```
jobos server task acme 12 --wait "Ben Sample"
jobos server task acme 12 --wrong
jobos server task acme 12 --done
```

The first puts the task under You wait for. It is yours again as soon as Ben Sample writes in any
chat that is read. Give the name as the chats show it: a first name alone fits everybody who has it.
The second notes that the reply says something wrong, and changes nothing else. The third closes the
task.

One reply can answer several messages, and two people can ask the same. One of these tasks leads
then, and the others leave the list. The one that leads names them under `Also part of this task`,
and each of them says which one leads. `jobos server task acme 13 --mine` makes such a part a task
of its own again.

### What you promised in a meeting

You say in a meeting "I'll send you the crew list", and your agent, or you yourself, write it down
as a statement ([What was decided and promised](memory.md#what-was-decided-and-promised)). One of
the kind `commitment` or `action` that is yours also stands on this list, until you say that it is
done:

```
Yours
  14  yours  you promised it  meeting of 2026-03-14 10:03  Send Ada the crew list by Friday noon.  not checked by you
```

The words are those of the statement. When you correct it, the list has the new ones. `not checked
by you` stands there until you accept the statement. `jobos server task acme 14` shows what was
said, and on the page a link leads to that moment of the meeting.

```
jobos server task acme 14 --done
jobos server statement correct acme s_90ffd1c27b5e --whose Ada
```

The first takes the line off the list and leaves the statement as it is, because you did promise it.
The second says that it is Ada's, and the line goes with that. It goes as well when you withdraw or
remove the statement, and it is there again when you take the correction or the withdrawal back. The
page has a button for each, Done and Not mine. The second of them names nobody else.

Somebody can ask you in a chat for what you promised in a meeting. That is one line then. Your agent
joins the two where it sees that they are the same thing, and you can do so yourself:

```
jobos server task acme 14 --same 12
jobos server task acme 14 --not-same
```

The message stays on the list, because it has the chat, and says `you promised it too`. Of two
messages the older one stays. When you say of the message that it is done or needs no reply, the
promise is closed with it. Where the message leaves the list in another way, for example because you
wrote in that chat, the promise is a line of its own again: that you wrote does not show that you
have done it. What was to be done with either of them stays with that one, and `jobos server task
acme 14` still shows the promise by itself. The second command parts them.

No agent looks at a promise by itself, and there is no reply to one. You can take it up with your
agent in a chat: "let's do 14".

The daily pass of your agent finds the promises in your meetings once you have it read them ([What
the job's agent writes and finds](memory.md#what-the-jobs-agent-writes-and-finds)). That is off
until you turn it on. While it is off and no promise is on the list, this stands under it:

```
Promises in meetings are not on this list. `jobos server job set acme --read-meetings on` has the daily pass find them.
```

What was written down before the server had this list of promises has no line on it. It is in the
memory alone.

### Why there is no reply yet

This is for you once your agent looks at the chats by itself and drafts the replies ([Replies that
come by themselves](agents.md#replies-that-come-by-themselves)). Before that, neither the page nor a
command says anything of what follows. From then on the list says at each message why it has no
reply yet, and under the list stands how many looks of the day are used:

```
New
   1  new  Ben Sample  Budget round  User, who opens the hall tomorrow?  Somebody may still be writing.

3 of the 20 looks of today are used.
```

Most of these sentences say that the agent comes by itself: `It is looked at next.`, `It waits for
its turn.`, `You are in this chat yourself.` or `You are away. It is looked at when you are back.`
With the others it does not:

- `Older than three days, or from before your agent drafted replies.` The agent leaves such a
  message alone until you ask for a reply.
- `This chat has had six looks today.` and `The 20 looks of today are used.` It goes on tomorrow.
  `jobos server job set acme --looks 30` sets another number for the day, up to 100. With 0 the
  agent looks at nothing by itself.
- `Your agent looked twice and stored nothing.` The message is yours then. You can ask once more.
- `No agent asks for work since 2026-03-14 09:12. Replies are drafted while they are on and
  Hermes's gateway runs.` This stands under the list, in the place of the number of looks. `jobos
  hermes status` says which of the two it is: start the gateway of Hermes again, or [switch the
  replies on](agents.md#replies-that-come-by-themselves).
- `The message about task 12 could not be sent. The command hermes send --list shows the places.`
  The reply to it is there, and the messenger to which JobOS wanted to send it did not take it.

You can ask for a reply yourself, or send one back with a word on what should be different:

```
jobos server task acme 14 --draft
jobos server task acme 12 --back "shorter, and we said Thursday"
```

With the first your agent looks at task 14 next, also where the looks of the day are used, and the
task says `It is looked at next, as you asked.` With the second it reads your word with its reply
and writes another one. The one from before stands among the drafts then, with what you said of it.
Your word does not go into the chat. For two weeks your agent has it at hand for its other replies
too, so a day or a name that you put right here holds there as well. While no agent asks for work,
both are kept until one does: the task says `You asked for a reply.`, and a reply that you sent back
stays the one to send. `jobos server task` names the two options at each task where they can be
used, and on the page they are a button and a field.

### What is set aside, and the way back

JobOS sets a message aside for one of three reasons:

- **You are not named.** In a chat with more than one other person, a message is for you where it
  mentions you with `@`, where one of your names stands in it or in what it quotes, or where it
  quotes a message of yours. `@Everyone` is not your name. Every other one is set aside. In a chat
  with one person every message is for you, and so is every message of a chat of which the reader
  cannot tell whether it has two people or more. The chat of a meeting counts as one with one person
  until a second one writes there. A group never does, also where only one other person is left in
  it: `--chat all` makes every message there one for you ([What counts in one
  chat](#what-counts-in-one-chat)).
- **It is only a word or two.** A message of fewer than three words without a question mark asks
  nothing, and neither does a picture alone. One that is nothing but your name calls you, and stays
  on the list.
- **You answered in your own words.** You wrote in the chat after the message: with one other person
  whatever it was, and in a group directly after the one who asked, or with a quote of them. This is
  a guess, because what you wrote can be about something else. So your words stand beside the
  message. A reply that is ready stays on the list where the same person asked something else after
  it: what you wrote is taken for the answer to that.

```
jobos server tasks acme --state aside
jobos server task acme 11 --mine
```

The first command lists what is set aside, under the reasons:

```
You answered in your own words
  11  aside  Dee Sample   Dee Sample             When does the server move?
    You wrote here on 2026-03-14 09:58, after the question:
        sure, later today
```

The second makes a task yours, also one that was closed. What you brought back like this stays under
Yours until you end it, whatever you write in the chat. A task that you took while it was on the
list goes aside like any other when you write there.

After two days, what is set aside is closed. A message is closed at once when your answer quotes it
and when its author deletes it.

A message in which the reader finds no words, no quote, no file and no picture becomes no task. A
GIF is such a message, and a voice message or the card of an app can be one. `jobos server reader`
says how many there were ([How the reading goes](#how-the-reading-goes)).

### What counts in one chat

One group is all about your work, and in another a program reports every build. Say what counts in
the chat of a task, and it holds for the messages that come from then on:

```
jobos server task acme 12 --chat all
```

With `all` every message of that chat is for you, with `named` only those that name you, and with
`none` no message becomes a task.

### How the reading goes

`jobos server reader` says it for each computer: when its reader last delivered, when it last
delivered well, and what the last delivery said where it failed. Under that stand three lines of
numbers about the last 24 hours, and then what you should hear of: an unread mark that the reader
could not give back, a conversation whose messages may be missing or that cannot be read, a reader
that keeps failing.

```
laptop                   teams    last delivery 2026-03-14 10:21, last good one 2026-03-14 10:18; the last one failed, not_connected: Chrome is closed, or the chrome-use extension in it is not connected. (3 failed in a row)

Read in 24 hours: 112 messages, 12 of them yours. 31 mention somebody, 6 of them you. 1 deleted.
Chats: 14 of two people, 9 groups, 6 of meetings, 0 not known.
From the sending to the reading: half within 48 seconds, nine of ten within 130.

2026-03-14 10:21  laptop                   the reader keeps failing
2026-03-14 10:02  laptop                   an unread mark was lost  Budget round
```

Look at the numbers after the first day with your own chats, because the reader has not run with a
real account yet:

- You wrote something, and none of the messages is yours: the chats show another name for you than
  the ones you gave. Your own messages become tasks then.
- Somebody mentioned you with `@`, and none mentions you: the reader does not find the mentions.
  Your names in the words still count.
- Some chats are not known: the reader could not tell whether they have two people or more. If one
  of them is a group, more of its messages stand on the list than are for you. Say what counts there
  with `--chat named`.
- Half of the messages take more than two minutes: the reader does not keep up with your chats.
- You deleted a message of yours, and none is deleted: the reader does not see it, and a question
  that its author took back stays on the list.
- Behind the deleted ones stands `2 showed no words, such as a GIF or the card of an app: look into
  the chat.` These are messages of others that are on no list. They are counted from five minutes
  after they were sent, because the page can still be drawing them before that. A message whose
  place in the chat shows nothing at all can be taken for a deleted one, and is not among them then.

All four commands take `--json`. What a message says is printed as text and nothing
else: control characters are written out, and quoted lines are indented deeper than any line of the
command, so that nothing in a colleague's message passes for one.

## What the reader needs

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
