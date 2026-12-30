# What is left out of the recording

[All pages of the guide](README.md)

JobOS can leave applications out of what it records. The password managers that it knows are on the
list from the start, and you can put any other application on it. Look whether yours is there.

So far it does this on a Mac, on Windows and on Linux with X11:

| System | What becomes of an application on the list |
|---|---|
| macOS | its windows are in no picture, and what it plays is left out. The microphone goes on and hears what comes out of the loudspeakers. The rest of the screen and all other sound are recorded |
| Windows | while one of its windows can be seen, the whole picture is plain gray. The sound goes on, with what the application plays |
| Linux with X11 | while one of its windows can be seen, the whole picture is plain gray. The sound goes on, with what the application plays |
| Linux with Wayland | it is recorded like everything else. These desktops tell no program which windows are open |

Where nothing is left out, `jobos setup`, `jobos client status` and `jobos client leave-out` say so.
Pause the recording before you open your password manager there. A pause can end by itself:

```
jobos client pause --for 5m
```

- [The list](#the-list)
- [What the recording of a Mac shows](#what-the-recording-of-a-mac-shows)
- [What the recording of a Windows computer shows](#what-the-recording-of-a-windows-computer-shows)
- [What the recording of Linux with X11 shows](#what-the-recording-of-linux-with-x11-shows)
- [Changing it](#changing-it)
- [What is noted of the windows](#what-is-noted-of-the-windows)
- [Where the list is kept](#where-the-list-is-kept)
- [Where the helper application is older](#where-the-helper-application-is-older)

## The list

`jobos client leave-out` shows what is left out, and what that means on your computer. On a Mac it
can print this:

```
Left out of what this computer records:
  Signal                  you put it on the list on 14 March
  1Password, Bitwarden, Enpass, Keeper, KeePassXC, Keychain Access, LastPass, MacPass,
  NordPass, Passwords, Proton Pass, RoboForm
                          password managers, which JobOS brings
  private windows         of Firefox, and of no other browser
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
JobOS also notes which window is in front, with its title. Of an application on this list it
notes only that something was left out. `jobos client leave-out titles off` has it note the
application without the title.

`jobos client leave-out add NAME` puts an application on the list, `remove NAME` takes one off.
```

So these things are recorded although the application is on the list:

- **What a password manager shows in the browser,** such as the window of its extension or the list
  under a field. That window is the browser's. Look passwords up in the application, or pause.
- **A website,** such as your bank's, and a private window of a browser. If you keep one browser for
  such pages, put that browser on the list.
- **A notification** with a code or a message. That window is the system's, and it does not say
  whose text it shows. The settings of your system can switch the text off.
- **A window that you minimize on a Mac.** It leaves a small picture of itself in the Dock, and that
  picture is recorded. Close the window or quit the application instead. Or have macOS minimize
  windows into the application's icon: System Settings, Desktop & Dock, "Minimize windows into
  application icon".
- **The application inside another window,** as in that of a remote desktop.
- **A call in the application, on Windows and on Linux.** The sound goes on there. Pause JobOS for
  such a call.
- **Some small pictures and menus on Linux,** which are named
  [below](#what-the-recording-of-linux-with-x11-shows).

## What the recording of a Mac shows

While an application on the list is open, the recording goes on. It shows the rest of the screen, and
where a window of the application lies, what is behind it.

When you start such an application, or put one on the list that is open, the picture can be plain
gray for a moment, mostly for less than a third of a second. macOS needs that long to leave the
application out, and JobOS records no picture of which it does not know that the application is
missing from it. If the picture stays gray, `jobos client status` says why.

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
can be one of them, also while it is minimized. That is so with Alt+Tab, in the task view and over a
button of the task bar. It is so for about four seconds after a change to another virtual desktop.
None of this happens while the application has no window at all.

Some password managers keep their window out of every picture of the screen by themselves. For such
a window nothing turns gray. The recording shows what is behind it, or a black place. Where Windows
shows the windows in small it writes the title of each beside its picture, which can be the name of
a file with passwords. So the picture is gray then for such a password manager too.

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
  on KDE also in its view of all windows. This happens only while the application has a window.
- **On GNOME and Cinnamon** it is gray while the view of all windows is open, and on Cinnamon also
  while the view of all desktops is. The other small pictures there, such as those of Alt+Tab, are
  recorded, because nobody can tell that they are open.

These are recorded as well:

- **A menu of the application** that is open while none of its windows is, as the one under its icon
  in the panel.
- **The end of a window that fades out slowly.** JobOS waits for half a second. The slowest fading
  of the desktops that were tried took 0.4 seconds. If you have set a slower one, the last of it can
  be in the picture.
- **What shines through another window.** A window that is wholly behind others makes nothing gray.
  If you have your desktop draw windows see-through, as Xfce does with `Opacity of inactive windows`
  in the settings of its compositor, it can be read through them, and JobOS does not know of that
  setting.

If the picture stays gray, `jobos client status` says which application can be seen, or why JobOS
cannot tell.

## Changing it

```
jobos client leave-out add Signal
jobos client leave-out remove Signal
jobos client leave-out windows
```

`add` takes the name by which you know the application, in capital or in small letters. JobOS looks
for it in its own list, among the windows that are open now and among the applications that are
installed. Where it finds none, it says which applications have a window now, or how else you can
name yours. Where two have the name, it shows both and changes nothing. Say then which one you mean,
by what the system calls it:

```
jobos client leave-out add Signal --id org.whispersystems.signal-desktop
```

[The menu of JobOS's icon](icon.md#the-menu) leaves out the application in front with one click, and
takes one that you have added off the list again.

A change counts from then on, and nothing has to be started again. What was recorded before stays,
until you [delete that stretch](privacy.md#deleting-a-stretch).

`remove` takes a password manager of JobOS's own list off as well, and says what that means. `add`
puts it back.

`windows` shows the windows that are open now, from front to back: what each application is called,
by you and by the system, whether some of the window can be seen, and whether it is left out. It
shows no titles.

## What is noted of the windows

Where JobOS leaves something out, it also notes which window is in front while the screen is
recorded: the application, and what stands in the title of its window ([What is
recorded](privacy.md)). Of an application on the list it notes that something was left out, and
neither its name nor its title. On Windows and on Linux that is so for as long as the picture is
gray, whichever window is in front. On a Mac, where the rest of the screen is recorded, it is so
while a window of the application is in front.

While JobOS cannot tell which windows are open, nothing is noted.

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
with JobOS, so a newer version can have more names on it. What you took off stays off.

The recorder reads the file every few seconds, so a change that you make by hand counts too. Where
the file is damaged, the list that was in force goes on, and `jobos client leave-out` names the file
and says what is wrong with it.

The list stays on this computer. The server is told that something is left out at a moment, and not
what. The file also says whether the titles of the other windows are noted.

## Where the helper application is older

On a Mac a helper application takes the pictures. One that an earlier JobOS built does not know the
list, so nothing is left out, and the commands say so. `jobos client helper build` builds it anew.
