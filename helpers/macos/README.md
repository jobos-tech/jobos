# The helper application for macOS

macOS grants the screen and the microphone to an application. `JobOS.app` is the small application
that holds these permissions for JobOS. It captures the main screen, the sound the Mac plays and
the microphone with ScreenCaptureKit and writes them to its standard output. The recorder's
capture module ([`jobos/client/recorder/macos.py`](../../jobos/client/recorder/macos.py)) starts
it, puts the pictures and the samples on the clock and hands them to `ffmpeg`, which writes the
segments.

The application is one Swift file and uses nothing but the frameworks of macOS. Its sources are
part of the JobOS package, in
[`jobos/client/recorder/macos_app`](../../jobos/client/recorder/macos_app), so that an installed
JobOS can build the application on the Mac it runs on.

Tried on macOS 27.2 on Apple silicon, with the application built by its script as that was
before `jobos client helper build` existed: the permissions for a recorder started in Terminal,
and recordings. The command, the offer of `jobos setup` to run it, and the start at login
through launchd have not been tried on a Mac.

## Building

Build it on the Mac that is to be recorded. That Mac needs:

- macOS 15 or later, the first version whose ScreenCaptureKit delivers the microphone together
  with the screen;
- Xcode or its command line tools (`xcode-select --install`), for `swiftc` and `codesign`.

```
jobos client helper build
```

compiles the application, which takes about a minute, and puts it at `~/Applications/JobOS.app`,
in the Applications directory of your account. The directory is made if it is not there, and
nothing needs an administrator's rights. `jobos setup` offers the same build where the
application is missing, and `jobos client check` says whether it is there.

The command builds the sources of the JobOS that is installed. Nothing builds the application
anew when JobOS is updated: run the command again for that. It replaces the application as a
whole, and an application that is there stays as it was when the build fails.

The recorder takes the first application that is there: the one its settings name, the one in
`~/Applications`, the one in `/Applications`. To keep it somewhere else,

```
jobos client helper build --to /opt/apps
```

writes `/opt/apps/JobOS.app` and prints the line for the recorder's settings (`recorder.json` in
the `config` directory that `jobos paths` prints), which have to name the program inside the
bundle:

```
{"app": "/opt/apps/JobOS.app/Contents/MacOS/JobOS"}
```

The recipe is the shell script among the sources. In a clone of the repository it can be run by
itself: `sh jobos/client/recorder/macos_app/build.sh` writes `build/JobOS.app` beside the script,
and with a directory as its argument it writes `JobOS.app` into that directory.

### The signature

macOS ties what a person has allowed to the signature of the application.

- Without further settings the build signs ad hoc (`codesign -s -`), which needs no certificate.
  An ad hoc signature stands for one exact build. After a rebuild that differs, macOS no longer
  applies what was allowed before, and the permissions have to be given again.
- With `JOBOS_SIGN_IDENTITY` the build signs with that identity from your keychain, given by its
  name or its SHA-1 fingerprint (`security find-identity -p codesigning` lists them):

  ```
  JOBOS_SIGN_IDENTITY="JobOS signing" jobos client helper build
  ```

  A self-signed code-signing certificate is enough. As long as every build is signed with the
  same certificate, the permissions stay.

The application is not notarized. Gatekeeper refuses such an application when a browser has
downloaded it, which is one more reason to build it where it runs.

## Permissions

Both are in System Settings, under Privacy & Security:

| Permission | What it is for |
|---|---|
| Screen & System Audio Recording | the pictures of the screen and the sound the Mac plays |
| Microphone | your own voice |

macOS gives a permission to the application that is responsible for a process, and that is the
one that started the chain of programs. So there are two cases:

- **The recorder is started through the application** (`JobOS run`, below), as the launchd agent
  of `jobos client autostart on` does it. Then JobOS itself needs the permissions. Open it once
  to be asked for them:

  ```
  open -n -W ~/Applications/JobOS.app
  ```

- **The recorder is started by hand in a terminal.** Then everything it starts counts as part of
  the terminal application, and that one needs the permissions. To be asked in its name, run
  this in that terminal; it runs the program inside the bundle, which asks:

  ```
  jobos client allow
  ```

In both cases:

1. macOS asks for the microphone. Choose Allow.
2. macOS asks for the screen. Choose Open System Settings and turn the application on in the list
   there; macOS wants your password for that. If it then offers Quit & Reopen, either answer is
   fine.
3. When the first recording starts, macOS asks once more: the application "is requesting to
   bypass the system private window picker and directly access your screen and audio". Choose
   Allow. The recording runs while this question is open.

The program waits for up to five minutes and ends as soon as the screen is allowed. macOS shows
its question for the screen only once. Run the command again if the screen is still not allowed:
from the second time on the program opens that page of System Settings itself. A microphone that
was refused can only be turned on in System Settings, under Microphone.

Without the microphone the recorder records the screen and what the Mac plays, and its status says
that your voice is missing. Without the screen it records nothing.

While the recorder runs:

- The menu bar shows that the screen is shared. Stop Sharing there pauses the recording, and the
  recorder stays paused until you resume it.
- About once a month macOS asks whether the application may go on recording the screen and the
  sound. The recording continues while that question is open.

## The command line

The program is `JobOS.app/Contents/MacOS/JobOS`.

| Command | What it does |
|---|---|
| `JobOS` | asks for the permissions that are missing, as described above |
| `JobOS state` | prints what macOS allows, for example `{"microphone":"granted","screen":true}` |
| `JobOS screen WIDTH HEIGHT FPS` | writes each changed picture of the main screen as raw NV12 |
| `JobOS sound` | writes what the Mac plays and the microphone, as packets of 16-bit samples |
| `JobOS run PROGRAM ARGUMENT...` | runs a program as its child and passes a request to stop on to it |

`screen` and `sound` are for the capture module; the head of `JobOS.swift` describes what they
write and how they end. `run` is for a launchd agent that starts the recorder through the
application, so that macOS counts everything the recorder starts as JobOS. `PROGRAM` is a path;
the `PATH` is not searched.

## What else the recorder needs

An `ffmpeg` on the `PATH` that has the `h264_videotoolbox` encoder and `libopus`. This prints one
line for each when they are there:

```
ffmpeg -hide_banner -encoders | grep -E 'h264_videotoolbox|libopus'
```

## What does not work

- Only the main screen is recorded. A second screen is not.
- The application is written for Macs with Apple silicon. `build.sh` builds for the processor of
  the Mac it runs on, but an Intel Mac has not been tried.
- It does not run on macOS before 15.
- With the ad hoc signature every changed build has to be allowed again
  ([The signature](#the-signature)).
- The application is not notarized, whatever signs it, so it cannot be passed on to another Mac
  through a download.
- Nothing says that the application is older than the sources of the JobOS that is installed.
- The start at login, `jobos client autostart on`, has not been tried on a Mac. A recorder that
  is started from a terminal runs with the terminal's permissions.
- The application has no icon.

## Removing it

Delete the application, `~/Applications/JobOS.app`. Two commands remove what macOS keeps for it,
the permissions and the note that the application has asked before:

```
tccutil reset All io.github.jobos-tech.jobos.recorder
defaults delete io.github.jobos-tech.jobos.recorder
```
