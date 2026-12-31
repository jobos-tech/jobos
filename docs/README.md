# The guide

The [README](../README.md) is the short way in: what JobOS is, how it is installed, and what the
first hour is like. The guide has everything else, a page for each topic:

- [Installing JobOS](install.md): what a computer needs, the install lines, and removing it
- [Setting a computer up](setup.md): the first run, starting at login, and more computers
- [Bringing JobOS up to date](update.md): `jobos update`, being told of a newer JobOS, and the way
  back to the older one
- [Looking at a day](page.md): the page on which you see a day, play it and save a part of it
- [Meetings and transcripts](meetings.md): how a meeting is found, and what was said in it
- [The words on the screens](screen-words.md): finding again when something stood on a screen
- [What a day went to](work.md): the hours of a day and of a week, for a time sheet
- [Tasks](tasks.md): the messages in your work chats that await your answer
- [The autopilot](autopilot.md): having your agent do what a colleague asked, off until you switch
  it on
- [The week on your calendar](calendar.md): read off the screen, for being told of a meeting and for
  going into it prepared
- [Notes: what is known about a job](notes.md): what you and the job's agent write down
- [What was decided and promised](memory.md): single sentences, each with the words it rests on
- [What you set for a job](job.md): its time zone, your names there, and its passwords and keys
- [Giving an agent the recordings](agents.md): Hermes and others, and what they do with them
- [What is recorded, and where it goes](privacy.md): and how a stretch of time is deleted
- [What is left out of the recording](leave-out.md): password managers, private windows of some
  browsers, and what else you name
- [JobOS's icon](icon.md): what it shows, its menu and its notifications
- [A bot in Telegram](telegram.md): on your phone, whether it records, what you did since yesterday,
  the replies that wait for you, what is said in a call, and who else may see that

For an agent that installs JobOS, and for whoever writes something that works with it:

- [Installing JobOS on a person's computer](agent-install.md): the steps of such an agent
- [The client's protocol](protocol.md): how a program of your own delivers recordings
- [Capture modules](capture.md): recording another source than the screen and the sound
- [Passes](passes.md): work of your own that the server does with the recordings

[ARCHITECTURE.md](../ARCHITECTURE.md) says how JobOS is put together, and why.

## What JobOS is, and what exists today

JobOS keeps an AI agent in step with a job. It records the screen and the sound of the computer
you work on, so that what happened can be looked up later, and it gives each job or customer a
separate memory, separate recordings and a separate agent.

It is built as an extension of [Hermes Agent](https://github.com/NousResearch/hermes-agent): the
agent, its models and its chats are Hermes's, and JobOS adds what a job needs around them.

**Status: early development.** What exists today is the recording side and the first things made
from it: a server, clients that record a computer and deliver the recordings to it, a first run that
sets a computer up, commands that show when a job was recorded and cut a picture of the screen at
any moment, a page of the server that shows a day of a job, plays it and saves a stretch of it as a
video file, meetings that the server
finds in the recorded sound and writes transcripts of, the words that stood on the recorded screens,
which the server reads where a recognizer for them is installed and finds again ([The words on the
screens](screen-words.md#the-words-on-the-screens)), notes that the server keeps about each job, a
plugin through which a Hermes agent asks for all of this and writes the records of meetings and days
and what was decided and promised in them, a program that gives the same tools to an agent of
another kind, a list of what these agents have read of a job,
and a command that signs a Hermes agent in to the ChatGPT, Claude or Grok plan that
you pay for ([Signing the agent in to your plan](agents.md#signing-the-agent-in-to-your-plan)). Of a
list of tasks the server's side, its place on the server's page, the reader of your chats that
delivers to it and the tools with which an agent drafts a reply are built. Not everything that is
built has been tried on a real computer: the table under [Status](../ARCHITECTURE.md#status) keeps
the list and says of each part what was tried.

## How it is built

A server runs beside Hermes and keeps the recordings of each job. Any number of work computers
connect to it as clients: each records its own screen and sound and sends the recordings to the
server. Server and client can be the same computer. Both run on Linux, macOS and Windows.

[ARCHITECTURE.md](../ARCHITECTURE.md) describes the parts, the reasons for the design and which parts
exist so far.
