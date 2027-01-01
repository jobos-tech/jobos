# A bot in Telegram

[All pages of the guide](README.md)

With a bot of your own in Telegram you see on your phone whether your computer records, and the bot
tells you when nothing is recorded. You can ask what you did since yesterday, look at the replies
that your agent has drafted, and take back the last minutes. It tells you that a meeting is about to
begin, and your agent prepares you for it. In a call it tells you that somebody said your name, and
your agent writes what you can say. Others can use the bot too: a colleague who reads along, or
somebody who only looks after the computer and is shown nothing of what was recorded.

You need Telegram, and a JobOS server that reaches the internet. Each job has a bot of its own.
JobOS does everything else without one.

- [What goes through Telegram](#what-goes-through-telegram)
- [Connecting a bot](#connecting-a-bot)
- [The menu](#the-menu)
- [What was recorded](#what-was-recorded)
- [Tasks and replies](#tasks-and-replies)
- [The calendar and your meetings](#the-calendar-and-your-meetings)
- [Leaving out a stretch](#leaving-out-a-stretch)
- [When nothing is recorded](#when-nothing-is-recorded)
- [In a call](#in-a-call)
- [The meeting chat](#the-meeting-chat)
- [Who may use it](#who-may-use-it)
- [Which messages come](#which-messages-come)
- [The settings of the job](#the-settings-of-the-job)
- [When the bot does not answer](#when-the-bot-does-not-answer)
- [Taking it away](#taking-it-away)

## What goes through Telegram

Everything that the bot shows and everything that is written to it goes through Telegram, and
Telegram can read it. That is so with every bot, because the chat with one is not encrypted from
end to end. What was sent stays in the chat until somebody deletes it there, and a deletion in
JobOS does not reach it. If your work must not go there, do not connect a bot.

Your server asks Telegram for what was written, over an encrypted connection. Telegram never
connects to your computer, so no port is opened and nothing is set in a router.

The token of the bot is its password: whoever has it can read what is written to the bot and write
as the bot. JobOS keeps it in a file that your account alone can read. No command and no page shows
it, and it is in no log. What people write to the bot and what it answers is in no log either.

## Connecting a bot

On the computer that keeps the recordings:

```
jobos server bot connect acme
```

The command says how a bot is made, asks for its token, and waits for you:

1. In Telegram, open the chat with `@BotFather` and send it `/newbot`.
2. Answer its two questions: any name, and a second one that ends in `bot`.
3. Copy the token that it gives you, a number, a colon and about 35 letters and digits, and paste it
   into the terminal. The terminal does not show it.
4. Open the address that the command prints, such as `https://t.me/acme_example_bot`, and press
   Start.
5. The command asks "Maria (@maria) wrote to the bot. Is that you?" Answer yes, and you are the
   owner of the bot.

It waits for a quarter of an hour, and can be begun again. The view Telegram of the [server's
page](page.md) does the same in a browser. Where the speech model for calls is not on this computer
yet, both say that the server fetches it ([In a call](#in-a-call)).

The bot has to be for JobOS alone. Telegram gives each message to one reader, so a bot that another
program reads, such as your Hermes, does not work here. JobOS says so when it finds that out.

The bot answers while the server runs. What is written while it does not is done when it is back, if
that is within a day. A press on a button waits for two minutes, because Telegram keeps it no
longer: press it again if the server was away for more.

## The menu

`/menu` opens it, and so does anything that you write which answers no question. Its first lines say
whether your computer records:

```
JobOS, Acme
Recording since 08:02
```

- **Status** says of each computer of the job whether it records and since when, or why it does not,
  when it was last heard from, and up to when its pictures and the words on them have arrived. Where
  a Hermes agent belongs to the job, it says when the daily pass comes ([The daily
  pass](agents.md#the-daily-pass)).
- **Memory** tells what was recorded and what comes next ([What was
  recorded](#what-was-recorded)).
- **Tasks** has what waits for you, with the replies that your agent has drafted ([Tasks and
  replies](#tasks-and-replies)).
- **Autopilot** shows what your agent asks, what it is at and what waits for it, where the job has
  the autopilot switched on ([The autopilot](autopilot.md#what-you-see-of-it)). Only the owner and
  the admins see it.
- **Calendar** shows the meetings of today and of a week, and has your agent read them off the
  screen. **Prepare a meeting** has it write what you can say in one ([The calendar and your
  meetings](#the-calendar-and-your-meetings)).
- **Leave out a stretch** deletes what was recorded in it ([Leaving out a
  stretch](#leaving-out-a-stretch)).
- **Ping** says whether the server and each computer answer, and nothing else.
- **Transcript** shows what was said last in the call that goes on ([In a call](#in-a-call)).
- **Meeting chat** has your agent write what you can say in it ([The meeting
  chat](#the-meeting-chat)).
- **People** shows who may use the bot ([Who may use it](#who-may-use-it)).
- **Settings** has the switches of its messages ([Which messages come](#which-messages-come)).
- **Who am I** says what your role is, and **Help** what the bot is.

You see the buttons that your role allows, and no other. Every time is that of the job's clock
([What you set for a job](job.md#what-you-set-for-a-job)), wherever your phone is. Status says how
far that clock is from UTC.

## What was recorded

**Memory** has four buttons. Everybody on the bot has them but those who are there for maintenance
only.

- **Past 24h** is for the call in which everybody says what they did. It ends when you press, and
  begins 24 hours before, on a Monday on Friday at noon. The agent is told to put under Done only
  what somebody said or wrote is finished, with who said it and when. What stood on a screen belongs
  under Worked on, because a screen does not show that something is done. Open has what is left.
- **Next 24h** has what was promised in the last seven days and what is to be done next, with who
  said it and when, and which questions are open. What was said in a call of today is in it too.
  The agent is given the newest of a long list, so both reports end a part with how many older ones
  it left out. The recordings of a call come some minutes after it, so the bot says under both
  which call is not in it yet, or may not be whole in it because its words came while the agent was
  writing.
- **Digest** is the record of the newest day that has one, as your agent wrote it ([The daily
  pass](agents.md#the-daily-pass)). While today has none, it says when that comes.
- **Ask** takes your next message as a question about the record, also a picture with the question
  under it. What you write after the answer goes on from there until you open the menu.

The reports and the answers come from the job's Hermes agent ([Giving a Hermes agent the
recordings](agents.md#giving-a-hermes-agent-the-recordings)), and each takes some of its model. The
bot says that the agent is at it, and shows what came of it in the same place. **Stop** ends it.
Nobody checks what the agent writes, so read a report before you tell it to others.

In a chat of its own Hermes puts a file of your computer or a page into a question that names it, as
`@file:notes.txt` and `@url:https://example.com` do. From this bot it puts in neither, whoever asks:
a message that you forward to it, and what is said in a call, are the words of somebody else. Your
agent reads the name as it stands there.

Where a subscriber asks, the agent can look at the record, but it can neither show a task or a
drafted reply nor store anything. For that, Hermes's gateway has to have been started since JobOS
put its present tools there. Until then the bot asks nothing for a subscriber, and says what the
owner has to do.

## Tasks and replies

**Tasks** is for the owner and the admins. It shows what the view Tasks of the page shows, in the
same order: first what is yours, then what is with your agent, whom you wait for, and what is new.
Behind the button of a task stands who asked what and when, what the reply rests on, and the reply
itself.

- **Copy** copies the reply, and you paste it into the chat with your colleague. Telegram lets a
  button copy 256 characters. A longer reply is copied by a tap on its words.
- **Edit** takes your next message as the reply. The bot shows it to you once more, and keeps it
  when you press Keep it. Where your agent stored another reply meanwhile, you see that one first.
- **It is done** and **Dismiss** take the task off the list. Where a reply goes with it, the bot
  asks first. **Open again** brings the task back, without the reply.
- **Have it worked** hands the task to your agent, where the job has the
  [autopilot](autopilot.md#what-you-see-of-it) switched on.

JobOS sends nothing to a colleague. What looks like a password or a key and the values of the job's
secret variables are left out of the list, of the question and of the reply. A reply that has lost
something in this way has no Copy, and the page has all of it.

The bot tells the owner and the admins when a reply is ready once you have said `jobos hermes
install acme --replies bot` ([Replies that come by
themselves](agents.md#replies-that-come-by-themselves)), and with `--replies on` where you have
named no messenger. It tells of none where your agent sends them to a messenger or you chose
`--replies here`. Settings says so then, with the command that has the bot tell of them.

## The calendar and your meetings

The calendar stands on your screen, and your agent reads it from there. How it gets a week, how well
it reads one, and what JobOS does not know of your meetings stand on a page of their own ([The week
on your calendar](calendar.md)). Everybody on the bot has both buttons but those who are there for
maintenance only.

**Calendar** shows today:

```
Today, Tuesday, 17 March
09:00 to 09:15  Stand-up
10:25 to 11:00  Weekly planning

As it stood on the screen at 08:30.
It showed 07:00 to 19:00. What stands at another hour is not known.
```

**Week** shows the whole week, with the one before and the one after it. **Capture the week on
screen** has your agent read the calendar anew. The first time, the bot offers the owner and the
admins to have that done by itself from then on.

The bot tells you ten minutes and one minute before a meeting, and when it begins:

```
In ten minutes:
10:25 to 11:00  Weekly planning
```

**Prepare a meeting** has a button for each of the next eight meetings, and **Another meeting** for
one that is not in the calendar, whose title you write. What is prepared already says so on this
list, also for a meeting that is not in the calendar. To prepare one, Hermes's gateway has to run,
as for [the meeting chat](#the-meeting-chat). Where it was stopped, **Capture the week on screen**
starts it, and so does a report or a question of the owner or an admin. The bot asks what the
meeting is about, which you can skip, and then how much you want:

| Size | To say, and open | You may be asked | Your agent has | Fits |
|---|---|---|---|---|
| Essentials | up to 3 each | up to 2 questions | 2 minutes | 2 to 5 minutes before |
| Catch-up | up to 4 each | up to 3 questions | 4 minutes | 5 to 10 minutes before |
| Standard | up to 5 each | up to 4 questions | 9 minutes | 10 to 30 minutes before |
| Full | up to 7 each | up to 6 questions | 15 minutes | 30 minutes before and more |

The size that fits the time which is left is marked. What your agent wrote comes as a new message,
with the place and the words on which each entry rests:

```
Weekly planning, 2026-03-17 10:25
Your agent wrote this at 10:15. The quotes stand in the record, and what it made
of them nobody has checked.

Say
- The north shelves are counted by Friday, as Ada said.
  (note "The count": "the north shelves are counted by Friday")
```

- **Join now** asks no agent. It shows at once the notes and the statements that have a word of the
  title, those with the most of its words first.
- **Make it again** begins anew with what it is about.
- **Correct it** is for the owner and the admins. What you write stands under the text from then on,
  and your agent is told it when it prepares this meeting again.
- **Stop** ends the work of your agent, and nothing is kept of it.

Half an hour before a meeting for which nothing is prepared, the bot asks once whether your agent is
to do it.

## Leaving out a stretch

**Leave out a stretch** is for the owner and the admins, for a private call or a password on the
screen. It deletes what was recorded in the last 5, 15 or 60 minutes, or from when to when. You
write that as `14:05 to 14:20` or `14:05 to now`, and for another day as `yesterday 14:05 to 14:20`
or `2026-03-13 14:05 to 14:20`, by the clock of the job.

It is the deletion of `jobos server delete` ([Deleting a stretch](privacy.md#deleting-a-stretch)).
The bot shows what goes and what stays, asks whether to delete it, and asks once more. Nothing
brings it back. When more would go at your second yes than you were shown, such as a recording that
has arrived since, nothing is deleted and you are shown anew. What the bot has sent before stays in
the chats.

## When nothing is recorded

When a computer should record and has not done so for five minutes, everybody on the bot is told
once, with the reason and what can be done:

```
Nothing is recorded on laptop since 14:50.
Its disk has too little room. It goes on by itself once there is more room.
```

They are told once more when it is over:

```
laptop records again.
Nothing was recorded from 14:50 to 15:10: 20 minutes.
```

You are told when the system does not let JobOS record the screen, when the desktop has ended the
sharing of the screen, when the disk is too full, when the directory for the recordings is not
attached, and when the recorder runs and writes no picture or no sound. You are not told of a pause,
a locked screen, a computer that sleeps or is switched off, or a recorder that you stopped.

That is the rule of [JobOS's icon](icon.md#when-nothing-is-recorded), as far as a server can know
it, with two differences. The bot does not ask whether somebody is at the computer, so it tells you
also when nobody is. And a recorder that ends by itself says nothing more to the server, which looks
like a computer that sleeps. JobOS can tell the two apart only where the server is on that computer.
There you are told, and on any other computer its icon tells whoever is at it.

## In a call

While a call goes on at a recorded computer, the bot tells everybody who may see the record that it
began, and at its end how long it took:

```
A meeting began at 10:15.
```

```
The meeting is over.
It began at 10:15 and took 47 minutes.
```

A call has begun once a program holds the microphone and the others were heard for twelve seconds. A
video that plays while a program listens to the microphone looks the same, and a call on a telephone
beside the computer is not seen. The page on meetings says how JobOS knows [that a call is
over](meetings.md#while-a-call-goes-on-and-when-it-is-over).

**Somebody said your name.** The bot sends the sentence, with the two before it:

```
Somebody said Maria: What do you think, Maria?

Before it
Them: The last point is the budget.
You: I would wait.
```

What is said in the twenty seconds after it comes into the same message, without another sound.
**Not meant** makes this name quiet for ten minutes of this call, for whoever pressed it. **Suggest
reply** opens the [meeting chat](#the-meeting-chat) and asks for one.

The names are those that you set for the job ([What you set for a
job](job.md#what-you-set-for-a-job)), as whole words, whether written large or small. While none is
set, the view Telegram, `jobos server bot status` and the bot's Settings say so. Of a longer name
the first word counts too, so with "Maria Santos" both do. Only what the others say counts. A name
that is also an everyday word comes too often. Set another one for the job then, such as your last
name.

How late a name comes depends on the processor. In trials on Debian 13, with GNOME and with Xfce,
and on Windows 11, half of the names came within about 5 seconds after they were said and all of
them within about 8, and of 20 names the recognizer missed one or none. That was in virtual machines
with four threads of a laptop's processor, an AMD Ryzen 7 4800H at about 3.8 GHz or an Intel Core
i7-1265U at about 3.5, with voices made by a computer. With a processor that is held at about 0.7
GHz half of them came within 7 seconds and all within 15 on Debian. On Windows 11 none came there:
all its threads were busy, and the recognizer was loaded only after the call. While another machine
took most of that processor, the recognizer fell behind on Debian too, and 7 of 20 names came within
a minute, after which none is told.

**Transcript** shows what was said last, sixty lines at the most, and up to when that goes. Without
a call it shows the end of the last meeting.

The words within seconds are those of the computer on which the server runs. What is said at another
one comes with its recordings, five to ten minutes later, so nobody is told of a name there. Such a
computer reports once a minute, and by that you are told that a call began or ended there.

They need a recognizer, as [transcripts](meetings.md#the-recognizer-and-its-model) do, and on Linux
the program `pactl`. A call is heard with a smaller model than its recordings, `base`. Where the
server's computer does not have it, the server fetches it by itself, about 150 MB from Hugging Face,
as soon as a bot can use it: the job is the one of that computer, and "Somebody said your name" is
on. None of that begins in a call, which needs the line itself. So the model comes after the call
where a bot was connected in it, or where a meeting chat was opened with that switch off. A call
that begins while the model is on its way is heard from the moment it is here, and Transcript says
so until then. A call is heard only while "Somebody said your name" is on in Settings, which it is
at first, or while a meeting chat is open. In those trials the hearing took less than a third of one
core of the faster processors, half of one of the slower, and a whole one where it fell behind. It
has the lowest priority, and ends where the memory runs short, or where a laptop has less than 30
percent left on its battery. Where the computer falls behind, it hears the newest first. A name is
told up to a minute after it was said and no later, because the others have gone on by then. The bot
then says once in the call that the server's computer is too slow for it, and Transcript counts the
names that came too late. The bot says the same where the recognizer is not loaded after a minute,
as on a computer whose processors are all busy. It also says why no words come. Where the server's
setting `during_calls` is `false`, nothing is made into words in a call, so nobody is told of a
name.

These words are for the moment. They lie in the memory of the server and in no file. They go when
the recording of that time was made into words, when you delete the time, when the next call begins,
and three hours after the call at the latest. The questions of a [meeting chat](#the-meeting-chat)
are the exception: each has the words in it that were said since the last one, and Hermes keeps them
in its chat until you delete that there. The transcript that stays is made of the whole recordings
as before, as a rule with a larger model. While a call is heard at once its recordings wait for
that, until the call is over or for half an hour.

## The meeting chat

**Meeting chat** in the menu, or under the message that a meeting began, opens a chat with your
agent about the call that goes on. It needs a Hermes agent that has the job ([Giving a Hermes agent
the recordings](agents.md#giving-a-hermes-agent-the-recordings)), and Hermes's gateway has to run,
started since then: `hermes gateway install` has it start by itself. Where one of these is missing,
the bot says so in the place of the chat. While it is open there are keys beside the message field,
and all that you write goes to your agent:

- **Suggest reply** gives it what was said since the last question, and you see what you can say:

  ```
  Asked
  Can it go out by Friday?

  Say
  Let me look that up and come back to you today.

  For you
  The records have no date for it. On Tuesday the cables were still missing.
  ```

  What stands under "For you" is for you alone. **Copy** copies what stands under "Say", where that
  is no longer than the 256 characters that Telegram copies.
- **Suggest reply, with my screen** sends the agent the screen as well, as it was some seconds ago
  (half a minute at the most, and the agent is told when). The key is not there where your agents
  get no pictures ([Keeping the pictures from your
  agents](agents.md#keeping-the-pictures-from-your-agents)).
- **Brief** shows what was prepared for this meeting ([The calendar and your
  meetings](#the-calendar-and-your-meetings)). Your agent gets it with your first question.
- **Transcript** shows what was said last.
- **End** closes the chat.

Anything else that you write is a question, and you can send a picture with it. A text with `!` in
front is a correction, such as `!The date is the 14th.` Every later answer in this meeting goes by
it. Corrections are for the owner and the admins.

How long an answer takes depends on your agent's model. In three calls on Debian 13 with the real
Telegram, each with another model (`gpt-6.2-sol`, `gpt-6-luna` and Sonnet 5.6), a reply came 5 to 10
seconds after the key, and one with the screen after 3 to 8. Thirteen of the fifteen replies were
right, and all fifteen with the screen. On macOS 27.3.1 Sonnet 5.6 took 5 to 18 seconds. In a
virtual machine with Windows 11 and four processors it had the first reply of a call ready after 7
seconds, the next ones after 4 to 5, and those with the screen after 7 to 8. The way from Telegram
to a phone is not in the figures of the Mac and of Windows. JobOS asks Hermes's gateway, which runs
in the background already, so no answer waits for a start of Hermes. The first question after each
start of the computer takes some seconds longer, because the gateway then loads a part of itself.

The agent is told to guess nothing. Where your records do not have the answer, "Say" gains you time
and "For you" says what is missing. When no answer comes, the bot says so, and that nothing was
guessed. Read what you are about to say all the same: the words of the call were heard as they came,
and some of them are wrong.

The bot says nothing in the call for you. Opening the chat starts no recording, and closing it ends
none. It closes by itself ten minutes after the call, when the next one begins, and after four hours
in which you wrote nothing. Where JobOS was started again after the call and knows nothing of it any
more, it closes ten minutes after your last word.

Everybody who may see the record can open it for themselves. The questions of one meeting go to one
chat of the agent, whoever asks them, and the agent keeps the tasks and the replies of the job out
of it. What was said in the call and the picture go to the provider of your agent's model, as all
that it reads does, and [What your agents have read](agents.md#what-your-agents-have-read) lists
them.

Of a call at another computer than the server's no reply can be suggested, because its words come
minutes later. There you write what was asked.

## Who may use it

| Role | What it means |
|---|---|
| Owner | One person: whoever said "that is me" when the bot was connected. Sees everything, turns the switches, says yes to a step of the autopilot, and says who may use the bot and as what. |
| Admin | The same, but for other admins, whom an admin neither makes nor takes off, and for that yes. |
| Subscriber | Sees everything that the bot shows of the record and asks the agent about it, also to read the calendar and to prepare a meeting. Sees no task and no reply, and changes nothing else. |
| Maintenance only | Hears when nothing is recorded, and sees with Ping whether the computers answer. Is shown nothing of what was recorded. |

To let somebody in, have them open the address of the bot and press Start. They get no answer. The
owner and the admins get a message with the name and a button for each role that they may give. It
comes once a week for each person and for five people a day at the most, because strangers try the
names of bots. Whoever gets a role is told by the bot what they will see.

Everything else is under People in the bot: another role, taking somebody off, and for the owner
handing the bot over. That asks twice, because the new owner alone could hand it back. The one who
hands it over is an admin then. The role of somebody is looked up at every press, so the buttons of
an old message do nothing for whoever is off the bot.

Commands do the same, and so does the view Telegram of the page, which does not hand the bot over:

```
jobos server bot people acme
jobos server bot people acme Ada --role subscriber
jobos server bot people acme Ada --remove
jobos server bot people acme Ben --role owner
```

The first one lists who is on the bot, and who wrote to it in the last seven days and has no role.
These are the people whom the other commands can name.

Whoever blocks the bot in Telegram stays on the list, with a word that says so, and is sent nothing.
When they press Start again they are back, and what they missed does not come any more. In a group
the bot answers nobody, and it leaves the group.

## Which messages come

Under Settings the owner and the admins switch off what nobody wants to hear, for everybody on the
bot. Each kind of message that this server can send has a switch. What the bot says about its people
has none.

A message comes once. One that could not be sent waits for the network, and is dropped when it would
come too late to be of use: a message about a computer that records nothing or about a question of
your agent after a day, that a meeting is about to begin after a minute, the offer to prepare one
and that one began after five minutes, that it is over after half an hour, and that somebody said
your name after one minute. When the server ends while it is at something that you have just
pressed, the bot says afterward that it does not know how far that came, and does not do it again.

An answer or a report for which there is no network is dropped after a quarter of an hour. The bot
says so when the network is back within a day, and to which question it was, so that you ask again.

## The settings of the job

The button **Settings of the job** under Settings shows what your agent does by itself for this job,
how often in a day it looks at your work chats, and how you write, each with what it means. The
owner and the admins change it there, as on the [page](page.md#settings) and with `jobos server job
set acme`. The time zone, the description of the job and your names are set only in those two
places.

## When the bot does not answer

```
jobos server bot status acme
```

says whether it works, and if not, since when and why. The view Telegram of the page says the same.

- **The server does not run.** `jobos server autostart on` starts it now and at every login
  ([Starting at login](setup.md#starting-at-login)). `jobos server run` starts it for as long as its
  terminal stays open.
- **Telegram cannot be reached.** The server tries again by itself, at the latest after a minute.
  Where a proxy is set for the account of the server, the bot goes through it. It has to be an HTTP
  proxy: one for SOCKS does not work.
- **Another program reads the bot.** End that program, or make another bot for JobOS.
- **Telegram does not know the token any more,** because the bot was deleted or `@BotFather` gave
  it a new one. Disconnect the bot, and connect it with the token that it has now.
- **You have no role.** The bot gives strangers no answer. The owner sees you under People.

## Taking it away

```
jobos server bot disconnect acme
```

asks, and then forgets the bot, its people and its token. So does Disconnect on the page. `jobos
server changes acme` still lists what was changed of the bot. Those lines have its name, and the
number in Telegram of each person who was given a role or taken off it ([What was changed, and by
which way](page.md#what-was-changed-and-by-which-way)). What the bot has sent stays in the chats. To
delete the bot itself, send `/deletebot` to `@BotFather`. `jobos uninstall` deletes the token as
well ([Removing JobOS](install.md#removing-jobos)).
