# What is left out of the recording

[All pages of the guide](README.md)

JobOS can leave applications out of what it records. The password managers that it knows are on the
list from the start, and you can put any other application on it. Look whether [yours is
there](#the-list). A website or a document is left out by [words in its
title](#a-website-or-a-document).

It also leaves out the private windows of browsers, wherever the browser tells it which windows are
private. On a Mac that is Firefox from the start, Chrome, Edge and Brave once macOS lets JobOS ask
them, and Safari only with a permission that reaches further ([Private windows of
browsers](#private-windows-of-browsers)).

It does this on a Mac, on Windows and on Linux with X11, and on GNOME with Wayland once an
[extension of the desktop](#gnome-with-wayland) tells JobOS which windows are open:

| System | What becomes of an application on the list |
|---|---|
| macOS | its windows are in no picture, and what it plays is left out. A program without any window, such as one that only runs in the background, is not known to macOS there, and is heard. The microphone goes on and hears what comes out of the loudspeakers. The rest of the screen and all other sound are recorded |
| Windows | while one of its windows can be seen, the whole picture is plain gray. The sound goes on, with what the application plays |
| Linux with X11 | while one of its windows can be seen, the whole picture is plain gray. The sound goes on, with what the application plays |
| GNOME with Wayland | with the extension as on Linux with X11. Without it, it is recorded like everything else |
| other desktops with Wayland | it is recorded like everything else. JobOS does not ask these desktops for their windows, and [supports](install.md#what-it-needs) none of them |

Where the whole picture is gray, that goes for all screens in it. One such window on any of them is
enough. Once the picture has been gray for a quarter of an hour in which you were at the computer,
[a notification](icon.md#when-nothing-is-recorded) names the application. A window that is left out
by its title is treated in the same way, but on a Mac that window alone is missing from the picture,
and what its application plays is recorded.

Where nothing is left out, `jobos setup`, `jobos client status` and `jobos client leave-out` say so.
Pause the recording before you open your password manager there. A pause can end by itself:

```
jobos client pause --for 5m
```

- [The list](#the-list)
- [A website or a document](#a-website-or-a-document)
- [Private windows of browsers](#private-windows-of-browsers)
- [Chrome, Edge and Brave on a Mac](#chrome-edge-and-brave-on-a-mac)
- [Safari on a Mac](#safari-on-a-mac)
- [What the recording of a Mac shows](#what-the-recording-of-a-mac-shows)
- [What the recording of a Windows computer shows](#what-the-recording-of-a-windows-computer-shows)
- [What the recording of Linux with X11 shows](#what-the-recording-of-linux-with-x11-shows)
- [GNOME with Wayland](#gnome-with-wayland)
- [Changing it](#changing-it)
- [What is noted of the windows](#what-is-noted-of-the-windows)
- [Where the list is kept](#where-the-list-is-kept)
- [Where the helper application is older](#where-the-helper-application-is-older)

## The list

These password managers are on it from the start:

| System | Password managers |
|---|---|
| macOS | 1Password, Bitwarden, Enpass, Keeper, KeePassXC, Keychain Access, LastPass, MacPass, NordPass, Passwords, Proton Pass, RoboForm |
| Windows | 1Password, Bitwarden, KeePassXC, NordPass, Proton Pass |
| Linux | 1Password, Bitwarden, Enpass, Keeper, KeePassXC, NordPass, Passwords and Keys, Proton Pass, Secrets |

One that is not among them is recorded until you [put it on the list](#changing-it).

`jobos client leave-out` shows what is left out, and what that means on your computer. On a Mac it
can print this:

```
Left out of what this computer records:
  Signal                  you put it on the list on 14 March
  1Password, Bitwarden, Enpass, Keeper, KeePassXC, Keychain Access, LastPass, MacPass,
  NordPass, Passwords, Proton Pass, RoboForm
                          password managers, which JobOS brings
  private windows         of Firefox, and of no other browser
Private windows of Safari are recorded like any other window, until you let JobOS ask which
windows are private: `jobos client leave-out private on`.
KeePassXC is left out of the picture now, and the rest is recorded.

An application on this list is in no picture and in no word that JobOS takes from your screen,
from the moment its window comes up until it has gone.
The sound of the application itself is left out too, and all other sound goes on, so that a
call does not end because you look up a password; the microphone goes on as well, with your own
voice and with what comes out of the loudspeakers, so pause JobOS while you talk in such an
application.
JobOS goes by the application's own window: what another program shows of it, such as its name
in the Dock or the task bar, a notification, a page in the browser or a text that you copied,
is recorded, and what was recorded before stays.
JobOS also notes which window is in front, with its title, and from when to when nobody touches
the keys or the mouse. `jobos client leave-out titles off` has it note the application without
the title. Of an application on this list it notes only that something was left out.

`jobos client leave-out add NAME` puts an application on the list, `remove NAME` takes one off.
`add --title WORDS` leaves out a website or a document by words in its title,
`remove --title WORDS` takes them off.
```

So these things are recorded although the application is on the list:

- **What a password manager shows in the browser,** such as the window of its extension or the list
  under a field. That window is the browser's. Look passwords up in the application, or pause.
- **A website,** such as your bank's, in an ordinary window of a browser, unless [words in its
  title](#a-website-or-a-document) are on the list as well.
- **A notification** with a code or a message. That window is the system's, and it does not say
  whose text it shows. The settings of your system can switch the text off. A Mac shows none while
  JobOS records, unless [you have allowed that](setup.md#notifications-on-a-mac).
- **A window that you minimize on a Mac.** It leaves a small picture of itself in the Dock, and that
  picture is recorded. Close the window or quit the application instead. Or have macOS minimize
  windows into the application's icon: System Settings, Desktop & Dock, "Minimize windows into
  application icon".
- **The desktop and the task bar,** where you put the file manager on the list. Its windows with
  files are left out, and the desktop with its icons and the task bar are recorded. On a Mac the
  icons on the desktop are left out as well, because they are in a window of the Finder.
- **The application inside another window,** as in that of a remote desktop, or a console program
  in the window of a terminal.
- **A call in the application, on Windows and on Linux.** The sound goes on there. Pause JobOS for
  such a call.
- **Some small pictures and menus on Linux,** which are named below, for
  [X11](#what-the-recording-of-linux-with-x11-shows) and for [GNOME with
  Wayland](#gnome-with-wayland).

## A website or a document

JobOS leaves a website out by words in its title, so a site whose title does not have the words is
recorded, and a page is recorded until its title is there. No system tells JobOS the address of a
page. It tells the title of a window, and in a browser that is the title of the page in front. Take
words that stand there on each page of the site, such as the name of your bank:

```
jobos client leave-out add --title "Example Bank"
jobos client leave-out windows
jobos client leave-out remove --title "Example Bank"
```

From the first line on every window is left out that has these words in its title, in whichever
browser and whichever application: the bank's pages, a document of that name, a chat with that name
above it. Capital and small letters are the same, and the words have to stand there one after the
other as you give them, also inside of longer ones.

**Open the page and call the second line.** It shows each open window with the words that catch it.
Where it shows none behind your browser, the title of that page does not have the words. Look into
some more pages of the site then, and put other words on the list besides.

While the page is in front in a window that can be seen, the picture is plain gray on Windows and on
Linux. On a Mac this window is missing from the picture, with the menus of its application, and the
rest of the screen is recorded. JobOS notes for that time that something was left out, and not the
title.

These things are recorded all the same, the ones first that matter most:

- **A page whose title does not have the words.** Every page has a title of its own, and nothing
  says that all pages of a site have the name of the site there. The page on which you sign in can
  have another one, and a statement that you open as a PDF file mostly has the name of the file.
- **The page until its title is there.** In trials with Chrome, Edge and Firefox on Linux with X11
  the title came in time: nothing of a page was in the recording, whether it was opened in the same
  tab, in a new one or in a new window, or its tab was chosen. But some sites write their title only
  once the page is there, with a script. Such a page is recorded until then.
- **What the page plays, and what is said in a call on it.** The sound goes on, on a Mac as well: a
  browser's sound belongs to no page. Pause JobOS for such a call.
- **The name of the page where the browser itself shows it:** on its tab, also behind the one in
  front, in the history, and in the task bar. A tab behind the one in front catches nothing.
- **What leaves the page,** such as a text that you copy, or a file that you save from it and open.
  The window of the file has a title of its own.

On the way from one page of a site to the next a browser can show the old page for as long as the
new one takes, and the title of the old one has gone by then. So a window stays left out for two
seconds after the words have gone from its title. When you leave the site, you miss the first two
seconds of what comes then. Where a page takes longer than that, the old one is recorded from the
third second on, until the title of the new one is there. In Chrome and Edge a part of the address
on the list prevents that, such as `examplebank.com`, because they write the address where a page
has no title yet. Firefox writes only its own name there.

JobOS refuses words with fewer than three characters. It also refuses the name of a browser, which
can stand in the title of all of its windows, and what stands in the title of JobOS's own page.

JobOS tells your words to no server and to no agent. The status and the icon say that a window is
left out by its title, and not by which words.

A desktop that tells JobOS no windows tells it no titles either. The first line says so there.

If you want a whole site left out for sure, open it in a private window that [JobOS
knows](#private-windows-of-browsers) and close that window afterward, or keep one browser for such
pages and put that browser on the list.

## Private windows of browsers

**On a Mac JobOS leaves out the private windows of Firefox from the start, and those of Chrome,
Edge, Brave and Safari only if you allow it what that takes.** For the first three that is one click
for each ([Chrome, Edge and Brave on a Mac](#chrome-edge-and-brave-on-a-mac)), and for Safari a
permission that reaches much further ([Safari on a Mac](#safari-on-a-mac)). Until then they are
recorded there like any other window.

JobOS goes by what a browser says of its own window, in every language that the browser has. Some
browsers say it on one system and not on another:

| Browser | macOS | Windows | Linux with X11 |
|---|---|---|---|
| Firefox | left out (162) | left out (162) | left out (162 and ESR 153) |
| Edge | left out if you allow it (159) | left out (159) | left out (159) |
| Chrome | left out if you allow it (159) | left out (159) | recorded (159) |
| Brave | left out if you allow it (159) | left out (159) | recorded (159) |
| Opera | recorded, not tried | left out (142) | recorded (143) |
| Vivaldi | recorded, not tried | recorded (8.3) | recorded (8.3) |
| Chromium | recorded, not tried | recorded, not tried | recorded (156) |
| Safari | left out if you allow it (27) | | |

The version that was tried stands in brackets. The systems were macOS 27, Windows 11 and Debian 13
with Xfce. On GNOME with Wayland the column for X11 holds as well once [the
extension](#gnome-with-wayland) runs. It was tried there with Firefox (162 and ESR 153) and with
Edge (159). The private windows of every browser that is not in this table are recorded, and so are
all private windows on the other desktops with Wayland, and on GNOME without the extension.

Where those of your browser are recorded, you can do one of three things:

- **Take a browser whose private windows JobOS knows.** Firefox is one on all three systems.
- **Leave the whole browser out,** with its ordinary windows: `jobos client leave-out add Safari`.
- **Pause the recording** before you open the window: `jobos client pause --for 10m`.

To see how it is with your own browser, open a private window and call `jobos client leave-out
windows`. It says `private` behind the browser's name where JobOS knows the window for a private
one. A new version of a browser can say it in other words, and then its private windows are
recorded until a newer JobOS knows these.

A private window that JobOS knows is treated like a window of an application on the list. On a Mac
it is missing from the picture, and the rest of the screen is recorded. On Windows and on Linux the
whole picture is plain gray while any part of it can be seen, so close it when you have what you
need. Ordinary windows of the same browser are recorded as ever.

- **The sound goes on,** on a Mac as well. What a private window plays is recorded.
- **The title of its page is recorded where the desktop shows it,** such as on the button that a
  minimized window has in the task bar. On a Mac the Dock has a small picture of the window then. So
  close a private window, and do not only minimize it.
- **When a browser opens a window, the picture can stand still for up to a second.** JobOS waits
  until the window has said what it is, so that nothing of a private one gets into a picture. A
  browser needs longer than that where it hangs or the computer is very busy. On Windows the picture
  is gray then until Chrome, Brave, Opera or Firefox has said it, for ten seconds at the most. After
  that, and on other systems after the first second, the window is recorded until it has said that
  it is private. Not so with Safari, Chrome, Edge and Brave on a Mac: their window is missing from
  the picture then, until the browser has answered. Where a window is closed before it has said
  anything, the picture stands still for a moment longer, until it can show nothing of it.
- **What leaves the private window is recorded,** such as a file that you save from it and open, a
  text that you copy into another window, or a video that it shows in a small window of its own.
  Chrome on Windows does not say of that small window that it belongs to a private one.

If you want private windows recorded like all others, say so. It counts from then on, and `on`
undoes it:

```
jobos client leave-out private off
```

## Chrome, Edge and Brave on a Mac

These three browsers tell a program which of their windows are private, if macOS lets the program
ask them. JobOS does that with the ordinary release of each. For macOS a Beta, Dev, Canary or
Nightly is another application, and its private windows are recorded. JobOS asks for three things:
which windows are private, where each one is, and its title. By the last two it finds the window in
the picture. It reads no page and changes nothing in the browser, and of the answers it keeps
whether a window is a private one, and not the words.

`jobos setup` asks you whether you want this, once the recording has begun, if one of the three is
installed. Enter is yes. Neither you nor macOS is asked about a browser that is on your own list,
because none of its windows is recorded. This command does it later:

```
jobos client leave-out private on
```

Then macOS shows a window for each of these browsers that is open: "JobOS" wants access to control
"Google Chrome". Choose Allow. The permission holds for that one browser. It would let JobOS do more
there than it does, which is why the window speaks of documents and data and of actions, and has a
sentence of JobOS's own below that.

**About a browser that is not open macOS asks later,** the first time that you open it while JobOS
records. So its window can come up in the middle of something else, but only once for each browser.
Until you have answered, no window of that browser is in the recording.

After Don't Allow macOS does not ask again, and the private windows of that browser are recorded
like any other window. The switch is in System Settings, under Privacy & Security, Automation,
JobOS. There you also take the permission back. JobOS notices either within half a minute, or with
the next window that the browser opens.

Two windows that lie exactly on each other and have the same title are told apart by what JobOS knew
of them before. Where it knew neither, as when the recording begins, and one of them is private,
both are left out until one is moved or shows another page. `jobos client status` calls a window
that is left out for such a reason `perhaps private`.

## Safari on a Mac

Safari tells only a screen reader which of its windows are private. macOS lets a program hear that
with one permission, and this permission reaches much further. macOS 27.3 calls it "System & App
Protection Override" and says of it in System Settings: "Apps that override system and app
protections can fully control your Mac and apps, which allows them to gain access to all of your
data." The releases from 27.0 to 27.2 call it "Device Control and Data Access" and say of it in
System Settings: "Apps with this access can view and send email, edit contacts and photos, monitor
your keyboard, track websites, record your screen, control any app on your Mac, and more." macOS 26
and those before it call it "Accessibility" and say of it in System Settings: "Allow the applications
below to control your computer."

JobOS does one thing with it: it reads the titles of Safari's windows. It asks no other application
for them, and looks at nothing else in a window. Of what it hears it keeps whether the window is a
private one, and not the words.

So the setup does not ask for it, and says that Safari's private windows are recorded. The command
above asks you, after the other browsers. It shows what macOS says of the permission, and gives you
two answers. Enter takes `Not now.`: macOS is not asked, and Safari's private windows are recorded
like any other window.

**On macOS 27.3** the other answer is `Yes, for Safari alone.` System Settings then shows the page
of the permission, and there you have to do this:

1. Press the plus sign and choose JobOS under Recently Requested.
2. Choose "Choose Apps", and not the button on the left, "Override System Protections": that one
   would give JobOS the whole Mac.
3. Press the plus sign again, choose Safari, press Add and give the password of the account.
4. Choose Always in the menu beside Safari and give the password once more. With Ask First, which
   stands there before, macOS lets JobOS hear Safari only until the next day.
5. Press Done.

macOS shows a sign in the menu bar when JobOS asks Safari. To take the permission back, select JobOS
in that list and press the minus sign.

**On macOS 27.2 and older** the other answer is `Yes, macOS asks next.` macOS shows a window that
says that JobOS would like to control this Mac and access your data. On macOS 26 and older it says
that JobOS would like to control this computer using accessibility features. Choose Open System
Settings there, turn JobOS on in the list and give the password of the account. To take the
permission back, turn JobOS off in the same list: System Settings, Privacy & Security, Device Control
and Data Access, which is Accessibility on macOS 26 and older.

Nothing has to be started again in either case. Neither an update nor a start of JobOS has macOS ask
for this permission. Before your yes JobOS does not even look whether it has it, because macOS puts
every program that looks on that list, switched off. `jobos client leave-out` says for each browser
what holds on your Mac, and `jobos client status` has it in one row.

## What the recording of a Mac shows

While an application on the list is open, the recording goes on. It shows the rest of the screen, and
where a window of the application lies, what is behind it.

When you start such an application, or put one on the list that is open, the picture can be plain
gray for a moment, mostly for less than a third of a second. macOS needs that long to leave the
application out, and JobOS records no picture of which it does not know that the application is
missing from it. If the picture stays gray, `jobos client status` says why.

With several screens only those turn gray on which a window of the application can be seen, and the
others are recorded meanwhile. `jobos client status` says that too.

A window that comes to be left out [by its title](#a-website-or-a-document) turns the picture gray
for such a moment as well. After that the picture has the rest of the screen. A [private
window](#private-windows-of-browsers) turns nothing gray. While an application has a window of one
of these two kinds open, its menus are missing from the picture as well, because a menu does not say
to which window it belongs, and a new ordinary window comes into the picture a moment late. In
Firefox an ordinary window whose page has a title that ends in ` — Private Browsing`, or in the same
words of another language, counts as a private one: Firefox puts nothing behind the title of a page
there. So does Safari, where the title ends in `, Private Browsing`, and there it does so until the
window is closed, because JobOS asks each window of Safari once.

A page can open a small window with words of your list in its title and close it again within a
second, as some do for a sign-in. If the Mac is so busy that JobOS gets no turn meanwhile, such a
window can be in a picture. A private window and one of an application on the list cannot.

## What the recording of a Windows computer shows

While any part of a window of the application can be seen, the whole picture is plain gray. JobOS
does not take the one window out of the picture there, as it does on a Mac. The gray begins with the
window and ends about one and a half seconds after it. Windows goes on drawing a window for a moment
when it has gone, and JobOS records no picture that could still show it.

So minimize or close your password manager when you have what you need. While it stands open in a
corner, nothing else that you do is in the picture either. In the hours of your work that time
counts, also while you are away, and without a word on what was open ([What is
counted](work.md#what-is-counted)). A window that is minimized, wholly behind other windows, on
another virtual desktop or on a monitor that is not recorded makes nothing gray.

The picture is gray as well while Windows shows the open windows in small, because the application
can be one of them, also while it is minimized. That is so with Alt+Tab, also for a press of a tenth
of a second, in the task view and over a button of the task bar. It is so for about four seconds
after a change to another virtual desktop. None of this happens while the application has no window
at all. On Windows 10 the picture is gray for as long as the task view is open, whichever windows
there are, because it also shows what was open earlier.

Some password managers keep their window out of every picture of the screen by themselves. For such
a window nothing turns gray. The recording shows what is behind it, or a black place. Where Windows
shows the windows in small it writes the title of each beside its picture, which can be the name of
a file with passwords. So the picture is gray then for such a password manager too.

JobOS looks at the windows ten times a second. So a window that a program opens and closes again
within a tenth of a second, faster than a person could, can be in a picture. On a computer that is
so busy that JobOS gets no turn meanwhile, one that was open for longer can be in it too.

If the picture stays gray, `jobos client status` says which application can be seen, or why JobOS
cannot tell.

## What the recording of Linux with X11 shows

While any part of a window of the application can be seen, the whole picture is plain gray. JobOS
does not take the one window out of the picture there, as it does on a Mac. The gray begins with
the window and ends about three quarters of a second after it. Many desktops let a window that has
gone fade out, and JobOS records no picture that could still show it.

So minimize or close your password manager when you have what you need. While it stands open in a
corner, nothing else that you do is in the picture either. In the hours of your work that time
counts, also while you are away, and without a word on what was open ([What is
counted](work.md#what-is-counted)). A window that is minimized, wholly behind other windows or on
another desktop makes nothing gray. One that is rolled up to its title bar does.

Some desktops show the open windows in small, and the application can be one of them, also while it
is minimized:

- **On Xfce, KDE and MATE** the picture is gray while the small pictures of Alt+Tab are there, and
  on KDE also in its view of all windows. On Xfce and MATE that holds for a press of a tenth of a
  second too. On KDE nobody has tried so short a one. Another small window, such as a tooltip, can
  make the picture gray for a moment as well, if it has gone before JobOS could ask what it is. All
  this happens only while the application has a window.
- **On GNOME and Cinnamon** it is gray while the view of all windows is open, and on Cinnamon also
  while the view of all desktops is. The other small pictures there, such as those of Alt+Tab, are
  recorded, because nobody can tell that they are open.

These are recorded as well:

- **A menu of the application** that is open while none of its windows is, as the one under its icon
  in the panel.
- **The end of a window that fades out slowly.** JobOS waits for half a second. The slowest fading
  of the desktops that were tried took 0.4 seconds. If you have set a slower one, the last of it can
  be in the picture.
- **A window that is gone at once.** JobOS looks at the windows ten times a second. So one that a
  program opens and closes again within a tenth of a second, faster than a person could, can be in a
  picture. On a computer that is so busy that JobOS gets no turn meanwhile, one that was open for
  longer can be in it too.
- **What shines through another window.** A window that is wholly behind others makes nothing gray.
  If you have your desktop draw windows see-through, as Xfce does with `Opacity of inactive windows`
  in the settings of its compositor, it can be read through them, and JobOS does not know of that
  setting.

If the picture stays gray, `jobos client status` says which application can be seen, or why JobOS
cannot tell.

## GNOME with Wayland

GNOME tells no program which windows are open. JobOS brings a small extension of the desktop that
tells it to JobOS alone. `jobos setup` offers it before the first recording. These lines install it
later, and take it away again:

```
jobos client leave-out extension on
jobos client leave-out extension off
```

It counts from your next login on, because GNOME looks for new extensions only then. Until then the
recording is as before, and your password manager is recorded like everything else. `jobos client
leave-out` and `jobos client status` say so for as long as that is so. With the extension JobOS also
notes [which window is in front](#what-is-noted-of-the-windows). The setup says that where it offers
the extension, and so does the first of these lines.

With the extension the whole picture is plain gray while any part of a window of the application can
be seen. The gray begins with the window and ends one to two seconds after it. A window that is
minimized, wholly behind other windows or on another workspace makes nothing gray. One behind a
window that is see-through does. The picture is gray as well while GNOME draws the window a second
time: in the overview, among the small pictures that Alt+Tab has of several windows, and while one
workspace slides away for another.

A window at the top bar or at the dock is a case of its own. GNOME up to 47 puts the first one that
you open there, and a newer GNOME opens it in the middle. Its shadow reaches under the bar, so for
GNOME it can be seen whatever lies in front of it. JobOS takes it for hidden where one single window
in front covers all of it and is opaque. Behind two windows that cover it only together, the picture
is gray. JobOS looks six times a second whether the one in front is opaque, each time in another
place. If that one becomes see-through where it stands, such as a terminal whose settings you
change, up to half a second of the recording can show what shines through. Where only a part of it
becomes so, it can be six seconds, and a gap much smaller than the window behind it can go
unnoticed.

What GNOME itself shows of the application is recorded: its name and its icon in the dash and with
Alt+Tab, the menu under its icon in the top bar, and its notifications. JobOS looks at the windows
ten times a second. So a window that a program opens and closes again within a tenth of a second,
faster than a person could, can be in a picture. On a computer that is so busy that JobOS gets no
turn meanwhile, one that was open for longer can be in it too.

From that login on JobOS also records each screen that you choose in GNOME's dialog ([Several
screens](privacy.md#several-screens)).

The extension tells JobOS of each open window what the system calls its application, the title, the
place, whether some of it can be seen and whether it is in front. It also tells for how many seconds
nobody has touched the keys or the mouse. Where a window that you leave out stands at the top bar or
at the dock, it looks at the picture of the one in front, and at nothing in it but how opaque it is.
For every other window there it does so only when a command such as `jobos client leave-out windows`
asks for all of them. It keeps none of this and sends nothing anywhere. It answers a program that
was started as JobOS is, and every other one gets an error. Another program that runs under your
account can have itself started in that way too, and could then read the titles of your windows.
Without the extension GNOME tells them to no program.

A computer that is very busy can be too slow for the extension's answer, as in the first seconds
after a login or an unlock. The pictures are plain gray then until the answer comes. If none comes
for half a minute, JobOS records on without leaving anything out, asks again every ten seconds, and
leaves out what is on the list again from the next answer on.

Where GNOME does not run the extension, nothing is left out, and the two commands above say why:

- **Another GNOME.** The extension is for GNOME 45 to 50, and a newer one does not run it. `jobos
  update` can bring one that fits.
- **All extensions are switched off.** GNOME can do that by itself after its desktop has failed. The
  commands name the line that switches them on again.

The recording goes on all the same. Where your list has counted before that, JobOS's icon [tells you
so](icon.md#when-nothing-is-recorded) once, within a minute, with the line that brings the extension
back, and once more when your list counts again. Between the two the icon, `jobos client status` and
the view Computers on the server's page say it. Before the first login with the extension nothing
comes, nor after `jobos client leave-out extension off`, which says it itself.

`jobos uninstall` takes the extension away, and leaves your other extensions as they are.

## Changing it

```
jobos client leave-out add Signal
jobos client leave-out remove Signal
jobos client leave-out windows
```

`add --title` and `remove --title` do the same for [words in a title](#a-website-or-a-document).

`add` takes the name by which you know the application, in capital or in small letters. JobOS looks
for it in its own list, among the windows that are open now and among the applications that are
installed. The beginning of a name is enough where only one begins so, such as Firefox for Firefox
ESR. Where it finds none, it says which applications have a window now, or how else you can name
yours. To a name such as bank.com it also says how [a website](#a-website-or-a-document) is left
out. On Linux the menu names most applications without saying what their windows are called. `add`
then asks you to open yours first. Where two have the name, it shows both and changes nothing. Say
then which one you mean, by what the system calls it:

```
jobos client leave-out add Signal --id org.whispersystems.signal-desktop
```

On Windows the File Explorer is found by that name and by the one that it has in the language of
your Windows. The Control Panel is the same program and is left out with it.

Windows 11 opens the Command Prompt, PowerShell and other console programs in the Terminal, and the
window is the Terminal's. On the list such a program would have no effect there. So `add` does not
put it on the list, and names the line that leaves out the Terminal, with everything that runs in
it. While the Command Prompt or Windows PowerShell is not open, `add` cannot tell in which window it
opens, and answers the same, with the line that puts it on the list all the same.

A console program can also have a window of its own: the console window in which Windows opened it
before the Terminal, or one that a script opens. While there is such a window, `add` puts the
program on the list. Its own windows are left out then, and what it shows in the Terminal is
recorded, which the answer says too.

[The menu of JobOS's icon](icon.md#the-menu) leaves out the application in front with one click, and
takes one that you have added off the list again.

A change counts from then on, and nothing has to be started again. What was recorded before stays,
until you [delete that stretch](privacy.md#deleting-a-stretch).

`remove` takes each name that `add` does, whichever of them stands on the list. It takes a password
manager of JobOS's own list off as well, and says what that means. `add` puts it back.

`windows` shows the windows that are open now, from front to back: what each application is called,
by you and by the system, whether it is a private window that JobOS knows, which words of your list
stand in its title, whether some of the window can be seen, and whether it is left out. It shows no
titles.

## What is noted of the windows

Where JobOS leaves something out, it also notes which window is in front while the screen is
recorded: the application, and what stands in the title of its window ([What is noted
besides](privacy.md#what-is-left-out-and-what-is-noted-besides)). Of an application on the list it
notes that something was left out, and neither its name nor its title, and the same of a private
window that it knows and of a window that is left out by its title. On Windows and on Linux that is
so for as long as the picture is gray, whichever window is in front. On a Mac, where the rest of the
screen is recorded, it is so while such a window is in front.

An application is noted by the name under which you know it. On Windows that is its name in the
Start menu for most of what comes with Windows and for what is from its Store, and what its file
says for every other one. On Linux with X11 it is the one that its window has, and for a program
from a snap whose window has a name such as `firefox_firefox` the one in the menu. An earlier JobOS
noted `Windows Explorer` for the File Explorer, `mspaint` for Paint, `Time` for the Clock and
`firefox_firefox` for Ubuntu's own Firefox. What it noted stays as it is. So both names can stand
there after an update, in the list of a day and where you look for an application, and for the time
before the update you look for the old one.

While JobOS cannot tell which windows are open, nothing is noted.

With the windows JobOS notes from when to when nobody touched a key or the mouse, also while
something is left out. It is a time and nothing else: neither which key it was nor what was typed.

The titles of all other windows are noted as they are. If you do not want that, have JobOS note the
applications alone:

```
jobos client leave-out titles off
jobos client leave-out titles on
```

Either holds from the next window on. What was noted before stays, until you [delete that
stretch](privacy.md#deleting-a-stretch).

The list of a day goes by what was noted ([What a day went to](work.md)). It is cut where the
windows become others, and a stretch has the title of the window that was in front the longest, or
with the titles off its application alone.

## Where the list is kept

Your changes are in the file `leave-out.json` in the configuration directory. JobOS's own list comes
with JobOS, so a newer version can have more names on it and know the private windows of more
browsers. What you took off stays off.

The recorder reads the file every few seconds, so a change that you make by hand counts too. Where
the file is damaged, the list that was in force goes on, and `jobos client leave-out` names the file
and says what is wrong with it.

The list stays on this computer. The server is told that something is left out at a moment, and not
what. The file also has the words of titles, and says whether private windows are left out and
whether the titles of the other windows are noted.

## Where the helper application is older

On a Mac a helper application takes the pictures. One that an earlier JobOS built may not know the
list, so that nothing is left out, or not know private windows, so that those of Firefox are
recorded, or not know several screens, so that the main one is recorded alone. The commands say so.
`jobos client helper build` builds it anew.
