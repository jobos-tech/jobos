# Notes: what is known about a job

[All pages of the guide](README.md)

This page is for whoever wants something about a job to be known the next time, to a person or to
the job's agent. After it you can write down what the job is about, add facts and documents, and
find, read and remove what the agent has written.

The server keeps notes for each job: what the job is about, what came of a meeting, what
happened on a day, and whatever else is worth knowing the next time. You write notes with the
commands below, and the job's agent reads and writes them through the server
([Giving a Hermes agent the recordings](agents.md#giving-a-hermes-agent-the-recordings)), so that a chat
does not start from nothing.

A note has a kind, a title and a text of up to 30,000 characters:

| Kind | What it is | A job has |
|---|---|---|
| `brief` | what the job is about, in your own words | one |
| `meeting` | the record of one meeting, written by the agent | one for each meeting |
| `day` | the record of one day, written by the agent | one for each day |
| `fact` | something that holds for the job: who is who, how something is done | any number |
| `document` | a text you add | any number |
| `preparation` | what the agent drafted for a meeting to come, with the places that it quotes | one for each meeting that was [prepared](calendar.md#preparing-a-meeting) |

```
jobos server brief acme brief.txt
```

sets the brief to the text of a file, or of the standard input for `-`, and `jobos server brief
acme` prints it. Setting it again replaces it. Every chat of an agent that was given the job
starts with the brief. Of a brief longer than 2,000 characters it starts with the first 2,000,
and the agent reads the rest when it asks.

```
jobos server note add acme --kind document handbook.txt
jobos server note add acme --kind fact --title "Builds" builds.txt
```

add a document and a fact and print the identifier of each new note. Without `--title` a
document is titled by the name of its file and a fact by the first line of its text. Without a
file the text is read from the standard input, and a document then needs its `--title`. A file
and the standard input are read as UTF-8, and text in another encoding is refused. On Windows
give the text as a file: Windows PowerShell 5.1 sends a text that is piped to a command as ASCII,
so a letter outside it arrives as a question mark, which the command cannot notice.

What a command prints, a note or a transcript for one, is written in the encoding of its output.
On Windows that is UTF-8 for a file or a pipe, whichever Python JobOS runs on, unless
`PYTHONIOENCODING` names another encoding. A character that the encoding lacks is written as an
escape, such as `\xe9` or `\U0001f600`, and the command goes on.

```
jobos server note list acme
jobos server note list acme --kind meeting --days 7
```

list the notes, the newest change first, with those that the agent wrote:

```
n_3f9a1c2b7d4e  day       2026-03-14 18:05     812 characters  Deliveries  (day 2026-03-14)
n_a4ef12e2a694  fact      2026-03-14 09:40      27 characters  Builds
```

```
jobos server note search acme planning budget
```

lists the notes that hold every one of the words in their title or their text, whatever the case,
and whether an accented letter is one character, as a keyboard types it, or a letter and an accent,
as in the name of a file that a Mac application saved. The search is plain: a word is found inside
a longer one, and nothing is ranked.

```
jobos server note show acme n_a4ef12e2a694
jobos server note remove acme n_a4ef12e2a694
```

print a note under its title and its kind, and remove one. A note that is removed or replaced is
gone: no earlier text is kept. The removal asks nothing before, and takes along what was
[prepared](calendar.md#preparing-a-meeting) for a meeting and quotes the note, and the words of the
replies to colleagues that rest on it. The command names both once they are gone. The record of a
meeting that you remove is not written again by itself: it stays away until you ask your agent for
it or the others have said a hundred words more in that meeting. The record that comes then is of
the whole meeting, also of what you had removed. To be rid of what was said there, [delete the
stretch](privacy.md#deleting-a-stretch). Nothing limits how many notes a job has: every list and
every search reads all of them. No note goes by its age but a `preparation`, which goes a week after
its meeting.

Notes are in the server's records, the file `server.db` under `data`. A transcript can be made
again from the recording it came from. A note cannot: nothing makes it again from the
recordings, so the records file is what to back up. Copy it while no server runs (`jobos server
stop`), as [Where the files are, and who can read
them](privacy.md#where-the-files-are-and-who-can-read-them) says.
