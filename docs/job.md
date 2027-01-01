# What you set for a job

[All pages of the guide](README.md)

This page is for whoever wants JobOS to know more of a job than its name. After it the job has a
time zone, a description and your names there, and you can start its programs with the [passwords
and keys](#the-variables-of-a-job) that the server keeps. Read what protects such a value before you
put one there.

Four things can be set for each job that say what it is, and one says how you write. None of them
has a value until you give it one. Four more are switches, and one is a number.

```
jobos server job set acme --zone UTC --description "Stock of the north shelves"
jobos server job set acme --person "Sam Example" --also Sam --also "S. Example"
jobos server job set acme --name "Acme Bakery"
jobos server job show acme
```

`--zone`, or `--timezone`, is the time zone of the job, by its name in the IANA database: `UTC`, or
a name of the form `Region/City`. `--description` is the job in one line. `--person` is what you are
called there, and `--also` is another name that colleagues use for you. It can be given up to five
times, and the names that are given replace those that were there. `--clear zone` takes a setting
away again, and so does `--clear` with the word of another option.

`--name` gives the job another name, by which the page, the bot and the agent call it. The short
name stays, because directories, addresses and the settings of an agent go by it. A paired computer
has the new name after its next report, about a minute later while its recorder runs.

`--style "short, no greeting"` says how you write, in your own words on one line. The job's agent goes
by it when it drafts a reply for you ([A reply to a colleague](agents.md#a-reply-to-a-colleague)).
You set it, here or on the page under Settings. A Hermes agent that runs the command is refused and
told to give you the text instead, because a message that it reads can ask it for another one. An
agent other than Hermes is not refused.

`--read-meetings on` has the daily pass of the job's agent read each new meeting for what was
decided, promised and left open. It is off until you turn it on ([What was decided and
promised](memory.md#what-the-jobs-agent-writes-and-finds)). What you promised there also stands on
the list of your tasks ([What you promised in a
meeting](tasks.md#what-you-promised-in-a-meeting)).

`--name-work on` has the daily pass of the job's agent give the time of each day its names, as
pieces of work with their hours. It is off until you turn it on ([Having your agent name
it](work.md#having-your-agent-name-it)).

Nothing comes of these two without [the daily pass](agents.md#the-daily-pass). Where no agent has
the job, or its pass does not come, the setting is kept all the same. The command then says what
hinders the pass and which command changes that, and so does the page under Settings.

`--read-calendar on` has the job's agent read the week of your calendar off a picture of the screen
by itself, twice a day at the most, when the calendar was in front for ten seconds. It is off until
you turn it on ([The week on your calendar](calendar.md#having-a-week-read)).

`--agent-pictures off` keeps the pictures of the screens from the job's agents and leaves them the
words that stood there. It is on until you turn it off ([Keeping the pictures from your
agents](agents.md#keeping-the-pictures-from-your-agents)).

`--looks 5` sets how often a day the job's agent looks at your work chats by itself at the most,
where you have switched on that it drafts replies ([Replies that come by
themselves](agents.md#replies-that-come-by-themselves)). It is 20 until you set another number, and
with 0 it looks at none.

`job show` prints what is set, and the command that sets what is not. `--json` prints it for a
program. The [view Settings](page.md#settings) of the server's page shows the same and changes it
too.

The time zone makes the clock of the job, and what JobOS shows of one job goes by it:

- **The server's page** shows every time by it, and a day begins and ends there by it.
- **The commands on the server's computer** print the times of a job by it, and read by it what you
  type for `--at`, `--from`, `--to` and `--day`. As a rule, the last line of what a command prints
  says so for a job with a time zone: `Times are acme's clock, UTC.`
- **The job's agent** takes and gives every time by it. Each answer of a tool that holds a time says
  whose clock it is, and the record of a day is of the job's day.

A time with its offset from UTC behind it, as in `2026-03-14T10:17+00:00`, is the same moment by
every clock. On a day on which a clock is put back, an hour comes twice. A time in it is shown with
its offset, and refused where you or the agent give it without one: the refusal has both ways to
write it. Only the text of what stood on the screens has the offsets in lines of their own
([Searching the words](screen-words.md#searching-the-words)). On a day on which a clock is put
forward, some times are missing. One of them is read by the offset that held before the change, so
it stands for a time that is later by as much as the clock was moved.

A job without a time zone goes by the clock of the computer: the page by that of the computer on
which your browser runs, the commands and the agent by that of the server's computer. So does a job
whose time zone that computer does not know, and the page, the command or the answer says so then.
`jobos server delete` is the exception: for such a job it takes no day and no time that would have
to be read by the computer's clock ([Deleting a stretch](privacy.md#deleting-a-stretch)).

Whatever is set, these go by the clock of the computer on which they run: `jobos server clients`,
`jobos server changes` without a job, the server's log, `jobos setup` and every command of `jobos
client`. The daily pass starts by Hermes's clock ([The daily pass](agents.md#the-daily-pass)). With `--json`
the commands of `jobos server` print moments as numbers, which are the same by every clock, but for
the text of `activity`.

When you change the time zone, everything that is kept is shown by the new clock. The text file that
lies beside a transcript in the server's `data` directory stays as it was written, and its head says
whose clock it has where the job had a time zone then. The record of a day keeps its date.

A change of the computer's time zone does the same for a job without one: JobOS goes by the new zone
within some seconds, without being started again. A page that is open in Safari goes by the old one
until you load it anew, and what your agent looks up in a Hermes gateway on Windows does until that
gateway is started again ([the command](agents.md#giving-a-hermes-agent-the-recordings)).

The description and the names are told to the job's agent when a chat begins, and go to its AI
provider with every chat ([What leaves the computer, and what does
not](privacy.md#what-leaves-the-computer-and-what-does-not)).

The commands were tried on Debian 13 beside a real server with records that were made for the test:
for a time zone whose clock never changes, and for another one around the two days of a year on
which its clock changes. The page was tried there in Chrome and in Firefox without a window, and an
agent with a model has used the tools by the clock of a job that had a time zone of its own. Not
tried: a chat that begins with the description and the names, and the time zone of a job on macOS or
Windows.

## The variables of a job

The server can also keep the environment variables of a job: the passwords, keys, addresses and
settings that its programs read. Each belongs to an environment of the job: to Default, or to one
that you name, such as `dev` or `prod`. You set and read them with commands, or in a view of the
server's page.

```
jobos server env set acme DB_PASSWORD --env dev
jobos server env list acme
jobos server env run acme --env dev -- ./deploy.sh --fast
```

The first command asks for the value, and the terminal does not show what you type. It takes no
value on its line, because the list of running programs and the history of your shell would keep
it. The second lists the variables of each environment by their names, and never with a value. The
third starts a program that finds the variables in its environment.

A program that is started with `--env dev` gets the variables of Default and those of `dev`. Where
both have a name, that of `dev` counts. Without `--env` it gets those of Default alone, and `set`
puts a variable there. `jobos server env list acme dev` shows what a program gets with `--env dev`,
and where each variable comes from. `run` refuses an environment that is not there, so that a
mistyped `--env prdo` does not hand the values of Default to a program that was meant for another
place.

For a value of several lines, such as a key, name a file:
`jobos server env set acme TLS_KEY --env dev --file key.pem`. A value of more than 512 bytes goes
in the same way: on Linux and macOS `set` refuses a longer one that is typed or pasted, because a
terminal can cut a long line without a word. If Enter does nothing on a Mac, the line is full: end
the question with Ctrl-C. `--file -` reads the standard input. Where the variable has another
value, `set` asks before it puts the new one in its place, and `jobos server env unset` asks before
it removes one. Where nobody can be asked, as in a script, the one needs `--replace` and the other
`--yes`.

`jobos server env import acme dev.env --env dev` sets the variables of a file of lines
`NAME=value`, all of them or none: none where a line is wrong, and none where a variable has
another value and `--replace` is not given. The value is everything behind the first `=`, quotes
too. `--dry-run` says beforehand what would be added and changed. `jobos server env dotenv` prints
such a file for other programs, with quotes around a value that many of them would cut or change
without these, and `jobos server env get` prints one value. What these two print stands on your
screen, and is in the recording if the computer is recorded.

Behind `--` stands the program that `run` starts, with everything that it is given. It has your own
environment too, and the job's value wins over one that is there. The exit status is the program's.
A program that is not found ends the command with 127, and one that does not start with 126.

The view Environment variables of [the server's page](page.md) shows no value until you ask for one,
because the page can stand on a screen that is recorded. It has a card for each environment with the
names and the descriptions of its variables, the day on which each was changed last, and which of
them are empty. Copy puts a value on the clipboard without showing it. Show opens it under its line,
until you press Hide or Change, the variable is changed somewhere else, or you leave the view. A
browser can refuse to let the page copy, and the line says so then.

Below the cards you add a variable, and Change and Remove stand in the line of each. The page asks
before a value takes the place of another and before a variable is removed. Where a command or
another tab was faster, nothing is changed: the page shows what is there now, and you decide again.

The field for a value hides what you type or paste, one line or several, and grows with the first
line break. The value is kept without the line break at its end, by the page and by `set --file`,
so an Enter after a password is no part of it. It is no field for passwords, because a browser
offers to keep what stands in one. That has a price: Chrome hands what stands in it to a screen
reader as it is, and not as dots, so a screen reader can read it out. A browser that cannot hide
several lines gets a field for passwords all the same: when it offers to keep the value, answer no.
Its field for several lines shows what you type, and says so before you begin. What you typed and
did not save is gone when you leave the view.

These can read a value: every program that runs under your account, and so an agent that has a
terminal or can read files; whoever holds the owner token of this server, which a pass of a package
that you installed is given; a program that you start with `run`, and what that program starts
itself; and an administrator of the computer. A copy of the records holds the values too: a backup,
a snapshot of the disk. So does a recording of a screen on which a value was shown. JobOS leaves the
value out of the words that it reads there, where the name of the variable ends in `PASSWORD`,
`TOKEN`, `SECRET` or `KEY` ([What is left out of the
words](screen-words.md#what-is-left-out-of-the-words)).

What an agent reads goes to its AI provider. JobOS gives the agent no tool that reads a value. That
is a rule of its tools and no wall.

To have a program use a value without putting it into a command or into a request to a model, start
it with `jobos server env run acme --env dev -- PROGRAM`. An agent can be told to use this line. It
sees what the program prints: a program that prints its environment shows the values to the agent
too. `run` isolates nothing.

Know what protects a value before you put one there
([ARCHITECTURE.md](../ARCHITECTURE.md#environment-variables)):

- **A value is not encrypted.** It stands in the server's records, the file `server.db` under
  `data`, as it was written.
- **Other accounts of the computer are kept out on Linux and macOS,** by the rights of the files.
  Before a value is written, JobOS closes the directory of the records and the files of the records
  to them. Where that cannot be done, it takes no value. An access list that lets another account in
  all the same is not looked for. On Windows JobOS changes no rights of files.
- **A value that you replace or remove is taken out of the file,** and no earlier one is kept. A
  copy of the file that was made before still has it. While another program reads the records the
  old value can stay beside them, until the next change of a value, the next deletion or the next
  start of the server. `jobos server env list` says so for as long as that is the case, and so
  does the view, unless the sign-in only reads.
- **A backup of `data` holds your passwords and keys.** Keep it where nobody else can read it.

The commands were tried on Debian 13 by scripts, beside a real server and without one, and at a
terminal at which a script typed. On macOS 27.2 their tests pass. On Windows 11, in a virtual
machine, they pass too, and `run` starts programs in them; the tests at a terminal do not run there,
so no value has been typed at a console on Windows, and no `run` has been ended there with Ctrl-C.
No person has typed one of the commands on macOS or on Windows, and no agent has used them.

The view was tried on Debian 13 in Chrome and in Firefox without a window, beside a real server and
its commands: a variable was added, shown, copied, changed in one tab after another tab had changed
it, and removed. In windows on macOS 27.2 a script typed into a copy of the view with the same
field, in Safari 27.2, Chrome 159 and Firefox 162. What it typed or pasted was hidden from the
first character on, no browser offered to keep it, and nothing of it came back when the browser was
started again. What it typed arrived as it was, but for one case: in Safari the second of two
blanks changed places with the next letter in three of four runs in which the script typed without
any pause, and in none of eight with 15 milliseconds or more between the keys. With a field for
passwords all three offered to keep the value. No person has used the view yet.
