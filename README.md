# JobOS

JobOS keeps an AI agent in step with a job. It records the screen and the sound of the computer
you work on, so that what happened can be looked up later, and it gives each job or client a
separate memory, separate recordings and a separate agent.

It is built as an extension of [Hermes Agent](https://github.com/NousResearch/hermes-agent): the
agent, its models and its chats are Hermes's, and JobOS adds what a job needs around them.

**Status: early development.** Nothing here can be installed yet. This file will say so when
that changes.

## How it is built

A server runs beside Hermes and keeps the recordings of each job. Any number of work computers
connect to it as clients: each records its own screen and sound and sends the recordings to the
server. Server and client can be the same computer. Linux, macOS and Windows are supported in both
roles.

[ARCHITECTURE.md](ARCHITECTURE.md) describes the parts, the reasons for the design and which parts
exist so far.

## Licence

MIT. See [LICENSE](LICENSE).
