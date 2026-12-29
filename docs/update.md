# Bringing JobOS up to date

[All pages of the guide](README.md)

This page is for whoever has JobOS already. After it you can bring it up to date, see which version
is installed and which one runs, and go back to the older JobOS with a copy of its records.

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
Installed: JobOS 0.0.1 (a27b6a9).
The server and the recorder were started again from the installed JobOS (the recorder had stopped for 9 s, and the recording begins some seconds after its start).
The Hermes agent at /home/you/.hermes has the plugin of this JobOS. A gateway that is running has it after `hermes -p default gateway restart`.
Up to date already: the systemd user unit jobos-server.service and the systemd user unit jobos-client.service.
```

- uv upgrades JobOS with `uv tool upgrade jobos --reinstall-package jobos`. That keeps what JobOS
  was installed from, the Python, and what was installed beside it, the speech recognizer for one.
  uv can end its own output with `Nothing to upgrade` where it has just installed the newer JobOS.
  What counts is the line that follows: `Installed:` with the JobOS that is installed now, or
  `Installed as before:` where that is the one from before.
- What an entry started is ended and started again, and nothing else ([Starting at
  login](setup.md#starting-at-login)). A server or a recorder that you started in a terminal goes on with
  the older version, and the command names the two commands that start it again. One that does not
  run is not started, and one that runs from the installed JobOS already goes on running.
- An entry that is not as the newer JobOS writes it is written anew, also where you have changed it
  yourself. One that you have switched off stays off.
- On macOS the helper application is built again unless JobOS has noted that it was made from the
  sources of the installed version. Only an update makes that note, so the first one builds the
  application also where nothing in it has changed. The build takes about a minute. The recorder is
  ended for it, and a server that the update has ended starts again before it. JobOS signs the
  application with a certificate that it makes on the Mac, once. macOS goes by that certificate, so
  what you have allowed stays when the application changes, and an update asks you nothing. The
  first one that signs with the certificate is the exception: macOS asks for the screen and the
  microphone once more. The server and the recorder run again by then, and nothing is recorded until
  you have answered. In a terminal the command waits for your answers, for five minutes at most.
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
  recordings](agents.md#giving-a-hermes-agent-the-recordings)). Another agent that has the tools of `jobos
  mcp` has the newer ones once it is started again.

Where a step fails, the command says which and why and starts again what it can. It ends with status
1 then, and `jobos update --finish` goes on from there. That fetches nothing, so it is also the
command for after an update by other means, such as the install line.

**On Windows** a program that runs cannot be replaced, and `jobos update` is such a program itself.
So it opens a window, in which the update goes on once the command, the server and the recorder have
ended. The two are ended there also where uv then has nothing newer. Leave the window open until it
asks for Enter. If it is closed earlier, `jobos update --finish` goes on from there; where uv was
cut off and has left no `jobos` command, run the install line before that. Where anything else of
JobOS runs, nothing is changed, and the command says what to end: a server or a recorder that you
started in a terminal, or an AI agent that has the tools of `jobos mcp`, which keeps a program of
JobOS running for as long as it is open.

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
wget -qO- https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh
```

It has uv upgrade JobOS in the same way, and says `Installed:` with the version, or `JobOS was up to
date already:`. It ends and starts nothing: run `jobos update --finish` after it for the rest. Where
the upgrade fails, the script says so and installs JobOS anew from the archive of the main branch,
whatever it was installed from before. What was installed beside it then has to be installed again,
as it has after a run with `JOBOS_SOURCE` set, which installs from that source over the JobOS that
is there. [ARCHITECTURE.md](../ARCHITECTURE.md#install-and-upgrade) says why the script takes each of
these steps. On Windows the install line changes nothing while the server or the recorder runs, or
an agent that has the tools of `jobos mcp`. It says so and names the steps: end both with `jobos
client stop` and `jobos server stop`, close the agent, run the install line again, and start both
again.

A newer JobOS can keep the server's records in a newer form. It brings them to that form when it
first opens them, and `jobos update` says so before it does. An older JobOS does not open them
afterward, and ends with a line such as

```
jobos: /home/you/.local/share/jobos/server.db has schema 3, and this JobOS reads up to 2: a newer JobOS wrote it, and that is the one to run
```

If you may want to go back, run `jobos update --copy-records`. It copies the records before the
newer JobOS opens them, to a file beside them with the name of the version that is about to do so,
such as `server.db.before-0.0.1-a27b6a9`. To go back, end the server, install the older JobOS,
delete `server.db-wal` and `server.db-shm` where they are there, and copy that file over
`server.db`. The copy knows nothing of what came after it. It keeps all that the records held then,
also what you delete later: `jobos server delete` names the copy and leaves it as it is. So delete
it when you no longer need it.

`jobos update` was tried on Debian 13 with GNOME 48 on Wayland, with uv itself, with the systemd
units of a real server and a real recorder, and with JobOS installed from a directory and not from
the archive of the main branch. It took four seconds, and the desktop did not ask for the screen
again. Nothing was recorded for about six seconds, and the two recordings that were open reached the
server. An update that found nothing newer left both running, and one in which uv failed ended
nothing. An entry that had been changed was written anew, one that was switched off stayed off, and
a recorder that did not run was not started. A deletion that waited for the server was carried out
after an update that had ended and started both. `jobos update --finish` ended and started both
after the install script had installed another JobOS.

From the archive of the main branch, `jobos update` was tried on Debian 13 beside a server that its
systemd unit had started. It went from one commit to a newer one and started the server again. A
second update found nothing newer and left the server running. The install line brought up to date a
JobOS from there that was too old to have `jobos update`. No recorder ran in these trials.

The way back to the older JobOS with the copied records was tried on Debian 13 with a real server,
and with stand-ins for uv and systemd. With uv itself, `--copy-records` and a server or a recorder
that was started in a terminal have not been tried. Nor has any update beside a Hermes agent, on
macOS, where it builds the helper application, or on Windows, where it opens a window.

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

On Windows, do not run a command that makes uv build the installation anew while the server or the
recorder runs: `uv tool install --force`, `uv tool install --reinstall`, or an install that names
another Python than JobOS runs on. uv then removes the installation in part and stops. No `jobos`
command is left, and a recorder that still runs records nothing. The way out is to end both, as the
`pythonw.exe` tasks in Task Manager where the `jobos` command no longer answers, and to run the
install line again, which then installs JobOS anew.
