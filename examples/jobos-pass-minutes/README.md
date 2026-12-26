# jobos-pass-minutes

An example of a pass for JobOS that is a Python package of its own. A pass is work that the
JobOS server does with the recordings as they arrive. This one keeps how many minutes of
picture were recorded for each job on each day, in UTC, summed over the computers of the job.
It is there to be copied by whoever wants something else derived from the recordings, and its
two files say what each of their parts is for. [`docs/passes.md`](../../docs/passes.md)
describes everything that a pass is given and what is expected of it.

A pass is installed into the environment that JobOS is installed in. With uv, from the
directory that holds a clone of JobOS:

    uv tool install --with ./jobos/examples/jobos-pass-minutes ./jobos

Where JobOS was installed from somewhere else, name that in place of the last `./jobos`. uv
keeps beside JobOS what this line names and removes the rest: every package that is to stay
there, such as a speech recognizer, needs a `--with` of its own in the line, and `uv tool list
--show-with` lists what is there. With pip, for the Python that runs JobOS:

    python -m pip install ./jobos/examples/jobos-pass-minutes

Then name the pass in `server.json` in the configuration directory that `jobos paths` prints,
beside what the file holds already, and start the server again:

    {"passes": {"minutes": {}}}

`jobos server passes` lists `minutes` as `chosen`. What the pass counted is in the file
`passes/minutes/minutes.json` in the data directory that `jobos paths` prints. The first look
takes in every recording that the server has, and from then on the pass looks once a minute;
`{"minutes": {"every": 300}}` has it look every five minutes. For one day of a job the file
holds this:

    {
     "acme": {
      "2026-03-14": {
       "minutes": 9.0,
       "recordings": {
        "c_0123456789ab/v-20260314T101500.mkv": 240,
        "c_0123456789ab/v-20260314T102000.mkv": 300
       }
      }
     }
    }

Each recording stands there with its seconds, by its computer and its name. An hour that two
computers of a job recorded side by side counts as 120 minutes. A recording whose computer did
not say when it ended counts to the end of its five minutes on the clock. To have everything
counted anew, end the server, delete the directory `passes/minutes` and start the server.

The interface between JobOS and a pass may change until JobOS has a first release.
