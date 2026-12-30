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

On macOS, and on a Linux without `wget`:

```
curl -LsSf https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh
```

On Windows, in PowerShell:

```
irm https://raw.githubusercontent.com/jobos-tech/jobos/main/install.ps1 | iex
```

Or say this to a coding agent that runs commands on that computer:

```
Install JobOS on this computer. Read https://raw.githubusercontent.com/jobos-tech/jobos/main/docs/agent-install.md and follow it. Ask me before you install anything.
```

A script installs JobOS for your account with [uv](https://docs.astral.sh/uv/), and uv first where
it is missing. It starts nothing, so nothing is recorded yet. The file for a coding agent tells it
to ask you before anything is recorded. So far a Hermes agent has followed it, on virtual machines
with Debian alone.

JobOS records through `ffmpeg` and, on some systems, a few programs more. The setup says which of
them your computer lacks, and [Installing JobOS](docs/install.md) has the lines that bring them on
Debian, Ubuntu, Windows and macOS.

## The first hour

In a new terminal, because the one that installed JobOS may not find its command yet:

```
jobos setup
```

This says what will be recorded and how to stop it. Then it asks:

- **Where are the recordings kept?** On this computer, or on another one that has JobOS already
  ([More computers](docs/setup.md#more-computers)).
- **What is the job called?** A job is a customer, an employer or a project that should not mix
  with the others.
- **Should JobOS start now, and at every login?** It asks this twice: for what keeps the
  recordings, and for what records.
- **May AI agents look into the recordings?** Without one, it offers Hermes Agent.
- **May JobOS ask GitHub daily for a newer one?** The request says nothing about you
  ([What JobOS asks GitHub](docs/privacy.md#what-jobos-asks-github)).

On macOS, and on a Linux desktop with Wayland, the system asks you as well, and nothing is recorded
before you allow it there.

A recording is closed every five minutes. The setup waits for the first one, twelve minutes at the
most, and offers to open your screen from it in your browser, so that you see that it works. Later
this command opens the page, on the computer that keeps the recordings:

```
jobos server page --open
```

It shows the newest picture that was recorded. Above it stands a bar for each computer with its last
twelve hours, and in the bar a block where something was recorded: in the first hour a small one,
near the right end. Click into a block to see the screen at that moment, and play the recording from
there. What is recorded now shows within about ten minutes.

## What you can do with it

- [Look at a day](docs/page.md): see the screen at any recorded moment, play it with sound, or
  choose a stretch of the day, watch that and save it as a video file.
- [Read what was said in a meeting](docs/meetings.md), your own words apart from the others', and
  find a word in all of your meetings.
- [Find when words stood on a screen](docs/screen-words.md), and see that screen again.
- See [what a day went to](docs/work.md), and [which applications were in
  front](docs/screen-words.md#which-application-was-in-front) on a Mac, Windows, Linux with X11 and
  GNOME with Wayland.
- [Keep what is known about a job](docs/notes.md): what it is about, who is who, how things are done.
- [Keep what was decided and promised](docs/memory.md), with the words that each sentence rests on.
- [Let an AI agent answer from the recordings and the notes](docs/agents.md): Hermes Agent, which
  can also write a record of each meeting and each day, or one that you use already. For Claude
  Code, the Claude application, Codex, Cursor, VS Code and Gemini CLI one command does it.
- [See who awaits your answer](docs/tasks.md) in the chats of Microsoft Teams on the web, and what
  you promised in meetings.
- [Set what holds for a job](docs/job.md): its time zone, your names there, and the passwords and
  keys that its programs read.
- [Record several computers](docs/setup.md#more-computers), and keep the recordings on one.
- [See at an icon whether it records](docs/icon.md), pause it there, and be told when nothing is
  recorded.
- [Leave applications out of the recording](docs/leave-out.md). On a Mac, on Windows, on Linux with
  X11 and on GNOME with Wayland the password managers that JobOS knows are left out from the start.
  On GNOME that takes [an extension of the desktop](docs/leave-out.md#gnome-with-wayland), which the
  setup offers and which counts from your next login on.

The words of a meeting and those on the screens need a recognizer each, about 700 MB for both. The
setup offers them, and `jobos words install` fetches them later. The chats have not been read with a
real account yet.

## What is recorded, and where it goes

JobOS records the screen, the sound that the computer plays and the microphone, while somebody is
logged in, the screen is not locked and recording is not paused. In a call, that includes what the
other people say.

The recordings go to the computer that you chose in the setup, and to nowhere else: JobOS has no
service of its own. The connection to another computer is not encrypted yet, so use one only in a
network that you trust. If you give an AI agent the recordings, what it reads goes to its provider.

Eight hours of a Linux desktop can come to three gigabytes of video. Everything is kept until you
delete it, unless you set after how many days the pictures go.
[What is recorded, and where it goes](docs/privacy.md) says all of this in full.

| What you want | What you type |
|---|---|
| See whether it records | `jobos client status` |
| Pause, and go on | `jobos client pause`, `jobos client resume` |
| Take back the last quarter of an hour | `jobos client delete --last 15m` |
| Stop it, also for the next login | `jobos client autostart off` |
| Remove JobOS | `jobos uninstall` |

`jobos uninstall` shows what it would remove and asks first. Your recordings stay unless you say yes
to a second question as well ([Removing JobOS](docs/install.md#removing-jobos)).

## Where it stands

JobOS is in early development and has no release yet: the lines above install the newest state of
this repository, and `jobos update` brings a newer one. It was tried on Debian 13 with Xfce, on
Debian 13 with GNOME 48, on Windows 11 and on macOS 27.2 on Apple silicon, each time in a virtual
machine with one screen and without a real microphone. Not everything that is built has been tried
on a real computer: [the table](ARCHITECTURE.md#status) says of each part what was tried. If
something fails on yours, [CONTRIBUTING.md](CONTRIBUTING.md) says how to report it.

## The guide

[The guide](docs/README.md) has a page for each topic:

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

Three more are for whoever writes a program that works with JobOS: [the
protocol](docs/protocol.md), [capture modules](docs/capture.md) and [passes](docs/passes.md).

### More

Parts of these pages:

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

JobOS is two programs, which can run on one computer or on several: a client on each recorded
computer, and a server that keeps the recordings of all of them. The agent, its models and its chats
are those of [Hermes Agent](https://github.com/NousResearch/hermes-agent), to which JobOS adds its
tools as a plugin. [ARCHITECTURE.md](ARCHITECTURE.md) describes the parts and the reasons for the
design.

## License

MIT. See [LICENSE](LICENSE).
