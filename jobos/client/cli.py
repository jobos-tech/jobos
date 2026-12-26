"""`jobos client ...`: what the person does on a computer that is recorded."""

from __future__ import annotations

import argparse
import json
import logging
import os
import secrets
import signal
import sys
import threading
import time
from pathlib import Path

from jobos import about, autostart, files, logfile, paths, ring
from jobos.client import describe, pairing, run
from jobos.client.api import NOT_KNOWN, NOT_TOLD, TOLD, Api, Refused, Unreachable, computer_name
from jobos.client.reader import cli as reader_cli
from jobos.client.reader import run as reader_run
from jobos.client.recorder import macos_build


def add_parser(commands: argparse._SubParsersAction) -> None:
    client = commands.add_parser("client", help="this computer as a recorded computer")
    actions = client.add_subparsers(dest="action", metavar="ACTION", required=True)

    join = actions.add_parser("join", help="pair this computer with a server")
    join.add_argument("server", help="the server's address, as `jobos server invite` printed it")
    join.add_argument("code", help="the pairing code")
    join.add_argument("--name", help="the name to show for this computer (default: its own)")
    join.set_defaults(run=_join)

    leave = actions.add_parser("leave", help="end the pairing; recording stops")
    leave.add_argument("--delete-recordings", action="store_true",
                       help="also delete the recordings that were not sent yet")
    leave.set_defaults(run=_leave)

    status = actions.add_parser("status", help="show the pairing and what waits to be sent")
    status.add_argument("--json", action="store_true")
    status.set_defaults(run=_status)

    pause = actions.add_parser("pause", help="stop recording until `jobos client resume`")
    pause.set_defaults(run=_pause)
    resume = actions.add_parser("resume", help="allow recording again")
    resume.set_defaults(run=_resume)

    record = actions.add_parser("run", help="record this computer and send the recordings")
    record.set_defaults(run=_run)
    stop = actions.add_parser("stop", help="end the recorder that runs on this computer")
    stop.set_defaults(run=_stop)
    autostart.add_parser(actions, "client")

    allow = actions.add_parser(
        "allow", help="let the recorder see the screen, where the system has to be asked")
    allow.set_defaults(run=_allow_command)
    check = actions.add_parser("check", help="see whether this computer has what the recorder "
                                             "needs")
    check.set_defaults(run=_check)
    listing = actions.add_parser("modules", help="list the capture modules, built in and from "
                                                 "installed packages")
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(run=_modules)
    macos_build.add_parser(actions)

    upload = actions.add_parser("upload", help="send finished recordings to the server")
    upload.add_argument("--once", action="store_true",
                        help="make one pass over the ring and stop (default: keep going)")
    upload.set_defaults(run=_upload)
    reader_cli.add_parser(actions)


def _join(args: argparse.Namespace) -> int:
    dirs = paths.prepare(paths.dirs())
    known = pairing.load(dirs)
    if known is not None:
        print(f"jobos: this computer is paired with {known.server} for {_job(known)}. "
              "Run `jobos client leave` first to pair it anew.", file=sys.stderr)
        return 1
    try:
        api = Api(args.server)
    except ValueError as error:
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    try:
        api.health()
        answer = api.pair(args.code, args.name or computer_name())
    except Unreachable as error:
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    except Refused as refused:
        print(f"jobos: {refused}", file=sys.stderr)
        return 1
    finally:
        api.close()
    made = pairing.Pairing(server=api.server, client=answer["client"], token=answer["token"],
                           job=answer["job"])
    before = pairing.recorded_for(dirs)
    try:
        aside, where = run.set_aside(dirs, made)
    except OSError as error:
        return _not_paired(
            made, "a recording that was made for an earlier pairing could not be moved out of "
                  f"the ring ({error}), and it must not be sent for {_job(made)}",
            "make a new one, and try again once the recorder has closed its files")
    try:
        pairing.save(dirs, made)
    except OSError as error:
        # The first of the pairing's files holds the token, and none of a pairing that is
        # not in force may stay. The note of whom the ring was recorded for is left as it
        # is: if it was written, it names this server and job, and so does whatever
        # `set_aside` left in the ring.
        left = ""
        try:
            pairing.clear(dirs)
        except OSError as kept:
            left = (f" What was written of the pairing could not be removed ({kept}); `jobos "
                    "client leave` removes it.")
        return _not_paired(made, f"the pairing could not be saved ({error})",
                           "make a new one to try again", left)
    print(f"This computer now records for {_job(made)}. Recordings go to {made.server}.")
    if aside:
        whose = f"made for {before['job']}" if before else "made before this pairing"
        print(f"{_recordings(aside)} that {_was(aside)} {whose} and never sent "
              f"{_was(aside)} moved to {where}. Nothing there is sent to this server.")
    return 0


_NOT_TOLD = ("The server could not be told, so it still lists this computer as paired; "
             "`jobos server revoke` ends the pairing there.")
_NOT_KNOWN = "The server no longer knows this computer: the pairing had already ended there."

_SERVER = {TOLD: "", NOT_TOLD: _NOT_TOLD, NOT_KNOWN: _NOT_KNOWN}
"""What is said of a server that was to learn that a pairing has ended, for each answer of
`Api.leave`. Of a server that took note, nothing is."""


def _not_paired(made: pairing.Pairing, why: str, again: str, more: str = "") -> int:
    """End a pairing that the server has made and that this computer cannot take up, and
    say so in one line. Returns the status of the command.

    The server made the pairing a moment ago, and nothing will ever use it. It is told so
    with the token that came with the pairing, which is kept nowhere. `why` is what kept the
    computer from the pairing, `again` what the person does about the code, which is used
    up, and `more` a sentence to follow these.
    """
    server = _SERVER[Api.leave(made.server, made.token)]
    print(f"jobos: {why}. This computer was not paired. The code is used up: {again}.{more}"
          + (f" {server}" if server else ""), file=sys.stderr)
    return 1


def _recordings(segments: list) -> str:
    """`1 recording (2.0 KB)` or `3 recordings (6.0 KB)`."""
    return _counted(len(segments), sum(segment.size for segment in segments))


def _counted(count: int, size: int) -> str:
    return f"{count} recording{'' if count == 1 else 's'} ({_size(size)})"


def _was(segments: list) -> str:
    return "was" if len(segments) == 1 else "were"


LEAVE_SECONDS = 30
"""How long `jobos client leave` gives the last recordings to reach the server before it
ends the pairing."""


def _deliver_the_last(dirs: paths.Dirs) -> bool:
    """Have what the ring holds delivered while this computer is still paired. Once the
    pairing has ended nothing delivers it: the next pairing sets it aside.

    A recorder that runs has its newest files open. It is made to close them as `jobos
    client pause` makes it, and its own upload loop delivers them. That is waited for. The
    loop may be in a wait of its own, which lasts for minutes after failures. So it is asked
    for a pass at once, which sends what is finished, and for another when the recorder has
    closed its files, some seconds later.
    Where no recorder runs, one pass over the ring is made here, as after a recorder's end.
    Either takes `LEAVE_SECONDS` at most. What is not delivered by then stays in the ring,
    and the caller says so when it counts what was not sent.

    Returns whether recording was paused here. The caller ends that pause once the pairing
    has ended, so that the recorder does not record for it again in between. A pause that
    the person made is left as it is.
    """
    if not run.unsent(dirs):
        return False
    print(f"Delivering the last recordings first, for at most {LEAVE_SECONDS} seconds.",
          flush=True)
    try:
        recorder = autostart.runs("client")
    except OSError:
        recorder = False
    if not recorder:
        try:
            run.deliver_the_rest(dirs, budget_seconds=LEAVE_SECONDS)
        except (Unreachable, Refused, OSError):
            pass
        return False
    flag = pairing.paused_flag(dirs)
    paused_here = not flag.exists()
    flag.touch()
    try:
        run.ask_for_a_pass(dirs)
        closed = False
        deadline = time.monotonic() + LEAVE_SECONDS
        while run.unsent(dirs) and time.monotonic() < deadline:
            if not closed and run.closed_for_a_pause(dirs):
                closed = True
                run.ask_for_a_pass(dirs)
            time.sleep(0.5)
    except BaseException:
        if paused_here:
            files.remove(flag)
        raise
    return paused_here


def _leave(args: argparse.Namespace) -> int:
    dirs = paths.dirs()
    known = pairing.load(dirs)
    paused_here = (known is not None and not args.delete_recordings
                   and _deliver_the_last(dirs))
    try:
        # The server is told while this computer still has the token to say it with.
        # Leaving does not depend on the answer: the pairing is forgotten here either way.
        server = "" if known is None else _SERVER[Api.leave(known.server, known.token)]
        # Why recordings may stay behind is noted of this pairing, and is read before it goes.
        still = None if known is None else run.standstill(dirs, known)
        pairing.clear(dirs)
        reader_run.forget(dirs)
    finally:
        if paused_here:
            files.remove(pairing.paused_flag(dirs))
    root = pairing.ring_dir(dirs)
    # What the server has is of no use here any more. What it does not have is the person's
    # to keep or to delete.
    run.drop_delivered(dirs)
    if args.delete_recordings:
        for segment in ring.list_segments(root):
            try:
                files.remove(root / segment.name)
            except OSError:
                pass   # still being written; it is counted below as left
    left = run.unsent(dirs)
    if known is None:
        print("This computer was not paired.")
    else:
        print(f"This computer no longer records for {_job(known)}.")
    if server:
        print(server)
    if left:
        if still is not None:
            print(still.why(known.server))
        print(f"{_recordings(left)} that {_was(left)} not sent {'is' if len(left) == 1 else 'are'} "
              f"still in {root}. `jobos client leave --delete-recordings` deletes "
              f"{'it' if len(left) == 1 else 'them'}.")
    return 0


def _status(args: argparse.Namespace) -> int:
    dirs = paths.dirs()
    known = pairing.load(dirs)
    found = run.report(dirs)
    if args.json:
        shown = dict(found)
        shown["pairing"] = ({"server": known.server, "client": known.client, "job": known.job}
                            if known else None)
        print(json.dumps(shown, indent=2))
        return 0
    if known is None:
        print("Not paired. Pair this computer with: jobos client join SERVER CODE")
    else:
        print(f"Paired with {known.server}, recording for {_job(known)}.")
    now, held = time.time(), _held(dirs)
    runs = describe.runs(found["recorder"], now, held)
    # Reading the version takes longer than the rest of this command, and only a recorder
    # that runs is held against it.
    installed = about.version() if runs else None
    # How the recorder is started is said of one that does not run and of one that was
    # started from another JobOS. Only then is the system asked whether an entry starts it.
    entry = ((not runs or describe.from_another(found["recorder"], installed))
             and _starts_at_login())
    for line in describe.lines(found["recorder"], now, entry=entry, held=held,
                               installed=installed, paused=found["paused"]):
        print(line)
    if found["paused"]:
        print("Recording is paused. `jobos client resume` allows it again.")
    still = None if known is None else run.standstill(dirs, known)
    if still is not None:
        print(still.why(known.server), still.waits(runs, time.time()))
    held = found["ring"]
    # The ring keeps the newest recording of each track, delivered or not.
    waiting = (f", {len(run.unsent(dirs)) or 'none'} still to be delivered" if held["segments"]
               else "")
    print(f"{_counted(held['segments'], held['bytes'])} in the ring at "
          f"{pairing.ring_dir(dirs)}{waiting}.")
    print("The reader of your chats is on; `jobos client reader status` says how it goes."
          if reader_run.switch(dirs).on else "The reader of your chats is off.")
    return 0


def _starts_at_login() -> bool:
    """Whether the entry that starts the recorder at login is installed. A system on which
    that cannot be asked reads as one without the entry."""
    try:
        return bool(autostart.status("client")["installed"])
    except (autostart.Unsupported, autostart.Failed):
        return False


def _pause(args: argparse.Namespace) -> int:
    dirs = paths.prepare(paths.dirs())
    pairing.paused_flag(dirs).touch()
    print("Recording is paused. `jobos client resume` allows it again.")
    return 0


def _resume(args: argparse.Namespace) -> int:
    files.remove(pairing.paused_flag(paths.dirs()))
    print("Recording is allowed again.")
    return 0


def _upload(args: argparse.Namespace) -> int:
    dirs = paths.prepare(paths.dirs())
    if not args.once:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
        stop = threading.Event()
        try:
            run.upload_until(stop, dirs)
        except KeyboardInterrupt:
            pass
        return 0
    known = pairing.load(dirs)
    if known is None:
        print("jobos: this computer is not paired", file=sys.stderr)
        return 1
    api = Api(known.server, known.token)
    try:
        done = run.uploader_for(dirs, api).run_once()
        api.status(run.report(dirs, done))
        run.answered(dirs)
    except Refused as refused:
        # A pairing that the server has ended is forgotten here as the loop of `jobos
        # client run` forgets it, or this computer would go on recording for a server that
        # takes nothing.
        how = run.forget_ended(dirs, known, refused)
        if how:
            print(f"jobos: {how}, and this computer no longer records for {_job(known)}.",
                  file=sys.stderr)
        else:
            print(f"jobos: {refused}", file=sys.stderr)
        return 1
    except Unreachable as error:
        run.unanswered(dirs, known)
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    finally:
        api.close()
    print(f"Sent {_counted(len(done.sent), done.sent_bytes)}; "
          f"{done.waiting} {'is' if done.waiting == 1 else 'are'} waiting.")
    return 0


def _run(args: argparse.Namespace) -> int:
    """The recorder, the upload loop and the reader in one program, until it is told to end.

    The recorder has the main thread, because it is the one that takes the signals. It records
    only while this computer is paired and not paused, so the program may be started before
    either and left running. When the recorder fails, the program ends with it: one line says
    what failed, and the traceback is in the recorder's log. Settings that alone keep the
    recorder from starting end the program with a status of their own
    (`supervisor.SETTINGS_REFUSED`), and whatever else keeps it from starting with 1.
    """
    from jobos.client.recorder import AlreadyRunning, modules, supervisor

    dirs = paths.prepare(paths.dirs())
    logfile.replace_missing(dirs.state / "client.log")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    settings = supervisor.settings_path()
    try:
        cfg = supervisor.load_config(settings)
    except (OSError, ValueError) as error:
        print(f"jobos: cannot read {settings}: {error}", file=sys.stderr)
        return supervisor.SETTINGS_REFUSED
    reason = supervisor.cannot_start(cfg)
    if reason:
        print(f"jobos: {reason} ({settings})", file=sys.stderr)
        # An ffmpeg that is not found may be there at the next start.
        return supervisor.SETTINGS_REFUSED if supervisor.cannot_start(cfg, ffmpeg=False) else 1

    try:
        recorder = supervisor.Ring(cfg)
    except AlreadyRunning as refused:
        print(f"jobos: {refused}", file=sys.stderr)
        return 1
    except modules.Unusable as unusable:
        print(f"jobos: {unusable} ({settings})", file=sys.stderr)
        return 1
    except Exception as error:
        print(f"jobos: {supervisor.failure(cfg, 'the recorder could not start', error)}",
              file=sys.stderr)
        return 1
    stop, broken = threading.Event(), []

    def deliver() -> None:
        try:
            run.upload_until(stop, dirs)
        except BaseException:
            # Recording on without delivering would fill the ring unseen. End the program
            # instead, so that whoever started it sees it end and can start it again.
            run.log.exception("the upload loop ended; the recorder stops with it")
            broken.append(True)
            recorder.stop_flag = True

    uploader = threading.Thread(target=deliver, name="uploader", daemon=True)
    uploader.start()
    reader = reader_run.start(stop, dirs)
    try:
        # The recorder writes to its log, so without this a terminal shows nothing at all.
        print("The recorder runs until it is stopped: with `jobos client stop`, or with Ctrl-C "
              "here.\n`jobos client status` says what it is doing.", flush=True)
        code = recorder.run()
    except Exception as error:
        # A recorder that ended this way may not have closed its files, so what it wrote
        # last is not delivered now. It stays in the ring for the next start.
        print(f"jobos: {supervisor.failure(cfg, 'the recorder failed', error)}", file=sys.stderr)
        return 1
    finally:
        stop.set()
        uploader.join(30)
        reader.join(reader_run.END_SECONDS)
    if broken:
        return 1
    if code:
        print(f"jobos: the recorder ended with status {code}. Its log may say why: "
              f"{cfg['log_path']}", file=sys.stderr)
    # The recorder has closed its files. Without this pass the last minutes it recorded
    # would stay here until the next start.
    try:
        last = run.deliver_the_rest(dirs)
        if last is not None and last.sent:
            run.log.info("%s", run.sent(last))
    except (Unreachable, Refused, OSError) as error:
        run.log.warning("the last recordings stay in the ring until the next start: %s", error)
    return code


STOP_SECONDS = 30
"""How long `jobos client stop` waits for the recorder to close its files."""


def _stop(args: argparse.Namespace) -> int:
    dirs = paths.dirs()
    deadline = time.monotonic() + STOP_SECONDS
    if _system() == "win32":
        # Windows has no signal one program can send another. The recorder waits on a named
        # event instead, which exists for as long as the recorder runs. The name is that of
        # this ring, so the recorder of another copy of JobOS in the session is not asked.
        from jobos.client.recorder import windows

        ring = pairing.ring_dir(dirs)
        found = False
        while windows.request_stop(ring):
            found = True
            if time.monotonic() >= deadline:
                break
            time.sleep(0.5)
        still = found and windows.request_stop(ring)
    else:
        pid = _recorder_pid(dirs)
        found = pid is not None
        if found:
            os.kill(pid, signal.SIGTERM)
        while found and _recorder_pid(dirs) == pid and time.monotonic() < deadline:
            time.sleep(0.25)
        still = found and _recorder_pid(dirs) == pid
    if not found:
        print("No recorder runs on this computer.")
        return 0
    if still:
        print(f"jobos: the recorder did not end within {STOP_SECONDS} seconds", file=sys.stderr)
        return 1
    print("The recorder has ended.")
    return 0


def _check(args: argparse.Namespace) -> int:
    from jobos.client.recorder import needs, supervisor

    settings = supervisor.settings_path()
    try:
        cfg = supervisor.load_config(settings)
    except (OSError, ValueError) as error:
        print(f"jobos: cannot read {settings}: {error}", file=sys.stderr)
        return 1
    found = needs.check(cfg, _system())
    for need in found:
        print(need.line())
    said, missing = needs.verdict(cfg, found)
    print(said)
    return 1 if missing else 0


def _modules(args: argparse.Namespace) -> int:
    """List what the setting `capture` can name, each on a line of its own: its name, where it
    comes from, `chosen` on the one that the settings name, and why the recorder cannot use
    that one or why a name is not used. Only the settings file is read, and nothing is
    written. Where the modules of packages could not be read, the two words of JobOS are
    listed and the command fails."""
    from jobos.client.recorder import modules, supervisor

    settings = supervisor.settings_path()
    try:
        cfg = supervisor.load_config(settings)
    except (OSError, ValueError) as error:
        print(f"jobos: cannot read {settings}: {error}", file=sys.stderr)
        return 1
    found = modules.listed(cfg)
    if args.json:
        print(json.dumps(found, indent=2))
    else:
        wide = {column: max(len(line[column]) for line in found)
                for column in ("name", "source")}
        for line in found:
            print(f"{line['name']:{wide['name']}}   {line['source']:{wide['source']}}   "
                  f"{'chosen' if line['chosen'] else '':6}   {line['says'] or ''}".rstrip())
        if not any(line["chosen"] for line in found):
            # The settings name what is not registered.
            print(f"{modules.refused(cfg)}.")
    if modules.unread():
        # The list is short of every module that a package registers.
        print(f"jobos: {modules.unread()}.", file=sys.stderr)
        return 1
    return 0


ALLOW_SECONDS = 300.0
"""How long `jobos client allow` waits for the person's answer to the desktop's question."""


def _system() -> str:
    return sys.platform


def _allow_command(args: argparse.Namespace) -> int:
    """`jobos client allow`, which a Ctrl-C ends with one sentence. `jobos setup` asks through
    `_allow` itself: it ends with that Ctrl-C too, and has a sentence of its own for it."""
    try:
        return _allow(args)
    except KeyboardInterrupt:
        return _left()


def _left() -> int:
    """Say that the person left the wait for their answer with Ctrl-C. Returns the status of
    the command."""
    print()         # below the sign that the terminal wrote for the Ctrl-C
    print("jobos: nobody waits for your answer any more. `jobos client allow` asks again.",
          file=sys.stderr)
    return 1


def _allow(args: argparse.Namespace) -> int:
    """Have the person give what the system wants before a program may see the screen.

    On Wayland that is the desktop's dialog for sharing a screen, which the recorder opens
    when it is asked to through a file in its state directory; it answers in `capture.json`.
    macOS asks about the helper application, which runs the recorder that starts at login. X11
    and Windows let a program record without asking. What the capture module of a package needs
    is not known here, so nothing is asked where the settings name one. Nor is anything asked
    where they say `none`: no capture module is there to read the request.
    """
    from jobos.client.recorder import modules, needs, supervisor

    dirs = paths.prepare(paths.dirs())
    system = _system()
    if system == "win32":
        print("Nothing to allow: Windows lets a program record the screen and the sound "
              "without asking.")
        return 0
    try:
        cfg = supervisor.load_config(supervisor.settings_path())
    except (OSError, ValueError) as error:
        print(f"jobos: cannot read {supervisor.settings_path()}: {error}", file=sys.stderr)
        return 1
    if needs.of_a_package(cfg):
        print(f"Nothing is asked: the recorder's settings name {cfg['capture']!r}, a capture "
              "module of a package, and `jobos client allow` asks only for what the modules of "
              "JobOS need.")
        return 0
    if cfg.get("capture") == modules.NONE:
        print("Nothing is asked: the recorder's settings say `\"capture\": \"none\"`, and the "
              "recorder then records what they name without asking the system for anything.")
        return 0
    if system == "darwin":
        return _allow_macos(cfg)

    # Whether it runs, and the command that starts it, are what `jobos client status` says.
    if not describe.runs(_read(pairing.ring_dir(dirs) / "status.json"), time.time(),
                         _held(dirs)):
        start = describe.START_AT_LOGIN if _starts_at_login() else describe.START
        print("jobos: the recorder is not running, and it is the recorder that asks the "
              f"desktop. {start}", file=sys.stderr)
        return 1
    state = Path(cfg["state_dir"])
    request, asked = state / "allow-screen.request", secrets.token_hex(8)
    files.write_json(request, {"id": asked}, private=True)
    print("If the desktop asks which screen to share, choose the whole screen and allow it.",
          flush=True)
    deadline = time.monotonic() + ALLOW_SECONDS
    try:
        while time.monotonic() < deadline:
            answer = _read(state / "capture.json")
            if answer.get("consent_request") == asked:
                return _answered(answer)
            time.sleep(0.2)
    finally:
        # Withdrawn if it was not answered, so that no dialog opens once nobody waits for it.
        # The recorder removes a request it has answered by itself.
        if _read(request).get("id") == asked:
            files.remove(request)
    print(f"jobos: no answer within {int(ALLOW_SECONDS)} seconds. The request is withdrawn; "
          "`jobos client allow` asks again.", file=sys.stderr)
    return 1


def _answered(answer: dict) -> int:
    """Say what the recorder answered to a request of `_allow`, which is the whole of its
    `capture.json`. Returns the status of the command.

    `consent` in it is the recorder's own word, and is not shown to the person. Where the
    recorder names an error, that error says why the screen is not shared.
    """
    consent = answer.get("consent")
    if consent == "granted":
        print("The desktop shares the screen with the recorder, and will not ask again "
              "unless the share is ended.")
        return 0
    if consent == "not_needed":
        print("Nothing to allow: on X11 a program can record the screen without asking.")
        return 0
    why = answer.get("error")
    if not why and consent == "denied":
        why = ("the desktop's question was closed or refused. `jobos client allow` asks "
               "again.")
    elif not why and consent == "needed":
        why = "the desktop has to ask you first. `jobos client allow` has it ask."
    if why:
        print(f"jobos: the screen is not shared: {why}", file=sys.stderr)
    else:
        print("jobos: the screen is not shared, and the recorder did not say why. `jobos "
              "client status` says how it stands.", file=sys.stderr)
    return 1


def _allow_macos(cfg: dict) -> int:
    from jobos.client.recorder import macos

    app = macos.app_program(cfg)
    if not os.path.exists(app):
        print(f"jobos: the helper application is not at {app}. Build it with `jobos client "
              "helper build`.", file=sys.stderr)
        return 1
    if macos.bundle(app) is None:
        print(f"jobos: {app} is not in an application (a directory whose name ends in .app), "
              "and macOS asks about an application only.", file=sys.stderr)
        return 1
    print("macOS asks about the application JobOS now, for what it may not do yet: for the "
          "microphone (choose Allow) and for the screen (choose Open System Settings and turn "
          "JobOS on in the list there). When the recording starts, it asks once more (choose "
          "Allow).", flush=True)
    try:
        macos.ask(app)
    except OSError as error:
        print(f"jobos: macOS did not open the helper application at {macos.bundle(app)}: "
              f"{error}", file=sys.stderr)
        return 1
    allowed = macos.allowed(app)
    if not allowed.get("screen"):
        # The switch of an entry that macOS made for another build stands at on, and does
        # nothing for this one. Only without the entry does macOS ask again.
        print("jobos: macOS does not let JobOS record the screen. Turn JobOS on in System "
              "Settings, under Privacy & Security, Screen & System Audio Recording. Where it is "
              "on already, that entry belongs to another build of the application: select it, "
              "press the minus sign under the list, and run `jobos client allow` again.",
              file=sys.stderr)
        return 1
    if allowed.get("microphone") != "granted":
        print("macOS lets JobOS record the screen and the sound the Mac plays. The microphone "
              "is not allowed, so your own voice is not recorded.")
    else:
        print("macOS lets JobOS record the screen, the sound the Mac plays and the microphone.")
    return 0


def _read(path: Path) -> dict:
    """The JSON object in `path`; an empty one when the file is missing or holds anything
    else. These files are replaced by another program while they are read here."""
    try:
        found = files.read_json(path)
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _held(dirs: paths.Dirs) -> bool | None:
    """Whether a recorder holds the ring of this copy of JobOS, as the lock on the ring
    tells: at once, also of a recorder that was ended from outside. None where the lock does
    not tell (`supervisor.claimed`) or cannot be asked. The recorder's status file then
    tells, as it is read where there is no such lock."""
    from jobos.client.recorder import supervisor

    try:
        return supervisor.claimed(pairing.ring_dir(dirs))
    except OSError:
        return None


def _recorder_pid(dirs: paths.Dirs) -> int | None:
    """The process that the recorder's status file names, if it is still that recorder.

    A status file outlives a recorder that was killed, and its number may by then belong to
    another program, which must not be sent a signal. So the recorder writes down when its
    process started, and the process that has the number now is asked the same: a number is
    given out again, a number with its start is not.
    """
    from jobos.client.recorder import supervisor

    status = _read(pairing.ring_dir(dirs) / "status.json")
    pid, started = status.get("pid"), status.get("started")
    if not isinstance(pid, int) or pid <= 1 or not isinstance(started, str) or not started:
        return None
    return pid if supervisor.process_start(pid) == started else None


def _job(known: pairing.Pairing) -> str:
    return str(known.job.get("name") or known.job.get("slug") or "its job")


_size = describe.size
