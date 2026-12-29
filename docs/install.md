# Installing JobOS

[All pages of the guide](README.md)

This page is for whoever puts JobOS on a computer, or takes it away again. After it `jobos` is
installed there, with the programs of the system that the recorder works through. The next step is
[setting the computer up](setup.md), and nothing is recorded before that.

## What it needs

- Python 3.11 or newer. JobOS brings one Python package besides the standard library: `tzdata`, the
  rules of the time zones, which is data and is installed with JobOS. Transcripts of meetings need a
  speech recognizer, and the words on the screens one for text. Both are installed apart from JobOS
  ([Meetings and transcripts](meetings.md#meetings-and-transcripts), [The words on the
  screens](screen-words.md#the-words-on-the-screens)).
- `ffmpeg`, on the server and on every recorded computer.
- On a recorded computer, what its system needs for the screen and the sound:

| System | Besides ffmpeg | Tried on |
|---|---|---|
| Linux with X11 | `pactl`, `xdpyinfo` | Debian 13 with Xfce |
| Linux with Wayland | `pactl`, GStreamer with its PipeWire source and its x264 encoder, and the system's Python with the D-Bus and GLib bindings | Debian 13 with GNOME 48, and no other Wayland desktop |
| Windows | nothing | Windows 11, without a graphics chip |
| macOS 15 or later | Xcode's command line tools, with which `jobos client helper build` builds a helper application on the Mac ([`helpers/macos`](../helpers/macos/README.md)) | macOS 27.2 on Apple silicon |

Each was tried in a virtual machine with one screen and without a real microphone. On Windows that
was before the recorder itself held every capture module to the pairing and the pause. On macOS the
pause has been tried since, and the end of a pairing has not.

`jobos client check` lists each of these as found or missing on the computer it runs on. For a
missing one it names the Debian and Ubuntu package that brings it, for ffmpeg the command that
installs it on Windows and on macOS, and on macOS the command that builds the helper application.
The last line says whether the recorder starts without what is missing. Without ffmpeg it does not.
On Wayland the check looks for the parts of GStreamer with the program `gst-inspect-1.0`. Where
that is missing, one line that is marked `unknown` says that they could not be checked, and counts
as nothing missing, because the recorder itself does not use the program: install it to have them
checked. The Python that the check names there is the one with which the recorder asks the desktop
for the screen.

## Installing

On Linux and macOS:

```
curl -LsSf https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh
```

On Windows, in PowerShell:

```
irm https://raw.githubusercontent.com/jobos-tech/jobos/main/install.ps1 | iex
```

On a Linux desktop that has `wget` and no `curl`, the line is:

```
wget -qO- https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh
```

Or say this to a coding agent that runs commands on that computer:

```
Install JobOS on this computer. Read https://raw.githubusercontent.com/jobos-tech/jobos/main/docs/agent-install.md and follow it.
```

[The file](agent-install.md) is short and written for the agent. It has the agent tell you what
is recorded and where that stays, and wait for your yes before anything records. It leaves passwords
and the system's questions to you, and has the agent open no recording: the first picture of your
screen is for you to look at. No agent has followed it on a real computer yet.

Either script installs JobOS for the account that runs it, with [uv](https://docs.astral.sh/uv/).
If there is no `uv` command, and no uv in the directory that uv's own installer puts it into, it
installs uv first, with that installer. Then it has uv put JobOS into its directory for tools,
asks the installed `jobos` for its version and says what to run next. uv installs JobOS from the
packed archive of this repository's main branch,
`https://github.com/jobos-tech/jobos/archive/refs/heads/main.tar.gz`, which it fetches itself:
the computer needs no Git for it. Where uv is installed first, its installer also changes the `PATH`
of terminals that are opened afterward. Nothing else is changed: no package manager is run, nothing
is started, and nothing needs elevated rights. Both scripts are short and begin with a comment that
says what they do, to be read before they are piped into a shell.

The scripts install JobOS on Python 3.13, which uv fetches where the computer lacks it: the
packages of the speech recognizer that makes transcripts
([Meetings and transcripts](meetings.md#meetings-and-transcripts)) are built for that Python on Linux,
Windows and macOS, and for no newer Python on all three. `jobos update` brings the installed JobOS
up to date later ([Bringing JobOS up to date](update.md#bringing-jobos-up-to-date)), and so does a script
that is run again.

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
directory for tools on the `PATH` of terminals opened afterward.

The same by hand, from a clone:

```
git clone https://github.com/jobos-tech/jobos
uv tool install --python 3.13 ./jobos
```

Neither way installs the programs the recorder works through. Those come from the system:

- **Debian and Ubuntu, X11:** `sudo apt install ffmpeg pulseaudio-utils x11-utils`
- **Debian and Ubuntu, Wayland:** `sudo apt install ffmpeg pulseaudio-utils gstreamer1.0-tools
  gstreamer1.0-pipewire gstreamer1.0-plugins-base gstreamer1.0-plugins-bad
  gstreamer1.0-plugins-ugly python3-gi python3-dbus`. A GNOME desktop has most of these already.
- **Windows:** `winget install Gyan.FFmpeg --source winget`. The option names winget's own
  source: without it a winget that cannot reach another of its sources installs nothing. Then
  run `jobos client check`: where it still misses ffmpeg, open a new terminal.
- **macOS:** an ffmpeg with VideoToolbox and Opus, which `brew install ffmpeg` brings where
  [Homebrew](https://brew.sh) is installed, and the helper application. `jobos client helper
  build` compiles it with Xcode's command line tools and puts it into the Applications directory
  of your account; `jobos setup` offers the same build. `xcode-select --install` brings the tools,
  and the dialog that it opens can lie behind the terminal's window. The application's
  [README](../helpers/macos/README.md) says what macOS asks for.

## Removing JobOS

A command that removes JobOS comes with a later commit. Until then, the first two of these lines end
the recorder and the server and switch off their start at login ([Starting at
login](setup.md#starting-at-login)), and the last one has uv take the program away:

```
jobos client autostart off
jobos server autostart off
uv tool uninstall jobos
```

One that you started in a terminal ends with `jobos client stop` or `jobos server stop`, before the
last line. The recordings, the records and the settings stay in the three directories that `jobos
paths` names, until you delete them. Run that command first: it goes with the program.
