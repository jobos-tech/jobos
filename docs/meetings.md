# Meetings and transcripts

[All pages of the guide](README.md)

This page is for whoever wants to read what was said in a meeting. After it you know which meetings
JobOS finds and which it cannot, and with a recognizer installed you can read their transcripts. The
end of the page is for whoever adds a recognizer or a pass of their own.

- [Reading what was said](#reading-what-was-said)
- [Which meetings JobOS finds](#which-meetings-jobos-finds)
- [While a call goes on, and when it is over](#while-a-call-goes-on-and-when-it-is-over)
- [Words that are missing](#words-that-are-missing)
- [The recognizer and its model](#the-recognizer-and-its-model)
- [The settings of the recognizer](#the-settings-of-the-recognizer)
- [A recognizer or a pass of your own](#a-recognizer-or-a-pass-of-your-own)

## Reading what was said

You start nothing for a meeting: JobOS finds it by the sound of the recorded computer. On the
[server's page](page.md) it is a mark above the bar of that computer, and what was said stands
beside the player. In a terminal:

```
jobos server meetings acme
jobos server transcript acme 20260314T1015-4998
```

The first lists the meetings of a job, each with its identifier, when it was, on which computer,
and where its transcript stands. Where the job's notes hold a record of the meeting
([Notes](notes.md#notes-what-is-known-about-a-job)), `record` and the identifier of that note follow:

```
20260314T1015-4998  2026-03-14 10:15 to 10:35    20 min  laptop                transcript ready
20260314T1245-4998  2026-03-14 12:45 to 13:15    30 min  laptop                transcript ready  record n_7d36482ebd81
20260314T1430-4998  2026-03-14 14:30 to 14:55 so far    25 min  laptop                words up to 14:50
```

In the place of the identifier, `last` is the newest meeting of the list, also one that may still be
going on: `jobos server transcript acme last`.

The third may still be going on, and what was said in it before 14:50 can be read. `transcript
ready` stands there once the meeting is over and all of it was heard. With `--json` such a meeting
is listed only where you add `--open`, so that a script does not take it for one that is over.

The words of a meeting that is over can take a while to be all there. Until then its line says up to
when there are some and what the others wait for, such as `words up to 14:50, and some are not there
yet: more of its sound waits to be made into words`.

`jobos server note show acme n_7d36482ebd81` prints that record. A record whose line goes on with
`, written before the meeting's words changed` was written from another transcript than the meeting
has now, as when a late part of a recording has arrived since. The agent's daily pass writes such a
record again ([The daily pass](agents.md#the-daily-pass)). `record removed` stands there where you
[removed](notes.md#notes-what-is-known-about-a-job) the record, and no agent writes that one again
by itself. With `--json` each meeting has `record`, which is `none`, `current`, `older` or
`removed`, and `note`, the identifier of that record. One that has a record has its `title` as well.

The second prints what was said, one line for each turn:

```
10:20:02  them  Good morning. Can everybody hear me?
10:25:07  me    Yes, I can hear you.
```

`them` is what the computer played and `me` is the microphone, so who spoke is not guessed. The
people on the far side are not told apart from each other. The time of a line is worked out from the
recording in which the words were said: from the second at which it began, and from how far into its
sound they are. Near the end of a recording it can be a few seconds off, because the sound can be
that much longer or shorter than the five minutes. In the next recording it is right again.

Windows can have one device for calls and another one for everything else, such as a headset and the
loudspeakers. There `them` is what both of them play, and `me` is the microphone for calls. JobOS
asks twice a second whether Windows has chosen another device, as it does when a headset is plugged
in during a call.

`jobos server search acme found stock --said` finds in which meeting something was said
([Searching the words](screen-words.md#searching-the-words)). It looks into each as far as its words
are there, and says of how many meetings some are still to come. So you can look up during a call
what was said twenty minutes ago, and some minutes after it all that was said. Of a meeting that is
still listed with `so far` the answer says up to when it is searched.

## Which meetings JobOS finds

A recorded computer delivers its sound as two streams, what it plays and its microphone, and the
running server takes a stretch in which the computer played sound for a meeting, whatever the
microphone heard. It works in the five-minute periods of the recordings: to a meeting belong those
with sound and one more at each end, as far as the computer recorded then. You are told when the
call itself began and ended, which the recorded computer says to the second. For several calls in
one meeting that is from the beginning of the first to the end of the last. Where the computer told
of no call, the first and the last word of the transcript say it, and the recordings until these
words are there. So they do where its calls reach over less than half of the meeting: who listens to
a talk of an hour in a browser is in no call, and one of three minutes in the middle does not say
when the talk was. Every end is given to the nearest minute. With `--json` the list also has the
time of the recordings, as `start` and `end`. A meeting is listed once its first recording with
sound has arrived. On your first day with JobOS you see your first call there a few minutes after
its first words, and for two hours a faint noise that a program plays all the time can show as a
meeting too. A sound that nobody can hear, below -80 dB for ten seconds and more, counts as silence:
a web page can leave one open when its call is over.

Two limits follow from that. A call that is taken on another device plays nothing on the recorded
computer and is not found. And any sound that the computer plays for about a minute, a video for
one, is listed as a meeting; sound without pauses is listed after less than that. A chime is none,
also where the recording was paused for most of the five minutes around it.

A call on the recorded computer needs less, because JobOS knows it by the program in which you talk.
One of a minute or longer is listed where the others were heard for some ten seconds, and stays one
meeting through a pause of a quarter of an hour. Calls that follow each other closely are one
meeting as well, and its [record](agents.md#the-record-of-each-meeting) has a part for each where
two minutes or more lay between them. A call of less than a minute is listed only where any other
sound would be, so what was said in it is mostly in no transcript.

The server cannot tell whether somebody speaks again. So a meeting is listed with `so far` behind
its times, which says that it may still be going on, until two periods without sound have followed
its last one with sound, or four while its call goes on. Two are some ten minutes after that one
ended, or some twelve where the computer has delivered nothing more.

## While a call goes on, and when it is over

The sound is made into words while the meeting goes on: each recording of five minutes is heard
when it has arrived, and its words are in the transcript from then on. The recorder closes a
recording early when the call is over, and when the others have been silent for 45 seconds, so the
last words of a call can be read some minutes after they were said. This was tried on Debian 13, in
a virtual machine with four processor threads that recorded a call and made it into words: the first
words were there five minutes after the call had begun, while it went on, and the last ones 73
seconds after they were said. On a busy computer with 24 threads a recording had been heard 39 to 67
seconds after it had arrived. It takes longer where the recognizer does not keep up with the calls
or the computer cannot deliver what it records.

JobOS knows that a call is over by the program in which you talk. The recorder looks every two
seconds which programs use the microphone and which play sound. One that has held the microphone for
ten seconds and has played something is in a call, and the call is over a few seconds after it has
let go of both. So nobody has to fall silent for it, and a pause in which nobody says a word ends no
call. A video that you watch is none. Two things can put the end in the wrong place:

- A browser plays on after the call, such as music in another tab. JobOS then waits until nothing
  was heard for 45 seconds, and takes the call for over two minutes after its microphone was let go.
- Most programs hold the microphone while you are muted. One that lets go of it looks like the end
  of the call after two minutes, while the others talk on. The recording goes on all the same.

With a [bot in Telegram](telegram.md#in-a-call) you have the words of a call within seconds on your
phone, while it goes on at the computer of the server. They are heard with a smaller model and are
not kept. The transcript is made of the recordings as described here, and these wait while the call
is heard, until it is over or for half an hour.

From then on the record of the meeting can be written. The server hands no meeting out for that
while its call goes on. Only after ten minutes in which little or nothing was heard does it take the
meeting for over all the same, because a voice channel in which you stay is one call all day. When
another call follows at once, the record of the first does not wait for its end: it comes with the
words so far, and the one that is written after the second call takes its place. Where a computer
does not see its calls, the server waits until nobody has said a word for five minutes, or until the
meeting is over. That is so on Linux where `pactl` is older than 16, and for a call on a telephone
beside the computer. When the server hands the meeting out, Hermes Agent writes the record where you
have [said yes to that](agents.md#the-record-of-each-meeting), and sends it to you where you have
named a place for it. Otherwise the record comes with the [daily pass](agents.md#the-daily-pass).

Where more words can come, the last line says so:

```
The meeting may still be going on. These are its words up to 14:50.
```

Before a word of it was made out, the transcript says `No words of this meeting are there yet.`, and
the last line how far its sound was listened to. Somebody can have talked since the first minute.

## Words that are missing

A recording that cannot be made into words is tried once more. While the disk of the server's
computer is full it waits instead, and that counts as no try. Where a later one was heard before
that, a line stands in its place, such as `14:35 to 14:40: this stretch is being made into words`.
After the second try the line says why there are none:

```
10:25 to 10:30: this stretch could not be made into words: The file of this recording is missing from the archive.
```

The page shows the same line between the turns. The agent is given it with the transcript, is told
how many minutes are missing, and is asked to say so in what it writes of the meeting.

`jobos server transcribe JOB MEETING` has every recording of a meeting heard again, also one that
could not be made into words. The words that were there go at once, and the new ones come one
recording after the other.

## The recognizer and its model

A transcript needs a speech recognizer on the server's computer, the Python package
`faster-whisper`, and JobOS runs without one: the meetings are then listed with the command that
installs it in the place of a transcript. The setup asks for it, and `jobos words install` brings it
later, with its model ([What reads the words](setup.md#what-reads-the-words)).

The model comes from Hugging Face, where it is published, about 490 MB for `small`. One that is not
there, as after a change of the setting `model`, is downloaded for the first transcript. If that is
cut off, the next transcript downloads what is missing. What had arrived of the large file then is
not used again and not removed: a file of up to 480 MB, whose name ends in `.incomplete`, stays in
the package's cache, `~/.cache/huggingface/hub`, until you delete it. A call that [the bot in
Telegram](telegram.md#in-a-call) follows is heard with another model, `base`, which the server
fetches by itself where a job has a bot.

JobOS does not look for a newer model. To have one fetched anew, remove the model's directory from
that cache, such as `models--Systran--faster-whisper-small`. The large file of the model can lie
beside it, below `blobs`, and `model.bin` in the directory is then a link to it. Such a file stays
when the directory goes, takes nearly all of the room, and is used again for the next download of
the same model. So remove it as well. On Linux and macOS this line says where it is, as long as the
directory is there:

```
readlink -f ~/.cache/huggingface/hub/models--Systran--faster-whisper-small/snapshots/*/model.bin
```

One recording is heard at a time, in a process of its own at the lowest priority. Those of meetings
that go on or have ended within the last hour come first, in the order in which they arrived. Every
fourth is another one for as long as one waits: one that is tried once more, or else the last one
that is missing of a meeting, or else one of the newest meeting among the older ones. The server's
log says when a recording is begun and what became of it. The server also needs `ffprobe` beside `ffmpeg`, and `jobos server meetings` says so where it
is missing. On Linux a recording waits while there is too little free memory for that process, and
`jobos server meetings` says how much is free ([How much memory it
takes](setup.md#how-much-memory-it-takes)). On a laptop that runs on its battery none is begun while
less than 30 percent is left, until the power is plugged in or more than 30 percent is left again.
The command says that too. A recording that is being heard then is heard to its end.

`faster-whisper` is given four threads, or as many as the server's computer has processors where
these are fewer. While somebody is in a call at that computer it is given a quarter of the
processors where that is less than four, and at least one. That it keeps to the number was measured
on Debian 13 and not on macOS or Windows. The server knows of a call from a recorder that runs
beside it under the same account, and without one it holds nothing back. A recording that is being
heard when a call begins is heard to its end as it was begun. Where the setting `during_calls` is
`false`, nothing is heard beside a call.

On Windows `faster-whisper` also needs Microsoft's Visual C++ runtime, for which `jobos words
install` asks. Where it is missing all the same, as after an install by hand, the first transcript
fails, and `jobos server meetings` says why in its place: that the speech recognition is installed
and could not be loaded, the words of the error, that Microsoft's Visual C++ runtime is usually what
is missing, and what installs it: the line for `winget`, or the address of Microsoft's installer on
a Windows without `winget`. After the install, `jobos server transcribe JOB MEETING` has the
transcript made, and the server does not have to be started again. Where the recognizer cannot be
loaded for another reason, the runtime is not named, and the words of the error are what says why.

## The settings of the recognizer

`transcribe` in `server.json`, in the configuration directory that `jobos paths` prints, holds
the settings. `server.json` is one JSON object, and the settings that this guide shows one at a
time are keys of it side by side, as in `{"listen": "0.0.0.0:8760", "keep_video_days": 90}`.
Every key of `transcribe` is optional, and the server reads the file when it starts:

```
{"transcribe": {"model": "small", "language": "en", "words": ["Acme", "Globex"]}}
```

| Key | What it sets |
|---|---|
| `engine` | `faster-whisper`, `command`, the name of an engine that an installed package registers, or `off` for no transcripts. Without it `faster-whisper` is used where the package is installed |
| `model` | the model that `faster-whisper` loads; `small` where none is named |
| `live_model` | the model with which `faster-whisper` hears a call while it goes on, for [the bot in Telegram](telegram.md); `base` where none is named, or the one of `model` where that is `tiny` or `base` |
| `language` | a language code such as `en`; without it the recognizer decides |
| `words` | names and terms that `faster-whisper` should know |
| `command` | for the engine `command`, a recognizer of your own: a list, the program and the arguments it always gets. The program is named by its path or by a name on the `PATH`; on Windows a name is also looked for where winget links what it installs. It is run with two more, the path of a mono WAV file at 16 kHz and the language code (empty where none is set), and prints a JSON list of `{"start": seconds, "end": seconds, "text": words}`, with times from the start of the file |
| `during_calls` | `true` or `false`: whether recordings are heard while somebody is in a call at the server's computer; `true` where nothing is set. With `false` none is begun then, and one that is being heard when a call begins is ended and heard after the call |

A `command` is given its file with all silences in it. If your recognizer leaves silences out by
itself, let it keep a second and a half of each: one that hears two turns with less between them can
write the first word of the second turn as the end of the first.

`model` can also be the path of a directory that holds a model in the form that `faster-whisper`
reads. Let its `tokenizer.json` be among the files: without it the package asks Hugging Face for
one at every recording that is heard.

## A recognizer or a pass of your own

Another recognizer can also come as a Python package. A package names its engine in the
entry-point group `jobos.engines`. Once it is installed into the environment that JobOS runs in,
`jobos server engines` lists it, and `"transcribe": {"engine": "NAME"}` in `server.json` has the
server make transcripts with it when it is started again. JobOS loads only the engine that the
settings name: the code of an installed package runs with the server's rights, so it is your
setting that makes it run and not its presence. A package whose entry points cannot be read, as
after an install on a full disk, costs its own engines alone: `jobos server engines` names it and
ends with status 1. Install it anew.

[`examples/jobos-engine-fixed`](../examples/jobos-engine-fixed) is a whole package in two files to
copy from. It recognizes nothing: of each side of a meeting it says the same few words, where the
sound of that side begins. It was installed with uv beside a JobOS on Debian 13 and on macOS 27.2,
before the repair after which a damaged package hides no other one. The interface between JobOS and
an engine may change until JobOS has a first release.

A package can also add a pass: work that the server does with the recordings as they arrive, beside
finding meetings and making transcripts. The package names it in the entry-point group
`jobos.passes`, and `passes` in `server.json` names the passes that run, each with an object of
options of its own, which is empty where it takes none:

```
{"passes": {"minutes": {}}}
```

`jobos server passes` lists the passes that installed packages register and says which of them the
settings name. A pass runs with the server's rights, sees every recording of every job and is given
the owner token, so install one as you would install any program that you give those rights.
[`docs/passes.md`](passes.md) says how a pass is written, and
[`examples/jobos-pass-minutes`](../examples/jobos-pass-minutes) is a whole package to copy from: it
keeps how many minutes were recorded for each job on each day. It was installed with uv beside a
JobOS on Debian 13, before the same repair, and counted the recordings that the server had and
those that arrived afterward. No pass has been tried on macOS or Windows. The interface between
JobOS and a pass may change until JobOS has a first release.
