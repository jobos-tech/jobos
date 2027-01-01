# Installing JobOS on a person's computer

The makers of JobOS wrote this file for a coding agent that was asked to install JobOS. If you are
that agent, follow the steps in their order. Whoever asked you is called the person here. JobOS
records the screen and the sound of their computer, so some of the steps are theirs and not yours.
If you are the person, the [guide](README.md) is for you, and it has every command of this file.

Did a web tool give you this text? Then fetch the file again with curl or wget, and follow what that
gives you. A web tool can hand out a copy that is days old, or a part of it, and says neither. Run
the commands on the computer that is to be recorded, under the account of the person at its screen.
Where one fails, show the person its whole answer, and take no way around it that is not named here.

## What stays the person's

- **The yes to being recorded.** Ask for it in plain words, and wait for it, before you install
  anything and before you run the command that starts the recording.
- **Passwords.** Never type one and never ask for one. The person runs a command that needs one.
- **The system's questions about the screen and the microphone.** The person answers them.
- **The sign-in of a model's provider,** where the person wants an agent to use the recordings.

What you read goes to the provider of your model. So open no recording, no picture of the screen and
no transcript. Of what JobOS keeps, read only what the commands below print.

## 1. Look at the computer

1. Find out the system and its version, and on Linux the desktop and whether it is X11 or Wayland.
2. JobOS supports four desktops: Windows 11, macOS 27 on Apple silicon, Ubuntu with GNOME on
   Wayland, and Debian with Xfce on X11. What is built for others stays, and nobody develops it
   further for now. If this computer is none of the four, tell the person so, and that JobOS may not
   record there, and ask whether to go on. JobOS was tried on these, each time in a virtual machine
   without a real monitor or a real microphone. Tell the person that too:
   - Linux with X11: Debian 13 with Xfce
   - Linux with Wayland: Debian 13 with GNOME 48, Ubuntu 26.04 and 24.04, and KDE Plasma 6.3
   - Windows: Windows 11, without a graphics chip and with one of NVIDIA, and Windows 10 22H2
   - macOS 15 or later: macOS 26.6, 27.2 and 27.3 on Apple silicon
3. Find out how much room is free on the disk of the person's home directory, and tell them. JobOS
   needs 6.5 GB, on a Mac 8, and takes no recording with less than 5 free. Eight hours can be 3 GB.
4. Find out whether there is a `jobos` command already. If `jobos --version` answers, run `jobos
   client status` and tell the person first whether this computer is being recorded now, and for
   which job. Then stop and ask what they want: the guide says how to [bring JobOS up to
   date](update.md). For another job, `jobos client leave` has to end this pairing before the setup.

## 2. Say what is recorded, and ask

Tell the person this, in their own language:

> A recorded computer records its screen, the sound it plays and its microphone, while somebody is
> logged in, the screen is not locked and recording is not paused. In a call, that includes what the
> other people say. JobOS also notes which window is in front, with its title, and from when to when
> nobody touches the keys or the mouse. The recordings go to the server the computer is paired with
> and to nowhere else: JobOS has no service of its own, and nothing in it sends data to anyone but
> that server. The connection is not encrypted yet: the server speaks plain HTTP.

The guide says more under [What is recorded, and where it goes](privacy.md). Add that the setup
below makes this computer its own server, so the recordings stay on it until the person deletes
them, and that JobOS starts at every login. The missing encryption matters for a server elsewhere.
On GNOME with Wayland add that password managers are recorded until the person's next login.
On a Mac add that it shows [no notifications](setup.md#notifications-on-a-mac) while JobOS records.

Then ask, and wait for the answers. Ask the first by itself, with no answer marked as recommended:

1. Do they want this computer to be recorded? Without a plain yes, stop here.
2. What is the job called? A job is a customer, an employer or a project, kept apart from others.
3. Are the recordings to stay on this computer? For a JobOS server on another, steps 5 and 6 differ.
4. Shall JobOS read the words on their screens and those said in their calls, so that they can be
   searched? This computer does it alone, with about 700 MB to fetch and 1 GB on the disk.

## 3. Install JobOS

This file has a part "What stays the person's" and seven numbered sections. If one of them is
missing in what you have read, your reader has cut the file: fetch it whole, with curl or wget.

- Linux: `wget -nv -O- https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh`
- macOS, and a Linux without `wget`:
  `curl -LsSf https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh`
- Windows, in PowerShell:
  `irm https://raw.githubusercontent.com/jobos-tech/jobos/main/install.ps1 | iex`

This records nothing. Each script says at its top what it does, and what it installs first if
missing: uv, and on some Windows computers Python. Tell the person so before, and that your program
may ask them and call the line dangerous: it runs a script from the web. The answer is theirs.

The script ends with the command that sets the computer up: do not run it yet. If it names `jobos`
by its full path, your shell does not find the name. Use that path in the commands below.

## 4. Install what the recorder needs

`jobos client check` lists what the recorder needs as found or missing, and changes nothing. With
`apt` or `winget`, and on a Mac, its last line installs what is missing. These lines install it all:

- Debian and Ubuntu, X11: `sudo apt install ffmpeg pulseaudio-utils x11-utils python3-gi`
- Debian and Ubuntu, Wayland: `sudo apt install ffmpeg pulseaudio-utils gstreamer1.0-tools
  gstreamer1.0-pipewire gstreamer1.0-plugins-base gstreamer1.0-plugins-bad
  gstreamer1.0-plugins-ugly python3-gi python3-dbus`
- Windows: `winget install Gyan.FFmpeg --source winget`. Without `winget` the setup fetches ffmpeg
- macOS: `brew install ffmpeg` with Homebrew, and `xcode-select --install`, which opens a dialog.
  Without Homebrew the last line of the check brings all three

That one and those with sudo want a password: the person runs them in their own terminal. Another
Linux has the same programs in its packages. Check again, on Windows in a new terminal. Go on when
no more is missing than the setup brings: a Mac's helper application, or ffmpeg without `winget`.

## 5. Set the computer up

This starts the recording. Run it only after the person's yes, with the job's name for `Acme`:

```
jobos setup --job Acme --yes --no-wait
```

It asks nothing itself: `--yes` starts JobOS now and at every login, and installs [the extension of
GNOME](leave-out.md#gnome-with-wayland). But on Wayland and macOS the system asks the person. Tell
them so before you run it, and leave the answer to them. GNOME's dialog says that an app wants to
share the screen, without naming JobOS. Tell them to press Share and nothing else: a single screen
is chosen already, and a click on it undoes that. Of several they choose those to record. macOS asks
[for the microphone and for the screen](../helpers/macos/README.md#permissions). The command waits
for the answer: let it run for ten minutes. After a no, or no answer, run `jobos client allow` once
the person wants it. That asks again, or on a Mac after a Deny opens the list in which they turn
JobOS on. There it does not wait without a terminal, and says what to answer. After a minute or two
of recording macOS asks for notifications, top right: the mouse on it, Options, then Allow.

If they want the words read, run `jobos words install` next, for one of the two with `screens` or
`calls` behind it. If it names a line with `winget`, the person runs it, because Windows asks for
consent, and then you begin again. On Windows this command and `jobos update` go on in a window. Run
no other `jobos` command until the person tells you that the window asks for Enter.

For a server on another computer the person runs `jobos setup` in a terminal of their own instead.
It asks for a code that is not for you to read ([More computers](setup.md#more-computers)).

## 6. Have the person see that it records

1. `jobos client status` says `The recorder is recording the screen and the sound.` If it says
   anything else, tell the person what, and go on once it records.
2. The first recording has twenty seconds and is delivered shortly after. A minute after the end of
   the setup, run `jobos server frame acme -o screen.jpg` on the computer that has the server, in
   the person's home directory, where they find the picture. `acme` is the job's short name, which
   the setup printed. This saves a picture of the recorded screen, and prints the name of the file
   and the time of the picture. If nothing is recorded yet, run it again five minutes later.
3. Do not open the file. Give the person its full path and that time, and ask them to open it. They
   should see their own screen as it was then. Wait until they say that they do.

## 7. Say how to stop it and how to remove it

Tell the person this, and that they type it in a terminal and how they open one. Then you are done:

- `jobos client pause` stops the recording until `jobos client resume`, or for a time: `--for 30m`.
- `jobos client delete --last 15m` deletes what was recorded in the last fifteen minutes.
- `jobos server page --open` shows a day in their browser. They run it, and not you.
- `jobos uninstall` removes JobOS again ([Removing JobOS](install.md#removing-jobos)). They run it,
  because it asks about their recordings. If you run it for them one day, `jobos uninstall --yes`
  keeps their data: tell them where that lies, which `jobos paths` names, and delete none of it.
- `jobos update` brings JobOS up to date. JobOS can ask GitHub once a day whether there is a newer
  one. The setup has left that off: run `jobos update --look on` if the person agrees to it.
- No agent uses the recordings yet: `--yes` gives them to none and installs none. What an agent
  reads goes to the provider of its model. If the person asks for one, [the guide](agents.md) says
  how for Hermes and for others. The sign-in at the provider is theirs.
- Hermes can also write the record of each meeting and of each day by itself. For each its model
  reads the whole transcript, which counts toward the person's plan or key, and Hermes has to run in
  the background. Tell them so and ask. After a yes run `jobos hermes install acme --records on
  --evening 18:30`. It gives Hermes the recordings too, and says what starts it if it does not run.
