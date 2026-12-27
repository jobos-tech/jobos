# jobos-capture-pattern

An example of a capture module for JobOS that is a Python package of its own. It records no
screen and no microphone: the picture is ffmpeg's test picture with the time since the start of
its file in the upper left corner, and the sound is a tone on the far side and silence on the
near one. It is there to be copied by whoever wants the recorder to record from a source that
JobOS does not know, and its two files say what each of their parts is for.
[`docs/capture.md`](../../docs/capture.md) describes everything that the recorder asks of a
module. The package also lets you try JobOS on a computer without a desktop. All it needs is
`ffmpeg`.

A capture module is installed into the environment that JobOS is installed in. With uv, from
the directory that holds a clone of JobOS:

    uv tool install --with ./jobos/examples/jobos-capture-pattern ./jobos

Where JobOS was installed from somewhere else, name that in place of the last `./jobos`. uv
keeps beside JobOS what this line names and removes the rest: every package that is to stay
there, such as a speech recognizer, needs a `--with` of its own in the line, and `uv tool list
--show-with` lists what is there. With pip, for the Python that runs JobOS:

    python -m pip install ./jobos/examples/jobos-capture-pattern

Then name the module in `recorder.json` in the configuration directory that `jobos paths`
prints. A file that is not there yet is made with this one line:

    {"capture": "pattern"}

The picture is 1280 pixels wide and 720 high. Another size is two even numbers under the key
of the module's own:

    {"capture": "pattern", "pattern": {"size": "640x360"}}

The test picture never stands still, so its recordings are large: about 40 MB for five minutes,
which is 12 GB a day, and a third of that in the smaller size above.

`jobos client modules` now lists `pattern` with this package and marks it as chosen, and
`jobos client check` says whether the ffmpeg of this computer can make and encode the picture
and the sound. The computer is paired as any other is, with the address and the code that
`jobos server invite` prints, and records from then on:

    jobos client join ADDRESS CODE
    jobos client run

A recording is closed every five minutes on the clock, and when the recorder ends, and reaches
the server shortly after. The page that `jobos server page` opens then shows a bar for this
computer. A click on it shows the test picture as it was at that moment, and the recording plays
from there with the tone. No meeting is listed for a computer that records nothing else, because
the tone never changes.

## On a computer without a desktop

On Linux the recorder needs no login at a screen with this module:

    jobos client autostart on
    loginctl enable-linger

The first line installs a systemd user unit, which starts the recorder now and at your next
login, also one over SSH. The second line has the units of your account start with the computer
and go on after you log out. `jobos client autostart off` ends the recorder and removes its
unit.

## What has been tried

The tests of JobOS record with this module on Linux for a few seconds, in a process that finds
it by its entry point, and have a server on the same computer cut a picture from the recording.
On Debian 13 the line for uv installed it beside JobOS, and it recorded for 32 minutes in a second
copy of JobOS (`jobos --home DIR`), from a shell that had nothing of a desktop's session in its
environment. The server's page showed a bar for it, the test picture of a chosen moment, and the
recording with its tone, and the recorder also ran as the unit that `jobos client autostart on`
installs. The line for pip, the start with the computer, a recording of some hours, and macOS and
Windows have not been tried yet. On Windows the files would lack their last seconds, because [the
recorder cannot end an ffmpeg without a feeder there](../../docs/capture.md#on-windows).

The interface between the recorder and a capture module may change until JobOS has a first
release.
