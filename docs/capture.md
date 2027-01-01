# Capture modules

[All pages of the guide](README.md)

The recorder is two things. One is the same on every computer: the ring of short segments, its
limits, the two writers that are started again when they stall, the status file, the lock and
the delivery. The other is what a source needs to be seen and heard, and that is a capture
module. JobOS has three, for the screens of Linux, macOS and Windows, and a Python package can
add another.

A capture module is for whoever wants the same ring from another source: a camera, a second
screen behind a capture card, a display server that the three modules do not know, or a made-up
picture on a computer without a desktop. A program that records by itself and only delivers to
a JobOS server needs none. It speaks the protocol of the client, which
[`docs/protocol.md`](protocol.md) describes.

This document says how a package adds a capture module, what the recorder asks of the module and
what it does with the answers. The package
[`examples/jobos-capture-pattern`](../examples/jobos-capture-pattern) is a whole module in one
short file, made to be copied, and its README has the commands that install it.

- [Adding a capture module](#adding-a-capture-module)
- [What the recorder asks](#what-the-recorder-asks)
- [The picture](#the-picture)
- [The sound](#the-sound)
- [The gate](#the-gate)
- [The kind of source](#the-kind-of-source)
- [The check](#the-check)
- [What is left out](#what-is-left-out)
- [Several screens](#several-screens)
- [Programs of the module's own](#programs-of-the-modules-own)
- [On Windows](#on-windows)
- [What is promised](#what-is-promised)

## Adding a capture module

A package names its module in the entry-point group `jobos.capture`, in its `pyproject.toml` for
one:

```toml
[project.entry-points."jobos.capture"]
pattern = "jobos_capture_pattern:Pattern"
```

The name on the left is the word by which the settings choose the module. The object on the right
is a class that derives from `jobos.client.recorder.shared.Capture`. That class is the
interface, and its docstrings say the same as this document.

The package is installed into the environment that JobOS is installed in. That alone changes
nothing: the recorder imports nothing of the package until the setting `capture` in
`recorder.json` names the module. The file is in the configuration directory that `jobos paths`
prints. A person writes it by hand, because `jobos setup` does not ask for a module.

```json
{"capture": "pattern", "pattern": {"size": "640x360"}}
```

| `capture` | What is recorded |
|---|---|
| `auto` | the screen and the sound of this computer, with the module of JobOS for its system; this is what a recorder without the setting does |
| `none` | what the settings name by hand, without a module: the X display `display`, with its access cookie `xauthority` where it needs one, and the PulseAudio sources `far_source` and `near_source` |
| any other word | what the module records that an installed package registers under this word |

The recorder leaves every key that it does not know to the module, so a module's options lie in
the same file, best under one key of its own.

The recorder reads the setting and the group once, when it starts. It does not start with a word
that no package registers, with a module that cannot be loaded or made, or with a class that
lacks something that every module has, and it says which of these it is in one sentence. `jobos
client autostart on` looks for the same before it starts a recorder, but does not make the module,
and starts none where the recorder would refuse the word, the module or the class. A name that two
packages register is used from neither of them, and no package can take the words `auto` and `none`.
`jobos client modules` lists what the setting can name, each with its package, with `chosen` on the
one that the settings name and with the reason where one cannot be used. The command also names each
package whose entry points cannot be read. The modules of such a package are missing until it is
installed anew.

The code of a module runs with the rights of the account that records. It can read, change and
send whatever that account can, and JobOS does not look into it.

## What the recorder asks

The recorder makes one object of the class. It does so once it has made sure that no other
recorder runs for the same ring, so the object may open its source when it is made. An exception
there keeps the recorder from starting, and its text is what the person reads. The recorder's
systemd unit starts it again ten seconds later, because the source may be there by then. It does not
start a recorder again that could not come so far, because no package registers the name, the module
cannot be loaded or its class lacks something. That one stays ended until the next login or the next
`jobos client autostart on`.

### When it asks

The recorder works in passes, five seconds apart, and calls the object from one thread, one
method after the other. `write_status` alone is called from another one, because it can have to wait
for the disk. The next pass can begin meanwhile. One pass asks in this order:

1. `signal`, which asks `login`, then `ready` where nothing else stands against recording, and
   then `screen` where nothing stands against it at all.
2. For the picture, where its writer has to be started: `video_arguments`, `feeder_command`, and
   `set_environment` once for each program that is started. `feeder_exit` comes before them where
   the writer had a feeder and has ended by itself.
3. For the sound, where its writer has to be started: `audio_inputs`, and then the same.
4. `report`, and then `write_status` with what it answered.

A writer has to be started when recording begins, for a new file after each full five minutes of
the clock where it is not in `lasting`, and after it has ended by itself or stalled. It is started
as well where the module asks for that with `renew`, and that of the sound for a file that is
[closed early](#a-file-that-is-closed-early). When the recorder ends, it ends its writers, calls
`close`, and asks for `report` and `write_status` once more, for the status that says that it has
stopped.

The recorder looks four times a second whether a writer has ended by itself, and its next pass comes
at once then. One that ends within five seconds of its start waits for the next pass as it would
have come: programs that cannot run are not to be started without a pause.

A pass waits for every other answer, so none of the other methods may take long. An exception from
any of them ends the recorder.

### The methods

A class that lacks one of the methods without a default is refused before the recorder starts.

| Method | Default | What it answers, and what becomes of it |
|---|---|---|
| `login()` | none | Two truth values: whether somebody is logged in at this computer's screen, and whether that screen is locked. The recorder records with the first and without the second. A source that needs nobody at a screen answers `True, False` |
| `ready()` | `"recording"` | `"recording"`, or the word for what the source still lacks ([The gate](#the-gate)) |
| `screen()` | none | What is recorded, in a few words, for the log and the status. It is never an empty text, which would say that recording is not allowed |
| `signal(desktop_signal)` | [the gate](#the-gate) | The answer of `screen()` while recording is allowed, and an empty text while it is not. The argument is for the module for Linux |
| `video_arguments()` | none | The name of the encoder, for the status, and the arguments of the ffmpeg that writes [the picture](#the-picture), as a list |
| `audio_inputs()` | the samples of a feeder | The arguments of the ffmpeg that writes [the sound](#the-sound), as a list |
| `sound_users()` | `None` | Which programs listen to a microphone at this moment and which play sound, as two sets without JobOS's own programs. By that the recorder knows when a call is over. `None` says that this is not known. It is asked every two seconds while the sound is recorded |
| `changed()` | `False` | Whether something has happened for which the next pass is to come at once, such as a lock of the screen. The recorder asks four times a second between two passes, so the method only looks at what is at hand. Once `signal` has seen to it, the answer is `False` again |
| `is_locked()` | `False` | Whether the screen has been locked by now. A pass that records asks it before each track has its turn, because the computer can have slept since `login` was asked. It asks twice a second while it waits for a program to begin or to close its file, which can take seconds on a busy computer, and at once where a feeder has ended with `shared.LOCKED` or `shared.PAUSED`. The recorder also asks when the wait for a pass is over, because what a pass reads from the disk before `signal` can take as long. At a yes the sound ends at once, and nothing is recorded until the next pass, which comes at once. So whatever else brings that pass (`changed`) is no reason for a yes, and `login` has to say as well that the screen is locked: otherwise nothing is recorded at all |
| `feeder_command(writer)` | none | The command of the program that feeds the ffmpeg of the writer `"video"` or `"audio"`, as a list, or `None` where ffmpeg reads the source itself |
| `feeder_exit(code, writer)` | does nothing | Nothing. `code` is the exit status of the feeder, and `None` where the feeder still ran and only its ffmpeg had ended. The recorder starts both again at once, or not before the moment that the module gives the writer as `next_start_at` |
| `set_environment(env)` | does nothing | Nothing. It may change `env`, the environment of the program that is started next. It holds `PYTHONSAFEPATH=1`, with which a Python looks for modules neither in the current directory nor beside a script that it is given. A module whose feeder needs that takes the variable out |
| `report(segments)` | what the attributes below hold | The part `capture` of the status file, as an object. `segments` lists the files of the picture, oldest first, each with its path, its size and when it was last written. A module that has the microphone of Bluetooth headphones open during calls alone adds `headset` as `True`, and `jobos client status` says it. A module that knows how much the system lets JobOS record adds `allowed`, an object with `microphone` as `"granted"`, `"denied"` or `"unknown"`, and with `screens` as a list of two numbers, how many screens are recorded and how many there are that would be. By it the menu of [the icon](icon.md) names what is missing |
| `write_status(report)` | writes `capture.json` | Nothing. The next object finds there when a picture was last recorded |
| `close()` | does nothing | Nothing. The writers have ended, and what the module started itself ends here |
| `needs(cfg)` | `None` | What the source needs on this computer ([The check](#the-check)). It is a class method |
| `leaves_out(cfg)` | `""` | Whether applications that the person has put on the list of `jobos client leave-out` are left out of the recording ([What is left out](#what-is-left-out)). It is a class method |
| `every_screen(cfg)` | raises `screens.Unknown` | The screens of this computer, where the person can choose between all of them and the main one ([Several screens](#several-screens)). It is a class method |

### The attributes of the class

| Attribute | Default | What it says |
|---|---|---|
| `kind` | `"none"` | the name of the session, which the status has as `session_type` |
| `profile` | `"desktop"` | [the kind of source](#the-kind-of-source) |
| `sentences` | `{}` | what `jobos client status` says for the module's own words ([The gate](#the-gate)) |
| `lasting` | `()` | the writers that go on from one file to the next, `"video"`, `"audio"` or both ([Where a file begins](#where-a-file-begins)) |
| `first_picture_seconds` | `0` | for how long a new feeder can have no picture while another one reads the source ([Where a file begins](#where-a-file-begins)) |
| `audio_maps` | `("[far]", "[near]")` | where [the two sides of the sound](#the-sound) are in what `audio_inputs` names |

`profile` and `sentences` are read from the class and not from the object, because the recorder
checks their form before it starts.

### What a module has

`__init__(cfg, writers, die_with_parent)` of the base class gives the object its attributes. A
module that has an `__init__` of its own calls it first.

| | What it is |
|---|---|
| `self.cfg` | the settings that the recorder works with: its defaults with the keys of `recorder.json` over them, among them those that follow |
| `fps`, `gop_seconds` | how many pictures a second are wanted, and how many seconds may lie between two key frames |
| `video_preset`, `video_crf` | the effort and the quality for the encoder x264 |
| `ffmpeg` | the path of the ffmpeg that the recorder found |
| `python` | the Python that runs JobOS, for a feeder that is a Python program |
| `state_dir` | a directory for small files, which outlives the recorder |
| `self.video`, `self.audio` | the two writers. `stop()` ends the programs of one, `alive()` says whether they run, `started_at` is when they were started, and `next_start_at` is the moment before which they are not started again, both in seconds since 1970. Where the module sets `renew` to `True`, the writer gets new programs and a new file in its next turn, which is in the same pass where `signal` sets it. The new programs are started first, so less is missing between the two files than after `stop()` |
| `self.error` | a sentence about something that is wrong and does not keep the source from being recorded, which `jobos client status` says as well; an empty text where nothing is |

`stop` also takes a text, as in `self.video.stop("another camera")`. The recorder's log gives it at
the next start of the writer as the reason why the programs before had ended. A `signal` that ends
both writers does it with `self.video.stop(others=[self.audio])`, which ends them in the same time.
One after the other, the sound would go on for as long as ffmpeg takes to close the film, which can
be seconds on a busy disk.

`die_with_parent` is for [programs of the module's own](#programs-of-the-modules-own).

## The picture

An ffmpeg writes the picture. The recorder starts the program and puts the place of the file
behind the arguments that `video_arguments` answers with. In between lie the input and the
encoder, and they are the module's. What they have to come to is one stream of H.264 with the
color format `yuv420p`, because the server hands the pictures to a browser as they were recorded,
and a key frame every `gop_seconds`, because a picture of a moment and the playing are found from
one, and the server reads the words on the screen from key frames alone.

ffmpeg's own messages are kept nowhere, so arguments are best tried in a terminal first. A file
can stay without content for some seconds after the start, while ffmpeg studies its input and the
encoder looks ahead. Nothing is lost by that.

There are two ways to bring the picture.

**ffmpeg reads the source itself.** `feeder_command("video")` answers `None`, and the arguments
begin with the source. A source that is made and not recorded needs `-re` in front of it, which
holds it to the speed of the clock.

**A feeder writes to ffmpeg's input.** Where ffmpeg cannot read the source, `feeder_command`
names a program that can. Its standard output is the input of ffmpeg, which the arguments name as
`-i -`. What it writes to its standard error is in the recorder's log. The recorder starts it
just before its ffmpeg, ends the two together and starts both again when one of them has ended.
Where the system does not start one of them, as while an update replaces ffmpeg, the recorder tries
both again after `idle_retry_seconds`, and then after twice as long each time, five minutes at the
most. What the feeder writes has one of two forms:

- **Raw pictures**, one after the other, with nothing between them. The arguments say what one
  is: `-f rawvideo -pix_fmt nv12 -video_size 1280x720`. ffmpeg counts bytes, so every picture
  has to be whole. It takes the colors for BT.601 where it is not told otherwise. Where the
  feeder codes them by BT.709 in limited range, as those of JobOS do on every system but X11, the
  arguments have `shared.COLORS` in front of `-i` and once more behind it. The colors are then
  taken as they are, and the film says how they are coded, so that a player does not guess.

  A feeder can also hand over the red, the green and the blue of a screen as they are, for example
  with `-pix_fmt bgr0`. JobOS's own does so on X11: most pictures of a screen equal the one before
  and go no further than the feeder, and nothing is converted for them then. `shared.SCREEN_COLORS`
  stand in front of `-i` in that case, and behind it
  `-vf scale=out_color_matrix=bt709:out_range=tv,format=yuv420p` and `shared.COLORS`.

  With `-use_wallclock_as_timestamps 1` a picture gets the time at which it
  arrives, and then the feeder need not keep a rate. It writes the last picture again after a
  second in which nothing has changed: no picture means no key frame, and a file that does not
  grow for `stall_seconds` counts as a writer that hangs.
  A feeder that has an ffmpeg of its own write the raw pictures gives that one `-threads 1` behind
  its input. With several threads, which is what ffmpeg takes by itself, it gives a picture out
  only when it gets the next one. From a source that has pictures only when something changes, the
  last change would not arrive before the next one.

  An encoder can hang, and the feeder then waits in the middle of a picture. After the driver of a
  graphics chip of NVIDIA had been started anew on Windows 11, ffmpeg went on running and took
  nothing any more, and the recorder ended it only when the file had not grown for `stall_seconds`.
  So the feeder of JobOS's module for Windows ends by itself once a picture has waited for 20
  seconds. The recorder starts both programs again in its next pass.
- **Pictures that are encoded already**, as a bare stream of H.264:
  `-f h264 -framerate 10 -i - -c copy`. The stream holds no times, and ffmpeg counts the pictures
  instead, so the feeder writes exactly as many a second as the arguments say. It has no
  B-frames, with which ffmpeg cannot count so and ends. It begins with a key frame, and the
  others are where the feeder makes them.

This is a whole module of the first form, whose feeder is the module's file itself:

```python
"""Records a picture that gets slowly brighter, and silence."""

import sys
import time

from jobos.client.recorder import shared

WIDTH, HEIGHT = 640, 360


class Gray(shared.Capture):
    kind = profile = "gray"
    audio_maps = ("0:a", "1:a")

    def login(self):
        return True, False

    def screen(self):
        return f"gray {WIDTH}x{HEIGHT}"

    def feeder_command(self, writer):
        return [self.cfg["python"], "-m", __name__] if writer == "video" else None

    def video_arguments(self):
        return "libx264", [
            "-f", "rawvideo", "-pix_fmt", "gray", "-video_size", f"{WIDTH}x{HEIGHT}",
            "-use_wallclock_as_timestamps", "1", "-i", "-", "-fps_mode", "passthrough",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-force_key_frames", f"expr:gte(t,n_forced*{self.cfg['gop_seconds']})"]

    def audio_inputs(self):
        silence = ["-re", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono"]
        return silence + silence


def feed(out):
    shade = 0
    while True:
        try:
            out.write(bytes([shade % 256]) * (WIDTH * HEIGHT))
            out.flush()
        except OSError:
            return              # nobody reads any more
        shade += 1
        time.sleep(0.1)


if __name__ == "__main__":
    feed(sys.stdout.buffer)
```

### Where a file begins

A file is named by the second in which it begins, and that is what every later question about a
moment is answered from. A film begins with its first picture. So ffmpeg names it, in the moment in
which it opens it, and it opens it when that picture has come and the encoder is ready, however long
the feeder needed for it. An encoder that is slow to open makes the name late by that time. The
recorder puts the words for that behind the arguments of the module. One of them is `-fps_mode vfr`,
or `-vsync vfr` for an ffmpeg before 5.1: without it ffmpeg would repeat pictures up to a fixed
rate. A module that says one of the two itself keeps its own.

In the first pass after each full five minutes of the clock the recorder starts a new writer, with
a feeder of its own, and ends the one before it once the new one has begun its file. So two
programs read the source for a moment. The first picture of the new file has to be a key frame, and
what passes before it comes is in the old file alone. The old film goes on for that until nine
seconds after the full five minutes, because the server looks for none of its pictures later than
ten seconds after them. The sound goes on for three seconds, and so does the film where other
programs were asked for: what the person has just asked to leave out is not recorded for longer. A
feeder that needs more time than that costs the rest of it at every change of files.

The recorder can have no turn at that moment, where all processors are at work. So the environment
of such a feeder has in `JOBOS_FILM_ENDS` the moment of the clock at which its film is over at the
latest, in seconds since the epoch. JobOS's own feeders end by themselves then (`shared.film_ends`).
A module need not see to it.

Where the new feeder or its ffmpeg ends before the first picture, the module is told
(`feeder_exit`), and both are started again in the next pass, whatever `next_start_at` says, while
the old film goes on.

A source that only one program can read, or that takes longer to open than can be missed, names
its writer in `lasting`: `("video",)`, `("audio",)` or both. JobOS's module for macOS names both,
because macOS takes longer to begin a stream than to end the one before it. The one for Linux names
the sound, for which an ffmpeg has to connect to two devices of the sound server first, and on
Wayland the picture as well. The one for Windows names the sound.

Such a writer is started once, with its feeder if it has one, and ffmpeg cuts the files itself. It
can cut the picture only at a key frame: a file begins with the first one after the full five
minutes. So a key frame comes every `gop_seconds` here too, whoever encodes. Two of them are at
least one second apart, because two files that begin in one second would have one name. The sound is
cut right after the full five minutes, between two packets: each packet is in one of the two files,
and none is missing.

A film is closed before its five minutes are over where somebody waits for it: the first one of a
computer that is being set up, and the one that is being recorded when an agent is asked about the
last minutes, or looks for words and finds none. It has twenty seconds at the least, the file of the
sound is closed with it, and it happens once a minute at the most. A writer that lasts gets new
programs for its next file then, which are started beside the old ones. Where a new feeder can have
no picture for longer than three seconds, the module says for how long by `first_picture_seconds`,
and the old programs go on with the film until then. The module for Linux says 65 on Wayland: a
second reader of a share gets its first picture when the screen changes, and a desktop at rest
changes with the minute of its clock.

Where such a writer has no feeder, `lasting` means that one ffmpeg reads the source itself from the
first file to the last. What the module named in `video_arguments` or `audio_inputs` then holds
until the writer is started again, and no change of files asks for it anew. A module whose source
can become another one, such as the default device of a sound server, looks for that in `signal` and
sets `renew` of the writer. Where the source tells of that by itself, `changed` has the next pass
come at once. The module for Linux sets `renew` only where the sound server cannot move the streams
of the running ffmpeg to the new device. As a rule it can, and the file goes on. Where the input of
one side of the sound has ended and the other goes on, ffmpeg writes on without it. The recorder
sees that when the next file begins, by ten seconds in which one side got nothing, and gives the
writer new programs then.

ffmpeg names a file by the second in which it opens it, and it opens the first file of a writer only
when it has studied the input. ffmpeg 7.1 reads four seconds of raw samples for that, and the first
file would be named four seconds after its content began. So a raw input of a writer that lasts has
`-analyzeduration 0 -probesize 32` in front of it, which `shared.UNSTUDIED` holds: its other
arguments say all there is to know of it. The base class's `audio_inputs` puts the words there where
`audio` is named, and a module with raw inputs of its own puts them in front of each. JobOS's module
for Linux gives `-fpsprobesize 0 -analyzeduration 100000` instead where its feeder writes encoded
H.264, as it does on Wayland without the extension of GNOME. ffmpeg then opens the first file when
the first content has come. On macOS that was about a quarter of a second after the start of the
feeder, and by so much the content of a first file can begin before the second in its name.

A later file of the picture can begin a second before the one in its name. On macOS ffmpeg opened
such a file when the picture after its first one had come, and while the screen stands still a
feeder writes one picture a second. Nothing is missing by that: the file before ends with a
picture of the same still screen.

One case is left for the sound. Where ffmpeg opens the first file in the twentieth of a second
after a full five minutes, it has not made its cut there yet. The file that it then begins has the
same second in its name and replaces the first one, and what that held, less than a tenth of a
second of the sound, is in no file. About one start in six thousand falls into that moment.

### A file that is closed early

The recorder closes the file of the sound before its five minutes are over in three cases. The file
of the picture goes on. The first case needs the module's answer to `sound_users`. The recorder
hears the two others in the file, by the packets of the stream `far` that ffmpeg has written there,
so they hold for every module, and none has to do anything for them.

- A call is over, which the recorder tells by the programs that use the sound. So the last words are
  sent at once, whoever said them.
- The others in a call have fallen silent: at most three of the last 45 seconds were loud, and at
  least 15 of the 300 before them. So their last words are sent soon. The file is closed once more a
  minute later where it has stayed quiet.
- Silence takes too many bytes. Opus spends 3 bytes on a packet of digital silence, but 42 or 45
  once the encoder has had speech, noise or most chimes, and the encoder of a writer that lasts
  keeps that state. The server finds meetings by the bytes of the far side. So the sound gets a new
  encoder after 45 seconds of such a silence. Where that does not help, as with a device whose
  silence is constant and not quite zero, the next one is tried after an hour.

For the module each is one more start of the sound's writer, at a moment that it does not know:

- A writer that is not in `lasting` gets its next file as it does after each full five minutes.
- One that is in `lasting` and has a feeder keeps it. The recorder ends the ffmpeg and starts
  another one, which reads on in the same pipe. What the feeder writes meanwhile waits in the pipe.
  In twenty such closes on Debian 13 the next file was there after half a second and nothing was
  missing. In twelve on macOS 27.2, 0.09 to 0.13 seconds of the sound were in neither file. A write
  of the feeder can have to wait, as on a busy computer, and that is no reason for a feeder to end.
  Where the screen has been locked or the recording paused by the time the present ffmpeg has ended,
  no other one is started.
- On Windows an ffmpeg is ended by the end of its feeder. There both are started anew, and where
  ffmpeg reads the source itself, that one is. The new programs are started before the old ones end,
  so the source has to bear two readers for a moment.

A module whose far side is never silent, or has been digital silence from its beginning on, keeps
its files until the five minutes are over.

### The size

The size of the picture does not change within a file. With raw pictures it is in the arguments,
and pictures of another size would be cut apart in the wrong places. With encoded ones it is in
the head of the file. So a feeder ends when its source gets another size. The recorder then
starts both programs again on a new file and asks for `video_arguments` anew.

### A computer that slept or was busy

A feeder ends where the computer has slept for more than five seconds, and where its clock was set
by more than that, back or forward: its file would go on under the time at which it began. The
recorder then begins new files. Where ffmpeg reads a device itself, nothing ends it, and the module
has to. The module for Linux looks at two clocks in `changed` and ends both writers in the next
pass. Until then a filter in ffmpeg keeps the sound that comes after the sleep out of the file from
before it.

A feeder that only had no turn goes on, as where all processors are at work for a while ([When a
part is missing](privacy.md#when-a-part-is-missing) says what that costs on each system).
`shared.interleave` and `shared.feed_screen` tell the two apart by two clocks. `clock` goes on while
the computer sleeps, and `running` stands still then. For that time the film stands still, and the
sound has silence, because a device does not keep everything until it is read and need not say what
is missing. A side of the sound whose `read` knows when each part was heard says `dated`, as the one
for Windows does. It puts silence only where something is missing, and the rest is written. The next
picture has the time at which it is written. Where the time for a new file came meanwhile, the
feeder of the picture ends, because its film is over. That of the sound goes on and writes nothing
for that time: ffmpeg would put all of it at the beginning of the new file and move everything
behind it. A feeder that stood still for more than a minute ends in any case. Their third clock,
`wall`, is the one that somebody can set. It counts as set by what it has gone ahead of `clock` or
fallen behind it since the last round.

A pause ends both writers as soon as the recorder finds it, for which it looks four times a second
between two passes. The command and the menu make a file for it, and on a disk that another program
keeps busy the system can let them wait for seconds until that is there. This was measured in a
virtual machine with Debian 13 and Xfce, whose disk took 100 writes and 80 MB a second, beside a
program that wrote all the time. In half of twenty pauses nothing was recorded any more 2 seconds
after `jobos client pause`, in fourteen 3 seconds after it, and in all of them 12 seconds after it.
Counted from the moment at which the file was there, it was one second in nineteen of them and 4 in
all. These figures are no promise.

### A computer that loses its power

What is recorded is written to the disk every five seconds, and each file once more before it is
sent. A loss of power takes what came after that, and what the encoder still held back. x264 holds
back up to 13 pictures, and of a screen that stands still it gets one a second.

This was measured in virtual machines that recorded with x264. Each was started again from its disk
as a loss of power at some moment would have left it. On Debian 13 with Xfce, at 62 moments, the
sound ended up to 7 seconds before the loss. The film ended up to 8 seconds before it where
something moved on the screen all the time, up to 17 with a running clock, and up to 21 where the
screen stood still. On Windows 11, at 9 moments and with a running clock, the sound ended up to 4
seconds before the loss and the film up to 6. Nothing that the server had confirmed was lost, and
after the next login JobOS recorded again by itself.

These figures are no promise. A slow disk that another program keeps busy can take much longer to
have the recording. On one that takes 10 MB a second no more of the film reached it from the moment
at which the other program began to write until the end of the measurement, a minute and a half
later. Wayland, macOS and the encoder of a graphics chip were not tried.

### A stream that several programs read

The recorder ends a feeder by SIGTERM and kills what still runs after five seconds. Where the source
is a PipeWire stream, as the picture of a desktop on Wayland is, the program that reads it has to
stop in order and give back what it holds. A film that is closed early has a second reader beside
the first, and each one that is killed takes a buffer from the desktop for as long as another reads,
until none is left and no picture comes any more. `gst-launch-1.0` stops in order on SIGINT alone,
and only while its output is still read. The feeders of JobOS's module for Linux do it in
`linux.interrupt` and `linux.see_it_end`.

## The sound

Another ffmpeg writes the sound. It takes two sides and encodes each as a stream of its own with
one channel: `far` is what the source plays, and `near` is the microphone. A conversation is
found by the far side alone, and a transcript tells by the side who spoke.

`audio_inputs` answers with the inputs, and `audio_maps` says where the far and the near side are
in them, in the words of ffmpeg's `-map`. The defaults of both are for a feeder: its program
writes raw samples to its standard output, 48000 a second for each side, 16 bits each in the byte
order `s16le`, far on the left and near on the right channel. It writes as many as time has
passed, and silence where a side has none.

Where ffmpeg can read the sound itself, `feeder_command("audio")` answers `None`,
`audio_inputs` names an input for each side, and `audio_maps` is `("0:a", "1:a")`. Both inputs
keep to one clock. Two devices do with `-use_wallclock_as_timestamps 1` in front of each,
`-copyts` before both and `-avoid_negative_ts make_zero` behind them. Without `-copyts` ffmpeg sets
each input to zero at its own first sample. Where one gives that later than the other, its side then
lies before its time in the files, and the other side is read only now and then.

Both sides are always there. A side that the source does not have is silent. Where the other side is
there, its silence is made of that one, with the filter `volume=0`, and so keeps to the same clock.
Where neither is there, ffmpeg makes the silence:

    -re -f lavfi -i anullsrc=r=48000:cl=mono

An input can also be what [a program of the module's own](#programs-of-the-modules-own) writes,
such as a pipe with a name.

## The gate

`signal` decides in every pass whether recording is allowed, and there is one answer for the picture
and the sound together. While the directory of the ring is not there, as on a volume that is not
attached, the recorder waits for it and asks no module, and the word in the status is `ring_away`.
The method of the base class goes through what can stand against it and keeps the first that does as
`self.gate`:

1. the computer is not paired with a server;
2. `login` says that nobody is logged in at the screen;
3. the person has paused the recording;
4. `login` says that the screen is locked;
5. `ready` answers with another word than `recording`.

Where one does, it ends both writers. A module says what it knows in `login` and `ready` and
leaves the rest to this method. One that has a `signal` of its own need not look at the pairing
or the pause. That nothing is recorded without the one and during the other is what JobOS
promises to the person, and it keeps both itself, whatever `signal` answers: the recorder looks
at them after each answer, and ends both writers where one of them stands against recording. If
the answer had allowed it, the word in the status is then `unbound` or `paused`. It does the same
while the disk of the ring has less free than the setting `min_free_bytes` says, and the word is
then `disk_full`.

With `capture` at `none` there is no module to keep a word. The recorder then writes the part
`capture` of its status itself, with `gate` alone: `ring_away` while it waits for its ring,
`disk_full` while it waits for room on the disk, `recording` while it has a signal, and `no_session`
while it has none. It has none while the display does not answer, and also while the recording is
paused or the computer is not paired.

JobOS knows these words, and `jobos client status` has a sentence for each:

| Word | What it means |
|---|---|
| `recording` | recording is allowed |
| `unbound` | the computer is not paired |
| `no_session` | nobody is logged in at the screen |
| `paused` | the person has paused the recording |
| `locked` | the screen is locked |
| `dark` | the screen is off |
| `consent_needed` | the desktop has not been allowed to share the screen yet, or does not answer: `portal` is `error` then, and `error` has the words of D-Bus |
| `opening` | the share of the screen is being opened |
| `share_ended` | the desktop has just ended the share |

The last four are words of the built-in modules. Their sentences speak of a screen and a desktop,
and so does that of `recording`, which says that the recorder is recording the screen and the sound,
whatever the module records. The sentence of `consent_needed` tells the person to run `jobos client
allow`, which asks for nothing that another module needs, and says so. A module that waits for
something else has a word of its own for it, and a whole sentence for the word in `sentences`:

```python
sentences = {
    "no_signal": "The recorder runs. The camera gives no picture, so nothing is recorded.",
}
```

The recorder writes the sentences into its status file, and `jobos client status` says them from
there. A word without a sentence is said as `The recorder runs and records nothing (no_signal).`
A sentence for a word that JobOS knows is not used. The status reaches the server with every report
of the computer. For a word that JobOS knows, and for `ring_away` and `disk_full`, the server's page
has a sentence of its own. For another one the view Computers says the module's sentence too, or
`It records nothing (no_signal).` where there is none, and behind the computer's name on the bars of
the last hours the page has the word itself. An agent that asks for the computers of its job is
given the word as it is.

## The kind of source

`profile` says what kind of source a recording comes from, in one word of 1 to 32 lower-case
letters, digits and hyphens. The base class says `desktop`: a person's screen, as the three
built-in modules record one. The recorder writes the word into its status file, whatever the
settings hold under `profile`, and the client reports it to the server with the rest of the
status. Nothing in JobOS acts on it so far.

## The check

`jobos client check` looks for ffmpeg and then asks the module what else it needs on this
computer. `needs` is a method of the class, so no recorder runs for it, and `cfg` holds the
settings that a recorder would have. It answers with a list. Each entry is a name, whether the
thing is there, and where it is or what to do about it:

```python
@classmethod
def needs(cls, cfg):
    there = os.path.exists("/dev/video0")
    return [("a camera", there, "/dev/video0" if there else "connect one to this computer")]
```

A module without the method is named in the command's answer with the remark that JobOS cannot
check what it needs. An exception from the method is said as a need that is not met. `jobos setup`
shows the same lines for what is missing and for what could not be checked, and the same last
sentence.

## What is left out

A person can have applications left out of the recording, and `jobos client leave-out` and `jobos
setup` tell them what that means here. What they are told goes by the module's answer to
`leaves_out`, which like `needs` is a method of the class:

- `""`: nothing is left out. That is the answer of the base class, and a person is told that a
  password manager is recorded like everything else.
- `"plain"`: a plain picture stands in the place of every one in which a window of such an
  application can be seen. The sound goes on.
- `"cut"`: the system takes such an application out of the picture, and its sound out of the sound.
- `"apps"`: the same, and the private windows of browsers are recorded.

With `"plain"` and `"cut"` a person is also told that the private windows of the browsers that JobOS
knows on this system are left out ([Private windows of
browsers](leave-out.md#private-windows-of-browsers)).

The answer is a promise to the person, so a module gives one of the last three only where it keeps
it on the desktop of this moment. Of the built-in modules, the one for macOS answers `"cut"`, the
one for Windows `"plain"`, and the one for Linux `"plain"` on X11 and on a GNOME that runs [JobOS's
extension](leave-out.md#gnome-with-wayland), and `""` on every other desktop on Wayland. Where the
helper application of a Mac is older than JobOS, the answer is `"apps"` if it does not know private
windows. If it does not know the list, the module has an answer of its own for that, `"older"`.

The programs of the built-in modules that leave something out also note which window is in front, by
the same looks ([What is left out, and what is noted
besides](privacy.md#what-is-left-out-and-what-is-noted-besides)). With a module of a package nothing
is noted.

## Several screens

With `jobos client screens` a person has all screens of the computer recorded or the main one alone.
Whether there is something to choose goes by the module's answer to `every_screen`, which like
`needs` is a method of the class. The base class raises `screens.Unknown`, an exception whose text
the command prints: that JobOS does not tell the screens of this computer apart. A module with a
source of its own needs no more than that, or raises it with a sentence that says what it records.

A module that goes by the choice answers with a list. What it needs for that is in
`jobos.client.recorder.screens`:

| | What it is |
|---|---|
| `Screen(box, size, main)` | one screen: its place on the desktop as left, top, width and height, the width and the height in which it is recorded, and whether it is the main one |
| `chosen(cfg)` | `"all"` or `"main"`. The recorder sees to it in each pass that `self.cfg` has the word that the settings file has then. A module asks in `ready` or in `signal`, and ends the writer of the picture with `self.video.stop()` where the answer is another one than before |
| `recorded(there, wanted)` | those of the screens `there` that are recorded with that word |
| `arrange(screens, most)` | the size of the one picture that holds them, `most` at the most, and the place of each in it. What they leave free is to be black |
| `told(there, wanted)` | what the module adds to its `report`, so that `jobos client status` says which screens are recorded. It is empty for a single one |

Where the system gives no answer, `every_screen` raises `OSError` with a sentence without its full
stop. Of the built-in modules those for macOS, for Windows and for Linux with X11 go by the choice.
On a GNOME that runs JobOS's extension the module for Linux has the desktop's dialog offer several
screens unless the choice is the main one.
The one for macOS raises `screens.Unknown` where the helper application is older and records the
main screen alone. On X11 the screens lie in the picture as the desktop has them.

## Programs of the module's own

A module can start programs itself and name what they write as an input: a side of the sound, or
a source that has to stay open from one file to the next. They are the module's to look after.
It ends them in `close`.

A recorder that is killed calls no `close`. On Linux the module starts its programs with
`subprocess.Popen(command, preexec_fn=die_with_parent)`, and the system ends them with the
recorder, however that ends. On macOS the function does nothing, and Windows takes no
`preexec_fn`. A program there has to find out by itself that the recorder is gone, for one from
the end of a pipe that it reads.

## On Windows

Four things are the work of the module for Windows and not of the recorder, so a module that
derives from the base class alone does without them:

- **Being asked to stop.** `jobos client stop` finds no recorder there, and `jobos client
  autostart off` leaves it running. Ctrl-C in its terminal ends it.
- **Ending with the recorder.** The programs of a recorder that is killed go on.
- **The end of the session.** The recorder is not told that the person signs out or that the
  computer shuts down, and its last files stay without their end.
- **Giving way.** The recorder and its programs run at the normal priority, as they do on Linux
  and macOS. The module for Windows has the programs that read the screen and encode its picture
  run below it for four seconds of every five, so that the person's own programs come first. They
  have the normal priority in the fifth, because Windows gives a program below it no turn at all
  while others take every processor. Where a module lowers the priority of the recorder, the feeder
  and the ffmpeg of the sound are started at the normal one all the same, because a sound device
  keeps only the last seconds for a program that has no turn.

Windows also has no signal by which the recorder could ask an ffmpeg to end. It ends the feeder,
and ffmpeg completes the file because its input is over. An ffmpeg that reads the source itself
is killed after five seconds: its file lacks its last seconds, its length and its index. So a
feeder is the better way there. How the built-in module does the four things is in
`jobos/client/recorder/windows.py`.

All of this is said from how the recorder is written. The example module has recorded on Linux, in
the tests of JobOS and for half an hour beside an installed JobOS on Debian 13. No module of a
package has been tried on Windows or macOS yet.

## What is promised

The interface is the class `jobos.client.recorder.shared.Capture` with the methods, the
attributes and the settings that this document names, and what it names of
`jobos.client.recorder.screens`. It may change until JobOS has a first release, as the
interfaces of the other packages that can be added to JobOS may. Everything else in
`jobos.client.recorder`, the feeders of the built-in modules among it, is JobOS's own and
changes without notice.

What a module cannot change is what is recorded into: two writers, one for the picture and one
for the sound, H.264 and Opus, and files that end at each full five minutes of the clock, those of
the sound also where the far side [has fallen silent](#a-file-that-is-closed-early).
