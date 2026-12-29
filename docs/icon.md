# JobOS's icon

[All pages of the guide](README.md)

On a recorded Mac an icon in the menu bar says whether JobOS records. Its menu pauses the recording,
leaves an application out of it, deletes the last minutes and opens the page of today. JobOS also
tells you with a notification when nothing is recorded although you are at the computer. Windows and
Linux have neither yet.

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
that in System Settings. One that comes then, such as that JobOS records again, stands in the
Notification Center, which a click on the clock opens.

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

`jobos setup` puts the icon there once the recorder runs. `jobos client autostart on` does so too,
and `jobos client autostart off` takes it away together with the recorder. For the icon alone there
is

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
JobOS from before the icon, it installs none, and its last line gives you the command that does.

The icon is shown by the helper application through which JobOS records. If yours was built by an
older JobOS, `jobos client icon on` says so and names the command that builds it anew. What goes
wrong in the icon itself is written to icon.log, in the state directory that `jobos paths` prints.
