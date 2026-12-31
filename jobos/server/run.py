"""Starting the server: its files, its address and the listener's life."""

from __future__ import annotations

import functools
import ipaddress
import json
import logging
import os
import secrets
import signal
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

import jobos
from jobos import about, files, newer, paths, zone
from jobos.server import (agent_state, asking, battery, calendar_read, deletion, downloads,
                          engines, live, meetings, memory, page, passes, play, preparing, present,
                          reads, retention, sorting, text_pass, transcribe, unattended, usage,
                          waking)
from jobos.server.app import Service, make_server
from jobos.server.archive import MIN_FREE_GB, Archive
from jobos.server.bot import (autopilot, bots, calendar, computers, meeting, outages, preparation,
                              records, tasks)
from jobos.server.bot import live as live_bot
from jobos.server.bot.job import JobSettings
from jobos.server.bot.stretch import Stretch
from jobos.server.store import Store

DEFAULT_LISTEN = "127.0.0.1:8760"

ENDING = 30.0
"""Seconds that a server which ends waits for the deletion of old video, for the deletions that
are not finished, for the reading of the screens, for the look into what the agent's models took,
for the lines of what agents have read, for the questions to an agent, for the bots in Telegram, for
the call that is heard and for the passes of packages, for all of them together. What starts the
server at login gives it a minute."""

log = logging.getLogger("jobos.server")


def store_path(dirs: paths.Dirs) -> Path:
    return dirs.data / "server.db"


def _is_text(value: object) -> bool:
    return isinstance(value, str)


def _are_texts(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _is_command(value: object) -> bool:
    return _are_texts(value) and bool(value)


def _is_object(value: object) -> bool:
    return isinstance(value, dict)


def _is_flag(value: object) -> bool:
    return isinstance(value, bool)


def _is_count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _whole(low: int, high: int | None = None) -> tuple[Callable[[object], bool], str]:
    """The kind of a whole number from `low` to `high`, both of which it can be, or from `low` on
    where there is no `high`."""
    return (lambda value: _is_count(value) and value >= low and (high is None or value <= high),
            f"a whole number from {low} {'on' if high is None else f'to {high}'}")


# The kinds of value that a setting takes: for each, what tells whether a value is of it and
# how a person writes one. `True` and `False` are of `_FLAG` alone.
_TEXT = (_is_text, "text in double quotes")
_TEXTS = (_are_texts, "a list of texts in double quotes")
_COMMAND = (_is_command, "a list of texts in double quotes, the recognizer's program first and "
                         "then the arguments it always gets")
_OBJECT = (_is_object, "an object between { and }")
_FLAG = (_is_flag, "true or false")
_HOURS = (_is_count, "a whole number of hours, 0 to leave every deletion to the owner")
_GIGABYTES = (_is_count, "a whole number of gigabytes, 0 to keep no room free")
_DOWNLOADS = (_is_count, "a whole number of gigabytes, 0 to build no downloads")

KINDS = {
    "listen": (_TEXT, '"127.0.0.1:8760"'),
    "url": (_TEXT, '"http://192.0.2.10:8760"'),
    "ffmpeg": (_TEXT, '"/usr/local/bin/ffmpeg"'),
    "client_delete_hours": (_HOURS, "24"),
    "min_free_gb": (_GIGABYTES, "5"),
    "downloads_gb": (_DOWNLOADS, "10"),
    "transcribe": (_OBJECT, '{"language": "en"}'),
    "transcribe.engine": (_TEXT, '"off"'),
    "transcribe.model": (_TEXT, '"small"'),
    "transcribe.live_model": (_TEXT, '"base"'),
    "transcribe.language": (_TEXT, '"en"'),
    "transcribe.words": (_TEXTS, '["Acme", "Globex"]'),
    "transcribe.command": (_COMMAND, '["recognizer", "--fast"]'),
    "transcribe.during_calls": (_FLAG, "false"),
    "screen_text": (_OBJECT, '{"engine": "tesseract"}'),
    "screen_text.engine": (_TEXT, '"tesseract"'),
    "screen_text.program": (_TEXT, '"/usr/local/bin/tesseract"'),
    "screen_text.language": (_TEXT, '"eng"'),
    "screen_text.share": (_whole(5, 100), "25"),
    "screen_text.back_days": (_whole(1), "7"),
    "screen_text.keep_days": (_whole(0), "365"),
    "screen_text.skip_jobs": (_TEXTS, '["acme"]'),
    "screen_text.skip_computers": (_TEXTS, '["laptop"]'),
    "passes": (_OBJECT, '{"minutes": {"every": 60}}'),
    "passes.*": (_OBJECT, '{"every": 60}'),
}
"""What kind of value each setting of `server.json` takes, with one such value as the
sentence shows it that refuses another. A name with a dot is a key of the object that stands
before the dot, and `*` is every key that the object has. `settings` and `checked_settings`
both read this table, so that a command leaves out what the server refuses.
`keep_video_days` is not here: `retention.keep_days` checks it, and has its own sentence."""


def _of_another_kind(found: dict):
    """The settings in `found` whose value is not of the kind that `KINDS` gives them, in
    the table's order: for each the object that holds it, its key there, its name, how its
    kind is written and the example.

    A setting that is not there is none of them, and neither is a key that the table does
    not have. What `transcribe`, `screen_text` or `passes` holds is looked at only where it is
    an object.
    """
    for name, ((fits, written), example) in KINDS.items():
        inside, _, last = name.rpartition(".")
        holder = found.get(inside) if inside else found
        if not isinstance(holder, dict):
            continue
        for key in holder if last == "*" else [last]:
            if key in holder and not fits(holder[key]):
                yield holder, key, f"{inside}.{key}" if inside else key, written, example


def settings(dirs: paths.Dirs) -> dict:
    """The server's settings file, `<config>/server.json`. Every key is optional:

    `listen`  the address to listen on, `HOST:PORT`
    `url`     the address clients are told to use, when it differs from `listen`
    `ffmpeg`  the ffmpeg program to cut pictures with, when it is not on the `PATH`
    `keep_video_days`  for how many days the archive keeps video, a whole number; 0 or no
                       setting keeps it for good. Older picture segments are deleted while
                       the server runs. Sound is kept whatever this says.
    `client_delete_hours`  how many hours back a recorded computer may have its own recordings
                           deleted here, a whole number; 24 without the setting, and 0 leaves
                           every deletion to the owner (`jobos.server.deletion`)
    `min_free_gb`  how many gigabytes the server keeps free on the disk of its recordings, a
                   whole number; 5 without the setting, and 0 keeps none
                   (`jobos.server.archive`)
    `downloads_gb`  how many gigabytes the files of all downloads may take together, a whole
                    number; 10 without the setting, and with 0 the server builds none
                    (`jobos.server.downloads`)

    `transcribe`  how the transcripts of meetings are made: an object, every key of which is
    optional as well. Sound is read with the `ffmpeg` above and the `ffprobe` beside it.

    `engine`    `faster-whisper`, `command`, the name of an engine that an installed
                package registers (`jobos server engines` lists them), or `off`. Without it
                `faster-whisper` is used where that Python package is installed; where it
                is not, meetings are found and listed without transcripts.
    `model`     the model `faster-whisper` loads (default `small`)
    `live_model`  the one with which it hears a call while that goes on, for the bot in Telegram:
                `base` without the setting, or the one of `model` where that is as small
                (`jobos.server.live_hearing.chosen`)
    `language`  a language code such as `en`; without it the engine decides
    `words`     a list of names and terms that the recognizer should know
    `command`   for the engine `command`: a list, the recognizer's program and the arguments
                it always gets. It is run with two more, the path of a mono WAV file at
                16 kHz and the language code (empty where none is set), and prints what it
                hears as JSON: a list of `{"start": seconds, "end": seconds, "text": words}`
                with times from the start of the file.
    `during_calls`  whether sound is made into words while somebody is in a call at this
                computer; true without the setting, and then with fewer threads
                (`jobos.server.transcribe.threads`)

    `screen_text`  how the words that stood on the recorded screens are read: an object, every
    key of which is optional as well (`jobos.server.text_engines`, `jobos.server.text_pass`).

    `engine`     `rapidocr`, `tesseract`, the name of an engine that an installed package
                 registers, or `off`, which ends the reading and deletes nothing. Without it
                 `rapidocr` is used where that Python package is installed.
    `program`    the program Tesseract, when it is not on the `PATH`
    `language`   the data that `tesseract` reads with (default `eng`)
    `share`      how many percent of one processor the reading takes, a whole number from 5 to
                 100; 25 without the setting. It is what the reading aims at, by resting after
                 each picture, and no bound that the system holds it to.
    `back_days`  how many days back recordings are read by themselves, a whole number from 1 on;
                 7 without the setting
    `keep_days`  for how many days the words are kept, a whole number; 0 or no setting keeps
                 them until their recordings are deleted. They stay when `keep_video_days`
                 takes the pictures. It counts for the titles of the windows that were in front
                 as well, whatever the engine is (`jobos.server.front`).
    `skip_jobs`  a list of the short names of jobs whose screens are not read
    `skip_computers`  a list of computers whose screens are not read, by their names or by the
                      identifiers of their pairings

    `passes`  the passes that the server is to run beside its own: an object with a key for
    each, the name under which an installed package registers it (`jobos server passes` lists
    them). The value is an object of options for that pass, which nothing here looks into.

    What kind of value each of them takes stands in `KINDS`, but for `keep_video_days`,
    which `retention.keep_days` checks.

    This is the read of a command that takes one value from the file and goes on without
    it: a file that is not JSON, or is JSON and not an object, reads as no settings, and a
    setting whose value is not of its kind is left out, so that the command goes on with
    what the server does without that setting. A key that `KINDS` does not have is kept as
    it is. The server itself starts with `checked_settings`, which refuses such a file and
    such a value. Nothing is said here of what was left out: the commands of the server and
    `jobos hermes install` read through `command_settings`, which says it.
    """
    found = files.read_json(dirs.config / "server.json", default={})
    if not isinstance(found, dict):
        return {}
    for holder, key, *_ in list(_of_another_kind(found)):
        del holder[key]
    return found


def checked_settings(dirs: paths.Dirs) -> dict:
    """The settings as the server reads them when it starts: those of `settings`, and no
    settings where there is no file.

    Raises `ValueError` for a file that is there and holds no settings: one that is not
    text in UTF-8, is not JSON, or is JSON and not an object. `settings` reads such a file
    as no settings, which is enough for a command that takes one value from it. A server
    that started that way would run without the limit and the engine that its owner chose,
    and say nothing.

    Raises `ValueError` for a file that the system does not let this account read, too, with
    the system's words. `settings` passes on the system's error.

    Raises `ValueError` as well for a setting whose value is not of its kind, such as a
    port that is written as a number for `listen`: for the first such setting in the order
    of `KINDS`, in a sentence that names the file and the setting, and says what the file
    holds for it and how it is written. `settings` leaves such a setting out. A setting
    that is not there is not asked for, and a key that `KINDS` does not have is left alone:
    a newer JobOS may have written the file.

    A byte order mark in front of the text is read past here as it is there. Editors and
    shells on Windows put one in front of UTF-8, and such a file holds what the person
    wrote.
    """
    path = dirs.config / "server.json"
    try:
        found = json.loads(files.patiently(path.read_text, "utf-8-sig"))
    except FileNotFoundError:
        return {}
    except OSError as error:
        raise ValueError(f"the settings file {path} cannot be read: "
                         f"{error.strerror or error}") from error
    except json.JSONDecodeError as error:
        wrong = f"is not JSON (line {error.lineno}, column {error.colno}: {error.msg})"
    except UnicodeDecodeError:
        wrong = "is not text in UTF-8"
    else:
        if isinstance(found, dict):
            first = next(_of_another_kind(found), None)
            if first is None:
                return found
            holder, key, name, written, example = first
            raise ValueError(
                f"the settings file {path} holds {json.dumps(holder[key])} as the setting "
                f"{name}, which is written as {written}, such as {example}; correct the file "
                "or remove the setting")
        wrong = "is JSON and not an object: the settings are written between { and }"
    raise ValueError(f"the settings file {path} {wrong}; correct the file or remove it")


def command_settings(dirs: paths.Dirs) -> dict:
    """The settings as a command reads them that takes a value from the file and goes on
    without what the server refuses: those of `settings`, and one line on the standard
    error where `settings` left something out.

    The line is the sentence with which the server refuses to start beside this file,
    which `checked_settings` raises, and says that this command went on without the file
    or the setting. Without the line a command answers as if nothing were wrong with the
    file: `jobos server engines` names the built-in recognizer as chosen beside an engine
    that is written as a number, with which the server does not start. What the command
    prints on its standard output and its exit status are the same with the line and
    without it. Of several settings that were left out, the line names the one that the
    server names, the first in the order of `KINDS`.
    """
    found = settings(dirs)
    try:
        checked_settings(dirs)
    except ValueError as refused:
        print(f"jobos: {refused}. This command went on without it.", file=sys.stderr)
    return found


def owner_token(dirs: paths.Dirs) -> str:
    """The owner token, made on first use. It is a file only the owner's account can read; a
    program that can read it, such as the Hermes plugin, may ask the server for anything."""
    path = dirs.config / "owner-token"
    try:
        token = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        token = ""
    if not token:
        token = secrets.token_urlsafe(32)
        files.write_atomic(path, token + "\n", private=True)
    return token


def parse_listen(listen: str) -> tuple[str, int]:
    """The host and the port of an address to listen on, `HOST:PORT`.

    The host is an IPv4 address or a name. An IPv6 address, which is written in brackets
    or has a colon in it, is refused here with a sentence: the listener's socket is an
    IPv4 one, and the system refuses to bind it to such an address in words about an
    address family, which do not tell a person what to change.

    An address as a browser takes it, with `http://` in front, has a colon in its host as
    well. It is told apart before that and gets a sentence of its own. The port is written
    in the digits 0 to 9: `str.isdigit` alone also takes a superscript digit, which `int`
    refuses in its own words, and the digits of other scripts, which `int` reads.
    """
    if "://" in listen:
        raise ValueError("an address to listen on is HOST:PORT, without "
                         f"{listen.partition('://')[0]}:// in front, not {listen!r}")
    host, separator, port = listen.rpartition(":")
    if (not separator or not host or not (port.isascii() and port.isdigit())
            or not 0 <= int(port) <= 65535):
        raise ValueError(f"an address to listen on is HOST:PORT, not {listen!r}")
    if host.startswith("[") or ":" in host:
        raise ValueError("the server listens on an IPv4 address or on a name, not on an "
                         f"IPv6 address as in {listen!r}; a proxy in front of it can serve "
                         "IPv6")
    return host, int(port)


def client_url(dirs: paths.Dirs, listen: str | None = None,
               configured: dict | None = None) -> str:
    """The address to give a client: the configured one, or the listening one.

    A server that listens on every interface has no single address, so the computer's name
    stands in; the owner can set `url` when that name does not resolve for the clients.

    `configured` is the settings, from a caller that has read them already. Without it
    they are read here with `settings`.
    """
    if configured is None:
        configured = settings(dirs)
    if configured.get("url"):
        return str(configured["url"]).rstrip("/")
    host, port = parse_listen(listen or configured.get("listen") or DEFAULT_LISTEN)
    if host in ("0.0.0.0", ""):
        host = socket.gethostname()
    return f"http://{host}:{port}"


def reaches_only_this_computer(url: str) -> bool:
    """Whether the address `url` leads to the computer on which it is used and to no
    other: its host is the name `localhost`, the address `::1` or one of 127.0.0.0/8.

    A client on another computer that is given such an address asks itself, and not the
    server. Another way of writing one of these is not taken, and no name is looked up.
    """
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return False
    if host == "localhost":     # `hostname` is in lower case
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return (address == ipaddress.ip_address("::1")
            or address in ipaddress.ip_network("127.0.0.0/8"))


def listener(service: Service, host: str, port: int):
    """The listener of a server at this address, or in a sentence why there is none: another
    program has the address, or it is not one of this computer's."""
    try:
        return make_server(service, host, port)
    except OSError as error:
        raise ValueError(f"the server cannot listen on {host}:{port}: "
                         f"{error.strerror or error}") from error


def serve(dirs: paths.Dirs, listen: str | None = None,
          stop: threading.Event | None = None, ready: threading.Event | None = None) -> int:
    """Run the server until `stop` is set or the process is told to end.

    A settings file that cannot be read ends the start with the `ValueError` of
    `checked_settings`, before the records are opened and before anything is listened on.
    """
    # That module imports this one, so it is looked up when it is needed.
    from jobos.server.running import reach

    configured = checked_settings(dirs)
    listen = listen or configured.get("listen") or DEFAULT_LISTEN
    host, port = parse_listen(listen)
    keep_days = retention.keep_days(configured)
    store = Store(store_path(dirs))
    try:
        archive = Archive(dirs.data, configured.get("min_free_gb", MIN_FREE_GB))
        service = Service(store, archive, owner_token(dirs),
                          ffmpeg=str(configured.get("ffmpeg") or "ffmpeg"))
        service.page_files = page.load()        # before an update can replace them
        server = listener(service, host, port)
    except BaseException:
        store.close()
        raise
    stop = stop or threading.Event()
    service.stopping = stop         # what `POST /v1/owner/stop` sets

    bound_host, bound_port = server.server_address[:2]
    running = dirs.state / "server.json"
    # With the commit of the install, as `jobos --version` gives it: the server goes on with
    # the code that it loaded when a newer JobOS is installed under it. Its file and its log
    # say which one that is.
    started_from = about.version()
    files.write_json(running, {"pid": os.getpid(), "host": bound_host, "port": bound_port,
                               "started_at": time.time(), "version": jobos.__version__,
                               "jobos": started_from})
    log.info("JobOS server %s listening on %s:%s, data in %s", started_from, bound_host,
             bound_port, dirs.data)

    if threading.current_thread() is threading.main_thread():
        for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
            if hasattr(signal, name):
                signal.signal(getattr(signal, name), lambda *_: stop.set())

    # Meetings are found by a pass of its own, when a sound file arrives and about once a
    # minute. It also has their transcripts made, one at a time in a child process, and ends
    # both with `stop`.
    service.settings = configured
    service.state = dirs.state      # where the lines of the agent's requests wait
    service.newer = lambda: newer.day(dirs)
    # The engine that the settings choose is asked for now, so that one that is broken
    # stands in the log from the start and not from the first meeting on.
    engines.choose(configured)
    room, low = memory.Room(), battery.Battery().is_low
    # The call that goes on at this computer, for the bots.
    calls = live.Listener(store, dirs, configured, room, low)
    calls.begin()
    maker = transcribe.Maker(store, service.archive, dirs.state, configured,
                             lambda: transcribe.in_a_call(store, dirs), room, low,
                             calls.is_listening)
    finder = meetings.Pass(store, service.archive, configured, maker=maker)
    service.sound_arrived = finder.wake
    # The pictures that a server which was ended in the middle of a recording left go now, also
    # where this one reads none.
    reader = text_pass.Pass(store, service.archive, dirs.state, configured, room=room,
                            nobody=lambda: unattended.now(store, dirs), low=low)
    reader.begin()
    service.film_arrived = reader.wake
    service.present = present.Present(store, configured, dirs, reader, stop)
    service.deletions = deletion.Deletions(
        store, service.archive, finder, dirs.state,
        configured.get("client_delete_hours", deletion.CLIENT_HOURS), reader=reader)
    service.downloads = downloads.Downloads(
        store, service.archive, service.ffmpeg,
        configured.get("downloads_gb", downloads.LIMIT_GB))
    service.asking = asking.Asking(store, dirs)
    service.agent = functools.partial(agent_state.told, dirs)
    service.calendar = calendar_read.Reader(service, calls, dirs)
    store.workstreams.serve(store.autopilot)
    # The bots of the jobs in Telegram, for which a part of the server is taken in here.
    service.bots = bots.Bots(store, dirs)
    prepares = preparation.Preparation(preparing.Preparing(store, service.asking, service.present))
    service.bots.add(computers.Status(service.present, service.archive),
                     outages.Outages(service.present),
                     records.Memory(service.asking, service.present), tasks.Tasks(),
                     autopilot.Autopilot(), calendar.Calendar(service.calendar), prepares,
                     JobSettings(), Stretch(service.deletions), live_bot.Calls(calls),
                     live_bot.Transcript(calls),
                     meeting.Meeting(calls, service.asking,
                                     functools.partial(live.look, service, calls),
                                     brief=prepares.brief))
    service.waking = waking.Waking(store, service.asking, dirs)
    # What a server that was ended in the middle of a deletion left of it goes before anybody
    # is answered: until then a reader could be given what a person had deleted. The files that
    # an earlier server made to be played go first, whatever they are of, and those of the
    # download that it was building. The transcripts are held against the meetings last, as the
    # deletions leave them.
    play.begin(dirs.state)
    service.downloads.begin()
    service.waking.begin()
    service.deletions.finish(stop)
    maker.sweep()
    store.settle()      # what was replaced goes out of a log that could not be emptied before
    thread = threading.Thread(target=server.serve_forever, args=(0.2,), daemon=True)
    thread.start()
    keeper = retention.start(store, service.archive, keep_days, stop)
    watch = threading.Thread(target=finder.run, args=(stop,), name="jobos-meetings")
    watch.start()
    reading = text_pass.start(reader, stop)
    unfinished = deletion.start(service.deletions, stop)
    counting = usage.start(store.usage, dirs.state, stop)
    newer.start(stop, dirs)
    building = downloads.start(service.downloads, stop)
    noting = reads.start(store.reads, stop)
    answering = asking.start(service.asking, stop)
    looking = calendar_read.start(service.calendar, stop)
    talking = bots.start(service.bots, stop)
    hearing = live.start(calls, stop)
    working = waking.start(service.waking, stop)
    placing = sorting.start(sorting.Sorting(store, service.asking, dirs), stop)
    # What installed packages add and the settings name, each in a thread of its own.
    added = passes.start(configured, store, service.archive, service.ffmpeg,
                         f"http://{reach(bound_host)}:{bound_port}", service.owner_token, stop)
    if ready is not None:
        ready.set()
    try:
        while not stop.wait(0.5):
            zone.read_anew()        # for every thread, and for the times in the log
    finally:
        # The passes use the records, so they have ended before the records are closed. Those
        # of packages may not end, and the server then ends without them.
        stop.set()
        service.waking.end()        # the tasks that the agent is at go on without this server
        watch.join()
        building.join()
        server.shutdown()
        server.server_close()
        # The threads of the requests are abandoned here. What one of them was having
        # made to be played would stay behind: the program, and its file.
        play.stop()
        until = time.monotonic() + ENDING
        keeper.join(ENDING)
        for other in (unfinished, reading, counting, noting, answering, looking, talking, hearing,
                      working, placing):
            other.join(max(0.0, until - time.monotonic()))
        passes.join(added, until - time.monotonic())
        store.reads.look()      # what agents were given since that thread was told to end
        store.close()
        files.remove(running)
        log.info("JobOS server stopped")
    return 0
