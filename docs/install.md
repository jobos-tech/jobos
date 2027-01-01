# Installing JobOS

[All pages of the guide](README.md)

This page is for whoever puts JobOS on a computer, or takes it away again. After it `jobos` is
installed there, with the programs of the system that the recorder works through. The next step is
[setting the computer up](setup.md), and nothing is recorded before that.

## What it needs

JobOS supports four desktops: Windows 11, macOS 27 on Apple silicon, Ubuntu with GNOME on Wayland,
and Debian with Xfce on X11. What is built for others stays, and nobody develops it further for now.
macOS 15 and 26 are not supported, only not shut out: JobOS installs there. On macOS 26.6 it was
used for some hours, from the install to the removal, and on 15 nobody tries it now. Nobody has
tried JobOS on a Windows computer that is used through Remote Desktop, or on one where two people
are logged in at the same time.

- Python 3.11 or newer. JobOS brings one Python package besides the standard library: `tzdata`, the
  rules of the time zones, which is data and is installed with JobOS. Transcripts of meetings need a
  speech recognizer, and the words on the screens one for text. Both are installed apart from JobOS
  ([Meetings and transcripts](meetings.md#meetings-and-transcripts), [The words on the
  screens](screen-words.md#the-words-on-the-screens)).
- `ffmpeg`, on the server and on every recorded computer.
- Memory: about 330 MB for the recorder and 100 MB for the server and the icon. On the computer that
  has the server, what reads the words takes up to 720 MB more while it works, and on a Mac up to
  1.6 GB. On Linux it waits where that is not free ([How much memory it
  takes](setup.md#how-much-memory-it-takes)).
- Disk: 6.5 GB free on Windows, Ubuntu and Debian, and 8 GB on a Mac. JobOS, ffmpeg and both
  recognizers take up to 1.5 GB of that, and 3 GB on a Mac, where Apple's tools are 1.4 GB. The
  other 5 GB have to stay free, or the server takes no recordings. Hermes Agent takes 3.5 GB more,
  measured on Debian 13. Eight hours of recording add up to 3 GB ([How much room it
  takes](privacy.md#how-much-room-it-takes)).
- On a recorded computer, what its system needs for the screen and the sound:

| System | Besides ffmpeg | Tried on |
|---|---|---|
| Linux with X11 | `loginctl` of systemd, `pactl`, `xdpyinfo`, the library `libxcb` | Debian 13 with Xfce |
| Linux with Wayland | `loginctl` of systemd, `pactl`, GStreamer with its PipeWire source and its x264 encoder, and the system's Python with the D-Bus and GLib bindings | Debian 13 with GNOME 48, Ubuntu 26.04 and 24.04, and KDE Plasma 6.3 |
| Windows | nothing | Windows 11, without a graphics chip and with one of NVIDIA, and Windows 10 22H2 |
| macOS 15 or later | Xcode's command line tools, with which `jobos client helper build` builds a helper application on the Mac ([`helpers/macos`](../helpers/macos/README.md)) | macOS 26.6, 27.2 and 27.3 on Apple silicon |

Each was tried in a virtual machine without a real monitor or a real microphone. A second screen was
always one that a program had drawn. On each of these systems JobOS was used with a call, a pause, a
locked screen, and a new start of the computer. On Ubuntu 24.04 the last was a new login, and on
macOS 26.6 it was not tried. On the four desktops that JobOS supports it also recorded through a
night of eleven hours, without a gap of more than two seconds. In another night the sound on Ubuntu
26.04 had three gaps of six to eight seconds, while the computer's disk took nothing. JobOS has been
changed to keep the sound of such a moment, and no night on Linux was recorded since.

The graphics chip was a GeForce RTX 3050 of a laptop with NVIDIA's driver 621.47, given to such a
virtual machine. It drew up to three screens there, which a virtual display driver made and none of
which was a real monitor. The recorder read them through Desktop Duplication and had the chip encode
them, up to 3,840 by 1,080 and 3,000 by 1,920 pixels together. For three of 1,920 by 1,080 side by
side it took x264, because the chip encodes no picture that is wider than 4,096. Of the chips of
Intel and AMD none has been tried.

`jobos client check` lists each of these as found or missing on the computer it runs on. For a
missing one it says what it is for. Where packages bring what is missing and the computer has `apt`,
or runs Windows or macOS, its last line installs all of them, and [`jobos setup`](setup.md) offers
to run that line. On a Windows without `winget` it names the setup, which fetches ffmpeg itself.
Elsewhere it names the Debian and Ubuntu package that brings each. On macOS it names the command
that builds the helper application. On Linux it looks for programs where a recorder finds them that
starts at login, and your terminal can find more. An ffmpeg that a Hermes agent has brought for
itself counts on no system: it is on the `PATH` of the agent's shell alone, and its path changes
with its version. Where your terminal finds an ffmpeg that does not count, the line names it and
says why. A sentence below the list says whether the recorder starts without what is missing.
Without ffmpeg it does not. `jobos client status` names a program that is gone as well.

While GNOME runs [JobOS's extension](leave-out.md#gnome-with-wayland), ffmpeg encodes the pictures,
and the check says that JobOS records without GStreamer's x264 encoder. Keep that one: without it no
picture is recorded once GNOME does not run the extension. On Wayland the check looks for the parts
of GStreamer with the program `gst-inspect-1.0`. Where that is missing, one line that is marked
`unknown` says that they could not be checked, and counts as nothing missing, because the recorder
itself does not use the program: install it to have them checked. The same line comes where the
program has not answered after two minutes, as can happen the first time that it runs on a slow
computer: check again later. The Python that the check names there is the one with which the
recorder asks the desktop for the screen.

On Linux [JobOS's icon](icon.md#on-a-linux-desktop) needs the GLib bindings for the system's Python
too, on Debian and Ubuntu the package `python3-gi`. For X11 the check does not list them, because
the recorder works without them there. The setup names them where they are missing.

## Installing

On Linux:

```
wget -nv -O- https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh
```

On macOS, and on a Linux without `wget`:

```
curl -LsSf https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh
```

Since macOS 26.4, Terminal can answer a pasted command with "Possible malware, Paste blocked".
[Apple says](https://support.apple.com/en-us/127377) that this comes where somebody seldom uses
Terminal and copied the command from a website or a chat. It is about pasting and not about JobOS.
Read [the script](https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh) first if you
like, and then press "Paste Anyway".

On Windows, in PowerShell:

```
irm https://raw.githubusercontent.com/jobos-tech/jobos/main/install.ps1 | iex
```

Then open a new terminal, because the old one may not find `jobos` yet, and [set the computer
up](setup.md). Nothing is recorded before you say yes to it there:

```
jobos setup
```

Or say this to a coding agent that runs commands on that computer, in the place of all these lines:

```
Install JobOS on this computer. Fetch https://raw.githubusercontent.com/jobos-tech/jobos/main/docs/agent-install.md with curl and follow it. Ask me before you install anything.
```

[The file](agent-install.md) is short and written for the agent. It has the agent tell you what is
recorded and where that stays, and wait for your yes before anything records. It leaves passwords
and the system's questions to you, and has the agent open no recording: the first picture of your
screen is for you to look at. A Hermes agent has followed it on virtual machines with Debian 13,
Ubuntu 26.04 and Windows 11, up to that picture. With a smaller model it sometimes ran the install
line before it had asked, which is why the sentence above ends as it does. It names `curl` because
an agent's tool for web pages can hand it an old copy: one agent was given a file that had been
replaced more than a day before, and asked for the yes without saying that JobOS notes the window in
front. No agent has followed the file on a real computer yet.

Either script installs JobOS for the account that runs it, with [uv](https://docs.astral.sh/uv/).
If there is no `uv` command, and no uv in the directory that uv's own installer puts it into, it
installs uv first, with that installer. Then it has uv put JobOS into its directory for tools,
asks the installed `jobos` for its version and says what to run next. uv installs JobOS from the
packed archive of this repository's main branch,
`https://github.com/jobos-tech/jobos/archive/refs/heads/main.tar.gz`, which it fetches itself:
the computer needs no Git for it. Where uv is installed first, its installer also changes the `PATH`
of terminals that are opened afterward. Nothing else is changed: no package manager is run but for
a Windows with [Smart App Control](#smart-app-control), nothing is started, and nothing needs
elevated rights. Each script begins with a comment that says what it does, to be read before it is
piped into a shell.

The scripts install JobOS on Python 3.13, which uv fetches where the computer lacks it: the
packages of the speech recognizer that makes transcripts
([Meetings and transcripts](meetings.md#meetings-and-transcripts)) are built for that Python on Linux,
Windows and macOS, and for no newer Python on all three. `jobos update` brings the installed JobOS
up to date later ([Bringing JobOS up to date](update.md#bringing-jobos-up-to-date)), and so does a
script that is run again, on Windows once nothing of JobOS runs there.

On a Mac without Xcode's command line tools, the `python3` of macOS and its `install_name_tool` are
programs of Apple's that open a dialog, which offers to install the tools. uv starts both, the
second for a Python that it has fetched. So the script starts uv with `DEVELOPER_DIR=/var/empty`
there: the two then look for the tools in that empty directory of macOS and end with an error
instead. What remains is a warning of uv's that it could not patch the install name of its Python's
library. That matters for building extensions of Python, and JobOS builds none.

Where the shell does not find `jobos` yet, the script names the command with its full path. A
terminal in which the script has just installed uv finds neither `jobos` nor `uv` by its name.
The script then says to open a new terminal, because uv's installer has put both on the `PATH`
of terminals opened afterward: on Linux and macOS with a line in the files that shells read, such
as `~/.profile`, `~/.bashrc` and `~/.zshrc`, and on Windows in the `PATH` of your account. Where
the shell finds `uv` and not `jobos`, the script names `uv tool update-shell`, which puts uv's
directory for tools on the `PATH` of terminals opened afterward. The setup says it once more, in
front of the first command that it names for afterward, and where it ends early. On Windows the
install line was tried for accounts whose names have accents, Cyrillic letters or an apostrophe.

The same by hand, from a clone:

```
git clone https://github.com/jobos-tech/jobos
uv tool install --python 3.13 ./jobos
```

Neither way installs the programs the recorder works through. Those come from the system, and `jobos
setup` offers to run the line that installs what is missing of them:

- **Debian and Ubuntu, X11:** `sudo apt install ffmpeg pulseaudio-utils x11-utils python3-gi`. The
  last one is for JobOS's icon.
- **Debian and Ubuntu, Wayland:** `sudo apt install ffmpeg pulseaudio-utils gstreamer1.0-tools
  gstreamer1.0-pipewire gstreamer1.0-plugins-base gstreamer1.0-plugins-bad
  gstreamer1.0-plugins-ugly python3-gi python3-dbus`. A GNOME desktop has most of these already.
- **Windows:** `winget install Gyan.FFmpeg --source winget`. The option names winget's own
  source: without it a winget that cannot reach another of its sources installs nothing. Then
  run `jobos client check`: where it still misses ffmpeg, open a new terminal. Pause the recording
  before winget updates ffmpeg, because Windows replaces no program that runs. On a Windows
  without `winget` nothing has to be installed: `jobos setup` fetches ffmpeg into a directory of
  JobOS's own ([Setting a computer up](setup.md)).
- **macOS:** an ffmpeg with VideoToolbox and Opus, which `brew install ffmpeg` brings where
  [Homebrew](https://brew.sh) is installed, and the helper application. `jobos client helper
  build` compiles it with Xcode's command line tools and puts it into the Applications directory
  of your account; `jobos setup` offers the same build. The application's
  [README](../helpers/macos/README.md) says what macOS asks for.

  On a Mac without Homebrew the line of `jobos setup` and `jobos client check` installs Homebrew
  first, by its own installer, which brings the tools too. It needs an account that administers the
  Mac, and Apple silicon ([Setting a computer up](setup.md)). JobOS finds an ffmpeg of Homebrew's
  also where your terminal does not, so it can do without the commands that Homebrew's installer
  names at its end. Where Homebrew is there and the tools are not, `xcode-select --install` brings
  them, and the dialog that it opens can lie behind the terminal's window.

  For a Mac with an Intel processor Homebrew has had no ready-made packages since September 2026. It
  builds ffmpeg and all that ffmpeg needs on the Mac itself, and on one of GitHub's machines that was
  not done after 45 minutes. An ffmpeg from elsewhere with the same two encoders will do as well.
  JobOS itself has not been tried on such a Mac.

### Smart App Control

Windows 11 has a protection of this name. Windows Security says of it: "If Smart App Control spots a
malicious or untrusted app it will block it to protect your device." It trusts a program that is
signed, or that Microsoft's service knows. On a new Windows it is in evaluation at first, and
Windows then switches it on or off by itself. Windows Security shows its state.

JobOS works with it switched on. That was tried on a virtual machine with Windows 11 25H2, on which
it was on before anything of JobOS was there: the install line, `jobos setup` with both recognizers,
a recording in which a word was found again, a restart, `jobos update` and `jobos uninstall`.
Windows refused nothing of it.

Some things are different there:

- **The Python.** Nobody has signed the Python that uv fetches. Where Smart App Control is on or in
  evaluation, the script installs JobOS on the Python of python.org, which is signed. If the
  computer has no Python 3.13 from there, `winget` installs it, for your account alone; 28.5 MB are
  fetched. A new account gets `winget` by itself some minutes after its first login, and the script
  asks Windows for it where it is not there yet. Where `winget` is missing even so, or brings
  nothing, the script ends before anything of JobOS is there. Run the line again in a few minutes
  then, or install Python 3.13 yourself before that, and no newer one: take "Windows installer
  (64-bit)" on the page of [Python 3.13.17](https://www.python.org/downloads/release/python-31317/).
  This Python stays when you remove JobOS, because other programs may use it.
- **The command.** uv writes `jobos.exe` anew on each computer, so Windows refuses it. Where Smart
  App Control is on, two small files do its work: `jobos.cmd` in PowerShell and in the command
  prompt, and `jobos` in Git Bash. The script makes these two, and an install by hand from a clone
  does not, so use the script there. Who had JobOS before Windows switched Smart App Control on
  keeps the program, and everything of JobOS that runs.
- **A text that somebody else has written does not belong on a line with `jobos.cmd`.** Windows
  gives that line to the command prompt before the file is opened. In a text with a quotation mark
  and a `&` or `|` behind it, the command ends there, and the rest of the text is run as a command
  of its own. Nothing in the file can prevent that. An agent hands such a text over by [the tools of
  JobOS](agents.md#giving-another-agent-the-recordings), and from Git Bash it arrives whole.
- **A word without a blank in which one of `&`, `|`, `<` and `>` stands** needs both kinds of
  quotation marks in PowerShell, as in `jobos server search acme '"Q&A"'`. In the command prompt
  `"Q&A"` is enough.
- **ffmpeg and some libraries of the recognizers** are not signed, and run because Microsoft's
  service knows them. Windows can refuse a new version of one until that service knows it. `jobos
  client check` says so of ffmpeg, and the recorder tries it again by itself.
- **The packages that JobOS needs** are at least a week old, also in the evaluation. uv takes no
  younger one at the install, at `jobos words install` and at an update that has to ask the network,
  because Windows could refuse a library in it. JobOS itself is the newest.
- **Hermes Agent.** Windows refuses the Python that the installer of its makers brings. So `jobos
  setup` offers their application for Windows there, which is signed. Its agent answered with the
  tools of JobOS, and was there again after a restart. Who has Hermes from that installer already
  can lose it by an update: [a report of November
  2026](https://github.com/NousResearch/hermes-agent/issues/148950) says that Windows refused a part
  of the Python that Hermes had fetched with one, and that its gateway stayed down.

## In a company's network

Many companies let their computers out through a proxy alone, and some of these proxies open each
encrypted connection and close it again with a certificate of the company's own authority. JobOS
needs no setting for that: what it fetches comes through the proxy that `HTTPS_PROXY` names, and it
trusts the authorities that the system trusts. It tells uv so with variables, and uv takes a
variable before what a `uv.toml` says. A recorder asks its JobOS server past any proxy, so that
server has to be reachable without one.

This was tried on Linux alone, on Debian 13 with GNOME, behind such a proxy of our own that
`/etc/environment` named. The install line, the setup to the first picture, the words with the
model for calls, `jobos update` and [the daily look for a newer
JobOS](update.md#being-told-of-a-newer-jobos) went through it. On Windows and on a Mac uv trusts
what the system trusts without being told, and nobody has used JobOS there behind such a proxy.
Only the install line was tried, on Windows 11 and before its last change. On a Mac the daily look
would get no answer, because Python does not read the keychain. A proxy that asks for a name and a
password was not tried.

Some proxies let known addresses through and no others. In December 2026 these were asked for:

| For | Addresses |
|---|---|
| The install line | `raw.githubusercontent.com`, `astral.sh`, `releases.astral.sh`, and those of `jobos update` |
| `jobos update` | `github.com`, `codeload.github.com`, `pypi.org`, `files.pythonhosted.org` |
| The daily look | `api.github.com` |
| ffmpeg, on a Windows without `winget` | `github.com`, `release-assets.githubusercontent.com` |
| Python, on a Windows with [Smart App Control](#smart-app-control) | `www.python.org`, and those of `winget` |
| The words | `pypi.org`, `files.pythonhosted.org`, and for calls `huggingface.co`, `cas-server.xethub.hf.co`, `us.aws.cdn.hf.co` |

A company can have rules on recording and on installing programs. Ask for them before the first
recording.

## Removing JobOS

```
jobos uninstall
```

shows what JobOS has put on this computer and asks before it changes anything. Until you say yes it
only looks, and asks `uv` and `hermes` where they keep things. The first question names what goes
with its yes. The second is about your recordings, the server's records and the settings, and is
asked where they can be deleted now. They stay unless you say yes to that one as well: without that
yes no recording is removed from this computer, not even one that the server has. What is in JobOS's
directories and not JobOS's is named before the first question, and stays.

After your answers the recorder ends and closes what it was recording. What is not delivered yet is
offered to the server that this computer is paired with, for thirty seconds at most, and the
computer leaves that server, as with `jobos client leave`. What did not arrive stays on this
computer, unless you have the recordings deleted, and no later pairing sends it. A server of this
computer ends after that, and what starts the two at login is removed. [JobOS's icon](icon.md) ends
then, and what starts it at login goes too. [Its extension](leave-out.md#gnome-with-wayland) leaves
GNOME, and your other extensions stay as they are. The rule of [KDE Plasma](setup.md#kde-plasma)
for notifications is on again where JobOS has switched it off. macOS remembers whether JobOS may
give notifications, and does not ask again when you install JobOS anew. The plugin leaves each
Hermes agent that JobOS was installed for, with the pictures of your screen that the agent looked
at, and with what Hermes had saved of the answers of the runs that wrote by themselves. The entries
that `jobos connect` made leave the settings of the AI agents. The logs and the working files go,
and so does an ffmpeg that JobOS has fetched itself. At last uv removes the tool. On Windows that is
left to you, with the line to run, because Windows removes no program that is running. Where
`jobos.cmd` does the work of the program ([Smart App Control](#smart-app-control)), the same line
removes it as well.

The command ends with what was removed, what was kept and where, and what it could not remove, with
the line that removes it by hand where there is one. Where something could not be removed, put that
right as it says and type the line given: it goes on from there. What you keep lies in the three
directories that `jobos paths` names, but for recordings that your settings place elsewhere. Run
`jobos paths` before, because it goes with the tool. If your JobOS does not know `jobos uninstall`
yet, `jobos update` brings one that does.

| Option | |
|---|---|
| `--yes` | removes JobOS without the first question |
| `--delete-data` | deletes the recordings, the records and the settings, without the second question |
| `--keep-tool` | leaves the command `jobos` installed |

Where nobody is there to answer, as in a script, the command removes nothing without `--yes`. `jobos
uninstall --yes` removes JobOS and keeps the recordings, the records and the settings. What else you
can meet:

- **Something runs or starts again.** While the recorder or the server still runs, or can be started
  at login by something that the command leaves, nothing that they use is removed. The command names
  what is in the way. Where it cannot be told whether one of them runs, it says so and treats it as
  one that does. One that you start while the files are being removed is named as well, and is not
  ended. Beside a recorder that has not ended the computer stays paired: that recorder goes on to
  deliver, and what the server has then leaves this computer. Where nothing can go now, the command
  asks nothing and says what comes first. Once the pairing has ended, no later one sends the
  recordings that stay, also where you had asked for them to be deleted. That needs a note in the
  state directory. Where none can be written, the command says so, and a later pairing for the same
  job on the same server does send them.
- **The computer is its own server.** Where the pairing cannot end yet, that server runs on, because
  the last recordings need it. Where you have ended it yourself before, the plan says what it leaves
  undone, and how to have that done first.
- **A link** in one of JobOS's directories, or in the place of one, stays with what it leads to, and
  the command names both. Where a link stands in the way of ending the pairing, the computer stays
  paired and JobOS's files stay with it. The command says so, and with which commands you go on.
  Where a link to the state directory or to `deletions.json` in it leads to a disk that is away,
  attach that disk first: the list of what you have had deleted is there, and without the list no
  recording is sent.
- **What you have had deleted** with `jobos client delete` and what is still here, or here again,
  goes with the first yes and is sent to no server. Where it still cannot be removed, the list of it
  stays, also after a yes to everything, and a JobOS that you install later does not deliver it.
- **What a server has** stays there, and its owner can delete it with `jobos server delete`. The one
  thing that the command asks a server for is what you have already had deleted, where the server
  has not done it yet. Before you remove a server, run `jobos client leave` on each other computer
  that is paired with it. `jobos server clients` lists them. Otherwise they go on recording and can
  no longer deliver.
- **An agent** that works for another JobOS of the account keeps the plugin and its pictures, and
  the plan says so. One that has the plugin and is not on JobOS's list is named, with the line that
  takes JobOS out of it. Hermes Agent 1.1.2 keeps a note that the plugin is off, and older copies of
  its own settings in `~/.hermes/backups/config`, in which the job's name and the server's address
  still stand. It also keeps the chats of its agents, with the transcripts that they read: [what a
  deletion does not reach](privacy.md#deleting-a-stretch) names the command that deletes those of
  the records. Where a gateway of Hermes runs, the command gives the line that starts it anew. Type
  that line in a terminal that can stay open: where no service runs the gateway, it runs there from
  then on. JobOS ends no gateway, also none that it had started for the records, because a messenger
  can hang on it. The command names what ends it and its start at login.
- **An entry of `jobos connect`** stays in the settings of an AI agent where you have changed it
  yourself, and where it starts another JobOS of the account. It also stays where JobOS cannot take
  it out, as without the command with which Claude Code, Codex or Gemini CLI changes its settings,
  and the tool stays with it then. The plan names each, and says how you take it out. An entry that
  you made yourself with `jobos mcp` is not looked for: take it out in the agent's settings. An
  agent that is open goes on with the JobOS that it had started. Start it again.
- **The tool stays** where uv keeps it together with JobOS's own files, and where the JobOS that you
  run is not uv's copy. The command says so. Where uv cannot remove it, the command gives the line
  for later. Where uv keeps JobOS elsewhere than usual, as after an install with `UV_TOOL_DIR` set,
  the line names the place: copy it whole, on Windows all of its lines.
- **Not JobOS's to remove** are uv, ffmpeg, Hermes and `chrome-use`, and on Linux the setting by
  which your programs run without a login. What a pass of an installed package keeps stays in any
  case, and is named. So are the speech models that were fetched for the words of calls, some 490
  MB, and 150 MB more where a job had a bot in Telegram: another program can use them too, and the
  command says what to delete if none does. So are the modules that Apple's Swift compiler keeps
  once it has built the application on a Mac, some 250 MB: other programs that are built in Swift
  use them too. macOS keeps a small cache for the graphics of the application, some 250 KB with
  nothing in it that was recorded, and the command names its directory. On Linux what the recorder
  and the server printed stays in the system's journal for as long as the system keeps it, with the
  names of recordings in it. On Windows what you have chosen in its settings for JobOS's icon and
  its notifications stays, in entries that Windows itself has made.
- **A second copy of JobOS** on the account ([`--home
  DIR`](privacy.md#a-second-copy-on-one-account)) is removed with `jobos --home DIR uninstall`. The
  directory `DIR` itself stays. As long as another copy starts at login or runs, the tool stays,
  also where that copy was installed as a tool of its own, and on macOS the helper application with
  its permissions. The command names that copy by its directory. Where the system does not tell
  that, as Windows of a copy that was started with `JOBOS_HOME` alone, it gives the number of the
  process that runs. Where the `hermes` command is missing too, the plugin stays in the agents,
  because nothing then tells whose it is.
- **Another JobOS with the same home,** as one that uv keeps in a second place, goes on with all
  that the two share. Where an entry for the start at login starts that one, or an entry of `jobos
  connect` in an AI agent does, the command removes its own tool, and of the server, the recorder,
  the icon and the entries in AI agents those that are its own. The plan names the rest as what
  stays, with the path of the other JobOS, and `--delete-data` deletes none of it.
- **Installed again,** JobOS finds what you have kept: the records, the jobs, the archive and the
  settings. What the recorder still had on this computer is moved aside when the computer is paired,
  for whichever job, and is not sent. `jobos client join` says where it is, and how much of it a
  server has.

Tried on Debian 13 with Xfce, with uv, systemd and Hermes Agent 1.1.2, by scripts and at the
desktop's own terminal: with either answer to the second question and with each option; with the
server on the same computer, and in a second home of the account in the place of another computer;
with a link in the place of the state directory, and with one to a disk that was away; with two
agents; beside a second copy of JobOS; and ended with Ctrl-C at several of its steps and run again.
That was before its last changes, among them what stays noted of a deletion while the disk with the
recordings is away, the counts of an agent's requests, and the notes that stay with a recording
which could not be removed.

Tried on macOS 27.2 as well, typed in Terminal: with a no to either question and with the option
that answers the second one beforehand, beside a second copy of JobOS, and where `uv` was not found.
What the plan named went, the recordings that were to stay were unchanged, and System Settings
listed JobOS no longer. No Hermes agent was on that Mac. On macOS 26.6 and 27.3.1 it was removed
with a yes to both questions, and only what the command had named was left. On 26.6 JobOS had been
installed again before that, over the records that a first removal had left, and had all of them.

Tried on Windows 11 too, typed in Windows PowerShell: with the same answers, beside a second JobOS
of the account and beside that of another account, with the recordings behind a junction, and with a
recorder that was started again meanwhile. What the plan named went, the recordings that were to
stay and what lay behind the junction were unchanged, and the lines that it printed removed what
they name and nothing else. After the last one no file, no program and nothing that starts at login
was left of the JobOS that was removed. Another time a second copy was removed while its recorder,
its server and its icon ran. No Hermes agent was on that computer.
