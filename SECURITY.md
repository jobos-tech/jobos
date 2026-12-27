# Reporting a weakness

JobOS records screens and sound, so a weakness in it can show somebody's work to a stranger. Please
report one in private, and not as an issue, which everybody can read:

<https://github.com/jobos-tech/jobos/security/advisories/new>

This is the code host's own form. On the page of the repository it is **Report a vulnerability**,
under the tab **Security and quality**. What you write there is seen by the maintainers of JobOS and
by you.

These help:

- what the weakness lets somebody do, and what they need for it: an account on the same computer, a
  place on the same network, or nothing;
- your system and its version, and what `jobos --version` prints;
- the steps that show it. A job with a made-up name and a recording of an empty desktop are enough.

Leave out what is not needed to show it: a real recording, a picture of your screen, a transcript, a
token, a pairing code, and anything of an employer's.

JobOS is at an early stage, and nobody can promise you by when a report is answered.

## What is known

The connection between a recorded computer and a server on another computer is not encrypted yet:
the server speaks plain HTTP. Use it between computers on a network you trust, or behind a proxy
that adds TLS ([More computers](README.md#more-computers)). Where one computer is both, the
connection does not leave it. This needs no report. It is among the open
[issues](https://github.com/jobos-tech/jobos/issues).
