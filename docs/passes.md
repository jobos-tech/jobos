# Passes

[All pages of the guide](README.md)

A JobOS server does four things with its recordings by itself: it deletes old video, it finds
meetings, it has their transcripts made, and it reads the words that stood on the screens. A pass is
further work of that kind that a Python package adds. The server runs it in a thread of its own,
gives it the recordings as they arrive, and gives it a directory for what it derives from them.

A pass is for whoever wants something else out of the recordings, kept up to date by itself:
a count of the hours, an index for a search of their own. What turns the sound of a meeting or the
picture of a screen into text is an engine and no pass, and what records in another way is a source:
both are under ["Extension points" of ARCHITECTURE.md](../ARCHITECTURE.md#extension-points).

This document says how a package adds a pass, what the pass is given and what it has to do. The
package [`examples/jobos-pass-minutes`](../examples/jobos-pass-minutes) is a whole pass in one
short module, made to be copied, and its README has the commands that install it.

- [Adding a pass](#adding-a-pass)
- [What a pass is given](#what-a-pass-is-given)
- [What a pass has to do](#what-a-pass-has-to-do)
- [What a pass runs as](#what-a-pass-runs-as)
- [What is promised, and what is not](#what-is-promised-and-what-is-not)

## Adding a pass

A package names its pass in the entry-point group `jobos.passes`, in its `pyproject.toml` for
one:

```toml
[project.entry-points."jobos.passes"]
minutes = "jobos_pass_minutes:Minutes"
```

The name on the left is the name of the pass. It is made of lower-case letters, digits and
hyphens, 63 at most, does not begin with a hyphen and is none that Windows keeps for a device,
because a directory gets it. A pass with another name is not used, and neither is a name that
two installed packages register.

The package is installed into the environment that JobOS is installed in. That alone changes
nothing: the server imports nothing of the package until the setting `passes` in `server.json`
names the pass. The setting is an object with a key for each pass that is to run, and the
value is an object of options for that pass:

```json
{"passes": {"minutes": {"every": 300}}}
```

The options are the pass's own. JobOS hands them over and does not look into them. A pass that
needs none is named with an empty object, `{}`.

The server reads the settings and the group once, when it starts, so a pass that was installed
or named since then runs when the server is started again. `jobos server passes` lists the
passes that installed packages register, each with its package and with `chosen` where the
settings name it, and then every name in the settings that no package registers. It loads
none of them. The server's log has a line about a pass that failed or was not found, and none about
one that works. The command also names each package whose entry points cannot be read. The passes of
such a package are missing until it is installed anew.

## What a pass is given

The object on the right of the entry is called with one argument, the context, and returns the
pass. A class that takes the context when it is made is such an object. The context is
everything that JobOS promises a pass.

| | Type | What it is |
|---|---|---|
| `context.name` | `str` | the name of the pass |
| `context.options` | `dict` | the options that the setting holds for the pass; a copy, which it may change |
| `context.log` | `logging.Logger` | a logger for the pass; what it logs from the level `INFO` on is in the server's log |
| `context.directory` | `pathlib.Path` | [a directory for the pass alone](#the-directory) |
| `context.ffmpeg` | `str` or `None` | the path of the ffmpeg that the server uses, `None` while it finds none |
| `context.jobs()` | `list` of `dict` | the jobs, each with its short name `slug`, its `name` and `created_at` |
| `context.clients()` | `list` of objects | [the paired computers](#the-computers) of every job |
| `context.arrived(after, limit=100, job=None)` | `list` of `dict` | [the recordings](#the-recordings) that arrived after a number |
| `context.frame(job, at, clients=None, width=None)` | `bytes` | [the screen](#the-screen-at-a-moment) of a job at a moment |
| `context.request(method, path, body=None)` | `int` and `dict` | [one of the owner's requests](#the-owners-requests), made of the server: the status of its answer and what the answer holds |
| `context.server` | `str` | the address at which the server answers on this computer, such as `http://127.0.0.1:8760` |
| `context.owner_token` | `str` | the owner's token, for a request that `request` cannot make; code that sends it [asks for the proof first](#the-owners-requests) |

Every time is a number of seconds since 1970. The server's log shows the time and the text of
a line and not the logger, so a line of a pass says itself which pass it is from.

### The recordings

Every recording that the server takes gets a number, its arrival, which is larger than all that
it gave before. `arrived(after)` gives the recordings whose arrival is larger than `after`, the
oldest arrival first and `limit` of them at most, of every job or of the one with the short
name `job`. A pass keeps the arrival of the last recording that it has worked through and asks
for what lies above it. With 0 it begins at the first recording that the server has.

Each recording is a `dict`:

| Key | Type | Value |
|---|---|---|
| `arrival` | `int` | its number |
| `job` | `str` | the short name of its job |
| `client` | `str` | the identifier of the computer that recorded it |
| `name` | `str` | the name of its file; `client` and `name` together say which recording it is |
| `track` | `str` | `v` for the picture, `a` for the sound |
| `start` | `int` | when it begins |
| `ended` | `int` or `None` | when it ends, `None` where the computer did not say |
| `bytes` | `int` | the size of its file |
| `sha256` | `str` | the SHA-256 of its file, as 64 hexadecimal digits |
| `received_at` | `float` | when the server took it |
| `pruned_at` | `float` or `None` | when the server deleted its file, `None` for a file that it keeps |
| `path` | `pathlib.Path` or `None` | where its file is, `None` where the server has deleted it |

["What a recording is"](protocol.md#what-a-recording-is) says what the files hold and how far a
recording without an `ended` can reach. A pass reads the files and leaves them as they are.

A file is not to be trusted, because a paired computer decides what bytes it holds. An ffmpeg
that finds out by itself what kind of file it has opens the files and addresses that a playlist
names, so it is given a recording as `-f matroska -protocol_whitelist file -i PATH`.

### What the order of arrival does not tell

An arrival says that a recording is new to the pass. It does not say these things:

- **How often it was delivered.** A computer can deliver a recording a second time, with other
  bytes. Where it does so between two looks of the pass, the pass is given the recording once,
  in its newer form. Where the pass has seen it before, it is given it again, under a new
  arrival. So what a pass derives from a recording belongs under its `client` and `name`, where
  the newer result replaces the older.
- **Whether its file is still there.** Where the server keeps video for a limited time, a
  recording whose file it has deleted comes without a `path`. A deletion gives no new number,
  so nothing tells a pass that the file of a recording it has seen is gone. A file can also go
  between the answer and the moment at which the pass opens it.
- **Whether a person had it deleted.** The owner, or the person at a recorded computer, can have
  a stretch of time deleted. Its recordings are gone then with their numbers, and `arrived` gives
  them to no pass that asks later. A pass that has seen one is not told.
- **Which hours are covered.** A computer that was away delivers what it recorded meanwhile
  when it is back, so a later arrival can be an earlier recording. How far a pass has worked
  through the arrivals and which hours it has covered are two things, and a pass that speaks of
  hours keeps both.
- **How much time there is for it.** The server can end while the pass works. It then waits for
  the passes as long as for the deletion of old video, thirty seconds for all of them together.
  Work that can take longer belongs in a process of its own with a record of what is done, so
  that it goes on from there the next time.

### The computers

`clients()` gives the paired computers of all jobs, also those whose pairing has ended. A
computer that was paired again is there once for each pairing. Each has these attributes:

| Attribute | Type | Value |
|---|---|---|
| `id` | `str` | its identifier, which `client` names in a recording |
| `name` | `str` | its name |
| `system` | `str` | `linux`, `macos` or `windows` |
| `job` | `str` | the short name of the job that it records for |
| `created_at` | `float` | when it was paired |
| `seen_at` | `float` or `None` | when it last reported what it is doing |
| `status` | `dict` or `None` | that report |
| `left_at`, `revoked_at` | `float` or `None` | when it left, and when the owner ended the pairing |
| `ended_at` | `float` or `None` | when the pairing ended, `None` while it is in force |

### The screen at a moment

`frame(job, at)` gives the screen of the job's computer at the moment `at`, a whole number of
seconds, as a JPEG: the first picture that was recorded at or after it, less than five seconds
later, or up to ten where a new recording begins. A `float` is an exact moment, to the thousandth of
a second. The `at` of a place that a search found, as a `float`, gives the picture whose words were
read. `clients`, a list of identifiers, says in which pairings to look, so `[recording["client"]]`
is the computer that made a recording. `width` scales the picture to that many pixels across. Each
call starts ffmpeg and waits for it.

Where there is no picture to give, the call raises an error whose attribute `code` is one of
these words:

| `code` | Why |
|---|---|
| `no_picture` | nothing was recorded at that moment, or its picture has not arrived yet |
| `not_kept` | the server has deleted the video of that time, for its age or at a person's word |
| `several_clients` | more than one computer recorded then, and `clients` has to name one |
| `no_ffmpeg` | the server finds no ffmpeg |
| `timeout` | ffmpeg took longer than half a minute |

### The directory

`directory` is `passes/NAME` in the server's data directory. It is there when the pass is made,
and closed to other accounts where the system has such a mode. JobOS never reads, writes or
deletes anything in it.

So everything that becomes of the files there is the pass's business. When the server deletes
old video, or when a person has a stretch of a job's recordings deleted, what a pass derived
from them stays until the pass removes it, and what it keeps outlives the package when that is
uninstalled. `jobos server delete` says so before it asks.

The arrival that a pass keeps there is a number of the server's records, the file `server.db`
in the data directory. Where a person puts an older copy of that file back, numbers that were
given out since are given out again, and a pass that kept a larger one is never given those
recordings. Put `passes` back from the same copy, or delete the pass's directory and let it
begin again at 0.

### The owner's requests

The server answers some requests for its owner alone: a job's meetings and their transcripts,
its notes, its tasks, when words stood on its screens. With `request` a pass makes them of the
server that it runs in. The call gives the status of the answer and what the answer holds, read as
JSON:

```python
status, answer = context.request("GET", "/v1/owner/jobs/acme/meetings")
```

`answer["meetings"]` has the meetings that are over. With the `id` of one behind the address and a
`/` before it, the answer has the `turns` of its transcript, once every recording of it that has
arrived was heard. Each has its `start` and its `end` in seconds since 1970, by the beginning of the
recording in which it was said, so a moment of a turn is the same one in `context.frame` and in the
recordings. The stretches that could not be made into words are in `missing`, each with its `start`,
its `end` and the `reason`. With `?open=1` the meetings that may still be going on are in the list
as well, marked with `so_far`, and the turns are given as far as there are any, which is up to
`said_until`. The server takes the record of a meeting, a note of the kind `meeting`, once the
meeting is over, and refuses it with `stale` before. A record of the words so far is taken while the
meeting goes on where the note has the `wording` of the meeting's entry with `?open=1`, beside the
meeting's `input`. It is refused with `other_words` where these words are others by then.

A note is the way for a pass to put a result where the owner's commands and the job's agent
find it. What a request takes is a `dict`, which is sent as JSON:

```python
context.request("POST", "/v1/owner/jobs/acme/notes",
                {"kind": "fact", "title": "Hours in March", "text": "212 hours were recorded."})
```

A refusal is an answer too: for a job that does not exist the status is 404, and the answer has
`error`, a stable word, and `message`, a sentence.

The top of [`jobos/server/app.py`](../jobos/server/app.py) lists the requests.
[`notes.py`](../jobos/server/notes.py), [`tasks_api.py`](../jobos/server/tasks_api.py) and
[`text_api.py`](../jobos/server/text_api.py) beside it say what those for notes, for tasks and for
the words on the screens take. No request adds a meeting or a message. A statement of something that
the person promised also puts a line on the list of their tasks ([What you promised in a
meeting](tasks.md#what-you-promised-in-a-meeting)). A pass can store
[the reply to a message](#the-reply-to-a-message), and close a task.

The owner's token goes with every request, and it opens every recording of every job. The server
stops listening before it waits for the passes, and another program can have the port from then
on. So before each request, `request` has what listens there show that it holds the token itself,
as JobOS's own commands do. [Listener and tokens](../ARCHITECTURE.md#listener-and-tokens) says how
it is shown and what that leaves open. A pass can therefore call `request` at any time, also once
`stop` is set.

Where there is no answer, the call raises an error whose attribute `code` is one of these words:

| `code` | Why |
|---|---|
| `no_answer` | nothing answers there, or the answer took longer than half a minute; in that case the server may have done what was asked |
| `no_proof` | what answers there did not show that it holds the token, and was not sent it |

`server` and `owner_token` are for a request that `request` cannot make, such as one for a
picture or a recording, whose answer is not JSON. Code of a pass's own that sends the token has
to see to two things itself:

- **The proof before each request, over the same connection.** Without it the token can go to the
  program that has the port by then. The request for the proof is `GET /v1/owner/proof`, which takes
  no token.
- **No proxy.** `urllib.request` hands a request, with the token in it, to the proxy that the
  environment names. `http.client` goes to the address itself.

### The reply to a message

Each message that somebody else sent in a chat that a computer of the job reads is a
[task](tasks.md). A pass can write the reply to it, and the person finds that on the server's page.
JobOS sends nothing. The person does, or does not.

What the person promised in a meeting is a task as well. Its `source` is `memory`, and in the place
of the `message` it has the identifier of a statement. It is never `new`. A pass can store that it is
`done`. A reply to it is refused with 409 `not_allowed`, because no chat waits for one.

`GET /v1/owner/jobs/acme/tasks?state=new` lists the tasks that nobody has looked at. With `?as=chat`
behind the number of one, the answer has what a reply needs: the message under `tasks`, the talk
around it under `said`, what the notes and the statements of the job have about it under `known`,
and under `style` what the person says about how they write. `seen` stands for the conversation as
it was at that moment, and goes back with the reply:

```python
status, given = context.request("GET", "/v1/owner/jobs/acme/tasks/12?as=chat")
status, answer = context.request("POST", "/v1/owner/jobs/acme/tasks/settle", {
    "writer": "package", "tasks": [12], "outcome": "reply", "seen": given["seen"],
    "text": "No, the returns are counted apart.",
    "rests_on": [{"from": "chat", "quote": "we count the returns apart"}]})
```

`rests_on` names up to eight things from which the reply was made. They are kept with it, and a
deletion of one of them finds the reply by that. Each says under `from` what it is:

| `from` | What else it has |
|---|---|
| `chat` | the `quote`, which is looked for in the conversation of the task |
| `meeting` | the `id` of the meeting and the `quote`, and the time `at` where the words were said more than once |
| `screen` | the time `at` which the words stood there, and the `quote` |
| `note` | the `id` of the note, and the `quote` |
| `statement` | the `id` of the statement, which has a quote of its own |

Where the person's agent drafts replies by itself, the state of a task that it is at work on is
`working`. What a pass stores for such a task goes before what the agent makes of it. `standing` of
a task that is `new` says in a `word` and a `sentence` why the agent has not begun yet, such as
`away` or `limit`. A pass needs neither, and its replies count for none of the agent's looks.

Beside `reply`, a pass can store the `outcome` `missing`, where `text` says what has to be known for
a reply, and `done`. The others are the word of the person.

A reply that does not hold is refused, and nothing of it is kept. A pass meets these refusals in the
course of its work:

| Status and `error` | Why |
|---|---|
| 409 `went_on` | somebody wrote in the conversation or changed a message there after the pass was given it; the answer has what came since, and the `seen` for the next try |
| 409 `closed` | the person has answered or closed the task meanwhile |
| 400 `not_there` | a quote does not stand where the reply says; `number` says which one |

The text of `settle` in [`drafts.py`](../jobos/server/drafts.py) has everything that the request
takes and refuses. `POST /v1/owner/jobs/acme/tasks/12/draft` still takes a `text` alone. Such a
draft names nothing that it rests on, so no deletion finds it by what it repeats.

## What a pass has to do

A pass has one method, `run(stop)`. The server calls it once the pass is made, in a thread of
the pass's own, and expects it to work until `stop` is set. `stop` is the `threading.Event`
that the server itself ends by: a pass looks at it often and waits with `stop.wait(seconds)`,
which comes back at once when the server ends, and never sets it.

```python
class Minutes:
    def __init__(self, context):
        self.context = context
        self.arrival = ...      # what the run before this one kept, or 0

    def run(self, stop):
        while not stop.is_set():
            found = self.context.arrived(self.arrival)
            if found:
                ...             # derive, keep it, and then keep the last arrival
            else:
                stop.wait(60)
```

Nothing tells a pass that a recording has arrived. It asks.

A server can be ended at any moment, also by a power cut. A pass that keeps what it derived
first and the arrival after it, each in a file that is replaced in one step, is given some
recordings a second time after that and misses none. It has to come to the same result when it
works through a recording twice, which it does anyway where a second delivery replaces the
first.

| What happens | What the server does |
|---|---|
| The package cannot be imported, the object cannot be called with the context, or what it returns has no `run` | It says so in one sentence in its log, with the pass, its package and what was wrong, and runs without the pass. |
| `run` raises | It writes the kind of the error and the lines of code that it came through to its log, and not the error's text: that can repeat what was recorded, and no deletion reaches the log. It makes the pass anew and runs it again after five seconds. Each failure that follows in a row doubles that time, up to five minutes. After a run that lasted ten minutes it is five seconds again. |
| `run` returns while the server goes on | The same, with a sentence in place of the error. |
| A pass that ran before cannot be made anew | The same. |
| `run` goes on after `stop` is set | It waits for thirty seconds, for all passes and the deletion of old video together, names the pass in its log and ends without it. `jobos server stop` waits for fifteen, so it says that the server did not end, and the server ends after that. |

None of this ends the server or another pass.

## What a pass runs as

**With the server's rights.** A pass can read and change what the account can that the server
runs under, and it sees every recording of every job, of which nothing keeps it apart. It also
holds the owner's token. With that it can ask of the server whatever the owner can, and it is
the way for a pass to put a result where the owner's commands and tools find it
([The owner's requests](#the-owners-requests)). Install a pass as you would install any program
that you give those rights.

**In the server's own Python.** The listener, which takes the recordings and answers the
page, shares the interpreter with every pass and waits while one computes. Heavy work, such as
a model that reads the screen, belongs in a child process. On Windows a server that was
started at login has no console window, and a program that it starts opens one of its own
unless it is started with `creationflags=subprocess.CREATE_NO_WINDOW`.

**With files for this account alone.** On Linux and macOS the server runs with a umask of 077, and
so does what a pass starts. A pass that writes a file for another account gives it the rights for
that itself.

**On its own account.** The threads and the child processes that a pass starts are its own to
end before `run` returns. A thread that goes on can keep the server's process from ending.

**With the libraries that it brings.** ONNX Runtime, which many recognizers bring, reports to its
maker unless `ORT_DISABLE_TELEMETRY=1` is in the environment when it is loaded. JobOS sets that for
its own recognizers and not for a pass, so a pass that uses the library sets it before it imports
it.

## What is promised, and what is not

- **What this document describes is what a pass can build on**, and it may change until JobOS
  has a first release, as the interface of the engines may. A recording and a computer can
  gain further keys and attributes at any time.
- **The owner's requests change as JobOS needs.** A pass is promised `request`, the address and
  the token. The requests themselves are promised to nobody
  ([what the protocol does not promise](protocol.md#what-is-not-promised)).
- **The rest of JobOS is not promised to a pass at all.** A pass runs inside the server and can
  import everything in `jobos`, and whatever it takes from there can change or go with the
  next version.
