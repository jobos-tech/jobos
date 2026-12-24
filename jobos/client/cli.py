"""`jobos client ...`: what the person does on a computer that is recorded."""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time

from jobos import files, paths, ring
from jobos.client import pairing, run
from jobos.client.api import Api, Refused, Unreachable, computer_name
from jobos.client.uploader import Uploader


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

    upload = actions.add_parser("upload", help="send finished recordings to the server")
    upload.add_argument("--once", action="store_true",
                        help="make one pass over the ring and stop (default: keep going)")
    upload.set_defaults(run=_upload)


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
    pairing.save(dirs, made)
    print(f"This computer now records for {_job(made)}. Recordings go to {made.server}.")
    return 0


def _leave(args: argparse.Namespace) -> int:
    dirs = paths.dirs()
    known = pairing.load(dirs)
    pairing.clear(dirs)
    root = pairing.ring_dir(dirs)
    left = ring.list_segments(root)
    if args.delete_recordings:
        for segment in left:
            try:
                files.remove(root / segment.name)
            except OSError:
                pass   # still being written; it is counted below as left
        left = ring.list_segments(root)
    if known is None:
        print("This computer was not paired.")
    else:
        print(f"This computer no longer records for {_job(known)}.")
    if left:
        size = sum(segment.size for segment in left)
        print(f"{len(left)} recordings ({_size(size)}) that were not sent are still in {root}. "
              "`jobos client leave --delete-recordings` deletes them.")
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
    if found["paused"]:
        print("Recording is paused. `jobos client resume` allows it again.")
    held = found["ring"]
    print(f"{held['segments']} recordings ({_size(held['bytes'])}) in the ring at "
          f"{pairing.ring_dir(dirs)}.")
    return 0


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
        done = Uploader(api, pairing.ring_dir(dirs), run.uploaded_file(dirs)).run_once()
        api.status(run.report(dirs, done))
    except (Unreachable, Refused) as error:
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    finally:
        api.close()
    print(f"Sent {len(done.sent)} recordings ({_size(done.sent_bytes)}); "
          f"{done.waiting} are waiting.")
    return 0


def _run(args: argparse.Namespace) -> int:
    """The recorder and the upload loop in one program, until it is told to end.

    The recorder has the main thread, because it is the one that takes the signals. It records
    only while this computer is paired and not paused, so the program may be started before
    either and left running.
    """
    from jobos.client.recorder import supervisor

    dirs = paths.prepare(paths.dirs())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    settings = supervisor.settings_path()
    try:
        cfg = supervisor.load_config(settings)
    except (OSError, ValueError) as error:
        print(f"jobos: cannot read {settings}: {error}", file=sys.stderr)
        return 1
    reason = supervisor.cannot_start(cfg)
    if reason:
        print(f"jobos: {reason} ({settings})", file=sys.stderr)
        return 1

    recorder = supervisor.Ring(cfg)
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
    try:
        code = recorder.run()
    finally:
        stop.set()
        uploader.join(30)
    return 1 if broken else code


STOP_SECONDS = 30
"""How long `jobos client stop` waits for the recorder to close its files."""


def _stop(args: argparse.Namespace) -> int:
    dirs = paths.dirs()
    deadline = time.monotonic() + STOP_SECONDS
    if sys.platform == "win32":
        # Windows has no signal one program can send another. The recorder waits on a named
        # event instead, which exists for as long as the recorder runs.
        from jobos.client.recorder import windows

        found = False
        while windows.request_stop():
            found = True
            if time.monotonic() >= deadline:
                break
            time.sleep(0.5)
        still = found and windows.request_stop()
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


def _recorder_pid(dirs: paths.Dirs) -> int | None:
    """The process that the recorder's status file names, if it still runs and is JobOS.

    A status file outlives a recorder that was killed, and its number may by then belong to
    another program, which must not be sent a signal. So the program's own command line is
    asked for and has to name this package.
    """
    status = files.read_json(pairing.ring_dir(dirs) / "status.json")
    pid = status.get("pid") if isinstance(status, dict) else None
    if not isinstance(pid, int) or pid <= 1:
        return None
    try:
        command = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True,
                                 text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return pid if "jobos" in command else None


def _job(known: pairing.Pairing) -> str:
    return str(known.job.get("name") or known.job.get("slug") or "its job")


def _size(count: float) -> str:
    if count < 1000:
        return f"{int(count)} bytes"
    for unit in ("KB", "MB"):
        count /= 1000
        if count < 1000:
            return f"{count:.1f} {unit}"
    return f"{count / 1000:.1f} GB"
