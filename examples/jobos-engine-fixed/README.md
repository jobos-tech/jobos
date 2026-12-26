# jobos-engine-fixed

An example of a speech-recognition engine for JobOS that is a Python package of its own. It
recognizes nothing: of any sound it says that the same few words were said where the sound
begins. It is there to be copied by whoever wants transcripts from a recognizer that JobOS
does not know, and its two files say what each of their parts is for.

An engine is installed into the environment that JobOS is installed in. With uv, from the
directory that holds a clone of JobOS:

    uv tool install --with ./jobos/examples/jobos-engine-fixed ./jobos

Where JobOS was installed from somewhere else, name that in place of the last `./jobos`. uv
keeps beside JobOS what this line names and removes the rest: every package that is to stay
there, such as a speech recognizer, needs a `--with` of its own in the line, and `uv tool list
--show-with` lists what is there. With pip, for the Python that runs JobOS:

    python -m pip install ./jobos/examples/jobos-engine-fixed

`jobos server engines` then lists `fixed-words`. To have transcripts made with it, choose
it in `server.json` in the configuration directory that `jobos paths` prints, and start the
server again:

    {"transcribe": {"engine": "fixed-words"}}

The interface between JobOS and an engine may change until JobOS has a first release.
