"""What the recorder's status file says, as sentences for the person at this computer.

The recorder writes `status.json` into the ring on every pass, and once more when it is told to
stop. Nothing here asks the recorder itself, so a status can be described while no recorder
runs and on a computer the status was copied from. Where the caller has asked the lock on the
ring whether a recorder runs, it says what it was told (`held`).

What a person is told of the deletions that are not finished is here as well (`undeleted`).
"""

from __future__ import annotations

import errno
import re
import sys
import time
from calendar import timegm
from typing import Iterable, NamedTuple

from jobos.client import pairing
from jobos.client.deletions import WAITING, Deletion, Unreadable, pauses
from jobos.client.recorder import counted, screens
from jobos.client.recorder.front import cannot_tell, named

STALE_SECONDS = 60
"""A recorder writes its status every few seconds. One whose status is older than this has
ended without saying so. Where the lock on the ring tells whether a recorder runs, the age of
the status is not looked at."""

STARTING_SECONDS = 10
"""For how long after its start a writer is said to be starting. After a pause, a lock or the
opening of a share a writer counts as idle until its file is seen to grow. The recorder looks
every five seconds, and the pass that starts the writers writes a status too."""

SILENT_SECONDS = 60
"""How long a writer that is to write can have written nothing before that counts as a fault
(`word`). A still screen and silence are written as well, every few seconds."""

BY_HAND, AT_LOGIN = "jobos client run", "jobos client autostart on"
"""The commands that start a recorder: by hand in a terminal or, where an entry starts it at
login, through that entry. `jobos client run` beside an entry would run one recorder in a
terminal now, and the entry would start another at the next login."""

START = f"Start it with: {BY_HAND}"
START_AT_LOGIN = f"Start it with: {AT_LOGIN}"
"""What is said of a recorder that does not run, for each of the two."""

_NOT_RECORDING = {
    "unbound": "The recorder runs and waits for this computer to be paired.",
    "paused": "The recorder runs and waits: recording is paused.",
    "locked": "The recorder runs. The screen is locked, so nothing is recorded.",
    "dark": "The recorder runs. The screen is off, so nothing is recorded.",
    "opening": "The recorder runs and is opening the share of the screen that the desktop "
               "remembers.",
    "no_session": "The recorder runs. Nobody is logged in at this computer's screen, so nothing "
                  "is recorded.",
    "share_ended": "The recorder runs. The desktop has just ended the sharing of the screen.",
}

_LOCKED_AND_NOT_ALLOWED = (
    "macOS does not let JobOS record the screen either, so unlocking it is not enough: after that, "
    "somebody at the Mac has to answer macOS's questions. Where none is on the screen, `jobos "
    "client allow` has macOS ask.")
"""What is said as well where a Mac is locked and macOS does not let the recorder see the screen,
which the recorder reports behind a lock too. macOS's questions stand behind the lock, so whoever
is away from the Mac, as an agent over SSH is, would hear of the lock alone and wait for it."""

ASKS = ("The recorder runs and waits for the desktop's answer. If it asks which screen to share, "
        "choose the screen there and allow it.")
"""What is said while the desktop does not answer an opening of its share. Most likely its dialog is
on the screen. A busy computer can take as long without one."""

_NO_ANSWER = re.compile("[Dd]id not receive a reply|without replying|"
                        "Failed to activate service .*: timed out")
"""How D-Bus says that a program has not answered, that it went away instead, or that it did not
start in time. The name of the error stands in front of it, and says less."""

LIST = "the list of what you asked to be deleted"
"""What the file of the deletions is called to a person."""

PAUSED = "Recording is paused. `jobos client resume` allows it again."
PAUSED_FOR_A_DELETION = ("Recording is paused for a deletion. The recorder ends that pause by "
                         "itself, as soon as it has closed its files and deleted what is to go.")
"""What is said of a pause that is in force, of the person's own without an end and of one that a
deletion has made (`deletions.pauses`). `paused_for_a_time` has the words for one with an end."""

SHARE_ENDED = ("The share of the screen has just ended. If you ended it yourself, recording stays "
               "paused, and `jobos client resume` allows it again. Otherwise it goes on in a few "
               "seconds.")
"""What is said after a deletion where the recorder has yet to decide whose doing the end of the
share was."""

_TAKES_A_PAUSE = ("recording", "consent_needed", "locked", "dark", "opening", "share_ended")
"""The gates that become `paused` once the recorder has looked again after a pause. A computer
that is not paired, and one at whose screen nobody is logged in, keep their gate through a
pause. What becomes of a gate that JobOS does not know is not known either."""


def paused_for_a_time(until: float, now: float, how: str = "") -> list[str]:
    """What is said of a pause of the person's that ends by itself, in two sentences: until when it
    lasts, and what ends it now. `how` is what a command has to add about how it came to be."""
    return [f"Recording is paused until {moment(until, now)}{how}, and goes on by itself then.",
            "`jobos client resume` allows it again now."]


def can_be_seen(names: list[str], how: str | None) -> str:
    """What is said while windows of the applications `names` can be seen, which are left out as
    `how` says (`leave_out.seen_now`)."""
    who, one = named(names), len(names) == 1
    if how == "cut":
        return f"{who} {'is' if one else 'are'} left out of the picture."
    what, goes_on = not_recorded(names, how)
    return (f"{'A window' if one else 'Windows'} of {who} can be seen, so {what} recorded "
            f"until {'it has' if one else 'they have'} gone. {goes_on}")


def not_recorded(names: list[str], how: str | None) -> tuple[str, str]:
    """What is not recorded while windows of the applications `names` can be seen that are not cut
    out of the picture, for a sentence that ends in "recorded", and the sentence on what is."""
    if how == "part":
        return ("the screen with it is not" if len(names) == 1 else "no screen with them is",
                "The rest is recorded.")
    return "no picture is", "The sound goes on."


def _records_nothing(status: dict, gate: str) -> str:
    """The sentence for a word of the gate that JobOS does not know, as only the capture module
    of an installed package answers with one: the sentence that this module has for it, which
    the recorder writes into its status, or else the word itself."""
    sentences = status.get("sentences")
    said = sentences.get(gate) if isinstance(sentences, dict) else None
    if isinstance(said, str) and said:
        return said
    return f"The recorder runs and records nothing ({gate})."


def size(count: float) -> str:
    """A number of bytes as a person reads it, in steps of a thousand."""
    if count < 1000:
        return f"{int(count)} bytes"
    for unit in ("KB", "MB"):
        count /= 1000
        if count < 1000:
            return f"{count:.1f} {unit}"
    return f"{count / 1000:.1f} GB"


def moment(at: float, now: float, form: str = "%H:%M:%S") -> str:
    """A moment to the second as a person reads it, by this computer's clock: with its date,
    unless that is the date of `now`. `form` is that of its time."""
    there, today = time.localtime(at), time.localtime(now)
    return time.strftime(form if there[:3] == today[:3] else f"%Y-%m-%d {form}", there)


WENT_WHOLE = "Recordings go whole, so a part of what was recorded"
"""How the sentence of `went_whole` begins."""


def went_whole(begins: str | None, ends: str | None) -> str:
    """That a deletion took more than the time that was asked for, as a sentence. The recordings
    that went begin at the moment `begins`, before that time, or end at `ends`, after it, each as a
    person reads it. Only a part of what was recorded there went: a recording of the other track
    that holds nothing of the time asked for stays. Empty where neither moment is given."""
    further = " and ".join(filter(None, [begins and f"from {begins} on", ends and f"up to {ends}"]))
    return further and f"{WENT_WHOLE} {further} went too."


def undeleted(kept: list[Deletion], now: float, unknown: str | None = None) -> list[str]:
    """A sentence for each thing that is not done of the deletions in `kept`: the server has not
    taken the request yet or has something left to remove, it has refused it for good, for as long
    as that is said, or something of the stretch is still on this computer. One sentence counts the
    recordings that a deletion on the server has left here (`deletions.remove_named`). `unknown` is
    why it cannot be told what is here, where the ring is not found (`pairing.ring_unknown`), and
    empty for a caller that says why by itself."""
    said, away = [], "its ring is not found now." + (f" {unknown}" if unknown else "")
    for one in kept:
        if one.names is not None:
            continue
        what = (f"what this computer recorded from {moment(one.first, now)} to "
                f"{'now' if one.last is None else moment(one.last, now)}")
        if one.request == WAITING and one.answer is not None:
            left = one.answer["unfinished"]
            said.append(f"A deletion is not finished on the server at {one.server}: {things(left)} "
                        f"of {what} {'is' if left == 1 else 'are'} still to be removed there. The "
                        f"server goes on with {'it' if left == 1 else 'them'} by itself, and while "
                        "the recorder runs, it asks the server again until nothing is left.")
        elif one.request == WAITING:
            said.append(f"A deletion waits for the server at {one.server}: {what} is still to be "
                        "deleted there. While the recorder runs, it asks the server again by "
                        "itself.")
        elif one.is_said(now):
            said.append(f"The server at {one.server} has not deleted {what}{one.refusal()}")
        if one.here and unknown is not None:
            said.append(f"A deletion is not finished: {what} can still be on it, because {away} "
                        "Nothing of it is sent, and the recorder deletes it once it finds the "
                        "ring, while it runs.")
        elif one.here:
            said.append(f"A deletion is not finished: something of {what} is still on this "
                        "computer. Nothing of it is sent, and the recorder deletes it as soon as "
                        "it can, while it runs.")
    left = sum(len(one.names) for one in kept if one.here and one.names is not None)
    if left:
        what = f"{left} recording{'' if left == 1 else 's'} whose time was deleted on the server"
        them = "it" if left == 1 else "them"
        if unknown is not None:
            said.append(f"A deletion is not finished: {what} can still be on this computer, "
                        f"because {away} Nothing of {them} is sent, and the recorder deletes "
                        f"{them} once it finds the ring, while it runs.")
        else:
            said.append(f"A deletion is not finished: {what} {'is' if left == 1 else 'are'} still "
                        f"on this computer. Nothing of {them} is sent, and the recorder deletes "
                        f"{them} as soon as it can, while it runs.")
    return said


def for_programs(kept: list[Deletion], now: float, unknown: str | None = None) -> list[dict]:
    """The deletions in `kept` of which `undeleted` has something to say, for a program that reads
    `jobos client status --json`. For each of them:

    from, to          the stretch, in seconds since 1970. `to` is None while the command is at work
                      that asked for one up to now
    recordings        how many recordings it names, whose time was deleted on the server. There is
                      no stretch then, and `from` and `to` are None. None for every other one
    server            the address of the server that is asked, None where there is none
    request           how the request to it stands (`deletions.WAITING`, `DONE` and `CLOSED`)
    reason, words     why it is closed, as the entry has them
    left_there        how much the server has still to remove, None where it has not said
    here              whether something of it is still on this computer, or can be where the ring is
                      not found
    says              the sentences of `undeleted`
    """
    said = [(one, undeleted([one], now, unknown)) for one in kept]
    return [{"from": one.first if one.names is None else None,
             "to": one.last if one.names is None else None,
             "recordings": None if one.names is None else len(one.names),
             "server": one.server, "request": one.request, "reason": one.reason,
             "words": one.words,
             "left_there": None if one.answer is None else one.answer["unfinished"],
             "here": one.here, "says": says}
            for one, says in said if says]


def things(count: int) -> str:
    """How much a server has still to remove of a deletion, in words."""
    return f"{count} thing{'' if count == 1 else 's'}"


def unreadable(error: Unreadable) -> str:
    """What is said of a list of deletions that cannot be read: which file it is, what does not go
    on without it, and what becomes of its deletions where the person moves it away. While the file
    is there no command can write a deletion down, so they are asked for again after that.

    Where a link leads to nothing there is no file to move away. The list is where the link leads,
    so that has to be there again first of all."""
    away = error.errno == errno.ENOENT
    does, then = (("If it is gone for good, removing the link lets", "remove the link") if away
                  else ("Moving the file away lets", "move the file away"))
    return (f"{error.filename} cannot be read: {error.strerror}. It is the list of the deletions "
            "that are not finished. Until it can be read, nothing of this computer is sent or "
            "removed. " + ("Bring back what the link leads to, for example by connecting its disk, "
                           "and all of that goes on. " if away else "")
            + f"{does} recording and delivery go on and forgets those deletions. So ask for them "
              f"again before anything is sent: end the recorder with `jobos client stop`, {then}, "
              "run `jobos client delete` for each of them, and start the recorder again.")


def written(status: object) -> float | None:
    """When the status was written, in seconds since 1970; None if it does not say."""
    if not isinstance(status, dict):
        return None
    try:
        return timegm(time.strptime(status.get("written_at") or "", "%Y-%m-%dT%H:%M:%SZ"))
    except (TypeError, ValueError):
        return None


def _stopped(status: dict) -> bool:
    """Whether this is the status a recorder writes when it is told to stop."""
    return all((status.get(track) or {}).get("state") == "stopped"
               for track in ("video", "audio"))


def runs(status: object, now: float, held: bool | None = None) -> bool:
    """Whether the recorder that wrote `status` is still running.

    `held` is what the lock on the ring told the caller: whether a recorder holds it. It
    stands in for the age of the status. A recorder that was ended from outside wrote its
    last status a moment ago and holds nothing, and one that cannot write its status still
    holds the lock. With None the lock did not tell, and a status that is not older than
    `STALE_SECONDS` is taken for that of a running recorder. A status that is missing, or
    that says that the recorder stopped, is believed whatever the lock told: a recorder
    holds the lock before it has written its first status and until its process has ended.
    """
    if not isinstance(status, dict) or not status or _stopped(status):
        return False
    if held is not None:
        return held
    at = written(status)
    return at is not None and now - at <= STALE_SECONDS


def no_picture_yet(status: dict) -> bool:
    """Whether the writer of the picture has written nothing so far.

    A writer is `running` from the moment its programs are started, and on a slow computer
    the first picture is written a minute after that. The writer's status tells the size of
    its newest files as `newest_bytes`, which is below 1 until then. A status that tells no
    such number, as an older recorder writes it, is taken to have a picture.
    """
    size = (status.get("video") or {}).get("newest_bytes")
    return isinstance(size, (int, float)) and size < 1


def _starting(writer: dict, now: float) -> bool:
    """Whether the writer that reports this was started a moment ago and runs. One that does
    not say when, as in the status of an older recorder, is not known to be starting."""
    at = writer.get("started_at")
    return (isinstance(at, (int, float)) and 0 <= now - at < STARTING_SECONDS
            and writer.get("alive") is not False)


def from_another(status: dict, installed: str | None) -> bool:
    """Whether the recorder that wrote `status` was started from another JobOS than the
    `installed` one, which the caller names by its version as `jobos --version` gives it. A
    recorder that does not say what it was started from is older than one that does. With
    None the caller does not name the installed one, and the answer is no."""
    return installed is not None and status.get("jobos") != installed


def by_other_settings(at: object, named: object) -> str:
    """What is said of a recorder that runs in the ring `at` while the settings name the ring
    `named`, because they were changed after its start."""
    return (f"It was started before its settings were changed, and its ring is {at}. It takes "
            f"{named}, which they name now, at its next start. `jobos client stop` ends it.")


def _capture(status: dict) -> tuple[dict, str]:
    """What the capture module reports, and its word for the gate."""
    capture = status.get("capture")
    if isinstance(capture, dict):
        return capture, capture.get("gate") or "recording"
    # Without a capture module the signal is the display, and empty while none answers.
    return {}, "recording" if status.get("signal") else "no_session"


class Allowed(NamedTuple):
    """How much of the screens and of the sound the system lets a recorder record that records."""

    microphone: str = "granted"
    """Else "denied", or "unknown" while the system waits for the person's answer."""
    screens: tuple[int, int] = (1, 1)
    """How many screens are recorded, and how many there are that would be. They are the same where
    nothing keeps one from JobOS, and also where nobody tells."""
    asks: bool = False
    """Whether it is the desktop's question which of the screens JobOS may see."""

    def what(self) -> str:
        """The screens that are recorded, for the middle of a sentence."""
        return screens.part(*self.screens) if self.screens[0] < self.screens[1] else "the screen"


def allowed(status: object) -> Allowed:
    """What the recorder that wrote `status` has reported of that, while it records. By this alone
    the menu of the icon and its notification name what the system keeps from JobOS. The sentences
    of `lines` are those of the capture module itself."""
    capture, gate = _capture(status) if isinstance(status, dict) else ({}, "")
    said = capture.get("allowed")
    if gate != "recording" or not isinstance(said, dict):
        return Allowed()
    microphone, numbers = said.get("microphone"), said.get("screens")
    whole = (isinstance(numbers, list) and len(numbers) == 2
             and all(isinstance(number, int) for number in numbers) and numbers[0] > 0)
    return Allowed(microphone if microphone in ("denied", "unknown") else "granted",
                   tuple(numbers) if whole else (1, 1), capture.get("session_type") == "wayland")


def _writers(status: dict) -> dict[str, dict]:
    """What the status says of the writer of the picture and of that of the sound."""
    return {"picture": status.get("video") or {}, "sound": status.get("audio") or {}}


def _not_written(names: list[str]) -> str:
    return (f"The recorder runs, but the {' and the '.join(names)} "
            f"{'are' if len(names) > 1 else 'is'} not being written at the moment.")


TRIES_AGAIN = "JobOS tries it again by itself."


def refusal(status: object, whole: bool = False) -> str | None:
    """Which program of the recorder the system does not start, and why, in the system's own words,
    as a sentence without its full stop. None where the status tells of none. The path of the
    program is there with `whole`. Else it is called by its name: a notification has no room for a
    path, and a message that leaves the computer need not have the account's name in it."""
    for track in ("video", "audio") if isinstance(status, dict) else ():
        writer = status.get(track)
        said = writer.get("refused") if isinstance(writer, dict) else None
        if not isinstance(said, dict):
            continue
        file, why = said.get("file"), said.get("why")
        if isinstance(file, str) and isinstance(why, str):
            file = file if whole else re.split(r"[\\/]", file)[-1]
            return (f"Windows does not run {file}: {why}" if said.get("judged") else
                    f"{file} cannot be started: {why}")
    return None


def _not_taken_up(change: str) -> str:
    """What is said until the recorder has looked at the pause again."""
    return (f"The recorder runs and has not taken up the {change} yet. That takes it a few "
            "seconds.")


HEADSET = ("The microphone of your Bluetooth headphones is open during calls alone, so that music "
           "stays as it is.")
"""Said while the capture module reports `headset` (`jobos.client.recorder.calls.Headset`)."""

RING_AWAY = "The recorder runs and records nothing, because its ring is not found."


class LackOfRoom(NamedTuple):
    """What the status says of a recorder that waits for room on the disk of its ring
    (`Ring.see_to_the_room`), in bytes: how much is to stay free there, with how much it goes on,
    how much is free now and what the recordings in the ring take. It goes on with somewhat more
    than is to stay free, so there can be as much as that by now."""

    least: int
    again: int
    free: int
    ring: int


def lack_of_room(status: dict) -> LackOfRoom | None:
    """The same out of `status`, None where its recorder does not wait for room."""
    lack, held = status.get("disk_full"), status.get("segments") or {}
    if not isinstance(lack, dict):
        return None
    return LackOfRoom(lack.get("least") or 0, lack.get("again") or 0,
                      status.get("disk_free_bytes") or 0,
                      (held.get("video_bytes") or 0) + (held.get("audio_bytes") or 0))


def portal_is_silent(capture: dict) -> bool:
    """Whether the share of the screen is not open because the desktop's portal does not answer,
    by the part `capture` of a recorder's status, whose gate is `consent_needed` then as well. The
    permission from before is there all the same, so nobody has to allow anything, and the recorder
    asks again by itself."""
    return (capture.get("portal") == "error"
            and capture.get("consent") not in ("needed", "denied")
            and _NO_ANSWER.search(str(capture.get("error"))) is not None)


def word(status: object, front: dict, now: float, held: bool | None, paused: str | None,
         system: str = sys.platform) -> tuple[str, str]:
    """The state of the recording as the icon shows it, and a sentence for it. The first that
    applies counts:

    stopped      no recorder runs, or this computer is not paired
    paused       recording is paused, or nothing is recorded for a reason that is no fault, as while
                 the screen is locked
    cannot       the screen is not allowed, the ring is not found, its disk has too little room, a
                 writer has written nothing for `SILENT_SECONDS`, or nobody can tell which windows
                 are open
    left_out     a window of an application that is left out can be seen
    recording    everything else, with what the system keeps from JobOS meanwhile (`allowed`)

    `front` is what was found at the last look at the windows (`leave_out.seen_now`), and `paused`
    the text of the pause that is in force (`pairing.whose_pause`), None where there is none. `held`
    is as `runs` takes it. Nothing is asked here."""
    capture, gate = _capture(status) if runs(status, now, held) else ({}, "unbound")
    if gate == "unbound":
        return "stopped", "JobOS has stopped. Nothing is recorded."
    if paused is not None:
        return "paused", f"JobOS is paused {_how_long(paused, now)}. Nothing is recorded."
    if status.get("ring_away"):
        return "cannot", f"{RING_AWAY} {status['ring_away']}"
    if (lack := lack_of_room(status)) is not None:
        return "cannot", (
            f"The disk has less than {size(lack.least)} free, so nothing is recorded."
            if lack.free < lack.least else
            f"Nothing is recorded until the disk has {size(lack.again)} free.")
    if gate == "consent_needed" and portal_is_silent(capture):
        return "cannot", ("The desktop's portal does not answer, and JobOS goes on asking it. "
                          "Nothing is recorded.")
    if gate == "consent_needed":
        missing = ("macOS does not let JobOS record the screen" if system == "darwin"
                   else "JobOS waits for the desktop. If it asks which screen to share, allow it"
                   if capture.get("portal") == "asks" else
                   "The desktop has not been allowed to share the screen")
        return "cannot", f"{missing}. Nothing is recorded."
    if gate == "paused":
        return "paused", _not_taken_up("end of the pause")
    if gate != "recording":
        return "paused", _NOT_RECORDING.get(gate) or _records_nothing(status, gate)
    silent = [name for name, writer in _writers(status).items()
              if now - (writer.get("silent_since") or now) > SILENT_SECONDS]
    if silent and (why := refusal(status)):
        return "cannot", (f"The {' and the '.join(silent)} {'are' if len(silent) > 1 else 'is'} "
                          f"not recorded. {why}. {TRIES_AGAIN}")
    if silent:
        return "cannot", _not_written(silent)
    if front.get("error"):
        # The recorder has the whole sentence, also where the reason is a list that is damaged.
        return "cannot", (capture.get("front") or {}).get("error") or cannot_tell(front["error"])
    names, lets = front.get("left_out"), allowed(status)
    without = "" if lets.microphone == "granted" else ", without your microphone"
    if names:
        who, one = named(names), len(names) == 1
        what, goes_on = not_recorded(names, front.get("how"))
        return "left_out", (
            f"{who} {'is' if one else 'are'} left out. The rest is recorded{without}."
            if front.get("how") == "cut" else
            f"{'A window' if one else 'Windows'} of {who} can be seen, so {what} recorded. "
            f"{goes_on.removesuffix('.')}{without}.")
    records = f"JobOS records {lets.what()} and the sound{without}"
    if how := counted.ended(capture.get("list")):
        return "recording", f"{records}, your password manager with them: {how}."
    return "recording", f"{records}."


def _how_long(paused: str, now: float) -> str:
    """For how long a pause with this text lasts, for the middle of a sentence."""
    until = pairing.ends_at(paused)
    if until is not None:
        return f"until {moment(until, now)[:-3]}"       # without the seconds
    return "for a deletion" if pauses(paused) else "until you resume it"


def lines(status: object, now: float, system: str = sys.platform, entry: bool = False,
          held: bool | None = None, installed: str | None = None,
          paused: bool | None = None, left_out: Iterable[str] = (),
          unheard: str = "", paired: bool = True, way: str | None = None) -> list[str]:
    """The state of the recorder in sentences: whether it runs, whether it records and why
    not, what it reports as wrong, what it had to delete, and whether it was started from
    another JobOS than the installed one.

    `entry` is whether the entry that starts the recorder at login is installed, which
    decides the command that the recorder is said to start with. `held` is what the lock on
    the ring told about a running recorder, as `runs` takes it. `installed` is the version
    of the installed JobOS, as `from_another` takes it. `paused` is whether recording is
    paused at this moment. The recorder writes its status once in a pass, so for some seconds
    after a pause was made or ended the status tells of the state before; it is not repeated
    then. With None the caller does not know. `left_out` is what is to be said of several screens
    and of the applications that are left out while the recorder records
    (`screens_cli.in_the_status`, `leave_out_cli.in_the_status`). `unheard` is what
    the system tells of a recorder that its entry has started and that has written no status
    (`autostart.unheard`). It is said in the place of the command that starts one, which has been
    given already. `paired` is whether this computer is paired. `jobos client leave` pauses the
    recorder to have its last recordings delivered, and for some seconds after that the status
    tells of a pause that nobody has made. The recorder waits for a pairing by then, and that is
    said. `way` is how the screen is allowed, for a caller that names another command than `jobos
    client allow`, or has just named it (empty). The caller says all eight, and nothing is asked
    here.
    """
    start = START_AT_LOGIN if entry else START
    if not isinstance(status, dict) or not status:
        return [unheard or f"The recorder has not run yet. {start}"]
    at = written(status)
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(at)) if at is not None else None
    if _stopped(status):
        return [f"The recorder is stopped{f' since {when}' if when else ''}. {start}"]
    if not runs(status, now, held):
        last = f"its last report is from {when}" if when else "its report bears no time"
        return [f"The recorder is not running: {last}, and it did not say that it stopped. "
                f"{start}"]

    capture, gate = _capture(status)
    away = status.get("ring_away")
    if isinstance(away, str) and away:
        said = [f"{RING_AWAY} {away} It looks for the ring every few seconds, and takes a "
                "corrected setting at its next start."]
    elif (lack := lack_of_room(status)) is not None:
        said = ["The recorder runs and records nothing, because the disk of its ring "
                f"{'has' if lack.free < lack.least else 'had'} less than {size(lack.least)} free. "
                "Make more room on it, and the recorder goes on by itself once "
                f"{size(lack.again)} are free. What it has recorded stays until the server has it."]
        if lack.ring >= lack.again - lack.free:
            said.append(f"Its recordings take {size(lack.ring)} of that disk. They make room once "
                        "the server has taken them, or once you delete some of them with `jobos "
                        "client delete`.")
    elif not paired and paused is False and gate == "paused":
        said = [_NOT_RECORDING["unbound"]]
    elif paused and gate in _TAKES_A_PAUSE or paused is False and gate == "paused":
        said = [_not_taken_up("pause" if paused else "end of the pause")]
    elif gate == "recording":
        writers = _writers(status)
        idle = [name for name, writer in writers.items() if writer.get("state") != "running"]
        if idle and all(_starting(writers[name], now) for name in idle):
            said = [f"The recorder runs and is starting to record the {' and the '.join(idle)}."]
        elif idle:
            why = refusal(status, whole=True)
            said = [_not_written(idle), *([f"{why}. {TRIES_AGAIN}"] if why else [])]
        elif no_picture_yet(status):
            said = ["The recorder has started, and no picture of the screen has been written "
                    "yet."]
        else:
            said = ["The recorder is recording the screen and the sound.",
                    *([HEADSET] if capture.get("headset") is True else []), *left_out]
    elif gate == "consent_needed" and capture.get("portal") == "asks":
        said = [ASKS]
    elif gate == "consent_needed" and portal_is_silent(capture):
        said = ["The recorder runs, but the desktop's portal, by which it gets the screen, does "
                "not answer. It goes on asking by itself."]
    elif gate == "consent_needed":
        missing = ("macOS does not let it record the screen" if system == "darwin"
                   else "the desktop has not been allowed to share the screen")
        allow = "Allow it with: jobos client allow" if way is None else way
        said = [f"The recorder runs, but {missing}. {allow}".rstrip()]
        if system == "darwin" and way is None:
            said.append("That asks about the application JobOS, which runs the recorder that "
                        "starts at login. One that was started with `jobos client run` has the "
                        "permissions of its terminal instead: end it there, and start it with "
                        "`jobos client autostart on`.")
    else:
        said = [_NOT_RECORDING.get(gate) or _records_nothing(status, gate)]
        if gate == "locked" and system == "darwin" and capture.get("consent") == "needed":
            said.append(_LOCKED_AND_NOT_ALLOWED)

    if capture.get("error"):
        said.append(f"It reports: {capture['error']}")
    deleted = status.get("pruned") or {}
    if deleted.get("files"):
        said.append(f"It has deleted {deleted['files']} recordings "
                    f"({size(deleted.get('bytes') or 0)}), the oldest each time, because its ring "
                    f"holds {size(status.get('max_bytes') or 0)} at the most.")
    if from_another(status, installed):
        was = status.get("jobos")
        said.append("The recorder was started from "
                    + (f"JobOS {was}, and JobOS {installed} is installed." if was else
                       f"a JobOS that is older than the installed one, {installed}.")
                    + " To start it again from the installed one: `jobos client stop`, then "
                      f"`{AT_LOGIN if entry else BY_HAND}`.")
    return said
