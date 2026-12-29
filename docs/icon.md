# JobOS's icon

[All pages of the guide](README.md)

On a recorded Mac an icon in the menu bar says whether JobOS records. Its menu pauses the recording,
leaves an application out of it, deletes the last minutes and opens the page of today. JobOS also
tells you with a notification when nothing is recorded although you are at the computer. Windows and
Linux have neither yet.

- [What it shows](#what-it-shows)
- [The menu](#the-menu)
- [What came of a click](#what-came-of-a-click)
- [Without a mouse](#without-a-mouse)
- [When nothing is recorded](#when-nothing-is-recorded)
- [macOS asks first](#macos-asks-first)
- [Starting at login](#starting-at-login)

## What it shows

| The picture | What it says |
|---|---|
| a filled disc in a ring | JobOS records the screen and the sound. |
| a crossed-out eye | An application that is left out can be seen now. The first line of the menu says what becomes of the picture meanwhile. |
| two bars in a ring | Recording is paused, by you or for the seconds that a deletion takes. |
| an exclamation mark in a triangle | The recorder runs, and something keeps it from recording, such as a permission of macOS that is missing. |
| an empty ring | No recorder runs, or this computer is not paired with a server. |

The pictures have the color of the menu bar, so only their shape tells them apart. They follow what
happens within about two seconds. The first line of the menu says the same in a sentence, and so
does the text that appears where the mouse rests on the icon.

When JobOS has to tell you that nothing is recorded, and you have not allowed its notifications,
"not recording" stands beside the picture until it records again.

## The menu

While JobOS records:

![The menu, from top to bottom: JobOS records the screen and the sound. Pause. Leave out Firefox from now on. What is left out. Delete the last minutes. Open the page of today.](icon-recording.png)

During a pause:

![The menu, from top to bottom: JobOS is paused until 14:45. Nothing is recorded. Resume now. Pause. What is left out. Delete the last minutes. Open the page of today.](icon-paused.png)

It is made anew whenever you open it, so it is right at that moment.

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
  list. Below it stand those that JobOS brings, and what leaving out an application promises and
  what it does not ([What is left out of the recording](leave-out.md)).
- **Delete the last minutes** deletes the last 5 or 15 minutes or the last hour, on this computer
  and on the server, as `jobos client delete --last 15m` does. No question comes after the click.
  The first line of that menu says what goes: a recording holds five minutes and goes as a whole, so
  some minutes before those that you chose can go with them. It cannot be undone.
- **Open the page of today** opens the server's page in your browser, at the timeline of today. The
  server shows its page only to a browser on its own computer. If your recordings go to another
  computer, the menu names that one in the place of this item.

Behind `What is left out`:

![The menu behind What is left out, from top to bottom: Record Signal again. 1Password, Bitwarden and 10 more, which JobOS brings. Below them stand three sentences that say what leaving out an application means.](icon-left-out.png)

When no recorder runs, `Start recording` stands above `Pause`. It starts the recorder now and at
every login, as `jobos client autostart on` does. Where macOS does not let JobOS record the screen,
`Allow it now` has macOS ask you, as `jobos client allow` does.

If the server does not answer, a second line says since when. JobOS goes on recording then, and
sends what waits on this computer once the server is back.

### What came of a click

A pause, a change of the list and a recorder that starts are seen at the icon and in its menu. A
deletion takes some seconds, and then JobOS says what it has deleted, such as "Deleted: what was
recorded from 14:10 to 14:21, here and on the server." If something is left, it says what that is
and who goes on with it. It also says why a click did not do what its item says.

The icon says these words itself: they stand in a bubble under it for some seconds, and the menu
begins with them when you open it the next time. macOS gets them as a notification too, but shows
none while the screen is recorded, unless you have allowed that in System Settings.

## Without a mouse

Control-F8 opens the first of the icons at the right of the menu bar, together with the fn key where
the upper row of the keyboard has other uses. The arrow keys move from icon to icon and through the
menu that is open, Return chooses, and Escape closes it. VoiceOver reads the first line of the menu
as the name of the icon, and the words in a bubble by itself.

## When nothing is recorded

After five minutes at the computer without a recording you get a notification such as this one:

```
JobOS is not recording
Nothing has been recorded since 14:12. The recorder has ended by itself. Choose Start recording in
the menu of the icon, or run `jobos client autostart on`.
```

It says since when, why, and what you can do. JobOS goes by the recordings on this computer: they
grow every second while it records, also while the screen stands still and nobody speaks. So it
notices as well when the recorder runs and writes nothing.

You count as being at the computer while the screen is not locked and you have pressed a key or
moved the mouse in the last ten minutes. Other time is not counted, so a night or a lunch break
brings no notification.

| What JobOS says | When |
|---|---|
| JobOS is not recording | Nothing was recorded for five minutes. The recorder has ended by itself, macOS does not let JobOS record the screen, or the disk that your settings name for the recordings is not attached, for example |
| JobOS is not recording the picture | For five minutes there was sound and no picture |
| JobOS is not recording the sound | For five minutes there was a picture and no sound |
| JobOS records again | A pause for a time that you chose is over |
| JobOS is still paused | You have paused without an end, and were at the computer for an hour since |
| JobOS is still stopped | You have ended the recorder with `jobos client stop`, and were at the computer for an hour since |

The first three come again after each further hour at the computer for as long as it lasts, and the
last two once more on each later day. A computer that is not paired with a server is told nothing.
A server that does not answer is no reason for a notification either: JobOS goes on recording, and
what it records waits on this computer.

While JobOS records the screen, macOS does not show notifications there, unless you have allowed
that in System Settings. One that comes then, such as that JobOS records again, is said by the icon
in a bubble under it. It also stands in the Notification Center, which a click on the clock opens.

### macOS asks first

When the icon starts for the first time, macOS asks whether JobOS may give notifications. The
question stands at the top right of the screen with the title "JobOS" Notifications, maybe between
others, and shows its answers only under the mouse. Put the mouse on it, choose Options, and then
Allow.

Answer it soon. A question that is still open when the icon ends counts as a no, and macOS does not
ask again. The icon ends when you log out, and when you choose Quit & Reopen after you have allowed
JobOS to record the screen. It comes back by itself then, also where macOS says that JobOS is not
open anymore. You can change a no at any time: open System Settings, Notifications, JobOS, and
switch on Allow notifications. `jobos client status` says when macOS does not show them.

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

Do not switch the icon off in System Settings. Login Items has two rows there that are both called
JobOS, one for the icon and one for the recorder, and does not say which is which.

`jobos update` starts the icon again together with the recorder. Where there is none, as after a
JobOS from before the icon, it installs none, and tells you at its end which command does.

The icon is shown by the helper application through which JobOS records. If yours was built by an
older JobOS, `jobos client icon on` says so and names the command that builds it anew. What goes
wrong in the icon itself is written to icon.log, in the state directory that `jobos paths` prints.
