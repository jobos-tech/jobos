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
- [What a day went to](work.md): the hours of a day, a week or a month, for a time sheet
- [Tasks](tasks.md): the messages in your work chats that await your answer, and what you promised
  in meetings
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

## How JobOS is built

A server keeps the recordings of each job. Any number of work computers connect to it as clients:
each records its own screen and sound and sends the recordings to the server. Server and client can
be the same computer. Both run on Linux, macOS and Windows.

JobOS is built as an extension of [Hermes Agent](https://github.com/NousResearch/hermes-agent): the
agent, its models and its chats are Hermes's, and JobOS adds what a job needs around them, with a
memory, recordings and an agent of its own for each job. Hermes is not needed for the recording, for
the server's page, for the transcripts and for the search, and an agent of another kind can have the
same tools ([Giving an agent the recordings](agents.md)).

**JobOS is in early development and has no release yet.** What this guide describes is built. Not
all of it has been tried on each system: a page says so where it matters to its reader, and the
table under [Status](../ARCHITECTURE.md#status) says of each part what was tried.

[ARCHITECTURE.md](../ARCHITECTURE.md) describes the parts and the reasons for the design.
