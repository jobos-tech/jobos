# A bot in Telegram

[All pages of the guide](README.md)

With a bot of your own in Telegram you see on your phone whether your computer records, and the bot
tells you when nothing is recorded. Others can use it too: a colleague who reads along, or somebody
who only looks after the computer and is shown nothing of what was recorded.

You need Telegram, and a JobOS server that reaches the internet. Each job has a bot of its own.
JobOS does everything else without one.

- [What goes through Telegram](#what-goes-through-telegram)
- [Connecting a bot](#connecting-a-bot)
- [The menu](#the-menu)
- [When nothing is recorded](#when-nothing-is-recorded)
- [Who may use it](#who-may-use-it)
- [Which messages come](#which-messages-come)
- [When the bot does not answer](#when-the-bot-does-not-answer)
- [Taking it away](#taking-it-away)

## What goes through Telegram

Everything that the bot shows and everything that is written to it goes through Telegram, and
Telegram can read it. That is so with every bot, because the chat with one is not encrypted from
end to end. What was sent stays in the chat until somebody deletes it there, and a deletion in
JobOS does not reach it. If your work must not go there, do not connect a bot.

Your server asks Telegram for what was written, over an encrypted connection. Telegram never
connects to your computer, so no port is opened and nothing is set in a router.

The token of the bot is its password: whoever has it can read what is written to the bot and write
as the bot. JobOS keeps it in a file that your account alone can read. No command and no page shows
it, and it is in no log. What people write to the bot and what it answers is in no log either.

## Connecting a bot

On the computer that keeps the recordings:

```
jobos server bot connect acme
```

The command says how a bot is made, asks for its token, and waits for you:

1. In Telegram, open the chat with `@BotFather` and send it `/newbot`.
2. Answer its two questions: any name, and a second one that ends in `bot`.
3. Copy the token that it gives you, a number, a colon and about 35 letters and digits, and paste it
   into the terminal. The terminal does not show it.
4. Open the address that the command prints, such as `https://t.me/acme_example_bot`, and press
   Start.
5. The command asks "Maria (@maria) wrote to the bot. Is that you?" Answer yes, and you are the
   owner of the bot.

It waits for a quarter of an hour, and can be begun again. The view Telegram of the [server's
page](page.md#looking-at-a-day) does the same in a browser.

The bot has to be for JobOS alone. Telegram gives each message to one reader, so a bot that another
program reads, such as your Hermes, does not work here. JobOS says so when it finds that out.

The bot answers while the server runs. What is written while it does not is done when it is back, if
that is within a day. A press on a button waits for two minutes, because Telegram keeps it no
longer: press it again if the server was away for more.

## The menu

`/menu` opens it, and so does anything that you write which answers no question. Its first lines say
whether your computer records:

```
JobOS, Acme
Recording since 08:02
```

- **Status** says of each computer of the job whether it records and since when, or why it does not,
  when it was last heard from, and up to when its pictures and the words on them have arrived. Where
  a Hermes agent belongs to the job, it says when the daily pass comes ([The daily
  pass](agents.md#the-daily-pass)).
- **Ping** says whether the server and each computer answer, and nothing else.
- **People** shows who may use the bot ([Who may use it](#who-may-use-it)).
- **Settings** has the switches of its messages ([Which messages come](#which-messages-come)).
- **Who am I** says what your role is, and **Help** what the bot is.

You see the buttons that your role allows, and no other. Every time is that of the job's clock
([What you set for a job](job.md#what-you-set-for-a-job)), wherever your phone is. Status says how
far that clock is from UTC.

## When nothing is recorded

When a computer should record and has not done so for five minutes, everybody on the bot is told
once, with the reason and what can be done:

```
Nothing is recorded on laptop since 14:50.
Its disk has too little room. It goes on by itself once there is more room.
```

They are told once more when it is over:

```
laptop records again.
Nothing was recorded from 14:50 to 15:10: 20 minutes.
```

You are told when the system does not let JobOS record the screen, when the desktop has ended the
sharing of the screen, when the disk is too full, when the directory for the recordings is not
attached, and when the recorder runs and writes no picture or no sound. You are not told of a pause,
a locked screen, a computer that sleeps or is switched off, or a recorder that you stopped.

That is the rule of [JobOS's icon](icon.md#when-nothing-is-recorded), as far as a server can know
it, with two differences. The server does not know whether somebody is at the computer, so it tells
you also when nobody is. And a recorder that ends by itself says nothing more to the server, which
looks like a computer that sleeps. JobOS can tell the two apart only where the server is on that
computer. There you are told, and on any other computer its icon tells whoever is at it.

## Who may use it

| Role | What it means |
|---|---|
| Owner | One person: whoever said "that is me" when the bot was connected. Sees everything, turns the switches, and says who may use the bot and as what. |
| Admin | The same, but for other admins: an admin neither makes one nor takes one off. |
| Subscriber | Sees everything that the bot shows of the record, and changes nothing. |
| Maintenance only | Hears when nothing is recorded, and sees with Ping whether the computers answer. Is shown nothing of what was recorded. |

To let somebody in, have them open the address of the bot and press Start. They get no answer. The
owner and the admins get a message with the name and a button for each role that they may give. It
comes once a week for each person and for five people a day at the most, because strangers try the
names of bots. Whoever gets a role is told by the bot what they will see.

Everything else is under People in the bot: another role, taking somebody off, and for the owner
handing the bot over. That asks twice, because the new owner alone could hand it back. The one who
hands it over is an admin then. The role of somebody is looked up at every press, so the buttons of
an old message do nothing for whoever is off the bot.

Commands do the same, and so does the view Telegram of the page, which does not hand the bot over:

```
jobos server bot people acme
jobos server bot people acme Ada --role subscriber
jobos server bot people acme Ada --remove
jobos server bot people acme Ben --role owner
```

The first one lists who is on the bot, and who wrote to it in the last seven days and has no role.
These are the people whom the other commands can name.

Whoever blocks the bot in Telegram stays on the list, with a word that says so, and is sent nothing.
When they press Start again they are back, and what they missed does not come any more. In a group
the bot answers nobody, and it leaves the group.

## Which messages come

Under Settings the owner and the admins switch off what nobody wants to hear, for everybody on the
bot. Each kind of message that this server can send has a switch. What the bot says about its people
has none.

A message comes once. One that could not be sent waits for the network, and is dropped when it would
come too late to be of use: a message about a computer that records nothing after a day. When the
server ends while it is at something that you have just pressed, the bot says afterward that it does
not know how far that came, and does not do it again.

## When the bot does not answer

```
jobos server bot status acme
```

says whether it works, and if not, since when and why. The view Telegram of the page says the same.

- **The server does not run.** Start it with `jobos server run`, or have it start at login
  ([Starting at login](setup.md#starting-at-login)).
- **Telegram cannot be reached.** The server tries again by itself, at the latest after a minute.
  Where a proxy is set for the account of the server, the bot goes through it. It has to be an HTTP
  proxy: one for SOCKS does not work.
- **Another program reads the bot.** End that program, or make another bot for JobOS.
- **Telegram does not know the token any more,** because the bot was deleted or `@BotFather` gave
  it a new one. Disconnect the bot, and connect it with the token that it has now.
- **You have no role.** The bot gives strangers no answer. The owner sees you under People.

## Taking it away

```
jobos server bot disconnect acme
```

asks, and then forgets the bot, its people and its token. So does Disconnect on the page. What the
bot has sent stays in the chats. To delete the bot itself, send `/deletebot` to `@BotFather`. `jobos
uninstall` deletes the token as well ([Removing JobOS](install.md#removing-jobos)).
