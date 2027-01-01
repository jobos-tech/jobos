# JobOS

JobOS records the screen and the sound of your work computer, so that you can look up later what
happened: what stood on the screen at a quarter past ten, what was said in a call, where you had
seen a number. The recordings stay on a computer that you choose. Each job or customer has
recordings and notes of its own, and you can let an AI agent answer questions from them.

![The page of JobOS in a browser with a made-up day: when two computers were recorded, the screen of
one of them at 10:17 with notes and a call, and what was said in that call](docs/images/a-day.png)

## Installing

On Linux:

```
wget -nv -O- https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh
```

On macOS, and on Linux without `wget`:

```
curl -LsSf https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh
```

On Windows, in PowerShell:

```
irm https://raw.githubusercontent.com/jobos-tech/jobos/main/install.ps1 | iex
```

macOS's "Possible malware, Paste blocked" is [about pasting, not JobOS](docs/install.md#installing).

Or say this to a coding agent on that computer:

```
Install JobOS on this computer. Fetch https://raw.githubusercontent.com/jobos-tech/jobos/main/docs/agent-install.md with curl and follow it. Ask me before you install anything.
```

A script installs JobOS for your account with [uv](https://docs.astral.sh/uv/), and uv first where
it is missing. It starts nothing, so nothing is recorded yet. The agent's file has it ask you before
that changes. A Hermes agent has followed it on virtual machines with Debian, Ubuntu and Windows 11.

JobOS records through `ffmpeg` and, on some systems, a few programs more. The setup says what is
missing and offers to install it where it can. [Installing JobOS](docs/install.md) has the lines.

## The first hour

In a new terminal, because the old one may not find `jobos` yet:

```
jobos setup
```

This says what will be recorded and how to stop it. Then it asks, among other things:

- **Where are the recordings kept?** On this computer, or on [another one that has JobOS
  already](docs/setup.md#more-computers).
- **What is the job called?** A job is a customer, an employer or a project, kept apart from the
  others.
- **Should JobOS start now, and at every login?** It asks twice: for what keeps the recordings,
  and for what records.
- **May AI agents look into the recordings?** Without one, it offers Hermes Agent, which needs a
  ChatGPT, Claude or Grok plan, or a key.
- **May JobOS ask GitHub daily for a newer one?** The request [says nothing about
  you](docs/privacy.md#what-jobos-asks-github).

On macOS, and on Linux with Wayland, the system asks you as well, and nothing is recorded before you
allow it. macOS holds back all notifications while JobOS records, [until you change one
setting](docs/setup.md#notifications-on-a-mac).

The setup makes a first recording of twenty seconds and offers to open your screen from it in your
browser. Later JobOS's icon opens that page (*Open the page of today*), or this command, on the
computer that keeps the recordings:

```
jobos server page --open
```

It shows the newest picture that was recorded. Above it stands a bar for each computer with its last
twelve hours, and a block where something was recorded: at first a small one, near the right end.
Click into a block to see the screen at that moment, and play from there. What is recorded now shows
within about ten minutes.

## What you can do with it

- [Look at a day](docs/page.md): see the screen at any recorded moment, play it with sound, save a
  stretch as a video, or read your agent's record.
- [Read what was said in a meeting](docs/meetings.md), your own words apart from the others', and
  find a word in all meetings.
- [Find when words stood on a screen](docs/screen-words.md), and see it again.
- See [what a day went to](docs/work.md), and [which applications were in
  front](docs/screen-words.md#which-application-was-in-front).
- [Keep what is known about a job](docs/notes.md): what it is about, who is who.
- [Keep what was decided and promised](docs/memory.md), with the words each sentence rests on.
- [Let an AI agent answer from the recordings and the notes](docs/agents.md): Hermes Agent, which
  writes records of meetings and days once you say yes in the setup, or one you use already. For
  Claude Code, the Claude application, Codex, Cursor, VS Code and Gemini CLI one command does it.
- [See who awaits your answer](docs/tasks.md) in the chats of Microsoft Teams on the web, and what
  you promised in meetings.
- [Set what holds for a job](docs/job.md): its time zone, your names, and the passwords and keys
  that its programs read.
- [Record several computers](docs/setup.md#more-computers), and keep the recordings on one.
- [See at an icon whether it records](docs/icon.md), pause it there, and be told when nothing is
  recorded.
- [Ask a bot in Telegram](docs/telegram.md) what you did, read drafted replies, and be told when
  nothing is recorded, [a meeting](docs/calendar.md) begins or somebody in a call says the name you
  have set.
- [Leave out applications, and websites or documents by their title](docs/leave-out.md). Password
  managers that JobOS knows are left out from the start on a Mac, Windows and Linux with X11, and on
  GNOME with Wayland from your next login.

The words of a meeting and those on the screens need a recognizer each, about 700 MB for both. The
setup offers them, and `jobos words install` fetches them later. The chats have not been read with a
real account yet.

## What is recorded, and where it goes

JobOS records the screen, the sound that the computer plays and the microphone, while somebody is
logged in, the screen is not locked and recording is not paused. In a call, that includes what the
other people say. JobOS also notes which window is in front, with its title, and when nobody touches
the keys or the mouse.

[The recordings go to the computer you chose and nowhere else](docs/privacy.md): JobOS has no
service of its own. The connection to another computer is not encrypted yet, so use one only in a
network you trust. If you give an AI agent the recordings, what it reads goes to its provider. What
a bot in Telegram shows goes through Telegram.

Eight hours of a Linux desktop can take three gigabytes. Everything is kept until you delete it,
unless you set after how many days the pictures go.

| What you want | What you type |
|---|---|
| See whether it records | `jobos client status` |
| Pause, and go on | `jobos client pause`, `jobos client resume` |
| Take back the last quarter of an hour | `jobos client delete --last 15m` |
| Stop it, also for the next login | `jobos client autostart off` |
| Remove JobOS | `jobos uninstall` |

`jobos uninstall` shows what it would remove and asks first. Your recordings stay unless you say yes
to a [second question](docs/install.md#removing-jobos).

## Where it stands

JobOS is in early development and has no release yet: the lines above install the newest state, and
`jobos update` a newer one. JobOS supports four desktops: Windows 11, macOS 27 on Apple silicon,
Ubuntu with GNOME on Wayland, and Debian with Xfce on X11. What is built for others stays, and
nobody develops it further for now. JobOS was tried on Debian 13 with Xfce, Debian 13 with GNOME 48,
Ubuntu 26.04 and 24.04, Windows 11 and 10, and macOS 26.6, 27.2 and 27.3 on Apple silicon, always in
virtual machines without a real monitor or microphone. [The table](ARCHITECTURE.md#status) says of
each part what was tried. [CONTRIBUTING.md](CONTRIBUTING.md) says how to report what fails.

## The guide

[The guide](docs/README.md) has a page for each topic, among them:

- [Installing JobOS](docs/install.md)
- <a name="setting-a-computer-up"></a>[Setting a computer up](docs/setup.md)
- <a name="bringing-jobos-up-to-date"></a>[Bringing JobOS up to date](docs/update.md)
- <a name="looking-at-a-day"></a>[Looking at a day](docs/page.md)
- <a name="meetings-and-transcripts"></a>[Meetings and transcripts](docs/meetings.md)
- <a name="the-words-on-the-screens"></a>[The words on the screens](docs/screen-words.md)
- <a name="tasks"></a>[Tasks](docs/tasks.md)
- <a name="notes-what-is-known-about-a-job"></a>[Notes: what is known about a job](docs/notes.md)
- [What was decided and promised](docs/memory.md)
- <a name="what-you-set-for-a-job"></a>[What you set for a job](docs/job.md)
- [Giving an agent the recordings](docs/agents.md)
- [What is recorded, and where it goes](docs/privacy.md)

For whoever writes a program for JobOS: [the protocol](docs/protocol.md), [capture
modules](docs/capture.md) and [passes](docs/passes.md).

### Parts of these pages

- <a name="what-it-needs"></a>[What it needs](docs/install.md#what-it-needs)
- <a name="removing-jobos"></a>[Removing JobOS](docs/install.md#removing-jobos)
- <a name="the-same-by-hand"></a>[The same by hand](docs/setup.md#the-same-by-hand)
- <a name="starting-at-login"></a>[Starting at login](docs/setup.md#starting-at-login)
- <a name="what-the-reader-needs"></a>[What the reader needs](docs/tasks.md#what-the-reader-needs)
- <a name="the-variables-of-a-job"></a>[The variables of a job](docs/job.md#the-variables-of-a-job)
- <a name="more-computers"></a>[More computers](docs/setup.md#more-computers)
- <a name="giving-a-hermes-agent-the-recordings"></a>[Giving a Hermes agent the recordings](docs/agents.md#giving-a-hermes-agent-the-recordings)
- <a name="signing-the-agent-in-to-your-plan"></a>[Signing the agent in to your plan](docs/agents.md#signing-the-agent-in-to-your-plan)
- <a name="what-the-agent-knows-and-remembers"></a>[What the agent knows and remembers](docs/agents.md#what-the-agent-knows-and-remembers)
- <a name="the-daily-pass"></a>[The daily pass](docs/agents.md#the-daily-pass)
- <a name="what-the-agents-models-took"></a>[What the agent's models took](docs/agents.md#what-the-agents-models-took)
- <a name="giving-another-agent-the-recordings"></a>[Giving another agent the recordings](docs/agents.md#giving-another-agent-the-recordings)
- <a name="deleting-a-stretch"></a>[Deleting a stretch](docs/privacy.md#deleting-a-stretch)

## How it is built

JobOS is two programs: a client on each recorded computer, and a server that keeps the recordings.
The agent, its models and its chats are those of [Hermes
Agent](https://github.com/NousResearch/hermes-agent), to which JobOS adds its tools as a plugin.
[ARCHITECTURE.md](ARCHITECTURE.md) describes the parts and the reasons for the design.

## License

[MIT](LICENSE).
