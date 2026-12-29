# Tasks

[All pages of the guide](README.md)

This page is for whoever owes answers in the chats of Microsoft Teams on the web. After it you can
have JobOS keep the list of the messages that await one, look at that list, and switch the reading
off again. The reader works through a program of a third party, and the second half of the page says
what that puts on your computer.

JobOS can keep the list of what you owe an answer to. A reader on the recorded computer reads your
work chats, and the server makes one task of each message that somebody sends you. JobOS never
types into a chat and never sends. Nothing drafts a reply yet, so a task stays on the list until
you dismiss it.

The reader works in your own Google Chrome, in one tab that stays behind yours, and reads Microsoft
Teams on the web, at the hosts of its commercial service, `teams.cloud.microsoft` and
`teams.microsoft.com`. It needs a program of a third party for that: [What the reader
needs](#what-the-reader-needs) says which one, and what it puts on your computer. The way into the
browser was tried with that program on Debian 13 with Xfce. The reader as a whole has only run
against stand-ins for the browser and for the page: not yet in a real browser, not with a real
account, and nothing of it on macOS or Windows.

When `jobos client reader check` says that this computer has what the reader needs, switch it on
with the name that your chats show for you:

```
jobos client reader on --name "User Name"
```

Give `--name` again for each further name that they show for you. A message by one of these names
is your own and no task. A colleague whose name is written the same would be taken for you.

Each message that somebody sends you from that moment on becomes a task. What was said before that
is kept as context and becomes none. The reader works while `jobos client run` runs, by hand or
from the entry at login, and looks once a minute. An unread mark that it takes by opening a chat it
gives back, and where it cannot, `jobos server reader` says so.

```
jobos client reader status
jobos client reader off
```

The first says what the last pass was:

```
The reader is on since 2026-03-14 09:00. Your own messages are known by the name "User Name".
The last pass ended at 2026-03-14 10:21 and took 9.2 seconds.
The list had 12 chats: 3 were read, 0 could not be read, and 0 were left for a later pass.
It delivered 14 messages, and the server filed 1 task and closed 0.
Unread marks that it took: 1 given back, 0 lost.
Frames of the reader's tab since it began: 31 asked, 0 late, the slowest 0.4 seconds.
```

The second switches the reader off, and it closes its tab. `jobos client pause` stops it too, until
`jobos client resume`, and `jobos client leave` switches it off for good. Switched on again, it
counts from that moment: what was sent in between becomes no task.

JobOS never starts Chrome. While Chrome is closed nothing is read, and the reader goes on when you
open it. If Teams asks for a sign-in, `status` says so: sign in in the reader's own tab, which
stands in the tab group `✦ JobOS`.

If the reader works and finds nothing any more, Teams may have changed its page. `jobos client
reader check --page` says what the reader sees there, in counts and without a word of a chat, so
you can put it into a report.

On the server's computer four commands show the tasks and how the reading goes:

```
jobos server tasks acme
jobos server task acme 12
jobos server dismiss acme 12
jobos server reader acme
```

The first lists what awaits you, the newest first: the number of each task, its state, who asked,
the conversation and the first words. `--state closed` lists the tasks that are done with.

```
  12  new      Ben Sample  Budget round  Please send the report by Friday.
   9  new      Ada Example  Ada Example  Can you look at the build?
```

The second shows one task, its message whole and what was said before it and after it:

```
  12  new      Ben Sample  Budget round  Please send the report by Friday.

The message:
  2026-03-14 10:15  from Ben Sample
        Please send the report by Friday.

Before it:
  2026-03-14 10:02  your own, as User Name
        Good morning.

Nothing was said after it.

It has no draft yet.
```

The third closes a task that needs no reply, or that you have answered: your own answer in the chat
closes a task only where it is a draft that was kept for it, and nothing writes one yet. `--note`
keeps a sentence with the task. The button Dismiss on the server's page closes a task as well,
without a note ([Looking at a day](page.md#looking-at-a-day)).

The fourth says how the reading goes on each computer: when its reader last delivered, when it last
delivered well, and what the last delivery said where it failed. Under that it lists what you
should hear of: an unread mark that the reader could not give back, a conversation whose messages
may be missing or that cannot be read, a reader that keeps failing.

```
laptop                   teams    last delivery 2026-03-14 10:21, last good one 2026-03-14 10:18; the last one failed, not_connected: Chrome is closed, or the chrome-use extension in it is not connected. (3 failed in a row)

2026-03-14 10:21  laptop                   the reader keeps failing
2026-03-14 10:02  laptop                   an unread mark was lost  Budget round
```

`tasks`, `task` and `reader` take `--json`. What a message says is printed as text and nothing
else: control characters are written out, and quoted lines are indented deeper than any line of the
command, so that nothing in a colleague's message passes for one.

## What the reader needs

The reader gets into your Chrome through `chrome-use`, a program of a third party
(https://github.com/leeguooooo/chrome-use) that drives Chrome through an extension. JobOS ships
neither and installs neither: you install them, and you can remove them.

Install, in this order:

1. Google Chrome, and start it once. The setup of `chrome-use` looks for Chrome's settings
   directory, which Chrome makes at its first start.
2. `chrome-use`, version 1.7.4 or newer, on Linux and macOS with its own installer:

   ```
   curl -fsSL https://raw.githubusercontent.com/leeguooooo/chrome-use/main/install.sh | sh
   ```

   It puts the program into `~/.local/bin`. Its last step is the setup of the extension, which is
   the command of the next step. If you have an older `chrome-use`, run the same line again, then
   close Chrome and start it, so that Chrome uses the new program too.
3. The extension: `chrome-use extension install` in a terminal. It opens the extension's page of
   the Chrome Web Store in your Chrome. Click "Add to Chrome" there and confirm. If you use several
   profiles of Chrome, add it in the one in which you are signed in to Teams. The terminal then
   asks whether the tool may restart Chrome from now on to hide Chrome's debugging bar; JobOS was
   tried with the answer `n`. Where the installer ended with "extension setup failed; rerun
   chrome-use extension install", Chrome had never been started: start it and run the command.

`jobos client reader check` then names the program it found and its version and says whether Chrome
is connected. You do not sign in to anything for this.

What this puts on your computer:

- The program, `~/.local/bin/chrome-use`, about 52 MB.
- A directory `~/.chrome-use`, readable by you alone, where the tool keeps its settings, a few
  files for each job, and logs that grow as the reader works. One of the logs holds the address of
  the tool's connection to your browser on every line. Whoever can read that address can drive your
  browser, so do not share these files.
- Two small files in Chrome's settings (`NativeMessagingHosts`) that let the extension start the
  program.
- A file `SKILL.md` in each of `~/.agents/skills/chrome-use`, `~/.claude/skills/chrome-use` and
  `~/.cursor/skills/chrome-use`, whether or not you use the AI programs that read those
  directories. It tells such a program to prefer `chrome-use` for anything on the web. JobOS does
  not use these files.
- Nothing in your shell's start files.

When you add the extension, Chrome lists what it may do: "Access the page debugger backend", "Read
and change all your data on all websites", "Display notifications", "Manage your downloads", "Know
your email address", "Communicate with cooperating native applications" and "View and manage your
tab groups". JobOS uses it to open a tab of its own, to read the page in it and to click in it. The
page that the reader loads appears in Chrome's history like your own, and among the shortcuts of
Chrome's New Tab page.

What you see while the reader works:

- Its tab stands in your Chrome window after your own tabs, under a group labeled `✦ JobOS`. It is
  never brought to the front. The tab and the group stay between two passes, and go when you switch
  the reader off, pause the client or end it. When the client starts, one more tab appears in the
  strip for a fraction of a second and goes again, and a tab that an earlier run left is closed.
- Under the address bar of every tab of that window, your own tabs too, Chrome shows a bar:
  "chrome-use" started debugging this browser, with a button "Cancel". The bar goes with the
  reader's tab. If you press "Cancel", the bar comes back with the reader's next step.
- While Chrome runs, two processes of `chrome-use` run beside it, and a third for each job that is
  being read, until the reader is switched off, paused or ended. One of the two keeps running after
  you close Chrome.

What to leave alone, and what to tidy:

- If you close the reader's tab, the reader lets go of it at once, and within a minute it opens a
  new one. To be rid of the tab for good, switch the reader off with `jobos client reader off`.
  Taking the tab out of the group `✦ JobOS` does not take it away: it is still the reader's, and
  the reader goes on working in it. While you look at the tab, the reader does nothing in it.
- You can close Chrome at any time. When you start it again, the reader goes on in a new tab. If
  you bring the closed window back (Ctrl+Shift+T), the reader's old tab comes back with it as an
  ordinary tab of yours, still under the label `✦ JobOS`. The reader does not use it again and does
  not close it. Close it yourself.
- Each time you close Chrome while the reader has its tab open, Chrome keeps the group as a saved
  group. It stands as a small label `✦ JobOS` in the bookmarks bar, which you see on a New Tab
  page. To remove it, click it with the right button and choose "Delete group".
- If you put a tab of your own into the group `✦ JobOS`, the reader does not touch it, and the tab
  stays in that group after the reader has ended. Take it out with the tab's menu.
