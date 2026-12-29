# Contributing to JobOS

JobOS is at an early stage. Saying what fails on your computer helps it as much as a change does.

## Reporting a fault

Open an [issue](https://github.com/jobos-tech/jobos/issues/new/choose) with the form for a fault.
These help:

- your system and its version, and on Linux the desktop and whether the session is X11 or Wayland;
- what `jobos --version` prints;
- the command that you ran and its whole answer, word for word;
- what you expected in its place.

Everybody can read an issue. Never put any of this into one: a recording, a picture of a screen, a
transcript, a token, a pairing code, or anything of an employer's. What a command prints can hold
the name of a job, of a computer or of your account. Put another word in its place.

A weakness, through which somebody could see what is not theirs, is reported in private.
[SECURITY.md](SECURITY.md) says how.

## Offering a change

1. For anything large, open an issue first and say what you would like to change. Then it is clear
   before the work whether it fits.
2. Write the test first and see it fail. Then write the change.
3. Use the standard library alone: JobOS imports no other Python package, and the one that is
   installed with it is data ([What it needs](docs/install.md#what-it-needs)).
4. Keep lines to at most 100 characters.
5. Run the tests in the directory of your clone, with Python 3.11 or newer. On Windows the program
   is called `python`:

   ```
   python3 -B -m unittest
   ```

   They record neither your screen nor your sound, and need no network. Those that need `ffmpeg` or
   a part of a system that your computer lacks are skipped.

   They are to pass whatever the time zone of the computer. A test that holds a date or a time of
   day beside a moment reckons the one from the other, by the clock that JobOS goes by at that
   place ([What you set for a job](docs/job.md#what-you-set-for-a-job)), and does not write down
   what UTC has for it. On Linux and macOS, `TZ` in front of the command runs one module by
   another clock: `TZ=XXX-13 python3 -B -m unittest tests.test_care_records_commands` runs it
   thirteen hours ahead of UTC, and `XXX+11` is eleven hours behind, the sign being the other way
   round.
6. Write the commit message in plain sentences that say what changes for a person who uses JobOS,
   and why.
7. Open a pull request against `main`, and say in it how you would like to be credited. The tests
   then run on Linux, macOS and Windows. The branch `next` holds commits while their tests run;
   they become `main` unchanged once these have passed.

A change is offered under the license of the repository, which is [MIT](LICENSE).

## Credit

Credit is given in commit messages, and no file of the repository names a person. The commit that
repairs a reported fault ends with a line `Reported-by:` and the name of whoever reported it, and
the commit that brings in a change that somebody sent ends with a line `Co-authored-by:` and that
person's name. Each is named as they asked to be: by a name, by a handle or not at all. So say in
your issue, or with your change, how you would like to be named. Nobody is named who has not said
how.
