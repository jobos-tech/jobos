# jobos-text-engine-fixed

An example of an engine for JobOS that reads the words on a recorded screen and is a Python
package of its own. It recognizes nothing: it gives the same four lines for every picture. That
is what makes it an example and nothing to use: with it, JobOS keeps words that stood on no
screen. It is there to be copied by whoever wants the words read by a recognizer that JobOS does
not know, and its two files say what each of their parts is for.

Before an engine reads the pictures of a recording, JobOS has it read one with known words, and does
not use an engine that gives none of them back. The four lines are those of that picture.

Try it with a second copy of JobOS that has directories of its own, with `--home DIR` behind the
`jobos` of each command, and not with the one that keeps your recordings. A picture that was read is
not read again with another engine: the four lines would stay in the place of the words that stood
on your screens.

An engine is installed into the environment that JobOS is installed in. With uv, from the
directory that holds a clone of JobOS:

    uv tool install --with ./jobos/examples/jobos-text-engine-fixed ./jobos

Where JobOS was installed from somewhere else, name that in place of the last `./jobos`. uv
keeps beside JobOS what this line names and removes the rest: every package that is to stay
there, such as a speech recognizer, needs a `--with` of its own in the line, and `uv tool list
--show-with` lists what is there. With pip, for the Python that runs JobOS:

    python -m pip install ./jobos/examples/jobos-text-engine-fixed

To have the pictures read with it, choose it in `server.json` in the configuration directory
that `jobos paths` prints, and start the server again:

    {"screen_text": {"engine": "fixed-lines"}}

The interface between JobOS and an engine may change until JobOS has a first release.
