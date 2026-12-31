# The helper application for macOS

macOS grants the screen and the microphone to an application. `JobOS.app` is the small application
that holds these permissions for JobOS. It captures the screens, the sound the Mac plays and the
microphone with ScreenCaptureKit and writes them to its standard output. The recorder's capture
module ([`jobos/client/recorder/macos.py`](../../jobos/client/recorder/macos.py)) starts it, puts
the pictures and the samples on the clock and hands them to `ffmpeg`, which writes the segments.

The application is written in Swift and uses nothing but the frameworks of macOS. Its sources are
part of the JobOS package, in
[`jobos/client/recorder/macos_app`](../../jobos/client/recorder/macos_app), so that an installed
JobOS can build the application on the Mac it runs on.

Tried on macOS 27.2 on Apple silicon, in a virtual machine: `jobos client helper build` and the
offer of `jobos setup` to run it, the questions of macOS about JobOS and about a terminal,
recordings by a recorder that starts at login and by one that was started in a terminal, Stop
Sharing in the menu bar, and builds that differ from the one before them, signed ad hoc and signed
with the certificate that JobOS makes. macOS asked once more at the first build with that
certificate and nothing at the next ones, one of them after a restart, by an update over SSH with
nobody at the screen. The microphone heard nothing there. The second screen that it recorded there
was a virtual one. A Mac that is not a virtual machine has not been tried, and neither has a monitor
on a cable or a MacBook whose lid is closed.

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

The command builds the sources of the JobOS that is installed. `jobos update` builds the
application again where JobOS has not noted that it was made from the installed sources. After an
update by other means, `jobos update --finish` or this command does it. The command replaces the
application as a whole, and an application that is there stays as it was when the build fails.

It replaces no application while a recorder runs, because a running recorder loses the screen once
another application is in the place of the one it works through. `jobos client stop` ends the
recorder first, and `jobos client autostart on` starts it again if it is the one that starts at
login.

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

The application's picture is `JobOS.icns` among the sources. macOS shows it in its questions and in
its lists. The drawing is code, in [`jobos/client/mark.py`](../../jobos/client/mark.py), and after a
change of it `python3 -m jobos.client.mark` writes the file anew.

### The signature

macOS ties what a person has allowed to the signature of the application.

- Without further settings the build signs with a certificate that JobOS makes on this Mac, once.
  macOS then goes by the certificate and not by the one build. What was allowed holds for every
  later build, and macOS asks nothing when the application changes.
- With `JOBOS_SIGN_IDENTITY` the build signs with that identity from your keychain, given by its
  name or its SHA-1 fingerprint (`security find-identity -p codesigning` lists them), and JobOS
  makes none:

  ```
  JOBOS_SIGN_IDENTITY="JobOS signing" jobos client helper build
  ```

  A self-signed code-signing certificate is enough. As long as every build is signed with the same
  certificate, the permissions stay.
- With `JOBOS_SIGN_IDENTITY=-` the build signs ad hoc (`codesign -s -`), which needs no certificate.
  An ad hoc signature stands for one exact build, and what was allowed to one build does not hold
  for another. The build is signed in this way as well where JobOS can make no certificate, and the
  command says why.

`jobos update` and `jobos setup` build the application in the same way. The variable has to be set
for each command that builds.

While macOS has its entry for the application before, it does not even ask about the new one, and
the switch of that entry in System Settings stands at on and has no effect. So where macOS goes by
something else after a build than before it, the command has macOS forget that entry and ask about
the new application. That is so after an ad hoc build that differs from the one before, and once
where the kind of signature changes, as at the first build with the certificate. The entry for the
titles of browser windows ([Permissions](#permissions)) goes too, because macOS would show its
switch as on and refuse the new application. A build does not ask about that one again: where you
had allowed it, the build names the command that asks.

JobOS keeps its certificate, with the key, in a keychain file of its own,
`jobos-signing.keychain-db` in the directory `~/Library/Application Support/JobOS/config/signing`.
The password of that file lies beside it, and only your account can open the directory. The file is
not in your list of keychains. `codesign` finds it in the list of a home directory that it alone
gets, `home` in the same directory. Where the file cannot be used any more JobOS makes another
certificate, and macOS asks once more. Where it cannot be used at the moment only, as on a full
disk, an application that is signed with a certificate stays as it is, and the command says why and
ends with status 1. If that does not pass, delete the directory: the next build then makes another
certificate, and macOS asks once more.

That key has a price. Another program that runs as you can use it too and sign itself as JobOS, and
macOS then gives it the screen and the microphone without asking you. Such a program can already
read what JobOS has recorded on this Mac. Even without the key it can have JobOS's application
record the screen, because macOS goes by the application and not by who starts it. With
`JOBOS_SIGN_IDENTITY=-` no key is made, and macOS asks you after every update that changes the
application. These lines remove a key that is there:

```
signing=~/Library/"Application Support"/JobOS/config/signing
security delete-keychain "$signing/jobos-signing.keychain-db"
rm -r "$signing"
```

The application that is installed goes on recording with what you have allowed it. The next build
makes another certificate, unless the variable says otherwise.

The application is not notarized. Gatekeeper refuses such an application when a browser has
downloaded it, which is one more reason to build it where it runs.

## Permissions

All are in System Settings, under Privacy & Security. JobOS records with the first two, and asks you
about the others before macOS does:

| Permission | What it is for |
|---|---|
| Screen & System Audio Recording | the pictures of the screen and the sound the Mac plays |
| Microphone | your own voice |
| Automation, for each browser | which windows of Chrome, Edge and Brave are private |
| System & App Protection Override, on macOS 27.0 to 27.2 Device Control and Data Access, before that Accessibility | which windows of Safari are private |

Neither `jobos client allow` nor a build asks for the last two. [The page on what is left
out](../../docs/leave-out.md#chrome-edge-and-brave-on-a-mac) says what JobOS does with them and
which command asks.

The third is for Apple Events. In the application `Events.swift` alone sends them: it asks these
browsers for the mode, the place and the title of their windows. They go to the process of a browser
that runs, so none is started. macOS asks the person in a window that has the sentence of
`NSAppleEventsUsageDescription` in it, and the application is signed with Apple's entitlement for
Apple Events, without which the hardened runtime lets it send none. macOS asks where the application
does so with a prompt: once the person has said yes to JobOS's question, for a browser that runs,
and later in the recording for one that did not.

The fourth is for what windows say to a screen reader. `Titles.swift` alone uses it: it asks Safari
for its windows, and each window for its number and once for its title. macOS 27.2 puts a program on
the page of this permission, switched off, as soon as the program looks whether it has it. A program
that a terminal has started puts the terminal there. So nothing looks before the person has said yes
to JobOS's question, and then the application does it in its own name. macOS 27.3 can give the
permission for single applications. It says yes to a program that asks without a name as soon as one
application is allowed, whichever that is, so JobOS names Safari there.

Tests read the sources and fail for anything beyond that (`tests/test_events_mac.py`,
`tests/test_titles_mac.py`). What follows is about the first two.

macOS gives a permission to the application that is responsible for a process, and that is the
one that started the chain of programs. So there are two cases:

- **The recorder is started through the application** (`JobOS run`, below), as the launchd agent
  of `jobos client autostart on` does it. Then JobOS itself needs the permissions. To be asked for
  them, run

  ```
  jobos client allow
  ```

  It has macOS open the application, waits for your answers, for five minutes at most, and ends
  with what macOS allows the application. After a Deny for the screen press Ctrl-C, which ends the
  wait: macOS does not tell the application of it. Without a terminal, as where an agent runs it,
  the command waits for nobody and ends with status 1 and what is to be answered. The application
  goes on asking without the command.

- **The recorder is started by hand in a terminal.** Then everything it starts counts as part of
  the terminal application, and that one needs the permissions. To be asked in its name, run the
  program inside the bundle in that terminal:

  ```
  ~/Applications/JobOS.app/Contents/MacOS/JobOS
  ```

  What you allow then holds for every program that is started in that terminal.

In both cases:

1. macOS asks for the microphone. Choose Allow.
2. macOS asks for the screen. Choose Open System Settings and turn the application on in the list
   there; macOS wants your password for that.
3. Two more windows can follow, and either can lie on top of the other, so go by what they say.
   Where the application "is requesting to bypass the system private window picker and directly
   access your screen and audio", choose Allow. Where it "may not be able to record the contents of
   your screen until it is quit", choose Later: JobOS needs no new start. The recording runs while
   they are open.

The program waits for the first answer for as long as that question stands, because it asks for the
screen only after it. A second one that is started meanwhile asks nothing and ends with the first.
From the first answer on it waits for five minutes at most, and ends as soon as the screen is
allowed. A Deny does not end it: until the screen is allowed, macOS tells the application the same
before your answer and after it. Run the command again if the screen still is not allowed. macOS shows its question for the screen only
once, so from the second time on the program opens that page of System Settings itself. Where the
switch there is on and JobOS still may not record, the entry belongs to another build: select it,
press the minus sign under the list, and run the command again. macOS then asks once more.

A build puts another application in the place of the one that is there. One that still waits for an
answer then ends, although its question stays on the screen, and the new one asks. So macOS can ask
for the microphone twice in the same words: choose Allow each time. A microphone that was refused
can only be turned on in System Settings, under Microphone. So answer before you restart the Mac: a
restart while that question stands counts as a refusal.

Without the microphone the recorder records the screen and what the Mac plays, and its status says
that your voice is missing. When you allow it while the recorder runs, your voice is recorded from
some seconds later on, in a new file. Without the screen it records nothing.

JobOS's icon has macOS ask for one thing more: whether JobOS may give notifications. [JobOS's
icon](../../docs/icon.md#macos-asks-first) says where that question stands and how a no is changed.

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
| `JobOS agent PLIST` | prints whether macOS starts the launchd agent of that file at login: `on`, `off` where it is switched off under Login Items in System Settings, or `unknown` |
| `JobOS titles` | has macOS ask for the fourth permission, and ends |
| `JobOS browsers front DIRECTORY` | prints what macOS says of each browser that `list.json` there has under `asked` or `events`, as `{"com.google.chrome":"allowed"}`. The other words are `refused`, `open` where macOS has not asked the person yet, and `gone` where that cannot be told because the browser does not run |
| `JobOS browsers front DIRECTORY ask` | the same, once macOS has asked the person about those under `events` that run |
| `JobOS state` | prints what macOS allows of the first two, for example `{"asks_browsers":true,"every_screen":true,"hears_titles":true,"leaves_out":2,"microphone":"granted","screen":true}` |
| `JobOS screen WIDTH HEIGHT FPS` | writes each changed picture of the main screen as raw NV12 |
| `JobOS screen WIDTH HEIGHT FPS SCREEN SCREEN...` | the same with all of these screens in one picture |
| `JobOS sound` | writes what the Mac plays and the microphone, as packets of 16-bit samples |
| `JobOS run PROGRAM ARGUMENT...` | runs a program as its child and passes a request to stop on to it |
| `JobOS face PROGRAM ARGUMENT...` | the same for the program of JobOS's icon, for which it shows the icon and gives the notifications |
| `JobOS windows` | prints the windows on the screen, from front to back, with their titles |
| `JobOS windows front DIRECTORY` | the same, and with it what the browsers of `list.json` there say, where macOS lets the application ask them: the title that a window of one under `asked` gives a screen reader, and `private`, `ordinary` or `perhaps private` for a window of one under `events` |
| `JobOS judge FILE` | answers the cases in a file, for the tests |

`screen` and `sound` are for the capture module; the head of `main.swift` describes what they write
and how they end. A `SCREEN` is `DISPLAY,LEFT,TOP,WIDTH,HEIGHT`: the number by which macOS knows the
screen, and its place in the picture. With `front DIRECTORY` as their last words they leave out the
applications that `list.json` in that directory names, and `screen` writes into `now.json` beside it
what it sees. A build whose `state` has no `leaves_out` does not know these words, one without
`every_screen` knows no `SCREEN`, one without `hears_titles` neither knows `titles` nor asks a
browser for them, and one without `asks_browsers` neither knows `browsers` nor sends an Apple Event.
These two say no more than that: whether macOS allows it is what `browsers` says.

`run` is for a launchd agent that starts the recorder through the application, so that macOS counts
everything the recorder starts as JobOS. `PROGRAM` is a path; the `PATH` is not searched.

`face` is for the launchd agent of the icon, because macOS shows the icons and the notifications of
applications alone. The two programs exchange lines over their pipes, which the head of `Face.swift`
describes. `JobOS face` without a program ends with status 0, and an application that does not know
the word ends with 2. Where macOS has the application quit, it ends with 1, and launchd starts it
again.

## What else the recorder needs

An `ffmpeg` on the `PATH` that has the `h264_videotoolbox` encoder and `libopus`. This prints one
line for each when they are there:

```
ffmpeg -hide_banner -encoders | grep -E 'h264_videotoolbox|libopus'
```

## What does not work

- The one picture of several screens has 4,096 by 2,304 pixels at most, because the H.264 encoder of
  macOS takes no more. A screen with more than one pixel per point gives some up first: beside a
  monitor of 2,560 by 1,440 pixels, which keeps all of them, a MacBook's screen of 1,512 by 982
  points has 1,536 by 996 in the recording. Where that is not enough, all are made smaller together:
  two such monitors side by side to 2,048 by 1,152 each, in which small text is harder to read.
  `jobos client screens main` records the main one alone, in its own size.
- The application is written for Macs with Apple silicon. `build.sh` builds for the processor of
  the Mac it runs on, but an Intel Mac has not been tried.
- It does not run on macOS before 15.
- With the ad hoc signature every changed build has to be allowed again
  ([The signature](#the-signature)).
- The application is not notarized, whatever signs it, so it cannot be passed on to another Mac
  through a download.
- That the application is older than the installed JobOS is said only where it lacks something: the
  status names it where the application does not know the list of what is left out, and `jobos
  client icon on` where it cannot show the icon. Of other changes in its sources nothing is said.
- A recorder that is started from a terminal runs with the terminal's permissions.

## Removing it

`jobos uninstall` removes the application together with JobOS, after it has had macOS forget the
permissions and has removed the note that the application has asked before. It takes only the one in
`~/Applications`, where `jobos client helper build` puts it, and names any other. The application
stays as long as another copy of JobOS on the account starts at login or runs. Where another
application has JobOS's identifier, macOS is not asked to forget, because it would take the
permissions from both. The command then gives the lines below. The certificate with which JobOS
signs the application goes with JobOS's working files, also where the application stays.

By hand, run these while the application is still there, because macOS looks it up:

```
tccutil reset ScreenCapture tech.jobos.recorder
tccutil reset Microphone tech.jobos.recorder
tccutil reset AppleEvents tech.jobos.recorder
tccutil reset Accessibility tech.jobos.recorder
tccutil reset AccessibilityPerTarget tech.jobos.recorder
defaults delete tech.jobos.recorder
```

The fifth is for macOS 27.3 and later, which keeps the permission for single applications apart: the
fourth leaves that one in force. An older macOS does not know the word.

Write the identifier into each of them: without it `tccutil` takes the permission from every
application of the account. Then delete the application, `~/Applications/JobOS.app`, if it is
JobOS's: `defaults read ~/Applications/JobOS.app/Contents/Info CFBundleIdentifier` prints
`tech.jobos.recorder`. The certificate that it was signed with is no part of it: [The
signature](#the-signature) says how to remove that.

A build that was ended can leave a directory `.jobos-build-...` in `~/Applications`. `jobos
uninstall` removes one that holds nothing but what the build made, and leaves and names any other.
If there is a `replaced` in it, that is the application that was there before the build. Move it
back before you delete the directory.

`jobos uninstall` was tried on macOS 27.2. The application was gone afterward, and so was the
certificate with its keychain. The account's list of keychains was as before. System Settings no
longer listed JobOS, neither for the screen and the microphone nor under Login Items. Once it was
installed again, macOS asked for both anew. Only its question at the start of the recording did not
come again, because macOS keeps that answer itself. An application with another identifier stayed,
also one at `~/Applications/JobOS.app`. Where a second one had JobOS's identifier, that one stayed,
with what macOS allows it. While the server of another copy of JobOS ran, JobOS's application stayed
too.
