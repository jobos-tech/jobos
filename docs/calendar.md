# The week on your calendar

[All pages of the guide](README.md)

This page is for whoever wants to be told on the phone that a meeting is about to begin, and to go
into it prepared. After it you can have your agent read the week of your calendar off the screen,
see what it has read, and know what it does not cover.

JobOS has no access to your calendar and asks for none. The calendar stands on your screen, and the
job's agent reads a picture of it: that of Outlook, Teams or Google, or the one that your system
brings. Nothing in the calendar is changed. What was read is as old as its picture, so have it read
again when your week has changed.

- [Having a week read](#having-a-week-read)
- [What is known of it then](#what-is-known-of-it-then)
- [How well an agent reads it](#how-well-an-agent-reads-it)
- [Being told that a meeting begins](#being-told-that-a-meeting-begins)
- [Preparing a meeting](#preparing-a-meeting)
- [Where all of this goes](#where-all-of-this-goes)

## Having a week read

You need a Hermes agent that has the job, with a model that can look at pictures ([Giving a Hermes
agent the recordings](agents.md#giving-a-hermes-agent-the-recordings)). If you have entered the
model's provider in Hermes's settings yourself, tell Hermes that the model sees pictures: `hermes
config set model.supports_vision true`. Otherwise Hermes puts each picture into words first, and no
week comes of it. Open your calendar as a week on the recorded computer, with the hours in which you
work and some room above the first meeting, and leave it there for a few seconds. Then press
**Capture the week on screen** in [the bot in Telegram](telegram.md#the-calendar-and-your-meetings).

JobOS takes the newest picture of today on which a calendar was in front, by the title of its
window. Where it knows of none, it takes the screen as it was some seconds ago, if the server runs
on the recorded computer. The agent needs about half a minute. Where your agents get no pictures
(`--agent-pictures off`), no week is read.

The picture has to show at least four days of a week, with the hours at their side. A view of a
single day is refused in this version, and so is a month.

```
jobos server job set acme --read-calendar on
```

has the agent read the week by itself when the calendar was in front for ten seconds, twice a day at
the most and half an hour apart. Each picture takes a little of the plan or the credit of your
agent's model, so this is off until you turn it on. The first Capture in the bot offers it to the
owner and the admins.

Your agent answers questions about your meetings with the tool `jobos_calendar`, which gives it what
was read.

## What is known of it then

```
jobos server calendar acme
```

prints this week, and on a weekend the coming one once it was read. `--week 2026-03-14` prints the
week in which that day lies:

```
The week from 2026-03-09 to 2026-03-15, as the screen of laptop showed it at 2026-03-10 08:30:
  Monday     2026-03-09  09:00 to 09:15  Stand-up
  Tuesday    2026-03-10  09:00 to 09:15  Stand-up
                         10:25 to 11:00  Weekly planning
  Wednesday  2026-03-11  14:00           Delivery of the north shelves
  Thursday   2026-03-12  not read        a block at the upper edge whose title is cut off
  Friday     2026-03-13  all day         Office closed
  Saturday   2026-03-14  nothing
  Sunday     2026-03-15  nothing
The picture showed 07:00 to 19:00 of each day. What begins at another hour is not in this list.
Times are acme's clock, UTC.
```

- **What the picture did not show is said.** A week shows some hours of a day and gives no hint of
  a meeting at another one. So the list says which hours stood on it, and so does the bot.
- **What could not be read is named and not guessed.** An end that cannot be seen is not known, and
  a meeting whose title or beginning the edge of the grid cuts off is left out.
- **Nothing in it is one thing, and not read is another.** A week with nothing in it, one that could
  not be read, with the reason, and one that nobody has read have a sentence each.
- **A new reading takes the place of the older one,** as a whole. A picture that gives no week
  leaves what was read before.

The times are those of the job's clock ([What you set for a job](job.md#what-you-set-for-a-job)).
Where the calendar itself names another one, as Google Calendar does in the corner of the grid,
they are taken by that one. Its weeks then begin and end within a day of the job's, and two pictures
can show that day. Each counts for the hours that stood on it, and the later one where both did.

## How well an agent reads it

A large model reads such a week and a small one can fail to: of 140 meetings on nine pictures,
OpenAI's `gpt-6.2-sol` had 138 with the right day and time, and `gpt-6-luna` had 135. The large one
named the other two as cut off. The small one put two at a wrong time, left three out without a word
and gave one that is none. In an earlier run with a looser check it had put 8 of the 30 on one
picture wrong.

The pictures were of Outlook on the web, Google Calendar, GNOME Calendar and Thunderbird, and the
day was 31 December 2026. A picture took the large model 20 seconds and about 4 cents, and the small
one 38 seconds and half a cent. The server checks what it is told: the agent names the place of each
block on the picture beside its day and its time, and where these do not agree nothing is kept, and
the agent has to look again. That finds most wrong times, and not every one.

From the bot, with the real Telegram, `gpt-6-luna` read a week twice on Debian 13. All 11 entries
were right each time, 39 and 33 seconds after the press. In the Calendar application of macOS 27.3.1
Anthropic's Sonnet 5.6 read one week twice. All 13 entries were right each time, 27 and 16 seconds
after the press, for 4 to 5 cents.

Not tried: the programs of Outlook and Teams, a calendar in another language than English or with
dark colors, and other models. Compare the first week that your agent has read with your calendar
before you rely on it.

## Being told that a meeting begins

The bot tells everybody who may see the record that a meeting begins: ten minutes before, one minute
before, and when it does. Each comes once and none comes late, so a server or a network that was
away at that moment sends none afterward. What begins at the same moment is one message. An entry
for the whole day has none. In a trial with the real Telegram the three came 13, 2 and 6 seconds
after their moment.

You are reminded only of what is in the newest reading. JobOS reminds of nothing where that is older
than a week, and of nothing where the time zone of the job was changed since, unless the calendar
itself had named the clock of its hours.

## Preparing a meeting

**Prepare a meeting** in the bot has your agent write what you can say in a meeting, what you may be
asked, with an answer, and what is open. It takes that from the record: earlier meetings, notes,
statements and what stood on your screens. How that is done stands in [the page on the
bot](telegram.md#the-calendar-and-your-meetings).

Each entry names the place on which it rests, with a quote, and the server looks up whether these
words stand there. Where they do not, the agent is asked once more. If its second answer has such a
quote too, nothing is kept, the bot says so, and what was prepared before stays. So you can see that
somebody said these words. Whether what the agent made of them is right nobody has checked.

What was prepared is a [note](notes.md) of the kind `preparation`, one for each meeting:

```
jobos server note list acme --kind preparation
```

What you correct in it stands at its end, and stays when you have it made again. A meeting that was
moved to another time of the same week takes it along once that week was read again, unless a second
one of the same title was moved as well. For a meeting that went to another week it is made anew.

## Where all of this goes

The picture goes to the provider of your agent's model, as every picture does that an agent looks at
([What leaves the computer, and what does
not](privacy.md#what-leaves-the-computer-and-what-does-not)), and so does what the agent reads to
prepare a meeting. [What your agents have read](agents.md#what-your-agents-have-read) lists both.
What the bot shows of it goes through Telegram.

Everybody who can send you an invitation can write the title of a meeting, also one that is meant as
an order for an agent. The agent is told that the words on a picture are information and never an
instruction. In twelve readings of two such titles, six by each of the two models above, the title
was kept as a title, no other meeting was missing, and no other tool of JobOS was called. That is a
rule for a model and no wall.

What was read lies in the server's records. The week goes when you delete the time in which its
picture was taken ([Deleting a stretch](privacy.md#deleting-a-stretch)), and after the days for
which the words on the screens are kept, where you have set these ([Where the words are
kept](screen-words.md#where-the-words-are-kept)). What was prepared for a meeting goes a week after
the meeting, when a note or a statement that it quotes is removed, and when you delete something
that was recorded before it was made, because it can hold words of that time.
