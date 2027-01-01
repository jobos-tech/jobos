# JobOS's icon

[All pages of the guide](README.md)

On a recorded computer an icon says whether JobOS records: in the menu bar of a Mac, beside the
clock of Windows and in the panel of a Linux desktop. Its menu pauses the recording, leaves an
application out of it, deletes the last minutes and opens the page of today. JobOS also tells you
with a notification when nothing is recorded although you are at the computer, and when a reply that
your agent has drafted is ready.

- [What it shows](#what-it-shows)
- [The menu](#the-menu)
- [Without a mouse](#without-a-mouse)
- [When nothing is recorded](#when-nothing-is-recorded)
- [When a reply is ready](#when-a-reply-is-ready)
- [Starting at login](#starting-at-login)

## What it shows

| The picture | What it says |
|---|---|
| a filled disc, on a Mac in a ring | JobOS records the screen and the sound. Where the system keeps a part of that from JobOS, the first line of the menu says which. |
| a ring with a bar across it, on a Mac a crossed-out eye | An application that is left out can be seen now. The first line of the menu says what becomes of the picture meanwhile. |
| two bars, on a Mac in a ring | Recording is paused, by you or for the seconds that a deletion takes. |
| an exclamation mark in a triangle | The recorder runs, and something keeps it from recording, such as a permission of macOS that is missing, or a disk with too little room. |
| an empty ring | No recorder runs, or this computer is not paired with a server. |

Their shape tells the pictures apart. On a Mac they all have the color of the menu bar, and on
Windows and on Linux the disc is red and the triangle amber. They follow what happens within about
two seconds. The first line of the menu says the same in a sentence, and so does the text that
appears where the mouse rests on the icon. GNOME shows no such text, and Xfce none before the
picture has changed once.

Windows can hide new icons behind the arrow beside the clock. Drag JobOS's out of there to see it
always. Windows 11 has a switch for it as well, in Settings under Personalization, Taskbar, Other
system tray icons. Windows calls it Python there, with JobOS's picture before the name.

macOS 27 has a switch for the icon of each application, in System Settings, Menu Bar, under Allow in
the Menu Bar. Where JobOS's is off, `jobos client icon status` still says that the icon runs,
because macOS does not tell. Look there when you miss it.

When JobOS on a Mac has to tell you that nothing is recorded, and you have not allowed its
notifications, "not recording" stands beside the picture until it records again.

### On a Linux desktop

The icon needs a place in the panel for the icons of other programs. Xfce has one as it is
installed. GNOME has none on Debian until an extension gives it one. Install the package
`gnome-shell-extension-appindicator`, log out and in again, and switch the extension on with
`gnome-extensions enable $(gnome-extensions list | grep appindicator)`. The icon comes at once.

Where there is no place, JobOS still tells you with a notification when nothing is recorded, and
`jobos client status` says that the icon has none. Commands do then what the menu does, such as
`jobos client pause`, `jobos client delete --last 15m` and `jobos server page`.

The icon and the notifications need the GLib bindings for the Python of the system. On Debian and
Ubuntu they are the package `python3-gi`, which GNOME brings. Where they are missing,
`jobos client icon on` says so and installs nothing, and everything is recorded all the same.

This was tried on Debian 13, with Xfce and with GNOME 48, and on Ubuntu 24.04 and 26.04, whose GNOME
comes with the extension. KDE Plasma, tried on Debian 13 as well, shows the icon in its own tray,
without an extension.

## The menu

While JobOS records:

![The menu, from top to bottom: JobOS records the screen and the sound. Pause. Leave out Firefox from now on. What is left out. Delete the last minutes. Open the page of today.](icon-recording.png)

During a pause:

![The menu, from top to bottom: JobOS is paused until 14:45. Nothing is recorded. Resume now. Pause. What is left out. Delete the last minutes. Open the page of today.](icon-paused.png)

These pictures are of a Mac. On Windows and on Linux the menu has the same items, and either mouse
button opens it. It is made anew whenever you open it, so it is right at that moment.

- **Pause** stops the recording for 5, 15 or 30 minutes or for an hour, and it goes on by itself
  then. `Until I resume` stops it without an end. During a pause `Resume now` ends it at once, and
  another time under `Pause` takes the place of the one before. It is the same pause as that of
  `jobos client pause`, so either one ends the other's.
- **Leave out Firefox from now on** names the application whose window is in front. Once it is left
  out, the item reads `Record Firefox again`. It is missing while nothing is recorded, because JobOS
  does not look at the windows then. It is also missing for a password manager that JobOS leaves out
  by itself: one click would have your passwords recorded. A command takes one off the list, such as
  `jobos client leave-out remove 1Password`, and says what that means and how to undo it.
- **What is left out** has an item for each application that you have added, which takes it off the
  list. Below it stand those that JobOS brings, the browsers whose private windows are left out,
  and what leaving out an application promises and what it does not ([What is left out of the
  recording](leave-out.md)). Where JobOS cannot leave anything out, this item says so and the menu
  names no application.
- **Delete the last minutes** deletes the last 5 or 15 minutes or the last hour, on this computer
  and on the server, as `jobos client delete --last 15m` does. No question comes after the click.
  The first line of that menu says what goes: a recording holds five minutes and goes as a whole, so
  some minutes before those that you chose can go with them. It cannot be undone.
- **2 tasks of acme are yours** says how many messages of your work chats and how many of your
  promises wait for you in the job acme, and opens the server's page at them ([Tasks](tasks.md)).
  The reader of your chats gets the number from the server once a minute, and it does not change
  while the menu is open. The item is missing where nothing waits for you, where the reader is off,
  and once the server has given no number for ten minutes. If the server is another computer, the
  item names that one, and a click on it does nothing.
- **Open the page of today** opens the server's page in your browser, at the timeline of today. The
  server shows its page only to a browser on its own computer. If your recordings go to another
  computer, the menu names that one in the place of this item. If other people have accounts on your
  Mac or your computer with Windows, run `jobos server page` instead and paste the address ([Signing
  a browser in](page.md#signing-a-browser-in)). On Linux the server signs in a browser of its own
  account alone.

Behind `What is left out`:

![The menu behind What is left out, from top to bottom: Record Signal again. 1Password, Bitwarden and 10 more, which JobOS brings. Private windows of Firefox, and of no other browser. Below them stand three sentences that say what leaving out an application means.](icon-left-out.png)

When no recorder runs, `Start recording` stands above `Pause`. It starts the recorder now and at
every login, as `jobos client autostart on` does. Where macOS or a desktop on Wayland does not let
JobOS record the screen, `Allow it now` has it ask you, as `jobos client allow` does. Where the
desktop does not answer there is nothing to allow: the menu says so, and JobOS goes on asking.

Where the system keeps only a part from JobOS, the rest is recorded and the icon looks as it always
does. The first line of the menu says what is missing, such as "JobOS records the screen and the
sound, without your microphone." or "JobOS records one of your 2 screens and the sound." The item
below it leads to where you change that:

- **Allow the microphone in System Settings** opens the page about the microphone on a Mac, and on
  Windows `Allow the microphone in Settings` does. Nobody but you can allow it there. Where macOS
  then offers to quit JobOS and to open it again, choose Later.
- **Allow the microphone now** has macOS ask you, where you have not answered that question yet.
- **Allow the other screen now** has your desktop ask again which screens JobOS may see, also while
  JobOS records. On GNOME your answer is for the screens that are on at that moment, so one that you
  connect later is not recorded until you have allowed it.

The line can also count your screens without such an item. Where Windows gives no picture of all of
them together, JobOS records your main screen alone. You can change nothing about that, and JobOS
tries it again by itself. On a Mac the helper application is older than JobOS then, and `jobos client
helper build` builds it anew.

If the server does not answer, a second line says since when, and whether another program answers in
the place of a server on this computer. JobOS goes on recording then, and sends what waits on this
computer once the server is back. If the server refuses the recordings, the
line gives its reason. A server on your own computer refuses them while fewer than 5 gigabytes are
free there. That is the moment to make room, because with less than about 2 the recording stops as
well.

### What came of a click

A pause, a change of the list and a recorder that starts are seen at the icon and in its menu. A
deletion takes some seconds, and then JobOS says of which time nothing is left, such as "Deleted:
everything from 14:16 to 14:21, here and on the server." Where a recording that went had begun
earlier, it goes on: "Recordings go whole, so a part of what was recorded from 14:10 on went too."
The rest of that time stays, such as a recording of the sound that was closed before 14:16. If
something of the time that you chose is left, JobOS says what that is and who goes on with it. It
also says why a click did not do what its item says.

On a Mac the icon says these words itself: they stand in a bubble under it for some seconds, and the
menu begins with them when you open it the next time. On Windows and on Linux they are a
notification.

## Without a mouse

On a Mac, Control-F8 opens the first of the icons at the right of the menu bar, together with the fn
key where the upper row of the keyboard has other uses. The arrow keys move from icon to icon and
through the menu that is open, Return chooses, and Escape closes it. VoiceOver reads the first line
of the menu as the name of the icon, and the words in a bubble by itself.

On Windows, the Windows key and B go to the arrow beside the clock, and Enter opens what is behind
it. The arrow keys move from icon to icon there, and Enter opens the menu. In the menu they move
from item to item, Enter chooses, and Escape closes it. A screen reader gets the first line of the
menu as the name of the icon.

On GNOME, Control-Alt-Tab goes to the left end of the top bar. The arrow keys move from there to the
icon, and Return opens its menu. In the menu they move from item to item, Return chooses, and Escape
closes it. Where no key of a desktop leads to the icon, commands do what its menu does.

## When nothing is recorded

After five minutes at the computer without a recording you get a notification such as this one:

```
JobOS is not recording
Nothing has been recorded since 14:12. The recorder has ended by itself. Choose Start recording in
the menu of the icon, or run `jobos client autostart on`.
```

Where macOS or your desktop lets JobOS record the screen no more, it comes after one minute, because
as a rule that ends only once you allow it again.

It says since when, why, and what you can do. JobOS goes by the recordings on this computer: they
grow every second while it records, also while the screen stands still and nobody speaks. So it
notices as well when the recorder runs and writes nothing.

You count as being at the computer while the screen is not locked and you have pressed a key or
moved the mouse in the last ten minutes, or in the last half a minute while the screen is off. Other
time is not counted, so a night or a lunch break brings no notification. GNOME tells JobOS when the
last key was pressed, and so does every desktop on X11. Where another desktop on Wayland does not,
you count as being there for as long as the screen is on and not locked. Whoever is away hears of it
from [a bot in Telegram](telegram.md), if you connect one.

| What JobOS says | When |
|---|---|
| JobOS is not recording | Nothing was recorded for five minutes. The recorder has ended by itself, macOS or your desktop does not let JobOS record the screen, the disk has too little room, or the one that your settings name for the recordings is not attached, for example |
| JobOS is not recording the picture | For five minutes there was sound and no picture |
| JobOS is not recording the sound | For five minutes there was a picture and no sound |
| JobOS has recorded no picture for 15 minutes | On Windows and on Linux, where no picture is recorded while a window of an application that is left out can be seen: one could be seen all that time |
| JobOS records one of your 2 screens | On GNOME, once there is a screen that you have not allowed yet. What is on it is not recorded until you allow it |
| JobOS leaves nothing out anymore | On GNOME, once it no longer runs JobOS's extension: your password manager and what you left out are recorded again ([Leaving something out](leave-out.md#gnome-with-wayland)) |
| JobOS leaves out again what is on your list | GNOME runs the extension again after you were told that it did not |
| JobOS records again | A pause for a time that you chose is over, or the disk has room again after you were told that it has too little |
| JobOS is still paused | You have paused without an end, and were at the computer for an hour since |
| JobOS is still stopped | You have ended the recorder with `jobos client stop`, and were at the computer for an hour since |

The first three come again after each further hour at the computer for as long as it lasts, and the
last two once more on each later day. The one about a window comes once for as long as it can be
seen. Each of the two about the list comes once for each change, also where the computer or JobOS
was started again since then. The one about the screens comes once for each number of them, and
again only where more of them were recorded in between. A computer that is not paired with a server
is told nothing. A server that does not answer is no reason for a notification either: JobOS goes on
recording, and what it records waits on this computer.

On a disk with less than about 2 gigabytes free JobOS records nothing, because your other programs
need that room. It deletes none of its recordings for it, and goes on by itself once there is
somewhat more. Where the recordings themselves take the room, as after weeks without the server, the
server makes room by taking them. You can make some yourself by deleting a day of them, as
`jobos client delete --day 2026-03-14` does.

While JobOS records the screen, macOS shows no notifications there, neither JobOS's nor those of
other programs, unless you have allowed that ([Notifications on a
Mac](setup.md#notifications-on-a-mac)). One of JobOS's that comes then, such as that JobOS records
again, is said by the icon in a bubble under it. It also stands in the Notification Center, which a
click on the clock opens.

### When Windows shows no notification

Windows shows none of these while a program fills the whole screen, as with a film or a
presentation, and keeps none for later. JobOS waits until that is over, and then tells you what is
still so. While "Do not disturb" is on, Windows shows none either, and JobOS does not learn of it.
The same is so where you have switched JobOS off in Settings, under System, Notifications. There and
in the notification Windows 10 names Python as the sender, beside JobOS's picture. The icon shows
how things stand all the same.

### How a Linux desktop shows it

GNOME shows the beginning of a notification, and the whole of it once the mouse is on it. It keeps
each one in the list that a click on the clock opens. Xfce shows the whole text for some seconds.

JobOS does not break through "Do not disturb". While that is on, GNOME puts a notification into its
list alone, and Xfce shows none and keeps none, of which JobOS does not learn. The icon shows how
things stand all the same. Where GNOME has no place for the icon, look into the list.

### macOS asks first

Once JobOS has recorded for a minute or two, macOS asks whether it may give notifications. The
question stands at the top right of the screen with the title "JobOS" Notifications, maybe between
others, and shows its answers only under the mouse. Put the mouse on it, choose Options, and then
Allow. A click anywhere else on it counts as a no.

Answer it soon. A question that is still open when the icon ends counts as a no too, and after a no
macOS does not ask again. The icon ends when you log out, and comes back with the next login. It
also ends for a moment when you choose Quit & Reopen after you have allowed JobOS to record the
screen or to use the microphone, and macOS can say then that JobOS is not open anymore. Choose Later
there, because JobOS needs no new start. You can change a no at any time: open System Settings,
Notifications, JobOS, and switch on Allow notifications. `jobos client status` says when macOS does
not show them.

## When a reply is ready

An agent can draft the reply to what somebody asks you in a work chat ([Tasks](tasks.md)). Where it
sends you no message about that, the computer that reads your chats tells you with a notification:

```
acme: a reply is ready
Task 12
```

It has the name of the job and the number of the task, and says neither who wrote to you nor what,
because everybody who looks at your screen sees it, also while you share it. The replies themselves
are on the server's page, under Tasks.

You are told of each reply once, and only while you are at the computer. What becomes ready while
you are away waits for you, and so does what comes while a program fills the whole screen of
Windows. All that has waited is one notification, such as "acme: 3 replies are ready". JobOS does
not learn of "Do not disturb", so one that comes while that is on can be lost. The number in the
menu is right all the same.

Where the autopilot of the job works your tasks and asks you something about one of them, you are
told of that in the same way: "acme: your agent asks you something". The question is on the
server's page, under Autopilot ([The autopilot](autopilot.md#what-you-see-of-it)).

On a Mac you have to allow the notifications first ([macOS asks first](#macos-asks-first)). Until
then nothing is said of a reply or of a question.

The item of the menu and this notification were tried on Debian 13 with Xfce, on Ubuntu 26.04, on
Windows 11 and on macOS 27.3.

## Starting at login

`jobos setup` puts the icon there once the recorder runs, where you have that start at login.
`jobos client autostart on` does so too, and `jobos client autostart off` takes it away together
with the recorder. For the icon alone there is

```
jobos client icon on
jobos client icon off
jobos client icon status
```

`on` starts it now and at every login. After `off` it is gone and does not come back at login. The
recording goes on without it, but nobody tells you then when it stops. `status` says whether the
icon runs and whether it starts at login.

Do not switch the icon off in the settings of the system. On a Mac, Login Items has two rows there
that are both called JobOS, one for the icon and one for the recorder, and does not say which is
which. On Windows, Startup under Apps has a row called Python for each of the two, and one more
where the server is on this computer.

`jobos update` starts the icon again together with the recorder. Where there is none, as after a
JobOS from before the icon, it installs none, and tells you at its end which command does.

On a Mac the icon is shown by the helper application through which JobOS records. If yours was built
by an older JobOS, `jobos client icon on` says so and names the command that builds it anew. What
goes wrong in the icon itself is written to icon.log, in the state directory that `jobos paths`
prints. On Linux `journalctl --user -u jobos-icon.service` shows it.
