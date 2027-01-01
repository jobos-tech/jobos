# Bringing JobOS up to date

[All pages of the guide](README.md)

This page is for whoever has JobOS already. After it you can bring it up to date, have it tell you
[when there is a newer one](#being-told-of-a-newer-jobos), see which version is installed and which
one runs, and go back to the older JobOS with a copy of its records. An update also tells you [what
it records](#what-is-recorded-after-an-update) that you were not told before.

- [What an update does](#what-an-update-does)
- [On Windows](#on-windows)
- [The install line](#the-install-line)
- [Two JobOS on one account](#two-jobos-on-one-account)
- [Going back to the older JobOS](#going-back-to-the-older-jobos)
- [What was tried](#what-was-tried)
- [Which JobOS is installed, and which one runs](#which-jobos-is-installed-and-which-one-runs)
- [What breaks the installation on Windows](#what-breaks-the-installation-on-windows)
- [What is recorded after an update](#what-is-recorded-after-an-update)
- [Being told of a newer JobOS](#being-told-of-a-newer-jobos)

## What an update does

```
jobos update
```

brings JobOS to the newest commit of what it was installed from, which after an install from a clone
is the clone as it stands. Then it brings what runs, and what was made or copied from the older
JobOS, in line with the newer one. It begins without a question and says first what it will end and
start. It says that before it asks uv, so also where nothing is newer and both then go on running.
On a Linux computer with a server, a recorder and a Hermes agent it prints this, with uv's own lines
after the second:

```
JobOS 0.0.1 (4b066ec) is installed. The server and the recorder run and were started by their entries; both are started again after the update, and the recorder stops for a moment.
Asking uv for the newest ...
Installed: JobOS 0.0.1 (a27b6a9), in the place of 0.0.1 (4b066ec).
The server and the recorder were started again from the installed JobOS (the recorder had stopped for 9 s, and the recording begins some seconds after its start).
The Hermes agent at /home/you/.hermes has the plugin of this JobOS. A gateway that is running has it after `hermes -p default gateway restart`. A chat that goes on keeps what it was told when it began, until you write `/new` in it.
Up to date already: the systemd user unit jobos-server.service and the systemd user unit jobos-client.service.
```

- uv upgrades JobOS with `uv tool upgrade jobos --reinstall-package jobos`. That keeps what JobOS
  was installed from, the Python, and what was installed beside it, the speech recognizer for one.
  uv can end its own output with `Nothing to upgrade` where it has just installed the newer JobOS.
  What counts is the line that follows: `Installed:` with the JobOS that is installed now and the
  one whose place it took, or `Installed as before:` where that is the one from before.
- What an entry started is ended and started again, and nothing else ([Starting at
  login](setup.md#starting-at-login)). A server or a recorder that you started in a terminal goes on with
  the older version, and the command names the two commands that start it again. One that does not
  run is not started, and the command names it at its end with the line that starts it. One that
  runs from the installed JobOS already goes on running.
- [JobOS's icon](icon.md) is ended and started again like the two others, and comes back last. Where
  the recorder starts at login and there is no icon, the command names the one that puts it there,
  `jobos client icon on`. While macOS still asks whether JobOS may give notifications, the icon is
  left alone, because that question would end with it. The command says so, and
  `jobos update --finish` starts the icon again later.
- On GNOME with Wayland the [extension of the desktop](leave-out.md#gnome-with-wayland) becomes the
  one of the newer JobOS as well. GNOME takes a changed one up at your next login, and until then
  the one from before goes on. Where you use it and it has changed, the command says so at its end.
- A newer JobOS can record more than the one that you once said yes to, and an update asks you
  nothing. So on a computer that is recorded the command ends with [what you were not told
  yet](#what-is-recorded-after-an-update).
- An entry that is not as the newer JobOS writes it is written anew, also where you have changed it
  yourself, and macOS can then show a notice that JobOS or its Python can run in the background,
  which wants no answer. One that you have switched off stays off, and where its server or recorder
  was started again, the command says that the next login does not start it.
- On macOS the helper application is built again unless JobOS has noted that it was made from the
  sources of the installed version. Only an update makes that note, so the first one builds the
  application also where nothing in it has changed. The build takes about a minute. The recorder is
  ended for it, and a server that the update has ended starts again before it. JobOS signs the
  application with a certificate that it makes on the Mac, once. macOS goes by that certificate, so
  what you have allowed stays when the application changes, and an update asks you nothing. The
  first one that signs with the certificate is the exception: macOS asks for the screen and the
  microphone once more. The server and the recorder run again by then, and nothing is recorded until
  you have answered. In a terminal the command waits for your answers, for five minutes at most,
  and Ctrl-C ends the waiting, for one after a Deny for the screen, of which macOS does not tell it.
  Without one, as where an agent runs it, it does not wait. macOS goes on asking either way. If it
  does not let JobOS record the screen when the command ends, the command says so and how to change
  it, and its status is 1, and so does every later update until it is allowed. Beside a recorder
  that you started in a terminal the application is left as it is, and the command says how to have
  it built. The certificate has a price: another program that runs as you can use it too, sign
  itself as JobOS, and have the screen and the microphone without a question of macOS. Even without
  the certificate such a program can have JobOS's application record the screen, because macOS goes
  by the application and not by who starts it. How to do without the certificate, and how to be rid
  of it, is in [the application's README](../helpers/macos/README.md#the-signature).
- Each Hermes agent that JobOS was installed for gets the plugin of the newer JobOS, and a gateway
  that is running has it once you have started it again ([Giving a Hermes agent the
  recordings](agents.md#giving-a-hermes-agent-the-recordings)). What the plugin tells an agent of
  the job and of your replies is read when a chat begins. So a chat in your messenger that goes on
  over the update keeps the older words: write `/new` there once. Another agent that has the tools
  of `jobos mcp` has the newer ones once it is started again. An entry that `jobos connect` made is
  written anew where it does not start the installed JobOS any more, and the command names one that
  you have changed yourself ([Giving another agent the
  recordings](agents.md#giving-another-agent-the-recordings)).

Where a step fails, the command says which and why and starts again what it can. It ends with status
1 then, and `jobos update --finish` goes on from there. That fetches nothing, so it is also the
command for after an update by other means, such as the install line. Without a network nothing is
changed, and both go on running: run `jobos update` again once there is one.

## On Windows

**On Windows** a program that runs cannot be replaced, and `jobos update` is such a program itself.
So it has uv fetch the newest JobOS first, while everything runs. Where that is the one that is
installed, nothing is ended, but for once on a Windows with [Smart App
Control](install.md#smart-app-control) on or in evaluation: the packages that JobOS needs are chosen
anew then, none of them younger than a week. Otherwise the command opens a window, in which the
update goes on once the command, the server and the recorder have ended. After an install from
another source than an archive uv fetches only in that window, so the two are ended also where
nothing is newer. Where something takes longer than ten seconds to end, a line says what is waited
for, and for how long at the most. Leave the window open until it asks for Enter, and type no other
`jobos` command until then. One that you type while uv works does nothing and says so. If the window
is closed earlier, `jobos update --finish` goes on from there. Where anything else of JobOS runs,
nothing is changed, and the command says what to end, and what to start again after the update: a
server or a recorder that you started in a terminal, a setup that is still at work, or an AI agent
that has the tools of `jobos mcp`, which keeps a program of JobOS running for as long as it is open.

A program that is in uv's way all the same can cost you JobOS: uv removes the older one and cannot
put the newer one in its place. The window looks for that and has uv install JobOS anew, three times
at the most. JobOS can still be gone afterward, as where the window was closed while uv worked, or
after such an update of an older JobOS, whose window tried nothing again. uv has said `Executable
already exists: jobos.exe` then, or a `jobos` command says `uv trampoline failed to canonicalize
script path`. Your recordings and your settings are all there. Run the install line, and then `jobos
update --finish`, which starts again what the update had ended.

uv can also lose its receipt of a JobOS that runs on, and upgrades nothing without one. `jobos
update` then says so and names the install line, which installs JobOS anew. While JobOS runs on
Windows, that line first names what to end. What you had put beside JobOS has to be installed again
then, and nothing can name it for you, because only the receipt said what it was.

## The install line

**The install line** brings JobOS up to date as well. It is the way where uv cannot upgrade JobOS,
and for a JobOS that is too old to have `jobos update`:

```
curl -LsSf https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh
```

on Linux and macOS, and on Windows, in PowerShell:

```
irm https://raw.githubusercontent.com/jobos-tech/jobos/main/install.ps1 | iex
```

and on a Linux desktop that has `wget` and no `curl`:

```
wget -nv -O- https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh
```

It has uv upgrade JobOS in the same way, and says `Installed:` with the version and the one whose
place it took, or `JobOS was up to date already:`. It ends and starts nothing: run `jobos update
--finish` after it for the rest. Where the upgrade fails, the script says so and installs JobOS anew
from the archive of the main branch, whatever it was installed from before. What was installed
beside it then has to be installed again, as it has after a run with `JOBOS_SOURCE` set, which
installs from that source over the JobOS that is there. Where there was something, the script says
so and names `jobos words install`, which brings the recognizers back. Until then no word of a
screen or of a call is read. What is recorded meanwhile is read afterward, of the screens the last
seven days ([`back_days`](screen-words.md#the-recognizer-and-its-settings)). `jobos update --finish`
says it too, each time that you run it until the words are read again. Where no call had been made
into words here before, it says nothing of calls, so go by the script.

Where you had put a package of your own beside JobOS, such as a pass or an engine, the script names
it, and one line for uv that brings back all that was there, the recognizers too. Run that line
before anything else. JobOS names no line where you had told uv of an index or a directory to find
packages in, because another one's package can have the same name in the public index. An older
JobOS, to which you go back, does not know how to name them: look before that with `uv tool list
--show-with`.

[ARCHITECTURE.md](../ARCHITECTURE.md#install-and-upgrade) says why the script takes each of these
steps. On Windows the install line changes nothing while the server, the recorder or JobOS's icon
runs, or an agent that has the tools of `jobos mcp`. It says so and names `jobos update`, which ends
and starts again by itself what JobOS runs. For the install line it names these steps: end the three
with `jobos client stop`, `jobos server stop` and `jobos client icon off`, close the agent, run the
install line again, and start again what ran before: the server with `jobos server autostart on`,
and the recorder with `jobos client autostart on`, which brings the icon back too.

## Two JobOS on one account

Where uv keeps JobOS elsewhere than usual, as after an install with `UV_TOOL_DIR` set, `jobos update`
works there by itself. The install line that it prints names the place then: copy it whole, on
Windows all of its lines.

One account can have two JobOS, as one that was installed with `UV_TOOL_DIR` set beside one in the
usual place. An update of one of them leaves a server or a recorder whose entry starts the other as
it is, with the server's records, the plugin of the Hermes agents and the helper application on a
Mac, and names the other one by the path of its Python. `jobos server autostart on` and `jobos
client autostart on` have the JobOS that they belong to take the role over. An entry that `jobos
connect` made and that starts the other JobOS is left as well, and `jobos connect JOB AGENT` takes
it over.

## Going back to the older JobOS

A newer JobOS can keep the server's records in a newer form. It brings them to that form when it
first opens them, and `jobos update` says so before it does. An older JobOS does not open them
afterward, and ends with a line such as

```
jobos: /home/you/.local/share/jobos/server.db has schema 3, and this JobOS reads up to 2: a newer JobOS wrote it, and that is the one to run
```

`jobos update --finish` names what leads on from there as well: how to put back a copy of the
records that the older JobOS can read, where one is beside them, and the line that installs the
newest JobOS.

If you may want to go back, run `jobos update --copy-records`. It copies the records before the
newer JobOS opens them, to a file beside them with the name of the version that is about to do so,
such as `server.db.before-0.0.1-a27b6a9`. It keeps all that the records held then, also what you
delete later: `jobos server delete` names the copy and leaves it as it is. So delete it when you no
longer need it.

To go back, end the server with `jobos server stop`, and on Windows the recorder and the icon as
well, with `jobos client stop` and `jobos client icon off`. Then install the older JobOS with the
install line and its commit, which the first line of that update had named, `4b066ec` for instance:

```
curl -LsSf https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | JOBOS_SOURCE=https://github.com/jobos-tech/jobos/archive/4b066ec.tar.gz sh
```

On a Linux desktop that has `wget` and no `curl`, begin the line with `wget -nv -O-` in the place of
`curl -LsSf`. On Windows, in PowerShell:

```
$env:JOBOS_SOURCE = "https://github.com/jobos-tech/jobos/archive/4b066ec.tar.gz"
irm https://raw.githubusercontent.com/jobos-tech/jobos/main/install.ps1 | iex
```

Leave `jobos update --finish`, which the script names at its end, for the last step. If an update
since then has said that the server's records are brought to the form of the newer JobOS, the older
one cannot open them before the copy is back. `jobos paths` names their directory behind `data`. Go
there with `cd`, and type this with the name of your copy:

```
rm -f server.db-wal server.db-shm
cp server.db.before-0.0.1-a27b6a9 server.db
```

and on Windows:

```
Remove-Item server.db-wal, server.db-shm -ErrorAction Ignore
Copy-Item server.db.before-0.0.1-a27b6a9 server.db
```

If no update has said so, leave the records as they are. Start the server with `jobos server
autostart on`. Then start the recorder again from the older JobOS with the commands that `jobos
client status` names, and on Windows with `jobos client autostart on`. On a Mac it records through
the newer helper application, which stays, and macOS asks nothing. The recognizers do not come along
on the way back: where the script names `jobos words install`, run it now. At the very end run
`jobos update --finish`. Until then JobOS's icon, and the plugin of a Hermes agent, are those of the
newer JobOS.

The copy knows nothing of what came after it. Recordings that reached the server after it stay on
the disk, and nothing shows them any more. So go back soon, or not at all. A JobOS from before there
were downloads ([Saving a stretch with a command](page.md#saving-a-stretch-with-a-command)) also
leaves their video files on the disk when you delete the stretch, because it does not know them:
delete them before you go back. JobOS stays at that commit, and `jobos update` finds nothing newer,
until you run the same lines with `archive/refs/heads/main.tar.gz` in the place of
`archive/4b066ec.tar.gz`.

## What was tried

`jobos update` was tried from the archive of the main branch on Debian 13 with GNOME 48 on Wayland,
on Windows 11 and on macOS 27. JobOS had been installed with the install line and set up with `jobos
setup`, the server and the recorder ran by their entries for the login, and on Debian a Hermes agent
with a running gateway was beside them. Every recording was there afterward, and on Debian and
Windows the settings were as before. Where the newer JobOS writes its entries differently, they were
written anew, and the command said so. On Linux nothing was recorded for one to eight seconds: the
shortest on a desktop with X11, which was updated once, the longest on GNOME, which did not ask for
the screen again. On Windows the sound was missing for six to eight seconds and the picture for 11
to 16. An update from a JobOS that did not yet fetch before it ended both cost 23 to 31 seconds
there, and 43 to 52 on a laptop that ran on its battery. On the Mac it was one to 17 seconds where
macOS asked nothing, the longest where the helper application was built anew. Where it asked, which
it does for the last time in the update that brings the certificate, it was 20 to 39 seconds with
every question answered at once, and 91 where the person read each one first.

On each system it was also tried with nothing newer to install, without a network, with a recorder
that was paused, with a server or a recorder that was started in a terminal, and with
`--copy-records` and the way back. On Debian and Windows the recorder was switched off as well. On
Debian it was tried with a locked screen, with an entry that had been changed and with a download
that broke off. On Windows it was tried with the window closed too early, beside an agent that had
the tools of `jobos mcp`, and for an account whose name has a space and accents. On the Mac it was
tried with a locked screen, over SSH, by an agent's tool that ends a command after two minutes, with
macOS's questions refused and left without an answer, and without Apple's command line tools. A
deletion that waited for the server was carried out after an update that had ended and started both.
Beside another JobOS of the same account it was tried on Debian 13 with Xfce, and nowhere else. On
the Mac an update beside a Hermes agent was tried twice, and never with an account that was signed
in.

## Which JobOS is installed, and which one runs

A server that still runs an early JobOS cannot show that it holds the owner token, so `jobos server
stop`, `jobos server page`, `jobos setup` and the agent's tools say so and send it nothing. End it
with Ctrl-C in its terminal or, where it starts at login, with `jobos server autostart off` and
`jobos server autostart on`, and on Windows by logging out and in again.

`jobos --version` says which JobOS is installed. After an install from the archive, which is what
the install scripts make, and after one from a Git repository, it names the commit after the
version, as in `jobos 0.0.1 (7f424b4)`. `jobos client status` says when the recorder was started
from another JobOS than that one, and a server names the JobOS that it runs in the first line of its
log. So you can tell whether they have been started again since. For about fifteen seconds after an
update the status can also say that the server has not answered: the recorder is started first, and
asks again after that time. After an install from a clone `jobos --version` gives the version alone,
which is the same for every state of the clone. Then nothing tells you, and every update ends and
starts both again where their entries had started them.

## What breaks the installation on Windows

On Windows, do not run a command that makes uv build the installation anew while the server, the
recorder or the icon runs: `uv tool install --force`, `uv tool install --reinstall`, or an install
that names another Python than JobOS runs on. `uv tool install --python 3.13` can be one of these
also where JobOS runs on 3.13. uv then removes the installation in part and stops. No `jobos`
command is left, and a recorder that still runs records nothing. The way out is to end all of them,
as the `pythonw.exe` tasks in Task Manager where the `jobos` command no longer answers, and to run
the install line again, which then installs JobOS anew.

## What is recorded after an update

The setup tells you what JobOS records before it records anything. A newer JobOS can record more, so
`jobos update` tells you at its end what you were not told yet. On a computer with one screen that
was set up before JobOS noted the windows it prints this, once:

```
This update says for the first time what JobOS records on this computer, and it can be more than before:
JobOS also notes which window is in front, with its title, and from when to when nobody touches the keys or the mouse. `jobos client leave-out titles off` has it note the application without the title.
Password managers are left out of the pictures from the start, and you can add other applications: `jobos client leave-out`. A website or a document is left out by words in its title: `jobos client leave-out add --title WORDS`.
```

These are the sentences of the setup, as they are true on your computer, and with several screens
there is one that says which of them are recorded. On a Mac there is one more, with the browsers
that you have, unless JobOS has asked you about them before, you have private windows recorded, or
macOS does not let JobOS record the screen yet:

> Private windows of Safari, Chrome, Edge and Brave are recorded like any other window, until you
> let JobOS ask which windows are private: `jobos client leave-out private on`.

The recording goes on as it is, and each sentence names the command that changes what it says. The
next update repeats none of them. It says only what is new since, and never what you have chosen
yourself.

If you are an agent and bring JobOS up to date for a person, pass these lines on to them word for
word. They are not printed a second time.

Nothing is said on a computer that only keeps recordings, nor where the settings of the recorder or
your list of what is left out cannot be read, which `jobos client status` says. On Linux nothing is
said while nobody is logged in at the screen, and the first update after that says it. JobOS keeps
no text of what it told you, only a digest of each sentence, in `told.json` beside its other files.

## Being told of a newer JobOS

JobOS can look once a day whether there is a newer one. It asks you before it does: `jobos setup`
at its end, and `jobos update` at its end if you have not answered yet. Enter is a yes. Neither
asks without a terminal, as where an agent runs it, and JobOS does not look then. After a yes, the
server or the recorder asks GitHub for the newest commit while it runs ([What JobOS asks
GitHub](privacy.md#what-jobos-asks-github)). If that is another one than you have, `jobos client
status` ends with

```
There is a newer JobOS, from 30 December. `jobos update` brings it.
```

and the [view Computers](page.md#computers) of the server's page says the same of the JobOS on the
server's computer. The line is gone after the update. No notification comes, and JobOS never brings
itself up to date.

`jobos update --look` says whether JobOS looks, when it last did and what came of it, and updates
nothing. `jobos update --look on` and `jobos update --look off` switch it. If you want to stay with
the JobOS that you have, `off` ends the line as well.

Only a JobOS from the archive of the main branch looks, which is what the install line brings. To
one from a clone, from another address or from the archive of one commit `jobos update` brings what
that place has, which need not be the newest commit. Such a one does not look, and `jobos update
--look` says why. So you are told of no newer JobOS after you have gone back to an older one as
above.

A look that gets no answer holds nothing up, and the next one comes a day later. After a week
without an answer the status ends with

```
JobOS has not been able to find out since 30 December whether there is a newer one: `jobos update` tries it in another way.
```

The other way is uv. In a network that has no way out but a proxy, both need to know it. The look
goes through the one that `HTTPS_PROXY` or `ALL_PROXY` names, or else the settings of macOS or
Windows, and `NO_PROXY` counts. The server or the recorder makes the look, and a variable that only
your terminal has is known to uv and not to them. A proxy that speaks SOCKS, or whose address begins
with `https://`, is one that JobOS cannot use. It makes no look then and does not ask GitHub past
the proxy, while `jobos update` works, since uv can use one. This was tried with a stand-in for a
proxy and with no real one. [In a company's network](install.md#in-a-companys-network) has the
addresses that both ask.

A new Windows does not know the authority behind GitHub's certificate until one of its own programs
first needs it. JobOS then has `curl`, which is such a program, ask GitHub first, and Windows
fetches that authority.
