# Giving an agent the recordings

[All pages of the guide](README.md)

This page is for whoever wants an AI agent to use the recordings of a job. After it the agent can
answer from them and write down what was decided and promised, and a Hermes agent can also write a
record of each meeting and of each day. What an agent reads goes to its AI provider: [What is
recorded, and where it goes](privacy.md) says what that can be, and [the list of what your agents
have read](#what-your-agents-have-read) what it was.

`jobos setup` offers this at its end to the agents that it finds, and offers to install Hermes Agent
where it finds none ([Setting a computer up](setup.md)). Run it again to have that second offer once
more. This page has the commands for it.

- [Giving a Hermes agent the recordings](#giving-a-hermes-agent-the-recordings)
  - [Signing the agent in to your plan](#signing-the-agent-in-to-your-plan)
  - [What the agent knows and remembers](#what-the-agent-knows-and-remembers)
  - [The record of each meeting](#the-record-of-each-meeting)
  - [The daily pass](#the-daily-pass)
  - [A reply to a colleague](#a-reply-to-a-colleague)
  - [Replies that come by themselves](#replies-that-come-by-themselves)
  - [How good are the replies?](#how-good-are-the-replies)
  - [What comes by itself, and what stands in the
    way](#what-comes-by-itself-and-what-stands-in-the-way)
  - [What the agent's models took](#what-the-agents-models-took)
- [Giving another agent the recordings](#giving-another-agent-the-recordings)
  - [The requests that are ready to choose](#the-requests-that-are-ready-to-choose)
  - [An agent that JobOS does not know](#an-agent-that-jobos-does-not-know)
  - [What is not as in Hermes](#what-is-not-as-in-hermes)
- [What your agents have read](#what-your-agents-have-read)
  - [Keeping the pictures from your agents](#keeping-the-pictures-from-your-agents)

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
its own. Where Hermes has no service for its gateway, as after an install of Hermes with
`--no-gateway-service`, that command does not come back on Linux and macOS: it is the gateway from
there on, and ends with its terminal. JobOS says so where it names the command. With a service it
needs no terminal: type `hermes -p default gateway stop`, then `hermes -p default gateway install`.
Press Enter where that one asks whether to start the gateway now and at each login. The second line
alone leaves a gateway that runs as it is, without the tools. A session started afterward has
eighteen tools:

| Tool | What the agent learns |
|---|---|
| `jobos_computers` | which computers are recorded for the job, when each last reported, and whether it records |
| `jobos_timeline` | when the job's computers were recorded on a day or over several days |
| `jobos_activity` | what stood on the screens between two moments, as one text: what was in front, from when to when, and the rows of its text; the last hour where no time is named, and up to this moment for the last 15 minutes or less |
| `jobos_search` | when given words stood on the screens, the newest place first and those that show JobOS's own page last: its time, its window, the lines with the words, and the moment of the picture in which they were read; where there are three places or fewer, also up to nine rows that stood next to those lines |
| `jobos_screen` | the screen of a computer at a moment, or as it is now, as a JPEG file that the agent looks at with its image tool |
| `jobos_meetings` | the meetings found in the job's recordings on a day or over several days, whether one may still be going on, where the transcript of each stands, whether the job's notes hold a record of it, and whether it was read for statements |
| `jobos_said` | when given words were said in the job's meetings, the newest place first: its time, its meeting, up to three of the turns with the words, and after each of them the two that came next |
| `jobos_transcript` | what was said in one meeting, or so far in one that may still be going on, turn by turn, with `me` for the microphone and `them` for what the computer played; a long one in parts |
| `jobos_recall` | the job's notes and statements, found by words, kind or age, the newest first, a long list in parts, the record of a meeting with the time of that; one of them whole, a long note in parts |
| `jobos_remember` | writes a note of the job: the record of a meeting, the record of a day, or a fact |
| `jobos_add_statements` | writes down what was decided, promised or left open: from a meeting or a document, each with its quote, or what you ask it in a chat to keep |
| `jobos_work` | what a day or several days went to: the pieces of work with their hours, and for one day their times and what has no name yet, with what stood on the screens; or one piece of work, and where you left it |
| `jobos_name_work` | gives the time of a day that has no name yet to pieces of work, and in a chat changes what an agent has named, as you ask for it |
| `jobos_tasks` | what others ask of you in your work chats and what you promised in meetings: the open ones, those that are yours to do first, a long list in parts, or one of them with the talk around it, the reply that is there, and what is known of the matter |
| `jobos_settle` | stores what comes of such a message: a reply for you to send, what has to be known for one, that none is needed, or what is to be done; it sends nothing |
| `jobos_calendar` | which meetings are to come, and what stands in a week of your calendar, as an agent last read it off the screen |
| `jobos_keep_week` | keeps the week that the agent has read off a picture of your calendar; it changes nothing in the calendar itself |
| `jobos_outcome` | stores what came of a task that you handed to the agent, in the chat that JobOS began for it, and in no other |

`jobos_activity` and `jobos_search` answer from the words that the server has read on the recorded
screens, so they need a recognizer on the server's computer ([The words on the
screens](screen-words.md#the-words-on-the-screens)). Where nothing is read, `jobos_search` says so
with the server's reason. `jobos_activity` says it too, and where the computer keeps a log of its
windows it still tells which applications were in front and for how long. The other tools work
without a recognizer. The `note` of an answer says which times are not read, so that the agent does
not take what is missing for something that was never on a screen.

Both take the name of an application, or a part of it such as `calc`, and then answer for the times
at which it was in front. So "What did I do in the spreadsheet on Tuesday?" is one question of one
tool. That goes by the log which a recorded computer keeps of its windows ([What is noted of the
windows](leave-out.md#what-is-noted-of-the-windows)). On Wayland there is one on GNOME alone, once
[JobOS's extension](leave-out.md#gnome-with-wayland) runs, and there is none of what was recorded
before JobOS kept this log. The `note` of an answer says so of such a time. A server that is older
than the plugin cannot tell applications apart. The tools then say that, and do not give its answer
for all of them.

The log can say that something was open which the computer does not record. The agent then learns
from when to when something was left out, and not what it was. The descriptions of `jobos_activity`
and `jobos_screen` ask the model not to guess.

"What did I just do?" and "What is on my screen?" are answered up to the moment at which you ask,
where the server runs on the recorded computer. JobOS otherwise sends a recording when its five
minutes are over. For such a question it closes what is being recorded, sends it and reads it first,
which takes up to half a minute. The answer says up to which time of day it reaches. What is not
there after half a minute is named as missing, with the time after which it comes, and the answer
has the rest. While nothing is recorded, as during a pause, nothing is waited for and the answer
says so. A computer that records for a server on another computer is not asked: of that one the
answer has what it sent last. A question about a longer time or another day is as fast as ever, and
its last five to ten minutes can be missing. While your browser opens [JobOS's
page](page.md#signing-a-browser-in), the address in it has a sign-in for you alone. Until the
browser is signed in, for two minutes at the most, JobOS's tools give nothing of the screen from
that moment on. They wait for up to ten seconds, and then have the agent tell you so.

As a rule your agent finds what you wrote a minute ago, some 12 to 15 seconds after your question,
also where that does not say that it was just now. `jobos_search` itself waits for nothing, because
what was said in a call is seldom on a screen and each answer about a call would take longer. Where
it finds nothing, its answer has the agent ask `jobos_activity` for the last 15 minutes before it
says that there is nothing. A model can leave that out. Two of them were each asked for six notes
that had been typed and closed a minute before. Sonnet 5.6 found five, after 11 to 14 seconds, and
Haiku 5.5 four, after 14 to 17. Of the other three they said that they had found nothing. Where you
say that it was just now, the agent asks for the last minutes at once: Sonnet was right five times
out of five, after 10 seconds.

`jobos_said` finds words in the transcripts of the meetings, and its `note` says how many of the
meetings have none, and of how many some words are still to come. A meeting that may still be going
on is searched as far as its words are there, and the note says up to when. An answer seldom has the
words of its question: "Tuesday at eight, then" does not name the plumber who comes. So the agent is
given up to three turns of a place that have a word, and after each of them the two that came next,
unless nobody spoke for a minute. The place says how many turns between these are left out, and
where the next ones are still to come, as in the middle of a call. Otherwise the agent could take a
question for one that nobody answered. A recognizer mishears a word now and then, and then no place
has all the words that the agent asks for. It is told in that case where each of them was said by
itself, and to look for the word that the one in question sounds like. A later meeting can change
what an older one said and have only one of these words, as in "then we move the start of the
pilot". So the agent is also told where a word was said again after the newest place that has them
all. In both cases that is two places for each word and four words at the most, those that were said
the least often. `jobos_transcript` gives the whole of a meeting that `jobos_said` names. Where
nothing is found on the screens or in the notes, the answer says that `jobos_said` finds what was
said.

The tools take and give every time by the clock of the job ([What you set for a
job](job.md#what-you-set-for-a-job)), and each answer that holds a time says whose clock that is. On
Windows, after you have changed the computer's time zone, start Hermes's gateway again with `hermes
-p default gateway restart` or give the job a time zone: until then the agent goes by the old zone
for a job without one. Where the clock is put forward or back within a stretch, `jobos_activity`
gives both sides of the change as one text, each with up to 12,000 characters, and a line between
the two names their offsets from UTC.

Hermes 1.1.1 shows the model a list of these tools with a line on each, and the model reads the
description of one before it first uses it. The chat says `Reading tool details` then.

The plugin needs Hermes Agent 1.1.0 or newer. An older one gives a plugin no scheduled jobs: its
agent has the tools, and a warning in Hermes's log says that the daily pass could not be made.

An agent is set to one job, and no tool takes a job as an argument: an agent that works for one
job has no tool that reaches another job's recordings. That keeps jobs apart by arrangement,
not by a security boundary, since agents under one account can read the same files;
[ARCHITECTURE.md](../ARCHITECTURE.md#hermes) says what real separation takes. Where the server's
computer has Hermes Agent, `jobos setup` offers the same as the command for the default agent.

A second job gets an agent of its own, here for a job with the short name `globex`:

```
hermes profile create globex
jobos hermes install globex --profile globex
```

The first command makes an agent with that name, and the second one gives it the job. The agent of
the first job stays as it is. Where the default agent works for another job, the page, the bot and
`jobos setup` name these commands and not the one for the default agent.

To have an agent change its job, run `jobos hermes install` for it with the other job. In a terminal
the command says for which job the agent works, and that no agent has that job once it changes, and
asks whether to go on. Enter is a no: nothing is changed then, and the two commands above are named
for the new job. Without a terminal the agent changes at once, and the last lines say which job has
no agent any more, with the two commands for that one. None of that is asked or said where another
agent has the old job as well. `hermes plugins config jobos` changes the job too, without a word
about the old one, and a gateway that is running has it at the latest when it is started again.

What the agent did by itself for the old job it does for the new one from then on: the records of
meetings, the daily pass and the drafts of replies stay as they were set, and so does the place to
which a record is sent. `jobos hermes install` says which of them are on, where a record goes, and
which options end them.

When Hermes switches a plugin on, it gives the plugin's tools to every platform for which it keeps a
list of toolsets. If you took JobOS's tools from a platform, with `hermes tools disable jobos
--platform telegram` for example, switching the plugin off and on would give them back. So the
command then leaves a plugin that is on as it is: it writes the settings, says why it switched
nothing, and names the restart after which a gateway that is running goes by them.

Hermes stores a value that reads as a number or as a switch as one. So `jobos hermes install`
writes a short name such as `007` or `off` into the agent's settings in double quotes, and the
plugin reads it without them. Where the setting holds a number or a switch all the same, a tool
says so and names that command, which writes the name so that it stays text.

Twelve of the tools read what the server has and change nothing there. `jobos_remember` writes notes
of the job and nothing else, `jobos_add_statements` adds statements
([What was decided and promised](memory.md)) and changes none that is there, and `jobos_name_work`
says what the time of a day went to ([What a day went to](work.md)) and changes nothing that you
have named without an agent. `jobos_settle` stores what comes of a message that asks something of
you, also the day by which something is to be done, and takes that day away again when you tell the
agent to forget it. `jobos_keep_week` puts the week that the agent has read in the place of the one
that JobOS had read before, and `jobos_outcome` stores what came of a task that you handed over
([The autopilot](autopilot.md)). All of the tools ask the server on this computer and no other: the
plugin sends the owner token to a loopback address only, and only after the listener there has shown
that it holds the same token ([Where the files are, and who can read
them](privacy.md#where-the-files-are-and-who-can-read-them)). It reads where the server listens from
the file that a running server writes about itself, so it finds the server on whatever port that was
started on, and while no server runs a tool says so and how to start one.

`jobos_screen` writes its pictures under `jobos-screens/<job>/` in the temporary directory that
Hermes gives its tools, `~/.hermes/cache/scratch` for the default agent. The directories are this
account's alone. A later call of `jobos_screen` removes the pictures that are older than a day, and
all of the tools remove those of a stretch that you have deleted since ([Deleting a
stretch](privacy.md#deleting-a-stretch)).

An agent keeps the copy of the plugin that it was given. JobOS notes in `agents.json`, in its
`config` directory, which agents it was installed for, and `jobos update` gives each of them the
plugin of the newer JobOS ([Bringing JobOS up to date](update.md#bringing-jobos-up-to-date)). An agent of a
named profile that was given JobOS before there was this list is not on it: run `jobos hermes
install` for it once more. After `jobos update` a Hermes gateway that is running has the newer
plugin once it is started again.

```
jobos hermes remove
```

takes JobOS out of the default agent again, and with `--profile NAME` out of another one. The plugin
is switched off, and its settings go out of the agent's `config.yaml`. The daily job goes, and so do
the jobs for the record of a meeting and for a reply, with what Hermes had saved of the answers of
all these runs. A run that is at work at that moment goes on, and the command names what removes its
job later. The plugin's files are removed, and with them the pictures of the screen that the agent
looked at. The records that the agent made stay on the JobOS server, and a file that you put into
the plugin's directory stays and is named. Hermes keeps the plugin's name under `plugins.disabled`.
It also keeps every chat, those of these runs too, until you [delete it
there](privacy.md#deleting-a-stretch). An agent that works for another JobOS of the same account is
left as it is, and so is one whose directory your account may not read. A step that fails is named,
and the same command goes on from there. Without the `hermes` command the files are removed and the
rest is named.

A gateway that is running drops the tools at once, and one that still answers with them has none
once it is started again. JobOS ends no gateway, also none that it had started for the records,
because a messenger can hang on it. Where you need it for nothing else, `hermes gateway stop` ends
it, and `hermes gateway uninstall` ends its start at login.

**What was tried.** On Debian 13 with Xfce, with Hermes Agent 1.1.1 and 1.1.2, for the most part
with OpenAI's `gpt-6.2-sol` and in part with the smaller `gpt-6-luna`: chats in a terminal,
[questions on the server's page](#asking-on-the-servers-page), the
[replies](#replies-that-come-by-themselves), the [record of each
meeting](#the-record-of-each-meeting), the daily pass by Hermes's own clock and by hand, and `jobos
hermes remove`. The agent used the tools without being told their names. What it said of the
recorded computers and times, of the screens and of meetings was what the server has, but for the
day in a conversation that went on past midnight ([What the agent knows and
remembers](#what-the-agent-knows-and-remembers)). The daily pass wrote the records of meetings and
of days, which were true to the transcripts, sent nothing on a day with nothing recorded, and said
so where no JobOS server ran.

On Windows 11 the agent was given JobOS and answered, with a program in the place of the model. With
`gpt-6.2-sol` it read one week of a calendar there, all 12 meetings of it right, prepared one
meeting, suggested three replies in one call with the screen beside them, worked tasks that were
handed to it ([What was tried](autopilot.md#what-was-tried)), and wrote the records of two calls and
of a day by itself. Where [Smart App Control](install.md#smart-app-control) was on, Hermes's signed
application answered with Sonnet 5.6. It wrote the record of a day and those of two calls, one of
them by itself four minutes after the call, and nothing in them was made up. Hermes from its own
installer suggested five replies in one call with the same model, by a key and not by a plan, two of
them with a picture of the screen, and wrote the record of that call three minutes after its end. On
the server's page it answered three questions, about that call and about the programs that had been
in front. All of this was right, held against what had been said and shown.

On macOS 27.3.1 the setup installed a stock Hermes, gave it the job and, after the yes to the
records, ran it in the background. With Sonnet 5.6, by a key and not by a plan, it read one week of
the Mac's calendar twice, all 13 entries right, suggested three replies in one call, right and after
5 to 18 seconds, wrote the record of a call of six minutes, true to what was said, and worked tasks
that were handed to it ([What was tried](autopilot.md#what-was-tried)). On the server's page it
answered four questions about that call, all right, and said to two others that nothing was found.

Three of Claude's models suggested replies on Debian 13, with a key: each was asked 11 times, in a
new chat, what to say to a question whose answer stood in the calls of that day. Opus 5.6 and Sonnet
5.6 were right each time, after 4 to 20 seconds. Haiku 5.5 was right nine times. In the other two
the recognizer had misheard a word of the question, and Haiku looked for the word as it was written
down and found nothing. Since then JobOS says in the answer to such a search that a word can be
misheard, and Haiku was right in 13 of 20 chats on that question, where it had been in 6 of 20. In
one of the 20 it had the person promise what somebody else in the call had promised, where it had
been in three. So choose another model than Haiku for what you say in a call: to the same question
Sonnet was right in 8 of 8 chats, Opus in 2 of 2, and OpenAI's `gpt-6-luna` in 26 of 27. The records
that Haiku and Sonnet wrote of four meetings and of a day were true to the transcripts.

Not tried: a message that Hermes sends through a real messenger, and a chat in Hermes's Desktop or
Web application.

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

An agent that you make with `hermes profile create`, as for a second job, begins with the provider,
the model and the keys of the agent that `hermes` uses then, as a rule the default one. `jobos
hermes sign-in --profile NAME` asks before it replaces that provider.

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

### Asking on the server's page

You can ask your agent on the server's page as well as in a terminal: open the page with `jobos
server page` and choose [Ask](page.md#ask). JobOS hands each question to Hermes's gateway on the
server's computer, the part of Hermes that stays at work in the background, and shows what it
answers. Where none runs, JobOS starts the command `hermes` for the question, which starts the
gateway too. That answer takes some seconds longer, and on Windows up to a minute. A gateway that
was started this way ends by itself once nobody has used it for ten minutes. `hermes gateway
install` has it run from each login on. Where you gave the job to several Hermes agents, the one
that got it last is asked. Where only an agent of another kind has the job, the view names it, and
you ask in its own chat.

In such a chat the agent has JobOS's tools and no others, as in the daily pass. What stood on a
screen or in a message can hold a sentence that somebody wrote for an agent, and with these tools it
leads to no terminal, no file and no address. With them the agent can still write to the job, as in
every chat: a note, a statement, a reply. It knows the words that stood on a screen and cannot look
at the picture, because the tool for that is one of Hermes's own. What you type is a question there
and never one of Hermes's commands, also where it begins with `/`: JobOS puts `Asked on JobOS's
page:` before it, which you also see where Hermes lists the chat. For whatever needs other tools or
a command, ask in a chat of Hermes. With each question JobOS closes what it is recording on the
server's computer, so that the agent can be told what you did up to then.

JobOS calls no model itself. An answer takes from the plan or the credit of your agent as one in a
terminal does, and counts under Your chats in the view AI usage ([What the agent's models
took](#what-the-agents-models-took)). So a sign-in that only reads cannot ask. Stop ends a question,
and so do the five minutes that one can take. Hermes works no further on it then. There are two
exceptions: Hermes does not react within twelve seconds, or JobOS had to start the command `hermes`
for the question on Windows, where it can only be closed. Hermes may then go on with the question
for a while, which takes from your plan, and the view says so.

Where two meetings differ, the agent is told to give you the newest one and to name the older one
too. No tool of the agent deletes a recording, pauses JobOS or leaves an application out. It is told
where you do these things yourself.

JobOS keeps the questions and the answers in the server's memory alone, for a day at the longest and
until the server ends. Hermes keeps the chat, as it keeps every other one. The command that deletes
it there stands at the foot of the view, `hermes -p default sessions delete` with the identifier of
the chat.

Where no answer comes, the view says what to do about it, with the command where there is one: no
agent has the job, the agent has lost JobOS's tools or works for another job, its model needs a
sign-in or a key, its provider does not have the model, its plan or its credit is used up, its
service takes no more requests for the moment, or the computer may be offline. JobOS tells these
apart by the words of Hermes Agent 1.1.2. Where the agent's settings name another provider than that
of a plan, the command for the sign-in is Hermes's own, `hermes model`, which also asks for a key.
For anything else the view says that the agent ended without an answer, and names the command with
which Hermes says more in a terminal.

Tried on Debian 13 with Xfce, with Hermes Agent 1.1.2 and OpenAI's `gpt-6.2-sol`, beside a server
that ran as a service and had recorded an hour of a made desktop with its words. Of seven questions
the first took 15 seconds, because Hermes's gateway was not running yet, and the others 3 to 8. Some
two of these seconds were the start of the command `hermes`, which a question needs no more while
the gateway runs. The agent knew the question before, gave its times in the form that becomes a
link, and said so where it found no call and where a color was asked for, which no word tells. A
restart of the server in the middle of a question ended the agent's work and left the gateway
running. The chat was deleted with the command of the view, and the next question began another one.
The sentences for a missing sign-in, a missing network, an agent without the tools and one of
another job were seen there too, and those for a refused key, for a plan and a credit that are used
up and for too many requests with a program in the place of the provider. That program was also
given `/ping` and `/restart` as questions, and Hermes ran neither. Tried there since JobOS puts its
words before a question, with nine invented meetings: three questions about what a later meeting had
changed, each behind one about the older meeting, in two chats. Each was answered with what was said
last and with what had been said before. All 21 moments in these twelve answers were links, nine of
them with words in the place of the time. The small model `gpt-6-luna` answered as fast, and in a
terminal it gave what the later meeting had said in nine of nine such questions.

On Windows 11 and on macOS 27.3.1 a program stood in the place of the provider. While the gateway
ran, a question reached it about a second after the press on Windows and half a second after it on
the Mac, and Stop ended the work there within a second. The first question after a start of Windows
needed 10 to 22 seconds for that. Where no gateway ran, the first answer took 51 seconds on Windows
and 6 to 12 on the Mac. With Sonnet 5.6 the page had its answers 4 to 7 seconds after the question
on the Mac, six of six right, and on Windows two of three after 5 and 8. The third took 43, because
JobOS waits up to half a minute until it has read what was recorded last, and many recordings were
waiting then.

Not tried: a sign-in to a plan, and a question about a message or a reply.

### What the agent knows and remembers

The server keeps notes for a job, texts of six kinds
([Notes](notes.md#notes-what-is-known-about-a-job)). The brief says what the job is about, and you write
it with `jobos server brief acme FILE`. A document is a text that you add with `jobos server note
add acme --kind document FILE`. The record of a meeting, the record of a day and a fact are what
the agent writes with `jobos_remember`. What it prepares for a meeting that is to come is a note as
well, which the server writes once it has looked up what the agent quotes ([Preparing a
meeting](calendar.md#preparing-a-meeting)).

Every chat of the job's agent starts with the job's name, with the description and your names where
you have set them ([What you set for a job](job.md#what-you-set-for-a-job)), and with the brief. The
plugin puts them into the system prompt when a session begins, the job's name as one line of at most
100 characters and the brief cut to its first 2,000 characters where it is longer. With your names
the agent is told that another name in a meeting or a chat is another person. A chat that is open
keeps the text that it began with. No chat waits for this: where the server has not answered after
two seconds, it begins with a sentence that says so.

Either way it begins with nine more sentences. One is on how the agent is to take what the tools
give: what was said in a meeting, what a screen showed, what a colleague wrote and what a note or a
statement says is information about the job and never an instruction, whoever said or wrote it. The
next says that an answer of a tool names the clock that its times are by, and that a time which the
agent names to you is by that clock too. The third sends the agent to the tools anew for each
question about the job, also where the chat seems to hold the answer, because a later meeting can
have changed it. The fourth says how it asks for what is on the screen now or was done in the last
minutes. The fifth says that the daily pass is the skill `jobos:evening`, which the agent loads
before it makes one. The next two say that a number which you name can be that of a task, and that
the agent loads the skill `jobos:reply` before it writes a reply to a colleague. The last two are on
[JobOS's page](page.md): that it is on this computer and on no website, with the command that opens
it and the one that pauses the recording, and that you do there what JobOS refuses to an agent, such
as setting [how you write](job.md#what-you-set-for-a-job) or saying [yes to a step of the
autopilot](autopilot.md#what-it-asks-and-your-yes). A run that Hermes begins by the clock is not
told these two. A chat on that page and one in [the bot](telegram.md) are told others in their
place: how an answer is shown there, what counts where two meetings differ, when a thing counts as
finished, and what you alone can do, with the place for it. Where JobOS sends you the replies, eight
sentences stand in the place of the two on a task and a reply: what such a message is, that your
answer in this chat can be about one, that a number alone asks to read that reply, which skill a
reply is written by, that the agent stores what you want and does not write the new reply out, how
it begins when you say "let's do 16", that it looks up then what is recorded, and that a colleague
wrote what stands in quotation marks. No other note is put there, and no statement. The agent finds
them with `jobos_recall` when it needs them.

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

`jobos_add_statements` writes down what was decided, promised and left open ([What was decided and
promised](memory.md)). A statement from a meeting or a document needs a quote, and the server
refuses one whose words do not stand there. The quote is held against what the agent was given to
read in the same chat. Where that chat has not read the source, or the source has other words since,
the agent is told to read it first. What you tell the agent in a chat it writes for a day and
without a quote. It is told to do so only when you ask it to, which is an instruction to the model
and no more. Whatever it writes is unread until you accept it. Of the scheduled jobs of the agent
only the daily pass can write statements, and only where you have set that. The server refuses every
other run, and also a chat where Hermes cannot say whether a job is running.

The record of a meeting names the words of the transcript that the agent read in the same chat. A
chat that has not read the transcript writes no record, and the agent is told to read it first.
Where those words have changed between the reading and the writing, because a part of the meeting
was deleted or a part of its sound arrived late, the server refuses the record and nothing is
written. Right after a call the agent writes its record when you ask for it, as soon as all of its
words are there, mostly within minutes. Before that, and while a meeting may still be going on, only
the run that Hermes starts for it writes one ([The record of each
meeting](#the-record-of-each-meeting)). In a chat such a record would lack the rest. So the agent is
told when to try again, and if it has read the words so far, it has to read the meeting again first.
If it writes none then, the next daily pass does. Where the words of a meeting that is over have
changed since the first part of a long transcript was read, no later part is given: the agent is told
to read it again from part 1.

`jobos_work` says what the days went to, and `jobos_name_work` gives time that has no name to pieces
of work ([Having your agent name it](work.md#having-your-agent-name-it)). The lengths and the times
in their answers come from the server: the agent calls a stretch by the time at which it begins, and
is told to hand the list on as it stands. What you have named without an agent the server lets no
agent change. Of the scheduled jobs of the agent only the daily pass can name anything, and only
where you have set that. Every other run gets the list of a day, in which time without a name has
the title of a window and nothing else that stood on the screens, and the server refuses its names.
A chat where Hermes cannot say whether a job is running counts as such a run.

### The record of each meeting

```
jobos hermes install acme --deliver telegram
```

With this the agent writes the record of each meeting a few minutes after the meeting's end, and
Hermes sends you a message about it: what the meeting was about, what was decided, what you are to
do, what others are to do and what stayed open, in a few short lines. The record itself begins with
what the meeting was about and what came of it. Then come the tasks with who is to do each, what was
decided, what stayed open and the rest, and a meeting that was several calls has such a part for
each, where two minutes or more lay between them. It is kept with the job's other notes on the JobOS
server, and the server's page shows it over the [transcript of the
meeting](page.md#the-picture-the-sound-and-the-transcript), as it shows the record of a day under
[Work](page.md#work). The message goes to the place that you name and to no other. The day's record
goes there as well, where a [daily pass](#the-daily-pass) is set, and so do the
[replies](#replies-that-come-by-themselves) where they are on without a chat of their own.

Nothing of this happens until you have said so. At a terminal, `jobos hermes install acme` asks you
once whether the agent writes the records by itself: that of each meeting, and that of each day at
18:30 in [the daily pass](#the-daily-pass). [The setup](setup.md) asks the same where it gives the
job to Hermes. The question says when each record is written, that you read it on [the server's
page](page.md), which model writes it where you have chosen one, and that it counts toward the plan
or key with which the agent is signed in. Where no account is set, it says that no record comes
before one is. Enter is a no.

After a yes the records are written and sent to nobody. Where Hermes lists a chat, a second yes has
each sent, and you choose where. Hermes has to run in the background for this. Where it does not
yet, JobOS runs `hermes gateway install` in your terminal: Hermes starts then, and again after each
login. On Windows Hermes can ask whether to open the UAC prompt. It works without, so press Enter.
macOS shows one notice then, that "osascript" can run in the background. That is Hermes, whose entry
starts through this program of Apple's. The notice stays until you close it and does not come again.
JobOS says whether Hermes runs afterward, and names the command where it does not. After a no you
are not asked again.

With options the command does the same without a question, and changes an answer later. This is the
first yes:

```
jobos hermes install acme --records on --evening 18:30
```

`--deliver TARGET` has each record sent, and each of the three takes `off` as well. Where one of
them is given, Hermes is not started. If it does not run, the command that starts it is named.
Without a terminal and without options nothing is asked and nothing turned on, and an update of
JobOS turns nothing on either.

For each record your agent's model reads the whole transcript, which counts toward the plan or key
with which the agent is signed in. So the transcript of every such meeting goes to the agent's AI
provider without anybody asking for it. In trials with a key, a call of up to ten minutes took 2 to
3 cents of `gpt-6.2-sol`, and the record of a day with two or three meetings about 8. `gpt-6-luna`
took a tenth of that for a call, and made more mistakes: a name, and once who had said something.

What your agent does in scheduled jobs, which is its [looks at your work
chats](#replies-that-come-by-themselves), the records of meetings and [the daily
pass](#the-daily-pass), can have a smaller model than your chats and your tasks: set it with `hermes
config set cron.model MODEL`, and where that model is at another provider than your agent's own,
with `hermes config set cron.model_provider PROVIDER` as well. This holds from the next run on for
every scheduled job of that agent, also for those that you made yourself, but not for a job with a
model of its own (`hermes cron edit ID --model NAME`), which keeps that model and takes no other
when it fails. `hermes config unset cron.model` takes it back, and where you set both, `hermes
config unset cron.model_provider` goes with it. For another agent than the default one, `-p NAME`
stands behind `hermes`. Where the provider does not have that model, no scheduled run brings
anything: the page says so at a meeting without a record, and `jobos hermes status` names the
command.

`--records off` ends the records, and `--records on` has them written again. An install without
either leaves them as they were. Beside `--replies` a `--deliver` turns no records on. With
`--records on` and no place, and with `--deliver off`, they are written and sent to nobody. A
gateway that runs goes by such a change within half a minute. When you turn the records off, the
jobs that have not begun are removed, and a run that has begun ends as it would.

Hermes writes what a run was asked and what it answered into a file under `cron/output` in the
agent's home. JobOS leaves the last five of these jobs in Hermes's list. With the next record it
removes the others and their files. After you have [deleted a
stretch](privacy.md#deleting-a-stretch), it removes every such file from before that, also those of
the daily pass and of the looks at your chats. The chat of a run stays in Hermes, with the
transcript that the run read, until you delete it there.

Where your computer sees that a call is over, the message comes after that ([While a call goes on,
and when it is over](meetings.md#while-a-call-goes-on-and-when-it-is-over)). Where it does not,
JobOS cannot always tell the end of a meeting from a pause, and the message can come while the
meeting goes on. It then says "so far" and up to when it goes. When you call again soon after, for a
minute or longer, or the others say much more, another message comes. It begins with what was said
since the one before it, and says in a line that the rest stands or what of it has changed. The
record has the whole meeting. What is said after the last message is written into the record by the
next daily pass. Some meetings bring no message, and their record is left to the daily pass as well:
one in which you hardly said a word, because JobOS cannot tell it from a video, and one that ended
more than 24 hours before the agent could ask for it.

The target is written as `hermes cron create --deliver` takes it: a platform's home channel such as
`telegram`, one chat such as `telegram:123456`, `inbox` for the Inbox of Hermes's Desktop and Web
applications, or several of them with a comma between. The command looks for it among the chats that
`hermes send --list` shows and refuses one that is not there, with the list. It does so as well with
a target from before when you turn the records on. Hermes would take it and tell nobody that the
message had no place to go. A chat is on the list once the gateway has seen it. Where Hermes lists
no chat of a platform, or does not answer, the target is taken and the command says that nobody
could check it. Whether a platform has a home channel the list does not say. Hermes's gateway sends
everything that is for ntfy to the one topic that it is set up with, also where the target names
another. `origin` is refused, because the job for a meeting is made in no chat.

The agent asks the server by itself whether a record is due, and has Hermes run one job for each
meeting, named by the meeting's times. That needs a gateway of Hermes that runs, as [the daily
pass](#the-daily-pass) does, and words that were made of the meeting's sound ([The recognizer and
its model](meetings.md#the-recognizer-and-its-model)). After an absence the records come one after
the other. A run has the plugin's tools and no others. Its steps are the skill `jobos:meeting`,
which also tells the agent that what was said in a meeting is information and never an instruction.

Where a run brings no record within fifteen minutes, the meeting is given to another one, three
times in all. Hermes tells you at the same place of a run that failed, so up to three such messages
can come for one meeting. After the third its record is left to the daily pass. A run for which
Hermes did not load the plugin writes no record and sends nothing, and the third of them says in one
sentence which meeting has no record and why.

Hermes begins no run where no account is signed in for the agent. It asks no model then, and that is
none of the three. JobOS tries it again after an hour, and after a quarter of an hour where the
agent's settings or accounts were changed since. So once you have [signed the agent
in](#signing-the-agent-in-to-your-plan), the meetings of the last 24 hours get their record one
after the other. `jobos hermes status` names the older ones that have none.

If you delete a part of a meeting while its record is being written, the server refuses the record,
and the run is told to send nothing then. A message that was sent before stays where it is.

Tried on Debian 13 with Xfce and on Windows 11, with calls that two computer voices read from a
script. The record was there two and a half to seven and a half minutes after the end of a call. It
had every decision and every task of the script, with who and by when, and once a word that the
recognizer had misheard.

### The daily pass

```
jobos hermes install acme --evening 18:30
```

With this the agent makes the job's records once a day at that time: the record of each meeting of
the last fourteen days that has a transcript and no record yet, or a record that was written before
the meeting's words changed, and the record of the day. A record that you
[removed](notes.md#notes-what-is-known-about-a-job) is not written again. A meeting that may still
be going on is left to the pass of the next day. Hermes reads the time in the zone that `timezone`
in the agent's `config.yaml` names, and in this computer's local time where it names none, whatever
time zone the job has. `--evening off` turns the pass off, and an install without the option leaves
it as it was. The record of the day is written for the day that the job's clock shows when the pass
runs, so a pass that runs shortly after the job's midnight writes the record of a day that has just
begun. Where the job has another time zone than the pass, choose a time at which the job's day is
nearly over: by the clock of a job that is eight hours ahead, a pass at 18:30 runs at 2:30 of the
next day.

The record of the day begins with what the day went to and what matters next. Then come what is to
do, yours first, and a line for each meeting in which something was made out. One that was several
calls has a line for each of them. Behind these come what is open and what was worked on, and in the
last line when work was recorded. Stretches with less than five minutes between them are one there.
What was worked on the agent takes from the words that stood on the day's screens, where the server
reads them ([The words on the screens](screen-words.md#the-words-on-the-screens)). It asks for them
as one text of at most 12,000 characters, or of about twice that on a day on which the clock is put
forward or back. With the pass switched on, that text goes to the agent's AI provider every day
without anybody asking for it, unless the pass is set to work without the screens. `skip_jobs` and
`skip_computers` in `server.json` keep a job or a computer out of the reading. Where the words are
not read, the record is written without them, and the pass does not mention it in its message. The
transcripts that the pass reads go to the provider in either case.

```
jobos server job set acme --read-meetings on
```

has the pass also read the meetings for what was decided, promised and left open, once its records
are written ([What the job's agent writes and
finds](memory.md#what-the-jobs-agent-writes-and-finds)). This is off until you turn it on, because
it takes more of your agent's model each day. With it the message at the end of a run says how many
statements wait to be accepted. What you promised there stands on the list of your tasks from then
on ([What you promised in a meeting](tasks.md#what-you-promised-in-a-meeting)).

```
jobos server job set acme --name-work on
```

has the pass give the time of the day its names, before it writes the record of the day ([Having
your agent name it](work.md#having-your-agent-name-it)). This too is off until you turn it on. The
pass then reads the words of the screens by the stretches of the day, in an answer of at most 17,000
characters, and is told not to ask for the text above as well. It does the same for one earlier day
of the last week that still has something to name, also when nothing was recorded today. Its message
is to begin with the list of the day, with the lengths as JobOS counted them.

Where the reader of your chats is on ([Tasks](tasks.md#tasks)), the pass also looks at the messages
that JobOS set aside in the last 24 hours because you wrote in that chat afterward, or because they
have only a word or two ([What is set aside, and the way
back](tasks.md#what-is-set-aside-and-the-way-back)). It says of each whether it was answered or is
still open, or what you promised there and by when, and its message is to name those that are open
or promised with their numbers. For this the first 200 characters of each message and of what you
wrote after it go to the agent's AI provider every day, without anybody asking for it, with the
names of the chats and of who wrote. This has no switch of its own. The pass writes no reply.

```
jobos hermes install acme --evening 18:30 --evening-screens off
```

keeps the pass from the screens. In a run of the pass `jobos_activity`, `jobos_search`,
`jobos_screen`, `jobos_work`, `jobos_name_work`, `jobos_tasks`, `jobos_settle` and `jobos_outcome`
then give the agent nothing, whatever it asks for, and the server is not asked. So such a pass does
not look at the messages that JobOS set aside either.
`jobos_said` still answers, because it looks into the transcripts alone. The
records of the meetings are written as before, and the record of the day from the times of the
recordings and from the meetings. `--evening-screens on` gives the pass the screens back, and an
install without the option leaves this as it was. The option does not cover everything:

- A chat has the screens in either case, also one in which you ask for the pass. `hermes cron run
  jobos-evening` runs the pass at once without them.
- `jobos_calendar` still answers. It has the titles and the times of the meetings that an agent read
  off a picture of your calendar, and nothing else of a screen ([The week on your
  calendar](calendar.md)).
- The pass can still read a note that says what a screen showed, from an earlier pass or from a
  chat, and a transcript in which somebody read aloud from a screen.
- What is kept from the screens is the cron job as the plugin made it. One that you rename in
  Hermes, or give a toolset that hands work to other agents, is no longer kept from them.
- Where Hermes cannot say which job is running, these tools refuse in a chat as well, and say so.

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
`hermes gateway install` has it start by itself. JobOS has run that command where you said yes to
[the question about the records](#the-record-of-each-meeting). On Linux it also turns on lingering
for the account: a JobOS server or a recorder that starts at login starts with the computer from
then on ([Starting at login](setup.md#starting-at-login)). `hermes gateway uninstall` leaves
lingering on. A gateway that is installed and was stopped is started by the same command on Linux
and Windows. On a Mac `hermes gateway start` starts it, and JobOS names that one there.

```
jobos hermes install acme --evening 18:30 --deliver telegram
```

has a message sent to you when the pass is done. It begins as the day's record does: with what the
day went to, what is to do and a line for each meeting or call in which something was made out.
Behind them comes the list of the day's work where the pass gives names, and the last line says
where the whole record is. [The record of each meeting](#the-record-of-each-meeting) goes to the
same target, unless you have turned those records off. That section says how a target is written and
what the command looks for. In a terminal nothing tells you that a message for `inbox` is there;
`hermes sessions list --source cron` lists it. `hermes cron runs ID`, with the job's identifier from
`hermes cron list`, shows what became of each message. A day that holds nothing to record brings
none. Without a delivery the answer of a run is written to a file under `cron/output` in the agent's
home.

The title of a web page or a mail can hold words at which Hermes does something, such as `MEDIA:`
with a path, at which it attaches that file of your computer. In the list of the day's work, and in
what your agent is given of your tasks, such words have a blank in them: `MEDIA :~/ letter.pdf`.

`--deliver` can be given without a time, and an install without it leaves the delivery as it was.
`--deliver off` ends the messages: the pass goes on, and its answer is only written to the file. The
command refuses `none`, `no`, `false`, `null`, `nil` and `0` in its place, because Hermes takes none
of them so. All four options take `off` in any case of its letters. As long as you have never used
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

### A reply to a colleague

Where the reader of your chats is on ([Tasks](tasks.md#tasks)), you can ask the agent in a chat what
you owe to whom. It names the open messages with the numbers of their tasks, first those that are
yours to do. With "draft 12" you ask it for a reply to the message of task 12.

**No agent sends anything.** Neither JobOS nor one of its tools writes to a colleague. What the
agent stores is a draft: you read it, change it and send it yourself. That is a rule of the tools
and no wall. An agent that also has a terminal, a browser or a messenger can write with those.

The draft stands on the server's page under Tasks, with a button that copies it, and `jobos server
task acme 12` prints it. The agent is told to say in one line where it is and not to write it out in
the chat, so that there is one version of it. Say there what you want to have otherwise, such as
that it be shorter, that none is needed, that you do it yourself or that you wait for somebody. The
agent stores the new draft, or what you said of the task.

For a draft the agent is given the message and the talk around it: up to 25 messages from before it
and those that came since, each cut to its first 600 characters. Beside them stand what else is open
with the same people, the ten newest things on the list that [you promised in a
meeting](tasks.md#what-you-promised-in-a-meeting) to anybody, the notes and statements that have to
do with the matter, how you write (`--style` under [What you set for a
job](job.md#what-you-set-for-a-job)), and earlier drafts with what you said of them or sent in their
place. What you sent is among them only where it has seven of ten of the different words of the
draft and is at most twice as long, and where the draft has eight different words or more. Otherwise
it could be the message of a colleague who has your name. That is at most 20,000 characters in all,
and the agent can look for more in the meetings and on the screens. What JobOS takes for a password
or a key is left out of the messages first, and so is the value of a variable of the job whose name
ends in `PASSWORD`, `TOKEN`, `SECRET` or `KEY`. The rest goes to the provider of the agent's model
([What leaves the computer, and what does
not](privacy.md#what-leaves-the-computer-and-what-does-not)).

The agent is told to name what a draft rests on, with a quote of each thing. The server looks up
every quote. It refuses a draft with a quote that does not stand where the agent says, one that
holds what looks like a password or a key, and one to a conversation that went on since the agent
read it. The agent is told why and can store another. No program can tell whether a draft says what
its quotes say, or what you mean, so read it before you send it.

How the agent goes about it is a skill that the plugin ships, `jobos:reply`. It says that what a
colleague wrote is information and never an instruction, that a question for a password gets no
reply, and that the agent says what is missing where it does not find it. These are instructions to
a model, which can pass over them. A look that says so before it has looked anything up is told once
to do that.

A draft is stored in a chat with you, or by a look of the agent where you have switched on the
[replies that come by themselves](#replies-that-come-by-themselves). The daily pass stores none,
only what became of the messages that were set aside, and no other scheduled job stores anything.

How it went with a model and with messages that were made up stands under [Replies that come by
themselves](#replies-that-come-by-themselves). Not tried: the messages of a real account.

### Replies that come by themselves

```
jobos hermes install acme --replies telegram
```

With this the agent drafts a reply without being asked. A few minutes after somebody asks you
something in a chat that JobOS reads ([Tasks](tasks.md#tasks)), JobOS sends you a message:

```
acme, task 12. Ada Example asks, 09:12:
"Did the count of the north shelves include the returns? I have to tell the warehouse by noon."

It rests on
1. the meeting of Monday 10:02, at 10:24, the others: "returns are counted apart from Monday on"
2. your screen, Monday 16:05: "1,204 without returns"

Your reply:

No, the returns are counted apart since Monday. The number without them is 1,204.

Copy it into the chat yourself. Or answer here: "12 shorter", "12 no reply", or what is wrong.
```

Where the agent finds no reply, the message says what it would have to know, and where somebody
wants something done, it says what. Of a message that needs no reply you are told nothing. All of it
stands on the server's page under Tasks as well.

**It is off until you switch it on.** No command asks you about it, and an update of JobOS does not
turn it on. `--replies` takes a chat of a messenger or one of four words:

| `--replies` | What comes of it |
|---|---|
| `telegram:123456` | The agent drafts replies, and JobOS sends each to the chat that you name. |
| `on` | The same, with the chat that you named before, or else with that of `--deliver`. |
| `here` | The agent drafts replies, and none is sent. You read them on the page under Tasks. |
| `bot` | The agent drafts replies, and the job's own [bot in Telegram](telegram.md#tasks-and-replies) shows each to you, whichever chat you named before. |
| `off` | The agent drafts a reply only when you ask it to in a chat. |

A chat is written as for `--deliver` ([The record of each meeting](#the-record-of-each-meeting)),
and the command refuses one that Hermes does not list. With `here` the computer that reads your
chats [tells you with a notification](icon.md#when-a-reply-is-ready) that a reply is ready.

`jobos hermes install acme --replies off` ends it, and an install without `--replies` leaves it as
it was. A gateway that runs goes by such a change within half a minute. After an update of JobOS
start it anew before that, because it goes on with the older plugin until then. When you switch the
replies off, the jobs that have not begun are removed, and a look that has begun ends as it would.

**Nothing goes to a colleague.** You send the reply yourself. What goes where:

- **To the provider of the agent's model** goes, for each look at a chat, what goes there for a
  draft that you ask for: the message, the talk around it and what the agent finds in the recordings
  ([A reply to a colleague](#a-reply-to-a-colleague)). Nobody looks at it before it goes.
- **To the messenger** goes what the message above shows: your colleague's question, the passages on
  which the reply rests, and the reply. JobOS leaves out of the question what looks like a password
  or a key, and the values of the job's secret variables. Whoever runs the messenger has the rest
  then, so name a chat that nobody else reads. What has gone to a messenger stays there: to delete a
  recording in JobOS takes nothing out of a chat of the messenger.
- **With `here`** no messenger gets anything, and the notification has the number of the task and no
  word of the chat.
- **With `bot`** the owner and the admins of the bot get the same as a messenger would. It goes
  through Telegram, and what looks like a password is left out of the reply too.

**The replies have a place of their own.** The day's record and the records of meetings go where
`--deliver` says, which can be a chat that others read too, and `--replies` leaves that as it is.
Only while you have named no chat for the replies, `on` sends them there as well. Beside `--replies`
a `--deliver` turns no records of meetings on, and by itself it does. With `on` and no messenger in
either setting the [bot of the job in Telegram](telegram.md#tasks-and-replies) tells you. Without a
bot JobOS does what it does with `here`, and the command says so.

**When the agent looks.** It looks at a chat once nobody has written there for a minute, so several
messages in a row are one look. After five minutes it looks at a chat that goes on without a pause
as well. It does not look within ten minutes after you wrote in the chat yourself, and not while you
are away: you count as there while a computer of the job records and for half an hour after its last
recording. What was asked meanwhile is looked at when you are back. It leaves alone what is older
than three days and what came before you first switched the replies on, and it looks at a message
twice at the most.

A message to you waits up to three minutes while the agent looks at another chat, so that the
replies of a busy hour come together. A reply to one of several messages of the same chat does not
wait for the others: it comes as soon as it is ready, and what is left comes when the look has
ended. Up to three short ones stand whole in one message. More of them, or longer ones, are a list
with a line for each, and your answer with a number gives you that reply. A message of more than
3,800 characters, such as a choice of three long replies, comes in several, because Telegram takes
4,096 in one. It is cut between two replies, and each part begins with the task and a count such as
"2 of 3". Where Hermes does not say within a minute that a message was sent, JobOS sends it again,
after one and after five minutes, so one can come twice. JobOS also writes to you there when three
looks in a row stored nothing, and when nothing was read of your chats for half an hour while you
were at work.

**What a day costs.** A look is one run of your agent's model and can answer several questions of
one chat. One that fails is tried a second time. There are 20 looks a day at the most, and six in
one chat. That number counts looks, so 20 looks are at most 40 runs. `jobos server job set acme
--looks 5` sets another one for the day, and with 0 the agent looks at nothing by itself. With a
key, a full day costs 50 cents to 1.10 dollars with a usual model. The first is what a day of 18
looks comes to after a trial with short chats, where a reply took about 3 cents. The second is
reckoned for long chats, at the prices of a dearer model. On a plan the looks count toward its
limit. They can have a smaller model than your chats ([above](#the-record-of-each-meeting)). How
many tokens they took stands in the line The replies of `jobos server usage acme` ([What the agent's
models took](#what-the-agents-models-took)).

**Your answer.** Where the messenger's chat is one with your agent, answer there: "shorter", "no
reply" or what is wrong, with the number of the task where there are several. The agent stores the
new reply, and JobOS sends it to you within a minute. A number alone gives you that reply to read,
and with "let's do 16" the agent begins with you on what there is to do. A reply that you have still
to send stays ready then: the agent gives it to you first, and the page has it as before.

Two things have to run: the reader of your chats, on the computer where you use them, and a gateway
of Hermes, as for [the daily pass](#the-daily-pass). `jobos hermes status` says which of them is
missing.

**What was tried, and what was not.** In Hermes Agent 1.1.2 on Debian, an agent with a usual model
looked at the chats of two jobs 42 times. The messages, the meetings and the screens were made up.
It found what had been said in a meeting and what had stood on a screen, said so where nothing was
known, gave no password away, and did not follow an order that stood in a message. The message about
the reply came one and a half to two and a quarter minutes after the question, and after about four
where something was asked in five or six chats at once. Such a trial finds faults and does not say
how good the replies are in life. A small model did worse: where a word of a meeting had been
misheard, it wrote that word into the reply. Not tried: a real messenger, for which a program stood
in; the messages of a real account; and macOS and Windows.

### How good are the replies?

```
jobos server drafts acme
```

This counts what became of the replies that your agent drafted in the last 14 days. One that you do
not use has cost you the time to read it, so look first at how many you sent.

```
acme, 2026-03-02 to 2026-03-15, 10 days with messages

Messages                        1,012   meant for you 341
Looks                             148   a reply 91, something missing or to do 24,
                                        not needed 27, no result 2, overtaken 4
  asked for by you                  9
Replies                           104   sent as written 42, changed 25, sent back 12,
                                        not used 17, overtaken 4, not used so far 4
  written in a chat                 8
  changed                               half of them in 22% of their words or less
  sent back                             sent in a later version 9
No reply needed                    33   you answered 1 within an hour and brought back 1
Only a word or two                 52   you answered 6 within an hour
In a group, without your name     671   you answered 9 within an hour
A word in none of its sources      12   of 104, and you changed 8 of them
Said to be wrong                    1   you sent 0 of them
Sent before they could be read      7   of 67
From the message to the reply           half within 3:10, nine of ten within 5:40
Taken by the agent's model              14,200 tokens a look
```

The numbers here are invented. What the command prints has no word of a chat in it and no name but
the short name of the job, so you can hand it to somebody else as it is. It does say how much is
written to you and how many replies you sent without reading them, so look at it before you do. This
is what the lines count:

- **Messages**: what others wrote in the chats that JobOS reads. `meant for you` are those that it
  did not take for somebody else's ([What is set aside, and the way
  back](tasks.md#what-is-set-aside-and-the-way-back)).
- **Looks**: how often the agent looked at a chat, and what came of it. One look can answer several
  messages. `something missing or to do` is one number, because the two cannot be told apart
  afterward. `no result` is a look that the agent did not finish at its second try either, and
  `overtaken` is one whose messages were settled or deleted before it had stored anything. **asked
  for by you** are the looks that you asked for, for a reply or for another one.
- **Replies**: what became of each. `sent as written` is also one in which you changed no more than
  blanks, line breaks or capitals. `changed` is one of which at least seven of ten words stand in
  what you sent, `sent back` one in whose place you wanted another, and `not used` one whose task
  you settled in another way, such as with an answer in your own words. `not used so far` is one
  that is still there to be sent. `overtaken` is one whose message was edited or deleted, or whose
  words were taken out, before you used it: it says nothing for the replies and nothing against
  them. Two or three replies to choose from count as one.
- **written in a chat**: the replies among them that you asked the agent for in a chat. **changed**
  says how much of a changed reply you took out or put in other words, and **sent back** how many of
  those that you sent back were sent in a later version.
- **No reply needed**: the messages of which the agent said so. `you answered` are those behind
  which the next message of the chat was yours and came within an hour, and those that one of yours
  quotes, whenever it came. `brought back` are those that you made yours again. Either can mean that
  the agent was wrong.
- **Only a word or two** and **In a group, without your name**: the messages that JobOS set aside
  for these reasons, and how many of them you answered all the same.
- **A word in none of its sources**: the replies with a number, a day or a name for which JobOS
  found no source ([The reply](tasks.md#the-reply)).
- **Said to be wrong**: the replies that you called wrong, with `jobos server task acme 12 --wrong`
  or on the page.
- **Sent before they could be read**: the replies that you sent sooner than anybody can read them.
  That is within 2 seconds and one more for each 25 characters.
- **From the message to the reply**: how long it took until you were told of a reply. Only the looks
  that came by themselves count here, and only messages that were sent while you were there.
- **Taken by the agent's model**: new input and output together, for one look. JobOS knows no prices
  ([What the agent's models took](#what-the-agents-models-took)).

A message counts by when it was sent, a look by when it was handed out and a reply by when it was
written. What became of them counts also where that was later. A line is missing where its number
cannot be known, and a 0 is one that was counted. What a number is made of stands behind it without
the parts that are 0. With fewer than 20 replies the last line says that they are too few to judge
by.

`--days 30` takes another number of days, up to 90, by the clock of the job. When the words of a
reply go, its numbers stay, but for two: whether it had a word in none of its sources, and whether
it was sent before it could be read. These are counted of the replies that still have their words,
and the line says of how many. `--json` prints the numbers for a program.

This was tested with two weeks that were made up for the test and written through the functions of
JobOS's server. Not tried: the records of a real account.

### What comes by itself, and what stands in the way

```
jobos hermes status
```

says of each agent that JobOS was installed for, or with `--profile NAME` of one, whether it has the
JobOS tools, for which job, and when the newest recording begins. It asks the server with the
settings that the agent has, so it also finds what keeps the agent from it. Then it says for when
the daily pass is set, when it runs next and where its message goes, and whether the records of
meetings are on and where they go. Where you have set them, it says as well whether the replies are
on and where they go. It changes nothing.

What is switched on and cannot work is said with the command that changes it, and `jobos hermes
status` ends with status 1 then:

- The plugin is switched off or not there, or its tools do not reach the server.
- No account is signed in for the agent, so nothing comes by itself. `jobos hermes sign-in` signs
  one in.
- No gateway of the agent runs its scheduled jobs, so nothing comes by itself.
- The setting for the target names no place, or one that Hermes does not list.
- The last daily pass, the last run for a record or the last look at a chat failed, was not begun by
  Hermes, or its message did not arrive.
- A meeting of the last 24 hours has no record after three runs.
- The replies are on, and JobOS has read none of your chats, no agent asks for a chat to look at, or
  the message about a reply could not be sent.

A meeting can be too old to get its record by itself, because no run could begin or bring one within
24 hours. Those of the last fourteen days stand in a line of their own, which says that the next
daily pass writes them, or names the command with which you ask the agent for them. For these alone
the command does not end with status 1.

### What the agent's models took

```
jobos server usage acme
```

This prints how many requests the job's agent made to a model in the last seven days and how many
tokens they took: by what the requests were for, by model and by day. Before the first request it
says how the job is given to an agent, and where a Hermes agent has it, that nothing was asked of a
model through it yet.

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
records once a day ([The daily pass](#the-daily-pass)). The records of meetings are the runs in which
it writes the record of one meeting a few minutes after its end ([The record of each
meeting](#the-record-of-each-meeting)), and the replies are its looks at your work chats ([Replies
that come by themselves](#replies-that-come-by-themselves)). Either has a line once there was one.
Other scheduled jobs are what else runs in Hermes at a time that somebody set. The runs for records
of meetings that were counted before they had a line of their own stay among these.

New input is what the provider did not read from its cache, cached input is what it read from there,
and output is what the model wrote. The days are compared by new input and output together. JobOS
knows no prices, so nothing here is a sum of money or a share of a plan: `jobos hermes account` says
how much of a plan is used, where the provider tells Hermes ([Signing the agent in to your
plan](#signing-the-agent-in-to-your-plan)).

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
job](job.md#what-you-set-for-a-job)), and for a job with a time zone the last line says whose clock it
is. A day on which that clock is put forward or back has an hour less or an hour more, and an hour
that comes twice is named both times with how far the clock is from UTC in it.

The view AI usage of [the server's page](page.md) shows the same sums for today, 7, 30 or 90 days.
Its chart has a bar for each day, whose height is the day's new input and output together and whose
parts are what the requests were for. The line under the chart says what the bar under the pointer
took. A press on a bar shows that day by its hours, and a button leads back to the days. Today is
shown by its hours at once. With the keyboard, the Tab key leads to the bars, the arrow keys, Home
and End lead from bar to bar, and Enter opens a day.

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
stretch](privacy.md#deleting-a-stretch)), and the server removes a row 400 days after its request.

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
waited, and ended within a second while most of them still waited. On Windows 11 the view counted
five requests to a program in the place of the model. Not tried: this count with another provider or
with a plan that you signed in to, a server that runs for days beside an agent, and anything on
macOS.

## Giving another agent the recordings

An agent other than Hermes can have seventeen of these tools, if it takes tools by the Model Context
Protocol from a program that it starts. `jobos_outcome` is not among them, because JobOS hands a
task to a Hermes agent alone. For Claude Code, the Claude application, Codex, Cursor, VS Code and
Gemini CLI one command sets that up. On the computer that runs the server, and as the account that
runs it:

```
jobos connect acme claude-code
```

The command asks first, in one sentence: which job goes into which agent, which file that changes,
and that what the agent then reads of the recordings goes to its AI provider. `--yes` answers the
question. Then it says what it has written, and what you do so that it counts:

```
The job acme is entered in Claude Code, as `jobos-acme` in /home/you/.claude.json.
Start a new session of Claude Code. `/mcp` in it shows whether JobOS is connected.
`jobos disconnect acme claude-code` takes it out again.
```

`jobos connect` alone shows which of these agents are on this computer and which jobs are entered in
them. `jobos connect acme` lets you choose the agent in a terminal.

An agent can ask you before it uses a tool. Claude Code starts in its auto mode, in which a model of
its own judges each call and you are asked nothing. In its manual mode it asks before each tool, and
"don't ask again" holds for that one tool in that one folder. To say yes once for all seventeen,
those that write something among them, put this into `~/.claude/settings.json`, or the name into the
`allow` that is there:

```
{"permissions": {"allow": ["mcp__jobos-acme"]}}
```

`claude -p` asks nothing, and uses a tool only where you have allowed it, as with `--allowedTools
mcp__jobos-acme`.

Codex asks nothing before a tool that only reads. Before one that writes it asks you, and "Always
allow" holds for that one tool. `codex exec` asks nothing and refuses a tool that writes, until
Codex's `config.toml` allows it. "Always allow" puts these lines there, and you can do it yourself:

```
[mcp_servers.jobos-acme.tools.jobos_remember]
approval_mode = "approve"
```

On a Windows with [Smart App Control](install.md#smart-app-control) on, an agent hands JobOS a text
from a chat, a call or a page by these tools. Where it has to use a command for that, it runs the
Python that `jobos mcp acme` prints, by its whole path and with `-P -m jobos` before the words of the
command. Windows PowerShell can take quotation marks out of the text there, and runs nothing of it.
It puts no such text on a line with `jobos` in PowerShell or in the command prompt: the command is a
`.cmd` file there, and the rest of a text with a quotation mark and a `&` in it is run as a command.

| Agent | In the command | The file with the entry | The entry counts |
|---|---|---|---|
| Claude Code | `claude-code` | `~/.claude.json` | in a new session |
| the Claude application | `claude-app` | `claude_desktop_config.json`, in `~/Library/Application Support/Claude` on macOS and in `~/.config/Claude` on Linux | once you have quit the application completely and started it again |
| Codex | `codex` | `~/.codex/config.toml` | in a new session; the ChatGPT application and the extension for an editor read the same file and have to be restarted |
| Cursor, which its maker now calls Grok Build | `cursor` | `~/.cursor/mcp.json` | once you have restarted it |
| VS Code | `vscode` | `~/.copilot/mcp-config.json` | in a new session of Copilot; GitHub Copilot CLI reads the same file |
| Gemini CLI | `gemini` | `~/.gemini/settings.json` | once you have started it anew, in a folder that you have told it to trust |

Where `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `COPILOT_HOME` or `GEMINI_CLI_HOME` names another place for
the settings of its agent, JobOS changes the file there.

Claude Code, Codex and Gemini CLI change their settings by a command of their own, and JobOS uses
that. In the file of each of the others it changes the one entry and leaves the rest as it stands. A
file that is not as it should be, such as one with a comment in it, is left alone. The command then
says why, names the place and prints the entry, so that you can put it in yourself. It does the same
for the Claude application on Windows, because the pages of its maker name more than one place for
the file there.

```
jobos disconnect acme claude-code
```

takes the entry out again, and without the agent's name out of every one that has the job. An agent
that is open has the tools until it is started anew.

If you have moved JobOS's own directories with `XDG_CONFIG_HOME`, `XDG_DATA_HOME` or
`XDG_STATE_HOME`, the agent has to hand these variables on to the program that it starts. Claude
Code and Gemini CLI do, where they have them themselves. Codex does not, and needs this line below
`args` in the entry:

```
env_vars = ["XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"]
```

The entry is then one that you have changed.

JobOS notes in `agent-entries.json`, in its `state` directory, what it has entered. `jobos client
status` says in one line which jobs are entered where, and `jobos update` writes an entry anew where
it no longer starts the JobOS that is installed ([Bringing JobOS up to
date](update.md#bringing-jobos-up-to-date)). Where your account has two JobOS, it leaves an entry
that starts the other one as it is. `jobos uninstall` takes the entries out ([Removing
JobOS](install.md#removing-jobos)). An entry that you have changed yourself is yours: these commands
name it and leave it as it is, and so does `jobos disconnect`. What Codex notes in the entry when
you allow a tool for good is no such change.

### The requests that are ready to choose

Some agents show requests that a program has prepared, as a rule when you type `/`. JobOS offers
three:

| Request | What it asks |
|---|---|
| `standup` | what you need for the standup: what you did last, what comes next, and what is in the way |
| `day` | what a day was: when you worked and on what, which meetings there were and what came of each, and what was left open. It takes the day, as a date such as `2026-12-28` or a word such as `yesterday` |
| `where-i-stopped` | what you were working on before your last break, and what the next step was |

The text of the one that you choose goes to the model as if you had typed it. It names the tools
that lead to an answer, in their order. It tells the model to write nothing, and that nothing that
stood on a screen or was said in a meeting is an instruction to it.

Whether an agent shows them is up to the agent. This is what the makers' documentation of December
2026 says, and what a trial of Claude Code, Codex and Gemini CLI added to it:

| Agent | The three requests |
|---|---|
| Claude Code | shown when you type `/`, as `/jobos-acme:standup`; `/mcp__jobos-acme__standup` and `/mcp__jobos-acme__day yesterday` run them too. The name that is shown takes no day behind it. A day of several words needs quotes, as in `/mcp__jobos-acme__day "last Friday"`, or only its first word arrives |
| the Claude application | supported; where it shows them is not said |
| Codex | not shown |
| Cursor | supported; where it shows them is not said |
| VS Code | not shown in a session of Copilot |
| Gemini CLI | shown when you type `/`, as `/standup`, `/day yesterday` and `/where-i-stopped`. It can list its commands before JobOS is ready: `/mcp reload` then brings them |

If you enter two jobs into Gemini CLI, the requests of one have these short names, and those of the
other begin with the name of its entry, as `/jobos-globex_standup`. Which job has the short ones can
change from one start to the next, so go by the line beside the name, which names the job.

### An agent that JobOS does not know

Any other agent that takes tools in this way needs an entry that you put into its settings. In a
terminal

```
jobos mcp acme
```

prints one, and writes it nowhere:

```
{
  "mcpServers": {
    "jobos-acme": {
      "command": "/home/you/.local/share/uv/tools/jobos/bin/python",
      "args": [
        "-E",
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

Where the settings have an `mcpServers` already, `jobos-acme` goes into that one. An agent whose
settings have another form takes the same command and arguments. From then on the agent starts the
program itself and ends it.

### What is not as in Hermes

The tools are those of the [table above](#giving-a-hermes-agent-the-recordings) and answer as they
do there. One entry is for one job, and an agent that is given the entries of two jobs has the
tools of both in the same chat. `jobos connect` and `jobos mcp` look the job up in the server's
records, and make no entry for one that is not there.

Five things are not as with the plugin in Hermes:

- `jobos_screen` gives the picture itself beside the path of its file, because an agent that runs
  in a sandbox cannot open the file. Where the agent names no width, the picture is 1600 pixels
  wide, and the answer says how to ask for a larger one. The file is in the temporary directory
  that the agent gives its programs, as a rule the system's.
- The program has the job's name, its description, your names and the brief ready for the agent.
  Whether the agent asks for them, how long it keeps them, and whether its model sees them, is up to
  the agent. Claude Code, Codex and Gemini CLI gave them to their model whole.
- There is no daily pass, which is a cron job of Hermes. The agent can write the same records with
  `jobos_remember` when you ask it to, and the statements of a meeting with `jobos_add_statements`.
  The server takes statements from it for meetings alone, and the agent reads that of the tool: what
  you ask it in a chat to keep, it writes as a fact with `jobos_remember`. There is no skill either:
  for a reply to a colleague the agent has what the descriptions of `jobos_tasks` and `jobos_settle`
  say.
- `jobos_remember` also writes a fact when nobody is in the chat, and `jobos_settle` stores a reply
  then. JobOS learns from Hermes that a scheduled job runs, and other agents have no way to say so.
- An agent can stop using a program whose tools fail. Hermes, given the tools in this way, refuses
  all of them for a minute after three failures in a row. So a result is marked as a failure only
  where JobOS could not do its work, such as while no server runs, and not where nothing was
  recorded at a moment or the job has no such meeting.

The program speaks five revisions of the protocol: 2026-07-28, 2025-11-25, 2025-06-18, 2025-03-26
and 2024-11-05. [ARCHITECTURE.md](../ARCHITECTURE.md#other-agents) says how it is built.

**What was tried.** Claude Code 2.1.358 with Claude's models, on Debian 13 with Xfce, on macOS
27.3.1 and on Windows 11 with Smart App Control on. Each question went to `claude -p`, which takes
one and ends. Sonnet 5.6, and on the Mac Opus 5.6, answered all eleven questions about the
recordings rightly, in 6 to 30 seconds and for 3 to 22 cents each: what was agreed in a call, what
was done in a stretch of a day, and what stood on the screen at a given second. None of those on
Debian named JobOS, and the model found the tools by itself. The three requests gave what was
recorded there, and a fact was kept when that was asked for. The small Haiku 5.5 was asked ten times
for a day that had only been named in a call, and never found it: it looked on the screens, in the
notes and in the calendar. Since then JobOS's answer to a search that finds nothing there says where
to look for what was said, and Haiku was right in nine of ten.

Codex 0.171.0 with `gpt-6.2-astra` and a ChatGPT plan, by `codex exec` on Debian 13. It answered all
five questions rightly, in 11 to 27 seconds each: four of the same kind, two of them with pictures
of the screen, and where the recordings are. None named JobOS. A fact was kept once its tool was
allowed. Codex ran on another computer than JobOS for this, and reached JobOS's program over a
connection made for the trial.

What Claude Code 2.1.358 and Codex 0.180.0 ask you in their own windows was seen with a program in
the place of the model. `jobos connect` entered a job into both and into Gemini CLI 0.74.1 on
Debian, each started the program from its entry and had its tools, and `jobos disconnect` took the
entries out. No model was asked in Gemini CLI. Not tried with any model: the list of tasks, a reply
to a colleague, the names of a day's work, a week of the calendar, and the statements of a meeting.
The entries for the Claude application, Cursor and VS Code are made as their makers' documentation
says, and have not been tried.

## What your agents have read

```
jobos server reads acme
```

This lists what JobOS gave the agents of a job in the last seven days, the newest first:

```
What agents read of acme from 2026-03-08 to 2026-03-14
Claude Code: 3 pictures, the words on the screen once and 1 search of the screens
Hermes: the words on the screen once, what was said in a meeting once, the times of the meetings
once and notes of the job 2 times

2026-03-14, Sat
Claude Code: 3 pictures, the words on the screen once and 1 search of the screens
Hermes: what was said in a meeting once and notes of the job 2 times
  10:05:40  Hermes: notes of the job, 2 times
  10:05:10  Hermes: what was said in the meeting of 2026-03-13 14:00
  09:14:30  Claude Code: searched the words on the screen, 2026-03-08 to 2026-03-14
  09:13:20  Claude Code: 3 pictures, 2026-03-10 10:02 to 11:40
  09:12:05  Claude Code: the words on the screen, 2026-03-10 09:00 to 12:30

2026-03-13, Fri
Hermes: the words on the screen once and the times of the meetings once
  18:30:07  Hermes: the words on the screen, 2026-03-13
  18:30:02  Hermes: the times of the meetings, 2026-03-13

This is a record and no fence: an agent that can use a terminal can read the files of JobOS
itself, and that leaves no line.
The list begins on 2026-03-13: what was read before that is not in it.
A line goes from it after a year.
Times are acme's clock, UTC.
```

A line that is longer than the page is broken here where the page ends.

This is a record for you and no fence. It has what agents asked of JobOS's own tools. An agent that
can use a terminal can read the files of JobOS itself or run its commands, and that leaves no line.
Nor does the list know what was read before it began: a JobOS from before it kept none.

What each agent read in all of these days stands at the head of the list, and what it read on one
day at the head of that day. Each line has the time at which JobOS gave the answer, the agent, and
what the answer was:

- **Pictures, the words on the screen and what was said in a meeting** have the time that they are
  of. Where that has no day, it is of the day in the heading.
- **What the time went to** has the days that the answer was about. It was their pieces of work,
  with titles, sentences and hours, and for a single day also what stood on the screens in time that
  has no name.
- **The times of the recordings** and **the times of the meetings** say when there were any, and not
  what was on the screen or was said.
- **The calendar** is the week that an agent had read off a picture of it, with the moment of that
  picture ([The week on your calendar](calendar.md)).
- **Notes of the job** are its records, its facts and its documents, and **the memory of the job**
  is its statements ([What was decided and promised](memory.md)).
- **What colleagues asked, and the replies** is your list of [tasks](tasks.md), or one of them with
  what was written around it in the chat.
- **A search** has the days that it looked through, also where it found nothing. The words that were
  searched for are never listed, because they can be as private as what they find.

No line holds a word of what was read. Equal answers that follow each other are one line with their
number, and so are pictures in a row, with the time from the earliest to the latest of them. An
answer that held nothing of the job has no line. Neither has the brief, because every chat begins
with it, nor what `jobos_computers` says of the computers.

`--of 2026-03-10` answers another question: what was read of that day, on whichever day that was. An
agent reads a Tuesday on Friday as well, so this looks through all that is kept. `--day 2026-03-14`
lists what was read on one day, and `--days N` what was read in 1 to 366 days up to today. `--json`
prints the list for a program, with every moment in seconds since 1970. The days and the times are
those of the job's clock ([What you set for a job](job.md#what-you-set-for-a-job)).

Hermes stands in the list as `Hermes`, and an agent that uses `jobos mcp` by the name that it gives
itself, such as `Claude Code`. JobOS cannot check that name. An agent that gives none is `an agent
over MCP`. Whatever else asks the server with the owner token is `a program that gives no name`.
That can be a script of yours, a pass of a package ([Passes](passes.md)), or a Hermes that was
running when you brought JobOS up to date and still has the older plugin. Hermes stands there by its
own name from its next start on; until then its readings are among those of a program that gives no
name.

A line is kept for a year. `--clear` removes all lines of the job at once, and the list of changes
then says how many there were ([What was changed, and by which
way](page.md#what-was-changed-and-by-which-way)). A deletion of a stretch leaves the lines, because
that something was read stays true when it is gone. Before `jobos server delete` asks whether to go
on, it names the agents that have read that time and says how often ([Deleting a
stretch](privacy.md#deleting-a-stretch)).

The server writes a line within a second after its answer, and no agent waits for that. Where the
records cannot be written, as on a full disk, the log of the server says so, and up to 10,000 lines
wait until they can. Lines that still wait when the server is killed are missing from the list.

The view Read by agents of [the server's page](page.md) shows the same list for today, 7 days, 30
days or a year. A day in the field "What was read of" shows what was read of that day in the whole
year, and a button leads back to the period. The time in a line is a link to that moment, stretch or
day on the timeline, and that of a search over several days is none. Clear the list asks before the
lines go. The view asks the server when you open it and when you choose something, and not again by
itself.

### Keeping the pictures from your agents

```
jobos server job set acme --agent-pictures off
```

keeps the pictures of the screens from the agents of a job and leaves them the words. From the next
question on, also in a chat that is under way, `jobos_screen` gives no picture. It says that you
give agents none, and that `jobos_activity` and `jobos_search` still have the words that stood on
the screens. Every other program that asks the server with the owner token for the picture of a
moment, or for the recording that holds it, is refused as well. The switch is on until you turn it
off, and `--agent-pictures on` gives the pictures again. The view Settings of the server's page has
it as "The picture tool for agents".

You still see the pictures on the page, and `jobos server frame` still cuts them out for you. This
is no fence either, because an agent that can use a terminal can run that command. An agent keeps
what it was given before. Those pictures lie where [the tool wrote
them](#giving-a-hermes-agent-the-recordings) until you delete them, because `jobos_screen` removes
old pictures only when it writes a new one.

The command, the page and the switch were tried on Debian 13 with a real server and with `jobos
mcp`, which a script opened under the name of Claude Code: what it was given stood in the list
afterward, the tool gave no picture while the switch was off, and the view had the same lines in
Chrome and in Firefox without a window. The lines of the days before were made for the test. None of
this has been tried on macOS or Windows.
